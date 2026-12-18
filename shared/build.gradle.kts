plugins {
    alias(libs.plugins.kotlin.multiplatform)
    alias(libs.plugins.android.kotlin.multiplatform.library)
}

kotlin {
    android {
        namespace = "sample.shared"
        compileSdk = 36
        minSdk = 24
        // Host (JVM) unit tests are off by default with this plugin.
        withHostTestBuilder {}.configure {}
    }
    iosArm64()
    iosSimulatorArm64()

    sourceSets {
        commonTest.dependencies {
            implementation(kotlin("test"))
        }
    }
}

// Test-only switch for checking failure reporting in CI: when the build runs
// with FAIL_ONE_TEST=true, one common test fails on every platform.
val generateTestFlags by tasks.registering {
    val failOneTest = providers.environmentVariable("FAIL_ONE_TEST").orElse("false")
    val outputDir = layout.buildDirectory.dir("generated/testFlags")
    inputs.property("failOneTest", failOneTest)
    outputs.dir(outputDir)
    doLast {
        val file = outputDir.get().file("sample/TestFlags.kt").asFile
        file.parentFile.mkdirs()
        file.writeText("package sample\n\ninternal const val FAIL_ONE_TEST = ${failOneTest.get() == "true"}\n")
    }
}
kotlin.sourceSets.commonTest { kotlin.srcDir(generateTestFlags) }
