"""arena_v3 keyword UI (docs/78) on a phone viewport: chips, 流派 panel, star-up sheet, live battle."""
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACCEPTANCE = ROOT / 'tools/acceptance'
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_play_layout import NODE, PLAYWRIGHT_NODE_PATH  # noqa: E402


@unittest.skipUnless(NODE, 'Node.js is needed for the script checks')
class PlayKeywordsStatic(unittest.TestCase):
    def test_assets_are_served_and_loaded(self):
        sys.path.insert(0, str(ACCEPTANCE))
        import server
        for name in ('play_keywords.js', 'play_keywords.css'):
            self.assertIn(f'/play/assets/{name}', server.PLAY_ASSETS)
            self.assertIn(f'/play/assets/{name}', (ACCEPTANCE / 'play.html').read_text(encoding='utf-8'))
        result = subprocess.run([NODE, '--check', str(ACCEPTANCE / 'play_keywords.js')], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


@unittest.skipUnless(PLAYWRIGHT_NODE_PATH is not None,
                     'needs Node.js + playwright (set POKETACTICS_PLAYWRIGHT_NODE_PATH to its node_modules)')
class PlayKeywordsFlow(unittest.TestCase):
    def test_phone_keyword_flow(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        with tempfile.TemporaryDirectory() as saves:
            server = subprocess.Popen(
                [sys.executable, str(ACCEPTANCE / 'server.py'), '--port', str(port)],
                env={**os.environ, 'POKETACTICS_SAVE_DIR': saves},
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                base = f'http://127.0.0.1:{port}'
                for _ in range(100):
                    try:
                        with urllib.request.urlopen(f'{base}/play', timeout=2) as response:
                            if response.status == 200:
                                break
                    except OSError:
                        time.sleep(0.2)
                else:
                    self.fail('acceptance server did not start')
                result = subprocess.run(
                    [NODE, str(ROOT / 'tests/frontend/play_keywords_flow.js'), base],
                    env={**os.environ, 'NODE_PATH': PLAYWRIGHT_NODE_PATH},
                    capture_output=True, text=True, timeout=240)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            finally:
                server.terminate()
                server.wait(timeout=10)


if __name__ == '__main__':
    unittest.main()
