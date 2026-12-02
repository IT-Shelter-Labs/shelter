package ru.jarvis.assistant

import android.Manifest
import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.KeyguardManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.os.SystemClock
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import org.json.JSONArray
import org.json.JSONObject
import org.vosk.Model
import org.vosk.Recognizer
import java.util.UUID

class WakeService : Service() {
    companion object {
        private const val CHANNEL = "jarvis_microphone"
        private const val NOTIFICATION = 21
        private const val STOP = "ru.jarvis.assistant.STOP_WAKE"
        const val SHOW_COMPANION = "ru.jarvis.assistant.SHOW_COMPANION"
        const val CONTINUOUS = "ru.jarvis.assistant.CONTINUOUS"
        const val WAITING = "Жду «Слушай, помощник»"
        const val WAITING_EN = "Жду «Jarvis»"
        const val HANDS_FREE = "Непрерывное управление включено"
        private const val STOP_GRAMMAR = """["стоп","останови управление","выключи непрерывное управление","[unk]"]"""
        private val mutableStatus = MutableStateFlow("")
        val status = mutableStatus.asStateFlow()
    }

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private val chat by lazy { MobileChat(applicationContext) }
    private val db by lazy { History(applicationContext) }
    private val commands by lazy { MobileCommands(db) }
    private val labels by lazy { MobileLabels(applicationContext) }
    private val devices by lazy { DeviceActions(this, ::openFromBackground) }
    private val overlay by lazy { CompanionOverlay(this) }
    private val pc = Transport()
    private val sound = PcAudio()
    private var listening: Job? = null
    @Volatile private var startContinuous = false
    @Volatile private var ordinaryWake = false
    private val handsFree = MutableStateFlow(false)
    private var deferredLaunch = false
    @Volatile private var record: AudioRecord? = null
    private var tts: TextToSpeech? = null
    private val ttsReady = CompletableDeferred<Boolean>()

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        scope.launch {
            combine(status, CompanionOverlay.activityVisible, handsFree) { message, _, active -> message to active }.collect { (message, active) ->
                overlay.update(when (message) {
                    "Скажите просьбу" -> "Слушаю"
                    "Обрабатываю просьбу…" -> "Готовлю ответ"
                    "Озвучиваю ответ…" -> "Отвечаю"
                    HANDS_FREE -> "Управляю приложениями"
                    else -> if (active) "Управляю приложениями" else null
                })
            }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, id: Int): Int {
        if (intent?.action == STOP || checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            stopSelf()
            return START_NOT_STICKY
        }
        if (intent?.action == CONTINUOUS) startContinuous = true else ordinaryWake = true
        if (listening?.isActive == true) return START_NOT_STICKY
        val models = ModelDownloads(this)
        val language = models.wakeLanguage
        val modelPath = models.wakeModel(language)
        if (!modelPath.isDirectory) { stopSelf(); return START_NOT_STICKY }
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL, labels.text("Фоновый микрофон"), NotificationManager.IMPORTANCE_LOW),
        )
        try {
            val notice = notification("Готовлю фоновое распознавание…")
            if (Build.VERSION.SDK_INT >= 30) startForeground(NOTIFICATION, notice, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
            else startForeground(NOTIFICATION, notice)
        } catch (_: SecurityException) {
            stopSelf()
            return START_NOT_STICKY
        }
        mutableStatus.value = "Готовлю фоновое распознавание…"
        if (chat.speak) {
            tts = TextToSpeech(this) { result -> ttsReady.complete(result == TextToSpeech.SUCCESS) }
        }
        listening = scope.launch {
            try {
                withTimeoutOrNull(30 * 60 * 1000L) { capture(modelPath.absolutePath, language) }
            } catch (_: CancellationException) {
                throw CancellationException()
            } catch (_: Exception) {
                report("Фоновый микрофон остановлен. Проверьте разрешение и пакет речи.")
                delay(2400)
            } finally { stopSelf() }
        }
        return START_NOT_STICKY
    }

    private fun notification(message: String): Notification {
        val flags = PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java).setAction(SHOW_COMPANION), flags)
        val stop = PendingIntent.getService(this, 1, Intent(this, WakeService::class.java).setAction(STOP), flags)
        return Notification.Builder(this, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle(getString(R.string.app_name) + " · " + labels.text("Микрофон").lowercase())
            .setContentText(labels.text(message))
            .setStyle(Notification.BigTextStyle().bigText(labels.text(message)))
            .setContentIntent(open)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .addAction(Notification.Action.Builder(null, labels.text("Остановить"), stop).build())
            .build()
    }

    private fun report(message: String) {
        mutableStatus.value = message
        getSystemService(NotificationManager::class.java).notify(NOTIFICATION, notification(message))
    }

    @SuppressLint("MissingPermission")
    private suspend fun capture(modelPath: String, language: WakeLanguage) = withContext(Dispatchers.IO) {
        val sampleRate = 16000
        val russian = language == WakeLanguage.Russian
        val waiting = if (russian) WAITING else WAITING_EN
        val callGrammar = JSONArray(language.callPhrases + "[unk]").toString()
        val keyguard = getSystemService(KeyguardManager::class.java)
        val power = getSystemService(PowerManager::class.java)
        val minimum = AudioRecord.getMinBufferSize(sampleRate, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        require(minimum > 0)
        Model(modelPath).use { model ->
            Recognizer(model, sampleRate.toFloat(), callGrammar).use { wake ->
                Recognizer(model, sampleRate.toFloat()).use { speech ->
                    val microphone = AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, sampleRate,
                        AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(sampleRate * 2, minimum))
                    val echo = runCatching { if (AcousticEchoCanceler.isAvailable()) AcousticEchoCanceler.create(microphone.audioSessionId) else null }.getOrNull()
                    runCatching { echo?.enabled = true }
                    record = microphone
                    try {
                        check(microphone.state == AudioRecord.STATE_INITIALIZED)
                        ensureActive()
                        microphone.startRecording()
                        check(microphone.recordingState == AudioRecord.RECORDSTATE_RECORDING)
                        report(waiting)
                        val samples = ShortArray(1600)
                        var deadline = 0L
                        var continuousUntil = 0L
                        var continuousEnd = 0L
                        var nextLockCheck = 0L
                        var stopCandidate = false
                        fun beginContinuous(now: Long) {
                            val changingGrammar = continuousUntil == 0L
                            continuousUntil = now + 120_000L
                            continuousEnd = now + 600_000L
                            deadline = 0
                            handsFree.value = true
                            stopCandidate = false
                            speech.reset()
                            wake.reset()
                            if (changingGrammar && russian) wake.setGrammar(STOP_GRAMMAR)
                            report(HANDS_FREE)
                        }
                        while (isActive) {
                            val now = SystemClock.elapsedRealtime()
                            if (startContinuous) {
                                startContinuous = false
                                beginContinuous(now)
                            }
                            val locked = continuousUntil != 0L && now >= nextLockCheck &&
                                (!power.isInteractive || keyguard.isKeyguardLocked)
                            if (now >= nextLockCheck) nextLockCheck = now + 1000L
                            if (continuousUntil != 0L && (now >= minOf(continuousUntil, continuousEnd) || locked)) {
                                continuousUntil = 0L
                                handsFree.value = false
                                if (!ordinaryWake) return@withContext
                                wake.reset()
                                if (russian) wake.setGrammar(callGrammar)
                                speech.reset()
                                report(waiting)
                            }
                            if (deadline != 0L && now >= deadline) {
                                deadline = 0L
                                speech.reset()
                                wake.reset()
                                report(waiting)
                            }
                            val count = microphone.read(samples, 0, samples.size, AudioRecord.READ_NON_BLOCKING)
                            check(count >= 0)
                            if (count < 1) { delay(25); continue }
                            if (russian && continuousUntil != 0L && wake.acceptWaveForm(samples, count)) {
                                stopCandidate = DeviceCommandParser.parse(JSONObject(wake.result).optString("text")) ==
                                    DeviceCommand.StopHandsFree
                            }
                            if (deadline == 0L && continuousUntil == 0L) {
                                if (wake.acceptWaveForm(samples, count)) {
                                    val word = JSONObject(wake.result).optString("text")
                                    if (word in language.callPhrases) {
                                        deadline = now + 8000
                                        speech.reset()
                                        report("Скажите просьбу")
                                        runCatching { android.media.ToneGenerator(android.media.AudioManager.STREAM_MUSIC, 45).let { tone ->
                                            tone.startTone(android.media.ToneGenerator.TONE_PROP_BEEP, 100)
                                            try { delay(120) } finally { tone.release() }
                                        } }
                                    }
                                }
                            } else if (speech.acceptWaveForm(samples, count)) {
                                val question = JSONObject(speech.result).optString("text").trim().take(500)
                                // The restricted decoder can hear "стоп" inside unrelated phrases.
                                // Confirm only the isolated near-match from the full utterance.
                                if (continuousUntil != 0L && stopCandidate && question.equals("топ", ignoreCase = true)) {
                                    return@withContext
                                }
                                if (continuousUntil != 0L) {
                                    stopCandidate = false
                                    wake.reset()
                                }
                                if (question.isNotEmpty()) {
                                    val device = DeviceCommandParser.parse(question, TikTokVoiceService.foreground())
                                    if (device == DeviceCommand.EnableHandsFree) {
                                        beginContinuous(now)
                                        continue
                                    }
                                    if (device == DeviceCommand.StopHandsFree) {
                                        if (continuousUntil != 0L) return@withContext
                                        deadline = 0
                                        wake.reset()
                                        report(waiting)
                                        continue
                                    }
                                    if (continuousUntil != 0L && device == null) continue
                                    if (continuousUntil != 0L) continuousUntil = now + 120_000L
                                    var paused = false
                                    try {
                                        if (device != null) {
                                            val reply = if (keyguard.isDeviceLocked) {
                                                "Разблокируйте телефон и повторите команду."
                                            } else {
                                                deferredLaunch = false
                                                val result = devices.perform(device)
                                                if (deferredLaunch) "Нажмите на уведомление Shelter, чтобы продолжить." else result
                                            }
                                            if (reply.isNotBlank()) {
                                                microphone.stop()
                                                paused = true
                                                val translated = labels.text(reply)
                                                report(reply)
                                                if (chat.speak) readReply(translated) else delay(1400)
                                            }
                                        } else {
                                            microphone.stop()
                                            paused = true
                                            answer(question)
                                        }
                                    }
                                    finally {
                                        ensureActive()
                                        deadline = 0L
                                        if (paused) {
                                            wake.reset()
                                            speech.reset()
                                            microphone.startRecording()
                                        }
                                        report(if (continuousUntil != 0L) HANDS_FREE else waiting)
                                    }
                                }
                            }
                        }
                    } finally {
                        record = null
                        runCatching { microphone.stop() }
                        echo?.release()
                        microphone.release()
                    }
                }
            }
        }
    }

    private fun openFromBackground(intent: Intent, title: String): Boolean {
        if (CompanionOverlay.activityVisible.value) {
            return runCatching { startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }.isSuccess
        }
        val manager = getSystemService(NotificationManager::class.java)
        val channel = "shelter_phone_actions"
        manager.createNotificationChannel(NotificationChannel(channel, labels.text("Действия на телефоне"), NotificationManager.IMPORTANCE_DEFAULT))
        if (!manager.areNotificationsEnabled() || manager.getNotificationChannel(channel).importance == NotificationManager.IMPORTANCE_NONE) return false
        val pending = PendingIntent.getActivity(this, 24, intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_CANCEL_CURRENT or PendingIntent.FLAG_ONE_SHOT)
        manager.notify(24, Notification.Builder(this, channel).setSmallIcon(android.R.drawable.ic_menu_directions)
            .setContentTitle(labels.text(title)).setContentText(labels.text("Нажмите, чтобы открыть."))
            .setContentIntent(pending).setAutoCancel(true).setTimeoutAfter(30_000).build())
        deferredLaunch = true
        return true
    }

    private suspend fun answer(question: String) {
        val mode = chat.mode
        val historyScope = chat.historyScope
        report("Обрабатываю просьбу…")
        try {
            if (mode == "pc") {
                val base = chat.base
                val token = chat.token
                val request = UUID.randomUUID().toString()
                val lan = chat.lan
                val voiced = chat.speak
                require(token.isNotBlank()) { "Подключите компьютер в приложении." }
                val body = JSONObject().put("text", question).put("audio", voiced).put("request_id", request)
                pc.json(base, "/api/ask", token, body, lan)
                if (voiced) {
                    report("Озвучиваю ответ…")
                    val audio = sound.play(base, token, request, lan) { report("Ответ ПК доступен в приложении.") }
                    try { withTimeoutOrNull(35_000) { audio.join() } } finally { sound.stop() }
                }
            } else {
                val facts = db.facts().joinToString("\n") { it.second }.take(750)
                val reply = commands.answer(question) ?: chat.reply(mode, question, db.recent(historyScope, 8), facts)
                require(reply.isNotBlank()) { "Модель не вернула текст." }
                db.add(historyScope, "user", question)
                db.add(historyScope, "assistant", reply)
                if (chat.speak) {
                    report("Озвучиваю ответ…")
                    readReply(reply)
                }
            }
        } catch (error: CancellationException) {
            throw error
        } catch (_: Exception) {
            report("Не удалось ответить. Проверьте выбранный режим.")
            delay(1800)
        }
    }

    private suspend fun readReply(text: String) = withContext(Dispatchers.Main) {
        val voice = tts ?: return@withContext
        if (withTimeoutOrNull(4000) { ttsReady.await() } != true) return@withContext
        if (!voice.configureVoice(chat.voiceLocale, chat.mode == "local")) return@withContext
        val done = CompletableDeferred<Unit>()
        voice.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(utteranceId: String?) = Unit
            override fun onDone(utteranceId: String?) { done.complete(Unit) }
            @Deprecated("System callback")
            override fun onError(utteranceId: String?) { done.complete(Unit) }
        })
        if (voice.speak(text.take(1000), TextToSpeech.QUEUE_FLUSH, null, "wake-reply") == TextToSpeech.SUCCESS) {
            try { withTimeoutOrNull(20_000) { done.await() } } finally { voice.stop() }
        }
    }

    override fun onDestroy() {
        val previous = listening
        scope.cancel()
        overlay.hide()
        chat.cancel()
        pc.cancel()
        sound.close()
        runCatching { record?.stop() }
        tts?.shutdown()
        getSystemService(NotificationManager::class.java).cancel(24)
        stopForeground(STOP_FOREGROUND_REMOVE)
        mutableStatus.value = ""
        CoroutineScope(Dispatchers.IO).launch {
            previous?.join()
            chat.closeLocal()
            db.close()
        }
        super.onDestroy()
    }
}
