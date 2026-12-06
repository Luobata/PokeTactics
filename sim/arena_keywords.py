"""Mechanism keyword vocabulary for the arena_v3 build system (docs/76, docs/77).

This module is the *mechanism layer only*: vocabulary, per-family keyword
pools, reactions, axis resonance, annotations of every existing arena source,
and coverage reports.  Nothing here is imported by combat, sessions or the
renderer, so arena_v1 / arena_v2 behaviour and golden fingerprints cannot move.
Battle wiring is a later phase (docs/76 §8.3 P1-P3).

Vocabulary
----------
* 6 axes x 18 keywords.  Every keyword is a *resource* with three roles:
  ``produce`` (make it), ``amplify`` (more / longer / bigger), ``consume``
  (cash it in).  A card is worth what it produces plus what it consumes; a
  team is worth whether producers and consumers line up.
* Each amplifying effect lives in one damage *zone*.  Bonuses inside a zone
  add, bonuses across zones multiply (docs/77 §2) -- this is the rule that
  makes cross-keyword builds worth more than stacking one number.
* Star-up: 2★ picks one of three keyword options (本色 / 接入 / 协同), 3★ one
  of three transformations (主轴质变 / 副轴兑现 / 灵感).  The inspiration slot
  is generated from the board's strongest axis with a seed-derived tie break.
"""
import hashlib
import random

from arena_text import fmt_pct, render_template, template_placeholders

VERSION = 'keywords_v1'
RULESET = 'arena_v3'

ROLES = ('produce', 'amplify', 'consume')
ROLE_NAMES = {'produce': '铺', 'amplify': '增', 'consume': '收'}

# ------------------------------------------------------------------ axes
AXES = {
    'affliction': {'name': '异常', 'color': '#e8743b',
                   'brief': '叠在敌人身上的层数资源，越叠越痛'},
    'suppression': {'name': '压制', 'color': '#9b6dd6',
                    'brief': '敌人身上的窗口：更脆、更弱、动不了'},
    'position': {'name': '阵地', 'color': '#b08a4a',
                 'brief': '击退、拉拽与地格，把站位变成伤害'},
    'tempo': {'name': '节奏', 'color': '#3fa7d6',
              'brief': '能量：更快施法、施法更多次、让敌人施不了法'},
    'guard': {'name': '守护', 'color': '#4caf7a',
              'brief': '护盾、治疗与反击，让承伤变成收益'},
    'offense': {'name': '攻势', 'color': '#d64545',
                'brief': '输出形态：更多次、更多目标、越残越凶'},
}
AXIS_ORDER = tuple(AXES)

# ------------------------------------------------------------------ zones
# Same zone: additive.  Different zones: multiplicative.  Caps keep any one
# zone from carrying a build on its own (docs/77 §2.1).
ZONES = {
    'power': {'name': '威力区', 'cap': .60,
              'brief': '无条件的自身增伤（踢势、生命之玉、强化）。最拥挤，叠多了收益递减'},
    'conditional': {'name': '条件区', 'cap': 1.00,
                    'brief': '对带某种状态的目标增伤（对灼烧、对受控、对低能量）'},
    'exposed': {'name': '易伤区', 'cap': .40,
                'brief': '目标受到的伤害提高（破绽）。同类取强，不叠加'},
    'execute': {'name': '处刑区', 'cap': .80,
                'brief': '需要两个条件同时成立的大额增伤（处刑反应、背水窗口）'},
    'count': {'name': '次数区', 'cap': None,
              'brief': '同一动作打出更多次、更多目标（连击、扩散、回响）。不是倍率，而是实例数'},
    'stack': {'name': '层数区', 'cap': None,
              'brief': '异常层数及其上限。持续伤害 = 层数 × 每层强度'},
    'mitigation': {'name': '减伤区', 'cap': .60,
                   'brief': '受到伤害降低（威压、减伤姿态）。与护盾吸收相乘'},
}

# ------------------------------------------------------------------ amplification forms
# How a keyword or reaction makes 1 + 1 > 2 (docs/77 §3).  ``guard`` is the
# brake that keeps the form from running away; ``measured`` names the combo
# in sim/keyword_amplify.COMBOS that demonstrates it.
AMP_FORMS = {
    'zone': dict(name='乘区叠乘', shape='multiplicative', measured='three_zones',
                 formula='(1+a)(1+b)(1+c) > 1+a+b+c',
                 guard='同区相加并有上限；单次结算总倍率 ≤4',
                 inspiration='ARPG 的伤害乘区；自走棋主 C 的三件套'),
    'count': dict(name='次数×单次', shape='multiplicative', measured='combo_burn',
                  formula='命中次数 × 目标数 × 每次附带效果',
                  guard='派生命中触发系数 0.5；扩散不再扩散',
                  inspiration='MOBA 的普攻特效 × 攻速；卡牌游戏的法强 × 多段'),
    'chain': dict(name='触发链', shape='multiplicative', measured='echo_chain',
                  formula='Σ 系数^深度（深度 ≤2）',
                  guard='触发系数 0.5、深度 ≤2、反应产物不再触发反应',
                  inspiration='ARPG 的触发系数；卡牌游戏的「触发两次」'),
    'conversion': dict(name='转化', shape='multiplicative', measured='shield_bash',
                       formula='资源 A → 资源 B，A 与 B 两条轴的加成都生效',
                       guard='转化有上限（护盾 15–20%、反弹 20%）',
                       inspiration='ARPG 的伤害转化；MOBA 的护盾转伤害'),
    'compound': dict(name='复利', shape='compounding', measured='toxin_ramp',
                     formula='层数 × 持续时间 ≈ 平方增长；层数影响叠层速度',
                     guard='层数上限、4 秒无新层清空、净化',
                     inspiration='无限叠层类英雄；成长型随从'),
    'doubler': dict(name='倍增器', shape='multiplicative', measured='doubler',
                    formula='一次事件的全部后续再来一遍（×1.6）',
                    guard='同一事件只吃一个倍增器；只出现在 3★ 质变与宝物',
                    inspiration='卡牌游戏的「效果触发两次」随从'),
    'threshold': dict(name='阈值跃迁', shape='multiplicative', measured='blaze_toxin',
                      formula='达到 N 层或 2/4/6 断点时一次性结算',
                      guard='跃迁后清层；断点只给规则不给裸数值',
                      inspiration='自走棋的羁绊断点；集换卡牌的进化阶段'),
    'loop': dict(name='资源闭环', shape='compounding', measured='energy_loop',
                 formula='G = g / (1 - r)，回报率 r ≤ 0.6',
                 guard='单次返还 ≤ 施法消耗 60%；每战次数上限',
                 inspiration='集换卡牌的能量加速引擎；卡牌游戏的减费循环'),
    'swing': dict(name='剪刀差', shape='multiplicative', measured='drain_swing',
                  formula='我方 +x、敌方 −x：一个动作产生 2x 差距',
                  guard='掠取量有上限，敌人能量为 0 时无收益',
                  inspiration='卡牌游戏的节奏交换（tempo swing）'),
}

# ------------------------------------------------------------------ timing words
TIMINGS = {
    'battle_start': '开战', 'after_cast': '施法后', 'every_nth_basic': '普攻第 N 次',
    'on_direct_hit': '直接命中时', 'on_hit_taken': '受击时', 'low_hp': '低血时',
    'on_kill': '击倒时', 'ally_cast': '队友施法时', 'every_n_seconds': '每 N 秒',
}
ACTIONS = ('施加', '叠加', '消耗', '引爆', '转化', '传染', '延长')

# ------------------------------------------------------------------ keywords
# ``stack``: (cap, threshold, on_threshold) for layered resources.
KEYWORDS = {
    # 异常
    'burn': dict(name='灼烧', axis='affliction', zone='stack', stack=(6, 3, 'atk_down'),
                 define='层数 1–6（烈焰风暴 10），每层每秒损失 0.5% 最大生命；≥3 层时它造成的伤害 -10%；4 秒没有新层就清空',
                 produce='施法、普攻叠层', amplify='上限 +2、施加时多叠 1 层',
                 consume='对灼烧目标增伤；引燃：立即结算剩余层数 ×3 秒伤害并清层；阵亡时传染',
                 counter='火属性免疫；层数 4 秒不续就清空，拉开距离或先击倒施加者'),
    'toxin': dict(name='剧毒', axis='affliction', zone='stack', stack=(8, 4, 'heal_cut'),
                  define='层数 1–8，每层每秒损失 0.3% 最大生命，中毒越久越痛（每秒 +10%）；可与灼烧同时存在；4 秒没有新层就清空',
                  produce='施法、受击反制、普攻', amplify='上限 +3、斜坡加速',
                  consume='对中毒目标追击；毒爆：消耗全部层数造成爆发伤害',
                  counter='毒、钢属性免疫；越早击倒施加者损失越小，打持久战前先处理它'),
    'shock': dict(name='感电', axis='affliction', zone='stack', stack=(3, 3, 'paralyze'),
                  define='层数 1–3（雷暴核心 2），满层时麻痹并清层；麻痹受属性免疫与控制递减约束',
                  produce='普攻、连锁、受击', amplify='满层阈值 -1、传导时叠层',
                  consume='对感电/麻痹目标传导；满层时掠能',
                  counter='电属性免疫；控制递减期间满层不会再麻痹；接地斗篷净化麻痹'),
    'frost': dict(name='寒霜', axis='affliction', zone='stack', stack=(4, 4, 'freeze'),
                  define='层数 1–4，每层攻速 -5%（深寒 8%）；满 4 层冰冻 1 秒并清层',
                  produce='直接命中叠层', amplify='每层减速加深、满层阈值 -1',
                  consume='碎冰：对冰冻目标的下一击 +50% 并解冻',
                  counter='冰属性免疫冰冻；火系灼烧遇寒霜会蒸腾抵消；分散攻击来源'),
    # 压制
    'exposed': dict(name='破绽', axis='suppression', zone='exposed',
                    define='受到伤害提高（常见 8–12%），持续数秒；同类取强，不叠加',
                    produce='本命标记、龙威', amplify='持续 +、扩散到邻格',
                    consume='对破绽目标追击；处决阈值 +5%',
                    counter='护盾吸收、换位脱离集火、先击倒施加者'),
    'daunt': dict(name='威压', axis='suppression', zone='mitigation',
                  define='它造成的伤害降低（4–15%），持续数秒；同类取强',
                  produce='开战、施法后', amplify='范围 +、持续 +',
                  consume='对被威压的目标减伤翻倍；被威压者攻击你时反击',
                  counter='净体抵挡开局威吓；用特殊攻击或晚一点的爆发绕开持续时间'),
    'control': dict(name='受控', axis='suppression', zone='conditional',
                    define='定身、眩晕、畏缩、睡眠、麻痹、冰冻、被嘲讽的统称；处于其中任一状态即算受控',
                    produce='施法、受击、击退撞墙', amplify='时长 +、范围 +',
                    consume='对受控目标增伤（控制追击）；控制结束时追加伤害',
                    counter='控制递减窗口、净化（月光净化、芳香疗法等）、不眠与接地斗篷'),
    # 阵地
    'impact': dict(name='冲击', axis='position', zone='count',
                   define='击退、拉拽、推挤；击退落点有岩钉或撞到单位、边界会触发额外效果',
                   produce='本命、普攻第 N 次、开战', amplify='距离 +1、撞击伤害',
                   consume='撞击：撞到单位或边界时受伤并眩晕；落点加成',
                   counter='靠墙或背后有队友时无法被击退；厚底靴免疫岩钉伤害'),
    'field': dict(name='布场', axis='position', zone='conditional',
                  define='岩钉：在格子上铺 6 秒，敌人进入时受到岩属性伤害',
                  produce='施法后、阵亡时', amplify='格数 +、强度 +',
                  consume='敌人站在己方布场格时受伤 +；钉刺（与冲击的反应）',
                  counter='高速旋转、悬崖掠袭清除岩钉；厚底靴；站着不动不会被岩钉打'),
    # 节奏
    'charge': dict(name='充能', axis='tempo', zone='count',
                   define='为队友或自己补能量（上限 80），让下一次本命更早释放',
                   produce='施法后、普攻', amplify='额外 +N、作用人数 +',
                   consume='溢能：满能时溢出的能量转为护盾或下一发增伤',
                   counter='掠能、压迫感，或先击倒充能手'),
    'echo': dict(name='回响', axis='tempo', zone='count',
                 define='本命命中后再结算一次一定比例的伤害；回响本身不会再回响',
                 produce='施法后、满能溢出', amplify='回响比例 +、回响目标 +',
                 consume='回响也会触发「施法后」词条（触发系数 0.5，深度 ≤2）',
                 counter='镜面护符反射施法伤害；控制打断施法节奏'),
    'drain': dict(name='掠能', axis='tempo', zone='conditional',
                  define='削减敌人能量（能量为 0 时无效），通常自己拿到其中一半',
                  produce='命中、开战', amplify='转化比例 +',
                  consume='对低能量目标增伤；掠满时释放',
                  counter='先制之爪等高起手能量；多名施法者分散被掠的风险'),
    # 守护
    'shield': dict(name='护盾', axis='guard', zone='mitigation',
                   define='临时生命，先于生命承受伤害；单槽，只覆盖比自己弱的护盾',
                   produce='开战、施法后、低血时', amplify='护盾 +40%、持续 +',
                   consume='有盾时增伤；破盾：护盾被打破时对周围造成伤害；盾反',
                   counter='持续伤害（灼烧、剧毒、沙暴）绕过护盾按回合磨血；先打掉护盾再爆发'),
    'heal': dict(name='治疗', axis='guard', zone='count',
                 define='回复生命，受封疗影响；溢出部分可以转护盾（潮涌）',
                 produce='施法后、每 N 秒', amplify='治疗 +、作用人数 +',
                 consume='潮涌：溢出治疗转护盾；治疗时为对象充能',
                 counter='封疗针；爆发一次打死；先击倒治疗者'),
    'retaliate': dict(name='反击', axis='guard', zone='count',
                      define='受到直接伤害时反弹一部分给攻击者，或使其受到负面效果',
                      produce='受击时、嘲讽', amplify='反弹比例 +、次数 +',
                      consume='嘲讽中的反击翻倍；盾反',
                      counter='远程攻击不触发邻格反制；用持续伤害或控制代替直接攻击'),
    # 攻势
    'combo': dict(name='连击', axis='offense', zone='count',
                  define='普攻计数，到第 N 次追加一次打击',
                  produce='普攻', amplify='N -1、追打比例 +',
                  consume='连击命中会叠异常层（与异常轴相乘）',
                  counter='威压降低每一段伤害；控制普攻者；换目标打断连段'),
    'spread': dict(name='扩散', axis='offense', zone='count',
                   define='把伤害分给主目标附近的其他敌人（溅射、波及、传导）',
                   produce='施法、普攻', amplify='目标数 +、比例 +',
                   consume='扩散命中也会叠层或施加（让铺异常变成范围效果）',
                   counter='分散站位；地面属性截断电系传导'),
    'last_stand': dict(name='背水', axis='offense', zone='execute',
                       define='低血时触发的爆发或保命',
                       produce='低血时', amplify='阈值 +、收益 +',
                       consume='保命后获得一段爆发窗口',
                       counter='一次打满越过保命线；持续伤害与封疗压低血线'),
}
KEYWORD_ORDER = tuple(KEYWORDS)
AXIS_KEYWORDS = {axis: tuple(k for k in KEYWORD_ORDER if KEYWORDS[k]['axis'] == axis)
                 for axis in AXIS_ORDER}

# ------------------------------------------------------------------ reactions
# Two keywords on the same target / settlement.  Products never re-trigger a
# reaction; each reaction fires at most once per source per REACTION_COOLDOWN.
REACTION_COOLDOWN = 1.5


def _r(name, keys, need_template, effect_template, form, zone, params):
    return dict(
        name=name, keys=keys,
        need_template=need_template, effect_template=effect_template,
        need=render_template(need_template, params),
        effect=render_template(effect_template, params),
        form=form, zone=zone, params=params,
    )


REACTIONS = {
    'blaze_toxin': _r('爆燃', ('burn', 'toxin'),
                      '灼烧 ≥{min} 且 剧毒 ≥{min}',
                      '清空两种层数，对目标及邻格造成（层数和 × {per_stack:%}）最大生命伤害',
                      'threshold', 'stack', params={'per_stack': .025, 'min': 3}),
    'steam': _r('蒸腾', ('burn', 'frost'),
                '灼烧与寒霜同时存在',
                '互相抵消，按抵消层数 ×{per_stack:%} 最大生命造成伤害，并施加 3 秒 {exposed:%} 破绽',
                'conversion', 'stack', params={'per_stack': .04, 'exposed': .10}),
    'shatter': _r('碎冰', ('frost', 'impact'),
                  '被击退的目标处于冰冻',
                  '受到 {damage:%} 最大生命伤害并解冻',
                  'conversion', 'execute', params={'damage': .12}),
    'overload': _r('过载', ('shock', 'drain'),
                   '感电满层时目标能量 ≥{min_energy}',
                   '麻痹的同时掠走 {energy} 能量',
                   'swing', 'conditional', params={'energy': 15, 'min_energy': 40}),
    'execution': _r('处刑', ('exposed', 'control'),
                    '目标同时带破绽与受控',
                    '直接命中 +{bonus:%}（处刑区）',
                    'zone', 'execute', params={'bonus': .40}),
    'spike_trap': _r('钉刺', ('impact', 'field'),
                     '击退落点在己方布场格',
                     '定身 {root} 秒并受到 5% 最大生命伤害',
                     'doubler', 'count', params={'mult': 2., 'root': .5}),
    'resonance': _r('共振', ('charge', 'echo'),
                    '队友充能使带〔回响〕的单位满能',
                    '它的下一次本命追加 {echo:%} 回响',
                    'loop', 'count', params={'echo': .30}),
    'shield_bash': _r('盾反', ('shield', 'retaliate'),
                      '带〔反击〕词条的单位用护盾吸收直接伤害',
                      '吸收量的 {reflect:%} 反弹给攻击者',
                      'conversion', 'count', params={'reflect': .20}),
    'tidal': _r('潮涌', ('heal', 'shield'),
                '带〔护盾〕词条的治疗者把队友治满',
                '溢出治疗转为护盾（上限 {cap:%} 最大生命，同一队友 3 秒一次）',
                'conversion', 'mitigation', params={'cap': .15}),
    'venom_flurry': _r('毒蚀连段', ('combo', 'toxin'),
                       '连击追打命中',
                       '每次追打额外叠 {stacks} 层剧毒',
                       'count', 'stack', params={'stacks': 1}),
}


def render_reaction_text(rid, params=None):
    """Render ``(need, effect)`` for a reaction directly from its templates and params."""
    spec = REACTIONS[rid]
    p = spec['params'] if params is None else params
    return render_template(spec['need_template'], p), render_template(spec['effect_template'], p)

# ------------------------------------------------------------------ resonance
RESONANCE_THRESHOLDS = (2, 4, 6)
RESONANCE = {
    'affliction': ('成员施加异常或叠异常层时 +8 能量（每名成员 2 秒一次）',
                   '带异常层的敌人倒下时，层数各传染一半给 2 格内最近的敌人',
                   '所有异常上限 +2，反应伤害 +25%'),
    'suppression': ('成员施加的破绽、威压 +1 秒；成员对受控或带破绽的目标伤害 +8%',
                    '成员命中受控且无破绽的敌人时，施加 12% 破绽 3 秒',
                    '处刑只需破绽或受控之一，加成 +25%'),
    'position': ('击退附带冲击伤害（击退者攻击 25%，落点邻格一半）', '被击退者眩晕 0.8 秒', '开战时在敌方前排铺岩钉'),
    'tempo': ('成员施放本命后，2 格内能量最低的另一名队友 +10 能量', '成员每场首次施放本命后返还 30 能量',
              '成员每场首次本命追加 30% 回响'),
    'guard': ('开战时成员为生命最低的邻格队友加自身最大生命 7% 的护盾', '首次半血时嘲讽 2 秒并获得 10% 护盾', '成员护盾被打破时回复 5% 生命（每人 2 次）'),
    'offense': ('成员攻速 +10%；每第 4 次普攻追打 50%', '击倒后 2 格内队友 3 秒攻速 +30%；成员对半血以下目标直接伤害 +12%',
                '成员的追打、溅射、回响每 2 次按自身属性叠 1 层异常'),
}
# arena_v4 resonance retune (docs/84 §11): suppression 2 / 4 were a net loss, offense 4 too strong.
RESONANCE_V4 = {
    **RESONANCE,
    'suppression': ('成员施加的破绽、威压 +1 秒；成员对受控或带破绽的目标伤害 +15%',
                    '成员命中受控或被威压、且无破绽的敌人时，施加 15% 破绽 3 秒',
                    '处刑只需破绽或受控之一，加成 +25%'),
    'offense': ('成员攻速 +10%；每第 4 次普攻追打 50%', '击倒后 2 格内队友 3 秒攻速 +30%；成员对半血以下目标直接伤害 +8%',
                '成员的追打、溅射、回响每 2 次按自身属性叠 1 层异常'),
}


def resonance_for(ruleset):
    return RESONANCE_V4 if ruleset == 'arena_v4' else RESONANCE


# Item resonance tags (arena_item_synergy.TAG_ORDER) fold into axes.
ITEM_TAG_AXIS = {'status': 'affliction', 'impact': 'position', 'arcane': 'tempo',
                 'guard': 'guard', 'strike': 'offense'}

# ------------------------------------------------------------------ families
# Route final species -> (main keyword, sub keyword).  docs/76 附录 A.
FAMILY_AXES = {
    # 1 费
    12: ('heal', 'control'), 31: ('retaliate', 'toxin'), 68: ('combo', 'impact'),
    76: ('control', 'last_stand'), 108: ('heal', 'impact'), 114: ('control', 'retaliate'),
    162: ('exposed', 'combo'), 164: ('charge', 'control'), 171: ('charge', 'exposed'),
    26: ('shock', 'spread'), 40: ('heal', 'daunt'), 195: ('control', 'field'),
    211: ('toxin', 'retaliate'), 106: ('impact', 'combo'), 237: ('retaliate', 'impact'),
    272: ('heal', 'charge'), 286: ('combo', 'control'), 306: ('impact', 'retaliate'),
    # 2 费
    3: ('heal', 'toxin'), 6: ('burn', 'last_stand'), 9: ('impact', 'spread'),
    34: ('toxin', 'impact'), 45: ('toxin', 'heal'), 59: ('retaliate', 'burn'),
    73: ('toxin', 'spread'), 94: ('drain', 'control'), 208: ('impact', 'control'),
    242: ('heal', 'shield'), 122: ('shield', 'charge'), 127: ('exposed', 'control'),
    130: ('daunt', 'impact'), 134: ('heal', 'retaliate'), 135: ('charge', 'shock'),
    136: ('burn', 'spread'), 196: ('exposed', 'echo'), 197: ('drain', 'shield'),
    36: ('shield', 'heal'), 181: ('shock', 'charge'), 198: ('drain', 'exposed'),
    200: ('control', 'drain'), 214: ('exposed', 'last_stand'), 215: ('combo', 'frost'),
    124: ('frost', 'control'), 125: ('shock', 'combo'), 254: ('combo', 'last_stand'),
    257: ('combo', 'burn'), 260: ('impact', 'field'), 334: ('heal', 'spread'),
    350: ('heal', 'last_stand'),
    # 3 费
    65: ('echo', 'exposed'), 80: ('drain', 'heal'), 91: ('frost', 'combo'),
    230: ('spread', 'exposed'), 121: ('charge', 'echo'), 212: ('combo', 'exposed'),
    128: ('impact', 'last_stand'), 131: ('shield', 'frost'), 142: ('impact', 'drain'),
    149: ('last_stand', 'impact'), 154: ('heal', 'field'), 157: ('burn', 'charge'),
    160: ('control', 'impact'), 227: ('retaliate', 'field'), 248: ('field', 'daunt'),
    282: ('shield', 'retaliate'), 359: ('exposed', 'drain'), 373: ('daunt', 'spread'),
    376: ('impact', 'shield'),
    # 4–5 费
    144: ('frost', 'spread'), 145: ('shock', 'drain'), 146: ('burn', 'echo'),
    150: ('echo', 'last_stand'), 151: ('echo', 'drain'),
}

# docs/80: these routes shared a (main, sub) pair with another route; their old pairs stay
# valid for star-up picks already made in saves.
LEGACY_FAMILY_AXES = {
    40: ('heal', 'control'),
    45: ('heal', 'control'),
    171: ('charge', 'shock'),
    334: ('heal', 'charge'),
    146: ('burn', 'last_stand'),
    200: ('drain', 'control'),
    208: ('impact', 'last_stand'),
    350: ('heal', 'shield'),
    373: ('daunt', 'impact'),
    65: ('exposed', 'echo'),
    125: ('shock', 'charge'),
}

# Type -> keyword used by the 2★ 「协同」 option (links origin bonds to a build).
TYPE_SYNERGY = {
    'FIRE': 'burn', 'POISON': 'toxin', 'ELECTRIC': 'shock', 'ICE': 'frost',
    'DRAGON': 'exposed', 'GROUND': 'daunt', 'GRASS': 'control', 'GHOST': 'control',
    'FLYING': 'impact', 'ROCK': 'field', 'PSYCHIC': 'charge', 'DARK': 'drain',
    'BUG': 'shield', 'WATER': 'heal', 'STEEL': 'retaliate', 'FIGHTING': 'combo',
    'NORMAL': 'last_stand',
}
ROLE_FALLBACK = {'attack': 'exposed', 'defense': 'shield', 'support': 'charge'}

# ------------------------------------------------------------------ star-up templates
# For each keyword: deepen (本色·增), link (接入·铺), keystone (主轴质变),
# payoff (副轴兑现·收).  ``amp`` links the option to the amplification model
# (sim/keyword_amplify.py) and to the zone it occupies.
def _t(name, role, template, form, zone, change='rule', **params):
    """``change``: 'rule' rewrites behaviour; 'magnitude' only scales the card's own keyword."""
    return dict(name=name, role=role, template=template, text='', form=form, zone=zone, change=change, params=params)


TEMPLATES = {
    'burn': {
        'deepen': _t('余烬加深', 'amplify', '施加〔{keyword}〕时额外 +{stacks} 层', 'count', 'stack', change='magnitude', stacks=1),
        'link': _t('引燃之触', 'produce', '【直接命中时】叠 {stacks} 层〔{keyword}〕（同目标 {every} 秒一次）', 'count', 'stack', stacks=1, every=2.),
        'keystone': _t('烈焰风暴', 'consume', '〔{keyword}〕上限 {base_cap}→{cap}；随上限满层时自动引燃（结算剩余层数 ×{seconds} 秒伤害并清层）', 'compound', 'stack', cap=10, seconds=3),
        'payoff': _t('借火', 'consume', '对〔{keyword}〕目标直接命中 +{per_stack:%}/层（最多 +{cap:%}）', 'zone', 'conditional', per_stack=.04, cap=.24),
    },
    'toxin': {
        'deepen': _t('毒素浓缩', 'amplify', '施加〔{keyword}〕时额外 +{stacks} 层；己方施加的〔{keyword}〕斜坡爬升速度 +{ramp:%}', 'compound', 'stack', change='magnitude', stacks=1, ramp=.5),
        'link': _t('淬毒', 'produce', '【直接命中时】叠 {stacks} 层〔{keyword}〕（同目标 {every} 秒一次）', 'count', 'stack', stacks=1, every=2.),
        'keystone': _t('毒爆', 'consume', '〔{keyword}〕达 {detonate} 层时引爆：消耗全部层数，造成 层数 × {per_stack:%} 最大生命伤害', 'threshold', 'stack', detonate=6, per_stack=.03),
        'payoff': _t('腐蚀', 'consume', '对〔{keyword}〕目标直接命中 +{per_stack:%}/层（最多 +{cap:%}）', 'zone', 'conditional', per_stack=.03, cap=.24),
    },
    'shock': {
        'deepen': _t('高压', 'amplify', '施加〔{keyword}〕时额外 +{stacks} 层', 'count', 'stack', change='magnitude', stacks=1),
        'link': _t('带电', 'produce', '【普攻第 {nth} 次】叠 {stacks} 层〔{keyword}〕', 'count', 'stack', stacks=1, nth=3),
        'keystone': _t('雷暴核心', 'consume', '〔{keyword}〕满层阈值 {base_cap}→{threshold}；麻痹时向 2 格内 {chain} 名敌人传导 1 层', 'threshold', 'stack', threshold=2, chain=1),
        'payoff': _t('导体', 'consume', '对〔{keyword}〕或麻痹目标直接命中 +{bonus:%}', 'zone', 'conditional', bonus=.20),
    },
    'frost': {
        'deepen': _t('深寒', 'amplify', '施加〔{keyword}〕时额外 +{stacks} 层；己方施加的〔{keyword}〕每层减速 5%→{slow:%}', 'zone', 'mitigation', change='magnitude', stacks=1, slow=.08),
        'link': _t('霜触', 'produce', '【直接命中时】叠 {stacks} 层〔{keyword}〕（同目标 {every} 秒一次）', 'count', 'stack', stacks=1, every=2.),
        'keystone': _t('绝对零度', 'consume', '冰冻时长 1→{freeze} 秒；触发冰冻时立即保留 {refill} 层〔{keyword}〕', 'compound', 'stack', freeze=1.8, refill=2),
        'payoff': _t('碎冰', 'consume', '对冰冻目标的下一次直接命中 +{bonus:%} 并解冻', 'zone', 'execute', bonus=.50),
    },
    'exposed': {
        'deepen': _t('洞悉', 'amplify', '本命命中带〔{keyword}〕的目标时，破绽延长 {duration} 秒、强度 +{bonus:%}（最多 {cap:%}）', 'zone', 'exposed', change='magnitude', duration=2., bonus=.04, cap=.30),
        'link': _t('看破', 'produce', '【施法后】主目标〔{keyword}〕{bonus:%}，持续 {duration} 秒', 'zone', 'exposed', bonus=.10, duration=3.),
        'keystone': _t('弱点扩散', 'consume', '施加〔{keyword}〕时同时影响目标{targets:adj_targets}', 'count', 'exposed', targets='adj'),
        'payoff': _t('乘隙', 'consume', '对〔{keyword}〕目标直接命中追加 {bonus:%} 追击（每 {every} 秒一次）', 'count', 'conditional', bonus=.25, every=1.),
    },
    'daunt': {
        'deepen': _t('震慑', 'amplify', '己方施加的〔{keyword}〕持续 +{duration} 秒', 'zone', 'mitigation', change='magnitude', duration=2.),
        'link': _t('怒视', 'produce', '【施法后】主目标〔{keyword}〕{bonus:%}，持续 {duration} 秒', 'zone', 'mitigation', bonus=.15, duration=3.),
        'keystone': _t('王者威仪', 'consume', '【开战】{targets:all_targets}〔{keyword}〕{bonus:%}，持续 {duration} 秒', 'zone', 'mitigation', bonus=.10, targets='all', duration=5.),
        'payoff': _t('压制反击', 'consume', '被〔{keyword}〕的敌人攻击自己时，反弹 {reflect:%} 伤害', 'conversion', 'count', reflect=.20),
    },
    'control': {
        'deepen': _t('缚紧', 'amplify', '命中定身中的目标时，定身延长 {extend} 秒（同目标 {every} 秒一次）', 'zone', 'conditional', change='magnitude', extend=.4, every=3.),
        'link': _t('牵制', 'produce', '【施法后】主目标定身 {root} 秒', 'zone', 'conditional', root=1.),
        'keystone': _t('连锁束缚', 'consume', '命中〔{keyword}〕目标时，定身其邻格 1 名敌人 {root} 秒（每战 {limit} 次）', 'chain', 'conditional', root=.8, limit=3),
        'payoff': _t('控制追击', 'consume', '对〔{keyword}〕目标直接命中 +{bonus:%}', 'zone', 'conditional', bonus=.25),
    },
    'impact': {
        'deepen': _t('重击', 'amplify', '〔{keyword}〕击退后再推 {distance} 格（有空位时）；己方撞击伤害 +{bonus:%}', 'zone', 'execute', change='magnitude', distance=1, bonus=.5),
        'link': _t('推挤', 'produce', '【普攻第 {nth} 次】击退目标 1 格', 'count', 'count', nth=4),
        'keystone': _t('连环冲撞', 'consume', '被击退的目标撞到的单位也被击退 {chain} 格', 'chain', 'count', chain=1),
        'payoff': _t('撞墙', 'consume', '被击退撞到边界或单位时受到 {damage:%} 攻击伤害并眩晕 {stun} 秒', 'conversion', 'execute', damage=.15, stun=.5),
    },
    'field': {
        'deepen': _t('扩张', 'amplify', '【施法后】在主目标周围铺 {cells} 格岩钉〔{keyword}〕（{duration} 秒）', 'count', 'count', change='magnitude', cells=3, duration=6.),
        'link': _t('撒钉', 'produce', '【施法后】在主目标周围铺 {cells} 格岩钉（{duration} 秒）', 'count', 'count', cells=1, duration=6.),
        'keystone': _t('主场', 'consume', '【开战】在敌方前排铺 {cells} 格岩钉（{duration} 秒）；对站在己方岩钉格上的敌人伤害 +{bonus:%}', 'zone', 'conditional', cells=3, duration=6., bonus=.10),
        'payoff': _t('踩踏', 'consume', '对站在己方岩钉格上的敌人伤害 +{bonus:%}', 'zone', 'conditional', bonus=.15),
    },
    'charge': {
        'deepen': _t('链式传能', 'amplify', '本命为队友〔{keyword}〕时，再给 2 格内能量最低的另一名队友 {energy} 能量', 'loop', 'count', energy=5),
        'link': _t('传能', 'produce', '【施法后】为 2 格内能量最高的未满队友 +{energy} 能量', 'loop', 'count', energy=10),
        'keystone': _t('溢能', 'consume', '【施法后】2 格内队友各 +{energy} 能量；因此满能的队友下一次本命 +{bonus:%}', 'conversion', 'conditional', energy=8, bonus=.15),
        'payoff': _t('蓄势待发', 'consume', '每收到一次队友充能，下一次本命 +{per_stack:%}（最多 {cap} 层）', 'zone', 'conditional', per_stack=.08, cap=3),
    },
    'echo': {
        'deepen': _t('余音', 'amplify', '本命主命中后，对 2 格内另一名敌人追加 {ratio:%} 回响〔{keyword}〕', 'chain', 'count', ratio=.25),
        'link': _t('回声', 'produce', '【施法后】追加一次 {ratio:%} 回响（触发系数 0.5）', 'chain', 'count', ratio=.30),
        'keystone': _t('双重施法', 'consume', '本命主命中后再结算一次 {ratio:%} 伤害，并再次叠加本命附带的异常层（倍增器，同一事件只吃一个）', 'doubler', 'count', ratio=.60),
        'payoff': _t('和鸣', 'consume', '回响命中时为自身返还 {energy} 能量', 'loop', 'count', energy=10),
    },
    'drain': {
        'deepen': _t('贪食', 'amplify', '本命主命中额外〔{keyword}〕{energy}，全部归自己', 'swing', 'conditional', energy=6),
        'link': _t('窃能', 'produce', '【直接命中时】掠 {energy} 能量，自身得一半（每 {every} 秒一次）', 'swing', 'conditional', energy=4, every=2.),
        'keystone': _t('断流', 'consume', '本命主命中能量 ≤{threshold} 的敌人时，追加其最大生命 {damage:%} 伤害', 'threshold', 'conditional', threshold=10, damage=.08),
        'payoff': _t('饥饿', 'consume', '对能量低于 {threshold} 的敌人直接命中 +{bonus:%}', 'zone', 'conditional', threshold=30, bonus=.20),
    },
    'shield': {
        'deepen': _t('加固', 'amplify', '施加的〔{keyword}〕+{ratio:%}', 'zone', 'mitigation', change='magnitude', ratio=.30),
        'link': _t('护持', 'produce', '【施法后】为 2 格内自己或最虚弱队友施加 {shield:%} 最大生命护盾', 'count', 'mitigation', shield=.08),
        'keystone': _t('破盾冲击', 'consume', '自身〔{keyword}〕被打破时，对破盾者造成自身最大生命 {damage:%} 的伤害（{every} 秒一次）', 'conversion', 'count', damage=.10, every=3.),
        'payoff': _t('盾击', 'consume', '携有护盾时直接命中 +{bonus:%}', 'zone', 'conditional', bonus=.15),
    },
    'heal': {
        'deepen': _t('分流', 'amplify', '本命〔{keyword}〕队友后，2 格内另一名受伤队友回复其 {ratio:%}', 'conversion', 'count', ratio=.40),
        'link': _t('包扎', 'produce', '【施法后】治疗 2 格内最虚弱的队友 {heal:%} 最大生命', 'count', 'count', heal=.05),
        'keystone': _t('生命之泉', 'consume', '本命〔{keyword}〕把队友治满时，转为其 {shield:%} 护盾并为其充能 {energy}', 'conversion', 'mitigation', shield=.08, energy=5),
        'payoff': _t('感恩', 'consume', '【施法后】2 格内生命最低的队友回复 {heal:%} 生命，{duration} 秒内造成伤害 +{bonus:%}〔{keyword}〕', 'zone', 'power', bonus=.10, heal=.04, duration=3.),
    },
    'retaliate': {
        'deepen': _t('尖刺', 'amplify', '〔{keyword}〕被邻格敌人直接命中时{flinch:flinch}（同目标 {every} 秒一次）', 'count', 'conditional', flinch=True, every=3.),
        'link': _t('荆甲', 'produce', '【受击时】反弹 {reflect:%} 直接伤害', 'conversion', 'count', reflect=.10),
        'keystone': _t('以牙还牙', 'consume', '受到直接伤害时反弹 {reflect:%}；自己正在嘲讽敌人时{mult:mult}', 'doubler', 'count', reflect=.15, mult=2.),
        'payoff': _t('复仇', 'consume', '每次反击后，自己下一次直接命中 +{per_stack:%}（最多 {cap} 层）', 'compound', 'conditional', per_stack=.10, cap=5),
    },
    'combo': {
        'deepen': _t('疾打', 'amplify', '每第 {nth} 次有效普攻追打 {ratio:%}〔{keyword}〕；已有追打时计数改为 {nth}', 'count', 'count', change='magnitude', nth=3, ratio=.30),
        'link': _t('追打', 'produce', '【普攻第 {nth} 次】追打 {ratio:%}', 'count', 'count', nth=4, ratio=.40),
        'keystone': _t('乱舞', 'consume', '自己的追打、溅射与回响每结算 {coefficient:every_inv} 次，按自身属性叠 1 层对应异常（无对应属性则使目标畏缩）', 'chain', 'count', coefficient=.5),
        'payoff': _t('连段收束', 'consume', '对同一目标每命中一次 +{per_hit:%}（最多 +{cap:%}，换目标清空）', 'compound', 'conditional', per_hit=.02, cap=.20),
    },
    'spread': {
        'deepen': _t('波及', 'amplify', '本命主命中后，对目标 2 格内另一名敌人造成 {ratio:%} 波及〔{keyword}〕', 'count', 'count', change='magnitude', ratio=.25),
        'link': _t('溅射', 'produce', '【直接命中时】对邻格 {targets} 名敌人造成 {ratio:%}（溅射不再溅射）', 'count', 'count', ratio=.30, targets=1),
        'keystone': _t('洪流', 'consume', '本命主命中时，目标身上每种异常各复制 {stacks} 层给其邻格敌人；溅射命中也会复制', 'chain', 'count', stacks=1),
        'payoff': _t('群殴', 'consume', '本命对主目标的伤害按其邻格敌人数 +{per_target:%}/名（最多 {cap} 名）', 'zone', 'conditional', per_target=.06, cap=3),
    },
    'last_stand': {
        'deepen': _t('死斗', 'amplify', '〔{keyword}〕生命低于 {threshold:%} 时攻速 +{haste:%}', 'threshold', 'execute', change='magnitude', threshold=.50, haste=.20),
        'link': _t('不屈', 'produce', '首次致命伤改为保留 {survive:%} 生命（每战一次）', 'threshold', 'execute', survive=.15),
        'keystone': _t('背水一战', 'consume', '首次降到 {threshold:%} 以下时，{duration} 秒内伤害 +{bonus:%}、受到伤害 -{reduction:%}', 'zone', 'execute', threshold=.30, duration=5., bonus=.40, reduction=.20),
        'payoff': _t('血债', 'consume', '每损失 {step:%} 生命，直接命中 +{per_step:%}', 'compound', 'execute', step=.10, per_step=.03),
    },
}


def _template_extra(keyword):
    spec = KEYWORDS[keyword]
    extra = {'keyword': spec['name']}
    if 'stack' in spec:
        extra['base_cap'] = spec['stack'][0]
    return extra


def render_template_text(keyword, kind, params=None):
    """Render player-facing text for ``TEMPLATES[keyword][kind]`` from its template and params."""
    spec = TEMPLATES[keyword][kind]
    return render_template(spec['template'], spec['params'] if params is None else params,
                           extra=_template_extra(keyword))


for _kword, _rows in TEMPLATES.items():
    for _kind, _spec in _rows.items():
        _spec['text'] = render_template_text(_kword, _kind)

TEMPLATE_KINDS = ('deepen', 'link', 'keystone', 'payoff')
SLOT_NAMES = {'deepen': '本色', 'link': '接入', 'synergy': '协同',
              'keystone': '主轴质变', 'payoff': '副轴兑现', 'inspiration': '灵感'}
# Budget points: 2★ options target 15–25 per-battle contribution (1★ same-cost
# unit = 100), 3★ transformations 30–45 (docs/76 §4).
BUDGET = {2: (15, 25), 3: (30, 45)}


def _sig_opt(slot, keyword, name, role, form, zone, impl, template=None, change='rule', **params):
    if template is None and '.' in impl:
        t_kw, t_kind = impl.split('.', 1)
        base = TEMPLATES[t_kw][t_kind]
        return dict(slot=slot, keyword=keyword, name=name, role=role, form=form, zone=zone,
                    change=change, impl=impl, template=base['template'],
                    params=dict(base['params']), text=base['text'])
    text = render_template(template, params, extra=_template_extra(keyword))
    return dict(slot=slot, keyword=keyword, name=name, role=role, form=form, zone=zone,
                change=change, impl=impl, template=template, params=params, text=text)


# Hand-written signature pools (docs/76 §4.1), with rule text generated from templates & params.
# Anything not listed is built from TEMPLATES; the 3★ third slot is always the inspiration slot.
SIGNATURE = {
    6: {  # 喷火龙
        2: (_sig_opt('deepen', 'burn', '余烬蔓延', 'amplify', 'count', 'stack', 'sig_ember_spread',
                     '本命主命中时，目标邻格最多 {targets} 名敌人也叠 {stacks} 层〔{keyword}〕',
                     targets=2, stacks=2),
            _sig_opt('link', 'last_stand', '逆境之火', 'produce', 'count', 'stack', 'sig_adversity_fire',
                     '【低血时】（≤{threshold:%}）每次直接命中叠 {stacks} 层〔灼烧〕',
                     threshold=.50, stacks=1),
            _sig_opt('synergy', 'impact', '乘风', 'produce', 'count', 'count', 'sig_ride_wind',
                     '【开战】最近 {targets} 名敌人各叠 {stacks} 层〔灼烧〕，自身获得 {shield:%} 护盾',
                     targets=2, stacks=2, shield=.10)),
        3: (_sig_opt('keystone', 'burn', '烈焰风暴', 'consume', 'compound', 'stack', 'burn.keystone'),
            _sig_opt('payoff', 'last_stand', '背水一炎', 'consume', 'threshold', 'execute', 'sig_last_flame',
                     '首次降到 {threshold:%} 以下时，引燃全场带〔灼烧〕的敌人',
                     threshold=.30)),
    },
    131: {  # 拉普拉斯
        2: (_sig_opt('deepen', 'shield', '冰甲', 'amplify', 'zone', 'mitigation', 'shield.deepen', change='magnitude'),
            _sig_opt('link', 'frost', '霜壳', 'produce', 'conversion', 'stack', 'sig_frost_shell',
                     '带护盾时受到直接攻击，使攻击者叠 {stacks} 层〔{keyword}〕',
                     stacks=1),
            _sig_opt('synergy', 'heal', '潮汐', 'produce', 'conversion', 'count', 'sig_tidal',
                     '【施法后】为 {range} 格内带护盾的队友各回复 {heal:%} 生命〔{keyword}〕',
                     range=2, heal=.06)),
        3: (_sig_opt('keystone', 'shield', '绝对零度', 'consume', 'conversion', 'execute', 'sig_absolute_zero',
                     '自身护盾被打破时，冰冻破盾者（受控制递减约束）'),
            _sig_opt('payoff', 'frost', '冰河时代', 'consume', 'count', 'stack', 'sig_ice_age',
                     '全队直接命中带〔{keyword}〕的目标时，再叠 {stacks} 层（同目标 {every} 秒一次）',
                     stacks=1, every=2.)),
    },
    26: {  # 雷丘
        2: (_sig_opt('deepen', 'shock', '高压', 'amplify', 'count', 'stack', 'sig_high_voltage',
                     '本命主命中时，目标 {range} 格内另外 {targets} 名敌人各叠 {stacks} 层〔{keyword}〕',
                     range=2, targets=2, stacks=1),
            _sig_opt('link', 'spread', '分叉', 'produce', 'count', 'count', 'spread.deepen'),
            _sig_opt('synergy', 'shock', '静电场', 'produce', 'count', 'stack', 'sig_static_field',
                     '【开战】最近 {targets} 名敌人各叠 {stacks} 层〔{keyword}〕',
                     targets=2, stacks=2)),
        3: (_sig_opt('keystone', 'shock', '雷暴核心', 'consume', 'threshold', 'stack', 'shock.keystone'),
            _sig_opt('payoff', 'spread', '雷网', 'consume', 'zone', 'conditional', 'sig_thunder_net',
                     '本命对带〔感电〕或麻痹的目标伤害 +{bonus:%}',
                     bonus=.30)),
    },
}

SIGNATURE_SPECS = {
    row['impl']: row
    for _stars in SIGNATURE.values()
    for _rows in _stars.values()
    for row in _rows
    if row['impl'].startswith('sig_')
}


def render_signature_option_text(impl, params=None):
    """Render player-facing text for a custom ``SIGNATURE`` option (``sig_*``) or template-backed impl."""
    if '.' in impl:
        t_kw, t_kind = impl.split('.', 1)
        return render_template_text(t_kw, t_kind, params)
    row = SIGNATURE_SPECS[impl]
    return render_template(row['template'], row['params'] if params is None else params,
                           extra=_template_extra(row['keyword']))


# ------------------------------------------------------------------ helpers
def keyword_view(key):
    spec = KEYWORDS[key]
    return {'id': key, 'name': spec['name'], 'axis': spec['axis'],
            'axis_name': AXES[spec['axis']]['name'], 'color': AXES[spec['axis']]['color'],
            'zone': spec['zone'], 'define': spec['define'], 'produce': spec['produce'],
            'amplify': spec['amplify'], 'consume': spec['consume'], 'counter': spec['counter']}


_ROUTES = None


def routes():
    """(family_id, cost, path) for every supported route of families_v2 (cached; the table is static)."""
    global _ROUTES
    if _ROUTES is not None:
        return _ROUTES
    import arena_families
    out = []
    for fid, (cost, paths) in sorted(arena_families.FAMILIES.items()):
        for path in paths:
            out.append((fid, cost, tuple(path)))
    _ROUTES = tuple(out)
    return _ROUTES


def route_cost(final_species):
    for fid, cost, path in routes():
        if path[-1] == final_species:
            return cost
    raise KeyError(final_species)


def _types(final_species):
    from data import pokedex
    return tuple(pokedex().species_record(final_species).get('types') or ())


def _role(final_species):
    import arena_skills
    return arena_skills.skill_of(final_species).get('role', 'attack')


def synergy_keyword(final_species):
    """Origin-bond keyword for the 2★ 协同 slot: first type not already main/sub."""
    main, sub = FAMILY_AXES[final_species]
    return _synergy_for(final_species, main, sub)


def _synergy_for(final_species, main, sub):
    for element in _types(final_species):
        key = TYPE_SYNERGY.get(element)
        if key and key not in (main, sub):
            return key
    key = ROLE_FALLBACK.get(_role(final_species), 'exposed')
    if key in (main, sub):
        key = next(k for k in ('exposed', 'shield', 'charge', 'combo') if k not in (main, sub))
    return key


def _option(final_species, star, slot, keyword, template_kind):
    spec = TEMPLATES[keyword][template_kind]
    return {'id': f'{final_species}:{star}:{slot}:{keyword}', 'species': final_species,
            'star': star, 'slot': slot, 'slot_name': SLOT_NAMES[slot], 'keyword': keyword,
            'keyword_name': KEYWORDS[keyword]['name'], 'axis': KEYWORDS[keyword]['axis'],
            'name': spec['name'], 'role': spec['role'], 'text': spec['text'],
            'form': spec['form'], 'zone': spec['zone'], 'params': dict(spec['params']),
            'change': spec['change'], 'template': f'{keyword}.{template_kind}', 'signature': False,
            'impl': f'{keyword}.{template_kind}'}


def _signature_option(final_species, star, row):
    return {'id': f"{final_species}:{star}:{row['slot']}:{row['keyword']}", 'species': final_species,
            'star': star, 'slot': row['slot'], 'slot_name': SLOT_NAMES[row['slot']],
            'keyword': row['keyword'], 'keyword_name': KEYWORDS[row['keyword']]['name'],
            'axis': KEYWORDS[row['keyword']]['axis'], 'name': row['name'], 'role': row['role'],
            'text': row['text'], 'form': row['form'], 'zone': row['zone'],
            'params': dict(row.get('params') or {}),
            'change': row.get('change', 'rule'), 'template': None, 'signature': True,
            'impl': row['impl']}


def fixed_options(final_species, star):
    """The fixed part of a family's pool: 3 options at 2★, 2 at 3★."""
    if final_species not in FAMILY_AXES:
        raise KeyError(f'没有词条分配的形态 {final_species}')
    if star not in (2, 3):
        raise ValueError('词条只在 2★ / 3★ 选择')
    sig = SIGNATURE.get(final_species, {}).get(star)
    if sig:
        return [_signature_option(final_species, star, row) for row in sig]
    main, sub = FAMILY_AXES[final_species]
    if star == 2:
        return [_option(final_species, 2, 'deepen', main, 'deepen'),
                _option(final_species, 2, 'link', sub, 'link'),
                _option(final_species, 2, 'synergy', synergy_keyword(final_species), 'link')]
    return [_option(final_species, 3, 'keystone', main, 'keystone'),
            _option(final_species, 3, 'payoff', sub, 'payoff')]


def _derive(seed, round_no, final_species):
    h = hashlib.sha256(b'K_INSPIRE')
    for value in (seed, round_no, final_species):
        h.update((int(value) & 0xFFFFFFFF).to_bytes(4, 'little'))
    return random.Random(int.from_bytes(h.digest()[:8], 'little'))


def reactions_with(keyword):
    return [rid for rid, spec in REACTIONS.items() if keyword in spec['keys']]


_INSP_TIMED_TEMPLATE = '自己参与的「{reaction}」效果 +{bonus:%}，并获得〔{keyword}〕接入「{link_name}」（同目标 {every} 秒一次）'
_INSP_PLAIN_TEMPLATE = '自己参与的「{reaction}」效果 +{bonus:%}，并获得〔{keyword}〕接入「{link_name}」'
_INSP_TIMED_KEYWORDS = frozenset({'burn', 'toxin', 'frost'})


def render_inspiration_text(rid, other, bonus=.5):
    spec = REACTIONS[rid]
    link = TEMPLATES[other]['link']
    tpl = _INSP_TIMED_TEMPLATE if other in _INSP_TIMED_KEYWORDS else _INSP_PLAIN_TEMPLATE
    return render_template(tpl, {'bonus': bonus, 'every': 3.},
                           extra={'reaction': spec['name'], 'keyword': KEYWORDS[other]['name'],
                                  'link_name': link['name']})


_inspiration_text = render_inspiration_text


def inspiration_option(final_species, board_axes=None, seed=0, round_no=0):
    """3★ inspiration: grows from the board's strongest axis (docs/76 §4, §6).

    ``board_axes``: {axis: count} from :func:`axis_counts`.  Preference:
    (1) amplify a reaction joining this family's main keyword with a keyword
    of the top axis; (2) the payoff of a top-axis keyword this card lacks;
    (3) with an empty board, the payoff of the family's synergy keyword.
    Ties break through a seed-derived stream, so the same seed/round/species
    always shows the same option.
    """
    main, sub = FAMILY_AXES[final_species]
    rnd = _derive(seed, round_no, final_species)
    counts = {axis: int((board_axes or {}).get(axis, 0)) for axis in AXIS_ORDER}
    best = max(counts.values())
    if best <= 0:
        keyword = synergy_keyword(final_species)
        option = _option(final_species, 3, 'inspiration', keyword, 'payoff')
        option['source'] = 'synergy'
        return option
    tops = [axis for axis in AXIS_ORDER if counts[axis] == best]
    axis = tops[rnd.randrange(len(tops))] if len(tops) > 1 else tops[0]
    partners = AXIS_KEYWORDS[axis]
    reactions = [rid for rid, spec in REACTIONS.items()
                 if main in spec['keys'] and any(k in spec['keys'] and k != main for k in partners)]
    if reactions:
        rid = reactions[rnd.randrange(len(reactions))]
        spec = REACTIONS[rid]
        other = next(k for k in spec['keys'] if k != main)
        return {'id': f'{final_species}:3:inspiration:{rid}', 'species': final_species, 'star': 3,
                'slot': 'inspiration', 'slot_name': SLOT_NAMES['inspiration'], 'keyword': other,
                'keyword_name': KEYWORDS[other]['name'], 'axis': KEYWORDS[other]['axis'],
                'name': f"{spec['name']}·强化", 'role': 'consume',
                'text': _inspiration_text(rid, other),
                'form': spec['form'], 'zone': spec['zone'], 'params': {'reaction': rid, 'bonus': .5},
                'change': 'rule', 'template': None, 'signature': False, 'source': 'reaction', 'reaction': rid,
                'impl': f'insp:{rid}'}
    candidates = [k for k in partners if k not in (main, sub)] or list(partners)
    keyword = candidates[rnd.randrange(len(candidates))]
    option = _option(final_species, 3, 'inspiration', keyword, 'payoff')
    option['source'] = 'axis'
    return option


def star_options(final_species, star, board_axes=None, seed=0, round_no=0):
    """Three choices for a family reaching ``star`` (2 or 3)."""
    options = fixed_options(final_species, star)
    if star == 3:
        options.append(inspiration_option(final_species, board_axes, seed, round_no))
    return options


def route_final(species_id, branch_id=None):
    """Route final species for any form of a supported family route.

    Picks happen at 2★+, where branching families (Eevee, Tyrogue) already
    fixed their branch, so every non-root form maps to exactly one route.
    """
    if branch_id is not None and branch_id in FAMILY_AXES:
        return branch_id
    finals = {path[-1] for _, _, path in routes() if species_id in path}
    if len(finals) != 1:
        raise KeyError(f'形态 {species_id} 不能唯一确定进化路线')
    return finals.pop()


def option_view(option):
    """Shape shared with arena_depth.mod_view so the existing chooser renders it."""
    return {'id': option['id'], 'name': option['name'],
            'description': option['text'],
            'slot': option['slot'], 'slot_name': option['slot_name'], 'keyword': option['keyword'],
            'keyword_name': option['keyword_name'], 'axis': option['axis'],
            'axis_name': AXES[option['axis']]['name'], 'color': AXES[option['axis']]['color'],
            'role': option['role'], 'change': option.get('change', 'rule')}


def possible_options(final_species, star):
    """Every option id that can legally appear for ``final_species`` at ``star``."""
    ids = {o['id'] for o in fixed_options(final_species, star)}
    ids |= set(_legacy_ids(final_species, star))
    if star == 3:
        boards = [{}] + [{axis: 1} for axis in AXIS_ORDER]
        for board in boards:
            for seed in range(8):
                ids.add(inspiration_option(final_species, board, seed)['id'])
        main = FAMILY_AXES[final_species][0]
        ids |= {f'{final_species}:3:inspiration:{rid}' for rid in reactions_with(main)}
        ids |= {f'{final_species}:3:inspiration:{k}' for k in KEYWORD_ORDER}
    return ids


_SLOT_TEMPLATE = {'deepen': 'deepen', 'link': 'link', 'synergy': 'link', 'keystone': 'keystone', 'payoff': 'payoff'}


def _legacy_ids(final_species, star):
    old = LEGACY_FAMILY_AXES.get(final_species)
    if old is None:
        return []
    main, sub = old
    if star == 2:
        return [f'{final_species}:2:deepen:{main}', f'{final_species}:2:link:{sub}',
                f'{final_species}:2:synergy:{_synergy_for(final_species, main, sub)}']
    return [f'{final_species}:3:keystone:{main}', f'{final_species}:3:payoff:{sub}']


def option_by_id(option_id, board_axes=None, seed=0):
    """Rebuild an option from its id (saves keep ids only)."""
    sid, star, slot, tail = option_id.split(':', 3)
    sid, star = int(sid), int(star)
    if option_id not in possible_options(sid, star):
        raise ValueError(f'无效的升星词条 {option_id}')
    for option in fixed_options(sid, star):
        if option['id'] == option_id:
            return option
    if slot in _SLOT_TEMPLATE and tail in KEYWORDS:
        return _option(sid, star, slot, tail, _SLOT_TEMPLATE[slot])
    if tail in REACTIONS:
        spec = REACTIONS[tail]
        main = FAMILY_AXES[sid][0]
        other = next(k for k in spec['keys'] if k != main)
        return {'id': option_id, 'species': sid, 'star': 3, 'slot': 'inspiration',
                'slot_name': SLOT_NAMES['inspiration'], 'keyword': other,
                'keyword_name': KEYWORDS[other]['name'], 'axis': KEYWORDS[other]['axis'],
                'name': f"{spec['name']}·强化", 'role': 'consume',
                'text': _inspiration_text(tail, other),
                'form': spec['form'], 'zone': spec['zone'], 'params': {'reaction': tail, 'bonus': .5},
                'change': 'rule', 'template': None, 'signature': False, 'source': 'reaction',
                'reaction': tail, 'impl': f'insp:{tail}'}
    option = _option(sid, 3, 'inspiration', tail, 'payoff')
    option['source'] = 'axis'
    return option


# ------------------------------------------------------------------ arena_v4 star-up routes (docs/83)
# One choice per Pokémon: at 2★ pick a route; at 3★ its second stage is added
# automatically.  Saves keep only the 2★ id; ``route_picks`` expands it.
ROUTE_PAIRS = (('deepen', 'keystone', '本色路线'), ('link', 'payoff', '接入路线'))
# Old optional traits survive as route grants (arena_traits.V4_ROUTE_TRAITS).
ROUTE_TRAITS = {34: ('link', 'trait_sheer_force', '强行'), 9: ('link', 'trait_rain_dish', '雨盘')}


def routes_for(final_species):
    """The two routes of a family: [{'id', 'name', 'two': option, 'three': option, 'trait'}]."""
    two = {o['slot']: o for o in fixed_options(final_species, 2)}
    three = {o['slot']: o for o in fixed_options(final_species, 3)}
    rows = []
    for slot2, slot3, label in ROUTE_PAIRS:
        grant = ROUTE_TRAITS.get(final_species)
        trait = grant[1:] if grant and grant[0] == slot2 else None
        rows.append({'id': two[slot2]['id'], 'name': label, 'two': two[slot2], 'three': three[slot3],
                     'trait': trait})
    return rows


def route_view(route):
    two, three = route['two'], route['three']
    text = f"2★ {two['name']}：{two['text']}；3★ 自动获得 {three['name']}：{three['text']}"
    if route['trait']:
        text += f"；3★ 时另获得特性「{route['trait'][1]}」"
    return {'id': route['id'], 'name': f"{route['name']} · {two['name']} → {three['name']}",
            'description': text, 'slot': two['slot'], 'slot_name': route['name'],
            'keyword': two['keyword'], 'keyword_name': two['keyword_name'], 'axis': two['axis'],
            'axis_name': AXES[two['axis']]['name'], 'color': AXES[two['axis']]['color'],
            'role': two['role'], 'change': 'rule', 'three': {'name': three['name'], 'text': three['text'],
                                                           'keyword_name': three['keyword_name']}}


def route_picks(final_species, picks, star):
    """Expand a stored v4 route pick into the option ids in effect at ``star``."""
    picks = [k for k in picks if isinstance(k, str) and ':' in k]
    if not picks:
        return []
    route = next((r for r in routes_for(final_species) if r['id'] == picks[0]), None)
    if route is None:
        return picks[:1]
    return [route['two']['id']] + ([route['three']['id']] if star >= 3 else [])


def route_trait(final_species, picks):
    picks = [k for k in picks if isinstance(k, str) and ':' in k]
    route = next((r for r in routes_for(final_species) if picks and r['id'] == picks[0]), None)
    return route['trait'][0] if route and route['trait'] else None


def card_keywords(final_species, picks=()):
    """Keywords a piece carries: main, sub, plus picked option keywords (deduplicated)."""
    main, sub = FAMILY_AXES[final_species]
    seen = [main, sub]
    for option in picks:
        key = option['keyword'] if isinstance(option, dict) else option
        if key not in seen:
            seen.append(key)
    return tuple(seen)


def axis_counts(cards):
    """Team axis resonance count: each card contributes each axis once.

    ``cards``: iterable of keyword collections (one per on-board piece; add
    its items' keywords to the same collection).
    """
    counts = {axis: 0 for axis in AXIS_ORDER}
    for keywords in cards:
        for axis in {KEYWORDS[k]['axis'] for k in keywords}:
            counts[axis] += 1
    return counts


def resonance_levels(counts):
    """{axis: highest reached threshold index (1..3) or 0}."""
    levels = {}
    for axis, n in counts.items():
        levels[axis] = sum(1 for threshold in RESONANCE_THRESHOLDS if n >= threshold)
    return levels


def reactions_available(keywords):
    """Reactions whose two keywords are both present in ``keywords``."""
    present = set(keywords)
    return [rid for rid, spec in REACTIONS.items() if set(spec['keys']) <= present]


# ------------------------------------------------------------------ source annotations (P0)
# (keyword, role) tuples for every existing arena source.  Battle code does not
# read these yet; coverage() and the tests do.  Empty tuple = economy / pure
# panel source that intentionally carries no mechanism keyword.
P, A, C = 'produce', 'amplify', 'consume'
SKILL_KEYWORDS = {
    'spark_chain': (('shock', P), ('spread', P)),
    'four_arm_combo': (('combo', P), ('impact', P)),
    'venom_rush': (('toxin', P), ('toxin', C)),
    'shadow_siphon': (('drain', P),),
    'flame_storm': (('spread', P), ('burn', P)),
    'psychic_blink': (('impact', P), ('last_stand', C)),
    'venom_armor': (('retaliate', P), ('toxin', P)),
    'stone_pulse': (('spread', P), ('control', P)),
    'flame_guard': (('control', P), ('retaliate', A)),
    'venom_tide': (('spread', P), ('toxin', P)),
    'twin_cannon': (('spread', P), ('impact', P)),
    'slow_field': (('drain', P), ('spread', P)),
    'healing_song': (('heal', P),),
    'cleansing_powder': (('heal', P),),
    'moon_blessing': (('shield', P),),
    'aroma_garden': (('heal', P),),
    'solar_relay': (('heal', P),),
    'star_resonance': (('charge', P),),
    'rock_spikes': (('field', P),),
    'sweeping_kick': (('impact', P),),
    'rescue_tongue': (('heal', P), ('impact', P)),
    'root_domain': (('control', P),),
    'life_pulse': (('heal', P),),
    'barrier_relay': (('shield', P),),
    'storm_conductor': (('shock', P), ('shock', C), ('spread', P)),
    'armor_pincer': (('exposed', P),),
    'gale_cross': (('control', C), ('combo', P)),
    'bull_rush': (('impact', P),),
    'frost_shelter': (('shield', P),),
    'cliff_swoop': (('impact', P),),
    'alert_tail': (('combo', P),),
    'toxic_spines': (('toxin', P), ('spread', P)),
    'mud_anchor': (('control', P),),
    'spinning_cleanup': (('spread', P),),
    'watchful_lullaby': (('charge', P),),
    'beacon_relay': (('charge', P),),
    'charged_beacon': (('shock', P), ('shock', C)),
    'fracture_vision': (('exposed', C),),
    'horn_pressure': (('control', C), ('exposed', P)),
    'moon_guard': (('drain', P), ('shield', P)),
    'iron_fault': (('impact', P),),
    'bliss_chorus': (('heal', P),),
    'cinder_eruption': (('spread', P), ('burn', C)),
    'cross_bullet': (('combo', P), ('exposed', C)),
    'dragon_crosscurrent': (('spread', P),),
    'undertow_lock': (('control', P), ('control', C), ('impact', P)),
    'crag_citadel': (('field', P), ('field', C), ('impact', P)),
    'verdant_sanctuary': (('heal', P),),
    'phantom_hex': (('burn', C), ('toxin', C), ('shock', C)),
    'frost_kiss': (('control', C),),
    'dragon_vein': (('heal', P), ('charge', P)),
    'night_plunder': (('drain', P),),
    'spiteful_wail': (('drain', P),),
    'razor_flurry': (('combo', P),),
    'icicle_aegis': (('spread', P),),
    'steel_pinion': (('impact', P),),
    'glacier_beam': (('spread', P), ('frost', P)),
    'storm_peck': (('drain', P),),
    'sky_blaze': (),
    'mind_shatter': (),
    'ancient_mind': (('drain', P),),
    'dragon_dive': (('impact', P),),
}
TRAIT_KEYWORDS = {
    'static': (('shock', P), ('retaliate', P)), 'guts': (('last_stand', C),),
    'poison_point': (('toxin', P), ('retaliate', P)), 'blaze': (('last_stand', C),),
    'sturdy': (('last_stand', P),), 'intimidate': (('daunt', P),),
    'torrent': (('last_stand', C),), 'compound_eyes': (),
    'volt_absorb': (('heal', P),), 'magic_guard': (),
    'natural_cure': (), 'healer': (('heal', A),),
    'chlorophyll': (), 'swift_swim': (),
    'venom_scales': (('toxin', P), ('retaliate', P)), 'effect_spore': (('control', P), ('retaliate', P)),
    'static_fleece': (('shock', P), ('retaliate', P)), 'poison_needles': (('toxin', P), ('retaliate', P)),
    'cursed_body': (('control', P), ('retaliate', P)), 'tangling_vines': (('control', P), ('retaliate', P)),
    'mud_wrap': (('control', P), ('retaliate', P)), 'spin_guard': (('shield', P), ('retaliate', P)),
    'galvanize': (('charge', P),), 'water_absorb': (('heal', P),), 'flash_fire': (('heal', P),),
    'competitive': (('last_stand', C),), 'anger_point': (('last_stand', C),),
    'synchronize': (('retaliate', P),), 'insomnia': (), 'clear_body': (),
    'opening_barrier': (('shield', P),), 'pressure': (('drain', P),), 'unnerve': (('daunt', P),),
    'stone_core': (('last_stand', P),), 'steel_core': (('last_stand', P),),
    'swarm': (('last_stand', C),), 'cornered': (('last_stand', C),), 'raging_tide': (('last_stand', C),),
    'crushing_grip': (('exposed', C),), 'weakness_read': (('exposed', P), ('exposed', C)),
    'rising_kick': (), 'sharpened_blades': (), 'regenerator': (('heal', P),),
    'moonlight': (('shield', P),), 'soothing_lick': (('shield', P), ('heal', C)),
    'benevolence': (('heal', C),), 'lingering_aroma': (('heal', C),), 'keen_eye': (),
    'ice_body': (('heal', P),), 'lightning_rod': (('charge', P),), 'flame_body': (('heal', P),),
    'psychic_surge': (('last_stand', C),), 'safeguard': (('last_stand', P),),
    'spectral_grasp': (('control', P), ('retaliate', P)), 'frost_absorb': (('heal', P),),
    'shed_skin': (), 'night_feed': (('drain', P), ('burn', C), ('exposed', C)),
    'nightmare_touch': (('control', P), ('retaliate', P)), 'honed_claws': (),
    'shell_armor': (('last_stand', P),), 'steel_feathers': (('control', P), ('retaliate', P)),
    'outrage': (('last_stand', C),), 'tidal_renewal': (('heal', P),),
    'charge_relay': (('charge', P),), 'ignite_pursuit': (('burn', P), ('burn', C)),
    'sheer_force': (), 'rain_dish': (('heal', P),), 'verdant_rhythm': (('heal', P),),
}
ITEM_KEYWORDS = {
    'healing_needle': (('heal', C),), 'leftovers': (('heal', P),), 'sash': (('last_stand', P),),
    'choice_band': (), 'bright_powder': (), 'focus_lens': (), 'swift_feather': (),
    'scarf_fire': (), 'scarf_water': (), 'scarf_electric': (), 'weather_stone': (), 'lucky_egg': (),
    'heart_bell': (('heal', C), ('shield', P)), 'ward_bracer': (('shield', C),),
    'clarity_charm': (('shield', P),), 'contagion_orb': (('burn', A), ('toxin', A), ('spread', P)),
    'metronome': (('combo', A),), 'heavy_boots': (), 'trap_lens': (('field', A),),
    'drain_fang': (('heal', P),), 'tide_shell': (('impact', C), ('shield', P)),
    'dew_charm': (('heal', A),), 'torrent_orb': (('charge', P),), 'pulse_band': (('combo', C), ('charge', P)),
    'relay_coil': (('charge', C), ('shield', P)), 'grounding_cloak': (),
    'storm_chime': (('impact', C), ('charge', P)), 'life_orb': (),
    'damp_rock': (), 'heat_rock': (), 'mind_crystal': (('charge', P),),
    'quick_claw': (('charge', P),), 'escape_pack': (('impact', P), ('shield', P)),
    'blast_core': (('spread', P),), 'boomerang': (('spread', P),),
    'impact_gauntlet': (('impact', P),), 'echo_bell': (('echo', P),),
    'flame_orb': (('burn', P),), 'toxic_orb': (('toxin', P),),
    'static_glove': (('shock', P), ('shock', C)), 'taunt_bell': (('control', P), ('retaliate', A)),
    'red_card': (('impact', P), ('retaliate', P)), 'weakness_policy': (('last_stand', C),),
    'reaper_scale': (('charge', P),), 'revival_seed': (('last_stand', P),),
    'rally_whistle': (('charge', C),), 'mirror_coat': (('retaliate', P),),
    'lightning_rod': (('drain', P),), 'safety_goggles': (), 'light_clay': (('shield', A),),
    'expert_belt': (), 'kings_rock': (('control', P),),
}
TECHNIQUE_KEYWORDS = {
    'cut': (('spread', P),), 'surf': (('spread', P),), 'rest': (('heal', P),),
    'rain_dance': (), 'sunny_day': (), 'thunder': (('shock', P),),
    'thunderbolt': (('shock', P),), 'ice_beam': (('frost', P),), 'toxic': (('toxin', P),),
    'earthquake': (('spread', P),), 'roar': (('impact', P),), 'rapid_spin': (),
    'stealth_rock': (('field', P),), 'taunt': (('control', P),), 'sleep_powder': (('control', P),),
    'protect': (('last_stand', C),), 'helping_hand': (('charge', C),), 'heal_bell': (('heal', P),),
}
BOND_KEYWORDS = {
    # element deep breakpoints (arena_depth.BOND_RULES)
    'rock_bulwark': (('shield', A),), 'sky_dive': (('impact', P),), 'phase_out': (('last_stand', P),),
    'tidal_overflow': (('heal', C), ('shield', P)), 'wildfire': (('burn', P),),
    'arc_chain': (('shock', P), ('spread', P)), 'thorn_snare': (('control', P), ('last_stand', C)),
    'venom_mark': (('toxin', C),), 'aftershock': (('control', P),), 'solidarity': (),
    'flurry': (('combo', P),), 'telekinesis': (('impact', P),), 'molt': (('shield', P), ('last_stand', C)),
    'deep_freeze': (('frost', P),), 'iron_reflect': (('retaliate', P),), 'ambush': (('exposed', C),),
    'dragon_scale': (('daunt', A),),
    # tactical bonds (arena_bonds.TACTICS)
    'bond_erosion': (('burn', C), ('toxin', C), ('charge', P)), 'bond_combo': (('combo', A),),
    'bond_guard': (('shield', P),), 'bond_inspiration': (('heal', C), ('charge', C)),
    'bond_frostline': (('frost', P),), 'bond_spirit': (('control', P), ('retaliate', P)),
    'bond_mindsong': (('charge', P),), 'bond_dragon_pressure': (('exposed', P), ('spread', A)),
}
AUGMENT_KEYWORDS = {
    'dual_wield': (), 'elite_squad': (), 'bond_resonance': (), 'fast_track': (), 'free_roll': (),
    'salvage': (), 'treasure_hunter': (), 'interest_master': (),
    'charge_horn': (('impact', P), ('shield', P), ('charge', P)), 'vanguard': (('shield', P),),
    'sniper_nest': (), 'undying': (('last_stand', P),), 'chain_reaction': (('spread', P),),
    'giant_slayer': (), 'executioner': (('last_stand', C),), 'mana_siphon': (('charge', P),),
    'hold_the_line': (('daunt', A),),
    'poison_catalyst': (('toxin', C), ('charge', P)), 'watch_echo': (('heal', C), ('charge', P)),
    'barrier_feedback': (('shield', C), ('charge', P)), 'native_inspiration': (('charge', C),),
    'breach_momentum': (('impact', C), ('exposed', P)), 'growth_mark': (), 'growth_bulwark': (),
    'war_drum': (), 'xp_doctrine': (),
}
SOURCE_TABLES = {'skill': SKILL_KEYWORDS, 'trait': TRAIT_KEYWORDS, 'item': ITEM_KEYWORDS,
                 'technique': TECHNIQUE_KEYWORDS, 'bond': BOND_KEYWORDS, 'augment': AUGMENT_KEYWORDS}

# Gaps the coverage report is expected to show until P4 fills them (docs/76 附录 A.1,
# docs/77 §6).  The test asserts the computed gaps equal this set, so closing or
# opening a gap is always a deliberate edit.
KNOWN_GAPS = frozenset({
    ('daunt', 'produce'), ('echo', 'produce'),
    ('daunt', 'consume'), ('drain', 'consume'), ('echo', 'consume'), ('frost', 'consume'),
    ('retaliate', 'consume'), ('spread', 'consume'),
})


def source_existing_ids():
    """Ids each annotation table must cover (current arena_v2 catalogs)."""
    import arena_skills, arena_traits, items, techniques, arena_depth, arena_bonds
    skills = {v['id'] for v in arena_skills.SKILLS.values()}
    traits = {v['id'][len('trait_'):] for v in (list(arena_traits.TRAITS.values())
                                                + list(arena_traits._TACTICAL_DEFAULTS.values())
                                                + list(arena_traits.ALTERNATIVES.values()))}
    item_ids = {k for k in items.catalog('arena_v2') if not k.endswith('_plus')}
    techs = set(techniques.ids_for('arena_v2'))
    bonds = {rule[1] for rule in arena_depth.BOND_RULES.values()} | set(arena_bonds.TACTICS)
    augments = set(arena_depth.AUGMENTS) | set(arena_depth.AUGMENT_TAGS)
    return {'skill': skills, 'trait': traits, 'item': item_ids, 'technique': techs,
            'bond': bonds, 'augment': augments}


def coverage():
    """Producer / amplifier / consumer counts per keyword across all sources.

    Card counts come from star-up pools too: every family's 2★/3★ fixed
    options count as one source each (that is what the player can pick).
    """
    table = {k: {'produce': [], 'amplify': [], 'consume': []} for k in KEYWORD_ORDER}
    for kind, rows in SOURCE_TABLES.items():
        for sid, tags in rows.items():
            for keyword, role in tags:
                table[keyword][role].append(f'{kind}:{sid}')
    for final in FAMILY_AXES:
        for star in (2, 3):
            for option in fixed_options(final, star):
                table[option['keyword']][option['role']].append(f"star:{option['id']}")
    costs = {k: sorted({route_cost(final) for final, pair in FAMILY_AXES.items() if k in pair})
             for k in KEYWORD_ORDER}
    report = {}
    for k in KEYWORD_ORDER:
        base = {role: [s for s in table[k][role] if not s.startswith('star:')] for role in ROLES}
        report[k] = {
            'name': KEYWORDS[k]['name'], 'axis': KEYWORDS[k]['axis'],
            'produce': len(table[k]['produce']), 'amplify': len(table[k]['amplify']),
            'consume': len(table[k]['consume']),
            'existing': {role: len(base[role]) for role in ROLES},
            'family_main': sum(1 for pair in FAMILY_AXES.values() if pair[0] == k),
            'family_sub': sum(1 for pair in FAMILY_AXES.values() if pair[1] == k),
            'costs': costs[k],
        }
    return report


def coverage_gaps(report=None, min_existing_produce=3, min_existing_consume=1):
    """Keyword roles the *existing* (pre-v3) sources do not cover well enough."""
    report = report or coverage()
    gaps = set()
    for k, row in report.items():
        if row['existing']['produce'] < min_existing_produce:
            gaps.add((k, 'produce'))
        if row['existing']['consume'] < min_existing_consume:
            gaps.add((k, 'consume'))
    return gaps


def main():
    report = coverage()
    print(f'{VERSION}: {len(KEYWORDS)} 词条 / {len(AXES)} 轴 / {len(REACTIONS)} 反应 / {len(FAMILY_AXES)} 条路线')
    print('词条   轴   现有(铺/增/收)  含升星池(铺/增/收)  家族主/副  费档')
    for k, row in report.items():
        e = row['existing']
        print(f"{row['name']:<4} {AXES[row['axis']]['name']:<3} {e['produce']:>3}/{e['amplify']:>2}/{e['consume']:>2}"
              f"        {row['produce']:>3}/{row['amplify']:>2}/{row['consume']:>2}"
              f"           {row['family_main']:>2}/{row['family_sub']:<2}   {row['costs']}")
    print('现有来源缺口：', sorted(coverage_gaps(report)))


if __name__ == '__main__':
    main()
