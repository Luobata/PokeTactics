"""arena_v4 (docs/83): four-axis panels, signature as trait, 2★ route choice with automatic 3★."""
import json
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
import arena_families as families  # noqa: E402
import arena_keywords as kw  # noqa: E402
import arena_session  # noqa: E402
import arena_traits  # noqa: E402
import combat  # noqa: E402
import stat_budget  # noqa: E402


def piece(fid, star=1, picks=(), branch=None):
    branch = branch or families.FAMILIES[fid][1][0][-1]
    p = families.make_piece(fid, star, branch if star > 1 or len(families.FAMILIES[fid][1]) == 1 else None)
    p.skill_mods = tuple(picks)
    return p


def battle(a, b, ruleset='arena_v4', seed=1):
    return combat.Battle(a, b, random.Random(seed), layout='back', ruleset=ruleset,
                         stat_mode='budget_v1', arena_teams=[[], []],
                         positions_a=[(c, 4) for c in range(len(a))],
                         positions_b=[(c, 1) for c in range(len(b))])


def route(final, slot):
    return next(r for r in kw.routes_for(final) if r['two']['slot'] == slot)


class PanelTest(unittest.TestCase):
    def test_same_tier_same_budget_bst_only_shapes_ratios(self):
        # 小拉达 (weak BST) and 皮卡丘 sit in the same tier and receive the same total.
        for tier in (1, 2, 3):
            totals = {sum(stat_budget.allocation_v4(sid, tier).values()) for sid in (19, 25, 4, 147)}
            self.assertEqual(len(totals), 1, tier)
        shape = stat_budget.allocation_v4(68, 2)
        self.assertGreater(shape['offense'], shape['speed'])

    def test_one_offense_axis(self):
        unit = battle([piece(4, 2)], [piece(7, 2)]).units[0]
        self.assertEqual(unit.attack, unit.sp_attack)
        self.assertEqual(unit.defense, unit.sp_defense)
        v3 = battle([piece(4, 2)], [piece(7, 2)], ruleset='arena_v3').units[0]
        self.assertNotEqual((v3.attack, v3.defense), (v3.sp_attack, v3.sp_defense))

    def test_role_multipliers(self):
        self.assertEqual(set(combat.ROLE_V4), {'attack', 'defense', 'support'})
        self.assertGreater(combat.ROLE_V4['defense']['dr'], 0)
        self.assertGreater(combat.ROLE_V4['support']['hp'], combat.ROLE_V4['attack']['hp'])


class ReferenceValueTest(unittest.TestCase):
    def test_panel_reference_values(self):
        import demo
        tank = demo._piece_view(piece(95, 3), ruleset='arena_v4')['stats']
        self.assertEqual(tank['damage_taken'], 0.93)
        self.assertEqual(tank['reference_defense'], stat_budget.REFERENCE_DEFENSE_V4)
        self.assertEqual(tank['effective_hp'],
                         round(tank['max_hp'] * tank['defense'] / stat_budget.REFERENCE_DEFENSE_V4 / 0.93))
        hit = stat_budget.basic_hit_v4(tank['atk'])
        self.assertAlmostEqual(tank['basic_dps'], round(hit / tank['attack_interval'], 1), places=1)
        carry = demo._piece_view(piece(32, 3), ruleset='arena_v4')['stats']
        self.assertEqual(carry['damage_taken'], 1.0)
        self.assertGreater(carry['basic_dps'], tank['basic_dps'])
        self.assertGreater(tank['effective_hp'], carry['effective_hp'])
        self.assertNotIn('basic_dps', demo._piece_view(piece(32, 3), ruleset='arena_v3')['stats'])

    def test_basic_hit_matches_battle_formula(self):
        rng = random.Random(3)
        rolls = [combat._damage(rng, 45, 40, 150, 70, 1.0, 1.0) for _ in range(4000)]
        self.assertAlmostEqual(sum(rolls) / len(rolls), stat_budget.basic_hit_v4(150), delta=0.6)


class EngineTest(unittest.TestCase):
    """docs/84: 撞墙, 雨天, 晴天."""

    def setUp(self):
        import arena_engines
        self.eng = arena_engines

    def duel(self, a, b, pa, pb, ruleset='arena_v4'):
        return combat.Battle(a, b, random.Random(1), layout='back', ruleset=ruleset, stat_mode='budget_v1',
                             arena_teams=[[], []], positions_a=pa, positions_b=pb, arena_climate=[('calm', 0.)])

    def test_wall_blocks_cells_and_pins(self):
        b = self.duel([piece(95, 2)], [piece(7, 2)], [(2, 4)], [(2, 2)])
        maker, target = b.units
        self.assertTrue(self.eng.place_wall(b, maker, target, 0.))
        self.assertIn((2, 1), b.rock_walls)                       # behind the target, away from the maker
        self.assertTrue(self.eng.pinned(b, target))
        self.assertIsNone(b._knock_cell(target, maker.pos))        # knockback is blocked by the wall
        self.assertFalse(self.eng.place_wall(b, maker, target, 0.), 'already pinned')
        import arena_fields
        self.assertFalse(arena_fields.move_unit(b, target, (2, 1), 0.))
        self.eng.expire(b, self.eng.WALL_SECONDS + .1)
        self.assertEqual(b.rock_walls, {})
        self.assertEqual(b._knock_cell(target, maker.pos), (2, 1))

    def test_collision_damage_stun_and_wall_break(self):
        b = self.duel([piece(95, 2)], [piece(7, 2)], [(2, 4)], [(2, 2)])
        maker, target = b.units
        self.eng.place_wall(b, maker, target, 0.)
        hp = target.hp
        dealt = self.eng.collide(b, maker, target, 1.)
        self.assertEqual(dealt, int(target.max_hp * self.eng.COLLISION['wall'][0]))
        self.assertEqual(target.hp, hp - dealt)
        self.assertEqual(self.eng.collide(b, maker, target, 1.5), 0, 'per-target cooldown')
        self.eng.collide(b, maker, target, 4.)
        self.assertEqual(b.rock_walls, {}, 'two hits break the wall')
        edge = self.duel([piece(95, 2)], [piece(7, 2)], [(2, 4)], [(2, 0)])
        self.assertEqual(self.eng.collide(edge, edge.units[0], edge.units[1], 1.),
                         int(edge.units[1].max_hp * self.eng.COLLISION['edge'][0]))

    def test_pinned_bonus_only_for_impact_units(self):
        b = self.duel([piece(95, 2), piece(4, 2)], [piece(7, 2)], [(2, 4), (3, 4)], [(2, 2)])
        steelix, charmeleon, target = b.units
        self.assertEqual(self.eng.damage_factors(b, steelix, target, 0.), [])
        self.eng.place_wall(b, steelix, target, 0.)
        self.assertEqual(self.eng.damage_factors(b, steelix, target, 0.)[0][3], 1. + self.eng.PINNED_BONUS)
        self.assertEqual(self.eng.damage_factors(b, charmeleon, target, 0.), [])

    def test_engines_are_off_before_v4(self):
        b = self.duel([piece(95, 2)], [piece(7, 2)], [(2, 4)], [(2, 2)], ruleset='arena_v3')
        self.assertFalse(self.eng.place_wall(b, b.units[0], b.units[1], 0.))
        self.assertEqual(self.eng.collide(b, b.units[0], b.units[1], 0.), 0)
        self.assertEqual(self.eng.tempo(b, b.units[1], 0.), 1.)

    def test_weather_protection_extension_and_afterglow(self):
        import arena_weather
        b = self.duel([piece(270, 2), piece(7, 2)], [piece(133, 2, branch=196)], [(2, 4), (3, 4)], [(2, 1)])
        lotad, squirtle, espeon = b.units
        arena_weather.request(b, lotad, 'rain', 6., 0.)
        arena_weather.advance(b, .1)
        self.assertEqual(arena_weather.active(b, .2), 'rain')
        self.assertAlmostEqual(self.eng.tempo(b, squirtle, .2), 1. + self.eng.RAIN_HASTE)
        arena_weather.request(b, espeon, 'sun', 6., 1.)           # inside the 4 s protection
        arena_weather.advance(b, 1.1)
        self.assertEqual(arena_weather.active(b, 1.2), 'rain')
        arena_weather.request(b, lotad, 'rain', 6., 2.)            # same weather extends
        arena_weather.advance(b, 2.1)
        self.assertAlmostEqual(b.arena_weather_until, 8.1)
        arena_weather.advance(b, 4.2)                              # protection over: the sun request lands
        self.assertEqual(arena_weather.active(b, 4.3), 'sun')
        self.assertTrue(self.eng.weather_on(b, 'rain', 5.), 'rain gains linger 2 s')
        self.assertFalse(self.eng.weather_on(b, 'rain', 6.5))

    def test_weather_marks_and_range(self):
        import arena_v3
        import arena_weather
        b = self.duel([piece(172, 2), piece(7, 3)], [piece(1, 2)], [(2, 4), (3, 5)], [(2, 1)])
        raichu, blastoise, enemy = b.units
        base = blastoise.range
        self.assertGreater(base, 1)
        self.assertEqual(arena_v3.add_marks(b, raichu, enemy, 'shock', 1, 0.), 1)
        arena_weather.request(b, raichu, 'rain', 6., 0.)
        arena_weather.advance(b, .1)
        self.assertEqual(arena_v3.add_marks(b, raichu, enemy, 'shock', 1, .2), 2)
        self.eng._on_tick(b, .2)
        self.assertEqual(blastoise.range, base + 1)
        self.eng._on_tick(b, 9.)
        self.assertEqual(blastoise.range, base)

    def test_tags_and_catalog(self):
        rows = {row['id']: row for row in self.eng.catalog()['engines']}
        self.assertEqual(set(rows), {'wall', 'rain', 'sun'})
        for row in rows.values():
            self.assertGreaterEqual(len(row['makers']), 3, row['id'])
            self.assertGreaterEqual(len({m['cost'] for m in row['makers']}), 2, row['id'])
            self.assertGreaterEqual(len(row['users']), 5, row['id'])
        self.assertEqual(self.eng.tags(208, ('STEEL', 'GROUND')), {'provides': ['wall'], 'needs': ['wall']})

    def test_engine_battles_are_deterministic(self):
        def run():
            b = self.duel([piece(95, 2), piece(66, 2), piece(270, 2)], [piece(133, 2, branch=196), piece(4, 2), piece(1, 2)],
                          [(1, 3), (2, 3), (3, 3)], [(1, 2), (2, 2), (3, 2)])
            b.run()
            return b.events
        self.assertEqual(run(), run())


class TeachingLinkTest(unittest.TestCase):
    """docs/84 §10: teaching machines carry a keyword, lay marks and fill engine roles."""

    def duel(self, a, b, pa, pb, learned=None, ruleset='arena_v4'):
        return combat.Battle(a, b, random.Random(1), layout='back', ruleset=ruleset, stat_mode='budget_v1',
                             arena_teams=[[], []], positions_a=pa, positions_b=pb,
                             arena_climate=[('calm', 0.)], learned_a=learned)

    def test_machine_keyword_counts_in_battle_and_prep(self):
        from shop import OwnedPiece
        b = self.duel([piece(4, 2)], [piece(7, 2)], [(2, 4)], [(2, 1)], learned=['cut'])
        self.assertIn('combo', b.units[0].kw_keys)
        old = self.duel([piece(4, 2)], [piece(7, 2)], [(2, 4)], [(2, 1)], learned=['cut'], ruleset='arena_v3')
        self.assertNotIn('combo', old.units[0].kw_keys)
        owned = OwnedPiece(piece(4, 2), 2)
        owned.technique = 'cut'
        self.assertIn('combo', arena_session.piece_keywords(owned, 'arena_v4'))
        self.assertNotIn('combo', arena_session.piece_keywords(owned, 'arena_v3'))

    def test_machine_hits_lay_marks_and_stealth_rock_raises_a_wall(self):
        import arena_engines
        import arena_teaching
        b = self.duel([piece(172, 2), piece(95, 2)], [piece(7, 2)], [(2, 3), (3, 3)], [(2, 2)],
                      learned=['thunderbolt', 'stealth_rock'])
        pikachu, onix, target = b.units
        self.assertEqual(arena_engines.technique_hit(b, pikachu, target, 'thunderbolt', 0.), 2)
        self.assertEqual(target.kw_marks['shock'], 2)
        arena_teaching._stealth_rock_after_basic(b, onix, target, 0., 'stealth_rock')
        self.assertTrue(arena_engines.pinned(b, target))

    def test_catalog_explains_the_link_only_in_v4(self):
        import techniques
        v4 = {row['id']: row for row in techniques.catalog('arena_v4')}
        v3 = {row['id']: row for row in techniques.catalog('arena_v3')}
        self.assertEqual(set(v4), set(v3))
        for key, row in v4.items():
            self.assertIn('【构筑】', row['description'], key)
            self.assertIn(row['build']['keyword'], kw.KEYWORDS, key)
            self.assertNotIn('build', v3[key])
        self.assertEqual(v4['stealth_rock']['build']['provides'], ['岩墙'])
        self.assertEqual(v4['rain_dance']['build']['provides'], ['下雨'])
        self.assertEqual(v4['roar']['build']['needs'], ['撞墙'])

    def test_bots_value_the_missing_half_of_an_engine(self):
        from shop import OwnedPiece
        # 怪力, 水箭龟 and 波士可多拉 lines all cash in walls; nobody raises one.
        board = [OwnedPiece(piece(66, 2), 1), OwnedPiece(piece(7, 2), 2), OwnedPiece(piece(304, 2), 1)]
        ctx = arena.teaching_context(board, 'arena_v4')
        self.assertEqual(ctx['engines']['wall'], {'makers': 0, 'users': 3})
        value, reasons = arena.teaching_fit(ctx, board[2], 'stealth_rock')
        self.assertGreaterEqual(value, 5)
        self.assertTrue(any('制造者' in r for r in reasons), reasons)
        board[2].technique = 'stealth_rock'
        self.assertEqual(arena.teaching_context(board, 'arena_v4')['engines']['wall']['makers'], 1)
        self.assertIsNone(arena.teaching_context(board, 'arena_v3')['engines'])

    def test_bots_assemble_engines_during_a_game(self):
        import arena_engines
        import demo
        with patch.object(demo, '_autosave', lambda *a, **k: None) if hasattr(demo, '_autosave') else patch.object(arena, 'RULESET', arena.RULESET):
            done = 0
            for seed in (11, 12):
                s = demo._new_session(seed, {'mode': 'arena'})
                for _ in range(18):
                    if s.phase == 'over':
                        break
                    if s.phase == 'battle':
                        s.next_round()
                    s.arena_augments_pending = []
                    for row in s.arena_component_choices:
                        if row['status'] == 'pending' and row['seat'] == 0:
                            row.update(status='closed', closed_reason='test_skip')
                    s.end_prep()
                for bot in s.bots:
                    state = arena_engines.roster_state(arena_engines.owned_rows(bot.board))
                    done += any(v['makers'] >= 1 and v['users'] >= 2 for v in state.values())
        self.assertGreaterEqual(done, 4, 'bots field a maker together with units that cash it in')


class RetuneTest(unittest.TestCase):
    """docs/84 §11: engine payoffs, machine weather length and resonance (arena_v4 only)."""

    def test_machine_weather_matches_the_makers(self):
        import arena_engines
        import arena_weather
        b = combat.Battle([piece(7, 2)], [piece(1, 2)], random.Random(1), layout='back', ruleset='arena_v4',
                          stat_mode='budget_v1', arena_teams=[[], []], positions_a=[(2, 4)], positions_b=[(2, 1)],
                          arena_climate=[('calm', 0.)], learned_a=['rain_dance'])
        unit = b.units[0]
        b.events.append((0., 'cast', unit.idx, b.units[1].idx, 'arena_' + unit.ult_arch))
        self.assertTrue(arena_weather.after_native_cast(b, unit, 0., len(b.events) - 1))
        self.assertEqual(b._arena_weather_requests[-1]['duration'], arena_engines.WEATHER_SECONDS)
        import techniques
        rows = {r['id']: r for r in techniques.catalog('arena_v4')}
        self.assertIn(f"{arena_engines.WEATHER_SECONDS:g}秒", rows['rain_dance']['description'])
        self.assertIn(f"{arena_engines.SUN_SECONDS:g}秒", rows['sunny_day']['description'])
        self.assertIn('12秒', {r['id']: r for r in techniques.catalog('arena_v3')}['rain_dance']['description'])

    def test_resonance_text_follows_the_edition(self):
        self.assertIn('+15%', kw.resonance_for('arena_v4')['suppression'][0])
        self.assertIn('+8%', kw.resonance_for('arena_v3')['suppression'][0])
        self.assertIs(kw.resonance_for('arena_v3'), kw.RESONANCE)

    def test_engine_rule_text_matches_constants(self):
        import arena_engines as eng
        self.assertIn(f"+{round(eng.PINNED_BONUS * 100)}%", eng.ENGINES['wall']['rule'])
        self.assertIn(f"第 {eng.WALL_BASICS} 次普攻", eng.ENGINES['wall']['make'])
        self.assertIn(f"+{round(eng.SUN_HASTE * 100)}%", eng.ENGINES['sun']['rule'])
        self.assertIn(f"+{eng.SUN_MARKS} 层", eng.ENGINES['sun']['rule'])
        self.assertIn(f"{eng.SUN_SECONDS:g} 秒", eng.ENGINES['sun']['make'])
        self.assertIn(f"+{round(eng.RAIN_HASTE * 100)}%", eng.ENGINES['rain']['rule'])


class PacingTest(unittest.TestCase):
    """docs/87: arena_v4 units start with some energy; earlier editions start at 0."""

    def test_start_energy(self):
        def first(ruleset):
            return combat.Battle([piece(4, 2)], [piece(7, 2)], random.Random(1), layout='back', ruleset=ruleset,
                                 stat_mode='budget_v1', arena_teams=[[], []], positions_a=[(2, 4)],
                                 positions_b=[(2, 1)]).units[0].energy
        self.assertEqual(first('arena_v4'), combat.V4_START_ENERGY)
        self.assertGreater(combat.V4_START_ENERGY, 0)
        self.assertEqual(first('arena_v3'), 0)


class BattleScriptTest(unittest.TestCase):
    """The browser battle renderer needs a script for every arena edition.

    The animation wrapper once listed arena_v1 / arena_v2 by name, so v3 and v4 battles silently fell
    back to the old frame renderer and layout.
    """

    def animation(self, ruleset, a, b, pa, pb):
        import demo
        import rng as rng_mod
        import tactics
        extra = {'arena_climate': [('calm', 0.)]} if tactics.is_depth(ruleset) else {}
        return demo._battle_animation(a, b, rng_mod.derive(7, 1, 'battle', 0), None, positions_a=pa,
                                      positions_b=pb, ruleset=ruleset, stat_mode='budget_v1',
                                      arena_teams=[[], []], **extra)

    def test_every_arena_edition_gets_the_arena_layout_and_a_script(self):
        import battle_script
        import demo
        import tactics
        for ruleset in tactics.ARENA_RULESETS:
            anim = self.animation(ruleset, [piece(4, 2), piece(66, 2)], [piece(7, 2), piece(1, 2)],
                                  [(2, 3), (3, 3)], [(2, 2), (3, 2)])
            self.assertTrue(anim.is_arena, ruleset)
            script = battle_script.build_script(anim, source={'kind': 'session', 'round': 1},
                                                log_formatter=demo._fmt_event)
            self.assertEqual(battle_script.validate_script(script), [], ruleset)

    def test_every_signature_and_reaction_has_a_moment(self):
        import arena_signatures as sg
        import battle_script
        keys = [f'sig:{f}' for f in sg.SIGNATURES] + [f'reaction_{r}' for r in kw.REACTIONS]
        specs = battle_script.moment_specs(keys)
        self.assertEqual(set(specs), set(keys))
        self.assertTrue(all(row['color'].startswith('#') and row['name'] for row in specs.values()))
        self.assertGreaterEqual(len({row['template'] for row in specs.values()}), 10)

    def test_engine_battle_script_has_walls_and_weather(self):
        import battle_script
        import demo
        a = [piece(95, 2), piece(66, 2), piece(270, 3), piece(74, 2)]
        b = [piece(133, 2, branch=196), piece(4, 2), piece(1, 2), piece(58, 2)]
        anim = self.animation('arena_v4', a, b, [(1, 3), (2, 3), (3, 3), (4, 3)], [(1, 2), (2, 2), (3, 2), (4, 2)])
        script = battle_script.build_script(anim, source={'kind': 'session', 'round': 1},
                                            log_formatter=demo._fmt_event)
        self.assertEqual(battle_script.validate_script(script), [])
        kinds = {(row[2], row[5]) for row in script['events'] if row[2] == 'field_effect'}
        self.assertIn(('field_effect', 'rock_wall'), kinds)
        text = json.dumps(script, ensure_ascii=False)
        self.assertIn('岩墙', text)


class TraitTest(unittest.TestCase):
    def test_old_traits_are_off(self):
        b = battle([piece(66, 2)], [piece(7, 2)])
        self.assertIsNone(arena_traits._spec(b, b.units[0]))
        v3 = battle([piece(66, 2)], [piece(7, 2)], ruleset='arena_v3')
        self.assertIsNotNone(arena_traits._spec(v3, v3.units[0]))

    def test_route_grants_sheer_force_at_three_stars(self):
        link = route(34, 'link')
        self.assertEqual(link['trait'][1], '强行')
        self.assertIsNone(route(34, 'deepen')['trait'])
        two = battle([piece(32, 2, (link['id'],))], [piece(7, 2)])
        self.assertIsNone(arena_traits._spec(two, two.units[0]))
        three = battle([piece(32, 3, (link['id'],))], [piece(7, 2)])
        self.assertEqual(arena_traits._spec(three, three.units[0])['id'], 'trait_sheer_force')
        other = battle([piece(32, 3, (route(34, 'deepen')['id'],))], [piece(7, 2)])
        self.assertIsNone(arena_traits._spec(other, other.units[0]))

    def test_signature_is_the_trait_row(self):
        import arena_signatures
        row = arena_signatures.trait_view(piece(4, 2))
        self.assertEqual(row['id'], 'sig:6')
        self.assertTrue(row['signature'] and row['fixed'])


class RouteTest(unittest.TestCase):
    def test_three_star_stage_follows_the_route(self):
        r = route(6, 'deepen')
        p2, p3 = piece(4, 2), piece(4, 3)
        self.assertEqual(arena_session.effective_picks(p2, [r['id']], 'arena_v4'), [r['id']])
        self.assertEqual(arena_session.effective_picks(p3, [r['id']], 'arena_v4'), [r['id'], r['three']['id']])
        self.assertEqual(arena_session.effective_picks(p3, [r['id']], 'arena_v3'), [r['id']])
        b = battle([piece(4, 3, (r['id'],))], [piece(7, 2)])
        self.assertIn(r['three']['name'], b.units[0].kw_impls.values())

    def test_every_route_pair_is_valid(self):
        for final in kw.FAMILY_AXES:
            rows = kw.routes_for(final)
            self.assertEqual([r['name'] for r in rows], ['本色路线', '接入路线'], final)
            self.assertNotEqual(rows[0]['two']['id'], rows[1]['two']['id'])
            self.assertEqual(rows[0]['two']['slot'], 'deepen')
            self.assertEqual(rows[1]['three']['slot'], 'payoff')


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
        s = self.demo._new_session(seed, {'mode': 'arena'})
        self.assertEqual(s.ruleset, 'arena_v4', 'new arena runs default to arena_v4')
        for reward in list(s.arena_augments_pending):
            arena.claim_augment(s, reward['id'], reward['options'][0]['id'])
        return s

    def test_route_choice_once_and_save_round_trip(self):
        from shop import OwnedPiece
        s = self.new()
        copies = [OwnedPiece(piece(4), families.FAMILIES[4][0]) for _ in range(3)]
        for _ in copies:
            s.pool.take(4)
        s.player.bench.extend(copies)
        s.combine_player()
        owned = next(o for o in s.player.all_pieces() if o.piece.family_id == 4 and o.piece.star == 2)
        options = arena_session.pending_mod_options(owned, s.player, s.ruleset, s.seed)
        self.assertEqual(len(options), 2)
        self.assertTrue(all('3★' in row['description'] for row in options))
        arena_session.choose_mod(owned, options[1]['id'], s.player, s.ruleset, s.seed)
        self.assertEqual(arena_session.pending_mod_options(owned, s.player, s.ruleset, s.seed), [])
        self.assertTrue(arena_session.valid_mod(owned, options[1]['id'], 'arena_v4', 0))
        self.assertFalse(arena_session.valid_mod(owned, options[1]['id'], 'arena_v4', 1))
        self.assertFalse(arena_session.valid_mod(owned, options[1]['three']['name'], 'arena_v4', 0))
        from session_save import SessionCodec
        codec = SessionCodec()
        s.ensure_unit_ids()
        encoded = codec.encode(s)
        restored = codec.decode(encoded, 5)
        self.assertEqual(restored.ruleset, 'arena_v4')
        self.assertEqual(codec.encode(restored), encoded)
        again = next(o for o in restored.player.bench if o.uid == owned.uid)
        self.assertEqual(list(again.skill_mods), [options[1]['id']])
        three = route(6, 'link')['three']['id']
        tampered = json.loads(json.dumps(encoded, ensure_ascii=False).replace(options[1]['id'], three))
        with self.assertRaises(ValueError):
            codec.decode(tampered, 5)

    def test_trait_switch_is_refused(self):
        s = self.new()
        self.assertIn('keywords', self.demo.state_json(s))
        result = self.demo._apply_action({'cmd': 'trait', 'sid': s.sid, 'loc': 'bench:0',
                                          'trait': 'trait_sheer_force'})
        result = result[0] if isinstance(result, tuple) else result
        self.assertFalse(result['ok'])
        self.assertIn('专属机制', result['error'])

    def test_bots_choose_routes(self):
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
        mods = [list(o.skill_mods) for bot in s.bots for o in bot.all_pieces() if getattr(o, 'skill_mods', None)]
        self.assertTrue(mods, 'bots reached 2★ by round 14')
        self.assertTrue(all(len(m) == 1 for m in mods), mods)


if __name__ == '__main__':
    unittest.main()
