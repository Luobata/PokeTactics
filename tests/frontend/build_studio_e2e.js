/* Headless Playwright E2E for /studio (Desktop 1440x900 + Mobile 390x844).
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
    ...(executablePath ? { executablePath } : {}),
  });

  const errors = [];
  try {
    // 1. Desktop 1440x900
    const ctxDesktop = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await ctxDesktop.newPage();
    page.on("pageerror", (e) => errors.push("desktop pageerror: " + e.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push("desktop console.error: " + msg.text());
    });

    await page.goto(baseUrl + "/studio?sig=68", { waitUntil: "networkidle", timeout: 20000 });
    await page.waitForFunction(() => {
      const sel = document.getElementById("st-spec-select");
      return sel && !sel.disabled && sel.options.length === 73;
    }, { timeout: 15000 });

    const initialText = await page.locator("#st-card-text").textContent();
    if (!initialText || !initialText.includes("施法命中")) {
      throw new Error("Expected Machamp auto text, got: " + initialText);
    }

    // Verify Phase 2 Build Canvas: full pool loaded, 6-unit roster, missing-link one-click completion, SVG edges
    await page.waitForFunction(() => {
      const slots = document.querySelectorAll("#st-roster-slots .st-roster-slot.filled");
      const edges = document.querySelectorAll("#st-graph-svg-wrap .st-graph-edge");
      return slots.length === 6 && edges.length > 0;
    }, { timeout: 15000 });

    // Switch to missing-link preset -> click one-click candidate completion -> missing link count drops
    await page.selectOption("#st-build-preset", "missing_wall_demo");
    await page.waitForFunction(() => !document.getElementById("st-missing-fixers").hidden && document.querySelectorAll("[data-add-candidate]").length > 0, { timeout: 10000 });
    const beforeSlots = await page.locator("#st-roster-slots .st-roster-slot.filled").count();
    await page.locator("[data-add-candidate]").first().click();
    await page.waitForFunction((prev) => {
      const filled = document.querySelectorAll("#st-roster-slots .st-roster-slot.filled").length;
      const extras = document.querySelectorAll("#st-extras-strip .st-extra-pill").length;
      return filled + extras > prev;
    }, beforeSlots, { timeout: 10000 });

    // Restore 6-unit wall_slam_6 build for full 6v6 playtest & edge filtering
    await page.selectOption("#st-build-preset", "wall_slam_6");
    await page.waitForFunction(() => document.querySelectorAll("#st-roster-slots .st-roster-slot.filled").length === 6 && document.querySelectorAll("#st-graph-svg-wrap .st-graph-edge").length > 0, { timeout: 10000 });

    // Edit: switch condition from blocked_or_controlled to unconditional, bind FX recipe
    await page.locator("#st-cond-list button.danger").first().click();
    await page.waitForFunction(() => !document.getElementById("st-cond-empty").hidden);

    const editedText = await page.locator("#st-card-text").textContent();
    if (editedText.includes("被挡住")) {
      throw new Error("Card text did not update after removing condition: " + editedText);
    }

    // Phase 3: Verify effect-level fx-preview thumbnail, visual FX Recipe Picker modal, FX Studio deep-link, and postMessage binding
    await page.waitForFunction(() => {
      const img = document.querySelector("#st-eff-list .st-fx-thumb-img");
      return img && img.complete && img.naturalWidth > 0;
    }, { timeout: 15000 });

    const studioHref = await page.locator("#st-eff-list .st-fx-studio-btn").first().getAttribute("href");
    if (!studioHref || !studioHref.includes("recipe=") || !studioHref.includes("picker=1")) {
      throw new Error("Expected FX Studio deep-link href, got: " + studioHref);
    }

    // Open FX Recipe Picker modal on effect #1 (dmg) -> verify fx-preview thumbnails load -> select cat.execute
    await page.locator("#st-eff-list .st-fx-pick-btn").nth(1).click();
    await page.waitForFunction(() => {
      if (document.getElementById("st-modal").hidden) return false;
      const imgs = [...document.querySelectorAll("#st-fxp-grid img")];
      return imgs.length >= 6 && imgs.slice(0, 4).every((im) => im.complete && im.naturalWidth > 0);
    }, { timeout: 15000 });
    if (shotDir) {
      await page.screenshot({ path: path.join(shotDir, "studio-fx-picker-modal.png"), fullPage: false });
    }
    await page.locator('#st-fxp-grid [data-pick-fx="cat.execute"]').click();
    await page.waitForFunction(() => document.getElementById("st-modal").hidden, { timeout: 5000 });

    // Bind FX recipe on first effect (also verifies direct input / postMessage works)
    await page.evaluate(() => {
      window.postMessage({ type: "game-kit:fx-selected", recipeId: "cat.control", slot: "0" }, "*");
    });
    await page.waitForFunction(() => {
      const inputs = document.querySelectorAll("#st-eff-list .st-fx-row input");
      return inputs[0]?.value === "cat.control" && inputs[1]?.value === "cat.execute";
    }, { timeout: 5000 });

    // Pick wall_clash preset so replay visibly showcases arena_v4 rock walls + side-by-side comparison!
    await page.selectOption("#st-opponent", "preset:wall_clash");

    await page.click("#st-run");
    await page.waitForFunction(() => {
      const btn = document.getElementById("st-play");
      return btn && !btn.disabled && document.getElementById("st-empty-var").hidden;
    }, { timeout: 25000 });

    // Wait briefly for PMD sprites / canvas paint
    await page.waitForTimeout(600);

    const basePainted = await canvasHasNonUniformPixels(page, "#st-canvas-base");
    const varPainted = await canvasHasNonUniformPixels(page, "#st-canvas-var");
    if (!basePainted || !varPainted) {
      throw new Error(`Canvas did not render pixels: base=${basePainted} var=${varPainted}`);
    }

    // Click an edge in the SVG synergy graph -> filters trace log & shows edge filter banner
    await page.locator("#st-graph-svg-wrap .st-graph-edge").first().click({ force: true });
    await page.waitForFunction(() => !document.getElementById("st-edge-filter-bar").hidden, { timeout: 5000 });
    await page.click("#st-edge-filter-clear");
    await page.waitForFunction(() => document.getElementById("st-edge-filter-bar").hidden, { timeout: 5000 });

    // Switch trace to split comparison so both original misses and variant fires are visible in desktop screenshot
    await page.locator('[data-trace-side="split"]').click();
    await page.waitForTimeout(150);

    const traceCount = await page.locator("#st-trace-container .st-trace-item").count();
    if (traceCount === 0) {
      // Fall back to 'all' filter if focus had 0 events on this combo
      await page.locator('[data-trace-filter="all"]').click();
    }

    // Verify 3-seed button works
    await page.click("#st-run-3");
    await page.waitForFunction(() => !document.getElementById("st-seeds-bar").hidden && document.querySelectorAll(".st-seed-btn").length === 3, { timeout: 30000 });
    await page.waitForTimeout(500);

    // Check zero horizontal overflow on desktop
    const desktopOverflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    if (desktopOverflow > 2) {
      throw new Error(`Desktop horizontal overflow: ${desktopOverflow}px`);
    }

    if (shotDir) {
      await page.screenshot({ path: path.join(shotDir, "studio-desktop-1440.png"), fullPage: true });
    }

    // Verify Export JSON modal
    await page.click("#st-export-btn");
    await page.waitForFunction(() => !document.getElementById("st-modal").hidden);
    const modalText = await page.locator("#st-modal-body").textContent();
    if (!modalText.includes("effect_spec") || !modalText.includes("cat.control")) {
      throw new Error("Export modal missing expected spec content");
    }
    await page.click("#st-modal-close");

    // Verify proposal workflow blocks playtest & updates text
    await page.locator("#st-proposal-details summary").click();
    await page.fill("#st-prop-key", "test_wall_slam");
    await page.fill("#st-prop-label", "碎岩震击");
    await page.click("#st-prop-add");
    await page.waitForFunction(() => document.getElementById("st-run").disabled && !document.getElementById("st-prop-save").disabled);
    const propText = await page.locator("#st-card-text").textContent();
    if (!propText.includes("碎岩震击（提案）")) {
      throw new Error("Proposal text did not render: " + propText);
    }

    await ctxDesktop.close();

    // 2. Mobile 390x844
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

    await mPage.goto(baseUrl + "/studio?sig=68", { waitUntil: "networkidle", timeout: 20000 });
    await mPage.waitForFunction(() => {
      const sel = document.getElementById("st-spec-select");
      return sel && !sel.disabled && sel.options.length === 73;
    }, { timeout: 15000 });

    // Remove condition and run dummy playtest on phone
    await mPage.locator("#st-cond-list button.danger").first().click();
    await mPage.click("#st-run");
    await mPage.waitForFunction(() => {
      const btn = document.getElementById("st-play");
      return btn && !btn.disabled && document.getElementById("st-empty-var").hidden;
    }, { timeout: 25000 });
    await mPage.waitForTimeout(600);

    // Check mobile replay toggle works & canvas is painted
    const mobileVarPainted = await canvasHasNonUniformPixels(mPage, "#st-canvas-var");
    if (!mobileVarPainted) {
      throw new Error("Mobile variant canvas did not paint");
    }

    const mobileOverflow = await mPage.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    if (mobileOverflow > 2) {
      throw new Error(`Mobile 390px horizontal overflow: ${mobileOverflow}px`);
    }

    if (shotDir) {
      await mPage.screenshot({ path: path.join(shotDir, "studio-mobile-390.png"), fullPage: true });
    }

    await ctxMobile.close();

    if (errors.length) {
      throw new Error("Browser errors:\n" + errors.join("\n"));
    }
    console.log("OK build_studio E2E (desktop 1440 + mobile 390, overflow=0)");
  } finally {
    await browser.close();
  }
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
