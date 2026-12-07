#!/usr/bin/env python3
"""PokeTactics full card-pool provides/needs exporter & build synergy graph analyzer (Phase 2).

Exports all 73 units, 18 teaching machines, and 18 mechanism items into a
`game-kit/schemas/build-pack.v1.schema.json`-compliant `build_pool`, and runs
the deterministic 3-column layered synergy graph + 8 structural diagnostics
(mirroring `game-kit/modules/build-graph/analyze.ts`).

Read-only with respect to `sim/`; never mutates gameplay rules or save state.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / 'sim', ROOT / 'tools' / 'acceptance', ROOT / 'tools' / 'mockups'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import studio_specs  # noqa: E402

# Authentic PokeTactics Chinese element labels & colors (for unified custom picker)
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

# Canonical keyword -> resource token mapping (consistent with effect-vocab.v1)
KEYWORD_TO_TOKEN: dict[str, str] = {
    'burn': '层:burn',
    'toxin': '层:toxin',
    'shock': '层:shock',
    'frost': '层:frost',
    'exposed': '破绽',
    'daunt': '威压',
    'control': '受控',
    'impact': '位移',
    'field': '场地',
    'charge': '充能',
    'echo': '回响',
    'drain': '低能量',
    'shield': '护盾',
    'heal': '治疗',
    'retaliate': '反伤',
    'combo': '连段',
    'spread': '溅射',
    'last_stand': '掉血',
}

# Engine ID -> canonical provides/needs tokens
ENGINE_PROVIDE_TOKEN: dict[str, str] = {
    'wall': '岩墙',
    'rain': '下雨',
    'sun': '放晴',
}
ENGINE_NEED_TOKEN: dict[str, str] = {
    'wall': '被挡住',
    'rain': '下雨',
    'sun': '放晴',
}

# Mechanism items (sim/arena_mech_items.MECH_ITEMS) -> provides / tiered needs tokens
MECH_ITEM_TOKENS: dict[str, dict[str, list[str]]] = {
    'boomerang': {'provides': ['溅射', '连段'], 'needs': [], 'needs_bonus': [], 'needs_natural': []},
    'impact_gauntlet': {'provides': ['位移'], 'needs': [], 'needs_bonus': ['被挡住'], 'needs_natural': []},
    'echo_bell': {'provides': ['回响'], 'needs': [], 'needs_bonus': ['充能'], 'needs_natural': []},
    'flame_orb': {'provides': ['层:burn'], 'needs': [], 'needs_bonus': [], 'needs_natural': []},
    'toxic_orb': {'provides': ['层:toxin'], 'needs': [], 'needs_bonus': [], 'needs_natural': []},
    'static_glove': {'provides': ['受控', '麻痹', '层:shock'], 'needs': [], 'needs_bonus': [], 'needs_natural': []},
    'taunt_bell': {'provides': ['受控', '被攻击'], 'needs': [], 'needs_bonus': ['反伤|护盾'], 'needs_natural': []},
    'red_card': {'provides': ['位移'], 'needs': [], 'needs_bonus': ['被挡住'], 'needs_natural': ['被攻击']},
    'weakness_policy': {'provides': ['充能'], 'needs': [], 'needs_bonus': [], 'needs_natural': ['掉血']},
    'reaper_scale': {'provides': ['充能'], 'needs': [], 'needs_bonus': [], 'needs_natural': ['残血敌人']},
    'revival_seed': {'provides': ['护盾', '治疗'], 'needs': [], 'needs_bonus': [], 'needs_natural': ['队友掉血']},
    'rally_whistle': {'provides': ['充能'], 'needs': [], 'needs_bonus': [], 'needs_natural': []},
    'mirror_coat': {'provides': ['反伤'], 'needs': [], 'needs_bonus': [], 'needs_natural': ['被攻击']},
    'lightning_rod': {'provides': ['低能量', '层:shock'], 'needs': [], 'needs_bonus': [], 'needs_natural': []},
    'safety_goggles': {'provides': [], 'needs': [], 'needs_bonus': ['下雨|放晴'], 'needs_natural': []},
    'light_clay': {'provides': ['护盾'], 'needs': ['护盾'], 'needs_bonus': [], 'needs_natural': []},
    'expert_belt': {'provides': ['破绽'], 'needs': [], 'needs_bonus': [], 'needs_natural': []},
    'kings_rock': {'provides': ['受控'], 'needs': [], 'needs_bonus': [], 'needs_natural': ['残血敌人']},
}

# Normal obtainable items (25 non-mech items in items.obtainable('arena_v4')) -> provides / tiered needs tokens
NORMAL_ITEM_TOKENS: dict[str, dict[str, list[str]]] = {
    'blast_core': {'provides': ['溅射'], 'needs': [], 'needs_bonus': [], 'needs_natural': []},
    'clarity_charm': {'provides': ['护盾'], 'needs': [], 'needs_bonus': ['治疗'], 'needs_natural': []},
    'contagion_orb': {'provides': ['溅射'], 'needs': [], 'needs_bonus': ['层:burn|层:toxin'], 'needs_natural': []},
    'damp_rock': {'provides': ['下雨'], 'needs': [], 'needs_bonus': ['下雨'], 'needs_natural': []},
    'dew_charm': {'provides': ['治疗'], 'needs': [], 'needs_bonus': ['治疗'], 'needs_natural': []},
    'drain_fang': {'provides': ['治疗'], 'needs': [], 'needs_bonus': [], 'needs_natural': []},
    'escape_pack': {'provides': ['位移', '护盾'], 'needs': [], 'needs_bonus': [], 'needs_natural': ['掉血']},
    'grounding_cloak': {'provides': [], 'needs': [], 'needs_bonus': [], 'needs_natural': []},
    'healing_needle': {'provides': [], 'needs': [], 'needs_bonus': [], 'needs_natural': []},
    'heart_bell': {'provides': ['护盾'], 'needs': [], 'needs_bonus': ['治疗'], 'needs_natural': []},
    'heat_rock': {'provides': ['放晴'], 'needs': [], 'needs_bonus': ['放晴'], 'needs_natural': []},
    'heavy_boots': {'provides': [], 'needs': [], 'needs_bonus': [], 'needs_natural': []},
    'leftovers': {'provides': ['治疗'], 'needs': [], 'needs_bonus': [], 'needs_natural': []},
    'life_orb': {'provides': [], 'needs': [], 'needs_bonus': [], 'needs_natural': []},
    'metronome': {'provides': ['连段'], 'needs': [], 'needs_bonus': [], 'needs_natural': []},
    'mind_crystal': {'provides': ['充能'], 'needs': [], 'needs_bonus': [], 'needs_natural': []},
    'pulse_band': {'provides': ['充能'], 'needs': [], 'needs_bonus': ['连段'], 'needs_natural': []},
    'quick_claw': {'provides': ['充能'], 'needs': [], 'needs_bonus': [], 'needs_natural': []},
    'relay_coil': {'provides': ['护盾'], 'needs': [], 'needs_bonus': ['充能'], 'needs_natural': []},
    'sash': {'provides': [], 'needs': [], 'needs_bonus': [], 'needs_natural': ['掉血']},
    'storm_chime': {'provides': ['充能'], 'needs': [], 'needs_bonus': ['位移'], 'needs_natural': []},
    'tide_shell': {'provides': ['护盾'], 'needs': [], 'needs_bonus': [], 'needs_natural': ['被攻击']},
    'torrent_orb': {'provides': ['充能'], 'needs': [], 'needs_bonus': [], 'needs_natural': []},
    'trap_lens': {'provides': ['场地'], 'needs': [], 'needs_bonus': ['场地'], 'needs_natural': []},
    'ward_bracer': {'provides': [], 'needs': [], 'needs_bonus': ['护盾'], 'needs_natural': []},
}

NATURAL_NEED_TOKENS: frozenset[str] = frozenset({'被攻击', '掉血', '队友掉血', '残血敌人', '近身贴脸'})

EXTRA_TOKENS: dict[str, dict[str, Any]] = {
    '岩墙': {'label': '岩墙', 'rare': True, 'engine': 'wall', 'color': '#c0a47a', 'implies': ['被挡住']},
    '被挡住': {'label': '被挡住', 'rare': True, 'engine': 'wall', 'color': '#c0a47a'},
    '下雨': {'label': '下雨', 'rare': True, 'engine': 'rain', 'color': '#58a6ff'},
    '放晴': {'label': '放晴', 'rare': True, 'engine': 'sun', 'color': '#ff9e42'},
    '位移': {'label': '位移', 'rare': False, 'engine': 'wall', 'color': '#e09a58'},
    '受控': {'label': '受控', 'rare': False, 'color': '#8f85f0'},
    '麻痹': {'label': '麻痹', 'rare': True, 'color': '#ffd84a', 'implies': ['受控']},
    '破绽': {'label': '破绽', 'rare': False, 'color': '#e06072'},
    '威压': {'label': '威压', 'rare': False, 'color': '#9b77c4'},
    '场地': {'label': '场地', 'rare': False, 'color': '#c0a47a', 'implies': ['岩钉']},
    '岩钉': {'label': '岩钉', 'rare': False, 'color': '#c0a47a'},
    '护盾': {'label': '护盾', 'rare': False, 'color': '#7bc6f2'},
    '治疗': {'label': '治疗', 'rare': False, 'color': '#62c484'},
    '充能': {'label': '充能', 'rare': False, 'color': '#f2c94c'},
    '回响': {'label': '回响', 'rare': False, 'color': '#6bd4ff'},
    '低能量': {'label': '低能量', 'rare': False, 'color': '#7c8ce0'},
    '反伤': {'label': '反伤', 'rare': False, 'color': '#d88252'},
    '连段': {'label': '连段', 'rare': False, 'color': '#e68c50'},
    '溅射': {'label': '溅射', 'rare': False, 'color': '#6cb8e6'},
    '被攻击': {'label': '被攻击', 'rare': False, 'color': '#c97c5d', 'needTier': 'natural'},
    '掉血': {'label': '掉血', 'rare': False, 'color': '#d06262', 'needTier': 'natural'},
    '队友掉血': {'label': '队友掉血', 'rare': False, 'color': '#d06262', 'needTier': 'natural'},
    '残血敌人': {'label': '残血敌人', 'rare': False, 'color': '#c45252', 'needTier': 'natural'},
    '近身贴脸': {'label': '近身贴脸', 'rare': False, 'color': '#c97c5d', 'needTier': 'natural'},
    '层:burn': {'label': '灼烧', 'rare': False, 'color': '#ff8a3c'},
    '层:toxin': {'label': '剧毒', 'rare': False, 'color': '#b56ae0'},
    '层:shock': {'label': '感电', 'rare': False, 'color': '#ffd84a'},
    '层:frost': {'label': '寒霜', 'rare': False, 'color': '#86dcff'},
}

PRESET_BUILDS: list[dict[str, Any]] = [
    {
        'schema_version': 2,
        'kind': 'build_pack',
        'game': 'poketactics',
        'id': 'wall_slam_6',
        'name': '钉墙推阵（6人）',
        'pitch': '隆隆岩与大钢蛇立岩墙，怪力带吼叫打撞墙擒拿，配幸福蛋护航',
        'pieces': [
            {'ref': 'unit:68', 'note': '怪力 · 墙角擒拿', 'technique': 'roar'},
            {'ref': 'unit:76', 'note': '隆隆岩 · 立岩墙'},
            {'ref': 'unit:208', 'note': '大钢蛇 · 岩墙+拉拽'},
            {'ref': 'unit:248', 'note': '班基拉斯 · 岩墙前排'},
            {'ref': 'unit:40', 'note': '胖可丁 · 睡眠控场'},
            {'ref': 'unit:242', 'note': '幸福蛋 · 治疗护盾'},
        ],
        'playtest': {'opponent': 'bot:final', 'stage': 'final', 'use_formation': True, 'seed': 7, 'seeds': [7, 19, 42]},
    },
    {
        'schema_version': 2,
        'kind': 'build_pack',
        'game': 'poketactics',
        'id': 'missing_wall_demo',
        'name': '缺环演示（待补岩墙）',
        'pitch': '怪力需要被挡住或受控但尚未配置岩墙/控制制造者，点击缺环候选一键补齐',
        'pieces': [
            {'ref': 'unit:68', 'note': '怪力 · 缺岩墙与控场'},
            {'ref': 'unit:130', 'note': '暴鲤龙 · 雨天前排'},
            {'ref': 'unit:6', 'note': '喷火龙 · 灼烧远程'},
        ],
        'playtest': {'opponent': 'bot:final', 'stage': 'final', 'use_formation': True, 'seed': 7, 'seeds': [7, 19, 42]},
    },
    {
        'schema_version': 2,
        'kind': 'build_pack',
        'game': 'poketactics',
        'id': 'rain_shock_6',
        'name': '雨天感电队（6人）',
        'pitch': '乐天河童与暴鲤龙开雨天，雷丘带打雷配合电灯怪与水系打感电与充能',
        'pieces': [
            {'ref': 'unit:272', 'note': '乐天河童 · 下雨制造者'},
            {'ref': 'unit:130', 'note': '暴鲤龙 · 雨天前排'},
            {'ref': 'unit:26', 'note': '雷丘 · 感电爆发', 'technique': 'thunder'},
            {'ref': 'unit:171', 'note': '电灯怪 · 破绽充能'},
            {'ref': 'unit:9', 'note': '水箭龟 · 远程水系'},
            {'ref': 'unit:134', 'note': '水伊布 · 续航护盾'},
        ],
        'playtest': {'opponent': 'bot:final', 'stage': 'final', 'use_formation': True, 'seed': 7, 'seeds': [7, 19, 42]},
    },
    {
        'schema_version': 2,
        'kind': 'build_pack',
        'game': 'poketactics',
        'id': 'control_exec_6',
        'name': '控场处刑队（6人）',
        'pitch': '胖可丁/蔓藤怪铺受控与破绽触发处刑反应，配合异常叠层收割',
        'pieces': [
            {'ref': 'unit:40', 'note': '胖可丁 · 群体控场'},
            {'ref': 'unit:114', 'note': '蔓藤怪 · 定身破绽'},
            {'ref': 'unit:68', 'note': '怪力 · 受控擒拿'},
            {'ref': 'unit:94', 'note': '耿鬼 · 追击收割'},
            {'ref': 'unit:31', 'note': '尼多后 · 剧毒前排'},
            {'ref': 'unit:242', 'note': '幸福蛋 · 治疗护盾'},
        ],
        'playtest': {'opponent': 'bot:final', 'stage': 'final', 'use_formation': True, 'seed': 7, 'seeds': [7, 19, 42]},
    },
]


def _uniq(seq: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in seq:
        t = str(item or '').strip()
        if not t or t in seen:
            continue
        seen.add(t)
        out.append(t)
    return out


def _split_alts(token: str) -> list[str]:
    return _uniq(token.split('|'))


def _expand_provided(raw_token: str, token_defs: dict[str, dict[str, Any]]) -> list[tuple[str, str]]:
    """Return list of (target_token, via_raw_token) following `implies` transitively."""
    out: list[tuple[str, str]] = [(raw_token, raw_token)]
    visited = {raw_token}
    queue = [raw_token]
    while queue:
        cur = queue.pop(0)
        for nxt in (token_defs.get(cur) or {}).get('implies') or ():
            if nxt and nxt not in visited:
                visited.add(nxt)
                out.append((nxt, raw_token))
                queue.append(nxt)
    return out


def export_build_pool(vocab: dict[str, Any] | None = None) -> dict[str, Any]:
    """Export full PokeTactics card pool (73 units + 18 teaching machines + 43 obtainable items)
    as build-pack.v1/v2 build_pool (including innate skill provides, 3-tier needs, and groups)."""
    import arena_bonds
    import arena_engines as eng
    import arena_families as fam
    import arena_keywords as kw
    import arena_mech_items as mi
    import arena_signatures as sg
    import arena_skills
    import items as items_mod
    import studio_unit_profiles as sup
    import techniques as tech_mod
    from data import pokedex

    vocab = vocab or studio_specs.export_vocab()
    dex = pokedex()
    specs = studio_specs.export_all_signatures(vocab)
    final_to_family = {path[-1]: fid for fid, (_c, paths) in fam.FAMILIES.items() for path in paths}

    # 1. Tokens dictionary (merge vocab tokens + canonical extra tokens)
    tokens: dict[str, dict[str, Any]] = {}
    for tok, meta in (vocab.get('tokens') or {}).items():
        tokens[tok] = {
            k: v
            for k, v in meta.items()
            if k in ('label', 'rare', 'engine', 'category', 'color', 'implies', 'description')
        }
    for tok, meta in EXTRA_TOKENS.items():
        merged = dict(tokens.get(tok, {}))
        merged.update(meta)
        tokens[tok] = merged

    # 2. Engines dictionary
    engines: dict[str, dict[str, Any]] = {}
    engine_colors = {'wall': '#c0a47a', 'rain': '#58a6ff', 'sun': '#ff9e42'}
    for eid, edef in eng.ENGINES.items():
        engines[eid] = {
            'name': edef['name'],
            'provide': edef['provide'],
            'need': edef['need'],
            'provides': [ENGINE_PROVIDE_TOKEN[eid]],
            'needs': [ENGINE_NEED_TOKEN[eid]],
            'color': engine_colors.get(eid, '#b8923f'),
            'description': edef['rule'],
        }

    # 3. Reactions (all 10 arena_keywords.REACTIONS)
    reactions: list[dict[str, Any]] = []
    reaction_colors = {
        'blaze_toxin': '#ff6a3c',
        'steam': '#a8d8d0',
        'shatter': '#86dcff',
        'overload': '#ffe066',
        'execution': '#ff4a4a',
        'spike_trap': '#c0a47a',
        'resonance': '#ffd86a',
        'shield_bash': '#8fd8ff',
        'tidal': '#6ad0ff',
        'venom_flurry': '#b56ae0',
    }
    for rid, rdef in kw.REACTIONS.items():
        req_tokens = [KEYWORD_TO_TOKEN.get(k, k) for k in rdef['keys']]
        reactions.append({
            'id': rid,
            'name': rdef['name'],
            'requires': req_tokens,
            'produces': [],
            'color': reaction_colors.get(rid, '#7a3fa3'),
            'description': str(rdef.get('desc') or rdef.get('text') or ''),
        })

    # 3b. Group definitions (6 resonance axes + 17 element bonds + 8 tactic bonds)
    groups: list[dict[str, Any]] = []
    res_texts = kw.resonance_for('arena_v4')
    for axis in kw.AXIS_ORDER:
        spec_ax = kw.AXES[axis]
        groups.append({
            'id': f'axis:{axis}',
            'name': f"共鸣·{spec_ax['name']}",
            'category': 'resonance',
            'color': spec_ax['color'],
            'thresholds': [
                {'count': int(t), 'label': f'{t}档', 'effect': str(eff)}
                for t, eff in zip(kw.RESONANCE_THRESHOLDS, res_texts[axis])
            ],
            'description': spec_ax.get('brief', ''),
        })
    for brow in arena_bonds.catalog():
        groups.append({
            'id': f"bond:{brow['id']}",
            'name': brow['name'],
            'category': brow['category'],
            'color': TYPE_COLORS.get(brow.get('element') or '', '#6f5938'),
            'thresholds': [
                {'count': int(st['count']), 'label': f"{st['count']}档", 'effect': str(st['effect'])}
                for st in brow['thresholds']
            ],
            'description': str(brow.get('description') or '')[:240],
        })

    pieces: list[dict[str, Any]] = []
    existing_cores: list[dict[str, Any]] = []

    # 4. All 73 units (sorted by cost -> dex for clean default ordering)
    arena_tech_ids = list(tech_mod.ids_for('arena_v4'))
    for final in sorted(sg.SIGNATURES, key=lambda f: (kw.route_cost(f), f)):
        sid = f'sig:{final}'
        spec = specs[sid]
        raw_sig = sg.SIGNATURES[final]
        rec = dex.species_record(final)
        name = rec.get('name_zh') or str(final)
        types = list(rec.get('types') or ())
        derived = studio_specs.derive_tokens(spec, vocab)
        eng_tags = eng.tags(final, types)

        # Innate skill provides (from sim/arena_keywords.SKILL_KEYWORDS + arena_skills.skill_of)
        innate_sk = arena_skills.skill_of(final)
        innate_provides: list[str] = []
        for sk_kw, sk_role in kw.SKILL_KEYWORDS.get(innate_sk.get('arch', ''), ()):
            if sk_role == 'produce' and sk_kw in KEYWORD_TO_TOKEN:
                innate_provides.append(KEYWORD_TO_TOKEN[sk_kw])
        if innate_sk.get('category') in ('heal', 'cleanse') and '治疗' not in innate_provides:
            innate_provides.append('治疗')
        if innate_sk.get('category') in ('shield', 'guard') and '护盾' not in innate_provides:
            innate_provides.append('护盾')
        if innate_sk.get('category') == 'energy' and '充能' not in innate_provides:
            innate_provides.append('充能')

        provides = list(derived['provides']) + list(innate_provides)
        # Classify signature needs: trigger/condition needs are required (unless natural combat condition);
        # effect-only amplification needs (e.g. `push` -> `被挡住`) are optional bonus gains.
        trig_cond_spec = {**spec, 'effects': []}
        tc_derived = studio_specs.derive_tokens(trig_cond_spec, vocab)
        tc_needs_set = set(tc_derived['needs'])
        raw_sig_needs = list(derived['needs'])
        needs: list[str] = []
        needs_bonus: list[str] = []
        needs_natural: list[str] = []

        for tok in raw_sig_needs:
            alts = _split_alts(tok)
            if alts and all(a in NATURAL_NEED_TOKENS for a in alts):
                needs_natural.append(tok)
            elif tok in tc_needs_set:
                needs.append(tok)
            else:
                needs_bonus.append(tok)

        for eid in eng_tags['provides']:
            if eid in ENGINE_PROVIDE_TOKEN:
                provides.append(ENGINE_PROVIDE_TOKEN[eid])
        # Engine amplification tags (rain/sun/wall from type/knockback) are optional bonus gains
        # unless already required by the signature itself (e.g. Machamp's 被挡住|受控).
        sig_need_alts = {alt for t in needs for alt in _split_alts(t)}
        for eid in eng_tags['needs']:
            etok = ENGINE_NEED_TOKEN.get(eid)
            if not etok:
                continue
            if etok in sig_need_alts:
                continue
            # If this unit itself already provides this engine (e.g. Ludicolo provides rain),
            # no need to list it as an unmet bonus either.
            if eid in eng_tags['provides']:
                continue
            needs_bonus.append(etok)

        # Include primary keyword token (if not already provided or needed)
        fam_kws = list(kw.FAMILY_AXES.get(final, ()))
        for kword in fam_kws:
            ktok = KEYWORD_TO_TOKEN.get(kword)
            if not ktok:
                continue
            if kword == spec['keyword'] and ktok not in needs and ktok not in needs_natural:
                provides.append(ktok)

        axis = kw.KEYWORDS[spec['keyword']]['axis']
        axis_color = kw.AXES[axis]['color']
        axis_name = kw.AXES[axis]['name']
        kw_name = kw.KEYWORDS[spec['keyword']]['name']
        cond_keys = [c['is'] for c in spec.get('conditions') or []]
        eff_keys = [e['do'] for e in spec.get('effects') or []]
        cost = kw.route_cost(final)
        fid = final_to_family.get(final, final)
        is_rare = fid in fam.RARE
        role_key = fam.role_of(final)
        types_zh = [TYPE_ZH.get(t, t) for t in types]
        type_colors = [TYPE_COLORS.get(t, axis_color) for t in types]

        # Per-star learnable teaching machines, star-stage names & bonds (exact match to combat.Battle)
        learnable_by_star: dict[str, list[str]] = {}
        star_names: dict[str, str] = {}
        bonds_by_star: dict[str, list[str]] = {}
        for st_lv in (1, 2, 3):
            eff_st = 1 if is_rare else st_lv
            st_piece = fam.make_piece(fid, eff_st, final)
            star_names[str(st_lv)] = st_piece.name
            bonds_by_star[str(st_lv)] = list(arena_bonds.memberships(st_piece.species_id))
            learnable_by_star[str(st_lv)] = [
                tid for tid in arena_tech_ids
                if tech_mod.compatible_species(st_piece.species_id, tid, 'arena_v4')
            ]
        routes_meta = [
            {
                'id': r['id'],
                'name': r['name'],
                'two_name': r['two']['name'],
                'two_text': r['two']['text'],
                'three_name': r['three']['name'],
                'three_text': r['three']['text'],
                'axis': r['two']['axis'],
                'keyword_name': r['two']['keyword_name'],
            }
            for r in kw.routes_for(final)
        ]

        unit_axes = _uniq([kw.KEYWORDS[k]['axis'] for k in fam_kws if k in kw.KEYWORDS])
        unit_groups = [f'axis:{ax}' for ax in unit_axes] + [f'bond:{bid}' for bid in arena_bonds.memberships(final)]

        pieces.append({
            'ref': f'unit:{final}',
            'kind': 'unit',
            'name': name,
            'subtitle': spec['name'],
            'cost': cost,
            'color': axis_color,
            'sprite': f'/demo/sprite/{final}.png',
            'tags': _uniq(types + fam_kws + [spec['keyword']]),
            'provides': _uniq(provides),
            'innate_provides': _uniq(innate_provides),
            'needs': _uniq(needs),
            'needs_bonus': _uniq(needs_bonus),
            'needs_natural': _uniq(needs_natural),
            'groups': unit_groups,
            'group_identity': f'fam:{fid}',
            'engines_provides': list(eng_tags['provides']),
            'engines_needs': list(eng_tags['needs']),
            'spec_id': sid,
            'core': [str(raw_sig['core'][0]), str(raw_sig['core'][1])],
            'trigger': spec['trigger']['on'],
            'conditions': cond_keys,
            'effects': eff_keys,
            'meta': {
                'final': final,
                'family_id': fid,
                'rare': is_rare,
                'pool_copies': fam.POOL_BY_COST.get(cost, 18),
                'role': role_key,
                'role_zh': ROLE_ZH.get(role_key, role_key),
                'types': types,
                'types_zh': types_zh,
                'type_colors': type_colors,
                'axis': axis,
                'axis_name': axis_name,
                'axes': unit_axes,
                'keyword': spec['keyword'],
                'keyword_name': kw_name,
                'innate_skill_name': innate_sk['name'],
                'learnable_by_star': learnable_by_star,
                'star_names': star_names,
                'bonds_by_star': bonds_by_star,
                'routes': routes_meta,
            },
        })

        existing_cores.append({
            'id': sid,
            'owner': name,
            'name': spec['name'],
            'core': [str(raw_sig['core'][0]), str(raw_sig['core'][1])],
            'trigger': spec['trigger']['on'],
            'conditions': cond_keys,
            'effects': eff_keys,
        })

    # 5. All 18 teaching machines (with real Chinese effect descriptions, not placeholder copy)
    for row in tech_mod.catalog('arena_v4'):
        tid = row['id']
        t_kw = eng.TECHNIQUE_KEYWORDS.get(tid)
        t_tags = eng.TECHNIQUE_TAGS.get(tid, {})
        provides: list[str] = []
        needs_bonus: list[str] = []
        if tid in eng.TECHNIQUE_MARKS:
            mark, _n = eng.TECHNIQUE_MARKS[tid]
            provides.append(f'层:{mark}')
        if t_kw and t_kw in KEYWORD_TO_TOKEN:
            provides.append(KEYWORD_TO_TOKEN[t_kw])
        for eid in t_tags.get('provides', ()):
            if eid in ENGINE_PROVIDE_TOKEN:
                provides.append(ENGINE_PROVIDE_TOKEN[eid])
        for eid in t_tags.get('needs', ()):
            if eid in ENGINE_NEED_TOKEN:
                needs_bonus.append(ENGINE_NEED_TOKEN[eid])
        t_axis = kw.KEYWORDS[t_kw]['axis'] if t_kw in kw.KEYWORDS else None
        color = kw.AXES[t_axis]['color'] if t_axis else '#646854'
        tm_cat = str(row.get('category') or tech_mod.category_of(tid) or 'support')
        full_desc = str(row.get('description') or '')
        eff_text = full_desc.split('【构筑】', 1)[0].strip() if '【构筑】' in full_desc else full_desc
        pieces.append({
            'ref': f'technique:{tid}',
            'kind': 'technique',
            'name': f"学习机·{row['name']}",
            'subtitle': eff_text[:90] if eff_text else (eng.TECHNIQUE_NOTES.get(tid) or '技能机'),
            'cost': 2,
            'color': color,
            'tags': _uniq([t_kw] if t_kw else []),
            'provides': _uniq(provides),
            'needs': [],
            'needs_bonus': _uniq(needs_bonus),
            'groups': [f'axis:{t_axis}'] if t_axis else [],
            'engines_provides': list(t_tags.get('provides', ())),
            'engines_needs': list(t_tags.get('needs', ())),
            'meta': {
                'technique_id': tid,
                'category': tm_cat,
                'category_zh': TM_CATEGORY_ZH.get(tm_cat, tm_cat),
                'keyword': t_kw,
                'keyword_name': kw.KEYWORDS[t_kw]['name'] if t_kw in kw.KEYWORDS else None,
                'axis': t_axis,
                'compatibility': row.get('compatibility') or '',
                'learn_types': list(row.get('learn_types') or ()),
                'effect_text': eff_text,
                'description': full_desc,
            },
        })

    # 6. All 43 obtainable items (18 mechanism items + 25 normal items)
    item_cat = items_mod.catalog('arena_v4')
    obtainable_ordered = (
        [iid for iid in mi.MECH_ITEMS if iid in item_cat]
        + sorted(iid for iid in items_mod.obtainable('arena_v4') if iid not in mi.MECH_ITEMS and iid in item_cat)
    )
    for iid in obtainable_ordered:
        idef = item_cat[iid]
        is_mech = iid in mi.MECH_ITEMS
        is_treasure = bool(idef.get('treasure'))
        tok_row = MECH_ITEM_TOKENS.get(iid) if is_mech else NORMAL_ITEM_TOKENS.get(iid)
        tok_row = tok_row or {'provides': [], 'needs': [], 'needs_bonus': [], 'needs_natural': []}
        full_desc = sup._item_description(iid)
        item_kws = [k for k, _ in kw.ITEM_KEYWORDS.get(iid, ()) if k in kw.KEYWORDS]
        item_axes = _uniq([kw.KEYWORDS[k]['axis'] for k in item_kws])
        guide = mi.GUIDE.get(iid)
        cat_zh = ('机制装备·秘宝' if is_treasure else '机制装备') if is_mech else '普通道具'
        pieces.append({
            'ref': f'item:{iid}',
            'kind': 'item',
            'name': f"装备·{idef['name']}",
            'subtitle': full_desc[:90] if full_desc else idef['name'],
            'cost': 2 if is_treasure else 1,
            'color': '#b8923f' if is_treasure else ('#5c7c6c' if is_mech else '#6c7a89'),
            'tags': _uniq((['treasure'] if is_treasure else (['mech_item'] if is_mech else ['normal_item'])) + item_kws),
            'provides': _uniq(list(tok_row.get('provides') or [])),
            'needs': _uniq(list(tok_row.get('needs') or [])),
            'needs_bonus': _uniq(list(tok_row.get('needs_bonus') or [])),
            'needs_natural': _uniq(list(tok_row.get('needs_natural') or [])),
            'groups': [f'axis:{ax}' for ax in item_axes],
            'engines_provides': ['rain'] if iid == 'damp_rock' else (['sun'] if iid == 'heat_rock' else []),
            'engines_needs': ['wall'] if '被挡住' in (tok_row.get('needs') or []) else [],
            'meta': {
                'item_id': iid,
                'is_mech': is_mech,
                'item_group': 'mech' if is_mech else 'normal',
                'treasure': is_treasure,
                'category_zh': cat_zh,
                'description': full_desc,
                'keywords': item_kws,
                'keyword_names': [kw.KEYWORDS[k]['name'] for k in item_kws],
                'axes': item_axes,
                'guide_role': guide[0] if guide else None,
                'guide_line': guide[1] if guide else None,
            },
        })

    return {
        'schema_version': 1,
        'kind': 'build_pool',
        'game': 'poketactics',
        'version': 'arena_v4',
        'description': 'PokeTactics full arena_v4 build pool (73 units + 18 teaching machines + 43 obtainable items).',
        'tokens': tokens,
        'engines': engines,
        'reactions': reactions,
        'groups': groups,
        'pieces': pieces,
        'existing_cores': existing_cores,
    }


def _token_label(token: str, token_defs: dict[str, dict[str, Any]]) -> str:
    if token in token_defs and token_defs[token].get('label'):
        return str(token_defs[token]['label'])
    alts = _split_alts(token)
    if len(alts) > 1:
        return ' / '.join(str((token_defs.get(a) or {}).get('label') or a) for a in alts)
    return token


def _token_rare(token: str, token_defs: dict[str, dict[str, Any]]) -> bool:
    if token in token_defs and 'rare' in token_defs[token]:
        return bool(token_defs[token]['rare'])
    return any(bool((token_defs.get(a) or {}).get('rare')) for a in _split_alts(token))


def _token_engine(token: str, token_defs: dict[str, dict[str, Any]]) -> str | None:
    if token in token_defs and token_defs[token].get('engine'):
        return str(token_defs[token]['engine'])
    for a in _split_alts(token):
        eng = (token_defs.get(a) or {}).get('engine')
        if eng:
            return str(eng)
    return None


def _effective_provides(provides: list[str], token_defs: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for raw in provides:
        for target, via in _expand_provided(raw, token_defs):
            lst = out.setdefault(target, [])
            if via not in lst:
                lst.append(via)
    return out


def _rank_candidates(
    missing_tokens: list[str],
    pool_pieces: list[dict[str, Any]],
    in_build_refs: set[str],
    token_defs: dict[str, dict[str, Any]],
    max_candidates: int,
) -> tuple[int, list[dict[str, Any]]]:
    rows: list[dict[str, Any]] = []
    for cand in pool_pieces:
        if cand['ref'] in in_build_refs:
            continue
        pmap = _effective_provides(cand.get('provides') or [], token_defs)
        fills: list[str] = []
        vias: list[str] = []
        for miss in missing_tokens:
            for alt in _split_alts(miss):
                sources = pmap.get(alt)
                if sources:
                    if alt not in fills:
                        fills.append(alt)
                    for v in sources:
                        if v not in vias:
                            vias.append(v)
        if not fills:
            continue
        rare_bonus = sum(2 for t in fills if _token_rare(t, token_defs))
        direct_bonus = 1 if any(t in (cand.get('provides') or []) for t in fills) else 0
        # Prefer units and teaching machines ahead of items slightly when filling a team
        kind_bonus = 2 if cand.get('kind') == 'unit' else (1 if cand.get('kind') == 'technique' else 0)
        score = len(fills) * 10 + rare_bonus + direct_bonus + kind_bonus
        row: dict[str, Any] = {
            'ref': cand['ref'],
            'name': cand['name'],
            'kind': cand['kind'],
            'fillsTokens': fills,
            'providedVia': vias,
            'score': score,
        }
        for opt in ('subtitle', 'cost', 'color', 'sprite'):
            if cand.get(opt) is not None:
                row[opt] = cand[opt]
        rows.append(row)

    rows.sort(key=lambda r: (-r['score'], r.get('cost', 99), r['ref']))
    return len(rows), rows[:max_candidates]


def _is_accessory_kind(kind: str) -> bool:
    return kind in ('item', 'technique')


def _resolve_need_tier(
    need_raw: str,
    piece: dict[str, Any],
    token_defs: dict[str, dict[str, Any]],
) -> str:
    explicit = (piece.get('needTiers') or {}).get(need_raw)
    if explicit in ('required', 'bonus', 'natural'):
        return explicit
    if need_raw in (piece.get('needsNatural') or ()):
        return 'natural'
    if need_raw in (piece.get('needsBonus') or ()):
        return 'bonus'
    exact_tier = (token_defs.get(need_raw) or {}).get('needTier')
    if exact_tier in ('required', 'bonus', 'natural'):
        return exact_tier
    alts = _split_alts(need_raw)
    if alts:
        tiers = [
            (piece.get('needTiers') or {}).get(a)
            or (token_defs.get(a) or {}).get('needTier')
            or 'required'
            for a in alts
        ]
        if all(t == 'natural' for t in tiers):
            return 'natural'
        if all(t in ('bonus', 'natural') for t in tiers):
            return 'bonus'
    return 'required'


def _collect_tiered_needs(
    piece: dict[str, Any],
    token_defs: dict[str, dict[str, Any]],
) -> list[tuple[str, str]]:
    seen: dict[str, str] = {}
    rank = {'required': 3, 'bonus': 2, 'natural': 1}

    def _add(tok: str, tier: str) -> None:
        prev = seen.get(tok)
        if not prev or rank[tier] > rank[prev]:
            seen[tok] = tier

    for tok in piece.get('needs') or ():
        _add(tok, _resolve_need_tier(tok, piece, token_defs))
    for tok in piece.get('needsBonus') or ():
        _add(tok, (piece.get('needTiers') or {}).get(tok) or 'bonus')
    for tok in piece.get('needsNatural') or ():
        _add(tok, (piece.get('needTiers') or {}).get(tok) or 'natural')
    return list(seen.items())


def analyze_build_graph(
    pack: dict[str, Any],
    pool: dict[str, Any] | None = None,
    vocab: dict[str, Any] | None = None,
    *,
    max_candidates: int = 6,
) -> dict[str, Any]:
    """Compute 3-column layered synergy graph and all 8 diagnostics (pure & deterministic)."""
    vocab = vocab or studio_specs.export_vocab()
    pool = pool or export_build_pool(vocab)
    token_defs: dict[str, dict[str, Any]] = copy.deepcopy(pool.get('tokens') or {})
    pool_by_ref = {p['ref']: p for p in pool.get('pieces') or []}

    # Collect inline effect_spec overrides
    inline_specs: list[dict[str, Any]] = []
    seen_spec_ids: set[str] = set()
    for val in (pack.get('overrides') or {}).values():
        if isinstance(val, dict) and val.get('kind') == 'effect_spec' and val.get('id') not in seen_spec_ids:
            seen_spec_ids.add(val['id'])
            inline_specs.append(val)

    def _spec_matches_piece(sp: dict[str, Any], piece: dict[str, Any]) -> bool:
        if piece.get('specId') == sp.get('id') or piece['ref'] == sp.get('id'):
            return True
        owner = sp.get('owner') or {}
        if isinstance(owner, dict) and owner.get('kind') and owner.get('ref'):
            if piece['ref'] == f"{owner['kind']}:{owner['ref']}":
                return True
        return False

    # 1. Resolve pieces (supporting both build-pack.v1 and v2 unit-bound technique/item)
    pieces: list[dict[str, Any]] = []
    seen_refs: set[str] = set()
    pending_attached: list[tuple[str, str]] = []
    for entry in pack.get('pieces') or []:
        if isinstance(entry, str):
            ref, ov = entry, {}
        elif isinstance(entry, dict) and entry.get('ref'):
            ref, ov = str(entry['ref']), entry
        else:
            continue
        if ref in seen_refs:
            continue
        seen_refs.add(ref)
        base = pool_by_ref.get(ref) or {}
        tech_raw = ov.get('technique')
        item_raw = ov.get('item')
        tech_id = (str(tech_raw).strip()[10:] if str(tech_raw).strip().startswith('technique:') else str(tech_raw).strip()) if isinstance(tech_raw, str) and tech_raw.strip() else None
        item_id = (str(item_raw).strip()[5:] if str(item_raw).strip().startswith('item:') else str(item_raw).strip()) if isinstance(item_raw, str) and item_raw.strip() else None

        resolved: dict[str, Any] = {
            'ref': ref,
            'kind': ov.get('kind') or base.get('kind') or 'other',
            'name': ov.get('name') or base.get('name') or ov.get('note') or ref,
            'subtitle': base.get('subtitle'),
            'note': ov.get('note'),
            'cost': base.get('cost'),
            'color': base.get('color'),
            'sprite': base.get('sprite'),
            'tags': list(base.get('tags') or []),
            'provides': _uniq(list(ov.get('provides') if ov.get('provides') is not None else (base.get('provides') or []))),
            'innateProvides': _uniq(list(ov.get('innate_provides') if ov.get('innate_provides') is not None else (base.get('innate_provides') or []))),
            'needs': _uniq(list(ov.get('needs') if ov.get('needs') is not None else (base.get('needs') or []))),
            'needsBonus': _uniq(list(ov.get('needs_bonus') if ov.get('needs_bonus') is not None else (base.get('needs_bonus') or []))),
            'needsNatural': _uniq(list(ov.get('needs_natural') if ov.get('needs_natural') is not None else (base.get('needs_natural') or []))),
            'needTiers': {**(base.get('need_tiers') or {}), **(ov.get('need_tiers') or {})},
            'groups': _uniq(list(ov.get('groups') if ov.get('groups') is not None else (base.get('groups') or []))),
            'groupIdentity': ov.get('group_identity') or base.get('group_identity'),
            'enginesProvides': _uniq(list(ov.get('engines_provides') or base.get('engines_provides') or [])),
            'enginesNeeds': _uniq(list(ov.get('engines_needs') or base.get('engines_needs') or [])),
            'specId': base.get('spec_id'),
            'core': ov.get('core') or base.get('core'),
            'trigger': base.get('trigger'),
            'conditions': list(base.get('conditions') or []) if base.get('conditions') is not None else None,
            'effects': list(base.get('effects') or []) if base.get('effects') is not None else None,
            'draft': bool(ov.get('draft')),
            'inPool': bool(base),
            'meta': {**(base.get('meta') or {}), **(ov.get('meta') or {})},
        }
        if ov.get('star') is not None:
            resolved['star'] = ov['star']
        if ov.get('route') is not None:
            resolved['route'] = ov['route']
        if tech_id is not None:
            resolved['technique'] = tech_id
            pending_attached.append((f'technique:{tech_id}', ref))
        if item_id is not None:
            resolved['item'] = item_id
            pending_attached.append((f'item:{item_id}', ref))
        if ov.get('pos') is not None:
            resolved['pos'] = ov['pos']

        matched_spec = next((sp for sp in inline_specs if _spec_matches_piece(sp, resolved)), None)
        if matched_spec:
            resolved['draft'] = True
            resolved['specId'] = matched_spec['id']
            resolved['subtitle'] = matched_spec['name']
            resolved['trigger'] = matched_spec['trigger']['on']
            resolved['conditions'] = [c['is'] for c in matched_spec.get('conditions') or []]
            resolved['effects'] = [e['do'] for e in matched_spec.get('effects') or []]
            resolved['core'] = matched_spec.get('core') or [
                resolved['trigger'],
                '+'.join(resolved['effects']) or 'none',
            ]
            derived = studio_specs.derive_tokens(matched_spec, vocab)
            eng_provs = [t for t in resolved['provides'] if _token_engine(t, token_defs)]
            eng_needs = [t for t in resolved['needs'] if _token_engine(t, token_defs)]
            resolved['provides'] = _uniq(eng_provs + resolved['innateProvides'] + derived['provides'])
            sig_req: list[str] = []
            sig_nat: list[str] = []
            for t in derived['needs']:
                alts = _split_alts(t)
                if alts and all(a in NATURAL_NEED_TOKENS for a in alts):
                    sig_nat.append(t)
                else:
                    sig_req.append(t)
            resolved['needs'] = _uniq(eng_needs + sig_req)
            resolved['needsNatural'] = _uniq(sig_nat)
        pieces.append(resolved)

    for att_ref, owner_ref in pending_attached:
        if att_ref in seen_refs:
            existing = next((p for p in pieces if p['ref'] == att_ref), None)
            if existing and not existing.get('attachedTo'):
                existing['attachedTo'] = owner_ref
            continue
        base = pool_by_ref.get(att_ref)
        if not base:
            continue
        seen_refs.add(att_ref)
        pieces.append({
            'ref': att_ref,
            'kind': base.get('kind') or 'other',
            'name': base.get('name') or att_ref,
            'subtitle': base.get('subtitle'),
            'note': None,
            'cost': base.get('cost'),
            'color': base.get('color'),
            'sprite': base.get('sprite'),
            'attachedTo': owner_ref,
            'tags': list(base.get('tags') or []),
            'provides': _uniq(list(base.get('provides') or [])),
            'innateProvides': _uniq(list(base.get('innate_provides') or [])),
            'needs': _uniq(list(base.get('needs') or [])),
            'needsBonus': _uniq(list(base.get('needs_bonus') or [])),
            'needsNatural': _uniq(list(base.get('needs_natural') or [])),
            'needTiers': dict(base.get('need_tiers') or {}),
            'groups': _uniq(list(base.get('groups') or [])),
            'groupIdentity': base.get('group_identity'),
            'enginesProvides': _uniq(list(base.get('engines_provides') or [])),
            'enginesNeeds': _uniq(list(base.get('engines_needs') or [])),
            'specId': base.get('spec_id'),
            'core': base.get('core'),
            'trigger': base.get('trigger'),
            'conditions': list(base.get('conditions') or []) if base.get('conditions') is not None else None,
            'effects': list(base.get('effects') or []) if base.get('effects') is not None else None,
            'draft': False,
            'inPool': True,
            'meta': {**(base.get('meta') or {}), 'attachedTo': owner_ref},
        })

    piece_by_ref = {p['ref']: p for p in pieces}
    in_build_refs = set(piece_by_ref)

    # Identify mounted accessories (unit-bound techniques & items in v2)
    mounted_refs: set[str] = set()
    attachments_by_host: dict[str, list[dict[str, Any]]] = {}
    for p in pieces:
        att_to = p.get('attachedTo')
        if att_to and att_to != p['ref'] and att_to in piece_by_ref:
            mounted_refs.add(p['ref'])
            attachments_by_host.setdefault(att_to, []).append(p)
    top_level_pieces = [p for p in pieces if p['ref'] not in mounted_refs]

    host_raw_provides: dict[str, list[str]] = {}
    piece_pmaps: dict[str, dict[str, list[str]]] = {}
    host_self_trigger_maps: dict[str, dict[str, list[str]]] = {}
    host_tiered_needs: dict[str, list[tuple[str, str, bool]]] = {}
    tier_rank = {'required': 3, 'bonus': 2, 'natural': 1}

    for host in top_level_pieces:
        atts = attachments_by_host.get(host['ref'], [])
        combined_provs = _uniq(
            list(host['provides'])
            + list(host.get('innateProvides') or [])
            + [tok for a in atts for tok in a['provides']]
        )
        host_raw_provides[host['ref']] = combined_provs
        piece_pmaps[host['ref']] = _effective_provides(combined_provs, token_defs)
        self_trig_toks = _uniq(
            list(host.get('innateProvides') or [])
            + [tok for a in atts for tok in a['provides']]
        )
        host_self_trigger_maps[host['ref']] = _effective_provides(self_trig_toks, token_defs)

        merged_needs: dict[str, tuple[str, bool]] = {}
        for tok, tier in _collect_tiered_needs(host, token_defs):
            prev = merged_needs.get(tok)
            if not prev or tier_rank[tier] > tier_rank[prev[0]]:
                merged_needs[tok] = (tier, False)
        for a in atts:
            for tok, tier in _collect_tiered_needs(a, token_defs):
                prev = merged_needs.get(tok)
                if not prev or tier_rank[tier] > tier_rank[prev[0]]:
                    merged_needs[tok] = (tier, True)
        host_tiered_needs[host['ref']] = [(tok, info[0], info[1]) for tok, info in merged_needs.items()]

    def _summary(p: dict[str, Any]) -> dict[str, Any]:
        s: dict[str, Any] = {'ref': p['ref'], 'name': p['name'], 'kind': p['kind']}
        if p.get('draft'):
            s['draft'] = True
        return s

    # 2. Match providers -> resources -> consumers (cross-host edges; mounted accessories route via host)
    resources_acc: dict[str, dict[str, Any]] = {}

    def _ensure_res(tok: str) -> dict[str, Any]:
        if tok not in resources_acc:
            resources_acc[tok] = {
                'token': tok,
                'providers': {},
                'consumers': {},
                'via_by_provider': {},
                'via_tokens': set(),
                'missing': False,
            }
        return resources_acc[tok]

    consumed_raw: set[tuple[str, str]] = set()
    piece_links: list[dict[str, Any]] = []
    piece_link_keys: set[tuple[str, str, str]] = set()

    def _add_link(frm: str, to: str, tok: str, via: str | None = None) -> None:
        if frm == to:
            return
        k = (frm, to, tok)
        if k in piece_link_keys:
            return
        piece_link_keys.add(k)
        piece_links.append({'from': frm, 'to': to, 'token': tok, 'via': via})

    missing_by_need: dict[str, dict[str, Any]] = {}
    bonus_by_need: dict[str, dict[str, Any]] = {}
    natural_by_need: dict[str, dict[str, Any]] = {}

    for consumer in top_level_pieces:
        for need_raw, tier, from_att in host_tiered_needs.get(consumer['ref'], ()):
            alts = _split_alts(need_raw)
            matched_any = False
            for alt in alts:
                matched_provs = []
                for provider in top_level_pieces:
                    if provider['ref'] == consumer['ref']:
                        continue
                    vias = piece_pmaps[provider['ref']].get(alt)
                    if vias:
                        matched_provs.append((provider, vias))
                if matched_provs:
                    matched_any = True
                    acc = _ensure_res(alt)
                    acc['consumers'][consumer['ref']] = _summary(consumer)
                    for provider, vias in matched_provs:
                        acc['providers'][provider['ref']] = _summary(provider)
                        evias = acc['via_by_provider'].setdefault(provider['ref'], [])
                        for v in vias:
                            if v not in evias:
                                evias.append(v)
                            acc['via_tokens'].add(v)
                            consumed_raw.add((provider['ref'], v))
                        _add_link(provider['ref'], consumer['ref'], alt, vias[0] if vias[0] != alt else None)
            if not matched_any:
                # Non-circular self-satisfaction (innate skill or mounted accessory; host provides for mounted accessory)
                if from_att:
                    self_map = _effective_provides(
                        _uniq(list(consumer['provides']) + list(consumer.get('innateProvides') or [])),
                        token_defs,
                    )
                else:
                    self_map = host_self_trigger_maps[consumer['ref']]
                self_matched = False
                for alt in alts:
                    svias = self_map.get(alt)
                    if svias:
                        self_matched = True
                        for v in svias:
                            consumed_raw.add((consumer['ref'], v))
                if self_matched:
                    continue

                if tier == 'natural':
                    nentry = natural_by_need.setdefault(
                        need_raw,
                        {'token': need_raw, 'alternatives': alts, 'needed_by': {}},
                    )
                    nentry['needed_by'][consumer['ref']] = _summary(consumer)
                elif tier == 'bonus':
                    bentry = bonus_by_need.setdefault(
                        need_raw,
                        {'token': need_raw, 'alternatives': alts, 'needed_by': {}},
                    )
                    bentry['needed_by'][consumer['ref']] = _summary(consumer)
                else:
                    mentry = missing_by_need.setdefault(
                        need_raw,
                        {'token': need_raw, 'alternatives': alts, 'needed_by': {}},
                    )
                    mentry['needed_by'][consumer['ref']] = _summary(consumer)
                    acc = _ensure_res(need_raw)
                    acc['consumers'][consumer['ref']] = _summary(consumer)
                    acc['missing'] = True

    # 3. Reactions
    edges: list[dict[str, Any]] = []
    edge_ids: set[str] = set()

    def _add_edge(edge: dict[str, Any]) -> None:
        if edge['id'] not in edge_ids:
            edge_ids.add(edge['id'])
            edges.append(edge)

    reaction_nodes: list[dict[str, Any]] = []
    for reaction in pool.get('reactions') or []:
        provs_by_req: dict[str, list[dict[str, Any]]] = {}
        missing_reqs: list[str] = []
        for req_tok in reaction['requires']:
            alts = _split_alts(req_tok)
            found: list[dict[str, Any]] = []
            seen_f: set[str] = set()
            for provider in top_level_pieces:
                for alt in alts:
                    if piece_pmaps[provider['ref']].get(alt) and provider['ref'] not in seen_f:
                        seen_f.add(provider['ref'])
                        found.append(_summary(provider))
            provs_by_req[req_tok] = found
            if not found:
                missing_reqs.append(req_tok)

        if not missing_reqs:
            for req_tok in reaction['requires']:
                for alt in _split_alts(req_tok):
                    for provider in top_level_pieces:
                        vias = piece_pmaps[provider['ref']].get(alt)
                        if vias:
                            acc = _ensure_res(alt)
                            acc['providers'][provider['ref']] = _summary(provider)
                            evias = acc['via_by_provider'].setdefault(provider['ref'], [])
                            for v in vias:
                                if v not in evias:
                                    evias.append(v)
                                acc['via_tokens'].add(v)
                                consumed_raw.add((provider['ref'], v))
                            _add_edge({
                                'id': f"reaction_in:{alt}->reaction:{reaction['id']}",
                                'kind': 'reaction_in',
                                'from': f'res:{alt}',
                                'to': f"reaction:{reaction['id']}",
                                'token': alt,
                                'label': _token_label(alt, token_defs),
                                'rare': _token_rare(alt, token_defs),
                                'inCycle': False,
                            })
            reaction_nodes.append({
                'id': reaction['id'],
                'name': reaction['name'],
                'requires': list(reaction['requires']),
                'produces': list(reaction.get('produces') or []),
                'color': reaction.get('color'),
                'description': reaction.get('description'),
                'status': 'active',
                'missingRequires': [],
                'providersByRequire': provs_by_req,
                'candidates': [],
            })
        elif len(missing_reqs) == 1 and len(reaction['requires']) >= 2:
            _, cands = _rank_candidates(missing_reqs, pool.get('pieces') or [], in_build_refs, token_defs, min(4, max_candidates))
            reaction_nodes.append({
                'id': reaction['id'],
                'name': reaction['name'],
                'requires': list(reaction['requires']),
                'produces': list(reaction.get('produces') or []),
                'color': reaction.get('color'),
                'description': reaction.get('description'),
                'status': 'partial',
                'missingRequires': missing_reqs,
                'providersByRequire': provs_by_req,
                'candidates': cands,
            })

    # 4. Unconsumed providers (铺了没人收)
    unconsumed_by_tok: dict[str, dict[str, dict[str, Any]]] = {}
    for p in top_level_pieces:
        for raw in host_raw_provides.get(p['ref'], ()):
            if (p['ref'], raw) not in consumed_raw:
                unconsumed_by_tok.setdefault(raw, {})[p['ref']] = _summary(p)
    unconsumed_providers = []
    for tok in sorted(unconsumed_by_tok):
        provs = list(unconsumed_by_tok[tok].values())
        lbl = _token_label(tok, token_defs)
        unconsumed_providers.append({
            'token': tok,
            'label': lbl,
            'rare': _token_rare(tok, token_defs),
            'providedBy': provs,
            'severity': 'hint',
            'summary': f"〔{lbl}〕已由 {' / '.join(p['name'] for p in provs)} 铺出，但当前阵容没人兑现",
        })

    # 5. Cycles (闭环)
    adj: dict[str, list[dict[str, Any]]] = {}
    for link in piece_links:
        adj.setdefault(link['from'], []).append(link)
    for lst in adj.values():
        lst.sort(key=lambda l: (l['to'], l['token']))

    cycles: list[dict[str, Any]] = []
    seen_cycles: set[str] = set()
    cycle_pairs: set[tuple[str, str, str]] = set()
    for start_ref in sorted(piece_by_ref):
        stack_refs = [start_ref]
        stack_toks: list[str] = []
        visited = {start_ref}

        def _dfs(cur: str) -> None:
            if len(stack_refs) > 6:
                return
            for link in adj.get(cur, ()):
                nxt = link['to']
                if nxt == start_ref and len(stack_refs) >= 2:
                    c_pieces = list(stack_refs)
                    c_toks = stack_toks + [link['token']]
                    ckey = '|'.join(['->'.join(c_pieces), '->'.join(c_toks)])
                    if ckey not in seen_cycles:
                        seen_cycles.add(ckey)
                        for idx, u in enumerate(c_pieces):
                            v = c_pieces[(idx + 1) % len(c_pieces)]
                            cycle_pairs.add((u, v, c_toks[idx]))
                        sums = [_summary(piece_by_ref[r]) for r in c_pieces]
                        tlbls = [_token_label(t, token_defs) for t in c_toks]
                        path_lbl = ' → '.join(tlbls + [tlbls[0]])
                        piece_path = ' → '.join([s['name'] for s in sums] + [sums[0]['name']])
                        cycles.append({
                            'id': f'cycle:{len(cycles) + 1}',
                            'pieces': sums,
                            'tokens': c_toks,
                            'pathLabel': path_lbl,
                            'summary': f'循环引擎（{path_lbl}）：{piece_path}',
                        })
                    continue
                if nxt < start_ref or nxt in visited:
                    continue
                visited.add(nxt)
                stack_refs.append(nxt)
                stack_toks.append(link['token'])
                _dfs(nxt)
                stack_toks.pop()
                stack_refs.pop()
                visited.remove(nxt)

        _dfs(start_ref)

    def _prov_in_cycle(pref: str, tok: str) -> bool:
        return any(u == pref and t == tok for (u, _v, t) in cycle_pairs)

    def _cons_in_cycle(cref: str, tok: str) -> bool:
        return any(v == cref and t == tok for (_u, v, t) in cycle_pairs)

    # 6. Resource nodes & piece<->resource edges
    active_react_reqs = {
        alt
        for r in reaction_nodes
        if r['status'] == 'active'
        for req in r['requires']
        for alt in _split_alts(req)
    }
    resource_nodes: list[dict[str, Any]] = []
    for tok, acc in sorted(
        resources_acc.items(),
        key=lambda kv: (1 if kv[1]['missing'] else 0, 0 if _token_rare(kv[0], token_defs) else 1, kv[0]),
    ):
        provs = list(acc['providers'].values())
        cons = list(acc['consumers'].values())
        status = 'missing' if acc['missing'] else ('active' if (cons or tok in active_react_reqs) else 'unconsumed')
        tdef = token_defs.get(tok) or {}
        rnode: dict[str, Any] = {
            'token': tok,
            'label': _token_label(tok, token_defs),
            'rare': _token_rare(tok, token_defs),
            'status': status,
            'providers': provs,
            'consumers': cons,
            'viaTokens': sorted(acc['via_tokens']),
        }
        eng_id = _token_engine(tok, token_defs)
        if eng_id:
            rnode['engine'] = eng_id
        if tdef.get('color'):
            rnode['color'] = tdef['color']
        resource_nodes.append(rnode)

        for prov in provs:
            vias = acc['via_by_provider'].get(prov['ref']) or [tok]
            via = vias[0] if vias[0] != tok else None
            edge: dict[str, Any] = {
                'id': f"provides:{prov['ref']}->res:{tok}",
                'kind': 'provides',
                'from': prov['ref'],
                'to': f'res:{tok}',
                'token': tok,
                'label': _token_label(via or tok, token_defs),
                'rare': _token_rare(via or tok, token_defs),
                'inCycle': _prov_in_cycle(prov['ref'], tok),
            }
            if via:
                edge['via'] = via
            _add_edge(edge)

        for con in cons:
            _add_edge({
                'id': f"needs:res:{tok}->{con['ref']}",
                'kind': 'needs',
                'from': f'res:{tok}',
                'to': con['ref'],
                'token': tok,
                'label': _token_label(tok, token_defs),
                'rare': _token_rare(tok, token_defs),
                'inCycle': _cons_in_cycle(con['ref'], tok),
            })

    # 7. Degrees
    active_res_set = {r['token'] for r in resource_nodes if r['status'] == 'active'}
    in_deg = {p['ref']: 0 for p in pieces}
    out_deg = {p['ref']: 0 for p in pieces}
    fed_tokens: dict[str, set[str]] = {p['ref']: set() for p in pieces}
    for edge in edges:
        if edge['kind'] == 'provides' and edge['token'] in active_res_set:
            out_deg[edge['from']] = out_deg.get(edge['from'], 0) + 1
        elif edge['kind'] == 'needs' and edge['token'] in active_res_set:
            in_deg[edge['to']] = in_deg.get(edge['to'], 0) + 1
            fed_tokens.setdefault(edge['to'], set()).add(edge['token'])

    # 8. Core (核心 — items & techniques NEVER win core)
    core_eligible = [p for p in top_level_pieces if not _is_accessory_kind(p['kind'])]
    payoffs = [p for p in core_eligible if in_deg[p['ref']] > 0]
    core_pool = payoffs or [p for p in core_eligible if out_deg[p['ref']] > 0]
    core = None
    if core_pool:
        best = sorted(
            core_pool,
            key=lambda p: (
                -(in_deg[p['ref']] + out_deg[p['ref']]),
                -in_deg[p['ref']],
                -sum(1 for t in fed_tokens[p['ref']] if _token_rare(t, token_defs)),
                p['ref'],
            ),
        )[0]
        ft = sorted(fed_tokens[best['ref']])
        flbls = '、'.join(f'〔{_token_label(t, token_defs)}〕' for t in ft)
        core = {
            'piece': _summary(best),
            'inDegree': in_deg[best['ref']],
            'outDegree': out_deg[best['ref']],
            'score': in_deg[best['ref']] + out_deg[best['ref']],
            'fedByTokens': ft,
            'summary': (
                f"核心兑现：{best['name']}（吃 {flbls}，入边 {in_deg[best['ref']]} / 出边 {out_deg[best['ref']]}）"
                if flbls
                else f"核心枢纽：{best['name']}（出边 {out_deg[best['ref']]}）"
            ),
        }

    # 9. Missing links (缺环 + 候选)
    missing_links: list[dict[str, Any]] = []
    for tok, mentry in sorted(missing_by_need.items(), key=lambda kv: (0 if _token_rare(kv[0], token_defs) else 1, kv[0])):
        needed_by = list(mentry['needed_by'].values())
        supply_count, candidates = _rank_candidates([tok], pool.get('pieces') or [], in_build_refs, token_defs, max_candidates)
        lbl = _token_label(tok, token_defs)
        cand_text = f" → 候选：{' / '.join(c['name'] for c in candidates[:4])}" if candidates else '（卡池暂无可用制造者）'
        row = {
            'token': tok,
            'alternatives': mentry['alternatives'],
            'label': lbl,
            'rare': _token_rare(tok, token_defs),
            'neededBy': needed_by,
            'poolSupplyCount': supply_count,
            'candidates': candidates,
            'summary': f"{' / '.join(p['name'] for p in needed_by)} 需要〔{lbl}〕，缺制造者{cand_text}",
        }
        eng_id = _token_engine(tok, token_defs)
        if eng_id:
            row['engine'] = eng_id
        missing_links.append(row)

    bonus_needs = [
        {
            'token': tok,
            'alternatives': bentry['alternatives'],
            'label': _token_label(tok, token_defs),
            'tier': 'bonus',
            'neededBy': list(bentry['needed_by'].values()),
            'summary': f"{' / '.join(p['name'] for p in bentry['needed_by'].values())} 可选吃〔{_token_label(tok, token_defs)}〕增益（非必需，不报缺环）",
        }
        for tok, bentry in sorted(bonus_by_need.items())
    ]
    natural_needs = [
        {
            'token': tok,
            'alternatives': nentry['alternatives'],
            'label': _token_label(tok, token_defs),
            'tier': 'natural',
            'neededBy': list(nentry['needed_by'].values()),
            'summary': f"{' / '.join(p['name'] for p in nentry['needed_by'].values())} 依赖战斗自然条件〔{_token_label(tok, token_defs)}〕（无需制造者）",
        }
        for tok, nentry in sorted(natural_by_need.items())
    ]

    # 10. Islands (孤岛 — mounted accessories nest inside carrier, never standalone islands)
    islands = [
        {'piece': _summary(p), 'summary': f"「{p['name']}」和当前阵容没有任何联动边"}
        for p in top_level_pieces
        if in_deg[p['ref']] == 0 and out_deg[p['ref']] == 0
    ]

    # 11. Build type (引擎型 / 自然型)
    rare_tokens = sorted({r['token'] for r in resource_nodes if r['rare'] and r['status'] != 'unconsumed'})
    active_engines_set = {r['engine'] for r in resource_nodes if r.get('engine') and r['status'] == 'active'}
    missing_engines_set = {r['engine'] for r in resource_nodes if r.get('engine') and r['status'] == 'missing'}

    def _has_required_eng_need(p: dict[str, Any], eid: str) -> bool:
        tneeds = host_tiered_needs.get(p['ref'], ())
        matching = [tier for tok, tier, _fa in tneeds if _token_engine(tok, token_defs) == eid]
        if matching:
            return any(t == 'required' for t in matching)
        return eid in p['enginesNeeds']

    for p in top_level_pieces:
        atts = attachments_by_host.get(p['ref'], [])
        p_eng_provs = _uniq(list(p['enginesProvides']) + [e for a in atts for e in a['enginesProvides']])
        p_eng_needs = _uniq(list(p['enginesNeeds']) + [e for a in atts for e in a['enginesNeeds']])
        for e in p_eng_provs:
            if any(
                q['ref'] != p['ref']
                and (e in q['enginesNeeds'] or any(e in a['enginesNeeds'] for a in attachments_by_host.get(q['ref'], [])))
                for q in top_level_pieces
            ):
                active_engines_set.add(e)
        for e in p_eng_needs:
            if not _has_required_eng_need(p, e):
                continue
            if not any(
                q['ref'] != p['ref']
                and (e in q['enginesProvides'] or any(e in a['enginesProvides'] for a in attachments_by_host.get(q['ref'], [])))
                for q in top_level_pieces
            ):
                missing_engines_set.add(e)
    missing_engines_set -= active_engines_set
    is_engine = bool(rare_tokens or active_engines_set or missing_engines_set)
    active_engines = sorted(active_engines_set)
    missing_engines = sorted(missing_engines_set)
    eng_defs = pool.get('engines') or {}
    eng_name = lambda eid: (eng_defs.get(eid) or {}).get('name') or eid  # noqa: E731
    if is_engine:
        if active_engines:
            miss_tail = f"；缺引擎：{' / '.join(eng_name(e) for e in missing_engines)}" if missing_engines else ''
            bt_summary = f"引擎型（已启动：{' / '.join(eng_name(e) for e in active_engines)}{miss_tail}）"
        else:
            bt_summary = f"引擎型（依赖稀有条件：{'、'.join('〔' + _token_label(t, token_defs) + '〕' for t in rare_tokens)}）"
    else:
        bt_summary = '自然型（不依赖稀有引擎条件，靠通用资源联动）'
    build_type = {
        'kind': 'engine' if is_engine else 'natural',
        'label': '引擎型' if is_engine else '自然型',
        'rareTokens': rare_tokens,
        'activeEngines': active_engines,
        'missingEngines': missing_engines,
        'summary': bt_summary,
    }

    # 12. Chains (串联)
    in_links: dict[str, list[dict[str, Any]]] = {}
    out_links: dict[str, list[dict[str, Any]]] = {}
    for link in piece_links:
        in_links.setdefault(link['to'], []).append(link)
        out_links.setdefault(link['from'], []).append(link)
    chains: list[dict[str, Any]] = []
    seen_chains: set[tuple[str, str, str, str, str]] = set()
    for relay in pieces:
        for inc in in_links.get(relay['ref'], ()):
            for out in out_links.get(relay['ref'], ()):
                if inc['from'] == out['to'] or inc['token'] == out['token']:
                    continue
                ckey = (inc['from'], relay['ref'], out['to'], inc['token'], out['token'])
                if ckey in seen_chains:
                    continue
                seen_chains.add(ckey)
                fp = piece_by_ref[inc['from']]
                tp = piece_by_ref[out['to']]
                feng = _token_engine(inc['token'], token_defs) or (fp['enginesProvides'][0] if fp['enginesProvides'] else None)
                teng = _token_engine(out['token'], token_defs) or (tp['enginesNeeds'][0] if tp['enginesNeeds'] else None)
                eng_chain = bool((feng and teng and feng != teng) or (_token_rare(inc['token'], token_defs) and _token_rare(out['token'], token_defs)))
                lbl = f"{_token_label(inc['token'], token_defs)} → {_token_label(out['token'], token_defs)}"
                row = {
                    'id': f'chain:{len(chains) + 1}',
                    'fromPiece': _summary(fp),
                    'relayPiece': _summary(relay),
                    'toPiece': _summary(tp),
                    'inputToken': inc['token'],
                    'outputToken': out['token'],
                    'engineChain': eng_chain,
                    'label': lbl,
                    'summary': f"{'引擎串联' if eng_chain else '资源串联'}（{lbl}）：{fp['name']} → {relay['name']} → {tp['name']}",
                }
                if feng:
                    row['fromEngine'] = feng
                if teng:
                    row['toEngine'] = teng
                chains.append(row)
    chains.sort(key=lambda c: (0 if c['engineChain'] else 1, c['id']))

    # 13. Collisions (撞车)
    collisions: list[dict[str, Any]] = []
    existing_cores = list(pool.get('existing_cores') or [])
    seen_col_pairs: set[tuple[str, str]] = set()
    for sp in inline_specs:
        trig = sp['trigger']['on']
        conds = [c['is'] for c in sp.get('conditions') or []]
        effs = [e['do'] for e in sp.get('effects') or []]
        sp_core = sp.get('core') or [trig, '+'.join(effs) or 'none']
        sp_shape = f"{trig}|{'+'.join(conds)}|{'+'.join(effs)}"
        owner = sp.get('owner') or {}
        owner_ref = f"{owner.get('kind')}:{owner.get('ref')}" if owner.get('kind') and owner.get('ref') else None
        sp_name = f"{owner['name']}·{sp['name']}" if owner.get('name') else sp['name']
        for other in existing_cores:
            if other['id'] == sp['id'] or (owner_ref and other['id'] == owner_ref):
                continue
            if owner_ref and owner_ref.startswith('unit:') and other['id'] == f"sig:{owner_ref[5:]}":
                continue
            o_shape = (
                f"{other['trigger']}|{'+'.join(other.get('conditions') or [])}|{'+'.join(other.get('effects') or [])}"
                if other.get('trigger') and other.get('effects') is not None
                else None
            )
            exact = bool(o_shape and o_shape == sp_shape)
            core_eq = sp_core[0] == other['core'][0] and sp_core[1] == other['core'][1]
            if not exact and not core_eq:
                continue
            pk = (sp['id'], other['id'])
            if pk in seen_col_pairs:
                continue
            seen_col_pairs.add(pk)
            mlbl = other['name'] if other['owner'] == other['name'] else f"{other['owner']}·{other['name']}"
            collisions.append({
                'sourceId': sp['id'],
                'sourceName': sp_name,
                'matchId': other['id'],
                'matchOwner': other['owner'],
                'matchName': other['name'],
                'core': list(other['core']),
                'severity': 'exact' if exact else 'core',
                'summary': (
                    f"「{sp_name}」与「{mlbl}」结构完全撞车（{other['core'][0]} → {other['core'][1]}）"
                    if exact
                    else f"「{sp_name}」与「{mlbl}」核心（{other['core'][0]}, {other['core'][1]}）重复"
                ),
            })

    # 14. 3-column layered layout (mounted accessories nest inside carrier `attachments`)
    connected = [p for p in top_level_pieces if in_deg[p['ref']] > 0 or out_deg[p['ref']] > 0]
    pure_makers = sum(1 for p in connected if in_deg[p['ref']] == 0 and out_deg[p['ref']] > 0)
    pure_consumers = sum(1 for p in connected if in_deg[p['ref']] > 0 and out_deg[p['ref']] == 0)
    piece_nodes: list[dict[str, Any]] = []
    relay_idx = 0
    for p in pieces:
        if p['ref'] in mounted_refs:
            anode: dict[str, Any] = {
                'ref': p['ref'],
                'name': p['name'],
                'kind': p['kind'],
                'draft': p['draft'],
                'role': 'attached',
                'column': 'attached',
                'inDegree': 0,
                'outDegree': 0,
                'isCore': False,
                'provides': p['provides'],
                'needs': p['needs'],
            }
            for opt in ('subtitle', 'cost', 'color', 'sprite', 'attachedTo'):
                if p.get(opt) is not None:
                    anode[opt] = p[opt]
            piece_nodes.append(anode)
            continue

        ind, outd = in_deg[p['ref']], out_deg[p['ref']]
        if ind == 0 and outd == 0:
            role, col = 'island', 'islands'
        elif ind == 0 and outd > 0:
            role, col = 'maker', 'makers'
        elif ind > 0 and outd == 0:
            role, col = 'consumer', 'consumers'
        else:
            role = 'relay'
            if outd > ind:
                col = 'makers'
            elif ind > outd:
                col = 'consumers'
            elif pure_makers == 0 and pure_consumers == 0:
                col = 'makers' if relay_idx % 2 == 0 else 'consumers'
                relay_idx += 1
            elif pure_makers == 0:
                col = 'makers'
            else:
                col = 'consumers'
        raw_atts = attachments_by_host.get(p['ref'], [])
        attachments = [
            {
                'ref': a['ref'],
                'name': a['name'],
                'kind': a['kind'],
                **({'subtitle': a['subtitle']} if a.get('subtitle') else {}),
                **({'color': a['color']} if a.get('color') else {}),
                'provides': a['provides'],
                'needs': a['needs'],
            }
            for a in raw_atts
        ]
        pnode: dict[str, Any] = {
            'ref': p['ref'],
            'name': p['name'],
            'kind': p['kind'],
            'draft': p['draft'],
            'role': role,
            'column': col,
            'inDegree': ind,
            'outDegree': outd,
            'isCore': bool(core and core['piece']['ref'] == p['ref']),
            'provides': host_raw_provides.get(p['ref'], p['provides']),
            'needs': p['needs'],
        }
        if attachments:
            pnode['attachments'] = attachments
        for opt in ('subtitle', 'cost', 'color', 'sprite', 'star', 'route', 'technique', 'item', 'pos', 'attachedTo'):
            if p.get(opt) is not None:
                pnode[opt] = p[opt]
        piece_nodes.append(pnode)

    col_by_ref = {n['ref']: n['column'] for n in piece_nodes}
    for edge in edges:
        if edge['kind'] == 'provides' and col_by_ref.get(edge['from']) == 'consumers':
            edge['kind'] = 'feedback'

    # 15. Exact battle-aligned resonance & bonds group counts (P1-4)
    import studio_unit_profiles as sup
    team_groups = sup.compute_team_groups(pack)
    groups_list = team_groups['groups']
    active_groups = [g for g in groups_list if g['tierIndex'] > 0]

    diagnostics = {
        'core': core,
        'missingLinks': missing_links,
        'bonusNeeds': bonus_needs,
        'naturalNeeds': natural_needs,
        'islands': islands,
        'unconsumedProviders': unconsumed_providers,
        'cycles': cycles,
        'buildType': build_type,
        'chains': chains,
        'collisions': collisions,
        'activeGroups': active_groups,
    }
    return {
        'schema_version': 1,
        'kind': 'build_graph_report',
        'game': pack.get('game') or pool.get('game') or 'poketactics',
        'packId': pack.get('id') or 'custom',
        'packName': pack.get('name') or '自定义构筑',
        'pitch': pack.get('pitch'),
        'pieces': pieces,
        'nodes': {
            'pieces': piece_nodes,
            'resources': resource_nodes,
            'reactions': reaction_nodes,
        },
        'edges': edges,
        'layout': {
            'makers': [n for n in piece_nodes if n['column'] == 'makers'],
            'resources': resource_nodes,
            'consumers': [n for n in piece_nodes if n['column'] == 'consumers'],
            'islands': [n for n in piece_nodes if n['column'] == 'islands'],
            'reactions': reaction_nodes,
        },
        'groups': groups_list,
        'teamGroups': team_groups,
        'diagnostics': diagnostics,
    }


def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description='PokeTactics full card-pool provides/needs exporter & build graph CLI')
    sub = ap.add_subparsers(dest='cmd', required=True)
    p_pool = sub.add_parser('export-pool', help='Export full build_pool JSON (build-pack.v1)')
    p_pool.add_argument('--out', help='Write to file instead of stdout')
    p_an = sub.add_parser('analyze', help='Analyze a build_pack JSON against PokeTactics pool')
    p_an.add_argument('pack', help='Path to build_pack JSON')
    p_an.add_argument('--out', help='Write report JSON to file')
    args = ap.parse_args(argv)

    if args.cmd == 'export-pool':
        text = json.dumps(export_build_pool(), ensure_ascii=False, indent=2) + '\n'
        if args.out:
            Path(args.out).write_text(text, encoding='utf-8')
        else:
            print(text, end='')
        return 0
    if args.cmd == 'analyze':
        pack = json.loads(Path(args.pack).read_text(encoding='utf-8'))
        report = analyze_build_graph(pack)
        text = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
        if args.out:
            Path(args.out).write_text(text, encoding='utf-8')
        else:
            print(text, end='')
        return 0
    return 1


if __name__ == '__main__':
    raise SystemExit(_main())
