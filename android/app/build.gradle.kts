import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

val keystoreProps = Properties().apply {
    val propFile = rootProject.file("keystore.properties")
    if (propFile.exists()) {
        propFile.inputStream().use { load(it) }
    }
}

fun resolveKeystoreFile(pathValue: String): File {
    val direct = File(pathValue)
    if (direct.isAbsolute) return direct
    val fromModule = file(pathValue)
    if (fromModule.exists()) return fromModule
    return rootProject.file(pathValue)
}

fun configOrEnv(envName: String, propName: String): String? =
    System.getenv(envName)?.takeIf { it.isNotBlank() }
        ?: keystoreProps.getProperty(propName)?.takeIf { it.isNotBlank() }

android {
    namespace = "com.tgpowersuite.app"
    compileSdk = 35

    flavorDimensions += "platform"
    productFlavors {
        create("phone") {
            dimension = "platform"
        }
        create("tv") {
            dimension = "platform"
        }
    }

    sourceSets {
        getByName("main") {
            java.srcDir("../tv-ui-shared/src/main/kotlin")
        }
    }

    val injectedAbis = project.findProperty("TPOT_ABI")
        ?.toString()
        ?.split(',')
        ?.map { it.trim() }
        ?.filter { it.isNotEmpty() }
        ?.takeIf { it.isNotEmpty() }
        ?: listOf("arm64-v8a", "armeabi-v7a", "x86_64", "x86")
    val abiSplitsEnabled = project.findProperty("TPOT_ABI_SPLITS")
        ?.toString()
        ?.toBooleanStrictOrNull()
        ?: false

    defaultConfig {
        applicationId = "com.tgpowersuite.app"
        minSdk = 26
        targetSdk = 35
        val repoVersionFile = rootProject.file("../VERSION")
        val fallbackVersionName = if (repoVersionFile.exists()) {
            repoVersionFile.readText().trim().removePrefix("v").ifBlank { "1.1.0" }
        } else {
            "1.1.0"
        }
        val resolvedVersionName = (project.findProperty("VERSION_NAME")?.toString()
            ?: System.getenv("VERSION_NAME"))
            ?.takeIf { it.isNotBlank() }
            ?: fallbackVersionName
        val computedFallbackCode = Regex("^(\\d+)\\.(\\d+)\\.(\\d+)").find(resolvedVersionName)?.let { m ->
            val major = m.groupValues[1].toIntOrNull() ?: 0
            val minor = m.groupValues[2].toIntOrNull() ?: 0
            val patch = m.groupValues[3].toIntOrNull() ?: 0
            (major * 10000 + minor * 100 + patch).takeIf { it > 0 }
        } ?: 2
        val resolvedVersionCode = (project.findProperty("VERSION_CODE")?.toString()
            ?: System.getenv("VERSION_CODE"))
            ?.toIntOrNull()
            ?.takeIf { it > 0 }
            ?: computedFallbackCode

        versionCode = resolvedVersionCode
        versionName = resolvedVersionName

        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"

        if (!abiSplitsEnabled) {
            ndk {
                abiFilters += injectedAbis
            }
        }
    }

    splits {
        abi {
            isEnable = abiSplitsEnabled
            reset()
            include(*injectedAbis.toTypedArray())
            isUniversalApk = true
        }
    }

    val keystorePath = configOrEnv("ANDROID_KEYSTORE_PATH", "storeFile") ?: "release.keystore"
    val keystoreFile = resolveKeystoreFile(keystorePath)
    val keystorePassword = configOrEnv("ANDROID_KEYSTORE_PASSWORD", "storePassword")
    val keyAliasValue = configOrEnv("ANDROID_KEY_ALIAS", "keyAlias")
    val keyPasswordValue = configOrEnv("ANDROID_KEY_PASSWORD", "keyPassword")
    val hasReleaseSigning =
        keystoreFile.exists() && keystorePassword != null && keyAliasValue != null && keyPasswordValue != null

    signingConfigs {
        if (hasReleaseSigning) {
            create("release") {
                storeFile = keystoreFile
                storePassword = keystorePassword
                keyAlias = keyAliasValue
                keyPassword = keyPasswordValue
            }
        }
    }

    buildTypes {
        val fastRelease = project.findProperty("TPOT_FAST_RELEASE")?.toString()?.toBooleanStrictOrNull() == true
        release {
            isMinifyEnabled = !fastRelease
            isShrinkResources = !fastRelease
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
            if (hasReleaseSigning) {
                signingConfig = signingConfigs.getByName("release")
            }
        }
        debug {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    buildFeatures {
        viewBinding = true
        buildConfig = true
        compose = true
    }

    packaging {
        resources {
            excludes += setOf(
                "/META-INF/{AL2.0,LGPL2.1}",
                "/META-INF/LICENSE*",
                "/META-INF/NOTICE*",
                "DebugProbesKt.bin"
            )
        }
        jniLibs {
            useLegacyPackaging = true
            pickFirsts += setOf("**/libc++_shared.so")
        }
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.20.0")
    implementation("androidx.appcompat:appcompat:1.8.0")
    implementation("com.google.android.material:material:1.14.0")
    implementation("androidx.activity:activity-ktx:1.10.1")
    implementation("androidx.fragment:fragment-ktx:1.9.2")
    implementation("androidx.constraintlayout:constraintlayout:2.2.2")
    implementation("androidx.recyclerview:recyclerview:1.4.0")
    implementation("androidx.swiperefreshlayout:swiperefreshlayout:1.2.0")
    implementation("androidx.work:work-runtime-ktx:2.12.0")
    implementation("androidx.security:security-crypto:1.1.0-alpha06")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.7")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.11.0")
    implementation("com.google.zxing:core:3.6.0")

    val composeBom = platform("androidx.compose:compose-bom:2025.02.00")
    implementation(composeBom)
    implementation("androidx.compose.runtime:runtime")
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.media3:media3-exoplayer:1.5.1")
    implementation("androidx.media3:media3-ui:1.5.1")
    implementation("androidx.media3:media3-session:1.5.1")
    implementation("androidx.media3:media3-datasource-okhttp:1.5.1")
    implementation("dev.jdtech.mpv:libmpv:0.5.1")

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
}

val verifyReleaseJniLibs = tasks.register("verifyReleaseJniLibs") {
    group = "verification"
    description = "Verify that every ABI in abiFilters has a prebuilt libtg_core.so before release packaging."
    val configuredAbis = android.defaultConfig.ndk.abiFilters.toList().ifEmpty {
        project.findProperty("TPOT_ABI")
            ?.toString()
            ?.split(',')
            ?.map { it.trim() }
            ?.filter { it.isNotEmpty() }
            ?.takeIf { it.isNotEmpty() }
            ?: listOf("arm64-v8a", "armeabi-v7a", "x86_64", "x86")
    }
    val jniLibsDir = layout.projectDirectory.dir("src/main/jniLibs").asFile
    doLast {
        val missing = configuredAbis.filter { abi ->
            !File(jniLibsDir, "$abi/libtg_core.so").exists()
        }
        if (missing.isNotEmpty()) {
            throw GradleException(
                "Release build aborted: missing libtg_core.so for ABI(s): ${missing.joinToString(", ")}. " +
                    "Expected under src/main/jniLibs/<abi>/libtg_core.so (pass -PTPOT_ABI=<abi> or build the Rust core)."
            )
        }
    }
}

tasks.configureEach {
    if (name.startsWith("merge") && name.endsWith("ReleaseJniLibFolders")) {
        dependsOn(verifyReleaseJniLibs)
    }
}
