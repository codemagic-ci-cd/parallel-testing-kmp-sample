package sample

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse

class CartTest {
    @Test
    fun mergesLinesWithTheSameSku() {
        val cart = Cart()
        cart.add(LineItem("A", 250, 1))
        cart.add(LineItem("A", 250, 2))
        assertEquals(1, cart.lines.size)
        assertEquals(750, cart.subtotalCents())
    }

    @Test
    fun appliesDiscountWithRounding() {
        val cart = Cart()
        cart.add(LineItem("A", 999, 1))
        assertEquals(849, cart.totalCents(discountPercent = 15))
    }

    @Test
    fun removesLines() {
        val cart = Cart()
        cart.add(LineItem("A", 100, 1))
        cart.remove("A")
        assertEquals(0, cart.subtotalCents())
    }

    @Test
    fun rejectsInvalidQuantities() {
        assertFailsWith<IllegalArgumentException> { LineItem("A", 100, 0) }
    }

    // Fails only when the build runs with FAIL_ONE_TEST=true (see shared/build.gradle.kts).
    @Test
    fun deliberateFailureForFanInTesting() {
        assertFalse(FAIL_ONE_TEST, "FAIL_ONE_TEST is set")
    }
}
