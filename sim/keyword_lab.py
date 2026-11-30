#!/usr/bin/env python3
"""arena_v3 keyword lab: randomized controlled battles (docs/79).

Whole-game bot probes mix in economy and bot taste.  Here both sides are drawn
from the same random process (6 units, two 3★ + four 2★, random families,
random star-up picks, ~60% carry one random obtainable item, terrain rotates),
so the win-rate gap between sides *with* and *without* a feature estimates that
feature's battle value.

    python3 sim/keyword_lab.py --battles 20000 --workers 40            # feature table
    python3 sim/keyword_lab.py --carry 4 --battles 6000 --workers 40   # one carry, many builds

Carry mode fixes one family at 3★ on side A and randomizes its picks, item,
partners and terrain; it reports how the carry's win rate depends on its
picks, its item's axis and its team's archetype (two strongest axes): "the same
Pokémon, played differently".
"""
import argparse
import json
import math
import random
import statistics
import sys
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

SIM = Path(__file__).resolve().parent
if str(SIM) not in sys.path:
    sys.path.insert(0, str(SIM))

TERRAINS = (None, 'highland', 'mana_spring', 'brambles', 'sanctum', 'swamp', 'embers')
ITEM_RATE = .6


def _pools():
    import arena_families as fam
    import items
    import arena_keywords as kw
    fids = sorted(f for f in fam.FAMILIES if f not in fam.RARE)
    pool = [k for k in items.obtainable('arena_v3') if kw.ITEM_KEYWORDS.get(k)]
    return fids, pool


def _unit(rng, fid, star, item_pool, item=None, picks=None):
    import arena_families as fam
    import arena_keywords as kw
    final = rng.choice(fam.FAMILIES[fid][1])[-1]
    piece = fam.make_piece(fid, star, final)
    if picks is None:
        picks = [rng.choice(kw.star_options(final, 2))['id']]
        if star == 3:
            board = {a: rng.randrange(5) for a in kw.AXIS_ORDER}
            picks.append(rng.choice(kw.star_options(final, 3, board, seed=rng.randrange(1 << 16)))['id'])
    piece.skill_mods = tuple(picks)
    if item is None and rng.random() < ITEM_RATE:
        item = rng.choice(item_pool)
    return (piece, item) if item else piece, final


def _team(rng, fids, item_pool, carry=None, ablate=False):
    stars = [3, 3, 2, 2, 2, 2]
    rng.shuffle(stars)
    chosen = rng.sample([f for f in fids if f != carry], 6)
    units = []
    if carry is not None:
        stars[0] = 3
        chosen[0] = carry
    for fid, star in zip(chosen, stars):
        entry, final = _unit(rng, fid, star, item_pool)
        if ablate:
            piece = entry[0] if isinstance(entry, tuple) else entry
            piece.kw_sig_off = rng.random() < .5
        units.append((entry, final))
    return units


def _features(team, battle, side):
    """Feature set of one side, read from the built battle (true keywords, tiers)."""
    import arena_keywords as kw
    feats = set()
    units = [u for u in battle.units if u.team == side]
    for u in units:
        feats.update('impl:' + i for i in getattr(u, 'kw_impls', ()))
        for item in (getattr(u, 'item_key', None),):
            if item:
                feats.add('item:' + item)
    for axis, tier in battle.kw_tiers[side].items():
        for level in range(1, tier + 1):
            feats.add(f'axis:{axis}>={kw.RESONANCE_THRESHOLDS[level - 1]}')
    return feats, units


def _archetype(counts):
    import arena_keywords as kw
    ranked = sorted(kw.AXIS_ORDER, key=lambda a: (-counts.get(a, 0), kw.AXIS_ORDER.index(a)))
    return '+'.join(sorted(ranked[:2], key=kw.AXIS_ORDER.index))


def _positions(comp, team, terrain):
    import arena_depth
    return arena_depth.formation([c[0] if isinstance(c, tuple) else c for c in comp], team, terrain or 'plain')


def play(args):
    seed, carry = args[:2]
    ablate = len(args) > 2 and args[2]
    import combat
    import arena_keywords as kw
    rng = random.Random(seed)
    fids, item_pool = _pools()
    terrain = TERRAINS[seed % len(TERRAINS)]
    a = _team(rng, fids, item_pool, carry, ablate)
    b = _team(rng, fids, item_pool, None, ablate)
    comp_a, comp_b = [x[0] for x in a], [x[0] for x in b]
    battle = combat.Battle(comp_a, comp_b, random.Random(seed), layout='back', ruleset='arena_v3',
                           stat_mode='budget_v1', arena_teams=[[], []], arena_terrain=terrain,
                           positions_a=_positions(comp_a, 0, terrain), positions_b=_positions(comp_b, 1, terrain))
    sides = [_features(a, battle, 0), _features(b, battle, 1)]
    result = battle.run()
    winner = result['winner']
    reactions = [{row['id'] for row in battle.fx.ledger.view(t) if row['source'] == 'reaction' and row['triggers']}
                 for t in (0, 1)]
    fired = [{row['id'] for row in battle.fx.ledger.view(t) if row['id'].startswith('sig:')
              and any(row[k] for k in ('triggers', 'damage', 'heal', 'shield', 'energy', 'estimated', 'prevented'))}
             for t in (0, 1)]
    out = {'seed': seed, 'winner': winner, 'terrain': terrain, 'sides': []}
    for side, (feats, units) in enumerate(sides):
        feats = set(feats) | {'reaction:' + r for r in reactions[side]}
        team = (a, b)[side]
        unit_rows = []
        for (entry, final) in team:
            piece, item = entry if isinstance(entry, tuple) else (entry, None)
            unit_rows.append({'final': final, 'star': piece.star,
                              'sig': not getattr(piece, 'kw_sig_off', False),
                              'fired': f'sig:{final}' in fired[side],
                              'picks': [kw.option_by_id(k)['impl'] for k in piece.skill_mods],
                              'slots': [kw.option_by_id(k)['slot'] for k in piece.skill_mods], 'item': item})
            feats.add(f'fam:{final}')
        out['sides'].append({'feats': sorted(feats), 'archetype': _archetype(battle.kw_axes[side]),
                             'units': unit_rows,
                             'win': 1. if winner == side else .5 if winner is None else 0.})
    if carry is not None:
        piece, item = (comp_a[0] if isinstance(comp_a[0], tuple) else (comp_a[0], None))
        picks = [kw.option_by_id(k)['impl'] for k in piece.skill_mods]
        item_axis = '-'
        if item:
            keys = kw.ITEM_KEYWORDS.get(item, ())
            item_axis = kw.KEYWORDS[keys[0][0]]['axis'] if keys else '-'
        out['carry'] = {'picks': picks, 'item': item, 'item_axis': item_axis,
                        'archetype': out['sides'][0]['archetype'], 'win': out['sides'][0]['win']}
    return out


def run(battles, workers, seed0=1, carry=None, ablate=False):
    jobs = [(seed0 + i, carry, ablate) for i in range(battles)]
    if workers <= 1:
        return [play(j) for j in jobs]
    with Pool(workers) as pool:
        return pool.map(play, jobs, chunksize=max(1, battles // (workers * 8)))


def feature_table(rows, min_n=150):
    """Win-rate gap: P(win | side has f) - P(win | side lacks f), with a 95% interval."""
    have, total = defaultdict(list), []
    for row in rows:
        for side in row['sides']:
            total.append(side['win'])
            for f in side['feats']:
                have[f].append(side['win'])
    mean_all, n_all = statistics.mean(total), len(total)
    table = []
    for f, wins in have.items():
        n = len(wins)
        if n < min_n or n == n_all:
            continue
        p1 = statistics.mean(wins)
        p0 = (mean_all * n_all - p1 * n) / (n_all - n)
        se = math.sqrt(max(p1 * (1 - p1), .01) / n + max(p0 * (1 - p0), .01) / (n_all - n))
        table.append({'feature': f, 'n': n, 'win': round(p1, 3), 'gap': round(p1 - p0, 3), 'ci95': round(1.96 * se, 3)})
    table.sort(key=lambda r: -r['gap'])
    return table


def pick_table(rows, min_n=60):
    """Within-family pick value: picks are uniform among three, so comparing the
    sides that took option X with all sides holding the same family at the same
    star isolates the pick from the family's own strength."""
    by_slot = defaultdict(list)        # (final, star_level, slot) -> [(impl, win)]
    for row in rows:
        for side in row['sides']:
            for u in side['units']:
                for level, (impl, slot) in enumerate(zip(u['picks'], u['slots'])):
                    by_slot[(u['final'], level + 2)].append((impl, slot, side['win']))
    gaps = defaultdict(list)
    slot_gaps = defaultdict(list)
    for key, entries in by_slot.items():
        base = statistics.mean(w for _, _, w in entries)
        per = defaultdict(list)
        for impl, slot, w in entries:
            per[(impl, slot)].append(w)
        for (impl, slot), ws in per.items():
            gap = statistics.mean(ws) - base
            gaps[impl].append((gap, len(ws)))
            slot_gaps[slot].append((gap, len(ws)))
    def fold(table):
        out = []
        for k, rows_ in table.items():
            n = sum(c for _, c in rows_)
            if n < min_n:
                continue
            out.append({'id': k, 'n': n, 'gap': round(sum(g * c for g, c in rows_) / n, 3),
                        'ci95': round(1.96 * .5 / math.sqrt(n), 3)})
        return sorted(out, key=lambda r: -r['gap'])
    return {'impl': fold(gaps), 'slot': fold(slot_gaps)}


def signature_table(rows):
    """Per route: win with its signature on vs off (ablation run) and how often it fires."""
    on, off, fired = defaultdict(list), defaultdict(list), defaultdict(list)
    for row in rows:
        for side in row['sides']:
            for u in side['units']:
                if u['sig']:
                    on[u['final']].append(side['win'])
                    fired[u['final']].append(1. if u['fired'] else 0.)
                else:
                    off[u['final']].append(side['win'])
    out = []
    for final in sorted(set(on) | set(off)):
        a, b = on.get(final, []), off.get(final, [])
        if len(a) < 30 or len(b) < 30:
            continue
        se = math.sqrt(.25 / len(a) + .25 / len(b))
        out.append({'final': final, 'n': len(a) + len(b), 'win_on': round(statistics.mean(a), 3),
                    'win_off': round(statistics.mean(b), 3), 'gap': round(statistics.mean(a) - statistics.mean(b), 3),
                    'ci95': round(1.96 * se, 3), 'fire_rate': round(statistics.mean(fired[final]), 3)})
    return sorted(out, key=lambda r: -r['gap'])


def partner_table(rows, min_pair=250, top=3):
    """Best partners and items per route from co-occurrence on the same side.

    synergy(F, G) = win(F with G) - win(F) - win(G) + overall: positive means the
    pair wins more together than their separate strengths predict."""
    single, pair, item = defaultdict(list), defaultdict(list), defaultdict(list)
    total = []
    for row in rows:
        for side in row['sides']:
            finals = sorted({u['final'] for u in side['units']})
            total.append(side['win'])
            for f in finals:
                single[f].append(side['win'])
            for i, f in enumerate(finals):
                for g in finals[i + 1:]:
                    pair[(f, g)].append(side['win'])
            for u in side['units']:
                if u['item']:
                    item[(u['final'], u['item'])].append(side['win'])
    base = statistics.mean(total)
    win = {f: statistics.mean(v) for f, v in single.items()}
    out = defaultdict(lambda: {'partners': [], 'items': []})
    for (f, g), ws in pair.items():
        if len(ws) < min_pair:
            continue
        syn = statistics.mean(ws) - win[f] - win[g] + base
        for a, b in ((f, g), (g, f)):
            out[a]['partners'].append({'final': b, 'n': len(ws), 'synergy': round(syn, 3)})
    for (f, key), ws in item.items():
        if len(ws) < min_pair // 3:
            continue
        out[f]['items'].append({'item': key, 'n': len(ws), 'gain': round(statistics.mean(ws) - win[f], 3)})
    result = {}
    for f, row in out.items():
        result[f] = {'win': round(win[f], 3),
                     'partners': sorted(row['partners'], key=lambda r: -r['synergy'])[:top],
                     'items': sorted(row['items'], key=lambda r: -r['gain'])[:top]}
    return result


def carry_table(rows, min_n=40):
    groups = {'picks': defaultdict(list), 'pick2': defaultdict(list), 'pick3': defaultdict(list),
              'item_axis': defaultdict(list), 'archetype': defaultdict(list), 'build': defaultdict(list)}
    for row in rows:
        c = row['carry']
        p2, p3 = (c['picks'] + ['-', '-'])[:2]
        groups['pick2'][p2].append(c['win'])
        groups['pick3'][p3].append(c['win'])
        groups['picks'][f'{p2} → {p3}'].append(c['win'])
        groups['item_axis'][c['item_axis']].append(c['win'])
        groups['archetype'][c['archetype']].append(c['win'])
        groups['build'][f"{p3} | {c['item_axis']} | {c['archetype']}"].append(c['win'])
    out = {'n': len(rows), 'win': round(statistics.mean(r['carry']['win'] for r in rows), 3)}
    for key, table in groups.items():
        out[key] = sorted(({'id': k, 'n': len(v), 'win': round(statistics.mean(v), 3)}
                           for k, v in table.items() if len(v) >= min_n), key=lambda r: -r['win'])
    builds = out['build']
    if builds:
        best = builds[0]['win']
        out['viable_builds'] = [b for b in builds if b['win'] >= best - .08]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--battles', type=int, default=4000)
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--carry', type=int, help='family id fixed at 3★ on side A')
    ap.add_argument('--min-n', type=int, default=150)
    ap.add_argument('--json')
    ap.add_argument('--ablate', action='store_true', help='randomly switch signatures off; report on/off gaps')
    ap.add_argument('--builds', help='write per-route partner / item recommendations (JSON) to this path')
    args = ap.parse_args(argv)
    rows = run(args.battles, args.workers, args.seed, args.carry, args.ablate)
    if args.builds:
        report = partner_table(rows)
        Path(args.builds).write_text(json.dumps({str(k): v for k, v in sorted(report.items())},
                                                ensure_ascii=False, indent=1, sort_keys=True))
        print(f'wrote {len(report)} routes to {args.builds}')
        return
    if args.ablate:
        report = signature_table(rows)
        for r in report:
            print(f"sig {r['final']:<4} n={r['n']:<6} on={r['win_on']} off={r['win_off']} gap={r['gap']:+.3f} "
                  f"±{r['ci95']} fire={r['fire_rate']}")
        if args.json:
            Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=1))
        return
    if args.carry is not None:
        report = carry_table(rows, max(40, args.min_n // 2))
        print(json.dumps({k: v for k, v in report.items() if k in ('n', 'win')}, ensure_ascii=False))
        for key in ('pick2', 'pick3', 'item_axis', 'archetype', 'viable_builds'):
            print(f'== {key}')
            for r in report.get(key, [])[:10]:
                print(f"  {r['id']:<46} n={r['n']:<5} win={r['win']}")
    else:
        report = {'features': feature_table(rows, args.min_n), 'picks': pick_table(rows)}
        for r in report['features']:
            if not r['feature'].startswith('impl:'):
                print(f"{r['feature']:<34} n={r['n']:<6} win={r['win']:<6} gap={r['gap']:+.3f} ±{r['ci95']}")
        print('== 同家族内的升星选项（相对同家族同星级平均）')
        for r in report['picks']['slot']:
            print(f"slot:{r['id']:<28} n={r['n']:<6} gap={r['gap']:+.3f} ±{r['ci95']}")
        for r in report['picks']['impl']:
            print(f"pick:{r['id']:<28} n={r['n']:<6} gap={r['gap']:+.3f} ±{r['ci95']}")
    if args.json:
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
