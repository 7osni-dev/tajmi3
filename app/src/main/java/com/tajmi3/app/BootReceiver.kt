package com.tajmi3.app

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** Brings the progress notification, the saving reminder and the Home Screen widgets back after the phone restarts or the app is updated. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent?) {
        when (intent?.action) {
            Intent.ACTION_BOOT_COMPLETED,
            Intent.ACTION_MY_PACKAGE_REPLACED -> {
                try { LiveNotifier.restore(ctx.applicationContext) } catch (_: Throwable) {}
                try { TajWidgets.updateAll(ctx.applicationContext) } catch (_: Throwable) {}
                try { Reminders.schedule(ctx.applicationContext) } catch (_: Throwable) {}
            }
            // the clock or the time zone changed: "20:00" is now another moment
            Intent.ACTION_TIME_CHANGED,
            Intent.ACTION_TIMEZONE_CHANGED -> {
                try { Reminders.schedule(ctx.applicationContext) } catch (_: Throwable) {}
            }
        }
    }
}
