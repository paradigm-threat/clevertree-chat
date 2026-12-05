package chat.clevertree.room

import android.Manifest
import android.annotation.SuppressLint
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.ViewGroup
import android.webkit.JavascriptInterface
import android.webkit.PermissionRequest
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import androidx.webkit.WebViewAssetLoader
import org.json.JSONObject

/**
 * Embeddable Clevertree rich chat room (IRC + SI panel) with media upload/playback
 * and protective covers — same UI as the web room, hosted in a WebView.
 *
 * Host apps should declare CAMERA, RECORD_AUDIO, INTERNET, POST_NOTIFICATIONS
 * (for local IRC alerts), and CHANGE_WIFI_MULTICAST_STATE (LAN watch-together) in their
 * manifest.
 * On Android TV (`config.tv` or auto-detected), enables D-pad focus + dictate bridge.
 */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun ClevertreeRoom(
    config: ClevertreeRoomConfig,
    modifier: Modifier = Modifier,
    onPermissionRequest: ((PermissionRequest) -> Unit)? = null,
) {
    val context = LocalContext.current
    val tvMode = config.tv || ClevertreeTv.isTelevision(context)
    val effectiveConfig = remember(config, tvMode) { if (tvMode && !config.tv) config.copy(tv = true) else config }

    var pendingPermission by remember { mutableStateOf<PermissionRequest?>(null) }
    var fileResultHandler by remember { mutableStateOf<((Array<Uri>?) -> Unit)?>(null) }
    var chromeClient by remember { mutableStateOf<ClevertreeRoomWebChromeClient?>(null) }
    var webViewRef by remember { mutableStateOf<WebView?>(null) }
    var dictate by remember { mutableStateOf<ClevertreeDictate?>(null) }

    val mainHandler = remember { Handler(Looper.getMainLooper()) }

    fun injectTranscript(text: String) {
        val wv = webViewRef ?: return
        val payload = JSONObject.quote(text)
        wv.evaluateJavascript(
            "(function(){try{if(window.CleverTreeRoom&&typeof CleverTreeRoom.tvInjectTranscript==='function')" +
                "{CleverTreeRoom.tvInjectTranscript($payload);}}" +
                "catch(e){}})();",
            null,
        )
    }

    fun runMediaCommand(cmd: String) {
        if (ClevertreePlayer.handleMediaCommand(cmd)) return
        val wv = webViewRef ?: return
        val payload = JSONObject.quote(cmd)
        wv.evaluateJavascript(
            "(function(){try{if(window.CleverTreeRoom&&typeof CleverTreeRoom.tvMediaCommand==='function')" +
                "{CleverTreeRoom.tvMediaCommand($payload);}}" +
                "catch(e){}})();",
            null,
        )
    }

    fun ensureDictate(): ClevertreeDictate {
        dictate?.let { return it }
        val d =
            ClevertreeDictate(
                context = context.applicationContext,
                onResult = { text -> mainHandler.post { injectTranscript(text) } },
                onError = { /* soft-fail; UI stays usable */ },
            )
        dictate = d
        return d
    }

    fun startDictateFlow() {
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            return
        }
        ensureDictate().start()
    }

    val permissionLauncher =
        rememberLauncherForActivityResult(
            ActivityResultContracts.RequestMultiplePermissions(),
        ) { grants ->
            val req = pendingPermission
            pendingPermission = null
            if (req == null) {
                if (grants[Manifest.permission.RECORD_AUDIO] == true && tvMode) {
                    startDictateFlow()
                }
                return@rememberLauncherForActivityResult
            }
            val ok =
                grants.values.any { it } ||
                    ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) ==
                    PackageManager.PERMISSION_GRANTED ||
                    ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
                    PackageManager.PERMISSION_GRANTED
            if (ok) {
                req.grant(req.resources)
            } else {
                req.deny()
            }
        }

    val dictatePermissionLauncher =
        rememberLauncherForActivityResult(
            ActivityResultContracts.RequestPermission(),
        ) { granted ->
            if (granted) startDictateFlow()
        }

    val notifyPermissionLauncher =
        rememberLauncherForActivityResult(
            ActivityResultContracts.RequestPermission(),
        ) { /* JS re-checks notificationsEnabled() */ }

    fun requestDictate() {
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED
        ) {
            startDictateFlow()
        } else {
            dictatePermissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
        }
    }

    fun askNotifyPermission() {
        ClevertreeNotify.ensureChannel(context)
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) ==
            PackageManager.PERMISSION_GRANTED
        ) {
            return
        }
        notifyPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
    }

    LaunchedEffect(Unit) {
        ClevertreeNotify.ensureChannel(context)
    }

    val fileChooserLauncher =
        rememberLauncherForActivityResult(
            ActivityResultContracts.StartActivityForResult(),
        ) { result ->
            val handler = fileResultHandler
            fileResultHandler = null
            if (handler == null) {
                chromeClient?.deliverFileChooserResult(null)
                return@rememberLauncherForActivityResult
            }
            val data = result.data
            val uris =
                when {
                    data?.clipData != null -> {
                        val clip = data.clipData!!
                        Array(clip.itemCount) { i -> clip.getItemAt(i).uri }
                    }
                    data?.data != null -> arrayOf(data.data!!)
                    else -> null
                }
            handler(uris)
        }

    val handlePermission: (PermissionRequest) -> Unit =
        onPermissionRequest
            ?: { request ->
                val needCamera =
                    request.resources.any { it == PermissionRequest.RESOURCE_VIDEO_CAPTURE }
                val needMic =
                    request.resources.any { it == PermissionRequest.RESOURCE_AUDIO_CAPTURE }
                val missing = mutableListOf<String>()
                if (needCamera &&
                    ContextCompat.checkSelfPermission(context, Manifest.permission.CAMERA) !=
                    PackageManager.PERMISSION_GRANTED
                ) {
                    missing += Manifest.permission.CAMERA
                }
                if (needMic &&
                    ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) !=
                    PackageManager.PERMISSION_GRANTED
                ) {
                    missing += Manifest.permission.RECORD_AUDIO
                }
                if (missing.isEmpty()) {
                    request.grant(request.resources)
                } else {
                    pendingPermission = request
                    permissionLauncher.launch(missing.toTypedArray())
                }
            }

    val url = remember(effectiveConfig) { effectiveConfig.assetUrl() }

    DisposableEffect(Unit) {
        onDispose {
            dictate?.stop()
            dictate = null
            ClevertreePlayer.detach()
            ClevertreeRtpPresence.stop()
            ClevertreeRtpPresence.attach(null)
            ClevertreeLan.stop()
            ClevertreeLan.attach(null)
            ClevertreeSmb.closeAll()
            ClevertreeHttpProxy.stop()
            ClevertreeNetworkBridge.attach(context.applicationContext, null)
        }
    }

    AndroidView(
        factory = { ctx ->
            val assetLoader =
                WebViewAssetLoader.Builder()
                    .addPathHandler("/assets/", WebViewAssetLoader.AssetsPathHandler(ctx))
                    .build()
            fun handleRoomKey(keyCode: Int, event: KeyEvent): Boolean {
                if (event.action != KeyEvent.ACTION_DOWN) return false
                val cinema = ClevertreePlayer.isActive()
                val media = ClevertreeTv.mediaCommandForKey(keyCode, event.action, cinema)
                if (media != null) {
                    runMediaCommand(media)
                    return true
                }
                if (tvMode && ClevertreeTv.isVoiceAssistKey(keyCode)) {
                    requestDictate()
                    return true
                }
                return false
            }
            val root =
                FrameLayout(ctx).apply {
                    layoutParams =
                        ViewGroup.LayoutParams(
                            ViewGroup.LayoutParams.MATCH_PARENT,
                            ViewGroup.LayoutParams.MATCH_PARENT,
                        )
                    isFocusable = true
                    isFocusableInTouchMode = true
                    descendantFocusability = ViewGroup.FOCUS_AFTER_DESCENDANTS
                    /* Cinema hides the WebView — root must still eat D-pad / Back. */
                    setOnKeyListener { _, keyCode, event ->
                        handleRoomKey(keyCode, event)
                    }
                }
            val webView =
                WebView(ctx).apply {
                    if ((ctx.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) != 0) {
                        WebView.setWebContentsDebuggingEnabled(true)
                    }
                    layoutParams =
                        FrameLayout.LayoutParams(
                            ViewGroup.LayoutParams.MATCH_PARENT,
                            ViewGroup.LayoutParams.MATCH_PARENT,
                        )
                    isFocusable = true
                    isFocusableInTouchMode = true
                    ClevertreeLan.attach(this)
                    ClevertreeRtpPresence.attach(this)
                    ClevertreeNetworkBridge.attach(ctx.applicationContext, this)
                    setOnTouchListener { v, event ->
                        if (event.action == MotionEvent.ACTION_DOWN) {
                            v.requestFocus()
                        }
                        false
                    }
                    setOnKeyListener { _, keyCode, event ->
                        handleRoomKey(keyCode, event)
                    }
                    settings.javaScriptEnabled = true
                    settings.domStorageEnabled = true
                    settings.allowFileAccess = true
                    settings.allowContentAccess = true
                    settings.mediaPlaybackRequiresUserGesture = false
                    settings.cacheMode = WebSettings.LOAD_DEFAULT
                    /* ALWAYS_ALLOW: SMB/DLNA loopback proxy is http://127.0.0.1 while the
                     * room loads from https://appassets.androidplatform.net. */
                    settings.mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
                    addJavascriptInterface(
                        object {
                            @JavascriptInterface
                            fun startDictate() {
                                mainHandler.post { requestDictate() }
                            }

                            @JavascriptInterface
                            fun stopDictate() {
                                mainHandler.post { dictate?.stop() }
                            }

                            @JavascriptInterface
                            fun isTv(): Boolean = tvMode

                            @JavascriptInterface
                            fun notifyMessage(
                                channel: String?,
                                nick: String?,
                                preview: String?,
                            ) {
                                val appCtx = ctx.applicationContext
                                mainHandler.post {
                                    ClevertreeNotify.notifyMessage(
                                        appCtx,
                                        channel.orEmpty(),
                                        nick.orEmpty(),
                                        preview.orEmpty(),
                                    )
                                }
                            }

                            @JavascriptInterface
                            fun requestNotifyPermission() {
                                mainHandler.post { askNotifyPermission() }
                            }

                            @JavascriptInterface
                            fun notificationsEnabled(): Boolean =
                                ClevertreeNotify.areNotificationsEnabled(ctx.applicationContext)

                            /** LAN watch-together: UDP multicast presence (URL + playhead). */
                            @JavascriptInterface
                            fun lanAvailable(): Boolean = ClevertreeLan.available()

                            @JavascriptInterface
                            fun lanStart() {
                                mainHandler.post { ClevertreeLan.start(ctx.applicationContext) }
                            }

                            @JavascriptInterface
                            fun lanStop() {
                                mainHandler.post { ClevertreeLan.stop() }
                            }

                            @JavascriptInterface
                            fun lanSend(json: String?) {
                                if (json.isNullOrBlank()) return
                                ClevertreeLan.send(json)
                            }

                            /** Media RTP presence probe (Receiver Mode only). */
                            @JavascriptInterface
                            fun rtpPresenceStart() {
                                mainHandler.post {
                                    if (ClevertreePlayer.isRtpBroadcasting()) return@post
                                    ClevertreeRtpPresence.start(ctx.applicationContext)
                                }
                            }

                            @JavascriptInterface
                            fun rtpPresenceStop() {
                                mainHandler.post { ClevertreeRtpPresence.stop() }
                            }

                            @JavascriptInterface
                            fun rtpPresenceRunning(): Boolean = ClevertreeRtpPresence.isRunning()

                            @JavascriptInterface
                            fun rtpPresenceLive(): Boolean = ClevertreeRtpPresence.isLive()

                            @JavascriptInterface
                            fun networkAvailable(): Boolean = ClevertreeNetworkBridge.available()

                            @JavascriptInterface
                            fun networkCall(reqId: String?, method: String?, argsJson: String?) {
                                if (reqId.isNullOrBlank() || method.isNullOrBlank()) return
                                ClevertreeNetworkBridge.dispatch(reqId, method, argsJson.orEmpty())
                            }

                            /** libVLC native cinema — Advanced Video player → Native. */
                            @JavascriptInterface
                            fun playerAvailable(): Boolean = ClevertreePlayer.available()

                            @JavascriptInterface
                            fun playerPlay(optsJson: String?): String =
                                ClevertreePlayer.play(optsJson.orEmpty())

                            @JavascriptInterface
                            fun playerPause() {
                                ClevertreePlayer.pause()
                            }

                            @JavascriptInterface
                            fun playerResume() {
                                ClevertreePlayer.resume()
                            }

                            @JavascriptInterface
                            fun playerSeek(ms: Long) {
                                ClevertreePlayer.seek(ms)
                            }

                            @JavascriptInterface
                            fun playerSetRate(rate: Float) {
                                ClevertreePlayer.setRate(rate)
                            }

                            @JavascriptInterface
                            fun playerStop() {
                                ClevertreePlayer.stop()
                            }

                            @JavascriptInterface
                            fun playerGetState(): String = ClevertreePlayer.getStateJson()

                            @JavascriptInterface
                            fun playerActive(): Boolean = ClevertreePlayer.isActive()

                            @JavascriptInterface
                            fun playerGetScale(): String = ClevertreePlayer.getScale()

                            @JavascriptInterface
                            fun playerSetScale(mode: String?): String =
                                ClevertreePlayer.setScale(mode)

                            @JavascriptInterface
                            fun playerCycleScale(): String = ClevertreePlayer.cycleScale()

                            @JavascriptInterface
                            fun playerGetSpuTracks(): String = ClevertreePlayer.getSpuTracksJson()

                            @JavascriptInterface
                            fun playerCycleSpu(): String = ClevertreePlayer.cycleSpu()

                            @JavascriptInterface
                            fun playerStartRtpBroadcast(): String =
                                ClevertreePlayer.startRtpBroadcast()

                            @JavascriptInterface
                            fun playerStopRtpBroadcast(): String =
                                ClevertreePlayer.stopRtpBroadcast()

                            @JavascriptInterface
                            fun playerRtpUrl(): String = ClevertreePlayer.rtpUrl()

                            @JavascriptInterface
                            fun playerRtpBroadcasting(): Boolean =
                                ClevertreePlayer.isRtpBroadcasting()

                            @JavascriptInterface
                            fun openExternal(url: String?): String =
                                ClevertreePlayer.openExternal(url.orEmpty())
                        },
                        "AndroidRoom",
                    )
                    webViewClient =
                        object : WebViewClient() {
                            override fun shouldInterceptRequest(
                                view: WebView?,
                                request: WebResourceRequest,
                            ) = assetLoader.shouldInterceptRequest(request.url)

                            override fun onPageFinished(
                                view: WebView?,
                                finishedUrl: String?,
                            ) {
                                super.onPageFinished(view, finishedUrl)
                                view?.post {
                                    view.requestFocus()
                                    if (tvMode) {
                                        view.evaluateJavascript(
                                            "(function(){try{if(window.CleverTreeRoom&&typeof CleverTreeRoom.tvBoot==='function')" +
                                                "{CleverTreeRoom.tvBoot();}}catch(e){}})();",
                                            null,
                                        )
                                    }
                                }
                            }
                        }
                    val client =
                        ClevertreeRoomWebChromeClient(
                            onPermissionRequest = handlePermission,
                            onFileChooser = { intent, deliver ->
                                fileResultHandler = deliver
                                try {
                                    fileChooserLauncher.launch(intent)
                                    true
                                } catch (_: Exception) {
                                    fileResultHandler = null
                                    false
                                }
                            },
                        )
                    chromeClient = client
                    webChromeClient = client
                    webViewRef = this
                    loadUrl(url)
                    if (tvMode) {
                        post { requestFocus() }
                    }
                }
            root.addView(webView)
            ClevertreePlayer.attach(ctx.applicationContext, root, webView)
            root
        },
        modifier =
            modifier
                .fillMaxSize()
                .navigationBarsPadding()
                .imePadding(),
        update = { root ->
            val webView = root.getChildAt(0) as? WebView
            if (webView != null) {
                webViewRef = webView
                ClevertreeLan.attach(webView)
                ClevertreeRtpPresence.attach(webView)
                ClevertreeNetworkBridge.attach(context.applicationContext, webView)
                ClevertreePlayer.attach(context.applicationContext, root, webView)
                if (webView.url != url) {
                    webView.loadUrl(url)
                }
            }
        },
    )
}
