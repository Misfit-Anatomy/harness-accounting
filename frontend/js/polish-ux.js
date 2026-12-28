// ============================================================================
// UI Polish Pass Helpers: Collapsible Sidebar, Cmd+K Palette, Bank Shortcuts, Date Presets
// ============================================================================

const SIDEBAR_GROUP_VIEWS = {
  banking: ["banking", "rules", "reconcile"],
  sales: ["invoices-bills"],
  accounting: ["journal", "accounts", "tax-payroll", "compliance-calendar", "assets-reclassify"],
  reports: ["management-pack", "income-statement", "balance-sheet", "cash-flow", "aging-report", "trial-balance", "transaction-schedule", "online-hub"],
};

function _loadSidebarGroupPrefs() {
  try {
    return JSON.parse(localStorage.getItem("harness_sidebar_sections") || "{}") || {};
  } catch (_) {
    return {};
  }
}

function toggleSidebarGroup(groupKey) {
  const grp = document.querySelector(`.nav-group[data-nav-group="${groupKey}"]`);
  if (!grp) return;
  const collapsed = grp.classList.toggle("is-collapsed");
  const btn = grp.querySelector(".nav-section-toggle");
  if (btn) btn.setAttribute("aria-expanded", collapsed ? "false" : "true");
  const prefs = _loadSidebarGroupPrefs();
  prefs[groupKey] = !collapsed;
  try {
    localStorage.setItem("harness_sidebar_sections", JSON.stringify(prefs));
  } catch (_) {}
}

function syncSidebarGroupsForView(viewName) {
  const prefs = _loadSidebarGroupPrefs();
  Object.entries(SIDEBAR_GROUP_VIEWS).forEach(([key, views]) => {
    const grp = document.querySelector(`.nav-group[data-nav-group="${key}"]`);
    if (!grp) return;
    const containsActive = views.includes(viewName);
    const shouldBeOpen = containsActive ? true : (prefs[key] !== undefined ? Boolean(prefs[key]) : false);
    grp.classList.toggle("is-collapsed", !shouldBeOpen);
    const btn = grp.querySelector(".nav-section-toggle");
    if (btn) btn.setAttribute("aria-expanded", shouldBeOpen ? "true" : "false");
  });
}

function toggleToolbarMenu(menuId) {
  const target = document.getElementById(menuId);
  if (!target) return;
  const wasHidden = target.classList.contains("hidden");
  closeToolbarMenus();
  if (wasHidden) target.classList.remove("hidden");
}

function closeToolbarMenus() {
  document.querySelectorAll("#bank-ai-menu, #bank-share-menu").forEach((el) => el.classList.add("hidden"));
}

function applyQuickDatePreset(preset) {
  const now = new Date();
  const y = now.getFullYear();
  const m = now.getMonth();
  const iso = (d) => d.toISOString().slice(0, 10);
  if (preset === "ytd") {
    state.reportStartDate = `${y}-01-01`;
    state.reportEndDate = iso(now);
  } else if (preset === "this_month") {
    state.reportStartDate = iso(new Date(y, m, 1));
    state.reportEndDate = iso(new Date(y, m + 1, 0));
  } else if (preset === "last_month") {
    state.reportStartDate = iso(new Date(y, m - 1, 1));
    state.reportEndDate = iso(new Date(y, m, 0));
  }
  renderCurrentView();
}

let _cmdPaletteItems = [];
let _cmdPaletteIdx = 0;

function _buildCommandPaletteItems() {
  const items = [
    { label: "Firm Home", group: "Pages", action: () => enterFirmWorkspace("firm-home") },
    { label: "Clients Directory", group: "Pages", action: () => enterFirmWorkspace("firm-clients") },
    { label: "Practice Reports", group: "Pages", action: () => enterFirmWorkspace("practice-reports") },
    { label: "Firm Settings & Statutory Rates", group: "Pages", action: () => enterFirmWorkspace("firm-settings") },
    { label: "Dashboard", group: "Pages", action: () => switchView("dashboard") },
    { label: "Bank Transactions", group: "Pages", action: () => switchView("banking") },
    { label: "Bank Rules", group: "Pages", action: () => switchView("rules") },
    { label: "Reconcile & Lock", group: "Pages", action: () => switchView("reconcile") },
    { label: "Invoices", group: "Pages", action: () => switchView("invoices-bills", { subtab: "invoices" }) },
    { label: "Bills", group: "Pages", action: () => switchView("invoices-bills", { subtab: "bills" }) },
    { label: "Journal Entries", group: "Pages", action: () => switchView("journal") },
    { label: "Chart of Accounts", group: "Pages", action: () => switchView("accounts") },
    { label: "ZRA Tax & Payroll", group: "Pages", action: () => switchView("tax-payroll") },
    { label: "Compliance Calendar", group: "Pages", action: () => switchView("compliance-calendar") },
    { label: "Assets & Reclassify", group: "Pages", action: () => switchView("assets-reclassify") },
    { label: "Management Pack", group: "Pages", action: () => switchView("management-pack") },
    { label: "Profit & Loss", group: "Pages", action: () => switchView("income-statement") },
    { label: "Balance Sheet", group: "Pages", action: () => switchView("balance-sheet") },
    { label: "Cash Flow Statement", group: "Pages", action: () => switchView("cash-flow") },
    { label: "AR & AP Aging", group: "Pages", action: () => switchView("aging-report") },
    { label: "Trial Balance", group: "Pages", action: () => switchView("trial-balance") },
    { label: "Transaction Schedules", group: "Pages", action: () => switchView("transaction-schedule") },
    { label: "Cloud, AI & FX", group: "Pages", action: () => switchView("online-hub") },
    { label: "New invoice", group: "Actions", action: () => openInvoiceModal() },
    { label: "New journal entry", group: "Actions", action: () => openJournalModal() },
    { label: "Upload statement", group: "Actions", action: () => openUploadModal() },
    { label: "Switch to My Firm's Books", group: "Clients", action: () => enterMyFirmWorkspace("dashboard") },
  ];
  for (const c of state.clients || []) {
    items.push({
      label: `Switch to ${c.name}`,
      group: "Clients",
      action: () => enterClientWorkspace(c.id, "dashboard"),
    });
  }
  return items;
}

function renderCommandPaletteList(query) {
  const listEl = document.getElementById("cmd-palette-list");
  if (!listEl) return;
  const q = String(query || "").trim().toLowerCase();
  _cmdPaletteItems = _buildCommandPaletteItems().filter(
    (it) => !q || it.label.toLowerCase().includes(q) || it.group.toLowerCase().includes(q)
  );
  if (_cmdPaletteIdx >= _cmdPaletteItems.length) _cmdPaletteIdx = 0;
  if (!_cmdPaletteItems.length) {
    listEl.innerHTML = `<div style="padding:18px; text-align:center; color:var(--text-muted); font-size:13px;">No matching pages or clients.</div>`;
    return;
  }
  listEl.innerHTML = _cmdPaletteItems
    .map(
      (it, idx) => `
      <button type="button" class="cmd-palette-item ${idx === _cmdPaletteIdx ? "is-selected" : ""}" data-cmd-idx="${idx}" onclick="executeCommandPaletteItem(${idx})">
        <span>${esc(it.label)}</span>
        <span style="font-size:11.5px; color:var(--text-muted);">${esc(it.group)}</span>
      </button>
    `
    )
    .join("");
}

function openCommandPalette() {
  const dlg = document.getElementById("modal-command-palette");
  const inp = document.getElementById("cmd-palette-input");
  if (!dlg || !inp) return;
  _cmdPaletteIdx = 0;
  inp.value = "";
  renderCommandPaletteList("");
  if (!dlg.open) dlg.showModal();
  inp.focus();
}

function executeCommandPaletteItem(idx) {
  const dlg = document.getElementById("modal-command-palette");
  const item = _cmdPaletteItems[idx];
  if (dlg && dlg.open) dlg.close();
  if (item && typeof item.action === "function") item.action();
}

let _bankKbdIdx = -1;

function initPolishPassInteractions() {
  document.addEventListener("click", () => closeToolbarMenus());

  const cmdInput = document.getElementById("cmd-palette-input");
  if (cmdInput) {
    cmdInput.addEventListener("input", (e) => {
      _cmdPaletteIdx = 0;
      renderCommandPaletteList(e.target.value);
    });
    cmdInput.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        if (_cmdPaletteItems.length) {
          _cmdPaletteIdx = (_cmdPaletteIdx + 1) % _cmdPaletteItems.length;
          renderCommandPaletteList(cmdInput.value);
        }
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        if (_cmdPaletteItems.length) {
          _cmdPaletteIdx = (_cmdPaletteIdx - 1 + _cmdPaletteItems.length) % _cmdPaletteItems.length;
          renderCommandPaletteList(cmdInput.value);
        }
      } else if (e.key === "Enter") {
        e.preventDefault();
        executeCommandPaletteItem(_cmdPaletteIdx);
      }
    });
  }

  document.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      openCommandPalette();
      return;
    }

    if (state.currentView !== "banking") return;
    const tag = (e.target && e.target.tagName) ? e.target.tagName.toLowerCase() : "";
    if (tag === "input" || tag === "textarea" || tag === "select") {
      if (e.key === "Escape") {
        e.target.blur();
        closeAllComboboxes();
      }
      return;
    }
    const rows = Array.from(document.querySelectorAll("tr[id^='bank-row-']"));
    if (!rows.length) return;
    if (e.key === "j" || e.key === "J" || e.key === "ArrowDown") {
      e.preventDefault();
      _bankKbdIdx = Math.min(rows.length - 1, _bankKbdIdx + 1);
      rows.forEach((r, i) => r.classList.toggle("kbd-row-active", i === _bankKbdIdx));
      rows[_bankKbdIdx].scrollIntoView({ block: "nearest" });
    } else if (e.key === "k" || e.key === "K" || e.key === "ArrowUp") {
      e.preventDefault();
      _bankKbdIdx = Math.max(0, _bankKbdIdx - 1);
      rows.forEach((r, i) => r.classList.toggle("kbd-row-active", i === _bankKbdIdx));
      rows[_bankKbdIdx].scrollIntoView({ block: "nearest" });
    } else if (e.key === "Enter" && _bankKbdIdx >= 0 && rows[_bankKbdIdx]) {
      e.preventDefault();
      const trigger = rows[_bankKbdIdx].querySelector(".combobox-trigger");
      if (trigger) trigger.click();
    } else if (e.key === "Escape") {
      rows.forEach((r) => r.classList.remove("kbd-row-active"));
      _bankKbdIdx = -1;
      closeAllComboboxes();
    }
  });
}
