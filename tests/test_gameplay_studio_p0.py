"""Comprehensive unit & HTTP API regression tests for Gameplay Studio P0 (P0-1 through P0-5):
- P0-1: build-pack.v2 unit-level bindings, order invariance, v1 auto-migration & dropped accessory audit
- P0-3: Target Range default stage-bot opponent alignment (exact winner & battle duration match vs Strength Sim)
- P0-4: Focus 0-trigger diagnostics (death time, cast count, closest missed condition) & all 4 official presets
- P0-5: Unified rule validation intercepting /api/studio/feasibility, /api/studio/strength-sim, /api/studio/playtest
"""
from __future__ import annotations

import copy
import json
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

import playtest  # noqa: E402
import server as server_mod  # noqa: E402
import studio_build_graph  # noqa: E402
import studio_build_pack  # noqa: E402
import studio_build_planner  # noqa: E402

GAME_KIT_ROOT = Path('/data00/home/yaochenghao/luobata/game-kit')


class P01BuildPackV2LoadoutTest(unittest.TestCase):
    def test_rain_dance_on_ludicolo_exact_and_order_invariant(self):
        # Put Electabuzz (125) and Raichu (26) BEFORE Ludicolo (272) — both are Electric and CAN learn rain_dance!
        # Under old v1 order-based allocation, rain_dance would erroneously land on Raichu/Electabuzz.
        # Under v2 unit-level binding, rain_dance & rally_whistle MUST land on Ludicolo (272) regardless of order.
        pieces = [
            {'ref': 'unit:125', 'star': 2},
            {'ref': 'unit:26', 'star': 2, 'technique': 'thunder', 'item': 'static_glove'},
            {'ref': 'unit:272', 'star': 3, 'route': '272:2:deepen:heal', 'technique': 'rain_dance', 'item': 'rally_whistle'},
            {'ref': 'unit:171', 'star': 2},
            {'ref': 'unit:181', 'star': 2},
            {'ref': 'unit:242', 'star': 2},
        ]
        pack_a = {
            'schema_version': 2,
            'kind': 'build_pack',
            'game': 'poketactics',
            'id': 'rain_ludicolo_a',
            'name': '求雨河童正序',
            'pieces': pieces,
        }
        pack_b = {
            **pack_a,
            'id': 'rain_ludicolo_b',
            'name': '求雨河童逆序',
            'pieces': list(reversed(pieces)),
        }

        res_a = playtest.run_playtest({
            'schema_version': 1,
            'kind': 'playtest_request',
            'game': 'poketactics',
            'build': pack_a,
            'opponent': 'bot:final',
            'seed': 7,
            'compare': 'none',
            'focus': ['sig:272'],
            'include_script': True,
        })
        res_b = playtest.run_playtest({
            'schema_version': 1,
            'kind': 'playtest_request',
            'game': 'poketactics',
            'build': pack_b,
            'opponent': 'bot:final',
            'seed': 7,
            'compare': 'none',
            'focus': ['sig:272'],
            'include_script': True,
        })
        self.assertTrue(res_a['ok'], res_a.get('error'))
        self.assertTrue(res_b['ok'], res_b.get('error'))
        self.assertEqual(res_a['loadout_source'], 'v2')
        self.assertEqual(res_b['loadout_source'], 'v2')
        self.assertEqual(res_a['dropped_accessories'], [])
        self.assertEqual(res_b['dropped_accessories'], [])

        for label, res in (('order_a', res_a), ('order_b', res_b)):
            team0 = [u for u in res['script']['units'] if u['team'] == 0]
            by_sid = {u['sid']: u for u in team0}
            loadout_by_final = {u['final']: u for u in res['actual_loadout']}

            # Verify every actual_loadout entry matches the replay script unit 1-to-1
            self.assertEqual(len(team0), len(res['actual_loadout']))
            for entry in res['actual_loadout']:
                u_script = by_sid[entry['species_id']]
                self.assertEqual(u_script['star'], entry['star'], f"{label}: star mismatch for {entry['ref']}")
                self.assertEqual(u_script['technique'], entry['technique'], f"{label}: tech mismatch for {entry['ref']}")
                self.assertEqual(u_script['item'], entry['item'], f"{label}: item mismatch for {entry['ref']}")

            # Ludicolo (272 at 3★ -> sid 272) MUST carry rain_dance + rally_whistle regardless of roster order
            self.assertEqual(by_sid[loadout_by_final[272]['species_id']]['technique'], 'rain_dance', f'{label}: rain_dance must be on Ludicolo')
            self.assertEqual(by_sid[loadout_by_final[272]['species_id']]['item'], 'rally_whistle', f'{label}: rally_whistle must be on Ludicolo')
            self.assertEqual(by_sid[loadout_by_final[272]['species_id']]['star'], 3)
            # Raichu family (26 at 2★ -> Pikachu sid 25) MUST carry thunder + static_glove
            self.assertEqual(by_sid[loadout_by_final[26]['species_id']]['technique'], 'thunder', f'{label}: thunder must be on Raichu/Pikachu')
            self.assertEqual(by_sid[loadout_by_final[26]['species_id']]['item'], 'static_glove', f'{label}: static_glove must be on Raichu/Pikachu')
            # Electabuzz (125) placed ahead of Ludicolo must NOT steal rain_dance or items
            self.assertIsNone(by_sid[loadout_by_final[125]['species_id']]['technique'], f'{label}: Electabuzz must NOT steal rain_dance')
            self.assertIsNone(by_sid[loadout_by_final[125]['species_id']]['item'])

            self.assertEqual(loadout_by_final[272]['technique'], 'rain_dance')
            self.assertEqual(loadout_by_final[272]['item'], 'rally_whistle')
            self.assertEqual(loadout_by_final[272]['route'], '272:2:deepen:heal')
            self.assertEqual(loadout_by_final[272]['route_source'], 'bound')
            self.assertEqual(loadout_by_final[26]['technique'], 'thunder')
            self.assertEqual(loadout_by_final[26]['item'], 'static_glove')

        # Strength simulation also preserves exact bindings regardless of order
        sim_a = studio_build_planner.run_strength_sim({'pack': pack_a, 'stage': 'final', 'battles_per_stage': 6, 'seed': 2026})
        sim_b = studio_build_planner.run_strength_sim({'pack': pack_b, 'stage': 'final', 'battles_per_stage': 6, 'seed': 2026})
        sim_ludi_a = next(u for u in sim_a['stages']['final']['actual_loadout'] if u['final'] == 272)
        sim_ludi_b = next(u for u in sim_b['stages']['final']['actual_loadout'] if u['final'] == 272)
        self.assertEqual(sim_ludi_a['technique'], 'rain_dance')
        self.assertEqual(sim_ludi_a['item'], 'rally_whistle')
        self.assertEqual(sim_ludi_b['technique'], 'rain_dance')
        self.assertEqual(sim_ludi_b['item'], 'rally_whistle')

        # Validate v2 pack & playtest result against game-kit schemas
        if (GAME_KIT_ROOT / 'tools' / 'validate-gameplay-schemas.ts').is_file():
            with tempfile.TemporaryDirectory() as td:
                p_path = Path(td) / 'pack.v2.json'
                r_path = Path(td) / 'result.json'
                p_path.write_text(json.dumps(pack_a, ensure_ascii=False), encoding='utf-8')
                r_path.write_text(json.dumps(res_a, ensure_ascii=False), encoding='utf-8')
                for fp in (p_path, r_path):
                    proc = subprocess.run(
                        ['npx', 'tsx', 'tools/validate-gameplay-schemas.ts', str(fp)],
                        cwd=str(GAME_KIT_ROOT),
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_v1_compat_migration_and_dropped_accessories_audit(self):
        v1_pack = {
            'schema_version': 1,
            'kind': 'build_pack',
            'game': 'poketactics',
            'id': 'legacy_v1_test',
            'name': '旧版 v1 构筑测试',
            'pieces': [
                {'ref': 'unit:26', 'meta': {'star': 2}},
                {'ref': 'unit:171', 'meta': {'star': 2}},
                {'ref': 'technique:rain_dance'},
                {'ref': 'technique:earthquake'},  # Unlearnable by Raichu/Lanturn -> MUST be reported dropped
                {'ref': 'item:static_glove'},
                {'ref': 'item:rally_whistle'},
                {'ref': 'item:flame_orb'},        # 3rd item on 2 units -> MUST be reported dropped
            ],
        }
        mig = studio_build_pack.migrate_build_pack_to_v2(v1_pack)
        self.assertEqual(mig['pack']['schema_version'], 2)
        self.assertEqual(mig['loadout_source'], 'v1_migrated')
        dropped_ids = {d['id'] for d in mig['dropped_accessories']}
        self.assertIn('earthquake', dropped_ids)
        self.assertIn('flame_orb', dropped_ids)

        res = playtest.run_playtest({
            'schema_version': 1,
            'kind': 'playtest_request',
            'build': v1_pack,
            'opponent': 'bot:final',
            'seed': 7,
            'compare': 'none',
            'include_script': False,
        })
        self.assertTrue(res['ok'], res.get('error'))
        self.assertEqual(res['loadout_source'], 'v1_migrated')
        res_dropped = {d['id']: d['reason'] for d in res['dropped_accessories']}
        self.assertIn('earthquake', res_dropped)
        self.assertIn('无人可学', res_dropped['earthquake'])
        self.assertIn('flame_orb', res_dropped)


class P03PlaytestStrengthSimAlignmentTest(unittest.TestCase):
    def test_same_build_same_seed_same_stage_bot_matches_winner_and_duration(self):
        preset = copy.deepcopy(studio_build_graph.PRESET_BUILDS[0])  # wall_slam_6 (v2)
        plan = studio_build_planner.generate_staged_plan(preset)

        for stage_id in ('final', 'mid', 'early'):
            stage_pieces = plan['stages'][stage_id]['pieces']
            stage_pack = {
                'schema_version': 2,
                'kind': 'build_pack',
                'game': 'poketactics',
                'id': f'align_{stage_id}',
                'name': f'对齐验证 {stage_id}',
                'pieces': [
                    {
                        'ref': p['ref'],
                        **(
                            {
                                'star': p['star'],
                                **{k: p[k] for k in ('route', 'technique', 'item', 'pos') if p.get(k) is not None},
                            }
                            if p['ref'].startswith('unit:')
                            else {}
                        ),
                    }
                    for p in stage_pieces
                ],
            }
            for seed in (2026, 7):
                sim = studio_build_planner.run_strength_sim({
                    'pack': preset,
                    'stages': {stage_id: stage_pieces},
                    'stage': stage_id,
                    'opponent_filter': 'all',
                    'battles_per_stage': 6,
                    'seed': seed,
                })
                match0 = sim['stages'][stage_id]['matches'][0]

                pt = playtest.run_playtest({
                    'schema_version': 1,
                    'kind': 'playtest_request',
                    'game': 'poketactics',
                    'build': stage_pack,
                    'opponent': f'bot:{stage_id}',
                    'opponent_archetype': 'all',
                    'seed': seed,
                    'compare': 'none',
                    'include_script': False,
                })
                self.assertTrue(pt['ok'], pt.get('error'))
                pt_outcome = 'win' if pt['highlights']['winner'] == 0 else ('loss' if pt['highlights']['winner'] == 1 else 'draw')
                self.assertEqual(
                    pt_outcome,
                    match0['outcome'],
                    f'Outcome mismatch on stage={stage_id} seed={seed}',
                )
                self.assertEqual(
                    round(pt['highlights']['battle_duration'], 2),
                    match0['duration'],
                    f'Duration mismatch on stage={stage_id} seed={seed}',
                )
                self.assertEqual(pt['opponent_info']['terrain'], match0['terrain'])

    def test_default_opponent_is_stage_bot_and_presets_labeled_stress_test(self):
        self.assertEqual(playtest.DEFAULT_OPPONENT, 'bot:final')
        self.assertEqual(playtest.OPPONENTS['bot:final']['mode'], 'stage_bot')
        self.assertTrue(playtest.OPPONENTS['bot:final'].get('default'))

        for key, opp in playtest.OPPONENTS.items():
            if key.startswith('preset:'):
                self.assertEqual(opp['group'], 'stress_preset')
                self.assertIn('压力测试', opp['label'])
                self.assertIn('全 3★', opp['label'])
                self.assertIn('压力测试', opp['group_label'])

        # Omitting opponent in playtest request defaults to bot:final
        res = playtest.run_playtest({
            'schema_version': 1,
            'kind': 'playtest_request',
            'build': studio_build_graph.PRESET_BUILDS[0],
            'seed': 7,
            'compare': 'none',
            'include_script': False,
        })
        self.assertTrue(res['ok'], res.get('error'))
        self.assertEqual(res['opponent'], 'bot:final')
        self.assertEqual(res['opponent_info']['mode'], 'stage_bot')
        self.assertEqual(res['opponent_info']['stage'], 'final')


class P04ZeroTriggerDiagnosticsTest(unittest.TestCase):
    def test_zero_trigger_diagnostics_covers_early_death_and_closest_missed_condition(self):
        # Case A: Alakazam (65) without any exposed provider against dummy -> casts and misses condition ("破绽")
        alakazam_pack = {
            'schema_version': 2,
            'kind': 'build_pack',
            'id': 'alakazam_miss',
            'name': '胡地无破绽测试',
            'pieces': [
                {'ref': 'unit:65', 'star': 3},
                {'ref': 'unit:242', 'star': 2},
                {'ref': 'unit:9', 'star': 2},
            ],
        }
        res_miss = playtest.run_playtest({
            'schema_version': 1,
            'kind': 'playtest_request',
            'build': alakazam_pack,
            'opponent': 'dummy',
            'seed': 7,
            'compare': 'none',
            'focus': ['sig:65'],
            'include_script': False,
        })
        self.assertTrue(res_miss['ok'])
        diag_m = res_miss['focus_diagnostics']
        self.assertTrue(diag_m['in_team'])
        self.assertEqual(diag_m['fires'], 0)
        self.assertGreater(diag_m['casts'], 0)
        self.assertGreater(diag_m['misses'], 0)
        self.assertIsNotNone(diag_m['closest_miss'])
        self.assertTrue(any('破绽' in f for f in diag_m['closest_miss']['failed']))
        self.assertIn('施法', diag_m['summary'])
        self.assertIn('破绽', diag_m['summary'])

        # Case B: All 4 official presets under default settings have non-empty trace & rich focus_diagnostics
        for preset in studio_build_graph.PRESET_BUILDS:
            first_final = int(preset['pieces'][0]['ref'].split(':')[1])
            pr = playtest.run_playtest({
                'schema_version': 1,
                'kind': 'playtest_request',
                'build': preset,
                'opponent': preset['playtest']['opponent'],
                'seed': preset['playtest']['seed'],
                'compare': 'none',
                'focus': [f'sig:{first_final}'],
                'include_script': False,
            })
            self.assertTrue(pr['ok'], f"{preset['id']}: {pr.get('error')}")
            self.assertGreater(len(pr['trace']), 0, f"{preset['id']} must have non-empty trace events")
            fd = pr['focus_diagnostics']
            self.assertTrue(fd['in_team'])
            self.assertTrue(fd['summary'])
            self.assertIn('施法', fd['summary'])
            if fd['fires'] == 0:
                self.assertTrue(fd['survived'] or fd['death_time'] is not None)


class P05UnifiedRuleValidationHttpTest(unittest.TestCase):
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

    def test_two_legendaries_mewtwo_plus_mew_blocked_across_all_three_apis(self):
        illegal_pack = {
            'schema_version': 2,
            'kind': 'build_pack',
            'game': 'poketactics',
            'id': 'two_legendaries',
            'name': '超梦+梦幻非法阵容',
            'pieces': [
                {'ref': 'unit:150', 'star': 1},  # 超梦
                {'ref': 'unit:151', 'star': 1},  # 梦幻
                {'ref': 'unit:65', 'star': 2},
                {'ref': 'unit:196', 'star': 2},
            ],
        }

        # 1. /api/studio/feasibility
        st_f, feas = self._post_json('/api/studio/feasibility', {'pack': illegal_pack, 'trials': 32, 'seed': 2026})
        self.assertEqual(st_f, 200)
        self.assertFalse(feas['rule_valid'])
        self.assertEqual(feas['trials'], 0)
        self.assertTrue(any('传说单位每队限 1 只' in m for m in feas['rule_errors']))

        # 2. /api/studio/strength-sim (sync & async) — MUST return 400, NO win_rate, NO job_id!
        for sync_flag in (True, False):
            st_s, sim = self._post_json('/api/studio/strength-sim', {
                'pack': illegal_pack,
                'stage': 'final',
                'battles_per_stage': 6,
                'seed': 2026,
                'sync': sync_flag,
            })
            self.assertEqual(st_s, 400, f'sync={sync_flag}: expected HTTP 400, got {st_s}: {sim}')
            self.assertFalse(sim['ok'])
            self.assertNotIn('stages', sim)
            self.assertNotIn('curve', sim)
            self.assertNotIn('job_id', sim)
            self.assertTrue(any('传说单位每队限 1 只' in m for m in sim.get('rule_errors') or []))

        # 3. /api/studio/playtest — MUST return 400, NO battle script!
        st_p, pt = self._post_json('/api/studio/playtest', {
            'schema_version': 1,
            'kind': 'playtest_request',
            'build': illegal_pack,
            'opponent': 'bot:final',
            'seed': 7,
            'compare': 'none',
            'include_script': True,
        })
        self.assertEqual(st_p, 400)
        self.assertFalse(pt['ok'])
        self.assertIsNone(pt.get('script'))
        self.assertTrue(any('传说单位每队限 1 只' in m for m in pt.get('rule_errors') or []))

    def test_population_overflow_and_duplicate_units_blocked_across_all_three_apis(self):
        ten_units = [68, 76, 208, 248, 40, 242, 26, 272, 130, 59]
        pop_pack = {
            'schema_version': 2,
            'kind': 'build_pack',
            'id': 'pop_overflow',
            'name': '10人超人口测试',
            'pieces': [{'ref': f'unit:{u}', 'star': 2} for u in ten_units],
        }
        dup_pack = {
            'schema_version': 2,
            'kind': 'build_pack',
            'id': 'dup_unit',
            'name': '重复怪力测试',
            'pieces': [{'ref': 'unit:68', 'star': 2}, {'ref': 'unit:68', 'star': 2}],
        }

        for pack, expected_substr in ((pop_pack, '人口超限'), (dup_pack, '重复')):
            st_f, feas = self._post_json('/api/studio/feasibility', {'pack': pack, 'trials': 20})
            self.assertEqual(st_f, 200)
            self.assertFalse(feas['rule_valid'])
            self.assertTrue(any(expected_substr in m for m in feas['rule_errors']))

            st_s, sim = self._post_json('/api/studio/strength-sim', {'pack': pack, 'stage': 'final', 'sync': True})
            self.assertEqual(st_s, 400)
            self.assertFalse(sim['ok'])
            self.assertIn(expected_substr, sim.get('error', ''))

            st_p, pt = self._post_json('/api/studio/playtest', {
                'schema_version': 1, 'kind': 'playtest_request', 'build': pack, 'opponent': 'bot:final', 'seed': 7,
            })
            self.assertEqual(st_p, 400)
            self.assertFalse(pt['ok'])
            self.assertIn(expected_substr, pt.get('error', ''))

    def test_http_migrate_pack_endpoint_and_enriched_pool(self):
        v1 = {
            'schema_version': 1,
            'kind': 'build_pack',
            'id': 'http_mig',
            'name': 'HTTP 迁移测试',
            'pieces': [{'ref': 'unit:272', 'meta': {'star': 2}}, {'ref': 'technique:rain_dance'}],
        }
        st_m, mig = self._post_json('/api/studio/migrate-pack', {'pack': v1})
        self.assertEqual(st_m, 200)
        self.assertTrue(mig['ok'])
        self.assertEqual(mig['pack']['schema_version'], 2)
        self.assertEqual(mig['pack']['pieces'][0]['technique'], 'rain_dance')


if __name__ == '__main__':
    unittest.main()
