"""Shared navigation and session-free reference data for the local game portal."""

import re
from html import escape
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

    items = demo.items_mod
    item_views = [{
        'id': key, 'name': spec['name'],
        'description': demo._item_effect(key, 'budget_v1'),
        'recipes': [[{'id': part, 'name': items.COMPONENT_NAMES[part]} for part in pair]
                    for pair in spec['pairs'] or ()],
        'source': ('组件合成；不在回合战利品池中' if key == 'lucky_egg'
                   else '组件合成 / 小回合随机战利品'),
        'slot': '每只精灵一个装备位，可卸下转移',
        'global_cap': items.LUCKY_EGG_GLOBAL_CAP if key == 'lucky_egg' else None,
        'copy_rule': (f'全场同时最多 {items.LUCKY_EGG_GLOBAL_CAP} 件，包含所有训练家已装备与仓库中的幸运蛋'
                      if key == 'lucky_egg' else '可重复合成或获得；多名精灵可各装备一件同名道具'),
        **copy.deepcopy(advice.ITEMS.get(key, {})),
    } for key, spec in items.catalog(arena.RULESET).items()]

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
        pokemon_views.append({**demo._piece_view(piece, ruleset=arena.RULESET),
                              'cost': piece.tier,
                              'pool_total': caps[sid] if caps is not None else arena.pool_cap(sid),
                              'generation': generation,
                              'generation_name': ('第二世代' if generation == 2 else '第一世代') if selected_families is None else f'第{generation}世代',
                              'pool_group': pool_group,
                              'bonds': arena_bonds.memberships(sid)})

    build_views = copy.deepcopy(advice.BUILDS)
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
            'ruleset': arena.RULESET,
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
                'description': '竞技特性满足条件时自动触发，不消耗能量，也不占本命或学习位。尼多王、水箭龟可在准备期免费切换各自两项互斥特性；大竺葵的第二特性需完成竞技挑战「羁绊编织者」解锁，其他精灵保留固定特性。',
                'coverage_note': (f"本版覆盖{covered}位精灵，共{len(traits)}项特性；"
                                  '其余精灵尚未配置，不会随机获得特性。'
                                  if covered < len(pokemon_views)
                                  else f"本版{len(pokemon_views)}位竞技精灵全部拥有特性，共{len(traits)}项特性；特性不会随机获得，始终跟随物种。"),
            },
            'techniques': arena.technique_catalog(),
            'items': item_views,
            'equipment_rules': {
                'slots_per_pokemon': 1, 'duplicates_allowed': True,
                'lucky_egg_global_cap': items.LUCKY_EGG_GLOBAL_CAP,
                'lucky_egg_count_includes_inventory': True,
                'lucky_egg_in_round_loot': False,
                'unlisted_pairs_craftable': False,
                'description': '普通装备可重复获得和合成，多只精灵可以分别携带同名装备；每只精灵只有一个装备位。',
                'exception': (f'幸运蛋为经济装备，全场同时最多 {items.LUCKY_EGG_GLOBAL_CAP} 件'
                              '（所有训练家已装备与仓库合计），只能合成，不在回合战利品池中。'),
            },
            'components': [{'id': key, 'name': items.COMPONENT_NAMES[key],
                            'source': '小回合随机战利品；第3、6轮结算额外组件八选一',
                            'recipes': [row['id'] for row in item_views
                                        if any(key == part['id'] for pair in row['recipes'] for part in pair)]}
                           for key in items.COMPONENT_ORDER],
            'augments': [{**arena.augment_view(key), **copy.deepcopy(advice.AUGMENTS.get(key, {})),
                          'source': ('完成竞技挑战后进入候选池；机器人永远从基础池抽取'
                                     if key in arena.AUGMENT_LOCKS else
                                     '第 1、7、13 轮，从三个选项中选择一个；同一强化不能重复选择'),
                          **({'unlock_challenge': arena.AUGMENT_LOCKS[key]} if key in arena.AUGMENT_LOCKS else {}),
                          'scope': '本局全队生效'} for key in arena.AUGMENTS],
            'technique_advice': _technique_advice(),
            'builds': build_views,
            'depth': _depth_catalog()}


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
