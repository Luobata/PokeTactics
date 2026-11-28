/* 设计资料库 (/design, docs/75): a small single-page view over /api/design/*.
 * Every list and number shown here comes from the server, which computes it from
 * the live rule modules; this file only lays the data out.
 *   /design             overview (three modules, page index, gap count)
 *   /design/dex         宝可梦图鉴 — filters, 1★→3★ table, skill mods
 *   /design/items       道具合成 + 技能机
 *   /design/climate     天气 / 地形 / 场地
 *   /design/playstyles  羁绊推导流派、双断点、升星经济、共鸣、设计流派
 *   /design/render      渲染与动画索引       /design/interaction  交互设计索引
 *   /design/gaps        缺口清单
 * ?art=off hides every sprite (use it for screenshots that leave the LAN). */
(() => {
  'use strict';
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
  const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const arr = (value) => (Array.isArray(value) ? value : []);
  const pct = (value, digits = 0) => `${(Number(value) * 100).toFixed(digits)}%`;
  const signed = (value) => `${value >= 0 ? '+' : ''}${(value * 100).toFixed(0)}%`;

  const PAGES = {
    overview: {title: '总览', api: 'overview'},
    dex: {title: '宝可梦图鉴', api: 'dex', module: 'strategy'},
    items: {title: '道具 · 技能机', api: 'items', module: 'strategy'},
    climate: {title: '天气 · 地形', api: 'climate', module: 'strategy'},
    playstyles: {title: '玩法组合', api: 'playstyles', module: 'strategy'},
    render: {title: '渲染与动画', api: 'render', module: 'render'},
    interaction: {title: '交互设计', api: 'interaction', module: 'interaction'},
    gaps: {title: '缺口清单', api: 'gaps'},
  };
  const TAB_GROUPS = [
    {label: '', pages: ['overview']},
    {label: '策略玩法', pages: ['dex', 'items', 'climate', 'playstyles']},
    {label: '渲染', pages: ['render']},
    {label: '交互', pages: ['interaction']},
    {label: '', pages: ['gaps']},
  ];
  const cache = {};
  const ui = {dex: {}, items: {}, play: {}};
  let art = new URLSearchParams(location.search).get('art') !== 'off';
  let gapCount = null;

  // ------------------------------------------------------------ helpers
  async function load(name) {
    if (!cache[name]) {
      cache[name] = fetch(`/api/design/${name}`, {headers: {Accept: 'application/json'}})
        .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
        .then((data) => (data && data.ok ? data : Promise.reject(new Error(data?.error || '数据格式错误'))))
        .catch((error) => { delete cache[name]; throw error; });
    }
    return cache[name];
  }
  function pageId() {
    const rest = location.pathname.replace(/^\/design\/?/, '').replace(/\/$/, '');
    return PAGES[rest] ? rest : 'overview';
  }
  function href(page, params) {
    const url = new URL(page === 'overview' ? '/design' : `/design/${page}`, location.origin);
    for (const [key, value] of Object.entries(params || {})) if (value !== '' && value != null) url.searchParams.set(key, value);
    if (!art) url.searchParams.set('art', 'off');
    return url.pathname + url.search;
  }
  function typeChip(name, color) { return `<span class="ds-chip type" style="--c:${esc(color || '#888')}">${esc(name)}</span>`; }
  function sprite(sid, name, color, size = '') {
    if (!art) return `<span class="ds-sprite ph ${size}" style="--c:${esc(color || '#7c8b74')}" aria-hidden="true">${esc(String(name || '?').slice(0, 1))}</span>`;
    return `<span class="ds-sprite ${size}"><img src="/pmd/thumb/${encodeURIComponent(sid)}.png" alt="" loading="lazy" width="60" height="60"></span>`;
  }
  function icon(key, size = 28) { return window.ItemIcons ? window.ItemIcons.html(key, {size}) : ''; }
  function badge(kind) {
    const map = {rule: ['rule', '规则数据'], derived: ['derived', '数据推导'], design: ['design', '设计预期']};
    const [cls, label] = map[kind];
    return `<span class="ds-badge ${cls}">${label}</span>`;
  }
  function source(text) { return `<p class="ds-source"><strong>数据来源</strong>${esc(text)}</p>`; }
  function legend() {
    return `<div class="ds-legend">${badge('rule')}<span>直接读取规则表</span>${badge('derived')}<span>由规则数据计算得出</span>${badge('design')}<span>规则里的设计文案（策划预期，未经平衡验证）</span></div>`;
  }
  function chips(items, cls = '') { return `<div class="ds-chips">${items.map((t) => `<span class="ds-chip ${cls}">${esc(t)}</span>`).join('')}</div>`; }

  // ------------------------------------------------------------- shell
  function renderTabs() {
    const current = pageId();
    $('#ds-tabs').innerHTML = TAB_GROUPS.map((group) => `<div class="ds-tab-group">${group.label ? `<span class="ds-tab-label">${esc(group.label)}</span>` : ''}${group.pages.map((id) => `<a class="ds-tab" data-nav href="${esc(href(id))}"${id === current ? ' aria-current="page"' : ''}>${esc(PAGES[id].title)}${id === 'gaps' && gapCount != null ? `<span class="ds-count">${gapCount}</span>` : ''}</a>`).join('')}</div>`).join('');
    const active = $('.ds-tab[aria-current="page"]');
    if (active && active.scrollIntoView) active.scrollIntoView({block: 'nearest', inline: 'nearest'});
  }
  let rendered = null;  // page + query (without the sheet's id) currently on screen
  const viewKey = () => { const u = new URL(location.href); u.searchParams.delete('id'); return u.pathname + u.search; };
  async function route() {
    const id = pageId();
    const page = PAGES[id];
    if (rendered === viewKey() && $('#ds-view').dataset.ready === '1') {
      // Only the detail sheet changed (open / back): keep filters and scroll.
      return load(page.api).then(syncSheet).catch(() => {});
    }
    document.title = `PokeTactics · ${id === 'overview' ? '设计资料库' : page.title + ' · 设计资料库'}`;
    renderTabs();
    const view = $('#ds-view');
    view.dataset.page = id;
    view.dataset.ready = '';
    rendered = null;
    view.innerHTML = '<div class="ds-loading" role="status"><span class="ds-ball" aria-hidden="true"></span>正在整理资料…</div>';
    try {
      const data = await load(page.api);
      if (pageId() !== id) return;
      view.innerHTML = RENDER[id](data);
      bind[id]?.(data);
      view.dataset.ready = '1';
      rendered = viewKey();
      syncSheet(data);
    } catch (error) {
      view.innerHTML = `<p class="ds-error" role="alert">资料加载失败：${esc(error.message)}。<a href="${esc(location.pathname + location.search)}">重试</a></p>`;
    }
  }
  function navigate(url, replace = false) {
    history[replace ? 'replaceState' : 'pushState']({ds: true}, '', url);
    route();
    if (!replace) window.scrollTo({top: 0});
  }

  // ----------------------------------------------------------- sheet
  const sheet = () => $('#ds-sheet');
  function openSheet(html, key) {
    $('#ds-sheet-body').innerHTML = html;
    sheet().hidden = false;
    document.body.classList.add('ds-sheet-open');
    $('#ds-sheet-body').scrollTop = 0;
    const url = new URL(location.href);
    if (url.searchParams.get('id') !== key) {
      url.searchParams.set('id', key);
      history.pushState({ds: true, sheet: true}, '', url.pathname + url.search);
    }
    $('.ds-close', sheet()).focus({preventScroll: true});
  }
  function hideSheet() {
    sheet().hidden = true;
    document.body.classList.remove('ds-sheet-open');
  }
  function closeSheet() {
    if (sheet().hidden) return false;
    if (history.state && history.state.sheet) { history.back(); return true; }
    hideSheet();
    const url = new URL(location.href);
    url.searchParams.delete('id');
    history.replaceState({ds: true}, '', url.pathname + url.search);
    return true;
  }
  function syncSheet(data) {
    const key = new URLSearchParams(location.search).get('id');
    const id = pageId();
    if (!key || !DETAIL[id]) return hideSheet();
    const html = DETAIL[id](data, key);
    if (!html) return hideSheet();
    $('#ds-sheet-body').innerHTML = html;
    sheet().hidden = false;
    document.body.classList.add('ds-sheet-open');
  }

  // ========================================================== overview
  const RENDER = {};
  const bind = {};
  const DETAIL = {};

  RENDER.overview = (data) => {
    const byModule = (module) => arr(data.pages).filter((p) => p.module === module);
    return `<h2 class="ds-page-title">按模块分块看设计</h2>
      <p class="ds-page-sub">规则 ${esc(data.ruleset)} · 卡池 ${esc(data.pool)}。策略玩法四页是本次重点；渲染与动画、交互设计先给入口和现有内容索引。所有页面在手机（含安卓壳 App）上同样可用。</p>
      ${arr(data.modules).map((m) => `<section class="ds-module"><div class="ds-module-head"><h2>${esc(m.title)}</h2><span class="ds-muted">${esc(m.detail)}</span></div>
        <div class="ds-grid">${byModule(m.id).map((p) => `<a class="ds-card ds-page-card" data-nav href="${esc(href(p.id))}"><h3>${esc(p.title)}<span class="ds-arrow" aria-hidden="true">→</span></h3><p class="ds-note">${esc(p.count)}</p><p>${esc(p.detail)}</p></a>`).join('')}</div></section>`).join('')}
      <section class="ds-module"><div class="ds-module-head"><h2>缺口清单</h2><span class="ds-muted">数据里缺的字段、页面靠推导补上的地方</span></div>
        <a class="ds-card ds-page-card" data-nav href="${esc(href('gaps'))}"><h3>查看缺口清单<span class="ds-arrow">→</span></h3><p id="ds-gap-summary">正在统计…</p></a></section>
      <section class="ds-section"><h2>策略玩法相关设计文档</h2><p class="ds-sub">原文在统一导航里阅读（/reference）。</p>
        <div class="ds-grid">${arr(data.strategy_docs).map((d) => `<a class="ds-card" href="${esc(d.href)}"><p class="ds-note">docs/${esc(d.number)}</p><h3>${esc(d.title)}</h3></a>`).join('')}</div></section>`;
  };
  bind.overview = () => {
    load('gaps').then((g) => {
      const box = $('#ds-gap-summary');
      if (box) box.textContent = `${g.gaps.length} 条：` + [...new Set(g.gaps.map((row) => row.area))].join('、');
    }).catch(() => {});
  };

  // =============================================================== dex
  function dexFilters(data) {
    const f = ui.dex;
    const q = (f.q || '').trim();
    return arr(data.families).filter((fam) => {
      if (f.cost && String(fam.cost) !== String(f.cost)) return false;
      if (f.type && !fam.type_keys.includes(f.type)) return false;
      if (f.bond && !fam.bonds.includes(f.bond)) return false;
      if (f.role && !fam.branches.some((b) => b.stages.some((s) => s.role_key === f.role))) return false;
      if (f.gen && String(fam.generation) !== String(f.gen)) return false;
      if (f.rare === '1' && !fam.rare) return false;
      if (q) {
        const hay = [fam.name, ...fam.branches.flatMap((b) => b.stages.flatMap((s) => [s.name, s.skill.name, s.trait?.name || '']))].join(' ');
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }
  function dexCard(fam, data) {
    const final = fam.branches[0].stages.at(-1);
    const colors = data.type_colors || {};
    const dir = fam.branches[0].direction;
    return `<button type="button" class="ds-card ds-mon" data-open="${fam.id}">${sprite(final.sid, final.name, final.colors[0])}
      <span><span class="ds-mon-name"><h3>${esc(fam.name)}</h3><small>#${String(fam.id).padStart(3, '0')}</small></span>
      <span class="ds-chips"><span class="ds-chip cost">${fam.cost} 费</span>${fam.type_keys.map((t) => typeChip(data.filters.types.find((x) => x.id === t)?.name || t, colors[t])).join('')}<span class="ds-chip">${esc(fam.role_name)}</span>${fam.rare ? '<span class="ds-chip warn">稀有 · 限一</span>' : ''}${fam.branches.length > 1 ? `<span class="ds-chip">${fam.branches.length} 条分支</span>` : ''}</span>
      <p class="ds-path">${fam.branches.map((b) => esc(b.path_names.join(' → '))).join('<br>')}</p>
      ${dir ? `<p class="ds-dir">升星偏向：${dir.top.map((t) => `${esc(t.label)} ×${t.ratio}`).join(' · ')}${dir.changes.length ? ' · ' + esc(dir.changes[0]) : ''}</p>` : '<p class="ds-dir">稀有家族不升星</p>'}</span></button>`;
  }
  RENDER.dex = (data) => {
    const params = new URLSearchParams(location.search);
    for (const key of ['q', 'type', 'bond', 'cost', 'role', 'gen', 'rare']) ui.dex[key] = params.get(key) || '';
    const r = data.rules;
    const opt = (rows, value, all) => `<option value="">${all}</option>` + rows.map((row) => `<option value="${esc(row.id)}"${String(row.id) === String(value) ? ' selected' : ''}>${esc(row.name)}</option>`).join('');
    const stars = r.star_mult.map((m, i) => `${i + 1}★ ×${m}（${r.copies[i]} 张）`).join(' · ');
    const tiers = Object.entries(r.tier_scale).map(([c, v]) => `${c} 费 ×${v}`).join(' · ');
    return `<h2 class="ds-page-title">宝可梦图鉴</h2>
      <p class="ds-page-sub">${data.counts.families} 个家族、${data.counts.forms} 个可上场形态（${data.counts.rare} 个稀有家族限一）。点卡片看 1★→2★→3★ 的面板、本命和技能强化变化。</p>
      ${legend()}
      <div class="ds-card"><h3>升星规则 ${badge('rule')}</h3><dl class="ds-kv"><dt>星级倍率</dt><dd>${esc(stars)}</dd><dt>费用档缩放</dt><dd>${esc(tiers)}</dd>
        <dt>技能强化</dt><dd>升 2★、3★ 时按定位二选一，永久生效（未选按第一项）</dd><dt>技能机</dt><dd>${esc(r.technique_uses)}</dd><dt>稀有</dt><dd>${esc(r.rare_rule)}</dd></dl></div>
      <div class="ds-toolbar" role="search" aria-label="筛选宝可梦">
        <input type="search" id="dex-q" placeholder="搜索名字 / 本命 / 特性" value="${esc(ui.dex.q)}" aria-label="搜索">
        <select id="dex-type" aria-label="属性">${opt(data.filters.types, ui.dex.type, '全部属性')}</select>
        <select id="dex-bond" aria-label="羁绊">${opt(data.filters.bonds.map((b) => ({id: b.id, name: b.name + (b.category === 'element' ? '' : ' · 战术')})), ui.dex.bond, '全部羁绊')}</select>
        <select id="dex-role" aria-label="定位">${opt(data.filters.roles, ui.dex.role, '全部定位')}</select>
        <select id="dex-gen" aria-label="世代">${opt(data.filters.generations.map((g) => ({id: g, name: `第 ${g} 世代`})), ui.dex.gen, '全部世代')}</select>
        <span class="ds-seg" role="group" aria-label="费用">${['', ...data.filters.costs].map((c) => `<button type="button" data-cost="${c}" aria-pressed="${String(ui.dex.cost) === String(c)}">${c ? c + ' 费' : '全部'}</button>`).join('')}</span>
        <span class="ds-seg"><button type="button" id="dex-rare" aria-pressed="${ui.dex.rare === '1'}">只看稀有</button></span>
        <span class="ds-result-count" id="dex-count"></span>
      </div>
      <div class="ds-grid" id="dex-grid"></div>
      ${source(data.source)}`;
  };
  function dexRefresh(data, push = true) {
    const rows = dexFilters(data);
    $('#dex-grid').innerHTML = rows.map((fam) => dexCard(fam, data)).join('') || '<p class="ds-muted">没有符合条件的家族。</p>';
    $('#dex-count').textContent = `显示 ${rows.length} / ${data.families.length} 个家族`;
    if (push) {
      const url = href('dex', ui.dex);
      history.replaceState({...(history.state || {}), sheet: false}, '', url);
      rendered = viewKey();
    }
  }
  bind.dex = (data) => {
    dexRefresh(data, false);
    const set = (key, value) => { ui.dex[key] = value; dexRefresh(data); };
    $('#dex-q').addEventListener('input', (e) => set('q', e.target.value));
    for (const [id, key] of [['dex-type', 'type'], ['dex-bond', 'bond'], ['dex-role', 'role'], ['dex-gen', 'gen']]) {
      $('#' + id).addEventListener('change', (e) => set(key, e.target.value));
    }
    $$('[data-cost]').forEach((b) => b.addEventListener('click', () => {
      $$('[data-cost]').forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
      set('cost', b.dataset.cost);
    }));
    $('#dex-rare').addEventListener('click', (e) => {
      const on = e.currentTarget.getAttribute('aria-pressed') !== 'true';
      e.currentTarget.setAttribute('aria-pressed', String(on));
      set('rare', on ? '1' : '');
    });
  };
  function statCell(stage, key) {
    const value = stage.stats[key];
    const delta = stage.deltas?.[key];
    const good = key === 'attack_interval' ? delta < 0 : delta > 0;
    const shown = key === 'attack_interval' ? `${value}s` : value;
    return `<td class="num">${esc(shown)}${delta != null ? `<span class="ds-delta${good ? '' : ' neg'}">${signed(delta)}</span>` : ''}</td>`;
  }
  DETAIL.dex = (data, key) => {
    const [famId, branchId] = String(key).split(':');
    const fam = arr(data.families).find((f) => String(f.id) === famId);
    if (!fam) return '';
    const branch = fam.branches.find((b) => String(b.id) === branchId) || fam.branches[0];
    const st = branch.stages;
    const colors = data.type_colors || {};
    const names = data.technique_names || {};
    const bondNames = data.bond_names || {};
    const rows = [['max_hp', '生命'], ['atk', '攻击'], ['sp_atk', '特攻'], ['defense', '防御'], ['sp_defense', '特防'], ['attack_interval', '攻击间隔']];
    const dir = branch.direction;
    return `<div class="ds-mon" style="grid-template-columns:auto 1fr">${sprite(st.at(-1).sid, st.at(-1).name, st.at(-1).colors[0])}<div>
      <h2 id="ds-sheet-title">${esc(fam.name)} 家族</h2>
      <div class="ds-chips"><span class="ds-chip cost">${fam.cost} 费 · 池 ${fam.stock} 张</span>${fam.type_keys.map((t) => typeChip(data.filters.types.find((x) => x.id === t)?.name || t, colors[t])).join('')}<span class="ds-chip">第 ${fam.generation} 世代</span>${fam.rare ? '<span class="ds-chip warn">稀有 · 限一，不升星</span>' : ''}</div></div></div>
      ${fam.branches.length > 1 ? `<div class="ds-branch-tabs ds-seg" role="group" aria-label="进化分支">${fam.branches.map((b) => `<button type="button" data-branch="${fam.id}:${b.id}" aria-pressed="${b === branch}">${esc(b.name)}</button>`).join('')}</div>` : ''}
      <p class="ds-note">路线：${esc(branch.path_names.join(' → '))}${branch.repeats_last_form ? '（不足三段，3★ 沿用上一形态）' : ''}</p>
      <h3>升星面板 ${badge('rule')}</h3>
      <p class="ds-note">部署面板：已含星级倍率与定位修正，不含装备、羁绊、海克斯。括号内为相对上一星的变化。</p>
      <div class="ds-table-wrap"><table class="ds-table"><thead><tr><th scope="col"></th>${st.map((s) => `<th scope="col">${s.step}★ ${esc(s.name)}</th>`).join('')}</tr></thead><tbody>
        <tr><th scope="row">需要张数</th>${st.map((s) => `<td class="num">${s.copies} 张 · ${s.copies * fam.cost} 金</td>`).join('')}</tr>
        <tr><th scope="row">倍率</th>${st.map((s) => `<td class="num">×${(s.star_mult * s.tier_scale).toFixed(2)}</td>`).join('')}</tr>
        <tr><th scope="row">属性</th>${st.map((s) => `<td>${s.types.map((t, i) => typeChip(t, s.colors[i])).join(' ')}</td>`).join('')}</tr>
        <tr><th scope="row">定位</th>${st.map((s) => `<td>${esc(s.role_name)} · ${esc(s.attack_style)} ${s.range} 格</td>`).join('')}</tr>
        ${rows.map(([k, label]) => `<tr><th scope="row">${label}</th>${st.map((s) => statCell(s, k)).join('')}</tr>`).join('')}
        <tr><th scope="row">本命</th>${st.map((s) => `<td>${esc(s.skill.name)}<span class="ds-delta" style="color:inherit">${esc(s.skill.type)}${s.skill.power ? ` · 威力 ${s.skill.power}` : ''}</span></td>`).join('')}</tr>
        <tr><th scope="row">技能强化</th>${st.map((s) => `<td>${s.mods.length ? s.mods.map((m) => esc(m.name)).join(' / ') : '—'}</td>`).join('')}</tr>
        <tr><th scope="row">技能机次数</th>${st.map((s) => `<td class="num">${s.step} 次</td>`).join('')}</tr>
      </tbody></table></div>
      ${dir ? `<h3>升星加成方向 ${badge('derived')}</h3><p>1★→${st.length}★ 增长最快：${dir.top.map((t) => `<strong>${esc(t.label)} ×${t.ratio}</strong>`).join('、')}${dir.changes.length ? '；' + dir.changes.map(esc).join('；') : ''}。</p>
        <p class="ds-note">规则里没有方向字段，按部署面板增长比计算（攻速按攻击间隔的倒数）。</p>` : ''}
      <h3>本命技能 ${badge('rule')}</h3>${st.map((s) => `<p><strong>${s.step}★ ${esc(s.skill.name)}</strong>${s.skill.borrowed_from ? '（借用终形本命 75% 威力）' : ''}${s.skill.generic ? ' <span class="ds-chip warn">通用打击</span>' : ''}：${esc(s.skill.description)}</p>`).join('')}
      ${st.some((s) => s.mods.length) ? `<h3>技能强化（二选一） ${badge('rule')}</h3>${st.filter((s) => s.mods.length).map((s) => `<p><strong>${s.step}★</strong> ${s.mods.map((m) => `${esc(m.name)}：${esc(m.description)}`).join('<br>或 ')}</p>`).join('')}` : ''}
      <h3>特性 ${badge('rule')}</h3>${(() => { const seen = new Set(); return st.filter((s) => s.trait && !seen.has(s.trait.name) && seen.add(s.trait.name)).map((s) => `<p><strong>${esc(s.trait.name)}</strong>（${esc(s.trait.trigger || '自动触发')}）：${esc(s.trait.description)}</p>`).join('') || '<p class="ds-muted">未配置特性。</p>'; })()}
      ${st.some((s) => s.trait_options.length > 1) ? `<p class="ds-note">可选特性：${esc([...new Set(st.flatMap((s) => s.trait_options))].join(' / '))}（准备期免费切换）</p>` : ''}
      <h3>羁绊 ${badge('rule')}</h3>${chips([...new Set(st.flatMap((s) => s.bonds))].map((b) => bondNames[b] || b))}
      <h3>可学技能机 ${badge('rule')}</h3>${chips([...new Set(st.flatMap((s) => s.learnable))].map((t) => names[t] || t)) || '<p class="ds-muted">没有可学的技能机。</p>'}
      <p class="ds-note"><a href="${esc('/animation-lab?' + new URLSearchParams({mode: 'arena', species: st.at(-1).sid}))}">在动作实验室预览 ${esc(st.at(-1).name)} →</a></p>`;
  };
  document.addEventListener('click', (e) => {
    const b = e.target.closest('[data-branch]');
    if (!b || pageId() !== 'dex') return;
    load('dex').then((data) => { $('#ds-sheet-body').innerHTML = DETAIL.dex(data, b.dataset.branch); });
    const url = new URL(location.href);
    url.searchParams.set('id', b.dataset.branch);
    history.replaceState(history.state, '', url.pathname + url.search);
  });

  // ============================================================= items
  function compName(data, key) { return data.components.find((c) => c.key === key)?.name || key; }
  function itemCard(row) {
    return `<button type="button" class="ds-card ds-item" data-open="${esc(row.key)}">${icon(row.key, 40)}<span>
      <span class="ds-item-name"><h3>${esc(row.name)}</h3>${row.archetype ? `<span class="ds-chip">${esc(row.archetype)}</span>` : ''}${row.awaken ? '<span class="ds-chip ok">可觉醒</span>' : ''}${row.mechanic ? '<span class="ds-chip">机制</span>' : ''}</span>
      <span class="ds-formula">${row.recipe ? row.recipe.map((c) => icon(c, 20)).join('<span class="op">+</span>') : ''}<span class="ds-muted">${esc(arr(row.recipe_names).join(' + '))}</span></span>
      <p>${esc(row.playstyle || row.description)}</p>${row.tags?.length ? chips(row.tags) : ''}</span></button>`;
  }
  RENDER.items = (data) => {
    const comps = data.components;
    const byPair = {};
    for (const row of data.items) { byPair[row.recipe.join('+')] = row; byPair[[...row.recipe].reverse().join('+')] = row; }
    const matrix = `<div class="ds-table-wrap" style="border:0;background:none"><table class="ds-matrix" aria-label="组件合成表"><thead><tr><th></th>${comps.map((c) => `<th scope="col" title="${esc(c.name)}">${icon(c.key, 26)}</th>`).join('')}</tr></thead><tbody>
      ${comps.map((a) => `<tr><th scope="row" title="${esc(a.name)}">${icon(a.key, 26)}</th>${comps.map((b) => { const row = byPair[`${a.key}+${b.key}`]; return row ? `<td><button type="button" data-open="${esc(row.key)}" data-pair="${esc(a.key)} ${esc(b.key)}" title="${esc(a.name)} + ${esc(b.name)} → ${esc(row.name)}" aria-label="${esc(a.name)} + ${esc(b.name)} → ${esc(row.name)}">${icon(row.key, 28)}</button></td>` : '<td class="empty"></td>'; }).join('')}</tr>`).join('')}
    </tbody></table></div>`;
    const tags = [...new Set(data.items.flatMap((r) => r.tags))];
    const archetypes = [...new Set(data.items.map((r) => r.archetype).filter(Boolean))];
    return `<h2 class="ds-page-title">道具组合 · 技能机组合</h2>
      <p class="ds-page-sub">${comps.length} 种组件两两合成 ${data.items.length} 件成品，另有 ${data.treasures.length} 件宝物；第 ${data.awaken_round} 轮起可觉醒（每局最多 ${data.awaken_limit} 件）。合成树与 /play 背包里的合成树是同一份数据（docs/71）。</p>
      ${legend()}
      <section class="ds-section"><h2>组件 ${badge('rule')}</h2><div class="ds-grid">${comps.map((c) => `<div class="ds-card ds-item">${icon(c.key, 40)}<span><h3>${esc(c.name)}</h3><p>${esc(c.stats || '—')}</p><p class="ds-note">可合成 ${data.items.filter((r) => r.recipe.includes(c.key)).length} 件</p></span></div>`).join('')}</div>
        <p class="ds-note">${esc(data.rules.component_stats)}。</p></section>
      <section class="ds-section"><h2>合成表 ${badge('rule')}</h2><p class="ds-sub">行 × 列 = 两个组件合成的成品；点格子看效果。</p>${matrix}</section>
      <section class="ds-section"><h2>合成树 · 成品 ${badge('rule')}</h2>
        <div class="ds-toolbar"><span class="ds-seg ds-comp-filter" role="group" aria-label="按组件筛选"><button type="button" data-comp="" aria-pressed="true">全部组件</button>${comps.map((c) => `<button type="button" data-comp="${esc(c.key)}" aria-pressed="false">${icon(c.key, 18)}${esc(c.name)}</button>`).join('')}</span>
          <select id="item-tag" aria-label="共鸣标签"><option value="">全部共鸣标签</option>${tags.map((t) => `<option>${esc(t)}</option>`).join('')}</select>
          <select id="item-arch" aria-label="定位"><option value="">全部定位</option>${archetypes.map((t) => `<option>${esc(t)}</option>`).join('')}</select>
          <span class="ds-result-count" id="item-count"></span></div>
        <div class="ds-grid wide" id="item-grid"></div></section>
      <section class="ds-section"><h2>宝物 ${badge('rule')}</h2><p class="ds-sub">不可合成，来源：${esc(data.treasure_source)}。</p><div class="ds-grid wide">${data.treasures.map((t) => `<div class="ds-card ds-item">${icon(t.key, 40)}<span><h3>${esc(t.name)}</h3><p>${esc(t.description)}</p>${t.tags?.length ? chips(t.tags) : ''}</span></div>`).join('')}</div></section>
      <section class="ds-section"><h2>装备共鸣 ${badge('rule')}</h2><p class="ds-sub">同标签装备在场达到 ${esc(arr(data.resonances[0]?.tiers).map((t) => t.count).join(' / '))} 件时全队生效。</p><div class="ds-grid wide">${data.resonances.map((r) => `<div class="ds-card"><h3>${esc(r.name)}</h3>${r.tiers.map((t) => `<p><strong>${t.count} 件：</strong>${esc(t.effect)}</p>`).join('')}${chips(r.items.map((i) => i.name))}</div>`).join('')}</div></section>
      <section class="ds-section"><h2>双持组合 ${badge('rule')}</h2><p class="ds-sub">同一只宝可梦同时携带两件指定装备（核心第二装备位或「双持专精」）时额外生效。</p><div class="ds-grid wide">${data.duos.map((d) => `<div class="ds-card"><h3>${esc(d.name)}</h3><div class="ds-formula">${d.items.map((i) => `${icon(i.key, 24)}${esc(i.name)}`).join('<span class="op">+</span>')}</div><p>${esc(d.effect)}</p></div>`).join('')}</div></section>
      <section class="ds-section"><h2>装备规则 ${badge('rule')}</h2><div class="ds-card"><dl class="ds-kv"><dt>装备位</dt><dd>${esc(data.rules.slots)}</dd><dt>卸下 / 拆解</dt><dd>${esc(data.rules.unequip)}</dd><dt>幸运蛋</dt><dd>全场同时最多 ${data.rules.lucky_egg_cap} 件</dd><dt>arena_v2 停用</dt><dd>${esc(data.retired.map((r) => r.name).join('、'))}（旧存档仍可读，不再合成或掉落）</dd></dl></div></section>
      <section class="ds-section" id="techniques"><h2>技能机（TM） ${badge('rule')}</h2><p class="ds-sub">${data.techniques.length} 台。${esc(data.rules.technique_cost)}；${esc(data.rules.technique_uses)}。</p>
        <div class="ds-toolbar"><input type="search" id="tm-who" placeholder="输入宝可梦名字，看它能学哪些" aria-label="按宝可梦筛选技能机"><span class="ds-result-count" id="tm-count"></span></div>
        <div class="ds-grid wide" id="tm-grid"></div></section>
      ${source(data.source)}`;
  };
  function tmCard(t) {
    return `<div class="ds-card" data-tm="${esc(t.id)}"><h3>${esc(t.name)} <span class="ds-chip">${esc(t.category || '')}</span></h3>
      <p class="ds-note">${esc(t.compatibility)} · 当前卡池 ${t.learner_count} 个形态可学</p>
      <p>${esc(t.advice || t.description)}</p>
      ${t.combos.length ? `<p class="ds-note"><strong>组合效果</strong> ${badge('derived')}</p><ul class="ds-list">${t.combos.map((c) => `<li><strong>${esc(c.kind)} · ${esc(c.name)}</strong>：${esc(c.text)}</li>`).join('')}</ul>` : ''}
      <details class="ds-more"><summary>规则全文与代价</summary><p>${esc(t.description)}</p>${t.tradeoff ? `<p class="ds-note">代价：${esc(t.tradeoff)}</p>` : ''}</details>
      <details class="ds-more"><summary>可以装给谁（${t.learner_count}）</summary>${chips(t.learners.map((l) => `${l.name} · ${l.cost}费`))}</details></div>`;
  }
  bind.items = (data) => {
    const f = ui.items;
    f.comp = ''; f.tag = ''; f.arch = '';
    const refresh = () => {
      const rows = data.items.filter((r) => (!f.comp || r.recipe.includes(f.comp)) && (!f.tag || r.tags.includes(f.tag)) && (!f.arch || r.archetype === f.arch));
      $('#item-grid').innerHTML = rows.map(itemCard).join('') || '<p class="ds-muted">没有符合条件的成品。</p>';
      $('#item-count').textContent = `显示 ${rows.length} / ${data.items.length} 件`;
      $$('.ds-matrix button').forEach((b) => b.classList.toggle('hot', Boolean(f.comp) && b.dataset.pair.split(' ').includes(f.comp)));
    };
    refresh();
    $$('[data-comp]').forEach((b) => b.addEventListener('click', () => {
      $$('[data-comp]').forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
      f.comp = b.dataset.comp; refresh();
    }));
    $('#item-tag').addEventListener('change', (e) => { f.tag = e.target.value; refresh(); });
    $('#item-arch').addEventListener('change', (e) => { f.arch = e.target.value; refresh(); });
    const tm = () => {
      const who = $('#tm-who').value.trim();
      const rows = data.techniques.filter((t) => !who || t.learners.some((l) => l.name.includes(who)));
      $('#tm-grid').innerHTML = rows.map(tmCard).join('') || '<p class="ds-muted">没有能学的技能机。</p>';
      $('#tm-count').textContent = who ? `${rows.length} 台可学` : `${rows.length} 台`;
    };
    $('#tm-who').addEventListener('input', tm);
    tm();
  };
  DETAIL.items = (data, key) => {
    const row = data.items.find((r) => r.key === key);
    if (!row) return '';
    const duos = arr(row.duos).map((d) => ({...d, info: data.duos.find((x) => x.items.some((i) => i.key === d.partner) && x.items.some((i) => i.key === row.key))}));
    return `<div class="ds-item" style="grid-template-columns:auto 1fr">${icon(row.key, 56)}<div><h2 id="ds-sheet-title">${esc(row.name)}</h2>${chips([row.archetype, ...row.tags].filter(Boolean))}</div></div>
      <h3>合成 ${badge('rule')}</h3><div class="ds-formula">${row.recipe.map((c) => `${icon(c, 26)}${esc(compName(data, c))}`).join('<span class="op">+</span>')}<span class="op">→</span>${icon(row.key, 26)}${esc(row.name)}${row.awaken ? `<span class="op">+</span>${row.awaken.components.map((c) => icon(c, 22)).join('')}<span class="op">→</span>${icon(row.awaken.key, 26)}${esc(row.awaken.name)}` : ''}</div>
      <h3>效果 ${badge('rule')}</h3><p>${esc(row.description)}</p>${row.stats ? `<p class="ds-note">组件基础属性：${esc(row.stats)}</p>` : ''}
      ${row.awaken ? `<h3>觉醒 ${badge('rule')}</h3><p>${esc(row.awaken.clause)}</p><p class="ds-note">第 ${data.awaken_round} 轮起，再花 ${row.awaken.components.map((c) => compName(data, c)).join(' + ')} 觉醒；每局最多 ${data.awaken_limit} 件。</p>` : ''}
      ${row.playstyle ? `<h3>定位 ${badge('design')}</h3><p>${esc(row.archetype)}：${esc(row.playstyle)}</p>` : ''}
      ${row.links.length ? `<h3>配装联动 ${badge('design')}</h3><ul class="ds-list">${row.links.map((t) => `<li>${esc(t)}</li>`).join('')}</ul><p class="ds-note">来自配装顾问的联动条件（arena_mech_items.GUIDE），/play 里满足条件时会提示。</p>` : ''}
      ${duos.length ? `<h3>双持 ${badge('rule')}</h3>${duos.map((d) => `<p><strong>${esc(d.name)}</strong>（+ ${esc(d.info?.items.find((i) => i.key === d.partner)?.name || d.partner)}）：${esc(d.info?.effect || '')}</p>`).join('')}` : ''}
      ${row.tags.length ? `<h3>共鸣 ${badge('rule')}</h3>${row.tags.map((t) => { const r = data.resonances.find((x) => x.tag_name === t); return r ? `<p><strong>${esc(r.name)}</strong>：${r.tiers.map((x) => `${x.count} 件 ${esc(x.effect)}`).join('；')}</p>` : ''; }).join('')}` : ''}`;
  };

  // =========================================================== climate
  RENDER.climate = (data) => {
    const s = data.schedule;
    const weathers = data.climates.filter((c) => c.id !== 'calm');
    const board = (cells) => {
      const on = new Set(cells.map(([r, c]) => `${r},${c}`));
      return `<div class="ds-board" aria-hidden="true">${[0, 1, 2].map((r) => [0, 1, 2, 3, 4, 5].map((c) => `<span class="${on.has(`${r},${c}`) ? 'on' : ''}"></span>`).join('')).join('')}</div><div class="ds-board-label"><span>↑ 前排（朝敌方）</span><span>后排</span></div>`;
    };
    return `<h2 class="ds-page-title">局内天气、地形与场地机制</h2>
      <p class="ds-page-sub">arena_v2 每轮都有天气预报，阶段地形按轮次轮换；岩钉等场地由技能在战斗中铺设。双方共享同一天气。</p>
      ${legend()}
      <section class="ds-section"><h2>天气怎么来 ${badge('rule')}</h2><div class="ds-card"><dl class="ds-kv">
        <dt>触发</dt><dd>${esc(s.rule)}</dd>
        <dt>前几轮</dt><dd>第 1–${s.calm_rounds} 轮平静</dd>
        <dt>转天气</dt><dd>部分回合在第 ${s.shift_at} 秒转为另一种天气 · 实测第 ${s.first_shift_round} 轮起 ${pct(s.shift_rate_after_6)} 的回合会转 ${badge('derived')}</dd>
        <dt>祈天</dt><dd>${s.swap_cost} 金，每轮一次，只改自己这一场</dd>
        <dt>技能机覆盖</dt><dd>${esc(weathers.flatMap((c) => c.techniques.map((t) => t.name)).join(' / '))}在战斗中临时覆盖 ${s.window_seconds} 秒（${esc(weathers.flatMap((c) => c.items.map((t) => t.name)).join(' / '))}可延长），结束后回到本轮天气</dd>
        ${data.goggles ? `<dt>${esc(data.goggles.name)}</dt><dd>${esc(data.goggles.description)}</dd>` : ''}
      </dl><p class="ds-note">出现频率按 ${esc(s.sample)} 的预报统计（预报只由种子决定）。</p></div></section>
      <section class="ds-section"><h2>${weathers.length} 种天气 ${badge('rule')}</h2><p class="ds-sub">属性加成按攻击方宝可梦的属性计算（普攻也吃）。受益者数量按当前卡池的可上场形态统计 ${badge('derived')}。</p>
        <div class="ds-grid wide">${weathers.map((c) => `<button type="button" class="ds-card" data-open="${esc(c.id)}"><span class="ds-climate-glyph" aria-hidden="true">${esc(c.glyph)}</span><h3>${esc(c.name)}</h3>
          <div class="ds-chips">${c.boost.map((t) => `<span class="ds-chip ok">${esc(t)} +${Math.round((c.boost_multiplier - 1) * 100)}%</span>`).join('')}${c.weak.map((t) => `<span class="ds-chip warn">${esc(t)} −${Math.round((1 - c.weak_multiplier) * 100)}%</span>`).join('')}</div>
          <ul class="ds-list">${c.lines.map((l) => `<li>${esc(l)}</li>`).join('')}</ul>
          <p class="ds-note">出现频率 ${pct(c.frequency, 1)} · 受益形态 ${c.beneficiary_count} 个${c.traits.length ? ` · 特性 ${c.traits.map((t) => esc(t.name)).join('、')}` : ''}${c.techniques.length ? ` · 技能机 ${c.techniques.map((t) => esc(t.name)).join('、')}` : ''}${c.items.length ? ` · 道具 ${c.items.map((t) => esc(t.name)).join('、')}` : ''}</p>
          <div class="ds-meter" aria-hidden="true"><span style="width:${Math.min(100, c.frequency * 100 * 6)}%"></span></div></button>`).join('')}</div></section>
      <section class="ds-section"><h2>阶段地形 ${badge('rule')}</h2><p class="ds-sub">${esc(data.terrain_rule)}</p>
        <div class="ds-grid">${data.terrains.filter((t) => t.id !== 'plain').map((t) => `<div class="ds-card"><h3>${esc(t.name)}</h3><p>${esc(t.description)}</p>${board(t.cells)}</div>`).join('')}</div>
        <h3 style="margin-top:16px">轮换示例 ${badge('derived')}</h3><div class="ds-table-wrap"><table class="ds-table"><thead><tr><th scope="col">种子</th>${data.terrain_examples[0].stages.map((s) => `<th scope="col">第 ${esc(s.rounds)} 轮</th>`).join('')}</tr></thead><tbody>${data.terrain_examples.map((e) => `<tr><th scope="row">${e.seed}</th>${e.stages.map((s) => `<td>${esc(s.name)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>
        <p class="ds-note">当前卡池 ${data.forms} 个形态中 ${data.ranged_forms} 个是远程（受益于${esc(data.terrains.filter((t) => t.tags.includes('ranged')).map((t) => t.name).join('、') || '远程地形')}）${badge('derived')}</p></section>
      <section class="ds-section"><h2>场地：${esc(data.fields.stealth_rock.name)} ${badge('rule')}</h2><div class="ds-card"><p>${esc(data.fields.stealth_rock.detail)}</p><ul class="ds-list">${data.fields.stealth_rock.links.map((l) => `<li>${esc(l)}</li>`).join('')}</ul>
        <p class="ds-note">本命自带铺场的宝可梦：${esc(data.fields.stealth_rock.native_setters.join('、') || '无')}</p></div></section>
      ${source(data.source)}`;
  };
  DETAIL.climate = (data, key) => {
    const c = data.climates.find((x) => x.id === key);
    if (!c) return '';
    return `<h2 id="ds-sheet-title">${esc(c.glyph)} ${esc(c.name)}</h2>
      <div class="ds-chips">${c.boost.map((t) => `<span class="ds-chip ok">强化 ${esc(t)}系</span>`).join('')}${c.weak.map((t) => `<span class="ds-chip warn">削弱 ${esc(t)}系</span>`).join('')}<span class="ds-chip">出现频率 ${pct(c.frequency, 1)}</span></div>
      <h3>规则 ${badge('rule')}</h3><ul class="ds-list">${c.lines.map((l) => `<li>${esc(l)}</li>`).join('')}</ul>
      <h3>受益宝可梦（${c.beneficiary_count}） ${badge('derived')}</h3>${chips(c.beneficiaries)}
      ${c.hurt.length ? `<h3>被削弱（${c.hurt.length}） ${badge('derived')}</h3>${chips(c.hurt, 'warn')}` : ''}
      <h3>联动 ${badge('rule')}</h3><ul class="ds-list">
        ${c.traits.map((t) => `<li><strong>特性 · ${esc(t.name)}</strong>：${esc(t.description)}</li>`).join('')}
        ${c.techniques.map((t) => `<li><strong>技能机 · ${esc(t.name)}</strong>：战斗中临时召来这种天气</li>`).join('')}
        ${c.items.map((t) => `<li><strong>道具 · ${esc(t.name)}</strong>：${esc(t.description)}</li>`).join('')}
        ${c.bonds.map((b) => `<li><strong>羁绊 · ${esc(b.name)}</strong>：当前卡池 ${b.families} 个家族${b.deep ? `，${b.deep.count} 档「${esc(b.deep.name)}」${esc(b.deep.effect)}` : ''}</li>`).join('')}
        ${!c.traits.length && !c.techniques.length && !c.items.length && !c.bonds.length ? '<li class="ds-muted">没有直接联动。</li>' : ''}
      </ul>`;
  };

  // ======================================================== playstyles
  function archetypeCard(a) {
    const key = a.key_count;
    return `<button type="button" class="ds-card" data-open="${esc(a.id)}"><h3>${esc(a.name)} ${a.category === 'element' ? '' : '<span class="ds-chip">战术羁绊</span>'}${a.phase ? ` <span class="ds-chip phase-${esc(a.phase.label)}">${esc(a.phase.label)} · L${a.phase.level}</span>` : ''}</h3>
      <div class="ds-thresholds">${a.thresholds.map((t) => `<span class="ds-threshold${t.count === key ? ' key' : ''}${t.count > a.family_count ? ' off' : ''}"><strong>${t.count} 种</strong>${esc(t.effect)}</span>`).join('')}${a.deep ? `<span class="ds-threshold key"><strong>${a.deep.count} 种 · ${esc(a.deep.name)}</strong>${esc(a.deep.effect)}</span>` : ''}</div>
      <p class="ds-note">卡池 ${a.family_count} 个家族 · 凑关键档最低 ${a.cheapest.need} 家族 / ${a.cheapest.gold} 金：${esc(a.cheapest.families.map((f) => f.name).join('、'))}</p>
      ${a.climates.length ? `<p class="ds-note">天气顺风：${a.climates.map((c) => esc(c.glyph + c.name)).join('、')}${a.weak_climates.length ? ` · 逆风：${a.weak_climates.map((c) => esc(c.glyph + c.name)).join('、')}` : ''}</p>` : ''}
      ${a.design?.playstyle ? `<p>${esc(a.design.playstyle)}</p>` : ''}</button>`;
  }
  RENDER.playstyles = (data) => {
    const f = ui.play;
    f.kind = f.kind || '';
    const elements = data.archetypes.filter((a) => a.category === 'element');
    const okBuilds = data.designed.filter((b) => b.status === 'ok').length;
    const partial = data.designed.filter((b) => b.status === 'partial').length;
    return `<h2 class="ds-page-title">玩法组合：当前设计能排出哪些流派</h2>
      <p class="ds-page-sub">像策划预期文档那样整理：先用规则数据推导（羁绊阈值、双断点、升星经济、装备共鸣），再列出仓库里已有的设计流派，并逐条按 arena_v2 校验。推导不了的（实际强度、胜率）不写结论。</p>
      ${legend()}
      <section class="ds-section"><h2>羁绊流派 ${badge('derived')}</h2><p class="ds-sub">每个羁绊：阈值与深度断点来自规则；「最低成本」取卡池里最便宜的成员家族凑关键档；「强势期」= ${esc(data.phase_rule)}；克制按属性克制表。点卡片看核心、联动道具与克制关系。</p>
        <div class="ds-toolbar"><span class="ds-seg" role="group" aria-label="羁绊类别">${[['', '全部'], ['element', '属性羁绊'], ['tactic', '战术羁绊']].map(([k, l]) => `<button type="button" data-kind="${k}" aria-pressed="${f.kind === k}">${l}</button>`).join('')}</span>
          <select id="arch-phase" aria-label="强势期"><option value="">全部强势期</option><option>前期</option><option>中期</option><option>后期</option></select><span class="ds-result-count" id="arch-count"></span></div>
        <div class="ds-grid wide" id="arch-grid"></div></section>
      <section class="ds-section"><h2>双深度断点组合 ${badge('derived')}</h2><p class="ds-sub">同时打开两个属性深度断点最少要几个不同家族（双属性家族同时计入两边）。人口上限 ${data.max_pop}；共 ${data.deep_pairs.length} 种组合可达，下表按所需家族数排序。</p>
        <div class="ds-toolbar"><select id="pair-el" aria-label="筛选属性"><option value="">全部属性</option>${elements.map((a) => `<option value="${esc(a.element)}">${esc(a.name)}</option>`).join('')}</select><span class="ds-result-count" id="pair-count"></span></div>
        <div class="ds-table-wrap"><table class="ds-table"><thead><tr><th scope="col">组合</th><th scope="col">断点</th><th scope="col">最少家族</th><th scope="col">双属性家族</th><th scope="col">最低等级</th></tr></thead><tbody id="pair-body"></tbody></table></div></section>
      <section class="ds-section"><h2>升星经济 ${badge('derived')}</h2><p class="ds-sub">面板倍率 = 费用档缩放 × 星级倍率；张数和金币按三合一。用来比较「低费追三星」与「高费单卡」两条路线。</p>
        <div class="ds-table-wrap"><table class="ds-table"><thead><tr><th scope="col">费用</th><th scope="col">池量</th><th scope="col">1★</th><th scope="col">2★</th><th scope="col">3★</th></tr></thead><tbody>
        ${data.economy.map((r) => `<tr><th scope="row">${r.cost} 费${r.rare ? '（稀有）' : ''}</th><td class="num">${r.stock}</td>${[0, 1, 2].map((i) => r.stars[i] ? `<td class="num">×${r.stars[i].mult} · ${r.stars[i].copies} 张 · ${r.stars[i].gold} 金</td>` : '<td class="ds-muted">不升星</td>').join('')}</tr>`).join('')}
        </tbody></table></div>
        <p class="ds-note">例：2★ 1 费的倍率 ×${data.economy[0].stars[1].mult}，高于 1★ 3 费的 ×${data.economy[2].stars[0].mult}（基础种族值另计）——这是 arena_v2 让低费三星成为可行路线的数值来源（docs/59 §3.1）。</p></section>
      <section class="ds-section"><h2>装备共鸣路线 ${badge('rule')}</h2><div class="ds-grid wide">${data.resonances.map((r) => `<div class="ds-card"><h3>${esc(r.name)}</h3>${r.tiers.map((t) => `<p><strong>${t.count} 件：</strong>${esc(t.effect)}</p>`).join('')}${chips(r.items.map((i) => i.name))}</div>`).join('')}</div></section>
      <section class="ds-section"><h2>设计流派（策划预期） ${badge('design')}</h2><p class="ds-sub">来自 catalog_advice.BUILDS 的 ${data.designed.length} 套流派（核心 + 队友 + 装备 + 技能机 + 海克斯）。按 arena_v2 校验：${okBuilds} 套原样成立，${partial} 套只需换掉已移出 v2 的可选海克斯，${data.designed.length - okBuilds - partial} 套核心件失效（装备停用等）。这些流派写于 arena_v1 时期；强势期为推导值。</p>
        <div class="ds-toolbar"><span class="ds-seg" role="group" aria-label="校验结果"><button type="button" data-valid="" aria-pressed="true">全部</button><button type="button" data-valid="ok" aria-pressed="false">原样成立</button><button type="button" data-valid="partial" aria-pressed="false">换海克斯</button><button type="button" data-valid="broken" aria-pressed="false">核心件失效</button></span><span class="ds-result-count" id="build-count"></span></div>
        <div class="ds-grid wide" id="build-grid"></div></section>
      <section class="ds-section"><h2>战术指令 ${badge('rule')}</h2><div class="ds-grid">${data.orders.map((o) => `<div class="ds-card"><h3>${esc(o.name)}</h3><p>${esc(o.description)}</p></div>`).join('')}</div></section>
      <section class="ds-section"><h2>规则型海克斯 ${badge('rule')}</h2><div class="ds-grid">${data.augments.map((a) => `<div class="ds-card"><h3>${esc(a.name)}</h3><p>${esc(a.brief)}</p></div>`).join('')}</div></section>
      ${source(data.source)}`;
  };
  function buildCard(b) {
    const status = {broken: '<span class="ds-chip warn">核心件失效</span>', partial: '<span class="ds-chip">可成立 · 海克斯需替换</span>', ok: '<span class="ds-chip ok">可成立</span>'}[b.status];
    return `<div class="ds-card"><h3>${esc(b.name)} ${status} <span class="ds-chip phase-${esc(b.phase.label)}">${esc(b.phase.label)} · L${b.phase.level}</span></h3>
      <div class="ds-chips"><span class="ds-chip cost">核心 ${esc(b.core.name)}${b.core.cost ? ` · ${b.core.cost}费` : ''}</span>${b.teammates.map((t) => `<span class="ds-chip">${esc(t.name)}</span>`).join('')}</div>
      <div class="ds-chips">${b.item ? `<span class="ds-chip">${icon(b.item.key, 16)}${esc(b.item.name)}</span>` : ''}${b.technique ? `<span class="ds-chip">TM ${esc(b.technique.name)}</span>` : ''}${b.augment ? `<span class="ds-chip">海克斯 ${esc(b.augment.name)}</span>` : ''}${b.bonds.map((x) => `<span class="ds-chip ok">${esc(x.name)} ${x.n}</span>`).join('')}</div>
      ${b.issues.length || b.soft_issues.length ? `<div class="ds-issues">arena_v2 校验：<ul>${b.issues.map((i) => `<li>${esc(i)}</li>`).join('')}${b.soft_issues.map((i) => `<li>${esc(i)}（可选增益，可换别的海克斯）</li>`).join('')}</ul></div>` : ''}
      <details class="ds-more"><summary>思路与站位</summary><ol class="ds-list">${b.steps.map((s) => `<li>${esc(s)}</li>`).join('')}</ol><p class="ds-note">站位：${esc(b.positioning)}</p></details>
      <details class="ds-more"><summary>克制与替换</summary><p><strong>对手怎么应对：</strong>${esc(b.counter)}</p><p class="ds-note">换一种取舍：${esc(b.alternative)}</p></details>
      ${b.scenario ? `<p class="ds-note"><a href="${esc('/anim?' + new URLSearchParams({mode: 'arena', seed: 7, scenario: b.scenario}))}">看对比场景回放 →</a></p>` : ''}</div>`;
  }
  bind.playstyles = (data) => {
    const f = ui.play;
    const arch = () => {
      const phase = $('#arch-phase').value;
      const rows = data.archetypes.filter((a) => (!f.kind || (f.kind === 'element' ? a.category === 'element' : a.category !== 'element')) && (!phase || a.phase?.label === phase));
      $('#arch-grid').innerHTML = rows.map(archetypeCard).join('') || '<p class="ds-muted">没有符合条件的流派。</p>';
      $('#arch-count').textContent = `${rows.length} 个`;
    };
    $$('[data-kind]').forEach((b) => b.addEventListener('click', () => { $$('[data-kind]').forEach((x) => x.setAttribute('aria-pressed', String(x === b))); f.kind = b.dataset.kind; arch(); }));
    $('#arch-phase').addEventListener('change', arch);
    arch();
    const pairs = () => {
      const el = $('#pair-el').value;
      const rows = data.deep_pairs.filter((p) => !el || p.a === el || p.b === el);
      $('#pair-body').innerHTML = rows.slice(0, el ? 40 : 20).map((p) => `<tr><td>${esc(p.a_name)} + ${esc(p.b_name)}</td><td>${esc(p.a_rule)} + ${esc(p.b_rule)}</td><td class="num">${p.need}</td><td class="num">${p.dual_families}</td><td class="num">L${p.level}</td></tr>`).join('');
      $('#pair-count').textContent = `显示 ${Math.min(rows.length, el ? 40 : 20)} / ${rows.length} 种`;
    };
    $('#pair-el').addEventListener('change', pairs);
    pairs();
    let valid = '';
    const builds = () => {
      const rows = data.designed.filter((b) => !valid || b.status === valid);
      $('#build-grid').innerHTML = rows.map(buildCard).join('');
      $('#build-count').textContent = `${rows.length} 套`;
    };
    $$('[data-valid]').forEach((b) => b.addEventListener('click', () => { $$('[data-valid]').forEach((x) => x.setAttribute('aria-pressed', String(x === b))); valid = b.dataset.valid; builds(); }));
    builds();
  };
  DETAIL.playstyles = (data, key) => {
    const a = data.archetypes.find((x) => x.id === key);
    if (!a) return '';
    return `<h2 id="ds-sheet-title">${esc(a.name)}流派</h2>
      <div class="ds-chips">${a.phase ? `<span class="ds-chip phase-${esc(a.phase.label)}">强势期 ${esc(a.phase.label)} · L${a.phase.level}</span><span class="ds-chip">人口要求 L${a.phase.pop_level} · 商店出货 L${a.phase.shop_level}</span>` : ''}<span class="ds-chip">卡池 ${a.family_count} 个家族</span></div>
      <h3>思路 ${a.design ? badge('design') : badge('derived')}</h3>
      <p>${esc(a.design?.playstyle || (a.deep ? `凑满 ${a.deep.count} 个不同${a.name.replace('系', '')}系家族，打开深度断点「${a.deep.name}」：${a.deep.effect}` : a.description))}</p>
      ${a.design?.synergy?.length ? `<ul class="ds-list">${a.design.synergy.map((s) => `<li>${esc(s)}</li>`).join('')}</ul>` : ''}
      <h3>阈值 ${badge('rule')}</h3><div class="ds-thresholds">${a.thresholds.map((t) => `<span class="ds-threshold${t.count > a.family_count ? ' off' : ''}"><strong>${t.count} 种</strong>${esc(t.effect)}</span>`).join('')}${a.deep ? `<span class="ds-threshold key"><strong>${a.deep.count} 种 · ${esc(a.deep.name)}</strong>${esc(a.deep.effect)}</span>` : ''}</div>
      <p class="ds-note">${esc(a.description)}</p>
      <h3>核心件 ${badge('derived')}</h3><p>高费成员（核心候选）：${esc(a.cores.map((c) => `${c.name}（${c.cost}费）`).join('、'))}</p>
      <p>最低成本凑关键档：${esc(a.cheapest.families.map((c) => `${c.name}（${c.cost}费）`).join('、'))}，共 ${a.cheapest.gold} 金（各 1★）。</p>
      <details class="ds-more" open><summary>全部成员家族（${a.families.length}）</summary>${chips(a.families.map((f) => `${f.name} · ${f.cost}费`))}</details>
      ${a.items.length ? `<h3>联动装备 ${badge('design')}</h3><ul class="ds-list">${a.items.map((i) => `<li><strong>${esc(i.name)}</strong>：${esc(i.text)}</li>`).join('')}</ul>` : ''}
      <h3>天气与地形 ${badge('derived')}</h3><p>${a.climates.length ? `顺风天气：${esc(a.climates.map((c) => c.glyph + c.name).join('、'))}。` : '没有直接强化它的天气。'}${a.weak_climates.length ? `逆风：${esc(a.weak_climates.map((c) => c.glyph + c.name).join('、'))}。` : ''}</p><p>成员远程占比 ${pct(a.ranged_share)} → 适合地形：${esc(a.terrain.join('、'))}</p>
      <h3>克制关系 ${a.design?.counterplay ? badge('design') : badge('derived')}</h3>
      ${a.design?.counterplay ? `<p>${esc(a.design.counterplay)}</p>` : ''}
      ${a.beats.length || a.countered_by.length ? `<p>本属性招式克制：${esc(a.beats.join('、') || '—')}；被这些属性克制：${esc(a.countered_by.join('、') || '—')}（属性克制表）</p>` : ''}`;
  };

  // ============================================================== gaps
  RENDER.gaps = (data) => {
    const pages = {dex: '宝可梦图鉴', items: '道具 · 技能机', climate: '天气 · 地形', playstyles: '玩法组合'};
    gapCount = data.gaps.length;
    renderTabs();
    return `<h2 class="ds-page-title">缺口清单</h2><p class="ds-page-sub">页面想展示、但游戏数据里没有对应字段的地方；以及数据本身的不一致。每条都由服务端在生成页面数据时自动检出，不是手写的待办。</p>
      <div class="ds-table-wrap"><table class="ds-table ds-stack"><thead><tr><th scope="col">页面</th><th scope="col">模块</th><th scope="col">缺口</th><th scope="col">影响 / 处理</th></tr></thead><tbody>
      ${data.gaps.map((g) => `<tr><td data-label="页面"><a data-nav href="${esc(href(g.page))}">${esc(pages[g.page] || g.page)}</a></td><td data-label="模块"><span>${esc(g.area)}<span class="ds-delta" style="color:var(--ds-muted)">${esc(g.field)}</span></span></td><td data-label="缺口">${esc(g.detail)}</td><td data-label="影响 / 处理">${esc(g.impact || '—')}</td></tr>`).join('')}
      </tbody></table></div>`;
  };

  // ========================================================= render / ix
  function docList(docs) { return `<div class="ds-grid">${docs.map((d) => `<a class="ds-card" href="${esc(d.href)}"><p class="ds-note">docs/${esc(d.number)}</p><h3>${esc(d.title)}</h3></a>`).join('')}</div>`; }
  RENDER.render = (data) => `<h2 class="ds-page-title">渲染与动画</h2>
    <p class="ds-page-sub">战斗演出、精灵与特效。这一块先给入口和现有内容索引；工具都与 /play 同源（同一渲染器、同一事件流）。</p>
    <div class="ds-stat-row"><div class="ds-stat"><strong>${data.stats.pmd_species}</strong><span>种 PMD 帧动画精灵</span></div><div class="ds-stat"><strong>${data.stats.scenarios}</strong><span>个联动场景</span></div><div class="ds-stat"><strong>${data.stats.climate_overlays}</strong><span>种天气战场画面</span></div><div class="ds-stat"><strong>${data.stats.motion_packs}</strong><span>个动作包</span></div><div class="ds-stat"><strong>${data.stats.vfx_packs}</strong><span>个特效包</span></div></div>
    <section class="ds-section"><h2>工具入口</h2><div class="ds-grid">${data.tools.map((t) => `<a class="ds-card" href="${esc(t.href)}"><h3>${esc(t.name)} →</h3><p>${esc(t.detail)}</p></a>`).join('')}</div></section>
    <section class="ds-section"><h2>精灵预览</h2><p class="ds-sub">${esc(data.note)}</p>${art ? `<div class="ds-sprite-strip">${data.pmd_sample.map((sid) => sprite(sid, '', '', '')).join('')}</div>` : '<p class="ds-muted">已隐藏精灵图（?art=off）。</p>'}
      <p class="ds-note">道具图标（原创矢量）：</p><div class="ds-sprite-strip">${arr(data.icon_keys).map((k) => icon(k, 36)).join('')}</div></section>
    <section class="ds-section"><h2>天气战场画面</h2><p class="ds-sub">回放与准备阶段棋盘按天气叠加氛围动画（docs/69 §3）。</p>${chips(data.climates.map((c) => `${c.glyph} ${c.name}`))}</section>
    <section class="ds-section"><h2>联动场景库</h2><p class="ds-sub">固定阵容回放，用来看特性 / 羁绊 / 装备的演出。</p><div class="ds-grid">${data.scenarios.map((s) => `<a class="ds-card" href="${esc(s.href)}"><h3>${esc(s.label)}</h3><p>${esc(s.description)}</p></a>`).join('')}</div></section>
    <section class="ds-section"><h2>相关设计文档</h2>${docList(data.docs)}</section>`;
  RENDER.interaction = (data) => `<h2 class="ds-page-title">交互设计（手机操作）</h2>
    <p class="ds-page-sub">手机与桌面的操作设计。下表直接取自 docs/74 的实现表（手机交互层、弹层栈）和 play_tokens.css 的设计变量；改文档或变量，这里跟着变。</p>
    <section class="ds-section"><h2>入口</h2><div class="ds-grid">${data.entries.map((t) => `<a class="ds-card" href="${esc(t.href)}"><h3>${esc(t.name)} →</h3><p>${esc(t.detail)}</p></a>`).join('')}</div></section>
    <section class="ds-section"><h2>手机操作清单</h2><p class="ds-sub">编号对应手机体验审计的问题。</p><div class="ds-table-wrap"><table class="ds-table"><thead><tr><th scope="col">编号</th><th scope="col">实现</th></tr></thead><tbody>${data.phone.map((r) => `<tr><th scope="row">${esc(r.code)}</th><td>${esc(r.detail)}</td></tr>`).join('')}</tbody></table></div></section>
    <section class="ds-section"><h2>返回键 / Esc：统一弹层栈</h2><p class="ds-sub">层级高的先关；战斗 / 结算不可关。资料库自己的详情弹层也接到了壳 App 的返回键。</p><div class="ds-table-wrap"><table class="ds-table ds-stack"><thead><tr><th scope="col">层级</th><th scope="col">弹层</th><th scope="col">关闭方式</th><th scope="col">备注</th></tr></thead><tbody>${data.overlay.map((r) => `<tr><td class="num" data-label="层级">${esc(r.layer)}</td><td data-label="弹层">${esc(r.id)}</td><td data-label="关闭方式">${esc(r.close)}</td><td data-label="备注">${esc(r.note || '—')}</td></tr>`).join('')}</tbody></table></div></section>
    <section class="ds-section"><h2>设计变量</h2>${chips(data.tokens.map((t) => `${t.name}: ${t.value}`))}</section>
    <section class="ds-section"><h2>相关设计文档</h2>${docList(data.docs)}</section>
    ${source(data.source)}`;

  // ============================================================ wiring
  document.addEventListener('click', (e) => {
    const card = e.target.closest('#ds-view [data-open]');
    if (!card) return;
    const id = pageId();
    load(PAGES[id].api).then((data) => {
      const html = DETAIL[id]?.(data, card.dataset.open);
      if (html) openSheet(html, card.dataset.open);
    });
  });
  document.addEventListener('click', (e) => {
    if (e.target.closest('[data-close]')) { closeSheet(); return; }
    const link = e.target.closest('a[data-nav]');
    if (!link || e.metaKey || e.ctrlKey || e.shiftKey || e.button) return;
    e.preventDefault();
    hideSheet();
    navigate(link.getAttribute('href'));
  });
  window.addEventListener('popstate', () => { route(); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && closeSheet()) e.preventDefault(); });
  // Android shell App (docs/73): the system back key asks the page first.
  // Close the detail sheet, then step back through the library, then return to the game.
  window.PokeTacticsShell = Object.assign(window.PokeTacticsShell || {}, {
    onBack() {
      if (closeSheet()) return true;
      if (history.state && history.state.ds) { history.back(); return true; }
      if (document.referrer && new URL(document.referrer, location.href).origin === location.origin) { history.back(); return true; }
      location.href = '/play';
      return true;
    },
  });
  const toggle = $('#ds-art-toggle');
  const syncToggle = () => { toggle.setAttribute('aria-pressed', String(!art)); toggle.textContent = art ? '隐藏精灵图' : '显示精灵图'; };
  toggle.addEventListener('click', () => {
    art = !art;
    syncToggle();
    const url = new URL(location.href);
    if (art) url.searchParams.delete('art'); else url.searchParams.set('art', 'off');
    history.replaceState(history.state, '', url.pathname + url.search);
    route();
  });
  syncToggle();
  history.replaceState({...(history.state || {}), ds: history.state?.ds || false}, '');
  load('gaps').then((g) => { gapCount = g.gaps.length; renderTabs(); }).catch(() => {});
  route();
})();
