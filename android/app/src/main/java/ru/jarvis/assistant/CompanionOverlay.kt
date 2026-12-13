package ru.jarvis.assistant

import android.animation.Animator
import android.animation.AnimatorListenerAdapter
import android.animation.ValueAnimator
import android.app.KeyguardManager
import android.content.Context
import android.graphics.PixelFormat
import android.graphics.Rect
import android.os.PowerManager
import android.provider.Settings
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import android.view.WindowManager
import android.view.accessibility.AccessibilityManager
import kotlinx.coroutines.flow.MutableStateFlow
import kotlin.math.abs
import kotlin.math.hypot
import kotlin.math.roundToInt

/** A transparent, character-sized window owned by the microphone session. */
internal class CompanionOverlay(private val context: Context) {
    companion object {
        const val PREFERENCE = "companion_overlay"
        const val ECO = "companion_eco"
        fun economy(context: Context) =
            context.getSharedPreferences("settings", Context.MODE_PRIVATE).getBoolean(ECO, false) ||
                context.getSystemService(PowerManager::class.java)?.isPowerSaveMode == true
        const val ROAM = "companion_overlay_walk"
        private const val IDLE = "Жду голосового вызова"
        val activityVisible = MutableStateFlow(false)
        private var attached: View? = null

        fun touchBounds(): Rect? {
            val view = attached?.takeIf { it.isLaidOut && it.isShown } ?: return null
            val origin = IntArray(2).also(view::getLocationOnScreen)
            return Rect(origin[0], origin[1], origin[0] + view.width, origin[1] + view.height)
        }
    }

    private val windows = context.getSystemService(WindowManager::class.java)
    private val prefs = context.getSharedPreferences("settings", Context.MODE_PRIVATE)
    private var viewer: MobileAvatarView? = null
    private var dismissed = false
    private var lastPhase: String? = null
    private var walking: ValueAnimator? = null
    private var horizontalDirection = -1
    private var verticalDirection = 1
    private var pointer = MotionEvent.INVALID_POINTER_ID
    private var dragging = false
    private var positionPending = false
    private var pendingX = 0
    private var pendingY = 0

    private val roam = Runnable { stroll() }
    private val moveFrame = Runnable {
        positionPending = false
        viewer?.let { move(it, pendingX, pendingY) }
    }
    private val hold = Runnable { viewer?.performLongClick() }

    private fun screenUnlocked() = context.getSystemService(PowerManager::class.java)?.isInteractive == true &&
        context.getSystemService(KeyguardManager::class.java)?.isKeyguardLocked == false

    private fun allowed() = !activityVisible.value && prefs.getBoolean(PREFERENCE, false) &&
        Settings.canDrawOverlays(context) && screenUnlocked()

    private fun canRoam() = pointer == MotionEvent.INVALID_POINTER_ID && !dismissed && lastPhase == IDLE &&
        prefs.getBoolean(ROAM, false) && prefs.getBoolean("mobile_avatar_motion", true) &&
        ValueAnimator.areAnimatorsEnabled() && !economy(context) && allowed() &&
        context.getSystemService(AccessibilityManager::class.java)?.isTouchExplorationEnabled != true

    private fun scheduleRoam(delay: Long = 9_000L) {
        viewer?.let { view ->
            view.removeCallbacks(roam)
            if (canRoam()) view.postDelayed(roam, delay)
        }
    }

    private fun cancelRoam() {
        viewer?.removeCallbacks(roam)
        val current = walking
        walking = null
        current?.cancel()
    }

    fun onPowerChanged() {
        viewer?.refreshPower()
        if (economy(context)) {
            cancelRoam()
            if (!dragging) viewer?.let(::renderPhase)
        } else scheduleRoam()
    }

    fun refreshScreenState() { update(lastPhase) }

    fun showAgain() {
        dismissed = false
        refreshScreenState()
    }

    fun update(phase: String?) {
        val changed = lastPhase != phase
        lastPhase = phase
        if (phase == null || dismissed || !allowed()) {
            hide()
            return
        }
        val view = viewer ?: attach() ?: return
        if (changed) {
            cancelRoam()
            scheduleRoam()
        }
        if (walking == null && !dragging) renderPhase(view)
    }

    private fun attach(): MobileAvatarView? {
        val view = MobileAvatarView(context, MobileAvatar(context), allowTurn = false, overlay = true)
        val size = avatarSize()
        val params = WindowManager.LayoutParams(
            size.first, size.second,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL or
                WindowManager.LayoutParams.FLAG_HARDWARE_ACCELERATED,
            PixelFormat.TRANSLUCENT,
        ).apply {
            gravity = Gravity.TOP or Gravity.LEFT
            x = (context.resources.displayMetrics.widthPixels - width - dp(12)).coerceAtLeast(0)
            y = dp(64)
        }
        view.setOnClickListener { view.wave() }
        view.setOnLongClickListener {
            dismissed = true
            hide()
            true
        }
        setupDrag(view)
        if (runCatching { windows.addView(view, params) }.isFailure) return null
        attached = view
        viewer = view
        view.post {
            if (viewer !== view) return@post
            restorePosition(view)
            scheduleRoam()
        }
        return view
    }

    private fun avatarSize(): Pair<Int, Int> {
        val height = (context.resources.configuration.screenHeightDp / 3).coerceIn(100, 188)
        return dp((height * .64f).roundToInt()) to dp(height)
    }

    private fun limits(view: View): Pair<Int, Int> {
        val params = view.layoutParams as WindowManager.LayoutParams
        val frame = Rect().also(view::getWindowVisibleDisplayFrame)
        return (frame.width() - params.width).coerceAtLeast(0) to (frame.height() - params.height).coerceAtLeast(0)
    }

    private fun move(view: MobileAvatarView, x: Int, y: Int) {
        val params = view.layoutParams as WindowManager.LayoutParams
        if (params.x == x && params.y == y) return
        view.displace(x - params.x, y - params.y)
        params.x = x
        params.y = y
        updateLayout(view, params)
    }

    private fun updateLayout(view: View, params: WindowManager.LayoutParams) {
        if (runCatching { windows.updateViewLayout(view, params) }.isFailure) hide()
    }

    private fun restorePosition(view: View) {
        val params = view.layoutParams as WindowManager.LayoutParams
        val (maxX, maxY) = limits(view)
        params.x = if (prefs.contains("overlay_fraction_x"))
            (prefs.getFloat("overlay_fraction_x", 1f).coerceIn(0f, 1f) * maxX).roundToInt() else (maxX - dp(12)).coerceAtLeast(0)
        params.y = if (prefs.contains("overlay_fraction_y"))
            (prefs.getFloat("overlay_fraction_y", 0f).coerceIn(0f, 1f) * maxY).roundToInt() else dp(64).coerceAtMost(maxY)
        updateLayout(view, params)
    }

    private fun setupDrag(view: MobileAvatarView) {
        val slop = ViewConfiguration.get(context).scaledTouchSlop
        var startX = 0f
        var startY = 0f
        var anchorX = 0
        var anchorY = 0
        var maxX = 0
        var maxY = 0
        val frame = Rect()
        view.dragWith { _, event ->
            val params = view.layoutParams as WindowManager.LayoutParams
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    pointer = event.getPointerId(0)
                    cancelRoam()
                    renderPhase(view)
                    startX = event.rawX
                    startY = event.rawY
                    view.getWindowVisibleDisplayFrame(frame)
                    anchorX = params.x
                    anchorY = params.y
                    maxX = (frame.width() - params.width).coerceAtLeast(0)
                    maxY = (frame.height() - params.height).coerceAtLeast(0)
                    view.postDelayed(hold, ViewConfiguration.getLongPressTimeout().toLong())
                }
                MotionEvent.ACTION_MOVE -> if (event.getPointerId(0) == pointer && viewer === view) {
                    val dx = (event.rawX - startX).roundToInt()
                    val dy = (event.rawY - startY).roundToInt()
                    if (dragging || maxOf(abs(dx), abs(dy)) >= slop) {
                        view.removeCallbacks(hold)
                        dragging = true
                        pendingX = (anchorX + dx).coerceIn(0, maxX)
                        pendingY = (anchorY + dy).coerceIn(0, maxY)
                        if (!positionPending) {
                            positionPending = true
                            view.postOnAnimation(moveFrame)
                        }
                    }
                }
                MotionEvent.ACTION_POINTER_DOWN -> view.removeCallbacks(hold)
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    view.removeCallbacks(hold)
                    view.removeCallbacks(moveFrame)
                    if (viewer === view && dragging) {
                        if (positionPending) move(view, pendingX, pendingY)
                        val edit = prefs.edit()
                        if (maxX > 0) edit.putFloat("overlay_fraction_x", params.x.toFloat() / maxX)
                        if (maxY > 0) edit.putFloat("overlay_fraction_y", params.y.toFloat() / maxY)
                        edit.apply()
                    } else if (viewer === view && event.actionMasked == MotionEvent.ACTION_UP &&
                        event.getPointerId(0) == pointer && view.width > 0 && view.height > 0) {
                        view.wave(event.x / view.width, event.y / view.height)
                    }
                    dragging = false
                    pointer = MotionEvent.INVALID_POINTER_ID
                    positionPending = false
                    if (viewer === view) renderPhase(view)
                    scheduleRoam(14_000L)
                }
            }
            true
        }
    }

    private fun stroll() {
        val view = viewer ?: return
        if (!canRoam() || !view.isLaidOut) return
        val params = view.layoutParams as WindowManager.LayoutParams
        val (maxX, maxY) = limits(view)
        val fromX = params.x.coerceIn(0, maxX)
        val fromY = params.y.coerceIn(0, maxY)
        val step = dp(70)
        if (fromX + horizontalDirection * step !in 0..maxX) horizontalDirection *= -1
        val rise = dp(24)
        if (fromY + verticalDirection * rise !in 0..maxY) verticalDirection *= -1
        val toX = (fromX + horizontalDirection * step).coerceIn(0, maxX)
        val toY = (fromY + verticalDirection * rise).coerceIn(0, maxY)
        if (toX == fromX && toY == fromY) return
        view.render("walking", (toX - fromX).compareTo(0))
        val distance = hypot((toX - fromX).toDouble(), (toY - fromY).toDouble())
        val animation = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = (distance / dp(54) * 1000).toLong().coerceIn(500L, 1600L)
            addUpdateListener {
                val progress = it.animatedValue as Float
                move(view, (fromX + (toX - fromX) * progress).roundToInt(),
                    (fromY + (toY - fromY) * progress).roundToInt())
            }
            addListener(object : AnimatorListenerAdapter() {
                override fun onAnimationEnd(animator: Animator) {
                    if (walking !== animator) return
                    walking = null
                    renderPhase(view)
                    scheduleRoam(24_000L)
                }
            })
        }
        walking = animation
        animation.start()
    }

    private fun renderPhase(view: MobileAvatarView) {
        view.render(when (lastPhase) {
            "Слушаю" -> "listening"
            "Готовлю ответ" -> "thinking"
            "Отвечаю" -> "speaking"
            else -> "idle"
        })
    }

    fun hide() {
        cancelRoam()
        val view = viewer ?: return
        viewer = null
        if (attached === view) attached = null
        view.removeCallbacks(hold)
        view.removeCallbacks(moveFrame)
        pointer = MotionEvent.INVALID_POINTER_ID
        dragging = false
        positionPending = false
        runCatching { windows.removeViewImmediate(view) }
    }

    fun adaptToScreen() {
        val view = viewer ?: return
        cancelRoam()
        view.removeCallbacks(hold)
        view.removeCallbacks(moveFrame)
        positionPending = false
        pointer = MotionEvent.INVALID_POINTER_ID
        dragging = false
        val (width, height) = avatarSize()
        val params = view.layoutParams as WindowManager.LayoutParams
        params.width = width
        params.height = height
        updateLayout(view, params)
        view.post {
            if (viewer !== view) return@post
            restorePosition(view)
            renderPhase(view)
            scheduleRoam()
        }
    }

    private fun dp(value: Int) = (value * context.resources.displayMetrics.density + .5f).toInt()
}
