package chat.clevertree.room

import android.content.Context
import android.util.Log
import com.hierynomus.msdtyp.AccessMask
import com.hierynomus.msfscc.FileAttributes
import com.hierynomus.mssmb2.SMB2CreateDisposition
import com.hierynomus.mssmb2.SMB2ShareAccess
import com.hierynomus.mssmb2.SMB2Dialect
import com.hierynomus.smbj.SMBClient
import com.hierynomus.smbj.SmbConfig
import com.hierynomus.smbj.auth.AuthenticationContext
import com.hierynomus.smbj.connection.Connection
import com.hierynomus.smbj.session.Session
import com.hierynomus.smbj.share.DiskShare
import org.json.JSONArray
import org.json.JSONObject
import java.io.InputStream
import java.util.EnumSet
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap

object ClevertreeSmb {
    private const val TAG = "ClevertreeSmb"

    data class Conn(
        val id: String,
        val host: String,
        val shareName: String,
        val label: String,
        val client: SMBClient,
        val connection: Connection,
        val session: Session,
        val share: DiskShare,
    )

    private val conns = ConcurrentHashMap<String, Conn>()
    private val proxyTokens = ConcurrentHashMap<String, String>()

    private val videoExt =
        setOf(
            "mp4", "m4v", "webm", "mkv", "mov", "avi", "ts", "m2ts", "mpg", "mpeg", "wmv", "flv", "ogv",
        )

    /**
     * Guest/anon on some Android TV keystores NPE in SMB3 key derivation — stay on SMB2.
     * Authed user/pass shares may negotiate SMB 3.x.
     */
    private fun smbConfig(authed: Boolean): SmbConfig {
        val b =
            SmbConfig.builder()
                .withEncryptData(false)
                .withSigningRequired(false)
                .withMultiProtocolNegotiate(true)
        if (authed) {
            b.withDialects(
                SMB2Dialect.SMB_3_1_1,
                SMB2Dialect.SMB_3_0_2,
                SMB2Dialect.SMB_3_0,
                SMB2Dialect.SMB_2_1,
                SMB2Dialect.SMB_2_0_2,
            )
        } else {
            b.withDialects(SMB2Dialect.SMB_2_1, SMB2Dialect.SMB_2_0_2)
        }
        return b.build()
    }

    fun connectionOrNull(connectionId: String): Conn? = conns[connectionId]

    fun findConn(host: String, share: String): Conn? =
        conns.values.firstOrNull {
            it.host.equals(host, true) && it.shareName.equals(share, true)
        }

    /** libVLC / advertise URI for an open SMB connection + path (smb://host/share/path). */
    fun smbUri(connectionId: String, path: String): String {
        val c = conns[connectionId] ?: return ""
        return locatorFor(c, path)
    }

    private fun authContexts(username: String, password: String): List<AuthenticationContext> {
        if (username.isNotBlank()) {
            return listOf(AuthenticationContext(username, password.toCharArray(), ""))
        }
        // Guest first; anonymous / empty-user fallbacks for NAS Public shares on broken guest crypto.
        return listOf(
            AuthenticationContext.guest(),
            AuthenticationContext.anonymous(),
            AuthenticationContext("", CharArray(0), ""),
            AuthenticationContext("guest", CharArray(0), ""),
        )
    }

    fun connect(
        context: Context,
        host: String,
        shareName: String,
        username: String,
        password: String,
        label: String,
        connectionId: String? = null,
    ): JSONObject {
        val id = connectionId ?: ("smb-" + UUID.randomUUID().toString().take(8))
        close(id)
        val authed = username.isNotBlank()
        val client = SMBClient(smbConfig(authed))
        val connection = client.connect(host)
        var session: Session? = null
        var lastErr: Throwable? = null
        for (auth in authContexts(username, password)) {
            try {
                session = connection.authenticate(auth)
                break
            } catch (t: Throwable) {
                lastErr = t
                Log.w(TAG, "auth failed (${auth.username}): ${t.message}")
            }
        }
        val okSession =
            session
                ?: run {
                    try {
                        connection.close()
                    } catch (_: Throwable) {
                    }
                    try {
                        client.close()
                    } catch (_: Throwable) {
                    }
                    throw (lastErr ?: IllegalStateException("smb auth failed"))
                }
        val share = okSession.connectShare(shareName) as DiskShare
        conns[id] =
            Conn(
                id = id,
                host = host,
                shareName = shareName,
                label = label,
                client = client,
                connection = connection,
                session = okSession,
                share = share,
            )
        try {
            ClevertreeNetworkCreds.saveSmb(context, id, host, shareName, username, password, label)
        } catch (t: Throwable) {
            // Connect still succeeds if keystore-backed prefs are broken on some TVs.
            Log.w(TAG, "saveSmb skipped: ${t.message}", t)
        }
        return JSONObject()
            .put("ok", true)
            .put("connectionId", id)
            .put("label", label)
            .put("host", host)
            .put("share", shareName)
    }

    fun connectSaved(context: Context, connectionId: String): JSONObject {
        conns[connectionId]?.let {
            return JSONObject().put("ok", true).put("connectionId", connectionId)
        }
        val cred = ClevertreeNetworkCreds.loadSmb(context, connectionId)
            ?: return JSONObject().put("ok", false).put("error", "unknown_share")
        return connect(
            context = context,
            host = cred.getString("host"),
            shareName = cred.getString("share"),
            username = cred.optString("username", ""),
            password = cred.optString("password", ""),
            label = cred.optString("label", ""),
            connectionId = connectionId,
        )
    }

    fun listDir(connectionId: String, path: String): JSONObject {
        val c =
            conns[connectionId]
                ?: return JSONObject().put("ok", false).put("error", "not_connected")
        val norm = normalizePath(path)
        val entries = JSONArray()
        try {
            for (fi in c.share.list(norm.removePrefix("/").ifEmpty { "" })) {
                val name = fi.fileName ?: continue
                if (name == "." || name == "..") continue
                val isDir =
                    (fi.fileAttributes and FileAttributes.FILE_ATTRIBUTE_DIRECTORY.value) != 0L
                val childPath = if (norm == "/" || norm.isEmpty()) "/$name" else "$norm/$name"
                if (isDir) {
                    entries.put(
                        JSONObject()
                            .put("name", name)
                            .put("kind", "dir")
                            .put("path", childPath)
                            .put("isDir", true),
                    )
                } else {
                    val ext = name.substringAfterLast('.', "").lowercase()
                    if (ext !in videoExt) continue
                    entries.put(
                        JSONObject()
                            .put("name", name)
                            .put("kind", "file")
                            .put("path", childPath)
                            .put("locator", locatorFor(c, childPath))
                            .put("isDir", false),
                    )
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "list: ${e.message}")
            return JSONObject().put("ok", false).put("error", e.message ?: "list_failed")
        }
        val parent =
            when {
                norm == "/" || norm.isEmpty() -> null
                else -> norm.substringBeforeLast('/', "/").ifEmpty { "/" }
            }
        return JSONObject()
            .put("ok", true)
            .put("path", if (norm.isEmpty()) "/" else norm)
            .put("parent", parent)
            .put("entries", entries)
    }

    fun open(connectionId: String, path: String): JSONObject {
        val c =
            conns[connectionId]
                ?: return JSONObject().put("ok", false).put("error", "not_connected")
        val norm = normalizePath(path)
        val remote = norm.removePrefix("/")
        return try {
            val file =
                c.share.openFile(
                    remote,
                    EnumSet.of(AccessMask.GENERIC_READ),
                    null,
                    SMB2ShareAccess.ALL,
                    SMB2CreateDisposition.FILE_OPEN,
                    null,
                )
            val size = file.fileInformation.standardInformation.endOfFile
            val token = UUID.randomUUID().toString().replace("-", "").take(16)
            proxyTokens[token] = connectionId
            val source =
                object : ClevertreeHttpProxy.StreamSource {
                    override fun contentLength(): Long = size

                    override fun contentType(): String = guessType(norm)

                    override fun openStream(offset: Long): InputStream {
                        val f =
                            c.share.openFile(
                                remote,
                                EnumSet.of(AccessMask.GENERIC_READ),
                                null,
                                SMB2ShareAccess.ALL,
                                SMB2CreateDisposition.FILE_OPEN,
                                null,
                            )
                        /* Positioned SMB2 reads — never skip-by-read. WebView often
                         * Range-requests near EOF on large MP4s; skipping 1–2GB stalls. */
                        return object : InputStream() {
                            private var pos = offset.coerceAtLeast(0L)
                            private val one = ByteArray(1)

                            override fun read(): Int {
                                val n = read(one, 0, 1)
                                return if (n <= 0) -1 else one[0].toInt() and 0xff
                            }

                            override fun read(b: ByteArray, off: Int, len: Int): Int {
                                if (len <= 0) return 0
                                if (off < 0 || len > b.size - off) {
                                    throw IndexOutOfBoundsException()
                                }
                                val n = f.read(b, pos, off, len)
                                if (n <= 0) return -1
                                pos += n.toLong()
                                return n
                            }

                            override fun close() {
                                try {
                                    f.close()
                                } catch (_: Exception) {
                                }
                            }
                        }
                    }
                }
            // Keep initial handle metadata only; streams reopen per request
            try {
                file.close()
            } catch (_: Exception) {
            }
            val src = ClevertreeHttpProxy.register(token, source)
            val locator = locatorFor(c, norm)
            val sidecars = resolveSidecarSubtitles(c, connectionId, norm)
            JSONObject()
                .put("ok", true)
                .put("src", src)
                .put("nativeSrc", locator)
                .put("srtSrc", sidecars.optString("srtSrc", ""))
                .put("srtNativeSrc", sidecars.optString("srtNativeSrc", ""))
                .put("srtSrcs", sidecars.optJSONArray("srtSrcs") ?: JSONArray())
                .put("srtNativeSrcs", sidecars.optJSONArray("srtNativeSrcs") ?: JSONArray())
                .put("title", norm.substringAfterLast('/'))
                .put("locator", locator)
                .put(
                    "network",
                    JSONObject()
                        .put("kind", "smb")
                        .put("locator", locator)
                        .put("dlna_http", JSONObject.NULL),
                )
        } catch (e: Exception) {
            Log.w(TAG, "open: ${e.message}")
            JSONObject().put("ok", false).put("error", e.message ?: "open_failed")
        }
    }

    fun openLocator(context: Context, locator: String): JSONObject {
        val parsed = parseLocator(locator) ?: return JSONObject().put("ok", false).put("error", "bad_locator")
        // Prefer existing connection to same host/share
        val existing =
            conns.values.firstOrNull {
                it.host.equals(parsed.host, true) && it.shareName.equals(parsed.share, true)
            }
        val id =
            if (existing != null) {
                existing.id
            } else {
                val trialId = "smb-peer-" + parsed.host.hashCode().toUInt().toString(16)
                val saved = ClevertreeNetworkCreds.loadSmb(context, trialId)
                try {
                    if (saved != null) {
                        connect(
                            context,
                            parsed.host,
                            parsed.share,
                            saved.optString("username", ""),
                            saved.optString("password", ""),
                            saved.optString("label", parsed.host + "/" + parsed.share),
                            trialId,
                        )
                    } else {
                        connect(
                            context,
                            parsed.host,
                            parsed.share,
                            "",
                            "",
                            parsed.host + "/" + parsed.share,
                            trialId,
                        )
                    }
                    trialId
                } catch (_: Exception) {
                    return JSONObject().put("ok", false).put("error", "auth_required")
                }
            }
        return open(id, parsed.path)
    }

    fun forget(context: Context, connectionId: String) {
        close(connectionId)
        ClevertreeNetworkCreds.forgetSmb(context, connectionId)
    }

    fun close(connectionId: String) {
        val c = conns.remove(connectionId) ?: return
        try {
            c.share.close()
        } catch (_: Exception) {
        }
        try {
            c.session.close()
        } catch (_: Exception) {
        }
        try {
            c.connection.close()
        } catch (_: Exception) {
        }
        try {
            c.client.close()
        } catch (_: Exception) {
        }
    }

    fun closeAll() {
        conns.keys.toList().forEach { close(it) }
    }

    fun locatorFor(c: Conn, path: String): String {
        val p = normalizePath(path).removePrefix("/")
        return "smb://${c.host}/${c.shareName}/$p"
    }

    /**
     * Candidate sibling subtitle paths for a video path (relative, with leading `/`).
     * Prefer `.srt`, then `.vtt`, then `.ass`/`.ssa`, including common lang tags.
     */
    fun sidecarSubtitleCandidates(videoPath: String): List<String> {
        val norm = normalizePath(videoPath)
        if (!norm.contains('.')) return emptyList()
        val dir = norm.substringBeforeLast('/')
        val base = norm.substringAfterLast('/').substringBeforeLast('.')
        if (base.isEmpty()) return emptyList()
        val langs = listOf("", ".en", ".eng", ".en-US", ".he", ".heb", ".es", ".fr", ".de")
        val exts = listOf("srt", "vtt", "ass", "ssa")
        val out = LinkedHashSet<String>()
        for (ext in exts) {
            for (lang in langs) {
                val name = "$base$lang.$ext"
                out += if (dir == "/" || dir.isEmpty()) "/$name" else "$dir/$name"
            }
        }
        return out.toList()
    }

    private fun subtitleContentType(path: String): String =
        when (path.substringAfterLast('.', "").lowercase()) {
            "vtt" -> "text/vtt"
            "ass", "ssa" -> "text/x-ssa"
            else -> "application/x-subrip"
        }

    private fun registerSidecarProxy(
        c: Conn,
        connectionId: String,
        srtPath: String,
    ): String {
        val srtRemote = srtPath.removePrefix("/")
        val srtFile =
            c.share.openFile(
                srtRemote,
                EnumSet.of(AccessMask.GENERIC_READ),
                null,
                SMB2ShareAccess.ALL,
                SMB2CreateDisposition.FILE_OPEN,
                null,
            )
        val srtSize = srtFile.fileInformation.standardInformation.endOfFile
        try {
            srtFile.close()
        } catch (_: Exception) {
        }
        val srtToken = UUID.randomUUID().toString().replace("-", "").take(16)
        proxyTokens[srtToken] = connectionId
        return ClevertreeHttpProxy.register(
            srtToken,
            object : ClevertreeHttpProxy.StreamSource {
                override fun contentLength(): Long = srtSize

                override fun contentType(): String = subtitleContentType(srtPath)

                override fun openStream(offset: Long): InputStream {
                    val f =
                        c.share.openFile(
                            srtRemote,
                            EnumSet.of(AccessMask.GENERIC_READ),
                            null,
                            SMB2ShareAccess.ALL,
                            SMB2CreateDisposition.FILE_OPEN,
                            null,
                        )
                    return object : InputStream() {
                        private var pos = offset.coerceAtLeast(0L)
                        private val one = ByteArray(1)

                        override fun read(): Int {
                            val n = read(one, 0, 1)
                            return if (n <= 0) -1 else one[0].toInt() and 0xff
                        }

                        override fun read(b: ByteArray, off: Int, len: Int): Int {
                            if (len <= 0) return 0
                            if (off < 0 || len > b.size - off) {
                                throw IndexOutOfBoundsException()
                            }
                            val n = f.read(b, pos, off, len)
                            if (n <= 0) return -1
                            pos += n.toLong()
                            return n
                        }

                        override fun close() {
                            try {
                                f.close()
                            } catch (_: Exception) {
                            }
                        }
                    }
                }
            },
        )
    }

    /** Find existing sidecar subtitle files next to [norm] video path. */
    private fun resolveSidecarSubtitles(
        c: Conn,
        connectionId: String,
        norm: String,
    ): JSONObject {
        val srtSrcs = JSONArray()
        val srtNativeSrcs = JSONArray()
        var firstSrc = ""
        var firstNative = ""
        try {
            val dir = norm.substringBeforeLast('/').removePrefix("/").ifEmpty { "" }
            val names =
                try {
                    c.share.list(dir).map { it.fileName }.toHashSet()
                } catch (_: Exception) {
                    emptySet()
                }
            for (cand in sidecarSubtitleCandidates(norm)) {
                val fileName = cand.substringAfterLast('/')
                if (!names.contains(fileName)) continue
                try {
                    val native = locatorFor(c, cand)
                    val http = registerSidecarProxy(c, connectionId, cand)
                    srtNativeSrcs.put(native)
                    srtSrcs.put(http)
                    if (firstNative.isEmpty()) {
                        firstNative = native
                        firstSrc = http
                    }
                } catch (e: Exception) {
                    Log.w(TAG, "sidecar $cand: ${e.message}")
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "resolveSidecarSubtitles: ${e.message}")
        }
        return JSONObject()
            .put("srtSrc", firstSrc)
            .put("srtNativeSrc", firstNative)
            .put("srtSrcs", srtSrcs)
            .put("srtNativeSrcs", srtNativeSrcs)
    }

    fun parseLocator(locator: String): Parsed? {
        // smb://host/share/path...
        val m = Regex("^smb://([^/]+)/([^/]+)(/.*)?$", RegexOption.IGNORE_CASE).find(locator.trim())
            ?: return null
        val host = m.groupValues[1]
        val share = m.groupValues[2]
        val path = m.groupValues.getOrNull(3)?.ifEmpty { "/" } ?: "/"
        return Parsed(host, share, path)
    }

    data class Parsed(val host: String, val share: String, val path: String)

    private fun normalizePath(path: String): String {
        var p = path.replace('\\', '/')
        if (!p.startsWith("/")) p = "/$p"
        while (p.contains("//")) p = p.replace("//", "/")
        if (p.length > 1 && p.endsWith("/")) p = p.dropLast(1)
        return p
    }

    private fun guessType(path: String): String {
        return when (path.substringAfterLast('.', "").lowercase()) {
            "mp4", "m4v" -> "video/mp4"
            "webm" -> "video/webm"
            "mkv" -> "video/x-matroska"
            "mov" -> "video/quicktime"
            else -> "application/octet-stream"
        }
    }
}
