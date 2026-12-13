package ru.jarvis.assistant

import org.junit.Assert.*
import org.junit.Test

class DeviceCommandTest {
    @Test fun resolvesPhoneCommandsWithoutAConversationProvider() {
        assertEquals(DeviceCommand.OpenApp("тик ток"), DeviceCommandParser.parse("Джарвис, открой Тик Ток."))
        assertEquals(DeviceCommand.Wifi(false), DeviceCommandParser.parse("Turn off Wi-Fi"))
        assertEquals(DeviceCommand.Bluetooth(true), DeviceCommandParser.parse("Включи блютус"))
        assertEquals(DeviceCommand.Brightness(37), DeviceCommandParser.parse("Сделай яркость на тридцать семь процентов"))
        assertEquals(DeviceCommand.Volume(53), DeviceCommandParser.parse("Set volume to fifty-three percent"))
        assertEquals(DeviceCommand.Volume(-1, relative = true), DeviceCommandParser.parse("Тише!"))
        assertNull(DeviceCommandParser.parse("Громкость 900"))
        assertNull(DeviceCommandParser.parse("Скажи, как изменить громкость"))
    }

    @Test fun confinesShortVideoCommandsToTikTokAndDoesNotInterpretAmbientSentences() {
        assertNull(DeviceCommandParser.parse("дальше"))
        assertEquals(DeviceCommand.TikTok(VideoAction.NEXT), DeviceCommandParser.parse("дальше", videoForeground = true))
        assertEquals(DeviceCommand.TikTok(VideoAction.LIKE), DeviceCommandParser.parse("Jarvis like", videoForeground = true))
        assertEquals(DeviceCommand.TikTok(VideoAction.LIKE), DeviceCommandParser.parse("Jar vis like", videoForeground = true))
        assertNull(DeviceCommandParser.parse("Jarvis like"))
        assertNull(DeviceCommandParser.parse("I would like to watch this video", videoForeground = true))
        assertEquals(DeviceCommand.TikTok(VideoAction.FAVORITE), DeviceCommandParser.parse("Добавь в избранное в ТикТоке"))
        assertEquals(DeviceCommand.TikTok(VideoAction.REPOST), DeviceCommandParser.parse("repost in TikTok"))
        assertEquals(DeviceCommand.TikTok(VideoAction.REPOST), DeviceCommandParser.parse("Сделай перепост", videoForeground = true))
        assertNull(DeviceCommandParser.parse("в этом смешном ролике много лайков", videoForeground = true))
        assertEquals(DeviceCommand.StopHandsFree, DeviceCommandParser.parse("Стоп", videoForeground = true))
    }

    @Test fun handsFreeCannotExecuteUnrelatedPhoneCommandsOrActOutsideTheFeed() {
        for (phrase in listOf("выключи звук", "громкость 90", "открой Telegram", "яркость 0", "hands free")) {
            assertNull(DeviceCommandParser.handsFree(phrase, true))
        }
        assertNull(DeviceCommandParser.handsFree("лайк в тиктоке", false))
        assertNull(DeviceCommandParser.handsFree("дальше", false))
        assertEquals(DeviceCommand.StopHandsFree, DeviceCommandParser.handsFree("стоп", false))
        assertEquals(DeviceCommand.TikTok(VideoAction.NEXT), DeviceCommandParser.handsFree("дальше", true))
        assertEquals(DeviceCommand.TikTok(VideoAction.PREVIOUS), DeviceCommandParser.handsFree("previous", true))
    }
}
