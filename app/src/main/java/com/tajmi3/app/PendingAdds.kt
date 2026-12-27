package com.tajmi3.app

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

/** Amounts sent from the watch, waiting until the app's page applies them. */
object PendingAdds {
    private const val P = "tajmi3_pending"

    @Synchronized
    fun add(ctx: Context, amount: Double, time: Long) {
        val p = ctx.getSharedPreferences(P, Context.MODE_PRIVATE)
        val a = JSONArray(p.getString("list", "[]"))
        a.put(JSONObject().put("a", amount).put("t", time))
        p.edit().putString("list", a.toString()).apply()
    }

    /** The queue as [{a: amount, t: when it was saved on the watch}], emptied. */
    @Synchronized
    fun takeTimed(ctx: Context): String {
        val p = ctx.getSharedPreferences(P, Context.MODE_PRIVATE)
        val s = p.getString("list", "[]") ?: "[]"
        p.edit().putString("list", "[]").apply()
        // entries kept by an older version are plain numbers, without a time
        val a = JSONArray(s)
        val out = JSONArray()
        for (i in 0 until a.length()) out.put(a.optJSONObject(i) ?: JSONObject().put("a", a.optDouble(i)).put("t", 0L))
        return out.toString()
    }

    /** Only the amounts, for a page from before takeTimed. */
    @Synchronized
    fun take(ctx: Context): String {
        val a = JSONArray(takeTimed(ctx))
        val out = JSONArray()
        for (i in 0 until a.length()) out.put(a.getJSONObject(i).optDouble("a"))
        return out.toString()
    }
}
