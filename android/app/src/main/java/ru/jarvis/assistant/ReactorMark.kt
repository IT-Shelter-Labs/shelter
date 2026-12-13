package ru.jarvis.assistant

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.RadialGradient
import android.graphics.Shader
import android.view.View

/** Static companion emblem. The home screen does not need a second WebGL viewer. */
internal class ReactorMark(context: Context, private val tint: Int) : View(context) {
    private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }
    private val glow = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        shader = RadialGradient(0f, 0f, 50f, intArrayOf(-1, tint, withAlpha(tint, 70), withAlpha(tint, 0)),
            floatArrayOf(0f, .09f, .32f, 1f), Shader.TileMode.CLAMP)
    }

    init { importantForAccessibility = IMPORTANT_FOR_ACCESSIBILITY_NO }

    override fun onDraw(canvas: Canvas) {
        val scale = minOf(width, height) / 100f
        canvas.save()
        canvas.translate(width / 2f, height / 2f)
        canvas.scale(scale, scale)
        canvas.drawCircle(0f, 0f, 50f, glow)
        line.color = withAlpha(tint, 100)
        line.strokeWidth = .8f
        canvas.drawCircle(0f, 0f, 44f, line)
        canvas.drawCircle(0f, 0f, 18f, line)
        for (i in 0 until 48) {
            canvas.drawLine(0f, -31f, 0f, if (i % 4 == 0) -26f else -29f, line)
            canvas.rotate(7.5f)
        }
        line.color = tint
        line.strokeWidth = 2.4f
        for (i in 0..2) {
            canvas.drawArc(-39f, -39f, 39f, 39f, -82f + i * 120, 95f, false, line)
            canvas.drawArc(-34f, -34f, 34f, 34f, -10f + i * 120, 38f, false, line)
        }
        canvas.restore()
    }
}
