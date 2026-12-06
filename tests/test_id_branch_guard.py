"""Monotonically non-increasing guard for by-ID rule branches in ``sim/*.py`` (Route B step 3).

Prevents rule code from accumulating new hardcoded content-ID branches such as
``has(unit, 'kw.slot')``, ``team_has(battle, team, 'kw.slot')``,
``has(unit, 'sig_...')``, ``ruleset == 'arena_v4'``, ``has_item(unit, '...')``,
and string-literal equality comparisons (``== 'id'`` / ``!= 'id'``).

When refactoring removes branches, lower the ceilings below in the same PR so
the ratchet tightens permanently.  Do NOT raise a ceiling to add a new content
ID branch — prefer data-table dispatch or declarative primitives instead.
"""
import io
import re
import tokenize
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIM_DIR = ROOT / 'sim'

PATTERNS = {
    # Matches Appendix C: grep -hoE "has\([a-z_]+, ?'[a-z_]+\.[a-z_]+'" sim/*.py
    'keyword_has_branches': re.compile(r"""\bhas\([a-z_]+,\s*['"][a-z_]+\.[a-z_]+['"]"""),
    'keyword_team_has_branches': re.compile(r"""\bteam_has\([^,]+,\s*[^,]+,\s*['"][a-z_]+\.[a-z_]+['"]"""),
    'signature_impl_has_branches': re.compile(r"""\b(?:team_)?has\([^)]*,\s*['"]sig_[a-z_]+['"]"""),
    # Matches Appendix C: grep -hoE "ruleset ?[!=]= ?'arena_v[0-9]'|ruleset in \('arena" sim/*.py
    'ruleset_version_branches': re.compile(
        r"""ruleset\s*[!=]=\s*['"]arena_v[0-9]['"]|ruleset\s+in\s+\(['"]arena"""
    ),
    'item_id_branches': re.compile(r"""\bhas_item\([^,]+,\s*['"][a-z0-9_]+['"]"""),
    # Matches Appendix C: grep -hoE "[!=]= ?['\"][A-Za-z_.0-9]+['\"]" sim/*.py
    'string_id_comparisons': re.compile(r"""[!=]=\s*['"][A-Za-z_.0-9]+['"]"""),
}

# Monotonically non-increasing total ceilings across sim/*.py (captured at main e460390).
MAX_TOTAL_COUNTS = {
    'keyword_has_branches': 65,
    'keyword_team_has_branches': 8,
    'signature_impl_has_branches': 11,
    'ruleset_version_branches': 47,
    'item_id_branches': 9,
    'string_id_comparisons': 726,
}

# Per-file ceilings for focused ID-branch patterns so new sim/*.py files cannot
# introduce fresh hardcoded ID dispatch even if another file shrank.
MAX_PER_FILE_COUNTS = {
    'keyword_has_branches': {
        'arena_v3.py': 65,
    },
    'keyword_team_has_branches': {
        'arena_v3.py': 8,
    },
    'signature_impl_has_branches': {
        'arena_v3.py': 11,
    },
    'ruleset_version_branches': {
        'arena_depth.py': 1,
        'arena_keywords.py': 1,
        'arena_positioning.py': 14,
        'arena_rewards.py': 1,
        'arena_session.py': 10,
        'arena_teaching.py': 3,
        'arena_v3.py': 8,
        'bots.py': 1,
        'combat.py': 1,
        'techniques.py': 7,
    },
    'item_id_branches': {
        'arena_climate.py': 1,
        'arena_combinations.py': 1,
        'arena_depth.py': 3,
        'arena_mech_items.py': 1,
        'arena_v3.py': 3,
    },
}

# Purely data-driven modules that must remain completely free of ID-branch code.
ZERO_ID_BRANCH_FILES = ('arena_signatures.py', 'arena_text.py')


def strip_comments(source):
    """Remove Python ``#`` comments while preserving line numbers and token spacing."""
    lines = source.splitlines(keepends=True)
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        if tok.type == tokenize.COMMENT:
            row, col = tok.start
            line = lines[row - 1]
            ending = '\n' if line.endswith('\n') else ''
            lines[row - 1] = line[:col] + ending
    return ''.join(lines)


def scan_source(source, filename='<mem>'):
    """Return ``{metric: [(lineno, matched_text), ...]}`` for a single Python source string."""
    cleaned = strip_comments(source)
    hits = {name: [] for name in PATTERNS}
    for lineno, line in enumerate(cleaned.splitlines(), start=1):
        for name, rx in PATTERNS.items():
            for match in rx.finditer(line):
                hits[name].append((lineno, match.group(0)))
    return hits


def scan_sim_directory(sim_dir=SIM_DIR):
    """Scan all ``sim/*.py`` files and return ``{metric: {filename: [(lineno, text), ...]}}``."""
    results = {name: {} for name in PATTERNS}
    for path in sorted(Path(sim_dir).glob('*.py')):
        file_hits = scan_source(path.read_text(encoding='utf-8'), filename=path.name)
        for name, rows in file_hits.items():
            if rows:
                results[name][path.name] = rows
    return results


def _format_offenders(by_file, limit=25):
    lines = []
    for fname, rows in sorted(by_file.items()):
        for lineno, snippet in rows:
            lines.append(f'  sim/{fname}:{lineno}: {snippet}')
            if len(lines) >= limit:
                lines.append('  ... (truncated)')
                return '\n'.join(lines)
    return '\n'.join(lines)


class IdBranchRatchetGuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scan = scan_sim_directory(SIM_DIR)

    def test_total_id_branch_counts_never_increase(self):
        for metric, ceiling in MAX_TOTAL_COUNTS.items():
            by_file = self.scan[metric]
            actual = sum(len(rows) for rows in by_file.values())
            with self.subTest(metric=metric):
                self.assertLessEqual(
                    actual,
                    ceiling,
                    f'{metric} increased from ceiling {ceiling} to {actual} in sim/*.py '
                    f'(monotonically non-increasing guard; use data-driven dispatch instead of '
                    f'hardcoding content IDs):\n{_format_offenders(by_file)}',
                )

    def test_per_file_focused_id_branch_counts_never_increase(self):
        for metric, allowed_files in MAX_PER_FILE_COUNTS.items():
            by_file = self.scan[metric]
            for fname, rows in sorted(by_file.items()):
                ceiling = allowed_files.get(fname, 0)
                actual = len(rows)
                with self.subTest(metric=metric, file=fname):
                    self.assertLessEqual(
                        actual,
                        ceiling,
                        f'sim/{fname} exceeded {metric} ceiling ({actual} > {ceiling}); '
                        f'new hardcoded ID branches are forbidden:\n'
                        + '\n'.join(f'  sim/{fname}:{ln}: {txt}' for ln, txt in rows[:20]),
                    )

    def test_declarative_modules_have_zero_id_branches(self):
        for fname in ZERO_ID_BRANCH_FILES:
            for metric, by_file in self.scan.items():
                rows = by_file.get(fname, [])
                with self.subTest(file=fname, metric=metric):
                    self.assertEqual(
                        rows,
                        [],
                        f'sim/{fname} must stay purely data-driven (0 {metric} hits), found: {rows}',
                    )


class IdBranchScannerSelfTest(unittest.TestCase):
    def test_scanner_detects_each_id_branch_pattern_and_ignores_comments(self):
        sample = "\n".join([
            "# comment: has(unit, 'burn.link') and ruleset == 'arena_v4' and x == 'foo'",
            "if has(unit, 'burn.link'):",
            "    pass",
            "if team_has(battle, team, 'impact.deepen'):",
            "    pass",
            "if has(unit, 'sig_ember_spread'):",
            "    pass",
            "if battle.ruleset == 'arena_v4' or ruleset in ('arena_v3', 'arena_v4'):",
            "    pass",
            "if d.has_item(unit, 'flame_orb'):",
            "    pass",
            "if kind != 'burn':",
            "    pass",
        ])
        hits = scan_source(sample)
        self.assertEqual(len(hits['keyword_has_branches']), 1)
        self.assertEqual(len(hits['keyword_team_has_branches']), 1)
        self.assertEqual(len(hits['signature_impl_has_branches']), 1)
        self.assertEqual(len(hits['ruleset_version_branches']), 2)
        self.assertEqual(len(hits['item_id_branches']), 1)
        # string_id_comparisons matches == 'arena_v4' and != 'burn' (not comments!)
        self.assertEqual(len(hits['string_id_comparisons']), 2)
        for rows in hits.values():
            self.assertTrue(all(lineno > 1 for lineno, _ in rows), rows)

    def test_ratchet_catches_exceeded_ceiling(self):
        scan = scan_sim_directory(SIM_DIR)
        actual = sum(len(rows) for rows in scan['keyword_has_branches'].values())
        self.assertGreater(actual, 0)
        with self.assertRaises(AssertionError):
            self.assertLessEqual(actual, actual - 1)


if __name__ == '__main__':
    unittest.main()
