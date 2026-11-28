"""设计资料库 (/design, docs/75): data views follow the live rules, routes, and the browser flow."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACCEPTANCE = ROOT / 'tools/acceptance'
for extra in (ROOT / 'tools/mockups', ROOT / 'sim', ACCEPTANCE):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_play_layout import NODE, PLAYWRIGHT_NODE_PATH  # noqa: E402

import design_catalog as dc  # noqa: E402


def _clear():
    for view in (dc.overview_view, dc.dex_view, dc.items_view, dc.climate_view, dc.playstyles_view,
                 dc.render_view, dc.interaction_view):
        view.cache_clear()


class DesignCatalogData(unittest.TestCase):
    def tearDown(self):
        _clear()

    def test_every_section_is_served(self):
        for name in dc.SECTIONS:
            with self.subTest(section=name):
                data = dc.section(name)
                self.assertTrue(data['ok'])
                json.dumps(data, ensure_ascii=False)  # JSON-safe
        with self.assertRaises(KeyError):
            dc.section('nope')

    def test_dex_covers_the_current_pool_and_its_star_panels(self):
        import arena_families as fam
        import arena_depth as depth
        data = dc.dex_view()
        self.assertEqual(data['pool'], fam.VERSION)
        self.assertEqual({f['id'] for f in data['families']}, set(fam.families_for(fam.VERSION)))
        self.assertEqual(data['counts']['forms'], len(fam.pool_caps(fam.VERSION)))
        self.assertEqual(data['rules']['star_mult'], list(depth.STAR_MULT))
        for family in data['families']:
            for branch in family['branches']:
                stages = branch['stages']
                self.assertEqual(len(stages), 1 if family['rare'] else 3, family['name'])
                for stage in stages[1:]:
                    self.assertGreater(stage['stats']['max_hp'], stages[0]['stats']['max_hp'])
                    expected = [m['id'] for m in map(depth.mod_view, depth.mod_options(stage['role_key'], stage['step']))]
                    self.assertEqual([m['id'] for m in stage['mods']], expected)
                    self.assertIn('max_hp', stage['deltas'])

    def test_star_panel_is_the_arena_v2_deployment_panel(self):
        import arena_families as fam
        import demo
        data = dc.dex_view()
        family = next(f for f in data['families'] if not f['rare'] and len(f['branches'][0]['path']) == 3)
        stage = family['branches'][0]['stages'][2]
        piece = fam.make_piece(family['id'], 3, family['branches'][0]['id'])
        self.assertEqual(stage['stats'], demo._piece_view(piece, ruleset='arena_v2')['stats'])

    def test_generic_early_forms_show_the_kit_they_fight_with(self):
        # docs/59 §3.11: arena_v2 lends generic early forms their final form's native at 75%.
        data = dc.dex_view()
        borrowed = [s for f in data['families'] for b in f['branches'] for s in b['stages'] if s['skill']['borrowed_from']]
        self.assertTrue(borrowed)
        self.assertTrue(all(s['skill']['name'].startswith('初阶·') for s in borrowed))

    def test_views_follow_the_rule_tables_instead_of_a_copy(self):
        import arena_climate
        import arena_depth
        original = arena_climate.CLIMATES['sun']['lines']
        terrain = arena_depth.TERRAINS['highland']['description']
        try:
            arena_climate.CLIMATES['sun']['lines'] = ('测试改动：烈日规则。',)
            arena_depth.TERRAINS['highland']['description'] = '测试改动：高地。'
            _clear()
            climate = dc.climate_view()
            self.assertEqual(next(c for c in climate['climates'] if c['id'] == 'sun')['lines'], ['测试改动：烈日规则。'])
            self.assertEqual(next(t for t in climate['terrains'] if t['id'] == 'highland')['description'], '测试改动：高地。')
        finally:
            arena_climate.CLIMATES['sun']['lines'] = original
            arena_depth.TERRAINS['highland']['description'] = terrain
            _clear()

    def test_items_page_uses_the_play_crafting_tree(self):
        from types import SimpleNamespace
        import interaction_view
        import items as items_mod
        import techniques
        data = dc.items_view()
        static = interaction_view._tree_static(SimpleNamespace(ruleset='arena_v2', is_depth=True, is_arena=True))
        self.assertEqual([row['key'] for row in data['items']], [row['key'] for row in static['items']])
        self.assertEqual([c['key'] for c in data['components']], list(items_mod.COMPONENT_ORDER))
        self.assertEqual({t['id'] for t in data['techniques']}, {t['id'] for t in techniques.catalog('arena_v2')})
        rain = next(t for t in data['techniques'] if t['id'] == 'rain_dance')
        self.assertTrue(any(c['key'] == 'damp_rock' for c in rain['combos']), 'damp rock extends rain dance')
        for machine in data['techniques']:
            for learner in machine['learners']:
                self.assertTrue(techniques.compatible_species(learner['sid'], machine['id'], 'arena_v2'))

    def test_climate_counts_and_gaps_come_from_the_pool(self):
        import arena_climate
        data = dc.climate_view()
        self.assertEqual([c['id'] for c in data['climates']], ['calm', *arena_climate.ROTATION])
        self.assertAlmostEqual(sum(c['frequency'] for c in data['climates']), 1, places=3)
        self.assertGreater(data['schedule']['shift_rate_after_6'], 0)
        templates = dc._templates()
        has_fairy = any('FAIRY' in p.types for p in templates.values())
        fairy_gap = any('妖精' in g['detail'] for g in data['gaps'])
        self.assertEqual(fairy_gap, not has_fairy)

    def test_playstyles_are_derived_and_designed_builds_are_checked(self):
        import arena_bonds
        import arena_mech_items as mech
        import catalog_advice
        data = dc.playstyles_view()
        self.assertEqual(len(data['designed']), len(catalog_advice.BUILDS))
        retired = {b['id'] for b in catalog_advice.BUILDS if b.get('item') in mech.RETIRED_IN_V2}
        broken = {b['id'] for b in data['designed'] if b['status'] == 'broken'}
        self.assertTrue(retired <= broken, 'a retired core item breaks the build')
        fire = next(a for a in data['archetypes'] if a['element'] == 'FIRE')
        self.assertEqual([t['count'] for t in fire['thresholds']], sorted(arena_bonds.ELEMENT_TIERS['FIRE']))
        self.assertEqual(fire['cheapest']['need'], min(fire['key_count'], fire['family_count']))
        self.assertIn('水', fire['countered_by'])
        self.assertTrue(all(p['need'] <= data['max_pop'] for p in data['deep_pairs']))

    def test_interaction_tables_are_read_from_docs_74(self):
        data = dc.interaction_view()
        codes = [row['code'] for row in data['phone']]
        self.assertIn('H3 触屏拖拽', codes)
        self.assertTrue(any(row['id'].startswith('sheet') for row in data['overlay']))
        self.assertTrue(any(t['name'] == '--touch-min' for t in data['tokens']))

    def test_gap_list_collects_every_page(self):
        gaps = dc.gaps_view()['gaps']
        self.assertEqual({g['page'] for g in gaps} - {'dex', 'items', 'climate', 'playstyles'}, set())
        for gap in gaps:
            self.assertTrue(gap['detail'])


class DesignCatalogStatic(unittest.TestCase):
    def test_entry_sits_next_to_the_game(self):
        import portal
        links = [url for url, _ in portal.NAV_LINKS]
        self.assertEqual(links.index('/design'), links.index('/play') + 1)
        self.assertIn('"设计资料库"', (ACCEPTANCE / 'play_phone.js').read_text(), 'phone menu of /play links here too')
        html = (ACCEPTANCE / 'design.html').read_text()
        self.assertIn('/play/assets/play_tokens.css', html, 'phone layout tokens of docs/74')
        self.assertIn('PokeTacticsShell', (ACCEPTANCE / 'design.js').read_text(), 'shell App back hook')

    def test_page_script_holds_no_game_tables(self):
        script = (ACCEPTANCE / 'design.js').read_text()
        for literal in ('烈日', '暴雨', '妙蛙', '力量头带', '求雨', '高地'):
            self.assertNotIn(literal, script, f'{literal} belongs to the rule data, not the page')


class DesignCatalogHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            cls.port = sock.getsockname()[1]
        cls.saves = tempfile.TemporaryDirectory()
        cls.server = subprocess.Popen(
            [sys.executable, str(ACCEPTANCE / 'server.py'), '--port', str(cls.port)],
            env={**os.environ, 'POKETACTICS_SAVE_DIR': cls.saves.name},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.base = f'http://127.0.0.1:{cls.port}'
        for _ in range(150):
            try:
                with urllib.request.urlopen(cls.base + '/design', timeout=2):
                    break
            except OSError:
                time.sleep(0.2)
        else:
            cls.server.terminate()
            raise RuntimeError('acceptance server did not start')

    @classmethod
    def tearDownClass(cls):
        cls.server.terminate()
        cls.server.wait(timeout=10)
        cls.saves.cleanup()

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=30) as response:
            return response.status, response.headers, response.read()

    def test_pages_carry_the_site_navigation(self):
        for path in ('/design', '/design/', '/design/dex', '/design/items', '/design/climate',
                     '/design/playstyles', '/design/render', '/design/interaction', '/design/gaps'):
            with self.subTest(path=path):
                status, headers, body = self.get(path)
                html = body.decode()
                self.assertEqual(status, 200)
                self.assertIn('text/html', headers['Content-Type'])
                self.assertIn('<a href="/design" aria-current="page">设计资料库</a>', html)
                self.assertIn('/hub/assets/design.js', html)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.get('/design/unknown')
        self.assertEqual(error.exception.code, 404)

    def test_api_sections(self):
        for name in dc.SECTIONS:
            with self.subTest(section=name):
                status, headers, body = self.get(f'/api/design/{name}')
                self.assertEqual(status, 200)
                self.assertTrue(json.loads(body)['ok'])
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.get('/api/design/unknown')
        self.assertEqual(error.exception.code, 404)
        for asset in ('/hub/assets/design.js', '/hub/assets/design.css'):
            self.assertEqual(self.get(asset)[0], 200)

    def test_reading_the_library_creates_no_game(self):
        self.get('/api/design/dex')
        self.get('/design/playstyles')
        self.assertEqual(list(Path(self.saves.name).iterdir()), [])


@unittest.skipUnless(PLAYWRIGHT_NODE_PATH is not None,
                     'needs Node.js + playwright (set POKETACTICS_PLAYWRIGHT_NODE_PATH to its node_modules)')
class DesignCatalogBrowser(unittest.TestCase):
    """1280×800 desktop, 390×844 and 360×740 phones with touch, in Chromium."""

    def test_pages_filters_sheets_and_phone_rules(self):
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
                for _ in range(150):
                    try:
                        with urllib.request.urlopen(f'{base}/design', timeout=2):
                            break
                    except OSError:
                        time.sleep(0.2)
                else:
                    self.fail('acceptance server did not start')
                result = subprocess.run(
                    [NODE, str(ROOT / 'tests/frontend/design_catalog_flow.js'), base],
                    env={**os.environ, 'NODE_PATH': PLAYWRIGHT_NODE_PATH},
                    capture_output=True, text=True, timeout=300)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            finally:
                server.terminate()
                server.wait(timeout=10)


if __name__ == '__main__':
    unittest.main()
