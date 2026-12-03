"""arena_v4 build engines (docs/84): a rare condition, units that make it, units that cash it in.

First version: 撞墙 (rock walls + collisions), 雨天 and 晴天 (weather windows made by
native casts, attribute gains for matching types).

* Walls: a maker's native hit (and every second basic hit) raises a rock wall next to its
  target, behind it when that cell is free.  Walls block movement and knockback for both
  teams.  Impact units deal more damage to enemies standing next to a wall (贴墙), and a
  knockback stopped by a wall, the board edge or another unit is a collision: damage + stun.
* Weather: a maker's native cast opens a 6 s rain / sun window through arena_weather.
  Weather is shared by both teams.  A new weather cannot be replaced during its first
  4 s (the opposing request waits), the same weather extends the window, and the
  attribute gains linger 2 s after the weather ends.

Everything here is arena_v4 only and deterministic (no RNG draws).
"""
EPS = 1e-9

# ------------------------------------------------------------------ data
WALL_SECONDS, WALL_HITS, WALL_COOLDOWN, WALLS_PER_TEAM = 10., 2, 0., 3
PINNED_BONUS = .70          # impact units vs enemies next to a wall
WALL_BASICS = 2             # makers also raise a wall on every second basic hit
COLLISION = {'wall': (.18, 1.), 'edge': (.06, .4), 'unit': (.06, .4)}   # max-HP fraction, stun seconds
COLLISION_COOLDOWN = 2.     # per target
WEATHER_SECONDS, WEATHER_PROTECT, AFTERGLOW = 6., 4., 2.
SUN_SECONDS = 9.                  # sun makers' window (rain makers use WEATHER_SECONDS)
RAIN_HASTE, SUN_HASTE = .20, .35
RAIN_MARKS, SUN_MARKS = 1, 2      # extra shock (electric, rain) / burn (fire, sun) stacks per application

# final species -> what its native skill provides
WALL_MAKERS = (76, 208, 248)          # 隆隆岩, 大钢蛇, 班基拉斯
WEATHER_MAKERS = {272: 'rain', 130: 'rain', 9: 'rain',      # 乐天河童, 暴鲤龙, 水箭龟（接入路线 3★）
                  196: 'sun', 59: 'sun', 154: 'sun'}        # 太阳伊布, 风速狗, 大竺葵
ROUTE_ONLY = {9: 'trait_rain_dish'}   # makers that need a route grant (piece.v4_trait)

ENGINES = {
    'wall': {'name': '撞墙', 'provide': '岩墙', 'need': '击退',
             'rule': '贴墙：敌人与岩墙相邻时，带〔冲击〕词条的单位对它伤害 +70%。'
                     '击退被岩墙、边界或单位挡住时发生碰撞：岩墙 18% 最大生命伤害并眩晕 1 秒，'
                     '边界或单位 6% 并眩晕 0.4 秒（同一目标 2 秒一次）。岩墙持续 10 秒，被撞 2 次后碎裂，双方都能利用。',
             'make': '本命命中或每第 2 次普攻命中：在目标身后（被占则在侧面）立一格岩墙，每队最多 3 格',
             'counter': '不要背靠岩墙或队友站位；远离边路；厚底靴免疫碰撞伤害'},
    'rain': {'name': '雨天', 'provide': '下雨', 'need': '水 / 电系',
             'rule': '雨天（全场共享）：水系攻速 +20%，远程水系射程 +1；电系施加的〔感电〕+1 层。'
                     '另有水、电系伤害 +10%，火系 −8%，水系每 5 秒回复 3% 生命。',
             'make': '施放本命后下雨 6 秒', 'counter': '放晴抢天气；对手的水、电系同样受益'},
    'sun': {'name': '晴天', 'provide': '放晴', 'need': '草 / 火系',
            'rule': '晴天（全场共享）：草系攻速 +35%；火系施加的〔灼烧〕+2 层。'
                    '另有火、草系伤害 +10%，水系 −8%，草系每 5 秒获得 15 能量。',
            'make': '施放本命后放晴 9 秒', 'counter': '求雨抢天气；对手的草、火系同样受益'},
}
WEATHER_RULE = ('天气全场共享。新天气生效后的前 4 秒不会被相反天气覆盖（对方的请求顺延）；'
                '相同天气会延长时间；天气结束后属性增益再保留 2 秒。')
NEED_TYPES = {'rain': ('WATER', 'ELECTRIC'), 'sun': ('GRASS', 'FIRE')}


# ------------------------------------------------------------------ teaching machines (docs/84 §10)
# In arena_v4 a teaching machine gives its carrier a keyword (it counts for axis resonance and
# reactions like an item does), its hits lay matching marks, and four machines fill an engine
# role, so any compatible Pokémon can stand in for a missing maker or cash-in unit.
TECHNIQUE_KEYWORDS = {
    'thunderbolt': 'shock', 'thunder': 'shock', 'ice_beam': 'frost', 'toxic': 'toxin',
    'earthquake': 'impact', 'roar': 'impact', 'stealth_rock': 'field', 'rapid_spin': 'field',
    'taunt': 'control', 'sleep_powder': 'control', 'protect': 'shield', 'helping_hand': 'charge',
    'heal_bell': 'heal', 'rest': 'heal', 'cut': 'combo', 'surf': 'spread',
    'rain_dance': 'charge', 'sunny_day': 'burn',
}
TECHNIQUE_MARKS = {'thunderbolt': ('shock', 2), 'thunder': ('shock', 3), 'ice_beam': ('frost', 2),
                   'toxic': ('toxin', 3)}
TECHNIQUE_TAGS = {'stealth_rock': {'provides': ('wall',)}, 'rain_dance': {'provides': ('rain',)},
                  'sunny_day': {'provides': ('sun',)}, 'roar': {'needs': ('wall',)},
                  'earthquake': {'needs': ('wall',)}, 'thunder': {'needs': ('rain',)}}
TECHNIQUE_NOTES = {'stealth_rock': '同时在目标身后立一格岩墙', 'roar': '击退被挡住时发生碰撞',
                   'rain_dance': '任何学会的宝可梦都能当下雨的制造者', 'sunny_day': '任何学会的宝可梦都能当放晴的制造者'}


def technique_view(key):
    """arena_v4 extras of one teaching machine: keyword, marks, engine tags and one summary line."""
    import arena_keywords as kw
    word = TECHNIQUE_KEYWORDS.get(key)
    if word is None:
        return None
    spec = kw.KEYWORDS[word]
    axis = kw.AXES[spec['axis']]
    tags = TECHNIQUE_TAGS.get(key, {})
    parts = [f"携带者获得〔{spec['name']}〕词条（计入{axis['name']}流派，可参与反应）"]
    if key in TECHNIQUE_MARKS:
        mark, n = TECHNIQUE_MARKS[key]
        parts.append(f"命中叠 {n} 层〔{kw.KEYWORDS[mark]['name']}〕")
    for engine in tags.get('provides', ()):
        parts.append(f"提供 · {ENGINES[engine]['provide']}")
    for engine in tags.get('needs', ()):
        parts.append(f"吃 · {ENGINES[engine]['name']}")
    if key in TECHNIQUE_NOTES:
        parts.append(TECHNIQUE_NOTES[key])
    return {'keyword': word, 'keyword_name': spec['name'], 'axis': spec['axis'], 'axis_name': axis['name'],
            'color': axis['color'], 'provides': [ENGINES[e]['provide'] for e in tags.get('provides', ())],
            'needs': [ENGINES[e]['name'] for e in tags.get('needs', ())], 'link': '；'.join(parts) + '。'}


def technique_hit(battle, unit, victim, key, t):
    """Marks laid by a teaching-machine hit (arena_v4)."""
    if not on(battle) or key not in TECHNIQUE_MARKS or not victim.alive or not unit.alive:
        return 0
    import arena_v3
    mark, n = TECHNIQUE_MARKS[key]
    return arena_v3.add_marks(battle, unit, victim, mark, n, t)


def on(battle):
    return getattr(battle, 'ruleset', None) == 'arena_v4' and getattr(battle, 'keywords', False)


def _final(unit):
    import arena_v3
    return arena_v3._final_of(unit.piece)


def _types(unit):
    return getattr(unit.piece, 'types', ()) or ()


# ------------------------------------------------------------------ tags (UI / dex / plans)
def tags(final, types=()):
    """{'provides': [engine ids], 'needs': [engine ids]} for one route final."""
    import arena_keywords as kw
    provides = (['wall'] if final in WALL_MAKERS else []) + \
        ([WEATHER_MAKERS[final]] if final in WEATHER_MAKERS else [])
    needs = []
    if final in kw.FAMILY_AXES and 'impact' in kw.FAMILY_AXES[final]:
        needs.append('wall')
    needs += [key for key, wanted in NEED_TYPES.items() if set(types) & set(wanted)]
    return {'provides': provides, 'needs': needs}


def tag_view(final, types=()):
    row = tags(final, types)
    note = '（接入路线 3★）' if final in ROUTE_ONLY else ''
    return {'provides': [{'id': k, 'name': ENGINES[k]['provide'] + note, 'engine': ENGINES[k]['name'],
                          'text': ENGINES[k]['make']} for k in row['provides']],
            'needs': [{'id': k, 'name': ENGINES[k]['name'], 'text': ENGINES[k]['rule']} for k in row['needs']]}


def roster_state(pieces):
    """{engine: {'makers': n, 'users': n}} over (final, types, technique) rows (bots, hints)."""
    out = {key: {'makers': 0, 'users': 0} for key in ENGINES}
    for final, types, technique in pieces:
        row = tags(final, types) if final is not None else {'provides': [], 'needs': []}
        machine = TECHNIQUE_TAGS.get(technique, {})
        for key in ENGINES:
            if (key in row['provides'] and final not in ROUTE_ONLY) or key in machine.get('provides', ()):
                out[key]['makers'] += 1
            elif key in row['needs'] or key in machine.get('needs', ()):
                out[key]['users'] += 1
    return out


def owned_rows(owned_pieces):
    import arena_keywords as kw
    rows = []
    for owned in owned_pieces:
        try:
            final = kw.route_final(owned.piece.species_id, getattr(owned.piece, 'branch_id', None))
        except KeyError:
            final = None
        rows.append((final, tuple(owned.piece.types), getattr(owned, 'technique', None)))
    return rows


def catalog():
    import arena_keywords as kw
    import techniques
    from data import pokedex
    dex = pokedex()
    names = {row['id']: row['name'] for row in techniques.catalog('arena_v4')}
    rows = []
    for key, spec in ENGINES.items():
        makers, users = [], []
        for final in kw.FAMILY_AXES:
            record = dex.species_record(final)
            row = tags(final, record.get('types', ()))
            entry = {'final': final, 'name': record.get('name_zh'), 'cost': kw.route_cost(final)}
            if key in row['provides']:
                makers.append(entry)
            if key in row['needs']:
                users.append(entry)
        machines = {role: [names[k] for k, tag in TECHNIQUE_TAGS.items() if key in tag.get(role, ())]
                    for role in ('provides', 'needs')}
        rows.append({'id': key, **spec, 'maker_machines': machines['provides'], 'user_machines': machines['needs'],
                     'makers': sorted(makers, key=lambda r: (r['cost'], r['final'])),
                     'users': sorted(users, key=lambda r: (r['cost'], r['final']))})
    return {'engines': rows, 'weather_rule': WEATHER_RULE}


# ------------------------------------------------------------------ walls
def walls(battle):
    """{cell: wall} of standing walls (expired ones are dropped by expire())."""
    return getattr(battle, 'rock_walls', None) or {}


def _event(battle, source, target, effect, t, cast_index=None, **details):
    payload = {'cast_index': cast_index, 'event_count': 0, 'source_pos': source.pos,
               'target_pos': target.pos, 'cells': [], **details}
    battle.events.append((t, 'field_effect', source.idx, target.idx, 'rock_wall', effect, payload))
    return payload


def expire(battle, t):
    for cell, wall in list(walls(battle).items()):
        if wall['expires_at'] <= t + EPS:
            _drop(battle, cell, t, 'duration')


def _drop(battle, cell, t, reason):
    wall = battle.rock_walls.pop(cell)
    source = battle.units[wall['source']]
    _event(battle, source, source, 'expire', t, cells=[list(cell)], wall_id=wall['id'], reason=reason)


def place_wall(battle, unit, target, t, cast_index=None):
    """Raise a wall on the cell behind ``target`` (away from ``unit``).  False when that cell is taken."""
    if not on(battle) or not unit.alive or not target.alive:
        return False
    expire(battle, t)
    step = _step(target.pos, unit.pos)
    if step is None or pinned(battle, target):
        return False
    taken = {u.pos for u in battle.units if u.alive} | set(walls(battle))
    # Behind the target first (a knockback then slams into it), else beside it.
    side = (step[1], step[0])
    cell = next((c for c in ((target.pos[0] + dx, target.pos[1] + dy)
                             for dx, dy in (step, side, (-side[0], -side[1])))
                 if 0 <= c[0] < battle.cols and 0 <= c[1] < battle.rows and c not in taken), None)
    if cell is None:
        return False
    if not hasattr(battle, 'rock_walls') or battle.rock_walls is None:
        battle.rock_walls, battle._next_wall_id = {}, 0
    mine = sorted((w for w in battle.rock_walls.values() if w['team'] == unit.team), key=lambda w: w['id'])
    while len(mine) >= WALLS_PER_TEAM:
        _drop(battle, mine.pop(0)['cell'], t, 'replaced')
    battle._next_wall_id += 1
    battle.rock_walls[cell] = {'id': battle._next_wall_id, 'cell': cell, 'team': unit.team, 'source': unit.idx,
                               'expires_at': t + WALL_SECONDS, 'hits': 0}
    _event(battle, unit, target, 'place', t, cast_index, cells=[list(cell)], wall_id=battle._next_wall_id,
           duration=WALL_SECONDS, expires_at=t + WALL_SECONDS)
    battle.fx.ledger.add(unit.team, 'engine', 'wall_place', triggers=1)
    return True


def pinned(battle, unit):
    """贴墙: a rock wall stands on a cell next to ``unit``."""
    cells = walls(battle)
    if not cells:
        return False
    x, y = unit.pos
    return any(cell in cells for cell in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)))


def damage_factors(battle, attacker, target, t):
    """Impact units hit enemies standing next to a rock wall harder."""
    if (attacker.team == target.team or 'impact' not in getattr(attacker, 'kw_keys', ())
            or not pinned(battle, target)):
        return []
    return [(attacker.team, 'engine', 'wall_pinned', 1. + PINNED_BONUS)]


def _step(pos, from_pos):
    dc, dr = pos[0] - from_pos[0], pos[1] - from_pos[1]
    if (dc, dr) == (0, 0):
        return None
    return (0, 1 if dr > 0 else -1) if abs(dr) >= abs(dc) else (1 if dc > 0 else -1, 0)


def collide(battle, source, target, t, cast_index=None):
    """A knockback from ``source`` could not move ``target``: settle the collision.  Returns damage."""
    if (not on(battle) or source is None or not target.alive or source.team == target.team
            or battle._knock_cell(target, source.pos) is not None):
        return 0
    step = _step(target.pos, source.pos)
    if step is None or getattr(target, 'collide_ready_at', 0.) > t + EPS:
        return 0
    expire(battle, t)
    ahead = (target.pos[0] + step[0], target.pos[1] + step[1])
    kind = ('wall' if ahead in walls(battle) else
            'edge' if not (0 <= ahead[0] < battle.cols and 0 <= ahead[1] < battle.rows) else 'unit')
    target.collide_ready_at = t + COLLISION_COOLDOWN
    fraction, stun = COLLISION[kind]
    boots = getattr(target, 'item_key', None) == 'heavy_boots'
    import arena_v3
    dealt = 0 if boots else arena_v3._indirect(battle, source, target, target.max_hp * fraction, t)
    if target.alive:
        arena_v3._stun(battle, target, stun, t)
    label = {'wall': '撞墙', 'edge': '撞边界', 'unit': '撞击'}[kind]
    arena_v3._d()._event(battle, source, target, 'engine_collision_' + kind, t, 'engine', label, 'damage', dealt,
                         team=source.team)
    if kind == 'wall':
        wall = battle.rock_walls[ahead]
        wall['hits'] += 1
        if wall['hits'] >= WALL_HITS:
            _drop(battle, ahead, t, 'broken')
    battle.fx.emit('collision', source=source, target=target, kind=kind, t=t, cast_index=cast_index)
    return dealt


# ------------------------------------------------------------------ weather
def weather_on(battle, kind, t):
    """Is ``kind`` in effect for attribute gains (active, or ended less than AFTERGLOW ago)?"""
    if not on(battle):
        return False
    from arena_weather import active
    if active(battle, t) == kind:
        return True
    return getattr(battle, 'arena_weather_ended', {}).get(kind, -99.) + AFTERGLOW > t + EPS


def tempo(battle, unit, t):
    """Attack-speed multiplier from weather (Battle._action_interval divides by it)."""
    types = _types(unit)
    if 'WATER' in types and weather_on(battle, 'rain', t):
        return 1. + RAIN_HASTE
    if 'GRASS' in types and weather_on(battle, 'sun', t):
        return 1. + SUN_HASTE
    return 1.


def extra_marks(battle, source, key, t):
    """+1 mark stack: electric sources' shock in rain, fire sources' burn in sun."""
    if not on(battle):
        return 0
    types = _types(source)
    if key == 'shock' and 'ELECTRIC' in types and weather_on(battle, 'rain', t):
        battle.fx.ledger.add(source.team, 'engine', 'rain_shock', triggers=1)
        return RAIN_MARKS
    if key == 'burn' and 'FIRE' in types and weather_on(battle, 'sun', t):
        battle.fx.ledger.add(source.team, 'engine', 'sun_burn', triggers=1)
        return SUN_MARKS
    return 0


def _maker_ok(unit, final):
    if getattr(unit.piece, 'engine_off', False):      # lab ablation (sim/engine_lab.py)
        return False
    need = ROUTE_ONLY.get(final)
    return need is None or getattr(unit.piece, 'v4_trait', None) == need


def _on_cast(battle, unit, t, cast_index=None, **_):
    final = _final(unit)
    kind = WEATHER_MAKERS.get(final)
    if kind is None or not unit.alive or not _maker_ok(unit, final):
        return
    from arena_weather import request
    if request(battle, unit, kind, SUN_SECONDS if kind == 'sun' else WEATHER_SECONDS, t, cast_index,
               reason='engine_maker'):
        battle.fx.ledger.add(unit.team, 'engine', kind + '_make', triggers=1)


def _on_primary(battle, unit, target, t, cast_index=None, lost_hp=0, **_):
    if (_final(unit) not in WALL_MAKERS or getattr(unit.piece, 'engine_off', False) or target is None or not target.alive or not unit.alive
            or target.team == unit.team or getattr(unit, 'wall_ready_at', 0.) > t + EPS):
        return
    if place_wall(battle, unit, target, t, cast_index):
        unit.wall_ready_at = t + WALL_COOLDOWN


def _on_basic(battle, unit, target, t, actual_hp=0, **_):
    # Native casts are rare (about one per battle), so makers also raise a wall on every second basic hit.
    if (_final(unit) not in WALL_MAKERS or getattr(unit.piece, 'engine_off', False) or not unit.alive
            or target is None or not target.alive or target.team == unit.team or actual_hp <= 0):
        return
    unit.wall_basics = getattr(unit, 'wall_basics', 0) + 1
    if unit.wall_basics % WALL_BASICS == 0:
        place_wall(battle, unit, target, t)


def _on_tick(battle, t, **_):
    expire(battle, t)
    rain = weather_on(battle, 'rain', t)
    for unit in battle.units:
        if not unit.alive:
            continue
        types = _types(unit)
        # Ranged water units reach one cell further in rain.  The stored expectation lets this
        # coexist with other range modifiers (stage weather resets ranges on its own changes).
        want = rain and 'WATER' in types and getattr(unit, 'wx_base_ranged', False)
        if want and (not unit.wx_range_on or unit.range != unit.wx_range_expected):
            unit.range += 1
            unit.wx_range_on, unit.wx_range_expected = True, unit.range
            battle._emit_state(unit, t)
        elif not want and unit.wx_range_on:
            if unit.range == unit.wx_range_expected:
                unit.range -= 1
                battle._emit_state(unit, t)
            unit.wx_range_on = False


def prepare(battle):
    """Called from arena_v3.prepare for arena_v4 battles."""
    if not on(battle):
        return
    battle.rock_walls, battle._next_wall_id = {}, 0
    battle.arena_weather_ended = {}
    for unit in battle.units:
        unit.wx_base_ranged = unit.range > 1
        unit.wx_range_on, unit.wx_range_expected = False, unit.range
    battle.fx.subscribe('native_cast', _on_cast)
    battle.fx.subscribe('native_primary', _on_primary)
    battle.fx.subscribe('tick', _on_tick)
    battle.fx.subscribe('basic_settled', _on_basic)
