package com.tajmi3.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.MediaStore
import android.window.OnBackInvokedDispatcher
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.webkit.JavascriptInterface
import android.webkit.JsPromptResult
import android.webkit.JsResult
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.FrameLayout
import androidx.credentials.ClearCredentialStateRequest
import androidx.credentials.CredentialManager
import androidx.credentials.CredentialManagerCallback
import androidx.credentials.CustomCredential
import androidx.credentials.GetCredentialRequest
import androidx.credentials.GetCredentialResponse
import androidx.credentials.exceptions.ClearCredentialException
import androidx.credentials.exceptions.GetCredentialCancellationException
import androidx.credentials.exceptions.GetCredentialException
import androidx.core.content.FileProvider
import androidx.webkit.WebViewAssetLoader
import com.google.android.libraries.identity.googleid.GetSignInWithGoogleOption
import com.google.android.libraries.identity.googleid.GoogleIdTokenCredential
import org.json.JSONObject

class MainActivity : Activity() {

    private lateinit var root: FrameLayout
    private lateinit var web: WebView
    private var fileCallback: ValueCallback<Array<Uri>>? = null
    private var camUri: Uri? = null
    private var backupText: String? = null
    private var askedFromPage = false
    private val peer by lazy { PeerSync(applicationContext) { n -> js("window.onPeers&&window.onPeers($n)") } }
    private val updater by lazy { Updater(this) { c -> js(c) } }

    private val bgDark = Color.parseColor("#0F1115")
    private val bgLight = Color.parseColor("#ECEEF2")

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        live = this

        window.setDecorFitsSystemWindows(false)

        root = FrameLayout(this)
        root.setBackgroundColor(bgDark)

        web = WebView(this)
        web.setBackgroundColor(bgDark)
        root.addView(
            web,
            FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        )
        setContentView(root)

        // keep the page clear of the status bar, navigation bar and keyboard
        root.setOnApplyWindowInsetsListener { v, insets ->
            val i = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime())
            v.setPadding(i.left, i.top, i.right, i.bottom)
            WindowInsets.CONSUMED
        }

        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.settings.allowFileAccess = false
        web.addJavascriptInterface(Bridge(), "TajmiAndroid")

        val loader = WebViewAssetLoader.Builder()
            .addPathHandler("/assets/", WebViewAssetLoader.AssetsPathHandler(this))
            // quick in-app updates of the page are kept here (Updater.webDownload)
            .addPathHandler("/web/", WebViewAssetLoader.InternalStoragePathHandler(this, Updater.webDir(this).apply { mkdirs() }))
            .build()

        web.webViewClient = object : WebViewClient() {
            override fun shouldInterceptRequest(view: WebView?, request: WebResourceRequest?): WebResourceResponse? {
                return request?.let { loader.shouldInterceptRequest(it.url) }
            }

            // product links open in the phone's browser
            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val uri = request?.url ?: return false
                // only the app's own page may open here: every page in this WebView can call TajmiAndroid
                if (isOwnPage(uri)) return false
                if (uri.scheme?.lowercase() !in OUTSIDE) return true
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, uri))
                } catch (e: Exception) {
                }
                return true
            }
        }

        web.webChromeClient = object : WebChromeClient() {

            override fun onJsAlert(view: WebView?, url: String?, message: String?, result: JsResult?): Boolean {
                AlertDialog.Builder(this@MainActivity)
                    .setMessage(message)
                    .setPositiveButton("موافق") { _, _ -> result?.confirm() }
                    .setOnCancelListener { result?.cancel() }
                    .show()
                return true
            }

            override fun onJsConfirm(view: WebView?, url: String?, message: String?, result: JsResult?): Boolean {
                AlertDialog.Builder(this@MainActivity)
                    .setMessage(message)
                    .setPositiveButton("موافق") { _, _ -> result?.confirm() }
                    .setNegativeButton("إلغاء") { _, _ -> result?.cancel() }
                    .setOnCancelListener { result?.cancel() }
                    .show()
                return true
            }

            override fun onJsPrompt(
                view: WebView?, url: String?, message: String?,
                defaultValue: String?, result: JsPromptResult?
            ): Boolean {
                val input = EditText(this@MainActivity)
                input.setText(defaultValue ?: "")
                AlertDialog.Builder(this@MainActivity)
                    .setMessage(message)
                    .setView(input)
                    .setPositiveButton("موافق") { _, _ -> result?.confirm(input.text.toString()) }
                    .setNegativeButton("إلغاء") { _, _ -> result?.cancel() }
                    .setOnCancelListener { result?.cancel() }
                    .show()
                return true
            }

            // choosing images from the phone
            override fun onShowFileChooser(
                webView: WebView?,
                filePathCallback: ValueCallback<Array<Uri>>?,
                fileChooserParams: FileChooserParams?
            ): Boolean {
                fileCallback?.onReceiveValue(null)
                fileCallback = filePathCallback
                // "كاميرا" buttons: open the camera directly instead of the gallery
                if (fileChooserParams?.isCaptureEnabled == true && openCamera()) return true
                return try {
                    startActivityForResult(fileChooserParams!!.createIntent(), REQ_FILE)
                    true
                } catch (e: Exception) {
                    fileCallback = null
                    false
                }
            }
        }

        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQ_NOTIF)
        }

        // Back closes the open sheet / photo / tab first, and only then leaves the app
        if (Build.VERSION.SDK_INT >= 33) {
            onBackInvokedDispatcher.registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT) { handleBack() }
        }

        web.loadUrl("https://appassets.androidplatform.net" + Updater.startPath(this))
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() = handleBack()

    private fun handleBack() {
        web.evaluateJavascript("(window.onBack&&window.onBack())?1:0") { r ->
            if (r != "1") moveTaskToBack(true)
        }
    }

    private fun openCamera(): Boolean {
        return try {
            val dir = java.io.File(cacheDir, "cam").apply { mkdirs() }
            val old = System.currentTimeMillis() - 86_400_000L
            dir.listFiles()?.forEach { if (it.lastModified() < old) it.delete() }
            val f = java.io.File(dir, "photo_" + System.currentTimeMillis() + ".jpg")
            val uri = FileProvider.getUriForFile(this, "com.tajmi3.app.files", f)
            val i = Intent(MediaStore.ACTION_IMAGE_CAPTURE)
                .putExtra(MediaStore.EXTRA_OUTPUT, uri)
                .addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_READ_URI_PERMISSION)
            startActivityForResult(i, REQ_CAM)
            camUri = uri
            true
        } catch (e: Exception) {
            camUri = null
            false
        }
    }

    override fun onResume() {
        super.onResume()
        // permission may have been changed in Settings: let the page refresh
        js("window.onAppResume&&window.onAppResume()")
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode == REQ_FILE) {
            fileCallback?.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(resultCode, data))
            fileCallback = null
        } else if (requestCode == REQ_CAM) {
            val u = camUri
            camUri = null
            fileCallback?.onReceiveValue(if (resultCode == RESULT_OK && u != null) arrayOf(u) else null)
            fileCallback = null
        } else if (requestCode == REQ_SAVE) {
            val text = backupText
            backupText = null
            val uri = data?.data
            if (resultCode == RESULT_OK && uri != null && text != null) {
                Thread {
                    val ok = try {
                        contentResolver.openOutputStream(uri, "wt")?.use {
                            it.write(text.toByteArray(Charsets.UTF_8))
                            true
                        } ?: false
                    } catch (e: Exception) {
                        false
                    }
                    js("window.onBackupSaved&&window.onBackupSaved($ok)")
                }.start()
            } else {
                js("window.onBackupSaved&&window.onBackupSaved(null)")
            }
        } else {
            @Suppress("DEPRECATION")
            super.onActivityResult(requestCode, resultCode, data)
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQ_NOTIF) {
            val denied = grantResults.isEmpty() || grantResults[0] != PackageManager.PERMISSION_GRANTED
            // Android stops showing the question after two "no"s: send the user to Settings instead
            if (denied && askedFromPage && Build.VERSION.SDK_INT >= 33 &&
                !shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS)
            ) {
                try {
                    startActivity(
                        Intent(android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                            .putExtra(android.provider.Settings.EXTRA_APP_PACKAGE, packageName)
                    )
                } catch (e: Exception) {
                }
            }
            askedFromPage = false
            LiveNotifier.showLast(applicationContext)
            js("window.onAppResume&&window.onAppResume()")
        }
    }

    /** Called when the watch sent a new amount while the app is open. */
    fun kick() = js("window.pullWatch&&window.pullWatch()")

    override fun onDestroy() {
        try { peer.stop() } catch (e: Exception) {}
        if (live === this) live = null
        super.onDestroy()
    }

    private fun js(code: String) = runOnUiThread { web.evaluateJavascript(code, null) }

    private fun googleSignIn(webClientId: String) {
        val request = GetCredentialRequest.Builder()
            .addCredentialOption(GetSignInWithGoogleOption.Builder(webClientId).build())
            .build()
        CredentialManager.create(this).getCredentialAsync(
            this, request, null, mainExecutor,
            object : CredentialManagerCallback<GetCredentialResponse, GetCredentialException> {
                override fun onResult(result: GetCredentialResponse) {
                    val c = result.credential
                    if (c is CustomCredential &&
                        c.type == GoogleIdTokenCredential.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL
                    ) {
                        val token = GoogleIdTokenCredential.createFrom(c.data).idToken
                        js("window.onGoogleToken(" + JSONObject.quote(token) + ")")
                    } else {
                        js("window.onGoogleError('unsupported')")
                    }
                }

                override fun onError(e: GetCredentialException) {
                    val why = if (e is GetCredentialCancellationException) "cancel" else (e.message ?: "error")
                    js("window.onGoogleError(" + JSONObject.quote(why) + ")")
                }
            }
        )
    }

    private fun applyTheme(dark: Boolean) {
        val c = if (dark) bgDark else bgLight
        root.setBackgroundColor(c)
        web.setBackgroundColor(c)
        val mask = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS or
                WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS
        window.insetsController?.setSystemBarsAppearance(if (dark) 0 else mask, mask)
    }

    /** Called from index.html */
    inner class Bridge {
        @JavascriptInterface
        fun update(saved: Double, target: Double, cur: String, name: String) {
            LiveNotifier.update(applicationContext, saved, target, cur, name)
        }

        @JavascriptInterface
        fun watch(saved: Double, target: Double, cur: String, name: String, quick: String) {
            WatchSync.send(applicationContext, saved, target, cur, name, quick)
        }

        /** Net amount saved this week, for the watch. Sent along with the next watch() call. */
        @JavascriptInterface
        fun week(net: Double, start: Double) = WatchSync.setWeek(applicationContext, net, start.toLong())

        /** The daily or weekly saving reminder (Reminders.kt). */
        @JavascriptInterface
        fun setReminder(json: String) = Reminders.set(applicationContext, json)

        /** Everything the Home Screen widgets show (dState() in index.html). */
        @JavascriptInterface
        fun widgetState(json: String) = TajWidgets.saveState(applicationContext, json)

        /** Asks the launcher to add a widget of this style to the Home Screen. */
        @JavascriptInterface
        fun pinWidget(style: String): Boolean = TajWidgets.pin(this@MainActivity, style)

        @JavascriptInterface
        fun widgetCount(): Int = TajWidgets.count(applicationContext)

        @JavascriptInterface
        fun pending(): String = PendingAdds.take(applicationContext)

        /** The same queue with the time each amount was saved on the watch. */
        @JavascriptInterface
        fun pendingT(): String = PendingAdds.takeTimed(applicationContext)

        @JavascriptInterface
        fun signIn(webClientId: String) {
            runOnUiThread { googleSignIn(webClientId) }
        }

        @JavascriptInterface
        fun signOut() {
            runOnUiThread {
                CredentialManager.create(this@MainActivity).clearCredentialStateAsync(
                    ClearCredentialStateRequest(), null, mainExecutor,
                    object : CredentialManagerCallback<Void?, ClearCredentialException> {
                        override fun onResult(result: Void?) {}
                        override fun onError(e: ClearCredentialException) {}
                    }
                )
            }
        }

        @JavascriptInterface
        fun notif(on: Boolean) {
            LiveNotifier.setEnabled(applicationContext, on)
        }

        @JavascriptInterface
        fun openNotifSettings() {
            runOnUiThread {
                startActivity(
                    Intent(android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                        .putExtra(android.provider.Settings.EXTRA_APP_PACKAGE, packageName)
                )
            }
        }

        @JavascriptInterface
        fun openLiveSettings() {
            runOnUiThread {
                try {
                    startActivity(
                        Intent("android.settings.APP_NOTIFICATION_PROMOTION_SETTINGS")
                            .putExtra(android.provider.Settings.EXTRA_APP_PACKAGE, packageName)
                    )
                } catch (e: Exception) {
                    openNotifSettings()
                }
            }
        }

        /** Saves the backup as a file the user picks (Downloads, Drive, ...). */
        @JavascriptInterface
        fun saveBackup(fileName: String, text: String) {
            runOnUiThread {
                backupText = text
                val i = Intent(Intent.ACTION_CREATE_DOCUMENT)
                    .addCategory(Intent.CATEGORY_OPENABLE)
                    .setType("application/json")
                    .putExtra(Intent.EXTRA_TITLE, fileName)
                try {
                    startActivityForResult(i, REQ_SAVE)
                } catch (e: Exception) {
                    backupText = null
                    js("window.onBackupSaved&&window.onBackupSaved(false)")
                }
            }
        }

        @JavascriptInterface
        fun notifAllowed(): Boolean =
            getSystemService(android.app.NotificationManager::class.java).areNotificationsEnabled()

        @JavascriptInterface
        fun askNotif() {
            runOnUiThread {
                if (Build.VERSION.SDK_INT >= 33 &&
                    checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
                ) {
                    askedFromPage = true
                    requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQ_NOTIF)
                } else {
                    openNotifSettings()
                }
            }
        }

        @JavascriptInterface
        fun version(): String = try {
            packageManager.getPackageInfo(packageName, 0).versionName ?: ""
        } catch (e: Exception) {
            ""
        }

        // ---- in-app update ----
        /** true in the Google Play build: the page hides its update screens, Play updates the app. */
        @JavascriptInterface
        fun fromStore(): Boolean = BuildConfig.PLAY

        @JavascriptInterface
        fun updateCheck() = updater.check()

        @JavascriptInterface
        fun updateInstall() = updater.install()

        @JavascriptInterface
        fun nativeApi(): Int = Updater.NATIVE_API

        @JavascriptInterface
        fun webDownload() = updater.webDownload()

        /** Restart the page on the newly downloaded version. */
        @JavascriptInterface
        fun webApply() {
            runOnUiThread { web.loadUrl("https://appassets.androidplatform.net" + Updater.startPath(this@MainActivity)) }
        }

        // ---- device-to-device sync (server down) ----
        @JavascriptInterface
        fun peerStart(tag: String, blob: String) = peer.start(tag, blob)

        @JavascriptInterface
        fun peerSet(blob: String) = peer.set(blob)

        @JavascriptInterface
        fun peerStop() = peer.stop()

        @JavascriptInterface
        fun peerScan() = peer.scan()

        @JavascriptInterface
        fun peerTake(): String = peer.take()

        /** Logo style from Settings: gold, dark or light launcher icon (the page colour style uses gold). */
        @JavascriptInterface
        fun setIcon(style: String) {
            val want = if (style == "dark" || style == "light") style else "gold"
            val pm = packageManager
            for (s in listOf("gold", "dark", "light")) {
                val c = android.content.ComponentName(packageName, "com.tajmi3.app.Launcher" + s.replaceFirstChar { it.uppercase() })
                val state = if (s == want) android.content.pm.PackageManager.COMPONENT_ENABLED_STATE_ENABLED
                    else android.content.pm.PackageManager.COMPONENT_ENABLED_STATE_DISABLED
                if (pm.getComponentEnabledSetting(c) != state) pm.setComponentEnabledSetting(c, state, android.content.pm.PackageManager.DONT_KILL_APP)
            }
        }

        @JavascriptInterface
        fun theme(dark: Boolean) {
            runOnUiThread { applyTheme(dark) }
        }
    }

    companion object {
        /** The pages served by the asset loader: the one inside the APK and the quick-update copy. */
        fun isOwnPage(u: Uri) = u.scheme == "https" && u.host == "appassets.androidplatform.net" && u.port == -1 &&
            (u.path == "/assets/index.html" || u.path == "/web/index.html")

        /** Links that may leave the app for the browser, phone or mail app. */
        private val OUTSIDE = setOf("http", "https", "tel", "mailto")

        private const val REQ_FILE = 11
        private const val REQ_NOTIF = 12
        private const val REQ_CAM = 13
        private const val REQ_SAVE = 14

        @Volatile
        var live: MainActivity? = null
    }
}
