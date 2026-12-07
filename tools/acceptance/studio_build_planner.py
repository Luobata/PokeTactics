#!/usr/bin/env python3
"""PokeTactics Gameplay & Build Studio Planner:
1. Build Feasibility (fixed-seed Monte Carlo reusing real sim/shop, sim/economy, sim/arena_families)
2. Staged Progression (Early / Mid / Final with low-cost transition units, per-stage synergy graph & priority cores)
3. Lightweight Strength Simulation vs real bot-built stage rosters (async multi-worker with live progress & replay hooks)

Read-only with respect to `sim/`; never mutates gameplay mechanics, numbers, or save state.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import random
import statistics
import subprocess
import sys
import threading
import time
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / 'sim', ROOT / 'tools' / 'acceptance', ROOT / 'tools' / 'mockups'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import studio_build_graph  # noqa: E402
import studio_build_pack  # noqa: E402
import studio_specs  # noqa: E402


class RuleValidationError(ValueError):
    """Structured team rule violation raised by unified legality validation (P0-5)."""

    def __init__(self, errors: list[str], codes: list[str] | None = None):
        self.errors = list(errors)
        self.codes = list(codes or [])
        super().__init__('；'.join(self.errors))

PYTHON_BIN = '/usr/bin/python3' if Path('/usr/bin/python3').exists() else sys.executable

STAGE_DEFS: dict[str, dict[str, Any]] = {
    'early': {
        'id': 'early',
        'label': '前期',
        'title': '前期过渡（第 5 轮 · Lv3）',
        'round_no': 5,
        'level': 3,
        'pop_cap': 5,
        'recommended_pop': 4,
        'max_cost': 2,
        'odds_hint': 'Lv3 · 1费 75% / 2费 25%',
        'default_star_by_cost': {1: 1, 2: 1},
    },
    'mid': {
        'id': 'mid',
        'label': '中期',
        'title': '中期成型（第 12 轮 · Lv5）',
        'round_no': 12,
        'level': 5,
        'pop_cap': 7,
        'recommended_pop': 5,
        'max_cost': 3,
        'odds_hint': 'Lv5 · 1费 50% / 2费 40% / 3费 10%',
        'default_star_by_cost': {1: 2, 2: 2, 3: 1},
    },
    'final': {
        'id': 'final',
        'label': '成型',
        'title': '最终成型（第 22 轮 · Lv6–7）',
        'round_no': 22,
        'level': 6,
        'pop_cap': 9,
        'recommended_pop': 6,
        'max_cost': 5,
        'odds_hint': 'Lv6–7 · 全费段解锁（含 4–5 费传说）',
        'default_star_by_cost': {1: 2, 2: 2, 3: 2, 4: 1, 5: 1},
    },
}
STAGE_ORDER = ('early', 'mid', 'final')

OPPONENT_ARCHETYPES: list[dict[str, str]] = [
    {
        'id': 'all',
        'label': '同阶段代表机器人（综合）',
        'subtitle': '均衡覆盖低费三星、单核运营、高费广度与激进节奏 4 类真实机器人阵容',
        'group': 'mixed',
        'groupLabel': '综合基准',
    },
    {
        'id': 'reroll',
        'label': '低费三星流机器人',
        'subtitle': '压级追 1 费三星核心（雷暴 / 钉墙 / 毒针 / 缠根 / 拳脚）',
        'group': 'archetype',
        'groupLabel': '代表性构筑流派',
    },
    {
        'id': 'carry',
        'label': '单核运营流机器人',
        'subtitle': '围绕 2–3 费主 C 升星建队（烈焰 / 冰河 / 梦魇 / 处刑 / 回响）',
        'group': 'archetype',
        'groupLabel': '代表性构筑流派',
    },
    {
        'id': 'wide',
        'label': '高费广度流机器人',
        'subtitle': '快升人口铺高费与传说卡（壁垒 / 龙族）',
        'group': 'archetype',
        'groupLabel': '代表性构筑流派',
    },
    {
        'id': 'aggressive',
        'label': '激进节奏型机器人',
        'subtitle': '梭哈 / 跟牌人格，前中期积极刷新升星压血',
        'group': 'archetype',
        'groupLabel': '代表性构筑流派',
    },
]

SIM_TERRAINS = ('plain', 'highland', 'mana_spring', 'brambles', 'sanctum', 'swamp', 'embers')

TERRAIN_ZH: dict[str, str] = {
    'plain': '平原',
    'highland': '高地',
    'highland_exposed': '高地·破绽',
    'mana_spring': '灵泉',
    'brambles': '荆棘',
    'brambles_reflect': '荆棘·反伤',
    'sanctum': '圣殿',
    'swamp': '沼泽',
    'swamp_frost': '沼泽·寒霜',
    'embers': '余烬',
    'embers_burn': '余烬·灼烧',
}

ENGINE_LEDGER_LABELS: dict[str, str] = {
    'wall_pinned': '岩墙·贴墙增伤',
    'wall_place': '岩墙·立墙封路',
    'wall_collision': '岩墙·撞墙碰撞',
    'wall_crush': '岩墙·撞墙重击',
    'rain': '雨天引擎',
    'rain_make': '雨天·召唤降雨',
    'rain_shock': '雨天·感电叠层',
    'rain_cast': '雨天·召唤降雨',
    'rain_bonus': '雨天·水电联动',
    'sun': '晴天引擎',
    'sun_make': '晴天·召唤大晴天',
    'sun_burn': '晴天·灼烧叠层',
    'sun_cast': '晴天·召唤大晴天',
    'sun_bonus': '晴天·草火联动',
}

_BOT_POOL_CACHE: dict[str, list[dict[str, Any]]] | None = None
_BOT_POOL_LOCK = threading.Lock()

_JOBS: dict[str, dict[str, Any]] = {}
_JOBS_LOCK = threading.Lock()
_MAX_JOBS = 16
_MAX_WORKERS = min(3, max(2, (os.cpu_count() or 2) // 4 or 2))


# ------------------------------------------------------------------ Helpers
def _family_map() -> dict[int, int]:
    import arena_families as fam
    return {path[-1]: fid for fid, (_cost, paths) in fam.FAMILIES.items() for path in paths}


def _extract_star(entry: Any, *, is_rare: bool = False, default: int = 2) -> int:
    raw = None
    if isinstance(entry, dict):
        if entry.get('star') is not None:
            raw = entry.get('star')
        elif isinstance(entry.get('meta'), dict) and entry['meta'].get('star') is not None:
            raw = entry['meta'].get('star')
    if raw is None:
        return 1 if is_rare else default
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return 1 if is_rare else default
    return max(1, min(3, val))


def _parse_pack_entries(pack: Any) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """Extract normalized unit entries (including v2 route/technique/item/pos), loose techniques, loose items."""
    parsed = studio_build_pack.parse_build_pack(pack, default_star=2)
    return parsed['units'], parsed['loose_techs'], parsed['loose_items']


def _min_level_for_cost(cost: int) -> int:
    import shop as shop_mod
    for lv in sorted(shop_mod.ARENA_LEVEL_ODDS):
        odds = shop_mod.ARENA_LEVEL_ODDS[lv]
        if cost - 1 < len(odds) and odds[cost - 1] > 0:
            return lv
    return max(shop_mod.ARENA_LEVEL_ODDS)


def _best_level_for_cost(cost: int) -> int:
    import shop as shop_mod
    best_lv = 1
    best_odd = -1
    for lv, odds in sorted(shop_mod.ARENA_LEVEL_ODDS.items()):
        odd = odds[cost - 1] if cost - 1 < len(odds) else 0
        if odd > best_odd:
            best_odd = odd
            best_lv = lv
    return best_lv


def _single_slot_hit_prob(level: int, cost: int, families_in_tier: int, chased: bool = False) -> float:
    import shop as shop_mod
    odds = shop_mod.ARENA_LEVEL_ODDS[min(max(level, 1), max(shop_mod.ARENA_LEVEL_ODDS))]
    tier_prob = (odds[cost - 1] if cost - 1 < len(odds) else 0) / 100.0
    if tier_prob <= 0 or families_in_tier <= 0:
        return 0.0
    w = shop_mod.CHASE_WEIGHT if chased else 1
    denom = (families_in_tier - 1) + w
    return tier_prob * (w / max(1, denom))


def _recommend_stars(units: list[dict[str, Any]], core_ref: str | None = None) -> dict[str, int]:
    """Suggest a realistic, achievable target star allocation for a roster."""
    if not units:
        return {}
    # Identify primary carry/core (prefer non-rare core, else highest-priority non-rare unit)
    non_rare = [u for u in units if not u['rare']]
    low_cost = [u for u in non_rare if u['cost'] == 1]
    out: dict[str, int] = {}
    for u in units:
        out[u['ref']] = 1 if u['rare'] else 2

    if not non_rare:
        return out

    # Reroll shape: >=3 1-cost units -> two 1-cost 3★, rest 2★
    if len(low_cost) >= 3:
        ranked_low = sorted(low_cost, key=lambda u: (0 if u['ref'] == core_ref else 1, u['final']))
        for u in ranked_low[:2]:
            out[u['ref']] = 3
        return out

    # Carry shape: pick 1 main core (prefer 1–2 cost, or core_ref if cost <= 3) at 3★, others 2★
    core_unit = next((u for u in non_rare if u['ref'] == core_ref), None)
    if core_unit is None:
        core_unit = min(non_rare, key=lambda u: (u['cost'], u['final']))
    if core_unit['cost'] <= 2 or (core_unit['cost'] == 3 and len([u for u in non_rare if u['cost'] >= 3]) <= 2):
        out[core_unit['ref']] = 3
    return out


# ------------------------------------------------------------------ 1. Feasibility Monte Carlo
def estimate_feasibility(
    pack: dict[str, Any],
    *,
    trials: int = 96,
    seed: int = 2026,
    target_round: int = 20,
    max_sim_rounds: int = 45,
) -> dict[str, Any]:
    """Fixed-seed Monte Carlo estimating build completion round, gold cost, probabilities & bottlenecks.

    Directly reuses `sim/economy.py`, `sim/shop.py` (`SharedPool`, `Shop`, `draw_slot`,
    `ARENA_LEVEL_ODDS`, `CHASE_WEIGHT`), `sim/arena_families.py` (`POOL_BY_COST`, `FAMILIES`,
    `RARE`, `build_templates`, `pool_caps`), and `sim/arena_session.py` (`CHASE_LIMIT`).
    """
    import arena_families as fam
    import arena_session
    import economy
    import shop as shop_mod

    t0 = time.perf_counter()
    trials = max(20, min(200, int(trials)))
    target_round = max(4, min(35, int(target_round)))

    rule_check = studio_build_pack.validate_build_rules(pack, allow_empty=True, check_star_pool=True)
    parsed_pack = rule_check['parsed']
    units = parsed_pack['units']
    if not units and rule_check['ok']:
        return {
            'ok': True,
            'empty': True,
            'rule_valid': True,
            'rule_errors': [],
            'grade': 'easy',
            'grade_label': '尚未添加角色',
            'is_unrealistic': False,
            'summary': '请先在构筑组合板添加角色并设定目标星级。',
            'units': [],
            'bottlenecks': [],
            'warnings': [],
            'hard_issues': [],
            'prob_by_round': {},
            'recommended_stars': {},
        }

    # Graph core hint for star recommendation
    try:
        graph = studio_build_graph.analyze_build_graph(pack)
        core_ref = (graph.get('diagnostics', {}).get('core') or {}).get('piece', {}).get('ref')
    except Exception:  # noqa: BLE001
        core_ref = None
    recommended_stars = _recommend_stars(units, core_ref=core_ref)

    # Unified hard rule validation (P0-5: legendaries, rare star, pop cap, duplicates, shared pool)
    hard_issues: list[str] = list(rule_check['errors'])
    rare_units = [u for u in units if u['rare']]

    # Family demand accounting (handles shared families like Eevee / Tyrogue!)
    family_need: dict[int, int] = defaultdict(int)
    family_units: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for u in units:
        copies = 3 ** (u['star'] - 1)
        u['copies_needed'] = copies
        u['pool_total'] = fam.POOL_BY_COST.get(u['cost'], 18)
        family_need[u['family_id']] += copies
        family_units[u['family_id']].append(u)

    templates = fam.build_templates('families_v2')
    base_caps = fam.pool_caps('families_v2')
    families_by_cost: dict[int, int] = defaultdict(int)
    for fid, (c, _) in fam.FAMILIES.items():
        families_by_cost[c] += 1

    pop_needed_lv = next(
        (lv for lv in sorted(economy.LEVEL_POP) if economy.LEVEL_POP[lv] >= len(units)),
        economy.MAX_LEVEL,
    )
    max_unit_cost = max((u['cost'] for u in units), default=1)
    min_required_level = max(pop_needed_lv, _min_level_for_cost(max_unit_cost))
    raw_card_gold = sum(u['cost'] * u['copies_needed'] for u in units)
    total_copies = sum(u['copies_needed'] for u in units)

    # Structural warnings (independent of Monte Carlo)
    warnings: list[str] = []
    three_star_units = [u for u in units if u['star'] == 3]
    has_1c_3star = any(u['cost'] == 1 and u['star'] == 3 for u in units)
    has_3c_3star = any(u['cost'] == 3 and u['star'] == 3 for u in units)
    has_high_cost = any(u['cost'] >= 4 for u in units)
    if has_1c_3star and (has_3c_3star or has_high_cost):
        warnings.append('卡级冲突：1 费追 3★ 希望压在 Lv3–4 刷新，而 3 费 3★ / 传说卡需要速升 Lv6–7，节奏互相拖累')
    if len(three_star_units) >= 4:
        warnings.append(f'经济与备战过载：同时追 {len(three_star_units)} 只 3★（共 {total_copies} 张、仅购卡就需 {raw_card_gold} 金币），单局经济与 8 格备战席极难同时承载')
    elif len(three_star_units) == 3:
        warnings.append(f'追星负担偏重：同时追 3 只 3★（共 {total_copies} 张、购卡 {raw_card_gold} 金币），需要顺风连胜或较晚轮次才能凑齐')
    for fid, f_us in family_units.items():
        if len(f_us) >= 2:
            names = '、'.join(u['name'] for u in f_us)
            cap = fam.POOL_BY_COST.get(fam.FAMILIES[fid][0], 18)
            warnings.append(f'同家族争池：{names} 共享同一进化家族卡池（共需 {family_need[fid]}/{cap} 张）')

    # If rule-impossible, skip Monte Carlo and immediately report impossible red verdict
    if hard_issues:
        bottlenecks = []
        for u in sorted(units, key=lambda x: (-x['star'], -x['cost'], x['final'])):
            reasons = []
            if u['rare'] and (u.get('raw_star') or 1) > 1:
                reasons.append('传说单位规则限制最高 1★')
            if u['rare'] and len(rare_units) > 1:
                reasons.append('每队限 1 只传说单位')
            if family_need[u['family_id']] > u['pool_total']:
                reasons.append(f'同家族共需 {family_need[u["family_id"]]} 张，超出卡池总量 {u["pool_total"]} 张')
            bottlenecks.append({
                'ref': u['ref'],
                'name': u['name'],
                'sprite': u['sprite'],
                'cost': u['cost'],
                'target_star': u['star'],
                'copies_needed': u['copies_needed'],
                'pool_total': u['pool_total'],
                'median_round': None,
                'last_to_finish_pct': 100.0 if reasons else 0.0,
                'best_level': _best_level_for_cost(u['cost']),
                'min_level': _min_level_for_cost(u['cost']),
                'single_slot_prob_pct': round(_single_slot_hit_prob(_best_level_for_cost(u['cost']), u['cost'], families_by_cost[u['cost']], not u['rare']) * 100, 2),
                'severity': 'high' if reasons else 'low',
                'reason': '；'.join(reasons) if reasons else '受其他规则冲突阻断',
            })
        return {
            'ok': True,
            'empty': False,
            'rule_valid': False,
            'rule_errors': hard_issues,
            'error': '；'.join(hard_issues),
            'trials': 0,
            'seed': seed,
            'grade': 'unrealistic',
            'grade_label': '规则不可达',
            'is_unrealistic': True,
            'median_round': None,
            'p25_round': None,
            'p75_round': None,
            'median_gold': None,
            'raw_card_gold': raw_card_gold,
            'median_rolls': None,
            'median_xp_gold': None,
            'total_copies': total_copies,
            'min_required_level': min_required_level,
            'target_round': target_round,
            'prob_by_target_round': 0.0,
            'prob_by_round': {str(r): 0.0 for r in (10, 12, 15, 18, 20, 24, 28, 30)},
            'completion_rate_r24': 0.0,
            'completion_rate_r30': 0.0,
            'hard_issues': hard_issues,
            'warnings': warnings,
            'bottlenecks': bottlenecks,
            'recommended_stars': recommended_stars,
            'summary': hard_issues[0],
            'assumptions': '基于 sim/shop.py、sim/economy.py 与 sim/arena_families.py 真实规则校验。',
            'elapsed_ms': round((time.perf_counter() - t0) * 1000.0, 2),
        }

    # Pre-compute cumulative copy thresholds per unit within its family (cheaper/lower-star fills first)
    unit_thresholds: dict[str, tuple[int, int]] = {}
    for fid, f_us in family_units.items():
        cum = 0
        for u in sorted(f_us, key=lambda x: (x['star'], x['final'])):
            cum += u['copies_needed']
            unit_thresholds[u['ref']] = (fid, cum)

    # Monte Carlo trials using real SharedPool + Shop + economy
    finish_rounds: list[int | None] = []
    finish_golds: list[int] = []
    finish_rolls: list[int] = []
    finish_xp_golds: list[int] = []
    unit_finish_rounds: dict[str, list[int | None]] = {u['ref']: [] for u in units}
    last_bottleneck_counts: dict[str, int] = {u['ref']: 0 for u in units}

    # Realistic 7-bot average level & held copies curve per round (measured from real arena_v4 bot lobbies)
    def _bot_target_level(r: int) -> int:
        if r <= 3:
            return 2
        if r <= 6:
            return 3
        if r <= 10:
            return 4
        if r <= 15:
            return 5
        if r <= 21:
            return 6
        return 7

    for trial in range(trials):
        rng = random.Random(seed + trial * 7919)
        pool = shop_mod.SharedPool(templates)
        pool.arena = True
        pool.family_version = 'families_v2'
        pool.remaining = dict(base_caps)

        shop = shop_mod.Shop(pool, templates)
        shop.slot_count = 5

        gold = economy.START_GOLD
        level = 1
        xp = 0
        gold_spent = 0
        xp_spent = 0
        rolls_done = 0

        held: dict[int, int] = {fid: 0 for fid in family_need}
        u_done: dict[str, int | None] = {u['ref']: None for u in units}
        bot_holdings: list[int] = []  # cards currently held by the other 7 seats in the shared pool

        # Round 0 opening shop
        shop.roll(rng, level)

        completed_round: int | None = None

        for r in range(1, max_sim_rounds + 1):
            # 1. Realistic 7-bot shared pool activity via real draw_slot
            #    (7 bots gradually occupy ~14 cards in R1 up to ~84 cards by R18, cycling lower-cost discards)
            bot_lv = _bot_target_level(r)
            target_bot_cards = min(84, 14 + r * 4)
            # Small churn: bots sell ~5 older cards and draw new ones at current level
            churn = min(len(bot_holdings), 5 if r >= 4 else 2)
            for _ in range(churn):
                idx = rng.randrange(len(bot_holdings))
                old_fid = bot_holdings.pop(idx)
                pool.put(old_fid)
            while len(bot_holdings) < target_bot_cards:
                drawn = shop_mod.draw_slot(rng, bot_lv, pool, templates)
                if drawn is None:
                    break
                bot_holdings.append(drawn)

            # 2. Real round income + free XP (sim/economy.py)
            gold += economy.round_income(gold, 0)
            level, xp = economy.gain_round_xp(level, xp)

            # 3. Update chase targets (追星: up to 2 unfinished non-rare families)
            unfinished_fids = [
                fid for fid, need in family_need.items()
                if held[fid] < need and fid not in fam.RARE
            ]
            unfinished_fids.sort(
                key=lambda fid: (
                    -(family_need[fid] - held[fid]),
                    -fam.FAMILIES[fid][0],
                    fid,
                )
            )
            shop.chase = frozenset(unfinished_fids[:arena_session.CHASE_LIMIT])

            # 4. Optimal cost-staged leveling plan for this target build
            unfinished_costs = [fam.FAMILIES[fid][0] for fid, need in family_need.items() if held[fid] < need]
            rem_copies_total = sum(max(0, need - held[fid]) for fid, need in family_need.items())
            need_1c_reroll = any(
                fam.FAMILIES[fid][0] == 1 and (family_need[fid] - held[fid]) >= 3
                for fid in family_need
            )
            need_2c_reroll = any(
                fam.FAMILIES[fid][0] == 2 and (family_need[fid] - held[fid]) >= 3
                for fid in family_need
            )

            if not unfinished_costs:
                desired_lv = pop_needed_lv
            elif need_1c_reroll and r < 16:
                desired_lv = min(4, max(3, level))
            elif need_2c_reroll and r < 22:
                desired_lv = max(5, min(6, pop_needed_lv))
            else:
                max_rem_cost = max(unfinished_costs)
                min_rem_lv = _min_level_for_cost(max_rem_cost)
                best_rem_lv = _best_level_for_cost(max_rem_cost)
                desired_lv = max(pop_needed_lv, min_rem_lv, best_rem_lv if max_rem_cost >= 3 else min_rem_lv)
                if r < 14 and desired_lv == 7 and max_rem_cost <= 3:
                    desired_lv = 6

            # Interest reserve floor: bank interest early, spend aggressively once rolling or late
            if r <= 3:
                interest_floor = 0
            elif r <= 12 and rem_copies_total > 4:
                interest_floor = 30
            elif r <= 19 and rem_copies_total > 3:
                interest_floor = 20
            else:
                interest_floor = 0

            # Buy XP toward desired_lv using real economy.buy_xp
            xp_buys = 0
            while level < desired_lv and xp_buys < 6:
                xp_floor = interest_floor if r < 20 else 0
                if gold - economy.XP_BUY_COST < xp_floor and level >= 3:
                    break
                new_lv, new_xp, new_gold, ok = economy.buy_xp(level, xp, gold)
                if not ok:
                    break
                level, xp, gold = new_lv, new_xp, new_gold
                gold_spent += economy.XP_BUY_COST
                xp_spent += economy.XP_BUY_COST
                xp_buys += 1

            # 5. Free round roll via real Shop.roll
            shop.roll(rng, level)

            # 6. Buy + Refresh loop using real Shop.buy & economy.REFRESH_COST
            def _buy_matching_slots() -> bool:
                nonlocal gold, gold_spent
                bought_any = False
                for idx in range(len(shop.slots)):
                    sid = shop.slots[idx]
                    if sid is None or sid not in family_need:
                        continue
                    if held[sid] >= family_need[sid]:
                        continue
                    price = shop.price(idx)
                    if gold < price:
                        continue
                    shop.buy(idx)
                    gold -= price
                    gold_spent += price
                    held[sid] += 1
                    bought_any = True
                    # Record exact unit completion rounds
                    for u in family_units[sid]:
                        if u_done[u['ref']] is None:
                            _fid, thresh = unit_thresholds[u['ref']]
                            if held[sid] >= thresh:
                                u_done[u['ref']] = r
                return bought_any

            _buy_matching_slots()

            # Decide whether to spend excess gold rolling this round
            can_hit_needed = any(
                shop_mod.ARENA_LEVEL_ODDS[level][c - 1] > 0
                for c in unfinished_costs
            )
            max_rolls_this_round = 12
            rolls_this_round = 0
            while can_hit_needed and rolls_this_round < max_rolls_this_round:
                if all(held[fid] >= need for fid, need in family_need.items()):
                    break
                # Keep gold for leveling if still below desired level (except when holding for 1c/2c reroll)
                if level < desired_lv and r < 22:
                    break
                roll_floor = interest_floor if (r < 20 and rem_copies_total > 2) else 0
                # Reserve at least 3g to buy a found card after refreshing
                if gold - economy.REFRESH_COST < roll_floor + min(unfinished_costs, default=1):
                    break
                gold -= economy.REFRESH_COST
                gold_spent += economy.REFRESH_COST
                rolls_done += 1
                rolls_this_round += 1
                shop.roll(rng, level)
                _buy_matching_slots()
                # Refresh remaining copies check
                unfinished_costs = [fam.FAMILIES[fid][0] for fid, need in family_need.items() if held[fid] < need]
                rem_copies_total = sum(max(0, need - held[fid]) for fid, need in family_need.items())

            # Check if build is complete (all target copies AND enough population to field them)
            if all(held[fid] >= need for fid, need in family_need.items()) and economy.pop_of(level) >= len(units):
                completed_round = r
                break

        # Return remaining shop slots cleanly
        shop.return_all()

        finish_rounds.append(completed_round)
        if completed_round is not None:
            finish_golds.append(gold_spent)
            finish_rolls.append(rolls_done)
            finish_xp_golds.append(xp_spent)

        # Attribute final bottleneck(s) for this trial
        max_u_round = -1
        trial_laggards: list[str] = []
        for u in units:
            ur = u_done[u['ref']]
            unit_finish_rounds[u['ref']].append(ur)
            eff_r = (max_sim_rounds + 1) if ur is None else ur
            if eff_r > max_u_round:
                max_u_round = eff_r
                trial_laggards = [u['ref']]
            elif eff_r == max_u_round:
                trial_laggards.append(u['ref'])
        for ref in trial_laggards:
            last_bottleneck_counts[ref] += 1

    # Aggregate statistics
    checkpoints = (10, 12, 15, 18, 20, 24, 28, 30)
    prob_by_round = {
        str(cp): round(sum(1 for fr in finish_rounds if fr is not None and fr <= cp) / trials, 4)
        for cp in checkpoints
    }
    prob_target = round(sum(1 for fr in finish_rounds if fr is not None and fr <= target_round) / trials, 4)
    p24 = prob_by_round['24']
    p30 = prob_by_round['30']

    # Percentiles treating unfinished trials as > max_sim_rounds
    sortable_rounds = sorted((max_sim_rounds + 99) if fr is None else fr for fr in finish_rounds)
    p25_raw = sortable_rounds[int(trials * 0.25)]
    p50_raw = sortable_rounds[int(trials * 0.50)]
    p75_raw = sortable_rounds[min(trials - 1, int(trials * 0.75))]

    median_round = None if p50_raw > max_sim_rounds else int(p50_raw)
    p25_round = None if p25_raw > max_sim_rounds else int(p25_raw)
    p75_round = None if p75_raw > max_sim_rounds else int(p75_raw)

    median_gold = int(round(statistics.median(finish_golds))) if finish_golds else None
    median_rolls = int(round(statistics.median(finish_rolls))) if finish_rolls else None
    median_xp_gold = int(round(statistics.median(finish_xp_golds))) if finish_xp_golds else None

    # Grade determination
    if p30 < 0.30 or median_round is None or median_round > 28:
        grade = 'unrealistic'
        grade_label = '不现实 · 极难成型'
        is_unrealistic = True
    elif p24 >= 0.85 and median_round <= 16:
        grade = 'easy'
        grade_label = '轻松成型'
        is_unrealistic = False
    elif p24 >= 0.60 and median_round <= 22:
        grade = 'moderate'
        grade_label = '标准可控'
        is_unrealistic = False
    else:
        grade = 'hard'
        grade_label = '偏难 · 吃运营'
        is_unrealistic = False

    # Per-unit bottleneck analysis
    bottlenecks: list[dict[str, Any]] = []
    for u in units:
        u_rounds = unit_finish_rounds[u['ref']]
        u_sortable = sorted((max_sim_rounds + 99) if r is None else r for r in u_rounds)
        u_med_raw = u_sortable[int(trials * 0.50)]
        u_med = None if u_med_raw > max_sim_rounds else int(u_med_raw)
        u_done_r24 = round(sum(1 for r in u_rounds if r is not None and r <= 24) / trials, 4)
        last_pct = round(last_bottleneck_counts[u['ref']] / trials * 100.0, 1)
        best_lv = _best_level_for_cost(u['cost'])
        min_lv = _min_level_for_cost(u['cost'])
        slot_p = round(_single_slot_hit_prob(best_lv, u['cost'], families_by_cost[u['cost']], not u['rare']) * 100.0, 2)

        reasons: list[str] = []
        if u['rare']:
            reasons.append(f'{u["cost"]}费传说仅 Lv{min_lv}+ 可刷出（单格约 {slot_p:.2f}%，全池 {u["pool_total"]} 张）')
        elif u['star'] == 3:
            reasons.append(f'{u["cost"]}费追 3★ 需 {u["copies_needed"]} 张（全池 {u["pool_total"]} 张，Lv{best_lv} 追星单格约 {slot_p:.1f}%）')
            if u['cost'] >= 3:
                reasons.append('高费 3★ 需先升 Lv6–7 且易被多人分池')
        elif u['cost'] >= 3:
            reasons.append(f'{u["cost"]}费 {u["star"]}★ 需 Lv{min_lv}+ 解锁（Lv{best_lv} 单格约 {slot_p:.1f}%）')
        else:
            reasons.append(f'{u["cost"]}费 {u["star"]}★ 需 {u["copies_needed"]} 张（Lv{best_lv} 较易获取）')

        if len(family_units[u['family_id']]) >= 2:
            reasons.append(f'同家族共用 {u["pool_total"]} 张卡池')
        if last_pct >= 25.0:
            reasons.append(f'{last_pct:.0f}% 对局由它最后拖住成型')

        sev = 'high' if (u_med is None or u_med > 24 or last_pct >= 35.0) else ('mid' if (u_med > 16 or last_pct >= 15.0) else 'low')
        bottlenecks.append({
            'ref': u['ref'],
            'name': u['name'],
            'sprite': u['sprite'],
            'cost': u['cost'],
            'target_star': u['star'],
            'copies_needed': u['copies_needed'],
            'pool_total': u['pool_total'],
            'median_round': u_med,
            'done_rate_r24': u_done_r24,
            'last_to_finish_pct': last_pct,
            'best_level': best_lv,
            'min_level': min_lv,
            'single_slot_prob_pct': slot_p,
            'severity': sev,
            'reason': '；'.join(reasons),
        })

    bottlenecks.sort(key=lambda b: (-b['last_to_finish_pct'], -(b['median_round'] or 99), -b['cost'], b['ref']))
    top_b = bottlenecks[0] if bottlenecks else None

    if is_unrealistic:
        if median_round is None:
            summary = f'极难成型：30 轮内凑齐概率仅 {p30*100:.0f}%（过半对局超 45 轮仍未齐）；最大卡点为 {top_b["name"]}{top_b["target_star"]}★。'
        else:
            summary = f'不现实构筑：中位需第 {median_round} 轮（约 {median_gold} 金币）才凑齐，第 30 轮凑齐率仅 {p30*100:.0f}%；主要拖后腿：{top_b["name"]}{top_b["target_star"]}★。'
    else:
        summary = (
            f'{grade_label}：中位约第 {median_round} 轮凑齐（花费约 {median_gold} 金币，其中购卡 {raw_card_gold} 金），'
            f'第 {target_round} 轮凑齐率 {prob_target*100:.0f}%，第 24 轮 {p24*100:.0f}%；主要卡点：{top_b["name"]}{top_b["target_star"]}★。'
        )

    return {
        'ok': True,
        'empty': False,
        'rule_valid': True,
        'rule_errors': [],
        'trials': trials,
        'seed': seed,
        'grade': grade,
        'grade_label': grade_label,
        'is_unrealistic': is_unrealistic,
        'median_round': median_round,
        'p25_round': p25_round,
        'p75_round': p75_round,
        'median_gold': median_gold,
        'raw_card_gold': raw_card_gold,
        'median_rolls': median_rolls,
        'median_xp_gold': median_xp_gold,
        'total_copies': total_copies,
        'min_required_level': min_required_level,
        'target_round': target_round,
        'prob_by_target_round': prob_target,
        'prob_by_round': prob_by_round,
        'completion_rate_r24': p24,
        'completion_rate_r30': p30,
        'hard_issues': hard_issues,
        'warnings': warnings,
        'bottlenecks': bottlenecks,
        'recommended_stars': recommended_stars,
        'summary': summary,
        'assumptions': f'固定种子 {seed} × {trials} 局蒙特卡洛 · 复用 sim/shop 5格竞技商店、ARENA_LEVEL_ODDS、8人共享池与最多2家族追星（×{shop_mod.CHASE_WEIGHT}）、sim/economy 标准收入与吃息规则。',
        'elapsed_ms': round((time.perf_counter() - t0) * 1000.0, 2),
    }


# ------------------------------------------------------------------ 2. Staged Progression
def _summarize_stage_graph(
    stage_pack: dict[str, Any],
    pool: dict[str, Any],
    vocab: dict[str, Any],
    stage_def: dict[str, Any],
    final_core_ref: str | None,
    final_unit_refs: set[str],
) -> dict[str, Any]:
    report = studio_build_graph.analyze_build_graph(stage_pack, pool, vocab)
    nodes_by_ref = {p['ref']: p for p in report.get('nodes', {}).get('pieces', [])}
    resources = report.get('nodes', {}).get('resources', [])

    established: list[dict[str, Any]] = []
    for res in resources:
        if res.get('status') == 'missing':
            continue
        provs = [p['name'] for p in res.get('providers', [])]
        cons = [p['name'] for p in res.get('consumers', [])]
        if provs and cons:
            established.append({
                'token': res['token'],
                'label': res['label'],
                'rare': bool(res.get('rare')),
                'providers': provs,
                'consumers': cons,
            })

    missing = report.get('diagnostics', {}).get('missingLinks', [])
    active_reactions = [
        {'id': rx['id'], 'name': rx['name'], 'requires': rx['requires'], 'color': rx.get('color')}
        for rx in report.get('layout', {}).get('reactions', [])
        if rx.get('status') == 'active'
    ]

    # Rank "先拿哪几张核心" (top 2–3 priority picks for this stage)
    unit_entries, _techs, _items = _parse_pack_entries(stage_pack)
    scored_picks: list[tuple[tuple[int, int, int, int, int], dict[str, Any]]] = []
    for u in unit_entries:
        gnode = nodes_by_ref.get(u['ref']) or {}
        is_core = 1 if (gnode.get('isCore') or u['ref'] == final_core_ref) else 0
        deg = int(gnode.get('inDegree', 0)) + int(gnode.get('outDegree', 0))
        in_final = 1 if u['ref'] in final_unit_refs else 0
        early_easy = -u['cost']
        reasons: list[str] = []
        if is_core:
            reasons.append('阵容核心兑现者')
        if gnode.get('role') in ('maker', 'relay') and gnode.get('outDegree', 0) > 0:
            reasons.append(f'启动 {gnode["outDegree"]} 条联动边')
        elif gnode.get('inDegree', 0) > 0:
            reasons.append(f'吃满 {gnode["inDegree"]} 条联动资源')
        if u['cost'] == 1:
            reasons.append('1费极易拿齐')
        elif u['cost'] == 2:
            reasons.append('2费中前期稳定出现')
        elif u['cost'] == 3:
            reasons.append('3费关键质变卡')
        else:
            reasons.append(f'{u["cost"]}费高费收尾卡')
        if not in_final:
            reasons.append('低费过渡打工位')
        role_tag = '核心' if is_core else ('启动器' if gnode.get('outDegree', 0) > 0 else ('过渡' if not in_final else '拼图'))
        scored_picks.append((
            (is_core, in_final, deg, early_easy, -u['final']),
            {
                'ref': u['ref'],
                'name': u['name'],
                'sprite': u['sprite'],
                'cost': u['cost'],
                'star': u['star'],
                'role_tag': role_tag,
                'in_final': bool(in_final),
                'reason': ' · '.join(reasons),
            },
        ))
    scored_picks.sort(key=lambda row: row[0], reverse=True)
    priority_picks = [row[1] for row in scored_picks[:3]]

    raw_gold = sum(u['cost'] * (3 ** (u['star'] - 1)) for u in unit_entries)
    return {
        'graph': report,
        'established_links': established,
        'missing_links': missing,
        'active_reactions': active_reactions,
        'priority_picks': priority_picks,
        'raw_card_gold': raw_gold,
    }


def _find_transition_unit(
    kept_refs: set[str],
    excluded_final: list[dict[str, Any]],
    max_cost: int,
    pool: dict[str, Any],
    vocab: dict[str, Any],
    current_pieces: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Pick the best low-cost (<= max_cost) transition substitute that preserves synergies or covers missing roles."""
    pool_by_ref = {p['ref']: p for p in pool.get('pieces') or []}
    token_defs = pool.get('tokens') or {}
    cur_pack = {
        'schema_version': 1, 'kind': 'build_pack', 'id': 'stage_probe', 'name': 'stage_probe',
        'pieces': [{'ref': p['ref']} for p in current_pieces] or [{'ref': 'unit:68'}],
    }
    cur_report = studio_build_graph.analyze_build_graph(cur_pack, pool, vocab) if current_pieces else None
    missing_tokens: set[str] = set()
    if cur_report:
        for m in cur_report['diagnostics'].get('missingLinks', []):
            for alt in str(m['token']).split('|'):
                if alt.strip():
                    missing_tokens.add(alt.strip())

    # Tokens & roles of excluded high-cost units we want to emulate while leveling
    excluded_provides: set[str] = set()
    excluded_needs: set[str] = set()
    excluded_engines: set[str] = set()
    excluded_roles: set[str] = set()
    for ex in excluded_final:
        p = pool_by_ref.get(ex['ref'])
        if not p:
            continue
        excluded_provides.update(p.get('provides') or [])
        excluded_needs.update(p.get('needs') or [])
        excluded_engines.update(p.get('engines_provides') or [])
        excluded_roles.add(ex.get('role', 'attack'))

    # Current board roles & provides
    cur_roles = {(pool_by_ref.get(p['ref'], {}).get('meta') or {}).get('role', 'attack') for p in current_pieces}
    cur_provides: set[str] = set()
    for p in current_pieces:
        bp = pool_by_ref.get(p['ref']) or {}
        for tok in bp.get('provides') or []:
            cur_provides.add(tok)
            for imp in (token_defs.get(tok) or {}).get('implies') or []:
                cur_provides.add(imp)

    best_score = -1
    best_row: dict[str, Any] | None = None
    for cand in pool.get('pieces') or []:
        if cand.get('kind') != 'unit':
            continue
        if cand['ref'] in kept_refs:
            continue
        cost = int(cand.get('cost') or 9)
        if cost > max_cost:
            continue
        c_meta = cand.get('meta') or {}
        if c_meta.get('rare'):
            continue

        # Expand cand provides with implies
        c_prov = set(cand.get('provides') or [])
        for tok in list(c_prov):
            for imp in (token_defs.get(tok) or {}).get('implies') or []:
                c_prov.add(imp)
        c_need = set()
        for tok in cand.get('needs') or []:
            for alt in str(tok).split('|'):
                if alt.strip():
                    c_need.add(alt.strip())

        fills_missing = c_prov & missing_tokens
        matches_ex_prov = c_prov & excluded_provides
        matches_ex_eng = set(cand.get('engines_provides') or []) & excluded_engines
        cashes_cur = c_need & cur_provides
        c_role = c_meta.get('role', 'attack')
        covers_tank = 1 if ('defense' not in cur_roles and c_role == 'defense') else 0
        covers_ex_role = 1 if c_role in excluded_roles else 0

        score = (
            len(fills_missing) * 40
            + len(matches_ex_eng) * 35
            + len(matches_ex_prov) * 18
            + len(cashes_cur) * 14
            + covers_tank * 12
            + covers_ex_role * 6
            + (3 if cost == 1 else 1)
        )
        if score > best_score:
            best_score = score
            # Identify which excluded unit it best replaces
            rep_name = excluded_final[0]['name'] if excluded_final else ''
            rep_cost = excluded_final[0]['cost'] if excluded_final else 3
            for ex in excluded_final:
                ep = pool_by_ref.get(ex['ref']) or {}
                if (set(ep.get('provides') or []) & c_prov) or (set(ep.get('engines_provides') or []) & set(cand.get('engines_provides') or [])):
                    rep_name = ex['name']
                    rep_cost = ex['cost']
                    break
            reason_parts = []
            if fills_missing:
                lbls = [studio_build_graph._token_label(t, token_defs) for t in sorted(fills_missing)[:2]]
                reason_parts.append(f'提前补齐〔{" / ".join(lbls)}〕保住核心联动')
            elif matches_ex_eng or matches_ex_prov:
                lbls = [studio_build_graph._token_label(t, token_defs) for t in sorted(matches_ex_prov)[:2]]
                reason_parts.append(f'低费替代 {rep_cost}费{rep_name}，先供〔{" / ".join(lbls)}〕')
            elif cashes_cur:
                lbls = [studio_build_graph._token_label(t, token_defs) for t in sorted(cashes_cur)[:2]]
                reason_parts.append(f'顺手兑现队内已有〔{" / ".join(lbls)}〕')
            elif covers_tank:
                reason_parts.append('前期补位前排承伤，稳血过渡')
            else:
                reason_parts.append(f'{cost}费低费平滑过渡')

            best_row = {
                'ref': cand['ref'],
                'name': cand['name'],
                'cost': cost,
                'star': 1,
                'sprite': cand.get('sprite'),
                'role': c_role,
                'transition': True,
                'replaces': rep_name,
                'transition_reason': '；'.join(reason_parts),
                'note': f'过渡替代 {rep_name}' if rep_name else '前期过渡',
            }
    return best_row


def generate_staged_plan(
    pack: dict[str, Any],
    *,
    pool: dict[str, Any] | None = None,
    vocab: dict[str, Any] | None = None,
    custom_stages: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Auto-generate (or evaluate user-edited) Early / Mid / Final progressive build stages."""
    vocab = vocab or studio_specs.export_vocab()
    pool = pool or studio_build_graph.export_build_pool(vocab)
    pool_by_ref = {p['ref']: p for p in pool.get('pieces') or []}

    final_units, final_techs, final_items = _parse_pack_entries(pack)
    overrides = pack.get('overrides') or {}
    final_refs = {u['ref'] for u in final_units}

    # Analyze final build to rank units by synergy importance
    final_graph = studio_build_graph.analyze_build_graph(pack, pool, vocab) if final_units else None
    final_core_ref = (final_graph.get('diagnostics', {}).get('core') or {}).get('piece', {}).get('ref') if final_graph else None
    final_node_map = {p['ref']: p for p in (final_graph.get('nodes', {}).get('pieces', []) if final_graph else [])}

    # Build adjacency count between final units so we keep synergistic pairs together in early/mid
    pair_links: dict[str, set[str]] = defaultdict(set)
    if final_graph:
        for res in final_graph.get('nodes', {}).get('resources', []):
            provs = [p['ref'] for p in res.get('providers', [])]
            cons = [p['ref'] for p in res.get('consumers', [])]
            for pr in provs:
                for co in cons:
                    if pr != co:
                        pair_links[pr].add(co)
                        pair_links[co].add(pr)

    def _build_auto_stage(stage_id: str) -> list[dict[str, Any]]:
        sdef = STAGE_DEFS[stage_id]
        if stage_id == 'final':
            out = []
            for u in final_units:
                row: dict[str, Any] = {
                    'ref': u['ref'],
                    'name': u['name'],
                    'cost': u['cost'],
                    'star': u['star'],
                    'rare': u['rare'],
                    'sprite': u['sprite'],
                    'transition': False,
                    'note': u.get('note', ''),
                }
                for opt in ('route', 'technique', 'item', 'pos'):
                    if u.get(opt) is not None:
                        row[opt] = u[opt]
                out.append(row)
            for tid in final_techs:
                bp = pool_by_ref.get(f'technique:{tid}')
                if bp:
                    out.append({'ref': bp['ref'], 'name': bp['name'], 'cost': bp.get('cost', 2), 'star': 1, 'transition': False})
            for iid in final_items:
                bp = pool_by_ref.get(f'item:{iid}')
                if bp:
                    out.append({'ref': bp['ref'], 'name': bp['name'], 'cost': bp.get('cost', 1), 'star': 1, 'transition': False})
            return out

        max_cost = sdef['max_cost']
        # Target unit count scales smoothly with final build size
        if stage_id == 'early':
            target_n = min(4, max(3, len(final_units) - 2)) if len(final_units) >= 3 else len(final_units)
        else:  # mid
            target_n = min(max(4, len(final_units) - 1), 6) if len(final_units) >= 4 else len(final_units)

        eligible = [u for u in final_units if u['cost'] <= max_cost]
        excluded = [u for u in final_units if u['cost'] > max_cost]
        eligible_refs = {u['ref'] for u in eligible}

        # Score eligible units: prioritize core + links with OTHER eligible units + low cost + frontline
        def _elig_rank(u: dict[str, Any]) -> tuple[int, int, int, int, int]:
            gnode = final_node_map.get(u['ref']) or {}
            in_stage_partners = len(pair_links.get(u['ref'], set()) & eligible_refs)
            total_deg = int(gnode.get('inDegree', 0)) + int(gnode.get('outDegree', 0))
            is_core = 1 if u['ref'] == final_core_ref else 0
            return (is_core, in_stage_partners, total_deg, -u['cost'], -u['final'])

        ranked = sorted(eligible, key=_elig_rank, reverse=True)
        picked_units: list[dict[str, Any]] = []
        kept_refs: set[str] = set()
        mid_bound_techs = 0
        mid_bound_items = 0
        for u in ranked[:target_n]:
            if stage_id == 'early':
                s_star = 2 if (u['cost'] == 1 and u['star'] >= 3 and len(picked_units) == 0) else 1
            else:  # mid
                if u['rare']:
                    s_star = 1
                elif u['cost'] == 1:
                    s_star = min(u['star'], 2)
                elif u['cost'] == 2:
                    s_star = min(u['star'], 2)
                else:
                    s_star = 1
            row = {
                'ref': u['ref'],
                'name': u['name'],
                'cost': u['cost'],
                'star': s_star,
                'rare': u['rare'],
                'sprite': u['sprite'],
                'transition': False,
                'note': u.get('note', ''),
            }
            if s_star >= 2 and u.get('route'):
                row['route'] = u['route']
            if stage_id == 'mid':
                if u.get('technique') and mid_bound_techs < 1:
                    row['technique'] = u['technique']
                    mid_bound_techs += 1
                if u.get('item') and mid_bound_items < 1:
                    row['item'] = u['item']
                    mid_bound_items += 1
            picked_units.append(row)
            kept_refs.add(u['ref'])

        # Fill remaining slots with smart low-cost transition units if high-cost final units were excluded
        while len(picked_units) < target_n and excluded:
            sub = _find_transition_unit(kept_refs, excluded, max_cost, pool, vocab, picked_units)
            if sub is None:
                break
            picked_units.append(sub)
            kept_refs.add(sub['ref'])

        # Carry over 1 loose technique / 1 loose item in mid stage if not already bound on a unit
        extras: list[dict[str, Any]] = []
        if stage_id == 'mid':
            if mid_bound_techs == 0:
                for tid in final_techs[:1]:
                    bp = pool_by_ref.get(f'technique:{tid}')
                    if bp:
                        extras.append({'ref': bp['ref'], 'name': bp['name'], 'cost': bp.get('cost', 2), 'star': 1, 'transition': False})
            if mid_bound_items == 0:
                for iid in final_items[:1]:
                    bp = pool_by_ref.get(f'item:{iid}')
                    if bp:
                        extras.append({'ref': bp['ref'], 'name': bp['name'], 'cost': bp.get('cost', 1), 'star': 1, 'transition': False})
        return picked_units + extras

    stages_out: dict[str, dict[str, Any]] = {}
    for sid in STAGE_ORDER:
        sdef = STAGE_DEFS[sid]
        if custom_stages and isinstance(custom_stages.get(sid), list):
            # Normalize user-edited stage pieces
            stage_pieces: list[dict[str, Any]] = []
            seen: set[str] = set()
            for raw in custom_stages[sid]:
                ref = raw.get('ref', '') if isinstance(raw, dict) else str(raw)
                if not ref or ref in seen:
                    continue
                seen.add(ref)
                bp = pool_by_ref.get(ref) or {}
                is_rare = bool((bp.get('meta') or {}).get('rare'))
                star = _extract_star(raw, is_rare=is_rare, default=1 if sid == 'early' else 2)
                if is_rare:
                    star = 1
                row_st: dict[str, Any] = {
                    'ref': ref,
                    'name': bp.get('name') or (raw.get('name') if isinstance(raw, dict) else ref),
                    'cost': int(bp.get('cost') or 1),
                    'star': star,
                    'rare': is_rare,
                    'sprite': bp.get('sprite'),
                    'transition': bool(raw.get('transition')) if isinstance(raw, dict) else (ref.startswith('unit:') and ref not in final_refs),
                    'replaces': raw.get('replaces') if isinstance(raw, dict) else None,
                    'transition_reason': raw.get('transition_reason') if isinstance(raw, dict) else None,
                    'note': raw.get('note', '') if isinstance(raw, dict) else '',
                }
                if isinstance(raw, dict):
                    for opt in ('route', 'technique', 'item', 'pos'):
                        if raw.get(opt) is not None:
                            row_st[opt] = raw[opt]
                stage_pieces.append(row_st)
            edited = True
        else:
            stage_pieces = _build_auto_stage(sid)
            edited = False

        stage_pack_pieces = []
        for p in stage_pieces:
            sp_entry: dict[str, Any] = {'ref': p['ref']}
            if p['ref'].startswith('unit:'):
                sp_entry['star'] = p['star']
                for opt in ('route', 'technique', 'item', 'pos'):
                    if p.get(opt) is not None:
                        sp_entry[opt] = p[opt]
            stage_pack_pieces.append(sp_entry)

        stage_pack = {
            'schema_version': 2,
            'kind': 'build_pack',
            'game': 'poketactics',
            'id': f'{pack.get("id", "build")}_{sid}',
            'name': f'{pack.get("name", "构筑")} · {sdef["label"]}',
            'pieces': stage_pack_pieces,
            'overrides': overrides,
        }
        analysis = _summarize_stage_graph(stage_pack, pool, vocab, sdef, final_core_ref, final_refs)
        unit_count = sum(1 for p in stage_pieces if p['ref'].startswith('unit:'))
        stages_out[sid] = {
            **sdef,
            'edited': edited,
            'unit_count': unit_count,
            'pieces': stage_pieces,
            'established_links': analysis['established_links'],
            'missing_links': analysis['missing_links'],
            'active_reactions': analysis['active_reactions'],
            'priority_picks': analysis['priority_picks'],
            'raw_card_gold': analysis['raw_card_gold'],
            'graph': analysis['graph'],
        }

    return {
        'ok': True,
        'stage_order': list(STAGE_ORDER),
        'stages': stages_out,
    }


# ------------------------------------------------------------------ 3. Real Bot Opponent Pool & Strength Sim
def _classify_bot_archetype(bot: Any) -> str:
    import arena_builds as ab
    plan_id = getattr(bot, 'kw_plan', None)
    if plan_id in ab.PLANS:
        shape = ab.PLANS[plan_id]['shape']
        if shape in ('reroll', 'carry', 'wide'):
            return shape
    if bot.pers_key in ('roller', 'copycat'):
        return 'aggressive'
    return 'carry'


def _serialize_bot_board(bot: Any, stage_id: str, round_no: int, lobby_seed: int) -> dict[str, Any]:
    import arena_builds as ab
    import arena_keywords as kw
    import bots as bots_mod

    plan_id = getattr(bot, 'kw_plan', None)
    plan_name = ab.PLANS[plan_id]['name'] if plan_id in ab.PLANS else '自由运营'
    archetype = _classify_bot_archetype(bot)

    # Sort board strongest-first (preserving unique families first) so equal-pop matching keeps
    # the bot's real frontline + carry core instead of slicing off melee units placed at the tail.
    seen_fams: set[int] = set()
    scored_owned = []
    for owned in bot.board:
        p = owned.piece
        try:
            final = kw.route_final(p.species_id, getattr(p, 'branch_id', None))
        except KeyError:
            continue
        fid = getattr(p, 'family_id', final)
        dup_penalty = 1 if fid in seen_fams else 0
        seen_fams.add(fid)
        pw = bots_mod.power(owned, ruleset='arena_v4')
        has_gear = 1 if (owned.item or owned.technique) else 0
        scored_owned.append((dup_penalty, -int(getattr(p, 'star', 1)), -has_gear, -pw, final, owned))
    scored_owned.sort(key=lambda r: r[:5])

    units_out = []
    for _dup, _neg_star, _neg_gear, _neg_pw, final, owned in scored_owned:
        p = owned.piece
        units_out.append({
            'final': int(final),
            'name': p.name,
            'star': int(getattr(p, 'star', 1)),
            'cost': int(getattr(p, 'tier', 1)),
            'item': owned.item,
            'technique': owned.technique,
            'skill_mods': list(getattr(owned, 'skill_mods', None) or ()),
        })

    return {
        'id': f'{stage_id}_s{lobby_seed}_b{bot.seat}',
        'stage': stage_id,
        'round_no': round_no,
        'lobby_seed': lobby_seed,
        'seat': int(bot.seat),
        'bot_name': bot.name,
        'pers_key': bot.pers_key,
        'pers_label': bot.pers['label'],
        'plan_id': plan_id,
        'plan_name': plan_name,
        'archetype': archetype,
        'level': int(bot.level),
        'units': units_out,
    }


def get_bot_opponent_pool() -> dict[str, list[dict[str, Any]]]:
    """Deterministically generate & cache real arena_v4 bot-built boards at R4 (early), R10 (mid), R18 (final)."""
    global _BOT_POOL_CACHE
    if _BOT_POOL_CACHE is not None:
        return _BOT_POOL_CACHE

    with _BOT_POOL_LOCK:
        if _BOT_POOL_CACHE is not None:
            return _BOT_POOL_CACHE

        import arena as arena_mod
        import arena_families as fam
        import arena_session
        import economy
        import rng as rng_mod
        import shop as shop_mod
        import techniques as tech_mod
        from bots import Bot

        templates = fam.build_templates('families_v2')
        base_caps = fam.pool_caps('families_v2')
        out: dict[str, list[dict[str, Any]]] = {sid: [] for sid in STAGE_ORDER}
        round_to_stage = {STAGE_DEFS[sid]['round_no']: sid for sid in STAGE_ORDER}
        max_round = max(round_to_stage)

        # 3 deterministic 8-bot lobbies -> 24 real bot rosters per stage covering all personalities & build plans!
        pers_cycle = ['balanced', 'roller', 'saver', 'copycat', 'balanced', 'roller', 'saver', 'copycat']
        ability_cycle = [2, 2, 2, 2, 3, 3, 2, 2]

        for lobby_seed in (201, 202, 203):
            pool = shop_mod.SharedPool(templates)
            pool.arena = True
            pool.family_version = 'families_v2'
            pool.remaining = dict(base_caps)

            bots = [Bot(i, ability_cycle[i], pers_cycle[i], pool, templates) for i in range(8)]
            for b in bots:
                b.inventory.ruleset = 'arena_v4'
                b.inventory.techniques = dict.fromkeys(tech_mod.ids_for('arena_v4'), 0)
                b.shop.slots = [None] * 5
                b.shop.slot_count = 5
                b.bench_capacity = 8
                arena_mod.init_seat(b)
                b.shop.roll(rng_mod.derive(lobby_seed, 0, 'shop', rng_mod.shop_counter(b.seat, 0)), b.level)

            for r in range(1, max_round + 1):
                for b in bots:
                    streak_sim = 2 if (r + b.seat) % 3 == 0 else 0
                    pve_gold = 3 if r % 5 == 0 else 0
                    b.gold += economy.round_income(b.gold, streak_sim) + pve_gold
                    b.level, b.xp = economy.gain_round_xp(b.level, b.xp)
                    if r >= 2 and r % 2 == 0:
                        for g in arena_session.roll_rewards(rng_mod.derive(lobby_seed, r, 'pve', b.seat), 'win', b):
                            if g['kind'] == 'component':
                                b.inventory.add_component(g['key'])
                            elif g['kind'] == 'item':
                                b.inventory.finished.append(g['key'])
                            elif g['kind'] == 'technique':
                                b.inventory.techniques[g['key']] = b.inventory.techniques.get(g['key'], 0) + 1
                    b.shop.roll(rng_mod.derive(lobby_seed, r, 'shop', rng_mod.shop_counter(b.seat, 0)), b.level)
                for b in bots:
                    b.decide(r, bots, rng_mod.derive(lobby_seed, r, 'bots', b.seat))
                    arena_session.auto_mods(b, prefer_first=False, seed=lobby_seed + r)
                    if b.gold >= 2 and r % 3 == 0:
                        owned, key = arena_mod.bot_teaching_choice(b.board, 'arena_v4')
                        if owned is not None:
                            owned.technique = key
                            b.gold -= 2
                if r in round_to_stage:
                    sid = round_to_stage[r]
                    for b in bots:
                        if b.board:
                            out[sid].append(_serialize_bot_board(b, sid, r, lobby_seed))

        _BOT_POOL_CACHE = out
        return out


def _select_stage_opponents(
    stage_id: str,
    archetype_filter: str,
    count: int,
    seed: int,
) -> list[dict[str, Any]]:
    pool_list = get_bot_opponent_pool().get(stage_id, [])
    if archetype_filter == 'aggressive':
        cand = [b for b in pool_list if b['pers_key'] in ('roller', 'copycat')]
    elif archetype_filter in ('reroll', 'carry', 'wide'):
        cand = [b for b in pool_list if b['archetype'] == archetype_filter]
    else:
        cand = list(pool_list)
    if not cand:
        cand = list(pool_list)

    # Deterministic balanced round-robin selection across archetypes/bots
    rng = random.Random(seed + hash(stage_id) % 100003)
    # Stable deterministic sort first (never rely on Python hash randomization!)
    stage_idx = STAGE_ORDER.index(stage_id) if stage_id in STAGE_ORDER else 0
    rng = random.Random(seed * 31 + stage_idx * 997 + 17)
    ordered = sorted(cand, key=lambda b: (b['archetype'], b['lobby_seed'], b['seat']))
    # Interleave by archetype so 'all' balances every archetype evenly
    by_arch: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for b in ordered:
        by_arch[b['archetype']].append(b)
    interleaved: list[dict[str, Any]] = []
    keys = sorted(by_arch)
    idx = 0
    while len(interleaved) < len(ordered):
        added = False
        for k in keys:
            if idx < len(by_arch[k]):
                interleaved.append(by_arch[k][idx])
                added = True
        if not added:
            break
        idx += 1

    picked = []
    start = rng.randrange(len(interleaved)) if interleaved else 0
    for i in range(count):
        picked.append(interleaved[(start + i) % len(interleaved)])
    return picked


def resolve_stage_bot_opponent(
    stage_id: str,
    seed: int,
    *,
    archetype_filter: str = 'all',
    team_a_size: int = 6,
    match_index: int = 0,
    sim_seed: int | None = None,
    terrain_override: str | None = None,
) -> dict[str, Any]:
    """Deterministically resolve the EXACT same real-bot opponent snapshot & terrain as Strength Simulation.

    When called with `match_index=0, sim_seed=seed`, the returned bot roster and terrain match
    `run_strength_sim({'stage': stage_id, 'seed': seed, 'opponent_filter': archetype_filter})['stages'][stage_id]['matches'][0]`
    bit-for-bit.
    """
    sid = stage_id if stage_id in STAGE_DEFS else 'final'
    base_seed = seed if sim_seed is None else sim_seed
    opps = _select_stage_opponents(sid, archetype_filter, match_index + 1, base_seed)
    opp = opps[match_index]
    stage_min_pop = STAGE_DEFS[sid]['recommended_pop']
    opp_pop_target = max(stage_min_pop, max(1, int(team_a_size)))
    opp_units = copy.deepcopy(opp['units'][:opp_pop_target])
    terrain = terrain_override or SIM_TERRAINS[(seed + match_index) % len(SIM_TERRAINS)]
    return {
        'stage': sid,
        'stage_label': STAGE_DEFS[sid]['label'],
        'archetype': opp['archetype'],
        'bot_name': opp['bot_name'],
        'plan_name': opp['plan_name'],
        'round_no': opp['round_no'],
        'level': opp['level'],
        'label': f"{opp['bot_name']} · {opp['plan_name']} (R{opp['round_no']} Lv{opp['level']})",
        'terrain': terrain,
        'units': opp_units,
    }


def wilson_ci(wins: float, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score confidence interval (clamped cleanly to [0, 1])."""
    if n <= 0:
        return 0.0, 0.0
    p = max(0.0, min(1.0, wins / n))
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)


def _ledger_label(source: str, key: str) -> str:
    import arena_keywords as kw
    import arena_v3
    import items as items_mod
    if source == 'engine':
        return ENGINE_LEDGER_LABELS.get(key, f'引擎·{key}')
    if source == 'terrain':
        return f'地形·{TERRAIN_ZH.get(key, key)}'
    if source == 'item':
        base = key[:-5] if key.endswith('_plus') else key
        item_name = (items_mod.FINISHED.get(base) or {}).get('name')
        if item_name:
            return f'装备·{item_name}' + ('（觉醒）' if key.endswith('_plus') else '')
    if source == 'weather':
        wzh = {'rain': '雨天', 'sun': '晴天', 'sand': '沙暴', 'snow': '暴雪', 'storm': '雷暴'}
        return f'天气·{wzh.get(key, key)}'
    if key.startswith('res_'):
        parts = key.split('_')
        if len(parts) >= 3:
            kword = '_'.join(parts[1:-1])
            tier = parts[-1]
            kname = (kw.AXES.get(kword) or kw.KEYWORDS.get(kword) or {}).get('name', kword)
            return f'共鸣·{kname} {tier}档'
    if key.startswith('insp:'):
        rid = key[5:]
        rname = kw.REACTIONS.get(rid, {}).get('name', rid)
        return f'灵感·{rname}'
    lbl = arena_v3.ledger_name(source, key)
    return str(lbl)


def _auto_pick_route_mod(final: int, star: int, board_axes: dict[str, int]) -> tuple[str, ...]:
    """Deterministic arena_v4 star-up route selection matching arena_session.auto_mods."""
    import arena_keywords as kw
    if star < 2:
        return ()
    routes = kw.routes_for(final)
    if not routes:
        return ()
    best = max(
        enumerate(routes),
        key=lambda pair: (board_axes.get(pair[1]['two']['axis'], 0), -pair[0]),
    )[1]
    return (best['id'],)


def _run_sim_battle_in_worker(job: dict[str, Any]) -> dict[str, Any]:
    """Run one seeded arena_v4 battle inside an isolated subprocess worker."""
    import arena_depth
    import arena_families as fam
    import combat

    fmap = _family_map()
    team_a_spec = job['team_a']
    team_b_spec = job['team_b']
    techs_a = job.get('techs_a') or []
    items_a = job.get('items_a') or []
    seed = int(job['seed'])
    terrain = str(job.get('terrain') or 'plain')
    source_version = job.get('source_version', 2)

    # Build Team B from real bot snapshot first so formation can inspect opponent
    comp_b: list[Any] = []
    learned_b_list: list[str | None] = []
    for row in team_b_spec:
        final = int(row['final'])
        if final not in fmap:
            continue
        fid = fmap[final]
        star = 1 if fid in fam.RARE else max(1, min(3, int(row.get('star', 1))))
        piece = fam.make_piece(fid, star, final)
        if row.get('skill_mods'):
            piece.skill_mods = tuple(row['skill_mods'])
        comp_b.append((piece, row['item']) if row.get('item') else piece)
        learned_b_list.append(row.get('technique'))
    learned_b = learned_b_list if any(learned_b_list) else None

    # Resolve Team A with v2 unit-level bindings first, then v1 loose fallback & drop audit
    loadout = studio_build_pack.resolve_team_loadout(
        team_a_spec,
        loose_techs=techs_a,
        loose_items=items_a,
        ruleset='arena_v4',
        enable_routes=True,
        source_version=source_version,
        terrain=terrain,
        comp_b=comp_b,
        use_formation=True,
    )
    comp_a = loadout['comp_a']
    learned_a = loadout['learned_a']
    pos_a = loadout['positions_a']
    pos_b = arena_depth.formation(comp_b, 1, terrain, opponent=comp_a, ruleset='arena_v4')

    battle = combat.Battle(
        comp_a,
        comp_b,
        random.Random(seed),
        layout='back',
        ruleset='arena_v4',
        stat_mode='budget_v1',
        learned_a=learned_a,
        learned_b=learned_b,
        arena_teams=[[], []],
        arena_terrain=terrain,
        arena_climate=[('calm', 0.0)],
        positions_a=pos_a,
        positions_b=pos_b,
    )
    res = battle.run()
    winner = res['winner']
    outcome = 'win' if winner == 0 else ('loss' if winner == 1 else 'draw')

    unit_rows = []
    for idx, u in enumerate([u for u in battle.units if u.team == 0]):
        ref_final = team_a_spec[idx]['final'] if idx < len(team_a_spec) else u.piece.species_id
        unit_rows.append({
            'ref': f'unit:{ref_final}',
            'name': team_a_spec[idx].get('name', u.piece.name) if idx < len(team_a_spec) else u.piece.name,
            'damage': int(getattr(u, 'damage_dealt', 0) or 0),
            'taken': int(getattr(u, 'damage_taken', 0) or 0),
            'heal': int(getattr(u, 'healing_done', 0) or 0),
            'alive': bool(u.alive),
        })

    ledger_rows = []
    for row in battle.fx.ledger.view(0):
        impact = (
            int(row.get('damage', 0) or 0)
            + int(row.get('heal', 0) or 0)
            + int(row.get('shield', 0) or 0)
            + int(row.get('prevented', 0) or 0)
            + int(row.get('estimated', 0) or 0)
        )
        triggers = int(row.get('triggers', 0) or 0)
        if impact <= 0 and triggers <= 0:
            continue
        ledger_rows.append({
            'key': f"{row['source']}:{row['id']}",
            'source': row['source'],
            'label': _ledger_label(row['source'], row['id']),
            'triggers': triggers,
            'damage': int(row.get('damage', 0) or 0),
            'heal': int(row.get('heal', 0) or 0),
            'shield': int(row.get('shield', 0) or 0),
            'energy': int(row.get('energy', 0) or 0),
            'prevented': int(row.get('prevented', 0) or 0),
            'estimated': int(row.get('estimated', 0) or 0),
            'impact': impact,
        })

    return {
        'match_id': job['match_id'],
        'stage': job['stage'],
        'seed': seed,
        'terrain': terrain,
        'outcome': outcome,
        'survivors_a': int(res['survivors'].get(0, 0)),
        'survivors_b': int(res['survivors'].get(1, 0)),
        'duration': round(float(res['duration']), 2),
        'duration_exact': round(float(res['duration']), 3),
        'opponent_label': job['opponent_label'],
        'opponent_archetype': job['opponent_archetype'],
        'opponent_plan_name': job['opponent_plan_name'],
        'opponent_team': team_b_spec,
        'actual_loadout': loadout['actual_loadout'],
        'dropped_accessories': loadout['dropped_accessories'],
        'loadout_source': loadout['loadout_source'],
        'units': unit_rows,
        'ledger': ledger_rows,
    }


def _run_sim_worker_main() -> int:
    """Isolated worker entrypoint: reads payload from stdin, streams 1 JSON line per battle to stdout."""
    import arena_signatures as sg

    payload = json.loads(sys.stdin.read())
    overrides = payload.get('overrides') or {}
    if overrides:
        vocab = studio_specs.export_vocab()
        for _k, spec_doc in overrides.items():
            if not isinstance(spec_doc, dict):
                continue
            check = studio_specs.validate_spec(spec_doc, vocab)
            if check.get('playable'):
                final = studio_specs.spec_route_final(spec_doc)
                sg.SIGNATURES[final] = studio_specs.compile_signature(spec_doc, vocab, include_fx_meta=True)

    for job in payload.get('jobs') or []:
        res = _run_sim_battle_in_worker(job)
        sys.stdout.write(json.dumps(res, ensure_ascii=False) + '\n')
        sys.stdout.flush()
    return 0


def _aggregate_strength_results(
    stage_ids: list[str],
    stage_meta: dict[str, dict[str, Any]],
    raw_matches: list[dict[str, Any]],
    elapsed_ms: float,
    opponent_filter: str,
    seed: int,
) -> dict[str, Any]:
    by_stage: dict[str, list[dict[str, Any]]] = {sid: [] for sid in stage_ids}
    for m in raw_matches:
        if m['stage'] in by_stage:
            by_stage[m['stage']].append(m)

    stages_summary: dict[str, dict[str, Any]] = {}
    curve: list[dict[str, Any]] = []

    arch_names = {a['id']: a['label'] for a in OPPONENT_ARCHETYPES}

    for sid in stage_ids:
        matches = sorted(by_stage[sid], key=lambda x: x['seed'])
        n = len(matches)
        wins = sum(1 for m in matches if m['outcome'] == 'win')
        losses = sum(1 for m in matches if m['outcome'] == 'loss')
        draws = sum(1 for m in matches if m['outcome'] == 'draw')
        score = wins + 0.5 * draws
        win_rate = round(score / n, 4) if n else 0.0
        ci_low, ci_high = wilson_ci(score, n)

        avg_surv_a = round(sum(m['survivors_a'] for m in matches) / n, 2) if n else 0.0
        avg_surv_b = round(sum(m['survivors_b'] for m in matches) / n, 2) if n else 0.0
        avg_dur = round(sum(m['duration'] for m in matches) / n, 2) if n else 0.0

        # Per-unit output & survival
        u_acc: dict[str, dict[str, Any]] = {}
        for m in matches:
            for u in m['units']:
                rec = u_acc.setdefault(u['ref'], {
                    'ref': u['ref'], 'name': u['name'], 'damage': 0, 'taken': 0, 'heal': 0, 'alive': 0, 'n': 0,
                })
                rec['damage'] += u['damage']
                rec['taken'] += u['taken']
                rec['heal'] += u['heal']
                rec['alive'] += 1 if u['alive'] else 0
                rec['n'] += 1

        total_team_dmg = sum(r['damage'] for r in u_acc.values())
        unit_stats = []
        for r in u_acc.values():
            cnt = max(1, r['n'])
            unit_stats.append({
                'ref': r['ref'],
                'name': r['name'],
                'avg_damage': round(r['damage'] / cnt, 1),
                'damage_share': round(r['damage'] / total_team_dmg, 4) if total_team_dmg > 0 else 0.0,
                'avg_taken': round(r['taken'] / cnt, 1),
                'avg_heal': round(r['heal'] / cnt, 1),
                'survival_rate': round(r['alive'] / cnt, 4),
            })
        unit_stats.sort(key=lambda r: (-r['avg_damage'], r['ref']))

        # Mechanic contributions from ledger
        l_acc: dict[str, dict[str, Any]] = {}
        for m in matches:
            for row in m['ledger']:
                rec = l_acc.setdefault(row['key'], {
                    'key': row['key'], 'source': row['source'], 'label': row['label'],
                    'triggers': 0, 'damage': 0, 'heal': 0, 'shield': 0, 'prevented': 0, 'estimated': 0, 'impact': 0,
                })
                for fld in ('triggers', 'damage', 'heal', 'shield', 'prevented', 'estimated', 'impact'):
                    rec[fld] += row[fld]
        total_mech_impact = sum(r['impact'] for r in l_acc.values())
        mech_contribs = []
        for r in l_acc.values():
            mech_contribs.append({
                'key': r['key'],
                'source': r['source'],
                'label': r['label'],
                'avg_triggers': round(r['triggers'] / max(1, n), 2),
                'avg_damage': round(r['damage'] / max(1, n), 1),
                'avg_shield_heal': round((r['shield'] + r['heal']) / max(1, n), 1),
                'avg_prevented': round(r['prevented'] / max(1, n), 1),
                'avg_impact': round(r['impact'] / max(1, n), 1),
                'impact_share': round(r['impact'] / total_mech_impact, 4) if total_mech_impact > 0 else 0.0,
            })
        mech_contribs.sort(key=lambda r: (-r['avg_impact'], -r['avg_triggers'], r['key']))

        # Breakdown by opponent archetype
        opp_acc: dict[str, dict[str, float]] = defaultdict(lambda: {'wins': 0.0, 'n': 0})
        for m in matches:
            ak = m['opponent_archetype']
            opp_acc[ak]['n'] += 1
            opp_acc[ak]['wins'] += 1.0 if m['outcome'] == 'win' else (0.5 if m['outcome'] == 'draw' else 0.0)
        by_opponent = [
            {
                'archetype': ak,
                'label': arch_names.get(ak, ak),
                'battles': int(v['n']),
                'win_rate': round(v['wins'] / max(1, v['n']), 4),
            }
            for ak, v in sorted(opp_acc.items())
        ]

        compact_matches = [
            {
                'match_id': m['match_id'],
                'stage': m['stage'],
                'seed': m['seed'],
                'terrain': m['terrain'],
                'outcome': m['outcome'],
                'survivors_a': m['survivors_a'],
                'survivors_b': m['survivors_b'],
                'duration': m['duration'],
                'duration_exact': m.get('duration_exact', m['duration']),
                'opponent_label': m['opponent_label'],
                'opponent_archetype': m['opponent_archetype'],
                'opponent_plan_name': m['opponent_plan_name'],
                'opponent_team': m['opponent_team'],
            }
            for m in matches
        ]

        smeta = stage_meta[sid]
        sample_m = matches[0] if matches else {}
        stages_summary[sid] = {
            'stage': sid,
            'label': STAGE_DEFS[sid]['label'],
            'round_no': STAGE_DEFS[sid]['round_no'],
            'unit_count': smeta['unit_count'],
            'battles': n,
            'wins': wins,
            'losses': losses,
            'draws': draws,
            'win_rate': win_rate,
            'ci_low': ci_low,
            'ci_high': ci_high,
            'avg_survivors': avg_surv_a,
            'avg_enemy_survivors': avg_surv_b,
            'avg_duration': avg_dur,
            'actual_loadout': sample_m.get('actual_loadout', []),
            'dropped_accessories': sample_m.get('dropped_accessories', []),
            'loadout_source': sample_m.get('loadout_source', smeta.get('loadout_source', 'v2')),
            'unit_stats': unit_stats,
            'mechanic_contributions': mech_contribs[:8],
            'by_opponent': by_opponent,
            'matches': compact_matches,
        }
        curve.append({
            'stage': sid,
            'label': STAGE_DEFS[sid]['label'],
            'round_no': STAGE_DEFS[sid]['round_no'],
            'win_rate': win_rate,
            'ci_low': ci_low,
            'ci_high': ci_high,
            'avg_survivors': avg_surv_a,
            'battles': n,
        })

    # Concise diagnostic narrative ("强不强、弱在哪")
    diag_parts = []
    for pt in curve:
        wr = pt['win_rate'] * 100
        tag = '强势' if wr >= 60 else ('均衡' if wr >= 45 else '偏弱')
        diag_parts.append(f'{pt["label"]}{wr:.0f}%({tag})')
    weakest = min(curve, key=lambda c: c['win_rate']) if curve else None
    strongest = max(curve, key=lambda c: c['win_rate']) if curve else None
    extra_tip = ''
    if strongest and weakest and len(curve) >= 2:
        st_stage = stages_summary[strongest['stage']]
        wk_stage = stages_summary[weakest['stage']]
        top_u = st_stage['unit_stats'][0]['name'] if st_stage['unit_stats'] else ''
        top_m = st_stage['mechanic_contributions'][0]['label'] if st_stage['mechanic_contributions'] else ''
        if weakest['win_rate'] < 0.45:
            extra_tip = f'；短板在{weakest["label"]}（{weakest["win_rate"]*100:.0f}%），建议调整该阶段过渡坦度或核心星级'
        elif top_u:
            extra_tip = f'；核心输出为 {top_u}' + (f'，关键机制贡献「{top_m}」' if top_m else '')
    diagnosis = '阶段强度曲线：' + ' → '.join(diag_parts) + extra_tip + '。'

    primary_sid = 'final' if 'final' in stages_summary else (stage_ids[0] if stage_ids else None)
    primary_stage = stages_summary.get(primary_sid) if primary_sid else {}
    return {
        'ok': True,
        'seed': seed,
        'opponent_filter': opponent_filter,
        'total_battles': len(raw_matches),
        'elapsed_ms': round(elapsed_ms, 1),
        'curve': curve,
        'stages': stages_summary,
        'actual_loadout': primary_stage.get('actual_loadout', []),
        'dropped_accessories': primary_stage.get('dropped_accessories', []),
        'loadout_source': primary_stage.get('loadout_source', 'v2'),
        'diagnosis': diagnosis,
    }


def _prepare_strength_jobs(request: dict[str, Any]) -> tuple[list[str], dict[str, dict[str, Any]], list[dict[str, Any]], dict[str, Any], int, str]:
    pack = request.get('pack') or request.get('build') or {}
    custom_stages = request.get('stages')
    stage_param = str(request.get('stage') or 'all')
    opponent_filter = str(request.get('opponent_filter') or 'all')
    seed = max(0, min(2**32 - 1, int(request.get('seed', 2026))))
    battles_per_stage = max(6, min(48, int(request.get('battles_per_stage', 18 if stage_param == 'all' else 24))))

    # P0-5: Unified legality check BEFORE launching any simulation workers
    rule_check = studio_build_pack.validate_build_rules(pack, allow_empty=False, check_star_pool=True)
    if not rule_check['ok']:
        raise RuleValidationError(rule_check['errors'], rule_check['codes'])
    root_source_version = rule_check['parsed']['source_version']

    plan = generate_staged_plan(pack, custom_stages=custom_stages if isinstance(custom_stages, dict) else None)
    stage_ids = list(STAGE_ORDER) if stage_param == 'all' else [stage_param if stage_param in STAGE_DEFS else 'final']

    overrides = {}
    if isinstance(pack.get('overrides'), dict):
        overrides.update(pack['overrides'])
    if isinstance(request.get('overrides'), dict):
        overrides.update(request['overrides'])

    jobs: list[dict[str, Any]] = []
    stage_meta: dict[str, dict[str, Any]] = {}

    for s_idx, sid in enumerate(stage_ids):
        st = plan['stages'][sid]
        stage_check = studio_build_pack.validate_build_rules(
            {'schema_version': root_source_version if root_source_version == 2 else 1, 'pieces': st['pieces']},
            pop_cap=STAGE_DEFS[sid]['pop_cap'],
            allow_empty=False,
            check_star_pool=True,
        )
        if not stage_check['ok']:
            raise RuleValidationError(
                [f'{STAGE_DEFS[sid]["label"]}阶段{e}' for e in stage_check['errors']],
                stage_check['codes'],
            )
        parsed_st = stage_check['parsed']
        u_entries = parsed_st['units']
        techs_a = parsed_st['loose_techs']
        items_a = parsed_st['loose_items']
        stage_meta[sid] = {'unit_count': len(u_entries), 'loadout_source': parsed_st['loadout_source']}

        # Match real bot opponent team population fairly against stage standard pop
        stage_min_pop = STAGE_DEFS[sid]['recommended_pop']
        opp_pop_target = max(stage_min_pop, len(u_entries))

        opps = _select_stage_opponents(sid, opponent_filter, battles_per_stage, seed)
        for i, opp in enumerate(opps):
            b_seed = seed + s_idx * 1000 + i
            terrain = SIM_TERRAINS[(b_seed + i) % len(SIM_TERRAINS)]
            opp_units = opp['units'][:opp_pop_target]
            jobs.append({
                'match_id': f'{sid}_{b_seed}',
                'stage': sid,
                'seed': b_seed,
                'terrain': terrain,
                'source_version': root_source_version,
                'team_a': [
                    {
                        'ref': u['ref'],
                        'final': u['final'],
                        'name': u['name'],
                        'star': u['star'],
                        'route': u.get('route'),
                        'technique': u.get('technique'),
                        'item': u.get('item'),
                        'pos': u.get('pos'),
                    }
                    for u in u_entries
                ],
                'techs_a': techs_a,
                'items_a': items_a,
                'team_b': opp_units,
                'opponent_label': f"{opp['bot_name']} · {opp['plan_name']} (R{opp['round_no']} Lv{opp['level']})",
                'opponent_archetype': opp['archetype'],
                'opponent_plan_name': opp['plan_name'],
            })

    return stage_ids, stage_meta, jobs, overrides, seed, opponent_filter


def _execute_strength_jobs_parallel(
    jobs: list[dict[str, Any]],
    overrides: dict[str, Any],
    *,
    on_progress: Any = None,
    timeout: float = 40.0,
) -> list[dict[str, Any]]:
    """Run battle jobs across <= 3 isolated subprocess workers with streaming progress and clean teardown."""
    if not jobs:
        return []
    n_workers = min(_MAX_WORKERS, len(jobs))
    shards: list[list[dict[str, Any]]] = [[] for _ in range(n_workers)]
    for idx, j in enumerate(jobs):
        shards[idx % n_workers].append(j)

    results: list[dict[str, Any]] = []
    res_lock = threading.Lock()
    errors: list[str] = []
    procs: list[subprocess.Popen[str]] = []

    def _run_shard(shard: list[dict[str, Any]]) -> None:
        proc = subprocess.Popen(
            [PYTHON_BIN, str(Path(__file__).resolve()), '--sim-worker'],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        with res_lock:
            procs.append(proc)
        try:
            assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
            payload = json.dumps({'jobs': shard, 'overrides': overrides}, ensure_ascii=False)
            proc.stdin.write(payload)
            proc.stdin.close()
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                row = json.loads(line)
                with res_lock:
                    results.append(row)
                    done_count = len(results)
                if on_progress is not None:
                    on_progress(done_count, row['stage'])
            rc = proc.wait(timeout=timeout)
            if rc != 0:
                err_txt = proc.stderr.read().strip()
                with res_lock:
                    errors.append(err_txt or f'worker exited with code {rc}')
        except Exception as exc:  # noqa: BLE001
            with res_lock:
                errors.append(str(exc))
        finally:
            if proc.poll() is None:
                proc.kill()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    pass
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass

    threads = [threading.Thread(target=_run_shard, args=(sh,), daemon=True) for sh in shards if sh]
    for th in threads:
        th.start()
    deadline = time.monotonic() + timeout
    for th in threads:
        rem = max(0.1, deadline - time.monotonic())
        th.join(timeout=rem)

    # Guarantee zero lingering worker processes on timeout/error
    for proc in procs:
        if proc.poll() is None:
            proc.kill()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass

    if errors:
        raise RuntimeError('强度模拟子进程失败：' + '；'.join(errors[:2]))
    return results


def run_strength_sim(request: dict[str, Any]) -> dict[str, Any]:
    """Synchronous convenience entry point (for CLI and unit tests)."""
    t0 = time.perf_counter()
    stage_ids, stage_meta, jobs, overrides, seed, opp_filter = _prepare_strength_jobs(request)
    raw_matches = _execute_strength_jobs_parallel(jobs, overrides)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return _aggregate_strength_results(stage_ids, stage_meta, raw_matches, elapsed_ms, opp_filter, seed)


def start_strength_sim_job(request: dict[str, Any]) -> dict[str, Any]:
    """Launch an async background strength simulation job with live progress polling."""
    stage_ids, stage_meta, jobs, overrides, seed, opp_filter = _prepare_strength_jobs(request)
    job_id = uuid.uuid4().hex[:12]
    total = len(jobs)
    job_state: dict[str, Any] = {
        'ok': True,
        'job_id': job_id,
        'status': 'running',
        'completed': 0,
        'total': total,
        'pct': 0,
        'current_stage': stage_ids[0],
        'stages_requested': stage_ids,
        'started_at': time.perf_counter(),
        'elapsed_ms': 0.0,
        'result': None,
        'error': None,
    }
    with _JOBS_LOCK:
        # Prune oldest finished jobs if cap exceeded
        if len(_JOBS) >= _MAX_JOBS:
            oldest = sorted(_JOBS.items(), key=lambda kv: kv[1]['started_at'])
            for k, _v in oldest[:len(_JOBS) - _MAX_JOBS + 1]:
                _JOBS.pop(k, None)
        _JOBS[job_id] = job_state

    def _runner() -> None:
        t0 = job_state['started_at']

        def _on_prog(done: int, stage_id: str) -> None:
            with _JOBS_LOCK:
                job_state['completed'] = done
                job_state['pct'] = int(round(done / max(1, total) * 100))
                job_state['current_stage'] = stage_id
                job_state['elapsed_ms'] = round((time.perf_counter() - t0) * 1000.0, 1)

        try:
            raw_matches = _execute_strength_jobs_parallel(jobs, overrides, on_progress=_on_prog)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            agg = _aggregate_strength_results(stage_ids, stage_meta, raw_matches, elapsed_ms, opp_filter, seed)
            with _JOBS_LOCK:
                job_state['status'] = 'done'
                job_state['completed'] = total
                job_state['pct'] = 100
                job_state['elapsed_ms'] = round(elapsed_ms, 1)
                job_state['result'] = agg
        except Exception as exc:  # noqa: BLE001
            with _JOBS_LOCK:
                job_state['status'] = 'error'
                job_state['error'] = str(exc)
                job_state['elapsed_ms'] = round((time.perf_counter() - t0) * 1000.0, 1)

    threading.Thread(target=_runner, daemon=True).start()
    return {
        'ok': True,
        'job_id': job_id,
        'status': 'running',
        'completed': 0,
        'total': total,
        'pct': 0,
        'current_stage': stage_ids[0],
    }


def get_strength_sim_job(job_id: str) -> dict[str, Any] | None:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return None
        elapsed = (
            job['elapsed_ms']
            if job['status'] != 'running'
            else round((time.perf_counter() - job['started_at']) * 1000.0, 1)
        )
        return {
            'ok': True,
            'job_id': job['job_id'],
            'status': job['status'],
            'completed': job['completed'],
            'total': job['total'],
            'pct': job['pct'],
            'current_stage': job['current_stage'],
            'elapsed_ms': elapsed,
            'result': job['result'],
            'error': job['error'],
        }


# ------------------------------------------------------------------ CLI
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description='PokeTactics Studio Planner (feasibility, stages, strength sim)')
    ap.add_argument('--sim-worker', action='store_true', help=argparse.SUPPRESS)
    ap.add_argument('cmd', nargs='?', choices=('feasibility', 'stages', 'strength'))
    ap.add_argument('--preset', default='wall_slam_6', help='Preset build id')
    ap.add_argument('--all-3star', action='store_true', help='Force every unit in preset to 3★')
    ap.add_argument('--trials', type=int, default=96)
    ap.add_argument('--battles', type=int, default=18)
    ap.add_argument('--seed', type=int, default=2026)
    args = ap.parse_args(argv)

    if args.sim_worker:
        return _run_sim_worker_main()

    preset = next((p for p in studio_build_graph.PRESET_BUILDS if p['id'] == args.preset), studio_build_graph.PRESET_BUILDS[0])
    pack = copy.deepcopy(preset)
    if args.all_3star:
        for p in pack['pieces']:
            if isinstance(p, dict) and p.get('ref', '').startswith('unit:'):
                p.setdefault('meta', {})['star'] = 3

    if args.cmd == 'feasibility':
        res = estimate_feasibility(pack, trials=args.trials, seed=args.seed)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == 'stages':
        res = generate_staged_plan(pack)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == 'strength':
        res = run_strength_sim({'pack': pack, 'battles_per_stage': args.battles, 'seed': args.seed})
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    ap.print_help()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
