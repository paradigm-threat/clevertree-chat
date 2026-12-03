package chat.clevertree.room

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.webkit.WebView
import org.json.JSONObject
import java.util.concurrent.Executors

/**
 * Dispatches network-library async calls from JavascriptInterface onto a worker
 * and delivers JSON via ClevertreeNetworkLibrary.onNativeResult(reqId, json).
 */
object ClevertreeNetworkBridge {
    private const val TAG = "ClevertreeNetBridge"
    private val main = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor()

    @Volatile private var webView: WebView? = null
    @Volatile private var appContext: Context? = null

    fun attach(context: Context, view: WebView?) {
        appContext = context.applicationContext
        webView = view
    }

    fun available(): Boolean = true

    fun dispatch(reqId: String, method: String, argsJson: String) {
        val ctx = appContext
        if (ctx == null) {
            deliver(reqId, JSONObject().put("ok", false).put("error", "no_context"))
            return
        }
        worker.execute {
            val result =
                try {
                    handle(ctx, method, JSONObject(if (argsJson.isBlank()) "{}" else argsJson))
                } catch (e: Exception) {
                    Log.w(TAG, "$method: ${e.message}", e)
                    JSONObject().put("ok", false).put("error", e.message ?: "error")
                }
            deliver(reqId, result)
        }
    }

    private fun handle(ctx: Context, method: String, args: JSONObject): JSONObject {
        return when (method) {
            "smbConnect" ->
                ClevertreeSmb.connect(
                    context = ctx,
                    host = args.optString("host"),
                    shareName = args.optString("share"),
                    username = args.optString("username"),
                    password = args.optString("password"),
                    label = args.optString("label"),
                )
            "smbConnectSaved" ->
                ClevertreeSmb.connectSaved(ctx, args.optString("connectionId"))
            "smbListDir" ->
                ClevertreeSmb.listDir(args.optString("connectionId"), args.optString("path", "/"))
            "smbOpen" ->
                ClevertreeSmb.open(args.optString("connectionId"), args.optString("path"))
            "smbForget" -> {
                ClevertreeSmb.forget(ctx, args.optString("connectionId"))
                JSONObject().put("ok", true)
            }
            "networkOpenLocator" -> {
                val kind = args.optString("kind")
                val locator = args.optString("locator")
                when (kind) {
                    "smb" -> ClevertreeSmb.openLocator(ctx, locator)
                    "dlna" ->
                        ClevertreeDlna.open(
                            args.optString("serverId"),
                            locator,
                            args.optString("dlna_http").ifBlank { null },
                        )
                    else -> JSONObject().put("ok", false).put("error", "bad_kind")
                }
            }
            "dlnaDiscover" -> ClevertreeDlna.discover(args.optInt("timeoutMs", 4000))
            "dlnaBrowse" ->
                ClevertreeDlna.browse(args.optString("serverId"), args.optString("objectId", "0"))
            "dlnaOpen" ->
                ClevertreeDlna.open(
                    args.optString("serverId"),
                    args.optString("objectId").ifBlank { null },
                    args.optString("httpUrl").ifBlank { args.optString("dlna_http").ifBlank { null } },
                )
            "networkClose" -> {
                ClevertreeSmb.closeAll()
                ClevertreeHttpProxy.stop()
                JSONObject().put("ok", true)
            }
            else -> JSONObject().put("ok", false).put("error", "unknown_method")
        }
    }

    private fun deliver(reqId: String, result: JSONObject) {
        val quotedId = JSONObject.quote(reqId)
        val quotedJson = JSONObject.quote(result.toString())
        main.post {
            val wv = webView ?: return@post
            wv.evaluateJavascript(
                "(function(){try{var N=window.ClevertreeNetworkLibrary;" +
                    "if(N&&typeof N.onNativeResult==='function'){N.onNativeResult($quotedId,$quotedJson);}}" +
                    "catch(e){}})();",
                null,
            )
        }
    }
}
