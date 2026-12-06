#!/usr/bin/env python3
"""Formation round-robin and adaptive-bot regression lab for arena_v4 (docs/88).

Measures:
  1. Fixed player formations (especially 'clump' and 'corner') vs OLD bot
     (always center) and vs NEW adaptive bot (opponent-aware formation library).
  2. Round-robin win rates among the 5 bot library templates plus adaptive.

Every seed runs paired, side-swapped battles so composition luck cancels out.

    python3 sim/formation_lab.py --seeds 400 --workers 12
"""
import argparse
import collections
import json
import math
import random
import statistics
import sys
from multiprocessing import Pool
from pathlib import Path

SIM = Path(__file__).resolve().parent
if str(SIM) not in sys.path:
    sys.path.insert(0, str(SIM))

CENTER = (2, 3, 1, 4, 0, 5)
PLAYER_SHAPES = {
    'clump': [(r, c) for r in (0, 1, 2) for c in (2, 3)],
    'corner': [(2, 0), (2, 1), (1, 0), (1, 1), (2, 2), (0, 0)],
    'spread': [(0, 0), (0, 2), (0, 4), (1, 1), (1, 3), (1, 5)],
    'back_row': [(2, c) for c in range(6)],
    'front_row': [(0, c) for c in range(6)],
    'split_rows': [(0, 1), (0, 2), (0, 3), (2, 1), (2, 2), (2, 3)],
}
TERRAINS = ('plain', 'highland', 'mana_spring', 'brambles', 'sanctum', 'swamp', 'embers')


def _frontness(piece):
    from profiles import effective_range
    role = getattr(piece, 'role_key', 'attack')
    ranged = effective_range(piece) > 1
    if role == 'defense':
        return 0 if not ranged else 2
    if role == 'attack':
        return 1 if not ranged else 3
    return 4


def place_player(comp, team, shape):
    pieces = [c[0] if isinstance(c, tuple) else c for c in comp]
    cells = sorted(PLAYER_SHAPES[shape], key=lambda rc: (rc[0], CENTER.index(rc[1])))
    order = sorted(range(len(pieces)), key=lambda i: (_frontness(pieces[i]), i))
    pos = [None] * len(pieces)
    for i, (r, c) in zip(order, cells):
        pos[i] = (c, r + 3) if team == 0 else (5 - c, 2 - r)
    return pos


def _run_seed_vs_bot(args):
    seed, terrain_mode = args
    import arena_depth
    import combat
    import keyword_lab as kl
    kl.RULESET = 'arena_v4'

    fids, item_pool = kl._pools()
    rng = random.Random(seed * 7919 + 13)
    comp_a = [x[0] for x in kl._team(rng, fids, item_pool)]
    comp_b = [x[0] for x in kl._team(rng, fids, item_pool)]
    terrain = 'plain' if terrain_mode == 'plain' else TERRAINS[seed % len(TERRAINS)]

    choice_b = arena_depth.choose_formation(comp_b, opponent=comp_a, terrain=terrain, ruleset='arena_v4')
    choice_a = arena_depth.choose_formation(comp_a, opponent=comp_b, terrain=terrain, ruleset='arena_v4')
    rows = {'terrain': terrain, 'bot_choices': [choice_b, choice_a], 'old': {}, 'new': {}}
    for shape in PLAYER_SHAPES:
        for mode in ('old', 'new'):
            wins = []
            # 4 paired battles per seed: swap BOTH composition ownership and board side
            # so composition strength and first-mover tie-breaks cancel completely.
            for comp_idx, (c_pl, c_bt, fkey) in enumerate((
                (comp_a, comp_b, 'center' if mode == 'old' else choice_b),
                (comp_b, comp_a, 'center' if mode == 'old' else choice_a),
            )):
                for swap_side in (False, True):
                    b_seed = seed * 31 + comp_idx * 7 + (1 if swap_side else 0)
                    if not swap_side:
                        pa = place_player(c_pl, 0, shape)
                        pb = arena_depth.formation(c_bt, 1, terrain, formation_key=fkey, side_hint=seed)
                        b = combat.Battle(c_pl, c_bt, random.Random(b_seed),
                                          layout='back', ruleset='arena_v4', stat_mode='budget_v1',
                                          arena_teams=[[], []], arena_terrain=terrain,
                                          positions_a=pa, positions_b=pb)
                        w = b.run()['winner']
                        wins.append(1. if w == 0 else .5 if w is None else 0.)
                    else:
                        pa = arena_depth.formation(c_bt, 0, terrain, formation_key=fkey, side_hint=seed)
                        pb = place_player(c_pl, 1, shape)
                        b = combat.Battle(c_bt, c_pl, random.Random(b_seed),
                                          layout='back', ruleset='arena_v4', stat_mode='budget_v1',
                                          arena_teams=[[], []], arena_terrain=terrain,
                                          positions_a=pa, positions_b=pb)
                        w = b.run()['winner']
                        wins.append(1. if w == 1 else .5 if w is None else 0.)
            rows[mode][shape] = statistics.mean(wins)
    return rows


def _run_seed_bot_vs_bot(args):
    seed, terrain_mode = args
    import arena_depth
    import combat
    import keyword_lab as kl
    kl.RULESET = 'arena_v4'

    fids, item_pool = kl._pools()
    rng = random.Random(seed * 104729 + 7)
    comp_a = [x[0] for x in kl._team(rng, fids, item_pool)]
    comp_b = [x[0] for x in kl._team(rng, fids, item_pool)]
    terrain = 'plain' if terrain_mode == 'plain' else TERRAINS[seed % len(TERRAINS)]

    # 4 paired battles: swap both composition ownership and side (adaptive vs static center).
    wins_new = []
    choices = []
    for comp_idx, (c_new, c_old) in enumerate(((comp_a, comp_b), (comp_b, comp_a))):
        fkey = arena_depth.choose_formation(c_new, opponent=c_old, terrain=terrain, ruleset='arena_v4')
        choices.append(fkey)
        for swap_side in (False, True):
            b_seed = seed * 17 + comp_idx * 5 + (1 if swap_side else 0)
            if not swap_side:
                pa = arena_depth.formation(c_new, 0, terrain, formation_key=fkey, side_hint=seed)
                pb = arena_depth.formation(c_old, 1, terrain, formation_key='center')
                w = combat.Battle(c_new, c_old, random.Random(b_seed),
                                  layout='back', ruleset='arena_v4', stat_mode='budget_v1',
                                  arena_teams=[[], []], arena_terrain=terrain,
                                  positions_a=pa, positions_b=pb).run()['winner']
                wins_new.append(1. if w == 0 else .5 if w is None else 0.)
            else:
                pa = arena_depth.formation(c_old, 0, terrain, formation_key='center')
                pb = arena_depth.formation(c_new, 1, terrain, formation_key=fkey, side_hint=seed)
                w = combat.Battle(c_old, c_new, random.Random(b_seed),
                                  layout='back', ruleset='arena_v4', stat_mode='budget_v1',
                                  arena_teams=[[], []], arena_terrain=terrain,
                                  positions_a=pa, positions_b=pb).run()['winner']
                wins_new.append(1. if w == 1 else .5 if w is None else 0.)
    return {'terrain': terrain, 'choices': choices, 'win': statistics.mean(wins_new)}


def summarize_vs_bot(rows):
    choices = collections.Counter(c for r in rows for c in r['bot_choices'])
    out = {'n_seeds': len(rows), 'bot_choices': dict(choices), 'shapes': {}}
    for shape in PLAYER_SHAPES:
        old_w = [r['old'][shape] for r in rows]
        new_w = [r['new'][shape] for r in rows]
        diffs = [n - o for o, n in zip(old_w, new_w)]
        ci_old = 1.96 * statistics.pstdev(old_w) / math.sqrt(len(old_w))
        ci_new = 1.96 * statistics.pstdev(new_w) / math.sqrt(len(new_w))
        ci_diff = 1.96 * statistics.pstdev(diffs) / math.sqrt(len(diffs))
        out['shapes'][shape] = {
            'vs_old': round(statistics.mean(old_w), 4),
            'vs_old_ci95': round(ci_old, 4),
            'vs_new': round(statistics.mean(new_w), 4),
            'vs_new_ci95': round(ci_new, 4),
            'delta': round(statistics.mean(diffs), 4),
            'delta_ci95': round(ci_diff, 4),
        }
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--seeds', type=int, default=400)
    ap.add_argument('--workers', type=int, default=12)
    ap.add_argument('--terrain', choices=('plain', 'all'), default='all')
    ap.add_argument('--json', dest='json_out', help='write summary JSON here')
    args = ap.parse_args(argv)

    jobs = [(1 + i, args.terrain) for i in range(args.seeds)]
    with Pool(args.workers) as pool:
        vs_rows = pool.map(_run_seed_vs_bot, jobs, chunksize=max(1, args.seeds // (args.workers * 4)))
        bvb_rows = pool.map(_run_seed_bot_vs_bot, jobs, chunksize=max(1, args.seeds // (args.workers * 4)))

    summary = summarize_vs_bot(vs_rows)
    bvb_vals = [r['win'] for r in bvb_rows]
    bvb_mean = statistics.mean(bvb_vals)
    bvb_ci = 1.96 * statistics.pstdev(bvb_vals) / math.sqrt(len(bvb_vals))
    by_terrain = collections.defaultdict(list)
    by_choice = collections.defaultdict(list)
    for r in bvb_rows:
        by_terrain[r['terrain']].append(r['win'])
        for c in set(r['choices']):
            by_choice[c].append(r['win'])
    summary['adaptive_vs_center_bot'] = {
        'win': round(bvb_mean, 4),
        'ci95': round(bvb_ci, 4),
        'by_terrain': {k: round(statistics.mean(v), 4) for k, v in sorted(by_terrain.items())},
        'by_choice': {k: round(statistics.mean(v), 4) for k, v in sorted(by_choice.items())},
    }

    print(f'=== 玩家固定站位 vs 旧机器人（永远中央） vs 新机器人（阵型库，terrain={args.terrain}, seeds={args.seeds}） ===')
    print(f'新机器人阵型分布: {summary["bot_choices"]}')
    print(f'新机器人（自适应）对旧机器人（中央方块）同阵容互换胜率: {bvb_mean:.3f} ±{bvb_ci:.3f}')
    print(f'  按地形: {summary["adaptive_vs_center_bot"]["by_terrain"]}')
    print(f'  按选阵: {summary["adaptive_vs_center_bot"]["by_choice"]}')
    print(f'{"玩家站位":<12} {"对旧机器人":>10} {"对新机器人":>10} {"变化 Δ":>10} {"±95%":>8}')
    for shape, row in summary['shapes'].items():
        print(f'{shape:<12} {row["vs_old"]:>9.3f} {row["vs_new"]:>10.3f} {row["delta"]:>+10.3f} {row["delta_ci95"]:>8.3f}')

    if args.json_out:
        Path(args.json_out).write_text(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
