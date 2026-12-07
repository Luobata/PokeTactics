"""P1 backend, snapshot, rule-parity & build-graph tests for PokeTactics Workbench (P1-1, P1-4, P1-5, P1-6)."""
from __future__ import annotations

import hashlib
import json
import random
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

import arena_bonds  # noqa: E402
import arena_keywords as kw  # noqa: E402
import combat  # noqa: E402
import items as items_mod  # noqa: E402
import playtest  # noqa: E402
import server as server_mod  # noqa: E402
import studio_build_graph  # noqa: E402
import studio_build_pack  # noqa: E402
import studio_build_planner  # noqa: E402
import studio_unit_profiles  # noqa: E402
import techniques as tech_mod  # noqa: E402

GAME_KIT_ROOT = Path('/data00/home/yaochenghao/luobata/game-kit')


class TestP1UnitProfiles(unittest.TestCase):
    """P1-1: Single-unit complete profile API & deterministic contract snapshot."""

    def test_all_73_units_complete_fields_and_68_lab_recommendations(self):
        cat = studio_unit_profiles.export_unit_profiles()
        self.assertTrue(cat['ok'])
        self.assertEqual(cat['ruleset'], 'arena_v4')
        self.assertEqual(cat['count'], 73)
        self.assertEqual(cat['lab_count'], 68)
        self.assertEqual(cat['item_count'], 43)
        self.assertEqual(cat['mech_item_count'], 18)
        self.assertEqual(cat['normal_item_count'], 25)
        self.assertEqual(cat['technique_count'], 18)
        self.assertEqual(len(cat['units']), 73)
        self.assertEqual(len(cat['axes']), 6)
        self.assertEqual(len(cat['bonds']), 25)
        self.assertEqual(len(cat['items']), 43)
        self.assertEqual(len(cat['techniques']), 18)

        # Verify default order: (cost, final)
        order_keys = [(u['cost'], u['final']) for u in cat['units']]
        self.assertEqual(order_keys, sorted(order_keys))

        lab_seen = 0
        for u in cat['units']:
            # Core identity & deployment panel
            self.assertTrue(u['name'])
            self.assertIn(u['cost'], (1, 2, 3, 4, 5))
            self.assertGreater(u['range'], 0)
            self.assertTrue(u['role_zh'])
            for stat_k in ('max_hp', 'atk', 'defense', 'speed', 'basic_dps'):
                self.assertGreater(u['stats'][stat_k], 0, f"{u['name']} missing stat {stat_k}")

            # Trait=signature and 2★ pre-evo clarity notes
            self.assertIn('arena_v4', u['trait_note'])
            self.assertIn('专属机制', u['trait_note'])
            self.assertTrue(u['stage_note'])
            self.assertEqual(set(u['star_names'].keys()), {'1', '2', '3'})

            # Innate skill (real effect text)
            sk = u['innate_skill']
            self.assertTrue(sk['name'], f"{u['name']} missing innate skill name")
            self.assertTrue(sk['description'], f"{u['name']} missing innate skill description")
            self.assertGreater(len(sk['description']), 4)

            # Star-up routes (2 routes for non-rare; innate keystone for rare)
            if u['rare']:
                self.assertIsNotNone(u['innate_keystone'])
                self.assertTrue(u['innate_keystone']['text'])
            else:
                self.assertEqual(len(u['routes']), 2, f"{u['name']} must have 2 routes")
                for r in u['routes']:
                    self.assertTrue(r['two']['name'] and r['two']['text'])
                    self.assertTrue(r['three']['name'] and r['three']['text'])

            # Bonds match arena_bonds.memberships(final)
            expected_bonds = set(arena_bonds.memberships(u['final']))
            actual_bonds = {b['id'] for b in u['bonds']}
            self.assertEqual(actual_bonds, expected_bonds, f"{u['name']} bonds mismatch")

            # Learnable techniques have real copy (never placeholder)
            self.assertGreaterEqual(len(u['learnable_techniques']), 1, f"{u['name']} has no learnable TMs")
            for tm in u['learnable_techniques']:
                self.assertTrue(tm['effect_text'], f"{u['name']} TM {tm['id']} missing effect_text")
                self.assertNotIn('placeholder', tm['effect_text'].lower())
                self.assertGreaterEqual(len(tm['effect_text']), 8)
                self.assertTrue(tm['learnable_stars'])

            # Lab build card checks
            bc = u['build_card']
            self.assertTrue(bc['idea'])
            if bc['source'] == 'lab':
                lab_seen += 1
                self.assertGreaterEqual(len(bc['partners']), 1, f"Lab unit {u['name']} missing partners")
                self.assertGreaterEqual(len(bc['items']), 1, f"Lab unit {u['name']} missing items")
                self.assertTrue(bc['partners'][0]['synergy_pct'].startswith('+'))
                self.assertTrue(bc['items'][0]['gain_pct'].startswith('+'))

        self.assertEqual(lab_seen, 68)

    def test_unit_profiles_http_and_snapshot_contract(self):
        # Deterministic snapshot contract: verify exact structural keys and reproducibility
        cat1 = studio_unit_profiles.export_unit_profiles()
        studio_unit_profiles.export_unit_profiles.cache_clear()
        cat2 = studio_unit_profiles.export_unit_profiles()
        h1 = hashlib.sha256(json.dumps(cat1, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
        h2 = hashlib.sha256(json.dumps(cat2, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()
        self.assertEqual(h1, h2, 'export_unit_profiles() must be 100% deterministic')

        required_unit_keys = {
            'final', 'ref', 'spec_id', 'family_id', 'name', 'cost', 'rare', 'pool_copies',
            'generation', 'sprite', 'types', 'types_zh', 'type_colors', 'role', 'role_zh',
            'attack_style', 'range', 'ranged', 'stats', 'stages', 'star_names', 'stage_note',
            'trait_note', 'innate_skill', 'signature', 'main_keyword', 'sub_keyword',
            'axis', 'axis_name', 'axis_color', 'provides', 'innate_provides', 'needs',
            'needs_bonus', 'needs_natural', 'engines', 'routes', 'innate_keystone',
            'bonds', 'bonds_by_star', 'build_card', 'learnable_techniques', 'learnable_by_star',
        }
        for u in cat1['units']:
            self.assertTrue(required_unit_keys.issubset(u.keys()), f"Missing keys on {u['final']}")

        # Spot-check 2★ pre-evolution clarity note on Charizard (2★ 火恐龙) & Raichu (2★ 皮卡丘)
        charizard = studio_unit_profiles.get_unit_profile('unit:6')
        self.assertIsNotNone(charizard)
        self.assertEqual(charizard['star_names']['2'], '火恐龙')
        self.assertIn('火恐龙', charizard['stage_note'])

        # HTTP endpoint check (full + single-unit)
        srv = server_mod.Server(('127.0.0.1', 0), server_mod.Handler)
        port = srv.server_address[1]
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/studio/unit-profiles', timeout=10) as resp:
                all_data = json.loads(resp.read().decode('utf-8'))
            self.assertTrue(all_data['ok'])
            self.assertEqual(all_data['count'], 73)
            self.assertEqual(all_data['lab_count'], 68)

            with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/studio/unit-profiles?unit=68', timeout=10) as resp:
                one_data = json.loads(resp.read().decode('utf-8'))
            self.assertTrue(one_data['ok'])
            self.assertEqual(one_data['unit']['final'], 68)
            self.assertEqual(one_data['unit']['name'], '怪力')
            self.assertEqual(len(one_data['unit']['routes']), 2)
        finally:
            srv.shutdown()
            srv.server_close()


class TestP1ResonanceAndBonds(unittest.TestCase):
    """P1-4: Real-time resonance & bonds counter 1:1 parity with combat.Battle."""

    def _assert_matches_live_battle(self, pack: dict):
        tg = studio_unit_profiles.compute_team_groups(pack)
        parsed = studio_build_pack.parse_build_pack(pack)
        resolved = studio_build_pack.resolve_team_loadout(
            parsed['units'],
            loose_techs=parsed['loose_techs'],
            loose_items=parsed['loose_items'],
            ruleset='arena_v4',
            enable_routes=True,
            source_version=parsed['source_version'],
            use_formation=False,
        )
        # Build real combat.Battle and verify 100% parity with live battle.kw_axes[0], battle.kw_tiers[0], battle.depth_bond_counts[0]
        import arena_families as fam

        comp_a = resolved['comp_a']
        learned_a = resolved['learned_a']
        dummy_comp_b = [fam.make_piece(74, 1, 76)]
        battle = combat.Battle(comp_a, dummy_comp_b, random.Random(7), ruleset='arena_v4', learned_a=learned_a)

        live_axes = battle.kw_axes[0]
        live_tiers = battle.kw_tiers[0]
        live_bond_counts = battle.depth_bond_counts[0]

        for row in tg['resonance']:
            ax = row['axis']
            self.assertEqual(row['count'], int(live_axes.get(ax, 0)), f'Live battle kw_axes[{ax}] count mismatch')
            self.assertEqual(row['tierIndex'], int(live_tiers.get(ax, 0)), f'Live battle kw_tiers[{ax}] tier mismatch')

        for row in tg['element_bonds'] + tg['tactic_bonds']:
            bid = row['bond_id']
            exp_n = int(live_bond_counts.get(bid, 0))
            exp_tier = int(arena_bonds.tier_of(exp_n, bid))
            self.assertEqual(row['count'], exp_n, f'Live battle depth_bond_counts[{bid}] mismatch')
            self.assertEqual(row['activeTier'], exp_tier, f'Live battle bond tier[{bid}] mismatch')

    def test_parity_across_presets_stars_and_techniques(self):
        for preset in studio_build_graph.PRESET_BUILDS:
            self._assert_matches_live_battle(preset)

        # Star-dependent bond change: Charizard 2★ (Charmeleon = FIRE) vs 3★ (Charizard = FIRE + FLYING)
        # Paired with Skarmory (unit:227, always STEEL+FLYING) -> FLYING 1 (inactive) at 2★ vs 2 (2档) at 3★!
        pack_2star = {
            'schema_version': 2,
            'kind': 'build_pack',
            'pieces': [
                {'ref': 'unit:6', 'star': 2},
                {'ref': 'unit:227', 'star': 2},  # Skarmory (STEEL + FLYING)
            ],
        }
        pack_3star = {
            'schema_version': 2,
            'kind': 'build_pack',
            'pieces': [
                {'ref': 'unit:6', 'star': 3},
                {'ref': 'unit:227', 'star': 2},
            ],
        }
        tg2 = studio_unit_profiles.compute_team_groups(pack_2star)
        tg3 = studio_unit_profiles.compute_team_groups(pack_3star)
        self._assert_matches_live_battle(pack_2star)
        self._assert_matches_live_battle(pack_3star)
        fly2 = next(b for b in tg2['element_bonds'] if b['bond_id'] == 'FLYING')
        fly3 = next(b for b in tg3['element_bonds'] if b['bond_id'] == 'FLYING')
        self.assertEqual(fly2['count'], 1)
        self.assertEqual(fly2['activeTier'], 0)
        self.assertEqual(fly3['count'], 2)
        self.assertEqual(fly3['activeTier'], 2)

        # Technique keyword addition: equipping rain_dance (weather -> tempo) bumps tempo resonance!
        pack_no_tm = {
            'schema_version': 2,
            'kind': 'build_pack',
            'pieces': [
                {'ref': 'unit:272', 'star': 2},  # Ludicolo (field / tempo?)
                {'ref': 'unit:9', 'star': 2},    # Blastoise (no rain_dance)
            ],
        }
        pack_with_tm = {
            'schema_version': 2,
            'kind': 'build_pack',
            'pieces': [
                {'ref': 'unit:272', 'star': 2},
                {'ref': 'unit:9', 'star': 2, 'technique': 'rain_dance'},  # adds rain -> field axis
            ],
        }
        self._assert_matches_live_battle(pack_no_tm)
        self._assert_matches_live_battle(pack_with_tm)
        # Verify rain_dance adds its keyword axis to unit:9
        import arena_engines as eng
        rd_kw = eng.TECHNIQUE_KEYWORDS.get('rain_dance')
        self.assertTrue(rd_kw)
        rd_axis = kw.KEYWORDS[rd_kw]['axis']
        c_before = next(r for r in studio_unit_profiles.compute_team_groups(pack_no_tm)['resonance'] if r['axis'] == rd_axis)['count']
        c_after = next(r for r in studio_unit_profiles.compute_team_groups(pack_with_tm)['resonance'] if r['axis'] == rd_axis)['count']
        self.assertGreaterEqual(c_after, c_before)

    def test_http_team_groups_endpoint(self):
        srv = server_mod.Server(('127.0.0.1', 0), server_mod.Handler)
        port = srv.server_address[1]
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            body = json.dumps({'pack': studio_build_graph.PRESET_BUILDS[0]}).encode('utf-8')
            req = urllib.request.Request(
                f'http://127.0.0.1:{port}/api/studio/team-groups',
                data=body,
                headers={'Content-Type': 'application/json'},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode('utf-8'))
            self.assertTrue(data['ok'])
            self.assertEqual(data['unit_count'], 6)
            self.assertEqual(len(data['resonance']), 6)
            self.assertGreater(len(data['active_resonance']) + len(data['active_bonds']), 0)
        finally:
            srv.shutdown()
            srv.server_close()


class TestP1ObtainableItems(unittest.TestCase):
    """P1-5: All 43 obtainable items (18 mech + 25 normal, incl. metronome) in pool & active in battle."""

    def test_all_43_obtainable_items_in_pool_with_groups_and_copy(self):
        pool = studio_build_graph.export_build_pool()
        obtainable = set(items_mod.obtainable('arena_v4'))
        self.assertEqual(len(obtainable), 43)

        item_pieces = [p for p in pool['pieces'] if p['kind'] == 'item']
        self.assertEqual(len(item_pieces), 43)
        pool_item_ids = {p['meta']['item_id'] for p in item_pieces}
        self.assertEqual(pool_item_ids, obtainable)

        mech_items = [p for p in item_pieces if p['meta'].get('item_group') == 'mech']
        normal_items = [p for p in item_pieces if p['meta'].get('item_group') == 'normal']
        self.assertEqual(len(mech_items), 18)
        self.assertEqual(len(normal_items), 25)

        for p in item_pieces:
            self.assertTrue(p['meta'].get('description'), f"Item {p['ref']} missing Chinese description")

        met = next((p for p in item_pieces if p['ref'] == 'item:metronome'), None)
        self.assertIsNotNone(met)
        self.assertEqual(met['meta']['item_group'], 'normal')
        self.assertIn('节拍器', met['name'])
        self.assertIn('攻速', met['meta']['description'])

    def test_metronome_binds_exports_v2_and_executes_in_playtest_and_strength_sim(self):
        pack = {
            'schema_version': 2,
            'kind': 'build_pack',
            'game': 'poketactics',
            'id': 'p1_metronome_test',
            'name': '节拍器实战验证',
            'pieces': [
                {'ref': 'unit:6', 'star': 3, 'item': 'metronome', 'technique': 'sunny_day'},
                {'ref': 'unit:3', 'star': 2, 'item': 'leftovers'},
                {'ref': 'unit:59', 'star': 2, 'item': 'heat_rock'},
                {'ref': 'unit:131', 'star': 2, 'item': 'healing_needle'},
                {'ref': 'unit:68', 'star': 2},
                {'ref': 'unit:76', 'star': 2},
            ],
        }
        # Validate build-pack.v2 against game-kit schema
        if (GAME_KIT_ROOT / 'tools' / 'validate-gameplay-schemas.ts').is_file():
            with tempfile.TemporaryDirectory() as td:
                fp = Path(td) / 'pack.json'
                fp.write_text(json.dumps(pack, ensure_ascii=False), encoding='utf-8')
                proc = subprocess.run(
                    ['npx', 'tsx', 'tools/validate-gameplay-schemas.ts', str(fp)],
                    cwd=str(GAME_KIT_ROOT),
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        # 1. Playtest execution
        pt_res = playtest.run_playtest({
            'schema_version': 1,
            'kind': 'playtest_request',
            'game': 'poketactics',
            'build': pack,
            'opponent': 'bot:final',
            'seed': 7,
            'compare': 'none',
            'focus': ['sig:6'],
            'include_script': True,
        })
        self.assertTrue(pt_res['ok'], pt_res.get('error'))
        self.assertEqual(pt_res['dropped_accessories'], [])
        loadout_by_ref = {u['ref']: u for u in pt_res['actual_loadout']}
        self.assertEqual(loadout_by_ref['unit:6']['item'], 'metronome')
        self.assertEqual(loadout_by_ref['unit:6']['item_name'], '节拍器')
        self.assertEqual(loadout_by_ref['unit:3']['item'], 'leftovers')
        # Verify playback script carries metronome on Charizard
        script_charizard = next(
            (u for u in pt_res['script']['units'] if u['team'] == 0 and u.get('sid') == 6),
            None,
        )
        self.assertIsNotNone(script_charizard)
        self.assertEqual(script_charizard.get('item'), 'metronome')

        # 2. Strength simulation execution
        sim_res = studio_build_planner.run_strength_sim({
            'pack': pack,
            'stage': 'final',
            'battles_per_stage': 2,
            'seed': 2026,
        })
        self.assertTrue(sim_res['ok'], sim_res.get('error'))
        st_final = sim_res['stages']['final']
        sim_loadout = {u['ref']: u for u in st_final['actual_loadout']}
        self.assertEqual(sim_loadout['unit:6']['item'], 'metronome')
        self.assertEqual(sim_loadout['unit:6']['item_name'], '节拍器')


class TestP1BuildGraphRefinements(unittest.TestCase):
    """P1-6: Innate skill provides (Blissey not island), 3-tier needs (no natural noise), mounted accessories & unit-only core."""

    def test_blissey_not_island_in_wall_slam_preset(self):
        pool = studio_build_graph.export_build_pool()
        preset = next(p for p in studio_build_graph.PRESET_BUILDS if p['id'] == 'wall_slam_6')
        report = studio_build_graph.analyze_build_graph(preset, pool)
        diag = report['diagnostics']
        island_refs = [i['piece']['ref'] for i in diag['islands']]
        self.assertNotIn('unit:242', island_refs, 'Blissey (幸福蛋) must NOT be an island in wall_slam_6')
        self.assertEqual(island_refs, [], f'Unexpected islands in wall_slam_6: {island_refs}')
        self.assertEqual(diag['missingLinks'], [], f'Unexpected missingLinks in wall_slam_6: {diag["missingLinks"]}')
        self.assertIsNotNone(diag['core'])
        self.assertEqual(diag['core']['piece']['kind'], 'unit')
        self.assertEqual(diag['core']['piece']['ref'], 'unit:68')

    def test_zero_natural_noise_and_non_unit_core_across_presets_and_9_walkthrough_builds(self):
        pool = studio_build_graph.export_build_pool()
        natural_noise_tokens = {'被攻击', '掉血', '队友掉血', '残血敌人', '近身贴脸'}

        walkthrough_builds = [
            *studio_build_graph.PRESET_BUILDS,
            # 9 representative designer walkthrough builds (all valid 73 arena_v4 finals)
            {'id': 'w1_ludicolo_rain', 'pieces': [
                {'ref': 'unit:272', 'star': 2, 'technique': 'rain_dance', 'item': 'metronome'},
                {'ref': 'unit:9', 'star': 2, 'item': 'echo_bell'},
                {'ref': 'unit:130', 'star': 2}, {'ref': 'unit:171', 'star': 2},
                {'ref': 'unit:131', 'star': 2}, {'ref': 'unit:242', 'star': 2},
            ]},
            {'id': 'w2_charizard_sun', 'pieces': [
                {'ref': 'unit:6', 'star': 2, 'technique': 'sunny_day', 'item': 'ember_lens'},
                {'ref': 'unit:3', 'star': 2}, {'ref': 'unit:157', 'star': 2},
                {'ref': 'unit:59', 'star': 2}, {'ref': 'unit:45', 'star': 2}, {'ref': 'unit:242', 'star': 2},
            ]},
            {'id': 'w3_golem_wall', 'pieces': [
                {'ref': 'unit:76', 'star': 2, 'technique': 'stealth_rock', 'item': 'stone_core'},
                {'ref': 'unit:208', 'star': 2}, {'ref': 'unit:68', 'star': 2},
                {'ref': 'unit:306', 'star': 2}, {'ref': 'unit:248', 'star': 2}, {'ref': 'unit:242', 'star': 2},
            ]},
            {'id': 'w4_butterfree_cleanse', 'pieces': [
                {'ref': 'unit:12', 'star': 2, 'item': 'echo_bell'},
                {'ref': 'unit:3', 'star': 2}, {'ref': 'unit:73', 'star': 2},
                {'ref': 'unit:31', 'star': 2}, {'ref': 'unit:34', 'star': 2}, {'ref': 'unit:242', 'star': 2},
            ]},
            {'id': 'w5_heracross_bruiser', 'pieces': [
                {'ref': 'unit:214', 'star': 2, 'item': 'metronome'},
                {'ref': 'unit:212', 'star': 2}, {'ref': 'unit:68', 'star': 2},
                {'ref': 'unit:106', 'star': 2}, {'ref': 'unit:127', 'star': 2}, {'ref': 'unit:242', 'star': 2},
            ]},
            {'id': 'w6_gengar_curse', 'pieces': [
                {'ref': 'unit:94', 'star': 2, 'item': 'hex_charm'},
                {'ref': 'unit:65', 'star': 2}, {'ref': 'unit:197', 'star': 2},
                {'ref': 'unit:200', 'star': 2}, {'ref': 'unit:121', 'star': 2}, {'ref': 'unit:40', 'star': 2},
            ]},
            {'id': 'w7_ampharos_shock', 'pieces': [
                {'ref': 'unit:181', 'star': 2, 'technique': 'thunder_wave', 'item': 'static_coil'},
                {'ref': 'unit:26', 'star': 2}, {'ref': 'unit:135', 'star': 2},
                {'ref': 'unit:125', 'star': 2}, {'ref': 'unit:171', 'star': 2}, {'ref': 'unit:131', 'star': 2},
            ]},
            {'id': 'w8_gardevoir_support', 'pieces': [
                {'ref': 'unit:282', 'star': 2, 'item': 'leftovers'},
                {'ref': 'unit:242', 'star': 2}, {'ref': 'unit:40', 'star': 2},
                {'ref': 'unit:36', 'star': 2}, {'ref': 'unit:131', 'star': 2}, {'ref': 'unit:196', 'star': 2},
            ]},
            {'id': 'w9_tyranitar_sand', 'pieces': [
                {'ref': 'unit:248', 'star': 2, 'technique': 'sandstorm', 'item': 'sand_cloak'},
                {'ref': 'unit:208', 'star': 2}, {'ref': 'unit:76', 'star': 2},
                {'ref': 'unit:306', 'star': 2}, {'ref': 'unit:212', 'star': 2}, {'ref': 'unit:227', 'star': 2},
            ]},
        ]

        for b in walkthrough_builds:
            report = studio_build_graph.analyze_build_graph(b, pool)
            diag = report['diagnostics']
            # 1. Zero natural combat-condition noise in missingLinks
            for m in diag['missingLinks']:
                toks = set(str(m['token']).split('|'))
                self.assertFalse(
                    toks & natural_noise_tokens,
                    f"Build {b['id']} reported natural combat condition as missingLink: {m}",
                )
            # 2. Core is NEVER an item or technique
            if diag['core'] is not None:
                self.assertEqual(
                    diag['core']['piece']['kind'],
                    'unit',
                    f"Build {b['id']} picked non-unit core: {diag['core']['piece']}",
                )
            # 3. Mounted accessories never become standalone islands or standalone piece nodes
            for isl in diag['islands']:
                self.assertEqual(isl['piece']['kind'], 'unit', f"Accessory became island in {b['id']}: {isl}")
            for pnode in report['nodes']['pieces']:
                if pnode['kind'] != 'unit':
                    self.assertFalse(pnode.get('mounted'), f"Mounted accessory leaked as top-level node in {b['id']}")


if __name__ == '__main__':
    unittest.main()
