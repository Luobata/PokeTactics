"""Tests for PokeTactics Gameplay Studio Phase 3: per-effect FX recipe binding, fx-preview thumbnails, and replay playback."""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / 'sim', ROOT / 'tools' / 'acceptance', ROOT / 'tools' / 'mockups'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import playtest  # noqa: E402
import server as server_mod  # noqa: E402
import studio_specs  # noqa: E402


class FxLinkageAndReplayPlaybackTest(unittest.TestCase):
    def test_moment_specs_per_effect_binding_and_battle_renderer_recipe_playback(self):
        vocab = studio_specs.export_vocab()
        spec = studio_specs.export_signature(68, vocab)
        # Remove condition so Machamp fires reliably against dummy, and bind distinct recipes per effect
        spec['conditions'] = []
        spec['effects'][0]['fx'] = 'cat.control'
        spec['effects'][1]['fx'] = 'cat.execute'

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
        self.assertTrue(res['ok'], res.get('error'))
        self.assertGreater(res['highlights']['fires'], 0)

        moments = res['script'].get('moments') or {}
        self.assertIn('sig:68', moments)
        m = moments['sig:68']
        self.assertEqual(m.get('fx'), 'cat.control')
        self.assertEqual(m.get('fx_recipes'), ['cat.control', 'cat.execute'])
        self.assertEqual(len(m.get('effect_fx') or []), 2)
        self.assertEqual(m['effect_fx'][0]['do'], 'stun')
        self.assertEqual(m['effect_fx'][0]['fx'], 'cat.control')
        self.assertEqual(m['effect_fx'][1]['do'], 'dmg')
        self.assertEqual(m['effect_fx'][1]['fx'], 'cat.execute')

        # Verify in Node that battle_renderer.js compiles moment fx_recipes and emits real `op: "fx"` recipe items!
        vfx_core = json.loads((ROOT / 'assets' / 'vfx' / 'core.json').read_text(encoding='utf-8'))
        vfx_skills = json.loads((ROOT / 'assets' / 'vfx' / 'skills.json').read_text(encoding='utf-8'))
        first_fire_row = next(r for r in res['trace'] if r['key'] == 'sig:68' and r['result'] == 'fired')
        fire_t = float(first_fire_row.get('pt', first_fire_row['t']))

        node_probe = r"""
const fs = require('node:fs');
const payload = JSON.parse(fs.readFileSync(0, 'utf8'));
const PB = require(payload.rendererPath);
const pack = PB.mergePacks({ vfx: { core: payload.vfxCore, skills: payload.vfxSkills } });
const plan = PB.compile(payload.script, pack);
const moment = plan.moments.find((m) => m.fx_recipes && m.fx_recipes.length === 2);
if (!moment) throw new Error('Expected compiled moment with 2 bound fx_recipes');
const tFirst = moment.t + 0.03;
const tSecond = moment.t + 0.14 + 0.03;
const f1 = PB.frame(plan, tFirst, tFirst);
const f2 = PB.frame(plan, tSecond, tSecond);
const list1 = Array.isArray(f1) ? f1 : f1.items;
const list2 = Array.isArray(f2) ? f2 : f2.items;
const fxOps1 = list1.filter((it) => it.op === 'fx').length;
const fxOps2 = list2.filter((it) => it.op === 'fx').length;
const oldMomentOps = list1.filter((it) => it.op === 'moment').length;
console.log(JSON.stringify({ momentRecipes: moment.fx_recipes, fxOps1, fxOps2, oldMomentOps }));
"""
        proc = subprocess.run(
            ['node', '-e', node_probe],
            input=json.dumps({
                'rendererPath': str(ROOT / 'tools' / 'acceptance' / 'battle_renderer.js'),
                'vfxCore': vfx_core,
                'vfxSkills': vfx_skills,
                'script': res['script'],
                'fireT': fire_t,
            }),
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(proc.returncode, 0, f'Node renderer check failed:\n{proc.stdout}\n{proc.stderr}')
        out = json.loads(proc.stdout.strip())
        self.assertEqual(out['momentRecipes'], ['cat.control', 'cat.execute'])
        self.assertGreater(out['fxOps1'], 0, 'First bound effect recipe should emit real fx draw ops')
        self.assertGreater(out['fxOps2'], 0, 'Second bound effect recipe should emit real fx draw ops')

    def test_http_fx_catalog_and_fx_preview_thumbnail_endpoints(self):
        srv = server_mod.Server(('127.0.0.1', 0), server_mod.Handler)
        port = srv.server_address[1]
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/studio/fx-catalog', timeout=10) as resp:
                cat = json.loads(resp.read().decode('utf-8'))
            self.assertTrue(cat['ok'])
            self.assertGreaterEqual(cat['count'], 175)
            self.assertTrue(any(r['id'] == 'cat.execute' for r in cat['recipes']))

            with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/studio/fx-thumbnail?recipe=cat.execute', timeout=20) as resp:
                self.assertEqual(resp.headers.get('Content-Type'), 'image/png')
                png = resp.read()
            self.assertTrue(png.startswith(b'\x89PNG\r\n\x1a\n'))
            self.assertGreater(len(png), 500)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == '__main__':
    unittest.main()
