# 75 · 设计资料库：与试玩并列的图鉴与设计面板（2026-11-28）

> 起因：用户要求把项目按模块分块看——渲染 / 动画、交互设计（手机操作）、策略玩法各自独立——
> 并在 demo（/play）旁边加几个设计页面：宝可梦图鉴、道具与技能机组合、局内天气地形机制、玩法组合（策划预期）。
> 本篇记录入口、每页的数据来源、推导口径与缺口清单。不改玩法规则与数值。

## 1. 入口

| 地址 | 内容 |
|---|---|
| `/design` | 总览：三大模块（策略玩法 / 渲染与动画 / 交互设计）、各页数量、缺口条数、策略类设计文档索引 |
| `/design/dex` | 宝可梦图鉴 |
| `/design/items` | 道具合成 · 技能机 |
| `/design/climate` | 天气 · 地形 · 场地 |
| `/design/playstyles` | 玩法组合 |
| `/design/render` | 渲染与动画：工具入口与文档索引 |
| `/design/interaction` | 交互设计：手机操作清单、弹层栈、设计变量 |
| `/design/gaps` | 缺口清单 |
| `/api/design/<分区>` | 上面各页的数据（`overview / dex / items / climate / playstyles / render / interaction / gaps`） |

- 站点导航在「游戏试玩」右边新增「设计资料库」；/play 手机菜单的站点链接里也有它（`play_phone.js` 的保留列表）。
- 子页在导航里都高亮「设计资料库」（`portal.wrap_page` 把 `/design/*` 归到 `/design`）。
- 导航多了一项，≤620px 时导航行改为横向滑动（`portal.css`），不再挤出屏幕。

## 2. 数据来源：不另存一份

服务端 `tools/acceptance/design_catalog.py` 在请求时从现行规则现算，按进程缓存；页面脚本 `design.js` 只负责排版，
测试会检查脚本里没有任何天气 / 宝可梦 / 道具名字（`test_page_script_holds_no_game_tables`），
并临时改动 `arena_climate.CLIMATES`、`arena_depth.TERRAINS` 确认页面数据跟着变（`test_views_follow_the_rule_tables_instead_of_a_copy`）。

规则口径：**arena_v2 + families_v2**（新开局默认）。读取资料不创建对局、不写存档。

每条内容标注来源：

| 标记 | 含义 |
|---|---|
| 规则数据 | 直接读规则表（sim/ 里的常量、目录函数） |
| 数据推导 | 由规则数据计算（增长比、最低成本、出现频率、克制关系……） |
| 设计预期 | 规则或配装顾问里已有的设计文案（策划预期，未经平衡验证） |

| 页面 | 来源 |
|---|---|
| 图鉴 | `arena_families`（家族、路线、池量）· `demo._piece_view(…, 'arena_v2')`（部署面板，含星级倍率 / 费用档缩放 / 定位修正）· `arena_depth.mentor_piece` + `arena_skills.skill_for_piece`（v2 早期形态借用终形本命 75%）· `arena_depth.MOD_CHOICES`（2★/3★ 技能强化）· `arena_traits` · `bond_view.catalog_for_templates` · `techniques.compatible_species` · `shop.ARENA_LEVEL_ODDS` / `economy.LEVEL_POP` |
| 道具 · 技能机 | `interaction_view._tree_static`（与 /play 背包里的合成树同一份，docs/71）· `items.catalog / obtainable('arena_v2')` · `arena_item_synergy`（共鸣、觉醒、双持）· `arena_mech_items.GUIDE`（定位与配装联动）· `techniques.catalog('arena_v2')` + `catalog_advice.TECHNIQUES` · 图标 `play_icons.js`（原创矢量） |
| 天气 · 地形 | `arena_climate`（天气表、倍率、`forecast()`）· `arena_weather`（技能机天气窗口）· `arena_depth.TERRAINS / terrain_for_round` · `arena_traits` 的 `weather` 字段 · 道具 `weather_kind` |
| 玩法组合 | `bond_view.catalog_for_templates` + `arena_bonds.TACTICS`（阈值、设计文案）· `arena_depth.BOND_RULES / ORDERS / AUGMENTS / TIER_SCALE / STAR_MULT` · `data/typechart.json` · `arena_mech_items.GUIDE`（用合成的阵容上下文求值，得到「这个羁绊 / 技能机会点亮哪些装备联动」）· `catalog_advice.BUILDS`（设计流派） |
| 渲染与动画 | `arena_scenarios.SCENARIOS`、`assets/pmd`、`assets/motion|vfx` 计数、docs 标题 |
| 交互设计 | docs/74 §4（弹层栈）与 §5（手机交互层）的表格原样解析；`play_tokens.css` 的触控 / 字号变量 |

## 3. 各页内容与推导口径

### 3.1 宝可梦图鉴
- 68 家族 / 151 形态，按属性、羁绊、定位、世代、费用、稀有筛选，筛选条件写进地址（可分享）。
- 详情：每条进化分支（伊布 5 条）一张 1★/2★/3★ 表：张数与金币、面板倍率、属性、定位与射程、六项面板及相对上一星的变化、本命（含借用说明）、技能强化二选一、技能机次数；以及特性、羁绊、可学技能机。
- **升星加成方向**（推导）：1★→3★ 部署面板增长比最高的两项（攻速取攻击间隔倒数），加上定位 / 射程 / 本命 / 属性的变化。规则里没有这个字段（见缺口清单）。

### 3.2 道具 · 技能机
- 组件（含组件基础属性）、8×8 合成表、成品卡（按组件 / 共鸣标签 / 定位筛选）、宝物、共鸣、双持、装备规则与 arena_v2 停用装备。
- 成品详情：图标公式（组件 + 组件 → 成品 + 组件 → 觉醒）、效果、觉醒条款、定位与配装联动（设计预期）、双持、共鸣。
- 技能机：适用属性、当前卡池可学形态（逐个调用 `compatible_species`）、配装文案与代价；**组合效果**（推导）= 以「只学了这台技能机」的上下文去求值配装顾问的联动条件，加上同天气的道具与特性。可输入宝可梦名字反查能学哪些。

### 3.3 天气 · 地形 · 场地
- 预报规则、平静轮数、转天气时刻、祈天价格、技能机覆盖时长；**出现频率与转天气比例**按 `forecast()` 跑 200 个种子 × 30 轮统计（预报只由种子决定）。
- 八种天气：强化 / 削弱属性与倍率、规则行、受益与被削弱的形态、联动特性 / 技能机 / 道具 / 羁绊（含深度断点）。
- 六种阶段地形：生效格子（本地 3×6 示意）、轮换示例（3 个种子）；场地：岩钉及其联动。

### 3.4 玩法组合（策划预期）
- **羁绊流派**（推导）：25 个羁绊。阈值与深度断点来自规则；最低成本 = 卡池里最便宜的成员家族凑关键档（各 1★）；
  **强势期** = max(所需人口对应的等级, 最贵成员在商店出现率 ≥10% 的等级)，≤L4 前期、L5–6 中期、L7 后期；
  核心候选 = 高费成员；顺风 / 逆风天气；远程占比 → 适合地形；联动装备（配装顾问求值）；
  **克制关系**：战术羁绊用 sim 里的 counterplay 文案（设计预期），属性羁绊按属性克制表推导。
- **双深度断点组合**（推导）：两两组合同时开深度断点最少要几个不同家族（双属性家族同时计入），人口上限 9；136 种组合全部可达，按所需家族数排序。
- **升星经济**（推导）：费用 × 星级的面板倍率、张数、金币，用于比较低费追三星与高费单卡。
- **装备共鸣路线**、**战术指令**、**规则型海克斯**（规则数据）。
- **设计流派**（设计预期）：`catalog_advice.BUILDS` 33 套，逐条按 arena_v2 校验：核心件失效（装备停用、成员不在池中、学不了技能机、转化型海克斯不在池）/ 只需换可选海克斯 / 原样成立。

## 4. 手机与壳 App

- 沿用 docs/74 的设计变量：加载 `play_tokens.css`；控件 ≥ `--touch-min`（44px），文字 ≥ `--fs-xs`（11px），安全区留白。
- ≤760px：单列卡片、分区标签横向滑动并吸顶、工具栏两列、表格横向滚动；详情改为底部弹层（92% 高）。
- **返回键**：页面提供 `PokeTacticsShell.onBack()`（docs/73 的协议），先关详情弹层，再在资料库内后退，最后回到 /play。壳 App 不用改。
- 详情弹层打开时地址带 `?id=`，浏览器后退同样只关弹层；Esc 关弹层。
- `?art=off` 隐藏所有精灵图（以属性色块 + 首字代替），用于要离开局域网的截图——PMD 精灵仅限非商业使用，不上公网。

## 5. 缺口清单（服务端检出，`/design/gaps`）

| 模块 | 缺口 | 处理 |
|---|---|---|
| 图鉴 · 本命 | 暴鲤龙、鲤鱼王在 arena_v2 战斗中仍用通用「家族打击」（终形也没有专属本命可借） | 图鉴标「通用打击」 |
| 图鉴 · 特性 | 鲤鱼王没有配置特性 | 显示「未配置」 |
| 图鉴 · 升星 | 39 条路线不足三段形态，3★ 沿用上一形态 | 表格照常显示，注明沿用 |
| 图鉴 · 升星 | 规则里没有「升星加成方向」字段 | 按面板增长比推导；如需策划指定方向需在家族表加字段 |
| 天气 | 极光强化的妖精系在当前卡池和 17 系属性表里都不存在 | 这部分加成没有受益者 |
| 天气 | 转天气概率（第 6 轮起约 30%）写在 `forecast()` 函数体里，没有命名常量 | 页面用统计值 |
| 地形 | 地形只按格子位置生效，没有与属性 / 道具 / 特性的直接联动 | 「适合谁」由地形标签 + 射程推导 |
| 设计流派 | 33 套里 11 套核心件在 arena_v2 失效（聚光镜、专爱头巾、黄 / 红围巾、疾风羽、天气石已停用），18 套只是可选海克斯已移出 v2 候选池；这些流派写于 arena_v1 时期 | 页面逐条标出 |
| 设计流派 | 没有「强势期」字段 | 按人口与商店出货等级推导 |
| 羁绊 | 属性羁绊没有「克制关系」字段 | 按属性克制表推导 |

## 6. 验证

- `tests/test_design_catalog.py`：数据（卡池覆盖、星级面板等于 arena_v2 部署面板、借用本命、改规则表页面跟着变、合成树与 /play 同源、技能机可学对象逐个合法、天气频率合计 1、妖精缺口与卡池一致、退役装备判为核心件失效、docs/74 表格解析）、静态（入口紧挨试玩、脚本不含游戏数据）、HTTP（各页 200 且带导航、API 各分区、未知 404、读资料不建存档）、Chromium（下条）。
- `tests/frontend/design_catalog_flow.js`：1280×800 桌面、390×844 与 360×740 触屏手机；每页数量与 API 一致、筛选、详情弹层（三列星级表、觉醒条款、受益者）、伊布切分支、Esc / 壳 App 返回钩子关弹层、无横向滚动、控件 ≥44px、文字 ≥11px、浏览器后退、无页面错误。带第二个参数时同时保存截图（`?art=off`）。
- `tests/test_portal.py` 的导航断言随导航新增一项更新。
- **真机**（Dora 云真机 Pixel 9a / Android 15，壳 App 1.0.139，经 `--tether-port` 连分支预览）：
  `tools/android/design_shell_e2e.py` 全部通过——/play 里点「≡ 菜单」→「设计资料库」（adb 真实点击）进入；
  点「隐藏精灵图」后逐页访问（7 页都渲染了接口数据、无横向滚动、无图片）；图鉴与道具详情弹层打开后按系统返回键先关弹层、
  页面不变（壳 App 日志 `back -> page closed an overlay`）；不开弹层时返回键在资料库内逐页后退，最后回到 /play，全程没有弹「退出游戏？」。
  证据：`reports/evidence/design-catalog-2026-11-28/phone/`（截图已缩小；`summary.json`、`logcat.txt` 去掉了地址）。
  桌面 1280×800 与 360×740 的 Chromium 截图在同目录 `desktop/`、`chromium-phone/`。截图全部是 `?art=off`；
  /play 菜单那张只截了菜单面板，不含棋盘精灵。

## 7. 预览：分支服务

合并前，分支跑在独立的常驻服务上（与 main 的 8820 / 8821、#3 的 8830 / 8831 互不影响，存档分开）：

| 项 | 值 |
|---|---|
| 地址 | `http://<开发机IP>:8840/design`、`https://<开发机IP>:8841/design`（同一张预览证书，壳 App 内置信任） |
| 代码 | worktree `../PokeTactics-design-preview`，每 2 分钟跟随 `origin/feat/design-catalog-pages` |
| 配置 | `~/.config/poketactics-preview/design.env`；单元 `poketactics-design-preview.service` + `poketactics-design-preview-update.timer`（systemd --user） |
| 存档 | `~/.local/share/poketactics-preview/saves-design` |

- 手机浏览器：直接打开 `http://<开发机IP>:8840/design`（VPN 用户用 VPN 地址）。
- 壳 App：**两指同时按住屏幕 2 秒** → 隐藏设置页 → 服务器地址填 `https://<开发机IP>:8841/play` →「保存并重新加载」；
  进游戏后「≡ 菜单」→「设计资料库」。切回 main：同一页点「恢复默认地址」。
- 合并后常驻预览（8820，跟随 main）2 分钟内自动带上 /design；之后停掉分支服务：
  `systemctl --user disable --now poketactics-design-preview poketactics-design-preview-update.timer`。

## 8. 没做的 / 已知限制

- 渲染与动画、交互设计两块只给了入口与已有内容索引（文档、工具、docs/74 表格），没有新的演示。
- 「强势期」「升星方向」「克制关系」是从规则数据推导的近似，不是胜率统计；设计流派的强度没有重新跑对局验证。
- 设计流派（`catalog_advice.BUILDS`）本身没有按 arena_v2 更新，本次只校验并标出失效项，没改内容。
- 资料库只看 arena_v2 / families_v2；旧规则（arena_v1、species_v1）仍在 /pokedex。
- 横屏手机与 iOS 没有单独验证。
