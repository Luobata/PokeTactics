#!/usr/bin/env python3
"""arena_v3 meta report from depth_balance_probe output (docs/79).

    python3 tools/acceptance/keyword_meta_report.py probe.json [--json out.json]

Three views of the same bot games:
1. Axes: board share vs champion share and average placement per strongest axis.
2. Archetypes: the board's two strongest axes ("burn+tempo", ...): how many distinct
   team identities exist and how they place -> different Pokémon, different play.
3. Families: for each family fielded at 2★+, how many distinct builds it shows
   (star-up picks x item axis x team archetype) and how they place -> the same
   Pokémon played differently with different partners and items.

Placement: 1 = champion, 7 bots, so ~4 is average. Small cells are noisy.
"""
import argparse
import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / 'sim'))

import arena_keywords as kw  # noqa: E402


def name_of(final):
    from data import pokedex
    try:
        return pokedex().species_record(final).get('name_zh') or str(final)
    except Exception:
        return str(final)


def archetype(axes):
    ranked = sorted(kw.AXIS_ORDER, key=lambda a: (-axes.get(a, 0), kw.AXIS_ORDER.index(a)))
    return tuple(sorted(ranked[:2], key=kw.AXIS_ORDER.index))


def item_axis(items):
    axes = Counter()
    for item in items:
        base = item[:-5] if item.endswith('_plus') else item
        for key, _ in kw.ITEM_KEYWORDS.get(base, ()):
            axes[kw.KEYWORDS[key]['axis']] += 1
    return axes.most_common(1)[0][0] if axes else '-'


def effective_count(counter):
    total = sum(counter.values())
    if not total:
        return 0.
    return math.exp(-sum(n / total * math.log(n / total) for n in counter.values()))


def rows_of(games):
    for game in games:
        for bot in game['bots']:
            if bot.get('rank') and bot.get('axes'):
                yield game, bot


def report(games, min_family=12):
    out = {'games': len(games)}
    bots = list(rows_of(games))
    champions = [min((b for g2, b in bots if g2 is g), key=lambda b: b['rank']) for g in games]
    # 1. axes
    axis = defaultdict(list)
    champ = Counter()
    for _, b in bots:
        axis[b['top_axis']].append(b['rank'])
    for c in champions:
        champ[c['top_axis']] += 1
    out['axes'] = [{'axis': a, 'name': kw.AXES[a]['name'], 'boards': len(axis[a]),
                    'board_share': round(len(axis[a]) / len(bots), 3),
                    'champion_share': round(champ[a] / len(champions), 3),
                    'avg_rank': round(statistics.mean(axis[a]), 2) if axis[a] else None,
                    'top4': round(sum(r <= 4 for r in axis[a]) / len(axis[a]), 2) if axis[a] else None}
                   for a in kw.AXIS_ORDER]
    # 2. archetypes
    arch = defaultdict(list)
    for _, b in bots:
        arch[archetype(b['axes'])].append(b['rank'])
    champ_arch = Counter(archetype(c['axes']) for c in champions)
    out['archetypes'] = sorted(({'archetype': '+'.join(kw.AXES[a]['name'] for a in k), 'n': len(v),
                                 'avg_rank': round(statistics.mean(v), 2), 'champions': champ_arch[k]}
                                for k, v in arch.items()), key=lambda r: (-r['n'], r['avg_rank']))
    out['archetype_effective'] = round(effective_count(Counter({k: len(v) for k, v in arch.items()})), 2)
    out['champion_archetype_effective'] = round(effective_count(champ_arch), 2)
    # 3. families
    fam = defaultdict(list)
    for _, b in bots:
        team = archetype(b['axes'])
        for u in b.get('units', ()):
            if u.get('final') is None or u['star'] < 2:
                continue
            build = (tuple(u['picks']), item_axis(u['items']))
            fam[u['final']].append({'rank': b['rank'], 'build': build, 'team': team, 'picks': tuple(u['picks'])})
    families = []
    for final, rows in fam.items():
        if len(rows) < min_family:
            continue
        builds = Counter(r['build'] for r in rows)
        teams = Counter(r['team'] for r in rows)
        winning = [r for r in rows if r['rank'] <= 2]
        win_builds = Counter(r['build'] for r in winning)
        win_teams = Counter(r['team'] for r in winning)
        by_build = defaultdict(list)
        for r in rows:
            by_build[r['build']].append(r['rank'])
        best = sorted(((statistics.mean(v), len(v), k) for k, v in by_build.items() if len(v) >= 3))
        families.append({
            'final': final, 'name': name_of(final), 'main_sub': list(kw.FAMILY_AXES[final]), 'n': len(rows),
            'avg_rank': round(statistics.mean(r['rank'] for r in rows), 2),
            'builds_effective': round(effective_count(builds), 2),
            'teams_effective': round(effective_count(teams), 2),
            'winning_builds': len(win_builds), 'winning_teams': len(win_teams),
            'top_builds': [{'picks': list(k[0]), 'item_axis': k[1], 'n': n, 'avg_rank': round(m, 2)}
                           for m, n, k in best[:4]],
        })
    families.sort(key=lambda r: -r['n'])
    out['families'] = families
    out['family_summary'] = {
        'families': len(families),
        'median_builds_effective': round(statistics.median(f['builds_effective'] for f in families), 2) if families else 0,
        'median_teams_effective': round(statistics.median(f['teams_effective'] for f in families), 2) if families else 0,
        'with_two_plus_winning_teams': sum(f['winning_teams'] >= 2 for f in families)}
    return out


def print_report(r):
    print(f"games {r['games']}")
    print('轴      阵容占比  冠军占比  平均名次  前四率')
    for a in r['axes']:
        print(f"{a['name']:<4} {a['board_share']:>8.0%} {a['champion_share']:>8.0%} {a['avg_rank']!s:>8} {a['top4']!s:>7}")
    print(f"原型（场上最强两轴）有效数 {r['archetype_effective']}，冠军原型有效数 {r['champion_archetype_effective']}")
    for a in r['archetypes'][:12]:
        print(f"  {a['archetype']:<8} n={a['n']:<4} avg={a['avg_rank']:<5} 冠军={a['champions']}")
    s = r['family_summary']
    print(f"家族（2★+ 出场 ≥ 阈值）{s['families']} 个：构筑有效数中位 {s['median_builds_effective']}，"
          f"队伍原型有效数中位 {s['median_teams_effective']}，在 ≥2 种原型里拿过前二的 {s['with_two_plus_winning_teams']} 个")
    for f in r['families'][:15]:
        print(f"  {f['name']:<5} n={f['n']:<4} avg={f['avg_rank']:<5} 构筑≈{f['builds_effective']:<5} 原型≈{f['teams_effective']:<5} "
              f"前二原型 {f['winning_teams']}  " + ' | '.join(f"{'+'.join(b['picks']) or '-'}/{b['item_axis']} {b['avg_rank']}({b['n']})" for b in f['top_builds'][:2]))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('probe', nargs='+')
    ap.add_argument('--json')
    ap.add_argument('--min-family', type=int, default=12)
    args = ap.parse_args(argv)
    games = []
    for path in args.probe:
        games.extend(json.loads(Path(path).read_text())['games'])
    r = report(games, args.min_family)
    print_report(r)
    if args.json:
        Path(args.json).write_text(json.dumps(r, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
