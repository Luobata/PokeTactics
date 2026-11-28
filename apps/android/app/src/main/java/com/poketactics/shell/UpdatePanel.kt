package com.poketactics.shell

import android.app.Activity
import android.app.AlertDialog
import android.util.Log
import android.util.TypedValue
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import java.io.File

/**
 * 「检查更新」 dialog (docs/73 §10): current vs. latest version, one-tap download with
 * progress, retry on failure, then the system installer. Also offers 「刷新游戏内容」.
 * Opened from the in-game menu (JS bridge), the startup hint, or the hidden settings page.
 */
class UpdatePanel(
    private val activity: Activity,
    private val updater: Updater,
    private val showDialog: (AlertDialog) -> Unit,
    private val onRefresh: () -> Unit,
    private val onInfo: (Updater.Info) -> Unit,
) {
    private var dialog: AlertDialog? = null
    private lateinit var status: TextView
    private lateinit var detail: TextView
    private lateinit var bar: ProgressBar
    private lateinit var action: Button
    private var info: Updater.Info? = null
    private var downloaded: File? = null
    private var state = "idle"

    val isShowing: Boolean get() = dialog?.isShowing == true

    fun show(known: Updater.Info? = null) {
        if (isShowing) return
        val pad = dp(20)
        val column = LinearLayout(activity).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, dp(8))
        }
        column.addView(TextView(activity).apply {
            text = activity.getString(R.string.update_title)
            textSize = 20f
        })
        status = TextView(activity).apply {
            id = R.id.update_status
            textSize = 15f
            setPadding(0, dp(12), 0, dp(4))
        }
        detail = TextView(activity).apply {
            id = R.id.update_detail
            textSize = 12f
            alpha = .72f
        }
        bar = ProgressBar(activity, null, android.R.attr.progressBarStyleHorizontal).apply {
            id = R.id.update_progress
            max = 1000
            visibility = View.GONE
            setPadding(0, dp(10), 0, dp(4))
        }
        action = Button(activity).apply {
            id = R.id.update_action
            setOnClickListener { onAction() }
        }
        column.addView(status)
        column.addView(detail)
        column.addView(bar)
        column.addView(action)
        column.addView(Button(activity).apply {
            id = R.id.update_refresh
            text = activity.getString(R.string.update_refresh)
            setOnClickListener { dismiss(); onRefresh() }
        })
        column.addView(TextView(activity).apply {
            text = activity.getString(R.string.update_refresh_note)
            textSize = 12f
            alpha = .72f
        })
        column.addView(Button(activity).apply {
            id = R.id.update_close
            text = activity.getString(R.string.update_close)
            setOnClickListener { dismiss() }
        })
        val built = AlertDialog.Builder(activity, R.style.Theme_PokeTactics_Dialog).setView(column).create()
        built.setOnDismissListener {
            if (state == "downloading") updater.cancel()
            dialog = null
        }
        dialog = built
        showDialog(built)
        if (known != null) present(known) else check()
    }

    fun dismiss() { dialog?.dismiss() }

    private fun setState(next: String, message: String, button: String?, sub: String = "") {
        state = next
        status.text = message
        detail.text = sub
        action.visibility = if (button == null) View.GONE else View.VISIBLE
        if (button != null) {
            action.text = button
            // Keep keyboard / accessibility focus on the next step (重试 after a failure, 安装 …).
            action.post { action.requestFocus() }
        }
        bar.visibility = if (next == "downloading") View.VISIBLE else View.GONE
        Log.i(TAG, "update panel $next")
    }

    private fun current() = "当前版本 ${BuildConfig.VERSION_NAME}（${BuildConfig.VERSION_CODE}）"

    private fun check(thenDownload: Boolean = false) {
        setState("checking", activity.getString(R.string.update_checking), null, current())
        updater.check { result ->
            if (!isShowing) return@check
            result.fold({ latest ->
                present(latest)
                if (thenDownload && latest.newerThanInstalled()) download()
            }) { error ->
                setState("check_failed", "检查失败：${error.message ?: error}", activity.getString(R.string.update_retry), current())
            }
        }
    }

    private fun present(latest: Updater.Info) {
        info = latest
        onInfo(latest)
        val sub = "${current()}\n最新版本 ${latest.versionName}（${latest.versionCode}）· ${latest.commit} · ${latest.builtAt}"
        if (latest.newerThanInstalled()) {
            setState("available", "有新版本 ${latest.versionName}", activity.getString(R.string.update_download), sub)
        } else {
            setState("latest", activity.getString(R.string.update_latest), activity.getString(R.string.update_check_again), sub)
        }
    }

    private fun onAction() {
        when (state) {
            "check_failed", "latest" -> check()
            "available" -> download()
            // The server may have republished since (new sha256 / version): ask again, then download.
            "download_failed" -> check(thenDownload = true)
            "ready" -> downloaded?.let { updater.install(it) }
        }
    }

    private fun download() {
        val latest = info ?: return check()
        setState("downloading", "正在下载 ${latest.versionName}…", null, current())
        bar.isIndeterminate = true
        updater.download(latest, progress = { read, total ->
            if (!isShowing) return@download
            if (total > 0) {
                bar.isIndeterminate = false
                bar.progress = (read * 1000 / total).toInt()
                status.text = "正在下载 ${latest.versionName}… ${read * 100 / total}%（${mb(read)} / ${mb(total)}）"
            } else status.text = "正在下载 ${latest.versionName}… ${mb(read)}"
        }) { result ->
            result.fold({ file ->
                downloaded = file
                if (isShowing) setState("ready", "下载完成，校验通过", activity.getString(R.string.update_install),
                                        "安装 ${latest.versionName} 会覆盖当前版本，对局进度在服务器上不会丢。")
                updater.install(file)
            }) { error ->
                if (isShowing) setState("download_failed", "下载失败：${error.message ?: error}",
                                        activity.getString(R.string.update_retry), current())
            }
        }
    }

    private fun mb(bytes: Long) = "%.1f MB".format(bytes / 1048576.0)

    private fun dp(value: Int): Int = TypedValue.applyDimension(
        TypedValue.COMPLEX_UNIT_DIP, value.toFloat(), activity.resources.displayMetrics).toInt()

    companion object { private const val TAG = "PokeTacticsShell" }
}
