"""Combo amplification model for the keyword build system (docs/77).

A small deterministic *design model* -- not the battle engine.  One carry
fights a cluster of three enemies (primary + two neighbours) for a fixed
horizon.  Cards and items are lists of *components*; the model measures how
much damage-equivalent value a set of parts produces together versus apart.

    synergy = (V(all parts) - V(nothing)) / sum(V(part) - V(nothing))

synergy == 1 is additive, > 1 is "1 + 1 > 2".  Measuring at two horizons
separates multiplicative combos (ratio flat over time) from compounding
ones (ratio keeps climbing: stacks, ramps, loops).

Guard rails modelled here are the same ones docs/77 §5 proposes for battle:
zone caps, a per-hit multiplier cap, proc coefficient with depth limit,
one doubler per event, and a bounded energy loop.
"""
from arena_keywords import ZONES, REACTIONS

DT = .1
HORIZON = 20.
SHORT_HORIZON = 10.
ENEMIES = 3
ENEMY_HP = 30.          # %-max-HP effects scale against this (base hit = 1)
BASE_INTERVAL = .9      # one basic every 0.9 s
BASE_HIT = 1.
CAST_POWER = 3.
CAST_COST = 100.
ENERGY_PER_BASIC = 20.  # first cast after ~5 basics
ENEMY_ENERGY_RATE = 8.  # enemies' own energy per second
ENEMY_CAST_VALUE = 3.   # damage an enemy cast would have dealt (denied = value)
ENEMY_DPS = .6          # each enemy's basic damage per second (control denies it)
SYNERGY_FLOOR = .02     # parts that do ~nothing alone: floor the denominator at 2% of base
STACK_DURATION = 4.     # stacks expire this long after the last application
CONTROL_DR = 1.5        # control immunity after a control ends
PROC_COEF = .5          # derived events apply on-hit / on-cast effects at this ratio
MAX_DEPTH = 2           # derived-of-derived is the deepest allowed
HIT_MULT_CAP = 4.       # final multiplier on a single hit
LOOP_RETURN_MAX = .6    # energy returned per cast <= 60% of the cost
REACTION_COOLDOWN = 1.5
DOT = {'burn': .008, 'toxin': .004}      # share of max HP per stack per second
TOXIN_RAMP = .10                         # +10% per second of continuous poison
STACK_CAPS = {'burn': 6, 'toxin': 8, 'shock': 3, 'frost': 4}


class _Target:
    def __init__(self, idx):
        self.idx = idx
        self.stacks = {k: 0. for k in STACK_CAPS}
        self.first = {k: None for k in STACK_CAPS}
        self.last = {k: -99. for k in STACK_CAPS}
        self.hit_cd = {}
        self.control_until = -1.
        self.control_immune = -1.
        self.frozen_until = -1.
        self.exposed_until = -1.
        self.exposed = 0.
        self.energy = 0.
        self.reaction_ready = {}
        self.focus_hits = 0


class Model:
    """Run one configuration.  ``parts`` is a list of component lists."""

    def __init__(self, parts, horizon=HORIZON, scenario=None):
        self.horizon = horizon
        self.scenario = dict(scenario or {})
        self.c = {}
        doublers = []
        for part in parts:
            for comp in part:
                kind = comp['kind']
                if kind == 'doubler_cast':
                    doublers.append(comp)
                    continue
                self.c.setdefault(kind, []).append(comp)
        # One doubler per event: the strongest wins, the rest do nothing.
        self.doubler = max(doublers, key=lambda d: d['ratio']) if doublers else None
        self.reactions = {comp['id'] for comp in self.c.get('reaction', ())}
        self.targets = [_Target(i) for i in range(ENEMIES)]
        self.t = 0.
        self.energy = 0.
        self.overflow = 0.
        self.resonance_echo = 0.
        self.shield = 0.
        self.basics = 0
        self.value = {'direct': 0., 'dot': 0., 'reaction': 0., 'reflect': 0., 'absorbed': 0., 'denied': 0.}
        self.events = {'casts': 0, 'echoes': 0, 'reactions': {}, 'controls': 0, 'doubled': 0}

    # ---------------------------------------------------------------- helpers
    def _sum(self, kind, key='bonus'):
        return sum(comp.get(key, 0.) for comp in self.c.get(kind, ()))

    def _has(self, kind):
        return bool(self.c.get(kind))

    def _cap(self, kind, key):
        return STACK_CAPS[key] + sum(comp['extra'] for comp in self.c.get('stack_cap', ())
                                     if comp['key'] == key)

    def _controlled(self, tg):
        return self.t < tg.control_until

    def _status(self, tg, status):
        if status in STACK_CAPS:
            return tg.stacks[status] > 0
        if status == 'control':
            return self._controlled(tg)
        if status == 'frozen':
            return self.t < tg.frozen_until
        if status == 'exposed':
            return self.t < tg.exposed_until
        if status == 'low_energy':
            return tg.energy < 30
        raise KeyError(status)

    def _zones(self, tg, is_cast):
        z = {name: 0. for name in ZONES}
        z['power'] += self._sum('power')
        if is_cast:
            z['power'] += self._sum('cast_power')
            if self.overflow:
                z['power'] += self.overflow
        for comp in self.c.get('cond', ()):
            if self._status(tg, comp['status']):
                if 'per_stack' in comp:
                    z['conditional'] += min(comp.get('cap', 9.), comp['per_stack'] * tg.stacks[comp['status']])
                else:
                    z['conditional'] += comp['bonus']
        for comp in self.c.get('focus', ()):
            z['conditional'] += min(comp['cap'], comp['per_hit'] * tg.focus_hits)
        if self.t < tg.exposed_until:
            z['exposed'] += tg.exposed
        if 'execution' in self.reactions and self._status(tg, 'exposed') and self._controlled(tg):
            z['execute'] += REACTIONS['execution']['params']['bonus']
            self._count_reaction('execution')
        mult = 1.
        for name, value in z.items():
            cap = ZONES[name]['cap']
            if cap is not None:
                value = min(value, cap)
            mult *= 1. + value
        return min(mult, HIT_MULT_CAP)

    def _count_reaction(self, rid):
        self.events['reactions'][rid] = self.events['reactions'].get(rid, 0) + 1

    def _others(self, tg, n):
        return [o for o in self.targets if o is not tg][:n]

    # ---------------------------------------------------------------- statuses
    def _add_stacks(self, tg, key, amount):
        if amount <= 0:
            return
        if tg.stacks[key] <= 0:
            tg.first[key] = self.t
        amount += sum(comp['extra'] for comp in self.c.get('stack_bonus', ()) if comp['key'] == key)
        for comp in self.c.get('compound', ()):
            if comp['key'] == key and tg.stacks[key] >= comp['threshold']:
                amount += comp['extra']
        tg.stacks[key] = min(self._cap(None, key), tg.stacks[key] + amount)
        tg.last[key] = self.t
        threshold = STACK_CAPS[key] if key in ('shock', 'frost') else None
        for comp in self.c.get('threshold', ()):
            if comp['key'] == key:
                threshold = comp['at']
        if key == 'shock' and tg.stacks[key] >= threshold:
            tg.stacks[key] = 0.
            if 'overload' in self.reactions and tg.energy >= REACTIONS['overload']['params']['min_energy']:
                self._drain(tg, REACTIONS['overload']['params']['energy'])
                self._count_reaction('overload')
            self._control(tg, 1.2)
        if key == 'frost' and tg.stacks[key] >= threshold:
            tg.stacks[key] = 0.
            if self._control(tg, 1.):
                tg.frozen_until = self.t + 1.
        for comp in self.c.get('detonate', ()):
            if comp['key'] == key and tg.stacks[key] >= comp['at']:
                dmg = tg.stacks[key] * comp['per_stack'] * ENEMY_HP
                tg.stacks[key] = 0.
                self.value['reaction'] += dmg
                self._count_reaction('detonate_' + key)
        if 'blaze_toxin' in self.reactions:
            need = REACTIONS['blaze_toxin']['params']['min']
            if (tg.stacks['burn'] >= need and tg.stacks['toxin'] >= need
                    and self.t >= tg.reaction_ready.get('blaze_toxin', 0.)):
                total = tg.stacks['burn'] + tg.stacks['toxin']
                dmg = total * REACTIONS['blaze_toxin']['params']['per_stack'] * ENEMY_HP
                self.value['reaction'] += dmg * ENEMIES  # target + both neighbours
                tg.stacks['burn'] = tg.stacks['toxin'] = 0.
                tg.reaction_ready['blaze_toxin'] = self.t + REACTION_COOLDOWN
                self._count_reaction('blaze_toxin')

    def _control(self, tg, duration):
        if self.t < tg.control_immune or self._controlled(tg):
            return False
        duration *= 1. + self._sum('control_duration', 'ratio')
        tg.control_until = self.t + duration
        tg.control_immune = tg.control_until + CONTROL_DR
        self.events['controls'] += 1
        return True

    def _expose(self, tg, bonus, duration):
        if bonus >= tg.exposed or self.t >= tg.exposed_until:
            tg.exposed = max(bonus, tg.exposed if self.t < tg.exposed_until else 0.)
            tg.exposed_until = max(tg.exposed_until, self.t + duration)

    def _drain(self, tg, amount):
        taken = min(tg.energy, amount)
        tg.energy -= taken
        self.value['denied'] += taken / CAST_COST * ENEMY_CAST_VALUE
        self._gain_energy(taken / 2.)

    def _gain_energy(self, amount):
        self.energy += amount
        if self.energy > CAST_COST:
            spill = self.energy - CAST_COST
            self.energy = CAST_COST
            for comp in self.c.get('overflow_power', ()):
                self.overflow = min(comp['cap'], self.overflow + spill * comp['per_energy'])
            if 'resonance' in self.reactions and spill > 0:
                self.resonance_echo = REACTIONS['resonance']['params']['echo']
                self._count_reaction('resonance')

    # ---------------------------------------------------------------- actions
    def _on_hit(self, tg, coef, depth, basic):
        """On-hit components; ``coef`` < 1 for derived hits."""
        for comp in self.c.get('stack_on_hit', ()):
            every = comp.get('every', 0.)
            key = ('hit', comp['key'], id(comp))
            if every and self.t < tg.hit_cd.get(key, -1.):
                continue
            tg.hit_cd[key] = self.t + every
            self._add_stacks(tg, comp['key'], comp['stacks'] * coef)
        for comp in self.c.get('drain_on_hit', ()):
            key = ('drain', id(comp))
            if self.t >= tg.hit_cd.get(key, -1.):
                tg.hit_cd[key] = self.t + comp.get('every', 0.)
                self._drain(tg, comp['energy'] * coef)
        tg.focus_hits += 1

    def _direct(self, tg, base, is_cast, depth=0, coef=1., basic=False):
        dmg = base * self._zones(tg, is_cast)
        if 'shatter' in self.reactions and self.t < tg.frozen_until and self._knock_pending:
            dmg += REACTIONS['shatter']['params']['damage'] * ENEMY_HP
            tg.frozen_until = tg.control_until = self.t
            self._count_reaction('shatter')
        self.value['direct'] += dmg
        self._on_hit(tg, coef, depth, basic)
        return dmg

    def _spread(self, tg, base, is_cast, depth, coef):
        for comp in self.c.get('spread', ()):
            if comp.get('on', 'both') not in ('both', 'cast' if is_cast else 'basic'):
                continue
            chain = self.c.get('chain_triggers')
            side_coef = coef * (chain[0]['coefficient'] if chain else 0.)
            for other in self._others(tg, comp['targets']):
                dmg = base * comp['ratio'] * self._zones(other, is_cast)
                self.value['direct'] += dmg
                if side_coef:
                    self._on_hit(other, side_coef, depth + 1, False)

    def _basic(self):
        tg = self.targets[0]
        self.basics += 1
        self._knock_pending = any(self.basics % comp['nth'] == 0 for comp in self.c.get('knockback', ()))
        self._direct(tg, BASE_HIT, False, basic=True)
        self._spread(tg, BASE_HIT, False, 0, 1.)
        for comp in self.c.get('combo', ()):
            if self.basics % comp['nth'] == 0:
                chain = self.c.get('chain_triggers')
                coef = chain[0]['coefficient'] if chain else 0.
                dmg = BASE_HIT * comp['ratio'] * self._zones(tg, False)
                self.value['direct'] += dmg
                if coef:
                    self._on_hit(tg, coef, 1, False)
                if 'venom_flurry' in self.reactions:
                    self._add_stacks(tg, 'toxin', REACTIONS['venom_flurry']['params']['stacks'])
                    self._count_reaction('venom_flurry')
        self._knock_pending = False
        self._gain_energy(ENERGY_PER_BASIC)

    def _cast(self, ratio=1., depth=0):
        tg = self.targets[0]
        coef = PROC_COEF ** depth
        self._direct(tg, CAST_POWER * ratio, True, depth, coef)
        self._spread(tg, CAST_POWER * ratio, True, depth, coef)
        for comp in self.c.get('stack_on_cast', ()):
            for victim in [tg] + self._others(tg, comp.get('targets', 1) - 1):
                self._add_stacks(victim, comp['key'], comp['stacks'] * coef)
        for comp in self.c.get('exposed_on_cast', ()):
            for victim in [tg] + self._others(tg, comp.get('targets', 1) - 1):
                self._expose(victim, comp['bonus'], comp['duration'])
        for comp in self.c.get('control_on_cast', ()):
            self._control(tg, comp['duration'] * coef)
        for comp in self.c.get('shield_on_cast', ()):
            self.shield += comp['amount'] * coef
        if depth < MAX_DEPTH:
            echo = self._sum('echo', 'ratio') + (self.resonance_echo if depth == 0 else 0.)
            if depth == 0:
                self.resonance_echo = 0.
            if echo > 0:
                self.events['echoes'] += 1
                for comp in self.c.get('echo_return', ()):
                    self._gain_energy(comp['energy'])
                self._cast(ratio * echo, depth + 1)
            if depth == 0 and self.doubler:
                self.events['doubled'] += 1
                self._cast(ratio * self.doubler['ratio'], depth + 1)

    def _start_cast(self):
        self.energy -= CAST_COST
        self.events['casts'] += 1
        self._cast()
        self.overflow = 0.
        returned = min(self._sum('charge_return', 'energy'), LOOP_RETURN_MAX * CAST_COST)
        self._gain_energy(returned)

    # ---------------------------------------------------------------- loop
    def _tick_targets(self):
        for tg in self.targets:
            if self._controlled(tg):
                self.value['denied'] += ENEMY_DPS * DT
                continue
            tg.energy += ENEMY_ENERGY_RATE * DT
            if tg.energy >= CAST_COST:
                tg.energy = 0.
            for key, share in DOT.items():
                if tg.stacks[key] <= 0:
                    continue
                if self.t - tg.last[key] > STACK_DURATION:
                    tg.stacks[key] = 0.
                    tg.first[key] = None
                    continue
                mult = 1.
                if key == 'toxin':
                    ramp = TOXIN_RAMP * (1. + sum(c['ratio'] for c in self.c.get('ramp', ())))
                    mult += ramp * (self.t - tg.first[key])
                self.value['dot'] += tg.stacks[key] * share * ENEMY_HP * mult * DT
            for key in ('shock', 'frost'):
                if tg.stacks[key] > 0 and self.t - tg.last[key] > STACK_DURATION:
                    tg.stacks[key] = 0.

    def _tick_defense(self):
        incoming = self.scenario.get('incoming', 0.) * DT
        if not incoming:
            return
        if self._has('taunt'):
            incoming *= 1. + self._sum('taunt', 'ratio')
        absorbed = min(self.shield, incoming)
        self.shield -= absorbed
        self.value['absorbed'] += absorbed
        reflect = self._sum('reflect', 'ratio') * incoming
        if 'shield_bash' in self.reactions:
            reflect += absorbed * REACTIONS['shield_bash']['params']['reflect']
            if absorbed:
                self._count_reaction('shield_bash')
        if self._has('retaliate_double') and self._has('taunt'):
            reflect *= 2.
        self.value['reflect'] += reflect

    def _tick_allies(self):
        """Teammates' periodic effects on the primary target (team 铺 → carry 收)."""
        for comp in self.c.get('ally', ()):
            every = comp['every']
            if int(round(self.t / DT)) % int(round(every / DT)):
                continue
            tg = self.targets[0]
            effect = comp['effect']
            if effect == 'expose':
                self._expose(tg, comp['bonus'], comp['duration'])
            elif effect == 'control':
                self._control(tg, comp['duration'])
            elif effect == 'stacks':
                for victim in [tg] + self._others(tg, comp.get('targets', 1) - 1):
                    self._add_stacks(victim, comp['key'], comp['stacks'])
            elif effect == 'energy':
                self._gain_energy(comp['amount'])
            else:
                raise KeyError(effect)

    def run(self):
        self._knock_pending = False
        next_action = BASE_INTERVAL
        steps = int(round(self.horizon / DT))
        for step in range(1, steps + 1):
            self.t = step * DT
            self._gain_energy(self._sum('ally_charge', 'rate') * DT)
            self._tick_allies()
            self._tick_targets()
            self._tick_defense()
            if self.t + 1e-9 >= next_action:
                if self.energy >= CAST_COST:
                    self._start_cast()
                else:
                    self._basic()
                next_action += BASE_INTERVAL
        return self

    @property
    def total(self):
        return sum(self.value.values())


def value(parts, horizon=HORIZON, scenario=None):
    return Model(parts, horizon, scenario).run().total


def synergy(parts, horizon=HORIZON, scenario=None):
    """(all - none) / sum(part - none).

    Pure consumers do nothing alone, so the denominator is floored at
    SYNERGY_FLOOR x base to keep the ratio finite and comparable.
    """
    base = value([], horizon, scenario)
    together = value(parts, horizon, scenario) - base
    apart = sum(max(0., value([part], horizon, scenario) - base) for part in parts)
    return together / max(apart, SYNERGY_FLOOR * base)


def analyse(combo):
    parts = [part['components'] for part in combo['parts']]
    scenario = combo.get('scenario')
    base = value([], scenario=scenario)
    model = Model(parts, scenario=scenario).run()
    long_s, short_s = synergy(parts, scenario=scenario), synergy(parts, SHORT_HORIZON, scenario)
    growth = long_s / short_s if short_s > 0 else 1.
    if long_s <= 1.05:
        shape = 'additive'
    elif growth > 1.10:
        shape = 'compounding'
    else:
        shape = 'multiplicative'
    return {'id': combo['id'], 'name': combo['name'], 'synergy': round(long_s, 2),
            'synergy_short': round(short_s, 2), 'growth': round(growth, 2), 'shape': shape,
            'amplification': round(model.total / base, 2),
            'parts_alone': [round(value([p], scenario=scenario) / base, 2) for p in parts],
            'value': {k: round(v, 1) for k, v in model.value.items()},
            'reactions': dict(model.events['reactions']), 'expect': combo['expect']}


# ------------------------------------------------------------------ component shorthands
def _c(kind, **params):
    return dict(kind=kind, **params)


def _part(name, *components):
    return {'name': name, 'components': list(components)}


# ------------------------------------------------------------------ combo catalog
# ``expect``: the amplification shape the design intends (docs/77 §4).  Tests
# assert the model agrees, so changing a number that breaks a combo's shape
# is visible.
COMBOS = [
    dict(id='same_zone', name='反例·同区堆叠', expect='additive',
         idea='三件无条件增伤都在威力区，只能相加，还会撞上 60% 上限',
         parts=[_part('力量头带', _c('power', bonus=.2)),
                _part('踢势', _c('power', bonus=.2)),
                _part('强化', _c('power', bonus=.2))]),
    dict(id='three_zones', name='三区集火', expect='multiplicative',
         idea='破绽（易伤区）× 控制追击（条件区）× 处刑（处刑区）：三个乘区相乘',
         parts=[_part('凯罗斯（队友）·破甲夹击', _c('ally', effect='expose', every=3., bonus=.12, duration=4.)),
                _part('蔓藤怪（队友）·缠根之域', _c('ally', effect='control', every=3., duration=1.5)),
                _part('赫拉克罗斯·控制追击', _c('cond', status='control', bonus=.25)),
                _part('处刑反应', _c('reaction', id='execution'))]),
    dict(id='combo_burn', name='连击叠灼', expect='multiplicative',
         idea='连击追打 × 每击叠层 × 满层引燃：次数区乘层数区；引燃清层，所以是循环而不是无限复利',
         parts=[_part('火焰鸡·连击', _c('combo', nth=2, ratio=.5)),
                _part('火焰宝珠', _c('stack_on_hit', key='burn', stacks=1)),
                _part('乱舞（3★）', _c('chain_triggers', coefficient=.5)),
                _part('烈焰风暴（3★）', _c('stack_cap', key='burn', extra=4),
                      _c('compound', key='burn', threshold=3, extra=1),
                      _c('detonate', key='burn', at=10, per_stack=.024))]),
    dict(id='spread_toxin', name='扩散传毒', expect='compounding',
         idea='扩散把每次叠层复制到 3 个目标，腐蚀按层数增伤：目标数 × 层数 × 斜坡',
         parts=[_part('毒刺水母·毒潮屏障', _c('spread', targets=2, ratio=.4)),
                _part('剧毒宝珠', _c('stack_on_hit', key='toxin', stacks=1)),
                _part('洪流（3★）', _c('chain_triggers', coefficient=.5)),
                _part('腐蚀（3★）', _c('cond', status='toxin', per_stack=.03, cap=.24))]),
    dict(id='echo_chain', name='回响施法链', expect='multiplicative',
         idea='回响重放本命，重放也会铺层和返能（触发系数 0.5、深度 ≤2）',
         parts=[_part('太阳伊布·回声', _c('echo', ratio=.30)),
                _part('火伊布·施法铺灼', _c('stack_on_cast', key='burn', stacks=3, targets=3)),
                _part('借火（3★）', _c('cond', status='burn', per_stack=.04, cap=.24)),
                _part('和鸣（3★）', _c('echo_return', energy=10))]),
    dict(id='energy_loop', name='能量闭环', expect='compounding',
         idea='队友充能 + 施法返能 + 溢能转伤害 + 共振回响：有界的几何级数（回报率 ≤60%）',
         parts=[_part('雷伊布·雷霆接力', _c('ally_charge', rate=6.)),
                _part('心灵水晶', _c('charge_return', energy=20)),
                _part('溢能（3★）', _c('overflow_power', per_energy=.01, cap=.30)),
                _part('宝石海星·共振', _c('reaction', id='resonance'))]),
    dict(id='drain_swing', name='掠能剪刀差', expect='multiplicative',
         idea='掠能同时加快自己、拖慢敌人；过载在感电满层时再掠一次，饥饿兑现低能量',
         parts=[_part('黑暗鸦·窃能', _c('drain_on_hit', energy=8, every=1.)),
                _part('静电手套', _c('stack_on_hit', key='shock', stacks=1)),
                _part('过载反应', _c('reaction', id='overload')),
                _part('饥饿（3★）', _c('cond', status='low_energy', bonus=.20))]),
    dict(id='shield_bash', name='盾反壁垒', expect='multiplicative',
         idea='嘲讽把伤害拉到自己身上，护盾吸收的部分按盾反转成伤害，以牙还牙再翻倍',
         scenario={'incoming': 1.5},
         parts=[_part('挑衅铃', _c('taunt', ratio=.6)),
                _part('沙奈朵·护持', _c('shield_on_cast', amount=6.)),
                _part('荆甲', _c('reflect', ratio=.10)),
                _part('盾反反应 + 以牙还牙', _c('reaction', id='shield_bash'),
                      _c('retaliate_double'))]),
    dict(id='toxin_ramp', name='剧毒斜坡', expect='compounding',
         idea='剧毒伤害随持续时间爬升，叠层 × 时间 ≈ 平方增长；上限与净化是天然刹车',
         parts=[_part('尼多王·淬毒', _c('stack_on_hit', key='toxin', stacks=1)),
                _part('毒素浓缩', _c('ramp', ratio=.5)),
                _part('毒 6 断点', _c('stack_cap', key='toxin', extra=3)),
                _part('腐蚀（3★）', _c('cond', status='toxin', per_stack=.03, cap=.24))]),
    dict(id='blaze_toxin', name='爆燃', expect='multiplicative',
         idea='两种异常各自线性，凑齐阈值后一次结算两者层数和，并波及邻格',
         parts=[_part('喷火龙·灼烧', _c('stack_on_hit', key='burn', stacks=1)),
                _part('千针鱼·剧毒', _c('stack_on_hit', key='toxin', stacks=1)),
                _part('爆燃反应', _c('reaction', id='blaze_toxin'))]),
    dict(id='doubler', name='双重施法（倍增器）', expect='multiplicative',
         idea='倍增器让一次施法的所有「施法后」词条再来一遍；同一事件只吃一个倍增器',
         parts=[_part('超梦·双重施法', _c('doubler_cast', ratio=.6)),
                _part('施法铺灼', _c('stack_on_cast', key='burn', stacks=2, targets=3)),
                _part('施法破绽', _c('exposed_on_cast', bonus=.12, duration=3., targets=3)),
                _part('借火', _c('cond', status='burn', per_stack=.04, cap=.24))]),
    dict(id='shatter', name='碎冰冲击', expect='multiplicative',
         idea='寒霜叠满冰冻，下一次击退打碎冰块：两条轴的事件对上才结算',
         parts=[_part('迷唇姐·霜触', _c('stack_on_hit', key='frost', stacks=1)),
                _part('冲击护手', _c('knockback', nth=2)),
                _part('碎冰反应', _c('reaction', id='shatter'))]),
]


def report():
    return [analyse(combo) for combo in COMBOS]


def main():
    base = value([])
    print(f'基线 {base:.1f}（{HORIZON:g} 秒，1 名主 C 对 {ENEMIES} 名聚集敌人）')
    print('组合            协同(20s) 协同(10s) 增长 形态           总放大  各部件单独')
    for row in report():
        print(f"{row['name']:<14} {row['synergy']:>8} {row['synergy_short']:>8} {row['growth']:>5} "
              f"{row['shape']:<15} {row['amplification']:>6}  {row['parts_alone']}  {row['reactions']}")


if __name__ == '__main__':
    main()
