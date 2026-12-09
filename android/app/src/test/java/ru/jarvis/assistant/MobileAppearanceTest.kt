package ru.jarvis.assistant

import org.junit.Assert.*
import org.junit.Test

class MobileAppearanceTest {
    @Test fun persistedThemeIdsAndEarlierVariantsRemainReadable() {
        assertEquals(3, MobileThemeArt.entries.size)
        assertSame(MobileThemeArt.GLASS, MobileThemeArt.fromPreference("glass"))
        for (old in listOf("aurora", "nebula", "cosmos", "eclipse", "space")) {
            assertSame(MobileThemeArt.ECLIPSE, MobileThemeArt.fromPreference(old))
        }
        for (old in listOf(null, "light", "system", "dark", "missing")) {
            assertSame(MobileThemeArt.CLASSIC, MobileThemeArt.fromPreference(old))
        }
    }

    @Test fun desktopAccentDefaultsAndExplicitSelectionsAreStable() {
        val desktopHues = listOf("cyan" to 194f, "blue" to 214f, "violet" to 262f, "green" to 152f, "amber" to 36f, "rose" to 338f)
        assertEquals(desktopHues, MobileAccent.entries.map { it.id to it.hue })
        assertSame(MobileAccent.CYAN, MobileAccent.fromPreference(null))
        assertSame(MobileAccent.CYAN, MobileAccent.fromPreference("unknown"))
        for ((key, _) in desktopHues) {
            assertEquals(MobileAccent.fromPreference(key).brightColor(), MobileAppearance.resolve("dark", key).accent)
        }
        assertEquals(MobileAppearance.resolve("dark", "cyan"), MobileAppearance.resolve("dark", null))
        assertEquals(6, desktopHues.map { MobileAppearance.resolve("dark", it.first).accent }.distinct().size)
        assertEquals(MobileAppearance.resolve("glass", "cyan"), MobileAppearance.resolve("glass", "rose"))
        assertEquals(MobileAppearance.resolve("space", "cyan"), MobileAppearance.resolve("space", "rose"))
    }

    @Test fun textAndAccentButtonsHaveReadableContrast() {
        for (art in MobileThemeArt.entries) for (choice in MobileAccent.entries) {
            val p = MobileAppearance.resolve(art.id, choice.id)
            assertTrue("accent button on $art", contrastRatio(p.accent, p.accentInk) >= 4.5)
            val bounds = listOf(p.background, composite(p.panel, 0xffc7b9d1.toInt()), p.tintedPanel(34))
            for (bg in bounds) for (text in listOf(p.ink, p.secondary, p.accent)) {
                assertTrue("foreground on $art with ${choice.id}", contrastRatio(text, bg) >= 4.5)
            }
        }
    }
}
