package chat.clevertree.room

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.content.SharedPreferences
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.webkit.WebView
import android.widget.FrameLayout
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
 */
object ClevertreePlayer {
    private const val TAG = "ClevertreePlayer"
    private const val VLC_UA = "VLC/3.0.21 LibVLC/3.0.21"
    private const val TICK_MS = 500L
    private const val PREFS = "clevertree_player"
    private const val PREF_SCALE = "video_scale"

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
    private var libVLC: LibVLC? = null
    private var mediaPlayer: MediaPlayer? = null

    private var cinemaSleeping = false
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
    private val opening = AtomicBoolean(false)
    /** Pending subtitle URLs from play opts (scheme-matched at attach time). */
    private var pendingSrtUrls: List<String> = emptyList()
    private var pendingTrackUrls: List<String> = emptyList()
    private var lastSmbUser = ""
    private var lastSmbPassword = ""
    private var spuTrackId = -1
    private var spuAutoSelected = false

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
            playing = false
            emit("pause")
        }
    }

    fun resume() {
        mainHandler.post {
            mediaPlayer?.play()
            playing = true
            emit("play")
        }
    }

    fun seek(ms: Long) {
        mainHandler.post {
            val mp = mediaPlayer ?: return@post
            val t = ms.coerceAtLeast(0L)
            try {
                mp.time = t
                positionMs = t
                emit("time")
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
            "playpause" -> {
                if (playing) pause() else resume()
                return true
            }
            "play" -> {
                resume()
                return true
            }
            "pause" -> {
                pause()
                return true
            }
            "stop" -> {
                stop()
                return true
            }
            "next" -> {
                seek(positionMs + 30_000L)
                return true
            }
            "prev" -> {
                seek((positionMs - 30_000L).coerceAtLeast(0L))
                return true
            }
            "scale", "zoom", "aspect" -> {
                cycleScale()
                return true
            }
            "spu", "subtitle", "captions" -> {
                cycleSpu()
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
            val intent =
                Intent(Intent.ACTION_VIEW).apply {
                    setDataAndType(Uri.parse(u), "video/*")
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                }
            ctx.startActivity(intent)
            JSONObject().put("ok", true).toString()
        } catch (e: Exception) {
            Log.w(TAG, "openExternal: ${e.message}")
            JSONObject().put("ok", false).put("error", e.message ?: "external_failed").toString()
        }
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
        layout.visibility = View.VISIBLE
        layout.bringToFront()

        val mp = mediaPlayer ?: return
        try {
            mp.detachViews()
        } catch (_: Exception) {
        }
        try {
            /* VLCVideoLayout + attachViews applies ScaleType (fit vs fill/crop). */
            mp.attachViews(layout, null, true, false)
            mp.videoScale = videoScale.toVlc()
            mp.updateVideoSurfaces()
        } catch (e: Exception) {
            Log.w(TAG, "attachViews: ${e.message}")
            error = "vout_attach"
            emit("error")
            return
        }

        val (user, pass) = resolveSmbAuth(primary, smbUser, smbPassword)
        if (!setMediaUri(primary, user, pass)) {
            maybeFallbackOrFail()
            return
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
                if (startMs > 0L) {
                    try {
                        mp.time = startMs
                        positionMs = startMs
                        startMs = 0L
                    } catch (_: Exception) {
                    }
                }
                try {
                    durationMs = mp.length.coerceAtLeast(0L)
                    positionMs = mp.time.coerceAtLeast(0L)
                } catch (_: Exception) {
                }
                maybeAutoSelectSpu()
                emit("play")
            }
            MediaPlayer.Event.ESAdded,
            MediaPlayer.Event.ESSelected,
            -> {
                maybeAutoSelectSpu()
            }
            MediaPlayer.Event.Paused -> {
                playing = false
                emit("pause")
            }
            MediaPlayer.Event.Stopped -> {
                /* Do not emit "stop" here — openMedia/stopInternal already manage
                 * lifecycle. Emitting would clear JS MC active and kill watch-together
                 * hostSession while a new open is still starting. */
                playing = false
            }
            MediaPlayer.Event.EndReached -> {
                playing = false
                emit("ended")
                stopInternal(emit = false)
            }
            MediaPlayer.Event.EncounteredError -> {
                opening.set(false)
                Log.w(TAG, "VLC error on $url")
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
        opening.set(false)
        try {
            mediaPlayer?.stop()
        } catch (_: Exception) {
        }
        try {
            mediaPlayer?.detachViews()
        } catch (_: Exception) {
        }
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
             * heartbeats, MC state, and onNativePlayerEvent need the JS loop. */
            wv.visibility = View.INVISIBLE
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
