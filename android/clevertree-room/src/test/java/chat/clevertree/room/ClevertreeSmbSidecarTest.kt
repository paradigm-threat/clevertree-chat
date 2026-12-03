package chat.clevertree.room

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ClevertreeSmbSidecarTest {
    @Test
    fun sidecarSubtitleCandidates_prefersSrtThenVttAss() {
        val cands = ClevertreeSmb.sidecarSubtitleCandidates("/Movies/The.Dark.Knight.YIFY.mp4")
        assertTrue(cands.isNotEmpty())
        assertEquals("/Movies/The.Dark.Knight.YIFY.srt", cands.first())
        assertTrue(cands.contains("/Movies/The.Dark.Knight.YIFY.en.srt"))
        assertTrue(cands.contains("/Movies/The.Dark.Knight.YIFY.vtt"))
        assertTrue(cands.contains("/Movies/The.Dark.Knight.YIFY.ass"))
        assertTrue(cands.contains("/Movies/The.Dark.Knight.YIFY.ssa"))
        val srtIdx = cands.indexOfFirst { it.endsWith(".srt") }
        val vttIdx = cands.indexOfFirst { it.endsWith(".vtt") }
        val assIdx = cands.indexOfFirst { it.endsWith(".ass") }
        assertTrue(srtIdx >= 0 && vttIdx > srtIdx)
        assertTrue(assIdx > vttIdx)
    }

    @Test
    fun sidecarSubtitleCandidates_rootPath() {
        val cands = ClevertreeSmb.sidecarSubtitleCandidates("/Film.mkv")
        assertEquals("/Film.srt", cands.first())
        assertTrue(cands.contains("/Film.en.srt"))
        assertTrue(cands.contains("/Film.he.srt"))
    }

    @Test
    fun sidecarSubtitleCandidates_emptyWithoutExtension() {
        assertTrue(ClevertreeSmb.sidecarSubtitleCandidates("/Movies/noext").isEmpty())
        assertTrue(ClevertreeSmb.sidecarSubtitleCandidates("").isEmpty())
    }
}
