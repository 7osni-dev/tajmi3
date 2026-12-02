package com.tajmi3.app

import android.content.Context
import com.google.android.gms.wearable.PutDataMapRequest
import com.google.android.gms.wearable.Wearable

/** Sends the current progress to the paired watch app (same package id). */
object WatchSync {
    private const val P = "tajmi3_watchsync"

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
            req.dataMap.putLong("t", System.currentTimeMillis())
            Wearable.getDataClient(ctx).putDataItem(req.asPutDataRequest().setUrgent())
        } catch (_: Throwable) {
        }
    }

    /** The phone app is closed: add the watch amount to the last known total and send it back. */
    fun addLocal(ctx: Context, amount: Double) {
        val p = ctx.getSharedPreferences(P, Context.MODE_PRIVATE)
        if (!p.getBoolean("has", false)) return
        val saved = (p.getString("saved", "0")?.toDoubleOrNull() ?: 0.0) + amount
        send(
            ctx, saved,
            p.getString("target", "0")?.toDoubleOrNull() ?: 0.0,
            p.getString("cur", "₪") ?: "₪",
            p.getString("name", "") ?: "",
            p.getString("quick", "") ?: ""
        )
    }
}
