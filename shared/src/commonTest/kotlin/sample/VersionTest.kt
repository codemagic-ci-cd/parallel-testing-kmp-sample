package sample

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class VersionTest {
    @Test
    fun parsesVersions() {
        assertEquals(Version(1, 12, 3), Version.parse("v1.12.3"))
    }

    @Test
    fun comparesNumerically() {
        assertTrue(Version.parse("1.10.0") > Version.parse("1.9.9"))
    }

    @Test
    fun checksCaretRanges() {
        val base = Version.parse("1.4.0")
        assertTrue(Version.parse("1.7.2").satisfiesCaret(base))
        assertFalse(Version.parse("2.0.0").satisfiesCaret(base))
        assertFalse(Version.parse("1.3.9").satisfiesCaret(base))
    }

    @Test
    fun rejectsMalformedVersions() {
        assertFailsWith<IllegalArgumentException> { Version.parse("1.2") }
    }
}
