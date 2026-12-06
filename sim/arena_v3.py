"""arena_v3 battle layer: keyword marks, star-up keyword picks, reactions, axes.

arena_v3 = arena_v2 depth rules + this module (docs/76, docs/77).  Every entry
point is reached only when ``battle.keywords`` is true, so arena_v1 / arena_v2
battles never execute a line of it.

* Marks: 灼烧 / 剧毒 / 感电 / 寒霜 are stack resources on a unit, separate from
  the single major-status slot.  Burn and toxin coexist (that is what makes
  爆燃 possible).  Shock and frost are progress bars toward paralysis /
  freeze, which still go through status.apply_debuff (immunity + DR window).
* Bridges: every successful major burn / poison from any existing source
  (moves, items, traits, bonds) also adds marks; native skills of fire /
  poison / electric / ice type seed their element's marks (1★ 初阶 forms do
  not); flame / toxic orbs and static gloves add marks on every proc.
* Picks: the piece's ``skill_mods`` hold arena_keywords option ids; each maps
  to an ``impl`` key handled here.
* Reactions are universal rules: any source on either team can complete one.
* Axis resonance replaces item-only resonance counts (arena_item_synergy reads
  ``axis_tiers``); tier 6 and the suppression axis are implemented here.
* Terrain cells grant keywords (余烬→灼烧, 泥沼→寒霜, 荆棘→反击, 高地→破绽,
  能量泉→充能, 圣域→治疗).

All effects are deterministic: no RNG draws.
"""
from data import ENERGY_MAX
import arena_keywords as kw

EPS = 1e-9
ALLY_EFFECT_RANGE = 2
ADJ_RANGE = 1
MARKS = ('burn', 'toxin', 'shock', 'frost')
MARK_IMMUNE = {'burn': ('FIRE',), 'toxin': ('POISON', 'STEEL'), 'shock': ('ELECTRIC',), 'frost': ('ICE',)}
MARK_CAP = {'burn': 6, 'toxin': 8, 'shock': 3, 'frost': 4}
MARK_DURATION = 4.
BURN_DOT = .005        # share of max HP per stack per second
TOXIN_DOT = .003
TOXIN_RAMP = .10       # +10% per second of continuous poison
BURN_WEAKEN = .10      # a unit with >=3 burn deals 10% less damage
FROST_SLOW = .05
ELEMENT_MARK = {'FIRE': 'burn', 'POISON': 'toxin', 'ELECTRIC': 'shock', 'ICE': 'frost'}
BRIDGE = {'burn': 'burn', 'poison': 'toxin'}
BRIDGE_STACKS = 2
TERRAIN_KEYWORD = {'embers': 'burn', 'swamp': 'frost', 'brambles': 'retaliate', 'highland': 'exposed',
                   'mana_spring': 'charge', 'sanctum': 'heal'}
# Rule modifiers that act inside other settlements; the ledger lists them as 常驻.
PASSIVE_IMPLS = frozenset({'shield.deepen', 'toxin.deepen', 'frost.deepen', 'daunt.deepen', 'last_stand.deepen',
                           'burn.keystone', 'shock.keystone', 'frost.keystone', 'toxin.keystone'})
LEDGER_SOURCES = {'keyword': '升星词条', 'mark': '词条层数', 'reaction': '反应', 'axis': '流派'}
MARK_NAMES = {k: kw.KEYWORDS[k]['name'] for k in MARKS}


# ===================================================================== setup
def unit_init(unit):
    unit.kw_on = True
    unit.kw_impls = {}          # impl -> option name
    unit.kw_keys = set()
    unit.kw_marks = dict.fromkeys(MARKS, 0)
    unit.kw_last = dict.fromkeys(MARKS, -99.)
    unit.kw_first = dict.fromkeys(MARKS, None)
    unit.kw_src = dict.fromkeys(MARKS, None)
    unit.kw_ramp = 0.
    unit.kw_slow = FROST_SLOW
    unit.kw_cd = {}
    unit.kw_count = {}
    unit.kw_daunt = 0.
    unit.kw_daunt_until = 0.
    unit.kw_next_cast_bonus = 0.
    unit.kw_charge_stacks = 0
    unit.kw_revenge = 0
    unit.kw_focus = (None, 0)
    unit.kw_grateful_until = 0.
    unit.kw_stand_until = 0.
    unit.kw_stand_used = False
    unit.kw_flame_used = False
    unit.kw_survive_used = False
    unit.kw_prev_shield = 0
    unit.kw_resonance = False
    unit.kw_link_cd = {}
    unit.kw_first_cast = True
    unit.kw_shield_mult = 1.
    unit.kw_guard_heals = 0
    unit.kw_terrain = None
    unit.kw_offense_haste = False
    unit.kw_sig = None
    unit.kw_sig_key = None
    unit.kw_sig_uses = 0
    unit.kw_sig_cd = {}
    unit.kw_sig_next = 0.
    unit.kw_sig_low = False
    unit.kw_sig_seen_low = set()
    unit.kw_sig_scale_used = False
    unit.kw_reflect = None
    unit.kw_beacon = None
    unit.kw_echo_next = 0.
    unit.kw_ramp_target = None
    unit.kw_ramp_stacks = 0
    unit.kw_kill_stacks = 0


def _rare(piece):
    import arena_families
    return getattr(piece, 'family_id', None) in arena_families.RARE


def _final_of(piece):
    try:
        return kw.route_final(piece.species_id, getattr(piece, 'branch_id', None))
    except KeyError:
        return None


def prepare(battle):
    """Stamp keyword data on units and team axis tiers (before resonance instances)."""
    battle.kw_axes = {0: {}, 1: {}}
    battle.kw_tiers = {0: {}, 1: {}}
    battle.kw_next_dot = 1.
    battle.kw_reaction_ready = {}
    battle.kw_highland_hits = set()
    terrain = battle.arena_terrain or 'plain'
    for unit in battle.units:
        unit_init(unit)
        piece = unit.piece
        final = _final_of(piece)
        picks = []
        if getattr(battle, 'ruleset', None) == 'arena_v4' and final is not None:
            # arena_v4 stores one route id; add its 3★ stage and any trait it grants (docs/83).
            stored = list(getattr(piece, 'skill_mods', ()) or ())
            piece.skill_mods = tuple(kw.route_picks(final, stored, getattr(piece, 'star', 1)))
            trait = kw.route_trait(final, stored)
            if trait and getattr(piece, 'star', 1) >= 3:   # the grant comes with the 3★ stage
                piece.v4_trait = trait
        for key in getattr(piece, 'skill_mods', ()) or ():
            if isinstance(key, str) and ':' in key:
                option = kw.option_by_id(key)
                picks.append(option)
                unit.kw_impls[option['impl']] = option['name']
                if option.get('source') == 'reaction':
                    link = option['keyword'] + '.link'
                    unit.kw_impls.setdefault(link, option['name'])
                    if option['keyword'] in ('burn', 'toxin', 'frost'):
                        unit.kw_link_cd[option['keyword']] = 3.
        if final is not None:
            unit.kw_keys.update(kw.card_keywords(final, picks))
            if _rare(piece):
                # Legendaries never cultivate: they carry their main-axis keystone innately.
                impl = kw.FAMILY_AXES[final][0] + '.keystone'
                unit.kw_impls.setdefault(impl, kw.TEMPLATES[kw.FAMILY_AXES[final][0]]['keystone']['name'])
        for item in (getattr(unit, 'item_key', None), getattr(unit, 'extra_item_key', None)):
            if item:
                base = item[:-5] if item.endswith('_plus') else item
                unit.kw_keys.update(k for k, _ in kw.ITEM_KEYWORDS.get(base, ()))
        if battle.ruleset == 'arena_v4' and getattr(unit, 'technique', None):
            import arena_engines
            word = arena_engines.TECHNIQUE_KEYWORDS.get(unit.technique)
            if word:
                unit.kw_keys.add(word)       # teaching machines carry a keyword (docs/84 §10)
        if terrain in TERRAIN_KEYWORD and unit.pos in battle.terrain_cells.get(unit.team, ()):
            unit.kw_terrain = terrain
            unit.kw_keys.add(TERRAIN_KEYWORD[terrain])
        if 'shield.deepen' in unit.kw_impls:
            unit.kw_shield_mult = 1. + _tp('shield.deepen', 'ratio')
    for team in (0, 1):
        members = [u for u in battle.units if u.team == team]
        counts = kw.axis_counts(u.kw_keys for u in members)
        battle.kw_axes[team] = counts
        battle.kw_tiers[team] = kw.resonance_levels(counts)
        ramp = _tp('toxin.deepen', 'ramp') if any('toxin.deepen' in u.kw_impls for u in members) else 0.
        slow = _tp('frost.deepen', 'slow') if any('frost.deepen' in u.kw_impls for u in members) else FROST_SLOW
        for enemy in battle.units:
            if enemy.team != team:
                enemy.kw_ramp, enemy.kw_slow = ramp, slow
    for unit in battle.units:
        for impl in (PASSIVE_IMPLS & set(unit.kw_impls)) | {i for i in unit.kw_impls if i.startswith('insp:')}:
            battle.fx.ledger.add(unit.team, 'keyword', impl, passive=1)
    for trigger, handler in (('tick', _on_tick), ('battle_start', _on_start),
                             ('basic_settled', _on_basic), ('direct_hit', _on_direct_hit),
                             ('native_primary', _on_primary), ('native_cast', _on_cast),
                             ('native_heal', _on_heal), ('native_energy', _on_energy),
                             ('knockback', _on_knockback), ('debuff', _on_debuff),
                             ('death', _on_death)):
        battle.fx.subscribe(trigger, handler)
    import arena_signatures
    battle.kw_hunt = {0: None, 1: None}
    for unit in battle.units:
        final = _final_of(unit.piece)
        spec = arena_signatures.signature(final) if final is not None else None
        if spec is None or getattr(unit.piece, 'kw_sig_off', False):
            continue
        unit.kw_sig, unit.kw_sig_key = spec, f'sig:{final}'
        unit.kw_impls[unit.kw_sig_key] = spec['name']
        unit.kw_sig_next = spec['n'] or 0.
        if spec['on'] in ('passive', 'guardian'):
            battle.fx.ledger.add(unit.team, 'keyword', unit.kw_sig_key, passive=1)
    if battle.ruleset == 'arena_v4':
        import arena_engines
        arena_engines.prepare(battle)
    for trigger, handler in (('battle_start', _sig_start), ('native_cast', _sig_cast),
                             ('native_primary', _sig_primary), ('native_heal', _sig_heal),
                             ('native_energy', _sig_energy), ('basic_settled', _sig_basic),
                             ('direct_hit', _sig_direct_hit), ('death', _sig_death),
                             ('knockback', _sig_knock), ('tick', _sig_tick)):
        battle.fx.subscribe(trigger, handler)


def axis_tiers(battle, team):
    """{axis: tier} used by arena_item_synergy in place of item tag tiers."""
    return {axis: tier for axis, tier in battle.kw_tiers[team].items() if tier}


def axis_holders(battle, team, axis):
    return [u for u in battle.units if u.team == team
            and any(kw.KEYWORDS[k]['axis'] == axis for k in getattr(u, 'kw_keys', ()))]


def tier(battle, team, axis):
    return battle.kw_tiers.get(team, {}).get(axis, 0)


# ===================================================================== helpers
def _d():
    import arena_depth
    return arena_depth


def _tp(impl, key):
    """Read a declared gameplay parameter from ``arena_keywords.TEMPLATES``."""
    word, kind = impl.split('.', 1)
    return kw.TEMPLATES[word][kind]['params'][key]


def _sp(impl, key):
    """Read a declared gameplay parameter from ``arena_keywords.SIGNATURE_SPECS``."""
    return kw.SIGNATURE_SPECS[impl]['params'][key]


def _spread_copy_stacks():
    """Stacks copied by ``spread.keystone`` (洪流)."""
    return max(0, int(_tp('spread.keystone', 'stacks')))


def has(unit, impl):
    return unit is not None and impl in getattr(unit, 'kw_impls', ())


def team_has(battle, team, impl):
    return any(u.team == team and u.alive and impl in getattr(u, 'kw_impls', ()) for u in battle.units)


def _dist(a, b):
    return abs(a.pos[0] - b.pos[0]) + abs(a.pos[1] - b.pos[1])


def _ready(unit, key, t, cooldown):
    if unit.kw_cd.get(key, -1.) > t + EPS:
        return False
    unit.kw_cd[key] = t + cooldown
    return True


def _count(unit, key, every):
    n = unit.kw_count.get(key, 0) + 1
    unit.kw_count[key] = n
    return n % every == 0


def _book(battle, source, target, impl, t, kind, value, origin='keyword', label=None):
    _d()._event(battle, source, target if target is not None else source, impl, t, origin,
                label or (source.kw_impls.get(impl) if origin == 'keyword' else impl), kind, value,
                team=source.team)


def _indirect(battle, source, target, amount, t):
    return _d()._indirect_damage(battle, source, target, amount, t)


def _enemies(battle, unit):
    return [e for e in battle.units if e.alive and e.team != unit.team]


def _allies(battle, unit, others=True):
    return [m for m in battle.units if m.alive and m.team == unit.team and (m is not unit or not others)]


def _near(battle, unit, anchor, radius, enemies=True, limit=None, exclude=()):
    pool = _enemies(battle, unit) if enemies else _allies(battle, unit)
    rows = sorted((v for v in pool if v is not anchor and v not in exclude and _dist(v, anchor) <= radius),
                  key=lambda v: (_dist(v, anchor), v.local_idx))
    return rows[:limit] if limit is not None else rows


def controlled(target, t):
    import status
    st = getattr(target, '_st', None)
    return (getattr(target, 'root_until', 0.) > t + EPS or status.stunned(target, t)
            or (st is not None and st.debuff in ('freeze', 'sleep', 'para'))
            or getattr(target, 'taunt_until', 0.) > t + EPS)


def vulnerable(target, t):
    return getattr(target, 'vulnerable_until', 0.) > t + EPS


def _vulnerate(battle, source, target, fraction, duration, t):
    if tier(battle, source.team, 'suppression') >= 1:
        duration += 1.
    current = target.vulnerable_fraction if vulnerable(target, t) else 0.
    target.vulnerable_fraction = max(current, fraction)
    target.vulnerable_until = max(target.vulnerable_until, t + duration)
    target.vulnerability_source = source.idx
    battle._emit_state(target, t)


def _daunt(battle, source, target, fraction, duration, t):
    if team_has(battle, source.team, 'daunt.deepen'):
        duration += _tp('daunt.deepen', 'duration')
    if tier(battle, source.team, 'suppression') >= 1:
        duration += 1.
    if target.kw_daunt_until > t + EPS and target.kw_daunt >= fraction:
        target.kw_daunt_until = max(target.kw_daunt_until, t + duration)
        return
    target.kw_daunt, target.kw_daunt_until = fraction, t + duration


def _root(battle, source, target, duration, t):
    until = max(getattr(target, 'root_until', 0.), t + duration)
    target.root_until, target.root_source = until, source.idx
    battle._emit_state(target, t)


def _energy(unit, amount):
    gained = max(0, min(int(amount), ENERGY_MAX - unit.energy))
    unit.energy += gained
    return gained


def _heal(battle, healer, patient, amount, t):
    return battle._heal(patient, int(amount), t, source=healer)


def _shield(battle, source, patient, amount, t, key):
    return _d()._shield(battle, source, patient, amount, t, key)


def _stun(battle, target, duration, t):
    st = getattr(target, '_st', None)
    if st is None or t + EPS < st.ctrl_until:
        return False
    st.stun_until = max(st.stun_until, t + duration)
    st.flinch_until = max(st.flinch_until, t + duration)
    battle.events.append((t, 'status', target.idx, 'flinch', 'apply', 0))
    return True


def _spikes_at(battle, cell, team):
    import arena_fields
    return any(cell in field['cells'] and field['team'] == team for field in arena_fields._fields(battle))


# ===================================================================== marks
def mark_cap(battle, team, key):
    cap = MARK_CAP[key]
    if key == 'burn' and team_has(battle, team, 'burn.keystone'):
        cap = _tp('burn.keystone', 'cap')
    if tier(battle, team, 'affliction') >= 3:
        cap += 2
    return cap


def shock_threshold(battle, team):
    return _tp('shock.keystone', 'threshold') if team_has(battle, team, 'shock.keystone') else MARK_CAP['shock']


def add_marks(battle, source, target, key, n, t, origin='mark'):
    """Add ``n`` stacks of ``key`` from ``source`` to ``target``. Returns stacks added."""
    import status
    if source is None or not target.alive or target.team == source.team or n <= 0:
        return 0
    if set(MARK_IMMUNE[key]) & set(target.piece.types):
        return 0
    if has(source, key + '.deepen'):
        n += _tp(key + '.deepen', 'stacks')
        battle.fx.ledger.add(source.team, 'keyword', key + '.deepen', triggers=1)
    if battle.ruleset == 'arena_v4':
        import arena_engines
        n += arena_engines.extra_marks(battle, source, key, t)
    cap = mark_cap(battle, source.team, key)
    before = target.kw_marks[key]
    if before <= 0:
        target.kw_first[key] = t
    target.kw_marks[key] = min(cap, before + n)
    target.kw_last[key] = t
    target.kw_src[key] = source.idx
    added = target.kw_marks[key] - before
    if added <= 0 and before < cap:
        return 0
    if added and tier(battle, source.team, 'affliction') >= 1 and _on_axis(source.kw_keys, 'affliction') \
            and _ready(source, 'aff2', t, 2.):
        gained = _energy(source, 8)
        if gained:
            battle.fx.ledger.add(source.team, 'axis', 'axis_affliction_2', energy=gained)
    if added:
        battle.events.append((t, 'effect', source.idx, target.idx, 'mark_' + key,
                              {'source': 'mark', 'team': source.team, 'kind': 'debuff',
                               'label': f'{MARK_NAMES[key]}×{target.kw_marks[key]}',
                               'value': 0, 'stacks': target.kw_marks[key], 'mark': key}))
        battle.fx.ledger.add(source.team, 'mark', key, triggers=1)
    if key == 'shock' and target.kw_marks['shock'] >= shock_threshold(battle, source.team):
        target.kw_marks['shock'] = 0
        if target.energy >= kw.REACTIONS['overload']['params']['min_energy']:
            _reaction(battle, source, target, 'overload', t)
        if status.apply_debuff(battle, target, 'para', t, source=source):
            battle.fx.ledger.add(source.team, 'mark', 'shock_para', triggers=1)
            if team_has(battle, source.team, 'shock.keystone'):
                battle.fx.ledger.add(source.team, 'keyword', 'shock.keystone', triggers=1)
                for nxt in _near(battle, source, target, 2, limit=int(_tp('shock.keystone', 'chain'))):
                    add_marks(battle, source, nxt, 'shock', 1, t)
    if key == 'frost' and target.kw_marks['frost'] >= MARK_CAP['frost']:
        target.kw_marks['frost'] = 0
        if status.apply_debuff(battle, target, 'freeze', t, source=source):
            battle.fx.ledger.add(source.team, 'mark', 'frost_freeze', triggers=1)
            if team_has(battle, source.team, 'frost.keystone'):
                st = target._st
                freeze_dur = _tp('frost.keystone', 'freeze')
                st.stun_until = max(st.stun_until, t + freeze_dur)
                st.expire = max(st.expire, t + freeze_dur)
                target.kw_marks['frost'] = _tp('frost.keystone', 'refill')
                battle.fx.ledger.add(source.team, 'keyword', 'frost.keystone', triggers=1)
    if key == 'burn' and team_has(battle, source.team, 'burn.keystone') and target.kw_marks['burn'] >= cap:
        _ignite(battle, source, target, t, 'burn.keystone', seconds=_tp('burn.keystone', 'seconds'))
    if key == 'toxin' and team_has(battle, source.team, 'toxin.keystone') \
            and target.kw_marks['toxin'] >= _tp('toxin.keystone', 'detonate'):
        stacks = target.kw_marks['toxin']
        target.kw_marks['toxin'] = 0
        owner = next(u for u in battle.units if u.team == source.team and 'toxin.keystone' in u.kw_impls)
        dealt = _indirect(battle, source, target, target.max_hp * _tp('toxin.keystone', 'per_stack') * stacks, t)
        if dealt:
            _book(battle, owner, target, 'toxin.keystone', t, 'damage', dealt)
    if target.alive and target.kw_marks['burn'] >= 3 and target.kw_marks['toxin'] >= 3:
        _reaction(battle, source, target, 'blaze_toxin', t)
    if target.alive and target.kw_marks['burn'] > 0 and target.kw_marks['frost'] > 0:
        _reaction(battle, source, target, 'steam', t)
    return added


def _ignite(battle, source, target, t, impl, seconds=3):
    """Settle remaining burn stacks x ``seconds`` of burn damage at once, then clear."""
    stacks = target.kw_marks['burn']
    if stacks <= 0:
        return 0
    target.kw_marks['burn'] = 0
    dealt = _indirect(battle, source, target, target.max_hp * BURN_DOT * stacks * seconds, t)
    owner = next((u for u in battle.units if u.team == source.team and impl in u.kw_impls), source)
    if dealt:
        _book(battle, owner, target, impl, t, 'damage', dealt)
    return dealt


def _reaction_bonus(battle, team, rid):
    mult = 1.
    if tier(battle, team, 'affliction') >= 3:
        mult *= 1.25
    if team_has(battle, team, 'insp:' + rid):
        mult *= 1.5
        battle.fx.ledger.add(team, 'keyword', 'insp:' + rid, triggers=1)
    return mult


def _reaction(battle, source, target, rid, t):
    key = (rid, target.idx)
    if battle.kw_reaction_ready.get(key, -1.) > t + EPS:
        return 0
    battle.kw_reaction_ready[key] = t + kw.REACTION_COOLDOWN
    spec = kw.REACTIONS[rid]
    params = spec['params']
    mult = _reaction_bonus(battle, source.team, rid)
    value, kind = 0, 'damage'
    if rid == 'blaze_toxin':
        total = target.kw_marks['burn'] + target.kw_marks['toxin']
        target.kw_marks['burn'] = target.kw_marks['toxin'] = 0
        amount = target.max_hp * params['per_stack'] * total * mult
        victims = [target] + [v for v in battle.units if v.alive and v.team == target.team
                              and v is not target and _dist(v, target) == 1]
        value = sum(_indirect(battle, source, v, amount, t) for v in victims)
    elif rid == 'steam':
        n = min(target.kw_marks['burn'], target.kw_marks['frost'])
        target.kw_marks['burn'] -= n
        target.kw_marks['frost'] -= n
        value = _indirect(battle, source, target, target.max_hp * params['per_stack'] * n * mult, t)
        _vulnerate(battle, source, target, params['exposed'], 3., t)
    elif rid == 'shatter':
        import status
        value = _indirect(battle, source, target, target.max_hp * params['damage'] * mult, t)
        status.cleanse(battle, target, t, kinds={'freeze'})
    elif rid == 'overload':
        taken = min(target.energy, int(params['energy'] * mult))
        target.energy -= taken
        value, kind = _energy(source, taken // 2), 'energy'
        battle._emit_state(target, t)
    elif rid == 'spike_trap':
        _root(battle, source, target, params['root'], t)
        value = _indirect(battle, source, target, target.max_hp * .05 * mult, t)
    elif rid == 'shield_bash':
        value = _indirect(battle, target, source, params['reflect'] * mult * getattr(battle, '_kw_absorbed', 0), t)
        source, target = target, source
    elif rid == 'resonance':
        kind = 'buff'
    elif rid == 'venom_flurry':
        kind = 'debuff'
    else:
        kind = 'buff'
    battle.events.append((t, 'effect', source.idx, target.idx, 'reaction_' + rid,
                          {'source': 'reaction', 'team': source.team, 'kind': kind,
                           'label': spec['name'], 'value': int(value), 'reaction': rid,
                           'camera': 'focus'}))
    battle.fx.ledger.add(source.team, 'reaction', rid, triggers=1,
                         **({kind: value} if kind in ('damage', 'energy') else {}))
    return value


# ===================================================================== tick
def _on_tick(battle, t, **_):
    if t + EPS < battle.kw_next_dot:
        return
    battle.kw_next_dot += 1.
    for unit in battle.units:
        if not unit.alive or not getattr(unit, 'kw_on', False):
            continue
        for key in MARKS:
            if unit.kw_marks[key] > 0 and t - unit.kw_last[key] > MARK_DURATION + EPS:
                unit.kw_marks[key] = 0
                unit.kw_first[key] = None
        for key, rate in (('burn', BURN_DOT), ('toxin', TOXIN_DOT)):
            stacks = unit.kw_marks[key]
            if stacks <= 0 or not unit.alive:
                continue
            src_idx = unit.kw_src[key]
            source = battle.units[src_idx] if src_idx is not None else None
            if source is None:
                continue
            mult = 1.
            if key == 'toxin':
                mult += TOXIN_RAMP * (1. + unit.kw_ramp) * (t - (unit.kw_first['toxin'] or t))
            dealt = _indirect(battle, source, unit, max(1, unit.max_hp * rate * stacks * mult), t)
            if dealt:
                battle.fx.ledger.add(source.team, 'mark', key, damage=dealt)
        _terrain_tick(battle, unit, t)


def _terrain_tick(battle, unit, t):
    if unit.kw_terrain == 'swamp' and int(round(t)) % 2 == 0:
        enemy = next((e for e in _enemies(battle, unit)), None)
        if enemy is not None and add_marks(battle, enemy, unit, 'frost', 1, t):
            battle.fx.ledger.add(enemy.team, 'terrain', 'swamp_frost', triggers=1)


# ===================================================================== start / death
def _on_start(battle, t, **_):
    for unit in [u for u in battle.units if u.alive]:
        if has(unit, 'daunt.keystone'):
            daunt_targets = _tp('daunt.keystone', 'targets')
            daunt_bonus = _tp('daunt.keystone', 'bonus')
            daunt_dur = _tp('daunt.keystone', 'duration')
            enemies = (_enemies(battle, unit) if daunt_targets == 'all'
                       else _near(battle, unit, unit, 99, limit=int(daunt_targets)))
            for enemy in enemies:
                _daunt(battle, unit, enemy, daunt_bonus, daunt_dur, t)
            _book(battle, unit, unit, 'daunt.keystone', t, 'debuff', len(enemies))
        if has(unit, 'field.keystone') or (tier(battle, unit.team, 'position') >= 3
                                            and unit is _first_member(battle, unit.team)):
            front = _enemy_front(battle, unit)
            if front is not None:
                import arena_fields
                is_ks = has(unit, 'field.keystone')
                cells = _tp('field.keystone', 'cells') if is_ks else 3
                dur = _tp('field.keystone', 'duration') if is_ks else 6.
                if arena_fields.place_rocks(battle, unit, front, t, max_cells=cells, duration=dur):
                    _book(battle, unit, front, 'field.keystone' if is_ks else 'axis_position_6',
                          t, 'buff', cells, origin='keyword' if is_ks else 'axis',
                          label=None if is_ks else '阵地·6')
        if has(unit, 'sig_static_field'):
            targets = sorted(_enemies(battle, unit), key=lambda e: (_dist(e, unit), e.local_idx))[:int(_sp('sig_static_field', 'targets'))]
            stacks = _sp('sig_static_field', 'stacks')
            added = sum(add_marks(battle, unit, e, 'shock', stacks, t) for e in targets)
            if added:
                _book(battle, unit, targets[0], 'sig_static_field', t, 'debuff', added)
        if has(unit, 'sig_ride_wind'):
            enemies = _enemies(battle, unit)
            if enemies:
                # docs/79: no leap (Charizard is ranged; jumping in lost 10pp); burn the two nearest.
                targets = sorted(enemies, key=lambda e: (_dist(unit, e), e.local_idx))[:int(_sp('sig_ride_wind', 'targets'))]
                _shield(battle, unit, unit, unit.max_hp * _sp('sig_ride_wind', 'shield'), t, 'kw_ride_wind')
                stacks = _sp('sig_ride_wind', 'stacks')
                added = sum(add_marks(battle, unit, e, 'burn', stacks, t) for e in targets)
                _book(battle, unit, targets[0], 'sig_ride_wind', t, 'debuff', added)
        unit.kw_prev_shield = unit.shield if unit.shield_until > t + EPS else 0
        if tier(battle, unit.team, 'offense') >= 1 and _on_axis(unit.kw_keys, 'offense'):
            unit.kw_offense_haste = True


def _first_member(battle, team):
    return next((u for u in battle.units if u.team == team and u.alive), None)


def _enemy_front(battle, unit):
    enemies = _enemies(battle, unit)
    if not enemies:
        return None
    d = _d()
    front = [e for e in enemies if d._local_row(battle, e) == 0] or enemies
    return min(front, key=lambda e: (abs(e.pos[0] - 2.5), e.local_idx))


def _on_death(battle, unit, killer, t, **_):
    """Affliction 4: a dying enemy's marks spread half to its nearest ally within 2."""
    if not getattr(unit, 'kw_on', False):
        return
    for team in (0, 1):
        if team == unit.team or tier(battle, team, 'affliction') < 2:
            continue
        stacks = {k: unit.kw_marks[k] // 2 for k in ('burn', 'toxin') if unit.kw_marks[k] >= 2}
        src_idx = next((unit.kw_src[k] for k in stacks if unit.kw_src[k] is not None), None)
        if not stacks or src_idx is None:
            continue
        source = battle.units[src_idx]
        near = sorted((v for v in battle.units if v.alive and v.team == unit.team and _dist(v, unit) <= 2),
                      key=lambda v: (_dist(v, unit), v.local_idx))[:1]
        for victim in near:
            spread = sum(add_marks(battle, source, victim, k, n, t) for k, n in stacks.items())
            if spread:
                battle.fx.ledger.add(team, 'axis', 'axis_affliction_4', triggers=1)


def prevent_death(battle, unit, t):
    """守护挺身 (signature) then 不屈: the first lethal hit leaves the unit alive."""
    if _sig_guardian(battle, unit, t):
        return True
    if has(unit, 'last_stand.link') and not unit.kw_survive_used:
        unit.kw_survive_used = True
        unit.hp = max(1, int(unit.max_hp * _tp('last_stand.link', 'survive')))
        _book(battle, unit, unit, 'last_stand.link', t, 'heal', unit.hp)
        battle._emit_state(unit, t)
        return True
    return False


# ===================================================================== basic attacks
def _on_basic(battle, unit, target, t, action_index, actual_hp, **_):
    if not getattr(unit, 'kw_on', False) or actual_hp <= 0 or not unit.alive:
        return
    d = _d()
    # Items as keyword producers (v3 marks ignore the major-status slot).
    if d.has_item(unit, 'flame_orb') and target.alive and _ready(unit, ('orb', target.idx), t, 2.):
        add_marks(battle, unit, target, 'burn', 1, t)
    if d.has_item(unit, 'toxic_orb') and target.alive and _ready(unit, ('torb', target.idx), t, 2.):
        add_marks(battle, unit, target, 'toxin', 1, t)
    if d.has_item(unit, 'static_glove') and target.alive and _count(unit, 'glove', 2):
        add_marks(battle, unit, target, 'shock', 1, t)
    if has(unit, 'shock.link') and target.alive and _count(unit, 'shock.link', _tp('shock.link', 'nth')):
        stacks = _tp('shock.link', 'stacks')
        if add_marks(battle, unit, target, 'shock', stacks, t):
            _book(battle, unit, target, 'shock.link', t, 'debuff', stacks)
    if has(unit, 'impact.link') and target.alive and _count(unit, 'impact.link', _tp('impact.link', 'nth')):
        _push(battle, unit, target, t, 'impact.link')
    has_clink, has_cdeep = has(unit, 'combo.link'), has(unit, 'combo.deepen')
    if (has_clink or has_cdeep) and target.alive:
        combo_n = _tp('combo.deepen', 'nth') if has_cdeep else _tp('combo.link', 'nth')
        if _count(unit, 'combo', combo_n):
            ratio = _tp('combo.link', 'ratio') if has_clink else _tp('combo.deepen', 'ratio')
            dealt = _indirect(battle, unit, target, actual_hp * ratio, t)
            if dealt:
                impl = 'combo.link' if has_clink else 'combo.deepen'
                _book(battle, unit, target, impl, t, 'damage', dealt)
                _extra_hit(battle, unit, target, t)
                if target.alive and target.kw_marks['toxin'] > 0 and _ready(unit, ('vf', target.idx), t, 1.5):
                    add_marks(battle, unit, target, 'toxin', 1, t)
                    battle.fx.ledger.add(unit.team, 'reaction', 'venom_flurry', triggers=1)


def _extra_hit(battle, unit, target, t):
    """乱舞 / 攻势 6: every second extra hit lays one mark of the unit's own element."""
    keystone = has(unit, 'combo.keystone')
    if not (keystone or tier(battle, unit.team, 'offense') >= 3):
        return
    every = max(1, int(round(1. / _tp('combo.keystone', 'coefficient')))) if keystone else 2
    if not _count(unit, 'extra_hit', every) or not target.alive:
        return
    mark = next((ELEMENT_MARK[e] for e in unit.piece.types if e in ELEMENT_MARK), None)
    done = False
    if mark is not None:
        done = bool(add_marks(battle, unit, target, mark, 1, t))
    elif _ready(unit, ('flinch', target.idx), t, 3.):
        import status
        done = status.apply_flinch(battle, target, t)
    if done:
        if keystone:
            _book(battle, unit, target, 'combo.keystone', t, 'debuff', 1)
        else:
            battle.fx.ledger.add(unit.team, 'axis', 'axis_offense_6', triggers=1)


def _push(battle, unit, target, t, impl):
    from arena_fields import move_unit
    destination = battle._knock_cell(target, unit.pos)
    if destination is None or not target.alive:
        import arena_engines
        arena_engines.collide(battle, unit, target, t)
        return False
    move_unit(battle, target, destination, t, source=unit, reason='knockback')
    battle.fx.emit('knockback', source=unit, target=target, origin=unit.pos, t=t,
                   cast_index=None, action_index=len(battle.events) - 1)
    _book(battle, unit, target, impl, t, 'move', 0)
    return True


# ===================================================================== direct hits
def _on_direct_hit(battle, source, target, actual_hp, t, action_index, move, basic, **_):
    if source is None or not getattr(source, 'kw_on', False) or not getattr(target, 'kw_on', False):
        return
    if source.team == target.team:
        return
    _attacker_side(battle, source, target, actual_hp, t, move, basic)
    _defender_side(battle, source, target, actual_hp, t, move)


def _attacker_side(battle, source, target, actual_hp, t, move, basic):
    if actual_hp <= 0:
        return
    tid = target.idx
    # focus counter (连段收束) and revenge consumption (复仇)
    last, n = source.kw_focus
    source.kw_focus = (tid, n + 1 if last == tid else 1)
    if source.kw_revenge:
        source.kw_revenge = 0
    for key in ('burn', 'toxin', 'frost'):
        impl = key + '.link'
        if has(source, impl) and target.alive:
            cd = source.kw_link_cd[key] if key in source.kw_link_cd else _tp(impl, 'every')
            if _ready(source, (impl, tid), t, cd):
                stacks = _tp(impl, 'stacks')
                if add_marks(battle, source, target, key, stacks, t):
                    _book(battle, source, target, impl, t, 'debuff', stacks)
    beacon = target.kw_beacon
    if beacon and beacon[0] == source.team and beacon[1] > t + EPS and target.alive \
            and _ready(source, ('beacon', tid), t, 1.):
        if add_marks(battle, source, target, 'shock', 1, t):
            battle.fx.ledger.add(source.team, 'keyword', beacon[2], triggers=1)
    if has(source, 'sig_adversity_fire') and source.hp <= source.max_hp * _sp('sig_adversity_fire', 'threshold') and target.alive:
        stacks = _sp('sig_adversity_fire', 'stacks')
        if add_marks(battle, source, target, 'burn', stacks, t):
            _book(battle, source, target, 'sig_adversity_fire', t, 'debuff', stacks)
    if target.alive and target.kw_marks['frost'] > 0 and team_has(battle, source.team, 'sig_ice_age') \
            and _ready(source, ('ice_age', tid), t, _sp('sig_ice_age', 'every')):
        add_marks(battle, source, target, 'frost', _sp('sig_ice_age', 'stacks'), t)
        battle.fx.ledger.add(source.team, 'keyword', 'sig_ice_age', triggers=1)
    if has(source, 'drain.link') and target.alive and target.energy > 0 \
            and _ready(source, ('drain', tid), t, _tp('drain.link', 'every')):
        taken = min(target.energy, _tp('drain.link', 'energy'))
        target.energy -= taken
        gained = _energy(source, taken // 2)
        _book(battle, source, target, 'drain.link', t, 'energy', gained)
    if has(source, 'exposed.payoff') and vulnerable(target, t) and target.alive \
            and _ready(source, 'exposed.payoff', t, _tp('exposed.payoff', 'every')):
        dealt = _indirect(battle, source, target, actual_hp * _tp('exposed.payoff', 'bonus'), t)
        if dealt:
            _book(battle, source, target, 'exposed.payoff', t, 'damage', dealt)
    if has(source, 'spread.link') and _ready(source, 'spread.link', t, 1.):
        side = _near(battle, source, target, 1, limit=int(_tp('spread.link', 'targets')))
        if side:
            ratio = _tp('spread.link', 'ratio')
            for victim in side:
                dealt = _indirect(battle, source, victim, actual_hp * ratio, t)
                if dealt:
                    _book(battle, source, victim, 'spread.link', t, 'damage', dealt)
                    if has(source, 'spread.keystone'):
                        _copy_marks(battle, source, target, [victim], t, _spread_copy_stacks())
                    _extra_hit(battle, source, victim, t)
    if has(source, 'frost.payoff') and target.alive and getattr(getattr(target, '_st', None), 'debuff', None) == 'freeze':
        import status
        dealt = _indirect(battle, source, target, actual_hp * _tp('frost.payoff', 'bonus'), t)
        status.cleanse(battle, target, t, kinds={'freeze'})
        if dealt:
            _book(battle, source, target, 'frost.payoff', t, 'damage', dealt)
    if controlled(target, t):
        if has(source, 'control.deepen') and getattr(target, 'root_until', 0.) > t + EPS \
                and _ready(source, ('ctrl+', tid), t, _tp('control.deepen', 'every')):
            target.root_until += _tp('control.deepen', 'extend')
            _book(battle, source, target, 'control.deepen', t, 'debuff', 0)
        if has(source, 'control.keystone') and source.kw_count.get('ctrl_chain', 0) < _tp('control.keystone', 'limit'):
            nxt = _near(battle, source, target, 1, limit=1)
            if nxt and _ready(source, 'control.keystone', t, 1.):
                source.kw_count['ctrl_chain'] = source.kw_count.get('ctrl_chain', 0) + 1
                _root(battle, source, nxt[0], _tp('control.keystone', 'root'), t)
                _book(battle, source, nxt[0], 'control.keystone', t, 'debuff', 1)
        if tier(battle, source.team, 'suppression') >= 2 and not vulnerable(target, t) \
                and _ready(source, ('sup4', tid), t, 4.):
            _vulnerate(battle, source, target, .15 if battle.ruleset == 'arena_v4' else .12, 3., t)
            battle.fx.ledger.add(source.team, 'axis', 'axis_suppression_4', triggers=1)
    elif (battle.ruleset == 'arena_v4' and target.kw_daunt_until > t + EPS
          and tier(battle, source.team, 'suppression') >= 2 and not vulnerable(target, t)
          and _ready(source, ('sup4', tid), t, 4.)):
        # arena_v4: a daunted enemy counts too (docs/84 §11).
        _vulnerate(battle, source, target, .15, 3., t)
        battle.fx.ledger.add(source.team, 'axis', 'axis_suppression_4', triggers=1)
    if (battle.arena_terrain == 'embers' and source.kw_terrain == 'embers' and target.alive
            and _ready(source, ('embers', tid), t, 2.)):
        if add_marks(battle, source, target, 'burn', 1, t):
            battle.fx.ledger.add(source.team, 'terrain', 'embers_burn', triggers=1)
    if (source.kw_terrain == 'highland' and source.range > 1 and target.alive
            and (source.idx, tid) not in battle.kw_highland_hits):
        battle.kw_highland_hits.add((source.idx, tid))
        _vulnerate(battle, source, target, .08, 3., t)
        battle.fx.ledger.add(source.team, 'terrain', 'highland_exposed', triggers=1)


def _defender_side(battle, source, target, actual_hp, t, move):
    """``target`` is the defender (owner of guard / retaliate keywords)."""
    shield_now = target.shield if target.shield_until > t + EPS else 0
    had = target.kw_prev_shield
    target.kw_prev_shield = shield_now
    absorbed = max(0, had - shield_now)
    broken = had > 0 and shield_now <= 0
    if target.alive and actual_hp > 0:
        target.kw_revenge = (min(_tp('retaliate.payoff', 'cap'), target.kw_revenge + 1)
                             if has(target, 'retaliate.payoff') else 0)
    reflect = 0.
    if has(target, 'retaliate.link'):
        reflect += _tp('retaliate.link', 'reflect')
    if has(target, 'retaliate.keystone'):
        taunting = any(e.alive and getattr(e, 'taunt_source_idx', None) == target.idx
                       and e.taunt_until > t + EPS for e in battle.units)
        reflect += _tp('retaliate.keystone', 'reflect') * (_tp('retaliate.keystone', 'mult') if taunting else 1.)
    if has(target, 'daunt.payoff') and source.kw_daunt_until > t + EPS:
        reflect += _tp('daunt.payoff', 'reflect')
    if target.kw_terrain == 'brambles':
        reflect += .10
    if target.kw_reflect and target.kw_reflect[1] > t + EPS and actual_hp > 0 and source.alive:
        frac, _, owner_idx = target.kw_reflect
        owner = battle.units[owner_idx]
        dealt = _indirect(battle, owner, source, actual_hp * frac, t)
        if dealt:
            battle.fx.ledger.add(owner.team, 'keyword', owner.kw_sig_key, damage=dealt)
    if reflect and actual_hp > 0 and source.alive:
        dealt = _indirect(battle, target, source, actual_hp * reflect, t)
        if dealt:
            impl = next((k for k in ('retaliate.keystone', 'retaliate.link', 'daunt.payoff') if has(target, k)), None)
            if impl:
                _book(battle, target, source, impl, t, 'damage', dealt)
            else:
                battle.fx.ledger.add(target.team, 'terrain', 'brambles_reflect', damage=dealt)
    if has(target, 'retaliate.deepen') and _tp('retaliate.deepen', 'flinch') \
            and _dist(source, target) == 1 and source.alive \
            and _ready(target, ('spike', source.idx), t, _tp('retaliate.deepen', 'every')):
        import status
        if status.apply_flinch(battle, source, t):
            _book(battle, target, source, 'retaliate.deepen', t, 'debuff', 1)
    if absorbed and source.alive and 'retaliate' in target.kw_keys:
        battle._kw_absorbed = absorbed
        _reaction(battle, source, target, 'shield_bash', t)
    if shield_now > 0 and has(target, 'sig_frost_shell') and source.alive:
        stacks = _sp('sig_frost_shell', 'stacks')
        if add_marks(battle, target, source, 'frost', stacks, t):
            _book(battle, target, source, 'sig_frost_shell', t, 'debuff', stacks)
    if broken:
        if has(target, 'shield.keystone') and source.alive \
                and _ready(target, 'shield.keystone', t, _tp('shield.keystone', 'every')):
            dealt = _indirect(battle, target, source, target.max_hp * _tp('shield.keystone', 'damage'), t)
            if dealt:
                _book(battle, target, source, 'shield.keystone', t, 'damage', dealt)
        if has(target, 'sig_absolute_zero') and source.alive:
            import status
            if status.apply_debuff(battle, source, 'freeze', t, source=target):
                _book(battle, target, source, 'sig_absolute_zero', t, 'debuff', 1)
        if tier(battle, target.team, 'guard') >= 3 and target.kw_guard_heals < 2 and target.alive:
            target.kw_guard_heals += 1
            healed = _heal(battle, target, target, target.max_hp * .05, t)
            if healed:
                battle.fx.ledger.add(target.team, 'axis', 'axis_guard_6', heal=healed)
    if (target.alive and has(target, 'last_stand.keystone') and not target.kw_stand_used
            and target.hp <= target.max_hp * _tp('last_stand.keystone', 'threshold')):
        target.kw_stand_used = True
        target.kw_stand_until = t + _tp('last_stand.keystone', 'duration')
        _book(battle, target, target, 'last_stand.keystone', t, 'buff', 0)
    if (target.alive and has(target, 'sig_last_flame') and not target.kw_flame_used
            and target.hp <= target.max_hp * _sp('sig_last_flame', 'threshold')):
        target.kw_flame_used = True
        total = sum(_ignite(battle, target, e, t, 'sig_last_flame') for e in _enemies(battle, target)
                    if e.kw_marks['burn'] > 0)
        if not total:
            _book(battle, target, target, 'sig_last_flame', t, 'damage', 0)


# ===================================================================== native skills (大招)
def _on_primary(battle, unit, target, t, cast_index, lost_hp, move, **_):
    if not getattr(unit, 'kw_on', False) or not unit.alive or target is None:
        return
    if lost_hp <= 0:
        return
    mark = ELEMENT_MARK.get((move or {}).get('type'))
    rider = 0
    if mark is not None:
        produced = {k for k, role in _skill_keywords(unit) if role == 'produce'}
        # 1★ seeds one mark (docs/79: affliction must work before the first star-up); 2★+ full rider.
        rider = 1 if getattr(unit.piece, 'star', 1) < 2 else 2 if mark in produced else 1
    if rider and target.alive:
        add_marks(battle, unit, target, mark, rider, t)
    if has(unit, 'spread.keystone') and target.alive:
        if _copy_marks(battle, unit, target, _near(battle, unit, target, 1), t, _spread_copy_stacks()):
            _book(battle, unit, target, 'spread.keystone', t, 'debuff', 1)
    if has(unit, 'sig_ember_spread'):
        stacks = _sp('sig_ember_spread', 'stacks')
        added = sum(add_marks(battle, unit, side, 'burn', stacks, t)
                    for side in _near(battle, unit, target, 1, limit=int(_sp('sig_ember_spread', 'targets'))))
        if added:
            _book(battle, unit, target, 'sig_ember_spread', t, 'debuff', added)
    if has(unit, 'sig_high_voltage'):
        stacks = _sp('sig_high_voltage', 'stacks')
        added = sum(add_marks(battle, unit, side, 'shock', stacks, t)
                    for side in _near(battle, unit, target, int(_sp('sig_high_voltage', 'range')),
                                      limit=int(_sp('sig_high_voltage', 'targets'))))
        if added:
            _book(battle, unit, target, 'sig_high_voltage', t, 'debuff', added)
    # 破绽
    if has(unit, 'exposed.link') and target.alive:
        _vulnerate(battle, unit, target, _tp('exposed.link', 'bonus'), _tp('exposed.link', 'duration'), t)
        _book(battle, unit, target, 'exposed.link', t, 'debuff', 1)
    if has(unit, 'exposed.deepen') and vulnerable(target, t):
        target.vulnerable_until += _tp('exposed.deepen', 'duration')
        target.vulnerable_fraction = min(_tp('exposed.deepen', 'cap'),
                                         target.vulnerable_fraction + _tp('exposed.deepen', 'bonus'))
        _book(battle, unit, target, 'exposed.deepen', t, 'debuff', 1)
    if has(unit, 'exposed.keystone') and vulnerable(target, t):
        spread_targets = _tp('exposed.keystone', 'targets')
        limit = None if spread_targets == 'adj' else int(spread_targets)
        for side in _near(battle, unit, target, 1, limit=limit):
            _vulnerate(battle, unit, side, target.vulnerable_fraction, target.vulnerable_until - t, t)
        _book(battle, unit, target, 'exposed.keystone', t, 'debuff', 1)
    # 威压 / 受控
    if has(unit, 'daunt.link') and target.alive:
        _daunt(battle, unit, target, _tp('daunt.link', 'bonus'), _tp('daunt.link', 'duration'), t)
        _book(battle, unit, target, 'daunt.link', t, 'debuff', 1)
    if has(unit, 'control.link') and target.alive:
        _root(battle, unit, target, _tp('control.link', 'root'), t)
        _book(battle, unit, target, 'control.link', t, 'debuff', 1)
    # 回响 / 倍增器
    if unit.kw_echo_next and target.alive:
        ratio, unit.kw_echo_next = unit.kw_echo_next, 0.
        dealt = _echo(battle, unit, target, lost_hp * ratio, t, None)
        giver = next((u for u in battle.units if u.team == unit.team and getattr(u, 'kw_sig', None)
                      and u.kw_sig['on'] == 'energy'), None)
        if dealt and giver is not None:
            _book(battle, giver, target, giver.kw_sig_key, t, 'damage', dealt)
    if has(unit, 'echo.link') or (unit.kw_resonance and target.alive):
        ratio = (_tp('echo.link', 'ratio') if has(unit, 'echo.link') else 0.) + (.30 if unit.kw_resonance else 0.)
        if unit.kw_resonance:
            unit.kw_resonance = False
            battle.fx.ledger.add(unit.team, 'reaction', 'resonance', triggers=1)
        _echo(battle, unit, target, lost_hp * ratio, t, 'echo.link' if has(unit, 'echo.link') else None)
    if has(unit, 'echo.deepen'):
        side = _near(battle, unit, target, 2, limit=1)
        if side:
            _echo(battle, unit, side[0], lost_hp * _tp('echo.deepen', 'ratio'), t, 'echo.deepen')
    if tier(battle, unit.team, 'tempo') >= 3 and unit.kw_first_cast and target.alive:
        unit.kw_first_cast = False
        dealt = _indirect(battle, unit, target, lost_hp * .30, t)
        if dealt:
            battle.fx.ledger.add(unit.team, 'axis', 'axis_tempo_6', damage=dealt)
    if has(unit, 'echo.keystone') and target.alive:
        dealt = _indirect(battle, unit, target, lost_hp * _tp('echo.keystone', 'ratio'), t)
        if rider:
            add_marks(battle, unit, target, mark, rider, t)
        if dealt:
            _book(battle, unit, target, 'echo.keystone', t, 'damage', dealt)
    # 扩散
    if has(unit, 'spread.deepen'):
        side = _near(battle, unit, target, 2, limit=1)
        if side:
            dealt = _indirect(battle, unit, side[0], lost_hp * _tp('spread.deepen', 'ratio'), t)
            if dealt:
                _book(battle, unit, side[0], 'spread.deepen', t, 'damage', dealt)
                _extra_hit(battle, unit, side[0], t)
    # 掠能
    if has(unit, 'drain.deepen') and target.alive and target.energy > 0:
        taken = min(target.energy, _tp('drain.deepen', 'energy'))
        target.energy -= taken
        _book(battle, unit, target, 'drain.deepen', t, 'energy', _energy(unit, taken))
    if has(unit, 'drain.keystone') and target.alive and target.energy <= _tp('drain.keystone', 'threshold'):
        dealt = _indirect(battle, unit, target, target.max_hp * _tp('drain.keystone', 'damage'), t)
        if dealt:
            _book(battle, unit, target, 'drain.keystone', t, 'damage', dealt)
    # 布场
    if has(unit, 'field.link') or has(unit, 'field.deepen'):
        import arena_fields
        if target.alive:
            impl = 'field.deepen' if has(unit, 'field.deepen') else 'field.link'
            max_cells = _tp(impl, 'cells')
            duration = _tp(impl, 'duration')
            if arena_fields.place_rocks(battle, unit, target, t, cast_index, max_cells=max_cells, duration=duration):
                _book(battle, unit, target, impl, t, 'buff', max_cells)


def _copy_marks(battle, source, origin, victims, t, stacks=1):
    if stacks <= 0:
        return 0
    added = 0
    for victim in victims:
        for key in MARKS:
            if origin.kw_marks[key] > 0:
                added += add_marks(battle, source, victim, key, stacks, t)
    return added


def _echo(battle, unit, target, amount, t, impl):
    dealt = _indirect(battle, unit, target, amount, t)
    if dealt and impl:
        _book(battle, unit, target, impl, t, 'damage', dealt)
    if dealt and has(unit, 'echo.payoff') and _ready(unit, 'echo.payoff', t, 2.):
        _book(battle, unit, unit, 'echo.payoff', t, 'energy', _energy(unit, _tp('echo.payoff', 'energy')))
    if dealt:
        _extra_hit(battle, unit, target, t)
    return dealt


def _skill_keywords(unit):
    import arena_skills
    skill = arena_skills.skill_of(unit.piece.species_id)
    return kw.SKILL_KEYWORDS.get(skill.get('id'), ())


def _is_initial(unit):
    import arena_skills
    return arena_skills.skill_for_piece(unit.piece).get('name', '').startswith('初阶·')


def _on_cast(battle, unit, t, cast_index, **_):
    if not getattr(unit, 'kw_on', False) or not unit.alive:
        return
    unit.kw_next_cast_bonus = 0.
    unit.kw_charge_stacks = 0
    if has(unit, 'charge.link'):
        mates = [m for m in _allies(battle, unit) if _dist(m, unit) <= ALLY_EFFECT_RANGE and m.energy < ENERGY_MAX]
        if mates:
            mate = max(mates, key=lambda m: (m.arena_role == 'attack', m.energy, -m.local_idx))
            gained = _energy(mate, _tp('charge.link', 'energy'))
            if gained:
                _after_charge(battle, unit, mate, t)
                battle._emit_state(mate, t)
                _book(battle, unit, mate, 'charge.link', t, 'energy', gained)
    if has(unit, 'charge.keystone'):
        total = 0
        charge_amt = _tp('charge.keystone', 'energy')
        for mate in [m for m in _allies(battle, unit) if _dist(m, unit) <= ALLY_EFFECT_RANGE]:
            gained = _energy(mate, charge_amt)
            total += gained
            if gained:
                _after_charge(battle, unit, mate, t)
            if mate.energy >= ENERGY_MAX:
                mate.kw_next_cast_bonus = max(mate.kw_next_cast_bonus, _tp('charge.keystone', 'bonus'))
            battle._emit_state(mate, t)
        if total:
            _book(battle, unit, unit, 'charge.keystone', t, 'energy', total)
    if has(unit, 'shield.link'):
        mates = [m for m in _allies(battle, unit, others=False) if _dist(m, unit) <= ALLY_EFFECT_RANGE]
        patient = min(mates, key=lambda m: (m.hp / m.max_hp, m.local_idx))
        amount = int(patient.max_hp * _tp('shield.link', 'shield') * unit.kw_shield_mult)
        if _shield(battle, unit, patient, amount, t, 'kw_shield_link'):
            _book(battle, unit, patient, 'shield.link', t, 'shield', amount)
    if has(unit, 'heal.link'):
        mates = [m for m in _allies(battle, unit, others=False) if _dist(m, unit) <= ALLY_EFFECT_RANGE and m.hp < m.max_hp]
        if mates:
            patient = min(mates, key=lambda m: (m.hp / m.max_hp, m.local_idx))
            healed = _heal(battle, unit, patient, patient.max_hp * _tp('heal.link', 'heal'), t)
            if healed:
                _book(battle, unit, patient, 'heal.link', t, 'heal', healed)
    if has(unit, 'heal.payoff'):
        mates = [m for m in _allies(battle, unit) if _dist(m, unit) <= ALLY_EFFECT_RANGE]
        if mates:
            mate = min(mates, key=lambda m: (m.hp / m.max_hp, m.local_idx))
            healed = _heal(battle, unit, mate, mate.max_hp * _tp('heal.payoff', 'heal'), t)
            mate.kw_grateful_until = t + _tp('heal.payoff', 'duration')
            _book(battle, unit, mate, 'heal.payoff', t, 'heal', healed or 0)
    if has(unit, 'sig_tidal'):
        total = 0
        radius = int(_sp('sig_tidal', 'range'))
        frac = _sp('sig_tidal', 'heal')
        for mate in [m for m in _allies(battle, unit, others=False) if _dist(m, unit) <= radius
                     and m.shield_until > t + EPS and m.shield > 0]:
            total += _heal(battle, unit, mate, mate.max_hp * frac, t) or 0
        if total:
            _book(battle, unit, unit, 'sig_tidal', t, 'heal', total)


def _after_charge(battle, giver, mate, t):
    """Charge recipients: 蓄势待发 stacks and the 共振 reaction (filled to max)."""
    if has(mate, 'charge.payoff'):
        mate.kw_charge_stacks = min(_tp('charge.payoff', 'cap'), mate.kw_charge_stacks + 1)
    if mate.energy >= ENERGY_MAX and 'echo' in mate.kw_keys | giver.kw_keys:
        if not mate.kw_resonance:
            mate.kw_resonance = True
            _reaction(battle, giver, mate, 'resonance', t)


def _on_heal(battle, unit, patient, actual, t, cast_index, **_):
    if not getattr(unit, 'kw_on', False) or actual <= 0 or not patient.alive:
        return
    if has(unit, 'heal.deepen') and _ready(unit, 'heal.deepen', t, 1.):
        others = [m for m in _allies(battle, unit, others=False) if m is not patient and _dist(m, patient) <= 2
                  and m.hp < m.max_hp]
        if others:
            mate = min(others, key=lambda m: (m.hp / m.max_hp, m.local_idx))
            healed = _heal(battle, unit, mate, actual * _tp('heal.deepen', 'ratio'), t)
            if healed:
                _book(battle, unit, mate, 'heal.deepen', t, 'heal', healed)
    if has(unit, 'heal.keystone') and patient.hp >= patient.max_hp and _ready(unit, ('spring', patient.idx), t, 3.):
        amount = int(patient.max_hp * _tp('heal.keystone', 'shield'))
        if _shield(battle, unit, patient, amount, t, 'kw_heal_keystone'):
            _energy(patient, _tp('heal.keystone', 'energy'))
            _book(battle, unit, patient, 'heal.keystone', t, 'shield', amount)
    if 'shield' in unit.kw_keys and patient.hp >= patient.max_hp and _ready(unit, ('tidal', patient.idx), t, 3.):
        amount = int(min(patient.max_hp * kw.REACTIONS['tidal']['params']['cap'], actual))
        if amount > 0 and _shield(battle, unit, patient, amount, t, 'kw_tidal'):
            battle.events.append((t, 'effect', unit.idx, patient.idx, 'reaction_tidal',
                                  {'source': 'reaction', 'team': unit.team, 'kind': 'shield',
                                   'label': '潮涌', 'value': amount, 'reaction': 'tidal'}))
            battle.fx.ledger.add(unit.team, 'reaction', 'tidal', triggers=1, shield=amount)


def _on_energy(battle, unit, recipient, gained, t, cast_index, **_):
    if not getattr(unit, 'kw_on', False) or recipient is unit:
        return
    _after_charge(battle, unit, recipient, t)
    if has(unit, 'charge.deepen') and _ready(unit, 'charge.deepen', t, 1.):
        others = [m for m in _allies(battle, unit) if m is not recipient and _dist(m, unit) <= 2
                  and m.energy < ENERGY_MAX]
        if others:
            mate = min(others, key=lambda m: (m.energy, m.local_idx))
            got = _energy(mate, _tp('charge.deepen', 'energy'))
            if got:
                battle._emit_state(mate, t)
                _book(battle, unit, mate, 'charge.deepen', t, 'energy', got)


# ===================================================================== knockback
def _on_knockback(battle, source, target, origin, t, cast_index, action_index, **_):
    if source is None or not getattr(source, 'kw_on', False) or not target.alive:
        return
    if getattr(getattr(target, '_st', None), 'debuff', None) == 'freeze':
        _reaction(battle, source, target, 'shatter', t)
    if _spikes_at(battle, target.pos, source.team) and target.alive:
        _reaction(battle, source, target, 'spike_trap', t)
    step = (target.pos[0] - (origin[0] if origin else source.pos[0]),
            target.pos[1] - (origin[1] if origin else source.pos[1]))
    step = (max(-1, min(1, step[0])), max(-1, min(1, step[1])))
    ahead = (target.pos[0] + step[0], target.pos[1] + step[1])
    blocked_by = next((u for u in battle.units if u.alive and u.pos == ahead), None)
    edge = not (0 <= ahead[0] < battle.cols and 0 <= ahead[1] < battle.rows)
    if has(source, 'impact.deepen') and not edge and blocked_by is None and _ready(source, ('push+', target.idx), t, 2.):
        from arena_fields import move_unit
        extra_cells = int(_tp('impact.deepen', 'distance'))
        if extra_cells > 0:
            move_unit(battle, target, ahead, t, cast_index, source=source, reason='knockback')
            for _ in range(extra_cells - 1):
                nxt_cell = (target.pos[0] + step[0], target.pos[1] + step[1])
                if (not (0 <= nxt_cell[0] < battle.cols and 0 <= nxt_cell[1] < battle.rows)
                        or any(u.alive and u.pos == nxt_cell for u in battle.units)):
                    break
                move_unit(battle, target, nxt_cell, t, cast_index, source=source, reason='knockback')
        _book(battle, source, target, 'impact.deepen', t, 'move', 0)
        return
    if battle.ruleset == 'arena_v4' and target.alive:
        # Knocked back and stopped against a wall, the edge or a unit: also a collision (docs/84).
        import arena_engines
        arena_engines.collide(battle, source, target, t, cast_index)
    if has(source, 'impact.payoff') and (edge or blocked_by is not None):
        team_boost = team_has(battle, source.team, 'impact.deepen')
        collision_mult = 1. + _tp('impact.deepen', 'bonus') if team_boost else 1.
        dealt = _indirect(battle, source, target,
                          source.attack * _tp('impact.payoff', 'damage') * collision_mult, t)
        _stun(battle, target, _tp('impact.payoff', 'stun'), t)
        _book(battle, source, target, 'impact.payoff', t, 'damage', dealt)
        if team_boost:
            battle.fx.ledger.add(source.team, 'keyword', 'impact.deepen', triggers=1)
    if has(source, 'impact.keystone') and blocked_by is not None and blocked_by.team == target.team \
            and _ready(source, 'impact.keystone', t, 2.):
        from arena_fields import move_unit
        moved = False
        for _ in range(int(_tp('impact.keystone', 'chain'))):
            cell = (blocked_by.pos[0] + step[0], blocked_by.pos[1] + step[1])
            if (0 <= cell[0] < battle.cols and 0 <= cell[1] < battle.rows
                    and not any(u.alive and u.pos == cell for u in battle.units)):
                move_unit(battle, blocked_by, cell, t, cast_index, source=source, reason='knockback')
                moved = True
            else:
                break
        if moved:
            _book(battle, source, blocked_by, 'impact.keystone', t, 'move', 0)


# ===================================================================== bridges
def _on_debuff(battle, source, target, kind, t, **_):
    """Every successful major burn / poison from any source also lays marks."""
    key = BRIDGE.get(kind)
    if key is None or source is None or not getattr(source, 'kw_on', False):
        return
    if source.team != target.team:
        add_marks(battle, source, target, key, BRIDGE_STACKS, t)


# ===================================================================== combat queries
def damage_factors(battle, attacker, target, move, t):
    """(team, source, key, factor) rows appended to arena_depth.damage_multiplier."""
    rows = []
    if not getattr(attacker, 'kw_on', False) or not getattr(target, 'kw_on', False):
        return rows
    team = attacker.team
    marks = target.kw_marks
    if attacker.kw_marks['burn'] >= 3:
        rows.append((target.team, 'mark', 'burn_weaken', 1. - BURN_WEAKEN))
    pierce = _sig_on(attacker, 'passive') and attacker.kw_sig['fx'][0][0] == 'pierce'
    if attacker.kw_daunt_until > t + EPS and not pierce:
        rows.append((target.team, 'keyword', 'daunt', 1. - attacker.kw_daunt))
    rows.extend(_sig_factors(battle, attacker, target, move, t))
    if battle.ruleset == 'arena_v4':
        import arena_engines
        rows.extend(arena_engines.damage_factors(battle, attacker, target, t))
    if has(attacker, 'burn.payoff') and marks['burn']:
        rows.append((team, 'keyword', 'burn.payoff',
                     1. + min(_tp('burn.payoff', 'cap'), _tp('burn.payoff', 'per_stack') * marks['burn'])))
    if has(attacker, 'toxin.payoff') and marks['toxin']:
        rows.append((team, 'keyword', 'toxin.payoff',
                     1. + min(_tp('toxin.payoff', 'cap'), _tp('toxin.payoff', 'per_stack') * marks['toxin'])))
    paralyzed = getattr(getattr(target, '_st', None), 'debuff', None) == 'para'
    if has(attacker, 'shock.payoff') and (marks['shock'] or paralyzed):
        rows.append((team, 'keyword', 'shock.payoff', 1. + _tp('shock.payoff', 'bonus')))
    if has(attacker, 'sig_thunder_net') and move is not None and (marks['shock'] or paralyzed):
        rows.append((team, 'keyword', 'sig_thunder_net', 1. + _sp('sig_thunder_net', 'bonus')))
    if has(attacker, 'drain.payoff') and target.energy < _tp('drain.payoff', 'threshold'):
        rows.append((team, 'keyword', 'drain.payoff', 1. + _tp('drain.payoff', 'bonus')))
    if has(attacker, 'control.payoff') and controlled(target, t):
        rows.append((team, 'keyword', 'control.payoff', 1. + _tp('control.payoff', 'bonus')))
    if _spikes_at(battle, target.pos, team):
        if has(attacker, 'field.payoff'):
            rows.append((team, 'keyword', 'field.payoff', 1. + _tp('field.payoff', 'bonus')))
        if has(attacker, 'field.keystone'):
            rows.append((team, 'keyword', 'field.keystone', 1. + _tp('field.keystone', 'bonus')))
    if has(attacker, 'shield.payoff') and attacker.shield > 0 and attacker.shield_until > t + EPS:
        rows.append((team, 'keyword', 'shield.payoff', 1. + _tp('shield.payoff', 'bonus')))
    if has(attacker, 'combo.payoff') and attacker.kw_focus[0] == target.idx and attacker.kw_focus[1]:
        rows.append((team, 'keyword', 'combo.payoff',
                     1. + min(_tp('combo.payoff', 'cap'), _tp('combo.payoff', 'per_hit') * attacker.kw_focus[1])))
    if has(attacker, 'spread.payoff') and move is not None:
        n = min(_tp('spread.payoff', 'cap'),
                sum(1 for v in battle.units if v.alive and v.team == target.team and v is not target
                    and _dist(v, target) == 1))
        if n:
            rows.append((team, 'keyword', 'spread.payoff', 1. + _tp('spread.payoff', 'per_target') * n))
    if has(attacker, 'last_stand.payoff') and attacker.hp < attacker.max_hp:
        step = _tp('last_stand.payoff', 'step')
        steps = int((1. - attacker.hp / attacker.max_hp) * (1. / step)) if step > 0 else 0
        if steps:
            rows.append((team, 'keyword', 'last_stand.payoff', 1. + _tp('last_stand.payoff', 'per_step') * steps))
    if attacker.kw_stand_until > t + EPS:
        rows.append((team, 'keyword', 'last_stand.keystone', 1. + _tp('last_stand.keystone', 'bonus')))
    if target.kw_stand_until > t + EPS:
        rows.append((target.team, 'keyword', 'last_stand.keystone', 1. - _tp('last_stand.keystone', 'reduction')))
    if attacker.kw_revenge:
        rows.append((team, 'keyword', 'retaliate.payoff',
                     1. + _tp('retaliate.payoff', 'per_stack') * attacker.kw_revenge))
    if move is not None:
        charge_bonus = (_tp('charge.payoff', 'per_stack') * attacker.kw_charge_stacks
                        if attacker.kw_charge_stacks else 0.)
        bonus = attacker.kw_next_cast_bonus + charge_bonus
        if bonus:
            key = 'charge.payoff' if attacker.kw_charge_stacks else 'charge.keystone'
            rows.append((team, 'keyword', key, 1. + bonus))
    if attacker.kw_grateful_until > t + EPS:
        rows.append((team, 'keyword', 'heal.payoff', 1. + _tp('heal.payoff', 'bonus')))
    # 处刑 (universal reaction): exposed AND controlled; suppression 6 needs either.
    exposed, ctrl = vulnerable(target, t), controlled(target, t)
    if exposed and ctrl:
        rows.append((team, 'reaction', 'execution', 1. + .40 * _reaction_bonus(battle, team, 'execution')))
    elif (exposed or ctrl) and tier(battle, team, 'suppression') >= 3:
        rows.append((team, 'reaction', 'execution', 1.25))
    member = attacker.kw_keys
    v4 = battle.ruleset == 'arena_v4'      # docs/84 §11 retune
    if (exposed or ctrl) and tier(battle, team, 'suppression') >= 1 and _on_axis(member, 'suppression'):
        rows.append((team, 'axis', 'axis_suppression_2', 1.15 if v4 else 1.08))
    if (tier(battle, team, 'offense') >= 2 and _on_axis(member, 'offense') and target.hp < target.max_hp * .5):
        rows.append((team, 'axis', 'axis_offense_4', 1.08 if v4 else 1.12))
    return rows


def _on_axis(keys, axis):
    return any(kw.KEYWORDS[k]['axis'] == axis for k in keys)


def haste(unit, t):
    """Attack-speed multiplier from frost marks and 死斗."""
    mult = 1.
    if unit.kw_marks['frost']:
        mult /= 1. + unit.kw_slow * unit.kw_marks['frost']
    if has(unit, 'last_stand.deepen') and unit.hp < unit.max_hp * _tp('last_stand.deepen', 'threshold'):
        mult *= 1. + _tp('last_stand.deepen', 'haste')
    if getattr(unit, 'kw_offense_haste', False):
        mult *= 1.10
    if unit.kw_ramp_stacks:
        mult *= 1. + .05 * unit.kw_ramp_stacks
    if unit.kw_kill_stacks:
        mult *= 1. + .10 * unit.kw_kill_stacks
    return mult


def ledger_name(source, key):
    if source == 'reaction':
        return kw.REACTIONS.get(key, {}).get('name', key)
    if source == 'mark':
        names = {'burn_weaken': '灼烧（≥3 层削弱）', 'shock_para': '感电满层麻痹', 'frost_freeze': '寒霜满层冰冻'}
        return names.get(key) or MARK_NAMES.get(key, key)
    if source == 'axis':
        axis, _, level = key[len('axis_'):].rpartition('_')
        return f"{kw.AXES.get(axis, {}).get('name', axis)}·{level}"
    if source == 'keyword' and key.startswith('sig:'):
        import arena_signatures
        spec = arena_signatures.signature(int(key[4:]))
        return f"专属·{spec['name']}" if spec else key
    if source == 'keyword':
        if key in ('daunt',):
            return '威压'
        kind, _, slot = key.partition('.')
        if kind in kw.TEMPLATES and slot in kw.TEMPLATES[kind]:
            return kw.TEMPLATES[kind][slot]['name']
        for sig in kw.SIGNATURE.values():
            for rows in sig.values():
                for row in rows:
                    if row['impl'] == key:
                        return row['name']
    return key


# ===================================================================== signatures (docs/80)
# One exclusive mechanic per route (sim/arena_signatures.py).  The handlers below
# resolve the declarative specs: trigger -> conditions -> effects on selectors.
def _sig_on(unit, trigger):
    spec = getattr(unit, 'kw_sig', None)
    return spec is not None and spec['on'] == trigger


def _sig_owners(battle, trigger):
    return [u for u in battle.units if u.alive and getattr(u, 'kw_sig', None) and u.kw_sig['on'] == trigger]


def _sig_ready(unit, t, key=None):
    spec = unit.kw_sig
    if spec['limit'] is not None and unit.kw_sig_uses >= spec['limit']:
        return False
    slot = key if spec['cd_target'] else None
    return unit.kw_sig_cd.get(slot, -1.) <= t + EPS


def _sig_spend(unit, t, key=None):
    spec = unit.kw_sig
    unit.kw_sig_uses += 1
    unit.kw_sig_cd[key if spec['cd_target'] else None] = t + spec['cd']


def _sig_cond(battle, owner, ctx, t):
    target = ctx.get('target') or ctx.get('patient')
    for cond in owner.kw_sig['cond']:
        kind = cond[0]
        if kind == 'basic':
            if not ctx.get('basic'):
                return False
            continue
        if kind == 'adjacent':
            attacker = ctx.get('attacker')
            if attacker is None or _dist(owner, attacker) != 1:
                return False
            continue
        if target is None or not target.alive:
            return False
        if kind == 'blocked' and battle._knock_cell(target, owner.pos) is not None:
            return False
        if kind == 'blocked_or_controlled' and battle._knock_cell(target, owner.pos) is not None \
                and not controlled(target, t):
            return False
        if kind == 'marks' and target.kw_marks[cond[1]] < cond[2]:
            return False
        if kind == 'controlled' and not controlled(target, t):
            return False
        if kind == 'exposed' and not vulnerable(target, t):
            return False
        if kind == 'para' and getattr(getattr(target, '_st', None), 'debuff', None) != 'para':
            return False
        if kind == 'shocked' and target.kw_marks['shock'] <= 0 \
                and getattr(getattr(target, '_st', None), 'debuff', None) != 'para':
            return False
        if kind == 'energy_le' and target.energy > cond[1]:
            return False
        if kind == 'hp_le' and target.hp > target.max_hp * cond[1]:
            return False
        if kind == 'full' and target.hp < target.max_hp:
            return False
    return True


def _pick(battle, owner, who, ctx, t):
    enemies = _enemies(battle, owner)
    target = ctx.get('target')
    if who in ('target', 'attacker', 'patient', 'recipient'):
        unit = ctx.get(who)
        return [unit] if unit is not None and unit.alive else []
    if who == 'self':
        return [owner] if owner.alive else []
    if who in ('adj', 'adj1'):
        if target is None:
            return []
        rows = [e for e in enemies if e is not target and _dist(e, target) == ADJ_RANGE]
        rows.sort(key=lambda e: e.local_idx)
        return rows[:1] if who == 'adj1' else rows
    if who in ('near1', 'near2', 'near3'):
        radius = int(who[-1])
        return sorted((e for e in enemies if _dist(e, owner) <= radius), key=lambda e: (_dist(e, owner), e.local_idx))
    if who == 'all':
        return enemies
    if who in ('nearest', 'nearest3'):
        rows = sorted(enemies, key=lambda e: (_dist(e, owner), e.local_idx))
        if who == 'nearest3':
            rows = [e for e in rows if _dist(e, owner) <= 3]
        return rows[:1]
    if who == 'other2':
        anchor = target or owner
        rows = sorted((e for e in enemies if e is not target and _dist(e, anchor) <= 2),
                      key=lambda e: (_dist(e, anchor), e.local_idx))
        return rows[:1]
    if who in ('enemy_energy', 'enemy_energy_all'):
        pool = enemies if who.endswith('_all') else [e for e in enemies if _dist(e, owner) <= 3]
        return [max(pool, key=lambda e: (e.energy, -e.local_idx))] if pool else []
    if who == 'enemy_weak':
        pool = [e for e in enemies if _dist(e, owner) <= 3]
        return [min(pool, key=lambda e: (e.hp / e.max_hp, e.local_idx))] if pool else []
    if who == 'front':
        return [e for e in [_enemy_front(battle, owner)] if e is not None]
    if who == 'taunted':
        return [e for e in enemies if getattr(e, 'taunt_source_idx', None) == owner.idx
                and getattr(e, 'taunt_until', 0.) > t + EPS]
    mates = [m for m in battle.units if m.alive and m.team == owner.team]
    if who == 'ally_low':
        pool = [m for m in mates if _dist(m, owner) <= ALLY_EFFECT_RANGE]
        return [min(pool, key=lambda m: (m.hp / m.max_hp, m.local_idx))] if pool else []
    if who == 'ally_atk':
        pool = [m for m in mates if m is not owner and _dist(m, owner) <= ALLY_EFFECT_RANGE]
        return [max(pool, key=lambda m: (m.arena_role == 'attack', max(m.attack, m.sp_attack), -m.local_idx))] \
            if pool else []
    if who == 'allies2':
        return [m for m in mates if _dist(m, owner) <= ALLY_EFFECT_RANGE]
    if who == 'team':
        return mates
    raise KeyError(who)


def _sig_fire(battle, owner, ctx, t, key=None):
    """Apply the owner's signature once; returns True when anything happened."""
    spec = owner.kw_sig
    if not _sig_ready(owner, t, key) or not _sig_cond(battle, owner, ctx, t):
        return False
    cache, totals, anchor = {}, {'damage': 0, 'heal': 0, 'shield': 0, 'energy': 0}, None
    acted = False

    def pick(who):
        if who not in cache:
            cache[who] = _pick(battle, owner, who, ctx, t)
        return cache[who]

    for fx in spec['fx']:
        kind, who = fx[0], fx[-1]
        if kind in ('multiscale', 'reap', 'pierce', 'guard_ally'):
            continue
        if kind == 'kill_stack':
            if owner.kw_kill_stacks < fx[1]:
                owner.kw_kill_stacks += 1
                acted = True
            continue
        if kind == 'hunt':
            victims = pick(who)
            if victims:
                battle.kw_hunt[owner.team] = (victims[0].idx, fx[1])
                anchor, acted = victims[0], True
            continue
        if kind == 'ramp':
            target = ctx.get('target')
            if target is not None:
                same = owner.kw_ramp_target == target.idx
                owner.kw_ramp_target = target.idx
                cap = int(round(fx[2] / fx[1]))
                owner.kw_ramp_stacks = min(cap, owner.kw_ramp_stacks + 1) if same else 1
                acted = True
            continue
        for victim in list(pick(who)):
            if not victim.alive:
                continue
            anchor = anchor or victim
            acted = _sig_apply(battle, owner, victim, fx, ctx, t, totals) or acted
    if not acted:
        return False
    _sig_spend(owner, t, key)
    kind = next((k for k in ('damage', 'heal', 'shield', 'energy') if totals[k]), 'buff')
    _book(battle, owner, anchor or owner, owner.kw_sig_key, t, kind, totals.get(kind, 0))
    return True


def _sig_apply(battle, owner, victim, fx, ctx, t, totals):
    import status
    kind = fx[0]
    if kind == 'marks':
        return bool(add_marks(battle, owner, victim, fx[1], fx[2], t))
    if kind == 'expose':
        _vulnerate(battle, owner, victim, fx[1], fx[2], t)
        return True
    if kind == 'daunt':
        _daunt(battle, owner, victim, fx[1], fx[2], t)
        return True
    if kind == 'root':
        _root(battle, owner, victim, fx[1], t)
        return True
    if kind == 'root_extend':
        if getattr(victim, 'root_until', 0.) > t + EPS:
            victim.root_until += fx[1]
            return True
        return False
    if kind == 'stun':
        return _stun(battle, victim, fx[1], t)
    if kind == 'status':
        return status.apply_debuff(battle, victim, fx[1], t, source=owner)
    if kind in ('dmg', 'dmg_if_controlled'):
        if kind == 'dmg_if_controlled' and not controlled(victim, t):
            return False
        base = {'lost': ctx.get('lost', 0), 'atk': max(owner.attack, owner.sp_attack),
                'tmax': victim.max_hp, 'smax': owner.max_hp}[fx[1]]
        dealt = _indirect(battle, owner, victim, base * fx[2], t)
        totals['damage'] += dealt or 0
        return bool(dealt)
    if kind == 'detonate':
        stacks = victim.kw_marks[fx[1]]
        if stacks <= 0:
            return False
        victim.kw_marks[fx[1]] = 0
        dealt = _indirect(battle, owner, victim, victim.max_hp * fx[2] * stacks, t)
        totals['damage'] += dealt or 0
        return True
    if kind == 'ignite':
        stacks = victim.kw_marks['burn']
        if stacks <= 0:
            return False
        victim.kw_marks['burn'] = 0
        dealt = _indirect(battle, owner, victim, victim.max_hp * BURN_DOT * stacks * 3, t)
        totals['damage'] += dealt or 0
        return True
    if kind == 'spread':
        return bool(add_marks(battle, owner, victim, fx[1], 1, t))
    if kind == 'shield':
        amount = int(victim.max_hp * fx[1])
        if _shield(battle, owner, victim, amount, t, 'kw_sig'):
            totals['shield'] += amount
            return True
        return False
    if kind == 'heal':
        healed = _heal(battle, owner, victim, victim.max_hp * fx[1], t)
        totals['heal'] += healed or 0
        return bool(healed)
    if kind == 'energy':
        gained = _energy(victim, fx[1])
        if gained:
            battle._emit_state(victim, t)
        totals['energy'] += gained
        return bool(gained)
    if kind == 'drain':
        taken = min(victim.energy, fx[1])
        if taken <= 0:
            return False
        victim.energy -= taken
        totals['energy'] += _energy(owner, taken // 2)
        battle._emit_state(victim, t)
        return True
    if kind == 'push':
        from arena_fields import move_unit
        destination = battle._knock_cell(victim, owner.pos)
        if destination is None:
            import arena_engines
            return bool(arena_engines.collide(battle, owner, victim, t))
        origin = victim.pos
        move_unit(battle, victim, destination, t, source=owner, reason='knockback')
        battle.fx.emit('knockback', source=owner, target=victim, origin=origin, t=t,
                       cast_index=None, action_index=len(battle.events) - 1)
        return True
    if kind == 'pull':
        from arena_fields import move_unit
        if _dist(victim, owner) <= 1:
            return True
        cell = _d()._free_cell_adjacent(battle, owner.pos, owner.team)
        if cell is None:
            return False
        move_unit(battle, victim, cell, t, source=owner, reason='pull')
        return True
    if kind == 'leap':
        d = _d()
        if _dist(victim, owner) <= 1 or d._leap(battle, owner, d._free_cell_adjacent(battle, victim.pos, victim.team),
                                                t, 'kw_sig'):
            owner.target_idx = victim.idx
            return True
        return False
    if kind == 'haste':
        active = getattr(victim, 'haste_until', 0.) > t + EPS
        victim.haste_fraction = max(victim.haste_fraction, fx[1]) if active else fx[1]
        victim.haste_until = max(getattr(victim, 'haste_until', 0.), t + fx[2])
        return True
    if kind == 'taunt':
        victim.taunt_source_idx, victim.taunt_until = owner.idx, t + fx[1]
        victim.target_idx = owner.idx
        return True
    if kind == 'spikes':
        import arena_fields
        return bool(arena_fields.place_rocks(battle, owner, victim, t))
    if kind == 'cleanse':
        return status.cleanse(battle, victim, t)
    if kind == 'dr':
        victim.temp_dr = max(victim.temp_dr if victim.temp_dr_until >= t else 0., fx[1])
        victim.temp_dr_until = max(victim.temp_dr_until, t + fx[2])
        return True
    if kind == 'ctrl_immune':
        st = getattr(victim, '_st', None)
        if st is not None:
            st.ctrl_until = max(st.ctrl_until, t + fx[1])
        return True
    if kind == 'next_bonus':
        victim.kw_next_cast_bonus = max(victim.kw_next_cast_bonus, fx[1])
        return True
    if kind == 'echo':
        dealt = _echo(battle, owner, victim, ctx.get('lost', 0) * fx[1], t, None)
        totals['damage'] += dealt or 0
        return bool(dealt)
    if kind == 'echo_next':
        victim.kw_echo_next = max(victim.kw_echo_next, fx[1])
        return True
    if kind == 'beacon':
        victim.kw_beacon = (owner.team, t + fx[1], owner.kw_sig_key)
        return True
    if kind == 'reflect':
        victim.kw_reflect = (fx[1], t + fx[2], owner.idx)
        return True
    if kind == 'multihit':
        _, ratio, hits, mark = fx[:4]
        done = False
        for _ in range(hits):
            if not victim.alive:
                break
            dealt = _indirect(battle, owner, victim, ctx.get('lost', 0) * ratio, t)
            totals['damage'] += dealt or 0
            done = add_marks(battle, owner, victim, mark, 1, t) or dealt or done
        return bool(done)
    if kind == 'execute':
        remaining = victim.hp
        _indirect(battle, owner, victim, victim.hp + max(victim.shield, 0) + 1, t)
        totals['damage'] += remaining
        return True
    raise KeyError(kind)


def _sig_start(battle, t, **_):
    for owner in _sig_owners(battle, 'start'):
        _sig_fire(battle, owner, {}, t)


def _sig_cast(battle, unit, t, cast_index, **_):
    if _sig_on(unit, 'cast') and unit.alive:
        _sig_fire(battle, unit, {}, t)


def _sig_primary(battle, unit, target, t, cast_index, lost_hp, move, **_):
    if _sig_on(unit, 'cast_hit') and unit.alive and target is not None and lost_hp > 0:
        _sig_fire(battle, unit, {'target': target, 'lost': lost_hp}, t)


def _sig_heal(battle, unit, patient, actual, t, cast_index, **_):
    if _sig_on(unit, 'heal') and unit.alive and actual > 0 and patient.alive:
        _sig_fire(battle, unit, {'patient': patient, 'target': patient}, t, key=patient.idx)


def _sig_energy(battle, unit, recipient, gained, t, cast_index, **_):
    if _sig_on(unit, 'energy') and unit.alive and gained > 0 and recipient is not unit:
        _sig_fire(battle, unit, {'recipient': recipient}, t)


def _sig_basic(battle, unit, target, t, action_index, actual_hp, **_):
    if not _sig_on(unit, 'basic') or not unit.alive or actual_hp <= 0 or not target.alive:
        return
    if _count(unit, 'sig_basic', int(unit.kw_sig['n'])):
        _sig_fire(battle, unit, {'target': target, 'lost': actual_hp, 'basic': True}, t)


def _sig_direct_hit(battle, source, target, actual_hp, t, action_index, move, basic, **_):
    if source is None or source.team == target.team or actual_hp <= 0:
        return
    if _sig_on(source, 'hit') and source.alive:
        _sig_fire(battle, source, {'target': target, 'lost': actual_hp, 'basic': basic}, t, key=target.idx)
    if not target.alive or not getattr(target, 'kw_on', False):
        return
    if _sig_on(target, 'hurt'):
        _sig_fire(battle, target, {'attacker': source, 'target': source}, t, key=source.idx)
    if _sig_on(target, 'low') and not target.kw_sig_low and target.hp <= target.max_hp * target.kw_sig['thr']:
        target.kw_sig_low = True
        _sig_fire(battle, target, {'attacker': source}, t)
    if target.hp <= target.max_hp * .3:
        for owner in _sig_owners(battle, 'ally_low'):
            if (owner.team == target.team and _dist(owner, target) <= 2
                    and target.idx not in owner.kw_sig_seen_low
                    and target.hp <= target.max_hp * owner.kw_sig['thr']):
                owner.kw_sig_seen_low.add(target.idx)
                _sig_fire(battle, owner, {'patient': target, 'target': target}, t)


def _sig_death(battle, unit, killer, t, **_):
    hunt = battle.kw_hunt.get(1 - unit.team) if hasattr(battle, 'kw_hunt') else None
    if hunt and hunt[0] == unit.idx:
        battle.kw_hunt[1 - unit.team] = None
    if killer is not None and killer.team != unit.team and _sig_on(killer, 'kill') and killer.alive:
        _sig_fire(battle, killer, {'target': unit}, t)


def _sig_knock(battle, source, target, origin, t, cast_index, action_index, **_):
    if source is not None and _sig_on(source, 'knock') and source.alive:
        _sig_fire(battle, source, {'target': target}, t)


def _sig_tick(battle, t, **_):
    for owner in _sig_owners(battle, 'tick'):
        if t + EPS >= owner.kw_sig_next and t > 0:
            owner.kw_sig_next = t + owner.kw_sig['n']
            _sig_fire(battle, owner, {}, t)


def _sig_guardian(battle, unit, t):
    for owner in _sig_owners(battle, 'guardian'):
        if owner is unit or owner.team != unit.team or _dist(owner, unit) > 2 or not _sig_ready(owner, t):
            continue
        frac = owner.kw_sig['fx'][0][1]
        unit.hp = 1
        _shield(battle, owner, unit, unit.max_hp * frac, t, 'kw_sig')
        owner.hp = max(1, owner.hp - int(owner.max_hp * frac))
        battle._emit_state(owner, t)
        battle._emit_state(unit, t)
        _sig_spend(owner, t)
        _book(battle, owner, unit, owner.kw_sig_key, t, 'shield', int(unit.max_hp * frac))
        return True
    return False


def _sig_factors(battle, attacker, target, move, t):
    rows = []
    hunt = getattr(battle, 'kw_hunt', {}).get(attacker.team)
    if hunt and hunt[0] == target.idx:
        owner = next((u for u in battle.units if u.team == attacker.team and _sig_on(u, 'start')
                      and u.kw_sig['fx'][0][0] == 'hunt'), None)
        rows.append((attacker.team, 'keyword', owner.kw_sig_key if owner else 'sig:hunt', 1. + hunt[1]))
    spec = getattr(attacker, 'kw_sig', None)
    if spec is not None and spec['on'] == 'passive' and move is not None:
        fx = spec['fx'][0]
        if fx[0] == 'reap' and target.hp < target.max_hp * .5:
            rows.append((attacker.team, 'keyword', attacker.kw_sig_key, 1. + fx[1]))
        if fx[0] == 'pierce':
            rows.append((attacker.team, 'keyword', attacker.kw_sig_key, 1. + fx[1]))
    spec = getattr(target, 'kw_sig', None)
    if (spec is not None and spec['on'] == 'passive' and spec['fx'][0][0] == 'multiscale'
            and not target.kw_sig_scale_used and target.hp >= target.max_hp):
        target.kw_sig_scale_used = True
        rows.append((target.team, 'keyword', target.kw_sig_key, .5))
    return rows
