/* PokeTactics browser battle renderer (docs/58).
 *
 * Input: a battle script from /api/battle/script (authoritative event stream +
 * AnimationTimeline schedule + state snapshots) and the data packs from
 * /api/animation/pack (assets/motion, assets/vfx). Output: Canvas2D frames.
 *
 *   compile(script, pack)  -> plan      pure, deterministic
 *   frame(plan, t)         -> drawList  pure: same plan + t => same list
 *   paint(ctx, plan, list, images)      side effects only here
 *
 * Presentation retiming never moves an impact: HP snapshots stay registered to
 * the hits that caused them. Anticipation and recovery vary per role, body
 * weight, a stable per-unit offset and a per-action jitter; hitstop/slow-mo use
 * a global warp whose total length equals the timeline duration.
 */
(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.PokeBattle = api;
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  const W = 960, H = 640;
  const SPRITE_SCALE = 1.62;         // 56 px source cels read at ~106 px near the camera
  const SOURCE_PX = 56;
  const MOVE_TIME = 0.25;
  const DEATH_TIME = 0.75;
  const ENTRANCE = 0.45;
  const FRAME60 = 1 / 60;

  // ------------------------------------------------------------------ easing
  const c1 = 1.70158, c3 = c1 + 1;
  const EASE = {
    linear: (x) => x,
    step: (x) => (x < 1 ? 0 : 1),
    easeInQuad: (x) => x * x,
    easeOutQuad: (x) => 1 - (1 - x) * (1 - x),
    easeInOutQuad: (x) => (x < 0.5 ? 2 * x * x : 1 - Math.pow(-2 * x + 2, 2) / 2),
    easeInCubic: (x) => x * x * x,
    easeOutCubic: (x) => 1 - Math.pow(1 - x, 3),
    easeInOutCubic: (x) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2),
    easeOutBack: (x) => 1 + c3 * Math.pow(x - 1, 3) + c1 * Math.pow(x - 1, 2),
    easeInBack: (x) => c3 * x * x * x - c1 * x * x,
    easeOutElastic: (x) => (x === 0 || x === 1 ? x : Math.pow(2, -10 * x) * Math.sin((x * 10 - 0.75) * (2 * Math.PI / 3)) + 1),
    easeOutBounce: (x) => {
      const n1 = 7.5625, d1 = 2.75;
      if (x < 1 / d1) return n1 * x * x;
      if (x < 2 / d1) return n1 * (x -= 1.5 / d1) * x + 0.75;
      if (x < 2.5 / d1) return n1 * (x -= 2.25 / d1) * x + 0.9375;
      return n1 * (x -= 2.625 / d1) * x + 0.984375;
    },
    easeOutExpo: (x) => (x === 1 ? 1 : 1 - Math.pow(2, -10 * x)),
    easeInExpo: (x) => (x === 0 ? 0 : Math.pow(2, 10 * x - 10)),
  };
  const ease = (name, x) => (EASE[name] || EASE.linear)(clamp01(x));
  const clamp01 = (x) => (x < 0 ? 0 : x > 1 ? 1 : x);
  const clamp = (x, lo, hi) => (x < lo ? lo : x > hi ? hi : x);
  const lerp = (a, b, k) => a + (b - a) * k;
  const round3 = (x) => Math.round(x * 1000) / 1000;

  // ------------------------------------------------------------- determinism
  function hash() {
    let h = 2166136261 >>> 0;
    for (let i = 0; i < arguments.length; i++) {
      let v = arguments[i];
      if (typeof v === "string") {
        for (let j = 0; j < v.length; j++) { h ^= v.charCodeAt(j); h = Math.imul(h, 16777619) >>> 0; }
        continue;
      }
      v = Math.round(Number(v) * 1000) | 0;
      for (let k = 0; k < 4; k++) { h ^= (v >>> (k * 8)) & 255; h = Math.imul(h, 16777619) >>> 0; }
    }
    h ^= h >>> 15; h = Math.imul(h, 2246822507) >>> 0; h ^= h >>> 13; h = Math.imul(h, 3266489909) >>> 0; h ^= h >>> 16;
    return h >>> 0;
  }
  const rand = function () { return hash.apply(null, arguments) / 4294967296; };

  // --------------------------------------------------------- track sampling
  /** Portable sampler: exactly esp32_runtime.animation.sample_track for linear
   *  keys (Python round = ties-to-even), applied to the 7-field projection. */
  function roundHalfEven(x) {
    const r = Math.round(x);
    return (Math.abs(x % 1) === 0.5 && r % 2 !== 0 ? r - 1 : r) || 0;  // never -0
  }
  function samplePortable(keys, progress) {
    if (progress <= keys[0][0]) return keys[0].slice(1, 7);
    const last = keys[keys.length - 1];
    if (progress >= last[0]) return last.slice(1, 7);
    for (let i = 0; i < keys.length - 1; i++) {
      const a = keys[i], b = keys[i + 1];
      if (a[0] <= progress && progress < b[0]) {
        const mix = (progress - a[0]) / (b[0] - a[0]);
        const out = [];
        for (let f = 1; f < 6; f++) out.push(roundHalfEven(a[f] + (b[f] - a[f]) * mix));
        out.push(a[6]);
        return out;
      }
    }
    return last.slice(1, 7);
  }
  /** Render sampler: same keys, eased per segment (key[7]), sub-pixel. */
  function sampleTrack(keys, progress) {
    const pose = { dx: 0, dy: 0, angle: 0, sx: 1, sy: 1, visible: 1 };
    if (!keys || !keys.length) return pose;
    let a = keys[0], b = keys[0], mix = 0;
    if (progress <= keys[0][0]) a = b = keys[0];
    else if (progress >= keys[keys.length - 1][0]) a = b = keys[keys.length - 1];
    else {
      for (let i = 0; i < keys.length - 1; i++) {
        if (keys[i][0] <= progress && progress < keys[i + 1][0]) {
          a = keys[i]; b = keys[i + 1];
          mix = ease(a[7] || "linear", (progress - a[0]) / (b[0] - a[0]));
          break;
        }
      }
    }
    pose.dx = lerp(a[1], b[1], mix); pose.dy = lerp(a[2], b[2], mix); pose.angle = lerp(a[3], b[3], mix);
    pose.sx = lerp(a[4], b[4], mix) / 100; pose.sy = lerp(a[5], b[5], mix) / 100; pose.visible = a[6];
    return pose;
  }
  function addPose(a, b, k = 1) {
    a.dx += b.dx * k; a.dy += b.dy * k; a.angle += b.angle * k;
    a.sx *= 1 + (b.sx - 1) * k; a.sy *= 1 + (b.sy - 1) * k;
    if (!b.visible && k >= 1) a.visible = 0;
    return a;
  }

  // ------------------------------------------------------------------ packs
  const FALLBACK_TIMING = {
    melee: { anticipation: .2, recover: .22, cast_anticipation: .4, cast_recover: .3, weight: .35, dash_speed: 950, offset_range: .06, idle_period: 1.2 },
    ranged: { anticipation: .16, recover: .16, cast_anticipation: .38, cast_recover: .26, weight: .25, dash_speed: 900, offset_range: .05, idle_period: 1.6 },
    support: { anticipation: .24, recover: .2, cast_anticipation: .46, cast_recover: .32, weight: .2, dash_speed: 800, offset_range: .07, idle_period: 1.4 },
    tank: { anticipation: .3, recover: .3, cast_anticipation: .52, cast_recover: .36, weight: .8, dash_speed: 650, offset_range: .06, idle_period: 2.2 },
  };
  const K = (at, dx, dy, an, sx, sy, v, e) => [at, dx, dy, an, sx, sy, v === undefined ? 1 : v, e || "easeInOutQuad"];
  const FALLBACK_CLIPS = {
    "fb.idle": { slot: "idle", period: 1.6, phases: { loop: [K(0, 0, 0, 0, 100, 100), K(.5, 0, -2, 0, 97, 104), K(1, 0, 0, 0, 100, 100)] } },
    "fb.walk": { slot: "walk", period: .36, phases: { loop: [K(0, 0, 0, 0, 100, 100), K(.25, 0, -6, -4, 95, 107), K(.5, 0, 0, 0, 107, 93), K(.75, 0, -6, 4, 95, 107), K(1, 0, 0, 0, 100, 100)] } },
    "fb.melee": { slot: "attack_melee", phases: {
      anticipation: [K(0, 0, 0, 0, 100, 100, 1, "easeOutCubic"), K(1, -11, 4, -14, 114, 86)],
      dash: [K(0, -11, 4, -14, 114, 86, 1, "easeInQuad"), K(1, 6, -2, 14, 86, 116)],
      contact: [K(0, 6, -2, 14, 86, 116, 1, "easeOutBack"), K(.3, 10, 1, 18, 120, 84), K(1, 4, 0, 6, 104, 97)],
      recover: [K(0, 4, 0, 6, 104, 97), K(1, 0, 0, 0, 100, 100)] } },
    "fb.ranged": { slot: "attack_ranged", phases: {
      anticipation: [K(0, 0, 0, 0, 100, 100, 1, "easeOutCubic"), K(1, -7, 2, -9, 110, 92, 1, "easeOutExpo")],
      release: [K(0, -7, 2, -9, 110, 92, 1, "easeOutExpo"), K(.25, 8, -1, 8, 90, 112), K(1, -6, 0, -5, 104, 97)],
      recover: [K(0, -6, 0, -5, 104, 97, 1, "easeOutBack"), K(1, 0, 0, 0, 100, 100)] } },
    "fb.cast": { slot: "cast", phases: {
      anticipation: [K(0, 0, 0, 0, 100, 100), K(1, -2, -11, -3, 89, 115, 1, "easeOutExpo")],
      release: [K(0, -2, -11, -3, 89, 115, 1, "easeOutExpo"), K(.3, 4, 3, 4, 118, 86), K(1, 0, 0, 0, 104, 97)],
      recover: [K(0, 0, 0, 0, 104, 97, 1, "easeOutBack"), K(1, 0, 0, 0, 100, 100)] } },
    "fb.hit": { slot: "hit", phases: { react: [K(0, 0, 0, 0, 100, 100, 1, "easeOutExpo"), K(.18, -8, 0, -10, 88, 112), K(.55, -4, 0, -3, 106, 95, 1, "easeOutBack"), K(1, 0, 0, 0, 100, 100)] } },
    "fb.ko": { slot: "ko", phases: { fall: [K(0, 0, 0, 0, 100, 100), K(.3, -4, -6, -10, 92, 110, 1, "easeInQuad"), K(1, -10, 12, -80, 112, 60, 0)] } },
    "fb.victory": { slot: "victory", period: .6, phases: { loop: [K(0, 0, 0, 0, 100, 100, 1, "easeOutQuad"), K(.4, 0, -10, 0, 94, 108, 1, "easeInQuad"), K(1, 0, 0, 0, 100, 100)] } },
  };
  const P = (at, lean, hx, hy, belly, wobble, e) => [at, lean, hx, hy, belly, wobble, e || "easeInOutQuad"];
  const FALLBACK_PARTS = {
    idle: { loop: [P(0, 0, 0, 0, 0, 0), P(0.5, 0, 0, 1.5, 4, 0), P(1, 0, 0, 0, 0, 0)] },
    hit: { react: [P(0, 0, 0, 0, 0, 0, "easeOutExpo"), P(0.2, -5, -3, 0, -6, 4), P(1, 0, 0, 0, 0, 0)] },
    ko: { fall: [P(0, 0, 0, 0, 0, 0), P(1, -6, -4, 3, 10, 0)] },
  };
  const FALLBACK_SLOTS = { idle: "fb.idle", walk: "fb.walk", attack_melee: "fb.melee", attack_ranged: "fb.ranged", cast: "fb.cast", hit: "fb.hit", ko: "fb.ko", victory: "fb.victory" };
  const TYPE_COLORS = {
    NORMAL: ["#fffbe8", "#f4ecd0", "#d8cfae", "#8c8468"], FIRE: ["#fff6c4", "#ffc35a", "#ff7a2e", "#b8321a"],
    WATER: ["#effcff", "#9fe3ff", "#3fa7f0", "#1d5fa8"], ELECTRIC: ["#ffffff", "#fff27a", "#ffd21f", "#c08a00"],
    GRASS: ["#f4ffd8", "#b6f07a", "#58c24a", "#2c7a32"], ICE: ["#ffffff", "#d8f8ff", "#8fe0f5", "#4a9ec4"],
    FIGHTING: ["#fff0e0", "#ffb08a", "#e0623e", "#8c2c1e"], POISON: ["#f8e8ff", "#dba6ff", "#a85ae0", "#5e2a8c"],
    GROUND: ["#fff4dc", "#e8c98a", "#bf9550", "#6e5028"], FLYING: ["#ffffff", "#e2ecff", "#a8c2f5", "#5c78b8"],
    PSYCHIC: ["#fff0fa", "#ffaee0", "#f05aa8", "#9a2a6a"], BUG: ["#f8ffd8", "#d6ec7a", "#9ac23a", "#5a7a1c"],
    ROCK: ["#f6f0e0", "#d8c8a0", "#a8906a", "#5e4e36"], GHOST: ["#f4ecff", "#c4aef5", "#7e62c8", "#3e2c78"],
    DRAGON: ["#f0ecff", "#b8a8ff", "#6e58f0", "#38259c"], DARK: ["#f0e8e0", "#b0a090", "#6a5a50", "#2a2220"],
    STEEL: ["#ffffff", "#e0e6ee", "#a8b4c4", "#5c6878"], FAIRY: ["#fff4fc", "#ffd0f0", "#f59ad8", "#b0508e"],
    HEAL: ["#f4fff0", "#c4ffb8", "#6ee07a", "#2c9a48"], SHIELD: ["#ffffff", "#d8f6ff", "#8fd8f5", "#3c8cb8"],
    KO: ["#ffffff", "#fff2d0", "#ffcf6a", "#a8601e"],
  };
  const FALLBACK_VFX = {
    palettes: TYPE_COLORS,
    materials: {},
    projectiles: { straight: { size: 9, trail: .8 }, arc: { size: 10, arc: .45, trail: .5 }, homing: { size: 8, wobble: 26, trail: .9 }, beam: { width: 9 }, ground: { size: 12, trail: .6 }, volley: { size: 7, count: 3, stagger: .06, trail: .6 } },
    recipes: {
      generic_pop: { layers: [{ layer: "impact", shape: "ring", at: "impact", palette: "@type", size: 30, duration: .3 }] },
    },
    bindings: { archetype: {}, type_projectile: {}, category: {}, skill: {} },
    screen: { ult: { zoom: 1.08, dim: .42, slowmo: .45, slowmo_s: .3, banner_s: .9, hitstop: .1 }, ko: { zoom: 1.05, dim: .25, hitstop: .1, zoom_s: .55 }, crit: { hitstop: .066, threshold: .22 }, shake: { base: 1.5, per_weight: 9, decay: .3, max: 12 }, combo: { window: .9, follow: .35 } },
  };

  /** Merge pack files (alphabetical, later wins) into one lookup structure. */
  function mergePacks(packs) {
    const out = { clips: { ...FALLBACK_CLIPS }, archetypes: {}, species: {}, vfx: JSON.parse(JSON.stringify(FALLBACK_VFX)) };
    const motion = (packs && packs.motion) || {};
    for (const name of Object.keys(motion).sort()) {
      const pack = motion[name] || {};
      Object.assign(out.clips, pack.clips || {});
      for (const [k, v] of Object.entries(pack.archetypes || {})) out.archetypes[k] = mergeRow(out.archetypes[k], v);
      for (const [k, v] of Object.entries(pack.species || {})) out.species[k] = mergeRow(out.species[k], v);
    }
    const vfx = (packs && packs.vfx) || {};
    for (const name of Object.keys(vfx).sort()) {
      const pack = vfx[name] || {};
      for (const group of ["palettes", "materials", "projectiles", "recipes", "screen"]) Object.assign(out.vfx[group], pack[group] || {});
      for (const [group, rows] of Object.entries(pack.bindings || {})) out.vfx.bindings[group] = { ...(out.vfx.bindings[group] || {}), ...rows };
    }
    return out;
  }
  function mergeRow(a, b) {
    if (!a) return JSON.parse(JSON.stringify(b));
    return { ...a, ...b, clips: { ...(a.clips || {}), ...(b.clips || {}) }, timing: { ...(a.timing || {}), ...(b.timing || {}) } };
  }

  // --------------------------------------------------------------- geometry
  const BOARD = { top: 150, bottom: 628, topHalf: 300, bottomHalf: 474 };
  const depthCurve = (u) => u * (0.74 + 0.26 * u);
  function rowEdgeY(r, rows) { return lerp(BOARD.top, BOARD.bottom, depthCurve(r / rows)); }
  function rowHalf(r, rows) { return lerp(BOARD.topHalf, BOARD.bottomHalf, depthCurve(r / rows)); }
  /** Continuous cell position (col,row may be fractional) -> foot point + depth scale. */
  function project(col, row, rows = 6, cols = 6) {
    const r = row + 0.5;
    const y = rowEdgeY(r, rows);
    const half = rowHalf(r, rows);
    const x = W / 2 + ((col + 0.5) / cols - 0.5) * half * 2;
    const scale = 0.76 + 0.36 * depthCurve(r / rows);
    return { x, y: y + 14 * scale, scale };
  }
  function cellCorner(col, row, rows = 6, cols = 6) {
    const half = rowHalf(row, rows);
    return [W / 2 + (col / cols - 0.5) * half * 2, rowEdgeY(row, rows)];
  }

  // ------------------------------------------------------------------ labels
  const STATUS_LOOK = {
    burn: ["灼", "#ff964c"], poison: ["毒", "#cd99f4"], paralysis: ["麻", "#fee166"], freeze: ["冻", "#abeefa"],
    sleep: ["眠", "#adb8f9"], flinch: ["晕", "#fddd81"], root: ["缚", "#98d866"], vulnerability: ["破", "#ffad7e"],
    chill: ["寒", "#85dffa"], healing_block: ["封", "#ff8c79"], taunt: ["嘲", "#ffac6d"], thorns: ["刺", "#dfaaf9"],
    guard: ["护", "#aae2f9"], shield: ["盾", "#93e7f9"], wet: ["湿", "#8ee7f0"], tempo: ["拍", "#ffcd74"],
    offense_buff: ["鼓", "#f9b970"], physical_buff: ["力", "#ffd077"], physical_weaken: ["慑", "#cda4ec"],
    weaken: ["慑", "#cda4ec"], lightscreen: ["光", "#8be1f1"], reflect: ["壁", "#9fd9f2"], sworddance: ["攻", "#ffc05b"],
    ward_charge: ["蓄", "#ffcd6f"], weather_speed: ["疾", "#bde299"],
  };
  const STATUS_PRIORITY = ["freeze", "sleep", "flinch", "paralysis", "root", "chill", "healing_block", "taunt",
    "vulnerability", "weaken", "physical_weaken", "shield", "burn", "poison", "guard", "thorns", "wet", "offense_buff", "tempo"];
  const SUB_LABEL = {
    knockback: "击退", pull: "拉拽", guard: "守护", energy: "充能", energy_drain: "夺能", cleanse: "净化", taunt: "嘲讽",
    thorns: "反伤", thorn_hit: "反伤", flinch: "畏缩", root: "束缚", vulnerability: "破防", drain: "吸取",
    tempo: "节拍", empowered_hit: "强化一击", offense_buff: "鼓舞", weaken: "威慑", wet: "潮湿", heal: "滋养",
    status: "异常", shield: "护盾", reaction: "反应", conduct: "导电", bloom: "滋养", chain: "连锁", breach: "突破",
    place: "布阵", physical_buff: "蓄力", physical_weaken: "压制", rescue: "救援", execute: "处决", pierce: "贯穿",
  };
  const KEY_LABEL = {
    bond_combo: "羁绊·连携", bond_inspiration: "羁绊·鼓舞", bond_guard: "羁绊·守护", bond_frostline: "羁绊·冰线",
    bond_spirit: "羁绊·灵魂", bond_mindsong: "羁绊·心歌", bond_dragon_pressure: "羁绊·龙压", bond_erosion: "羁绊·侵蚀",
    element_wet: "潮湿", element_bloom: "水草滋养", element_conduct: "水电导流", element_burst: "元素爆发",
    arena_weather: "天气", healing_block: "封疗", healing_prevented: "封疗", guard: "战术守护",
  };
  const EFFECT_KIND = {
    damage: ["✦", "#ff8a6a"], shield: ["⬡", "#8fe8ff"], heal: ["✚", "#7dff8a"], energy: ["⚡", "#ffe066"],
    buff: ["▲", "#ffb85c"], debuff: ["▼", "#d6a4ff"], move: ["➜", "#f0f4e8"], summon: ["✧", "#ffd86b"],
  };
  const KNOWN_KINDS = new Set(["deploy", "unit_state", "move", "attack", "cast", "status", "die", "regen", "end",
    "skill_effect", "combo_effect", "field_effect", "partner_effect", "tactical_effect", "arena_heal", "combo", "miss", "sash"]);
  const WEATHER_ZH = { rain: "☂ 暴雨", sun: "☀ 烈日", sand: "≋ 沙暴", hail: "❄ 冰雹", snow: "❄ 暴雪", storm: "ϟ 雷暴",
    fog: "☁ 浓雾", gale: "➶ 狂风", aurora: "✺ 极光" };
  const WEATHER_HINT = { rain: "水、电系强化 · 水系回复", sun: "火、草系强化 · 草系光合", sand: "岩地钢强化 · 风沙磨损",
    snow: "冰系强化 · 严寒磨损", storm: "电系强化 · 落雷", fog: "幽灵、恶系强化 · 远程射程 -1",
    gale: "飞行、龙系强化 · 击退更远", aurora: "超能、妖精强化 · 施法返能" };

  // ------------------------------------------------------------------ compile
  function bsearchLast(rows, t, key = 0) {
    let lo = 0, hi = rows.length - 1, ans = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (rows[mid][key] <= t + 1e-9) { ans = mid; lo = mid + 1; } else hi = mid - 1;
    }
    return ans;
  }

  function archetypeOf(unit) {
    if (unit.role === "defense") return "tank";
    if (unit.role === "support") return "support";
    return unit.melee ? "melee" : "ranged";
  }

  function compile(script, packInput, options = {}) {
    const pack = packInput && packInput.clips ? packInput : mergePacks(packInput);
    const style = options.style === "classic" ? "classic" : "pmd";
    const pmd = options.pmd || null;
    const rows = script.arena?.rows || 6, cols = script.arena?.cols || 6;
    const duration = Number(script.clock?.duration) || 0;
    const units = {}, order = [];
    for (const raw of script.units || []) {
      const arche = archetypeOf(raw);
      const archRow = pack.archetypes[arche] || {};
      const speciesRow = pack.species[String(raw.sid)] || {};
      const timing = { ...FALLBACK_TIMING[arche], ...(archRow.timing || {}), ...(speciesRow.timing || {}) };
      const clips = {};
      const parts = {}, partSource = {};
      for (const slot of Object.keys(FALLBACK_SLOTS)) {
        const id = (speciesRow.clips || {})[slot] || (archRow.clips || {})[slot] || FALLBACK_SLOTS[slot];
        clips[slot] = pack.clips[id] || FALLBACK_CLIPS[FALLBACK_SLOTS[slot]];
        clips[slot + "_id"] = pack.clips[id] ? id : FALLBACK_SLOTS[slot];
        // Part deformation: the bound clip's own tracks, else the archetype's.
        const roleId = (archRow.clips || {})[slot];
        const own = clips[slot].parts;
        const role = roleId && pack.clips[roleId] && pack.clips[roleId].parts;
        parts[slot] = own || role || FALLBACK_PARTS[slot] || null;
        partSource[slot] = own ? clips[slot + "_id"] : role ? roleId : null;
      }
      const weight = clamp(Number(timing.weight) || 0.4, 0, 1);
      const offset = (rand("unit", raw.idx, raw.sid) - 0.5) * 2 * (timing.offset_range ?? 0.06);
      const unit = {
        ...raw, arche, timing, clips, parts, partSource, weight, offset,
        phase: rand("phase", raw.idx, raw.sid),
        idlePeriod: (clips.idle.period || timing.idle_period || 1.6) * (0.92 + 0.16 * rand("period", raw.idx)),
        type: (raw.types && raw.types[0]) || "NORMAL",
        positions: (script.positions || {})[raw.idx] || [[0, raw.pos[0], raw.pos[1], "deploy"]],
        states: (script.states || {})[raw.idx] || [[0, raw.max_hp, 0, 0]],
        statuses: [], hits: [], actions: [], numbers: [], death: null, entrance: 0.03 * (order.length % 6) + (raw.team ? 0 : 0.08),
      };
      // PMD frame animation replaces the clip transforms of the single cel:
      // frames already animate, so only physical motion (dash, knockback,
      // entrance) and a subtle hit wobble remain.
      const manifest = style === "pmd" && pmd && pmd.species ? pmd.species[String(raw.sid)] : null;
      if (manifest) {
        unit.pmd = manifest;
        unit.clips = neutralClips(unit.clips);
        unit.parts = {};
        unit.pmdShiny = !!(manifest.shiny_atlas && (raw.shiny || (raw.star || 1) >= 3));
        unit.pmdScale = pmdScaleOf(manifest);
      }
      units[raw.idx] = unit;
      order.push(raw.idx);
    }
    for (const row of script.statuses || []) if (units[row.unit]) units[row.unit].statuses.push(row);
    for (const [t, idx] of script.deaths || []) if (units[idx]) units[idx].death = { t };
    const terrain = script.arena && script.arena.terrain;
    const plan = { script, pack, units, order, rows, cols, duration, actions: [], hits: [], numbers: [], pops: [], style,
      pmd, pmdActions: (pmd && pmd.actions) || DEFAULT_PMD_ACTIONS,
      terrainCells: terrain && Array.isArray(terrain.cells) ? terrain.cells.filter((c) => Array.isArray(c) && c.length >= 2) : [],
      terrainColor: terrainColor(terrain && terrain.id), terrainId: (terrain && terrain.id) || "plain", impacts: [],
      chains: [], decals: [], cameras: [], banners: [], warp: null, weather: script.weather || [[0, null]] };
    const unitAt = (idx, t) => unitFoot(plan, units[idx], t);

    // ---- actions: retime anticipation/recovery around the fixed impact
    const rawActions = (script.actions || []).slice().sort((a, b) => a.impact - b.impact || a.i - b.i);
    for (const raw of rawActions) {
      const actor = units[raw.actor], target = units[raw.target];
      if (!actor || !target) continue;
      const skill = raw.skill || null;
      const targeting = skill?.targeting || "enemy";
      const supportive = raw.kind === "cast" && (targeting === "ally" || targeting === "self" || actor.team === target.team);
      const type = (skill && skill.type) || actor.type;
      const isCast = raw.kind === "cast";
      const arche = actor.arche;
      const melee = !raw.secondary && !raw.terrain && !supportive && !isCast && (actor.melee || arche === "tank" && actor.range <= 1)
        || (isCast && !supportive && actor.melee && raw.actor !== raw.target);
      const slot = melee ? "attack_melee" : isCast ? "cast" : "attack_ranged";
      const recipeId = pickRecipe(pack, { raw, skill, arche, supportive, melee, isCast });
      const family = pickFamily(pack, { type, recipeId, skill, melee, supportive });
      const a = {
        i: raw.i, kind: raw.kind, actor: raw.actor, target: raw.target, secondary: !!raw.secondary, terrain: !!raw.terrain,
        type, skill, supportive, melee, slot, recipe: recipeId, family, isCast, ult: isCast && !!skill?.native,
        damage: raw.damage || 0, eff: raw.eff, impact: raw.impact, tl: { start: raw.start, release: raw.release, end: raw.end },
        from: raw.from, to: raw.to, ko: false, crit: false, weight: actor.weight,
      };
      if (a.secondary || a.terrain) {
        a.start = a.release = a.impact; a.end = a.impact; a.anticipation = 0; a.travel = 0; a.recover = 0;
      } else {
        const from = project(raw.from[0], raw.from[1], rows, cols), to = project(raw.to[0], raw.to[1], rows, cols);
        const dist = Math.hypot(to.x - from.x, to.y - from.y);
        const t = actor.timing;
        let travel;
        if (melee) travel = clamp(Math.max(0, dist - 70) / (t.dash_speed || 900), 0.07, 0.22);
        else if (supportive && targeting === "self") travel = 0.12;
        else if (family === "beam") travel = 0.12 + dist / 4200;
        else if (family === "arc") travel = 0.24 + dist / 1700;
        else if (family === "homing") travel = 0.2 + dist / 1500;
        else if (family === "ground") travel = 0.14 + dist / 1000;
        else if (family === "volley") travel = 0.14 + dist / 1300;
        else travel = 0.1 + dist / 1250;
        travel = clamp(travel, 0.07, 0.48);
        const wf = 1 + 0.7 * (actor.weight - 0.4);
        const jitter = (rand("act", raw.i, raw.actor) - 0.5) * 0.07;
        let anticipation = (isCast ? t.cast_anticipation : t.anticipation) * wf + actor.offset + jitter;
        if (a.ult) anticipation += 0.1;
        let recover = (isCast ? t.cast_recover : t.recover) * (1 + 0.5 * (actor.weight - 0.4)) + actor.offset * 0.6
          + (rand("rec", raw.i) - 0.5) * 0.06 + (melee ? 0.06 : 0);
        anticipation = Math.max(0.08, anticipation);
        recover = Math.max(0.08, recover);
        a.release = a.impact - travel;
        a.start = a.release - anticipation;
        a.end = a.impact + recover;
        a.anticipation = anticipation; a.travel = travel; a.recover = recover; a.dist = dist;
      }
      plan.actions.push(a);
    }
    // per-actor sequencing: never overlap an actor's own windows
    const byActor = {};
    for (const a of plan.actions) if (!a.secondary && !a.terrain) (byActor[a.actor] ||= []).push(a);
    for (const list of Object.values(byActor)) {
      list.sort((x, y) => x.impact - y.impact);
      let prev = null;
      for (const a of list) {
        const unit = units[a.actor];
        const floor = Math.max(0.3 + unit.entrance, prev ? prev.impact + 0.06 : 0);
        if (a.start < floor) {
          a.start = floor;
          if (a.release - a.start < 0.06) { a.release = Math.min(a.impact - 0.04, a.start + 0.06); }
          if (a.release < a.start) a.release = a.start;
        }
        if (prev && prev.end > a.start) prev.end = Math.max(prev.impact + 0.08, a.start);
        a.anticipation = a.release - a.start; a.travel = a.impact - a.release; a.recover = a.end - a.impact;
        prev = a;
      }
      for (const a of list) a.end = Math.min(a.end, unitDeathOr(units[a.actor], Infinity) + 0.01);
    }
    for (const a of plan.actions) unitsOf(units, a.actor)?.actions.push(a);

    // ---- hits / numbers from authoritative state snapshots
    const impactIndex = plan.actions.slice().sort((x, y) => x.impact - y.impact);
    const matchAction = (t, idx) => {
      let best = null;
      for (const a of impactIndex) {
        if (a.impact > t + 0.03) break;
        if (Math.abs(a.impact - t) > 0.03) continue;
        if (a.target === idx) return a;
        if (!best && units[a.actor] && units[a.actor].team !== units[idx].team) best = a;
      }
      return best;
    };
    let seq = 0;
    for (const idx of order) {
      const unit = units[idx];
      const states = unit.states;
      for (let k = 1; k < states.length; k++) {
        const [t, hp, , shield] = states[k], prev = states[k - 1];
        const drop = prev[1] - hp, gain = hp - prev[1], shieldGain = shield - prev[3];
        if (drop > 0) {
          const action = matchAction(t, idx);
          const ratio = drop / Math.max(1, unit.max_hp);
          const hit = { t, unit: idx, amount: drop, ratio, action: action ? action.i : null,
            from: action ? action.actor : null, type: action ? action.type : null, seq: seq++ };
          unit.hits.push(hit); plan.hits.push(hit);
          const eff = action && action.isCast ? Number(action.eff) : 1;
          const crit = ratio >= (pack.vfx.screen.crit?.threshold ?? 0.22);
          if (action && crit) action.crit = true;
          plan.numbers.push({ t, unit: idx, text: String(drop), kind: eff >= 1.5 ? "super" : eff > 0 && eff <= 0.75 ? "weak" : crit ? "crit" : "damage", size: ratio, seq: seq++ });
        } else if (gain > 0 && k > 0 && gain >= Math.max(3, unit.max_hp * 0.03)) {
          plan.numbers.push({ t, unit: idx, text: "+" + gain, kind: "heal", size: gain / unit.max_hp, seq: seq++ });
        }
        if (shieldGain > 0) plan.numbers.push({ t, unit: idx, text: "+" + shieldGain, kind: "shield", size: .1, seq: seq++ });
        else if (shieldGain < 0 && drop <= 0) plan.numbers.push({ t, unit: idx, text: "吸收" + (-shieldGain), kind: "absorb", size: .05, seq: seq++ });
      }
      if (unit.death) {
        const killer = impactIndex.filter((a) => a.target === idx && a.impact <= unit.death.t + 1e-6 && a.impact >= unit.death.t - 0.2).pop();
        unit.death.killer = killer ? killer.i : null;
        if (killer) killer.ko = true;
        unit.death.from = killer ? killer.actor : null;
      }
    }

    // ---- cause-linked outcomes: payload cast_index / action_index name the owning action
    const byIndex = new Map(plan.actions.map((x) => [x.i, x]));
    let oseq = 0;
    for (const a of plan.actions) a.outcomes = [];
    for (const row of script.events || []) {
      const [t, , kind] = row;
      if (!OUTCOME_KINDS.has(kind)) continue;
      const args = row.slice(3);
      const payload = kind === "effect" ? args[3] : args[4];
      const p = payload && typeof payload === "object" ? payload : {};
      const owner = causeOf(plan, byIndex, kind, args, p, t);
      if (!owner) continue;
      const sub = kind === "effect" ? (p.kind || "effect") : String(args[3]);
      if (sub === "expire" || sub === "absorb") continue;
      owner.outcomes.push({ t, kind, sub, key: args[2], src: args[0], tgt: args[1], origin: Number.isInteger(p.origin_idx) ? p.origin_idx : args[0], payload: p, seq: oseq++ });
    }
    buildPops(plan);
    buildChains(plan);
    for (const a of plan.actions) a.pmdAnim = pmdActionAnims(plan, a);
    buildDecals(plan);
    buildWarp(plan);
    buildCameras(plan);
    plan.playbackDuration = duration;
    plan.unitAt = unitAt;
    return plan;
  }
  const unitsOf = (units, idx) => units[idx];
  const TERRAIN_COLORS = { highland: "#e8c98a", mana_spring: "#8fe0ff", brambles: "#7cc95a", sanctum: "#fff2a8", swamp: "#5aa08f", embers: "#ff8a4a" };
  function terrainColor(id) {
    if (!id) return "#e8d890";
    for (const [key, color] of Object.entries(TERRAIN_COLORS)) if (String(id).includes(key)) return color;
    return "#e8d890";
  }
  const unitDeathOr = (unit, fallback) => (unit && unit.death ? unit.death.t : fallback);

  function pickRecipe(pack, { raw, skill, arche, supportive, melee, isCast }) {
    const b = pack.vfx.bindings || {};
    const recipes = pack.vfx.recipes || {};
    const ok = (id) => (id && recipes[id] ? id : null);
    if (skill) {
      const byId = ok((b.skill || {})[skill.id]) || ok((b.skill || {})[skill.arch]);
      if (byId) return byId;
      const byCat = ok((b.category || {})[skill.category]);
      if (byCat && (isCast || !melee)) return byCat;
    }
    if (supportive) return ok((b.archetype || {}).support_cast) || ok("support_channel") || "generic_pop";
    if (isCast) return melee ? ok("combo_flurry") || ok((b.archetype || {}).cast) || "generic_pop" : ok((b.archetype || {}).cast) || "generic_pop";
    if (melee) return ok((b.archetype || {})[arche === "tank" ? "tank" : "melee"]) || "generic_pop";
    return ok((b.archetype || {})[arche === "tank" ? "ranged" : arche]) || ok((b.archetype || {}).ranged) || "generic_pop";
  }
  function pickFamily(pack, { type, recipeId, melee }) {
    if (melee) return "melee";
    const recipe = resolveRecipe(pack, recipeId);
    const layer = recipe.layers.find((l) => l.layer === "projectile");
    if (layer && layer.family && layer.family !== "@type") return layer.family;
    return (pack.vfx.bindings.type_projectile || {})[type] || "straight";
  }

  const OUTCOME_KINDS = new Set(["skill_effect", "combo_effect", "field_effect", "effect", "partner_effect"]);
  function causeOf(plan, byIndex, kind, args, p, t) {
    const direct = byIndex.get(p.cast_index) || byIndex.get(p.action_index) || byIndex.get(p.source_cast_index);
    if (direct) return direct;
    if (kind !== "effect" && kind !== "partner_effect") return null;
    // Bus effects without an index: the action whose impact lands on this
    // instant and involves the effect's source or target.
    let best = null;
    for (const a of plan.actions) {
      if (a.secondary || Math.abs(a.impact - t) > 0.051) continue;
      if (a.actor === args[0] || a.target === args[1] || a.actor === args[1] || a.target === args[0]) { best = a; break; }
    }
    return best;
  }
  const SOURCE_LOOK = {
    order: ["令", "#b8f08a"], quest: ["★", "#ffd86b"], augment: ["✦", "#ffcf7a"], bond: ["◆", "#ffe08a"],
    item: ["◈", "#9fd8ff"], resonance: ["❖", "#8ff0d8"], weather: ["☁", "#cfe6ff"], skill_mod: ["✧", "#f0b8ff"], terrain: ["▦", "#d8e8a8"], depth: ["➜", "#f0f4e8"],
    // arena_v3 keyword layer (docs/78): picks, marks, reactions, axis resonance.
    keyword: ["◆", "#f6c66b"], mark: ["●", "#ff9e6b"], reaction: ["✸", "#ff6bd6"], axis: ["❖", "#8ff0d8"],
  };

  /** Cause-linked choreography: every action's owned outcomes and pops are
   *  staged in order (hop by hop) and followed by the camera when they span
   *  two or more bodies. */
  function buildChains(plan) {
    const popsByCause = new Map();
    for (const pop of plan.pops) if (pop.cause != null) (popsByCause.get(pop.cause) || popsByCause.set(pop.cause, []).get(pop.cause)).push(pop);
    for (const a of plan.actions) {
      const pops = popsByCause.get(a.i) || [];
      if (!a.outcomes.length && !pops.length) continue;
      const beats = [];
      const outs = a.outcomes.slice().sort((x, y) => x.t - y.t || x.seq - y.seq);
      const seen = new Map();
      let k = 0;
      for (const o of outs) {
        const key = o.tgt + ":" + o.sub;
        if (!seen.has(key)) { seen.set(key, Math.min(0.66, k * 0.12)); k++; }
        o.delay = seen.get(key);
        beats.push({ t: o.t + o.delay, unit: o.tgt, from: plan.units[o.origin] ? o.origin : a.actor, color: SUB_COLOR[o.sub] || "#ffe2a8" });
      }
      for (const pop of pops) {
        const match = outs.find((o) => o.tgt === pop.unit && Math.abs(o.t - pop.t) < 0.06);
        pop.delay = match ? match.delay : Math.min(0.66, (k++) * 0.12);
      }
      a.lastOutcome = Math.max(0, ...outs.map((o) => o.t + o.delay));
      const units = [...new Set([a.target, ...beats.map((b) => b.unit)].filter((u) => plan.units[u]))];
      if (beats.length >= 1 && units.length >= 2 && !a.secondary) {
        beats.sort((x, y) => x.t - y.t);
        plan.chains.push({ t0: a.impact, t1: beats[beats.length - 1].t + 0.45, beats: [{ t: a.impact, unit: a.target, from: a.actor, color: "#fff2c8" }, ...beats], units, cause: a.i, cast: a.isCast });
      }
    }
    plan.chains.sort((x, y) => x.t0 - y.t0);
    // lanes after staging so simultaneous labels never overprint
    const lastByUnit = {};
    for (const pp of plan.pops.slice().sort((x, y) => (x.t + (x.delay || 0)) - (y.t + (y.delay || 0)))) {
      const at = pp.t + (pp.delay || 0);
      const prev = lastByUnit[pp.unit];
      pp.lane = prev && at - prev.at < 0.5 ? (prev.lane + 1) % 3 : 0;
      lastByUnit[pp.unit] = { at, lane: pp.lane };
    }
  }
  const SUB_COLOR = { side_hit: "#ffd9a0", chain: "#fff27a", heal: "#8dff9a", guard: "#9fe2ff", shield: "#9fe2ff", energy: "#ffe066",
    energy_drain: "#d6a4ff", drain: "#d6a4ff", knockback: "#f0e0c0", pull: "#f0e0c0", root: "#9fe07a", taunt: "#ff9a6a", cleanse: "#f4fff0" };

  function buildPops(plan) {
    const { units, script } = plan;
    const trait = {};
    for (const u of script.units || []) if (u.trait) trait[u.trait.id] = u.trait.name;
    const known = new Set(plan.actions.map((a) => a.i));
    const causeId = (payload) => {
      if (!payload || typeof payload !== "object") return null;
      for (const key of ["cast_index", "action_index", "source_cast_index"]) if (known.has(payload[key])) return payload[key];
      return null;
    };
    for (const row of script.events || []) {
      const [t, , kind] = row;
      const args = row.slice(3);
      let pop = null;
      if (kind === "skill_effect" || kind === "combo_effect" || kind === "field_effect") {
        const [src, tgt, key, sub, payload] = args;
        if (sub === "expire" || sub === "absorb" || sub === "side_hit" || sub === "heal" && kind === "skill_effect") {
          if (sub === "side_hit") plan.pops.push({ t, unit: tgt, from: src, text: "", kind: "ring", glyph: "", color: "#ffd9a0", seq: plan.pops.length, cause: causeId(payload) });
          continue;
        }
        if (key === "arena_weather") continue;
        let text = KEY_LABEL[key] || (String(key).startsWith("trait_") ? trait[key] : null);
        const subText = SUB_LABEL[sub];
        if (kind === "skill_effect") text = subText || null;
        else if (text && subText && !KEY_LABEL[key]) text = text + "·" + subText;
        else if (!text) text = subText || null;
        if (!text) continue;
        const color = kind === "combo_effect" ? (String(key).startsWith("bond") ? "#ffe08a" : String(key).startsWith("element") ? "#9fe8ff" : "#ffc98a") : "#f2f0d8";
        pop = { t, unit: tgt != null ? tgt : src, from: src, text, kind: kind === "combo_effect" ? "combo" : "skill", glyph: kind === "combo_effect" ? "◆" : "", color, payload,
          cause: causeId(payload) };
      } else if (kind === "partner_effect") {
        const [src, tgt, partner, effect] = args;
        pop = { t, unit: tgt, from: src, text: "搭档·" + (SUB_LABEL[effect] || effect || ""), kind: "combo", glyph: "◆", color: "#ffe08a", cause: causeId(args[4]) };
      } else if (kind === "tactical_effect") {
        const [src, tgt, effect] = args;
        if (/^weather/.test(effect)) continue;
        pop = { t, unit: tgt, from: src, text: KEY_LABEL[effect] || SUB_LABEL[effect] || "战术", kind: "combo", glyph: "◇", color: "#c8f0a8", cause: causeId(args[3]) };
      } else if (kind === "miss") {
        pop = { t, unit: args[1], from: args[0], text: "闪避", kind: "miss", glyph: "", color: "#d8e0e8" };
      } else if (kind === "sash") {
        pop = { t, unit: args[0], text: "气势披带", kind: "combo", glyph: "✦", color: "#ffd86b" };
      } else if (kind === "status" && args[2] === "apply") {
        const name = args[1] === "para" ? "paralysis" : args[1];
        const look = STATUS_LOOK[name];
        pop = { t, unit: args[0], text: look ? statusName(name) : String(name), kind: "status", glyph: look ? look[0] : "", color: look ? look[1] : "#ddd" };
      } else if (kind === "effect") {
        const [src, tgt, effectId, payload] = args;
        const p = payload && typeof payload === "object" ? payload : {};
        const look = SOURCE_LOOK[p.source] && p.kind !== "move" ? [SOURCE_LOOK[p.source][0], (EFFECT_KIND[p.kind] || SOURCE_LOOK[p.source])[1]] : EFFECT_KIND[p.kind] || ["✧", "#f4eecb"];
        const value = p.value != null && p.value !== "" && p.value !== 0 && p.kind !== "move" ? " " + (typeof p.value === "number" && p.value > 0 && ["heal", "shield", "energy"].includes(p.kind) ? "+" : "") + p.value : "";
        // source/target may be -1 for team-wide effects (冲锋号, 先锋壁垒 …):
        // those pop once over the whole team instead of a single body.
        const unit = units[tgt] ? tgt : units[src] ? src : null;
        const team = unit == null && (p.team === 0 || p.team === 1) ? p.team : null;
        // Weather changes are announced by the weather banner, not by a pop over one body.
        if (p.source === "weather" && /^天气转为/.test(p.label || "")) continue;
        pop = { t, unit, team, from: units[src] ? src : null, text: (p.label || humanize(effectId)) + value, kind: team != null ? "team" : "effect",
          glyph: look[0], color: look[1], camera: p.camera === "focus", source: p.source || null, cause: causeId(p), bolt: !!p.bolt };
      } else if (!KNOWN_KINDS.has(kind)) {
        // Unknown future event: a small generic pop on its target or source.
        const src = Number.isInteger(args[0]) && units[args[0]] ? args[0] : null;
        const tgt = Number.isInteger(args[1]) && units[args[1]] ? args[1] : src;
        if (tgt == null) continue;
        pop = { t, unit: tgt, from: src, text: humanize(kind), kind: "unknown", glyph: "✧", color: "#e8e4c8" };
      }
      if (pop && (units[pop.unit] || pop.team != null)) { pop.seq = plan.pops.length; plan.pops.push(pop); }
    }
    // Same-instant packets on one unit (side hits, multi-state rows) read as
    // one number; the strongest effectiveness wins the colour.
    const rank = { super: 4, crit: 3, damage: 2, weak: 1 };
    const merged = [];
    for (const n of plan.numbers.sort((a, b) => a.t - b.t || a.seq - b.seq)) {
      const prev = merged.find((m) => m.unit === n.unit && Math.abs(m.t - n.t) < 0.03 && (m.kind in rank) === (n.kind in rank) && m.kind !== "absorb" && n.kind !== "absorb" && m.kind !== "shield" && n.kind !== "shield");
      if (prev && n.kind in rank) {
        prev.text = String(Number(prev.text) + Number(n.text)); prev.size += n.size;
        if (rank[n.kind] > rank[prev.kind]) prev.kind = n.kind;
      } else if (prev && n.kind === "heal") {
        prev.text = "+" + (Number(prev.text.slice(1)) + Number(n.text.slice(1)));
      } else merged.push(n);
    }
    plan.numbers = merged;
    // de-duplicate repeated labels on one unit within a short window
    const seenLabel = {};
    plan.pops = plan.pops.filter((p) => {
      const key = p.unit + ":" + p.text;
      if (p.kind !== "ring" && seenLabel[key] != null && p.t - seenLabel[key] < 0.6) return false;
      seenLabel[key] = p.t;
      return true;
    });
    const numLast = {};
    for (const n of plan.numbers) {
      const prev = numLast[n.unit];
      n.lane = prev && n.t - prev.t < 0.45 ? (prev.lane + 1) % 4 : 0;
      numLast[n.unit] = n;
    }
  }
  const statusName = (k) => ({ burn: "灼伤", poison: "中毒", paralysis: "麻痹", freeze: "冰冻", sleep: "睡眠", flinch: "畏缩" }[k] || STATUS_LOOK[k]?.[0] || k);
  const humanize = (s) => String(s || "效果").replace(/^arena_|^trait_|^bond_/, "").replace(/_/g, " ").slice(0, 14);

  function buildDecals(plan) {
    // Fields placed by skills (rock spikes, roots, terrain) stay on the ground
    // until their authoritative expiry event.
    const open = [];
    for (const row of plan.script.events || []) {
      const [t, , kind] = row;
      if (kind !== "field_effect") continue;
      const [src, tgt, key, sub, payload] = row.slice(3);
      const cells = (payload && Array.isArray(payload.cells) && payload.cells.length) ? payload.cells
        : payload && Array.isArray(payload.target_pos) ? [payload.target_pos] : [];
      if (sub === "expire" || sub === "remove" || sub === "clear") {
        if (key === "rock_wall") {
          // walls carry a duration but can break early: close the one standing on that cell
          for (const cell of cells) for (const d of open) if (d.key === key && d.cell[0] === cell[0] && d.cell[1] === cell[1] && (d.end == null || d.end > t)) d.end = t;
          continue;
        }
        for (const d of open) if (d.key === key && d.end == null && (tgt == null || d.unit === tgt || !d.unit)) d.end = t;
        continue;
      }
      const owner = plan.units[src];
      const type = /rock|spike|stone/.test(key) ? "ROCK" : /root|vine|grass/.test(key) ? "GRASS" : owner ? owner.type : "NORMAL";
      const shape = key === "rock_wall" ? "pillar" : type === "ROCK" ? "spikes" : type === "GRASS" ? "vines" : type === "POISON" ? "puddle" : "ring_decal";
      for (const cell of cells) {
        const d = { t, key, unit: tgt, cell, type, shape, end: null, seed: hash(key, t, cell[0], cell[1]) };
        if (payload && typeof payload.duration === "number") d.end = t + payload.duration;
        open.push(d);
      }
    }
    for (const d of open) if (d.end == null || d.end > plan.duration) d.end = plan.duration;
    plan.decals = open;
    const specs = plan.script.moments || {}, seen = new Map();
    plan.moments = [];
    for (const row of plan.script.events || []) {
      if (row[2] !== "effect" || !specs[row[5]]) continue;
      const last = seen.get(row[5]);
      if (last != null && row[0] - last < 0.2) continue;      // one visual per burst of identical events
      seen.set(row[5], row[0]);
      const spec = specs[row[5]];
      const fxList = Array.isArray(spec.fx_recipes)
        ? spec.fx_recipes.filter(Boolean)
        : spec.fx ? [spec.fx] : [];
      plan.moments.push({
        t: row[0], src: row[3], tgt: row[4], tpl: spec.template, color: spec.color, kind: spec.kind,
        fx: spec.fx || fxList[0] || null,
        fx_recipes: fxList,
        effect_fx: Array.isArray(spec.effect_fx) ? spec.effect_fx : [],
        name: spec.name || "",
      });
    }
    plan.impacts = (plan.script.events || []).filter((row) => row[2] === "effect" && typeof row[5] === "string" && row[5].startsWith("engine_collision"))
      .map((row) => ({ t: row[0], unit: row[4], wall: row[5] === "engine_collision_wall" }));
  }

  /** Global warp: playback -> simulation time. Dwells (hitstop) and slow-mo
   *  windows are paid for by a bounded speed-up elsewhere; total length equals
   *  the timeline duration so the seek bar and team telemetry stay aligned. */
  function buildWarp(plan) {
    const screen = plan.pack.vfx.screen;
    const D = plan.duration;
    const candidates = [];
    const seenUlt = new Set();
    for (const a of plan.actions) {
      if (a.secondary) continue;
      if (a.ko) candidates.push({ at: a.impact, dwell: screen.ko?.hitstop ?? 0.1, slow: 0, prio: 3, kind: "ko", action: a.i });
      else if (a.ult && !seenUlt.has(a.actor)) {
        seenUlt.add(a.actor);
        candidates.push({ at: a.impact, dwell: screen.ult?.hitstop ?? 0.1, slow: screen.ult?.slowmo_s ?? 0.3, rate: screen.ult?.slowmo ?? 0.45, prio: 2, kind: "ult", action: a.i });
      } else if (a.crit || a.ult) candidates.push({ at: a.impact, dwell: screen.crit?.hitstop ?? 0.066, slow: 0, prio: 1, kind: "crit", action: a.i });
    }
    const maxSlope = 1.08;
    const budget = D > 0 ? D * (1 - 1 / maxSlope) : 0;
    candidates.sort((x, y) => y.prio - x.prio || x.at - y.at);
    const chosen = [];
    let used = 0;
    for (const c of candidates) {
      if (c.at < 0.5 || c.at > D - 0.3) continue;
      if (chosen.some((o) => Math.abs(o.at - c.at) < 0.35)) continue;
      const cost = c.dwell + (c.slow ? c.slow / c.rate - c.slow : 0);
      if (used + cost > budget) continue;
      used += cost;
      chosen.push(c);
    }
    chosen.sort((x, y) => x.at - y.at);
    plan.hitstops = chosen;
    // Fast-forward elsewhere so the total playback length equals D exactly.
    const slowSim = chosen.reduce((sum, c) => sum + (c.slow || 0), 0);
    const slowPlay = chosen.reduce((sum, c) => sum + (c.slow ? c.slow / c.rate : 0) + c.dwell, 0);
    const slope = chosen.length ? (D - slowSim) / Math.max(1e-6, D - slowPlay) : 1;
    // segments [p0, s0, rate]: playback p maps to s0 + (p - p0) * rate
    const segs = [];
    let p = 0, s = 0;
    const run = (until, rate) => {
      if (until <= s + 1e-9) return;
      segs.push([p, s, rate]);
      p += (until - s) / rate; s = until;
    };
    for (const c of chosen) {
      if (c.slow) run(c.at - c.slow, slope);
      if (c.slow) { run(c.at, c.rate); }
      else run(c.at, slope);
      segs.push([p, s, 0]);
      c.p0 = p; c.p1 = p + c.dwell;
      p += c.dwell;
    }
    segs.push([p, s, slope]);
    plan.warp = segs;
  }
  function toSim(plan, p) {
    const segs = plan.warp;
    if (!segs || segs.length < 2) return clamp(p, 0, plan.duration);
    let lo = 0, hi = segs.length - 1, idx = 0;
    while (lo <= hi) { const m = (lo + hi) >> 1; if (segs[m][0] <= p) { idx = m; lo = m + 1; } else hi = m - 1; }
    const [p0, s0, rate] = segs[idx];
    return clamp(s0 + (p - p0) * rate, 0, plan.duration);
  }
  function toPlayback(plan, s) {
    const segs = plan.warp;
    if (!segs || segs.length < 2) return s;
    let ans = segs[0];
    for (const seg of segs) { if (seg[1] <= s + 1e-9 && seg[2] > 0) ans = seg; else if (seg[1] > s) break; }
    return ans[0] + (s - ans[1]) / (ans[2] || 1);
  }

  function buildCameras(plan) {
    const screen = plan.pack.vfx.screen;
    const cams = [];
    const ultSeen = new Set();
    for (const a of plan.actions) {
      if (a.secondary || a.terrain) continue;
      if (a.ult) {
        const last = plan.banners[plan.banners.length - 1];
        const gap = last ? a.start - last.t : 99;
        const banner = (!ultSeen.has(a.actor) && gap > 1.2) || gap > 4.5;
        ultSeen.add(a.actor);
        const star3 = (plan.units[a.actor].star || 1) >= 3;
        if (banner) plan.banners.push({ t: a.start, unit: a.actor, name: a.skill?.name || "", type: a.type, team: plan.units[a.actor].team, dur: screen.ult?.banner_s ?? 0.9, star: plan.units[a.actor].star || 1 });
        cams.push({ t0: a.start, t1: a.impact + 0.3, kind: "ult", prio: 2, focus: [a.actor, a.target], zoom: (banner ? (screen.ult?.zoom ?? 1.08) : 1.04) * (star3 ? 1.04 : 1), dim: banner ? (screen.ult?.dim ?? 0.4) : 0.22, dimFrom: a.release - 0.12, dimTo: a.impact + 0.22 });
      }
      if (a.ko) {
        const d = plan.units[a.target].death;
        cams.push({ t0: a.impact - 0.12, t1: (d ? d.t : a.impact) + (screen.ko?.zoom_s ?? 0.55), kind: "ko", prio: 3, focus: [a.target], zoom: screen.ko?.zoom ?? 1.05, dim: screen.ko?.dim ?? 0.25, dimFrom: a.impact - 0.05, dimTo: a.impact + 0.4 });
      }
    }
    for (const c of plan.chains) if (c.beats.length >= 3 || c.cast) cams.push({ t0: c.t0 - 0.05, t1: c.t1, kind: "chain", prio: 1, focus: c.units, beats: c.beats, zoom: 1.035, dim: 0 });
    for (const p of plan.pops) if (p.camera) {
      const focus = p.team != null ? plan.order.filter((i) => plan.units[i].team === p.team) : [p.unit];
      cams.push({ t0: p.t - 0.05, t1: p.t + 0.6, kind: "focus", prio: 1, focus, zoom: p.team != null ? 1.03 : 1.06, dim: 0 });
    }
    plan.cameras = cams.sort((x, y) => x.t0 - y.t0);
  }

  // --------------------------------------------------------------- unit state
  function unitFoot(plan, unit, s) {
    const pos = unit.positions;
    const i = Math.max(0, bsearchLast(pos, s));
    const cur = pos[i];
    let col = cur[1], row = cur[2], moving = 0, how = cur[3], hidden = false;
    if (i > 0) {
      const prev = pos[i - 1];
      if (how === "blink") {
        const b = cur[4] || {};
        // the timeline emits the blink at landing; it vanished at departure
        if (s < cur[0] + 0.12) { const k = (s - cur[0]) / 0.12; moving = 1 - k; }
      } else {
        const dur = how === "forced" ? 0.2 : MOVE_TIME;
        const k = (s - cur[0]) / dur;
        if (k < 1) {
          const e = how === "forced" ? ease("easeOutCubic", k) : ease("easeInOutQuad", k);
          col = lerp(prev[1], cur[1], e); row = lerp(prev[2], cur[2], e); moving = how === "forced" ? 0 : Math.sin(Math.PI * k);
        }
      }
    }
    // blink departure: the next blink record makes the body vanish early
    const next = pos[i + 1];
    if (next && next[3] === "blink" && next[4] && s >= next[4].departure && s < next[0]) hidden = true;
    const p = project(col, row, plan.rows, plan.cols);
    p.moving = moving; p.how = how; p.hidden = hidden; p.col = col; p.row = row;
    return p;
  }
  function stateAt(unit, s) {
    const i = Math.max(0, bsearchLast(unit.states, s));
    const cur = unit.states[i];
    const prev = unit.states[Math.max(0, i - 1)];
    const age = s - cur[0];
    // chip: displayed health trails the authoritative value for a beat
    const chip = i > 0 && prev[1] > cur[1] && age < 0.55 ? lerp(prev[1], cur[1], ease("easeInQuad", clamp01((age - 0.15) / 0.4))) : cur[1];
    return { hp: cur[1], chip, energy: cur[2], shield: cur[3] };
  }
  function activeStatuses(unit, s) {
    const out = [];
    for (const st of unit.statuses) if (st.start <= s && s < st.end) out.push(st.kind);
    return out;
  }
  const PART_FIELDS = ["lean", "head_x", "head_y", "belly", "wobble"];
  const ZERO_PARTS = () => ({ lean: 0, head_x: 0, head_y: 0, belly: 0, wobble: 0 });
  /** Part keys: [at, lean, head_x, head_y, belly, wobble, ease] (source px / %). */
  function sampleParts(keys, progress) {
    const out = ZERO_PARTS();
    if (!keys || !keys.length) return out;
    let a = keys[0], b = keys[0], mix = 0;
    if (progress >= keys[keys.length - 1][0]) a = b = keys[keys.length - 1];
    else if (progress > keys[0][0]) {
      for (let i = 0; i < keys.length - 1; i++) {
        if (keys[i][0] <= progress && progress < keys[i + 1][0]) { a = keys[i]; b = keys[i + 1]; mix = ease(a[6] || "linear", (progress - a[0]) / (b[0] - a[0])); break; }
      }
    }
    PART_FIELDS.forEach((f, i) => { out[f] = lerp(a[i + 1], b[i + 1], mix); });
    return out;
  }
  function addParts(acc, part, w = 1) { for (const f of PART_FIELDS) acc[f] += (part[f] || 0) * w; return acc; }
  function unitParts(unit, slot, phase, k) {
    const track = unit.parts && unit.parts[slot] && unit.parts[slot][phase];
    return sampleParts(track, clamp01(k));
  }

  function clipPhase(clip, phase, k) {
    const keys = clip && clip.phases && clip.phases[phase];
    return keys ? sampleTrack(keys, clamp01(k)) : sampleTrack(null, 0);
  }

  /** Pose of one unit at sim time s: idle loop + action clip + dash + hits. */
  function unitPose(plan, unit, s, p) {
    const foot = unitFoot(plan, unit, s);
    const pose = { dx: 0, dy: 0, angle: 0, sx: 1, sy: 1, visible: 1 };
    const statuses = activeStatuses(unit, s);
    const frozen = statuses.includes("freeze");
    const asleep = statuses.includes("sleep");
    let facing = foot.x < W / 2 ? 1 : -1;
    let dash = null, acting = null, flash = 0, alpha = 1, dissolve = 0, ghosts = 0, glow = 0;
    const parts = ZERO_PARTS();
    let phaseName = null, phaseK = 0;
    // entrance drop
    const entry = (s - unit.entrance) / ENTRANCE;
    if (entry < 1) {
      const k = clamp01(entry);
      pose.dy -= (1 - ease("easeOutBounce", k)) * 34;
      alpha = clamp01(k * 3);
      if (k > 0.55 && k < 0.8) { pose.sx *= 1.12; pose.sy *= 0.9; }
    }
    // idle (breathing with per-unit phase); slows when asleep, stops when frozen
    const idleS = frozen ? Math.min(s, statusStart(unit, "freeze", s)) : s;
    const period = unit.idlePeriod * (asleep ? 1.8 : 1);
    const idleK = (((idleS / period) + unit.phase) % 1 + 1) % 1;
    let idleWeight = 1;
    // action
    for (const a of unit.actions) {
      if (a.secondary || a.terrain || s < a.start || s > a.end) continue;
      acting = a; break;
    }
    if (acting && !frozen) {
      const a = acting;
      idleWeight = 0.25;
      const tgt = plan.units[a.target];
      const tf = tgt ? unitFoot(plan, tgt, Math.min(s, a.impact)) : foot;
      if (Math.abs(tf.x - foot.x) > 4) facing = tf.x > foot.x ? 1 : -1;
      const clip = unit.clips[a.slot];
      let part;
      if (s < a.release) [phaseName, phaseK] = ["anticipation", (s - a.start) / Math.max(1e-3, a.release - a.start)];
      else if (a.melee) {
        const contactHold = Math.min(0.07, a.recover * 0.4);
        if (s < a.impact) [phaseName, phaseK] = ["dash", (s - a.release) / Math.max(1e-3, a.impact - a.release)];
        else if (s < a.impact + contactHold) [phaseName, phaseK] = ["contact", (s - a.impact) / contactHold * 0.5];
        else [phaseName, phaseK] = ["recover", (s - a.impact - contactHold) / Math.max(1e-3, a.end - a.impact - contactHold)];
        // physical dash to contact and back
        const dir = { x: tf.x - foot.x, y: tf.y - foot.y };
        const len = Math.hypot(dir.x, dir.y) || 1;
        const reach = Math.max(0, len - 58 * foot.scale);
        let k = 0;
        if (s >= a.release && s < a.impact) k = ease("easeInQuad", (s - a.release) / Math.max(1e-3, a.impact - a.release));
        else if (s >= a.impact && s < a.impact + contactHold) k = 1;
        else if (s >= a.impact + contactHold) k = 1 - ease("easeInOutCubic", (s - a.impact - contactHold) / Math.max(1e-3, a.end - a.impact - contactHold));
        dash = { x: dir.x / len * reach * k, y: dir.y / len * reach * k - Math.sin(Math.PI * k) * (unit.arche === "tank" ? 18 : 8) * (s < a.impact ? 1 : 0) };
        ghosts = s >= a.release && s < a.impact + 0.04 ? 1 : 0;
      } else if (s < a.impact) {
        const span = a.impact - a.release;
        [phaseName, phaseK] = ["release", (s - a.release) / Math.max(1e-3, Math.min(span, 0.3)) * 0.6];
      } else [phaseName, phaseK] = ["recover", (s - a.impact) / Math.max(1e-3, a.end - a.impact)];
      part = clipPhase(clip, phaseName, phaseK);
      addParts(parts, unitParts(unit, a.slot, phaseName, phaseK));
      if (s < a.release && a.isCast) glow = clamp01((s - a.start) / Math.max(1e-3, a.release - a.start));
      const k = foot.scale * SPRITE_SCALE * 0.55;
      const dirX = Math.abs(tf.x - foot.x) > 4 ? Math.sign(tf.x - foot.x) : facing;
      pose.dx += part.dx * k * dirX; pose.dy += part.dy * k;
      pose.angle += part.angle * dirX; pose.sx *= part.sx; pose.sy *= part.sy;
    }
    const idle = clipPhase(unit.clips.idle, "loop", idleK);
    addParts(parts, unitParts(unit, "idle", "loop", idleK), idleWeight);
    pose.dx += idle.dx * idleWeight * foot.scale * SPRITE_SCALE * 0.55;
    pose.dy += idle.dy * idleWeight * foot.scale * SPRITE_SCALE * 0.55;
    pose.angle += idle.angle * idleWeight;
    pose.sx *= 1 + (idle.sx - 1) * idleWeight; pose.sy *= 1 + (idle.sy - 1) * idleWeight;
    // walking hop
    if (foot.moving > 0 && !frozen) {
      const w = clipPhase(unit.clips.walk, "loop", (s / (unit.clips.walk.period || 0.36)) % 1);
      pose.dy += w.dy * foot.scale * 1.4; pose.angle += w.angle; pose.sx *= w.sx; pose.sy *= w.sy;
    }
    // hits: recoil + knockback away from the source + white flash
    for (const h of unit.hits) {
      const age = s - h.t;
      if (age < 0 || age > 0.42) continue;
      const clip = unit.clips.hit;
      const r = clipPhase(clip, "react", age / 0.42);
      let away = { x: 0, y: 0 };
      if (h.from != null && plan.units[h.from]) {
        const src = unitFoot(plan, plan.units[h.from], h.t);
        const dx = foot.x - src.x, dy = foot.y - src.y, len = Math.hypot(dx, dy) || 1;
        away = { x: dx / len, y: dy / len };
      }
      const push = (6 + 6 * clamp01(h.ratio * 4)) * (unit.weight > 0.7 ? 0.7 : 1);
      const kk = age < 0.07 ? ease("easeOutExpo", age / 0.07) : 1 - ease("easeInOutQuad", (age - 0.07) / 0.35);
      pose.dx += away.x * push * kk - r.dx * 0; pose.dy += away.y * push * kk * 0.6;
      pose.angle += r.angle * (away.x >= 0 ? 1 : -1);
      pose.sx *= r.sx; pose.sy *= r.sy;
      // Hit reaction deforms the body: head snaps back, a wobble rings out.
      const hp = unitParts(unit, "hit", "react", age / 0.42);
      addParts(parts, hp, 1 + clamp01(h.ratio * 3));
      parts.wobble += (2 + 6 * clamp01(h.ratio * 4)) * (1 - age / 0.42);
      flash = Math.max(flash, age < 0.09 ? 1 - age / 0.09 * 0.4 : age < 0.14 ? 0.35 : 0);
      if (statuses.includes("paralysis")) pose.dx += Math.sin(s * 90) * 1.5;
    }
    if (statuses.includes("paralysis") && rand("para", unit.idx, Math.floor(s * 6)) < 0.25) pose.dx += Math.sin(s * 120) * 2.2;
    // KO
    if (unit.death && s >= unit.death.t) {
      const k = (s - unit.death.t) / DEATH_TIME;
      const ko = clipPhase(unit.clips.ko, "fall", k);
      addParts(parts, unitParts(unit, "ko", "fall", k));
      pose.dx += ko.dx * foot.scale * SPRITE_SCALE * 0.55 * facing * -1;
      pose.dy += ko.dy * foot.scale * SPRITE_SCALE * 0.55;
      pose.angle += ko.angle * facing * -1; pose.sx *= ko.sx; pose.sy *= ko.sy;
      flash = Math.max(flash, k < 0.18 ? 1 : 0);
      dissolve = clamp01((k - 0.35) / 0.65);
      alpha *= 1 - ease("easeInQuad", clamp01((k - 0.55) / 0.45));
    }
    // victory hop after the result
    const result = plan.script.result;
    if (result && result.winner === unit.team && s > (result.t || plan.duration) - 0.6 && !unit.death) {
      const v = clipPhase(unit.clips.victory, "loop", ((s + unit.phase) / (unit.clips.victory.period || .6)) % 1);
      pose.dy += v.dy * foot.scale * 1.5; pose.sx *= v.sx; pose.sy *= v.sy;
    }
    if (foot.hidden) alpha = 0;
    if (foot.how === "blink" && foot.moving > 0) { alpha *= 1 - foot.moving * 0.6; pose.sx *= 1 - foot.moving * 0.4; pose.sy *= 1 + foot.moving * 0.5; }
    // Displayed size keeps relative body size but lifts tiny cels toward the
    // common read size: content 24 px -> ~0.75, 56 px -> 1.0 of the base.
    const box = plan.boxes && plan.boxes[unit.sprite];
    const content = box ? Math.max(box.w, box.h) : 48;
    const size = (30 + 0.5 * Math.min(64, content)) * SPRITE_SCALE * foot.scale * (1 + 0.05 * ((unit.star || 1) - 1));
    if (frozen) { parts.wobble = 0; parts.head_y = 0; }
    parts.phase = s * 22 + unit.phase * 6;
    const out = { foot, pose, facing, dash, acting, flash, alpha, dissolve, ghosts, glow, statuses, frozen, size, parts, phaseName };
    if (unit.pmd) {
      out.pmd = pmdFrame(plan, unit, s, out);
      out.size = out.pmd.bodyHeight;
      parts.wobble *= 0.35;
      for (const f of ["lean", "head_x", "head_y", "belly"]) parts[f] = 0;
    }
    return out;
  }
  const roundParts = (parts) => {
    const out = {};
    for (const f of [...PART_FIELDS, "phase"]) out[f] = Math.round((parts[f] || 0) * 100) / 100;
    return out;
  };
  function statusStart(unit, kind, s) {
    for (const st of unit.statuses) if (st.kind === kind && st.start <= s && s < st.end) return st.start;
    return s;
  }
  function bodyCenter(plan, unit, s, lift = 0.5, marker = null) {
    const b = unitPose(plan, unit, s);
    const x = b.foot.x + b.pose.dx + (b.dash ? b.dash.x : 0);
    const y = b.foot.y + b.pose.dy + (b.dash ? b.dash.y : 0) - b.size * lift;
    if (b.pmd) {
      // Offsets sheet markers: head = projectile origin, center = hit point.
      const point = pmdPoint(plan, b.pmd, marker || (lift >= 0.8 ? "head" : "center"));
      if (point && lift < 0.9) return { x: x + point[0], y: y + b.size * lift + point[1], size: b.size, scale: b.foot.scale };
    }
    return { x, y, size: b.size, scale: b.foot.scale };
  }

  // ------------------------------------------------------------------ PMD
  /** Default action mapping; assets/pmd/actions.json overrides it (docs/60). */
  const DEFAULT_PMD_ACTIONS = {
    basic: { melee: ["Attack", "Strike", "Swing"], ranged: ["Shoot", "Attack"], tank: ["Attack", "Swing", "Strike"], support: ["Shoot", "Attack"] },
    cast: { windup: "Charge", default: ["Attack", "Shoot"], support: ["Rotate", "Hop", "Charge"], by_category: {} },
    hit: "Hurt", stun: "Sleep", stun_statuses: ["sleep"], ko: ["Faint", "Hurt"], idle: "Idle", walk: "Walk", knockback: "Hurt", victory: ["Hop", "Idle"],
    species: {}, scale: 2.5,
  };
  const PMD_OCT_TO_DIR = [2, 1, 0, 7, 6, 5, 4, 3];   // screen octant (0 = right, clockwise) -> PMD row
  function neutralClips(clips) {
    const out = {};
    for (const [key, value] of Object.entries(clips)) {
      out[key] = typeof value === "object" && value ? { slot: value.slot, period: value.period, phases: {} } : value;
    }
    return out;
  }
  function pmdScaleOf(manifest) {
    const idle = manifest.anims.Idle || manifest.anims.Walk || Object.values(manifest.anims)[0];
    const dir = idle.dirs["0"] || Object.values(idle.dirs)[0];
    return { bodyHeight: dir.anchor[0] ? dir.anchor[0][1] : idle.tile[1] };
  }
  function pmdHas(unit, name) { return !!(unit.pmd && unit.pmd.anims[name]); }
  function pmdPick(plan, unit, list, salt) {
    const options = (Array.isArray(list) ? list : [list]).filter((name) => pmdHas(unit, name));
    if (!options.length) return null;
    return options[hash(salt, unit.sid) % options.length];
  }
  /** Main anim (+ optional windup anim) of one action, from the data mapping. */
  function pmdActionAnims(plan, a) {
    const unit = plan.units[a.actor];
    if (!unit || !unit.pmd) return null;
    const map = plan.pmdActions;
    const override = (map.species || {})[String(unit.sid)] || {};
    if (a.isCast) {
      const category = a.skill && a.skill.category;
      const list = override.cast || (a.supportive ? map.cast.support : (map.cast.by_category || {})[category]) || map.cast.default;
      const main = pmdPick(plan, unit, list, "cast" + (category || "")) || pmdPick(plan, unit, map.cast.default, "cast");
      const windup = pmdHas(unit, override.windup || map.cast.windup) ? (override.windup || map.cast.windup) : null;
      return { main, windup };
    }
    const kind = a.melee ? (unit.arche === "tank" ? "tank" : "melee") : unit.arche === "support" ? "support" : "ranged";
    const list = override["basic_" + kind] || override.basic || map.basic[kind] || map.basic.melee;
    return { main: pmdPick(plan, unit, list, "basic" + kind) || pmdPick(plan, unit, ["Attack"], "basic"), windup: null };
  }
  const ticks = (anim) => anim.durations.reduce((sum, d) => sum + d, 0);
  function loopFrame(anim, t) {
    const total = ticks(anim);
    let tick = ((Math.floor(t * 60) % total) + total) % total;
    for (let i = 0; i < anim.durations.length; i++) { tick -= anim.durations[i]; if (tick < 0) return i; }
    return 0;
  }
  function holdFrame(anim, t) {
    let tick = Math.floor(t * 60);
    for (let i = 0; i < anim.durations.length; i++) { tick -= anim.durations[i]; if (tick < 0) return i; }
    return anim.durations.length - 1;
  }
  /** Frame inside [from, to) of a segment of frames, warped to fill [t0, t1). */
  function segmentFrame(anim, from, to, t0, t1, s) {
    if (to <= from) return Math.min(from, anim.durations.length - 1);
    const weights = anim.durations.slice(from, to);
    const total = weights.reduce((a, b) => a + b, 0) || 1;
    let target = clamp01((s - t0) / Math.max(1e-6, t1 - t0)) * total;
    for (let i = 0; i < weights.length; i++) { target -= weights[i]; if (target < 0) return from + i; }
    return to - 1;
  }
  /** Timeline phase -> frame. HitFrame lands exactly at the authoritative
   *  impact; RushFrame at release; ReturnFrame..end fills the recovery. */
  function actionFrame(anim, a, s, windup) {
    const n = anim.durations.length;
    const hit = Number.isInteger(anim.hit) ? clamp(anim.hit, 0, n - 1) : Math.max(0, Math.round(n * 0.55) - 1);
    const rush = Number.isInteger(anim.rush) ? clamp(anim.rush, 0, hit) : Math.min(hit, Math.round(hit / 2));
    if (s >= a.impact) return segmentFrame(anim, hit, n, a.impact, a.end, s);
    // Never show the hit frame before the authoritative impact.
    const early = (f) => (hit > 0 ? Math.min(f, hit - 1) : 0);
    if (windup) return early(segmentFrame(anim, 0, hit, a.release, a.impact, s));
    if (s < a.release) return early(segmentFrame(anim, 0, rush, a.start, a.release, s));
    return early(segmentFrame(anim, rush, hit, a.release, a.impact, s));
  }
  function screenDir(dx, dy) {
    const oct = ((Math.round(Math.atan2(dy, dx) / (Math.PI / 4)) % 8) + 8) % 8;
    return PMD_OCT_TO_DIR[oct];
  }
  function currentTarget(plan, unit, s) {
    let last = null, next = null;
    for (const a of unit.actions) {
      if (a.secondary || a.terrain) continue;
      if (a.start <= s) last = a; else { next = a; break; }
    }
    const pick = (a) => a && plan.units[a.target] && a.target !== unit.idx ? plan.units[a.target] : null;
    const chosen = (last && s <= last.end ? pick(last) : null) || pick(next) || pick(last);
    if (chosen && (!chosen.death || chosen.death.t > s)) return chosen;
    let best = null, bestD = 1e9;
    const here = unitFoot(plan, unit, s);
    for (const idx of plan.order) {
      const other = plan.units[idx];
      if (other.team === unit.team || (other.death && other.death.t <= s)) continue;
      const f = unitFoot(plan, other, s), d = Math.hypot(f.x - here.x, f.y - here.y);
      if (d < bestD) { best = other; bestD = d; }
    }
    return best || chosen;
  }
  function pmdFrame(plan, unit, s, b) {
    const map = plan.pmdActions, m = unit.pmd;
    let name = null, frame = 0, dirVec = null, loopT = s + unit.phase * 3;
    const a = b.acting;
    // facing: toward the current target; walking faces the movement
    const target = currentTarget(plan, unit, s);
    if (target) {
      const f = unitFoot(plan, target, Math.min(s, a ? a.impact : s));
      dirVec = [f.x - b.foot.x, f.y - b.foot.y];
    }
    const pos = unit.positions, i = Math.max(0, bsearchLast(pos, s));
    if (b.foot.moving > 0 && i > 0) {
      const p0 = project(pos[i - 1][1], pos[i - 1][2], plan.rows, plan.cols), p1 = project(pos[i][1], pos[i][2], plan.rows, plan.cols);
      if (Math.hypot(p1.x - p0.x, p1.y - p0.y) > 1) dirVec = [p1.x - p0.x, p1.y - p0.y];
    }
    const recentHit = unit.hits.filter((h) => h.t <= s && s - h.t < 0.32).pop();
    const statuses = b.statuses || [];
    if (unit.death && s >= unit.death.t) {
      name = pmdPick(plan, unit, map.ko, "ko");
      if (name) frame = holdFrame(m.anims[name], s - unit.death.t);
    } else if (b.frozen) {
      name = pmdHas(unit, map.hit) ? map.hit : map.idle; frame = 0;
    } else if (statuses.some((k) => (map.stun_statuses || ["sleep"]).includes(k)) && pmdHas(unit, map.stun) && !a) {
      name = map.stun; frame = loopFrame(m.anims[name], loopT);
    } else if (a && a.pmdAnim && a.pmdAnim.main && !(recentHit && s < a.release)) {
      const main = m.anims[a.pmdAnim.main];
      if (a.pmdAnim.windup && s < a.release) {
        name = a.pmdAnim.windup;
        frame = segmentFrame(m.anims[name], 0, m.anims[name].durations.length, a.start, a.release, s);
      } else {
        name = a.pmdAnim.main;
        frame = actionFrame(main, a, s, !!a.pmdAnim.windup);
      }
    } else if (recentHit && pmdHas(unit, map.knockback)) {
      name = map.knockback; frame = holdFrame(m.anims[name], s - recentHit.t);
    } else if (b.foot.moving > 0 && pmdHas(unit, map.walk)) {
      name = map.walk; frame = loopFrame(m.anims[name], loopT);
    } else {
      const result = plan.script.result;
      const won = result && result.winner === unit.team && s > (result.t || plan.duration) - 0.6;
      name = (won ? pmdPick(plan, unit, map.victory, "win") : null) || (pmdHas(unit, map.idle) ? map.idle : Object.keys(m.anims)[0]);
      frame = loopFrame(m.anims[name], loopT);
    }
    if (!name) name = Object.keys(m.anims)[0];
    const anim = m.anims[name];
    let dir = dirVec ? screenDir(dirVec[0], dirVec[1]) : (unit.team ? 0 : 4);
    let flip = false;
    if (anim.single_dir) dir = 0;
    else if (m.mirror[String(dir)] != null) { flip = true; dir = m.mirror[String(dir)]; }
    if (!anim.dirs[String(dir)]) dir = Number(Object.keys(anim.dirs)[0]);
    frame = clamp(frame, 0, anim.durations.length - 1);
    const scale = pmdPixelScale(plan, b.foot.scale);
    return { sid: unit.sid, anim: name, dir, frame, flip, shiny: unit.pmdShiny, scale,
      bodyHeight: unit.pmdScale.bodyHeight * scale };
  }
  function pmdPixelScale(plan, depth) {
    // ~2x integer near the camera; quantised to quarter steps to stay crisp
    return Math.round((plan.pmdActions.scale || 2.25) * depth * 4) / 4;
  }
  function pmdPoint(plan, f, key) {
    const unit = Object.values(plan.units).find((u) => u.sid === f.sid && u.pmd);
    if (!unit) return null;
    const dirRow = unit.pmd.anims[f.anim].dirs[String(f.dir)];
    const p = dirRow && dirRow[key] && dirRow[key][f.frame], anchor = dirRow && dirRow.anchor[f.frame];
    if (!p || !anchor) return null;
    return [(p[0] - anchor[0]) * f.scale * (f.flip ? -1 : 1), (p[1] - anchor[1]) * f.scale];
  }
  function pmdAtlasUrl(plan, unit, shiny) {
    const base = (plan.pmd && plan.pmd.base) || "/pmd/";
    return base + (shiny ? unit.pmd.shiny_atlas : unit.pmd.atlas);
  }

  // ------------------------------------------------------------------ frame
  function paletteOf(plan, ref, type) {
    const pals = plan.pack.vfx.palettes;
    if (ref && ref[0] === "#") return [ref, ref, ref, ref];
    if (ref && ref !== "@type" && pals[ref]) return pals[ref];
    return pals[type] || TYPE_COLORS[type] || TYPE_COLORS.NORMAL;
  }
  function materialOf(plan, type) {
    return plan.pack.vfx.materials[type] || { particle: "sparkle", gravity: 0, drag: .9, count: 8, size: [2, 4], life: [.25, .5], speed: [60, 160] };
  }

  function weatherAt(plan, s) {
    let name = null, since = 0;
    for (const [t, w] of plan.weather) { if (t <= s + 1e-9) { name = w; since = t; } }
    return { name, since };
  }

  function cameraAt(plan, s, p) {
    let best = null, bestW = 0;
    for (const c of plan.cameras) {
      if (s < c.t0 || s > c.t1) continue;
      const k = Math.min(clamp01((s - c.t0) / 0.18), clamp01((c.t1 - s) / 0.3));
      const w = ease("easeInOutQuad", k);
      if (!best || c.prio > best.prio || c.prio === best.prio && w > bestW) { best = c; bestW = w; }
    }
    const cam = { fx: W / 2, fy: H / 2, zoom: 1, shakeX: 0, shakeY: 0, dim: 0, focus: [] , kind: null };
    if (best) {
      let pts = best.focus.map((i) => plan.units[i]).filter(Boolean).map((u) => bodyCenter(plan, u, s, 0.45));
      if (best.beats) {
        // chain follow: glide between beat units in order
        const active = best.beats.filter((b) => b.t <= s).pop() || best.beats[0];
        const u = plan.units[active.unit];
        if (u) pts = [bodyCenter(plan, u, s, 0.45)];
      }
      if (pts.length) {
        const fx = pts.reduce((a, q) => a + q.x, 0) / pts.length, fy = pts.reduce((a, q) => a + q.y, 0) / pts.length;
        cam.fx = lerp(W / 2, fx, bestW * 0.85); cam.fy = lerp(H / 2, fy, bestW * 0.85);
        cam.zoom = 1 + (best.zoom - 1) * bestW;
        cam.kind = best.kind;
        if (best.dim && s >= best.dimFrom && s <= best.dimTo) {
          const dk = Math.min(clamp01((s - best.dimFrom) / 0.1), clamp01((best.dimTo - s) / 0.2));
          cam.dim = best.dim * dk;
          cam.focus = best.focus.slice();
        }
      }
    }
    // shake: recent hits scaled by weight; driven by playback time so a frozen
    // hitstop frame still trembles
    const sh = plan.pack.vfx.screen.shake || {};
    let amp = 0;
    for (const h of plan.hits) {
      if (h.t > s) break;
      const age = s - h.t;
      if (age > (sh.decay || 0.3)) continue;
      const action = h.action != null ? plan.actions.find((a) => a.i === h.action) : null;
      const weight = clamp01(h.ratio * 3 + (action && action.ult ? 0.4 : 0) + (action && action.ko ? 0.5 : 0));
      if (weight < 0.12) continue;
      amp = Math.max(amp, ((sh.base || 1.5) + (sh.per_weight || 9) * weight) * (1 - age / (sh.decay || 0.3)));
    }
    for (const hit of plan.impacts || []) {
      const age = s - hit.t;
      if (age >= 0 && age < 0.25) amp = Math.max(amp, (hit.wall ? 7 : 4) * (1 - age / 0.25));   // collision jolt
    }
    amp = Math.min(amp, sh.max || 12);
    if (amp > 0.3) { cam.shakeX = Math.sin(p * 97.3) * amp; cam.shakeY = Math.cos(p * 83.1) * amp * 0.6; }
    return cam;
  }

  /** Pure draw list for playback time p (seconds). */
  function frame(plan, p, opts = {}) {
    const s = toSim(plan, p);
    const items = [];
    const cam = cameraAt(plan, s, p);
    const weather = weatherAt(plan, s);
    items.push({ op: "bg", weather: weather.name });
    for (const cell of plan.terrainCells) items.push({ op: "cell", col: cell[0], row: cell[1], color: plan.terrainColor, rows: plan.rows, cols: plan.cols, pulse: 0.5 + 0.5 * Math.sin(s * 2 + cell[0]), terrain: plan.terrainId, layer: 0 });
    if (/embers/.test(plan.terrainId)) {
      // rising sparks over the lava cells
      for (let i = 0; i < 18; i++) {
        const cell = plan.terrainCells[i % Math.max(1, plan.terrainCells.length)];
        if (!cell) break;
        const life = 2.2, age = ((s + rand("sp", i) * life) % life) / life, pt = project(cell[0], cell[1], plan.rows, plan.cols);
        items.push({ op: "glow", x: pt.x + (rand("spx", i) - 0.5) * 60 * pt.scale + Math.sin(s * 3 + i) * 4, y: pt.y - 20 * pt.scale - age * 70,
          r: 3 + 2 * (1 - age), color: "#ffb060", alpha: 0.75 * (1 - age), layer: 3 });
      }
    }
    // signature / reaction moments (docs/87 §2 + Phase 3 per-effect VFX recipe playback)
    const momentVfx = [];
    const knownRecipes = (plan.pack && plan.pack.vfx && plan.pack.vfx.recipes) || {};
    for (let mi = 0; mi < (plan.moments || []).length; mi++) {
      const m = plan.moments[mi];
      const src = plan.units[m.src], tgt = plan.units[m.tgt] || src;
      if (!src && !tgt) continue;
      const boundRecipes = (m.fx_recipes || []).filter((rid) => Boolean(rid && knownRecipes[rid]));
      if (boundRecipes.length > 0) {
        const actorUnit = src || tgt;
        const targetUnit = tgt || src;
        const elType = actorUnit.type || "NORMAL";
        for (let rIdx = 0; rIdx < boundRecipes.length; rIdx++) {
          const recipeId = boundRecipes[rIdx];
          const t0 = m.t + rIdx * 0.14;
          if (s < t0 - 0.15 || s > t0 + 0.95) continue;
          const fam = pickFamily(plan.pack, { type: elType, recipeId, melee: Boolean(actorUnit.melee) });
          const synth = {
            i: 900000 + mi * 16 + rIdx,
            actor: actorUnit.idx,
            target: targetUnit.idx,
            type: elType,
            recipe: recipeId,
            family: fam,
            start: t0 - 0.12,
            release: t0 - 0.05,
            impact: t0,
            end: t0 + 0.56,
            isCast: true,
            ult: false,
            secondary: false,
            terrain: false,
            ko: false,
            outcomes: [],
          };
          emitAction(plan, synth, s, p, items, momentVfx);
        }
        // Subtle caster flash ties the bound VFX recipe back to the signature owner
        const age = s - m.t;
        if (age >= 0 && age <= 0.35) {
          const A = bodyCenter(plan, actorUnit, s, 0.45);
          items.push({ op: "glow", x: A.x, y: A.y, r: 34 * (1 - age / 0.35) + 8, color: m.color || "#ffd84a", alpha: 0.55 * (1 - age / 0.35), layer: 6 });
        }
        continue;
      }
      const dur = MOMENT_SECONDS[m.tpl] || 0.8, age = s - m.t;
      if (age < 0 || age > dur) continue;
      const A = bodyCenter(plan, src || tgt, s, 0.45), B = bodyCenter(plan, tgt || src, s, 0.45);
      const foot = unitFoot(plan, tgt || src, s);
      items.push({ op: "moment", tpl: m.tpl, color: m.color, kind: m.kind, k: age / dur, ax: A.x, ay: A.y, bx: B.x, by: B.y,
        scale: (foot.scale || 1) * 1.25, seed: hash(m.t, m.src, m.tgt), layer: 6 });
    }
    for (const mv of momentVfx) items.push(mv);
    // collisions (docs/84): a dust burst and shockwave where the target slammed into a wall / edge / unit
    for (const hit of plan.impacts) {
      const age = s - hit.t;
      if (age < 0 || age > 0.7) continue;
      const u = plan.units[hit.unit];
      if (!u) continue;
      const foot = unitFoot(plan, u, s), k = age / 0.7;
      items.push({ op: "ellipse", x: foot.x, y: foot.y, rx: 18 + 46 * k, ry: 6 + 14 * k, color: hit.wall ? "#d8c8a8" : "#e8e0c8", alpha: 0.8 * (1 - k), width: 3, layer: 5 });
      for (let i = 0; i < 10; i++) {
        const ang = rand("im", hit.t, i) * Math.PI * 2, dist = (14 + 40 * rand("ir", hit.t, i)) * ease("easeOutQuad", k);
        items.push({ op: "particle", kind: "debris", x: foot.x + Math.cos(ang) * dist, y: foot.y - 10 - Math.abs(Math.sin(ang)) * dist * 0.6 + 30 * k * k,
          size: 3 + 2 * rand("is", i), color: hit.wall ? "#9a8a72" : "#b8ae96", alpha: 1 - k, rot: ang + k * 4, layer: 6 });
      }
    }
    // ground decals
    for (const d of plan.decals) {
      if (s < d.t || s > d.end + 0.4) continue;
      const pt = project(d.cell[0], d.cell[1], plan.rows, plan.cols);
      const k = clamp01((s - d.t) / 0.25), out = clamp01((d.end + 0.4 - s) / 0.4);
      items.push({ op: "decal", shape: d.shape, x: pt.x, y: pt.y - 6, size: 46 * pt.scale, pal: paletteOf(plan, d.type, d.type), grow: ease("easeOutBack", k), alpha: out, seed: d.seed });
    }
    // recipe ground layers (scorch, cracks, shockwaves) and auras under bodies
    const vfx = [];
    for (const a of plan.actions) {
      if (s < a.start - 0.05 || s > Math.max(a.end, a.lastOutcome || 0) + 2.6) continue;
      emitAction(plan, a, s, p, items, vfx);
      starCastItems(plan, a, s, items);
    }
    // bodies
    const bodies = [];
    for (const idx of plan.order) {
      const unit = plan.units[idx];
      if (unit.death && s > unit.death.t + DEATH_TIME + 0.05) continue;
      const b = unitPose(plan, unit, s, p);
      if (b.alpha <= 0.01) continue;
      const x = b.foot.x + b.pose.dx + (b.dash ? b.dash.x : 0);
      const y = b.foot.y + b.pose.dy + (b.dash ? b.dash.y : 0);
      const focus = cam.focus.includes(idx);
      bodies.push({ idx, unit, b, x, y, focus });
    }
    bodies.sort((m, n) => m.y - n.y || m.idx - n.idx);
    for (const body of bodies) {
      const { b, unit } = body;
      const shadowY = b.foot.y + (b.dash ? b.dash.y * 0.2 : 0);
      items.push({ op: "shadow", x: body.x, y: shadowY, w: b.size * 0.5 * b.pose.sx, alpha: 0.42 * b.alpha * (1 - b.dissolve), layer: body.focus ? 5 : 3 });
    }
    for (const body of bodies) pushBody(plan, items, body, s, cam);
    if (cam.dim > 0) items.push({ op: "dim", alpha: cam.dim, layer: 4 });
    for (const v of vfx) items.push(v);
    // chain links between beat units
    for (const c of plan.chains) {
      if (s < c.t0 || s > c.t1 + 0.2) continue;
      for (let k = 1; k < c.beats.length; k++) {
        const b0 = c.beats[k - 1], b1 = c.beats[k];
        if (s < b1.t || b0.unit === b1.unit) continue;
        const u0 = plan.units[b0.unit], u1 = plan.units[b1.unit];
        if (!u0 || !u1) continue;
        const A = bodyCenter(plan, u0, s, 0.5), B = bodyCenter(plan, u1, s, 0.5);
        const age = s - b1.t;
        items.push({ op: "link", ax: A.x, ay: A.y, bx: B.x, by: B.y, color: b1.color, alpha: clamp01(1 - age / 0.7), k: ease("easeOutCubic", age / 0.2), layer: 6 });
      }
    }
    // weather overlay
    if (weather.name) items.push({ op: "weather", name: weather.name, p, since: weather.since, s, layer: 8 });
    if (weather.name) items.push({ op: "weatherGround", name: weather.name, p, since: weather.since, s, rows: plan.rows, cols: plan.cols, layer: 1 });
    items.push({ op: "ambient", terrain: plan.terrainId, weather: weather.name, cells: plan.terrainCells, rows: plan.rows, cols: plan.cols, p, s, layer: 7 });
    // HUD: bars (screen-registered but following the bodies)
    for (const body of bodies) {
      const { unit, b } = body;
      if (unit.death && s >= unit.death.t) continue;
      const st = stateAt(unit, s);
      const statuses = b.statuses.filter((k) => STATUS_LOOK[k]).sort((x, y) => idxOr(x) - idxOr(y)).slice(0, 3).map((k) => STATUS_LOOK[k]);
      items.push({ op: "bar", idx: unit.idx, x: b.foot.x + (b.dash ? b.dash.x * 0.15 : 0), y: b.foot.y - b.size * 1.0 - 12, team: unit.team,
        hp: st.hp, chip: st.chip, max: unit.max_hp, shield: st.shield, energy: st.energy, star: unit.star || 1,
        statuses, name: unit.name, showName: opts.hover === unit.idx || opts.selected === unit.idx, alpha: b.alpha, layer: 9 });
    }
    // numbers and labels
    for (const n of plan.numbers) {
      const age = s - n.t;
      if (age < 0 || age > 0.95) continue;
      const unit = plan.units[n.unit];
      const c = bodyCenter(plan, unit, Math.min(s, n.t + 0.05), 0.6);
      const pop = age < 0.14 ? 1.7 - 0.7 * ease("easeOutBack", age / 0.14) : 1;
      const big = n.kind === "super" || n.kind === "crit";
      items.push({ op: "number", x: c.x + (n.lane % 2 ? 12 : -12) * (n.lane ? 1 : 0), y: c.y - ease("easeOutCubic", age / 0.9) * 30 + n.lane * 24 - 12,
        text: n.text + (n.kind === "super" ? "!" : ""), kind: n.kind, scale: pop, size: (big ? 26 : n.kind === "weak" ? 15 : 19) + Math.min(10, n.size * 30),
        alpha: clamp01((0.95 - age) / 0.25), layer: 10 });
    }
    for (const pp of plan.pops) {
      const at = pp.t + (pp.delay || 0);
      const age = s - at;
      if (age < 0 || age > 1.0) continue;
      if (pp.team != null) {
        // team-wide: one large label over the team's living bodies + a ring under each
        const members = plan.order.map((i) => plan.units[i]).filter((u) => u.team === pp.team && (!u.death || u.death.t > at));
        if (!members.length) continue;
        const centers = members.map((u) => bodyCenter(plan, u, Math.min(s, at + 0.05), 0.5));
        const cx = centers.reduce((sum, q) => sum + q.x, 0) / centers.length;
        const top = Math.min(...centers.map((q) => q.y - q.size * 0.6));
        const scale = age < 0.14 ? 0.5 + 0.5 * ease("easeOutBack", age / 0.14) : 1;
        items.push({ op: "label", x: cx, y: top - 26 - ease("easeOutQuad", age) * 8, text: pp.text, glyph: pp.glyph, color: pp.color,
          kind: "team", big: true, scale: scale * 1.25, alpha: clamp01((1.0 - age) / 0.3), layer: 10 });
        for (const q of centers) items.push({ op: "ring", x: q.x, y: q.y + q.size * 0.5, r: 12 + 34 * ease("easeOutCubic", age / 0.45), color: pp.color, alpha: clamp01(0.85 - age / 0.45), width: 2.5, layer: 7 });
        continue;
      }
      const unit = plan.units[pp.unit];
      if (!unit) continue;
      const c = bodyCenter(plan, unit, Math.min(s, at + 0.05), 1.0);
      if (pp.kind === "ring") {
        items.push({ op: "ring", x: c.x, y: c.y + c.size * 0.45, r: 10 + 40 * ease("easeOutCubic", age / 0.35), color: pp.color, alpha: clamp01(1 - age / 0.35), width: 3, layer: 7 });
        continue;
      }
      if (pp.bolt && age < 0.4) {
        items.push({ op: "bolt", x: c.x, y: c.y, age, seed: pp.seq, layer: 9 });
        if (age < 0.12) items.push({ op: "flash", color: "#e8f0ff", alpha: 0.22 * (1 - age / 0.12), layer: 8 });
      }
      const scale = age < 0.12 ? 0.6 + 0.4 * ease("easeOutBack", age / 0.12) : 1;
      items.push({ op: "label", x: c.x, y: c.y - 34 - pp.lane * 21 - ease("easeOutQuad", age) * 8, text: pp.text, glyph: pp.glyph,
        color: pp.color, kind: pp.kind, scale, alpha: clamp01((1.0 - age) / 0.3), layer: 10 });
      if (pp.kind === "combo" || pp.kind === "effect" || pp.kind === "unknown") {
        items.push({ op: "ring", x: c.x, y: c.y + c.size * 0.4, r: 14 + 30 * ease("easeOutCubic", age / 0.4), color: pp.color, alpha: clamp01(0.8 - age / 0.4), width: 2, layer: 7 });
      }
    }
    // KO cards
    for (const idx of plan.order) {
      const u = plan.units[idx];
      if (!u.death) continue;
      const age = s - u.death.t;
      if (age < 0 || age > 0.9) continue;
      const pt = unitFoot(plan, u, u.death.t);
      items.push({ op: "kocard", x: pt.x, y: pt.y + 22, age, team: u.team, layer: 10 });
    }
    // ult banner (screen space)
    for (const bn of plan.banners) {
      const age = s - bn.t;
      if (age < 0 || age > bn.dur) continue;
      items.push({ op: "banner", unit: bn.unit, name: bn.name, type: bn.type, team: bn.team, star: bn.star || 1, k: age / bn.dur, pal: paletteOf(plan, bn.type, bn.type), layer: 11 });
    }
    // global flashes
    for (const hs of plan.hitstops || []) {
      if (p >= hs.p0 && p < hs.p1 + 0.05) items.push({ op: "flash", color: hs.kind === "ko" ? "#fff6dc" : "#ffffff", alpha: (hs.kind === "crit" ? 0.06 : 0.12) * (1 - (p - hs.p0) / (hs.p1 - hs.p0 + 0.05)), layer: 8 });
    }
    return { p, s, camera: cam, items, weather: weather.name };
  }
  const idxOr = (k) => { const i = STATUS_PRIORITY.indexOf(k); return i < 0 ? 99 : i; };

  function pushBody(plan, items, body, s, cam) {
    const { unit, b } = body;
    const layer = body.focus ? 5 : 3;
    // afterimages on dashes
    if (b.ghosts && b.acting) {
      for (let g = 1; g <= 3; g++) {
        const gs = s - g * 0.03;
        if (gs < b.acting.release) break;
        const gb = unitPose(plan, unit, gs);
        items.push({ op: "sprite", idx: unit.idx, ghost: true, pmd: gb.pmd || null, x: gb.foot.x + gb.pose.dx + (gb.dash ? gb.dash.x : 0), y: gb.foot.y + gb.pose.dy + (gb.dash ? gb.dash.y : 0),
          w: b.size * gb.pose.sx, h: b.size * gb.pose.sy, angle: gb.pose.angle, flip: b.facing > 0, alpha: 0.32 / g, tint: paletteOf(plan, b.acting.type, b.acting.type)[2], tintA: 0.8, layer });
      }
    }
    if (b.glow > 0 && b.acting) {
      const pal = paletteOf(plan, b.acting.type, b.acting.type);
      items.push({ op: "glow", x: body.x, y: body.y - b.size * 0.45, r: b.size * (0.45 + 0.25 * b.glow), color: pal[1], alpha: 0.25 + 0.45 * b.glow, layer });
    }
    // status tints
    let tint = null, tintA = 0;
    const st = b.statuses;
    if (st.includes("freeze")) { tint = "#9fe6ff"; tintA = 0.5; }
    else if (st.includes("poison")) { tint = "#b46ae8"; tintA = 0.22 + 0.08 * Math.sin(s * 6); }
    else if (st.includes("burn")) { tint = "#ff7a3a"; tintA = 0.2 + 0.08 * Math.sin(s * 9); }
    else if (st.includes("paralysis")) { tint = "#ffe45a"; tintA = rand("pz", unit.idx, Math.floor(s * 8)) < 0.3 ? 0.35 : 0.08; }
    else if (st.includes("wet")) { tint = "#5ab4ff"; tintA = 0.14; }
    items.push({ op: "sprite", idx: unit.idx, x: body.x, y: body.y, w: b.size * b.pose.sx, h: b.size * b.pose.sy, angle: b.pose.angle, parts: roundParts(b.parts), pmd: b.pmd || null,
      flip: b.facing > 0, alpha: b.alpha, flash: b.flash, tint, tintA, dissolve: b.dissolve, seed: unit.idx, layer });
    // status accents
    const top = body.y - b.size;
    if (st.includes("sleep")) for (let z = 0; z < 2; z++) {
      const k = ((s * 0.7 + z * 0.5 + unit.phase) % 1);
      items.push({ op: "text", x: body.x + 10 + k * 16, y: top + 6 - k * 22, text: "Z", size: 12 + k * 6, color: "#c8d0ff", alpha: 1 - k, layer: 7 });
    }
    if (st.includes("poison") || st.includes("burn") || st.includes("wet")) {
      const kind = st.includes("poison") ? "bubble" : st.includes("burn") ? "ember" : "droplet";
      const color = kind === "bubble" ? "#cf9cff" : kind === "ember" ? "#ffb04a" : "#8fd8ff";
      for (let i = 0; i < 3; i++) {
        const k = ((s * 0.8 + i / 3 + unit.phase) % 1);
        const xo = (rand(kind, unit.idx, i) - 0.5) * b.size * 0.6;
        const yy = kind === "droplet" ? body.y - b.size * 0.7 + k * b.size * 0.6 : body.y - b.size * 0.3 - k * b.size * 0.6;
        items.push({ op: "particle", kind, x: body.x + xo, y: yy, size: 3, color, alpha: 0.8 * (1 - k), rot: 0, layer: 7 });
      }
    }
    if (st.includes("paralysis") && rand("pa", unit.idx, Math.floor(s * 10)) < 0.35) {
      items.push({ op: "particle", kind: "arc", x: body.x + (rand("pax", unit.idx, Math.floor(s * 10)) - 0.5) * b.size * 0.7, y: body.y - b.size * 0.5, size: 12, color: "#fff27a", alpha: 0.9, rot: rand("par", Math.floor(s * 10)) * 6, layer: 7 });
    }
    if (st.includes("root")) items.push({ op: "decal", shape: "vines", x: b.foot.x, y: b.foot.y - 4, size: b.size * 0.42, pal: TYPE_COLORS.GRASS, grow: 1, alpha: 0.9, seed: unit.idx, layer: 2 });
    if (st.includes("taunt")) items.push({ op: "text", x: body.x, y: top - 4 + Math.sin(s * 8) * 2, text: "!", size: 20, color: "#ff7a5a", alpha: 1, layer: 7 });
    if (st.includes("flinch")) for (let i = 0; i < 3; i++) {
      const ang = s * 6 + i * 2.1;
      items.push({ op: "particle", kind: "sparkle", x: body.x + Math.cos(ang) * b.size * 0.3, y: top + 8 + Math.sin(ang) * 5, size: 3, color: "#ffe28a", alpha: 0.9, rot: 0, layer: 7 });
    }
    if (st.includes("guard") || st.includes("shield")) {
      items.push({ op: "ellipse", x: b.foot.x, y: b.foot.y - 2, rx: b.size * 0.42, ry: b.size * 0.13, color: "#9fe2ff", alpha: 0.55 + 0.15 * Math.sin(s * 5), width: 2, layer: 2 });
    }
  }

  /** Recipe layers of one action -> vfx items (pure). */
  /** Resolve `extends`/`add`/`drop`/overrides into a flat layer list (cached). */
  function resolveRecipe(pack, id, depth = 0) {
    const recipes = pack.vfx.recipes || {};
    const cache = pack.vfx._resolved || (pack.vfx._resolved = {});
    if (cache[id]) return cache[id];
    const raw = recipes[id];
    if (!raw || depth > 6) return { layers: [] };
    let layers = raw.layers ? raw.layers.slice() : [];
    if (raw.extends) layers = resolveRecipe(pack, raw.extends, depth + 1).layers.slice().concat(layers);
    if (Array.isArray(raw.drop)) layers = layers.filter((l) => !raw.drop.includes(l.shape) && !raw.drop.includes(l.layer));
    if (Array.isArray(raw.add)) layers = layers.concat(raw.add);
    layers = layers.map((l) => {
      const out = { ...l };
      if (raw.palette && (!l.palette || l.palette === "@type")) out.palette = raw.palette;
      if (raw.family && l.layer === "projectile") out.family = raw.family;
      if (raw.scale && l.size) out.size = l.size * raw.scale;
      if (raw.particle && (!l.particle || l.particle === "@type") && ["charge", "impact"].includes(l.layer)) out.particle = raw.particle;
      return out;
    });
    return (cache[id] = { layers, family: raw.family || null });
  }
  const subMatches = (on, sub) => (Array.isArray(on) ? on.includes(sub) : on === sub || on === "*");

  /** Recipe layers of one action -> vfx items (pure). Layers with `on` are
   *  instanced once per cause-linked outcome (cast_index / action_index). */
  const STAR_FX = { 1: 1, 2: 1.12, 3: 1.38 };
  /** 3★ ultimates: a gold light pillar with orbiting stars while charging, a gold shockwave on impact. */
  function starCastItems(plan, a, s, items) {
    const actor = plan.units[a.actor], target = plan.units[a.target];
    if (!actor || !target || (actor.star || 1) < 3 || !a.ult || a.secondary || a.terrain) return;
    if (s >= a.start - 0.05 && s <= a.impact + 0.1) {
      const f = unitFoot(plan, actor, s), k = clamp01((s - a.start) / Math.max(0.2, a.impact - a.start));
      items.push({ op: "starcast", phase: "charge", x: f.x, y: f.y, scale: f.scale || 1, k, s, layer: 5 });
    }
    if (s >= a.impact && s <= a.impact + 0.55) {
      const f = unitFoot(plan, target, a.impact);
      items.push({ op: "starcast", phase: "impact", x: f.x, y: f.y, scale: f.scale || 1, k: (s - a.impact) / 0.55, s, layer: 5 });
    }
  }
  function drawStarCast(ctx, it) {
    const sc = it.scale, gold = "#ffd45a";
    ctx.save(); ctx.globalCompositeOperation = "lighter";
    if (it.phase === "charge") {
      const a = Math.min(1, it.k * 2) * (it.k > 0.9 ? (1 - it.k) * 10 : 1);
      const g = ctx.createLinearGradient(it.x, it.y - 150 * sc, it.x, it.y);
      g.addColorStop(0, hexA(gold, 0)); g.addColorStop(1, hexA(gold, 0.65 * a));
      ctx.fillStyle = g; ctx.fillRect(it.x - 28 * sc, it.y - 170 * sc, 56 * sc, 170 * sc);
      ctx.fillStyle = hexA("#fff2b8", 0.5 * a); ctx.fillRect(it.x - 6 * sc, it.y - 170 * sc, 12 * sc, 170 * sc);
      ctx.strokeStyle = hexA(gold, 0.8 * a); ctx.lineWidth = 2.5 * sc;
      ctx.beginPath(); ctx.ellipse(it.x, it.y, 34 * sc, 12 * sc, 0, 0, Math.PI * 2); ctx.stroke();
      for (let i = 0; i < 3; i++) {
        const ang = it.s * 4 + i * Math.PI * 2 / 3, x = it.x + Math.cos(ang) * 34 * sc, y = it.y - 30 * sc + Math.sin(ang) * 12 * sc;
        drawStarGlyph(ctx, x, y, 6 * sc, hexA("#fff2b8", a));
      }
    } else {
      const k = ease("easeOutQuad", it.k), r = (20 + 90 * k) * sc;
      ctx.strokeStyle = hexA(gold, 0.9 * (1 - it.k)); ctx.lineWidth = 4 * sc * (1 - it.k * 0.6);
      ctx.beginPath(); ctx.ellipse(it.x, it.y, r, r * 0.36, 0, 0, Math.PI * 2); ctx.stroke();
      ctx.beginPath(); ctx.ellipse(it.x, it.y, r * 0.65, r * 0.24, 0, 0, Math.PI * 2); ctx.stroke();
      for (let i = 0; i < 8; i++) {
        const ang = i / 8 * Math.PI * 2, d = r * 0.9;
        drawStarGlyph(ctx, it.x + Math.cos(ang) * d, it.y + Math.sin(ang) * d * 0.36 - 10 * sc * k, 4 * sc, hexA("#fff2b8", 1 - it.k));
      }
    }
    ctx.restore();
  }
  function drawStarGlyph(ctx, x, y, r, color) {
    ctx.fillStyle = color; ctx.beginPath();
    for (let i = 0; i < 10; i++) { const ang = -Math.PI / 2 + i * Math.PI / 5, rr = i % 2 ? r * 0.45 : r; ctx.lineTo(x + Math.cos(ang) * rr, y + Math.sin(ang) * rr); }
    ctx.closePath(); ctx.fill();
  }
  function emitAction(plan, a, s, p, items, out) {
    const recipe = resolveRecipe(plan.pack, a.recipe);
    const actor = plan.units[a.actor], target = plan.units[a.target];
    if (!actor || !target) return;
    const anchors = { start: a.start, anticipation: a.start, release: a.release, impact: a.impact, recover: a.impact, end: a.end };
    const center = (u, at, lift = 0.45) => bodyCenter(plan, u, at, lift);
    const isSecondary = a.secondary || a.terrain;
    recipe.layers.forEach((layer, li) => {
      if (isSecondary && layer.layer !== "impact") return;
      let instances;
      if (layer.on) {
        instances = (a.outcomes || []).filter((o) => subMatches(layer.on, o.sub) && plan.units[o.tgt]).map((o) => ({
          t0: o.t + (o.delay || 0) + (layer.offset || 0), tgt: plan.units[o.tgt],
          from: layer.from === "origin" && plan.units[o.origin] ? plan.units[o.origin] : layer.from === "target" ? target : actor,
          o, seed: hash(a.i, li, o.seq),
        }));
      } else {
        instances = [{ t0: anchors[layer.at || "impact"] + (layer.offset || 0), tgt: target, from: actor, o: null, seed: hash(a.i, li) }];
      }
      for (const inst of instances) {
        let dur = layer.duration || (layer.at === "anticipation" ? a.release - a.start : 0.35);
        if (layer.layer === "projectile") dur = a.impact - a.release + (a.family === "beam" ? 0.14 : 0);
        if (!layer.on && layer.at === "anticipation" && layer.layer !== "ground") dur = Math.max(0.05, a.release - a.start);
        const age = s - inst.t0;
        if (age < 0 || age > dur) continue;
        const k = age / Math.max(1e-3, dur);
        const pal = paletteOf(plan, layer.palette, a.type);
        // docs/87 §3: ultimates grow with the caster's star level
        const starFx = a.ult && !isSecondary ? (STAR_FX[actor.star] || 1) : 1;
        const size = (layer.size || 30) * (isSecondary ? 0.6 : 1) * (a.ko ? 1.15 : 1) * (inst.o ? 0.85 : 1) * starFx;
        const seed = inst.seed;
        const hitAt = inst.o ? inst.t0 : a.impact;
        const S = () => center(inst.from, Math.min(s, hitAt), 0.5);
        const D = () => center(inst.tgt, Math.min(s, hitAt + 0.02), 0.45);
        const onActor = layer.target === "actor" || (!inst.o && (layer.layer === "charge" || layer.layer === "aura" && layer.at === "anticipation"));
        const bodyUnit = layer.target === "actor" ? actor : onActor ? actor : inst.tgt;
        switch (layer.layer) {
          case "charge": {
            const w = layer.shape === "rune_circle" ? unitFoot(plan, actor, s) : S();
            out.push({ op: "fx", shape: layer.shape, x: w.x, y: layer.shape === "rune_circle" ? w.y - 2 : w.y, size: size * (w.scale || 1), k: ease(layer.curve || "easeInQuad", k), raw: k,
              pal, seed, count: layer.count || 10, particle: particleOf(plan, layer, a), layer: layer.shape === "rune_circle" ? 1 : 6 });
            break;
          }
          case "aura": {
            const w = center(bodyUnit, Math.min(s, hitAt + 0.02), 0.45);
            const foot = unitFoot(plan, bodyUnit, s);
            const dome = ["shield_dome", "hex_dome", "thorn_shell"].includes(layer.shape);
            out.push({ op: "fx", shape: layer.shape, x: w.x, y: w.y, fy: foot.y, size: size * w.scale, k, raw: k, pal, seed, count: layer.count || 6,
              layer: dome ? 6 : 6, alpha: layer.alpha ?? 1, dir: Math.atan2(D().y - S().y, D().x - S().x) });
            break;
          }
          case "link": {
            const A = layer.from === "target" && !inst.o ? D() : S();
            const B = layer.to === "actor" ? center(actor, Math.min(s, hitAt), 0.5) : layer.from === "target" && !inst.o ? S() : D();
            out.push({ op: "fx", shape: layer.shape, x: A.x, y: A.y, bx: B.x, by: B.y, size: size * ((A.scale + B.scale) / 2), k: ease(layer.curve || "linear", k), raw: k,
              pal, seed, count: layer.count || 10, particle: particleOf(plan, layer, a), layer: 6, frame: Math.floor(s * 30) });
            break;
          }
          case "projectile":
            projectileItems(plan, a, layer, s, k, pal, S(), D(), out);
            break;
          case "trail":
            if (layer.shape === "dust") {
              const f = unitFoot(plan, inst.tgt, s);
              out.push({ op: "fx", shape: "dust", x: f.x, y: f.y, size: 30 * f.scale, k, pal: paletteOf(plan, "GROUND", "GROUND"), seed, count: layer.count || 8, layer: 6 });
            }
            break;
          case "impact": {
            const c = onActor ? S() : D();
            let dir = Math.atan2(c.y - S().y, c.x - S().x);
            const pl = inst.o && inst.o.payload;
            if (pl && Array.isArray(pl.origin) && Array.isArray(pl.destination)) {
              const o0 = project(pl.origin[0], pl.origin[1], plan.rows, plan.cols), o1 = project(pl.destination[0], pl.destination[1], plan.rows, plan.cols);
              if (Math.hypot(o1.x - o0.x, o1.y - o0.y) > 1) dir = Math.atan2(o1.y - o0.y, o1.x - o0.x);
            }
            if (!inst.o && !Number.isFinite(dir) || (Math.abs(c.x - S().x) < 1 && Math.abs(c.y - S().y) < 1)) dir = actor.team ? Math.PI / 2 : -Math.PI / 2;
            out.push({ op: "fx", shape: layer.shape, x: c.x, y: c.y, size: size * c.scale, k: ease(layer.curve || "easeOutQuad", k), raw: k, pal, seed, dir,
              count: Math.round((layer.count || 10) * (isSecondary ? 0.5 : 1) * (a.crit || a.ko ? 1.4 : 1) * (starFx >= 1.3 ? 1.5 : 1)), particle: particleOf(plan, layer, a), material: materialOf(plan, a.type), layer: 6 });
            break;
          }
          case "ground": {
            const f = unitFoot(plan, layer.target === "actor" ? actor : inst.tgt, hitAt);
            items.push({ op: "fx", shape: layer.shape, x: f.x, y: f.y - 4, size: size * f.scale, k: ease(layer.curve || "easeOutQuad", k), raw: k, pal, seed, count: layer.count || 6,
              alpha: (layer.alpha ?? 1) * clamp01((1 - k) / 0.3), layer: ["vines_grow", "debris"].includes(layer.shape) ? 6 : 1 });
            break;
          }
          case "screen":
            if (layer.shape === "flash" && !isSecondary) out.push({ op: "flash", color: pal[1], alpha: (layer.alpha ?? 0.3) * (1 - k), layer: 8 });
            break;
        }
      }
    });
  }
  const mid = (A, B) => ({ x: (A.x + B.x) / 2, y: (A.y + B.y) / 2, scale: (A.scale + B.scale) / 2 });
  function particleOf(plan, layer, a) {
    const name = layer.particle && layer.particle !== "@type" ? layer.particle : materialOf(plan, a.type).particle;
    return name || "sparkle";
  }

  function projectileItems(plan, a, layer, s, k, pal, A, B, out) {
    const fam = a.family === "melee" ? "straight" : a.family;
    const spec = plan.pack.vfx.projectiles[fam] || {};
    const size = (layer.size || spec.size || 9) * (A.scale + B.scale) / 2 * (a.isCast ? 1.25 : 1);
    const particle = particleOf(plan, { particle: "@type" }, a);
    const travel = Math.max(1e-3, a.impact - a.release);
    const u = clamp01((s - a.release) / travel);
    if (fam === "beam") {
      const reach = ease("easeOutCubic", clamp01(u * 1.6));
      const fade = s > a.impact ? clamp01(1 - (s - a.impact) / 0.14) : 1;
      out.push({ op: "beam", ax: A.x, ay: A.y, bx: lerp(A.x, B.x, reach), by: lerp(A.y, B.y, reach), width: (spec.width || 9) * (a.isCast ? 1.5 : 1) * (0.8 + 0.2 * Math.sin(s * 40)), pal, alpha: fade, layer: 6, seed: hash(a.i) });
      return;
    }
    if (s > a.impact) return;
    const count = fam === "volley" ? (spec.count || 3) : 1;
    for (let j = 0; j < count; j++) {
      const lag = fam === "volley" ? j * (spec.stagger || 0.06) : 0;
      const uj = clamp01((s - a.release - lag) / Math.max(1e-3, travel - lag));
      if (s < a.release + lag) continue;
      const lateral = fam === "volley" ? (j - (count - 1) / 2) * 14 : 0;
      const pos = (q) => {
        const e = fam === "arc" ? q : ease("easeInQuad", q * 0.6 + 0.4 * q * q) ;
        let x = lerp(A.x, B.x, e), y = lerp(A.y, B.y, e);
        const dx = B.x - A.x, dy = B.y - A.y, len = Math.hypot(dx, dy) || 1, nx = -dy / len, ny = dx / len;
        if (fam === "arc") y -= Math.sin(Math.PI * q) * (spec.arc || 0.45) * len * 0.6;
        if (fam === "homing") { const w = Math.sin(q * Math.PI * 2 + a.i) * (spec.wobble || 26) * (1 - q); x += nx * w; y += ny * w; }
        if (fam === "ground") { const fa = unitFoot(plan, plan.units[a.actor], a.release), fb = unitFoot(plan, plan.units[a.target], a.impact); x = lerp(fa.x, fb.x, q); y = lerp(fa.y, fb.y, q) - 6; }
        x += nx * lateral * (1 - q); y += ny * lateral * (1 - q);
        return [x, y];
      };
      const [x, y] = pos(uj);
      const trail = [];
      for (let q = 1; q <= 5; q++) { const qq = uj - q * 0.045; if (qq < 0) break; trail.push(pos(qq)); }
      out.push({ op: "projectile", family: fam, x, y, size, pal, trail, particle, angle: Math.atan2(B.y - A.y, B.x - A.x), seed: hash(a.i, j), s, layer: 6 });
    }
  }

  // ------------------------------------------------------------------ paint
  function makeCanvas(w, h) {
    if (typeof OffscreenCanvas === "function") return new OffscreenCanvas(w, h);
    const c = document.createElement("canvas"); c.width = w; c.height = h; return c;
  }
  // ------------------------------------------------------------------ stage (docs/86)
  // Realistic per-terrain stage: sky and distant scenery, an apron of ground around a
  // stone-curbed board, textured tiles and the terrain cells painted in their own material.
  // Everything is procedural and cached per (terrain, weather, rows), so a frame only blits it.
  const STAGES = {
    plain: { title: "草原竞技场", sky: ["#7fa7c4", "#c9d8cf"], haze: "#b9c9bf", ridge: ["#6f8794", "#58705f"],
      trees: "#2f4a2c", ground: [92, 122, 64], apron: [70, 92, 52], tile: "grass", curb: [128, 120, 104], light: 1 },
    highland: { title: "高地竞技场", sky: ["#86a9c9", "#dfe2d6"], haze: "#c8cdc4", ridge: ["#7d8691", "#666d70"],
      trees: "#3c4a3a", ground: [118, 118, 86], apron: [96, 94, 72], tile: "drygrass", curb: [134, 128, 116], light: 1,
      special: "dais" },
    embers: { title: "余烬火山", sky: ["#1c0d0b", "#5a2414"], haze: "#6a2c1a", ridge: ["#2a1512", "#1d100e"],
      trees: null, ground: [66, 56, 52], apron: [44, 37, 35], tile: "basalt", curb: [70, 62, 58], light: 0.72,
      special: "lava", volcano: true },
    swamp: { title: "泥沼湿地", sky: ["#5e716c", "#9aa79a"], haze: "#9aa69a", ridge: ["#56665f", "#46564c"],
      trees: "#26352a", ground: [74, 86, 56], apron: [56, 66, 44], tile: "moss", curb: [96, 96, 84], light: 0.86,
      special: "water", mist: true },
    brambles: { title: "荆棘林地", sky: ["#4d6650", "#9db08f"], haze: "#8fa184", ridge: ["#4c5d48", "#3b4a37"],
      trees: "#1f3020", ground: [78, 104, 56], apron: [58, 78, 42], tile: "grass", curb: [112, 104, 90], light: 0.9,
      special: "thorns" },
    sanctum: { title: "圣域神殿", sky: ["#a9bdd6", "#efe9da"], haze: "#e1ddd0", ridge: ["#9aa3ad", "#868d93"],
      trees: null, ground: [170, 164, 150], apron: [132, 128, 116], tile: "marble", curb: [190, 182, 160], light: 1.06,
      special: "holy", columns: true },
    mana_spring: { title: "能量泉谷", sky: ["#26475a", "#7fa9a6"], haze: "#7ea3a0", ridge: ["#3a5862", "#2d4650"],
      trees: "#1e3a35", ground: [70, 104, 80], apron: [52, 80, 62], tile: "moss", curb: [104, 112, 104], light: 0.9,
      special: "spring", crystals: true },
  };
  const WEATHER_TINT = { rain: ["#24384a", 0.28], storm: ["#141c2a", 0.38], sun: ["#ffd98a", 0.12], sand: ["#c49a52", 0.22],
    snow: ["#e8f0f8", 0.18], hail: ["#d8e6f4", 0.16], fog: ["#c9d2cf", 0.16], aurora: ["#28305a", 0.22], gale: ["#9fb0b8", 0.10] };
  function stageOf(id) {
    for (const key of Object.keys(STAGES)) if (id && String(id).includes(key)) return [key, STAGES[key]];
    return ["plain", STAGES.plain];
  }
  const rgb = (c, k = 1, add = 0) => `rgb(${c.map((v) => Math.max(0, Math.min(255, Math.round(v * k + add)))).join(",")})`;

  const _noise = new Map();
  /** Tileable grayscale value noise (4 octaves), used as an overlay texture. */
  function noiseCanvas(seed, size = 128, base = 4) {
    const key = seed + ":" + size + ":" + base;
    if (_noise.has(key)) return _noise.get(key);
    const c = makeCanvas(size, size), g = c.getContext("2d");
    const img = g.createImageData ? g.createImageData(size, size) : null;
    if (!img || !img.data) { _noise.set(key, c); return c; }   // headless stub canvas: no texture
    const d = img.data;
    const lattice = (o, x, y, f) => rand(seed, o, ((x % f) + f) % f, ((y % f) + f) % f);
    for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
      let v = 0, amp = 0.55, total = 0;
      for (let o = 0; o < 4; o++) {
        const f = base << o, fx = x / size * f, fy = y / size * f, ix = Math.floor(fx), iy = Math.floor(fy);
        const tx = smooth(fx - ix), ty = smooth(fy - iy);
        const a = lattice(o, ix, iy, f), b = lattice(o, ix + 1, iy, f), cc = lattice(o, ix, iy + 1, f), dd = lattice(o, ix + 1, iy + 1, f);
        v += amp * lerp(lerp(a, b, tx), lerp(cc, dd, tx), ty); total += amp; amp *= 0.5;
      }
      const n = Math.round(v / total * 255), i = (y * size + x) * 4;
      d[i] = d[i + 1] = d[i + 2] = n; d[i + 3] = 255;
    }
    g.putImageData(img, 0, 0);
    _noise.set(key, c);
    return c;
  }
  function quadPath(g, pts) { g.beginPath(); pts.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y))); g.closePath(); }
  /** Overlay the noise texture inside the current clip (scale ~ perspective). */
  function grain(g, seed, alpha, scale = 1, mode = "overlay", base = 4) {
    const pattern = g.createPattern ? g.createPattern(noiseCanvas(seed, 128, base), "repeat") : null;
    if (!pattern) return;
    if (pattern && pattern.setTransform && typeof DOMMatrix === "function") pattern.setTransform(new DOMMatrix().scale(scale));
    g.save(); g.globalCompositeOperation = mode; g.globalAlpha = alpha; g.fillStyle = pattern; g.fillRect(0, 0, W, H); g.restore();
  }
  function cellQuad(q, r, rows, cols) {
    return [cellCorner(q, r, rows, cols), cellCorner(q + 1, r, rows, cols), cellCorner(q + 1, r + 1, rows, cols), cellCorner(q, r + 1, rows, cols)];
  }
  function boardEdgeX(y, side, rows, cols) {
    // x of the board's left (side=-1) / right (side=1) edge at screen height y
    const [x0, y0] = cellCorner(side < 0 ? 0 : cols, 0, rows, cols), [x1, y1] = cellCorner(side < 0 ? 0 : cols, rows, rows, cols);
    return lerp(x0, x1, clamp01((y - y0) / (y1 - y0)));
  }

  function paintSky(g, st, key) {
    const horizon = 168;
    const sky = g.createLinearGradient(0, 0, 0, horizon);
    sky.addColorStop(0, st.sky[0]); sky.addColorStop(1, st.sky[1]);
    g.fillStyle = sky; g.fillRect(0, 0, W, horizon + 10);
    if (st.volcano) {
      // distant volcano with a glowing crater and an ash plume
      g.fillStyle = "#170c0a"; quadPath(g, [[300, horizon], [430, 62], [500, 58], [640, horizon]]); g.fill();
      const glow = g.createRadialGradient(466, 60, 2, 466, 60, 90);
      glow.addColorStop(0, "rgba(255,140,60,0.75)"); glow.addColorStop(1, "rgba(255,90,30,0)");
      g.fillStyle = glow; g.fillRect(360, 0, 220, 160);
      for (let i = 0; i < 14; i++) {
        g.fillStyle = `rgba(40,26,24,${0.18 + rand("ash", i) * 0.2})`;
        g.beginPath(); g.ellipse(470 + (rand("ax", i) - 0.3) * 160 * (i / 14), 40 - i * 3, 30 + i * 6, 14 + i * 2, 0, 0, Math.PI * 2); g.fill();
      }
    }
    // two ridge lines with atmospheric haze
    st.ridge.forEach((color, layer) => {
      const base = horizon - 34 + layer * 18, amp = 26 - layer * 8;
      g.fillStyle = color; g.beginPath(); g.moveTo(0, horizon + 10);
      for (let x = 0; x <= W; x += 12) {
        const y = base - amp * (0.5 + 0.5 * Math.sin(x / (90 + layer * 40) + layer * 2 + rand("rg", key, layer) * 6))
          - amp * 0.6 * rand("rj", key, layer, Math.floor(x / 36));
        g.lineTo(x, y);
      }
      g.lineTo(W, horizon + 10); g.closePath(); g.fill();
      g.fillStyle = hexA(st.haze, 0.35 - layer * 0.12); g.fillRect(0, base - amp * 2, W, amp * 2 + 30);
    });
    if (st.columns) {
      // a ruined colonnade on the horizon
      for (let i = 0; i < 9; i++) {
        const x = 70 + i * 104 + rand("col", i) * 20, h = 70 + rand("ch", i) * 30, w = 16;
        const grad = g.createLinearGradient(x, 0, x + w, 0);
        grad.addColorStop(0, "#efe9dc"); grad.addColorStop(0.6, "#c9c2b2"); grad.addColorStop(1, "#9c9586");
        g.fillStyle = grad; g.fillRect(x, horizon - h, w, h);
        g.fillStyle = "#ddd5c4"; g.fillRect(x - 4, horizon - h - 6, w + 8, 7);
      }
    }
    if (st.trees) {
      // treeline: layered conifers, darker toward the viewer
      for (let layer = 0; layer < 2; layer++) {
        for (let i = 0; i < 34; i++) {
          const x = rand("tx", key, layer, i) * (W + 60) - 30, h = 34 + rand("th", key, layer, i) * 46 + layer * 12;
          const y = horizon + 6 + layer * 6, w = h * 0.42;
          const grad = g.createLinearGradient(x - w, 0, x + w, 0);
          grad.addColorStop(0, rgb(hexRgb(st.trees), 0.8 + layer * 0.1, 8)); grad.addColorStop(1, rgb(hexRgb(st.trees), 0.55));
          g.fillStyle = grad;
          g.beginPath(); g.moveTo(x, y - h); g.lineTo(x + w, y); g.lineTo(x - w, y); g.closePath(); g.fill();
        }
        g.fillStyle = hexA(st.haze, 0.18 - layer * 0.1); g.fillRect(0, horizon - 60, W, 80);
      }
    }
    if (st.crystals) {
      for (let i = 0; i < 7; i++) {
        const x = 60 + rand("cx", i) * 840, h = 30 + rand("chh", i) * 40, y = horizon + 8;
        const grad = g.createLinearGradient(x, y - h, x, y);
        grad.addColorStop(0, "rgba(170,255,240,0.9)"); grad.addColorStop(1, "rgba(60,150,150,0.6)");
        g.fillStyle = grad; g.beginPath(); g.moveTo(x, y - h); g.lineTo(x + 9, y); g.lineTo(x - 9, y); g.closePath(); g.fill();
      }
    }
  }
  function hexRgb(hex) { const n = parseInt(hex.slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; }

  function paintApron(g, st, key, rows, cols) {
    // ground beyond the board, slightly out of focus, receding into haze
    const top = 150;
    const grad = g.createLinearGradient(0, 158, 0, H);
    grad.addColorStop(0, rgb(st.apron, 0.78, 10)); grad.addColorStop(1, rgb(st.apron, 1.05));
    g.fillStyle = grad; g.fillRect(0, 158, W, H - 158);
    g.save(); g.beginPath(); g.rect(0, 158, W, H); g.clip();
    grain(g, "apron" + key, 0.45, 1.6, "overlay", 3);
    g.restore();
    g.fillStyle = hexA(st.haze, 0.22); g.fillRect(0, 158, W, 30);
    // props in the side wedges: rocks and shrubs
    for (let i = 0; i < 16; i++) {
      const side = i % 2 ? 1 : -1, y = top + 40 + rand("py", key, i) * (H - top - 60);
      const edge = boardEdgeX(y, side, rows, cols);
      const room = side < 0 ? edge - 24 : W - edge - 24;
      if (room < 24) continue;
      const x = side < 0 ? 12 + rand("px", key, i) * room : edge + 24 + rand("px", key, i) * room;
      const s = (0.55 + 0.45 * (y - top) / (H - top)) * (14 + rand("ps", key, i) * 16);
      if (st.special === "lava" || st.special === "holy" || rand("pk", key, i) < 0.45) paintRock(g, x, y, s, st);
      else paintShrub(g, x, y, s, st);
    }
  }
  function paintRock(g, x, y, s, st) {
    g.fillStyle = "rgba(0,0,0,0.28)"; g.beginPath(); g.ellipse(x + s * 0.2, y + s * 0.15, s * 1.1, s * 0.35, 0, 0, Math.PI * 2); g.fill();
    const base = st.special === "holy" ? [200, 194, 180] : st.special === "lava" ? [52, 44, 42] : [118, 112, 102];
    const grad = g.createLinearGradient(x - s, y - s, x + s, y + s * 0.3);
    grad.addColorStop(0, rgb(base, 1.25)); grad.addColorStop(1, rgb(base, 0.6));
    g.fillStyle = grad; g.beginPath();
    g.moveTo(x - s, y); g.quadraticCurveTo(x - s * 0.9, y - s * 0.8, x - s * 0.1, y - s * 0.9);
    g.quadraticCurveTo(x + s * 0.8, y - s * 0.7, x + s, y); g.closePath(); g.fill();
  }
  function paintShrub(g, x, y, s, st) {
    g.fillStyle = "rgba(0,0,0,0.25)"; g.beginPath(); g.ellipse(x, y + s * 0.1, s * 1.1, s * 0.32, 0, 0, Math.PI * 2); g.fill();
    const base = hexRgb(st.trees || "#2f4a2c");
    for (let i = 0; i < 6; i++) {
      const ox = (rand("sh", x, i) - 0.5) * s * 1.4, oy = -rand("shy", x, i) * s * 0.8, r = s * (0.45 + rand("shr", x, i) * 0.3);
      const grad = g.createRadialGradient(x + ox - r * 0.3, y + oy - r * 0.4, 1, x + ox, y + oy, r);
      grad.addColorStop(0, rgb(base, 1.9, 10)); grad.addColorStop(1, rgb(base, 0.9));
      g.fillStyle = grad; g.beginPath(); g.arc(x + ox, y + oy, r, 0, Math.PI * 2); g.fill();
    }
  }

  function paintCurb(g, st, rows, cols) {
    // a stone curb around the board: top band plus the front face under the near edge
    const c = [cellCorner(0, 0, rows, cols), cellCorner(cols, 0, rows, cols), cellCorner(cols, rows, rows, cols), cellCorner(0, rows, rows, cols)];
    const m = (p, k, dx, dy) => [p[0] + dx * k, p[1] + dy * k];
    const outer = [m(c[0], 9, -1, -0.8), m(c[1], 9, 1, -0.8), m(c[2], 14, 1, 0.5), m(c[3], 14, -1, 0.5)];
    g.save();
    g.beginPath(); outer.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y))); g.closePath();
    c.slice().reverse().forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y))); g.closePath();
    const grad = g.createLinearGradient(0, 140, 0, H);
    grad.addColorStop(0, rgb(st.curb, 0.82)); grad.addColorStop(1, rgb(st.curb, 1.08));
    g.fillStyle = grad; g.fill("evenodd");
    g.clip("evenodd"); grain(g, "curb", 0.5, 0.8, "overlay", 6);
    // block joints along the curb
    g.strokeStyle = "rgba(30,26,22,0.35)"; g.lineWidth = 1;
    for (let i = 1; i < 12; i++) {
      for (const [a, b, oa, ob] of [[c[0], c[1], outer[0], outer[1]], [c[3], c[2], outer[3], outer[2]]]) {
        const k = i / 12; g.beginPath(); g.moveTo(lerp(a[0], b[0], k), lerp(a[1], b[1], k)); g.lineTo(lerp(oa[0], ob[0], k), lerp(oa[1], ob[1], k)); g.stroke();
      }
    }
    g.restore();
    // inner shadow cast by the curb onto the board
    g.save(); quadPath(g, c); g.clip();
    g.strokeStyle = "rgba(0,0,0,0.35)"; g.lineWidth = 10; g.filter = "blur(4px)"; quadPath(g, c); g.stroke(); g.filter = "none";
    g.restore();
    // team colour strips on the far (enemy) and near (ally) curb
    g.lineWidth = 3;
    g.strokeStyle = "rgba(226,92,86,0.85)"; g.beginPath(); g.moveTo(...m(c[0], 5, -1, -0.8)); g.lineTo(...m(c[1], 5, 1, -0.8)); g.stroke();
    g.strokeStyle = "rgba(80,170,236,0.9)"; g.beginPath(); g.moveTo(...m(c[3], 8, -1, 0.5)); g.lineTo(...m(c[2], 8, 1, 0.5)); g.stroke();
  }

  function paintTile(g, st, key, q, r, rows, cols) {
    const quad = cellQuad(q, r, rows, cols), center = project(q, r, rows, cols), sc = center.scale;
    const vary = 0.92 + 0.16 * rand("tv", key, q, r);
    const depth = 0.84 + 0.2 * (r / rows);
    g.save(); quadPath(g, quad); g.clip();
    g.fillStyle = rgb(st.ground, vary * depth * st.light); g.fillRect(0, 0, W, H);
    grain(g, "tile" + key + st.tile, st.tile === "marble" ? 0.28 : 0.55, 0.55 + 0.5 * sc, "overlay", st.tile === "basalt" ? 8 : 5);
    const cx = center.x, cy = center.y - 18 * sc, spanX = 80 * sc, spanY = 34 * sc;
    if (st.tile === "grass" || st.tile === "drygrass" || st.tile === "moss") {
      const n = st.tile === "moss" ? 30 : 70;
      for (let i = 0; i < n; i++) {
        const x = cx + (rand("gb", key, q, r, i) - 0.5) * spanX * 1.3, y = cy + (rand("gy", key, q, r, i) - 0.5) * spanY * 1.5;
        const h = (2.5 + rand("gh", q, r, i) * 4) * sc, lean = (rand("gl", q, r, i) - 0.5) * 3 * sc;
        const light = rand("gc", q, r, i) < 0.5;
        g.strokeStyle = light ? rgb(st.ground, 1.35 * depth, 8) : rgb(st.ground, 0.62 * depth);
        g.lineWidth = Math.max(0.8, sc); g.beginPath(); g.moveTo(x, y); g.lineTo(x + lean, y - h); g.stroke();
      }
    } else if (st.tile === "marble") {
      g.strokeStyle = "rgba(120,110,95,0.18)"; g.lineWidth = 1;
      for (let i = 0; i < 3; i++) {
        g.beginPath(); let x = cx - spanX * 0.6, y = cy + (rand("mv", q, r, i) - 0.5) * spanY;
        g.moveTo(x, y); for (let j = 0; j < 5; j++) { x += spanX * 0.25; y += (rand("mj", q, r, i, j) - 0.5) * 10 * sc; g.lineTo(x, y); } g.stroke();
      }
    } else if (st.tile === "basalt") {
      g.strokeStyle = "rgba(10,8,8,0.45)"; g.lineWidth = Math.max(1, sc);
      for (let i = 0; i < 2; i++) {
        g.beginPath(); let x = cx + (rand("bx", q, r, i) - 0.5) * spanX, y = cy - spanY * 0.6;
        g.moveTo(x, y); for (let j = 0; j < 4; j++) { x += (rand("bj", q, r, i, j) - 0.5) * 18 * sc; y += spanY * 0.35; g.lineTo(x, y); } g.stroke();
      }
    }
    // bevel: light catches the far edge, the near edge falls into shade
    const lg = g.createLinearGradient(0, quad[0][1], 0, quad[2][1]);
    lg.addColorStop(0, "rgba(255,255,240,0.10)"); lg.addColorStop(0.5, "rgba(0,0,0,0)"); lg.addColorStop(1, "rgba(0,0,0,0.16)");
    g.fillStyle = lg; g.fillRect(0, 0, W, H);
    g.restore();
    g.strokeStyle = "rgba(20,24,16,0.30)"; g.lineWidth = 1; quadPath(g, quad); g.stroke();
  }

  function paintSpecial(g, st, cells, rows, cols) {
    for (const cell of cells) {
      const [q, r] = cell, quad = cellQuad(q, r, rows, cols), center = project(q, r, rows, cols), sc = center.scale;
      const cx = center.x, cy = center.y - 18 * sc;
      if (st.special === "dais") {
        // raised stone dais: lifted top face and a shaded front face
        const lift = 9 * sc, top = quad.map(([x, y]) => [x, y - lift]);
        g.fillStyle = "rgba(40,36,30,0.9)"; quadPath(g, [top[3], top[2], quad[2], quad[3]]); g.fill();
        g.save(); quadPath(g, top); g.clip();
        const grad = g.createLinearGradient(0, top[0][1], 0, top[2][1]);
        grad.addColorStop(0, "#a49c8a"); grad.addColorStop(1, "#7e7666");
        g.fillStyle = grad; g.fillRect(0, 0, W, H); grain(g, "dais", 0.6, 0.7, "overlay", 7);
        g.strokeStyle = "rgba(40,34,28,0.35)"; g.lineWidth = 1;
        g.beginPath(); g.moveTo(lerp(top[0][0], top[1][0], 0.5), lerp(top[0][1], top[1][1], 0.5)); g.lineTo(lerp(top[3][0], top[2][0], 0.5), lerp(top[3][1], top[2][1], 0.5)); g.stroke();
        g.restore();
        g.strokeStyle = "rgba(230,224,206,0.5)"; g.lineWidth = 1.2; g.beginPath(); g.moveTo(...top[0]); g.lineTo(...top[1]); g.stroke();
      } else if (st.special === "lava") {
        // cooled crust with a branching network of glowing fissures
        g.save(); quadPath(g, quad); g.clip();
        g.fillStyle = "rgba(24,12,10,0.5)"; g.fillRect(0, 0, W, H);
        const heat = g.createRadialGradient(cx, cy, 2, cx, cy, 52 * sc);
        heat.addColorStop(0, "rgba(255,96,30,0.22)"); heat.addColorStop(1, "rgba(255,60,20,0)");
        g.fillStyle = heat; g.fillRect(0, 0, W, H);
        g.lineCap = "round"; g.lineJoin = "round";
        const crack = (x, y, ang, len, depth, id) => {
          const pts = [[x, y]];
          for (let j = 0; j < 4; j++) {
            ang += (rand("la", q, r, id, j) - 0.5) * 1.1;
            x += Math.cos(ang) * len * sc / 4; y += Math.sin(ang) * len * sc * 0.42 / 4; pts.push([x, y]);
          }
          for (const [w, color] of [[5 * sc, "rgba(255,80,20,0.22)"], [1.8 * sc, "rgba(255,140,50,0.85)"], [0.7 * sc, "rgba(255,226,150,0.9)"]]) {
            g.strokeStyle = color; g.lineWidth = Math.max(0.6, w * (depth ? 0.6 : 1));
            g.beginPath(); pts.forEach(([px, py], k) => (k ? g.lineTo(px, py) : g.moveTo(px, py))); g.stroke();
          }
          if (!depth) { const mid = pts[2]; crack(mid[0], mid[1], ang + (rand("lb", q, r, id) < 0.5 ? 1.2 : -1.2), len * 0.5, 1, id + 7); }
        };
        crack(cx - 36 * sc, cy + (rand("ly", q, r) - 0.5) * 18 * sc, (rand("lt", q, r) - 0.5) * 0.8, 78, 0, 1);
        if (rand("l2", q, r) < 0.6) crack(cx + (rand("lx", q, r) - 0.5) * 30 * sc, cy - 16 * sc, 1.2 + (rand("lu", q, r) - 0.5), 40, 0, 2);
        g.restore();
      } else if (st.special === "water") {
        g.save(); quadPath(g, quad); g.clip();
        const grad = g.createLinearGradient(0, quad[0][1], 0, quad[2][1]);
        grad.addColorStop(0, "rgba(96,118,112,0.95)"); grad.addColorStop(0.35, "rgba(44,62,58,0.95)"); grad.addColorStop(1, "rgba(26,38,34,0.96)");
        g.fillStyle = grad; g.fillRect(0, 0, W, H);
        g.strokeStyle = "rgba(200,220,210,0.20)"; g.lineWidth = 1.2;
        for (let i = 0; i < 5; i++) { const y = cy + (rand("wv", q, r, i) - 0.5) * 30 * sc; g.beginPath(); g.moveTo(cx - 34 * sc, y); g.lineTo(cx + 34 * sc, y + 2 * sc); g.stroke(); }
        g.fillStyle = "rgba(90,110,60,0.8)";
        for (let i = 0; i < 5; i++) { g.beginPath(); g.ellipse(cx + (rand("lp", q, r, i) - 0.5) * 70 * sc, cy + (rand("lq", q, r, i) - 0.5) * 30 * sc, 5 * sc, 2.2 * sc, 0, 0, Math.PI * 2); g.fill(); }
        g.restore();
      } else if (st.special === "thorns") {
        g.strokeStyle = "rgba(70,46,30,0.95)"; g.lineWidth = Math.max(1, 1.4 * sc);
        for (let i = 0; i < 5; i++) {
          const x = cx + (rand("tb", q, r, i) - 0.5) * 70 * sc, y = cy + (rand("tc", q, r, i) - 0.3) * 26 * sc;
          paintShrub(g, x, y + 4 * sc, 7 * sc, { trees: "#25391f" });
          g.beginPath(); g.moveTo(x - 9 * sc, y); g.quadraticCurveTo(x, y - 12 * sc, x + 10 * sc, y - 2 * sc); g.stroke();
        }
      } else if (st.special === "holy") {
        g.save(); quadPath(g, quad); g.clip();
        g.fillStyle = "rgba(248,244,230,0.55)"; g.fillRect(0, 0, W, H);
        g.restore();
        g.strokeStyle = "rgba(214,176,92,0.85)"; g.lineWidth = 1.4;
        const inset = quad.map(([x, y]) => [lerp(x, cx, 0.18), lerp(y, cy + 10 * sc, 0.18)]);
        quadPath(g, inset); g.stroke();
      } else if (st.special === "spring") {
        g.save(); quadPath(g, quad); g.clip();
        const grad = g.createRadialGradient(cx, cy, 2, cx, cy, 60 * sc);
        grad.addColorStop(0, "rgba(170,255,245,0.95)"); grad.addColorStop(0.5, "rgba(60,180,190,0.85)"); grad.addColorStop(1, "rgba(30,90,100,0.9)");
        g.fillStyle = grad; g.fillRect(0, 0, W, H);
        g.restore();
        g.strokeStyle = "rgba(120,110,90,0.8)"; g.lineWidth = 2; quadPath(g, quad); g.stroke();
      }
    }
  }

  const _bgCache = new Map();
  function background(plan, weather) {
    const [key, st] = stageOf(plan.terrainId);
    const cacheKey = key + ":" + (weather || "clear") + ":" + plan.rows + ":" + plan.terrainCells.length;
    if (_bgCache.has(cacheKey)) return _bgCache.get(cacheKey);
    const c = makeCanvas(W, H), g = c.getContext("2d");
    const rows = plan.rows, cols = plan.cols;
    paintSky(g, st, key);
    paintApron(g, st, key, rows, cols);
    for (let r = 0; r < rows; r++) for (let q = 0; q < cols; q++) paintTile(g, st, key, q, r, rows, cols);
    if (st.special) paintSpecial(g, st, plan.terrainCells, rows, cols);
    paintCurb(g, st, rows, cols);
    // midline: a faint chalk line between the halves
    const m0 = cellCorner(0, rows / 2, rows, cols), m1 = cellCorner(cols, rows / 2, rows, cols);
    g.strokeStyle = "rgba(236,232,206,0.38)"; g.lineWidth = 2; g.setLineDash([12, 9]); g.beginPath(); g.moveTo(...m0); g.lineTo(...m1); g.stroke(); g.setLineDash([]);
    if (st.mist) { const mg = g.createLinearGradient(0, 140, 0, 330); mg.addColorStop(0, "rgba(200,212,204,0.30)"); mg.addColorStop(1, "rgba(200,212,204,0)"); g.fillStyle = mg; g.fillRect(0, 140, W, 190); }
    const tint = WEATHER_TINT[weather];
    if (tint) { g.fillStyle = hexA(tint[0], tint[1]); g.globalCompositeOperation = weather === "sun" ? "soft-light" : "source-over"; g.fillRect(0, 0, W, H); g.globalCompositeOperation = "source-over"; }
    if (weather === "snow" || weather === "hail") { g.fillStyle = "rgba(240,246,252,0.22)"; g.fillRect(0, 150, W, H - 150); }
    // key light from the upper left and a soft vignette
    const kl = g.createLinearGradient(0, 0, W, H);
    kl.addColorStop(0, "rgba(255,248,226,0.10)"); kl.addColorStop(1, "rgba(0,0,0,0.12)");
    g.fillStyle = kl; g.fillRect(0, 0, W, H);
    const vg = g.createRadialGradient(W / 2, H * 0.58, H * 0.4, W / 2, H * 0.58, H * 0.98);
    vg.addColorStop(0, "rgba(0,0,0,0)"); vg.addColorStop(1, "rgba(0,0,0,0.42)");
    g.fillStyle = vg; g.fillRect(0, 0, W, H);
    g.font = "600 15px 'PingFang SC', system-ui, sans-serif"; g.textAlign = "center";
    g.lineWidth = 3; g.strokeStyle = "rgba(10,14,12,0.55)"; g.strokeText(st.title, W / 2, 24);
    g.fillStyle = "rgba(246,244,226,0.92)"; g.fillText(st.title, W / 2, 24);
    g.font = "600 12px 'PingFang SC', system-ui, sans-serif";
    g.strokeText("敌方", 40, 182); g.fillStyle = "rgba(255,130,124,0.92)"; g.fillText("敌方", 40, 182);
    g.strokeText("我方", W - 40, H - 40); g.fillStyle = "rgba(120,196,250,0.95)"; g.fillText("我方", W - 40, H - 40);
    _bgCache.set(cacheKey, c);
    return c;
  }

  const _variant = new WeakMap();
  function spriteVariant(img, kind, color) {
    if (!img || !img.naturalWidth && !img.width) return null;
    let map = _variant.get(img);
    if (!map) { map = new Map(); _variant.set(img, map); }
    const key = kind + (color || "");
    if (map.has(key)) return map.get(key);
    const w = img.naturalWidth || img.width, h = img.naturalHeight || img.height;
    const c = makeCanvas(w, h), g = c.getContext("2d");
    g.drawImage(img, 0, 0);
    g.globalCompositeOperation = "source-in";
    g.fillStyle = kind === "white" ? "#ffffff" : color || "#000";
    g.fillRect(0, 0, w, h);
    map.set(key, c);
    return c;
  }

  function worldToScreen(cam, x, y) {
    return [(x - cam.fx) * cam.zoom + cam.fx + cam.shakeX, (y - cam.fy) * cam.zoom + cam.fy + cam.shakeY];
  }

  function paint(ctx, plan, list, images = {}, opts = {}) {
    const cam = list.camera;
    ctx.save();
    ctx.imageSmoothingEnabled = false;
    const byLayer = list.items.map((it, i) => [it.layer ?? 0, i, it]).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const applyCam = () => {
      ctx.setTransform(opts.dpr || 1, 0, 0, opts.dpr || 1, 0, 0);
      ctx.transform(cam.zoom, 0, 0, cam.zoom, cam.fx * (1 - cam.zoom) + cam.shakeX, cam.fy * (1 - cam.zoom) + cam.shakeY);
    };
    const screenSpace = () => ctx.setTransform(opts.dpr || 1, 0, 0, opts.dpr || 1, 0, 0);
    for (const [layer, , it] of byLayer) {
      if (layer >= 8 || it.op === "dim") screenSpace(); else applyCam();
      switch (it.op) {
        case "bg": {
          screenSpace();
          ctx.fillStyle = "#0b1d1b"; ctx.fillRect(0, 0, W, H);
          applyCam();
          ctx.drawImage(background(plan, it.weather), 0, 0);
          break;
        }
        case "decal": drawDecal(ctx, it); break;
        case "cell": {
          const a = cellCorner(it.col, it.row, it.rows, it.cols), b = cellCorner(it.col + 1, it.row, it.rows, it.cols);
          const c = cellCorner(it.col + 1, it.row + 1, it.rows, it.cols), d = cellCorner(it.col, it.row + 1, it.rows, it.cols);
          ctx.beginPath(); ctx.moveTo(...a); ctx.lineTo(...b); ctx.lineTo(...c); ctx.lineTo(...d); ctx.closePath();
          // The material is painted into the stage; here only a light animated touch keeps the area legible.
          const live = it.terrain && /embers|mana_spring|sanctum/.test(it.terrain);
          if (live) {
            ctx.globalCompositeOperation = "lighter";
            ctx.fillStyle = hexA(it.color, 0.05 + 0.08 * it.pulse); ctx.fill();
            ctx.globalCompositeOperation = "source-over";
          }
          ctx.strokeStyle = hexA(it.color, 0.22 + 0.12 * it.pulse); ctx.lineWidth = 1.2; ctx.stroke();
          break;
        }
        case "fx": drawFx(ctx, it); break;
        case "shadow": {
          ctx.fillStyle = `rgba(4,12,10,${it.alpha})`;
          ctx.beginPath(); ctx.ellipse(it.x, it.y, Math.max(4, it.w), Math.max(2, it.w * 0.3), 0, 0, Math.PI * 2); ctx.fill();
          break;
        }
        case "sprite": drawSprite(ctx, plan, it, images); break;
        case "glow": {
          const g = ctx.createRadialGradient(it.x, it.y, 0, it.x, it.y, it.r);
          g.addColorStop(0, hexA(it.color, it.alpha)); g.addColorStop(1, hexA(it.color, 0));
          ctx.globalCompositeOperation = "lighter"; ctx.fillStyle = g; ctx.beginPath(); ctx.arc(it.x, it.y, it.r, 0, Math.PI * 2); ctx.fill();
          ctx.globalCompositeOperation = "source-over";
          break;
        }
        case "dim": ctx.fillStyle = `rgba(4,8,10,${it.alpha})`; ctx.fillRect(0, 0, W, H); break;
        case "particle": drawParticle(ctx, it.kind, it.x, it.y, it.size, it.color, it.alpha, it.rot); break;
        case "projectile": drawProjectile(ctx, it); break;
        case "beam": drawBeam(ctx, it); break;
        case "ring": case "ellipse": {
          ctx.strokeStyle = hexA(it.color, it.alpha); ctx.lineWidth = it.width || 2;
          ctx.beginPath();
          if (it.op === "ring") ctx.ellipse(it.x, it.y, it.r, it.r * 0.4, 0, 0, Math.PI * 2);
          else ctx.ellipse(it.x, it.y, it.rx, it.ry, 0, 0, Math.PI * 2);
          ctx.stroke();
          break;
        }
        case "link": {
          const mx = (it.ax + it.bx) / 2, my = Math.min(it.ay, it.by) - 40;
          ctx.strokeStyle = hexA(it.color, it.alpha); ctx.lineWidth = 3; ctx.setLineDash([6, 5]);
          ctx.beginPath(); ctx.moveTo(it.ax, it.ay);
          const ex = lerp(it.ax, it.bx, it.k), ey = lerp(it.ay, it.by, it.k);
          ctx.quadraticCurveTo(lerp(it.ax, mx, it.k), lerp(it.ay, my, it.k), ex, ey); ctx.stroke(); ctx.setLineDash([]);
          drawParticle(ctx, "sparkle", ex, ey, 5, it.color, it.alpha, 0);
          break;
        }
        case "text": {
          ctx.globalAlpha = it.alpha; ctx.font = `700 ${it.size}px system-ui, sans-serif`; ctx.textAlign = "center";
          ctx.lineWidth = 3; ctx.strokeStyle = "rgba(10,20,24,0.8)"; ctx.strokeText(it.text, it.x, it.y);
          ctx.fillStyle = it.color; ctx.fillText(it.text, it.x, it.y); ctx.globalAlpha = 1;
          break;
        }
        case "weather": drawWeather(ctx, it); break;
        case "weatherGround": drawWeatherGround(ctx, it); break;
        case "ambient": drawAmbient(ctx, it); break;
        case "moment": drawMoment(ctx, it); break;
        case "starcast": drawStarCast(ctx, it); break;
        case "flash": ctx.fillStyle = hexA(it.color, it.alpha); ctx.fillRect(0, 0, W, H); break;
        case "bolt": drawBolt(ctx, it); break;
        case "bar": drawBar(ctx, cam, it); break;
        case "number": drawNumber(ctx, cam, it); break;
        case "label": drawLabel(ctx, cam, it); break;
        case "kocard": {
          const [x, y] = worldToScreen(cam, it.x, it.y);
          const k = it.age / 0.9, a = clamp01((1 - k) / 0.3);
          const sc = it.age < 0.12 ? 1.6 - 0.6 * ease("easeOutBack", it.age / 0.12) : 1;
          ctx.save(); ctx.translate(x, y - 20 - k * 10); ctx.scale(sc, sc); ctx.globalAlpha = a;
          ctx.fillStyle = it.team ? "#f96f6f" : "#57c1f7"; roundRect(ctx, -30, -13, 60, 24, 5); ctx.fill();
          ctx.fillStyle = "#14201f"; ctx.font = "800 15px system-ui, sans-serif"; ctx.textAlign = "center"; ctx.fillText("击倒", 0, 5);
          ctx.restore();
          break;
        }
        case "banner": drawBanner(ctx, plan, it, images); break;
      }
    }
    ctx.restore();
  }

  function hexA(hex, a) {
    if (!hex || hex[0] !== "#") return hex || `rgba(255,255,255,${a})`;
    const n = parseInt(hex.slice(1), 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${clamp01(a)})`;
  }
  function roundRect(ctx, x, y, w, h, r) {
    ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
  }

  /** Band-mesh deformation of one cel: feet stay planted (bottom band), the
   *  body leans/shears, the head band bobs, the belly widens, and a wobble
   *  ripples through the bands. `parts` is in source pixels, +lean = forward. */
  function drawBands(ctx, source, box, w, h, parts) {
    const N = 12;
    const headMask = (v) => (v < 0.38 ? 1 - smooth(v / 0.38) * 0.85 : Math.max(0, 0.15 * (1 - (v - 0.38) / 0.2)));
    const bellyMask = (v) => Math.exp(-Math.pow((v - 0.58) / 0.22, 2));
    const scale = w / box.w;
    const offX = (v) => (-(parts.lean || 0) * (1 - v) - (parts.head_x || 0) * headMask(v) + (parts.wobble || 0) * Math.sin((parts.phase || 0) + v * 7) * (1 - v)) * scale;
    const offY = (v) => (parts.head_y || 0) * headMask(v) * scale * (1 - v);
    for (let b = 0; b < N; b++) {
      const v0 = b / N, v1 = (b + 1) / N, vm = (v0 + v1) / 2;
      const y0 = -h + v0 * h + offY(v0), y1 = -h + v1 * h + offY(v1);
      const widen = 1 + (parts.belly || 0) / 100 * bellyMask(vm);
      const bw = w * widen;
      ctx.drawImage(source, box.x, box.y + box.h * v0, box.w, box.h / N, -bw / 2 + offX(vm), y0, bw, Math.max(0.5, y1 - y0) + 0.6);
    }
  }
  const smooth = (x) => { const t = clamp01(x); return t * t * (3 - 2 * t); };
  const partsActive = (parts) => !!parts && (Math.abs(parts.lean || 0) > 0.05 || Math.abs(parts.head_x || 0) > 0.05 || Math.abs(parts.head_y || 0) > 0.05 || Math.abs(parts.belly || 0) > 0.2 || Math.abs(parts.wobble || 0) > 0.05);

  function drawPmdSprite(ctx, plan, it, images) {
    const unit = plan.units[it.idx], f = it.pmd;
    const img = images[pmdAtlasUrl(plan, unit, f.shiny)] || images[pmdAtlasUrl(plan, unit, false)];
    if (!img) return false;
    const anim = unit.pmd.anims[f.anim], row = anim.dirs[String(f.dir)];
    const [sx, sy] = row.xy[f.frame], [tw, th] = anim.tile, anchor = row.anchor[f.frame];
    const sc = f.scale * (it.w / Math.max(1e-6, f.bodyHeight) || 1);
    ctx.save();
    ctx.translate(Math.round(it.x), Math.round(it.y));
    ctx.rotate((it.angle || 0) * Math.PI / 180);
    if (f.flip) ctx.scale(-1, 1);
    ctx.imageSmoothingEnabled = false;
    const box = { x: sx, y: sy, w: tw, h: th };
    const dx = -anchor[0] * sc, dy = -anchor[1] * sc, w = tw * sc, h = th * sc;
    const bands = partsActive(it.parts);
    const draw = (source, alpha) => {
      ctx.globalAlpha = alpha;
      if (bands) { ctx.save(); ctx.translate(dx + w / 2, dy + h); drawBands(ctx, source, box, w, h, it.parts); ctx.restore(); }
      else ctx.drawImage(source, sx, sy, tw, th, dx, dy, w, h);
    };
    if (it.ghost) draw(spriteVariant(img, "tint", it.tint) || img, it.alpha);
    else {
      if (it.dissolve > 0) {
        const n = 10;
        for (let b = 0; b < n; b++) {
          if (rand("dis", it.seed, b) * 0.6 + (b / n) * 0.4 < it.dissolve) continue;
          ctx.globalAlpha = it.alpha;
          ctx.drawImage(img, sx, sy + th * b / n, tw, th / n, dx + it.dissolve * (rand("dx", b) - 0.5) * 20, dy + h * b / n - it.dissolve * 12 * rand("dy", b), w, h / n + 0.5);
        }
      } else draw(img, it.alpha);
      if (unit.pmdShiny && !unit.pmd.shiny_atlas) draw(spriteVariant(img, "tint", "#ffe08a"), it.alpha * 0.18);
      if (it.tint && it.tintA > 0 && !it.dissolve) draw(spriteVariant(img, "tint", it.tint), it.alpha * it.tintA);
      if (it.flash > 0 && !it.dissolve) draw(spriteVariant(img, "white"), it.alpha * it.flash);
    }
    ctx.restore();
    return true;
  }

  function drawSprite(ctx, plan, it, images) {
    if (it.pmd && drawPmdSprite(ctx, plan, it, images)) return;
    const unit = plan.units[it.idx];
    const img = images[unit.sprite];
    ctx.save();
    ctx.translate(it.x, it.y);
    ctx.rotate(it.angle * Math.PI / 180);
    ctx.scale(it.flip ? -1 : 1, 1);
    ctx.globalAlpha = it.alpha;
    if (img && (img.naturalWidth || img.width)) {
      // Source rect = the cel's opaque bounds, so feet stand on the shadow.
      const box = (plan.boxes && plan.boxes[unit.sprite]) || { x: 0, y: 0, w: img.naturalWidth || img.width, h: img.naturalHeight || img.height };
      const content = Math.max(box.w, box.h);
      const w = box.w / content * it.w, h = box.h / content * it.h;
      const bands = partsActive(it.parts);
      const draw = (source, alpha) => {
        ctx.globalAlpha = alpha;
        if (bands) drawBands(ctx, source, box, w, h, it.parts);
        else ctx.drawImage(source, box.x, box.y, box.w, box.h, -w / 2, -h, w, h);
      };
      if (it.ghost) draw(spriteVariant(img, "tint", it.tint) || img, it.alpha);
      else {
        if (it.dissolve > 0) {
          // ordered dissolve: horizontal bands drop out and drift upward
          const bands = 14;
          for (let b = 0; b < bands; b++) {
            const cut = rand("dis", it.seed, b) * 0.6 + (b / bands) * 0.4;
            if (cut < it.dissolve) continue;
            ctx.drawImage(img, box.x, box.y + box.h * b / bands, box.w, box.h / bands,
              -w / 2 + it.dissolve * (rand("dx", b) - 0.5) * 20, -h + h * b / bands - it.dissolve * 12 * rand("dy", b), w, h / bands + 0.5);
          }
        } else draw(img, it.alpha);
        if (it.tint && it.tintA > 0 && !it.dissolve) draw(spriteVariant(img, "tint", it.tint), it.alpha * it.tintA);
        if (it.flash > 0 && !it.dissolve) draw(spriteVariant(img, "white"), it.alpha * it.flash);
      }
    } else {
      ctx.fillStyle = unit.team ? "#f96f6f" : "#57c1f7";
      ctx.beginPath(); ctx.ellipse(0, -it.h * 0.4, it.w * 0.3, it.h * 0.35, 0, 0, Math.PI * 2); ctx.fill();
    }
    ctx.restore();
  }

  function drawParticle(ctx, kind, x, y, size, color, alpha, rot) {
    if (alpha <= 0.01) return;
    ctx.globalAlpha = clamp01(alpha);
    ctx.fillStyle = color; ctx.strokeStyle = color;
    switch (kind) {
      case "ember": case "flame": case "mote": case "spark":
        ctx.globalCompositeOperation = "lighter";
        ctx.fillRect(x - size / 2, y - size / 2, size, size);
        ctx.globalCompositeOperation = "source-over"; break;
      case "droplet": case "bubble":
        ctx.beginPath(); ctx.arc(x, y, size * 0.6, 0, Math.PI * 2);
        if (kind === "bubble") { ctx.lineWidth = 1.5; ctx.stroke(); } else ctx.fill(); break;
      case "arc": {
        ctx.lineWidth = 2; ctx.globalCompositeOperation = "lighter"; ctx.beginPath(); ctx.moveTo(x, y);
        let px = x, py = y;
        for (let i = 0; i < 4; i++) { px += Math.cos(rot + i * 1.7) * size / 3; py += Math.sin(rot + i * 2.3) * size / 3; ctx.lineTo(px, py); }
        ctx.stroke(); ctx.globalCompositeOperation = "source-over"; break;
      }
      case "leaf": case "shard": case "slash": case "debris": {
        ctx.save(); ctx.translate(x, y); ctx.rotate(rot);
        ctx.beginPath();
        if (kind === "leaf") { ctx.ellipse(0, 0, size, size * 0.45, 0, 0, Math.PI * 2); }
        else if (kind === "shard") { ctx.moveTo(-size * 0.3, 0); ctx.lineTo(0, -size); ctx.lineTo(size * 0.3, 0); ctx.lineTo(0, size * 0.4); }
        else if (kind === "slash") { ctx.moveTo(-size, -1); ctx.lineTo(size, -2); ctx.lineTo(size * 0.6, 2); ctx.lineTo(-size, 1); }
        else { ctx.moveTo(-size / 2, -size / 3); ctx.lineTo(size / 2, -size / 2); ctx.lineTo(size / 3, size / 2); ctx.lineTo(-size / 2, size / 3); }
        ctx.closePath(); ctx.fill(); ctx.restore(); break;
      }
      case "wisp": case "gust": case "ring": case "impact_ring":
        ctx.lineWidth = kind === "gust" ? 2 : 2.5;
        ctx.beginPath();
        if (kind === "gust") ctx.arc(x, y, size, rot, rot + 2.2);
        else ctx.ellipse(x, y, size, size * (kind === "wisp" ? 1.2 : 0.55), 0, 0, Math.PI * 2);
        if (kind === "wisp") { ctx.globalCompositeOperation = "lighter"; ctx.fill(); ctx.globalCompositeOperation = "source-over"; } else ctx.stroke();
        break;
      case "dust":
        ctx.beginPath(); ctx.arc(x, y, size, 0, Math.PI * 2); ctx.fill(); break;
      default: { // sparkle
        ctx.globalCompositeOperation = "lighter";
        ctx.beginPath(); ctx.moveTo(x, y - size * 1.6); ctx.lineTo(x + size * 0.4, y); ctx.lineTo(x, y + size * 1.6); ctx.lineTo(x - size * 0.4, y); ctx.closePath(); ctx.fill();
        ctx.beginPath(); ctx.moveTo(x - size * 1.6, y); ctx.lineTo(x, y + size * 0.4); ctx.lineTo(x + size * 1.6, y); ctx.lineTo(x, y - size * 0.4); ctx.closePath(); ctx.fill();
        ctx.globalCompositeOperation = "source-over";
      }
    }
    ctx.globalAlpha = 1;
  }

  /** Deterministic particle burst: positions are closed-form functions of age. */
  function burst(ctx, it, kind, count, radius, opts = {}) {
    const mat = it.material || {};
    const life = opts.life || 1;
    for (let i = 0; i < count; i++) {
      const r1 = rand(it.seed, i, 1), r2 = rand(it.seed, i, 2), r3 = rand(it.seed, i, 3);
      const ang = (opts.cone != null ? it.dir + (r1 - 0.5) * opts.cone : r1 * Math.PI * 2);
      const sp = radius * (0.45 + 0.75 * r2);
      const k = clamp01((it.raw ?? it.k) / life * (0.7 + 0.5 * r3));
      const d = sp * ease("easeOutCubic", k);
      const g = (mat.gravity || opts.gravity || 0) * 0.0006 * radius * k * k * 60;
      const x = it.x + Math.cos(ang) * d, y = it.y + Math.sin(ang) * d * 0.75 + g;
      const size = (mat.size ? lerp(mat.size[0], mat.size[1], r3) : 3) * (opts.scale || 1);
      drawParticle(ctx, kind, x, y, size * (1 - 0.4 * k), it.pal[r2 < 0.5 ? 1 : 2], (1 - k) * (opts.alpha || 1), ang + k * 4 * (r3 - 0.5));
    }
  }

  function drawFx(ctx, it) {
    const { pal, k } = it;
    const S = it.size;
    switch (it.shape) {
      case "converge": case "spiral": case "sparks": {
        for (let i = 0; i < it.count; i++) {
          const a0 = rand(it.seed, i) * Math.PI * 2 + (it.shape === "spiral" ? k * 4 : 0);
          const r = S * (1 - k) * (0.6 + 0.6 * rand(it.seed, i, 7)) + 4;
          drawParticle(ctx, it.particle || "sparkle", it.x + Math.cos(a0) * r, it.y + Math.sin(a0) * r * 0.7, 3 + 2 * k, pal[i % 2 ? 1 : 2], 0.4 + 0.6 * k, a0);
        }
        glowDot(ctx, it.x, it.y, S * 0.35 * k + 4, pal[0], 0.3 + 0.5 * k);
        break;
      }
      case "glow": glowDot(ctx, it.x, it.y, S * (0.4 + 0.4 * k), pal[1], 0.2 + 0.5 * k); break;
      case "ring": {
        ctx.strokeStyle = hexA(pal[1], 1 - k); ctx.lineWidth = 3 + 3 * (1 - k);
        ctx.beginPath(); ctx.ellipse(it.x, it.y, S * (0.3 + k), S * (0.3 + k) * 0.55, 0, 0, Math.PI * 2); ctx.stroke();
        break;
      }
      case "burst": {
        glowDot(ctx, it.x, it.y, S * (0.3 + 0.5 * k), pal[0], 0.9 * (1 - k));
        burst(ctx, it, it.particle || "sparkle", it.count, S * 1.3);
        break;
      }
      case "flash": glowDot(ctx, it.x, it.y, S * (0.6 + 0.8 * k), "#ffffff", 0.95 * (1 - k)); break;
      case "slash_arc": {
        const sweep = Math.PI * 0.9, r = S * 0.62;
        const a0 = (it.dir || 0) - Math.PI / 2 - sweep / 2 + (rand(it.seed) - 0.5) * 0.8;
        const head = a0 + sweep * clamp01(k * 1.6), tail = a0 + sweep * clamp01((k - 0.25) * 1.6);
        ctx.globalCompositeOperation = "lighter";
        for (const [wdt, col, al] of [[10, pal[2], 0.55], [5, pal[1], 0.9], [2, pal[0], 1]]) {
          ctx.strokeStyle = hexA(col, al * (1 - k * 0.7)); ctx.lineWidth = wdt; ctx.lineCap = "round";
          ctx.beginPath(); ctx.ellipse(it.x, it.y, r, r * 0.7, 0, Math.max(a0, tail), Math.max(a0 + 0.01, head)); ctx.stroke();
        }
        ctx.globalCompositeOperation = "source-over";
        break;
      }
      case "cross": {
        ctx.globalCompositeOperation = "lighter"; ctx.lineCap = "round";
        const L = S * (0.4 + 0.5 * k);
        for (const ang of [0.6, -0.6]) {
          ctx.strokeStyle = hexA(pal[1], 1 - k); ctx.lineWidth = 6 * (1 - k) + 1;
          ctx.beginPath(); ctx.moveTo(it.x - Math.cos(ang) * L, it.y - Math.sin(ang) * L); ctx.lineTo(it.x + Math.cos(ang) * L, it.y + Math.sin(ang) * L); ctx.stroke();
        }
        ctx.globalCompositeOperation = "source-over";
        break;
      }
      case "shards": case "splash": case "petals": case "sparks_burst":
        burst(ctx, it, it.shape === "shards" ? "debris" : it.shape === "splash" ? (it.particle || "droplet") : it.shape === "petals" ? "leaf" : "spark", it.count, S * 1.4, { gravity: 300 });
        break;
      case "sparks2": break;
      case "dust": burst(ctx, { ...it, raw: it.k }, "dust", it.count, S, { alpha: 0.5 }); break;
      case "heal_plus": case "sparkle_up": {
        for (let i = 0; i < it.count; i++) {
          const r1 = rand(it.seed, i), r2 = rand(it.seed, i, 3);
          const kk = clamp01(k * 1.2 - r2 * 0.3);
          const x = it.x + (r1 - 0.5) * S * 1.2, y = it.y + S * 0.4 - kk * S * 1.3;
          if (it.shape === "heal_plus") {
            ctx.globalAlpha = 1 - kk; ctx.fillStyle = pal[2];
            const z = 4 + 3 * r2; ctx.fillRect(x - z, y - z / 3, z * 2, z / 1.5); ctx.fillRect(x - z / 3, y - z, z / 1.5, z * 2); ctx.globalAlpha = 1;
          } else drawParticle(ctx, "sparkle", x, y, 3, pal[1], 1 - kk, 0);
        }
        break;
      }
      case "ring_rise": {
        for (let i = 0; i < 2; i++) {
          const kk = (k + i * 0.5) % 1;
          ctx.strokeStyle = hexA(pal[1], (1 - kk) * 0.9); ctx.lineWidth = 2.5;
          ctx.beginPath(); ctx.ellipse(it.x, (it.fy || it.y) - kk * S * 1.4, S * 0.55, S * 0.18, 0, 0, Math.PI * 2); ctx.stroke();
        }
        break;
      }
      case "shield_dome": {
        const a = (it.alpha ?? 1) * (k < 0.15 ? k / 0.15 : 1 - Math.max(0, (k - 0.6) / 0.4));
        const y = it.fy || it.y;
        ctx.strokeStyle = hexA(pal[1], a); ctx.lineWidth = 2.5; ctx.fillStyle = hexA(pal[2], a * 0.18);
        ctx.beginPath(); ctx.ellipse(it.x, y - S * 0.5, S * 0.75, S * 0.85, 0, Math.PI, 0); ctx.ellipse(it.x, y - S * 0.5, S * 0.75, S * 0.2, 0, 0, Math.PI); ctx.fill(); ctx.stroke();
        for (let i = 0; i < 6; i++) { const ang = Math.PI + (i + 0.5) / 6 * Math.PI; ctx.beginPath(); ctx.moveTo(it.x, y - S * 0.5 - S * 0.85); ctx.lineTo(it.x + Math.cos(ang) * S * 0.75, y - S * 0.5 + Math.sin(ang) * S * 0.85); ctx.strokeStyle = hexA(pal[0], a * 0.35); ctx.lineWidth = 1; ctx.stroke(); }
        break;
      }
      // ---- link silhouettes (A -> B)
      case "fork": drawFork(ctx, it, pal, k); break;
      case "stream": {
        // particles run from A to B along a bowed curve (drain: target -> caster)
        const n = it.count || 12, bow = Math.min(60, Math.hypot(it.bx - it.x, it.by - it.y) * 0.25);
        for (let i = 0; i < n; i++) {
          const q = ((k * 1.6) - i / n * 0.7);
          if (q < 0 || q > 1) continue;
          const wob = Math.sin(i * 2.3 + q * 6) * 8 * (1 - q);
          const x = lerp(it.x, it.bx, q), y = lerp(it.y, it.by, q) - Math.sin(Math.PI * q) * bow + wob;
          glowDot(ctx, x, y, 7 + 3 * (1 - q), pal[1], 0.45);
          drawParticle(ctx, i % 3 ? "mote" : it.particle || "sparkle", x, y, 4 + 3 * (1 - q), pal[i % 2 ? 2 : 1], 0.95 * (1 - Math.abs(q - 0.5) * 0.5), q * 6);
        }
        glowDot(ctx, it.bx, it.by, it.size * 0.6 * clamp01(k * 2), pal[1], 0.5 * (1 - k));
        break;
      }
      case "tether": {
        const alpha = 1 - k;
        ctx.save(); ctx.globalCompositeOperation = "lighter"; ctx.setLineDash([8, 6]); ctx.lineDashOffset = -k * 60;
        ctx.strokeStyle = hexA(pal[1], alpha); ctx.lineWidth = 3;
        ctx.beginPath(); ctx.moveTo(it.x, it.y); ctx.quadraticCurveTo((it.x + it.bx) / 2, Math.min(it.y, it.by) - 30, it.bx, it.by); ctx.stroke();
        ctx.restore();
        break;
      }
      case "hop_arc": {
        const reach = clamp01(k * 1.8), mx = (it.x + it.bx) / 2, my = Math.min(it.y, it.by) - 46;
        ctx.save(); ctx.globalCompositeOperation = "lighter"; ctx.strokeStyle = hexA(pal[1], 1 - k * 0.8); ctx.lineWidth = 3; ctx.lineCap = "round";
        ctx.beginPath();
        for (let i = 0; i <= 12; i++) { const q = i / 12 * reach; const x = (1 - q) * (1 - q) * it.x + 2 * (1 - q) * q * mx + q * q * it.bx, y = (1 - q) * (1 - q) * it.y + 2 * (1 - q) * q * my + q * q * it.by; i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); }
        ctx.stroke(); ctx.restore();
        break;
      }
      // ---- aura silhouettes
      case "hex_dome": {
        const a = (it.alpha ?? 1) * (k < 0.12 ? k / 0.12 : 1 - Math.max(0, (k - 0.65) / 0.35));
        const R = S * 0.95 * (k < 0.12 ? 0.6 + 0.4 * ease("easeOutBack", k / 0.12) : 1), cy = (it.fy || it.y) - R * 0.95;
        ctx.save(); ctx.globalCompositeOperation = "lighter";
        for (let ring = 0; ring < 3; ring++) for (let i = 0; i < 6 + ring * 2; i++) {
          const ang = Math.PI + (i + 0.5) / (6 + ring * 2) * Math.PI, rr = R * (0.45 + ring * 0.28);
          const hx = it.x + Math.cos(ang) * rr, hy = cy + Math.sin(ang) * rr * 0.95 + R * 0.35;
          hexPath(ctx, hx, hy, R * 0.17);
          const lit = (Math.sin(it.raw * 9 + i + ring * 2) + 1) / 2;
          ctx.fillStyle = hexA(pal[2], a * (0.1 + 0.18 * lit)); ctx.fill();
          ctx.strokeStyle = hexA(pal[0], a * 0.85); ctx.lineWidth = 1.5; ctx.stroke();
        }
        ctx.strokeStyle = hexA(pal[1], a); ctx.lineWidth = 2.5;
        ctx.beginPath(); ctx.ellipse(it.x, cy + R * 0.35, R * 1.05, R * 0.3, 0, 0, Math.PI * 2); ctx.stroke();
        ctx.restore();
        break;
      }
      case "thorn_shell": {
        const a = (it.alpha ?? 1) * (1 - Math.max(0, (k - 0.6) / 0.4));
        const R = S * 0.6, cy = (it.fy || it.y) - S * 0.45;
        ctx.fillStyle = hexA(pal[2], a);
        for (let i = 0; i < 12; i++) {
          const ang = i / 12 * Math.PI * 2 + it.raw * 1.5, grow = ease("easeOutBack", clamp01(k * 3));
          const x0 = it.x + Math.cos(ang) * R, y0 = cy + Math.sin(ang) * R * 0.75;
          const x1 = it.x + Math.cos(ang) * (R + 14 * grow), y1 = cy + Math.sin(ang) * (R + 14 * grow) * 0.75;
          ctx.beginPath(); ctx.moveTo(x0 + Math.cos(ang + 1.57) * 4, y0 + Math.sin(ang + 1.57) * 3); ctx.lineTo(x1, y1); ctx.lineTo(x0 - Math.cos(ang + 1.57) * 4, y0 - Math.sin(ang + 1.57) * 3); ctx.closePath(); ctx.fill();
        }
        break;
      }
      case "cross_glyph": {
        const kk = ease("easeOutBack", clamp01(k * 2.5)), a = 1 - Math.max(0, (k - 0.55) / 0.45), z = S * 0.32 * kk, y = it.y - k * S * 0.6;
        ctx.save(); ctx.globalAlpha = a; ctx.fillStyle = pal[2]; ctx.strokeStyle = pal[0]; ctx.lineWidth = 2;
        ctx.beginPath(); ctx.rect(it.x - z, y - z / 3, z * 2, z / 1.5); ctx.rect(it.x - z / 3, y - z, z / 1.5, z * 2); ctx.fill(); ctx.stroke();
        ctx.restore(); glowDot(ctx, it.x, y, z * 2.2, pal[1], 0.5 * a);
        break;
      }
      case "motes_rise": {
        for (let i = 0; i < (it.count || 10); i++) {
          const r1 = rand(it.seed, i), r2 = rand(it.seed, i, 4), kk = clamp01(k * 1.3 - r2 * 0.3);
          const x = it.x + Math.sin(r1 * 6 + kk * 5) * S * 0.45, y = (it.fy || it.y + S * 0.5) - kk * S * 1.6;
          glowDot(ctx, x, y, 8, pal[1], (1 - kk) * 0.5);
          drawParticle(ctx, "mote", x, y, 4 + 2 * r2, pal[i % 2 ? 1 : 0], (1 - kk), 0);
        }
        break;
      }
      case "cleanse_spiral": {
        for (let i = 0; i < 14; i++) {
          const q = clamp01(k * 1.4 - i / 14 * 0.4), ang = q * 9 + i * 0.45, r = S * 0.55 * (1 - q * 0.5);
          drawParticle(ctx, "sparkle", it.x + Math.cos(ang) * r, (it.fy || it.y) - q * S * 1.5 + Math.sin(ang) * r * 0.3, 2.5, pal[0], 1 - q, 0);
        }
        // dark specks shaken off and falling
        for (let i = 0; i < 6; i++) {
          const q = clamp01(k * 1.5 - 0.2), ang = rand(it.seed, i) * Math.PI * 2;
          drawParticle(ctx, "dust", it.x + Math.cos(ang) * S * 0.3 * (1 + q), it.y + Math.sin(ang) * S * 0.2 + q * q * 30, 2.5, "#4a3a58", 0.8 * (1 - q), 0);
        }
        break;
      }
      case "energy_orbs": {
        for (let i = 0; i < 3; i++) {
          const ang = it.raw * 8 + i * 2.09, r = S * 0.6 * (1 - ease("easeInQuad", k));
          const x = it.x + Math.cos(ang) * r, y = it.y + Math.sin(ang) * r * 0.45;
          glowDot(ctx, x, y, 7 + 4 * (1 - k), pal[1], 0.95); drawParticle(ctx, "arc", x, y, 10, pal[0], 0.7, ang * 3);
        }
        if (k > 0.75) glowDot(ctx, it.x, it.y, S * 0.7 * (k - 0.75) * 4, pal[0], (1 - k) * 4 * 0.6);
        break;
      }
      case "shout_rings": {
        // ")))" arcs on both sides of the body, travelling outward
        ctx.save(); ctx.lineCap = "round";
        for (let i = 0; i < 3; i++) {
          const q = (k * 1.4 - i * 0.18); if (q < 0 || q > 1) continue;
          const r = S * (0.35 + q * 0.9);
          ctx.strokeStyle = hexA(pal[1], (1 - q)); ctx.lineWidth = 4 * (1 - q) + 1.5;
          for (const side of [0, Math.PI]) { ctx.beginPath(); ctx.ellipse(it.x, it.y, r, r * 0.75, 0, side - 0.6, side + 0.6); ctx.stroke(); }
        }
        ctx.restore();
        break;
      }
      case "mark": {
        // targeting reticle that snaps shut
        const kk = ease("easeOutCubic", clamp01(k * 2.2)), R = S * (0.75 - 0.3 * kk), a = 1 - Math.max(0, (k - 0.6) / 0.4);
        ctx.save(); ctx.strokeStyle = hexA(pal[2], a); ctx.lineWidth = 2.5; ctx.translate(it.x, it.y); ctx.rotate((1 - kk) * 1.2);
        ctx.beginPath(); ctx.arc(0, 0, R, 0, Math.PI * 2); ctx.stroke();
        for (let i = 0; i < 4; i++) { ctx.rotate(Math.PI / 2); ctx.beginPath(); ctx.moveTo(R * 0.55, 0); ctx.lineTo(R * 1.3, 0); ctx.stroke(); }
        ctx.restore();
        break;
      }
      case "buff_arrows": {
        ctx.save(); ctx.lineWidth = 3; ctx.lineJoin = "round";
        for (let i = 0; i < 3; i++) {
          const q = clamp01(k * 1.3 - i * 0.15), x = it.x + (i - 1) * S * 0.35, y = (it.fy || it.y) - q * S * 1.3;
          ctx.strokeStyle = hexA(pal[1], 1 - q); ctx.beginPath(); ctx.moveTo(x - 7, y + 6); ctx.lineTo(x, y - 2); ctx.lineTo(x + 7, y + 6); ctx.stroke();
        }
        ctx.restore();
        break;
      }
      case "stun_stars": {
        for (let i = 0; i < 4; i++) {
          const ang = it.raw * 10 + i * Math.PI / 2;
          drawParticle(ctx, "sparkle", it.x + Math.cos(ang) * S * 0.45, it.y - S * 0.45 + Math.sin(ang) * S * 0.12, 4, pal[0], 1 - k, 0);
        }
        break;
      }
      // ---- ground silhouettes
      case "rune_circle": {
        const a = Math.min(1, it.raw * 4) * (1 - Math.max(0, (it.raw - 0.8) / 0.2));
        ctx.save(); ctx.translate(it.x, it.y); ctx.scale(1, 0.34); ctx.rotate(it.raw * 3);
        ctx.strokeStyle = hexA(pal[1], a * 0.9); ctx.lineWidth = 2.5;
        ctx.beginPath(); ctx.arc(0, 0, S, 0, Math.PI * 2); ctx.stroke();
        ctx.beginPath(); ctx.arc(0, 0, S * 0.72, 0, Math.PI * 2); ctx.stroke();
        ctx.beginPath(); for (let i = 0; i <= 6; i++) { const ang = i * 4 * Math.PI / 6; ctx.lineTo(Math.cos(ang) * S * 0.72, Math.sin(ang) * S * 0.72); } ctx.stroke();
        ctx.restore();
        break;
      }
      case "ring_expand": {
        const kk = ease("easeOutCubic", it.raw ?? k), a = it.alpha ?? 1;
        ctx.save();
        ctx.fillStyle = hexA(pal[2], 0.22 * (1 - kk) * a);
        ctx.beginPath(); ctx.ellipse(it.x, it.y, S * (0.3 + kk), S * (0.3 + kk) * 0.34, 0, 0, Math.PI * 2); ctx.fill();
        for (const [f, w] of [[1, 6], [0.72, 3]]) { ctx.strokeStyle = hexA(pal[f === 1 ? 1 : 0], (1 - kk) * a); ctx.lineWidth = w * (1 - kk) + 1.5; ctx.beginPath(); ctx.ellipse(it.x, it.y, S * (0.2 + kk * f), S * (0.2 + kk * f) * 0.34, 0, 0, Math.PI * 2); ctx.stroke(); }
        ctx.restore();
        break;
      }
      case "debris": {
        for (let i = 0; i < (it.count || 10); i++) {
          const r1 = rand(it.seed, i), r2 = rand(it.seed, i, 2), q = clamp01((it.raw ?? k) * (0.9 + 0.3 * r2));
          const ang = r1 * Math.PI * 2, d = S * (0.4 + 0.8 * r2) * q;
          const x = it.x + Math.cos(ang) * d, y = it.y + Math.sin(ang) * d * 0.34 - Math.sin(Math.PI * q) * S * (0.5 + r2 * 0.6);
          drawParticle(ctx, "debris", x, y, 3 + 4 * r2, pal[i % 2 ? 2 : 3], 1 - q * 0.7, q * 8 + r1 * 6);
        }
        break;
      }
      case "vines_grow": {
        const grow = ease("easeOutBack", clamp01((it.raw ?? k) * 5)), a = Math.max(it.alpha ?? 1, 1 - Math.max(0, ((it.raw ?? k) - 0.7) / 0.3));
        ctx.save(); ctx.lineCap = "round"; ctx.globalAlpha = clamp01(a);
        for (let i = 0; i < 5; i++) {
          const ang = i / 5 * Math.PI * 2 + rand(it.seed, i), bx = it.x + Math.cos(ang) * S * 0.55, by = it.y + Math.sin(ang) * S * 0.18;
          const h = S * (0.7 + 0.5 * rand(it.seed, i, 3)) * grow, lean = (it.x - bx) * 0.6;
          ctx.strokeStyle = pal[3]; ctx.lineWidth = 5; ctx.beginPath(); ctx.moveTo(bx, by); ctx.quadraticCurveTo(bx + lean * 0.2 + 10 * Math.sin(i), by - h * 0.6, bx + lean, by - h); ctx.stroke();
          ctx.strokeStyle = pal[2]; ctx.lineWidth = 3; ctx.stroke();
          ctx.fillStyle = pal[1]; ctx.beginPath(); ctx.ellipse(bx + lean * 0.6, by - h * 0.62, 5 * grow, 2.5 * grow, ang, 0, Math.PI * 2); ctx.fill();
        }
        ctx.restore();
        break;
      }
      // ---- impact silhouettes
      case "shove": {
        const dir = it.dir || 0, ux = Math.cos(dir), uy = Math.sin(dir);
        ctx.save(); ctx.lineCap = "round"; ctx.globalCompositeOperation = "lighter";
        for (let i = 0; i < 5; i++) {
          const off = (i - 2) * 9, q = clamp01(k * 1.6 - i * 0.06);
          const x0 = it.x - ux * S * 0.9 - uy * off, y0 = it.y - uy * S * 0.9 + ux * off;
          ctx.strokeStyle = hexA(pal[i % 2 ? 1 : 0], (1 - q) * 0.9); ctx.lineWidth = 3;
          ctx.beginPath(); ctx.moveTo(x0 + ux * S * q, y0 + uy * S * q); ctx.lineTo(x0 + ux * S * (q + 0.7), y0 + uy * S * (q + 0.7)); ctx.stroke();
        }
        ctx.restore();
        burst(ctx, { ...it, dir: dir + Math.PI, material: { gravity: 60, size: [3, 7] }, pal: TYPE_COLORS.GROUND }, "dust", 8, S * 0.9, { cone: 1.4, alpha: 0.6 });
        break;
      }
      case "pierce_line": {
        const dir = it.dir || 0, ux = Math.cos(dir), uy = Math.sin(dir), L = S * 2.2, reach = clamp01(k * 3);
        ctx.save(); ctx.globalCompositeOperation = "lighter"; ctx.lineCap = "round";
        for (const [w, c, al] of [[10, pal[2], 0.45], [4, pal[1], 0.9], [1.5, pal[0], 1]]) {
          ctx.strokeStyle = hexA(c, al * (1 - k)); ctx.lineWidth = w;
          ctx.beginPath(); ctx.moveTo(it.x - ux * L * 0.5, it.y - uy * L * 0.5); ctx.lineTo(it.x - ux * L * 0.5 + ux * L * reach, it.y - uy * L * 0.5 + uy * L * reach); ctx.stroke();
        }
        ctx.restore();
        break;
      }
      case "execute_slash": {
        ctx.save(); ctx.globalCompositeOperation = "lighter"; ctx.lineCap = "round";
        const L = S * 0.9;
        [[-0.8, 0], [0.8, 0.12]].forEach(([ang, lag]) => {
          const q = clamp01((k - lag) * 3);
          if (q <= 0) return;
          for (const [w, c, al] of [[12, pal[2], 0.5], [5, pal[1], 0.9], [2, "#ffffff", 1]]) {
            ctx.strokeStyle = hexA(c, al * (1 - k)); ctx.lineWidth = w;
            ctx.beginPath(); ctx.moveTo(it.x - Math.cos(ang) * L, it.y - Math.sin(ang) * L); ctx.lineTo(it.x - Math.cos(ang) * L + Math.cos(ang) * 2 * L * q, it.y - Math.sin(ang) * L + Math.sin(ang) * 2 * L * q); ctx.stroke();
          }
        });
        ctx.restore();
        if (k > 0.25) glowDot(ctx, it.x, it.y, S * (k - 0.25) * 2, "#ffffff", (1 - k) * 0.9);
        break;
      }
      case "multi_hit": {
        const n = it.count || 4;
        for (let i = 0; i < n; i++) {
          const q = clamp01(k * n * 0.75 - i * 0.6);
          if (q <= 0 || q >= 1) continue;
          const ox = (rand(it.seed, i) - 0.5) * S * 0.9, oy = (rand(it.seed, i, 2) - 0.5) * S * 0.6;
          glowDot(ctx, it.x + ox, it.y + oy, S * 0.35 * (1 - q) + 4, pal[0], 1 - q);
          ctx.strokeStyle = hexA(pal[1], 1 - q); ctx.lineWidth = 3;
          const ang = rand(it.seed, i, 3) * Math.PI;
          ctx.beginPath(); ctx.moveTo(it.x + ox - Math.cos(ang) * S * 0.3, it.y + oy - Math.sin(ang) * S * 0.3); ctx.lineTo(it.x + ox + Math.cos(ang) * S * 0.3, it.y + oy + Math.sin(ang) * S * 0.3); ctx.stroke();
        }
        break;
      }
      case "bite": {
        const close = ease("easeInCubic", clamp01(k * 2.2)), gap = S * 0.55 * (1 - close), a = 1 - Math.max(0, (k - 0.55) / 0.45);
        ctx.save(); ctx.fillStyle = hexA(pal[0], a); ctx.strokeStyle = hexA(pal[3], a); ctx.lineWidth = 2;
        for (const side of [-1, 1]) {
          const y = it.y + side * (gap + 4);
          ctx.beginPath(); ctx.moveTo(it.x - S * 0.5, y);
          for (let i = 0; i <= 5; i++) ctx.lineTo(it.x - S * 0.5 + i * S * 0.2, y - side * (i % 2 ? 0 : 12));
          ctx.lineTo(it.x + S * 0.5, y + side * 6); ctx.lineTo(it.x - S * 0.5, y + side * 6); ctx.closePath(); ctx.fill(); ctx.stroke();
        }
        ctx.restore();
        break;
      }
      case "claw": {
        ctx.save(); ctx.globalCompositeOperation = "lighter"; ctx.lineCap = "round";
        for (let i = 0; i < 3; i++) {
          const q = clamp01(k * 2.4 - i * 0.12), off = (i - 1) * S * 0.22;
          ctx.strokeStyle = hexA(pal[1], 1 - k); ctx.lineWidth = 4;
          ctx.beginPath(); ctx.moveTo(it.x - S * 0.45 + off, it.y - S * 0.5); ctx.lineTo(it.x - S * 0.45 + off + S * 0.7 * q, it.y - S * 0.5 + S * q); ctx.stroke();
        }
        ctx.restore();
        break;
      }
      default: drawDecal(ctx, { ...it, grow: ease("easeOutBack", clamp01((it.raw ?? k) * 4)), alpha: it.alpha ?? 1 });
    }
  }
  function hexPath(ctx, x, y, r) {
    ctx.beginPath();
    for (let i = 0; i < 6; i++) { const ang = Math.PI / 6 + i * Math.PI / 3; i ? ctx.lineTo(x + Math.cos(ang) * r, y + Math.sin(ang) * r) : ctx.moveTo(x + Math.cos(ang) * r, y + Math.sin(ang) * r); }
    ctx.closePath();
  }
  /** Forked lightning: a jagged main bolt with two branches, re-rolled every
   *  other frame so it flickers, deterministic per (seed, frame). */
  function drawFork(ctx, it, pal, k) {
    const reach = clamp01(k * 2.5), alpha = 1 - Math.max(0, (k - 0.45) / 0.55);
    const roll = Math.floor((it.frame || 0) / 2);
    const bx = lerp(it.x, it.bx, reach), by = lerp(it.y, it.by, reach);
    const bolt = (x0, y0, x1, y1, segs, jag, salt) => {
      const pts = [[x0, y0]], dx = x1 - x0, dy = y1 - y0, len = Math.hypot(dx, dy) || 1, nx = -dy / len, ny = dx / len;
      for (let i = 1; i < segs; i++) { const q = i / segs, j = (rand(it.seed, salt, i, roll) - 0.5) * jag; pts.push([x0 + dx * q + nx * j, y0 + dy * q + ny * j]); }
      pts.push([x1, y1]);
      return pts;
    };
    const main = bolt(it.x, it.y, bx, by, 9, 26, 0);
    ctx.save(); ctx.globalCompositeOperation = "lighter"; ctx.lineJoin = "round"; ctx.lineCap = "round";
    const stroke = (pts, w) => {
      for (const [ww, c, al] of [[w * 3, pal[2], 0.35], [w, pal[1], 0.95], [Math.max(1, w * 0.4), "#ffffff", 1]]) {
        ctx.strokeStyle = hexA(c, al * alpha); ctx.lineWidth = ww; ctx.beginPath(); pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y))); ctx.stroke();
      }
    };
    stroke(main, 3);
    for (const [from, salt] of [[3, 1], [6, 2]]) {
      if (main.length <= from) continue;
      const [x0, y0] = main[from], ang = Math.atan2(by - it.y, bx - it.x) + (salt === 1 ? 0.7 : -0.6);
      const L = Math.hypot(bx - it.x, by - it.y) * 0.3;
      stroke(bolt(x0, y0, x0 + Math.cos(ang) * L, y0 + Math.sin(ang) * L, 4, 14, salt + 2), 1.6);
    }
    ctx.restore();
    if (reach >= 1) glowDot(ctx, it.bx, it.by, it.size * 0.8, pal[1], alpha * 0.8);
  }
  function glowDot(ctx, x, y, r, color, alpha) {
    if (r <= 0 || alpha <= 0) return;
    const g = ctx.createRadialGradient(x, y, 0, x, y, r);
    g.addColorStop(0, hexA(color, alpha)); g.addColorStop(0.4, hexA(color, alpha * 0.5)); g.addColorStop(1, hexA(color, 0));
    ctx.globalCompositeOperation = "lighter"; ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
    ctx.globalCompositeOperation = "source-over";
  }

  function drawDecal(ctx, it) {
    const { pal } = it, S = it.size * (it.grow ?? 1), a = it.alpha ?? 1;
    if (a <= 0.01) return;
    ctx.save(); ctx.globalAlpha = clamp01(a);
    switch (it.shape) {
      case "pillar": {
        // a standing rock wall: shaded front face, lit top, cracks (docs/84)
        const w = it.size * 0.95, h = S * 1.25, x0 = it.x - w / 2, y0 = it.y + it.size * 0.12, top = it.size * 0.26;
        ctx.fillStyle = "rgba(10,8,6,0.4)"; ctx.beginPath(); ctx.ellipse(it.x, y0 + 2, w * 0.68, it.size * 0.2, 0, 0, Math.PI * 2); ctx.fill();
        const fg = ctx.createLinearGradient(x0, 0, x0 + w, 0);
        fg.addColorStop(0, "#8d8272"); fg.addColorStop(0.45, "#6f6556"); fg.addColorStop(1, "#4a4238");
        ctx.fillStyle = fg; ctx.beginPath();
        ctx.moveTo(x0, y0); ctx.lineTo(x0 + w * 0.04, y0 - h); ctx.lineTo(x0 + w * 0.96, y0 - h); ctx.lineTo(x0 + w, y0); ctx.closePath(); ctx.fill();
        ctx.fillStyle = "#b4a892"; ctx.beginPath();
        ctx.moveTo(x0 + w * 0.04, y0 - h); ctx.lineTo(x0 + w * 0.18, y0 - h - top); ctx.lineTo(x0 + w * 0.82, y0 - h - top); ctx.lineTo(x0 + w * 0.96, y0 - h); ctx.closePath(); ctx.fill();
        ctx.strokeStyle = "rgba(30,24,18,0.55)"; ctx.lineWidth = 1.2;
        for (let i = 0; i < 3; i++) {
          let cx = x0 + w * (0.2 + 0.3 * i + 0.1 * rand(it.seed, i)), cy = y0 - h * (0.15 + 0.5 * rand(it.seed, i, 1));
          ctx.beginPath(); ctx.moveTo(cx, cy);
          for (let j = 0; j < 3; j++) { cx += (rand(it.seed, i, j, 2) - 0.5) * w * 0.25; cy -= h * 0.14; ctx.lineTo(cx, cy); }
          ctx.stroke();
        }
        ctx.strokeStyle = "rgba(220,210,190,0.35)"; ctx.beginPath(); ctx.moveTo(x0 + w * 0.05, y0 - h); ctx.lineTo(x0 + w * 0.95, y0 - h); ctx.stroke();
        break;
      }
      case "spikes": {
        const n = it.count || 6;
        ctx.fillStyle = "rgba(20,16,10,0.35)"; ctx.beginPath(); ctx.ellipse(it.x, it.y, it.size * 0.9, it.size * 0.3, 0, 0, Math.PI * 2); ctx.fill();
        for (let i = 0; i < n; i++) {
          const ox = (rand(it.seed, i) - 0.5) * it.size * 1.4, oy = (rand(it.seed, i, 2) - 0.5) * it.size * 0.35;
          const h = S * (0.35 + 0.35 * rand(it.seed, i, 3)), w = h * 0.4;
          ctx.fillStyle = pal[3]; ctx.beginPath(); ctx.moveTo(it.x + ox - w, it.y + oy); ctx.lineTo(it.x + ox, it.y + oy - h); ctx.lineTo(it.x + ox + w, it.y + oy); ctx.closePath(); ctx.fill();
          ctx.fillStyle = pal[1]; ctx.beginPath(); ctx.moveTo(it.x + ox - w * 0.2, it.y + oy - h * 0.2); ctx.lineTo(it.x + ox, it.y + oy - h); ctx.lineTo(it.x + ox + w * 0.5, it.y + oy - h * 0.1); ctx.closePath(); ctx.fill();
        }
        break;
      }
      case "vines": {
        ctx.strokeStyle = pal[2]; ctx.lineWidth = 3;
        for (let i = 0; i < 5; i++) {
          const ang = i / 5 * Math.PI * 2 + rand(it.seed, i);
          ctx.beginPath(); ctx.moveTo(it.x + Math.cos(ang) * S, it.y + Math.sin(ang) * S * 0.35);
          ctx.quadraticCurveTo(it.x + Math.cos(ang + 0.8) * S * 0.6, it.y - S * 0.5, it.x + Math.cos(ang + 1.6) * S * 0.3, it.y + Math.sin(ang + 1.6) * S * 0.12);
          ctx.stroke();
          ctx.fillStyle = pal[1]; ctx.beginPath(); ctx.ellipse(it.x + Math.cos(ang + 0.8) * S * 0.6, it.y - S * 0.45, 4, 2, ang, 0, Math.PI * 2); ctx.fill();
        }
        break;
      }
      case "puddle": {
        ctx.fillStyle = hexA(pal[2], 0.55); ctx.beginPath(); ctx.ellipse(it.x, it.y, S * 0.9, S * 0.32, 0, 0, Math.PI * 2); ctx.fill();
        ctx.strokeStyle = hexA(pal[1], 0.7); ctx.lineWidth = 2; ctx.stroke();
        break;
      }
      case "scorch": {
        const g = ctx.createRadialGradient(it.x, it.y, 0, it.x, it.y, S);
        g.addColorStop(0, hexA(pal[3], 0.6)); g.addColorStop(1, hexA(pal[3], 0));
        ctx.fillStyle = g; ctx.beginPath(); ctx.ellipse(it.x, it.y, S, S * 0.35, 0, 0, Math.PI * 2); ctx.fill();
        break;
      }
      case "crack": {
        ctx.strokeStyle = hexA(pal[3], 0.9); ctx.lineWidth = 2.5;
        for (let i = 0; i < 6; i++) {
          let ang = rand(it.seed, i) * Math.PI * 2, x = it.x, y = it.y;
          ctx.beginPath(); ctx.moveTo(x, y);
          for (let j = 1; j <= 3; j++) { ang += (rand(it.seed, i, j) - 0.5); x += Math.cos(ang) * S * 0.3; y += Math.sin(ang) * S * 0.12; ctx.lineTo(x, y); }
          ctx.stroke();
        }
        break;
      }
      case "shockwave": {
        const k = it.k ?? 1;
        ctx.strokeStyle = hexA(pal[1], (1 - k) * 0.95); ctx.lineWidth = 6 * (1 - k) + 2;
        ctx.beginPath(); ctx.ellipse(it.x, it.y, S * (0.2 + k), S * (0.2 + k) * 0.32, 0, 0, Math.PI * 2); ctx.stroke();
        ctx.strokeStyle = hexA(pal[0], (1 - k) * 0.6); ctx.lineWidth = 2;
        ctx.beginPath(); ctx.ellipse(it.x, it.y, S * (0.1 + k * 0.7), S * (0.1 + k * 0.7) * 0.32, 0, 0, Math.PI * 2); ctx.stroke();
        break;
      }
      default: { // ring_decal
        ctx.strokeStyle = hexA(pal[1], 0.75); ctx.lineWidth = 2.5;
        ctx.beginPath(); ctx.ellipse(it.x, it.y, S * 0.8, S * 0.28, 0, 0, Math.PI * 2); ctx.stroke();
        ctx.fillStyle = hexA(pal[2], 0.15); ctx.fill();
      }
    }
    ctx.restore();
  }

  function drawProjectile(ctx, it) {
    const { pal } = it;
    // trail
    for (let i = it.trail.length - 1; i >= 0; i--) {
      const [x, y] = it.trail[i];
      const f = 1 - (i + 1) / (it.trail.length + 1);
      drawParticle(ctx, it.family === "ground" ? "dust" : it.particle, x, y, it.size * 0.6 * f + 1, pal[i % 2 ? 2 : 1], 0.6 * f, it.angle + i);
    }
    glowDot(ctx, it.x, it.y, it.size * 2.2, pal[1], 0.75);
    ctx.save(); ctx.translate(it.x, it.y); ctx.rotate(it.angle);
    ctx.fillStyle = pal[2]; ctx.beginPath(); ctx.ellipse(0, 0, it.size * 1.25, it.size * 0.75, 0, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = pal[0]; ctx.beginPath(); ctx.ellipse(it.size * 0.2, 0, it.size * 0.65, it.size * 0.4, 0, 0, Math.PI * 2); ctx.fill();
    ctx.restore();
    if (it.family === "homing" || it.particle === "arc") drawParticle(ctx, "arc", it.x, it.y, it.size * 2, pal[0], 0.8, it.s * 30);
  }
  function drawBeam(ctx, it) {
    const { pal } = it;
    ctx.save(); ctx.globalCompositeOperation = "lighter"; ctx.lineCap = "round";
    for (const [w, c, a] of [[it.width * 2.4, pal[2], 0.35], [it.width, pal[1], 0.8], [it.width * 0.4, pal[0], 1]]) {
      ctx.strokeStyle = hexA(c, a * it.alpha); ctx.lineWidth = w;
      ctx.beginPath(); ctx.moveTo(it.ax, it.ay);
      const segs = 8, dx = it.bx - it.ax, dy = it.by - it.ay, len = Math.hypot(dx, dy) || 1;
      for (let i = 1; i <= segs; i++) {
        const q = i / segs, wob = i < segs ? (rand(it.seed, i, Math.floor(it.alpha * 10)) - 0.5) * it.width * 0.5 : 0;
        ctx.lineTo(it.ax + dx * q - dy / len * wob, it.ay + dy * q + dx / len * wob);
      }
      ctx.stroke();
    }
    ctx.restore();
    glowDot(ctx, it.bx, it.by, it.width * 2.5, pal[1], 0.8 * it.alpha);
  }

  // ------------------------------------------------------------------ signature moments (docs/87 §2)
  // A signature mechanic or reaction firing gets its own short visual, chosen by what it does.
  const MOMENT_SECONDS = { burst: 0.7, sigil: 0.8, execute: 0.6, ward: 0.9, bloom: 0.9, surge: 0.8, drain: 0.8,
    chain: 0.8, quake: 0.7, dash: 0.5, steam: 1.0, shatter: 0.7, overload: 0.7 };
  function drawMoment(ctx, it) {
    const { k, color, ax, ay, bx, by } = it, sc = it.scale || 1, fade = 1 - k;
    const seed = it.seed;
    ctx.save();
    // a flash at the owner ties the effect to the Pokémon whose signature fired
    if (it.kind === "signature" && k < 0.35) {
      const g = ctx.createRadialGradient(ax, ay, 0, ax, ay, 34 * sc);
      g.addColorStop(0, hexA(color, 0.55 * (1 - k / 0.35))); g.addColorStop(1, hexA(color, 0));
      ctx.globalCompositeOperation = "lighter"; ctx.fillStyle = g; ctx.beginPath(); ctx.arc(ax, ay, 34 * sc, 0, Math.PI * 2); ctx.fill();
      ctx.globalCompositeOperation = "source-over";
    }
    const footY = by + 22 * sc;
    switch (it.tpl) {
      case "burst": {
        ctx.globalCompositeOperation = "lighter";
        const r = (14 + 58 * ease("easeOutQuad", k)) * sc;
        const g = ctx.createRadialGradient(bx, by, 0, bx, by, r);
        g.addColorStop(0, hexA("#fff4d8", 0.8 * fade)); g.addColorStop(0.35, hexA(color, 0.6 * fade)); g.addColorStop(1, hexA(color, 0));
        ctx.fillStyle = g; ctx.beginPath(); ctx.arc(bx, by, r, 0, Math.PI * 2); ctx.fill();
        ctx.strokeStyle = hexA(color, 0.9 * fade); ctx.lineWidth = 3 * sc;
        ctx.beginPath(); ctx.ellipse(bx, footY, r * 1.1, r * 0.36, 0, 0, Math.PI * 2); ctx.stroke();
        for (let i = 0; i < 12; i++) {
          const a = rand(seed, i) * Math.PI * 2, d = r * (0.6 + 0.6 * rand(seed, i, 1));
          ctx.fillStyle = hexA(i % 3 ? color : "#fff4d8", fade);
          ctx.fillRect(bx + Math.cos(a) * d - 1.5, by + Math.sin(a) * d * 0.7 - 1.5, 3 * sc, 3 * sc);
        }
        break;
      }
      case "sigil": {
        // a rotating rune ring under the target, a mark glyph rising from it
        const r = 30 * sc * (0.6 + 0.4 * ease("easeOutBack", Math.min(1, k * 2)));
        ctx.save(); ctx.translate(bx, footY); ctx.scale(1, 0.38); ctx.rotate(k * 2.4);
        ctx.strokeStyle = hexA(color, 0.9 * fade); ctx.lineWidth = 2.4 * sc;
        ctx.beginPath(); ctx.arc(0, 0, r, 0, Math.PI * 2); ctx.stroke();
        ctx.beginPath(); ctx.arc(0, 0, r * 0.72, 0, Math.PI * 2); ctx.stroke();
        for (let i = 0; i < 6; i++) {
          const a = i / 6 * Math.PI * 2;
          ctx.beginPath(); ctx.moveTo(Math.cos(a) * r * 0.72, Math.sin(a) * r * 0.72); ctx.lineTo(Math.cos(a + 0.5) * r, Math.sin(a + 0.5) * r); ctx.stroke();
        }
        ctx.restore();
        ctx.globalCompositeOperation = "lighter";
        const y = by - 10 * sc - 30 * sc * k;
        ctx.fillStyle = hexA(color, 0.85 * fade); ctx.beginPath();
        ctx.moveTo(bx, y - 9 * sc); ctx.lineTo(bx + 6 * sc, y); ctx.lineTo(bx, y + 9 * sc); ctx.lineTo(bx - 6 * sc, y); ctx.closePath(); ctx.fill();
        break;
      }
      case "execute": {
        // two crossing red slashes and a brief darkening around the target
        const g = ctx.createRadialGradient(bx, by, 10, bx, by, 80 * sc);
        g.addColorStop(0, hexA("#000000", 0)); g.addColorStop(1, hexA("#000000", 0.35 * fade));
        ctx.fillStyle = g; ctx.fillRect(bx - 80 * sc, by - 80 * sc, 160 * sc, 160 * sc);
        ctx.globalCompositeOperation = "lighter"; ctx.lineCap = "round";
        for (const [dir, delay] of [[1, 0], [-1, 0.18]]) {
          const q = clamp01((k - delay) / 0.3);
          if (q <= 0) continue;
          const len = 46 * sc;
          ctx.strokeStyle = hexA(color, (1 - Math.max(0, k - delay - 0.3) * 1.6)); ctx.lineWidth = 5 * sc * (1 - q * 0.5);
          ctx.beginPath(); ctx.moveTo(bx - len * dir, by - len); ctx.lineTo(bx - len * dir + 2 * len * dir * q, by - len + 2 * len * q); ctx.stroke();
        }
        break;
      }
      case "ward": {
        // a hex shield that snaps up around the recipient and fades
        const r = 34 * sc * (0.7 + 0.3 * ease("easeOutBack", Math.min(1, k * 3)));
        ctx.globalCompositeOperation = "lighter";
        const g = ctx.createRadialGradient(bx, by, r * 0.4, bx, by, r);
        g.addColorStop(0, hexA(color, 0)); g.addColorStop(1, hexA(color, 0.4 * fade));
        ctx.fillStyle = g; ctx.beginPath(); ctx.arc(bx, by, r, 0, Math.PI * 2); ctx.fill();
        ctx.strokeStyle = hexA(color, 0.8 * fade); ctx.lineWidth = 1.4;
        for (let i = 0; i < 6; i++) {
          const a = i / 6 * Math.PI * 2 + 0.3;
          ctx.beginPath(); ctx.moveTo(bx + Math.cos(a) * r, by + Math.sin(a) * r); ctx.lineTo(bx + Math.cos(a + Math.PI / 3) * r, by + Math.sin(a + Math.PI / 3) * r); ctx.stroke();
          ctx.beginPath(); ctx.moveTo(bx, by); ctx.lineTo(bx + Math.cos(a) * r, by + Math.sin(a) * r); ctx.globalAlpha = 0.35; ctx.stroke(); ctx.globalAlpha = 1;
        }
        break;
      }
      case "bloom": {
        // petals and light rising around the patient
        ctx.globalCompositeOperation = "lighter";
        const g = ctx.createRadialGradient(bx, footY, 0, bx, footY, 40 * sc);
        g.addColorStop(0, hexA(color, 0.5 * fade)); g.addColorStop(1, hexA(color, 0));
        ctx.fillStyle = g; ctx.beginPath(); ctx.ellipse(bx, footY, 40 * sc, 14 * sc, 0, 0, Math.PI * 2); ctx.fill();
        for (let i = 0; i < 10; i++) {
          const a = rand(seed, i) * Math.PI * 2, rise = (20 + 40 * rand(seed, i, 1)) * ease("easeOutQuad", k) * sc;
          const x = bx + Math.cos(a + k * 2) * 20 * sc, y = footY - rise;
          ctx.fillStyle = hexA(i % 2 ? color : "#f4ffe8", fade);
          ctx.beginPath(); ctx.ellipse(x, y, 3.2 * sc, 1.6 * sc, a + k * 3, 0, Math.PI * 2); ctx.fill();
        }
        break;
      }
      case "surge": {
        // energy spiralling up into the unit
        ctx.globalCompositeOperation = "lighter";
        for (let i = 0; i < 14; i++) {
          const ph = (k * 1.6 + i / 14) % 1, a = i * 2.4 + k * 8, r = 26 * sc * (1 - ph);
          const x = bx + Math.cos(a) * r, y = footY - ph * 56 * sc;
          ctx.fillStyle = hexA(color, (1 - ph) * fade); ctx.beginPath(); ctx.arc(x, y, 2.4 * sc, 0, Math.PI * 2); ctx.fill();
        }
        ctx.strokeStyle = hexA(color, 0.7 * fade); ctx.lineWidth = 2 * sc;
        ctx.beginPath(); ctx.ellipse(bx, footY, 26 * sc * (1 - k * 0.4), 9 * sc, 0, 0, Math.PI * 2); ctx.stroke();
        break;
      }
      case "drain": {
        // motes pulled from the target back to the owner
        ctx.globalCompositeOperation = "lighter";
        for (let i = 0; i < 12; i++) {
          const q = clamp01(k * 1.4 - i * 0.04), bend = Math.sin(q * Math.PI) * (rand(seed, i) - 0.5) * 70 * sc;
          const x = lerp(bx, ax, ease("easeInQuad", q)), y = lerp(by, ay, ease("easeInQuad", q)) - bend;
          ctx.fillStyle = hexA(color, (q > 0 && q < 1 ? 0.9 : 0) * fade); ctx.beginPath(); ctx.arc(x, y, 2.6 * sc, 0, Math.PI * 2); ctx.fill();
        }
        break;
      }
      case "chain": {
        // a linked chain whipping from the owner to the target, then binding it
        const q = ease("easeOutQuad", Math.min(1, k * 2.2));
        const ex = lerp(ax, bx, q), ey = lerp(ay, by, q);
        ctx.strokeStyle = hexA(color, 0.95 * fade); ctx.lineWidth = 3 * sc;
        const links = 9;
        for (let i = 0; i < links; i++) {
          const t0 = i / links, x = lerp(ax, ex, t0), y = lerp(ay, ey, t0) - Math.sin(t0 * Math.PI) * 14 * sc * (1 - q);
          ctx.beginPath(); ctx.ellipse(x, y, 4 * sc, 2.4 * sc, Math.atan2(ey - ay, ex - ax) + (i % 2 ? Math.PI / 2 : 0), 0, Math.PI * 2); ctx.stroke();
        }
        if (k > 0.45) {
          const b = (k - 0.45) / 0.55;
          ctx.beginPath(); ctx.ellipse(bx, by + 6 * sc, 24 * sc, 9 * sc, 0, 0, Math.PI * 2 * Math.min(1, b * 2)); ctx.stroke();
        }
        break;
      }
      case "quake": {
        // cracks spreading from the target's feet and a ground ring
        ctx.strokeStyle = hexA(color, 0.9 * fade); ctx.lineWidth = 2 * sc; ctx.lineCap = "round";
        const reach = 50 * sc * ease("easeOutQuad", Math.min(1, k * 1.8));
        for (let i = 0; i < 7; i++) {
          let a = rand(seed, i) * Math.PI * 2, x = bx, y = footY;
          ctx.beginPath(); ctx.moveTo(x, y);
          for (let j = 1; j <= 3; j++) { a += (rand(seed, i, j) - 0.5) * 0.8; x = bx + Math.cos(a) * reach * j / 3; y = footY + Math.sin(a) * reach * 0.36 * j / 3; ctx.lineTo(x, y); }
          ctx.stroke();
        }
        ctx.beginPath(); ctx.ellipse(bx, footY, reach * 1.2, reach * 0.42, 0, 0, Math.PI * 2); ctx.globalAlpha = 0.5 * fade; ctx.stroke();
        break;
      }
      case "dash": {
        ctx.globalCompositeOperation = "lighter";
        for (let i = 0; i < 4; i++) {
          const q = clamp01(k * 1.5 - i * 0.12);
          ctx.fillStyle = hexA(color, 0.35 * (1 - q)); ctx.beginPath(); ctx.ellipse(lerp(ax, bx, q), lerp(ay, by, q), 14 * sc, 8 * sc, 0, 0, Math.PI * 2); ctx.fill();
        }
        break;
      }
      case "steam": {
        // white billows lifting off the target
        for (let i = 0; i < 9; i++) {
          const rise = (10 + 50 * k) * sc * (0.6 + 0.6 * rand(seed, i)), x = bx + (rand(seed, i, 1) - 0.5) * 50 * sc, r = (10 + 16 * k) * sc;
          const g = ctx.createRadialGradient(x, by - rise, 0, x, by - rise, r);
          g.addColorStop(0, hexA(color, 0.55 * fade)); g.addColorStop(1, hexA(color, 0));
          ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, by - rise, r, 0, Math.PI * 2); ctx.fill();
        }
        break;
      }
      case "shatter": {
        // ice shards flying out with a cold flash
        ctx.globalCompositeOperation = "lighter";
        if (k < 0.25) { ctx.fillStyle = hexA("#ffffff", 0.5 * (1 - k / 0.25)); ctx.beginPath(); ctx.arc(bx, by, 30 * sc, 0, Math.PI * 2); ctx.fill(); }
        for (let i = 0; i < 12; i++) {
          const a = rand(seed, i) * Math.PI * 2, d = (8 + 60 * rand(seed, i, 1)) * ease("easeOutQuad", k) * sc, x = bx + Math.cos(a) * d, y = by + Math.sin(a) * d * 0.7 + 30 * k * k * sc;
          ctx.fillStyle = hexA(color, fade); ctx.save(); ctx.translate(x, y); ctx.rotate(a + k * 5);
          ctx.beginPath(); ctx.moveTo(0, -6 * sc); ctx.lineTo(2.4 * sc, 0); ctx.lineTo(0, 6 * sc); ctx.lineTo(-2.4 * sc, 0); ctx.closePath(); ctx.fill(); ctx.restore();
        }
        break;
      }
      case "overload": {
        // jagged arcs crackling around the target
        ctx.globalCompositeOperation = "lighter"; ctx.lineWidth = 2 * sc; ctx.shadowColor = color; ctx.shadowBlur = 10;
        const flick = Math.floor(k * 10);
        for (let i = 0; i < 5; i++) {
          let a = rand(seed, i, flick) * Math.PI * 2, x = bx, y = by;
          ctx.strokeStyle = hexA(i % 2 ? color : "#ffffff", fade); ctx.beginPath(); ctx.moveTo(x, y);
          for (let j = 0; j < 4; j++) { a += (rand(seed, i, j, flick) - 0.5) * 1.4; x += Math.cos(a) * 12 * sc; y += Math.sin(a) * 9 * sc; ctx.lineTo(x, y); }
          ctx.stroke();
        }
        ctx.shadowBlur = 0;
        break;
      }
    }
    ctx.restore();
  }

  // ------------------------------------------------------------------ weather on the ground + ambient life (docs/86 §6)
  /** World-space weather on the board: rain ripples, settling snow, hail bounces, a heat glow in sun. */
  let _softDot = null;
  function softDot() {
    if (_softDot) return _softDot;
    const c = makeCanvas(32, 32), g = c.getContext("2d");
    if (g.createRadialGradient) {
      const grad = g.createRadialGradient(16, 16, 0, 16, 16, 16);
      grad.addColorStop(0, "rgba(255,255,255,1)"); grad.addColorStop(1, "rgba(255,255,255,0)");
      g.fillStyle = grad; g.fillRect(0, 0, 32, 32);
    }
    return (_softDot = c);
  }
  function drawWeatherGround(ctx, it) {
    const t = it.p, rows = it.rows, cols = it.cols, fade = clamp01((it.s - it.since) / 0.8);
    if (fade <= 0) return;
    const quad = [cellCorner(0, 0, rows, cols), cellCorner(cols, 0, rows, cols), cellCorner(cols, rows, rows, cols), cellCorner(0, rows, rows, cols)];
    ctx.save(); ctx.globalAlpha = fade;
    if (it.name === "rain" || it.name === "storm") {
      // a wet sheen and ripples popping on random cells
      ctx.save(); quadPath(ctx, quad); ctx.clip();
      const sheen = ctx.createLinearGradient(0, quad[0][1], 0, quad[2][1]);
      sheen.addColorStop(0, "rgba(170,196,220,0.14)"); sheen.addColorStop(1, "rgba(60,80,100,0.10)");
      ctx.fillStyle = sheen; ctx.fillRect(0, 0, W, H); ctx.restore();
      ctx.lineWidth = 1;
      const n = it.name === "storm" ? 34 : 22;
      for (let i = 0; i < n; i++) {
        const period = 0.7 + rand("rp", i) * 0.5, k = ((t + rand("ro", i) * period) % period) / period;
        const slot = Math.floor((t + rand("ro", i) * period) / period);
        const pt = project(rand("rc", i, slot) * cols - 0.5, rand("rr", i, slot) * rows - 0.5, rows, cols);
        ctx.strokeStyle = `rgba(210,228,240,${0.5 * (1 - k)})`;
        ctx.beginPath(); ctx.ellipse(pt.x, pt.y - 4, (2 + 11 * k) * pt.scale, (1 + 3.6 * k) * pt.scale, 0, 0, Math.PI * 2); ctx.stroke();
      }
    } else if (it.name === "snow" || it.name === "hail") {
      // snow settles over ~20 s; hail pellets bounce once where they land
      const settle = clamp01((it.s - it.since) / 20) * (it.name === "snow" ? 0.34 : 0.16);
      ctx.save(); quadPath(ctx, quad); ctx.clip();
      ctx.fillStyle = `rgba(240,246,252,${settle})`; ctx.fillRect(0, 0, W, H); ctx.restore();
      if (it.name === "hail") {
        for (let i = 0; i < 18; i++) {
          const period = 0.55 + rand("hp", i) * 0.3, k = ((t + rand("ho", i) * period) % period) / period;
          const slot = Math.floor((t + rand("ho", i) * period) / period);
          const pt = project(rand("hc", i, slot) * cols - 0.5, rand("hr", i, slot) * rows - 0.5, rows, cols);
          const hop = Math.sin(Math.PI * k) * 10 * pt.scale;
          ctx.fillStyle = `rgba(245,250,255,${0.9 * (1 - k)})`; ctx.beginPath(); ctx.arc(pt.x, pt.y - 6 - hop, 1.8 * pt.scale, 0, Math.PI * 2); ctx.fill();
        }
      }
    } else if (it.name === "sun") {
      ctx.save(); quadPath(ctx, quad); ctx.clip();
      const glow = ctx.createLinearGradient(W, 0, 0, H);
      glow.addColorStop(0, `rgba(255,226,150,${0.10 + 0.03 * Math.sin(t * 0.7)})`); glow.addColorStop(1, "rgba(255,226,150,0)");
      ctx.globalCompositeOperation = "soft-light"; ctx.fillStyle = glow; ctx.fillRect(0, 0, W, H); ctx.restore();
    } else if (it.name === "sand") {
      // low dust skating across the floor
      for (let i = 0; i < 5; i++) {
        const y = lerp(quad[0][1], quad[2][1], (i + 0.5) / 5), x = ((rand("sgx", i) * (W + 500) + t * (160 + i * 30)) % (W + 500)) - 250;
        const g = ctx.createRadialGradient(x, y, 10, x, y, 200);
        g.addColorStop(0, "rgba(220,184,120,0.22)"); g.addColorStop(1, "rgba(220,184,120,0)");
        ctx.fillStyle = g; ctx.beginPath(); ctx.ellipse(x, y, 220, 26, 0, 0, Math.PI * 2); ctx.fill();
      }
    }
    ctx.restore();
  }

  /** Terrain ambience: fireflies, drifting leaves, rising spring sparkles, dust motes in shafts of light. */
  function drawAmbient(ctx, it) {
    const t = it.p, key = stageOf(it.terrain)[0], wet = it.weather === "rain" || it.weather === "storm";
    ctx.save(); ctx.globalCompositeOperation = "lighter";
    if ((key === "brambles" || key === "swamp" || key === "mana_spring") && !wet && it.weather !== "snow") {
      for (let i = 0; i < 16; i++) {
        const x = 60 + rand("ffx", key, i) * (W - 120) + Math.sin(t * 0.7 + i * 2.1) * 26, y = 200 + rand("ffy", key, i) * 380 + Math.cos(t * 0.9 + i) * 16;
        const blink = Math.max(0, Math.sin(t * (1.2 + rand("ffb", i)) + i * 3.3));
        if (blink < 0.15) continue;
        const color = key === "mana_spring" ? "150,255,235" : "214,255,140";
        const g = ctx.createRadialGradient(x, y, 0, x, y, 7);
        g.addColorStop(0, `rgba(${color},${0.8 * blink})`); g.addColorStop(1, `rgba(${color},0)`);
        ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, 7, 0, Math.PI * 2); ctx.fill();
      }
    }
    if (key === "mana_spring") {
      for (const cell of it.cells || []) for (let i = 0; i < 3; i++) {
        const life = 1.8, age = ((t + rand("ms", cell[0], cell[1], i) * life) % life) / life, pt = project(cell[0], cell[1], it.rows, it.cols);
        ctx.fillStyle = `rgba(170,255,240,${0.7 * (1 - age)})`;
        ctx.beginPath(); ctx.arc(pt.x + (rand("msx", cell[0], cell[1], i) - 0.5) * 50 * pt.scale, pt.y - 14 * pt.scale - age * 50, 1.6, 0, Math.PI * 2); ctx.fill();
      }
    }
    if (key === "sanctum") {
      for (let i = 0; i < 24; i++) {
        const x = (rand("smx", i) * W + Math.sin(t * 0.3 + i) * 20) % W, y = 160 + (rand("smy", i) * 420 - t * (6 + rand("sms", i) * 6) + 420) % 420;
        ctx.fillStyle = `rgba(255,248,224,${0.3 + 0.3 * Math.abs(Math.sin(t + i))})`; ctx.fillRect(x, y, 1.6, 1.6);
      }
    }
    ctx.globalCompositeOperation = "source-over";
    if ((key === "plain" || key === "brambles" || key === "highland") && it.weather !== "snow") {
      // a few leaves tumbling across the stage
      for (let i = 0; i < 7; i++) {
        const span = W + 200, x = ((rand("lfx", key, i) * span + t * (40 + i * 6)) % span) - 100, y = 170 + rand("lfy", key, i) * 400 + Math.sin(t * 1.4 + i) * 24;
        ctx.save(); ctx.translate(x, y); ctx.rotate(t * 1.6 + i); ctx.scale(1, 0.4 + 0.6 * Math.abs(Math.sin(t * 2 + i)));
        ctx.fillStyle = key === "highland" ? "rgba(176,150,90,0.8)" : "rgba(120,150,70,0.85)";
        ctx.beginPath(); ctx.ellipse(0, 0, 4.5, 2, 0, 0, Math.PI * 2); ctx.fill(); ctx.restore();
      }
    }
    ctx.restore();
  }

  function drawWeather(ctx, it) {
    const t = it.p;
    const fadeIn = clamp01((it.s - it.since) / 0.6);
    ctx.save(); ctx.globalAlpha = fadeIn;
    if (it.name === "rain" || it.name === "storm") {
      // two depth layers of rain: faint far streaks, longer near streaks; storms add lightning
      const storm = it.name === "storm";
      ctx.fillStyle = storm ? "rgba(10,14,30,0.24)" : "rgba(30,52,78,0.14)"; ctx.fillRect(0, 0, W, H);
      const layers = storm ? [[90, 0.20, 1, 10, 1100], [70, 0.42, 1.6, 26, 1500]] : [[80, 0.16, 0.9, 8, 760], [46, 0.34, 1.4, 20, 1050]];
      layers.forEach(([n, a, lw, len, speed], layer) => {
        ctx.strokeStyle = `rgba(185,212,236,${a})`; ctx.lineWidth = lw; ctx.beginPath();
        for (let i = 0; i < n; i++) {
          const x = (rand("rx", layer, i) * (W + 240) + t * speed * 0.28) % (W + 240) - 120;
          const y = (rand("ry", layer, i) * (H + 40) + t * speed) % (H + 40) - 20;
          ctx.moveTo(x, y); ctx.lineTo(x - len * 0.3, y + len);
        }
        ctx.stroke();
      });
      const mist = ctx.createLinearGradient(0, 120, 0, 260);
      mist.addColorStop(0, "rgba(160,180,196,0.16)"); mist.addColorStop(1, "rgba(160,180,196,0)");
      ctx.fillStyle = mist; ctx.fillRect(0, 120, W, 140);
      if (storm) {
        const period = 2.9, cycle = (t % period) / period, strike = Math.floor(t / period);
        if (cycle < 0.06) {
          const k = cycle / 0.06;
          ctx.fillStyle = `rgba(220,230,255,${0.3 * (1 - k)})`; ctx.fillRect(0, 0, W, H);
          // a branching bolt in the sky behind the board
          let x = 120 + rand("bolt", strike) * 720, y = 0;
          ctx.strokeStyle = `rgba(235,240,255,${0.9 * (1 - k)})`; ctx.lineWidth = 2.4; ctx.shadowColor = "rgba(170,190,255,0.9)"; ctx.shadowBlur = 14;
          ctx.beginPath(); ctx.moveTo(x, y);
          for (let j = 0; j < 9; j++) {
            x += (rand("bj", strike, j) - 0.5) * 46; y += 18 + rand("bk", strike, j) * 6; ctx.lineTo(x, y);
            if (j === 3 || j === 6) { const bx = x, by = y; ctx.moveTo(bx, by); ctx.lineTo(bx + (rand("bb", strike, j) - 0.5) * 70, by + 30); ctx.moveTo(x, y); }
          }
          ctx.stroke(); ctx.shadowBlur = 0;
        }
      }
    } else if (it.name === "sun") {
      // slow-moving god rays from the upper right, warm bloom and floating dust motes
      const bloom = ctx.createRadialGradient(W * 0.86, -30, 10, W * 0.86, -30, 560);
      bloom.addColorStop(0, "rgba(255,238,180,0.38)"); bloom.addColorStop(0.4, "rgba(255,226,160,0.12)"); bloom.addColorStop(1, "rgba(255,226,160,0)");
      ctx.fillStyle = bloom; ctx.fillRect(0, 0, W, H);
      ctx.globalCompositeOperation = "lighter";
      for (let i = 0; i < 6; i++) {
        const sway = Math.sin(t * 0.25 + i * 1.7) * 0.05, ang = 2.05 + i * 0.13 + sway, len = 900;
        const x0 = W * 0.86, y0 = -30, a = 0.05 + 0.03 * Math.sin(t * 0.6 + i * 2.3);
        const ray = ctx.createLinearGradient(x0, y0, x0 + Math.cos(ang) * len, y0 + Math.sin(ang) * len);
        ray.addColorStop(0, `rgba(255,236,190,${a})`); ray.addColorStop(1, "rgba(255,236,190,0)");
        ctx.fillStyle = ray; ctx.beginPath(); ctx.moveTo(x0, y0);
        ctx.lineTo(x0 + Math.cos(ang - 0.035) * len, y0 + Math.sin(ang - 0.035) * len);
        ctx.lineTo(x0 + Math.cos(ang + 0.035) * len, y0 + Math.sin(ang + 0.035) * len); ctx.closePath(); ctx.fill();
      }
      for (let i = 0; i < 36; i++) {
        const x = (rand("mtx", i) * W + Math.sin(t * 0.5 + i) * 30 + t * 6) % W, y = (rand("mty", i) * H * 0.9 + Math.cos(t * 0.4 + i) * 20 + H) % H;
        const a = 0.25 + 0.3 * Math.abs(Math.sin(t * 0.8 + i * 1.3));
        ctx.fillStyle = `rgba(255,244,210,${a})`; ctx.beginPath(); ctx.arc(x, y, 1 + rand("mtr", i) * 1.4, 0, Math.PI * 2); ctx.fill();
      }
      ctx.globalCompositeOperation = "source-over";
    } else if (it.name === "sand") {
      // drifting dust banks over a fine grit layer; the far side fades into the haze
      ctx.fillStyle = "rgba(196,152,84,0.14)"; ctx.fillRect(0, 0, W, H);
      for (let i = 0; i < 7; i++) {
        const x = ((rand("sbx", i) * (W + 600) + t * (90 + i * 14)) % (W + 600)) - 300, y = 120 + rand("sby", i) * (H - 140);
        const g = ctx.createRadialGradient(x, y, 20, x, y, 280);
        g.addColorStop(0, "rgba(214,174,108,0.30)"); g.addColorStop(1, "rgba(214,174,108,0)");
        ctx.fillStyle = g; ctx.beginPath(); ctx.ellipse(x, y, 300, 110, 0, 0, Math.PI * 2); ctx.fill();
      }
      ctx.strokeStyle = "rgba(236,206,150,0.45)"; ctx.lineWidth = 1; ctx.beginPath();
      for (let i = 0; i < 120; i++) {
        const x = (rand("sx", i) * (W + 100) + t * (360 + rand("sv", i) * 200)) % (W + 100) - 50, y = rand("sy", i) * H + Math.sin(t * 3 + i) * 6;
        ctx.moveTo(x, y); ctx.lineTo(x + 5 + rand("sl", i) * 6, y + 0.8);
      }
      ctx.stroke();
      const far = ctx.createLinearGradient(0, 0, 0, 300);
      far.addColorStop(0, "rgba(200,160,100,0.30)"); far.addColorStop(1, "rgba(200,160,100,0)");
      ctx.fillStyle = far; ctx.fillRect(0, 0, W, 300);
    } else if (it.name === "hail") {
      ctx.fillStyle = "rgba(200,225,255,0.08)"; ctx.fillRect(0, 0, W, H);
      for (let i = 0; i < 60; i++) {
        const x = (rand("hx", i) * W + t * 60) % W, y = (rand("hy", i) * H + t * (520 + rand("hv", i) * 200)) % H, r = 1.4 + rand("hr", i) * 1.6;
        const g = ctx.createRadialGradient(x - r * 0.3, y - r * 0.3, 0, x, y, r);
        g.addColorStop(0, "rgba(255,255,255,0.95)"); g.addColorStop(1, "rgba(200,220,240,0.7)");
        ctx.fillStyle = g; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
      }
    } else if (it.name === "snow") {
      // three depths: small slow far flakes, mid flakes, and a few large soft flakes close to the lens
      ctx.fillStyle = "rgba(210,232,255,0.10)"; ctx.fillRect(0, 0, W, H);
      [[90, 0.9, 30, 0.55], [60, 2.0, 55, 0.75], [10, 6, 90, 0.28]].forEach(([n, size, speed, alpha], layer) => {
        for (let i = 0; i < n; i++) {
          const r = size * (0.7 + rand("snr", layer, i) * 0.6);
          const x = (rand("snx", layer, i) * W + Math.sin(t * (0.8 + layer * 0.3) + i) * (10 + layer * 12) + t * (10 + layer * 8)) % W;
          const y = (rand("sny", layer, i) * (H + 20) + t * speed * (0.8 + rand("sns", layer, i) * 0.4)) % (H + 20) - 10;
          if (layer === 2) {
            ctx.globalAlpha = fadeIn * alpha; ctx.drawImage(softDot(), x - r, y - r, r * 2, r * 2); ctx.globalAlpha = fadeIn;
            continue;
          }
          ctx.fillStyle = `rgba(250,252,255,${alpha * (0.7 + rand("sna", layer, i) * 0.3)})`;
          ctx.fillRect(x - r * 0.7, y - r * 0.7, r * 1.4, r * 1.4);
        }
      });
    } else if (it.name === "fog") {
      // rolling banks that hug the ground, denser toward the far side
      for (let i = 0; i < 12; i++) {
        const lane = i % 3, x = ((rand("fgx", i) * (W + 600) + t * (10 + lane * 6 + i)) % (W + 600)) - 300;
        const y = 180 + lane * 150 + Math.sin(t * 0.3 + i) * 12;
        const g = ctx.createRadialGradient(x, y, 20, x, y, 300);
        g.addColorStop(0, `rgba(222,230,226,${0.30 - lane * 0.06})`); g.addColorStop(1, "rgba(222,230,226,0)");
        ctx.fillStyle = g; ctx.beginPath(); ctx.ellipse(x, y, 340, 90, 0, 0, Math.PI * 2); ctx.fill();
      }
      const far = ctx.createLinearGradient(0, 100, 0, 340);
      far.addColorStop(0, "rgba(214,222,218,0.34)"); far.addColorStop(1, "rgba(214,222,218,0)");
      ctx.fillStyle = far; ctx.fillRect(0, 100, W, 240);
    } else if (it.name === "gale") {
      ctx.lineCap = "round";
      for (let i = 0; i < 26; i++) {
        const y = rand("gly", i) * H, len = 60 + rand("gll", i) * 120, x = (rand("glx", i) * (W + 300) + t * (520 + i * 9)) % (W + 300) - 150;
        ctx.strokeStyle = `rgba(235,245,230,${0.18 + rand("gla", i) * 0.22})`; ctx.lineWidth = 1.5;
        ctx.beginPath(); ctx.moveTo(x, y); ctx.quadraticCurveTo(x + len * 0.5, y - 8 * Math.sin(t * 2 + i), x + len, y); ctx.stroke();
      }
      ctx.fillStyle = "rgba(150,200,110,0.8)";
      for (let i = 0; i < 14; i++) {
        const x = (rand("lfx", i) * W + t * 380) % W, y = (rand("lfy", i) * H + Math.sin(t * 3 + i) * 30) % H;
        ctx.save(); ctx.translate(x, y); ctx.rotate(t * 4 + i); ctx.fillRect(-4, -1.5, 8, 3); ctx.restore();
      }
    } else if (it.name === "aurora") {
      ctx.globalCompositeOperation = "lighter";
      const bands = [["rgba(90,255,190,0.16)", 0], ["rgba(140,120,255,0.13)", 1.7], ["rgba(255,120,220,0.09)", 3.1]];
      for (const [color, ph] of bands) {
        ctx.fillStyle = color; ctx.beginPath(); ctx.moveTo(0, 0);
        for (let x = 0; x <= W; x += 24) ctx.lineTo(x, 70 + 40 * Math.sin(x / 140 + t * 0.6 + ph) + 26 * Math.sin(x / 57 - t * 0.9));
        ctx.lineTo(W, 0); ctx.closePath(); ctx.fill();
      }
      for (let i = 0; i < 40; i++) {
        const a = 0.3 + 0.5 * Math.abs(Math.sin(t * 2 + i));
        ctx.fillStyle = `rgba(230,240,255,${a})`; ctx.fillRect(rand("aux", i) * W, rand("auy", i) * H * 0.6, 2, 2);
      }
      ctx.globalCompositeOperation = "source-over";
    }
    ctx.restore();
    // Opening and every change: a banner with the weather and what it favours.
    const shown = it.since > 0 ? 2.2 : 2.6;
    if (it.s - it.since < shown) {
      const k = (it.s - it.since) / shown;
      const hint = WEATHER_HINT[it.name] || "";
      const w = Math.max(190, 26 + 9 * hint.length);
      ctx.save(); ctx.globalAlpha = clamp01(Math.min(k / 0.08, (1 - k) / 0.3));
      ctx.fillStyle = "rgba(10,20,24,0.78)"; roundRect(ctx, W / 2 - w / 2, 36, w, hint ? 52 : 32, 14); ctx.fill();
      ctx.fillStyle = "#f3f4da"; ctx.font = "800 17px system-ui, sans-serif"; ctx.textAlign = "center";
      ctx.fillText((it.since > 0 ? "天气转为 " : "") + (WEATHER_ZH[it.name] || it.name), W / 2, 59);
      if (hint) { ctx.fillStyle = "#cfe0c8"; ctx.font = "600 12px system-ui, sans-serif"; ctx.fillText(hint, W / 2, 78); }
      ctx.restore();
    }
  }

  function drawBolt(ctx, it) {
    const k = it.age / 0.4;
    ctx.save(); ctx.globalAlpha = clamp01(1 - k);
    ctx.globalCompositeOperation = "lighter";
    for (const [width, color] of [[9, "rgba(150,180,255,0.35)"], [3.2, "rgba(245,248,255,0.95)"]]) {
      ctx.strokeStyle = color; ctx.lineWidth = width; ctx.lineJoin = "round";
      ctx.beginPath(); let x = it.x + (rand("bx", it.seed) - 0.5) * 60, y = it.y - 360; ctx.moveTo(x, y);
      for (let i = 1; i <= 9; i++) {
        y = it.y - 360 + i * 40;
        x = i === 9 ? it.x : x + (rand("bj", it.seed * 16 + i) - 0.5) * 46;
        ctx.lineTo(x, Math.min(y, it.y));
      }
      ctx.stroke();
    }
    const g = ctx.createRadialGradient(it.x, it.y, 0, it.x, it.y, 46);
    g.addColorStop(0, "rgba(230,240,255,0.8)"); g.addColorStop(1, "rgba(230,240,255,0)");
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(it.x, it.y, 46, 0, Math.PI * 2); ctx.fill();
    ctx.restore();
  }

  function drawBar(ctx, cam, it) {
    const [x, y] = worldToScreen(cam, it.x, it.y);
    const w = 58, h = 6;
    const left = Math.round(x - w / 2), top = Math.round(y);
    ctx.save(); ctx.globalAlpha = it.alpha;
    ctx.fillStyle = "rgba(8,16,18,0.78)"; roundRect(ctx, left - 2, top - 2, w + 4, h + 7, 3); ctx.fill();
    const hpw = w * clamp01(it.hp / it.max), chipw = w * clamp01(it.chip / it.max);
    ctx.fillStyle = "#f4f0d8"; ctx.fillRect(left, top, chipw, h);
    ctx.fillStyle = it.team ? "#f96f6f" : "#57c1f7"; ctx.fillRect(left, top, hpw, h);
    if (it.hp / it.max < 0.3) { ctx.fillStyle = "rgba(255,90,60,0.35)"; ctx.fillRect(left, top, hpw, h); }
    if (it.shield > 0) {
      const sw = Math.min(w, w * it.shield / it.max);
      ctx.fillStyle = "rgba(220,250,255,0.85)"; ctx.fillRect(left + Math.max(0, Math.min(hpw, w - sw)), top, sw, 3);
    }
    // energy
    const full = it.energy >= 80;
    ctx.fillStyle = full ? "#ffe066" : "#c9a640"; ctx.fillRect(left, top + h + 1, w * clamp01(it.energy / 80), 2);
    // star pips
    for (let i = 0; i < it.star; i++) {
      ctx.fillStyle = it.star === 3 ? "#ffd86b" : "#f2e6b0";
      ctx.beginPath(); ctx.arc(left - 7 - i * 6, top + 3, 2.2, 0, Math.PI * 2); ctx.fill();
    }
    // status chips
    it.statuses.forEach(([ch, color], i) => {
      const cx = left + w + 9 + i * 13, cy = top + 3;
      ctx.fillStyle = color; ctx.beginPath(); ctx.arc(cx, cy, 6, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = "#14201f"; ctx.font = "700 9px system-ui, sans-serif"; ctx.textAlign = "center"; ctx.fillText(ch, cx, cy + 3);
    });
    if (it.showName) {
      ctx.font = "600 12px 'PingFang SC', system-ui, sans-serif"; ctx.textAlign = "center";
      const tw = ctx.measureText(it.name).width + 12;
      ctx.fillStyle = "rgba(8,16,18,0.85)"; roundRect(ctx, x - tw / 2, top - 22, tw, 17, 8); ctx.fill();
      ctx.fillStyle = "#f3f4da"; ctx.fillText(it.name + " " + "★".repeat(it.star), x, top - 9);
    }
    ctx.restore();
  }
  const NUMBER_COLORS = { damage: ["#ffffff", "#4a1a14"], super: ["#ffb13b", "#4a1400"], weak: ["#c6ccd2", "#22282c"], crit: ["#ffe45c", "#4a2200"],
    heal: ["#8dff9a", "#0c3a18"], shield: ["#a8f0ff", "#0c2a3a"], absorb: ["#a8d8e8", "#0c2030"] };
  function drawNumber(ctx, cam, it) {
    const [x, y] = worldToScreen(cam, it.x, it.y);
    const [fill, stroke] = NUMBER_COLORS[it.kind] || NUMBER_COLORS.damage;
    ctx.save(); ctx.translate(x, y); ctx.scale(it.scale, it.scale); ctx.globalAlpha = it.alpha;
    ctx.font = `900 ${Math.round(it.size)}px system-ui, sans-serif`; ctx.textAlign = "center"; ctx.lineJoin = "round";
    ctx.lineWidth = 5; ctx.strokeStyle = stroke; ctx.strokeText(it.text, 0, 0);
    ctx.fillStyle = fill; ctx.fillText(it.text, 0, 0);
    if (it.kind === "super") { ctx.font = "800 11px system-ui, sans-serif"; ctx.lineWidth = 3; ctx.strokeText("效果拔群", 0, 14); ctx.fillText("效果拔群", 0, 14); }
    if (it.kind === "weak") { ctx.font = "700 10px system-ui, sans-serif"; ctx.lineWidth = 3; ctx.strokeText("效果不佳", 0, 12); ctx.fillText("效果不佳", 0, 12); }
    ctx.restore();
  }
  function drawLabel(ctx, cam, it) {
    const [x, y] = worldToScreen(cam, it.x, it.y);
    ctx.save(); ctx.translate(x, y); ctx.scale(it.scale, it.scale); ctx.globalAlpha = it.alpha;
    ctx.font = `700 ${it.big ? 15 : 13}px 'PingFang SC', system-ui, sans-serif`; ctx.textAlign = "center";
    const text = (it.glyph ? it.glyph + " " : "") + it.text;
    const tw = ctx.measureText(text).width + 14;
    ctx.fillStyle = "rgba(10,18,20,0.82)"; roundRect(ctx, -tw / 2, -14, tw, 20, 10); ctx.fill();
    ctx.strokeStyle = hexA(it.color, 0.9); ctx.lineWidth = 1.5; ctx.stroke();
    ctx.fillStyle = it.color; ctx.fillText(text, 0, 1);
    ctx.restore();
  }
  function drawBanner(ctx, plan, it, images) {
    const unit = plan.units[it.unit];
    const k = it.k;
    const inK = ease("easeOutCubic", clamp01(k / 0.22)), outK = ease("easeInCubic", clamp01((k - 0.78) / 0.22));
    const ally = it.team === 0;
    const y = ally ? H - 190 : 70, h = 92;
    const slide = (1 - inK) * (ally ? -1 : 1) * W + outK * (ally ? 1 : -1) * W;
    ctx.save(); ctx.translate(slide, 0);
    ctx.globalAlpha = 0.92;
    const g = ctx.createLinearGradient(0, y, W, y + h);
    g.addColorStop(0, hexA(it.pal[3], 0.0)); g.addColorStop(0.2, hexA(it.pal[3], 0.92)); g.addColorStop(0.8, hexA(it.pal[2], 0.92)); g.addColorStop(1, hexA(it.pal[2], 0));
    ctx.fillStyle = g;
    ctx.beginPath(); ctx.moveTo(0, y + 14); ctx.lineTo(W, y); ctx.lineTo(W, y + h - 14); ctx.lineTo(0, y + h); ctx.closePath(); ctx.fill();
    ctx.globalAlpha = 1;
    // speed lines
    ctx.strokeStyle = hexA(it.pal[0], 0.35); ctx.lineWidth = 2;
    for (let i = 0; i < 9; i++) { const ly = y + 12 + i * 8, off = (k * 900 + i * 137) % W; ctx.beginPath(); ctx.moveTo(off, ly); ctx.lineTo(off + 120, ly - 4); ctx.stroke(); }
    const portrait = unit.pmd && unit.pmd.portrait ? images[((plan.pmd && plan.pmd.base) || "/pmd/") + unit.pmd.portrait] : null;
    const img = portrait || images[unit.sprite];
    const px = ally ? 210 : W - 210;
    if ((it.star || 1) >= 3) {
      // 3★: gold glow behind the card and three stars above it
      const g = ctx.createRadialGradient(px, y + h / 2, 10, px, y + h / 2, 110);
      g.addColorStop(0, "rgba(255,214,90,0.55)"); g.addColorStop(1, "rgba(255,214,90,0)");
      ctx.fillStyle = g; ctx.fillRect(px - 110, y - 40, 220, h + 80);
      for (let i = 0; i < 3; i++) drawStarGlyph(ctx, px + (i - 1) * 24, y - 34, 10, "#ffd45a");
    }
    if (portrait && (portrait.naturalWidth || portrait.width)) {
      // PMD 40x40 portrait: an integer-scaled framed card (no mirroring; the
      // portrait art faces the viewer).
      const size = 120, pulse = 1 + 0.03 * Math.sin(k * 20), x = px - size / 2, top = y + h / 2 - size / 2 - 6;
      ctx.save(); ctx.imageSmoothingEnabled = false;
      ctx.translate(px, top + size / 2); ctx.scale(pulse, pulse); ctx.translate(-px, -(top + size / 2));
      ctx.fillStyle = hexA(it.pal[3], 0.95); roundRect(ctx, x - 6, top - 6, size + 12, size + 12, 10); ctx.fill();
      ctx.strokeStyle = "#fffbe8"; ctx.lineWidth = 3; ctx.stroke();
      ctx.drawImage(portrait, x, top, size, size);
      ctx.restore();
    } else if (img && (img.naturalWidth || img.width)) {
      ctx.save(); ctx.beginPath(); ctx.rect(0, y - 40, W, h + 40); ctx.clip();
      ctx.imageSmoothingEnabled = false;
      const size = 168, pulse = 1 + 0.04 * Math.sin(k * 20);
      ctx.translate(px, y + h + 6); ctx.scale(ally ? -pulse : pulse, pulse);
      ctx.drawImage(img, -size / 2, -size, size, size);
      ctx.restore();
    }
    ctx.textAlign = ally ? "left" : "right";
    const tx = ally ? 320 : W - 320;
    ctx.font = "900 34px 'PingFang SC', system-ui, sans-serif"; ctx.lineWidth = 6; ctx.strokeStyle = "rgba(10,14,18,0.85)";
    ctx.strokeText(it.name, tx, y + 54); ctx.fillStyle = "#fffbe8"; ctx.fillText(it.name, tx, y + 54);
    ctx.font = "700 13px 'PingFang SC', system-ui, sans-serif"; ctx.fillStyle = hexA(it.pal[0], 0.95);
    ctx.fillText((ally ? "我方 · " : "敌方 · ") + unit.name + " · 原生技能", tx, y + 76);
    ctx.restore();
  }

  // ------------------------------------------------------------ metrics
  /** Monotony dashboard numbers for one compiled plan. */
  function monotony(plan) {
    const primary = plan.actions.filter((a) => !a.secondary && !a.terrain);
    const q = (x) => Math.round(x / 0.05) * 0.05;
    const combos = {}, raw = {};
    for (const a of primary) {
      const key = [q(a.anticipation), q(a.travel), q(a.recover)].map((v) => v.toFixed(2)).join("/");
      combos[key] = (combos[key] || 0) + 1;
      const rk = [a.tl.release - a.tl.start, a.impact - a.tl.release, a.tl.end - a.impact].map((v) => q(v).toFixed(2)).join("/");
      raw[rk] = (raw[rk] || 0) + 1;
    }
    const top = (m) => { const rows = Object.entries(m).sort((x, y) => y[1] - x[1]); return { rows, share: rows.length ? rows[0][1] / primary.length : 0, top3: rows.slice(0, 3).reduce((s, r) => s + r[1], 0) / Math.max(1, primary.length) }; };
    let maxSim = 0, clear = 0, frames = 0;
    for (let s = 0; s <= plan.duration; s += 0.05) {
      frames++;
      let active = 0, hot = 0;
      for (const a of primary) {
        if (a.start <= s && s <= a.end) active++;
        if (a.release - 0.1 <= s && s <= a.impact + 0.1) hot++;
      }
      maxSim = Math.max(maxSim, active);
      const cam = plan.cameras.some((c) => c.t0 <= s && s <= c.t1 && c.prio >= 2);
      if (hot <= 1 || cam) clear++;
    }
    const families = {};
    for (const a of primary) families[a.family] = (families[a.family] || 0) + 1;
    const hitstops = (plan.hitstops || []).map((h) => ({ kind: h.kind, at: round3(h.at), frames60: Math.round(h.dwell * 60) }));
    return {
      actions: primary.length,
      combos: top(combos), timeline_combos: top(raw),
      max_simultaneous: maxSim,
      clear_focus_pct: frames ? Math.round(clear / frames * 1000) / 10 : 0,
      hitstops, hitstop_visible: hitstops.filter((h) => h.frames60 >= 2).length,
      families, family_variety: Object.keys(families).length,
      kos: primary.filter((a) => a.ko).length, ults: primary.filter((a) => a.ult).length,
      chains: plan.chains.length,
    };
  }

  // ----------------------------------------------------------- telemetry
  function teamTotals(plan, p) {
    const s = toSim(plan, p);
    const out = { alive: [0, 0], hp: [0, 0], maxHp: [0, 0], count: [0, 0] };
    for (const idx of plan.order) {
      const u = plan.units[idx];
      const st = stateAt(u, s);
      out.count[u.team] += 1;
      out.maxHp[u.team] += u.max_hp;
      out.hp[u.team] += Math.max(0, st.hp);
      if (!u.death || s < u.death.t) out.alive[u.team] += 1;
    }
    return out;
  }
  function logEntries(plan) {
    return (plan.script.log || []).map((row) => ({ t: toPlayback(plan, row.t), text: row.text }));
  }

  // ------------------------------------------------------------ browser
  class BattleRenderer {
    constructor(canvas, script, options = {}) {
      this.canvas = canvas;
      this.options = options;
      this.images = {};
      this.hover = null;
      this.selected = null;
      this.style = options.style === "classic" ? "classic" : "pmd";
      this.pmd = options.pmd || null;
      this.setScript(script, options.pack);
      this._onMove = (ev) => {
        const rect = canvas.getBoundingClientRect();
        const x = (ev.clientX - rect.left) / rect.width * W, y = (ev.clientY - rect.top) / rect.height * H;
        this.hover = this.hitTest(x, y, this.lastT || 0);
        if (this.lastT != null) this.render(this.lastT);
      };
      this._onLeave = () => { this.hover = null; if (this.lastT != null) this.render(this.lastT); };
      canvas.addEventListener?.("mousemove", this._onMove);
      canvas.addEventListener?.("mouseleave", this._onLeave);
    }
    setScript(script, pack) {
      this.script = script;
      this.pack = pack ? (pack.clips ? pack : mergePacks(pack)) : (this.pack || mergePacks(null));
      this.plan = compile(script, this.pack, { style: this.style, pmd: this.pmd });
      // Paint every stage variant this battle will show up front, so a weather change never stalls a frame.
      for (const [, w] of this.plan.weather) background(this.plan, w);
      this.plan.boxes = this.boxes ||= {};
      this.ready = this._loadImages();
    }
    setPack(pack) {
      this.pack = pack.clips ? pack : mergePacks(pack);
      this.plan = compile(this.script, this.pack, { style: this.style, pmd: this.pmd });
      this.plan.boxes = this.boxes ||= {};
      if (this.lastT != null) this.render(this.lastT);
    }
    /** Switch sprite style ('pmd' | 'classic') without touching the timeline. */
    setStyle(style, pmd) {
      this.style = style === "classic" ? "classic" : "pmd";
      if (pmd !== undefined) this.pmd = pmd;
      this.plan = compile(this.script, this.pack, { style: this.style, pmd: this.pmd });
      this.plan.boxes = this.boxes ||= {};
      this.ready = this._loadImages();
      if (this.lastT != null) this.render(this.lastT);
      return this.ready;
    }
    get duration() { return this.plan.playbackDuration; }
    _loadImages() {
      const urls = [...new Set((this.script.units || []).map((u) => u.sprite))];
      for (const unit of Object.values(this.plan.units)) {
        if (!unit.pmd) continue;
        urls.push(pmdAtlasUrl(this.plan, unit, false));
        if (unit.pmdShiny) urls.push(pmdAtlasUrl(this.plan, unit, true));
        if (unit.pmd.portrait) urls.push(((this.pmd && this.pmd.base) || "/pmd/") + unit.pmd.portrait);
      }
      return Promise.all([...new Set(urls)].map((url) => this.images[url] ? Promise.resolve() : new Promise((resolve) => {
        if (typeof Image !== "function") return resolve();
        const img = new Image();
        img.onload = () => {
          this.images[url] = img;
          this.boxes[url] = opaqueBounds(img);
          resolve();
          if (this.lastT != null) this.render(this.lastT);
        };
        img.onerror = () => resolve();
        img.src = url;
      })));
    }
    resize() {
      const dpr = Math.max(1, Math.min(3, (typeof window !== "undefined" && window.devicePixelRatio) || 1));
      if (this.canvas.width !== Math.round(W * dpr) || this.canvas.height !== Math.round(H * dpr)) {
        this.canvas.width = Math.round(W * dpr); this.canvas.height = Math.round(H * dpr);
      }
      this.dpr = dpr;
    }
    render(t) {
      this.resize();
      const before = this.lastT;
      this.lastT = clamp(t, 0, this.duration);
      this._emitCues(before, this.lastT);
      const ctx = this.canvas.getContext("2d");
      const list = frame(this.plan, this.lastT, { hover: this.hover, selected: this.selected });
      this.lastList = list;
      ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
      paint(ctx, this.plan, list, this.images, { dpr: this.dpr });
      return list;
    }
    /** Playback cues for the page (docs/72 haptics): a window "battle:cue" event when
     * forward playback crosses a signature move's impact (kind "ult") or a
     * super-effective hit (kind "super"). Seeks and big jumps stay silent. */
    _emitCues(from, to) {
      if (from == null || !(to > from) || to - from > 1 || typeof window === "undefined"
        || typeof window.dispatchEvent !== "function" || typeof CustomEvent !== "function") return;
      const a = toSim(this.plan, from), b = toSim(this.plan, to);
      const fire = (detail) => window.dispatchEvent(new CustomEvent("battle:cue", { detail }));
      for (const act of this.plan.actions) {
        if (act.ult && act.impact > a && act.impact <= b) {
          fire({ kind: "ult", team: this.plan.units[act.actor]?.team, name: act.skill?.name || "" });
        }
      }
      for (const n of this.plan.numbers) {
        if (n.kind === "super" && n.t > a && n.t <= b) fire({ kind: "super", team: this.plan.units[n.unit]?.team });
      }
    }
    hitTest(x, y, t) {
      const s = toSim(this.plan, t);
      let best = null, bestD = 1e9;
      for (const idx of this.plan.order) {
        const u = this.plan.units[idx];
        if (u.death && s > u.death.t) continue;
        const c = bodyCenter(this.plan, u, s, 0.5);
        const d = Math.hypot(c.x - x, c.y - y);
        if (d < c.size * 0.55 && d < bestD) { best = idx; bestD = d; }
      }
      return best;
    }
    teamTotals(t) { return teamTotals(this.plan, t); }
    log() { return logEntries(this.plan); }
    monotony() { return monotony(this.plan); }
    destroy() {
      this.canvas.removeEventListener?.("mousemove", this._onMove);
      this.canvas.removeEventListener?.("mouseleave", this._onLeave);
    }
  }

  function opaqueBounds(img) {
    const w = img.naturalWidth || img.width, h = img.naturalHeight || img.height;
    try {
      const c = makeCanvas(w, h), g = c.getContext("2d");
      g.drawImage(img, 0, 0);
      const data = g.getImageData(0, 0, w, h).data;
      let x0 = w, y0 = h, x1 = -1, y1 = -1;
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
        if (data[(y * w + x) * 4 + 3] > 8) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
      }
      return x1 < 0 ? { x: 0, y: 0, w, h } : { x: x0, y: y0, w: x1 - x0 + 1, h: y1 - y0 + 1 };
    } catch (error) {
      return { x: 0, y: 0, w, h };
    }
  }

  /** Sprite style: ?sprites=classic|pmd beats localStorage 'poketactics.sprite.style'; default pmd. */
  const STYLE_KEY = "poketactics.sprite.style";
  function spriteStyle(search) {
    try {
      const query = new URLSearchParams(search != null ? search : (typeof location !== "undefined" ? location.search : ""));
      const asked = query.get("sprites");
      if (asked === "classic" || asked === "pmd") return asked;
      const saved = typeof localStorage !== "undefined" ? localStorage.getItem(STYLE_KEY) : null;
      if (saved === "classic" || saved === "pmd") return saved;
    } catch (error) { /* storage blocked: default */ }
    return "pmd";
  }
  function saveSpriteStyle(style) {
    try { if (typeof localStorage !== "undefined") localStorage.setItem(STYLE_KEY, style === "classic" ? "classic" : "pmd"); } catch (error) { /* ignore */ }
  }
  /** Manifests for the species in a script (one request; missing species fall back to classic). */
  async function loadPmd(script, fetchImpl = typeof fetch === "function" ? fetch : null) {
    if (!fetchImpl) return null;
    const ids = [...new Set((script.units || []).map((u) => u.sid))].join(",");
    try {
      const response = await fetchImpl(`/api/pmd/manifest?species=${ids}`, { cache: "force-cache" });
      if (!response.ok) throw new Error(String(response.status));
      const data = await response.json();
      return { base: data.base || "/pmd/", species: data.species || {}, fallback: data.fallback || {}, actions: data.actions || null };
    } catch (error) {
      return null;
    }
  }

  async function loadPack(fetchImpl = typeof fetch === "function" ? fetch : null) {
    if (!fetchImpl) return mergePacks(null);
    try {
      const response = await fetchImpl("/api/animation/pack", { cache: "no-store" });
      if (!response.ok) throw new Error(String(response.status));
      return mergePacks(await response.json());
    } catch (error) {
      return mergePacks(null);
    }
  }

  return {
    W, H, EASE, ease, hash, rand, samplePortable, sampleTrack, mergePacks, compile, frame, paint, toSim, toPlayback,
    project, monotony, teamTotals, logEntries, unitPose, BattleRenderer, loadPack, TYPE_COLORS, STATUS_LOOK,
    resolveRecipe, sampleParts, PART_FIELDS, loadPmd, spriteStyle, saveSpriteStyle, STYLE_KEY, DEFAULT_PMD_ACTIONS,
  };
});
