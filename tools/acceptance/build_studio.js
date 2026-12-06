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

      // Optional FX recipe ID field
      const fxRow = document.createElement("div");
      fxRow.className = "st-fx-row";
      const fxLbl = document.createElement("label");
      fxLbl.textContent = "✦ FX 配方";
      const fxInput = document.createElement("input");
      fxInput.setAttribute("list", "st-fx-datalist");
      fxInput.placeholder = edef?.default_fx ? `默认 ${edef.default_fx}（可留空）` : "可选：输入 game-kit 特效配方 ID";
      fxInput.value = eff.fx || "";
      fxInput.addEventListener("change", () => {
        const v = fxInput.value.trim();
        if (v) eff.fx = v;
        else delete eff.fx;
        onSpecMutated();
      });
      fxRow.append(fxLbl, fxInput);
      card.appendChild(fxRow);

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
    if (varScript?.moments?.[state.selectedId]?.fx) {
      pills.push(`<span class="st-badge reaction">✦ FX ${esc(varScript.moments[state.selectedId].fx)}</span>`);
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

  function filterTraceRows(rows) {
    const focusKey = state.selectedId;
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
      allies: state.selectedAllies,
      opponent,
      compare: "baseline",
      focus: [state.spec.id],
      include_script: true,
    };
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

    // Allies chips
    $("st-allies-chips").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-ally]");
      if (!btn) return;
      const fid = Number(btn.dataset.ally);
      const idx = state.selectedAllies.indexOf(fid);
      if (idx >= 0) state.selectedAllies.splice(idx, 1);
      else if (state.selectedAllies.length < 5) state.selectedAllies.push(fid);
      renderAllyChips();
    });
    $("st-clear-allies").addEventListener("click", () => {
      state.selectedAllies = [];
      renderAllyChips();
    });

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

  // ------------------------------------------------------------------ Init
  async function init() {
    bindEvents();
    try {
      const [vocab, catalog, propRes, packRes] = await Promise.all([
        apiJson("/api/studio/vocab"),
        apiJson("/api/studio/specs"),
        apiJson("/api/studio/proposals").catch(() => ({ proposals: [] })),
        apiJson("/api/animation/pack").catch(() => null),
      ]);
      state.vocab = vocab;
      state.entries = catalog.entries || [];
      state.entriesById = Object.fromEntries(state.entries.map((e) => [e.id, e]));
      state.fxRecipes = catalog.fx_recipes || [];
      state.opponents = catalog.opponents || [];
      state.quickAllies = catalog.quick_allies || [];
      state.proposals = propRes.proposals || [];
      $("st-proposals-count").textContent = String(state.proposals.length);
      if (packRes && window.PokeBattle?.mergePacks) {
        state.pack = window.PokeBattle.mergePacks(packRes);
      }

      populateStaticSelects();
      renderSpecList("");

      const qs = new URLSearchParams(location.search);
      const askSig = qs.get("sig");
      const defaultId =
        (askSig && (state.entriesById[askSig] ? askSig : state.entriesById["sig:" + askSig] ? "sig:" + askSig : null)) ||
        (state.entriesById["sig:68"] ? "sig:68" : state.entries[0]?.id);
      if (defaultId) selectMechanic(defaultId);
    } catch (err) {
      setStatus("初始化失败：" + err.message, "error");
    }
  }

  window.addEventListener("DOMContentLoaded", init);
})();
