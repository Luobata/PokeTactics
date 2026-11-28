/* 设计资料库 (/design, docs/75) in Chromium: every page renders the server's data
 * (counts match /api/design/*), filters and detail sheets work, the phone layout keeps
 * the docs/74 rules (no sideways scroll, ≥44px controls, ≥11px text) and the shell App's
 * back hook closes the sheet first.
 * usage: node design_catalog_flow.js <base-url> [screenshot-dir]   (needs `playwright`)
 * Screenshots use ?art=off so no sprite art leaves the machine. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright');

const base = process.argv[2];
const shots = process.argv[3] || '';

async function launch() {
  try { return await chromium.launch(); } catch (error) {
    const root = path.join(process.env.HOME || '', '.cache/ms-playwright');
    const dir = fs.existsSync(root) && fs.readdirSync(root).filter((d) => /^chromium-\d+$/.test(d)).sort().pop();
    const bin = dir && ['chrome-linux64/chrome', 'chrome-linux/chrome'].map((p) => path.join(root, dir, p)).find((p) => fs.existsSync(p));
    if (!bin) throw error;
    return chromium.launch({executablePath: bin});
  }
}
const api = async (name) => (await (await fetch(`${base}/api/design/${name}`)).json());

async function open(context, url) {
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', (error) => errors.push(String(error)));
  page.on('console', (msg) => { if (msg.type() === 'error' && !/Failed to load resource/.test(msg.text())) errors.push(msg.text()); });
  await page.goto(base + url, {waitUntil: 'domcontentloaded'});
  await page.waitForSelector('#ds-view[data-ready="1"]', {timeout: 20000});
  return {page, errors};
}
async function noSidewaysScroll(page, label) {
  const m = await page.evaluate(() => ({sw: document.documentElement.scrollWidth, w: window.innerWidth}));
  assert.ok(m.sw <= m.w + 1, `${label}: page scrolls sideways (${m.sw} > ${m.w})`);
}
async function shot(page, name) {
  if (!shots) return;
  fs.mkdirSync(shots, {recursive: true});
  await page.waitForTimeout(400);  // let the sheet's slide-in finish
  await page.screenshot({path: path.join(shots, name), fullPage: false});
}

async function main() {
  const data = {};
  for (const name of ['overview', 'dex', 'items', 'climate', 'playstyles', 'render', 'interaction', 'gaps']) {
    data[name] = await api(name);
    assert.equal(data[name].ok, true, name);
  }
  const browser = await launch();
  const results = [];
  try {
    for (const vp of [{name: 'desktop', viewport: {width: 1280, height: 800}, touch: false},
                      {name: 'phone', viewport: {width: 390, height: 844}, touch: true},
                      {name: 'small', viewport: {width: 360, height: 740}, touch: true}]) {
      const context = await browser.newContext({viewport: vp.viewport, hasTouch: vp.touch, isMobile: vp.touch, deviceScaleFactor: vp.touch ? 2 : 1});
      const art = '?art=off';

      // ---------------------------------------------------------- overview
      const {page, errors} = await open(context, '/design' + art);
      const cards = await page.$$eval('.ds-page-card', (els) => els.length);
      assert.equal(cards, data.overview.pages.length + 1, 'overview lists every page + the gap list');
      const nav = await page.$$eval('.portal-links a', (els) => els.map((a) => a.getAttribute('href')));
      assert.ok(nav.includes('/design') && nav.includes('/play'), 'site navigation has the design library next to the game');
      await noSidewaysScroll(page, `${vp.name} overview`);
      await shot(page, `${vp.name}-overview.png`);

      // --------------------------------------------------------------- dex
      await page.click('a.ds-tab[href^="/design/dex"]');
      await page.waitForSelector('#ds-view[data-page="dex"][data-ready="1"]');
      assert.equal(await page.$$eval('#dex-grid [data-open]', (els) => els.length), data.dex.families.length, 'dex shows every family');
      const fire = data.dex.filters.types.find((t) => t.id === 'FIRE');
      await page.selectOption('#dex-type', 'FIRE');
      const fireCount = data.dex.families.filter((f) => f.type_keys.includes('FIRE')).length;
      assert.equal(await page.$$eval('#dex-grid [data-open]', (els) => els.length), fireCount, 'type filter');
      assert.ok((await page.$$eval('#dex-grid [data-open]', (els) => els.map((e) => e.textContent))).every((t) => t.includes(fire.name)));
      assert.match(page.url(), /type=FIRE/, 'filters live in the URL');
      await page.selectOption('#dex-type', '');
      await page.click('[data-cost="5"]');
      assert.equal(await page.$$eval('#dex-grid [data-open]', (els) => els.length), data.dex.families.filter((f) => f.cost === 5).length, 'cost filter');
      await page.click('[data-cost=""]');
      await shot(page, `${vp.name}-dex.png`);
      // a three-stage family: 1★/2★/3★ columns with stat deltas and skill mods
      const fam = data.dex.families.find((f) => !f.rare && f.branches[0].path.length === 3);
      await page.click(`#dex-grid [data-open="${fam.id}"]`);
      await page.waitForSelector('#ds-sheet:not([hidden]) .ds-table');
      const head = await page.$$eval('#ds-sheet .ds-table thead th', (els) => els.map((e) => e.textContent));
      assert.equal(head.length, 4, 'star table has three star columns');
      for (const s of fam.branches[0].stages) assert.ok(head.some((h) => h.includes(`${s.step}★ ${s.name}`)), `column ${s.step}★`);
      const body = await page.textContent('#ds-sheet-body');
      assert.ok(body.includes(String(fam.branches[0].stages[2].stats.max_hp)), '3★ HP from the API');
      assert.ok(fam.branches[0].stages[1].mods.every((m) => body.includes(m.name)), '2★ skill mods');
      assert.match(page.url(), new RegExp(`id=${fam.id}`));
      await shot(page, `${vp.name}-dex-detail.png`);
      if (vp.touch) {
        // shell App back key: sheet first, then nothing else changes
        assert.equal(await page.evaluate(() => window.PokeTacticsShell.onBack()), true);
        await page.waitForSelector('#ds-sheet[hidden]', {state: 'attached'});
        assert.doesNotMatch(page.url(), /id=/, 'back closed the sheet');
        assert.ok(page.url().includes('/design/dex'), 'still on the dex after closing the sheet');
        // ≥44px controls and the 11px floor (docs/74 §2)
        const small = await page.$$eval('.ds-toolbar select, .ds-toolbar input, .ds-seg button, .ds-tab, .ds-close, .ds-play, .ds-art-toggle',
          (els) => els.filter((e) => e.offsetParent && e.getBoundingClientRect().height < 43.5).map((e) => e.outerHTML.slice(0, 80)));
        assert.deepEqual(small, [], 'controls under 44px');
        const tiny = await page.evaluate(() => [...document.querySelectorAll('#ds-app *')].filter((e) => e.childNodes.length && [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()) && e.offsetParent && parseFloat(getComputedStyle(e).fontSize) < 11).map((e) => e.tagName + ':' + e.textContent.slice(0, 20)));
        assert.deepEqual(tiny, [], 'text under 11px');
      } else {
        await page.keyboard.press('Escape');
        await page.waitForSelector('#ds-sheet[hidden]', {state: 'attached'});
      }
      await noSidewaysScroll(page, `${vp.name} dex`);
      // Eevee-style branches: switching branch keeps the sheet open
      const branchy = data.dex.families.find((f) => f.branches.length > 1);
      if (branchy) {
        await page.click(`#dex-grid [data-open="${branchy.id}"]`);
        await page.waitForSelector('#ds-sheet:not([hidden]) [data-branch]');
        const second = branchy.branches[1];
        await page.click(`[data-branch="${branchy.id}:${second.id}"]`);
        await page.waitForFunction((name) => document.querySelector('#ds-sheet-body').textContent.includes(name), second.stages.at(-1).name);
        await page.keyboard.press('Escape');
        await page.waitForSelector('#ds-sheet[hidden]', {state: 'attached'});
      }

      // ------------------------------------------------------------- items
      await page.click('a.ds-tab[href^="/design/items"]');
      await page.waitForSelector('#ds-view[data-page="items"][data-ready="1"]');
      assert.equal(await page.$$eval('#item-grid [data-open]', (els) => els.length), data.items.items.length, 'every finished item');
      const comp = data.items.components[0].key;
      await page.click(`[data-comp="${comp}"]`);
      assert.equal(await page.$$eval('#item-grid [data-open]', (els) => els.length), data.items.items.filter((r) => r.recipe.includes(comp)).length, 'component filter');
      const cells = await page.$$eval('.ds-matrix button', (els) => els.length);
      const pairs = data.items.items.reduce((n, r) => n + (r.recipe[0] === r.recipe[1] ? 1 : 2), 0);
      assert.equal(cells, pairs, 'recipe matrix has one cell per ordered pair');
      assert.equal(await page.$$eval('#tm-grid [data-tm]', (els) => els.length), data.items.techniques.length, 'every technique machine');
      await page.fill('#tm-who', data.items.techniques[0].learners[0].name);
      assert.ok(await page.$$eval('#tm-grid [data-tm]', (els) => els.length) >= 1);
      await shot(page, `${vp.name}-items.png`);
      const awakenable = data.items.items.find((r) => r.awaken);
      await page.click(`#ds-view .ds-matrix [data-open="${awakenable.key}"]`);
      await page.waitForSelector('#ds-sheet:not([hidden]) .ds-formula');
      assert.ok((await page.textContent('#ds-sheet-body')).includes(awakenable.awaken.clause), 'awakening clause');
      await shot(page, `${vp.name}-items-detail.png`);
      await page.keyboard.press('Escape');
      await page.waitForSelector('#ds-sheet[hidden]', {state: 'attached'});
      await noSidewaysScroll(page, `${vp.name} items`);

      // ----------------------------------------------------------- climate
      await page.click('a.ds-tab[href^="/design/climate"]');
      await page.waitForSelector('#ds-view[data-page="climate"][data-ready="1"]');
      const weathers = data.climate.climates.filter((c) => c.id !== 'calm');
      assert.equal(await page.$$eval('#ds-view [data-open]', (els) => els.length), weathers.length, 'every weather');
      assert.equal(await page.$$eval('.ds-board', (els) => els.length), data.climate.terrains.length - 1, 'every stage terrain');
      await shot(page, `${vp.name}-climate.png`);
      await page.click(`#ds-view [data-open="${weathers[0].id}"]`);
      await page.waitForSelector('#ds-sheet:not([hidden])');
      assert.ok((await page.textContent('#ds-sheet-body')).includes(weathers[0].beneficiaries[0]), 'beneficiaries listed');
      await page.keyboard.press('Escape');
      await page.waitForSelector('#ds-sheet[hidden]', {state: 'attached'});
      await noSidewaysScroll(page, `${vp.name} climate`);

      // -------------------------------------------------------- playstyles
      await page.click('a.ds-tab[href^="/design/playstyles"]');
      await page.waitForSelector('#ds-view[data-page="playstyles"][data-ready="1"]');
      assert.equal(await page.$$eval('#arch-grid [data-open]', (els) => els.length), data.playstyles.archetypes.length, 'every bond archetype');
      assert.equal(await page.$$eval('#build-grid > .ds-card', (els) => els.length), data.playstyles.designed.length, 'every designed build');
      await page.click('[data-valid="broken"]');
      assert.equal(await page.$$eval('#build-grid > .ds-card', (els) => els.length), data.playstyles.designed.filter((b) => b.status === 'broken').length);
      assert.ok(await page.$$eval('#pair-body tr', (els) => els.length) > 0, 'deep breakpoint pairs');
      await shot(page, `${vp.name}-playstyles.png`);
      await page.click(`#arch-grid [data-open="${data.playstyles.archetypes[0].id}"]`);
      await page.waitForSelector('#ds-sheet:not([hidden])');
      await shot(page, `${vp.name}-playstyles-detail.png`);
      await page.keyboard.press('Escape');
      await page.waitForSelector('#ds-sheet[hidden]', {state: 'attached'});
      await noSidewaysScroll(page, `${vp.name} playstyles`);

      // ------------------------------------------- render / interaction / gaps
      for (const id of ['render', 'interaction', 'gaps']) {
        await page.click(`a.ds-tab[href^="/design/${id}"]`);
        await page.waitForSelector(`#ds-view[data-page="${id}"][data-ready="1"]`);
        await noSidewaysScroll(page, `${vp.name} ${id}`);
        await shot(page, `${vp.name}-${id}.png`);
      }
      assert.equal(await page.$$eval('#ds-view tbody tr', (els) => els.length), data.gaps.gaps.length, 'gap list rows');
      // browser back walks the library history
      await page.goBack();
      await page.waitForSelector('#ds-view[data-page="interaction"][data-ready="1"]');
      assert.deepEqual(errors, [], `${vp.name}: page errors`);
      results.push(vp.name);
      await context.close();
    }
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify({ok: true, viewports: results}));
}

main().catch((error) => { console.error(error); process.exit(1); });
