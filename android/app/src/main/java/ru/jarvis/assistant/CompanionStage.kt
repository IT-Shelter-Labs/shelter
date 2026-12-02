package ru.jarvis.assistant

import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.view.Gravity
import android.view.View
import android.widget.LinearLayout
import android.widget.TextView

internal class CompanionStage(context: Context, surface: Int, private val ink: Int, private val accent: Int, compact: Boolean = false) :
    LinearLayout(context) {
    private val avatar = MobileAvatar(context)
    private val labels = MobileLabels(context)
    private val viewer = MobileAvatarView(context, avatar, allowTurn = !compact)
    private val phaseLabel = TextView(context).apply {
        textSize = if (compact) 12f else 14f
        setTextColor(ink)
        accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
    }

    init {
        orientation = HORIZONTAL
        gravity = Gravity.CENTER_VERTICAL
        setPadding(dp(12), dp(10), dp(14), dp(10))
        background = GradientDrawable(GradientDrawable.Orientation.BL_TR,
            intArrayOf(Color.argb(58, Color.red(accent), Color.green(accent), Color.blue(accent)), surface)).apply {
            cornerRadius = dp(22).toFloat()
            setStroke(dp(1), Color.argb(78, Color.red(accent), Color.green(accent), Color.blue(accent)))
        }
        addView(viewer, LayoutParams(dp(if (compact) 72 else 126), dp(if (compact) 92 else 166)))
        addView(LinearLayout(context).apply {
            orientation = VERTICAL
            addView(TextView(context).apply {
                text = labels.text(avatar.name)
                textSize = if (compact) 16f else 26f
                typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
                setTextColor(ink)
            })
            addView(phaseLabel, LayoutParams(-1, -2).apply { topMargin = dp(4) })
        }, LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f).apply { marginStart = dp(if (compact) 8 else 14) })
    }

    fun render(message: String, engaged: Boolean) {
        if (phaseLabel.text != message) phaseLabel.text = message
        phaseLabel.setTextColor(if (engaged) accent else ink)
        val phase = when (message) {
            labels.text("Слушаю") -> "listening"
            labels.text("Готовлю ответ") -> "thinking"
            labels.text("Отвечаю") -> "speaking"
            else -> "idle"
        }
        viewer.render(phase)
    }

    fun walking(moving: Boolean) {
        viewer.render(if (moving) "walking" else "idle")
    }

    private fun dp(value: Int) = (value * resources.displayMetrics.density + .5f).toInt()
}
