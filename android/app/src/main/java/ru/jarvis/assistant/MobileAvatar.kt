package ru.jarvis.assistant

import android.animation.ValueAnimator
import android.content.Context
import android.graphics.Color
import android.graphics.drawable.Drawable
import android.net.Uri
import android.view.View
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.TextView
import org.json.JSONObject
import java.io.ByteArrayInputStream
import java.io.DataInputStream
import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption

internal class MobileAvatar(context: Context) {
    private val app = context.applicationContext
    private val prefs = app.getSharedPreferences("settings", Context.MODE_PRIVATE)
    val imported = File(app.filesDir, "avatars/selected.vrm")
    val selected: String get() = prefs.getString("mobile_avatar", "yuki")
        ?.takeIf { it == "yuki" || it == "manju" || it == "imported" && imported.isFile } ?: "yuki"
    val name: String get() = when (selected) { "manju" -> "Мандзю"; "imported" -> "Свой персонаж"; else -> "Юки" }
    val animations: Boolean get() = prefs.getBoolean("mobile_avatar_motion", true)
    fun select(id: String) { prefs.edit().putString("mobile_avatar", id).apply() }

    fun import(uri: Uri) {
        require(uri.scheme == "content") { "Выберите локальный файл VRM." }
        val directory = imported.parentFile!!
        check(directory.isDirectory || directory.mkdirs())
        val temporary = File.createTempFile("avatar-", ".part", directory)
        try {
            val stream = app.contentResolver.openInputStream(uri) ?: error("Не удалось открыть VRM.")
            stream.use { input -> temporary.outputStream().use { output ->
                val chunk = ByteArray(64 * 1024)
                var total = 0L
                while (true) {
                    if (Thread.currentThread().isInterrupted) throw InterruptedException()
                    val bytes = input.read(chunk)
                    if (bytes < 0) break
                    total += bytes
                    require(total <= 32L * 1024 * 1024) { "Для телефона выберите VRM до 32 МБ." }
                    output.write(chunk, 0, bytes)
                }
            } }
            validate(temporary)
            Files.move(temporary.toPath(), imported.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
            select("imported")
        } finally { temporary.delete() }
    }

    private fun validate(file: File) = DataInputStream(file.inputStream().buffered()).use { input ->
        require(input.readInt() == 0x676c5446 && Integer.reverseBytes(input.readInt()) == 2 &&
            Integer.reverseBytes(input.readInt()).toLong() == file.length()) { "Файл не является моделью VRM." }
        val length = Integer.reverseBytes(input.readInt())
        require(length in 8..2_000_000 && input.readInt() == 0x4a534f4e) { "Не удалось прочитать данные VRM." }
        val bytes = ByteArray(length)
        input.readFully(bytes)
        val json = JSONObject(bytes.decodeToString().trim())
        val extensions = json.optJSONObject("extensions")
        require(extensions?.has("VRM") == true || extensions?.has("VRMC_vrm") == true) { "Поддерживаются модели VRM 0.x и VRM 1.0." }
        for (key in listOf("buffers", "images")) json.optJSONArray(key)?.let { items ->
            for (i in 0 until items.length()) {
                val path = items.optJSONObject(i)?.optString("uri").orEmpty()
                require(path.isEmpty() || path.startsWith("data:")) { "VRM должен включать свои текстуры." }
            }
        }
    }
}

internal class MobileAvatarView(context: Context, private val model: MobileAvatar, private val allowTurn: Boolean = true) : FrameLayout(context) {
    private var web: WebView? = null
    private var phase = "idle"
    private var ready = false
    private var rendering: Boolean? = null
    private var polls = 0
    private val fallback: View = if (model.selected == "imported") TextView(context).apply {
        text = MobileLabels(context).text("Загружаю 3D…")
        setTextColor(Color.WHITE)
        gravity = android.view.Gravity.CENTER
    } else ImageView(context).apply {
        scaleType = ImageView.ScaleType.FIT_CENTER
        val asset = "mobile-portraits/" + model.selected + ".png"
        runCatching { context.assets.open(asset).use { setImageDrawable(Drawable.createFromStream(it, asset)) } }
    }
    private val probe = Runnable { checkRenderer() }
    private val scrollListener = android.view.ViewTreeObserver.OnScrollChangedListener { syncVisibility() }

    init {
        contentDescription = MobileLabels(context).text(model.name)
        addView(fallback, LayoutParams(-1, -1))
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        viewTreeObserver.addOnScrollChangedListener(scrollListener)
        if (web != null) return
        val view = try { WebView(context) } catch (_: RuntimeException) { return }
        web = view
        view.setBackgroundColor(Color.TRANSPARENT)
        view.setRendererPriorityPolicy(WebView.RENDERER_PRIORITY_BOUND, true)
        view.importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_NO
        view.isVerticalScrollBarEnabled = false
        view.isHorizontalScrollBarEnabled = false
        if (!allowTurn) view.setOnTouchListener { _, _ -> true }
        view.settings.apply {
            javaScriptEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            domStorageEnabled = false
            setSupportMultipleWindows(false)
        }
        view.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(webView: WebView, request: WebResourceRequest) = true

            override fun shouldInterceptRequest(webView: WebView, request: WebResourceRequest): WebResourceResponse {
                val url = request.url
                if (url.scheme != "https" || url.host != "avatar.shelter.invalid" || url.port != -1 || request.method != "GET") return denied()
                val parts = url.pathSegments
                if (parts.any { it == "." || it == ".." || '\\' in it || '/' in it }) return denied()
                if (parts == listOf("personal", "avatar.vrm") && model.selected == "imported") {
                    return runCatching { WebResourceResponse("model/gltf-binary", null, model.imported.inputStream()) }.getOrElse { denied() }
                }
                if (parts.firstOrNull() != "mobile-avatar" || parts.size !in 2..3) return denied()
                val mime = when (parts.last().substringAfterLast('.')) {
                    "html" -> "text/html"; "js" -> "text/javascript"; "css" -> "text/css"
                    "vrm", "vrma" -> "model/gltf-binary"; else -> return denied()
                }
                return runCatching {
                    WebResourceResponse(mime, if (mime.startsWith("text/")) "UTF-8" else null, context.assets.open(parts.joinToString("/")))
                }.getOrElse { denied() }
            }

            override fun onPageFinished(view: WebView, url: String) {
                if (web === view) post(probe)
            }

            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                if (web === view) showFallback()
                return true
            }
        }
        addView(view, 0, LayoutParams(-1, -1))
        view.loadUrl("https://avatar.shelter.invalid/mobile-avatar/index.html?model=" + model.selected +
            "&frame=" + if (allowTurn) "portrait" else "full")
    }

    private fun denied() = WebResourceResponse("text/plain", "UTF-8", 404, "Unavailable", emptyMap(), ByteArrayInputStream(byteArrayOf()))

    private fun checkRenderer() {
        val viewer = web ?: return
        viewer.evaluateJavascript("(window.shelterReady === true) ? 1 : (window.shelterFailed ? -1 : 0)") { result ->
            if (web !== viewer || !isAttachedToWindow) return@evaluateJavascript
            if (result == "1") {
                ready = true
                fallback.visibility = View.GONE
                updatePhase()
                syncVisibility()
            } else if (result == "-1" || ++polls >= 40) {
                showFallback()
            } else postDelayed(probe, 300)
        }
    }

    private fun showFallback() {
        destroyWeb()
        fallback.visibility = View.VISIBLE
        if (fallback is TextView) fallback.text = MobileLabels(context).text("3D недоступно")
    }

    fun render(newPhase: String) {
        if (phase != newPhase) {
            phase = newPhase
            updatePhase()
        }
    }

    private fun updatePhase() {
        if (ready) web?.evaluateJavascript("window.shelterPhase?.(" + JSONObject.quote(phase) + ")", null)
    }

    private fun syncVisibility() {
        if (!ready) return
        val visible = isShown && windowVisibility == VISIBLE && getGlobalVisibleRect(android.graphics.Rect())
        if (rendering == visible) return
        rendering = visible
        web?.evaluateJavascript("window.shelterVisible?.($visible," + (model.animations && ValueAnimator.areAnimatorsEnabled()) + ")", null)
        if (visible) web?.onResume() else web?.onPause()
    }

    override fun onWindowVisibilityChanged(visibility: Int) {
        super.onWindowVisibilityChanged(visibility)
        syncVisibility()
    }

    override fun onDetachedFromWindow() {
        viewTreeObserver.takeIf { it.isAlive }?.removeOnScrollChangedListener(scrollListener)
        destroyWeb()
        super.onDetachedFromWindow()
    }

    private fun destroyWeb() {
        removeCallbacks(probe)
        ready = false
        rendering = null
        polls = 0
        val viewer = web ?: return
        web = null
        viewer.stopLoading()
        removeView(viewer)
        viewer.destroy()
    }
}
