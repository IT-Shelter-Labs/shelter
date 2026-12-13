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
    private val scene: View = android.widget.FrameLayout(context).apply {
        addView(OrbitBackdrop(context, palette.accent), android.widget.FrameLayout.LayoutParams(-1, -1))
        addView(viewer, android.widget.FrameLayout.LayoutParams(-1, -1))
    }
    private val phaseLabel = TextView(context).apply {
        textSize = 14f
        gravity = Gravity.CENTER_HORIZONTAL
        setTextColor(palette.ink)
        accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
    }

    init {
        orientation = VERTICAL
        gravity = Gravity.CENTER_HORIZONTAL
        setPadding(dp(12), dp(10), dp(14), dp(10))
        background = palette.spotlight(dp(22).toFloat(), dp(1))
        val immersiveHeight = (resources.configuration.screenHeightDp - 265).coerceIn(260, 610)
        addView(scene, if (immersive) LayoutParams(-1, dp(immersiveHeight))
            else LayoutParams(-1, dp((resources.configuration.screenHeightDp / 4).coerceIn(150, 260))))
        addView(LinearLayout(context).apply {
            orientation = VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            addView(TextView(context).apply {
                text = labels.text(avatar.name)
                gravity = Gravity.CENTER_HORIZONTAL
                textSize = 26f
                typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
                setTextColor(palette.ink)
            })
            addView(phaseLabel, LayoutParams(-1, -2).apply { topMargin = dp(4) })
        }, LayoutParams(-1, LayoutParams.WRAP_CONTENT).apply { topMargin = dp(6) })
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

    fun refreshPower() = viewer.refreshPower()

    fun motion(id: String) = viewer.motion(id)

    private fun dp(value: Int) = (value * resources.displayMetrics.density + .5f).toInt()
}
