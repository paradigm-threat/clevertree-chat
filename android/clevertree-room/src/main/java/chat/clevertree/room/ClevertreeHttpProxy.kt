package chat.clevertree.room

import android.util.Log
import java.io.BufferedInputStream
import java.io.BufferedReader
import java.io.InputStream
import java.io.InputStreamReader
import java.io.OutputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.URLDecoder
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.concurrent.thread

/**
 * Loopback HTTP proxy with Range support for WebView `<video>` seeking.
 * Routes `/n/<token>/…` to a registered [StreamSource].
 */
object ClevertreeHttpProxy {
    private const val TAG = "ClevertreeHttpProxy"

    interface StreamSource {
        fun contentLength(): Long
        fun contentType(): String
        fun openStream(offset: Long): InputStream
    }

    @Volatile private var server: ServerSocket? = null
    @Volatile private var port: Int = 0
    private val running = AtomicBoolean(false)
    private val sources = ConcurrentHashMap<String, StreamSource>()
    private val pool = Executors.newCachedThreadPool()

    @Synchronized
    fun ensureStarted(): Int {
        if (running.get() && server != null && port > 0) return port
        val sock = ServerSocket(0, 50, InetAddress.getByName("127.0.0.1"))
        server = sock
        port = sock.localPort
        running.set(true)
        thread(name = "clevertree-http-proxy", isDaemon = true) {
            while (running.get()) {
                try {
                    val client = sock.accept()
                    pool.execute { handle(client) }
                } catch (_: Exception) {
                    if (!running.get()) break
                }
            }
        }
        Log.i(TAG, "listening on 127.0.0.1:$port")
        return port
    }

    fun register(token: String, source: StreamSource): String {
        val p = ensureStarted()
        sources[token] = source
        return "http://127.0.0.1:$p/n/${token}/media"
    }

    fun unregister(token: String) {
        sources.remove(token)
    }

    @Synchronized
    fun stop() {
        running.set(false)
        try {
            server?.close()
        } catch (_: Exception) {
        }
        server = null
        port = 0
        sources.clear()
    }

    private fun handle(socket: Socket) {
        socket.use { sock ->
            val input = BufferedReader(InputStreamReader(sock.getInputStream(), Charsets.ISO_8859_1))
            val out = sock.getOutputStream()
            val requestLine = input.readLine() ?: return
            val parts = requestLine.split(" ")
            if (parts.size < 2 || parts[0] != "GET" && parts[0] != "HEAD") {
                writeSimple(out, 405, "Method Not Allowed", "")
                return
            }
            val path = parts[1]
            val headers = LinkedHashMap<String, String>()
            while (true) {
                val line = input.readLine() ?: break
                if (line.isEmpty()) break
                val colon = line.indexOf(':')
                if (colon > 0) {
                    headers[line.substring(0, colon).trim().lowercase()] =
                        line.substring(colon + 1).trim()
                }
            }
            val m = Regex("^/n/([^/]+)/").find(path)
            if (m == null) {
                writeSimple(out, 404, "Not Found", "")
                return
            }
            val token = URLDecoder.decode(m.groupValues[1], "UTF-8")
            val source = sources[token]
            if (source == null) {
                writeSimple(out, 404, "Not Found", "")
                return
            }
            val length = source.contentLength()
            val type = source.contentType()
            val range = headers["range"]
            val headOnly = parts[0] == "HEAD"
            try {
                if (range != null && range.startsWith("bytes=") && length >= 0) {
                    val spec = range.removePrefix("bytes=")
                    val dash = spec.indexOf('-')
                    val start = spec.substring(0, dash).toLongOrNull() ?: 0L
                    val endRaw = if (dash < spec.length - 1) spec.substring(dash + 1) else ""
                    val end =
                        endRaw.toLongOrNull()?.coerceAtMost(length - 1) ?: (length - 1)
                    if (start >= length || start > end) {
                        writeSimple(out, 416, "Range Not Satisfiable", "")
                        return
                    }
                    val contentLen = end - start + 1
                    val header =
                        "HTTP/1.1 206 Partial Content\r\n" +
                            "Content-Type: $type\r\n" +
                            "Accept-Ranges: bytes\r\n" +
                            "Content-Range: bytes $start-$end/$length\r\n" +
                            "Content-Length: $contentLen\r\n" +
                            "Access-Control-Allow-Origin: *\r\n" +
                            "Connection: close\r\n\r\n"
                    out.write(header.toByteArray(Charsets.ISO_8859_1))
                    if (!headOnly) copyRange(source, start, contentLen, out)
                } else {
                    val header =
                        "HTTP/1.1 200 OK\r\n" +
                            "Content-Type: $type\r\n" +
                            "Accept-Ranges: bytes\r\n" +
                            (if (length >= 0) "Content-Length: $length\r\n" else "") +
                            "Access-Control-Allow-Origin: *\r\n" +
                            "Connection: close\r\n\r\n"
                    out.write(header.toByteArray(Charsets.ISO_8859_1))
                    if (!headOnly) copyRange(source, 0L, if (length >= 0) length else Long.MAX_VALUE, out)
                }
                out.flush()
            } catch (e: Exception) {
                Log.d(TAG, "client: ${e.message}")
            }
        }
    }

    private fun copyRange(source: StreamSource, offset: Long, count: Long, out: OutputStream) {
        source.openStream(offset).use { raw ->
            val input = BufferedInputStream(raw)
            val buf = ByteArray(64 * 1024)
            var remaining = count
            while (remaining > 0) {
                val n = input.read(buf, 0, minOf(buf.size.toLong(), remaining).toInt())
                if (n <= 0) break
                out.write(buf, 0, n)
                remaining -= n
            }
        }
    }

    private fun writeSimple(out: OutputStream, code: Int, reason: String, body: String) {
        val bytes = body.toByteArray(Charsets.UTF_8)
        val header =
            "HTTP/1.1 $code $reason\r\nContent-Type: text/plain\r\nContent-Length: ${bytes.size}\r\nConnection: close\r\n\r\n"
        out.write(header.toByteArray(Charsets.ISO_8859_1))
        out.write(bytes)
        out.flush()
    }
}
