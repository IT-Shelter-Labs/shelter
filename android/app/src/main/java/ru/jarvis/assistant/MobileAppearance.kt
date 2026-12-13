package ru.jarvis.assistant

import android.content.Context
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.view.View
import android.widget.LinearLayout
import kotlin.math.abs
import kotlin.math.pow
import kotlin.math.roundToInt

internal enum class MobileThemeArt(val id: String, val title: String) {
    CLASSIC("dark", "Jarvis"),
    GLASS("glass", "Жидкое стекло"),
    ECLIPSE("aurora", "Затмение");

    companion object {
        fun fromPreference(id: String?) = when (id) {
            GLASS.id -> GLASS
            "nebula", "cosmos", "eclipse", "space", ECLIPSE.id -> ECLIPSE
            else -> CLASSIC
        }
    }
}

internal enum class MobileAccent(val id: String, val title: String, val hue: Float) {
    CYAN("cyan", "Бирюзовый", 194f), BLUE("blue", "Синий", 214f), VIOLET("violet", "Фиолетовый", 262f),
    GREEN("green", "Зелёный", 152f), AMBER("amber", "Янтарный", 36f), ROSE("rose", "Розовый", 338f);

    // Same hue and highlighted HSL value (accent-2) as app/src/lib/theme.ts and app.css.
    fun brightColor(): Int = hsl(hue, .9, .74)

    companion object {
        const val DEFAULT_ID = "cyan"
        fun fromPreference(id: String?) = entries.firstOrNull { it.id == id } ?: CYAN

        private fun hsl(hue: Float, saturation: Double, light: Double): Int {
            val chroma = (1 - abs(2 * light - 1)) * saturation
            val h = hue / 60.0
            val x = chroma * (1 - abs(h % 2 - 1))
            val m = light - chroma / 2
            val (red, green, blue) = when (h.toInt()) {
                0 -> Triple(chroma, x, 0.0)
                1 -> Triple(x, chroma, 0.0)
                2 -> Triple(0.0, chroma, x)
                3 -> Triple(0.0, x, chroma)
                4 -> Triple(x, 0.0, chroma)
                else -> Triple(chroma, 0.0, x)
            }
            return rgb(((red + m) * 255).roundToInt(), ((green + m) * 255).roundToInt(), ((blue + m) * 255).roundToInt())
        }
    }
}

internal data class MobileAppearance(
    val background: Int, val panel: Int, val ink: Int, val secondary: Int, val accent: Int,
    val art: MobileThemeArt,
) {
    companion object {
        fun read(context: Context, id: String? = null): MobileAppearance {
            val prefs = context.getSharedPreferences("settings", Context.MODE_PRIVATE)
            return resolve(id ?: prefs.getString("theme", null), prefs.getString("theme_accent", null))
        }

        fun resolve(id: String?, accentId: String?): MobileAppearance = when (val art = MobileThemeArt.fromPreference(id)) {
            MobileThemeArt.GLASS -> MobileAppearance(0xff151016.toInt(), 0xdc2c2531.toInt(), 0xfffdf7ff.toInt(),
                0xffdacdde.toInt(), 0xffeed5ff.toInt(), art)
            MobileThemeArt.ECLIPSE -> MobileAppearance(0xff080808.toInt(), 0xed191919.toInt(), 0xfffafafa.toInt(),
                0xffbcbcbc.toInt(), 0xffededed.toInt(), art)
            MobileThemeArt.CLASSIC -> MobileAppearance(0xff05090f.toInt(), 0xff0d1823.toInt(), 0xffe3f3fa.toInt(),
                0xff9db8c5.toInt(), MobileAccent.fromPreference(accentId).brightColor(), art)
        }
    }

    val accentInk: Int get() = if (contrastRatio(accent, 0xff031119.toInt()) >= contrastRatio(accent, -1)) 0xff031119.toInt() else -1

    fun tintedPanel(strength: Int): Int = composite(withAlpha(accent, strength), panel)

    // Native, static color fields rather than illustrations or raster wallpapers.
    fun backdrop(): GradientDrawable = GradientDrawable(GradientDrawable.Orientation.TL_BR, when (art) {
        MobileThemeArt.CLASSIC -> intArrayOf(composite(withAlpha(accent, 27), background), background, background)
        MobileThemeArt.GLASS -> intArrayOf(0xff55385e.toInt(), 0xff242742.toInt(), 0xff124049.toInt())
        MobileThemeArt.ECLIPSE -> intArrayOf(0xff27282b.toInt(), 0xff111113.toInt(), background)
    })

    fun spotlight(radius: Float, strokeWidth: Int) = GradientDrawable(GradientDrawable.Orientation.TL_BR,
        intArrayOf(tintedPanel(45), tintedPanel(5), tintedPanel(26))).apply {
        cornerRadius = radius
        setStroke(strokeWidth, withAlpha(accent, 78))
    }

    fun swatch(radius: Float, strokeWidth: Int): GradientDrawable = backdrop().apply {
        cornerRadius = radius
        setStroke(strokeWidth, withAlpha(accent, 136))
    }
    fun surface(radius: Float, strokeWidth: Int, emphasized: Boolean = false): GradientDrawable {
        val lift = if (art == MobileThemeArt.GLASS) 20 else 10
        val top = Color.argb(Color.alpha(panel), Color.red(panel) + lift, Color.green(panel) + lift, Color.blue(panel) + lift)
        return GradientDrawable(GradientDrawable.Orientation.TL_BR, intArrayOf(top, tintedPanel(9), panel)).apply {
            cornerRadius = radius
            setStroke(strokeWidth, if (emphasized) accent else withAlpha(accent, 49))
        }
    }

}

private fun rgb(red: Int, green: Int, blue: Int) = (255 shl 24) or (red shl 16) or (green shl 8) or blue
internal fun withAlpha(color: Int, alpha: Int) = (color and 0xffffff) or (alpha.coerceIn(0, 255) shl 24)

internal fun composite(front: Int, backdrop: Int): Int {
    val alpha = front ushr 24
    fun channel(shift: Int) = (((front ushr shift) and 255) * alpha +
        ((backdrop ushr shift) and 255) * (255 - alpha) + 127) / 255
    return rgb(channel(16), channel(8), channel(0))
}

internal fun contrastRatio(first: Int, second: Int): Double {
    fun light(color: Int): Double {
        fun channel(shift: Int): Double {
            val x = ((color ushr shift) and 255) / 255.0
            return if (x <= .04045) x / 12.92 else ((x + .055) / 1.055).pow(2.4)
        }
        return channel(16) * .2126 + channel(8) * .7152 + channel(0) * .0722
    }
    val a = light(first)
    val b = light(second)
    return (maxOf(a, b) + .05) / (minOf(a, b) + .05)
}

/** Reflow equal-width controls on constrained screens and align their surfaces when in a row. */
internal class AdaptiveRow(context: Context, private val reflow: Boolean) : LinearLayout(context) {
    init { isBaselineAligned = false }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        val density = resources.displayMetrics.density
        val minimumCell = (96 * resources.configuration.fontScale.coerceAtLeast(1f) * density).roundToInt()
        val width = View.MeasureSpec.getSize(widthMeasureSpec) - paddingLeft - paddingRight
        val vertical = reflow && childCount > 1 && width < minimumCell * childCount
        orientation = if (vertical) VERTICAL else HORIZONTAL
        for (index in 0 until childCount) {
            val params = getChildAt(index).layoutParams as LayoutParams
            params.width = if (vertical) LayoutParams.MATCH_PARENT else 0
            params.height = LayoutParams.WRAP_CONTENT
            params.weight = if (vertical) 0f else 1f
        }
        super.onMeasure(widthMeasureSpec, heightMeasureSpec)
        if (vertical || childCount < 2) return
        val tallest = (0 until childCount).maxOf { getChildAt(it).measuredHeight }
        if ((0 until childCount).any { getChildAt(it).measuredHeight != tallest }) {
            for (index in 0 until childCount) (getChildAt(index).layoutParams as LayoutParams).height = tallest
            super.onMeasure(widthMeasureSpec, heightMeasureSpec)
        }
    }
}
