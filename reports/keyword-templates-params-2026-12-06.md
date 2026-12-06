# 词条升星模板（`TEMPLATES`）参数表化改造与表文/实测差异清单

> 2026-12-06 · 路线 B 第 2 步前置核心改造（分支 `feat/keyword-templates-read-params`，基于 `main` `5a7f189`）
> 目标：将 `sim/arena_keywords.py` 中 72 条词条升星模板（`TEMPLATES`，100 个声明参数）从 `sim/arena_v3.py` / `sim/arena_fields.py` 硬编码改为实时读取参数表，同时保证战斗行为与改前 **100% 等价**。

## 1. 改造前后未读参数对比

运行 `/usr/bin/python3 tools/unread_param_detector.py`（固定种子 304 场真实 `combat.Battle` 对局，覆盖 `73/73` 词条路线、`72/72` 词条模板、`10/10` 反应、`73/73` 专属机制）：

| 指标 | 改前（`5a7f189`） | 改后（本分支） | 变化 |
|---|---:|---:|---:|
| `arena_keywords.TEMPLATES` 已读 / 声明 | `0 / 100` | **`100 / 100`** | **+100** |
| `arena_keywords.TEMPLATES` 未读数 | `100`（`100.0%`） | **`0`（`0.0%`）** | **-100** |
| 全仓库 15 类内容表已读 / 声明 | `557 / 701`（`79.5%`） | **`657 / 701`（`93.7%`）** | **+100** |
| 全仓库未读参数总数 | `144`（`20.5%`） | **`44`（`6.3%`）** | **-100** |

剩余 44 项未读参数均位于本次改造范围之外的其他表（`INSPIRATION` 20、`items.FINISHED` 8、`REACTIONS` 5、`ZONES.cap` 5、`KEYWORDS.stack` 4、`ALTERNATIVES` 1、`GEN3_TRAITS` 1），详见 [`reports/unread-params-2026-12-06.md`](unread-params-2026-12-06.md)。

## 2. 行为等价（固定种子回放一致性）证据

在修改任何 `sim/` 代码前，于洁净 `main`（`5a7f189`）抓捕固定种子全量回放基线（记录每局 `winner`、`survivors`、`duration`、全单位终态 `[idx, team, species_id, hp, energy, alive]`、完整 `battle.events` SHA-256 及 `battle.fx.ledger` SHA-256）；改造后以相同种子重放并逐字节比对：

| 回归批次 | 覆盖范围 | 改前基线 SHA-256（`5a7f189`） | 改后复跑 SHA-256 | 差异局数 |
|---|---|---:|---:|---:|
| 304 场全量语料（278 `arena_v3` + 24 `arena_v4` + 1 `arena_v1` + 1 `base_v1`） | `73/73` 路线、`72/72` 模板、`10/10` 反应、`73/73` 专属 | `05e4ed93bc7331b750d8b68ed912bf098570e5e2dd67de3be10e5acc49329261` | `05e4ed93bc7331b750d8b68ed912bf098570e5e2dd67de3be10e5acc49329261` | **`0 / 304`** |
| 96 场常驻回归集（`arena_v3` 种子 `1000..1071` 共 72 场 + `arena_v4` 种子 `5000..5023` 共 24 场，已固化入 `tests/test_keyword_template_params.py`） | `73/73` 路线、`72/72` 模板（v3 + v4） | `90540ad5b0960bb0c51ce24278ccfc04a4cc7740b337807d9fdcfdcf52f1a4af` | `90540ad5b0960bb0c51ce24278ccfc04a4cc7740b337807d9fdcfdcf52f1a4af` | **`0 / 96`** |

其中 `arena_v3` 72 场子集哈希 `d6c888d48268c80187e8385bd3f21b57eae9cb79ef64e7da90c6421d09ec59e4`，`arena_v4` 24 场子集哈希 `ccece1825c691946be21399520cf6923484d236e5523a7dcbca6df3f4a28c6ee`，均 100% 逐字节一致。

## 3. 规则指纹登记

- 前序基线（`main` `5a7f189`）规则指纹：`d2f002ea48e57408f415d4dcd4409e2169986bc44c8745bec77ef583bedf3fa9` → 已按既有流程登记进 `tools/acceptance/session_save.py` 的 `SAME_LAYOUT_DEPTH_FINGERPRINTS`，保证旧存档无缝兼容。
- 改造后规则指纹：`e16d73411387bcfa0ba6026c86b984b834f8581a24e1bf70c294df61a6bb199c`（存档结构不变，战斗结果与事件流与前序版本 100% 等价）。

## 4. 表值 vs 实际行为差异清单（待拍板）

本次逐条核对全部 72 条模板（100 个参数）与规则执行代码后，所有**数值一致的条目**均已直接改为读取 `TEMPLATES` 参数；以下**表声明与现网行为存在差异**的条目已**严格保持现网实际玩法不变**（零回放偏移），同时确保声明参数已被规则代码真实读取，现逐条列出待决定是「按代码改表」还是「按表改规则」：

### A. 需拍板的核心差异（4 项 + 1 项近期历史已合入状态说明）

| # | 模板 ID / 名称 | 表声明与文案（`sim/arena_keywords.py`） | 现网实际执行行为（`sim/arena_v3.py` / `arena_fields.py`） | 当前保真实现 | 待拍板选项 |
|---|---|---|---|---|---|
| 1 | `spread.keystone`（洪流） | `coefficient=0.5`；文案：`本命主命中时，目标身上每种异常各复制 1 层给其邻格敌人；溅射命中也会复制`（`:465`） | `arena_v3.py` 在本命主命中与溅射命中时**100% 每次各复制 1 层**，从未按 `0.5` 做半数概率或每 2 次节流（`0.5` 源自离线连续模型 `sim/keyword_amplify.py:481` 的 `chain_triggers(coefficient=0.5)`） | `_spread_copy_stacks()` 读取 `coefficient` 并取 `math.ceil(coeff)`（`0.5 → 1`），`coeff <= 0` 时停用；保持现网复制 1 层零差异 | **按代码改表**：参数改为 `stacks=1`（与文案和现网一致）；或 **按表改规则**：改为每 2 次触发复制 1 层（对齐 `combo.keystone`） |
| 2 | `impact.deepen`（重击） | `distance=1, bonus=0.5`；文案：`〔冲击〕击退后再推 1 格（有空位时）；撞击伤害 +50%`（`:409`） | `arena_v3.py` 仅当**同一单位**同时持有 `impact.payoff` 和 `impact.deepen` 时把撞墙伤害乘以 `1 + bonus`。但 73 条路线全为 `main != sub`，且 `star_options()` / `arena_v4` 的 `routes_for()` 永远不会给同一单位同时提供这两条词条（304 场语料中 `impact.deepen` 撞墙 59 次，但同时有 `impact.payoff` 为 **0 次**），仅 `option_by_id()` 手工拼装可达 | `_on_knockback` 在 `impact.deepen` 撞墙/撞单位时读取 `bonus` 计算 `collision_mult`，供 `impact.payoff` 结算使用；保持现网零差异 | **按表改规则**：改为 `team_has(battle, source.team, 'impact.deepen')` 队内共享，或同时加成 `arena_engines.collide` / 阵地·2 冲击伤害；或 **按代码改表**：移除 `bonus=0.5` 与「撞击伤害 +50%」文案 |
| 3 | `toxin.deepen`（毒素浓缩）& `frost.deepen`（深寒） | `toxin.deepen`: `ramp=0.5`（`:373`）；`frost.deepen`: `slow=0.08`（`:385`）。两者均**未声明 `stacks`**，文案仅描述斜坡 +50% / 减速 5%→8%，且在 `PASSIVE_IMPLS` 中列为常驻修饰 | `arena_v3.py` `add_marks()` 无条件执行 `if has(source, key + '.deepen'): n += 1`，导致携带 `toxin.deepen` 或 `frost.deepen` 的单位每次施加对应异常时**实际隐藏额外 +1 层** | `add_marks()` 改为 `kw.TEMPLATES[key]['deepen']['params'].get('stacks', 1)`：对 `burn/shock.deepen` 真实读取表值 `stacks=1`，对 `toxin/frost.deepen` 暂保留现网 `+1` 层 | **按表改规则**：只对声明了 `stacks` 的 `burn/shock.deepen` 加层（移去 `toxin/frost.deepen` 隐藏 `+1` 层）；或 **按代码改表**：在 `toxin/frost.deepen` 补写 `stacks=1` 与对应文案 |
| 4 | `burn.keystone`（烈焰风暴） | `cap=10, detonate=10`；文案：`〔灼烧〕上限 6→10；满层时自动引燃`（`:369`；喷火龙专属文案 `:493` 写「满 10 层自动引燃」） | `arena_v3.py` `add_marks()` 以 `target.kw_marks['burn'] >= cap` 判定引燃；常规队伍 `cap == 10 == detonate`，但凑齐**异常 6（tier 3，全异常上限 +2）**时 `cap` 变为 `12`，现网在 **12 层**而非表值 `10` 层才引燃 | 以 `detonate_at = _tp('burn.keystone', 'detonate') + (cap - _tp('burn.keystone', 'cap'))` 读取 `cap` 与 `detonate`，常规为 `10`、异常 6 为 `12`，100% 等价 | **按代码改表/文案**：明确写「随上限满层引燃」（去除固定 10 层表述或去掉冗余 `detonate` 键）；或 **按表改规则**：固定在 `>= detonate`（10 层）引燃，不受异常 6 上限 +2 推迟 |
| 5 | `field.link`（撒钉）& `exposed.keystone`（弱点扩散）*(历史项状态)* | 早期报告标杆项：`field.link` 原写 `cells=1`、`exposed.keystone` 原写 `targets=2`。但在合并至 `main`（`5a7f189`）的提交 `0759481` 中已按附录 C 改表为 `field.link: cells=3` 与 `exposed.keystone: targets='adj'` | `arena_fields.place_rocks` 原固定 `[:3]`；`arena_v3.py` `exposed.keystone` 原遍历所有邻格。改造后 `place_rocks(..., max_cells=_tp(impl, 'cells'))` 与 `exposed.keystone`（`'adj' → None` / 整数 → `limit`）已真正读表生效 | 现 `field.link`（`cells=3`）与 `field.deepen`（`cells=3`）表值与行为完全一致；若后续改表为 `cells=1` 或 `targets=2`，规则会立即生效 | 请确认：`field.link`（接入·撒钉）与 `field.deepen`（本色·扩张）当前均铺 3 格岩钉且效果完全重合，是否维持 `cells=3` 还是将 `field.link` 改回 `cells=1`（`place_rocks` 已原生支持） |

### B. 次要文案/作用域偏差与未入表辅助常数（供路线 B 下一步「文案由数据生成」参考）

1. **时机/范围与文案细微偏差**（数值本身与表一致，已真实读表）：
   - `frost.keystone`（绝对零度）：`freeze=1.8, refill=2` 数值一致，但文案写「冰冻**结束时**再叠 2 层〔寒霜〕」，实际代码在**触发冰冻瞬间**立即将 `target.kw_marks['frost']` 设为 `refill`（`2`）。
   - `control.deepen`（缚紧）：`extend=0.4` 数值一致，但文案写「命中〔受控〕目标时，**控制**延长 0.4 秒」，实际代码仅延长**定身（`root_until`）**，不延长眩晕/冰冻/睡眠/麻痹/嘲讽。
   - `drain.link`（窃能）等被 3★ 反应灵感（`insp:*`）赋予时：`prepare()` 写入 `unit.kw_link_cd[keyword] = 3.`（对应灵感文案「每 3 秒一次」），但仅有 `burn/toxin/frost.link` 消费了 `kw_link_cd`，`drain.link` 等其余 `.link` 均固定使用模板自身 `every`（2.0 秒）或固定普攻次数。
2. **现网仍硬编码、未写入 `TEMPLATES.params` 的辅助常数**（本次不改动 `TEMPLATES` 结构，保留 100 声明参数口径不变，供下一步生成文案时统一入表）：
   - `burn.keystone` 引燃结算倍率（`3` 秒）、`exposed.deepen` 破绽强度上限（`0.30`）、`exposed.payoff` 冷却（`1.0s`）、`daunt.link` 持续（`3.0s`）、`daunt.keystone` 持续（`5.0s`）、`control.deepen` 冷却（`3.0s`）、`field.*` 岩钉持续（`6.0s`）与 `field.keystone` 开战格数（`3`）、`drain.keystone` 能量阈值（`≤10`）、`drain.payoff` 能量阈值（`<30`）、`shield.keystone` 冷却（`3.0s`）、`heal.payoff` 增伤持续（`3.0s`）、`retaliate.deepen` 冷却（`3.0s`）、`spread.payoff` 邻格人数上限（`3`）、`last_stand.deepen` 血线（`<50%`）、`last_stand.keystone` 血线（`≤30%`）与持续（`5.0s`）、`last_stand.payoff` 步长（每 `10%`）。
