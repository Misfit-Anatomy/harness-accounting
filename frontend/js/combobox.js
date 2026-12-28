// ============================================================================
// SHARED COMBOBOX & SELECT COMPONENT (Single Chevron, 40px, Searchable Accounts)
// ============================================================================

function accountOptionsHtml(selectedId = "", excludeIds = [], filterTypes = null) {
  const groups = {
    Revenue: [],
    Expense: [],
    Asset: [],
    Liability: [],
    Equity: [],
  };
  for (const acc of state.accounts) {
    if (excludeIds.includes(acc.id)) continue;
    if (filterTypes && !filterTypes.includes(acc.type)) continue;
    if (!groups[acc.type]) groups[acc.type] = [];
    groups[acc.type].push(acc);
  }
  let html = `<option value="">— Select Account —</option>`;
  for (const [typeName, list] of Object.entries(groups)) {
    if (!list.length) continue;
    html += `<optgroup label="${esc(typeName)}">`;
    for (const a of list) {
      const sel = String(a.id) === String(selectedId) ? "selected" : "";
      html += `<option value="${a.id}" ${sel}>${esc(a.code)} — ${esc(a.name)}</option>`;
    }
    html += `</optgroup>`;
  }
  return html;
}

function renderCombobox({
  id,
  name = "",
  value = "",
  options = [],
  placeholder = "— Select —",
  required = false,
  className = "",
  style = "",
  onChangeAttr = "",
  ariaLabel = "",
}) {
  const selectedOpt = options.find((o) => String(o.value) === String(value));
  const selectedText = selectedOpt
    ? (selectedOpt.code ? `${selectedOpt.code} — ${selectedOpt.name || selectedOpt.label}` : (selectedOpt.name || selectedOpt.label))
    : "";
  const displayLabel = selectedText || placeholder;
  const isPlaceholder = !selectedText;

  const groupsMap = new Map();
  for (const opt of options) {
    const grp = opt.group || "";
    if (!groupsMap.has(grp)) groupsMap.set(grp, []);
    groupsMap.get(grp).push(opt);
  }

  let selectOptsHtml = `<option value="">${esc(placeholder)}</option>`;
  for (const [grpName, grpItems] of groupsMap.entries()) {
    if (grpName) {
      selectOptsHtml += `<optgroup label="${esc(grpName)}">`;
    }
    for (const opt of grpItems) {
      const isSel = String(opt.value) === String(value) ? "selected" : "";
      const optText = opt.code ? `${opt.code} — ${opt.name || opt.label}` : (opt.name || opt.label);
      selectOptsHtml += `<option value="${esc(opt.value)}" ${isSel}>${esc(optText)}</option>`;
    }
    if (grpName) {
      selectOptsHtml += `</optgroup>`;
    }
  }

  let listItemsHtml = "";
  for (const [grpName, grpItems] of groupsMap.entries()) {
    if (grpName) {
      listItemsHtml += `<div class="combobox-group-label">${esc(grpName)}</div>`;
    }
    for (const opt of grpItems) {
      const isSel = String(opt.value) === String(value);
      const optText = opt.code ? `${opt.code} — ${opt.name || opt.label}` : (opt.name || opt.label);
      const searchTerms = `${opt.code || ""} ${opt.name || opt.label || ""}`.toLowerCase();
      listItemsHtml += `
        <button type="button" class="combobox-opt-row ${isSel ? "is-selected" : ""}"
          data-value="${esc(opt.value)}"
          data-text="${esc(optText)}"
          data-search="${esc(searchTerms)}"
          role="option"
          aria-selected="${isSel}"
          onclick="selectComboboxOption('${esc(id)}', '${esc(opt.value)}', '${esc(optText)}')">
          <span class="combobox-opt-content">
            ${opt.code ? `<span class="combobox-opt-code">${esc(opt.code)}</span> — ` : ""}
            <span class="combobox-opt-name">${esc(opt.name || opt.label)}</span>
          </span>
          ${isSel ? `<span class="combobox-opt-check">✓</span>` : ""}
        </button>
      `;
    }
  }

  return `
    <div class="combobox-wrap ${className}" id="combobox-wrap-${esc(id)}" data-combobox-id="${esc(id)}" style="${style}">
      <select id="${esc(id)}" name="${esc(name || id)}" class="combobox-native-hidden" ${required ? "required" : ""}
        style="position:absolute; width:1px; height:1px; opacity:0; pointer-events:none; z-index:-1;" tabindex="-1"
        ${onChangeAttr ? `onchange="${onChangeAttr}"` : ""}
        aria-label="${esc(ariaLabel || id)}">
        ${selectOptsHtml}
      </select>
      <button type="button" class="combobox-trigger" id="${esc(id)}-trigger"
        aria-haspopup="listbox" aria-expanded="false" title="${esc(selectedText || placeholder)}"
        onclick="toggleCombobox('${esc(id)}', event)">
        <span class="combobox-trigger-text ${isPlaceholder ? "combobox-trigger-placeholder" : ""}" id="${esc(id)}-trigger-text">
          ${esc(displayLabel)}
        </span>
      </button>
      <div class="combobox-panel hidden" id="${esc(id)}-panel" role="listbox" onclick="event.stopPropagation()">
        <div class="combobox-search-wrap">
          <input type="search" class="combobox-search-input" id="${esc(id)}-search"
            placeholder="Search code or name..." autocomplete="off"
            oninput="filterCombobox('${esc(id)}', this.value)"
            onkeydown="handleComboboxKeydown('${esc(id)}', event)" />
        </div>
        <div class="combobox-list" id="${esc(id)}-list">
          ${listItemsHtml}
        </div>
      </div>
    </div>
  `;
}

function renderAccountCombobox({
  id,
  name = "",
  value = "",
  accounts = null,
  excludeIds = [],
  filterTypes = null,
  placeholder = "— Select Account —",
  required = false,
  className = "",
  style = "",
  onChangeAttr = "",
  ariaLabel = "",
}) {
  const srcAccounts = accounts || state.accounts || [];
  const items = [];
  const typeOrder = ["Bank", "Asset", "Liability", "Equity", "Revenue", "Expense"];
  const addedIds = new Set();

  for (const t of typeOrder) {
    if (filterTypes && !filterTypes.includes(t)) continue;
    const matching = srcAccounts.filter((a) => {
      if (excludeIds.includes(a.id)) return false;
      if (t === "Bank") {
        return ["Bank", "Credit Card"].includes(a.subtype) || a.type === "Bank";
      }
      return (a.type === t || a.category === t) && !["Bank", "Credit Card"].includes(a.subtype) && a.type !== "Bank";
    });

    if (matching.length > 0) {
      const groupTitle = t === "Bank" ? "Bank & Credit Cards" : `${t} Accounts`;
      for (const a of matching) {
        items.push({
          value: a.id,
          code: a.code || "",
          name: a.name || "",
          group: groupTitle,
        });
        addedIds.add(a.id);
      }
    }
  }

  // Fallback for any account in srcAccounts not categorized into typeOrder
  if (!filterTypes) {
    const remaining = srcAccounts.filter((a) => !addedIds.has(a.id) && !excludeIds.includes(a.id));
    if (remaining.length > 0) {
      for (const a of remaining) {
        items.push({
          value: a.id,
          code: a.code || "",
          name: a.name || "",
          group: "Other Accounts",
        });
      }
    }
  }

  return renderCombobox({
    id,
    name,
    value,
    options: items,
    placeholder,
    required,
    className,
    style,
    onChangeAttr,
    ariaLabel,
  });
}

function toggleCombobox(id, event) {
  if (event) event.stopPropagation();
  const panel = document.getElementById(`${id}-panel`);
  const trigger = document.getElementById(`${id}-trigger`);
  if (!panel || !trigger) return;
  const isHidden = panel.classList.contains("hidden");
  closeAllDropdowns();
  if (isHidden) {
    panel.classList.remove("hidden");
    trigger.classList.add("is-active");
    trigger.setAttribute("aria-expanded", "true");
    const searchInput = document.getElementById(`${id}-search`);
    if (searchInput) {
      searchInput.value = "";
      filterCombobox(id, "");
      setTimeout(() => searchInput.focus(), 40);
    }
  } else {
    panel.classList.add("hidden");
    trigger.classList.remove("is-active");
    trigger.setAttribute("aria-expanded", "false");
  }
}

function filterCombobox(id, query) {
  const list = document.getElementById(`${id}-list`);
  if (!list) return;
  const q = (query || "").toLowerCase().trim();
  const rows = list.querySelectorAll(".combobox-opt-row");
  const groupLabels = list.querySelectorAll(".combobox-group-label");
  let visibleCount = 0;

  rows.forEach((row) => {
    const text = (row.dataset.search || row.textContent).toLowerCase();
    const match = !q || text.includes(q);
    row.style.display = match ? "flex" : "none";
    if (match) visibleCount++;
  });

  groupLabels.forEach((label) => {
    let next = label.nextElementSibling;
    let hasVisibleSibling = false;
    while (next && !next.classList.contains("combobox-group-label")) {
      if (next.classList.contains("combobox-opt-row") && next.style.display !== "none") {
        hasVisibleSibling = true;
        break;
      }
      next = next.nextElementSibling;
    }
    label.style.display = hasVisibleSibling ? "block" : "none";
  });

  let emptyEl = list.querySelector(".combobox-empty");
  if (visibleCount === 0) {
    if (!emptyEl) {
      emptyEl = document.createElement("div");
      emptyEl.className = "combobox-empty";
      emptyEl.textContent = "No matching accounts found";
      list.appendChild(emptyEl);
    }
    emptyEl.style.display = "block";
  } else if (emptyEl) {
    emptyEl.style.display = "none";
  }
}

function selectComboboxOption(id, value, text) {
  const sel = document.getElementById(id);
  const trigger = document.getElementById(`${id}-trigger`);
  const triggerText = document.getElementById(`${id}-trigger-text`);
  const panel = document.getElementById(`${id}-panel`);

  if (sel) {
    sel.value = value;
    sel.title = text || "";
    sel.dispatchEvent(new Event("change", { bubbles: true }));
  }

  if (triggerText) {
    triggerText.textContent = text;
    triggerText.classList.remove("combobox-trigger-placeholder");
  }
  if (trigger) {
    trigger.title = text;
    trigger.classList.remove("is-active");
    trigger.setAttribute("aria-expanded", "false");
  }
  if (panel) {
    panel.classList.add("hidden");
    panel.querySelectorAll(".combobox-opt-row").forEach((row) => {
      const isSel = String(row.dataset.value) === String(value);
      row.classList.toggle("is-selected", isSel);
      row.setAttribute("aria-selected", isSel);
      let chk = row.querySelector(".combobox-opt-check");
      if (isSel && !chk) {
        chk = document.createElement("span");
        chk.className = "combobox-opt-check";
        chk.textContent = "✓";
        row.appendChild(chk);
      } else if (!isSel && chk) {
        chk.remove();
      }
    });
  }
}

function handleComboboxKeydown(id, event) {
  const panel = document.getElementById(`${id}-panel`);
  if (!panel || panel.classList.contains("hidden")) return;
  const visibleRows = Array.from(panel.querySelectorAll(".combobox-opt-row")).filter(
    (r) => r.style.display !== "none"
  );
  if (!visibleRows.length) return;

  let currentIdx = visibleRows.findIndex((r) => r.classList.contains("is-highlighted"));

  if (event.key === "ArrowDown") {
    event.preventDefault();
    if (currentIdx < visibleRows.length - 1) {
      currentIdx++;
    } else {
      currentIdx = 0;
    }
    visibleRows.forEach((r, idx) => r.classList.toggle("is-highlighted", idx === currentIdx));
    visibleRows[currentIdx].scrollIntoView({ block: "nearest" });
  } else if (event.key === "ArrowUp") {
    event.preventDefault();
    if (currentIdx > 0) {
      currentIdx--;
    } else {
      currentIdx = visibleRows.length - 1;
    }
    visibleRows.forEach((r, idx) => r.classList.toggle("is-highlighted", idx === currentIdx));
    visibleRows[currentIdx].scrollIntoView({ block: "nearest" });
  } else if (event.key === "Enter") {
    event.preventDefault();
    if (currentIdx >= 0 && visibleRows[currentIdx]) {
      const r = visibleRows[currentIdx];
      selectComboboxOption(id, r.dataset.value, r.dataset.text);
    }
  } else if (event.key === "Escape") {
    event.preventDefault();
    panel.classList.add("hidden");
    const trigger = document.getElementById(`${id}-trigger`);
    if (trigger) {
      trigger.classList.remove("is-active");
      trigger.focus();
    }
  }
}

function setComboboxValue(id, value) {
  const sel = document.getElementById(id);
  const triggerText = document.getElementById(`${id}-trigger-text`);
  const trigger = document.getElementById(`${id}-trigger`);
  const panel = document.getElementById(`${id}-panel`);
  if (!sel) return;
  sel.value = value;
  let text = "";
  if (sel.options && sel.selectedIndex >= 0) {
    const opt = sel.options[sel.selectedIndex];
    text = opt.text || opt.label || "";
  }
  if (!text && panel) {
    const matchingRow = panel.querySelector(`.combobox-opt-row[data-value="${CSS.escape ? CSS.escape(value) : value}"]`);
    if (matchingRow) {
      text = matchingRow.dataset.text || matchingRow.textContent || "";
    }
  }
  if (triggerText) {
    triggerText.textContent = text || sel.getAttribute("placeholder") || "— Select —";
    triggerText.classList.toggle("combobox-trigger-placeholder", !text);
  }
  if (trigger) trigger.title = text || "";
  if (panel) {
    panel.querySelectorAll(".combobox-opt-row").forEach((row) => {
      const isSel = String(row.dataset.value) === String(value);
      row.classList.toggle("is-selected", isSel);
      row.setAttribute("aria-selected", isSel ? "true" : "false");
      let chk = row.querySelector(".combobox-opt-check");
      if (isSel && !chk) {
        chk = document.createElement("span");
        chk.className = "combobox-opt-check";
        chk.textContent = "✓";
        row.appendChild(chk);
      } else if (!isSel && chk) {
        chk.remove();
      }
    });
  }
}

function populateAccountCombobox(selectId, { filterTypes = null, excludeIds = [], value = "", placeholder = "— Select Account —", required = false } = {}) {
  const sel = document.getElementById(selectId);
  if (!sel) return;

  const parent = sel.parentNode;
  const targetVal = value !== undefined && value !== null && value !== "" ? value : sel.value;
  const tempDiv = document.createElement("div");
  tempDiv.innerHTML = renderAccountCombobox({
    id: selectId,
    name: sel.name || selectId,
    value: targetVal,
    excludeIds,
    filterTypes,
    placeholder,
    required: required || sel.required,
    className: sel.className.replace("form-select", "").replace("input-sm", "").trim(),
    style: sel.getAttribute("style") || "",
    onChangeAttr: sel.getAttribute("onchange") || "",
    ariaLabel: sel.getAttribute("aria-label") || ""
  });
  const newWrap = tempDiv.firstElementChild;
  if (!newWrap) return;

  const existingWrap = sel.closest(".combobox-wrap");
  if (existingWrap) {
    existingWrap.parentNode.replaceChild(newWrap, existingWrap);
  } else {
    parent.replaceChild(newWrap, sel);
  }
}

function syncSelectTitle(sel) {
  if (!sel || !sel.options) return;
  const opt = sel.options[sel.selectedIndex];
  if (opt) {
    sel.title = opt.text || opt.label || "";
  }
  sel.style.setProperty("-webkit-appearance", "none", "important");
  sel.style.setProperty("-moz-appearance", "none", "important");
  sel.style.setProperty("appearance", "none", "important");
}

function syncSelectTitles(root = document) {
  if (!root || !root.querySelectorAll) return;
  root.querySelectorAll("select").forEach(syncSelectTitle);
}

function paginateItems(items, pageKey) {
  const total = items.length;
  const pageSize = state.pageSize || 15;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  let current = state.pages[pageKey] || 1;
  if (current > totalPages) current = totalPages;
  if (current < 1) current = 1;
  state.pages[pageKey] = current;
  const startIdx = (current - 1) * pageSize;
  const endIdx = Math.min(startIdx + pageSize, total);
  return {
    slice: items.slice(startIdx, endIdx),
    total,
    current,
    totalPages,
    start: total === 0 ? 0 : startIdx + 1,
    end: endIdx,
  };
}

function renderPaginationFooter(pageInfo, pageKey) {
  const { total, current, totalPages, start, end } = pageInfo;
  return `
    <div class="table-pagination no-print">
      <div>Showing <strong>${start}–${end}</strong> of <strong>${total}</strong></div>
      <div class="pagination-controls">
        <button type="button" class="btn btn-sm btn-secondary" ${current <= 1 ? "disabled" : ""} onclick="changeListPage('${pageKey}', ${current - 1})">Previous</button>
        <span>Page ${current} of ${totalPages}</span>
        <button type="button" class="btn btn-sm btn-secondary" ${current >= totalPages ? "disabled" : ""} onclick="changeListPage('${pageKey}', ${current + 1})">Next</button>
      </div>
    </div>
  `;
}

function changeListPage(pageKey, newPage) {
  state.pages[pageKey] = newPage;
  renderCurrentView();
}

function shiftIsoDateYears(isoStr, deltaYears) {
  const parts = String(isoStr || "").split("-");
  if (parts.length !== 3) return isoStr;
  const y = Number(parts[0]) + deltaYears;
  return `${y}-${parts[1]}-${parts[2]}`;
}

