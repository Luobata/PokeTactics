"""Shared eight-component inventory with classic and arena recipe catalogs.

设计定稿见 docs/07-items.md（概念稿）、S2 §1.5（2026-09-14 修订：
通信进化唯一通道 = 进化石）、S4 §5.2（野怪轮掉落留 S5）。落地语义
（v1 裁定，读数见 reports/s5-items-2026-09-14.md；平衡修订见
reports/items-balance-2026-09-14.md）：

- 两层结构：野怪轮掉组件 → 两两合成成品（允许同组件×2，如疾风羽）；
- 每单位 1 格（OwnedPiece.item，None = 空手）；卖棋自动卸回仓库；
  3 合 1 进化继承装备（shop.try_combine）；
- 掉落（docs/07 §1「每 5 轮野怪轮保底 1 组件，掉落表按玩家血量加权
  （落后方双倍权重）」的 v1 读法）：每位存活玩家每野怪轮保底 1 组件
  （组件种类随机），另加发 2 件按血量加权分发（hp 不高于存活均值者
  权重×2）——「按人头保底 + 加发追赶」双轨。全部随机走 pve 子流的
  掉落 counter 段（PVE_DROP_COUNTER 起，与掉金的 counter=i 互不位移）；
- 装备效果只复用现有结算维度（照 S3 synergy_* 的中性默认模式加 item_*
  字段，combat.Unit 默认 0/None）：攻击/特攻、攻速、回能、减伤、
  系别伤害、回血、闪避、披带。本模块零随机、零 IO；
- 进化石（任意两组件的兜底配方）：装备在通信进化族中段形态
  （勇基拉/豪力/鬼斯通，S2 §1.5 名单）上即触发通信进化（入场即进化，
  装备不消耗）；**通信进化的唯一通道**（2026-09-14 用户裁定：原
  「3 合 1 持装备」门删除——50 局仅触发 1 次、与进化石实质互斥）；
  8s 冷却是渲染语义，sim 按「每 bot 每局一次」限；
- 幸运蛋：持有者每轮 +1 金，全场（8 bot 合计）限 2 件；
- 天气石：S11 天气未实装，v1 折算为减伤 8%（S11 落地后改为主动改一次
  天气，docs/05 联动条款）；专爱头巾的「锁定当前目标」在自动战斗里
  已由目标滞回近似（combat._target），v1 不加独立结算（docs/07 §6-2
  开放问题）。

配方冲突裁定：docs/07 成品表里「剩饭 = 防+铃」与「幸运蛋 = 铃+防」
同一对组件（表格自纠错留下的撞车）——按纠错后的剩饭配方执行，幸运蛋
改拿被划掉的「头带+贝壳铃」组合（均为经济向组件，语义自洽）。

2026-09-14 平衡修订（读数见 reports/items-balance-2026-09-14.md，
同种子前后对照）：
- 天气石配方 伤组件+硬石（3 对）→ **硬石头×2 / 磁铁+硬石头**：v1 的
  三对宽配方让它吸走所有「缺磁铁的伤组件」成为第一霸主（快照口径
  17-19%，围巾+天气家族 44.7%）。v2 只留硬石头×2 又过窄（4.6% 低于
  5% 底线）——终版改成「守卫最严的两种防御料的余料折算」：剩饭/
  披带/亮粉先吃硬石头，天气石只从真余料（硬石头×2 或落单磁铁×
  硬石头）里出，伤组件全部让给围巾；
- 黄围巾加 **雷之石碎片×2** 配方：电系棋子稀缺（池内 5 只），单靠
  「碎片+磁铁」+同系门时黄围巾终局 3.7-3.8% 低于 5% 底线；双碎片
  给电系承诺型阵容一个碎片出口（同组件合成先例同上）。
"""

from typing import Dict, List, Optional, Tuple
import tactics

# ---- 模块级开关（模式照抄 synergy.SYNERGIES_ON，默认关，主线裁定后翻开）----
# 由 sim/experiment_items.py 切换臂；match 层（掉落/幸运蛋/通信进化门）与
# bots 层（合成/装备策略）读它。战斗层不读开关：comp 里出现 (Piece, item)
# 二元组就施加——prototype 传裸 Piece，天然无装备。
ITEMS_ON = True  # 2026-09-14 成套翻开（用户批准；见 reports/flip-all-baseline-2026-09-14.md）


def items_on() -> bool:
    return ITEMS_ON


# ---- 组件（8 种，野怪轮掉落；docs/07 §1）----
# 顺序即合成兜底时的消费序（确定性，宪法 2.2）
COMPONENT_ORDER: Tuple[str, ...] = (
    "band",        # 力量头带（物攻倾向）
    "hardstone",   # 硬石头（物防倾向）
    "magnet",      # 磁铁线圈（特攻倾向）
    "shoes",       # 加速鞋（攻速倾向）
    "bell",        # 贝壳铃（回能倾向）
    "charcoal",    # 木炭（火伤+）
    "mysticwater", # 神秘水滴（水伤+）
    "spark",       # 雷之石碎片（电伤+）
)
COMPONENT_NAMES: Dict[str, str] = {
    "band": "力量头带", "hardstone": "硬石头", "magnet": "磁铁线圈",
    "shoes": "加速鞋", "bell": "贝壳铃", "charcoal": "木炭",
    "mysticwater": "神秘水滴", "spark": "雷之石碎片",
}

# ---- 成品：经典基础装备与竞技专用机制装备 ----
# pairs：该成品的具体配方（组件对，同组件允许 ×2）；None = 任意两组件
# （进化石兜底）。效果字段 = items.apply_to_unit 写进 Unit 的维度。
FINISHED: Dict[str, dict] = {
    "healing_needle": {"name": "封疗针", "pairs": (("band", "charcoal"),),
                       "healing_reduction": 0.60, "duration": 8.0},
    "leftovers":     {"name": "剩饭", "pairs": (("hardstone", "bell"),),
                      "heal": 0.015},                    # 每秒回 1.5% maxHP
    "sash":          {"name": "气势披带", "pairs": (("band", "hardstone"),),
                      "sash": True},                     # 致命伤保留 1 HP（一次/场）
    "choice_band":   {"name": "专爱头巾", "pairs": (("band", "magnet"),),
                      "atk": 0.35},                      # 攻/特攻 +35%（锁目标 v1 不建模）
    "bright_powder": {"name": "亮粉", "pairs": (("hardstone", "shoes"),),
                      "dodge": 0.15},                    # 被击 15% 闪避
    "focus_lens":    {"name": "聚光镜", "pairs": (("magnet", "bell"),),
                      "ult_dmg": 0.25},                  # 大招 +25%
    "swift_feather": {"name": "疾风羽", "pairs": (("shoes", "shoes"),),
                      "speed": 0.25},                    # 攻速 +25%（同组件合成）
    "scarf_fire":    {"name": "红围巾", "pairs": (("charcoal", "magnet"),),
                      "type_dmg": {"FIRE": 0.30}},       # 火系伤 +30%
    "scarf_water":   {"name": "蓝围巾", "pairs": (("mysticwater", "magnet"),),
                      "type_dmg": {"WATER": 0.30}},
    "scarf_electric": {"name": "黄围巾",
                       "pairs": (("spark", "magnet"),
                                 ("spark", "spark")),
                       "type_dmg": {"ELECTRIC": 0.30}},
    "weather_stone": {"name": "天气石",
                      "pairs": (("hardstone", "hardstone"),
                                ("magnet", "hardstone")),
                      "dr": 0.08},                       # v1 折算减伤（S11 后改主动天气）
    "lucky_egg":     {"name": "幸运蛋", "pairs": (("band", "bell"),),
                      "gold_per_round": 1},              # 每轮 +1 金，全场限 2
    "evo_stone":     {"name": "进化石", "pairs": None,
                      "stone": True},                    # 通信进化 catalyst（不消耗）
    "heart_bell":    {"name": "护心铃", "pairs": (("bell", "bell"),),
                      "arena_only": True,
                      "description": "原生技能对其他队友的实际回复达到其最大生命的 5%，为一位队友提供 8% 最大生命护盾、持续 3 秒；携带者冷却 4 秒。护盾不叠加，自疗、被动回复和睡觉不触发。"},
    "ward_bracer":  {"name": "守势护腕", "pairs": (("band", "shoes"),),
                      "arena_only": True, "shield_threshold": .08,
                      "basic_bonus": 1.0, "charge_duration": 4.,
                      "cooldown": 4., "limit": 3,
                      "description": "任意来源的护盾在同一连续护盾周期内实际吸收累计达到自身最大生命的 8%，蓄力 4 秒；下一次有效普攻伤害翻倍。冷却 4 秒，每战最多 3 次。更强护盾刷新不重置累计或同周期资格，过期、耗尽才开始新周期；不强化技能和反伤。"},
    "clarity_charm": {"name": "清明坠饰", "pairs": (("bell", "charcoal"),),
                      "arena_only": True, "shield_fraction": .08,
                      "shield_duration": 3., "cooldown": 4., "limit": 3,
                      "description": "原生技能成功净化其他队友的一个主要异常后，为该队友提供 8% 最大生命护盾、持续 3 秒。冷却 4 秒，每战最多 3 次。护盾不叠加，自我净化、空净化、治疗和被动效果不触发。"},
    "contagion_orb": {"name": "扩散宝珠", "pairs": (("shoes", "charcoal"),),
                      "arena_only": True, "dot_ticks": 3, "cooldown": 4., "limit": 2,
                      "description": "同一存活敌人累计受到携带者归属的 3 次实际灼伤或毒伤跳伤后，向其邻格一名存活、无主要异常且不免疫的敌人传播同种异常。护盾全额吸收不计数，传播不立即造成伤害、传播产物不再传播；每原目标每战最多一次，携带者冷却 4 秒、每战最多 2 次。自身必须存活，净化、免疫和散站可反制。"},
    "metronome":     {"name": "节拍器", "pairs": (("band", "band"),),
                      "arena_only": True, "speed_per_stack": .15,
                      "max_stacks": 3, "duration": 4.,
                      "description": "对同一敌人每次实际扣除生命的普攻获得一层节拍，每层攻速提高 15%，最多 3 层。换普攻目标或 4 秒没有有效普攻清层；闪避和护盾全额吸收不增层也不续时。提高攻击与施法的行动频率，不加移速；本命技能、教学、侧击、毒伤与反伤不增层。"},
    "heavy_boots":   {"name": "厚底靴", "pairs": (("shoes", "bell"),),
                      "arena_only": True,
                      "description": "免疫敌方岩钉地形的入格伤害与击退碰撞伤害；不免疫岩属性技能、击退、定身或眩晕。占用唯一装备位。"},
    "trap_lens":     {"name": "陷阱透镜", "pairs": (("hardstone", "charcoal"),),
                      "arena_only": True,
                      "description": "携带者铺设的岩钉伤害提高 25%，铺场时确定加成；单次仍不超过目标最大生命的 12%。不强化普通技能。"},
    "drain_fang":    {"name": "汲取之牙", "pairs": (("band", "mysticwater"),),
                      "arena_only": True, "fraction": .15, "heal_cap": .05,
                      "cooldown": 1., "limit": 8,
                      "description": "有效普攻后，回复本次实际生命伤害的 15%（取整，至少 1），单次不超过自身最大生命的 5%。冷却 1 秒，每战最多 8 次实际回复；满血、护盾吸收、技能和持续伤害不触发，受封疗影响。"},
    "tide_shell":    {"name": "潮汐甲壳", "pairs": (("hardstone", "mysticwater"),),
                      "arena_only": True, "shield_fraction": .10,
                      "cooldown": 4., "limit": 3,
                      "description": "被敌人成功击退后仍存活时，获得自身最大生命 10% 的护盾，持续 3 秒。如落点有岩钉，先结算岩钉伤害。冷却 4 秒，每战最多 3 次；不阻止位移、不免疫落点伤害，不覆盖更强护盾。"},
    "dew_charm":     {"name": "甘露坠饰", "pairs": (("bell", "mysticwater"),),
                      "arena_only": True, "heal_threshold": .05, "heal_fraction": .06,
                      "cooldown": 4., "limit": 3,
                      "description": "本命技能实际治疗其他队友达到其最大生命的 5% 后，为该队友 2 格内另一位生命比例最低的受伤友军回复其最大生命的 6%。排除携带者和原患者，冷却 4 秒、每战最多 3 次；回复受封疗影响，不继续触发本命援护联动。"},
    "torrent_orb":   {"name": "涌流宝珠", "pairs": (("mysticwater", "mysticwater"),),
                      "arena_only": True, "energy_amount": 16, "cooldown": 4., "limit": 4,
                      "description": "本命攻击技能的主命中造成实际生命伤害后，自身回复 16 能量。冷却 4 秒，每战最多 4 次；不响应侧击、护盾吸收、普攻、教学或持续伤害。需多次施法兑现持续收益，没有开场能量。"},
    "pulse_band":    {"name": "脉冲腕带", "pairs": (("band", "spark"),),
                      "arena_only": True, "hits": 3, "energy_amount": 10,
                      "cooldown": 3., "limit": 6,
                      "description": "累计 3 次造成实际生命伤害的普攻后，自身回复 10 能量并清空计数；可跨目标累积。冷却 3 秒，每战最多 6 次；冷却或满能量时最多暂存 3 次，之后须再有效普攻才能结算，不强化每场一次的学习技能。"},
    "relay_coil":    {"name": "接力线圈", "pairs": (("bell", "spark"),),
                      "arena_only": True, "shield_fraction": .08,
                      "cooldown": 4., "limit": 3,
                      "description": "本命技能实际为其他队友回复能量后，为该队友提供其最大生命 8% 的护盾，持续 3 秒。冷却 4 秒，每战最多 3 次；满能量、自回能、装备和海克斯回能不触发，不覆盖更强护盾。"},
    "grounding_cloak": {"name": "接地斗篷", "pairs": (("hardstone", "spark"),),
                        "arena_only": True, "cooldown": 0., "limit": 1,
                        "description": "每战第一次被成功施加睡眠、麻痹或冰冻时，立即净化该主要异常；保留已有短畏缩与控制保护窗口。不解除灼伤、中毒、定身或击退，不因免疫或刷新异常消耗次数。"},
    "storm_chime":   {"name": "逐风鸣铃", "pairs": (("shoes", "spark"),),
                      "arena_only": True, "energy_amount": 8, "cooldown": 4., "limit": 3,
                      "description": "成功击退一个敌人且敌人仍存活时，为自身 2 格内能量最低的另一名友军回复 8 能量。如落点有岩钉，先结算岩钉伤害。冷却 4 秒，每战最多 3 次；堵路、边界、救援拉动和普通移动不触发。"},
    "life_orb":      {"name": "生命之玉", "pairs": (("charcoal", "charcoal"),),
                      "arena_only": True, "direct_bonus": .20, "recoil_fraction": .05,
                      "description": "普攻、本命攻击和攻击技能机的直接伤害提高20%。完整动作实际扣除敌方生命或护盾后，自身损失5%最大生命，每动作一次；反噬绕过护盾且可致死，不触发受击反击。不增强持续伤害、岩钉或反伤。仅被强行强化的招式免本次反噬，普通攻击仍反噬。"},
    "damp_rock":     {"name": "潮湿岩石", "pairs": (("mysticwater", "spark"),),
                      "arena_only": True, "weather_kind": "rain", "weather_extension": 4.,
                      "description": "携带者通过求雨成功建立的雨天从12秒延长至16秒。不会自己制造天气；同天气不续时，同时雨晴抵消，之后其他天气可覆盖。占用装备位，不能同时携带输出或启动装备。"},
    "heat_rock":     {"name": "炽热岩石", "pairs": (("charcoal", "mysticwater"),),
                      "arena_only": True, "weather_kind": "sun", "weather_extension": 4.,
                      "description": "携带者通过晴天成功建立的晴天从12秒延长至16秒。不会自己制造天气；同天气不续时，同时雨晴抵消，之后其他天气可覆盖。占用装备位，不能同时携带输出或启动装备。"},
}

# arena_v2 depth items: the four component pairs that had no recipe in v1.
from arena_depth import DEPTH_ITEMS as _DEPTH_ITEMS  # noqa: E402
FINISHED.update(_DEPTH_ITEMS)
from arena_item_synergy import finish_awakened as _finish_awakened  # noqa: E402
_finish_awakened(FINISHED)

# 进化石的通信进化名单（S2 §1.5：勇基拉→胡地、豪力→怪力、鬼斯通→耿鬼）
STONE_TARGETS: Dict[int, int] = {64: 65, 67: 68, 93: 94}

# 幸运蛋：每轮 +1 金；全场（全桌）同时存在上限
LUCKY_EGG_INCOME = 1
LUCKY_EGG_GLOBAL_CAP = 2

# 掉落：pve 子流的掉落 counter 段起点（与掉金 counter=i 隔离，互不位移）
PVE_DROP_COUNTER = 1024
# 每野怪轮的加发件数（按血量加权分发；人头保底之外）
PVE_BONUS_DROPS = 2


# ---- 配方查询 ----
_CATALOG_KEYS = {}


def catalog(ruleset=tactics.BASE_RULESET):
    # The key filter depends only on the ruleset and the (append-only) FINISHED
    # table; a fresh dict is still returned so callers may not alias each other.
    cache_key = (ruleset, len(FINISHED))
    keys = _CATALOG_KEYS.get(cache_key)
    if keys is None:
        active = tactics.counters_enabled(ruleset)
        arena, depth = tactics.is_arena(ruleset), tactics.is_depth(ruleset)
        keys = _CATALOG_KEYS[cache_key] = tuple(
            key for key, spec in FINISHED.items()
            if (key != "healing_needle" or active or arena)
            and (not spec.get('arena_only') or arena)
            and (not spec.get('depth_only') or depth)
            and (key != "evo_stone" or not arena))
    return {key: FINISHED[key] for key in keys}


def retired(key, ruleset) -> bool:
    """arena_v2 retires the numeric items: still valid in saves, never crafted or dropped."""
    if not tactics.is_depth(ruleset):
        return False
    from arena_mech_items import RETIRED_IN_V2
    return key in RETIRED_IN_V2


def obtainable(ruleset):
    """Finished items a seat can receive as loot/draft under ``ruleset``."""
    return sorted(key for key in catalog(ruleset)
                  if key not in ('lucky_egg', 'evo_stone') and not retired(key, ruleset)
                  and not FINISHED[key].get('awakened'))


_PAIR_CACHE: Dict[str, Dict[Tuple[str, str], str]] = {}


def _pair_lookup(ruleset=tactics.BASE_RULESET) -> Dict[Tuple[str, str], str]:
    """排序后的组件对 → 成品 key（进化石不在表内 = 兜底）。静态数据，按规则缓存。"""
    cached = _PAIR_CACHE.get(ruleset)
    if cached is not None and len(FINISHED) == cached.get('__size__'):
        return cached
    table = _build_pair_lookup(ruleset)
    _PAIR_CACHE[ruleset] = {**table, '__size__': len(FINISHED)}
    return _PAIR_CACHE[ruleset]


def _build_pair_lookup(ruleset) -> Dict[Tuple[str, str], str]:
    table: Dict[Tuple[str, str], str] = {}
    for key, spec in catalog(ruleset).items():
        if retired(key, ruleset):
            continue
        for a, b in spec["pairs"] or ():
            table[tuple(sorted((a, b)))] = key
    return table


_PAIR_TABLE = _pair_lookup()


def craft_result(a: str, b: str, ruleset=tactics.BASE_RULESET) -> str:
    """两组件 → 成品 key：无特定配方的对子兜底为进化石。"""
    table = _pair_lookup(ruleset) if (tactics.counters_enabled(ruleset)
                                    or tactics.is_arena(ruleset)) else _PAIR_TABLE
    return table.get(tuple(sorted((a, b))), "evo_stone")


# ---- 仓库模型 ----
class Inventory:
    """一名玩家的装备仓库：组件池 + 待装备成品。"""

    def __init__(self, ruleset=tactics.BASE_RULESET) -> None:
        self.ruleset = tactics.validate_ruleset(ruleset)
        self.components: Dict[str, int] = {c: 0 for c in COMPONENT_ORDER}
        self.finished: List[str] = []   # 待装备的成品 key（合成即完成）
        from techniques import ids_for
        self.techniques = dict.fromkeys(ids_for(self.ruleset), 0)

    def add_component(self, comp: str) -> None:
        assert comp in self.components, f"未知组件 {comp!r}"
        self.components[comp] += 1

    def total_components(self) -> int:
        return sum(self.components.values())

    def _consume(self, a: str, b: str) -> None:
        """按配方扣组件（同组件×2 需要库存 2）。"""
        self.components[a] -= 1
        self.components[b] -= 1
        assert min(self.components.values()) >= 0, "组件扣穿"

    def craftable(self, key: str) -> Optional[Tuple[str, str]]:
        """某成品当前是否可合成；可则返回一组配方（确定性取序最先者）。"""
        if key not in catalog(self.ruleset):
            return None
        if key == "evo_stone":
            return self._stone_pair()
        if retired(key, self.ruleset):
            return None
        for pair in sorted(FINISHED[key]["pairs"] or ()):
            a, b = pair
            need_b = 2 if a == b else 1
            if self.components[a] >= 1 and self.components[b] >= need_b:
                return pair
        return None

    def _stone_pair(self) -> Optional[Tuple[str, str]]:
        """进化石的对子选择：优先「无特定配方」的组件对（不拆特定成品），
        全都是特定对时按固定序取第一组可用对（组件不烂在仓库里）。"""
        avail = list(COMPONENT_ORDER)
        fallback = None
        for i in range(len(avail)):
            for j in range(i, len(avail)):
                a, b = avail[i], avail[j]
                if self.components[a] >= 1 and self.components[b] >= (2 if a == b else 1):
                    if fallback is None:
                        fallback = (a, b)
                    if craft_result(a, b, self.ruleset) == "evo_stone":
                        return (a, b)
        return fallback

    def craft(self, key: str, pair: Tuple[str, str]) -> None:
        self._consume(*pair)
        self.finished.append(key)


def craft_priority(pers_key: str, wants_stone: bool,
                   behind: bool = False) -> Tuple[str, ...]:
    """合成优先级表（人格差异 + 场景门，2026-09-14 平衡修订）。

    - 梭哈型先合攻击件，其余走默认序；
    - 气势披带补入两表（v1 漏排 = 终局 0 件的直接原因，见
      reports/items-balance-2026-09-14.md）；
    - behind（落后方，hp ≤ 存活均值）：幸运蛋提到最前——经济追赶件
      对落后方的价值最高（docs/03 §5 / docs/07 §1 追赶渠道），全场限 2
      仍由 lucky_ok 把关；
    - 亮粉/披带/剩饭排在围巾与天气石之前：防御件与围巾家族争硬石头，
      靠前吃料压缩「围巾+天气」家族占比（v1 快照口径 44.7% > 30% 线）。
    """
    base = (("choice_band", "swift_feather", "focus_lens",
             "sash", "scarf_fire", "scarf_water", "scarf_electric",
             "leftovers", "bright_powder", "weather_stone", "lucky_egg")
            if pers_key == "roller" else
            ("choice_band", "focus_lens", "sash", "leftovers",
             "bright_powder", "swift_feather",
             "scarf_fire", "scarf_water", "scarf_electric",
             "weather_stone", "lucky_egg"))
    if behind:
        base = ("lucky_egg",) + tuple(k for k in base if k != "lucky_egg")
    return ("evo_stone",) + base if wants_stone else base


def craft_best(inv: Inventory, priority: Tuple[str, ...], lucky_ok: bool = True,
               stone_ok: bool = True, stats: dict = None,
               gate=None) -> Optional[str]:
    """按优先级合成一件成品；组件够但无想要的特定配方时兜底进化石。

    lucky_ok：幸运蛋达全场上限时让位；stone_ok：没有通信进化目标或
    每局一次已用时不造进化石（组件留给后续特定配方，不烧成废石）。
    仓库里已有进化石时不重复造。返回合成的成品 key，无料可合返回 None。
    确定性（无随机）。

    附加参数（2026-09-14 平衡修订引入，默认关 = 行为与 v1 逐位一致）：
    - stats：逐成品合成统计（bots 传入常驻 dict）——calls 总调用数、
      made 合成数、no_pair「在优先序内但缺料」次数、gated「可合但被
      场景门拦下」次数、shadow「本次合成后仍可合 = 被优先序压住」次数；
    - gate：场景门 key->bool（如围巾「同系才合」）；None = 全放行。
    stats/gate 只读不改决策路径外的任何状态。
    """
    def bump(kind: str, key: str) -> None:
        if stats is not None:
            stats[kind][key] = stats[kind].get(key, 0) + 1

    if stats is not None:
        stats["calls"] = stats.get("calls", 0) + 1
    has_stone = "evo_stone" in inv.finished
    made = None
    for key in priority:
        if key == "lucky_egg" and not lucky_ok:
            continue
        if key == "evo_stone":
            if not stone_ok or has_stone:
                continue
            pair = inv._stone_pair()
            if pair is not None:
                inv.craft("evo_stone", pair)
                made = "evo_stone"
                break
            continue
        pair = inv.craftable(key)
        if pair is None:
            bump("no_pair", key)
            continue
        if gate is not None and not gate(key):
            bump("gated", key)
            continue
        inv.craft(key, pair)
        made = key
        break
    if made is None and (stone_ok and not has_stone
                         and "evo_stone" not in priority
                         and inv.total_components() >= 2):
        pair = inv._stone_pair()   # 优先序里没排进化石 → 兜底（有目标才烧）
        if pair is not None:
            inv.craft("evo_stone", pair)
            made = "evo_stone"
    if made is not None:
        bump("made", made)
        if stats is not None:   # 优先序阴影：合成后仍可合且过门的 = 被压住
            for key in priority:
                if key == made or key == "evo_stone":
                    continue
                if key == "lucky_egg" and not lucky_ok:
                    continue
                if inv.craftable(key) and (gate is None or gate(key)):
                    bump("shadow", key)
    return made


# ---- 装备效果施加（combat.Unit 的 item_* 维度，S3 synergy_* 同模式）----
def apply_to_unit(u, key: str) -> None:
    """把成品效果写进一个战斗 Unit（Battle._deploy 的施加点调用）。

    面板/攻速类直接改数值（与 synergy.apply 同法），乘区/机制类写
    item_* 字段由 combat 结算点消费。零随机。
    u.item_key = 载体归属标记（combat 不消费；bots 装备策略与
    experiment_items 逐成品测量用，空手单位无此属性）。
    """
    spec = FINISHED[key]
    u.item_key = key
    atk = spec.get("atk", 0.0)
    if atk:
        u.attack += int(u.attack * atk)
        u.sp_attack += int(u.sp_attack * atk)
    if spec.get("speed"):
        u.attack_interval /= 1.0 + spec["speed"]
    u.item_ult_dmg = spec.get("ult_dmg", 0.0)
    u.item_dr = spec.get("dr", 0.0)
    u.item_heal = spec.get("heal", 0.0)
    u.item_energy = spec.get("energy", 0.0)
    u.item_dodge = spec.get("dodge", 0.0)
    u.item_sash = bool(spec.get("sash", False))
    if spec.get("type_dmg"):
        u.item_type_dmg = dict(spec["type_dmg"])


# ---- 幸运蛋 / 掉落（match 层调用）----
def lucky_egg_income(bot) -> int:
    """持有幸运蛋的棋子数 × 每轮金币（match 收入步骤调用）。"""
    return LUCKY_EGG_INCOME * sum(
        1 for o in bot.all_pieces() if o.item == "lucky_egg")


def lucky_egg_count(bots) -> int:
    """全桌现存幸运蛋数（已装备 + 待装备），合成上限 LUCKY_EGG_GLOBAL_CAP 用。"""
    n = 0
    for b in bots:
        n += sum(1 for o in b.all_pieces() if o.item == "lucky_egg")
        n += b.inventory.finished.count("lucky_egg")
    return n


def drop_weights(alive) -> List[float]:
    """掉落权重：hp 不高于存活均值（落后方）×2（docs/07 §1 追赶条款）。"""
    mean_hp = sum(b.hp for b in alive) / len(alive)
    return [2.0 if b.hp <= mean_hp else 1.0 for b in alive]


if __name__ == "__main__":   # 自检：配方覆盖 / 兜底 / 合成确定性
    inv = Inventory()
    for c in COMPONENT_ORDER:
        inv.add_component(c)
    assert craft_result("hardstone", "bell") == "leftovers"
    assert craft_result("band", "bell") == "lucky_egg"      # 撞车裁定后的幸运蛋
    assert craft_result("shoes", "shoes") == "swift_feather"
    assert craft_result("band", "charcoal") == "evo_stone"  # 无特定对 → 兜底
    # 全组件各 1：合成 3 件（专爱头巾 + 剩饭 + 进化石兜底），余 2 个单组件等配对
    made = []
    while True:
        key = craft_best(inv, craft_priority("balanced", False))
        if key is None:
            break
        made.append(key)
    assert made == ["choice_band", "leftovers", "evo_stone"], made
    assert inv.total_components() == 2 and "evo_stone" in inv.finished
    # 梭哈型优先攻击件：band+magnet 在场先出专爱头巾
    inv2 = Inventory()
    for c in ("band", "magnet", "hardstone", "bell"):
        inv2.add_component(c)
    assert craft_best(inv2, craft_priority("roller", False)) == "choice_band"
    # 披带补入优先序（v1 漏排修复）：band+hardstone 且无 magnet → 气势披带
    inv3 = Inventory()
    for c in ("band", "hardstone"):
        inv3.add_component(c)
    assert craft_best(inv3, craft_priority("balanced", False)) == "sash"
    # 场景门：无同系棋子时围巾被拦下（组件不烧，落到下一优先项）
    inv4 = Inventory()
    for c in ("charcoal", "magnet", "bell"):
        inv4.add_component(c)
    no_fire = lambda k: k != "scarf_fire"   # noqa: E731  模拟「板上无火系」
    assert craft_best(inv4, craft_priority("balanced", False),
                      gate=no_fire) == "focus_lens"
    # 落后方：幸运蛋提前（band+bell 在手时优先出蛋）
    inv5 = Inventory()
    for c in ("band", "bell"):
        inv5.add_component(c)
    assert craft_best(inv5, craft_priority("balanced", False, behind=True)) \
        == "lucky_egg"
    print(f"items 自检通过：{len(FINISHED)} 成品 / {len(COMPONENT_ORDER)} 组件，"
          f"合成序 {made}（含披带/场景门/落后方蛋检查）")
