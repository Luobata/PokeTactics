/* PokeTactics Gameplay & Build Studio (Phase 4)
 * - Unified custom searchable/grouped picker & responsive modal/bottom-drawer (game-kit v0.2.0)
 * - Visual building-block effect editor + Build Canvas with target stars
 * - Real-shop/economy fixed-seed Monte Carlo feasibility & bottleneck diagnostics
 * - Progressive 3-stage build planner (Early / Mid / Final) with per-stage synergy graph & core picks
 * - Async strength simulation vs real bot stage rosters + 3-stage curve + click-to-replay modal
 * - Deterministic baseline vs modified BattleRenderer target range & trigger/miss trace diagnostics */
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

  const TRIGGER_GROUP_ZH = {
    on_cast: { group: "cast", label: "施法 / 命中触发" },
    on_hit: { group: "cast", label: "施法 / 命中触发" },
    on_basic: { group: "cast", label: "施法 / 命中触发" },
    on_kill: { group: "cast", label: "施法 / 命中触发" },
    on_damaged: { group: "defense", label: "承伤 / 防守触发" },
    on_ally_low: { group: "defense", label: "承伤 / 防守触发" },
    on_death: { group: "defense", label: "承伤 / 防守触发" },
    guardian: { group: "defense", label: "承伤 / 防守触发" },
    passive: { group: "passive", label: "常驻 / 被动触发" },
    on_start: { group: "passive", label: "常驻 / 被动触发" },
    periodic: { group: "passive", label: "常驻 / 被动触发" },
  };

  const WEATHER_ZH = {
    rain: "☂ 雨天",
    sun: "☀ 晴天",
    sand: "≋ 沙暴",
    snow: "❄ 暴雪",
    storm: "ϟ 雷暴",
  };

  const TERRAIN_ZH = {
    plain: "平原",
    highland: "高地",
    mana_spring: "灵泉",
    brambles: "荆棘",
    sanctum: "圣殿",
    swamp: "沼泽",
    embers: "余烬",
  };

  const STAGE_LABEL_ZH = {
    early: "前期",
    mid: "中期",
    final: "成型",
  };

  const FALLBACK_TOKEN_ZH = {
    "层:burn": { label: "灼烧", color: "#ff8a3c" },
    "层:toxin": { label: "剧毒", color: "#b56ae0" },
    "层:shock": { label: "感电", color: "#d4a61e" },
    "层:frost": { label: "寒霜", color: "#4aa6cf" },
    burn: { label: "灼烧", color: "#ff8a3c" },
    toxin: { label: "剧毒", color: "#b56ae0" },
    shock: { label: "感电", color: "#d4a61e" },
    frost: { label: "寒霜", color: "#4aa6cf" },
  };

  const state = {
    vocab: null,
    entries: [],
    entriesById: {},
    fxRecipes: [],
    fxCatalog: [],
    fxStudioUrl: "http://127.0.0.1:4173",
    opponents: [],
    opponentValue: "bot:final",
    opponentArchetypes: [],
    stageDefs: {},
    quickAllies: [],
    proposals: [],
    pack: null,
    selectedId: null,
    spec: null,
    validation: null,
    propKind: "effect",
    selectedAllies: [],
    // Custom picker handles
    pickers: {
      spec: null,
      trigger: null,
      preset: null,
      opponent: null,
      simOpp: null,
      activeModal: null,
      poolDialog: null,
    },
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
    buildId: "wall_slam_6",
    buildName: "钉墙推阵（6人）",
    buildPitch: "",
    buildPieces: [],
    useBuildTeam: true,
    graphReport: null,
    graphTimer: null,
    graphSeq: 0,
    edgeFilter: null,
    // Phase 4: Feasibility, Staged Progression & Strength Sim
    feasReport: null,
    feasTargetRound: 20,
    feasTimer: null,
    feasSeq: 0,
    stagesReport: null,
    activeStageId: "early",
    customStages: {},
    stagesTimer: null,
    stagesSeq: 0,
    simScope: "all",
    simOpponentFilter: "all",
    simCount: 18,
    simRunning: false,
    simPollSeq: 0,
    simPollTimer: null,
    simResult: null,
    simActiveStage: "final",
    simMatchFilter: "all",
  };

  function getPickerApi() {
    return window.GameKitStudioPicker || null;
  }

  function setStatus(msg, tone = "") {
    const el = $("st-status");
    if (!el) return;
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

  // ------------------------------------------------------------------ Token & Label Helpers (ZERO raw IDs)
  function tokenDictionary() {
    return {
      ...FALLBACK_TOKEN_ZH,
      ...(state.vocab?.tokens || {}),
      ...(state.pool?.tokens || {}),
    };
  }

  function resolveToken(rawToken) {
    const dict = tokenDictionary();
    const api = getPickerApi();
    if (api && typeof api.resolvePickerTokenLabel === "function") {
      const resolved = api.resolvePickerTokenLabel(rawToken, dict);
      if (resolved && resolved.label) return resolved;
    }
    const raw = String(rawToken || "").trim();
    if (dict[raw]?.label) return { label: dict[raw].label, color: dict[raw].color, rare: Boolean(dict[raw].rare) };
    const alts = raw.split("|").map((s) => s.trim()).filter(Boolean);
    if (alts.length > 1) {
      return {
        label: alts.map((a) => dict[a]?.label || a.replace(/^层:/, "")).join(" / "),
        color: dict[alts[0]]?.color,
        rare: alts.some((a) => dict[a]?.rare),
      };
    }
    return { label: raw.replace(/^层:/, ""), color: dict[raw]?.color, rare: Boolean(dict[raw]?.rare) };
  }

  function tokenBadges(tokens, kind) {
    const out = [];
    const seen = new Set();
    for (const tok of tokens || []) {
      const info = resolveToken(tok);
      if (!info.label || seen.has(info.label)) continue;
      seen.add(info.label);
      out.push({
        text: info.label + (info.rare ? "★" : ""),
        tone: info.rare && kind === "need" ? "rare" : kind === "provide" ? "provide" : "need",
        color: info.color,
      });
    }
    return out;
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

  function isRareRef(ref) {
    return Boolean(state.poolByRef[ref]?.meta?.rare);
  }

  function defaultStarForRef(ref) {
    return isRareRef(ref) ? 1 : 2;
  }

  function unitCostForRef(ref) {
    return Number(state.poolByRef[ref]?.cost || 1);
  }

  // ------------------------------------------------------------------ Picker Item Builders
  function buildSpecPickerItems() {
    return state.entries.map((e) => {
      const poolUnit = state.poolByRef[`unit:${e.final}`];
      const meta = poolUnit?.meta || {};
      const typeBadges = (meta.types_zh || []).map((tz, i) => ({
        text: tz,
        tone: "type",
        color: (meta.type_colors && meta.type_colors[i]) || e.axis_color,
      }));
      if (meta.role_zh) typeBadges.push({ text: meta.role_zh, tone: "neutral" });
      const metaBadges = [{ text: e.keyword_name, tone: "neutral", color: e.axis_color }];
      if (e.spec.conditions?.length) metaBadges.push({ text: "★ 条件联动", tone: "rare" });
      if (meta.rare) metaBadges.push({ text: "传说", tone: "reaction" });
      return {
        value: e.id,
        label: `${e.owner_name} · ${e.spec.name}`,
        subtitle: `#${String(e.final).padStart(3, "0")} · ${e.spec.text?.rendered || e.spec.idea || ""}`,
        group: meta.axis || e.keyword || "default",
        groupLabel: meta.axis_name ? `${meta.axis_name}系` : e.keyword_name,
        avatarUrl: e.sprite,
        pixelAvatar: true,
        accentColor: e.axis_color || "#2d4a3d",
        costLabel: `${e.cost}费`,
        costTier: e.cost,
        typeBadges,
        provides: poolUnit ? tokenBadges(poolUnit.provides, "provide").slice(0, 4) : [],
        needs: poolUnit ? tokenBadges(poolUnit.needs, "need").slice(0, 3) : [],
        metaBadges,
        searchText: `${e.final} ${e.id} ${e.owner_name} ${e.spec.name} ${e.keyword_name} ${e.keyword} ${(meta.types_zh || []).join(" ")}`,
      };
    });
  }

  function buildTriggerPickerItems() {
    return Object.entries(state.vocab?.triggers || {}).map(([k, d]) => {
      const grp = TRIGGER_GROUP_ZH[k] || { group: "other", label: "其他触发" };
      return {
        value: k,
        label: d.label,
        subtitle: d.description || d.text || "",
        group: grp.group,
        groupLabel: grp.label,
        iconText: "触",
        accentColor: grp.group === "defense" ? "#5a7ea3" : grp.group === "passive" ? "#7a3fa3" : "#2d4a3d",
        metaBadges: d.params && Object.keys(d.params).length ? [{ text: "含参数", tone: "neutral" }] : [],
        searchText: `${k} ${d.label} ${d.text || ""} ${d.description || ""}`,
      };
    });
  }

  function buildConditionPickerItems() {
    const entries = Object.entries(state.vocab?.conditions || {}).sort((a, b) => {
      const ra = a[1].rare ? 0 : 1;
      const rb = b[1].rare ? 0 : 1;
      return ra - rb || a[0].localeCompare(b[0]);
    });
    return entries.map(([k, d]) => {
      const metaBadges = [];
      if (d.rare) metaBadges.push({ text: "★ 稀有联动", tone: "rare" });
      if (typeof d.supply_count === "number" && d.supply_count > 0) {
        metaBadges.push({ text: `池内 ${d.supply_count} 制造者`, tone: "ok" });
      }
      const needs = (d.needs_tokens || d.tokens || []).length
        ? tokenBadges(d.needs_tokens || d.tokens, "need")
        : [];
      return {
        value: k,
        label: (d.rare ? "★ " : "") + d.label,
        subtitle: d.description + (d.providers?.length ? `（例：${d.providers.slice(0, 4).join("、")}）` : ""),
        group: d.rare ? "rare" : "common",
        groupLabel: d.rare ? "★ 稀有联动条件" : "常规条件",
        iconText: d.rare ? "★" : "条",
        accentColor: d.rare ? "#b8923f" : "#4f6d5c",
        needs,
        metaBadges,
        searchText: `${k} ${d.label} ${d.text || ""} ${d.description || ""} ${(d.providers || []).join(" ")}`,
      };
    });
  }

  function buildEffectPickerItems(extraProposalKey = "") {
    const out = [];
    if (extraProposalKey && !Object.prototype.hasOwnProperty.call(state.vocab?.effects || {}, extraProposalKey)) {
      const prop = (state.spec?.proposals || []).find((p) => p.kind === "effect" && p.key === extraProposalKey);
      out.push({
        value: extraProposalKey,
        label: `★ 提案：${prop?.label || extraProposalKey}`,
        subtitle: prop?.description || "词表外提案效果（暂不可试玩）",
        group: "proposal",
        groupLabel: "提案积木",
        iconText: "提",
        accentColor: "#b8923f",
        metaBadges: [{ text: "提案", tone: "warn" }],
        searchText: extraProposalKey,
      });
    }
    const catColors = {
      damage: "#c04d3c",
      control: "#7a3fa3",
      mark: "#d47d2a",
      debuff: "#9b59b6",
      displacement: "#b8923f",
      field: "#4f7a58",
      defense: "#3b82a6",
      resource: "#d4a61e",
      tempo: "#2d8a8a",
      passive: "#5f6e64",
    };
    for (const [k, d] of Object.entries(state.vocab?.effects || {})) {
      const cat = d.category || "damage";
      const provs = (d.provides_tokens || []).length ? tokenBadges(d.provides_tokens, "provide") : [];
      out.push({
        value: k,
        label: d.label,
        subtitle: d.description || d.text || "",
        group: cat,
        groupLabel: CATEGORY_ZH[cat] || cat,
        iconText: (CATEGORY_ZH[cat] || "效").slice(0, 1),
        accentColor: catColors[cat] || "#2d4a3d",
        provides: provs,
        metaBadges: d.default_fx ? [{ text: `默认特效`, tone: "neutral" }] : [],
        searchText: `${k} ${d.label} ${d.text || ""} ${d.description || ""} ${CATEGORY_ZH[cat] || ""}`,
      });
    }
    return out;
  }

  function buildSelectorPickerItems() {
    const out = [];
    for (const [k, s] of Object.entries(state.vocab?.selectors || {})) {
      const grp = typeof s === "object" ? s.group || "enemy" : "enemy";
      const lbl = typeof s === "object" ? s.label : s;
      const desc = typeof s === "object" ? s.description || "" : "";
      out.push({
        value: k,
        label: lbl,
        subtitle: desc,
        group: grp,
        groupLabel: SEL_GROUP_ZH[grp] || grp,
        iconText: (SEL_GROUP_ZH[grp] || "标").slice(0, 1),
        accentColor: grp === "ally" ? "#26694a" : grp === "self" ? "#3b82a6" : grp === "enemy" ? "#b83227" : "#7a6638",
        searchText: `${k} ${lbl} ${desc} ${SEL_GROUP_ZH[grp] || ""}`,
      });
    }
    return out;
  }

  function buildPresetPickerItems() {
    return (state.presets || []).map((p) => {
      const uCount = (p.pieces || []).filter((x) => (typeof x === "string" ? x : x.ref).startsWith("unit:")).length;
      const firstRef = (p.pieces || []).map((x) => (typeof x === "string" ? x : x.ref)).find((r) => r.startsWith("unit:"));
      const sprite = firstRef ? state.poolByRef[firstRef]?.sprite : undefined;
      return {
        value: p.id,
        label: p.name,
        subtitle: p.pitch || "",
        group: "preset",
        groupLabel: "示例构筑预设",
        avatarUrl: sprite,
        pixelAvatar: true,
        iconText: "阵",
        accentColor: "#2d4a3d",
        costLabel: `${uCount}人`,
        searchText: `${p.id} ${p.name} ${p.pitch || ""}`,
      };
    });
  }

  function buildPoolPickerItems(opts = {}) {
    const { maxCost = null, alreadyRefs = null } = opts;
    const pieces = state.pool?.pieces || [];
    const kindOrder = { unit: 0, technique: 1, item: 2 };
    const sorted = [...pieces].sort((a, b) => {
      const ka = kindOrder[a.kind] ?? 9;
      const kb = kindOrder[b.kind] ?? 9;
      if (ka !== kb) return ka - kb;
      return (a.cost || 0) - (b.cost || 0) || a.name.localeCompare(b.name, "zh-CN");
    });

    return sorted.map((p) => {
      const meta = p.meta || {};
      const typeBadges = [];
      const metaBadges = [];
      let group = p.kind;
      let groupLabel = p.kind === "unit" ? "角色" : p.kind === "technique" ? "学习机" : "机制装备";
      let avatarUrl;
      let iconText;
      let costLabel;
      let costTier;

      if (p.kind === "unit") {
        avatarUrl = p.sprite;
        costLabel = `${p.cost}费`;
        costTier = Number(p.cost) || 1;
        (meta.types_zh || []).forEach((tz, i) => {
          typeBadges.push({ text: tz, tone: "type", color: (meta.type_colors && meta.type_colors[i]) || p.color });
        });
        if (meta.role_zh) typeBadges.push({ text: meta.role_zh, tone: "neutral" });
        if (meta.keyword_name) metaBadges.push({ text: meta.keyword_name, tone: "neutral", color: p.color });
        if (meta.rare) metaBadges.push({ text: "传说·限1★", tone: "reaction" });
        if (maxCost != null && Number(p.cost || 1) > maxCost) {
          metaBadges.push({ text: `高于本阶段推荐≤${maxCost}费`, tone: "warn" });
        }
      } else if (p.kind === "technique") {
        iconText = "技";
        costLabel = `${p.cost || 2}费`;
        costTier = 2;
        if (meta.category_zh) typeBadges.push({ text: meta.category_zh, tone: "type", color: p.color });
        if (meta.keyword_name) metaBadges.push({ text: meta.keyword_name, tone: "neutral", color: p.color });
      } else {
        iconText = meta.treasure ? "秘" : "装";
        costLabel = meta.treasure ? "秘宝" : "装备";
        costTier = meta.treasure ? 4 : 2;
        if (meta.category_zh) typeBadges.push({ text: meta.category_zh, tone: meta.treasure ? "rare" : "type", color: p.color });
      }

      const provBadges = tokenBadges(p.provides, "provide");
      const needBadges = tokenBadges(p.needs, "need");
      const inSet = alreadyRefs ? alreadyRefs.has(p.ref) : state.buildPieces.some((x) => x.ref === p.ref);
      if (inSet) metaBadges.unshift({ text: "已在阵容", tone: "ok" });

      const searchParts = [
        p.name,
        p.subtitle || "",
        meta.axis_name || "",
        meta.keyword_name || "",
        meta.role_zh || "",
        meta.category_zh || "",
        ...(meta.types_zh || []),
        ...provBadges.map((b) => b.text),
        ...needBadges.map((b) => b.text),
        p.cost ? `${p.cost}费` : "",
      ];

      return {
        value: p.ref,
        label: p.name,
        subtitle: p.subtitle || "",
        group,
        groupLabel,
        avatarUrl,
        pixelAvatar: p.kind === "unit",
        iconText,
        accentColor: p.color || "#2d4a3d",
        costLabel,
        costTier,
        typeBadges,
        provides: provBadges,
        needs: needBadges,
        metaBadges,
        searchText: searchParts.join(" "),
      };
    });
  }

  function buildOpponentPickerItems() {
    return (state.opponents || []).map((o) => {
      const grp = o.group || (String(o.id).startsWith("bot:") ? "stage_bot" : String(o.id).startsWith("preset:") ? "stress_preset" : "basic");
      const grpLabel =
        o.group_label ||
        (grp === "stage_bot"
          ? "同阶段真实机器人（推荐 · 与强度模拟一致）"
          : grp === "stress_preset"
            ? "压力测试（全 3★ 预设）"
            : "基础测试靶子");
      const metaBadges = [];
      if (o.default) metaBadges.push({ text: "默认推荐", tone: "ok" });
      if (grp === "stress_preset") metaBadges.push({ text: "全 3★ 压测", tone: "warn" });
      if (grp === "stage_bot") metaBadges.push({ text: "与强度模拟对齐", tone: "provide" });
      return {
        value: o.id,
        label: o.label,
        subtitle: o.description || "",
        group: grp,
        groupLabel: grpLabel,
        iconText: grp === "stage_bot" ? "机" : grp === "stress_preset" ? "压" : "靶",
        accentColor: grp === "stage_bot" ? "#26694a" : grp === "stress_preset" ? "#b83227" : "#4f6d5c",
        metaBadges,
        searchText: `${o.id} ${o.label} ${o.description || ""} ${grpLabel}`,
      };
    });
  }

  function buildSimOppPickerItems() {
    const list = state.opponentArchetypes?.length
      ? state.opponentArchetypes
      : [{ id: "all", label: "同阶段代表机器人（综合）", subtitle: "覆盖全部流派", group: "mixed", groupLabel: "综合基准" }];
    return list.map((a) => ({
      value: a.id,
      label: a.label,
      subtitle: a.subtitle || "",
      group: a.group || "archetype",
      groupLabel: a.groupLabel || "流派",
      iconText: a.id === "all" ? "全" : a.id === "reroll" ? "刷" : a.id === "carry" ? "核" : a.id === "wide" ? "高" : "快",
      accentColor: a.id === "all" ? "#2d4a3d" : a.id === "aggressive" ? "#b83227" : "#b8923f",
      searchText: `${a.id} ${a.label} ${a.subtitle || ""}`,
    }));
  }

  // ------------------------------------------------------------------ Unified Modal Helper (game-kit StudioModal)
  function closeActiveModal() {
    if (state.pickers.activeModal) {
      state.pickers.activeModal.close();
      state.pickers.activeModal = null;
    }
  }

  function openUnifiedModal(opts) {
    closeActiveModal();
    const api = getPickerApi();
    if (!api || typeof api.openStudioModal !== "function") {
      setStatus("弹窗组件未加载，请刷新页面。", "error");
      return null;
    }
    const handle = api.openStudioModal({
      title: opts.title,
      subtitle: opts.subtitle,
      size: opts.size || "md",
      triggerEl: opts.triggerEl || null,
      renderBody: (body, close) => {
        if (typeof opts.renderBody === "function") {
          opts.renderBody(body, close);
        } else if (typeof opts.html === "string") {
          body.innerHTML = opts.html;
        }
      },
      onClose: () => {
        if (state.pickers.activeModal === handle) state.pickers.activeModal = null;
        if (typeof opts.onClose === "function") opts.onClose();
      },
    });
    state.pickers.activeModal = handle;
    return handle;
  }

  // ------------------------------------------------------------------ Mount Static Pickers
  function mountTopPickers() {
    const api = getPickerApi();
    if (!api) return;

    // 1. Spec picker (#st-spec-picker)
    const specItems = buildSpecPickerItems();
    if (state.pickers.spec) state.pickers.spec.destroy();
    state.pickers.spec = api.mountStudioPickerField($("st-spec-picker"), {
      title: "选择专属机制（73 位角色）",
      subtitle: "支持搜索角色名、机制名、属性、费用或「提供 / 需要」中文标签",
      items: specItems,
      value: state.selectedId,
      placeholder: "选择专属机制…",
      searchPlaceholder: "搜索角色名 / 机制名 / 岩墙 / 灼烧 / 感电…",
      ariaLabel: "选择专属机制",
      showGroupTabs: true,
      showSearch: true,
      onChange: (val) => selectMechanic(val),
    });
    $("st-count").textContent = `共 ${state.entries.length} 条专属`;

    // 2. Trigger picker (#st-trigger-picker)
    if (state.pickers.trigger) state.pickers.trigger.destroy();
    state.pickers.trigger = api.mountStudioPickerField($("st-trigger-picker"), {
      title: "选择触发时机（什么时候）",
      items: buildTriggerPickerItems(),
      value: state.spec?.trigger?.on || "on_cast",
      placeholder: "选择触发时机…",
      searchPlaceholder: "搜索触发时机…",
      ariaLabel: "选择触发时机",
      showGroupTabs: true,
      showSearch: true,
      onChange: (key) => {
        if (!state.spec) return;
        const tdef = state.vocab.triggers[key];
        const next = { on: key };
        for (const [pk, pdef] of Object.entries(tdef?.params || {})) {
          next[pk] = defaultParamValue(pdef);
        }
        state.spec.trigger = next;
        renderEditor();
        onSpecMutated();
      },
    });

    // 3. Build preset picker (#st-build-preset-picker)
    if (state.pickers.preset) state.pickers.preset.destroy();
    state.pickers.preset = api.mountStudioPickerField($("st-build-preset-picker"), {
      title: "切换示例构筑预设",
      items: buildPresetPickerItems(),
      value: state.buildId,
      placeholder: "载入示例构筑…",
      searchPlaceholder: "搜索构筑名或思路…",
      ariaLabel: "示例构筑预设",
      showGroupTabs: false,
      showSearch: true,
      compact: true,
      onChange: (val) => {
        if (val) loadBuildPreset(val);
      },
    });

    // 4. Target Range Opponent picker (#st-opponent-picker)
    if (state.pickers.opponent) state.pickers.opponent.destroy();
    state.pickers.opponent = api.mountStudioPickerField($("st-opponent-picker"), {
      title: "选择靶场对手场景",
      items: buildOpponentPickerItems(),
      value: state.opponentValue,
      placeholder: "选择对手…",
      searchPlaceholder: "搜索靶子或预设对手…",
      ariaLabel: "对手场景",
      showGroupTabs: true,
      showSearch: true,
      compact: true,
      onChange: (val) => {
        state.opponentValue = val;
      },
    });

    // 5. Strength Sim Opponent Archetype picker (#st-sim-opp-picker)
    if (state.pickers.simOpp) state.pickers.simOpp.destroy();
    state.pickers.simOpp = api.mountStudioPickerField($("st-sim-opp-picker"), {
      title: "选择强度模拟的代表性机器人对手",
      subtitle: "对手均由真实 sim/bots.py 在同轮次（R5/R12/R22）建出",
      items: buildSimOppPickerItems(),
      value: state.simOpponentFilter,
      placeholder: "选择机器人对手…",
      searchPlaceholder: "搜索机器人流派…",
      ariaLabel: "代表性机器人对手",
      showGroupTabs: false,
      showSearch: false,
      compact: true,
      onChange: (val) => {
        state.simOpponentFilter = val;
      },
    });

    renderAllyChips();
  }

  function openPoolPickerDialog(initialGroup = "all", triggerEl = null, customOpts = null) {
    const api = getPickerApi();
    if (!api || !state.pool) return;
    const isStageMode = Boolean(customOpts && customOpts.stageId);
    const title = isStageMode
      ? `给「${STAGE_LABEL_ZH[customOpts.stageId] || customOpts.stageId}」阶段添加零件`
      : "加入构筑 · 选择角色 / 学习机 / 机制装备";
    const subtitle = isStageMode
      ? `支持中文搜索、属性色、费用与彩色「供 / 需」标签（本阶段推荐 ≤${customOpts.maxCost} 费）`
      : "点击即可加入构筑，支持连续选择、键盘 ↑↓/Enter 与中文搜索（提供 / 需要均为中文标签）";

    const getSelectedSet = () => {
      if (isStageMode) {
        const list = getEditableStagePieces(customOpts.stageId);
        return new Set(list.map((p) => p.ref));
      }
      return new Set(state.buildPieces.map((p) => p.ref));
    };

    const makeItems = () =>
      buildPoolPickerItems({
        maxCost: isStageMode ? customOpts.maxCost : null,
        alreadyRefs: getSelectedSet(),
      });

    let dialogHandle = null;
    dialogHandle = api.openStudioPicker({
      title,
      subtitle,
      items: makeItems(),
      selectedValues: Array.from(getSelectedSet()),
      placeholder: "搜索名称、属性、费用或中文联动标签（如 灼烧、放晴、岩墙、感电、3费）…",
      emptyText: "没有匹配的卡池零件，试试更短的关键词。",
      initialGroup: initialGroup || "all",
      showGroupTabs: true,
      showSearch: true,
      keepOpenOnSelect: true,
      triggerEl,
      onSelect: (ref) => {
        if (isStageMode) {
          addPieceToStage(customOpts.stageId, ref);
        } else {
          addBuildPiece(ref);
        }
        if (dialogHandle) {
          dialogHandle.setItems(makeItems(), Array.from(getSelectedSet()));
        }
      },
      onClose: () => {
        if (state.pickers.poolDialog === dialogHandle) state.pickers.poolDialog = null;
      },
    });
    state.pickers.poolDialog = dialogHandle;
  }

  // ------------------------------------------------------------------ UI rendering: Left editor
  function renderAllyChips() {
    const box = $("st-allies-chips");
    if (!box) return;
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
    if (state.pickers.spec && state.pickers.spec.getValue() !== id) {
      state.pickers.spec.setValue(id);
    }
    renderAllyChips();
    renderEditor();
    scheduleValidate();
    scheduleBuildGraph();
    setStatus(`已载入 ${entry.owner_name} · ${entry.spec.name}。改任意积木后点「试玩对照」看原版 vs 改版。`);
  }

  function renderParamControl(container, pkey, pdef, currentVal, onChange) {
    const wrap = document.createElement("div");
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
      const rawItems = typeof pdef === "string" ? listValues(pdef) : pdef.enum || listValues(pdef.ref);
      const pickerItems = rawItems.map((item) => {
        const val = typeof item === "string" ? item : item.value;
        const lbl = typeof item === "string" ? resolveToken(item).label : item.label;
        const tokInfo = resolveToken(`层:${val}`);
        return {
          value: val,
          label: lbl,
          group: "enum",
          groupLabel: labelText,
          accentColor: tokInfo.color || "#2d4a3d",
          iconText: lbl.slice(0, 1),
          searchText: `${val} ${lbl}`,
        };
      });
      const hit = pickerItems.find((x) => x.value === currentVal);
      out.textContent = hit ? hit.label : String(currentVal);
      const host = document.createElement("div");
      wrap.appendChild(host);
      const api = getPickerApi();
      if (api) {
        api.mountStudioPickerField(host, {
          title: `选择 ${labelText}`,
          items: pickerItems,
          value: currentVal,
          ariaLabel: labelText,
          showGroupTabs: false,
          showSearch: pickerItems.length > 6,
          compact: true,
          onChange: (val, item) => {
            out.textContent = item?.label || val;
            onChange(val);
          },
        });
      }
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
      range.setAttribute("aria-label", labelText);

      const num = document.createElement("input");
      num.type = "number";
      num.min = String(lo);
      num.max = String(hi);
      num.step = String(step);
      num.value = String(currentVal);
      num.setAttribute("aria-label", `${labelText}数值`);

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

  function renderEditor() {
    const spec = state.spec;
    const entry = state.entriesById[state.selectedId];
    if (!spec || !entry) return;
    const api = getPickerApi();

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

    // Trigger picker sync
    const tdef = state.vocab.triggers[spec.trigger.on];
    if (state.pickers.trigger) {
      if (tdef) {
        state.pickers.trigger.setItems(buildTriggerPickerItems(), spec.trigger.on);
      } else {
        const prop = (spec.proposals || []).find((p) => p.kind === "trigger" && p.key === spec.trigger.on);
        const items = [
          {
            value: spec.trigger.on,
            label: `★ 提案：${prop?.label || spec.trigger.on}`,
            subtitle: prop?.description || "词表外提案触发器",
            group: "proposal",
            groupLabel: "提案积木",
            iconText: "提",
            accentColor: "#b8923f",
          },
          ...buildTriggerPickerItems(),
        ];
        state.pickers.trigger.setItems(items, spec.trigger.on);
      }
    }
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

    // Effects (ZERO native <select> — custom pickers for effect type & target selector)
    const effs = (spec.effects ||= []);
    const effList = $("st-eff-list");
    effList.replaceChildren();
    const selectorItems = buildSelectorPickerItems();

    effs.forEach((eff, idx) => {
      const edef = state.vocab.effects[eff.do];
      const card = document.createElement("div");
      card.className = "st-item-card";

      const topRow = document.createElement("div");
      topRow.className = "st-row-nowrap";

      const effPickerHost = document.createElement("div");
      effPickerHost.className = "st-grow";
      if (api) {
        api.mountStudioPickerField(effPickerHost, {
          title: `更换效果 #${idx + 1}`,
          items: buildEffectPickerItems(eff.do),
          value: eff.do,
          ariaLabel: `效果 ${idx + 1} 类型`,
          showGroupTabs: true,
          showSearch: true,
          compact: true,
          onChange: (nextKey) => {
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
          },
        });
      }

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

      topRow.append(effPickerHost, delBtn);
      card.appendChild(topRow);

      // Target selector when required
      const needsTarget = !edef || edef.requires_target !== false;
      if (needsTarget) {
        const tField = document.createElement("div");
        tField.className = "st-field";
        const tLbl = document.createElement("span");
        tLbl.textContent = "作用于（目标选择器）";
        const selHost = document.createElement("div");
        tField.append(tLbl, selHost);
        if (api) {
          api.mountStudioPickerField(selHost, {
            title: "选择作用目标",
            items: selectorItems,
            value: eff.to || edef?.default_target || "target",
            ariaLabel: `效果 ${idx + 1} 目标`,
            showGroupTabs: true,
            showSearch: true,
            compact: true,
            onChange: (val) => {
              eff.to = val;
              onSpecMutated();
            },
          });
        }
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

      // Effect-level FX recipe picker + fx-preview thumbnail + FX Studio jump
      const fxBox = document.createElement("div");
      fxBox.className = "st-fx-box";
      const fxRow = document.createElement("div");
      fxRow.className = "st-fx-row";
      const fxLbl = document.createElement("label");
      fxLbl.textContent = "✦ FX 配方";
      const fxInput = document.createElement("input");
      fxInput.placeholder = edef?.default_fx ? `默认 ${edef.default_fx}（可留空）` : "可选：特效配方 ID";
      fxInput.value = eff.fx || "";
      fxInput.setAttribute("aria-label", `效果 ${idx + 1} 特效配方`);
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
      pickBtn.addEventListener("click", () => openFxPickerModal(idx, pickBtn));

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
      const prov = (val.tokens?.provides || []).map((t) => {
        const info = resolveToken(t);
        return `<span class="st-tok-prov">供 · ${esc(info.label)}</span>`;
      });
      const need = (val.tokens?.needs || []).map((t) => {
        const info = resolveToken(t);
        return `<span class="st-tok-need">需 · ${esc(info.label)}${info.rare ? "★" : ""}</span>`;
      });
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
    scheduleStages();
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

  // ------------------------------------------------------------------ Build Canvas, Target Stars & Unit-Level Loadout (P0-1 / P0-2)
  function stripAccPrefix(val, prefix) {
    if (val == null) return null;
    const s = String(val).trim();
    if (!s) return null;
    return s.startsWith(prefix) ? s.slice(prefix.length).trim() || null : s;
  }

  function unitLearnableIds(unitRef, star) {
    const meta = state.poolByRef[unitRef]?.meta;
    const byStar = meta?.learnable_by_star;
    if (!byStar) return null;
    const key = String(isRareRef(unitRef) ? 1 : clamp(Number(star) || 2, 1, 3));
    return Array.isArray(byStar[key]) ? byStar[key] : Array.isArray(byStar["3"]) ? byStar["3"] : null;
  }

  function canUnitLearnTech(unitRef, star, techId) {
    if (!techId) return true;
    const list = unitLearnableIds(unitRef, star);
    if (!list) return true;
    return list.includes(techId);
  }

  function unitTechDisabledReason(unitRef, star, techId) {
    const poolUnit = state.poolByRef[unitRef];
    const meta = poolUnit?.meta || {};
    const effStar = isRareRef(unitRef) ? 1 : clamp(Number(star) || 2, 1, 3);
    const learnCur = unitLearnableIds(unitRef, effStar) || [];
    const learn3 = meta.learnable_by_star?.["3"] || learnCur;
    const techPool = state.poolByRef[`technique:${techId}`];
    const compat = techPool?.meta?.compatibility || "属性不符";
    if (learnCur.length === 1 && learnCur[0] === "rest") {
      return `该宝可梦仅可学睡觉（${compat}）`;
    }
    if (learn3.includes(techId) && !learnCur.includes(techId)) {
      const starName = meta.star_names?.[String(effStar)] || poolUnit?.name || unitRef;
      return `当前 ${effStar}★ 形态（${starName}）不可学：${compat}；升至 3★ ${poolUnit?.name || ""} 可学`;
    }
    return `不可学：${compat}`;
  }

  function unitRoutesFor(unitRef) {
    const routes = state.poolByRef[unitRef]?.meta?.routes;
    return Array.isArray(routes) ? routes : [];
  }

  function techShortName(techId) {
    if (!techId) return "";
    const p = state.poolByRef[`technique:${techId}`];
    return p ? p.name.replace(/^学习机·/, "") : techId;
  }

  function itemShortName(itemId) {
    if (!itemId) return "";
    const p = state.poolByRef[`item:${itemId}`];
    return p ? p.name.replace(/^装备·/, "") : itemId;
  }

  function routeShortName(unitRef, routeId) {
    if (!routeId) return "自动路线";
    const r = unitRoutesFor(unitRef).find((x) => x.id === routeId);
    if (!r) return routeId;
    return `${r.name.replace(/路线$/, "")}·${r.two_name}`;
  }

  function openUnitTechniquePicker(unitRef, triggerEl = null) {
    const api = getPickerApi();
    const unit = state.buildPieces.find((p) => p.ref === unitRef);
    if (!api || !unit || !state.pool) return;
    const poolUnit = state.poolByRef[unitRef] || { name: unitRef, meta: {} };
    const effStar = isRareRef(unitRef) ? 1 : clamp(Number(unit.star) || 2, 1, 3);
    const learnableSet = new Set(unitLearnableIds(unitRef, effStar) || []);
    const techPieces = (state.pool.pieces || []).filter((p) => p.kind === "technique");

    const carriersByTech = {};
    for (const u of buildUnitPieces()) {
      if (u.technique && u.ref !== unitRef) {
        const uname = state.poolByRef[u.ref]?.name || u.ref;
        (carriersByTech[u.technique] = carriersByTech[u.technique] || []).push(uname);
      }
    }

    const items = [];
    if (unit.technique) {
      items.push({
        value: "__clear__",
        label: "清空技能机槽位（不携带）",
        subtitle: `移除 ${poolUnit.name} 当前携带的「${techShortName(unit.technique)}」`,
        group: "learnable",
        groupLabel: "可学技能机",
        iconText: "×",
        accentColor: "#9e3d30",
        searchText: "清空 移除 不带 卸下",
      });
    }

    const learnableItems = [];
    const lockedItems = [];
    for (const tp of techPieces) {
      const tid = tp.meta?.technique_id || stripAccPrefix(tp.ref, "technique:");
      const canLearn = learnableSet.size === 0 || learnableSet.has(tid);
      const provBadges = tokenBadges(tp.provides, "provide");
      const needBadges = tokenBadges(tp.needs, "need");
      const metaBadges = [];
      if (tp.meta?.category_zh) metaBadges.push({ text: tp.meta.category_zh, tone: "type", color: tp.color });
      if (tp.meta?.keyword_name) metaBadges.push({ text: tp.meta.keyword_name, tone: "neutral", color: tp.color });
      if (carriersByTech[tid]?.length) {
        metaBadges.push({ text: `队内已由 ${carriersByTech[tid].join("/")} 携带`, tone: "warn" });
      }
      const entry = {
        value: tid,
        label: tp.name.replace(/^学习机·/, ""),
        subtitle: (tp.meta?.description || tp.subtitle || "").slice(0, 96),
        group: canLearn ? "learnable" : "locked",
        groupLabel: canLearn ? "可学技能机" : "不可学（已置灰）",
        iconText: "技",
        costLabel: `${tp.cost || 2}费`,
        costTier: 2,
        accentColor: canLearn ? tp.color || "#2d4a3d" : "#9aa09a",
        provides: provBadges,
        needs: needBadges,
        metaBadges,
        disabled: !canLearn,
        disabledReason: canLearn ? undefined : unitTechDisabledReason(unitRef, effStar, tid),
        searchText: `${tid} ${tp.name} ${tp.meta?.compatibility || ""} ${tp.meta?.description || ""} ${tp.meta?.keyword_name || ""}`,
      };
      if (canLearn) learnableItems.push(entry);
      else lockedItems.push(entry);
    }

    items.push(...learnableItems, ...lockedItems);
    const onlyRest = learnableItems.length === 1 && learnableItems[0].value === "rest";
    api.openStudioPicker({
      title: `为「${poolUnit.name}（${effStar}★）」指定技能机`,
      subtitle: onlyRest
        ? "提示：该宝可梦当前仅可学习「睡觉」，其余技能机已置灰并注明原因。"
        : `可学 ${learnableItems.length} / ${techPieces.length} 个技能机；学不会的已置灰并说明原因。`,
      items,
      value: unit.technique || null,
      placeholder: "搜索技能机名称、词条或效果…",
      showGroupTabs: true,
      showSearch: true,
      triggerEl,
      onSelect: (val) => {
        setBuildUnitEquip(unitRef, "technique", val === "__clear__" ? null : val);
      },
    });
  }

  function openUnitItemPicker(unitRef, triggerEl = null) {
    const api = getPickerApi();
    const unit = state.buildPieces.find((p) => p.ref === unitRef);
    if (!api || !unit || !state.pool) return;
    const poolUnit = state.poolByRef[unitRef] || { name: unitRef };
    const itemPieces = (state.pool.pieces || []).filter((p) => p.kind === "item");

    const carriersByItem = {};
    for (const u of buildUnitPieces()) {
      if (u.item && u.ref !== unitRef) {
        const uname = state.poolByRef[u.ref]?.name || u.ref;
        (carriersByItem[u.item] = carriersByItem[u.item] || []).push(uname);
      }
    }

    const items = [];
    if (unit.item) {
      items.push({
        value: "__clear__",
        label: "清空道具槽位（不携带）",
        subtitle: `移除 ${poolUnit.name} 当前携带的「${itemShortName(unit.item)}」`,
        group: "mech",
        groupLabel: "机制装备",
        iconText: "×",
        accentColor: "#9e3d30",
        searchText: "清空 移除 不带 卸下",
      });
    }

    for (const ip of itemPieces) {
      const iid = ip.meta?.item_id || stripAccPrefix(ip.ref, "item:");
      const isTreasure = Boolean(ip.meta?.treasure);
      const provBadges = tokenBadges(ip.provides, "provide");
      const needBadges = tokenBadges(ip.needs, "need");
      const metaBadges = [];
      if (ip.meta?.category_zh) metaBadges.push({ text: ip.meta.category_zh, tone: isTreasure ? "rare" : "type", color: ip.color });
      if (carriersByItem[iid]?.length) {
        metaBadges.push({ text: `队内已由 ${carriersByItem[iid].join("/")} 携带`, tone: "warn" });
      }
      items.push({
        value: iid,
        label: ip.name.replace(/^装备·/, ""),
        subtitle: ip.subtitle || "",
        group: isTreasure ? "treasure" : "mech",
        groupLabel: isTreasure ? "秘宝装备" : "机制装备",
        iconText: isTreasure ? "秘" : "装",
        costLabel: isTreasure ? "秘宝" : "装备",
        costTier: isTreasure ? 4 : 2,
        accentColor: ip.color || "#5c7c6c",
        provides: provBadges,
        needs: needBadges,
        metaBadges,
        searchText: `${iid} ${ip.name} ${ip.subtitle || ""} ${ip.meta?.category_zh || ""}`,
      });
    }

    api.openStudioPicker({
      title: `为「${poolUnit.name}」指定道具`,
      subtitle: "精确绑定到该角色，试玩与强度模拟均严格按绑定装配，不受阵容顺序影响。",
      items,
      value: unit.item || null,
      placeholder: "搜索道具名、效果或联动标签…",
      showGroupTabs: true,
      showSearch: true,
      triggerEl,
      onSelect: (val) => {
        setBuildUnitEquip(unitRef, "item", val === "__clear__" ? null : val);
      },
    });
  }

  function openUnitRoutePicker(unitRef, triggerEl = null) {
    const api = getPickerApi();
    const unit = state.buildPieces.find((p) => p.ref === unitRef);
    if (!api || !unit) return;
    const poolUnit = state.poolByRef[unitRef] || { name: unitRef };
    const routes = unitRoutesFor(unitRef);
    const items = [
      {
        value: "__auto__",
        label: "自动选路（与强度模拟一致）",
        subtitle: "按队内流派主轴自动选择最优 2★/3★ 升星路线",
        group: "routes",
        groupLabel: "升星路线（2★ 解锁，3★ 自动质变）",
        iconText: "自",
        accentColor: "#2d4a3d",
      },
      ...routes.map((r) => ({
        value: r.id,
        label: `${r.name} · ${r.two_name} → ${r.three_name}`,
        subtitle: `2★：${r.two_text} ｜ 3★：${r.three_text}`,
        group: "routes",
        groupLabel: "升星路线（2★ 解锁，3★ 自动质变）",
        iconText: r.name.slice(0, 1),
        accentColor: "#b8923f",
        metaBadges: r.keyword_name ? [{ text: r.keyword_name, tone: "rare" }] : [],
        searchText: `${r.id} ${r.name} ${r.two_name} ${r.three_name} ${r.two_text} ${r.three_text}`,
      })),
    ];

    api.openStudioPicker({
      title: `为「${poolUnit.name}」指定升星路线`,
      subtitle: "不手选时靶场与强度模拟默认启用同一套自动选路算法。",
      items,
      value: unit.route || "__auto__",
      showGroupTabs: false,
      showSearch: false,
      triggerEl,
      onSelect: (val) => {
        setBuildUnitEquip(unitRef, "route", val === "__auto__" ? null : val);
      },
    });
  }

  function setBuildUnitEquip(unitRef, field, value) {
    const unit = state.buildPieces.find((p) => p.ref === unitRef);
    if (!unit || !unitRef.startsWith("unit:")) return;
    unit[field] = value || null;
    const uname = state.poolByRef[unitRef]?.name || unitRef;
    onBuildMutated({ resetStages: false });
    if (field === "technique") {
      setStatus(
        value ? `已为「${uname}」装配技能机「${techShortName(value)}」（v2 精确绑定）。` : `已清空「${uname}」的技能机槽位。`,
        "ok",
      );
    } else if (field === "item") {
      setStatus(
        value ? `已为「${uname}」装配道具「${itemShortName(value)}」（v2 精确绑定）。` : `已清空「${uname}」的道具槽位。`,
        "ok",
      );
    } else if (field === "route") {
      setStatus(
        value ? `已为「${uname}」指定升星路线「${routeShortName(unitRef, value)}」。` : `已将「${uname}」升星路线切回自动选路。`,
        "ok",
      );
    }
  }

  function currentBuildPack() {
    const pieces = state.buildPieces.map((p) => {
      const out = { ref: p.ref };
      if (p.note) out.note = p.note;
      if (p.ref.startsWith("unit:")) {
        const star = isRareRef(p.ref) ? 1 : clamp(parseInt(p.star, 10) || 2, 1, 3);
        out.star = star;
        if (p.route) out.route = p.route;
        if (p.technique) out.technique = p.technique;
        if (p.item) out.item = p.item;
        if (Array.isArray(p.pos) && p.pos.length === 2) out.pos = [p.pos[0], p.pos[1]];
      }
      return out;
    });
    const overrides = {};
    if (state.spec) {
      overrides[state.spec.id] = clone(state.spec);
    }
    return {
      schema_version: 2,
      kind: "build_pack",
      game: "poketactics",
      id: state.buildId || "custom_build",
      name: state.buildName || "自定义构筑",
      pitch: state.buildPitch || "",
      pieces,
      overrides,
      playtest: {
        opponent: state.opponentValue || "bot:final",
        use_formation: true,
        seed: clamp(parseInt($("st-seed")?.value, 10) || 7, 0, 4294967295),
      },
    };
  }

  function normalizePackPiecesLocally(rawPieces) {
    const units = [];
    const looseTechs = [];
    const looseItems = [];
    const other = [];
    for (const p of rawPieces || []) {
      const ref = typeof p === "string" ? p : p.ref;
      if (!ref) continue;
      if (ref.startsWith("unit:")) {
        const metaStar = typeof p === "object" && (p.star ?? p.meta?.star);
        const star = isRareRef(ref) ? 1 : clamp(Number(metaStar) || 2, 1, 3);
        units.push({
          ref,
          note: typeof p === "string" ? "" : p.note || "",
          star,
          route: typeof p === "object" ? p.route ?? p.meta?.route ?? null : null,
          technique: typeof p === "object" ? stripAccPrefix(p.technique ?? p.meta?.technique, "technique:") : null,
          item: typeof p === "object" ? stripAccPrefix(p.item ?? p.meta?.item, "item:") : null,
          pos: typeof p === "object" && Array.isArray(p.pos) && p.pos.length === 2 ? [p.pos[0], p.pos[1]] : null,
        });
      } else if (ref.startsWith("technique:")) {
        looseTechs.push({ ref, id: stripAccPrefix(ref, "technique:"), note: typeof p === "object" ? p.note || "" : "" });
      } else if (ref.startsWith("item:")) {
        looseItems.push({ ref, id: stripAccPrefix(ref, "item:"), note: typeof p === "object" ? p.note || "" : "" });
      } else {
        other.push({ ref, note: typeof p === "object" ? p.note || "" : "", star: 1 });
      }
    }
    const dropped = [];
    for (const it of looseItems) {
      const tgt = units.find((u) => !u.item);
      if (tgt) tgt.item = it.id;
      else dropped.push(`道具「${itemShortName(it.id)}」无空位可装配`);
    }
    for (const tk of looseTechs) {
      const tgt = units.find((u) => !u.technique && canUnitLearnTech(u.ref, u.star, tk.id));
      if (tgt) tgt.technique = tk.id;
      else dropped.push(`技能机「${techShortName(tk.id)}」全队无人可学或槽位已满`);
    }
    return { pieces: [...units, ...other], dropped };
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

  function onBuildMutated(opts = {}) {
    const arenaErr = $("st-arena-error");
    if (arenaErr) {
      arenaErr.hidden = true;
      arenaErr.textContent = "";
    }
    renderRosterSlots();
    scheduleBuildGraph(true);
    scheduleFeasibility(true);
    if (opts.resetStages) {
      state.customStages = {};
      state.simResult = null;
      renderStrengthSimEmpty();
    }
    scheduleStages(true);
  }

  function loadBuildPreset(presetId) {
    const preset = state.presets.find((p) => p.id === presetId);
    if (!preset) return;
    state.buildId = preset.id;
    state.buildName = preset.name;
    state.buildPitch = preset.pitch || "";
    const norm = normalizePackPiecesLocally(preset.pieces || []);
    state.buildPieces = norm.pieces;
    const curFinal = state.entriesById[state.selectedId]?.final;
    const presetUnits = norm.pieces.filter((p) => p.ref.startsWith("unit:"));
    if (presetUnits.length && (!curFinal || !presetUnits.some((p) => p.ref === `unit:${curFinal}`))) {
      const leadId = `sig:${presetUnits[0].ref.slice(5)}`;
      if (state.entriesById[leadId]) {
        selectMechanic(leadId);
      }
    }
    if (state.pickers.preset && state.pickers.preset.getValue() !== presetId) {
      state.pickers.preset.setValue(presetId);
    }
    if (preset.playtest?.opponent) {
      state.opponentValue = preset.playtest.opponent;
      state.pickers.opponent?.setValue(preset.playtest.opponent);
    }
    state.edgeFilter = null;
    updateEdgeFilterBar();
    onBuildMutated({ resetStages: true });
    setStatus(`已载入构筑「${preset.name}」（${buildUnitPieces().length} 名角色），正在测算成型难度与三阶段路线。`, "ok");
  }

  function addBuildPiece(ref, note = "") {
    if (!ref) return false;
    const poolItem = state.poolByRef[ref];

    // Unit-level accessory binding when selecting technique/item from global pool picker or missing-link fixers (P0-2)
    if (ref.startsWith("technique:")) {
      const tid = stripAccPrefix(ref, "technique:");
      const units = buildUnitPieces();
      const focusFinal = state.entriesById[state.selectedId]?.final;
      const focusUnit = focusFinal ? units.find((u) => u.ref === `unit:${focusFinal}`) : null;
      const target =
        (focusUnit && !focusUnit.technique && canUnitLearnTech(focusUnit.ref, focusUnit.star, tid) && focusUnit) ||
        units.find((u) => !u.technique && canUnitLearnTech(u.ref, u.star, tid));
      if (target) {
        target.technique = tid;
        onBuildMutated({ resetStages: false });
        setStatus(
          `已将「${poolItem?.name || tid}」装配到「${state.poolByRef[target.ref]?.name || target.ref}」槽位（可在角色卡下随时改绑）。`,
          "ok",
        );
        return true;
      }
      if (!state.buildPieces.some((p) => p.ref === ref)) {
        state.buildPieces.push({ ref, note: note || poolItem?.subtitle || "", star: 1 });
        onBuildMutated({ resetStages: false });
      }
      const compat = poolItem?.meta?.compatibility || "属性不符";
      setStatus(`当前阵容暂无可学且空闲槽位的角色容纳「${poolItem?.name || tid}」（${compat}），已暂存为未绑定配件。`, "warn");
      return true;
    }

    if (ref.startsWith("item:")) {
      const iid = stripAccPrefix(ref, "item:");
      const units = buildUnitPieces();
      const focusFinal = state.entriesById[state.selectedId]?.final;
      const focusUnit = focusFinal ? units.find((u) => u.ref === `unit:${focusFinal}`) : null;
      const target = (focusUnit && !focusUnit.item && focusUnit) || units.find((u) => !u.item);
      if (target) {
        target.item = iid;
        onBuildMutated({ resetStages: false });
        setStatus(
          `已将「${poolItem?.name || iid}」装配到「${state.poolByRef[target.ref]?.name || target.ref}」槽位（可在角色卡下随时改绑）。`,
          "ok",
        );
        return true;
      }
      if (!state.buildPieces.some((p) => p.ref === ref)) {
        state.buildPieces.push({ ref, note: note || poolItem?.subtitle || "", star: 1 });
        onBuildMutated({ resetStages: false });
      }
      setStatus(`全队角色道具槽均已占用，已将「${poolItem?.name || iid}」暂存为未绑定配件。`, "warn");
      return true;
    }

    if (state.buildPieces.some((p) => p.ref === ref)) {
      setStatus(`「${poolItem?.name || ref}」已在当前构筑中。`, "warn");
      return false;
    }
    if (ref.startsWith("unit:") && buildUnitPieces().length >= 9) {
      setStatus("角色阵容已达 9 人口上限，请先移除一名角色后再补位。", "warn");
      return false;
    }
    state.buildPieces.push({
      ref,
      note: note || poolItem?.subtitle || "",
      star: ref.startsWith("unit:") ? defaultStarForRef(ref) : 1,
      route: null,
      technique: null,
      item: null,
      pos: null,
    });
    onBuildMutated({ resetStages: false });
    setStatus(`已将「${poolItem?.name || ref}」加入构筑并更新联动图、成型难度与阶段建议。`, "ok");
    return true;
  }

  function removeBuildPiece(ref) {
    const idx = state.buildPieces.findIndex((p) => p.ref === ref);
    if (idx < 0) return;
    state.buildPieces.splice(idx, 1);
    onBuildMutated({ resetStages: false });
  }

  function setBuildUnitStar(ref, star) {
    const item = state.buildPieces.find((p) => p.ref === ref);
    if (!item || !ref.startsWith("unit:")) return;
    const nextStar = isRareRef(ref) ? 1 : clamp(Number(star) || 2, 1, 3);
    if (item.star === nextStar) return;
    item.star = nextStar;
    renderRosterSlots();
    scheduleFeasibility(true);
    scheduleStages(true);
  }

  function applyRecommendedStars() {
    const rec = state.feasReport?.recommended_stars;
    for (const item of state.buildPieces) {
      if (!item.ref.startsWith("unit:")) continue;
      if (rec && rec[item.ref]) {
        item.star = isRareRef(item.ref) ? 1 : clamp(Number(rec[item.ref]), 1, 3);
      } else {
        item.star = defaultStarForRef(item.ref);
      }
    }
    renderRosterSlots();
    scheduleFeasibility(true);
    scheduleStages(true);
    setStatus("已应用推荐目标星级（单核/低费追 3★，其余 2★），正在重新测算成型难度。", "ok");
  }

  function applyAllThreeStars() {
    let changed = 0;
    for (const item of state.buildPieces) {
      if (!item.ref.startsWith("unit:")) continue;
      if (!isRareRef(item.ref)) {
        item.star = 3;
        changed++;
      } else {
        item.star = 1;
      }
    }
    if (!changed) return;
    renderRosterSlots();
    scheduleFeasibility(true);
    scheduleStages(true);
    setStatus(`已将全部 ${changed} 名常规角色设为 3★ 进行压力测试，观察真实商店成型难度与拖后腿卡点。`, "warn");
  }

  function renderStarControlHtml(ref, star, attrPrefix = "data-unit-star") {
    if (isRareRef(ref)) {
      return `<span class="st-star-locked" title="4–5 费传说单位规则限定 1★">传说 1★</span>`;
    }
    const btns = [1, 2, 3]
      .map(
        (lv) =>
          `<button type="button" class="st-star-btn${star === lv ? " active" : ""}" ${attrPrefix}="${esc(ref)}" data-star-val="${lv}" aria-label="设为 ${lv} 星">${lv}★</button>`,
      )
      .join("");
    return `<div class="st-star-bar" role="group" aria-label="目标星级">${btns}</div>`;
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
    const slotCount = Math.max(6, units.length);
    const boundEquipCount = units.reduce((acc, u) => acc + (u.technique ? 1 : 0) + (u.item ? 1 : 0), 0);

    $("st-roster-count").textContent = `${units.length} / ${slotCount} 角色${boundEquipCount ? ` · 已装 ${boundEquipCount} 配件` : ""}${extras.length ? ` · 未绑定 ${extras.length}` : ""}`;
    updateRunButtonLabel();

    const cards = [];
    for (let i = 0; i < slotCount; i++) {
      const item = units[i];
      if (!item) {
        cards.push(
          `<button type="button" class="st-roster-slot empty" data-open-unit-picker="1">空位 ${i + 1}<br><small>+ 点此选角色</small></button>`,
        );
        continue;
      }
      const poolItem = state.poolByRef[item.ref] || { name: item.ref, subtitle: item.note, cost: 1 };
      const gNode = nodeByRef[item.ref];
      const finalId = Number(item.ref.slice(5));
      const isSelected = selectedFinal === finalId;
      const isCore = Boolean(gNode?.isCore);
      const isIsland = gNode?.role === "island";
      const isDraft = Boolean(gNode?.draft);
      const effStar = isRareRef(item.ref) ? 1 : clamp(Number(item.star) || 2, 1, 3);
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

      // Route slot (visible at star >= 2, muted note at star 1)
      const routes = unitRoutesFor(item.ref);
      const routeHtml =
        effStar >= 2 && routes.length > 0
          ? `<div class="st-equip-row">
              <button type="button" class="st-equip-btn is-route${item.route ? " is-filled" : " is-muted"}" data-unit-route="${esc(item.ref)}" title="点击指定 2★/3★ 升星路线（默认自动选路）">
                <span class="st-eq-kind">路</span>
                <span class="st-eq-text">${esc(routeShortName(item.ref, item.route))}</span>
              </button>
              ${item.route ? `<button type="button" class="st-equip-clear" data-clear-unit-route="${esc(item.ref)}" aria-label="重置 ${esc(poolItem.name)} 升星路线">×</button>` : ""}
            </div>`
          : `<div class="st-equip-locked" title="升星路线需 2★ 及以上解锁">${isRareRef(item.ref) ? "传说 1★ 无升星路线" : "1★ 暂未解锁升星路线"}</div>`;

      // Technique slot
      const techOk = !item.technique || canUnitLearnTech(item.ref, effStar, item.technique);
      const techWarnTitle = !techOk ? unitTechDisabledReason(item.ref, effStar, item.technique) : `点击为 ${poolItem.name} 指定技能机`;
      const techHtml = `<div class="st-equip-row">
        <button type="button" class="st-equip-btn${item.technique ? (techOk ? " is-filled" : " is-warn") : " is-muted"}" data-unit-tech="${esc(item.ref)}" title="${esc(techWarnTitle)}">
          <span class="st-eq-kind">技</span>
          <span class="st-eq-text">${item.technique ? esc(techShortName(item.technique)) + (techOk ? "" : " ⚠") : "+ 技能机"}</span>
        </button>
        ${item.technique ? `<button type="button" class="st-equip-clear" data-clear-unit-tech="${esc(item.ref)}" aria-label="卸下 ${esc(poolItem.name)} 的技能机">×</button>` : ""}
      </div>`;

      // Item slot
      const itemHtml = `<div class="st-equip-row">
        <button type="button" class="st-equip-btn${item.item ? " is-filled" : " is-muted"}" data-unit-item="${esc(item.ref)}" title="点击为 ${esc(poolItem.name)} 指定道具">
          <span class="st-eq-kind">装</span>
          <span class="st-eq-text">${item.item ? esc(itemShortName(item.item)) : "+ 道具"}</span>
        </button>
        ${item.item ? `<button type="button" class="st-equip-clear" data-clear-unit-item="${esc(item.ref)}" aria-label="卸下 ${esc(poolItem.name)} 的道具">×</button>` : ""}
      </div>`;

      cards.push(`<div class="${cls}" data-slot-ref="${esc(item.ref)}" tabindex="0" title="点击将 ${esc(poolItem.name)} 载入左侧编辑">
        <span class="st-slot-cost">${esc(poolItem.cost || 1)}费</span>
        <button type="button" class="st-slot-rm" data-remove-ref="${esc(item.ref)}" aria-label="移除 ${esc(poolItem.name)}">×</button>
        <div class="st-roster-top">
          ${poolItem.sprite ? `<img src="${esc(poolItem.sprite)}" alt="${esc(poolItem.name)}">` : ""}
          <div class="st-roster-info">
            <div class="st-roster-name">${esc(poolItem.name)}</div>
            <div class="st-roster-sub">${esc(poolItem.subtitle || "")}</div>
          </div>
        </div>
        <div class="st-roster-meta-row">
          ${renderStarControlHtml(item.ref, effStar, "data-unit-star")}
          ${tagHtml}
        </div>
        <div class="st-unit-slots" aria-label="${esc(poolItem.name)} 装配槽">
          ${techHtml}
          ${itemHtml}
          ${routeHtml}
        </div>
      </div>`);
    }
    slotsEl.innerHTML = cards.join("");

    if (extras.length > 0) {
      extrasEl.hidden = false;
      extrasEl.innerHTML =
        `<span>未绑定配件（将按 v1 兼容规则分配或报错）：</span>` +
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

  // ------------------------------------------------------------------ Feasibility (成型难度)
  function scheduleFeasibility(immediate = false) {
    clearTimeout(state.feasTimer);
    const delay = immediate ? 40 : 180;
    state.feasTimer = setTimeout(async () => {
      if (!state.pool) return;
      const seq = ++state.feasSeq;
      try {
        const pack = currentBuildPack();
        const res = await apiJson("/api/studio/feasibility", {
          method: "POST",
          body: { pack, trials: 96, seed: 2026, target_round: state.feasTargetRound },
        });
        if (seq !== state.feasSeq) return;
        state.feasReport = res;
        renderFeasibility(res);
      } catch (err) {
        if (seq !== state.feasSeq) return;
        $("st-feas-summary").textContent = "成型难度测算失败：" + err.message;
      }
    }, delay);
  }

  function renderFeasibility(res) {
    const box = $("st-feas-box");
    const badge = $("st-feas-badge");
    if (!box || !res) return;

    box.className = `st-feas-box grade-${res.grade || "moderate"}${res.is_unrealistic ? " is-unrealistic" : ""}`;
    badge.textContent = res.grade_label || "—";
    badge.className =
      "st-badge " + (res.is_unrealistic ? "error" : res.grade === "hard" ? "warn" : "ok");

    if (res.empty) {
      $("st-feas-summary").textContent = res.summary || "请先添加角色。";
      $("st-feas-hard").hidden = true;
      $("st-feas-warnings").hidden = true;
      $("st-feas-kpis").innerHTML = "";
      $("st-feas-curve").innerHTML = "";
      $("st-feas-bottlenecks").innerHTML = "";
      $("st-feas-assumptions").textContent = "";
      return;
    }

    $("st-feas-summary").textContent = res.summary || "";

    // Hard issues (red alert banners)
    const hardBox = $("st-feas-hard");
    if (res.hard_issues?.length) {
      hardBox.hidden = false;
      hardBox.innerHTML = res.hard_issues.map((m) => `<div class="st-feas-alert">⛔ ${esc(m)}</div>`).join("");
    } else {
      hardBox.hidden = true;
      hardBox.replaceChildren();
    }

    // Target round probability (read directly from prob_by_round if available)
    const tgtR = state.feasTargetRound;
    const probMap = res.prob_by_round || {};
    const tgtProb =
      probMap[String(tgtR)] !== undefined ? Number(probMap[String(tgtR)]) : Number(res.prob_by_target_round || 0);
    const p24 = Number(res.completion_rate_r24 || 0);
    const p30 = Number(res.completion_rate_r30 || 0);

    const medRoundText = res.median_round != null ? `第 ${res.median_round} 轮` : ">45 轮（难齐）";
    const rangeText =
      res.p25_round != null && res.p75_round != null
        ? `常见区间 R${res.p25_round}–R${res.p75_round}`
        : res.p25_round != null
          ? `顺风 R${res.p25_round} 起`
          : "绝大多数对局未凑齐";
    const goldText = res.median_gold != null ? `${res.median_gold} 金` : `≥${res.raw_card_gold} 金`;
    const goldSub =
      res.median_rolls != null
        ? `购卡 ${res.raw_card_gold}g · 刷店 ${res.median_rolls} 次 · 买经验 ${res.median_xp_gold ?? 0}g`
        : `仅购卡就需 ${res.raw_card_gold}g`;

    $("st-feas-kpis").innerHTML = `
      <dl class="st-feas-kpi${res.is_unrealistic ? " danger" : ""}">
        <dt>预计成型轮次（中位）</dt>
        <dd>${esc(medRoundText)}<small>${esc(rangeText)}</small></dd>
      </dl>
      <dl class="st-feas-kpi${res.is_unrealistic ? " danger" : ""}">
        <dt>预计总花费（含刷店/经验）</dt>
        <dd>${esc(goldText)}<small>${esc(goldSub)}</small></dd>
      </dl>
      <dl class="st-feas-kpi${tgtProb < 0.3 ? " danger" : ""}">
        <dt>第 ${tgtR} 轮凑齐概率</dt>
        <dd>${Math.round(tgtProb * 100)}%<small>R24：${Math.round(p24 * 100)}% · R30：${Math.round(p30 * 100)}%</small></dd>
      </dl>
      <dl class="st-feas-kpi">
        <dt>目标卡数 / 最低人口级</dt>
        <dd>${esc(res.total_copies)} 张<small>至少 Lv${esc(res.min_required_level)} · ${esc(res.elapsed_ms)} ms</small></dd>
      </dl>
    `;

    // Probability by round bar chart
    const cps = ["10", "12", "15", "18", "20", "24", "28", "30"];
    $("st-feas-curve").innerHTML = cps
      .map((cp) => {
        const val = Number(probMap[cp] || 0);
        const pct = Math.round(val * 100);
        const barCls = pct >= 70 ? "" : pct >= 30 ? " mid" : " low";
        const isTgt = Number(cp) === tgtR;
        return `<div class="st-prob-col${isTgt ? " is-target" : ""}">
          <span class="st-prob-val">${pct}%</span>
          <div class="st-prob-bar-wrap"><div class="st-prob-bar${barCls}" style="height:${Math.max(4, pct)}%"></div></div>
          <span class="st-prob-lbl">R${cp}</span>
        </div>`;
      })
      .join("");

    // Structural warnings
    const warnBox = $("st-feas-warnings");
    if (res.warnings?.length) {
      warnBox.hidden = false;
      warnBox.innerHTML = res.warnings.map((w) => `<div class="st-feas-warn">⚠ ${esc(w)}</div>`).join("");
    } else {
      warnBox.hidden = true;
      warnBox.replaceChildren();
    }

    // Bottleneck list
    const bnBox = $("st-feas-bottlenecks");
    const bns = res.bottlenecks || [];
    bnBox.innerHTML = bns
      .map((b) => {
        const medStr = b.median_round != null ? `中位 R${b.median_round}` : ">45 轮未齐";
        const dragBadge =
          b.last_to_finish_pct >= 20
            ? `<span class="st-badge ${b.severity === "high" ? "error" : "warn"}">拖后腿 ${Math.round(b.last_to_finish_pct)}%</span>`
            : "";
        return `<div class="st-bn-row sev-${esc(b.severity || "low")}">
          ${b.sprite ? `<img src="${esc(b.sprite)}" alt="${esc(b.name)}">` : ""}
          <div class="st-bn-main">
            <div class="st-bn-top">
              <strong>${esc(b.name)} ${esc(b.target_star)}★</strong>
              <span class="st-badge">${esc(b.cost)}费 · 需 ${esc(b.copies_needed)}/${esc(b.pool_total)} 张</span>
              <span class="st-badge ${b.median_round == null || b.median_round > 24 ? "error" : "ok"}">${esc(medStr)}</span>
              ${dragBadge}
            </div>
            <div class="st-bn-reason">${esc(b.reason)}</div>
          </div>
        </div>`;
      })
      .join("");

    $("st-feas-assumptions").textContent = res.assumptions || "";
  }

  // ------------------------------------------------------------------ Shared Layered Synergy Graph Renderer
  function renderSynergySvgHtml(report, opts = {}) {
    const prefix = opts.svgIdPrefix || "st";
    const interactive = opts.interactive !== false;
    if (!report || !report.pieces?.length) {
      return `<p class="st-muted" style="padding:8px">请添加至少 2 个零件查看三列联动图。</p>`;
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
    const H = Math.max(180, TOP_PAD + Math.max(leftH, midH, rightH) + 24);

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
      <marker id="${prefix}-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#4f6d5c"></path>
      </marker>
      <marker id="${prefix}-arrow-rare" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#b8923f"></path>
      </marker>
      <marker id="${prefix}-arrow-cycle" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#7a3fa3"></path>
      </marker>
      <marker id="${prefix}-arrow-miss" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="#9e3d30"></path>
      </marker>
    </defs>`);

    parts.push(`<text x="${COL_X.makers + BOX_W / 2}" y="${HEADER_Y}" text-anchor="middle" font-size="12" font-weight="700" fill="#2d4a3d">制造者 (${makers.length})</text>`);
    parts.push(`<text x="${COL_X.resources + RES_W / 2}" y="${HEADER_Y}" text-anchor="middle" font-size="12" font-weight="700" fill="#2d4a3d">资源 / 条件 (${resources.length})</text>`);
    parts.push(`<text x="${COL_X.consumers + BOX_W / 2}" y="${HEADER_Y}" text-anchor="middle" font-size="12" font-weight="700" fill="#2d4a3d">兑现者 (${consumers.length})</text>`);

    const resStatusByTok = Object.fromEntries(resources.map((r) => [r.token, r.status]));
    for (const edge of report.edges || []) {
      const a = pos[edge.from];
      const b = pos[edge.to];
      if (!a || !b) continue;
      const isMissing = resStatusByTok[edge.token] === "missing";
      const isSelected =
        interactive &&
        state.edgeFilter &&
        (state.edgeFilter.edgeId === edge.id || (!state.edgeFilter.edgeId && state.edgeFilter.token === edge.token));

      let x1, y1, x2, y2, dPath;
      if (edge.kind === "feedback" || a.x > b.x) {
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

      const stroke = edge.inCycle ? "#7a3fa3" : isMissing ? "#9e3d30" : edge.rare ? "#b8923f" : "#4f6d5c";
      const marker = edge.inCycle
        ? `url(#${prefix}-arrow-cycle)`
        : isMissing
          ? `url(#${prefix}-arrow-miss)`
          : edge.rare
            ? `url(#${prefix}-arrow-rare)`
            : `url(#${prefix}-arrow)`;
      const dash = isMissing ? `stroke-dasharray="5 4"` : edge.kind === "feedback" ? `stroke-dasharray="6 3"` : "";
      const fromName = state.poolByRef[edge.from]?.name || resolveToken(edge.from.replace(/^res:/, "")).label;
      const toName = state.poolByRef[edge.to]?.name || resolveToken(edge.to.replace(/^res:/, "")).label;
      const midX = (x1 + x2) / 2;
      const midY = (y1 + y2) / 2 - 4;
      const edgeLabel = resolveToken(edge.label || edge.token).label;

      parts.push(
        `<g class="st-graph-edge${isSelected ? " is-selected" : ""}" ${interactive ? `data-edge-id="${esc(edge.id)}" data-edge-token="${esc(edge.token)}" data-edge-label="${esc(edgeLabel)}" data-edge-from="${esc(fromName)}" data-edge-to="${esc(toName)}"` : ""}>
          <path d="${dPath}" fill="none" stroke="transparent" stroke-width="12"></path>
          <path class="st-edge-path" d="${dPath}" fill="none" stroke="${stroke}" stroke-width="${edge.inCycle ? 2.6 : 2}" ${dash} marker-end="${marker}"></path>
          ${edge.via ? `<text x="${midX}" y="${midY}" text-anchor="middle" font-size="10" font-weight="600" fill="${stroke}">${esc(edgeLabel)}${edge.rare ? "★" : ""}</text>` : ""}
        </g>`,
      );
    }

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

    for (const r of resources) {
      const p = pos[`res:${r.token}`];
      if (!p) continue;
      const isMissing = r.status === "missing";
      const isSel = interactive && state.edgeFilter?.token === r.token;
      const fill = isMissing ? "#f9e7e0" : r.rare ? "#f6ebca" : "#e1efe5";
      const stroke = isMissing ? "#9e3d30" : r.rare ? "#b8923f" : "#26694a";
      const textCol = isMissing ? "#9e3d30" : r.rare ? "#5e440d" : "#1f533a";
      const rLabel = resolveToken(r.label || r.token).label;
      const title = `${rLabel}${r.rare ? "★" : ""}${isMissing ? " (缺)" : ""}`;
      parts.push(`<g class="st-graph-res-node${isSel ? " is-selected" : ""}" ${interactive ? `data-res-token="${esc(r.token)}" data-res-label="${esc(rLabel)}"` : ""}>
        <rect x="${p.x}" y="${p.y}" width="${p.w}" height="${p.h}" rx="14" fill="${fill}" stroke="${stroke}" stroke-width="1.4" ${isMissing ? 'stroke-dasharray="4 3"' : ""}></rect>
        <text x="${p.cx}" y="${p.y + 18}" text-anchor="middle" font-size="11" font-weight="700" fill="${textCol}">${esc(title)}</text>
      </g>`);
    }

    for (const rx of activeReactions) {
      const p = pos[`reaction:${rx.id}`];
      if (!p) continue;
      parts.push(`<g class="st-graph-res-node" ${interactive ? `data-res-token="${esc(rx.requires[0] || rx.name)}" data-res-label="${esc(rx.name)}"` : ""}>
        <rect x="${p.x}" y="${p.y}" width="${p.w}" height="${p.h}" rx="6" fill="#f1e6fa" stroke="#7a3fa3" stroke-width="1.6"></rect>
        <text x="${p.cx}" y="${p.y + 18}" text-anchor="middle" font-size="11" font-weight="700" fill="#5e2a84">✸ ${esc(rx.name)}</text>
      </g>`);
    }

    parts.push("</svg>");
    return parts.join("");
  }

  function renderSynergyMobileHtml(report, opts = {}) {
    const interactive = opts.interactive !== false;
    if (!report || !report.pieces?.length) {
      return `<p class="st-muted">添加零件查看联动关系。</p>`;
    }
    const { makers, resources, consumers, reactions } = report.layout;
    const activeRx = (reactions || []).filter((r) => r.status === "active");
    return `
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
                  const rLabel = resolveToken(r.label || r.token).label;
                  const cls = [
                    "st-mgraph-pill res",
                    r.rare ? "rare" : "",
                    r.status === "missing" ? "missing" : "",
                    interactive && state.edgeFilter?.token === r.token ? "active" : "",
                  ]
                    .filter(Boolean)
                    .join(" ");
                  return interactive
                    ? `<button type="button" class="${cls}" data-res-token="${esc(r.token)}" data-res-label="${esc(rLabel)}">${esc(rLabel)}${r.rare ? "★" : ""}${r.status === "missing" ? " (缺)" : ""}</button>`
                    : `<span class="${cls}">${esc(rLabel)}${r.rare ? "★" : ""}${r.status === "missing" ? " (缺)" : ""}</span>`;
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
      setStatus(`已按联动边过滤靶场日志：〔${state.edgeFilter.label}〕（${state.edgeFilter.desc}）。`, "ok");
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

  function renderBuildGraphView(report) {
    renderRosterSlots();
    if ($("st-graph-svg-wrap")) $("st-graph-svg-wrap").innerHTML = renderSynergySvgHtml(report, { svgIdPrefix: "st-main", interactive: true });
    if ($("st-graph-mobile-wrap")) $("st-graph-mobile-wrap").innerHTML = renderSynergyMobileHtml(report, { interactive: true });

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
              const via = (c.providedVia || []).map((v) => resolveToken(v).label).join("/");
              return `<button type="button" class="st-cand-btn" data-add-candidate="${esc(c.ref)}">+ ${esc(c.name)}${via ? ` (${esc(via)})` : ""}</button>`;
            })
            .join("");
          return `<div class="st-missing-row">
            <div class="st-missing-title">缺环：${esc(needed)} 需要〔${esc(resolveToken(m.label || m.token).label)}${m.rare ? "★" : ""}〕 · 池内 ${m.poolSupplyCount} 个可用制造者</div>
            <div class="st-cand-list">${cands || `<span class="st-muted">卡池暂无额外制造者</span>`}</div>
          </div>`;
        })
        .join("");
    } else {
      fixBox.hidden = true;
      fixBox.replaceChildren();
    }

    const diagCards = [
      { title: "核心", text: d.core ? `${d.core.piece.name}（入${d.core.inDegree}/出${d.core.outDegree}）` : "无", cls: d.core ? "ok" : "" },
      { title: "构筑类型", text: d.buildType?.summary || "自然型", cls: d.buildType?.kind === "engine" ? "warn" : "ok" },
      { title: "缺环", text: d.missingLinks?.length ? `${d.missingLinks.length} 项：${d.missingLinks.map((m) => resolveToken(m.label || m.token).label).join("、")}` : "无缺环 ✓", cls: d.missingLinks?.length ? "error" : "ok" },
      { title: "孤岛", text: d.islands?.length ? d.islands.map((i) => i.piece.name).join("、") : "无孤岛 ✓", cls: d.islands?.length ? "warn" : "ok" },
      {
        title: "铺了没人收",
        text: d.unconsumedProviders?.length
          ? d.unconsumedProviders.slice(0, 3).map((u) => resolveToken(u.label || u.token).label).join("、") + (d.unconsumedProviders.length > 3 ? "…" : "")
          : "全部被消费 ✓",
        cls: "",
      },
      { title: "闭环", text: d.cycles?.length ? d.cycles.map((c) => c.pathLabel).join("；") : "无", cls: d.cycles?.length ? "reaction" : "" },
      { title: "串联", text: d.chains?.length ? d.chains.slice(0, 2).map((c) => c.label).join("；") : "无", cls: d.chains?.some((c) => c.engineChain) ? "warn" : "" },
      { title: "撞车", text: d.collisions?.length ? d.collisions.map((c) => c.matchOwner + "·" + c.matchName).join("、") : "未撞车 ✓", cls: d.collisions?.length ? "error" : "ok" },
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

  // ------------------------------------------------------------------ Phase 4: Progressive Staged Build Planner
  function getEditableStagePieces(stageId) {
    if (Array.isArray(state.customStages[stageId])) {
      return state.customStages[stageId];
    }
    const st = state.stagesReport?.stages?.[stageId];
    return st ? clone(st.pieces || []) : [];
  }

  function ensureCustomStage(stageId) {
    if (!Array.isArray(state.customStages[stageId])) {
      state.customStages[stageId] = getEditableStagePieces(stageId);
    }
    return state.customStages[stageId];
  }

  function addPieceToStage(stageId, ref) {
    const list = ensureCustomStage(stageId);
    if (list.some((p) => p.ref === ref)) {
      setStatus(`「${state.poolByRef[ref]?.name || ref}」已在该阶段阵容中。`, "warn");
      return;
    }
    const popCap = state.stagesReport?.stages?.[stageId]?.pop_cap || 9;
    const uCount = list.filter((p) => p.ref.startsWith("unit:")).length;
    if (ref.startsWith("unit:") && uCount >= popCap) {
      setStatus(`${STAGE_LABEL_ZH[stageId]}阶段人口上限为 ${popCap}，请先移除 1 名角色再添加。`, "warn");
      return;
    }
    const bp = state.poolByRef[ref] || {};
    const inFinal = state.buildPieces.some((p) => p.ref === ref);
    list.push({
      ref,
      name: bp.name || ref,
      cost: bp.cost || 1,
      star: ref.startsWith("unit:") ? (isRareRef(ref) ? 1 : stageId === "early" ? 1 : 2) : 1,
      transition: ref.startsWith("unit:") && !inFinal,
      transition_reason: ref.startsWith("unit:") && !inFinal ? "手动加入的低费过渡位" : null,
    });
    scheduleStages(true);
    setStatus(`已将「${bp.name || ref}」加入${STAGE_LABEL_ZH[stageId]}阶段。`, "ok");
  }

  function removePieceFromStage(stageId, ref) {
    const list = ensureCustomStage(stageId);
    const idx = list.findIndex((p) => p.ref === ref);
    if (idx < 0) return;
    list.splice(idx, 1);
    scheduleStages(true);
  }

  function setStageUnitStar(stageId, ref, star) {
    const list = ensureCustomStage(stageId);
    const hit = list.find((p) => p.ref === ref);
    if (!hit) return;
    hit.star = isRareRef(ref) ? 1 : clamp(Number(star) || 1, 1, 3);
    scheduleStages(true);
  }

  function resetStageToAuto(stageId) {
    delete state.customStages[stageId];
    scheduleStages(true);
    setStatus(`已将「${STAGE_LABEL_ZH[stageId]}」阶段重置为系统自动建议。`, "ok");
  }

  function scheduleStages(immediate = false) {
    clearTimeout(state.stagesTimer);
    const delay = immediate ? 30 : 180;
    state.stagesTimer = setTimeout(async () => {
      if (!state.pool) return;
      const seq = ++state.stagesSeq;
      try {
        const pack = currentBuildPack();
        const custom = Object.keys(state.customStages).length ? state.customStages : null;
        const res = await apiJson("/api/studio/stages", {
          method: "POST",
          body: { pack, custom_stages: custom },
        });
        if (seq !== state.stagesSeq) return;
        state.stagesReport = res;
        renderStagesPanel();
      } catch (err) {
        if (seq !== state.stagesSeq) return;
        $("st-stage-detail").innerHTML = `<p class="st-muted">渐进阶段计算失败：${esc(err.message)}</p>`;
      }
    }, delay);
  }

  function renderStagesPanel() {
    const tabsEl = $("st-stage-tabs");
    const detailEl = $("st-stage-detail");
    const rep = state.stagesReport;
    if (!tabsEl || !detailEl || !rep?.stages) return;

    const order = rep.stage_order || ["early", "mid", "final"];
    if (!rep.stages[state.activeStageId]) state.activeStageId = order[0];

    tabsEl.innerHTML = order
      .map((sid) => {
        const st = rep.stages[sid];
        const active = sid === state.activeStageId;
        const estN = st.established_links?.length || 0;
        const missN = st.missing_links?.length || 0;
        const transN = (st.pieces || []).filter((p) => p.transition).length;
        return `<button type="button" class="st-stage-tab${active ? " active" : ""}" role="tab" aria-selected="${active}" data-stage-tab="${esc(sid)}">
          <div class="st-stage-tab-head">
            <strong>${esc(st.label)} · R${esc(st.round_no)} (Lv${esc(st.level)})</strong>
            ${st.edited ? `<span class="st-badge warn">已自定义</span>` : `<span class="st-badge">${esc(st.unit_count)}人</span>`}
          </div>
          <div class="st-stage-tab-meta">${esc(st.odds_hint)}</div>
          <div class="st-stage-tab-pills">
            <span class="st-badge ok">成立 ${estN} 联动</span>
            ${missN ? `<span class="st-badge error">缺 ${missN}</span>` : `<span class="st-badge ok">无缺环</span>`}
            ${transN ? `<span class="st-badge warn">${transN} 过渡</span>` : ""}
          </div>
        </button>`;
      })
      .join("");

    const st = rep.stages[state.activeStageId];
    const units = (st.pieces || []).filter((p) => p.ref.startsWith("unit:"));
    const extras = (st.pieces || []).filter((p) => !p.ref.startsWith("unit:"));
    const picks = st.priority_picks || [];

    const picksHtml = picks.length
      ? `<div class="st-priority-box">
          <h4>★ 本阶段先拿这 ${picks.length} 张核心（优先锁血与启动联动）</h4>
          <div class="st-priority-list">${picks
            .map(
              (pk, i) => `<div class="st-priority-card">
                <span class="st-priority-rank">${i + 1}</span>
                ${pk.sprite ? `<img src="${esc(pk.sprite)}" alt="${esc(pk.name)}">` : ""}
                <div class="st-priority-info">
                  <strong>${esc(pk.name)} ${esc(pk.star)}★ <span class="st-badge">${esc(pk.cost)}费·${esc(pk.role_tag)}</span></strong>
                  <small>${esc(pk.reason)}</small>
                </div>
              </div>`,
            )
            .join("")}</div>
        </div>`
      : "";

    const rosterHtml = units.length
      ? `<div class="st-stage-roster">${units
          .map((u) => {
            const transBadge = u.transition
              ? `<span class="st-trans-note" title="${esc(u.transition_reason || "")}">过渡${u.replaces ? `替 ${esc(u.replaces)}` : ""} · ${esc(u.transition_reason || "")}</span>`
              : "";
            return `<div class="st-stage-unit${u.transition ? " is-transition" : ""}">
              <span class="st-slot-cost">${esc(u.cost)}费</span>
              <button type="button" class="st-slot-rm" data-stage-rm="${esc(u.ref)}" aria-label="从${esc(st.label)}移除 ${esc(u.name)}">×</button>
              ${u.sprite ? `<img src="${esc(u.sprite)}" alt="${esc(u.name)}">` : ""}
              <div class="st-roster-name">${esc(u.name)}</div>
              ${renderStarControlHtml(u.ref, u.star || 1, "data-stage-star")}
              ${transBadge}
            </div>`;
          })
          .join("")}</div>`
      : `<p class="st-muted">本阶段暂无角色，点击下方「+ 给本阶段加零件」添加。</p>`;

    const extrasHtml = extras.length
      ? `<div class="st-extras-strip"><span>本阶段配件：</span>${extras
          .map((e) => `<span class="st-extra-pill">${esc(e.name)} <button type="button" data-stage-rm="${esc(e.ref)}" aria-label="移除 ${esc(e.name)}">×</button></span>`)
          .join("")}</div>`
      : "";

    const estLinks = st.established_links || [];
    const missLinks = st.missing_links || [];
    const rxLinks = st.active_reactions || [];

    const estHtml =
      estLinks
        .map(
          (l) =>
            `<span class="st-tok-prov" title="${esc(l.providers.join("/") + " → " + l.consumers.join("/"))}">✓ ${esc(resolveToken(l.label || l.token).label)}${l.rare ? "★" : ""}（${esc(l.providers[0])}→${esc(l.consumers[0])}）</span>`,
        )
        .join("") +
      rxLinks.map((rx) => `<span class="st-badge reaction">✸ ${esc(rx.name)}</span>`).join("");

    const missHtml = missLinks
      .map((m) => {
        const lbl = resolveToken(m.label || m.token).label;
        const cands = (m.candidates || [])
          .filter((c) => c.kind !== "unit" || Number(c.cost || 1) <= st.max_cost)
          .slice(0, 2);
        const candBtns = cands
          .map((c) => `<button type="button" class="st-cand-btn" data-stage-add-ref="${esc(c.ref)}">+ ${esc(c.name)}</button>`)
          .join("");
        return `<div class="st-row" style="gap:4px">
          <span class="st-tok-need">缺 · ${esc(lbl)}${m.rare ? "★" : ""}</span>
          ${candBtns}
        </div>`;
      })
      .join("");

    detailEl.innerHTML = `
      <div class="st-stage-toolbar">
        <div>
          <strong>${esc(st.title)}</strong>
          <span class="st-muted" style="margin-left:8px">人口 ${esc(st.unit_count)}/${esc(st.pop_cap)} · 牌面成本 ${esc(st.raw_card_gold)} 金</span>
        </div>
        <div class="st-row">
          <button type="button" class="st-btn sm primary" id="st-stage-add-btn">+ 给本阶段加零件</button>
          ${st.edited ? `<button type="button" class="st-btn sm" id="st-stage-reset-btn">重置自动建议</button>` : ""}
          <button type="button" class="st-btn sm gold" id="st-stage-sim-btn">⚡ 测本阶段强度</button>
          <button type="button" class="st-btn sm" id="st-stage-playtest-btn">▶ 进靶场试玩</button>
        </div>
      </div>
      ${picksHtml}
      ${rosterHtml}
      ${extrasHtml}
      <div class="st-stage-links-row">
        <div class="st-stage-link-card ok">
          <h4>✓ 已成立联动（${estLinks.length}${rxLinks.length ? ` · ✸${rxLinks.length}` : ""}）</h4>
          <div class="st-link-pills">${estHtml || `<span class="st-muted">本阶段尚未连成显式联动，可加低费启动器</span>`}</div>
        </div>
        <div class="st-stage-link-card ${missLinks.length ? "miss" : "ok"}">
          <h4>${missLinks.length ? `⚠ 还缺的联动（${missLinks.length}）` : "✓ 本阶段无缺环"}</h4>
          <div class="st-link-pills">${missHtml || `<span class="st-muted">当前阶段所有需要条件均已满足</span>`}</div>
        </div>
      </div>
      <div class="st-graph-box">
        <div class="st-graph-box-head">
          <strong>${esc(st.label)}阶段联动图（已成立 vs 还缺）</strong>
          <small>实线 = 已成立 · 虚红 = 仍缺制造者</small>
        </div>
        <div class="st-graph-svg-wrap">${renderSynergySvgHtml(st.graph, { svgIdPrefix: `st-stg-${st.id}`, interactive: false })}</div>
        <div class="st-graph-mobile-wrap">${renderSynergyMobileHtml(st.graph, { interactive: false })}</div>
      </div>
    `;
  }

  // ------------------------------------------------------------------ Phase 4: Strength Simulation & Replay Modal
  function buildStagesPayloadForSim() {
    const out = {};
    for (const sid of ["early", "mid", "final"]) {
      if (Array.isArray(state.customStages[sid])) {
        out[sid] = state.customStages[sid];
      }
    }
    return Object.keys(out).length ? out : null;
  }

  function renderStrengthSimEmpty() {
    const box = $("st-sim-results");
    if (!box) return;
    box.innerHTML = `<p class="st-muted">点击「运行强度模拟」：后台将用固定种子与同阶段真实机器人对战，给出各阶段胜率与 95% 置信区间、三阶段强度曲线、主要输出和机制贡献，点任一场可直接看回放。</p>`;
  }

  function stopStrengthSimPolling() {
    clearTimeout(state.simPollTimer);
    state.simPollTimer = null;
    state.simPollSeq++;
  }

  async function runStrengthSim(overrideScope = null) {
    if (overrideScope) {
      state.simScope = overrideScope;
      document.querySelectorAll("[data-sim-scope]").forEach((b) => {
        const act = b.dataset.simScope === overrideScope;
        b.classList.toggle("active", act);
        b.setAttribute("aria-checked", String(act));
      });
    }
    if (buildUnitPieces().length === 0) {
      setStatus("请先在构筑组合板添加至少 1 名角色后再运行强度模拟。", "warn");
      return;
    }

    stopStrengthSimPolling();
    const mySeq = ++state.simPollSeq;
    state.simRunning = true;
    const runBtn = $("st-sim-run");
    runBtn.disabled = true;
    runBtn.textContent = "模拟中…";

    const progBox = $("st-sim-progress");
    progBox.hidden = false;
    $("st-sim-progress-text").textContent = "正在派发后台对局（同阶段真实机器人阵容）…";
    $("st-sim-progress-meta").textContent = "0%";
    $("st-sim-bar-fill").style.width = "4%";

    const seed = clamp(parseInt($("st-sim-seed").value, 10) || 2026, 0, 4294967295);
    const reqBody = {
      pack: currentBuildPack(),
      stages: buildStagesPayloadForSim(),
      stage: state.simScope,
      opponent_filter: state.simOpponentFilter,
      battles_per_stage: state.simCount,
      seed,
      overrides: state.spec && !isProposalSpec(state.spec) ? { [state.spec.id]: clone(state.spec) } : {},
    };

    try {
      const started = await apiJson("/api/studio/strength-sim", { method: "POST", body: reqBody });
      if (mySeq !== state.simPollSeq) return;
      const jobId = started.job_id;
      const poll = async () => {
        if (mySeq !== state.simPollSeq) return;
        try {
          const st = await apiJson(`/api/studio/strength-sim?job_id=${encodeURIComponent(jobId)}`);
          if (mySeq !== state.simPollSeq) return;
          const pct = clamp(Number(st.pct || 0), 0, 100);
          const stageLbl = STAGE_LABEL_ZH[st.current_stage] || st.current_stage || "";
          $("st-sim-progress-text").textContent = `正在模拟 ${stageLbl}阶段 · ${st.completed}/${st.total} 场`;
          $("st-sim-progress-meta").textContent = `${pct}% · ${(Number(st.elapsed_ms || 0) / 1000).toFixed(1)}s`;
          $("st-sim-bar-fill").style.width = `${Math.max(4, pct)}%`;

          if (st.status === "done" && st.result) {
            state.simRunning = false;
            runBtn.disabled = false;
            runBtn.textContent = "⚔ 运行强度模拟";
            progBox.hidden = true;
            state.simResult = st.result;
            const availStages = Object.keys(st.result.stages || {});
            state.simActiveStage = availStages.includes("final") ? "final" : availStages[0] || "final";
            state.simMatchFilter = "all";
            $("st-sim-timing").textContent = `已完成 ${st.result.total_battles} 场 · 耗时 ${(st.result.elapsed_ms / 1000).toFixed(2)}s · 种子 ${st.result.seed}`;
            renderStrengthSimResults(st.result);
            setStatus(`强度模拟完成（${st.result.total_battles} 场，耗时 ${(st.result.elapsed_ms / 1000).toFixed(2)}s）：${st.result.diagnosis}`, "ok");
            return;
          }
          if (st.status === "error") {
            throw new Error(st.error || "强度模拟失败");
          }
          state.simPollTimer = setTimeout(poll, 220);
        } catch (err) {
          if (mySeq !== state.simPollSeq) return;
          state.simRunning = false;
          runBtn.disabled = false;
          runBtn.textContent = "⚔ 运行强度模拟";
          progBox.hidden = true;
          setStatus("强度模拟失败：" + err.message, "error");
        }
      };
      state.simPollTimer = setTimeout(poll, 160);
    } catch (err) {
      if (mySeq !== state.simPollSeq) return;
      state.simRunning = false;
      runBtn.disabled = false;
      runBtn.textContent = "⚔ 运行强度模拟";
      progBox.hidden = true;
      const ruleErrs = Array.isArray(err.data?.rule_errors) && err.data.rule_errors.length ? err.data.rule_errors : null;
      if (ruleErrs) {
        state.simResult = null;
        const box = $("st-sim-results");
        if (box) {
          box.innerHTML = `<div class="st-feas-alerts" role="alert">${ruleErrs
            .map((m) => `<div class="st-feas-alert">⛔ ${esc(m)}</div>`)
            .join("")}</div><p class="st-muted" style="margin-top:6px">规则校验未通过，已拦截非法阵容的强度模拟（不会产出胜率）。请先修正阵容冲突后重试。</p>`;
        }
      }
      setStatus("启动强度模拟失败：" + err.message, "error");
    }
  }

  function renderStrengthCurveSvg(curve) {
    if (!curve || !curve.length) return "";
    const W = 640;
    const H = 200;
    const padL = 74;
    const padR = 76;
    const padT = 26;
    const padB = 34;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const yOf = (wr) => padT + (1 - clamp(wr, 0, 1)) * plotH;
    const xOf = (idx) => (curve.length === 1 ? padL + plotW / 2 : padL + (idx / (curve.length - 1)) * plotW);

    const parts = [`<svg class="st-sim-curve-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="各阶段胜率与95%置信区间曲线">`];

    // Gridlines 0%, 25%, 50%, 75%, 100%
    for (const g of [0, 0.25, 0.5, 0.75, 1]) {
      const y = yOf(g);
      const isHalf = Math.abs(g - 0.5) < 1e-6;
      parts.push(
        `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="${isHalf ? "#b8923f" : "#ddd3b7"}" stroke-width="${isHalf ? 1.4 : 1}" ${isHalf ? 'stroke-dasharray="5 4"' : ""}></line>`,
      );
      parts.push(`<text x="${padL - 8}" y="${y + 4}" text-anchor="end" font-size="10.5" fill="${isHalf ? "#8c6513" : "#646854"}">${Math.round(g * 100)}%</text>`);
    }

    // Shaded CI ribbon when >= 2 stages
    if (curve.length >= 2) {
      const upper = curve.map((c, i) => `${xOf(i)},${yOf(c.ci_high)}`).join(" ");
      const lower = [...curve].reverse().map((c, revI) => `${xOf(curve.length - 1 - revI)},${yOf(c.ci_low)}`).join(" ");
      parts.push(`<polygon points="${upper} ${lower}" fill="rgba(45, 74, 61, 0.12)"></polygon>`);
      const linePts = curve.map((c, i) => `${xOf(i)},${yOf(c.win_rate)}`).join(" ");
      parts.push(`<polyline points="${linePts}" fill="none" stroke="#2d4a3d" stroke-width="2.6" stroke-linejoin="round"></polyline>`);
    }

    // Per-stage CI whisker + point + label
    curve.forEach((c, i) => {
      const x = xOf(i);
      const y = yOf(c.win_rate);
      const yLo = yOf(c.ci_low);
      const yHi = yOf(c.ci_high);
      const isAct = c.stage === state.simActiveStage;
      const col = c.win_rate >= 0.6 ? "#26694a" : c.win_rate >= 0.45 ? "#b8923f" : "#b83227";
      parts.push(`<g data-sim-curve-stage="${esc(c.stage)}" style="cursor:pointer">
        <line x1="${x}" y1="${yHi}" x2="${x}" y2="${yLo}" stroke="${col}" stroke-width="2"></line>
        <line x1="${x - 6}" y1="${yHi}" x2="${x + 6}" y2="${yHi}" stroke="${col}" stroke-width="1.8"></line>
        <line x1="${x - 6}" y1="${yLo}" x2="${x + 6}" y2="${yLo}" stroke="${col}" stroke-width="1.8"></line>
        <circle cx="${x}" cy="${y}" r="${isAct ? 7 : 5.5}" fill="${col}" stroke="#fffdf5" stroke-width="2"></circle>
        <text x="${x}" y="${Math.max(13, yHi - 7)}" text-anchor="middle" font-size="11.5" font-weight="700" fill="${col}">${Math.round(c.win_rate * 100)}% [${Math.round(c.ci_low * 100)}–${Math.round(c.ci_high * 100)}%]</text>
        <text x="${x}" y="${H - 12}" text-anchor="middle" font-size="12" font-weight="${isAct ? "700" : "500"}" fill="${isAct ? "#2d4a3d" : "#646854"}">${esc(c.label)} · R${esc(c.round_no)}</text>
      </g>`);
    });

    parts.push("</svg>");
    return parts.join("");
  }

  function renderLoadoutAuditHtml(actualLoadout, droppedAccessories, loadoutSource, opponentInfo = null) {
    const units = Array.isArray(actualLoadout) ? actualLoadout : [];
    const dropped = Array.isArray(droppedAccessories) ? droppedAccessories : [];
    if (!units.length && !dropped.length && !opponentInfo) return "";

    const sourceLabel =
      loadoutSource === "v2"
        ? "build-pack.v2 精确绑定"
        : loadoutSource === "v1_migrated"
          ? "v1 自动兼容迁移"
          : loadoutSource === "mixed"
            ? "v2 绑定 + v1 兼容迁移"
            : "标准装配";
    const sourceTone = loadoutSource === "v2" ? "ok" : "warn";
    const oppLine = opponentInfo?.label
      ? `<span class="st-badge">${esc(opponentInfo.label)}${opponentInfo.terrain ? ` · 地形 ${esc(TERRAIN_ZH[opponentInfo.terrain] || opponentInfo.terrain)}` : ""}</span>`
      : "";

    const cardsHtml = units
      .map((u) => {
        const nameDisp =
          u.battle_name && u.battle_name !== u.name ? `${u.name}（${u.star}★·${u.battle_name}）` : `${u.name}（${u.star}★）`;
        const gearBadges = [];
        if (u.technique_name) {
          const srcTag = u.technique_source === "v1_migrated" ? "·迁移" : "";
          gearBadges.push(`<span class="st-badge ok">技：${esc(u.technique_name)}${srcTag}</span>`);
        } else {
          gearBadges.push(`<span class="st-badge">技：无</span>`);
        }
        if (u.item_name) {
          const srcTag = u.item_source === "v1_migrated" ? "·迁移" : "";
          gearBadges.push(`<span class="st-badge ok">装：${esc(u.item_name)}${srcTag}</span>`);
        } else {
          gearBadges.push(`<span class="st-badge">装：无</span>`);
        }
        if (u.route_name) {
          const rTag = u.route_source === "bound" ? "手选" : "自动";
          gearBadges.push(`<span class="st-badge warn">路：${esc(u.route_name)}（${rTag}）</span>`);
        }
        const posStr = Array.isArray(u.pos) && u.pos.length === 2 ? `(${u.pos[0]},${u.pos[1]})` : "";
        return `<div class="st-loadout-unit-card" data-actual-unit="${esc(u.ref || "")}">
          <div class="st-loadout-unit-head">
            <strong>${esc(nameDisp)}</strong>
            ${posStr ? `<small class="st-muted">格 ${esc(posStr)}</small>` : ""}
          </div>
          <div class="st-loadout-unit-gear">${gearBadges.join("")}</div>
        </div>`;
      })
      .join("");

    const droppedHtml = dropped.length
      ? `<div class="st-dropped-box" role="alert">
          <strong>⚠ 有 ${dropped.length} 项配件未装配（未静默丢弃）：</strong>
          ${dropped.map((d) => `<div>• ${esc(d.name || d.id || d.ref)}：${esc(d.reason || "未能装配")}</div>`).join("")}
        </div>`
      : "";

    return `
      <div class="st-loadout-audit-head">
        <div class="st-row">
          <strong>本场实际出战装配核对（与回放脚本逐项一致）</strong>
          <span class="st-badge ${sourceTone}">${esc(sourceLabel)}</span>
        </div>
        ${oppLine}
      </div>
      ${cardsHtml ? `<div class="st-loadout-audit-grid">${cardsHtml}</div>` : ""}
      ${droppedHtml}
    `;
  }

  function renderStrengthSimResults(res) {
    const box = $("st-sim-results");
    if (!box || !res) return;
    const stages = res.stages || {};
    const stageKeys = Object.keys(stages);
    if (!stageKeys.length) {
      renderStrengthSimEmpty();
      return;
    }
    if (!stages[state.simActiveStage]) state.simActiveStage = stageKeys[0];
    const st = stages[state.simActiveStage];

    const stagePills = stageKeys
      .map((sid) => {
        const s = stages[sid];
        const act = sid === state.simActiveStage;
        return `<button type="button" class="st-chip${act ? " active" : ""}" data-sim-stage-tab="${esc(sid)}">${esc(s.label)}（${Math.round(s.win_rate * 100)}% · ${s.battles}场）</button>`;
      })
      .join("");

    const maxDmg = Math.max(1, ...(st.unit_stats || []).map((u) => u.avg_damage || 0));
    const unitBarsHtml = (st.unit_stats || [])
      .map((u) => {
        const pct = Math.round((u.avg_damage / maxDmg) * 100);
        return `<div class="st-bar-item">
          <div class="st-bar-item-head">
            <strong>${esc(u.name)}</strong>
            <span>场均 ${Math.round(u.avg_damage)}（${Math.round(u.damage_share * 100)}%）· 存活 ${Math.round(u.survival_rate * 100)}%</span>
          </div>
          <div class="st-bar-track"><div class="st-bar-fill" style="width:${Math.max(4, pct)}%"></div></div>
        </div>`;
      })
      .join("");

    const mechs = st.mechanic_contributions || [];
    const maxImp = Math.max(1, ...mechs.map((m) => m.avg_impact || 0));
    const mechBarsHtml = mechs.length
      ? mechs
          .map((m) => {
            const pct = Math.round((m.avg_impact / maxImp) * 100);
            const parts = [];
            if (m.avg_damage > 0) parts.push(`伤 ${Math.round(m.avg_damage)}`);
            if (m.avg_shield_heal > 0) parts.push(`盾/疗 ${Math.round(m.avg_shield_heal)}`);
            if (m.avg_prevented > 0) parts.push(`减伤 ${Math.round(m.avg_prevented)}`);
            const detail = parts.length ? parts.join(" · ") : `影响 ${Math.round(m.avg_impact)}`;
            return `<div class="st-bar-item">
              <div class="st-bar-item-head">
                <strong>${esc(m.label)}</strong>
                <span>${esc(detail)} · 触发 ${m.avg_triggers}次</span>
              </div>
              <div class="st-bar-track"><div class="st-bar-fill mech" style="width:${Math.max(4, pct)}%"></div></div>
            </div>`;
          })
          .join("")
      : `<p class="st-muted">本阶段未记录到显式机制收益。</p>`;

    const oppSummary = (st.by_opponent || [])
      .map((o) => `${o.label.replace("机器人", "")} ${Math.round(o.win_rate * 100)}%`)
      .join(" · ");

    const allMatches = st.matches || [];
    const shownMatches = allMatches.filter((m) => {
      if (state.simMatchFilter === "win") return m.outcome === "win";
      if (state.simMatchFilter === "loss") return m.outcome === "loss";
      return true;
    });

    const matchesHtml = shownMatches
      .map((m) => {
        const badgeCls = m.outcome === "win" ? "ok" : m.outcome === "loss" ? "error" : "warn";
        const badgeTxt = m.outcome === "win" ? "胜" : m.outcome === "loss" ? "负" : "平";
        const tZh = TERRAIN_ZH[m.terrain] || m.terrain;
        return `<div class="st-match-row ${esc(m.outcome)}">
          <div class="st-match-info">
            <span class="st-badge ${badgeCls}">${badgeTxt}</span>
            <strong>种子 ${esc(m.seed)}</strong>
            <span class="st-badge">${esc(tZh)}</span>
            <span class="st-match-opp">vs ${esc(m.opponent_label)}</span>
            <span class="st-match-opp">存活 ${esc(m.survivors_a)}:${esc(m.survivors_b)} · ${esc(m.duration)}s</span>
          </div>
          <button type="button" class="st-btn sm primary" data-replay-stage="${esc(st.stage)}" data-replay-match="${esc(m.match_id)}">▶ 看回放</button>
        </div>`;
      })
      .join("");

    const stageLoadoutHtml = renderLoadoutAuditHtml(st.actual_loadout, st.dropped_accessories, st.loadout_source);

    box.innerHTML = `
      <div class="st-sim-verdict">${esc(res.diagnosis)} <small style="font-weight:400;opacity:0.8">（${res.total_battles} 场 · ${(res.elapsed_ms / 1000).toFixed(2)}s · 种子 ${res.seed}）</small></div>
      <div class="st-sim-curve-box">
        <div class="st-graph-box-head">
          <strong>阶段强度曲线（胜率 + 95% Wilson 置信区间）</strong>
          <small>点击曲线节点或下方标签切换阶段详情</small>
        </div>
        ${renderStrengthCurveSvg(res.curve)}
        <div class="st-sim-stage-pills">${stagePills}</div>
      </div>
      <div class="st-sim-kpis">
        <dl class="st-feas-kpi${st.win_rate < 0.45 ? " danger" : ""}">
          <dt>${esc(st.label)}胜率（95% 置信区间）</dt>
          <dd>${(st.win_rate * 100).toFixed(1)}%<small>[${(st.ci_low * 100).toFixed(1)}% – ${(st.ci_high * 100).toFixed(1)}%]</small></dd>
        </dl>
        <dl class="st-feas-kpi">
          <dt>胜 / 负 / 平</dt>
          <dd>${st.wins}胜 ${st.losses}负${st.draws ? ` ${st.draws}平` : ""}<small>共 ${st.battles} 场 · ${st.unit_count} 人出战</small></dd>
        </dl>
        <dl class="st-feas-kpi">
          <dt>场均存活 / 时长</dt>
          <dd>${st.avg_survivors} vs ${st.avg_enemy_survivors}<small>场均战斗 ${st.avg_duration} 秒</small></dd>
        </dl>
        <dl class="st-feas-kpi">
          <dt>对阵流派拆解</dt>
          <dd style="font-size:12px;line-height:1.45;font-weight:600">${esc(oppSummary || "—")}</dd>
        </dl>
      </div>
      ${stageLoadoutHtml ? `<div class="st-loadout-audit">${stageLoadoutHtml}</div>` : ""}
      <div class="st-sim-breakdowns">
        <div class="st-sim-card">
          <h4>主要输出与存活（${esc(st.label)}）</h4>
          <div class="st-bar-list">${unitBarsHtml}</div>
        </div>
        <div class="st-sim-card">
          <h4>机制与联动贡献（${esc(st.label)}）</h4>
          <div class="st-bar-list">${mechBarsHtml}</div>
        </div>
      </div>
      <div class="st-sim-card">
        <div class="st-match-list-head">
          <h4>单场明细与回放（${shownMatches.length}/${allMatches.length} 场 · 点任一场复用靶场回放）</h4>
          <div class="st-row">
            <button type="button" class="st-chip${state.simMatchFilter === "all" ? " active" : ""}" data-sim-mfilter="all">全部 (${allMatches.length})</button>
            <button type="button" class="st-chip${state.simMatchFilter === "win" ? " active" : ""}" data-sim-mfilter="win">只看胜 (${st.wins})</button>
            <button type="button" class="st-chip${state.simMatchFilter === "loss" ? " active" : ""}" data-sim-mfilter="loss">只看负 (${st.losses})</button>
          </div>
        </div>
        <div class="st-match-list">${matchesHtml || `<p class="st-muted">当前筛选下没有对局记录。</p>`}</div>
      </div>
    `;
  }

  function openMatchReplayModal(stageId, matchId, triggerEl = null) {
    const st = state.simResult?.stages?.[stageId];
    const match = st?.matches?.find((m) => m.match_id === matchId);
    if (!st || !match) return;

    const stagePieces = getEditableStagePieces(stageId);
    const stagePack = {
      schema_version: 2,
      kind: "build_pack",
      game: "poketactics",
      id: `${state.buildId}_${stageId}`,
      name: `${state.buildName} · ${st.label}`,
      pieces: stagePieces.map((p) => {
        const entry = { ref: p.ref };
        if (p.ref.startsWith("unit:")) {
          entry.star = p.star || 1;
          if (p.route) entry.route = p.route;
          if (p.technique) entry.technique = p.technique;
          if (p.item) entry.item = p.item;
          if (Array.isArray(p.pos) && p.pos.length === 2) entry.pos = [p.pos[0], p.pos[1]];
        }
        return entry;
      }),
    };

    const outcomeZh = match.outcome === "win" ? "我方胜" : match.outcome === "loss" ? "我方负" : "平局";
    const tZh = TERRAIN_ZH[match.terrain] || match.terrain;
    let modalRend = null;
    let modalRaf = 0;
    let modalPlaying = false;
    let modalP = 0;
    let modalSpeed = 1;
    let modalLastRaf = 0;
    let closed = false;

    const stopModalPlay = () => {
      modalPlaying = false;
      cancelAnimationFrame(modalRaf);
    };

    openUnifiedModal({
      title: `模拟回放 · ${st.label}阶段（${outcomeZh}）`,
      subtitle: `种子 ${match.seed} · 地形 ${tZh} · 对阵 ${match.opponent_label}`,
      size: "lg",
      triggerEl,
      renderBody: async (body) => {
        body.innerHTML = `<div class="st-modal-replay-wrap">
          <div class="st-modal-replay-screen">
            <canvas id="st-modal-replay-canvas" width="960" height="640" aria-label="强度模拟战斗回放"></canvas>
            <div id="st-modal-replay-loading" class="st-screen-empty">正在以相同种子与阵型重演本场战斗…</div>
          </div>
          <div class="st-transport">
            <div class="st-transport-row">
              <div class="st-row">
                <button id="st-mr-play" type="button" class="st-btn sm primary" disabled>▶ 播放</button>
                <div class="st-seg-group" id="st-mr-speed">
                  <button type="button" class="st-seg-btn" data-mr-speed="0.5">0.5×</button>
                  <button type="button" class="st-seg-btn active" data-mr-speed="1">1×</button>
                  <button type="button" class="st-seg-btn" data-mr-speed="2">2×</button>
                </div>
              </div>
              <span id="st-mr-clock" class="st-clock">0.00 s / 0.00 s</span>
            </div>
            <input id="st-mr-seek" class="st-seek" type="range" min="0" max="1" step="0.01" value="0" disabled aria-label="回放进度条">
          </div>
          <div id="st-mr-trace" class="st-muted">正在提取关键触发日志…</div>
        </div>`;

        try {
          const playRes = await apiJson("/api/studio/playtest", {
            method: "POST",
            body: {
              schema_version: 1,
              kind: "playtest_request",
              game: "poketactics",
              overrides: state.spec && !isProposalSpec(state.spec) ? { [state.spec.id]: clone(state.spec) } : {},
              build: stagePack,
              opponent: "custom",
              opponent_team: match.opponent_team,
              terrain: match.terrain,
              seed: match.seed,
              compare: "none",
              use_formation: true,
              include_script: true,
            },
          });
          if (closed) return;
          const PB = window.PokeBattle;
          const canvas = body.querySelector("#st-modal-replay-canvas");
          const loading = body.querySelector("#st-modal-replay-loading");
          const playBtn = body.querySelector("#st-mr-play");
          const seekEl = body.querySelector("#st-mr-seek");
          const clockEl = body.querySelector("#st-mr-clock");
          const traceEl = body.querySelector("#st-mr-trace");
          if (!PB?.BattleRenderer || !playRes.script) {
            loading.textContent = "未能生成回放脚本。";
            return;
          }

          modalRend = new PB.BattleRenderer(canvas, playRes.script, { pack: state.pack, style: "classic" });
          loading.hidden = true;
          const dur = Math.max(0.01, Number(modalRend.duration || playRes.script.clock?.duration || 1));
          seekEl.max = String(dur);
          seekEl.disabled = false;
          playBtn.disabled = false;

          const seekModal = (t) => {
            modalP = clamp(t, 0, dur);
            if (modalRend) modalRend.render(Math.min(modalP, modalRend.duration));
            seekEl.value = String(modalP);
            clockEl.textContent = `${modalP.toFixed(2)} s / ${dur.toFixed(2)} s`;
          };

          const tickModal = (now) => {
            if (!modalPlaying || closed) return;
            const dt = Math.min(0.1, (now - modalLastRaf) / 1000);
            modalLastRaf = now;
            const next = modalP + dt * modalSpeed;
            if (next >= dur) {
              seekModal(dur);
              stopModalPlay();
              playBtn.textContent = "▶ 播放";
              return;
            }
            seekModal(next);
            modalRaf = requestAnimationFrame(tickModal);
          };

          playBtn.addEventListener("click", () => {
            if (modalPlaying) {
              stopModalPlay();
              playBtn.textContent = "▶ 播放";
            } else {
              if (modalP >= dur - 0.01) modalP = 0;
              modalPlaying = true;
              modalLastRaf = performance.now();
              playBtn.textContent = "⏸ 暂停";
              modalRaf = requestAnimationFrame(tickModal);
            }
          });
          seekEl.addEventListener("input", () => {
            stopModalPlay();
            playBtn.textContent = "▶ 播放";
            seekModal(Number(seekEl.value));
          });
          body.querySelectorAll("[data-mr-speed]").forEach((btn) => {
            btn.addEventListener("click", () => {
              body.querySelectorAll("[data-mr-speed]").forEach((b) => b.classList.remove("active"));
              btn.classList.add("active");
              modalSpeed = Number(btn.dataset.mrSpeed) || 1;
            });
          });

          // Render concise trace (click to jump)
          const rows = (playRes.trace || []).filter((r) => r.result === "fired" || r.result === "reaction").slice(0, 30);
          traceEl.innerHTML = renderTraceListHtml(rows, "本场无显式专属触发记录。");
          traceEl.querySelectorAll(".st-trace-item").forEach((li) => {
            li.addEventListener("click", () => {
              stopModalPlay();
              playBtn.textContent = "▶ 播放";
              seekModal(Number(li.dataset.pt) || 0);
            });
          });

          // Jump to a lively mid-battle moment (>= 0.8s) so opening frame shows active combat & sprites
          const livelyRow = rows.find((r) => (typeof r.pt === "number" ? r.pt : r.t) >= 0.8);
          const startPt = livelyRow
            ? typeof livelyRow.pt === "number"
              ? livelyRow.pt
              : livelyRow.t
            : Math.min(1.5, dur * 0.25);
          seekModal(startPt);

          // Upgrade to PMD asynchronously
          if (state.spriteStyle === "pmd" && PB.loadPmd) {
            try {
              const pmd = await PB.loadPmd(playRes.script);
              if (!closed && modalRend) {
                await modalRend.setStyle("pmd", pmd);
                seekModal(modalP);
              }
            } catch {
              // stay classic
            }
          } else if (modalRend?.ready) {
            modalRend.ready.then(() => {
              if (!closed) seekModal(modalP);
            });
          }
        } catch (err) {
          if (!closed) {
            const loading = body.querySelector("#st-modal-replay-loading");
            if (loading) loading.textContent = "回放加载失败：" + err.message;
          }
        }
      },
      onClose: () => {
        closed = true;
        stopModalPlay();
        if (modalRend) {
          modalRend.destroy();
          modalRend = null;
        }
      },
    });
  }

  // ------------------------------------------------------------------ Target Range Playtest & Replay (Panel 06–08)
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

    const focusKey = state.selectedId;
    const firstInteresting = (run.trace || []).find((r) => r.key === focusKey && r.team === 0);
    const startP = firstInteresting && typeof firstInteresting.pt === "number" ? firstInteresting.pt : 0;

    seekTo(startP);
    const auditBox = $("st-arena-loadout");
    if (auditBox) {
      const auditHtml = renderLoadoutAuditHtml(
        run.actual_loadout || state.playtestResult?.actual_loadout,
        run.dropped_accessories || state.playtestResult?.dropped_accessories,
        run.loadout_source || state.playtestResult?.loadout_source,
        run.opponent_info || state.playtestResult?.opponent_info,
      );
      if (auditHtml) {
        auditBox.hidden = false;
        auditBox.innerHTML = auditHtml;
      } else {
        auditBox.hidden = true;
        auditBox.replaceChildren();
      }
    }
    renderHighlights(run);
    renderTrace(run);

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
        // Fallback silently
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
      { label: "首次触发", val: fmtSec(hi.first_fire), base: bhi ? `原版 ${fmtSec(bhi.first_fire)}` : "", delta: deltaBadge(hi.first_fire, bhi?.first_fire, false, (d) => `${d > 0 ? "+" : ""}${d.toFixed(2)}s`) },
      { label: "触发次数 ✓", val: String(hi.fires), base: bhi ? `原版 ${bhi.fires}` : "", delta: deltaBadge(hi.fires, bhi?.fires, true) },
      { label: "落空次数 ✗", val: String(hi.misses), base: bhi ? `原版 ${bhi.misses}` : "", delta: deltaBadge(hi.misses, bhi?.misses, false) },
      { label: "最大一击", val: String(hi.biggest_hit), base: bhi ? `原版 ${bhi.biggest_hit}` : "", delta: deltaBadge(hi.biggest_hit, bhi?.biggest_hit, true) },
      { label: "1秒连锁深度", val: String(hi.chain_max), base: bhi ? `原版 ${bhi.chain_max}` : "", delta: deltaBadge(hi.chain_max, bhi?.chain_max, true) },
      { label: "机制伤害占比", val: fmtPct(hi.share_of_damage), base: bhi ? `原版 ${fmtPct(bhi.share_of_damage)}` : "", delta: deltaBadge(hi.share_of_damage, bhi?.share_of_damage, true, (d) => `${d > 0 ? "+" : ""}${(d * 100).toFixed(1)}%`) },
    ];

    $("st-highlights").innerHTML = cards
      .map((c) => `<div class="st-hl-card"><dt>${esc(c.label)}</dt><dd>${esc(c.val)}${c.delta}<span class="st-hl-base">${esc(c.base)}</span></dd></div>`)
      .join("");
  }

  function traceMatchesEdgeFilter(row, ef) {
    if (!ef) return true;
    const tok = ef.token || "";
    const lbl = ef.label || tok;
    const alts = tok.split("|").map((s) => s.trim()).filter(Boolean);
    const rowTokens = Array.isArray(row.out?.tokens) ? row.out.tokens : [];
    for (const rt of rowTokens) {
      if (rt === tok || alts.includes(rt)) return true;
      if ((rt === "岩墙" && alts.includes("被挡住")) || (tok === "岩墙" && rt === "被挡住")) return true;
    }
    const hay = `${row.name || ""} ${(row.why || []).join(" ")} ${JSON.stringify(row.out || {})}`;
    if (lbl && hay.includes(lbl)) return true;
    for (const alt of alts) {
      const altLbl = resolveToken(alt).label;
      if (altLbl && hay.includes(altLbl)) return true;
    }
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
      return `<p class="st-muted" style="padding:6px 0">${esc(emptyText)}</p>`;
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

  function renderFocusDiagCardHtml(diag, allRowsCount, filteredRowsCount, sideTitle = "") {
    if (!diag) return "";
    const isZeroFire = Number(diag.fires || 0) === 0;
    if (!isZeroFire) return "";

    const survLabel = !diag.in_team
      ? "未上场"
      : diag.survived
        ? `存活全程（${Number(diag.battle_duration || 0).toFixed(2)}s）`
        : `于 ${Number(diag.death_time ?? diag.battle_duration ?? 0).toFixed(2)}s 阵亡`;
    const castLabel = `施法 ${diag.casts ?? 0} 次（普攻 ${diag.attacks ?? 0} 次）`;
    const closest = diag.closest_miss;
    const closestHtml = closest
      ? `<span class="st-badge error">最近未通过（${Number(closest.t).toFixed(2)}s）：${esc((closest.failed || []).join("；"))}</span>`
      : `<span class="st-badge warn">${diag.in_team ? "未进入条件判定" : "焦点角色未出战"}</span>`;

    const actionBtns = [];
    if (closest && typeof closest.pt === "number") {
      actionBtns.push(
        `<button type="button" class="st-btn sm gold" data-jump-pt="${closest.pt}">⏭ 定位到最近落空 (${Number(closest.t).toFixed(2)}s)</button>`,
      );
    }
    if (state.traceFilter !== "all" && allRowsCount > 0) {
      actionBtns.push(
        `<button type="button" class="st-btn sm primary" data-switch-trace-all="1">查看全部单位日志（共 ${allRowsCount} 条）</button>`,
      );
    }

    return `<div class="st-zero-trigger-card" role="status">
      <div class="st-zero-trigger-head">
        <strong>⚠ ${sideTitle ? `${esc(sideTitle)} · ` : ""}焦点主角「${esc(diag.focus_name || diag.focus_key)}」本场触发 0 次</strong>
        <span class="st-badge warn">0 触发诊断</span>
      </div>
      <div class="st-zero-trigger-kpis">
        <span class="st-badge">${esc(survLabel)}</span>
        <span class="st-badge">${esc(castLabel)}</span>
        ${closestHtml}
      </div>
      <p class="st-zero-trigger-summary">${esc(diag.summary || "")}</p>
      ${actionBtns.length ? `<div class="st-zero-trigger-actions">${actionBtns.join("")}</div>` : ""}
    </div>`;
  }

  function renderTrace(run) {
    const box = $("st-trace-container");
    const varAll = run.trace || [];
    const baseAll = run.baseline?.trace || [];
    const varRows = filterTraceRows(varAll);
    const baseRows = filterTraceRows(baseAll);
    const varDiag = run.focus_diagnostics || state.playtestResult?.focus_diagnostics || null;
    const baseDiag = run.baseline?.focus_diagnostics || null;

    const emptyHint = (allCount, hasDiag) => {
      if (hasDiag) return "";
      const switchBtn =
        state.traceFilter !== "all" && allCount > 0
          ? ` <button type="button" class="st-btn sm primary" data-switch-trace-all="1" style="margin-left:6px">查看全部单位日志（共 ${allCount} 条）</button>`
          : "";
      return `<p class="st-muted" style="padding:6px 0">当前筛选下无记录。${switchBtn}</p>`;
    };

    const renderPane = (rows, allRows, diag, sideTitle) => {
      const diagHtml = renderFocusDiagCardHtml(diag, allRows.length, rows.length, sideTitle);
      const listHtml = rows.length ? renderTraceListHtml(rows, "") : emptyHint(allRows.length, Boolean(diagHtml));
      return diagHtml + listHtml;
    };

    if (state.traceSide === "split") {
      box.innerHTML = `<div class="st-trace-split">
        <div><h4>A · 原版日志（${baseRows.length} 条）</h4>${renderPane(baseRows, baseAll, baseDiag, "原版")}</div>
        <div><h4>B · 改版日志（${varRows.length} 条）</h4>${renderPane(varRows, varAll, varDiag, "改版")}</div>
      </div>`;
    } else if (state.traceSide === "baseline") {
      box.innerHTML = renderPane(baseRows, baseAll, baseDiag, "原版");
    } else {
      box.innerHTML = renderPane(varRows, varAll, varDiag, "");
    }

    box.querySelectorAll("[data-switch-trace-all]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.edgeFilter = null;
        updateEdgeFilterBar();
        state.traceFilter = "all";
        document.querySelectorAll("[data-trace-filter]").forEach((b) => {
          b.classList.toggle("active", b.dataset.traceFilter === "all");
        });
        renderTrace(run);
      });
    });

    box.querySelectorAll("[data-jump-pt]").forEach((btn) => {
      btn.addEventListener("click", () => {
        stopPlayback();
        seekTo(Number(btn.dataset.jumpPt) || 0);
      });
    });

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
        const line = bh ? `触发 ${bh.fires}→${h.fires} · 落空 ${bh.misses}→${h.misses}` : `触发 ${h.fires} · 落空 ${h.misses}`;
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

  async function runPlaytest(multiSeed = false, customBuildOverride = null) {
    if (!state.spec || state.running) return;
    if (isProposalSpec(state.spec)) {
      setStatus("当前机制含提案积木（不在封闭词表中），不能进入战斗试玩；请点击「保存提案 JSON」。", "warn");
      return;
    }
    const baseSeed = clamp(parseInt($("st-seed").value, 10) || 7, 0, 4294967295);
    const opponent = state.opponentValue || "bot:final";
    const req = {
      schema_version: 1,
      kind: "playtest_request",
      game: "poketactics",
      overrides: { [state.spec.id]: state.spec },
      allies: customBuildOverride || state.useBuildTeam ? [] : state.selectedAllies,
      opponent,
      opponent_archetype: state.simOpponentFilter || "all",
      use_formation: true,
      compare: "baseline",
      focus: [state.spec.id],
      include_script: true,
    };
    if (customBuildOverride) {
      req.build = customBuildOverride;
    } else if (state.useBuildTeam && state.buildPieces.length > 0) {
      req.build = currentBuildPack();
    }
    if (multiSeed) {
      req.seeds = [baseSeed, (baseSeed + 12) % 4294967295, (baseSeed + 35) % 4294967295];
    } else {
      req.seed = baseSeed;
    }

    const arenaErrBox = $("st-arena-error");
    if (arenaErrBox) {
      arenaErrBox.hidden = true;
      arenaErrBox.replaceChildren();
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
      const ruleErrs = Array.isArray(err.data?.rule_errors) && err.data.rule_errors.length ? err.data.rule_errors : null;
      const auditBox = $("st-arena-loadout");
      if (auditBox) {
        auditBox.hidden = true;
        auditBox.replaceChildren();
      }
      if (arenaErrBox) {
        arenaErrBox.hidden = false;
        const lines = ruleErrs || [err.message || "试玩失败"];
        arenaErrBox.innerHTML = lines.map((m) => `<div class="st-feas-alert">⛔ ${esc(m)}</div>`).join("");
      }
      setStatus(err.message || "试玩失败", "error");
    } finally {
      state.running = false;
      updateCardPreview();
    }
  }

  // ------------------------------------------------------------------ Unified Modals (Export, Proposals, FX Picker)
  async function openExportModal(triggerEl = null) {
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
    openUnifiedModal({
      title: "导出 effect-spec.v1 JSON",
      subtitle: `${specOut.id} · ${specOut.name}`,
      size: "md",
      triggerEl,
      renderBody: (body) => {
        body.innerHTML = `<p style="font-size:12px;margin-bottom:8px"><strong>给 Agent 的落库说明：</strong>${esc(handoff)}</p>
        <div class="st-row">
          <button id="st-copy-json" class="st-btn primary sm" type="button">复制 JSON</button>
          <button id="st-dl-json" class="st-btn sm" type="button">下载 .json 文件</button>
        </div>
        <pre class="st-code">${esc(jsonText)}</pre>`;
        body.querySelector("#st-copy-json").addEventListener("click", async () => {
          try {
            await navigator.clipboard.writeText(jsonText);
            setStatus("已复制 effect-spec JSON 到剪贴板。", "ok");
          } catch {
            setStatus("浏览器限制剪贴板，请直接下载或手动复制。", "warn");
          }
        });
        body.querySelector("#st-dl-json").addEventListener("click", () => {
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
      },
    });
  }

  function openBuildExportModal(triggerEl = null) {
    const pack = currentBuildPack();
    const jsonText = JSON.stringify(pack, null, 2) + "\n";
    openUnifiedModal({
      title: "导出 build-pack.v2 JSON",
      subtitle: `${pack.name}（含每只角色星级 / 路线 / 技能机 / 道具绑定）`,
      size: "md",
      triggerEl,
      renderBody: (body) => {
        body.innerHTML = `<p style="font-size:12px;margin-bottom:8px">符合 <code>game-kit build-pack.v2</code> 规范，可直接传给 <code>game-kit build-graph</code> CLI 或 <code>python3 tools/acceptance/playtest.py --build &lt;file&gt;</code> 精确复现每只角色的装配与试玩。</p>
        <div class="st-row">
          <button id="st-copy-build" class="st-btn primary sm" type="button">复制 JSON</button>
          <button id="st-dl-build" class="st-btn sm" type="button">下载 build-pack.v2.json</button>
        </div>
        <pre class="st-code">${esc(jsonText)}</pre>`;
        body.querySelector("#st-copy-build").addEventListener("click", async () => {
          try {
            await navigator.clipboard.writeText(jsonText);
            setStatus("已复制 build-pack.v2 JSON。", "ok");
          } catch {
            setStatus("剪贴板受限，请直接下载或复制。", "warn");
          }
        });
        body.querySelector("#st-dl-build").addEventListener("click", () => {
          const blob = new Blob([jsonText], { type: "application/json" });
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = `${(pack.id || "build").replace(/[^A-Za-z0-9_-]/g, "_")}.build-pack.v2.json`;
          document.body.appendChild(a);
          a.click();
          a.remove();
          setTimeout(() => URL.revokeObjectURL(url), 1000);
        });
      },
    });
  }

  async function openProposalsModal(triggerEl = null) {
    try {
      const data = await apiJson("/api/studio/proposals");
      state.proposals = data.proposals || [];
      $("st-proposals-count").textContent = String(state.proposals.length);
    } catch {
      // show cached
    }
    openUnifiedModal({
      title: `提案草稿（${state.proposals.length} 条）`,
      subtitle: "词表外新积木想法（供 Agent 落库实现）",
      size: "md",
      triggerEl,
      renderBody: (body, close) => {
        if (!state.proposals.length) {
          body.innerHTML = `<p class="st-muted">还没有保存过的提案。你可以在左侧底部「记成提案」里记录新积木想法并保存。</p>`;
          return;
        }
        body.innerHTML = state.proposals
          .map(
            (p, i) => `<div class="st-item-card" style="margin-bottom:8px">
              <div class="st-item-head">
                <strong>${esc(p.spec?.name || p.filename)}</strong>
                <button type="button" class="st-btn sm primary" data-load-prop="${i}">载入编辑</button>
              </div>
              <p style="font-size:12px">${esc(p.auto_text || "")}</p>
              <small style="color:var(--muted)">${esc(p.handoff || "")}</small>
            </div>`,
          )
          .join("");
        body.querySelectorAll("[data-load-prop]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const item = state.proposals[Number(btn.dataset.loadProp)];
            if (item?.spec) {
              state.spec = clone(item.spec);
              renderEditor();
              scheduleValidate();
              close();
              setStatus(`已载入提案：${item.spec.name}`, "warn");
            }
          });
        });
      },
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

  function openFxPickerModal(effectIndex, triggerEl = null) {
    if (!state.spec || !state.spec.effects?.[effectIndex]) return;
    const eff = state.spec.effects[effectIndex];
    const edef = state.vocab?.effects?.[eff.do];
    const currentFx = eff.fx || "";
    let catFilter = "category";

    openUnifiedModal({
      title: `选择特效配方 · 效果 #${effectIndex + 1}（${edef?.label || eff.do}）`,
      subtitle: "实时展示 game-kit fx-preview 缩略图，也支持跳转 FX Studio 微调后带回",
      size: "lg",
      triggerEl,
      renderBody: (body, close) => {
        body.innerHTML = `<div class="st-fxp-controls">
          <div class="st-row-nowrap">
            <input id="st-fxp-search" class="st-input st-grow" type="search" placeholder="搜索配方 ID / 继承基类 / 形状（如 execute, control, slash, quake）">
            <a id="st-fxp-open-studio" class="st-btn sm primary" target="_blank" rel="noopener" href="${esc(buildFxStudioDeepLink(currentFx || "cat.burst", effectIndex))}">↗ 打开 FX Studio</a>
          </div>
          <div class="st-row" role="tablist" aria-label="特效配方分类">
            <button type="button" class="st-chip active" data-fxp-cat="category">分类 cat.* (推荐)</button>
            <button type="button" class="st-chip" data-fxp-cat="core">基础动作</button>
            <button type="button" class="st-chip" data-fxp-cat="skill">专属技能</button>
            <button type="button" class="st-chip" data-fxp-cat="all">全部 (${state.fxCatalog.length})</button>
          </div>
        </div>
        <div id="st-fxp-grid" class="st-fxp-grid"></div>`;

        const renderGrid = () => {
          const q = (body.querySelector("#st-fxp-search")?.value || "").trim().toLowerCase();
          const list = (state.fxCatalog || []).filter((r) => {
            if (!q && catFilter !== "all" && r.category !== catFilter) return false;
            if (!q) return true;
            const hay = `${r.id} ${r.extends || ""} ${r.note || ""} ${(r.shapes || []).join(" ")}`.toLowerCase();
            return hay.includes(q);
          });
          const shown = list.slice(0, 60);
          const grid = body.querySelector("#st-fxp-grid");
          if (!grid) return;
          grid.innerHTML =
            shown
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
              .join("") || `<p class="st-muted">没有匹配的特效配方。</p>`;

          grid.querySelectorAll("[data-pick-fx]").forEach((btn) => {
            btn.addEventListener("click", () => {
              applySelectedFxToEffect(effectIndex, btn.dataset.pickFx);
              close();
            });
          });
        };

        body.querySelector("#st-fxp-search").addEventListener("input", renderGrid);
        body.querySelectorAll("[data-fxp-cat]").forEach((btn) => {
          btn.addEventListener("click", () => {
            body.querySelectorAll("[data-fxp-cat]").forEach((b) => b.classList.remove("active"));
            btn.classList.add("active");
            catFilter = btn.dataset.fxpCat;
            renderGrid();
          });
        });
        renderGrid();
      },
    });
  }

  window.addEventListener("message", (ev) => {
    const msg = ev.data;
    if (!msg || msg.type !== "game-kit:fx-selected" || !msg.recipeId) return;
    const slot = msg.slot !== null && msg.slot !== undefined ? parseInt(String(msg.slot), 10) : 0;
    const idx = Number.isInteger(slot) && slot >= 0 ? slot : 0;
    applySelectedFxToEffect(idx, String(msg.recipeId));
  });

  // ------------------------------------------------------------------ Event Bindings
  function bindEvents() {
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

    // Add condition via unified custom picker
    $("st-cond-add-btn").addEventListener("click", (ev) => {
      if (!state.spec || !state.vocab) return;
      const api = getPickerApi();
      if (!api) return;
      api.openStudioPicker({
        title: "选择要添加的触发条件（如果…）",
        subtitle: "带 ★ 为稀有联动条件，需队友/场地/装备制造前置状态",
        items: buildConditionPickerItems(),
        placeholder: "搜索条件名称或制造者（如 岩墙、灼烧、受控、破绽）…",
        showGroupTabs: true,
        showSearch: true,
        triggerEl: ev.currentTarget,
        onSelect: (key) => {
          const cdef = state.vocab.conditions[key];
          if (!cdef) return;
          const obj = { is: key };
          for (const [pk, pdef] of Object.entries(cdef.params || {})) {
            obj[pk] = defaultParamValue(pdef);
          }
          (state.spec.conditions ||= []).push(obj);
          renderEditor();
          onSpecMutated();
        },
      });
    });

    // Add effect via unified custom picker
    $("st-eff-add-btn").addEventListener("click", (ev) => {
      if (!state.spec || !state.vocab) return;
      const api = getPickerApi();
      if (!api) return;
      api.openStudioPicker({
        title: "选择要添加的结算效果（就…）",
        subtitle: "按伤害 / 控制 / 叠层 / 位移 / 护盾等类别分组",
        items: buildEffectPickerItems(),
        placeholder: "搜索效果名称或分类（如 晕眩、护盾、灼烧、击退）…",
        showGroupTabs: true,
        showSearch: true,
        triggerEl: ev.currentTarget,
        onSelect: (key) => {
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
        },
      });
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

    // Proposal segmented kind + add/save
    $("st-prop-kind-group").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-prop-kind]");
      if (!btn) return;
      state.propKind = btn.dataset.propKind;
      $("st-prop-kind-group").querySelectorAll("[data-prop-kind]").forEach((b) => {
        const act = b === btn;
        b.classList.toggle("active", act);
        b.setAttribute("aria-checked", String(act));
      });
    });
    $("st-prop-add").addEventListener("click", () => {
      if (!state.spec) return;
      const kind = state.propKind || "effect";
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
      if (state.useBuildTeam) {
        const ref = `unit:${fid}`;
        if (state.buildPieces.some((p) => p.ref === ref)) removeBuildPiece(ref);
        else addBuildPiece(ref);
      }
      renderAllyChips();
    });
    $("st-clear-allies").addEventListener("click", () => {
      state.selectedAllies = [];
      renderAllyChips();
    });

    // Build Canvas + Feasibility + Stages + Strength Sim events
    bindBuildAndPlannerEvents();

    // Target Range Playtest buttons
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

    // Transport controls (segmented pills, zero <select>)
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
    $("st-speed-group").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-speed]");
      if (!btn) return;
      state.speed = Number(btn.dataset.speed) || 1;
      $("st-speed-group").querySelectorAll("[data-speed]").forEach((b) => b.classList.toggle("active", b === btn));
    });
    $("st-style-group").addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-style]");
      if (!btn) return;
      state.spriteStyle = btn.dataset.style === "classic" ? "classic" : "pmd";
      $("st-style-group").querySelectorAll("[data-style]").forEach((b) => b.classList.toggle("active", b === btn));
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
    $("st-export-btn").addEventListener("click", (ev) => openExportModal(ev.currentTarget));
    $("st-proposals-btn").addEventListener("click", (ev) => openProposalsModal(ev.currentTarget));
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
          state.pickers.spec?.setValue(parsed.id);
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

  function bindBuildAndPlannerEvents() {
    $("st-build-sync-cur").addEventListener("click", () => {
      const entry = state.entriesById[state.selectedId];
      if (!entry) return;
      addBuildPiece(`unit:${entry.final}`, `${entry.owner_name} · ${entry.spec.name}`);
    });
    $("st-use-build").addEventListener("change", (e) => {
      state.useBuildTeam = e.target.checked;
      updateRunButtonLabel();
    });
    $("st-build-export").addEventListener("click", (ev) => openBuildExportModal(ev.currentTarget));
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
        let targetPack = parsed;
        let droppedNotes = [];
        const needsMigrate =
          parsed.schema_version !== 2 ||
          parsed.pieces.some((p) => {
            const ref = typeof p === "string" ? p : p?.ref || "";
            return ref.startsWith("technique:") || ref.startsWith("item:");
          });
        if (needsMigrate) {
          try {
            const mig = await apiJson("/api/studio/migrate-pack", { method: "POST", body: { pack: parsed } });
            if (mig?.pack) {
              targetPack = mig.pack;
              droppedNotes = (mig.dropped_accessories || []).map((d) => `${d.name || d.id}：${d.reason}`);
            }
          } catch {
            // fallback to local normalization
          }
        }
        state.buildId = targetPack.id || "imported";
        state.buildName = targetPack.name || "导入构筑";
        state.buildPitch = targetPack.pitch || "";
        const norm = normalizePackPiecesLocally(targetPack.pieces || []);
        state.buildPieces = norm.pieces;
        if (!droppedNotes.length && norm.dropped.length) droppedNotes = norm.dropped;
        onBuildMutated({ resetStages: true });
        if (droppedNotes.length) {
          setStatus(`已导入并自动迁移构筑「${state.buildName}」（部分配件未装配：${droppedNotes.join("；")}）。`, "warn");
        } else if (needsMigrate) {
          setStatus(`已兼容导入 v1 构筑「${state.buildName}」并自动迁移为 v2 角色级装配。`, "ok");
        } else {
          setStatus(`已导入 build-pack.v2 构筑「${state.buildName}」（保留全部角色级绑定）。`, "ok");
        }
      } catch (err) {
        setStatus("导入构筑失败：" + err.message, "error");
      }
    });

    // Pool picker launchers (category chips + primary button)
    $("st-pool-open-btn").addEventListener("click", (ev) => openPoolPickerDialog("all", ev.currentTarget));
    document.querySelectorAll("[data-pool-open]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("[data-pool-open]").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        openPoolPickerDialog(btn.dataset.poolOpen, btn);
      });
    });

    // Roster slot interactions: star toggle, equip slots (tech/item/route), remove, empty-slot picker, or load left editor
    const onRosterClick = (e) => {
      const clearTech = e.target.closest("[data-clear-unit-tech]");
      if (clearTech) {
        e.stopPropagation();
        setBuildUnitEquip(clearTech.dataset.clearUnitTech, "technique", null);
        return;
      }
      const clearItem = e.target.closest("[data-clear-unit-item]");
      if (clearItem) {
        e.stopPropagation();
        setBuildUnitEquip(clearItem.dataset.clearUnitItem, "item", null);
        return;
      }
      const clearRoute = e.target.closest("[data-clear-unit-route]");
      if (clearRoute) {
        e.stopPropagation();
        setBuildUnitEquip(clearRoute.dataset.clearUnitRoute, "route", null);
        return;
      }
      const techBtn = e.target.closest("[data-unit-tech]");
      if (techBtn) {
        e.stopPropagation();
        openUnitTechniquePicker(techBtn.dataset.unitTech, techBtn);
        return;
      }
      const itemBtn = e.target.closest("[data-unit-item]");
      if (itemBtn) {
        e.stopPropagation();
        openUnitItemPicker(itemBtn.dataset.unitItem, itemBtn);
        return;
      }
      const routeBtn = e.target.closest("[data-unit-route]");
      if (routeBtn) {
        e.stopPropagation();
        openUnitRoutePicker(routeBtn.dataset.unitRoute, routeBtn);
        return;
      }
      const starBtn = e.target.closest("[data-unit-star]");
      if (starBtn) {
        e.stopPropagation();
        setBuildUnitStar(starBtn.dataset.unitStar, Number(starBtn.dataset.starVal));
        return;
      }
      const rmBtn = e.target.closest("[data-remove-ref]");
      if (rmBtn) {
        e.stopPropagation();
        removeBuildPiece(rmBtn.dataset.removeRef);
        return;
      }
      const emptySlot = e.target.closest("[data-open-unit-picker]");
      if (emptySlot) {
        openPoolPickerDialog("unit", emptySlot);
        return;
      }
      const slot = e.target.closest("[data-slot-ref]");
      if (slot && slot.dataset.slotRef.startsWith("unit:")) {
        const sid = `sig:${slot.dataset.slotRef.slice(5)}`;
        if (state.entriesById[sid]) selectMechanic(sid);
      }
    };
    $("st-roster-slots").addEventListener("click", onRosterClick);
    $("st-extras-strip").addEventListener("click", onRosterClick);

    // Feasibility controls
    $("st-stars-recommended").addEventListener("click", applyRecommendedStars);
    $("st-stars-all3").addEventListener("click", applyAllThreeStars);
    $("st-feas-round-pills").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-feas-round]");
      if (!btn) return;
      state.feasTargetRound = Number(btn.dataset.feasRound) || 20;
      $("st-feas-round-pills").querySelectorAll("[data-feas-round]").forEach((b) => b.classList.toggle("active", b === btn));
      if (state.feasReport) renderFeasibility(state.feasReport);
    });

    // Missing-link candidate one-click add
    $("st-missing-fixers").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-add-candidate]");
      if (!btn) return;
      addBuildPiece(btn.dataset.addCandidate);
    });

    // Synergy graph click -> edge filter or select unit
    const onGraphClick = (e) => {
      const edgeEl = e.target.closest("[data-edge-token]");
      if (edgeEl) {
        const token = edgeEl.dataset.edgeToken;
        const label = edgeEl.dataset.edgeLabel || resolveToken(token).label;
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
        const label = resEl.dataset.resLabel || resolveToken(token).label;
        const rnode = (state.graphReport?.nodes?.resources || []).find((r) => r.token === token);
        const names = [...(rnode?.providers || []).map((p) => p.name), ...(rnode?.consumers || []).map((p) => p.name)];
        selectEdgeFilter({ edgeId: "", token, label, desc: "资源相关产出与消费事件", pieceNames: names });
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

    $("st-edge-filter-clear").addEventListener("click", () => {
      state.edgeFilter = null;
      updateEdgeFilterBar();
      renderBuildGraphView(state.graphReport);
      const run = activeRun();
      if (run) renderTrace(run);
    });
    $("st-edge-filter-run").addEventListener("click", () => runPlaytest(false));

    // Staged Progression Panel events
    $("st-stage-tabs").addEventListener("click", (e) => {
      const tab = e.target.closest("[data-stage-tab]");
      if (!tab) return;
      state.activeStageId = tab.dataset.stageTab;
      renderStagesPanel();
    });
    $("st-stage-detail").addEventListener("click", (e) => {
      const sid = state.activeStageId;
      const starBtn = e.target.closest("[data-stage-star]");
      if (starBtn) {
        e.stopPropagation();
        setStageUnitStar(sid, starBtn.dataset.stageStar, Number(starBtn.dataset.starVal));
        return;
      }
      const rmBtn = e.target.closest("[data-stage-rm]");
      if (rmBtn) {
        e.stopPropagation();
        removePieceFromStage(sid, rmBtn.dataset.stageRm);
        return;
      }
      const addCand = e.target.closest("[data-stage-add-ref]");
      if (addCand) {
        addPieceToStage(sid, addCand.dataset.stageAddRef);
        return;
      }
      if (e.target.closest("#st-stage-add-btn")) {
        const st = state.stagesReport?.stages?.[sid];
        openPoolPickerDialog("unit", e.target.closest("#st-stage-add-btn"), {
          stageId: sid,
          maxCost: st?.max_cost || 5,
        });
        return;
      }
      if (e.target.closest("#st-stage-reset-btn")) {
        resetStageToAuto(sid);
        return;
      }
      if (e.target.closest("#st-stage-sim-btn")) {
        $("st-sim-panel")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
        runStrengthSim(sid);
        return;
      }
      if (e.target.closest("#st-stage-playtest-btn")) {
        const stPieces = getEditableStagePieces(sid);
        const pack = {
          schema_version: 2,
          kind: "build_pack",
          game: "poketactics",
          id: `${state.buildId}_${sid}`,
          name: `${state.buildName} · ${STAGE_LABEL_ZH[sid]}`,
          pieces: stPieces.map((p) => {
            const entry = { ref: p.ref };
            if (p.ref.startsWith("unit:")) {
              entry.star = p.star || 1;
              if (p.route) entry.route = p.route;
              if (p.technique) entry.technique = p.technique;
              if (p.item) entry.item = p.item;
              if (Array.isArray(p.pos) && p.pos.length === 2) entry.pos = [p.pos[0], p.pos[1]];
            }
            return entry;
          }),
        };
        const stageBotId = `bot:${sid}`;
        if (state.opponents.some((o) => o.id === stageBotId)) {
          state.opponentValue = stageBotId;
          state.pickers.opponent?.setValue(stageBotId);
        }
        $("st-arena-panel")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
        runPlaytest(false, pack);
      }
    });

    // Strength Simulation Panel events
    $("st-sim-scope-group").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-sim-scope]");
      if (!btn) return;
      state.simScope = btn.dataset.simScope;
      $("st-sim-scope-group").querySelectorAll("[data-sim-scope]").forEach((b) => {
        const act = b === btn;
        b.classList.toggle("active", act);
        b.setAttribute("aria-checked", String(act));
      });
    });
    $("st-sim-count-group").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-sim-count]");
      if (!btn) return;
      state.simCount = Number(btn.dataset.simCount) || 18;
      $("st-sim-count-group").querySelectorAll("[data-sim-count]").forEach((b) => {
        const act = b === btn;
        b.classList.toggle("active", act);
        b.setAttribute("aria-checked", String(act));
      });
    });
    $("st-sim-run").addEventListener("click", () => runStrengthSim());
    $("st-sim-results").addEventListener("click", (e) => {
      const tab = e.target.closest("[data-sim-stage-tab], [data-sim-curve-stage]");
      if (tab) {
        state.simActiveStage = tab.dataset.simStageTab || tab.dataset.simCurveStage;
        state.simMatchFilter = "all";
        renderStrengthSimResults(state.simResult);
        return;
      }
      const mFilter = e.target.closest("[data-sim-mfilter]");
      if (mFilter) {
        state.simMatchFilter = mFilter.dataset.simMfilter;
        renderStrengthSimResults(state.simResult);
        return;
      }
      const replayBtn = e.target.closest("[data-replay-match]");
      if (replayBtn) {
        openMatchReplayModal(replayBtn.dataset.replayStage, replayBtn.dataset.replayMatch, replayBtn);
      }
    });
  }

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
        state.opponentArchetypes = poolRes.opponent_archetypes || [];
        state.stageDefs = poolRes.stage_defs || {};
        const pCount = poolRes.pool.pieces?.length || 0;
        $("st-pool-count").textContent = `全卡池 ${pCount} 零件 · ${poolRes.pool.reactions?.length || 0} 反应`;
      }

      mountTopPickers();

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

      const retFx = qs.get("fxRecipe");
      if (retFx && state.spec?.effects?.length) {
        const retSlot = Math.max(0, Math.min(state.spec.effects.length - 1, parseInt(qs.get("fxSlot") || "0", 10) || 0));
        applySelectedFxToEffect(retSlot, retFx);
      }

      const askPreset = qs.get("preset");
      if (askPreset && state.presets.some((p) => p.id === askPreset)) {
        loadBuildPreset(askPreset);
      } else if (state.presets.length > 0) {
        loadBuildPreset(state.presets[0].id);
      }
    } catch (err) {
      setStatus("初始化失败：" + err.message, "error");
    }
  }

  window.addEventListener("DOMContentLoaded", init);
})();
