"""Tests for PokeTactics Gameplay Studio Phase 2: full pool export, build graph diagnostics, 6-unit playtest."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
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
import studio_build_graph  # noqa: E402
import studio_specs  # noqa: E402

GAME_KIT_ROOT = Path('/data00/home/yaochenghao/luobata/game-kit')


class BuildPoolAndGraphTest(unittest.TestCase):
    def test_full_pool_export_covers_units_techniques_items_and_passes_game_kit_schema(self):
        pool = studio_build_graph.export_build_pool()
        self.assertEqual(pool['schema_version'], 1)
        self.assertEqual(pool['kind'], 'build_pool')
        self.assertEqual(pool['game'], 'poketactics')

        by_kind = {}
        for p in pool['pieces']:
            by_kind[p['kind']] = by_kind.get(p['kind'], 0) + 1
        self.assertEqual(by_kind.get('unit'), 73)
        self.assertEqual(by_kind.get('technique'), 18)
        self.assertEqual(by_kind.get('item'), 43)
        self.assertEqual(len(pool['reactions']), 10)
        self.assertEqual(len(pool['existing_cores']), 73)
        self.assertIn('岩墙', pool['tokens'])
        self.assertIn('被挡住', pool['tokens']['岩墙'].get('implies', []))

        if (GAME_KIT_ROOT / 'tools' / 'validate-gameplay-schemas.ts').is_file():
            with tempfile.TemporaryDirectory() as td:
                pool_path = Path(td) / 'build-pool.json'
                pool_path.write_text(json.dumps(pool, ensure_ascii=False), encoding='utf-8')
                pack_path = Path(td) / 'build-pack.json'
                pack_path.write_text(
                    json.dumps(studio_build_graph.PRESET_BUILDS[0], ensure_ascii=False),
                    encoding='utf-8',
                )
                for fp in (pool_path, pack_path):
                    proc = subprocess.run(
                        ['npx', 'tsx', 'tools/validate-gameplay-schemas.ts', str(fp)],
                        cwd=str(GAME_KIT_ROOT),
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    self.assertEqual(proc.returncode, 0, f'Schema validation failed:\n{proc.stdout}\n{proc.stderr}')

    def test_missing_link_one_click_completion_and_eight_diagnostics(self):
        pool = studio_build_graph.export_build_pool()
        # Incomplete build: Machamp (needs 被挡住|受控) + Butterfree (island if nothing matches)
        pack = {
            'schema_version': 1,
            'kind': 'build_pack',
            'id': 'incomplete_wall',
            'name': '缺墙测试',
            'pieces': [{'ref': 'unit:68'}],
        }
        report = studio_build_graph.analyze_build_graph(pack, pool)
        diag = report['diagnostics']
        self.assertEqual(diag['buildType']['kind'], 'engine')
        missing = diag['missingLinks']
        self.assertTrue(len(missing) >= 1)
        wall_miss = next((m for m in missing if '被挡住' in m['token']), None)
        self.assertIsNotNone(wall_miss)
        cand_refs = [c['ref'] for c in wall_miss['candidates']]
        self.assertTrue(any(r in cand_refs for r in ('unit:76', 'unit:208', 'technique:stealth_rock')))

        # Add first recommended candidate and verify missing link closes!
        pack_fixed = {
            **pack,
            'pieces': [{'ref': 'unit:68'}, {'ref': cand_refs[0]}],
        }
        fixed = studio_build_graph.analyze_build_graph(pack_fixed, pool)
        remaining_wall = [m for m in fixed['diagnostics']['missingLinks'] if '被挡住' in m['token']]
        self.assertEqual(remaining_wall, [])
        self.assertIsNotNone(fixed['diagnostics']['core'])

    def test_six_unit_build_pack_enters_playtest_with_all_six_units_and_three_seeds(self):
        preset = studio_build_graph.PRESET_BUILDS[0]  # 6-unit wall_slam_6 + technique:roar
        req = {
            'schema_version': 1,
            'kind': 'playtest_request',
            'game': 'poketactics',
            'build': preset,
            'opponent': 'preset:wall_clash',
            'seeds': [7, 19, 42],
            'compare': 'baseline',
            'focus': ['sig:68'],
            'include_script': True,
        }
        res = playtest.run_playtest(req)
        self.assertTrue(res['ok'], res.get('error'))
        self.assertEqual(len(res.get('runs', [])), 3)
        team_a_units = [u for u in res['script']['units'] if u['team'] == 0]
        self.assertEqual(len(team_a_units), 6, 'All 6 units from Build Canvas must deploy on Team A')
        # Verify engine events (rock_wall / collision) appear in trace for edge-click filtering
        has_engine_trace = any(str(row.get('key', '')).startswith('engine:') for row in res['trace'])
        self.assertTrue(has_engine_trace, 'Expected arena_v4 rock_wall/collision events in playtest trace')

        # Validate playtest result against game-kit playtest.v1.schema.json
        if (GAME_KIT_ROOT / 'tools' / 'validate-gameplay-schemas.ts').is_file():
            with tempfile.TemporaryDirectory() as td:
                res_path = Path(td) / 'playtest-result.json'
                res_path.write_text(json.dumps(res, ensure_ascii=False), encoding='utf-8')
                proc = subprocess.run(
                    ['npx', 'tsx', 'tools/validate-gameplay-schemas.ts', str(res_path)],
                    cwd=str(GAME_KIT_ROOT),
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(proc.returncode, 0, f'playtest.v1 validation failed:\n{proc.stdout}\n{proc.stderr}')

    def test_http_pool_and_build_graph_endpoints(self):
        srv = server_mod.Server(('127.0.0.1', 0), server_mod.Handler)
        port = srv.server_address[1]
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/studio/pool', timeout=10) as resp:
                data = json.loads(resp.read().decode('utf-8'))
            self.assertTrue(data['ok'])
            self.assertEqual(len(data['pool']['pieces']), 134)
            self.assertGreaterEqual(len(data['presets']), 3)

            body = json.dumps({'pack': data['presets'][0]}).encode('utf-8')
            req = urllib.request.Request(
                f'http://127.0.0.1:{port}/api/studio/build-graph',
                data=body,
                headers={'Content-Type': 'application/json'},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                gdata = json.loads(resp.read().decode('utf-8'))
            self.assertTrue(gdata['ok'])
            self.assertIn('diagnostics', gdata['report'])
            self.assertIn('layout', gdata['report'])
            self.assertGreater(len(gdata['report']['edges']), 0)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == '__main__':
    unittest.main()
