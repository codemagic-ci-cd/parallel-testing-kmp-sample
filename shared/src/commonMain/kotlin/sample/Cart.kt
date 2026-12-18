package sample

data class LineItem(val sku: String, val unitCents: Long, val quantity: Int) {
    init {
        require(quantity > 0) { "Quantity must be positive" }
        require(unitCents >= 0) { "Price can't be negative" }
    }

    val totalCents: Long get() = unitCents * quantity
}

class Cart {
    private val items = linkedMapOf<String, LineItem>()

    val lines: List<LineItem> get() = items.values.toList()

    fun add(item: LineItem) {
        val existing = items[item.sku]
        items[item.sku] = existing?.copy(quantity = existing.quantity + item.quantity) ?: item
    }

    fun remove(sku: String) {
        items.remove(sku)
    }

    fun subtotalCents(): Long = items.values.sumOf { it.totalCents }

    /** Percentage discount, rounded half up to whole cents. */
    fun totalCents(discountPercent: Int = 0): Long {
        require(discountPercent in 0..100) { "Discount must be 0-100%" }
        val subtotal = subtotalCents()
        return subtotal - (subtotal * discountPercent + 50) / 100
    }
}
