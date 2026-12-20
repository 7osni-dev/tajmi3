package com.tajmi3.wear

import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF

/** The tajmi3 logo (amber squircle, smile and two coins), drawn at any size. */
object Logo {
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val line = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }

    fun draw(c: Canvas, cx: Float, cy: Float, size: Float) {
        val k = size / 64f
        val x0 = cx - size / 2
        val y0 = cy - size / 2
        fun x(v: Float) = x0 + v * k
        fun y(v: Float) = y0 + v * k
        fill.color = 0xFFF5A400.toInt()
        c.drawRoundRect(RectF(x(2f), y(2f), x(62f), y(62f)), 19 * k, 19 * k, fill)
        val p = Path()
        p.moveTo(x(15f), y(31f))
        p.cubicTo(x(15f), y(41f), x(22.6f), y(48f), x(32f), y(48f))
        p.cubicTo(x(41.4f), y(48f), x(49f), y(41f), x(49f), y(31f))
        line.color = 0xFF14110A.toInt()
        line.strokeWidth = 6.5f * k
        c.drawPath(p, line)
        fill.color = 0xFF14110A.toInt()
        c.drawCircle(x(25.5f), y(22f), 5 * k, fill)
        fill.color = 0xFF7D5304.toInt()
        c.drawCircle(x(39.5f), y(16f), 5 * k, fill)
    }
}
