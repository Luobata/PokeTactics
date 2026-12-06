/* arena_v2 depth edition UI: terrain, draft, targeted refresh, item economy,
 * skill modifiers, core unit, bond breakpoints and the battle benefit ledger.
 * play.js calls PlayDepth.render(ctx) after each render and
 * PlayDepth.renderLedger(meta) when a battle report is shown. Everything here
 * is additive: arena_v1 states (no state.depth) leave the page untouched. */
(function () {
  "use strict";
  let ctx = null;
  const $ = (id) => document.getElementById(id);
  const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[ch]));

  // Keyed writes (docs/66): rebuild markup / badges only when they changed.
  const setHTML = (el, html) => {
    if (!el || (el.__src === html && el.__first === el.firstChild)) return;
    el.innerHTML = html;
    el.__src = html;
    el.__first = el.firstChild;
  };
  /** One decoration per host, identified by its first class; replaced only when its markup changes. */
  function decoration(host, cls, html) {
    if (!host) return;
    const old = host.querySelector(`.${cls}`);
    if (old && old.__sig === html) return;
    old?.remove();
    if (!html) return;
    host.insertAdjacentHTML("beforeend", html);
    const added = host.querySelector(`.${cls}`);
    if (added) added.__sig = html;
  }

  function ensure(id, tag, anchor, where = "afterend", className = "") {
    let node = $(id);
    if (!node && anchor) {
      node = document.createElement(tag);
      node.id = id;
      if (className) node.className = className;
      anchor.insertAdjacentElement(where, node);
    }
    return node;
  }

  function sourceLabel(source) {
    return {augment: "海克斯", bond: "羁绊断点", item: "装备", skill_mod: "技能强化",
            terrain: "地形", edition: "规则", depth: "规则"}[source] || source;
  }

  // ------------------------------------------------------------ terrain + draft
  // docs/61: terrain, orders and simulation live in the 指令 panel (HUD chips mirror
  // them); the draft opens as a sheet; targeted refresh gets its own shop row.
  const hostOr = (id, fallback, fallbackWhere) => $(id) ? [$(id), "beforeend"] : [fallback, fallbackWhere];

  function renderTerrain(depth) {
    const [anchor, where] = hostOr("orders-host", document.querySelector(".board-scene"), "beforebegin");
    const strip = ensure("depth-strip", "section", anchor, where, "depth-strip");
    if (!strip) return;
    const terrain = depth.terrain;
    const next = terrain.next && terrain.next.id !== terrain.id
      ? `<span class="depth-next">第 ${Number(terrain.stage_end) + 1} 轮起：${esc(terrain.next.name)}</span>` : "";
    const draftRounds = (depth.draft_rounds || []).join(" / ");
    const sim = depth.simulation;
    const unchanged = simulationUnchanged(sim);
    const runSize = simulationRunSize(sim);
    const pct = (value) => Math.round(Number(value) * 100);
    const range = Array.isArray(sim?.win_rate_range) ? sim.win_rate_range : null;
    const meter = sim?.win_rate != null && range
      ? `<span class="depth-sim-meter" role="img" aria-label="胜率约 ${pct(sim.win_rate)}%，区间 ${pct(range[0])}–${pct(range[1])}%"><i style="left:${pct(range[0])}%;width:${Math.max(2, pct(range[1]) - pct(range[0]))}%"></i><b style="left:${pct(sim.win_rate)}%"></b></span>` : "";
    const coreName = sim?.core ? (state().board || []).flat().find((p) => p?.uid === sim.core.uid)?.name || "核心" : "";
    const simCard = sim
      ? `<div class="depth-sim-result${unchanged ? "" : " stale"}"><b>模拟 ${Number(sim.battles)} 场${sim.extended ? "（同阵容追加样本）" : ""}${sim.opponent ? ` · 对 ${esc(sim.opponent)}` : ""}：胜 ${Number(sim.wins)} · 负 ${Number(sim.losses)}${sim.draws ? ` · 平 ${Number(sim.draws)}` : ""}</b>${sim.win_rate != null ? `<strong class="depth-sim-rate">胜率约 ${pct(sim.win_rate)}%${range ? `（区间 ${pct(range[0])}–${pct(range[1])}%）` : ""}</strong>` : ""}${meter}<span class="depth-sim-facts">${sim.median_survivors != null ? `<span>存活中位数 ${esc(sim.median_survivors)}</span>` : ""}${sim.core ? `<span>核心${coreName ? ` ${esc(coreName)}` : ""}平均承伤 ${Number(sim.core.avg_damage_taken)}</span>` : ""}${sim.carry ? `<span>主要输出 ${esc(sim.carry.name)} · 场均 ${Number(sim.carry.damage)}</span>` : ""}</span>${(sim.ledger || []).map((row) => `<span>${esc(row.name)} · 场均触发 ${row.triggers} · 收益 ${Number(row.value)}</span>`).join("")}${unchanged ? "" : '<em class="depth-sim-stale">阵容已调整（或刷新了页面）：再次模拟会换一套全新样本，方便对比前后。</em>'}</div>`
      : "";
    const simLabel = unchanged ? `追加 ${runSize} 场` : "模拟对战";
    const simTitle = unchanged
      ? `阵容未变：在已有 ${Number(sim.battles)} 场之外再模拟 ${runSize} 场，缩小胜率区间。不影响正式结果。`
      : `对本轮对手模拟 ${runSize} 场（固定的独立种子，调整阵容前后可直接对比），不影响正式结果。`;
    setHTML(strip, `<div class="depth-terrain terrain-${esc(terrain.id)}" title="${esc(terrain.description)}"><b>地形 · ${esc(terrain.name)}</b><span>${esc(terrain.description)}</span>${next}</div><div class="depth-rules-hint"><span>选秀轮：${esc(draftRounds)}</span><span>升 2★/3★ 选择技能强化</span><span>可指定 1 名核心</span><button type="button" class="depth-sim-button" data-depth-simulate ${!ctx.canPrep() || depth.simulations_left <= 0 ? "disabled" : ""} title="${esc(simTitle)}">${simLabel} · 剩 ${Number(depth.simulations_left)} 次</button></div>${orderBar(depth)}${simCard}${depth.streak_pve ? '<p class="depth-note depth-warn">你正在连胜：野怪轮的每只野怪都会 +1 星。</p>' : ""}`);
    paintTerrain(terrain);
  }
  function paintTerrain(terrain) {
    const cells = new Set((terrain.cells || []).map(([r, c]) => `g${r},${c}`));
    for (const tile of $("ally-board")?.querySelectorAll("[data-loc]") || []) {
      const on = cells.has(tile.getAttribute("data-loc"));
      tile.classList.toggle("terrain-cell", on);
      tile.classList.toggle(`terrain-${terrain.id}`, on);
    }
  }

  function orderBar(depth) {
    const current = depth.order || "none";
    const options = depth.orders || [];
    const hints = depth.order_hints || {};
    const chosen = options.find((o) => o.id === current);
    // A hint that says the order cannot do anything this round dims the button (still selectable).
    const weak = (id) => (id === "cut_supply" && hints.cut_supply && !Number(hints.cut_supply.targets))
      || (id === "protect_core" && hints.protect_core && !hints.protect_core.has_core);
    return `<div class="depth-orders" role="group" aria-label="战术指令"><b>战术指令</b><div class="depth-order-list">${options.map((o) => {
      const note = hints[o.id]?.note || (o.id === "none" ? o.brief : "");
      return `<button type="button" class="depth-order${o.id === current ? " on" : ""}${weak(o.id) ? " weak" : ""}" data-depth-order="${esc(o.id)}" title="${esc(o.description)}" aria-pressed="${o.id === current}" ${!ctx.canPrep() ? "disabled" : ""}><strong>${esc(o.name)}</strong>${note ? `<small>${esc(note)}</small>` : ""}</button>`;
    }).join("")}</div><span class="depth-order-brief">${esc(chosen?.brief || "")}</span></div>`;
  }

  // Simulation sample bookkeeping: the server extends an unchanged lineup's sample,
  // so the button says "追加" only while the lineup still matches the simulated one.
  const simSignatures = new Map();
  let simRun = 10;
  let justSimulated = false;
  const state = () => ctx.state;
  function lineupSignature(s) {
    const board = (s.board || []).flatMap((row, r) => row.map((p, c) => p
      ? [r, c, p.uid, p.star, p.item, p.extra_item, p.is_core, (p.skill_mods || []).map((m) => m.id || m.name).join("+"), p.technique?.id || ""].join(":") : "")).join("|");
    return [s.round, board, s.depth?.order, (s.augments?.selected || []).map((a) => a.id).join("+")].join("#");
  }
  const simKey = (s, sim) => `${s.sid}:${sim.round ?? s.round}:${sim.battles}:${sim.wins}:${sim.losses}`;
  function rememberSimulation(s) {
    const sim = s.depth?.simulation;
    if (!sim) return;
    if (!sim.extended && Number(sim.battles) > 0) simRun = Number(sim.battles);
    const key = simKey(s, sim);
    if (simSignatures.get(key)) return;
    let stored = null;
    try { stored = sessionStorage.getItem(`poketactics.sim.${key}`); } catch (_) { /* no storage */ }
    const signature = stored || (justSimulated ? lineupSignature(s) : null);
    simSignatures.set(key, signature);
    if (signature && !stored) try { sessionStorage.setItem(`poketactics.sim.${key}`, signature); } catch (_) { /* no storage */ }
  }
  function simulationUnchanged(sim) {
    if (!sim) return false;
    const signature = simSignatures.get(simKey(state(), sim));
    return Boolean(signature) && signature === lineupSignature(state());
  }
  const simulationRunSize = () => simRun;

  function renderThreat(depth) {
    const threat = depth.threat;
    const early = threat?.early || {};
    const windowSec = Number(threat?.window) || 5;
    const posUnits = threat?.positioning?.units || depth.positioning?.units || {};
    const splashByUid = new Map((threat?.splash_risks || []).map((row) => [row.uid, row]));
    const kbByUid = new Map((threat?.knockback_risks || []).map((row) => [row.uid, row]));
    for (const tile of $("ally-board")?.querySelectorAll("[data-loc]") || []) {
      const p = ctx.pieceAt(tile.getAttribute("data-loc"));
      const n = p && threat?.counts?.[p.uid];
      decoration(tile, "depth-threat", n ? `<span class="depth-threat" title="开战时有 ${n} 名敌人首先攻击它">⚔${n}</span>` : "");
      const row = p && early[p.uid];
      let pressure = "";
      if (row && (Number(row.taken) > 0 || Number(row.falls) > 0)) {
        const share = Math.max(0, Math.min(1, Number(row.share) || 0));
        const falls = Number(row.falls) || 0;
        pressure = `<span class="depth-pressure${falls ? " falls" : share >= 0.5 ? " heavy" : ""}" style="--share:${Math.round(share * 100)}%" title="前 ${windowSec} 秒承伤约 ${Math.round(share * 100)}% 生命（${Number(row.taken)}）${falls ? `；3 次模拟中 ${falls} 次倒下` : ""}"><i></i>${falls ? "<b>!</b>" : ""}</span>`;
      }
      decoration(tile, "depth-pressure", pressure);
      const warns = p ? (posUnits[p.uid]?.warnings || []) : [];
      const splashRisk = p ? splashByUid.get(p.uid) : null;
      const kbRisk = p ? kbByUid.get(p.uid) : null;
      tile.classList.toggle("pos-unmet", warns.length > 0);
      tile.classList.toggle("threat-splash-risk", Boolean(splashRisk));
      tile.classList.toggle("threat-kb-risk", Boolean(kbRisk));
      const dotReasons = [
        ...warns.map((w) => `站位未满足：${w.text}`),
        ...(splashRisk ? [`溅射风险：${splashRisk.note}`] : []),
        ...(kbRisk ? [`击退撞晕风险：${kbRisk.note}`] : []),
      ];
      const dotCls = warns.length ? "unmet" : kbRisk ? "kb" : splashRisk ? "splash" : "";
      decoration(tile, "depth-pos-dot", dotCls
        ? `<span class="depth-pos-dot ${dotCls}" aria-hidden="true" title="${esc(dotReasons.join("；"))}"></span>`
        : "");
    }
    const byLoc = new Map((threat?.enemies || []).map((e) => [e.loc, e]));
    document.querySelectorAll("#enemy-board [data-enemy-loc]").forEach((tile) => {
      const row = byLoc.get(tile.dataset.enemyLoc);
      tile.classList.toggle("depth-threat-source", Boolean(row));
      const title = row ? `${row.name}${row.ranged ? "（远程）" : ""} 开战首先攻击：${row.target}` : null;
      if (title && tile.title !== title) tile.title = title;
    });
  }

  function renderDraft(depth) {
    const [anchor, where] = hostOr("draft-host", $("depth-strip"), "afterend");
    const panel = ensure("depth-draft", "section", anchor, where, "depth-draft");
    if (!panel) return;
    const draft = depth.draft;
    if (!draft || draft.status !== "pending") {
      panel.hidden = true;
      setHTML(panel, "");
      return;
    }
    panel.hidden = false;
    const mine = draft.options.find((o) => o.taken_by_you);
    setHTML(panel, `<div class="depth-draft-head"><b>共享选秀 · 第 ${Number(draft.round)} 轮</b><span>血量低者先选。你是第 ${draft.your_position ?? "—"} 位；顺序：${draft.order.map(esc).join(" → ")}</span></div><div class="depth-draft-options">${draft.options.map((o) => {
      const taken = o.taken_by && !o.taken_by_you;
      return `<button type="button" class="depth-draft-card${taken ? " taken" : ""}${o.taken_by_you ? " mine" : ""}" data-depth-draft="${o.index}" ${taken || mine || !ctx.canPrep() ? "disabled" : ""}><img src="${window.pokeSpriteUrl ? window.pokeSpriteUrl(o.species) : `/demo/sprite/${Number(o.species)}.png`}" alt=""><strong>${esc(o.name)}</strong><small>${Number(o.cost)} 费</small><span class="depth-draft-reward">+ ${esc(o.reward?.name || "")}</span>${taken ? `<em>${esc(o.taken_by)} 已选</em>` : ""}</button>`;
    }).join("")}</div><p class="depth-note">未选择时，开战会自动拿走剩余第一个选项。</p>`);
  }

  // ------------------------------------------------------------ shop
  function renderShop(state, depth) {
    document.querySelectorAll("#shop [data-shop]").forEach((card) => {
      const p = state.shop[Number(card.dataset.shop)];
      if (!p) return;
      decoration(card.querySelector(".shop-art"), "depth-copies",
        p.owned_copies ? `<span class="depth-copies">已有 ${Number(p.owned_copies)}/3</span>` : "");
      card.classList.toggle("blocked", Boolean(p.blocked));
      if (p.blocked && card.title !== p.blocked) card.title = p.blocked;
      const info = card.querySelector(".shop-info");
      decoration(info, "depth-merge", p.merge_note ? `<div class="depth-merge">${esc(p.merge_note)}</div>` : "");
      const star = p.star_progress;
      let progress = "";
      if (star && (Number(star.owned_copies) > 0 || star.merges_now)) {
        const text = star.merges_now ? `买下即升 ${Number(star.next_star) || 2}★`
          : star.next_star ? `已有 ${Number(star.owned_copies)} 张 · 还差 ${Number(star.copies_to_next_star)} 张到 ${Number(star.next_star)}★`
          : "已满培养";
        progress = `<div class="depth-star-progress${star.merges_now ? " now" : ""}">${text}</div>`;
      }
      decoration(info, "depth-star-progress", progress);
    });
    const refresh = $("refresh-button");
    if (refresh && depth.refresh.free > 0)
      refresh.querySelector("span") && (refresh.querySelector("span").textContent = `免费 ×${depth.refresh.free}`);
    const [anchor, where] = hostOr("shop-subtools", refresh, "afterend");
    const host = ensure("depth-targeted", "div", anchor, where, "depth-targeted");
    if (!host) return;
    const current = host.querySelector("select")?.value || "";
    setHTML(host, `<span class="depth-targeted-label">按属性刷新</span><select aria-label="定向刷新属性" ${!ctx.canPrep() ? "disabled" : ""}>${depth.refresh.types.map((t) => `<option value="${esc(t.id)}" data-chip="${esc(state.type_colors?.[t.id] || "")}" ${t.id === current ? "selected" : ""}>${esc(t.name)}系</option>`).join("")}</select><button type="button" data-depth-refresh-type ${!ctx.canPrep() || state.you.gold < depth.refresh.targeted_cost ? "disabled" : ""}>定向刷新 · ${Number(depth.refresh.targeted_cost)} 金</button>`);
  }

  // ------------------------------------------------------------ inventory
  function renderInventory(state, depth) {
    const stats = depth.items.stats || {};
    document.querySelectorAll("#inventory [data-equip]").forEach((button) => {
      const key = button.dataset.equip;
      const html = `<button type="button" data-depth-dismantle="${esc(key)}" ${!ctx.canPrep() ? "disabled" : ""}>拆解${depth.items.dismantle_cost ? ` · ${depth.items.dismantle_cost} 金` : "（免费）"}</button><button type="button" data-depth-sell-item="${esc(key)}" ${!ctx.canPrep() ? "disabled" : ""}>出售 +${Number(depth.items.sell_value)} 金</button>`;
      const existing = button.nextElementSibling?.classList.contains("depth-item-actions") ? button.nextElementSibling : null;
      if (existing && existing.__sig === html) return;
      existing?.remove();
      if (stats[key] && !button.querySelector(".depth-item-stats")) {
        const line = document.createElement("span");
        line.className = "depth-item-stats";
        line.textContent = `组件属性：${stats[key]}`;
        button.querySelector(".item-description")?.after(line);
      }
      const actions = document.createElement("div");
      actions.className = "depth-item-actions";
      actions.innerHTML = html;
      actions.__sig = html;
      button.after(actions);
    });
  }

  // ------------------------------------------------------------ unit detail
  function renderDetail(state, depth) {
    const card = document.querySelector("#unit-detail .unit-detail-card:not(.shop-detail)");
    const p = ctx.selected() ? ctx.pieceAt(ctx.selected()) : null;
    if (!card || !p) return;
    const mods = (p.skill_mods || []).map((m) => `<span class="depth-mod" title="${esc(m.description)}">${esc(m.name)}</span>`).join("");
    const options = (p.mod_options || []).map((m) => `<button type="button" class="depth-mod-option" data-depth-mod="${esc(m.id)}" ${!ctx.canPrep() ? "disabled" : ""}><strong>${esc(m.name)}</strong><span>${esc(m.description)}</span></button>`).join("");
    const onBoard = ctx.selected()?.startsWith("g");
    const extra = p.extra_item
      ? `<div class="detail-item depth-extra"><p class="detail-item-heading"><span class="detail-item-badge">◆</span><strong>第二装备位：${esc(p.extra_item_name)}</strong></p><button type="button" data-depth-unequip-extra ${!ctx.canPrep() ? "disabled" : ""}>卸下 · ${Number(depth.items.unequip_cost)} 金</button></div>`
      : p.item_slots >= 2 ? '<p class="depth-note">第二装备位空闲：在仓库选择装备后点它即可装上。</p>' : "";
    const html = `<div class="depth-unit-head"><span>本命强化</span>${mods || '<em>升到 2★ 时可选第一项强化</em>'}</div>${options ? `<p class="depth-note">选择一项本命技能强化（永久）：</p><div class="depth-mod-options">${options}</div>` : ""}${extra}<div class="detail-actions"><button type="button" data-depth-core ${!ctx.canPrep() || (!onBoard && !p.is_core) ? "disabled" : ""}>${p.is_core ? "♛ 取消核心" : "♛ 设为核心"}</button></div><p class="depth-note">核心：第二装备位、自身属性羁绊计数 +1、生命攻击 +15%；但敌方俯冲单位会优先扑向核心。卸下装备在本规则下花费 ${Number(depth.items.unequip_cost)} 金。</p>`;
    const existing = card.querySelector(".depth-unit");
    if (existing && existing.__sig === html) return;
    existing?.remove();
    const section = document.createElement("section");
    section.className = "depth-unit";
    section.innerHTML = html;
    section.__sig = html;
    card.querySelector(".detail-actions")?.before(section);
  }

  function decorateCells(state) {
    const all = [...state.board.flat(), ...state.bench];
    const tiles = [...($("ally-board")?.querySelectorAll("[data-loc]") || []), ...($("bench")?.querySelectorAll("[data-loc]") || [])];
    for (const tile of tiles) {
      const p = ctx.pieceAt(tile.getAttribute("data-loc"));
      decoration(tile, "depth-core-mark", p?.is_core ? '<span class="depth-core-mark" title="核心">♛</span>' : "");
      decoration(tile, "depth-mod-pips", p && ((p.skill_mods || []).length || (p.mod_options || []).length)
        ? `<span class="depth-mod-pips${(p.mod_options || []).length ? " pending" : ""}" title="${(p.mod_options || []).length ? "可选择技能强化" : "已强化"}">${"◆".repeat((p.skill_mods || []).length)}${(p.mod_options || []).length ? "?" : ""}</span>` : "");
    }
    return all;
  }

  // ------------------------------------------------------------ bond breakpoints
  function renderBondRules(depth) {
    const list = $("synergy-list");
    const box = ensure("depth-bond-rules", "div", list, "afterend", "depth-bond-rules");
    if (!box) return;
    const quests = (depth.quests || []).map((q) => {
      const last = q.last_round == null ? "" : Number(q.last_triggers) > 0
        ? `第 ${Number(q.last_round)} 轮触发 ${Number(q.last_triggers)} 次` : `第 ${Number(q.last_round)} 轮：${esc(q.last_reason || "未触发")}`;
      return `<span class="depth-quest${q.done ? " done" : ""}"><b>${esc(q.name)}</b> ${q.done ? "✓ 已完成" : `${Number(q.progress)}/${Number(q.goal)}`}${last ? `<small>${last}</small>` : ""}</span>`;
    }).join("");
    const questBox = `<p class="depth-note">羁绊任务：断点在本场产生收益并获胜计 1 次，满 ${Number(depth.quest_goal || 3)} 次奖励 2 金 + 1 组件（每个断点一次）。</p>${quests ? `<div class="depth-quests">${quests}</div>` : ""}`;
    const relevant = depth.bond_rules.filter((r) => r.current > 0);
    setHTML(box, (relevant.length
      ? `<p class="bond-group-title">深度断点 · 改变打法</p>${relevant.map((r) => `<div class="depth-bond${r.active ? " on" : ""}"><strong>${esc(r.type_name)} ${Number(r.current)}/${Number(r.count)} · ${esc(r.name)}</strong><span>${esc(r.effect)}</span></div>`).join("")}`
      : '<p class="depth-note">上场同属性伙伴达到门槛后，会解锁改变战斗行为的深度断点（如飞行 4 俯冲后排、岩石 4 掩护邻格）。</p>') + questBox);
  }

  // ------------------------------------------------------------ battle ledger
  function renderLedger(meta) {
    const host = $("battle-rewards-panel");
    const box = ensure("battle-ledger", "div", $("battle-combinations") || host?.lastElementChild, "afterend", "depth-ledger");
    if (!box) return;
    const rows = Array.isArray(meta?.ledger) ? meta.ledger : [];
    if (!rows.length) {
      box.hidden = true;
      box.innerHTML = "";
      return;
    }
    const fmt = (row) => [
      row.damage ? `伤害 ${row.damage}` : "", row.estimated ? `增伤≈${row.estimated}` : "",
      row.heal ? `治疗 ${row.heal}` : "", row.shield ? `护盾 ${row.shield}` : "",
      row.energy ? `能量 ${row.energy}` : "", row.prevented ? `减伤≈${row.prevented}` : "",
    ].filter(Boolean).join(" · ") || (row.idle ? "未触发（条件未满足或站位不在范围内）" : row.passive ? "常驻加成（已计入面板）" : "已触发");
    const side = (team) => rows.filter((r) => r.team === team).map((r) => `<tr><td><i class="buff-src">${esc(r.source_name || sourceLabel(r.source))}</i>${esc(r.name)}</td><td>${Number(r.triggers) || "—"}</td><td>${esc(fmt(r))}</td></tr>`).join("");
    box.hidden = false;
    box.innerHTML = `<h3>收益账本${meta.terrain ? ` · 地形「${esc(meta.terrain.name)}」` : ""}</h3><p class="depth-note">每个规则来源在本场实际做了什么；“≈”为按真实伤害推算的被动加成。</p><table><thead><tr><th>我方来源</th><th>次数</th><th>收益</th></tr></thead><tbody>${side(0) || '<tr><td colspan="3">本场没有触发</td></tr>'}</tbody></table><table><thead><tr><th>敌方来源</th><th>次数</th><th>收益</th></tr></thead><tbody>${side(1) || '<tr><td colspan="3">本场没有触发</td></tr>'}</tbody></table>`;
  }

  // ------------------------------------------------------------ events
  document.addEventListener("click", async (event) => {
    const target = event.target.closest("[data-depth-order],[data-depth-simulate],[data-depth-draft],[data-depth-refresh-type],[data-depth-dismantle],[data-depth-sell-item],[data-depth-mod],[data-depth-core],[data-depth-unequip-extra]");
    if (!target || !ctx || !ctx.canPrep()) return;
    event.preventDefault();
    event.stopPropagation();
    if (target.dataset.depthOrder) await ctx.api("order", {key: target.dataset.depthOrder});
    else if (target.hasAttribute("data-depth-simulate")) {
      justSimulated = true;
      try { await ctx.api("simulate"); } finally { justSimulated = false; }
    }
    else if (target.dataset.depthDraft != null) await ctx.api("draft", {index: target.dataset.depthDraft});
    else if (target.hasAttribute("data-depth-refresh-type")) await ctx.api("refresh_type", {type: target.parentElement.querySelector("select").value});
    else if (target.dataset.depthDismantle) await ctx.api("dismantle", {item: target.dataset.depthDismantle});
    else if (target.dataset.depthSellItem) await ctx.api("sell_item", {item: target.dataset.depthSellItem});
    else if (target.dataset.depthMod) await ctx.api("choose_mod", {loc: ctx.selected(), mod: target.dataset.depthMod});
    else if (target.hasAttribute("data-depth-core")) await ctx.api("core", {loc: ctx.selected()});
    else if (target.hasAttribute("data-depth-unequip-extra")) await ctx.api("unequip", {loc: ctx.selected(), slot: "1"});
  }, true);

  function render(context) {
    ctx = context;
    const state = context.state;
    const depth = state?.depth;
    document.body.classList.toggle("depth-edition", Boolean(depth));
    if (!depth) {
      for (const id of ["depth-strip", "depth-draft", "depth-targeted", "depth-bond-rules"]) $(id)?.remove();
      return;
    }
    if (context.reason === "selection") {
      // The boards may have been re-rendered (optimistic action): repaint tile cues only.
      paintTerrain(depth.terrain);
      decorateCells(state);
      renderThreat(depth);
      renderInventory(state, depth);
      renderDetail(state, depth);
      return;
    }
    rememberSimulation(state);
    renderTerrain(depth);
    renderDraft(depth);
    renderShop(state, depth);
    renderInventory(state, depth);
    decorateCells(state);
    renderDetail(state, depth);
    renderBondRules(depth);
    renderThreat(depth);
    const level = $("levelup-button");
    if (level && depth.xp_gold != null) level.title = `升到下一级还需约 ${depth.xp_gold} 金币的经验`;
    const xp = $("xp-text");
    if (xp && depth.xp_gold != null && !xp.textContent.includes("金")) xp.textContent += ` · 约 ${depth.xp_gold} 金升级`;
  }

  window.PlayDepth = {render, renderLedger};
})();
