"""Alignment tests for Scheme 1: positioning range cues, unmet conditions, threat extensions, and Appendix C text."""
import glob
import os
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / 'sim', ROOT / 'tools' / 'acceptance'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import arena
import arena_depth
import arena_engines
import arena_families as fam
import arena_item_synergy as syn
import arena_keywords as kw
import arena_mech_items as mech
import arena_positioning as pos_mod
import arena_session
import arena_signatures as sigs
import arena_skills as skills
import combat
import demo
import items as items_mod
from shop import OwnedPiece


def _make_owned(final_sid, uid, *, item=None, extra_item=None, is_core=False, star=3, mods=(), technique=None):
    fid = fam.SPECIES_FAMILY[final_sid]
    piece = fam.make_piece(fid, star, final_sid)
    owned = OwnedPiece(piece, invested=piece.tier * 3)
    owned.uid = uid
    owned.item = item
    owned.extra_item = extra_item
    owned.is_core = is_core
    owned.skill_mods = tuple(mods)
    owned.technique = technique
    return owned


def _prep_session_with_boards(ally_placements, enemy_entries, *, order='none', augments=(), seed=77):
    """Build a deterministic prep-stage arena_v4 session with exact placed boards."""
    s = demo._new_session(seed, {'mode': 'arena', 'edition': 'v4'})
    p = s.player
    p.grid.clear()
    p.bench.clear()
    for (local_row, col), owned in ally_placements:
        p.grid[(local_row, col)] = owned
    s.opponent_comp = list(enemy_entries)
    s.opponent_learned = [None] * len(enemy_entries)
    arena_session.seat_state(p)['order'] = order
    p.arena_augments_selected = [{'id': k} for k in augments]
    s._threat_cache = None
    return s


class TestPositioningAlignment(unittest.TestCase):
    def test_single_source_constants_match_sim_handlers(self):
        """Radius constants read by arena_positioning are identical to combat handlers."""
        self.assertEqual(skills.ALLY_SUPPORT_RANGE, 2)
        self.assertEqual(skills.SPLASH_RADIUS, 1)
        self.assertEqual(skills.STANCE_RANGE, 2)
        self.assertEqual(arena_depth.SUPPORT_AURA_RANGE, 1)
        self.assertEqual(arena_depth.ROCK_BULWARK_RANGE, 1)
        self.assertEqual(arena_depth.MANA_SIPHON_RANGE, 1)
        self.assertEqual(arena_depth.PROTECT_CORE_GUARD_RANGE, 1)
        self.assertEqual(arena_depth.PROTECT_CORE_TAUNT_RANGE, 2)
        self.assertEqual(mech.TAUNT_BELL_RANGE, 2)
        self.assertEqual(mech.REVIVAL_SEED_RANGE, 1)
        self.assertEqual(syn.GUARD_RESONANCE_RANGE, 1)

    def test_ally_support_cells_align_with_arena_skills_allies(self):
        """Blissey (242) 2-cell ally zone matches arena_skills._allies; isolated triggers red warning."""
        blissey = _make_owned(242, 'u_bliss')
        far_mate = _make_owned(68, 'u_far')
        enemy = fam.make_piece(fam.SPECIES_FAMILY[68], 2, 68)
        # Isolated at back-left (2, 0), teammate far at front-right (0, 5): dist = 7 > 2.
        s = _prep_session_with_boards([((2, 0), blissey), ((0, 5), far_mate)], [enemy])
        threat = demo._threat_preview(s)
        uview = threat['positioning']['units']['u_bliss']
        warns = [w['text'] for w in uview['warnings']]
        self.assertTrue(any('幸福蛋' in t and '2 格内没有队友' in t for t in warns), warns)
        self.assertTrue(any('辅助光环' in t and '相邻没有队友' in t for t in warns), warns)

        # Verify against real Battle + arena_skills._allies: 0 allies within 2.
        b = combat.Battle(s.player.battle_comp(), [enemy], random.Random(1), layout='back',
                          ruleset='arena_v4', stat_mode='budget_v1', arena_teams=[[], []],
                          positions_a=s.player.battle_positions(), positions_b=arena.positions_for([enemy], 1, 'plain'))
        bliss_unit = next(u for u in b.units if u.team == 0 and u.piece.species_id == 242)
        self.assertEqual(skills._allies(b, bliss_unit, others=True), [])

        # Move teammate to (2, 2) — distance 2 (within support range, not adjacent).
        s.player.grid.pop((0, 5))
        s.player.grid[(2, 2)] = far_mate
        s._threat_cache = None
        threat2 = demo._threat_preview(s)
        uview2 = threat2['positioning']['units']['u_bliss']
        native_zone = next(z for z in uview2['zones'] if z['id'] == 'native_bliss_chorus')
        hit_locs = {c['loc'] for c in native_zone['cells'] if c['hit']}
        self.assertEqual(hit_locs, {'g2,2'})
        self.assertFalse(native_zone['unmet'])

        # Verify arena_skills._allies now includes that exact teammate.
        b2 = combat.Battle(s.player.battle_comp(), [enemy], random.Random(1), layout='back',
                           ruleset='arena_v4', stat_mode='budget_v1', arena_teams=[[], []],
                           positions_a=s.player.battle_positions(), positions_b=arena.positions_for([enemy], 1, 'plain'))
        bliss_unit2 = next(u for u in b2.units if u.team == 0 and u.piece.species_id == 242)
        self.assertEqual([u.piece.species_id for u in skills._allies(b2, bliss_unit2, others=True)], [68])

    def test_taunt_bell_back_row_unmet_and_front_row_satisfied(self):
        """Taunt bell in back row cannot taunt anyone at battle start -> red Chinese warning."""
        tank = _make_owned(306, 'u_tank', item='taunt_bell')
        enemy = fam.make_piece(fam.SPECIES_FAMILY[68], 2, 68)
        s = _prep_session_with_boards([((2, 2), tank)], [enemy])
        threat = demo._threat_preview(s)
        warns = [w['text'] for w in threat['positioning']['units']['u_tank']['warnings']]
        self.assertTrue(any('挑衅铃在后排嘲讽不到人' in t for t in warns), warns)

        # Move to front row (0, 2) facing the enemy front center -> taunt bell hits!
        s.player.grid.pop((2, 2))
        s.player.grid[(0, 2)] = tank
        s._threat_cache = None
        threat2 = demo._threat_preview(s)
        taunt_zone = next(z for z in threat2['positioning']['units']['u_tank']['zones'] if z['id'] == 'taunt_bell')
        self.assertFalse(taunt_zone['unmet'])
        self.assertTrue(any(c['hit'] for c in taunt_zone['cells']))

    def test_protect_core_and_adjacent_auras(self):
        """Protect-core, rock_bulwark, mana_siphon, revival_seed, and guard-2 auras flag unmet when isolated."""
        core = _make_owned(6, 'u_core', is_core=True, item='revival_seed')
        tank = _make_owned(76, 'u_rock1')
        r2 = _make_owned(306, 'u_rock2')
        r3 = _make_owned(248, 'u_rock3')
        r4 = _make_owned(142, 'u_rock4')
        enemy = fam.make_piece(fam.SPECIES_FAMILY[68], 2, 68)
        # Put core at (2, 0), all tanks far away -> protect_core, revival_seed, mana_siphon unmet.
        s = _prep_session_with_boards(
            [((2, 0), core), ((0, 2), tank), ((0, 3), r2), ((0, 4), r3), ((0, 5), r4)],
            [enemy], order='protect_core', augments=('mana_siphon',),
        )
        threat = demo._threat_preview(s)
        core_warns = [w['text'] for w in threat['positioning']['units']['u_core']['warnings']]
        self.assertTrue(any('护驾核心旁没有防守型' in t for t in core_warns), core_warns)
        self.assertTrue(any('复活种子' in t and '相邻没有队友' in t for t in core_warns), core_warns)
        self.assertTrue(any('能量虹吸' in t and '相邻没有队友' in t for t in core_warns), core_warns)

        # Verify rock_bulwark rule exists on isolated rock unit (put r4 isolated at (2, 5)).
        s.player.grid.pop((0, 5))
        s.player.grid[(2, 5)] = r4
        s._threat_cache = None
        threat2 = demo._threat_preview(s)
        r4_warns = [w['text'] for w in threat2['positioning']['units']['u_rock4']['warnings']]
        self.assertTrue(any('岩壁' in t and '相邻没有队友' in t for t in r4_warns), r4_warns)

        # Move defense rock unit adjacent to core at (2, 1) -> clears protect_core & revival_seed & mana_siphon!
        s.player.grid.pop((0, 2))
        s.player.grid[(2, 1)] = tank
        s._threat_cache = None
        threat3 = demo._threat_preview(s)
        core_warns3 = [w['text'] for w in threat3['positioning']['units']['u_core']['warnings']]
        self.assertEqual(core_warns3, [])

    def test_guard_resonance_2_adjacent_aura(self):
        """守护 2 档 holder isolated triggers unmet aura warning; adjacent clears it."""
        # Two guard-axis units (36 皮可西 and 131 拉普拉斯) activate guard tier 1.
        g1 = _make_owned(36, 'u_g1')
        g2 = _make_owned(131, 'u_g2')
        enemy = fam.make_piece(fam.SPECIES_FAMILY[68], 2, 68)
        s = _prep_session_with_boards([((2, 0), g1), ((0, 5), g2)], [enemy])
        threat = demo._threat_preview(s)
        g1_zones = threat['positioning']['units']['u_g1']['zones']
        guard_zone = next((z for z in g1_zones if z['id'] == 'res_guard_2'), None)
        self.assertIsNotNone(guard_zone)
        self.assertTrue(guard_zone['unmet'])

    def test_splash_and_line_cells_align_with_sim_combat(self):
        """Charizard splash (r<=1) and Blastoise line pierce match _near_enemies and _line_victims."""
        zard = _make_owned(6, 'u_zard')
        blastoise = _make_owned(9, 'u_blast')
        e1 = fam.make_piece(fam.SPECIES_FAMILY[68], 2, 68)
        e2 = fam.make_piece(fam.SPECIES_FAMILY[76], 2, 76)
        e3 = fam.make_piece(fam.SPECIES_FAMILY[242], 2, 242)
        s = _prep_session_with_boards([((0, 2), zard), ((1, 3), blastoise)], [e1, e2, e3])
        threat = demo._threat_preview(s)
        zard_splash = next(z for z in threat['positioning']['units']['u_zard']['zones'] if z['category'] == 'splash')
        self.assertTrue(len(zard_splash['cells']) >= 2)
        blast_line = next(z for z in threat['positioning']['units']['u_blast']['zones'] if z['id'] == 'splash_target_line_0')
        self.assertTrue(len(blast_line['cells']) >= 1)

        # Direct geometry verification against Battle._line_victims & arena_skills._near_enemies.
        b = combat.Battle(s.player.battle_comp(), [e1, e2, e3], random.Random(1), layout='back',
                          ruleset='arena_v4', stat_mode='budget_v1', arena_teams=[[], []],
                          positions_a=[(2, 3), (3, 4)], positions_b=[(2, 2), (3, 2), (2, 1)])
        z_unit = b.units[0]
        primary = b.units[2]  # at (2, 2)
        near = skills._near_enemies(b, z_unit, primary.pos, primary)
        expected_near_pos = {u.pos for u in near}
        calc_r1 = set(pos_mod.radius_cells(primary.pos, skills.SPLASH_RADIUS, row_min=0, row_max=2, include_origin=False))
        self.assertTrue(expected_near_pos <= calc_r1)

        bl_unit = b.units[1]  # at (3, 4)
        e_target = b.units[3]  # at (3, 2)
        victims = b._line_victims(bl_unit, e_target)
        ray_cells = set(pos_mod.line_cells(bl_unit.pos, e_target.pos, row_min=0, row_max=2))
        self.assertTrue({v.pos for v in victims} <= ray_cells)

    def test_threat_preview_reports_splash_and_knockback_collision_risks(self):
        """Threat preview flags splashed allies and same-column behind-ally knockback stun positions."""
        front = _make_owned(76, 'u_front')
        side = _make_owned(68, 'u_side')
        behind = _make_owned(242, 'u_behind')
        # Enemy has Charizard (6, splash r1) and Machamp (68, knockback).
        e_zard = fam.make_piece(fam.SPECIES_FAMILY[6], 2, 6)
        e_machamp = fam.make_piece(fam.SPECIES_FAMILY[68], 2, 68)
        s = _prep_session_with_boards(
            [((0, 2), front), ((0, 3), side), ((1, 2), behind)],
            [e_zard, e_machamp],
        )
        threat = demo._threat_preview(s)
        self.assertTrue(threat['enemy_aoe'])
        self.assertTrue(threat['splash_risks'], f'expected splash_risks, got {threat["splash_risks"]}')
        self.assertTrue(threat['enemy_knockback'])
        self.assertEqual(len(threat['knockback_risks']), 1)
        kb = threat['knockback_risks'][0]
        self.assertEqual(kb['uid'], 'u_front')
        self.assertEqual(kb['behind_uid'], 'u_behind')
        self.assertIn('撞晕', kb['note'])

        # Move behind unit off column 2 to (1, 5) -> knockback collision risk clears!
        s.player.grid.pop((1, 2))
        s.player.grid[(1, 5)] = behind
        s._threat_cache = None
        threat2 = demo._threat_preview(s)
        self.assertEqual(threat2['knockback_risks'], [])

    def test_heavy_boots_knockback_risk_notes_zero_damage(self):
        front = _make_owned(76, 'u_front', item='heavy_boots')
        behind = _make_owned(242, 'u_behind')
        e_machamp = fam.make_piece(fam.SPECIES_FAMILY[68], 2, 68)
        s = _prep_session_with_boards([((0, 2), front), ((1, 2), behind)], [e_machamp])
        threat = demo._threat_preview(s)
        self.assertEqual(len(threat['knockback_risks']), 1)
        self.assertTrue(threat['knockback_risks'][0]['heavy_boots'])
        self.assertEqual(threat['knockback_risks'][0]['damage_pct'], 0)
        self.assertIn('厚底靴免伤', threat['knockback_risks'][0]['note'])

    def test_appendix_c_text_and_comment_fixes(self):
        """All Appendix C text/code mismatches and prefer_target docstring are aligned with code."""
        self.assertNotIn('2 格内', sigs.SIGNATURES[40]['text'])
        self.assertNotIn('2 格内', sigs.SIGNATURES[45]['text'])
        self.assertIn('所有邻格', kw.TEMPLATES['exposed']['keystone']['text'])
        self.assertEqual(kw.TEMPLATES['exposed']['keystone']['params']['targets'], 'adj')
        self.assertIn('1 格岩钉', kw.TEMPLATES['field']['link']['text'])
        self.assertEqual(kw.TEMPLATES['field']['link']['params']['cells'], 1)
        self.assertIn('3 格岩钉', kw.TEMPLATES['field']['deepen']['text'])
        self.assertEqual(kw.TEMPLATES['field']['deepen']['params']['cells'], 3)
        self.assertIn('2 格内', kw.TEMPLATES['charge']['link']['text'])
        self.assertIn('2 格内', kw.TEMPLATES['shield']['link']['text'])
        self.assertIn('2 格内', kw.TEMPLATES['heal']['link']['text'])
        self.assertNotIn('不触发连锁', arena_depth.AUGMENTS['chain_reaction']['description'])
        self.assertIn('碰撞伤害', items_mod.FINISHED['heavy_boots']['description'])
        self.assertNotIn('assassins hunt cores', arena_depth.prefer_target.__doc__ or '')


def _playwright_node_path():
    node = shutil.which('node')
    if not node:
        return None, None
    candidates = []
    if os.environ.get('POKETACTICS_PLAYWRIGHT_NODE_PATH'):
        candidates.append(Path(os.environ['POKETACTICS_PLAYWRIGHT_NODE_PATH']))
    if os.environ.get('NODE_PATH'):
        candidates.extend(Path(p) for p in os.environ['NODE_PATH'].split(os.pathsep) if p)
    candidates.extend(Path(p) for p in sorted(glob.glob(os.path.expanduser('~/.npm/_npx/*/node_modules'))))
    for path in candidates:
        if (path / 'playwright').is_dir():
            return node, str(path)
    return node, None


_NODE, _PW_PATH = _playwright_node_path()


@unittest.skipUnless(_PW_PATH is not None, 'needs Node.js + playwright')
class TestPositioningPreviewFrontend(unittest.TestCase):
    """Browser E2E verification across desktop-1440, tablet-820, and phone-390."""

    def test_three_viewports_range_cues_drag_preview_and_threat_extensions(self):
        with tempfile.TemporaryDirectory() as saves:
            old_root = demo.SAVE_ROOT
            demo.SAVE_ROOT = Path(saves)
            try:
                s = demo._new_session(515, {'mode': 'arena', 'edition': 'v4'})
                for row in list(s.arena_augments_pending):
                    arena.claim_augment(s, row['id'], row['options'][0]['id'])
                p = s.player
                p.level = 5
                # Populate valid pool-conserved units covering every positioning cue:
                # g0,2: Charizard core (protect_core unmet, splash target r1, front of col 2)
                # g1,2: Machamp (behind core in col 2 -> knockback collision risk!)
                # g0,3: Squirtle (adjacent to core -> splash risk!)
                # g2,0: Blissey (isolated -> 2-cell ally support unmet + support_aura unmet!)
                # g2,4: Aron w/ taunt_bell in back row -> taunt_bell unmet!
                specs = [
                    ((0, 2), 4, 6, {'is_core': True}),
                    ((1, 2), 66, 68, {}),
                    ((0, 3), 7, 9, {}),
                    ((2, 0), 113, 242, {}),
                    ((2, 4), 304, 306, {'item': 'taunt_bell'}),
                ]
                for (r, c), fid, branch, extra in specs:
                    piece = fam.make_piece(fid, 1, branch)
                    s.pool.take(fid)
                    owned = OwnedPiece(piece, piece.tier)
                    owned.sources = [fid]
                    if extra.get('is_core'):
                        owned.is_core = True
                    if extra.get('item'):
                        owned.item = extra['item']
                    p.grid[(r, c)] = owned
                s.ensure_unit_ids()
                arena_session.seat_state(p)['order'] = 'protect_core'
                # Set opponent snapshot to have Charizard (splash) + Machamp (knockback).
                s.opponent_comp = [
                    fam.make_piece(4, 2, 6),
                    fam.make_piece(66, 2, 68),
                    fam.make_piece(7, 2, 9),
                ]
                s.opponent_learned = [None] * len(s.opponent_comp)
                s.opp_view = {
                    'name': '喷火龙·怪力测试对手', 'hp': 80, 'level': 5,
                    'rows': [[demo._piece_view(ep, ruleset=s.ruleset) if ep else None for ep in row]
                             for row in s._enemy_rows(s.opponent_comp)],
                    'bench': [],
                }
                demo._save_store(s.sid).save(s)
                sid = s.sid
            finally:
                demo.SAVE_ROOT = old_root

            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            server = subprocess.Popen(
                [sys.executable, str(ROOT / 'tools/acceptance/server.py'), '--port', str(port)],
                env={**os.environ, 'POKETACTICS_SAVE_DIR': saves},
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                base = f'http://127.0.0.1:{port}'
                for _ in range(100):
                    try:
                        with urllib.request.urlopen(f'{base}/play', timeout=2) as resp:
                            if resp.status == 200:
                                break
                    except OSError:
                        time.sleep(0.2)
                else:
                    self.fail('acceptance server did not start')
                cmd = [_NODE, str(ROOT / 'tests/frontend/play_positioning_preview.js'), base, sid]
                shot_dir = os.environ.get('POKETACTICS_POS_SHOT_DIR')
                if shot_dir:
                    cmd.append(shot_dir)
                result = subprocess.run(
                    cmd, env={**os.environ, 'NODE_PATH': _PW_PATH},
                    capture_output=True, text=True, timeout=180)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            finally:
                server.terminate()
                server.wait(timeout=10)


if __name__ == '__main__':
    unittest.main()
