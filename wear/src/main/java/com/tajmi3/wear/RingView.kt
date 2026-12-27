package com.tajmi3.wear

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.Typeface
import android.text.TextPaint
import android.text.TextUtils
import android.view.View
import java.text.DecimalFormat
import java.text.DecimalFormatSymbols
import java.util.Locale
import kotlin.math.abs
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sqrt

/**
 * Round-screen progress view in the tajmi3 look: warm dark face, thick amber ring, the logo on top,
 * the amount still needed in big type, a percent pill and an amber + button.
 * Rows are stacked one under the other and each is shrunk to the width of the circle at its height,
 * so nothing overlaps or gets cut.
 */
class RingView(ctx: Context) : View(ctx) {
    private var data: Store.Data? = null

    private val bg = 0xFF120D08.toInt()
    private val amber = 0xFFF5A400.toInt()
    private val track = 0xFF2E2418.toInt()
    private val cream = 0xFFF6EFE2.toInt()
    private val muted = 0xFFA89B86.toInt()
    private val green = 0xFF5BD68A.toInt()
    private val ink = 0xFF14110A.toInt()

    private val ringPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val text = TextPaint(Paint.ANTI_ALIAS_FLAG).apply { textAlign = Paint.Align.CENTER }

    private fun fmt(n: Double) = DecimalFormat("#,##0.##", DecimalFormatSymbols(Locale.US)).format(n)

    fun show(d: Store.Data?) {
        data = d
        invalidate()
    }

    /** kind: 0 text, 1 logo, 2 pill (text on a filled capsule), 3 plus button */
    private class Row(val s: String, val size: Float, val color: Int, val bold: Boolean, val kind: Int = 0, val fill: Int = 0)

    override fun onDraw(c: Canvas) {
        c.drawColor(bg)
        val w = width.toFloat()
        val h = height.toFloat()
        val side = min(w, h)
        val cx = w / 2
        val cy = h / 2

        val stroke = side * 0.065f
        val r = side / 2 - stroke / 2 - side * 0.025f
        val inner = r - stroke / 2 - side * 0.04f   // usable radius inside the ring
        val rect = RectF(cx - r, cy - r, cx + r, cy + r)

        val d = data
        val pct = if (d != null && d.target > 0) min(100.0, d.saved / d.target * 100) else 0.0
        val done = pct >= 100

        ringPaint.strokeWidth = stroke
        ringPaint.color = track
        c.drawArc(rect, 0f, 360f, false, ringPaint)
        if (pct > 0) {
            ringPaint.color = if (done) green else amber
            c.drawArc(rect, -90f, (pct / 100 * 360).toFloat(), false, ringPaint)
        }

        val rows = ArrayList<Row>()
        rows += Row("", side * 0.13f, 0, false, 1)
        if (d == null) {
            rows += Row("افتح tajmi3", side * 0.085f, cream, true)
            rows += Row("على الجوال", side * 0.085f, cream, true)
            rows += Row("ليظهر التقدّم هنا", side * 0.058f, muted, false)
        } else {
            val remaining = max(0.0, d.target - d.saved)
            if (d.name.isNotBlank()) rows += Row(d.name, side * 0.062f, muted, true)
            if (d.target <= 0) {
                rows += Row("جمعت", side * 0.05f, muted, false)
                rows += Row("${fmt(d.saved)} ${d.cur}", side * 0.15f, cream, true)
                rows += Row("أدخل السعر في الجوال", side * 0.05f, muted, false)
            } else if (done) {
                rows += Row("وصلت إلى الهدف", side * 0.085f, green, true)
                rows += Row("${fmt(d.saved)} ${d.cur}", side * 0.11f, cream, true)
            } else {
                rows += Row("المتبقي", side * 0.05f, muted, false)
                rows += Row("${fmt(remaining)} ${d.cur}", side * 0.155f, cream, true)
                val week = if (d.week > 0) " · هذا الأسبوع ${fmt(d.week)}" else ""
                rows += Row("${floor(pct + 1e-9).toInt()}%$week", side * 0.058f, ink, true, 2, amber)
            }
            rows += Row("+", side * 0.15f, ink, true, 3, amber)
        }

        // 1) measure every row, 2) stack them centred, 3) shrink text rows to the chord.
        val gap = side * 0.02f
        val heights = rows.map { row ->
            when (row.kind) {
                1, 3 -> row.size
                else -> {
                    text.textSize = row.size
                    val fm = text.fontMetrics
                    (fm.descent - fm.ascent) * (if (row.kind == 2) 1.35f else 1f)
                }
            }
        }
        val total = heights.sum() + gap * (rows.size - 1)
        var y = cy - total / 2
        for ((i, row) in rows.withIndex()) {
            val rh = heights[i]
            when (row.kind) {
                1 -> Logo.draw(c, cx, y + rh / 2, rh)
                3 -> {
                    fill.color = row.fill
                    c.drawCircle(cx, y + rh / 2, rh / 2, fill)
                    ringPaint.color = row.color
                    ringPaint.strokeWidth = rh * 0.1f
                    val a = rh * 0.22f
                    c.drawLine(cx - a, y + rh / 2, cx + a, y + rh / 2, ringPaint)
                    c.drawLine(cx, y + rh / 2 - a, cx, y + rh / 2 + a, ringPaint)
                }
                else -> {
                    val dy = max(abs(y - cy), abs(y + rh - cy))
                    val chord = 2 * sqrt(max(0f, inner * inner - dy * dy))
                    text.typeface = if (row.bold) Typeface.DEFAULT_BOLD else Typeface.DEFAULT
                    text.color = row.color
                    var size = row.size
                    text.textSize = size
                    val maxW = chord * 0.92f
                    if (text.measureText(row.s) > maxW) {
                        size = max(row.size * 0.5f, size * maxW / text.measureText(row.s))
                        text.textSize = size
                    }
                    val fm = text.fontMetrics
                    val shown = TextUtils.ellipsize(row.s, text, maxW, TextUtils.TruncateAt.END).toString()
                    val base = y + rh / 2 - (fm.ascent + fm.descent) / 2
                    if (row.kind == 2) {
                        val pw = text.measureText(shown) + size * 1.4f
                        fill.color = row.fill
                        c.drawRoundRect(RectF(cx - pw / 2, y, cx + pw / 2, y + rh), rh / 2, rh / 2, fill)
                    }
                    c.drawText(shown, cx, base, text)
                }
            }
            y += rh + gap
        }
    }
}
