#!/usr/bin/env python3
"""Fork the parts of ESP32-PokemonGo (PokeWalk) this project uses into vendor/pokewalk/.

PokeTactics used to read them from a sibling checkout (../ESP32-PokemonGo). They now live
in the repository, so a fresh clone renders, tests and extracts data on its own. This
script is the only way files enter vendor/pokewalk/: it copies exactly FILES from a
PokeWalk checkout, keeping their relative paths, and records the source commit and the
sha256 of every file in vendor/pokewalk/SOURCE.json.

  python3 tools/sync_pokewalk.py --from ../ESP32-PokemonGo          # refresh the fork
  python3 tools/sync_pokewalk.py --check                             # vendored files match SOURCE.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "pokewalk"
UPSTREAM = "https://github.com/Luobata/ESP32-PokemonGo"

# path in PokeWalk -> who reads it
FILES = {
    "assets/gen1_front.bin": "tools/mockups/decoders.py (Gen 1 front sprites, classic renderer and art manifest)",
    "assets/palettes.bin": "tools/mockups/decoders.py (sprite palettes)",
    "assets/font16.bin": "tools/mockups/decoders.py (16 px bitmap font of the classic / device renderer)",
    "assets/pokemon_art_sources.json": "tools/mockups/art_manifest.py (provenance of the sprite art)",
    "assets/moves.bin": "tools/extract_from_pokewalk.py (Chinese move names)",
    "firmware/main/combat_gen2_stats.h": "tools/extract_from_pokewalk.py (base stats)",
    "data/pokemon_moves/gold_silver.json": "tools/extract_from_pokewalk.py (moves and learnsets)",
    "data/pokemon_moves/gold_silver_types.json": "tools/extract_from_pokewalk.py (type chart)",
    "data/pokemon_names/gs_legacy.json": "tools/extract_from_pokewalk.py (Chinese names)",
    "firmware/main/music_assets.h": "tools/audio/bgm_prototype.py (music sequences)",
    "sim/audio.py": "tools/audio/bgm_prototype.py (sound-effect synthesiser)",
}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sync(source: Path) -> dict:
    missing = [rel for rel in FILES if not (source / rel).is_file()]
    if missing:
        raise SystemExit(f"not a PokeWalk checkout ({source}): missing {', '.join(missing)}")
    try:
        commit = subprocess.run(["git", "-C", str(source), "rev-parse", "HEAD"], capture_output=True,
                                text=True, check=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "-C", str(source), "status", "--porcelain", "--", *FILES],
                                    capture_output=True, text=True, check=True).stdout.strip())
    except (OSError, subprocess.CalledProcessError):
        commit, dirty = None, None
    if VENDOR.exists():
        shutil.rmtree(VENDOR)
    files = {}
    for rel, used_by in FILES.items():
        target = VENDOR / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / rel, target)
        files[rel] = {"sha256": sha256(target), "bytes": target.stat().st_size, "used_by": used_by}
    record = {"upstream": UPSTREAM, "commit": commit, "uncommitted_changes": dirty, "files": files}
    (VENDOR / "SOURCE.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n")
    return record


def check() -> list[str]:
    record = json.loads((VENDOR / "SOURCE.json").read_text())
    problems = [f"{rel}: listed in FILES but not in SOURCE.json" for rel in FILES if rel not in record["files"]]
    for rel, row in record["files"].items():
        path = VENDOR / rel
        if not path.is_file():
            problems.append(f"{rel}: missing")
        elif sha256(path) != row["sha256"]:
            problems.append(f"{rel}: sha256 differs from SOURCE.json (edit upstream and re-sync instead)")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--from", dest="source", type=Path, help="PokeWalk checkout to copy from")
    ap.add_argument("--check", action="store_true", help="verify vendor/pokewalk against SOURCE.json")
    args = ap.parse_args()
    if args.check:
        problems = check()
        print("\n".join(problems) if problems else f"vendor/pokewalk: {len(FILES)} files match SOURCE.json")
        return 1 if problems else 0
    if not args.source:
        ap.error("--from <PokeWalk checkout> or --check")
    record = sync(args.source.resolve())
    print(f"vendor/pokewalk <- {record['upstream']}@{(record['commit'] or '?')[:7]}: {len(record['files'])} files"
          + ("  (WARNING: source has uncommitted changes)" if record["uncommitted_changes"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
