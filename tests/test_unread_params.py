"""Detector tests for content-table parameters declared in data but never read by rules.

Covers route B step 1: wraps parameter dictionaries across arena_keywords,
arena_signatures, items, arena_depth, arena_bonds, arena augments, and arena
traits with read-tracking dicts, runs a fixed-seed corpus of real battles
covering all 73 keyword routes, and verifies the exact unread parameter report.
"""
import copy
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for path in (ROOT / 'sim', ROOT / 'tools', ROOT / 'tools' / 'acceptance'):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import arena  # noqa: E402
import arena_bonds  # noqa: E402
import arena_depth  # noqa: E402
import arena_gen3  # noqa: E402
import arena_keywords as kw  # noqa: E402
import arena_signatures as sg  # noqa: E402
import arena_traits  # noqa: E402
import items  # noqa: E402
import session_save  # noqa: E402
import unread_param_detector as detector  # noqa: E402

REPORT_PATH = ROOT / 'reports' / 'unread-params-2026-12-06.md'


class TrackedDictMechanicsTest(unittest.TestCase):
    def test_copies_do_not_count_as_reads_and_preserve_tracking(self):
        tracker = detector.ParameterTracker()
        td = detector.TrackedDict(
            {'cells': 1, 'name': '撒钉'},
            tracker, 'test.src', 'field.link', ('cells',), entry_name='撒钉',
        )
        # Copying / unpacking must not mark keys as read.
        _ = dict(td)
        _ = {**td}
        shallow = td.copy()
        deep = copy.deepcopy(td)
        _ = td['name']          # untracked metadata key
        _ = td.get('missing', 0)
        self.assertEqual(tracker.reads[('test.src', 'field.link', 'cells')], 0)

        # Reading through shallow/deep copies records against the original tracker.
        self.assertEqual(shallow['cells'], 1)
        self.assertEqual(deep.get('cells'), 1)
        self.assertEqual(tracker.reads[('test.src', 'field.link', 'cells')], 2)

    def test_instrument_tables_restores_originals_cleanly(self):
        orig_field_params = kw.TEMPLATES['field']['link']['params']
        orig_sig = sg.SIGNATURES[6]
        orig_item = items.FINISHED['clarity_charm']
        orig_depth_item = arena_depth.DEPTH_ITEMS['mind_crystal']
        orig_aug = arena.AUGMENTS['barrier_feedback']
        orig_bond = arena_bonds.ELEMENT_TIERS['FIRE'][2]
        orig_trait = arena_traits.ALTERNATIVES[9]
        orig_gen3_trait = arena_gen3.GEN3_TRAITS[256]
        orig_option = kw._option

        tracker = detector.ParameterTracker()
        with detector.instrument_tables(tracker):
            self.assertIsInstance(kw.TEMPLATES['field']['link']['params'], detector.TrackedDict)
            self.assertIsInstance(sg.SIGNATURES[6], detector.TrackedDict)
            self.assertIsInstance(items.FINISHED['clarity_charm'], detector.TrackedDict)
            self.assertIs(items.FINISHED['mind_crystal'], arena_depth.DEPTH_ITEMS['mind_crystal'])
            self.assertIsInstance(arena.AUGMENTS['barrier_feedback'], detector.TrackedDict)
            self.assertIsInstance(arena_bonds.ELEMENT_TIERS['FIRE'][2], detector.TrackedDict)
            self.assertIsInstance(arena_traits.ALTERNATIVES[9], detector.TrackedDict)
            self.assertIsInstance(arena_gen3.GEN3_TRAITS[256], detector.TrackedDict)

        self.assertIs(kw.TEMPLATES['field']['link']['params'], orig_field_params)
        self.assertIs(sg.SIGNATURES[6], orig_sig)
        self.assertIs(items.FINISHED['clarity_charm'], orig_item)
        self.assertIs(arena_depth.DEPTH_ITEMS['mind_crystal'], orig_depth_item)
        self.assertIs(arena.AUGMENTS['barrier_feedback'], orig_aug)
        self.assertIs(arena_bonds.ELEMENT_TIERS['FIRE'][2], orig_bond)
        self.assertIs(arena_traits.ALTERNATIVES[9], orig_trait)
        self.assertIs(arena_gen3.GEN3_TRAITS[256], orig_gen3_trait)
        self.assertIs(kw._option, orig_option)

    def test_instrumentation_does_not_alter_battle_outcome(self):
        def run_one(ruleset, seed):
            comp_a = [
                detector._make_piece_by_species(6, star=3, final=6, picks=['6:2:deepen:burn', '6:3:keystone:burn'], item='life_orb'),
                detector._make_piece_by_species(260, star=3, final=260, picks=['260:2:link:field', '260:3:keystone:impact'], item='metronome'),
                detector._make_piece_by_species(121, star=2, final=121, picks=['121:2:deepen:charge'], item='mind_crystal'),
            ]
            comp_b = [
                detector._make_piece_by_species(9, star=3, final=9, picks=['9:2:deepen:impact', '9:3:keystone:impact'], item='clarity_charm'),
                detector._make_piece_by_species(131, star=3, final=131, picks=['131:2:link:frost', '131:3:payoff:frost'], item='ward_bracer'),
                detector._make_piece_by_species(242, star=2, final=242, picks=['242:2:deepen:heal'], item='dew_charm'),
            ]
            if ruleset == 'arena_v4':
                for entry in comp_a + comp_b:
                    piece = entry[0]
                    final = kw.route_final(piece.species_id)
                    piece.skill_mods = (kw.routes_for(final)[0]['id'],)
            b = detector._run_battle(
                comp_a, comp_b, seed, ruleset=ruleset,
                augments=[['barrier_feedback', 'breach_momentum'], ['native_inspiration']],
            )
            units_state = [(u.idx, u.hp, u.energy, u.alive) for u in b.units]
            return units_state, b.events, [b.fx.ledger.view(0), b.fx.ledger.view(1)]

        for ruleset, seed in (('arena_v3', 4242), ('arena_v4', 4343)):
            baseline = run_one(ruleset, seed)
            tracker = detector.ParameterTracker()
            with detector.instrument_tables(tracker):
                instrumented = run_one(ruleset, seed)
            self.assertEqual(instrumented, baseline, ruleset)


class UnreadParamAuditTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fingerprint_before = session_save._compute_rules_fingerprint()
        cls.result = detector.detect_unread_params()
        cls.unread_map = {
            (u['source'], u['entry_id'], u['key']): u
            for u in cls.result['unread']
        }
        cls.by_source = {row['source']: row for row in cls.result['by_source']}

    def test_fixed_seed_corpus_covers_all_routes_templates_reactions_and_signatures(self):
        s = self.result['summary']
        c = self.result['coverage']
        self.assertGreaterEqual(s['main_v3_battles'], 200)
        self.assertGreaterEqual(s['battles'], 200)
        self.assertEqual(c['routes_fielded'], len(kw.FAMILY_AXES))
        self.assertEqual(c['templates_fielded'], 72)
        self.assertEqual(c['inspirations_fielded'], len(kw.REACTIONS))
        self.assertEqual(set(c['reactions_fired']), set(kw.REACTIONS))
        self.assertEqual(c['signatures_fired_count'], len(sg.SIGNATURES))

    def test_all_keyword_template_params_are_read(self):
        # All 72 TEMPLATES (121 params after reconciling §A discrepancies and promoting
        # §B auxiliary constants), including 撒钉 (field.link.cells) and 扩张 (field.deepen.cells),
        # are genuinely read at runtime.
        self.assertNotIn(('arena_keywords.TEMPLATES', 'field.link', 'cells'), self.unread_map)
        self.assertNotIn(('arena_keywords.TEMPLATES', 'field.deepen', 'cells'), self.unread_map)
        tmpl_unread = [u for u in self.result['unread'] if u['source'] == 'arena_keywords.TEMPLATES']
        self.assertEqual(tmpl_unread, [])
        self.assertEqual(self.by_source['arena_keywords.TEMPLATES']['declared'], 121)
        self.assertEqual(self.by_source['arena_keywords.TEMPLATES']['read'], 121)
        self.assertEqual(self.by_source['arena_keywords.TEMPLATES']['unread'], 0)

    def test_per_source_unread_counts_and_key_findings(self):
        # arena_keywords: 0/121 TEMPLATES, 5/14 REACTIONS, 4 KEYWORDS.stack, 5 ZONES.cap, 20 INSPIRATION
        self.assertEqual(self.by_source['arena_keywords.TEMPLATES']['declared'], 121)
        self.assertEqual(self.by_source['arena_keywords.TEMPLATES']['unread'], 0)

        self.assertEqual(self.by_source['arena_keywords.REACTIONS']['declared'], 14)
        unread_rx = {
            (u['entry_id'], u['key']) for u in self.result['unread']
            if u['source'] == 'arena_keywords.REACTIONS'
        }
        self.assertEqual(unread_rx, {
            ('blaze_toxin', 'min'),
            ('execution', 'bonus'),
            ('resonance', 'echo'),
            ('spike_trap', 'mult'),
            ('venom_flurry', 'stacks'),
        })

        self.assertEqual(self.by_source['arena_keywords.KEYWORDS']['unread'], 4)
        self.assertEqual(self.by_source['arena_keywords.ZONES']['unread'], 5)
        self.assertEqual(self.by_source['arena_keywords.INSPIRATION']['unread'], 20)

        # arena_signatures declarative engine: 0 unread top-level gameplay params
        self.assertEqual(self.by_source['arena_signatures.SIGNATURES']['declared'], 201)
        self.assertEqual(self.by_source['arena_signatures.SIGNATURES']['unread'], 0)
        sig_tuple = self.result['signature_tuple_audit']
        self.assertEqual(sig_tuple['declared'], 425)
        self.assertEqual(
            [(r['tag'], r['index'], r['value']) for r in sig_tuple['unread']],
            [('282:fx[0]', 0, 'guard_ally')],
        )

        # items.FINISHED / arena_depth.DEPTH_ITEMS: 8 genuinely unread params
        unread_items = {
            (u['entry_id'], u['key']) for u in self.result['unread']
            if u['source'] == 'items.FINISHED'
        }
        self.assertEqual(unread_items, {
            ('clarity_charm', 'shield_duration'),
            ('evo_stone', 'stone'),
            ('lucky_egg', 'gold_per_round'),
            ('metronome', 'duration'),
            ('metronome', 'max_stacks'),
            ('mind_crystal', 'cooldown'),
            ('mind_crystal', 'energy_amount'),
            ('mind_crystal', 'limit'),
        })

        # Fully-read content tables (0 unread)
        for src in ('arena_keywords.TEMPLATES',
                    'arena_depth.COMPONENT_STATS', 'arena_bonds.ELEMENT_TIERS',
                    'arena_bonds.TACTICS', 'arena.AUGMENTS',
                    'arena_traits.TRAITS', 'arena_traits._TACTICAL_DEFAULTS'):
            self.assertEqual(self.by_source[src]['unread'], 0, src)

        # Trait findings: rain_dish weather & unreachable Combusken trait_blaze fraction
        self.assertIn(('arena_traits.ALTERNATIVES', '9:trait_rain_dish', 'weather'), self.unread_map)
        self.assertEqual(self.by_source['arena_traits.ALTERNATIVES']['unread'], 1)
        self.assertIn(('arena_gen3.GEN3_TRAITS', '256:trait_blaze', 'fraction'), self.unread_map)
        self.assertEqual(self.by_source['arena_gen3.GEN3_TRAITS']['unread'], 1)

        # Totals ratchet (144 -> 44 unread; declared grew 701 -> 722 as §B constants joined TEMPLATES)
        s = self.result['summary']
        self.assertEqual(s['total_declared'], 722)
        self.assertEqual(s['total_read'], 678)
        self.assertEqual(s['total_unread'], 44)

    def test_every_unread_entry_resolves_to_existing_file_and_line(self):
        for item in self.result['unread']:
            loc = item['location']
            self.assertIn(':', loc, item)
            rel, lines_part = loc.split(':', 1)
            target = ROOT / rel
            self.assertTrue(target.is_file(), f'missing source file for {item}')
            total_lines = len(target.read_text(encoding='utf-8').splitlines())
            for raw_no in lines_part.split(','):
                lineno = int(raw_no)
                self.assertTrue(1 <= lineno <= total_lines, f'invalid line {lineno} in {loc}')

    def test_rules_fingerprint_is_unchanged(self):
        self.assertEqual(session_save._compute_rules_fingerprint(), self.fingerprint_before)
        self.assertEqual(session_save.rules_fingerprint(), self.fingerprint_before)

    def test_committed_report_matches_detector(self):
        self.assertTrue(REPORT_PATH.is_file(), f'missing report {REPORT_PATH}')
        expected = detector.render_markdown_report(self.result)
        actual = REPORT_PATH.read_text(encoding='utf-8')
        self.assertEqual(actual, expected)


if __name__ == '__main__':
    unittest.main()
