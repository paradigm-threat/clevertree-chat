package chat.clevertree.room

import android.util.Log
import org.json.JSONArray
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.MulticastSocket
import java.net.URL
import java.nio.charset.StandardCharsets
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import javax.xml.parsers.DocumentBuilderFactory

/** Lightweight DLNA/UPnP MediaServer discovery + ContentDirectory browse. */
object ClevertreeDlna {
    private const val TAG = "ClevertreeDlna"
    private const val SSDP_ADDR = "239.255.255.250"
    private const val SSDP_PORT = 1900

    data class Server(
        val id: String,
        val name: String,
        val location: String,
        val controlUrl: String,
        val baseUrl: String,
    )

    private val servers = ConcurrentHashMap<String, Server>()

    fun discover(timeoutMs: Int = 4000): JSONObject {
        servers.clear()
        val message =
            "M-SEARCH * HTTP/1.1\r\n" +
                "HOST: 239.255.255.250:1900\r\n" +
                "MAN: \"ssdp:discover\"\r\n" +
                "MX: 2\r\n" +
                "ST: urn:schemas-upnp-org:device:MediaServer:1\r\n\r\n"
        val bytes = message.toByteArray(StandardCharsets.UTF_8)
        try {
            MulticastSocket().use { sock ->
                sock.soTimeout = 500
                sock.send(
                    DatagramPacket(
                        bytes,
                        bytes.size,
                        InetAddress.getByName(SSDP_ADDR),
                        SSDP_PORT,
                    ),
                )
                val deadline = System.currentTimeMillis() + timeoutMs.coerceIn(1000, 15000)
                val buf = ByteArray(4096)
                while (System.currentTimeMillis() < deadline) {
                    try {
                        val packet = DatagramPacket(buf, buf.size)
                        sock.receive(packet)
                        val text = String(packet.data, 0, packet.length, StandardCharsets.UTF_8)
                        val loc =
                            text
                                .lineSequence()
                                .firstOrNull { it.startsWith("LOCATION:", true) }
                                ?.substringAfter(':')
                                ?.trim()
                                ?: continue
                        ingestDeviceDescription(loc)
                    } catch (_: Exception) {
                        // timeout slice
                    }
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "discover: ${e.message}")
        }
        val arr = JSONArray()
        servers.values.forEach { s ->
            arr.put(JSONObject().put("id", s.id).put("name", s.name).put("location", s.location))
        }
        return JSONObject().put("ok", true).put("servers", arr)
    }

    private fun ingestDeviceDescription(location: String) {
        try {
            val xml = httpGet(location) ?: return
            val factory = DocumentBuilderFactory.newInstance()
            factory.isNamespaceAware = true
            val doc = factory.newDocumentBuilder().parse(xml.byteInputStream())
            val friendly =
                doc.getElementsByTagName("friendlyName").item(0)?.textContent?.trim()
                    ?: "MediaServer"
            val base =
                location.substringBeforeLast('/').let {
                    if (location.contains("://")) {
                        val u = URL(location)
                        "${u.protocol}://${u.host}${if (u.port > 0) ":${u.port}" else ""}"
                    } else {
                        it
                    }
                }
            var controlUrl: String? = null
            val services = doc.getElementsByTagName("service")
            for (i in 0 until services.length) {
                val svc = services.item(i)
                var type = ""
                var ctrl = ""
                val kids = svc.childNodes
                for (j in 0 until kids.length) {
                    val n = kids.item(j)
                    when (n.nodeName.substringAfter(':')) {
                        "serviceType" -> type = n.textContent.trim()
                        "controlURL" -> ctrl = n.textContent.trim()
                    }
                }
                if (type.contains("ContentDirectory", ignoreCase = true) && ctrl.isNotBlank()) {
                    controlUrl =
                        if (ctrl.startsWith("http")) {
                            ctrl
                        } else if (ctrl.startsWith("/")) {
                            base + ctrl
                        } else {
                            "$base/$ctrl"
                        }
                    break
                }
            }
            if (controlUrl.isNullOrBlank()) return
            val id = "dlna-" + UUID.nameUUIDFromBytes(location.toByteArray()).toString().take(12)
            servers[id] =
                Server(
                    id = id,
                    name = friendly,
                    location = location,
                    controlUrl = controlUrl,
                    baseUrl = base,
                )
        } catch (e: Exception) {
            Log.d(TAG, "desc $location: ${e.message}")
        }
    }

    fun browse(serverId: String, objectId: String): JSONObject {
        val server =
            servers[serverId]
                ?: return JSONObject().put("ok", false).put("error", "unknown_server")
        val oid = objectId.ifBlank { "0" }
        val soap =
            """<?xml version="1.0" encoding="utf-8"?>
<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">
  <s:Body>
    <u:Browse xmlns:u="urn:schemas-upnp-org:service:ContentDirectory:1">
      <ObjectID>$oid</ObjectID>
      <BrowseFlag>BrowseDirectChildren</BrowseFlag>
      <Filter>*</Filter>
      <StartingIndex>0</StartingIndex>
      <RequestedCount>200</RequestedCount>
      <SortCriteria></SortCriteria>
    </u:Browse>
  </s:Body>
</s:Envelope>"""
        val resp =
            httpPost(
                server.controlUrl,
                soap,
                "text/xml; charset=\"utf-8\"",
                "urn:schemas-upnp-org:service:ContentDirectory:1#Browse",
            ) ?: return JSONObject().put("ok", false).put("error", "browse_failed")

        val resultXml = extractTag(resp, "Result") ?: resp
        val decoded = unescapeXml(resultXml)
        val entries = JSONArray()
        val containerRe =
            Regex(
                """<(?:[^:>]+:)?container\b([^>]*)>(.*?)</(?:[^:>]+:)?container>""",
                setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL),
            )
        val itemRe =
            Regex(
                """<(?:[^:>]+:)?item\b([^>]*)>(.*?)</(?:[^:>]+:)?item>""",
                setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL),
            )
        containerRe.findAll(decoded).forEach { m ->
            val attrs = m.groupValues[1]
            val body = m.groupValues[2]
            val id = attr(attrs, "id") ?: return@forEach
            val title = extractTag(body, "title") ?: id
            entries.put(
                JSONObject()
                    .put("id", id)
                    .put("name", title)
                    .put("kind", "container")
                    .put("path", id)
                    .put("isDir", true),
            )
        }
        itemRe.findAll(decoded).forEach { m ->
            val attrs = m.groupValues[1]
            val body = m.groupValues[2]
            val id = attr(attrs, "id") ?: return@forEach
            val title = extractTag(body, "title") ?: id
            val clazz = extractTag(body, "class") ?: ""
            if (!clazz.contains("video", ignoreCase = true) &&
                !body.contains("video/", ignoreCase = true)
            ) {
                // still allow if has http res
            }
            val httpUrl = extractResHttp(body) ?: return@forEach
            if (!looksVideo(httpUrl, clazz) && !clazz.contains("video", true)) return@forEach
            entries.put(
                JSONObject()
                    .put("id", id)
                    .put("name", title)
                    .put("kind", "file")
                    .put("path", id)
                    .put("httpUrl", httpUrl)
                    .put("dlna_http", httpUrl)
                    .put("isDir", false),
            )
        }
        val parent = if (oid == "0") null else "0"
        return JSONObject()
            .put("ok", true)
            .put("path", oid)
            .put("parent", parent)
            .put("entries", entries)
    }

    fun open(serverId: String, objectId: String?, httpUrl: String?): JSONObject {
        val url =
            httpUrl?.takeIf { it.startsWith("http") }
                ?: run {
                    if (objectId.isNullOrBlank()) null
                    else {
                        val b = browse(serverId, parentGuess(objectId))
                        val entries = b.optJSONArray("entries") ?: JSONArray()
                        (0 until entries.length())
                            .map { entries.getJSONObject(it) }
                            .firstOrNull { it.optString("id") == objectId }
                            ?.optString("httpUrl")
                    }
                }
        if (url.isNullOrBlank()) {
            return JSONObject().put("ok", false).put("error", "no_http_url")
        }
        // Many Android TV WebViews reject raw DLNA URLs (query strings / odd paths).
        // Proxy through loopback like SMB so <video> gets a clean Range-capable mp4.
        // Length is resolved lazily on first stream open (HEAD is flaky/slow on some NAS).
        val remote = url
        val mime = guessMime(remote)
        val token = UUID.randomUUID().toString().replace("-", "").take(16)
        val lengthCache = longArrayOf(-1L)
        val source =
            object : ClevertreeHttpProxy.StreamSource {
                override fun contentLength(): Long = lengthCache[0]

                override fun contentType(): String = mime

                override fun openStream(offset: Long): java.io.InputStream {
                    // Encode '$' in miniDLNA object paths — HttpURLConnection can mishandle it.
                    val fetchUrl = remote.replace("$", "%24")
                    val conn = URL(fetchUrl).openConnection() as HttpURLConnection
                    conn.instanceFollowRedirects = true
                    conn.connectTimeout = 12000
                    conn.readTimeout = 60000
                    conn.setRequestProperty(
                        "User-Agent",
                        "VLC/3.0.0 LibVLC/3.0.0",
                    )
                    conn.setRequestProperty("Accept", "*/*")
                    conn.setRequestProperty("Connection", "close")
                    if (offset > 0) {
                        conn.setRequestProperty("Range", "bytes=$offset-")
                    }
                    conn.connect()
                    val code = conn.responseCode
                    if (code !in 200..299) {
                        val errBody =
                            try {
                                conn.errorStream?.bufferedReader()?.readText()?.take(200)
                            } catch (_: Exception) {
                                null
                            }
                        Log.w(TAG, "dlna upstream $code offset=$offset body=$errBody")
                        throw java.io.IOException("dlna upstream $code")
                    }
                    if (lengthCache[0] < 0) {
                        val cr = conn.getHeaderField("Content-Range")
                        val fromCr = cr?.substringAfterLast('/')?.toLongOrNull()
                        val cl = conn.getHeaderFieldLong("Content-Length", -1L)
                        lengthCache[0] =
                            fromCr
                                ?: if (offset == 0L && cl > 0) cl else lengthCache[0]
                        Log.i(
                            TAG,
                            "dlna stream ok code=$code len=${lengthCache[0]} type=${conn.contentType}",
                        )
                    }
                    return conn.inputStream
                }
            }
        val src =
            try {
                ClevertreeHttpProxy.register(token, source)
            } catch (e: Exception) {
                Log.w(TAG, "proxy register failed, falling back to direct URL: ${e.message}")
                remote
            }
        val title = remote.substringAfterLast('/').substringBefore('?')
        Log.i(TAG, "open proxied=${src.startsWith("http://127.0.0.1")} title=$title")
        return JSONObject()
            .put("ok", true)
            .put("src", src)
            /* Prefer upstream HTTP for libVLC (VLC UA); proxy remains for WebView. */
            .put("nativeSrc", remote)
            .put("dlna_http", remote)
            .put("title", title)
            .put("locator", objectId ?: remote)
            .put(
                "network",
                JSONObject()
                    .put("kind", "dlna")
                    .put("locator", objectId ?: "")
                    .put("dlna_http", remote),
            )
    }

    private fun guessMime(url: String): String {
        val path = url.lowercase().substringBefore('?')
        return when {
            path.endsWith(".webm") -> "video/webm"
            path.endsWith(".mkv") -> "video/x-matroska"
            path.endsWith(".mov") -> "video/quicktime"
            path.endsWith(".avi") -> "video/x-msvideo"
            path.endsWith(".m4v") -> "video/x-m4v"
            else -> "video/mp4"
        }
    }

    private fun parentGuess(objectId: String): String {
        // Many servers use hierarchical ids; fall back to root browse scan is expensive —
        // callers usually pass httpUrl from list.
        return "0"
    }

    private fun looksVideo(url: String, clazz: String): Boolean {
        if (clazz.contains("video", true)) return true
        val path = url.lowercase().substringBefore('?')
        return listOf(".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".ts").any { path.endsWith(it) }
    }

    private fun extractResHttp(body: String): String? {
        val re =
            Regex(
                """<(?:[^:>]+:)?res\b[^>]*>(https?://[^<]+)</(?:[^:>]+:)?res>""",
                RegexOption.IGNORE_CASE,
            )
        return re.find(body)?.groupValues?.get(1)?.trim()
    }

    private fun attr(attrs: String, name: String): String? {
        val re = Regex("""\b$name\s*=\s*"([^"]+)"""", RegexOption.IGNORE_CASE)
        return re.find(attrs)?.groupValues?.get(1)
    }

    private fun extractTag(xml: String, local: String): String? {
        val re =
            Regex(
                """<(?:[^:>]+:)?$local\b[^>]*>(.*?)</(?:[^:>]+:)?$local>""",
                setOf(RegexOption.IGNORE_CASE, RegexOption.DOT_MATCHES_ALL),
            )
        return re.find(xml)?.groupValues?.get(1)?.trim()
    }

    private fun unescapeXml(s: String): String =
        s.replace("&lt;", "<")
            .replace("&gt;", ">")
            .replace("&quot;", "\"")
            .replace("&apos;", "'")
            .replace("&amp;", "&")

    private fun httpGet(url: String): String? {
        return try {
            val conn = URL(url).openConnection() as HttpURLConnection
            conn.connectTimeout = 4000
            conn.readTimeout = 6000
            conn.requestMethod = "GET"
            conn.inputStream.bufferedReader().use { it.readText() }
        } catch (e: Exception) {
            Log.d(TAG, "GET $url: ${e.message}")
            null
        }
    }

    private fun httpPost(url: String, body: String, contentType: String, soapAction: String): String? {
        return try {
            val conn = URL(url).openConnection() as HttpURLConnection
            conn.connectTimeout = 5000
            conn.readTimeout = 10000
            conn.requestMethod = "POST"
            conn.doOutput = true
            conn.setRequestProperty("Content-Type", contentType)
            conn.setRequestProperty("SOAPAction", "\"$soapAction\"")
            conn.outputStream.use { it.write(body.toByteArray(StandardCharsets.UTF_8)) }
            val stream =
                if (conn.responseCode in 200..299) conn.inputStream else conn.errorStream
            stream?.bufferedReader()?.use { it.readText() }
        } catch (e: Exception) {
            Log.d(TAG, "POST $url: ${e.message}")
            null
        }
    }
}
