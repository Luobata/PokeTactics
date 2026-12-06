/* Positioning range cues, unmet condition warnings, live drag preview, and expanded threat summary
 * across desktop (1440x900), tablet (820x1180), and phone (390x844).
 * usage: node tests/frontend/play_positioning_preview.js <base-url> [sid] [screenshot-dir] */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

const base = (process.argv[2] || 'http://127.0.0.1:8901').replace(/\/$/, '');
const presetSid = process.argv[3] && process.argv[3] !== '-' ? process.argv[3] : null;
const shotDir = process.argv[4] ? path.resolve(process.argv[4]) : null;
const VIEWPORTS = [
  {name: 'desktop-1440', viewport: {width: 1440, height: 900}, touch: false, dpr: 1},
  {name: 'tablet-820', viewport: {width: 820, height: 1180}, touch: true, dpr: 2},
  {name: 'phone-390', viewport: {width: 390, height: 844}, touch: true, dpr: 3},
];

async function launch() {
  try { return await chromium.launch(); } catch (error) {
    const root = path.join(process.env.HOME || '', '.cache/ms-playwright');
    const dir = fs.existsSync(root) && fs.readdirSync(root).filter((d) => /^chromium-\d+$/.test(d)).sort().pop();
    const bin = dir && ['chrome-linux64/chrome', 'chrome-linux/chrome'].map((p) => path.join(root, dir, p)).find((p) => fs.existsSync(p));
    if (!bin) throw error;
    return chromium.launch({executablePath: bin});
  }
}

async function api(params) {
  const res = await fetch(`${base}/api/demo/action?${new URLSearchParams(params)}`);
  return res.json();
}

async function createRichPrepGame(seed = 515) {
  let r = await api({cmd: 'new', mode: 'arena', seed: String(seed)});
  assert.ok(r.ok && r.sid, 'new arena game');
  const sid = r.sid;
  let s = r.state;
  const step = async (q) => {
    const res = await api({...q, sid, expected_sequence: String(s.save?.sequence ?? '')});
    if (res.state) s = res.state;
    return res;
  };
  for (const p of s.augments?.pending || []) {
    await step({cmd: 'claim_augment', id: p.id, choice: p.options[0].id});
  }
  // Buy units until we have at least 3 on bench, then place two in same column and one isolated.
  let buys = 0;
  for (let roundRefresh = 0; roundRefresh < 4 && buys < 3; roundRefresh++) {
    for (let i = 0; i < (s.shop || []).length && buys < 3; i++) {
      const card = s.shop[i];
      if (card && card.buyable) {
        const res = await step({cmd: 'buy', i: String(i)});
        if (res.ok) buys++;
      }
    }
    if (buys < 3 && (s.you?.gold || 0) >= 2) await step({cmd: 'refresh'});
  }
  // Field up to 3 units: put first at g0,2 (front), second at g1,2 (behind same col), third isolated at g2,0 if pop allows.
  const slots = ['g0,2', 'g1,2', 'g2,0'];
  for (const target of slots) {
    const bIdx = (s.bench || []).findIndex(Boolean);
    if (bIdx < 0) break;
    const res = await step({cmd: 'move', from: `b${bIdx}`, to: target});
    if (!res.ok) break;
  }
  // Enable protect_core order and mark front unit as core so protect_core cue is active if no adjacent tank.
  const coreTile = (s.board || []).flat().find(Boolean);
  if (coreTile) {
    await step({cmd: 'core', loc: 'g0,2'});
    await step({cmd: 'order', order: 'protect_core'});
  }
  return {sid, state: s};
}

async function runViewport(browser, vp, sid) {
  const context = await browser.newContext({
    viewport: vp.viewport,
    hasTouch: vp.touch,
    isMobile: vp.name.startsWith('phone'),
    deviceScaleFactor: vp.dpr,
  });
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push(msg.text()); });

  await page.addInitScript(([k, v]) => localStorage.setItem(k, v), ['poketactics.play.arena.slot', sid]);
  await page.goto(`${base}/play?guide=0`, {waitUntil: 'networkidle'});
  await page.waitForSelector('#ally-board [data-loc="g0,2"][data-owned]');

  // Verify clicking an isolated unit (or g0,2) shows #pos-cue-bar & cues.
  const targetLoc = await page.evaluate(() => (
    document.querySelector('#ally-board [data-loc="g2,0"][data-owned]') ? 'g2,0' : 'g0,2'
  ));
  await page.locator(`#ally-board [data-loc="${targetLoc}"]`).click();
  await page.waitForTimeout(140);

  // Verify live drag preview updates DOM classes without server round-trip.
  const dragCheck = await page.evaluate((loc) => {
    const dest = loc === 'g2,0' ? 'g1,1' : 'g2,0';
    window.PlayLayout?.setDragPreview?.(loc, dest);
    return new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => {
      const bar = document.getElementById('pos-cue-bar');
      const allyCues = document.querySelectorAll('#ally-board .cue-ally, #ally-board .cue-aura').length;
      const enemyCues = document.querySelectorAll('#enemy-board .cue-taunt, #enemy-board .cue-splash, #enemy-board .in-range').length;
      const unmetSource = document.querySelectorAll('#ally-board .cue-source-unmet').length;
      const barText = bar ? bar.textContent.trim() : '';
      const barHidden = bar ? bar.hidden : true;
      window.PlayLayout?.setDragPreview?.(null, null);
      resolve({allyCues, enemyCues, unmetSource, barText, barHidden});
    })));
  }, targetLoc);
  assert.ok(!dragCheck.barHidden && dragCheck.barText.length > 0, `${vp.name}: drag preview shows #pos-cue-bar (${JSON.stringify(dragCheck)})`);
  assert.ok(dragCheck.allyCues > 0 || dragCheck.enemyCues > 0, `${vp.name}: drag preview highlights board range cells (${JSON.stringify(dragCheck)})`);

  // Verify horizontal overflow is zero with cue bar visible (unit is already selected; test another unit too).
  const isAlreadySelected = await page.locator(`#ally-board [data-loc="${targetLoc}"]`).evaluate((el) => el.classList.contains('selected'));
  if (!isAlreadySelected) await page.locator(`#ally-board [data-loc="${targetLoc}"]`).click();
  await page.waitForTimeout(140);
  const geom = await page.evaluate(() => {
    const bar = document.getElementById('pos-cue-bar');
    const barRect = bar && !bar.hidden ? bar.getBoundingClientRect() : null;
    const fight = document.getElementById('fight-button');
    const fb = fight.getBoundingClientRect();
    const topEl = document.elementFromPoint(fb.left + fb.width / 2, fb.top + fb.height / 2);
    return {
      overflowX: document.documentElement.scrollWidth - window.innerWidth,
      barVisible: Boolean(barRect && barRect.width > 0 && barRect.height > 0),
      barText: bar ? bar.textContent.trim() : '',
      barClipsRight: barRect ? barRect.right > window.innerWidth + 1 : false,
      fightClickable: Boolean(topEl && (topEl === fight || fight.contains(topEl))),
    };
  });
  assert.ok(geom.overflowX <= 1, `${vp.name}: no horizontal overflow (got ${geom.overflowX})`);
  assert.ok(geom.barVisible, `${vp.name}: #pos-cue-bar visible when unit selected`);
  assert.ok(!geom.barClipsRight, `${vp.name}: #pos-cue-bar does not clip viewport right edge`);
  assert.ok(geom.fightClickable, `${vp.name}: fight button remains clickable`);

  // Open scout/threat panel to verify expanded threat summary renders cleanly (and capture screenshot).
  await page.click('#stage-dock [data-open-panel="scout"]');
  await page.waitForSelector('#threat-summary:not([hidden])');
  await page.waitForTimeout(160);

  if (!vp.name.startsWith('phone')) {
    // Re-select unit if needed so screenshot displays both range cues & threat panel simultaneously.
    const isSel = await page.locator(`#ally-board [data-loc="${targetLoc}"]`).evaluate((el) => el.classList.contains('selected'));
    if (!isSel) await page.locator(`#ally-board [data-loc="${targetLoc}"]`).click();
    await page.waitForTimeout(120);
  }
  const threatCheck = await page.evaluate(() => {
    const box = document.getElementById('threat-summary');
    return {
      hidden: box?.hidden,
      text: box?.textContent || '',
      hasUnmet: Boolean(box?.querySelector('.threat-unmet-list')),
      hasSplash: Boolean(box?.querySelector('.threat-splash-list')),
      hasKb: Boolean(box?.querySelector('.threat-kb-list')),
      overflowX: document.documentElement.scrollWidth - window.innerWidth,
    };
  });
  assert.ok(!threatCheck.hidden, `${vp.name}: #threat-summary visible`);
  assert.ok(threatCheck.overflowX <= 1, `${vp.name}: no overflow with threat summary open`);
  if (presetSid) {
    assert.ok(threatCheck.hasUnmet, `${vp.name}: threat summary renders unmet condition list`);
    assert.ok(threatCheck.hasSplash, `${vp.name}: threat summary renders enemy splash risk list`);
    assert.ok(threatCheck.hasKb, `${vp.name}: threat summary renders knockback stun risk list`);
  }
  assert.deepEqual(errors, [], `${vp.name}: zero console/page errors`);

  if (shotDir) {
    fs.mkdirSync(shotDir, {recursive: true});
    if (vp.name.startsWith('tablet')) {
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.waitForTimeout(80);
    }
    await page.screenshot({path: path.join(shotDir, `${vp.name}-positioning.png`), fullPage: false});
  }
  await context.close();
}

(async () => {
  const sid = presetSid || (await createRichPrepGame(515)).sid;
  const browser = await launch();
  try {
    for (const vp of VIEWPORTS) {
      await runViewport(browser, vp, sid);
      console.log(`PASS ${vp.name}`);
    }
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
