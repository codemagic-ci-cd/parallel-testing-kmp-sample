package sample

import kotlin.test.Test
import kotlin.test.assertTrue

class IosPlatformTest {
    @Test
    fun reportsIos() {
        val name = platformName()
        assertTrue(name.startsWith("iOS") || name.startsWith("iPadOS"), "Unexpected platform: $name")
    }
}
