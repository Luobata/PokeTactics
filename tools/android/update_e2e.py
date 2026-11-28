#!/usr/bin/env python3
"""Real-phone check of the shell App's in-app update (docs/73 §10) over adb.

Version A (an older build that already has the feature) is installed with adb; version
B (newer) is served by a private test server this script starts — never by the
always-on preview, so phones using the preview are not offered a test build. The phone
reaches the test server through DevTools port forwarding on the App's WebView
(--tether-port, docs/74 §8). Then, like a player:

1. Startup: the quiet check shows the 「有新版本」 banner without a dialog.
2. /play 「≡ 菜单」→「App」→「检查更新」 (real finger taps): the panel shows current vs latest.
3. 「下载并安装」 with a wrong sha256 on the server first: the download is refused,
   the button becomes 「重试」; the server record is fixed and 重试 succeeds.
4. First install from this App: Android's "install unknown apps" page opens; the
   permission is granted (appops, as the cloud phone cannot toggle switches by
   uiautomator) and back resumes the install; the system installer's 「更新」 is pressed.
5. The installed versionCode becomes B's; the App relaunches with its saved address and
   the page reports B.
6. 「刷新游戏内容」 from the menu reloads the page and keeps the same save slot.

  python3 tools/android/update_e2e.py --serial <adb-serial> --old-apk A.apk --app-dir <dir with B's apk+json>

Evidence (screenshots, logcat, summary.json) goes to reports/evidence/app-update-<time>/.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import shell_e2e  # noqa: E402
from shell_e2e import ShellRun, E2EFailure, Page, PKG, ACTIVITY  # noqa: E402

SLOT_KEY = "poketactics.play.arena.slot"
INSTALLERS = ("com.google.android.packageinstaller", "com.android.packageinstaller")


class UpdateRun(ShellRun):
    def __init__(self, args):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        args.out = args.out or str(shell_e2e.ROOT / "reports" / "evidence" / f"app-update-{stamp}")
        super().__init__(args)
        self.server = None
        self.saves = tempfile.mkdtemp(prefix="pt-update-saves-")
        self.record = json.loads((Path(args.app_dir) / "PokeTactics.json").read_text())
        self.cursor = 0

    # ------------------------------------------------------------ test server
    def start_server(self) -> None:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.args.tether_port = port
        self.server = subprocess.Popen(
            [sys.executable, str(shell_e2e.ROOT / "tools/acceptance/server.py"), "--port", str(port),
             "--app-dir", self.args.app_dir],
            env={**os.environ, "POKETACTICS_SAVE_DIR": self.saves},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(150):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/app/PokeTactics.json", timeout=2) as r:
                    if r.status == 200:
                        break
            except OSError:
                time.sleep(0.2)
        else:
            raise E2EFailure("test server did not start")
        self.log("test server", port=port, serving=self.record["versionName"])

    def write_record(self, **override) -> None:
        (Path(self.args.app_dir) / "PokeTactics.json").write_text(json.dumps({**self.record, **override}))

    # ------------------------------------------------------------ helpers
    def wait_log(self, pattern: str, timeout: float = 20) -> str:
        """Ordered: each wait continues after the line the previous wait matched, so two
        lines logged together (e.g. "app: update panel…" + "update panel available") are both seen."""
        rx = re.compile(pattern)
        deadline = time.monotonic() + timeout
        while True:
            self.new_log()
            for i in range(self.cursor, len(self.all_lines)):
                if rx.search(self.all_lines[i]):
                    self.cursor = i + 1
                    return self.all_lines[i]
            if time.monotonic() > deadline:
                raise E2EFailure(f"no App log line matching {pattern!r} (last: {self.all_lines[-3:]})")
            time.sleep(0.4)

    def installed_version(self) -> tuple[int, str]:
        info = self.adb.shell(f"dumpsys package {PKG}", check=False)
        code = re.search(r"versionCode=(\d+)", info)
        name = re.search(r"versionName=(\S+)", info)
        return (int(code.group(1)) if code else -1, name.group(1) if name else "")

    def finger(self, page: Page, selector: str) -> None:
        page.eval(f"document.querySelector({json.dumps(selector)})?.scrollIntoView({{block: 'center'}})")
        time.sleep(0.4)
        x, y = self.screen_point(page, selector)
        self.adb.shell(f"input tap {x} {y}")

    def panel_action(self) -> None:
        """The update dialog is its own window (not in `dumpsys activity top`): focus its
        first button (the action) with TAB and press it with ENTER, like a keyboard user."""
        self.adb.shell("input keyevent KEYCODE_TAB")
        time.sleep(0.3)
        self.adb.shell("input keyevent KEYCODE_ENTER")

    def open_menu_row(self, page: Page, action: str) -> None:
        self.finger(page, "#menu-button")
        page.wait("document.body.classList.contains('phone-menu-open')", 10, "phone menu")
        page.wait("!document.getElementById('phone-menu-app').hidden", 10, "「App」 group in the menu")
        time.sleep(0.6)
        self.finger(page, f"[data-app-action='{action}']")

    def settle_game(self, page: Page) -> None:
        page.eval("window.PlayGuide && (localStorage.setItem(PlayGuide.KEY, 'done'), PlayGuide.step() >= 0 && PlayGuide.finish()), true")
        later = "[data-ix-augment-later]"
        if page.tappable(later):
            self.finger(page, later)
            time.sleep(0.6)

    def relaunch(self) -> Page:
        """New App process after the update. The tether lives on the WebView, so the first
        load of the new process races it; once it is bound, reload the page through DevTools."""
        self.adb.shell(f"am start -W -n {ACTIVITY}", timeout=60)
        time.sleep(1.5)
        self.start_tether()
        pid = self.adb.shell(f"pidof {PKG}", check=False).strip().split()[0]
        self.cdp = shell_e2e.WebViewCdp(self.adb, f"webview_devtools_remote_{pid}")
        target = None
        for _ in range(30):
            pages = [t for t in self.cdp.call("Target.getTargets")["targetInfos"] if t["type"] == "page"]
            target = next((t["targetId"] for t in pages), None)
            if target:
                break
            time.sleep(0.5)
        if not target:
            raise E2EFailure("the relaunched App has no page")
        Page(self.cdp, target).send("Page.reload", {"ignoreCache": True})
        self.wait_log(r"page ready", 45)
        return self.attach()

    def press_installer(self) -> str:
        """Press 「更新」/「安装」 in the system installer: by view id when its tree is visible,
        else by keyboard focus (the dialog's positive button is last in TAB order)."""
        focus = self.focus()
        for view_id in ("id/button1", "id/ok_button", "id/install_confirm_question_update"):
            for installer in INSTALLERS:
                point = self.adb.find_view(view_id, activity=installer)
                if point:
                    self.adb.shell(f"input tap {point[0]} {point[1]}")
                    return f"tap {view_id} {point}"
        # Keyboard: TAB to the first button (取消), TAB again to 更新, ENTER.
        for key in ("KEYCODE_TAB", "KEYCODE_TAB", "KEYCODE_ENTER"):
            self.adb.shell(f"input keyevent {key}")
            time.sleep(0.4)
        return f"keyboard ({focus})"

    # ------------------------------------------------------------ run
    def execute(self) -> int:
        try:
            self.summary["device"] = self.device_info()
            self.log("device", **self.summary["device"])
            self.prepare_device()
            self.pointer_restore = self.adb.shell("settings get system pointer_location", check=False).strip()
            self.adb.shell("settings put system pointer_location 0", check=False)
            self.start_server()
            new_code = int(self.record["versionCode"])
            # A previous run may have left the installer's 「已安装」 screen behind.
            for installer in INSTALLERS:
                self.adb.shell(f"am force-stop {installer}", check=False)
            # 1. Old version A, as a new player who never allowed installs from the App.
            self.adb.run("install", "-r", "-d", self.args.old_apk, timeout=180)
            self.adb.shell(f"pm clear {PKG}", check=False)
            self.adb.shell(f"appops set {PKG} REQUEST_INSTALL_PACKAGES default", check=False)
            old_code, old_name = self.installed_version()
            self.summary["from"] = {"versionCode": old_code, "versionName": old_name}
            self.check("old version installed", 0 < old_code < new_code, installed=old_code, server=new_code)
            self.write_record(sha256="0" * 64)  # first download must be refused
            self.launch()
            page = self.attach()
            self.settle_game(page)
            banner = self.wait_log(r"update banner ", 20)
            self.check("startup check shows the banner, no dialog", self.record["versionName"] in banner,
                       line=banner.split(": ", 1)[-1], shot=self.shot("startup-banner"))
            app = page.wait("window.PlayMobile && PlayMobile.status.app", 10, "app_info on the page")
            self.check("page knows both versions", app.get("versionCode") == old_code and app.get("updateAvailable") is True
                       and app.get("latestCode") == new_code, app=app)
            time.sleep(12.5)  # the banner goes away on its own

            # 2. In-game menu → 检查更新.
            self.open_menu_row(page, "update")
            self.wait_log(r"app: update panel from the page", 10)
            self.wait_log(r"update panel available", 15)
            time.sleep(0.6)
            self.log("panel", shot=self.shot("panel-available"))

            # 3. Download refused (bad sha256) → 重试 after the server record is fixed.
            self.panel_action()
            self.wait_log(r"update panel downloading", 10)
            time.sleep(0.3)
            self.shot("panel-downloading")
            line = self.wait_log(r"update download failed|update panel download_failed", 120)
            self.wait_log(r"update panel download_failed", 10)
            time.sleep(0.5)
            self.check("a corrupt download is refused and offers 重试", "download_failed" in line or "failed" in line,
                       shot=self.shot("panel-download-failed"))
            self.write_record()
            self.adb.shell("input keyevent KEYCODE_ENTER")  # focus is still on the action button (重试)
            self.wait_log(r"update panel downloading", 10)
            self.wait_log(r"update downloaded ", 180)

            # 4. "Install unknown apps" → allowed → back → system installer → 更新.
            self.wait_log(r"update install: asking to allow", 15)
            time.sleep(1.5)
            self.check("Android asks to allow installs from this App", "Settings" in self.focus() or "settings" in self.focus(),
                       focus=self.focus(), shot=self.shot("allow-unknown-sources"))
            self.adb.shell(f"appops set {PKG} REQUEST_INSTALL_PACKAGES allow")
            self.back_key()
            self.wait_log(r"update install: system installer", 15)
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and "PackageInstallerActivity" not in self.focus():
                time.sleep(0.5)
            time.sleep(1.0)
            self.log("installer", focus=self.focus(), shot=self.shot("system-installer"))
            (self.out / "installer-activity-top.txt").write_text(self.adb.shell("dumpsys activity top", timeout=40, check=False))
            pressed = self.press_installer()
            self.log("installer pressed", how=pressed)
            deadline = time.monotonic() + 90
            code = old_code
            while time.monotonic() < deadline:
                code, name = self.installed_version()
                if code == new_code:
                    break
                time.sleep(1.5)
            time.sleep(1.5)
            self.check("the installed version is now the server's", code == new_code, installed=code, expected=new_code,
                       shot=self.shot("installed"))
            self.summary["to"] = dict(zip(("versionCode", "versionName"), self.installed_version()))

            # 5. Relaunch: saved address kept, page reports the new version.
            page = self.relaunch()
            self.settle_game(page)
            # Wait for the quiet check of the new process (latestCode arrives with it).
            app = page.wait("window.PlayMobile && PlayMobile.status.app && PlayMobile.status.app.latestCode"
                            " ? PlayMobile.status.app : null", 20, "app_info with the quiet check after the update")
            self.check("after the update the App runs the new version", app.get("versionCode") == new_code
                       and app.get("updateAvailable") is False, app=app)
            self.finger(page, "#menu-button")
            page.wait("!document.getElementById('phone-menu-app').hidden", 10, "「App」 group")
            time.sleep(0.6)
            note = page.eval("document.getElementById('app-version-note').textContent")
            self.check("menu shows the current version", self.record["versionName"] in note, note=note,
                       shot=self.shot("menu-after-update"))
            self.back_key()  # the overlay stack closes the menu (docs/74 §4)
            page.wait("!document.body.classList.contains('phone-menu-open')", 10, "menu closed by back")
            time.sleep(0.5)

            # 6. 刷新游戏内容 keeps the save slot.
            slot = page.eval(f"localStorage.getItem({json.dumps(SLOT_KEY)})")
            self.new_log()
            self.open_menu_row(page, "refresh")
            line = self.wait_log(r"refresh content: reloading", 15)
            self.wait_log(r"page ready", 45)
            page = self.attach()
            after = page.eval(f"localStorage.getItem({json.dumps(SLOT_KEY)})")
            caches = page.eval("window.caches ? caches.keys().then((k) => k.length) : 0")
            self.check("刷新游戏内容 reloads and keeps the save slot", bool(slot) and after == slot,
                       via=line.split(": ", 1)[-1], slot=bool(slot), same=after == slot, caches_after=caches,
                       shot=self.shot("after-refresh"))
            self.summary["ok"] = True
            return 0
        except (E2EFailure, OSError, subprocess.SubprocessError) as exc:
            self.summary["failure"] = str(exc)
            self.log("FAILED", error=str(exc))
            try:
                self.shot("failure")
            except Exception:
                pass
            return 1
        finally:
            self.summary["recording"] = self.stop_recording()
            try:
                self.new_log()
            except Exception:
                pass
            (self.out / "logcat.txt").write_text("\n".join(self.all_lines) + "\n")
            self.write_record()
            if self.server:
                self.server.terminate()
                self.server.wait(timeout=10)
            shutil.rmtree(self.saves, ignore_errors=True)
            if getattr(self, "pointer_restore", "") not in ("", "null", "0"):
                self.adb.shell(f"settings put system pointer_location {self.pointer_restore}", check=False)
            self.restore_device()
            self.summary["seconds"] = round(time.monotonic() - self.started, 1)
            self.summary["screenshots"] = sorted(p.name for p in self.out.glob("*.png"))
            (self.out / "summary.json").write_text(json.dumps(self.summary, ensure_ascii=False, indent=2))
            print(("PASS" if self.summary["ok"] else "FAIL") + f"  evidence: {self.out}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--serial", help="adb serial (default: the only connected device)")
    ap.add_argument("--old-apk", required=True, help="version A: an older build that already has the update feature")
    ap.add_argument("--app-dir", required=True, help="directory with version B's PokeTactics.apk + PokeTactics.json"
                    " (tools/android/build.sh with POKETACTICS_PREVIEW_ENV pointing PREVIEW_APP_DIR there)")
    ap.add_argument("--phone-port", type=int, default=8851, help="phone-side localhost port of the tether")
    ap.add_argument("--no-record", dest="record", action="store_false", help="skip the screen recording")
    ap.add_argument("--out", help="evidence directory (default reports/evidence/app-update-<time>)")
    args = ap.parse_args()
    args.url = f"http://localhost:{args.phone_port}/play"
    args.tether_port = 0  # set when the test server starts
    args.apk_url = None
    args.fresh = False
    args.download_page = None
    args.keep_gestures = False
    return UpdateRun(args).execute()


if __name__ == "__main__":
    sys.exit(main())
