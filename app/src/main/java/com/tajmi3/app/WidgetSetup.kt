package com.tajmi3.app

import android.app.Activity
import android.app.AlertDialog
import android.appwidget.AppWidgetManager
import android.content.Intent
import android.content.res.Configuration
import android.os.Bundle

/**
 * Opens when a widget is added (and from "Settings" on the widget later): pick the page it shows, then its look.
 * Same choices as the Windows widgets, in two short lists.
 */
class WidgetSetup : Activity() {

    private var id = AppWidgetManager.INVALID_APPWIDGET_ID

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        id = intent?.extras?.getInt(AppWidgetManager.EXTRA_APPWIDGET_ID, AppWidgetManager.INVALID_APPWIDGET_ID)
            ?: AppWidgetManager.INVALID_APPWIDGET_ID
        if (id == AppWidgetManager.INVALID_APPWIDGET_ID) { finish(); return }
        // leaving the setup still keeps the widget, with the open page and the automatic look
        setResult(RESULT_OK, Intent().putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, id))
        askPage()
    }

    private fun theme(): Int {
        val night = (resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES
        return if (night) android.R.style.Theme_DeviceDefault_Dialog_Alert else android.R.style.Theme_DeviceDefault_Light_Dialog_Alert
    }

    private fun askPage() {
        val pages = TajWidgets.pages(this)
        if (pages.isEmpty()) { askLook(); return }
        val ids = listOf("cur") + pages.map { it.first }
        val names = (listOf("الصفحة المفتوحة في التطبيق") + pages.map { it.second }).toTypedArray()
        val now = ids.indexOf(TajWidgets.pageOf(this, id)).coerceAtLeast(0)
        AlertDialog.Builder(this, theme())
            .setTitle("ماذا يعرض الويدجت؟")
            .setSingleChoiceItems(names, now) { d, which ->
                TajWidgets.setPage(this, id, ids[which])
                d.dismiss()
                askLook()
            }
            .setOnCancelListener { done() }
            .show()
    }

    private fun askLook() {
        val looks = listOf("page", "dark", "light", "clear")
        val names = arrayOf("تلقائي (حسب ألوان الصفحة)", "غامق", "فاتح", "شفاف")
        val now = looks.indexOf(TajWidgets.lookOf(this, id)).coerceAtLeast(0)
        AlertDialog.Builder(this, theme())
            .setTitle("مظهر الويدجت")
            .setSingleChoiceItems(names, now) { d, which ->
                TajWidgets.setLook(this, id, looks[which])
                d.dismiss()
                done()
            }
            .setOnCancelListener { done() }
            .show()
    }

    private fun done() {
        val mgr = AppWidgetManager.getInstance(this)
        val cls = mgr.getAppWidgetInfo(id)?.provider?.className
        val style = TajWidgets.KINDS.firstOrNull { it.first.name == cls }?.second ?: "card"
        TajWidgets.update(this, mgr, id, style)
        finish()
    }
}
