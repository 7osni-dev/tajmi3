package com.tajmi3.app

import android.content.Context
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.wearable.Wearable
import java.util.Calendar

/** Sends the current progress to the paired watch app (same package id). */
object WatchSync {
    private const val P = "tajmi3_watchsync"

    /** What was saved this week, and when that week began: the watch stops showing it once the week is over. */
    fun setWeek(ctx: Context, net: Double, start: Long) {
        ctx.getSharedPreferences(P, Context.MODE_PRIVATE).edit()
            .putString("week", net.toString()).putLong("weekStart", start).apply()
    }

    fun send(ctx: Context, saved: Double, target: Double, cur: String, name: String, quick: String) {
        // remember what the watch shows, so an amount added on the watch can be confirmed
        // even when the phone app is closed
        ctx.getSharedPreferences(P, Context.MODE_PRIVATE).edit()
            .putString("saved", saved.toString())
            .putString("target", target.toString())
            .putString("cur", cur)
            .putString("name", name)
            .putString("quick", quick)
            .putBoolean("has", true)
            .apply()
        try {
            val req = PutDataMapRequest.create("/tajmi3")
            req.dataMap.putDouble("saved", saved)
            req.dataMap.putDouble("target", target)
            req.dataMap.putString("cur", cur)
            req.dataMap.putString("name", name)
            req.dataMap.putString("quick", quick)
            val p = ctx.getSharedPreferences(P, Context.MODE_PRIVATE)
            req.dataMap.putDouble("week", p.getString("week", "0")?.toDoubleOrNull() ?: 0.0)
            req.dataMap.putLong("weekStart", p.getLong("weekStart", 0))
            req.dataMap.putLong("t", System.currentTimeMillis())
            Wearable.getDataClient(ctx).putDataItem(req.asPutDataRequest().setUrgent())
        } catch (_: Throwable) {
        }
    }

    /** Sunday 00:00 of this week, like perStats('w') in index.html. */
    private fun weekStart(): Long = Calendar.getInstance().run {
        set(Calendar.HOUR_OF_DAY, 0)
        set(Calendar.MINUTE, 0)
        set(Calendar.SECOND, 0)
        set(Calendar.MILLISECOND, 0)
        add(Calendar.DAY_OF_YEAR, 1 - get(Calendar.DAY_OF_WEEK))
        timeInMillis
    }

    /** The phone app is closed: add the watch amount to the last known total and send it back. */
    fun addLocal(ctx: Context, amount: Double) {
        val p = ctx.getSharedPreferences(P, Context.MODE_PRIVATE)
        if (!p.getBoolean("has", false)) return
        val saved = (p.getString("saved", "0")?.toDoubleOrNull() ?: 0.0) + amount
        // the app may not have been opened since a new week began: that week starts from zero
        val start = p.getLong("weekStart", 0)
        val now = weekStart()
        val week = if (start < now) 0.0 else p.getString("week", "0")?.toDoubleOrNull() ?: 0.0
        setWeek(ctx, week + amount, maxOf(start, now))
        send(
            ctx, saved,
            p.getString("target", "0")?.toDoubleOrNull() ?: 0.0,
            p.getString("cur", "₪") ?: "₪",
            p.getString("name", "") ?: "",
            p.getString("quick", "") ?: ""
        )
    }
}
