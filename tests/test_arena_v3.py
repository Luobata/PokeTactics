"""arena_v3 keyword edition: marks, picks, reactions, axes, sessions and saves (docs/77)."""
import random
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
for path in (ROOT / 'sim', ROOT / 'tools' / 'acceptance', ROOT / 'tools' / 'mockups'):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import arena  # noqa: E402
import arena_depth  # noqa: E402
import arena_families as families  # noqa: E402
import arena_keywords as kw  # noqa: E402
import arena_session  # noqa: E402
import arena_v3  # noqa: E402
import combat  # noqa: E402
import status  # noqa: E402


def piece(fid, star=1, picks=(), branch=None):
    branch = branch or families.FAMILIES[fid][1][0][-1]
    p = families.make_piece(fid, star, branch if star > 1 or len(families.FAMILIES[fid][1]) == 1 else None)
    p.skill_mods = tuple(picks)
    return p


def battle(a, b, seed=1, ruleset='arena_v3', terrain=None):
    return combat.Battle(a, b, random.Random(seed), layout='back', ruleset=ruleset,
                         stat_mode='budget_v1', arena_teams=[[], []], arena_terrain=terrain,
                         positions_a=[(c, 4) for c in range(len(a))],
                         positions_b=[(c, 1) for c in range(len(b))])


def pick(final, star, slot, board=None):
    return next(o['id'] for o in kw.star_options(final, star, board or {}) if o['slot'] == slot)


class EditionTest(unittest.TestCase):
    def test_only_v3_battles_carry_the_keyword_layer(self):
        for ruleset, expected in (('arena_v1', False), ('arena_v2', False), ('arena_v3', True)):
            b = battle([piece(4, 1)], [piece(7, 1)], ruleset=ruleset)
            self.assertEqual(getattr(b, 'keywords', False), expected, ruleset)
            self.assertEqual(getattr(b.units[0], 'kw_on', False), expected, ruleset)

    def test_v3_star_curve(self):
        self.assertAlmostEqual(arena_depth.apply_stat_curve(None, 3, 3, 'arena_v3') / arena_depth.TIER_SCALE[3], 2.6)
        self.assertEqual(arena_depth.apply_stat_curve(None, 3, 1, 'arena_v2') / arena_depth.TIER_SCALE[1], 3.2)

    def test_v3_battle_is_deterministic(self):
        a = [piece(4, 3, (pick(6, 2, 'deepen'), pick(6, 3, 'keystone'))), piece(32, 2, (pick(34, 2, 'deepen'),))]
        b = [piece(7, 2, (pick(9, 2, 'link'),)), piece(172, 3, (pick(26, 2, 'deepen'), pick(26, 3, 'keystone')))]
        first, second = battle(a, b, seed=5), battle(a, b, seed=5)
        first.run(), second.run()
        self.assertEqual(first.events, second.events)


class MarkTest(unittest.TestCase):
    def setUp(self):
        self.b = battle([piece(4, 2), piece(32, 2)], [piece(7, 2), piece(66, 2)])
        self.src, self.ally = self.b.units[0], self.b.units[1]
        self.tgt = self.b.units[2]

    def test_burn_and_toxin_coexist_and_respect_immunity(self):
        arena_v3.add_marks(self.b, self.src, self.tgt, 'burn', 2, 0.)
        arena_v3.add_marks(self.b, self.ally, self.tgt, 'toxin', 2, 0.)
        self.assertEqual((self.tgt.kw_marks['burn'], self.tgt.kw_marks['toxin']), (2, 2))
        fire_unit = battle([piece(7, 2)], [piece(4, 2)]).units[1]
        self.assertEqual(arena_v3.add_marks(self.b, self.src, fire_unit, 'burn', 2, 0.), 0)

    def test_marks_cap_and_expire(self):
        arena_v3.add_marks(self.b, self.src, self.tgt, 'burn', 20, 0.)
        self.assertEqual(self.tgt.kw_marks['burn'], arena_v3.MARK_CAP['burn'])
        self.b.kw_next_dot = 5.
        arena_v3._on_tick(self.b, 5.)
        self.assertEqual(self.tgt.kw_marks['burn'], 0)

    def test_shock_threshold_paralyzes(self):
        arena_v3.add_marks(self.b, self.src, self.tgt, 'shock', 3, 0.)
        self.assertEqual(self.tgt._st.debuff, 'para')
        self.assertEqual(self.tgt.kw_marks['shock'], 0)

    def test_frost_threshold_freezes(self):
        arena_v3.add_marks(self.b, self.src, self.tgt, 'frost', 4, 0.)
        self.assertEqual(self.tgt._st.debuff, 'freeze')

    def test_major_burn_bridges_into_marks(self):
        self.assertTrue(status.apply_debuff(self.b, self.tgt, 'burn', 0., source=self.src))
        self.assertEqual(self.tgt.kw_marks['burn'], arena_v3.BRIDGE_STACKS)

    def test_blaze_toxin_reaction_detonates_both(self):
        hp = self.tgt.hp
        arena_v3.add_marks(self.b, self.src, self.tgt, 'burn', 3, 0.)
        arena_v3.add_marks(self.b, self.ally, self.tgt, 'toxin', 3, 0.)
        self.assertEqual((self.tgt.kw_marks['burn'], self.tgt.kw_marks['toxin']), (0, 0))
        self.assertLess(self.tgt.hp, hp)
        self.assertTrue(self.b.fx.ledger.has(0, 'reaction', 'blaze_toxin'))

    def test_execution_needs_exposed_and_controlled(self):
        self.tgt.vulnerable_until, self.tgt.vulnerable_fraction = 9., .1
        self.assertFalse(any(r[2] == 'execution' for r in arena_v3.damage_factors(self.b, self.src, self.tgt, None, 0.)))
        self.tgt.root_until = 9.
        self.assertTrue(any(r[2] == 'execution' for r in arena_v3.damage_factors(self.b, self.src, self.tgt, None, 0.)))


class BalancePassTest(unittest.TestCase):
    """docs/79 balance pass: affliction tiers read marks, offense haste, Charizard's 乘风."""

    def setUp(self):
        self.b = battle([piece(4, 2), piece(32, 2)], [piece(7, 2), piece(66, 2), piece(74, 2)])
        self.src, self.tgt = self.b.units[0], self.b.units[2]

    def test_affliction_two_gives_energy_on_marks(self):
        self.b.kw_tiers[0]['affliction'] = 1
        self.src.energy = 0
        arena_v3.add_marks(self.b, self.src, self.tgt, 'burn', 1, 0.)
        self.assertEqual(self.src.energy, 8)
        arena_v3.add_marks(self.b, self.src, self.tgt, 'burn', 1, 1.)
        self.assertEqual(self.src.energy, 8, 'two-second cooldown per member')

    def test_affliction_four_spreads_marks_on_death(self):
        self.b.kw_tiers[0]['affliction'] = 2
        arena_v3.add_marks(self.b, self.src, self.tgt, 'burn', 4, 0.)
        near = min((u for u in self.b.units if u.team == 1 and u is not self.tgt),
                   key=lambda u: (arena_v3._dist(u, self.tgt), u.local_idx))
        self.tgt.hp = 0
        arena_v3._on_death(self.b, self.tgt, self.src, 1.)
        self.assertEqual(near.kw_marks['burn'], 2)

    def test_offense_members_attack_faster(self):
        self.assertEqual(arena_v3.haste(self.src, 0.), 1.)
        self.src.kw_offense_haste = True
        self.assertAlmostEqual(arena_v3.haste(self.src, 0.), 1.10)

    def test_ride_wind_burns_without_leaping(self):
        ride = next(o['id'] for o in kw.star_options(6, 2) if o['impl'] == 'sig_ride_wind')
        b = battle([piece(4, 2, (ride,))], [piece(7, 2), piece(66, 2), piece(74, 2)])
        unit = b.units[0]
        start = unit.pos
        arena_v3._on_start(b, 0.)
        self.assertEqual(unit.pos, start)
        self.assertEqual(sum(1 for u in b.units if u.team == 1 and u.kw_marks['burn'] == 2), 2)


class NativeRiderTest(unittest.TestCase):
    def _cast_marks(self, star):
        b = battle([piece(4, star)], [piece(7, 2)], seed=3)
        b.run()
        return [e for e in b.events if e[1] == 'effect' and e[4] == 'mark_burn' and e[2] == 0]

    def test_fire_native_skill_seeds_burn_at_every_star(self):
        self.assertTrue(self._cast_marks(1))
        self.assertTrue(self._cast_marks(2))


class PickTest(unittest.TestCase):
    def test_all_reachable_picks_fire_in_battles(self):
        """Smoke: random 2★/3★ teams with every pick type; nearly every impl must show up in a ledger."""
        fids = sorted(families.FAMILIES)
        seen, impls = set(), set()
        for seed in range(320):
            rng = random.Random(seed)
            teams = []
            for _ in range(2):
                team = []
                for _ in range(6):
                    fid = rng.choice(fids)
                    final = rng.choice(families.FAMILIES[fid][1])[-1]
                    if fid in families.RARE:
                        team.append(families.make_piece(fid, 1, final))
                        continue
                    star = rng.choice((2, 3))
                    chosen = [rng.choice(kw.star_options(final, 2))['id']]
                    if star == 3:
                        chosen.append(rng.choice(kw.star_options(final, 3, {a: rng.randrange(4) for a in kw.AXIS_ORDER},
                                                                 seed=seed))['id'])
                    p = families.make_piece(fid, star, final)
                    p.skill_mods = tuple(chosen)
                    impls.update(kw.option_by_id(k)['impl'] for k in chosen)
                    team.append(p)
                teams.append(team)
            terrain = (None, 'highland', 'mana_spring', 'brambles', 'sanctum', 'swamp', 'embers')[seed % 7]
            b = combat.Battle(teams[0], teams[1], random.Random(seed), layout='back', ruleset='arena_v3',
                              stat_mode='budget_v1', arena_teams=[[], []], arena_terrain=terrain,
                              positions_a=[(c, 4 + c % 2) for c in range(6)],
                              positions_b=[(c, 1 - c % 2) for c in range(6)])
            b.run()
            for team in (0, 1):
                for row in b.fx.ledger.view(team):
                    if row['source'] == 'keyword' and any(row[f] for f in ('triggers', 'damage', 'heal', 'shield',
                                                                             'energy', 'estimated', 'passive')):
                        seen.add(row['id'])
        missing = impls - seen
        self.assertLessEqual(len(missing), 4, sorted(missing))
        self.assertGreater(len(seen & impls), 60)

    def test_legendaries_carry_their_keystone(self):
        b = battle([families.make_piece(150, 1, 150)], [piece(7, 2)])
        self.assertIn('echo.keystone', b.units[0].kw_impls)


class SessionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import demo
        cls.demo = demo

    def setUp(self):
        self.patches = [patch.object(self.demo, '_autosave', lambda *a, **k: None)] \
            if hasattr(self.demo, '_autosave') else []
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def new(self, seed=4242):
        s = self.demo._new_session(seed, {'mode': 'arena', 'edition': 'v3'})
        self.assertEqual(s.ruleset, 'arena_v3')
        for reward in list(s.arena_augments_pending):
            arena.claim_augment(s, reward['id'], reward['options'][0]['id'])
        return s

    def test_star_up_offers_keyword_picks_and_saves_them(self):
        from shop import OwnedPiece
        s = self.new()
        copies = [OwnedPiece(piece(4), families.FAMILIES[4][0]) for _ in range(3)]
        for _ in copies:
            s.pool.take(4)
        s.player.bench.extend(copies)
        s.combine_player()
        owned = next(o for o in s.player.all_pieces() if o.piece.family_id == 4 and o.piece.star == 2)
        options = arena_session.pending_mod_options(owned, s.player, s.ruleset, s.seed)
        self.assertEqual(len(options), 3)
        self.assertTrue(all(':' in row['id'] for row in options))
        message = arena_session.choose_mod(owned, options[1]['id'], s.player, s.ruleset, s.seed)
        self.assertIn('升星词条', message)
        self.assertEqual(arena_session.pending_mod_options(owned, s.player, s.ruleset, s.seed), [])
        self.assertTrue(arena_session.valid_mod(owned, options[1]['id'], 'arena_v3', 0))
        self.assertFalse(arena_session.valid_mod(owned, 'amplify', 'arena_v3', 0))
        self.assertFalse(arena_session.valid_mod(owned, options[1]['id'], 'arena_v2', 0))
        from session_save import SessionCodec
        codec = SessionCodec()
        s.ensure_unit_ids()
        encoded = codec.encode(s)
        restored = codec.decode(encoded, 5)
        self.assertEqual(codec.encode(restored), encoded)
        again = next(o for o in restored.player.bench if o.uid == owned.uid)
        self.assertEqual(list(again.skill_mods), list(owned.skill_mods))
        # A v2 modifier id is rejected inside a v3 save.
        tampered = codec.encode(s)
        import json
        text = json.dumps(tampered, ensure_ascii=False).replace(options[1]['id'], 'amplify')
        with self.assertRaises(ValueError):
            codec.decode(json.loads(text), 5)

    def test_state_exposes_keywords_only_in_v3(self):
        s = self.new()
        st = self.demo.state_json(s)
        self.assertEqual([a['id'] for a in st['keywords']['axes']], list(kw.AXIS_ORDER))
        self.assertEqual(len(st['keywords']['reactions']), len(kw.REACTIONS))
        self.assertTrue(all(len(card['keywords']) >= 2 for card in st['shop'] if card))
        v2 = self.demo._new_session(4242, {'mode': 'arena', 'edition': 'v2'})
        st2 = self.demo.state_json(v2)
        self.assertNotIn('keywords', st2)
        self.assertTrue(all('keywords' not in card for card in st2['shop'] if card))

    def test_bots_pick_keywords_during_a_game(self):
        s = self.new(seed=11)
        for _ in range(14):
            if s.phase == 'over':
                break
            if s.phase == 'battle':
                s.next_round()
            s.arena_augments_pending = []
            for row in s.arena_component_choices:
                if row['status'] == 'pending' and row['seat'] == 0:
                    row.update(status='closed', closed_reason='test_skip')
            s.end_prep()
        picks = [k for bot in s.bots for o in bot.all_pieces() for k in (getattr(o, 'skill_mods', None) or ())]
        self.assertTrue(picks, 'bots reached 2★ by round 14')
        self.assertTrue(all(':' in k for k in picks))


if __name__ == '__main__':
    unittest.main()
