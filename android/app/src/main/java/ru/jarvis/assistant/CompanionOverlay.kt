package ru.jarvis.assistant

import android.content.Context
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.Rect
import android.graphics.drawable.GradientDrawable
import android.provider.Settings
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.TextView
import kotlinx.coroutines.flow.MutableStateFlow

/** Created on the main thread only. It exists for one active wake interaction. */
internal class CompanionOverlay(private val context: Context) {
    companion object {
        const val PREFERENCE = "companion_overlay"
        val activityVisible = MutableStateFlow(false)
        private var attached: View? = null

        fun touchBounds(): Rect? {
            val view = attached?.takeIf { it.isLaidOut } ?: return null
            val origin = IntArray(2).also(view::getLocationOnScreen)
            return Rect(origin[0], origin[1], origin[0] + view.width, origin[1] + view.height)
        }
    }

    private val windows = context.getSystemService(WindowManager::class.java)
    private val labels = MobileLabels(context)
    private val prefs = context.getSharedPreferences("settings", Context.MODE_PRIVATE)
    private var container: View? = null
    private var stage: CompanionStage? = null
    private var dismissed = false
    private var lastPhase: String? = null

    fun update(phase: String?) {
        lastPhase = phase
        if (phase == null) dismissed = false
        if (phase == null || dismissed || activityVisible.value || !prefs.getBoolean(PREFERENCE, false) || !Settings.canDrawOverlays(context)) {
            hide()
            return
        }
        if (container == null) {
            val surface = Color.rgb(27, 38, 40)
            val ink = Color.rgb(237, 247, 241)
            val accent = Color.rgb(143, 226, 204)
            val portrait = CompanionStage(context, surface, ink, accent, compact = true).apply { background = null }
            val handle = TextView(context).apply {
                text = "⠿"
                textSize = 23f
                setTextColor(accent)
                gravity = Gravity.CENTER
                contentDescription = labels.text("Переместить персонажа")
            }
            val toolbar = LinearLayout(context).apply {
                gravity = Gravity.CENTER_VERTICAL
                addView(handle, LinearLayout.LayoutParams(0, dp(36), 1f))
                addView(TextView(context).apply {
                    text = "×"
                    textSize = 24f
                    setTextColor(ink)
                    gravity = Gravity.CENTER
                    contentDescription = labels.text("Скрыть персонажа")
                    setOnClickListener { dismissed = true; hide() }
                }, LinearLayout.LayoutParams(dp(48), dp(42)))
            }
            val view = LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                background = GradientDrawable().apply {
                    setColor(surface)
                    cornerRadius = dp(20).toFloat()
                    setStroke(dp(1), Color.argb(110, Color.red(accent), Color.green(accent), Color.blue(accent)))
                }
                clipToOutline = true
                addView(toolbar, LinearLayout.LayoutParams(-1, -2))
                addView(portrait, LinearLayout.LayoutParams(-1, -2))
            }
            val metrics = context.resources.displayMetrics
            val width = dp(minOf(238, context.resources.configuration.screenWidthDp - 20))
            val params = WindowManager.LayoutParams(
                width, -2,
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
                PixelFormat.TRANSLUCENT,
            ).apply {
                gravity = Gravity.TOP or Gravity.LEFT
                x = prefs.getInt("overlay_x", metrics.widthPixels - width - dp(12)).coerceIn(0, (metrics.widthPixels - width).coerceAtLeast(0))
                y = prefs.getInt("overlay_y", dp(56)).coerceIn(0, (metrics.heightPixels - dp(170)).coerceAtLeast(0))
            }
            var startX = 0f
            var startY = 0f
            var anchorX = 0
            var anchorY = 0
            val dragFrame = Rect()
            handle.setOnTouchListener { handleView, event ->
                when (event.actionMasked) {
                    MotionEvent.ACTION_DOWN -> {
                        startX = event.rawX; startY = event.rawY
                        // Android can move the window after rotation or inset changes.
                        view.getWindowVisibleDisplayFrame(dragFrame)
                        val origin = IntArray(2).also(view::getLocationOnScreen)
                        anchorX = origin[0] - dragFrame.left
                        anchorY = origin[1] - dragFrame.top
                        portrait.walking(true)
                        true
                    }
                    MotionEvent.ACTION_MOVE -> {
                        params.x = (anchorX + (event.rawX - startX).toInt()).coerceIn(0, (dragFrame.width() - view.width).coerceAtLeast(0))
                        params.y = (anchorY + (event.rawY - startY).toInt()).coerceIn(0, (dragFrame.height() - view.height).coerceAtLeast(0))
                        runCatching { windows.updateViewLayout(view, params) }
                        true
                    }
                    MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                        prefs.edit().putInt("overlay_x", params.x).putInt("overlay_y", params.y).apply()
                        portrait.walking(false)
                        lastPhase?.let { portrait.render(labels.text(it), true) }
                        if (event.actionMasked == MotionEvent.ACTION_UP) handleView.performClick()
                        true
                    }
                    else -> false
                }
            }
            if (runCatching { windows.addView(view, params) }.isFailure) return
            attached = view
            container = view
            stage = portrait
        }
        stage?.render(labels.text(phase), true)
    }

    fun hide() {
        if (attached === container) attached = null
        container?.let { runCatching { windows.removeViewImmediate(it) } }
        container = null
        stage = null
    }

    private fun dp(value: Int) = (value * context.resources.displayMetrics.density + .5f).toInt()
}
