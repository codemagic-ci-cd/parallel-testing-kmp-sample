package sample

import kotlin.test.Test
import kotlin.test.assertTrue

class AndroidPlatformTest {
    @Test
    fun reportsAndroid() {
        assertTrue(platformName().startsWith("Android"))
    }
}
