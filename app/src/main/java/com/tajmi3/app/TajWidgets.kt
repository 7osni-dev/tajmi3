package com.tajmi3.app

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.res.Configuration
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.SizeF
import android.widget.RemoteViews
import org.json.JSONObject
import java.io.File

/**
 * Home Screen widgets, the Android twin of the Windows wallpaper widgets: four styles (card, ring, mini, bar),
 * each one shows a page you pick (or the page open in the app) in a look you pick.
 * The app sends its state with TajmiAndroid.widgetState(json) (dState() in index.html); it is kept in a file,
 * so the widgets also draw after a reboot and update when the watch adds an amount while the app is closed.
 */
object TajWidgets {

    private const val PREFS = "tajmi3_widgets"
    private const val FILE = "widget-state.json"

    val KINDS: List<Pair<Class<out BaseWidget>, String>> = listOf(
        CardWidget::class.java to "card",
        RingWidget::class.java to "ring",
        MiniWidget::class.java to "mini",
        BarWidget::class.java to "bar"
    )

    private val main = Handler(Looper.getMainLooper())
    private var pending: Runnable? = null
    private var lastJson: String? = null

    private fun file(ctx: Context) = File(ctx.filesDir, FILE)

    private fun read(ctx: Context): JSONObject? = try {
        val f = file(ctx)
        if (f.exists()) JSONObject(f.readText()) else null
    } catch (e: Exception) { null }

    /** New state from the app. Saves it and redraws the widgets a moment later (the app sends often while you type). */
    fun saveState(ctx: Context, json: String) {
        if (json == lastJson) return
        lastJson = json
        try { file(ctx).writeText(json) } catch (e: Exception) {}
        pending?.let { main.removeCallbacks(it) }
        val r = Runnable { updateAll(ctx) }
        pending = r
        main.postDelayed(r, 350)
    }

    /** The watch added an amount while the app is closed: show the new total on the widgets right away. */
    fun addLocal(ctx: Context, amount: Double) {
        val s = read(ctx) ?: return
        val pid = s.opt("pid")?.toString() ?: return
        val pages = s.optJSONArray("pages") ?: return
        for (i in 0 until pages.length()) {
            val p = pages.optJSONObject(i) ?: continue
            if (p.opt("id")?.toString() == pid) {
                p.put("saved", p.optDouble("saved", 0.0) + amount)
                if (s.has("saved")) s.put("saved", s.optDouble("saved", 0.0) + amount)
                try { file(ctx).writeText(s.toString()) } catch (e: Exception) {}
                lastJson = null
                updateAll(ctx)
                return
            }
        }
    }

    /** Pages for the setup screen: id → name. */
    fun pages(ctx: Context): List<Pair<String, String>> {
        val arr = read(ctx)?.optJSONArray("pages") ?: return emptyList()
        return (0 until arr.length()).mapNotNull { i ->
            val p = arr.optJSONObject(i) ?: return@mapNotNull null
            p.opt("id").toString() to p.optString("name").ifBlank { "صفحة ${i + 1}" }
        }
    }

    private fun prefs(ctx: Context) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    fun pageOf(ctx: Context, id: Int): String = prefs(ctx).getString("page_$id", "cur") ?: "cur"
    fun lookOf(ctx: Context, id: Int): String = prefs(ctx).getString("look_$id", "page") ?: "page"
    fun setPage(ctx: Context, id: Int, page: String) = prefs(ctx).edit().putString("page_$id", page).apply()
    fun setLook(ctx: Context, id: Int, look: String) = prefs(ctx).edit().putString("look_$id", look).apply()
    fun forget(ctx: Context, id: Int) = prefs(ctx).edit().remove("page_$id").remove("look_$id").apply()

    private fun data(ctx: Context, id: Int): WidgetArt.Data {
        val s = read(ctx)
        val app = s?.optString("app")?.ifBlank { null } ?: "tajmi3"
        val cur = s?.optString("cur")?.ifBlank { null } ?: "₪"
        val appDark = s?.optBoolean("dark", true) ?: true
        val pages = s?.optJSONArray("pages")
        var pick: JSONObject? = null
        if (pages != null) {
            val want = pageOf(ctx, id)
            val pid = s.opt("pid")?.toString()
            for (i in 0 until pages.length()) {
                val p = pages.optJSONObject(i) ?: continue
                if (want != "cur" && p.opt("id")?.toString() == want) { pick = p; break }
            }
            if (pick == null) for (i in 0 until pages.length()) {
                val p = pages.optJSONObject(i) ?: continue
                if (p.opt("id")?.toString() == pid) { pick = p; break }
            }
        }
        val page = pick?.let {
            WidgetArt.Page(
                it.optString("name"), it.optDouble("saved", 0.0), it.optDouble("target", 0.0),
                it.optString("acc").ifBlank { "#f5a300" }, it.optBoolean("dark", appDark), it.optString("avatar")
            )
        }
        return WidgetArt.Data(page, app, cur, appDark)
    }

    private fun defaultSize(style: String) = when (style) {
        "ring" -> SizeF(170f, 180f)
        "mini" -> SizeF(170f, 70f)
        "bar" -> SizeF(340f, 84f)
        else -> SizeF(340f, 165f)
    }

    /** The widget's size on the Home Screen right now, in dp. */
    private fun sizeOf(ctx: Context, mgr: AppWidgetManager, id: Int, style: String): SizeF {
        val o: Bundle = mgr.getAppWidgetOptions(id) ?: return defaultSize(style)
        val portrait = ctx.resources.configuration.orientation != Configuration.ORIENTATION_LANDSCAPE
        if (Build.VERSION.SDK_INT >= 31) {
            @Suppress("DEPRECATION")
            val list = o.getParcelableArrayList<SizeF>(AppWidgetManager.OPTION_APPWIDGET_SIZES)
            if (!list.isNullOrEmpty()) {
                return if (portrait) list.minByOrNull { it.width / it.height }!! else list.maxByOrNull { it.width / it.height }!!
            }
        }
        val w = o.getInt(if (portrait) AppWidgetManager.OPTION_APPWIDGET_MIN_WIDTH else AppWidgetManager.OPTION_APPWIDGET_MAX_WIDTH)
        val h = o.getInt(if (portrait) AppWidgetManager.OPTION_APPWIDGET_MAX_HEIGHT else AppWidgetManager.OPTION_APPWIDGET_MIN_HEIGHT)
        return if (w > 0 && h > 0) SizeF(w.toFloat(), h.toFloat()) else defaultSize(style)
    }

    fun update(ctx: Context, mgr: AppWidgetManager, id: Int, style: String) {
        try {
            val sz = sizeOf(ctx, mgr, id, style)
            val d = data(ctx, id)
            val bmp = WidgetArt.render(ctx, style, lookOf(ctx, id), sz.width, sz.height, ctx.resources.displayMetrics.density, d)
            val rv = RemoteViews(ctx.packageName, R.layout.widget_img)
            rv.setImageViewBitmap(R.id.w_img, bmp)
            val g = d.page
            rv.setContentDescription(
                R.id.w_img,
                if (g == null) "tajmi3" else if (g.target > 0)
                    "${g.name}: ادّخرت ${WidgetArt.fmt(g.saved)} من ${WidgetArt.fmt(g.target)} ${d.cur}"
                else "${g.name}: ادّخرت ${WidgetArt.fmt(g.saved)} ${d.cur}"
            )
            val open = Intent(ctx, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            rv.setOnClickPendingIntent(
                R.id.w_img,
                PendingIntent.getActivity(ctx, id, open, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
            )
            mgr.updateAppWidget(id, rv)
        } catch (e: Throwable) {
            android.util.Log.w("tajmi3", "widget $id", e)
        }
    }

    fun updateAll(ctx: Context) {
        val mgr = AppWidgetManager.getInstance(ctx) ?: return
        for ((cls, style) in KINDS) {
            for (id in mgr.getAppWidgetIds(ComponentName(ctx, cls))) update(ctx, mgr, id, style)
        }
    }

    fun count(ctx: Context): Int {
        val mgr = AppWidgetManager.getInstance(ctx) ?: return 0
        return KINDS.sumOf { mgr.getAppWidgetIds(ComponentName(ctx, it.first)).size }
    }

    /** Asks the launcher to put a widget on the Home Screen (the user confirms). False if the launcher can't. */
    fun pin(ctx: Context, style: String): Boolean {
        val mgr = AppWidgetManager.getInstance(ctx) ?: return false
        if (!mgr.isRequestPinAppWidgetSupported) return false
        val cls = KINDS.firstOrNull { it.second == style }?.first ?: CardWidget::class.java
        return try { mgr.requestPinAppWidget(ComponentName(ctx, cls), null, null) } catch (e: Exception) { false }
    }
}

abstract class BaseWidget(private val style: String) : AppWidgetProvider() {
    override fun onUpdate(ctx: Context, mgr: AppWidgetManager, ids: IntArray) {
        for (id in ids) TajWidgets.update(ctx, mgr, id, style)
    }

    override fun onAppWidgetOptionsChanged(ctx: Context, mgr: AppWidgetManager, id: Int, newOptions: Bundle?) {
        TajWidgets.update(ctx, mgr, id, style)
    }

    override fun onDeleted(ctx: Context, ids: IntArray) {
        for (id in ids) TajWidgets.forget(ctx, id)
    }
}

class CardWidget : BaseWidget("card")
class RingWidget : BaseWidget("ring")
class MiniWidget : BaseWidget("mini")
class BarWidget : BaseWidget("bar")
