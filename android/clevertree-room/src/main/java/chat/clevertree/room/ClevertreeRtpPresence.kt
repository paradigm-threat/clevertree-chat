package chat.clevertree.room

import android.content.Context
import android.net.wifi.WifiManager
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import android.webkit.WebView
import java.net.DatagramPacket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.MulticastSocket
import java.net.NetworkInterface
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread

/**
 * Lightweight probe for Watch Together media RTP multicast
 * ([ClevertreePlayer.RTP_GROUP]:[ClevertreePlayer.RTP_PORT]).
 *
 * Does not decode — any UDP datagram counts as "live". JS arms this only while
 * Receiver Mode is on; host devices that are broadcasting must not start it.
 */
object ClevertreeRtpPresence {
    private const val TAG = "ClevertreeRtpPresence"
    private const val SILENCE_MS = 4_000L
    private const val POLL_MS = 1_000L

    private val running = AtomicBoolean(false)
    private val mainHandler = Handler(Looper.getMainLooper())

    @Volatile private var webView: WebView? = null
    @Volatile private var multicastLock: WifiManager.MulticastLock? = null
    @Volatile private var recvSocket: MulticastSocket? = null
    @Volatile private var recvThread: Thread? = null
    @Volatile private var pollRunnable: Runnable? = null
    @Volatile private var lastPacketElapsed = 0L
    @Volatile private var live = false

    fun attach(view: WebView?) {
        webView = view
    }

    @Synchronized
    fun start(context: Context) {
        if (running.getAndSet(true)) return
        val app = context.applicationContext
        lastPacketElapsed = 0L
        live = false
        try {
            val wifi = app.getSystemService(Context.WIFI_SERVICE) as? WifiManager
            if (wifi != null) {
                val lock =
                    wifi.createMulticastLock("clevertree-rtp-presence").apply {
                        setReferenceCounted(false)
                        acquire()
                    }
                multicastLock = lock
            }
            val group = InetAddress.getByName(ClevertreePlayer.RTP_GROUP)
            val sock =
                MulticastSocket(null).apply {
                    reuseAddress = true
                    bind(InetSocketAddress(ClevertreePlayer.RTP_PORT))
                    try {
                        joinGroup(
                            InetSocketAddress(group, ClevertreePlayer.RTP_PORT),
                            preferredInterface(),
                        )
                    } catch (_: Exception) {
                        @Suppress("DEPRECATION")
                        joinGroup(group)
                    }
                }
            recvSocket = sock
            recvThread =
                thread(name = "clevertree-rtp-presence", isDaemon = true) {
                    val buf = ByteArray(2048)
                    while (running.get()) {
                        try {
                            val packet = DatagramPacket(buf, buf.size)
                            sock.receive(packet)
                            if (packet.length <= 0) continue
                            lastPacketElapsed = SystemClock.elapsedRealtime()
                            if (!live) {
                                live = true
                                deliver(true)
                            }
                        } catch (e: Exception) {
                            if (running.get()) {
                                Log.d(TAG, "recv: ${e.message}")
                            }
                        }
                    }
                }
            val poll =
                object : Runnable {
                    override fun run() {
                        if (!running.get()) return
                        val last = lastPacketElapsed
                        val now = SystemClock.elapsedRealtime()
                        if (live && (last <= 0L || now - last >= SILENCE_MS)) {
                            live = false
                            deliver(false)
                        }
                        pollRunnable = this
                        mainHandler.postDelayed(this, POLL_MS)
                    }
                }
            pollRunnable = poll
            mainHandler.postDelayed(poll, POLL_MS)
            Log.i(
                TAG,
                "RTP presence listen on ${ClevertreePlayer.RTP_GROUP}:${ClevertreePlayer.RTP_PORT}",
            )
        } catch (e: Exception) {
            Log.w(TAG, "RTP presence start failed: ${e.message}")
            stop()
        }
    }

    @Synchronized
    fun stop() {
        if (!running.getAndSet(false) && recvSocket == null) return
        running.set(false)
        pollRunnable?.let { mainHandler.removeCallbacks(it) }
        pollRunnable = null
        try {
            recvSocket?.close()
        } catch (_: Exception) {
        }
        recvSocket = null
        recvThread = null
        try {
            multicastLock?.release()
        } catch (_: Exception) {
        }
        multicastLock = null
        if (live) {
            live = false
            deliver(false)
        }
        lastPacketElapsed = 0L
        Log.i(TAG, "RTP presence stopped")
    }

    fun isRunning(): Boolean = running.get()

    fun isLive(): Boolean = live

    private fun preferredInterface(): NetworkInterface? {
        return try {
            NetworkInterface.getNetworkInterfaces()?.toList()?.firstOrNull { ni ->
                ni.isUp && !ni.isLoopback && ni.supportsMulticast()
            }
        } catch (_: Exception) {
            null
        }
    }

    private fun deliver(isLive: Boolean) {
        val js =
            "(function(){try{var W=window.ClevertreeWatchTogether;" +
                "if(W&&typeof W.onRtpPresence==='function')" +
                "{W.onRtpPresence({live:" +
                isLive +
                "});}}" +
                "catch(e){}})();"
        mainHandler.post {
            val wv = webView ?: return@post
            try {
                wv.evaluateJavascript(js, null)
            } catch (e: Exception) {
                Log.d(TAG, "deliver: ${e.message}")
            }
        }
    }
}
