/* Tactical dex on arena_v3 (docs/82): keyword chips, signature, star-up pools, build card,
 * glossary sections, keyword filter and the other catalog tabs, with no page errors.
 * usage: node dex_v3_flow.js <base-url>   (needs the `playwright` package) */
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

(async () => {
  const browser = await launch();
  const errors = [];
  try {
    for (const [viewport, mobile] of [[{width: 1440, height: 900}, false], [{width: 390, height: 844}, true]]) {
      const context = await browser.newContext({viewport, isMobile: mobile, hasTouch: mobile});
      // The pages must not depend on external font hosts being reachable.
      await context.route(/fonts\.(googleapis|gstatic)\.com/, (route) => route.abort());
      const page = await context.newPage();
      page.on('pageerror', (e) => errors.push(`${viewport.width}: ${e.message}`));
      await page.goto(`${base}/pokedex`);
      await page.waitForSelector('.fd-card');
      assert.equal(await page.locator('.fd-card').count(), 68, 'all families listed');
      // arena_v4 (docs/83): the trait panel is the signature mechanic.
      assert.equal(await page.locator('.fd-card .fd-traits .fd-trait').count(), 68, 'every card shows its signature as the trait');
      assert.match(await page.locator('.fd-card .fd-traits .fd-section-label').first().innerText(), /专属机制/);
      assert.equal(await page.locator('.fd-card .fd-sig').count(), 0, 'no duplicate signature block');
      // docs/83 §2.3: four axes plus two reference values, and a note on reading them.
      assert.equal(await page.locator('.fd-card').first().locator('.fd-stats > div').count(), 6);
      assert.match(await page.locator('.fd-card .fd-stats').first().innerText(), /普攻秒伤[\s\S]*有效生命/);
      assert.match(await page.locator('.fd-card .fd-panel-note').first().innerText(), /防御不随星级成长[\s\S]*防御 70/);
      await page.locator('#fd-sort').selectOption('effective_hp');
      const ehp = await page.locator('.fd-card .fd-stats > div:nth-child(6) dd').evaluateAll(n => n.map(x => Number(x.textContent)));
      assert.deepEqual(ehp, [...ehp].sort((a, b) => b - a), 'sorted by effective HP');
      await page.locator('#fd-sort').selectOption('cost');
      assert.equal(await page.locator('.fd-glossary > details').count(), 5, 'rules, keywords, reactions, engines, plans');
      // docs/84: build engines — three engine cards, and provide / need tags on the cards.
      assert.equal(await page.locator('.fd-engine-card').count(), 3);
      assert.ok(await page.locator('.fd-card .fd-engine-make').count() >= 8, 'makers are tagged (伊布 shows one branch at a time)');
      assert.ok(await page.locator('.fd-card .fd-engine-need').count() >= 30, 'users are tagged');
      assert.equal(await page.locator('.fd-axis').count(), 6);
      assert.equal(await page.locator('.fd-reaction').count(), 10);
      assert.equal(await page.locator('.fd-plan:not(.fd-engine-card)').count(), 12);
      await page.locator('#fd-search').fill('喷火龙');
      assert.equal(await page.locator('.fd-card h2').first().innerText(), '小火龙', 'own-name search first (stage 1 form)');
      await page.locator('#fd-search').fill('');
      await page.locator('.fd-card [data-fd-keyword="frost"]').first().click();
      const count = await page.locator('#fd-count').innerText();
      assert.match(count, /寒霜/);
      const cards = await page.locator('.fd-card').count();
      assert.ok(cards >= 3 && cards < 68, 'keyword filter narrows the list');
      await page.locator('[data-fd-open]').click();
      assert.ok(await page.locator('.fd-route').count() >= 2, 'star-up routes listed');
      assert.equal(await page.locator('.fd-kwsec[open]').count(), cards * 2, 'open-all expands star-up and build sections');
      await context.close();
    }
    const page = await browser.newPage({viewport: {width: 1440, height: 900}});
    await page.route(/fonts\.(googleapis|gstatic)\.com/, (route) => route.abort());
    page.on('pageerror', (e) => errors.push(`tab: ${e.message}`));
    for (const [tab, expected] of [['items', 44], ['augments', 26], ['builds', 12], ['traits', 0], ['bonds', 0], ['techniques', 18]]) {
      await page.goto(`${base}/pokedex?tab=${tab}`);
      await page.waitForSelector('#library-results article', {timeout: 15000});
      const n = await page.locator('#library-results article').count();
      if (expected) assert.equal(n, expected, `${tab} entries`);
      else assert.ok(n > 0, `${tab} entries`);
    }
    await page.goto(`${base}/pokedex?tab=items&q=回旋镖`);
    await page.waitForSelector('#library-results article');
    assert.ok(await page.locator('.resource-keywords span').count() >= 1, 'items show keyword tags');
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
  console.log('ok');
})().catch((error) => { console.error(error); process.exit(1); });
