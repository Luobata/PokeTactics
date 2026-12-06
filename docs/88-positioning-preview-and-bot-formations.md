# 88 · 布阵范围与条件提示 + 机器人阵型库

日期：2026-12-06。承接站位调研报告中的**方案 1**（布阵范围与条件提示，只改界面不动平衡）和**方案 2**（机器人阵型库，看对手确定性换阵），拆分为两个独立提交依次落地。

---

## 一、方案 1：布阵范围与条件提示（只改界面，不动平衡）

### 1.1 单一半径常量表与只读分析器

为避免前端/接口与战斗仿真各自维护一份半径数字产生漂移，所有站位范围半径均从 `sim/` 真实结算模块导出单一常量，战斗结算与布阵预览共同引用：

| 模块 | 导出常量 | 值 | 对应规则 |
|---|---|---:|---|
| `sim/arena_skills.py` | `ALLY_SUPPORT_RANGE`、`SPLASH_RADIUS`、`SPLASH_LIMIT`、`STANCE_RANGE`、`CHAIN_RANGE`、`SUPPORT_SELF_ALLOWED` | 2 / 1 / 2 / 2 / 2 | 2 格友军治疗/护盾/回能/增益、目标邻格溅射（至多 2 名）、2 格架势、2 格连锁 |
| `sim/arena_depth.py` | `SUPPORT_AURA_RANGE`、`ROCK_BULWARK_RANGE`、`MANA_SIPHON_RANGE`、`PROTECT_CORE_GUARD_RANGE`、`PROTECT_CORE_TAUNT_RANGE`、`COVER_AHEAD_STEP`、`BLAST_CORE_RANGE`、`CHAIN_REACTION_RANGE` | 1 / 1 / 1 / 1 / 2 / 1 / 1 / 1 | 辅助光环、岩壁、能量虹吸、护驾相邻防守、护驾 2 格嘲讽、远程掩护、爆裂核、连锁爆破 |
| `sim/arena_mech_items.py` | `TAUNT_BELL_RANGE`、`REVIVAL_SEED_RANGE`、`RALLY_WHISTLE_RANGE`、`BOOMERANG_RANGE`、`KINGS_ROCK_RANGE` | 2 / 1 / 2 / 2 / 2 | 挑衅铃、复活种子、号角、回旋镖、王者之证 |
| `sim/arena_item_synergy.py` | `GUARD_RESONANCE_RANGE`、`GUARD_4_TAUNT_RANGE`、`ARCANE_RESONANCE_RANGE`、`STRIKE_4_RANGE`、`IMPACT_2_SPLASH_RANGE`、`DUO_FIRST_STRIKE_RANGE` | 1 / 2 / 2 / 2 / 1 / 2 | 守护 2/4 档、奥术共鸣、强袭 4 档、震荡 2 档、先手双件 |
| `sim/arena_bonds.py` | `MINDSONG_RANGE`、`DRAGON_PRESSURE_SPLASH_RANGE` | 2 / 1 | 念力共鸣、龙威溅射 |
| `sim/arena_v3.py` | `ALLY_EFFECT_RANGE`、`ADJ_RANGE` | 2 / 1 | 词条友军效果（传能/护持/包扎）与邻格词条（弱点扩散/岩钉） |

新增只读分析模块 `sim/arena_positioning.py`（零战斗副作用、零随机数消耗）：

- `unit_effect_rules(owned, team_ctx)`：输出单枚棋子的全部可序列化站位规则（作用形状、半径、是否排除自身、条件检查与中文未满足提示）。
- `evaluate_positioning(board, enemy_rows, team_ctx)`：按当前站位评估每枚棋子的作用格与条件满足状态，同时计算敌方溅射多打风险与同列击退撞晕风险。
- `bench_only_positioning(bench, team_ctx)`：棋盘为空时也能为备战席选中/拖入的棋子提供规则预览。
- `is_aoe_threat` / `is_dive_threat` / `piece_knockback_sources`：复用于方案 2 的对手威胁识别。

### 1.2 界面范围预览、红标提示与威胁预测扩展

- **后端扩展（`tools/acceptance/demo.py`）**：
  - `_threat_preview` 新增 `positioning`（每枚棋子的 `cells` / `rules` / `warnings`、`core_loc`）、`enemy_aoe`、`splash_risks`、`enemy_knockback`、`knockback_risks`、`stacked_columns`。
  - `_depth_view` 同步输出 `positioning`（含备战席规则），`_matchup_signature` 计入备战席变化。
- **前端棋盘与拖拽预览（`play.html`、`play_layout.js`、`play_phone.js`、`play_depth.js`、`play_layout.css`、`play_layout_phone.css`）**：
  - 选中棋盘或备战席单位时，在棋盘上高亮其作用格：2 格友军效果（`.cue-ally`）、相邻光环（`.cue-aura`）、嘲讽/挑衅铃（`.cue-taunt`）、溅射/直线/连锁（`.cue-splash`）、前后排条件（`.cue-row`）。
  - 桌面鼠标拖拽（`play_layout.js:setDragPreview`）与手机/平板触摸拖拽（`play_phone.js`）实时按悬停格在客户端重算作用格与条件状态（`evaluateRulesAt`），移动途中即见红绿反馈。
  - 条件未满足时棋子与作用格标红（`.cue-source-unmet`、`.cue-cell-unmet`），棋盘下方 `#pos-cue-bar` 显示中文说明（如「挑衅铃在后排嘲讽不到人」「护驾核心旁没有防守型」「幸福蛋 2 格内没有队友，生蛋无法生效」）。
  - 开战威胁面板 `#threat-summary` 新增「站位条件未满足」「会被敌方溅射多打」「同列身后有队友 · 会被击退撞晕」三组可点击跳转条目，对应我方棋格附被动风险角标（`.pos-unmet`、`.threat-splash-risk`、`.threat-kb-risk`）。

### 1.3 附录 C 文案纠偏与注释修正（以代码为准，不改规则）

| 文件 | 位置/条目 | 修正内容 |
|---|---|---|
| `sim/arena_signatures.py` | 40 胖可丁「催眠曲」 | 去掉文案中多余的「2 格内」（代码为全队存活队友） |
| `sim/arena_signatures.py` | 45 霸王花「毒粉转嫁」 | 去掉文案中多余的「2 格内」（代码为随机一名无毒敌人） |
| `sim/arena_keywords.py` | `exposed.keystone`（弱点扩散） | 修正为「所有邻格敌人」（与 `targets='adj'` 一致） |
| `sim/arena_keywords.py` | `field.link`（撒钉） | 修正为「3 格岩钉（6 秒）」（与 `cells=3` 一致） |
| `sim/arena_keywords.py` | `charge.link` / `shield.link` / `heal.link` | 补全「2 格内」射程说明（与 `ALLY_EFFECT_RANGE=2` 一致） |
| `sim/arena_depth.py` | `chain_reaction`（连锁爆破） | 去掉错误的「不触发连锁」，改为与代码一致的击杀连环爆破说明 |
| `sim/arena_depth.py` | `prefer_target` 及模块注释 | 去掉错误的「刺客猎核心」注释，改为与实现一致的远程优先残血目标说明 |
| `sim/items.py` | `heavy_boots`（厚底靴） | 补充说明免疫「击退碰撞伤害」（仍会被眩晕） |

### 1.4 方案 1 验证与三端界面核对

- 对齐与交互单测：`tests/test_positioning_preview.py` + `tests/frontend/play_positioning_preview.js`（10/10 通过），核对 `arena_positioning` 与 `arena_skills._allies` / `_near_enemies` / `arena_depth` 常量一致，并覆盖桌面/平板/手机三端 Playwright 选中、悬停拖拽、红标警告与溅射/击退威胁预测。
- 布局与迁移回归：`tests/test_play_layout.py`（20/20 通过）、`tests/test_arena_effect_bus.py`（5/5 战斗金样本事件流零变化）、`tests/test_bond_depth_migration.py`（4/4 通过）。
- UI Review（`tools/acceptance/ui_review.py --viewports desktop-1440,tablet-820,phone-390 --flows play`）：0 fail、0 console/page error，三端截图已逐张人工目检：
  - `reports/positioning-preview/desktop-1440-positioning.png`
  - `reports/positioning-preview/tablet-820-positioning.png`
  - `reports/positioning-preview/phone-390-positioning.png`

---

## 二、方案 2：机器人阵型库与看对手换阵

### 2.1 五套阵型模板（`sim/arena_depth.py:FORMATIONS`）

全部模板均使用己方半场局部坐标（行 0 = 前排，行 2 = 后排）并经 `_to_global` 映射到队 0 / 队 1，严格满足 180° 中心对称与无重叠格：

| 键名 | 名称 | 摆法特点 | 适用场景 |
|---|---|---|---|
| `center` | 中央方块 | 按定位分行、中列外扩，顺应高地/能量泉/荆棘丛/泥沼/余烬地形格 | 通用默认、强地形格、无对手信息（兼容旧调用与野怪轮） |
| `spread` | 分散阵 | 棋盘错位（至多 9 枚两两曼哈顿距离 ≥ 2）；高地上优先占 `(2,2)/(2,4)` 高地格；荆棘丛避开边列 | 对手范围本命/溅射多 |
| `corner_bait` | 角落诱饵阵 | 核心与辅助缩入一角抱团、**主坦留角护核**、**副坦/次强近战放远端对角后排 `(2,5)/(2,0)` 吸收突进**；由 `side_hint` 奇偶确定性镜像左右角 | 对手含突进/俯冲/闪击/冲锋号角，或己方双辅助且敌方低范围 |
| `line_row` | 横排阵 | 单排横向一字展开（圣域或远程占多数时站后排，近战/余烬/泥沼站前排），减少同列叠放 | 圣域地形、对手击退/推开来源 ≥ 2 |
| `line_col` | 竖列阵 | 前坦—中远—后辅纵深排成竖列，吃满远程「掩护」减伤与相邻光环 | 平原对手远程占比高且击退少 |

### 2.2 确定性选阵规则与 `docs/31` 快照契约

- `choose_formation(comp, opponent=None, terrain='plain', *, opponent_augments=(), opponent_order='none', ruleset='arena_v4')` **不调用任何随机数**，仅消费对手公开阵容、公开海克斯与指令：
  1. `opponent is None` 或空场 → `center`（兼容历史调用与 PvE）。
  2. 对手范围威胁 `opp_aoe >= 3`（或小人口 `opp_n <= 4` 且 `opp_aoe >= 2` 且非高地/能量泉）→ `spread`。
  3. 对手突进/俯冲/冲锋号角压力 `opp_dive >= 2`（非荆棘丛），或 `opp_dive >= 1` / `opponent_order == 'blitz'`（非荆棘丛/能量泉/余烬）→ `corner_bait`。
  4. 强格位地形（`highland` / `mana_spring` / `brambles` / `swamp` / `embers`）→ `center`；`sanctum` → `line_row`。
  5. 平原回退：对手击退来源 `opp_kb >= 2` → `line_row`；对手远程占比高（`opp_ranged >= 3` 或过半且 `opp_kb <= 1` 且己方有远程）→ `line_col`；己方辅助 ≥ 2 且 `opp_aoe <= 1` → `corner_bait`；其余 → `center`。
- **承诺快照契约（`docs/31-prebattle-preparation-flow.md`）**：
  - `Session._opponent_view()` 在每轮准备阶段生成对手快照时调用一次 `choose_formation`，将结果冻结到 `self.opponent_formation` 并随 `opp_view['formation']` 暴露。
  - `_enemy_rows`、`_committed_matchup`、`_fight_rendered` 均严格复用 `self.opponent_formation` 与 `side_hint = round_no + opp.seat`；准备期间玩家怎么调阵，机器人都不会暗中换位。
  - 机器人之间自动对战（`sim/arena.py:battle_options`）各自依据本轮对手阵容调用 `positions_for(..., opponent=...)`。

### 2.3 规则指纹与旧存档兼容

- `tools/acceptance/session_save.py` 维持 `schema_version = 5`，在深度版 `arena` 段新增**可选**字段 `opponent_formation`（为 `None` 时省略）。
- 在 `SAME_LAYOUT_DEPTH_FINGERPRINTS` 中依次登记前驱规则指纹：
  - `c13b8add9842e67143355188a1a59e792c4026d4e4c53f8bdf385a719b3f8a43`（基线 `638605b`）
  - `ce1c828cf3f6bdb2593efd117417b3700b9e1e523e6ec4b3b150df495822af47`（方案 1 提交 `0759481`）
- 方案 2 最终规则指纹：`d2f002ea48e57408f415d4dcd4409e2169986bc44c8745bec77ef583bedf3fa9`。
- 载入旧深度版存档时，`opponent_formation` 缺省回落为 `None`（战斗使用 `center`），不会拒载或触发中途换阵。

### 2.4 平衡指标与站位循环赛对比（改前 vs 改后）

#### 2.4.1 `sim/keyword_lab.py --ruleset arena_v4`（6000 场同种子配对）

在完全相同的 6000 个随机种子（`seed=1..6000`）下对比「旧机器人（固定 `center`）」与「新机器人（阵型库 `choose_formation`）」：

| 指标 | 改前（永远中央） | 改后（阵型库） | 变化 Δ |
|---|---:|---:|---:|
| 家族胜率标准差（`fam_win_std`，68 个家族） | 0.0766 | 0.0781 | +0.0015 |
| 家族差值标准差（`fam_gap_std`） | 0.0840 | 0.0855 | +0.0015 |
| 家族胜率极差（min ~ max） | 0.323 ~ 0.664 | 0.338 ~ 0.652 | 区间收窄 0.027 |
| 输出定位斜率（每多 1 只 `attack` 胜率变化） | -0.0011 | +0.0044 | +0.0055 |
| 坦克定位斜率（每多 1 只 `defense` 胜率变化） | +0.0100 | +0.0009 | -0.0091（更近 0） |
| 辅助定位斜率（每多 1 只 `support` 胜率变化） | -0.0086 | -0.0063 | +0.0023（更近 0） |

结论：家族强度分布基本不变且极值略有收敛；三类定位斜率全部收束到 `±0.0063` 以内（较改前最大 `|0.0100|` 更均衡）。

#### 2.4.2 `sim/engine_lab.py`（1500 对，`arena_v4`）

| 引擎 | 改前制造者开 | 改前制造者关 | 改前差值 | 改后制造者开 | 改后制造者关 | 改后差值（±95%） |
|---|---:|---:|---:|---:|---:|---:|
| 撞墙 | 0.448 | 0.397 | +0.051 ±0.017 | 0.467 | 0.407 | **+0.060 ±0.017** |
| 雨天 | 0.494 | 0.433 | +0.062 ±0.015 | 0.505 | 0.455 | **+0.051 ±0.015** |
| 晴天 | 0.605 | 0.542 | +0.063 ±0.016 | 0.597 | 0.541 | **+0.057 ±0.016** |

结论：三大局内引擎的正向收益均稳定保持在 +5%~+6%，未因换阵受损。

#### 2.4.3 整局探针 `tools/acceptance/depth_balance_probe.py --seeds 1-48`

- 48 局机器人整局：平均回合 `27.88`，冠军均费 `2.52`、均星 `1.60`，终盘三星单位 `123` 个；6 个主轴均有夺冠（`affliction 15 / guard 13 / tempo 10 / offense 6 / position 3 / suppression 1`），15 种双轴原型全出现（全场 Shannon 有效数 `9.45`，48 局样本冠军有效数 `7.16`）。

#### 2.4.4 站位循环赛 `sim/formation_lab.py`（400 种子 × 4 场双互换）

每个种子同时互换**阵容归属**与**攻防半场**（每对 4 场），彻底抵消抽卡强弱与先手偏差：

**A. 纯平原（`--terrain plain --seeds 400`，排除地形格干扰）**
- 新机器人阵型分布：`line_row 307 / line_col 198 / spread 173 / corner_bait 83 / center 39`
- **新机器人（自适应）对旧机器人（中央方块）胜率：`54.6% ±1.9%`**（显著胜出；且 4 套非中央阵型被选中时胜率全部超过 54%：`corner_bait 55.8%`、`line_col 55.3%`、`line_row 54.3%`、`spread 54.1%`）

| 玩家固定站位 | 对旧机器人（中央） | 对新机器人（阵型库） | 变化 Δ（±95%） |
|---|---:|---:|---:|
| **clump（永远集中摆）** | **0.518** | **0.490** | **-0.028 ±0.022** |
| corner（边角抱团） | 0.532 | 0.524 | -0.007 ±0.025 |
| spread（棋盘分散） | 0.509 | 0.476 | -0.034 ±0.025 |
| back_row（全员后排） | 0.528 | 0.513 | -0.015 ±0.024 |
| front_row（全员前排） | 0.498 | 0.475 | -0.023 ±0.026 |
| split_rows（前后两排） | 0.466 | 0.474 | +0.008 ±0.024 |

**B. 全地形轮换（`--terrain all --seeds 400`）**
- 新机器人阵型分布：`center 443 / spread 173 / line_row 121 / corner_bait 34 / line_col 29`
- **新机器人（自适应）对旧机器人（中央方块）胜率：`50.8% ±1.9%`**（其中 `corner_bait 56.7%`、`line_col 53.1%`、`line_row 51.8%`；按地形：`sanctum 53.3%`、`plain 52.2%`、`swamp 51.8%`、`highland 51.3%`、`embers 50.0%`、`mana_spring 49.6%`、`brambles 47.4%`）

| 玩家固定站位 | 对旧机器人（中央） | 对新机器人（阵型库） | 变化 Δ（±95%） |
|---|---:|---:|---:|
| **clump（永远集中摆）** | **0.462** | **0.448** | **-0.013 ±0.016** |
| corner（边角抱团） | 0.508 | 0.509 | +0.001 ±0.018 |
| spread（棋盘分散） | 0.428 | 0.432 | +0.004 ±0.016 |
| back_row（全员后排） | 0.486 | 0.493 | +0.007 ±0.017 |
| front_row（全员前排） | 0.454 | 0.461 | +0.007 ±0.017 |
| split_rows（前后两排） | 0.437 | 0.431 | -0.006 ±0.018 |

**结论**：
1. 玩家「永远集中摆（`clump`）」对旧机器人在平原曾有 `51.8%` 小幅优势，面对新阵型库机器人显著下降 `-2.8%` 至 `49.0%`（全地形则从 `46.2%` 进一步降至 `44.8%`），**不再稳赢**。
2. 新机器人在纯平原上比旧机器人稳定强出 `+4.6% ±1.9%`，全地形轮换下亦保持正向（`50.8%`）；同时符合调研报告预期：在不改范围技能瞄准逻辑（方案 3）前，边角抱团（`corner`）仍是单模板下最稳健的固定站位（平原 `52.4%`、全地形 `50.9%`），后续若要给抱团制造更强反制压力，需配合方案 3「范围本命瞄准最大敌群」。

---

## 三、回归验证清单

- 新增单测：`tests/test_positioning_preview.py`、`tests/frontend/play_positioning_preview.js`、`tests/test_bot_formations.py`。
- 完整验证通过（共 328 项测试 0 失败）：
  - 核心与专项（137 项）：`test_bot_formations`、`test_positioning_preview`、`test_arena_effect_bus`、`test_arena_depth`、`test_arena_v4`、`test_arena_geometry`、`test_demo_contracts`、`test_arena_keywords`、`test_arena_signatures`。
  - 扩展回归（167 项，2 skipped）：`test_session_save`、`test_keyword_lab`、`test_play_page`、`test_play_phone`、`test_play_mobile`、`test_play_interactions`、`test_play_keywords`、`test_play_context`、`test_play_feedback`、`test_arena_combat`、`test_arena_rules`、`test_arena_builds`、`test_arena_round_settlement`、`test_item_synergy`、`test_mech_items`、`test_counterplay`、`test_bot_value_contracts`。
  - 三端 Playwright 布局（20 项）：`test_play_layout`（含 `PlaySceneGeometry` 与 `PlayBranchFlow`）。
  - 旧存档迁移（4 项，`/usr/bin/python3`）：`test_bond_depth_migration`。

