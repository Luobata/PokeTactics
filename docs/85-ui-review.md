# 85 · 页面布局与交互 review（网页桌面 + 手机浏览器）

日期：2026-12-03。用户要求：「单独发起一个对页面布局交互做 review 的能力，重点看 web 浏览器交互 & 客户端手机交互」。

本文分三部分：怎么跑（第 1 节）、查什么、结果怎么读（第 2–3 节）、本次结果（第 4 节）。第 4 节只列在截图或测量里核实过的问题；本次只做 review，没有改产品代码。

## 1. 怎么跑

```bash
# 推荐：wrapper 在 8901–8919 找空闲端口起临时服务器（存档写临时目录），跑完自动停掉
cd /data00/home/yaochenghao/luobata/PokeTactics
PYTHONPATH=. ~/.local/share/poketactics-preview/venv/bin/python tools/acceptance/ui_review.py

# 只跑部分视口 / 流程；机器负载高时用 --slow 放大等待时间
... ui_review.py --viewports desktop-1440,phone-390 --flows play,battle --slow 1.5

# 已有服务器时直接跑 JS（不要指向 8799/8820/8821/8830/8831 这些预览服务）
NODE_PATH=~/.npm/_npx/e41f203b7505f1fb/node_modules \
  node tools/acceptance/ui_review.js --base http://127.0.0.1:8901 [--out DIR]
```

- 默认 5 个视口：`desktop-1440`（1440×900）、`desktop-1280`（1280×720）、`tablet-820`（820×1180，触屏）、`phone-390`（390×844，触屏，DPR 3）、`phone-360`（360×740，触屏，DPR 2）。另有可选的 `phone-landscape`（844×390），不在默认列表里。
- 5 个流程：`hub` 首页；`play` 准备阶段（海克斯选择层 → 先看看棋盘 → 选择 → 商店 → 选中并招募 → 单位详情 → 背包/强化(技能机)/羁绊/指令/战报面板 → 侦察敌方单位）；`route` 升星路线面板（seed 515 用 API 打到 2★）；`battle` 战斗回放窗口（回放、战报、统计、跳过到结算）；`dex` 图鉴（网格、卡片折叠、比较 3 张、词条筛选跳转、术语表折叠、搜索/排序/费用、6 个分页）。
- 全量约 5 分钟（这台机器 311 秒），视口按顺序跑。游戏都通过 `/api/demo/action` 新建，固定 seed，结果可复现。
- 输出到 `reports/ui-review/<日期>/`（`reports/` 已被 gitignore）：
  - `index.html`：按「视口 · 流程 · 步骤」排列截图，下面挂该步骤的检查结果。先看这个。
  - `findings.json`：`summary` 是按 `级别:检查项` 计数；`findings[]` 每条带 `viewport / flow / step / check / level / message / detail / shot`；`steps[]` 附带每步的测量值（视口、文本数、可点目标数、画布尺寸等）。
  - `<viewport>/NN-<flow>-<step>.png`：截图。

## 2. 自动检查项

级别：`fail` = 流程没走通或页面报错；`warn` = 需要看截图确认的布局/交互问题；`info` = 参考数据。

| check | 内容 | 说明 |
|---|---|---|
| `page-error` / `console-error` / `request-failed` / `http-error` | 页面异常、控制台错误、失败请求、4xx/5xx | 已排除被主动拦截的 Google 字体 |
| `flow` | 某个交互步骤没完成（点不到、面板没出现、招募后备战席没变化） | 先看对应截图，再判断是产品问题还是脚本时序 |
| `h-overflow` / `edge-clip` | 页面能横向滚动 / 元素越过视口左右边缘且不在滚动容器里 | 只报「根」元素 |
| `tap-small` / `tap-borderline` / `tap-inline` | 可点目标尺寸：触屏 < 32px 报 warn，32–40px 报 info；鼠标 < 16px 报 warn；行内术语单独计 | 量的是元素盒子，伪元素扩大的点击区算不进去 |
| `text-small` | 当前屏幕内小于 11px（触屏）/ 10px（桌面）的文字 | 已排除 sr-only 和 font-size:0 的图标替换 |
| `covered-control` | 控件中心点被别的元素盖住（重叠、浮层挡住按钮） | 被大于 60% 视口的全屏层挡住的另计为 `blocked-by-overlay`（info）；滚到吸顶栏下面的不算 |
| `text-overlap` | 两段文字互相压住且都画出来了 | |
| `text-truncated` | 省略号 / line-clamp 真的截断了文字 | info |
| `dialog-overflow` / `dialog-inline-long` / `nested-scroll` / `dialog-clipped` | 弹窗/面板超出视口、内嵌长面板、外层和内层都能纵向滚动、内容被 overflow:hidden 裁掉 | 对 `#ix-augment`、`#stage-drawer`、`#scout-dialog`、`#ix-sheet`、`#battle-dialog` 检查 |
| `bar-clip` | 滚动区滚到底后末尾内容仍压在固定/吸顶栏下面 | |
| `canvas-*` | 回放画布超出容器/视口、分辨率低于 CSS 尺寸×DPR、只占容器很小一部分 | |
| `title-only` | 图标按钮只靠 `title` 说明（触屏没有悬停提示） | info |
| `hover-only` | `:hover` 才显示的内容没有 focus/active/触屏对应规则 | info，按样式表扫描 |
| `layout-shift` | 加载后累计布局偏移 CLS ≥ 0.1 | |
| `focus-invisible` / `focus-offscreen` / `focus-order` | 桌面 Tab 30 次：焦点没有可见样式 / 落到不可见元素上 / 前几项顺序 | 只在桌面视口跑 |
| `esc-close` | 桌面按 Esc 关不掉侦察窗口、升星面板、回放窗口 | |
| `scout-detail` | 点敌方单位后，侦察窗口里该单位详情露出不足 160px | |
| `sticky-cover` / `compare-scroll` | 图鉴词条筛选跳转后网格顶部被吸顶导航盖住 / 比较表需要横向滚动 | |

自动检查只负责找线索。`tap-*`、`text-small` 数量多，要按页面挑重点；`covered-control` 在浮层打开时会把背景控件算进去，要结合截图看。写进结论之前，必须在截图或测量里复核。

## 3. 人工复核清单

自动检查覆盖不到的部分，看截图时逐项过一遍：

- 桌面：主操作（开始战斗、招募、选择）是否始终可见；抽屉/侦察面板打开时棋盘是否还看得见；弹窗是否一屏装下、只有一层滚动；Esc、× 都能关；悬停才出现的信息有没有点击入口。
- 平板（761–960px 宽）：桌面布局 + 触屏，最容易出现浮层盖住棋盘、按钮落在抽屉下面。
- 手机：底部 dock、底部面板、顶部选中条三层叠在一起时，棋盘、备战席、开始战斗是否还能点；点了某个对象后，屏幕上要直接出现它的信息，不能还要再滚一屏；固定页脚/操作栏有没有压住列表最后几行；文字 ≥ 11px，可点目标 ≥ 40px。
- 横屏手机：高度只有 390px，任何「先概览、后详情」的面板都会把详情推到屏幕外。

## 4. 本次结果（2026-12-03，main @ 36a3fe7）

运行：默认 5 视口 × 5 流程，164 张截图，311 秒；另跑了横屏 `phone-landscape` 的 play / battle。结果在 `reports/ui-review/2026-12-03/` 和 `reports/ui-review/2026-12-03-landscape/`，下文的截图路径相对于这两个目录。

**整体正常的部分**：所有视口都没有页面异常、控制台错误或失败请求，也没有页面级横向滚动。海克斯选择层在各视口都能完整选择；点「先看看棋盘」后背景控件全部可点。升星路线面板在各视口都能一屏装下。桌面 Tab 焦点都有可见样式；侦察窗口、升星面板、回放窗口都能用 Esc 关闭。

优先级：**P0** 功能坏了 / **P1** 影响正常游玩 / **P2** 打磨。本次没有发现 P0。

### 4.1 网页桌面（1440×900、1280×720）与平板（820×1180）

**P1-D1 关掉商店抽屉后侦察敌方单位，侦察面板掉到棋盘下方，页面被滚走 503px**（桌面 1440 / 1280）
- 现象：先关掉抽屉（`data-panel=""`），再点敌方单位。侦察面板没有停在右侧抽屉位，而是在棋盘下方另起一行、铺满整宽，页面自动滚到下面，自己的棋盘被推出视口。面板里自带的说明还写着「宽屏并排布阵」。抽屉开着时点敌方单位是正常的并排布局。
- 证据：`desktop-1440/16-play-scout.png`、`desktop-1280/16-play-scout.png`。测量：抽屉开着时 `.game-layout` 列为 `854px 400px 66px`，面板 x=946、宽 400；关掉抽屉后列为 `1268px 66px`，面板 x=78、宽 1268、y=378，`scrollY=503`。
- 原因：`play_layout.css:88` 的 `.stage-ui .game-layout.stage-shell[data-panel=""]`（特异性 0,4,0）覆盖了 `play_layout.css:1310` 的 `.stage-ui .game-layout.scouting-open`（0,3,0），抽屉位那一列被去掉了。
- 建议：`play_layout.css:1310` 的选择器提高特异性，例如改为 `.stage-ui .game-layout.stage-shell.scouting-open, .stage-ui .game-layout.stage-shell[data-panel=""].scouting-open`（平板段 `play_layout.css:1424` 已经这样写了），`> .stage-drawer { display:none }` 同理。加一条回归：关抽屉 → 点敌方单位 → 断言面板 x 在棋盘右侧、`scrollY` 不变。

**P1-T1 平板竖屏首次进入时商店抽屉默认打开，盖住大半个棋盘和开始战斗按钮；选中单位后操作条也在抽屉下面**（tablet-820）
- 现象：761–960px 宽度下，抽屉浮在棋盘右侧（`play_layout.css:1422` 的平板段）。820×1180 竖屏首次进入时抽屉默认展开（本地没有保存过面板状态）。结果是 4 个敌方单位、金币/等级 HUD、地形/指令芯片、HUD 工具按钮和「开始战斗」都被盖住，同时屏幕下方约 247px 是空的。选中备战席单位后，顶部操作条的「详情 / 设为核心 / 出售 / ×」4 个按钮也全部落在抽屉下面，点不到。
- 证据：`tablet-820/06-play-prep.png`、`tablet-820/09-play-unit-selected.png`。测量：抽屉 x=334–734，己方棋盘 x=171–659（盖住约 66% 宽度）；「开始战斗」中心点命中的是商店卡 `.kw-chips`；金币中心点命中 `drawer-header`；操作条 4 个按钮中心点都命中 `#stage-drawer`；页面内容底部 y=933，视口高 1180。prep 这一步共 30 个 `covered-control`。
- 建议：平板竖屏（`(min-width:761px) and (max-width:960px) and (orientation:portrait)`）改用手机那种底部半屏面板，棋盘留在上方（竖屏多出来的高度正好放得下）；或者至少在这个宽度下首次进入不要自动打开抽屉，并把 `#context-bar` 限制在抽屉左侧可见区域内。涉及 `play_layout.css`（平板段）和 `play_layout.js`（默认面板）。

**P2-D2 /play 在 1440×900 加载时整块舞台跳动，CLS = 0.589**
- 证据：独立复测两次都是 0.589，偏移发生在约 360ms，来源 `section.center-column.stage`、`#fight-button`、`footer.page-footer`；1280×720 是 0.08，手机为 0。
- 建议：状态到达前给 `.center-column.stage` / 棋盘区预留和渲染后一致的高度（或先渲染同尺寸骨架），避免首帧后整体下移。涉及 `play_layout.css` 桌面段和 `play.js` 首次渲染。

**P2-D3 桌面回放窗口有三层纵向滚动**（1440 / 1280）
- 证据：`desktop-1440/18-battle-replay.png`。1440：dialog 可视 854 / 内容 861，`aside.battle-report` 710 / 723，`#battle-events` 549 / 2507；1280：dialog 674 / 688，aside 557 / 610。外层只多出 7–14px，滚轮一滚整个窗口先晃一下。
- 建议：`battle.css` 中让 dialog 的网格行刚好装下（去掉多出的 padding/margin，或 dialog `overflow:hidden`），aside 不滚动，只保留 `#battle-events` 一层滚动。

**P2-D4 图鉴点卡片上的词条筛选后，网格顶部 72px 压在吸顶导航下面**（桌面、平板）
- 证据：`desktop-1440/24-dex-keyword-filter.png`：卡片顶部的费用行被导航栏盖住，显示「当前词条筛选 / N 个家族」的结果行也滚出了屏幕，用户看不出筛选是否生效。测量 gridTop=0，导航 bottom=72。
- 建议：`family_dex.js` 的筛选跳转改为滚到 `#fd-count` 所在的结果行，并在 `family_dex.css` 给 `#fd-grid`（或 html）加 `scroll-margin-top / scroll-padding-top: 导航高度 + 12px`。

**P2-D5 商店卡左下角「剩 20」和「已有 1/3」叠在一起**（桌面 1440、平板）
- 证据：自动检查 `text-overlap`（1440 在 x=981, y=794）；`tablet-820/09-play-unit-selected.png` 的无畏小子卡左下角可以直接看到叠字。`.shop-stock`（`play.css:1217`，left 6px / bottom 5px）和 `.depth-copies`（`play.css:4528`，left 6px / bottom 6px）都绝对定位在同一个角。卡片左上「1 费 · ✦」的 ✦ 也被「攻击型」标签压住半个（`desktop-1280/07-play-shop.png`）。
- 建议：桌面沿用手机的处理（`play_layout_phone.css:250-251`：copies 放左上，stock 放右下），左上费用行给角色标签留出位置。

### 4.2 手机浏览器（390×844、360×740，触屏；横屏 844×390 补充）

**P1-M1 回放窗口里的战场实况被底部操作栏压住，还要两层滚动**（全部手机视口）
- 现象：回放窗口本身要纵向滚动（内容比视口高），里面的「战场实况」列表又有自己的滚动。列表底部几行压在 sticky 的「全场阵容 / 下一轮」操作栏下面；想看完整日志，得先滚外层把列表露出来，再在列表里滚。
- 证据：`phone-390/18-battle-replay.png`（最后一行事件被底栏切掉）。dialog 可视/内容：390 为 844 / 1007，360 为 740 / 987，横屏为 388 / 857；`#battle-events` 可视 235 / 内容约 2250。`bar-clip`：列表滚到底后，末行仍在 `footer.battle-footer-actions` 下面。
- 建议：手机段（`play_layout_phone.css:542` 附近）取消 `.battle-events` 的 `max-height`（`battle.css:96`），只让 dialog 一层滚动，并给滚动内容加上等于底栏高度的 `padding-bottom`；或者把战报放进独立的底部面板。

**P1-M2 点敌方单位后看不到这个单位的信息，还要往下滚约一屏**（390 / 360 / 横屏）
- 现象：点棋盘上的敌方精灵，侦察页从顶部的「全场概览 / 训练家标签 / 站位格」开始显示，被点的单位详情在下面。
- 证据：`phone-390/16-play-scout.png`。单位详情顶部 y=706、只露出 138px（视口 844）；360 下只露出 47px（y=693 / 740）；横屏完全看不到（y=686 / 390，`2026-12-03-landscape/phone-landscape/14-play-scout.png`）。
- 建议：`play.js` 的 `openScout(..., {unit})` 在窄屏渲染完成后，执行 `#scout-unit-detail.scrollIntoView({block:'start'})` 并 focus（元素已有 `tabindex="-1"`），滚动偏移要扣掉 sticky 工具条的高度。

**P2-M3 侦察页标题被 sticky 工具条盖住，上方留了一条约 60px 的空白**（手机、横屏）
- 证据：同上截图，「KNOW YOUR OPPONENT」下面是空白。测量：`#scout-title`（「4·跟牌型 · 侦察」）top=125、高 30，被 y=90–164 的 `.scout-workspace-tools` 盖住。工具条的 sticky `top:72px`（`play.css:4265`）是桌面导航的高度，手机上导航已经隐藏。
- 建议：手机布局下把 `dialog.scout-modal.docked .scout-workspace-tools` 的 `top` 设为 0（写在 `play_layout_phone.css`），或改用 `var(--nav-h)`。

**P2-M4 顶部选中条盖住敌方后排**（390 / 360）
- 证据：`phone-390/08-play-shop-selected.png`、`09-play-unit-selected.png`、`phone-360/10-play-unit-detail.png`。`#context-bar` y=62–154，敌方后排格子 y=112–163，后排的灯笼鱼被完全挡住、点不到，要先关掉选中。
- 建议：选中条改放在 VS 分隔处或备战席上方；或者选中期间把棋盘整体下移。涉及 `play_layout_phone.css` 的 context-bar 定位。

**P2-M5 手机上偏小的可点目标**
- 回放时间轴 `#battle-seek` 高 16px（宽 258–288px）；「展开/收起战报」55×27；侦察关闭 × 30×40；页脚「继续存档」44×15（还是 8px 字）；羁绊面板构筑方案的 `summary` 高 19px；图鉴折叠 `summary` 22–23px、构筑方案标签 `a.plan-pill` / `a.fd-pill` 23–25px。截图见 `phone-390/18-battle-replay.png`、`phone-390/06-play-prep.png`。
- 建议：手机段统一 `min-height:40px`（range 用 `::-webkit-slider-thumb` 放大到 28px 以上，再加上下 padding）；页脚在游戏页手机布局下可以直接隐藏（`play_layout_phone.css:279`），因为菜单里已有对局入口。

**P2-M6 手机上过小的文字**
- 商店卡库存「剩 20」6px（`play.css:2740-2745`）；页脚 8px；回放窗口的「存活 / 第 1 轮 / 回放中 / 2.9 / 12.9 秒」8px；侦察页 eyebrow、背包 `tiny-label` 8px；图鉴卡片 `dt`、分区标题、费用 `small` 普遍 10px（图鉴首屏 1000 多段）。
- 建议：手机最小字号定为 11px；6px 的库存数字至少提到 10–11px，或改成图标加数字。

**P2-M7 图鉴比较表在手机上看不出每列是谁**
- 证据：`phone-360/23-dex-compare.png`。表格最小宽度 580px，容器只有 298/328px，第二列从中间被切开，也没有可以横向滚动的提示；表头（精灵名）和首列都不吸附，表格高 1209px，往下滚以后不知道各列是谁。
- 建议：`family_dex.css` 在 `max-width:620px` 下改成逐张卡片对比，或给 `thead th` 加 `position:sticky; top:0`、首列加 `position:sticky; left:0`，并加左右渐隐提示。

**P2-M8 触屏上只靠 title 说明的图标按钮**
- 商店锁定按钮 `#lock-button`（只有锁图标，说明写在 title「锁定商店：下一轮保留伙伴」里）、抽屉的 `drawer-size` / `drawer-close`、侦察站位格（单位信息只写在 title 里）。触屏上没有悬停提示。
- 建议：锁定按钮加可见文字「锁定」，或锁定后显示状态文字；站位格的信息已经能点开详情，title 可以保留作补充。

### 4.3 没有覆盖到的部分

- 进化分支选择面板（`#branch-sheet`，需要凑齐 3 张分支家族）、选秀 `#draft-overlay`、对局结束 `#result-dialog`、历史战报、羁绊目录弹窗、新开一局确认框，都还没写进流程。
- 真机差异：iOS Safari 的 `dvh` / 安全区 / 橡皮筋滚动、安卓键盘弹出，都要在真机或 Dora 云真机上补测（见 phone-preview 相关文档）；本工具只用 Chromium 模拟触屏。
- 触摸拖拽布阵、长按菜单已有 `tests/frontend/play_phone_flow.js` 覆盖，这里没有重复。
- 横屏只跑了 play / battle 两个流程。

## 5. 修复记录（2026-12-04）

四个 P1 和 P2-M3 已修复，前后对比见 `reports/ui-review/2026-12-04-layoutfix-before/` 与 `-after/`。

| 问题 | 修法 | 结果 |
|---|---|---|
| P1-D1 桌面关抽屉后侦察面板掉到棋盘下 | `play_layout.css` 补同等特异性的 `.stage-shell.scouting-open` 选择器 | 1440：面板 x=946（棋盘右侧），页面不滚动 |
| P1-T1 平板竖屏抽屉盖住棋盘 | 新增平板竖屏段：抽屉改为棋盘下方整行、商店两列；玩家主动打开的面板若在屏幕底部会滚入视野 | 被遮挡控件 30 → 0 |
| P1-M1 手机回放两层滚动、末行被底栏压住 | 手机段取消战况列表的高度限制，只保留弹窗一层滚动 | 嵌套滚动、底栏遮挡均消失；手机上战况列表不再自动跟随最新一条 |
| P1-M2 手机点敌方单位看不到详情 | 根因是侦察面板在手机和平板上高度等于内容、无法滚动；改为 `height:auto` 并在打开后把单位详情滚到工具条下方 | 390 / 360 / 横屏详情都在首屏 |
| P2-M3 手机侦察工具条盖住标题 | 手机和平板的吸顶 `top` 改为 0 | 标题可见 |

回归：`tests/frontend/play_scene_geometry.js` 增加平板首访和各视口的侦察检查，`tests/frontend/play_phone_flow.js` 增加手机回放单层滚动检查；在修复前的代码上这些检查会失败。
