#!/usr/bin/env python3
"""Isolated single-battle playtest runner & CLI for PokeTactics Gameplay Studio (Phase 1).

Executes battles inside a clean child Python subprocess so that overriding
`arena_signatures.SIGNATURES[final]` updates every reader (combat, arena_v3,
moment_specs, trait_view, build_card) cleanly without mutating the parent
server process or any save files.

CLI examples:
  python3 tools/acceptance/playtest.py --spec /tmp/sig68.json --opponent dummy --seed 7 --compare
  python3 tools/acceptance/playtest.py --final 68 --opponent preset:wall_clash --seeds 7,19,42
"""
from __future__ import annotations

import argparse
import copy
import json
import random
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / 'sim', ROOT / 'tools' / 'acceptance', ROOT / 'tools' / 'mockups'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import studio_build_pack  # noqa: E402
import studio_specs  # noqa: E402

PYTHON_BIN = '/usr/bin/python3' if Path('/usr/bin/python3').exists() else sys.executable

DEFAULT_OPPONENT = 'bot:final'

OPPONENTS: dict[str, dict[str, Any]] = {
    'bot:final': {
        'id': 'bot:final',
        'label': '同阶段真实机器人 · 成型（默认 · R22 Lv6）',
        'description': '复用 05 强度模拟同一套成型期真实机器人快照（含星级、道具、技能机与升星路线），结论与强度模拟对齐。',
        'group': 'stage_bot',
        'group_label': '同阶段真实机器人（推荐 · 与强度模拟一致）',
        'mode': 'stage_bot',
        'stage': 'final',
        'size': 6,
        'team_b': None,
        'dummy_mode': False,
        'terrain': None,
        'default': True,
    },
    'bot:mid': {
        'id': 'bot:mid',
        'label': '同阶段真实机器人 · 中期（R12 Lv5）',
        'description': '复用 05 强度模拟中期真实机器人快照，检验中期过渡阵容实战节奏。',
        'group': 'stage_bot',
        'group_label': '同阶段真实机器人（推荐 · 与强度模拟一致）',
        'mode': 'stage_bot',
        'stage': 'mid',
        'size': 5,
        'team_b': None,
        'dummy_mode': False,
        'terrain': None,
    },
    'bot:early': {
        'id': 'bot:early',
        'label': '同阶段真实机器人 · 前期（R5 Lv3）',
        'description': '复用 05 强度模拟前期真实机器人快照，检验前期过渡阵容稳血能力。',
        'group': 'stage_bot',
        'group_label': '同阶段真实机器人（推荐 · 与强度模拟一致）',
        'mode': 'stage_bot',
        'stage': 'early',
        'size': 4,
        'team_b': None,
        'dummy_mode': False,
        'terrain': None,
    },
    'dummy': {
        'id': 'dummy',
        'label': '耐打木桩阵（专注看触发与落空）',
        'description': '高血低攻木桩对手，让你清晰观察连招与条件触发/落空。',
        'group': 'basic',
        'group_label': '基础测试靶子',
        'mode': 'dummy',
        'size': 3,
        'team_b': [9, 76, 242],
        'dummy_mode': True,
        'terrain': 'plain',
    },
    'mirror': {
        'id': 'mirror',
        'label': '镜像对决（双方同阵容）',
        'description': '敌我使用完全一致的阵容与站位，纯净比较改版与原版差异。',
        'group': 'basic',
        'group_label': '基础测试靶子',
        'mode': 'mirror',
        'size': 4,
        'team_b': None,
        'dummy_mode': False,
        'terrain': 'plain',
    },
    'preset:frontline': {
        'id': 'preset:frontline',
        'label': '压力测试 · 标准前排肉阵（全 3★ 预设）',
        'description': '全员 3★ 高强度前排+续航+控制预设，适合极限承压测试（高于同阶段常规机器人）。',
        'group': 'stress_preset',
        'group_label': '压力测试（全 3★ 预设）',
        'mode': 'stress_preset',
        'size': 6,
        'team_b': [76, 59, 31, 242, 40, 171],
        'dummy_mode': False,
        'terrain': 'plain',
    },
    'preset:wall_clash': {
        'id': 'preset:wall_clash',
        'label': '压力测试 · 岩墙阵地战（全 3★ 预设）',
        'description': '全员 3★ 隆隆岩、大钢蛇、怪力岩墙碰撞预设，用于地形与撞墙压力测试。',
        'group': 'stress_preset',
        'group_label': '压力测试（全 3★ 预设）',
        'mode': 'stress_preset',
        'size': 6,
        'team_b': [208, 76, 68, 227, 196, 40],
        'dummy_mode': False,
        'terrain': 'plain',
    },
    'preset:weather_duel': {
        'id': 'preset:weather_duel',
        'label': '压力测试 · 雨晴天气战（全 3★ 预设）',
        'description': '全员 3★ 雨晴天气预设，用于天气争夺与回放压力测试。',
        'group': 'stress_preset',
        'group_label': '压力测试（全 3★ 预设）',
        'mode': 'stress_preset',
        'size': 6,
        'team_b': [272, 196, 130, 59, 26, 3],
        'dummy_mode': False,
        'terrain': 'plain',
    },
    'preset:control_squad': {
        'id': 'preset:control_squad',
        'label': '压力测试 · 控场异常队（全 3★ 预设）',
        'description': '全员 3★ 高频控制与异常预设，用于反打与净化压力测试。',
        'group': 'stress_preset',
        'group_label': '压力测试（全 3★ 预设）',
        'mode': 'stress_preset',
        'size': 6,
        'team_b': [114, 73, 40, 12, 94, 124],
        'dummy_mode': False,
        'terrain': 'swamp',
    },
}

QUICK_ALLIES = [
    {'final': 76, 'name': '隆隆岩', 'role': '立岩墙'},
    {'final': 208, 'name': '大钢蛇', 'role': '岩墙+拉拽'},
    {'final': 40, 'name': '胖可丁', 'role': '睡眠控场'},
    {'final': 12, 'name': '巴大蝶', 'role': '定身掠能'},
    {'final': 114, 'name': '蔓藤怪', 'role': '群定身+破绽'},
    {'final': 272, 'name': '乐天河童', 'role': '下雨加速'},
    {'final': 196, 'name': '太阳伊布', 'role': '放晴+破绽'},
    {'final': 171, 'name': '电灯怪', 'role': '破绽+充能'},
    {'final': 31, 'name': '尼多后', 'role': '受击铺毒'},
    {'final': 242, 'name': '幸福蛋', 'role': '治疗护盾'},
]


def _family_map() -> dict[int, int]:
    import arena_families as fam
    out: dict[int, int] = {}
    for fid, (_cost, paths) in fam.FAMILIES.items():
        for path in paths:
            out[path[-1]] = fid
    return out


def _make_piece(final: int, star: int = 3, fam_map: dict[int, int] | None = None):
    import arena_families as fam
    fmap = fam_map if fam_map is not None else _family_map()
    if final not in fmap:
        raise ValueError(f'未知角色路线编号：{final}')
    fid = fmap[final]
    eff_star = 1 if fid in fam.RARE else max(1, min(3, int(star)))
    return fam.make_piece(fid, eff_star, final)


def _extract_build_stars(build: Any) -> dict[int, int]:
    """Optional per-unit star map {final: star} extracted from build_pack pieces."""
    raw_items: list[Any] = []
    if isinstance(build, dict) and isinstance(build.get('pieces'), list):
        raw_items = build['pieces']
    elif isinstance(build, list):
        raw_items = build
    stars: dict[int, int] = {}
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        uid = _parse_unit_ref(entry.get('ref'))
        if uid is None:
            continue
        raw_star = entry.get('star')
        if raw_star is None and isinstance(entry.get('meta'), dict):
            raw_star = entry['meta'].get('star')
        if raw_star is not None:
            try:
                stars[uid] = max(1, min(3, int(raw_star)))
            except (TypeError, ValueError):
                pass
    return stars


def _parse_unit_ref(ref: Any) -> int | None:
    if isinstance(ref, int):
        return ref
    if isinstance(ref, dict):
        ref = ref.get('ref', '')
    text = str(ref).strip()
    if text.startswith('unit:'):
        text = text[5:]
    elif text.startswith('sig:'):
        text = text[4:]
    elif ':' in text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _extract_build_pieces(build: Any) -> tuple[list[int], list[str], list[str]]:
    """Extract (unit_finals, technique_ids, item_ids) from a build_pack dict or list."""
    raw_items: list[Any] = []
    if isinstance(build, dict):
        if isinstance(build.get('pieces'), list):
            raw_items = build['pieces']
    elif isinstance(build, list):
        raw_items = build

    units: list[int] = []
    techs: list[str] = []
    items: list[str] = []
    for entry in raw_items:
        ref = entry.get('ref', '') if isinstance(entry, dict) else entry
        if isinstance(ref, int):
            if ref not in units:
                units.append(ref)
            continue
        text = str(ref).strip()
        if text.startswith('technique:'):
            tid = text[10:].strip()
            if tid and tid not in techs:
                techs.append(tid)
        elif text.startswith('item:'):
            iid = text[5:].strip()
            if iid and iid not in items:
                items.append(iid)
        else:
            uid = _parse_unit_ref(text)
            if uid is not None and uid not in units:
                units.append(uid)
    return units, techs, items


def _layout_positions(pieces: list[Any], team: int) -> list[tuple[int, int]]:
    """Deterministic sensible arena positions (melee front, ranged back)."""
    front_cols = [2, 3, 1, 4, 0, 5]
    back_cols = [2, 3, 1, 4, 0, 5]
    front_row = 3 if team == 0 else 2
    mid_row = 4 if team == 0 else 1
    back_row = 5 if team == 0 else 0

    melee = [i for i, p in enumerate(pieces) if int(getattr(p, 'distance', 1) or 1) <= 1]
    ranged = [i for i, p in enumerate(pieces) if int(getattr(p, 'distance', 1) or 1) > 1]
    coords: dict[int, tuple[int, int]] = {}
    used: set[tuple[int, int]] = set()

    def take(row_order: list[int], cols: list[int]) -> tuple[int, int]:
        for r in row_order:
            for c in cols:
                if (c, r) not in used:
                    used.add((c, r))
                    return (c, r)
        return (0, front_row)

    for idx in melee:
        coords[idx] = take([front_row, mid_row, back_row], front_cols)
    for idx in ranged:
        coords[idx] = take([back_row, mid_row, front_row], back_cols)
    return [coords[i] for i in range(len(pieces))]


def _resolve_teams(
    focus_final: int,
    opponent_id: str,
    build: Any = None,
    allies: list[Any] | None = None,
    opponent_team: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[int], dict[str, Any], list[str], list[str], int | str]:
    import arena_families as fam
    import arena_signatures as sg
    from data import pokedex

    if opponent_team:
        preset = {
            'id': opponent_id or 'custom_bot',
            'label': '模拟对局回放对手',
            'description': '同阶段真实机器人阵容',
            'mode': 'custom_bot',
            'size': len(opponent_team),
            'team_b': [int(r['final']) for r in opponent_team if isinstance(r, dict) and r.get('final') is not None],
            'dummy_mode': False,
            'terrain': 'plain',
        }
    else:
        preset = OPPONENTS.get(opponent_id)
        if preset is None:
            raise ValueError(f'未知对手预设：{opponent_id}（可选：{", ".join(OPPONENTS)}）')

    fmap = _family_map()
    dex = pokedex()

    def _make_unit_spec(final: int, star: int | None = None) -> dict[str, Any]:
        fid = fmap[final]
        is_rare = fid in fam.RARE
        eff_star = 1 if is_rare else (max(1, min(3, int(star))) if star is not None else 2)
        rec = dex.species_record(final)
        return {
            'ref': f'unit:{final}',
            'final': final,
            'family_id': fid,
            'name': rec.get('name_zh') or str(final),
            'cost': int(fam.FAMILIES[fid][0]),
            'star': eff_star,
            'rare': is_rare,
            'route': None,
            'technique': None,
            'item': None,
            'pos': None,
        }

    parsed = studio_build_pack.parse_build_pack(build, default_star=2)
    team_a_specs: list[dict[str, Any]] = list(parsed['units'])
    build_techs: list[str] = list(parsed['loose_techs'])
    build_items: list[str] = list(parsed['loose_items'])
    source_version = parsed['source_version']
    explicit_build = len(team_a_specs) > 0
    seen_finals = {u['final'] for u in team_a_specs}

    if not explicit_build and focus_final in fmap and focus_final not in seen_finals:
        team_a_specs.insert(0, _make_unit_spec(focus_final, star=2))
        seen_finals.add(focus_final)

    if allies:
        for item in allies:
            fid_final = _parse_unit_ref(item)
            if fid_final is not None and fid_final in fmap and fid_final not in seen_finals:
                team_a_specs.append(_make_unit_spec(fid_final, star=2))
                seen_finals.add(fid_final)

    # When the caller explicitly passes a multi-unit build (e.g. from Build Canvas),
    # respect that exact roster instead of silently padding unrelated fillers.
    if not explicit_build:
        desired = preset['size']
        if len(team_a_specs) < desired:
            card = sg.build_card(focus_final)
            for p in (card.get('partners') if card else []) or []:
                fid_final = int(p['final'])
                if fid_final in fmap and fid_final not in seen_finals:
                    team_a_specs.append(_make_unit_spec(fid_final, star=2))
                    seen_finals.add(fid_final)
                if len(team_a_specs) >= desired:
                    break
        for fallback in (76, 40, 242, 59, 171, 26):
            if len(team_a_specs) >= desired:
                break
            if fallback in fmap and fallback not in seen_finals:
                team_a_specs.append(_make_unit_spec(fallback, star=2))
                seen_finals.add(fallback)

    team_a_specs = team_a_specs[:9]
    if not team_a_specs:
        team_a_specs = [_make_unit_spec(focus_final, star=2)]

    if opponent_id == 'mirror' and not opponent_team:
        team_b = [u['final'] for u in team_a_specs]
    elif preset.get('team_b') is not None:
        team_b = list(preset['team_b'])
    else:
        team_b = []
    return team_a_specs, team_b, preset, build_techs, build_items, source_version


def _control_label(unit: Any, t: float) -> str:
    eps = 1e-9
    labels = []
    if getattr(unit, 'stun_until', 0.0) > t + eps:
        labels.append('眩晕')
    if getattr(unit, 'root_until', 0.0) > t + eps:
        labels.append('定身')
    if getattr(unit, 'taunt_until', 0.0) > t + eps:
        labels.append('嘲讽')
    st = getattr(unit, '_st', None)
    debuff = getattr(st, 'debuff', None) if st is not None else None
    if debuff in ('sleep', 'freeze', 'para'):
        labels.append(studio_specs.STATUS_LABELS.get(debuff, debuff))
    return '、'.join(labels) if labels else '受控'


def _block_reason(battle: Any, owner: Any, target: Any) -> str:
    import arena_engines as eng
    step = eng._step(target.pos, owner.pos)
    if step is None:
        return '同格阻挡'
    ahead = (target.pos[0] + step[0], target.pos[1] + step[1])
    if ahead in eng.walls(battle):
        return f'岩墙({ahead[0]},{ahead[1]})'
    if not (0 <= ahead[0] < battle.cols and 0 <= ahead[1] < battle.rows):
        return '棋盘边界'
    blocker = next((u for u in battle.units if u.alive and u.pos == ahead), None)
    if blocker is not None:
        return f'单位·{blocker.piece.name}'
    return '地形阻挡'


def _inspect_conditions(battle: Any, owner: Any, ctx: dict[str, Any], t: float) -> tuple[bool, list[str]]:
    import arena_v3

    target = ctx.get('target') or ctx.get('patient')
    reasons: list[str] = []
    all_ok = True
    for cond in owner.kw_sig['cond']:
        kind = cond[0]
        if kind == 'basic':
            ok = bool(ctx.get('basic'))
            reasons.append('仅普攻 ✓' if ok else '仅普攻 ✗（本次为技能命中，非普攻）')
            all_ok = all_ok and ok
            continue
        if kind == 'adjacent':
            attacker = ctx.get('attacker')
            if attacker is None:
                reasons.append('攻击者邻格 ✗（无攻击者上下文）')
                all_ok = False
            else:
                dist = arena_v3._dist(owner, attacker)
                ok = dist == 1
                reasons.append(f'攻击者邻格 ✓（距离 1）' if ok else f'攻击者邻格 ✗（距离 {dist}，需相邻）')
                all_ok = all_ok and ok
            continue
        if target is None or not target.alive:
            reasons.append('目标有效 ✗（目标为空或已倒下）')
            all_ok = False
            continue
        if kind == 'blocked':
            knock = battle._knock_cell(target, owner.pos)
            ok = knock is None
            if ok:
                reasons.append(f'身后被挡 ✓（{_block_reason(battle, owner, target)}）')
            else:
                reasons.append(f'身后被挡 ✗（身后空格 {knock} 可击退）')
            all_ok = all_ok and ok
        elif kind == 'blocked_or_controlled':
            knock = battle._knock_cell(target, owner.pos)
            ctrl = arena_v3.controlled(target, t)
            ok = (knock is None) or ctrl
            if ok:
                parts = []
                if ctrl:
                    parts.append(_control_label(target, t))
                if knock is None:
                    parts.append(f'身后被{_block_reason(battle, owner, target)}挡住')
                reasons.append(f'身后被挡或受控 ✓（{" + ".join(parts)}）')
            else:
                reasons.append(f'身后被挡或受控 ✗（未受控且身后空格 {knock} 可击退）')
            all_ok = all_ok and ok
        elif kind == 'marks':
            mark, req = cond[1], cond[2]
            cur = int(target.kw_marks.get(mark, 0))
            mlbl = studio_specs.MARK_LABELS.get(mark, mark)
            ok = cur >= req
            reasons.append(
                f'〔{mlbl}〕≥{req} 层 ✓（当前 {cur} 层）'
                if ok else f'〔{mlbl}〕≥{req} 层 ✗（当前 {cur} 层，差 {req - cur} 层）'
            )
            all_ok = all_ok and ok
        elif kind == 'controlled':
            ok = arena_v3.controlled(target, t)
            reasons.append(
                f'目标受控 ✓（{_control_label(target, t)}）'
                if ok else '目标受控 ✗（当前无控制状态）'
            )
            all_ok = all_ok and ok
        elif kind == 'exposed':
            ok = arena_v3.vulnerable(target, t)
            reasons.append('目标带〔破绽〕 ✓' if ok else '目标带〔破绽〕 ✗（当前无破绽）')
            all_ok = all_ok and ok
        elif kind == 'para':
            debuff = getattr(getattr(target, '_st', None), 'debuff', None)
            ok = debuff == 'para'
            reasons.append(
                '目标麻痹 ✓' if ok else f'目标麻痹 ✗（当前异常：{studio_specs.STATUS_LABELS.get(debuff, debuff or "无")}）'
            )
            all_ok = all_ok and ok
        elif kind == 'shocked':
            cur = int(target.kw_marks.get('shock', 0))
            debuff = getattr(getattr(target, '_st', None), 'debuff', None)
            ok = cur > 0 or debuff == 'para'
            reasons.append(
                f'带〔感电〕或麻痹 ✓（感电 {cur} 层{" + 麻痹" if debuff == "para" else ""}）'
                if ok else '带〔感电〕或麻痹 ✗（感电 0 层且未麻痹）'
            )
            all_ok = all_ok and ok
        elif kind == 'energy_le':
            req = cond[1]
            cur = int(target.energy)
            ok = cur <= req
            reasons.append(
                f'目标能量 ≤{req} ✓（当前 {cur}）'
                if ok else f'目标能量 ≤{req} ✗（当前 {cur}，高出 {cur - req}）'
            )
            all_ok = all_ok and ok
        elif kind == 'hp_le':
            req = cond[1]
            pct = target.hp / max(1, target.max_hp)
            ok = target.hp <= target.max_hp * req
            reasons.append(
                f'目标生命 ≤{int(round(req * 100))}% ✓（当前 {pct * 100:.0f}%）'
                if ok else f'目标生命 ≤{int(round(req * 100))}% ✗（当前 {pct * 100:.0f}%）'
            )
            all_ok = all_ok and ok
        elif kind == 'full':
            ok = target.hp >= target.max_hp
            reasons.append(
                '目标满生命 ✓' if ok else f'目标满生命 ✗（当前 {target.hp}/{target.max_hp}）'
            )
            all_ok = all_ok and ok
    return all_ok, reasons


def _sim_to_presentation(timeline: Any, sim_t: float) -> float:
    """Map simulation timestamp t -> presentation timestamp pt using AnimationTimeline."""
    if timeline is None or not getattr(timeline, 'events', None):
        return round(float(sim_t), 3)
    pairs = []
    src_map = getattr(timeline, 'source_index_by_event', {})
    src_events = getattr(timeline, 'source_events', [])
    for ev in timeline.events:
        idx = src_map.get(id(ev))
        if idx is not None and idx < len(src_events):
            pairs.append((float(src_events[idx][0]), float(ev[0])))
    if not pairs:
        return round(float(sim_t), 3)
    pairs.sort(key=lambda p: p[0])
    if sim_t <= pairs[0][0]:
        return round(pairs[0][1], 3)
    for (s0, p0), (s1, p1) in zip(pairs, pairs[1:]):
        if s0 <= sim_t <= s1:
            if abs(s1 - s0) < 1e-9:
                return round(p0, 3)
            k = (sim_t - s0) / (s1 - s0)
            return round(p0 + (p1 - p0) * k, 3)
    return round(min(float(timeline.duration), pairs[-1][1] + max(0.0, sim_t - pairs[-1][0])), 3)


def _compute_highlights(
    battle: Any,
    trace: list[dict[str, Any]],
    focus_key: str,
    winner: Any,
) -> dict[str, Any]:
    focus_rows = [row for row in trace if row['key'] == focus_key and row.get('team', 0) == 0]
    fired_rows = [row for row in focus_rows if row['result'] == 'fired']
    miss_rows = [row for row in focus_rows if row['result'] == 'miss']
    cd_rows = [row for row in focus_rows if row['result'] == 'cooldown']
    limit_rows = [row for row in focus_rows if row['result'] == 'limit']

    first_fire = fired_rows[0]['t'] if fired_rows else None
    sig_damage = 0
    biggest_hit = 0
    for row in fired_rows:
        dmg = int((row.get('out') or {}).get('damage', 0) or 0)
        sig_damage += dmg
        if dmg > biggest_hit:
            biggest_hit = dmg

    # Max chain depth: max number of Team 0 signature/reaction procs within any 1.0s sliding window
    chain_times = sorted(
        row['t']
        for row in trace
        if row['result'] in ('fired', 'reaction') and row.get('team', 0) == 0
    )
    chain_max = 0
    left = 0
    for right, tr in enumerate(chain_times):
        while tr - chain_times[left] > 1.0 + 1e-9:
            left += 1
        chain_max = max(chain_max, right - left + 1)

    # Team 0 total damage dealt (attack + cast + indirect effects recorded on Team 1 HP loss)
    team_damage = 0
    for u in battle.units:
        if u.team == 1:
            team_damage += max(0, int(u.max_hp) - max(0, int(u.hp)))
    # Also sum ledger damage for team 0 as floor in case of healing
    ledger_dmg = sum(
        int(row.get('damage', 0) or 0) for row in battle.fx.ledger.view(0)
    )
    team_damage = max(team_damage, ledger_dmg, sig_damage)
    share = round(min(1.0, sig_damage / team_damage), 4) if team_damage > 0 else 0.0

    return {
        'first_fire': round(float(first_fire), 3) if first_fire is not None else None,
        'fires': len(fired_rows),
        'misses': len(miss_rows),
        'cooldown_skips': len(cd_rows),
        'limit_skips': len(limit_rows),
        'biggest_hit': biggest_hit,
        'chain_max': chain_max,
        'share_of_damage': share,
        'sig_damage': sig_damage,
        'team_damage': team_damage,
        'winner': winner,
        'battle_duration': round(float(getattr(battle, 'duration', 0.0)), 3),
    }


def _compute_focus_diagnostics(
    battle: Any,
    trace: list[dict[str, Any]],
    focus_key: str,
    focus_final: int | None,
) -> dict[str, Any]:
    """Compute actionable diagnostic summary for the focus mechanic (especially when fires == 0, P0-4)."""
    from data import pokedex

    dex = pokedex()
    focus_name = focus_key
    if focus_final is not None:
        rec = dex.species_record(focus_final)
        focus_name = rec.get('name_zh') or focus_key

    battle_duration = round(float(getattr(battle, 'duration', 0.0)), 3)
    focus_unit = next(
        (u for u in battle.units if u.team == 0 and getattr(u, 'kw_sig_key', None) == focus_key),
        None,
    )
    focus_rows = [row for row in trace if row['key'] == focus_key and row.get('team', 0) == 0]
    fired_rows = [row for row in focus_rows if row['result'] == 'fired']
    miss_rows = [row for row in focus_rows if row['result'] == 'miss']
    cd_rows = [row for row in focus_rows if row['result'] == 'cooldown']
    limit_rows = [row for row in focus_rows if row['result'] == 'limit']
    other_events_count = len(trace) - len(focus_rows)

    if focus_unit is None:
        return {
            'focus_key': focus_key,
            'focus_final': focus_final,
            'focus_name': focus_name,
            'battle_name': None,
            'in_team': False,
            'fires': len(fired_rows),
            'misses': len(miss_rows),
            'cooldown_skips': len(cd_rows),
            'limit_skips': len(limit_rows),
            'survived': False,
            'death_time': None,
            'battle_duration': battle_duration,
            'casts': 0,
            'attacks': 0,
            'final_energy': 0,
            'closest_miss': None,
            'other_events_count': other_events_count,
            'total_trace_count': len(trace),
            'summary': (
                f'当前焦点主角「{focus_name}」不在本场出战阵容中，因此专属机制未参与判定。'
                + (f'本场另有 {other_events_count} 条其他单位/反应/引擎日志，可一键切换查看。' if other_events_count else '')
            ),
        }

    # Exact death time from battle.events ('die', unit_idx)
    death_time: float | None = None
    for ev in battle.events:
        if ev[1] == 'die' and len(ev) >= 3 and ev[2] == focus_unit.idx:
            death_time = round(float(ev[0]), 2)
            break
    survived = bool(focus_unit.alive)
    if not survived and death_time is None:
        death_time = round(battle_duration, 2)

    casts = int(getattr(focus_unit, 'casts', 0) or 0)
    attacks = sum(1 for ev in battle.events if ev[1] == 'attack' and len(ev) > 2 and ev[2] == focus_unit.idx)
    kills = int(getattr(focus_unit, 'kills', 0) or 0)
    final_energy = int(getattr(focus_unit, 'energy', 0) or 0)
    battle_name = focus_unit.piece.name
    unit_disp = f'{focus_name}（{focus_unit.piece.star}★·{battle_name}）' if battle_name != focus_name else f'{focus_name}（{focus_unit.piece.star}★）'

    # Find closest missed condition if focus ever entered condition evaluation
    closest_miss: dict[str, Any] | None = None
    if miss_rows:
        def _miss_rank(row: dict[str, Any]) -> tuple[int, int, float]:
            whys = row.get('why') or []
            failed = [w for w in whys if '✗' in w]
            passed = [w for w in whys if '✓' in w]
            return (len(failed), -len(passed), float(row['t']))

        best_miss = min(miss_rows, key=_miss_rank)
        whys = list(best_miss.get('why') or [])
        closest_miss = {
            't': best_miss['t'],
            'pt': best_miss.get('pt', best_miss['t']),
            'target': best_miss.get('target'),
            'failed': [w for w in whys if '✗' in w] or whys,
            'passed': [w for w in whys if '✓' in w],
            'why': whys,
        }

    surv_text = f'存活全程（{battle_duration:.2f}s）' if survived else f'于 {death_time:.2f}s 阵亡'
    if fired_rows:
        summary = f'{unit_disp} {surv_text}，施法 {casts} 次，专属机制触发 {len(fired_rows)} 次（落空 {len(miss_rows)} 次）。'
    else:
        if closest_miss:
            fail_str = '；'.join(closest_miss['failed'])
            cond_part = f'共进入条件判定并落空 {len(miss_rows)} 次，最接近满足于 {closest_miss["t"]:.2f}s（未通过：{fail_str}）'
        else:
            spec = getattr(focus_unit, 'kw_sig', None) or {}
            trig_on = spec.get('on') or ''
            trig_label = studio_specs.TRIGGERS.get(trig_on, {}).get('label', trig_on or '未知触发')
            if trig_on in ('cast', 'cast_hit', 'on_cast') and casts == 0:
                if not survived and death_time is not None:
                    cond_part = f'未进入条件判定：在 {death_time:.2f}s 阵亡前尚未放出本命技能（施法 0 次，阵亡时能量 {final_energy}/100）'
                else:
                    cond_part = f'未进入条件判定：本场施法 0 次（结束时能量 {final_energy}/100）'
            elif trig_on in ('hit', 'basic', 'on_hit', 'on_basic') and attacks == 0:
                cond_part = '未进入条件判定：本场尚未完成有效普攻（普攻 0 次）'
            elif trig_on in ('kill', 'on_kill') and kills == 0:
                cond_part = '未进入条件判定：本场未达成击杀（击杀 0 次）'
            elif trig_on in ('ally_low', 'guardian', 'on_ally_low'):
                cond_part = f'未进入条件判定：本场未出现满足「{trig_label}」的队友窗口'
            elif trig_on in ('hurt', 'on_damaged'):
                cond_part = f'未进入条件判定：本场未受到触发「{trig_label}」的攻击'
            elif trig_on == 'low':
                cond_part = '未进入条件判定：本场未触发低血阈值窗口'
            elif trig_on == 'heal':
                cond_part = '未进入条件判定：本场未产生可触发的治疗事件'
            elif trig_on == 'knock':
                cond_part = '未进入条件判定：本场未发生击退/位移触发事件'
            else:
                cond_part = f'未进入条件判定：触发时机「{trig_label}」本场未达成'
        summary = f'{unit_disp} 本场触发 0 次：{surv_text}，施法 {casts} 次（普攻 {attacks} 次）；{cond_part}。'

    return {
        'focus_key': focus_key,
        'focus_final': focus_final,
        'focus_name': focus_name,
        'battle_name': battle_name,
        'in_team': True,
        'fires': len(fired_rows),
        'misses': len(miss_rows),
        'cooldown_skips': len(cd_rows),
        'limit_skips': len(limit_rows),
        'survived': survived,
        'death_time': death_time,
        'battle_duration': battle_duration,
        'casts': casts,
        'attacks': attacks,
        'final_energy': final_energy,
        'closest_miss': closest_miss,
        'other_events_count': other_events_count,
        'total_trace_count': len(trace),
        'summary': summary,
    }


def _run_single_in_process(
    team_a_specs: list[dict[str, Any]],
    team_b_finals: list[int],
    *,
    seed: int,
    focus_key: str,
    focus_final: int | None,
    preset: dict[str, Any],
    terrain: str | None = None,
    weather: str | None = None,
    ruleset: str = 'arena_v4',
    include_script: bool = True,
    team_a_techs: list[str] | None = None,
    team_a_items: list[str] | None = None,
    source_version: int | str = 2,
    opponent_team: list[dict[str, Any]] | None = None,
    opponent_archetype: str = 'all',
    use_formation: bool = True,
) -> dict[str, Any]:
    """Run one seeded battle with read-only _sig_fire/_sig_cond probes installed."""
    import arena_depth
    import arena_keywords as kw
    import arena_v3
    import battle_script
    import combat
    import demo
    import studio_build_planner
    from render_battle_gif import BattleAnimation

    t_start = time.perf_counter()
    fmap = _family_map()

    # Resolve stage-bot opponent snapshot (P0-3: aligned with 05 Strength Simulation)
    eff_opponent_team = opponent_team
    use_terrain = terrain or preset.get('terrain') or 'plain'
    opponent_info: dict[str, Any] = {
        'id': preset['id'],
        'label': preset['label'],
        'mode': preset.get('mode') or ('custom_bot' if opponent_team else 'preset'),
        'terrain': use_terrain,
    }

    if not eff_opponent_team and preset.get('mode') == 'stage_bot':
        stage_id = str(preset.get('stage') or 'final')
        resolved_bot = studio_build_planner.resolve_stage_bot_opponent(
            stage_id,
            seed,
            archetype_filter=opponent_archetype or 'all',
            team_a_size=len(team_a_specs),
            terrain_override=terrain,
        )
        eff_opponent_team = resolved_bot['units']
        use_terrain = resolved_bot['terrain']
        opponent_info = {
            'id': preset['id'],
            'label': resolved_bot['label'],
            'mode': 'stage_bot',
            'stage': resolved_bot['stage'],
            'stage_label': resolved_bot['stage_label'],
            'archetype': resolved_bot['archetype'],
            'bot_name': resolved_bot['bot_name'],
            'plan_name': resolved_bot['plan_name'],
            'round_no': resolved_bot['round_no'],
            'level': resolved_bot['level'],
            'terrain': use_terrain,
            'units': eff_opponent_team,
        }
    elif eff_opponent_team:
        opponent_info['units'] = eff_opponent_team

    # Build Team B FIRST so arena_depth.formation(comp_a, ..., opponent=comp_b) matches Strength Sim bit-for-bit
    learned_b: list[str | None] | None = None
    if eff_opponent_team:
        comp_b: list[Any] = []
        lb_list: list[str | None] = []
        for row in eff_opponent_team:
            if not isinstance(row, dict) or row.get('final') is None:
                continue
            bfinal = int(row['final'])
            if bfinal not in fmap:
                continue
            bpiece = _make_piece(bfinal, int(row.get('star', 1)), fmap)
            if row.get('skill_mods'):
                bpiece.skill_mods = tuple(row['skill_mods'])
            comp_b.append((bpiece, row['item']) if row.get('item') else bpiece)
            lb_list.append(row.get('technique'))
        if any(lb_list):
            learned_b = lb_list
    else:
        comp_b = [_make_piece(f, 3, fmap) for f in team_b_finals]

    # Resolve Team A with v2 unit-level bindings first, then v1 loose fallback & drop audit (P0-1)
    loadout = studio_build_pack.resolve_team_loadout(
        team_a_specs,
        loose_techs=team_a_techs,
        loose_items=team_a_items,
        ruleset=ruleset,
        enable_routes=True,
        source_version=source_version,
        terrain=use_terrain,
        comp_b=comp_b,
        use_formation=use_formation,
    )
    comp_a = loadout['comp_a']
    learned_a = loadout['learned_a']
    pos_a = loadout['positions_a']

    climate = [(weather, 0.0)] if weather else [('calm', 0.0)]

    if use_formation:
        pos_b = arena_depth.formation(comp_b, 1, use_terrain, opponent=comp_a, ruleset=ruleset)
    else:
        pos_b = _layout_positions(comp_b, 1)

    battle = combat.Battle(
        comp_a,
        comp_b,
        random.Random(seed),
        layout='back',
        ruleset=ruleset,
        stat_mode='budget_v1',
        learned_a=learned_a,
        learned_b=learned_b,
        arena_teams=[[], []],
        arena_terrain=use_terrain,
        arena_climate=climate,
        positions_a=pos_a,
        positions_b=pos_b,
    )

    if preset.get('dummy_mode'):
        # Training dummy mode (like arena_preview_scene): sturdy high-HP targets with gentle attacks
        # so combos can cycle several times cleanly.
        for u in battle.units:
            if u.team == 1:
                u.max_hp = int(u.max_hp * 2.4)
                u.hp = u.max_hp
                u.attack = max(12, int(u.attack * 0.45))
                u.sp_attack = max(12, int(u.sp_attack * 0.45))

    trace: list[dict[str, Any]] = []
    orig_sig_fire = arena_v3._sig_fire
    orig_sig_apply = arena_v3._sig_apply
    orig_sig_guardian = arena_v3._sig_guardian
    orig_sig_factors = arena_v3._sig_factors

    applied_log: list[dict[str, Any]] = []

    def probed_sig_apply(b, owner, victim, fx, ctx, t, totals):
        before = dict(totals)
        ok = orig_sig_apply(b, owner, victim, fx, ctx, t, totals)
        if ok:
            delta = {k: totals[k] - before[k] for k in totals if totals[k] > before[k]}
            applied_log.append({
                'do': fx[0],
                'target': victim.piece.name,
                'delta': delta,
            })
        return ok

    def probed_sig_fire(b, owner, ctx, t, key=None):
        spec = owner.kw_sig
        trig_on = spec['on']
        trig_label = studio_specs.TRIGGERS.get(trig_on, {}).get('label', trig_on)
        target = ctx.get('target') or ctx.get('patient') or ctx.get('attacker') or ctx.get('recipient')
        target_name = target.piece.name if target is not None else None
        target_idx = int(target.idx) if target is not None else None

        # Check ready status before firing
        if not arena_v3._sig_ready(owner, t, key):
            if spec['limit'] is not None and owner.kw_sig_uses >= spec['limit']:
                trace.append({
                    't': round(float(t), 3),
                    'src': owner.piece.name,
                    'src_idx': int(owner.idx),
                    'team': int(owner.team),
                    'key': owner.kw_sig_key,
                    'name': spec['name'],
                    'result': 'limit',
                    'target': target_name,
                    'target_idx': target_idx,
                    'why': [f'{trig_label} ✓', f'每战上限已满 ✗（已用 {owner.kw_sig_uses}/{spec["limit"]} 次）'],
                })
            else:
                slot = key if spec['cd_target'] else None
                rem = max(0.0, owner.kw_sig_cd.get(slot, 0.0) - t)
                trace.append({
                    't': round(float(t), 3),
                    'src': owner.piece.name,
                    'src_idx': int(owner.idx),
                    'team': int(owner.team),
                    'key': owner.kw_sig_key,
                    'name': spec['name'],
                    'result': 'cooldown',
                    'target': target_name,
                    'target_idx': target_idx,
                    'why': [f'{trig_label} ✓', f'冷却中 ✗（剩余 {rem:.2f}s）'],
                })
            return False

        cond_ok, cond_reasons = _inspect_conditions(b, owner, ctx, t)
        if not cond_ok:
            # Delegate to original so exact engine behavior is preserved
            orig_sig_fire(b, owner, ctx, t, key=key)
            trace.append({
                't': round(float(t), 3),
                'src': owner.piece.name,
                'src_idx': int(owner.idx),
                'team': int(owner.team),
                'key': owner.kw_sig_key,
                'name': spec['name'],
                'result': 'miss',
                'target': target_name,
                'target_idx': target_idx,
                'why': [f'{trig_label} ✓', *cond_reasons],
            })
            return False

        applied_log.clear()
        fired = orig_sig_fire(b, owner, ctx, t, key=key)
        if fired:
            out_summary: dict[str, Any] = {}
            effects_desc = []
            for item in applied_log:
                elbl = studio_specs.EFFECTS.get(item['do'], {}).get('label', item['do'])
                effects_desc.append(f'{elbl}→{item["target"]}')
                for dk, dv in item['delta'].items():
                    out_summary[dk] = out_summary.get(dk, 0) + int(dv)
            if effects_desc:
                out_summary['effects'] = effects_desc
            entry: dict[str, Any] = {
                't': round(float(t), 3),
                'src': owner.piece.name,
                'src_idx': int(owner.idx),
                'team': int(owner.team),
                'key': owner.kw_sig_key,
                'name': spec['name'],
                'result': 'fired',
                'target': target_name or (applied_log[0]['target'] if applied_log else None),
                'target_idx': target_idx,
                'why': [f'{trig_label} ✓', *cond_reasons] if cond_reasons else [f'{trig_label} ✓（无条件）'],
            }
            if out_summary:
                entry['out'] = out_summary
            trace.append(entry)
        else:
            trace.append({
                't': round(float(t), 3),
                'src': owner.piece.name,
                'src_idx': int(owner.idx),
                'team': int(owner.team),
                'key': owner.kw_sig_key,
                'name': spec['name'],
                'result': 'miss',
                'target': target_name,
                'target_idx': target_idx,
                'why': [f'{trig_label} ✓', *cond_reasons, '效果未生效 ✗（无合法目标或目标免疫）'],
            })
        return fired

    def probed_sig_guardian(b, unit, t):
        before_uses = {u.idx: u.kw_sig_uses for u in b.units if getattr(u, 'kw_sig', None)}
        saved = orig_sig_guardian(b, unit, t)
        if saved:
            for u in b.units:
                if getattr(u, 'kw_sig', None) and u.kw_sig_uses > before_uses.get(u.idx, 0):
                    frac = u.kw_sig['fx'][0][1]
                    trace.append({
                        't': round(float(t), 3),
                        'src': u.piece.name,
                        'src_idx': int(u.idx),
                        'team': int(u.team),
                        'key': u.kw_sig_key,
                        'name': u.kw_sig['name'],
                        'result': 'fired',
                        'target': unit.piece.name,
                        'target_idx': int(unit.idx),
                        'why': ['守护挺身 ✓（2 格内队友受致命伤）'],
                        'out': {'shield': int(unit.max_hp * frac)},
                    })
                    break
        return saved

    def probed_sig_factors(b, attacker, target, move, t):
        rows = orig_sig_factors(b, attacker, target, move, t)
        for team, _src, key, mult in rows:
            if not key.startswith('sig:'):
                continue
            actor = attacker if getattr(attacker, 'kw_sig_key', None) == key else target
            spec = getattr(actor, 'kw_sig', None)
            if spec and spec['on'] == 'passive':
                trace.append({
                    't': round(float(t), 3),
                    'src': actor.piece.name,
                    'src_idx': int(actor.idx),
                    'team': int(team),
                    'key': key,
                    'name': spec['name'],
                    'result': 'fired',
                    'target': target.piece.name if actor is attacker else attacker.piece.name,
                    'target_idx': int(target.idx if actor is attacker else attacker.idx),
                    'why': [f'被动触发 ✓（倍率 ×{mult:.2f}）'],
                    'out': {'multiplier': round(float(mult), 2)},
                })
        return rows

    arena_v3._sig_apply = probed_sig_apply
    arena_v3._sig_fire = probed_sig_fire
    arena_v3._sig_guardian = probed_sig_guardian
    arena_v3._sig_factors = probed_sig_factors
    try:
        outcome = battle.run()
    finally:
        arena_v3._sig_apply = orig_sig_apply
        arena_v3._sig_fire = orig_sig_fire
        arena_v3._sig_guardian = orig_sig_guardian
        arena_v3._sig_factors = orig_sig_factors

    t_sim = time.perf_counter()

    # Append universal reactions & arena_v4 engine events (rock walls, collisions, weather)
    # into trace so clicking any edge in the synergy graph filters matching battle events cleanly.
    by_idx = {u.idx: u for u in battle.units}
    kw_to_tok = {
        'burn': '层:burn', 'toxin': '层:toxin', 'shock': '层:shock', 'frost': '层:frost',
        'exposed': '破绽', 'daunt': '威压', 'control': '受控', 'impact': '位移',
        'field': '场地', 'charge': '充能', 'echo': '回响', 'drain': '低能量',
        'shield': '护盾', 'heal': '治疗', 'retaliate': '反伤', 'combo': '连段',
        'spread': '溅射', 'last_stand': '掉血',
    }
    for ev in battle.events:
        if ev[1] == 'effect' and len(ev) >= 6 and isinstance(ev[5], dict):
            payload = ev[5]
            if payload.get('source') == 'reaction':
                rkey = str(ev[4])
                rshort = rkey[9:] if rkey.startswith('reaction_') else rkey
                rdef = kw.REACTIONS.get(rshort, {})
                rname = rdef.get('name', payload.get('label') or rshort)
                src_u = by_idx.get(ev[2])
                tgt_u = by_idx.get(ev[3])
                out_info: dict[str, Any] = {
                    'tokens': [kw_to_tok.get(k, k) for k in rdef.get('keys', ())],
                }
                if payload.get('value'):
                    out_info[payload.get('kind') or 'value'] = payload['value']
                entry = {
                    't': round(float(ev[0]), 3),
                    'src': src_u.piece.name if src_u else '反应',
                    'src_idx': int(src_u.idx) if src_u else 0,
                    'team': int(payload.get('team', src_u.team if src_u else 0)),
                    'key': f'reaction:{rshort}',
                    'name': f'✸{rname}',
                    'result': 'reaction',
                    'target': tgt_u.piece.name if tgt_u else None,
                    'target_idx': int(tgt_u.idx) if tgt_u else None,
                    'why': [f'反应触发 ✸ {rname}'],
                    'out': out_info,
                }
                trace.append(entry)
            elif str(ev[4]).startswith('engine_collision'):
                src_u = by_idx.get(ev[2])
                tgt_u = by_idx.get(ev[3])
                kind_lbl = payload.get('label') or '撞墙'
                is_wall = str(ev[4]) == 'engine_collision_wall'
                toks = ['岩墙', '被挡住', '位移', '受控'] if is_wall else ['被挡住', '位移', '受控']
                out_c: dict[str, Any] = {'tokens': toks}
                if payload.get('value'):
                    out_c['damage'] = int(payload['value'])
                trace.append({
                    't': round(float(ev[0]), 3),
                    'src': src_u.piece.name if src_u else '引擎',
                    'src_idx': int(src_u.idx) if src_u else 0,
                    'team': int(payload.get('team', src_u.team if src_u else 0)),
                    'key': f'engine:{ev[4]}',
                    'name': f'引擎·{kind_lbl}',
                    'result': 'reaction',
                    'target': tgt_u.piece.name if tgt_u else None,
                    'target_idx': int(tgt_u.idx) if tgt_u else None,
                    'why': [f'撞墙引擎 ✓（{kind_lbl}）'],
                    'out': out_c,
                })
        elif ev[1] == 'field_effect' and len(ev) >= 7 and ev[4] == 'rock_wall' and ev[5] == 'place':
            src_u = by_idx.get(ev[2])
            tgt_u = by_idx.get(ev[3])
            cells = ev[6].get('cells') if isinstance(ev[6], dict) else []
            trace.append({
                't': round(float(ev[0]), 3),
                'src': src_u.piece.name if src_u else '岩墙',
                'src_idx': int(src_u.idx) if src_u else 0,
                'team': int(src_u.team) if src_u else 0,
                'key': 'engine:rock_wall',
                'name': '引擎·立岩墙',
                'result': 'fired',
                'target': tgt_u.piece.name if tgt_u else None,
                'target_idx': int(tgt_u.idx) if tgt_u else None,
                'why': [f'提供〔岩墙〕/〔被挡住〕✓{f" 格{cells[0]}" if cells else ""}'],
                'out': {'tokens': ['岩墙', '被挡住']},
            })
        elif ev[1] == 'tactical_effect' and len(ev) >= 6 and ev[4] == 'weather_start' and isinstance(ev[5], dict):
            wname = ev[5].get('weather')
            if wname in ('rain', 'sun'):
                src_u = by_idx.get(ev[2])
                wtok = '下雨' if wname == 'rain' else '放晴'
                trace.append({
                    't': round(float(ev[0]), 3),
                    'src': src_u.piece.name if src_u else '天气',
                    'src_idx': int(src_u.idx) if src_u else 0,
                    'team': int(src_u.team) if src_u else 0,
                    'key': f'engine:weather_{wname}',
                    'name': f'引擎·{wtok}',
                    'result': 'fired',
                    'target': None,
                    'target_idx': None,
                    'why': [f'开启全场〔{wtok}〕窗口 ✓'],
                    'out': {'tokens': [wtok]},
                })

    trace.sort(key=lambda r: (r['t'], 0 if r['result'] != 'reaction' else 1))

    script = None
    timeline = None
    if include_script:
        anim = BattleAnimation([], [], seed, *demo._assets(), battle=battle)
        timeline = anim.timeline
        script = battle_script.build_script(
            anim,
            source={'kind': 'playtest', 'opponent': preset['id'], 'seed': seed, 'focus': focus_key},
            log_formatter=demo._fmt_event,
            battle=battle,
        )
        for row in trace:
            row['pt'] = _sim_to_presentation(timeline, row['t'])

    t_script = time.perf_counter()

    # Count arena_v4 features (rock walls, weather transitions, collisions)
    rock_walls = sum(
        1 for ev in battle.events
        if ev[1] == 'field_effect' and len(ev) > 5 and ev[4] == 'rock_wall' and ev[5] == 'place'
    )
    collisions = sum(
        1 for ev in battle.events
        if ev[1] == 'effect' and len(ev) > 4 and str(ev[4]).startswith('engine_collision')
    )
    weather_changes = []
    if script is not None:
        weather_changes = [w for _, w in script.get('weather', []) if w is not None]
    else:
        for ev in battle.events:
            if ev[1] == 'field_effect' and len(ev) > 5 and ev[4] == 'arena_weather' and isinstance(ev[6], dict):
                nw = ev[6].get('new_weather')
                if nw:
                    weather_changes.append(nw)

    highlights = _compute_highlights(battle, trace, focus_key, outcome.get('winner'))
    focus_diagnostics = _compute_focus_diagnostics(battle, trace, focus_key, focus_final)
    return {
        'script': script,
        'trace': trace,
        'highlights': highlights,
        'focus_diagnostics': focus_diagnostics,
        'actual_loadout': loadout['actual_loadout'],
        'dropped_accessories': loadout['dropped_accessories'],
        'loadout_source': loadout['loadout_source'],
        'opponent_info': opponent_info,
        'arena_features': {
            'rock_walls': rock_walls,
            'weather_changes': weather_changes,
            'collisions': collisions,
        },
        'timing_ms': {
            'sim': round((t_sim - t_start) * 1000.0, 2),
            'script': round((t_script - t_sim) * 1000.0, 2),
            'total': round((t_script - t_start) * 1000.0, 2),
        },
    }


def _execute_worker_request(req: dict[str, Any]) -> dict[str, Any]:
    """Run inside isolated worker subprocess."""
    import arena_signatures as sg

    t0 = time.perf_counter()
    vocab = studio_specs.export_vocab()
    overrides_raw = req.get('overrides') or {}
    if not isinstance(overrides_raw, dict):
        return {'schema_version': 1, 'kind': 'playtest_result', 'ok': False, 'seed': 0,
                'opponent': str(req.get('opponent') or 'dummy'), 'trace': [],
                'highlights': {'first_fire': None, 'fires': 0, 'misses': 0, 'biggest_hit': 0, 'chain_max': 0, 'share_of_damage': 0.0},
                'error': 'overrides 必须为对象'}

    # Validate & compile all overrides BEFORE running any battle
    compiled_overrides: dict[int, dict[str, Any]] = {}
    focus_final: int | None = None
    for ov_key, ov_val in overrides_raw.items():
        if isinstance(ov_val, str):
            spec_doc = json.loads(Path(ov_val).read_text(encoding='utf-8'))
        elif isinstance(ov_val, dict):
            spec_doc = ov_val
        else:
            raise ValueError(f'overrides[{ov_key}] 必须为机制对象或 JSON 路径')
        check = studio_specs.validate_spec(spec_doc, vocab)
        if not check['playable']:
            reasons = check['errors'] + check['proposal_reasons']
            return {
                'schema_version': 1,
                'kind': 'playtest_result',
                'ok': False,
                'game': 'poketactics',
                'seed': int(req.get('seed') or (req.get('seeds') or [7])[0]),
                'opponent': str(req.get('opponent') or 'dummy'),
                'trace': [],
                'highlights': {
                    'first_fire': None, 'fires': 0, 'misses': 0,
                    'biggest_hit': 0, 'chain_max': 0, 'share_of_damage': 0.0,
                },
                'proposal': bool(check['is_proposal']),
                'error': '机制包含未实现或非法积木，无法试玩：' + '；'.join(reasons),
            }
        final = studio_specs.spec_route_final(spec_doc)
        compiled_overrides[final] = studio_specs.compile_signature(spec_doc, vocab, include_fx_meta=True)
        if focus_final is None:
            focus_final = final

    # Resolve focus final
    focus_list = req.get('focus') or []
    if focus_final is None:
        for item in focus_list:
            if isinstance(item, str) and item.startswith('sig:'):
                focus_final = int(item[4:])
                break
    if focus_final is None:
        b_units, _, _ = _extract_build_pieces(req.get('build'))
        if b_units:
            focus_final = b_units[0]
        else:
            focus_final = 68

    focus_key = f'sig:{focus_final}'
    opponent_id = str(req.get('opponent') or DEFAULT_OPPONENT)
    opponent_archetype = str(req.get('opponent_archetype') or 'all')
    compare = str(req.get('compare') or 'baseline')
    include_script = bool(req.get('include_script', True))
    terrain = req.get('terrain')
    weather = req.get('weather')
    ruleset = str(req.get('ruleset') or 'arena_v4')

    seeds_raw = req.get('seeds')
    if isinstance(seeds_raw, list) and seeds_raw:
        seeds = [int(s) for s in seeds_raw]
    else:
        seeds = [int(req.get('seed', 7))]
    for s in seeds:
        if not 0 <= s <= 2**32 - 1:
            raise ValueError(f'种子超出范围 (0..4294967295): {s}')

    # P0-5: Unified legality check BEFORE running any battle
    build_req = req.get('build')
    allies_req = req.get('allies') if isinstance(req.get('allies'), list) else None
    if build_req is not None:
        rule_check = studio_build_pack.validate_build_rules(
            build_req,
            allow_empty=True,
            check_star_pool=True,
            extra_unit_refs=allies_req,
        )
    elif allies_req:
        rule_check = studio_build_pack.validate_build_rules(
            [f'unit:{focus_final}'],
            allow_empty=False,
            check_star_pool=True,
            extra_unit_refs=allies_req,
        )
    else:
        rule_check = {'ok': True, 'errors': []}

    if not rule_check['ok']:
        return {
            'schema_version': 1,
            'kind': 'playtest_result',
            'ok': False,
            'game': 'poketactics',
            'seed': seeds[0],
            'opponent': opponent_id,
            'trace': [],
            'highlights': {
                'first_fire': None, 'fires': 0, 'misses': 0,
                'biggest_hit': 0, 'chain_max': 0, 'share_of_damage': 0.0,
            },
            'rule_errors': rule_check['errors'],
            'error': rule_check['error'],
        }

    opponent_team = req.get('opponent_team') if isinstance(req.get('opponent_team'), list) else None
    # P0-3: Enable arena_depth.formation & star-up routes by default (matching Strength Simulation)
    use_formation = True if req.get('use_formation') is None else bool(req.get('use_formation'))

    team_a_specs, team_b, preset, team_a_techs, team_a_items, source_version = _resolve_teams(
        focus_final,
        opponent_id,
        build=build_req,
        allies=allies_req,
        opponent_team=opponent_team,
    )

    # Save pristine copies so multi-seed runs can cleanly toggle baseline vs overridden SIGNATURES
    original_sigs = {final: copy.deepcopy(sg.SIGNATURES[final]) for final in compiled_overrides if final in sg.SIGNATURES}

    runs = []
    sim_total = 0.0
    script_total = 0.0
    base_total = 0.0
    var_total = 0.0

    for seed in seeds:
        baseline_view = None
        if compare == 'baseline':
            for final, orig in original_sigs.items():
                sg.SIGNATURES[final] = orig
            base_res = _run_single_in_process(
                team_a_specs, team_b, seed=seed, focus_key=focus_key, focus_final=focus_final,
                preset=preset, terrain=terrain, weather=weather, ruleset=ruleset,
                include_script=include_script, team_a_techs=team_a_techs, team_a_items=team_a_items,
                source_version=source_version, opponent_team=opponent_team,
                opponent_archetype=opponent_archetype, use_formation=use_formation,
            )
            base_total += base_res['timing_ms']['total']
            sim_total += base_res['timing_ms']['sim']
            script_total += base_res['timing_ms']['script']
            baseline_view = {
                'script': base_res['script'],
                'trace': base_res['trace'],
                'highlights': base_res['highlights'],
                'arena_features': base_res['arena_features'],
                'focus_diagnostics': base_res['focus_diagnostics'],
            }

        # Apply wholesale SIGNATURES replacement for variant
        for final, comp in compiled_overrides.items():
            sg.SIGNATURES[final] = comp
        var_res = _run_single_in_process(
            team_a_specs, team_b, seed=seed, focus_key=focus_key, focus_final=focus_final,
            preset=preset, terrain=terrain, weather=weather, ruleset=ruleset,
            include_script=include_script, team_a_techs=team_a_techs, team_a_items=team_a_items,
            source_version=source_version, opponent_team=opponent_team,
            opponent_archetype=opponent_archetype, use_formation=use_formation,
        )
        var_total += var_res['timing_ms']['total']
        sim_total += var_res['timing_ms']['sim']
        script_total += var_res['timing_ms']['script']

        runs.append({
            'seed': seed,
            'timing_ms': var_res['timing_ms'],
            'script': var_res['script'],
            'trace': var_res['trace'],
            'highlights': var_res['highlights'],
            'baseline': baseline_view,
            'arena_features': var_res['arena_features'],
            'actual_loadout': var_res['actual_loadout'],
            'dropped_accessories': var_res['dropped_accessories'],
            'loadout_source': var_res['loadout_source'],
            'focus_diagnostics': var_res['focus_diagnostics'],
            'opponent_info': var_res['opponent_info'],
        })

    first = runs[0]
    total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    result: dict[str, Any] = {
        'schema_version': 1,
        'kind': 'playtest_result',
        'ok': True,
        'game': 'poketactics',
        'seed': first['seed'],
        'opponent': opponent_id,
        'compare': compare,
        'timing_ms': {
            'total': total_ms,
            'sim': round(sim_total, 2),
            'script': round(script_total, 2),
            'baseline': round(base_total, 2),
            'variant': round(var_total, 2),
        },
        'script': first['script'],
        'trace': first['trace'],
        'highlights': first['highlights'],
        'baseline': first['baseline'],
        'arena_features': first['arena_features'],
        'actual_loadout': first['actual_loadout'],
        'dropped_accessories': first['dropped_accessories'],
        'loadout_source': first['loadout_source'],
        'focus_diagnostics': first['focus_diagnostics'],
        'opponent_info': first['opponent_info'],
    }
    if len(runs) > 1:
        result['runs'] = runs
    return result


def run_playtest(request: dict[str, Any], *, timeout: int = 45) -> dict[str, Any]:
    """Run a playtest_request in a completely isolated child Python subprocess."""
    payload = json.dumps(request, ensure_ascii=False)
    t0 = time.perf_counter()
    proc = subprocess.run(
        [PYTHON_BIN, str(Path(__file__).resolve()), '--worker'],
        input=payload,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    wall_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f'worker exited with code {proc.returncode}').strip()
        raise RuntimeError(f'试玩子进程失败：{err}')
    result = json.loads(proc.stdout)
    if isinstance(result, dict) and isinstance(result.get('timing_ms'), dict):
        result['timing_ms']['total'] = wall_ms
    return result


def _format_cli_summary(result: dict[str, Any]) -> str:
    if not result.get('ok'):
        return f"✗ 试玩被拒绝：{result.get('error')}\n"
    runs = result.get('runs') or [result]
    lines = [
        f"PokeTactics 试玩靶场 · 对手={result['opponent']} · 总耗时={result.get('timing_ms', {}).get('total', 0):.1f}ms",
    ]
    for run in runs:
        hi = run['highlights']
        b = run.get('baseline')
        bhi = b['highlights'] if b else None
        lines.append(f"\n── 种子 {run['seed']} ──")
        def _ff(v: Any) -> str:
            return f'{v:.2f}s' if isinstance(v, (int, float)) else '—'
        if bhi:
            lines.append(
                f"原版：首触={_ff(bhi['first_fire'])}  触发={bhi['fires']}  落空={bhi['misses']}  "
                f"最大一击={bhi['biggest_hit']}  连锁={bhi['chain_max']}  伤害占比={bhi['share_of_damage']*100:.1f}%"
            )
        lines.append(
            f"改版：首触={_ff(hi['first_fire'])}  触发={hi['fires']}  落空={hi['misses']}  "
            f"最大一击={hi['biggest_hit']}  连锁={hi['chain_max']}  伤害占比={hi['share_of_damage']*100:.1f}%"
        )
        af = run.get('arena_features') or {}
        if af.get('rock_walls') or af.get('weather_changes') or af.get('collisions'):
            lines.append(
                f"战场要素：岩墙={af.get('rock_walls', 0)}  碰撞={af.get('collisions', 0)}  "
                f"天气变化={af.get('weather_changes') or ['无']}"
            )
        for row in run['trace'][:25]:
            icon = {'fired': '✓', 'miss': '✗', 'cooldown': '⏱', 'limit': '⊘', 'reaction': '✸'}.get(row['result'], '·')
            tgt = f" → {row['target']}" if row.get('target') else ''
            out = f" {row['out']}" if row.get('out') else ''
            lines.append(f"  {row['t']:5.2f}s [{icon}] {row['src']}·{row.get('name') or row['key']}{tgt} | {' · '.join(row['why'])}{out}")
    return '\n'.join(lines) + '\n'


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description='PokeTactics Gameplay Studio single-battle playtest CLI')
    ap.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    ap.add_argument('--spec', help='Path to modified effect-spec.v1 JSON file')
    ap.add_argument('--build', help='Path to build-pack.v1 JSON file or comma-separated refs (e.g. unit:68,unit:76,technique:roar)')
    ap.add_argument('--final', type=int, help='Route final species ID (e.g. 68 for Machamp) when no --spec is given')
    ap.add_argument('--opponent', default=DEFAULT_OPPONENT, help=f'Opponent preset ({", ".join(OPPONENTS)})')
    ap.add_argument('--allies', help='Comma-separated ally route final IDs (e.g. 76,40)')
    ap.add_argument('--seed', type=int, default=7, help='Deterministic battle seed')
    ap.add_argument('--seeds', help='Comma-separated seeds (e.g. 7,19,42) to play multiple seeds')
    ap.add_argument('--compare', action='store_true', default=False, help='Compare modified spec against original baseline')
    ap.add_argument('--no-compare', action='store_true', default=False, help='Skip baseline comparison')
    ap.add_argument('--no-script', action='store_true', help='Return trace + highlights only (skip battle_script build)')
    ap.add_argument('--save-proposal', action='store_true', help='Save a non-playable spec as a proposal JSON')
    ap.add_argument('--json', action='store_true', help='Output raw playtest.v1 JSON')
    ap.add_argument('--out', help='Write raw playtest.v1 JSON to file')
    args = ap.parse_args(argv)

    if args.worker:
        req = json.loads(sys.stdin.read())
        try:
            res = _execute_worker_request(req)
        except Exception as exc:  # noqa: BLE001
            res = {
                'schema_version': 1,
                'kind': 'playtest_result',
                'ok': False,
                'seed': int(req.get('seed') or 7),
                'opponent': str(req.get('opponent') or 'dummy'),
                'trace': [],
                'highlights': {
                    'first_fire': None, 'fires': 0, 'misses': 0,
                    'biggest_hit': 0, 'chain_max': 0, 'share_of_damage': 0.0,
                },
                'error': str(exc),
            }
        sys.stdout.write(json.dumps(res, ensure_ascii=False))
        return 0

    overrides: dict[str, Any] = {}
    focus: list[str] = []
    if args.spec:
        spec_doc = json.loads(Path(args.spec).read_text(encoding='utf-8'))
        if args.save_proposal:
            saved = studio_specs.save_proposal(spec_doc)
            print(json.dumps(saved, ensure_ascii=False, indent=2))
            return 0
        sid = spec_doc.get('id') or f'sig:{studio_specs.spec_route_final(spec_doc)}'
        overrides[sid] = spec_doc
        focus.append(sid)
    elif args.final:
        focus.append(f'sig:{args.final}')

    build_val: Any = None
    if args.build:
        bp = Path(args.build)
        if bp.is_file():
            build_val = json.loads(bp.read_text(encoding='utf-8'))
        else:
            build_val = [x.strip() for x in args.build.split(',') if x.strip()]

    allies = [int(x.strip()) for x in args.allies.split(',') if x.strip()] if args.allies else []
    compare_mode = 'none' if args.no_compare else 'baseline'
    req: dict[str, Any] = {
        'schema_version': 1,
        'kind': 'playtest_request',
        'game': 'poketactics',
        'overrides': overrides,
        'allies': allies,
        'opponent': args.opponent,
        'compare': compare_mode,
        'focus': focus,
        'include_script': not args.no_script,
    }
    if build_val is not None:
        req['build'] = build_val
    if args.seeds:
        req['seeds'] = [int(x.strip()) for x in args.seeds.split(',') if x.strip()]
    else:
        req['seed'] = args.seed

    result = run_playtest(req)
    if args.out:
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(_format_cli_summary(result), end='')
    return 0 if result.get('ok') else 1


if __name__ == '__main__':
    raise SystemExit(main())
