package com.tajmi3.app

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.BitmapShader
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.RadialGradient
import android.graphics.RectF
import android.graphics.Shader
import android.graphics.Typeface
import android.text.Layout
import android.text.StaticLayout
import android.text.TextDirectionHeuristics
import android.text.TextPaint
import android.text.TextUtils
import android.util.Base64
import androidx.core.content.res.ResourcesCompat
import java.text.DecimalFormat
import java.text.DecimalFormatSymbols
import java.util.Locale
import kotlin.math.cos
import kotlin.math.floor
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * Draws a Home Screen widget as one picture, so it looks the same on every launcher and matches the
 * Windows widgets (desktop/widget.html): same surface with a soft glow of the page colour, tinted ring
 * with a gradient arc, "remaining" chip, and the app's Tajawal font. Sizes follow the desktop design
 * (in dp) and scale with the space the launcher gives the widget.
 */
object WidgetArt {

    /** One savings page, as the app sends it (dState() in index.html). */
    data class Page(
        val name: String, val saved: Double, val target: Double, val acc: String,
        val dark: Boolean, val avatar: String
    )

    data class Data(val page: Page?, val app: String, val cur: String, val appDark: Boolean)

    private var fMed: Typeface? = null
    private var fBold: Typeface? = null
    private var fXBold: Typeface? = null

    private fun fonts(ctx: Context) {
        if (fBold != null) return
        fMed = try { ResourcesCompat.getFont(ctx, R.font.tajawal_medium) } catch (e: Exception) { null } ?: Typeface.DEFAULT
        fBold = try { ResourcesCompat.getFont(ctx, R.font.tajawal_bold) } catch (e: Exception) { null } ?: Typeface.DEFAULT_BOLD
        fXBold = try { ResourcesCompat.getFont(ctx, R.font.tajawal_extrabold) } catch (e: Exception) { null } ?: Typeface.DEFAULT_BOLD
    }

    fun fmt(n: Double): String = DecimalFormat("#,##0.##", DecimalFormatSymbols(Locale.US)).format(n)

    private class Theme(
        val bg: Int, val bg2: Int, val fg: Int, val mute: Int, val line: Int, val chipText: Int,
        val glow: Float, val surface: Boolean, val shadow: Boolean
    )

    private fun theme(look: String, pageDark: Boolean, acc: Int): Theme {
        val dark = when (look) { "dark" -> true; "light" -> false; "clear" -> true; else -> pageDark }
        return when {
            look == "clear" -> Theme(0, 0, Color.WHITE, Color.argb(225, 255, 255, 255), Color.argb(66, 255, 255, 255), Color.WHITE, 0f, false, true)
            dark -> Theme(
                Color.parseColor(if (look == "dark") "#0D0F13" else "#121419"),
                Color.parseColor(if (look == "dark") "#15181E" else "#1A1D24"),
                Color.parseColor("#F4F5F7"), Color.argb(153, 244, 245, 247), Color.argb(20, 255, 255, 255),
                mix(acc, 0.35f), 0.24f, true, false
            )
            else -> Theme(
                Color.WHITE, Color.parseColor("#F3F4F7"), Color.parseColor("#14161B"),
                Color.argb(148, 20, 22, 27), Color.argb(18, 0, 0, 0), mix(acc, -0.35f), 0.18f, true, false
            )
        }
    }

    /** The colour mixed toward white (k > 0) or black (k < 0). */
    private fun mix(c: Int, k: Float): Int {
        val t = if (k > 0) 255 else 0
        val a = kotlin.math.abs(k)
        fun ch(v: Int) = (v + (t - v) * a).toInt().coerceIn(0, 255)
        return Color.rgb(ch(Color.red(c)), ch(Color.green(c)), ch(Color.blue(c)))
    }

    private fun alpha(c: Int, a: Float) = Color.argb((a * 255).toInt().coerceIn(0, 255), Color.red(c), Color.green(c), Color.blue(c))

    private val GREEN = Color.parseColor("#34C77B")

    /**
     * @param wDp,hDp the widget's size on the Home Screen, in dp
     * @param density pixels per dp to draw at
     */
    fun render(ctx: Context, style: String, look: String, wDp: Float, hDp: Float, density: Float, d: Data): Bitmap {
        fonts(ctx)
        // stay well inside the size a widget picture may have
        var k = density
        val maxPx = 1_400_000f
        if (wDp * hDp * k * k > maxPx) k = sqrt(maxPx / (wDp * hDp))
        val bmp = Bitmap.createBitmap(max(1, (wDp * k).toInt()), max(1, (hDp * k).toInt()), Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        c.scale(k, k)
        Painter(c, style, look, wDp, hDp, d).draw()
        return bmp
    }

    private class Painter(val c: Canvas, val style: String, look: String, val W: Float, val H: Float, val d: Data) {
        val g = d.page
        val acc: Int = try { Color.parseColor(g?.acc ?: "#f5a300") } catch (e: Exception) { Color.parseColor("#f5a300") }
        val acc2 = mix(acc, 0.45f)
        val th = theme(look, g?.dark ?: d.appDark, acc)
        val t = g?.target ?: 0.0
        val v = max(0.0, g?.saved ?: 0.0)
        val pc = if (t > 0) min(100, floor(v / t * 100 + 1e-9).toInt()) else 0
        val rem = max(0.0, t - v)
        val done = t > 0 && rem <= 0
        val name = g?.name?.takeIf { it.isNotBlank() } ?: d.app.ifBlank { "tajmi3" }
        val sub = when {
            g == null -> "افتح التطبيق وأنشئ أول صفحة"
            t > 0 -> "ادّخرت ${fmt(v)} من ${fmt(t)} ${d.cur}"
            else -> "ادّخرت ${fmt(v)} ${d.cur}"
        }
        val remT = when {
            g == null || t <= 0 -> ""
            rem > 0 -> "المتبقي ${fmt(rem)} ${d.cur}"
            else -> "وصلت إلى الهدف ✓"
        }
        val chipCol = if (done) GREEN else th.chipText
        val avatar: Bitmap? = g?.avatar?.let { decode(it) }

        fun draw() {
            val radius = if (style == "mini") H / 2 else min(26f, H / 2)
            surface(radius)
            when (style) {
                "ring" -> ring()
                "mini" -> mini()
                "bar" -> bar()
                else -> card()
            }
        }

        // ---------- pieces ----------

        fun surface(r: Float) {
            if (!th.surface) return
            val box = RectF(0.5f, 0.5f, W - 0.5f, H - 0.5f)
            val p = Paint(Paint.ANTI_ALIAS_FLAG)
            p.shader = LinearGradient(W, 0f, 0f, H, th.bg2, th.bg, Shader.TileMode.CLAMP)
            c.drawRoundRect(box, r, r, p)
            if (th.glow > 0) {
                p.shader = RadialGradient(0f, 0f, max(W, H) * 0.85f, intArrayOf(alpha(acc, th.glow), alpha(acc, 0f)), null, Shader.TileMode.CLAMP)
                c.drawRoundRect(box, r, r, p)
            }
            p.shader = null
            p.style = Paint.Style.STROKE
            p.strokeWidth = 1f
            p.color = th.line
            c.drawRoundRect(box, r, r, p)
        }

        fun paint(face: Typeface?, size: Float, color: Int): TextPaint {
            val p = TextPaint(Paint.ANTI_ALIAS_FLAG)
            p.typeface = face
            p.textSize = size
            p.color = color
            if (th.shadow) p.setShadowLayer(size * 0.25f, 0f, size * 0.06f, Color.argb(190, 0, 0, 0))
            return p
        }

        /** One line of right-to-left text, cut with "…" if too long. align: 0 = right (start), 1 = centre, 2 = left.
         *  y is its top, or its middle when mid is true. fit: shrink up to 22% before cutting. Returns its height. */
        fun text(s: String, p: TextPaint, x: Float, y: Float, w: Float, align: Int = 0, mid: Boolean = false, fit: Boolean = false): Float {
            if (w <= 1 || s.isEmpty()) return 0f
            // names: make the text a little smaller before cutting it
            if (fit) {
                val mw = p.measureText(s)
                if (mw > w) p.textSize = max(p.textSize * 0.78f, p.textSize * w / mw)
            }
            val al = when (align) { 1 -> Layout.Alignment.ALIGN_CENTER; 2 -> Layout.Alignment.ALIGN_OPPOSITE; else -> Layout.Alignment.ALIGN_NORMAL }
            val l = StaticLayout.Builder.obtain(s, 0, s.length, p, w.toInt())
                .setTextDirection(TextDirectionHeuristics.RTL)
                .setAlignment(al)
                .setMaxLines(1)
                .setEllipsize(TextUtils.TruncateAt.END)
                .setIncludePad(false)
                .build()
            c.save()
            c.translate(x, if (mid) y - l.height / 2f else y)
            l.draw(c)
            c.restore()
            return l.height.toFloat()
        }

        fun textW(s: String, p: TextPaint) = p.measureText(s)

        /** "45%" with a smaller, softer % sign, centred on cx with its middle at cy. */
        fun percent(cx: Float, cy: Float, size: Float, color: Int, alignRight: Float = -1f) {
            val big = paint(fXBold, size, color)
            val small = paint(fBold, size * 0.5f, alpha(color, 0.75f))
            val n = pc.toString()
            val wn = big.measureText(n)
            val ws = small.measureText("%") + size * 0.04f
            val x0 = if (alignRight >= 0) alignRight - wn - ws else cx - (wn + ws) / 2
            val r = android.graphics.Rect()
            big.getTextBounds("0", 0, 1, r)
            val base = cy + r.height() / 2f
            c.drawText(n, x0, base, big)
            c.drawText("%", x0 + wn + size * 0.04f, base, small)
        }

        fun ringAt(cx: Float, cy: Float, dia: Float, stroke: Float) {
            val r = dia / 2 - stroke / 2
            val box = RectF(cx - r, cy - r, cx + r, cy + r)
            val p = Paint(Paint.ANTI_ALIAS_FLAG)
            p.style = Paint.Style.STROKE
            p.strokeWidth = stroke
            p.strokeCap = Paint.Cap.ROUND
            p.color = alpha(acc, 0.18f)
            if (th.shadow) p.setShadowLayer(4f, 0f, 1f, Color.argb(110, 0, 0, 0))
            c.drawArc(box, 0f, 360f, false, p)
            if (pc > 0) {
                p.clearShadowLayer()
                if (done) p.color = GREEN
                else p.shader = LinearGradient(box.left, box.top, box.right, box.bottom, acc2, acc, Shader.TileMode.CLAMP)
                c.drawArc(box, -90f, 360f * pc / 100f, false, p)
                if (pc < 100) {
                    val a = Math.toRadians(pc * 3.6 - 90)
                    val dot = Paint(Paint.ANTI_ALIAS_FLAG)
                    dot.color = Color.argb(230, 255, 255, 255)
                    c.drawCircle(cx + r * cos(a).toFloat(), cy + r * sin(a).toFloat(), stroke * 0.28f, dot)
                }
            }
        }

        fun photo(bm: Bitmap, cx: Float, cy: Float, dia: Float, alphaV: Int, border: Boolean) {
            val p = Paint(Paint.ANTI_ALIAS_FLAG)
            val sh = BitmapShader(bm, Shader.TileMode.CLAMP, Shader.TileMode.CLAMP)
            val s = dia / min(bm.width, bm.height)
            val m = android.graphics.Matrix()
            m.setScale(s, s)
            m.postTranslate(cx - bm.width * s / 2, cy - bm.height * s / 2)
            sh.setLocalMatrix(m)
            p.shader = sh
            p.alpha = alphaV
            c.drawCircle(cx, cy, dia / 2, p)
            if (border) {
                val b = Paint(Paint.ANTI_ALIAS_FLAG)
                b.style = Paint.Style.STROKE
                b.strokeWidth = 1.5f
                b.color = alpha(acc, 0.6f)
                c.drawCircle(cx, cy, dia / 2, b)
            }
        }

        /** Rounded "remaining" label. right = its right edge, top = its top. */
        fun chip(s: String, size: Float, right: Float, top: Float, maxW: Float, centre: Boolean = false) {
            if (s.isEmpty()) return
            val p = paint(fBold, size, chipCol)
            val padX = size * 0.85f
            val h = size * 2.05f
            val w = min(maxW, textW(s, p) + padX * 2)
            val l = if (centre) right - w / 2 else right - w
            val bg = Paint(Paint.ANTI_ALIAS_FLAG)
            bg.color = when {
                th.shadow -> Color.argb(72, 0, 0, 0)
                done -> alpha(GREEN, 0.16f)
                else -> alpha(acc, 0.16f)
            }
            c.drawRoundRect(RectF(l, top, l + w, top + h), h / 2, h / 2, bg)
            text(s, p, l + padX, top + h / 2 + size * 0.04f, w - padX * 2, 1, mid = true)
        }

        // ---------- the four styles (same layout as desktop/widget.html) ----------

        /** Card: name and amounts on the right, ring on the left. Desktop size 340 × 156. */
        fun card() {
            val u = min(H / 156f, W / 300f)
            val dia = min(H - 30 * u, 122 * u)
            val ringCx = 16 * u + dia / 2
            val cy = H / 2
            avatar?.let { photo(it, ringCx, cy, dia * 0.57f, 41, false) }
            ringAt(ringCx, cy, dia, 10 * u * dia / (122 * u))
            percent(ringCx, cy - (if (done) 0f else 6 * u), 30 * u * dia / (122 * u), th.fg)
            if (!done) text("تم ادّخاره", paint(fBold, 11 * u, th.mute), ringCx - dia / 2, cy + 12 * u, dia, 1)

            val right = W - 20 * u
            val left = ringCx + dia / 2 + 16 * u
            val tw = right - left
            var y = 18 * u
            // brand: dot + app name
            val bp = paint(fBold, 11 * u, th.mute)
            val dot = Paint(Paint.ANTI_ALIAS_FLAG)
            dot.color = acc
            c.drawCircle(right - 3.5f * u, y + 6.5f * u, 3.5f * u, dot)
            text(d.app.ifBlank { "tajmi3" }, bp, left, y, tw - 12 * u)
            y += 13 * u + 8 * u
            y += text(name, paint(fXBold, 20 * u, th.fg), left, y, tw, fit = true) + 4 * u
            text(sub, paint(fMed, 13 * u, th.mute), left, y, tw)
            chip(remT, 13 * u, right, H - 18 * u - 13 * u * 2.05f, tw)
        }

        /** Ring: one big ring, name and chip under it. Desktop size 204 × 224. */
        fun ring() {
            val u = min(H / 224f, W / 204f)
            val hasChip = remT.isNotEmpty()
            val below = 22 * u + (if (hasChip) 30 * u else 0f) + 12 * u
            val dia = min(142 * u * 1.1f, min(W - 28 * u, H - 16 * u - below))
            val cx = W / 2
            val cy = 16 * u + dia / 2
            val s = dia / 142f
            avatar?.let { photo(it, cx, cy, dia * 0.66f, 41, false) }
            ringAt(cx, cy, dia, 11 * s)
            percent(cx, cy - (if (t > 0) 7 * s else 0f), 38 * s, th.fg)
            if (t > 0) text("من ${fmt(t)} ${d.cur}", paint(fBold, 11.5f * s, th.mute), cx - dia / 2, cy + 16 * s, dia, 1)
            var y = H - 12 * u - (if (hasChip) 24.6f * u + 5 * u else 0f) - 20 * u
            text(name, paint(fXBold, 15.5f * u, th.fg), 12 * u, y, W - 24 * u, 1, fit = true)
            y += 20 * u + 5 * u
            if (hasChip) chip(remT, 12 * u, cx, y, W - 24 * u, true)
        }

        /** Mini: small ring + name + remaining. Desktop size 238 × 66. */
        fun mini() {
            val u = min(H / 66f, W / 180f)
            val dia = min(46 * u, H - 14 * u)
            val cx = 10 * u + dia / 2
            val cy = H / 2
            ringAt(cx, cy, dia, 6.5f * dia / 50f)
            percent(cx, cy, 14 * dia / 50f, th.fg)
            val right = W - 14 * u
            val left = cx + dia / 2 + 9 * u
            val np = paint(fXBold, 15 * u, th.fg)
            val rp = paint(fBold, 12.5f * u, chipCol)
            val total = 15 * u * 1.25f + 3 * u + 12.5f * u * 1.25f
            val y = cy - total / 2
            text(name, np, left, y, right - left, fit = true)
            val line2 = if (done) "وصلت ✓" else remT.ifEmpty { sub }
            text(line2, if (remT.isEmpty()) paint(fMed, 12.5f * u, th.mute) else rp, left, y + 15 * u * 1.25f + 3 * u, right - left, fit = true)
        }

        /** Bar: name and % on top, thick bar, amounts under it. Desktop size 428 × 100. */
        fun bar() {
            val u = min(H / 100f, W / 330f)
            val padX = 22 * u
            val right = W - padX
            val left = padX
            val gap = 10 * u
            val row1 = 28 * u
            val barH = 10 * u
            val row2 = 12.5f * u * 1.3f
            var y = (H - (row1 + gap + barH + gap + row2)) / 2
            // % on the left
            val pw = paint(fXBold, 28 * u, th.fg).measureText(pc.toString()) + paint(fBold, 14 * u, th.fg).measureText("%") + 2 * u
            percent(0f, y + row1 / 2, 28 * u, th.fg, alignRight = left + pw)
            // photo + name on the right
            var nameRight = right
            if (avatar != null) {
                val ad = 30 * u
                photo(avatar, right - ad / 2, y + row1 / 2, ad, 255, true)
                nameRight -= ad + 10 * u
            }
            val np = paint(fXBold, 18 * u, th.fg)
            text(name, np, left + pw + 12 * u, y + row1 / 2, nameRight - left - pw - 12 * u, mid = true, fit = true)
            y += row1 + gap
            // the bar fills from the right, like the app
            val bp = Paint(Paint.ANTI_ALIAS_FLAG)
            bp.color = if (th.shadow) Color.argb(80, 0, 0, 0) else alpha(acc, 0.18f)
            c.drawRoundRect(RectF(left, y, right, y + barH), barH / 2, barH / 2, bp)
            if (pc > 0) {
                val fl = right - (right - left) * pc / 100f
                if (done) bp.color = GREEN
                else bp.shader = LinearGradient(right, 0f, fl, 0f, acc, acc2, Shader.TileMode.CLAMP)
                c.drawRoundRect(RectF(min(fl, right - barH), y, right, y + barH), barH / 2, barH / 2, bp)
            }
            y += barH + gap
            val rp = paint(fBold, 12.5f * u, chipCol)
            val rw = if (remT.isEmpty()) 0f else min(textW(remT, rp) + 2 * u, (right - left) * 0.55f)
            text(sub, paint(fMed, 12.5f * u, th.mute), left + rw + 10 * u, y, right - left - rw - 10 * u)
            if (rw > 0) text(remT, rp, left, y, rw, 2)
        }
    }

    private val cache = HashMap<Int, Bitmap?>()

    /** Page photo from the app (a data: URL), made small. */
    private fun decode(url: String): Bitmap? {
        if (url.isBlank()) return null
        val key = url.hashCode()
        if (cache.containsKey(key)) return cache[key]
        val bm = try {
            val b64 = url.substringAfter("base64,", "")
            if (b64.isEmpty()) null else {
                val bytes = Base64.decode(b64, Base64.DEFAULT)
                val o = BitmapFactory.Options()
                o.inJustDecodeBounds = true
                BitmapFactory.decodeByteArray(bytes, 0, bytes.size, o)
                var s = 1
                while (max(o.outWidth, o.outHeight) / (s * 2) >= 256) s *= 2
                val o2 = BitmapFactory.Options()
                o2.inSampleSize = s
                BitmapFactory.decodeByteArray(bytes, 0, bytes.size, o2)
            }
        } catch (e: Exception) { null }
        if (cache.size > 12) cache.clear()
        cache[key] = bm
        return bm
    }
}
