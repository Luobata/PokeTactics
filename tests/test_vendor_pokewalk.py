"""PokeWalk is forked into vendor/pokewalk (tools/sync_pokewalk.py): no sibling checkout needed."""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import sync_pokewalk  # noqa: E402


class VendoredPokeWalk(unittest.TestCase):
    def test_fork_matches_its_source_record(self):
        self.assertEqual(sync_pokewalk.check(), [])

    def test_readers_use_the_fork(self):
        sys.path.insert(0, str(ROOT / 'tools' / 'mockups'))
        try:
            import decoders
        except ImportError as exc:  # Pillow missing: the path check below still runs
            self.skipTest(f'Pillow: {exc}')
        self.assertEqual(decoders.POKEWALK, ROOT / 'vendor' / 'pokewalk' / 'assets')

    def test_no_code_reaches_for_the_sibling_checkout(self):
        out = subprocess.run(['git', 'grep', '-n', '-e', '"ESP32-PokemonGo"', '-e', "'ESP32-PokemonGo'",
                              '-e', '../ESP32-PokemonGo', '--', '*.py', '*.js', '*.sh'],
                             cwd=ROOT, capture_output=True, text=True)
        # sync_pokewalk names the upstream; extracted_from is the recorded provenance of data/*.json.
        hits = [line for line in out.stdout.splitlines()
                if not line.startswith(('tools/sync_pokewalk.py', 'tests/test_vendor_pokewalk.py')) and '"extracted_from"' not in line]
        self.assertEqual(hits, [], 'code must read vendor/pokewalk, not ../ESP32-PokemonGo')


if __name__ == '__main__':
    unittest.main()
