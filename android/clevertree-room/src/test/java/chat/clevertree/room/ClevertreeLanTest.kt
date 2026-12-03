package chat.clevertree.room

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ClevertreeLanTest {
    @Test
    fun multicastEndpoint_matchesJsContract() {
        assertEquals(38472, ClevertreeLan.PORT)
        assertEquals("239.255.77.88", ClevertreeLan.GROUP)
        assertTrue(ClevertreeLan.available())
    }
}
