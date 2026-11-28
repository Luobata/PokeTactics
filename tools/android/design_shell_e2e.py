#!/usr/bin/env python3
"""Real-phone check of the design library (/design, docs/75) inside the Android shell App.

Reuses shell_e2e.ShellRun for install / launch / tethering / the WebView DevTools socket,
then, like a player:

1. In /play, taps 「≡ 菜单」 and the 「设计资料库」 row with a real finger (adb input tap):
   the library sits next to the game.
2. Taps 「隐藏精灵图」 (the screenshots that follow carry no sprite art: PMD sprites are
   non-commercial and must not leave the LAN), then visits every page through the tab bar,
   asserting the page rendered the server's data, nothing scrolls sideways, and taking a
   screenshot (adb screencap).
3. Opens a family's 1★→3★ sheet and an item's sheet by tapping a card; the system back
   key closes the sheet first (the shell logs 「page closed an overlay」) and the page stays.
4. Back with no sheet walks back through the library and finally returns to /play — the
   App never shows 「退出游戏？」 on the way.

  python3 tools/android/design_shell_e2e.py --serial <adb-serial> --tether-port 8840
  python3 tools/android/design_shell_e2e.py --serial <adb-serial> --url https://<VPN-IP>:8841/play

Evidence (screenshots, logcat, summary.json) goes to reports/evidence/design-shell-<time>/.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import shell_e2e  # noqa: E402
from shell_e2e import ShellRun, E2EFailure, Page  # noqa: E402

PAGES = ("dex", "items", "climate", "playstyles", "render", "interaction", "gaps")
READY = "document.querySelector('#ds-view')?.dataset.ready === '1' && document.querySelector('#ds-view').dataset.page"


class DesignRun(ShellRun):
    def __init__(self, args):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        args.out = args.out or str(shell_e2e.ROOT / "reports" / "evidence" / f"design-shell-{stamp}")
        super().__init__(args)
        self.summary["pages"] = {}

    def finger(self, page: Page, selector: str) -> None:
        page.eval(f"document.querySelector({json.dumps(selector)})?.scrollIntoView({{block: 'center', inline: 'center'}})")
        time.sleep(0.4)
        x, y = self.screen_point(page, selector)
        self.adb.shell(f"input tap {x} {y}")

    def wait_page(self, page: Page, name: str, timeout: float = 40) -> None:
        page.wait(f"({READY}) === {json.dumps(name)}", timeout, f"/design page {name}")
        time.sleep(0.6)

    def sideways(self, page: Page) -> dict:
        return page.eval("({sw: document.documentElement.scrollWidth, w: innerWidth})")

    def open_library(self, page: Page) -> None:
        page.eval("window.PlayGuide && (localStorage.setItem(PlayGuide.KEY, 'done'), PlayGuide.step() >= 0 && PlayGuide.finish()), true")
        time.sleep(0.5)
        # A new game opens with the augment moment over the board: 「先看看棋盘」 like a player.
        later = "[data-ix-augment-later]"
        if page.tappable(later):
            self.finger(page, later)
            page.wait(f"!document.querySelector({json.dumps(later)})?.offsetParent", 10, "augment moment set aside")
            time.sleep(0.5)
        self.finger(page, "#menu-button")
        page.wait("document.body.classList.contains('phone-menu-open')", 10, "phone menu")
        row = "#phone-menu-links a[href='/design']"
        page.wait(f"!!document.querySelector({json.dumps(row)})", 10, "设计资料库 row in the phone menu")
        time.sleep(0.8)
        self.log("phone menu", shot=self.shot("play-menu"))
        self.finger(page, row)
        self.wait_page(page, "overview")
        self.check("phone menu opens the design library", page.eval("location.pathname") == "/design",
                   url=page.eval("location.href"))
        self.finger(page, "#ds-art-toggle")
        page.wait("new URLSearchParams(location.search).get('art') === 'off'", 10, "art off")
        page.wait("!document.querySelector('#ds-view img')", 10, "no sprite images")
        time.sleep(0.5)
        self.summary["pages"]["overview"] = {"cards": page.eval("document.querySelectorAll('.ds-page-card').length"),
                                             "shot": self.shot("design-overview")}

    def tour(self, page: Page) -> None:
        for name in PAGES:
            self.finger(page, f"a.ds-tab[href^='/design/{name}']")
            self.wait_page(page, name)
            page.eval("scrollTo(0, 0), true")
            time.sleep(0.4)
            width = self.sideways(page)
            self.check(f"{name}: no sideways scroll on the phone", width["sw"] <= width["w"] + 1, **width)
            counts = page.eval("({cards: document.querySelectorAll('#ds-view .ds-card').length,"
                               " rows: document.querySelectorAll('#ds-view tbody tr').length,"
                               " images: document.querySelectorAll('#ds-view img').length})")
            self.check(f"{name}: rendered from the API", counts["cards"] + counts["rows"] > 0 and counts["images"] == 0, **counts)
            self.summary["pages"][name] = {**counts, "shot": self.shot(f"design-{name}")}
            if name == "dex":
                self.sheet_back(page, "#dex-grid [data-open]", "dex-detail", ".ds-table")
            if name == "items":
                self.sheet_back(page, "#item-grid [data-open]", "items-detail", ".ds-formula")
            if name == "playstyles":
                page.eval("document.querySelector('#build-grid')?.scrollIntoView({block: 'start'}), true")
                time.sleep(0.6)
                self.shot("design-playstyles-builds")

    def sheet_back(self, page: Page, card: str, shot: str, inside: str) -> None:
        path = page.eval("location.pathname")
        self.finger(page, card)
        page.wait(f"!document.querySelector('#ds-sheet').hidden && !!document.querySelector('#ds-sheet {inside}')", 15, "detail sheet")
        time.sleep(0.6)
        self.log("sheet", shot=self.shot(shot))
        self.new_log()
        self.back_key()
        line = self.wait_log(r"back -> ", 8)
        time.sleep(0.6)
        state = page.eval("({hidden: document.querySelector('#ds-sheet').hidden, path: location.pathname, id: new URLSearchParams(location.search).get('id')})")
        self.check(f"back key closes the {shot} sheet first", "closed an overlay" in line and state["hidden"]
                   and state["path"] == path and not state["id"] and self.in_game(), line=line.split(": ", 1)[-1], **state)

    def back_to_game(self, page: Page) -> None:
        """No sheet: back walks the library history, then returns to /play — never the exit dialog."""
        seen = []
        for _ in range(len(PAGES) + 4):
            self.new_log()
            self.back_key()
            line = self.wait_log(r"back -> ", 8)
            self.check("back inside the library is handled by the page", "closed an overlay" in line and self.in_game(),
                       line=line.split(": ", 1)[-1])
            time.sleep(1.2)
            path = page.wait("document.readyState === 'complete' && location.pathname", 30, "page after back")
            seen.append(path)
            if path.startswith("/play"):
                break
        self.summary["back_path"] = seen
        page.wait("document.getElementById('gold')?.textContent.trim() !== '—'", 40, "game state after returning")
        self.check("back from the library returns to the game", seen[-1].startswith("/play") and self.in_game(),
                   path=seen, shot=self.shot("back-in-game"))

    def execute(self) -> int:
        try:
            self.summary["device"] = self.device_info()
            self.log("device", **self.summary["device"])
            self.prepare_device()
            # Developer "pointer location" would print over every screenshot; restore it at the end.
            self.pointer_restore = self.adb.shell("settings get system pointer_location", check=False).strip()
            self.adb.shell("settings put system pointer_location 0", check=False)
            self.install_app()
            self.launch()
            page = self.attach()
            self.summary["base"] = page.eval("location.origin")
            self.open_library(page)
            self.tour(page)
            self.back_to_game(page)
            errors = [e for e in page.errors if "/pmd/" not in e]
            self.summary["errors"] = errors
            if errors:
                raise E2EFailure("page errors: " + "; ".join(errors[:10]))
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
    ap.add_argument("--url", help="/play address the phone can reach (e.g. https://<VPN-IP>:8841/play)")
    ap.add_argument("--tether-port", type=int, default=0,
                    help="carry the App's traffic over adb to this machine's server on this port (docs/74 §8)")
    ap.add_argument("--phone-port", type=int, default=8851, help="phone-side localhost port for --tether-port")
    ap.add_argument("--apk-url", default="http://127.0.0.1:8820/app/PokeTactics.apk", help="where to download the APK")
    ap.add_argument("--no-fresh", dest="fresh", action="store_false", help="keep the App's data")
    ap.add_argument("--no-record", dest="record", action="store_false", help="skip the screen recording")
    ap.add_argument("--out", help="evidence directory (default reports/evidence/design-shell-<time>)")
    args = ap.parse_args()
    args.download_page = None
    args.keep_gestures = False
    if args.tether_port:
        args.url = f"http://localhost:{args.phone_port}/play"
    elif not args.url:
        ap.error("--url or --tether-port is required")
    return DesignRun(args).execute()


if __name__ == "__main__":
    sys.exit(main())
