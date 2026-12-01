"""arena_v3 build plans (构筑方案, docs/81): shapes, cores, flexible slots.

A plan is *not* a fixed list of Pokémon.  It names
* a shape: 低费三星 (reroll: two 1-cost cores at 3★, played at a low level),
  单核 (one 2–3 cost carry at 3★) or 高费广度 (everything 2★, higher cost);
* cores: alternatives for the unit(s) the plan stars up;
* slots: roles described by keywords.  Every Pokémon whose main (or, where
  allowed, sub) keyword matches can fill the slot, so a missed shop roll has
  substitutes (变通).  The tests require at least 3 candidates over 2 costs per
  slot and at least 2 core alternatives.

Used by the bots (plan, pivot, level and roll targets), the prep UI (构筑指引)
and sim/keyword_lab.py --plans (equal-investment tests).
"""
import arena_keywords as kw

SHAPES = {
    'reroll': {'name': '低费三星', 'stars': 3, 'cores': 2, 'level_cap': 5, 'until': 17,
               'brief': '压在 5 级反复刷新，把两只 1 费核心升到 3★，其余位置放 2★'},
    'carry': {'name': '单核', 'stars': 3, 'cores': 1, 'level_cap': 7, 'until': 21,
              'brief': '7 级左右刷新，把一只 2–3 费主C升到 3★，队友 2★ 围绕它'},
    'wide': {'name': '高费广度', 'stars': 2, 'cores': 3, 'level_cap': 9, 'until': 0,
             'brief': '快速升级，用 2★ 的高费卡和传说铺满人口'},
}

PLANS = {
    # ------------------------------------------------------------ 低费三星
    'storm': dict(name='雷暴充能', shape='reroll', reaction='overload',
                  cores=(26, 171, 164),
                  slots=(('感电输出', ('shock',), 2), ('掠能 / 充能', ('drain', 'charge'), 1),
                         ('前排', ('retaliate', 'impact'), 2)),
                  idea='雷丘、电灯怪升 3★：普攻叠感电，电灯怪充能，敌人满层就麻痹被掠能',
                  engine='rain', damage='下雨后电系每次多叠 1 层感电，更快打出麻痹和过载；乐天河童或暴鲤龙负责下雨'),
    'venom': dict(name='毒针反伤', shape='reroll', reaction='blaze_toxin',
                  cores=(211, 31, 237),
                  slots=(('剧毒 / 扩散', ('toxin', 'spread'), 2), ('灼烧', ('burn',), 1), ('护盾 / 治疗', ('shield', 'heal'), 2)),
                  idea='千针鱼、尼多后升 3★ 站前排：被打就铺毒，再补一只灼烧凑爆燃'),
    'spikes': dict(name='钉墙推阵', shape='reroll', reaction='spike_trap',
                   cores=(195, 306, 68, 106),
                   slots=(('冲击', ('impact',), 2), ('布场', ('field',), 1), ('威压 / 受控', ('daunt', 'control'), 2)),
                   idea='沼王、可多拉升 3★：挨打铺钉，队友把敌人推进钉子打钉刺',
                   engine='wall', damage='大钢蛇、隆隆岩在敌人身后立岩墙，怪力、飞腿郎贴墙的敌人受到冲击单位的伤害 +50%，被推上墙再受 18% 最大生命并眩晕'),
    'snare': dict(name='缠根处刑', shape='reroll', reaction='execution',
                  cores=(114, 286, 76, 12),
                  slots=(('破绽', ('exposed',), 2), ('控后收割', ('control', 'drain'), 1), ('前排', ('impact', 'retaliate'), 2)),
                  idea='蔓藤怪、斗笠菇升 3★：定身不断，破绽一到就处刑'),
    'brawl': dict(name='拳脚连段', shape='reroll', reaction='venom_flurry',
                  cores=(68, 106, 162, 286),
                  slots=(('连击', ('combo',), 2), ('冲击 / 背水', ('impact', 'last_stand'), 2), ('治疗', ('heal',), 1)),
                  idea='怪力、飞腿郎升 3★：近战连段加推人，靠连击装备滚伤害'),
    # ------------------------------------------------------------ 单核
    'blaze': dict(name='烈焰爆燃', shape='carry', reaction='blaze_toxin',
                  cores=(6, 157, 136, 257),
                  slots=(('剧毒', ('toxin',), 2), ('灼烧 / 背水', ('burn', 'last_stand'), 1), ('前排', ('retaliate', 'shield'), 2)),
                  idea='一只火系主C升 3★，队友铺剧毒，灼烧和剧毒凑满就爆燃',
                  engine='sun', damage='放晴后火系每次多叠 1 层灼烧，更快凑满爆燃；太阳伊布、风速狗或大竺葵负责放晴'),
    'glacier': dict(name='冰河碎冰', shape='carry', reaction='shatter',
                    cores=(131, 91, 124, 215),
                    slots=(('冲击', ('impact',), 2), ('寒霜 / 受控', ('frost', 'control'), 1), ('护盾 / 治疗', ('shield', 'heal'), 2)),
                    idea='冰系主C升 3★ 把敌人冻住，队友把冰冻的敌人推开打碎冰'),
    'nightmare': dict(name='掠能梦魇', shape='carry', reaction='overload',
                      cores=(94, 200, 198),
                      slots=(('掠能', ('drain',), 2), ('受控', ('control',), 2), ('感电', ('shock',), 1)),
                      idea='幽灵主C升 3★：队友掠能，能量见底就睡、就挨打'),
    'execution': dict(name='破绽处刑', shape='carry', reaction='execution',
                      cores=(127, 359, 214, 65),
                      slots=(('破绽', ('exposed',), 2), ('受控', ('control',), 2), ('前排', ('impact', 'shield'), 1)),
                      idea='一只收割手升 3★，队友铺破绽和控制，残血一律收头'),
    'echo': dict(name='回响电池', shape='carry', reaction='resonance',
                 cores=(65, 196, 135),
                 slots=(('充能', ('charge',), 2), ('回响', ('echo',), 1), ('前排', ('shield', 'retaliate', 'heal'), 2)),
                 idea='施法主C升 3★，充能手把它的能量喂满，大招打两次'),
    # ------------------------------------------------------------ 高费广度
    'bulwark': dict(name='钢铁壁垒', shape='wide', reaction='shield_bash',
                    cores=(227, 376, 282, 131),
                    slots=(('反击', ('retaliate',), 2), ('护盾 / 治疗', ('shield', 'heal'), 1), ('输出', ('exposed', 'combo', 'burn'), 2)),
                    idea='盔甲鸟、巨金怪、沙奈朵 2★ 站一排，护盾吸收的伤害都弹回去'),
    'dragons': dict(name='龙之霸主', shape='wide', reaction='spike_trap',
                    cores=(149, 373, 230, 142),
                    slots=(('威压 / 冲击', ('daunt', 'impact'), 2), ('治疗 / 护盾', ('heal', 'shield'), 2), ('传说 / 回响', ('echo', 'last_stand'), 1)),
                    idea='高费龙和化石翼龙 2★ 打开局压制，靠质量和传说收尾'),
}
PLAN_ORDER = tuple(PLANS)


def _candidates(keys, exclude=(), include_sub=True):
    rows = []
    for final, (main, sub) in kw.FAMILY_AXES.items():
        if final in exclude:
            continue
        if main in keys:
            rows.append((0, kw.route_cost(final), final))
        elif include_sub and sub in keys:
            rows.append((1, kw.route_cost(final), final))
    return [final for _, _, final in sorted(rows)]


from functools import lru_cache


@lru_cache(maxsize=None)
def _slot_candidates(plan_id):
    plan = PLANS[plan_id]
    return tuple((label, keys, count, tuple(_candidates(keys, plan['cores']))) for label, keys, count in plan['slots'])


def slot_candidates(plan_id):
    return [(label, keys, count, list(c)) for label, keys, count, c in _slot_candidates(plan_id)]


def _slot_candidates_uncached(plan_id):
    plan = PLANS[plan_id]
    return [(label, keys, count, _candidates(keys, plan['cores'])) for label, keys, count in plan['slots']]


def flexibility(plan_id):
    """Per slot: number of candidates and distinct costs; cores: alternatives."""
    rows = []
    for label, keys, count, cands in slot_candidates(plan_id):
        rows.append({'slot': label, 'count': count, 'candidates': len(cands),
                     'costs': sorted({kw.route_cost(f) for f in cands})})
    return {'cores': len(PLANS[plan_id]['cores']), 'slots': rows}


# ------------------------------------------------------------------ progress
def progress(plan_id, owned):
    """How far ``owned`` ({final: best_star, ...} or iterable of (final, star)) is along a plan.

    Returns {'score', 'cores': [(final, star, need)], 'slots': [(label, filled_by, missing, candidates)]}.
    Cores count first (stars toward the shape's target), then each slot counts filled units.
    """
    if not isinstance(owned, dict):
        best = {}
        for final, star in owned:
            best[final] = max(best.get(final, 0), star)
        owned = best
    plan, shape = PLANS[plan_id], SHAPES[PLANS[plan_id]['shape']]
    cores = sorted(plan['cores'], key=lambda f: (-owned.get(f, 0), plan['cores'].index(f)))[:shape['cores']]
    # Completion in [0, 1]: cores weigh half (stars toward the target), slots the other half.
    core_part = sum(min(owned.get(f, 0), shape['stars']) / shape['stars'] for f in cores) / len(cores)
    used = set(cores)
    slots, filled_total, slot_total = [], 0, 0
    for label, keys, count, cands in slot_candidates(plan_id):
        filled = [f for f in cands if f in owned and f not in used][:count]
        used.update(filled)
        filled_total += len(filled)
        slot_total += count
        slots.append((label, filled, count - len(filled), cands))
    score = round(.5 * core_part + .5 * filled_total / slot_total, 4)
    return {'score': score, 'cores': [(f, owned.get(f, 0), shape['stars']) for f in cores], 'slots': slots}


def best_plans(owned, top=3, prefer=None):
    rows = [(progress(pid, owned)['score'] + (.1 if pid == prefer else 0.), -PLAN_ORDER.index(pid), pid)
            for pid in PLAN_ORDER]
    return [pid for _, _, pid in sorted(rows, reverse=True)[:top]]


def fits(plan_id, final):
    """('core' | slot label | None) for a final within a plan."""
    plan = PLANS[plan_id]
    if final in plan['cores']:
        return 'core'
    for label, keys, count, cands in slot_candidates(plan_id):
        if final in cands:
            return label
    return None


def name(final):
    from data import pokedex
    return pokedex().species_record(final).get('name_zh') or str(final)


def _engine_name(key):
    if not key:
        return None
    import arena_engines
    return arena_engines.ENGINES[key]['name']


def plan_view(plan_id, owned=None, shop_finals=()):
    """UI / API row: plan text, cores, slots with candidates, progress and shop matches."""
    plan, shape = PLANS[plan_id], SHAPES[PLANS[plan_id]['shape']]
    prog = progress(plan_id, owned or {})
    shop = set(shop_finals)
    slots = []
    for label, filled, missing, cands in prog['slots']:
        slots.append({'label': label, 'filled': [name(f) for f in filled], 'missing': missing,
                      'candidates': [{'name': name(f), 'cost': kw.route_cost(f), 'in_shop': f in shop,
                                      'owned': f in (owned or {})} for f in cands[:6]],
                      'more': max(0, len(cands) - 6)})
    return {'id': plan_id, 'name': plan['name'], 'shape': plan['shape'], 'shape_name': shape['name'],
            'shape_brief': shape['brief'], 'idea': plan['idea'],
            'reaction': kw.REACTIONS[plan['reaction']]['name'],
            'cores': [{'name': name(f), 'cost': kw.route_cost(f), 'star': star, 'need': need,
                       'in_shop': f in shop} for f, star, need in prog['cores']],
            'core_alternatives': [name(f) for f in plan['cores']],
            'slots': slots, 'score': prog['score'],
            'engine': _engine_name(plan.get('engine')), 'damage': plan.get('damage')}
