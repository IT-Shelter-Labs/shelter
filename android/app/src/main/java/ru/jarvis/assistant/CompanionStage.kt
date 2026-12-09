package ru.jarvis.assistant

import android.content.Context
import android.graphics.Typeface
import android.view.Gravity
import android.view.View
import android.widget.LinearLayout
import android.widget.TextView

internal class CompanionStage(context: Context, private val palette: MobileAppearance,
    immersive: Boolean = false) : LinearLayout(context) {
    private val avatar = MobileAvatar(context)
    private val labels = MobileLabels(context)
    private val viewer = MobileAvatarView(context, avatar, fullFrame = immersive, moveInStage = immersive)
    private val scene: View = viewer
    private val phaseLabel = TextView(context).apply {
        textSize = 14f
        setTextColor(palette.ink)
        accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
    }

    init {
        orientation = if (immersive) VERTICAL else HORIZONTAL
        gravity = if (immersive) Gravity.CENTER_HORIZONTAL else Gravity.CENTER_VERTICAL
        setPadding(dp(12), dp(10), dp(14), dp(10))
        background = palette.surface(dp(22).toFloat(), dp(1))
        val immersiveHeight = (resources.configuration.screenHeightDp - 265).coerceIn(260, 610)
        addView(scene, if (immersive) LayoutParams(-1, dp(immersiveHeight))
            else LayoutParams(dp(126), dp(166)))
        addView(LinearLayout(context).apply {
            orientation = VERTICAL
            if (immersive) gravity = Gravity.CENTER_HORIZONTAL
            addView(TextView(context).apply {
                text = labels.text(avatar.name)
                textSize = 26f
                typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
                setTextColor(palette.ink)
            })
            addView(phaseLabel, LayoutParams(-1, -2).apply { topMargin = dp(4) })
        }, if (immersive) LayoutParams(-1, LayoutParams.WRAP_CONTENT).apply { topMargin = dp(8) }
            else LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f).apply { marginStart = dp(14) })
    }

    fun render(message: String, engaged: Boolean) {
        if (phaseLabel.text != message) phaseLabel.text = message
        phaseLabel.setTextColor(if (engaged) palette.accent else palette.ink)
        val phase = when (message) {
            labels.text("Слушаю") -> "listening"
            labels.text("Готовлю ответ") -> "thinking"
            labels.text("Отвечаю") -> "speaking"
            else -> "idle"
        }
        viewer.render(phase)
    }

    fun fitViewport(availableHeight: Int) {
        val detailsHeight = height - scene.height
        val fittedHeight = (availableHeight - detailsHeight).coerceIn(dp(96), dp(610))
        val params = scene.layoutParams
        if (params.height != fittedHeight) {
            params.height = fittedHeight
            scene.layoutParams = params
        }
    }

    fun motion(id: String) = viewer.motion(id)

    private fun dp(value: Int) = (value * resources.displayMetrics.density + .5f).toInt()
}
