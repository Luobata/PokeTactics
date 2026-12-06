/* Vendored from game-kit/tools/studio/picker.ts v0.2.1 (07f5ed7) */
"use strict";
(() => {
  var __defProp = Object.defineProperty;
  var __export = (target, all) => {
    for (var name in all)
      __defProp(target, name, { get: all[name], enumerable: true });
  };

  // tools/studio/picker.ts
  var picker_exports = {};
  __export(picker_exports, {
    STUDIO_PICKER_VERSION: () => STUDIO_PICKER_VERSION,
    filterPickerItems: () => filterPickerItems,
    groupPickerItems: () => groupPickerItems,
    mountStudioPickerField: () => mountStudioPickerField,
    openStudioModal: () => openStudioModal,
    openStudioPicker: () => openStudioPicker,
    resolvePickerTokenLabel: () => resolvePickerTokenLabel
  });
  var STUDIO_PICKER_VERSION = "0.2.1";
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
  function filterPickerItems(items, query, activeGroup = "all") {
    const terms = String(query ?? "").trim().toLowerCase().split(/\s+/).filter(Boolean);
    return items.filter((item) => {
      if (activeGroup && activeGroup !== "all" && item.group !== activeGroup) {
        return false;
      }
      if (!terms.length) return true;
      const parts = [
        item.label,
        item.subtitle ?? "",
        item.group,
        item.groupLabel ?? "",
        item.costLabel ?? "",
        item.searchText ?? "",
        item.value,
        ...(item.typeBadges ?? []).map((b) => b.text),
        ...(item.provides ?? []).map((b) => b.text),
        ...(item.needs ?? []).map((b) => b.text),
        ...(item.metaBadges ?? []).map((b) => b.text)
      ];
      const haystack = parts.join(" ").toLowerCase();
      return terms.every((t) => haystack.includes(t));
    });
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
            item.disabled ? "is-disabled" : ""
          ].filter(Boolean).join(" ");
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

  // tools/studio/picker-browser.ts
  if (typeof window !== "undefined") {
    window.GameKitStudioPicker = picker_exports;
  }
})();
