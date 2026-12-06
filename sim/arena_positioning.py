"""Single-source positioning ranges, condition checks, and threat geometry.

Read-only inspection layer shared by prep-UI previews (``demo._threat_preview``)
and alignment tests. Every radius and condition is imported directly from the
combat modules (``arena_skills``, ``arena_depth``, ``arena_mech_items``,
``arena_item_synergy``, ``arena_v3``, ``arena_bonds``, ``arena_engines``) so
the UI cannot drift from actual battle resolution.

This module never mutates battle state and never draws from any RNG.
"""
import arena_bonds
import arena_depth
import arena_engines
import arena_item_synergy as syn
import arena_keywords as kw
import arena_mech_items as mech
import arena_signatures as sigs
import arena_skills as skills
import arena_v3

BOARD_COLS = 6
BOARD_ROWS = 6
ALLY_ROW_OFFSET = 3  # global rows 3..5 belong to team 0 (local rows 0..2)

# Native skill effect keys grouped by positioning geometry (from arena_skills._cast / _support_targets).
ALLY_SUPPORT_EFFECTS = {
    'healing_song': ('heal', '治疗'),
    'cleansing_powder': ('heal', '净化治疗'),
    'aroma_garden': ('heal', '净化治疗'),
    'rescue_tongue': ('heal', '拉近治疗'),
    'life_pulse': ('heal', '治疗'),
    'bliss_chorus': ('heal', '治疗'),
    'verdant_sanctuary': ('heal', '净化治疗'),
    'solar_relay': ('heal', '治疗'),
    'moon_blessing': ('shield', '护盾'),
    'barrier_relay': ('shield', '护盾减伤'),
    'frost_shelter': ('shield', '群体护盾'),
    'moon_guard': ('shield', '援护减伤'),
    'star_resonance': ('energy', '回能'),
    'beacon_relay': ('energy', '回能'),
    'watchful_lullaby': ('energy', '解控回能'),
    'dragon_vein': ('energy', '治疗回能'),
}

# Native offensive AoE / splash / line / chain / self-pulse keys.
SPLASH_TARGET_R1 = {
    'flame_storm': skills.SPLASH_LIMIT,
    'venom_tide': skills.SPLASH_LIMIT,
    'cinder_eruption': skills.SPLASH_LIMIT,
    'glacier_beam': skills.SPLASH_LIMIT,
    'slow_field': skills.SPLASH_LIMIT,
    'storm_conductor': skills.SPLASH_LIMIT,
    'icicle_aegis': 1,
    'toxic_spines': 1,
    'spiteful_wail': 1,
}
SPLASH_LINE = frozenset({'twin_cannon', 'dragon_crosscurrent'})
SPLASH_CHAIN_R2 = frozenset({'spark_chain', 'charged_beacon'})
SPLASH_SELF_R1 = {
    'stone_pulse': skills.SPLASH_LIMIT,
    'spinning_cleanup': 1,
}
STANCE_SKILLS = frozenset({'flame_guard', 'venom_armor'})
KNOCKBACK_SKILLS = frozenset({
    'four_arm_combo', 'sweeping_kick', 'twin_cannon', 'bull_rush',
    'cliff_swoop', 'iron_fault', 'dragon_dive', 'steel_pinion',
    'undertow_lock', 'crag_citadel',
})
KNOCKBACK_SIG_FINALS = frozenset({9, 34, 106, 237})
DIVE_SKILLS = frozenset({'psychic_blink'})

# Signatures whose target/trigger operates on a positioning radius (verified against arena_signatures.py).
_SIG_ALLY_R2_OTHERS = frozenset({135, 196, 272, 282, 350})
_SIG_ALLY_R2_SELF = frozenset({3, 36, 122, 154, 197, 334})
_SIG_START_ENEMY_RADIUS = {
    306: (1, '铁壁挑衅', '嘲讽邻格敌人'),
    73: (2, '水母毒云', '开战 2 格内铺毒'),
    208: (3, '铁尾锁喉', '开战 3 格内拉拽'),
    162: (3, '锁定猎物', '开战 3 格内标记'),
    131: (3, '冰之歌', '开战 3 格内寒霜'),
}
_SIG_SELF_AOE = {
    76: (1, '自爆落石'),
    211: (1, '膨胀毒刺'),
    6: (2, '烈焰之翼'),
    73: (2, '水母毒云'),
    130: (2, '暴怒'),
    146: (2, '浴火重生'),
}
_SIG_TARGET_SPLASH_R1 = {
    9: ('水炮冲散', None),
    114: ('缠绕藤网', 1),
    135: ('电荷充能', None),
    136: ('火花飞溅', 1),
    230: ('龙之波动', None),
    373: ('流星群', None),
}
_SIG_TARGET_CHAIN_R2 = {
    26: ('电光一闪', 1),
}

# Teaching machines with positioning radius.
_TEACH_ALLY_R2 = {'helping_hand': '帮助', 'heal_bell': '治愈铃声'}
_TEACH_SPLASH_R1 = {'cut': ('居合斩', 1), 'surf': ('冲浪', 2), 'earthquake': ('地震', 2)}


def manhattan(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def ally_local_to_global(local_row, col):
    return (col, local_row + ALLY_ROW_OFFSET)


def global_to_loc(pos, enemy=False):
    col, row = pos
    if enemy:
        return f'g{row},{col}'
    return f'g{row - ALLY_ROW_OFFSET},{col}'


def radius_cells(origin, radius, *, exact=False, row_min=0, row_max=BOARD_ROWS - 1,
                 cols=BOARD_COLS, include_origin=False):
    """Return all board (col, row) cells matching Manhattan distance within bounds."""
    ox, oy = origin
    out = []
    for y in range(row_min, row_max + 1):
        for x in range(cols):
            d = abs(x - ox) + abs(y - oy)
            if d == 0 and not include_origin:
                continue
            if (d == radius) if exact else (d <= radius):
                out.append((x, y))
    return out


def line_cells(origin, target_pos, *, row_min=0, row_max=BOARD_ROWS - 1, cols=BOARD_COLS):
    """Exact cell geometry matching ``combat.Battle._line_victims`` (half-width 0.5)."""
    dx, dy = target_pos[0] - origin[0], target_pos[1] - origin[1]
    length_sq = dx * dx + dy * dy
    if not length_sq:
        return []
    out = []
    for y in range(row_min, row_max + 1):
        for x in range(cols):
            vx, vy = x - origin[0], y - origin[1]
            projection = vx * dx + vy * dy
            cross = vx * dy - vy * dx
            if projection > 0 and 4 * cross * cross <= length_sq:
                out.append((x, y))
    return out


def _effective_skill(piece, depth=True):
    if depth:
        piece = arena_depth.mentor_piece(piece)
    return skills.skill_for_piece(piece)


def _skill_effect_key(skill):
    return skill.get('effect', skill['id'])


def _route_final(piece):
    try:
        return kw.route_final(piece.species_id, getattr(piece, 'branch_id', None))
    except KeyError:
        return piece.species_id


def _piece_items(piece_or_owned, item=None, extra_item=None):
    out = []
    if item is None and hasattr(piece_or_owned, 'item'):
        item = piece_or_owned.item
    if extra_item is None and hasattr(piece_or_owned, 'extra_item'):
        extra_item = getattr(piece_or_owned, 'extra_item', None)
    for k in (item, extra_item):
        if k:
            out.append(k)
    return out


def _piece_impls(piece, ruleset):
    if ruleset not in ('arena_v3', 'arena_v4'):
        return set()
    mods = tuple(getattr(piece, 'skill_mods', None) or ())
    out = set()
    for mid in mods:
        if ':' in mid:
            try:
                out.add(kw.option_by_id(mid)['impl'])
            except KeyError:
                pass
    final = _route_final(piece)
    if final in kw.FAMILY_AXES and getattr(piece, 'tier', 1) >= 4:
        out.add(kw.FAMILY_AXES[final][0] + '.keystone')
    return out


def piece_aoe_profile(piece, item=None, extra_item=None, technique=None,
                      ruleset='arena_v4', bond_rules=(), dragon_tier=0):
    """Describe a unit's AoE / splash / line / chain capabilities for preview and bot AI."""
    depth = ruleset in ('arena_v2', 'arena_v3', 'arena_v4')
    skill = _effective_skill(piece, depth=depth)
    ekey = _skill_effect_key(skill)
    items = _piece_items(piece, item, extra_item)
    base_items = {syn.base_key(k) for k in items}
    awakened = {syn.base_key(k) for k in items if syn.is_awakened_key(k)} if hasattr(syn, 'is_awakened_key') else {
        k[:-5] for k in items if k.endswith('_plus')
    }
    impls = _piece_impls(piece, ruleset)
    final = _route_final(piece) if ruleset in ('arena_v3', 'arena_v4') else None
    out = []

    if ekey in SPLASH_TARGET_R1:
        out.append({'shape': 'target_splash', 'radius': skills.SPLASH_RADIUS,
                    'limit': SPLASH_TARGET_R1[ekey], 'source': skill['name'], 'kind': 'native'})
    elif ekey in SPLASH_LINE:
        out.append({'shape': 'target_line', 'radius': None,
                    'limit': 2, 'source': skill['name'], 'kind': 'native'})
    elif ekey in SPLASH_CHAIN_R2:
        out.append({'shape': 'target_chain', 'radius': skills.CHAIN_RANGE,
                    'limit': 2 if ekey == 'spark_chain' else 1, 'source': skill['name'], 'kind': 'native'})
    elif ekey in SPLASH_SELF_R1:
        out.append({'shape': 'self_enemy_radius', 'radius': skills.SPLASH_RADIUS,
                    'limit': SPLASH_SELF_R1[ekey], 'source': skill['name'], 'kind': 'native'})

    if final in _SIG_TARGET_SPLASH_R1 and ruleset in ('arena_v3', 'arena_v4'):
        sname, lim = _SIG_TARGET_SPLASH_R1[final]
        out.append({'shape': 'target_splash', 'radius': arena_v3.ADJ_RANGE,
                    'limit': lim, 'source': f'专属·{sname}', 'kind': 'signature'})
    if final in _SIG_TARGET_CHAIN_R2 and ruleset in ('arena_v3', 'arena_v4'):
        sname, lim = _SIG_TARGET_CHAIN_R2[final]
        out.append({'shape': 'target_chain', 'radius': 2,
                    'limit': lim, 'source': f'专属·{sname}', 'kind': 'signature'})
    if final in _SIG_SELF_AOE and ruleset in ('arena_v3', 'arena_v4'):
        rad, sname = _SIG_SELF_AOE[final]
        out.append({'shape': 'self_enemy_radius', 'radius': rad,
                    'limit': None, 'source': f'专属·{sname}', 'kind': 'signature'})

    if 'spread.link' in impls:
        out.append({'shape': 'target_splash', 'radius': arena_v3.ADJ_RANGE, 'limit': 1, 'source': '溅射', 'kind': 'route'})
    if 'spread.keystone' in impls:
        out.append({'shape': 'target_splash', 'radius': arena_v3.ADJ_RANGE, 'limit': None, 'source': '洪流', 'kind': 'route'})
    if 'exposed.keystone' in impls:
        out.append({'shape': 'target_splash', 'radius': arena_v3.ADJ_RANGE, 'limit': None, 'source': '弱点扩散', 'kind': 'route'})
    if 'spread.deepen' in impls:
        out.append({'shape': 'target_chain', 'radius': 2, 'limit': 1, 'source': '波及', 'kind': 'route'})
    if 'echo.deepen' in impls:
        out.append({'shape': 'target_chain', 'radius': 2, 'limit': 1, 'source': '余音', 'kind': 'route'})
    if 'sig_ember_spread' in impls:
        out.append({'shape': 'target_splash', 'radius': arena_v3.ADJ_RANGE, 'limit': 2, 'source': '余烬蔓延', 'kind': 'route'})
    if 'sig_high_voltage' in impls:
        out.append({'shape': 'target_chain', 'radius': 2, 'limit': 2, 'source': '高压', 'kind': 'route'})

    if 'boomerang' in base_items:
        out.append({'shape': 'target_chain', 'radius': mech.BOOMERANG_RANGE,
                    'limit': 2 if 'boomerang' in awakened else 1, 'source': '回旋镖', 'kind': 'item'})
    if 'blast_core' in base_items:
        rad = 2 if 'blast_core' in awakened else arena_depth.BLAST_CORE_RANGE
        out.append({'shape': 'self_enemy_radius', 'radius': rad, 'limit': None, 'source': '爆裂核心', 'kind': 'item'})
    if 'flame_orb' in awakened:
        out.append({'shape': 'target_splash', 'radius': 1, 'limit': None, 'source': '火焰宝珠·觉醒', 'kind': 'item'})
    if 'echo_bell' in awakened:
        out.append({'shape': 'target_chain', 'radius': 2, 'limit': 1, 'source': '回响铃·觉醒', 'kind': 'item'})

    if technique in _TEACH_SPLASH_R1:
        tname, lim = _TEACH_SPLASH_R1[technique]
        out.append({'shape': 'target_splash', 'radius': 1, 'limit': lim, 'source': f'教学·{tname}', 'kind': 'teaching'})

    if 'arc_chain' in bond_rules:
        out.append({'shape': 'target_chain', 'radius': 2, 'limit': 3, 'source': '电弧（电 4）', 'kind': 'bond'})
    if 'aftershock' in bond_rules:
        out.append({'shape': 'self_enemy_radius', 'radius': 1, 'limit': None, 'source': '余震（地 4）', 'kind': 'bond'})
    if dragon_tier >= 2 and 'DRAGON' in getattr(piece, 'types', ()):
        out.append({'shape': 'target_splash', 'radius': arena_bonds.DRAGON_PRESSURE_SPLASH_RANGE,
                    'limit': None, 'source': '龙威 2 档', 'kind': 'bond'})
    return out


def piece_knockback_sources(piece, item=None, extra_item=None, technique=None,
                            ruleset='arena_v4', bond_rules=()):
    """Return Chinese labels of knockback capabilities on a unit."""
    depth = ruleset in ('arena_v2', 'arena_v3', 'arena_v4')
    skill = _effective_skill(piece, depth=depth)
    ekey = _skill_effect_key(skill)
    items = _piece_items(piece, item, extra_item)
    base_items = {syn.base_key(k) for k in items}
    impls = _piece_impls(piece, ruleset)
    final = _route_final(piece) if ruleset in ('arena_v3', 'arena_v4') else None
    out = []
    if ekey in KNOCKBACK_SKILLS:
        out.append(skill['name'])
    if final in KNOCKBACK_SIG_FINALS and final in sigs.SIGNATURES:
        out.append(f'专属·{sigs.SIGNATURES[final]["name"]}')
    if 'impact.link' in impls:
        out.append('推挤')
    if 'impact_gauntlet' in base_items:
        out.append('冲击护手')
    if 'red_card' in base_items:
        out.append('红牌')
    if technique == 'roar':
        out.append('教学·吼叫')
    if 'telekinesis' in bond_rules:
        out.append('念动（超 4）')
    return out


def is_aoe_threat(piece, item=None, extra_item=None, technique=None, ruleset='arena_v4'):
    """True if this unit contributes real AoE / multi-target pressure (for bot counter-formation)."""
    skill = _effective_skill(piece, depth=True)
    ekey = _skill_effect_key(skill)
    if ekey in SPLASH_TARGET_R1 or ekey in SPLASH_LINE or ekey in SPLASH_CHAIN_R2 or ekey in SPLASH_SELF_R1:
        return True
    final = _route_final(piece) if ruleset in ('arena_v3', 'arena_v4') else None
    if final in (373, 76, 6, 73, 130, 146, 211):
        return True
    impls = _piece_impls(piece, ruleset)
    if impls & {'spread.link', 'spread.deepen', 'spread.keystone', 'sig_ember_spread', 'sig_high_voltage'}:
        return True
    base_items = {syn.base_key(k) for k in _piece_items(piece, item, extra_item)}
    if base_items & {'boomerang', 'blast_core'}:
        return True
    return technique in ('surf', 'earthquake')


def is_dive_threat(piece, item=None, extra_item=None, ruleset='arena_v4', bond_rules=(), augments=()):
    """True if this unit jumps / blinks into the backline or dives on start."""
    skill = _effective_skill(piece, depth=True)
    if _skill_effect_key(skill) in DIVE_SKILLS:
        return True
    if 'sky_dive' in bond_rules and 'FLYING' in getattr(piece, 'types', ()):
        return True
    if 'charge_horn' in augments and getattr(piece, 'range', None) == 1:
        return True
    return False


def unit_effect_rules(owned, team_ctx, *, uid=None, on_board=True):
    """Build structured positioning effect rules for one owned unit (board or bench).

    Returned rules are serializable dicts used both for server-side evaluation
    and client-side live drag-hover preview.
    """
    from profiles import effective_range
    piece = owned.piece
    ruleset = team_ctx.get('ruleset', 'arena_v4')
    depth = ruleset in ('arena_v2', 'arena_v3', 'arena_v4')
    skill = _effective_skill(piece, depth=depth)
    ekey = _skill_effect_key(skill)
    name = piece.name
    role = getattr(piece, 'role_key', 'attack')
    rng = effective_range(piece)
    ranged = rng > 1
    types = tuple(getattr(piece, 'types', ()))
    items = _piece_items(owned)
    base_items = {syn.base_key(k) for k in items}
    awakened = {k[:-5] for k in items if k.endswith('_plus')}
    duos = set(syn.duo_for(items))
    technique = getattr(owned, 'technique', None)
    impls = _piece_impls(piece, ruleset)
    final = _route_final(piece) if ruleset in ('arena_v3', 'arena_v4') else None
    is_core = bool(getattr(owned, 'is_core', False))
    augments = set(team_ctx.get('augments', ()))
    order = team_ctx.get('order', 'none')
    bond_rules = set(team_ctx.get('bond_rules', ()))
    tactics_tier = dict(team_ctx.get('tactics_tier', {}))
    guard_tier = int(team_ctx.get('guard_tier', 0))
    guard_uids = set(team_ctx.get('guard_uids', ()))
    tempo_tier = int(team_ctx.get('tempo_tier', 0))
    offense_tier = int(team_ctx.get('offense_tier', 0))
    has_core = bool(team_ctx.get('has_core', False))

    rules = []

    # ---- 1. 2-cell ally effects (heal / shield / energy / buff)
    if ekey in ALLY_SUPPORT_EFFECTS:
        subkind, verb = ALLY_SUPPORT_EFFECTS[ekey]
        others = ekey not in skills.SUPPORT_SELF_ALLOWED and ekey != 'solar_relay'
        rules.append({
            'id': f'native_{ekey}',
            'category': 'ally_support',
            'subkind': subkind,
            'shape': 'ally_radius',
            'radius': skills.ALLY_SUPPORT_RANGE,
            'exact': False,
            'exclude_self': others,
            'label': f'{skill["name"]} · {skills.ALLY_SUPPORT_RANGE} 格友军{verb}',
            'check_unmet': True,
            'unmet_text': (f'{name} 2 格内没有队友，{skill["name"]}无法生效'
                           if others else f'{name} 2 格内没有其他队友（{skill["name"]}仅能作用于自己）'),
            'severity': 'error' if others else 'warn',
        })

    if final in _SIG_ALLY_R2_OTHERS and ruleset in ('arena_v3', 'arena_v4'):
        sname = sigs.SIGNATURES[final]['name']
        rules.append({
            'id': f'sig_ally_{final}',
            'category': 'ally_support',
            'subkind': 'buff',
            'shape': 'ally_radius',
            'radius': arena_v3.ALLY_EFFECT_RANGE,
            'exact': False,
            'exclude_self': True,
            'label': f'专属·{sname} · 2 格友军',
            'check_unmet': True,
            'unmet_text': f'{name} 2 格内没有队友，专属「{sname}」无法触发',
            'severity': 'error',
        })
    elif final in _SIG_ALLY_R2_SELF and ruleset in ('arena_v3', 'arena_v4'):
        sname = sigs.SIGNATURES[final]['name']
        rules.append({
            'id': f'sig_ally_{final}',
            'category': 'ally_support',
            'subkind': 'buff',
            'shape': 'ally_radius',
            'radius': arena_v3.ALLY_EFFECT_RANGE,
            'exact': False,
            'exclude_self': False,
            'label': f'专属·{sname} · 2 格友军',
            'check_unmet': False,
            'unmet_text': '',
            'severity': 'warn',
        })

    for impl_key, label, others, verb in (
        ('charge.link', '传能 · 2 格回能', True, '回能'),
        ('charge.keystone', '溢能 · 2 格群体回能', True, '回能'),
        ('charge.deepen', '链式传能 · 2 格回能', True, '回能'),
        ('heal.payoff', '感恩 · 2 格治疗增伤', True, '治疗增伤'),
        ('shield.link', '护持 · 2 格护盾', False, '护盾'),
        ('heal.link', '包扎 · 2 格治疗', False, '治疗'),
    ):
        if impl_key in impls:
            rules.append({
                'id': f'route_{impl_key}',
                'category': 'ally_support',
                'subkind': 'energy' if 'charge' in impl_key else 'shield' if 'shield' in impl_key else 'heal',
                'shape': 'ally_radius',
                'radius': arena_v3.ALLY_EFFECT_RANGE,
                'exact': False,
                'exclude_self': others,
                'label': label,
                'check_unmet': others,
                'unmet_text': f'{name} 2 格内没有队友，「{label.split(" · ")[0]}」{verb}落空',
                'severity': 'warn',
            })

    if 'rally_whistle' in base_items:
        rules.append({
            'id': 'item_rally_whistle',
            'category': 'ally_support',
            'subkind': 'buff',
            'shape': 'ally_radius',
            'radius': mech.RALLY_WHISTLE_RANGE,
            'exact': False,
            'exclude_self': False,
            'label': '号令哨 · 2 格友军攻速 +20%',
            'check_unmet': True,
            'unmet_text': f'{name} 的号令哨 2 格内没有其他队友',
            'severity': 'warn',
        })
    if 'storm_chime' in base_items:
        rules.append({
            'id': 'item_storm_chime',
            'category': 'ally_support',
            'subkind': 'energy',
            'shape': 'ally_radius',
            'radius': 2,
            'exact': False,
            'exclude_self': True,
            'label': '逐风鸣铃 · 2 格友军回能',
            'check_unmet': True,
            'unmet_text': f'{name} 的逐风鸣铃 2 格内没有队友可回能',
            'severity': 'warn',
        })
    if 'mind_crystal' in awakened:
        rules.append({
            'id': 'item_mind_crystal_plus',
            'category': 'ally_support',
            'subkind': 'energy',
            'shape': 'ally_radius',
            'radius': 2,
            'exact': False,
            'exclude_self': True,
            'label': '心灵水晶·觉醒 · 2 格回能',
            'check_unmet': True,
            'unmet_text': f'{name} 2 格内没有队友，觉醒回能落空',
            'severity': 'warn',
        })
    if 'duo_first_strike' in duos:
        rules.append({
            'id': 'duo_first_strike',
            'category': 'ally_support',
            'subkind': 'buff',
            'shape': 'ally_radius',
            'radius': syn.DUO_FIRST_STRIKE_RANGE,
            'exact': False,
            'exclude_self': False,
            'label': '先声夺人 · 开战 2 格攻速 +25%',
            'check_unmet': True,
            'unmet_text': f'{name} 的先声夺人 2 格内没有其他队友',
            'severity': 'warn',
        })
    if technique in _TEACH_ALLY_R2:
        tname = _TEACH_ALLY_R2[technique]
        rules.append({
            'id': f'teach_{technique}',
            'category': 'ally_support',
            'subkind': 'buff',
            'shape': 'ally_radius',
            'radius': 2,
            'exact': False,
            'exclude_self': True,
            'label': f'教学·{tname} · 2 格友军',
            'check_unmet': True,
            'unmet_text': f'{name} 2 格内没有队友，教学「{tname}」无法生效',
            'severity': 'error',
        })
    if tactics_tier.get('bond_mindsong', 0) >= 1 and 'PSYCHIC' in types:
        rules.append({
            'id': 'bond_mindsong',
            'category': 'ally_support',
            'subkind': 'energy',
            'shape': 'ally_radius',
            'radius': arena_bonds.MINDSONG_RANGE,
            'exact': False,
            'exclude_self': True,
            'require_type': 'PSYCHIC',
            'label': '脑波 · 2 格超能力队友回能',
            'check_unmet': True,
            'unmet_text': f'{name} 2 格内没有其他超能力系队友，脑波回能落空',
            'severity': 'warn',
        })
    if tempo_tier >= 1:
        rules.append({
            'id': 'res_tempo_2',
            'category': 'ally_support',
            'subkind': 'energy',
            'shape': 'ally_radius',
            'radius': syn.ARCANE_RESONANCE_RANGE,
            'exact': False,
            'exclude_self': True,
            'label': '节奏 2 档 · 施法 2 格回能',
            'check_unmet': False,
            'unmet_text': '',
            'severity': 'warn',
        })
    if offense_tier >= 2:
        rules.append({
            'id': 'res_offense_4',
            'category': 'ally_support',
            'subkind': 'buff',
            'shape': 'ally_radius',
            'radius': syn.STRIKE_4_RANGE,
            'exact': False,
            'exclude_self': True,
            'label': '攻势 4 档 · 击倒 2 格加速',
            'check_unmet': False,
            'unmet_text': '',
            'severity': 'warn',
        })

    # ---- 2. Adjacent auras (strictly dist == 1 on own half)
    if depth and role == 'support':
        rules.append({
            'id': 'support_aura',
            'category': 'aura',
            'shape': 'ally_radius',
            'radius': arena_depth.SUPPORT_AURA_RANGE,
            'exact': True,
            'exclude_self': True,
            'label': '辅助光环 · 相邻队友受伤 -6%',
            'check_unmet': True,
            'unmet_text': f'{name} 相邻没有队友，辅助光环（受伤 -6%）未生效',
            'severity': 'warn',
        })
    if 'rock_bulwark' in bond_rules and 'ROCK' in types:
        rules.append({
            'id': 'rock_bulwark',
            'category': 'aura',
            'shape': 'ally_radius',
            'radius': arena_depth.ROCK_BULWARK_RANGE,
            'exact': True,
            'exclude_self': True,
            'label': '岩壁（岩 4）· 相邻队友受伤 -12%',
            'check_unmet': True,
            'unmet_text': f'{name} 相邻没有队友，岩 4「岩壁」未生效',
            'severity': 'error',
        })
    if 'mana_siphon' in augments:
        rules.append({
            'id': 'mana_siphon',
            'category': 'aura',
            'shape': 'ally_radius',
            'radius': arena_depth.MANA_SIPHON_RANGE,
            'exact': True,
            'exclude_self': True,
            'label': '能量虹吸 · 施法相邻队友 +12 能量',
            'check_unmet': True,
            'unmet_text': f'{name} 相邻没有队友，能量虹吸施法无法传能',
            'severity': 'error',
        })
    if 'revival_seed' in base_items:
        rules.append({
            'id': 'revival_seed',
            'category': 'aura',
            'shape': 'ally_radius',
            'radius': mech.REVIVAL_SEED_RANGE,
            'exact': True,
            'exclude_self': True,
            'label': '复活种子 · 相邻队友免死保 25% 血',
            'check_unmet': True,
            'unmet_text': f'{name} 的复活种子相邻没有队友，无法触发免死',
            'severity': 'error',
        })
    is_guard_holder = (uid in guard_uids) if on_board else (
        any('guard' in syn.item_tags(k) for k in items)
        or (ruleset in ('arena_v3', 'arena_v4') and final in kw.FAMILY_AXES
            and any(kw.KEYWORDS[k]['axis'] == 'guard' for k in kw.FAMILY_AXES[final]))
    )
    if guard_tier >= 1 and is_guard_holder:
        rules.append({
            'id': 'res_guard_2',
            'category': 'aura',
            'shape': 'ally_radius',
            'radius': syn.GUARD_RESONANCE_RANGE,
            'exact': True,
            'exclude_self': True,
            'label': '守护 2 档 · 开战给相邻队友护盾',
            'check_unmet': True,
            'unmet_text': f'{name} 相邻没有队友，守护 2 档开战护盾落空',
            'severity': 'error',
        })
    if order == 'protect_core' and is_core:
        rules.append({
            'id': 'protect_core_core',
            'category': 'aura',
            'shape': 'ally_radius',
            'radius': arena_depth.PROTECT_CORE_GUARD_RANGE,
            'exact': True,
            'exclude_self': True,
            'require_role': 'defense',
            'label': '护驾核心 · 相邻防守型开战嘲讽',
            'check_unmet': True,
            'unmet_text': '护驾核心旁没有防守型（只有 20% 护盾，无法开战嘲讽）',
            'severity': 'error',
        })
    if order == 'protect_core' and has_core and not is_core and role == 'defense':
        rules.append({
            'id': 'protect_core_guard',
            'category': 'taunt',
            'shape': 'enemy_radius',
            'radius': arena_depth.PROTECT_CORE_TAUNT_RANGE,
            'exact': False,
            'require_adj_core': True,
            'label': '护驾守卫 · 贴核心且 2 格内嘲讽',
            'check_unmet': True,
            'unmet_text': f'{name} 未与核心相邻或开战 2 格内无敌人，护驾嘲讽不会触发',
            'severity': 'error',
        })

    # ---- 3. Taunt / Stance / Start-of-battle enemy proximity
    if 'taunt_bell' in base_items:
        rules.append({
            'id': 'taunt_bell',
            'category': 'taunt',
            'shape': 'enemy_radius',
            'radius': mech.TAUNT_BELL_RANGE,
            'exact': False,
            'label': '挑衅铃 · 开战 2 格嘲讽 + 25% 减伤',
            'check_unmet': True,
            'unmet_text': '挑衅铃开战 2 格内没有敌人（嘲讽与减伤失效）',
            'unmet_back_text': '挑衅铃在后排嘲讽不到人（开战 2 格内无敌人，减伤也失效）',
            'severity': 'error',
        })
    if ekey in STANCE_SKILLS:
        verb = '嘲讽' if ekey == 'flame_guard' else '反击'
        rules.append({
            'id': f'stance_{ekey}',
            'category': 'taunt',
            'shape': 'enemy_radius',
            'radius': skills.STANCE_RANGE,
            'exact': False,
            'label': f'{skill["name"]} · 2 格内敌人触发{verb}',
            'check_unmet': True,
            'unmet_text': f'{name} 站位靠后，开战 2 格内没有敌人（需贴近才能触发{skill["name"]}）',
            'unmet_back_text': f'{name} 在后排，开战 2 格内没有敌人（{skill["name"]}需贴近敌人才能施放）',
            'severity': 'warn',
        })
    if final in _SIG_START_ENEMY_RADIUS and ruleset in ('arena_v3', 'arena_v4'):
        rad, sname, desc = _SIG_START_ENEMY_RADIUS[final]
        rules.append({
            'id': f'sig_start_{final}',
            'category': 'taunt',
            'shape': 'enemy_radius',
            'radius': rad,
            'exact': False,
            'label': f'专属·{sname} · {desc}',
            'check_unmet': True,
            'unmet_text': f'{name} 开战 {rad} 格内无敌人，专属「{sname}」开局落空',
            'severity': 'error' if rad <= 2 else 'warn',
        })

    # ---- 4. Row conditions (sniper_nest / escape_pack)
    if 'sniper_nest' in augments and ranged:
        rules.append({
            'id': 'sniper_nest',
            'category': 'row',
            'shape': 'row',
            'require_row': 2,
            'label': '狙击巢 · 后排射程 +1、攻击 +10%',
            'check_unmet': True,
            'unmet_text': f'{name} 未站在后排，未吃到「狙击巢」加成',
            'severity': 'warn',
        })
    if 'escape_pack' in base_items:
        rules.append({
            'id': 'escape_pack',
            'category': 'row',
            'shape': 'row',
            'forbid_row': 2,
            'label': '逃脱背包 · 残血后撤至后排 + 20% 护盾',
            'check_unmet': True,
            'unmet_text': f'{name} 的逃脱背包已在后排，残血时不会后撤（仍会获护盾）',
            'severity': 'warn',
        })

    # ---- 5. Splash / AoE / Line / Chain ranges on enemy half
    aoe_specs = piece_aoe_profile(
        piece,
        item=getattr(owned, 'item', None),
        extra_item=getattr(owned, 'extra_item', None),
        technique=technique,
        ruleset=ruleset,
        bond_rules=bond_rules,
        dragon_tier=tactics_tier.get('bond_dragon_pressure', 0),
    )
    # Deduplicate same (shape, radius) while keeping all source labels compact.
    seen_splash = {}
    for spec in aoe_specs:
        key = (spec['shape'], spec['radius'])
        if key not in seen_splash:
            seen_splash[key] = {'spec': spec, 'sources': [spec['source']]}
        elif spec['source'] not in seen_splash[key]['sources']:
            seen_splash[key]['sources'].append(spec['source'])
    for (shape, rad), entry in seen_splash.items():
        spec = entry['spec']
        sources = ' / '.join(entry['sources'][:2])
        desc = {
            'target_splash': f'主目标邻格溅射（r={rad}）',
            'target_line': '前向直线贯穿',
            'target_chain': f'主目标 {rad} 格弹射/连锁',
            'self_enemy_radius': f'自身周围 {rad} 格范围',
        }[shape]
        rules.append({
            'id': f'splash_{shape}_{rad or 0}',
            'category': 'splash',
            'shape': shape,
            'radius': rad,
            'exact': False,
            'limit': spec.get('limit'),
            'label': f'{sources} · {desc}',
            'check_unmet': False,
            'unmet_text': '',
            'severity': 'info',
        })

    return rules


def _evaluate_rule_at(rule, unit_info, allies_by_pos, enemies_by_pos, primary_enemy_pos, core_pos):
    """Evaluate one rule at ``unit_info['pos']`` (global (col, row)).

    Returns ``(cells, warning_or_None)`` where each cell is
    ``{'loc': 'g{r},{c}', 'enemy': bool, 'category': str, 'hit': bool}``.
    """
    pos = unit_info['pos']
    local_row = pos[1] - ALLY_ROW_OFFSET
    shape = rule['shape']
    cat = rule['category']
    cells = []
    warning = None

    if shape == 'ally_radius':
        coords = radius_cells(
            pos, rule['radius'], exact=bool(rule.get('exact')),
            row_min=ALLY_ROW_OFFSET, row_max=BOARD_ROWS - 1,
            include_origin=False,
        )
        matched = 0
        req_role = rule.get('require_role')
        req_type = rule.get('require_type')
        for cpos in coords:
            mate = allies_by_pos.get(cpos)
            is_match = False
            if mate is not None and mate['uid'] != unit_info['uid']:
                if (not req_role or mate['role'] == req_role) and (not req_type or req_type in mate['types']):
                    is_match = True
                    matched += 1
            cells.append({'loc': global_to_loc(cpos, enemy=False), 'enemy': False,
                          'category': cat, 'hit': is_match})
        if rule.get('check_unmet') and matched == 0:
            warning = {'id': rule['id'], 'category': cat, 'text': rule['unmet_text'],
                       'severity': rule.get('severity', 'error')}

    elif shape == 'enemy_radius':
        coords = radius_cells(
            pos, rule['radius'], exact=bool(rule.get('exact')),
            row_min=0, row_max=ALLY_ROW_OFFSET - 1,
            include_origin=False,
        )
        matched = 0
        for cpos in coords:
            hit = cpos in enemies_by_pos
            if hit:
                matched += 1
            cells.append({'loc': global_to_loc(cpos, enemy=True), 'enemy': True,
                          'category': cat, 'hit': hit})
        need_core_adj = bool(rule.get('require_adj_core'))
        adj_core = core_pos is not None and manhattan(pos, core_pos) == arena_depth.PROTECT_CORE_GUARD_RANGE
        if rule.get('check_unmet'):
            if need_core_adj and not adj_core:
                warning = {'id': rule['id'], 'category': cat,
                           'text': f'{unit_info["name"]} 未与核心相邻，护驾嘲讽不会触发',
                           'severity': 'warn'}
            elif matched == 0:
                text = (rule.get('unmet_back_text') or rule['unmet_text']) if local_row == 2 else rule['unmet_text']
                warning = {'id': rule['id'], 'category': cat, 'text': text,
                           'severity': rule.get('severity', 'error')}

    elif shape == 'self_enemy_radius':
        coords = radius_cells(
            pos, rule['radius'], exact=False,
            row_min=0, row_max=ALLY_ROW_OFFSET - 1,
            include_origin=False,
        )
        for cpos in coords:
            cells.append({'loc': global_to_loc(cpos, enemy=True), 'enemy': True,
                          'category': 'splash', 'hit': cpos in enemies_by_pos})

    elif shape in ('target_splash', 'target_chain') and primary_enemy_pos is not None:
        coords = radius_cells(
            primary_enemy_pos, rule['radius'], exact=False,
            row_min=0, row_max=ALLY_ROW_OFFSET - 1,
            include_origin=True,
        )
        for cpos in coords:
            cells.append({'loc': global_to_loc(cpos, enemy=True), 'enemy': True,
                          'category': 'splash',
                          'hit': cpos in enemies_by_pos and cpos != primary_enemy_pos,
                          'anchor': cpos == primary_enemy_pos})

    elif shape == 'target_line' and primary_enemy_pos is not None:
        coords = line_cells(pos, primary_enemy_pos, row_min=0, row_max=ALLY_ROW_OFFSET - 1)
        for cpos in coords:
            cells.append({'loc': global_to_loc(cpos, enemy=True), 'enemy': True,
                          'category': 'splash',
                          'hit': cpos in enemies_by_pos and cpos != primary_enemy_pos,
                          'anchor': cpos == primary_enemy_pos})

    elif shape == 'row':
        req = rule.get('require_row')
        forbid = rule.get('forbid_row')
        if req is not None:
            for c in range(BOARD_COLS):
                cpos = ally_local_to_global(req, c)
                cells.append({'loc': global_to_loc(cpos, enemy=False), 'enemy': False,
                              'category': 'row', 'hit': cpos == pos})
            if rule.get('check_unmet') and local_row != req:
                warning = {'id': rule['id'], 'category': 'row', 'text': rule['unmet_text'],
                           'severity': rule.get('severity', 'warn')}
        elif forbid is not None and rule.get('check_unmet') and local_row == forbid:
            warning = {'id': rule['id'], 'category': 'row', 'text': rule['unmet_text'],
                       'severity': rule.get('severity', 'warn')}

    return cells, warning


def _enemy_opening_splash_hits(battle, enemy_unit, primary_target, start_pos, own_by_pos, aoe_specs):
    """Return list of (ally_unit, spec) hit as secondary targets by ``enemy_unit``'s opening cast."""
    if primary_target is None or not aoe_specs:
        return []
    epos = start_pos[enemy_unit.idx]
    tpos = start_pos[primary_target.idx]
    hits = []
    seen_pairs = set()
    for spec in aoe_specs:
        shape = spec['shape']
        rad = spec['radius']
        victims = []
        if shape == 'target_splash':
            victims = [u for pos, u in own_by_pos.items()
                       if u is not primary_target and manhattan(pos, tpos) <= rad]
        elif shape == 'target_chain':
            victims = [u for pos, u in own_by_pos.items()
                       if u is not primary_target and manhattan(pos, tpos) <= rad]
        elif shape == 'target_line':
            on_ray = set(line_cells(epos, tpos, row_min=ALLY_ROW_OFFSET, row_max=BOARD_ROWS - 1))
            victims = [u for pos, u in own_by_pos.items()
                       if u is not primary_target and pos in on_ray]
        elif shape == 'self_enemy_radius':
            in_rad = [u for pos, u in own_by_pos.items() if manhattan(pos, epos) <= rad]
            if len(in_rad) >= 2:
                victims = in_rad
        for v in victims:
            pair = (v.idx, spec['source'])
            if pair not in seen_pairs:
                seen_pairs.add(pair)
                hits.append((v, spec))
    return hits


def evaluate_positioning(battle, start_pos, board_owned, bench_owned, team_ctx, enemy_targets):
    """Evaluate all positioning cues, unmet conditions, splash risks, and knockback risks.

    Parameters
    ----------
    battle:
        Freshly constructed ``combat.Battle`` (after ``battle_start`` so opening
        targets reflect start-of-battle taunts, while ``start_pos`` holds the
        placed coordinates before any leaps).
    start_pos:
        ``{unit.idx: (col, row)}`` captured before ``battle_start``.
    board_owned / bench_owned:
        Player's ``OwnedPiece`` lists in board order (matching team-0 ``local_idx``)
        and bench order.
    team_ctx:
        Dict of ruleset, augments, order, bond_rules, tactics_tier, guard_tier, etc.
    enemy_targets:
        ``{enemy_unit.idx: primary_target_unit}`` from opening targeting.
    """
    from profiles import effective_range

    own_units = [u for u in battle.units if u.team == 0]
    enemy_units = [u for u in battle.units if u.team == 1]

    # Populate live resonance / guard holders from the constructed battle.
    ctx = dict(team_ctx)
    if getattr(battle, 'keywords', False):
        ctx['guard_tier'] = battle.kw_tiers[0].get('guard', 0)
        ctx['tempo_tier'] = battle.kw_tiers[0].get('tempo', 0)
        ctx['offense_tier'] = battle.kw_tiers[0].get('offense', 0)
    else:
        item_keys = [k for u in own_units for k in arena_depth._items(u)]
        active_res = syn.active_resonances(item_keys)
        ctx['guard_tier'] = active_res.get('guard', 0)
        ctx['tempo_tier'] = active_res.get('arcane', 0)
        ctx['offense_tier'] = active_res.get('strike', 0)
    guard_holders = syn._team_holders(battle, 0, 'guard')
    ctx['guard_uids'] = {board_owned[u.local_idx].uid for u in guard_holders if u.local_idx < len(board_owned)}
    ctx['has_core'] = any(getattr(o, 'is_core', False) for o in board_owned)
    own_bond_rules = set(ctx.get('bond_rules', ()))
    for u in own_units:
        own_bond_rules.update(getattr(u, 'depth_rules', ()))
    ctx['bond_rules'] = own_bond_rules
    tactics_tier = dict(ctx.get('tactics_tier', {}))
    for u in own_units:
        for bkey in ('bond_mindsong', 'bond_dragon_pressure'):
            tactics_tier[bkey] = max(tactics_tier.get(bkey, 0), arena_bonds._tier(u, bkey))
    ctx['tactics_tier'] = tactics_tier

    # Index board occupancy by placed global position.
    allies_by_pos = {}
    own_unit_by_pos = {}
    core_pos = None
    for u in own_units:
        if u.local_idx >= len(board_owned):
            continue
        owned = board_owned[u.local_idx]
        pos = start_pos[u.idx]
        info = {
            'uid': owned.uid,
            'name': owned.piece.name,
            'role': getattr(owned.piece, 'role_key', 'attack'),
            'types': tuple(getattr(owned.piece, 'types', ())),
            'pos': pos,
            'range': effective_range(owned.piece),
            'is_core': bool(getattr(owned, 'is_core', False)),
        }
        allies_by_pos[pos] = info
        own_unit_by_pos[pos] = u
        if info['is_core']:
            core_pos = pos

    enemies_by_pos = {start_pos[e.idx]: e for e in enemy_units}

    # Evaluate each board unit + generate rules for bench units (live drag preview).
    unit_views = {}
    all_warnings = []
    for u in own_units:
        if u.local_idx >= len(board_owned):
            continue
        owned = board_owned[u.local_idx]
        pos = start_pos[u.idx]
        info = allies_by_pos[pos]
        primary = battle._target(u, 0.0)
        primary_pos = start_pos[primary.idx] if primary is not None and primary.team == 1 else None
        rules = unit_effect_rules(owned, ctx, uid=owned.uid, on_board=True)
        zones = []
        warnings = []
        for rule in rules:
            cells, warn = _evaluate_rule_at(rule, info, allies_by_pos, enemies_by_pos, primary_pos, core_pos)
            zones.append({
                'id': rule['id'],
                'category': rule['category'],
                'label': rule['label'],
                'unmet': warn is not None,
                'cells': cells,
            })
            if warn is not None:
                warnings.append(warn)
                all_warnings.append({
                    'uid': owned.uid, 'name': owned.piece.name,
                    'loc': global_to_loc(pos, enemy=False), **warn,
                })
        unit_views[owned.uid] = {
            'uid': owned.uid,
            'name': owned.piece.name,
            'on_board': True,
            'loc': global_to_loc(pos, enemy=False),
            'role': info['role'],
            'types': list(info['types']),
            'range': info['range'],
            'is_core': info['is_core'],
            'target_loc': global_to_loc(primary_pos, enemy=True) if primary_pos is not None else None,
            'rules': rules,
            'zones': zones,
            'warnings': warnings,
        }

    for owned in bench_owned:
        if owned is None or owned.uid in unit_views:
            continue
        rules = unit_effect_rules(owned, ctx, uid=owned.uid, on_board=False)
        unit_views[owned.uid] = {
            'uid': owned.uid,
            'name': owned.piece.name,
            'on_board': False,
            'loc': None,
            'role': getattr(owned.piece, 'role_key', 'attack'),
            'types': list(getattr(owned.piece, 'types', ())),
            'range': effective_range(owned.piece),
            'is_core': bool(getattr(owned, 'is_core', False)),
            'target_loc': None,
            'rules': rules,
            'zones': [],
            'warnings': [],
        }

    # ---- Threat extension 1: enemy splash / multi-hit risks
    ruleset = ctx.get('ruleset', 'arena_v4')
    enemy_aoe = []
    splash_by_uid = {}
    for e in enemy_units:
        dragon_tier = arena_bonds._tier(e, 'bond_dragon_pressure') if hasattr(arena_bonds, '_tier') else 0
        aoe_specs = piece_aoe_profile(
            e.piece,
            item=getattr(e, 'item_key', None),
            extra_item=getattr(e, 'extra_item_key', None),
            technique=getattr(e, 'technique', None),
            ruleset=ruleset,
            bond_rules=getattr(e, 'depth_rules', ()),
            dragon_tier=dragon_tier,
        )
        if not aoe_specs:
            continue
        eloc = global_to_loc(start_pos[e.idx], enemy=True)
        enemy_aoe.append({
            'loc': eloc, 'name': e.piece.name,
            'skill': aoe_specs[0]['source'], 'kind': aoe_specs[0]['shape'],
            'radius': aoe_specs[0]['radius'],
        })
        primary = enemy_targets.get(e.idx)
        for victim, spec in _enemy_opening_splash_hits(battle, e, primary, start_pos, own_unit_by_pos, aoe_specs):
            if victim.local_idx >= len(board_owned):
                continue
            owned = board_owned[victim.local_idx]
            entry = splash_by_uid.setdefault(owned.uid, {
                'uid': owned.uid, 'name': owned.piece.name,
                'loc': global_to_loc(start_pos[victim.idx], enemy=False),
                'sources': [], 'direct': True,
            })
            src_row = {
                'enemy': e.piece.name, 'enemy_loc': eloc,
                'skill': spec['source'], 'kind': spec['shape'],
                'via_target': primary.piece.name if primary is not None else '',
            }
            if src_row not in entry['sources']:
                entry['sources'].append(src_row)

    # Also flag tightly clustered units (>=2 orthogonal allies) when the opponent brings AoE.
    for u in own_units:
        if u.local_idx >= len(board_owned):
            continue
        owned = board_owned[u.local_idx]
        pos = start_pos[u.idx]
        adj_allies = sum(1 for other_pos in allies_by_pos if manhattan(pos, other_pos) == 1)
        if owned.uid in splash_by_uid:
            splash_by_uid[owned.uid]['adj_allies'] = adj_allies
        elif enemy_aoe and adj_allies >= 2:
            splash_by_uid[owned.uid] = {
                'uid': owned.uid, 'name': owned.piece.name,
                'loc': global_to_loc(pos, enemy=False),
                'adj_allies': adj_allies,
                'sources': [{'enemy': row['name'], 'enemy_loc': row['loc'],
                             'skill': row['skill'], 'kind': row['kind'], 'via_target': ''}
                            for row in enemy_aoe[:2]],
                'direct': False,
            }

    splash_risks = []
    for entry in splash_by_uid.values():
        adj_n = entry.get('adj_allies', 0)
        first = entry['sources'][0]
        if entry['direct']:
            if first['kind'] == 'target_line':
                note = f'与「{first["via_target"]}」同线，会被敌方「{first["enemy"]}（{first["skill"]}）」直线贯穿'
            elif first['kind'] == 'target_chain':
                note = f'在「{first["via_target"]}」2 格内，会被敌方「{first["enemy"]}（{first["skill"]}）」连锁弹射'
            elif first['kind'] == 'self_enemy_radius':
                note = f'在敌方「{first["enemy"]}（{first["skill"]}）」范围技能内，易与队友一起挨打'
            else:
                note = f'紧挨「{first["via_target"]}」，会被敌方「{first["enemy"]}（{first["skill"]}）」溅射波及'
            if adj_n >= 2:
                note += f'（邻格 {adj_n} 名队友）'
        else:
            enemy_names = '、'.join(s['enemy'] for s in entry['sources'])
            note = f'邻格有 {adj_n} 名队友，易被敌方「{enemy_names}」的范围技能连带溅射'
        entry['note'] = note
        splash_risks.append(entry)
    splash_risks.sort(key=lambda r: (not r['direct'], -len(r['sources']), -r.get('adj_allies', 0), r['loc']))

    # ---- Threat extension 2: same-column behind-ally knockback collision stun
    enemy_knockback = []
    for e in enemy_units:
        kb_sources = piece_knockback_sources(
            e.piece,
            item=getattr(e, 'item_key', None),
            extra_item=getattr(e, 'extra_item_key', None),
            technique=getattr(e, 'technique', None),
            ruleset=ruleset,
            bond_rules=getattr(e, 'depth_rules', ()),
        )
        if kb_sources:
            enemy_knockback.append({
                'loc': global_to_loc(start_pos[e.idx], enemy=True),
                'name': e.piece.name,
                'source': kb_sources[0],
            })

    # Verify knockback step directly against arena_engines._step / combat._knock_cell:
    # an enemy ahead pushes team-0 along (0, +1), so (col, row + 1) is the behind cell.
    stacked_columns = []
    knockback_risks = []
    coll_frac, coll_stun = arena_engines.COLLISION['unit']
    pct = int(round(coll_frac * 100))
    for u in own_units:
        if u.local_idx >= len(board_owned):
            continue
        pos = start_pos[u.idx]
        behind_pos = (pos[0], pos[1] + 1)
        behind = allies_by_pos.get(behind_pos)
        if behind is None:
            continue
        owned = board_owned[u.local_idx]
        row = {
            'uid': owned.uid,
            'name': owned.piece.name,
            'loc': global_to_loc(pos, enemy=False),
            'behind_uid': behind['uid'],
            'behind_name': behind['name'],
            'behind_loc': global_to_loc(behind_pos, enemy=False),
        }
        stacked_columns.append(row)
        if enemy_knockback:
            heavy_boots = getattr(owned, 'item', None) == 'heavy_boots'
            enemy_names = '、'.join(k['name'] for k in enemy_knockback[:3])
            if heavy_boots:
                note = f'同列身后有「{behind["name"]}」，被「{enemy_names}」击退会撞晕 {coll_stun} 秒（厚底靴免伤）'
            else:
                note = f'同列身后有「{behind["name"]}」，被「{enemy_names}」击退会撞晕（{pct}% 生命 + {coll_stun} 秒眩晕）'
            knockback_risks.append({
                **row,
                'heavy_boots': heavy_boots,
                'enemies': list(enemy_knockback),
                'damage_pct': 0 if heavy_boots else pct,
                'stun_sec': coll_stun,
                'note': note,
            })
    stacked_columns.sort(key=lambda r: r['loc'])
    knockback_risks.sort(key=lambda r: r['loc'])

    return {
        'positioning': {
            'units': unit_views,
            'warnings': all_warnings,
            'core_loc': global_to_loc(core_pos, enemy=False) if core_pos is not None else None,
        },
        'enemy_aoe': enemy_aoe,
        'splash_risks': splash_risks,
        'enemy_knockback': enemy_knockback,
        'knockback_risks': knockback_risks,
        'stacked_columns': stacked_columns,
    }


def bench_only_positioning(bench_owned, team_ctx):
    """Build positioning rule descriptors when the player board is currently empty."""
    from profiles import effective_range
    unit_views = {}
    for owned in bench_owned:
        if owned is None:
            continue
        rules = unit_effect_rules(owned, team_ctx, uid=owned.uid, on_board=False)
        unit_views[owned.uid] = {
            'uid': owned.uid,
            'name': owned.piece.name,
            'on_board': False,
            'loc': None,
            'role': getattr(owned.piece, 'role_key', 'attack'),
            'types': list(getattr(owned.piece, 'types', ())),
            'range': effective_range(owned.piece),
            'is_core': bool(getattr(owned, 'is_core', False)),
            'target_loc': None,
            'rules': rules,
            'zones': [],
            'warnings': [],
        }
    return {'units': unit_views, 'warnings': [], 'core_loc': None}
