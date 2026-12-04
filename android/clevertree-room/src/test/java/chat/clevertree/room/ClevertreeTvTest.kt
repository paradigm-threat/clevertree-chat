package chat.clevertree.room

import android.view.KeyEvent
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ClevertreeTvTest {
    @Test
    fun mediaCommandForKey_mapsTransport() {
        assertEquals(
            "playpause",
            ClevertreeTv.mediaCommandForKey(KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE, KeyEvent.ACTION_DOWN),
        )
        assertEquals(
            "next",
            ClevertreeTv.mediaCommandForKey(KeyEvent.KEYCODE_MEDIA_NEXT, KeyEvent.ACTION_DOWN),
        )
        assertEquals(
            "prev",
            ClevertreeTv.mediaCommandForKey(KeyEvent.KEYCODE_MEDIA_PREVIOUS, KeyEvent.ACTION_DOWN),
        )
        assertNull(
            ClevertreeTv.mediaCommandForKey(KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE, KeyEvent.ACTION_UP),
        )
        assertNull(ClevertreeTv.mediaCommandForKey(KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.ACTION_DOWN))
        assertEquals(
            "scale",
            ClevertreeTv.mediaCommandForKey(KeyEvent.KEYCODE_PROG_BLUE, KeyEvent.ACTION_DOWN),
        )
        assertEquals(
            "spu",
            ClevertreeTv.mediaCommandForKey(KeyEvent.KEYCODE_CAPTIONS, KeyEvent.ACTION_DOWN),
        )
        assertEquals(
            "spu",
            ClevertreeTv.mediaCommandForKey(KeyEvent.KEYCODE_PROG_GREEN, KeyEvent.ACTION_DOWN),
        )
        assertEquals(
            "spu",
            ClevertreeTv.mediaCommandForKey(KeyEvent.KEYCODE_INFO, KeyEvent.ACTION_DOWN),
        )
    }

    @Test
    fun mediaCommandForKey_cinemaDpad() {
        assertEquals(
            "prev",
            ClevertreeTv.mediaCommandForKey(
                KeyEvent.KEYCODE_DPAD_LEFT,
                KeyEvent.ACTION_DOWN,
                cinemaActive = true,
            ),
        )
        assertEquals(
            "next",
            ClevertreeTv.mediaCommandForKey(
                KeyEvent.KEYCODE_DPAD_RIGHT,
                KeyEvent.ACTION_DOWN,
                cinemaActive = true,
            ),
        )
        assertEquals(
            "playpause",
            ClevertreeTv.mediaCommandForKey(
                KeyEvent.KEYCODE_DPAD_CENTER,
                KeyEvent.ACTION_DOWN,
                cinemaActive = true,
            ),
        )
        assertEquals(
            "stop",
            ClevertreeTv.mediaCommandForKey(
                KeyEvent.KEYCODE_BACK,
                KeyEvent.ACTION_DOWN,
                cinemaActive = true,
            ),
        )
        assertEquals(
            "chrome_up",
            ClevertreeTv.mediaCommandForKey(
                KeyEvent.KEYCODE_DPAD_UP,
                KeyEvent.ACTION_DOWN,
                cinemaActive = true,
            ),
        )
        assertEquals(
            "chrome_down",
            ClevertreeTv.mediaCommandForKey(
                KeyEvent.KEYCODE_DPAD_DOWN,
                KeyEvent.ACTION_DOWN,
                cinemaActive = true,
            ),
        )
        assertNull(
            ClevertreeTv.mediaCommandForKey(
                KeyEvent.KEYCODE_DPAD_UP,
                KeyEvent.ACTION_DOWN,
                cinemaActive = false,
            ),
        )
        assertNull(
            ClevertreeTv.mediaCommandForKey(
                KeyEvent.KEYCODE_DPAD_LEFT,
                KeyEvent.ACTION_DOWN,
                cinemaActive = false,
            ),
        )
        assertNull(
            ClevertreeTv.mediaCommandForKey(
                KeyEvent.KEYCODE_BACK,
                KeyEvent.ACTION_DOWN,
                cinemaActive = false,
            ),
        )
    }

    @Test
    fun isVoiceAssistKey() {
        assertTrue(ClevertreeTv.isVoiceAssistKey(KeyEvent.KEYCODE_SEARCH))
        assertTrue(ClevertreeTv.isVoiceAssistKey(KeyEvent.KEYCODE_VOICE_ASSIST))
        assertFalse(ClevertreeTv.isVoiceAssistKey(KeyEvent.KEYCODE_DPAD_CENTER))
    }
}
