package chat.clevertree.room

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Test

class ClevertreeSmbLocatorTest {
    @Test
    fun parseLocator_ok() {
        val p = ClevertreeSmb.parseLocator("smb://nas.local/Movies/Film.mkv")
        assertNotNull(p)
        assertEquals("nas.local", p!!.host)
        assertEquals("Movies", p.share)
        assertEquals("/Film.mkv", p.path)
    }

    @Test
    fun parseLocator_nested() {
        val p = ClevertreeSmb.parseLocator("smb://10.0.0.5/media/tv/show/s01e01.mp4")
        assertNotNull(p)
        assertEquals("10.0.0.5", p!!.host)
        assertEquals("media", p.share)
        assertEquals("/tv/show/s01e01.mp4", p.path)
    }

    @Test
    fun parseLocator_rejectsHttp() {
        assertNull(ClevertreeSmb.parseLocator("https://cdn.example/x.mp4"))
    }
}
