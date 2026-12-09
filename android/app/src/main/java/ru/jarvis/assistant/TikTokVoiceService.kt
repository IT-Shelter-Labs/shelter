package ru.jarvis.assistant

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Path
import android.graphics.Rect
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull

/** Performs one explicit command in the active TikTok window. No screen data leaves the service. */
class TikTokVoiceService : AccessibilityService() {
    companion object {
        internal val PACKAGES = setOf("com.zhiliaoapp.musically", "com.ss.android.ugc.trill", "com.zhiliaoapp.musically.go")
        private var connected: TikTokVoiceService? = null
        internal fun ready(): Boolean = connected != null
        internal suspend fun foreground(): Boolean = withContext(Dispatchers.Main.immediate) { connected?.videoWindow() != null }
        internal suspend fun perform(action: VideoAction): String = withContext(Dispatchers.Main.immediate) {
            connected?.applyCommand(action) ?: "Включите управление TikTok в разделе «Команды»."
        }
    }

    override fun onServiceConnected() { connected = this }
    override fun onAccessibilityEvent(event: AccessibilityEvent?) = Unit
    override fun onInterrupt() = Unit
    override fun onDestroy() {
        if (connected === this) connected = null
        super.onDestroy()
    }

    private fun videoWindow(): AccessibilityNodeInfo? = rootInActiveWindow?.takeIf { it.packageName?.toString() in PACKAGES }

    private val commands = Mutex()

    private suspend fun applyCommand(action: VideoAction): String = commands.withLock { applyInActiveFeed(action) }

    private suspend fun applyInActiveFeed(action: VideoAction): String {
        val root = videoWindow() ?: return "Откройте ленту TikTok."
        return when (action) {
            VideoAction.NEXT, VideoAction.PREVIOUS -> {
                if (!root.nodes().any { it.matches(shareLabels + likeLabels + likedLabels) }) {
                    return "Откройте ролик в ленте TikTok."
                }
                if (swipe(root, action == VideoAction.NEXT)) "" else "Android не выполнил перелистывание."
            }
            VideoAction.LIKE -> press(root, likeLabels, likedLabels, "Лайк уже поставлен.")
            VideoAction.FAVORITE -> press(root, favoriteLabels, savedLabels, "Ролик уже в избранном.")
            VideoAction.SHARE -> press(root, shareLabels)
            VideoAction.REPOST -> {
                val repost = root.nodes().firstOrNull { it.matches(repostLabels) }
                if (repost != null && repost.click()) return ""
                if (root.nodes().any { it.matches(undoRepostLabels) }) return "Репост уже сделан."
                val opened = root.nodes().firstOrNull { it.matches(shareLabels) }?.click() == true
                if (!opened) return missingButton
                repeat(6) {
                    delay(200)
                    val panel = videoWindow() ?: return "Окно TikTok закрылось."
                    if (panel.nodes().any { it.matches(undoRepostLabels) }) return "Репост уже сделан."
                    val button = panel.nodes().firstOrNull { it.matches(repostLabels) }
                    if (button != null && button.click()) return ""
                }
                missingButton
            }
        }
    }

    private fun press(root: AccessibilityNodeInfo, labels: Set<String>, done: Set<String> = emptySet(), already: String = ""): String {
        val buttons = root.nodes().filter { it.isVisibleToUser }
        if (buttons.any { it.matches(done) }) return already
        val node = buttons.firstOrNull { it.matches(labels) } ?: return missingButton
        if (node.isChecked || node.isSelected) return already
        return if (node.click()) "" else missingButton
    }

    private fun AccessibilityNodeInfo.click(): Boolean {
        var target: AccessibilityNodeInfo? = this
        repeat(4) {
            val current = target ?: return false
            if (current.packageName?.toString() !in PACKAGES || !current.isVisibleToUser) return false
            if (current.isClickable && current.isEnabled) return current.performAction(AccessibilityNodeInfo.ACTION_CLICK)
            target = current.parent
        }
        return false
    }

    private suspend fun swipe(root: AccessibilityNodeInfo, next: Boolean): Boolean {
        val bounds = Rect().also(root::getBoundsInScreen)
        if (bounds.width() < 100 || bounds.height() < 220 || root.packageName?.toString() !in PACKAGES) return false
        val top = bounds.top + bounds.height() * .28f
        val bottom = bounds.top + bounds.height() * .76f
        val overlay = CompanionOverlay.touchBounds()
        val center = bounds.exactCenterX()
        val x = if (overlay != null && overlay.left <= center && overlay.right >= center &&
            overlay.top <= bottom && overlay.bottom >= top) {
            val left = (overlay.left - bounds.left).coerceAtLeast(0)
            val right = (bounds.right - overlay.right).coerceAtLeast(0)
            if (maxOf(left, right) < 24 * resources.displayMetrics.density) return false
            if (left >= right) bounds.left + left / 2f else bounds.right - right / 2f
        } else center
        val path = Path().apply {
            moveTo(x, if (next) bottom else top)
            lineTo(x, if (next) top else bottom)
        }
        val gesture = GestureDescription.Builder().addStroke(GestureDescription.StrokeDescription(path, 0, 280)).build()
        val finished = CompletableDeferred<Boolean>()
        if (!dispatchGesture(gesture, object : GestureResultCallback() {
                override fun onCompleted(gestureDescription: GestureDescription?) { finished.complete(true) }
                override fun onCancelled(gestureDescription: GestureDescription?) { finished.complete(false) }
            }, null)
        ) return false
        return withTimeoutOrNull(1200) { finished.await() } == true
    }

    private fun AccessibilityNodeInfo.nodes(): List<AccessibilityNodeInfo> {
        val result = mutableListOf<AccessibilityNodeInfo>()
        val queue = ArrayDeque<AccessibilityNodeInfo>()
        queue.add(this)
        while (queue.isNotEmpty() && result.size < 240) {
            val node = queue.removeFirst()
            result += node
            for (i in 0 until node.childCount.coerceAtMost(60)) node.getChild(i)?.let(queue::addLast)
        }
        return result
    }

    private fun AccessibilityNodeInfo.matches(labels: Set<String>): Boolean {
        if (!isVisibleToUser) return false
        return sequenceOf(contentDescription, text).filterNotNull().map { commandWords(it.toString()) }
            .any { value -> labels.any { label ->
                value == label || value.startsWith("$label ") && value.removePrefix("$label ").firstOrNull()?.isDigit() == true
            } }
    }

    private val missingButton = "TikTok не показал доступную кнопку для этого действия."
    private val likeLabels = setOf("like", "like video", "нравится", "лайк", "поставить лайк", "поставить отметку нравится")
    private val likedLabels = setOf("unlike", "liked", "убрать лайк", "не нравится", "удалить отметку нравится")
    private val favoriteLabels = setOf("add to favorites", "add to favourites", "favorites", "в избранное", "добавить в избранное", "сохранить в избранное")
    private val savedLabels = setOf("remove from favorites", "remove from favourites", "убрать из избранного", "удалить из избранного")
    private val shareLabels = setOf("share", "share video", "поделиться", "поделиться видео")
    private val repostLabels = setOf("repost", "репост", "сделать репост")
    private val undoRepostLabels = setOf("remove repost", "undo repost", "удалить репост", "отменить репост")
}
