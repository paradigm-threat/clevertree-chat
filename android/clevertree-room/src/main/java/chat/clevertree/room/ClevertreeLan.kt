package chat.clevertree.room

import android.content.Context
import android.net.wifi.WifiManager
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.webkit.WebView
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.MulticastSocket
import java.net.NetworkInterface
import java.nio.charset.StandardCharsets
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread

/**
 * LAN group-watch presence: UDP multicast beacon ↔ WebView.
 *
 * Session payload is owned by fronts/room/watch-together.js (URL + playhead).
 * This bridge only ships JSON packets; it never re-encodes media.
 */
object ClevertreeLan {
    private const val TAG = "ClevertreeLan"
    const val PORT = 38472
    const val GROUP = "239.255.77.88"
    private const val MAX_PACKET = 4096

    private val running = AtomicBoolean(false)
    private val mainHandler = Handler(Looper.getMainLooper())

    @Volatile private var webView: WebView? = null
    @Volatile private var multicastLock: WifiManager.MulticastLock? = null
    @Volatile private var recvSocket: MulticastSocket? = null
    @Volatile private var sendSocket: DatagramSocket? = null
    @Volatile private var groupAddr: InetAddress? = null
    @Volatile private var recvThread: Thread? = null

    fun attach(view: WebView?) {
        webView = view
    }

    fun available(): Boolean = true

    @Synchronized
    fun start(context: Context) {
        if (running.getAndSet(true)) return
        val app = context.applicationContext
        try {
            val wifi = app.applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
            if (wifi != null) {
                val lock =
                    wifi.createMulticastLock("clevertree-watch").apply {
                        setReferenceCounted(false)
                        acquire()
                    }
                multicastLock = lock
            }
            val group = InetAddress.getByName(GROUP)
            groupAddr = group
            val sock =
                MulticastSocket(null).apply {
                    reuseAddress = true
                    bind(InetSocketAddress(PORT))
                    try {
                        joinGroup(
                            InetSocketAddress(group, PORT),
                            preferredInterface(),
                        )
                    } catch (_: Exception) {
                        @Suppress("DEPRECATION")
                        joinGroup(group)
                    }
                }
            recvSocket = sock
            sendSocket = DatagramSocket()
            recvThread =
                thread(name = "clevertree-lan-recv", isDaemon = true) {
                    val buf = ByteArray(MAX_PACKET)
                    while (running.get()) {
                        try {
                            val packet = DatagramPacket(buf, buf.size)
                            sock.receive(packet)
                            if (packet.length <= 0) continue
                            val text =
                                String(
                                    packet.data,
                                    packet.offset,
                                    packet.length,
                                    StandardCharsets.UTF_8,
                                )
                            logWatchPacket("recv", text)
                            deliver(text)
                        } catch (e: Exception) {
                            if (running.get()) {
                                Log.d(TAG, "recv: ${e.message}")
                            }
                        }
                    }
                }
            Log.i(TAG, "LAN watch listen on $GROUP:$PORT")
        } catch (e: Exception) {
            Log.w(TAG, "LAN start failed: ${e.message}")
            stop()
        }
    }

    @Synchronized
    fun stop() {
        if (!running.getAndSet(false) && recvSocket == null) return
        running.set(false)
        try {
            recvSocket?.close()
        } catch (_: Exception) {
        }
        recvSocket = null
        try {
            sendSocket?.close()
        } catch (_: Exception) {
        }
        sendSocket = null
        try {
            multicastLock?.release()
        } catch (_: Exception) {
        }
        multicastLock = null
        recvThread = null
        groupAddr = null
    }

    fun send(json: String) {
        if (json.isBlank()) return
        if (!running.get()) return
        val group = groupAddr ?: return
        thread(name = "clevertree-lan-send", isDaemon = true) {
            try {
                val bytes = json.toByteArray(StandardCharsets.UTF_8)
                if (bytes.size > MAX_PACKET) return@thread
                val packet = DatagramPacket(bytes, bytes.size, group, PORT)
                val sock = sendSocket
                if (sock != null && !sock.isClosed) {
                    sock.send(packet)
                } else {
                    DatagramSocket().use { it.send(packet) }
                }
                logWatchPacket("send", json)
            } catch (e: Exception) {
                Log.d(TAG, "send: ${e.message}")
            }
        }
    }

    private fun logWatchPacket(dir: String, json: String) {
        try {
            val o = JSONObject(json)
            if (o.optString("type") != "watch") return
            val op = o.optString("op", "?")
            val cast = o.optString("cast_id", "")
            val nick = o.optString("nick", "")
            val title = o.optString("title", "")
            val pos = o.optLong("position_ms", 0L)
            Log.i(
                TAG,
                "$dir op=$op cast=$cast nick=$nick title=$title pos=${pos}ms",
            )
        } catch (_: Exception) {
            Log.d(TAG, "$dir bytes=${json.length}")
        }
    }

    private fun preferredInterface(): NetworkInterface? {
        return try {
            NetworkInterface.getNetworkInterfaces()?.toList()?.firstOrNull { ni ->
                ni.isUp && !ni.isLoopback && ni.supportsMulticast()
            }
        } catch (_: Exception) {
            null
        }
    }

    private fun deliver(json: String) {
        // Validate quickly so we don't eval junk.
        try {
            JSONObject(json)
        } catch (_: Exception) {
            return
        }
        val quoted = JSONObject.quote(json)
        mainHandler.post {
            val wv = webView ?: return@post
            wv.evaluateJavascript(
                "(function(){try{var W=window.ClevertreeWatchTogether;" +
                    "if(W&&typeof W.onLanMessage==='function'){W.onLanMessage($quoted);}}" +
                    "catch(e){}})();",
                null,
            )
        }
    }
}
