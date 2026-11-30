"""arena_v3 build plans, 追星 and plan-driven bots (docs/81)."""
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for path in (ROOT / 'sim', ROOT / 'tools' / 'acceptance', ROOT / 'tools' / 'mockups'):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import arena  # noqa: E402
import arena_builds as ab  # noqa: E402
import arena_depth  # noqa: E402
import arena_keywords as kw  # noqa: E402
import arena_session  # noqa: E402
import shop  # noqa: E402


class PlanCatalogTest(unittest.TestCase):
    def test_every_plan_has_substitutes(self):
        shapes = {plan['shape'] for plan in ab.PLANS.values()}
        self.assertEqual(shapes, set(ab.SHAPES))
        for pid in ab.PLAN_ORDER:
            flex = ab.flexibility(pid)
            self.assertGreaterEqual(flex['cores'], 3, pid)
            for slot in flex['slots']:
                self.assertGreaterEqual(slot['candidates'], 3, (pid, slot['slot']))
                self.assertGreaterEqual(len(slot['costs']), 2, (pid, slot['slot']))
            self.assertIn(ab.PLANS[pid]['reaction'], kw.REACTIONS)
            for final in ab.PLANS[pid]['cores']:
                self.assertIn(final, kw.FAMILY_AXES)

    def test_reroll_cores_are_cheap_and_carries_are_not(self):
        for pid, plan in ab.PLANS.items():
            costs = {kw.route_cost(f) for f in plan['cores']}
            if plan['shape'] == 'reroll':
                self.assertEqual(costs, {1}, pid)
            if plan['shape'] == 'carry':
                self.assertTrue(costs <= {2, 3}, pid)

    def test_progress_is_a_fraction_and_rewards_stars(self):
        empty = ab.progress('storm', {})
        self.assertEqual(empty['score'], 0)
        one = ab.progress('storm', {26: 2})['score']
        three = ab.progress('storm', {26: 3, 171: 3})['score']
        self.assertTrue(0 < one < three <= 1)
        self.assertEqual(ab.fits('storm', 26), 'core')
        self.assertEqual(ab.best_plans({26: 3, 171: 3}, top=1), ['storm'])
        view = ab.plan_view('storm', {26: 2}, shop_finals={171})
        self.assertTrue(view['cores'][1]['in_shop'] or view['cores'][0]['in_shop'])


class StarCurveTest(unittest.TestCase):
    def test_cheap_three_stars_pay_more_only_in_v3(self):
        scale = arena_depth.TIER_SCALE
        self.assertAlmostEqual(arena_depth.apply_stat_curve(None, 3, 1, 'arena_v3') / scale[1], 3.3)
        self.assertAlmostEqual(arena_depth.apply_stat_curve(None, 3, 2, 'arena_v3') / scale[2], 3.0)
        self.assertAlmostEqual(arena_depth.apply_stat_curve(None, 3, 3, 'arena_v3') / scale[3], 2.6)
        self.assertAlmostEqual(arena_depth.apply_stat_curve(None, 3, 1, 'arena_v2') / scale[1], 3.2)


class ChaseTest(unittest.TestCase):
    def _draws(self, chase, n=3000):
        import arena_families as fam
        templates = fam.build_templates()
        entries = {fid: templates[fid] for fid in fam.FAMILIES if fid in templates}
        pool = shop.SharedPool.__new__(shop.SharedPool)
        pool.remaining = {fid: 10 ** 6 for fid in entries}
        pool.arena = True
        rng = random.Random(5)
        return [shop.draw_slot(rng, 5, pool, entries, chase) for _ in range(n)]

    def test_chased_family_shows_up_more_and_none_keeps_old_stream(self):
        plain = self._draws(None)
        chased = self._draws(frozenset({114}))
        self.assertGreater(chased.count(114), 2.5 * plain.count(114))
        self.assertEqual(plain, self._draws(frozenset()))


class SessionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import demo
        cls.demo = demo

    def new(self, seed=4242, edition=None):
        params = {'mode': 'arena'}
        if edition:
            params['edition'] = edition
        s = self.demo._new_session(seed, params)
        for reward in list(s.arena_augments_pending):
            arena.claim_augment(s, reward['id'], reward['options'][0]['id'])
        return s

    def test_toggle_chase_limits_saves_and_state(self):
        s = self.new()
        self.assertIn('开始追星', arena_session.toggle_chase(s, s.player, 114))
        arena_session.toggle_chase(s, s.player, 285)
        with self.assertRaises(ValueError):
            arena_session.toggle_chase(s, s.player, 172)   # third family: limit 2
        with self.assertRaises(ValueError):
            arena_session.toggle_chase(s, s.player, 150)
        self.assertEqual(s.player.shop.chase, frozenset({114, 285}))
        st = self.demo.state_json(s)
        self.assertEqual([c['family'] for c in st['build_plans']['chase']], [114, 285])
        self.assertEqual(len(st['build_plans']['plans']), 3)
        from session_save import SessionCodec
        codec = SessionCodec()
        s.ensure_unit_ids()
        encoded = codec.encode(s)
        restored = codec.decode(encoded, 5)
        self.assertEqual(arena_session.chase_of(restored.player), [114, 285])
        self.assertEqual(codec.encode(restored), encoded)
        self.assertIn('取消追星', arena_session.toggle_chase(s, s.player, 114))

    def test_chase_is_v3_only(self):
        s = self.new(edition='v2')
        with self.assertRaises(ValueError):
            arena_session.toggle_chase(s, s.player, 114)
        self.assertNotIn('build_plans', self.demo.state_json(s))

    def test_bots_follow_different_plans(self):
        s = self.new(seed=11)
        for _ in range(10):
            if s.phase == 'battle':
                s.next_round()
            s.arena_augments_pending = []
            for row in s.arena_component_choices:
                if row['status'] == 'pending' and row['seat'] == 0:
                    row.update(status='closed', closed_reason='test_skip')
            s.end_prep()
        plans = [getattr(b, 'kw_plan', None) for b in s.bots if b.ability >= 1]
        self.assertTrue(all(plans))
        self.assertGreaterEqual(len(set(plans)), 4)
        self.assertGreaterEqual(len({ab.PLANS[p]['shape'] for p in plans}), 2)


if __name__ == '__main__':
    unittest.main()
