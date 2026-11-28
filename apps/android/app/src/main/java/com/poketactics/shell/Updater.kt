package com.poketactics.shell

import android.app.Activity
import android.content.Intent
import android.content.pm.PackageInfo
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.util.Log
import androidx.core.content.FileProvider
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.concurrent.Executors

/**
 * In-app update (docs/73 §10): the preview server that hosts the game also hosts the APK.
 *
 *   <origin of the game address>/app/PokeTactics.json   version, sha256, signing certificate
 *   <origin of the game address>/app/PokeTactics.apk    the APK itself
 *
 * check() compares versionCode with the running build; download() streams the APK into
 * cache/updates with progress, then refuses it unless its sha256 matches the JSON, its
 * package is ours, its versionCode is higher and it is signed with the same certificate
 * as the installed App (otherwise Android could not install it over this one anyway).
 * install() hands it to the system installer through a FileProvider URI; the first time,
 * Android asks to allow installs from this App (REQUEST_INSTALL_PACKAGES) and we resume
 * after the user comes back from that settings page.
 */
class Updater(private val activity: Activity, private val prefs: ShellPrefs) {
    data class Info(
        val versionName: String,
        val versionCode: Int,
        val commit: String,
        val builtAt: String,
        val sha256: String,
        val certSha256: String,
        val apkUrl: String,
    ) {
        fun newerThanInstalled(): Boolean = versionCode > BuildConfig.VERSION_CODE
    }

    private val worker = Executors.newSingleThreadExecutor()
    private val ui = Handler(Looper.getMainLooper())
    @Volatile private var cancelled = false
    private var pendingInstall: File? = null

    /** "https://host:port" of the configured game address; the update files live next to /play. */
    private fun base(): String? {
        val uri = Uri.parse(prefs.url)
        val scheme = uri.scheme ?: return null
        val host = uri.host ?: return null
        return if (uri.port == -1) "$scheme://$host" else "$scheme://$host:${uri.port}"
    }

    fun check(done: (Result<Info>) -> Unit) {
        val base = base() ?: return done(Result.failure(IOException("游戏地址无效：${prefs.url}")))
        worker.execute {
            val result = runCatching {
                val json = JSONObject(fetchText("$base/app/PokeTactics.json"))
                Info(
                    versionName = json.getString("versionName"),
                    versionCode = json.getInt("versionCode"),
                    commit = json.optString("commit"),
                    builtAt = json.optString("builtAt"),
                    sha256 = json.optString("sha256").lowercase(),
                    certSha256 = json.optString("certSha256").lowercase(),
                    apkUrl = "$base/app/PokeTactics.apk",
                )
            }
            result.exceptionOrNull()?.let { Log.w(TAG, "update check failed: $it") }
            result.getOrNull()?.let { Log.i(TAG, "update check: installed ${BuildConfig.VERSION_CODE}, server ${it.versionCode} (${it.versionName})") }
            ui.post { done(result) }
        }
    }

    fun cancel() { cancelled = true }

    /** Streams the APK; [progress] gets (bytes, total or -1) on the main thread. */
    fun download(info: Info, progress: (Long, Long) -> Unit, done: (Result<File>) -> Unit) {
        cancelled = false
        worker.execute {
            val result = runCatching {
                val dir = File(activity.cacheDir, "updates").apply { mkdirs() }
                dir.listFiles()?.forEach { it.delete() }  // only the newest download is kept
                val target = File(dir, "PokeTactics-${info.versionCode}.apk")
                val digest = MessageDigest.getInstance("SHA-256")
                val connection = open(info.apkUrl)
                try {
                    if (connection.responseCode != 200) throw IOException("下载失败：HTTP ${connection.responseCode}")
                    val total = connection.contentLengthLong
                    var read = 0L
                    var lastTick = 0L
                    connection.inputStream.use { input ->
                        target.outputStream().use { output ->
                            val buffer = ByteArray(64 * 1024)
                            while (true) {
                                if (cancelled) throw IOException("已取消")
                                val n = input.read(buffer)
                                if (n < 0) break
                                output.write(buffer, 0, n)
                                digest.update(buffer, 0, n)
                                read += n
                                val now = System.currentTimeMillis()
                                if (now - lastTick > 100) {
                                    lastTick = now
                                    val r = read
                                    ui.post { progress(r, total) }
                                }
                            }
                        }
                    }
                    ui.post { progress(read, total) }
                    if (total > 0 && read != total) throw IOException("下载不完整（$read / $total 字节）")
                } finally {
                    connection.disconnect()
                }
                val sha = digest.digest().joinToString("") { "%02x".format(it) }
                if (info.sha256.isNotEmpty() && sha != info.sha256) {
                    target.delete()
                    throw IOException("校验失败：文件哈希与服务器记录不一致，请重试")
                }
                verifyPackage(target, info)
                Log.i(TAG, "update downloaded ${target.name} ${target.length()} bytes sha256=$sha")
                target
            }
            result.exceptionOrNull()?.let { Log.w(TAG, "update download failed: $it") }
            ui.post { done(result) }
        }
    }

    /** Same package, higher versionCode, same signing certificate as the running App. */
    private fun verifyPackage(apk: File, info: Info) {
        val pm = activity.packageManager
        val archive = archiveInfo(pm, apk.path) ?: throw IOException("下载的文件不是有效的安装包")
        if (archive.packageName != activity.packageName) throw IOException("安装包不是 PokeTactics（${archive.packageName}）")
        @Suppress("DEPRECATION")
        val code = if (Build.VERSION.SDK_INT >= 28) archive.longVersionCode else archive.versionCode.toLong()
        if (code <= BuildConfig.VERSION_CODE) throw IOException("安装包版本 $code 不比当前 ${BuildConfig.VERSION_CODE} 新")
        val installed = signerDigests(installedInfo(pm))
        val incoming = signerDigests(archive)
        if (installed.isEmpty() || incoming != installed) {
            throw IOException("安装包签名与已装 App 不同，系统无法覆盖安装（需要先卸载旧版）")
        }
        if (info.certSha256.isNotEmpty() && info.certSha256 !in incoming) {
            throw IOException("安装包签名与服务器记录不一致")
        }
    }

    fun install(apk: File) {
        val pm = activity.packageManager
        if (Build.VERSION.SDK_INT >= 26 && !pm.canRequestPackageInstalls()) {
            pendingInstall = apk
            Log.i(TAG, "update install: asking to allow installs from this App")
            activity.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                Uri.parse("package:${activity.packageName}")))
            return
        }
        pendingInstall = null
        val uri = FileProvider.getUriForFile(activity, "${activity.packageName}.updates", apk)
        Log.i(TAG, "update install: system installer for ${apk.name}")
        activity.startActivity(Intent(Intent.ACTION_VIEW)
            .setDataAndType(uri, APK_MIME)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    /** After the "install unknown apps" settings page: continue if the user allowed it. */
    fun resumePendingInstall(): Boolean {
        val apk = pendingInstall ?: return false
        if (Build.VERSION.SDK_INT >= 26 && !activity.packageManager.canRequestPackageInstalls()) {
            Log.i(TAG, "update install: still not allowed")
            pendingInstall = null
            return false
        }
        install(apk)
        return true
    }

    // ------------------------------------------------------------------ helpers
    private fun open(url: String): HttpURLConnection =
        (URL(url).openConnection() as HttpURLConnection).apply {
            connectTimeout = 10_000
            readTimeout = 30_000
            useCaches = false
            setRequestProperty("Cache-Control", "no-cache")
        }

    private fun fetchText(url: String): String {
        val connection = open(url)
        try {
            if (connection.responseCode == 404) throw IOException("服务器上还没有发布安装包（/app）")
            if (connection.responseCode != 200) throw IOException("HTTP ${connection.responseCode}")
            return connection.inputStream.bufferedReader().use { it.readText() }
        } finally {
            connection.disconnect()
        }
    }

    @Suppress("DEPRECATION")
    private fun installedInfo(pm: PackageManager): PackageInfo =
        if (Build.VERSION.SDK_INT >= 28) pm.getPackageInfo(activity.packageName, PackageManager.GET_SIGNING_CERTIFICATES)
        else pm.getPackageInfo(activity.packageName, PackageManager.GET_SIGNATURES)

    @Suppress("DEPRECATION")
    private fun archiveInfo(pm: PackageManager, path: String): PackageInfo? =
        if (Build.VERSION.SDK_INT >= 28) pm.getPackageArchiveInfo(path, PackageManager.GET_SIGNING_CERTIFICATES)
        else pm.getPackageArchiveInfo(path, PackageManager.GET_SIGNATURES)

    @Suppress("DEPRECATION")
    private fun signerDigests(info: PackageInfo): Set<String> {
        val signatures = if (Build.VERSION.SDK_INT >= 28) {
            val signing = info.signingInfo ?: return emptySet()
            if (signing.hasMultipleSigners()) signing.apkContentsSigners else signing.signingCertificateHistory
        } else info.signatures
        return signatures.orEmpty().map { sig ->
            MessageDigest.getInstance("SHA-256").digest(sig.toByteArray()).joinToString("") { "%02x".format(it) }
        }.toSet()
    }

    companion object {
        private const val TAG = "PokeTacticsShell"
        const val APK_MIME = "application/vnd.android.package-archive"
    }
}
