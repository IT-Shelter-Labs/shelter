package ru.jarvis.assistant

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.RadialGradient
import android.graphics.Shader
import android.view.View

/** Portrait lighting and orbit lines. Drawn only on invalidation. */
internal class OrbitBackdrop(context: Context, private val tint: Int) : View(context) {
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val halo = RadialGradient(0f, 0f, 62f,
        intArrayOf(withAlpha(tint, 170), withAlpha(tint, 64), withAlpha(tint, 0)),
        floatArrayOf(0f, .6f, 1f), Shader.TileMode.CLAMP)

    init { importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_NO }

    override fun onDraw(canvas: Canvas) {
        val scale = minOf(width, height) / 100f
        canvas.save()
        canvas.translate(width * .5f, height * .53f)
        canvas.scale(scale, scale)
        paint.style = Paint.Style.FILL
        paint.shader = halo
        canvas.drawCircle(0f, 0f, 62f, paint)
        paint.shader = null
        paint.style = Paint.Style.STROKE
        paint.strokeWidth = .38f
        paint.color = withAlpha(tint, 118)
        canvas.drawCircle(0f, 0f, 40f, paint)
        canvas.drawCircle(0f, 0f, 46f, paint)
        canvas.rotate(-25f)
        canvas.drawOval(-63f, -20f, 63f, 20f, paint)
        paint.style = Paint.Style.FILL
        paint.color = tint
        canvas.drawCircle(-40f, 0f, 1.25f, paint)
        canvas.drawCircle(0f, -46f, 1.5f, paint)
        canvas.drawCircle(43f, -14.6f, 1.2f, paint)
        canvas.restore()
    }
}
