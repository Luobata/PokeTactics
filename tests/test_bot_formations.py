"""Tests for Scheme 2: bot formation library, deterministic opponent-aware selection,
docs/31 committed snapshot contract, and save/fingerprint compatibility."""
import copy
import random
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / 'sim', ROOT / 'tools' / 'acceptance'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import arena
import arena_depth
import arena_families as fam
import arena_positioning as pos_mod
import arena_session
import combat
import demo
import session_save
from shop import OwnedPiece


def _piece(final_sid, star=3):
    fid = fam.SPECIES_FAMILY[final_sid]
    step = 1 if fid in fam.RARE else star
    return fam.make_piece(fid, step, final_sid)


def _owned(final_sid, star=3, *, item=None, is_core=False):
    p = _piece(final_sid, star)
    o = OwnedPiece(p, invested=p.tier * star)
    o.item = item
    o.is_core = is_core
    return o


class TestBotFormationLibrary(unittest.TestCase):
    def test_all_five_formations_exist_and_produce_valid_symmetric_coordinates(self):
        self.assertTrue({'center', 'spread', 'corner_bait', 'line_row', 'line_col'} <= set(arena_depth.FORMATIONS))
        comp = [_piece(76), _piece(306), _piece(6), _piece(9), _piece(242), _piece(36)]
        for key in arena_depth.FORMATION_ORDER:
            for terrain in ('plain', 'highland', 'mana_spring', 'brambles', 'sanctum', 'swamp', 'embers'):
                pos0 = arena_depth.formation(comp, 0, terrain, formation_key=key, side_hint=3)
                pos1 = arena_depth.formation(comp, 1, terrain, formation_key=key, side_hint=3)
                self.assertEqual(len(pos0), len(comp))
                self.assertEqual(len(set(pos0)), len(comp), f'{key}/{terrain}: duplicate cell')
                for c, r in pos0:
                    self.assertTrue(0 <= c < 6 and 3 <= r < 6, f'{key}/{terrain}: out of team0 half {(c, r)}')
                # Exact 180-degree symmetry between team 0 and team 1.
                self.assertEqual(pos1, [(5 - c, 5 - r) for c, r in pos0], f'{key}/{terrain}: asymmetric')

    def test_spread_has_zero_orthogonal_neighbors_for_up_to_nine_units(self):
        comp = [_piece(sid) for sid in (76, 306, 68, 6, 9, 26, 242, 36, 131)]
        pos = arena_depth.formation(comp, 0, 'plain', formation_key='spread')
        for i in range(len(pos)):
            for j in range(i + 1, len(pos)):
                self.assertGreaterEqual(pos_mod.manhattan(pos[i], pos[j]), 2,
                                        f'spread placed units adjacent: {pos[i]} and {pos[j]}')

    def test_corner_bait_places_sturdy_tank_on_far_opposite_corner(self):
        carry = _owned(6, is_core=True)     # ranged core
        sup = _owned(242)                    # support
        tank_big = _owned(306, star=3)       # primary defense -> guards the corner
        tank_bait = _owned(76, star=1)       # secondary defense -> far-corner bait
        comp = [carry, sup, tank_big, tank_bait]
        pos = arena_depth.formation(comp, 0, 'plain', formation_key='corner_bait', side_hint=0)
        carry_pos, sup_pos, guard_pos, bait_pos = pos
        self.assertEqual(carry_pos, (0, 5))   # deepest back-left corner
        self.assertEqual(bait_pos, (5, 5))    # opposite far-right back corner
        self.assertEqual(pos_mod.manhattan(carry_pos, sup_pos), 1)  # support protects carry
        self.assertLessEqual(guard_pos[0], 2)  # primary tank guards near corner

        # Mirrored side_hint flips columns cleanly.
        pos_m = arena_depth.formation(comp, 0, 'plain', formation_key='corner_bait', side_hint=1)
        self.assertEqual(pos_m[0], (5, 5))
        self.assertEqual(pos_m[3], (0, 5))

    def test_choose_formation_counters_aoe_dive_knockback_and_ranged(self):
        bot_comp = [_piece(76), _piece(306), _piece(6), _piece(242), _piece(121), _piece(68)]

        # 1. Heavy AoE opponent -> spread.
        aoe_opp = [_piece(6), _piece(73), _piece(157), _piece(144), _piece(68), _piece(76)]
        self.assertEqual(arena_depth.choose_formation(bot_comp, opponent=aoe_opp, terrain='plain'), 'spread')
        self.assertEqual(arena_depth.choose_formation(bot_comp, opponent=aoe_opp, terrain='highland'), 'spread')

        # 2. Dive / blink opponent (Alakazam 65 or Flying-4 or charge_horn) -> corner_bait.
        blink_opp = [_piece(65), _piece(68), _piece(127), _piece(214), _piece(114), _piece(195)]
        self.assertEqual(arena_depth.choose_formation(bot_comp, opponent=blink_opp, terrain='plain'), 'corner_bait')

        fly_opp = [_piece(142), _piece(149), _piece(227), _piece(198), _piece(164), _piece(68)]
        self.assertEqual(arena_depth.choose_formation(bot_comp, opponent=fly_opp, terrain='plain'), 'corner_bait')

        melee_opp = [_piece(68), _piece(127), _piece(214), _piece(114)]
        self.assertEqual(
            arena_depth.choose_formation(bot_comp, opponent=melee_opp, terrain='plain',
                                         opponent_augments=('charge_horn',)),
            'corner_bait')

        # 3. Heavy knockback opponent -> line_row.
        kb_opp = [_piece(68), _piece(106), _piece(128), _piece(208), _piece(114), _piece(195)]
        self.assertEqual(arena_depth.choose_formation(bot_comp, opponent=kb_opp, terrain='plain'), 'line_row')

        # 4. Ranged-heavy low-knockback opponent -> line_col (maximizes cover DR).
        ranged_opp = [_piece(94), _piece(196), _piece(198), _piece(124), _piece(36), _piece(114)]
        self.assertEqual(arena_depth.choose_formation(bot_comp, opponent=ranged_opp, terrain='plain'), 'line_col')

        # 5. Sanctum -> line_row; Highland / Mana Spring without heavy AoE/dive -> center.
        neutral_opp = [_piece(68), _piece(127), _piece(114), _piece(195), _piece(214), _piece(162)]
        self.assertEqual(arena_depth.choose_formation(bot_comp, opponent=neutral_opp, terrain='sanctum'), 'line_row')
        self.assertEqual(arena_depth.choose_formation(bot_comp, opponent=neutral_opp, terrain='highland'), 'center')
        self.assertEqual(arena_depth.choose_formation(bot_comp, opponent=neutral_opp, terrain='mana_spring'), 'center')

        # 6. No opponent -> center (backward compatible).
        self.assertEqual(arena_depth.choose_formation(bot_comp, opponent=None, terrain='plain'), 'center')

    def test_deterministic_zero_rng_reproducibility(self):
        bot_comp = [_piece(76), _piece(306), _piece(6), _piece(242), _piece(121), _piece(68)]
        aoe_opp = [_piece(6), _piece(73), _piece(157), _piece(144), _piece(68), _piece(76)]
        p1 = arena_depth.formation(bot_comp, 1, 'plain', opponent=aoe_opp, side_hint=11)
        p2 = arena_depth.formation(bot_comp, 1, 'plain', opponent=aoe_opp, side_hint=11)
        self.assertEqual(p1, p2)

        b1 = combat.Battle(aoe_opp, bot_comp, random.Random(42), layout='back', ruleset='arena_v4',
                           stat_mode='budget_v1', arena_teams=[[], []], arena_terrain='plain',
                           positions_a=arena_depth.formation(aoe_opp, 0, 'plain', opponent=bot_comp, side_hint=10),
                           positions_b=p1)
        b2 = combat.Battle(aoe_opp, bot_comp, random.Random(42), layout='back', ruleset='arena_v4',
                           stat_mode='budget_v1', arena_teams=[[], []], arena_terrain='plain',
                           positions_a=arena_depth.formation(aoe_opp, 0, 'plain', opponent=bot_comp, side_hint=10),
                           positions_b=p2)
        r1, r2 = b1.run(), b2.run()
        self.assertEqual((r1['winner'], r1['survivors'], r1['duration']),
                         (r2['winner'], r2['survivors'], r2['duration']))
        self.assertEqual(b1.events, b2.events)

    def test_committed_opponent_snapshot_and_save_reload_do_not_change_mid_prep(self):
        """docs/31 contract: bot picks formation once at snapshot generation, never swaps mid-prep."""
        s = demo._new_session(91, {'mode': 'arena', 'edition': 'v4'})
        for row in list(s.arena_augments_pending):
            arena.claim_augment(s, row['id'], row['options'][0]['id'])
        p = s.player
        # Put a heavy-AoE board on player at start of prep, then regenerate committed snapshot.
        p.grid = {
            (0, 1): _owned(6), (0, 2): _owned(73), (0, 3): _owned(157), (1, 2): _owned(144),
        }
        opp = next(b if a is p else a for a, b in s.pairs if p in (a, b))
        opp.board = [_owned(76), _owned(306), _owned(242), _owned(68)]
        s.opp_view = s._opponent_view()
        self.assertEqual(s.opponent_formation, 'spread')
        self.assertEqual(s.opp_view['formation']['id'], 'spread')
        snap_rows = copy.deepcopy(s.opp_view['rows'])

        # Capture positions_b from _committed_matchup before player edits board.
        _, _, opts_before = demo._committed_matchup(s)
        pos_b_before = list(opts_before['positions_b'])

        # Player completely swaps their board mid-prep to non-AoE divers (would trigger corner_bait if recomputed!).
        p.grid = {(0, 2): _owned(65), (1, 2): _owned(68)}
        s._threat_cache = None
        _, _, opts_after = demo._committed_matchup(s)
        self.assertEqual(opts_after['positions_b'], pos_b_before)
        self.assertEqual(s.opponent_formation, 'spread')

        # Actual battle (_fight_rendered) ALSO receives the exact committed positions_b.
        with patch.object(demo, '_prepare_battle_frames', return_value=(
                {'winner': 0, 'survivors': {0: 1, 1: 0}, 'n': 1, 'events': [], 'duration': 1.0,
                 'statistics': {}}, lambda: 0.0)) as prep_mock, \
                patch.object(demo, '_start_render_job'):
            s._fight_rendered(s.round_no, 0, p, opp, None)
        self.assertEqual(prep_mock.call_args.kwargs['positions_b'], pos_b_before)

    def test_save_codec_roundtrip_and_predecessor_fingerprint_compatibility(self):
        s = demo._new_session(515, {'mode': 'arena', 'edition': 'v4'})
        for row in list(s.arena_augments_pending):
            arena.claim_augment(s, row['id'], row['options'][0]['id'])
        codec = session_save.SessionCodec()
        payload = codec.encode(s)
        self.assertIn('opponent_formation', payload['arena'])
        restored = codec.decode(payload, codec.schema_version)
        self.assertEqual(restored.opponent_formation, s.opponent_formation)
        sids_of = lambda rows: [[c['sid'] if c else None for c in row] for row in rows]
        self.assertEqual(sids_of(restored.opp_view['rows']), sids_of(s.opp_view['rows']))

        # Simulate predecessor save (Scheme 1 fingerprint, no opponent_formation field) -> loads cleanly!
        old_payload = copy.deepcopy(payload)
        old_payload['rules'] = 'ce1c828cf3f6bdb2593efd117417b3700b9e1e523e6ec4b3b150df495822af47'
        old_payload['arena'].pop('opponent_formation', None)
        restored_old = codec.decode(old_payload, codec.schema_version)
        self.assertIsNone(restored_old.opponent_formation)


if __name__ == '__main__':
    unittest.main()
