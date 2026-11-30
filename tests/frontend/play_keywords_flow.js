/* arena_v3 keyword UI (docs/78) on a phone viewport with touch: play rounds through
 * the API until a unit reaches 2★, then in the page check keyword chips on shop cards
 * and tiles, the 流派 panel and reaction codex, pick a star-up keyword by tapping it,
 * and play a v3 battle with no page errors.
 * usage: node play_keywords_flow.js <base-url>   (needs the `playwright` package) */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

const base = process.argv[2];

async function launch() {
  try { return await chromium.launch(); } catch (error) {
    const root = path.join(process.env.HOME || '', '.cache/ms-playwright');
    const dir = fs.existsSync(root) && fs.readdirSync(root).filter((d) => /^chromium-\d+$/.test(d)).sort().pop();
    const bin = dir && ['chrome-linux64/chrome', 'chrome-linux/chrome'].map((p) => path.join(root, dir, p)).find((p) => fs.existsSync(p));
    if (!bin) throw error;
    return chromium.launch({executablePath: bin});
  }
}

let sid = null;
let state = null;
async function api(q) {
  const params = {...q};
  if (sid) params.sid = sid;
  if (state?.save?.sequence != null) params.expected_sequence = String(state.save.sequence);
  const r = await (await fetch(`${base}/api/demo/action?${new URLSearchParams(params)}`)).json();
  if (r.state) state = r.state;
  if (r.sid) sid = r.sid;
  return r;
}

const pieces = () => [...state.board.flat().filter(Boolean).map((p, i) => p), ...state.bench.filter(Boolean)];
const pendingLoc = () => {
  for (let r = 0; r < state.board.length; r++)
    for (let c = 0; c < state.board[r].length; c++)
      if (state.board[r][c]?.mod_options?.length) return `g${r},${c}`;
  const b = state.bench.findIndex((p) => p?.mod_options?.length);
  return b >= 0 ? `b${b}` : null;
};

async function settleChoices() {
  for (const p of state.augments?.pending || []) await api({cmd: 'claim_augment', id: p.id, choice: p.options[0].id});
  const draft = state.depth?.draft;
  if (draft && draft.status === 'pending' && draft.your_turn) {
    const option = (draft.options || []).find((o) => o.taken_by == null);
    if (option) await api({cmd: 'draft', index: String(option.index)});
  }
}

async function playRoundsUntilStarUp(limit = 12) {
  for (let round = 0; round < limit && !pendingLoc(); round++) {
    await settleChoices();
    // Buy the cheapest cards that already have a copy (merges), then anything affordable.
    for (let k = 0; k < 6; k++) {
      const shop = state.shop.map((p, i) => [p, i]).filter(([p]) => p && p.buyable);
      if (!shop.length) break;
      shop.sort(([a], [b]) => (b.owned_copies || 0) - (a.owned_copies || 0) || a.price - b.price);
      const r = await api({cmd: 'buy', i: String(shop[0][1])});
      if (!r.ok) break;
      if (pendingLoc()) return;
    }
    if (state.phase === 'prep') await api({cmd: 'end_prep', renderer: 'script'});
    if (state.phase === 'battle') await api({cmd: 'next', renderer: 'script'});
  }
}

(async () => {
  const r = await api({cmd: 'new', mode: 'arena', seed: '515'});
  assert.ok(r.ok !== false, 'new game');
  assert.equal(state.arena?.version, 'arena_v4', 'new arena runs are arena_v4');
  assert.equal(state.keywords?.axes?.length, 6, 'six keyword axes in the state');
  assert.equal(state.keywords?.reactions?.length, 10, 'ten reactions in the state');
  assert.ok(state.shop.filter(Boolean).every((p) => (p.keywords || []).length >= 2), 'shop cards carry main/sub keywords');
  assert.ok(state.shop.filter(Boolean).every((p) => p.trait?.signature && p.build_card?.signature),
    'shop cards carry their signature (as the trait) and build card');
  assert.ok(state.shop.filter(Boolean).every((p) => p.stats.atk === p.stats.sp_atk), 'four-axis panels');
  await playRoundsUntilStarUp();
  // Field what the population allows so the 流派 panel has real counts.
  for (let col = 0; col < 6; col++) {
    if (!state.bench.some(Boolean)) break;
    const r = await api({cmd: 'bench_to_board', bench: String(state.bench.findIndex(Boolean)), col: String(col), row: '1'});
    if (!r.ok) break;
  }
  assert.ok(state.keywords.axes.some((a) => a.count > 0), 'fielded units count toward axes');
  const loc = pendingLoc();
  assert.ok(loc, 'a unit reached 2★ with keyword picks pending');

  const browser = await launch();
  const errors = [];
  try {
    // A first visit (no saved slot) starts the new game from the page itself: it must be arena_v3.
    {
      const fresh = await browser.newContext({viewport: {width: 390, height: 844}, hasTouch: true, isMobile: true});
      const page = await fresh.newPage();
      await page.addInitScript(() => localStorage.setItem('poketactics.play.guide', 'done'));
      await page.goto(`${base}/play`);
      await page.waitForSelector('#ally-board [data-loc="g0,0"]');
      await page.waitForFunction(() => localStorage.getItem('poketactics.play.arena.slot'), null, {timeout: 8000});
      const version = await page.evaluate(() => fetch(`/api/demo/action?cmd=state&sid=${localStorage.getItem('poketactics.play.arena.slot')}`)
        .then((r) => r.json()).then((r) => r.state.arena.version));
      assert.equal(version, 'arena_v4', 'the page starts new runs on arena_v4');
      assert.equal(await page.locator('input[name="new-edition"]:checked').getAttribute('value'), 'v4', 'new-game dialog defaults to v4');
      await fresh.close();
    }
    const context = await browser.newContext({viewport: {width: 390, height: 844}, hasTouch: true, isMobile: true, deviceScaleFactor: 2});
    const page = await context.newPage();
    page.on('pageerror', (error) => errors.push(String(error)));
    await page.addInitScript((slot) => {
      localStorage.setItem('poketactics.play.arena.slot', slot);
      localStorage.setItem('poketactics.play.panel', 'closed');
      localStorage.setItem('poketactics.play.guide', 'done');
    }, sid);
    await page.goto(`${base}/play`);
    await page.waitForSelector('#ally-board [data-loc="g0,0"]');
    await page.evaluate(() => { if (window.PlayGuide?.step() >= 0) window.PlayGuide.finish(); });
    await page.waitForTimeout(500);
    assert.equal(await page.evaluate(() => document.body.classList.contains('keyword-edition')), true);
    assert.equal(await page.locator('#kw-axes .kw-axis').count(), 6, '流派 panel lists six axes');
    assert.ok(await page.locator('#kw-axes .kw-reaction').count() >= 1, 'reaction codex rendered');
    assert.ok(await page.locator('#shop .kw-chips').count() >= 1, 'shop cards show keyword chips');
    assert.ok(await page.locator('.kw-dots').count() >= 1, 'tiles show keyword dots');

    const stateNow = () => page.evaluate(() => fetch(`/api/demo/action?cmd=state&sid=${localStorage.getItem('poketactics.play.arena.slot')}`).then((r) => r.json()).then((r) => r.state));
    const count = (s) => [...s.board.flat(), ...s.bench].filter(Boolean).reduce((n, p) => n + (p.skill_mods || []).length, 0);
    // The star-up moment sheet opens by itself on phones (docs/62): three keyword cards.
    const cards = page.locator('#ix-sheet.kind-mod .ix-kw-card');
    await cards.first().waitFor({timeout: 6000});
    assert.equal(await cards.count(), 2, 'two star-up routes in the moment sheet');
    const shots = process.env.KW_FLOW_SHOTS;
    if (shots) await page.screenshot({path: `${shots}/sheet.png`});
    assert.match(await page.locator('#ix-sheet').innerText(), /选择升星路线/);
    assert.match(await page.locator('#ix-sheet .ix-kw-slot').first().innerText(), /本色路线|接入路线/);
    assert.match(await page.locator('#ix-sheet .ix-route-next').first().innerText(), /3★ 自动获得/);
    const before = await stateNow();
    await cards.nth(1).tap();
    for (let k = 0; k < 30 && count(await stateNow()) === count(before); k++) await page.waitForTimeout(200);
    const after = await stateNow();
    assert.equal(count(after), count(before) + 1, 'the tapped keyword was recorded');
    // The unit detail shows its keywords, including the new pick.
    await page.locator(`[data-loc="${loc}"]`).first().tap();
    await page.waitForSelector('#unit-detail .kw-unit .kw-pick', {state: 'attached', timeout: 6000}).catch((e) => { console.error('PAGEERRORS', JSON.stringify(errors)); throw e; });
    assert.equal(await page.locator('#unit-detail .kw-unit .kw-sigcard').count(), 0, 'v4: the signature lives in the trait panel');
    assert.ok(await page.locator('#unit-detail .kw-build .kw-partner').count() >= 1, 'build card lists partners');
    // 追星 from the unit detail, then the 构筑指引 panel shows it.
    const details = page.locator('button', {hasText: /^详情$/}).first();
    if (await details.isVisible().catch(() => false)) await details.tap();
    await page.locator('[data-kw-chase]:visible').first().waitFor({timeout: 6000});
    if (shots) await page.screenshot({path: `${shots}/detail-sheet.png`});
    await page.locator('[data-kw-chase]:visible').first().tap();
    for (let k = 0; k < 30 && !(await stateNow()).build_plans.chase.length; k++) await page.waitForTimeout(200);
    const chased = (await stateNow()).build_plans;
    assert.equal(chased.chase.length, 1, 'tapping 追星 chases the family');
    assert.equal(chased.plans.length, 3, 'three build plans suggested');
    assert.ok(chased.plans.every((pl) => pl.slots.every((sl) => sl.candidates.length >= 2)), 'every slot offers substitutes');
    assert.ok(await page.locator('#kw-plans .kw-plan').count() === 3, '构筑指引 lists three plans');
    if (shots) {
      await page.waitForTimeout(400);
      await page.screenshot({path: `${shots}/detail.png`});
      const bonds = page.locator('button', {hasText: '羁绊'}).last();
      if (await bonds.count()) {
        await bonds.tap();
        await page.waitForTimeout(600);
        await page.locator('#kw-axes').scrollIntoViewIfNeeded().catch(() => {});
        await page.screenshot({path: `${shots}/bonds.png`});
        await page.locator('#kw-plans').scrollIntoViewIfNeeded().catch(() => {});
        await page.screenshot({path: `${shots}/plans.png`});
        await page.locator('#kw-axes .kw-reactions').first().scrollIntoViewIfNeeded().catch(() => {});
        await page.screenshot({path: `${shots}/reactions.png`});
      }
    }

    // A v3 battle plays in the page renderer: start it from the 开始战斗 button.
    state = after;
    await settleChoices();
    await page.reload();
    await page.waitForSelector('#ally-board [data-loc="g0,0"]');
    await page.evaluate(() => { if (window.PlayGuide?.step() >= 0) window.PlayGuide.finish(); });
    await page.waitForTimeout(500);
    const start = page.locator('button', {hasText: '开始战斗'}).first();
    await start.waitFor({timeout: 6000});
    await start.tap();
    await page.waitForSelector('#battle-dialog[open]', {timeout: 20000});
    await page.waitForTimeout(6000);
    const playing = await page.evaluate(() => document.querySelector('#battle-dialog')?.innerText.includes('历史画面未包含'));
    assert.equal(playing, false, 'live playback, not a restored summary');
    if (shots) await page.screenshot({path: `${shots}/battle.png`});
    assert.deepEqual(errors, [], 'no page errors');
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify({ok: true, round: state.round, sid}));
})().catch((error) => { console.error(error); process.exit(1); });
