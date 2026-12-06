"""Playtest CLI, isolated subprocess, HTTP API, rock-wall/weather replay, and Browser E2E tests."""
import copy
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / 'sim', ROOT / 'tools' / 'acceptance', ROOT / 'tools' / 'mockups'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import arena_signatures as sg  # noqa: E402
import battle_script  # noqa: E402
import playtest  # noqa: E402
import server as server_mod  # noqa: E402
import studio_specs  # noqa: E402

GAME_KIT_ROOT = Path('/data00/home/yaochenghao/luobata/game-kit')


def _playwright_node_path():
    node = shutil.which('node')
    if not node:
        return None, None
    candidates = []
    if os.environ.get('POKETACTICS_PLAYWRIGHT_NODE_PATH'):
        candidates.append(Path(os.environ['POKETACTICS_PLAYWRIGHT_NODE_PATH']))
    if os.environ.get('NODE_PATH'):
        candidates.extend(Path(p) for p in os.environ['NODE_PATH'].split(os.pathsep) if p)
    candidates.append(GAME_KIT_ROOT / 'node_modules')
    candidates.extend(Path(p) for p in sorted(glob.glob(os.path.expanduser('~/.npm/_npx/*/node_modules'))))
    for path in candidates:
        if (path / 'playwright').is_dir():
            return node, str(path)
    return node, None


_NODE, _PW_PATH = _playwright_node_path()


class PlaytestIsolationAndProbesTest(unittest.TestCase):
    def test_subprocess_isolation_and_baseline_vs_variant_diff(self):
        orig_snapshot = copy.deepcopy(sg.SIGNATURES[68])
        spec = studio_specs.export_signature(68)
        spec['name'] = '墙角擒拿（无条件版）'
        spec['conditions'] = []
        spec['effects'][0]['fx'] = 'cat.control'
        spec['effects'][1]['fx'] = 'cat.execute'
        spec['text'] = {'auto': True, 'override': None}

        res = playtest.run_playtest({
            'schema_version': 1,
            'kind': 'playtest_request',
            'game': 'poketactics',
            'overrides': {'sig:68': spec},
            'opponent': 'dummy',
            'seed': 7,
            'compare': 'baseline',
            'focus': ['sig:68'],
            'include_script': True,
        })

        # Parent process SIGNATURES must stay completely untouched
        self.assertEqual(sg.SIGNATURES[68], orig_snapshot)
        self.assertTrue(res['ok'])
        self.assertEqual(battle_script.validate_script(res['script']), [])
        self.assertEqual(battle_script.validate_script(res['baseline']['script']), [])

        # Removing the condition yields strictly more or equal fires and 0 condition misses
        self.assertGreaterEqual(res['highlights']['fires'], res['baseline']['highlights']['fires'])
        self.assertEqual(res['highlights']['misses'], 0)
        # Moment FX binding flows through battle_script.moment_specs
        moments = res['script'].get('moments') or {}
        if 'sig:68' in moments:
            self.assertEqual(moments['sig:68'].get('fx'), 'cat.control')
            self.assertEqual(moments['sig:68'].get('name'), '墙角擒拿（无条件版）')

        # Baseline trace should contain concrete condition breakdown
        base_focus = [r for r in res['baseline']['trace'] if r['key'] == 'sig:68' and r['team'] == 0]
        self.assertTrue(base_focus, 'Expected Machamp focus trace events in baseline')
        self.assertTrue(any('身后被挡' in w for r in base_focus for w in r['why']))

    def test_rejects_unknown_and_proposal_blocks_in_playtest(self):
        bad_spec = studio_specs.export_signature(68)
        bad_spec['effects'] = [{'do': 'totally_fake_effect', 'to': 'target'}]
        res = playtest.run_playtest({
            'schema_version': 1,
            'kind': 'playtest_request',
            'overrides': {'sig:68': bad_spec},
            'opponent': 'dummy',
            'seed': 7,
        })
        self.assertFalse(res['ok'])
        self.assertIn('totally_fake_effect', res.get('error', ''))

        proposal = studio_specs.export_signature(68)
        proposal['status'] = 'proposal'
        proposal['effects'] = [{'do': 'raise_wall_idea', 'to': 'target'}]
        proposal['proposals'] = [{'kind': 'effect', 'key': 'raise_wall_idea', 'label': '立岩墙'}]
        res2 = playtest.run_playtest({
            'schema_version': 1,
            'kind': 'playtest_request',
            'overrides': {'sig:68': proposal},
            'opponent': 'dummy',
            'seed': 7,
        })
        self.assertFalse(res2['ok'])
        self.assertTrue(res2.get('proposal'))

    def test_multi_seed_mode_and_arena_v4_walls_and_weather_render(self):
        # 3-seed mode
        spec = studio_specs.export_signature(68)
        spec['conditions'] = []
        spec['text'] = {'auto': True, 'override': None}
        res_3 = playtest.run_playtest({
            'schema_version': 1,
            'kind': 'playtest_request',
            'overrides': {'sig:68': spec},
            'opponent': 'dummy',
            'seeds': [7, 19, 42],
            'compare': 'baseline',
            'focus': ['sig:68'],
            'include_script': False,
        })
        self.assertTrue(res_3['ok'])
        self.assertEqual([r['seed'] for r in res_3['runs']], [7, 19, 42])

        # Rock walls + weather verification through battle_renderer.js
        res_wall = playtest.run_playtest({
            'schema_version': 1,
            'kind': 'playtest_request',
            'overrides': {'sig:68': spec},
            'allies': [76, 208],
            'opponent': 'preset:wall_clash',
            'seed': 7,
            'compare': 'none',
            'focus': ['sig:68'],
            'include_script': True,
        })
        self.assertTrue(res_wall['ok'])
        self.assertGreater(res_wall['arena_features']['rock_walls'], 0)

        res_wx = playtest.run_playtest({
            'schema_version': 1,
            'kind': 'playtest_request',
            'overrides': {'sig:272': studio_specs.export_signature(272)},
            'allies': [196, 130],
            'opponent': 'preset:weather_duel',
            'seed': 7,
            'compare': 'none',
            'focus': ['sig:272'],
            'include_script': True,
        })
        self.assertTrue(res_wx['ok'])
        self.assertTrue(res_wx['arena_features']['weather_changes'])

        if _NODE:
            with tempfile.TemporaryDirectory() as tmp:
                wp = Path(tmp) / 'wall.json'
                xp = Path(tmp) / 'wx.json'
                wp.write_text(json.dumps(res_wall['script']), encoding='utf-8')
                xp.write_text(json.dumps(res_wx['script']), encoding='utf-8')
                code = f"""
const fs = require('node:fs');
const PB = require({json.dumps(str(ROOT / 'tools/acceptance/battle_renderer.js'))});
const wallPlan = PB.compile(JSON.parse(fs.readFileSync({json.dumps(str(wp))}, 'utf8')), PB.mergePacks(null), {{style: 'classic'}});
const pillars = wallPlan.decals.filter(d => d.shape === 'pillar');
if (!pillars.length) throw new Error('rock_wall not compiled to pillar decals');
const wf = PB.frame(wallPlan, PB.toPlayback(wallPlan, pillars[0].t + 0.3));
if (!wf.items.some(i => i.op === 'decal' && i.shape === 'pillar')) throw new Error('pillar decal not emitted in frame');

const wxPlan = PB.compile(JSON.parse(fs.readFileSync({json.dumps(str(xp))}, 'utf8')), PB.mergePacks(null), {{style: 'classic'}});
const wItem = wxPlan.weather.find(([, w]) => w === 'rain' || w === 'sun');
if (!wItem) throw new Error('weather transition missing from plan');
const xf = PB.frame(wxPlan, PB.toPlayback(wxPlan, wItem[0] + 0.3));
if (!xf.items.some(i => i.op === 'weather') || !xf.items.some(i => i.op === 'weatherGround')) throw new Error('weather ops not emitted');
console.log('RENDERER WALL+WEATHER OK');
"""
                proc = subprocess.run([_NODE, '-e', code], capture_output=True, text=True, timeout=20)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                self.assertIn('RENDERER WALL+WEATHER OK', proc.stdout)


class StudioHttpApiAndE2ETest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._orig_prop_dir = studio_specs.PROPOSAL_DIR
        cls._tmp_props = tempfile.TemporaryDirectory()
        studio_specs.PROPOSAL_DIR = Path(cls._tmp_props.name)
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server_mod.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.base_url = f'http://127.0.0.1:{cls.port}'
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        studio_specs.PROPOSAL_DIR = cls._orig_prop_dir
        cls._tmp_props.cleanup()

    def _get_json(self, path):
        with urlopen(self.base_url + path, timeout=15) as resp:
            return resp.status, json.loads(resp.read().decode('utf-8'))

    def _post_json(self, path, body):
        req = Request(
            self.base_url + path,
            data=json.dumps(body).encode('utf-8'),
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        try:
            with urlopen(req, timeout=30) as resp:
                return resp.status, json.loads(resp.read().decode('utf-8'))
        except HTTPError as exc:
            return exc.code, json.loads(exc.read().decode('utf-8'))

    def test_http_studio_endpoints(self):
        with urlopen(self.base_url + '/studio', timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            html = resp.read().decode('utf-8')
            self.assertIn('玩法与构筑编辑器', html)

        status, vocab = self._get_json('/api/studio/vocab')
        self.assertEqual(status, 200)
        self.assertEqual(vocab['kind'], 'effect_vocab')

        status, specs = self._get_json('/api/studio/specs')
        self.assertEqual(status, 200)
        self.assertEqual(specs['count'], 73)
        self.assertTrue(specs['opponents'])

        # Validate & Playtest via HTTP
        spec = studio_specs.export_signature(68)
        spec['conditions'] = []
        spec['text'] = {'auto': True, 'override': None}
        status, val = self._post_json('/api/studio/validate', {'spec': spec})
        self.assertEqual(status, 200)
        self.assertTrue(val['playable'])

        status, pt = self._post_json('/api/studio/playtest', {
            'schema_version': 1,
            'kind': 'playtest_request',
            'overrides': {'sig:68': spec},
            'opponent': 'dummy',
            'seed': 7,
            'compare': 'baseline',
            'focus': ['sig:68'],
            'include_script': True,
        })
        self.assertEqual(status, 200)
        self.assertTrue(pt['ok'])
        self.assertIn('script', pt)
        self.assertIn('baseline', pt)

        # Reject proposal via HTTP playtest (400), accept via /api/studio/proposals (200)
        prop = copy.deepcopy(spec)
        prop['status'] = 'proposal'
        prop['effects'] = [{'do': 'custom_quake_wall', 'to': 'target'}]
        prop['proposals'] = [{'kind': 'effect', 'key': 'custom_quake_wall', 'label': '震地立墙'}]
        status, rej = self._post_json('/api/studio/playtest', {
            'schema_version': 1,
            'kind': 'playtest_request',
            'overrides': {'sig:68': prop},
            'opponent': 'dummy',
            'seed': 7,
        })
        self.assertEqual(status, 400)
        self.assertFalse(rej['ok'])

        status, saved = self._post_json('/api/studio/proposals', {'spec': prop})
        self.assertEqual(status, 200)
        self.assertTrue(saved['ok'])
        status, listed = self._get_json('/api/studio/proposals')
        self.assertEqual(status, 200)
        self.assertEqual(len(listed['proposals']), 1)

    @unittest.skipUnless(_PW_PATH is not None, 'needs Node.js + playwright')
    def test_browser_e2e_desktop_and_mobile_390(self):
        env = os.environ.copy()
        env['NODE_PATH'] = _PW_PATH
        shot_dir = os.environ.get('POKETACTICS_STUDIO_SCREENSHOT_DIR', '')
        cmd = [_NODE, str(ROOT / 'tests/frontend/build_studio_e2e.js'), self.base_url]
        if shot_dir:
            cmd.append(shot_dir)
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=150)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn('OK build_studio E2E', proc.stdout)


if __name__ == '__main__':
    unittest.main()
