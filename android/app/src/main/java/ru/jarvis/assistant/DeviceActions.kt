package ru.jarvis.assistant

import android.Manifest
import android.app.Activity
import android.bluetooth.BluetoothAdapter
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioManager
import android.net.Uri
import android.os.Build
import android.provider.Settings

internal class DeviceActions(
    private val context: Context,
    private val open: (Intent, String) -> Boolean = { intent, _ ->
        runCatching {
            if (context !is Activity) intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            context.startActivity(intent)
        }.isSuccess
    },
    private val requestBluetooth: (() -> Unit)? = null,
) {
    private val labels = MobileLabels(context)

    suspend fun perform(command: DeviceCommand): String = try {
        when (command) {
            is DeviceCommand.OpenApp -> launch(command.name)
            is DeviceCommand.Volume -> volume(command)
            is DeviceCommand.Brightness -> brightness(command.percent)
            is DeviceCommand.Bluetooth -> bluetooth(command.enabled)
            is DeviceCommand.Wifi -> system(
                if (Build.VERSION.SDK_INT >= 29) Settings.Panel.ACTION_WIFI else Settings.ACTION_WIFI_SETTINGS,
                if (command.enabled) "Включите Wi-Fi в системной панели." else "Выключите Wi-Fi в системной панели.",
            )
            DeviceCommand.OpenSettings -> system(Settings.ACTION_SETTINGS, "Открываю настройки Android.")
            is DeviceCommand.TikTok -> TikTokVoiceService.perform(command.action)
            DeviceCommand.EnableHandsFree, DeviceCommand.StopHandsFree -> "Режим управления доступен в разделе «Команды»."
        }
    } catch (_: SecurityException) {
        "Android ограничил это действие. Проверьте разрешения."
    } catch (_: IllegalArgumentException) {
        "На этом телефоне действие недоступно."
    }

    private fun volume(command: DeviceCommand.Volume): String {
        val audio = context.getSystemService(AudioManager::class.java)
        if (audio.isVolumeFixed) return "Громкость меняется на подключённом устройстве."
        val stream = AudioManager.STREAM_MUSIC
        val max = audio.getStreamMaxVolume(stream)
        val min = if (Build.VERSION.SDK_INT >= 28) audio.getStreamMinVolume(stream) else 0
        val level = if (command.relative) audio.getStreamVolume(stream) + command.percent else
            min + ((max - min) * command.percent + 50) / 100
        audio.setStreamVolume(stream, level.coerceIn(min, max), AudioManager.FLAG_SHOW_UI)
        val actual = if (max == min) 0 else (audio.getStreamVolume(stream) - min) * 100 / (max - min)
        return labels.text("Громкость медиа") + " · $actual%"
    }

    private fun brightness(percent: Int): String {
        if (!Settings.System.canWrite(context)) {
            return system(Settings.ACTION_MANAGE_WRITE_SETTINGS, "Разрешите Shelter менять яркость, затем повторите команду.", Uri.parse("package:" + context.packageName))
        }
        // Keep adaptive brightness as the user left it.
        val value = (percent * 255 / 100).coerceIn(1, 255)
        return if (Settings.System.putInt(context.contentResolver, Settings.System.SCREEN_BRIGHTNESS, value)) {
            labels.text("Яркость") + " · $percent%"
        } else "Не удалось изменить яркость."
    }

    private fun bluetooth(enabled: Boolean): String {
        if (!enabled) return system(Settings.ACTION_BLUETOOTH_SETTINGS, "Выключите Bluetooth в настройках Android.")
        if (Build.VERSION.SDK_INT >= 31 && context.checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) != PackageManager.PERMISSION_GRANTED) {
            if (requestBluetooth != null) {
                requestBluetooth.invoke()
                return "Разрешите Shelter обращаться к Bluetooth."
            }
            return system(Settings.ACTION_BLUETOOTH_SETTINGS, "Включите Bluetooth в настройках Android.")
        }
        return if (open(Intent(BluetoothAdapter.ACTION_REQUEST_ENABLE), "Включить Bluetooth")) {
            "Подтвердите включение Bluetooth на экране Android."
        } else system(Settings.ACTION_BLUETOOTH_SETTINGS, "Включите Bluetooth в настройках Android.")
    }

    private fun system(action: String, message: String, uri: Uri? = null): String {
        return if (open(Intent(action, uri), message)) message else "Системная панель недоступна на этом телефоне."
    }

    private fun launch(name: String): String {
        val pm = context.packageManager
        val launcher = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val options = pm.queryIntentActivities(launcher, 0)
        val alias = when (name) {
            "тик ток", "тикток", "tik tok", "tiktok" -> "tiktok"
            "ютуб", "ютьюб", "you tube" -> "youtube"
            "телеграм", "телеграмм" -> "telegram"
            "инстаграм", "инстаграмм" -> "instagram"
            "ватсап", "вотсап", "вотс апп", "whats app" -> "whatsapp"
            else -> name
        }
        val standardPackage = when (alias) {
            "tiktok" -> "com.zhiliaoapp.musically"
            "youtube" -> "com.google.android.youtube"
            "telegram" -> "org.telegram.messenger"
            "instagram" -> "com.instagram.android"
            "whatsapp" -> "com.whatsapp"
            else -> null
        }
        val apps = options.filter {
            val info = it.activityInfo
            info.packageName != context.packageName &&
                (info.packageName == standardPackage || commandWords(it.loadLabel(pm).toString()) == alias ||
                    alias == "tiktok" && info.packageName in TikTokVoiceService.PACKAGES)
        }.distinctBy { it.activityInfo.packageName }
        if (apps.isEmpty()) return "Приложение с таким названием не найдено."
        val app = apps.firstOrNull { it.activityInfo.packageName == standardPackage } ?: apps.singleOrNull()
        if (app == null) return "Есть несколько приложений с таким названием. Откройте нужное вручную."
        val intent = launcher.setClassName(app.activityInfo.packageName, app.activityInfo.name)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_RESET_TASK_IF_NEEDED)
        val title = app.loadLabel(pm).toString()
        return if (open(intent, title)) labels.text("Открываю") + " · $title" else "Android не смог открыть приложение."
    }
}
