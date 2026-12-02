package com.tajmi3.app

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/** Brings the progress notification back after the phone restarts or the app is updated. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent?) {
        when (intent?.action) {
            Intent.ACTION_BOOT_COMPLETED,
            Intent.ACTION_MY_PACKAGE_REPLACED -> try {
                LiveNotifier.restore(ctx.applicationContext)
            } catch (_: Throwable) {
            }
        }
    }
}
