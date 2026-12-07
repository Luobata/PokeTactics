#!/usr/bin/env python3
"""PokeTactics Gameplay Studio P1-1 & P1-4 backend:
- Full single-unit profiles for all 73 arena_v4 units (reusing sim/ rules directly, zero duplicated rules)
- Authoritative real-time resonance (6 axes x 2/4/6) & bonds (17 element + 8 tactic) counter
  matching combat.Battle's exact runtime calculations.

Read-only with respect to `sim/`; never mutates gameplay rules or save state.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import sys
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / 'sim', ROOT / 'tools' / 'acceptance', ROOT / 'tools' / 'mockups'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import studio_build_pack  # noqa: E402
import studio_specs  # noqa: E402

TYPE_ZH: dict[str, str] = {
    'NORMAL': '一般', 'FIRE': '火', 'WATER': '水', 'GRASS': '草',
    'ELECTRIC': '电', 'ICE': '冰', 'FIGHTING': '格斗', 'POISON': '毒',
    'GROUND': '地面', 'FLYING': '飞行', 'PSYCHIC': '超能', 'BUG': '虫',
    'ROCK': '岩', 'GHOST': '幽灵', 'DRAGON': '龙', 'STEEL': '钢',
    'DARK': '恶', 'FAIRY': '妖精',
}

TYPE_COLORS: dict[str, str] = {
    'NORMAL': '#8f876b', 'FIRE': '#d95b2b', 'WATER': '#3b82c4', 'GRASS': '#4c9448',
    'ELECTRIC': '#c79b18', 'ICE': '#4ea5c7', 'FIGHTING': '#b84234', 'POISON': '#8c4fa8',
    'GROUND': '#b08448', 'FLYING': '#6c85c4', 'PSYCHIC': '#cf5282', 'BUG': '#7e992e',
    'ROCK': '#998249', 'GHOST': '#635399', 'DRAGON': '#594ec4', 'STEEL': '#6e8191',
    'DARK': '#594a42', 'FAIRY': '#cc6c99',
}

ROLE_ZH: dict[str, str] = {
    'attack': '攻击型',
    'defense': '防守型',
    'support': '辅助型',
}

TM_CATEGORY_ZH: dict[str, str] = {
    'damage': '伤害', 'control': '控制', 'counter': '反制',
    'recovery': '恢复', 'survival': '生存', 'support': '支援', 'startup': '启动',
}

RULESET = 'arena_v4'


def _item_description(item_key: str) -> str:
    """Authoritative Chinese item description from sim/items + demo._item_effect."""
    import demo
    import items as items_mod

    cat = items_mod.catalog(RULESET)
    desc = str((cat.get(item_key) or {}).get('description') or '').strip()
    if desc:
        return desc
    try:
        rendered = str(demo._item_effect(item_key, 'budget_v1') or '').strip()
        if rendered:
            return rendered
    except Exception:
        pass
    return str((items_mod.FINISHED.get(item_key) or {}).get('description') or '')


def _item_group_info(item_key: str) -> tuple[bool, bool, str]:
    """Return (is_mech, is_treasure, category_zh) for an obtainable arena_v4 item."""
    import arena_mech_items as mi
    import items as items_mod

    is_mech = item_key in mi.MECH_ITEMS
    idef = items_mod.catalog(RULESET).get(item_key) or mi.MECH_ITEMS.get(item_key) or {}
    is_treasure = bool(idef.get('treasure'))
    if is_mech:
        cat_zh = '机制装备·秘宝' if is_treasure else '机制装备'
    else:
        cat_zh = '普通道具'
    return is_mech, is_treasure, cat_zh


def _bond_color(bond_row: dict[str, Any]) -> str:
    el = bond_row.get('element')
    if el and el in TYPE_COLORS:
        return TYPE_COLORS[el]
    return '#6f5938'


def _kw_chip(key: str) -> dict[str, Any]:
    import arena_keywords as kw

    spec = kw.KEYWORDS[key]
    axis = kw.AXES[spec['axis']]
    return {
        'id': key,
        'name': spec['name'],
        'axis': spec['axis'],
        'axis_name': axis['name'],
        'color': axis['color'],
        'define': spec.get('define', ''),
        'counter': spec.get('counter', ''),
    }


def _route_option_view(opt: dict[str, Any]) -> dict[str, Any]:
    import arena_keywords as kw

    k = opt['keyword']
    ax = kw.KEYWORDS[k]['axis']
    return {
        'id': opt['id'],
        'slot': opt['slot'],
        'slot_name': opt['slot_name'],
        'name': opt['name'],
        'text': opt['text'],
        'keyword': k,
        'keyword_name': opt['keyword_name'],
        'axis': ax,
        'axis_name': kw.AXES[ax]['name'],
        'color': kw.AXES[ax]['color'],
        'role': opt['role'],
        'signature': bool(opt.get('signature')),
    }


def _technique_effect_split(full_desc: str) -> tuple[str, str]:
    text = str(full_desc or '').strip()
    if '【构筑】' in text:
        eff, build = text.split('【构筑】', 1)
        return eff.strip(), build.strip()
    return text, ''


def compute_team_groups(
    pack: Any,
    *,
    ruleset: str = RULESET,
    default_star: int = 2,
) -> dict[str, Any]:
    """Compute exact real-time 6-axis resonance (2/4/6) and 25 bonds (17 element + 8 tactic).

    Strictly mirrors `sim/arena_v3.py` (lines 131-166) and `sim/arena_bonds.count/tier_of`
    so studio counts and active tiers match `combat.Battle` 1-to-1, including:
    - per-star species evolution forms (affecting element bonds at 1★/2★ vs 3★)
    - family deduplication in `arena_bonds.count`
    - star-up route keywords (2★/3★)
    - unit-bound item keywords (`arena_keywords.ITEM_KEYWORDS`)
    - unit-bound teaching machine keywords (`arena_engines.TECHNIQUE_KEYWORDS`)
    """
    import arena_bonds
    import arena_engines as eng
    import arena_keywords as kw

    parsed = (
        pack
        if isinstance(pack, dict) and 'units' in pack and 'loose_techs' in pack
        else studio_build_pack.parse_build_pack(pack, default_star=default_star)
    )
    units_spec = list(parsed.get('units') or [])

    resolved = studio_build_pack.resolve_team_loadout(
        units_spec,
        loose_techs=parsed.get('loose_techs'),
        loose_items=parsed.get('loose_items'),
        ruleset=ruleset,
        enable_routes=True,
        source_version=parsed.get('source_version', 2),
        use_formation=False,
    ) if units_spec else {
        'pieces_a': [],
        'comp_a': [],
        'learned_a': None,
        'actual_loadout': [],
        'dropped_accessories': [],
    }

    pieces_a = resolved['pieces_a']
    comp_a = resolved['comp_a']
    actual_loadout = resolved['actual_loadout']

    # 1. Axis resonance (exact match to sim/arena_v3.py:128-166)
    unit_kw_sets: list[set[str]] = []
    unit_summaries: list[dict[str, Any]] = []
    for u_spec, piece, actual in zip(units_spec, pieces_a, actual_loadout):
        final = int(u_spec['final'])
        picks: list[dict[str, Any]] = []
        if piece.star >= 2 and getattr(piece, 'skill_mods', None):
            routes_by_id = {r['id']: r for r in kw.routes_for(final)}
            for mod_id in piece.skill_mods:
                rdef = routes_by_id.get(mod_id)
                if rdef:
                    picks.append(rdef['two'])
                    if piece.star >= 3:
                        picks.append(rdef['three'])
        kws = set(kw.card_keywords(final, picks))
        item_key = actual.get('item')
        if item_key:
            base = item_key[:-5] if item_key.endswith('_plus') else item_key
            kws.update(k for k, _ in kw.ITEM_KEYWORDS.get(base, ()))
        tech_key = actual.get('technique')
        if ruleset == 'arena_v4' and tech_key:
            word = eng.TECHNIQUE_KEYWORDS.get(tech_key)
            if word:
                kws.add(word)
        unit_kw_sets.append(kws)
        unit_summaries.append({
            'ref': actual['ref'],
            'name': actual['name'],
            'kind': 'unit',
        })

    axis_counts = kw.axis_counts(unit_kw_sets)
    axis_tiers = kw.resonance_levels(axis_counts)
    res_texts = kw.resonance_for(ruleset)
    thresholds_tuple = tuple(kw.RESONANCE_THRESHOLDS)

    resonance_rows: list[dict[str, Any]] = []
    for axis in kw.AXIS_ORDER:
        spec = kw.AXES[axis]
        n = int(axis_counts.get(axis, 0))
        tier_idx = int(axis_tiers.get(axis, 0))
        active_tier = int(thresholds_tuple[tier_idx - 1]) if tier_idx > 0 else 0
        next_thresh = next((int(t) for t in thresholds_tuple if t > n), None)
        effects = res_texts[axis]
        thresholds = [
            {'count': int(t), 'label': f'{t}档', 'effect': str(eff)}
            for t, eff in zip(thresholds_tuple, effects)
        ]
        active_effect = str(effects[tier_idx - 1]) if tier_idx > 0 else ''
        members = [
            summary
            for kws, summary in zip(unit_kw_sets, unit_summaries)
            if any(kw.KEYWORDS[k]['axis'] == axis for k in kws if k in kw.KEYWORDS)
        ]
        resonance_rows.append({
            'id': f'axis:{axis}',
            'axis': axis,
            'name': f"共鸣·{spec['name']}",
            'short_name': spec['name'],
            'category': 'resonance',
            'color': spec['color'],
            'brief': spec.get('brief', ''),
            'count': n,
            'activeTier': active_tier,
            'tierIndex': tier_idx,
            'nextThreshold': next_thresh,
            'activeEffect': active_effect,
            'thresholds': thresholds,
            'members': members,
        })

    # 2. Element (17) + Tactic (8) bonds (exact match to sim/arena_bonds.count & tier_of)
    bond_counts = arena_bonds.count(comp_a) if comp_a else {}
    element_rows: list[dict[str, Any]] = []
    tactic_rows: list[dict[str, Any]] = []

    for row in arena_bonds.catalog():
        bid = row['id']
        n = int(bond_counts.get(bid, 0))
        active_tier = int(arena_bonds.tier_of(n, bid))
        thresholds = [
            {'count': int(st['count']), 'label': f"{st['count']}档", 'effect': str(st['effect'])}
            for st in row['thresholds']
        ]
        tier_idx = sum(1 for st in thresholds if n >= st['count'])
        next_thresh = next((st['count'] for st in thresholds if st['count'] > n), None)
        active_effect = next((st['effect'] for st in thresholds if st['count'] == active_tier), '')

        # Deduplicated contributing members matching arena_bonds.count()
        members: list[dict[str, Any]] = []
        seen_ident: set[int] = set()
        for piece, summary in zip(pieces_a, unit_summaries):
            if bid not in arena_bonds.memberships(piece.species_id):
                continue
            ident = getattr(piece, 'family_id', piece.species_id)
            if ident in seen_ident:
                continue
            seen_ident.add(ident)
            members.append(summary)

        entry = {
            'id': f'bond:{bid}',
            'bond_id': bid,
            'name': row['name'],
            'category': row['category'],
            'element': row.get('element'),
            'color': _bond_color(row),
            'count': n,
            'activeTier': active_tier,
            'tierIndex': tier_idx,
            'nextThreshold': next_thresh,
            'activeEffect': active_effect,
            'thresholds': thresholds,
            'members': members,
            'description': row.get('description', ''),
        }
        if row['category'] == 'element':
            element_rows.append(entry)
        else:
            tactic_rows.append(entry)

    def _sort_key(r: dict[str, Any]) -> tuple[int, int, int, str]:
        return (0 if r['tierIndex'] > 0 else 1, -r['tierIndex'], -r['count'], r['id'])

    element_rows.sort(key=_sort_key)
    tactic_rows.sort(key=_sort_key)

    # Combined BuildGroupCountEntry list (only non-zero entries, active first) for build-graph
    graph_groups: list[dict[str, Any]] = []
    for g in sorted(resonance_rows, key=_sort_key) + element_rows + tactic_rows:
        if g['count'] <= 0:
            continue
        graph_groups.append({
            'id': g['id'],
            'name': g['name'],
            'category': g['category'],
            'color': g['color'],
            'count': g['count'],
            'activeTier': g['activeTier'],
            'tierIndex': g['tierIndex'],
            'nextThreshold': g['nextThreshold'],
            'activeEffect': g['activeEffect'],
            'thresholds': g['thresholds'],
            'members': g['members'],
        })

    return {
        'ruleset': ruleset,
        'unit_count': len(pieces_a),
        'resonance': resonance_rows,
        'element_bonds': element_rows,
        'tactic_bonds': tactic_rows,
        'active_resonance': [r for r in resonance_rows if r['tierIndex'] > 0],
        'active_bonds': [b for b in (element_rows + tactic_rows) if b['tierIndex'] > 0],
        'groups': graph_groups,
    }


@lru_cache(maxsize=1)
def export_unit_profiles() -> dict[str, Any]:
    """Export complete P1-1 single-unit profiles for all 73 arena_v4 units + glossaries.

    Reuses `sim/` functions directly (arena_skills, arena_keywords, arena_bonds,
    arena_signatures, techniques, items, arena_mech_items, arena_item_synergy, demo._piece_view).
    """
    import arena_bonds
    import arena_engines as eng
    import arena_families as fam
    import arena_item_synergy as ais
    import arena_keywords as kw
    import arena_mech_items as mi
    import arena_signatures as sg
    import arena_skills
    import demo
    import items as items_mod
    import studio_build_graph as sbg
    import techniques as tech_mod
    from data import pokedex

    dex = pokedex()
    vocab = studio_specs.export_vocab()
    pool = sbg.export_build_pool(vocab)
    pool_by_ref = {p['ref']: p for p in pool['pieces']}
    specs = studio_specs.export_all_signatures(vocab)
    final_to_family = {path[-1]: fid for fid, (_c, paths) in fam.FAMILIES.items() for path in paths}
    bond_by_id = {row['id']: row for row in arena_bonds.catalog()}
    tech_catalog = tech_mod.catalog(RULESET)
    tech_by_id = {row['id']: row for row in tech_catalog}
    item_catalog_raw = items_mod.catalog(RULESET)
    obtainable_items = sorted(items_mod.obtainable(RULESET))
    obtainable_set = set(obtainable_items)

    # Pre-index all 43 obtainable items
    items_summary: dict[str, dict[str, Any]] = {}
    for iid in obtainable_items:
        idef = item_catalog_raw[iid]
        is_mech, is_treasure, cat_zh = _item_group_info(iid)
        desc = _item_description(iid)
        kw_chips = [_kw_chip(k) for k, _ in kw.ITEM_KEYWORDS.get(iid, ()) if k in kw.KEYWORDS]
        guide = mi.GUIDE.get(iid)
        duo = ais.duo_for(iid) if hasattr(ais, 'duo_for') else None
        awaken = ais.AWAKEN.get(iid) if hasattr(ais, 'AWAKEN') else None
        items_summary[iid] = {
            'id': iid,
            'ref': f'item:{iid}',
            'name': idef['name'],
            'is_mech': is_mech,
            'treasure': is_treasure,
            'group': 'mech' if is_mech else 'normal',
            'category_zh': cat_zh,
            'description': desc,
            'keywords': kw_chips,
            'guide_role': guide[0] if guide else None,
            'guide_line': guide[1] if guide else None,
            'duo': duo[0] if isinstance(duo, tuple) and duo else None,
            'awakenable': bool(awaken),
            'recipes': [
                [{'id': c, 'name': items_mod.COMPONENT_NAMES.get(c, c)} for c in pair]
                for pair in (idef.get('pairs') or ())
            ],
        }

    # Pre-index all 18 teaching machines with real effect text
    techniques_summary: dict[str, dict[str, Any]] = {}
    for row in tech_catalog:
        tid = row['id']
        eff_text, build_link = _technique_effect_split(row.get('description', ''))
        t_kw = eng.TECHNIQUE_KEYWORDS.get(tid)
        t_cat = str(row.get('category') or tech_mod.category_of(tid) or 'support')
        pool_piece = pool_by_ref.get(f'technique:{tid}') or {}
        techniques_summary[tid] = {
            'id': tid,
            'ref': f'technique:{tid}',
            'name': row['name'],
            'category': t_cat,
            'category_zh': TM_CATEGORY_ZH.get(t_cat, t_cat),
            'compatibility': row.get('compatibility') or '',
            'learn_types': list(row.get('learn_types') or ()),
            'effect_text': eff_text,
            'build_link': build_link,
            'full_description': row.get('description') or '',
            'uses_rule': '每战可用次数 = 携带者星级（每次触发后再装填需 3 次有效普攻；天气/一次性技能机按技能说明）',
            'keyword': _kw_chip(t_kw) if t_kw and t_kw in kw.KEYWORDS else None,
            'provides': list(pool_piece.get('provides') or []),
            'needs': list(pool_piece.get('needs') or []),
        }

    # Build all 73 unit profiles sorted by (cost, final) — S1 SOP order!
    units: list[dict[str, Any]] = []
    ordered_finals = sorted(sg.SIGNATURES.keys(), key=lambda f: (kw.route_cost(f), f))

    for final in ordered_finals:
        fid = final_to_family[final]
        cost = int(kw.route_cost(final))
        is_rare = fid in fam.RARE
        rec = dex.species_record(final)
        name = rec.get('name_zh') or str(final)
        types = list(rec.get('types') or ())
        types_zh = [TYPE_ZH.get(t, t) for t in types]
        type_colors = [TYPE_COLORS.get(t, '#4e714f') for t in types]
        role_key = fam.role_of(final)
        main_kw, sub_kw = kw.FAMILY_AXES[final]
        main_chip = _kw_chip(main_kw)
        sub_chip = _kw_chip(sub_kw)

        # Deployment stages & stats (reusing demo._piece_view directly)
        stages: list[dict[str, Any]] = []
        star_names: dict[str, str] = {}
        bonds_by_star: dict[str, list[str]] = {}
        learnable_by_star: dict[str, list[str]] = {}
        star_range = (1,) if is_rare else (1, 2, 3)

        for st in (1, 2, 3):
            eff_st = 1 if is_rare else st
            piece = fam.make_piece(fid, eff_st, final)
            star_names[str(st)] = piece.name
            bonds_by_star[str(st)] = list(arena_bonds.memberships(piece.species_id))
            learnable_by_star[str(st)] = [
                row['id'] for row in tech_catalog
                if tech_mod.compatible_species(piece.species_id, row['id'], RULESET)
            ]
            if st in star_range:
                pv = demo._piece_view(piece, ruleset=RULESET)
                stages.append({
                    'star': st,
                    'species_id': int(piece.species_id),
                    'name': piece.name,
                    'copies': 3 ** (st - 1),
                    'total_cost': cost * (3 ** (st - 1)),
                    'range': int(pv['range']),
                    'ranged': bool(pv['ranged']),
                    'attack_style': pv['attack_style'],
                    'stats': pv['stats'],
                    'bonds': list(pv.get('bonds') or []),
                })

        final_stage = stages[-1]
        stage2_name = star_names.get('2', name)
        if not is_rare and stage2_name != name:
            stage_note = (
                f"进化对照：1★ {star_names['1']} → 2★ {stage2_name} → 3★ {name}。"
                f"2★ 实战回放中显示为进化前名称「{stage2_name}」，专属机制全程按「{name}」生效。"
            )
        elif is_rare:
            stage_note = f"传说限一单位（固定 1★，每队至多 1 只），自带主轴 3★ 质变强化。"
        else:
            stage_note = f"无进化前置形态，1★～3★ 实战中均显示为「{name}」。"

        # Innate skill (arena_skills.skill_of)
        sk = arena_skills.skill_of(final)
        sk_type = str(sk.get('type') or '')
        innate_skill = {
            'id': sk.get('id') or sk.get('arch'),
            'arch': sk.get('arch'),
            'name': sk['name'],
            'type': sk_type,
            'type_zh': TYPE_ZH.get(sk_type, sk_type),
            'type_color': TYPE_COLORS.get(sk_type, '#646854'),
            'power': int(sk.get('power') or 0),
            'role': sk.get('role') or role_key,
            'targeting': sk.get('targeting') or 'enemy',
            'category': sk.get('category') or 'burst',
            'behavior': sk.get('behavior') or '',
            'tags': list(sk.get('tags') or ()),
            'description': sk.get('description') or '',
            'energy': int((final_stage.get('stats') or {}).get('energy') or 80),
        }

        # Signature mechanic (= Trait in arena_v4)
        sid = f'sig:{final}'
        spec = specs[sid]
        raw_sig = sg.SIGNATURES[final]
        sig_kw = _kw_chip(spec['keyword'])
        pool_piece = pool_by_ref.get(f'unit:{final}') or {}

        # 2 star-up routes (arena_keywords.routes_for)
        routes_view = [
            {
                'id': r['id'],
                'name': r['name'],
                'two': _route_option_view(r['two']),
                'three': _route_option_view(r['three']),
                'trait': r['trait'][1] if r.get('trait') else None,
            }
            for r in kw.routes_for(final)
        ]
        innate_keystone = None
        if is_rare:
            ks = kw.TEMPLATES[main_kw]['keystone']
            innate_keystone = {
                'name': ks['name'],
                'text': ks['text'],
                'keyword': main_chip,
            }

        # Trait note (clarifying arena_v4 trait = signature mechanic)
        route_traits = [r['trait'] for r in routes_view if r.get('trait')]
        trait_note = (
            "arena_v4 中旧物种特性已整合，每只宝可梦的「特性」即其专属机制（自动触发、不耗能量、不占技能位）。"
            + (f"（本角色另可通过升星路线获得可选特性：{'、'.join(route_traits)}）" if route_traits else "")
        )

        # Element & tactic bonds (final form)
        bond_views: list[dict[str, Any]] = []
        for bid in arena_bonds.memberships(final):
            brow = bond_by_id.get(bid)
            if not brow:
                continue
            bond_views.append({
                'id': bid,
                'name': brow['name'],
                'category': brow['category'],
                'element': brow.get('element'),
                'color': _bond_color(brow),
                'thresholds': [
                    {'count': int(st['count']), 'effect': str(st['effect'])}
                    for st in brow['thresholds']
                ],
                'description': brow.get('description', ''),
            })

        # Lab build_card (partners + items + reactions + idea + counter)
        card = sg.build_card(final)
        partners_enriched: list[dict[str, Any]] = []
        for pt in card.get('partners') or []:
            pf = int(pt['final'])
            syn = pt.get('synergy')
            partners_enriched.append({
                'final': pf,
                'ref': f'unit:{pf}',
                'name': pt['name'],
                'cost': int(kw.route_cost(pf)),
                'sprite': f'/demo/sprite/{pf}.png',
                'synergy': round(float(syn), 4) if syn is not None else None,
                'synergy_pct': f"+{float(syn) * 100:.1f}%" if syn is not None else '规则推荐',
            })

        items_enriched: list[dict[str, Any]] = []
        for it in card.get('items') or []:
            ik = str(it['item'])
            gain = it.get('gain')
            info = items_summary.get(ik)
            items_enriched.append({
                'item': ik,
                'ref': f'item:{ik}',
                'name': it.get('name') or (info['name'] if info else ik),
                'gain': round(float(gain), 4) if gain is not None else None,
                'gain_pct': f"+{float(gain) * 100:.1f}%" if gain is not None else '适配推荐',
                'obtainable': ik in obtainable_set,
                'is_mech': info['is_mech'] if info else False,
                'category_zh': info['category_zh'] if info else '道具',
                'description': info['description'] if info else _item_description(ik),
            })

        # Carrier rank mechanism item suggestions (useful especially for 5 rare units without lab items)
        final_piece = fam.make_piece(fid, 1 if is_rare else 3, final)
        carrier_recs: list[dict[str, Any]] = []
        for iid in mi.MECH_ITEMS:
            rk = mi.carrier_rank(SimpleNamespace(piece=final_piece), iid)
            if rk is not None and rk >= 2:
                info = items_summary.get(iid)
                carrier_recs.append({
                    'item': iid,
                    'ref': f'item:{iid}',
                    'name': info['name'] if info else mi.MECH_ITEMS[iid]['name'],
                    'rank': int(rk),
                    'rank_label': '核心适配' if rk >= 3 else '可用适配',
                    'guide_role': info['guide_role'] if info else None,
                    'guide_line': info['guide_line'] if info else None,
                    'description': info['description'] if info else '',
                })
        carrier_recs.sort(key=lambda r: (-r['rank'], r['item']))

        # Reactions involving main or sub keyword
        reactions_view: list[dict[str, Any]] = []
        for rid, rdef in kw.REACTIONS.items():
            if main_kw in rdef['keys'] or sub_kw in rdef['keys']:
                reactions_view.append({
                    'id': rid,
                    'name': rdef['name'],
                    'keys': [_kw_chip(k) for k in rdef['keys']],
                    'need': rdef.get('need', ''),
                    'effect': rdef.get('effect', ''),
                })

        # Learnable teaching machines (union across stars with exact per-star availability)
        learnable_techs: list[dict[str, Any]] = []
        for row in tech_catalog:
            tid = row['id']
            stars_ok = [st for st in (1, 2, 3) if tid in learnable_by_star[str(st)]]
            if not stars_ok:
                continue
            ts = techniques_summary[tid]
            learnable_techs.append({
                **ts,
                'learnable_stars': stars_ok,
            })

        eng_view = eng.tag_view(final, types)

        units.append({
            'final': final,
            'ref': f'unit:{final}',
            'spec_id': sid,
            'family_id': fid,
            'name': name,
            'cost': cost,
            'rare': is_rare,
            'pool_copies': int(fam.POOL_BY_COST.get(cost, 18)),
            'generation': int(dex.generation_of(final)),
            'sprite': f'/demo/sprite/{final}.png',
            'types': types,
            'types_zh': types_zh,
            'type_colors': type_colors,
            'role': role_key,
            'role_zh': ROLE_ZH.get(role_key, role_key),
            'attack_style': final_stage['attack_style'],
            'range': final_stage['range'],
            'ranged': final_stage['ranged'],
            'stats': final_stage['stats'],
            'stages': stages,
            'star_names': star_names,
            'stage_note': stage_note,
            'trait_note': trait_note,
            'innate_skill': innate_skill,
            'signature': {
                'id': sid,
                'name': raw_sig['name'],
                'text': raw_sig['text'],
                'idea': raw_sig['idea'],
                'keyword': sig_kw,
                'core': [str(raw_sig['core'][0]), str(raw_sig['core'][1])],
                'trigger': spec['trigger']['on'],
                'conditions': [c['is'] for c in spec.get('conditions') or []],
                'effects': [e['do'] for e in spec.get('effects') or []],
            },
            'main_keyword': main_chip,
            'sub_keyword': sub_chip,
            'axis': main_chip['axis'],
            'axis_name': main_chip['axis_name'],
            'axis_color': main_chip['color'],
            'provides': list(pool_piece.get('provides') or []),
            'innate_provides': list(pool_piece.get('innate_provides') or []),
            'needs': list(pool_piece.get('needs') or []),
            'needs_bonus': list(pool_piece.get('needs_bonus') or []),
            'needs_natural': list(pool_piece.get('needs_natural') or []),
            'engines': eng_view,
            'routes': routes_view,
            'innate_keystone': innate_keystone,
            'bonds': bond_views,
            'bonds_by_star': bonds_by_star,
            'build_card': {
                'source': card.get('source', 'rules'),
                'idea': card.get('idea', raw_sig['idea']),
                'counter': card.get('counter', ''),
                'partners': partners_enriched,
                'items': items_enriched,
                'carrier_items': carrier_recs[:6],
                'reactions': reactions_view,
            },
            'learnable_techniques': learnable_techs,
            'learnable_by_star': learnable_by_star,
        })

    # Shared glossaries for real-time resonance/bond strip & filters
    axes_glossary = [
        {
            'id': axis,
            'name': kw.AXES[axis]['name'],
            'full_name': f"共鸣·{kw.AXES[axis]['name']}",
            'color': kw.AXES[axis]['color'],
            'brief': kw.AXES[axis].get('brief', ''),
            'thresholds': [
                {'count': int(t), 'effect': str(eff)}
                for t, eff in zip(kw.RESONANCE_THRESHOLDS, kw.resonance_for(RULESET)[axis])
            ],
        }
        for axis in kw.AXIS_ORDER
    ]
    bonds_glossary = [
        {
            'id': row['id'],
            'name': row['name'],
            'category': row['category'],
            'element': row.get('element'),
            'color': _bond_color(row),
            'thresholds': [
                {'count': int(st['count']), 'effect': str(st['effect'])}
                for st in row['thresholds']
            ],
            'description': row.get('description', ''),
        }
        for row in arena_bonds.catalog()
    ]

    lab_count = sum(1 for u in units if u['build_card']['source'] == 'lab')
    return {
        'ok': True,
        'ruleset': RULESET,
        'count': len(units),
        'lab_count': lab_count,
        'item_count': len(items_summary),
        'mech_item_count': sum(1 for it in items_summary.values() if it['is_mech']),
        'normal_item_count': sum(1 for it in items_summary.values() if not it['is_mech']),
        'technique_count': len(techniques_summary),
        'units': units,
        'axes': axes_glossary,
        'bonds': bonds_glossary,
        'techniques': list(techniques_summary.values()),
        'items': list(items_summary.values()),
        'rules_notes': {
            'trait_is_signature': 'arena_v4 中旧 62 条物种特性已整合，每只宝可梦的特性就是它的专属机制（自动触发、不耗能量、不占技能位）。',
            'star2_pre_evo': '非传说单位 2★ 在实战与回放中显示为进化前形态名称（如雷丘 2★ 显示皮卡丘、喷火龙 2★ 显示火恐龙），专属机制仍按最终形态生效。',
            'technique_uses': '学习机每战可用次数等于携带者星级，每只最多学习 1 个学习机，需满足属性相性。',
            'legendary_limit': '4–5 费传说单位每队限 1 只且固定为 1★，天生自带主轴 3★ 质变强化。',
        },
    }


def get_unit_profile(unit_ref: Any) -> dict[str, Any] | None:
    """Lookup one unit profile by final species ID or `unit:<id>` / `sig:<id>` ref."""
    final = studio_build_pack.parse_unit_ref(unit_ref)
    if final is None:
        return None
    catalog = export_unit_profiles()
    for u in catalog['units']:
        if u['final'] == final:
            return u
    return None
