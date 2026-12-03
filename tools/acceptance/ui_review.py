"""Page layout & interaction review (docs/85): start a throwaway server, run ui_review.js, stop it.

usage (from the repo root):
  PYTHONPATH=. ~/.local/share/poketactics-preview/venv/bin/python tools/acceptance/ui_review.py \
      [--viewports desktop-1440,phone-390] [--flows hub,play,route,battle,dex] [--out DIR] [--slow 1.5]

The server gets its own port (8901-8919) and a temporary save directory, so the review never
touches the preview services or real saves. Results: reports/ui-review/<date>/{index.html,findings.json,<viewport>/*.png}.
"""
from __future__ import annotations

import argparse
import datetime
import glob
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESERVED = {8799, 8820, 8821, 8830, 8831}     # user / preview services: never use


def free_port(lo: int = 8901, hi: int = 8919) -> int:
    for port in range(lo, hi + 1):
        if port in RESERVED:
            continue
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise SystemExit(f"no free port in {lo}-{hi}")


def node_path() -> str:
    if os.environ.get("NODE_PATH"):
        return os.environ["NODE_PATH"]
    for candidate in sorted(glob.glob(os.path.expanduser("~/.npm/_npx/*/node_modules"))):
        if os.path.isdir(os.path.join(candidate, "playwright")):
            return candidate
    raise SystemExit("playwright not found: set NODE_PATH to a node_modules with the playwright package")


def wait_ready(base: str, proc: subprocess.Popen, timeout: float = 90) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise SystemExit(f"server exited early (code {proc.returncode})")
        try:
            with urllib.request.urlopen(f"{base}/", timeout=5) as r:
                if r.status == 200:
                    return
        except OSError:
            time.sleep(0.5)
    raise SystemExit("server did not come up")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--viewports", help="comma list; default desktop-1440,desktop-1280,tablet-820,phone-390,phone-360")
    ap.add_argument("--flows", help="comma list of hub,play,route,battle,dex (default: all)")
    ap.add_argument("--out", help="output directory (default reports/ui-review/<date>)")
    ap.add_argument("--slow", type=float, help="multiply waits on a loaded machine, e.g. 1.5")
    ap.add_argument("--base", help="review an already running server instead of starting one")
    args = ap.parse_args()

    out = args.out or str(ROOT / "reports" / "ui-review" / datetime.date.today().isoformat())
    proc = None
    log = None
    if args.base:
        base = args.base.rstrip("/")
    else:
        port = free_port()
        base = f"http://127.0.0.1:{port}"
        saves = tempfile.mkdtemp(prefix="ui-review-saves-")
        env = dict(os.environ, POKETACTICS_SAVE_DIR=saves, PYTHONPATH=str(ROOT))
        log = open(Path(saves) / "server.log", "w")
        proc = subprocess.Popen([sys.executable, str(ROOT / "tools/acceptance/server.py"), "--port", str(port)],
                                cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
        print(f"server pid {proc.pid} on {base} (saves {saves})", flush=True)
    try:
        if proc:
            wait_ready(base, proc)
        cmd = ["node", str(ROOT / "tools/acceptance/ui_review.js"), "--base", base, "--out", out]
        for key in ("viewports", "flows", "slow"):
            value = getattr(args, key)
            if value is not None:
                cmd += [f"--{key}", str(value)]
        return subprocess.call(cmd, cwd=ROOT, env=dict(os.environ, NODE_PATH=node_path()))
    finally:
        if proc:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        if log:
            log.close()


if __name__ == "__main__":
    sys.exit(main())
