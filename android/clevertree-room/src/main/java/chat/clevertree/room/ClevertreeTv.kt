package chat.clevertree.room

import android.app.UiModeManager
import android.content.Context
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.view.KeyEvent

/** TV / leanback helpers for the embeddable room WebView. */
object ClevertreeTv {
    fun isTelevision(context: Context): Boolean {
        val ui = context.getSystemService(Context.UI_MODE_SERVICE) as? UiModeManager
        if (ui != null && ui.currentModeType == Configuration.UI_MODE_TYPE_TELEVISION) {
            return true
        }
        val pm = context.packageManager
        return pm.hasSystemFeature(PackageManager.FEATURE_LEANBACK) ||
            pm.hasSystemFeature("android.software.leanback")
    }

    /**
     * Map hardware keys to room JS [CleverTreeRoom.tvMediaCommand] names.
     * When [cinemaActive], D-pad drives native cinema: L/R seek (or chrome nav when
     * the bar is open), Up/Down open the transport UI, Center play/pause or activate,
     * Back dismisses chrome then stops.
     * Returns null when the key should fall through to the WebView.
     */
    fun mediaCommandForKey(
        keyCode: Int,
        action: Int,
        cinemaActive: Boolean = false,
    ): String? {
        if (action != KeyEvent.ACTION_DOWN) return null
        if (cinemaActive) {
            when (keyCode) {
                KeyEvent.KEYCODE_DPAD_LEFT -> return "prev"
                KeyEvent.KEYCODE_DPAD_RIGHT -> return "next"
                KeyEvent.KEYCODE_DPAD_UP -> return "chrome_up"
                KeyEvent.KEYCODE_DPAD_DOWN -> return "chrome_down"
                KeyEvent.KEYCODE_DPAD_CENTER,
                KeyEvent.KEYCODE_ENTER,
                -> return "playpause"
                KeyEvent.KEYCODE_BACK -> return "stop"
            }
        }
        return when (keyCode) {
            KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE,
            KeyEvent.KEYCODE_MEDIA_PLAY,
            KeyEvent.KEYCODE_MEDIA_PAUSE,
            -> "playpause"
            KeyEvent.KEYCODE_MEDIA_NEXT -> "next"
            KeyEvent.KEYCODE_MEDIA_PREVIOUS -> "prev"
            KeyEvent.KEYCODE_MEDIA_STOP -> "stop"
            /* Aspect / zoom on many TV remotes — Fit ↔ Fill while cinema is up. */
            KeyEvent.KEYCODE_ZOOM_IN,
            KeyEvent.KEYCODE_ZOOM_OUT,
            KeyEvent.KEYCODE_TV_ZOOM_MODE,
            KeyEvent.KEYCODE_PROG_BLUE,
            -> "scale"
            /* Captions / green / info — cycle Spu Off ↔ tracks. */
            KeyEvent.KEYCODE_CAPTIONS,
            KeyEvent.KEYCODE_PROG_GREEN,
            KeyEvent.KEYCODE_INFO,
            -> "spu"
            else -> null
        }
    }

    fun isVoiceAssistKey(keyCode: Int): Boolean =
        keyCode == KeyEvent.KEYCODE_SEARCH ||
            keyCode == KeyEvent.KEYCODE_VOICE_ASSIST ||
            keyCode == KeyEvent.KEYCODE_ASSIST
}
