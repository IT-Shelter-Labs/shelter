plugins { id("com.android.application"); id("org.jetbrains.kotlin.android") }

val viewer = rootProject.projectDir.resolve("../app")
val avatarAssets = layout.buildDirectory.dir("generated/avatar-assets")
val bundleMobileAvatar by tasks.registering(Exec::class) {
    workingDir(viewer)
    val node = providers.environmentVariable("SHELTER_NODE").getOrElse("node")
    val cli = viewer.resolve("node_modules/vite/bin/vite.js")
    inputs.dir(viewer.resolve("mobile-avatar"))
    inputs.files(fileTree(viewer.resolve("public/animations")) { include("openani-*.vrma") })
    inputs.file(viewer.resolve("../shelter_core/avatar_catalog.json"))
    inputs.dir(viewer.resolve("public/avatar-portraits"))
    inputs.file(rootProject.file("NOTICE.lucide"))
    inputs.files(viewer.resolve("vite.mobile-avatar.config.ts"), viewer.resolve("package-lock.json"),
        fileTree(viewer.resolve("src/avatar")) { include("*.ts") },
        viewer.resolve("public/animations/OPENANIMATES-LICENSE.txt"), viewer.resolve("public/animations/OPENANI-1-LICENSE.txt"),
        viewer.resolve("public/animations/OPENANI-1-NOTICE.txt"), viewer.resolve("public/animations/openani-heart.vrma"),
        viewer.resolve("public/animations/gestures.vrma"),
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
        viewer.resolve("../shelter_core/avatar_catalog.json")
            .copyTo(avatarAssets.get().file("avatar_catalog.json").asFile, overwrite = true)
        rootProject.file("NOTICE.lucide").copyTo(avatarAssets.get().file("NOTICE.lucide").asFile, overwrite = true)
        val portraits = avatarAssets.get().dir("mobile-portraits").asFile
        portraits.mkdirs()
        viewer.resolve("public/avatar-portraits").listFiles()?.filter { it.extension == "png" }?.forEach {
            it.copyTo(portraits.resolve(it.name), overwrite = true)
        }
        for (notice in listOf("OPENANIMATES-LICENSE.txt", "OPENANI-1-LICENSE.txt", "OPENANI-1-NOTICE.txt")) {
            viewer.resolve("public/animations/$notice")
                .copyTo(avatarAssets.get().file(notice).asFile, overwrite = true)
        }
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
        versionCode = 7
        versionName = "0.1.0-alpha.12"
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
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")
    // The scanner uses ContextCompat at runtime; its AAR does not expose Core transitively.
    implementation("androidx.core:core:1.15.0")
    testImplementation("junit:junit:4.13.2")
}
