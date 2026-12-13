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
import java.net.HttpURLConnection
import java.net.URL
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest

internal data class CatalogAvatar(val id: String, val name: String, val author: String, val url: String,
                                  val bytes: Long, val sha256: String, val fps: Int)

internal class MobileAvatar(context: Context) {
    private val app = context.applicationContext
    private val prefs = app.getSharedPreferences("settings", Context.MODE_PRIVATE)
    val imported = File(app.filesDir, "avatars/selected.vrm")
    val catalog: List<CatalogAvatar> by lazy {
        val document = app.assets.open("avatar_catalog.json").bufferedReader().use { JSONObject(it.readText()) }
        val models = document.getJSONArray("models")
        List(models.length()) { index ->
            val entry = models.getJSONObject(index)
            CatalogAvatar(entry.getString("id"), entry.getString("name"), entry.getString("author"),
                document.getString("base") + entry.getString("asset"), entry.getLong("bytes"),
                entry.getString("sha256"), entry.getInt("fps"))
        }
    }
    val selected: String get() = prefs.getString("mobile_avatar", "yuki")
        ?.takeIf { it == "yuki" || it == "manju" || modelFile(it)?.isFile == true } ?: "yuki"
    val name: String get() = when (val id = selected) {
        "manju" -> "Мандзю"
        "imported" -> "Свой персонаж"
        else -> catalog.firstOrNull { it.id == id }?.name ?: "Юки"
    }
    val fps: Int get() = catalog.firstOrNull { it.id == selected }?.fps ?: 30
    val animations: Boolean get() = prefs.getBoolean("mobile_avatar_motion", true)
    val physics: Boolean get() = prefs.getBoolean("mobile_avatar_physics", true)
    fun select(id: String) { prefs.edit().putString("mobile_avatar", id).apply() }

    fun modelFile(id: String): File? = when {
        id == "imported" -> imported
        catalog.any { it.id == id } -> File(imported.parentFile, "$id.vrm")
        else -> null
    }

    fun download(model: CatalogAvatar, progress: (Long) -> Unit) {
        val destination = requireNotNull(modelFile(model.id))
        val directory = requireNotNull(destination.parentFile)
        check(directory.isDirectory || directory.mkdirs())
        require(directory.usableSpace >= model.bytes) { "Недостаточно места для VRM." }
        val part = File.createTempFile("catalog-", ".part", directory)
        val digest = MessageDigest.getInstance("SHA-256")
        val connection = URL(model.url).openConnection() as HttpURLConnection
        try {
            connection.connectTimeout = 15_000
            connection.readTimeout = 15_000
            connection.setRequestProperty("User-Agent", "Shelter Avatar Catalog")
            require(connection.responseCode == 200) { "Не удалось скачать VRM (HTTP ${connection.responseCode})." }
            connection.inputStream.use { input -> part.outputStream().use { output ->
                val chunk = ByteArray(64 * 1024)
                var total = 0L
                while (true) {
                    if (Thread.currentThread().isInterrupted) throw InterruptedException()
                    val size = input.read(chunk)
                    if (size < 0) break
                    total += size
                    require(total <= model.bytes) { "Размер VRM превышает размер в каталоге." }
                    digest.update(chunk, 0, size)
                    output.write(chunk, 0, size)
                    progress(total)
                }
                require(total == model.bytes) { "Файл VRM скачан не полностью." }
            } }
            val sha256 = digest.digest().joinToString("") { "%02x".format(it) }
            require(sha256 == model.sha256) { "Контрольная сумма VRM не совпадает с каталогом." }
            validate(part)
            if (Thread.currentThread().isInterrupted) throw InterruptedException()
            Files.move(part.toPath(), destination.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
        } finally {
            connection.disconnect()
            part.delete()
        }
    }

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

internal class MobileAvatarView(
    context: Context, private val model: MobileAvatar, private val allowTurn: Boolean = true,
    private val fullFrame: Boolean = !allowTurn, private val moveInStage: Boolean = false,
    private val overlay: Boolean = false,
) : FrameLayout(context) {
    private var web: WebView? = null
    private var phase = "idle"
    private var facing = 0
    private var ready = false
    private var rendering: Boolean? = null
    private var polls = 0
    private var dragListener: View.OnTouchListener? = null
    private var travelX = 0f
    private var travelY = 0f
    private var travelScheduled = false
    private var pendingMotion: String? = null
    private val sendTravel = Runnable {
        travelScheduled = false
        web?.evaluateJavascript("window.shelterDisplace?.($travelX,$travelY)", null)
        travelX = 0f
        travelY = 0f
    }
    private val selected = model.selected
    private val localModel = model.modelFile(selected)
    private val fallback: View = if (selected == "imported") TextView(context).apply {
        text = MobileLabels(context).text("Загружаю 3D…")
        setTextColor(Color.WHITE)
        gravity = android.view.Gravity.CENTER
    } else ImageView(context).apply {
        scaleType = ImageView.ScaleType.FIT_CENTER
        val asset = "mobile-portraits/$selected.png"
        runCatching { context.assets.open(asset).use { setImageDrawable(Drawable.createFromStream(it, asset)) } }
    }
    private val probe = Runnable { checkRenderer() }
    private val scrollListener = android.view.ViewTreeObserver.OnScrollChangedListener { syncVisibility() }

    init {
        contentDescription = MobileLabels(context).text(model.name)
        addView(fallback, LayoutParams(-1, -1))
    }

    fun dragWith(listener: View.OnTouchListener) {
        dragListener = listener
        setOnTouchListener(listener)
        fallback.setOnTouchListener(listener)
        web?.setOnTouchListener(listener)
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
        dragListener?.let(view::setOnTouchListener)
        if (!allowTurn && dragListener == null) view.setOnTouchListener { _, _ -> true }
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
                if (parts == listOf("personal", "avatar.vrm") && localModel != null) {
                    return runCatching { WebResourceResponse("model/gltf-binary", null, localModel.inputStream()) }.getOrElse { denied() }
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

            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                if (web === view) showFallback()
                return true
            }
        }
        addView(view, 0, LayoutParams(-1, -1))
        val frame = if (fullFrame) "full" else "portrait"
        val viewerModel = if (localModel != null) "imported" else selected
        view.loadUrl("https://avatar.shelter.invalid/mobile-avatar/index.html?model=$viewerModel&frame=$frame&move=$moveInStage&overlay=$overlay&fps=${model.fps}&physics=${model.physics}")
        postDelayed(probe, 300)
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
                pendingMotion?.let(::motion)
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

    fun render(newPhase: String, direction: Int = 0) {
        if (phase != newPhase || facing != direction) {
            phase = newPhase
            facing = direction
            updatePhase()
        }
    }

    fun wave(x: Float? = null, y: Float? = null) {
        if (ready) web?.evaluateJavascript("window.shelterWave?.(${x ?: "undefined"},${y ?: "undefined"})", null)
    }

    fun motion(id: String) {
        pendingMotion = if (ready) null else id
        if (ready) web?.evaluateJavascript("window.shelterMotion?.(" + JSONObject.quote(id) + ")", null)
    }

    fun displace(dx: Int, dy: Int) {
        if (!ready || height <= 0 || !model.physics || !model.animations || !ValueAnimator.areAnimatorsEnabled()) return
        if (!travelScheduled) {
            travelScheduled = true
            postDelayed(sendTravel, 32)
        }
        travelX += dx.toFloat() / height
        travelY += dy.toFloat() / height
    }

    private fun updatePhase() {
        if (ready) web?.evaluateJavascript("window.shelterPhase?.(" + JSONObject.quote(phase) + ",$facing)", null)
    }

    fun refreshPower() = syncVisibility(force = true)

    private fun syncVisibility(force: Boolean = false) {
        if (!ready) return
        val visible = isShown && windowVisibility == VISIBLE && getGlobalVisibleRect(android.graphics.Rect())
        if (!force && rendering == visible) return
        rendering = visible
        web?.evaluateJavascript("window.shelterVisible?.($visible," + (model.animations && ValueAnimator.areAnimatorsEnabled()) + "," + CompanionOverlay.economy(context) + ")", null)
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
        removeCallbacks(sendTravel)
        travelScheduled = false
        pendingMotion = null
        travelX = 0f
        travelY = 0f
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
