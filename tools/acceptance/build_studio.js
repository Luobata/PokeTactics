/* PokeTactics Gameplay & Build Studio (Phase 1)
 * Visual building-block editor + deterministic baseline vs modified BattleRenderer
 * playtest arena with trigger/miss trace diagnostics. */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const esc = (v) =>
    String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const clone = (v) => JSON.parse(JSON.stringify(v));
  const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));

  const CATEGORY_ZH = {
    damage: "伤害",
    control: "控制",
    mark: "叠层",
    debuff: "破绽 / 威压",
    displacement: "位移",
    field: "场地",
    defense: "护盾 / 治疗 / 防守",
    resource: "能量",
    tempo: "攻速 / 回响",
    passive: "被动 / 守护",
  };

  const SEL_GROUP_ZH = {
    context: "触发上下文",
    self: "自身",
    enemy: "敌方目标",
    ally: "我方队友",
    field: "场地",
  };

  const WEATHER_ZH = {
    rain: "☂ 雨天",
    sun: "☀ 晴天",
    sand: "≋ 沙暴",
    snow: "❄ 暴雪",
    storm: "ϟ 雷暴",
  };

  const state = {
    vocab: null,
    entries: [],
    entriesById: {},
    fxRecipes: [],
    fxCatalog: [],
    fxStudioUrl: "http://127.0.0.1:4173",
    opponents: [],
    quickAllies: [],
    proposals: [],
    pack: null,
    selectedId: null,
    spec: null,
    validation: null,
    selectedAllies: [],
    // Playtest state
    running: false,
    playtestResult: null,
    activeRunIndex: 0,
    rendBase: null,
    rendVar: null,
    p: 0,
    playing: false,
    speed: 1,
    raf: 0,
    lastRaf: 0,
    spriteStyle: "pmd",
    traceSide: "variant",
    traceFilter: "focus",
    validateTimer: null,
    validateSeq: 0,
    // Phase 2: Build Canvas & Synergy Graph
    pool: null,
    poolByRef: {},
    presets: [],
    poolKindFilter: "all",
    buildId: "wall_slam_6",
    buildName: "钉墙推阵（6人）",
    buildPitch: "",
    buildPieces: [],
    useBuildTeam: true,
    graphReport: null,
    graphTimer: null,
    graphSeq: 0,
    edgeFilter: null,
  };

  function setStatus(msg, tone = "") {
    const el = $("st-status");
    el.textContent = msg;
    el.className = "st-status" + (tone ? " " + tone : "");
  }

  async function apiJson(url, opts = {}) {
    const init = {
      method: opts.method || "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
    };
    if (opts.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(opts.body);
    }
    const res = await fetch(url, init);
    let data = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    if (!res.ok) {
      const err = new Error((data && data.error) || `请求失败（HTTP ${res.status}）`);
      err.data = data;
      err.status = res.status;
      throw err;
    }
    return data;
  }

  function listValues(ref) {
    if (!state.vocab || !ref) return [];
    const key = ref.startsWith("@") ? ref.slice(1) : ref;
    return (state.vocab.lists && state.vocab.lists[key]) || [];
  }

  function listLabel(ref, val) {
    const row = listValues(ref).find((item) => (typeof item === "string" ? item === val : item.value === val));
    if (!row) return String(val ?? "");
    return typeof row === "string" ? row : row.label;
  }

  function fmtParam(val, pdef) {
    if (typeof val === "boolean") return val ? "是" : "否";
    if (typeof val === "number") {
      if (pdef && pdef.display === "percent") {
        const pct = val * 100;
        return Math.abs(pct - Math.round(pct)) < 1e-5 ? `${Math.round(pct)}%` : `${pct.toFixed(1)}%`;
      }
      return Math.abs(val - Math.round(val)) < 1e-6 ? String(Math.round(val)) : String(Number(val.toFixed(3)));
    }
    return String(val ?? "");
  }

  function formatTemplate(tpl, obj, pdefs) {
    return String(tpl || "").replace(/\{([a-z0-9_]+)\}/g, (_, k) => {
      const val = obj[k];
      const pdef = (pdefs && pdefs[k]) || {};
      if (k === "mark") return listLabel("@marks", val);
      if (k === "status") return listLabel("@statuses", val);
      if (k === "base") return val === "lost" ? "" : listLabel("@dmg_bases", val);
      return fmtParam(val, pdef);
    });
  }

  function localRenderText(spec) {
    if (!state.vocab || !spec) return "";
    const propMap = {};
    for (const p of spec.proposals || []) propMap[`${p.kind}:${p.key}`] = p.label || p.key;

    const trig = spec.trigger || {};
    const tdef = state.vocab.triggers[trig.on];
    const head = tdef
      ? formatTemplate(tdef.text, trig, tdef.params)
      : `【${propMap["trigger:" + trig.on] || trig.on || "未知触发"}（提案）】`;

    const conds = (spec.conditions || []).map((c) => {
      const cdef = state.vocab.conditions[c.is];
      if (cdef) return formatTemplate(cdef.text, c, cdef.params);
      return `满足〔${propMap["condition:" + c.is] || c.is || "未知条件"}（提案）〕时，`;
    });

    const effs = (spec.effects || []).map((e) => {
      const edef = state.vocab.effects[e.do];
      const sel = e.to ? state.vocab.selectors[e.to] : null;
      const selLabel = typeof sel === "string" ? sel : sel?.label || e.to || "";
      if (edef) {
        const body = formatTemplate(edef.text, e, edef.params);
        return edef.requires_target !== false && selLabel ? `对${selLabel}${body}` : body;
      }
      const pl = propMap["effect:" + e.do] || e.do || "未知效果";
      return `${selLabel ? "对" + selLabel : ""}${pl}（提案）`;
    });

    const lim = spec.limits || {};
    const lims = [];
    if (lim.cooldown) lims.push(`${lim.per_target ? "同一目标 " : ""}${fmtParam(lim.cooldown)} 秒一次`);
    if (lim.uses != null) lims.push(`每战 ${lim.uses} 次`);
    const tail = lims.length ? `（${lims.join("，")}）` : "";
    return `${head}${conds.join("")}${effs.join("，并")}${tail}`;
  }

  function defaultParamValue(pdef) {
    if (Array.isArray(pdef)) return pdef[0];
    if (typeof pdef === "string" && pdef.startsWith("@")) {
      const items = listValues(pdef);
      return items.length ? (typeof items[0] === "string" ? items[0] : items[0].value) : "";
    }
    if (pdef && typeof pdef === "object") {
      if (pdef.default !== undefined) return pdef.default;
      if (pdef.type === "enum") {
        const items = pdef.enum || listValues(pdef.ref);
        return items.length ? (typeof items[0] === "string" ? items[0] : items[0].value) : "";
      }
      if (pdef.min !== undefined) return pdef.min;
      if (pdef.type === "boolean") return false;
      return 0;
    }
    return 0;
  }

  function isProposalSpec(spec) {
    if (!spec || !state.vocab) return false;
    if (spec.status === "proposal") return true;
    if (!state.vocab.triggers[spec.trigger?.on] || state.vocab.triggers[spec.trigger?.on]?.playable === false) return true;
    for (const c of spec.conditions || []) {
      if (!state.vocab.conditions[c.is] || state.vocab.conditions[c.is]?.playable === false) return true;
    }
    for (const e of spec.effects || []) {
      if (!state.vocab.effects[e.do] || state.vocab.effects[e.do]?.playable === false) return true;
    }
    return false;
  }

  // ------------------------------------------------------------------ UI rendering: Left editor
  function populateStaticSelects() {
    // Triggers
    const tSel = $("st-trigger-select");
    tSel.innerHTML = Object.entries(state.vocab.triggers)
      .map(([k, d]) => `<option value="${esc(k)}">${esc(d.label)} ${esc(d.text)}</option>`)
      .join("");

    // Conditions (prominent: show ★ rarity + pool supply count)
    const cSel = $("st-cond-add-select");
    const condEntries = Object.entries(state.vocab.conditions).sort((a, b) => {
      const ra = a[1].rare ? 0 : 1;
      const rb = b[1].rare ? 0 : 1;
      return ra - rb || a[0].localeCompare(b[0]);
    });
    cSel.innerHTML = condEntries
      .map(([k, d]) => {
        const star = d.rare ? "★ " : "";
        const sup = typeof d.supply_count === "number" && d.supply_count > 0 ? ` · 池内 ${d.supply_count} 个制造者` : "";
        return `<option value="${esc(k)}">${esc(star + d.label + sup)}</option>`;
      })
      .join("");

    // Effects grouped by category
    const eSel = $("st-eff-add-select");
    const groups = {};
    for (const [k, d] of Object.entries(state.vocab.effects)) {
      const cat = d.category || "damage";
      (groups[cat] ||= []).push([k, d]);
    }
    eSel.innerHTML = Object.entries(groups)
      .map(([cat, rows]) => {
        const opts = rows.map(([k, d]) => `<option value="${esc(k)}">${esc(d.label)}（${esc(k)}）</option>`).join("");
        return `<optgroup label="${esc(CATEGORY_ZH[cat] || cat)}">${opts}</optgroup>`;
      })
      .join("");

    // FX recipes datalist
    $("st-fx-datalist").innerHTML = state.fxRecipes.map((id) => `<option value="${esc(id)}"></option>`).join("");

    // Opponents
    $("st-opponent").innerHTML = state.opponents
      .map((o) => `<option value="${esc(o.id)}">${esc(o.label)}</option>`)
      .join("");

    renderAllyChips();
  }

  function renderSpecList(filterText = "") {
    const q = filterText.trim().toLowerCase();
    const sel = $("st-spec-select");
    const filtered = state.entries.filter((e) => {
      if (!q) return true;
      return (
        String(e.final).includes(q) ||
        e.owner_name.toLowerCase().includes(q) ||
        e.spec.name.toLowerCase().includes(q) ||
        e.keyword_name.toLowerCase().includes(q) ||
        e.keyword.toLowerCase().includes(q)
      );
    });
    sel.innerHTML = filtered
      .map((e) => {
        const condTag = e.spec.conditions?.length ? " ★条件" : "";
        return `<option value="${esc(e.id)}">#${String(e.final).padStart(3, "0")} ${esc(e.owner_name)} · ${esc(e.spec.name)} 〔${esc(e.keyword_name)}〕${condTag}</option>`;
      })
      .join("");
    sel.disabled = filtered.length === 0;
    if (filtered.some((e) => e.id === state.selectedId)) {
      sel.value = state.selectedId;
    }
    $("st-count").textContent = `${filtered.length} / ${state.entries.length} 条专属`;
  }

  function renderAllyChips() {
    const box = $("st-allies-chips");
    const focusFinal = state.entriesById[state.selectedId]?.final;
    box.innerHTML = state.quickAllies
      .filter((a) => a.final !== focusFinal)
      .map((a) => {
        const active = state.selectedAllies.includes(a.final);
        return `<button type="button" class="st-chip${active ? " active" : ""}" data-ally="${a.final}">${active ? "✓ " : "+ "}${esc(a.name)}·${esc(a.role)}</button>`;
      })
      .join("");
  }

  function selectMechanic(id) {
    const entry = state.entriesById[id];
    if (!entry) return;
    state.selectedId = id;
    state.spec = clone(entry.spec);
    state.spec.text = {
      auto: true,
      override: null,
      rendered: entry.spec.text?.rendered || entry.spec.text?.override || "",
    };
    state.selectedAllies = [];
    if ($("st-spec-select").value !== id) $("st-spec-select").value = id;
    renderAllyChips();
    renderEditor();
    scheduleValidate();
    scheduleBuildGraph();
    setStatus(`已载入 ${entry.owner_name} · ${entry.spec.name}。改任意积木后点击「试玩对照」即可看原版 vs 改版。`);
  }

  function renderParamControl(container, pkey, pdef, currentVal, onChange) {
    const wrap = document.createElement("label");
    wrap.className = "st-field";
    const labelText = (typeof pdef === "object" && !Array.isArray(pdef) && pdef.label) || pkey;
    const head = document.createElement("span");
    head.textContent = labelText;
    const out = document.createElement("output");
    out.textContent = fmtParam(currentVal, pdef);
    head.appendChild(out);
    wrap.appendChild(head);

    const isEnum =
      (typeof pdef === "string" && pdef.startsWith("@")) ||
      (typeof pdef === "object" && !Array.isArray(pdef) && pdef.type === "enum");
    if (isEnum) {
      const select = document.createElement("select");
      select.className = "st-select";
      const items = typeof pdef === "string" ? listValues(pdef) : pdef.enum || listValues(pdef.ref);
      for (const item of items) {
        const val = typeof item === "string" ? item : item.value;
        const lbl = typeof item === "string" ? item : item.label;
        const opt = document.createElement("option");
        opt.value = val;
        opt.textContent = lbl;
        if (val === currentVal) opt.selected = true;
        select.appendChild(opt);
      }
      select.addEventListener("change", () => {
        out.textContent = select.options[select.selectedIndex]?.textContent || select.value;
        onChange(select.value);
      });
      out.textContent = select.options[select.selectedIndex]?.textContent || String(currentVal);
      wrap.appendChild(select);
    } else {
      const lo = Array.isArray(pdef) ? pdef[0] : pdef.min ?? 0;
      const hi = Array.isArray(pdef) ? pdef[1] : pdef.max ?? 100;
      const isInt = !Array.isArray(pdef) && pdef.type === "integer";
      const step = !Array.isArray(pdef) && pdef.step ? pdef.step : isInt ? 1 : 0.05;

      const row = document.createElement("div");
      row.className = "st-range-row";
      const range = document.createElement("input");
      range.type = "range";
      range.min = String(lo);
      range.max = String(hi);
      range.step = String(step);
      range.value = String(currentVal);

      const num = document.createElement("input");
      num.type = "number";
      num.min = String(lo);
      num.max = String(hi);
      num.step = String(step);
      num.value = String(currentVal);

      const applyNum = (raw) => {
        const parsed = isInt ? parseInt(raw, 10) : parseFloat(raw);
        if (!Number.isFinite(parsed)) return;
        const v = isInt ? Math.round(parsed) : Number(parsed.toFixed(4));
        range.value = String(v);
        num.value = String(v);
        out.textContent = fmtParam(v, pdef);
        onChange(v);
      };
      range.addEventListener("input", () => applyNum(range.value));
      num.addEventListener("change", () => applyNum(num.value));
      row.append(range, num);
      wrap.appendChild(row);
    }
    container.appendChild(wrap);
  }

  function selectorOptionsHtml(current) {
    const groups = {};
    for (const [k, s] of Object.entries(state.vocab.selectors)) {
      const grp = typeof s === "object" ? s.group || "enemy" : "enemy";
      const lbl = typeof s === "object" ? s.label : s;
      (groups[grp] ||= []).push([k, lbl]);
    }
    return Object.entries(groups)
      .map(([grp, rows]) => {
        const opts = rows
          .map(([k, lbl]) => `<option value="${esc(k)}"${k === current ? " selected" : ""}>${esc(lbl)}（${esc(k)}）</option>`)
          .join("");
        return `<optgroup label="${esc(SEL_GROUP_ZH[grp] || grp)}">${opts}</optgroup>`;
      })
      .join("");
  }

  function effectOptionsHtml(current) {
    const groups = {};
    for (const [k, d] of Object.entries(state.vocab.effects)) {
      const cat = d.category || "damage";
      (groups[cat] ||= []).push([k, d]);
    }
    const found = Object.prototype.hasOwnProperty.call(state.vocab.effects, current);
    let html = "";
    if (!found && current) {
      html += `<option value="${esc(current)}" selected>★ 提案：${esc(current)}</option>`;
    }
    html += Object.entries(groups)
      .map(([cat, rows]) => {
        const opts = rows
          .map(([k, d]) => `<option value="${esc(k)}"${k === current ? " selected" : ""}>${esc(d.label)}（${esc(k)}）</option>`)
          .join("");
        return `<optgroup label="${esc(CATEGORY_ZH[cat] || cat)}">${opts}</optgroup>`;
      })
      .join("");
    return html;
  }

  function renderEditor() {
    const spec = state.spec;
    const entry = state.entriesById[state.selectedId];
    if (!spec || !entry) return;

    // Header & card meta
    $("st-sprite").src = entry.sprite;
    $("st-sprite").alt = entry.owner_name;
    $("st-card-owner").textContent = `#${String(entry.final).padStart(3, "0")} ${entry.owner_name}`;
    $("st-card-cost").textContent = `${entry.cost} 费`;
    $("st-card-keyword").textContent = `〔${entry.keyword_name}〕`;
    $("st-card-keyword").style.borderColor = entry.axis_color;
    $("st-name").value = spec.name || "";
    $("st-idea").value = spec.idea || "";
    $("st-auto-text").checked = spec.text?.auto !== false;
    $("st-override-wrap").hidden = spec.text?.auto !== false;
    $("st-override-text").value = spec.text?.override || "";

    // Trigger
    const trigSel = $("st-trigger-select");
    if (Object.prototype.hasOwnProperty.call(state.vocab.triggers, spec.trigger.on)) {
      trigSel.value = spec.trigger.on;
    }
    const tdef = state.vocab.triggers[spec.trigger.on];
    $("st-trig-desc").textContent = tdef ? tdef.description || "" : "提案触发器（需 Agent 实现）";
    const tParamsBox = $("st-trigger-params");
    tParamsBox.replaceChildren();
    if (tdef && tdef.params) {
      for (const [pk, pdef] of Object.entries(tdef.params)) {
        if (spec.trigger[pk] === undefined) spec.trigger[pk] = defaultParamValue(pdef);
        renderParamControl(tParamsBox, pk, pdef, spec.trigger[pk], (v) => {
          spec.trigger[pk] = v;
          onSpecMutated();
        });
      }
    }

    // Conditions
    const conds = (spec.conditions ||= []);
    $("st-cond-empty").hidden = conds.length > 0;
    const condList = $("st-cond-list");
    condList.replaceChildren();
    conds.forEach((cond, idx) => {
      const cdef = state.vocab.conditions[cond.is];
      const card = document.createElement("div");
      card.className = "st-item-card";
      const head = document.createElement("div");
      head.className = "st-item-head";

      const title = document.createElement("div");
      title.className = "st-row";
      const star = cdef?.rare ? "★ " : "";
      const sup = cdef && typeof cdef.supply_count === "number" && cdef.supply_count > 0 ? `池内 ${cdef.supply_count} 个制造者` : "";
      title.innerHTML = `<strong>${esc(star + (cdef ? cdef.label : `提案条件：${cond.is}`))}</strong>${sup ? `<span class="st-badge warn">${esc(sup)}</span>` : ""}`;

      const rm = document.createElement("button");
      rm.type = "button";
      rm.className = "st-btn sm danger";
      rm.textContent = "移除";
      rm.addEventListener("click", () => {
        conds.splice(idx, 1);
        renderEditor();
        onSpecMutated();
      });
      head.append(title, rm);
      card.appendChild(head);

      if (cdef?.description) {
        const desc = document.createElement("small");
        desc.style.color = "var(--muted)";
        desc.textContent = cdef.description + (cdef.providers?.length ? `（例：${cdef.providers.slice(0, 4).join("、")}）` : "");
        card.appendChild(desc);
      }

      if (cdef && cdef.params) {
        const pgrid = document.createElement("div");
        pgrid.className = "st-params-grid";
        for (const [pk, pdef] of Object.entries(cdef.params)) {
          if (cond[pk] === undefined) cond[pk] = defaultParamValue(pdef);
          renderParamControl(pgrid, pk, pdef, cond[pk], (v) => {
            cond[pk] = v;
            onSpecMutated();
          });
        }
        card.appendChild(pgrid);
      }
      condList.appendChild(card);
    });

    // Effects
    const effs = (spec.effects ||= []);
    const effList = $("st-eff-list");
    effList.replaceChildren();
    effs.forEach((eff, idx) => {
      const edef = state.vocab.effects[eff.do];
      const card = document.createElement("div");
      card.className = "st-item-card";

      const topRow = document.createElement("div");
      topRow.className = "st-row-nowrap";

      const eSelect = document.createElement("select");
      eSelect.className = "st-select st-grow";
      eSelect.setAttribute("aria-label", `效果 ${idx + 1} 类型`);
      eSelect.innerHTML = effectOptionsHtml(eff.do);
      eSelect.addEventListener("change", () => {
        const nextKey = eSelect.value;
        const ndef = state.vocab.effects[nextKey];
        const nextObj = { do: nextKey };
        if (ndef) {
          if (ndef.requires_target !== false) nextObj.to = ndef.default_target || "target";
          for (const [pk, pdef] of Object.entries(ndef.params || {})) {
            nextObj[pk] = defaultParamValue(pdef);
          }
          if (eff.fx) nextObj.fx = eff.fx;
        }
        effs[idx] = nextObj;
        renderEditor();
        onSpecMutated();
      });

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "st-btn sm danger";
      delBtn.textContent = "删";
      delBtn.disabled = effs.length <= 1;
      delBtn.addEventListener("click", () => {
        if (effs.length <= 1) return;
        effs.splice(idx, 1);
        renderEditor();
        onSpecMutated();
      });

      topRow.append(eSelect, delBtn);
      card.appendChild(topRow);

      // Target selector when required
      const needsTarget = !edef || edef.requires_target !== false;
      if (needsTarget) {
        const tField = document.createElement("label");
        tField.className = "st-field";
        tField.innerHTML = "<span>作用于（目标选择器）</span>";
        const sSelect = document.createElement("select");
        sSelect.className = "st-select";
        sSelect.innerHTML = selectorOptionsHtml(eff.to || edef?.default_target || "target");
        sSelect.addEventListener("change", () => {
          eff.to = sSelect.value;
          onSpecMutated();
        });
        tField.appendChild(sSelect);
        card.appendChild(tField);
      }

      // Dynamic params
      if (edef && edef.params) {
        const pgrid = document.createElement("div");
        pgrid.className = "st-params-grid";
        for (const [pk, pdef] of Object.entries(edef.params)) {
          if (eff[pk] === undefined) eff[pk] = defaultParamValue(pdef);
          renderParamControl(pgrid, pk, pdef, eff[pk], (v) => {
            eff[pk] = v;
            onSpecMutated();
          });
        }
        card.appendChild(pgrid);
      }

      // Phase 3: Effect-level FX recipe picker + fx-preview thumbnail + FX Studio jump
      const fxBox = document.createElement("div");
      fxBox.className = "st-fx-box";
      const fxRow = document.createElement("div");
      fxRow.className = "st-fx-row";
      const fxLbl = document.createElement("label");
      fxLbl.textContent = "✦ FX 配方";
      const fxInput = document.createElement("input");
      fxInput.setAttribute("list", "st-fx-datalist");
      fxInput.placeholder = edef?.default_fx ? `默认 ${edef.default_fx}（可留空）` : "可选：绑定特效配方 ID";
      fxInput.value = eff.fx || "";
      fxInput.addEventListener("change", () => {
        const v = fxInput.value.trim();
        if (v) eff.fx = v;
        else delete eff.fx;
        renderEditor();
        onSpecMutated();
      });

      const pickBtn = document.createElement("button");
      pickBtn.type = "button";
      pickBtn.className = "st-btn sm gold st-fx-pick-btn";
      pickBtn.dataset.fxPickIdx = String(idx);
      pickBtn.textContent = "✦ 选配方";
      pickBtn.addEventListener("click", () => openFxPickerModal(idx));

      const activeFxId = eff.fx || edef?.default_fx || "cat.burst";
      const studioLink = document.createElement("a");
      studioLink.className = "st-btn sm st-fx-studio-btn";
      studioLink.href = buildFxStudioDeepLink(activeFxId, idx);
      studioLink.target = "_blank";
      studioLink.rel = "noopener";
      studioLink.textContent = "↗ FX Studio";
      studioLink.title = `在 game-kit FX Studio 中预览或编辑 ${activeFxId}`;

      fxRow.append(fxLbl, fxInput, pickBtn, studioLink);
      if (eff.fx) {
        const clrBtn = document.createElement("button");
        clrBtn.type = "button";
        clrBtn.className = "st-btn sm";
        clrBtn.textContent = "×";
        clrBtn.title = "清除自定义 FX 绑定";
        clrBtn.addEventListener("click", () => {
          delete eff.fx;
          renderEditor();
          onSpecMutated();
        });
        fxRow.appendChild(clrBtn);
      }
      fxBox.appendChild(fxRow);

      // Compact fx-preview thumbnail strip for bound (or default) recipe
      const thumbRow = document.createElement("div");
      thumbRow.className = "st-fx-thumb-row";
      const thumbImg = document.createElement("img");
      thumbImg.className = "st-fx-thumb-img";
      thumbImg.loading = "lazy";
      thumbImg.alt = `fx-preview ${activeFxId}`;
      thumbImg.src = `/api/studio/fx-thumbnail?recipe=${encodeURIComponent(activeFxId)}`;
      const thumbMeta = document.createElement("div");
      thumbMeta.className = "st-fx-thumb-meta";
      thumbMeta.innerHTML = eff.fx
        ? `<strong>已绑定：${esc(eff.fx)}</strong><span>回放触发本效果时按此配方绽放（fx-preview 缩略图）</span>`
        : `<strong>默认预览：${esc(activeFxId)}</strong><span>点击「选配方」更换，或跳转 FX Studio 微调后带回</span>`;
      thumbRow.append(thumbImg, thumbMeta);
      fxBox.appendChild(thumbRow);
      card.appendChild(fxBox);

      effList.appendChild(card);
    });

    // Limits
    const lim = (spec.limits ||= { cooldown: 0, per_target: false, uses: null });
    $("st-cd").value = String(lim.cooldown ?? 0);
    $("st-uses").value = lim.uses == null ? "" : String(lim.uses);
    $("st-per-target").checked = !!lim.per_target;

    updateCardPreview();
  }

  function updateCardPreview() {
    const spec = state.spec;
    if (!spec) return;
    const autoText = localRenderText(spec);
    const useAuto = spec.text?.auto !== false;
    const shownText = useAuto || !spec.text?.override ? autoText : spec.text.override;
    $("st-card-text").textContent = shownText || "（未生成文案）";
    $("st-card-idea").textContent = spec.idea ? `构筑思路：${spec.idea}` : "";

    const proposal = isProposalSpec(spec);
    spec.status = proposal ? "proposal" : "playable";
    $("st-card").classList.toggle("is-proposal", proposal);
    const badge = $("st-card-status");
    badge.textContent = proposal ? "提案草稿（暂不可试玩）" : "可试玩";
    badge.className = "st-badge " + (proposal ? "warn" : "ok");

    $("st-prop-save").disabled = !proposal;
    $("st-export-btn").disabled = false;
    const canRun = !proposal && !state.running && !(state.validation && state.validation.errors?.length);
    $("st-run").disabled = !canRun;
    $("st-run-3").disabled = !canRun;

    // Validation-backed badges (tokens, collision, warnings)
    const val = state.validation;
    if (val) {
      const col = val.collision || { collides: false, matches: [] };
      const colEl = $("st-collision-badge");
      if (col.collides) {
        colEl.textContent = `⚠ 与 ${col.matches.map((m) => m.owner + "·" + m.name).join("、")} 结构撞车`;
        colEl.className = "st-badge warn";
      } else {
        colEl.textContent = "✓ 未与现有 73 条撞车";
        colEl.className = "st-badge ok";
      }

      const tokBox = $("st-tokens");
      const prov = (val.tokens?.provides || []).map((t) => `<span class="st-tok-prov">提供 · ${esc(t)}</span>`);
      const need = (val.tokens?.needs || []).map((t) => `<span class="st-tok-need">需要 · ${esc(t)}</span>`);
      tokBox.innerHTML = prov.concat(need).join("") || `<span class="st-badge">暂无显式联动标签</span>`;

      const wBox = $("st-warnings");
      const msgs = [];
      for (const e of val.errors || []) msgs.push(`<p class="err">错误：${esc(e)}</p>`);
      for (const p of val.proposal_reasons || []) msgs.push(`<p>提案：${esc(p)}</p>`);
      for (const w of val.warnings || []) msgs.push(`<p>提示：${esc(w)}</p>`);
      wBox.innerHTML = msgs.join("");
    }
  }

  function onSpecMutated() {
    updateCardPreview();
    scheduleValidate();
    scheduleBuildGraph();
  }

  function scheduleValidate() {
    clearTimeout(state.validateTimer);
    state.validateTimer = setTimeout(async () => {
      if (!state.spec) return;
      const seq = ++state.validateSeq;
      try {
        const res = await apiJson("/api/studio/validate", { method: "POST", body: { spec: state.spec } });
        if (seq !== state.validateSeq) return;
        state.validation = res;
        updateCardPreview();
      } catch (err) {
        if (seq !== state.validateSeq) return;
        setStatus("校验失败：" + err.message, "error");
      }
    }, 120);
  }

  // ------------------------------------------------------------------ Playtest & Replay
  function activeRun() {
    if (!state.playtestResult) return null;
    if (Array.isArray(state.playtestResult.runs) && state.playtestResult.runs.length) {
      return state.playtestResult.runs[state.activeRunIndex] || state.playtestResult.runs[0];
    }
    return state.playtestResult;
  }

  function maxDuration() {
    const d1 = state.rendBase ? state.rendBase.duration : 0;
    const d2 = state.rendVar ? state.rendVar.duration : 0;
    return Math.max(d1, d2, 0.01);
  }

  function stopPlayback() {
    state.playing = false;
    cancelAnimationFrame(state.raf);
    $("st-play").textContent = "▶ 播放";
  }

  function seekTo(p) {
    const dur = maxDuration();
    state.p = clamp(p, 0, dur);
    if (state.rendBase) state.rendBase.render(Math.min(state.p, state.rendBase.duration));
    if (state.rendVar) state.rendVar.render(Math.min(state.p, state.rendVar.duration));
    $("st-seek").value = String(state.p);
    $("st-clock").textContent = `${state.p.toFixed(2)} s / ${dur.toFixed(2)} s`;
  }

  function tickPlayback(now) {
    if (!state.playing) return;
    const dt = Math.min(0.1, (now - state.lastRaf) / 1000);
    state.lastRaf = now;
    const next = state.p + dt * state.speed;
    if (next >= maxDuration()) {
      seekTo(maxDuration());
      stopPlayback();
      return;
    }
    seekTo(next);
    state.raf = requestAnimationFrame(tickPlayback);
  }

  function startPlayback() {
    if (!state.rendVar) return;
    if (state.p >= maxDuration() - 0.01) state.p = 0;
    state.playing = true;
    state.lastRaf = performance.now();
    $("st-play").textContent = "⏸ 暂停";
    state.raf = requestAnimationFrame(tickPlayback);
  }

  async function mountRun(run) {
    stopPlayback();
    const PB = window.PokeBattle;
    if (!PB || !PB.BattleRenderer) {
      setStatus("战斗渲染器未加载，无法播放画面（日志和高光仍可查看）。", "warn");
      return;
    }
    const baseScript = run.baseline?.script || null;
    const varScript = run.script || null;

    state.rendBase?.destroy();
    state.rendVar?.destroy();
    state.rendBase = null;
    state.rendVar = null;

    if (baseScript) {
      state.rendBase = new PB.BattleRenderer($("st-canvas-base"), baseScript, { pack: state.pack, style: "classic" });
      $("st-empty-base").hidden = true;
      $("st-base-caption").textContent = `种子 ${run.seed} · 时长 ${Number(baseScript.clock.duration).toFixed(1)}s · 触发 ${run.baseline.highlights.fires} / 落空 ${run.baseline.highlights.misses}`;
    } else {
      $("st-empty-base").hidden = false;
    }

    if (varScript) {
      state.rendVar = new PB.BattleRenderer($("st-canvas-var"), varScript, { pack: state.pack, style: "classic" });
      $("st-empty-var").hidden = true;
      $("st-var-caption").textContent = `种子 ${run.seed} · 时长 ${Number(varScript.clock.duration).toFixed(1)}s · 触发 ${run.highlights.fires} / 落空 ${run.highlights.misses}`;
    } else {
      $("st-empty-var").hidden = false;
    }

    const dur = maxDuration();
    $("st-seek").max = String(dur);
    $("st-seek").disabled = !varScript;
    ["st-play", "st-step-back", "st-step-fwd", "st-jump-fire", "st-jump-miss"].forEach((id) => {
      $(id).disabled = !varScript;
    });

    // Render feature pills (rock walls, collisions, weather)
    const af = run.arena_features || {};
    const pills = [];
    if (af.rock_walls) pills.push(`<span class="st-badge warn">岩墙 ×${af.rock_walls}</span>`);
    if (af.collisions) pills.push(`<span class="st-badge error">撞墙碰撞 ×${af.collisions}</span>`);
    if (af.weather_changes?.length) {
      const uniq = [...new Set(af.weather_changes)].map((w) => WEATHER_ZH[w] || w).join(" → ");
      pills.push(`<span class="st-badge ok">天气：${esc(uniq)}</span>`);
    }
    const momentSpec = varScript?.moments?.[state.selectedId];
    if (momentSpec?.fx_recipes?.length) {
      for (const rid of momentSpec.fx_recipes) {
        pills.push(`<span class="st-badge reaction">✦ FX ${esc(rid)}</span>`);
      }
    } else if (momentSpec?.fx) {
      pills.push(`<span class="st-badge reaction">✦ FX ${esc(momentSpec.fx)}</span>`);
    }
    $("st-features").innerHTML = pills.join("") || `<span class="st-badge">arena_v4 实时结算</span>`;

    // Seek to first interesting moment (first fire or miss, else 0) so static view is immediately meaningful
    const focusKey = state.selectedId;
    const firstInteresting = (run.trace || []).find((r) => r.key === focusKey && r.team === 0);
    const startP = firstInteresting && typeof firstInteresting.pt === "number" ? firstInteresting.pt : 0;

    seekTo(startP);
    renderHighlights(run);
    renderTrace(run);

    // Upgrade sprites to PMD frames asynchronously if enabled
    if (state.spriteStyle === "pmd" && PB.loadPmd && varScript) {
      try {
        const pmd = await PB.loadPmd(varScript);
        if (state.rendVar && state.rendVar.script === varScript) {
          const jobs = [state.rendVar.setStyle("pmd", pmd)];
          if (state.rendBase && state.rendBase.script === baseScript) {
            jobs.push(state.rendBase.setStyle("pmd", pmd));
          }
          await Promise.all(jobs);
          seekTo(state.p);
        }
      } catch {
        // Fallback silently to classic sprites
      }
    } else if (state.rendVar) {
      Promise.all([state.rendVar.ready, state.rendBase?.ready].filter(Boolean)).then(() => seekTo(state.p));
    }
  }

  function renderHighlights(run) {
    const hi = run.highlights;
    const bhi = run.baseline?.highlights;
    $("st-hl-subtitle").textContent = `种子 ${run.seed} · 原版 → 改版（仅本场）`;

    const fmtSec = (v) => (typeof v === "number" ? `${v.toFixed(2)}s` : "—");
    const fmtPct = (v) => `${(Number(v || 0) * 100).toFixed(1)}%`;

    function deltaBadge(cur, base, higherIsGood = true, fmt = (d) => `${d > 0 ? "+" : ""}${d}`) {
      if (typeof cur !== "number" || typeof base !== "number" || Math.abs(cur - base) < 1e-6) return "";
      const diff = cur - base;
      const good = higherIsGood ? diff > 0 : diff < 0;
      return `<span class="st-hl-delta ${good ? "up" : "down"}">${esc(fmt(diff))}</span>`;
    }

    const cards = [
      {
        label: "首次触发",
        val: fmtSec(hi.first_fire),
        base: bhi ? `原版 ${fmtSec(bhi.first_fire)}` : "",
        delta: deltaBadge(hi.first_fire, bhi?.first_fire, false, (d) => `${d > 0 ? "+" : ""}${d.toFixed(2)}s`),
      },
      {
        label: "触发次数 ✓",
        val: String(hi.fires),
        base: bhi ? `原版 ${bhi.fires}` : "",
        delta: deltaBadge(hi.fires, bhi?.fires, true),
      },
      {
        label: "落空次数 ✗",
        val: String(hi.misses),
        base: bhi ? `原版 ${bhi.misses}` : "",
        delta: deltaBadge(hi.misses, bhi?.misses, false),
      },
      {
        label: "最大一击",
        val: String(hi.biggest_hit),
        base: bhi ? `原版 ${bhi.biggest_hit}` : "",
        delta: deltaBadge(hi.biggest_hit, bhi?.biggest_hit, true),
      },
      {
        label: "1秒连锁深度",
        val: String(hi.chain_max),
        base: bhi ? `原版 ${bhi.chain_max}` : "",
        delta: deltaBadge(hi.chain_max, bhi?.chain_max, true),
      },
      {
        label: "机制伤害占比",
        val: fmtPct(hi.share_of_damage),
        base: bhi ? `原版 ${fmtPct(bhi.share_of_damage)}` : "",
        delta: deltaBadge(hi.share_of_damage, bhi?.share_of_damage, true, (d) => `${d > 0 ? "+" : ""}${(d * 100).toFixed(1)}%`),
      },
    ];

    $("st-highlights").innerHTML = cards
      .map(
        (c) => `<div class="st-hl-card"><dt>${esc(c.label)}</dt><dd>${esc(c.val)}${c.delta}<span class="st-hl-base">${esc(c.base)}</span></dd></div>`,
      )
      .join("");
  }

  function traceMatchesEdgeFilter(row, ef) {
    if (!ef) return true;
    const tok = ef.token || "";
    const lbl = ef.label || tok;
    const alts = tok.split("|").map((s) => s.trim()).filter(Boolean);
    const rowTokens = Array.isArray(row.out?.tokens) ? row.out.tokens : [];
    // Direct token or implied match via row.out.tokens
    for (const rt of rowTokens) {
      if (rt === tok || alts.includes(rt)) return true;
      if ((rt === "岩墙" && alts.includes("被挡住")) || (tok === "岩墙" && rt === "被挡住")) return true;
    }
    // Match via why text or name mentioning the resource label
    const hay = `${row.name || ""} ${(row.why || []).join(" ")} ${JSON.stringify(row.out || {})}`;
    if (lbl && hay.includes(lbl)) return true;
    for (const alt of alts) {
      const altLbl = state.pool?.tokens?.[alt]?.label || alt;
      if (altLbl && hay.includes(altLbl)) return true;
    }
    // Match specific edge endpoints when user clicked a piece->resource or resource->piece edge
    if (ef.pieceNames && ef.pieceNames.length && ef.pieceNames.includes(row.src)) {
      if (row.key === state.selectedId || row.result === "reaction" || String(row.key || "").startsWith("engine:")) {
        return true;
      }
    }
    return false;
  }

  function filterTraceRows(rows) {
    const focusKey = state.selectedId;
    if (state.edgeFilter) {
      return (rows || []).filter((r) => traceMatchesEdgeFilter(r, state.edgeFilter));
    }
    return (rows || []).filter((r) => {
      if (state.traceFilter === "focus") return r.key === focusKey && r.team === 0;
      if (state.traceFilter === "fired") return r.result === "fired";
      if (state.traceFilter === "miss") return r.result === "miss" || r.result === "cooldown" || r.result === "limit";
      if (state.traceFilter === "reaction") return r.result === "reaction" || (r.key === focusKey && r.team === 0);
      return true;
    });
  }

  function renderTraceListHtml(rows, emptyText) {
    if (!rows.length) {
      return `<p style="font-size:12px;color:var(--muted);padding:6px 0">${esc(emptyText)}</p>`;
    }
    const statusMap = {
      fired: ["✓ 触发", "ok"],
      miss: ["✗ 落空", "error"],
      cooldown: ["⏱ 冷却", "warn"],
      limit: ["⊘ 上限", "warn"],
      reaction: ["✸ 反应", "reaction"],
    };
    return `<ul class="st-trace-list">${rows
      .map((r, i) => {
        const [lbl, cls] = statusMap[r.result] || [r.result, ""];
        const pt = typeof r.pt === "number" ? r.pt : r.t;
        const whyHtml = (r.why || [])
          .map((w) => {
            const pcls = w.includes("✗") ? "miss" : w.includes("✓") ? "ok" : "";
            return `<span class="st-why-pill ${pcls}">${esc(w)}</span>`;
          })
          .join("");
        const outParts = [];
        if (r.out?.effects?.length) outParts.push(r.out.effects.join(" · "));
        if (r.out?.damage) outParts.push(`伤害 ${r.out.damage}`);
        if (r.out?.shield) outParts.push(`护盾 ${r.out.shield}`);
        if (r.out?.heal) outParts.push(`治疗 ${r.out.heal}`);
        if (r.out?.energy) outParts.push(`能量 +${r.out.energy}`);
        const targetText = r.target ? ` → ${r.target}` : "";
        return `<li class="st-trace-item ${esc(r.result)}" tabindex="0" data-pt="${pt}" data-row="${i}">
          <div class="st-trace-head">
            <span class="st-trace-time">${Number(r.t).toFixed(2)}s</span>
            <span class="st-badge ${cls}">${esc(lbl)}</span>
            <strong>${esc(r.src)} · ${esc(r.name || r.key)}${esc(targetText)}</strong>
          </div>
          <div class="st-trace-why">${whyHtml}</div>
          ${outParts.length ? `<div class="st-trace-out">${esc(outParts.join(" · "))}</div>` : ""}
        </li>`;
      })
      .join("")}</ul>`;
  }

  function renderTrace(run) {
    const box = $("st-trace-container");
    const varRows = filterTraceRows(run.trace || []);
    const baseRows = filterTraceRows(run.baseline?.trace || []);

    if (state.traceSide === "split") {
      box.innerHTML = `<div class="st-trace-split">
        <div><h4>A · 原版日志（${baseRows.length} 条）</h4>${renderTraceListHtml(baseRows, "当前筛选下原版无记录（可切「全部单位」查看）")}</div>
        <div><h4>B · 改版日志（${varRows.length} 条）</h4>${renderTraceListHtml(varRows, "当前筛选下改版无记录（可切「全部单位」查看）")}</div>
      </div>`;
    } else if (state.traceSide === "baseline") {
      box.innerHTML = renderTraceListHtml(baseRows, "当前筛选下原版无记录（可切「全部单位」查看）");
    } else {
      box.innerHTML = renderTraceListHtml(varRows, "当前筛选下改版无记录（可切「全部单位」查看）");
    }

    box.querySelectorAll(".st-trace-item").forEach((li) => {
      const jump = () => {
        stopPlayback();
        box.querySelectorAll(".st-trace-item.active").forEach((x) => x.classList.remove("active"));
        li.classList.add("active");
        seekTo(Number(li.dataset.pt) || 0);
      };
      li.addEventListener("click", jump);
      li.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          jump();
        }
      });
    });
  }

  function jumpToNext(kind) {
    const run = activeRun();
    if (!run) return;
    const focusKey = state.selectedId;
    const pts = (run.trace || [])
      .filter((r) => r.key === focusKey && r.team === 0 && (kind === "fired" ? r.result === "fired" : r.result === "miss"))
      .map((r) => (typeof r.pt === "number" ? r.pt : r.t))
      .sort((a, b) => a - b);
    if (!pts.length) {
      setStatus(kind === "fired" ? "本场当前机制没有触发记录（可看下方落空原因）。" : "本场当前机制没有落空记录！", "warn");
      return;
    }
    const next = pts.find((t) => t > state.p + 0.05) ?? pts[0];
    stopPlayback();
    seekTo(next);
  }

  function renderSeedsBar(result) {
    const bar = $("st-seeds-bar");
    const runs = result.runs;
    if (!Array.isArray(runs) || runs.length <= 1) {
      bar.hidden = true;
      bar.replaceChildren();
      return;
    }
    bar.hidden = false;
    bar.innerHTML = runs
      .map((r, i) => {
        const bh = r.baseline?.highlights;
        const h = r.highlights;
        const line = bh
          ? `触发 ${bh.fires}→${h.fires} · 落空 ${bh.misses}→${h.misses}`
          : `触发 ${h.fires} · 落空 ${h.misses}`;
        return `<button type="button" class="st-seed-btn${i === state.activeRunIndex ? " active" : ""}" data-run-idx="${i}">
          <strong>种子 ${r.seed}</strong>
          <span>${esc(line)}</span>
        </button>`;
      })
      .join("");
    bar.querySelectorAll("[data-run-idx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.activeRunIndex = Number(btn.dataset.runIdx);
        renderSeedsBar(state.playtestResult);
        mountRun(activeRun());
      });
    });
  }

  async function runPlaytest(multiSeed = false) {
    if (!state.spec || state.running) return;
    if (isProposalSpec(state.spec)) {
      setStatus("当前机制含提案积木（不在封闭词表中），不能进入战斗试玩；请点击「保存提案 JSON」。", "warn");
      return;
    }
    const baseSeed = clamp(parseInt($("st-seed").value, 10) || 7, 0, 4294967295);
    const opponent = $("st-opponent").value || "dummy";
    const req = {
      schema_version: 1,
      kind: "playtest_request",
      game: "poketactics",
      overrides: { [state.spec.id]: state.spec },
      allies: state.useBuildTeam ? [] : state.selectedAllies,
      opponent,
      compare: "baseline",
      focus: [state.spec.id],
      include_script: true,
    };
    if (state.useBuildTeam && state.buildPieces.length > 0) {
      req.build = currentBuildPack();
    }
    if (multiSeed) {
      req.seeds = [baseSeed, (baseSeed + 12) % 4294967295, (baseSeed + 35) % 4294967295];
    } else {
      req.seed = baseSeed;
    }

    state.running = true;
    $("st-run").disabled = true;
    $("st-run-3").disabled = true;
    setStatus(multiSeed ? "正在隔离沙箱跑 3 个种子的原版 vs 改版对照…" : "正在隔离沙箱跑同种子原版 vs 改版对照…");
    try {
      const res = await apiJson("/api/studio/playtest", { method: "POST", body: req });
      state.playtestResult = res;
      state.activeRunIndex = 0;
      const ms = res.timing_ms?.total;
      $("st-timing").textContent = `实测耗时 ${ms ? ms.toFixed(0) : "—"} ms · 模拟 ${res.timing_ms?.sim?.toFixed(0) ?? "—"} ms · 脚本 ${res.timing_ms?.script?.toFixed(0) ?? "—"} ms`;
      renderSeedsBar(res);
      await mountRun(activeRun());
      setStatus(
        multiSeed
          ? `3 种子对照完成（总耗时 ${ms?.toFixed(0)} ms），点上方种子卡片切换回放。`
          : `对照完成（耗时 ${ms?.toFixed(0)} ms）：原版触发 ${res.baseline?.highlights?.fires ?? 0} / 落空 ${res.baseline?.highlights?.misses ?? 0} → 改版触发 ${res.highlights.fires} / 落空 ${res.highlights.misses}。`,
        "ok",
      );
    } catch (err) {
      setStatus(err.message || "试玩失败", "error");
    } finally {
      state.running = false;
      updateCardPreview();
    }
  }

  // ------------------------------------------------------------------ Export / Import / Proposals Modal
  function openModal(title, html) {
    $("st-modal-title").textContent = title;
    $("st-modal-body").innerHTML = html;
    $("st-modal").hidden = false;
  }

  function closeModal() {
    $("st-modal").hidden = true;
  }

  async function openExportModal() {
    if (!state.spec) return;
    const specOut = clone(state.spec);
    specOut.text = {
      auto: specOut.text?.auto !== false,
      override: specOut.text?.auto !== false ? null : specOut.text?.override || null,
      rendered: localRenderText(specOut),
    };
    const jsonText = JSON.stringify(specOut, null, 2) + "\n";
    let handoff = state.validation?.handoff || "";
    try {
      const v = await apiJson("/api/studio/validate", { method: "POST", body: { spec: specOut } });
      handoff = v.handoff || handoff;
    } catch {
      // keep cached handoff
    }
    openModal(
      "导出 effect-spec.v1 JSON",
      `<p style="font-size:12px;margin-bottom:8px"><strong>给 Agent 的落库说明：</strong>${esc(handoff)}</p>
      <div class="st-row">
        <button id="st-copy-json" class="st-btn primary sm" type="button">复制 JSON</button>
        <button id="st-dl-json" class="st-btn sm" type="button">下载 .json 文件</button>
      </div>
      <pre class="st-code">${esc(jsonText)}</pre>`,
    );
    $("st-copy-json").addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(jsonText);
        setStatus("已复制 effect-spec JSON 到剪贴板。", "ok");
      } catch {
        setStatus("浏览器限制剪贴板，请直接下载或手动复制。", "warn");
      }
    });
    $("st-dl-json").addEventListener("click", () => {
      const blob = new Blob([jsonText], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${specOut.id.replace(/[^A-Za-z0-9_-]/g, "_")}.effect-spec.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  }

  async function openProposalsModal() {
    try {
      const data = await apiJson("/api/studio/proposals");
      state.proposals = data.proposals || [];
      $("st-proposals-count").textContent = String(state.proposals.length);
    } catch {
      // show cached
    }
    if (!state.proposals.length) {
      openModal("提案草稿列表", `<p style="font-size:12px;color:var(--muted)">还没有保存过的提案。你可以在左侧底部「记成提案」里记录新积木想法并保存。</p>`);
      return;
    }
    const items = state.proposals
      .map(
        (p, i) => `<div class="st-item-card" style="margin-bottom:8px">
          <div class="st-item-head">
            <strong>${esc(p.spec?.name || p.filename)}</strong>
            <button type="button" class="st-btn sm" data-load-prop="${i}">载入编辑</button>
          </div>
          <p style="font-size:12px">${esc(p.auto_text || "")}</p>
          <small style="color:var(--muted)">${esc(p.handoff || "")}</small>
        </div>`,
      )
      .join("");
    openModal(`提案草稿（${state.proposals.length} 条）`, items);
    $("st-modal-body")
      .querySelectorAll("[data-load-prop]")
      .forEach((btn) => {
        btn.addEventListener("click", () => {
          const item = state.proposals[Number(btn.dataset.loadProp)];
          if (item?.spec) {
            state.spec = clone(item.spec);
            renderEditor();
            scheduleValidate();
            closeModal();
            setStatus(`已载入提案：${item.spec.name}`, "warn");
          }
        });
      });
  }

  // ------------------------------------------------------------------ Event bindings
  function bindEvents() {
    $("st-search").addEventListener("input", (e) => renderSpecList(e.target.value));
    $("st-spec-select").addEventListener("change", (e) => selectMechanic(e.target.value));
    $("st-reset").addEventListener("click", () => selectMechanic(state.selectedId));

    $("st-name").addEventListener("input", (e) => {
      if (!state.spec) return;
      state.spec.name = e.target.value;
      onSpecMutated();
    });
    $("st-idea").addEventListener("input", (e) => {
      if (!state.spec) return;
      state.spec.idea = e.target.value;
      onSpecMutated();
    });
    $("st-auto-text").addEventListener("change", (e) => {
      if (!state.spec) return;
      state.spec.text ||= { auto: true, override: null };
      state.spec.text.auto = e.target.checked;
      $("st-override-wrap").hidden = e.target.checked;
      if (!e.target.checked && !state.spec.text.override) {
        state.spec.text.override = localRenderText(state.spec);
        $("st-override-text").value = state.spec.text.override;
      }
      onSpecMutated();
    });
    $("st-override-text").addEventListener("input", (e) => {
      if (!state.spec) return;
      state.spec.text ||= { auto: false, override: "" };
      state.spec.text.override = e.target.value || null;
      onSpecMutated();
    });

    // Trigger change
    $("st-trigger-select").addEventListener("change", (e) => {
      if (!state.spec) return;
      const key = e.target.value;
      const tdef = state.vocab.triggers[key];
      const next = { on: key };
      for (const [pk, pdef] of Object.entries(tdef?.params || {})) {
        next[pk] = defaultParamValue(pdef);
      }
      state.spec.trigger = next;
      renderEditor();
      onSpecMutated();
    });

    // Add condition
    $("st-cond-add-btn").addEventListener("click", () => {
      if (!state.spec) return;
      const key = $("st-cond-add-select").value;
      const cdef = state.vocab.conditions[key];
      if (!cdef) return;
      const obj = { is: key };
      for (const [pk, pdef] of Object.entries(cdef.params || {})) {
        obj[pk] = defaultParamValue(pdef);
      }
      (state.spec.conditions ||= []).push(obj);
      renderEditor();
      onSpecMutated();
    });

    // Add effect
    $("st-eff-add-btn").addEventListener("click", () => {
      if (!state.spec) return;
      const key = $("st-eff-add-select").value;
      const edef = state.vocab.effects[key];
      if (!edef) return;
      const obj = { do: key };
      if (edef.requires_target !== false) obj.to = edef.default_target || "target";
      for (const [pk, pdef] of Object.entries(edef.params || {})) {
        obj[pk] = defaultParamValue(pdef);
      }
      (state.spec.effects ||= []).push(obj);
      renderEditor();
      onSpecMutated();
    });

    // Limits
    $("st-cd").addEventListener("change", (e) => {
      if (!state.spec) return;
      state.spec.limits ||= { cooldown: 0, per_target: false, uses: null };
      state.spec.limits.cooldown = Math.max(0, Number(e.target.value) || 0);
      onSpecMutated();
    });
    $("st-uses").addEventListener("change", (e) => {
      if (!state.spec) return;
      state.spec.limits ||= { cooldown: 0, per_target: false, uses: null };
      const raw = e.target.value.trim();
      state.spec.limits.uses = raw ? Math.max(1, parseInt(raw, 10) || 1) : null;
      onSpecMutated();
    });
    $("st-per-target").addEventListener("change", (e) => {
      if (!state.spec) return;
      state.spec.limits ||= { cooldown: 0, per_target: false, uses: null };
      state.spec.limits.per_target = e.target.checked;
      onSpecMutated();
    });

    // Proposal builder
    $("st-prop-add").addEventListener("click", () => {
      if (!state.spec) return;
      const kind = $("st-prop-kind").value;
      const rawKey = $("st-prop-key").value.trim().toLowerCase().replace(/[^a-z0-9_]/g, "_");
      const label = $("st-prop-label").value.trim();
      const desc = $("st-prop-desc").value.trim();
      if (!rawKey || !/^[a-z]/.test(rawKey) || !label) {
        setStatus("请填写英文代号（小写字母开头，如 raise_wall）和中文名称。", "warn");
        return;
      }
      (state.spec.proposals ||= []).push({ kind, key: rawKey, label, description: desc || undefined });
      if (kind === "effect") (state.spec.effects ||= []).push({ do: rawKey, to: "target" });
      else if (kind === "condition") (state.spec.conditions ||= []).push({ is: rawKey });
      else if (kind === "trigger") state.spec.trigger = { on: rawKey };
      state.spec.status = "proposal";
      renderEditor();
      onSpecMutated();
      setStatus(`已加入提案积木「${label}」：卡面文案已更新，可点「保存提案 JSON」留给 Agent 实现。`, "warn");
    });

    $("st-prop-save").addEventListener("click", async () => {
      if (!state.spec) return;
      try {
        const saved = await apiJson("/api/studio/proposals", { method: "POST", body: { spec: state.spec } });
        state.proposals.unshift(saved);
        $("st-proposals-count").textContent = String(state.proposals.length);
        setStatus(`提案已保存：${saved.filename}（暂不可试玩，已生成 Agent 落库说明）。`, "ok");
      } catch (err) {
        setStatus("保存提案失败：" + err.message, "error");
      }
    });

      // Allies chips also sync into Build Canvas when build mode is active
    $("st-allies-chips").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-ally]");
      if (!btn) return;
      const fid = Number(btn.dataset.ally);
      const idx = state.selectedAllies.indexOf(fid);
      if (idx >= 0) state.selectedAllies.splice(idx, 1);
      else if (state.selectedAllies.length < 5) state.selectedAllies.push(fid);
      if (state.useBuildTeam) {
        const ref = `unit:${fid}`;
        if (state.buildPieces.some((p) => p.ref === ref)) {
          removeBuildPiece(ref);
        } else {
          addBuildPiece(ref);
        }
      }
      renderAllyChips();
    });
    $("st-clear-allies").addEventListener("click", () => {
      state.selectedAllies = [];
      renderAllyChips();
    });

    // Phase 2: Build Canvas controls
    bindBuildCanvasEvents();

    // Playtest buttons
    $("st-run").addEventListener("click", () => runPlaytest(false));
    $("st-run-3").addEventListener("click", () => runPlaytest(true));

    // Mobile view toggle
    document.querySelectorAll("[data-mobile-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("[data-mobile-tab]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        $("st-replay-pair").dataset.mobileView = btn.dataset.mobileTab;
      });
    });

    // Transport controls
    $("st-play").addEventListener("click", () => (state.playing ? stopPlayback() : startPlayback()));
    $("st-step-back").addEventListener("click", () => {
      stopPlayback();
      seekTo(state.p - 0.1);
    });
    $("st-step-fwd").addEventListener("click", () => {
      stopPlayback();
      seekTo(state.p + 0.1);
    });
    $("st-seek").addEventListener("input", (e) => {
      stopPlayback();
      seekTo(Number(e.target.value));
    });
    $("st-speed").addEventListener("change", (e) => {
      state.speed = Number(e.target.value) || 1;
    });
    $("st-style").addEventListener("change", async (e) => {
      state.spriteStyle = e.target.value === "classic" ? "classic" : "pmd";
      const run = activeRun();
      if (run) await mountRun(run);
    });
    $("st-jump-fire").addEventListener("click", () => jumpToNext("fired"));
    $("st-jump-miss").addEventListener("click", () => jumpToNext("miss"));

    // Trace tabs & filters
    document.querySelectorAll("[data-trace-side]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("[data-trace-side]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.traceSide = btn.dataset.traceSide;
        const run = activeRun();
        if (run) renderTrace(run);
      });
    });
    document.querySelectorAll("[data-trace-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("[data-trace-filter]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.traceFilter = btn.dataset.traceFilter;
        const run = activeRun();
        if (run) renderTrace(run);
      });
    });

    // Export / Import / Proposals
    $("st-export-btn").addEventListener("click", openExportModal);
    $("st-proposals-btn").addEventListener("click", openProposalsModal);
    $("st-modal-close").addEventListener("click", closeModal);
    $("st-modal").addEventListener("click", (e) => {
      if (e.target === $("st-modal")) closeModal();
    });
    $("st-import-btn").addEventListener("click", () => $("st-import-file").click());
    $("st-import-file").addEventListener("change", async (e) => {
      const file = e.target.files[0];
      e.target.value = "";
      if (!file) return;
      try {
        const parsed = JSON.parse(await file.text());
        const res = await apiJson("/api/studio/validate", { method: "POST", body: { spec: parsed } });
        if (!res.valid) {
          setStatus("导入失败：" + (res.errors || []).join("；"), "error");
          return;
        }
        if (parsed.id && state.entriesById[parsed.id]) {
          state.selectedId = parsed.id;
          $("st-spec-select").value = parsed.id;
        }
        state.spec = parsed;
        state.validation = res;
        renderEditor();
        setStatus(`已导入机制：${parsed.name}`, "ok");
      } catch (err) {
        setStatus("导入 JSON 失败：" + err.message, "error");
      }
    });
  }

  // ------------------------------------------------------------------ Phase 2: Build Canvas & Synergy Graph
  function currentBuildPack() {
    const pieces = state.buildPieces.map((p) => {
      const out = { ref: p.ref };
      if (p.note) out.note = p.note;
      return out;
    });
    const overrides = {};
    if (state.spec) {
      overrides[state.spec.id] = clone(state.spec);
    }
    return {
      schema_version: 1,
      kind: "build_pack",
      game: "poketactics",
      id: state.buildId || "custom_build",
      name: state.buildName || "自定义构筑",
      pitch: state.buildPitch || "",
      pieces,
      overrides,
      playtest: {
        opponent: $("st-opponent")?.value || "preset:wall_clash",
        seed: clamp(parseInt($("st-seed")?.value, 10) || 7, 0, 4294967295),
      },
    };
  }

  function buildUnitPieces() {
    return state.buildPieces.filter((p) => p.ref.startsWith("unit:"));
  }

  function buildExtraPieces() {
    return state.buildPieces.filter((p) => !p.ref.startsWith("unit:"));
  }

  function updateRunButtonLabel() {
    const btn = $("st-run");
    if (!btn) return;
    const uCount = buildUnitPieces().length;
    btn.textContent = state.useBuildTeam && uCount > 0 ? `▶ 试玩对照（${uCount}人阵容）` : "▶ 试玩对照";
  }

  function loadBuildPreset(presetId) {
    const preset = state.presets.find((p) => p.id === presetId);
    if (!preset) return;
    state.buildId = preset.id;
    state.buildName = preset.name;
    state.buildPitch = preset.pitch || "";
    state.buildPieces = (preset.pieces || []).map((p) => ({
      ref: typeof p === "string" ? p : p.ref,
      note: typeof p === "string" ? "" : p.note || "",
    }));
    if (preset.playtest?.opponent && $("st-opponent")) {
      $("st-opponent").value = preset.playtest.opponent;
    }
    state.edgeFilter = null;
    updateEdgeFilterBar();
    renderRosterSlots();
    scheduleBuildGraph(true);
    setStatus(`已载入构筑「${preset.name}」（${buildUnitPieces().length} 名角色）。`, "ok");
  }

  function addBuildPiece(ref, note = "") {
    if (!ref) return false;
    if (state.buildPieces.some((p) => p.ref === ref)) {
      setStatus(`「${state.poolByRef[ref]?.name || ref}」已在当前构筑中。`, "warn");
      return false;
    }
    if (ref.startsWith("unit:") && buildUnitPieces().length >= 6) {
      setStatus("角色阵容已满 6 人，请先点击槽位右上角 × 移除一名角色后再补位。", "warn");
      return false;
    }
    const poolItem = state.poolByRef[ref];
    state.buildPieces.push({ ref, note: note || poolItem?.subtitle || "" });
    renderRosterSlots();
    scheduleBuildGraph(true);
    setStatus(`已将「${poolItem?.name || ref}」加入构筑并重算联动图。`, "ok");
    return true;
  }

  function removeBuildPiece(ref) {
    const idx = state.buildPieces.findIndex((p) => p.ref === ref);
    if (idx < 0) return;
    state.buildPieces.splice(idx, 1);
    renderRosterSlots();
    scheduleBuildGraph(true);
  }

  function renderPoolPicker(searchText = "") {
    if (!state.pool) return;
    const q = searchText.trim().toLowerCase();
    const sel = $("st-pool-select");
    const kindFilter = state.poolKindFilter;
    const kindLabels = { unit: "角色", technique: "学习机", item: "装备" };
    const filtered = (state.pool.pieces || []).filter((p) => {
      if (kindFilter !== "all" && p.kind !== kindFilter) return false;
      if (!q) return true;
      const hay = `${p.ref} ${p.name} ${p.subtitle || ""} ${(p.provides || []).join(" ")} ${(p.needs || []).join(" ")}`.toLowerCase();
      return hay.includes(q);
    });
    sel.innerHTML = filtered
      .map((p) => {
        const prov = (p.provides || []).slice(0, 2).join("/");
        const need = (p.needs || []).slice(0, 2).join("/");
        const tagText = [prov ? `供:${prov}` : "", need ? `需:${need}` : ""].filter(Boolean).join(" ");
        return `<option value="${esc(p.ref)}">[${kindLabels[p.kind] || p.kind}] ${esc(p.name)}${tagText ? " · " + esc(tagText) : ""}</option>`;
      })
      .join("");
    $("st-pool-add").disabled = filtered.length === 0;
  }

  function renderRosterSlots() {
    const slotsEl = $("st-roster-slots");
    const extrasEl = $("st-extras-strip");
    if (!slotsEl) return;

    const units = buildUnitPieces();
    const extras = buildExtraPieces();
    const report = state.graphReport;
    const nodeByRef = Object.fromEntries((report?.nodes?.pieces || []).map((n) => [n.ref, n]));
    const selectedFinal = state.entriesById[state.selectedId]?.final;

    $("st-roster-count").textContent = `${units.length} / 6 角色${extras.length ? ` · +${extras.length} 配件` : ""}`;
    updateRunButtonLabel();

    const cards = [];
    for (let i = 0; i < 6; i++) {
      const item = units[i];
      if (!item) {
        cards.push(`<div class="st-roster-slot empty">空位 ${i + 1}<br><small>从下方加角色</small></div>`);
        continue;
      }
      const poolItem = state.poolByRef[item.ref] || { name: item.ref, subtitle: item.note };
      const gNode = nodeByRef[item.ref];
      const finalId = Number(item.ref.slice(5));
      const isSelected = selectedFinal === finalId;
      const isCore = Boolean(gNode?.isCore);
      const isIsland = gNode?.role === "island";
      const isDraft = Boolean(gNode?.draft);
      const cls = [
        "st-roster-slot filled",
        isSelected ? "is-selected" : "",
        isCore ? "is-core" : "",
        isIsland ? "is-island" : "",
      ]
        .filter(Boolean)
        .join(" ");
      let tagHtml = "";
      if (isCore) tagHtml = `<span class="st-slot-tag core">◀核心</span>`;
      else if (isDraft) tagHtml = `<span class="st-slot-tag draft">草稿</span>`;
      else if (isIsland) tagHtml = `<span class="st-slot-tag island">孤岛⚠</span>`;
      else if (gNode?.role === "maker") tagHtml = `<span class="st-slot-tag">制造</span>`;
      else if (gNode?.role === "relay") tagHtml = `<span class="st-slot-tag">中继</span>`;
      else if (gNode?.role === "consumer") tagHtml = `<span class="st-slot-tag">兑现</span>`;

      cards.push(`<div class="${cls}" data-slot-ref="${esc(item.ref)}" tabindex="0" title="点击将 ${esc(poolItem.name)} 载入左侧编辑器">
        <button type="button" class="st-slot-rm" data-remove-ref="${esc(item.ref)}" aria-label="移除 ${esc(poolItem.name)}">×</button>
        ${poolItem.sprite ? `<img src="${esc(poolItem.sprite)}" alt="${esc(poolItem.name)}">` : ""}
        <div class="st-roster-name">${esc(poolItem.name)}</div>
        <div class="st-roster-sub">${esc(poolItem.subtitle || "")}</div>
        ${tagHtml}
      </div>`);
    }
    slotsEl.innerHTML = cards.join("");

    if (extras.length > 0) {
      extrasEl.hidden = false;
      extrasEl.innerHTML =
        `<span>配件：</span>` +
        extras
          .map((item) => {
            const p = state.poolByRef[item.ref] || { name: item.ref };
            return `<span class="st-extra-pill">${esc(p.name)} <button type="button" data-remove-ref="${esc(item.ref)}" aria-label="移除 ${esc(p.name)}">×</button></span>`;
          })
          .join("");
    } else {
      extrasEl.hidden = true;
      extrasEl.replaceChildren();
    }
  }

  function selectEdgeFilter(filterObj) {
    if (
      state.edgeFilter &&
      filterObj &&
      state.edgeFilter.edgeId === filterObj.edgeId &&
      state.edgeFilter.token === filterObj.token
    ) {
      state.edgeFilter = null;
    } else {
      state.edgeFilter = filterObj;
    }
    updateEdgeFilterBar();
    renderBuildGraphView(state.graphReport);
    const run = activeRun();
    if (run) renderTrace(run);
    if (state.edgeFilter) {
      setStatus(
        `已按联动边过滤靶场日志：〔${state.edgeFilter.label}〕（${state.edgeFilter.desc}）。`,
        "ok",
      );
    } else {
      setStatus("已清除边过滤，恢复常规日志筛选。");
    }
  }

  function updateEdgeFilterBar() {
    const bar = $("st-edge-filter-bar");
    if (!bar) return;
    if (!state.edgeFilter) {
      bar.hidden = true;
      return;
    }
    bar.hidden = false;
    $("st-edge-filter-label").textContent = `已按联动边过滤：〔${state.edgeFilter.label}〕 · ${state.edgeFilter.desc}`;
  }

  function renderBuildGraphSvg(report) {
    const wrap = $("st-graph-svg-wrap");
    if (!wrap) return;
    if (!report || !report.pieces?.length) {
      wrap.innerHTML = `<p style="font-size:12px;color:var(--muted);padding:8px">请添加至少 2 个零件查看三列联动图。</p>`;
      return;
    }

    const makers = report.layout.makers || [];
    const resources = report.layout.resources || [];
    const consumers = report.layout.consumers || [];
    const activeReactions = (report.layout.reactions || []).filter((r) => r.status === "active");

    const W = 820;
    const HEADER_Y = 24;
    const TOP_PAD = 42;
    const ROW_H = 54;
    const RES_H = 38;
    const BOX_W = 176;
    const RES_W = 168;
    const COL_X = { makers: 18, resources: 326, consumers: 626 };

    const leftH = Math.max(1, makers.length) * ROW_H;
    const midH = Math.max(1, resources.length + activeReactions.length) * RES_H;
    const rightH = Math.max(1, consumers.length) * ROW_H;
    const H = Math.max(190, TOP_PAD + Math.max(leftH, midH, rightH) + 28);

    const pos = {};
    makers.forEach((n, idx) => {
      const y = TOP_PAD + idx * ROW_H + 6;
      pos[n.ref] = { x: COL_X.makers, y, w: BOX_W, h: 42, cx: COL_X.makers + BOX_W / 2, cy: y + 21, col: "makers" };
    });
    resources.forEach((r, idx) => {
      const y = TOP_PAD + idx * RES_H + 4;
      pos[`res:${r.token}`] = { x: COL_X.resources, y, w: RES_W, h: 28, cx: COL_X.resources + RES_W / 2, cy: y + 14, col: "resources" };
    });
    activeReactions.forEach((rx, idx) => {
      const y = TOP_PAD + (resources.length + idx) * RES_H + 6;
      pos[`reaction:${rx.id}`] = { x: COL_X.resources + 8, y, w: RES_W - 16, h: 28, cx: COL_X.resources + RES_W / 2, cy: y + 14, col: "reaction" };
    });
    consumers.forEach((n, idx) => {
      const y = TOP_PAD + idx * ROW_H + 6;
      pos[n.ref] = { x: COL_X.consumers, y, w: BOX_W, h: 42, cx: COL_X.consumers + BOX_W / 2, cy: y + 21, col: "consumers" };
    });

    const parts = [];
    parts.push(`<svg class="st-graph-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="三列分层联动图">`);
    parts.push(`<defs>
      <marker id="st-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#4f6d5c"></path>
      </marker>
      <marker id="st-arrow-rare" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#b8923f"></path>
      </marker>
      <marker id="st-arrow-cycle" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#7a3fa3"></path>
      </marker>
      <marker id="st-arrow-miss" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#9e3d30"></path>
      </marker>
    </defs>`);

    // Column headers
    parts.push(`<text x="${COL_X.makers + BOX_W / 2}" y="${HEADER_Y}" text-anchor="middle" font-size="12" font-weight="700" fill="#2d4a3d">制造者 (${makers.length})</text>`);
    parts.push(`<text x="${COL_X.resources + RES_W / 2}" y="${HEADER_Y}" text-anchor="middle" font-size="12" font-weight="700" fill="#2d4a3d">资源 / 条件 (${resources.length})</text>`);
    parts.push(`<text x="${COL_X.consumers + BOX_W / 2}" y="${HEADER_Y}" text-anchor="middle" font-size="12" font-weight="700" fill="#2d4a3d">兑现者 (${consumers.length})</text>`);

    // Edges
    const resStatusByTok = Object.fromEntries(resources.map((r) => [r.token, r.status]));
    for (const edge of report.edges || []) {
      const a = pos[edge.from];
      const b = pos[edge.to];
      if (!a || !b) continue;
      const isMissing = resStatusByTok[edge.token] === "missing";
      const isSelected =
        state.edgeFilter &&
        (state.edgeFilter.edgeId === edge.id || (!state.edgeFilter.edgeId && state.edgeFilter.token === edge.token));

      let x1, y1, x2, y2, dPath;
      if (edge.kind === "feedback" || a.x > b.x) {
        // Feedback / cycle return arc from right column back to middle column
        x1 = a.x;
        y1 = a.cy + 8;
        x2 = b.x + b.w;
        y2 = b.cy + 6;
        const mx = (x1 + x2) / 2;
        const lift = 28;
        dPath = `M ${x1} ${y1} C ${mx} ${y1 + lift}, ${mx} ${y2 + lift}, ${x2} ${y2}`;
      } else if (edge.kind === "reaction_in") {
        x1 = a.cx;
        y1 = a.y + a.h;
        x2 = b.cx;
        y2 = b.y;
        dPath = `M ${x1} ${y1} C ${x1} ${(y1 + y2) / 2}, ${x2} ${(y1 + y2) / 2}, ${x2} ${y2}`;
      } else {
        x1 = a.x + a.w;
        y1 = a.cy;
        x2 = b.x;
        y2 = b.cy;
        const dx = Math.max(36, (x2 - x1) * 0.48);
        dPath = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
      }

      const stroke = edge.inCycle
        ? "#7a3fa3"
        : isMissing
          ? "#9e3d30"
          : edge.rare
            ? "#b8923f"
            : "#4f6d5c";
      const marker = edge.inCycle
        ? "url(#st-arrow-cycle)"
        : isMissing
          ? "url(#st-arrow-miss)"
          : edge.rare
            ? "url(#st-arrow-rare)"
            : "url(#st-arrow)";
      const dash = isMissing ? `stroke-dasharray="5 4"` : edge.kind === "feedback" ? `stroke-dasharray="6 3"` : "";
      const fromName = state.poolByRef[edge.from]?.name || edge.from.replace(/^res:/, "");
      const toName = state.poolByRef[edge.to]?.name || edge.to.replace(/^res:/, "");
      const midX = (x1 + x2) / 2;
      const midY = (y1 + y2) / 2 - 4;

      parts.push(
        `<g class="st-graph-edge${isSelected ? " is-selected" : ""}" data-edge-id="${esc(edge.id)}" data-edge-token="${esc(edge.token)}" data-edge-label="${esc(edge.label)}" data-edge-from="${esc(fromName)}" data-edge-to="${esc(toName)}">
          <path d="${dPath}" fill="none" stroke="transparent" stroke-width="12"></path>
          <path class="st-edge-path" d="${dPath}" fill="none" stroke="${stroke}" stroke-width="${edge.inCycle ? 2.6 : 2}" ${dash} marker-end="${marker}"></path>
          ${edge.via ? `<text x="${midX}" y="${midY}" text-anchor="middle" font-size="10" font-weight="600" fill="${stroke}">${esc(edge.label)}${edge.rare ? "★" : ""}</text>` : ""}
        </g>`,
      );
    }

    // Piece nodes (Makers + Consumers)
    const drawPieceBox = (n) => {
      const p = pos[n.ref];
      if (!p) return;
      const stroke = n.isCore ? "#b8923f" : n.draft ? "#7a3fa3" : "#2d4a3d";
      const fill = n.isCore ? "#fbf0cf" : n.draft ? "#f4eafc" : "#fffaf0";
      const badge = n.isCore ? "◀核心" : n.draft ? "草稿" : n.role === "relay" ? "中继" : "";
      parts.push(`<g class="st-graph-piece-node" data-piece-ref="${esc(n.ref)}">
        <rect x="${p.x}" y="${p.y}" width="${p.w}" height="${p.h}" rx="5" fill="${fill}" stroke="${stroke}" stroke-width="${n.isCore ? 2.2 : 1.3}" ${n.draft ? 'stroke-dasharray="4 2"' : ""}></rect>
        <rect x="${p.x}" y="${p.y}" width="5" height="${p.h}" rx="2" fill="${esc(n.color || "#2d4a3d")}"></rect>
        <text x="${p.x + 12}" y="${p.y + 18}" font-size="12" font-weight="700" fill="#242830">${esc(n.name)}</text>
        <text x="${p.x + 12}" y="${p.y + 33}" font-size="10" fill="#646854">${esc((n.subtitle || n.kind).slice(0, 14))}</text>
        ${badge ? `<text x="${p.x + p.w - 7}" y="${p.y + 17}" text-anchor="end" font-size="10" font-weight="700" fill="${stroke}">${esc(badge)}</text>` : ""}
      </g>`);
    };
    makers.forEach(drawPieceBox);
    consumers.forEach(drawPieceBox);

    // Resource nodes (middle column)
    for (const r of resources) {
      const p = pos[`res:${r.token}`];
      if (!p) continue;
      const isMissing = r.status === "missing";
      const isSel = state.edgeFilter?.token === r.token;
      const fill = isMissing ? "#f9e7e0" : r.rare ? "#f6ebca" : "#e1efe5";
      const stroke = isMissing ? "#9e3d30" : r.rare ? "#b8923f" : "#26694a";
      const textCol = isMissing ? "#9e3d30" : r.rare ? "#5e440d" : "#1f533a";
      const title = `${r.label}${r.rare ? "★" : ""}${isMissing ? " (缺)" : ""}`;
      parts.push(`<g class="st-graph-res-node${isSel ? " is-selected" : ""}" data-res-token="${esc(r.token)}" data-res-label="${esc(r.label)}">
        <rect x="${p.x}" y="${p.y}" width="${p.w}" height="${p.h}" rx="14" fill="${fill}" stroke="${stroke}" stroke-width="1.4" ${isMissing ? 'stroke-dasharray="4 3"' : ""}></rect>
        <text x="${p.cx}" y="${p.y + 18}" text-anchor="middle" font-size="11" font-weight="700" fill="${textCol}">${esc(title)}</text>
      </g>`);
    }

    // Active reaction nodes (✸)
    for (const rx of activeReactions) {
      const p = pos[`reaction:${rx.id}`];
      if (!p) continue;
      parts.push(`<g class="st-graph-res-node" data-res-token="${esc(rx.requires[0] || rx.name)}" data-res-label="${esc(rx.name)}">
        <rect x="${p.x}" y="${p.y}" width="${p.w}" height="${p.h}" rx="6" fill="#f1e6fa" stroke="#7a3fa3" stroke-width="1.6"></rect>
        <text x="${p.cx}" y="${p.y + 18}" text-anchor="middle" font-size="11" font-weight="700" fill="#5e2a84">✸ ${esc(rx.name)}</text>
      </g>`);
    }

    parts.push("</svg>");
    wrap.innerHTML = parts.join("");
  }

  function renderBuildGraphMobile(report) {
    const wrap = $("st-graph-mobile-wrap");
    if (!wrap) return;
    if (!report || !report.pieces?.length) {
      wrap.innerHTML = `<p style="font-size:12px;color:var(--muted)">添加零件查看联动关系。</p>`;
      return;
    }
    const { makers, resources, consumers, reactions } = report.layout;
    const activeRx = (reactions || []).filter((r) => r.status === "active");
    wrap.innerHTML = `
      <div class="st-mgraph-tier">
        <h4>1 · 制造者 (${makers.length})</h4>
        <div class="st-mgraph-pills">${
          makers.length
            ? makers.map((m) => `<span class="st-mgraph-pill">${esc(m.name)}${m.draft ? " (草稿)" : ""}</span>`).join("")
            : `<span class="st-mgraph-pill">暂无制造者</span>`
        }</div>
      </div>
      <div class="st-mgraph-arrow">↓</div>
      <div class="st-mgraph-tier">
        <h4>2 · 资源 / 条件 (${resources.length}${activeRx.length ? ` · ✸${activeRx.length}` : ""})</h4>
        <div class="st-mgraph-pills">${
          resources.length
            ? resources
                .map((r) => {
                  const cls = [
                    "st-mgraph-pill res",
                    r.rare ? "rare" : "",
                    r.status === "missing" ? "missing" : "",
                    state.edgeFilter?.token === r.token ? "active" : "",
                  ]
                    .filter(Boolean)
                    .join(" ");
                  return `<button type="button" class="${cls}" data-res-token="${esc(r.token)}" data-res-label="${esc(r.label)}">${esc(r.label)}${r.rare ? "★" : ""}${r.status === "missing" ? " (缺)" : ""}</button>`;
                })
                .join("")
            : `<span class="st-mgraph-pill">暂无共享资源</span>`
        }${activeRx.map((rx) => `<span class="st-mgraph-pill">✸ ${esc(rx.name)}</span>`).join("")}</div>
      </div>
      <div class="st-mgraph-arrow">↓</div>
      <div class="st-mgraph-tier">
        <h4>3 · 兑现者 (${consumers.length})</h4>
        <div class="st-mgraph-pills">${
          consumers.length
            ? consumers.map((c) => `<span class="st-mgraph-pill">${esc(c.name)}${c.isCore ? " ◀核心" : ""}${c.draft ? " (草稿)" : ""}</span>`).join("")
            : `<span class="st-mgraph-pill">暂无兑现者</span>`
        }</div>
      </div>
    `;
  }

  function renderBuildGraphView(report) {
    renderRosterSlots();
    renderBuildGraphSvg(report);
    renderBuildGraphMobile(report);

    const islBox = $("st-graph-islands");
    const fixBox = $("st-missing-fixers");
    const diagBox = $("st-diag-grid");
    if (!report) return;

    const d = report.diagnostics;
    if (d.islands?.length) {
      islBox.hidden = false;
      islBox.innerHTML =
        `<strong>⚠ 孤岛（无连线）：</strong>` +
        d.islands.map((i) => `<span class="st-badge warn">${esc(i.piece.name)}</span>`).join("");
    } else {
      islBox.hidden = true;
      islBox.replaceChildren();
    }

    if (d.missingLinks?.length) {
      fixBox.hidden = false;
      fixBox.innerHTML = d.missingLinks
        .map((m) => {
          const needed = m.neededBy.map((p) => p.name).join(" / ");
          const cands = (m.candidates || [])
            .map((c) => {
              const via = (c.providedVia || []).join("/");
              return `<button type="button" class="st-cand-btn" data-add-candidate="${esc(c.ref)}">+ ${esc(c.name)}${via ? ` (${esc(via)})` : ""}</button>`;
            })
            .join("");
          return `<div class="st-missing-row">
            <div class="st-missing-title">缺环：${esc(needed)} 需要〔${esc(m.label)}${m.rare ? "★" : ""}〕 · 池内 ${m.poolSupplyCount} 个可用制造者</div>
            <div class="st-cand-list">${cands || `<span style="font-size:11px;color:var(--muted)">卡池暂无额外制造者</span>`}</div>
          </div>`;
        })
        .join("");
    } else {
      fixBox.hidden = true;
      fixBox.replaceChildren();
    }

    const diagCards = [
      {
        title: "核心",
        text: d.core ? `${d.core.piece.name}（入${d.core.inDegree}/出${d.core.outDegree}）` : "无",
        cls: d.core ? "ok" : "",
      },
      {
        title: "构筑类型",
        text: d.buildType?.summary || "自然型",
        cls: d.buildType?.kind === "engine" ? "warn" : "ok",
      },
      {
        title: "缺环",
        text: d.missingLinks?.length ? `${d.missingLinks.length} 项：${d.missingLinks.map((m) => m.label).join("、")}` : "无缺环 ✓",
        cls: d.missingLinks?.length ? "error" : "ok",
      },
      {
        title: "孤岛",
        text: d.islands?.length ? d.islands.map((i) => i.piece.name).join("、") : "无孤岛 ✓",
        cls: d.islands?.length ? "warn" : "ok",
      },
      {
        title: "铺了没人收",
        text: d.unconsumedProviders?.length
          ? d.unconsumedProviders.slice(0, 3).map((u) => u.label).join("、") + (d.unconsumedProviders.length > 3 ? "…" : "")
          : "全部被消费 ✓",
        cls: "",
      },
      {
        title: "闭环",
        text: d.cycles?.length ? d.cycles.map((c) => c.pathLabel).join("；") : "无",
        cls: d.cycles?.length ? "reaction" : "",
      },
      {
        title: "串联",
        text: d.chains?.length ? d.chains.slice(0, 2).map((c) => c.label).join("；") : "无",
        cls: d.chains?.some((c) => c.engineChain) ? "warn" : "",
      },
      {
        title: "撞车",
        text: d.collisions?.length ? d.collisions.map((c) => c.matchOwner + "·" + c.matchName).join("、") : "未撞车 ✓",
        cls: d.collisions?.length ? "error" : "ok",
      },
    ];
    diagBox.innerHTML = diagCards
      .map((c) => `<dl class="st-diag-card ${c.cls}"><dt>${esc(c.title)}</dt><dd>${esc(c.text)}</dd></dl>`)
      .join("");
  }

  function scheduleBuildGraph(immediate = false) {
    clearTimeout(state.graphTimer);
    const delay = immediate ? 0 : 120;
    state.graphTimer = setTimeout(async () => {
      if (!state.pool) return;
      const seq = ++state.graphSeq;
      try {
        const pack = currentBuildPack();
        const res = await apiJson("/api/studio/build-graph", { method: "POST", body: { pack } });
        if (seq !== state.graphSeq) return;
        state.graphReport = res.report;
        renderBuildGraphView(res.report);
      } catch (err) {
        if (seq !== state.graphSeq) return;
        setStatus("联动图计算失败：" + err.message, "error");
      }
    }, delay);
  }

  function openBuildExportModal() {
    const pack = currentBuildPack();
    const jsonText = JSON.stringify(pack, null, 2) + "\n";
    openModal(
      "导出 build-pack.v1 JSON",
      `<p style="font-size:12px;margin-bottom:8px">可直接传给 <code>game-kit build-graph</code> CLI 或 <code>python3 tools/acceptance/playtest.py --build &lt;file&gt;</code> 复现同一张图和同一场试玩。</p>
      <div class="st-row">
        <button id="st-copy-build" class="st-btn primary sm" type="button">复制 JSON</button>
        <button id="st-dl-build" class="st-btn sm" type="button">下载 build-pack.json</button>
      </div>
      <pre class="st-code">${esc(jsonText)}</pre>`,
    );
    $("st-copy-build").addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(jsonText);
        setStatus("已复制 build-pack JSON。", "ok");
      } catch {
        setStatus("剪贴板受限，请直接下载或复制。", "warn");
      }
    });
    $("st-dl-build").addEventListener("click", () => {
      const blob = new Blob([jsonText], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${(pack.id || "build").replace(/[^A-Za-z0-9_-]/g, "_")}.build-pack.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  }

  function bindBuildCanvasEvents() {
    $("st-build-preset").addEventListener("change", (e) => {
      if (e.target.value) loadBuildPreset(e.target.value);
    });
    $("st-build-sync-cur").addEventListener("click", () => {
      const entry = state.entriesById[state.selectedId];
      if (!entry) return;
      addBuildPiece(`unit:${entry.final}`, `${entry.owner_name} · ${entry.spec.name}`);
    });
    $("st-use-build").addEventListener("change", (e) => {
      state.useBuildTeam = e.target.checked;
      updateRunButtonLabel();
    });
    $("st-build-export").addEventListener("click", openBuildExportModal);
    $("st-build-import").addEventListener("click", () => $("st-build-import-file").click());
    $("st-build-import-file").addEventListener("change", async (e) => {
      const file = e.target.files[0];
      e.target.value = "";
      if (!file) return;
      try {
        const parsed = JSON.parse(await file.text());
        if (parsed.kind !== "build_pack" || !Array.isArray(parsed.pieces)) {
          throw new Error("需要 kind='build_pack' 且包含 pieces 数组");
        }
        state.buildId = parsed.id || "imported";
        state.buildName = parsed.name || "导入构筑";
        state.buildPitch = parsed.pitch || "";
        state.buildPieces = parsed.pieces.map((p) => ({
          ref: typeof p === "string" ? p : p.ref,
          note: typeof p === "string" ? "" : p.note || "",
        }));
        renderRosterSlots();
        scheduleBuildGraph(true);
        setStatus(`已导入构筑：${state.buildName}`, "ok");
      } catch (err) {
        setStatus("导入构筑失败：" + err.message, "error");
      }
    });

    // Pool filter tabs + search + add
    document.querySelectorAll("[data-pool-kind]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("[data-pool-kind]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.poolKindFilter = btn.dataset.poolKind;
        renderPoolPicker($("st-pool-search").value);
      });
    });
    $("st-pool-search").addEventListener("input", (e) => renderPoolPicker(e.target.value));
    $("st-pool-add").addEventListener("click", () => {
      const ref = $("st-pool-select").value;
      if (ref) addBuildPiece(ref);
    });

    // Roster slot click (load unit into left editor) & remove button
    const onRemoveOrSelect = (e) => {
      const rmBtn = e.target.closest("[data-remove-ref]");
      if (rmBtn) {
        e.stopPropagation();
        removeBuildPiece(rmBtn.dataset.removeRef);
        return;
      }
      const slot = e.target.closest("[data-slot-ref]");
      if (slot && slot.dataset.slotRef.startsWith("unit:")) {
        const sid = `sig:${slot.dataset.slotRef.slice(5)}`;
        if (state.entriesById[sid]) selectMechanic(sid);
      }
    };
    $("st-roster-slots").addEventListener("click", onRemoveOrSelect);
    $("st-extras-strip").addEventListener("click", onRemoveOrSelect);

    // Missing-link candidate one-click add
    $("st-missing-fixers").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-add-candidate]");
      if (!btn) return;
      addBuildPiece(btn.dataset.addCandidate);
    });

    // Click edge / resource / piece inside SVG or mobile graph
    const onGraphClick = (e) => {
      const edgeEl = e.target.closest("[data-edge-token]");
      if (edgeEl) {
        const token = edgeEl.dataset.edgeToken;
        const label = edgeEl.dataset.edgeLabel || token;
        const from = edgeEl.dataset.edgeFrom || "";
        const to = edgeEl.dataset.edgeTo || "";
        selectEdgeFilter({
          edgeId: edgeEl.dataset.edgeId,
          token,
          label,
          desc: `${from} → ${to}`,
          pieceNames: [from, to].filter(Boolean),
        });
        return;
      }
      const resEl = e.target.closest("[data-res-token]");
      if (resEl) {
        const token = resEl.dataset.resToken;
        const label = resEl.dataset.resLabel || token;
        const rnode = (state.graphReport?.nodes?.resources || []).find((r) => r.token === token);
        const names = [
          ...(rnode?.providers || []).map((p) => p.name),
          ...(rnode?.consumers || []).map((p) => p.name),
        ];
        selectEdgeFilter({
          edgeId: "",
          token,
          label,
          desc: "资源相关产出与消费事件",
          pieceNames: names,
        });
        return;
      }
      const pieceEl = e.target.closest("[data-piece-ref]");
      if (pieceEl && pieceEl.dataset.pieceRef.startsWith("unit:")) {
        const sid = `sig:${pieceEl.dataset.pieceRef.slice(5)}`;
        if (state.entriesById[sid]) selectMechanic(sid);
      }
    };
    $("st-graph-svg-wrap").addEventListener("click", onGraphClick);
    $("st-graph-mobile-wrap").addEventListener("click", onGraphClick);

    // Edge filter bar actions
    $("st-edge-filter-clear").addEventListener("click", () => {
      state.edgeFilter = null;
      updateEdgeFilterBar();
      renderBuildGraphView(state.graphReport);
      const run = activeRun();
      if (run) renderTrace(run);
    });
    $("st-edge-filter-run").addEventListener("click", () => {
      runPlaytest(false);
    });
  }

  // ------------------------------------------------------------------ Phase 3: Effect-level FX Picker & FX Studio Bridge
  function currentOwnerElementType() {
    const entry = state.entriesById[state.selectedId];
    return (entry?.types && entry.types[0]) || "FIRE";
  }

  function buildFxStudioDeepLink(recipeId, effectIndex) {
    const base = (state.fxStudioUrl || "http://127.0.0.1:4173").replace(/\/+$/, "");
    const params = new URLSearchParams();
    if (recipeId) params.set("recipe", recipeId);
    params.set("type", currentOwnerElementType());
    params.set("picker", "1");
    params.set("slot", String(effectIndex));
    params.set("returnTo", location.href);
    return `${base}/?${params.toString()}`;
  }

  function applySelectedFxToEffect(effectIndex, recipeId) {
    if (!state.spec || !Array.isArray(state.spec.effects)) return;
    const eff = state.spec.effects[effectIndex];
    if (!eff) return;
    eff.fx = recipeId;
    renderEditor();
    onSpecMutated();
    setStatus(`已为第 ${effectIndex + 1} 个效果绑定特效配方「${recipeId}」，点「试玩对照」即可在靶场回放中看到。`, "ok");
  }

  function openFxPickerModal(effectIndex) {
    if (!state.spec || !state.spec.effects?.[effectIndex]) return;
    const eff = state.spec.effects[effectIndex];
    const currentFx = eff.fx || "";
    const elType = currentOwnerElementType();
    let catFilter = "category";

    openModal(
      `选择特效配方 · 效果 #${effectIndex + 1} (${eff.do})`,
      `<div class="st-fxp-controls">
        <div class="st-row-nowrap">
          <input id="st-fxp-search" class="st-input st-grow" type="search" placeholder="搜索配方 ID / 继承基类 / 形状（如 execute, control, slash, quake）">
          <a id="st-fxp-open-studio" class="st-btn sm primary" target="_blank" rel="noopener" href="${esc(buildFxStudioDeepLink(currentFx || "cat.burst", effectIndex))}">↗ 打开 FX Studio 编辑</a>
        </div>
        <div class="st-row" role="tablist" aria-label="特效配方分类">
          <button type="button" class="st-chip active" data-fxp-cat="category">分类 cat.* (推荐)</button>
          <button type="button" class="st-chip" data-fxp-cat="core">基础动作</button>
          <button type="button" class="st-chip" data-fxp-cat="skill">专属技能</button>
          <button type="button" class="st-chip" data-fxp-cat="all">全部 (${state.fxCatalog.length})</button>
        </div>
      </div>
      <div id="st-fxp-grid" class="st-fxp-grid"></div>`,
    );

    const renderGrid = () => {
      const q = ($("st-fxp-search")?.value || "").trim().toLowerCase();
      const list = (state.fxCatalog || []).filter((r) => {
        if (!q && catFilter !== "all" && r.category !== catFilter) return false;
        if (!q) return true;
        const hay = `${r.id} ${r.extends || ""} ${r.note || ""} ${(r.shapes || []).join(" ")}`.toLowerCase();
        return hay.includes(q);
      });
      const shown = list.slice(0, 60);
      const grid = $("st-fxp-grid");
      if (!grid) return;
      grid.innerHTML = shown
        .map((r) => {
          const isCur = r.id === currentFx;
          const thumbSrc = r.prebuilt
            ? `/api/studio/fx-thumbnail?recipe=${encodeURIComponent(r.id)}`
            : `/api/studio/fx-thumbnail?recipe=${encodeURIComponent(r.base || r.id)}`;
          const metaParts = [];
          if (r.extends) metaParts.push(`继承 ${r.extends}`);
          if (r.shapes?.length) metaParts.push(r.shapes.slice(0, 3).join(", "));
          const studioHref = buildFxStudioDeepLink(r.id, effectIndex);
          return `<div class="st-fxp-card${isCur ? " is-current" : ""}">
            <img loading="lazy" src="${esc(thumbSrc)}" alt="${esc(r.id)}">
            <div class="st-fxp-card-head">
              <strong>${esc(r.id)}</strong>
              <span class="st-badge">${esc(r.pack)}</span>
            </div>
            <div class="st-fxp-card-meta">${esc(metaParts.join(" · ") || `${r.layers} 层`)}</div>
            <div class="st-fxp-card-actions">
              <button type="button" class="st-btn sm primary st-grow" data-pick-fx="${esc(r.id)}">${isCur ? "✓ 已绑定" : "选用此配方"}</button>
              <a class="st-btn sm" target="_blank" rel="noopener" href="${esc(studioHref)}" title="在 FX Studio 打开微调">↗ Studio</a>
            </div>
          </div>`;
        })
        .join("") || `<p style="font-size:12px;color:var(--muted)">没有匹配的特效配方。</p>`;

      grid.querySelectorAll("[data-pick-fx]").forEach((btn) => {
        btn.addEventListener("click", () => {
          applySelectedFxToEffect(effectIndex, btn.dataset.pickFx);
          closeModal();
        });
      });
    };

    $("st-fxp-search").addEventListener("input", renderGrid);
    $("st-modal-body")
      .querySelectorAll("[data-fxp-cat]")
      .forEach((btn) => {
        btn.addEventListener("click", () => {
          $("st-modal-body")
            .querySelectorAll("[data-fxp-cat]")
            .forEach((b) => b.classList.remove("active"));
          btn.classList.add("active");
          catFilter = btn.dataset.fxpCat;
          renderGrid();
        });
      });
    renderGrid();
    // Avoid unused elType lint notice
    void elType;
  }

  // Listen for FX Studio deep-link postMessage return (`game-kit:fx-selected`)
  window.addEventListener("message", (ev) => {
    const msg = ev.data;
    if (!msg || msg.type !== "game-kit:fx-selected" || !msg.recipeId) return;
    const slot = msg.slot !== null && msg.slot !== undefined ? parseInt(String(msg.slot), 10) : 0;
    const idx = Number.isInteger(slot) && slot >= 0 ? slot : 0;
    applySelectedFxToEffect(idx, String(msg.recipeId));
  });

  // ------------------------------------------------------------------ Init
  async function init() {
    bindEvents();
    try {
      const [vocab, catalog, propRes, packRes, poolRes, fxCatRes] = await Promise.all([
        apiJson("/api/studio/vocab"),
        apiJson("/api/studio/specs"),
        apiJson("/api/studio/proposals").catch(() => ({ proposals: [] })),
        apiJson("/api/animation/pack").catch(() => null),
        apiJson("/api/studio/pool").catch(() => null),
        apiJson("/api/studio/fx-catalog").catch(() => null),
      ]);
      state.vocab = vocab;
      state.entries = catalog.entries || [];
      state.entriesById = Object.fromEntries(state.entries.map((e) => [e.id, e]));
      state.fxRecipes = catalog.fx_recipes || [];
      state.fxCatalog = fxCatRes?.recipes || [];
      if (fxCatRes?.fx_studio_url) state.fxStudioUrl = fxCatRes.fx_studio_url;
      state.opponents = catalog.opponents || [];
      state.quickAllies = catalog.quick_allies || [];
      state.proposals = propRes.proposals || [];
      $("st-proposals-count").textContent = String(state.proposals.length);
      if (packRes && window.PokeBattle?.mergePacks) {
        state.pack = window.PokeBattle.mergePacks(packRes);
      }

      if (poolRes?.pool) {
        state.pool = poolRes.pool;
        state.poolByRef = Object.fromEntries((poolRes.pool.pieces || []).map((p) => [p.ref, p]));
        state.presets = poolRes.presets || [];
        const pCount = poolRes.pool.pieces?.length || 0;
        $("st-pool-count").textContent = `全卡池 ${pCount} 零件 · ${poolRes.pool.reactions?.length || 0} 反应`;
        $("st-build-preset").innerHTML =
          `<option value="">载入示例构筑…</option>` +
          state.presets.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("");
        renderPoolPicker("");
      }

      populateStaticSelects();
      renderSpecList("");

      const qs = new URLSearchParams(location.search);
      const customStudioUrl = qs.get("fxStudio");
      if (customStudioUrl && /^https?:\/\//i.test(customStudioUrl)) {
        state.fxStudioUrl = customStudioUrl;
      }
      const askSig = qs.get("sig");
      const defaultId =
        (askSig && (state.entriesById[askSig] ? askSig : state.entriesById["sig:" + askSig] ? "sig:" + askSig : null)) ||
        (state.entriesById["sig:68"] ? "sig:68" : state.entries[0]?.id);
      if (defaultId) selectMechanic(defaultId);

      // Apply FX returned via URL query (?fxRecipe=...&fxSlot=...)
      const retFx = qs.get("fxRecipe");
      if (retFx && state.spec?.effects?.length) {
        const retSlot = Math.max(0, Math.min(state.spec.effects.length - 1, parseInt(qs.get("fxSlot") || "0", 10) || 0));
        applySelectedFxToEffect(retSlot, retFx);
      }

      // Initialize Build Canvas with preset (or 6-unit default containing selected unit)
      const askPreset = qs.get("preset");
      if (askPreset && state.presets.some((p) => p.id === askPreset)) {
        $("st-build-preset").value = askPreset;
        loadBuildPreset(askPreset);
      } else if (state.presets.length > 0) {
        $("st-build-preset").value = state.presets[0].id;
        loadBuildPreset(state.presets[0].id);
      }
    } catch (err) {
      setStatus("初始化失败：" + err.message, "error");
    }
  }

  window.addEventListener("DOMContentLoaded", init);
})();
