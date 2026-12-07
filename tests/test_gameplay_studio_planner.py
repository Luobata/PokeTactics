"""Unit and HTTP API tests for PokeTactics Studio Planner:
1. Build feasibility Monte Carlo (real sim/shop, sim/economy, sim/arena_families)
2. Staged progression (Early / Mid / Final with transitions, graphs & priority picks)
3. Strength simulation vs real bot stage rosters (async jobs + replay fidelity)
4. Unified picker assets & enriched pool metadata.
"""
from __future__ import annotations

import copy
import json
import sys
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / 'sim', ROOT / 'tools' / 'acceptance', ROOT / 'tools' / 'mockups'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import playtest  # noqa: E402
import server as server_mod  # noqa: E402
import studio_build_graph  # noqa: E402
import studio_build_planner  # noqa: E402


def _preset(pid: str) -> dict:
    return copy.deepcopy(next(p for p in studio_build_graph.PRESET_BUILDS if p['id'] == pid))


class BuildFeasibilityTest(unittest.TestCase):
    def test_normal_vs_all_three_star_feasibility_and_determinism(self):
        normal_pack = _preset('wall_slam_6')
        for p in normal_pack['pieces']:
            if p['ref'].startswith('unit:'):
                # 1-cost units at 3★ or 2★, higher cost at 2★
                p['meta'] = {'star': 2}

        r1 = studio_build_planner.estimate_feasibility(normal_pack, trials=64, seed=2026, target_round=20)
        r2 = studio_build_planner.estimate_feasibility(normal_pack, trials=64, seed=2026, target_round=20)
        # Fixed-seed determinism (ignore wall-clock elapsed_ms)
        r1_cmp = {k: v for k, v in r1.items() if k != 'elapsed_ms'}
        r2_cmp = {k: v for k, v in r2.items() if k != 'elapsed_ms'}
        self.assertEqual(r1_cmp, r2_cmp)

        self.assertTrue(r1['ok'])
        self.assertFalse(r1['is_unrealistic'])
        self.assertIn(r1['grade'], ('easy', 'moderate'))
        self.assertIsNotNone(r1['median_round'])
        self.assertLessEqual(r1['median_round'], 22)
        self.assertGreaterEqual(r1['completion_rate_r24'], 0.75)
        self.assertTrue(r1['bottlenecks'])
        self.assertIn('sim/shop', r1['assumptions'])

        # Extreme unrealistic case: ALL 6 units at 3★
        all3_pack = _preset('wall_slam_6')
        for p in all3_pack['pieces']:
            if p['ref'].startswith('unit:'):
                p['meta'] = {'star': 3}

        r_all3 = studio_build_planner.estimate_feasibility(all3_pack, trials=64, seed=2026, target_round=20)
        self.assertTrue(r_all3['ok'])
        self.assertTrue(r_all3['is_unrealistic'])
        self.assertEqual(r_all3['grade'], 'unrealistic')
        self.assertLess(r_all3['completion_rate_r30'], 0.30)
        self.assertTrue(r_all3['warnings'], 'Expected overload/conflict warnings for all-3★ build')
        self.assertTrue(r_all3['bottlenecks'])
        # Top bottleneck should clearly attribute a high-cost 3★ unit (e.g. Tyranitar / Blissey / Steelix)
        top_bn = r_all3['bottlenecks'][0]
        self.assertEqual(top_bn['target_star'], 3)
        self.assertGreaterEqual(top_bn['cost'], 2)
        self.assertTrue(top_bn['reason'])

    def test_rule_impossibilities_flagged_immediately(self):
        # 1. Two legendaries in the same build (150 Mewtwo + 144 Articuno)
        pack_two_rare = {
            'schema_version': 1,
            'kind': 'build_pack',
            'id': 'two_rare',
            'name': '双传说测试',
            'pieces': [{'ref': 'unit:150', 'meta': {'star': 1}}, {'ref': 'unit:144', 'meta': {'star': 1}}],
        }
        res_rare = studio_build_planner.estimate_feasibility(pack_two_rare, trials=32, seed=2026)
        self.assertTrue(res_rare['is_unrealistic'])
        self.assertTrue(any('传说单位每队限 1 只' in h for h in res_rare['hard_issues']))

        # 2. Rare unit forced to 3★
        pack_rare3 = {
            'schema_version': 1,
            'kind': 'build_pack',
            'id': 'rare3',
            'name': '传说三星',
            'pieces': [{'ref': 'unit:150', 'meta': {'star': 3}}],
        }
        res_r3 = studio_build_planner.estimate_feasibility(pack_rare3, trials=32, seed=2026)
        self.assertTrue(res_r3['is_unrealistic'])
        self.assertTrue(any('不可升星' in h for h in res_r3['hard_issues']))

        # 3. Shared family pool overflow: 3 Eevee evolutions all at 3★ (need 27 > 22 copies!)
        pack_eevee = {
            'schema_version': 1,
            'kind': 'build_pack',
            'id': 'eevee3',
            'name': '伊布家族超池',
            'pieces': [
                {'ref': 'unit:134', 'meta': {'star': 3}},
                {'ref': 'unit:135', 'meta': {'star': 3}},
                {'ref': 'unit:136', 'meta': {'star': 3}},
            ],
        }
        res_eevee = studio_build_planner.estimate_feasibility(pack_eevee, trials=32, seed=2026)
        self.assertTrue(res_eevee['is_unrealistic'])
        self.assertTrue(any('共享同一家族卡池' in h for h in res_eevee['hard_issues']))


class StagedProgressionTest(unittest.TestCase):
    def test_generates_three_stages_with_transitions_synergy_graph_and_custom_edits(self):
        # High-cost build (4 units >= 3c) to force low-cost transition units in early stage
        pack = {
            'schema_version': 1,
            'kind': 'build_pack',
            'id': 'high_cost_wall',
            'name': '高费岩墙传说阵',
            'pieces': [
                {'ref': 'unit:68', 'meta': {'star': 2}},   # 1c Machamp
                {'ref': 'unit:76', 'meta': {'star': 2}},   # 1c Golem
                {'ref': 'unit:248', 'meta': {'star': 2}},  # 3c Tyranitar
                {'ref': 'unit:149', 'meta': {'star': 2}},  # 3c Dragonite
                {'ref': 'unit:131', 'meta': {'star': 2}},  # 3c Lapras
                {'ref': 'unit:150', 'meta': {'star': 1}},  # 5c Mewtwo (rare)
                {'ref': 'technique:roar'},
            ],
        }
        plan = studio_build_planner.generate_staged_plan(pack)
        self.assertTrue(plan['ok'])
        self.assertEqual(plan['stage_order'], ['early', 'mid', 'final'])

        early = plan['stages']['early']
        mid = plan['stages']['mid']
        final = plan['stages']['final']

        # Early units must obey early cost cap (<= 2) and include low-cost transition substitutes
        early_units = [p for p in early['pieces'] if p['ref'].startswith('unit:')]
        self.assertTrue(all(u['cost'] <= early['max_cost'] for u in early_units))
        self.assertTrue(any(u.get('transition') for u in early_units), 'Expected transition substitute(s) for high-cost units in early stage')
        self.assertTrue(early['priority_picks'], 'Expected priority core picks in early stage')
        self.assertIn('nodes', early['graph'])
        self.assertIn('edges', early['graph'])

        # Mid units obey mid cost cap (<= 3) and keep progression smooth
        mid_units = [p for p in mid['pieces'] if p['ref'].startswith('unit:')]
        self.assertTrue(all(u['cost'] <= mid['max_cost'] for u in mid_units))
        self.assertGreaterEqual(len(mid_units), len(early_units))

        # Final stage preserves all 6 final units + technique
        final_units = [p for p in final['pieces'] if p['ref'].startswith('unit:')]
        self.assertEqual(len(final_units), 6)
        self.assertTrue(final['established_links'])

        # Custom user edit on early stage is respected and marked edited=True
        custom_early = [
            {'ref': 'unit:68', 'star': 2},
            {'ref': 'unit:76', 'star': 1},
            {'ref': 'unit:40', 'star': 1},
        ]
        edited_plan = studio_build_planner.generate_staged_plan(pack, custom_stages={'early': custom_early})
        self.assertTrue(edited_plan['stages']['early']['edited'])
        self.assertFalse(edited_plan['stages']['mid']['edited'])
        self.assertEqual([p['ref'] for p in edited_plan['stages']['early']['pieces']], ['unit:68', 'unit:76', 'unit:40'])
        self.assertEqual(edited_plan['stages']['early']['pieces'][0]['star'], 2)


class StrengthSimulationAndReplayTest(unittest.TestCase):
    def test_wilson_ci_bounds(self):
        lo, hi = studio_build_planner.wilson_ci(9, 18)
        self.assertAlmostEqual((lo + hi) / 2, 0.5, delta=0.02)
        self.assertLess(lo, 0.5)
        self.assertGreater(hi, 0.5)
        self.assertEqual(studio_build_planner.wilson_ci(0, 0), (0.0, 0.0))

    def test_sync_strength_sim_determinism_chinese_labels_and_replay_fidelity(self):
        pack = _preset('wall_slam_6')
        res = studio_build_planner.run_strength_sim({
            'pack': pack,
            'stage': 'all',
            'opponent_filter': 'all',
            'battles_per_stage': 6,
            'seed': 2026,
        })
        self.assertTrue(res['ok'])
        self.assertEqual(res['total_battles'], 18)
        self.assertLess(res['elapsed_ms'], 25000.0)
        self.assertEqual([c['stage'] for c in res['curve']], ['early', 'mid', 'final'])

        for sid in ('early', 'mid', 'final'):
            st = res['stages'][sid]
            self.assertEqual(st['battles'], 6)
            self.assertGreaterEqual(st['win_rate'], 0.0)
            self.assertLessEqual(st['win_rate'], 1.0)
            self.assertLessEqual(st['ci_low'], st['win_rate'])
            self.assertGreaterEqual(st['ci_high'], st['win_rate'])
            self.assertTrue(st['unit_stats'])
            self.assertTrue(st['matches'])
            # No raw internal prefixes in mechanic labels
            for mc in st['mechanic_contributions']:
                self.assertNotIn('层:', mc['label'])
                self.assertFalse(mc['label'].startswith('res_'), f'Raw ledger key leaked: {mc["label"]}')

        # Replay fidelity: replaying a simulated final-stage match through playtest.run_playtest
        # MUST yield a valid playable script with the EXACT same winner!
        plan = studio_build_planner.generate_staged_plan(pack)
        final_pieces = plan['stages']['final']['pieces']
        sample_match = res['stages']['final']['matches'][0]
        replay = playtest.run_playtest({
            'schema_version': 1,
            'kind': 'playtest_request',
            'game': 'poketactics',
            'overrides': {},
            'build': {
                'schema_version': 2,
                'kind': 'build_pack',
                'id': 'replay_check',
                'name': '回放一致性校验',
                'pieces': [
                    {
                        'ref': p['ref'],
                        **(
                            {
                                'star': p.get('star', 2),
                                **{k: p[k] for k in ('route', 'technique', 'item', 'pos') if p.get(k) is not None},
                            }
                            if p['ref'].startswith('unit:')
                            else {}
                        ),
                    }
                    for p in final_pieces
                ],
            },
            'opponent': 'custom',
            'opponent_team': sample_match['opponent_team'],
            'terrain': sample_match['terrain'],
            'seed': sample_match['seed'],
            'compare': 'none',
            'use_formation': True,
            'include_script': True,
        })
        self.assertTrue(replay['ok'], replay.get('error'))
        self.assertIn('script', replay)
        expected_winner = 0 if sample_match['outcome'] == 'win' else (1 if sample_match['outcome'] == 'loss' else None)
        self.assertEqual(replay['highlights']['winner'], expected_winner)


class PlannerHttpEndpointsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(('127.0.0.1', 0), server_mod.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.base_url = f'http://127.0.0.1:{cls.port}'
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def _get(self, path: str) -> tuple[int, bytes, str]:
        with urlopen(self.base_url + path, timeout=15) as resp:
            return resp.status, resp.read(), resp.headers.get('Content-Type', '')

    def _post_json(self, path: str, body: dict) -> tuple[int, dict]:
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

    def test_picker_assets_enriched_pool_and_async_planner_endpoints(self):
        # 1. Picker static assets
        st_js, js_body, ct_js = self._get('/studio/assets/studio_picker.js')
        self.assertEqual(st_js, 200)
        self.assertIn('javascript', ct_js)
        self.assertIn(b'GameKitStudioPicker', js_body)

        st_css, css_body, ct_css = self._get('/studio/assets/studio_picker.css')
        self.assertEqual(st_css, 200)
        self.assertIn('css', ct_css)
        self.assertIn(b'gk-sheet-panel', css_body)

        # 2. Enriched pool metadata
        st_pool, pool_raw, _ = self._get('/api/studio/pool')
        self.assertEqual(st_pool, 200)
        pool_data = json.loads(pool_raw.decode('utf-8'))
        self.assertTrue(pool_data['opponent_archetypes'])
        self.assertEqual(set(pool_data['stage_defs'].keys()), {'early', 'mid', 'final'})
        units = [p for p in pool_data['pool']['pieces'] if p['kind'] == 'unit']
        self.assertEqual(len(units), 73)
        self.assertTrue(all(u['meta'].get('types_zh') and u['meta'].get('role_zh') for u in units))

        # 3. Feasibility endpoint
        pack = _preset('wall_slam_6')
        st_f, feas = self._post_json('/api/studio/feasibility', {'pack': pack, 'trials': 48, 'seed': 2026})
        self.assertEqual(st_f, 200)
        self.assertTrue(feas['ok'])
        self.assertIn('prob_by_round', feas)

        # 4. Stages endpoint
        st_s, stages = self._post_json('/api/studio/stages', {'pack': pack})
        self.assertEqual(st_s, 200)
        self.assertTrue(stages['ok'])
        self.assertEqual(stages['stage_order'], ['early', 'mid', 'final'])

        # 5. Async strength-sim job lifecycle (202 -> poll -> done)
        st_sim, started = self._post_json('/api/studio/strength-sim', {
            'pack': pack,
            'stage': 'final',
            'opponent_filter': 'all',
            'battles_per_stage': 6,
            'seed': 2026,
        })
        self.assertEqual(st_sim, 202)
        self.assertTrue(started['ok'])
        job_id = started['job_id']

        deadline = time.monotonic() + 25.0
        final_poll = None
        while time.monotonic() < deadline:
            st_p, raw_p, _ = self._get(f'/api/studio/strength-sim?job_id={job_id}')
            self.assertEqual(st_p, 200)
            poll = json.loads(raw_p.decode('utf-8'))
            if poll['status'] == 'done':
                final_poll = poll
                break
            self.assertNotEqual(poll['status'], 'error', poll.get('error'))
            time.sleep(0.15)
        self.assertIsNotNone(final_poll, 'Async strength-sim job timed out')
        self.assertEqual(final_poll['result']['total_battles'], 6)
        self.assertEqual(final_poll['pct'], 100)


if __name__ == '__main__':
    unittest.main()
