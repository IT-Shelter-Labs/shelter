package ru.jarvis.assistant

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

internal class MobilePersonal(private val context: Context, private val chat: MobileChat) {
    companion object {
        const val OPEN = "ru.jarvis.assistant.OPEN_PERSONAL"
        const val ALERTS = "personal_alerts"
        private const val JOB_ID = 46
        private val notices = Mutex()
        private val commands = mapOf(
            "mail" to Regex("(?:проверь|покажи|прочитай) (?:мою )?почту|(?:мои |новые )?письма|check (?:my )?(?:email|mail)|show (?:my )?inbox"),
            "read" to Regex("(?:прочитай|открой) (?:мое |моё )?последнее письмо|read (?:my |the )?(?:last|latest) email"),
            "summary" to Regex("(?:кратко )?(?:перескажи|кратко прочитай) последнее письмо|summari[sz]e (?:my |the )?latest email"),
            "draft" to Regex("(?:составь|подготовь) (?:черновик )?ответ(?:а)? на последнее письмо|draft (?:a )?reply to (?:my |the )?latest email"),
            "calendar" to Regex("(?:мой )?календарь|что (?:у меня )?в календаре|(?:покажи|проверь) календарь|upcoming events|(?:show |check )?(?:my )?calendar"),
        )

        fun command(text: String): String? {
            val phrase = text.lowercase().trim().trimEnd('.', '?', '!').replace(Regex("\\s+"), " ")
            return commands.entries.firstOrNull { it.value.matches(phrase) }?.key
        }

        fun items(data: JSONObject, field: String): List<JSONObject> {
            val list = data.optJSONArray(field) ?: JSONArray()
            return (0 until list.length()).mapNotNull(list::optJSONObject)
        }
    }

    private val prefs = context.getSharedPreferences("settings", Context.MODE_PRIVATE)
    private val labels = MobileLabels(context)
    private val transport = Transport()
    private val manager get() = context.getSystemService(NotificationManager::class.java)

    suspend fun request(op: String, id: String = "", instruction: String = "", after: Long = 0): JSONObject =
        withContext(Dispatchers.IO) {
            val address = chat.base
            val key = chat.tokenFor(address)
            require(address.isNotBlank() && key.isNotBlank()) { "Подключите компьютер в приложении." }
            val body = JSONObject().put("op", op).put("id", id).put("instruction", instruction)
            if (after > 0) body.put("after", after)
            transport.json(address, "/api/personal", key, body, chat.lan)
        }

    suspend fun answer(op: String): String {
        val result = request(op)
        return when (op) {
            "mail" -> listOf(labels.text("Непрочитанных писем") + " · " + result.optInt("unread"))
                .plus(items(result, "messages").take(3).map { "${it.optString("sender")} · ${it.optString("subject")}" }).joinToString("\n")
            "calendar" -> items(result, "events").take(4).joinToString("\n") { "${eventTime(it)} · ${it.optString("title")}" }
                .ifEmpty { labels.text("На ближайшую неделю событий нет.") }
            "read" -> result.optJSONObject("message")?.let { "${it.optString("sender")} · ${it.optString("subject")}\n${it.optString("body").take(1600)}" }.orEmpty()
            else -> result.optString("text")
        }
    }

    fun eventTime(event: JSONObject): String {
        val raw = event.optString("start")
        if (event.optBoolean("all_day")) return raw.take(10)
        return runCatching { java.time.OffsetDateTime.parse(raw).atZoneSameInstant(java.time.ZoneId.systemDefault())
            .format(java.time.format.DateTimeFormatter.ofLocalizedDateTime(java.time.format.FormatStyle.SHORT)) }.getOrDefault(raw)
    }

    fun secureLink() = Endpoints.personalChannelSecure(chat.base)

    fun schedule() {
        val scheduler = context.getSystemService(JobScheduler::class.java)
        if (!prefs.getBoolean(ALERTS, false) || !secureLink() || chat.token.isBlank()) {
            scheduler.cancel(JOB_ID)
            return
        }
        if (scheduler.getPendingJob(JOB_ID) == null) scheduler.schedule(JobInfo.Builder(JOB_ID,
            ComponentName(context, PersonalNoticeJob::class.java)).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
            .setPeriodic(15 * 60_000L).setPersisted(true).build())
    }

    suspend fun pollNotices() = notices.withLock {
        if (!prefs.getBoolean(ALERTS, false) || !manager.areNotificationsEnabled() || !secureLink() || chat.token.isBlank()) return@withLock
        val pairing = chat.token
        val base = chat.base
        val fingerprint = java.security.MessageDigest.getInstance("SHA-256")
            .digest(pairing.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it) }
        val cursor = "personal_notice_after:" + base + ":" + fingerprint
        val data = try { request("notices", after = prefs.getLong(cursor, 0)) }
        catch (error: CancellationException) { throw error }
        catch (_: Exception) { return@withLock }
        if (pairing != chat.token || base != chat.base || !prefs.getBoolean(ALERTS, false)) return@withLock
        val channel = "shelter_personal_updates"
        manager.createNotificationChannel(NotificationChannel(channel, labels.text("Почта и календарь"), NotificationManager.IMPORTANCE_DEFAULT))
        if (manager.getNotificationChannel(channel).importance == NotificationManager.IMPORTANCE_NONE) return@withLock
        val open = PendingIntent.getActivity(context, JOB_ID, Intent(context, MainActivity::class.java).setAction(OPEN),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        for (notice in items(data, "notices")) {
            val text = notice.optString("text")
            if (text.isNotBlank()) manager.notify(notice.optLong("when").hashCode(), Notification.Builder(context, channel)
                .setSmallIcon(android.R.drawable.ic_dialog_email).setContentTitle(labels.text("Почта и календарь"))
                .setContentText(text).setStyle(Notification.BigTextStyle().bigText(text))
                .setVisibility(Notification.VISIBILITY_PRIVATE).setContentIntent(open).setAutoCancel(true).build())
        }
        if (data.has("after")) prefs.edit().putLong(cursor, data.optLong("after")).apply()
    }
}

class PersonalNoticeJob : JobService() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var running: Job? = null

    override fun onStartJob(params: JobParameters): Boolean {
        running = scope.launch {
            MobilePersonal(applicationContext, MobileChat(applicationContext)).pollNotices()
            jobFinished(params, false)
        }
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean {
        running?.cancel()
        return false
    }

    override fun onDestroy() { scope.cancel(); super.onDestroy() }
}
