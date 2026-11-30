"""Tactical dex on arena_v3 (docs/82): family catalog, portal tabs and the page flow."""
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
for path in (ROOT / 'sim', ACCEPTANCE, ROOT / 'tools' / 'mockups', Path(__file__).resolve().parent):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import arena_families as families  # noqa: E402
import arena_keywords as kw  # noqa: E402
import items  # noqa: E402
from test_play_layout import NODE, PLAYWRIGHT_NODE_PATH  # noqa: E402


class FamilyCatalogTest(unittest.TestCase):
    def test_panels_are_v3_and_every_route_has_its_keyword_layer(self):
        import demo
        import family_catalog
        data = family_catalog.catalog_view(families.VERSION)
        self.assertEqual(data['ruleset'], 'arena_v4')
        routes = 0
        for fam in data['families']:
            for branch in fam['branches']:
                routes += 1
                k = branch['keywords']
                self.assertEqual((k['main']['id'], k['sub']['id']), kw.FAMILY_AXES[branch['id']])
                self.assertTrue(k['signature']['name'] and k['card']['idea'] and k['card']['partners'])
                if fam['rare']:
                    self.assertTrue(k['star']['rare'])
                else:
                    self.assertEqual(len(k['star']['two']), 3)
                    self.assertEqual(len(k['star']['three']), 2)
                    self.assertEqual(len(k['star']['routes']), 2)
                stage = branch['stages'][-1]
                piece = families.make_piece(fam['id'], stage['star'], branch['id'])
                self.assertEqual(stage['stats'], demo._piece_view(piece, ruleset='arena_v4')['stats'])
                self.assertEqual(stage['stats']['atk'], stage['stats']['sp_atk'])   # four-axis panel
        self.assertEqual(routes, len(kw.FAMILY_AXES))
        g = data['glossary']
        self.assertEqual(len(g['axes']), 6)
        self.assertEqual(sum(len(a['keywords']) for a in g['axes']), 18)
        self.assertEqual(len(g['reactions']), len(kw.REACTIONS))
        self.assertEqual(len(g['plans']), 12)

    def test_legacy_pool_has_no_keyword_layer(self):
        import family_catalog
        data = family_catalog.catalog_view(families.FIRST_VERSION)
        self.assertIsNone(data['glossary'])
        self.assertIsNone(data['families'][0]['branches'][0]['keywords'])


class PortalCatalogTest(unittest.TestCase):
    def test_current_pool_tabs_follow_arena_v3(self):
        import demo
        import portal
        data = portal.catalog_view(demo, version=families.VERSION)
        self.assertEqual(data['ruleset'], 'arena_v4')
        keys = {row['id'] for row in data['items']}
        self.assertEqual(keys, set(items.obtainable('arena_v4')) | {'lucky_egg'})
        self.assertTrue(all(row.get('advice') for row in data['items']))
        self.assertTrue(all(row.get('advice') for row in data['augments']))
        self.assertEqual(data['builds'], [])
        self.assertEqual(len(data['plans']), 12)
        boomerang = next(row for row in data['items'] if row['id'] == 'boomerang')
        self.assertTrue(boomerang['keywords'])

    def test_legacy_catalog_is_unchanged(self):
        import demo
        import portal
        data = portal.catalog_view(demo, version=families.LEGACY_VERSION)
        self.assertEqual(data['ruleset'], 'arena_v1')
        self.assertEqual(len(data['builds']), 33)
        self.assertIsNone(data['plans'])


@unittest.skipUnless(PLAYWRIGHT_NODE_PATH is not None,
                     'needs Node.js + playwright (set POKETACTICS_PLAYWRIGHT_NODE_PATH to its node_modules)')
class DexFlowTest(unittest.TestCase):
    def test_dex_pages(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        with tempfile.TemporaryDirectory() as saves:
            server = subprocess.Popen([sys.executable, str(ACCEPTANCE / 'server.py'), '--port', str(port)],
                                      env={**os.environ, 'POKETACTICS_SAVE_DIR': saves},
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                base = f'http://127.0.0.1:{port}'
                for _ in range(100):
                    try:
                        with urllib.request.urlopen(f'{base}/pokedex', timeout=2) as response:
                            if response.status == 200:
                                break
                    except OSError:
                        time.sleep(0.2)
                result = subprocess.run([NODE, str(ROOT / 'tests/frontend/dex_v3_flow.js'), base],
                                        env={**os.environ, 'NODE_PATH': PLAYWRIGHT_NODE_PATH},
                                        capture_output=True, text=True, timeout=240)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            finally:
                server.terminate()
                server.wait(timeout=10)


if __name__ == '__main__':
    unittest.main()
