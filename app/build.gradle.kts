plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.tajmi3.app"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.tajmi3.app"
        minSdk = 30
        targetSdk = 36
        // Every GitHub build gets a higher number, so a new APK always installs as an update
        val runNo = System.getenv("GITHUB_RUN_NUMBER")?.toIntOrNull() ?: 1
        // Google Play build (workflow play.yml sets PLAY_BUILD=1): its own run counter, kept far above
        // the GitHub builds so a Play version always counts as newer
        val play = System.getenv("PLAY_BUILD") == "1"
        versionCode = if (play) 100000 + runNo else runNo
        versionName = "7.5"
        // Play build: no self-update (Play policy), updates come from Google Play
        buildConfigField("boolean", "PLAY", play.toString())
    }

    buildFeatures { buildConfig = true }

    // Fixed signing key (from GitHub secrets) so every build has the same SHA-1.
    // Without the secrets it falls back to the normal debug key.
    val ksFile = System.getenv("KEYSTORE_FILE")
    if (ksFile != null && file(ksFile).exists()) {
        signingConfigs {
            create("tajmi3") {
                storeFile = file(ksFile)
                storePassword = System.getenv("KEYSTORE_PASS")
                keyAlias = "tajmi3"
                keyPassword = System.getenv("KEYSTORE_PASS")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            // the Google Play bundle is signed with the same fixed key (it becomes Play's "upload key")
            signingConfigs.findByName("tajmi3")?.let { signingConfig = it }
        }
        // this is the build people install: a debuggable app would let a computer read its data over USB
        debug {
            isDebuggable = false
            signingConfigs.findByName("tajmi3")?.let { signingConfig = it }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }

    lint { abortOnError = false }
}

dependencies {
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("androidx.core:core:1.13.1")
    implementation("com.google.android.gms:play-services-wearable:18.2.0")
    implementation("androidx.credentials:credentials:1.3.0")
    implementation("androidx.credentials:credentials-play-services-auth:1.3.0")
    implementation("com.google.android.libraries.identity.googleid:googleid:1.1.1")
}
