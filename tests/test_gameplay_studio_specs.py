"""Round-trip, closed-vocab, proposal, and game-kit JSON Schema tests for Gameplay Studio."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / 'sim', ROOT / 'tools' / 'acceptance', ROOT / 'tools' / 'mockups'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import arena_signatures as sg  # noqa: E402
import battle_script  # noqa: E402
import studio_specs  # noqa: E402

GAME_KIT_ROOT = Path('/data00/home/yaochenghao/luobata/game-kit')
NODE = shutil.which('node')


class VocabAndRoundTripTest(unittest.TestCase):
    def test_vocab_covers_all_engine_primitives(self):
        vocab = studio_specs.export_vocab()
        self.assertEqual(vocab['schema_version'], 1)
        self.assertEqual(vocab['kind'], 'effect_vocab')
        self.assertEqual(vocab['game'], 'poketactics')
        # Appendix A counts
        self.assertEqual(len(vocab['triggers']), 15)
        self.assertGreaterEqual(len(vocab['conditions']), 12)
        self.assertGreaterEqual(len(vocab['effects']), 39)
        self.assertEqual(len(vocab['selectors']), 23)
        self.assertEqual(set(vocab['moments']), set(battle_script.MOMENT_TEMPLATE.values()))
        # Rare conditions carry supply counts from the pool
        self.assertTrue(vocab['conditions']['blocked_or_controlled']['rare'])
        self.assertGreater(vocab['conditions']['blocked_or_controlled']['supply_count'], 0)
        self.assertTrue(vocab['conditions']['blocked']['rare'])
        self.assertGreater(vocab['conditions']['blocked']['supply_count'], 0)

    def test_all_73_signatures_round_trip_losslessly(self):
        vocab = studio_specs.export_vocab()
        exported = studio_specs.export_all_signatures(vocab)
        self.assertEqual(len(exported), 73)
        self.assertEqual(len(exported), len(sg.SIGNATURES))

        for final, expected in sorted(sg.SIGNATURES.items()):
            sid = f'sig:{final}'
            spec = exported[sid]
            check = studio_specs.validate_spec(spec, vocab)
            self.assertTrue(check['valid'], f'{sid}: {check["errors"]}')
            self.assertTrue(check['playable'], f'{sid}: {check["proposal_reasons"]}')
            self.assertTrue(check['auto_text'], f'{sid} auto_text empty')

            compiled = studio_specs.compile_signature(spec, vocab)
            self.assertEqual(compiled, expected, f'round-trip mismatch for {sid}')

    def test_rejects_unknown_blocks_and_out_of_range_params(self):
        vocab = studio_specs.export_vocab()
        base = studio_specs.export_signature(68, vocab)

        bad_effect = json.loads(json.dumps(base))
        bad_effect['effects'] = [{'do': 'summon_meteor_unknown', 'to': 'target'}]
        res = studio_specs.validate_spec(bad_effect, vocab)
        self.assertFalse(res['valid'])
        self.assertFalse(res['playable'])
        self.assertTrue(any('summon_meteor_unknown' in e for e in res['errors']))
        with self.assertRaises(ValueError):
            studio_specs.compile_signature(bad_effect, vocab)

        bad_cond = json.loads(json.dumps(base))
        bad_cond['conditions'] = [{'is': 'moon_phase_unknown'}]
        res = studio_specs.validate_spec(bad_cond, vocab)
        self.assertFalse(res['valid'])
        self.assertFalse(res['playable'])

        bad_range = json.loads(json.dumps(base))
        bad_range['effects'][0]['seconds'] = 99.0
        res = studio_specs.validate_spec(bad_range, vocab)
        self.assertFalse(res['valid'])
        self.assertTrue(any('seconds' in e for e in res['errors']))

    def test_proposals_render_text_save_to_disk_and_block_playtest(self):
        vocab = studio_specs.export_vocab()
        proposal = studio_specs.export_signature(68, vocab)
        proposal['name'] = '墙角岩壁（提案）'
        proposal['status'] = 'proposal'
        proposal['effects'] = [
            {'do': 'raise_wall_custom', 'to': 'target', 'fx': 'area_quake'},
            {'do': 'push', 'to': 'target'},
        ]
        proposal['proposals'] = [
            {
                'kind': 'effect',
                'key': 'raise_wall_custom',
                'label': '立岩墙',
                'description': '在目标身后立一格岩墙',
                'provides': ['岩墙', '被挡住'],
            }
        ]
        proposal['text'] = {'auto': True, 'override': None}

        res = studio_specs.validate_spec(proposal, vocab)
        self.assertTrue(res['valid'], res['errors'])
        self.assertTrue(res['is_proposal'])
        self.assertFalse(res['playable'])
        self.assertIn('立岩墙（提案）', res['auto_text'])
        self.assertIn('岩墙', res['tokens']['provides'])
        with self.assertRaises(ValueError):
            studio_specs.compile_signature(proposal, vocab)

        with tempfile.TemporaryDirectory() as tmp:
            saved = studio_specs.save_proposal(proposal, directory=Path(tmp))
            self.assertTrue(saved['ok'])
            self.assertFalse(saved['playable'])
            self.assertTrue(Path(saved['path']).is_file())
            listed = studio_specs.list_proposals(directory=Path(tmp))
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]['spec']['name'], '墙角岩壁（提案）')

    def test_fx_recipe_id_binding_and_override_number_warning(self):
        vocab = studio_specs.export_vocab()
        spec = studio_specs.export_signature(68, vocab)
        spec['effects'][0]['fx'] = 'cat.control'
        spec['effects'][1]['fx'] = 'cat.execute'
        compiled = studio_specs.compile_signature(spec, vocab, include_fx_meta=True)
        self.assertEqual(compiled['fx_recipes'], ('cat.control', 'cat.execute'))

        # Changing numeric parameter while keeping stale override emits a non-blocking warning
        spec['effects'][0]['seconds'] = 2.0
        res = studio_specs.validate_spec(spec, vocab)
        self.assertTrue(res['playable'])
        self.assertTrue(any('text.override' in w for w in res['warnings']), res['warnings'])

    @unittest.skipUnless(
        NODE and (GAME_KIT_ROOT / 'node_modules' / 'ajv').is_dir()
        and (GAME_KIT_ROOT / 'schemas' / 'effect-vocab.v1.schema.json').is_file(),
        'requires game-kit checkout with Ajv installed',
    )
    def test_exported_vocab_and_73_specs_pass_game_kit_ajv_schemas(self):
        vocab = studio_specs.export_vocab()
        specs = studio_specs.export_all_signatures(vocab)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            vocab_path = tmp_path / 'vocab.json'
            specs_path = tmp_path / 'specs.json'
            vocab_path.write_text(json.dumps(vocab, ensure_ascii=False), encoding='utf-8')
            specs_path.write_text(json.dumps(specs, ensure_ascii=False), encoding='utf-8')

            script = f"""
const fs = require('node:fs');
const {{ Ajv2020 }} = require('{GAME_KIT_ROOT}/node_modules/ajv/dist/2020.js');
const ajv = new Ajv2020({{ allErrors: true, strict: true }});
const checkVocab = ajv.compile(JSON.parse(fs.readFileSync('{GAME_KIT_ROOT}/schemas/effect-vocab.v1.schema.json', 'utf8')));
const checkSpec = ajv.compile(JSON.parse(fs.readFileSync('{GAME_KIT_ROOT}/schemas/effect-spec.v1.schema.json', 'utf8')));
const vocab = JSON.parse(fs.readFileSync({json.dumps(str(vocab_path))}, 'utf8'));
if (!checkVocab(vocab)) {{
  console.error('VOCAB ERRORS:', JSON.stringify(checkVocab.errors, null, 2));
  process.exit(1);
}}
const specs = JSON.parse(fs.readFileSync({json.dumps(str(specs_path))}, 'utf8'));
for (const [id, spec] of Object.entries(specs)) {{
  if (!checkSpec(spec)) {{
    console.error('SPEC ERROR ' + id + ':', JSON.stringify(checkSpec.errors, null, 2));
    process.exit(1);
  }}
}}
console.log('AJV OK: vocab + ' + Object.keys(specs).length + ' specs');
"""
            proc = subprocess.run([NODE, '-e', script], capture_output=True, text=True, timeout=20)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn('AJV OK: vocab + 73 specs', proc.stdout)


if __name__ == '__main__':
    unittest.main()
