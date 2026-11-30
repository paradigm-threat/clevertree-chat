package chat.clevertree.room

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ClevertreeRoomConfigTest {
    @Test
    fun assetUrl_includesApiChannelAndTitle() {
        val url =
            ClevertreeRoomConfig(
                apiBase = "https://intake.myproblem.app/",
                channel = "#ga-general",
                title = "MyProblem Georgia",
            ).assetUrl()

        assertTrue(
            url.startsWith(
                "https://appassets.androidplatform.net/assets/clevertree-room/live.html?",
            ),
        )
        assertTrue(url.contains("channel=%23ga-general"))
        assertTrue(url.contains("api=https%3A%2F%2Fintake.myproblem.app"))
        assertTrue(url.contains("title=MyProblem%20Georgia"))
        assertFalse(url.contains("seed"))
    }

    @Test
    fun assetUrl_encodesOptionalFields() {
        val url =
            ClevertreeRoomConfig(
                apiBase = "https://api.clevertree.chat",
                channel = "#web",
                title = "Clevertree",
                collection = "demo-col",
                topic = "2",
                theme = "dark",
                aiOpen = true,
                surface = "side",
                tv = true,
                lang = "he",
                dir = "rtl",
            ).assetUrl()

        assertTrue(url.contains("collection=demo-col"))
        assertTrue(url.contains("topic=2"))
        assertTrue(url.contains("theme=dark"))
        assertTrue(url.contains("ai=1"))
        assertTrue(url.contains("surface=side"))
        assertTrue(url.contains("shell=android"))
        assertTrue(url.contains("tv=1"))
        assertTrue(url.contains("lang=he"))
        assertTrue(url.contains("dir=rtl"))
    }

    @Test
    fun assetUrl_omitsTvWhenFalse() {
        val url = ClevertreeRoomConfig(tv = false).assetUrl()
        assertFalse(url.contains("tv="))
    }

    @Test
    fun assetUrl_ignoresInvalidTheme() {
        val url =
            ClevertreeRoomConfig(
                theme = "neon",
            ).assetUrl()
        assertFalse(url.contains("theme="))
    }

    @Test
    fun assetPath_isStable() {
        assertEquals("clevertree-room/live.html", ClevertreeRoomConfig().assetPath())
    }

    @Test
    fun assetUrl_defaultLangDefersToSavedPreference() {
        val url = ClevertreeRoomConfig(defaultLang = "he").assetUrl()
        assertTrue(url.contains("defaultLang=he"))
        assertFalse(url.contains("&lang="))
    }

    @Test
    fun assetUrl_explicitLangBeatsDefaultLang() {
        val url = ClevertreeRoomConfig(lang = "en", defaultLang = "he").assetUrl()
        assertTrue(url.contains("lang=en"))
        assertFalse(url.contains("defaultLang="))
    }

    @Test
    fun assetUrl_autoDetectsDeviceLangWhenBlank() {
        val url = ClevertreeRoomConfig().assetUrl()
        val expected = ClevertreeRoomConfig().effectiveLang()
        if (expected.isNotBlank()) {
            assertTrue(url.contains("lang=$expected"))
        }
    }
}
