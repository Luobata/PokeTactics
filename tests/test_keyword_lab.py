"""keyword_lab (randomized controlled battles) and keyword_meta_report (docs/79)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for path in (ROOT / 'sim', ROOT / 'tools' / 'acceptance'):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import keyword_lab  # noqa: E402
import keyword_meta_report  # noqa: E402


class LabTest(unittest.TestCase):
    def test_feature_pick_and_carry_tables(self):
        rows = keyword_lab.run(24, workers=1, seed0=3)
        self.assertEqual(rows, keyword_lab.run(24, workers=1, seed0=3), 'deterministic')
        table = keyword_lab.feature_table(rows, min_n=5)
        self.assertTrue(any(r['feature'].startswith('axis:') for r in table))
        picks = keyword_lab.pick_table(rows, min_n=1)
        self.assertTrue(picks['slot'])
        carry = keyword_lab.carry_table(keyword_lab.run(16, workers=1, seed0=5, carry=4), min_n=1)
        self.assertEqual(carry['n'], 16)
        self.assertTrue(carry['pick2'] and carry['archetype'])


class MetaReportTest(unittest.TestCase):
    def test_report_on_synthetic_games(self):
        axes = {'affliction': 3, 'suppression': 0, 'position': 1, 'tempo': 2, 'guard': 4, 'offense': 0}
        unit = {'final': 6, 'star': 2, 'picks': ['burn.link'], 'items': ['flame_orb']}
        games = [{'bots': [{'rank': r, 'axes': axes, 'top_axis': 'guard', 'units': [unit] * 2} for r in range(1, 8)]}
                 for _ in range(2)]
        report = keyword_meta_report.report(games, min_family=4)
        self.assertEqual(report['games'], 2)
        self.assertEqual(report['archetypes'][0]['archetype'], '异常+守护')
        self.assertEqual(report['families'][0]['final'], 6)


if __name__ == '__main__':
    unittest.main()
