package sample

data class Version(val major: Int, val minor: Int, val patch: Int) : Comparable<Version> {
    override fun compareTo(other: Version): Int =
        compareValuesBy(this, other, Version::major, Version::minor, Version::patch)

    override fun toString() = "$major.$minor.$patch"

    companion object {
        fun parse(text: String): Version {
            val parts = text.trim().removePrefix("v").split(".")
            require(parts.size == 3) { "Expected MAJOR.MINOR.PATCH, got '$text'" }
            val (major, minor, patch) = parts.map { it.toInt() }
            return Version(major, minor, patch)
        }
    }
}

/** Caret range as in "^1.4.0": same major version, at least the given version. */
fun Version.satisfiesCaret(base: Version): Boolean = major == base.major && this >= base
