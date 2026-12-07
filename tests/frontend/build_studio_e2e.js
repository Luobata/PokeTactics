/* Headless Playwright E2E for /studio (Desktop 1440x900 + Mobile 390x844).
 * Covers:
 * - Zero native <select> elements (unified searchable/grouped picker + mobile bottom drawer)
 * - Chinese colored 提供/需要 tags (zero raw `层:burn` internal IDs) + keyboard navigation
 * - Target star selection + real-shop Monte Carlo feasibility (normal vs all-3★ red alert & bottlenecks)
 * - Progressive 3-stage planner (Early/Mid/Final) with transitions, priority picks, editing & stage graph
 * - Async strength simulation vs real bot stage rosters + 3-stage curve + click-to-replay modal
 * - Existing Phase 1-3 workflows (effect editing, FX picker modal thumbnails, 6v6 target range, edge filter, export, proposals)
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

    // Wait for spec picker, 6-unit roster, synergy graph, feasibility & 3-stage plan to load
    await page.waitForFunction(() => {
      const trig = document.querySelector("#st-spec-picker .gk-picker-trigger");
      const slots = document.querySelectorAll("#st-roster-slots .st-roster-slot.filled");
      const edges = document.querySelectorAll("#st-graph-svg-wrap .st-graph-edge");
      const kpis = document.querySelectorAll("#st-feas-kpis .st-feas-kpi");
      const stages = document.querySelectorAll("#st-stage-tabs .st-stage-tab");
      return trig && slots.length === 6 && edges.length > 0 && kpis.length === 4 && stages.length === 3;
    }, { timeout: 20000 });

    // Hard check: ZERO native <select> elements anywhere on /studio!
    const nativeSelectCount = await page.evaluate(() => document.querySelectorAll("select").length);
    if (nativeSelectCount !== 0) {
      throw new Error(`Expected 0 native <select> elements on /studio, found ${nativeSelectCount}`);
    }

    const initialText = await page.locator("#st-card-text").textContent();
    if (!initialText || !initialText.includes("施法命中")) {
      throw new Error("Expected Machamp auto text, got: " + initialText);
    }

    // 1.0 P0-3 Default opponent MUST be same-stage real bot (`bot:final`), and presets labeled 压力测试（全 3★ 预设）
    const defaultOppText = await page.locator("#st-opponent-picker .gk-picker-trigger").textContent();
    if (!defaultOppText || !defaultOppText.includes("同阶段真实机器人")) {
      throw new Error("Expected default opponent to be 同阶段真实机器人 (bot:final), got: " + defaultOppText);
    }
    await page.locator("#st-opponent-picker .gk-picker-trigger").click();
    await page.waitForSelector('[data-gk-picker-dialog="true"] .gk-pk-item', { timeout: 5000 });
    const oppDialogText = await page.locator('[data-gk-picker-dialog="true"]').textContent();
    if (!oppDialogText.includes("压力测试") || !oppDialogText.includes("全 3★") || !oppDialogText.includes("同阶段真实机器人")) {
      throw new Error("Opponent picker missing stress-test / stage-bot labels: " + oppDialogText.slice(0, 300));
    }
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => !document.querySelector('[data-gk-picker-dialog="true"]'), { timeout: 5000 });

    // 1.1 P0-4 Verify all 4 official presets produce non-empty trace panel under default settings & test 0-trigger diagnostic card
    for (const presetId of ["wall_slam_6", "missing_wall_demo", "rain_shock_6", "control_exec_6"]) {
      await selectFromPickerField(page, "#st-build-preset-picker", presetId);
      await page.waitForTimeout(150);
      await page.click("#st-run");
      await page.waitForFunction(
        () => {
          const btn = document.getElementById("st-play");
          const traceBox = document.getElementById("st-trace-container");
          return btn && !btn.disabled && traceBox && traceBox.textContent.trim().length > 0;
        },
        { timeout: 25000 },
      );
      const traceSummary = await page.evaluate(() => {
        const box = document.getElementById("st-trace-container");
        const items = box.querySelectorAll(".st-trace-item").length;
        const zeroCard = box.querySelector(".st-zero-trigger-card");
        return {
          items,
          hasZeroCard: Boolean(zeroCard),
          zeroText: zeroCard ? zeroCard.textContent : "",
          hasSwitchAll: Boolean(box.querySelector("[data-switch-trace-all]")),
        };
      });
      if (traceSummary.items === 0 && !traceSummary.hasZeroCard) {
        throw new Error(`Preset ${presetId} rendered empty trace panel!`);
      }
      if (presetId === "wall_slam_6" && traceSummary.hasZeroCard) {
        if (!traceSummary.zeroText.includes("施法") || (!traceSummary.zeroText.includes("阵亡") && !traceSummary.zeroText.includes("存活"))) {
          throw new Error("Zero-trigger card missing survival/cast info: " + traceSummary.zeroText);
        }
        if (shotDir) {
          await page.locator("#st-trace-container").scrollIntoViewIfNeeded();
          await page.waitForTimeout(150);
          await page.screenshot({ path: path.join(shotDir, "p0-desktop-zero-trigger-1440.png"), fullPage: false });
        }
        if (traceSummary.hasSwitchAll) {
          await page.locator("#st-trace-container [data-switch-trace-all]").first().click();
          await page.waitForFunction(
            () => document.querySelectorAll("#st-trace-container .st-trace-item").length > 0,
            { timeout: 5000 },
          );
          // Switch back to default focus filter
          await page.locator('[data-trace-filter="focus"]').click();
        }
      }
    }

    // 1.2 P0-2 Unit-level equipment slots (technique with unlearnable grayed out & reason, item, route, v2 export & 1-to-1 playtest loadout audit)
    await selectFromPickerField(page, "#st-build-preset-picker", "rain_shock_6");
    await page.waitForSelector('#st-roster-slots [data-unit-tech="unit:272"]', { timeout: 10000 });
    await page.waitForTimeout(300);
    await page.locator("#st-roster-slots").scrollIntoViewIfNeeded();
    await page.locator('#st-roster-slots [data-unit-tech="unit:272"]').click();
    await page.waitForSelector('[data-gk-picker-dialog="true"] .gk-pk-item', { timeout: 5000 });
    const ludiPickerInfo = await page.evaluate(() => {
      const dlg = document.querySelector('[data-gk-picker-dialog="true"]');
      const rain = dlg.querySelector('[data-pk-value="rain_dance"]');
      const eq = dlg.querySelector('[data-pk-value="earthquake"]');
      const disabledNotes = [...dlg.querySelectorAll(".gk-pk-item.is-disabled .gk-pk-disabled-note")].map((el) => el.textContent.trim());
      return {
        rainEnabled: Boolean(rain) && !rain.classList.contains("is-disabled"),
        eqDisabled: Boolean(eq) && eq.classList.contains("is-disabled"),
        eqReason: eq?.querySelector(".gk-pk-disabled-note")?.textContent?.trim() || "",
        disabledCount: disabledNotes.length,
      };
    });
    if (!ludiPickerInfo.rainEnabled || !ludiPickerInfo.eqDisabled || !ludiPickerInfo.eqReason || ludiPickerInfo.disabledCount < 3) {
      throw new Error("Unit technique picker learnability check failed: " + JSON.stringify(ludiPickerInfo));
    }
    if (shotDir) {
      await page.click('[data-gk-picker-dialog="true"] [data-pk-group="locked"]');
      await page.waitForTimeout(120);
      await page.screenshot({ path: path.join(shotDir, "p0-desktop-tech-picker-1440.png"), fullPage: false });
      await page.click('[data-gk-picker-dialog="true"] [data-pk-group="learnable"]');
      await page.waitForTimeout(120);
    }
    await page.locator('[data-gk-picker-dialog="true"] [data-pk-value="rain_dance"]').click();
    await page.waitForFunction(() => !document.querySelector('[data-gk-picker-dialog="true"]'), { timeout: 5000 });
    await page.waitForTimeout(250);

    // Assign item `rally_whistle` & first star-up route to Ludicolo (`unit:272`)
    await page.locator('#st-roster-slots [data-unit-item="unit:272"]').click();
    await page.waitForSelector('[data-gk-picker-dialog="true"] [data-pk-value="rally_whistle"]', { timeout: 5000 });
    await page.locator('[data-gk-picker-dialog="true"] [data-pk-value="rally_whistle"]').click();
    await page.waitForFunction(() => !document.querySelector('[data-gk-picker-dialog="true"]'), { timeout: 5000 });
    await page.waitForTimeout(250);

    await page.locator('#st-roster-slots [data-unit-route="unit:272"]').click();
    await page.waitForSelector('[data-gk-picker-dialog="true"] .gk-pk-item', { timeout: 5000 });
    await page.locator('[data-gk-picker-dialog="true"] .gk-pk-item:not([data-pk-value="__auto__"])').first().click();
    await page.waitForFunction(() => !document.querySelector('[data-gk-picker-dialog="true"]'), { timeout: 5000 });
    await page.waitForTimeout(250);

    // Export build-pack.v2 JSON and verify unit-level bindings
    await page.click("#st-build-export");
    await page.waitForSelector('[data-gk-sheet="true"] .st-code', { timeout: 5000 });
    const exportedBuildText = await page.locator('[data-gk-sheet="true"] .st-code').textContent();
    const exportedBuild = JSON.parse(exportedBuildText);
    if (exportedBuild.schema_version !== 2) {
      throw new Error(`Expected exported build schema_version=2, got ${exportedBuild.schema_version}`);
    }
    const ludiPiece = exportedBuild.pieces.find((p) => p.ref === "unit:272");
    if (!ludiPiece || ludiPiece.technique !== "rain_dance" || ludiPiece.item !== "rally_whistle" || !ludiPiece.route) {
      throw new Error("Exported build-pack.v2 missing Ludicolo bindings: " + JSON.stringify(ludiPiece));
    }
    await page.click('[data-gk-sheet="true"] [data-gk-close]');
    await page.waitForFunction(() => !document.querySelector('[data-gk-sheet="true"]'), { timeout: 5000 });

    // Run Target Range playtest and verify `#st-arena-loadout` reflects exact Ludicolo bindings
    await page.click("#st-run");
    await page.waitForFunction(() => {
      const box = document.getElementById("st-arena-loadout");
      return box && !box.hidden && box.textContent.includes("求雨") && box.textContent.includes("号令哨");
    }, { timeout: 25000 });
    const auditLudiText = await page.locator('#st-arena-loadout [data-actual-unit="unit:272"]').textContent();
    if (!auditLudiText.includes("求雨") || !auditLudiText.includes("号令哨") || !auditLudiText.includes("手选")) {
      throw new Error("Loadout audit card missing Ludicolo exact bindings: " + auditLudiText);
    }
    if (shotDir) {
      await page.locator("#st-roster-slots").scrollIntoViewIfNeeded();
      await page.waitForTimeout(150);
      await page.screenshot({ path: path.join(shotDir, "p0-desktop-loadout-1440.png"), fullPage: false });
      await page.locator("#st-arena-loadout").scrollIntoViewIfNeeded();
      await page.waitForTimeout(150);
      await page.screenshot({ path: path.join(shotDir, "p0-desktop-audit-1440.png"), fullPage: false });
    }

    // 1.3 P0-5 Double-legendary interception (Mewtwo 150 + Mew 151) across feasibility, strength-sim, and playtest
    // Also test Dragonite (`unit:149`) rest-only disabled reason on the way!
    await page.click("#st-pool-open-btn");
    await page.waitForSelector('[data-gk-picker-dialog="true"] [data-pk-search]', { timeout: 5000 });
    for (const pickVal of ["unit:149", "unit:150", "unit:151"]) {
      const q = pickVal === "unit:149" ? "快龙" : pickVal === "unit:150" ? "超梦" : "梦幻";
      await page.fill('[data-gk-picker-dialog="true"] [data-pk-search]', q);
      await page.waitForSelector(`[data-gk-picker-dialog="true"] [data-pk-value="${pickVal}"]`, { timeout: 5000 });
      await page.locator(`[data-gk-picker-dialog="true"] [data-pk-value="${pickVal}"]`).first().click();
      await page.waitForTimeout(100);
    }
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => !document.querySelector('[data-gk-picker-dialog="true"]'), { timeout: 5000 });
    await page.waitForTimeout(300);

    // Verify Dragonite's technique picker explains "仅可学睡觉"
    await page.locator("#st-roster-slots").scrollIntoViewIfNeeded();
    await page.locator('#st-roster-slots [data-unit-tech="unit:149"]').click();
    await page.waitForSelector('[data-gk-picker-dialog="true"] .gk-pk-item', { timeout: 5000 });
    const dragoniteText = await page.locator('[data-gk-picker-dialog="true"]').textContent();
    if (!dragoniteText.includes("仅可学睡觉")) {
      throw new Error("Expected Dragonite technique picker to show 仅可学睡觉 reason");
    }
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => !document.querySelector('[data-gk-picker-dialog="true"]'), { timeout: 5000 });

    // Wait for feasibility red alert on double legendary
    await page.waitForFunction(
      () => !document.getElementById("st-feas-hard").hidden && document.getElementById("st-feas-hard").textContent.includes("传说单位每队限 1 只"),
      { timeout: 15000 },
    );
    allowExpected400 = true;
    await page.click("#st-sim-run");
    await page.waitForFunction(
      () =>
        document.getElementById("st-sim-results").textContent.includes("传说单位每队限 1 只") &&
        !document.querySelector("#st-sim-results .st-sim-curve-svg"),
      { timeout: 15000 },
    );
    await page.click("#st-run");
    await page.waitForFunction(
      () => !document.getElementById("st-arena-error").hidden && document.getElementById("st-arena-error").textContent.includes("传说单位每队限 1 只"),
      { timeout: 15000 },
    );
    allowExpected400 = false;
    if (shotDir) {
      await page.locator("#st-arena-error").scrollIntoViewIfNeeded();
      await page.waitForTimeout(150);
      await page.screenshot({ path: path.join(shotDir, "p0-desktop-rule-block-1440.png"), fullPage: false });
    }

    // Restore wall_slam_6 + sig:68 before continuing existing Phase 1-4 regression tests
    await selectFromPickerField(page, "#st-build-preset-picker", "wall_slam_6");
    await page.waitForFunction(
      () => document.querySelectorAll("#st-roster-slots .st-roster-slot.filled").length === 6 && document.getElementById("st-arena-error").hidden,
      { timeout: 15000 },
    );

    // 1A. Test Unified Custom Pool Picker: grouping, search in Chinese, colored tags, ZERO raw `层:burn`, keyboard nav
    await page.click('[data-pool-open="technique"]');
    await page.waitForSelector('[data-gk-picker-dialog="true"] .gk-pk-item', { timeout: 5000 });
    const pickerHtmlText = await page.locator('[data-gk-picker-dialog="true"]').textContent();
    if (!pickerHtmlText || pickerHtmlText.includes("层:burn") || pickerHtmlText.includes("层:shock") || pickerHtmlText.includes("供:层:")) {
      throw new Error("Raw internal token leaked into picker UI: " + pickerHtmlText.slice(0, 300));
    }
    const provideBadgeCount = await page.locator('[data-gk-picker-dialog="true"] .gk-pk-badge.tone-provide').count();
    if (provideBadgeCount < 3) {
      throw new Error(`Expected colored provide badges in technique picker, got ${provideBadgeCount}`);
    }
    // Search by Chinese label "灼烧" (was previously raw `层:burn`)
    await page.fill('[data-gk-picker-dialog="true"] [data-pk-search]', "灼烧");
    await page.waitForFunction(() => {
      const items = document.querySelectorAll('[data-gk-picker-dialog="true"] .gk-pk-item');
      return items.length >= 1 && items.length < 18;
    }, { timeout: 5000 });
    // Clear search and switch to "全部" so screenshot shows units (with avatars/types/cost) + techniques + badges
    await page.fill('[data-gk-picker-dialog="true"] [data-pk-search]', "");
    await page.click('[data-gk-picker-dialog="true"] [data-pk-group="all"]');
    await page.waitForTimeout(150);
    const desktopFirstItemH = await page.evaluate(() => {
      const el = document.querySelector('[data-gk-picker-dialog="true"] .gk-pk-item');
      return el ? el.getBoundingClientRect().height : 0;
    });
    if (desktopFirstItemH < 48) {
      throw new Error(`Desktop picker item height collapsed: ${desktopFirstItemH}px`);
    }
    // Test keyboard navigation (ArrowDown + Escape)
    await page.keyboard.press("ArrowDown");
    if (shotDir) {
      await page.screenshot({ path: path.join(shotDir, "studio-picker-desktop.png"), fullPage: false });
    }
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => !document.querySelector('[data-gk-picker-dialog="true"]'), { timeout: 5000 });

    // 1B. Preset switching via custom picker + missing-link one-click completion
    await selectFromPickerField(page, "#st-build-preset-picker", "missing_wall_demo");
    await page.waitForFunction(
      () => !document.getElementById("st-missing-fixers").hidden && document.querySelectorAll("[data-add-candidate]").length > 0,
      { timeout: 10000 },
    );
    const beforeSlots = await page.locator("#st-roster-slots .st-roster-slot.filled").count();
    await page.locator("[data-add-candidate]").first().click();
    await page.waitForFunction(
      (prev) => {
        const filled = document.querySelectorAll("#st-roster-slots .st-roster-slot.filled").length;
        const extras = document.querySelectorAll("#st-extras-strip .st-extra-pill").length;
        return filled + extras > prev;
      },
      beforeSlots,
      { timeout: 10000 },
    );

    // Restore 6-unit wall_slam_6 preset
    await selectFromPickerField(page, "#st-build-preset-picker", "wall_slam_6");
    await page.waitForFunction(
      () =>
        document.querySelectorAll("#st-roster-slots .st-roster-slot.filled").length === 6 &&
        document.querySelectorAll("#st-graph-svg-wrap .st-graph-edge").length > 0 &&
        !document.getElementById("st-feas-box").classList.contains("is-unrealistic"),
      { timeout: 15000 },
    );

    // 1C. Feasibility (成型难度): click All-3★ stress test -> red unrealistic alert + bottleneck attribution
    await page.click("#st-stars-all3");
    await page.waitForFunction(
      () => {
        const box = document.getElementById("st-feas-box");
        const bns = document.querySelectorAll("#st-feas-bottlenecks .st-bn-row");
        return box && box.classList.contains("is-unrealistic") && bns.length >= 4;
      },
      { timeout: 15000 },
    );
    const all3Summary = await page.locator("#st-feas-summary").textContent();
    if (!all3Summary || (!all3Summary.includes("不现实") && !all3Summary.includes("极难"))) {
      throw new Error("Expected unrealistic summary for all-3★ build, got: " + all3Summary);
    }
    if (shotDir) {
      await page.locator("#st-feas-box").scrollIntoViewIfNeeded();
      await page.waitForTimeout(150);
      await page.screenshot({ path: path.join(shotDir, "studio-feasibility-all3.png"), fullPage: false });
    }

    // Switch back to recommended realistic stars
    await page.click("#st-stars-recommended");
    await page.waitForFunction(
      () => !document.getElementById("st-feas-box").classList.contains("is-unrealistic"),
      { timeout: 15000 },
    );

    // 1D. Progressive 3-Stage Planner (渐进构筑): tabs, priority picks, editable stage & stage graph
    await page.click('[data-stage-tab="mid"]');
    await page.waitForFunction(
      () => {
        const prio = document.querySelectorAll("#st-stage-detail .st-priority-card");
        const svg = document.querySelector("#st-stage-detail .st-graph-svg");
        return prio.length >= 2 && Boolean(svg);
      },
      { timeout: 10000 },
    );
    // Edit a star inside mid stage -> marks stage as edited (`重置自动建议` appears) -> reset back
    await page.locator('#st-stage-detail .st-star-btn[data-star-val="3"]').first().click();
    await page.waitForSelector("#st-stage-reset-btn", { timeout: 10000 });
    await page.click("#st-stage-reset-btn");
    await page.waitForFunction(() => !document.getElementById("st-stage-reset-btn"), { timeout: 10000 });

    // 1E. Async Strength Simulation (强度模拟) + 3-stage curve + click-to-replay modal
    await page.click('[data-sim-count="12"]');
    const simStartMs = Date.now();
    await page.click("#st-sim-run");
    await page.waitForFunction(
      () => {
        const curve = document.querySelector("#st-sim-results .st-sim-curve-svg");
        const matches = document.querySelectorAll("#st-sim-results .st-match-row");
        const btn = document.getElementById("st-sim-run");
        return Boolean(curve) && matches.length === 12 && btn && !btn.disabled;
      },
      { timeout: 30000 },
    );
    const simElapsedMs = Date.now() - simStartMs;
    if (simElapsedMs > 30000) {
      throw new Error(`Strength simulation took too long: ${simElapsedMs}ms`);
    }
    // Click first match's `▶ 看回放` -> opens unified modal -> BattleRenderer paints pixels!
    await page.locator('#st-sim-results [data-replay-match]').first().click();
    await page.waitForFunction(
      () => {
        const sheet = document.querySelector('[data-gk-sheet="true"]');
        const playBtn = document.getElementById("st-mr-play");
        return Boolean(sheet) && playBtn && !playBtn.disabled;
      },
      { timeout: 20000 },
    );
    await page.waitForTimeout(500);
    const replayModalPainted = await canvasHasNonUniformPixels(page, "#st-modal-replay-canvas");
    if (!replayModalPainted) {
      throw new Error("Strength sim replay modal canvas did not paint pixels");
    }
    if (shotDir) {
      await page.screenshot({ path: path.join(shotDir, "studio-replay-modal.png"), fullPage: false });
    }
    await page.click('[data-gk-sheet="true"] [data-gk-close]');
    await page.waitForFunction(() => !document.querySelector('[data-gk-sheet="true"]'), { timeout: 5000 });

    // 1F. Phase 1–3 regression checks: remove condition, FX picker modal, postMessage, Target Range 6v6, edge filter, export, proposals
    await page.locator("#st-cond-list button.danger").first().click();
    await page.waitForFunction(() => !document.getElementById("st-cond-empty").hidden);
    const editedText = await page.locator("#st-card-text").textContent();
    if (editedText.includes("被挡住")) {
      throw new Error("Card text did not update after removing condition: " + editedText);
    }

    await page.waitForFunction(() => {
      const img = document.querySelector("#st-eff-list .st-fx-thumb-img");
      return img && img.complete && img.naturalWidth > 0;
    }, { timeout: 15000 });

    await page.locator("#st-eff-list .st-fx-pick-btn").nth(1).click();
    await page.waitForFunction(() => {
      const sheet = document.querySelector('[data-gk-sheet="true"]');
      if (!sheet) return false;
      const imgs = [...document.querySelectorAll("#st-fxp-grid img")];
      return imgs.length >= 6 && imgs.slice(0, 4).every((im) => im.complete && im.naturalWidth > 0);
    }, { timeout: 15000 });
    if (shotDir) {
      await page.screenshot({ path: path.join(shotDir, "studio-fx-picker-modal.png"), fullPage: false });
    }
    await page.locator('#st-fxp-grid [data-pick-fx="cat.execute"]').click();
    await page.waitForFunction(() => !document.querySelector('[data-gk-sheet="true"]'), { timeout: 5000 });

    await page.evaluate(() => {
      window.postMessage({ type: "game-kit:fx-selected", recipeId: "cat.control", slot: "0" }, "*");
    });
    await page.waitForFunction(() => {
      const inputs = document.querySelectorAll("#st-eff-list .st-fx-row input");
      return inputs[0]?.value === "cat.control" && inputs[1]?.value === "cat.execute";
    }, { timeout: 5000 });

    await selectFromPickerField(page, "#st-opponent-picker", "preset:wall_clash");
    await page.click("#st-run");
    await page.waitForFunction(() => {
      const btn = document.getElementById("st-play");
      return btn && !btn.disabled && document.getElementById("st-empty-var").hidden;
    }, { timeout: 25000 });
    await page.waitForTimeout(500);

    const basePainted = await canvasHasNonUniformPixels(page, "#st-canvas-base");
    const varPainted = await canvasHasNonUniformPixels(page, "#st-canvas-var");
    if (!basePainted || !varPainted) {
      throw new Error(`Canvas did not render pixels: base=${basePainted} var=${varPainted}`);
    }

    await page.locator("#st-graph-svg-wrap .st-graph-edge").first().click({ force: true });
    await page.waitForFunction(() => !document.getElementById("st-edge-filter-bar").hidden, { timeout: 5000 });
    await page.click("#st-edge-filter-clear");
    await page.waitForFunction(() => document.getElementById("st-edge-filter-bar").hidden, { timeout: 5000 });

    await page.locator('[data-trace-side="split"]').click();
    await page.waitForTimeout(150);

    const desktopOverflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    if (desktopOverflow > 2) {
      throw new Error(`Desktop horizontal overflow: ${desktopOverflow}px`);
    }
    if (shotDir) {
      await page.screenshot({ path: path.join(shotDir, "studio-desktop-1440.png"), fullPage: true });
    }

    // Export JSON modal (via unified StudioModal)
    await page.click("#st-export-btn");
    await page.waitForSelector('[data-gk-sheet="true"] .st-code', { timeout: 5000 });
    const modalText = await page.locator('[data-gk-sheet="true"] .gk-sheet-body').textContent();
    if (!modalText.includes("effect_spec") || !modalText.includes("cat.control")) {
      throw new Error("Export modal missing expected spec content");
    }
    await page.click('[data-gk-sheet="true"] [data-gk-close]');
    await page.waitForFunction(() => !document.querySelector('[data-gk-sheet="true"]'), { timeout: 5000 });

    // Proposal workflow blocks playtest & updates text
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

    // ====================================================================== 2. Mobile 390x844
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
      const trig = document.querySelector("#st-spec-picker .gk-picker-trigger");
      const kpis = document.querySelectorAll("#st-feas-kpis .st-feas-kpi");
      const stages = document.querySelectorAll("#st-stage-tabs .st-stage-tab");
      return Boolean(trig) && kpis.length === 4 && stages.length === 3;
    }, { timeout: 20000 });

    const mobileSelects = await mPage.evaluate(() => document.querySelectorAll("select").length);
    if (mobileSelects !== 0) {
      throw new Error(`Expected 0 native <select> on mobile, found ${mobileSelects}`);
    }

    // Open Pool Picker on mobile -> assert bottom drawer snapped to bottom edge + handle visible
    await mPage.locator("#st-pool-open-btn").scrollIntoViewIfNeeded();
    await mPage.click("#st-pool-open-btn");
    await mPage.waitForSelector('[data-gk-picker-dialog="true"] .gk-sheet-panel', { timeout: 5000 });
    await mPage.waitForFunction(() => {
      const panel = document.querySelector('[data-gk-picker-dialog="true"] .gk-sheet-panel');
      if (!panel) return false;
      return Math.abs(window.innerHeight - panel.getBoundingClientRect().bottom) <= 2;
    }, { timeout: 3000 });
    const mobileDrawerInfo = await mPage.evaluate(() => {
      const panel = document.querySelector('[data-gk-picker-dialog="true"] .gk-sheet-panel');
      const handle = document.querySelector('[data-gk-picker-dialog="true"] .gk-sheet-handle');
      const firstItem = document.querySelector('[data-gk-picker-dialog="true"] .gk-pk-item');
      const rect = panel.getBoundingClientRect();
      return {
        bottomGap: Math.abs(window.innerHeight - rect.bottom),
        width: rect.width,
        handleVisible: handle ? getComputedStyle(handle).display !== "none" : false,
        firstItemHeight: firstItem ? firstItem.getBoundingClientRect().height : 0,
        hasRawBurn: panel.textContent.includes("层:burn"),
      };
    });
    if (
      mobileDrawerInfo.bottomGap > 2 ||
      !mobileDrawerInfo.handleVisible ||
      mobileDrawerInfo.firstItemHeight < 48 ||
      mobileDrawerInfo.hasRawBurn
    ) {
      throw new Error("Mobile bottom drawer check failed: " + JSON.stringify(mobileDrawerInfo));
    }
    if (shotDir) {
      await mPage.screenshot({ path: path.join(shotDir, "studio-picker-mobile-drawer.png"), fullPage: false });
    }
    await mPage.click('[data-gk-picker-dialog="true"] [data-gk-close]');
    await mPage.waitForFunction(() => !document.querySelector('[data-gk-picker-dialog="true"]'), { timeout: 5000 });

    // Mobile P0-2 check: open unit-level technique slot on phone, verify disabled reason & assign without clipping/overflow
    await mPage.waitForTimeout(300);
    await mPage.locator("#st-roster-slots").scrollIntoViewIfNeeded();
    await mPage.locator('#st-roster-slots [data-unit-tech="unit:68"]').click();
    await mPage.waitForSelector('[data-gk-picker-dialog="true"] .gk-pk-item', { timeout: 5000 });
    const mobileTechCheck = await mPage.evaluate(() => {
      const dlg = document.querySelector('[data-gk-picker-dialog="true"]');
      const disabledNotes = dlg.querySelectorAll(".gk-pk-item.is-disabled .gk-pk-disabled-note").length;
      const roar = dlg.querySelector('[data-pk-value="roar"]');
      return { disabledNotes, roarEnabled: Boolean(roar) && !roar.classList.contains("is-disabled") };
    });
    if (!mobileTechCheck.roarEnabled || mobileTechCheck.disabledNotes < 3) {
      throw new Error("Mobile unit technique picker check failed: " + JSON.stringify(mobileTechCheck));
    }
    await mPage.locator('[data-gk-picker-dialog="true"] [data-pk-value="roar"]').click();
    await mPage.waitForFunction(() => !document.querySelector('[data-gk-picker-dialog="true"]'), { timeout: 5000 });
    if (shotDir) {
      await mPage.locator("#st-roster-slots").scrollIntoViewIfNeeded();
      await mPage.waitForTimeout(150);
      await mPage.screenshot({ path: path.join(shotDir, "p0-mobile-loadout-390.png"), fullPage: false });
    }

    // Remove condition and run target-range playtest on phone
    await mPage.locator("#st-cond-list button.danger").first().click();
    await mPage.click("#st-run");
    await mPage.waitForFunction(() => {
      const btn = document.getElementById("st-play");
      return btn && !btn.disabled && document.getElementById("st-empty-var").hidden;
    }, { timeout: 25000 });
    await mPage.waitForTimeout(500);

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
    console.log(`OK build_studio E2E (desktop 1440 + mobile 390, 0 <select>, sim=${simElapsedMs}ms, overflow=0)`);
  } finally {
    await browser.close();
  }
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
