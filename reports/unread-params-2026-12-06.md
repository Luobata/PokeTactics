# PokeTactics 内容表未读参数检测报告

> 2026-12-06 · 只做检测与报告，不修改任何游戏数值与规则（路线 B 第 1 步）
> 运行样本：固定种子共 304 场真实 `combat.Battle` 对局（`arena_v3` 主批次 200 场，种子 `1000..1199`；`arena_v4` 24 场，种子 `5000..5023`；专项覆盖补充 80 场，种子 `9001+`）
> 复现命令：`/usr/bin/python3 tools/unread_param_detector.py --report reports/unread-params-2026-12-06.md`

## 1. 结论摘要

- **声明参数总数**：`701` 个（覆盖 15 类内容表）
- **已被规则代码读取**：`557` 个（`79.5%`）
- **从未被规则代码读取**：**`144` 个（`20.5%`）**
- **标杆验证**：明确检出 `field.link`（**撒钉 `cells=1`**，`sim/arena_keywords.py:416`）与 `field.deepen`（**扩张 `cells=3`**，`sim/arena_keywords.py:415`）。
- **架构对比**：
  - `arena_keywords.TEMPLATES`（72 条 `_t(...)`）的 `100` 个声明参数 **100% 未被战斗规则读取**——`sim/arena_v3.py` 全部以字面量硬编码实现。
  - `arena_signatures.SIGNATURES`（73 条 `_sig(...)`）采用声明式引擎执行，顶层 `201` 个玩法参数 **0 个未读（100% 读取）**；进一步对 `fx`/`cond` 元组元素插桩（共 `425` 项）也仅有 `1` 项未读（见第 4 节）。
  - `arena_keywords.REACTIONS` 有 `5/14` 参数未读；`KEYWORDS.stack`（`4/4`）、`ZONES.cap`（`5/5`）与 3★ 反应灵感 `params`（`20/20`）均未在战斗规则中读取。
  - 装备表 `items.FINISHED`（含 `arena_depth.DEPTH_ITEMS`）共检出 `8/64` 个未读参数：`clarity_charm.shield_duration`、`metronome.max_stacks/duration`、`mind_crystal.energy_amount/cooldown/limit`、`lucky_egg.gold_per_round`、`evo_stone.stone`——均被对应实现以硬编码常量或字符串判断绕过。
  - `arena_bonds`（`ELEMENT_TIERS` + `TACTICS`）、`arena.AUGMENTS`、`arena_depth.COMPONENT_STATS`、`arena_traits.TRAITS` 与 `_TACTICAL_DEFAULTS` 在全覆盖下未读数均为 `0`。
  - 特性表中另检出 2 处真实死参数：`ALTERNATIVES[9]`（水箭龟「雨盘」）的 `weather='rain'`（`weather_tick` 硬编码判断雨天未读该键）；`GEN3_TRAITS[256]`（力壮鸡「猛火」）的 `fraction=0.25`（本命「双爪火舞」为格斗属性，普攻无招式属性，且无可学火属性伤害技能机，导致触发条件在竞技场中永久不可达）。

## 2. 覆盖率核验

| 覆盖维度 | 实测覆盖 | 说明 |
|---|---|---|
| 词条进化路线（`FAMILY_AXES`） | `73 / 73` | 含 5 只传说档（急冻鸟/闪电鸟/火焰鸟/超梦/梦幻） |
| 升星词条模板（`TEMPLATES`） | `72 / 72` | 18 词条 × 4 槽位全部上场 |
| 3★ 反应灵感选项（`insp:*`） | `10 / 10` | 全部 10 种反应强化灵感上场 |
| 词条反应实际触发（`REACTIONS`） | `10 / 10` | blaze_toxin, execution, overload, resonance, shatter, shield_bash, spike_trap, steam, tidal, venom_flurry |
| 专属机制实际触发（`SIGNATURES`） | `73 / 73` | 全部 73 条专属机制在对局中执行 |
| 装备上场（`items.FINISHED`） | `53` 件 | 含 `arena_v3`/`arena_v4` 可合成与宝物装备 + `arena_v1` 经典装备 + 进化石/幸运蛋 |
| 物种形态上场（含进化前与丰缘） | `113` 种 | 含 `TRAITS` 与 `GEN3_TRAITS` 中的 1★/2★ 前置形态及可选替换特性 |

## 3. 按来源分类统计

| 来源分类 | 声明参数总数 | 已读数 | 未读数 | 未读占比 |
|---|---:|---:|---:|---:|
| `arena_keywords.TEMPLATES` — 词条升星模板（arena_keywords.TEMPLATES） | 100 | 0 | 100 | 100.0% |
| `arena_keywords.REACTIONS` — 词条反应（arena_keywords.REACTIONS） | 14 | 9 | 5 | 35.7% |
| `arena_keywords.KEYWORDS` — 词条叠层定义（arena_keywords.KEYWORDS.stack） | 4 | 0 | 4 | 100.0% |
| `arena_keywords.ZONES` — 伤害乘区上限（arena_keywords.ZONES.cap） | 5 | 0 | 5 | 100.0% |
| `arena_keywords.INSPIRATION` — 3★ 反应灵感选项（arena_keywords 灵感 params） | 20 | 0 | 20 | 100.0% |
| `arena_signatures.SIGNATURES` — 专属机制（arena_signatures.SIGNATURES） | 201 | 201 | 0 | 0.0% |
| `items.FINISHED` — 装备（items.FINISHED / arena_depth.DEPTH_ITEMS） | 64 | 56 | 8 | 12.5% |
| `arena_depth.COMPONENT_STATS` — 装备基础组件属性（arena_depth.COMPONENT_STATS） | 8 | 8 | 0 | 0.0% |
| `arena_bonds.ELEMENT_TIERS` — 属性羁绊档位（arena_bonds.ELEMENT_TIERS） | 33 | 33 | 0 | 0.0% |
| `arena_bonds.TACTICS` — 战术羁绊档位（arena_bonds.TACTICS） | 20 | 20 | 0 | 0.0% |
| `arena.AUGMENTS` — 海克斯强化（arena.AUGMENTS） | 12 | 12 | 0 | 0.0% |
| `arena_traits.TRAITS` — 竞技特性（arena_traits.TRAITS） | 138 | 138 | 0 | 0.0% |
| `arena_traits._TACTICAL_DEFAULTS` — 伊布分支特性（arena_traits._TACTICAL_DEFAULTS） | 9 | 9 | 0 | 0.0% |
| `arena_traits.ALTERNATIVES` — 可选替换特性（arena_traits.ALTERNATIVES） | 8 | 7 | 1 | 12.5% |
| `arena_gen3.GEN3_TRAITS` — 丰缘特性（arena_gen3.GEN3_TRAITS） | 65 | 64 | 1 | 1.5% |
| **合计** | **701** | **557** | **144** | **20.5%** |

## 4. 补充检查：`arena_signatures` 内部 `fx` / `cond` 元组元素

除顶层字典键外，检测器还对 `SIGNATURES` 中全部 73 条专属机制的 `fx` 与 `cond` 内部元组逐下标插桩，共 `425` 个元素，已读 `424` 个，未读 `1` 个：

| 位置标记 | 下标 | 声明值 | 文件位置 | 说明 |
|---|---:|---|---|---|
| `282:fx[0]` | `0` | `'guard_ally'` | `sim/arena_signatures.py:239` | `_sig_guardian` 直接按 `on == 'guardian'` 分发并读取 `fx[0][1]`（0.15），未检查标签 `fx[0][0]` |

## 5. 未读参数完整清单

按来源分组列出全部从未被战斗规则代码读取的参数键、声明值与源码精确行号。

### `arena_keywords.TEMPLATES` — 词条升星模板（arena_keywords.TEMPLATES）（未读 100 项）

| 条目 ID | 名称 | 参数键 | 声明值 | 文件位置 | 原因核查 |
|---|---|---|---|---|---|
| `burn.deepen` | 余烬加深 | `stacks` | `1` | `sim/arena_keywords.py:367` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `burn.keystone` | 烈焰风暴 | `cap` | `10` | `sim/arena_keywords.py:369` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `burn.keystone` | 烈焰风暴 | `detonate` | `10` | `sim/arena_keywords.py:369` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `burn.link` | 引燃之触 | `every` | `2.0` | `sim/arena_keywords.py:368` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `burn.link` | 引燃之触 | `stacks` | `1` | `sim/arena_keywords.py:368` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `burn.payoff` | 借火 | `cap` | `0.24` | `sim/arena_keywords.py:370` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `burn.payoff` | 借火 | `per_stack` | `0.04` | `sim/arena_keywords.py:370` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `charge.deepen` | 链式传能 | `energy` | `5` | `sim/arena_keywords.py:421` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `charge.keystone` | 溢能 | `bonus` | `0.15` | `sim/arena_keywords.py:423` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `charge.keystone` | 溢能 | `energy` | `8` | `sim/arena_keywords.py:423` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `charge.link` | 传能 | `energy` | `10` | `sim/arena_keywords.py:422` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `charge.payoff` | 蓄势待发 | `cap` | `3` | `sim/arena_keywords.py:424` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `charge.payoff` | 蓄势待发 | `per_stack` | `0.08` | `sim/arena_keywords.py:424` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `combo.deepen` | 疾打 | `nth` | `3` | `sim/arena_keywords.py:457` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `combo.deepen` | 疾打 | `ratio` | `0.3` | `sim/arena_keywords.py:457` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `combo.keystone` | 乱舞 | `coefficient` | `0.5` | `sim/arena_keywords.py:459` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `combo.link` | 追打 | `nth` | `4` | `sim/arena_keywords.py:458` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `combo.link` | 追打 | `ratio` | `0.4` | `sim/arena_keywords.py:458` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `combo.payoff` | 连段收束 | `cap` | `0.2` | `sim/arena_keywords.py:460` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `combo.payoff` | 连段收束 | `per_hit` | `0.02` | `sim/arena_keywords.py:460` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `control.deepen` | 缚紧 | `extend` | `0.4` | `sim/arena_keywords.py:403` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `control.keystone` | 连锁束缚 | `limit` | `3` | `sim/arena_keywords.py:405` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `control.keystone` | 连锁束缚 | `root` | `0.8` | `sim/arena_keywords.py:405` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `control.link` | 牵制 | `root` | `1.0` | `sim/arena_keywords.py:404` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `control.payoff` | 控制追击 | `bonus` | `0.25` | `sim/arena_keywords.py:406` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `daunt.deepen` | 震慑 | `duration` | `2.0` | `sim/arena_keywords.py:397` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `daunt.keystone` | 王者威仪 | `bonus` | `0.1` | `sim/arena_keywords.py:399` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `daunt.keystone` | 王者威仪 | `targets` | `'all'` | `sim/arena_keywords.py:399` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `daunt.link` | 怒视 | `bonus` | `0.15` | `sim/arena_keywords.py:398` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `daunt.payoff` | 压制反击 | `reflect` | `0.2` | `sim/arena_keywords.py:400` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `drain.deepen` | 贪食 | `energy` | `6` | `sim/arena_keywords.py:433` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `drain.keystone` | 断流 | `damage` | `0.08` | `sim/arena_keywords.py:435` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `drain.link` | 窃能 | `energy` | `4` | `sim/arena_keywords.py:434` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `drain.link` | 窃能 | `every` | `2.0` | `sim/arena_keywords.py:434` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `drain.payoff` | 饥饿 | `bonus` | `0.2` | `sim/arena_keywords.py:436` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `echo.deepen` | 余音 | `ratio` | `0.25` | `sim/arena_keywords.py:427` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `echo.keystone` | 双重施法 | `ratio` | `0.6` | `sim/arena_keywords.py:429` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `echo.link` | 回声 | `ratio` | `0.3` | `sim/arena_keywords.py:428` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `echo.payoff` | 和鸣 | `energy` | `10` | `sim/arena_keywords.py:430` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `exposed.deepen` | 洞悉 | `bonus` | `0.04` | `sim/arena_keywords.py:391` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `exposed.deepen` | 洞悉 | `duration` | `2.0` | `sim/arena_keywords.py:391` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `exposed.keystone` | 弱点扩散 | `targets` | `2` | `sim/arena_keywords.py:393` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `exposed.link` | 看破 | `bonus` | `0.1` | `sim/arena_keywords.py:392` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `exposed.link` | 看破 | `duration` | `3.0` | `sim/arena_keywords.py:392` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `exposed.payoff` | 乘隙 | `bonus` | `0.25` | `sim/arena_keywords.py:394` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `field.deepen` | 扩张 | `cells` | `3` | `sim/arena_keywords.py:415` | 标杆项：`place_rocks` 固定铺最多 3 格（`sim/arena_fields.py:69`），不读 `cells=3` |
| `field.keystone` | 主场 | `bonus` | `0.1` | `sim/arena_keywords.py:417` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `field.link` | 撒钉 | `cells` | `1` | `sim/arena_keywords.py:416` | 标杆项：`place_rocks` 固定铺最多 3 格（`sim/arena_fields.py:69`），不读 `cells=1` |
| `field.payoff` | 踩踏 | `bonus` | `0.15` | `sim/arena_keywords.py:418` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `frost.deepen` | 深寒 | `slow` | `0.08` | `sim/arena_keywords.py:385` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `frost.keystone` | 绝对零度 | `freeze` | `1.8` | `sim/arena_keywords.py:387` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `frost.keystone` | 绝对零度 | `refill` | `2` | `sim/arena_keywords.py:387` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `frost.link` | 霜触 | `every` | `2.0` | `sim/arena_keywords.py:386` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `frost.link` | 霜触 | `stacks` | `1` | `sim/arena_keywords.py:386` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `frost.payoff` | 碎冰 | `bonus` | `0.5` | `sim/arena_keywords.py:388` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `heal.deepen` | 分流 | `ratio` | `0.4` | `sim/arena_keywords.py:445` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `heal.keystone` | 生命之泉 | `energy` | `5` | `sim/arena_keywords.py:447` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `heal.keystone` | 生命之泉 | `shield` | `0.08` | `sim/arena_keywords.py:447` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `heal.link` | 包扎 | `heal` | `0.05` | `sim/arena_keywords.py:446` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `heal.payoff` | 感恩 | `bonus` | `0.1` | `sim/arena_keywords.py:448` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `heal.payoff` | 感恩 | `heal` | `0.04` | `sim/arena_keywords.py:448` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `impact.deepen` | 重击 | `bonus` | `0.5` | `sim/arena_keywords.py:409` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `impact.deepen` | 重击 | `distance` | `1` | `sim/arena_keywords.py:409` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `impact.keystone` | 连环冲撞 | `chain` | `1` | `sim/arena_keywords.py:411` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `impact.link` | 推挤 | `nth` | `4` | `sim/arena_keywords.py:410` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `impact.payoff` | 撞墙 | `damage` | `0.15` | `sim/arena_keywords.py:412` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `impact.payoff` | 撞墙 | `stun` | `0.5` | `sim/arena_keywords.py:412` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `last_stand.deepen` | 死斗 | `haste` | `0.2` | `sim/arena_keywords.py:469` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `last_stand.keystone` | 背水一战 | `bonus` | `0.4` | `sim/arena_keywords.py:471` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `last_stand.keystone` | 背水一战 | `reduction` | `0.2` | `sim/arena_keywords.py:471` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `last_stand.link` | 不屈 | `survive` | `0.15` | `sim/arena_keywords.py:470` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `last_stand.payoff` | 血债 | `per_step` | `0.03` | `sim/arena_keywords.py:472` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `retaliate.deepen` | 尖刺 | `flinch` | `True` | `sim/arena_keywords.py:451` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `retaliate.keystone` | 以牙还牙 | `mult` | `2.0` | `sim/arena_keywords.py:453` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `retaliate.keystone` | 以牙还牙 | `reflect` | `0.15` | `sim/arena_keywords.py:453` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `retaliate.link` | 荆甲 | `reflect` | `0.1` | `sim/arena_keywords.py:452` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `retaliate.payoff` | 复仇 | `cap` | `5` | `sim/arena_keywords.py:454` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `retaliate.payoff` | 复仇 | `per_stack` | `0.1` | `sim/arena_keywords.py:454` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `shield.deepen` | 加固 | `ratio` | `0.3` | `sim/arena_keywords.py:439` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `shield.keystone` | 破盾冲击 | `damage` | `0.1` | `sim/arena_keywords.py:441` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `shield.link` | 护持 | `shield` | `0.08` | `sim/arena_keywords.py:440` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `shield.payoff` | 盾击 | `bonus` | `0.15` | `sim/arena_keywords.py:442` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `shock.deepen` | 高压 | `stacks` | `1` | `sim/arena_keywords.py:379` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `shock.keystone` | 雷暴核心 | `chain` | `1` | `sim/arena_keywords.py:381` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `shock.keystone` | 雷暴核心 | `threshold` | `2` | `sim/arena_keywords.py:381` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `shock.link` | 带电 | `nth` | `3` | `sim/arena_keywords.py:380` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `shock.link` | 带电 | `stacks` | `1` | `sim/arena_keywords.py:380` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `shock.payoff` | 导体 | `bonus` | `0.2` | `sim/arena_keywords.py:382` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `spread.deepen` | 波及 | `ratio` | `0.25` | `sim/arena_keywords.py:463` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `spread.keystone` | 洪流 | `coefficient` | `0.5` | `sim/arena_keywords.py:465` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `spread.link` | 溅射 | `ratio` | `0.3` | `sim/arena_keywords.py:464` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `spread.link` | 溅射 | `targets` | `1` | `sim/arena_keywords.py:464` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `spread.payoff` | 群殴 | `per_target` | `0.06` | `sim/arena_keywords.py:466` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `toxin.deepen` | 毒素浓缩 | `ramp` | `0.5` | `sim/arena_keywords.py:373` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `toxin.keystone` | 毒爆 | `detonate` | `6` | `sim/arena_keywords.py:375` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `toxin.keystone` | 毒爆 | `per_stack` | `0.03` | `sim/arena_keywords.py:375` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `toxin.link` | 淬毒 | `every` | `2.0` | `sim/arena_keywords.py:374` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `toxin.link` | 淬毒 | `stacks` | `1` | `sim/arena_keywords.py:374` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `toxin.payoff` | 腐蚀 | `cap` | `0.24` | `sim/arena_keywords.py:376` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |
| `toxin.payoff` | 腐蚀 | `per_stack` | `0.03` | `sim/arena_keywords.py:376` | `arena_v3.py` 全部以字面量硬编码，未读取 `_t(...)` 的 `params` |

### `arena_keywords.REACTIONS` — 词条反应（arena_keywords.REACTIONS）（未读 5 项）

| 条目 ID | 名称 | 参数键 | 声明值 | 文件位置 | 原因核查 |
|---|---|---|---|---|---|
| `blaze_toxin` | 爆燃 | `min` | `3` | `sim/arena_keywords.py:230` | `arena_v3.py:418` 硬编码 `>= 3`（仅离线 `keyword_amplify.py:185` 读取） |
| `execution` | 处刑 | `bonus` | `0.4` | `sim/arena_keywords.py:242` | `arena_v3.py:1191` 硬编码 `.40`（仅离线 `keyword_amplify.py:136` 读取） |
| `resonance` | 共振 | `echo` | `0.3` | `sim/arena_keywords.py:248` | `arena_v3.py:898` 硬编码 `.30`（仅离线 `keyword_amplify.py:223` 读取） |
| `spike_trap` | 钉刺 | `mult` | `2.0` | `sim/arena_keywords.py:245` | `arena_v3.py:481` 硬编码 `.05 * max_hp`，完全未使用 `mult=2.0` |
| `venom_flurry` | 毒蚀连段 | `stacks` | `1` | `sim/arena_keywords.py:257` | `arena_v3.py:642` 硬编码 `1`（仅离线 `keyword_amplify.py:280` 读取） |

### `arena_keywords.KEYWORDS` — 词条叠层定义（arena_keywords.KEYWORDS.stack）（未读 4 项）

| 条目 ID | 名称 | 参数键 | 声明值 | 文件位置 | 原因核查 |
|---|---|---|---|---|---|
| `burn` | 灼烧 | `stack` | `(6, 3, 'atk_down')` | `sim/arena_keywords.py:123` | `arena_v3.py` 另行定义 `MARK_CAP` / `BURN_WEAKEN` 等常量，不读 `KEYWORDS.stack` |
| `frost` | 寒霜 | `stack` | `(4, 4, 'freeze')` | `sim/arena_keywords.py:138` | `arena_v3.py` 另行定义 `MARK_CAP` / `BURN_WEAKEN` 等常量，不读 `KEYWORDS.stack` |
| `shock` | 感电 | `stack` | `(3, 3, 'paralyze')` | `sim/arena_keywords.py:133` | `arena_v3.py` 另行定义 `MARK_CAP` / `BURN_WEAKEN` 等常量，不读 `KEYWORDS.stack` |
| `toxin` | 剧毒 | `stack` | `(8, 4, 'heal_cut')` | `sim/arena_keywords.py:128` | `arena_v3.py` 另行定义 `MARK_CAP` / `BURN_WEAKEN` 等常量，不读 `KEYWORDS.stack` |

### `arena_keywords.ZONES` — 伤害乘区上限（arena_keywords.ZONES.cap）（未读 5 项）

| 条目 ID | 名称 | 参数键 | 声明值 | 文件位置 | 原因核查 |
|---|---|---|---|---|---|
| `conditional` | 条件区 | `cap` | `1.0` | `sim/arena_keywords.py:54` | 战斗结算未施加乘区上限（仅离线模型 `keyword_amplify.py:140` 读取） |
| `execute` | 处刑区 | `cap` | `0.8` | `sim/arena_keywords.py:58` | 战斗结算未施加乘区上限（仅离线模型 `keyword_amplify.py:140` 读取） |
| `exposed` | 易伤区 | `cap` | `0.4` | `sim/arena_keywords.py:56` | 战斗结算未施加乘区上限（仅离线模型 `keyword_amplify.py:140` 读取） |
| `mitigation` | 减伤区 | `cap` | `0.6` | `sim/arena_keywords.py:64` | 战斗结算未施加乘区上限（仅离线模型 `keyword_amplify.py:140` 读取） |
| `power` | 威力区 | `cap` | `0.6` | `sim/arena_keywords.py:52` | 战斗结算未施加乘区上限（仅离线模型 `keyword_amplify.py:140` 读取） |

### `arena_keywords.INSPIRATION` — 3★ 反应灵感选项（arena_keywords 灵感 params）（未读 20 项）

| 条目 ID | 名称 | 参数键 | 声明值 | 文件位置 | 原因核查 |
|---|---|---|---|---|---|
| `insp:blaze_toxin` | 爆燃·强化 | `bonus` | `0.5` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:blaze_toxin` | 爆燃·强化 | `reaction` | `'blaze_toxin'` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:execution` | 处刑·强化 | `bonus` | `0.5` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:execution` | 处刑·强化 | `reaction` | `'execution'` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:overload` | 过载·强化 | `bonus` | `0.5` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:overload` | 过载·强化 | `reaction` | `'overload'` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:resonance` | 共振·强化 | `bonus` | `0.5` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:resonance` | 共振·强化 | `reaction` | `'resonance'` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:shatter` | 碎冰·强化 | `bonus` | `0.5` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:shatter` | 碎冰·强化 | `reaction` | `'shatter'` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:shield_bash` | 盾反·强化 | `bonus` | `0.5` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:shield_bash` | 盾反·强化 | `reaction` | `'shield_bash'` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:spike_trap` | 钉刺·强化 | `bonus` | `0.5` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:spike_trap` | 钉刺·强化 | `reaction` | `'spike_trap'` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:steam` | 蒸腾·强化 | `bonus` | `0.5` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:steam` | 蒸腾·强化 | `reaction` | `'steam'` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:tidal` | 潮涌·强化 | `bonus` | `0.5` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:tidal` | 潮涌·强化 | `reaction` | `'tidal'` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:venom_flurry` | 毒蚀连段·强化 | `bonus` | `0.5` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |
| `insp:venom_flurry` | 毒蚀连段·强化 | `reaction` | `'venom_flurry'` | `sim/arena_keywords.py:667,758` | `arena_v3.py:442-443` 按 `impl == "insp:" + rid` 分发并硬编码 `1.5` 倍率 |

### `items.FINISHED` — 装备（items.FINISHED / arena_depth.DEPTH_ITEMS）（未读 8 项）

| 条目 ID | 名称 | 参数键 | 声明值 | 文件位置 | 原因核查 |
|---|---|---|---|---|---|
| `clarity_charm` | 清明坠饰 | `shield_duration` | `3.0` | `sim/items.py:123` | `arena_combinations.grant_shield` 硬编码 `3.` 秒（`sim/arena_combinations.py:133,141`） |
| `evo_stone` | 进化石 | `stone` | `True` | `sim/items.py:112` | 代码按 `key == "evo_stone"` 字符串判断，不读 `stone` 键 |
| `lucky_egg` | 幸运蛋 | `gold_per_round` | `1` | `sim/items.py:110` | `items.lucky_egg_income` 读常量 `LUCKY_EGG_INCOME`（`sim/items.py:448`），不读表键 |
| `metronome` | 节拍器 | `duration` | `4.0` | `sim/items.py:130` | `arena_offense.after_basic` 硬编码 `4.` 秒（`sim/arena_offense.py:95,99`） |
| `metronome` | 节拍器 | `max_stacks` | `3` | `sim/items.py:130` | `arena_offense.after_basic` 硬编码 `min(3, ...)`（`sim/arena_offense.py:90`） |
| `mind_crystal` | 心灵水晶 | `cooldown` | `2.0` | `sim/arena_depth.py:420` | `UNIT_SPECS` 硬编码 `cooldown=2.`（`sim/arena_depth.py:1329`） |
| `mind_crystal` | 心灵水晶 | `energy_amount` | `20` | `sim/arena_depth.py:420` | `_h_mind_crystal` 硬编码 `20`（`sim/arena_depth.py:1251`） |
| `mind_crystal` | 心灵水晶 | `limit` | `4` | `sim/arena_depth.py:420` | `UNIT_SPECS` 硬编码 `limit=4`（`sim/arena_depth.py:1329`） |

### `arena_traits.ALTERNATIVES` — 可选替换特性（arena_traits.ALTERNATIVES）（未读 1 项）

| 条目 ID | 名称 | 参数键 | 声明值 | 文件位置 | 原因核查 |
|---|---|---|---|---|---|
| `9:trait_rain_dish` | 雨盘 | `weather` | `'rain'` | `sim/arena_traits.py:281` | `arena_traits.weather_tick` 硬编码 `active(battle, t) == "rain"`（`sim/arena_traits.py:449`） |

### `arena_gen3.GEN3_TRAITS` — 丰缘特性（arena_gen3.GEN3_TRAITS）（未读 1 项）

| 条目 ID | 名称 | 参数键 | 声明值 | 文件位置 | 原因核查 |
|---|---|---|---|---|---|
| `256:trait_blaze` | 猛火 | `fraction` | `0.25` | `sim/arena_gen3.py:138` | 条件不可达：`trait_blaze` 要求火属性招式命中，但力壮鸡本命「双爪火舞」为格斗属性且无可学火属性伤害技能机（`sim/arena_gen3.py:61`） |

## 6. 检测口径与已知说明

1. **复制操作不计为读取**：`TrackedDict` 为 `dict` 子类；`dict(td)`、`{**td}`、`td.copy()` 与 `copy.deepcopy(td)` 不触发读取计数，避免 `arena_keywords._option` 的 `dict(spec['params'])` 或 `arena_traits._default` 的 `deepcopy` 掩盖未读参数。
2. **仅统计规则运行期读取**：只运行 `combat.Battle` 构造与 `.run()`，不调用图鉴/UI 视图函数（如 `catalog()`、`view()`）及离线数学模型 `sim/keyword_amplify.py`（后者会读取 `ZONES[name]['cap']` 与部分 `REACTIONS` 参数，但战斗主逻辑 `sim/arena_v3.py` 并不读取它们）。
3. **元数据字段排除**：各表中的展示文案、标签与配方字段（如 `name`、`text`、`description`、`brief`、`idea`、`pairs`、`tags`、`core` 等）不纳入玩法参数计数；`arena_signatures._sig` 未显式传入的默认可选字段（`cond=()`、`n=None`、`thr=None`、`cd=0.`、`limit=None`、`cd_target=False`）及 `arena_traits` 中默认 `cooldown=0.` / `limit=None` 不纳入计数。
4. **无副作用保证**：`instrument_tables()` 在 `finally` 中完整恢复所有原字典与函数引用；单元测试校验插桩前后同种子对局结果逐字段一致。
