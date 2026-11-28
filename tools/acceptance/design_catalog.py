"""设计资料库（/design, docs/75）：从现行规则现算的只读设计视图。

Every number and list on the design pages comes from the live rule modules in
``sim/`` (arena_v2 + families_v2 — what a new /play game uses) or from the
design tables already checked into the repo (``catalog_advice``, docs/).
Nothing here is a second copy of game data: when a field the pages want does
not exist in the rules, it is *derived* (and labelled as such) or reported in
the gap list (``gaps``) instead of being typed in by hand.

No Session is created and no battle is simulated; the views are pure functions
of the rule tables and are cached per process.
"""
from collections import Counter
from functools import lru_cache
from itertools import combinations
from pathlib import Path
from types import SimpleNamespace
import json
import re

ROOT = Path(__file__).resolve().parents[2]
RULESET = 'arena_v2'

# Design-doc groups for the three module indexes. This is an index of existing
# documents (titles are read from the files), not game data.
DOC_GROUPS = {
    'render': ('02', '16', '17', '21', '32', '33', '34', '35', '36', '37', '46', '47', '48',
               '55', '56', '58', '60', '63', '64'),
    'interaction': ('10', '11', '44', '61', '62', '66', '68', '70', '72', '73', '74'),
    'strategy': ('03', '05', '07', '12', '13', '22', '24', '26', '29', '30', '38', '39', '40',
                 '41', '42', '43', '49', '51', '53', '54', '59', '65', '67', '69', '71'),
}

SOURCE_RULE = '规则数据'
SOURCE_DERIVED = '数据推导'
SOURCE_DESIGN = '设计预期'


def _gap(page, area, field, detail, impact=''):
    return {'page': page, 'area': area, 'field': field, 'detail': detail, 'impact': impact}


def _type_zh():
    import arena_bonds
    import arena_climate
    return {**arena_climate.TYPE_ZH, **{key: name.removesuffix('系') for key, name in arena_bonds.TYPE_NAMES.items()}}


def _templates():
    import arena_families as fam
    return fam.build_templates(fam.VERSION)


# =================================================================== overview
def _doc_index(group):
    rows = []
    wanted = DOC_GROUPS[group]
    for path in sorted((ROOT / 'docs').glob('*.md')):
        number = path.name[:2]
        if number not in wanted:
            continue
        title = next((line.lstrip('# ').strip() for line in path.read_text().splitlines()
                      if line.startswith('# ')), path.stem)
        rows.append({'number': number, 'title': title, 'path': f'docs/{path.name}',
                     'href': f'/reference?path=docs/{path.name}'})
    return rows


def _markdown_table(text, heading):
    """Rows of the first table after a heading (``## heading`` prefix match)."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith('#') and heading in line), None)
    if start is None:
        return []
    rows = []
    for line in lines[start + 1:]:
        if line.startswith('#'):
            break
        if not line.startswith('|'):
            if rows:
                break
            continue
        cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
        if all(set(cell) <= set('-: ') for cell in cells):
            continue
        rows.append(cells)
    return rows[1:] if rows else []


def _strip_md(text):
    return re.sub(r'\*\*|`', '', text)


@lru_cache(maxsize=1)
def render_view():
    """渲染与动画：现有工具入口、演出资源计数与设计文档索引。"""
    from arena_scenarios import SCENARIOS
    import arena_climate
    pmd = sorted(p.stem for p in (ROOT / 'assets/pmd').glob('[0-9][0-9][0-9][0-9].json'))
    motion = sorted((ROOT / 'assets/motion').rglob('*.json')) if (ROOT / 'assets/motion').is_dir() else []
    vfx = sorted((ROOT / 'assets/vfx').rglob('*.json')) if (ROOT / 'assets/vfx').is_dir() else []
    tools = [
        {'href': '/anim?mode=arena&seed=7', 'name': '整场回放', 'detail': '当前竞技规则的一整场自动战斗，按权威事件流播放（docs/58）'},
        {'href': '/scenarios?mode=arena', 'name': '联动场景库', 'detail': f'{len(SCENARIOS)} 个固定阵容场景，用来看特性、羁绊、装备联动的演出'},
        {'href': '/animation-lab?mode=arena', 'name': '动作实验室', 'detail': '逐宝可梦六类动作实时预览，可逐帧、切阶段'},
        {'href': '/animation-editor?mode=arena', 'name': '动作编辑器', 'detail': '与试玩同源的默认 / 调参对照，带真实命中快照'},
        {'href': '/animation-workbench', 'name': '战斗动画工作台', 'detail': '编辑动作 / 特效包（JSON，仅本机可保存）'},
    ]
    scenarios = [{'id': key, 'label': spec.get('label', key), 'description': spec.get('description', ''),
                  'href': f'/anim?mode=arena&seed=7&scenario={key}'} for key, spec in SCENARIOS.items()]
    climates = [{'id': key, 'name': spec['name'], 'glyph': spec['glyph']}
                for key, spec in arena_climate.CLIMATES.items() if key != 'calm']
    return {'ok': True, 'module': 'render',
            'stats': {'pmd_species': len(pmd), 'motion_packs': len(motion), 'vfx_packs': len(vfx),
                      'scenarios': len(scenarios), 'climate_overlays': len(climates)},
            'tools': tools, 'scenarios': scenarios, 'climates': climates,
            'pmd_sample': [int(sid) for sid in pmd[:12]],
            'icon_keys': list(__import__('items').COMPONENT_ORDER) + list(__import__('arena_mech_items').TREASURES),
            'docs': _doc_index('render'),
            'note': 'PMD 精灵仅限非商业使用（assets/pmd/CREDITS.md），只在本地 / 局域网预览中显示；'
                    '公开截图请加 ?art=off。道具图标是原创矢量图（play_icons.js）。'}


@lru_cache(maxsize=1)
def interaction_view():
    """交互设计：手机操作说明直接取自 docs/74 的表格，桌面快捷取自 docs/70。"""
    doc74 = (ROOT / 'docs/74-mobile-ux-polish.md').read_text()
    phone = [{'code': _strip_md(code), 'detail': _strip_md(detail)}
             for code, detail in (row[:2] for row in _markdown_table(doc74, '## 5.') if len(row) >= 2)]
    overlay = [{'layer': row[0], 'id': _strip_md(row[1]), 'close': _strip_md(row[2]),
                'note': _strip_md(row[3]) if len(row) > 3 else ''}
               for row in _markdown_table(doc74, '## 4.') if len(row) >= 3]
    tokens = []
    tokens_css = ROOT / 'tools/acceptance/play_tokens.css'
    if tokens_css.is_file():
        for name, value in re.findall(r'(--(?:touch|fs|phone)[\w-]*)\s*:\s*([^;]+);', tokens_css.read_text()):
            tokens.append({'name': name, 'value': value.strip()})
    audit = ROOT / 'reports/mobile-ux-audit-2026-11-27.md'
    entries = [
        {'href': '/play', 'name': '试玩页（手机布局）', 'detail': '竖屏：一行 HUD + 菜单、拇指区招募、触屏拖拽布阵'},
        {'href': '/app', 'name': '安卓壳 App 下载', 'detail': '返回键先关弹层；本资料库在壳 App 内同样可用'},
    ]
    if audit.is_file():
        entries.append({'href': '/reference?path=reports/mobile-ux-audit-2026-11-27.md',
                        'name': '手机体验审计（22 条）', 'detail': '真机审计问题清单与修复状态'})
    return {'ok': True, 'module': 'interaction', 'entries': entries, 'phone': phone,
            'overlay': overlay, 'tokens': tokens, 'docs': _doc_index('interaction'),
            'source': 'docs/74-mobile-ux-polish.md §4 / §5、play_tokens.css'}


# ======================================================================== dex
_STATS = (('max_hp', '生命'), ('atk', '攻击'), ('sp_atk', '特攻'), ('defense', '防御'),
          ('sp_defense', '特防'), ('attack_interval', '攻击间隔'))


def _stage_view(piece, prev):
    import demo
    import arena_depth as depth
    import arena_skills
    view = demo._piece_view(piece, ruleset=RULESET)
    # A depth battle lends generic early forms their final form's kit at 75% power
    # (combat.Battle → arena_depth.mentor_piece); show the skill that actually fights.
    mentored = depth.mentor_piece(piece)
    skill = arena_skills.skill_for_piece(mentored)
    skill['type'] = _type_zh().get(skill['type'], skill['type'])
    borrowed = getattr(mentored, 'native_mentor', None)
    stats = view['stats']
    zh = _type_zh()
    deltas = {}
    if prev:
        for key, _ in _STATS:
            before, after = prev['stats'][key], stats[key]
            if before:
                deltas[key] = round(after / before - 1, 4)
    role = view['role_key']
    star = piece.star
    return {
        'step': star, 'sid': piece.species_id, 'name': view['name'],
        'types': [zh.get(t, t) for t in piece.types], 'type_keys': list(piece.types),
        'colors': list(view.get('colors') or ()),
        'role_key': role, 'role_name': view['role_name'], 'attack_style': view['attack_style'],
        'range': view['range'], 'stats': stats, 'deltas': deltas,
        'copies': 3 ** (star - 1), 'star_mult': depth.STAR_MULT[star - 1],
        'tier_scale': depth.TIER_SCALE.get(piece.tier, 1.),
        'skill': {'id': skill['id'], 'name': skill['name'], 'type': skill['type'], 'power': skill.get('power'),
                  'category': skill.get('category'), 'behavior': skill.get('behavior'),
                  'tags': list(skill.get('tags') or ()), 'description': skill['description'],
                  'generic': skill['id'].startswith('family_strike_'),
                  'apprentice': skill['name'].startswith('初阶·'),
                  'borrowed_from': borrowed},
        'trait': ({'name': view['trait']['name'], 'trigger': view['trait'].get('trigger'),
                   'description': view['trait']['description'], 'tags': list(view['trait'].get('tags') or ()),
                   'weather': view['trait'].get('weather')} if view.get('trait') else None),
        'trait_options': [t['name'] for t in view.get('trait_options') or ()],
        'bonds': list(view.get('bonds') or ()),
        'learnable': list(view.get('learnable') or ()),
        'mods': [depth.mod_view(key) for key in depth.mod_options(role, star)] if star >= 2 else [],
    }


def _direction(stages):
    """Which panel values grow fastest from the first to the last star (derived)."""
    if len(stages) < 2:
        return None
    first, last = stages[0], stages[-1]
    growth = {}
    for key, label in _STATS:
        a, b = first['stats'][key], last['stats'][key]
        if a:
            growth[key] = b / a if key != 'attack_interval' else a / b
    ranked = sorted(growth.items(), key=lambda kv: -kv[1])
    labels = dict(_STATS)
    changes = []
    if first['role_key'] != last['role_key']:
        changes.append(f"定位 {first['role_name']} → {last['role_name']}")
    if first['range'] != last['range']:
        changes.append(f"射程 {first['range']} → {last['range']}")
    if first['skill']['name'] != last['skill']['name']:
        changes.append(f"本命 {first['skill']['name']} → {last['skill']['name']}")
    if first['types'] != last['types']:
        changes.append('属性 ' + '/'.join(first['types']) + ' → ' + '/'.join(last['types']))
    return {'top': [{'stat': key, 'label': labels[key] if key != 'attack_interval' else '攻速',
                     'ratio': round(value, 2)} for key, value in ranked[:2]],
            'growth': {key: round(value, 3) for key, value in growth.items()},
            'changes': changes}


@lru_cache(maxsize=1)
def dex_view():
    import arena_families as fam
    import arena_depth as depth
    import arena_bonds
    import economy
    import shop
    import demo
    from data import pokedex
    from bond_view import catalog_for_templates
    dex = pokedex()
    zh = _type_zh()
    templates = _templates()
    bonds = catalog_for_templates(templates)
    bond_names = {row['id']: row['name'] for row in bonds}
    families, gaps = [], []
    generic_forms, no_trait = [], []
    for fid, (cost, paths) in fam.families_for(fam.VERSION).items():
        rare = fid in fam.RARE
        branches = []
        for path in paths:
            stages, prev = [], None
            for step in range(1, 2 if rare else 4):
                piece = fam.make_piece(fid, step, path[-1])
                stage = _stage_view(piece, prev)
                stages.append(stage)
                prev = stage
                if stage['skill']['generic']:
                    generic_forms.append(stage['name'])
                if not stage['trait']:
                    no_trait.append(stage['name'])
            branches.append({'id': path[-1], 'name': dex.species_record(path[-1])['name_zh'],
                             'path': list(path), 'path_names': [dex.species_record(s)['name_zh'] for s in path],
                             'stages': stages, 'direction': _direction(stages),
                             'repeats_last_form': len(path) < len(stages)})
        entry = branches[0]['stages'][0]
        all_types = sorted({t for b in branches for s in b['stages'] for t in s['type_keys']})
        all_bonds = sorted({k for b in branches for s in b['stages'] for k in s['bonds']})
        families.append({
            'id': fid, 'name': dex.species_record(fid)['name_zh'], 'cost': cost, 'rare': rare,
            'stock': fam.POOL_BY_COST[cost], 'generation': dex.generation_of(fid),
            'role_key': branches[0]['stages'][-1]['role_key'], 'role_name': branches[0]['stages'][-1]['role_name'],
            'types': [zh.get(t, t) for t in all_types], 'type_keys': all_types,
            'bonds': all_bonds, 'branches': branches, 'entry_sid': entry['sid'],
            'final_sids': [b['stages'][-1]['sid'] for b in branches],
        })
    if generic_forms:
        gaps.append(_gap('dex', '本命技能', 'native skill', f'{len(set(generic_forms))} 个培养形态在 arena_v2 战斗中仍用通用「家族打击」本命（终形也没有专属本命可借）：'
                         + '、'.join(sorted(set(generic_forms))[:12]) + ('…' if len(set(generic_forms)) > 12 else ''),
                         '这些形态升星时本命没有专属变化，只按星级倍率放大。'))
    if no_trait:
        gaps.append(_gap('dex', '特性', 'trait', f'{len(set(no_trait))} 个形态没有配置特性：' + '、'.join(sorted(set(no_trait))[:12])
                         + ('…' if len(set(no_trait)) > 12 else ''), '图鉴显示「未配置」。'))
    repeats = [f"{f['name']}（{b['name']}线）" for f in families for b in f['branches'] if b['repeats_last_form']]
    if repeats:
        gaps.append(_gap('dex', '升星', 'evolution path', f'{len(repeats)} 条路线不足三段形态，3★ 沿用上一形态：' + '、'.join(repeats[:10])
                         + ('…' if len(repeats) > 10 else ''), '这些 3★ 的变化只有星级倍率与技能强化。'))
    gaps.append(_gap('dex', '升星', 'growth direction', '规则里没有「升星加成方向」字段；图鉴的方向由 1★→3★ 部署面板的增长比推导。',
                     '如需策划指定方向（例如「偏坦」「偏爆发」），需要在家族表里新增字段。'))
    rare_count = sum(1 for f in families if f['rare'])
    from render_mockups import TYPE_COLORS
    type_colors = {t: demo._hex(rgb) for t, rgb in TYPE_COLORS.items()}
    import techniques as tech_mod
    type_options = sorted({t for f in families for t in f['type_keys']}, key=lambda t: list(zh).index(t) if t in zh else 99)
    return {
        'ok': True, 'ruleset': RULESET, 'pool': fam.VERSION, 'families': families,
        'counts': {'families': len(families), 'forms': len(fam.pool_caps(fam.VERSION)), 'rare': rare_count,
                   'branches': sum(len(f['branches']) for f in families)},
        'filters': {
            'types': [{'id': t, 'name': zh.get(t, t), 'color': type_colors.get(t)} for t in type_options],
            'bonds': [{'id': row['id'], 'name': row['name'], 'category': row['category']} for row in bonds],
            'costs': sorted({f['cost'] for f in families}),
            'roles': [{'id': key, 'name': name} for key, name in __import__('arena').ROLE_NAMES.items()],
            'generations': sorted({f['generation'] for f in families}),
        },
        'bond_names': bond_names,
        'technique_names': {row['id']: row['name'] for row in tech_mod.catalog(RULESET)},
        'type_colors': type_colors,
        'rules': {
            'star_mult': list(depth.STAR_MULT), 'tier_scale': {str(k): v for k, v in depth.TIER_SCALE.items()},
            'copies': [1, 3, 9], 'pool_by_cost': {str(k): v for k, v in fam.POOL_BY_COST.items()},
            'level_odds': {str(k): list(v) for k, v in shop.ARENA_LEVEL_ODDS.items()},
            'level_pop': {str(k): v for k, v in economy.LEVEL_POP.items()},
            'mod_choices': {role: {str(star): [depth.mod_view(k) for k in keys] for star, keys in row.items()}
                            for role, row in depth.MOD_CHOICES.items()},
            'technique_uses': '技能机次数 = 携带者星级（升星同时增加技能机次数）',
            'rare_rule': f"{min(c for c, _ in (fam.FAMILIES[f] for f in fam.RARE))}–{max(c for c, _ in (fam.FAMILIES[f] for f in fam.RARE))} 费为稀有家族：限一，不参与三合一培养",
        },
        'gaps': gaps,
        'source': 'sim/arena_families.py（卡池与路线）、demo._piece_view（arena_v2 部署面板）、arena_depth（星级倍率、技能强化）',
    }


# ===================================================================== items
def _guide_ctx(**over):
    ctx = {'skill_categories': set(), 'skill_ids': set(), 'techniques': set(), 'augments': set(),
           'bonds': {}, 'tactics': {}, 'items': set(), 'mods': set(), 'roles': [], 'core': None,
           'burn_payoff': False, 'control_payoff': False}
    ctx.update(over)
    return ctx


def _guide_links_for(ctx):
    """[(item_key, link_id, text)] of advisor links that fire for a synthetic context."""
    import arena_mech_items as mech
    out = []
    for key, (_arch, _line, links) in mech.GUIDE.items():
        for link_id, text, test in links:
            try:
                if test(ctx):
                    out.append((key, link_id, text))
            except (KeyError, TypeError, AttributeError):
                continue
    return out


@lru_cache(maxsize=1)
def items_view():
    import items as items_mod
    import arena_item_synergy as syn
    import arena_mech_items as mech
    import arena_depth as depth
    import arena_teaching
    import techniques as tech_mod
    import interaction_view
    import catalog_advice
    import arena_session as session
    from data import pokedex
    sess = SimpleNamespace(ruleset=RULESET, is_depth=True, is_arena=True)
    static = interaction_view._tree_static(sess)
    catalog = items_mod.catalog(RULESET)
    obtainable = set(items_mod.obtainable(RULESET))
    names = {key: spec['name'] for key, spec in items_mod.FINISHED.items()}
    gaps = []
    rows = []
    for row in static['items']:
        key = row['key']
        spec = catalog[key]
        guide = mech.GUIDE.get(key) or mech.GUIDE_BASE.get(key)
        rows.append({**row, 'recipe_names': [items_mod.COMPONENT_NAMES[c] for c in row['recipe']],
                     'description': spec.get('description') or row['effect'],
                     'archetype': guide[0] if guide else '', 'playstyle': guide[1] if guide else '',
                     'links': [text for _id, text, _t in (mech.GUIDE.get(key, (None, None, []))[2])],
                     'obtainable': key in obtainable, 'weather_kind': spec.get('weather_kind')})
        if not guide:
            gaps.append(_gap('items', '道具', 'archetype', f'{spec["name"]} 没有配装顾问的流派 / 定位文案', '配装建议无法给出用途。'))
    treasures = [{**t, 'description': catalog[t['key']]['description'],
                  'playstyle': (mech.GUIDE.get(t['key']) or ('', ''))[1]} for t in static['treasures']]
    pair_count = len(items_mod.COMPONENT_ORDER) * (len(items_mod.COMPONENT_ORDER) + 1) // 2
    if len(rows) < pair_count:
        gaps.append(_gap('items', '合成树', 'recipe', f'{pair_count} 种组件配对里只有 {len(rows)} 种对应成品', '其余配对在 arena_v2 无法合成。'))
    resonances = [{'tag': tag, 'name': syn.RESONANCES[tag][0], 'tag_name': syn.TAG_NAMES[tag],
                   'tiers': [{'count': n, 'effect': text} for n, text in zip(syn.THRESHOLDS, syn.RESONANCES[tag][1])],
                   'items': [{'key': key, 'name': names.get(key, key)} for key in catalog
                             if tag in syn.item_tags(key) and not items_mod.FINISHED[key].get('awakened')]}
                  for tag in syn.TAG_ORDER]
    duos = [{'id': duo, 'name': name, 'effect': text, 'items': [{'key': k, 'name': names.get(k, k)} for k in pair]}
            for duo, (pair, name, text) in syn.DUOS.items()]
    awakened = [{'key': row['key'], 'name': row['name'], **row['awaken']} for row in static['items'] if row.get('awaken')]
    retired = sorted(mech.RETIRED_IN_V2)

    # ------------------------------------------------------------- techniques
    templates = _templates()
    zh = _type_zh()
    dex = pokedex()
    advice = catalog_advice.TECHNIQUES
    machines = []
    for row in tech_mod.catalog(RULESET):
        tid = row['id']
        learners = sorted(sid for sid in templates if tech_mod.compatible_species(sid, tid, RULESET))
        fired = _guide_links_for(_guide_ctx(techniques={tid}))
        combos = [{'kind': '装备', 'name': names.get(key, key), 'key': key, 'text': text} for key, _l, text in fired]
        weather = __import__('arena_weather').WEATHER_TECHNIQUES.get(tid)
        if weather:
            combos += [{'kind': '装备', 'name': spec['name'], 'key': key,
                        'text': f"{spec['name']}：{spec['description'].split('。')[0]}。"}
                       for key, spec in catalog.items() if spec.get('weather_kind') == weather]
            combos += [{'kind': '特性', 'name': t['name'], 'key': t['id'], 'text': t['description']}
                       for t in _weather_traits() if t['weather'] == weather]
        adv = advice.get(tid)
        if not adv:
            gaps.append(_gap('items', '技能机', 'advice', f'技能机 {row["name"]} 没有配装文案（catalog_advice.TECHNIQUES）'))
        if not learners:
            gaps.append(_gap('items', '技能机', 'learners', f'技能机 {row["name"]} 在当前卡池没有可学的宝可梦'))
        machines.append({
            'id': tid, 'name': row['name'], 'description': row['description'],
            'category': adv['category'] if adv else arena_teaching.MOVES.get(tid, {}).get('category'),
            'tags': list(adv['tags']) if adv else [], 'advice': adv['advice'] if adv else '',
            'tradeoff': adv.get('tradeoff', '') if adv else '',
            'compatibility': row['compatibility'], 'learn_types': [zh.get(t, t) for t in row['learn_types']],
            'cost': 2, 'learner_count': len(learners),
            'learners': [{'sid': sid, 'name': dex.species_record(sid)['name_zh'],
                          'cost': templates[sid].tier} for sid in learners],
            'combos': combos, 'weather': weather,
        })
    return {
        'ok': True, 'ruleset': RULESET,
        'components': static['components'], 'items': rows, 'treasures': treasures,
        'awakened': awakened, 'awaken_round': static['awaken_round'], 'awaken_limit': static['awaken_limit'],
        'treasure_source': static['treasure_source'], 'resonances': resonances, 'duos': duos,
        'retired': [{'key': key, 'name': names.get(key, key)} for key in retired],
        'rules': {
            'slots': f"每只宝可梦 1 个装备位；核心多 1 个；海克斯「{depth.AUGMENTS['dual_wield']['name']}」全员 2 个（技能机失效）",
            'unequip': (f'卸下装备 {session.UNEQUIP_COST} 金；成品可拆回组件（{session.DISMANTLE_COST} 金，'
                        f"{depth.AUGMENTS['salvage']['name']}免费）或出售 +{session.ITEM_SELL_VALUE} 金"),
            'component_stats': '成品额外携带两件组件的基础属性（arena_depth.COMPONENT_STATS）',
            'lucky_egg_cap': items_mod.LUCKY_EGG_GLOBAL_CAP,
            'technique_uses': f'技能机次数 = 携带者星级；每次触发后再装填需 {arena_teaching.TECHNIQUE_REARM_HITS} 次有效普攻',
            'technique_cost': f"准备期 {__import__('arena').technique_catalog()[0]['cost']} 金学习；回合奖励只发放阵容中有人能学的技能机",
        },
        'techniques': machines,
        'gaps': gaps,
        'source': 'interaction_view._tree_static（合成树，与 /play 的合成树同一份）、items.catalog(arena_v2)、'
                  'arena_item_synergy（共鸣 / 觉醒 / 双持）、techniques.catalog + catalog_advice.TECHNIQUES',
    }


def _weather_traits():
    import arena_traits
    out, seen = [], set()
    for spec in list(arena_traits.TRAITS.values()) + list(getattr(arena_traits, 'ALTERNATIVES', {}).values()):
        if isinstance(spec, dict) and spec.get('weather') and spec.get('id') not in seen:
            seen.add(spec.get('id'))
            out.append({'id': spec.get('id'), 'name': spec.get('name'), 'weather': spec['weather'],
                        'description': spec.get('description', '')})
    return out


# =================================================================== climate
@lru_cache(maxsize=1)
def climate_view():
    import arena_climate as climate
    import arena_depth as depth
    import arena_weather
    import arena_traits
    import items as items_mod
    import techniques as tech_mod
    zh = _type_zh()
    templates = _templates()
    gaps = []
    # Frequencies come from the forecast function itself (200 seeds × 30 rounds).
    seeds, rounds = 200, 30
    freq, shifts, shift_rounds = Counter(), 0, Counter()
    for seed in range(seeds):
        for n in range(1, rounds + 1):
            row = climate.forecast(seed, n)
            freq[row['id']] += 1
            if row['shift']:
                shifts += 1
                shift_rounds[n] += 1
    eligible = seeds * (rounds - min(shift_rounds) + 1) if shift_rounds else 1
    pool_types = Counter(t for piece in templates.values() for t in piece.types)
    family_types = {}
    for sid, piece in templates.items():
        for t in piece.types:
            family_types.setdefault(t, set()).add(getattr(piece, 'family_id', sid))
    traits_by_weather = {}
    for sid in templates:
        for trait in arena_traits.options_for(sid):
            if trait.get('weather'):
                traits_by_weather.setdefault(trait['weather'], {})[trait['id']] = {
                    'id': trait['id'], 'name': trait['name'], 'description': trait['description']}
    rows = []
    for key in ('calm',) + climate.ROTATION:
        spec = climate.CLIMATES[key]
        boost = list(spec['boost'])
        weak = list(spec['weak'])
        beneficiaries = sorted({templates[sid].name for sid in templates
                                if set(templates[sid].types) & set(boost)})
        hurt = sorted({templates[sid].name for sid in templates if set(templates[sid].types) & set(weak)})
        missing = [t for t in boost if not pool_types.get(t)]
        if missing:
            gaps.append(_gap('climate', '天气', 'boost types',
                             f"{spec['name']}强化的 {'、'.join(zh.get(t, t) for t in missing)} 系在当前卡池（及 17 系属性表）中没有宝可梦",
                             '这一部分加成没有受益者。'))
        techs = [t for t, kind in arena_weather.WEATHER_TECHNIQUES.items() if kind == key]
        tech_names = {row['id']: row['name'] for row in tech_mod.catalog(RULESET)}
        weather_items = [{'key': k, 'name': s['name'], 'description': s['description']}
                         for k, s in items_mod.catalog(RULESET).items() if s.get('weather_kind') == key]
        bonds = [{'element': t, 'name': zh.get(t, t) + '系', 'families': len(family_types.get(t, ())),
                  'deep': depth.bond_rule_view(t)} for t in boost]
        rows.append({
            'id': key, 'name': spec['name'], 'glyph': spec['glyph'], 'lines': list(spec['lines']),
            'boost': [zh.get(t, t) for t in boost], 'weak': [zh.get(t, t) for t in weak],
            'boost_multiplier': climate.BOOST.get(key), 'weak_multiplier': climate.WEAK if weak else None,
            'frequency': round(freq[key] / (seeds * rounds), 4),
            'beneficiaries': beneficiaries, 'beneficiary_count': len(beneficiaries),
            'hurt': hurt, 'traits': list(traits_by_weather.get(key, {}).values()),
            'techniques': [{'id': t, 'name': tech_names.get(t, t)} for t in techs],
            'items': weather_items, 'bonds': bonds,
        })
    goggles = items_mod.FINISHED.get('safety_goggles')
    terrain_rows = []
    rotation_examples = []
    # The stage length is a literal inside terrain_for_round(); measure it instead of retyping it.
    stage_len = next(n for n in range(1, 60) if depth.terrain_for_round(1, n + 1) != 'plain')
    for seed in (1, 2, 3):
        rotation_examples.append({'seed': seed, 'stages': [
            {'rounds': f'{s * stage_len + 1}–{s * stage_len + stage_len}', 'id': depth.terrain_for_round(seed, s * stage_len + 1),
             'name': depth.TERRAINS[depth.terrain_for_round(seed, s * stage_len + 1)]['name']} for s in range(7)]})
    ranged = sum(1 for p in templates.values() if getattr(p, 'distance', 1) > 1)
    for key, spec in depth.TERRAINS.items():
        terrain_rows.append({'id': key, 'name': spec['name'], 'description': spec['description'],
                             'cells': [list(c) for c in spec['cells']], 'tags': list(spec['tags'])})
    gaps.append(_gap('climate', '地形', 'interactions', '地形只按格子位置生效，规则里没有地形与属性 / 道具 / 特性的直接联动；'
                     '页面里的「适合谁」由地形标签 + 射程 / 定位推导。',
                     '若要做「泥沼强化地面系」这类联动，需要在 TERRAINS 增加字段。'))
    first_shift = min(shift_rounds) if shift_rounds else None
    gaps.append(_gap('climate', '天气', 'shift chance',
                     f'转天气的起始轮与概率写在 forecast() 函数体里，没有命名常量；页面用 {seeds} 个种子统计：'
                     f'第 {first_shift} 轮起，{shifts / max(1, seeds * (rounds - first_shift + 1)):.0%} 的回合会转天气。'))
    field_skills = sorted({templates[sid].name for sid in templates
                           if (__import__('arena_skills').skill_of(sid).get('category') == 'terrain')})
    return {
        'ok': True, 'ruleset': RULESET,
        'climates': rows,
        'schedule': {'calm_rounds': climate.CALM_ROUNDS, 'shift_at': climate.SHIFT_AT, 'swap_cost': climate.SWAP_COST,
                     'shift_rate_after_6': round(shifts / eligible, 3),
                     'first_shift_round': min(shift_rounds) if shift_rounds else None, 'sample': f'{seeds} 个种子 × {rounds} 轮',
                     'window_seconds': arena_weather.WINDOW_SECONDS,
                     'rule': f'每轮一个预报，前 {climate.CALM_ROUNDS} 轮平静；同一阶段相邻两轮不重复；准备期可看本轮和之后两轮；'
                             f'祈天：每轮一次花 {climate.SWAP_COST} 金，把自己这一场改成预报的备选天气。'},
        'goggles': {'name': goggles['name'], 'description': goggles['description']} if goggles else None,
        'terrains': terrain_rows, 'terrain_rotation': list(depth.TERRAIN_ROTATION),
        'terrain_rule': f'每 {stage_len} 轮换一次地形，第 1–{stage_len} 轮为平原；之后按种子打乱的轮换顺序。格子是各方本地坐标（0 = 前排）。',
        'terrain_examples': rotation_examples, 'ranged_forms': ranged, 'forms': len(templates),
        'fields': {'stealth_rock': _stealth_rock_view(field_skills)},
        'gaps': gaps,
        'source': 'sim/arena_climate.py（天气表与预报函数）、arena_weather（技能机天气窗口）、arena_depth.TERRAINS、arena_traits',
    }


def _stealth_rock_view(native_setters):
    """Stealth rocks: the machine's rule text plus every machine / item / advisor link that names them."""
    import items as items_mod
    import techniques as tech_mod
    machines = {row['id']: row for row in tech_mod.catalog(RULESET)}
    rock = machines['stealth_rock']
    links = [f"技能机 · {machines[k]['name']}：{machines[k]['description'].split('。')[0]}。"
             for k in ('roar', 'rapid_spin') if k in machines]
    catalog = items_mod.catalog(RULESET)
    links += [f"道具 · {catalog[k]['name']}：{catalog[k]['description'].split('。')[0]}。"
              for k in ('trap_lens', 'heavy_boots') if k in catalog]
    names = {key: spec['name'] for key, spec in items_mod.FINISHED.items()}
    links += [f'道具 · {names.get(key, key)}：{text}'
              for key, _l, text in _guide_links_for(_guide_ctx(techniques={'stealth_rock'}))]
    return {'name': rock['name'], 'detail': rock['description'], 'links': links,
            'native_setters': native_setters}


# ================================================================ playstyles
def _reach(members_by_family, need):
    """Cheapest ``need`` member families by entrance cost: (families, gold for 1★ each)."""
    chosen = sorted(members_by_family.items(), key=lambda kv: (kv[1]['cost'], kv[0]))[:need]
    return chosen, sum(row['cost'] for _, row in chosen)


# Derivation knobs of the design pages (not game rules): a cost "arrives" once the shop
# shows it at least this often, and the phase names split the arena levels.
PHASE_SHOP_ODDS = 10
PHASE_LABELS = ((4, '前期'), (6, '中期'), (99, '后期'))
PHASE_RULE = (f'max(所需人口对应的等级, 最贵成员在商店出现率 ≥{PHASE_SHOP_ODDS}% 的等级)，'
              + '、'.join(f'≤L{top} {name}' if top < 99 else f'其余{name}' for top, name in PHASE_LABELS))


def _phase(level_needed, max_cost):
    import shop
    import economy
    shop_level = next((lv for lv, odds in sorted(shop.ARENA_LEVEL_ODDS.items())
                       if odds[max_cost - 1] >= PHASE_SHOP_ODDS), economy.MAX_LEVEL)
    level = max(level_needed, shop_level)
    label = next(name for top, name in PHASE_LABELS if level <= top)
    return {'level': level, 'label': label, 'shop_level': shop_level, 'pop_level': level_needed}


def _level_for_pop(n):
    import economy
    return next((lv for lv, pop in sorted(economy.LEVEL_POP.items()) if pop >= n), None)


@lru_cache(maxsize=1)
def playstyles_view():
    import arena
    import arena_bonds
    import arena_depth as depth
    import arena_climate as climate
    import arena_item_synergy as syn
    import economy
    import items as items_mod
    import techniques as tech_mod
    import catalog_advice
    from bond_view import catalog_for_templates
    from data import pokedex
    zh = _type_zh()
    dex = pokedex()
    templates = _templates()
    bonds = catalog_for_templates(templates)
    chart = json.loads((ROOT / 'data/typechart.json').read_text())
    types, mult = chart['types'], chart['multipliers']
    max_pop = economy.LEVEL_POP[economy.MAX_LEVEL]
    names = {key: spec['name'] for key, spec in items_mod.FINISHED.items()}
    gaps = []

    def family_rows(bond):
        rows = {}
        for sid in bond['members']:
            piece = templates.get(sid)
            if piece is None:
                continue
            fid = getattr(piece, 'family_id', sid)
            fam_piece = templates.get(fid, piece)
            row = rows.setdefault(fid, {'id': fid, 'name': dex.species_record(fid)['name_zh'], 'cost': fam_piece.tier,
                                        'forms': [], 'ranged': 0, 'roles': Counter()})
            row['forms'].append(piece.name)
            row['ranged'] += getattr(piece, 'distance', 1) > 1
            row['roles'][getattr(piece, 'role_key', 'attack')] += 1
        return rows

    archetypes = []
    for bond in bonds:
        fams = family_rows(bond)
        thresholds = [t['count'] for t in bond.get('thresholds', [])]
        element = bond.get('element')
        deep = depth.bond_rule_view(element) if element else None
        key_count = deep['count'] if deep else (thresholds[-1] if thresholds else 0)
        reachable = [n for n in thresholds if n <= len(fams)]
        need = min(key_count, len(fams)) if key_count else 0
        chosen, gold = _reach(fams, need)
        level_needed = _level_for_pop(need) or economy.MAX_LEVEL
        phase = _phase(level_needed, max((row['cost'] for _, row in chosen), default=1)) if chosen else None
        cores = sorted(fams.values(), key=lambda r: (-r['cost'], r['id']))[:3]
        ranged_share = (sum(r['ranged'] for r in fams.values()) / max(1, sum(len(r['forms']) for r in fams.values())))
        boosts = [{'id': k, 'name': climate.CLIMATES[k]['name'], 'glyph': climate.CLIMATES[k]['glyph']}
                  for k in climate.ROTATION if element in climate.CLIMATES[k]['boost']] if element else []
        weak_in = [{'id': k, 'name': climate.CLIMATES[k]['name'], 'glyph': climate.CLIMATES[k]['glyph']}
                   for k in climate.ROTATION if element in climate.CLIMATES[k]['weak']] if element else []
        terrain = []
        if ranged_share >= .5:
            terrain.append('高地（远程射程 +1、攻击 +8%）')
        if ranged_share < .5:
            terrain.append('余烬 / 泥沼（前排站位）')
        counters, beats = [], []
        if element in types:
            col = types.index(element)
            counters = [zh.get(t, t) for i, t in enumerate(types) if mult[i][col] >= 200]
            row = mult[types.index(element)]
            beats = [zh.get(t, t) for i, t in enumerate(types) if row[i] >= 200]
        if bond.get('category') == 'element':
            ctx = _guide_ctx(bonds={element: key_count or 2})
        else:
            ctx = _guide_ctx(tactics={bond['id']: thresholds[-1] if thresholds else 2})
        items = [{'key': key, 'name': names.get(key, key), 'text': text} for key, _l, text in _guide_links_for(ctx)]
        tactic = arena_bonds.TACTICS.get(bond['id'], {})
        if key_count and len(fams) < key_count:
            gaps.append(_gap('playstyles', '羁绊', 'reachability',
                             f"{bond['name']}的关键档 {key_count} 需要 {key_count} 个不同家族，当前卡池只有 {len(fams)} 个",
                             '这一档在当前卡池无法达成（核心 +1 或「羁绊共鸣」海克斯除外）。'))
        archetypes.append({
            'id': bond['id'], 'name': bond['name'], 'category': bond.get('category'),
            'element': element, 'thresholds': bond.get('thresholds', []),
            'deep': deep, 'key_count': key_count, 'reachable': reachable, 'family_count': len(fams),
            'families': [{'id': r['id'], 'name': r['name'], 'cost': r['cost'], 'forms': r['forms']}
                         for r in sorted(fams.values(), key=lambda r: (r['cost'], r['id']))],
            'cheapest': {'families': [{'id': fid, 'name': r['name'], 'cost': r['cost']} for fid, r in chosen],
                         'gold': gold, 'need': need},
            'phase': phase,
            'cores': [{'id': r['id'], 'name': r['name'], 'cost': r['cost']} for r in cores],
            'ranged_share': round(ranged_share, 2),
            'climates': boosts, 'weak_climates': weak_in, 'terrain': terrain,
            'countered_by': counters, 'beats': beats, 'items': items,
            'design': {'playstyle': tactic.get('playstyle'), 'synergy': list(tactic.get('synergy', ())),
                       'counterplay': tactic.get('counterplay')} if tactic else None,
            'description': bond.get('description', ''),
        })

    # Two deep breakpoints at once: minimal distinct families with dual types (derived).
    element_bonds = {a['element']: a for a in archetypes if a['category'] == 'element' and a['deep']}
    family_types = {}
    for sid, piece in templates.items():
        fid = getattr(piece, 'family_id', sid)
        family_types.setdefault(fid, set()).update(piece.types)
    pairs = []
    for e1, e2 in combinations(sorted(element_bonds), 2):
        n1, n2 = element_bonds[e1]['deep']['count'], element_bonds[e2]['deep']['count']
        both = sum(1 for ts in family_types.values() if e1 in ts and e2 in ts)
        only1 = sum(1 for ts in family_types.values() if e1 in ts and e2 not in ts)
        only2 = sum(1 for ts in family_types.values() if e2 in ts and e1 not in ts)
        best = None
        for x in range(0, min(both, max(n1, n2)) + 1):
            a, b = max(0, n1 - x), max(0, n2 - x)
            if a <= only1 and b <= only2:
                total = x + a + b
                best = total if best is None else min(best, total)
        if best is not None and best <= max_pop:
            pairs.append({'a': e1, 'b': e2, 'a_name': zh.get(e1, e1), 'b_name': zh.get(e2, e2),
                          'a_rule': element_bonds[e1]['deep']['name'], 'b_rule': element_bonds[e2]['deep']['name'],
                          'need': best, 'dual_families': both, 'level': _level_for_pop(best)})
    pairs.sort(key=lambda r: (r['need'], -r['dual_families'], r['a'], r['b']))

    # Star economics: gold and multiplier per cost × star (derived from the curve).
    economy_rows = []
    for cost, scale in sorted(depth.TIER_SCALE.items()):
        stars = [{'star': s + 1, 'mult': round(scale * m, 3), 'copies': 3 ** s, 'gold': cost * 3 ** s}
                 for s, m in enumerate(depth.STAR_MULT)]
        economy_rows.append({'cost': cost, 'stock': __import__('arena_families').POOL_BY_COST[cost],
                             'rare': cost >= 4, 'stars': stars if cost < 4 else stars[:1]})

    # Item resonance routes.
    resonance_routes = []
    for tag in syn.TAG_ORDER:
        members = [k for k in items_mod.catalog(RULESET) if tag in syn.item_tags(k)
                   and not items_mod.FINISHED[k].get('awakened')]
        resonance_routes.append({'tag': tag, 'name': syn.RESONANCES[tag][0],
                                 'tiers': [{'count': n, 'effect': t} for n, t in zip(syn.THRESHOLDS, syn.RESONANCES[tag][1])],
                                 'items': [{'key': k, 'name': names.get(k, k)} for k in members]})

    # Designed builds (catalog_advice.BUILDS), checked against the current rules.
    v2_augments = (set(arena.AUGMENTS) - depth.V2_EXCLUDED) | set(depth.AUGMENTS)
    obtainable = set(items_mod.obtainable(RULESET))
    augment_names = {**{k: v['name'] for k, v in arena.AUGMENTS.items()},
                     **{k: v['name'] for k, v in depth.AUGMENTS.items()}}
    tech_names = {row['id']: row['name'] for row in tech_mod.catalog(RULESET)}
    designed = []
    broken = softened = 0
    for build in catalog_advice.BUILDS:
        issues = []
        core = build.get('core')
        members = [core] + list(build.get('teammates') or ())
        for sid in members:
            if sid not in templates:
                issues.append(f'{dex.species_record(sid)["name_zh"]} 不在当前卡池')
        item = build.get('item')
        if item and item not in obtainable:
            issues.append(f'核心装备 {names.get(item, item)} 在 arena_v2 已停用或无法获得')
        technique = build.get('technique')
        if technique and not tech_mod.compatible_species(core, technique, RULESET):
            issues.append(f'核心学不了 {tech_names.get(technique, technique)}')
        augment = build.get('augment')
        soft = []
        if augment and augment not in v2_augments:
            # Builds treat the augment as an optional upgrade unless it converts the plan.
            (issues if build.get('augment_conversion') else soft).append(
                f'海克斯 {augment_names.get(augment, augment)} 不在 arena_v2 候选池')
        if issues:
            broken += 1
        elif soft:
            softened += 1
        core_piece = templates.get(core)
        deployed = [templates[sid] for sid in members if sid in templates]
        prep = arena_bonds.preparation(deployed, list(templates.values())) if deployed else {'entries': []}
        designed.append({
            'id': build['id'], 'name': build['name'], 'category': build.get('category'),
            'tags': list(build.get('tags') or ()),
            'core': {'sid': core, 'name': dex.species_record(core)['name_zh'],
                     'cost': core_piece.tier if core_piece else None},
            'teammates': [{'sid': sid, 'name': dex.species_record(sid)['name_zh'],
                           'cost': templates[sid].tier if sid in templates else None} for sid in build.get('teammates') or ()],
            'item': {'key': item, 'name': names.get(item, item)} if item else None,
            'technique': {'id': technique, 'name': tech_names.get(technique, technique)} if technique else None,
            'augment': {'id': augment, 'name': augment_names.get(augment, augment)} if augment else None,
            'steps': list(build.get('steps') or ()), 'positioning': build.get('positioning', ''),
            'counter': build.get('counter', ''), 'alternative': build.get('alternative', ''),
            'scenario': build.get('scenario'),
            'bonds': [{'name': e['name'], 'tier': e['tier'], 'n': e['n'], 'effect': e.get('effect', '')}
                      for e in prep.get('entries', []) if e.get('tier')],
            'phase': _phase(_level_for_pop(len(members)) or 1, max((templates[s].tier for s in members if s in templates), default=1)),
            'issues': issues, 'soft_issues': soft,
            'status': 'broken' if issues else 'partial' if soft else 'ok',
        })
    if broken or softened:
        gaps.append(_gap('playstyles', '设计流派', 'validity',
                         f'{len(designed)} 套设计流派（catalog_advice.BUILDS）按 arena_v2 校验：{broken} 套核心件失效'
                         f'（装备停用 / 宝可梦不在池中 / 学不了技能机），{softened} 套只是可选海克斯已移出 v2 候选池',
                         '这些流派写于 arena_v1 时期，尚未按 v2 更新；页面逐条标出了失效项。'))
    gaps.append(_gap('playstyles', '设计流派', 'power spike', '设计流派没有「强势期」字段；页面按成员人口与最贵成员在商店出现的等级推导。'))
    gaps.append(_gap('playstyles', '羁绊', 'counter', '属性羁绊没有「克制关系」字段；页面按属性克制表推导，战术羁绊用 sim 里的 counterplay 文案。'))
    orders = [{'id': key, **spec} for key, spec in depth.ORDERS.items() if key != 'none']
    augments = [{'id': key, 'name': spec['name'], 'brief': spec.get('brief', ''), 'tags': list(spec.get('tags') or ())}
                for key, spec in depth.AUGMENTS.items()]
    return {
        'ok': True, 'ruleset': RULESET, 'max_pop': max_pop, 'phase_rule': PHASE_RULE,
        'archetypes': archetypes, 'deep_pairs': pairs, 'economy': economy_rows,
        'resonances': resonance_routes, 'designed': designed, 'orders': orders, 'augments': augments,
        'gaps': gaps,
        'source': 'bond_view.catalog_for_templates + arena_bonds.TACTICS（羁绊与设计文案）、arena_depth（深度断点、战术指令、海克斯）、'
                  'data/typechart.json（克制）、catalog_advice.BUILDS（设计流派，逐条按 arena_v2 校验）',
    }


# ==================================================================== hub
@lru_cache(maxsize=1)
def overview_view():
    import arena_families as fam
    import arena_climate as climate
    import arena_depth as depth
    import catalog_advice
    import items as items_mod
    import techniques as tech_mod
    pages = [
        {'id': 'dex', 'module': 'strategy', 'href': '/design/dex', 'title': '宝可梦图鉴',
         'count': f'{len(fam.families_for(fam.VERSION))} 家族 · {len(fam.pool_caps(fam.VERSION))} 形态',
         'detail': '能力、本命、特性、羁绊；1★→2★→3★ 的面板变化与技能强化二选一'},
        {'id': 'items', 'module': 'strategy', 'href': '/design/items', 'title': '道具与技能机组合',
         'count': f'{len(items_mod.COMPONENT_ORDER)} 组件 · {len(items_mod.obtainable(RULESET))} 成品 · {len(tech_mod.catalog(RULESET))} 技能机',
         'detail': '合成树（组件 → 成品 → 觉醒）、共鸣与双持；技能机可学对象与联动'},
        {'id': 'climate', 'module': 'strategy', 'href': '/design/climate', 'title': '天气与地形机制',
         'count': f'{len(climate.ROTATION)} 天气 · {len(depth.TERRAINS) - 1} 地形',
         'detail': '触发方式、持续、强化 / 削弱的属性，以及和宝可梦、特性、道具的联动'},
        {'id': 'playstyles', 'module': 'strategy', 'href': '/design/playstyles', 'title': '玩法组合',
         'count': f'{len(catalog_advice.BUILDS)} 设计流派 · 羁绊推导',
         'detail': '羁绊阈值推导的流派、双断点组合、升星经济、装备共鸣与策划预期流派'},
        {'id': 'render', 'module': 'render', 'href': '/design/render', 'title': '渲染与动画',
         'count': '工具与文档索引', 'detail': '回放、场景库、动作实验室 / 编辑器，PMD 精灵与特效文档'},
        {'id': 'interaction', 'module': 'interaction', 'href': '/design/interaction', 'title': '交互设计（手机操作）',
         'count': 'docs/74 摘要', 'detail': '手机操作清单、弹层栈与返回键、设计变量、壳 App'},
    ]
    modules = [
        {'id': 'strategy', 'title': '策略玩法', 'detail': '数值、规则与构筑：从 sim/ 现行规则现算'},
        {'id': 'render', 'title': '渲染与动画', 'detail': '战斗演出、精灵与特效'},
        {'id': 'interaction', 'title': '交互设计', 'detail': '手机 / 桌面操作与弹层'},
    ]
    return {'ok': True, 'ruleset': RULESET, 'pool': fam.VERSION, 'modules': modules, 'pages': pages,
            'strategy_docs': _doc_index('strategy')}


def gaps_view():
    rows = []
    for view in (dex_view, items_view, climate_view, playstyles_view):
        rows.extend(view().get('gaps', ()))
    return {'ok': True, 'gaps': rows}


SECTIONS = {
    'overview': overview_view, 'dex': dex_view, 'items': items_view, 'climate': climate_view,
    'playstyles': playstyles_view, 'render': render_view, 'interaction': interaction_view,
    'gaps': gaps_view,
}


def section(name):
    if name not in SECTIONS:
        raise KeyError(name)
    return SECTIONS[name]()
