/* arena_v3 keyword UI (docs/78): keyword chips on shop cards / units, the
 * 流派 (axis) panel and the reaction codex. play.js calls PlayKeywords.render(ctx)
 * after PlayDepth.render. States without state.keywords (v1 / v2) leave the page
 * untouched. Reactions the player triggered are remembered across runs in
 * localStorage (discovery only; no gameplay effect). */
(function () {
  "use strict";
  let ctx = null;
  const STORE = "pt.kw.seenReactions";
  const $ = (id) => document.getElementById(id);
  const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[ch]));
  const setHTML = (el, html) => {
    if (!el || el.__src === html) return;
    el.innerHTML = html;
    el.__src = html;
  };
  function decoration(host, cls, html) {
    if (!host) return;
    const old = host.querySelector(`:scope > .${cls}`);
    if (old && old.__sig === html) return;
    old?.remove();
    if (!html) return;
    host.insertAdjacentHTML("beforeend", html);
    const added = host.querySelector(`:scope > .${cls}`);
    if (added) added.__sig = html;
  }
  function ensure(id, tag, anchor, where, className) {
    let node = $(id);
    if (!node && anchor) {
      node = document.createElement(tag);
      node.id = id;
      node.className = className;
      anchor.insertAdjacentElement(where, node);
    }
    return node;
  }
  const ROLE = {main: "主", sub: "副", pick: "★", sig: "专"};
  const chip = (k, extra = "") => `<span class="kw-chip kw-${esc(k.role || "main")}" style="--kw:${esc(k.color)}" title="${esc((k.option ? k.option + "：" + k.text : k.define) || "")}">${k.role ? `<i>${ROLE[k.role] || ""}</i>` : ""}${esc(k.option || k.name)}${extra}</span>`;

  function seenStore() {
    try { return new Set(JSON.parse(localStorage.getItem(STORE) || "[]")); } catch (_) { return new Set(); }
  }
  function remember(ids) {
    const all = seenStore();
    const before = all.size;
    ids.forEach((id) => all.add(id));
    if (all.size !== before) {
      try { localStorage.setItem(STORE, JSON.stringify([...all].sort())); } catch (_) { /* private mode */ }
    }
    return all;
  }

  // ------------------------------------------------------------ 构筑指引 + 追星 (docs/81)
  const chaseButton = (p) => p?.family_id != null && !p.rare
    ? `<button type="button" class="kw-chase${p.chased ? " on" : ""}" data-kw-chase="${Number(p.family_id)}" ${!ctx.canPrep() ? "disabled" : ""}>${p.chased ? "★ 取消追星" : "☆ 追星"}</button>` : "";

  function renderPlans(state) {
    const data = state.build_plans;
    const box = ensure("kw-plans", "section", $("synergy-list"), "beforebegin", "kw-plans");
    if (!box || !data) return;
    const chase = data.chase.length
      ? `正在追星：${data.chase.map((c) => `<b>${esc(c.name)}</b> <button type="button" class="kw-chase on" data-kw-chase="${Number(c.family)}">取消</button>`).join("　")}`
      : `还没有追星：在棋子或商店卡上点「☆ 追星」，最多 ${Number(data.chase_limit)} 个家族，下次刷新起它们在同费用档出现概率 ×${Number(data.chase_weight)}。`;
    const plan = (p, i) => {
      const cores = p.cores.map((c) => `<span class="kw-core${c.star >= c.need ? " done" : ""}${c.in_shop ? " shop" : ""}">${esc(c.name)} ${"★".repeat(Math.max(0, c.star))}${"☆".repeat(Math.max(0, c.need - c.star))}</span>`).join("");
      const slots = p.slots.map((s) => {
        const cands = s.candidates.map((c) => `<span class="kw-cand${c.owned ? " owned" : ""}${c.in_shop ? " shop" : ""}">${esc(c.name)}<small>${Number(c.cost)}</small></span>`).join("");
        return `<li><b>${esc(s.label)}</b> ${s.filled.length ? esc(s.filled.join("、")) : ""}${s.missing ? `<em>缺 ${Number(s.missing)}</em>` : " ✓"}<div class="kw-cands">${cands}${s.more ? `<small>…另 ${Number(s.more)} 只</small>` : ""}</div></li>`;
      }).join("");
      return `<details class="kw-plan" ${i === 0 ? "open" : ""}><summary><b>${esc(p.name)}</b><span class="kw-shape">${esc(p.shape_name)}</span><span class="kw-bar"><i style="width:${Math.round(p.score * 100)}%"></i></span></summary>
        <p class="kw-note">${esc(p.idea)}（反应：${esc(p.reaction)}）</p><p class="kw-note">${esc(p.shape_brief)}</p>
        <p class="kw-cores"><i>核心</i>${cores}<small>可换：${esc(p.core_alternatives.join("、"))}</small></p><ul class="kw-slots">${slots}</ul></details>`;
    };
    setHTML(box, `<p class="bond-group-title">构筑指引 <small>最接近你手上棋子的 3 个方案；商店里能用的卡带金框</small></p><p class="kw-note">${chase}</p>${data.plans.map(plan).join("")}<p class="kw-note">其他方案：${data.others.map((o) => `${esc(o.name)}（${esc(o.shape_name)}）`).join("、")}</p>`);
  }

  // ------------------------------------------------------------ shop + tiles
  function renderShop(state) {
    document.querySelectorAll("#shop [data-shop]").forEach((card) => {
      const p = state.shop[Number(card.dataset.shop)];
      const info = card.querySelector(".shop-info");
      const fit = (p?.plan_fit || [])[0];
      decoration(info, "kw-fit", fit ? `<div class="kw-fit">✦ ${esc(fit.plan)} · ${esc(fit.slot)}</div>` : "");
      decoration(card.querySelector(".shop-art"), "kw-chased", p?.chased ? '<span class="kw-chased" title="追星中">★</span>' : "");
      const rows = (p?.keywords || []).filter((k) => k.role === "main" || k.role === "sub");
      const sig = (p?.keywords || []).find((k) => k.role === "sig");
      if (!info) return;
      decoration(info, "kw-chips", rows.length ? `<div class="kw-chips">${rows.map((k) => chip(k)).join("")}${sig ? chip(sig) : ""}</div>` : "");
      // Phones: the chip row would lengthen the shop sheet over the bench; show axis dots on the art.
      decoration(card.querySelector(".shop-art"), "kw-dots", rows.length
        ? `<span class="kw-dots" title="${esc(rows.map((k) => `${k.axis_name}·${k.name}`).join(" / "))}">${rows.map((k) => `<i style="--kw:${esc(k.color)}"></i>`).join("")}</span>` : "");
    });
  }

  function decorateTiles() {
    const tiles = [...($("ally-board")?.querySelectorAll("[data-loc]") || []), ...($("bench")?.querySelectorAll("[data-loc]") || [])];
    for (const tile of tiles) {
      const p = ctx.pieceAt(tile.getAttribute("data-loc"));
      const rows = (p?.keywords || []).filter((k) => k.role === "main" || k.role === "sub");
      decoration(tile, "kw-dots", rows.length
        ? `<span class="kw-dots" title="${esc(rows.map((k) => `${k.axis_name}·${k.name}`).join(" / "))}">${rows.map((k) => `<i style="--kw:${esc(k.color)}"></i>`).join("")}</span>` : "");
    }
  }

  // ------------------------------------------------------------ build card (构筑卡, docs/80)
  function buildCard(p) {
    const card = p.build_card;
    if (!card) return "";
    const sig = card.signature;
    const partners = (card.partners || []).map((x) => `<span class="kw-partner">${esc(x.name)}${x.synergy != null ? `<small>+${Math.round(x.synergy * 100)}%</small>` : ""}</span>`).join("");
    const items = (card.items || []).map((x) => `<span class="kw-partner">${esc(x.name)}<small>+${Math.round(x.gain * 100)}%</small></span>`).join("");
    const reactions = (card.reactions || []).map((r) => `<span class="kw-word on">${esc(r.name)}<small>${esc(r.keys.join("+"))}</small></span>`).join("");
    const note = card.source === "lab" ? "搭档与装备来自 20 万场随机对战的胜率统计" : "搭档按词条能组成的反应推荐";
    const sigcard = p.routes ? "" : `<div class="kw-sigcard" style="--kw:var(--kw-sig, #c77dff)"><b>专属 · ${esc(sig.name)}</b><span>${esc(sig.text)}</span></div>`;
    return `${sigcard}
      <details class="kw-build" open><summary>构筑思路 · ${esc(card.idea)}</summary>
      ${partners ? `<p><i>最佳搭档</i>${partners}</p>` : ""}${items ? `<p><i>推荐装备</i>${items}</p>` : ""}
      ${reactions ? `<p><i>可参与反应</i>${reactions}</p>` : ""}<p><i>克制它</i><span>${esc(card.counter)}</span></p>
      <p class="kw-note">${note}</p></details>`;
  }

  function renderShopDetail() {
    const card = document.querySelector("#unit-detail .unit-detail-card.shop-detail");
    const index = ctx.shopSelected?.();
    const p = index != null ? ctx.state.shop?.[index] : null;
    if (!card) return;
    const existing = card.querySelector(".kw-unit");
    if (!p || !p.build_card) { existing?.remove(); return; }
    const base = (p.keywords || []).filter((k) => k.role === "main" || k.role === "sub");
    const html = `<div class="kw-unit-head"><span>词条</span>${base.map((k) => chip(k)).join("")}${chaseButton(p)}</div>${engineTags(p)}${buildCard(p)}`;
    if (existing && existing.__sig === html) return;
    existing?.remove();
    const section = document.createElement("section");
    section.className = "kw-unit";
    section.innerHTML = html;
    section.__sig = html;
    const anchor = card.querySelector(".detail-actions");
    anchor ? anchor.before(section) : card.append(section);
  }

  // ------------------------------------------------------------ unit detail
  function renderDetail() {
    const card = document.querySelector("#unit-detail .unit-detail-card:not(.shop-detail)");
    const p = ctx.selected() ? ctx.pieceAt(ctx.selected()) : null;
    if (!card) return;
    const existing = card.querySelector(".kw-unit");
    if (!p || !(p.keywords || []).length) { existing?.remove(); return; }
    const base = p.keywords.filter((k) => k.role === "main" || k.role === "sub");
    const picks = p.keywords.filter((k) => k.role === "pick");
    const defs = base.map((k) => `<li><b style="color:${esc(k.color)}">${esc(k.axis_name)}·${esc(k.name)}</b> ${esc(k.define)}</li>`).join("");
    const html = `<div class="kw-unit-head"><span>词条</span>${base.map((k) => chip(k)).join("")}${chaseButton(p)}</div>${engineTags(p)}${picks.length ? `<div class="kw-unit-picks">${picks.map((k) => `<div class="kw-pick" style="--kw:${esc(k.color)}"><b>${esc(k.slot_name)} · ${esc(k.option)}</b><span>${esc(k.text)}</span></div>`).join("")}</div>` : `<p class="kw-note">${p.routes ? "升到 2★ 时从 2 条路线中选 1 条（永久），3★ 自动获得这条路线的强化。" : "升到 2★、3★ 时各从 3 个词条中选 1 个（永久）。"}</p>`}<details class="kw-defs"><summary>词条说明</summary><ul>${defs}</ul></details>${buildCard(p)}`;
    if (existing && existing.__sig === html) return;
    existing?.remove();
    const section = document.createElement("section");
    section.className = "kw-unit";
    section.innerHTML = html;
    section.__sig = html;
    const anchor = card.querySelector(".depth-unit") || card.querySelector(".detail-actions");
    anchor ? anchor.before(section) : card.append(section);
  }

  // ------------------------------------------------------------ axes + reactions
  // arena_v4 build engines (docs/84): what the card provides / cashes in.
  function engineTags(p) {
    const e = p.engines;
    if (!e || !(e.provides.length || e.needs.length)) return "";
    const row = (r, kind) => `<div class="kw-engine ${kind}"><b>${kind === "make" ? "提供" : "吃"} · ${esc(r.name)}</b><span>${esc(r.text)}</span></div>`;
    return `<div class="kw-engines">${e.provides.map((r) => row(r, "make")).join("")}${e.needs.map((r) => row(r, "need")).join("")}</div>`;
  }

  function renderAxes(keywords) {
    const list = $("synergy-list");
    const box = ensure("kw-axes", "section", $("depth-bond-rules") || list, "afterend", "kw-axes");
    if (!box) return;
    const seen = remember(keywords.reactions.filter((r) => r.seen).map((r) => r.id));
    const axes = keywords.axes.map((a) => {
      const pips = a.thresholds.map((n, i) => `<span class="kw-pip${a.count >= n ? " on" : ""}" title="${esc(a.effects[i])}">${n}</span>`).join("");
      const active = a.effects.slice(0, a.tier).map((text, i) => `<li>${a.thresholds[i]}：${esc(text)}</li>`).join("");
      const next = a.tier < a.thresholds.length ? `<li class="kw-next">${a.thresholds[a.tier]}：${esc(a.effects[a.tier])}</li>` : "";
      const words = a.keywords.map((k) => `<span class="kw-word${k.on_board ? " on" : ""}">${esc(k.name)}</span>`).join("");
      return `<div class="kw-axis${a.tier ? " active" : ""}${a.count ? "" : " empty"}" style="--kw:${esc(a.color)}"><div class="kw-axis-head"><b>${esc(a.name)}</b><span class="kw-count">${Number(a.count)}</span><span class="kw-pips">${pips}</span></div><div class="kw-words">${words}</div>${a.count ? `<ul class="kw-effects">${active}${next}</ul>` : ""}</div>`;
    }).join("");
    const rank = (r) => r.ready ? 0 : r.keys.some((k) => k.on_board) ? 1 : 2;
    const rows = [...keywords.reactions].sort((a, b) => rank(a) - rank(b));
    const reaction = (r) => {
      const known = seen.has(r.id);
      const state = r.ready ? "可触发" : r.keys.some((k) => k.on_board) ? "差一个" : "";
      return `<div class="kw-reaction${r.ready ? " ready" : ""}${known ? " known" : ""}"><div><b>${known ? esc(r.name) : "？？？"}</b>${state ? `<em>${state}</em>` : ""}${r.seen ? '<em class="kw-run">本局已触发</em>' : ""}</div><span class="kw-keys">${r.keys.map((k) => `<span class="kw-word${k.on_board ? " on" : ""}" style="--kw:${esc(k.color)}">${esc(k.name)}</span>`).join("＋")}</span><small>${known || r.ready ? esc(r.effect) : esc(r.need)}</small></div>`;
    };
    const shown = rows.filter((r) => rank(r) < 2);
    const hidden = rows.filter((r) => rank(r) === 2);
    setHTML(box, `<p class="bond-group-title">流派 · 机制词条</p><p class="kw-note">${esc(keywords.note)}</p><div class="kw-axis-grid">${axes}</div><p class="bond-group-title">反应 <small>已发现 ${seen.size}/${keywords.reactions.length}</small></p><div class="kw-reactions">${shown.map(reaction).join("") || '<p class="kw-note">场上凑齐两个词条即可触发反应；首次触发后在这里点亮。</p>'}</div>${hidden.length ? `<details class="kw-more"><summary>其余 ${hidden.length} 个反应</summary><div class="kw-reactions">${hidden.map(reaction).join("")}</div></details>` : ""}`);
  }

  function relabel(state) {
    // v3 star-up choices are keyword picks: reuse the depth chooser, rename its texts.
    const sel = ctx.selected() ? ctx.pieceAt(ctx.selected()) : null;
    const headText = sel?.routes ? "升星路线" : "升星词条";
    const head = document.querySelector("#unit-detail .depth-unit-head > span");
    if (head && head.textContent !== headText) head.textContent = headText;
    const empty = document.querySelector("#unit-detail .depth-unit-head > em");
    if (empty && /技能强化|强化/.test(empty.textContent)) empty.textContent = "升到 2★ 时可从 3 个词条中选 1 个";
    document.querySelectorAll("#unit-detail .depth-unit > .depth-note").forEach((note) => {
      if (note.textContent.startsWith("选择一项本命技能强化")) note.textContent = sel?.routes ? "选择一条升星路线（永久，3★ 自动强化）：" : "选择一个升星词条（永久）：";
    });
    document.querySelectorAll(".depth-mod-pips").forEach((pip) => {
      pip.title = pip.classList.contains("pending") ? "可选择升星词条" : "已选升星词条";
    });
    const p = ctx.selected() ? ctx.pieceAt(ctx.selected()) : null;
    const options = new Map((p?.mod_options || []).map((m) => [m.id, m]));
    document.querySelectorAll("#unit-detail .depth-mod-option").forEach((button) => {
      const m = options.get(button.dataset.depthMod);
      if (!m || button.querySelector(".kw-slot")) return;
      button.style.setProperty("--kw", m.color || "#999");
      button.classList.add("kw-option");
      button.insertAdjacentHTML("afterbegin", `<span class="kw-slot">${esc(m.slot_name)} · ${esc(m.axis_name)}·${esc(m.keyword_name)}${m.change === "magnitude" ? " · 数值" : ""}</span>`);
    });
  }

  function render(context) {
    ctx = context;
    const state = context.state;
    const keywords = state?.keywords;
    document.body.classList.toggle("keyword-edition", Boolean(keywords));
    if (!keywords) {
      $("kw-axes")?.remove();
      $("kw-plans")?.remove();
      document.querySelectorAll(".kw-chips,.kw-dots,.kw-unit").forEach((node) => node.remove());
      return;
    }
    if (context.reason !== "selection") {
      renderShop(state);
      renderPlans(state);
      renderAxes(keywords);
    }
    decorateTiles();
    renderDetail();
    renderShopDetail();
    relabel(state);
  }

  document.addEventListener("click", async (event) => {
    const target = event.target.closest("[data-kw-chase]");
    if (!target || !ctx || !ctx.canPrep()) return;
    event.preventDefault();
    event.stopPropagation();
    await ctx.api("chase", {family: target.dataset.kwChase});
  }, true);

  window.PlayKeywords = {render, seen: () => [...seenStore()]};
})();
