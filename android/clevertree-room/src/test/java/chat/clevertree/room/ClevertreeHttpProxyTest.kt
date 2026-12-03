package chat.clevertree.room

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URL

class ClevertreeHttpProxyTest {
    @Test
    fun rangeRequest_returnsPartialContent() {
        val data = ByteArray(10_000) { it.toByte() }
        val token = "t-range"
        val src =
            object : ClevertreeHttpProxy.StreamSource {
                override fun contentLength(): Long = data.size.toLong()

                override fun contentType(): String = "video/mp4"

                override fun openStream(offset: Long): InputStream {
                    return ByteArrayInputStream(data, offset.toInt(), data.size - offset.toInt())
                }
            }
        val url = ClevertreeHttpProxy.register(token, src)
        try {
            val conn = URL(url).openConnection() as HttpURLConnection
            conn.setRequestProperty("Range", "bytes=100-199")
            conn.connectTimeout = 2000
            conn.readTimeout = 2000
            assertEquals(206, conn.responseCode)
            val body = conn.inputStream.readBytes()
            assertEquals(100, body.size)
            assertEquals(data[100], body[0])
            assertTrue(conn.getHeaderField("Content-Range")!!.contains("100-199"))
        } finally {
            ClevertreeHttpProxy.unregister(token)
            ClevertreeHttpProxy.stop()
        }
    }
}
