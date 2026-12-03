/* Page layout & interaction review (docs/85).
 *
 * Walks the key flows — hub, /play prep (augment overlay, shop, unit detail, item /
 * teaching-machine panels, scouting, star-up route sheet), the battle replay dialog and
 * the tactical dex with its tabs — on desktop, tablet and phone viewports, takes
 * screenshots and runs automated layout / interaction checks. Writes
 *   <out>/<viewport>/NN-<flow>-<step>.png, <out>/findings.json, <out>/index.html
 *
 * usage: node ui_review.js --base http://127.0.0.1:8901 [--out reports/ui-review/<date>]
 *          [--viewports desktop-1440,phone-390] [--flows hub,play,route,battle,dex]
 * Needs the `playwright` package (NODE_PATH) and a Chromium build; the server must be a
 * throwaway one (the review creates games through /api/demo/action).
 * This file only observes: it never edits product code or saves outside its own games. */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

// ---------------------------------------------------------------- arguments
const args = Object.fromEntries(process.argv.slice(2).reduce((acc, a, i, all) => {
  if (a.startsWith('--')) acc.push([a.slice(2), all[i + 1] && !all[i + 1].startsWith('--') ? all[i + 1] : 'true']);
  return acc;
}, []));
const BASE = (args.base || 'http://127.0.0.1:8901').replace(/\/$/, '');
const TODAY = new Date().toISOString().slice(0, 10);
const OUT = path.resolve(args.out || path.join(__dirname, '../../reports/ui-review', TODAY));
const VIEWPORTS = {
  'desktop-1440': {viewport: {width: 1440, height: 900}, touch: false},
  'desktop-1280': {viewport: {width: 1280, height: 720}, touch: false},
  'tablet-820': {viewport: {width: 820, height: 1180}, touch: true, dpr: 2},
  'phone-390': {viewport: {width: 390, height: 844}, touch: true, dpr: 3},
  'phone-360': {viewport: {width: 360, height: 740}, touch: true, dpr: 2},
  // Optional (not in the default run): phone held sideways.
  'phone-landscape': {viewport: {width: 844, height: 390}, touch: true, dpr: 3},
};
const DEFAULT_VIEWPORTS = ['desktop-1440', 'desktop-1280', 'tablet-820', 'phone-390', 'phone-360'];
const pick = (list, all) => (list && list !== 'true' ? list.split(',').map((s) => s.trim()).filter(Boolean) : all);
const RUN_VIEWPORTS = pick(args.viewports, DEFAULT_VIEWPORTS);
const RUN_FLOWS = pick(args.flows, ['hub', 'play', 'route', 'battle', 'dex']);
const SLOW = Number(args.slow || 1);            // multiply waits on a loaded machine
const T = (ms) => Math.round(ms * SLOW);

// ---------------------------------------------------------------- findings
const findings = [];
const steps = [];
function add(ctx, check, level, message, detail = {}) {
  findings.push({viewport: ctx.vp, flow: ctx.flow, step: ctx.step, check, level, message, detail, shot: ctx.shot || null});
}

// ---------------------------------------------------------------- game API
async function api(params) {
  const r = await fetch(`${BASE}/api/demo/action?${new URLSearchParams(params)}`);
  return r.json();
}
class Game {
  constructor() { this.sid = null; this.state = null; }
  async cmd(q) {
    const p = {...q};
    if (this.sid) p.sid = this.sid;
    if (this.state?.save?.sequence != null) p.expected_sequence = String(this.state.save.sequence);
    const r = await api(p);
    if (r.state) this.state = r.state;
    if (r.sid) this.sid = r.sid;
    return r;
  }
  async refresh() { const r = await api({cmd: 'state', sid: this.sid}); if (r.state) this.state = r.state; return this.state; }
  static async create(seed) { const g = new Game(); await g.cmd({cmd: 'new', mode: 'arena', seed: String(seed)}); return g; }
  async settle() {
    for (const p of this.state.augments?.pending || []) await this.cmd({cmd: 'claim_augment', id: p.id, choice: p.options[0].id});
    const draft = this.state.depth?.draft;
    if (draft && draft.status === 'pending' && draft.your_turn) {
      const option = (draft.options || []).find((o) => o.taken_by == null);
      if (option) await this.cmd({cmd: 'draft', index: String(option.index)});
    }
  }
  pendingStarUp() {
    const s = this.state;
    for (const row of s.board) for (const p of row) if (p?.mod_options?.length) return true;
    return s.bench.some((p) => p?.mod_options?.length);
  }
  async buyAndField(maxBuys = 3) {
    for (let k = 0; k < maxBuys; k++) {
      const i = this.state.shop.findIndex((p) => p && p.buyable);
      if (i < 0) break;
      if (!(await this.cmd({cmd: 'buy', i: String(i)})).ok) break;
    }
    for (let col = 0; col < 6; col++) {
      const b = this.state.bench.findIndex(Boolean);
      if (b < 0) break;
      if (!(await this.cmd({cmd: 'bench_to_board', bench: String(b), col: String(col), row: '0'})).ok) break;
    }
  }
}

// ---------------------------------------------------------------- browser helpers
function chromiumPath() {
  if (process.env.UI_REVIEW_CHROME) return process.env.UI_REVIEW_CHROME;
  const root = path.join(process.env.HOME || '', '.cache/ms-playwright');
  const dirs = fs.existsSync(root) ? fs.readdirSync(root).filter((d) => /^chromium-\d+$/.test(d)).sort((a, b) => Number(a.split('-')[1]) - Number(b.split('-')[1])) : [];
  for (const d of dirs.reverse()) for (const p of ['chrome-linux64/chrome', 'chrome-linux/chrome']) if (fs.existsSync(path.join(root, d, p))) return path.join(root, d, p);
  return undefined;
}

// Runs in the page before any script: layout-shift accounting.
function initScript() {
  window.__uiReview = {cls: 0, shifts: []};
  try {
    new PerformanceObserver((list) => {
      for (const e of list.getEntries()) {
        if (e.hadRecentInput) continue;
        window.__uiReview.cls += e.value;
        const src = (e.sources || []).map((s) => s.node && s.node.nodeType === 1
          ? `${s.node.tagName.toLowerCase()}${s.node.id ? '#' + s.node.id : ''}${s.node.classList?.length ? '.' + [...s.node.classList].slice(0, 2).join('.') : ''}` : '').filter(Boolean);
        window.__uiReview.shifts.push({value: Number(e.value.toFixed(4)), t: Math.round(e.startTime), src});
      }
    }).observe({type: 'layout-shift', buffered: true});
  } catch (_) { /* unsupported */ }
}

async function newPage(context, ctx) {
  const page = await context.newPage();
  page.on('pageerror', (e) => add(ctx, 'page-error', 'fail', `页面异常：${e.message}`, {stack: String(e.stack || '').split('\n').slice(0, 4)}));
  page.on('console', (m) => { if (m.type() === 'error' && !/fonts\.(googleapis|gstatic)/.test(m.text()) && !/ERR_FAILED/.test(m.text())) add(ctx, 'console-error', 'warn', `控制台错误：${m.text().slice(0, 300)}`); });
  page.on('requestfailed', (r) => { if (!/fonts\.(googleapis|gstatic)/.test(r.url())) add(ctx, 'request-failed', 'warn', `请求失败：${r.url().replace(BASE, '')} (${r.failure()?.errorText})`); });
  page.on('response', (r) => { if (r.status() >= 400 && !/fonts\./.test(r.url())) add(ctx, 'http-error', 'warn', `HTTP ${r.status()}：${r.url().replace(BASE, '')}`); });
  return page;
}

let shotIndex = 0;
async function shot(page, ctx, name, opts = {}) {
  const dir = path.join(OUT, ctx.vp);
  fs.mkdirSync(dir, {recursive: true});
  const file = `${String(++shotIndex).padStart(2, '0')}-${ctx.flow}-${name}.png`;
  try {
    if (opts.element) await page.locator(opts.element).first().screenshot({path: path.join(dir, file), timeout: T(15000)});
    else await page.screenshot({path: path.join(dir, file), fullPage: Boolean(opts.full), timeout: T(30000)});
  } catch (e) {
    add(ctx, 'screenshot', 'info', `截图失败 ${name}：${e.message.split('\n')[0]}`);
    return null;
  }
  ctx.step = name;
  ctx.shot = `${ctx.vp}/${file}`;
  steps.push({viewport: ctx.vp, flow: ctx.flow, step: name, shot: ctx.shot});
  return ctx.shot;
}

const tapOrClick = async (page, ctx, selector, opts = {}) => {
  const loc = page.locator(selector).first();
  await loc.waitFor({state: 'visible', timeout: T(opts.timeout || 8000)});
  if (ctx.touch) await loc.tap({timeout: T(8000), force: Boolean(opts.force)});
  else await loc.click({timeout: T(8000), force: Boolean(opts.force)});
};

// A step that fails must not stop the review: record it and carry on.
async function attempt(ctx, label, fn) {
  try { return await fn(); } catch (e) {
    add(ctx, 'flow', 'fail', `${label} 未能完成：${e.message.split('\n')[0]}`);
    return undefined;
  }
}

// ---------------------------------------------------------------- in-page audit
/* Self-contained (serialized into the page). opts:
 *   touch, scope (selector; default document), dialogs [selectors], canvas selector,
 *   minTap, minFont, skipCovered, skipText */
function pageAudit(opts) {
  const vw = innerWidth, vh = innerHeight;
  const out = {issues: [], metrics: {vw, vh}};
  const issue = (check, level, message, detail) => out.issues.push({check, level, message, detail});
  const scope = opts.scope ? document.querySelector(opts.scope) : document.body;
  if (!scope) { issue('scope', 'info', `审查范围 ${opts.scope} 不存在`, {}); return out; }
  const sig = (el) => {
    if (!el || el.nodeType !== 1) return String(el);
    let s = el.tagName.toLowerCase();
    if (el.id) s += '#' + el.id;
    const cls = [...el.classList].filter((c) => !/^(reveal|is-|active|on|selected)/.test(c)).slice(0, 3);
    if (cls.length) s += '.' + cls.join('.');
    const data = [...el.attributes].find((a) => a.name.startsWith('data-') && !['data-i', 'data-uid'].includes(a.name));
    if (data) s += `[${data.name}]`;
    return s;
  };
  const text = (el) => (el.innerText || el.getAttribute('aria-label') || el.value || '').replace(/\s+/g, ' ').trim().slice(0, 24);
  const shown = (el) => el.checkVisibility ? el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true}) : el.getClientRects().length > 0;
  const r4 = (r) => ({x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height)});
  const clipAncestors = (el) => {
    const list = [];
    for (let p = el.parentElement; p && p !== document.documentElement; p = p.parentElement) {
      const cs = getComputedStyle(p);
      if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible' || cs.contain.includes('paint')) list.push(p);
    }
    return list;
  };
  const inClip = (el, x, y) => clipAncestors(el).every((p) => {
    const r = p.getBoundingClientRect();
    return x >= r.left && x <= r.right && y >= r.top && y <= r.bottom;
  });
  const INTERACTIVE = 'a[href],button,input:not([type=hidden]),select,textarea,summary,[role=button],[role=tab],[role=menuitem],[role=switch],[role=checkbox],[role=option],[tabindex]:not([tabindex="-1"])';
  const interactive = [...scope.querySelectorAll(INTERACTIVE)].filter((el) =>
    !el.disabled && el.getAttribute('aria-disabled') !== 'true' && !el.closest('[inert],[aria-hidden="true"]') && shown(el)
    && getComputedStyle(el).pointerEvents !== 'none');
  // Outermost candidates only (a span[tabindex] inside a button is not its own target).
  const targets = interactive.filter((el) => !interactive.some((o) => o !== el && o.contains(el) && o.tagName !== 'LABEL'));
  const onScreen = (r) => r.width > 0 && r.height > 0 && r.right > 0 && r.bottom > 0 && r.left < vw && r.top < vh;

  // 1. Horizontal overflow and content straddling the viewport edge.
  const docW = document.documentElement.scrollWidth;
  out.metrics.docScrollWidth = docW;
  const straddle = [];
  for (const el of scope.querySelectorAll('*')) {
    if (el.closest('svg') && el.tagName !== 'svg') continue;
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height || r.bottom < 0 || r.top > vh * 3) continue;
    const over = (r.right > vw + 1 && r.left < vw - 1) || (r.left < -1 && r.right > 1);
    if (!over || !shown(el)) continue;
    const cs = getComputedStyle(el);
    if (cs.position === 'fixed' && (r.left >= vw - 2 || r.right <= 2)) continue;
    // Clipped (and so scrollable or intentionally masked) by an ancestor inside the viewport?
    const clipped = clipAncestors(el).some((p) => { const pr = p.getBoundingClientRect(); return pr.right <= vw + 1 && pr.left >= -1; });
    if (clipped) continue;
    straddle.push(el);
  }
  const roots = straddle.filter((el) => !straddle.includes(el.parentElement));
  if (docW > vw + 1) issue('h-overflow', 'warn', `页面可横向滚动：scrollWidth ${docW} > 视口 ${vw}`, {offenders: roots.slice(0, 8).map((el) => ({el: sig(el), rect: r4(el.getBoundingClientRect()), text: text(el)}))});
  else if (roots.length) issue('edge-clip', 'warn', `${roots.length} 个元素越过视口左右边缘（被裁切，无法滚动查看）`, {offenders: roots.slice(0, 8).map((el) => ({el: sig(el), rect: r4(el.getBoundingClientRect()), text: text(el)}))});

  // 2. Tap / click target size.
  const minTap = opts.minTap || (opts.touch ? 40 : 24);
  const hard = opts.touch ? 32 : 16;
  const groups = new Map();
  let tapCount = 0;
  for (const el of targets) {
    const r = el.getBoundingClientRect();
    if (!onScreen(r)) continue;
    tapCount++;
    // Desktop sliders are dragged along their length; only the touch check cares about height.
    const range = el.type === 'range' && !opts.touch;
    if ((r.width >= minTap || range) && (r.height >= minTap || range)) continue;
    // Inline glossary terms inside running text are a different kind of target.
    const inline = getComputedStyle(el).display === 'inline';
    const key = `${sig(el)}${inline ? ' (inline)' : ''}`;
    const g = groups.get(key) || {el: key, count: 0, minW: 1e9, minH: 1e9, samples: [], inline};
    g.count++; g.minW = Math.min(g.minW, Math.round(r.width)); g.minH = Math.min(g.minH, Math.round(r.height));
    if (g.samples.length < 3) g.samples.push({text: text(el), rect: r4(r)});
    groups.set(key, g);
  }
  out.metrics.tapTargets = tapCount;
  const small = [...groups.values()].sort((a, b) => Math.min(a.minW, a.minH) - Math.min(b.minW, b.minH));
  const tooSmall = small.filter((g) => !g.inline && Math.min(g.minW, g.minH) < hard);
  const borderline = small.filter((g) => !g.inline && Math.min(g.minW, g.minH) >= hard);
  const inlineTerms = small.filter((g) => g.inline);
  if (tooSmall.length) issue('tap-small', 'warn', `${tooSmall.reduce((n, g) => n + g.count, 0)} 个可点目标小于 ${hard}px（${opts.touch ? '触屏' : '鼠标'}）`, {groups: tooSmall.slice(0, 12)});
  if (borderline.length) issue('tap-borderline', 'info', `${borderline.reduce((n, g) => n + g.count, 0)} 个可点目标在 ${hard}–${minTap}px 之间`, {groups: borderline.slice(0, 12)});
  if (inlineTerms.length && opts.touch) issue('tap-inline', 'info', `${inlineTerms.reduce((n, g) => n + g.count, 0)} 个行内可点术语（触屏较难点中）`, {groups: inlineTerms.slice(0, 6)});

  // 3. Small text (phone).
  if (!opts.skipText) {
    const minFont = opts.minFont || (opts.touch ? 11 : 10);
    const tg = new Map();
    let textNodes = 0;
    const walker = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT, {acceptNode: (n) => n.nodeValue.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT});
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      const el = n.parentElement;
      if (!el || el.closest('script,style,svg,noscript,[aria-hidden="true"]') || !shown(el)) continue;
      const rr = el.getBoundingClientRect();
      if (rr.width <= 2 || rr.height <= 2 || !onScreen(rr)) continue;   // sr-only / off screen
      const ecs = getComputedStyle(el);
      if (ecs.clip && ecs.clip.startsWith('rect(0')) continue;
      textNodes++;
      const fs = parseFloat(ecs.fontSize);
      if (fs <= 1 || fs >= minFont) continue;                           // font-size:0 = icon replacement
      const key = `${sig(el)} @${fs}px`;
      const g = tg.get(key) || {el: sig(el), fontSize: fs, count: 0, samples: []};
      g.count++;
      if (g.samples.length < 3) g.samples.push(n.nodeValue.trim().slice(0, 20));
      tg.set(key, g);
    }
    out.metrics.textNodes = textNodes;
    const list = [...tg.values()].sort((a, b) => a.fontSize - b.fontSize || b.count - a.count);
    if (list.length) issue('text-small', opts.touch ? 'warn' : 'info', `当前屏 ${list.reduce((n, g) => n + g.count, 0)} 段文字小于 ${minFont}px（最小 ${list[0].fontSize}px）`, {groups: list.slice(0, 12)});
  }

  // 4. Controls covered by something else (overlap / overlay intercepting taps).
  if (!opts.skipCovered) {
    const covered = [];
    const blocked = new Map();
    for (const el of targets) {
      const r = el.getBoundingClientRect();
      if (!onScreen(r) || r.width < 4 || r.height < 4) continue;
      const pts = [[r.left + r.width / 2, r.top + r.height / 2]];
      const hits = pts.filter(([x, y]) => x >= 0 && y >= 0 && x < vw && y < vh && inClip(el, x, y));
      if (!hits.length) continue;
      const [x, y] = hits[0];
      const hit = document.elementFromPoint(x, y);
      if (!hit || el.contains(hit) || hit.contains(el)) continue;
      // Occluder: nearest positioned ancestor of the hit element.
      let occ = hit, root = null;
      for (let p = hit; p && p !== document.body; p = p.parentElement) {
        const pos = getComputedStyle(p).position;
        if (pos !== 'static' && occ === hit && p !== hit) occ = p;
        if (pos === 'fixed') root = p;
      }
      if (getComputedStyle(hit).position !== 'static') occ = hit;
      const rootRect = root?.getBoundingClientRect();
      if (rootRect && rootRect.width * rootRect.height > 0.6 * vw * vh) occ = root;
      const or = occ.getBoundingClientRect();
      const occPos = getComputedStyle(occ).position;
      // A control scrolled under a sticky top bar is a scroll position, not a layout bug.
      if ((occPos === 'sticky' || occPos === 'fixed') && or.top <= 1 && or.height < vh * 0.3 && r.top < or.bottom && scrollY > 0) continue;
      if (or.width * or.height > 0.6 * vw * vh) {
        const k = sig(occ);
        const b = blocked.get(k) || {occluder: k, count: 0, samples: []};
        b.count++; if (b.samples.length < 4) b.samples.push(`${sig(el)} ${text(el)}`.trim());
        blocked.set(k, b);
      } else {
        covered.push({el: sig(el), text: text(el), rect: r4(r), by: sig(occ), byText: text(occ), byRect: r4(or)});
      }
    }
    if (covered.length) issue('covered-control', 'warn', `${covered.length} 个可点控件的中心被其他元素遮住（点不到）`, {items: covered.slice(0, 12)});
    for (const b of blocked.values()) issue('blocked-by-overlay', 'info', `${b.count} 个控件被全屏层 ${b.occluder} 挡住`, b);
  }

  // 5. Text overlapping other text.
  if (!opts.skipOverlap) {
    const boxes = [];
    const walker = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT, {acceptNode: (n) => n.nodeValue.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT});
    const range = document.createRange();
    for (let n = walker.nextNode(); n && boxes.length < 600; n = walker.nextNode()) {
      const el = n.parentElement;
      if (!el || el.closest('script,style,svg,[aria-hidden="true"]') || !shown(el)) continue;
      range.selectNodeContents(n);
      for (const rr of range.getClientRects()) {
        if (rr.width < 2 || rr.height < 2 || !onScreen(rr)) continue;
        boxes.push({el, r: rr, t: n.nodeValue.trim().slice(0, 16)});
      }
    }
    const overlaps = [];
    for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
      const a = boxes[i], b = boxes[j];
      if (a.el === b.el || a.el.contains(b.el) || b.el.contains(a.el)) continue;
      const ix = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left);
      const iy = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
      if (ix <= 2 || iy <= 2) continue;
      const area = ix * iy, minArea = Math.min(a.r.width * a.r.height, b.r.width * b.r.height);
      if (area < 0.25 * minArea) continue;
      const cx = Math.max(a.r.left, b.r.left) + ix / 2, cy = Math.max(a.r.top, b.r.top) + iy / 2;
      if (!inClip(a.el, cx, cy) || !inClip(b.el, cx, cy)) continue;
      // Both actually painted at that point: the lower one is not hidden by an opaque layer.
      const stack = document.elementsFromPoint(cx, cy);
      const ia = stack.findIndex((e) => e === a.el || a.el.contains(e)), ib = stack.findIndex((e) => e === b.el || b.el.contains(e));
      if (ia < 0 || ib < 0) continue;
      const [top, low] = ia < ib ? [ia, ib] : [ib, ia];
      const opaque = stack.slice(top + 1, low).some((e) => {
        const bg = getComputedStyle(e).backgroundColor;
        return !(bg === 'transparent' || /rgba\(.*,\s*0(\.\d+)?\)$/.test(bg) && parseFloat(bg.split(',')[3]) < 0.5) && !e.contains(stack[low]);
      });
      if (opaque) continue;
      overlaps.push({a: `${sig(a.el)} "${a.t}"`, b: `${sig(b.el)} "${b.t}"`, at: {x: Math.round(cx), y: Math.round(cy)}});
      if (overlaps.length >= 10) break;
    }
    if (overlaps.length) issue('text-overlap', 'warn', `${overlaps.length} 处文字互相重叠`, {items: overlaps});
  }

  // 6. Truncated labels (ellipsis / line clamp actually cutting text).
  const truncated = [];
  for (const el of scope.querySelectorAll('*')) {
    const cs = getComputedStyle(el);
    const clamp = cs.webkitLineClamp && cs.webkitLineClamp !== 'none';
    if (cs.textOverflow !== 'ellipsis' && !clamp) continue;
    if (!shown(el) || !onScreen(el.getBoundingClientRect())) continue;
    if ((clamp && el.scrollHeight > el.clientHeight + 2) || (!clamp && el.scrollWidth > el.clientWidth + 1)) truncated.push({el: sig(el), text: (el.textContent || '').trim().slice(0, 30)});
  }
  if (truncated.length) issue('text-truncated', 'info', `${truncated.length} 处文字被省略号截断`, {items: truncated.slice(0, 12)});

  // 7. Dialogs / sheets: fit the viewport, no double scrolling, no clipped content.
  for (const sel of opts.dialogs || []) {
    const d = document.querySelector(sel);
    if (!d || !shown(d)) continue;
    const r = d.getBoundingClientRect();
    const m = {sel, rect: r4(r)};
    const pos = getComputedStyle(d).position;
    m.position = pos;
    if (r.left < -1 || r.right > vw + 1) issue('dialog-overflow', 'warn', `${sel} 左右超出视口`, m);
    else if (r.top < -1 || r.bottom > vh + 1) {
      // A docked panel in the document flow scrolls with the page; a fixed / modal one must fit.
      if (pos === 'fixed' || d.matches(':modal')) issue('dialog-overflow', 'warn', `${sel} 上下超出视口`, m);
      else issue('dialog-inline-long', 'info', `${sel} 以页面内嵌方式展示，高 ${Math.round(r.height)}px（${(r.height / vh).toFixed(1)} 屏）`, m);
    }
    const scrollers = [d, ...d.querySelectorAll('*')].filter((e) => {
      const cs = getComputedStyle(e);
      return /(auto|scroll)/.test(cs.overflowY) && e.scrollHeight > e.clientHeight + 4 && shown(e);
    });
    m.scrollers = scrollers.map((e) => ({el: sig(e), client: e.clientHeight, scroll: e.scrollHeight}));
    const nested = scrollers.filter((e) => scrollers.some((o) => o !== e && o.contains(e)));
    if (nested.length) issue('nested-scroll', 'warn', `${sel} 内有嵌套滚动区（外层与内层都能纵向滚动）`, m);
    // Content cut off without a way to scroll to it.
    const hidden = [d, ...d.querySelectorAll('*')].filter((e) => {
      const cs = getComputedStyle(e);
      return cs.overflowY === 'hidden' && e.scrollHeight > e.clientHeight + 8 && shown(e) && e.clientHeight > 40 && !(cs.textOverflow === 'ellipsis' || (cs.webkitLineClamp && cs.webkitLineClamp !== 'none'));
    });
    if (hidden.length) issue('dialog-clipped', 'warn', `${sel} 内有内容被 overflow:hidden 裁掉`, {items: hidden.slice(0, 6).map((e) => ({el: sig(e), client: e.clientHeight, scroll: e.scrollHeight}))});
    out.metrics[`dialog:${sel}`] = m;
  }

  // 8. Scroll containers whose bottom is hidden under a fixed / sticky bar.
  const scrollers = [document.scrollingElement, ...scope.querySelectorAll('*')].filter((e) => {
    if (e === document.scrollingElement) return e.scrollHeight > vh + 4;
    const cs = getComputedStyle(e);
    return /(auto|scroll)/.test(cs.overflowY) && e.scrollHeight > e.clientHeight + 4 && shown(e) && e.clientHeight > 60;
  });
  const barClips = [];
  for (const s of scrollers.slice(0, 20)) {
    const isDoc = s === document.scrollingElement;
    const before = s.scrollTop;
    s.scrollTop = s.scrollHeight;
    const r = isDoc ? {left: 0, right: vw, top: 0, bottom: vh} : s.getBoundingClientRect();
    const bottom = Math.min(r.bottom, vh) - 4;
    let hiddenUnder = null;
    for (const fx of [0.25, 0.5, 0.75]) {
      const x = r.left + (Math.min(r.right, vw) - r.left) * fx;
      const stack = document.elementsFromPoint(x, bottom);
      if (!stack.length) continue;
      const topEl = stack[0];
      if (isDoc ? false : (s.contains(topEl) || topEl.contains(s))) continue;
      if (isDoc) {
        // Document: a fixed/sticky bar on top of in-flow content.
        let bar = topEl;
        for (let p = topEl; p && p !== document.body; p = p.parentElement) { const pos = getComputedStyle(p).position; if (pos === 'fixed' || pos === 'sticky') { bar = p; break; } }
        const pos = getComputedStyle(bar).position;
        if (pos !== 'fixed' && pos !== 'sticky') continue;
        const br = bar.getBoundingClientRect();
        if (br.height > vh * 0.45) continue;
        const under = stack.find((e) => !bar.contains(e) && !e.contains(bar) && e !== document.body && e !== document.documentElement && (e.innerText || '').trim() && e.getBoundingClientRect().height < vh * 0.5);
        if (under) { hiddenUnder = {bar: sig(bar), barRect: r4(br), content: sig(under), text: (under.innerText || '').trim().slice(0, 24)}; break; }
      } else {
        const under = stack.find((e) => s.contains(e) && e !== s && (e.innerText || '').trim());
        if (under) { hiddenUnder = {bar: sig(topEl), content: sig(under), text: (under.innerText || '').trim().slice(0, 24)}; break; }
      }
    }
    s.scrollTop = before;
    if (hiddenUnder) barClips.push({scroller: isDoc ? 'document' : sig(s), ...hiddenUnder});
  }
  if (barClips.length) issue('bar-clip', 'warn', `${barClips.length} 个滚动区滚到底后，末尾内容仍压在固定栏下面`, {items: barClips});

  // 9. Canvas: fits its container, backing store matches CSS size × DPR.
  if (opts.canvas) {
    const c = document.querySelector(opts.canvas);
    if (c && shown(c)) {
      const r = c.getBoundingClientRect(), p = c.parentElement.getBoundingClientRect();
      const dpr = devicePixelRatio || 1;
      const m = {css: r4(r), container: r4(p), backing: {w: c.width, h: c.height}, dpr, fill: Number(((r.width * r.height) / Math.max(1, p.width * p.height)).toFixed(2))};
      out.metrics.canvas = m;
      if (r.right > p.right + 1 || r.bottom > p.bottom + 1 || r.left < p.left - 1 || r.top < p.top - 1) issue('canvas-overflow', 'warn', '画布超出容器', m);
      if (r.right > vw + 1 || r.bottom > vh + 1) issue('canvas-offscreen', 'warn', '画布超出视口', m);
      if (c.width < r.width * dpr * 0.75 || c.height < r.height * dpr * 0.75) issue('canvas-blurry', 'info', `画布分辨率 ${c.width}×${c.height} 低于显示尺寸×DPR（${Math.round(r.width * dpr)}×${Math.round(r.height * dpr)}），会发虚`, m);
      if (m.fill < 0.55) issue('canvas-small', 'info', `画布只占容器 ${Math.round(m.fill * 100)}% 面积`, m);
    }
  }

  // 10. Icon-only buttons explained only by `title` (no tooltip on touch).
  if (opts.touch) {
    const titled = targets.filter((el) => el.title && !(el.innerText || '').replace(/[^\p{L}\p{N}]/gu, '').trim() && onScreen(el.getBoundingClientRect()));
    if (titled.length) issue('title-only', 'info', `${titled.length} 个图标按钮只有 title 提示（触屏看不到）`, {items: titled.slice(0, 10).map((el) => ({el: sig(el), title: el.title.slice(0, 30)}))});
  }
  return out;
}

// Hover-only affordances: :hover rules that reveal something with no focus / touch twin.
function hoverAudit() {
  const reveal = (st) => (st.opacity && Number(st.opacity) > 0.5) || st.visibility === 'visible' || (st.display && st.display !== 'none' && st.getPropertyValue('display')) || st.maxHeight;
  const rules = [];
  const all = [];
  const walk = (list, media) => {
    for (const r of list) {
      if (r.cssRules && !r.selectorText) walk(r.cssRules, (r.media && r.media.mediaText) || media);
      else if (r.selectorText) all.push({sel: r.selectorText, st: r.style, media, href: r.parentStyleSheet?.href});
    }
  };
  for (const s of document.styleSheets) { try { walk(s.cssRules, ''); } catch (_) { /* cross-origin */ } }
  const twins = new Set(all.filter((r) => /:focus|:active|\.is-open|\[open\]|\[aria-expanded/.test(r.sel) || /hover:\s*none|pointer:\s*coarse/.test(r.media)).map((r) => r.sel.replace(/:focus-visible|:focus-within|:focus|:active/g, ':hover')));
  for (const r of all) {
    if (!r.sel.includes(':hover') || /hover:\s*none/.test(r.media)) continue;
    // Only rules where :hover changes a descendant, i.e. reveals something else.
    const parts = r.sel.split(',').map((s) => s.trim()).filter((s) => /:hover\s*[ >~+]\s*\S/.test(s));
    if (!parts.length || !reveal(r.st)) continue;
    const covered = parts.every((p) => twins.has(p) || [...twins].some((t) => t.split(',').map((x) => x.trim()).includes(p)));
    if (!covered) rules.push({selector: parts.join(', ').slice(0, 160), file: (r.href || '').split('/').pop(), media: r.media});
  }
  return rules;
}

async function audit(page, ctx, opts = {}) {
  const res = await page.evaluate(pageAudit, {touch: ctx.touch, ...opts}).catch((e) => ({issues: [{check: 'audit', level: 'info', message: `审查脚本失败：${e.message.split('\n')[0]}`}], metrics: {}}));
  for (const i of res.issues) add(ctx, i.check, i.level, i.message, i.detail || {});
  const last = steps[steps.length - 1];
  if (last && last.shot === ctx.shot) last.metrics = res.metrics;
  return res;
}

async function layoutShift(page, ctx, label) {
  const ls = await page.evaluate(() => window.__uiReview || {cls: 0, shifts: []});
  const top = [...ls.shifts].sort((a, b) => b.value - a.value).slice(0, 5);
  if (ls.cls >= 0.1) add(ctx, 'layout-shift', ls.cls >= 0.25 ? 'warn' : 'info', `${label} 加载后累计布局偏移 CLS=${ls.cls.toFixed(3)}`, {top});
  return ls.cls;
}

// Desktop keyboard: Tab through the page, check the focused element is visible and styled.
async function focusAudit(page, ctx, presses = 30) {
  await page.evaluate(() => { document.activeElement?.blur?.(); window.__fv = []; });
  const seen = [];
  for (let i = 0; i < presses; i++) {
    await page.keyboard.press('Tab');
    const r = await page.evaluate(() => {
      const el = document.activeElement;
      if (!el || el === document.body) return null;
      const cs = getComputedStyle(el);
      const st = {o: `${cs.outlineStyle} ${cs.outlineWidth}`, bs: cs.boxShadow, bg: cs.backgroundColor, bc: cs.borderColor, c: cs.color, td: cs.textDecorationLine, tf: cs.transform};
      window.__fv.push([el, st]);
      const r = el.getBoundingClientRect();
      const vis = el.checkVisibility?.({checkOpacity: true, checkVisibilityCSS: true}) ?? true;
      const s = `${el.tagName.toLowerCase()}${el.id ? '#' + el.id : ''}${el.classList.length ? '.' + [...el.classList].slice(0, 2).join('.') : ''}`;
      return {el: s, text: (el.innerText || el.getAttribute('aria-label') || '').trim().slice(0, 20), offscreen: r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > innerWidth || !r.width, hidden: !vis};
    });
    if (r) seen.push(r);
  }
  const invisible = await page.evaluate(() => {
    document.activeElement?.blur?.();
    const bad = [];
    for (const [el, st] of window.__fv) {
      const cs = getComputedStyle(el);
      const now = {o: `${cs.outlineStyle} ${cs.outlineWidth}`, bs: cs.boxShadow, bg: cs.backgroundColor, bc: cs.borderColor, c: cs.color, td: cs.textDecorationLine, tf: cs.transform};
      const outlined = !st.o.startsWith('none') && !st.o.endsWith(' 0px');
      if (!outlined && JSON.stringify(now) === JSON.stringify(st)) bad.push(`${el.tagName.toLowerCase()}${el.id ? '#' + el.id : ''}${el.classList.length ? '.' + [...el.classList].slice(0, 2).join('.') : ''} ${(el.innerText || el.getAttribute('aria-label') || '').trim().slice(0, 16)}`);
    }
    return [...new Set(bad)];
  });
  const off = seen.filter((s) => s.offscreen || s.hidden);
  if (invisible.length) add(ctx, 'focus-invisible', 'warn', `${invisible.length} 个元素键盘聚焦时没有可见焦点样式`, {items: invisible.slice(0, 12)});
  if (off.length) add(ctx, 'focus-offscreen', 'warn', `Tab 焦点落到 ${off.length} 个不可见/屏幕外的元素上`, {items: off.slice(0, 10)});
  return {count: seen.length, sample: seen.slice(0, 12).map((s) => `${s.el} ${s.text}`)};
}

async function escCloses(page, ctx, selector, label) {
  if (ctx.touch) return;
  await page.keyboard.press('Escape');
  await page.waitForTimeout(T(400));
  const still = await page.evaluate((sel) => {
    const d = document.querySelector(sel);
    return Boolean(d && (d.open || (!d.hidden && d.checkVisibility?.({checkOpacity: true, checkVisibilityCSS: true}))));
  }, selector);
  if (still) add(ctx, 'esc-close', 'warn', `${label} 按 Esc 没有关闭`, {selector});
}

// ---------------------------------------------------------------- flows
async function openPlay(context, ctx, sid, extra = {}) {
  const page = await newPage(context, ctx);
  await page.addInitScript(([slot, panel]) => {
    localStorage.setItem('poketactics.play.arena.slot', slot);
    localStorage.setItem('poketactics.play.guide', 'done');
    if (panel) localStorage.setItem('poketactics.play.panel', panel);
  }, [sid, extra.panel || null]);
  await page.goto(`${BASE}/play?guide=0`, {timeout: T(45000)});
  await page.waitForSelector('#ally-board [data-loc="g0,0"]', {timeout: T(30000)});
  await page.evaluate(() => { if (window.PlayGuide?.step?.() >= 0) window.PlayGuide.finish(); });
  await page.waitForTimeout(T(1500));
  return page;
}

async function flowHub(context, ctx) {
  ctx.flow = 'hub';
  const page = await newPage(context, ctx);
  await page.goto(`${BASE}/`, {timeout: T(45000)});
  await page.waitForFunction(() => document.querySelector('#hub-app')?.children.length > 0, null, {timeout: T(20000)});
  await page.waitForTimeout(T(2500));
  await shot(page, ctx, 'top');
  await audit(page, ctx);
  await layoutShift(page, ctx, '营地首页');
  await shot(page, ctx, 'full', {full: true});
  if (!ctx.touch) {
    const f = await focusAudit(page, ctx, 25);
    add(ctx, 'focus-order', 'info', `Tab 顺序前 ${f.sample.length} 项`, {items: f.sample});
  }
  const hover = await page.evaluate(hoverAudit);
  if (hover.length && ctx.touch) add(ctx, 'hover-only', 'info', `${hover.length} 条 :hover 规则显示额外内容但没有触屏/焦点对应`, {rules: hover.slice(0, 15)});
  await page.close();
}

async function flowPlay(context, ctx) {
  ctx.flow = 'play';
  const game = await Game.create(7);
  const page = await openPlay(context, ctx, game.sid);
  // Augment overlay on the first round.
  const aug = await page.locator('#ix-augment').isVisible().catch(() => false);
  if (!aug) add(ctx, 'flow', 'fail', '首轮没有显示海克斯选择层', {});
  await shot(page, ctx, 'augment');
  await audit(page, ctx, {scope: '#ix-augment', dialogs: ['#ix-augment']});
  // Is the background (shop/dock/fight) blocked while the overlay is shown?
  await audit(page, ctx, {skipText: true, skipOverlap: true});
  await layoutShift(page, ctx, '游戏页（海克斯层）');
  await attempt(ctx, '海克斯层「先看看棋盘」', async () => {
    await tapOrClick(page, ctx, '[data-ix-augment-later]');
    await page.waitForTimeout(T(700));
    await shot(page, ctx, 'augment-later');
    await audit(page, ctx, {skipText: true});
    const reopen = page.locator('[data-ix-open-augment]:visible').first();
    if (await reopen.count()) { await (ctx.touch ? reopen.tap() : reopen.click()); await page.waitForTimeout(T(600)); }
    else add(ctx, 'flow', 'warn', '「先看看棋盘」之后找不到重新打开海克斯的入口', {});
  });
  await attempt(ctx, '选择海克斯', async () => {
    await page.locator('#ix-augment [data-augment]').first().waitFor({state: 'visible', timeout: T(6000)});
    const btn = page.locator('#ix-augment [data-augment]').first();
    await btn.scrollIntoViewIfNeeded();
    await (ctx.touch ? btn.tap() : btn.click());
    await page.waitForFunction(() => document.getElementById('ix-augment').hidden, null, {timeout: T(8000)});
  });
  await page.waitForTimeout(T(800));
  await shot(page, ctx, 'augment-claimed');
  await page.waitForTimeout(T(3500));
  await shot(page, ctx, 'prep');
  await audit(page, ctx);
  if (!ctx.touch) {
    const f = await focusAudit(page, ctx, 30);
    add(ctx, 'focus-order', 'info', `Tab 顺序前 ${f.sample.length} 项`, {items: f.sample});
  }

  // Shop: open (phone: dock), select a card, buy it.
  await attempt(ctx, '打开商店', async () => {
    const open = await page.locator('#panel-shop').isVisible().catch(() => false);
    if (!open) await tapOrClick(page, ctx, '#stage-dock [data-open-panel="shop"]');
    await page.locator('#shop [data-shop]').first().waitFor({state: 'visible', timeout: T(6000)});
    await page.waitForTimeout(T(500));
    await shot(page, ctx, 'shop');
    await audit(page, ctx, {dialogs: ['#stage-drawer']});
  });
  await attempt(ctx, '选中并招募商店卡', async () => {
    const card = await page.evaluate(() => [...document.querySelectorAll('#shop [data-shop]')].find((c) => !c.classList.contains('unaffordable'))?.dataset.shop);
    const benchBefore = (await game.refresh()).bench.filter(Boolean).length;
    await tapOrClick(page, ctx, `#shop [data-shop="${card}"]`);
    await page.waitForTimeout(T(600));
    await shot(page, ctx, 'shop-selected');
    await audit(page, ctx, {skipText: true});
    const quick = page.locator('.shop-quick-buy:visible').first();
    if (await quick.count()) await (ctx.touch ? quick.tap() : quick.click());
    else await page.locator(`#shop [data-shop="${card}"]`).dblclick();
    for (let k = 0; k < 25 && (await game.refresh()).bench.filter(Boolean).length <= benchBefore; k++) await page.waitForTimeout(T(200));
    if (game.state.bench.filter(Boolean).length <= benchBefore) add(ctx, 'flow', 'fail', '招募后备战席没有新增单位', {});
  });
  // Select the bench unit: detail panel / context bar.
  await attempt(ctx, '选中备战席单位看详情', async () => {
    await page.waitForTimeout(T(500));
    // The new bench tile animates in (and a toast may sit on top): retry once before giving up.
    try { await tapOrClick(page, ctx, '#bench [data-uid]', {timeout: 5000}); } catch (_) {
      await page.waitForTimeout(T(1500));
      await tapOrClick(page, ctx, '#bench [data-uid]', {force: true});
    }
    await page.waitForTimeout(T(700));
    await shot(page, ctx, 'unit-selected');
    await audit(page, ctx, {skipText: true});
    const detailShown = await page.locator('#unit-detail').isVisible().catch(() => false);
    if (!detailShown) {
      const details = page.locator('button:visible', {hasText: /^详情$/}).first();
      if (await details.count()) {
        try { await (ctx.touch ? details.tap({timeout: T(5000)}) : details.click({timeout: T(5000)})); await page.waitForTimeout(T(700)); } catch (_) {
          const by = await details.evaluate((b) => { const r = b.getBoundingClientRect(); const h = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return h ? `${h.tagName.toLowerCase()}${h.id ? '#' + h.id : ''}.${[...h.classList].slice(0, 2).join('.')} in ${h.closest('[id]')?.id || ''}` : ''; });
          add(ctx, 'covered-control', 'warn', `选中单位后「详情」按钮点不到（被 ${by} 挡住）`, {by});
        }
      }
    }
    if (await page.locator('#unit-detail').isVisible().catch(() => false)) {
      await shot(page, ctx, 'unit-detail');
      await audit(page, ctx, {scope: '#stage-drawer', dialogs: ['#stage-drawer']});
    } else add(ctx, 'flow', 'warn', '选中单位后没有找到详情面板入口', {});
  });
  // Panels: bag (items), boost (teaching machines), bonds, orders, journal.
  for (const [panel, sub] of [['bag', '#items-tab'], ['boost', '#techniques-tab'], ['bonds', null], ['orders', null], ['journal', null]]) {
    await attempt(ctx, `打开 ${panel} 面板`, async () => {
      const dock = page.locator(`#stage-dock [data-open-panel="${panel}"]`);
      if (!(await dock.isVisible().catch(() => false))) return;
      await page.evaluate(() => window.PlayOverlay?.closeTop?.('back'));
      await tapOrClick(page, ctx, `#stage-dock [data-open-panel="${panel}"]`);
      await page.waitForTimeout(T(700));
      if (sub && await page.locator(`${sub}:visible`).count()) { await tapOrClick(page, ctx, sub); await page.waitForTimeout(T(500)); }
      await shot(page, ctx, `panel-${panel}`);
      await audit(page, ctx, {scope: '#stage-drawer', dialogs: ['#stage-drawer']});
    });
  }
  // Scout an enemy unit.
  await attempt(ctx, '侦察敌方单位', async () => {
    await page.evaluate(() => { for (let k = 0; k < 5; k++) window.PlayOverlay?.closeTop?.('back'); });
    if (await page.locator('[data-close-panel]:visible').count()) await tapOrClick(page, ctx, '[data-close-panel]:visible');
    await page.waitForTimeout(T(500));
    const sel = '#enemy-board [data-enemy-loc]:has(img)';
    if (!(await page.locator(sel).count())) { add(ctx, 'flow', 'info', '敌方棋盘没有可侦察的单位', {}); return; }
    await page.locator(sel).first().scrollIntoViewIfNeeded();
    await tapOrClick(page, ctx, sel);
    await page.waitForSelector('#scout-dialog[open]', {timeout: T(8000)});
    await page.waitForTimeout(T(800));
    await shot(page, ctx, 'scout');
    await audit(page, ctx, {scope: '#scout-dialog', dialogs: ['#scout-dialog']});
    // Tapping one enemy should bring that unit's detail into view.
    const reveal = await page.evaluate(() => {
      const d = document.getElementById('scout-unit-detail');
      if (!d) return null;
      const r = d.getBoundingClientRect();
      return {top: Math.round(r.top), height: Math.round(r.height), vh: innerHeight, visible: Math.round(Math.max(0, Math.min(r.bottom, innerHeight) - Math.max(r.top, 0)))};
    });
    if (!reveal) add(ctx, 'scout-detail', 'warn', '点了敌方单位，侦察窗口里没有该单位的详情区', {});
    else if (reveal.visible < Math.min(160, reveal.height)) add(ctx, 'scout-detail', 'warn', `点了敌方单位后，单位详情只露出 ${reveal.visible}px（顶部在 y=${reveal.top}，视口高 ${reveal.vh}）`, reveal);
    await escCloses(page, ctx, '#scout-dialog', '侦察窗口');
  });
  const hover = await page.evaluate(hoverAudit);
  if (hover.length && ctx.touch) add(ctx, 'hover-only', 'info', `${hover.length} 条 :hover 规则显示额外内容但没有触屏/焦点对应`, {rules: hover.slice(0, 20)});
  await page.close();
}

let routeGame = null;
async function routeGameReady() {
  if (routeGame) return routeGame;
  const g = await Game.create(515);
  for (let round = 0; round < 12 && !g.pendingStarUp(); round++) {
    await g.settle();
    for (let k = 0; k < 6 && !g.pendingStarUp(); k++) {
      const shop = g.state.shop.map((p, i) => [p, i]).filter(([p]) => p && p.buyable);
      if (!shop.length) break;
      shop.sort(([a], [b]) => (b.owned_copies || 0) - (a.owned_copies || 0) || a.price - b.price);
      if (!(await g.cmd({cmd: 'buy', i: String(shop[0][1])})).ok) break;
    }
    if (g.pendingStarUp()) break;
    if (g.state.phase === 'prep') await g.cmd({cmd: 'end_prep', renderer: 'script'});
    if (g.state.phase === 'battle') await g.cmd({cmd: 'next', renderer: 'script'});
  }
  await g.settle();
  routeGame = g.pendingStarUp() ? g : false;
  return routeGame;
}

async function flowRoute(context, ctx) {
  ctx.flow = 'route';
  const g = await routeGameReady();
  if (!g) { add(ctx, 'flow', 'info', '12 轮内没有触发升星路线选择，跳过', {}); return; }
  const page = await openPlay(context, ctx, g.sid);
  const sheet = page.locator('#ix-sheet.kind-mod');
  try { await sheet.waitFor({state: 'visible', timeout: T(6000)}); } catch (_) {
    add(ctx, 'flow', 'warn', '有待选升星路线，但路线面板没有自动弹出', {});
    await shot(page, ctx, 'no-sheet');
    await page.close();
    return;
  }
  await page.waitForTimeout(T(500));
  await shot(page, ctx, 'sheet');
  await audit(page, ctx, {scope: '#ix-sheet', dialogs: ['#ix-sheet']});
  await escCloses(page, ctx, '#ix-sheet', '升星路线面板');
  await page.close();
}

async function flowBattle(context, ctx) {
  ctx.flow = 'battle';
  const g = await Game.create(11);
  await g.settle();
  await g.buyAndField(3);
  const r = await g.cmd({cmd: 'end_prep'});
  if (!r.ok && g.state.phase !== 'battle') { add(ctx, 'flow', 'fail', `end_prep 失败：${r.error || ''}`, {}); return; }
  const page = await openPlay(context, ctx, g.sid);
  await attempt(ctx, '打开战斗回放', async () => {
    const label = (await page.locator('#fight-button').innerText()).replace(/\s+/g, '');
    if (!/回放/.test(label)) add(ctx, 'flow', 'info', `战斗按钮文字为「${label}」`, {});
    await tapOrClick(page, ctx, '#fight-button');
    await page.waitForSelector('#battle-dialog[open]', {timeout: T(20000)});
    await page.waitForFunction(() => { const l = document.getElementById('battle-loading'); return !l || l.hidden || getComputedStyle(l).display === 'none'; }, null, {timeout: T(40000)}).catch(() => add(ctx, 'flow', 'warn', '回放加载 40s 内没有完成', {}));
    await page.waitForTimeout(T(2500));
    await shot(page, ctx, 'replay');
    await audit(page, ctx, {scope: '#battle-dialog', dialogs: ['#battle-dialog'], canvas: '#battle-canvas'});
    // The log / report panel.
    const toggle = page.locator('#battle-report-toggle:visible');
    if (await toggle.count()) { await tapOrClick(page, ctx, '#battle-report-toggle'); await page.waitForTimeout(T(600)); }
    const events = page.locator('#battle-events-panel');
    if (await events.isVisible().catch(() => false)) await events.scrollIntoViewIfNeeded().catch(() => {});
    await shot(page, ctx, 'report');
    await audit(page, ctx, {scope: '#battle-dialog', dialogs: ['#battle-dialog'], skipText: true});
    if (await page.locator('#battle-statistics-tab:visible').count()) {
      await tapOrClick(page, ctx, '#battle-statistics-tab');
      await page.waitForTimeout(T(600));
      await shot(page, ctx, 'statistics');
      await audit(page, ctx, {scope: '#battle-dialog', dialogs: ['#battle-dialog']});
    }
    // Skip to the verdict.
    await page.locator('#battle-canvas').scrollIntoViewIfNeeded().catch(() => {});
    if (await page.locator('#battle-skip:visible').count()) {
      await tapOrClick(page, ctx, '#battle-skip');
      await page.waitForTimeout(T(1500));
      await shot(page, ctx, 'verdict');
      await audit(page, ctx, {scope: '#battle-dialog', dialogs: ['#battle-dialog'], skipText: true});
    } else add(ctx, 'flow', 'warn', '回放里找不到「跳过」按钮', {});
    if (!ctx.touch) {
      const f = await focusAudit(page, ctx, 20);
      add(ctx, 'focus-order', 'info', `回放窗口 Tab 顺序前 ${f.sample.length} 项`, {items: f.sample});
    }
    await escCloses(page, ctx, '#battle-dialog', '战斗回放窗口');
  });
  await page.close();
}

async function flowDex(context, ctx) {
  ctx.flow = 'dex';
  const page = await newPage(context, ctx);
  await page.goto(`${BASE}/pokedex`, {timeout: T(45000)});
  await page.waitForSelector('.fd-card', {timeout: T(30000)});
  await page.waitForTimeout(T(2000));
  await shot(page, ctx, 'grid');
  await audit(page, ctx);
  await layoutShift(page, ctx, '图鉴');
  await attempt(ctx, '展开卡片折叠区', async () => {
    const card = page.locator('.fd-card').first();
    const n = await card.locator('details > summary').count();
    for (let i = 0; i < n; i++) {
      const s = card.locator('details > summary').nth(i);
      if (await s.isVisible()) { await (ctx.touch ? s.tap() : s.click()); await page.waitForTimeout(T(150)); }
    }
    await shot(page, ctx, 'card-open', {element: '.fd-card'});
    await audit(page, ctx, {scope: '.fd-card'});
  });
  await attempt(ctx, '加入比较 3 张', async () => {
    for (let i = 0; i < 3; i++) {
      const b = page.locator('[data-fd-add][aria-pressed="false"]:not([disabled])').first();
      await b.scrollIntoViewIfNeeded();
      await (ctx.touch ? b.tap() : b.click());
      await page.waitForTimeout(T(300));
    }
    await page.locator('#fd-compare').scrollIntoViewIfNeeded();
    await page.waitForTimeout(T(400));
    await shot(page, ctx, 'compare');
    const m = await page.evaluate(() => {
      const box = document.querySelector('#fd-compare .fd-table-scroll'), t = box?.querySelector('table');
      if (!box) return null;
      const r = box.getBoundingClientRect();
      return {client: box.clientWidth, scroll: box.scrollWidth, table: t?.scrollWidth, top: Math.round(r.top), height: Math.round(r.height), vh: innerHeight};
    });
    if (m && m.scroll > m.client + 2) add(ctx, 'compare-scroll', 'info', `比较表需要横向滚动（内容 ${m.scroll}px / 可见 ${m.client}px）`, m);
    await audit(page, ctx, {scope: '#fd-compare'});
  });
  await attempt(ctx, '词条筛选跳转后网格顶部是否被吸顶栏遮住', async () => {
    await page.evaluate(() => window.scrollTo(0, 0));
    const chip = page.locator('.fd-card [data-fd-keyword]').first();
    await (ctx.touch ? chip.tap() : chip.click());
    await page.waitForTimeout(T(1200));
    await shot(page, ctx, 'keyword-filter');
    const m = await page.evaluate(() => {
      const grid = document.querySelector('#fd-grid').getBoundingClientRect();
      const bars = [...document.querySelectorAll('body *')].filter((e) => { const cs = getComputedStyle(e); return (cs.position === 'sticky' || cs.position === 'fixed') && e.getBoundingClientRect().top <= 1 && e.getBoundingClientRect().height > 0 && e.getBoundingClientRect().height < innerHeight / 2; });
      const bottom = Math.max(0, ...bars.map((b) => b.getBoundingClientRect().bottom));
      return {gridTop: Math.round(grid.top), barBottom: Math.round(bottom), bars: bars.slice(0, 3).map((b) => b.className || b.tagName)};
    });
    if (m.barBottom > m.gridTop + 4) add(ctx, 'sticky-cover', 'warn', `筛选后滚到网格，顶部 ${m.barBottom - m.gridTop}px 被吸顶栏盖住`, m);
  });
  await attempt(ctx, '术语表折叠区', async () => {
    await page.locator('[data-fd-clear]').first().click({timeout: T(3000)}).catch(() => {});
    const sums = page.locator('.fd-glossary > details > summary');
    const n = await sums.count();
    for (let i = 0; i < n; i++) { const s = sums.nth(i); await s.scrollIntoViewIfNeeded(); await (ctx.touch ? s.tap() : s.click()); await page.waitForTimeout(T(150)); }
    await page.locator('.fd-glossary').first().scrollIntoViewIfNeeded();
    await page.waitForTimeout(T(300));
    await shot(page, ctx, 'glossary');
    await audit(page, ctx, {scope: '.fd-glossary', skipText: !ctx.touch});
    const engine = page.locator('.fd-engine-card').first();
    if (await engine.count()) { await engine.scrollIntoViewIfNeeded(); await shot(page, ctx, 'glossary-engines'); }
  });
  await attempt(ctx, '搜索 / 排序 / 费用筛选', async () => {
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.locator('#fd-search').fill('喷火龙');
    await page.waitForTimeout(T(500));
    await page.locator('#fd-sort').selectOption('effective_hp').catch(() => {});
    await page.waitForTimeout(T(400));
    await page.locator('#fd-search').fill('');
    const cost = page.locator('[data-fd-cost="3"]').first();
    if (await cost.count()) { await (ctx.touch ? cost.tap() : cost.click()); await page.waitForTimeout(T(400)); }
    await page.evaluate(() => window.scrollTo(0, 0));
    await shot(page, ctx, 'toolbar');
    await audit(page, ctx, {skipOverlap: true});
  });
  if (!ctx.touch) {
    await page.evaluate(() => window.scrollTo(0, 0));
    const f = await focusAudit(page, ctx, 30);
    add(ctx, 'focus-order', 'info', `Tab 顺序前 ${f.sample.length} 项`, {items: f.sample});
  }
  for (const tab of ['items', 'augments', 'builds', 'traits', 'bonds', 'techniques']) {
    await attempt(ctx, `图鉴分页 ${tab}`, async () => {
      await page.goto(`${BASE}/pokedex?tab=${tab}`, {timeout: T(45000)});
      await page.waitForSelector('#library-results article', {timeout: T(20000)});
      await page.waitForTimeout(T(800));
      await shot(page, ctx, `tab-${tab}`);
      await audit(page, ctx);
    });
  }
  await page.close();
}

// ---------------------------------------------------------------- report
function writeIndex() {
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const byShot = new Map();
  for (const f of findings) if (f.shot) byShot.set(f.shot, [...(byShot.get(f.shot) || []), f]);
  const loose = findings.filter((f) => !f.shot || !steps.some((s) => s.shot === f.shot));
  const rows = steps.map((s) => {
    const fs = (byShot.get(s.shot) || []).filter((f) => f.level !== 'info' || !['focus-order'].includes(f.check));
    return `<section><h3>${esc(s.viewport)} · ${esc(s.flow)} · ${esc(s.step)}</h3><a href="${esc(s.shot)}"><img loading="lazy" src="${esc(s.shot)}"></a><ul>${fs.map((f) => `<li class="${f.level}"><b>${esc(f.check)}</b> ${esc(f.message)}<details><summary>详情</summary><pre>${esc(JSON.stringify(f.detail, null, 1))}</pre></details></li>`).join('')}</ul></section>`;
  }).join('\n');
  const html = `<!doctype html><meta charset="utf-8"><title>UI review ${TODAY}</title><style>
body{font:14px system-ui,sans-serif;margin:16px;background:#f4f4f2}section{display:inline-block;vertical-align:top;width:420px;margin:8px;background:#fff;padding:8px;border-radius:8px}
img{max-width:100%;max-height:520px;border:1px solid #ccc}li.fail{color:#b00}li.warn{color:#a60}li.info{color:#555}pre{white-space:pre-wrap;font-size:11px;max-height:240px;overflow:auto}</style>
<h1>UI review ${TODAY} · ${esc(BASE)}</h1><p>${findings.filter((f) => f.level === 'fail').length} fail · ${findings.filter((f) => f.level === 'warn').length} warn · ${findings.filter((f) => f.level === 'info').length} info · 详见 findings.json</p>
${loose.length ? `<section style="width:auto"><h3>未关联截图的记录</h3><ul>${loose.map((f) => `<li class="${f.level}">${esc(f.viewport)} · ${esc(f.flow)} · <b>${esc(f.check)}</b> ${esc(f.message)}</li>`).join('')}</ul></section>` : ''}
${rows}`;
  fs.writeFileSync(path.join(OUT, 'index.html'), html);
}

(async () => {
  fs.mkdirSync(OUT, {recursive: true});
  const started = Date.now();
  const browser = await chromium.launch({executablePath: chromiumPath()});
  const flows = {hub: flowHub, play: flowPlay, route: flowRoute, battle: flowBattle, dex: flowDex};
  try {
    for (const vp of RUN_VIEWPORTS) {
      const spec = VIEWPORTS[vp];
      if (!spec) { console.error(`unknown viewport ${vp}`); continue; }
      shotIndex = 0;
      const context = await browser.newContext({viewport: spec.viewport, isMobile: spec.touch, hasTouch: spec.touch, deviceScaleFactor: spec.dpr || 1, locale: 'zh-CN'});
      await context.route(/fonts\.(googleapis|gstatic)\.com/, (r) => r.abort());
      await context.addInitScript(initScript);
      context.setDefaultTimeout(T(15000));
      for (const name of RUN_FLOWS) {
        const ctx = {vp, touch: spec.touch, flow: name, step: 'start', shot: null};
        const t0 = Date.now();
        try { await flows[name](context, ctx); } catch (e) { add(ctx, 'flow', 'fail', `流程 ${name} 中断：${e.message.split('\n')[0]}`); }
        console.log(`${vp} ${name} ${((Date.now() - t0) / 1000).toFixed(1)}s`);
      }
      await context.close();
    }
  } finally {
    await browser.close();
  }
  const summary = {};
  for (const f of findings) {
    const k = `${f.level}:${f.check}`;
    summary[k] = (summary[k] || 0) + 1;
  }
  fs.writeFileSync(path.join(OUT, 'findings.json'), JSON.stringify({base: BASE, date: TODAY, seconds: Math.round((Date.now() - started) / 1000), viewports: RUN_VIEWPORTS, flows: RUN_FLOWS, summary, steps, findings}, null, 1));
  writeIndex();
  console.log(JSON.stringify({out: OUT, steps: steps.length, findings: findings.length, summary}, null, 1));
})().catch((e) => { console.error(e); process.exit(1); });
