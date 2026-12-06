#!/usr/bin/env python3
"""arena_v4 build-engine lab (docs/84): what does a maker add to a team that can cash it in?

Side A is an engine team: 1-2 makers, 3 units that cash the engine in, random fillers.
Side B is a random team.  Every seed is played twice, makers on and makers off (the
maker units stay, only their engine effect is removed), so the gap is the engine's value.

    python3 sim/engine_lab.py --battles 3000 --workers 16
"""
import argparse
import random
import statistics
import sys
from multiprocessing import Pool
from pathlib import Path

SIM = Path(__file__).resolve().parent
if str(SIM) not in sys.path:
    sys.path.insert(0, str(SIM))


def _init(overrides=()):
    import keyword_lab
    keyword_lab.RULESET = 'arena_v4'
    import arena_engines
    for key, value in overrides:          # --set NAME=VALUE sweeps (module constants of arena_engines)
        setattr(arena_engines, key, type(getattr(arena_engines, key))(value))


def _rosters():
    import arena_engines as eng
    import arena_families as fam
    import arena_keywords as kw
    from data import pokedex
    of = {path[-1]: fid for fid, (_cost, paths) in fam.FAMILIES.items() for path in paths if fid not in fam.RARE}
    out = {}
    for key in eng.ENGINES:
        makers, users = [], []
        for final, fid in of.items():
            row = eng.tags(final, pokedex().species_record(final).get('types', ()))
            if key in row['provides'] and final not in eng.ROUTE_ONLY:
                makers.append((fid, final))
            elif key in row['needs']:
                users.append((fid, final))
        out[key] = (sorted(makers), sorted(users))
    return out, sorted(set(of.values()))


def play(args):
    seed, engine = args
    import combat
    import keyword_lab as kl
    rosters, fids = _rosters()
    makers, users = rosters[engine]
    results = {}
    for off in (False, True):
        rng = random.Random(seed)
        _f, item_pool = kl._pools()
        picked = rng.sample(makers, min(len(makers), 1 + seed % 2)) + rng.sample(users, 3)
        taken = {fid for fid, _ in picked}
        picked += [(fid, None) for fid in rng.sample([f for f in fids if f not in taken], 6 - len(picked))]
        stars = [3, 3, 2, 2, 2, 2]
        rng.shuffle(stars)
        team = [kl._unit(rng, fid, star, item_pool, final=final) for (fid, final), star in zip(picked, stars)]
        for entry, final in team:
            piece = entry[0] if isinstance(entry, tuple) else entry
            piece.engine_off = off
        other = kl._team(rng, fids, item_pool)
        comp_a, comp_b = [x[0] for x in team], [x[0] for x in other]
        terrain = kl.TERRAINS[seed % len(kl.TERRAINS)]
        battle = combat.Battle(comp_a, comp_b, random.Random(seed), layout='back', ruleset='arena_v4',
                               stat_mode='budget_v1', arena_teams=[[], []], arena_terrain=terrain,
                               arena_climate=[('calm', 0.)],
                               positions_a=kl._positions(comp_a, 0, terrain, opponent=comp_b),
                               positions_b=kl._positions(comp_b, 1, terrain, opponent=comp_a))
        winner = battle.run()['winner']
        ledger = {row['id']: row['triggers'] for row in battle.fx.ledger.view(0) if row['source'] == 'engine'}
        results[off] = (1. if winner == 0 else .5 if winner is None else 0., ledger)
    return engine, results


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--battles', type=int, default=2000)
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--engine', help='only this engine (wall / rain / sun)')
    ap.add_argument('--set', action='append', default=[], help='override an arena_engines constant, NAME=VALUE')
    args = ap.parse_args(argv)
    overrides = tuple(tuple(item.split('=', 1)) for item in args.set)
    _init(overrides)
    import arena_engines as eng
    keys = [args.engine] if args.engine else list(eng.ENGINES)
    jobs = [(args.seed + i, key) for key in keys for i in range(args.battles)]
    with Pool(args.workers, initializer=_init, initargs=(overrides,)) as pool:
        rows = pool.map(play, jobs, chunksize=max(1, len(jobs) // (args.workers * 8)))
    print('引擎    制造者开  制造者关   差值   ±95%   每场触发')
    for key in keys:
        mine = [r for k, r in rows if k == key]
        on, off = [r[False][0] for r in mine], [r[True][0] for r in mine]
        gaps = [a - b for a, b in zip(on, off)]
        ci = 1.96 * statistics.pstdev(gaps) / len(gaps) ** .5
        fires = {}
        for r in mine:
            for name, n in r[False][1].items():
                fires[name] = fires.get(name, 0) + n
        text = ' '.join(f'{name}={n / len(mine):.1f}' for name, n in sorted(fires.items()))
        print(f"{eng.ENGINES[key]['name']:<4} {statistics.mean(on):>8.3f} {statistics.mean(off):>8.3f} "
              f"{statistics.mean(gaps):>+7.3f} {ci:>6.3f}   {text}")


if __name__ == '__main__':
    main()
