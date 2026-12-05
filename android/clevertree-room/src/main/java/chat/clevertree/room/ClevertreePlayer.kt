package chat.clevertree.room

import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.webkit.WebView
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import org.json.JSONArray
import org.json.JSONObject
import org.videolan.libvlc.LibVLC
import org.videolan.libvlc.Media
import org.videolan.libvlc.MediaPlayer
import org.videolan.libvlc.interfaces.IMedia
import org.videolan.libvlc.util.VLCVideoLayout
import java.util.concurrent.atomic.AtomicBoolean

/**
 * In-process libVLC cinema player. Full-bleed [VLCVideoLayout] above the room WebView;
 * hides the WebView while active. Scale: Fit (letterbox, default) or Fill (crop/zoom).
 * Tap the surface for a short-lived transport bar (HTML room chrome is asleep).
 */
object ClevertreePlayer {
    private const val TAG = "ClevertreePlayer"
    private const val VLC_UA = "VLC/3.0.21 LibVLC/3.0.21"
    private const val TICK_MS = 500L
    private const val CHROME_HIDE_MS = 4500L
    private const val PREFS = "clevertree_player"
    private const val PREF_SCALE = "video_scale"
    /** Media RTP multicast — distinct from ClevertreeLan control 239.255.77.88:38472 */
    const val RTP_GROUP = "239.255.77.89"
    const val RTP_PORT = 5010
    /**
     * Host display pause on RTP cast start **and** seek — approximates peer
     * remux + network/live-caching without joining our own multicast.
     */
    /** Match peer remux + [RTP_NETWORK_CACHING_MS] so host display isn't ahead. */
    const val HOST_PEER_SYNC_DELAY_MS = 4000L
    /** Close cinema if no video/audio life while expecting playback. */
    const val STALL_EXIT_MS = 30_000L
    /** RTP peer jitter buffer — weak TVs (Hisense/Insignia) drop late video otherwise. */
    const val RTP_NETWORK_CACHING_MS = 4000

    fun rtpUrl(): String = "rtp://$RTP_GROUP:$RTP_PORT"

    /** Fit = entire frame in bounds (letterbox). Fill = crop to fill screen. */
    enum class VideoScale(val wire: String) {
        FIT("fit"),
        FILL("fill"),
        ;

        fun toVlc(): MediaPlayer.ScaleType =
            when (this) {
                FIT -> MediaPlayer.ScaleType.SURFACE_BEST_FIT
                FILL -> MediaPlayer.ScaleType.SURFACE_FILL
            }

        companion object {
            fun fromWire(raw: String?): VideoScale =
                when ((raw ?: "").lowercase()) {
                    "fill", "crop", "zoom" -> FILL
                    else -> FIT
                }

            fun cycle(cur: VideoScale): VideoScale =
                if (cur == FIT) FILL else FIT
        }
    }

    private val mainHandler = Handler(Looper.getMainLooper())
    private var appContext: Context? = null
    private var host: FrameLayout? = null
    private var webView: WebView? = null
    private var videoLayout: VLCVideoLayout? = null
    private var chromeRoot: FrameLayout? = null
    private var chromeBar: LinearLayout? = null
    private var chromeButtons: List<Button> = emptyList()
    private var chromeFocusIndex = 0
    private var playPauseBtn: Button? = null
    private var scaleBtn: Button? = null
    private var spuBtn: Button? = null
    private var timeLabel: TextView? = null
    private var libVLC: LibVLC? = null
    private var mediaPlayer: MediaPlayer? = null
    /** Sidecar LibVLC — RTP remux only (Android libvlc has no stream_out_duplicate). */
    private var rtpLibVLC: LibVLC? = null
    private var rtpMediaPlayer: MediaPlayer? = null

    private var cinemaSleeping = false
    private var chromeVisible = false
    private var active = false
    private var playing = false
    private var ready = false
    private var error = ""
    private var url = ""
    private var fallbackUrl = ""
    private var triedFallback = false
    private var rate = 1f
    private var durationMs = 0L
    private var positionMs = 0L
    private var startMs = 0L
    private var videoScale: VideoScale = VideoScale.FIT
    private var tickRunnable: Runnable? = null
    private var chromeHideRunnable: Runnable? = null
    private val opening = AtomicBoolean(false)
    /** Pending subtitle URLs from play opts (scheme-matched at attach time). */
    private var pendingSrtUrls: List<String> = emptyList()
    private var pendingTrackUrls: List<String> = emptyList()
    private var lastSmbUser = ""
    private var lastSmbPassword = ""
    private var spuTrackId = -1
    private var spuAutoSelected = false
    /** When true, sidecar RTP remux is live for LAN peers. */
    private var rtpBroadcast = false
    /**
     * File/proxy URL used by the sidecar remux (and failsafe restore if primary
     * ever lands on rtp://). Cleared when broadcast stops.
     */
    private var rtpSourceUrl = ""
    /** Primary cinema URL at cast start (file/proxy) — prefer for display restore. */
    private var hostDisplayUrl = ""
    private var hostDelayRunnable: Runnable? = null
    /** Suppress pause/play emits during host display-delay (must not pause LAN peers). */
    private var suppressTransportEmit = false
    /** Wall-clock of last displayed-frame / audio life while cinema is active. */
    private var lastLifeWallMs = 0L
    private var lastLifePosMs = -1L
    private var lastDisplayedPictures = -1
    private var lastPlayedAbuffers = -1
    private var sawVideoPictures = false
    private var stallWatchArmed = false

    private fun prefs(): SharedPreferences? =
        appContext?.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    private fun loadScalePref(): VideoScale =
        VideoScale.fromWire(prefs()?.getString(PREF_SCALE, VideoScale.FIT.wire))

    private fun saveScalePref(scale: VideoScale) {
        prefs()?.edit()?.putString(PREF_SCALE, scale.wire)?.apply()
    }

    fun available(): Boolean =
        try {
            Class.forName("org.videolan.libvlc.LibVLC")
            true
        } catch (_: Throwable) {
            false
        }

    fun isActive(): Boolean = active

    fun attach(
        context: Context,
        hostLayout: FrameLayout,
        roomWebView: WebView,
    ) {
        appContext = context.applicationContext
        host = hostLayout
        webView = roomWebView
        videoScale = loadScalePref()
        Log.i(TAG, "attach available=${available()} scale=${videoScale.wire}")
    }

    fun detach() {
        stopInternal(emit = false)
        releasePlayer()
        host = null
        webView = null
        appContext = null
    }

    fun play(optsJson: String): String {
        val opts =
            try {
                JSONObject(optsJson.ifBlank { "{}" })
            } catch (_: Exception) {
                JSONObject()
            }
        val primary =
            opts.optString("nativeUrl").ifBlank {
                opts.optString("url")
            }.ifBlank {
                opts.optString("src")
            }
        val fallback =
            opts.optString("fallbackUrl").ifBlank {
                opts.optString("httpUrl")
            }.ifBlank {
                opts.optString("src")
            }
        val srtUrls = collectSrtUrls(opts)
        val trackUrls = collectTrackUrls(opts)
        startMs = opts.optLong("startMs", 0L).coerceAtLeast(0L)
        rate = opts.optDouble("rate", 1.0).toFloat().coerceIn(0.25f, 4f)
        rtpBroadcast = opts.optBoolean("rtpBroadcast", false)
        if (primary.isBlank()) {
            return JSONObject().put("ok", false).put("error", "no-url").toString()
        }
        mainHandler.post {
            openMedia(
                primary = primary,
                fallback = if (fallback == primary) "" else fallback,
                srtUrls = srtUrls,
                trackUrls = trackUrls,
                smbUser = opts.optString("smbUser"),
                smbPassword = opts.optString("smbPassword"),
            )
        }
        return JSONObject().put("ok", true).put("pending", true).toString()
    }

    /**
     * Start remux-only RTP multicast via a **sidecar** MediaPlayer.
     * Android libvlc-all ships `stream_out_rtp` but not `stream_out_duplicate`,
     * so local cinema stays on the primary file/proxy; peers tune [rtpUrl].
     * Host does **not** join its own multicast (hairpin often fails → black screen).
     */
    fun startRtpBroadcast(): String {
        if (!active || url.isBlank()) {
            return JSONObject()
                .put("ok", false)
                .put("error", "no_active_media")
                .toString()
        }
        if (rtpBroadcast && rtpMediaPlayer != null) {
            scheduleHostDisplayDelay()
            restoreHostFromRtpIfNeeded()
            return JSONObject()
                .put("ok", true)
                .put("rtp", rtpUrl())
                .put("already", true)
                .put("hostLiveEdge", false)
                .put("hostDisplayDelayMs", HOST_PEER_SYNC_DELAY_MS)
                .toString()
        }
        val primary = url
        val fb = fallbackUrl
        val user = lastSmbUser
        val pass = lastSmbPassword
        val pos = positionMs
        if (!primary.startsWith("rtp://", true)) {
            hostDisplayUrl = primary
        }
        fun run(): Boolean {
            /* Prefer loopback proxy for sidecar so we don't open a second SMB reader. */
            val sidecarSrc =
                if (
                    fb.startsWith("http://127.0.0.1", true) ||
                        fb.startsWith("http://localhost", true)
                ) {
                    fb
                } else {
                    primary
                }
            startRtpSidecar(sidecarSrc, user, pass, pos)
            return rtpBroadcast && rtpMediaPlayer != null
        }
        val ok =
            if (Looper.myLooper() == Looper.getMainLooper()) {
                run()
            } else {
                val box = booleanArrayOf(false)
                val latch = java.util.concurrent.CountDownLatch(1)
                mainHandler.post {
                    try {
                        box[0] = run()
                    } finally {
                        latch.countDown()
                    }
                }
                try {
                    latch.await(12, java.util.concurrent.TimeUnit.SECONDS)
                } catch (_: InterruptedException) {
                }
                box[0]
            }
        if (ok) {
            scheduleHostDisplayDelay()
            return JSONObject()
                .put("ok", true)
                .put("rtp", rtpUrl())
                .put("hostLiveEdge", false)
                .put("hostDisplayDelayMs", HOST_PEER_SYNC_DELAY_MS)
                .toString()
        }
        return JSONObject().put("ok", false).put("error", "rtp_sidecar_failed").toString()
    }

    /**
     * Pause host cinema briefly while sidecar keeps remuxing — no extra RTP,
     * no second webcast. Do not emit pause (would pause peers via watch-together).
     * Re-applied on cast start and on seek while broadcasting.
     */
    private fun scheduleHostDisplayDelay() {
        cancelHostDisplayDelay()
        if (!rtpBroadcast) return
        if (url.startsWith("rtp://", true)) {
            restoreHostFromRtpIfNeeded()
            return
        }
        fun pausePrimarySilent() {
            if (!rtpBroadcast || url.startsWith("rtp://", true)) return
            suppressTransportEmit = true
            try {
                mediaPlayer?.pause()
            } catch (_: Exception) {
            }
            Log.i(TAG, "host display delay ${HOST_PEER_SYNC_DELAY_MS}ms (peers stay on RTP)")
        }
        if (Looper.myLooper() == Looper.getMainLooper()) {
            pausePrimarySilent()
        } else {
            mainHandler.post { pausePrimarySilent() }
        }
        val r =
            Runnable {
                hostDelayRunnable = null
                if (!active || !rtpBroadcast) {
                    suppressTransportEmit = false
                    return@Runnable
                }
                if (url.startsWith("rtp://", true)) {
                    suppressTransportEmit = false
                    restoreHostFromRtpIfNeeded()
                    return@Runnable
                }
                try {
                    mediaPlayer?.play()
                    playing = true
                    noteLife(positionMs)
                    /* Do not emit play — peers were never paused. */
                } catch (e: Exception) {
                    Log.w(TAG, "host display delay resume: ${e.message}")
                } finally {
                    suppressTransportEmit = false
                }
                /* If still stuck paused, one more kick. */
                mainHandler.postDelayed(
                    {
                        if (!rtpBroadcast || !active) return@postDelayed
                        if (url.startsWith("rtp://", true)) {
                            restoreHostFromRtpIfNeeded()
                            return@postDelayed
                        }
                        try {
                            if (mediaPlayer?.isPlaying != true) {
                                suppressTransportEmit = true
                                mediaPlayer?.play()
                                playing = true
                                noteLife(positionMs)
                                Log.w(TAG, "host display delay: forced second resume")
                            }
                        } catch (_: Exception) {
                        } finally {
                            suppressTransportEmit = false
                        }
                    },
                    400L,
                )
            }
        hostDelayRunnable = r
        mainHandler.postDelayed(r, HOST_PEER_SYNC_DELAY_MS)
    }

    private fun noteLife(posMs: Long = positionMs) {
        lastLifeWallMs = SystemClock.elapsedRealtime()
        if (posMs >= 0L) lastLifePosMs = posMs
    }

    private fun armStallWatch() {
        stallWatchArmed = true
        lastDisplayedPictures = -1
        lastPlayedAbuffers = -1
        sawVideoPictures = false
        noteLife(positionMs)
    }

    private fun clearStallWatch() {
        stallWatchArmed = false
        lastLifeWallMs = 0L
        lastLifePosMs = -1L
        lastDisplayedPictures = -1
        lastPlayedAbuffers = -1
        sawVideoPictures = false
    }

    /**
     * Poll LibVLC media stats for real playback life.
     * Hisense/Insignia often keeps the audio clock (and TimeChanged) while video
     * freezes on a late frame — [displayedPictures] is the reliable signal.
     */
    private fun pollPlaybackLife() {
        val mp = mediaPlayer ?: return
        var media: IMedia? = null
        try {
            media = mp.media ?: return
            val stats = media.stats ?: return
            val pictures = stats.displayedPictures
            val abuffers = stats.playedAbuffers
            if (pictures > 0) sawVideoPictures = true
            if (sawVideoPictures) {
                if (lastDisplayedPictures >= 0 && pictures > lastDisplayedPictures) {
                    noteLife(positionMs)
                }
                lastDisplayedPictures = pictures
            } else {
                val videoTracks =
                    try {
                        mp.videoTracksCount
                    } catch (_: Exception) {
                        0
                    }
                if (videoTracks > 0) {
                    /* Waiting on first frame — do not treat audio clock as life
                     * (Insignia black/frozen video with audio continuing). */
                    lastPlayedAbuffers = abuffers
                } else {
                    var alive = false
                    if (lastPlayedAbuffers >= 0 && abuffers > lastPlayedAbuffers) alive = true
                    if (lastLifePosMs >= 0L &&
                        kotlin.math.abs(positionMs - lastLifePosMs) >= 400L
                    ) {
                        alive = true
                    }
                    if (alive) noteLife(positionMs)
                    lastPlayedAbuffers = abuffers
                }
            }
        } catch (_: Exception) {
        } finally {
            try {
                media?.release()
            } catch (_: Exception) {
            }
        }
    }

    /**
     * Exit cinema when frames/audio show no life for [STALL_EXIT_MS] while we
     * expect playback (user pause and host display-delay do not count).
     */
    private fun checkStallExit() {
        if (!active || !stallWatchArmed || suppressTransportEmit) return
        if (!playing) {
            /* User pause / intentional hold — keep the timer from firing on resume. */
            noteLife(positionMs)
            return
        }
        pollPlaybackLife()
        val now = SystemClock.elapsedRealtime()
        if (lastLifeWallMs <= 0L) {
            noteLife(positionMs)
            return
        }
        if (now - lastLifeWallMs < STALL_EXIT_MS) return
        Log.w(
            TAG,
            "stall exit after ${STALL_EXIT_MS}ms with no life " +
                "(url=$url pos=$positionMs pictures=$lastDisplayedPictures " +
                "sawVideo=$sawVideoPictures)",
        )
        error = "stall"
        stallWatchArmed = false
        emit("error")
        stopInternal(emit = true)
    }

    private fun cancelHostDisplayDelay() {
        hostDelayRunnable?.let { mainHandler.removeCallbacks(it) }
        hostDelayRunnable = null
    }

    fun stopRtpBroadcast(): String {
        val was = rtpBroadcast
        if (Looper.myLooper() == Looper.getMainLooper()) {
            stopRtpBroadcastInternal()
        } else {
            val latch = java.util.concurrent.CountDownLatch(1)
            mainHandler.post {
                try {
                    stopRtpBroadcastInternal()
                } finally {
                    latch.countDown()
                }
            }
            try {
                latch.await(8, java.util.concurrent.TimeUnit.SECONDS)
            } catch (_: InterruptedException) {
            }
        }
        return JSONObject().put("ok", true).put("was", was).toString()
    }

    /** Tear down sidecar; restore primary if it was stuck on rtp://. */
    private fun stopRtpBroadcastInternal() {
        cancelHostDisplayDelay()
        val restore = hostRestoreUrl()
        stopRtpSidecar()
        if (active && restore.isNotBlank() && url.startsWith("rtp://", true)) {
            retunePrimaryToSource(restore)
        }
    }

    private fun hostRestoreUrl(): String {
        val display = hostDisplayUrl
        if (display.isNotBlank() && !display.startsWith("rtp://", true)) return display
        val src = rtpSourceUrl
        if (src.isNotBlank() && !src.startsWith("rtp://", true)) return src
        val fb = fallbackUrl
        if (fb.isNotBlank() && !fb.startsWith("rtp://", true)) return fb
        return ""
    }

    /** Failsafe: never leave host cinema on an empty multicast hairpin. */
    private fun restoreHostFromRtpIfNeeded() {
        if (!url.startsWith("rtp://", true)) return
        val restore = hostRestoreUrl()
        if (restore.isBlank()) return
        mainHandler.post {
            if (url.startsWith("rtp://", true)) {
                retunePrimaryToSource(restore)
            }
        }
    }

    fun isRtpBroadcasting(): Boolean = rtpBroadcast && rtpMediaPlayer != null

    /**
     * Second LibVLC instance: same source URL, `:sout=#rtp{…}` only (no local vout).
     * Remux TS — no transcode. Requires `stream_out_rtp` (present in libvlc-all).
     */
    private fun startRtpSidecar(
        mediaUrl: String,
        smbUser: String,
        smbPassword: String,
        startAtMs: Long,
    ) {
        stopRtpSidecar()
        val ctx = appContext ?: return
        if (mediaUrl.isBlank() || mediaUrl.startsWith("rtp://", true)) return
        try {
            val opts =
                arrayListOf(
                    "--aout=none",
                    "--vout=none",
                    "--no-video-title-show",
                    "-vv",
                )
            val lib = LibVLC(ctx, opts)
            val mp = MediaPlayer(lib)
            val media = Media(lib, Uri.parse(mediaUrl))
            media.setHWDecoderEnabled(true, false)
            if (mediaUrl.startsWith("http://", true) || mediaUrl.startsWith("https://", true)) {
                media.addOption(":http-user-agent=$VLC_UA")
                media.addOption(":network-caching=1500")
            }
            if (mediaUrl.startsWith("smb://", true)) {
                media.addOption(":network-caching=2000")
                val (user, pass) = resolveSmbAuth(mediaUrl, smbUser, smbPassword)
                if (user.isNotBlank()) media.addOption(":smb-user=$user")
                if (pass.isNotEmpty() || user.isNotBlank()) media.addOption(":smb-pwd=$pass")
            }
            /* Remux only — no duplicate/display (those modules are not in Android libvlc). */
            val sout = "#rtp{mux=ts,dst=$RTP_GROUP,port=$RTP_PORT}"
            media.addOption(":sout=$sout")
            media.addOption(":sout-all")
            media.addOption(":sout-keep")
            mp.media = media
            media.release()
            mp.play()
            if (startAtMs > 1500L) {
                mainHandler.postDelayed(
                    {
                        try {
                            mp.time = startAtMs
                        } catch (_: Exception) {
                        }
                    },
                    1200,
                )
            }
            rtpLibVLC = lib
            rtpMediaPlayer = mp
            rtpBroadcast = true
            rtpSourceUrl = mediaUrl
            Log.i(TAG, "RTP sidecar sout → $RTP_GROUP:$RTP_PORT from $mediaUrl")
        } catch (t: Throwable) {
            Log.e(TAG, "RTP sidecar failed", t)
            stopRtpSidecar()
        }
    }

    /** Restore primary to file/proxy (failsafe if stuck on rtp:// hairpin). */
    private fun retunePrimaryToSource(source: String) {
        val mp = mediaPlayer ?: return
        if (source.isBlank() || source.startsWith("rtp://", true)) return
        Log.i(TAG, "host cinema ← restore source $source")
        startMs = positionMs.coerceAtLeast(0L)
        triedFallback = false
        opening.set(true)
        ready = false
        error = ""
        url = source
        val (user, pass) = resolveSmbAuth(source, lastSmbUser, lastSmbPassword)
        if (!setMediaUri(source, user, pass)) {
            Log.w(TAG, "retunePrimaryToSource: setMediaUri failed")
            error = "restore_source"
            emit("error")
            return
        }
        try {
            mp.rate = rate
            mp.play()
        } catch (e: Exception) {
            Log.w(TAG, "retunePrimaryToSource play: ${e.message}")
        }
        emit("load")
    }

    private fun stopRtpSidecar() {
        cancelHostDisplayDelay()
        rtpBroadcast = false
        rtpSourceUrl = ""
        hostDisplayUrl = ""
        try {
            rtpMediaPlayer?.stop()
        } catch (_: Exception) {
        }
        try {
            rtpMediaPlayer?.release()
        } catch (_: Exception) {
        }
        try {
            rtpLibVLC?.release()
        } catch (_: Exception) {
        }
        rtpMediaPlayer = null
        rtpLibVLC = null
    }

    private fun collectSrtUrls(opts: JSONObject): List<String> {
        val out = LinkedHashSet<String>()
        fun add(raw: String?) {
            val u = raw?.trim().orEmpty()
            if (u.isNotEmpty()) out += u
        }
        add(opts.optString("srtUrl"))
        add(opts.optString("srtSrc"))
        add(opts.optString("srtNativeSrc"))
        val arr =
            opts.optJSONArray("srtUrls")
                ?: opts.optJSONArray("srtNativeSrcs")
                ?: opts.optJSONArray("srtSrcs")
        if (arr != null) {
            for (i in 0 until arr.length()) add(arr.optString(i))
        }
        /* Also accept both arrays when provided separately. */
        opts.optJSONArray("srtNativeSrcs")?.let { a ->
            for (i in 0 until a.length()) add(a.optString(i))
        }
        opts.optJSONArray("srtSrcs")?.let { a ->
            for (i in 0 until a.length()) add(a.optString(i))
        }
        return out.toList()
    }

    private fun collectTrackUrls(opts: JSONObject): List<String> {
        val out = LinkedHashSet<String>()
        val tracks = opts.optJSONArray("tracks") ?: return emptyList()
        for (i in 0 until tracks.length()) {
            val t = tracks.optJSONObject(i) ?: continue
            val src = t.optString("src").ifBlank { t.optString("url") }.trim()
            if (src.isNotEmpty()) out += src
        }
        return out.toList()
    }

    fun pause() {
        mainHandler.post {
            mediaPlayer?.pause()
            try {
                rtpMediaPlayer?.pause()
            } catch (_: Exception) {
            }
            playing = false
            refreshChromeLabels()
            emit("pause")
        }
    }

    fun resume() {
        mainHandler.post {
            mediaPlayer?.play()
            try {
                rtpMediaPlayer?.play()
            } catch (_: Exception) {
            }
            playing = true
            refreshChromeLabels()
            emit("play")
        }
    }

    fun seek(ms: Long) {
        mainHandler.post {
            val t = ms.coerceAtLeast(0L)
            try {
                /* Host cinema stays on file/proxy — seek both primary and sidecar. */
                if (!url.startsWith("rtp://", true)) {
                    mediaPlayer?.time = t
                }
                if (rtpBroadcast && rtpMediaPlayer != null) {
                    rtpMediaPlayer?.time = t
                } else if (url.startsWith("rtp://", true)) {
                    mediaPlayer?.time = t
                }
                positionMs = t
                emit("seek")
                /* Re-hold host display so peers' remux buffer can catch the new edge. */
                if (rtpBroadcast && rtpMediaPlayer != null) {
                    scheduleHostDisplayDelay()
                }
            } catch (e: Exception) {
                Log.w(TAG, "seek: ${e.message}")
            }
        }
    }

    fun setRate(value: Float) {
        mainHandler.post {
            rate = value.coerceIn(0.25f, 4f)
            try {
                mediaPlayer?.rate = rate
            } catch (_: Exception) {
            }
            try {
                rtpMediaPlayer?.rate = rate
            } catch (_: Exception) {
            }
            emit("rate")
        }
    }

    fun getScale(): String = videoScale.wire

    fun setScale(raw: String?): String {
        val next = VideoScale.fromWire(raw)
        videoScale = next
        mainHandler.post { applyScale(next, persist = true) }
        return next.wire
    }

    /** Toggle Fit (letterbox) ↔ Fill (crop). Returns new mode wire value. */
    fun cycleScale(): String {
        val next = VideoScale.cycle(videoScale)
        videoScale = next
        mainHandler.post { applyScale(next, persist = true) }
        return next.wire
    }

    fun stop() {
        mainHandler.post { stopInternal(emit = true) }
    }

    fun getStateJson(): String =
        JSONObject()
            .put("ok", true)
            .put("active", active)
            .put("playing", playing)
            .put("ready", ready)
            .put("url", url)
            .put("positionMs", positionMs)
            .put("durationMs", durationMs)
            .put("rate", rate.toDouble())
            .put("error", error)
            .put("fullscreen", active)
            .put("scale", videoScale.wire)
            .put("spuTrack", currentSpuId())
            .put("spuCount", spuTrackCount())
            .put("rtpBroadcast", rtpBroadcast)
            .put("rtpSourceUrl", rtpSourceUrl)
            .toString()

    fun getSpuTracksJson(): String {
        val tracks = JSONArray()
        val mp = mediaPlayer
        if (mp != null) {
            try {
                for (t in mp.spuTracks ?: emptyArray()) {
                    tracks.put(
                        JSONObject()
                            .put("id", t.id)
                            .put("name", t.name ?: "Track ${t.id}")
                            .put("selected", t.id == mp.spuTrack),
                    )
                }
            } catch (e: Exception) {
                Log.w(TAG, "getSpuTracks: ${e.message}")
            }
        }
        return JSONObject()
            .put("ok", true)
            .put("tracks", tracks)
            .put("spuTrack", currentSpuId())
            .put("spuCount", tracks.length())
            .toString()
    }

    /** Cycle Off → first Spu → … → Off. Returns new selection summary. */
    fun cycleSpu(): String {
        val mp = mediaPlayer
        if (mp == null || !active) {
            return JSONObject().put("ok", false).put("error", "inactive").toString()
        }
        return try {
            val tracks = mp.spuTracks ?: emptyArray()
            val cur = mp.spuTrack
            /* VLC often lists a Disable row with id=-1; keep a single Off slot. */
            val trackIds =
                tracks.map { it.id }.filter { it >= 0 }.distinct()
            val ids = listOf(-1) + trackIds
            val idx = ids.indexOf(cur).let { if (it < 0) 0 else it }
            val next = ids[(idx + 1) % ids.size]
            mp.spuTrack = next
            spuTrackId = next
            spuAutoSelected = true
            val name =
                if (next < 0) {
                    "Off"
                } else {
                    tracks.firstOrNull { it.id == next }?.name ?: "Track $next"
                }
            Log.i(TAG, "cycleSpu → $next ($name) ids=$ids")
            refreshChromeLabels()
            emit("spu")
            JSONObject()
                .put("ok", true)
                .put("spuTrack", next)
                .put("name", name)
                .put("spuCount", trackIds.size)
                .toString()
        } catch (e: Exception) {
            Log.w(TAG, "cycleSpu: ${e.message}")
            JSONObject().put("ok", false).put("error", e.message ?: "spu_failed").toString()
        }
    }

    private fun currentSpuId(): Int {
        return try {
            mediaPlayer?.spuTrack ?: spuTrackId
        } catch (_: Exception) {
            spuTrackId
        }
    }

    private fun spuTrackCount(): Int {
        return try {
            mediaPlayer?.spuTracks?.size ?: 0
        } catch (_: Exception) {
            0
        }
    }

    /** Consume TV media keys while cinema is up. Returns true when handled. */
    fun handleMediaCommand(cmd: String): Boolean {
        if (!active) return false
        when (cmd) {
            "chrome_up", "chrome_down", "chrome", "menu" -> {
                openChromeUi(cmd == "chrome_up")
                return true
            }
            "playpause" -> {
                if (chromeVisible) {
                    activateChromeFocus()
                } else {
                    if (playing) pause() else resume()
                    pulseChrome()
                }
                return true
            }
            "play" -> {
                resume()
                pulseChrome()
                return true
            }
            "pause" -> {
                pause()
                pulseChrome()
                return true
            }
            "stop" -> {
                /* First Back dismisses the transport UI; second Back stops. */
                if (chromeVisible) {
                    hideChrome()
                    return true
                }
                stop()
                return true
            }
            "next" -> {
                if (chromeVisible) {
                    moveChromeFocus(1)
                } else {
                    seek(positionMs + 30_000L)
                    pulseChrome()
                }
                return true
            }
            "prev" -> {
                if (chromeVisible) {
                    moveChromeFocus(-1)
                } else {
                    seek((positionMs - 30_000L).coerceAtLeast(0L))
                    pulseChrome()
                }
                return true
            }
            "scale", "zoom", "aspect" -> {
                cycleScale()
                pulseChrome()
                return true
            }
            "spu", "subtitle", "captions" -> {
                cycleSpu()
                pulseChrome()
                return true
            }
        }
        return false
    }

    private fun applyScale(
        scale: VideoScale,
        persist: Boolean,
    ) {
        videoScale = scale
        if (persist) saveScalePref(scale)
        val mp = mediaPlayer ?: return
        try {
            mp.videoScale = scale.toVlc()
            mp.updateVideoSurfaces()
            Log.i(TAG, "videoScale=${scale.wire}")
            refreshChromeLabels()
            emit("scale")
        } catch (e: Exception) {
            Log.w(TAG, "applyScale: ${e.message}")
        }
    }

    fun openExternal(url: String): String {
        val ctx = appContext ?: return JSONObject().put("ok", false).put("error", "no-context").toString()
        val u = url.trim()
        if (u.isEmpty()) return JSONObject().put("ok", false).put("error", "no-url").toString()
        return try {
            val uri = Uri.parse(u)
            val intent =
                Intent(Intent.ACTION_VIEW).apply {
                    /* Prefer YouTube app for watch / vnd.youtube / youtu.be links. */
                    if (isYoutubeUri(uri)) {
                        data = uri
                    } else {
                        setDataAndType(uri, "video/*")
                        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    }
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
            ctx.startActivity(intent)
            JSONObject().put("ok", true).toString()
        } catch (e: Exception) {
            Log.w(TAG, "openExternal: ${e.message}")
            JSONObject().put("ok", false).put("error", e.message ?: "external_failed").toString()
        }
    }

    private fun isYoutubeUri(uri: Uri): Boolean {
        val s = uri.toString()
        if (s.startsWith("vnd.youtube:", true)) return true
        val host = (uri.host ?: "").lowercase().removePrefix("www.")
        return host == "youtube.com" ||
            host == "m.youtube.com" ||
            host == "youtu.be" ||
            host == "youtube-nocookie.com"
    }

    private fun ensureLib(): Boolean {
        if (libVLC != null && mediaPlayer != null) return true
        val ctx = appContext ?: return false
        return try {
            val opts =
                arrayListOf(
                    "--aout=opensles",
                    "--audio-time-stretch",
                    "--android-display-chroma",
                    "RV16",
                    /* Prefer lag over a frozen frame when decoders run late (Hisense/Insignia). */
                    "--no-drop-late-frames",
                    "--no-skip-frames",
                    "-vv",
                )
            val lib = LibVLC(ctx, opts)
            val mp = MediaPlayer(lib)
            mp.setEventListener { event ->
                mainHandler.post { onVlcEvent(event) }
            }
            libVLC = lib
            mediaPlayer = mp
            true
        } catch (t: Throwable) {
            Log.e(TAG, "LibVLC init failed", t)
            error = "libvlc_init"
            false
        }
    }

    private fun ensureVideoLayout(): VLCVideoLayout? {
        val h = host ?: return null
        videoLayout?.let { return it }
        val layout =
            VLCVideoLayout(h.context).apply {
                layoutParams =
                    FrameLayout.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        Gravity.CENTER,
                    )
                visibility = View.GONE
                keepScreenOn = true
                setBackgroundColor(android.graphics.Color.BLACK)
            }
        h.addView(layout)
        videoLayout = layout
        return layout
    }

    private fun openMedia(
        primary: String,
        fallback: String,
        srtUrls: List<String>,
        trackUrls: List<String>,
        smbUser: String,
        smbPassword: String,
    ) {
        if (!ensureLib()) {
            emit("error")
            return
        }
        val layout = ensureVideoLayout() ?: run {
            error = "no-surface"
            emit("error")
            return
        }
        stopInternal(emit = false)
        opening.set(true)
        url = primary
        fallbackUrl = fallback
        triedFallback = false
        error = ""
        ready = false
        playing = false
        active = true
        positionMs = 0L
        durationMs = 0L
        pendingSrtUrls = srtUrls
        pendingTrackUrls = trackUrls
        lastSmbUser = smbUser
        lastSmbPassword = smbPassword
        spuTrackId = -1
        spuAutoSelected = false
        videoScale = loadScalePref()
        sleepWebView()
        val hostView = host
        if (hostView != null) {
            hostView.keepScreenOn = true
            /* Explicit pixel size when parent already measured — avoids 0×0 VLCVideoLayout. */
            val hw = hostView.width
            val hh = hostView.height
            if (hw > 1 && hh > 1) {
                layout.layoutParams =
                    FrameLayout.LayoutParams(hw, hh, Gravity.CENTER)
            } else {
                layout.layoutParams =
                    FrameLayout.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        Gravity.CENTER,
                    )
            }
        }
        layout.visibility = View.VISIBLE
        layout.bringToFront()
        layout.keepScreenOn = true
        ensureChrome()
        chromeRoot?.bringToFront()
        showChrome(autoHide = true)
        /* Attach only after a real size — early attach logs Invalid surface size and stalls. */
        attachAndPlayWhenSized(
            layout = layout,
            primary = primary,
            smbUser = smbUser,
            smbPassword = smbPassword,
            attempt = 0,
        )
    }

    private fun attachAndPlayWhenSized(
        layout: VLCVideoLayout,
        primary: String,
        smbUser: String,
        smbPassword: String,
        attempt: Int,
    ) {
        layout.post {
            if (!active || url != primary) return@post
            val hostView = host
            var w = layout.width
            var h = layout.height
            if ((w <= 1 || h <= 1) && hostView != null && hostView.width > 1 && hostView.height > 1) {
                layout.layoutParams =
                    FrameLayout.LayoutParams(hostView.width, hostView.height, Gravity.CENTER)
                layout.measure(
                    View.MeasureSpec.makeMeasureSpec(hostView.width, View.MeasureSpec.EXACTLY),
                    View.MeasureSpec.makeMeasureSpec(hostView.height, View.MeasureSpec.EXACTLY),
                )
                layout.layout(0, 0, hostView.width, hostView.height)
                w = layout.width
                h = layout.height
            }
            if ((w <= 1 || h <= 1) && attempt < 40) {
                layout.requestLayout()
                hostView?.requestLayout()
                mainHandler.postDelayed(
                    {
                        attachAndPlayWhenSized(layout, primary, smbUser, smbPassword, attempt + 1)
                    },
                    50,
                )
                return@post
            }
            if (w <= 1 || h <= 1) {
                Log.w(
                    TAG,
                    "surface still 0x0 after wait (host=${hostView?.width}x${hostView?.height}) — attaching anyway",
                )
            } else {
                Log.i(TAG, "surface ready ${w}x${h} (attempt=$attempt)")
            }
            val mp = mediaPlayer ?: return@post
            try {
                mp.detachViews()
            } catch (_: Exception) {
            }
            try {
                mp.attachViews(layout, null, true, false)
                mp.videoScale = videoScale.toVlc()
                mp.updateVideoSurfaces()
                chromeRoot?.bringToFront()
            } catch (e: Exception) {
                Log.w(TAG, "attachViews: ${e.message}")
                error = "vout_attach"
                emit("error")
                return@post
            }

            val (user, pass) = resolveSmbAuth(primary, smbUser, smbPassword)
            if (!setMediaUri(primary, user, pass)) {
                maybeFallbackOrFail()
                return@post
            }
            try {
                mp.rate = rate
                mp.videoScale = videoScale.toVlc()
            } catch (_: Exception) {
            }
            mp.play()
            startTicks()
            emit("load")
        }
    }

    private fun dp(ctx: Context, value: Float): Int =
        TypedValue.applyDimension(
            TypedValue.COMPLEX_UNIT_DIP,
            value,
            ctx.resources.displayMetrics,
        ).toInt()

    private fun ensureChrome() {
        val h = host ?: return
        val ctx = h.context
        chromeRoot?.let {
            it.visibility = View.VISIBLE
            refreshChromeLabels()
            return
        }
        val root =
            FrameLayout(ctx).apply {
                layoutParams =
                    FrameLayout.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        ViewGroup.LayoutParams.MATCH_PARENT,
                    )
                isClickable = true
                isFocusable = false
                setBackgroundColor(Color.TRANSPARENT)
                setOnClickListener { toggleChrome() }
            }
        val bar =
            LinearLayout(ctx).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(dp(ctx, 12f), dp(ctx, 10f), dp(ctx, 12f), dp(ctx, 10f))
                setBackgroundColor(Color.argb(200, 12, 12, 14))
                layoutParams =
                    FrameLayout.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        ViewGroup.LayoutParams.WRAP_CONTENT,
                        Gravity.BOTTOM,
                    )
                visibility = View.GONE
                /* Consume taps so they don't toggle-hide via root. */
                isClickable = true
            }
        fun mkBtn(label: String, onClick: () -> Unit): Button =
            Button(ctx).apply {
                text = label
                isAllCaps = false
                textSize = 14f
                setTextColor(Color.WHITE)
                setBackgroundColor(Color.argb(60, 255, 255, 255))
                isFocusable = true
                isFocusableInTouchMode = true
                minWidth = dp(ctx, 52f)
                minimumHeight = dp(ctx, 44f)
                setPadding(dp(ctx, 10f), dp(ctx, 6f), dp(ctx, 10f), dp(ctx, 6f))
                val lp =
                    LinearLayout.LayoutParams(
                        ViewGroup.LayoutParams.WRAP_CONTENT,
                        ViewGroup.LayoutParams.WRAP_CONTENT,
                    )
                lp.marginEnd = dp(ctx, 8f)
                layoutParams = lp
                setOnClickListener {
                    onClick()
                    /* Stop closes cinema — don't pulse. */
                    if (active) pulseChrome()
                }
                setOnFocusChangeListener { v, hasFocus ->
                    v.setBackgroundColor(
                        if (hasFocus) Color.argb(220, 70, 130, 220)
                        else Color.argb(60, 255, 255, 255),
                    )
                }
            }
        val time =
            TextView(ctx).apply {
                setTextColor(Color.WHITE)
                textSize = 13f
                typeface = Typeface.MONOSPACE
                gravity = Gravity.CENTER_VERTICAL
                isFocusable = false
                layoutParams =
                    LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f)
                text = "0:00 / 0:00"
            }
        val prev = mkBtn("−30") { seek((positionMs - 30_000L).coerceAtLeast(0L)) }
        val play = mkBtn("Pause") {
            if (playing) pause() else resume()
        }
        val next = mkBtn("+30") { seek(positionMs + 30_000L) }
        val scale = mkBtn(if (videoScale == VideoScale.FIT) "Fit" else "Fill") {
            cycleScale()
            refreshChromeLabels()
        }
        val spu = mkBtn("Subs") {
            cycleSpu()
            refreshChromeLabels()
        }
        val stop = mkBtn("Stop") { stop() }
        bar.addView(prev)
        bar.addView(play)
        bar.addView(next)
        bar.addView(scale)
        bar.addView(spu)
        bar.addView(stop)
        bar.addView(time)
        root.addView(bar)
        h.addView(root)
        chromeRoot = root
        chromeBar = bar
        chromeButtons = listOf(prev, play, next, scale, spu, stop)
        playPauseBtn = play
        scaleBtn = scale
        spuBtn = spu
        timeLabel = time
        refreshChromeLabels()
    }

    private fun formatClock(ms: Long): String {
        val totalSec = (ms.coerceAtLeast(0L) / 1000L).toInt()
        val h = totalSec / 3600
        val m = (totalSec % 3600) / 60
        val s = totalSec % 60
        return if (h > 0) {
            String.format("%d:%02d:%02d", h, m, s)
        } else {
            String.format("%d:%02d", m, s)
        }
    }

    private fun refreshChromeLabels() {
        playPauseBtn?.text = if (playing) "Pause" else "Play"
        scaleBtn?.text = if (videoScale == VideoScale.FIT) "Fit" else "Fill"
        val spuId = currentSpuId()
        spuBtn?.text =
            when {
                spuTrackCount() <= 0 -> "Subs"
                spuId < 0 -> "Subs off"
                else -> "Subs"
            }
        timeLabel?.text = formatClock(positionMs) + " / " + formatClock(durationMs)
    }

    private fun cancelChromeHide() {
        chromeHideRunnable?.let { mainHandler.removeCallbacks(it) }
        chromeHideRunnable = null
    }

    private fun scheduleChromeHide() {
        cancelChromeHide()
        val r =
            Runnable {
                hideChrome()
            }
        chromeHideRunnable = r
        mainHandler.postDelayed(r, CHROME_HIDE_MS)
    }

    private fun showChrome(autoHide: Boolean) {
        ensureChrome()
        chromeBar?.visibility = View.VISIBLE
        chromeVisible = true
        refreshChromeLabels()
        chromeRoot?.bringToFront()
        if (autoHide) scheduleChromeHide() else cancelChromeHide()
    }

    private fun hideChrome() {
        cancelChromeHide()
        chromeBar?.visibility = View.GONE
        chromeVisible = false
        chromeFocusIndex = chromeButtons.indexOf(playPauseBtn).coerceAtLeast(0)
    }

    private fun toggleChrome() {
        if (chromeVisible) hideChrome() else showChrome(autoHide = true)
    }

    /** Show bar briefly (remote keys / button taps). */
    private fun pulseChrome() {
        mainHandler.post {
            if (!active) return@post
            showChrome(autoHide = true)
        }
    }

    /** Up/Down on the remote: open transport UI and park focus on a control. */
    private fun openChromeUi(fromUp: Boolean) {
        mainHandler.post {
            if (!active) return@post
            val wasOpen = chromeVisible
            showChrome(autoHide = false)
            if (!wasOpen) {
                chromeFocusIndex =
                    chromeButtons.indexOf(playPauseBtn).let { if (it >= 0) it else 0 }
            } else {
                moveChromeFocus(if (fromUp) -1 else 1)
                return@post
            }
            applyChromeFocus()
            scheduleChromeHide()
        }
    }

    private fun moveChromeFocus(delta: Int) {
        val buttons = chromeButtons
        if (buttons.isEmpty()) return
        showChrome(autoHide = false)
        val n = buttons.size
        chromeFocusIndex = ((chromeFocusIndex + delta) % n + n) % n
        applyChromeFocus()
        scheduleChromeHide()
    }

    private fun applyChromeFocus() {
        val buttons = chromeButtons
        if (buttons.isEmpty()) return
        val idx = chromeFocusIndex.coerceIn(0, buttons.lastIndex)
        chromeFocusIndex = idx
        val btn = buttons[idx]
        btn.isFocusable = true
        btn.isFocusableInTouchMode = true
        btn.requestFocus()
        /* Force highlight even if focus stayed on the same view. */
        buttons.forEachIndexed { i, b ->
            b.setBackgroundColor(
                if (i == idx) Color.argb(220, 70, 130, 220)
                else Color.argb(60, 255, 255, 255),
            )
        }
    }

    private fun activateChromeFocus() {
        val buttons = chromeButtons
        if (buttons.isEmpty()) {
            if (playing) pause() else resume()
            pulseChrome()
            return
        }
        scheduleChromeHide()
        val idx = chromeFocusIndex.coerceIn(0, buttons.lastIndex)
        buttons[idx].performClick()
    }

    /** Prefer slaves whose scheme matches the media URL; include others as fallback. */
    private fun schemeMatchedSlaves(mediaUrl: String): List<String> {
        val all = LinkedHashSet<String>()
        all.addAll(pendingSrtUrls)
        all.addAll(pendingTrackUrls)
        if (all.isEmpty()) return emptyList()
        val mediaHttp =
            mediaUrl.startsWith("http://", true) || mediaUrl.startsWith("https://", true)
        val mediaSmb = mediaUrl.startsWith("smb://", true)
        val preferred = ArrayList<String>()
        val other = ArrayList<String>()
        for (u in all) {
            val http = u.startsWith("http://", true) || u.startsWith("https://", true)
            val smb = u.startsWith("smb://", true)
            val match =
                (mediaHttp && http) || (mediaSmb && smb) || (!mediaHttp && !mediaSmb)
            if (match) preferred += u else other += u
        }
        return preferred + other
    }

    private fun setMediaUri(
        mediaUrl: String,
        user: String,
        pass: String,
    ): Boolean {
        val lib = libVLC ?: return false
        val mp = mediaPlayer ?: return false
        return try {
            val media = Media(lib, Uri.parse(mediaUrl))
            media.setHWDecoderEnabled(true, false)
            if (mediaUrl.startsWith("http://", true) || mediaUrl.startsWith("https://", true)) {
                media.addOption(":http-user-agent=$VLC_UA")
                media.addOption(":network-caching=1500")
            }
            if (mediaUrl.startsWith("smb://", true)) {
                media.addOption(":network-caching=2000")
                if (user.isNotBlank()) media.addOption(":smb-user=$user")
                if (pass.isNotEmpty() || user.isNotBlank()) media.addOption(":smb-pwd=$pass")
            }
            if (mediaUrl.startsWith("rtp://", true)) {
                /* Live multicast — larger cache + looser clock sync helps weak TV
                 * decoders (Hisense/Insignia) that otherwise freeze video while
                 * audio keeps running ("picture too late to be displayed"). */
                media.addOption(":network-caching=$RTP_NETWORK_CACHING_MS")
                media.addOption(":live-caching=$RTP_NETWORK_CACHING_MS")
                media.addOption(":clock-jitter=0")
                media.addOption(":clock-synchro=0")
            }
            val slaves = schemeMatchedSlaves(mediaUrl)
            for ((i, srtUrl) in slaves.withIndex()) {
                try {
                    /* Priority 4 = default; first slave selected when demuxed. */
                    media.addSlave(IMedia.Slave(IMedia.Slave.Type.Subtitle, 4, srtUrl))
                    Log.i(TAG, "subtitle slave[$i]=$srtUrl")
                } catch (e: Exception) {
                    Log.w(TAG, "subtitle slave: ${e.message}")
                }
            }
            mp.media = media
            media.release()
            true
        } catch (e: Exception) {
            Log.w(TAG, "setMediaUri: ${e.message}")
            false
        }
    }

    /** Select first available Spu track if none selected yet. */
    private fun maybeAutoSelectSpu() {
        if (spuAutoSelected) return
        val mp = mediaPlayer ?: return
        try {
            val tracks = mp.spuTracks ?: return
            if (tracks.isEmpty()) return
            val cur = mp.spuTrack
            if (cur >= 0) {
                spuTrackId = cur
                spuAutoSelected = true
                return
            }
            /* Prefer a non-disabled track; some demuxers list id=-1 as "Disable". */
            val first =
                tracks.firstOrNull { it.id >= 0 }
                    ?: tracks.firstOrNull()
                    ?: return
            if (first.id < 0) return
            mp.spuTrack = first.id
            spuTrackId = first.id
            spuAutoSelected = true
            Log.i(TAG, "auto setSpuTrack=${first.id} (${first.name}) count=${tracks.size}")
            emit("spu")
        } catch (e: Exception) {
            Log.w(TAG, "maybeAutoSelectSpu: ${e.message}")
        }
    }

    private fun resolveSmbAuth(
        mediaUrl: String,
        smbUser: String,
        smbPassword: String,
    ): Pair<String, String> {
        if (smbUser.isNotBlank() || smbPassword.isNotEmpty()) {
            return smbUser to smbPassword
        }
        if (!mediaUrl.startsWith("smb://", true)) return "" to ""
        val ctx = appContext ?: return "" to ""
        val parsed = ClevertreeSmb.parseLocator(mediaUrl) ?: return "" to ""
        val conn = ClevertreeSmb.findConn(parsed.host, parsed.share) ?: return "" to ""
        val creds = ClevertreeNetworkCreds.loadSmb(ctx, conn.id) ?: return "" to ""
        return creds.optString("username") to creds.optString("password")
    }

    private fun onVlcEvent(event: MediaPlayer.Event) {
        val mp = mediaPlayer ?: return
        when (event.type) {
            MediaPlayer.Event.Playing -> {
                opening.set(false)
                playing = true
                ready = true
                error = ""
                if (startMs > 0L && !url.startsWith("rtp://", true)) {
                    try {
                        mp.time = startMs
                        positionMs = startMs
                        startMs = 0L
                    } catch (_: Exception) {
                    }
                } else {
                    startMs = 0L
                }
                try {
                    durationMs = mp.length.coerceAtLeast(0L)
                    positionMs = mp.time.coerceAtLeast(0L)
                } catch (_: Exception) {
                }
                armStallWatch()
                maybeAutoSelectSpu()
                if (!suppressTransportEmit) emit("play")
            }
            MediaPlayer.Event.ESAdded,
            MediaPlayer.Event.ESSelected,
            -> {
                maybeAutoSelectSpu()
            }
            MediaPlayer.Event.Paused -> {
                playing = false
                if (!suppressTransportEmit) emit("pause")
            }
            MediaPlayer.Event.Stopped -> {
                /* Do not emit "stop" here — openMedia/stopInternal already manage
                 * lifecycle. Emitting would clear JS MC active and kill watch-together
                 * hostSession while a new open is still starting. */
                playing = false
            }
            MediaPlayer.Event.EndReached -> {
                playing = false
                clearStallWatch()
                emit("ended")
                stopInternal(emit = false)
            }
            MediaPlayer.Event.EncounteredError -> {
                opening.set(false)
                Log.w(TAG, "VLC error on $url")
                if (url.startsWith("rtp://", true) && hostRestoreUrl().isNotBlank()) {
                    restoreHostFromRtpIfNeeded()
                    return
                }
                maybeFallbackOrFail()
            }
            MediaPlayer.Event.TimeChanged -> {
                try {
                    positionMs = event.getTimeChanged().coerceAtLeast(0L)
                } catch (_: Exception) {
                    try {
                        positionMs = mp.time.coerceAtLeast(0L)
                    } catch (_: Exception) {
                    }
                }
                /* Do not noteLife here — audio clock keeps TimeChanged while video
                 * freezes on Hisense/Insignia. Life comes from displayedPictures. */
            }
            MediaPlayer.Event.LengthChanged -> {
                try {
                    durationMs = event.getLengthChanged().coerceAtLeast(0L)
                } catch (_: Exception) {
                }
            }
            MediaPlayer.Event.Buffering -> {
                if (!ready && event.getBuffering() >= 100f) {
                    ready = true
                    emit("ready")
                }
            }
            MediaPlayer.Event.Vout -> {
                /* Surfaces ready — re-apply Fit/Fill so letterbox sticks after open. */
                try {
                    mp.videoScale = videoScale.toVlc()
                    mp.updateVideoSurfaces()
                } catch (_: Exception) {
                }
            }
        }
    }

    private fun maybeFallbackOrFail() {
        if (!triedFallback && fallbackUrl.isNotBlank() && fallbackUrl != url) {
            triedFallback = true
            Log.i(TAG, "falling back to $fallbackUrl")
            url = fallbackUrl
            spuAutoSelected = false
            val (user, pass) = resolveSmbAuth(fallbackUrl, lastSmbUser, lastSmbPassword)
            if (setMediaUri(fallbackUrl, user, pass)) {
                mediaPlayer?.play()
                emit("load")
                return
            }
        }
        error = "media-error"
        playing = false
        emit("error")
        stopInternal(emit = false)
    }

    private fun startTicks() {
        stopTicks()
        val r =
            object : Runnable {
                override fun run() {
                    if (!active) return
                    val mp = mediaPlayer
                    if (mp != null) {
                        try {
                            positionMs = mp.time.coerceAtLeast(0L)
                            durationMs = mp.length.coerceAtLeast(0L)
                            playing = mp.isPlaying
                        } catch (_: Exception) {
                        }
                        maybeAutoSelectSpu()
                    }
                    checkStallExit()
                    if (chromeVisible) refreshChromeLabels()
                    emit("time")
                    tickRunnable = this
                    mainHandler.postDelayed(this, TICK_MS)
                }
            }
        tickRunnable = r
        mainHandler.postDelayed(r, TICK_MS)
    }

    private fun stopTicks() {
        tickRunnable?.let { mainHandler.removeCallbacks(it) }
        tickRunnable = null
    }

    private fun stopInternal(emit: Boolean) {
        stopTicks()
        cancelHostDisplayDelay()
        clearStallWatch()
        suppressTransportEmit = false
        opening.set(false)
        stopRtpSidecar()
        try {
            mediaPlayer?.stop()
        } catch (_: Exception) {
        }
        try {
            mediaPlayer?.detachViews()
        } catch (_: Exception) {
        }
        hideChrome()
        chromeRoot?.visibility = View.GONE
        videoLayout?.visibility = View.GONE
        wakeWebView()
        val wasActive = active
        active = false
        playing = false
        ready = false
        if (emit && wasActive) {
            emit("stop")
        }
        url = ""
        error = ""
        pendingSrtUrls = emptyList()
        pendingTrackUrls = emptyList()
        spuTrackId = -1
        spuAutoSelected = false
    }

    private fun releasePlayer() {
        stopTicks()
        cancelChromeHide()
        stopRtpSidecar()
        try {
            mediaPlayer?.setEventListener(null)
            mediaPlayer?.detachViews()
            mediaPlayer?.release()
        } catch (_: Exception) {
        }
        try {
            libVLC?.release()
        } catch (_: Exception) {
        }
        mediaPlayer = null
        libVLC = null
        chromeRoot?.let { root ->
            try {
                (root.parent as? ViewGroup)?.removeView(root)
            } catch (_: Exception) {
            }
        }
        chromeRoot = null
        chromeBar = null
        chromeButtons = emptyList()
        chromeFocusIndex = 0
        playPauseBtn = null
        scaleBtn = null
        spuBtn = null
        timeLabel = null
        chromeVisible = false
        videoLayout?.let { vl ->
            try {
                (vl.parent as? ViewGroup)?.removeView(vl)
            } catch (_: Exception) {
            }
        }
        videoLayout = null
    }

    private fun sleepWebView() {
        val wv = webView ?: return
        if (cinemaSleeping) return
        cinemaSleeping = true
        try {
            /* Hide only — do NOT onPause()/pauseTimers(). Watch-together
             * control events, MC state, and onNativePlayerEvent need the JS loop. */
            wv.visibility = View.INVISIBLE
            /* Root owns D-pad while cinema covers the WebView. */
            (wv.parent as? View)?.let { root ->
                root.isFocusable = true
                root.isFocusableInTouchMode = true
                root.requestFocus()
            }
        } catch (e: Exception) {
            Log.w(TAG, "sleepWebView: ${e.message}")
        }
    }

    private fun wakeWebView() {
        if (!cinemaSleeping) return
        cinemaSleeping = false
        val wv = webView ?: return
        try {
            wv.visibility = View.VISIBLE
            wv.requestFocus()
        } catch (e: Exception) {
            Log.w(TAG, "wakeWebView: ${e.message}")
        }
    }

    private fun emit(type: String) {
        val wv = webView ?: return
        val payload =
            JSONObject()
                .put("type", type)
                .put("active", active)
                .put("playing", playing)
                .put("ready", ready)
                .put("url", url)
                .put("positionMs", positionMs)
                .put("durationMs", durationMs)
                .put("rate", rate.toDouble())
                .put("error", error)
                .put("fullscreen", active)
                .put("scale", videoScale.wire)
                .put("spuTrack", currentSpuId())
                .put("spuCount", spuTrackCount())
                .toString()
        val js =
            "(function(){try{if(window.ClevertreeMediaController&&" +
                "typeof ClevertreeMediaController.onNativePlayerEvent==='function')" +
                "{ClevertreeMediaController.onNativePlayerEvent($payload);}}" +
                "catch(e){}})();"
        try {
            wv.evaluateJavascript(js, null)
        } catch (e: Exception) {
            Log.w(TAG, "emit: ${e.message}")
        }
    }
}
