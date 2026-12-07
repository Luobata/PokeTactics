/* Headless Playwright E2E for /studio (Desktop 1440x900 + Mobile 390x844).
 * Covers P0 + P1 + Phase 1-4:
 * - P1-2: Persistent master-detail unit list (cost->dex, J/K & arrows, persisted review status, weighted search "水", inBuild)
 * - P1-3: Pokemon-centered Workbench default tab + Workshop 2nd tab (shared state/scroll), <= 8 clicks workflow, state bug fixes,
 *         single-canvas default -> auto A/B on edit, Mobile 390 4-tab layout (<= 3 screens, >= 44px touch targets, 0px overflow, swipe)
 * - P1-4: Real-time 6 resonance axes & 25 bonds counter bar
 * - P1-5: All 43 obtainable items (18 mech + 25 normal, incl. 节拍器/metronome) selectable, v2 exported & active in playtest
 * - P1-6: Blissey not island in wall_slam_6, no natural-condition noise, full-6 missing-link replacement modal (never 7 units)
 * - P0 + Phase 1-4: 0 native <select>, unit-level slots, bot:final default, 0-trigger card, double-legendary block, feasibility,
 *                   3-stage planner, strength sim + replay modal, Workshop FX picker + postMessage + proposals.
 *
 * Usage: NODE_PATH=<pw>/node_modules node tests/frontend/build_studio_e2e.js <baseUrl> [screenshotDir] */
"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

function findChromium() {
  const root = path.join(process.env.HOME || "", ".cache/ms-playwright");
  if (!fs.existsSync(root)) return undefined;
  const dirs = fs
    .readdirSync(root)
    .filter((d) => /^chromium-\d+$/.test(d))
    .sort((a, b) => Number(a.split("-")[1]) - Number(b.split("-")[1]));
  for (let i = dirs.length - 1; i >= 0; i--) {
    for (const rel of ["chrome-linux64/chrome", "chrome-linux/chrome"]) {
      const candidate = path.join(root, dirs[i], rel);
      if (fs.existsSync(candidate)) return candidate;
    }
  }
  return undefined;
}

async function canvasHasNonUniformPixels(page, selector) {
  return page.evaluate((sel) => {
    const c = document.querySelector(sel);
    if (!c || !c.width || !c.height) return false;
    const ctx = c.getContext("2d");
    const data = ctx.getImageData(0, 0, Math.min(c.width, 240), Math.min(c.height, 160)).data;
    let firstR = data[0], firstG = data[1], firstB = data[2];
    let diff = 0;
    for (let i = 0; i < data.length; i += 16) {
      if (Math.abs(data[i] - firstR) + Math.abs(data[i + 1] - firstG) + Math.abs(data[i + 2] - firstB) > 25) {
        diff++;
      }
    }
    return diff > 30;
  }, selector);
}

async function selectFromPickerField(page, hostSelector, itemValue) {
  await page.locator(`${hostSelector} .gk-picker-trigger`).click();
  await page.waitForSelector('[data-gk-picker-dialog="true"]', { timeout: 5000 });
  await page.locator(`[data-gk-picker-dialog="true"] [data-pk-value="${itemValue}"]`).first().click();
  await page.waitForFunction(() => !document.querySelector('[data-gk-picker-dialog="true"]'), { timeout: 5000 });
}

async function run() {
  const baseUrl = process.argv[2];
  const shotDir = process.argv[3] || "";
  if (!baseUrl) {
    console.error("Usage: build_studio_e2e.js <baseUrl> [screenshotDir]");
    process.exit(2);
  }
  if (shotDir) fs.mkdirSync(shotDir, { recursive: true });

  const executablePath = findChromium();
  const browser = await chromium.launch({
    headless: true,
    args: ["--no-proxy-server"],
    ...(executablePath ? { executablePath } : {}),
  });

  const errors = [];
  let allowExpected400 = false;
  try {
    // ====================================================================== 1. Desktop 1440x900
    const ctxDesktop = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await ctxDesktop.newPage();
    page.on("pageerror", (e) => errors.push("desktop pageerror: " + e.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") {
        if (allowExpected400 && msg.text().includes("status of 400")) return;
        errors.push("desktop console.error: " + msg.text());
      }
    });

    await page.goto(baseUrl + "/studio?sig=68", { waitUntil: "networkidle", timeout: 25000 });

    // Wait for P1 Workbench: 73-unit sequence list, unit study hero, 6-unit roster, resonance bar, synergy graph
    await page.waitForFunction(() => {
      const listItems = document.querySelectorAll("#st-unit-list-host [data-pl-value]");
      const hero = document.querySelector("#st-study-hero .st-sh-name");
      const slots = document.querySelectorAll("#st-roster-slots .st-roster-slot.filled");
      const resPills = document.querySelectorAll("#st-resonance-bar .st-res-pill");
      const edges = document.querySelectorAll("#st-graph-svg-wrap .st-graph-edge");
      return listItems.length === 73 && Boolean(hero) && slots.length === 6 && resPills.length === 6 && edges.length > 0;
    }, { timeout: 20000 });

    // Hard check: ZERO native <select> elements anywhere on /studio!
    const nativeSelectCount = await page.evaluate(() => document.querySelectorAll("select").length);
    if (nativeSelectCount !== 0) {
      throw new Error(`Expected 0 native <select> elements on /studio, found ${nativeSelectCount}`);
    }

    // 1.0 Verify default landing tab is 构筑台 (workbench), 机制工坊 is 2nd tab
    const landingInfo = await page.evaluate(() => ({
      activeTab: document.body.dataset.activeTab,
      wbHidden: document.getElementById("st-workbench-view").hidden,
      wsHidden: document.getElementById("st-workshop-view").hidden,
      draftSlots: document.querySelectorAll("#st-roster-slots .st-slot-tag.draft").length,
      compareMode: document.getElementById("st-replay-pair").dataset.compareMode,
      islandsHidden: document.getElementById("st-graph-islands").hidden,
      diagText: document.getElementById("st-diag-grid").textContent || "",
      heroText: document.getElementById("st-study-hero").textContent || "",
      overviewText: document.getElementById("st-study-overview").textContent || "",
    }));
    if (landingInfo.activeTab !== "workbench" || landingInfo.wbHidden || !landingInfo.wsHidden) {
      throw new Error("Expected 构筑台 to be default active tab: " + JSON.stringify(landingInfo));
    }
    if (landingInfo.draftSlots !== 0) {
      throw new Error(`Expected 0 false 草稿 badges on unmodified build, found ${landingInfo.draftSlots}`);
    }
    if (landingInfo.compareMode !== "single") {
      throw new Error(`Expected unmodified Target Range to default to single canvas, got ${landingInfo.compareMode}`);
    }
    if (!landingInfo.islandsHidden || !landingInfo.diagText.includes("无孤岛") || !landingInfo.diagText.includes("无缺环")) {
      throw new Error("P1-6 failed: Blissey/wall_slam_6 should have 0 islands and 0 missingLinks: " + landingInfo.diagText);
    }
    if (!landingInfo.overviewText.includes("本命技能") || !landingInfo.overviewText.includes("升星路线") || !landingInfo.overviewText.includes("arena_v4")) {
      throw new Error("P1-1/P1-3 study overview missing expected sections");
    }

    if (shotDir) {
      await page.screenshot({ path: path.join(shotDir, "p1-desktop-workbench-1440.png"), fullPage: false });
    }

    // 1.1 P1-2 Persistent sequence list: J/K keyboard nav, persisted status badge, weighted search "水"
    const heroBeforeJ = await page.locator("#st-study-hero .st-sh-name").textContent();
    await page.keyboard.press("j");
    await page.waitForFunction(
      (prev) => document.querySelector("#st-study-hero .st-sh-name")?.textContent !== prev,
      heroBeforeJ,
      { timeout: 5000 },
    );
    await page.keyboard.press("k");
    await page.waitForFunction(
      (orig) => document.querySelector("#st-study-hero .st-sh-name")?.textContent === orig,
      heroBeforeJ,
      { timeout: 5000 },
    );

    // Cycle review status on focused unit and confirm localStorage persistence
    await page.locator("[data-study-status-cycle]").click();
    await page.waitForFunction(
      () => document.querySelector("[data-study-status-cycle]")?.textContent.includes("已配"),
      { timeout: 5000 },
    );
    const persistedMap = await page.evaluate(() => JSON.parse(localStorage.getItem("poketactics_studio_review_status_v1") || "{}"));
    if (persistedMap["unit:68"] !== "configured") {
      throw new Error("Review status did not persist to localStorage: " + JSON.stringify(persistedMap));
    }

    // Weighted search "水" must exclude unrelated non-water units (隆隆岩 / 赫拉克罗斯)
    await page.fill("#st-unit-list-host [data-pl-search]", "水");
    await page.waitForTimeout(120);
    const waterSearchInfo = await page.evaluate(() => {
      const labels = [...document.querySelectorAll("#st-unit-list-host [data-pl-value] .gk-pl-row-label")].map((el) => el.textContent.trim());
      return {
        count: labels.length,
        hasBlastoise: labels.includes("水箭龟"),
        hasGolem: labels.includes("隆隆岩"),
        hasHeracross: labels.includes("赫拉克罗斯"),
      };
    });
    if (!waterSearchInfo.hasBlastoise || waterSearchInfo.hasGolem || waterSearchInfo.hasHeracross || waterSearchInfo.count > 25) {
      throw new Error("Weighted search '水' returned noisy results: " + JSON.stringify(waterSearchInfo));
    }
    await page.fill("#st-unit-list-host [data-pl-search]", "");
    await page.waitForFunction(() => document.querySelectorAll("#st-unit-list-host [data-pl-value]").length === 73, { timeout: 5000 });

    // 1.2 P1-3 Click-efficiency benchmark: from fresh page load -> select unit -> add 2 recommended partners -> equip 1 TM & 1 item (<= 8 clicks!)
    const freshPage = await ctxDesktop.newPage();
    freshPage.on("pageerror", (e) => errors.push("fresh pageerror: " + e.message));
    await freshPage.goto(baseUrl + "/studio", { waitUntil: "networkidle", timeout: 25000 });
    await freshPage.waitForFunction(() => document.querySelectorAll("#st-unit-list-host [data-pl-value]").length === 73, { timeout: 15000 });

    let clicks = 0;
    // Click 1: select Charizard (`unit:6`) in sequence list
    await freshPage.locator('#st-unit-list-host [data-pl-pick="unit:6"]').click();
    clicks++;
    await freshPage.waitForFunction(() => document.querySelector("#st-study-hero .st-sh-name")?.textContent === "喷火龙", { timeout: 5000 });
    // Click 2: switch to 搭配 sub-tab
    await freshPage.locator('[data-study-tab="synergy"]').click();
    clicks++;
    // Click 3: start new build with Charizard (clears stale preset name!)
    await freshPage.locator('#st-study-synergy [data-study-new-build="6"]').click();
    clicks++;
    await freshPage.waitForFunction(() => document.querySelectorAll("#st-roster-slots .st-roster-slot.filled").length === 1, { timeout: 5000 });
    // Click 4 & 5: add 2 recommended partners
    await freshPage.locator('#st-study-synergy [data-add-partner]:not([disabled])').first().click();
    clicks++;
    await freshPage.waitForFunction(() => document.querySelectorAll("#st-roster-slots .st-roster-slot.filled").length === 2, { timeout: 5000 });
    await freshPage.locator('#st-study-synergy [data-add-partner]:not([disabled])').first().click();
    clicks++;
    await freshPage.waitForFunction(() => document.querySelectorAll("#st-roster-slots .st-roster-slot.filled").length === 3, { timeout: 5000 });
    // Click 6: equip 1 learnable TM onto Charizard
    await freshPage.locator('#st-study-synergy [data-equip-focus-tech]').first().click();
    clicks++;
    // Click 7: equip 1 recommended item onto Charizard
    await freshPage.locator('#st-study-synergy [data-equip-focus-item]').first().click();
    clicks++;

    if (clicks > 8) {
      throw new Error(`Expected <= 8 clicks for core build flow, took ${clicks}`);
    }
    const flowCheck = await freshPage.evaluate(() => ({
      slots: document.querySelectorAll("#st-roster-slots .st-roster-slot.filled").length,
      presetTrigger: document.querySelector("#st-build-preset-picker .gk-picker-trigger")?.textContent || "",
      techBtn: document.querySelector('#st-roster-slots [data-unit-tech="unit:6"]')?.textContent || "",
      itemBtn: document.querySelector('#st-roster-slots [data-unit-item="unit:6"]')?.textContent || "",
      resActive: document.getElementById("st-groups-summary")?.textContent || "",
    }));
    if (
      flowCheck.slots !== 3 ||
      flowCheck.presetTrigger.includes("钉墙推阵") ||
      flowCheck.techBtn.includes("+ 技能机") ||
      flowCheck.itemBtn.includes("+ 道具")
    ) {
      throw new Error("Core <=8-click build flow check failed: " + JSON.stringify(flowCheck));
    }
    if (shotDir) {
      await freshPage.screenshot({ path: path.join(shotDir, "p1-desktop-synergy-1440.png"), fullPage: false });
    }

    // 1.3 P1-5 Verify all 43 obtainable items (18 mech + 25 normal, incl. 节拍器/metronome) selectable, v2 exported, and active in playtest
    await freshPage.locator('#st-roster-slots [data-unit-item="unit:6"]').click();
    await freshPage.waitForSelector('[data-gk-picker-dialog="true"] .gk-pk-item', { timeout: 5000 });
    const itemPickerCheck = await freshPage.evaluate(() => {
      const dlg = document.querySelector('[data-gk-picker-dialog="true"]');
      const tabsText = [...dlg.querySelectorAll("[data-pk-group]")].map((b) => b.textContent.trim()).join(" | ");
      const countAll = dlg.querySelectorAll(".gk-pk-item:not([data-pk-value='__clear__'])").length;
      return { tabsText, countAll, hasMetronome: Boolean(dlg.querySelector('[data-pk-value="metronome"]')) };
    });
    if (itemPickerCheck.countAll !== 43 || !itemPickerCheck.hasMetronome || !itemPickerCheck.tabsText.includes("普通道具")) {
      throw new Error("P1-5 43-item picker check failed: " + JSON.stringify(itemPickerCheck));
    }
    await freshPage.fill('[data-gk-picker-dialog="true"] [data-pk-search]', "节拍器");
    await freshPage.locator('[data-gk-picker-dialog="true"] [data-pk-value="metronome"]').click();
    await freshPage.waitForFunction(() => !document.querySelector('[data-gk-picker-dialog="true"]'), { timeout: 5000 });

    // Export v2 and verify metronome is bound to unit:6
    await freshPage.click("#st-build-export");
    await freshPage.waitForSelector('[data-gk-sheet="true"] .st-code', { timeout: 5000 });
    const metPack = JSON.parse(await freshPage.locator('[data-gk-sheet="true"] .st-code').textContent());
    const metChar = metPack.pieces.find((p) => p.ref === "unit:6");
    if (metPack.schema_version !== 2 || metChar?.item !== "metronome") {
      throw new Error("Exported v2 pack missing metronome on Charizard: " + JSON.stringify(metChar));
    }
    await freshPage.click('[data-gk-sheet="true"] [data-gk-close]');
    await freshPage.waitForFunction(() => !document.querySelector('[data-gk-sheet="true"]'), { timeout: 5000 });

    // Run single playtest and verify 节拍器 appears in actual_loadout audit
    await freshPage.locator('[data-verify-seg="arena"]').click();
    await freshPage.click("#st-run");
    await freshPage.waitForFunction(() => {
      const box = document.getElementById("st-arena-loadout");
      return box && !box.hidden && box.textContent.includes("节拍器");
    }, { timeout: 25000 });
    await freshPage.close();

    // 1.4 P1-6 Full-6 missing-link one-click completion opens replacement modal (never balloons to 7 units)
    await selectFromPickerField(page, "#st-build-preset-picker", "missing_wall_demo");
    await page.waitForFunction(() => !document.getElementById("st-missing-fixers").hidden, { timeout: 10000 });
    // Fill remaining 3 slots (missing_wall_demo starts with 3 units) with non-wall/non-control units -> 6 units total with missing 被挡住|受控
    await page.click("#st-pool-open-btn");
    await page.waitForSelector('[data-gk-picker-dialog="true"] [data-pk-search]', { timeout: 5000 });
    for (const [q, ref] of [["幸福蛋", "unit:242"], ["大尾立", "unit:162"], ["猫头夜鹰", "unit:164"]]) {
      await page.fill('[data-gk-picker-dialog="true"] [data-pk-search]', q);
      await page.waitForSelector(`[data-gk-picker-dialog="true"] [data-pk-value="${ref}"]`, { timeout: 5000 });
      await page.locator(`[data-gk-picker-dialog="true"] [data-pk-value="${ref}"]`).first().click();
      await page.waitForTimeout(80);
    }
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => !document.querySelector('[data-gk-picker-dialog="true"]'), undefined, { timeout: 5000 });
    await page.waitForFunction(
      () =>
        document.querySelectorAll("#st-roster-slots .st-roster-slot.filled").length === 6 &&
        !document.getElementById("st-missing-fixers").hidden &&
        document.querySelectorAll("#st-missing-fixers [data-add-candidate]").length > 0,
      undefined,
      { timeout: 10000 },
    );
    await page.locator("#st-missing-fixers [data-add-candidate]").first().click();
    await page.waitForSelector('[data-gk-sheet="true"] [data-swap-out]', { timeout: 5000 });
    await page.locator('[data-gk-sheet="true"] [data-swap-out="unit:164"]').click();
    await page.waitForFunction(() => !document.querySelector('[data-gk-sheet="true"]'), { timeout: 5000 });
    const afterSwapCount = await page.locator("#st-roster-slots .st-roster-slot.filled").count();
    if (afterSwapCount !== 6) {
      throw new Error(`Expected roster to stay at 6 after full-team swap, got ${afterSwapCount}`);
    }

    // 1.5 P0-2 / P0-3 / P0-4 checks on Workbench (rain_shock_6 + Ludicolo slots + bot:final default + 4-seg verify)
    await selectFromPickerField(page, "#st-build-preset-picker", "rain_shock_6");
    await page.waitForSelector('#st-roster-slots [data-unit-tech="unit:272"]', { timeout: 10000 });
    await page.locator('#st-roster-slots [data-unit-tech="unit:272"]').click();
    await page.waitForSelector('[data-gk-picker-dialog="true"] .gk-pk-item', { timeout: 5000 });
    const ludiTechInfo = await page.evaluate(() => {
      const dlg = document.querySelector('[data-gk-picker-dialog="true"]');
      const rain = dlg.querySelector('[data-pk-value="rain_dance"]');
      const eq = dlg.querySelector('[data-pk-value="earthquake"]');
      return {
        rainEnabled: Boolean(rain) && !rain.classList.contains("is-disabled"),
        eqDisabled: Boolean(eq) && eq.classList.contains("is-disabled"),
        eqReason: eq?.querySelector(".gk-pk-disabled-note")?.textContent?.trim() || "",
      };
    });
    if (!ludiTechInfo.rainEnabled || !ludiTechInfo.eqDisabled || !ludiTechInfo.eqReason) {
      throw new Error("Ludicolo technique learnability check failed: " + JSON.stringify(ludiTechInfo));
    }
    await page.locator('[data-gk-picker-dialog="true"] [data-pk-value="rain_dance"]').click();
    await page.waitForFunction(() => !document.querySelector('[data-gk-picker-dialog="true"]'), { timeout: 5000 });

    // Switch to 4·单场, check bot:final default + run playtest + check non-empty trace
    await page.locator('[data-verify-seg="arena"]').click();
    const defaultOppText = await page.locator("#st-opponent-picker .gk-picker-trigger").textContent();
    if (!defaultOppText || !defaultOppText.includes("同阶段真实机器人")) {
      throw new Error("Expected default opponent 同阶段真实机器人, got: " + defaultOppText);
    }
    await page.click("#st-run");
    await page.waitForFunction(() => {
      const btn = document.getElementById("st-play");
      const trace = document.getElementById("st-trace-container");
      const loadout = document.getElementById("st-arena-loadout");
      return btn && !btn.disabled && trace?.textContent.trim().length > 0 && loadout && !loadout.hidden && loadout.textContent.includes("求雨");
    }, { timeout: 25000 });

    // 1.6 P0-5 Double-legendary interception across 成型 / 强度 / 单场 + Dragonite rest-only reason
    await page.click("#st-pool-open-btn");
    await page.waitForSelector('[data-gk-picker-dialog="true"] [data-pk-search]', { timeout: 5000 });
    for (const [q, ref] of [["快龙", "unit:149"], ["超梦", "unit:150"], ["梦幻", "unit:151"]]) {
      await page.fill('[data-gk-picker-dialog="true"] [data-pk-search]', q);
      await page.waitForSelector(`[data-gk-picker-dialog="true"] [data-pk-value="${ref}"]`, { timeout: 5000 });
      await page.locator(`[data-gk-picker-dialog="true"] [data-pk-value="${ref}"]`).first().click();
      await page.waitForTimeout(80);
    }
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => !document.querySelector('[data-gk-picker-dialog="true"]'), { timeout: 5000 });

    await page.locator('#st-roster-slots [data-unit-tech="unit:149"]').click();
    await page.waitForSelector('[data-gk-picker-dialog="true"] .gk-pk-item', { timeout: 5000 });
    if (!(await page.locator('[data-gk-picker-dialog="true"]').textContent()).includes("仅可学睡觉")) {
      throw new Error("Expected Dragonite technique picker to show 仅可学睡觉");
    }
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => !document.querySelector('[data-gk-picker-dialog="true"]'), { timeout: 5000 });

    await page.locator('[data-verify-seg="feas"]').click();
    await page.waitForFunction(
      () => !document.getElementById("st-feas-hard").hidden && document.getElementById("st-feas-hard").textContent.includes("传说单位每队限 1 只"),
      { timeout: 15000 },
    );
    allowExpected400 = true;
    await page.locator('[data-verify-seg="sim"]').click();
    await page.click("#st-sim-run");
    await page.waitForFunction(
      () => document.getElementById("st-sim-results").textContent.includes("传说单位每队限 1 只"),
      { timeout: 15000 },
    );
    await page.locator('[data-verify-seg="arena"]').click();
    await page.click("#st-run");
    await page.waitForFunction(
      () => !document.getElementById("st-arena-error").hidden && document.getElementById("st-arena-error").textContent.includes("传说单位每队限 1 只"),
      { timeout: 15000 },
    );
    allowExpected400 = false;

    // Restore wall_slam_6 + sig:68 for feasibility, 3-stage, strength sim & Workshop A/B compare checks
    await selectFromPickerField(page, "#st-build-preset-picker", "wall_slam_6");
    await page.waitForFunction(() => document.querySelectorAll("#st-roster-slots .st-roster-slot.filled").length === 6, { timeout: 15000 });

    // 1.7 Feasibility All-3★ + 3-Stage Planner inside 2·成型
    await page.locator('[data-verify-seg="feas"]').click();
    await page.click("#st-stars-all3");
    await page.waitForFunction(() => document.getElementById("st-feas-box").classList.contains("is-unrealistic"), { timeout: 15000 });
    await page.click("#st-stars-recommended");
    await page.waitForFunction(() => !document.getElementById("st-feas-box").classList.contains("is-unrealistic"), { timeout: 15000 });

    await page.click('[data-stage-tab="mid"]');
    await page.waitForFunction(() => document.querySelectorAll("#st-stage-detail .st-priority-card").length >= 2, { timeout: 10000 });

    // 1.8 Strength Simulation (12 battles) + Click-to-Replay Modal inside 3·强度
    await page.locator('[data-verify-seg="sim"]').click();
    await page.click('[data-sim-count="12"]');
    await page.click("#st-sim-run");
    await page.waitForFunction(
      () =>
        Boolean(document.querySelector("#st-sim-results .st-sim-curve-svg")) &&
        document.querySelectorAll("#st-sim-results .st-match-row").length === 12 &&
        !document.getElementById("st-sim-run").disabled,
      { timeout: 30000 },
    );
    await page.locator("#st-sim-results [data-replay-match]").first().click();
    await page.waitForFunction(
      () => Boolean(document.querySelector('[data-gk-sheet="true"]')) && !document.getElementById("st-mr-play")?.disabled,
      { timeout: 20000 },
    );
    await page.waitForTimeout(400);
    if (!(await canvasHasNonUniformPixels(page, "#st-modal-replay-canvas"))) {
      throw new Error("Strength sim replay modal canvas did not paint pixels");
    }
    await page.click('[data-gk-sheet="true"] [data-gk-close]');
    await page.waitForFunction(() => !document.querySelector('[data-gk-sheet="true"]'), { timeout: 5000 });

    // 1.9 Jump to 2nd Tab: 机制工坊 via `改这条机制 →`, verify shared state, edit condition, FX picker, auto A/B compare & proposals
    await page.locator('#st-study-hero [data-study-jump-workshop]').click();
    await page.waitForFunction(() => document.body.dataset.activeTab === "workshop" && !document.getElementById("st-workshop-view").hidden, { timeout: 5000 });
    const wcLabel = await page.locator("#st-wc-label").textContent();
    if (!wcLabel.includes("怪力")) {
      throw new Error("Workshop lost shared focus unit: " + wcLabel);
    }

    // Remove condition -> verify draft badge lights up & auto A/B compare activates!
    await page.locator("#st-cond-list button.danger").first().click();
    await page.waitForFunction(() => !document.getElementById("st-cond-empty").hidden, { timeout: 5000 });
    const draftBadgeHidden = await page.evaluate(() => document.getElementById("st-workshop-draft-badge").hidden);
    if (draftBadgeHidden) {
      throw new Error("Expected workshop draft badge to show after editing mechanic");
    }

    // FX picker modal + postMessage
    await page.locator("#st-eff-list .st-fx-pick-btn").nth(1).click();
    await page.waitForFunction(() => {
      const imgs = [...document.querySelectorAll("#st-fxp-grid img")];
      return imgs.length >= 6 && imgs.slice(0, 4).every((im) => im.complete && im.naturalWidth > 0);
    }, { timeout: 15000 });
    await page.locator('#st-fxp-grid [data-pick-fx="cat.execute"]').click();
    await page.waitForFunction(() => !document.querySelector('[data-gk-sheet="true"]'), { timeout: 5000 });
    await page.evaluate(() => {
      window.postMessage({ type: "game-kit:fx-selected", recipeId: "cat.control", slot: "0" }, "*");
    });
    await page.waitForFunction(() => {
      const inputs = document.querySelectorAll("#st-eff-list .st-fx-row input");
      return inputs[0]?.value === "cat.control" && inputs[1]?.value === "cat.execute";
    }, { timeout: 5000 });

    if (shotDir) {
      await page.screenshot({ path: path.join(shotDir, "p1-desktop-workshop-1440.png"), fullPage: false });
    }

    // Click `▶ 回靶场跑 A/B 对照` -> switches back to Workbench arena in A/B mode and paints BOTH canvases!
    await page.click("#st-workshop-quick-run");
    await page.waitForFunction(() => {
      const btn = document.getElementById("st-play");
      const pair = document.getElementById("st-replay-pair");
      return (
        document.body.dataset.activeTab === "workbench" &&
        pair.dataset.compareMode === "ab" &&
        btn &&
        !btn.disabled &&
        document.getElementById("st-empty-base").hidden &&
        document.getElementById("st-empty-var").hidden
      );
    }, { timeout: 25000 });
    await page.waitForTimeout(450);
    if (!(await canvasHasNonUniformPixels(page, "#st-canvas-base")) || !(await canvasHasNonUniformPixels(page, "#st-canvas-var"))) {
      throw new Error("A/B compare canvases did not render pixels after editing mechanic");
    }

    // Check Desktop horizontal overflow
    const desktopOverflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    if (desktopOverflow > 2) {
      throw new Error(`Desktop horizontal overflow: ${desktopOverflow}px`);
    }

    // Return to Workshop and verify Export JSON + Proposal block
    await page.locator('[data-top-tab="workshop"]').click();
    await page.click("#st-export-btn");
    await page.waitForSelector('[data-gk-sheet="true"] .st-code', { timeout: 5000 });
    const expTxt = await page.locator('[data-gk-sheet="true"] .st-code').textContent();
    if (!expTxt.includes("effect_spec") || !expTxt.includes("cat.control")) {
      throw new Error("Export modal missing expected spec content");
    }
    await page.click('[data-gk-sheet="true"] [data-gk-close]');
    await page.waitForFunction(() => !document.querySelector('[data-gk-sheet="true"]'), { timeout: 5000 });

    await page.locator("#st-proposal-details summary").click();
    await page.fill("#st-prop-key", "test_wall_slam");
    await page.fill("#st-prop-label", "碎岩震击");
    await page.click("#st-prop-add");
    await page.waitForFunction(() => document.getElementById("st-run").disabled && !document.getElementById("st-prop-save").disabled);

    await ctxDesktop.close();

    // ====================================================================== 2. Mobile 390x844 (4-Tab Layout)
    const ctxMobile = await browser.newContext({
      viewport: { width: 390, height: 844 },
      isMobile: true,
      hasTouch: true,
    });
    const mPage = await ctxMobile.newPage();
    mPage.on("pageerror", (e) => errors.push("mobile pageerror: " + e.message));
    mPage.on("console", (msg) => {
      if (msg.type() === "error") errors.push("mobile console.error: " + msg.text());
    });

    await mPage.goto(baseUrl + "/studio?sig=68", { waitUntil: "networkidle", timeout: 25000 });
    await mPage.waitForFunction(() => {
      const hero = document.querySelector("#st-study-hero .st-sh-name");
      const slots = document.querySelectorAll("#st-roster-slots .st-roster-slot.filled");
      return Boolean(hero) && slots.length === 6;
    }, { timeout: 20000 });

    if ((await mPage.evaluate(() => document.querySelectorAll("select").length)) !== 0) {
      throw new Error("Found native <select> on mobile 390px");
    }

    // Check 图鉴 (dex) tab: height <= 3 screens (2532px), overflow === 0px, touch targets >= 44x44px
    const dexMetrics = await mPage.evaluate(() => {
      const overflow = document.documentElement.scrollWidth - document.documentElement.clientWidth;
      const docHeight = document.documentElement.scrollHeight;
      const checks = [
        ...document.querySelectorAll(".st-mb-tab, #st-mobile-prev-unit, #st-mobile-next-unit, .st-study-tab"),
      ].map((el) => {
        const r = el.getBoundingClientRect();
        return { text: el.textContent.trim().slice(0, 12), w: Math.round(r.width), h: Math.round(r.height) };
      });
      return { overflow, docHeight, checks, bottomNavCount: document.querySelectorAll(".st-mb-tab").length };
    });
    if (dexMetrics.bottomNavCount !== 4) {
      throw new Error("Expected 4 bottom nav tabs on mobile, got " + dexMetrics.bottomNavCount);
    }
    if (dexMetrics.overflow > 0) {
      throw new Error(`Mobile 图鉴 horizontal overflow: ${dexMetrics.overflow}px`);
    }
    if (dexMetrics.docHeight > 3 * 844) {
      throw new Error(`Mobile 图鉴 height ${dexMetrics.docHeight}px exceeds 3 screens (${3 * 844}px)`);
    }
    const tinyDex = dexMetrics.checks.filter((c) => c.w < 44 || c.h < 44);
    if (tinyDex.length) {
      throw new Error("Mobile 图鉴 touch targets < 44x44px: " + JSON.stringify(tinyDex));
    }
    if (shotDir) {
      await mPage.screenshot({ path: path.join(shotDir, "p1-mobile-dex-390.png"), fullPage: false });
    }

    // 390px horizontal swipe on #st-wb-study-col switches to next Pokemon!
    const mobileBeforeSwipe = await mPage.locator("#st-study-hero .st-sh-name").textContent();
    await mPage.evaluate(() => {
      const el = document.getElementById("st-wb-study-col");
      const mk = (type, x, y) => {
        const t = new Touch({ identifier: 1, target: el, clientX: x, clientY: y });
        return new TouchEvent(type, { touches: type === "touchend" ? [] : [t], changedTouches: [t], bubbles: true, cancelable: true });
      };
      el.dispatchEvent(mk("touchstart", 310, 320));
      el.dispatchEvent(mk("touchend", 110, 324));
    });
    await mPage.waitForFunction(
      (prev) => document.querySelector("#st-study-hero .st-sh-name")?.textContent !== prev,
      mobileBeforeSwipe,
      { timeout: 5000 },
    );

    // Switch to 构筑 (build) tab -> check <= 3 screens, 0px overflow, >= 44px touch targets, bottom drawer
    await mPage.locator('[data-mobile-nav="build"]').click();
    await mPage.waitForTimeout(150);
    const buildMetrics = await mPage.evaluate(() => {
      const overflow = document.documentElement.scrollWidth - document.documentElement.clientWidth;
      const docHeight = document.documentElement.scrollHeight;
      const checks = [
        ...document.querySelectorAll("#st-roster-slots .st-star-btn, #st-roster-slots .st-slot-rm, #st-roster-slots .st-mobile-slot-drawer-btn"),
      ]
        .slice(0, 12)
        .map((el) => {
          const r = el.getBoundingClientRect();
          return { cls: el.className, w: Math.round(r.width), h: Math.round(r.height) };
        });
      return { overflow, docHeight, checks };
    });
    if (buildMetrics.overflow > 0) {
      throw new Error(`Mobile 构筑 horizontal overflow: ${buildMetrics.overflow}px`);
    }
    if (buildMetrics.docHeight > 3 * 844) {
      throw new Error(`Mobile 构筑 height ${buildMetrics.docHeight}px exceeds 3 screens (${3 * 844}px)`);
    }
    const tinyBuild = buildMetrics.checks.filter((c) => c.w < 44 || c.h < 44);
    if (tinyBuild.length) {
      throw new Error("Mobile 构筑 touch targets < 44x44px: " + JSON.stringify(tinyBuild));
    }
    if (shotDir) {
      await mPage.screenshot({ path: path.join(shotDir, "p1-mobile-build-390.png"), fullPage: false });
    }

    // Open mobile loadout drawer -> open technique picker -> verify bottom-snapped drawer
    await mPage.locator('#st-roster-slots [data-mobile-slot-drawer="unit:68"]').click();
    await mPage.waitForSelector('[data-gk-sheet="true"] [data-drawer-tech]', { timeout: 5000 });
    await mPage.locator('[data-gk-sheet="true"] [data-drawer-tech]').click();
    await mPage.waitForSelector('[data-gk-picker-dialog="true"] .gk-sheet-panel', { timeout: 5000 });
    await mPage.waitForFunction(() => {
      const panel = document.querySelector('[data-gk-picker-dialog="true"] .gk-sheet-panel');
      return panel && Math.abs(window.innerHeight - panel.getBoundingClientRect().bottom) <= 2;
    }, undefined, { timeout: 3000 });
    const mobileDrawerInfo = await mPage.evaluate(() => {
      const panel = document.querySelector('[data-gk-picker-dialog="true"] .gk-sheet-panel');
      const handle = document.querySelector('[data-gk-picker-dialog="true"] .gk-sheet-handle');
      const rect = panel.getBoundingClientRect();
      return {
        bottomGap: Math.abs(window.innerHeight - rect.bottom),
        handleVisible: handle ? getComputedStyle(handle).display !== "none" : false,
        hasRawBurn: panel.textContent.includes("层:burn"),
      };
    });
    if (mobileDrawerInfo.bottomGap > 2 || !mobileDrawerInfo.handleVisible || mobileDrawerInfo.hasRawBurn) {
      throw new Error("Mobile bottom picker drawer failed: " + JSON.stringify(mobileDrawerInfo));
    }
    await mPage.click('[data-gk-picker-dialog="true"] [data-gk-close]');
    await mPage.waitForFunction(() => !document.querySelector('[data-gk-picker-dialog="true"]'), { timeout: 5000 });

    // Sticky top summary bar jumps directly to 验证 (verify) tab
    await mPage.click("#st-mobile-summary");
    await mPage.waitForFunction(() => document.body.dataset.mobileTab === "verify", { timeout: 5000 });
    const verifyOverflow = await mPage.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    if (verifyOverflow > 0) {
      throw new Error(`Mobile 验证 horizontal overflow: ${verifyOverflow}px`);
    }
    await mPage.locator('[data-verify-seg="arena"]').click();
    await mPage.click("#st-run");
    await mPage.waitForFunction(() => {
      const btn = document.getElementById("st-play");
      return btn && !btn.disabled && document.getElementById("st-empty-var").hidden;
    }, { timeout: 25000 });
    await mPage.waitForTimeout(400);
    if (!(await canvasHasNonUniformPixels(mPage, "#st-canvas-var"))) {
      throw new Error("Mobile variant canvas did not paint");
    }
    if (shotDir) {
      await mPage.screenshot({ path: path.join(shotDir, "p1-mobile-verify-390.png"), fullPage: false });
    }

    // Check 工坊 (workshop) tab on mobile -> 0px horizontal overflow
    await mPage.locator('[data-mobile-nav="workshop"]').click();
    await mPage.waitForFunction(() => document.body.dataset.mobileTab === "workshop", { timeout: 5000 });
    const wsMobileOverflow = await mPage.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    if (wsMobileOverflow > 0) {
      throw new Error(`Mobile 工坊 horizontal overflow: ${wsMobileOverflow}px`);
    }

    await ctxMobile.close();

    if (errors.length) {
      throw new Error("Console/page errors detected:\n" + errors.join("\n"));
    }
    console.log(
      `OK build_studio E2E (P0+P1: 1440+390, 0 <select>, <=8 clicks [${clicks}], 43 items, 0px mobile overflow, dexH=${dexMetrics.docHeight}px, buildH=${buildMetrics.docHeight}px)`,
    );
  } finally {
    await browser.close();
  }
}

run().catch((err) => {
  console.error("FAIL build_studio E2E:", err);
  process.exit(1);
});
