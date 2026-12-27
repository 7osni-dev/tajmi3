package com.tajmi3.app

import com.google.android.gms.wearable.DataEvent
import com.google.android.gms.wearable.DataEventBuffer
import com.google.android.gms.wearable.DataMapItem
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService

/** Receives "add amount" requests from the watch app. */
class WearAddService : WearableListenerService() {
    override fun onDataChanged(events: DataEventBuffer) {
        val amounts = ArrayList<Double>()
        var newest = 0L
        for (e in events) {
            val path = e.dataItem.uri.path ?: continue
            if (e.type == DataEvent.TYPE_CHANGED && path.startsWith("/add/")) {
                val m = DataMapItem.fromDataItem(e.dataItem).dataMap
                val amount = m.getDouble("amount")
                if (amount > 0) {
                    // it may arrive much later than it was saved, if the phone was out of reach
                    val now = System.currentTimeMillis()
                    val t = m.getLong("t").let { if (it in 1..now) it else now }
                    PendingAdds.add(this, amount, t)
                    newest = maxOf(newest, t)
                    amounts += amount
                }
                Wearable.getDataClient(this).deleteDataItems(e.dataItem.uri)
            }
        }
        if (amounts.isEmpty()) return
        Reminders.added(applicationContext, newest)
        val app = MainActivity.live
        if (app != null) {
            app.kick()
        } else {
            // The app is closed: the amount waits in the queue until it opens,
            // but the notification and the watch show the new total right away.
            for (a in amounts) {
                LiveNotifier.addLocal(applicationContext, a)
                WatchSync.addLocal(applicationContext, a)
                TajWidgets.addLocal(applicationContext, a)
            }
        }
    }
}
