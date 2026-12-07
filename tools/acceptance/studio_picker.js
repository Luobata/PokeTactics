/* Vendored from game-kit/tools/studio/picker.ts v0.3.0 (147b52d) */
"use strict";
(() => {
  var __defProp = Object.defineProperty;
  var __export = (target, all) => {
    for (var name in all)
      __defProp(target, name, { get: all[name], enumerable: true });
  };

  // ../game-kit/tools/studio/picker.ts
  var picker_exports = {};
  __export(picker_exports, {
    PICKER_REVIEW_STATUS_META: () => PICKER_REVIEW_STATUS_META,
    PICKER_REVIEW_STATUS_ORDER: () => PICKER_REVIEW_STATUS_ORDER,
    STUDIO_PICKER_VERSION: () => STUDIO_PICKER_VERSION,
    bindHorizontalSwipe: () => bindHorizontalSwipe,
    cyclePickerReviewStatus: () => cyclePickerReviewStatus,
    filterPickerItems: () => filterPickerItems,
    groupPickerItems: () => groupPickerItems,
    mountStudioPersistentList: () => mountStudioPersistentList,
    mountStudioPickerField: () => mountStudioPickerField,
    openStudioModal: () => openStudioModal,
    openStudioPicker: () => openStudioPicker,
    resolvePickerTokenLabel: () => resolvePickerTokenLabel,
    scorePickerItem: () => scorePickerItem
  });
  var STUDIO_PICKER_VERSION = "0.3.0";
  var PICKER_REVIEW_STATUS_ORDER = [
    "unseen",
    "configured",
    "verified",
    "issue"
  ];
  var PICKER_REVIEW_STATUS_META = {
    unseen: { label: "\u672A\u770B", glyph: "\xB7", tone: "neutral" },
    configured: { label: "\u5DF2\u914D", glyph: "\u25D0", tone: "warn" },
    verified: { label: "\u5DF2\u9A8C", glyph: "\u2713", tone: "ok" },
    issue: { label: "\u6709\u95EE\u9898", glyph: "!", tone: "error" }
  };
  function cyclePickerReviewStatus(current) {
    const idx = PICKER_REVIEW_STATUS_ORDER.indexOf(current ?? "unseen");
    return PICKER_REVIEW_STATUS_ORDER[(idx + 1) % PICKER_REVIEW_STATUS_ORDER.length] ?? "unseen";
  }
  function esc(v) {
    return String(v ?? "").replace(/[&<>"']/g, (c) => {
      const map = {
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;"
      };
      return map[c] ?? c;
    });
  }
  function resolvePickerTokenLabel(token, tokenMap) {
    const raw = String(token ?? "").trim();
    if (!raw) return { label: "", rare: false };
    const direct = tokenMap?.[raw];
    if (direct?.label) {
      return {
        label: direct.label,
        color: direct.color,
        rare: Boolean(direct.rare)
      };
    }
    const alts = raw.split("|").map((s) => s.trim()).filter(Boolean);
    if (alts.length > 1) {
      let color;
      let rare = false;
      const labels = alts.map((alt) => {
        const hit = tokenMap?.[alt];
        if (!color && hit?.color) color = hit.color;
        if (hit?.rare) rare = true;
        return hit?.label ?? alt.replace(/^[^:]+:/, "");
      });
      return { label: labels.join(" / "), color, rare };
    }
    return {
      label: raw.replace(/^层:/, ""),
      color: direct?.color,
      rare: Boolean(direct?.rare)
    };
  }
  function scorePickerItem(item, terms, options = {}) {
    if (!terms.length) return 1;
    const allowLowSingle = options.allowLowWeightSingleChar ?? false;
    const label = item.label.toLowerCase();
    const typeTexts = (item.typeBadges ?? []).map((b) => b.text.toLowerCase());
    const costText = (item.costLabel ?? "").toLowerCase();
    const subtitle = (item.subtitle ?? "").toLowerCase();
    const primaryExtra = (item.primarySearch ?? "").toLowerCase();
    const mediumParts = [
      item.group.toLowerCase(),
      (item.groupLabel ?? "").toLowerCase(),
      (item.secondarySearch ?? "").toLowerCase(),
      ...(item.provides ?? []).map((b) => b.text.toLowerCase()),
      ...(item.needs ?? []).map((b) => b.text.toLowerCase()),
      ...(item.metaBadges ?? []).map((b) => b.text.toLowerCase())
    ].filter(Boolean);
    const lowText = `${item.searchText ?? ""} ${item.value}`.toLowerCase();
    let totalScore = 0;
    for (const term of terms) {
      let termScore = 0;
      if (label === term) {
        termScore = Math.max(termScore, 200);
      } else if (label.startsWith(term)) {
        termScore = Math.max(termScore, 155);
      } else if (label.includes(term)) {
        termScore = Math.max(termScore, 120);
      }
      for (const tt of typeTexts) {
        if (tt === term) termScore = Math.max(termScore, 145);
        else if (tt.includes(term)) termScore = Math.max(termScore, 100);
      }
      if (costText && (costText === term || costText.includes(term))) {
        termScore = Math.max(termScore, 95);
      }
      if (subtitle && subtitle.includes(term)) {
        termScore = Math.max(termScore, 85);
      }
      if (primaryExtra && primaryExtra.includes(term)) {
        termScore = Math.max(termScore, 80);
      }
      if (termScore === 0) {
        for (const mp of mediumParts) {
          if (mp === term) {
            termScore = Math.max(termScore, 55);
            break;
          }
          if (mp.includes(term)) {
            termScore = Math.max(termScore, 45);
          }
        }
      }
      if (termScore === 0 && (term.length >= 2 || allowLowSingle)) {
        if (lowText.includes(term)) {
          termScore = 15;
        }
      }
      if (termScore === 0) return 0;
      totalScore += termScore;
    }
    return totalScore;
  }
  function filterPickerItems(items, query, activeGroup = "all") {
    const terms = String(query ?? "").trim().toLowerCase().split(/\s+/).filter(Boolean);
    const groupFiltered = items.filter(
      (item) => !activeGroup || activeGroup === "all" || item.group === activeGroup
    );
    if (!terms.length) return groupFiltered;
    const rankWith = (allowLowSingle) => {
      const scored = [];
      for (let i = 0; i < groupFiltered.length; i++) {
        const item = groupFiltered[i];
        const score = scorePickerItem(item, terms, { allowLowWeightSingleChar: allowLowSingle });
        if (score > 0) scored.push({ item, score, idx: i });
      }
      scored.sort((a, b) => b.score !== a.score ? b.score - a.score : a.idx - b.idx);
      return scored.map((s) => s.item);
    };
    const strict = rankWith(false);
    if (strict.length > 0 || terms.every((t) => t.length >= 2)) {
      return strict;
    }
    return rankWith(true);
  }
  function groupPickerItems(items) {
    const map = /* @__PURE__ */ new Map();
    for (const item of items) {
      const key = item.group || "default";
      let sec = map.get(key);
      if (!sec) {
        sec = {
          group: key,
          groupLabel: item.groupLabel || key,
          items: []
        };
        map.set(key, sec);
      }
      sec.items.push(item);
    }
    return Array.from(map.values());
  }
  function renderBadgeHtml(badge, prefix = "") {
    const tone = badge.tone ?? "neutral";
    const styles = [];
    if (badge.color) styles.push(`--gk-badge-accent:${esc(badge.color)}`);
    if (badge.bg) styles.push(`background:${esc(badge.bg)}`);
    const styleAttr = styles.length ? ` style="${styles.join(";")}"` : "";
    const dot = badge.color ? `<span class="gk-pk-dot" style="background:${esc(badge.color)}" aria-hidden="true"></span>` : "";
    return `<span class="gk-pk-badge tone-${esc(tone)}"${styleAttr}>${dot}${prefix ? `<em class="gk-pk-badge-prefix">${esc(prefix)}</em>` : ""}${esc(badge.text)}</span>`;
  }
  function renderAvatarHtml(item, size) {
    const cls = size === "sm" ? "gk-pk-avatar sm" : "gk-pk-avatar";
    if (item.avatarUrl) {
      const pix = item.pixelAvatar === false ? "" : " is-pixel";
      return `<span class="${cls}" style="--gk-pk-accent:${esc(item.accentColor || "#4e714f")}">
      <img class="${pix}" src="${esc(item.avatarUrl)}" alt="" loading="lazy">
    </span>`;
    }
    const glyph = item.iconText || item.label.slice(0, 1) || "\u2022";
    return `<span class="${cls} is-icon" style="--gk-pk-accent:${esc(item.accentColor || "#4e714f")}" aria-hidden="true">${esc(glyph)}</span>`;
  }
  function isMobileViewport() {
    if (typeof window === "undefined") return false;
    return window.innerWidth <= 640;
  }
  function openStudioModal(options) {
    const backdrop = document.createElement("div");
    backdrop.className = `gk-sheet-backdrop size-${options.size ?? "md"}`;
    backdrop.setAttribute("role", "dialog");
    backdrop.setAttribute("aria-modal", "true");
    backdrop.dataset.gkSheet = "true";
    const titleId = `gk-sheet-title-${Math.random().toString(36).slice(2, 9)}`;
    backdrop.setAttribute("aria-labelledby", titleId);
    backdrop.innerHTML = `<div class="gk-sheet-panel">
    <div class="gk-sheet-handle" aria-hidden="true"><span></span></div>
    <header class="gk-sheet-head">
      <div class="gk-sheet-head-text">
        <h3 id="${titleId}" class="gk-sheet-title">${esc(options.title)}</h3>
        ${options.subtitle ? `<p class="gk-sheet-sub">${esc(options.subtitle)}</p>` : ""}
      </div>
      <button type="button" class="gk-sheet-close" data-gk-close aria-label="\u5173\u95ED\u5F39\u7A97">\xD7</button>
    </header>
    <div class="gk-sheet-body"></div>
  </div>`;
    const body = backdrop.querySelector(".gk-sheet-body");
    let closed = false;
    const onKeyDown = (ev) => {
      if (ev.key === "Escape") {
        ev.preventDefault();
        ev.stopPropagation();
        close();
      }
    };
    const close = () => {
      if (closed) return;
      closed = true;
      document.removeEventListener("keydown", onKeyDown, true);
      backdrop.remove();
      options.onClose?.();
      if (options.triggerEl && typeof options.triggerEl.focus === "function") {
        options.triggerEl.focus();
      }
    };
    backdrop.querySelector("[data-gk-close]")?.addEventListener("click", close);
    backdrop.addEventListener("click", (ev) => {
      if (ev.target === backdrop) close();
    });
    document.addEventListener("keydown", onKeyDown, true);
    document.body.appendChild(backdrop);
    options.renderBody(body, close);
    return { close, element: backdrop, body };
  }
  function openStudioPicker(options) {
    let allItems = [...options.items];
    let selectedSet = new Set(
      options.selectedValues ? options.selectedValues : options.value ? [options.value] : []
    );
    let activeGroup = options.initialGroup ?? "all";
    let query = "";
    let activeIndex = 0;
    let visibleFlat = [];
    const backdrop = document.createElement("div");
    backdrop.className = "gk-sheet-backdrop gk-picker-backdrop size-md";
    backdrop.setAttribute("role", "dialog");
    backdrop.setAttribute("aria-modal", "true");
    backdrop.dataset.gkPickerDialog = "true";
    const titleId = `gk-pk-title-${Math.random().toString(36).slice(2, 9)}`;
    const listboxId = `gk-pk-list-${Math.random().toString(36).slice(2, 9)}`;
    backdrop.setAttribute("aria-labelledby", titleId);
    const showSearch = options.showSearch !== false;
    backdrop.innerHTML = `<div class="gk-sheet-panel gk-picker-panel">
    <div class="gk-sheet-handle" aria-hidden="true"><span></span></div>
    <header class="gk-sheet-head">
      <div class="gk-sheet-head-text">
        <h3 id="${titleId}" class="gk-sheet-title">${esc(options.title)}</h3>
        ${options.subtitle ? `<p class="gk-sheet-sub">${esc(options.subtitle)}</p>` : ""}
      </div>
      <button type="button" class="gk-sheet-close" data-gk-close aria-label="\u5173\u95ED\u9009\u62E9\u5668">\xD7</button>
    </header>
    <div class="gk-pk-toolbar">
      ${showSearch ? `<div class="gk-pk-search-wrap">
              <span class="gk-pk-search-ico" aria-hidden="true">\u2315</span>
              <input type="search" class="gk-pk-search" data-pk-search autocomplete="off"
                placeholder="${esc(options.placeholder ?? "\u641C\u7D22\u540D\u79F0\u3001\u7C7B\u522B\u6216\u6807\u7B7E\u2026")}"
                aria-label="\u641C\u7D22\u9009\u9879" aria-controls="${listboxId}">
              <button type="button" class="gk-pk-clear" data-pk-clear hidden aria-label="\u6E05\u7A7A\u641C\u7D22">\xD7</button>
            </div>` : ""}
      <div class="gk-pk-tabs" data-pk-tabs role="tablist" aria-label="\u5206\u7EC4\u7B5B\u9009" hidden></div>
    </div>
    <div class="gk-pk-list" id="${listboxId}" data-pk-list role="listbox" aria-label="${esc(options.title)}"></div>
    <footer class="gk-pk-footer">
      <span class="gk-pk-count" data-pk-count></span>
      <span class="gk-pk-kbd-hint">\u2191\u2193 \u5207\u6362 \xB7 Enter \u786E\u8BA4 \xB7 Esc \u5173\u95ED</span>
    </footer>
  </div>`;
    const searchInput = backdrop.querySelector("[data-pk-search]");
    const clearBtn = backdrop.querySelector("[data-pk-clear]");
    const tabsEl = backdrop.querySelector("[data-pk-tabs]");
    const listEl = backdrop.querySelector("[data-pk-list]");
    const countEl = backdrop.querySelector("[data-pk-count]");
    let closed = false;
    const renderGroupTabs = () => {
      const groups = groupPickerItems(allItems);
      const shouldShow = options.showGroupTabs !== false && groups.length >= 2;
      tabsEl.hidden = !shouldShow;
      if (!shouldShow) return;
      const tabsHtml = [
        `<button type="button" role="tab" class="gk-pk-tab${activeGroup === "all" ? " is-active" : ""}" aria-selected="${activeGroup === "all"}" data-pk-group="all">\u5168\u90E8 <em>${allItems.length}</em></button>`,
        ...groups.map(
          (g) => `<button type="button" role="tab" class="gk-pk-tab${activeGroup === g.group ? " is-active" : ""}" aria-selected="${activeGroup === g.group}" data-pk-group="${esc(g.group)}">${esc(g.groupLabel)} <em>${g.items.length}</em></button>`
        )
      ];
      tabsEl.innerHTML = tabsHtml.join("");
    };
    const syncActiveRow = (scrollIntoView = false) => {
      const rows = listEl.querySelectorAll("[data-pk-idx]");
      rows.forEach((row) => {
        const idx = Number(row.dataset.pkIdx);
        const isAct = idx === activeIndex;
        row.classList.toggle("is-active", isAct);
        if (isAct && scrollIntoView) {
          row.scrollIntoView({ block: "nearest" });
        }
      });
    };
    const renderList = () => {
      const filtered = filterPickerItems(allItems, query, activeGroup);
      const sections = groupPickerItems(filtered);
      visibleFlat = [];
      sections.forEach((sec) => visibleFlat.push(...sec.items));
      if (visibleFlat.length === 0) {
        activeIndex = -1;
        listEl.innerHTML = `<div class="gk-pk-empty">${esc(options.emptyText ?? "\u6CA1\u6709\u627E\u5230\u5339\u914D\u9879\uFF0C\u8BD5\u8BD5\u5176\u4ED6\u5173\u952E\u8BCD")}</div>`;
        countEl.textContent = `0 / ${allItems.length} \u9879`;
        return;
      }
      const selIdx = visibleFlat.findIndex((it) => selectedSet.has(it.value) && !it.disabled);
      if (activeIndex < 0 || activeIndex >= visibleFlat.length) {
        activeIndex = selIdx >= 0 ? selIdx : 0;
      }
      let flatIdx = 0;
      const html = [];
      for (const sec of sections) {
        if (sections.length > 1 || activeGroup === "all") {
          html.push(
            `<div class="gk-pk-group-head"><span>${esc(sec.groupLabel)}</span><small>${sec.items.length}</small></div>`
          );
        }
        for (const item of sec.items) {
          const idx = flatIdx++;
          const isSel = selectedSet.has(item.value);
          const isAct = idx === activeIndex;
          const costHtml = item.costLabel ? `<span class="gk-pk-cost" data-cost-tier="${esc(item.costTier ?? 1)}">${esc(item.costLabel)}</span>` : "";
          const typesHtml = (item.typeBadges ?? []).map((b) => renderBadgeHtml({ ...b, tone: b.tone ?? "type" })).join("");
          const metaHtml = (item.metaBadges ?? []).map((b) => renderBadgeHtml(b)).join("");
          const provHtml = (item.provides ?? []).map((b) => renderBadgeHtml({ ...b, tone: b.tone ?? "provide" }, "\u4F9B")).join("");
          const needHtml = (item.needs ?? []).map((b) => renderBadgeHtml({ ...b, tone: b.tone ?? "need" }, "\u9700")).join("");
          const hasTags = Boolean(provHtml || needHtml);
          const rowCls = [
            "gk-pk-item",
            isSel ? "is-selected" : "",
            isAct ? "is-active" : "",
            item.inBuild ? "is-in-build" : "",
            item.disabled ? "is-disabled" : ""
          ].filter(Boolean).join(" ");
          const inBuildHtml = item.inBuild ? `<span class="gk-pk-inbuild">${esc(item.inBuildLabel ?? "\u5DF2\u5728\u6784\u7B51\u4E2D")}</span>` : "";
          html.push(`<button type="button" role="option"
          class="${rowCls}"
          aria-selected="${isSel}"
          data-pk-idx="${idx}"
          data-pk-value="${esc(item.value)}"
          ${item.disabled ? "disabled" : ""}
          style="--gk-pk-accent:${esc(item.accentColor || "#4e714f")}">
          <span class="gk-pk-bar" aria-hidden="true"></span>
          ${renderAvatarHtml(item, "md")}
          <span class="gk-pk-main">
            <span class="gk-pk-top">
              <strong class="gk-pk-label">${esc(item.label)}</strong>
              ${costHtml}
              ${typesHtml}
              ${metaHtml}
              ${inBuildHtml}
              ${isSel ? `<span class="gk-pk-check" aria-label="\u5DF2\u9009">\u2713</span>` : ""}
            </span>
            ${item.subtitle ? `<span class="gk-pk-sub">${esc(item.subtitle)}</span>` : ""}
            ${hasTags ? `<span class="gk-pk-tags">${provHtml}${needHtml}</span>` : ""}
            ${item.disabled && item.disabledReason ? `<span class="gk-pk-disabled-note">${esc(item.disabledReason)}</span>` : ""}
          </span>
        </button>`);
        }
      }
      listEl.innerHTML = html.join("");
      countEl.textContent = filtered.length === allItems.length ? `\u5171 ${allItems.length} \u9879` : `\u663E\u793A ${filtered.length} / ${allItems.length} \u9879`;
    };
    const confirmItem = (idx) => {
      const item = visibleFlat[idx];
      if (!item || item.disabled) return;
      if (options.keepOpenOnSelect) {
        selectedSet.add(item.value);
        options.onSelect(item.value, item);
        renderList();
      } else {
        close();
        options.onSelect(item.value, item);
      }
    };
    const moveActive = (delta) => {
      if (!visibleFlat.length) return;
      let next = activeIndex;
      for (let step = 0; step < visibleFlat.length; step++) {
        next = (next + delta + visibleFlat.length) % visibleFlat.length;
        if (!visibleFlat[next]?.disabled) {
          activeIndex = next;
          syncActiveRow(true);
          return;
        }
      }
    };
    const onKeyDown = (ev) => {
      if (ev.key === "Escape") {
        ev.preventDefault();
        ev.stopPropagation();
        close();
        return;
      }
      if (ev.key === "ArrowDown") {
        ev.preventDefault();
        moveActive(1);
      } else if (ev.key === "ArrowUp") {
        ev.preventDefault();
        moveActive(-1);
      } else if (ev.key === "Home") {
        ev.preventDefault();
        activeIndex = visibleFlat.findIndex((it) => !it.disabled);
        syncActiveRow(true);
      } else if (ev.key === "End") {
        ev.preventDefault();
        for (let i = visibleFlat.length - 1; i >= 0; i--) {
          if (!visibleFlat[i]?.disabled) {
            activeIndex = i;
            break;
          }
        }
        syncActiveRow(true);
      } else if (ev.key === "Enter") {
        const target = ev.target;
        if (target?.dataset.pkGroup) return;
        if (activeIndex >= 0 && activeIndex < visibleFlat.length) {
          ev.preventDefault();
          confirmItem(activeIndex);
        }
      }
    };
    const close = () => {
      if (closed) return;
      closed = true;
      document.removeEventListener("keydown", onKeyDown, true);
      backdrop.remove();
      options.onClose?.();
      if (options.triggerEl && typeof options.triggerEl.focus === "function") {
        options.triggerEl.focus();
      }
    };
    backdrop.querySelector("[data-gk-close]")?.addEventListener("click", close);
    backdrop.addEventListener("click", (ev) => {
      if (ev.target === backdrop) close();
    });
    if (searchInput) {
      searchInput.addEventListener("input", () => {
        query = searchInput.value;
        if (clearBtn) clearBtn.hidden = !query;
        activeIndex = 0;
        renderList();
      });
    }
    clearBtn?.addEventListener("click", () => {
      query = "";
      if (searchInput) {
        searchInput.value = "";
        searchInput.focus();
      }
      clearBtn.hidden = true;
      activeIndex = 0;
      renderList();
    });
    tabsEl.addEventListener("click", (ev) => {
      const tab = ev.target.closest("[data-pk-group]");
      if (!tab) return;
      activeGroup = tab.dataset.pkGroup ?? "all";
      activeIndex = 0;
      renderGroupTabs();
      renderList();
    });
    listEl.addEventListener("click", (ev) => {
      const row = ev.target.closest("[data-pk-idx]");
      if (!row) return;
      confirmItem(Number(row.dataset.pkIdx));
    });
    listEl.addEventListener("mousemove", (ev) => {
      const row = ev.target.closest("[data-pk-idx]");
      if (!row) return;
      const idx = Number(row.dataset.pkIdx);
      if (Number.isInteger(idx) && idx !== activeIndex) {
        activeIndex = idx;
        syncActiveRow(false);
      }
    });
    document.addEventListener("keydown", onKeyDown, true);
    document.body.appendChild(backdrop);
    renderGroupTabs();
    renderList();
    if (searchInput && !isMobileViewport()) {
      searchInput.focus();
    } else {
      const firstFocus = backdrop.querySelector("[data-pk-idx].is-active, [data-gk-close]");
      firstFocus?.focus();
    }
    return {
      close,
      element: backdrop,
      setItems(items, nextSelected) {
        allItems = [...items];
        if (nextSelected) selectedSet = new Set(nextSelected);
        renderGroupTabs();
        renderList();
      }
    };
  }
  function mountStudioPickerField(container, options) {
    let items = [...options.items];
    let currentValue = options.value ?? null;
    let disabled = Boolean(options.disabled);
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `gk-picker-trigger${options.compact ? " is-compact" : ""}`;
    btn.setAttribute("aria-haspopup", "listbox");
    btn.setAttribute("aria-expanded", "false");
    if (options.ariaLabel) btn.setAttribute("aria-label", options.ariaLabel);
    const renderTrigger = () => {
      const selected = items.find((it) => it.value === currentValue) ?? null;
      btn.disabled = disabled || items.length === 0;
      btn.dataset.value = currentValue ?? "";
      if (!selected) {
        btn.innerHTML = `<span class="gk-pk-trig-main">
        <span class="gk-pk-trig-placeholder">${esc(options.placeholder ?? "\u8BF7\u9009\u62E9\u2026")}</span>
      </span>
      <span class="gk-pk-caret" aria-hidden="true">\u25BE</span>`;
        return;
      }
      const costHtml = selected.costLabel ? `<span class="gk-pk-cost sm" data-cost-tier="${esc(selected.costTier ?? 1)}">${esc(selected.costLabel)}</span>` : "";
      const metaChip = selected.typeBadges?.[0] ? renderBadgeHtml({ ...selected.typeBadges[0], tone: selected.typeBadges[0].tone ?? "type" }) : selected.metaBadges?.[0] ? renderBadgeHtml(selected.metaBadges[0]) : "";
      btn.style.setProperty("--gk-pk-accent", selected.accentColor || "#4e714f");
      btn.innerHTML = `<span class="gk-pk-trig-accent" aria-hidden="true"></span>
      ${selected.avatarUrl || selected.iconText ? renderAvatarHtml(selected, "sm") : ""}
      <span class="gk-pk-trig-main">
        <span class="gk-pk-trig-title">${esc(selected.label)}</span>
        ${selected.subtitle && !options.compact ? `<span class="gk-pk-trig-sub">${esc(selected.subtitle)}</span>` : ""}
      </span>
      ${costHtml}
      ${metaChip}
      <span class="gk-pk-caret" aria-hidden="true">\u25BE</span>`;
    };
    const open = () => {
      if (btn.disabled) return;
      btn.setAttribute("aria-expanded", "true");
      openStudioPicker({
        title: options.title,
        subtitle: options.subtitle,
        items,
        value: currentValue,
        placeholder: options.searchPlaceholder ?? "\u641C\u7D22\u540D\u79F0\u3001\u5206\u7C7B\u6216\u6807\u7B7E\u2026",
        emptyText: options.emptyText,
        showGroupTabs: options.showGroupTabs,
        showSearch: options.showSearch,
        triggerEl: btn,
        onSelect: (val, item) => {
          currentValue = val;
          renderTrigger();
          options.onChange(val, item);
        },
        onClose: () => {
          btn.setAttribute("aria-expanded", "false");
        }
      });
    };
    btn.addEventListener("click", open);
    btn.addEventListener("keydown", (ev) => {
      if (ev.key === "ArrowDown" || ev.key === " ") {
        ev.preventDefault();
        open();
      }
    });
    container.replaceChildren(btn);
    renderTrigger();
    return {
      button: btn,
      getValue: () => currentValue,
      setValue: (val) => {
        currentValue = val;
        renderTrigger();
      },
      setItems: (nextItems, nextValue) => {
        items = [...nextItems];
        if (nextValue !== void 0) currentValue = nextValue;
        renderTrigger();
      },
      setDisabled: (nextDisabled) => {
        disabled = nextDisabled;
        renderTrigger();
      },
      open,
      destroy: () => {
        btn.remove();
      }
    };
  }
  function bindHorizontalSwipe(el, handlers) {
    const threshold = handlers.threshold ?? 48;
    let startX = 0;
    let startY = 0;
    let tracking = false;
    let touchActive = false;
    const finishGesture = (dx, dy, ev) => {
      if (handlers.shouldHandle && !handlers.shouldHandle(ev)) return;
      if (Math.abs(dx) >= threshold && Math.abs(dx) > Math.abs(dy) * 1.2) {
        if (dx < 0) handlers.onSwipeLeft();
        else handlers.onSwipeRight();
      }
    };
    const onTouchStart = (ev) => {
      const t = ev.touches[0];
      if (!t || ev.touches.length !== 1) return;
      if (handlers.shouldHandle && !handlers.shouldHandle(ev)) return;
      startX = t.clientX;
      startY = t.clientY;
      tracking = true;
      touchActive = true;
    };
    const onTouchEnd = (ev) => {
      if (!tracking) return;
      tracking = false;
      const t = ev.changedTouches[0];
      if (!t) return;
      finishGesture(t.clientX - startX, t.clientY - startY, ev);
    };
    let pActive = false;
    let pId = -1;
    let pStartX = 0;
    let pStartY = 0;
    const onPointerDown = (ev) => {
      if (touchActive || ev.pointerType === "mouse") return;
      if (handlers.shouldHandle && !handlers.shouldHandle(ev)) return;
      pActive = true;
      pId = ev.pointerId;
      pStartX = ev.clientX;
      pStartY = ev.clientY;
    };
    const onPointerUp = (ev) => {
      if (!pActive || ev.pointerId !== pId) return;
      pActive = false;
      finishGesture(ev.clientX - pStartX, ev.clientY - pStartY, ev);
    };
    const onPointerCancel = () => {
      pActive = false;
    };
    el.addEventListener("touchstart", onTouchStart, { passive: true });
    el.addEventListener("touchend", onTouchEnd, { passive: true });
    el.addEventListener("pointerdown", onPointerDown, { passive: true });
    el.addEventListener("pointerup", onPointerUp, { passive: true });
    el.addEventListener("pointercancel", onPointerCancel, { passive: true });
    return () => {
      el.removeEventListener("touchstart", onTouchStart);
      el.removeEventListener("touchend", onTouchEnd);
      el.removeEventListener("pointerdown", onPointerDown);
      el.removeEventListener("pointerup", onPointerUp);
      el.removeEventListener("pointercancel", onPointerCancel);
    };
  }
  function isEditableEventTarget(target) {
    if (!(target instanceof HTMLElement)) return false;
    const tag = target.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
    return target.isContentEditable;
  }
  function mountStudioPersistentList(container, options) {
    let allItems = [...options.items];
    let currentValue = options.value ?? null;
    let query = "";
    let activeGroup = options.initialGroup ?? "all";
    let activeGroupMode = options.initialGroupMode ?? options.groupModes?.[0]?.id ?? "";
    const filterValues = {};
    for (const f of options.filters ?? []) {
      filterValues[f.id] = f.defaultValue ?? "all";
    }
    let statusMap = { ...options.statusMap ?? {} };
    for (const item of allItems) {
      if (item.status && !statusMap[item.value]) {
        statusMap[item.value] = item.status;
      }
    }
    let visibleFlat = [];
    const swipeCleanups = [];
    const root = document.createElement("div");
    root.className = "gk-plist";
    root.dataset.gkPersistentList = "true";
    const showSearch = options.showSearch !== false;
    const showNav = options.showNavButtons !== false;
    const showStatus = options.showStatusBadges !== false;
    const showProgress = options.showProgress !== false;
    const listboxId = `gk-pl-list-${Math.random().toString(36).slice(2, 9)}`;
    root.innerHTML = `
    <div class="gk-pl-toolbar">
      ${showSearch ? `<div class="gk-pk-search-wrap gk-pl-search-wrap">
              <span class="gk-pk-search-ico" aria-hidden="true">\u2315</span>
              <input type="search" class="gk-pk-search gk-pl-search" data-pl-search autocomplete="off"
                placeholder="${esc(options.placeholder ?? "\u641C\u540D\u79F0\u3001\u5C5E\u6027\u3001\u8D39\u7528\u6216\u673A\u5236\u2026")}"
                aria-label="\u7B5B\u9009\u5217\u8868" aria-controls="${listboxId}">
              <button type="button" class="gk-pk-clear" data-pl-clear hidden aria-label="\u6E05\u7A7A\u641C\u7D22">\xD7</button>
            </div>` : ""}
      <div class="gk-pl-modes" data-pl-modes hidden></div>
      <div class="gk-pl-filters" data-pl-filters hidden></div>
      <div class="gk-pk-tabs gk-pl-tabs" data-pl-tabs role="tablist" aria-label="\u5206\u7EC4\u7B5B\u9009" hidden></div>
      ${showNav ? `<div class="gk-pl-nav">
              <button type="button" class="gk-pl-nav-btn" data-pl-prev aria-label="\u4E0A\u4E00\u9879">\u2190 \u4E0A\u4E00\u53EA</button>
              <span class="gk-pl-pos" data-pl-pos>0 / 0</span>
              <button type="button" class="gk-pl-nav-btn" data-pl-next aria-label="\u4E0B\u4E00\u9879">\u4E0B\u4E00\u53EA \u2192</button>
            </div>` : ""}
    </div>
    <div class="gk-pl-list" id="${listboxId}" data-pl-list role="listbox" aria-label="${esc(options.ariaLabel ?? "\u5B9D\u53EF\u68A6\u5E8F\u5217")}"></div>
    ${showProgress ? `<footer class="gk-pl-footer">
            <span class="gk-pl-progress" data-pl-progress>\u5DF2\u9A8C 0 / 0</span>
            <span class="gk-pl-kbd" aria-hidden="true">J/K \xB7 \u2191\u2193 \u5207\u89D2</span>
          </footer>` : ""}
  `;
    const searchInput = root.querySelector("[data-pl-search]");
    const clearBtn = root.querySelector("[data-pl-clear]");
    const modesEl = root.querySelector("[data-pl-modes]");
    const filtersEl = root.querySelector("[data-pl-filters]");
    const tabsEl = root.querySelector("[data-pl-tabs]");
    const listEl = root.querySelector("[data-pl-list]");
    const prevBtn = root.querySelector("[data-pl-prev]");
    const nextBtn = root.querySelector("[data-pl-next]");
    const posEl = root.querySelector("[data-pl-pos]");
    const progressEl = root.querySelector("[data-pl-progress]");
    const getItemStatus = (item) => statusMap[item.value] ?? item.status ?? "unseen";
    const activeModeObj = () => options.groupModes?.find((m) => m.id === activeGroupMode) ?? options.groupModes?.[0];
    const preparedItems = () => {
      const mode = activeModeObj();
      let list = allItems.map((item) => {
        if (!mode) return item;
        const g = mode.getGroup(item);
        return { ...item, group: g.group, groupLabel: g.groupLabel };
      });
      if (mode?.compare) {
        list = [...list].sort(mode.compare);
      }
      return list;
    };
    const applyFacetFilters = (items) => {
      const defs = options.filters ?? [];
      if (!defs.length) return items;
      return items.filter((item) => {
        for (const def of defs) {
          const wanted = filterValues[def.id];
          if (!wanted || wanted === "all") continue;
          if (def.id === "status") {
            if (getItemStatus(item) !== wanted) return false;
            continue;
          }
          const tags = item.filterTags?.[def.id] ?? [];
          if (!tags.includes(wanted)) return false;
        }
        return true;
      });
    };
    const renderModes = () => {
      const modes = options.groupModes ?? [];
      modesEl.hidden = modes.length < 2;
      if (modes.length < 2) return;
      modesEl.innerHTML = modes.map(
        (m) => `<button type="button" class="gk-pl-mode-btn${m.id === activeGroupMode ? " is-active" : ""}" data-pl-mode="${esc(m.id)}">${esc(m.label)}</button>`
      ).join("");
    };
    const renderFilters = () => {
      const defs = options.filters ?? [];
      filtersEl.hidden = defs.length === 0;
      if (!defs.length) return;
      const anyActive = defs.some((d) => filterValues[d.id] && filterValues[d.id] !== "all");
      const btns = defs.map((def) => {
        const cur = filterValues[def.id] ?? "all";
        const opt = def.options.find((o) => o.value === cur);
        const isAct = cur !== "all";
        const labelText = isAct ? `${def.label}:${opt?.label ?? cur}` : def.label;
        return `<button type="button" class="gk-pl-filter-btn${isAct ? " is-active" : ""}" data-pl-filter-open="${esc(def.id)}">${esc(labelText)} \u25BE</button>`;
      });
      if (anyActive) {
        btns.push(`<button type="button" class="gk-pl-filter-reset" data-pl-filter-reset>\u6E05\u7A7A\u7B5B\u9009</button>`);
      }
      filtersEl.innerHTML = btns.join("");
    };
    const renderGroupTabs = (itemsAfterFacets) => {
      const groups = groupPickerItems(itemsAfterFacets);
      const shouldShow = options.showGroupTabs !== false && groups.length >= 2;
      tabsEl.hidden = !shouldShow;
      if (!shouldShow) return;
      if (activeGroup !== "all" && !groups.some((g) => g.group === activeGroup)) {
        activeGroup = "all";
      }
      tabsEl.innerHTML = [
        `<button type="button" role="tab" class="gk-pk-tab${activeGroup === "all" ? " is-active" : ""}" aria-selected="${activeGroup === "all"}" data-pl-group="all">\u5168\u90E8 <em>${itemsAfterFacets.length}</em></button>`,
        ...groups.map(
          (g) => `<button type="button" role="tab" class="gk-pk-tab${activeGroup === g.group ? " is-active" : ""}" aria-selected="${activeGroup === g.group}" data-pl-group="${esc(g.group)}">${esc(g.groupLabel)} <em>${g.items.length}</em></button>`
        )
      ].join("");
    };
    const updateProgressAndPos = () => {
      const curIdx = visibleFlat.findIndex((it) => it.value === currentValue);
      if (posEl) {
        posEl.textContent = visibleFlat.length > 0 ? `${curIdx >= 0 ? curIdx + 1 : 0} / ${visibleFlat.length}` : "0 / 0";
      }
      if (prevBtn) prevBtn.disabled = visibleFlat.length <= 1;
      if (nextBtn) nextBtn.disabled = visibleFlat.length <= 1;
      if (progressEl) {
        let verified = 0;
        let configured = 0;
        let issues = 0;
        for (const it of allItems) {
          const st = getItemStatus(it);
          if (st === "verified") verified += 1;
          else if (st === "configured") configured += 1;
          else if (st === "issue") issues += 1;
        }
        const total = allItems.length;
        const done = verified + configured;
        const parts = [`\u8FDB\u5EA6 ${done}/${total}`, `\u5DF2\u9A8C ${verified}`];
        if (issues > 0) parts.push(`\u6709\u95EE\u9898 ${issues}`);
        progressEl.textContent = parts.join(" \xB7 ");
      }
    };
    const scrollActiveIntoView = () => {
      const activeRow = listEl.querySelector(".gk-pl-row.is-selected");
      activeRow?.scrollIntoView({ block: "nearest" });
    };
    const renderList = (opts = {}) => {
      const prepared = preparedItems();
      const faceted = applyFacetFilters(prepared);
      renderGroupTabs(faceted);
      const filtered = filterPickerItems(faceted, query, activeGroup);
      const sections = groupPickerItems(filtered);
      visibleFlat = [];
      sections.forEach((sec) => visibleFlat.push(...sec.items));
      if (visibleFlat.length === 0) {
        listEl.innerHTML = `<div class="gk-pk-empty">${esc(options.emptyText ?? "\u5F53\u524D\u7B5B\u9009\u4E0B\u6CA1\u6709\u5339\u914D\u9879")}</div>`;
        updateProgressAndPos();
        options.onVisibleChange?.(visibleFlat, allItems.length);
        return;
      }
      const html = [];
      for (const sec of sections) {
        if (sections.length > 1 || activeGroup === "all") {
          html.push(
            `<div class="gk-pk-group-head gk-pl-group-head"><span>${esc(sec.groupLabel)}</span><small>${sec.items.length}</small></div>`
          );
        }
        for (const item of sec.items) {
          const isSel = item.value === currentValue;
          const st = getItemStatus(item);
          const stMeta = PICKER_REVIEW_STATUS_META[st];
          const costHtml = item.costLabel ? `<span class="gk-pk-cost sm" data-cost-tier="${esc(item.costTier ?? 1)}">${esc(item.costLabel)}</span>` : "";
          const typeHtml = (item.typeBadges ?? []).slice(0, 2).map((b) => renderBadgeHtml({ ...b, tone: b.tone ?? "type" })).join("");
          const inBuildHtml = item.inBuild ? `<span class="gk-pk-inbuild sm">${esc(item.inBuildLabel ?? "\u5DF2\u5728\u6784\u7B51\u4E2D")}</span>` : "";
          const statusBtnHtml = showStatus ? `<button type="button" class="gk-pl-status-btn status-${esc(st)}" data-pl-status-btn="${esc(item.value)}" title="\u9A8C\u6536\u72B6\u6001\uFF1A${esc(stMeta.label)}\uFF08\u70B9\u51FB\u5207\u6362\uFF09" aria-label="${esc(item.label)}\u72B6\u6001\uFF1A${esc(stMeta.label)}"><span class="gk-pl-status-glyph" aria-hidden="true">${esc(stMeta.glyph)}</span><span class="gk-pl-status-txt">${esc(stMeta.label)}</span></button>` : "";
          html.push(`<div class="gk-pl-row${isSel ? " is-selected" : ""}${item.inBuild ? " is-in-build" : ""}" role="option" aria-selected="${isSel}" data-pl-value="${esc(item.value)}" style="--gk-pk-accent:${esc(item.accentColor || "#4e714f")}">
          <button type="button" class="gk-pl-row-main" data-pl-pick="${esc(item.value)}">
            <span class="gk-pk-bar" aria-hidden="true"></span>
            ${renderAvatarHtml(item, "sm")}
            <span class="gk-pl-row-text">
              <span class="gk-pl-row-top">
                <strong class="gk-pl-row-label">${esc(item.label)}</strong>
                ${costHtml}
                ${inBuildHtml}
              </span>
              <span class="gk-pl-row-sub">
                ${typeHtml}
                ${item.subtitle ? `<span class="gk-pl-sub-txt">${esc(item.subtitle)}</span>` : ""}
              </span>
            </span>
          </button>
          ${statusBtnHtml}
        </div>`);
        }
      }
      listEl.innerHTML = html.join("");
      updateProgressAndPos();
      if (opts.scroll) scrollActiveIntoView();
      options.onVisibleChange?.(visibleFlat, allItems.length);
    };
    const selectValue = (value, opts = {}) => {
      currentValue = value;
      const item = visibleFlat.find((it) => it.value === value) ?? allItems.find((it) => it.value === value) ?? null;
      const rows = listEl.querySelectorAll("[data-pl-value]");
      rows.forEach((row) => {
        const isSel = row.dataset.plValue === currentValue;
        row.classList.toggle("is-selected", isSel);
        row.setAttribute("aria-selected", String(isSel));
      });
      updateProgressAndPos();
      if (opts.scroll) scrollActiveIntoView();
      if (opts.notify && item) {
        options.onSelect(item.value, item);
      }
      return item;
    };
    const stepBy = (delta) => {
      if (!visibleFlat.length) return null;
      const curIdx = visibleFlat.findIndex((it) => it.value === currentValue);
      let nextIdx;
      if (curIdx < 0) {
        nextIdx = delta >= 0 ? 0 : visibleFlat.length - 1;
      } else {
        nextIdx = (curIdx + delta + visibleFlat.length) % visibleFlat.length;
      }
      const target = visibleFlat[nextIdx];
      return selectValue(target.value, { scroll: true, notify: true });
    };
    const setStatus = (value, status, notify = true) => {
      statusMap = { ...statusMap, [value]: status };
      if (filterValues.status && filterValues.status !== "all") {
        renderList();
      } else {
        const btn = listEl.querySelector(`[data-pl-status-btn="${CSS.escape(value)}"]`);
        if (btn) {
          const meta = PICKER_REVIEW_STATUS_META[status];
          btn.className = `gk-pl-status-btn status-${status}`;
          btn.title = `\u9A8C\u6536\u72B6\u6001\uFF1A${meta.label}\uFF08\u70B9\u51FB\u5207\u6362\uFF09`;
          const glyphEl = btn.querySelector(".gk-pl-status-glyph");
          const txtEl = btn.querySelector(".gk-pl-status-txt");
          if (glyphEl) glyphEl.textContent = meta.glyph;
          if (txtEl) txtEl.textContent = meta.label;
        }
        updateProgressAndPos();
      }
      if (notify) {
        options.onStatusChange?.(value, status, { ...statusMap });
      }
    };
    searchInput?.addEventListener("input", () => {
      query = searchInput.value;
      if (clearBtn) clearBtn.hidden = !query;
      renderList();
    });
    clearBtn?.addEventListener("click", () => {
      query = "";
      if (searchInput) {
        searchInput.value = "";
        searchInput.focus();
      }
      clearBtn.hidden = true;
      renderList();
    });
    modesEl.addEventListener("click", (ev) => {
      const btn = ev.target.closest("[data-pl-mode]");
      if (!btn?.dataset.plMode) return;
      activeGroupMode = btn.dataset.plMode;
      activeGroup = "all";
      renderModes();
      renderList({ scroll: true });
    });
    filtersEl.addEventListener("click", (ev) => {
      const resetBtn = ev.target.closest("[data-pl-filter-reset]");
      if (resetBtn) {
        for (const def2 of options.filters ?? []) {
          filterValues[def2.id] = "all";
        }
        renderFilters();
        renderList({ scroll: true });
        return;
      }
      const openBtn = ev.target.closest("[data-pl-filter-open]");
      if (!openBtn?.dataset.plFilterOpen) return;
      const def = (options.filters ?? []).find((d) => d.id === openBtn.dataset.plFilterOpen);
      if (!def) return;
      openStudioPicker({
        title: `\u6309${def.label}\u7B5B\u9009`,
        items: def.options.map((o) => ({
          value: o.value,
          label: o.label,
          group: "filter",
          groupLabel: def.label
        })),
        value: filterValues[def.id] ?? "all",
        showGroupTabs: false,
        showSearch: def.options.length > 8,
        triggerEl: openBtn,
        onSelect: (val) => {
          filterValues[def.id] = val;
          renderFilters();
          renderList({ scroll: true });
        }
      });
    });
    tabsEl.addEventListener("click", (ev) => {
      const tab = ev.target.closest("[data-pl-group]");
      if (!tab?.dataset.plGroup) return;
      activeGroup = tab.dataset.plGroup;
      renderList({ scroll: true });
    });
    prevBtn?.addEventListener("click", () => {
      stepBy(-1);
    });
    nextBtn?.addEventListener("click", () => {
      stepBy(1);
    });
    listEl.addEventListener("click", (ev) => {
      const statusBtn = ev.target.closest("[data-pl-status-btn]");
      if (statusBtn?.dataset.plStatusBtn) {
        ev.stopPropagation();
        const val = statusBtn.dataset.plStatusBtn;
        const cur = statusMap[val] ?? allItems.find((i) => i.value === val)?.status ?? "unseen";
        setStatus(val, cyclePickerReviewStatus(cur), true);
        return;
      }
      const pickBtn = ev.target.closest("[data-pl-pick]");
      if (pickBtn?.dataset.plPick) {
        selectValue(pickBtn.dataset.plPick, { scroll: false, notify: true });
      }
    });
    const onKeyDown = (ev) => {
      if (options.enableKeyboardShortcuts === false) return;
      if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
      if (isEditableEventTarget(ev.target)) return;
      if (document.querySelector('[data-gk-picker-dialog="true"], [data-gk-sheet="true"]')) return;
      if (options.keyboardActive && !options.keyboardActive()) return;
      const k = ev.key;
      if (k === "j" || k === "J" || k === "ArrowDown") {
        ev.preventDefault();
        stepBy(1);
      } else if (k === "k" || k === "K" || k === "ArrowUp") {
        ev.preventDefault();
        stepBy(-1);
      }
    };
    if (options.enableKeyboardShortcuts !== false) {
      document.addEventListener("keydown", onKeyDown);
    }
    const attachSwipe = (el) => {
      const off = bindHorizontalSwipe(el, {
        onSwipeLeft: () => {
          stepBy(1);
        },
        onSwipeRight: () => {
          stepBy(-1);
        }
      });
      swipeCleanups.push(off);
      return off;
    };
    if (options.swipeTarget) {
      attachSwipe(options.swipeTarget);
    }
    container.replaceChildren(root);
    renderModes();
    renderFilters();
    renderList({ scroll: true });
    return {
      element: root,
      getValue: () => currentValue,
      setValue: (val, opts) => {
        selectValue(val, opts);
      },
      setItems: (nextItems, opts) => {
        allItems = [...nextItems];
        for (const item of allItems) {
          if (item.status && !statusMap[item.value]) {
            statusMap[item.value] = item.status;
          }
        }
        if (opts?.keepFilters === false) {
          query = "";
          if (searchInput) searchInput.value = "";
          if (clearBtn) clearBtn.hidden = true;
          activeGroup = "all";
          for (const def of options.filters ?? []) {
            filterValues[def.id] = "all";
          }
          renderFilters();
        }
        renderList({ scroll: false });
      },
      setStatus,
      setStatusMap: (nextMap) => {
        statusMap = { ...nextMap };
        renderList({ scroll: false });
      },
      getStatusMap: () => ({ ...statusMap }),
      getVisibleItems: () => [...visibleFlat],
      setFilter: (filterId, val) => {
        filterValues[filterId] = val;
        renderFilters();
        renderList({ scroll: true });
      },
      getFilters: () => ({ ...filterValues }),
      setQuery: (nextQuery) => {
        query = nextQuery;
        if (searchInput) searchInput.value = nextQuery;
        if (clearBtn) clearBtn.hidden = !nextQuery;
        renderList({ scroll: false });
      },
      getQuery: () => query,
      next: () => stepBy(1),
      prev: () => stepBy(-1),
      bindSwipe: attachSwipe,
      destroy: () => {
        document.removeEventListener("keydown", onKeyDown);
        for (const off of swipeCleanups.splice(0)) off();
        root.remove();
      }
    };
  }

  // ../game-kit/tools/studio/picker-browser.ts
  if (typeof window !== "undefined") {
    window.GameKitStudioPicker = picker_exports;
  }
})();
