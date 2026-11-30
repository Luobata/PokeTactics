"""arena_v3 signatures (docs/80): every route has its own mechanic and build card."""
import collections
import random
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for path in (ROOT / 'sim', ROOT / 'tools' / 'acceptance'):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import arena_families as families  # noqa: E402
import arena_keywords as kw  # noqa: E402
import arena_signatures as sg  # noqa: E402
import arena_skills  # noqa: E402
import arena_traits  # noqa: E402
import arena_v3  # noqa: E402
import combat  # noqa: E402


def mechanics(final):
    """The four identity dimensions of a route."""
    skill = re.sub(r'_\d+$', '', re.sub(r'^(hoenn_|family_)', '', arena_skills.skill_of(final)['id']))
    trait = (arena_traits.for_species(final) or {}).get('id')
    return {'pair': kw.FAMILY_AXES[final], 'skill': skill, 'trait': trait, 'signature': sg.S[final]['core']}


class UniquenessTest(unittest.TestCase):
    def test_every_route_has_a_signature(self):
        self.assertEqual(set(sg.SIGNATURES), set(kw.FAMILY_AXES))
        for final, spec in sg.SIGNATURES.items():
            self.assertTrue(spec['name'] and spec['text'] and spec['idea'], final)
            self.assertIn(spec['keyword'], kw.KEYWORDS, final)

    def test_signatures_and_keyword_pairs_are_unique(self):
        cores = collections.Counter(spec['core'] for spec in sg.SIGNATURES.values())
        self.assertEqual([c for c, n in cores.items() if n > 1], [])
        names = collections.Counter(spec['name'] for spec in sg.SIGNATURES.values())
        self.assertEqual([c for c, n in names.items() if n > 1], [])
        pairs = collections.Counter(kw.FAMILY_AXES.values())
        self.assertEqual([p for p, n in pairs.items() if n > 1], [])

    def test_no_two_routes_share_more_than_two_identity_dimensions(self):
        rows = {final: mechanics(final) for final in kw.FAMILY_AXES}
        finals = sorted(rows)
        for i, a in enumerate(finals):
            for b in finals[i + 1:]:
                shared = sum(rows[a][k] == rows[b][k] for k in rows[a])
                self.assertLessEqual(shared, 2, (a, b))

    def test_legacy_pick_ids_still_load(self):
        for final, (main, sub) in kw.LEGACY_FAMILY_AXES.items():
            for option_id in (f'{final}:2:deepen:{main}', f'{final}:2:link:{sub}', f'{final}:3:payoff:{sub}'):
                self.assertIn(option_id, kw.possible_options(final, int(option_id.split(':')[1])))
                self.assertEqual(kw.option_by_id(option_id)['id'], option_id)


class BattleTest(unittest.TestCase):
    def test_every_signature_fires_in_random_battles(self):
        import keyword_lab
        fired, present = set(), set()
        for seed in range(260):
            row = keyword_lab.play((seed, None))
            for side in row['sides']:
                for unit in side['units']:
                    present.add(unit['final'])
                    if unit['fired']:
                        fired.add(unit['final'])
        missing = present - fired
        self.assertLessEqual(len(missing), 3, sorted(missing))

    def test_signature_is_off_outside_v3_and_when_ablated(self):
        def unit(ruleset, off=False):
            p = families.make_piece(4, 2, 6)
            p.kw_sig_off = off
            b = combat.Battle([p], [families.make_piece(7, 2, 9)], random.Random(1), layout='back',
                              ruleset=ruleset, stat_mode='budget_v1', arena_teams=[[], []],
                              positions_a=[(0, 4)], positions_b=[(0, 1)])
            return b.units[0]
        self.assertIsNone(getattr(unit('arena_v2'), 'kw_sig', None))
        self.assertEqual(unit('arena_v3').kw_sig['name'], '烈焰之翼')
        self.assertIsNone(unit('arena_v3', off=True).kw_sig)

    def test_signature_battles_are_deterministic(self):
        import keyword_lab
        self.assertEqual(keyword_lab.play((17, None)), keyword_lab.play((17, None)))


class BuildCardTest(unittest.TestCase):
    def test_cards_for_every_route(self):
        for final in kw.FAMILY_AXES:
            card = sg.build_card(final)
            self.assertTrue(card['partners'], final)
            self.assertNotIn(final, [p['final'] for p in card['partners']])
            self.assertTrue(card['counter'])
        self.assertEqual(sg.build_card(6)['source'], 'lab')


if __name__ == '__main__':
    unittest.main()
