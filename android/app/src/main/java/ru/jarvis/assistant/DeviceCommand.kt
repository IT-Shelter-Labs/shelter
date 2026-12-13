package ru.jarvis.assistant

import java.util.Locale

internal sealed interface DeviceCommand {
    data class OpenApp(val name: String) : DeviceCommand
    data class Volume(val percent: Int, val relative: Boolean = false) : DeviceCommand
    data class Brightness(val percent: Int) : DeviceCommand
    data class Bluetooth(val enabled: Boolean) : DeviceCommand
    data class Wifi(val enabled: Boolean) : DeviceCommand
    data class TikTok(val action: VideoAction) : DeviceCommand
    data object EnableHandsFree : DeviceCommand
    data object StopHandsFree : DeviceCommand
    data object OpenSettings : DeviceCommand
}

internal enum class VideoAction { NEXT, PREVIOUS, LIKE, FAVORITE, SHARE, REPOST }

internal fun commandWords(raw: String): String = raw.lowercase(Locale.ROOT).replace('ё', 'е')
    .replace(Regex("[^\\p{L}\\p{N}\\s]"), " ").trim().replace(Regex("\\s+"), " ")

internal object DeviceCommandParser {
    private val open = Regex("^(?:открой|запусти|open|launch)(?: приложение| the app)? (.{1,70})$")
    private val level = Regex("^(?:(?:поставь|установи|сделай|set) )?(громкость|звук|яркость|volume|brightness)(?: на| to)? (.+)$")
    private val radio = Regex("^(включи|выключи|enable|disable|turn on|turn off) (wi fi|wifi|вай фай|вайфай|bluetooth|блютуз|блютус)$")
    private val units = listOf("ноль", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять",
        "десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать", "шестнадцать",
        "семнадцать", "восемнадцать", "девятнадцать")
    private val tens = listOf("двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят", "восемьдесят", "девяносто")
    private val englishUnits = listOf("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
        "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen")
    private val englishTens = listOf("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
    private val video = mapOf(
        VideoAction.NEXT to setOf("дальше", "следующий", "следующий ролик", "next", "next video", "листай", "пролистай"),
        VideoAction.PREVIOUS to setOf("назад", "предыдущий", "предыдущий ролик", "previous", "previous video"),
        VideoAction.LIKE to setOf("лайк", "поставь лайк", "лайкни", "like", "like this"),
        VideoAction.FAVORITE to setOf("в избранное", "добавь в избранное", "сохрани ролик", "favorite", "save to favorites"),
        VideoAction.SHARE to setOf("поделись", "поделись роликом", "share", "share this video"),
        VideoAction.REPOST to setOf("репост", "сделай репост", "репостни", "перепост", "сделай перепост", "перепости", "repost", "repost this"),
    )
    private val explicitVideo = Regex("(?:^| )(?:в |in )?(?:тик токе|тиктоке|тик ток|тикток|tiktok)(?: |$)")

    // Only a deliberate wake invocation may control the phone outside video mode.
    fun handsFree(raw: String, videoForeground: Boolean): DeviceCommand? {
        val command = parse(raw, videoForeground)
        return when {
            command == DeviceCommand.StopHandsFree -> command
            videoForeground && command is DeviceCommand.TikTok -> command
            else -> null
        }
    }

    fun parse(raw: String, videoForeground: Boolean = false): DeviceCommand? {
        val query = commandWords(raw).removePrefix("джарвис ").removePrefix("jarvis ").removePrefix("jar vis ")
        if (query in setOf("стоп", "останови управление", "выключи непрерывное управление", "stop", "stop hands free")) return DeviceCommand.StopHandsFree
        if (query in setOf("непрерывное управление", "включи непрерывное управление", "управляй тик током", "управляй тиктоком", "hands free", "start hands free")) return DeviceCommand.EnableHandsFree
        if (query in setOf("открой настройки", "настройки телефона", "open settings")) return DeviceCommand.OpenSettings
        if (query in setOf("громче", "volume up", "louder", "прибавь громкость")) return DeviceCommand.Volume(1, true)
        if (query in setOf("тише", "volume down", "quieter", "убавь громкость")) return DeviceCommand.Volume(-1, true)
        if (query in setOf("выключи звук", "mute", "mute volume")) return DeviceCommand.Volume(0)
        radio.matchEntire(query)?.destructured?.let { (verb, radioName) ->
            val enabled = verb in setOf("включи", "enable", "turn on")
            return if (radioName in setOf("wi fi", "wifi", "вай фай", "вайфай")) DeviceCommand.Wifi(enabled) else DeviceCommand.Bluetooth(enabled)
        }
        level.matchEntire(query)?.destructured?.let { (kind, rawPercent) ->
            val value = percent(rawPercent) ?: return null
            return if (kind in setOf("яркость", "brightness")) DeviceCommand.Brightness(value) else DeviceCommand.Volume(value)
        }
        open.matchEntire(query)?.let { return DeviceCommand.OpenApp(it.groupValues[1]) }
        if (videoForeground || explicitVideo.containsMatchIn(query)) {
            val action = explicitVideo.replace(query, " ").trim()
            return video.entries.firstOrNull { action in it.value }?.let { DeviceCommand.TikTok(it.key) }
        }
        return null
    }

    private fun percent(raw: String): Int? {
        val text = raw.replace(Regex(" (?:процент(?:ов|а)?|percent)$"), "")
        text.toIntOrNull()?.let { return it.takeIf { value -> value in 0..100 } }
        if (text in setOf("сто", "one hundred", "hundred")) return 100
        for ((small, large) in listOf(units to tens, englishUnits to englishTens)) {
            small.indexOf(text).takeIf { it >= 0 }?.let { return it }
            val words = text.split(" ")
            val decade = large.indexOf(words.first())
            if (decade >= 0) {
                if (words.size == 1) return (decade + 2) * 10
                val unit = small.indexOf(words.last())
                if (words.size == 2 && unit in 1..9) return (decade + 2) * 10 + unit
            }
        }
        return null
    }
}
