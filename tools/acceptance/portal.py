"""Shared navigation and session-free reference data for the local game portal."""

import re
from html import escape
from functools import lru_cache
from urllib.parse import quote


NAV_LINKS = (("/", "营地首页"), ("/play", "游戏试玩"),
             ("/design", "设计资料库"), ("/pokedex", "战术图鉴"), ("/guide", "玩法指南"),
             ("/tools", "调试工具"))
PORTAL_ROUTES = ("/", "/pokedex", "/guide", "/tools")


def _technique_advice():
    """Hand-written copy plus generated stubs so a new machine never ships blank."""
    import copy
    import arena
    import catalog_advice as advice
    table = copy.deepcopy(advice.TECHNIQUES)
    for row in arena.technique_catalog():
        if row['id'] not in table:
            table[row['id']] = {'category': 'other', 'tags': [],
                                'advice': row['description'], 'tradeoff': '',
                                'generated': True}
    return table


def wrap_page(page, path):
    """Add the same navigation without changing any page scripts or game state."""
    if 'aria-label="全站导航"' in page:
        return page
    path = path.rstrip('/') or '/'
    if path.startswith('/design/'):
        path = '/design'  # 设计资料库的子页（docs/75）
    active = path if path in dict(NAV_LINKS) else '/tools'
    links = ''.join(
        f'<a href="{url}"' + (' aria-current="page"' if url == active else '')
        + f'>{label}</a>' for url, label in NAV_LINKS)
    nav = ('<nav class="portal-nav" aria-label="全站导航">'
           '<a class="portal-brand" href="/" aria-label="PokeTactics 营地首页">'
           '<span class="portal-ball" aria-hidden="true"></span>'
           'POKÉ<span>TACTICS</span></a>'
           f'<div class="portal-links">{links}</div></nav>')
    legacy = {
        '/demo': ('经典试玩', '/play', '当前竞技试玩'),
        '/roster': ('经典 84 种棋子库', '/pokedex', '竞技精灵图鉴'),
        '/items': ('经典装备参数', '/pokedex?tab=items', '竞技道具与合成图'),
        '/synergy': ('经典属性羁绊', '/pokedex?tab=bonds', '竞技羁绊目录'),
        '/match': ('经典规则单局模拟', '/scenarios?mode=arena', '竞技战斗场景'),
        '/experiments': ('经典规则对照实验', '/scenarios?mode=arena', '竞技联动场景'),
        '/device': ('240 × 320 设备工具', '/anim?mode=arena', '竞技战斗预览'),
        '/expedition': ('设备远征工具', '/play', '竞技试玩'),
    }
    if path in legacy:
        label, destination, current = legacy[path]
        nav += ('<aside class="portal-version-note" style="padding:10px 24px;'
                'background:#e6e7d7;border-bottom:1px solid #b9c5ae;color:#42533b;'
                'font:13px/1.6 system-ui">'
                f'<strong>{label}</strong> · 保留用于经典 / 设备回归。'
                f'<a href="{destination}" style="color:inherit;margin-left:12px">打开{current} →</a></aside>')
    assets = '<link rel="stylesheet" href="/hub/assets/portal.css">'
    if 'name="viewport"' not in page and 'name=viewport' not in page:
        assets += '<meta name="viewport" content="width=device-width,initial-scale=1">'
    if '</head>' in page:
        page = page.replace('</head>', assets + '</head>', 1)
    else:
        page = re.sub(r'</title>', '</title>' + assets, page, count=1)
    classes = 'portal-page ' + ('portal-play' if path == '/play' else
                               'portal-tool-page' if active == '/tools' and path != '/tools'
                               else 'portal-hub-page')
    body = re.search(r'<body\b[^>]*>', page, flags=re.I)
    if body:
        tag = body.group()
        class_attr = re.search(r'''\bclass=(?:"([^"]*)"|'([^']*)'|([^\s>]*))''', tag)
        if class_attr:
            existing = next(value for value in class_attr.groups() if value is not None)
            tag = tag[:class_attr.start()] + f'class="{existing} {classes}"' + tag[class_attr.end():]
        else:
            tag = tag[:-1] + f' class="{classes}">'
        page = page[:body.start()] + tag + nav + page[body.end():]
    else:
        # The older console templates omit body/head closing tags.
        page = page.replace('<main', f'<body class="{classes}">{nav}<main', 1)
    return page


def catalog_view(demo, version='species_v1'):
    """Use authoritative definitions without allocating a Session.

    ``species_v1`` is the frozen legacy catalog contract.  Family versions use
    their actual templates and filter traits, bond members and build candidates
    to species legal in that pool.
    """
    arena = demo.arena_mod
    import arena_bonds
    import arena_families as families
    import arena_traits
    import catalog_advice as advice
    import copy
    from data import pokedex

    if version == families.LEGACY_VERSION:
        templates = arena.build_templates()
        caps = None
        selected_families = None
        traits = arena_traits.catalog()
        bonds = arena_bonds.catalog()
    elif version in families.VERSIONS:
        templates = families.build_templates(version)
        caps = families.pool_caps(version)
        selected_families = families.families_for(version)
        legal = set(templates)
        traits = arena_traits.catalog(include_families=True, species_ids=legal)
        from bond_view import catalog_for_templates
        bonds = catalog_for_templates(templates)
    else:
        raise ValueError('未知竞技目录版本')
    # The current family pool documents the rules new runs play (arena_v3, docs/78);
    # the frozen species_v1 / families_v1 catalogs keep their arena_v1 contract.
    current = version == families.VERSION
    ruleset = 'arena_v4' if current else arena.RULESET
    if current:
        # arena_v4 (docs/83): each Pokémon's trait is its signature mechanic.
        import arena_signatures
        traits = [row for row in (arena_signatures.trait_view(piece) for piece in templates.values()) if row]

    items = demo.items_mod
    keyword_of = _item_keywords if current else (lambda key: [])
    item_views = [{
        'id': key, 'name': spec['name'],
        'description': demo._item_effect(key, 'budget_v1'),
        'recipes': [[{'id': part, 'name': items.COMPONENT_NAMES[part]} for part in pair]
                    for pair in spec['pairs'] or ()],
        'source': ('宝物：第 9 轮起的选秀、第 10 轮后击败野怪获得；不能合成' if spec.get('treasure')
                   else '组件合成；不在回合战利品池中' if key == 'lucky_egg'
                   else '组件合成 / 小回合随机战利品'),
        'slot': ('每只精灵一个装备位（核心与「双持专精」两个）；卸下 1 金，可拆回组件' if current
                 else '每只精灵一个装备位，可卸下转移'),
        'keywords': keyword_of(key),
        'global_cap': items.LUCKY_EGG_GLOBAL_CAP if key == 'lucky_egg' else None,
        'copy_rule': (f'全场同时最多 {items.LUCKY_EGG_GLOBAL_CAP} 件，包含所有训练家已装备与仓库中的幸运蛋'
                      if key == 'lucky_egg' else '可重复合成或获得；多名精灵可各装备一件同名道具'),
        **copy.deepcopy(advice.ITEMS.get(key) or (_v3_item_advice(key) if current else {})),
    } for key, spec in items.catalog(ruleset).items()
        if not current or (key in items.obtainable(ruleset) or key == 'lucky_egg')]

    pokemon_views = []
    dex = pokedex()
    for sid, piece in templates.items():
        generation = dex.generation_of(sid)
        if selected_families is None:
            pool_group = ('第二世代精灵' if generation == 2 else
                          '传说精灵' if sid in arena.LEGENDARY else
                          '第一世代独立精灵' if sid in arena.EXPANSION_ROSTER
                          or len(dex.family_of(sid)) == 1 else '进化形态')
        else:
            family_id = families.SPECIES_FAMILY[sid]
            pool_group = ('稀有 · 限一' if family_id in families.RARE else
                          '入口家族' if sid in selected_families else '进化形态')
        pokemon_views.append({**demo._piece_view(piece, ruleset=ruleset),
                              'cost': piece.tier,
                              'pool_total': caps[sid] if caps is not None else arena.pool_cap(sid),
                              'generation': generation,
                              'generation_name': ('第二世代' if generation == 2 else '第一世代') if selected_families is None else f'第{generation}世代',
                              'pool_group': pool_group,
                              'bonds': arena_bonds.memberships(sid)})

    # Hand-written routes predate arena_v2 (several cores use retired items); the current
    # pool shows the arena_v3 build plans instead (sim/arena_builds.py, docs/81).
    build_views = [] if current else copy.deepcopy(advice.BUILDS)
    available = list(templates.values())
    for build in build_views:
        for stage_key in ('base_stage', 'transition'):
            stage = build.get(stage_key)
            if not stage:
                continue
            deployed = [templates[sid] for sid in stage['members'] if sid in templates]
            stage['bonds'] = arena_bonds.preparation(deployed, available)

    covered = sum(bool(row.get('trait')) for row in pokemon_views)
    return {'ok': True,
            'version': version,
            'ruleset': ruleset,
            'pokemon': pokemon_views,
            'bonds': bonds,
            'traits': traits,
            'trait_rules': {
                'covered_species': covered,
                'available_traits': len(traits),
                'roster_species': len(pokemon_views),
                'fixed_by_species': False, 'random_unlock': False,
                'mutually_exclusive': True, 'choice_phase': 'prep', 'choice_cost': 0,
                'occupies_skill_slot': False,
                'description': ('每只宝可梦的特性就是它的专属机制：自动触发，不消耗能量，不占本命或学习位，与其他宝可梦都不同。'
                                '原来的可选特性「强行」「雨盘」改由尼多王、水箭龟的升星路线获得。' if current else
                                '竞技特性满足条件时自动触发，不消耗能量，也不占本命或学习位。尼多王、水箭龟可在准备期免费切换各自两项互斥特性；大竺葵的第二特性需完成竞技挑战「羁绊编织者」解锁，其他精灵保留固定特性。'),
                'coverage_note': (f"本版 {covered} 种形态拥有特性（专属机制）；伊布与无畏小子进化前没有特性，选择进化路线后获得对应的专属机制。"
                                  if current else
                                  f"本版覆盖{covered}位精灵，共{len(traits)}项特性；"
                                  '其余精灵尚未配置，不会随机获得特性。'
                                  if covered < len(pokemon_views)
                                  else f"本版{len(pokemon_views)}位竞技精灵全部拥有特性，共{len(traits)}项特性；特性不会随机获得，始终跟随物种。"),
            },
            'techniques': arena.technique_catalog(ruleset),
            'items': item_views,
            'equipment_rules': {
                'slots_per_pokemon': 1, 'duplicates_allowed': True,
                'lucky_egg_global_cap': items.LUCKY_EGG_GLOBAL_CAP,
                'lucky_egg_count_includes_inventory': True,
                'lucky_egg_in_round_loot': False,
                'unlisted_pairs_craftable': False,
                'description': ('普通装备可重复获得和合成，多只精灵可以分别携带同名装备。每只精灵一个装备位，核心与「双持专精」两个；'
                                '卸下 1 金，成品可拆回组件或出售 2 金；第 12 轮起机制装备可觉醒（每局 2 件）。'
                                '专爱头巾、聚光镜、疾风羽、三色围巾、天气石、亮粉已停用。' if current else
                                '普通装备可重复获得和合成，多只精灵可以分别携带同名装备；每只精灵只有一个装备位。'),
                'exception': (f'幸运蛋为经济装备，全场同时最多 {items.LUCKY_EGG_GLOBAL_CAP} 件'
                              '（所有训练家已装备与仓库合计），只能合成，不在回合战利品池中。'),
            },
            'components': [{'id': key, 'name': items.COMPONENT_NAMES[key],
                            'source': '小回合随机战利品；第3、6轮结算额外组件八选一',
                            'recipes': [row['id'] for row in item_views
                                        if any(key == part['id'] for pair in row['recipes'] for part in pair)]}
                           for key in items.COMPONENT_ORDER],
            'augments': [{**arena.augment_view(key),
                          **copy.deepcopy(advice.AUGMENTS.get(key) or (_v3_augment_advice(key) if current else {})),
                          'source': ('完成竞技挑战后进入候选池；机器人永远从基础池抽取'
                                     if key in arena.AUGMENT_LOCKS else
                                     '第 1、7、13 轮，从三个选项中选择一个；同一强化不能重复选择'),
                          **({'unlock_challenge': arena.AUGMENT_LOCKS[key]} if key in arena.AUGMENT_LOCKS else {}),
                          'scope': '本局全队生效'} for key in _augment_pool(arena, current)],
            'plans': _plan_views() if current else None,
            'technique_advice': _technique_advice(),
            'builds': build_views,
            'depth': _depth_catalog()}


def _item_keywords(key):
    import arena_keywords as kw
    base = key[:-5] if key.endswith('_plus') else key
    rows = []
    for keyword, role in kw.ITEM_KEYWORDS.get(base, ()):
        spec = kw.KEYWORDS[keyword]
        axis = kw.AXES[spec['axis']]
        rows.append({'id': keyword, 'name': spec['name'], 'role': kw.ROLE_NAMES[role],
                     'axis_name': axis['name'], 'color': axis['color']})
    return rows


# ------------------------------------------------------------------ arena_v3 advice
# Gear and augments added after catalog_advice was written.  Mechanic items reuse
# arena_mech_items.GUIDE; recommended carriers come from the lab data that also
# drives the build cards (data/arena_v3_builds.json).
_GUIDE_CATEGORY = {'输出': 'damage', '坦克': 'survival', '控制': 'control', '联动': 'startup',
                   '辅助': 'recovery', '经济': 'economy'}
_DEPTH_ITEM_ADVICE = {
    'mind_crystal': ('startup', '施法后立即返还 20 能量，每战最多 4 次：让主C的本命更频繁。',
                     '配回响、充能队；占装备位，没有高价值本命的单位收益低。'),
    'quick_claw': ('startup', '开战 40 能量，首发本命提前；施法后 3 秒攻速 +25%。',
                   '只加速前段；长期续航不如心灵水晶。'),
    'escape_pack': ('survival', '首次低于 40% 生命时撤到后排并获得 20% 护盾，保住脆皮主C。',
                    '撤退后离开前线，近战主C的输出会中断；每战一次。'),
    'blast_core': ('counter', '携带者阵亡时对邻格敌人造成其最大生命 25% 的伤害，适合注定要先倒的前排。',
                   '携带者必须阵亡才生效，等于用装备位换一次爆炸。'),
}
_AUGMENT_ADVICE = {
    'dual_wield': ('economy', '主C能同时带两件成品装备，立即拿到 2 个组件。', '战斗中技能机失效，依赖技能机的阵容慎选。'),
    'elite_squad': ('survival', '少一个人口换全队生命、攻击 +22%，适合已经成型的高质量阵容。', '人口 -1，羁绊与流派计数会少一只。'),
    'bond_resonance': ('control', '已激活羁绊计数 +1，凑档更容易，深度断点更早出现。', '人口 -1；羁绊分散时收益很低。'),
    'fast_track': ('economy', '每轮自动补齐 1–2 费家族的同星对子（每局 3 次），帮低费三星路线提速。', '只对 1–2 费有效，单核与高费广度收益低。'),
    'free_roll': ('economy', '每轮前两次刷新免费，定向刷新 1 金起：配追星和低费三星。', '不直接增加战斗力，前期血量吃紧时慢热。'),
    'salvage': ('economy', '卖 2★ 以上棋子额外得组件，拆解免费：适合频繁转型。', '只有出售与拆解时才有收益。'),
    'treasure_hunter': ('economy', '立即 2 个组件，野怪轮获胜再得 1 个：装备成型更快。', '收益分散在整局，前期强度提升有限。'),
    'interest_master': ('economy', '利息上限 5→8，存款越多收入越高。', '需要长期存钱，与低费三星的刷新打法冲突。'),
    'charge_horn': ('startup', '开战时近战冲到最近敌人身边，获得 20% 护盾与 15 能量。', '远程阵容几乎无收益；冲进敌阵可能被集火。'),
    'vanguard': ('survival', '前排开局获得 20% 护盾，扛住对方第一轮爆发。', '只保护前排，护盾 3 秒后消失。'),
    'sniper_nest': ('damage', '后排远程射程 +1、攻击 +10%，配远程主C。', '近战阵容无收益；需要站在后排。'),
    'undying': ('survival', '每场第一个致命伤保留 1 生命并 2 秒减伤 60%。', '只救一次，且是先倒下的那一只。'),
    'chain_reaction': ('damage', '敌人阵亡时对其邻格敌人造成 12% 最大生命伤害，越打越顺。', '对方分散站位时很难连锁。'),
    'giant_slayer': ('counter', '对最大生命更高的目标伤害 +22%，克制坦克阵。', '对脆皮阵容无收益。'),
    'executioner': ('damage', '直接命中把敌人打到 12% 以下时直接击倒，配多段攻击。', '每名攻击者 3 秒冷却；对高护盾目标不稳定。'),
    'mana_siphon': ('startup', '施放本命后邻格队友 +12 能量，配紧凑站位的施法队。', '需要队友挨在一起，容易吃范围伤害。'),
    'hold_the_line': ('survival', '本场从未主动移动的单位受伤 -18%，配远程与站桩坦克。', '近战单位一移动就失效。'),
}


@lru_cache(maxsize=1)
def _builds_index():
    import json
    from pathlib import Path
    path = Path(__file__).resolve().parent.parent.parent / 'data' / 'arena_v3_builds.json'
    data = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    carriers = {}
    for final, row in data.items():
        for item in row.get('items', []):
            carriers.setdefault(item['item'], []).append((item['gain'], int(final)))
    return {key: [f for _, f in sorted(rows, reverse=True)[:6]] for key, rows in carriers.items()}


def _v3_item_advice(key):
    import arena_mech_items
    import arena_keywords as kw
    base = key[:-5] if key.endswith('_plus') else key
    keywords = [kw.KEYWORDS[k]['name'] for k, _ in kw.ITEM_KEYWORDS.get(base, ())]
    recommended = _builds_index().get(base, [])
    if base in arena_mech_items.GUIDE:
        kind, line, links = arena_mech_items.GUIDE[base][:3]
        link_text = '；'.join(text for _, text, _ in links)
        counter = '；'.join(kw.KEYWORDS[k]['counter'] for k, _ in kw.ITEM_KEYWORDS.get(base, ())[:1])
        return {'category': _GUIDE_CATEGORY.get(kind, 'startup'), 'tags': [kind] + keywords,
                'recommended': recommended, 'advice': line + ('。联动：' + link_text if link_text else '。'),
                'tradeoff': '占用一个装备位。' + (f'对手的应对：{counter}' if counter else '')}
    if base in _DEPTH_ITEM_ADVICE:
        category, line, tradeoff = _DEPTH_ITEM_ADVICE[base]
        return {'category': category, 'tags': keywords, 'recommended': recommended, 'advice': line, 'tradeoff': tradeoff}
    return {'tags': keywords, 'recommended': recommended}


def _v3_augment_advice(key):
    import arena_keywords as kw
    import arena_depth
    if key not in _AUGMENT_ADVICE:
        return {}
    category, line, tradeoff = _AUGMENT_ADVICE[key]
    keys = [k for k, _ in kw.AUGMENT_KEYWORDS.get(key, ())]
    recommended = [f for f, (m, _) in sorted(kw.FAMILY_AXES.items(), key=lambda r: (kw.route_cost(r[0]), r[0]))
                   if m in keys][:6]
    tags = [kw.KEYWORDS[k]['name'] for k in keys] or list(arena_depth.augment_tags(key))
    return {'category': category, 'tags': tags, 'recommended': recommended, 'advice': line, 'tradeoff': tradeoff}


def _augment_pool(arena, current):
    if not current:
        return list(arena.AUGMENTS)
    import arena_depth
    pool = (set(arena.AUGMENTS) - arena_depth.V2_EXCLUDED) | set(arena_depth.AUGMENTS)
    return [key for key in arena.ALL_AUGMENTS if key in pool]


def _plan_views():
    from family_catalog import glossary
    rows = []
    for plan in glossary()['plans']:
        rows.append({**plan, 'category': plan['shape'],
                     'description': plan['idea']})
    return rows


def _depth_catalog():
    """arena_v2 rule content for the guide and future catalog tabs."""
    import arena_depth
    import items
    return {'ruleset': arena_depth.RULESET,
            'augments': [{'id': key, **{k: v for k, v in spec.items() if k != 'tags'},
                          'tags': list(spec['tags'])} for key, spec in arena_depth.AUGMENTS.items()],
            'removed_augments': sorted(arena_depth.V2_EXCLUDED),
            'terrains': [arena_depth.terrain_view(key) for key in arena_depth.TERRAINS],
            'mods': [arena_depth.mod_view(key) for key in arena_depth.MODS],
            'bond_rules': [{'element': element, **arena_depth.bond_rule_view(element)}
                           for element in arena_depth.BOND_RULES],
            'items': [{'id': key, 'name': spec['name'], 'description': spec['description'],
                       'recipe': [items.COMPONENT_NAMES[c] for c in spec['pairs'][0]] if spec['pairs'] else [],
                       'treasure': bool(spec.get('treasure'))}
                      for key, spec in arena_depth.DEPTH_ITEMS.items()],
            'component_stats': {key: dict(value) for key, value in arena_depth.COMPONENT_STATS.items()}}


def document_view(relative, source):
    """Keep engineering documents and report source in the same navigation."""
    title = next((line.lstrip('# ').strip() for line in source.splitlines()
                  if line.startswith('# ')), relative)
    category = '设计文档' if relative.startswith('docs/') else '验证报告'
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} · PokeTactics</title></head><body class="portal-reference-page">
<main class="portal-document"><a href="/tools">← 返回调试工具</a>
<p class="document-category">{category} / 文档原文</p><h1>{escape(title)}</h1>
<p class="document-note">设计与工程参考。当前竞技玩法请查看 <a href="/guide">玩法指南</a>。
<a href="/{quote(relative)}" download>下载 Markdown 原文 ↓</a></p>
<pre>{escape(source)}</pre></main></body></html>'''
