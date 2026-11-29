"""Mechanism keyword layer (docs/76, docs/77): vocabulary, pools, coverage, amplification.

The layer is not wired into battles yet; these tests also pin that isolation.
"""
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIM = ROOT / 'sim'
if str(SIM) not in sys.path:
    sys.path.insert(0, str(SIM))

import arena_families  # noqa: E402
import arena_keywords as kw  # noqa: E402
import keyword_amplify as amp  # noqa: E402


class VocabularyTest(unittest.TestCase):
    def test_six_axes_eighteen_keywords(self):
        self.assertEqual(len(kw.AXES), 6)
        self.assertEqual(len(kw.KEYWORDS), 18)
        for axis, keys in kw.AXIS_KEYWORDS.items():
            self.assertTrue(2 <= len(keys) <= 4, axis)
        for key, spec in kw.KEYWORDS.items():
            self.assertIn(spec['zone'], kw.ZONES, key)
            for field in ('define', 'produce', 'amplify', 'consume', 'counter'):
                self.assertTrue(spec[field], (key, field))

    def test_every_form_is_a_known_amplification_form(self):
        forms = {t['form'] for rows in kw.TEMPLATES.values() for t in rows.values()}
        forms |= {r['form'] for r in kw.REACTIONS.values()}
        forms |= {row['form'] for sig in kw.SIGNATURE.values() for rows in sig.values() for row in rows}
        self.assertLessEqual(forms, set(kw.AMP_FORMS))
        zones = {t['zone'] for rows in kw.TEMPLATES.values() for t in rows.values()}
        self.assertLessEqual(zones, set(kw.ZONES))

    def test_templates_cover_every_keyword(self):
        self.assertEqual(set(kw.TEMPLATES), set(kw.KEYWORDS))
        for key, rows in kw.TEMPLATES.items():
            self.assertEqual(set(rows), set(kw.TEMPLATE_KINDS), key)
            for kind, row in rows.items():
                self.assertIn(row['role'], kw.ROLES)
                self.assertIn(row['change'], ('rule', 'magnitude'))
                if row['change'] == 'magnitude':
                    self.assertEqual(kind, 'deepen', f'{key}.{kind}: only 本色 may scale a number')

    def test_reactions_join_two_distinct_keywords(self):
        self.assertEqual(len(kw.REACTIONS), 10)
        for rid, spec in kw.REACTIONS.items():
            a, b = spec['keys']
            self.assertNotEqual(a, b, rid)
            self.assertIn(a, kw.KEYWORDS)
            self.assertIn(b, kw.KEYWORDS)
        self.assertEqual(kw.reactions_available(('burn', 'toxin', 'combo')),
                         ['blaze_toxin', 'venom_flurry'])

    def test_item_resonance_tags_fold_into_axes(self):
        import arena_item_synergy
        self.assertEqual(set(kw.ITEM_TAG_AXIS), set(arena_item_synergy.TAG_ORDER))
        self.assertLessEqual(set(kw.ITEM_TAG_AXIS.values()), set(kw.AXES))
        self.assertEqual(set(kw.RESONANCE), set(kw.AXES))


class FamilyPoolTest(unittest.TestCase):
    def test_every_route_has_main_and_sub(self):
        finals = {path[-1] for _, paths in arena_families.FAMILIES.values() for path in paths}
        self.assertEqual(set(kw.FAMILY_AXES), finals)
        self.assertEqual(len(finals), 73)
        for final, (main, sub) in kw.FAMILY_AXES.items():
            self.assertIn(main, kw.KEYWORDS)
            self.assertIn(sub, kw.KEYWORDS)
            self.assertNotEqual(main, sub, final)

    def test_star_options_shape(self):
        for final, (main, sub) in kw.FAMILY_AXES.items():
            two = kw.star_options(final, 2)
            three = kw.star_options(final, 3, {'affliction': 3}, seed=7, round_no=12)
            self.assertEqual(len(two), 3)
            self.assertEqual(len(three), 3)
            self.assertEqual([o['slot'] for o in two], ['deepen', 'link', 'synergy'])
            self.assertEqual([o['slot'] for o in three], ['keystone', 'payoff', 'inspiration'])
            for options in (two, three):
                self.assertEqual(len({o['id'] for o in options}), 3, final)
                # No pool is "pick a number": at most one magnitude option.
                self.assertLessEqual(sum(o['change'] == 'magnitude' for o in options), 1, final)
                for o in options:
                    self.assertIn(o['keyword'], kw.KEYWORDS)
            if final not in kw.SIGNATURE:
                self.assertEqual(two[0]['keyword'], main)
                self.assertEqual(two[1]['keyword'], sub)
                self.assertNotIn(two[2]['keyword'], (main, sub))
                self.assertEqual(three[0]['keyword'], main)
                self.assertEqual(three[1]['keyword'], sub)

    def test_signature_pools_match_design_examples(self):
        self.assertEqual([o['name'] for o in kw.star_options(6, 2)], ['余烬蔓延', '逆境之火', '乘风'])
        self.assertEqual([o['name'] for o in kw.fixed_options(131, 3)], ['绝对零度', '冰河时代'])
        self.assertEqual([o['name'] for o in kw.fixed_options(26, 3)], ['雷暴核心', '雷网'])

    def test_only_two_and_three_star(self):
        with self.assertRaises(ValueError):
            kw.star_options(6, 1)
        with self.assertRaises(KeyError):
            kw.star_options(99999, 2)

    def test_inspiration_is_deterministic_and_board_driven(self):
        board = {'affliction': 4, 'tempo': 4}
        first = kw.inspiration_option(6, board, seed=11, round_no=14)
        self.assertEqual(first, kw.inspiration_option(6, board, seed=11, round_no=14))
        seen = {kw.inspiration_option(6, board, seed=s, round_no=14)['id'] for s in range(40)}
        self.assertGreater(len(seen), 1, 'tie between two axes must depend on the seed')
        # Charizard (burn) on an affliction board grows a reaction (爆燃 or 蒸腾).
        option = kw.inspiration_option(6, {'affliction': 5}, seed=3)
        self.assertEqual(option['source'], 'reaction')
        self.assertIn(option['reaction'], ('blaze_toxin', 'steam'))
        # Empty board falls back to the origin-bond keyword.
        empty = kw.inspiration_option(6, {}, seed=3)
        self.assertEqual(empty['source'], 'synergy')
        self.assertEqual(empty['keyword'], kw.synergy_keyword(6))

    def test_axis_counts_count_each_card_once_per_axis(self):
        cards = [('burn', 'toxin'), ('burn', 'charge'), ('shield',)]
        counts = kw.axis_counts(cards)
        self.assertEqual(counts['affliction'], 2)
        self.assertEqual(counts['tempo'], 1)
        self.assertEqual(counts['guard'], 1)
        self.assertEqual(kw.resonance_levels({'affliction': 4, 'tempo': 1})['affliction'], 2)
        self.assertEqual(kw.card_keywords(6, kw.star_options(6, 2)[:1]), ('burn', 'last_stand'))


class SourceAnnotationTest(unittest.TestCase):
    def test_every_existing_source_is_annotated(self):
        existing = kw.source_existing_ids()
        for kind, ids in existing.items():
            table = kw.SOURCE_TABLES[kind]
            self.assertEqual(set(table) - ids, set(), f'{kind}: annotations for unknown ids')
            self.assertEqual(ids - set(table), set(), f'{kind}: unannotated sources')
            for sid, tags in table.items():
                for key, role in tags:
                    self.assertIn(key, kw.KEYWORDS, (kind, sid))
                    self.assertIn(role, kw.ROLES, (kind, sid))

    def test_star_pools_close_every_consumer_gap(self):
        report = kw.coverage()
        self.assertEqual(kw.coverage_gaps(report), kw.KNOWN_GAPS)
        for key, row in report.items():
            self.assertGreaterEqual(row['produce'], 3, key)
            self.assertGreaterEqual(row['consume'], 2, key)
            self.assertGreaterEqual(row['family_main'] + row['family_sub'], 3, key)


class IsolationTest(unittest.TestCase):
    def test_battle_code_does_not_import_the_keyword_layer(self):
        pattern = re.compile(r'^\s*(import|from)\s+(arena_keywords|keyword_amplify)\b', re.M)
        offenders = [p.name for p in SIM.glob('*.py')
                     if p.name not in ('arena_keywords.py', 'keyword_amplify.py')
                     and pattern.search(p.read_text(encoding='utf-8'))]
        self.assertEqual(offenders, [])

    def test_import_does_not_load_combat(self):
        code = ('import sys; sys.path.insert(0, %r); import arena_keywords, keyword_amplify; '
                'print("combat" in sys.modules)' % str(SIM))
        out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), 'False')


def _p(*components):
    return list(components)


class AmplificationModelTest(unittest.TestCase):
    def test_catalog_shapes_match_design(self):
        rows = {row['id']: row for row in amp.report()}
        self.assertEqual(rows['same_zone']['shape'], 'additive')
        self.assertAlmostEqual(rows['same_zone']['synergy'], 1., places=2)
        for combo in amp.COMBOS:
            row = rows[combo['id']]
            self.assertEqual(row['shape'], combo['expect'], combo['id'])
            self.assertLessEqual(row['amplification'], 6., combo['id'])
            if combo['id'] != 'same_zone':
                self.assertGreater(row['synergy'], 1.2, combo['id'])

    def test_each_amplification_form_has_a_measured_combo(self):
        rows = {row['id']: row for row in amp.report()}
        for form, spec in kw.AMP_FORMS.items():
            self.assertIn(spec['measured'], rows, form)
            self.assertEqual(rows[spec['measured']]['shape'], spec['shape'], form)

    def test_same_zone_hits_the_cap(self):
        base = amp.value([])
        capped = amp.value([_p({'kind': 'power', 'bonus': .5}), _p({'kind': 'power', 'bonus': .5})])
        self.assertAlmostEqual(capped / base, 1. + kw.ZONES['power']['cap'], places=6)

    def test_only_one_doubler_per_event(self):
        stack = {'kind': 'stack_on_cast', 'key': 'burn', 'stacks': 2}
        one = amp.value([_p({'kind': 'doubler_cast', 'ratio': .6}), _p(stack)])
        two = amp.value([_p({'kind': 'doubler_cast', 'ratio': .6}),
                         _p({'kind': 'doubler_cast', 'ratio': .4}), _p(stack)])
        self.assertAlmostEqual(one, two, places=9)

    def test_energy_loop_return_is_bounded(self):
        capped = amp.value([_p({'kind': 'charge_return', 'energy': amp.LOOP_RETURN_MAX * amp.CAST_COST})])
        runaway = amp.value([_p({'kind': 'charge_return', 'energy': 10 * amp.CAST_COST})])
        self.assertAlmostEqual(capped, runaway, places=9)

    def test_echo_depth_is_bounded(self):
        model = amp.Model([_p({'kind': 'echo', 'ratio': 1.})]).run()
        casts = model.events['casts']
        self.assertGreater(casts, 0)
        # each real cast echoes once at depth 1, which echoes once at depth 2, then stops
        self.assertEqual(model.events['echoes'], casts * amp.MAX_DEPTH)

    def test_single_hit_multiplier_cap(self):
        parts = [_p({'kind': 'power', 'bonus': .6}), _p({'kind': 'ally', 'effect': 'expose', 'every': .5,
                                                         'bonus': .4, 'duration': 9.}),
                 _p({'kind': 'ally', 'effect': 'control', 'every': .5, 'duration': 9.}),
                 _p({'kind': 'cond', 'status': 'control', 'bonus': 1.}),
                 _p({'kind': 'reaction', 'id': 'execution'})]
        model = amp.Model(parts)
        model.targets[0].exposed, model.targets[0].exposed_until = .4, 99.
        model.targets[0].control_until = 99.
        self.assertLessEqual(model._zones(model.targets[0], False), amp.HIT_MULT_CAP)

    def test_model_is_deterministic(self):
        self.assertEqual(amp.report(), amp.report())


if __name__ == '__main__':
    unittest.main()
