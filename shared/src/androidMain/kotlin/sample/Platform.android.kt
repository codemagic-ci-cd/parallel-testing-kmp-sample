package sample

actual fun platformName(): String = "Android ${System.getProperty("java.vm.name") ?: "JVM"}"
