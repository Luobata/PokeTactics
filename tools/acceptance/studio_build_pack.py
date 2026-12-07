#!/usr/bin/env python3
"""Shared Build Pack v2 parser, v1->v2 compatibility migrator, unit-level loadout resolver,
and unified team legality validator for PokeTactics Gameplay Studio (P0-1 / P0-3 / P0-5).

Read-only with respect to `sim/`; never mutates gameplay rules or save state.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / 'sim', ROOT / 'tools' / 'acceptance', ROOT / 'tools' / 'mockups'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))


def family_map() -> dict[int, int]:
    import arena_families as fam
    return {path[-1]: fid for fid, (_cost, paths) in fam.FAMILIES.items() for path in paths}


def strip_prefix(raw: Any, prefix: str) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if text.startswith(prefix):
        text = text[len(prefix):].strip()
    return text or None


def parse_pos(raw: Any) -> list[int] | None:
    if raw is None:
        return None
    if isinstance(raw, (list, tuple)) and len(raw) == 2:
        try:
            c, r = int(raw[0]), int(raw[1])
        except (TypeError, ValueError):
            return None
        if c >= 0 and r >= 0:
            return [c, r]
    if isinstance(raw, dict):
        col = raw.get('col', raw.get('x'))
        row = raw.get('row', raw.get('y'))
        if col is not None and row is not None:
            try:
                c, r = int(col), int(row)
            except (TypeError, ValueError):
                return None
            if c >= 0 and r >= 0:
                return [c, r]
    return None


def parse_unit_ref(ref: Any) -> int | None:
    if isinstance(ref, int):
        return ref
    if isinstance(ref, dict):
        ref = ref.get('ref', '')
    text = str(ref or '').strip()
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


def extract_raw_star(entry: Any) -> int | None:
    raw = None
    if isinstance(entry, dict):
        if entry.get('star') is not None:
            raw = entry.get('star')
        elif isinstance(entry.get('meta'), dict) and entry['meta'].get('star') is not None:
            raw = entry['meta'].get('star')
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _extract_field(entry: Any, key: str, prefix: str | None = None) -> str | None:
    if not isinstance(entry, dict):
        return None
    val = entry.get(key)
    if val is None and isinstance(entry.get('meta'), dict):
        val = entry['meta'].get(key)
    if val is None:
        return None
    return strip_prefix(val, prefix) if prefix else (str(val).strip() or None)


def parse_build_pack(
    pack: Any,
    *,
    default_star: int = 2,
) -> dict[str, Any]:
    """Parse build-pack v2, v1, or legacy piece list into normalized structures.

    Preserves duplicate/invalid unit tracking so `validate_build_rules` can catch every
    illegal roster before simulation or playtest.
    """
    import arena_families as fam
    from data import pokedex

    source_version: int | str
    raw_items: list[Any]
    if isinstance(pack, dict):
        sv = pack.get('schema_version')
        source_version = 2 if sv == 2 else 1
        raw_items = list(pack.get('pieces') or [])
    elif isinstance(pack, list):
        source_version = 'list'
        raw_items = list(pack)
    else:
        source_version = 1
        raw_items = []

    fmap = family_map()
    dex = pokedex()

    units: list[dict[str, Any]] = []
    loose_techs: list[str] = []
    loose_items: list[str] = []
    duplicate_units: list[dict[str, Any]] = []
    invalid_refs: list[str] = []
    seen_units: set[int] = set()

    for entry in raw_items:
        ref = entry.get('ref', '') if isinstance(entry, dict) else entry
        if isinstance(ref, int):
            text = f'unit:{ref}'
        else:
            text = str(ref or '').strip()
        if not text:
            continue

        if text.startswith('technique:'):
            tid = text[10:].strip()
            if tid:
                loose_techs.append(tid)
            continue
        if text.startswith('item:'):
            iid = text[5:].strip()
            if iid:
                loose_items.append(iid)
            continue

        # Allow unit:<id>, sig:<id>, or bare numeric id; ignore other cross-game kinds cleanly
        if text.startswith('unit:') or text.startswith('sig:') or text.isdigit():
            final = parse_unit_ref(text)
            if final is None or final not in fmap:
                invalid_refs.append(text)
                continue
            fid = fmap[final]
            cost = int(fam.FAMILIES[fid][0])
            is_rare = fid in fam.RARE
            raw_star = extract_raw_star(entry)
            eff_star = 1 if is_rare else max(1, min(3, raw_star if raw_star is not None else default_star))
            rec = dex.species_record(final)
            name = rec.get('name_zh') or str(final)
            if final in seen_units:
                duplicate_units.append({'ref': f'unit:{final}', 'final': final, 'name': name})
                continue
            seen_units.add(final)

            route = _extract_field(entry, 'route')
            technique = _extract_field(entry, 'technique', 'technique:')
            item = _extract_field(entry, 'item', 'item:')
            raw_pos = entry.get('pos') if isinstance(entry, dict) else None
            if raw_pos is None and isinstance(entry, dict) and isinstance(entry.get('meta'), dict):
                raw_pos = entry['meta'].get('pos')
            pos = parse_pos(raw_pos)

            units.append({
                'ref': f'unit:{final}',
                'final': final,
                'family_id': fid,
                'name': name,
                'cost': cost,
                'star': eff_star,
                'raw_star': raw_star,
                'rare': is_rare,
                'role': fam.role_of(final),
                'sprite': f'/demo/sprite/{final}.png',
                'note': entry.get('note', '') if isinstance(entry, dict) else '',
                'route': route,
                'technique': technique,
                'item': item,
                'pos': pos,
            })

    has_bound = any(u['technique'] or u['item'] or u['route'] or u['pos'] for u in units)
    if source_version == 2 and not loose_techs and not loose_items:
        loadout_source = 'v2'
    elif source_version == 2 and (loose_techs or loose_items):
        loadout_source = 'mixed'
    elif has_bound and not loose_techs and not loose_items:
        loadout_source = 'v2'
    else:
        loadout_source = 'v1_migrated'

    return {
        'source_version': source_version,
        'loadout_source': loadout_source,
        'units': units,
        'loose_techs': loose_techs,
        'loose_items': loose_items,
        'duplicate_units': duplicate_units,
        'invalid_refs': invalid_refs,
    }


def validate_build_rules(
    pack: Any,
    *,
    pop_cap: int | None = None,
    allow_empty: bool = False,
    check_star_pool: bool = True,
    extra_unit_refs: list[Any] | None = None,
    default_star: int = 2,
) -> dict[str, Any]:
    """Unified legality validation shared across feasibility, strength-sim, and playtest.

    Catches:
    - Unknown unit refs
    - Duplicate units on the same team
    - Empty team (unless allow_empty=True)
    - Legendary limit (> 1 rare/legendary unit per team)
    - Legendary star cap (rare unit with star > 1)
    - Population cap (> max level pop = 9, or custom stage pop_cap)
    - Shared-family card pool overflow (when check_star_pool=True)
    """
    import arena_families as fam
    import economy
    from data import pokedex

    parsed = parse_build_pack(pack, default_star=default_star) if not (
        isinstance(pack, dict) and 'units' in pack and 'duplicate_units' in pack
    ) else pack

    units = list(parsed['units'])
    duplicate_units = list(parsed['duplicate_units'])
    invalid_refs = list(parsed['invalid_refs'])

    # Include extra_unit_refs (e.g. playtest `allies` list) if supplied
    if extra_unit_refs:
        fmap = family_map()
        dex = pokedex()
        seen = {u['final'] for u in units}
        for raw in extra_unit_refs:
            fid_final = parse_unit_ref(raw)
            if fid_final is None or fid_final not in fmap:
                invalid_refs.append(str(raw))
                continue
            fid = fmap[fid_final]
            rec = dex.species_record(fid_final)
            name = rec.get('name_zh') or str(fid_final)
            if fid_final in seen:
                duplicate_units.append({'ref': f'unit:{fid_final}', 'final': fid_final, 'name': name})
                continue
            seen.add(fid_final)
            cost = int(fam.FAMILIES[fid][0])
            is_rare = fid in fam.RARE
            units.append({
                'ref': f'unit:{fid_final}',
                'final': fid_final,
                'family_id': fid,
                'name': name,
                'cost': cost,
                'star': 1 if is_rare else default_star,
                'raw_star': None,
                'rare': is_rare,
            })

    errors: list[str] = []
    codes: list[str] = []

    if invalid_refs:
        errors.append(f'规则冲突：包含未知角色编号（{"、".join(invalid_refs)}）')
        codes.append('unknown_unit')

    if duplicate_units:
        dup_names = '、'.join(dict.fromkeys(d['name'] for d in duplicate_units))
        errors.append(f'规则冲突：阵容中重复放入了「{dup_names}」（同一角色不可重复上阵）')
        codes.append('duplicate_unit')

    if not units and not allow_empty:
        errors.append('规则冲突：阵容不能为空，请至少添加 1 名角色')
        codes.append('empty_team')

    rare_units = [u for u in units if u.get('rare')]
    if len(rare_units) > 1:
        names = '、'.join(u['name'] for u in rare_units)
        errors.append(f'规则冲突：传说单位每队限 1 只，当前同时选择了 {len(rare_units)} 只（{names}）')
        codes.append('legendary_limit')

    for u in rare_units:
        rstar = u.get('raw_star')
        if rstar is not None and rstar > 1:
            errors.append(f'规则冲突：{u["name"]} 为 {u["cost"]} 费传说单位，不可升星（最高 1★）')
            if 'legendary_star' not in codes:
                codes.append('legendary_star')

    max_pop = pop_cap if pop_cap is not None else economy.pop_of(economy.MAX_LEVEL)
    if len(units) > max_pop:
        if pop_cap is not None and pop_cap != economy.pop_of(economy.MAX_LEVEL):
            errors.append(f'人口超限：当前 {len(units)} 名角色，超过本阶段上限 {max_pop} 人口')
        else:
            errors.append(
                f'人口超限：当前 {len(units)} 名角色，超过满级（Lv{economy.MAX_LEVEL}）上限 {max_pop} 人口'
            )
        codes.append('pop_cap')

    if check_star_pool and units:
        family_need: dict[int, int] = defaultdict(int)
        family_units: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for u in units:
            copies = 3 ** (max(1, min(3, int(u['star']))) - 1)
            family_need[u['family_id']] += copies
            family_units[u['family_id']].append(u)
        for fid, need in family_need.items():
            cap = fam.POOL_BY_COST.get(fam.FAMILIES[fid][0], 18)
            if need > cap:
                names = ' + '.join(f'{u["name"]}{u["star"]}★' for u in family_units[fid])
                errors.append(f'卡池不足：{names} 共享同一家族卡池，共需 {need} 张，但全池仅 {cap} 张')
                if 'pool_overflow' not in codes:
                    codes.append('pool_overflow')

    return {
        'ok': len(errors) == 0,
        'errors': errors,
        'codes': codes,
        'error': '；'.join(errors) if errors else None,
        'parsed': parsed,
    }


def auto_pick_route_mod(final: int, star: int, board_axes: dict[str, int]) -> tuple[str, ...]:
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


def _fallback_layout_positions(pieces: list[Any], team: int) -> list[tuple[int, int]]:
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


def _merge_explicit_positions(
    base_positions: list[tuple[int, int]],
    explicit_pos: list[list[int] | None],
    team: int = 0,
) -> list[tuple[int, int]]:
    """Apply valid explicit unit `pos` overrides onto formation positions without cell collisions."""
    if not any(p is not None for p in explicit_pos):
        return list(base_positions)

    valid_rows = (3, 4, 5) if team == 0 else (2, 1, 0)
    out: list[tuple[int, int] | None] = [None] * len(base_positions)
    used: set[tuple[int, int]] = set()

    # Pass 1: honor valid explicit positions first
    for idx, raw_p in enumerate(explicit_pos):
        if raw_p is None:
            continue
        c, r = int(raw_p[0]), int(raw_p[1])
        if 0 <= c < 6 and r in valid_rows and (c, r) not in used:
            out[idx] = (c, r)
            used.add((c, r))

    # Pass 2: assign formation positions for remaining units, relocating collisions cleanly
    for idx, bpos in enumerate(base_positions):
        if out[idx] is not None:
            continue
        cell = (int(bpos[0]), int(bpos[1]))
        if cell not in used:
            out[idx] = cell
            used.add(cell)
        else:
            placed = None
            for r in valid_rows:
                for c in (2, 3, 1, 4, 0, 5):
                    if (c, r) not in used:
                        placed = (c, r)
                        break
                if placed is not None:
                    break
            final_cell = placed or cell
            out[idx] = final_cell
            used.add(final_cell)

    return [p if p is not None else (0, valid_rows[0]) for p in out]


def resolve_team_loadout(
    units_spec: list[dict[str, Any]],
    *,
    loose_techs: list[str] | None = None,
    loose_items: list[str] | None = None,
    ruleset: str = 'arena_v4',
    enable_routes: bool = True,
    source_version: int | str = 2,
    terrain: str = 'plain',
    comp_b: list[Any] | None = None,
    use_formation: bool = True,
) -> dict[str, Any]:
    """Assemble Team A pieces, routes, items, techniques, and positions with v2 binding-first
    priority and explicit v1 loose-accessory migration & drop reporting.

    Guarantees:
    - Bound v2 items & techniques land on the EXACT specified unit regardless of roster order.
    - Unlearnable techniques, invalid items, or overflowing v1 loose accessories are NEVER silently
      swallowed — every drop is returned in `dropped_accessories` with an explicit Chinese reason.
    - `actual_loadout` matches the exact `comp_a`, `learned_a`, `skill_mods`, and `positions_a`
      passed into `combat.Battle`.
    """
    import arena_depth
    import arena_families as fam
    import arena_keywords as kw
    import items as items_mod
    import techniques as tech_mod

    fmap = family_map()
    valid_items = items_mod.catalog(ruleset)
    tech_catalog = {row['id']: row for row in tech_mod.catalog(ruleset)}
    allowed_tech_ids = set(tech_mod.ids_for(ruleset))

    # Build base Piece objects
    pieces_a: list[Any] = []
    for u in units_spec:
        final = int(u['final'])
        fid = fmap[final]
        star = 1 if fid in fam.RARE else max(1, min(3, int(u.get('star', 2))))
        pieces_a.append(fam.make_piece(fid, star, final))

    # Pre-count axes for deterministic auto star-up route selection
    axis_a: dict[str, int] = defaultdict(int)
    for u in units_spec:
        for kword in kw.FAMILY_AXES.get(int(u['final']), ()):
            if kword in kw.KEYWORDS:
                axis_a[kw.KEYWORDS[kword]['axis']] += 1

    dropped: list[dict[str, Any]] = []
    route_ids: list[str | None] = [None] * len(pieces_a)
    route_names: list[str | None] = [None] * len(pieces_a)
    route_sources: list[str | None] = [None] * len(pieces_a)

    # 1. Resolve star-up routes (explicit bound route first, then deterministic auto route)
    for idx, (u, piece) in enumerate(zip(units_spec, pieces_a)):
        final = int(u['final'])
        routes_list = kw.routes_for(final)
        routes_by_id = {r['id']: r for r in routes_list}
        req_route = u.get('route')

        if piece.star >= 2:
            if req_route:
                if req_route in routes_by_id:
                    piece.skill_mods = (req_route,)
                    rdef = routes_by_id[req_route]
                    route_ids[idx] = req_route
                    route_names[idx] = f"{rdef['name']}·{rdef['two']['name']}"
                    route_sources[idx] = 'bound'
                    continue
                dropped.append({
                    'kind': 'route',
                    'id': req_route,
                    'ref': f'route:{req_route}',
                    'name': str(req_route),
                    'owner_ref': u.get('ref') or f'unit:{final}',
                    'owner_name': u.get('name') or piece.name,
                    'reason': f'{u.get("name") or piece.name} 不存在升星路线「{req_route}」，已回退自动选路',
                })
            if enable_routes:
                mods = auto_pick_route_mod(final, piece.star, axis_a)
                if mods:
                    piece.skill_mods = mods
                    rdef = routes_by_id.get(mods[0])
                    route_ids[idx] = mods[0]
                    route_names[idx] = f"{rdef['name']}·{rdef['two']['name']}" if rdef else mods[0]
                    route_sources[idx] = 'auto'
        elif req_route:
            dropped.append({
                'kind': 'route',
                'id': req_route,
                'ref': f'route:{req_route}',
                'name': (routes_by_id[req_route]['two']['name'] if req_route in routes_by_id else str(req_route)),
                'owner_ref': u.get('ref') or f'unit:{final}',
                'owner_name': u.get('name') or piece.name,
                'reason': f'{u.get("name") or piece.name} 当前为 1★，升星路线需 2★ 及以上生效',
            })

    # 2. Resolve items (v2 bound first, then v1 loose fallback)
    item_slots: list[str | None] = [None] * len(pieces_a)
    item_sources: list[str | None] = [None] * len(pieces_a)
    used_v1_migration = False

    def _item_name(iid: str) -> str:
        idef = valid_items.get(iid) or items_mod.FINISHED.get(iid) or {}
        return str(idef.get('name') or iid)

    for idx, (u, piece) in enumerate(zip(units_spec, pieces_a)):
        iid = strip_prefix(u.get('item'), 'item:')
        if not iid:
            continue
        if iid in valid_items:
            item_slots[idx] = iid
            item_sources[idx] = 'bound'
        else:
            dropped.append({
                'kind': 'item',
                'id': iid,
                'ref': f'item:{iid}',
                'name': _item_name(iid),
                'owner_ref': u.get('ref') or f'unit:{u["final"]}',
                'owner_name': u.get('name') or piece.name,
                'reason': f'道具「{_item_name(iid)}」不在 {ruleset} 可用道具表中，未能装配',
            })

    for raw_iid in (loose_items or []):
        iid = strip_prefix(raw_iid, 'item:')
        if not iid:
            continue
        if iid not in valid_items:
            dropped.append({
                'kind': 'item',
                'id': iid,
                'ref': f'item:{iid}',
                'name': _item_name(iid),
                'reason': f'道具「{_item_name(iid)}」不在 {ruleset} 可用道具表中，已丢弃',
            })
            continue
        free_idx = next((i for i, cur in enumerate(item_slots) if cur is None), None)
        if free_idx is not None:
            item_slots[free_idx] = iid
            item_sources[free_idx] = 'v1_migrated'
            used_v1_migration = True
        else:
            dropped.append({
                'kind': 'item',
                'id': iid,
                'ref': f'item:{iid}',
                'name': _item_name(iid),
                'reason': f'全队 {len(pieces_a)} 名角色均已有道具槽位，多余道具「{_item_name(iid)}」未装配',
            })

    comp_a: list[Any] = [
        (piece, iid) if iid else piece
        for piece, iid in zip(pieces_a, item_slots)
    ]

    # 3. Resolve techniques (v2 bound first, then v1 loose fallback)
    tech_slots: list[str | None] = [None] * len(pieces_a)
    tech_sources: list[str | None] = [None] * len(pieces_a)

    def _tech_name(tid: str) -> str:
        return str((tech_catalog.get(tid) or {}).get('name') or tid)

    def _tech_compat(tid: str) -> str:
        return str((tech_catalog.get(tid) or {}).get('compatibility') or '属性不符')

    for idx, (u, piece) in enumerate(zip(units_spec, pieces_a)):
        tid = strip_prefix(u.get('technique'), 'technique:')
        if not tid:
            continue
        try:
            tech_mod.validate_learning(piece.species_id, tid, ruleset=ruleset)
            tech_slots[idx] = tid
            tech_sources[idx] = 'bound'
        except (ValueError, KeyError) as exc:
            star_hint = f'（{piece.star}★形态·{piece.name}）' if piece.name != u.get('name') else f'（{piece.star}★）'
            dropped.append({
                'kind': 'technique',
                'id': tid,
                'ref': f'technique:{tid}',
                'name': _tech_name(tid),
                'owner_ref': u.get('ref') or f'unit:{u["final"]}',
                'owner_name': u.get('name') or piece.name,
                'reason': f'{u.get("name") or piece.name}{star_hint}无法学习「{_tech_name(tid)}」：{exc}',
            })

    for raw_tid in (loose_techs or []):
        tid = strip_prefix(raw_tid, 'technique:')
        if not tid:
            continue
        if tid not in allowed_tech_ids:
            dropped.append({
                'kind': 'technique',
                'id': tid,
                'ref': f'technique:{tid}',
                'name': _tech_name(tid),
                'reason': f'技能机「{_tech_name(tid)}」不在 {ruleset} 规则支持列表中，已丢弃',
            })
            continue
        placed_idx = None
        any_can_learn = False
        for idx, piece in enumerate(pieces_a):
            if tech_mod.compatible_species(piece.species_id, tid, ruleset=ruleset):
                any_can_learn = True
                if tech_slots[idx] is None:
                    placed_idx = idx
                    break
        if placed_idx is not None:
            tech_slots[placed_idx] = tid
            tech_sources[placed_idx] = 'v1_migrated'
            used_v1_migration = True
        else:
            if not any_can_learn:
                reason = f'全队无人可学技能机「{_tech_name(tid)}」（{_tech_compat(tid)}），已丢弃'
            else:
                reason = f'可学「{_tech_name(tid)}」的角色均已携带其他技能机，未能装配'
            dropped.append({
                'kind': 'technique',
                'id': tid,
                'ref': f'technique:{tid}',
                'name': _tech_name(tid),
                'reason': reason,
            })

    learned_a: list[str | None] | None = tech_slots if any(tech_slots) else None

    # 4. Resolve positions (formation algorithm by default, honoring explicit unit `pos` overrides)
    if use_formation and comp_a:
        base_pos = arena_depth.formation(comp_a, 0, terrain, opponent=comp_b, ruleset=ruleset)
    else:
        base_pos = _fallback_layout_positions(pieces_a, 0)
    explicit_pos = [parse_pos(u.get('pos')) for u in units_spec]
    positions_a = _merge_explicit_positions(base_pos, explicit_pos, team=0)

    # 5. Build complete actual_loadout audit list matching Battle's exact runtime setup
    actual_loadout: list[dict[str, Any]] = []
    for idx, (u, piece) in enumerate(zip(units_spec, pieces_a)):
        tid = tech_slots[idx]
        iid = item_slots[idx]
        pos = positions_a[idx] if idx < len(positions_a) else (0, 3)
        actual_loadout.append({
            'ref': u.get('ref') or f'unit:{u["final"]}',
            'final': int(u['final']),
            'species_id': int(piece.species_id),
            'name': u.get('name') or piece.name,
            'battle_name': piece.name,
            'star': int(piece.star),
            'route': route_ids[idx],
            'route_name': route_names[idx],
            'route_source': route_sources[idx],
            'technique': tid,
            'technique_name': _tech_name(tid) if tid else None,
            'technique_source': tech_sources[idx],
            'item': iid,
            'item_name': _item_name(iid) if iid else None,
            'item_source': item_sources[idx],
            'pos': [int(pos[0]), int(pos[1])],
        })

    if source_version == 2 and not used_v1_migration:
        loadout_source = 'v2'
    elif source_version == 2 and used_v1_migration:
        loadout_source = 'mixed'
    else:
        loadout_source = 'v1_migrated'

    return {
        'pieces_a': pieces_a,
        'comp_a': comp_a,
        'learned_a': learned_a,
        'positions_a': positions_a,
        'actual_loadout': actual_loadout,
        'dropped_accessories': dropped,
        'loadout_source': loadout_source,
    }


def migrate_build_pack_to_v2(
    pack: dict[str, Any],
    *,
    ruleset: str = 'arena_v4',
    default_star: int = 2,
) -> dict[str, Any]:
    """Pure v1 -> v2 build_pack migration using PokeTactics real learnability & item rules."""
    parsed = parse_build_pack(pack, default_star=default_star)
    resolved = resolve_team_loadout(
        parsed['units'],
        loose_techs=parsed['loose_techs'],
        loose_items=parsed['loose_items'],
        ruleset=ruleset,
        enable_routes=False,
        source_version=parsed['source_version'],
        use_formation=False,
    )
    pieces_v2: list[dict[str, Any]] = []
    for u, actual in zip(parsed['units'], resolved['actual_loadout']):
        entry: dict[str, Any] = {
            'ref': u['ref'],
            'star': actual['star'],
        }
        if u.get('note'):
            entry['note'] = u['note']
        if u.get('route'):
            entry['route'] = u['route']
        if actual['technique']:
            entry['technique'] = actual['technique']
        if actual['item']:
            entry['item'] = actual['item']
        if u.get('pos'):
            entry['pos'] = list(u['pos'])
        pieces_v2.append(entry)

    out_pack: dict[str, Any] = {
        'schema_version': 2,
        'kind': 'build_pack',
        'game': pack.get('game') or 'poketactics',
        'id': pack.get('id') or 'migrated_build',
        'name': pack.get('name') or '构筑方案',
        'pieces': pieces_v2,
    }
    if pack.get('pitch'):
        out_pack['pitch'] = pack['pitch']
    if pack.get('overrides'):
        out_pack['overrides'] = pack['overrides']
    if pack.get('playtest'):
        out_pack['playtest'] = pack['playtest']
    if pack.get('meta'):
        out_pack['meta'] = pack['meta']

    return {
        'pack': out_pack,
        'source_version': parsed['source_version'],
        'loadout_source': resolved['loadout_source'],
        'actual_loadout': resolved['actual_loadout'],
        'dropped_accessories': resolved['dropped_accessories'],
    }
