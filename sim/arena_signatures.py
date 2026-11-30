"""arena_v3 signatures: one exclusive mechanic per route (docs/80).

Every route final carries an innate 专属机制 that no other Pokémon has: a
distinct (trigger, effect) pair tied to its own native skill / trait, plus a
one-line build idea (构筑思路).  Effects are composed from the primitives that
sim/arena_v3.py implements (see ``EFFECTS`` / ``TRIGGERS`` there), so the data
here is the whole design and the tests can check uniqueness.

Spec fields
-----------
name, text   player-facing name and rule text
idea         one-line build idea (定位 / 打法)
keyword      keyword the mechanic is about (colour / axis in the UI)
on           trigger: start | cast | cast_hit | heal | energy | basic | hit | hurt |
             low | kill | knock | tick | ally_low | passive | guardian
n            basic: every n-th basic; tick: period in seconds
thr          low / ally_low: HP fraction
cond         tuple of conditions, all must hold (see arena_v3._sig_cond)
fx           tuple of effects (see arena_v3._sig_effect); the last item of each is the target selector
cd, limit    cooldown (s, per owner; per target for hit/basic with cd_target) and uses per battle
core         the defining (trigger, effect) used by the uniqueness test
"""

S = {}


def _sig(final, name, text, idea, keyword, on, fx, core, cond=(), n=None, thr=None, cd=0., limit=None,
         cd_target=False):
    S[final] = dict(name=name, text=text, idea=idea, keyword=keyword, on=on, fx=tuple(fx), core=core,
                    cond=tuple(cond), n=n, thr=thr, cd=cd, limit=limit, cd_target=cd_target)


# ------------------------------------------------------------------ 1 费
_sig(12, '催眠鳞粉', '【施法后】3 格内能量最高的敌人定身 1.2 秒并失去 8 能量（6 秒一次）',
     '控能辅助：边奶边拖慢对方核心的第一发本命', 'control', 'cast',
     [('root', 1.2, 'enemy_energy'), ('drain', 8, 'enemy_energy')], ('cast', 'root+drain@energy'), cd=6.)
_sig(31, '毒后之躯', '【受击时】攻击者叠 1 层〔剧毒〕（同一攻击者 2 秒一次）',
     '毒坦：站在前排挨打就给全场铺毒，配剧毒兑现手', 'toxin', 'hurt',
     [('marks', 'toxin', 1, 'attacker')], ('hurt', 'marks:toxin'), cd=2., cd_target=True)
_sig(68, '墙角擒拿', '【施法命中】目标受控或身后被挡住无法击退时，眩晕 1.2 秒并追加 60% 伤害',
     '推墙打手：配控制或阵地队，把敌人逼到墙角再擒拿', 'impact', 'cast_hit',
     [('stun', 1.2, 'target'), ('dmg', 'lost', .6, 'target')], ('cast_hit', 'blocked→stun'),
     cond=(('blocked_or_controlled',),))
_sig(76, '自爆落石', '【低血时】首次降到 30% 以下：对邻格敌人造成自身最大生命 12% 伤害并眩晕 1 秒',
     '残血反打的肉盾：前排扛到最后一刻再翻盘', 'last_stand', 'low',
     [('dmg', 'smax', .12, 'near1'), ('stun', 1., 'near1')], ('low', 'aoe+stun'), thr=.3, limit=1)
_sig(108, '长舌捕获', '【施法后】把 3 格内生命比例最低的敌人拉到身边并定身 1 秒（每战 3 次）',
     '拉后排：把远程脆皮拖进前排给队友集火', 'impact', 'cast',
     [('pull', 'enemy_weak'), ('root', 1., 'enemy_weak')], ('cast', 'pull'), cd=3., limit=3)
_sig(114, '缠绕藤网', '【施法命中】定身也蔓延到目标邻格一名敌人，并使目标进入 8% 破绽 3 秒',
     '群体定身：为处刑、碎冰铺路', 'control', 'cast_hit',
     [('root', 1., 'adj1'), ('expose', .08, 3., 'target')], ('cast_hit', 'root spread'))
_sig(162, '锁定猎物', '【开战】锁定 3 格内生命最低的敌人：全队对它的伤害 +12%，直到它倒下',
     '开局点杀：带着全队追同一个目标', 'exposed', 'start',
     [('hunt', .12, 'enemy_weak')], ('start', 'hunt'))
_sig(164, '夜视侦察', '【开战】全场能量最高的敌人失去 15 能量并进入 10% 破绽 5 秒',
     '侦察兵：开局针对对方核心，延后它的大招', 'drain', 'start',
     [('drain', 15, 'enemy_energy_all'), ('expose', .10, 5., 'enemy_energy_all')], ('start', 'drain+expose@core'))
_sig(171, '诱饵之光', '【施法后】3 格内能量最高的敌人进入 12% 破绽 3 秒（4 秒一次）',
     '充能兼标记：给队友回能的同时点亮集火目标', 'exposed', 'cast',
     [('expose', .12, 3., 'enemy_energy')], ('cast', 'expose@energy'), cd=4.)
_sig(26, '电光一闪', '【普攻第 3 次】目标与 2 格内另一名敌人各叠 1 层〔感电〕，后者受到 60% 传导伤害',
     '低费感电引擎：靠普攻节奏把麻痹铺满全场', 'shock', 'basic',
     [('marks', 'shock', 1, 'target'), ('dmg', 'lost', .6, 'other2'), ('marks', 'shock', 1, 'other2')], ('basic', 'chain'), n=3)
_sig(40, '催眠曲', '【施法后】2 格内最近的敌人睡眠，并被〔威压〕15% 4 秒（6 秒一次）',
     '歌唱控场奶：睡眠打断对方，配不打醒目标的远程', 'daunt', 'cast',
     [('status', 'sleep', 'nearest'), ('daunt', .15, 4., 'nearest')], ('cast', 'sleep'), cd=6.)
_sig(195, '泥沼陷阱', '【受击时】在攻击者脚下铺岩钉并定身它 1.2 秒（5 秒一次）',
     '挨打铺场：配推人队打钉刺', 'field', 'hurt',
     [('spikes', 'attacker'), ('root', 1.2, 'attacker')], ('hurt', 'spikes'), cd=5.)
_sig(211, '膨胀毒刺', '【低血时】首次降到 50% 以下：邻格所有敌人叠 3 层〔剧毒〕，自身获得 15% 护盾',
     '毒针前锋：冲进人堆，残血时炸出一圈毒', 'toxin', 'low',
     [('marks', 'toxin', 3, 'near1'), ('shield', .15, 'self')], ('low', 'toxin burst'), thr=.5, limit=1)
_sig(106, '飞膝连踢', '【普攻第 3 次】把目标击退 1 格并追加攻击 20% 伤害',
     '推人前锋：普攻节奏里不停把敌人踢进岩钉或墙角', 'impact', 'basic',
     [('dmg', 'atk', .20, 'target'), ('push', 'target')], ('basic', 'push'), n=3)
_sig(237, '回旋反踢', '【受击时】把邻格攻击者推开 1 格（5 秒一次）',
     '近战克星：保护后排不被贴脸', 'retaliate', 'hurt',
     [('push', 'attacker')], ('hurt', 'push attacker'), cond=(('adjacent',),), cd=5.)
_sig(272, '雨中舞步', '【施法后】2 格内攻击最高的队友 3 秒攻速 +25%',
     '加速奶：把每次施法转成主C的输出节奏', 'charge', 'cast',
     [('haste', .25, 3., 'ally_atk')], ('cast', 'haste ally'))
_sig(286, '缠身孢子', '【普攻第 3 次】使目标定身 1 秒并追加 30% 伤害',
     '连击控场：普攻里夹带定身，配处刑与控后收割', 'control', 'basic',
     [('root', 1., 'target'), ('dmg', 'lost', .3, 'target')], ('basic', 'root'), n=3)
_sig(306, '铁壁挑衅', '【开战】获得 15% 护盾，嘲讽邻格敌人 2 秒',
     '开局吸火：配盾反、反击装备', 'retaliate', 'start',
     [('shield', .15, 'self'), ('taunt', 2., 'near1')], ('start', 'taunt'))

# ------------------------------------------------------------------ 2 费
_sig(3, '寄生种子', '【施法命中】目标叠 2 层〔剧毒〕，2 格内生命最低的队友再回复 4%',
     '毒奶：一边吸血一边铺毒，配灼烧凑爆燃', 'toxin', 'cast_hit',
     [('marks', 'toxin', 2, 'target'), ('heal', .04, 'ally_low')], ('cast_hit', 'toxin+heal'))
_sig(6, '烈焰之翼', '【低血时】首次降到 50% 以下：5 秒攻速 +30%，2 格内敌人各叠 2 层〔灼烧〕',
     '背水火C：越残越凶，残血时把全场点燃', 'burn', 'low',
     [('haste', .30, 5., 'self'), ('marks', 'burn', 2, 'near2')], ('low', 'haste+burn'), thr=.5, limit=1)
_sig(9, '水炮冲散', '【施法命中】主目标的邻格敌人也被击退 1 格',
     '阵型破坏者：一炮冲散抱团的敌人', 'impact', 'cast_hit',
     [('push', 'adj')], ('cast_hit', 'push adj'))
_sig(34, '毒角穿刺', '【施法命中】目标〔剧毒〕≥3 层时引爆：每层 3% 最大生命伤害并击退',
     '收毒主C：队友铺毒，自己一角引爆', 'toxin', 'cast_hit',
     [('detonate', 'toxin', .03, 'target'), ('push', 'target')], ('cast_hit', 'detonate toxin'),
     cond=(('marks', 'toxin', 3),))
_sig(45, '毒粉转嫁', '【治疗时】净化被治疗队友的一个异常，并给 2 格内最近的敌人叠 3 层〔剧毒〕',
     '解毒反打：把队友身上的异常变成敌人的毒', 'toxin', 'heal',
     [('cleanse', 'patient'), ('marks', 'toxin', 3, 'nearest')], ('heal', 'cleanse→toxin'), cd=2.)
_sig(59, '烈焰挑衅', '【施法后】被自己嘲讽的敌人各叠 2 层〔灼烧〕',
     '火坦：嘲讽来的敌人都被点燃，配灼烧兑现', 'burn', 'cast',
     [('marks', 'burn', 2, 'taunted')], ('cast', 'burn taunted'))
_sig(73, '水母毒云', '【开战】2 格内所有敌人叠 2 层〔剧毒〕',
     '开局铺毒：第一秒就让剧毒斜坡开始爬', 'toxin', 'start',
     [('marks', 'toxin', 2, 'near2')], ('start', 'toxin aoe'))
_sig(94, '暗夜催眠', '【施法命中】目标能量 ≤35 时使其睡眠，并受到 6% 最大生命伤害（5 秒一次）',
     '抽干再催眠：配掠能队把对方核心锁死', 'drain', 'cast_hit',
     [('status', 'sleep', 'target'), ('dmg', 'tmax', .06, 'target')], ('cast_hit', 'sleep@low energy'),
     cond=(('energy_le', 35),), cd=5.)
_sig(208, '铁尾锁喉', '【开战】把 3 格内最近的敌人拉到身边并定身 1.5 秒',
     '开局抓人：把敌方突进手拽到自己脚下', 'control', 'start',
     [('pull', 'nearest3'), ('root', 1.5, 'nearest3')], ('start', 'pull+root'))
_sig(242, '幸福蛋壳', '【治疗时】被治疗的队友额外获得 6% 护盾（每名队友 4 秒一次）',
     '厚奶：每口奶都附带护盾，配盾反、守护队', 'shield', 'heal',
     [('shield', .06, 'patient')], ('heal', 'heal+shield'), cd=4., cd_target=True)
_sig(122, '反射之墙', '【施法后】护盾目标 3 秒内受到的直接伤害反弹 20%',
     '反伤辅助：让敌人打谁都疼，配挑衅铃', 'retaliate', 'cast',
     [('reflect', .20, 3., 'ally_low')], ('cast', 'reflect buff'))
_sig(127, '断头钳', '【直接命中】带〔破绽〕且生命 ≤30% 的目标直接被击倒（每战 2 次）',
     '破绽处决：自己的破甲夹击铺破绽，残血就收头', 'exposed', 'hit',
     [('execute', 'target')], ('hit', 'execute'), cond=(('exposed',), ('hp_le', .30)), limit=2)
_sig(130, '暴怒', '【施法命中】2 格内所有敌人被〔威压〕8% 4 秒',
     '冲阵压制：一口气压低周围敌人的输出', 'daunt', 'cast_hit',
     [('daunt', .08, 4., 'near2')], ('cast_hit', 'daunt aoe'))
_sig(134, '溶化', '【低血时】首次降到 50% 以下：获得 18% 护盾并嘲讽 2 格内敌人 2 秒',
     '残血吸火：用血线骗敌人的火力', 'heal', 'low',
     [('shield', .18, 'self'), ('taunt', 2., 'near2')], ('low', 'shield+taunt'), thr=.5, limit=1)
_sig(135, '电荷充能', '【施法命中】目标和其邻格敌人各叠 1 层〔感电〕，2 格内攻击最高的队友 +10 能量',
     '电系引擎：铺感电的同时给主C充能', 'shock', 'cast_hit',
     [('marks', 'shock', 1, 'target'), ('marks', 'shock', 1, 'adj'), ('energy', 10, 'ally_atk')],
     ('cast_hit', 'shock+charge'))
_sig(136, '火花飞溅', '【普攻命中】目标与其邻格一名敌人各叠 1 层〔灼烧〕（2 秒一次）',
     '近身点火：贴脸打，把火溅到身边一圈', 'burn', 'hit',
     [('marks', 'burn', 1, 'target'), ('marks', 'burn', 1, 'adj1')], ('hit', 'burn splash'),
     cond=(('basic',),), cd=2.)
_sig(196, '晨光指引', '【施法命中】目标进入 10% 破绽 4 秒，2 格内攻击最高的队友下一次本命 +15%',
     '主C的副官：标记目标，给主C的大招加码', 'exposed', 'cast_hit',
     [('expose', .10, 4., 'target'), ('next_bonus', .15, 'ally_atk')], ('cast_hit', 'expose+buff ally'))
_sig(197, '月之守护', '【施法命中】掠走目标 10 能量，2 格内生命最低的队友获得 8% 护盾',
     '掠能护卫：拖慢敌人，保护脆皮', 'drain', 'cast_hit',
     [('drain', 10, 'target'), ('shield', .08, 'ally_low')], ('cast_hit', 'drain+shield'))
_sig(36, '月光净化', '【施法后】2 格内生命最低的队友回复 6% 并净化一个异常',
     '解控奶盾：反制控制队', 'shield', 'cast',
     [('heal', .06, 'ally_low'), ('cleanse', 'ally_low')], ('cast', 'heal+cleanse'))
_sig(181, '电光信标', '【施法命中】标记目标 6 秒：全队对它的直接命中各叠 1 层〔感电〕（每人每秒一次）',
     '全队感电：让所有队友都变成感电来源', 'shock', 'cast_hit',
     [('beacon', 6., 'target')], ('cast_hit', 'beacon'))
_sig(198, '夜袭连杀', '【击倒时】获得 40 能量，3 格内生命最低的敌人进入 12% 破绽 3 秒',
     '刺客：一个人头接下一个，配处刑', 'drain', 'kill',
     [('energy', 40, 'self'), ('expose', .12, 3., 'enemy_weak')], ('kill', 'energy+expose'))
_sig(200, '梦魇吞噬', '【施法命中】受控的目标再失去 10 能量并受到 10% 最大生命伤害',
     '控后收割：配睡眠、定身队', 'control', 'cast_hit',
     [('drain', 10, 'target'), ('dmg', 'tmax', .10, 'target')], ('cast_hit', 'controlled bonus'),
     cond=(('controlled',),))
_sig(214, '超级角击', '【低血时】首次降到 50% 以下：下一次本命 +40%，5 秒攻速 +25%',
     '残血爆发：把一次大招打到最痛', 'last_stand', 'low',
     [('next_bonus', .40, 'self'), ('haste', .25, 5., 'self')], ('low', 'next cast'), thr=.5, limit=1)
_sig(215, '冰爪', '【普攻第 3 次】目标叠 1 层〔寒霜〕并受到 30% 追加伤害',
     '连击冻人：普攻把敌人一点点冻住', 'frost', 'basic',
     [('marks', 'frost', 1, 'target'), ('dmg', 'lost', .3, 'target')], ('basic', 'frost'), n=3)
_sig(124, '恶魔之吻', '【施法命中】目标叠 2 层〔寒霜〕；受控的目标再受到 9% 最大生命伤害',
     '冰控法师：减速、冰冻、打控', 'frost', 'cast_hit',
     [('marks', 'frost', 2, 'target'), ('dmg_if_controlled', 'tmax', .09, 'target')], ('cast_hit', 'frost'))
_sig(125, '雷电拳', '【普攻命中】带〔感电〕或麻痹的目标追加 50% 伤害并再叠 1 层〔感电〕（每秒一次）',
     '麻痹收割：配感电铺场', 'shock', 'hit',
     [('dmg', 'lost', .5, 'target'), ('marks', 'shock', 1, 'target')], ('hit', 'para bonus'),
     cond=(('shocked',), ('basic',)), cd=1.)
_sig(254, '速度提升', '【普攻命中】连续打同一目标，每次攻速 +5%（最多 +30%，换目标清空）',
     '单点速攻：盯住一个目标越打越快', 'combo', 'hit',
     [('ramp', .05, .30, 'self')], ('hit', 'ramp haste'), cond=(('basic',),))
_sig(257, '自信过剩', '【击倒时】本场攻速 +10%（最多 3 层）',
     '滚雪球：越杀越快，配收割与处刑', 'combo', 'kill',
     [('kill_stack', 3, 'self')], ('kill', 'stack haste'))
_sig(260, '泥巴炸弹', '【施法命中】在目标脚下铺岩钉，目标被〔威压〕15% 3 秒',
     '阵地坦：一炮铺场，配推人打钉刺', 'field', 'cast_hit',
     [('spikes', 'target'), ('daunt', .15, 3., 'target')], ('cast_hit', 'spikes+daunt'))
_sig(334, '棉花护体', '【施法后】2 格内所有队友获得 5% 护盾并 +5 能量',
     '群体辅助：小盾小能量覆盖全队', 'heal', 'cast',
     [('shield', .05, 'allies2'), ('energy', 5, 'allies2')], ('cast', 'team shield+energy'))
_sig(350, '神秘之泉', '【队友危急】2 格内队友首次降到 30% 以下时，为其回复 15%（每名队友一次）',
     '保命奶：专门救急，配背水队', 'last_stand', 'ally_low',
     [('heal', .15, 'patient')], ('ally_low', 'rescue heal'), thr=.3)

# ------------------------------------------------------------------ 3 费
_sig(65, '念力重放', '【施法命中】对带〔破绽〕的目标追加 30% 回响',
     '回响刺客：先破绽再瞬移斩首', 'echo', 'cast_hit',
     [('echo', .30, 'target')], ('cast_hit', 'echo@exposed'), cond=(('exposed',),))
_sig(80, '慢吞吞', '【受击时】掠走攻击者 6 能量，自己回复 3%（2 秒一次）',
     '掠能坦：越挨打越拖慢对面', 'drain', 'hurt',
     [('drain', 6, 'attacker'), ('heal', .03, 'self')], ('hurt', 'drain attacker'), cd=2.)
_sig(91, '贝壳连射', '【施法命中】再连发 3 枚冰锥，各 22% 伤害并各叠 1 层〔寒霜〕',
     '冰冻炮台：一次大招直接把目标冻住', 'frost', 'cast_hit',
     [('multihit', .22, 3, 'frost', 'target')], ('cast_hit', 'multihit frost'))
_sig(230, '龙之波动', '【施法命中】主目标和邻格敌人都进入 10% 破绽 3 秒',
     '群体破绽：为全队打开集火窗口', 'exposed', 'cast_hit',
     [('expose', .10, 3., 'target'), ('expose', .10, 3., 'adj')], ('cast_hit', 'expose aoe'))
_sig(121, '宇宙之力', '【充能时】被它充能的队友，下一次本命追加 50% 回响',
     '回响电池：让主C的大招打两次', 'echo', 'energy',
     [('echo_next', .50, 'recipient')], ('energy', 'echo next'))
_sig(212, '子弹拳', '【开战】获得 40 能量，首次本命 +30%',
     '先手爆发：开局就是一发大招', 'combo', 'start',
     [('energy', 40, 'self'), ('next_bonus', .30, 'self')], ('start', 'energy+first cast'))
_sig(128, '怒火冲撞', '【低血时】首次降到 50% 以下：净化异常，3 秒免疫控制，攻速 +30%',
     '不可阻挡：反控制的前排冲锋', 'last_stand', 'low',
     [('cleanse', 'self'), ('ctrl_immune', 3., 'self'), ('haste', .30, 3., 'self')], ('low', 'unstoppable'),
     thr=.5, limit=1)
_sig(131, '冰之歌', '【开战】全体队友获得 10% 护盾，3 格内敌人叠 1 层〔寒霜〕',
     '冰盾指挥：开局护全队，配寒霜与碎冰', 'shield', 'start',
     [('shield', .10, 'team'), ('marks', 'frost', 1, 'near3')], ('start', 'team shield+frost'))
_sig(142, '岩石封锁', '【击退时】被击退的敌人失去 10 能量（2 秒一次）',
     '推人断能：每次击退都延后敌人的大招', 'drain', 'knock',
     [('drain', 10, 'target')], ('knock', 'drain'), cd=2.)
_sig(149, '多重鳞片', '【被动】满生命时受到的第一次直接伤害减半',
     '龙之霸主：先扛住开局爆发再背水反打', 'last_stand', 'passive',
     [('multiscale',)], ('passive', 'multiscale'))
_sig(154, '芳香疗法', '【施法后】2 格内队友 3 秒内受到伤害 -15%，并各净化一个异常',
     '团队减伤：在对方爆发窗口罩住全队', 'heal', 'cast',
     [('dr', .15, 3., 'allies2'), ('cleanse', 'allies2')], ('cast', 'team dr'))
_sig(157, '喷火', '【施法命中】目标〔灼烧〕≥3 层时引燃，并返还 15 能量',
     '引燃循环：引燃回能，再铺再引', 'burn', 'cast_hit',
     [('ignite', 'target'), ('energy', 15, 'self')], ('cast_hit', 'ignite+refund'), cond=(('marks', 'burn', 3),))
_sig(160, '鳄鱼咬', '【普攻命中】受控的目标追加 30% 伤害并延长定身 0.5 秒（每秒一次）',
     '控后撕咬：配定身、冰冻队', 'control', 'hit',
     [('dmg', 'lost', .3, 'target'), ('root_extend', .5, 'target')], ('hit', 'controlled bite'),
     cond=(('controlled',), ('basic',)), cd=1.)
_sig(227, '钢翼撒钉', '【开战】在正前方的敌人脚下铺岩钉，自身获得 10% 护盾',
     '钉刺开局：配一切推人的队友', 'field', 'start',
     [('spikes', 'front'), ('shield', .10, 'self')], ('start', 'spikes'))
_sig(248, '沙暴', '【每 3 秒】所有敌人受到 0.8% 最大生命伤害，并被〔威压〕4% 3 秒',
     '持续压制：全场磨血、全场降伤', 'daunt', 'tick',
     [('dmg', 'tmax', .008, 'all'), ('daunt', .04, 3., 'all')], ('tick', 'sandstorm'), n=3.)
_sig(282, '守护挺身', '【守护】2 格内队友受到致命伤时保留 1 生命并获得 15% 护盾，自己失去 15% 生命（每战一次）',
     '替身守护：保住主C的命', 'shield', 'guardian',
     [('guard_ally', .15)], ('guardian', 'save ally'), limit=1)
_sig(359, '灾祸之爪', '【被动】本命对生命低于 50% 的目标伤害 +35%',
     '收割者：等队友打残再出手', 'exposed', 'passive',
     [('reap', .35)], ('passive', 'reap'))
_sig(373, '流星群', '【施法命中】目标邻格敌人受到 50% 溅射并被〔威压〕10% 3 秒',
     '龙系清场：一发大招压低一片', 'daunt', 'cast_hit',
     [('dmg', 'lost', .5, 'adj'), ('daunt', .10, 3., 'adj')], ('cast_hit', 'splash daunt'))
_sig(376, '磁力反冲', '【击退时】自身获得 6% 护盾（1 秒一次）',
     '推人回盾：越推越硬，配冲击护手', 'shield', 'knock',
     [('shield', .06, 'self')], ('knock', 'shield'), cd=1.)

# ------------------------------------------------------------------ 4–5 费
_sig(144, '暴风雪', '【每 4 秒】所有敌人叠 1 层〔寒霜〕',
     '全场冰封：慢慢冻住整个敌阵', 'frost', 'tick',
     [('marks', 'frost', 1, 'all')], ('tick', 'blizzard'), n=4.)
_sig(145, '避雷电击', '【受击时】攻击者叠 1 层〔感电〕，自身 +5 能量（2 秒一次）',
     '感电电池：挨打就充电、就麻痹对手', 'shock', 'hurt',
     [('marks', 'shock', 1, 'attacker'), ('energy', 5, 'self')], ('hurt', 'shock attacker'), cd=2.)
_sig(146, '浴火重生', '【低血时】首次降到 30% 以下：回复 40% 生命，2 格内敌人各叠 3 层〔灼烧〕',
     '不死鸟：一次重生，一次全场点燃', 'burn', 'low',
     [('heal', .40, 'self'), ('marks', 'burn', 3, 'near2')], ('low', 'rebirth'), thr=.3, limit=1)
_sig(150, '精神击碎', '【被动】本命伤害 +15%，且无视目标的威压',
     '纯粹火力：最高威力的本命，不怕被压制', 'echo', 'passive',
     [('pierce', .15)], ('passive', 'pierce'))
_sig(151, '梦幻之愿', '【开战】全体队友 +10 能量，并获得 5% 护盾',
     '全能起手：给任何队伍一个更快的开局', 'echo', 'start',
     [('energy', 10, 'team'), ('shield', .05, 'team')], ('start', 'team energy'))

SIGNATURES = S


def signature(final):
    return SIGNATURES.get(final)


def view(final):
    spec = SIGNATURES.get(final)
    if spec is None:
        return None
    return {'name': spec['name'], 'text': spec['text'], 'idea': spec['idea'], 'keyword': spec['keyword']}


# ------------------------------------------------------------------ build cards (构筑卡)
# Partners and items come from data/arena_v3_builds.json, produced by
#   python3 sim/keyword_lab.py --battles 200000 --workers 48 --seed 900001 --builds data/arena_v3_builds.json
# (pair synergy = win together - separate strengths).  Routes without lab data
# (legendaries) fall back to reaction-completing partners.
_BUILDS = None


def _builds():
    global _BUILDS
    if _BUILDS is None:
        import json
        from pathlib import Path
        path = Path(__file__).resolve().parent.parent / 'data' / 'arena_v3_builds.json'
        _BUILDS = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    return _BUILDS


def _name(final):
    from data import pokedex
    return pokedex().species_record(final).get('name_zh') or str(final)


def _structural_partners(final, top=3):
    import arena_keywords as kw
    main, sub = kw.FAMILY_AXES[final]
    mine = {main, sub}
    rows = []
    for other, (m2, s2) in kw.FAMILY_AXES.items():
        if other == final:
            continue
        score = 0
        for spec in kw.REACTIONS.values():
            keys = set(spec['keys'])
            if keys & mine and keys & {m2, s2} and keys <= mine | {m2, s2} and not keys <= mine:
                score += 2 if m2 in keys else 1
        if score:
            rows.append((-score, kw.route_cost(other), other))
    picked = [other for _, _, other in sorted(rows)[:top]]
    if len(picked) < top:
        # Self-contained routes (闪电鸟 already holds both keys of 过载): same-axis teammates.
        axes = {kw.KEYWORDS[k]['axis'] for k in mine}
        same = sorted((kw.route_cost(o), o) for o, (m2, _) in kw.FAMILY_AXES.items()
                      if o != final and o not in picked and kw.KEYWORDS[m2]['axis'] in axes)
        picked += [o for _, o in same[:top - len(picked)]]
    return picked


def build_card(final):
    """Player-facing 构筑卡 for one route: signature, idea, partners, items, counters."""
    import arena_keywords as kw
    import items as items_mod
    spec = SIGNATURES.get(final)
    if spec is None:
        return None
    main, sub = kw.FAMILY_AXES[final]
    data = _builds().get(str(final), {})
    partners = [{'final': row['final'], 'name': _name(row['final']), 'synergy': row['synergy']}
                for row in data.get('partners', []) if row['synergy'] > 0]
    if not partners:
        partners = [{'final': other, 'name': _name(other), 'synergy': None} for other in _structural_partners(final)]
    gear = [{'item': row['item'], 'name': items_mod.FINISHED.get(row['item'], {}).get('name', row['item']),
             'gain': row['gain']} for row in data.get('items', []) if row['gain'] > 0]
    reactions = [rid for rid, r in kw.REACTIONS.items() if main in r['keys'] or sub in r['keys']]
    return {'signature': view(final), 'idea': spec['idea'], 'partners': partners, 'items': gear,
            'reactions': [{'id': rid, 'name': kw.REACTIONS[rid]['name'],
                           'keys': [kw.KEYWORDS[k]['name'] for k in kw.REACTIONS[rid]['keys']]} for rid in reactions],
            'counter': kw.KEYWORDS[main]['counter'], 'source': 'lab' if data else 'rules'}


# ------------------------------------------------------------------ arena_v4: signature as the trait
def trait_view(piece):
    """arena_v4 (docs/83): the signature fills the trait slot of every card view.

    Shaped like arena_traits.for_species rows so existing trait panels render it.
    Branching families show nothing until the route is chosen (like battles).
    """
    import arena_keywords as kw
    import arena_skills
    try:
        final = kw.route_final(piece.species_id, getattr(piece, 'branch_id', None))
    except KeyError:
        return None
    spec = SIGNATURES.get(final)
    if spec is None:
        return None
    import re
    trigger = re.match(r'【([^】]+)】', spec['text'])
    card = build_card(final)
    limits = []
    if spec['cd']:
        limits.append(f"冷却 {spec['cd']:g} 秒")
    return {'id': f'sig:{final}', 'name': spec['name'], 'description': spec['text'],
            'category': arena_skills.skill_of(final).get('role', 'attack'),
            'trigger': trigger.group(1) if trigger else spec['on'],
            'tags': [kw.KEYWORDS[spec['keyword']]['name'], '专属'],
            'cooldown': spec['cd'] or 0, 'limit': spec['limit'],
            'playstyle': spec['idea'], 'synergy': [p['name'] for p in card['partners']],
            'counterplay': card['counter'], 'source_label': '专属机制',
            'fixed': True, 'selectable': False, 'default': True, 'choice': None,
            'unlock_challenge': None, 'arena_only': True, 'signature': True, 'sid': piece.species_id}
