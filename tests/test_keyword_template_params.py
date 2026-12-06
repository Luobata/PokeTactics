"""Regression tests for data-driven keyword star-up templates (arena_keywords.TEMPLATES).

Verifies two invariants required by route B step 2 prerequisite:
1. Fixed-seed replay parity across all 73 routes and 72 templates (arena_v3 + arena_v4)
   matches the pre-refactor 5a7f189 golden hashes byte-for-byte.
2. Mutating declared parameters in ``arena_keywords.TEMPLATES`` directly changes
   runtime combat behavior in ``sim/arena_v3.py`` and ``sim/arena_fields.py``.
"""
import hashlib
import json
import random
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
for path in (ROOT / 'sim', ROOT / 'tools', ROOT / 'tools' / 'acceptance'):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import arena_fields  # noqa: E402
import arena_families as families  # noqa: E402
import arena_keywords as kw  # noqa: E402
import arena_v3  # noqa: E402
import combat  # noqa: E402
import status  # noqa: E402
import unread_param_detector as det  # noqa: E402

# Golden replay hashes for the 96-battle corpus (72 arena_v3 + 24 arena_v4).
# Previous baseline (5a7f189 / 39f954f, prior to reconciling the 5 §A discrepancies):
#   V3_72 = d6c888d48268c80187e8385bd3f21b57eae9cb79ef64e7da90c6421d09ec59e4
#   V4_24 = ccece1825c691946be21399520cf6923484d236e5523a7dcbca6df3f4a28c6ee
#   COMBINED_96 = 90540ad5b0960bb0c51ce24278ccfc04a4cc7740b337807d9fdcfdcf52f1a4af
# Behavior-preserving reconciliations (spread.keystone, toxin/frost.deepen, burn.keystone,
# §B.1 text fixes, §B.2 auxiliary constants) matched 39f954f 0/304 & 0/96 byte-for-byte.
# Updated below strictly for the two intentional gameplay updates:
#   1) impact.deepen collision bonus (+50%) shared across team via team_has
#   2) field.link restored to cells=1 (distinct from field.deepen cells=3)
GOLDEN_V3_72_SHA256 = '5eb5a575cb82966d1074a83af45209199d92aa5e483026d192b2dc2816843639'
GOLDEN_V4_24_SHA256 = 'feeaac3ec62a0317954be3ba9def760f826ed66c4e89aa83fe0c57b6c9780a2b'
GOLDEN_COMBINED_96_SHA256 = '40ca8754f429e5f429ff36c6605c090417d28d2628fb1748cb6da4b341f8f1f8'


def _piece(fid, star=2, picks=(), branch=None):
    branch = branch or families.FAMILIES[fid][1][0][-1]
    p = families.make_piece(fid, star, branch if star > 1 or len(families.FAMILIES[fid][1]) == 1 else None)
    p.skill_mods = tuple(picks)
    return p


def _battle(a, b, seed=1, ruleset='arena_v3', pos_a=None, pos_b=None):
    return combat.Battle(
        a, b, random.Random(seed), layout='back', ruleset=ruleset,
        stat_mode='budget_v1', arena_teams=[[], []], arena_terrain='plain',
        positions_a=pos_a or [(c, 4) for c in range(len(a))],
        positions_b=pos_b or [(c, 1) for c in range(len(b))],
    )


def _hash_records(rows):
    blob = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(blob).hexdigest()


class FixedSeedReplayParityTest(unittest.TestCase):
    """All 73 routes and 72 templates replay identically across arena_v3 + arena_v4."""

    def test_v3_and_v4_fixed_seed_replays_match_pre_refactor_baseline(self):
        v3_rows, v4_rows = [], []
        orig_run = det._run_battle
        orig_v3_count = det.MAIN_V3_BATTLES

        def capture(comp_a, comp_b, seed, *, ruleset='arena_v3', terrain='plain',
                    augments=None, climate=None, learned_a=None, learned_b=None, coverage=None):
            b = orig_run(comp_a, comp_b, seed, ruleset=ruleset, terrain=terrain,
                         augments=augments, climate=climate, learned_a=learned_a,
                         learned_b=learned_b, coverage=coverage)
            res = b._result()
            ev_blob = json.dumps(b.events, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
            ledger = [b.fx.ledger.view(0), b.fx.ledger.view(1)] if getattr(b, 'fx', None) is not None else None
            ld_blob = json.dumps(ledger, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
            row = {
                'ruleset': ruleset,
                'seed': seed,
                'winner': res['winner'],
                'survivors': res['survivors'],
                'duration': res['duration'],
                'units': [[u.idx, u.team, u.piece.species_id, u.hp, u.energy, u.alive] for u in b.units],
                'event_count': len(b.events),
                'events_sha256': hashlib.sha256(ev_blob).hexdigest(),
                'ledger_sha256': hashlib.sha256(ld_blob).hexdigest(),
            }
            (v3_rows if ruleset == 'arena_v3' else v4_rows).append(row)
            return b

        cov = {
            'battles': 0, 'routes': set(), 'species': set(), 'templates': set(),
            'inspirations': set(), 'items': set(), 'reactions_fired': set(), 'signatures_fired': set(),
        }
        det._run_battle = capture
        det.MAIN_V3_BATTLES = 72
        try:
            det._build_main_v3_corpus(cov)
            det._build_v4_corpus(cov)
        finally:
            det._run_battle = orig_run
            det.MAIN_V3_BATTLES = orig_v3_count

        self.assertEqual(len(v3_rows), 72)
        self.assertEqual(len(v4_rows), 24)
        self.assertEqual(len(cov['routes']), len(kw.FAMILY_AXES))
        self.assertEqual(len(cov['templates']), 72)
        self.assertEqual(_hash_records(v3_rows), GOLDEN_V3_72_SHA256)
        self.assertEqual(_hash_records(v4_rows), GOLDEN_V4_24_SHA256)
        self.assertEqual(_hash_records(v3_rows + v4_rows), GOLDEN_COMBINED_96_SHA256)


class TemplateParamSensitivityTest(unittest.TestCase):
    """Mutating TEMPLATES params genuinely alters runtime rule execution."""

    def test_field_link_and_deepen_cells_control_place_rocks_count(self):
        # 260 (Swampert) can take field.link; 248 (Tyranitar) can take field.deepen.
        with patch.dict(kw.TEMPLATES['field']['link']['params'], {'cells': 1}):
            b = _battle([_piece(258, 2, ('260:2:link:field',))], [_piece(7, 2)],
                        pos_a=[(2, 3)], pos_b=[(2, 2)])
            arena_v3._on_primary(b, b.units[0], b.units[1], 1.0, 0, 50, {'type': 'WATER'})
            fields = arena_fields._fields(b)
            self.assertEqual(len(fields), 1)
            self.assertEqual(len(fields[0]['cells']), 1)

        with patch.dict(kw.TEMPLATES['field']['deepen']['params'], {'cells': 2}):
            b = _battle([_piece(246, 2, ('248:2:deepen:field',))], [_piece(7, 2)],
                        pos_a=[(2, 3)], pos_b=[(2, 2)])
            arena_v3._on_primary(b, b.units[0], b.units[1], 1.0, 0, 50, {'type': 'ROCK'})
            fields = arena_fields._fields(b)
            self.assertEqual(len(fields), 1)
            self.assertEqual(len(fields[0]['cells']), 2)

    def test_burn_toxin_shock_frost_mark_params_take_effect(self):
        # burn.deepen.stacks & burn.keystone.cap/detonate
        with patch.dict(kw.TEMPLATES['burn']['deepen']['params'], {'stacks': 3}):
            b = _battle([_piece(133, 2, ('136:2:deepen:burn',), branch=136)], [_piece(7, 2)])
            arena_v3.add_marks(b, b.units[0], b.units[1], 'burn', 1, 0.)
            self.assertEqual(b.units[1].kw_marks['burn'], 4)

        with patch.dict(kw.TEMPLATES['burn']['keystone']['params'], {'cap': 5, 'seconds': 6}):
            b = _battle([_piece(4, 3, ('6:3:keystone:burn',))], [_piece(7, 2)])
            self.assertEqual(arena_v3.mark_cap(b, 0, 'burn'), 5)
            hp_before = b.units[1].hp
            arena_v3.add_marks(b, b.units[0], b.units[1], 'burn', 5, 0.)
            self.assertEqual(b.units[1].kw_marks['burn'], 0)
            expected_dmg = int(b.units[1].max_hp * arena_v3.BURN_DOT * 5 * 6)
            self.assertAlmostEqual(hp_before - b.units[1].hp, expected_dmg, delta=2)

        # toxin.deepen.ramp, frost.deepen.slow, shield.deepen.ratio
        with patch.dict(kw.TEMPLATES['toxin']['deepen']['params'], {'ramp': 1.25}), \
             patch.dict(kw.TEMPLATES['frost']['deepen']['params'], {'slow': .15}), \
             patch.dict(kw.TEMPLATES['shield']['deepen']['params'], {'ratio': .75}):
            b = _battle(
                [_piece(32, 2, ('34:2:deepen:toxin',)),
                 _piece(90, 2, ('91:2:deepen:frost',)),
                 _piece(131, 2, ('131:2:deepen:shield',))],
                [_piece(7, 2)],
            )
            self.assertAlmostEqual(b.units[3].kw_ramp, 1.25)
            self.assertAlmostEqual(b.units[3].kw_slow, .15)
            self.assertAlmostEqual(b.units[2].kw_shield_mult, 1.75)

        # toxin.keystone detonate + per_stack
        with patch.dict(kw.TEMPLATES['toxin']['keystone']['params'], {'detonate': 4, 'per_stack': .10}):
            b = _battle([_piece(32, 3, ('34:3:keystone:toxin',))], [_piece(7, 2)])
            hp_before = b.units[1].hp
            arena_v3.add_marks(b, b.units[0], b.units[1], 'toxin', 4, 0.)
            self.assertEqual(b.units[1].kw_marks['toxin'], 0)
            self.assertAlmostEqual(hp_before - b.units[1].hp, int(b.units[1].max_hp * .40), delta=2)

        # shock.keystone threshold + chain
        with patch.dict(kw.TEMPLATES['shock']['keystone']['params'], {'threshold': 1, 'chain': 2}):
            b = _battle([_piece(172, 3, ('26:3:keystone:shock',))],
                        [_piece(7, 2), _piece(66, 2), _piece(74, 2)],
                        pos_a=[(1, 3)], pos_b=[(1, 1), (0, 1), (2, 1)])
            self.assertEqual(arena_v3.shock_threshold(b, 0), 1)
            arena_v3.add_marks(b, b.units[0], b.units[1], 'shock', 1, 0.)
            self.assertEqual(b.units[1]._st.debuff, 'para')
            # Both adjacent enemies received chained shock (and immediately paralyzed at threshold=1).
            self.assertEqual(b.units[2]._st.debuff, 'para')
            self.assertEqual(b.units[3]._st.debuff, 'para')

        # frost.keystone freeze + refill
        with patch.dict(kw.TEMPLATES['frost']['keystone']['params'], {'freeze': 2.5, 'refill': 3}):
            b = _battle([_piece(90, 3, ('91:3:keystone:frost',))], [_piece(7, 2)])
            arena_v3.add_marks(b, b.units[0], b.units[1], 'frost', 4, 1.0)
            self.assertEqual(b.units[1]._st.debuff, 'freeze')
            self.assertAlmostEqual(b.units[1]._st.expire, 3.5)
            self.assertEqual(b.units[1].kw_marks['frost'], 3)

    def test_exposed_daunt_control_params_take_effect(self):
        # exposed.keystone.targets: 'adj' -> 1 limits spread to 1 adjacent enemy
        with patch.dict(kw.TEMPLATES['exposed']['keystone']['params'], {'targets': 1}):
            b = _battle([_piece(127, 3, ('127:3:keystone:exposed',))],
                        [_piece(7, 2), _piece(66, 2), _piece(74, 2)],
                        pos_a=[(1, 3)], pos_b=[(1, 1), (0, 1), (2, 1)])
            b.units[1].vulnerable_fraction, b.units[1].vulnerable_until = .10, 5.
            arena_v3._on_primary(b, b.units[0], b.units[1], 1.0, 0, 50, {'type': 'BUG'})
            spread_count = sum(1 for u in (b.units[2], b.units[3]) if arena_v3.vulnerable(u, 1.0))
            self.assertEqual(spread_count, 1)

        # daunt.keystone.targets + bonus, daunt.deepen.duration
        with patch.dict(kw.TEMPLATES['daunt']['keystone']['params'], {'bonus': .25, 'targets': 1}), \
             patch.dict(kw.TEMPLATES['daunt']['deepen']['params'], {'duration': 4.}):
            b = _battle(
                [_piece(129, 3, ('130:2:deepen:daunt', '130:3:keystone:daunt'))],
                [_piece(7, 2), _piece(66, 2)],
                pos_a=[(0, 3)], pos_b=[(0, 1), (4, 1)],
            )
            arena_v3._on_start(b, 0.)
            self.assertAlmostEqual(b.units[1].kw_daunt, .25)
            self.assertAlmostEqual(b.units[1].kw_daunt_until, 9.)  # 5 + 4
            self.assertEqual(b.units[2].kw_daunt, 0.)

        # control.link.root, control.deepen.extend, control.keystone.root/limit
        with patch.dict(kw.TEMPLATES['control']['link']['params'], {'root': 2.5}), \
             patch.dict(kw.TEMPLATES['control']['deepen']['params'], {'extend': 1.2}), \
             patch.dict(kw.TEMPLATES['control']['keystone']['params'], {'root': 1.7, 'limit': 1}):
            b = _battle(
                [_piece(114, 3, ('114:2:deepen:control', '114:3:keystone:control')),
                 _piece(10, 2, ('12:2:link:control',))],
                [_piece(7, 2), _piece(66, 2)],
                pos_a=[(0, 3), (1, 3)], pos_b=[(0, 2), (1, 2)],
            )
            arena_v3._on_primary(b, b.units[1], b.units[2], 1.0, 0, 40, {'type': 'GRASS'})
            self.assertAlmostEqual(b.units[2].root_until, 3.5)
            arena_v3._attacker_side(b, b.units[0], b.units[2], 30, 1.0, None, True)
            self.assertAlmostEqual(b.units[2].root_until, 4.7)
            self.assertAlmostEqual(b.units[3].root_until, 2.7)
            self.assertEqual(b.units[0].kw_count['ctrl_chain'], 1)

    def test_impact_combo_spread_retaliate_last_stand_params_take_effect(self):
        # impact.deepen distance & bonus (when combined with impact.payoff via option_by_id)
        with patch.dict(kw.TEMPLATES['impact']['deepen']['params'], {'distance': 2, 'bonus': 1.0}), \
             patch.dict(kw.TEMPLATES['impact']['payoff']['params'], {'damage': .20, 'stun': 1.2}):
            # Open space: extra push moves 2 cells (from (2, 2) -> (2, 0))
            b = _battle([_piece(7, 2, ('9:2:deepen:impact',))], [_piece(66, 2)],
                        pos_a=[(2, 3)], pos_b=[(2, 2)])
            arena_v3._on_knockback(b, b.units[0], b.units[1], (2, 3), 1.0, None, 0)
            self.assertEqual(b.units[1].pos, (2, 0))

            # Edge collision: impact.deepen.bonus multiplies impact.payoff damage (1 + 1.0 = 2.0x)
            b2 = _battle([_piece(7, 3, ('9:2:deepen:impact', '9:3:inspiration:impact'))],
                         [_piece(66, 2)], pos_a=[(2, 3)], pos_b=[(2, 0)])
            b2.units[0].pos = (2, 1)
            hp_before = b2.units[1].hp
            arena_v3._on_knockback(b2, b2.units[0], b2.units[1], (2, 1), 1.0, None, 0)
            expected = int(b2.units[0].attack * .20 * 2.0)
            self.assertAlmostEqual(hp_before - b2.units[1].hp, expected, delta=2)
            self.assertAlmostEqual(b2.units[1]._st.stun_until, 2.2)

        # impact.keystone chain=2 pushes blocked ally 2 cells (from (2, 2) -> (2, 0))
        with patch.dict(kw.TEMPLATES['impact']['keystone']['params'], {'chain': 2}):
            b = _battle([_piece(7, 3, ('9:3:keystone:impact',))],
                        [_piece(66, 2), _piece(74, 2)],
                        pos_a=[(2, 4)], pos_b=[(2, 2), (2, 1)])
            b.units[1].pos, b.units[2].pos = (2, 3), (2, 2)
            arena_v3._on_knockback(b, b.units[0], b.units[1], (2, 4), 1.0, None, 0)
            self.assertEqual(b.units[2].pos, (2, 0))

        # combo.keystone coefficient=1.0 fires on the very 1st extra hit
        with patch.dict(kw.TEMPLATES['combo']['keystone']['params'], {'coefficient': 1.0}):
            b = _battle([_piece(255, 3, ('257:3:keystone:combo',))], [_piece(7, 2)])
            arena_v3._extra_hit(b, b.units[0], b.units[1], 1.0)
            self.assertEqual(b.units[1].kw_marks['burn'], 1)

        # spread.keystone stacks=0 disables copy; stacks=2 copies 2 stacks
        with patch.dict(kw.TEMPLATES['spread']['keystone']['params'], {'stacks': 0}):
            b = _battle([_piece(116, 3, ('230:3:keystone:spread',))],
                        [_piece(7, 2), _piece(66, 2)], pos_a=[(1, 3)], pos_b=[(1, 1), (0, 1)])
            b.units[1].kw_marks['burn'] = 2
            arena_v3._on_primary(b, b.units[0], b.units[1], 1.0, 0, 50, {'type': 'WATER'})
            self.assertEqual(b.units[2].kw_marks['burn'], 0)

        with patch.dict(kw.TEMPLATES['spread']['keystone']['params'], {'stacks': 2}):
            b = _battle([_piece(116, 3, ('230:3:keystone:spread',))],
                        [_piece(7, 2), _piece(66, 2)], pos_a=[(1, 3)], pos_b=[(1, 1), (0, 1)])
            b.units[1].kw_marks['burn'] = 2
            arena_v3._on_primary(b, b.units[0], b.units[1], 1.0, 0, 50, {'type': 'WATER'})
            self.assertEqual(b.units[2].kw_marks['burn'], 2)

        # retaliate.deepen.flinch=False suppresses flinch; retaliate.keystone mult=3.0 scales reflect
        with patch.dict(kw.TEMPLATES['retaliate']['deepen']['params'], {'flinch': False}):
            b = _battle([_piece(66, 2)], [_piece(29, 2, ('31:2:deepen:retaliate',))],
                        pos_a=[(2, 3)], pos_b=[(2, 2)])
            arena_v3._defender_side(b, b.units[0], b.units[1], 100, 1.0, None)
            self.assertFalse(status.stunned(b.units[0], 1.0))

        with patch.dict(kw.TEMPLATES['retaliate']['keystone']['params'], {'reflect': .20, 'mult': 3.0}):
            b = _battle([_piece(66, 2)], [_piece(29, 3, ('31:3:keystone:retaliate',))],
                        pos_a=[(2, 3)], pos_b=[(2, 2)])
            b.units[0].taunt_source_idx = b.units[1].idx
            b.units[0].taunt_until = 5.
            hp_before = b.units[0].hp
            arena_v3._defender_side(b, b.units[0], b.units[1], 100, 1.0, None)
            self.assertEqual(hp_before - b.units[0].hp, 60)

        # last_stand.link.survive, last_stand.deepen.haste, last_stand.keystone bonus/reduction
        with patch.dict(kw.TEMPLATES['last_stand']['link']['params'], {'survive': .40}), \
             patch.dict(kw.TEMPLATES['last_stand']['deepen']['params'], {'haste': .50}), \
             patch.dict(kw.TEMPLATES['last_stand']['keystone']['params'], {'bonus': .80, 'reduction': .50}):
            b = _battle(
                [_piece(147, 3, ('149:2:deepen:last_stand', '149:3:keystone:last_stand')),
                 _piece(74, 2, ('76:2:link:last_stand',))],
                [_piece(7, 2)],
            )
            u0, u1, enemy = b.units[0], b.units[1], b.units[2]
            u1.hp = 0
            self.assertTrue(arena_v3.prevent_death(b, u1, 1.0))
            self.assertEqual(u1.hp, int(u1.max_hp * .40))
            u0.hp = int(u0.max_hp * .25)
            self.assertAlmostEqual(arena_v3.haste(u0, 1.0), 1.50)
            u0.kw_stand_until = 5.
            atk_rows = dict((r[2], r[3]) for r in arena_v3.damage_factors(b, u0, enemy, None, 1.0))
            def_rows = dict((r[2], r[3]) for r in arena_v3.damage_factors(b, enemy, u0, None, 1.0))
            self.assertAlmostEqual(atk_rows['last_stand.keystone'], 1.80)
            self.assertAlmostEqual(def_rows['last_stand.keystone'], .50)

    def test_payoff_and_tempo_guard_params_take_effect(self):
        with patch.dict(kw.TEMPLATES['burn']['payoff']['params'], {'per_stack': .10, 'cap': .50}), \
             patch.dict(kw.TEMPLATES['charge']['payoff']['params'], {'per_stack': .15, 'cap': 2}), \
             patch.dict(kw.TEMPLATES['heal']['payoff']['params'], {'bonus': .35, 'heal': .12}):
            b = _battle(
                [_piece(58, 3, ('59:3:payoff:burn',)),
                 _piece(155, 3, ('157:3:payoff:charge',)),
                 _piece(43, 3, ('45:3:payoff:heal',))],
                [_piece(7, 2)],
                pos_a=[(0, 3), (1, 3), (2, 3)], pos_b=[(0, 1)],
            )
            u_burn, u_charge, u_heal, enemy = b.units
            enemy.kw_marks['burn'] = 6
            rows = {r[2]: r[3] for r in arena_v3.damage_factors(b, u_burn, enemy, None, 1.0)}
            self.assertAlmostEqual(rows['burn.payoff'], 1.50)

            for _ in range(5):
                arena_v3._after_charge(b, u_heal, u_charge, 1.0)
            self.assertEqual(u_charge.kw_charge_stacks, 2)
            rows_c = {r[2]: r[3] for r in arena_v3.damage_factors(b, u_charge, enemy, {'id': 'm'}, 1.0)}
            self.assertAlmostEqual(rows_c['charge.payoff'], 1.30)

            u_charge.hp = u_charge.max_hp // 2
            hp_before = u_charge.hp
            arena_v3._on_cast(b, u_heal, 1.0, 0)
            self.assertAlmostEqual(u_charge.hp - hp_before, int(u_charge.max_hp * .12), delta=2)
            rows_h = {r[2]: r[3] for r in arena_v3.damage_factors(b, u_charge, enemy, None, 1.5)}
            self.assertAlmostEqual(rows_h['heal.payoff'], 1.35)

    def test_reconciled_five_discrepancies_table_code_text(self):
        # 1. spread.keystone declares stacks=1 (no coefficient=0.5) and copies 1 stack
        self.assertEqual(kw.TEMPLATES['spread']['keystone']['params'], {'stacks': 1})
        self.assertIn('1 层', kw.TEMPLATES['spread']['keystone']['text'])

        # 2. impact.deepen is team-shared (team_has): legal teammate combo triggers +50% collision
        # Blastoise (9: main=impact) legally picks impact.deepen; Nidoking (34: sub=impact) legally picks impact.payoff
        self.assertIn('9:2:deepen:impact', [o['id'] for o in kw.fixed_options(9, 2)])
        self.assertIn('34:3:payoff:impact', [o['id'] for o in kw.fixed_options(34, 3)])

        b_solo = _battle([_piece(32, 3, ('34:3:payoff:impact',))], [_piece(66, 2)],
                         pos_a=[(2, 3)], pos_b=[(2, 0)])
        b_solo.units[0].pos = (2, 1)
        hp_solo = b_solo.units[1].hp
        arena_v3._on_knockback(b_solo, b_solo.units[0], b_solo.units[1], (2, 1), 1.0, None, 0)
        dmg_solo = hp_solo - b_solo.units[1].hp

        b_team = _battle([_piece(32, 3, ('34:3:payoff:impact',)), _piece(7, 2, ('9:2:deepen:impact',))],
                         [_piece(66, 2)], pos_a=[(2, 3), (0, 4)], pos_b=[(2, 0)])
        b_team.units[0].pos = (2, 1)
        hp_team = b_team.units[2].hp
        arena_v3._on_knockback(b_team, b_team.units[0], b_team.units[2], (2, 1), 1.0, None, 0)
        dmg_team = hp_team - b_team.units[2].hp
        self.assertAlmostEqual(dmg_team, int(b_team.units[0].attack * .15 * 1.5), delta=2)
        self.assertGreater(dmg_team, dmg_solo)
        self.assertTrue(b_team.fx.ledger.has(0, 'keyword', 'impact.deepen'))

        # Dead impact.deepen teammate no longer shares the bonus
        b_dead = _battle([_piece(32, 3, ('34:3:payoff:impact',)), _piece(7, 2, ('9:2:deepen:impact',))],
                         [_piece(66, 2)], pos_a=[(2, 3), (0, 4)], pos_b=[(2, 0)])
        b_dead.units[0].pos = (2, 1)
        b_dead.units[1].hp = 0
        hp_dead = b_dead.units[2].hp
        arena_v3._on_knockback(b_dead, b_dead.units[0], b_dead.units[2], (2, 1), 1.0, None, 0)
        self.assertEqual(hp_dead - b_dead.units[2].hp, dmg_solo)

        # 3. toxin.deepen & frost.deepen declare stacks=1 explicitly in params & text
        self.assertEqual(kw.TEMPLATES['toxin']['deepen']['params']['stacks'], 1)
        self.assertEqual(kw.TEMPLATES['frost']['deepen']['params']['stacks'], 1)
        self.assertIn('+1 层', kw.TEMPLATES['toxin']['deepen']['text'])
        self.assertIn('+1 层', kw.TEMPLATES['frost']['deepen']['text'])
        with patch.dict(kw.TEMPLATES['toxin']['deepen']['params'], {'stacks': 3}), \
             patch.dict(kw.TEMPLATES['frost']['deepen']['params'], {'stacks': 2}):
            b = _battle([_piece(32, 2, ('34:2:deepen:toxin',)), _piece(90, 2, ('91:2:deepen:frost',))],
                        [_piece(7, 2)])
            arena_v3.add_marks(b, b.units[0], b.units[2], 'toxin', 1, 0.)
            arena_v3.add_marks(b, b.units[1], b.units[2], 'frost', 1, 0.)
            self.assertEqual(b.units[2].kw_marks['toxin'], 4)
            self.assertEqual(b.units[2].kw_marks['frost'], 3)

        # 4. burn.keystone detonates at effective cap (10 normally, 12 with affliction tier 3)
        self.assertNotIn('detonate', kw.TEMPLATES['burn']['keystone']['params'])
        self.assertEqual(kw.TEMPLATES['burn']['keystone']['params'], {'cap': 10, 'seconds': 3})
        self.assertNotIn('满 10 层', kw.TEMPLATES['burn']['keystone']['text'])
        self.assertNotIn('满 10 层', kw.SIGNATURE[6][3][0]['text'])
        b_aff6 = _battle([_piece(4, 3, ('6:3:keystone:burn',))], [_piece(7, 2)])
        b_aff6.kw_tiers[0]['affliction'] = 3
        self.assertEqual(arena_v3.mark_cap(b_aff6, 0, 'burn'), 12)
        arena_v3.add_marks(b_aff6, b_aff6.units[0], b_aff6.units[1], 'burn', 10, 0.)
        self.assertEqual(b_aff6.units[1].kw_marks['burn'], 10, 'affliction 6 cap=12 does not detonate at 10')
        hp_before = b_aff6.units[1].hp
        arena_v3.add_marks(b_aff6, b_aff6.units[0], b_aff6.units[1], 'burn', 2, 0.5)
        self.assertEqual(b_aff6.units[1].kw_marks['burn'], 0)
        self.assertLess(b_aff6.units[1].hp, hp_before)

        # 5. field.link (cells=1) vs field.deepen (cells=3) clear division of labor
        self.assertEqual(kw.TEMPLATES['field']['link']['params']['cells'], 1)
        self.assertEqual(kw.TEMPLATES['field']['deepen']['params']['cells'], 3)
        b_fl = _battle([_piece(258, 2, ('260:2:link:field',))], [_piece(7, 2)],
                       pos_a=[(2, 3)], pos_b=[(2, 2)])
        arena_v3._on_primary(b_fl, b_fl.units[0], b_fl.units[1], 1.0, 0, 50, {'type': 'WATER'})
        self.assertEqual(len(arena_fields._fields(b_fl)[0]['cells']), 1)

        b_fd = _battle([_piece(246, 2, ('248:2:deepen:field',))], [_piece(7, 2)],
                       pos_a=[(2, 3)], pos_b=[(2, 2)])
        arena_v3._on_primary(b_fd, b_fd.units[0], b_fd.units[1], 1.0, 0, 50, {'type': 'ROCK'})
        self.assertEqual(len(arena_fields._fields(b_fd)[0]['cells']), 3)

    def test_section_b_auxiliary_params_and_scope_alignment(self):
        # §B.1 text/scope alignment
        self.assertNotIn('结束时', kw.TEMPLATES['frost']['keystone']['text'])
        self.assertIn('定身', kw.TEMPLATES['control']['deepen']['text'])
        self.assertNotIn('每 3 秒一次', kw.option_by_id('26:3:inspiration:overload')['text'])
        self.assertIn('3 秒一次', kw.option_by_id('6:3:inspiration:blaze_toxin')['text'])

        # §B.2 auxiliary constants now read from TEMPLATES.params
        with patch.dict(kw.TEMPLATES['exposed']['deepen']['params'], {'cap': .50, 'bonus': .25}), \
             patch.dict(kw.TEMPLATES['exposed']['payoff']['params'], {'every': 5.}), \
             patch.dict(kw.TEMPLATES['daunt']['link']['params'], {'duration': 7.}), \
             patch.dict(kw.TEMPLATES['daunt']['keystone']['params'], {'duration': 9.}), \
             patch.dict(kw.TEMPLATES['control']['deepen']['params'], {'every': 6.}), \
             patch.dict(kw.TEMPLATES['field']['link']['params'], {'duration': 11.}), \
             patch.dict(kw.TEMPLATES['field']['keystone']['params'], {'cells': 2, 'duration': 12.}), \
             patch.dict(kw.TEMPLATES['drain']['keystone']['params'], {'threshold': 50}), \
             patch.dict(kw.TEMPLATES['drain']['payoff']['params'], {'threshold': 60}), \
             patch.dict(kw.TEMPLATES['shield']['keystone']['params'], {'every': 8.}), \
             patch.dict(kw.TEMPLATES['heal']['payoff']['params'], {'duration': 7.}), \
             patch.dict(kw.TEMPLATES['retaliate']['deepen']['params'], {'every': 7.}), \
             patch.dict(kw.TEMPLATES['spread']['payoff']['params'], {'cap': 1}), \
             patch.dict(kw.TEMPLATES['last_stand']['deepen']['params'], {'threshold': .80}), \
             patch.dict(kw.TEMPLATES['last_stand']['keystone']['params'], {'threshold': .60, 'duration': 9.}), \
             patch.dict(kw.TEMPLATES['last_stand']['payoff']['params'], {'step': .20}):
            # exposed.deepen.cap
            b = _battle([_piece(127, 2, ('127:2:deepen:exposed',))], [_piece(7, 2)])
            b.units[1].vulnerable_fraction, b.units[1].vulnerable_until = .20, 5.
            arena_v3._on_primary(b, b.units[0], b.units[1], 1.0, 0, 50, {'type': 'BUG'})
            self.assertAlmostEqual(b.units[1].vulnerable_fraction, .45)

            # exposed.payoff.every
            b = _battle([_piece(170, 3, ('171:3:payoff:exposed',))], [_piece(7, 2)])
            b.units[1].vulnerable_fraction, b.units[1].vulnerable_until = .10, 10.
            arena_v3._attacker_side(b, b.units[0], b.units[1], 100, 1.0, None, True)
            self.assertAlmostEqual(b.units[0].kw_cd['exposed.payoff'], 6.0)

            # daunt.link.duration & daunt.keystone.duration
            b_dl = _battle([_piece(174, 2, ('40:2:link:daunt',))], [_piece(7, 2)])
            arena_v3._on_primary(b_dl, b_dl.units[0], b_dl.units[1], 1.0, 0, 50, {'type': 'NORMAL'})
            self.assertAlmostEqual(b_dl.units[1].kw_daunt_until, 8.0)
            b_dk = _battle([_piece(129, 3, ('130:3:keystone:daunt',))], [_piece(7, 2)])
            arena_v3._on_start(b_dk, 0.0)
            self.assertAlmostEqual(b_dk.units[1].kw_daunt_until, 9.0)

            # control.deepen.every
            b = _battle([_piece(114, 2, ('114:2:deepen:control',))], [_piece(7, 2)])
            b.units[1].root_until = 5.0
            arena_v3._attacker_side(b, b.units[0], b.units[1], 50, 1.0, None, True)
            self.assertAlmostEqual(b.units[0].kw_cd[('ctrl+', b.units[1].idx)], 7.0)

            # field.link.duration & field.keystone.cells/duration
            b = _battle([_piece(258, 2, ('260:2:link:field',))], [_piece(7, 2)],
                        pos_a=[(2, 3)], pos_b=[(2, 2)])
            arena_v3._on_primary(b, b.units[0], b.units[1], 1.0, 0, 50, {'type': 'WATER'})
            self.assertAlmostEqual(arena_fields._fields(b)[0]['expires_at'], 12.0)

            b_fk = _battle([_piece(246, 3, ('248:3:keystone:field',))], [_piece(7, 2)],
                           pos_a=[(2, 4)], pos_b=[(2, 1)])
            arena_v3._on_start(b_fk, 0.0)
            f_fk = arena_fields._fields(b_fk)[0]
            self.assertEqual(len(f_fk['cells']), 2)
            self.assertAlmostEqual(f_fk['expires_at'], 12.0)

            # drain.keystone.threshold & drain.payoff.threshold
            b = _battle([_piece(92, 3, ('94:3:keystone:drain',)), _piece(142, 3, ('142:3:payoff:drain',))],
                        [_piece(7, 2)])
            b.units[2].energy = 45
            hp_before = b.units[2].hp
            arena_v3._on_primary(b, b.units[0], b.units[2], 1.0, 0, 50, {'type': 'GHOST'})
            self.assertLess(b.units[2].hp, hp_before)
            rows_d = {r[2]: r[3] for r in arena_v3.damage_factors(b, b.units[1], b.units[2], None, 1.0)}
            self.assertIn('drain.payoff', rows_d)

            # shield.keystone.every & retaliate.deepen.every
            b = _battle([_piece(66, 2)],
                        [_piece(280, 3, ('282:3:keystone:shield',)), _piece(29, 2, ('31:2:deepen:retaliate',))],
                        pos_a=[(2, 3)], pos_b=[(2, 2), (1, 2)])
            b.units[2].pos = (1, 3)
            b.units[1].kw_prev_shield = 50
            b.units[1].shield = 0
            arena_v3._defender_side(b, b.units[0], b.units[1], 50, 1.0, None)
            self.assertAlmostEqual(b.units[1].kw_cd['shield.keystone'], 9.0)
            arena_v3._defender_side(b, b.units[0], b.units[2], 50, 1.0, None)
            self.assertAlmostEqual(b.units[2].kw_cd[('spike', b.units[0].idx)], 8.0)

            # heal.payoff.duration
            b = _battle([_piece(43, 3, ('45:3:payoff:heal',)), _piece(7, 2)], [_piece(66, 2)],
                        pos_a=[(0, 3), (1, 3)], pos_b=[(0, 1)])
            arena_v3._on_cast(b, b.units[0], 1.0, 0)
            self.assertAlmostEqual(b.units[1].kw_grateful_until, 8.0)

            # spread.payoff.cap
            b = _battle([_piece(72, 3, ('73:3:payoff:spread',))],
                        [_piece(7, 2), _piece(66, 2), _piece(74, 2)],
                        pos_a=[(1, 3)], pos_b=[(1, 1), (0, 1), (2, 1)])
            rows_sp = {r[2]: r[3] for r in arena_v3.damage_factors(b, b.units[0], b.units[1], {'id': 'm'}, 1.0)}
            self.assertAlmostEqual(rows_sp['spread.payoff'], 1.06)

            # last_stand.deepen.threshold, last_stand.keystone.threshold/duration, last_stand.payoff.step
            b = _battle([_piece(147, 3, ('149:2:deepen:last_stand', '149:3:keystone:last_stand')),
                         _piece(74, 3, ('76:3:payoff:last_stand',))], [_piece(7, 2)])
            u_ls, u_po, enemy = b.units
            u_ls.hp = int(u_ls.max_hp * .70)
            self.assertAlmostEqual(arena_v3.haste(u_ls, 1.0), 1.20)
            u_ls.hp = int(u_ls.max_hp * .55)
            arena_v3._defender_side(b, enemy, u_ls, 10, 1.0, None)
            self.assertAlmostEqual(u_ls.kw_stand_until, 10.0)
            u_po.hp = int(u_po.max_hp * .55)  # 45% missing -> 2 steps of 20% = +6%
            rows_po = {r[2]: r[3] for r in arena_v3.damage_factors(b, u_po, enemy, None, 1.0)}
            self.assertAlmostEqual(rows_po['last_stand.payoff'], 1.06)


if __name__ == '__main__':
    unittest.main()
