"""Snapshot and single-source-of-truth tests for data-driven rule text generation (Route B step 2).

Verifies that:
1. All 72 ``arena_keywords.TEMPLATES``, 15 ``arena_keywords.SIGNATURE`` star-up
   options, 10 ``arena_keywords.REACTIONS``, 20 reaction inspirations, and 73
   ``arena_signatures.SIGNATURES`` render directly from structured data tables
   and match the committed golden snapshot (``tests/fixtures/rule_text_snapshots.json``).
2. Every declared parameter in ``TEMPLATES`` and ``SIGNATURE_SPECS`` is bound to
   a placeholder in its template, and mutating parameters updates rendered text
   and combat execution together.
3. No hand-written ``【…】`` rule text literals remain in ``sim/arena_signatures.py``
   ``_sig(...)`` definitions.
"""
import ast
import json
import random
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
SIM = ROOT / 'sim'
for _p in (SIM, ROOT / 'tools' / 'acceptance'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import arena_families as families  # noqa: E402
import arena_keywords as kw  # noqa: E402
import arena_signatures as sg  # noqa: E402
import arena_text  # noqa: E402
import arena_v3  # noqa: E402
import combat  # noqa: E402

SNAPSHOT_PATH = ROOT / 'tests' / 'fixtures' / 'rule_text_snapshots.json'


def build_rule_text_snapshot():
    """Collect all data-generated keyword and signature rule texts in deterministic order."""
    templates = {}
    for kword in kw.KEYWORD_ORDER:
        for kind in kw.TEMPLATE_KINDS:
            templates[f'{kword}.{kind}'] = kw.TEMPLATES[kword][kind]['text']

    signature_options = {}
    for sid in sorted(kw.SIGNATURE):
        for star in sorted(kw.SIGNATURE[sid]):
            for row in kw.SIGNATURE[sid][star]:
                key = f"{sid}:{star}:{row['slot']}:{row['keyword']}"
                signature_options[key] = row['text']

    reactions = {}
    inspirations = {}
    for rid in sorted(kw.REACTIONS):
        spec = kw.REACTIONS[rid]
        reactions[rid] = {'need': spec['need'], 'effect': spec['effect']}
        a, b = spec['keys']
        inspirations[f'{rid}:{a}->{b}'] = kw.render_inspiration_text(rid, b)
        inspirations[f'{rid}:{b}->{a}'] = kw.render_inspiration_text(rid, a)

    signatures = {}
    for final in sorted(sg.SIGNATURES):
        signatures[f'sig:{final}'] = sg.SIGNATURES[final]['text']

    return {
        'version': 1,
        'counts': {
            'templates': len(templates),
            'signature_options': len(signature_options),
            'reactions': len(reactions),
            'inspirations': len(inspirations),
            'signatures': len(signatures),
        },
        'templates': templates,
        'signature_options': signature_options,
        'reactions': reactions,
        'inspirations': inspirations,
        'signatures': signatures,
    }


def _piece(fid, star=2, picks=(), branch=None):
    branch = branch or families.FAMILIES[fid][1][0][-1]
    p = families.make_piece(fid, star, branch if star > 1 or len(families.FAMILIES[fid][1]) == 1 else None)
    p.skill_mods = tuple(picks)
    return p


def _battle(a, b, seed=1, pos_a=None, pos_b=None):
    return combat.Battle(
        a, b, random.Random(seed), layout='back', ruleset='arena_v3',
        stat_mode='budget_v1', arena_teams=[[], []], arena_terrain='plain',
        positions_a=pos_a or [(c, 4) for c in range(len(a))],
        positions_b=pos_b or [(c, 1) for c in range(len(b))],
    )


class RuleTextGenerationTest(unittest.TestCase):
    def test_snapshot_matches_golden(self):
        self.assertTrue(SNAPSHOT_PATH.is_file(), f'missing golden snapshot {SNAPSHOT_PATH}')
        expected = json.loads(SNAPSHOT_PATH.read_text(encoding='utf-8'))
        actual = build_rule_text_snapshot()
        self.assertEqual(actual['counts'], {
            'templates': 72,
            'signature_options': 15,
            'reactions': 10,
            'inspirations': 20,
            'signatures': 73,
        })
        self.assertEqual(actual, expected)

    def test_every_template_param_is_bound_to_placeholder_and_matches_rendered_text(self):
        for kword in kw.KEYWORD_ORDER:
            for kind in kw.TEMPLATE_KINDS:
                spec = kw.TEMPLATES[kword][kind]
                placeholders = arena_text.template_placeholders(spec['template'])
                missing = set(spec['params']) - placeholders
                self.assertEqual(missing, set(), f'{kword}.{kind}: unreferenced params {missing}')
                self.assertEqual(spec['text'], kw.render_template_text(kword, kind))

        for sid, stars in kw.SIGNATURE.items():
            for star, rows in stars.items():
                for row in rows:
                    placeholders = arena_text.template_placeholders(row['template'])
                    missing = set(row['params']) - placeholders
                    self.assertEqual(missing, set(), f"{sid}:{star}:{row['impl']}: unreferenced params {missing}")
                    self.assertEqual(row['text'], kw.render_signature_option_text(row['impl']))

        for rid, spec in kw.REACTIONS.items():
            need, effect = kw.render_reaction_text(rid)
            self.assertEqual((spec['need'], spec['effect']), (need, effect))

        for final, spec in sg.SIGNATURES.items():
            self.assertEqual(spec['text'], sg.render_text(spec), final)
            self.assertTrue(spec['text'].startswith('【'), (final, spec['text']))

    def test_no_handwritten_bracket_text_in_arena_signatures_definitions(self):
        tree = ast.parse((SIM / 'arena_signatures.py').read_text(encoding='utf-8'))
        sig_calls = 0
        for node in tree.body:
            if (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
                    and isinstance(node.value.func, ast.Name) and node.value.func.id == '_sig'):
                sig_calls += 1
                for arg in node.value.args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        self.assertNotIn('【', arg.value, f'hand-written trigger text on line {node.lineno}')
        self.assertEqual(sig_calls, 73)

    def test_mutating_params_dynamically_updates_generated_texts(self):
        self.assertEqual(
            kw.render_template_text('field', 'link', {'cells': 4, 'duration': 9.}),
            '【施法后】在主目标周围铺 4 格岩钉（9 秒）',
        )
        burn_ks = kw.render_template_text('burn', 'keystone', {'cap': 14, 'seconds': 5})
        self.assertIn('6→14', burn_ks)
        self.assertIn('×5 秒', burn_ks)

        impact_d = kw.render_template_text('impact', 'deepen', {'distance': 2, 'bonus': .75})
        self.assertIn('推 2 格', impact_d)
        self.assertIn('+75%', impact_d)

        self.assertIn('最多 2 名邻格敌人', kw.render_template_text('exposed', 'keystone', {'targets': 2}))
        self.assertIn('最近 3 名敌人', kw.render_template_text('daunt', 'keystone', {'bonus': .20, 'targets': 3, 'duration': 8.}))
        self.assertIn('变为 3 倍', kw.render_template_text('retaliate', 'keystone', {'reflect': .25, 'mult': 3.}))
        self.assertIn('不触发畏缩', kw.render_template_text('retaliate', 'deepen', {'flinch': False, 'every': 4.}))

        self.assertIn('3 名敌人也叠 4 层', kw.render_signature_option_text('sig_ember_spread', {'targets': 3, 'stacks': 4}))
        need, eff = kw.render_reaction_text('blaze_toxin', {'min': 4, 'per_stack': .05})
        self.assertIn('≥4', need)
        self.assertIn('5%', eff)
        self.assertIn('+75%', kw.render_inspiration_text('overload', 'drain', bonus=.75))

        mutated_sig = {
            **sg.SIGNATURES[68],
            'fx': (('stun', 2.5, 'target'), ('dmg', 'lost', .85, 'target')),
            'cd': 4.,
            'limit': 2,
        }
        rendered_sig = sg.render_text(mutated_sig)
        self.assertIn('眩晕 2.5 秒', rendered_sig)
        self.assertIn('85%', rendered_sig)
        self.assertIn('4 秒一次', rendered_sig)
        self.assertIn('每战 2 次', rendered_sig)

    def test_signature_option_params_drive_runtime_combat(self):
        with patch.dict(kw.SIGNATURE_SPECS['sig_thunder_net']['params'], {'bonus': .65}):
            b = _battle([_piece(172, 3, ('26:3:payoff:spread',))], [_piece(7, 2)])
            b.units[1].kw_marks['shock'] = 1
            rows = {r[2]: r[3] for r in arena_v3.damage_factors(b, b.units[0], b.units[1], {'id': 'm'}, 1.0)}
            self.assertAlmostEqual(rows['sig_thunder_net'], 1.65)

        with patch.dict(kw.SIGNATURE_SPECS['sig_ember_spread']['params'], {'targets': 1, 'stacks': 3}):
            b = _battle([_piece(4, 2, ('6:2:deepen:burn',))],
                        [_piece(7, 2), _piece(66, 2), _piece(74, 2)],
                        pos_a=[(1, 3)], pos_b=[(1, 1), (0, 1), (2, 1)])
            arena_v3._on_primary(b, b.units[0], b.units[1], 1.0, 0, 50, {'type': 'FIRE'})
            spread_marks = sorted(u.kw_marks['burn'] for u in (b.units[2], b.units[3]))
            self.assertEqual(spread_marks, [0, 3])

    def test_arena_text_keeps_keywords_isolated_from_combat(self):
        code = (
            'import sys; sys.path.insert(0, %r); '
            'import arena_text, arena_keywords, arena_signatures; '
            'print("combat" in sys.modules)' % str(SIM)
        )
        proc = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, check=True)
        self.assertEqual(proc.stdout.strip(), 'False')


if __name__ == '__main__':
    unittest.main()
