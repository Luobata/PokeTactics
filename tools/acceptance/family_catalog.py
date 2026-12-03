"""Read-only arena family reference, calculated from the actual combat panel.

Panels use the rules new runs play (arena_v3, docs/78).  ``families_v2`` rows
also carry the keyword layer per route: main/sub keywords, the signature
mechanic, the 2★/3★ keyword pools, the build card and the build plans the
route belongs to (docs/76–81); the response adds the keyword / reaction /
resonance / plan glossaries.
"""
from collections import Counter
from functools import lru_cache
import arena_families as families
from data import pokedex

PANEL_RULESET = 'arena_v4'


def _chip(key):
    import arena_keywords as kw
    spec = kw.KEYWORDS[key]
    axis = kw.AXES[spec['axis']]
    return dict(id=key, name=spec['name'], axis=spec['axis'], axis_name=axis['name'], color=axis['color'])


def _option(row):
    return dict(id=row['id'], slot=row['slot'], slot_name=row['slot_name'], name=row['name'], text=row['text'],
                keyword=_chip(row['keyword']), role=row['role'], change=row.get('change', 'rule'),
                signature=bool(row.get('signature')))


def route_keywords(final, rare=False):
    """Keyword layer of one route (final form): what the dex shows on its card."""
    import arena_keywords as kw
    import arena_signatures as sg
    import arena_builds as ab
    main, sub = kw.FAMILY_AXES[final]
    sig = sg.SIGNATURES[final]
    card = sg.build_card(final)
    reactions = [rid for rid, r in kw.REACTIONS.items() if main in r['keys'] or sub in r['keys']]
    if rare:
        keystone = kw.TEMPLATES[main]['keystone']
        star = dict(rare=True, innate=dict(name=keystone['name'], text=keystone['text'], keyword=_chip(main)))
    else:
        star = dict(rare=False,
                    routes=[dict(id=r['id'], name=r['name'], two=_option(r['two']), three=_option(r['three']),
                                 trait=r['trait'][1] if r['trait'] else None) for r in kw.routes_for(final)],
                    two=[_option(o) for o in kw.fixed_options(final, 2)],
                    three=[_option(o) for o in kw.fixed_options(final, 3)],
                    inspiration=dict(
                        text='第三个选项按你当前场上最强的流派生成：能和本卡主词条组成反应时，强化那个反应；'
                             '否则给出该流派的一个兑现词条。同一局同一时点结果固定。',
                        reactions=[dict(id=rid, name=kw.REACTIONS[rid]['name'])
                                   for rid in kw.reactions_with(main)]))
    plans = []
    for pid in ab.PLAN_ORDER:
        role = ab.fits(pid, final)
        if role:
            plan = ab.PLANS[pid]
            plans.append(dict(id=pid, name=plan['name'], shape_name=ab.SHAPES[plan['shape']]['name'],
                              role='核心' if role == 'core' else role))
    import arena_engines
    from data import pokedex
    return dict(main=_chip(main), sub=_chip(sub),
                engines=arena_engines.tag_view(final, pokedex().species_record(final).get('types', ())),
                signature=dict(name=sig['name'], text=sig['text'], idea=sig['idea'], keyword=_chip(sig['keyword'])),
                star=star, card=dict(idea=card['idea'], partners=card['partners'], items=card['items'],
                                     counter=card['counter'], source=card['source']),
                reactions=[dict(id=rid, name=kw.REACTIONS[rid]['name']) for rid in reactions],
                plans=plans)


def glossary():
    """Keyword / reaction / resonance / build-plan reference shared by every card."""
    import arena_keywords as kw
    import arena_builds as ab
    axes = []
    for axis in kw.AXIS_ORDER:
        spec = kw.AXES[axis]
        keys = []
        for key in kw.AXIS_KEYWORDS[axis]:
            k = kw.KEYWORDS[key]
            members = [f for f, pair in kw.FAMILY_AXES.items() if key in pair]
            tpl = kw.TEMPLATES[key]
            keys.append(dict(id=key, name=k['name'], define=k['define'], counter=k['counter'],
                             options=[dict(slot={'deepen': '2★ 本色', 'link': '2★ 接入 / 协同',
                                                 'keystone': '3★ 主轴质变', 'payoff': '3★ 副轴兑现'}[kind],
                                           name=tpl[kind]['name'], text=tpl[kind]['text'])
                                      for kind in kw.TEMPLATE_KINDS],
                             reactions=[kw.REACTIONS[rid]['name'] for rid in kw.reactions_with(key)],
                             main=sum(1 for f in members if kw.FAMILY_AXES[f][0] == key),
                             sub=sum(1 for f in members if kw.FAMILY_AXES[f][1] == key)))
        axes.append(dict(id=axis, name=spec['name'], color=spec['color'], brief=spec['brief'], keywords=keys,
                         resonance=[dict(count=n, effect=text)
                                    for n, text in zip(kw.RESONANCE_THRESHOLDS, kw.resonance_for(PANEL_RULESET)[axis])]))
    reactions = [dict(id=rid, name=r['name'], keys=[_chip(k) for k in r['keys']], need=r['need'],
                      effect=r['effect']) for rid, r in kw.REACTIONS.items()]
    plans = []
    for pid in ab.PLAN_ORDER:
        view = ab.plan_view(pid)
        plans.append(dict(id=pid, name=view['name'], shape=view['shape'], shape_name=view['shape_name'],
                          shape_brief=view['shape_brief'], idea=view['idea'], reaction=view['reaction'],
                          engine=view.get('engine'), damage=view.get('damage'),
                          cores=[dict(name=ab.name(f), cost=kw.route_cost(f)) for f in ab.PLANS[pid]['cores']],
                          slots=[dict(label=label, count=count,
                                      candidates=[dict(name=ab.name(f), cost=kw.route_cost(f)) for f in cands])
                                 for label, keys, count, cands in ab.slot_candidates(pid)]))
    import arena_engines
    return dict(axes=axes, reactions=reactions, plans=plans, engines=arena_engines.catalog(),
                shapes=[dict(id=k, name=v['name'], brief=v['brief']) for k, v in ab.SHAPES.items()],
                star_rules=dict(
                    multipliers='星级倍率：2★ ×1.6；3★ 1 费 ×3.3、2 费 ×3.0、3 费及以上 ×2.6（已计入下方部署面板）。'
                                '面板只有四项：生命、攻击（物攻与特攻合一）、防御（物防与特防合一）、攻速；种族值只决定这四项的比例，同费用总点数相同。',
                    picks='升到 2★ 时从两条路线中选一条（永久），3★ 自动获得这条路线的强化；本命大招附带属性层数（灼烧 / 剧毒 / 感电 / 寒霜）。'
                          '每只宝可梦的特性就是它的专属机制，与其他宝可梦都不同。',
                    chase='准备阶段可对最多 2 个家族「追星」：刷新时它们在同费用档的出现权重 ×4。'))


@lru_cache(maxsize=2)
def catalog_view(version=families.VERSION):
    import demo
    import arena_bonds
    import arena_research
    dex = pokedex()
    rows = []
    for fid, (cost, paths) in families.families_for(version).items():
        branches = []
        for path in paths:
            stages = []
            for step in range(1, 2 if fid in families.RARE else 4):
                piece = families.make_piece(fid, step, path[-1])
                view = demo._piece_view(piece, ruleset=PANEL_RULESET)
                view.update(copies=3 ** (step - 1), total_cost=cost * 3 ** (step - 1),
                            growth_label=('稀有 · 限一' if fid in families.RARE else
                                          ('初始', '进阶', '满培养')[step - 1]))
                stages.append(view)
            branches.append(dict(id=path[-1], name=dex.species_record(path[-1])['name_zh'],
                                 path=list(path), stages=stages,
                                 keywords=route_keywords(path[-1], fid in families.RARE)
                                 if version == families.VERSION else None))
        rows.append(dict(id=fid, name=dex.species_record(fid)['name_zh'], cost=cost,
                         stock=families.POOL_BY_COST[cost], rare=fid in families.RARE,
                         generation=dex.generation_of(fid), branches=branches))
    return dict(ok=True, version=version, families=rows, ruleset=PANEL_RULESET,
                glossary=glossary() if version == families.VERSION else None,
                research_catalog=arena_research.catalog(),
                bond_catalog=[dict(id=row['id'], name=row['name']) for row in arena_bonds.catalog()],
                distribution=dict(Counter(row['cost'] for row in rows)),
                forms=len(families.pool_caps(version)), total_stock=sum(row['stock'] for row in rows),
                note='面板来自实战计算，包含费用预算、培养与定位；不含装备、羁绊、海克斯及战中特性触发。面板不能代表胜率。')


@lru_cache(maxsize=2)
def reference_view(version=families.VERSION):
    dex = pokedex()
    selected = families.families_for(version)
    active = families.pool_caps(version)
    rows = []
    for sid, record in sorted(dex.reference_species.items()):
        fid = families.SPECIES_FAMILY.get(sid) if sid in active else None
        rows.append(dict(id=sid, name=record['name_zh'], name_en=record['name'],
                         generation=dex.generation_of(sid), types=record['types'],
                         base=record['base'], lineage=record['lineage'],
                         evolves_to=record.get('evolves_to', []),
                         playable=fid is not None, family=fid,
                         family_name=dex.species_record(fid)['name_zh'] if fid else None,
                         cost=selected[fid][0] if fid else None))
    return dict(ok=True, version=version, species=rows,
                note='这里展示第三世代原作资料，种族值不是竞技部署面板。只有标记为已入竞技的精选家族能在当前卡池培养；资料收录不会自动增加商店候选。')
