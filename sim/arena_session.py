"""arena_v2 session rules: economy, items, skill modifiers, core unit, draft rounds.

The demo session (tools/acceptance/demo.py) calls these helpers only when its
ruleset is arena_v2. Every function is deterministic given the session seed
and round; nothing here touches arena_v1 sessions.
"""
import copy

import arena_depth
import economy
import items
import rng as rng_mod
import techniques

RULESET = 'arena_v2'
SIMULATIONS_PER_ROUND = 2
FAST_TRACK_LIMIT = 3
SIMULATION_BATTLES = 10
TARGETED_REFRESH_COST = 3
UNEQUIP_COST = 1
DISMANTLE_COST = 1
ITEM_SELL_VALUE = 2
DRAFT_ROUNDS = (4, 9, 14, 19, 24)
LOSS_RELIEF_STREAK = 3


def is_depth(session):
    import tactics
    return tactics.is_depth(getattr(session, 'ruleset', None))


def is_keywords(session):
    import tactics
    return tactics.is_keywords(getattr(session, 'ruleset', None))


def augment_keys(seat):
    return [a['id'] if isinstance(a, dict) else a for a in seat.arena_augments_selected]


def has(seat, key):
    return key in augment_keys(seat)


def seat_state(seat):
    """Per-seat v2 counters (persisted by session_save)."""
    state = getattr(seat, 'depth', None)
    if state is None:
        state = {}
        seat.depth = state
    for key, value in (('free_refreshes', 0), ('relief', 0), ('sims', 0), ('targeted', 0),
                       ('fast_track', 0), ('awakened', 0), ('climate_swap', 0), ('draft_uid', None), ('order', 'none'),
                       ('quests', {}), ('quests_done', [])):
        state.setdefault(key, value)
    return state


# ------------------------------------------------------------------ orders
def order_of(session, seat):
    if seat is None:
        return 'none'
    if seat is not session.player:
        return arena_depth.bot_order(seat.board, _opponent_board(session, seat))
    return seat_state(seat)['order']


def _opponent_board(session, seat):
    for a, b in getattr(session, 'pairs', None) or []:
        if a is seat:
            return b.board
        if b is seat:
            return a.board
    if getattr(session, 'ghost_seat', None) is seat and session.ghost_src is not None:
        return session.ghost_src.board
    return None


def set_order(seat, key):
    if key not in arena_depth.ORDERS:
        raise ValueError('未知战术指令')
    if key == 'protect_core' and not any(getattr(o, 'is_core', False) for o in seat.board):
        raise ValueError('「护驾」需要先在场上指定核心')
    seat_state(seat)['order'] = key
    return f'战术指令：{arena_depth.ORDERS[key]["name"]}'


# ------------------------------------------------------------------ bond quests
QUEST_WINS = 3
QUEST_GOLD = 2


def rule_name(rule):
    return next((r[2] for r in arena_depth.BOND_RULES.values() if r[1] == rule), rule)


def update_quests(session, seat, result, rules):
    """Win QUEST_WINS battles in which a depth breakpoint contributed -> one-time reward."""
    if result != 'win' or not rules:
        return []
    state = seat_state(seat)
    messages = []
    for rule in sorted(rules):
        if rule in state['quests_done']:
            continue
        state['quests'][rule] = state['quests'].get(rule, 0) + 1
        if state['quests'][rule] >= QUEST_WINS:
            state['quests_done'].append(rule)
            order = items.COMPONENT_ORDER
            component = order[(session.seed + session.round_no + seat.seat + len(rule)) % len(order)]
            seat.inventory.add_component(component)
            seat.gold += QUEST_GOLD
            messages.append(f'羁绊任务完成「{rule_name(rule)}」：+{QUEST_GOLD} 金、{items.COMPONENT_NAMES[component]}')
    return messages


def quest_view(seat):
    state = seat_state(seat)
    rows = []
    for element, rule in arena_depth.BOND_RULES.items():
        key = rule[1]
        if key in state['quests'] or key in state['quests_done']:
            rows.append({'id': key, 'name': rule[2], 'progress': min(QUEST_WINS, state['quests'].get(key, 0)),
                         'goal': QUEST_WINS, 'done': key in state['quests_done']})
    return rows


# ------------------------------------------------------------------ economy
def population(seat):
    base = economy.pop_of(seat.level)
    return max(1, base - arena_depth.population_penalty(augment_keys(seat)))


def extra_interest(seat, gold_after_base):
    """interest_master raises the interest cap from 5 to 8."""
    if not has(seat, 'interest_master'):
        return 0
    return max(0, min(gold_after_base // 10, 8) - min(gold_after_base // 10, economy.INTEREST_CAP))


def refresh_cost(seat):
    return 0 if seat_state(seat)['free_refreshes'] > 0 else economy.REFRESH_COST


def spend_refresh(seat):
    state = seat_state(seat)
    if state['free_refreshes'] > 0:
        state['free_refreshes'] -= 1
        return 0
    seat.gold -= economy.REFRESH_COST
    return economy.REFRESH_COST


def targeted_cost(seat):
    """Base 3 (1 with free_roll); each extra targeted roll in the same round costs +1."""
    base = 1 if has(seat, 'free_roll') else TARGETED_REFRESH_COST
    return base + seat_state(seat)['targeted']


def type_options(session):
    import arena_bonds
    return [{'id': key, 'name': arena_bonds.TYPE_NAMES[key]} for key in arena_bonds.ELEMENT_TIERS]


def family_has_type(fid, element):
    from arena_families import FAMILIES
    from data import pokedex
    dex = pokedex()
    if fid not in FAMILIES:
        return dex.has_species(fid) and element in dex.species_record(fid)['types']
    return any(element in dex.species_record(sid)['types']
               for path in FAMILIES[fid][1] for sid in path)


def targeted_roll(session, seat, element, rng):
    """Reroll every slot from families that carry ``element`` (same level odds)."""
    shop = seat.shop
    for sid in shop.slots:
        if sid is not None:
            shop.pool.put(sid)
    import shop as shop_mod
    odds = shop_mod.ARENA_LEVEL_ODDS[min(max(seat.level, 1), max(shop_mod.ARENA_LEVEL_ODDS))]
    tiers = tuple(range(1, len(odds) + 1))
    slots = []
    for _ in range(shop.slot_count):
        tier = rng.choices(tiers, weights=odds)[0]
        chosen = None
        for t in (tier, tier - 1, tier + 1, *tiers):
            if t not in tiers:
                continue
            avail = [sid for sid, piece in shop.templates.items()
                     if piece.tier == t and shop.pool.remaining.get(sid, 0) > 0
                     and family_has_type(sid, element)]
            if avail:
                chosen = rng.choice(sorted(avail))
                shop.pool.take(chosen)
                break
        if chosen is None:
            chosen = shop_mod.draw_slot(rng, seat.level, shop.pool, shop.templates)
        slots.append(chosen)
    shop.slots = slots


# ------------------------------------------------------------------ items
def item_slots(owned, seat):
    return 2 if (getattr(owned, 'is_core', False) or has(seat, 'dual_wield')) else 1


def dismantle(seat, key):
    if key not in seat.inventory.finished:
        raise ValueError('仓库里没有这件成品装备')
    components = arena_depth.recipe_components(key)
    if not components:
        raise ValueError('这件装备无法拆解')
    cost = 0 if has(seat, 'salvage') else DISMANTLE_COST
    if seat.gold < cost:
        raise ValueError(f'拆解需要 {cost} 金币')
    seat.gold -= cost
    seat.inventory.finished.remove(key)
    for component in components:
        seat.inventory.add_component(component)
    names = '、'.join(items.COMPONENT_NAMES[c] for c in components)
    return f'拆解{items.FINISHED[key]["name"]}，取回{names}' + (f'（-{cost} 金）' if cost else '')


def swap_climate(session, seat):
    """Pay to fight this round's battle in the forecast's alternative weather."""
    import arena_climate
    state = seat_state(seat)
    preview = arena_climate.swap_preview(session.seed, session.round_no)
    if not preview['available']:
        raise ValueError('本轮天气无法改变')
    if state['climate_swap'] == session.round_no:
        raise ValueError('本轮已经改变过天气')
    if seat.gold < arena_climate.SWAP_COST:
        raise ValueError(f'改变天气需要 {arena_climate.SWAP_COST} 金币')
    seat.gold -= arena_climate.SWAP_COST
    state['climate_swap'] = session.round_no
    return (f"祈天成功：本轮你的战斗改为{preview['to']['name']}"
            f"（原{preview['from']['name']}，-{arena_climate.SWAP_COST} 金）")


def awaken_options(seat, round_no):
    """[{key, where, uid, components, ready}] for every awakenable item the seat holds."""
    import arena_item_synergy as syn
    left = syn.AWAKEN_LIMIT - seat_state(seat)['awakened']
    rows = []
    places = [('inventory', None, key) for key in dict.fromkeys(seat.inventory.finished)]
    for owned in seat.all_pieces():
        for slot, key in (('item', owned.item), ('extra_item', getattr(owned, 'extra_item', None))):
            if key:
                places.append((slot, owned, key))
    for where, owned, key in places:
        if key not in syn.AWAKEN:
            continue
        comps = syn.awaken_components(key)
        have = [c for c in comps if seat.inventory.components.get(c, 0) > 0]
        rows.append({'key': key, 'where': where, 'uid': owned.uid if owned else None,
                     'unit': owned.piece.name if owned else None, 'components': list(comps),
                     'have': have, 'ready': bool(have) and left > 0 and round_no >= syn.AWAKEN_ROUND})
    return {'round': syn.AWAKEN_ROUND, 'left': max(0, left), 'limit': syn.AWAKEN_LIMIT, 'options': rows}


def awaken(seat, key, round_no, owned=None, component=None):
    """Upgrade a held mechanic item with one of its own recipe components."""
    import arena_item_synergy as syn
    if key not in syn.AWAKEN:
        raise ValueError('这件装备没有觉醒形态')
    if round_no < syn.AWAKEN_ROUND:
        raise ValueError(f'第 {syn.AWAKEN_ROUND} 轮起才能觉醒装备')
    state = seat_state(seat)
    if state['awakened'] >= syn.AWAKEN_LIMIT:
        raise ValueError(f'每局最多觉醒 {syn.AWAKEN_LIMIT} 件装备')
    comps = syn.awaken_components(key)
    choices = [component] if component else [c for c in comps if seat.inventory.components.get(c, 0) > 0]
    pick = next((c for c in choices if c in comps and seat.inventory.components.get(c, 0) > 0), None)
    if pick is None:
        names = ' / '.join(items.COMPONENT_NAMES[c] for c in comps)
        raise ValueError(f'觉醒需要一个组件：{names}')
    plus = syn.awakened_key(key)
    if owned is None:
        if key not in seat.inventory.finished:
            raise ValueError('仓库里没有这件装备')
        index = seat.inventory.finished.index(key)
        seat.inventory.finished[index] = plus
    elif owned.item == key:
        owned.item = plus
    elif getattr(owned, 'extra_item', None) == key:
        owned.extra_item = plus
    else:
        raise ValueError('这只宝可梦没有携带这件装备')
    seat.inventory.components[pick] -= 1
    state['awakened'] += 1
    return (f'{items.FINISHED[key]["name"]} 觉醒！（消耗{items.COMPONENT_NAMES[pick]}，'
            f'本局还可觉醒 {syn.AWAKEN_LIMIT - state["awakened"]} 件）')


def draft_sell_value(seat, owned, value):
    """A unit drafted this round sells for 0 (no free item laundering)."""
    uid = seat_state(seat).get('draft_uid')
    return 0 if uid is not None and owned.uid == uid else value


def sell_item(seat, key):
    if key not in seat.inventory.finished:
        raise ValueError('仓库里没有这件成品装备')
    seat.inventory.finished.remove(key)
    seat.gold += ITEM_SELL_VALUE
    return f'出售{items.FINISHED[key]["name"]}（+{ITEM_SELL_VALUE} 金）'


def salvage_bonus(session, seat, owned):
    """Selling a 2/3-star unit with salvage yields one deterministic component."""
    if not has(seat, 'salvage') or getattr(owned.piece, 'star', 1) < 2:
        return None
    order = items.COMPONENT_ORDER
    seed_key = sum(ord(ch) for ch in (owned.uid or owned.piece.name))
    component = order[(seed_key + session.round_no) % len(order)]
    seat.inventory.add_component(component)
    return component


# ------------------------------------------------------------------ rewards
def roll_rewards(rng, result, seat):
    """One reward per battle; techniques only if someone on the seat can learn it."""
    pools = {
        'component': list(items.COMPONENT_ORDER),
        'item': items.obtainable(RULESET),
    }
    pieces = seat.all_pieces()
    learnable = [key for key in techniques.ids_for(RULESET)
                 if any(techniques.compatible_species(o.piece.species_id, key, RULESET)
                        for o in pieces)]
    if learnable:
        pools['technique'] = learnable
    weights = {'component': 5, 'item': 2, 'technique': 2}
    kinds = list(pools)
    kind = rng.choices(kinds, weights=[weights[k] for k in kinds])[0]
    grants = [{'kind': kind, 'key': rng.choice(pools[kind])}]
    if result == 'loss' and seat.streak <= -LOSS_RELIEF_STREAK:
        grants.append({'kind': 'component', 'key': rng.choice(pools['component'])})
    return grants


# ------------------------------------------------------------------ skill mods
# arena_v2: role-wide either/or modifiers (arena_depth.MODS).
# arena_v3: per-family keyword picks (arena_keywords.star_options); ids look like
# "6:2:deepen:burn" and are stored in the same ``skill_mods`` list.
def _seat_ruleset(seat):
    return getattr(getattr(seat, 'inventory', None), 'ruleset', None)


def is_keyword_pick(key):
    return isinstance(key, str) and ':' in key


def board_keywords(seat):
    """Keyword sets of a seat's on-board pieces (cards + items) for axis counts."""
    import arena_keywords
    cards = []
    ruleset = _seat_ruleset(seat)
    for owned in getattr(seat, 'board', ()) or ():
        cards.append(piece_keywords(owned, ruleset))
    return cards


def effective_picks(piece, picks, ruleset=None):
    """Pick ids in effect: v4 stores one route id and adds its 3★ stage at 3 stars."""
    import arena_keywords
    picks = [k for k in (picks or ()) if is_keyword_pick(k)]
    if ruleset != 'arena_v4' or not picks:
        return picks
    try:
        final = arena_keywords.route_final(piece.species_id, getattr(piece, 'branch_id', None))
    except KeyError:
        return picks
    return arena_keywords.route_picks(final, picks, getattr(piece, 'star', 1))


def piece_keywords(owned, ruleset=None):
    import arena_keywords
    piece = owned.piece
    keys = set()
    try:
        final = arena_keywords.route_final(piece.species_id, getattr(piece, 'branch_id', None))
    except KeyError:
        final = None
    if final is not None:
        picks = [arena_keywords.option_by_id(k) for k in
                 effective_picks(piece, getattr(owned, 'skill_mods', None) or (), ruleset)]
        keys.update(arena_keywords.card_keywords(final, picks))
    for item in (getattr(owned, 'item', None), getattr(owned, 'extra_item', None)):
        if item:
            base = item[:-5] if item.endswith('_plus') else item
            keys.update(k for k, _ in arena_keywords.ITEM_KEYWORDS.get(base, ()))
    if ruleset == 'arena_v4' and getattr(owned, 'technique', None):
        import arena_engines
        word = arena_engines.TECHNIQUE_KEYWORDS.get(owned.technique)
        if word:
            keys.add(word)       # teaching machines carry a keyword (docs/84 §10)
    return tuple(sorted(keys))


def _chip(key, role, option=None):
    import arena_keywords
    spec = arena_keywords.KEYWORDS[key]
    axis = arena_keywords.AXES[spec['axis']]
    row = {'id': key, 'name': spec['name'], 'axis': spec['axis'], 'axis_name': axis['name'],
           'color': axis['color'], 'role': role, 'define': spec['define']}
    if option is not None:
        row.update(option=option['name'], slot_name=option['slot_name'], text=option['text'])
    return row


def piece_keyword_view(piece, picks=(), ruleset=None):
    """Keyword chips for a card: 主 / 副 plus picked star-up options."""
    import arena_keywords
    try:
        final = arena_keywords.route_final(piece.species_id, getattr(piece, 'branch_id', None))
    except KeyError:
        paths = [path for _, _, path in arena_keywords.routes() if piece.species_id in path]
        if not paths:
            return []
        final = paths[0][-1]
    main, sub = arena_keywords.FAMILY_AXES[final]
    rows = [_chip(main, 'main'), _chip(sub, 'sub')]
    import arena_signatures
    sig = arena_signatures.signature(final)
    if sig is not None and ruleset != 'arena_v4':
        rows.append({**_chip(sig['keyword'], 'sig'), 'option': sig['name'], 'slot_name': '专属',
                     'text': sig['text'], 'idea': sig['idea']})
    for key in picks:
        if is_keyword_pick(key):
            option = arena_keywords.option_by_id(key)
            rows.append(_chip(option['keyword'], 'pick', option))
    return rows


def build_card_view(piece):
    import arena_keywords
    import arena_signatures
    try:
        final = arena_keywords.route_final(piece.species_id, getattr(piece, 'branch_id', None))
    except KeyError:
        paths = [path for _, _, path in arena_keywords.routes() if piece.species_id in path]
        if not paths:
            return None
        final = paths[0][-1]
    return arena_signatures.build_card(final)


def engine_tags(piece):
    """arena_v4 build-engine tags (docs/84): what this card provides and what it cashes in."""
    import arena_engines
    import arena_keywords
    try:
        final = arena_keywords.route_final(piece.species_id, getattr(piece, 'branch_id', None))
    except KeyError:
        return None
    from data import pokedex
    return arena_engines.tag_view(final, pokedex().species_record(final).get('types', ()))


# ------------------------------------------------------------------ 追星 (docs/81)
CHASE_LIMIT = 2


def chase_of(seat):
    return list((getattr(seat, 'depth', None) or {}).get('chase', ()))


def sync_chase(seat):
    shop = getattr(seat, 'shop', None)
    if shop is not None:
        shop.chase = frozenset(chase_of(seat))


def toggle_chase(session, seat, family_id):
    """Add / remove a chased family (arena_v3 only, at most CHASE_LIMIT)."""
    import arena_families
    if not is_keywords(session):
        raise ValueError('当前规则没有追星')
    if family_id not in arena_families.FAMILIES or family_id in arena_families.RARE:
        raise ValueError('这个家族不能追星')
    chase = chase_of(seat)
    name = session.templates[family_id].name if family_id in getattr(session, 'templates', {}) else str(family_id)
    if family_id in chase:
        chase.remove(family_id)
        message = f'取消追星：{name}'
    else:
        if len(chase) >= CHASE_LIMIT:
            raise ValueError(f'最多同时追星 {CHASE_LIMIT} 个家族')
        chase.append(family_id)
        message = f'开始追星：{name}（下次刷新起，同费用档里出现概率 ×{__import__("shop").CHASE_WEIGHT}）'
    seat_state(seat)['chase'] = chase
    sync_chase(seat)
    return message


def _finals_of(piece):
    import arena_keywords
    return {path[-1] for _, _, path in arena_keywords.routes() if piece.species_id in path}


def plans_view(session):
    """构筑指引 (docs/81): the three plans closest to the player's units, with shop matches."""
    import arena_builds
    import arena_keywords
    seat = session.player
    owned = {}
    for o in seat.all_pieces():
        try:
            final = arena_keywords.route_final(o.piece.species_id, getattr(o.piece, 'branch_id', None))
        except KeyError:
            continue
        owned[final] = max(owned.get(final, 0), getattr(o.piece, 'star', 1))
    shop = set()
    for sid in seat.shop.slots:
        if sid is not None:
            shop |= _finals_of(seat.templates[sid])
    top = arena_builds.best_plans(owned, top=3)
    chase = chase_of(seat)
    return {'plans': [arena_builds.plan_view(pid, owned, shop) for pid in top],
            'others': [{'id': pid, 'name': arena_builds.PLANS[pid]['name'],
                        'shape_name': arena_builds.SHAPES[arena_builds.PLANS[pid]['shape']]['name']}
                       for pid in arena_builds.PLAN_ORDER if pid not in top],
            'chase': [{'family': fid, 'name': seat.templates[fid].name if fid in seat.templates else str(fid)}
                      for fid in chase],
            'chase_limit': CHASE_LIMIT, 'chase_weight': __import__('shop').CHASE_WEIGHT}


def shop_plan_fit(session, template, top):
    """Which of the player's top plans a shop card fits (core or slot)."""
    import arena_builds
    rows = []
    for pid in top:
        for final in _finals_of(template):
            role = arena_builds.fits(pid, final)
            if role:
                rows.append({'plan': arena_builds.PLANS[pid]['name'], 'slot': '核心' if role == 'core' else role})
                break
    return rows


def keywords_view(session, seen=()):
    """Axis resonance and reaction catalogue for the player's board (arena_v3)."""
    import arena_keywords as kw
    seat = session.player
    cards = board_keywords(seat)
    counts = kw.axis_counts(cards)
    present = {k for card in cards for k in card}
    axes = []
    for axis in kw.AXIS_ORDER:
        spec = kw.AXES[axis]
        tier = kw.resonance_levels({axis: counts[axis]})[axis]
        axes.append({'id': axis, 'name': spec['name'], 'color': spec['color'], 'brief': spec['brief'],
                     'count': counts[axis], 'tier': tier, 'thresholds': list(kw.RESONANCE_THRESHOLDS),
                     'effects': list(kw.resonance_for(session.ruleset)[axis]),
                     'keywords': [{'id': k, 'name': kw.KEYWORDS[k]['name'], 'on_board': k in present}
                                  for k in kw.AXIS_KEYWORDS[axis]]})
    reactions = []
    for rid, spec in kw.REACTIONS.items():
        a, b = spec['keys']
        reactions.append({'id': rid, 'name': spec['name'], 'need': spec['need'], 'effect': spec['effect'],
                          'keys': [{'id': k, 'name': kw.KEYWORDS[k]['name'],
                                    'color': kw.AXES[kw.KEYWORDS[k]['axis']]['color'], 'on_board': k in present}
                                   for k in (a, b)],
                          'ready': a in present and b in present, 'seen': rid in set(seen)})
    return {'axes': axes, 'reactions': reactions,
            'note': '每只上场宝可梦对每条轴计 1 次（主副词条、升星词条、装备、开战所在地形）；2 / 4 / 6 档生效。'}


def mod_view(key):
    if is_keyword_pick(key):
        import arena_keywords
        return arena_keywords.option_view(arena_keywords.option_by_id(key))
    return arena_depth.mod_view(key)


def pending_mod_options(owned, seat=None, ruleset=None, seed=0):
    star = getattr(owned.piece, 'star', 1)
    taken = list(getattr(owned, 'skill_mods', None) or [])
    if star < 2 or len(taken) >= star - 1:
        return []
    next_star = len(taken) + 2
    ruleset = ruleset or _seat_ruleset(seat)
    if ruleset == 'arena_v4':
        # One route choice at 2★; the 3★ stage follows automatically (docs/83).
        import arena_keywords
        if taken:
            return []
        try:
            final = arena_keywords.route_final(owned.piece.species_id, getattr(owned.piece, 'branch_id', None))
        except KeyError:
            return []
        return [arena_keywords.route_view(r) for r in arena_keywords.routes_for(final)]
    if ruleset == 'arena_v3':
        import arena_keywords
        try:
            final = arena_keywords.route_final(owned.piece.species_id, getattr(owned.piece, 'branch_id', None))
        except KeyError:
            return []
        board = arena_keywords.axis_counts(board_keywords(seat)) if seat is not None else {}
        return [arena_keywords.option_view(o)
                for o in arena_keywords.star_options(final, next_star, board, seed=seed)]
    role = getattr(owned.piece, 'role_key', 'attack')
    return [arena_depth.mod_view(key) for key in arena_depth.mod_options(role, next_star)]


def valid_mod(owned, key, ruleset, position):
    """Save validation: is ``key`` a legal pick number ``position`` (0-based) for this piece?"""
    if ruleset == 'arena_v4':
        import arena_keywords
        if position != 0 or not is_keyword_pick(key) or getattr(owned.piece, 'star', 1) < 2:
            return False
        try:
            final = arena_keywords.route_final(owned.piece.species_id, getattr(owned.piece, 'branch_id', None))
        except KeyError:
            return False
        return key in {r['id'] for r in arena_keywords.routes_for(final)}
    if ruleset == 'arena_v3':
        import arena_keywords
        if not is_keyword_pick(key):
            return False
        try:
            final = arena_keywords.route_final(owned.piece.species_id, getattr(owned.piece, 'branch_id', None))
        except KeyError:
            return False
        star = position + 2
        return star <= getattr(owned.piece, 'star', 1) and key in arena_keywords.possible_options(final, star)
    role = getattr(owned.piece, 'role_key', 'attack')
    return (not is_keyword_pick(key) and position + 2 <= getattr(owned.piece, 'star', 1)
            and key in arena_depth.mod_options(role, position + 2))


def choose_mod(owned, key, seat=None, ruleset=None, seed=0):
    options = {row['id']: row for row in pending_mod_options(owned, seat, ruleset, seed)}
    if key not in options:
        raise ValueError('这只宝可梦当前不能选择该技能强化')
    owned.skill_mods = list(getattr(owned, 'skill_mods', None) or []) + [key]
    if is_keyword_pick(key):
        row = options[key]
        if row.get('three'):
            return f'{owned.piece.name}走上「{row["name"]}」（升到 3★ 时自动获得「{row["three"]["name"]}」）'
        return f'{owned.piece.name}获得升星词条「{row["name"]}」（{row["keyword_name"]}）'
    return f'{owned.piece.name}的本命技能获得「{arena_depth.MODS[key]["name"]}」'


def auto_mods(seat, prefer_first=True, seed=0):
    """Bots (and unattended players) take a role-appropriate default."""
    for owned in seat.all_pieces():
        while True:
            options = pending_mod_options(owned, seat, seed=seed)
            if not options:
                break
            if prefer_first:
                choice = options[0]['id']
            elif is_keyword_pick(options[0]['id']):
                choice = _bot_keyword(seat, owned, options)
            else:
                choice = _bot_mod(owned, options)
            choose_mod(owned, choice, seat, seed=seed)


def _bot_mod(owned, options):
    preference = ('spread', 'execute', 'fortify', 'retaliate', 'quicken', 'sanctify',
                  'amplify', 'quake', 'overflow', 'sustain')
    ids = [row['id'] for row in options]
    return min(ids, key=preference.index)


def _bot_keyword(seat, owned, options):
    """Bots build toward their strongest axis: pick the option feeding it (ties: slot order)."""
    import arena_keywords
    counts = arena_keywords.axis_counts(board_keywords(seat))
    mine = set(piece_keywords(owned))
    def score(index_row):
        index, row = index_row
        reaction = 2 if row['slot'] == 'inspiration' and row['id'].rsplit(':', 1)[-1] in arena_keywords.REACTIONS else 0
        link = 1 if row['keyword'] not in mine else 0
        return (counts.get(row['axis'], 0) + reaction + link, -index)
    return max(enumerate(options), key=score)[1]['id']


# ------------------------------------------------------------------ core unit
def set_core(seat, owned):
    for other in seat.all_pieces():
        if other is not owned and getattr(other, 'is_core', False):
            other.is_core = False
            _return_extra_item(seat, other)
    owned.is_core = not getattr(owned, 'is_core', False)
    if not owned.is_core:
        _return_extra_item(seat, owned)
        return f'取消{owned.piece.name}的核心标记'
    return f'{owned.piece.name}成为核心：第二装备位、羁绊计数 +1、生命攻击 +15%（敌方刺客优先针对）'


def _return_extra_item(seat, owned):
    if getattr(owned, 'extra_item', None) and not has(seat, 'dual_wield'):
        seat.inventory.finished.append(owned.extra_item)
        owned.extra_item = None


def bot_core(seat):
    board = list(seat.board)
    if not board:
        return
    if any(getattr(o, 'is_core', False) for o in board):
        return
    best = max(board, key=lambda o: (getattr(o.piece, 'role_key', '') == 'attack',
                                     o.piece.star, o.piece.tier, -o.piece.species_id))
    for owned in seat.all_pieces():
        owned.is_core = owned is best


# ------------------------------------------------------------------ fast track
def fast_track(session, seat):
    """Complete pairs of 1-2 cost families from the pool (deterministic order)."""
    if not has(seat, 'fast_track') or seat_state(seat)['fast_track'] >= FAST_TRACK_LIMIT:
        return []
    from arena_families import FAMILIES, RARE
    logs = []
    groups = {}
    for owned in seat.all_pieces():
        p = owned.piece
        fid = getattr(p, 'family_id', None)
        if fid is None or fid in RARE or p.star >= 3 or FAMILIES[fid][0] > 2 or p.branch_id is None:
            continue
        groups.setdefault((fid, p.star, p.branch_id), []).append(owned)
    for (fid, star, branch), group in sorted(groups.items()):
        need = 3 ** (star - 1)
        if len(group) != 2 or session.pool.remaining.get(fid, 0) < need:
            continue
        if len(seat.bench) >= getattr(seat, 'bench_capacity', 8):
            break
        from arena_families import make_piece
        from shop import OwnedPiece
        for _ in range(need):
            session.pool.take(fid)
        piece = make_piece(fid, star, branch)
        # Ledger parity with bought copies (sell value follows the usual rule).
        gift = OwnedPiece(piece, piece.tier * need)
        gift.sources = [fid] * need
        seat.bench.append(gift)
        seat_state(seat)['fast_track'] += 1
        logs.append(f'速成培育补入{piece.name}（本局 {seat_state(seat)["fast_track"]}/{FAST_TRACK_LIMIT}）')
        if seat_state(seat)['fast_track'] >= FAST_TRACK_LIMIT:
            break
    return logs


# ------------------------------------------------------------------ draft
def draft_options(session, round_no):
    """Eight unit+item bundles drawn from the shared pool."""
    from arena_families import FAMILIES, RARE, make_piece
    rng = rng_mod.derive(session.seed, round_no, 'draft')
    if round_no < 9:
        tiers = (1, 2)
    elif round_no < 14:
        tiers = (2, 3)
    else:
        tiers = (3, 4)
    candidates = sorted(fid for fid, (cost, _) in FAMILIES.items()
                        if cost in tiers and session.pool.remaining.get(fid, 0) > 0
                        and (fid not in RARE or round_no >= 14))
    finished = items.obtainable(RULESET)
    from arena_mech_items import TREASURES
    options = []
    picks = rng.sample(candidates, min(8, len(candidates)))
    for index, fid in enumerate(picks):
        if round_no < 9:
            reward = {'kind': 'component', 'key': rng.choice(items.COMPONENT_ORDER)}
        elif index % 2 == 0:
            reward = {'kind': 'item', 'key': rng.choice(TREASURES)}   # half the late draft offers a treasure
        else:
            reward = {'kind': 'item', 'key': rng.choice(finished)}
        piece = make_piece(fid)
        options.append({'index': index, 'family': fid, 'species': piece.species_id,
                        'name': piece.name, 'cost': FAMILIES[fid][0], 'reward': reward,
                        'taken_by': None})
    return options


def open_draft(session):
    round_no = session.round_no
    if round_no not in DRAFT_ROUNDS:
        session.arena_draft = None
        return
    alive = [seat for seat in session.seats if seat.alive]
    order = [seat.seat for seat in sorted(alive, key=lambda s: (s.hp, s.seat))]
    options = draft_options(session, round_no)
    for option in options:
        session.pool.take(option['family'])
    session.arena_draft = {'round': round_no, 'options': options, 'order': order,
                           'status': 'pending'}
    _bots_pick(session, until_player=True)


def _bots_pick(session, until_player):
    draft = session.arena_draft
    for seat_no in draft['order']:
        if any(o['taken_by'] == seat_no for o in draft['options']):
            continue
        if seat_no == session.player.seat:
            if until_player:
                return
            continue
        seat = session.seats[seat_no]
        option = _bot_draft_choice(seat, [o for o in draft['options'] if o['taken_by'] is None])
        if option is not None:
            _grant_draft(session, seat, option)


def _bot_draft_choice(seat, options):
    if not options:
        return None
    from data import pokedex
    types = {t for owned in seat.board for t in owned.piece.types}

    def score(option):
        species_types = set(pokedex().species_record(option['species'])['types'])
        return (len(species_types & types), option['cost'], -option['index'])
    return max(options, key=score)


def _grant_draft(session, seat, option):
    from arena_families import make_piece
    from shop import OwnedPiece
    option['taken_by'] = seat.seat
    piece = make_piece(option['family'])
    owned = OwnedPiece(piece, option['cost'])
    capacity = getattr(seat, 'bench_capacity', 8)
    if len(seat.bench) < capacity:
        seat.bench.append(owned)
        if session.player is seat:
            session.ensure_unit_ids()
            seat_state(seat)['draft_uid'] = owned.uid
        unit_note = piece.name
    else:
        session.pool.put(option['family'])
        seat.gold += option['cost']
        unit_note = f'{piece.name}（备战席已满，折算 {option["cost"]} 金）'
    reward = option['reward']
    if reward['kind'] == 'component':
        seat.inventory.add_component(reward['key'])
        reward_name = items.COMPONENT_NAMES[reward['key']]
    else:
        seat.inventory.finished.append(reward['key'])
        reward_name = items.FINISHED[reward['key']]['name']
    return f'选秀获得 {unit_note} + {reward_name}'


def claim_draft(session, index):
    draft = getattr(session, 'arena_draft', None)
    if not draft or draft['status'] != 'pending' or draft['round'] != session.round_no:
        raise ValueError('当前没有进行中的选秀')
    option = next((o for o in draft['options'] if o['index'] == index), None)
    if option is None or option['taken_by'] is not None:
        raise ValueError('这个选秀选项已经被选走')
    message = _grant_draft(session, session.player, option)
    finish_draft(session)
    return message


def finish_draft(session):
    draft = getattr(session, 'arena_draft', None)
    if not draft or draft['status'] != 'pending':
        return None
    message = None
    if session.player.alive and not any(o['taken_by'] == session.player.seat
                                        for o in draft['options']):
        remaining = [o for o in draft['options'] if o['taken_by'] is None]
        if remaining:
            message = _grant_draft(session, session.player, remaining[0])
    _bots_pick(session, until_player=False)
    for option in draft['options']:
        if option['taken_by'] is None:
            session.pool.put(option['family'])
            option['taken_by'] = -1
    draft['status'] = 'done'
    _trim_bot_benches(session)
    return message


def player_draft_pending(session):
    draft = getattr(session, 'arena_draft', None)
    return bool(draft and draft['status'] == 'pending' and draft['round'] == session.round_no
                and session.player.alive)


# ------------------------------------------------------------------ round hooks
def on_augment_claimed(session, seat, key):
    if key in ('treasure_hunter', 'dual_wield'):
        order = items.COMPONENT_ORDER
        base = (session.seed + seat.seat * 7 + session.round_no) % len(order)
        for offset in (0, 3):
            seat.inventory.add_component(order[(base + offset) % len(order)])


def begin_round(session):
    """Called after the generic arena begin_round for arena_v2 sessions."""
    for seat in session.seats:
        if not seat.alive:
            continue
        state = seat_state(seat)
        state['sims'] = 0
        state['targeted'] = 0
        state['draft_uid'] = None
        state['free_refreshes'] = 2 if has(seat, 'free_roll') else 0
        if seat.streak <= -LOSS_RELIEF_STREAK:
            state['free_refreshes'] += 1
        if seat is not session.player:
            fast_track(session, seat)
            session_combine_bot(session, seat)
            auto_mods(seat, prefer_first=False, seed=session.seed)
            bot_core(seat)
            _bot_items(seat)
    if session.player.alive:
        for line in fast_track(session, session.player):
            session._say(line)
        if any(True for _ in session.player.bench):
            logs = session.combine_player()
            for line in logs:
                session._say(line)
    open_draft(session)
    _trim_bot_benches(session)


def _trim_bot_benches(session):
    """Population-reducing augments and gifts must never leave a bot over capacity."""
    for seat in session.bots:
        if seat.alive and len(seat.bench) > getattr(seat, 'bench_capacity', 8):
            seat._sell_pass(session.round_no, rng_mod.derive(session.seed, session.round_no,
                                                             'bots', 9000 + seat.seat))


def session_combine_bot(session, seat):
    from shop import try_combine
    try_combine(seat.board, seat.bench, session.pool, session.templates, seat.inventory)


def _bot_items(seat):
    """Bots fill second slots (core / dual wield) from spare finished items."""
    for owned in seat.board:
        if (item_slots(owned, seat) < 2 or owned.item is None
                or getattr(owned, 'extra_item', None)):
            continue
        spare = [key for key in seat.inventory.finished if key not in ('lucky_egg', 'evo_stone')]
        if spare:
            owned.extra_item = spare[0]
            seat.inventory.finished.remove(spare[0])


def pve_treasure(session, seat):
    """Winning a wild round from round 10 on grants one treasure (deterministic)."""
    if session.round_no < 10:
        return None
    from arena_mech_items import TREASURES
    key = TREASURES[(session.seed + session.round_no * 3 + seat.seat) % len(TREASURES)]
    seat.inventory.finished.append(key)
    return key


def pve_bonus(session, seat):
    if has(seat, 'treasure_hunter'):
        order = items.COMPONENT_ORDER
        seat.inventory.add_component(order[(session.seed + session.round_no + seat.seat) % len(order)])
        return True
    return False


def owned_view_extras(owned, seat):
    extras = {}
    ruleset = _seat_ruleset(seat)
    if ruleset in ('arena_v3', 'arena_v4'):
        extras['keywords'] = piece_keyword_view(
            owned.piece, effective_picks(owned.piece, getattr(owned, 'skill_mods', None) or (), ruleset), ruleset)
        extras['routes'] = ruleset == 'arena_v4'
        extras['build_card'] = build_card_view(owned.piece)
        if ruleset == 'arena_v4':
            extras['engines'] = engine_tags(owned.piece)
        extras['family_id'] = getattr(owned.piece, 'family_id', None)
        extras['chased'] = extras['family_id'] in chase_of(seat)
    return {**extras, 'skill_mods': [mod_view(k) for k in (getattr(owned, 'skill_mods', None) or [])],
            'mod_options': pending_mod_options(owned, seat),
            'is_core': bool(getattr(owned, 'is_core', False)),
            'extra_item': getattr(owned, 'extra_item', None),
            'extra_item_name': (items.FINISHED[owned.extra_item]['name']
                                if getattr(owned, 'extra_item', None) else None),
            'item_slots': item_slots(owned, seat)}


def copy_state(seat):
    return copy.deepcopy(seat_state(seat))
