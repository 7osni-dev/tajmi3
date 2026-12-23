package com.tajmi3.app

import android.app.Activity
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.core.content.FileProvider
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/**
 * In-app update, two kinds:
 *  - quick (usual): only the app's page (index.html, which is almost the whole app) is replaced. We download
 *    tajmi3-web.html, check its SHA-256 against tajmi3-web.json, keep it in files/web/, and the app reloads
 *    from there. No APK, no installer. Only when the page needs newer native code (its "api" is higher than
 *    NATIVE_API) does the app fall back to the full update below.
 *  - full: every GitHub build publishes tajmi3-android.json ({"code": <versionCode>}) next to tajmi3.apk
 * on the "latest" release. If its code is higher than ours, the page offers the update; we download the APK
 * and hand it to Android's installer (same signing key, so it installs over the old one and keeps the data).
 */
class Updater(private val act: Activity, private val js: (String) -> Unit) {

    @Volatile private var busy = false

    fun myCode(): Long = try {
        act.packageManager.getPackageInfo(act.packageName, 0).longVersionCode
    } catch (e: Exception) {
        0
    }

    /** Result goes to window.onUpdateInfo({ok, has, code, cur, web: {v, api, sha256}}). */
    fun check() {
        if (BuildConfig.PLAY) return // Google Play build: Play does the updates
        thread(isDaemon = true) {
            val res = JSONObject().put("cur", myCode())
            try {
                val j = JSONObject(get(INFO_URL))
                val code = j.optLong("code")
                res.put("ok", true).put("code", code).put("has", code > myCode())
                try { res.put("web", JSONObject(get(WEB_INFO_URL))) } catch (e: Exception) {}
            } catch (e: Exception) {
                res.put("ok", false)
            }
            js("window.onUpdateInfo&&window.onUpdateInfo($res)")
        }
    }

    /** Download the new APK (progress → window.onUpdateProgress(pct), -1 = failed) and open the installer. */
    fun install() {
        if (busy || BuildConfig.PLAY) return
        if (!act.packageManager.canRequestPackageInstalls()) {
            // Android asks once: "allow tajmi3 to install apps". The page tells the user to press update again.
            js("window.onUpdateProgress&&window.onUpdateProgress(-2)")
            act.runOnUiThread {
                try {
                    act.startActivity(
                        Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + act.packageName))
                    )
                } catch (e: Exception) {
                }
            }
            return
        }
        busy = true
        thread(isDaemon = true) {
            try {
                val dir = File(act.cacheDir, "update").apply { mkdirs() }
                dir.listFiles()?.forEach { it.delete() }
                val f = File(dir, "tajmi3.apk")
                val c = open(APK_URL)
                val total = c.contentLengthLong
                var done = 0L
                var last = -1
                c.inputStream.use { ins ->
                    f.outputStream().use { out ->
                        val buf = ByteArray(64 * 1024)
                        while (true) {
                            val n = ins.read(buf)
                            if (n < 0) break
                            out.write(buf, 0, n)
                            done += n
                            if (total > 0) {
                                val pct = (done * 100 / total).toInt()
                                if (pct != last) {
                                    last = pct
                                    js("window.onUpdateProgress&&window.onUpdateProgress($pct)")
                                }
                            }
                        }
                    }
                }
                if (total > 0 && done != total) throw IllegalStateException("short download")
                val uri = FileProvider.getUriForFile(act, "com.tajmi3.app.files", f)
                act.runOnUiThread {
                    act.startActivity(
                        Intent(Intent.ACTION_VIEW)
                            .setDataAndType(uri, "application/vnd.android.package-archive")
                            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
                    )
                }
                js("window.onUpdateProgress&&window.onUpdateProgress(100)")
            } catch (e: Exception) {
                js("window.onUpdateProgress&&window.onUpdateProgress(-1)")
            } finally {
                busy = false
            }
        }
    }

    /** Quick update: download the new page into files/web/. Calls window.onWebReady(v), 0 = failed. */
    fun webDownload() {
        if (BuildConfig.PLAY) return
        thread(isDaemon = true) {
            var v = 0L
            try {
                val info = JSONObject(get(WEB_INFO_URL))
                if (info.optInt("api") > NATIVE_API) throw IllegalStateException("needs app update")
                val html = open(WEB_URL).inputStream.use { it.readBytes() }
                val sum = java.security.MessageDigest.getInstance("SHA-256").digest(html)
                    .joinToString("") { "%02x".format(it) }
                if (!sum.equals(info.optString("sha256"), true)) throw IllegalStateException("bad checksum")
                val dir = webDir(act).apply { mkdirs() }
                File(dir, "index.html.tmp").writeBytes(html)
                File(dir, "index.html.tmp").renameTo(File(dir, "index.html"))
                File(dir, "web.json").writeText(info.toString())
                v = info.optLong("v")
            } catch (e: Exception) {
                v = 0
            }
            js("window.onWebReady&&window.onWebReady($v)")
        }
    }

    private fun open(u: String): HttpURLConnection {
        var url = URL(u)
        // follow GitHub's redirect to the file host ourselves (https → https only)
        repeat(6) {
            val c = url.openConnection() as HttpURLConnection
            c.instanceFollowRedirects = false
            c.connectTimeout = 15000
            c.readTimeout = 30000
            c.setRequestProperty("User-Agent", "tajmi3-app")
            val code = c.responseCode
            if (code in 300..399) {
                val loc = c.getHeaderField("Location") ?: throw IllegalStateException("no location")
                c.disconnect()
                url = URL(url, loc)
                if (url.protocol != "https") throw IllegalStateException("not https")
            } else if (code == 200) {
                return c
            } else {
                c.disconnect()
                throw IllegalStateException("http $code")
            }
        }
        throw IllegalStateException("too many redirects")
    }

    private fun get(u: String): String {
        val c = open(u)
        return c.inputStream.use { it.readBytes().toString(Charsets.UTF_8) }
    }

    companion object {
        /** Version of the native bridge (TajmiAndroid functions). Raise it together with NEED_API in index.html. */
        const val NATIVE_API = 2
        private const val BASE = "https://github.com/7osni-dev/tajmi3/releases/latest/download/"
        const val INFO_URL = BASE + "tajmi3-android.json"
        const val APK_URL = BASE + "tajmi3.apk"
        const val WEB_INFO_URL = BASE + "tajmi3-web.json"
        const val WEB_URL = BASE + "tajmi3-web.html"

        fun webDir(ctx: android.content.Context) = File(ctx.filesDir, "web")

        private val VRE = Regex("const WEB_V=(\\d+);")

        /** Page to open: the downloaded one if it is newer than the one inside the APK and fits this app. */
        fun startPath(ctx: android.content.Context): String {
            if (BuildConfig.PLAY) return "/assets/index.html" // Play build always runs its own page
            try {
                val dir = webDir(ctx)
                val f = File(dir, "index.html")
                if (!f.exists()) return "/assets/index.html"
                val info = JSONObject(File(dir, "web.json").readText())
                val bundled = ctx.assets.open("index.html").use { it.readBytes().toString(Charsets.UTF_8) }
                val bv = VRE.find(bundled)?.groupValues?.get(1)?.toLongOrNull() ?: 0L
                if (info.optLong("v") > bv && info.optInt("api") <= NATIVE_API) return "/web/index.html"
                // the APK has a newer page (it was updated by a full install): drop the old download
                dir.listFiles()?.forEach { it.delete() }
            } catch (e: Exception) {
            }
            return "/assets/index.html"
        }
    }
}
