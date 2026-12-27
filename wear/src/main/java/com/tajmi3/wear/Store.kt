package com.tajmi3.wear

import android.content.Context
import com.google.android.gms.wearable.DataMap

object Store {
    const val ACTION = "com.tajmi3.wear.UPDATED"
    private const val P = "tajmi3_watch"

    data class Data(
        val saved: Double, val target: Double, val cur: String, val name: String,
        val quick: List<Double> = emptyList(),
        /** saved this week; 0 when nothing was, or when the week the phone reported is over */
        val week: Double = 0.0
    )

    fun save(ctx: Context, m: DataMap) {
        val p = ctx.getSharedPreferences(P, Context.MODE_PRIVATE)
        // The watch reads the phone's last message again every time it opens. If it was already saved, saving it again
        // would hide an amount just added here that the phone has not answered yet.
        val t = m.getLong("t")
        if (t != 0L && t == p.getLong("t", 0)) return
        p.edit()
            .putLong("t", t)
            .putString("saved", m.getDouble("saved").toString())
            .putString("target", m.getDouble("target").toString())
            .putString("cur", m.getString("cur") ?: "₪")
            .putString("name", m.getString("name") ?: "")
            .putString("quick", m.getString("quick") ?: "")
            .putString("week", m.getDouble("week").toString())
            .putLong("weekStart", m.getLong("weekStart"))
            // the phone sends an empty page when every page was deleted
            .putBoolean("has", !((m.getString("name") ?: "").isBlank() && m.getDouble("target") <= 0))
            .apply()
    }

    fun load(ctx: Context): Data? {
        val p = ctx.getSharedPreferences(P, Context.MODE_PRIVATE)
        if (!p.getBoolean("has", false)) return null
        val thisWeek = System.currentTimeMillis() < p.getLong("weekStart", 0) + 7 * 86_400_000L
        return Data(
            p.getString("saved", "0")!!.toDoubleOrNull() ?: 0.0,
            p.getString("target", "0")!!.toDoubleOrNull() ?: 0.0,
            p.getString("cur", "₪")!!,
            p.getString("name", "")!!,
            (p.getString("quick", "") ?: "").split(",").mapNotNull { it.trim().toDoubleOrNull() }.filter { it > 0 },
            if (thisWeek) p.getString("week", "0")!!.toDoubleOrNull() ?: 0.0 else 0.0
        )
    }

    /** Show the new total right away; the phone confirms with the real value later. */
    fun addLocal(ctx: Context, amount: Double) {
        val d = load(ctx) ?: return
        ctx.getSharedPreferences(P, Context.MODE_PRIVATE).edit()
            .putString("saved", (d.saved + amount).toString())
            .putString("week", (d.week + amount).toString()).apply()
    }
}
