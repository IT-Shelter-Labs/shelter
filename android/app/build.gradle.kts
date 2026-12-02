plugins { id("com.android.application"); id("org.jetbrains.kotlin.android") }

val viewer = rootProject.projectDir.resolve("../app")
val avatarAssets = layout.buildDirectory.dir("generated/avatar-assets")
val bundleMobileAvatar by tasks.registering(Exec::class) {
    workingDir(viewer)
    val node = providers.environmentVariable("SHELTER_NODE").getOrElse("node")
    val cli = viewer.resolve("node_modules/vite/bin/vite.js")
    inputs.dir(viewer.resolve("mobile-avatar"))
    inputs.files(viewer.resolve("vite.mobile-avatar.config.ts"), viewer.resolve("package-lock.json"),
        viewer.resolve("src/avatar/motion.ts"), viewer.resolve("public/animations/gestures.vrma"),
        viewer.resolve("public/animations/locomotion.vrma"), viewer.resolve("../personas/anime/appearance.vrm"),
        viewer.resolve("../personas/manju/appearance.vrm"), viewer.resolve("../personas/anime/preview.png"),
        viewer.resolve("../personas/manju/preview.png"))
    outputs.dir(avatarAssets)
    doFirst {
        require(cli.isFile) { "Install the shared avatar dependencies with npm --prefix app ci" }
    }
    commandLine(node, cli.absolutePath, "build", "--config", "vite.mobile-avatar.config.ts",
        "--outDir", avatarAssets.get().dir("mobile-avatar").asFile.absolutePath)
    doLast {
        val portraits = avatarAssets.get().dir("mobile-portraits").asFile
        portraits.mkdirs()
        for ((key, folder) in listOf("yuki" to "anime", "manju" to "manju")) {
            viewer.resolve("../personas/$folder/preview.png").copyTo(portraits.resolve("$key.png"), overwrite = true)
        }
    }
}

android {
    namespace = "ru.jarvis.assistant"
    compileSdk = 35
    buildToolsVersion = "36.0.0"
    defaultConfig {
        applicationId = "ru.jarvis.assistant"
        minSdk = 26
        targetSdk = 35
        versionCode = 5
        versionName = "0.1.0-alpha.10"
        resValue("string", "app_name", "Shelter")
    }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    sourceSets["main"].assets.srcDir(avatarAssets)
    packaging { resources.excludes += setOf("META-INF/AL2.0", "META-INF/LGPL2.1", "META-INF/INDEX.LIST") }
}
tasks.named("preBuild").configure { dependsOn(bundleMobileAvatar) }
kotlin { compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) } }
dependencies {
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")
    implementation("com.alphacephei:vosk-android:0.3.75@aar")
    implementation("net.java.dev.jna:jna:5.18.1@aar")
    implementation("com.google.ai.edge.litertlm:litertlm-android:0.19.1")
    testImplementation("junit:junit:4.13.2")
}
