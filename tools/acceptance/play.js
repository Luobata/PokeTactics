/* The trial UI is a client of the authoritative arena session API. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const esc = (value) =>
    String(value ?? "").replace(
      /[&<>"']/g,
      (c) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[c],
    );
  const icon = (name) =>
    `<svg aria-hidden="true"><use href="#i-${name}"/></svg>`;
  // Keyed rendering (docs/66): a section's markup is rebuilt only when its HTML
  // string changed (and nobody replaced its children behind our back). Pure UI
  // state (selection, equip target, drag) is applied by class toggles instead.
  const memo = (el) => ({set innerHTML(html) {
    if (!el) return;
    if (el.__src === html && el.__first === el.firstChild) return;
    el.innerHTML = html;
    el.__src = html;
    el.__first = el.firstChild;
  }});
  const $h = (id) => memo($(id));
  const setText = (el, text) => {
    if (el && el.textContent !== String(text)) el.textContent = text;
  };
  const API_TIMEOUT_MS = 12000;
  const RENDER_STATUS_TIMEOUT_MS = 5000;
  const RENDER_STATUS_MAX_ERRORS = 3;
  const RENDER_NO_PROGRESS_TIMEOUT_MS = 180000;
  const finiteStatusNumber = (value) =>
    typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : null;
  const renderTimeoutError = (error) =>
    error?.name === "TimeoutError" || error?.name === "AbortError";
  async function fetchJson(url, {timeoutMs = API_TIMEOUT_MS, signal} = {}) {
    let controller = null;
    let timeout;
    const followExternal = () => controller?.abort(signal?.reason);
    if (typeof AbortController === "function") {
      controller = new AbortController();
      signal?.addEventListener("abort", followExternal, {once: true});
      if (signal?.aborted) controller.abort(signal.reason);
      timeout = setTimeout(() => {
        const error = new Error("请求超时");
        error.name = "TimeoutError";
        controller.abort(error);
      }, timeoutMs);
    }
    try {
      const response = await fetch(url, {cache: "no-store", signal: controller?.signal});
      if (!response.ok) throw new Error(`连接失败（${response.status}）`);
      return await response.json();
    } finally {
      if (timeout != null) clearTimeout(timeout);
      signal?.removeEventListener("abort", followExternal);
    }
  }
  const trainerName = (value) => String(value ?? "").replace(/L[123]\b/g, "");
  window.PlaySound = {enabled: () => sound};
  const SLOT_KEY = "poketactics.play.arena.slot";
  let state = null,
    sid = "",
    selected = null,
    shopSelected = null,
    equipItem = null;
  let busy = false,
    deploying = false,
    needsResume = false,
    sound = false,
    audio = null;
  let toastTimer;
  let systemTab = "augments",
    roleFilter = "all",
    scoutSeat = null;
  let resumeAfterScout = false, scoutUnit = null, scoutReportIndex = null, scoutReturnFocus = null;
  let historyReport = null;
  const statViews = {
    battle: {team: 0, metric: "damage_dealt"},
    history: {team: 0, metric: "damage_dealt"},
    scout: {team: 0, metric: "damage_dealt"},
  };
  const statMetrics = [
    {key: "damage_dealt", label: "输出", note: "实际造成的生命损失"},
    {key: "healing_done", label: "治疗", note: "有效回血，包含自疗"},
    {key: "damage_taken", label: "承伤", note: "实际承受的生命损失"},
    {key: "shield_absorbed", label: "护盾吸收", note: "被护盾吸收的伤害"},
    {key: "kills", label: "击杀", note: "造成对手最后一段实际生命损失的次数"},
  ];
  const recordedStats = (stats) => stats?.version === 1 && Array.isArray(stats.units);
  const statValue = (value) => typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : null;
  const statNumber = (value) => statValue(value) == null ? "—" : value.toLocaleString("zh-CN", {maximumFractionDigits: 1});
  const reportVerdict = (winner) => winner === 0 ? {kind: "win", label: "胜利"}
    : winner === 1 ? {kind: "loss", label: "失利"}
    : winner === null || winner === -1 ? {kind: "draw", label: "平局"}
    : {kind: "unknown", label: "已结算"};
  const battleDuration = (value) => statValue(value) == null ? "时长未记录" : `${value.toFixed(1)} 秒`;
  const roleNames = { attack: "攻击型", defense: "防守型", support: "辅助型" };
  const roleSymbols = { attack: "⚔", defense: "⬟", support: "✚" };
  const roleOf = (p) =>
    Object.hasOwn(roleNames, p?.role_key) ? p.role_key : "attack";
  const starsOf = (p) => Math.max(1, Math.min(3, Number(p?.star) || 1));
  const attackStyle = (p) => p?.ranged ? "远程" : "近战";
  // Prep-screen sprites follow the battle art style (docs/60): ?sprites= > saved choice > PMD.
  const prepSpriteStyle = () => {
    try {
      const forced = new URLSearchParams(location.search).get("sprites");
      if (forced === "pmd" || forced === "classic") return forced;
      return localStorage.getItem("poketactics.sprite.style") === "classic" ? "classic" : "pmd";
    } catch (_) { return "pmd"; }
  };
  const spriteUrl = (sid, shiny = false) => prepSpriteStyle() === "pmd"
    ? `/pmd/thumb/${Number(sid)}.png${shiny ? "?shiny=1" : ""}`
    : `/demo/sprite/${Number(sid)}.png${shiny ? "?shiny=1" : ""}`;
  window.pokeSpriteUrl = spriteUrl;
  const spriteOf = (p) => spriteUrl(p.sid, p.shiny);
  const nativeOf = (p) => p.native_skill || {
    name: p.skill_name, type: p.skill_type, description: p.skill_description, tags: [],
  };
  const skillTags = (p) => (nativeOf(p).tags || [])
    .map((tag) => `<span>${esc(tag)}</span>`).join("");
  function traitSlot(p, compact = false, readonly = false) {
    if (!Object.hasOwn(p, "trait")) return "";
    const trait = p.trait;
    const options = Array.isArray(p.trait_options) ? p.trait_options : [];
    const selectable = options.length > 1;
    const choice = !readonly && !compact && p.uid && selectable
      ? `<div class="trait-choice"><label for="trait-choice">本局特性</label><select id="trait-choice" data-trait-choice aria-label="选择${esc(p.name)}的互斥特性" ${!canPrep() ? "disabled" : ""}>${options.map(option => `<option value="${esc(option.id)}"${option.id === trait?.id ? " selected" : ""}${option.locked ? " disabled" : ""}>${esc(option.name)}${option.locked ? "（挑战解锁）" : ""}</option>`).join("")}</select><small>${canPrep() ? "准备期免费切换 · 同时只能启用一项" : "下个准备期可切换 · 当前选择已锁定"}</small><details class="trait-choice-notes"><summary>比较特性与取舍</summary>${options.map(option => `<p><strong>${esc(option.name)}</strong>${option.locked ? "（完成竞技挑战后解锁）" : ""} ${esc(option.description)}</p>`).join("")}</details></div>` : "";
    return `<section class="skill-slot trait-slot${trait ? "" : " pending-trait"}" aria-label="竞技特性"><div class="skill-slot-heading"><span>◎ ${readonly && selectable ? "已选特性" : selectable ? "可选特性" : "固定特性"}</span><small>自动触发 · 不占技能槽</small></div><strong>${trait ? esc(trait.name) : "尚未配置"}</strong>${compact ? "" : `<p>${trait ? esc(trait.description) : "该精灵本版尚未配置特性，不会随机获得特性。"}</p>`}${choice}</section>`;
  }
  function selectedTraitSkillNote(p, move, native = false) {
    if (p.trait?.id !== "trait_sheer_force") return "";
    const applicable = native && Number(p.sid) === 34 || ["thunderbolt", "ice_beam", "sludge_bomb", "thunder"].includes(move?.id);
    if (!applicable) return "";
    return `<p class="skill-trait-override"><strong>已选强行 · 覆盖基础效果</strong>此动作直接伤害提高30%，移除追加异常与畏缩。${native ? "也不再对预先中毒目标追加40%追击。" : ""}${p.item === "life_orb" ? "该动作免除生命之玉反噬，普攻仍反噬。" : ""}</p>`;
  }
  function skillSlots(p, { learned = true, compact = false, readonly = false } = {}) {
    const native = nativeOf(p);
    const nativeSlot = `<section class="skill-slot native-skill-slot" aria-label="原生技能"><div class="skill-slot-heading"><span>原生技能</span><small>固定 · 80能量，按条件施放</small></div><strong>${esc(native.name)} <small>${esc(native.type)}属性${native.behavior ? " · " + esc(native.behavior) : ""}</small></strong><div class="skill-tags">${skillTags(p)}</div>${compact ? "" : `<p>${esc(native.description)}</p>${selectedTraitSkillNote(p, native, true)}`}</section>`;
    if (!learned) return traitSlot(p, compact, readonly) + nativeSlot;
    const technique = p.technique;
    return traitSlot(p, compact, readonly) + nativeSlot + `<section class="skill-slot learned-skill-slot" aria-label="学习技能"><div class="skill-slot-heading"><span>学习技能</span><small>可替换 · 每场最多一次</small></div><strong>${technique ? esc(technique.name) : "尚未学习"}</strong>${compact ? "" : `<p>${technique ? esc(technique.description) : "学习一项招式，补充队伍需要的能力。替换只改变学习位，保留原生技能。"}</p>${selectedTraitSkillNote(p, technique)}`}</section>`;
  }
  const playback = {
    token: 0,
    timer: null,
    frames: [],
    current: 0,
    n: 0,
    dt: 0.05,
    playing: false,
    speed: 1,
    meta: null,
    complete: false,
    verdictShown: false,
    intentPlaying: false,
    buffering: false,
    requested: null,
    cached: new Set(),
    loaded: new Set(),
    failed: new Set(),
    pending: new Map(),
    backoffTimers: new Map(),
    cacheLimit: 72,
    renderDead: false,
    renderStatus: "unknown",
    renderStatusTimer: null,
    renderStatusAbort: null,
    renderStatusPending: false,
    renderStatusErrors: 0,
    renderPollDelay: 500,
    renderLastProgress: null,
    renderDeadline: 0,
    reportTab: "events",
    reportTabTouched: false,
  };

  function toast(message, error = false) {
    // Phones (docs/74) shorten or drop pure confirmations; 0 = do not show.
    const hold = window.PlayPhone?.toastHold?.(String(message), error) ?? 3600;
    if (!(hold > 0)) return;
    $("toast").textContent = message;
    $("toast").className = `toast show${error ? " error" : ""}`;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      $("toast").className = "toast";
    }, hold);
  }
  function tone(success = true) {
    if (!sound) return;
    try {
      audio ||= new (window.AudioContext || window.webkitAudioContext)();
      audio.resume().catch(() => {});
      const osc = audio.createOscillator(),
        gain = audio.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(success ? 660 : 240, audio.currentTime);
      osc.frequency.exponentialRampToValueAtTime(
        success ? 880 : 170,
        audio.currentTime + 0.09,
      );
      gain.gain.setValueAtTime(0.055, audio.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, audio.currentTime + 0.14);
      osc.connect(gain);
      gain.connect(audio.destination);
      osc.start();
      osc.stop(audio.currentTime + 0.15);
    } catch {
      sound = false;
      $("sound-button").setAttribute("aria-pressed", "false");
    }
  }
  function savedSlot() {
    try {
      const value = localStorage.getItem(SLOT_KEY);
      return /^[a-f0-9]{12}$/.test(value || "") ? value : "";
    } catch {
      return "";
    }
  }
  function rememberSlot() {
    try {
      localStorage.setItem(SLOT_KEY, sid);
      return true;
    } catch {
      return false;
    }
  }
  const playable = () =>
    state?.phase === "prep" && state.you.alive && !needsResume;
  const canPrep = () => playable() && !busy && !deploying;
  function pieceAt(loc) {
    if (!state || !loc) return null;
    if (loc[0] === "b") return state.bench[Number(loc.slice(1))] || null;
    const match = /^g([0-2]),([0-5])$/.exec(loc);
    return match ? state.board[Number(match[1])][Number(match[2])] : null;
  }
  async function api(cmd, params = {}, quiet = false) {
    if (busy) return null;
    const feedback = window.PlayFeedback?.before(cmd, params, state) || null;
    let outcome = null;
    const before = ownedSnapshot(state);
    let upgrades = [];
    busy = true;
    markBusy(true);
    // Show the likely result at once; the server answer replaces it (docs/66).
    const confirmed = state;
    const guess = optimisticState(cmd, params, state);
    if (guess) {
      state = guess;
      selected = null;
      shopSelected = null;
      equipItem = null;
      renderCore();
      renderSelection();
    }
    const query = new URLSearchParams({ cmd, sid, ...params });
    if (state?.arena && !LITE_EXCLUDED.has(cmd)) query.set("lite", "1");
    if (
      state?.save?.sequence != null &&
      !["new", "state", "resume"].includes(cmd)
    )
      query.set("expected_sequence", String(state.save.sequence));
    try {
      const result = await fetchJson(`/api/demo/action?${query}`);
      outcome = result;
      if (!result.ok) {
        if (result.recovery_sid) {
          sid = result.recovery_sid;
          rememberSlot();
        }
        if (
          result.recovery_sid ||
          /保存.*确认|其他页面更新|先点继续存档/.test(result.error || "")
        )
          needsResume = true;
        if (guess && state === guess) rollback(confirmed, feedback, cmd, params);
        toast(result.error || "操作未完成，请重试", true);
        if (!window.PlayFeedback) tone(false);
        if (needsResume)
          $("save-status").textContent = "请点击「继续存档」重新核对进度。";
        return result;
      }
      if (result.state) {
        if (["new", "resume"].includes(cmd) || state && (state.sid !== result.state.sid || state.round !== result.state.round || state.phase !== result.state.phase)) resetScout();
        state = mergeLite(result.state, state);
        if (!["state", "resume", "new"].includes(cmd))
          upgrades = ownedSnapshot(state).filter((p) =>
            before.some((old) => old.uid === p.uid && old.star < p.star));
        sid = result.sid || state.sid;
        selected = null;
        shopSelected = null;
        equipItem = null;
        needsResume = false;
        if (!rememberSlot())
          toast("浏览器无法记住进度，请下载存档保留这场冒险。", true);
      }
      // An answer without a state cannot confirm the guess: show the last known truth.
      if (guess && state === guess) rollback(confirmed, null, cmd, params);
      if (result.msg && !quiet) toast(result.msg);
      if (!quiet && !["state", "resume", "new"].includes(cmd) && !window.PlayFeedback) tone();
      return result;
    } catch (error) {
      if (guess && state === guess) rollback(confirmed, feedback, cmd, params);
      // A lost mutation response is uncertain: reload disk before another purchase.
      if (!["state", "resume", "new"].includes(cmd)) needsResume = true;
      toast(
        `${renderTimeoutError(error) ? "连接超时" : error.message}。${needsResume ? "请点击继续存档核对进度。" : "请检查本地服务后重试。"}`,
        true,
      );
      $("save-status").textContent = "连接中断，可点击「继续存档」重试。";
      return null;
    } finally {
      busy = false;
      markBusy(false);
      render();
      for (const piece of upgrades) animateUpgrade(piece, before);
      if (feedback) window.PlayFeedback.after(feedback, outcome || {ok: false}, state);
    }
  }

  // ------------------------------------------------------------ optimistic state
  // Mirrors the server for the frequent, predictable actions. Anything uncertain
  // (merges, full bench, population cap, second item slots) waits for the server.
  function optimisticState(cmd, params, s) {
    if (!s || s.phase !== "prep" || !["buy", "move", "sell", "equip"].includes(cmd)) return null;
    const next = {...s, you: {...s.you}, board: s.board.map((row) => [...row]), bench: [...s.bench],
      shop: [...s.shop], items: {...s.items, finished: [...(s.items?.finished || [])]}};
    const take = (loc) => {
      if (loc?.[0] === "b") return next.bench[Number(loc.slice(1))] || null;
      const m = /^g(\d),(\d)$/.exec(loc || "");
      return m ? next.board[Number(m[1])]?.[Number(m[2])] || null : null;
    };
    if (cmd === "buy") {
      const i = Number(params.i);
      const card = s.shop[i];
      const cap = s.you.bench_cap || 8;
      if (!card || card.blocked || card.merge_note || card.star_progress?.merges_now || s.bench.length >= cap
          || s.you.gold < card.price) return null;
      next.shop[i] = null;
      next.bench.push({...card, uid: `optimistic-${i}`, optimistic: true, item: null, item_name: null,
                       technique: null, sell: card.price});
      next.you.gold -= card.price;
      return next;
    }
    if (cmd === "move") {
      const src = take(params.from), dst = take(params.to);
      if (!src || src === dst || src.optimistic) return null;
      const toBench = params.to[0] === "b", fromBench = params.from[0] === "b";
      if (fromBench && !toBench && !dst && s.you.on_board >= s.you.pop) return null;
      const clear = (loc, piece) => {
        if (loc[0] === "b") next.bench.splice(next.bench.indexOf(piece), 1);
        else { const [r, c] = loc.slice(1).split(",").map(Number); next.board[r][c] = null; }
      };
      const put = (loc, piece) => {
        if (loc[0] === "b") {
          const at = Number(loc.slice(1));
          if (at >= next.bench.length) next.bench.push(piece); else next.bench.splice(at, 0, piece);
        } else { const [r, c] = loc.slice(1).split(",").map(Number); next.board[r][c] = piece; }
      };
      clear(params.from, src);
      if (dst) clear(params.to, dst);
      put(params.to, {...src, optimistic: true});
      if (dst) put(params.from, dst);
      next.you.on_board = next.board.flat().filter(Boolean).length;
      return next;
    }
    if (cmd === "sell") {
      const piece = take(params.loc);
      if (!piece || piece.optimistic) return null;
      if (params.loc[0] === "b") next.bench.splice(next.bench.indexOf(piece), 1);
      else { const [r, c] = params.loc.slice(1).split(",").map(Number); next.board[r][c] = null; }
      next.you.gold += Number(piece.sell) || 0;
      next.you.on_board = next.board.flat().filter(Boolean).length;
      return next;
    }
    // equip: first slot only
    const piece = take(params.loc);
    const index = next.items.finished.findIndex((row) => row.key === params.item);
    if (!piece || piece.item || piece.optimistic || index < 0 || params.item === "evo_stone") return null;
    const item = next.items.finished.splice(index, 1)[0];
    const updated = {...piece, item: item.key, item_name: item.name, item_effect: item.effect};
    if (params.loc[0] === "b") next.bench[Number(params.loc.slice(1))] = updated;
    else { const [r, c] = params.loc.slice(1).split(",").map(Number); next.board[r][c] = updated; }
    return next;
  }
  function rollback(confirmed, feedback, cmd, params) {
    state = confirmed;
    renderCore();
    // Shake the restored control, not the detached optimistic one.
    const back = cmd === "buy" ? $("shop")?.querySelector(`[data-shop="${Number(params.i)}"]`)
      : document.querySelector(`[data-loc="${params.from || params.loc || ""}"]`);
    if (feedback && back) feedback.click = back;
  }

  // Prep mutations return a slim state (docs/63 §5): keep static catalogs and the
  // other trainers' scouting rows from the previous full state.
  const LITE_EXCLUDED = new Set(["new", "state", "resume", "next", "end_prep", "finish", "save"]);
  function mergeLite(next, prev) {
    if (!next?.lite || !prev?.arena) return next;
    const arena = {...prev.arena, ...next.arena};
    const pool = next.arena?.pool_remaining || {};
    arena.catalog = (prev.arena.catalog || []).map((row) =>
      pool[row.sid] != null && pool[row.sid] !== row.pool_remaining ? {...row, pool_remaining: pool[row.sid]} : row);
    arena.bond_catalog = prev.arena.bond_catalog;
    arena.trait_catalog = prev.arena.trait_catalog;
    delete arena.pool_remaining;
    const mine = new Map((next.scouting || []).map((row) => [row.seat, row]));
    const scouting = (prev.scouting || []).map((row) => mine.get(row.seat) || row);
    const merged = {...next, arena, scouting};
    delete merged.lite;
    return merged;
  }
  // A full render costs ~80ms; while a request is in flight only the busy cues change.
  function markBusy(on) {
    document.body.classList.toggle("is-busy", on);
    const fight = $("fight-button");
    if (fight && on) {
      fight.classList.add("busy");
      fight.disabled = true;
    }
  }
  function ownedSnapshot(value) {
    return [...(value?.board || []).flat(), ...(value?.bench || [])]
      .filter(Boolean).map((p) => {
        const element = document.querySelector(`[data-uid="${p.uid}"]`);
        const box = element?.getBoundingClientRect();
        return {...p, star: starsOf(p), point: box ? {x: box.left + box.width / 2,
          y: box.top + box.height / 2} : null};
      });
  }
  function animateUpgrade(piece, before) {
    const target = document.querySelector(`[data-uid="${piece.uid}"]`);
    if (!target) return;
    const box = target.getBoundingClientRect();
    // Bring a bench merge into view before placing its presentation layer.
    if (box.top > innerHeight - 50 || box.bottom < 0) {
      target.scrollIntoView({block: "center", behavior: "instant"});
    }
    const end = target.getBoundingClientRect();
    const point = {x: end.left + end.width / 2, y: end.top + end.height / 2};
    const layer = document.createElement("div");
    layer.className = `merge-stage${piece.shiny ? " merge-shiny" : ""}`;
    layer.setAttribute("aria-hidden", "true");
    const remaining = new Set(ownedSnapshot(state).map((p) => p.uid));
    const sources = before.filter((old) => (piece.family ? old.family?.id === piece.family.id : old.sid === piece.sid) && old.star < piece.star &&
      (old.uid === piece.uid || !remaining.has(old.uid))).slice(0, 3);
    // The newly purchased copy does not exist in the pre-action snapshot.
    // Show all three contributing cards, including that incoming copy.
    while (sources.length < 3) sources.push({...piece, star: piece.star - 1,
      shiny: false, point: {x: point.x + 72, y: point.y - 64}});
    layer.innerHTML = sources.map((old, i) => {
      const start = old.point || {x: point.x + (i - 1) * 72, y: point.y - 64};
      const dx = Math.max(-180, Math.min(180, start.x - point.x));
      const dy = Math.max(-160, Math.min(160, start.y - point.y));
      return `<img class="merge-source" src="${spriteOf(old)}" alt="" style="--dx:${dx}px;--dy:${dy}px;--delay:${i * 45}ms">`;
    }).join("") + `<span class="merge-ring"></span><span class="merge-ring second"></span><span class="merge-flash">✦</span><span class="merge-label">${"★".repeat(piece.star)}${piece.family ? (piece.star === 3 ? " 满培养！" : " 进化！") : piece.shiny ? " 闪光！" : " 升星！"}</span>`;
    layer.style.left = `${point.x}px`;
    layer.style.top = `${point.y}px`;
    document.body.append(layer);
    target.classList.add("unit-upgrade");
    const announce = $("merge-status");
    announce.textContent = piece.family ? `${piece.name}达到培养第 ${piece.star} 档` : `${piece.name}升为${piece.star}星${piece.shiny ? "，成为闪光精灵" : ""}`;
    setTimeout(() => {layer.remove(); target.classList.remove("unit-upgrade");}, 1500);
  }

  function cell(piece, loc, enemy = false, bench = false, enemyLoc = null) {
    const cls = bench ? "bench-slot" : "tile";
    // Selection, equip targets and busy are applied by syncSelection(), so the
    // markup only changes when the piece itself changes.
    const open = playable();
    const description = piece
      ? `${piece.name}，${starsOf(piece)}星${piece.shiny ? "闪光" : ""}，${roleNames[roleOf(piece)]}，${attackStyle(piece)}，${piece.types.join("、")}${piece.item_name ? "，装备" + piece.item_name : ""}`
      : "空位";
    return `<button type="button" class="${cls}${piece ? "" : " empty"}${piece?.shiny ? " shiny" : ""}${piece?.optimistic ? " opt-arriving" : ""}" ${loc ? `data-loc="${loc}"` : ""} ${enemy && piece && enemyLoc ? `data-enemy-loc="${enemyLoc}" aria-haspopup="dialog"` : ""} ${piece && !enemy ? `data-owned="1"${piece.uid ? ` data-uid="${esc(piece.uid)}"` : ""}` : ""} ${enemy ? !piece ? "disabled" : "" : !open ? "disabled" : ""} ${piece && !enemy && open ? 'draggable="true"' : ""} aria-label="${esc((enemy ? "敌方" : bench ? "备战席" : "我方") + " " + description)}">${piece ? `<img src="${spriteOf(piece)}" alt="" draggable="false"><span class="unit-label">${esc(piece.name)}</span><span class="unit-stars">${"★".repeat(starsOf(piece))}</span>${piece.item ? `<span class="unit-item unit-item-badge" title="已装备：${esc(piece.item_name || piece.item)}">◆ ${esc(piece.item_name || piece.item)}</span>` : `<span class="unit-role role-${roleOf(piece)}" title="${roleNames[roleOf(piece)]}">${roleSymbols[roleOf(piece)]}</span>`}${piece.shiny ? '<span class="shiny-mark">✦</span>' : ""}` : ""}</button>`;
  }
  // HUD, boards, bench and shop: everything an optimistic action changes (docs/66).
  function renderCore() {
    const y = state.you;
    const familyMode = state.arena?.pool_version?.startsWith('families_');
    setText($("pool-summary"), familyMode
      ? `${state.arena.catalog.length} 个家族 · 固定费用 · 累计 1 / 3 / 9 张培养`
      : `${state.arena?.catalog?.length || 0} 种竞技精灵 · 同种同星三合一 · 三星闪光`);
    setText($("help-growth-rules"), familyMode
      ? '商店只卖初始形态，费用固定。累计 1 / 3 / 9 张培养，短链与无进化家族同样可满培养。伊布集齐三只后在个体详情选择路线；进化后仅同分支合并。同一家族对每项羁绊最多计一次。稀有单位全队限一，不参与培养。'
      : '旧对局沿用物种卡池：同种同星三合一，形态保持一致，三星累计九张。上场的不同物种贡献羁绊，同种不同星不重复。传说单位全队限一。');
    setText($("hp"), y.hp);
    $("hp-fill").style.width = `${Math.max(0, Math.min(100, y.hp))}%`;
    setText($("gold"), y.gold);
    setText($("level"), `Lv.${y.level}`);
    setText($("pop"), `${y.on_board}/${y.pop}`);
    setText($("xp-text"), y.xp_next == null ? "满级" : `${y.xp} / ${y.xp_next} XP`);
    $("xp-fill").style.width =
      y.xp_next == null
        ? "100%"
        : `${Math.min(100, (100 * y.xp) / y.xp_next)}%`;
    setText($("round-number"), String(state.round).padStart(2, "0"));
    setText($("phase-label"), state.phase === "over"
        ? "冒险结束"
        : !y.alive
          ? "观战阶段"
          : state.phase === "battle"
            ? "战斗结算"
            : "准备阶段");
    setText($("weather-label"), state.weather.zh === "无" ? "平静" : state.weather.zh);
    $("weather-label").parentElement.title = state.weather.note;
    const opp = state.opponent;
    setText($("opponent-name"), trainerName(opp?.name) || "等待下一轮");
    setText($("enemy-team-name"), trainerName(opp?.name) || "当轮对手");
    setText($("opponent-kind"), opp?.pve ? "野生遭遇" : "训练家对战");
    const enemies = opp?.rows || Array.from({length: 3}, () => []);
    $h("enemy-board").innerHTML = Array.from({ length: (state.arena?.deployment_rows || state.board.length) * 6 }, (_, i) =>
      cell(enemies[Math.floor(i / 6)]?.[i % 6], null, true, false, `g${Math.floor(i / 6)},${i % 6}`),
    ).join("");
    $h("ally-board").innerHTML = state.board
      .flatMap((row, r) => row.map((p, c) => cell(p, `g${r},${c}`)))
      .join("");
    $("bench").style.setProperty("--bench-slots", state.you.bench_cap || 8);
    $h("bench").innerHTML = Array.from(
      { length: state.you.bench_cap || 8 },
      (_, i) => cell(state.bench[i], `b${i}`, false, true),
    ).join("");
    let welcome = $("empty-board-message");
    if (!welcome) {
      welcome = document.createElement("div");
      welcome.id = "empty-board-message";
      welcome.className = "empty-board-message";
      // Anchored to the board itself so it stays centred wherever the board sits.
      (document.getElementById("battlefield") || document.querySelector(".board-scene")).append(welcome);
    }
    welcome.hidden = !playable() || y.on_board > 0;
    welcome.textContent = state.bench.length
      ? "点击备战席精灵，再点棋盘上场"
      : "从下方商店，招募你的第一位伙伴";
    $h("shop").innerHTML = state.shop
      .map((p, i) =>
        p
          ? `<button type="button" class="shop-card${y.gold < p.price ? " unaffordable" : ""}" data-shop="${i}" style="--card-tint:${/^#[0-9a-f]{6}$/i.test(p.colors?.[0]) ? p.colors[0] + "20" : "#e9efda"}" aria-label="查看${esc(p.name)}详情，${roleNames[roleOf(p)]}，${p.price}金币"><div class="shop-art"><span class="shop-tier">${p.tier} 费 · ★</span><span class="shop-role role-${roleOf(p)}">${roleNames[roleOf(p)]}</span>${p.pool_remaining != null ? `<span class="shop-stock${Number(p.pool_remaining) <= 3 ? " shop-stock-low" : ""}">剩 ${Number(p.pool_remaining)}</span>` : ""}<img src="${spriteOf(p)}" alt="" draggable="false"><span class="shop-buy-hint">+</span></div><div class="shop-info"><div class="shop-name">${esc(p.name)}<span class="shop-price">${p.price}${icon("coin")}</span></div><div class="shop-types">${p.types.map((t) => `<span class="type-tag">${esc(t)}</span>`).join("")}</div><div class="shop-move"><span>${esc(nativeOf(p).name)}</span><span>${attackStyle(p)} ${p.range}格</span></div><div class="shop-skill-tags">${skillTags(p)}${p.trait ? `<span class="trait-shop-tag">◎ ${esc(p.trait.name)}</span>` : ""}</div></div></button>`
          : `<div class="shop-card sold"><div class="sold-content">${icon("ball")}<p>伙伴已加入</p></div></div>`,
      )
      .join("");
    syncSelection();
  }
  function hintText() {
    const y = state.you;
    return needsResume
      ? "进度需要核对。请点击页脚的「继续存档」，再继续操作。"
      : equipItem
        ? "已选择装备：点击棋盘或备战席中的精灵，为它装备。"
        : shopSelected != null
          ? "已选中商店伙伴。点操作条的「招募」加入备战席，双击卡片直接招募，再点一次取消选择。"
          : selected
            ? "伙伴已选中。点击目标格移动或交换，双击直接上场 / 下场，再点一次取消选择。"
          : state.phase === "over"
            ? "每一场冒险，都会让下一次相遇更有把握。再来一场吧。"
            : !y.alive
              ? "你已结束这场冒险。可以继续观战，看看最终的冠军是谁。"
              : state.phase === "battle"
                ? "本轮战果已经保存。查看回放后，点击下一轮继续冒险。"
                : !y.on_board
                  ? state.bench.length
                    ? "伙伴已来到备战席。点击它，再点击棋盘格，或者选择「一键上场」。"
                    : "冒险从一次相遇开始。点击商店中的精灵看看详情，再把它招募到备战席。"
                  : "准备阶段不限时。调整阵容、点亮羁绊，准备好了就开始战斗。";
  }
  // The hint line doubles as the selection info strip (docs/70): what the selected
  // unit's native skill and trait do, with glossary terms, plus its shortcuts.
  function selectionInfo() {
    const p = shopSelected != null ? state.shop?.[shopSelected] : selected ? pieceAt(selected) : null;
    if (!p) return "";
    const mark = (text) => window.PlayGlossary?.mark ? window.PlayGlossary.mark(text) : esc(text);
    const skill = nativeOf(p);
    const parts = [`<b class="hint-name">${esc(p.name)}</b>`];
    if (skill?.name) parts.push(`<span class="hint-skill">本命「${esc(skill.name)}」：${mark(skill.description || "")}</span>`);
    if (p.trait?.name) parts.push(`<span class="hint-trait">特性「${esc(p.trait.name)}」</span>`);
    if (p.item_name) parts.push(`<span class="hint-item">◆ ${esc(p.item_name)}</span>`);
    return parts.join(" ");
  }
  function renderHint() {
    const info = needsResume || equipItem ? "" : selectionInfo();
    const prefix = shopSelected != null && info ? "已选中商店伙伴 · " : "";
    $h("tutorial-hint").innerHTML = info ? `${prefix}${info}` : esc(hintText());
    // Touch screens: no right click, no keyboard (mobile audit L1).
    const touch = Boolean(window.matchMedia?.("(pointer: coarse)")?.matches);
    setText(document.querySelector(".hint-step"), touch
      ? (shopSelected != null ? "点「招募」或双击卡片 · 再点取消 · 长按更多"
        : selected ? `双击${selected[0] === "b" ? "上场" : "下场"} · 再点取消 · 长按更多`
          : "拖动或先点精灵再点格子布阵 · 长按更多操作")
      : shopSelected != null ? "双击卡片招募 · 再点取消 · 右键更多 · Esc 取消"
        : selected ? `双击${selected[0] === "b" ? "上场" : "下场"} · 再点取消 · 右键/长按更多 · Esc 取消`
          : "拖动或先点精灵再点格子布阵 · 右键/长按更多操作 · 空格开战");
  }
  // Pure UI state: toggle classes on the existing tiles / cards (no rebuild).
  function syncSelection() {
    const equipping = Boolean(equipItem) && playable();
    for (const host of [$("ally-board"), $("bench")]) {
      for (const tile of host?.querySelectorAll("[data-loc]") || []) {
        const on = tile.getAttribute("data-loc") === selected;
        tile.classList.toggle("selected", on);
        if (on) tile.setAttribute("aria-pressed", "true");
        else if (tile.hasAttribute("aria-pressed")) tile.removeAttribute("aria-pressed");
        tile.classList.toggle("equip-target", equipping && tile.hasAttribute("data-owned"));
        tile.classList.remove("drop-target");
      }
    }
    // The enemy unit open in the scout panel is the "selected" enemy: a second click closes it.
    const scouted = $("scout-dialog")?.open && scoutUnit?.source === "opponent" ? scoutUnit.loc : null;
    for (const tile of $("enemy-board")?.querySelectorAll("[data-enemy-loc]") || [])
      tile.classList.toggle("selected", tile.getAttribute("data-enemy-loc") === scouted);
    for (const card of $("shop")?.querySelectorAll("[data-shop]") || []) {
      const on = Number(card.getAttribute("data-shop")) === shopSelected;
      card.classList.toggle("selected", on);
      if (on) card.setAttribute("aria-pressed", "true");
      else if (card.hasAttribute("aria-pressed")) card.removeAttribute("aria-pressed");
    }
  }
  function layoutContext(reason = "full") {
    return {state, api, canPrep, playable, pieceAt, selected: () => selected, reason,
      shopSelected: () => shopSelected, equipItem: () => equipItem, busy: () => busy || deploying, actions};
  }
  // Selection and quick actions for the context menu / previews / guide (docs/70).
  const actions = {
    selectUnit(loc) {
      if (!pieceAt(loc)) return;
      selected = loc; shopSelected = null; equipItem = null; renderSelection();
    },
    selectShop(i) {
      if (!state?.shop?.[i]) return;
      shopSelected = Number(i); selected = null; equipItem = null; renderSelection();
    },
    selectEquip(key) {
      equipItem = key; selected = null; shopSelected = null; renderSelection();
    },
    clear() {
      if (selected == null && shopSelected == null && !equipItem) return;
      selected = null; shopSelected = null; equipItem = null; renderSelection();
    },
    quickPlace: (loc) => canPrep() && pieceAt(loc) ? quickPlace(loc, pieceAt(loc)) : null,
    // Touch drag (play_phone.js, docs/74): the same move as a mouse drop.
    move(from, to) {
      if (!canPrep() || !from || !to || from === to || !pieceAt(from)) return null;
      selected = null; shopSelected = null; equipItem = null;
      return api("move", { from, to });
    },
    bestBoardCell: (p) => bestBoardCell(p),
    buyAndPlace: (i) => buyAndPlace(i),
    autoDeploy: () => autoDeploy(),
    openEnemy: (loc, focus) => openEnemyPiece(loc, focus),
    openScout: (seat) => openScout(seat),
    openDetail: () => revealPanel("detail", ".unit-section"),
    toast: (message, error = false) => toast(message, error),
  };
  /** Selection / shop preview / equip target changed: no section rebuilds. */
  function renderSelection() {
    if (!state) return render();
    if (shopSelected != null && !state.shop[shopSelected]) shopSelected = null;
    syncSelection();
    renderHint();
    renderDetail();
    renderInventory();
    const ctx = layoutContext("selection");
    window.PlayDepth?.render(ctx);
    window.PlayKeywords?.render(ctx);
    window.PlayWeather?.render(ctx);
    window.PlayTree?.render(ctx);
    window.PlayBranch?.render(ctx);
    window.PlayLayout?.render(ctx);
    window.PlayInteractions?.render(ctx);
    renderHelpers(ctx);
    window.PlayFeedback?.selection({selected, shopSelected, equipItem});
  }
  function renderHelpers(ctx) {
    window.PlayOverlay?.render(ctx);
    window.PlayPhone?.render(ctx);
    window.PlayContext?.render(ctx);
    window.PlayPreview?.render(ctx);
    window.PlayGuide?.render(ctx);
  }
  function render() {
    const locked = busy || deploying;
    for (const id of ["new-confirm", "result-new", "resume-button", "backup-button", "new-backup"])
      $(id).disabled = locked || ((id === "backup-button" || id === "new-backup") && !sid);
    for (const button of document.querySelectorAll("[data-restart]"))
      button.disabled = locked;
    if (!state) {
      $("fight-button").disabled =
        $("refresh-button").disabled =
        $("levelup-button").disabled =
        $("lock-button").disabled =
        $("deploy-button").disabled =
          true;
      if (busy) setText($("save-status"), "正在连接冒险…");
      return;
    }
    if (shopSelected != null && !state.shop[shopSelected]) shopSelected = null;
    renderCore();
    const y = state.you,
      prep = canPrep();
    setText($("shop-count"), state.shop.length);
    $("shop").style.setProperty("--shop-slots", state.shop.length);
    $("refresh-button").disabled = !prep || y.gold < y.refresh_cost;
    $("refresh-button").innerHTML =
      `${icon("refresh")} 刷新 <span>${y.refresh_cost} ${icon("coin")}</span>`;
    $("levelup-button").disabled =
      !prep || y.gold < y.xp_cost || y.xp_next == null;
    $h("levelup-button").innerHTML =
      `${icon("plus")} 购买经验 <span>${y.xp_cost} 金币</span>`;
    $("lock-button").disabled = !prep;
    $("lock-button").classList.toggle("locked", y.shop_locked);
    $("lock-button").setAttribute("aria-pressed", String(y.shop_locked));
    $("lock-button").setAttribute(
      "aria-label",
      y.shop_locked ? "解除商店锁定" : "锁定商店",
    );
    $("lock-button").title = y.shop_locked
      ? "已锁定：下一轮保留，手动刷新会解锁"
      : "锁定商店：下一轮保留伙伴";
    $("deploy-button").disabled =
      !prep || !state.bench.length || y.on_board >= y.pop;
    $("fight-button").disabled = locked || needsResume;
    const fightLabel = busy
      ? "正在处理…"
      : state.phase === "over"
        ? "查看最终排名"
        : state.phase === "battle"
          ? "查看战斗回放"
          : !y.alive
            ? "继续观战"
            : "开始战斗";
    $h("fight-button").innerHTML =
      `${icon("swords")}<span>${fightLabel}</span>${icon("arrow")}`;
    $("fight-button").classList.toggle("busy", locked);
    renderHint();
    renderBonds();
    renderDetail();
    renderInventory();
    renderSystems();
    renderCombinations();
    renderRoundLoot();
    renderComponentChoices();
    renderStandings();
    renderBattleHistory();
    if ($("scout-dialog").open) renderScout();
    if ($("catalog-dialog").open) renderCatalog();
    if (state.arena?.pool_version?.startsWith('families_')) {
      document.querySelectorAll('a[href^="/pokedex"]').forEach(link => {
        const url = new URL(link.getAttribute('href'), location.origin);
        url.searchParams.set('pool', state.arena.pool_version);
        const href = url.pathname + url.search + url.hash;
        if (link.getAttribute('href') !== href) link.setAttribute('href', href);
      });
    }
    $h("battle-log").innerHTML =
      state.log
        .slice(-5)
        .reverse()
        .map((row) => `<p>${esc(trainerName(row))}</p>`)
        .join("") || '<p class="empty-copy">新的故事，等你写下。</p>';
    setText($("save-status"), needsResume
      ? "请点击「继续存档」重新核对进度。"
      : state.save?.warning ||
        (state.save?.sequence
          ? `进度已自动保存 · 第 ${state.round} 轮`
          : "每次操作自动保存"));
    $("battle-next").disabled = locked || ($("battle-dialog").open && playback.n > 0 && !playback.verdictShown);
    // Depth edition decorates panels first; the board-centric layout (docs/61)
    // then mirrors the result into the HUD, dock badges and contextual bar.
    const context = layoutContext();
    window.PlayDepth?.render(context);
    window.PlayKeywords?.render(context);
    window.PlayWeather?.render(context);
    window.PlayTree?.render(context);
    window.PlayBranch?.render(context);
    window.PlayLayout?.render(context);
    window.PlayInteractions?.render(context);
    renderHelpers(context);
    window.PlayFeedback?.selection({selected, shopSelected, equipItem});
    window.PlayMusic?.update({phase: state.phase, round: Number(state.round) || 1, hp: state.you?.hp,
                              alive: state.you?.alive, pve: Boolean(state.opponent?.pve)});
  }
  // Reveal a preparation panel: the drawer/sheet when the layout is loaded, else scroll.
  function revealPanel(panel, fallback) {
    if (window.PlayLayout?.open) window.PlayLayout.open(panel);
    else document.querySelector(fallback)?.scrollIntoView({behavior: "smooth", block: "nearest"});
  }
  function renderCombatStats(scope, stats, combatants, highlights) {
    const container = $(`${scope}-statistics`);
    if (!recordedStats(stats)) {
      container.innerHTML = '<div class="stat-heading"><h3>战斗统计</h3><span>未记录</span></div><p class="stats-unavailable">这份旧战果未记录单位统计，无法还原输出、治疗与承伤。</p>';
      return;
    }
    const loadout = new Map((combatants || []).map((unit) => [Number(unit.idx), unit]));
    const kindTag = {sash: "披带", technique: "技能机", item: "装备"};
    const highlightRows = (highlights || []).filter((row) => row.team === undefined || Number(row.team) === 0);
    const highlightHtml = highlightRows.length ? `<div class="loadout-highlights" aria-label="装备与技能高光"><span class="loadout-highlights-title">装备与技能高光</span>${highlightRows.map((row) => `<p class="loadout-highlight"><i class="buff-src ${row.kind === "technique" ? "src-augment" : "src-item"}">${kindTag[row.kind] || "装备"}</i><strong>${esc(row.unit ? `${row.unit} · ` : "")}${esc(row.name)}</strong><span>${esc(row.text)}</span></p>`).join("")}</div>` : "";
    const view = statViews[scope];
    const metric = statMetrics.find((entry) => entry.key === view.metric);
    const units = stats.units.filter((unit) => Number(unit.team) === view.team)
      .sort((a, b) => (statValue(b[view.metric]) ?? -1) - (statValue(a[view.metric]) ?? -1)
        || Number(a.idx) - Number(b.idx));
    const total = (stats.totals || []).find((row) => Number(row.team) === view.team);
    const maximum = Math.max(0, ...units.map((unit) => statValue(unit[view.metric]) ?? 0));
    const teams = scope === "scout" ? [scoutName(scoutSubject()), trainerName(scoutReport()?.opp_name) || "当场对手"] : ["我方", "敌方"];
    const teamName = esc(teams[view.team]);
    container.innerHTML = `${highlightHtml}<div class="stat-heading"><h3>战斗统计</h3><span>全场结算 · 含阵亡精灵</span></div>
      <div class="stat-teams" role="group" aria-label="选择统计阵营">${[0, 1].map((team) => `<button type="button" data-stat-scope="${scope}" data-stat-team="${team}" aria-pressed="${team === view.team}">${team === 0 ? "● " : "▲ "}${esc(teams[team])}</button>`).join("")}</div>
      <div class="stat-metrics" role="group" aria-label="选择统计指标并按数值排序">${statMetrics.map((entry) => `<button type="button" data-stat-scope="${scope}" data-stat-metric="${entry.key}" aria-pressed="${entry.key === view.metric}" title="${entry.note}"><span>${entry.label}</span><strong>${statNumber(entry.key === "kills" ? units.reduce((sum, unit) => sum + (statValue(unit.kills) ?? 0), 0) : total?.[entry.key])}</strong></button>`).join("")}</div>
      <div class="stat-ranking-heading"><span>${teamName} · ${metric.label}排行</span><small>由高到低 · ${units.length} 位伙伴</small></div>
      <ol class="stat-unit-list" data-stat-ranking="${view.metric}" aria-label="${teamName}${metric.label}排行">${units.map((unit, rank) => {
        const value = statValue(unit[view.metric]);
        const width = maximum > 0 && value != null ? Math.max(0, Math.min(100, value / maximum * 100)) : 0;
        const role = Object.hasOwn(roleNames, unit.role) ? roleNames[unit.role] : "";
        const selfHeal = view.metric === "healing_done" && statValue(unit.self_healing) != null
          ? `<small class="stat-self-heal">其中自疗 ${statNumber(unit.self_healing)}</small>` : "";
        const unitSprite = spriteOf({...unit, shiny: unit.shiny ?? starsOf(unit) === 3});
        const gear = loadout.get(Number(unit.idx));
        const gearBadges = `${gear?.item_name ? `<span class="stat-loadout stat-loadout-item" title="装备">${esc(gear.item_name)}</span>` : unit.item ? `<span class="stat-loadout stat-loadout-item" title="装备">携带装备</span>` : ""}${gear?.technique_name ? `<span class="stat-loadout stat-loadout-tm" title="技能机">${esc(gear.technique_name)}</span>` : ""}`;
        return `<li class="stat-unit-row" data-stat-unit="${Number(unit.idx)}"><span class="stat-rank" aria-hidden="true">${rank + 1}</span><img src="${unitSprite}" alt="" loading="lazy"><div class="stat-unit-main"><div class="stat-unit-heading"><strong>${esc(unit.name)}</strong>${unit.mvp ? '<span class="stat-mvp" title="本场 MVP：输出+治疗加权最高">★ MVP</span>' : ""}<span class="stat-unit-stars" aria-label="${starsOf(unit)}星">${"★".repeat(starsOf(unit))}</span></div><small class="stat-unit-role">${esc(role)}${gearBadges ? `<span class="stat-loadouts">${gearBadges}</span>` : ""}</small><div class="stat-bar" aria-hidden="true"><span style="width:${width.toFixed(2)}%"></span></div></div><div class="stat-unit-value"><strong>${statNumber(value)}</strong>${selfHeal}</div></li>`;
      }).join("") || `<li class="stats-empty-team">${teamName}没有上阵精灵。</li>`}</ol>
      <p class="stat-accounting">输出与承伤只计实际掉血。治疗只计有效回血，包含自疗。护盾吸收单列，所有上阵精灵均计入。击杀归属造成最后一段实际生命损失的伤害来源（持续伤害/岩钉归施加者，反噬与自伤不算）。★ MVP 为全队输出+治疗加权最高者。</p>`;
    container.dataset.team = String(view.team);
  }
  function selectStatView(target) {
    const scope = target.dataset.statScope;
    if (!Object.hasOwn(statViews, scope) || (scope === "battle" && !playback.verdictShown)) return;
    const view = statViews[scope];
    let selector;
    if (["0", "1"].includes(target.dataset.statTeam)) {
      view.team = Number(target.dataset.statTeam);
      selector = `[data-stat-team="${view.team}"]`;
    } else if (statMetrics.some((metric) => metric.key === target.dataset.statMetric)) {
      view.metric = target.dataset.statMetric;
      selector = `[data-stat-metric="${view.metric}"]`;
    } else return;
    const report = scope === "scout" ? scoutReport() : scope === "history" ? historyReport : playback.meta;
    renderCombatStats(scope, report?.statistics, report?.combatants, report?.loadout_highlights);
    $(`${scope}-statistics`).querySelector(selector)?.focus();
  }
  function renderBattleHistory() {
    const rows = Array.isArray(state?.battle_history) ? state.battle_history : [];
    const emptyMessage = Number(state?.round) > 1 || Number(state?.stats?.battles) > 0
      ? "旧回合未记录统计，从下一场战斗开始保留每轮战报。"
      : "完成第一场战斗后，这里会留下每轮战报。";
    $("battle-history-count").textContent = `${rows.length} 场`;
    const lastRow = rows.at(-1);
    $("last-result-button").hidden = !lastRow;
    $("last-result-round").textContent = lastRow ? `· 第 ${Number(lastRow.round)} 轮` : "";
    // 跨轮生涯：同名棋子跨轮伤害/击杀小计（旧轮次未记录统计的自动跳过）。
    const career = new Map();
    for (const row of rows) {
      if (!recordedStats(row.statistics)) continue;
      for (const unit of row.statistics.units) {
        if (Number(unit.team) !== 0) continue;
        const key = `${Number(unit.sid)}:${String(unit.name)}`;
        const entry = career.get(key) || { name: String(unit.name), damage: 0, kills: 0, rounds: 0 };
        entry.damage += statValue(unit.damage_dealt) ?? 0;
        entry.kills += statValue(unit.kills) ?? 0;
        entry.rounds += 1;
        career.set(key, entry);
      }
    }
    const careerRows = [...career.values()].sort((a, b) => b.damage - a.damage || b.kills - a.kills || a.name.localeCompare(b.name, "zh-CN"));
    $h("battle-career").innerHTML = careerRows.length
      ? `<div class="battle-career-heading"><span>生涯小计</span><small>同名伙伴跨轮累计 · 仅含已记录统计的轮次</small></div>${careerRows.map((entry) => `<p class="battle-career-row"><strong>${esc(entry.name)}</strong><span>累计输出 ${statNumber(entry.damage)} · 击杀 ${statNumber(entry.kills)}</span><small>上阵 ${entry.rounds} 轮</small></p>`).join("")}`
      : "";
    $h("battle-history").innerHTML = rows.slice().reverse().map((row) => {
      const verdict = reportVerdict(row.winner);
      return `<button type="button" class="history-entry ${verdict.kind}" data-battle-report="${Number(row.round)}" aria-haspopup="dialog" aria-label="查看第${Number(row.round)}轮战报"><span class="history-round">${String(row.round).padStart(2, "0")}</span><span class="history-entry-main"><strong>第 ${Number(row.round)} 轮 <em>${verdict.label}</em></strong><small>${esc(trainerName(row.opp_name) || (row.pve ? "野生遭遇" : "当轮对手"))}${row.ghost ? " · 镜像对手" : ""}</small></span><span class="history-entry-end"><small>${battleDuration(row.duration)}</small><span>${recordedStats(row.statistics) ? "查看统计 →" : "统计未记录 →"}</span></span></button>`;
    }).join("") || `<p class="empty-copy history-empty">${emptyMessage}</p>`;
  }
  function openHistoryReport(round) {
    const row = (state?.battle_history || []).find((entry) => Number(entry.round) === Number(round));
    if (!row) return;
    historyReport = row;
    Object.assign(statViews.history, {team: 0, metric: "damage_dealt"});
    const verdict = reportVerdict(row.winner);
    $("history-report-title").textContent = `第 ${row.round} 轮 · 战报`;
    $("history-report-subtitle").textContent = `${row.pve ? "野生遭遇" : "训练家对战"} · ${trainerName(row.opp_name) || "当轮对手"}${row.ghost ? "（镜像）" : ""} · ${battleDuration(row.duration)}`;
    $("history-report-result").textContent = verdict.label;
    $("history-report-result").className = `history-result ${verdict.kind}`;
    $("history-report-round").innerHTML = (state.battle_history || []).map((entry) => `<option value="${Number(entry.round)}"${Number(entry.round) === Number(row.round) ? " selected" : ""}>第 ${Number(entry.round)} 轮 · ${reportVerdict(entry.winner).label}</option>`).join("");
    $("history-report-round").value = String(row.round);
    renderCombatStats("history", row.statistics, row.combatants, row.loadout_highlights);
    renderBondSpark("history", row.statistics?.units);
    showCombinationSummary(row, "history");
    if (!$("history-report-dialog").open) $("history-report-dialog").showModal();
  }
  const familyBondMode = () => state?.arena?.pool_version?.startsWith('families_');
  const bondCountUnit = () => familyBondMode() ? '个家族' : '种';
  const bondTierUnit = () => familyBondMode() ? '家族档' : '种档';
  const bondRecruitUnit = () => familyBondMode() ? '个不同家族' : '位不同伙伴';
  function renderBonds() {
    const entries = Array.isArray(state.bonds?.entries) ? state.bonds.entries : null;
    if (!entries) {
      $h("synergy-list").innerHTML = (state.synergies || []).map((s) => `<details class="synergy-row${s.tier ? " on" : ""}"><summary><span class="type-dot">${esc((s.zh || s.name || "").slice(0, 1))}</span><strong>${esc(s.zh || s.name)}</strong><small>${Number(s.n)}${s.next ? " / " + Number(s.next) : ""}</small></summary><p>${esc(s.effect || `还需 ${Number(s.need)} 位伙伴。`)}</p></details>`).join("") || '<p class="empty-copy">上场精灵，点亮你的第一组羁绊。</p>';
      $("bond-note").textContent = "按该存档原有规则显示属性计数；只计已上场伙伴。";
      return;
    }
    const catalog = state.arena?.catalog || [];
    const bench = new Set((state.bench || []).filter(Boolean).map(p => p.sid));
    const shop = new Set((state.shop || []).filter(Boolean).map(p => p.sid));
    const priority = sid => bench.has(sid) ? 0 : shop.has(sid) ? 1 : 2;
    $("bond-note").textContent = state.arena?.pool_version?.startsWith('families_')
      ? '同一家族对每项羁绊最多计一次；不同分支可贡献各自属性，每只均占人口。'
      : state.bonds.note || "只计上场的不同物种，同种不同星级不重复，备战席不计入。";
    const ordered = [...entries].sort((a, b) => Number(b.category === "tactic") - Number(a.category === "tactic"));
    let previousCategory = null;
    $h("synergy-list").innerHTML = ordered.map(row => {
      const heading = row.category !== previousCategory ? `<p class="bond-group-title">${row.category === "tactic" ? "战术羁绊 · 玩法配合" : "属性羁绊 · 成员加成"}</p>` : "";
      previousCategory = row.category;
      const candidates = [...(row.candidates || [])].sort((a, b) => priority(a) - priority(b) || a - b).slice(0, 4);
      const nextTier = (row.thresholds || []).find(tier => Number(tier.count) === Number(row.next));
      const effect = row.effect || (nextTier ? `${row.next}${bondTierUnit()}：${nextTier.effect}` : "部署不同伙伴，达到门槛后激活。");
      const available = candidates.map(sid => { const p = catalog.find(p => p.sid === sid); return p ? `<a href="/pokedex?q=${encodeURIComponent(p.name)}"><span>${esc(p.name)}</span><small>${bench.has(sid) ? "备战席" : shop.has(sid) ? "商店" : "图鉴"}</small></a>` : ""; }).join("");
      return `${heading}<details class="synergy-row bond-row${row.tier ? " on" : ""}"><summary><span class="type-dot${row.category === "tactic" ? " tactic" : ""}">${esc((row.name || "").slice(0, 1))}</span><strong>${esc(row.name)}</strong><small>${Number(row.n)}${row.next ? " / " + Number(row.next) : " · 满档"}</small></summary><p class="bond-tier">${row.tier ? `已激活 ${Number(row.tier)} ${bondTierUnit()}` : "尚未激活"}${row.next ? ` · 再补 ${Number(row.need)} ${bondRecruitUnit()}` : ""}</p><p>${esc(effect)}</p>${available ? `<div class="bond-candidates"><span>可补伙伴</span>${available}</div>` : ""}<a class="bond-directory-link" href="/pokedex?tab=bonds&q=${encodeURIComponent(row.name)}">完整成员与门槛 ↗</a></details>`;
    }).join("") || '<p class="empty-copy">上场精灵，点亮你的第一组羁绊。</p>';
  }
  function pieceBonds(p) {
    const entries = [...(state.bonds?.entries || []), ...(state.arena?.bond_catalog || [])];
    return (p.bonds || []).map(id => { const row = entries.find(row => row.id === id); const name = row?.name || id; return `<a href="/pokedex?tab=bonds&q=${encodeURIComponent(id)}">${esc(name)}</a>`; }).join("");
  }
  function unitBuffs(p) {
    const lines = [];
    for (const augment of state?.augments?.selected || []) {
      const scope = augment.scope || "team";
      if (scope === "economy") continue;
      if (scope === "support" && roleOf(p) !== "support") continue;
      const effect = augment.current || augment.brief || augment.description || "";
      lines.push(`<p class="detail-buff"><i class="buff-src src-augment">海克斯</i><strong>${esc(augment.name)}</strong><span>${esc(effect)}</span></p>`);
    }
    for (const id of p.bonds || []) {
      const row = (state?.bonds?.entries || []).find(row => row.id === id);
      if (row && Number(row.tier) > 0)
        lines.push(`<p class="detail-buff"><i class="buff-src src-bond">羁绊</i><strong>${esc(row.name)} · ${Number(row.tier)} ${bondTierUnit()}</strong><span>${esc(row.effect)}</span></p>`);
    }
    for (const track of state.arena?.research?.tracks || []) {
      if (track.stacks) lines.push(`<p class="detail-buff"><i class="buff-src src-augment">研习</i><strong>${esc(track.name)} · ${track.stacks} 层</strong><span>${esc(track.reward)}</span></p>`);
    }
    if (!lines.length) return "";
    return `<div class="detail-buffs"><span class="detail-buffs-title">本局生效加成</span>${lines.join("")}</div>`;
  }
  function familyPanel(p, owned = false) {
    const f = p.family;
    if (!f) return '';
    const waiting = [...(state.board || []).flat(), ...(state.bench || [])].filter(x => x?.family?.id === f.id && x.family.step === 1).length;
    const choices = owned && f.step === 1 && f.routes.length > 1;
    const routes = f.step > 1 ? f.routes.filter(r => r.branch === f.branch) : f.routes;
    return `<section class="skill-slot family-growth-panel"><div class="skill-slot-heading"><span>${f.rare ? '稀有 · 全队限一' : `培养 ${f.step}/3 · 累计 ${f.copies} 张`}</span><a href="/pokedex?q=${encodeURIComponent(f.entrance)}&stage=${f.step}&pool=${encodeURIComponent(state.arena.pool_version)}" target="_blank" rel="noopener">图鉴对比 ↗</a></div><p>商店一直出售 ${esc(f.entrance)} · 每张 ${f.cost} 金。${f.rare ? '单张即战力，不参与培养。' : '三只同档合成，满培养共需九张。'}</p>${routes.map(r=>`<p>${r.names.map(esc).join(' → ')}${r.names.length < 3 && !f.rare ? ' → 满培养' : ''}${f.routes.length > 1 ? `<br><strong>${esc(roleNames[r.role])} · ${esc(r.skill)}</strong><br>${esc(r.description)}${r.trait?.playstyle ? `<br><strong>${esc(r.trait.playstyle)} · ${esc(r.trait.name)}</strong><br>${esc(r.trait.description)}` : ""}` : ''}</p>`).join('')}${f.step > 1 && f.routes.length > 1 ? '<p>进化路线已锁定，之后仅同分支可合并。</p>' : ''}${choices ? `<p>${waiting >= 3 ? '<strong>已集齐三只：选一条路线立即合成。</strong>' : `集齐三只后选择进化方向（还差 ${3 - waiting} 只），不会自动合成。`}之后仅同分支可合并。当前持有 ${waiting} 只初始形态。</p><div class="detail-actions">${f.routes.map(r=>`<button data-family-evolve="${r.branch}" ${!canPrep() || waiting < 3 ? 'disabled' : ''}>进化为 ${esc(r.names[r.names.length-1])}</button>`).join('')}</div>` : ''}</section>`;
  }
  function renderDetail() {
    if (shopSelected != null) {
      renderShopDetail();
      return;
    }
    const p = pieceAt(selected);
    if (!p) {
      $h("unit-detail").innerHTML =
        `<div class="empty-detail">${icon("ball")}<p>点击一只精灵<br>了解它的战斗风格</p></div>`;
      return;
    }
    $h("unit-detail").innerHTML =
      `<div class="unit-detail-card"><img src="${spriteOf(p)}" alt="${esc(p.name)}"><h3>${esc(p.name)}</h3><p class="detail-star">${"★".repeat(starsOf(p))}${p.shiny ? " · 闪光" : ""}</p><p class="role-${roleOf(p)}">${roleNames[roleOf(p)]} · ${attackStyle(p)} · ${esc(p.types.join(" / "))}</p><div style="clear:both"></div><p>${esc(p.role_description || "")}</p>${skillSlots(p)}${familyPanel(p, true)}${p.bonds?.length ? `<div class="unit-bonds"><span>所属羁绊</span>${pieceBonds(p)}</div>` : ""}<div class="detail-stat"><span>攻击方式</span><b>${attackStyle(p)} · ${p.range} 格</b></div>${p.item ? `<div class="detail-item"><p class="detail-item-heading"><span class="detail-item-badge" aria-hidden="true">◆</span><strong>装备：${esc(p.item_name)}</strong></p><p>${esc(p.item_effect)}</p></div>` : ""}${unitBuffs(p)}<div class="detail-actions"><button data-open-system="techniques">为它学习技能</button><button data-action="sell" class="sell-button" ${!canPrep() ? "disabled" : ""}>出售 +${p.sell} 金币</button>${p.item ? `<button data-action="unequip" ${!canPrep() ? "disabled" : ""}>卸下装备</button>` : ""}<button data-action="cancel-select">取消选择</button></div></div>`;
  }
  function renderShopDetail() {
    const p = state?.shop?.[shopSelected];
    if (!p) {
      shopSelected = null;
      renderDetail();
      return;
    }
    const y = state.you;
    const reason = !playable()
      ? "准备阶段才能招募"
      : y.gold < p.price
        ? `金币不足，还差 ${p.price - y.gold} 金币`
        : "";
    $h("unit-detail").innerHTML =
      `<div class="unit-detail-card shop-detail"><img src="${spriteOf(p)}" alt="${esc(p.name)}"><h3>${esc(p.name)}</h3><p class="detail-star">${"★".repeat(starsOf(p))} · ${p.tier} 费${p.shiny ? " · 闪光" : ""}</p><p class="role-${roleOf(p)}">${roleNames[roleOf(p)]} · ${attackStyle(p)} · ${esc(p.types.join(" / "))}</p><div style="clear:both"></div><p>${esc(p.role_description || "")}</p>${skillSlots(p, { learned: false })}${familyPanel(p)}${p.bonds?.length ? `<div class="unit-bonds"><span>所属羁绊</span>${pieceBonds(p)}</div>` : ""}<div class="detail-stat"><span>攻击方式</span><b>${attackStyle(p)} · ${p.range} 格</b></div>${p.pool_remaining != null ? `<div class="detail-stat"><span>共享池剩余</span><b>${Number(p.pool_remaining)} / ${Number(p.pool_total)} 张</b></div>` : ""}<div class="detail-actions"><button class="recruit-button" data-shop-buy="${shopSelected}" ${reason || !canPrep() ? "disabled" : ""} aria-label="招募${esc(p.name)}，${p.price}金币${reason ? "，" + reason : ""}">招募 · ${p.price} ${icon("coin")}</button><button data-action="cancel-select">取消选择</button>${reason ? `<p class="recruit-note">${reason}</p>` : ""}</div></div>`;
  }
  function renderInventory() {
    const items = state.items;
    let html = items.components
      .map(
        (c) =>
          `<div class="inventory-item"><span>${esc(c.name)}</span><small>× ${c.n}</small></div>`,
      )
      .join("");
    html += items.finished
      .map(
        (item) =>
          `<button class="equip-button${equipItem === item.key ? " active" : ""}" data-equip="${esc(item.key)}" ${!canPrep() ? "disabled" : ""}><span><b>${esc(item.name)}</b><span class="item-description">${esc(item.effect)}</span></span><small>${equipItem === item.key ? "选择精灵…" : "装备 ↗"}</small></button>`,
      )
      .join("");
    const equipped = ownedLocations().filter(({ piece }) => piece.item);
    if (equipped.length)
      html +=
        '<p class="inventory-heading">已装备</p>' +
        equipped
          .map(
            ({ piece, loc }) =>
              `<div class="inventory-item equipped-row"><span>◆ ${esc(piece.item_name || piece.item)}</span><small>已装备给 ${esc(piece.name)}${loc[0] === "b" ? " · 备战席" : ""}</small></div>`,
          )
          .join("");
    if (items.craftable.length)
      html +=
        '<p class="inventory-heading">可合成装备</p>' +
        items.craftable
          .map(
            (item) =>
              `<button class="craft-button" data-craft="${esc(item.key)}" ${!canPrep() ? "disabled" : ""}><span><b>${esc(item.name)}</b><span class="item-description">${esc(item.recipe)} · ${esc(item.effect)}</span></span><small>合成 +</small></button>`,
          )
          .join("");
    $h("inventory").innerHTML =
      html || '<p class="empty-copy">每轮结算获得随机装备、材料或技能机。</p>';
  }
  // Items live in their own 背包 panel (docs/61); the tablist keeps the other systems.
  const SYSTEM_TABS = ["augments", "techniques", "research", "growth"];
  function setSystemTab(value) {
    if (value === "items") {
      window.PlayLayout?.open?.("bag");
      return;
    }
    if (!SYSTEM_TABS.includes(value)) return;
    systemTab = value;
    for (const name of SYSTEM_TABS) {
      $(name + "-panel").hidden = name !== value;
      $(name + "-tab").setAttribute("aria-selected", String(name === value));
      $(name + "-tab").tabIndex = name === value ? 0 : -1;
    }
  }
  function ownedLocations() {
    const rows = [];
    state.board.forEach((row, r) =>
      row.forEach((piece, c) => {
        if (piece) rows.push({ piece, loc: `g${r},${c}` });
      }),
    );
    state.bench.forEach((piece, i) => {
      if (piece) rows.push({ piece, loc: `b${i}` });
    });
    return rows;
  }
  // Augment progress (docs/61): one node per milestone — chosen, choosable now, or upcoming.
  const AUGMENT_MILESTONES = [[1, "银色"], [7, "金色"], [13, "彩色"]];
  const AUGMENT_GLYPH = {economy: "◎", rule: "§", battle: "⚔", condition: "⚡", growth: "↗"};
  function augmentTrack(pending, picked) {
    const cats = new Map((state.interactions?.augments?.selected || []).map((row) => [row.id, row]));
    const round = Number(state.round) || 1;
    const nodes = AUGMENT_MILESTONES.map(([at, tier], index) => {
      const chosen = picked[index];
      const open = pending.find((reward) => Number(reward.round) === at);
      if (chosen) {
        const cat = cats.get(chosen.id) || {};
        return `<li class="aug-node done tier-${index}"><span class="aug-pin">${AUGMENT_GLYPH[cat.category] || "✦"}</span><button type="button" class="aug-card" data-ix-augment-info="${esc(chosen.id)}"><span class="aug-meta">第 ${at} 轮 · ${tier}${cat.category_name ? " · " + esc(cat.category_name) : ""}</span><strong>${esc(chosen.name)}</strong><span class="aug-brief">${esc(chosen.current || chosen.brief || chosen.description || "")}</span><span class="aug-more">查看效果与上一战收益 →</span></button></li>`;
      }
      if (open) {
        return `<li class="aug-node now tier-${index}"><span class="aug-pin">✦</span><div class="aug-card"><span class="aug-meta">第 ${at} 轮 · ${tier}海克斯</span><strong>三选一，等你决定</strong><span class="aug-brief">${open.options.map((o) => esc(o.name)).join(" · ")}</span><button type="button" class="aug-open" data-ix-open-augment ${!canPrep() ? "disabled" : ""}>立即选择</button></div></li>`;
      }
      const missed = at < round || !state.you.alive;
      return `<li class="aug-node ${missed ? "missed" : "next"} tier-${index}"><span class="aug-pin">${index + 1}</span><div class="aug-card"><span class="aug-meta">第 ${at} 轮 · ${tier}海克斯</span><strong>${missed ? "本局未领取" : at - round === 0 ? "本轮开放" : `还有 ${at - round} 轮`}</strong><span class="aug-brief">${missed ? "旧存档或已结束的对局不会补发。" : "到时从三张候选中选一张，本局持续生效；卡片会显示与你阵容的适配度。"}</span></div></li>`;
    }).join("");
    return `<p class="aug-intro">每局三次海克斯，分别在第 1、7、13 轮。已选的强化本局一直生效。</p><ol class="aug-track">${nodes}</ol>`;
  }
  function renderSystems() {
    const pending = state.augments?.pending || [];
    const picked = state.augments?.selected || [];
    $("augments-count").textContent = pending.length
      ? `${pending.length} 待选`
      : picked.length;
    $("augments-count").classList.toggle("pending", pending.length > 0);
    $h("augments").innerHTML = augmentTrack(pending, picked);
    const techniques = Array.isArray(state.techniques)
      ? state.techniques
      : state.techniques?.inventory || [];
    $("techniques-count").textContent = `${techniques.reduce((n, t) => n + (Number(t.count) || 0), 0)} 台`;
    $h("techniques").innerHTML =
      '<p class="system-note">每只精灵有一个固定原生位和一个学习位，两者可同时生效。常规技能机次数等于培养档，每次用后需 3 次有效普攻再装填；天气机每战一次。替换只改变学习位，不覆盖原生技能。优先消耗一台技能机免费学习，没有机器可花 2 金币；替换不返还旧技能。</p>' +
      techniques
        .map((t) => {
        const eligible = ownedLocations().filter(({ piece }) => piece.technique?.id !== t.id && (Array.isArray(piece.learnable)
            ? piece.learnable.includes(t.id)
            : piece.learnable !== false));
          const choices = eligible
            .map(
              ({ piece, loc }) =>
                `<option value="${loc}" ${selected === loc ? "selected" : ""}>${esc(piece.name)} ${"★".repeat(starsOf(piece))}${piece.technique ? " · 已学" + esc(piece.technique.name) : ""}</option>`,
            )
            .join("");
          const hasMachine = Number(t.count) > 0;
          return `<div class="technique-card${hasMachine ? " stocked" : ""}"><div><strong>${esc(t.name)} <small>${hasMachine ? `技能机 ×${Number(t.count)}` : `${Number(t.cost) || 2} 金币`}</small></strong><p>${esc(t.description)}</p>${t.compatibility ? `<p>${esc(t.compatibility)}</p>` : ""}</div><div class="learn-controls"><select id="learn-${esc(t.id)}" aria-label="${esc(t.name)}学习目标" ${!canPrep() || !eligible.length ? "disabled" : ""}>${choices || '<option value="">先招募兼容的精灵</option>'}</select><button data-learn="${esc(t.id)}" ${!canPrep() || !eligible.length || (!hasMachine && state.you.gold < (t.cost || 2)) ? "disabled" : ""}>${hasMachine ? "使用技能机" : `学习 · ${Number(t.cost) || 2} 金`}</button></div></div>`;
        })
        .join("") +
      (!techniques.length
        ? '<p class="empty-copy">技能机将在野怪轮提供。你可以先完成阵容部署。</p>'
        : "");
    $("items-count").textContent =
      state.items.finished.length + state.items.craftable.length;
    renderResearch();
    renderGrowth();
    setSystemTab(systemTab);
  }
  function renderResearch() {
    const data = state.arena?.research;
    $('research-tab').hidden = !data;
    if (!data) return;
    const tracks = data.tracks || [];
    $('research-count').textContent = `${tracks.reduce((n, r)=>n+r.stacks,0)} / ${tracks.reduce((n, r)=>n+r.limit,0)}`;
    const last = data.last_round ? `最近在第 ${data.last_round} 轮获得：${tracks.filter(r=>(data.earned||[]).includes(r.id)).map(r=>r.name).join('、')}。` : '尚未积累研习；部署对应精灵并完成一次有效配合即可开始。';
    $h('research').innerHTML = `<p class="system-note">${esc(data.description)} 出售、进化与更换阵容保留本局积累，新对局清零。</p><p class="research-recent" role="status">${esc(last)}</p><div class="research-grid">${tracks.map(r=>`<article class="research-card"><div><h3>${esc(r.name)}</h3><b>${r.stacks} / ${r.limit}</b></div><p>${esc(r.condition)}</p><div class="research-meter" role="progressbar" aria-label="${esc(r.name)}" aria-valuenow="${r.stacks}" aria-valuemin="0" aria-valuemax="${r.limit}">${Array.from({length:r.limit},(_,i)=>`<i class="${i<r.stacks?'filled':''}"></i>`).join('')}</div><strong>${esc(r.reward)}</strong><p>每轮最多积累 1 层；满层后不再增加。</p><a href="/pokedex?q=${encodeURIComponent(r.id==='tempo'?'伊布':r.id==='sustain'?'水伊布':'伊布')}&stage=2" target="_blank" rel="noopener">查看相关战术 →</a></article>`).join('')}</div>`;
  }
  function renderGrowth() {
    const data = state.growth,
      tab = $("growth-tab");
    if (!state.arena || !data) {
      tab.hidden = true;
      $("growth-count").textContent = "0";
      return;
    }
    tab.hidden = false;
    if (data.error) {
      $("growth-count").textContent = "!";
      $h("growth").innerHTML = `<p class="empty-copy">${esc(data.error)}</p>`;
      return;
    }
    const challenges = Array.isArray(data.challenges) ? data.challenges : [],
      done = challenges.filter((c) => c.unlocked).length,
      stats = data.stats || {};
    $("growth-count").textContent = `${done}/${challenges.length}`;
    const cards = challenges
      .map(
        (c) =>
          `<div class="growth-challenge${c.unlocked ? " done" : ""}"><div class="growth-challenge-head"><strong>${esc(c.name)}</strong><span>${Math.min(Number(c.current) || 0, Number(c.target) || 1)} / ${Number(c.target) || 1}</span></div><p>${esc(c.description)}</p><div class="growth-progress"><i style="width:${Math.min(100, ((Number(c.current) || 0) / (Number(c.target) || 1)) * 100)}%"></i></div><small class="growth-reward">${c.unlocked ? "已解锁" : "解锁"} · ${c.rewards?.length ? esc(c.rewards.join(" / ")) : "纪念进度 · 无数值奖励"}</small></div>`,
      )
      .join("");
    const unlocks = [
      ...(data.augments || []).map(
        (a) =>
          `<div class="growth-unlock${a.unlocked ? " done" : ""}"><strong>✦ ${esc(a.name)}</strong><p>${esc(a.description)}</p><small>${a.unlocked ? "已进入本局海克斯候选池" : "海克斯候选 · 完成挑战解锁"}</small></div>`,
      ),
      ...(data.traits || []).map(
        (t) =>
          `<div class="growth-unlock${t.unlocked ? " done" : ""}"><strong>◎ ${esc(t.name)}（${esc(t.species_name || "")}）</strong><p>${esc(t.description)}</p><small>${t.unlocked ? "已可在准备期选择" : "互斥特性 · 完成挑战解锁"}</small></div>`,
      ),
    ].join("");
    $h("growth").innerHTML =
      '<p class="system-note">跨局挑战只解锁选项与收藏，不提供永久数值加成；解锁从下一局开始生效，机器人始终使用基础候选池。</p>' +
      `<p class="growth-stats">竞技 ${Number(stats.runs) || 0} 局 · 夺冠 ${Number(stats.wins) || 0} 次 · 累计击杀 ${Number(stats.kills) || 0} · 单局最高连胜 ${Number(stats.streak) || 0} · 点亮羁绊 ${Number(stats.bonds) || 0} 组 · 上场 ${Number(stats.species) || 0} 种</p>` +
      (data.new_this_run?.length
        ? `<p class="growth-new">本次新完成挑战：${esc(data.new_this_run.join("、"))}</p>`
        : "") +
      `<div class="growth-grid">${cards}</div>` +
      '<h3 class="growth-subhead">可解锁内容</h3>' +
      `<div class="growth-grid">${unlocks}</div>`;
  }
  function rewardCards(row) {
    return `<div class="loot-cards">${(row?.grants || []).map((g) => `<div class="loot-card ${esc(g.kind)}"><span class="loot-icon" aria-hidden="true">${g.kind === "technique" ? "◎" : g.kind === "item" ? "◆" : "✧"}</span><div><strong>${esc(g.name)}</strong><small>${g.kind === "technique" ? "技能机 · 免费学习一次" : g.kind === "item" ? "成品装备 · 可直接装备" : "装备组件 · 可用于合成"}</small></div></div>`).join("")}</div>`;
  }
  function renderCombinations() {
    const data = state.combinations;
    const rows = Array.isArray(data?.entries) ? data.entries : [];
    const traits = rows.filter(row => row.source_kind === "trait");
    const base = rows.filter(row => row.stage === "base" && row.source_kind !== "trait");
    const upgrade = rows.filter(row => row.stage !== "base" && row.source_kind !== "trait");
    $("combination-check").hidden = !rows.length;
    $("combination-count").textContent = `${base.filter(row => row.status === "ready").length} 条基础配合已具备 · ${upgrade.filter(row => row.status === "ready").length} 项补强已具备`;
    function facts(label, values, kind) {
      if (!values?.length) return "";
      return `<div class="combination-facts ${kind}"><strong>${label}</strong><ul>${values.map(value => `<li>${esc(value)}</li>`).join("")}</ul></div>`;
    }
    function group(title, entries, stage) {
      if (!entries.length) return "";
      return `<section class="combination-stage ${stage}"><h3>${title}</h3>${entries.map(row => {
        const ready = row.status === "ready";
        return `<article class="combination-row${ready ? " ready" : ""}"><div class="combination-heading"><strong>${esc(row.name)}</strong><span>${stage === "trait" ? "已选择 · 条件触发" : ready ? "配置已具备" : "尚缺配置"}</span></div><p>${esc(row.detail)}</p>${facts("已具备", row.present || row.units?.map(unit => "已上场：" + unit.name), "present")}${facts("缺组件 / 配置", row.missing, "missing")}${facts("需战斗时机 / 对手条件", row.battle_conditions, "conditions")}${facts("互斥 / 取舍", row.conflicts, "conflicts")}</article>`;
      }).join("")}</section>`;
    }
    $h("combinations").innerHTML = group("基础配合 · 本命与属性先配合", base, "base") + group("按战局补强 · 装备、天气与海克斯", upgrade, "upgrade") + group("个体特性 · 查看触发与取舍", traits, "trait") + `<p class="combination-note">${esc(data?.note || "配置齐全仍需战斗中的有效命中、治疗和站位条件。")}</p>`;
  }
  function renderComponentChoices() {
    const container = $("component-choices");
    const rewards = Array.isArray(state.component_choices) ? state.component_choices : [];
    container.hidden = !rewards.length;
    if (!rewards.length) { memo(container).innerHTML = ""; return; }
    const pending = rewards.filter(reward => reward.status === "pending");
    const stock = new Map((state.items?.components || []).map(part => [part.key || part.id, Number(part.n) || 0]));
    function craftAfter(option, item) {
      return (item.recipes || []).some(pair => {
        const counts = new Map(stock);
        counts.set(option.id, (counts.get(option.id) || 0) + 1);
        for (const part of pair) { const key = typeof part === "string" ? part : part.id; const n = counts.get(key) || 0; if (!n) return false; counts.set(key, n - 1); }
        return pair.length === 2;
      });
    }
    memo(container).innerHTML = `<div class="component-choice-heading"><div><span class="eyebrow">COMPONENT SUPPLY</span><h3>定向组件补给</h3></div><span>${pending.length ? pending.length + " 次待领" : "已处理"}</span></div><p class="component-choice-note">第3、6轮实际结算后各一次八选一，独立于胜2份 / 败1份的随机战利品。${canPrep() ? "选择所缺材料，领取后加入仓库。" : "下一准备期可领取；当前暂不能选择。"}</p>${rewards.map(reward => {
      if (reward.status !== "pending") { const chosen = (reward.options || []).find(option => option.id === reward.choice); return `<p class="component-choice-receipt">第 ${Number(reward.round)} 轮 · ${reward.status === "claimed" ? "已领取 " + esc(chosen?.name || reward.choice) : reward.closed_reason === "eliminated" ? "已淘汰，补给关闭" : "对局已结束，补给关闭"}</p>`; }
      return `<div class="component-choice-round"><strong>第 ${Number(reward.round)} 轮 · 选择一件组件</strong><div class="component-choice-options">${(reward.options || []).map(option => {
        const recipes = option.recipe_details || [];
        const ready = recipes.filter(item => !(state.items?.crafting_blocked || []).includes(item.id) && craftAfter(option, item));
        return `<button class="component-choice-option${ready.length ? " craft-ready" : ""}" data-component-choice="${esc(option.id)}" data-component-reward="${esc(reward.id)}" ${!canPrep() ? "disabled" : ""}><strong>${esc(option.name)}</strong><span>可合成：${recipes.map(item => esc(item.name)).join("、") || "查看合成图"}</span>${ready.length ? `<small>领取后可合成：${ready.map(item => esc(item.name)).join("、")}</small>` : '<small>补一块材料 · 再按配方合成</small>'}</button>`;
      }).join("")}</div></div>`;
    }).join("")}<a href="/pokedex?tab=items&view=recipes">查看完整装备合成图 ↗</a>`;
  }
  function combinationSide(data, fields, teamName, guidance = "") {
    let content;
    if (!data) content = '<p class="combination-note">这份战果未记录该方联动统计，不能用零值代替。</p>';
    else {
    const rows = Array.isArray(data.by_key) ? data.by_key : [];
    const totals = [["total_energy", "实际回能"], ["total_shield", "新增护盾"], ["absorbed", "护盾实吸"]];
    if (Object.hasOwn(data, "total_damage")) totals.push(["total_damage", "已结算的强化额外生命损失"], ["damage_absorbed", "强化部分被盾吸收"], ["total_charges", "反击蓄力"], ["total_vulnerable", "成功施加易伤"]);
    if (Object.hasOwn(data, "total_spreads")) totals.push(["total_spreads", "成功异常传播"], ["total_tempo_stacks", "有效普攻增层"], ["total_offense_buffs", "直接攻击鼓舞次数"]);
    if (Object.hasOwn(data, "total_healing")) totals.push(["total_healing", "特性 / 装备实际治疗"], ["total_mitigated", "实际避免生命损失"], ["total_cleanses", "实际净化"], ["total_statuses", "成功施加异常"], ["total_accuracy_saves", "修正闪避"], ["total_weakens", "物理压制目标"]);
    if (Object.hasOwn(data, "total_controls")) totals.push(["total_controls", "减速 / 束缚次数"]);
    const visible = rows.filter((row) => row.triggers || row.absorbed || row.charges || row.controls);
    function benefit(row) {
      const metrics = [];
      if (row.energy) metrics.push(`回能 ${Number(row.energy)}`);
      if (row.shield) metrics.push(`新增盾 ${Number(row.shield)}`);
      if (row.absorbed) metrics.push(`护盾实吸 ${Number(row.absorbed)}`);
      if (row.id === "ward_bracer") metrics.push(`蓄力 ${Number(row.charges) || 0} 次`, `强化普攻 ${Number(row.triggers) || 0} 次`, `额外生命损失 ${Number(row.damage) || 0}`, `强化部分被盾吸收 ${Number(row.damage_absorbed) || 0}`);
      if (row.vulnerable) metrics.push(`成功易伤 ${Number(row.vulnerable)} 次`);
      if (row.spreads) metrics.push(`成功传播 ${Number(row.spreads)} 次`);
      if (row.tempo_stacks) metrics.push(`有效普攻增层 ${Number(row.tempo_stacks)} 次（清层后可重新累计）`);
      if (row.offense_buffs) metrics.push(row.id === "trait_guts" ? `毅力 ${Number(row.offense_buffs)} 次 · 3秒物理直接伤害+20%` : row.id === "bond_inspiration" ? `鼓舞 ${Number(row.offense_buffs)} 次 · 3秒直接攻击增益` : `鼓舞 ${Number(row.offense_buffs)} 次 · 每次3秒直接攻击+25%`);
      if (row.controls) metrics.push(`减速 / 束缚 ${Number(row.controls)} 次`);
      if (row.healing) metrics.push(`实际治疗 ${Number(row.healing)}`);
      if (row.cleanses) metrics.push(`实际净化 ${Number(row.cleanses)} 次`);
      if (row.statuses) metrics.push(`成功异常 ${Number(row.statuses)} 次`);
      if (row.mitigated || ["trait_sturdy", "trait_magic_guard"].includes(row.id)) metrics.push(`实际避免生命损失 ${Number(row.mitigated)}`);
      if (row.accuracy_saves) metrics.push(`修正闪避 ${Number(row.accuracy_saves)} 次`);
      if (row.weakens) metrics.push(`物理压制 ${Number(row.weakens)} 名目标`);
      if (row.id.startsWith("trait_") && row.damage) metrics.push(`本次命中的强化额外生命损失 ${Number(row.damage)}`);
      if (row.id.startsWith("trait_") && row.damage_absorbed) metrics.push(`强化部分被盾吸收 ${Number(row.damage_absorbed)}`);
      return `<p class="combination-benefit"><strong>${row.id.startsWith("trait_") ? "特性 · " : ""}${esc(row.name)} · ${Number(row.triggers) || 0} 条生效记录</strong><span>${metrics.join(" · ")}</span></p>`;
    }
    const brief = totals.filter(([key]) => Number(data[key]) > 0).slice(0, 4);
    content = `${brief.length ? `<div class="combination-brief">${brief.map(([key, label]) => `<span><b>${Number(data[key])}</b> ${label}</span>`).join("")}</div>` : ""}${visible.map(benefit).join("") || '<p class="combination-note">本轮未触发联动。检查真实吸盾、异常、有效治疗、击退落点与临战站位，再调整构筑。</p>' + guidance}<details class="combination-metrics"><summary>完整指标 · 含零值</summary><div class="combination-totals">${totals.map(([key, label]) => `<div><b>${Number(data[key]) || 0}</b><span>${label}</span></div>`).join("")}</div></details><details class="combination-accounting"><summary>统计口径与边界</summary><p class="combination-note">只统计实际到账。一项特性可同时产生治疗与回能等多条生效记录，记录数不等于触发机会数。强化伤害只列单次已结算命中的额外部分，不重复计入整次普攻或命中，也不生成第二次攻击；特性与装备治疗只统计真实回复，防伤单列实际避免生命损失，不算护盾或治疗；易伤、异常传播、节拍增层和鼓舞只记录真实生效次数，不推算额外伤害；连击与节拍器共享同目标层数；这里计累计增层，非当前层数，不重复计装备与羁绊。鼓舞不强化毒/灼伤或岩钉；毅力只强化物理直接伤害。盾到期与过量部分不算收益。</p></details>`;
    }
    if (fields) {
      const facts = [["triggers", "岩钉触发"], ["damage", "实际生命损失"], ["absorbed", "护盾吸收"], ["avoided", "厚底靴免疫"], ["cleared", "清除格数"]];
      content += `<details class="combination-fields"><summary>地形联动 · 入格 ${Number(fields.triggers) || 0} 次 · 实际生命损失 ${Number(fields.damage) || 0}</summary><div class="combination-totals">${facts.map(([key, label]) => `<div><b>${Number(fields[key]) || 0}</b><span>${label}</span></div>`).join("")}</div><p class="combination-note">岩钉伤害统计${esc(teamName)}铺场；免疫和清场统计${esc(teamName)}队员。只有真实入格触发，站立不反复扣血。</p></details>`;
    } else content += '<p class="combination-note">地形联动未记录。</p>';
    return content;
  }
  function combinationGuidance() {
    const bondRows = Array.isArray(state?.bonds?.entries) ? state.bonds.entries : null;
    const rows = bondRows || (Array.isArray(state?.synergies) ? state.synergies : [])
      .map(s => ({name: s.zh || s.name, n: Number(s.n) || 0, tier: Number(s.tier) || 0,
        next: s.next == null ? null : Number(s.next), need: Number(s.need) || 0,
        thresholds: [], candidates: []}));
    const near = rows.filter(row => row.next != null && row.need > 0)
      .sort((a, b) => a.need - b.need || b.n - a.n).slice(0, 2);
    if (!near.length)
      return '<p class="combination-guide">羁绊已点亮到当前可达档位。打开准备区「联动检查」，核对基础配合还缺哪些组件与战斗时机。</p>';
    const bench = new Set((state?.bench || []).filter(Boolean).map(p => Number(p.sid)));
    const shop = new Set((state?.shop || []).filter(Boolean).map(p => Number(p.sid)));
    const catalog = state?.arena?.catalog || [];
    const nameOf = sid => catalog.find(p => Number(p.sid) === Number(sid))?.name || "";
    return `<ul class="combination-guide">${near.map(row => {
      const nextTier = (row.thresholds || []).find(t => Number(t.count) === Number(row.next));
      const effect = nextTier?.effect ? `：${esc(nextTier.effect)}` : "";
      const sources = (row.candidates || []).map(Number)
        .filter(sid => bench.has(sid) || shop.has(sid)).slice(0, 2);
      const hint = sources.length
        ? `（${sources.map(sid => `${esc(nameOf(sid))}在${bench.has(sid) ? "备战席" : "商店"}`).filter(text => !text.startsWith("在")).join("、")}）`
        : "";
      return `<li>${row.tier
        ? `当前阵容「${esc(row.name)}」已激活 ${Number(row.tier)} ${bondTierUnit()}，再补 ${Number(row.need)} ${bondRecruitUnit()}点亮 ${Number(row.next)} ${bondTierUnit()}`
        : `当前阵容再上场 ${Number(row.need)} ${bondRecruitUnit()}即可点亮「${esc(row.name)}」`}${effect}${hint}</li>`;
    }).join("")}</ul>`;
  }
  function bondSparkRows(units) {
    const catalog = Array.isArray(state?.arena?.bond_catalog) ? state.arena.bond_catalog : [];
    if (!catalog.length || !Array.isArray(units)) return null;
    if (familyBondMode() && catalog.some(bond => bond.count_unit !== '家族' || !bond.identity_by_species))
      return null;
    const deployed = new Set(units.filter(unit => Number(unit.team) === 0).map(unit => Number(unit.sid)));
    return catalog.map(bond => {
      const members = new Set((bond.members || []).map(Number));
      const identities = [...deployed].filter(sid => members.has(sid))
        .map(sid => familyBondMode() ? bond.identity_by_species[String(sid)] : sid)
        .filter(identity => identity != null);
      const n = new Set(identities).size;
      if (!n) return null;
      const thresholds = [...(bond.thresholds || [])].sort((a, b) => Number(a.count) - Number(b.count));
      const reached = thresholds.filter(t => n >= Number(t.count));
      const next = thresholds.find(t => Number(t.count) > n) || null;
      return {name: bond.name, category: bond.category, n,
        tier: reached.length ? Number(reached.at(-1).count) : 0,
        effect: reached.at(-1)?.effect || "",
        next: next ? Number(next.count) : null,
        need: next ? Number(next.count) - n : 0,
        nextEffect: next?.effect || ""};
    }).filter(Boolean).sort((a, b) => Number(b.tier > 0) - Number(a.tier > 0)
      || a.need - b.need || b.n - a.n || String(a.name).localeCompare(String(b.name), "zh-CN"));
  }
  function renderBondSpark(scope, units) {
    const container = $(`${scope}-bonds`);
    if (!container) return;
    const rows = bondSparkRows(units);
    if (!rows) {
      container.hidden = true;
      container.innerHTML = "";
      return;
    }
    const active = rows.filter(row => row.tier > 0);
    const pending = rows.filter(row => !row.tier && row.need > 0).slice(0, 3);
    container.hidden = false;
    container.innerHTML = `<div class="bond-spark-heading"><h3>羁绊点亮 · 上场阵容</h3><span>${familyBondMode() ? "按上场不同家族计数，同族多形态最多计一次" : "按上场不同物种计数，与准备区口径一致"}</span></div>${
      active.map(row => `<p class="bond-spark-row on"><strong>${esc(row.name)} <small>${Number(row.n)} ${bondCountUnit()}${row.category === "tactic" ? " · 战术" : ""}</small></strong><span>已激活 ${Number(row.tier)} ${bondTierUnit()} · ${esc(row.effect)}${row.next ? ` · 再补 ${Number(row.need)} ${familyBondMode() ? "个家族" : "位"}升 ${Number(row.next)} 档` : " · 已封顶"}</span></p>`).join("") ||
      '<p class="bond-spark-row"><span>本场没有点亮任何羁绊档位。</span></p>'}${
      pending.map(row => `<p class="bond-spark-row"><strong>${esc(row.name)} <small>${Number(row.n)} / ${Number(row.next)} ${bondCountUnit()}</small></strong><span>还差 ${Number(row.need)} ${bondRecruitUnit()}点亮：${esc(row.nextEffect)}</span></p>`).join("")}`;
  }
  // 下局建议：全部由 state / 战报里的真实记录推导，数据缺一项就少一条，不凑数。
  function adviceTeamTotal(stats, team, metric) {
    const row = (stats?.totals || []).find(entry => Number(entry.team) === team);
    return statValue(row?.[metric]) ?? 0;
  }
  function adviceStreakBonus(streak) {
    const length = Math.abs(Number(streak) || 0);
    for (const [threshold, gold] of [[6, 3], [4, 2], [2, 1]])
      if (length >= threshold) return gold;
    return 0;
  }
  function adviceDefeatTips(defeat) {
    const tips = [];
    const by = defeat?.defeated_by;
    if (by) {
      const synergy = by.synergy ? `（${esc(by.synergy)}主羁绊）` : "";
      tips.push(`败于 ${esc(trainerName(by.name).trim())}${synergy}，第 ${Number(by.round)} 轮被扣 ${Number(by.damage)} 血：下局优先补克制其主羁绊的伙伴，或给前排配护盾、防守型装备。`);
    }
    const threat = defeat?.top_threat;
    if (threat) {
      const key = trainerName(threat.name).trim();
      let theirs = 0, total = 0;
      for (const row of Array.isArray(state?.battle_history) ? state.battle_history : []) {
        if (!recordedStats(row.statistics)) continue;
        const damage = adviceTeamTotal(row.statistics, 1, "damage_dealt");
        total += damage;
        if (trainerName(row.opp_name).trim() === key) theirs += damage;
      }
      const share = total > 0 && theirs > 0 ? Math.round(theirs / total * 100) : null;
      tips.push(share == null
        ? `最大威胁 ${esc(key)} 累计打掉你 ${Number(threat.damage)} 血：下次对位优先集火其输出核心。`
        : `最大威胁 ${esc(key)} 累计打掉你 ${Number(threat.damage)} 血，已记录战报中其队伍输出占我方总承伤 ${share}%：下次对位优先集火其输出核心。`);
    }
    return tips;
  }
  function adviceMvpTip(stats, won) {
    if (!recordedStats(stats)) return null;
    const units = stats.units.filter(unit => Number(unit.team) === 0);
    if (units.length < 2) return null;
    const total = units.reduce((sum, unit) => sum + (statValue(unit.damage_dealt) ?? 0), 0);
    if (total <= 0) return null;
    const top = units.reduce((best, unit) =>
      (statValue(unit.damage_dealt) ?? 0) > (statValue(best.damage_dealt) ?? 0) ? unit : best);
    const pct = Math.round((statValue(top.damage_dealt) ?? 0) / total * 100);
    if (pct <= 50) return null;
    return won
      ? `${pct}% 的输出来自 ${esc(top.name)}，是这支队伍的核心：优先给它升星、配齐装备，把优势滚到终局。`
      : `输出过度集中在 ${esc(top.name)} 身上（占全队 ${pct}%）：给它配保护型装备，或补一个第二输出点分担压力。`;
  }
  function adviceHealingTip(lost, stats, round) {
    if (!lost) return null;
    const rows = (Array.isArray(state?.battle_history) ? state.battle_history : [])
      .filter(row => row.winner === 1 && recordedStats(row.statistics) && Number(row.round) !== Number(round));
    if (recordedStats(stats)) rows.push({statistics: stats});
    const recent = rows.slice(-3);
    if (!recent.length) return null;
    if (recent.some(row => adviceTeamTotal(row.statistics, 0, "healing_done") > 0)) return null;
    return `近 ${recent.length} 场失利我方有效治疗为 0：队伍没有回复手段，考虑辅助型伙伴或吸血、回复装备。`;
  }
  function adviceBondTip() {
    const entries = Array.isArray(state?.bonds?.entries) ? state.bonds.entries
      : (Array.isArray(state?.synergies) ? state.synergies : []).map(s => ({name: s.zh || s.name,
          n: Number(s.n) || 0, tier: Number(s.tier) || 0, next: s.next == null ? null : Number(s.next),
          need: Number(s.need) || 0, thresholds: [], candidates: []}));
    const near = entries.filter(row => row.next != null && Number(row.need) > 0)
      .sort((a, b) => Number(a.need) - Number(b.need) || Number(b.n) - Number(a.n))[0];
    if (!near) return null;
    const bench = new Set((state?.bench || []).filter(Boolean).map(p => Number(p.sid)));
    const shop = new Set((state?.shop || []).filter(Boolean).map(p => Number(p.sid)));
    const catalog = state?.arena?.catalog || [];
    const nameOf = sid => catalog.find(p => Number(p.sid) === Number(sid))?.name || "";
    const sources = (near.candidates || []).map(Number)
      .filter(sid => bench.has(sid) || shop.has(sid)).slice(0, 2);
    const hint = sources.length
      ? `；${sources.map(sid => `${esc(nameOf(sid))}就在${bench.has(sid) ? "备战席" : "商店"}`).join("、")}`
      : "";
    const effect = (near.thresholds || []).find(t => Number(t.count) === Number(near.next))?.effect;
    return `「${esc(near.name)}」还差 ${Number(near.need)} ${bondRecruitUnit()}点亮 ${Number(near.next)} ${bondTierUnit()}${effect ? `（${esc(effect)}）` : ""}${hint}：下局见到优先拿下。`;
  }
  function adviceConsolidateTip(stats) {
    const active = (bondSparkRows(stats?.units) || []).find(row => row.tier > 0);
    if (!active) return null;
    return `「${esc(active.name)}」已点亮 ${Number(active.tier)} ${bondTierUnit()}（${esc(active.effect)}）：下局继续围绕它补强${active.next ? `，再补 ${Number(active.need)} ${familyBondMode() ? "个家族" : "位"}升 ${Number(active.next)} 档` : "，已封顶保持人口质量"}。`;
  }
  function adviceEconomyTip(won) {
    const streak = Number(state?.you?.streak) || 0;
    const gold = Number(state?.you?.gold) || 0;
    if (!won && streak <= -2) {
      const interest = gold >= 50 ? "利息已吃满" : `再攒 ${10 - gold % 10} 金利息再 +1`;
      return `已连败 ${-streak} 场，连败补贴每轮 +${adviceStreakBonus(streak)} 金；现有 ${gold} 金，${interest}：稳住经济，别急着刷新商店。`;
    }
    if (won && streak >= 2)
      return `已连胜 ${streak} 场，连胜奖励每轮 +${adviceStreakBonus(streak)} 金：保持人口与强度，把经济优势滚下去。`;
    return null;
  }
  function nextRoundAdvice({won = false, lost = false, defeat = null, stats = null, round = null} = {}) {
    return [
      ...adviceDefeatTips(defeat),
      adviceMvpTip(stats, won),
      adviceHealingTip(lost || !!defeat?.defeated_by, stats, round),
      won ? adviceConsolidateTip(stats) : null,
      adviceBondTip(),
      adviceEconomyTip(won),
    ].filter(Boolean).slice(0, 3);
  }
  function renderAdvice(scope, tips, won) {
    const container = $(`${scope}-advice`);
    if (!container) return;
    if (!tips.length) {
      container.hidden = true;
      container.innerHTML = "";
      return;
    }
    container.hidden = false;
    container.innerHTML = `<div class="bond-spark-heading"><h3>下局建议</h3><span>${won ? "巩固方向" : "短板归因"} · 由本局真实记录推导</span></div><ul class="advice-list">${tips.map(tip => `<li>${tip}</li>`).join("")}</ul>`;
  }
  function showCombinationSummary(meta, scope = "battle", teams = ["我方", "敌方"]) {
    const container = $(`${scope}-combinations`);
    if (!container) return;
    container.hidden = false;
    const guidance = ["battle", "history"].includes(scope) ? combinationGuidance() : "";
    container.innerHTML = `<h3>双方联动收益</h3><p class="combination-note">当场实际结算，按来源区分；阵容效果不能代替实战触发。</p>${teams.map((name, team) => `<details class="combination-team ${team ? "enemy" : "friendly"}"${team === 0 ? " open" : ""}><summary>${team === 0 ? "●" : "▲"} ${esc(name)}联动收益 <span>${(team === 0 ? meta?.combinations : meta?.enemy_combinations) ? "实际记录" : "未记录"}</span></summary>${combinationSide(team === 0 ? meta?.combinations : meta?.enemy_combinations, team === 0 ? meta?.fields : meta?.enemy_fields, name, team === 0 ? guidance : "")}</details>`).join("")}`;
  }
  function renderRoundLoot() {
    const rows = state.round_rewards || [];
    const latest = rows[rows.length - 1];
    $("round-loot").hidden = !latest;
    $h("round-loot").innerHTML = latest ? `<div class="loot-heading"><strong>第 ${latest.round} 轮战利品</strong><span>${latest.result === "win" ? "胜利 · 2 份" : latest.result === "loss" ? "失利 · 1 份" : "平局 · 1 份"}已入仓</span></div>${rewardCards(latest)}` : "";
  }
  function scoutPieces(pieces, label, owner) {
    const flat = (pieces || []).flat().filter(Boolean);
    const prefix = label === "备战席" ? "b" : "u";
    return `<h3>${label} · ${flat.length} 只</h3><div class="scout-unit-grid">${flat.map((p, index) => `<button type="button" class="scout-unit${p.shiny ? " shiny" : ""}" data-scout-unit="${prefix}${index}" data-scout-owner="${Number(owner.seat)}" aria-controls="scout-unit-detail" aria-label="查看${esc(p.name)}的完整情报"><img src="${spriteOf(p)}" alt=""><span class="scout-unit-main"><strong>${esc(p.name)} <span class="detail-star">${"★".repeat(starsOf(p))}${p.shiny ? " ✦" : ""}</span></strong><span class="scout-unit-role role-${roleOf(p)}">${roleNames[roleOf(p)]} · ${attackStyle(p)} ${Number(p.range) || "—"}格 · ${esc((p.types || []).join(" / "))}</span><span class="scout-unit-loadout">${p.item_name ? "◆ " + esc(p.item_name) : "未装备"}${p.trait ? " · ◎ " + esc(p.trait.name) : ""}</span><span class="scout-unit-skills">${esc(nativeOf(p).name)}${p.technique ? " / " + esc(p.technique.name) : ""}</span><small>完整效果 →</small></span></button>`).join("") || '<p class="empty-copy">暂无精灵。</p>'}</div>`;
  }
  const scoutName = (p) => p?.human ? "新叶训练家" : trainerName(p?.name) || "当轮对手";
  const scoutAlive = (p) => p.alive ?? p.hp > 0;
  function scoutSubject() {
    if (scoutSeat === -1) return {...state.opponent, seat: -1, current_opponent: true, board: (state.opponent?.rows || []).flat().filter(Boolean), bench: [], recent_reports: []};
    const subject = (state?.scouting || []).find(p => p.seat === scoutSeat);
    if (subject?.battle_snapshot?.rows) return {...subject, rows: subject.battle_snapshot.rows, board: subject.battle_snapshot.rows.flat().filter(Boolean)};
    return subject;
  }
  function scoutReport() {
    return (scoutSubject()?.recent_reports || [])[scoutReportIndex] || null;
  }
  function scoutBadges(p) {
    return `${p.human ? '<span class="scout-badge own">我方</span>' : ""}${p.current_opponent ? `<span class="scout-badge rival">${p.ghost_opponent ? "本轮幽灵镜像" : "本轮对手"}</span>` : ""}${p.hp != null && !scoutAlive(p) ? `<span class="scout-badge out">已淘汰${p.rank ? " · 第" + Number(p.rank) + "名" : ""}</span>` : ""}`;
  }
  function scoutSynergies(p, detailed = false) {
    const rows = p.bonds?.entries || p.synergies || [];
    const active = rows.filter(s => s.tier);
    if (!detailed) return active.map(s => `<span title="${esc(s.effect)}">${esc(s.name || s.zh)} ${Number(s.n)}</span>`).join("") || '<span class="inactive">暂无激活羁绊</span>';
    return `<section class="scout-effects" aria-label="羁绊完整效果"><h3>队伍羁绊 · 当前公开配置</h3><p class="scout-section-note">${esc(p.bonds?.note || "当前公开阵容的成员计数与已激活效果。")}</p>${rows.map(row => `<details class="scout-effect${row.tier ? " active" : ""}"><summary><span>${esc(row.name || row.zh)}</span><small>${row.tier ? "已激活 " + Number(row.tier) + " " + bondTierUnit() : "未激活"} · ${Number(row.n)}${row.next ? " / " + Number(row.next) : ""}</small></summary><p>${esc(row.effect || "尚未达到激活门槛。")}</p>${(row.thresholds || []).map(tier => `<p class="scout-effect-tier"><strong>${Number(tier.count)}${bondTierUnit()}</strong> ${esc(tier.effect)}</p>`).join("")}</details>`).join("") || '<p class="empty-copy">暂无羁绊记录。</p>'}</section>`;
  }
  function scoutBoard(p, mini = false) {
    if (!p.rows) return '<p class="empty-copy">当前数据未提供站位。</p>';
    const direction = `<span class="scout-front">${p.human ? "▲" : "▼"} 接敌方向 · 前排在${p.human ? "上" : "下"}方</span>`;
    return `<span class="scout-formation ${p.human ? "own" : "enemy"}${mini ? " miniature" : ""}">${p.human ? direction : ""}<span class="scout-board-rows">${p.rows.map((row, r) => `<span class="scout-board-row">${mini ? "" : `<span class="scout-row-label">${r === (p.human ? 0 : p.rows.length - 1) ? "前排" : r === (p.human ? p.rows.length - 1 : 0) ? "后排" : "中排"}</span>`}<span class="scout-board-cells">${row.map((unit, c) => {
      const info = unit ? `${unit.name} · ${starsOf(unit)}星 · ${roleNames[roleOf(unit)]} · ${attackStyle(unit)}${unit.item_name ? " · 装备" + unit.item_name : ""}${unit.technique ? " · 学习" + unit.technique.name : ""}` : "空位";
      const interactive = unit && !mini;
      const tag = interactive ? "button" : "span";
      return `<${tag} class="scout-cell${unit ? " occupied role-" + roleOf(unit) : ""}${unit?.shiny ? " shiny" : ""}" ${interactive ? `type="button" data-scout-unit="g${r},${c}" data-scout-owner="${Number(p.seat)}" aria-controls="scout-unit-detail"` : 'role="img"'} aria-label="第${r + 1}行第${c + 1}列：${esc(info)}${interactive ? "，查看完整情报" : ""}" title="${esc(info)}">${unit ? `<img src="${spriteOf(unit)}" alt=""><small>${"★".repeat(starsOf(unit))}${unit.shiny ? " ✦" : ""}</small>${unit.item_name ? `<i class="scout-equipped" title="已装备：${esc(unit.item_name)}">◆</i>` : ""}${unit.technique ? `<i class="scout-technique" title="已学习：${esc(unit.technique.name)}">◎</i>` : ""}` : ""}</${tag}>`;
    }).join("")}</span></span>`).join("")}</span>${!p.human ? direction : ""}</span>`;
  }
  function scoutOverview(seats) {
    const sorted = [...seats].sort((a, b) => Number(b.current_opponent || false) - Number(a.current_opponent || false) || Number(b.human) - Number(a.human) || Number(scoutAlive(b)) - Number(scoutAlive(a)) || b.hp - a.hp || a.seat - b.seat);
    return `<div class="scout-overview-heading"><strong>${seats.filter(p => !p.human).length} 位对手 · ${seats.filter(scoutAlive).length} 位仍在场</strong><span>点开阵容，查看完整效果与最近实战</span></div><div class="scout-overview">${sorted.map(p => {
      const units = p.board || [];
      const counts = Object.keys(roleNames).map(role => `${roleNames[role].replace("型", "")} ${units.filter(unit => roleOf(unit) === role).length}`).join(" · ");
      return `<button type="button" class="scout-card${p.human ? " own" : ""}${p.current_opponent ? " current" : ""}${!scoutAlive(p) ? " eliminated" : ""}" data-scout="${Number(p.seat)}" aria-label="侦察${esc(scoutName(p))}阵容"><span class="scout-card-heading"><strong>${esc(scoutName(p))}</strong><span>${Number(p.hp)} <small>HP</small></span></span><span class="scout-badges">${scoutBadges(p)}</span><span class="scout-card-stats">Lv.${Number(p.level)} · 上场 ${units.length} 只 · 备战 ${(p.bench || []).length} 只</span>${scoutBoard(p, true)}<span class="scout-lineup">${units.map(unit => `<span>${esc(unit.name)} <small>${"★".repeat(starsOf(unit))}</small></span>`).join("") || "暂无上场精灵"}</span><span class="scout-role-counts">${counts}</span><span class="scout-synergies">${scoutSynergies(p)}</span><span class="scout-card-more">详细侦察 <span>→</span></span></button>`;
    }).join("")}</div><p class="scout-tip">八位训练家共享卡池。阵容是当前配置，最近实战来自已经结算的回合。</p>`;
  }
  function selectedScoutPiece() {
    if (!scoutUnit) return null;
    const owner = scoutUnit.source === "opponent" ? state?.opponent : scoutSubject();
    if (!owner) return null;
    const match = /^g([0-2]),([0-5])$/.exec(scoutUnit.loc);
    if (match) return owner.rows?.[Number(match[1])]?.[Number(match[2])] || null;
    const list = scoutUnit.loc[0] === "b" ? owner.bench : owner.board;
    return (list || []).flat().filter(Boolean)[Number(scoutUnit.loc.slice(1))] || null;
  }
  function scoutUnitDetail() {
    const p = selectedScoutPiece();
    if (!p) return '<p class="scout-inspect-hint">点选站位格或下方精灵，查看特性、技能与装备的完整效果。</p>';
    const stats = p.stat_scope === "deployment_base" ? p.stats : null;
    // arena_v4 (docs/83 §2.3): four axes plus the two reference values.
    const v4 = stats?.basic_dps != null;
    const facts = v4
      ? [["max_hp", "生命"], ["atk", "攻击"], ["defense", "防御"], ["attack_interval", "攻击间隔"], ["basic_dps", "普攻秒伤"], ["effective_hp", "有效生命"]]
      : [["max_hp", "生命"], ["atk", "物攻"], ["sp_atk", "特攻"], ["defense", "物防"], ["sp_defense", "特防"], ["speed", "速度"]];
    const factValue = (key, value) => key === "attack_interval" ? `${Number(value).toFixed(2)} 秒` : key === "basic_dps" ? Number(value).toFixed(1) : statNumber(value);
    const v4Note = v4 ? `防御不随星级成长，升星主要体现在生命与攻击。${stats.damage_taken < 1 ? `本定位受到伤害 −${Math.round((1 - stats.damage_taken) * 100)}%（已计入有效生命）。` : ""}普攻秒伤、有效生命以防御 ${Number(stats.reference_defense)} 的目标（卡池平均）为准，不含技能、装备、属性克制与羁绊。` : "";
    const pool = (state?.arena?.catalog || []).find(entry => entry.sid === p.sid && entry.pool_remaining != null);
    const poolLine = pool
      ? `<p class="scout-pool-stock">共享池 · 全桌已拿 ${Number(pool.pool_total) - Number(pool.pool_remaining)} / 上限 ${Number(pool.pool_total)}（含各席位持仓与商店占位）</p>`
      : "";
    return `<section id="scout-unit-detail" class="scout-unit-detail ${scoutSubject()?.human ? "own" : "enemy"}" aria-labelledby="scout-unit-title" tabindex="-1"><div class="scout-detail-heading"><img src="${spriteOf(p)}" alt=""><div><span class="scout-readonly">${scoutSubject()?.human ? "我方公开情报" : "敌方情报"} · 只读</span><h3 id="scout-unit-title">${esc(p.name)} <span class="detail-star">${"★".repeat(starsOf(p))}${p.shiny ? " ✦ 闪光" : ""}</span></h3><p class="role-${roleOf(p)}">${roleNames[roleOf(p)]} · ${attackStyle(p)} · 射程 ${Number(p.range) || "—"} 格</p><p>${esc((p.types || []).join(" / "))}</p></div></div><p>${esc(p.role_description || "")}</p>${stats ? `<dl class="scout-base-stats">${facts.map(([key, name]) => `<div><dt>${name}</dt><dd>${factValue(key, stats[key])}</dd></div>`).join("")}</dl><p class="scout-section-note">部署基础值 · 已计星级与角色；装备、羁绊、海克斯与战中增益另计，生命不是战中剩余值。${v4Note}</p>` : ""}${poolLine}${skillSlots(p, {readonly: true})}<section class="skill-slot scout-item-slot" aria-label="装备完整效果"><div class="skill-slot-heading"><span>携带装备</span><small>当前配置</small></div><strong>${p.item ? esc(p.item_name || p.item) : "未装备"}</strong><p>${p.item ? esc(p.item_effect || "这份快照未记录装备效果。") : "该精灵没有携带装备。"}</p></section></section>`;
  }
  function scoutAugments(p) {
    return `<section class="scout-effects" aria-label="海克斯完整效果"><h3>海克斯强化 · 当前公开配置</h3>${(p.research?.tracks || []).filter(r=>r.stacks).map(r=>`<p class="scout-effect"><strong>${esc(r.name)} · ${r.stacks} 层</strong> ${esc(r.reward)}</p>`).join("")}${(p.augments || []).map(a => `<details class="scout-effect"><summary><span>${esc(a.name || a)}</span><small>展开效果</small></summary>${a.current ? `<p class="augment-current">${esc(a.current)}</p>` : ""}<p>${esc(a.description || "这份快照未记录强化说明。")}</p></details>`).join("") || '<p class="empty-copy">尚未选择海克斯。</p>'}</section>`;
  }
  function scoutRecentReports(p) {
    const rows = p.recent_reports || [];
    if (!rows.length) return `<section class="scout-recent-reports"><h3>最近实战</h3><p class="scout-section-note">${p.reports_recorded_from ? `从第 ${Number(p.reports_recorded_from)} 轮开始记录，目前还没有已结算实战。` : "旧回合尚未记录该训练家的实战，从后续结算开始显示。"}</p></section>`;
    return `<section class="scout-recent-reports"><div class="scout-position-heading"><h3>最近实战</h3><span>最多 3 场 · 已结算</span></div><p class="scout-section-note">历史数据属于当场配置，用来核对实际输出、治疗、承伤和联动。</p><div class="scout-report-list">${rows.map((row, index) => { const verdict = reportVerdict(row.winner); return `<button type="button" data-scout-report="${index}" aria-pressed="${index === scoutReportIndex}" class="scout-report-entry ${verdict.kind}"><strong>第 ${Number(row.round)} 轮 · ${verdict.label}${row.source === "uncontested" ? " · 空场结算" : ""}</strong><span>${esc(trainerName(row.opp_name) || (row.pve ? "野生遭遇" : "当场对手"))}${row.ghost ? " · 镜像" : ""} · ${battleDuration(row.duration)}</span><small>${recordedStats(row.statistics) ? "查看实战统计 →" : "统计未记录 →"}</small></button>`; }).join("")}</div>${scoutReport() ? '<section id="scout-statistics" class="combat-statistics" aria-label="所侦察训练家的当场统计"></section><div id="scout-combinations" class="battle-combinations"></div>' : ""}</section>`;
  }
  function clearScoutLayout() {
    document.querySelector(".game-layout").classList.remove("scouting-open");
    $("scout-dialog").classList.remove("docked");
    $("scout-dialog").removeAttribute("aria-modal");
  }
  function closeScout() {
    const narrow = $("scout-dialog").classList.contains("docked") && window.matchMedia("(max-width: 1199px)").matches;
    if ($("scout-dialog").open) $("scout-dialog").close();
    clearScoutLayout();
    if (state) syncSelection();
    if (narrow) document.querySelector(".center-column").scrollIntoView({block: "start", behavior: "instant"});
  }
  function resetScout() {
    resumeAfterScout = false;
    scoutReturnFocus = null;
    closeScout();
    scoutUnit = null;
    scoutReportIndex = null;
    scoutSeat = null;
    $("scout-resume").hidden = true;
  }
  function openScout(seat = null, {unit = null, returnFocus = null, retain = false} = {}) {
    if (!state) return;
    if (!retain && seat !== scoutSeat) { scoutUnit = null; scoutReportIndex = null; }
    scoutSeat = seat;
    if (unit) scoutUnit = unit;
    const panel = $("scout-dialog");
    if (!panel.open) {
      scoutReturnFocus = returnFocus || document.activeElement;
      resumeAfterScout = $("battle-dialog").open && playback.intentPlaying;
      if (resumeAfterScout) stopPlayback();
      const modal = Boolean($("battle-dialog").open || $("history-report-dialog").open || $("result-dialog").open);
      panel.classList.toggle("docked", !modal);
      document.querySelector(".game-layout").classList.toggle("scouting-open", !modal);
      panel.setAttribute("aria-modal", String(modal));
      renderScout();
      if (modal) panel.showModal();
      else if (typeof panel.show === "function") panel.show();
      else panel.setAttribute("open", "");
      $("scout-close").focus();
      if (!modal && window.matchMedia("(max-width: 1199px)").matches) panel.scrollIntoView({block: "start", behavior: "instant"});
    } else renderScout();
    $("scout-resume").hidden = false;
    if (unit) {
      const detail = $("scout-unit-detail");
      detail?.focus({preventScroll: true});
      if (detail && panel.classList.contains("docked") && !window.matchMedia("(max-width: 1199px)").matches) panel.scrollTop = Math.max(0, detail.offsetTop - 92);
      else if (detail && panel.classList.contains("docked") && revealScoutDetail(panel, detail)) { /* narrow sheet scrolled */ }
      else detail?.scrollIntoView({block: panel.classList.contains("docked") ? "start" : "nearest", behavior: "instant"});
    }
    else panel.scrollTop = 0;
  }
  // Narrow screens (phone / tablet sheet): the docked panel is its own scroller with sticky
  // tools on top. Bring the tapped unit's detail right under the tools (docs/85 P1-M2).
  function revealScoutDetail(panel, detail) {
    const style = getComputedStyle(panel);
    if (!/(auto|scroll)/.test(style.overflowY) || panel.scrollHeight <= panel.clientHeight + 1) return false;
    const top = () => panel.getBoundingClientRect().top + panel.clientTop;
    panel.scrollTop = Math.max(0, panel.scrollTop + detail.getBoundingClientRect().top - top());
    // Scrolled that far the tools are stuck; their bottom edge is what covers the detail.
    const tools = panel.querySelector(".scout-workspace-tools");
    const cover = tools && getComputedStyle(tools).position === "sticky" ? tools.getBoundingClientRect().bottom : top();
    panel.scrollTop = Math.max(0, panel.scrollTop - (cover + 8 - detail.getBoundingClientRect().top));
    return true;
  }
  function openEnemyPiece(loc, returnFocus) {
    if (!state?.opponent) return;
    const owner = (state.scouting || []).find(p => p.current_opponent);
    openScout(owner?.seat ?? -1, {unit: {source: "opponent", loc}, returnFocus});
    syncSelection();
  }
  function renderScout() {
    const seats = state.scouting || [];
    const p = scoutSubject();
    $("scout-title").textContent = scoutSeat == null ? "全场阵容" : `${scoutName(p)} · 侦察`;
    $("scout-timing").textContent = `第 ${state.round} 轮 · ${state.phase === "prep" ? "当前公开配置。准备期可边侦察边调整我方阵容。" : state.phase === "over" ? "最终公开阵容。" : "当前公开配置；回放期间无法调整部署。"} 实际触发效果请查看最近实战。`;
    $("scout-workspace-note").textContent = $("battle-dialog").open ? "关闭侦察后返回战斗回放" : "宽屏并排布阵 · 窄屏可返回我方阵容";
    $h("scout-tabs").innerHTML = `<button type="button" data-scout-overview aria-pressed="${scoutSeat == null}">全场概览</button>` + seats.map(p => `<button type="button" data-scout="${Number(p.seat)}" aria-pressed="${p.seat === scoutSeat}">${p.human ? "我方" : esc(trainerName(p.name))}${p.current_opponent ? " · 本轮" : ""}</button>`).join("");
    $h("scout-content").innerHTML = scoutSeat == null && seats.length ? scoutOverview(seats) : p ? `<div class="scout-heading${p.human ? " own" : ""}"><h3>${esc(scoutName(p))} <span class="scout-badges">${scoutBadges(p)}</span></h3><p>${p.hp != null ? Number(p.hp) + " HP · " : ""}${p.level != null ? "Lv." + Number(p.level) + " · " : ""}${p.gold != null ? Number(p.gold) + " 金币 · " : ""}上场 ${(p.board || []).length} 只</p></div><div class="scout-position-heading"><h3>${p.battle_snapshot ? "本轮已锁定站位" : "当前实际站位"}</h3><span>点选精灵查看完整效果</span></div>${p.battle_snapshot ? `<p class="scout-section-note">第 ${Number(p.battle_snapshot.round)} 轮对手快照 · 上场装备、技能与特性按开战时记录；备战席为当前公开信息。</p>` : ""}${scoutBoard(p)}${scoutUnitDetail()}${scoutPieces(p.board, "上场精灵", p)}${scoutPieces(p.bench, "备战席", p)}${scoutSynergies(p, true)}${scoutAugments(p)}${scoutRecentReports(p)}` : '<p class="empty-copy">当前存档未提供侦察信息。新的竞技规则支持全部训练家侦察。</p>';
    const report = scoutReport();
    if (report) { const teams = [scoutName(p), trainerName(report.opp_name) || "当场对手"]; renderCombatStats("scout", report.statistics, report.combatants, report.loadout_highlights); showCombinationSummary(report, "scout", teams); }
    document.querySelectorAll("[data-scout-unit]").forEach(button => button.setAttribute("aria-pressed", String(button.dataset.scoutUnit === scoutUnit?.loc)));
  }
  function renderCatalog() {
    const catalog = state.arena?.catalog || [];
    $("catalog-description").textContent =
      `${catalog.length} 种竞技精灵：${Object.keys(roleNames).map(role => roleNames[role] + " " + catalog.filter(p => roleOf(p) === role).length + " 种").join("、")}。${state.arena.pool_version?.startsWith("families_") ? "家族卡池：商店仅出售初始形态，累计1/3/9张培养；分支在进化时主动选择。打开顶部战术图鉴可比较强度。" : "八位训练家共享卡池，同种同星三合一；三星需要九张并使用闪光配色。"}`;
    $h("catalog-grid").innerHTML = catalog
      .filter((p) => roleFilter === "all" || roleOf(p) === roleFilter)
      .map(
        (p) =>
          `<article class="catalog-card"><img src="${spriteOf(p)}" alt="${esc(p.name)}"><div><h3>${esc(p.name)} <small>${Number(p.cost || p.tier)} 费</small></h3><p class="role-${roleOf(p)}">${roleNames[roleOf(p)]} · ${attackStyle(p)} · ${esc(p.types.join(" / "))}</p><p>${esc(p.role_description || "")}</p>${skillSlots(p, {learned: false})}<p class="catalog-learning-note">另有独立学习位，学习不会覆盖原生技能。</p><small>共享池剩余 ${Number(p.pool_remaining)} / ${Number(p.pool_total)} 张</small></div></article>`,
      )
      .join("");
    document
      .querySelectorAll("[data-role-filter]")
      .forEach((b) =>
        b.setAttribute(
          "aria-pressed",
          String(b.dataset.roleFilter === roleFilter),
        ),
      );
  }
  function renderStandings() {
    const portraits = [25, 4, 7, 39, 133, 52, 54, 1];
    $h("standings").innerHTML = state.standings
      .map((p, i) => ({ ...p, seat: p.seat ?? i, portrait: portraits[i] }))
      .sort((a, b) => b.hp - a.hp || (a.rank ?? 0) - (b.rank ?? 0))
      .map(
        (p, i) =>
          `<button class="trainer-row${p.is_you ? " you" : ""}${!p.alive ? " eliminated" : ""}" data-scout="${p.seat}" aria-label="侦察${p.is_you ? "我方" : esc(trainerName(p.name))}阵容"><span class="trainer-rank">${p.rank || i + 1}</span><span class="trainer-avatar"><img src="${spriteUrl(p.portrait)}" alt=""></span><span class="trainer-info"><span class="trainer-name">${p.is_you ? "新叶训练家" : esc(trainerName(p.name))}</span><small>${p.is_you ? "就是你" : "Lv." + p.level}${!p.alive ? " · 已淘汰" : ""} · 侦察 ↗</small><span class="mini-health"><i style="width:${Math.max(0, Math.min(100, p.hp))}%"></i></span></span><span class="trainer-hp">${p.hp}<span class="mini-heart">♡</span></span></button>`,
      )
      .join("");
  }
  async function chooseCell(loc) {
    if (!canPrep()) return;
    const p = pieceAt(loc);
    if (equipItem) {
      if (p) await api("equip", { item: equipItem, loc });
      else toast("请选择一只精灵来装备。");
      return;
    }
    if (selected && selected !== loc) {
      await api("move", { from: selected, to: loc });
      return;
    }
    const now = Date.now();
    if (p && lastCellTap.loc === loc && now - lastCellTap.at < DOUBLE_TAP_MS) {
      lastCellTap = {loc: null, at: 0};
      selected = null;
      await quickPlace(loc, p);
      return;
    }
    lastCellTap = {loc, at: now};
    selected = selected === loc ? null : p ? loc : null;
    shopSelected = null;
    renderSelection();
  }
  // Selection rule (docs/70), the same for units and shop cards:
  //  - click selects; clicking the same thing again after DOUBLE_TAP_MS deselects;
  //  - two clicks on the same thing within DOUBLE_TAP_MS are a double-click and act
  //    (unit: bench → best free board cell, board → bench; shop card: recruit),
  //    whether or not it was selected before;
  //  - Esc, the × in the action bar or 取消选择 clear any selection.
  // We time the clicks ourselves: re-rendered tiles break the native dblclick and
  // the OS double-click interval (up to 500 ms) would swallow deliberate re-clicks.
  const DOUBLE_TAP_MS = 300;
  let lastCellTap = {loc: null, at: 0};
  let lastShopTap = {i: null, at: 0};
  async function buyAndPlace(i) {
    if (!canPrep()) return null;
    const before = new Set(ownedSnapshot(state).map((p) => p.uid));
    const result = await api("buy", { i });
    if (!result?.ok) return result;
    const index = state.bench.findIndex((p) => p && !before.has(p.uid));
    if (index >= 0 && state.you.on_board < state.you.pop) await quickPlace(`b${index}`, state.bench[index]);
    return result;
  }
  function bestBoardCell(p) {
    const rows = roleOf(p) === "defense" ? [0, 1, 2] : p.ranged || roleOf(p) === "support" ? [2, 1, 0] : [1, 0, 2];
    for (const r of rows) for (const c of [2, 3, 1, 4, 0, 5]) if (!state.board[r]?.[c]) return `g${r},${c}`;
    return null;
  }
  async function quickPlace(loc, p) {
    if (loc[0] === "b") {
      if (state.you.on_board >= state.you.pop) {
        toast(`上场人口已满（${state.you.pop}）：先升级或撤下一只`, true);
        window.PlayFeedback?.shakeLoc?.(loc);
        return;
      }
      const to = bestBoardCell(p);
      if (to) await api("move", { from: loc, to });
    } else {
      const free = Array.from({length: state.you.bench_cap || 8}, (_, i) => i).find((i) => !state.bench[i]);
      if (free == null) toast("备战席已满", true);
      else await api("move", { from: loc, to: `b${state.bench.filter(Boolean).length}` });
    }
  }
  async function autoDeploy() {
    if (!canPrep()) return;
    deploying = true;
    selected = null;
    shopSelected = null;
    render();
    try {
      while (
        state.bench.length &&
        state.you.on_board < state.you.pop &&
        playable()
      ) {
        const p = state.bench[0],
          rows = roleOf(p) === 'support' ? [2, 1, 0] : roleOf(p) === 'attack' && p.ranged ? [1, 2, 0] : [0, 1, 2];
        let target = null;
        for (const r of rows)
          for (const c of [2, 3, 1, 4, 0, 5])
            if (!state.board[r][c] && !target) target = `g${r},${c}`;
        if (!target) break;
        const result = await api("move", { from: "b0", to: target }, true);
        if (!result?.ok) return;
      }
      toast("伙伴已经就位。调整阵容后，就可以开始战斗。");
    } finally {
      deploying = false;
      render();
    }
  }
  function requestRestart() {
    if (busy || deploying) return;
    if (state) $("new-dialog").showModal();
    else newGame();
  }
  async function newGame() {
    if (busy || deploying) return;
    closeBattle();
    $("result-dialog").close();
    systemTab = "augments";
    roleFilter = "all";
    resetScout();
    const picked = document.querySelector('input[name="new-edition"]:checked')?.value;
    const edition = ["v1", "v2", "v3", "v4"].includes(picked) ? picked : "v4";
    const result = await api("new", { mode: "arena", edition });
    if (result?.ok) {
      $("new-dialog").close();
      toast("新的冒险开始了。先从商店招募一位伙伴吧。");
    }
  }
  async function resume() {
    const slot = sid || savedSlot();
    if (!slot) {
      toast("还没有可继续的存档。点击「重开一局」开始。", true);
      return;
    }
    closeBattle();
    const result = await api("resume", { sid: slot });
    if (result?.ok) {
      toast("欢迎回来，冒险还在继续。");
      if (state.phase === "over") showResults();
    }
  }
  async function fight() {
    if (busy || deploying || !state || needsResume) return;
    if (state.phase === "over") return showResults();
    if (state.phase === "battle") return openBattle();
    if (!state.you.alive) {
      const result = await api("next", {renderer: rendererPreference()});
      if (result?.ok) state.phase === "over" ? showResults() : openBattle();
      return;
    }
    if (state.augments?.pending?.length) {
      setSystemTab("augments");
      if (!window.PlayInteractions?.openAugments?.()) revealPanel("boost", ".preparation-section");
      toast("先选择本轮海克斯强化，再开始战斗。");
      return;
    }
    if (!state.you.on_board) {
      toast(
        state.bench.length
          ? "先把备战席的伙伴放到棋盘，或点击「一键上场」。"
          : "先从商店招募一位伙伴，再放到棋盘上。",
        true,
      );
      return;
    }
    const result = await api("end_prep", {renderer: rendererPreference()});
    if (result?.ok) openBattle();
  }
  function showResults() {
    const result = state.player_result,
      rows =
        state.over?.ranking ||
        state.standings.filter((p) => p.rank).sort((a, b) => a.rank - b.rank);
    $("result-title").textContent =
      result?.rank === 1
        ? "森林的冠军，就是你。"
        : `冒险完成 · 第 ${result?.rank || "—"} 名`;
    $("result-description").textContent =
      `走过 ${result?.round || state.round} 轮冒险，${state.you.combines} 次升星。每一次相遇，都是新的可能。`;
    const defeat = result?.defeat,
      defeatedBy = defeat?.defeated_by,
      topThreat = defeat?.top_threat;
    $("result-defeat").innerHTML = [
      defeatedBy
        ? `<p class="defeat-line">败于 ${esc(trainerName(defeatedBy.name))}${defeatedBy.synergy ? `（${esc(defeatedBy.synergy)}）` : ""} R${Number(defeatedBy.round)} -${Number(defeatedBy.damage)}</p>`
        : "",
      topThreat
        ? `<p class="defeat-line">最大威胁 ${esc(trainerName(topThreat.name))} 累计-${Number(topThreat.damage)}</p>`
        : "",
      ...(Array.isArray(result?.new_challenges) && result.new_challenges.length
        ? [`<p class="defeat-line growth-result-line">本次新完成挑战：${esc(result.new_challenges.join("、"))}</p>`]
        : []),
    ].join("");
    const lastRecorded = (Array.isArray(state.battle_history) ? state.battle_history : [])
      .findLast(row => recordedStats(row.statistics));
    const champion = result?.rank === 1;
    renderAdvice("result",
      nextRoundAdvice({won: champion, lost: !champion && !state.you.alive,
        defeat: result?.defeat, stats: lastRecorded?.statistics, round: lastRecorded?.round}),
      champion);
    $("result-ranking").innerHTML =
      rows
        .map(
          (p) =>
            `<div class="result-ranking-row${p.is_you ? " you" : ""}"><span>${p.rank}. ${p.is_you ? "新叶训练家（你）" : esc(trainerName(p.name))}</span><span>${p.hp} HP</span></div>`,
        )
        .join("") +
      (!state.over
        ? '<p class="empty-copy">其余训练家仍在对战，继续观战可查看完整排名。</p><button id="finish-spectating" class="secondary-button">快进到最终排名</button>'
        : "");
    if (!$("result-dialog").open) $("result-dialog").showModal();
  }

  // A replay keeps a small moving window of decoded images. A long battle can
  // have hundreds of frames; retaining them all would consume gigabytes.
  const replayClock = (seconds, tenths = false) => {
    const safe = Math.max(0, Number(seconds) || 0);
    const minutes = Math.floor(safe / 60);
    const remainder = tenths ? (safe % 60).toFixed(1).padStart(4, "0") : String(Math.floor(safe % 60)).padStart(2, "0");
    return `${String(minutes).padStart(2, "0")}:${remainder}`;
  };
  function setBattleTab(tab, touched = true) {
    if (!["events", "statistics", "rewards"].includes(tab)) return;
    playback.reportTab = tab;
    if (touched) playback.reportTabTouched = true;
    for (const button of document.querySelectorAll("[data-battle-tab]")) {
      const active = button.dataset.battleTab === tab;
      button.setAttribute("aria-selected", String(active));
      button.setAttribute("tabindex", active ? "0" : "-1");
      $(`battle-${button.dataset.battleTab}-panel`).hidden = !active;
    }
  }
  function updatePlaybackState() {
    const p = playback;
    $("battle-pause").textContent = p.intentPlaying ? "暂停" : "播放";
    $("battle-pause").setAttribute("aria-label", p.intentPlaying ? "暂停战斗回放" : "播放战斗回放");
    $("battle-playback-state").textContent = p.verdictShown ? "回合结束"
      : p.buffering && p.intentPlaying ? "载入画面"
      : p.playing ? "回放中" : p.complete ? "已暂停" : "准备开战";
  }
  function stopPlayback() {
    if (playback.script && playback.timer != null && typeof cancelAnimationFrame === "function") cancelAnimationFrame(playback.timer);
    else clearInterval(playback.timer);
    playback.timer = null;
    playback.playing = false;
    playback.intentPlaying = false;
    updatePlaybackState();
  }
  function closeBattle() {
    playback.token++;
    stopPlayback();
    if (playback.healTimer) {
      clearTimeout(playback.healTimer);
      playback.healTimer = null;
    }
    if (playback.renderStatusTimer) {
      clearTimeout(playback.renderStatusTimer);
      playback.renderStatusTimer = null;
    }
    playback.renderStatusAbort?.abort(new Error("回放已关闭"));
    playback.renderStatusPending = false;
    for (const request of playback.pending.values()) request.cancel();
    playback.pending.clear();
    for (const timer of playback.backoffTimers.values()) clearTimeout(timer);
    playback.backoffTimers.clear();
    playback.backoff?.clear();
    playback.frames = [];
    playback.cached.clear();
    playback.renderer?.destroy?.();
    playback.renderer = null;
    playback.script = false;
    if ($("battle-dialog").open) $("battle-dialog").close();
  }
  function pendingBattleReport() {
    $("battle-statistics").innerHTML = '<div class="battle-report-pending"><span class="report-pending-symbol" aria-hidden="true">◷</span><strong>等伙伴们完成这一战</strong><p>回放结束后，查看双方输出、治疗、承伤与护盾吸收。</p></div>';
    $("battle-rewards-pending").hidden = false;
    $("battle-rewards").hidden = true;
    $("battle-combinations").hidden = true;
    $("battle-rewards").innerHTML = "";
    $("battle-combinations").innerHTML = "";
    $("battle-bonds").hidden = true;
    $("battle-bonds").innerHTML = "";
    $("battle-advice").hidden = true;
    $("battle-advice").innerHTML = "";
  }
  function hideBattleDisclosure() {
    const p = playback;
    $("battle-verdict").hidden = true;
    $("battle-result").textContent = "回放结束后显示战果";
    $("battle-result").className = "battle-result";
    $("battle-next").disabled = true;
    if (p.verdictShown) pendingBattleReport();
    p.verdictShown = false;
  }
  function showVerdict() {
    if (playback.verdictShown) return;
    stopPlayback();
    playback.verdictShown = true;
    const meta = playback.meta;
    const kind = meta?.winner === 0 ? "win" : meta?.winner === 1 ? "loss" : "draw";
    window.PlayMusic?.jingle(kind === "win" ? "victory" : kind === "loss" ? "defeat" : null);
    const overlay = $("battle-verdict");
    overlay.className = `battle-verdict ${kind}`;
    overlay.querySelector(".verdict-symbol").textContent = kind === "win" ? "✦" : kind === "loss" ? "◇" : "＝";
    overlay.querySelector("strong").textContent = kind === "win" ? "回合胜利" : kind === "loss" ? "回合失利" : "势均力敌";
    overlay.querySelector("p").textContent = String(meta?.headline || "本轮战果已保存").replace(/<[^>]*>/g, "");
    overlay.hidden = false;
    $("battle-result").textContent = meta?.headline || "本轮战果已保存";
    $("battle-result").className = `battle-result ${kind}`;
    $("battle-rewards-pending").hidden = true;
    const row = (state.round_rewards || []).find((r) => r.round === (meta?.round || state.round));
    $("battle-rewards").hidden = !row;
    $("battle-rewards").innerHTML = row ? `<h3>回合奖励 · 已入仓</h3><p>${row.result === "win" ? "胜利获得 2 份" : "失败或平局获得 1 份"}，下轮可装备或学习。</p>${rewardCards(row)}` : '<p class="combination-note">这轮未记录额外奖励。</p>';
    renderCombatStats("battle", meta?.statistics, meta?.combatants, meta?.loadout_highlights);
    renderBondSpark("battle", meta?.statistics?.units);
    renderAdvice("battle",
      nextRoundAdvice({won: meta?.winner === 0, lost: meta?.winner === 1,
        stats: meta?.statistics, round: meta?.round || state.round}),
      meta?.winner === 0);
    showCombinationSummary(meta);
    window.PlayDepth?.renderLedger(meta);
    $("battle-next").disabled = busy || needsResume;
    if (!playback.reportTabTouched) setBattleTab("statistics", false);
    updatePlaybackState();
    if (sound) tone(kind === "win");
  }
  function updateTeamTelemetry() {
    const p = playback;
    const frame = p.script ? p.renderer.teamTotals(p.time) : p.meta?.team_frames?.[p.current];
    const combatants = p.meta?.combatants || [];
    for (const [team, side] of [[0, "friendly"], [1, "enemy"]]) {
      const initial = combatants.filter((unit) => Number(unit.team) === team);
      const alive = statValue(frame?.alive?.[team]);
      const health = statValue(frame?.hp?.[team]);
      const maxHp = initial.reduce((sum, unit) => sum + (statValue(unit.max_hp) || 0), 0);
      $(`battle-${side}-alive`).textContent = alive == null ? "— / —" : `${alive} / ${initial.length}`;
      const bar = $(`battle-${side}-hp-bar`);
      bar.style.width = maxHp > 0 && health != null ? `${Math.max(0, Math.min(100, health / maxHp * 100))}%` : "0%";
      bar.parentElement.title = health == null ? "这份回放未记录队伍生命" : `剩余总生命 ${statNumber(health)} / ${statNumber(maxHp)}`;
    }
    $("battle-clock").textContent = replayClock(p.script ? p.time : p.current * p.dt, true);
  }
  function updateBattleTimeline() {
    const p = playback;
    const total = Math.max(0, p.n - 1);
    const seek = $("battle-seek");
    seek.value = String(p.requested ?? p.current);
    seek.setAttribute("aria-valuetext", `${(p.current * p.dt).toFixed(1)} 秒，共 ${(total * p.dt).toFixed(1)} 秒`);
    seek.style.setProperty("--progress", `${total ? p.current / total * 100 : 0}%`);
    let buffered = p.script ? Math.max(0, p.n - 1) : p.current;
    while (!p.script && buffered + 1 < p.n && p.frames[buffered + 1]?.naturalWidth) buffered++;
    seek.style.setProperty("--buffer", `${total ? buffered / total * 100 : 0}%`);
    $("battle-current-time").textContent = replayClock(p.current * p.dt);
    $("battle-total-time").textContent = replayClock(total * p.dt);
    $("battle-status").textContent = `${(p.current * p.dt).toFixed(1)} / ${(total * p.dt).toFixed(1)} 秒 · ${p.speed}×`;
    $("battle-status").dataset.loadedFrames = String(p.loaded.size);
    $("battle-status").dataset.cachedFrames = String(p.cached.size);
    $("battle-status").dataset.bufferedFrames = String(buffered - p.current);
  }
  function updateBattleEvents() {
    const p = playback;
    const now = p.script ? p.time : p.current * p.dt;
    const occurred = ((p.script ? p.scriptLog : p.meta?.events) || []).map((event, index) => ({event, index}))
      .filter(({event}) => Number(event.t) <= now + 0.000001);
    const last = occurred.length ? occurred[occurred.length - 1].index : -1;
    if (last === p.lastEvent) return;
    p.lastEvent = last;
    const box = $("battle-events");
    box.innerHTML = occurred.map(({event, index}, position) => `<div class="event ${position === occurred.length - 1 ? "now" : "past"}" id="play-event-${index}"><time>${Number(event.t).toFixed(1)}s</time><span>${esc(String(event.text).replace(/<[^>]*>/g, ""))}</span></div>`).join("") || '<p class="battle-events-empty">技能、命中与联动会随战斗逐条出现。</p>';
    box.scrollTop = box.scrollHeight;
    $("battle-current-event").textContent = occurred.length ? String(occurred[occurred.length - 1].event.text).replace(/<[^>]*>/g, "") : "双方伙伴，即将登场。";
  }
  function showFrame(index) {
    const p = playback;
    if (p.script) {
      showScriptTime(Math.max(0, Math.min(p.n - 1, Number(index) || 0)) * p.dt);
      return true;
    }
    const next = Math.max(0, Math.min(p.n - 1, Number(index) || 0));
    const image = p.frames[next];
    if (!image?.naturalWidth) return false;
    p.current = next;
    if (p.requested === next) p.requested = null;
    p.complete = true;
    p.buffering = false;
    p.retryIndex = null;
    if (next < p.n - 1 && p.verdictShown) hideBattleDisclosure();
    const canvas = $("battle-canvas");
    if (canvas.width !== image.naturalWidth || canvas.height !== image.naturalHeight) {
      canvas.width = image.naturalWidth;
      canvas.height = image.naturalHeight;
    }
    const context = canvas.getContext("2d");
    context.clearRect(0, 0, canvas.width, canvas.height);
    context.imageSmoothingEnabled = String(p.meta?.presentation || "").startsWith("web-arena-");
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    $("battle-loading").hidden = true;
    document.querySelector(".battle-screen").setAttribute("aria-busy", "false");
    updateTeamTelemetry();
    updateBattleTimeline();
    updateBattleEvents();
    updatePlaybackState();
    if (p.n > 0 && next >= p.n - 1) showVerdict();
    return true;
  }
  function setBattleLoading(message, retry = false) {
    playback.buffering = true;
    $("battle-loading").hidden = false;
    $("battle-loading-copy").textContent = message;
    $("battle-loading").className = `battle-loading${retry ? " load-error" : ""}`;
    $("battle-retry").hidden = !retry;
    document.querySelector(".battle-screen").setAttribute("aria-busy", String(!retry));
    updatePlaybackState();
  }
  function hideRenderProgress() {
    const progress = $("battle-render-progress");
    progress.hidden = true;
    progress.value = 0;
    progress.removeAttribute("aria-valuetext");
  }
  function updateRenderProgress(status) {
    const progress = $("battle-render-progress");
    const frames = finiteStatusNumber(status?.frames);
    const total = finiteStatusNumber(status?.total);
    if (!total) {
      progress.hidden = true;
      return;
    }
    progress.max = String(total);
    progress.value = String(Math.min(total, frames ?? 0));
    progress.setAttribute("aria-valuetext", `已渲染 ${frames ?? 0} / ${total} 帧`);
    progress.hidden = false;
  }
  function renderProgressMessage(status) {
    const frames = finiteStatusNumber(status?.frames);
    const total = finiteStatusNumber(status?.total);
    if (status?.queued) return "战斗渲染排队中，完成后会自动恢复回放…";
    if (frames != null && total) return `正在渲染战斗画面 ${frames} / ${total} 帧…`;
    return "战斗画面仍在渲染，完成后会自动恢复回放…";
  }
  function scheduleRenderStatusPoll(delay = playback.renderPollDelay) {
    const p = playback;
    if (!p.n || p.renderDead || p.renderStatusTimer || !$("battle-dialog").open) return;
    p.renderStatusTimer = setTimeout(() => {
      p.renderStatusTimer = null;
      checkRenderHealth({automatic: true});
    }, delay);
  }
  function pauseFrameLoadsForStatus() {
    const p = playback;
    if (p.renderStatus !== "unknown") return;
    p.renderStatus = "checking";
    p.renderDeadline = Date.now() + RENDER_NO_PROGRESS_TIMEOUT_MS;
    for (const timer of p.backoffTimers.values()) clearTimeout(timer);
    p.backoffTimers.clear();
    if (p.timer) {
      clearInterval(p.timer);
      p.timer = null;
      p.playing = false;
    }
    for (const request of p.pending.values()) request.cancel();
    p.pending.clear();
    for (const index of [...p.failed, ...p.backoff]) {
      p.failed.delete(index);
      p.attempts.delete(index);
      p.backoff.add(index);
    }
  }
  function showRenderStatusFailure(message, revealResult = true) {
    const p = playback;
    p.renderStatus = "unavailable";
    if (p.renderStatusTimer) {
      clearTimeout(p.renderStatusTimer);
      p.renderStatusTimer = null;
    }
    setBattleLoading(message, true);
    hideRenderProgress();
    $("battle-status").textContent = message;
    if (revealResult) showVerdict();
  }
  function trimReplayCache() {
    const p = playback;
    if (p.cached.size <= p.cacheLimit) return;
    const center = p.requested ?? p.current;
    const start = Math.max(0, center - 4);
    const end = Math.min(p.n - 1, center + p.cacheLimit - 9);
    for (const index of [...p.cached]) {
      if (p.cached.size <= p.cacheLimit) break;
      if ((index < start || index > end) && index !== p.current && index !== p.requested) {
        p.cached.delete(index);
        delete p.frames[index];
      }
    }
    const farthest = [...p.cached].sort((a, b) => Math.abs(b - center) - Math.abs(a - center));
    while (p.cached.size > p.cacheLimit && farthest.length) {
      const index = farthest.shift();
      if (index === p.current || index === p.requested) continue;
      p.cached.delete(index);
      delete p.frames[index];
    }
  }
  function startPlaybackTimer() {
    const p = playback;
    if (p.script) return startScriptLoop();
    if (p.renderDead) return;
    if (["checking", "rendering", "unavailable"].includes(p.renderStatus)) return;
    if (!p.intentPlaying || p.timer || !p.complete || p.requested != null || document.hidden || $("scout-dialog").open || !$("battle-dialog").open) return;
    const end = Math.min(p.n - 1, p.current + 3);
    for (let index = p.current + 1; index <= end; index++) {
      if (!p.frames[index]?.naturalWidth) {
        if (p.failed.has(index)) {
          p.retryIndex = index;
          setBattleLoading("一段画面暂时无法载入，可重试或查看战果。", true);
        } else setBattleLoading("正在准备接下来的战斗画面…");
        return;
      }
    }
    p.buffering = false;
    $("battle-loading").hidden = true;
    document.querySelector(".battle-screen").setAttribute("aria-busy", "false");
    p.playing = true;
    updatePlaybackState();
    const token = p.token;
    p.timer = setInterval(() => {
      if (token !== p.token || !p.intentPlaying) return;
      const next = p.current + 1;
      if (!showFrame(next)) {
        clearInterval(p.timer);
        p.timer = null;
        p.playing = false;
        p.requested = Math.min(p.n - 1, next);
        if (p.failed.has(p.requested)) {
          p.retryIndex = p.requested;
          setBattleLoading("这一帧暂时无法载入，可重试或查看战果。", true);
        } else setBattleLoading("正在准备接下来的战斗画面…");
      }
      pumpReplayFrames();
    }, (p.dt * 1000) / p.speed);
  }
  function pumpReplayFrames(extra = 0) {
    const p = playback;
    if (p.script) return;
    if (!p.n || !$("battle-dialog").open) return;
    if (["checking", "rendering", "unavailable"].includes(p.renderStatus)) return;
    const token = p.token;
    trimReplayCache();
    const center = p.requested ?? p.current;
    const forward = p.cacheLimit - 9;
    const start = Math.max(0, center - 4);
    const end = Math.min(p.n - 1, center + forward);
    const candidates = [center];
    for (let index = center + 1; index <= end; index++) candidates.push(index);
    for (let index = center - 1; index >= start; index--) candidates.push(index);
    const wanted = new Set(candidates);
    for (const [index, request] of [...p.pending]) {
      if (!wanted.has(index)) request.cancel();
    }
    while (p.pending.size < 4 + extra) {
      const index = candidates.find((candidate) => !p.frames[candidate]?.naturalWidth && !p.pending.has(candidate) && !p.failed.has(candidate) && !p.backoff.has(candidate));
      if (index == null) break;
      const image = new Image();
      let done = false;
      let timeout;
      const request = {cancel: () => {
        if (done) return;
        done = true;
        clearTimeout(timeout);
        image.onload = null;
        image.onerror = null;
        image.removeAttribute?.("src");
        if (p.pending.get(index) === request) p.pending.delete(index);
      }};
      const finish = (ok) => {
        if (done) return;
        done = true;
        clearTimeout(timeout);
        image.onload = null;
        image.onerror = null;
        if (token !== p.token || p.pending.get(index) !== request) return;
        p.pending.delete(index);
        if (ok && image.naturalWidth) {
          p.frames[index] = image;
          p.cached.add(index);
          p.loaded.add(index);
          p.attempts.delete(index);
          if (p.requested === index) showFrame(index);
        } else {
          const tries = (p.attempts.get(index) || 0) + 1;
          p.attempts.set(index, tries);
          if (p.renderStatus === "unknown") {
            pauseFrameLoadsForStatus();
            checkRenderHealth();
            updateBattleTimeline();
            return;
          }
          if (tries < 3) {
            p.backoff.add(index);
            const backoffTimer = setTimeout(() => {
              p.backoffTimers.delete(index);
              p.backoff.delete(index);
              if (token !== p.token || p.frames[index]?.naturalWidth || p.pending.has(index) || p.failed.has(index)) return;
              pumpReplayFrames(1);
              startPlaybackTimer();
            }, 1200);
            p.backoffTimers.set(index, backoffTimer);
          } else {
            p.failed.add(index);
            if (p.requested === index) {
              p.retryIndex = index;
              setBattleLoading("这一帧暂时无法载入，可重试或查看战果。", true);
              if (p.revealOnFailure && index === p.n - 1) {
                $("battle-status").textContent = "画面暂时无法载入，本轮战果已保存。";
                showVerdict();
              }
            }
          }
        }
        updateBattleTimeline();
        startPlaybackTimer();
        pumpReplayFrames();
      };
      p.pending.set(index, request);
      timeout = setTimeout(() => finish(false), 15000);
      image.onload = () => finish(true);
      image.onerror = () => finish(false);
      const revision = p.meta?.render_revision;
      image.src = `/demo/frame/${sid}/r${p.meta.round}/${index}.png${revision ? `?v=${encodeURIComponent(revision)}` : ""}`;
    }
    updateBattleTimeline();
  }
  function showRenderDead() {
    const p = playback;
    if (p.renderDead) return;
    p.renderDead = true;
    if (p.healTimer) {
      clearTimeout(p.healTimer);
      p.healTimer = null;
    }
    for (const request of p.pending.values()) request.cancel();
    p.pending.clear();
    setBattleLoading("本轮画面渲染中断，战果已保存。", true);
    $("battle-retry").hidden = true;
    $("battle-status").textContent = "画面渲染中断，本轮战果已保存。";
    showVerdict();
  }
  async function checkRenderHealth({automatic = false} = {}) {
    // 缺帧先问渲染状态。rendering 只轮询进度，ready 后才恢复图片请求，
    // dead 直接落已保存战果，避免把 425 当成普通图片失败无限重试。
    const p = playback;
    if (!p.n || p.renderDead || !p.meta || p.renderStatusPending || !$("battle-dialog").open) return;
    const token = p.token;
    if (p.renderStatusTimer) {
      clearTimeout(p.renderStatusTimer);
      p.renderStatusTimer = null;
    }
    if (automatic && p.renderDeadline && Date.now() >= p.renderDeadline) {
      showRenderStatusFailure("战斗渲染长时间没有进展，可重试画面，或先查看已保存战果。");
      return;
    }
    let status = null;
    p.renderStatusPending = true;
    let controller = null;
    try {
      if (typeof AbortController === "function") {
        controller = new AbortController();
        p.renderStatusAbort = controller;
      }
      status = await fetchJson(`/demo/render-status/${sid}/r${p.meta.round}`, {
        timeoutMs: RENDER_STATUS_TIMEOUT_MS, signal: controller?.signal,
      });
      if (token !== p.token || !$("battle-dialog").open) return;
      if (!status?.ok || !["ready", "rendering", "dead"].includes(status.status))
        throw new Error("渲染状态响应无效");
      p.renderStatusErrors = 0;
      if (status.status === "dead") {
        if (status.error) $("battle-status").textContent = "渲染已中断，本轮战果已保存。";
        showRenderDead();
        return;
      }
      if (status.status === "ready") {
        if (p.renderStatus !== "ready") {
          p.renderStatus = "ready";
          p.renderDeadline = 0;
          p.renderLastProgress = null;
          p.failed.clear();
          p.backoff.clear();
          p.retryIndex = null;
        }
        hideRenderProgress();
        if (p.requested != null && !p.frames[p.requested]?.naturalWidth)
          setBattleLoading(`正在载入 ${replayClock(p.requested * p.dt)} 的画面…`);
        pumpReplayFrames();
        startPlaybackTimer();
        return;
      }
      p.renderStatus = "rendering";
      const progress = JSON.stringify([status.queued, status.frames, status.total]);
      if (p.renderLastProgress !== progress) {
        p.renderLastProgress = progress;
        p.renderDeadline = Date.now() + RENDER_NO_PROGRESS_TIMEOUT_MS;
      } else if (!p.renderDeadline) p.renderDeadline = Date.now() + RENDER_NO_PROGRESS_TIMEOUT_MS;
      setBattleLoading(renderProgressMessage(status));
      updateRenderProgress(status);
      $("battle-retry").hidden = true;
      p.renderPollDelay = Math.min(5000, Math.max(500, p.renderPollDelay * 2));
      scheduleRenderStatusPoll();
    } catch (error) {
      if (token !== p.token || error?.name === "AbortError") return;
      p.renderStatusErrors += 1;
      if (p.renderStatusErrors < RENDER_STATUS_MAX_ERRORS) {
        setBattleLoading("正在重新获取渲染进度…");
        scheduleRenderStatusPoll(1000);
      } else {
        showRenderStatusFailure("无法获取渲染进度，可重试画面，或先查看已保存战果。");
      }
    } finally {
      if (p.renderStatusAbort === controller) p.renderStatusAbort = null;
      p.renderStatusPending = false;
    }
  }
  function healFailedFrames() {
    const p = playback;
    if (p.healTimer) {
      clearTimeout(p.healTimer);
      p.healTimer = null;
    }
    if (p.renderDead) return;
    if (p.n && $("battle-dialog").open) {
      p.healTimer = setTimeout(healFailedFrames, 4000);
    }
    if (!p.n || !$("battle-dialog").open || !p.failed.size) return;
    let healed = false;
    for (const index of [...p.failed]) {
      // 渲染可能仍在进行：把失败帧重新排队，低频自愈；
      // 尝试次数过多的帧视为真缺失，保留手动「重试画面」。
      if ((p.attempts.get(index) || 0) >= 15) continue;
      p.failed.delete(index);
      healed = true;
    }
    if (!healed) return;
    if (p.retryIndex != null && !p.failed.has(p.retryIndex)) {
      p.retryIndex = null;
      setBattleLoading("正在重新载入画面…");
    }
    pumpReplayFrames();
    startPlaybackTimer();
  }
  function requestBattleFrame(index, {resume = false, revealOnFailure = false} = {}) {
    const p = playback;
    if (!p.n) return;
    stopPlayback();
    const target = Math.max(0, Math.min(p.n - 1, Math.round(Number(index) || 0)));
    if (p.script) {
      p.intentPlaying = resume;
      if (target < p.n - 1) hideBattleDisclosure();
      showScriptTime(target >= p.n - 1 ? p.renderer.duration : target * p.dt);
      if (resume) startPlaybackTimer();
      return;
    }
    p.requested = target;
    p.revealOnFailure = revealOnFailure;
    p.intentPlaying = resume;
    if (target < p.n - 1) hideBattleDisclosure();
    if (p.renderDead) {
      // 渲染已死：已缓存的帧仍可拖看，缺失帧不再触发载入与重试。
      if (p.frames[target]?.naturalWidth) {
        p.requested = null;
        showFrame(target);
        updateBattleTimeline();
      }
      return;
    }
    if (["checking", "rendering", "unavailable"].includes(p.renderStatus)) {
      if (p.frames[target]?.naturalWidth) {
        p.requested = null;
        showFrame(target);
        updateBattleTimeline();
      } else {
        checkRenderHealth();
        if (revealOnFailure && target === p.n - 1) showVerdict();
      }
      return;
    }
    if (!showFrame(target)) {
      if (p.failed.has(target)) {
        p.retryIndex = target;
        setBattleLoading("这一帧暂时无法载入，可重试或查看战果。", true);
        if (revealOnFailure && target === p.n - 1) showVerdict();
      } else setBattleLoading(`正在载入 ${replayClock(target * p.dt)} 的画面…`);
    }
    pumpReplayFrames();
    startPlaybackTimer();
  }
  function play() {
    const p = playback;
    if (!p.n || document.hidden || $("scout-dialog").open || !$("battle-dialog").open) return;
    if (p.current >= p.n - 1 && p.requested == null) return requestBattleFrame(0, {resume: true});
    p.intentPlaying = true;
    startPlaybackTimer();
    pumpReplayFrames();
    updatePlaybackState();
  }
  function emptyBattle(message) {
    const canvas = $("battle-canvas");
    canvas.width = playback.meta?.width || 960;
    canvas.height = playback.meta?.height || 640;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#192c2b";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.textAlign = "center";
    ctx.fillStyle = "#d9e5ce";
    ctx.font = "600 26px sans-serif";
    ctx.fillText(playback.n ? "竞技场" : "本轮战果已保存", canvas.width / 2, canvas.height / 2 - 12);
    ctx.fillStyle = "#82978f";
    ctx.font = "15px sans-serif";
    ctx.fillText(playback.n ? "伙伴们即将登场" : "下一轮，继续冒险", canvas.width / 2, canvas.height / 2 + 23);
    $("battle-status").textContent = message;
  }
  async function openBattle() {
    closeBattle();
    const meta = state.last_battle;
    Object.assign(playback, {
      meta, frames: [], cached: new Set(), loaded: new Set(), failed: new Set(), pending: new Map(),
      attempts: new Map(), backoff: new Set(), backoffTimers: new Map(),
      current: 0, requested: meta?.n ? 0 : null, n: meta?.n || 0, dt: meta?.dt || 0.05,
      complete: false, verdictShown: false, buffering: true, intentPlaying: !!meta?.n,
      renderDead: false,
      renderStatus: "unknown", renderStatusTimer: null, renderStatusAbort: null,
      renderStatusPending: false, renderStatusErrors: 0, renderPollDelay: 500,
      renderLastProgress: null, renderDeadline: 0,
      reportTab: "events", reportTabTouched: false, lastEvent: null, retryIndex: null,
      revealOnFailure: false, seekResume: false,
      cacheLimit: window.matchMedia?.("(max-width: 720px)")?.matches ? 36 : 72,
    });
    $("battle-speed").value = String(playback.speed);
    $("battle-verdict").hidden = true;
    $("battle-result").textContent = "回放结束后显示战果";
    $("battle-result").className = "battle-result";
    pendingBattleReport();
    Object.assign(statViews.battle, {team: 0, metric: "damage_dealt"});
    $("battle-title").textContent = `第 ${meta?.round || state.round} 轮 · 战斗时刻`;
    $("battle-subtitle").textContent = `${meta?.pve ? "野生遭遇" : "训练家对战"}${meta?.ghost ? " · 镜像对手" : ""} · 3 排战场`;
    $("battle-round-label").textContent = `第 ${meta?.round || state.round} 轮`;
    $("battle-friendly-name").textContent = "新叶训练家";
    $("battle-enemy-name").textContent = trainerName(meta?.opp_name) || "当轮对手";
    for (const [team, side] of [[0, "friendly"], [1, "enemy"]]) {
      $(`battle-${side}-roster`).innerHTML = (meta?.combatants || []).filter((unit) => Number(unit.team) === team).map((unit) => `<img src="${spriteOf({...unit, shiny: starsOf(unit) === 3})}" alt="${esc(unit.name)}" title="${esc(unit.name)} · ${starsOf(unit)}星 · ${esc(roleNames[unit.role] || "")}${Number(unit.range) ? ` · ${Number(unit.range) > 1 ? "远程" : "近战"}` : ""}">`).join("");
    }
    $("battle-events").innerHTML = '<p class="battle-events-empty">技能、命中与联动会随战斗逐条出现。</p>';
    $("battle-current-event").textContent = "双方伙伴，即将登场。";
    $("battle-next").textContent = state.phase === "over" ? "查看最终排名 →" : "下一轮 →";
    $("battle-next").disabled = !!meta?.n;
    $("battle-pause").disabled = $("battle-skip").disabled = $("battle-replay").disabled = !meta?.n;
    $("battle-seek").disabled = !meta?.n;
    $("battle-seek").max = String(Math.max(0, (meta?.n || 0) - 1));
    $("battle-report-body").hidden = false;
    $("battle-report-toggle").setAttribute("aria-expanded", "true");
    $("battle-report-toggle").innerHTML = '收起战报 <span aria-hidden="true">−</span>';
    setBattleTab("events", false);
    $("battle-dialog").showModal();
    emptyBattle("正在准备战斗画面…");
    updateTeamTelemetry();
    updateBattleTimeline();
    updatePlaybackState();
    if (!meta?.n) {
      $("battle-loading").hidden = true;
      document.querySelector(".battle-screen").setAttribute("aria-busy", "false");
      $("battle-status").textContent = meta?.restored ? "历史画面未包含在存档中，战果和奖励已恢复。"
        : !state.you.alive ? "你的冒险已结束，仍可继续观战。" : "本轮没有战斗画面。";
      showVerdict();
      return;
    }
    if (meta?.script && rendererPreference() === "script" && await openScriptBattle(meta)) return;
    setBattleLoading("正在准备战场，画面就绪后开始回放…");
    playback.healTimer = setTimeout(healFailedFrames, 4000);
    pumpReplayFrames();
  }

  // Browser battle renderer (docs/58): script-backed arena rounds are drawn
  // locally at display rate from the authoritative event stream and timeline.
  // ?renderer=png keeps the server PNG frames; any load failure falls back.
  function rendererPreference() {
    try {
      const query = typeof location !== "undefined" ? location.search : "";
      return new URLSearchParams(query).get("renderer") === "png" ? "png" : "script";
    } catch {
      return "script";
    }
  }
  let battleRendererLoad = null;
  function loadBattleRenderer() {
    if (window.PokeBattle) return Promise.resolve(window.PokeBattle);
    battleRendererLoad ||= new Promise((resolve, reject) => {
      const tag = document.createElement("script");
      tag.src = "/play/assets/battle_renderer.js";
      tag.onload = () => (window.PokeBattle ? resolve(window.PokeBattle) : reject(new Error("渲染器载入失败")));
      tag.onerror = () => {
        battleRendererLoad = null;
        reject(new Error("渲染器载入失败"));
      };
      document.head.append(tag);
    });
    return battleRendererLoad;
  }
  async function openScriptBattle(meta) {
    const p = playback, token = p.token;
    if (typeof requestAnimationFrame !== "function") return false;
    setBattleLoading("正在载入战斗脚本…");
    try {
      const engine = await loadBattleRenderer();
      const [script, pack] = await Promise.all([
        fetchJson(`/api/battle/script?sid=${encodeURIComponent(sid)}&round=${Number(meta.round)}`, {timeoutMs: 20000}),
        engine.loadPack(),
      ]);
      if (token !== p.token || !$("battle-dialog").open) return true;
      if (!script || script.ok === false || !Array.isArray(script.units)) throw new Error("战斗脚本无效");
      // Sprite style (docs/60): ?sprites= > localStorage > PMD frame sprites.
      const style = typeof engine.spriteStyle === "function" ? engine.spriteStyle() : "pmd";
      const pmd = style === "pmd" && typeof engine.loadPmd === "function" ? await engine.loadPmd(script) : null;
      if (token !== p.token || !$("battle-dialog").open) return true;
      const renderer = new engine.BattleRenderer($("battle-canvas"), script, {pack, style, pmd});
      p.pmdBundle = pmd;
      ensureSpriteToggle(engine, style);
      await Promise.race([renderer.ready, new Promise((resolve) => setTimeout(resolve, 3000))]);
      if (token !== p.token || !$("battle-dialog").open) {
        renderer.destroy();
        return true;
      }
      Object.assign(p, {renderer, script: true, time: 0, requested: null,
        n: Math.max(1, Math.round(renderer.duration / p.dt) + 1), scriptLog: renderer.log()});
      $("battle-seek").max = String(p.n - 1);
      $("battle-loading").hidden = true;
      document.querySelector(".battle-screen").setAttribute("aria-busy", "false");
      showScriptTime(0);
      if (p.intentPlaying) startPlaybackTimer();
      return true;
    } catch (error) {
      if (token !== p.token) return true;
      Object.assign(p, {renderer: null, script: false});
      return false;
    }
  }
  function ensureSpriteToggle(engine, style) {
    let select = $("battle-sprite-style");
    if (!select) {
      const speed = $("battle-speed")?.closest("label");
      if (!speed?.parentElement) return;
      const label = document.createElement("label");
      label.className = "speed-control sprite-style-control";
      label.setAttribute("for", "battle-sprite-style");
      label.title = "PMD 帧动画 / 经典正面立绘";
      label.innerHTML = '画风 <select id="battle-sprite-style"><option value="pmd">PMD 动画</option><option value="classic">经典</option></select>';
      speed.parentElement.append(label);
      select = label.querySelector("select");
    }
    select.value = style;
    select.disabled = false;
    select.onchange = async () => {
      const p = playback, next = select.value === "classic" ? "classic" : "pmd";
      engine.saveSpriteStyle?.(next);
      render();  // prep-screen sprites follow the same style
      if (!p.renderer?.setStyle) return;
      const token = p.token;
      if (next === "pmd" && !p.pmdBundle && engine.loadPmd) p.pmdBundle = await engine.loadPmd(p.renderer.script);
      if (token !== p.token || !p.renderer) return;
      await p.renderer.setStyle(next, p.pmdBundle);
      if (token === p.token && p.renderer) showScriptTime(p.time);
    };
  }
  function showScriptTime(seconds) {
    const p = playback;
    p.time = Math.max(0, Math.min(p.renderer.duration, Number(seconds) || 0));
    const next = Math.min(p.n - 1, Math.floor(p.time / p.dt + 1e-6));
    p.current = next;
    p.requested = null;
    p.complete = true;
    p.buffering = false;
    if (p.time < p.renderer.duration - 1e-6 && p.verdictShown) hideBattleDisclosure();
    p.renderer.render(p.time);
    updateTeamTelemetry();
    updateBattleTimeline();
    updateBattleEvents();
    updatePlaybackState();
    if (p.time >= p.renderer.duration - 1e-6) {
      p.current = p.n - 1;
      showVerdict();
    }
  }
  function startScriptLoop() {
    const p = playback;
    if (!p.intentPlaying || p.timer != null || document.hidden || $("scout-dialog").open || !$("battle-dialog").open) return;
    if (p.time >= p.renderer.duration - 1e-6) return;
    p.playing = true;
    updatePlaybackState();
    const token = p.token;
    let last = null;
    const step = (now) => {
      if (token !== p.token || !p.intentPlaying || !p.playing) return;
      p.timer = null;
      if (last != null) showScriptTime(p.time + Math.min(0.1, Math.max(0, now - last) / 1000) * p.speed);
      last = now;
      if (!p.playing || p.time >= p.renderer.duration - 1e-6) {
        p.playing = false;
        updatePlaybackState();
        return;
      }
      p.timer = requestAnimationFrame(step);
    };
    p.timer = requestAnimationFrame(step);
  }
  // Closing the replay (×, Esc) or pressing the main button in the battle phase
  // moves straight on; replays stay available from the journal (上轮战果).
  async function advanceRound() {
    closeBattle();
    if (!state || busy) return;
    if (state.phase === "over" || (!state.you.alive && state.phase !== "battle")) return showResults();
    if (state.phase !== "battle") return;
    const result = await api("next", {renderer: rendererPreference()});
    if (result?.ok) {
      if (state.phase === "over" || !state.you.alive) showResults();
      else window.PlayFeedback?.banner(`第 ${state.round} 轮 · 准备阶段`, "商店已刷新，调整阵容后开战");
    }
  }
  async function nextRound() {
    if (busy) return;
    if (state.phase === "over") {
      closeBattle();
      showResults();
      return;
    }
    const result = await api("next");
    if (result?.ok) {
      closeBattle();
      if (state.phase === "over" || !state.you.alive) showResults();
    }
  }

  document.addEventListener("click", async (event) => {
    const target = event.target.closest("button");
    if (!target || target.disabled) return;
    if (target.dataset.familyEvolve && selected && canPrep()) {
      await api("family_evolve", {loc: selected, branch: target.dataset.familyEvolve});
    } else if (target.dataset.shop != null) {
      const i = Number(target.dataset.shop);
      const now = Date.now();
      const quick = lastShopTap.i === i && now - lastShopTap.at < DOUBLE_TAP_MS;
      lastShopTap = quick ? {i: null, at: 0} : {i, at: now};
      if (quick && canPrep() && state.you.gold >= (state.shop[i]?.price ?? Infinity)) {
        // Double-click / double-tap recruits at once (docs/70).
        await api("buy", { i });
      } else if (shopSelected === i && !quick) {
        // A slower second click on the selected card drops the selection.
        shopSelected = null;
        renderSelection();
      } else {
        shopSelected = i;
        selected = null;
        equipItem = null;
        renderSelection();
      }
    } else if (target.dataset.shopBuy != null && canPrep()) {
      await api("buy", { i: target.dataset.shopBuy });
    } else if (target.dataset.enemyLoc) {
      // Second click on the enemy shown in the scout panel closes it again.
      if ($("scout-dialog").open && scoutUnit?.source === "opponent" && scoutUnit.loc === target.dataset.enemyLoc) closeScout();
      else openEnemyPiece(target.dataset.enemyLoc, target);
    }
    else if (target.dataset.loc) await chooseCell(target.dataset.loc);
    else if (target.dataset.equip && canPrep()) {
      equipItem =
        equipItem === target.dataset.equip ? null : target.dataset.equip;
      selected = null;
      shopSelected = null;
      renderSelection();
    } else if (target.dataset.craft && canPrep())
      await api("craft", { item: target.dataset.craft });
    else if (target.dataset.system) setSystemTab(target.dataset.system);
    else if (target.dataset.openSystem) {
      setSystemTab(target.dataset.openSystem);
      if (target.dataset.openSystem !== "items") revealPanel("boost", ".preparation-section");
    } else if (target.dataset.augment && canPrep())
      await api("claim_augment", {
        id: target.dataset.reward,
        choice: target.dataset.augment,
      });
    else if (target.dataset.augmentReroll && canPrep())
      await api("reroll_augment", { id: target.dataset.augmentReroll });
    else if (target.dataset.componentChoice && canPrep())
      await api("claim_component", {
        reward_id: target.dataset.componentReward,
        choice: target.dataset.componentChoice,
      });
    else if (target.dataset.learn && canPrep()) {
      const loc = $("learn-" + target.dataset.learn).value;
      if (loc) await api("learn", { loc, technique: target.dataset.learn });
    } else if (target.hasAttribute("data-scout-return")) {
      closeScout();
    } else if (target.hasAttribute("data-scout-resume")) {
      openScout(scoutSeat, {retain: true, returnFocus: target});
    } else if (target.hasAttribute("data-scout-overview")) {
      openScout(null, {returnFocus: target});
    } else if (target.dataset.scout != null) {
      // A standings row toggles its own scout view; tabs inside the panel only switch.
      if (target.classList.contains("trainer-row") && $("scout-dialog").open && scoutSeat === Number(target.dataset.scout)) closeScout();
      else openScout(Number(target.dataset.scout), {returnFocus: target});
    } else if (target.dataset.scoutUnit) {
      const seat = Number(target.dataset.scoutOwner);
      if (scoutUnit?.source === "scouting" && scoutUnit.loc === target.dataset.scoutUnit && scoutSeat === seat) {
        scoutUnit = null;
        renderScout();
      } else openScout(seat, {unit: {source: "scouting", loc: target.dataset.scoutUnit}});
    } else if (target.dataset.scoutReport != null) {
      const index = Number(target.dataset.scoutReport);
      scoutReportIndex = scoutReportIndex === index ? null : index;
      Object.assign(statViews.scout, {team: 0, metric: "damage_dealt"});
      renderScout();
      $("scout-statistics")?.scrollIntoView({block: "nearest", behavior: "instant"});
    } else if (target.dataset.battleReport != null) {
      openHistoryReport(target.dataset.battleReport);
    } else if (target.dataset.statScope) {
      selectStatView(target);
    } else if (target.dataset.roleFilter) {
      roleFilter = roleFilter === target.dataset.roleFilter ? "all" : target.dataset.roleFilter;
      renderCatalog();
    } else if (target.dataset.action === "cancel-select") {
      selected = null;
      shopSelected = null;
      equipItem = null;
      renderSelection();
    } else if (
      ["sell", "unequip"].includes(target.dataset.action) &&
      selected &&
      canPrep()
    )
      await api(target.dataset.action, { loc: selected });
    else if (target.id === "finish-spectating" && !busy) {
      const result = await api("finish");
      if (result?.ok) showResults();
    }
  });
  document.addEventListener("change", async (event) => {
    const target = event.target;
    if (!target.matches?.("select[data-trait-choice]") || !selected || !canPrep()) return;
    const p = pieceAt(selected);
    if (!p?.trait_options?.some(option => option.id === target.value)) return;
    await api("trait", { loc: selected, trait: target.value });
  });
  document.addEventListener("dragstart", (event) => {
    const cell = event.target.closest("[data-loc][data-owned]");
    if (!cell || !canPrep()) {
      event.preventDefault();
      return;
    }
    selected = cell.dataset.loc;
    shopSelected = null;
    equipItem = null;
    event.dataTransfer.setData("text/plain", selected);
    event.dataTransfer.effectAllowed = "move";
    cell.classList.add("selected");
    renderDetail();
  });
  document.addEventListener("dragover", (event) => {
    const cell = event.target.closest("[data-loc]");
    if (cell && canPrep() && selected) {
      event.preventDefault();
      cell.classList.add("drop-target");
      event.dataTransfer.dropEffect = "move";
    }
  });
  document.addEventListener("dragleave", (event) => {
    event.target.closest("[data-loc]")?.classList.remove("drop-target");
  });
  document.addEventListener("drop", async (event) => {
    const cell = event.target.closest("[data-loc]");
    if (!cell || !canPrep()) return;
    event.preventDefault();
    const from = event.dataTransfer.getData("text/plain");
    if (from && from === selected && pieceAt(from) && from !== cell.dataset.loc)
      await api("move", { from, to: cell.dataset.loc });
    renderSelection();
  });
  document.addEventListener("dragend", () => {
    if (!busy) renderSelection();
  });
  $("refresh-button").onclick = () => {
    if (canPrep()) return api("refresh");
  };
  $("lock-button").onclick = () => {
    if (canPrep()) api("lock");
  };
  $("levelup-button").onclick = () => {
    if (canPrep()) api("levelup");
  };
  $("deploy-button").onclick = autoDeploy;
  $("fight-button").onclick = fight;
  for (const button of document.querySelectorAll("[data-restart]"))
    button.onclick = requestRestart;
  $("new-cancel").onclick = () => $("new-dialog").close();
  $("new-backup").onclick = () => $("backup-button").click();
  $("new-confirm").onclick = newGame;
  $("result-new").onclick = newGame;
  $("result-close").onclick = () => $("result-dialog").close();
  $("resume-button").onclick = resume;
  const help = () => $("help-dialog").showModal();
  $("help-button").onclick = help;
  $("mobile-help-button").onclick = help;
  $("help-close").onclick = () => $("help-dialog").close();
  $("scout-close").onclick = closeScout;
  $("lobby-toggle").onclick = () => {
    const open = document.querySelector(".game-layout").classList.toggle("lobby-open");
    $("lobby-toggle").setAttribute("aria-expanded", String(open));
  };
  $("scout-dialog").addEventListener("cancel", event => { event.preventDefault(); closeScout(); });
  $("scout-dialog").addEventListener("close", () => {
    clearScoutLayout();
    let returnTarget = scoutReturnFocus;
    if (returnTarget?.isConnected === false) {
      returnTarget = returnTarget.id ? $(returnTarget.id)
        : returnTarget.dataset.enemyLoc ? document.querySelector(`[data-enemy-loc="${returnTarget.dataset.enemyLoc}"]`)
        : returnTarget.dataset.scout != null ? document.querySelector(`[data-scout="${returnTarget.dataset.scout}"]`)
        : $("scout-resume");
    }
    returnTarget?.focus?.();
    if (resumeAfterScout && $("battle-dialog").open && playback.current < playback.n - 1) play();
    resumeAfterScout = false;
  });
  $("catalog-button").onclick = () => {
    if (!state) return;
    renderCatalog();
    $("catalog-dialog").showModal();
  };
  $("catalog-close").onclick = () => $("catalog-dialog").close();
  document
    .querySelector(".system-tabs")
    .addEventListener("keydown", (event) => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key))
        return;
      event.preventDefault();
      const tabs = SYSTEM_TABS.filter(name=>!$(name + "-tab").hidden);
      const index = tabs.indexOf(systemTab);
      setSystemTab(
        event.key === "Home"
          ? tabs[0]
          : event.key === "End"
            ? tabs[tabs.length - 1]
            : tabs[(index + (event.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length],
      );
      $(systemTab + "-tab").focus();
    });
  $("sound-button").onclick = () => {
    sound = !sound;
    $("sound-button").setAttribute("aria-pressed", String(sound));
    $("sound-button").title = sound ? "音效已开启" : "音效已关闭";
    tone();
    toast(sound ? "已开启操作音效" : "已关闭操作音效");
  };
  $("backup-button").onclick = () => {
    if (!sid || busy) return;
    const link = document.createElement("a");
    link.href = `/api/demo/backup?sid=${encodeURIComponent(sid)}`;
    link.download = `PokeTactics-${sid}.ptsave`;
    link.click();
  };
  $("history-report-close").onclick = () => $("history-report-dialog").close();
  $("history-report-round").onchange = () => openHistoryReport($("history-report-round").value);
  $("last-result-button").onclick = () => {
    const rows = state?.battle_history || [];
    if (rows.length) openHistoryReport(rows.at(-1).round);
  };
  $("battle-close").onclick = advanceRound;
  $("battle-dialog").addEventListener("cancel", (event) => { event.preventDefault(); advanceRound(); });
  $("battle-pause").onclick = () => playback.intentPlaying ? stopPlayback() : play();
  $("battle-skip").onclick = () => requestBattleFrame(playback.n - 1, {revealOnFailure: true});
  $("battle-replay").onclick = () => requestBattleFrame(0, {resume: true});
  $("battle-speed").onchange = () => {
    const running = playback.intentPlaying;
    stopPlayback();
    playback.speed = Number($("battle-speed").value);
    updateBattleTimeline();
    if (running) play();
  };
  $("battle-seek").onpointerdown = () => {
    playback.seekResume = playback.intentPlaying;
    stopPlayback();
  };
  $("battle-seek").oninput = () => requestBattleFrame($("battle-seek").value);
  $("battle-seek").onchange = () => {
    if (playback.seekResume) play();
    playback.seekResume = false;
  };
  $("battle-retry").onclick = () => {
    const target = playback.retryIndex ?? playback.requested ?? playback.current;
    const running = playback.intentPlaying;
    if (["checking", "rendering", "unavailable"].includes(playback.renderStatus)) {
      playback.renderStatus = playback.renderStatus === "rendering" ? "rendering" : "checking";
      playback.renderStatusErrors = 0;
      playback.renderPollDelay = 500;
      playback.renderDeadline = Date.now() + RENDER_NO_PROGRESS_TIMEOUT_MS;
      setBattleLoading("正在重新获取渲染进度…");
      checkRenderHealth();
      return;
    }
    playback.failed.delete(target);
    playback.attempts.delete(target);
    playback.backoff.delete(target);
    const backoffTimer = playback.backoffTimers.get(target);
    if (backoffTimer != null) {
      clearTimeout(backoffTimer);
      playback.backoffTimers.delete(target);
    }
    playback.retryIndex = null;
    requestBattleFrame(playback.requested ?? playback.current, {resume: running});
  };
  $("battle-report-toggle").onclick = () => {
    const hidden = !$("battle-report-body").hidden;
    $("battle-report-body").hidden = hidden;
    $("battle-report-toggle").setAttribute("aria-expanded", String(!hidden));
    $("battle-report-toggle").innerHTML = `${hidden ? "展开" : "收起"}战报 <span aria-hidden="true">${hidden ? "+" : "−"}</span>`;
  };
  for (const button of document.querySelectorAll("[data-battle-tab]")) button.onclick = () => setBattleTab(button.dataset.battleTab);
  document.querySelector(".battle-report-tabs").addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const tabs = ["events", "statistics", "rewards"];
    const index = tabs.indexOf(playback.reportTab);
    const tab = event.key === "Home" ? tabs[0] : event.key === "End" ? tabs[2]
      : tabs[(index + (event.key === "ArrowRight" ? 1 : 2)) % tabs.length];
    setBattleTab(tab);
    $(`battle-${tab}-tab`).focus();
  });
  $("battle-next").onclick = nextRound;
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stopPlayback();
  });
  document.addEventListener("keydown", (event) => {
    if (event.code === "Escape" && $("scout-dialog").open && $("scout-dialog").classList.contains("docked")) { event.preventDefault(); closeScout(); return; }
    // Esc drops the selection even while the clicked tile / card keeps focus.
    if (event.code === "Escape" && (selected || shopSelected != null || equipItem) && !document.querySelector("dialog[open]")
        && !["INPUT", "SELECT", "TEXTAREA"].includes(event.target?.tagName)) {
      selected = null;
      shopSelected = null;
      equipItem = null;
      renderSelection();
      return;
    }
    if (
      event.repeat ||
      event.altKey ||
      event.ctrlKey ||
      event.metaKey ||
      /INPUT|SELECT|TEXTAREA|BUTTON/.test(event.target.tagName) ||
      [...document.querySelectorAll("dialog[open]")].some(dialog => dialog !== $("scout-dialog") || !dialog.classList.contains("docked"))
    )
      return;
    if (event.code === "Space") {
      event.preventDefault();
      fight();
    }
    if (event.code === "KeyE") autoDeploy();
    if (event.code === "KeyR" && canPrep()) api("refresh");
    if (event.code === "Escape" && (selected || shopSelected != null || equipItem)) {
      selected = null;
      shopSelected = null;
      equipItem = null;
      renderSelection();
    }
  });
  render();
  (async () => {
    sid = savedSlot();
    if (sid) {
      const result = await api("resume", { sid }, true);
      if (result?.ok && state.phase === "over") showResults();
    } else await newGame();
  })();
})();
