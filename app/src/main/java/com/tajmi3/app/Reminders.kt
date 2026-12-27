package com.tajmi3.app

import android.Manifest
import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import org.json.JSONObject
import java.util.Calendar

/**
 * Daily or weekly saving reminder (Settings → التذكيرات). The page sends the plan as JSON (remPlan() in index.html):
 * {on, freq: "day"|"week", h, m, dow (0 = Sunday), skip, last (time of the newest saved amount), title, body, test}.
 * It is a normal notification, so Wear OS shows it on the watch by itself.
 * The alarm is inexact on purpose: an exact one needs a special permission, and a few minutes do not matter here.
 */
object Reminders {
    private const val CHANNEL = "tajmi3_remind"
    private const val NOTIF_ID = 2
    private const val PREFS = "tajmi3_rem"

    private fun prefs(ctx: Context) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    private fun plan(ctx: Context): JSONObject? = try {
        prefs(ctx).getString("plan", null)?.let { JSONObject(it) }
    } catch (_: Exception) {
        null
    }

    fun set(ctx: Context, json: String) {
        val p = try { JSONObject(json) } catch (_: Exception) { return }
        if (p.optBoolean("test")) {
            show(ctx, p)
            return
        }
        val text = p.toString()
        // same plan: the alarm is already set, unless Android removed it ("Force stop" and Samsung's deep sleep do)
        if (text == prefs(ctx).getString("plan", null) && (!p.optBoolean("on") || alarmExists(ctx))) return
        prefs(ctx).edit().putString("plan", text).apply()
        schedule(ctx)
    }

    /** An amount came from the watch while the phone app is closed. */
    fun added(ctx: Context, time: Long) {
        val p = plan(ctx) ?: return
        prefs(ctx).edit().putString("plan", p.put("last", maxOf(p.optLong("last"), time)).toString()).apply()
    }

    private fun alarmIntent(ctx: Context) = PendingIntent.getBroadcast(
        ctx, 0, Intent(ctx, ReminderReceiver::class.java),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
    )

    private fun alarmExists(ctx: Context) = PendingIntent.getBroadcast(
        ctx, 0, Intent(ctx, ReminderReceiver::class.java),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_NO_CREATE
    ) != null

    /** Sets the next alarm, or removes it when reminders are off. Alarms are lost on reboot: BootReceiver calls this. */
    fun schedule(ctx: Context) {
        val am = ctx.getSystemService(AlarmManager::class.java)
        val pi = alarmIntent(ctx)
        am.cancel(pi)
        val p = plan(ctx) ?: return
        if (!p.optBoolean("on")) return
        am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, next(p, System.currentTimeMillis()), pi)
    }

    /** The first reminder time after `now`. */
    fun next(p: JSONObject, now: Long): Long {
        val c = Calendar.getInstance()
        c.timeInMillis = now
        c.set(Calendar.HOUR_OF_DAY, p.optInt("h", 20))
        c.set(Calendar.MINUTE, p.optInt("m", 0))
        c.set(Calendar.SECOND, 0)
        c.set(Calendar.MILLISECOND, 0)
        val weekly = p.optString("freq") == "week"
        if (weekly) c.add(Calendar.DAY_OF_YEAR, (p.optInt("dow", 4) + 1 - c.get(Calendar.DAY_OF_WEEK) + 7) % 7)
        if (c.timeInMillis <= now) c.add(Calendar.DAY_OF_YEAR, if (weekly) 7 else 1)
        return c.timeInMillis
    }

    /** Something was already saved today, or this week (from Sunday) for a weekly reminder. */
    private fun alreadySaved(p: JSONObject, now: Long): Boolean {
        if (!p.optBoolean("skip", true)) return false
        val c = Calendar.getInstance()
        c.timeInMillis = now
        c.set(Calendar.HOUR_OF_DAY, 0)
        c.set(Calendar.MINUTE, 0)
        c.set(Calendar.SECOND, 0)
        c.set(Calendar.MILLISECOND, 0)
        if (p.optString("freq") == "week") c.add(Calendar.DAY_OF_YEAR, 1 - c.get(Calendar.DAY_OF_WEEK))
        return p.optLong("last") >= c.timeInMillis
    }

    fun fire(ctx: Context) {
        val p = plan(ctx)
        if (p != null && p.optBoolean("on") && !alreadySaved(p, System.currentTimeMillis())) show(ctx, p)
        schedule(ctx)
    }

    private fun show(ctx: Context, p: JSONObject) {
        if (Build.VERSION.SDK_INT >= 33 &&
            ctx.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) return
        val nm = ctx.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL, "تذكيرات التوفير", NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "تذكير يومي أو أسبوعي بالتوفير"
            }
        )
        val tap = PendingIntent.getActivity(
            ctx, 1,
            Intent(ctx, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val body = p.optString("body")
        nm.notify(
            NOTIF_ID,
            Notification.Builder(ctx, CHANNEL)
                .setSmallIcon(R.drawable.ic_stat)
                .setContentTitle(p.optString("title", "tajmi3"))
                .setContentText(body)
                .setStyle(Notification.BigTextStyle().bigText(body))
                .setContentIntent(tap)
                .setAutoCancel(true)
                .setCategory(Notification.CATEGORY_REMINDER)
                .build()
        )
    }
}

/** The alarm set by Reminders.schedule. */
class ReminderReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent?) {
        try { Reminders.fire(ctx.applicationContext) } catch (_: Throwable) {}
    }
}
