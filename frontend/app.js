/**
 * harness. Accounting & Bookkeeping — Client-Side Application Logic
 * Follows Step 1 (Design System), Step 2 (App Shell), Step 3 (Page Patterns), Step 4 (Quality Rules).
 * Zero external JS dependencies. Preserves 100% of backend routes, calculations, and schema.
 */

const MY_FIRM_ID = "my-firm-books";

const state = {
  // Workspace level: 'firm' | 'client' | 'my_firm'
  workspaceLevel: "firm",
  currentView: "firm-home",
  firmMeta: {
    firm_name: "Harness Accounting Practice",
    accountant_name: "",
    home_currency: "ZMW",
    fiscal_year_end: "12-31",
  },
  myFirm: null,
  clients: [],
  activeClientId: "",
  activeClient: null,
  accounts: [],
  bankAccounts: [],
  sidebarClientFilter: "",
  // Firm Home filters & sorting
  firmClientSearch: "",
  firmClientStatusFilter: "",
  firmClientSortBy: "name",
  firmClientSortDir: "asc",
  // View-specific filters
  bankFilterAccountId: "",
  bankFilterStatus: "unmatched",
  bankSearch: "",
  bankTransactions: [],
  // Gemini Auto-Match panel: status 'idle' | 'loading' | 'ready' | 'unavailable' | 'error'
  geminiMatch: { status: "idle", suggestions: [], message: "", scopeTxId: null },
  parsedUpload: null,
  splitTargetTx: null,
  reportStartDate: `${new Date().getFullYear()}-01-01`,
  reportEndDate: new Date().toISOString().slice(0, 10),
  reportAsOfDate: new Date().toISOString().slice(0, 10),
  compareLastYear: false,
  scheduleAccountId: "",
  scheduleGroupBy: "account",
  scheduleSearch: "",
  arApTab: "invoices",
  arApSearch: "",
  arApStatusFilter: "all",
  journalSearch: "",
  accountSearch: "",
  accountTypeFilter: "all",
  ruleSearch: "",
  // Reconciliation & Period Lock state
  reconcileAccountId: "",
  reconcileStmtDate: new Date().toISOString().slice(0, 10),
  reconcileEndingBalance: "",
  reconcileCheckedIds: [],
  // Aging Report tab ('ar' | 'ap')
  agingTab: "ar",
  // ZRA Tax & Payroll state
  taxPayrollTab: "tax",
  payrollPayDate: new Date().toISOString().slice(0, 10),
  payrollBankAccountId: "",
  payrollReference: "",
  payrollAdvancesSynced: false,
  payrollEmployees: [
    { name: "Chanda Mulenga", role: "Senior Associate", basic_pay: 12000, allowances: 1500, advance_deduction: 0 },
    { name: "Mutale Banda", role: "Operations Officer", basic_pay: 6500, allowances: 500, advance_deduction: 0 },
  ],
  // Fixed Assets & Bulk Reclassify state
  assetsReclassifyTab: "assets",
  depRunDate: new Date().toISOString().slice(0, 10),
  depPeriodMonths: 1,
  depReference: "",
  reclassifyAccountId: "",
  reclassifySearch: "",
  reclassifySelectedIds: [],
  reclassifyTargetAccountId: "",
  reclassifyNewPayee: "",
  // Pagination state per list view
  pageSize: 15,
  pages: {
    firmClients: 1,
    banking: 1,
    invoices: 1,
    bills: 1,
    journal: 1,
    accounts: 1,
    rules: 1,
  },
};

// Shared formatting, currency, date, HTML escaping, status chip, toast, and API
// helpers (fmtMoney, fmtSignedMoney, fmtCurrency, fmtNumber, fmtDate, fmtFye,
// formatFyeDisplay, esc, escapeHtml, getClientStatusChip, showToast,
// showModalError, apiGet, apiPost, apiDelete) are loaded from /utils.js.

// ============================================================================
// Initialization & Client Switcher
// ============================================================================

function toggleMobileSidebar(forceOpen) {
  const sb = document.getElementById("app-sidebar");
  const bd = document.getElementById("sidebar-backdrop");
  if (!sb || !bd) return;
  const isOpen = forceOpen !== undefined ? forceOpen : !sb.classList.contains("open");
  sb.classList.toggle("open", isOpen);
  bd.classList.toggle("open", isOpen);
}

async function loadClientsAndAccounts() {
  const reg = await apiGet("/api/clients");
  state.clients = (reg.clients || []).filter((c) => c.id !== MY_FIRM_ID && !c.is_firm);
  state.firmMeta = {
    firm_name: reg.firm_name || "Harness Accounting Practice",
    accountant_name: reg.accountant_name || "",
    home_currency: reg.home_currency || "ZMW",
    fiscal_year_end: reg.fiscal_year_end || "12-31",
  };
  state.myFirm = reg.my_firm || {
    id: MY_FIRM_ID,
    name: state.firmMeta.firm_name,
    currency: state.firmMeta.home_currency,
    fiscal_year_end: state.firmMeta.fiscal_year_end,
    is_firm: true,
  };
  if (!state.activeClientId || state.workspaceLevel === "firm") {
    state.activeClientId = reg.active_client_id;
  }
  if (state.workspaceLevel === "my_firm" || state.activeClientId === MY_FIRM_ID) {
    state.activeClient = state.myFirm;
  } else {
    state.activeClient =
      state.clients.find((c) => c.id === state.activeClientId) || state.clients[0] || state.myFirm;
    if (state.activeClient && state.activeClient.id) {
      state.activeClientId = state.activeClient.id;
    }
  }

  renderSidebarClientOptions();

  const meta = document.getElementById("client-meta-badge");
  if (meta) {
    const targetObj =
      state.workspaceLevel === "firm"
        ? { currency: state.firmMeta.home_currency, fiscal_year_end: state.firmMeta.fiscal_year_end }
        : state.activeClient || { currency: "ZMW", fiscal_year_end: "12-31" };
    const curr = targetObj.currency || "ZMW";
    const currDisplay = curr === "ZMW" ? "ZMW (K)" : curr === "USD" ? "USD ($)" : curr;
    const fyeDisplay = formatFyeDisplay(targetObj.fiscal_year_end || "12-31");
    meta.textContent = `${currDisplay} · FYE ${fyeDisplay}`;
  }

  const accData = await apiGet("/api/accounts");
  state.accounts = accData.accounts || [];
  state.bankAccounts = state.accounts.filter((a) =>
    ["Bank", "Credit Card"].includes(a.subtype)
  );
  if (!state.bankFilterAccountId && state.bankAccounts.length > 0) {
    state.bankFilterAccountId = String(state.bankAccounts[0].id);
  }
}

function renderSidebarClientOptions() {
  const sel = document.getElementById("client-select");
  const labelEl = document.getElementById("client-dropdown-label");
  const badgeEl = document.getElementById("client-dropdown-badge");
  const listEl = document.getElementById("client-dropdown-list");

  const totalClients = state.clients.length;
  if (badgeEl) {
    badgeEl.textContent = String(totalClients);
  }

  const activeClient = state.clients.find((c) => c.id === state.activeClientId);
  if (labelEl) {
    labelEl.textContent =
      state.workspaceLevel === "client" && activeClient
        ? activeClient.name
        : "Select client";
  }

  if (sel) {
    const placeholder = `<option value="" ${state.workspaceLevel !== "client" ? "selected" : ""}>Select client</option>`;
    sel.innerHTML =
      placeholder +
      state.clients
        .map(
          (c) =>
            `<option value="${esc(c.id)}" ${state.workspaceLevel === "client" && c.id === state.activeClientId ? "selected" : ""}>${esc(c.name)}</option>`
        )
        .join("");
  }

  if (listEl) {
    const q = (state.sidebarClientFilter || "").toLowerCase().trim();
    const matching = state.clients.filter((c) => !q || c.name.toLowerCase().includes(q));
    if (matching.length === 0) {
      listEl.innerHTML = `<div style="padding: 10px; font-size: 12px; color: var(--sidebar-muted); text-align: center;">No clients found</div>`;
    } else {
      listEl.innerHTML = matching
        .map((c) => {
          const isActive = state.workspaceLevel === "client" && c.id === state.activeClientId;
          return `
            <button type="button" class="client-dropdown-item ${isActive ? "active" : ""}" role="option" aria-selected="${isActive}" onclick="selectSidebarClient('${esc(c.id)}', event)">
              <span style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:180px;">${esc(c.name)}</span>
              ${isActive ? `<span style="font-size:11px;">✓</span>` : ""}
            </button>
          `;
        })
        .join("");
    }
  }
}

function toggleSidebarClientMenu(e) {
  if (e) e.stopPropagation();
  const menu = document.getElementById("client-dropdown-menu");
  if (!menu) return;
  const isHidden = menu.classList.contains("hidden");
  closeAllDropdowns();
  if (isHidden) {
    menu.classList.remove("hidden");
    const input = document.getElementById("client-search-inside");
    if (input) {
      input.value = "";
      state.sidebarClientFilter = "";
      renderSidebarClientOptions();
      setTimeout(() => input.focus(), 50);
    }
  } else {
    menu.classList.add("hidden");
  }
}

function onSidebarClientSearch(val) {
  state.sidebarClientFilter = val;
  renderSidebarClientOptions();
}

function filterSidebarClientDropdown(val) {
  state.sidebarClientFilter = val;
  renderSidebarClientOptions();
}

async function selectSidebarClient(clientId, e) {
  if (e) e.stopPropagation();
  const menu = document.getElementById("client-dropdown-menu");
  if (menu) menu.classList.add("hidden");
  const sel = document.getElementById("client-select");
  if (sel) {
    sel.value = clientId;
  }
  state.workspaceLevel = "client";
  state.activeClientId = clientId;
  state.activeClient = state.clients.find((c) => c.id === clientId) || state.activeClient;
  renderSidebarClientOptions();
  updateWorkspaceChrome();
  await enterClientWorkspace(clientId, "dashboard");
}

function toggleClosePopover(btn) {
  const wrap = btn.closest(".close-progress-wrap");
  if (!wrap) return;
  const popover = wrap.querySelector(".close-popover");
  if (!popover) return;
  const isHidden = popover.classList.contains("hidden");
  closeAllDropdowns();
  if (isHidden) {
    popover.classList.remove("hidden");
    btn.classList.add("active");
  }
}

function toggleRowMenu(btn) {
  const wrap = btn.closest(".dropdown-wrap");
  if (!wrap) return;
  const menu = wrap.querySelector(".row-action-menu");
  if (!menu) return;
  const isHidden = menu.classList.contains("hidden");
  closeAllDropdowns();
  if (isHidden) {
    menu.classList.remove("hidden");
  }
}

function closeAllDropdowns() {
  document.querySelectorAll(".close-popover").forEach((p) => p.classList.add("hidden"));
  document.querySelectorAll(".close-progress-btn").forEach((b) => b.classList.remove("active"));
  document.querySelectorAll(".row-action-menu").forEach((m) => m.classList.add("hidden"));
  const clientMenu = document.getElementById("client-dropdown-menu");
  if (clientMenu) clientMenu.classList.add("hidden");
}

function updateWorkspaceChrome() {
  const navFirm = document.getElementById("side-nav-firm");
  const navBooks = document.getElementById("side-nav-books");
  const btnFirmHome = document.getElementById("ws-btn-firm-home");
  const btnMyFirm = document.getElementById("ws-btn-my-firm");
  const booksHeading = document.getElementById("books-nav-heading");
  const banner = document.getElementById("workspace-context-banner");
  const topbarPill = document.getElementById("topbar-context-pill");

  const isFirm = state.workspaceLevel === "firm";
  const isMyFirm = state.workspaceLevel === "my_firm";
  const isClient = state.workspaceLevel === "client";

  if (navFirm) navFirm.classList.toggle("hidden", !isFirm);
  if (navBooks) navBooks.classList.toggle("hidden", isFirm);
  if (btnFirmHome) btnFirmHome.classList.toggle("active", isFirm);
  if (btnMyFirm) btnMyFirm.classList.toggle("active", isMyFirm);

  if (booksHeading) {
    booksHeading.textContent = isMyFirm ? "Your Firm · Books" : "Client Books";
  }

  if (topbarPill) {
    if (isFirm) {
      topbarPill.innerHTML = `<span class="badge badge-green">Practice</span><span>${esc(state.firmMeta.firm_name || "Firm Home")}</span>`;
    } else if (isMyFirm) {
      topbarPill.innerHTML = `<span class="badge badge-blue">Your firm</span><span>${esc(state.firmMeta.firm_name || "My Firm's Books")}</span>`;
    } else if (isClient && state.activeClient) {
      const st = state.activeClient.status || "Active";
      const badgeCls = st === "Active" ? "badge-green" : st === "Onboarding" ? "badge-blue" : "badge-gray";
      topbarPill.innerHTML = `<span class="badge ${badgeCls}">${esc(st)}</span><span>${esc(state.activeClient.name)}</span>`;
    }
  }

  if (banner) {
    if (isFirm) {
      banner.classList.add("hidden");
      banner.innerHTML = "";
    } else if (isMyFirm) {
      banner.classList.remove("hidden");
      banner.innerHTML = `
        <div class="workspace-breadcrumb">
          <a href="#" class="link-green" onclick="event.preventDefault(); enterFirmWorkspace('firm-home')">Firm Home</a>
          <span>›</span>
          <strong>${esc(state.firmMeta.firm_name || "My Firm's Books")}</strong>
          <span class="badge badge-blue">Your firm</span>
        </div>
        <a href="#" class="link-green" onclick="event.preventDefault(); enterFirmWorkspace('firm-home')">← Back to Firm Home</a>
      `;
    } else if (isClient && state.activeClient) {
      const st = state.activeClient.status || "Active";
      const badgeCls = st === "Active" ? "badge-green" : st === "Onboarding" ? "badge-blue" : "badge-gray";
      banner.classList.remove("hidden");
      banner.innerHTML = `
        <div class="workspace-breadcrumb">
          <a href="#" class="link-green" onclick="event.preventDefault(); enterFirmWorkspace('firm-home')">Firm Home</a>
          <span>›</span>
          <strong>${esc(state.activeClient.name)}</strong>
          <span class="badge ${badgeCls}">${esc(st)}</span>
        </div>
        <a href="#" class="link-green" onclick="event.preventDefault(); enterFirmWorkspace('firm-home')">← Back to Firm Home</a>
      `;
    }
  }
}

async function enterFirmWorkspace(firmView = "firm-home") {
  state.workspaceLevel = "firm";
  await switchView(firmView);
}

async function enterClientWorkspace(clientId, targetView = "dashboard", extraParams = {}) {
  try {
    state.workspaceLevel = "client";
    state.activeClientId = clientId;
    state.activeClient = state.clients.find((c) => c.id === clientId) || state.activeClient;
    state.bankFilterAccountId = "";
    state.scheduleAccountId = "";
    await apiPost("/api/clients/switch", { client_id: clientId });
    renderSidebarClientOptions();
    updateWorkspaceChrome();
    await switchView(targetView, extraParams);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function enterMyFirmWorkspace(targetView = "dashboard") {
  try {
    await apiPost("/api/clients/switch", { client_id: MY_FIRM_ID });
  } catch (_) {
    // Fallback if server hasn't restarted yet
  }
  state.workspaceLevel = "my_firm";
  state.activeClientId = MY_FIRM_ID;
  state.bankFilterAccountId = "";
  state.scheduleAccountId = "";
  await switchView(targetView);
}

function renderReportHeaderActions(reportType, queryParamsObj) {
  const qsCsv = new URLSearchParams({ ...queryParamsObj, type: reportType, format: "csv" }).toString();
  const qsXlsx = new URLSearchParams({ ...queryParamsObj, type: reportType, format: "xlsx" }).toString();
  return `
    <div class="dropdown-wrap">
      <button type="button" class="btn btn-secondary" onclick="toggleExportMenu(event)">
        <span>Export</span>
        <svg class="icon-svg-sm" viewBox="0 0 24 24"><polyline points="6 9 12 15 18 9"/></svg>
      </button>
      <div id="export-dropdown-menu" class="dropdown-menu hidden" role="menu">
        <a class="qb-menu-item" role="menuitem" href="/api/reports/export?${qsCsv}">Export CSV (.csv)</a>
        <a class="qb-menu-item" role="menuitem" href="/api/reports/export?${qsXlsx}">Export Excel (.xlsx)</a>
      </div>
    </div>
    <button type="button" class="btn btn-primary" onclick="window.print()">Print / Save PDF</button>
  `;
}

function toggleExportMenu(e) {
  e.stopPropagation();
  const menu = document.getElementById("export-dropdown-menu");
  if (menu) menu.classList.toggle("hidden");
}

function renderPageHeaderActions() {
  const headerActions = document.getElementById("page-header-actions");
  if (!headerActions) return;
  const viewName = state.currentView;

  const actionsByView = {
    "firm-home": `
      <button type="button" class="btn btn-secondary" onclick="openUploadModal()">Upload statement</button>
      <button type="button" class="btn btn-primary" onclick="openClientModal()">+ Add client</button>
    `,
    "firm-clients": `
      <button type="button" class="btn btn-primary" onclick="openClientModal()">+ Add client</button>
    `,
    "practice-reports": renderReportHeaderActions("practice-summary", {
      start_date: state.reportStartDate,
      end_date: state.reportEndDate,
    }),
    "firm-settings": `
      <button type="button" class="btn btn-secondary" onclick="enterMyFirmWorkspace('dashboard')">Open My Firm's Books</button>
    `,
    dashboard: `
      <button type="button" class="btn btn-secondary" onclick="openJournalModal()">New Journal Entry</button>
      <button type="button" class="btn btn-primary" onclick="openUploadModal()">+ Upload Statement</button>
    `,
    banking: `
      <button type="button" class="btn btn-secondary" onclick="toggleQuickAddBankTx()">+ Manual Line</button>
      <button type="button" class="btn btn-primary" onclick="openUploadModal()">+ Upload Statement</button>
    `,
    rules: `
      <button type="button" class="btn btn-secondary" onclick="runRulesNow(false)">Re-Run Rules</button>
      <button type="button" class="btn btn-primary" onclick="openRuleModal()">+ New Bank Rule</button>
    `,
    journal: `
      <button type="button" class="btn btn-primary" onclick="openJournalModal()">+ New Journal Entry</button>
    `,
    "invoices-bills":
      state.arApTab === "bills"
        ? `<button type="button" class="btn btn-primary" onclick="openBillModal()">+ New Bill</button>`
        : `<button type="button" class="btn btn-primary" onclick="openInvoiceModal()">+ New Invoice</button>`,
    accounts: `
      <button type="button" class="btn btn-primary" onclick="openAccountModal()">+ New Account</button>
    `,
    reconcile: `
      <button type="button" class="btn btn-secondary" onclick="switchView('banking')">Bank Feed</button>
      <button type="button" class="btn btn-primary" onclick="finishBankReconciliation()">Finish &amp; Reconcile</button>
    `,
    "tax-payroll": `
      <button type="button" class="btn btn-secondary" onclick="window.print()">Print Schedule</button>
      <button type="button" class="btn btn-primary" onclick="switchTaxPayrollTab('payroll')">Run Monthly Payroll</button>
    `,
    "assets-reclassify": `
      <button type="button" class="btn btn-secondary" onclick="switchAssetsReclassifyTab('reclassify')">Reclassify Transactions</button>
      <button type="button" class="btn btn-primary" onclick="switchAssetsReclassifyTab('assets')">Fixed Asset Register</button>
    `,
    "management-pack": `
      ${renderReportHeaderActions("financial-package", {
        start_date: state.reportStartDate,
        end_date: state.reportEndDate,
      })}
    `,
    "income-statement": renderReportHeaderActions("income-statement", {
      start_date: state.reportStartDate,
      end_date: state.reportEndDate,
    }),
    "balance-sheet": renderReportHeaderActions("balance-sheet", {
      as_of_date: state.reportAsOfDate,
    }),
    "cash-flow": `
      <button type="button" class="btn btn-primary" onclick="window.print()">Print / Save PDF</button>
    `,
    "aging-report": `
      <button type="button" class="btn btn-primary" onclick="window.print()">Print / Save PDF</button>
    `,
    "trial-balance": renderReportHeaderActions("trial-balance", {
      as_of_date: state.reportAsOfDate,
    }),
    "transaction-schedule": renderReportHeaderActions("transaction-schedule", {
      start_date: state.reportStartDate,
      end_date: state.reportEndDate,
      account_id: state.scheduleAccountId || "",
      group_by: state.scheduleGroupBy || "account",
      search: state.scheduleSearch || "",
    }),
    "online-hub": `
      <a href="/api/online/snapshot" class="btn btn-secondary" download>Download Backup (.json)</a>
      <button type="button" class="btn btn-primary" onclick="pushClientToCloud()">Sync Books to Cloud</button>
    `,
  };
  headerActions.innerHTML = actionsByView[viewName] || "";
}

function getGreetingHeadline() {
  const hr = new Date().getHours();
  const timeWord = hr < 12 ? "Good morning" : hr < 18 ? "Good afternoon" : "Good evening";
  const acct = (state.firmMeta && state.firmMeta.accountant_name || "").trim();
  return acct ? `${timeWord}, ${acct}` : "Firm Home";
}

function syncActiveSidebarNav(viewName) {
  document.querySelectorAll("#side-nav-firm .nav-item").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.firmView === viewName);
  });
  document.querySelectorAll("#side-nav-books .nav-item").forEach((btn) => {
    if (viewName === "invoices-bills" && btn.dataset.subtab) {
      btn.classList.toggle("active", btn.dataset.subtab === state.arApTab);
    } else {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    }
  });
  if (typeof syncSidebarGroupsForView === "function") {
    syncSidebarGroupsForView(viewName);
  }
}

async function switchView(viewName, extraParams = {}) {
  state.currentView = viewName;
  toggleMobileSidebar(false);
  if (extraParams.accountId !== undefined) {
    state.scheduleAccountId = String(extraParams.accountId || "");
  }
  if (extraParams.bankAccountId !== undefined) {
    state.bankFilterAccountId = String(extraParams.bankAccountId || "");
  }
  if (extraParams.bankStatus !== undefined) {
    state.bankFilterStatus = extraParams.bankStatus;
  }
  if (extraParams.subtab !== undefined) {
    state.arApTab = extraParams.subtab;
  }

  // Highlight active sidebar item and expand its group immediately
  syncActiveSidebarNav(viewName);

  const titles = {
    "firm-home": [
      getGreetingHeadline(),
      "All clients and your practice at a glance",
    ],
    "firm-clients": [
      "Clients",
      "Manage client onboarding, bookkeeping status, financial year ends, and direct workspace access",
    ],
    "practice-reports": [
      "Practice Reports",
      "Cross-client revenue, expenses, and net income summary plus fees billed to clients",
    ],
    "firm-settings": [
      "Practice Settings",
      "Configure your accounting practice name, default home currency, and fiscal year end",
    ],
    dashboard: [
      state.workspaceLevel === "my_firm" ? "My Firm · Dashboard" : "Dashboard",
      "Real-time cash position, P&L summary, and bank feed status",
    ],
    banking: [
      "Bank Transactions",
      "Review imported bank statements, categorize lines inline, or split transactions",
    ],
    rules: [
      "Bank Rules",
      "Automatically match bank statement descriptions and payees to Chart of Accounts categories",
    ],
    reconcile: [
      "Reconcile & Period Lock",
      "Match bank statements to your ledger until Difference is K 0.00, and lock closed periods",
    ],
    journal: [
      "Journal Entries",
      "Review and record balanced double-entry adjustments, accruals, and opening balances",
    ],
    "invoices-bills":
      state.arApTab === "bills"
        ? [
            "Bills",
            "Record vendor bills and post Accounts Payable payments",
          ]
        : [
            "Invoices",
            "Create customer invoices and record Accounts Receivable payments",
          ],
    accounts: [
      "Chart of Accounts",
      "Manage Assets, Liabilities, Equity, Revenue, and Expense accounts",
    ],
    "tax-payroll": [
      "ZRA Tax & Payroll",
      "Effective-dated ZRA VAT, Turnover Tax, Withholding Tax, PAYE, NAPSA, NHIMA, SDL, and Staff Salary Advances",
    ],
    "compliance-calendar": [
      "Compliance Calendar",
      "Monthly ZRA, NAPSA & NHIMA statutory filing deadlines and filing status",
    ],
    "assets-reclassify": [
      "Fixed Assets & Bulk Reclassify",
      "Fixed asset register, straight-line depreciation journals, and accountant bulk transaction reclassification",
    ],
    "management-pack": [
      "Client Management Pack",
      "Branded executive board pack with KPIs, accountant commentary, Profit & Loss, Balance Sheet, Cash Flow, and Aging",
    ],
    "income-statement": [
      "Profit & Loss",
      "Revenue, Cost of Goods Sold, Gross Profit, and Operating Expenses for any date range",
    ],
    "balance-sheet": [
      "Balance Sheet",
      "Assets, Liabilities, and Equity with automatic cumulative Retained Earnings verification",
    ],
    "cash-flow": [
      "Statement of Cash Flows",
      "Cash flows from Operating, Investing, and Financing activities tied to ending bank balances",
    ],
    "aging-report": [
      "AR & AP Aging Summary",
      "Unpaid customer invoices and vendor bills bucketed by Current, 1–30, 31–60, 61–90, and 90+ days",
    ],
    "transaction-schedule": [
      "Transaction Schedules",
      "Audit-ready transaction schedules grouped by Account, Payee, or Chronological order",
    ],
    "trial-balance": [
      "Trial Balance",
      "Verify that total Debits equal total Credits across all accounts",
    ],
    "online-hub": [
      "Cloud, AI & FX",
      "Configure Gemini AI bank statement extraction, live ZMW/USD FX rates, and cloud sync",
    ],
  };

  await renderCurrentView();

  const [t, sub] = titles[viewName] || ["Harness Accounting", ""];
  document.getElementById("view-title").textContent = t;
  document.getElementById("view-subtitle").textContent = sub;
}

async function renderCurrentView() {
  const container = document.getElementById("view-container");
  try {
    await loadClientsAndAccounts();
    updateWorkspaceChrome();
    renderPageHeaderActions();

    if (state.currentView === "firm-home") {
      await renderFirmHome(container);
    } else if (state.currentView === "firm-clients") {
      await renderFirmClients(container);
    } else if (state.currentView === "practice-reports") {
      await renderPracticeReports(container);
    } else if (state.currentView === "firm-settings") {
      await renderFirmSettings(container);
    } else if (state.currentView === "dashboard") {
      await renderDashboard(container);
    } else if (state.currentView === "banking") {
      await renderBanking(container);
    } else if (state.currentView === "rules") {
      await renderRules(container);
    } else if (state.currentView === "reconcile") {
      await renderReconcile(container);
    } else if (state.currentView === "journal") {
      await renderJournal(container);
    } else if (state.currentView === "invoices-bills") {
      await renderInvoicesBills(container);
    } else if (state.currentView === "accounts") {
      await renderAccounts(container);
    } else if (state.currentView === "tax-payroll") {
      await renderTaxPayroll(container);
    } else if (state.currentView === "compliance-calendar") {
      await renderComplianceCalendar(container);
    } else if (state.currentView === "assets-reclassify") {
      await renderAssetsReclassify(container);
    } else if (state.currentView === "management-pack") {
      await renderManagementPack(container);
    } else if (state.currentView === "income-statement") {
      await renderIncomeStatement(container);
    } else if (state.currentView === "balance-sheet") {
      await renderBalanceSheet(container);
    } else if (state.currentView === "cash-flow") {
      await renderCashFlow(container);
    } else if (state.currentView === "aging-report") {
      await renderAgingReport(container);
    } else if (state.currentView === "transaction-schedule") {
      await renderTransactionSchedule(container);
    } else if (state.currentView === "trial-balance") {
      await renderTrialBalance(container);
    } else if (state.currentView === "online-hub") {
      await renderOnlineHub(container);
    }
    syncSidebarGroupsForView(state.currentView);
  syncSelectTitles(document);
  } catch (err) {
    console.error(`[Harness View Error] Error loading view "${state.currentView}":`, err, err && err.stack);
    const stackInfo = err && err.stack ? `<pre style="margin-top:8px;font-size:11px;overflow-x:auto;color:var(--text-muted);">${esc(err.stack)}</pre>` : "";
    container.innerHTML = `<div class="card"><div class="card-body"><div class="form-error-banner">Error loading view: ${esc(err && err.message ? err.message : String(err))}${stackInfo}</div></div></div>`;
  }
}

// ============================================================================
// 6. BANK TRANSACTIONS LIST VIEW (Step 3: Tabs, Inline Categorize + Accept, Pagination)
// ============================================================================

async function renderBanking(container) {
  const qs = new URLSearchParams({
    bank_account_id: state.bankFilterAccountId || "",
    status: state.bankFilterStatus || "unmatched",
    search: state.bankSearch || "",
  });
  const data = await apiGet(`/api/bank/transactions?${qs.toString()}`);
  state.bankTransactions = data.transactions || [];
  const counts = data.counts || { unmatched: 0, categorized: 0, excluded: 0 };
  updateUnmatchedBadge(counts.unmatched || 0);

  const pageInfo = paginateItems(state.bankTransactions, "banking");

  const bankSelectHtml = `
    <option value="">All Bank &amp; Card Accounts</option>
    ${state.bankAccounts
      .map(
        (b) =>
          `<option value="${b.id}" ${String(b.id) === String(state.bankFilterAccountId) ? "selected" : ""}>${esc(b.code)} — ${esc(b.name)} (${fmtCurrency(b.subtype === "Credit Card" && b.balance ? -Math.abs(b.balance) : b.balance)})</option>`
      )
      .join("")}
  `;

  const rowsHtml = pageInfo.slice.length
    ? pageInfo.slice.map((tx) => renderBankTxRow(tx)).join("")
    : `
      <tr>
        <td colspan="7">
          <div class="empty-state">
            <div class="empty-state-text">No bank transactions in this tab yet — Upload a CSV, Excel, or PDF bank statement to categorize your feed.</div>
            <button type="button" class="btn btn-primary" onclick="openUploadModal()">Upload a bank statement</button>
          </div>
        </td>
      </tr>
    `;

  const hasRows = state.bankTransactions.length > 0;
  const matchedCount = state.bankTransactions.filter((t) => t.status === "unmatched" && t.suggested_account_id).length;
  const totalReviewable = Number(counts.unmatched || 0) + Number(counts.categorized || 0);
  const reviewedCount = Number(counts.categorized || 0);
  const reviewPct = totalReviewable > 0 ? Math.round((reviewedCount / totalReviewable) * 100) : 0;
  const emptyTip = "No transactions in this tab";

  container.innerHTML = `
    <!-- 1. Account Selector (max 420px) + Tabs with Counts + Search & Tidy Toolbar -->
    <div class="toolbar" style="flex-direction:column; align-items:stretch; gap:12px;">
      <div style="display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap;">
        <div class="toolbar-group" style="flex-wrap:nowrap;">
          <label for="bank-feed-acc-select" style="white-space:nowrap;">Account</label>
          <select id="bank-feed-acc-select" class="input-sm" onchange="onBankFeedAccountChange(this.value)">
            ${bankSelectHtml}
          </select>
        </div>

        <div class="tab-pills" role="tablist">
          <button type="button" class="tab-pill ${state.bankFilterStatus === "unmatched" ? "active" : ""}" onclick="onBankStatusTab('unmatched')">
            For review (${counts.unmatched || 0})
          </button>
          <button type="button" class="tab-pill ${state.bankFilterStatus === "categorized" ? "active" : ""}" onclick="onBankStatusTab('categorized')">
            Categorized (${counts.categorized || 0})
          </button>
          <button type="button" class="tab-pill ${state.bankFilterStatus === "excluded" ? "active" : ""}" onclick="onBankStatusTab('excluded')">
            Excluded (${counts.excluded || 0})
          </button>
        </div>
      </div>

      <div style="display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap;">
        <div class="toolbar-group" style="flex:1; min-width:200px; max-width:360px;">
          <label for="bank-search-input" class="hidden">Search bank transactions</label>
          <input type="text" id="bank-search-input" class="input-sm" style="width:100%;" placeholder="Filter description or payee..." value="${esc(state.bankSearch)}" oninput="onBankSearchInput(this.value)" />
        </div>

        <div class="toolbar-group" style="margin-left:auto;">
          ${
            state.bankFilterStatus === "unmatched"
              ? `
                <button type="button" class="btn btn-sm btn-primary"
                  ${!hasRows || matchedCount === 0 ? "disabled" : ""}
                  title="${!hasRows ? emptyTip : matchedCount === 0 ? "No matched suggestions ready to accept" : `Accept ${matchedCount} matched transaction(s)`}"
                  onclick="batchAcceptSuggested()">Accept all matched${matchedCount > 0 ? ` (${matchedCount})` : ""}</button>

                <div class="dropdown-wrap">
                  <button type="button" class="btn btn-sm btn-secondary"
                    ${!hasRows ? "disabled" : ""}
                    title="${!hasRows ? emptyTip : "AI matching and categorization tools"}"
                    onclick="event.stopPropagation(); toggleToolbarMenu('bank-ai-menu')">
                    <span>AI assist</span>
                    <svg class="icon-svg-sm" viewBox="0 0 24 24"><polyline points="6 9 12 15 18 9"/></svg>
                  </button>
                  <div id="bank-ai-menu" class="dropdown-menu hidden" role="menu" onclick="event.stopPropagation()">
                    <button type="button" class="qb-menu-item" role="menuitem" onclick="closeToolbarMenus(); runGeminiAutoMatch();">Auto-Match with Gemini</button>
                    <button type="button" class="qb-menu-item" role="menuitem" onclick="closeToolbarMenus(); runAiSmartCategorize();">AI Categorize</button>
                  </div>
                </div>

                <div class="dropdown-wrap">
                  <button type="button" class="btn btn-sm btn-secondary"
                    ${!hasRows ? "disabled" : ""}
                    title="${!hasRows ? emptyTip : "Share or export uncategorized lines"}"
                    onclick="event.stopPropagation(); toggleToolbarMenu('bank-share-menu')">
                    <span>Share</span>
                    <svg class="icon-svg-sm" viewBox="0 0 24 24"><polyline points="6 9 12 15 18 9"/></svg>
                  </button>
                  <div id="bank-share-menu" class="dropdown-menu hidden" role="menu" onclick="event.stopPropagation()">
                    <button type="button" class="qb-menu-item" role="menuitem" onclick="closeToolbarMenus(); copyAskMyClientSheet();">Ask My Client (Copy)</button>
                    <button type="button" class="qb-menu-item" role="menuitem" onclick="closeToolbarMenus(); exportAskMyClientCsv();">Uncategorized (.csv)</button>
                  </div>
                </div>
              `
              : ""
          }
        </div>
      </div>

      <div style="display:flex; align-items:center; justify-content:space-between; font-size:12px; color:var(--text-muted);">
        <span></span>
        <button type="button" class="link-green" style="background:none; border:none; padding:0; font-size:12px;" onclick="showToast('Shortcuts: J/K or ↑/↓ move rows · Enter opens category · Esc closes')" title="J/K or Arrow keys to navigate rows, Enter to categorize, Esc to close">
          Keyboard shortcuts
        </button>
      </div>
    </div>

    ${
      totalReviewable > 0
        ? `
      <div class="bank-progress-bar-wrap">
        <span><strong>${reviewedCount}</strong> of <strong>${totalReviewable}</strong> reviewed (${reviewPct}%)</span>
        <div class="bank-progress-track">
          <div class="bank-progress-fill" style="width:${reviewPct}%;"></div>
        </div>
      </div>
    `
        : ""
    }

    <!-- Optional Quick Add Manual Bank Line Bar -->
    <div id="quick-add-bank-bar" class="card hidden">
      <div class="card-body">
        <form id="form-quick-bank" onsubmit="submitQuickBankTx(event)" style="display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end;">
          <div class="form-group">
            <label for="qb-date">Date</label>
            <input type="date" id="qb-date" required value="${new Date().toISOString().slice(0, 10)}" />
          </div>
          <div class="form-group" style="flex:1.5;min-width:180px;">
            <label for="qb-desc">Bank Description *</label>
            <input type="text" id="qb-desc" required placeholder="e.g., ACH DEPOSIT CLIENT / VENDOR CHARGE" />
          </div>
          <div class="form-group" style="flex:1;min-width:140px;">
            <label for="qb-payee">Payee</label>
            <input type="text" id="qb-payee" placeholder="Payee name" />
          </div>
          <div class="form-group" style="width:140px;">
            <label for="qb-amount">Amount (+In / -Out) *</label>
            <input type="number" step="0.01" id="qb-amount" required placeholder="-125.00" />
          </div>
          <div class="form-group form-field-account" style="flex:1.4;min-width:280px;">
            <label for="qb-account">Category (Optional immediate post)</label>
            ${renderAccountCombobox({
              id: "qb-account",
              placeholder: "— None (Categorize later) —",
              ariaLabel: "Category"
            })}
          </div>
          <button type="submit" class="btn btn-primary">Save Line</button>
        </form>
      </div>
    </div>

    <!-- Gemini Auto-Match suggestions (shown after clicking "Auto-Match with Gemini") -->
    ${state.bankFilterStatus === "unmatched" ? renderGeminiMatchPanel() : ""}

    <!-- Single White Card Table with Sticky Header & Pagination -->
    <div class="card">
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th style="width:105px;">Date</th>
              <th style="width:22%;">Description</th>
              <th style="width:15%;">Payee</th>
              <th style="width:22%;">Category Account</th>
              <th style="width:11%;">Status</th>
              <th class="num" style="width:12%;">Amount</th>
              <th class="num" style="width:13%;">Action</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
      ${renderPaginationFooter(pageInfo, "banking")}
    </div>
  `;
}

function renderBankTxRow(tx) {
  const isPos = Number(tx.amount) >= 0;
  const amountClass = isPos ? "amount-pos" : "amount-neg";
  const formattedAmt = fmtCurrency(tx.amount, { explicitSign: true });

  if (tx.status === "unmatched") {
    const selectedAccId = tx.suggested_account_id || "";
    const statusChip = tx.rule_name
      ? `<span class="badge badge-blue">Rule: ${esc(tx.rule_name)}</span>`
      : `<span class="badge badge-amber">To review</span>`;

    return `
      <tr id="bank-row-${tx.id}">
        <td class="nowrap">${esc(tx.tx_date)}</td>
        <td>
          <div style="font-weight:600;">${esc(tx.description)}</div>
          <div style="font-size:12px;color:var(--text-muted);">${esc(tx.bank_account_code)} · ${esc(tx.bank_account_name)}</div>
        </td>
        <td style="min-width:130px;">
          <input type="text" id="tx-payee-${tx.id}" class="input-sm" aria-label="Payee" style="width:100%;" value="${esc(tx.payee || "")}" placeholder="Payee" />
        </td>
        <td style="min-width:240px;">
          ${renderAccountCombobox({
            id: `tx-acc-${tx.id}`,
            value: selectedAccId,
            excludeIds: [tx.bank_account_id],
            placeholder: "— Select Category —",
            className: "combobox-sm",
            ariaLabel: "Category Account"
          })}
        </td>
        <td>${statusChip}</td>
        <td class="num ${amountClass}">${formattedAmt}</td>
        <td class="num">
          <div class="row-actions">
            <button type="button" class="btn btn-sm btn-primary" onclick="postSingleBankTx(${tx.id})">Accept</button>
            <button type="button" class="btn btn-sm btn-secondary" title="Ask Gemini to match this line" onclick="runGeminiAutoMatch(${tx.id})">Match</button>
            <div class="dropdown-wrap" style="position:relative;display:inline-block;">
              <button type="button" class="btn btn-sm btn-secondary btn-icon-more" title="More options" onclick="event.stopPropagation(); toggleRowMenu(this)">⋯</button>
              <div class="dropdown-menu row-action-menu hidden" onclick="event.stopPropagation()">
                <button type="button" class="qb-menu-item" onclick="openSplitModal(${tx.id})">Split Transaction</button>
                <button type="button" class="qb-menu-item" onclick="excludeBankTx(${tx.id})">Exclude from Books</button>
              </div>
            </div>
          </div>
        </td>
      </tr>
    `;
  }

  let catLabel = "—";
  let statusBadge = `<span class="badge badge-gray">Excluded</span>`;
  if (tx.status === "categorized") {
    statusBadge = `<span class="badge badge-green">Reconciled</span>`;
    if (tx.splits && tx.splits.length > 1) {
      catLabel = `Split (${tx.splits.length} lines)`;
    } else if (tx.splits && tx.splits.length === 1) {
      const spAcc = state.accounts.find((a) => a.id === tx.splits[0].account_id);
      catLabel = spAcc ? `${esc(spAcc.code)} — ${esc(spAcc.name)}` : "Categorized";
    }
  }

  return `
    <tr>
      <td>${esc(tx.tx_date)}</td>
      <td>
        <div style="font-weight:600;">${esc(tx.description)}</div>
        <div style="font-size:12px;color:var(--text-muted);">${esc(tx.bank_account_code)} · ${esc(tx.bank_account_name)}</div>
      </td>
      <td>${esc(tx.payee || "—")}</td>
      <td>${catLabel}</td>
      <td>${statusBadge}</td>
      <td class="num ${amountClass}">${formattedAmt}</td>
      <td class="num">
        <div style="display:inline-flex;gap:6px;">
          <button type="button" class="btn btn-sm btn-secondary" onclick="openEntityHistory('bank_transaction', ${tx.id}, 'Bank Tx #${tx.id}')">History</button>
          <button type="button" class="btn btn-sm btn-secondary" onclick="undoBankTx(${tx.id})">Undo</button>
          <button type="button" class="btn btn-sm btn-secondary" onclick="deleteBankTx(${tx.id})">Delete</button>
        </div>
      </td>
    </tr>
  `;
}

function onBankFeedAccountChange(val) {
  state.bankFilterAccountId = val;
  state.pages.banking = 1;
  renderCurrentView();
}

function onBankStatusTab(status) {
  state.bankFilterStatus = status;
  state.pages.banking = 1;
  renderCurrentView();
}

let searchDebounce = null;
function onBankSearchInput(val) {
  state.bankSearch = val;
  state.pages.banking = 1;
  clearTimeout(searchDebounce);
  searchDebounce = setTimeout(() => {
    renderCurrentView();
  }, 240);
}

function toggleQuickAddBankTx() {
  const bar = document.getElementById("quick-add-bank-bar");
  if (bar) bar.classList.toggle("hidden");
}

async function copyAskMyClientSheet() {
  const unmatched = (state.bankTransactions || []).filter((t) => t.status === "unmatched");
  if (!unmatched.length) {
    showToast("No uncategorized bank transactions to export.", true);
    return;
  }
  const clientName = (state.activeClient && state.activeClient.name) || "Client";
  const curr = (state.activeClient && state.activeClient.currency) || "ZMW";
  const lines = [
    `CLIENT CLARIFICATION SHEET — ${clientName}`,
    `Please reply with the nature/purpose of the ${unmatched.length} bank transaction(s) below:`,
    `Date\tBank Description\tAmount (${curr})\tClient Clarification / Vendor`,
    ...unmatched.map(
      (t) => `${t.tx_date}\t${t.description}\t${fmtMoney(t.amount, curr)}\t[Please specify]`
    ),
  ];
  const text = lines.join("\n");
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
    }
    showToast(`Copied ${unmatched.length} uncategorized item(s) to clipboard for WhatsApp / Email.`);
  } catch (_) {
    showToast(`Prepared ${unmatched.length} uncategorized item(s).`);
  }
}

function exportAskMyClientCsv() {
  const unmatched = (state.bankTransactions || []).filter((t) => t.status === "unmatched");
  if (!unmatched.length) {
    showToast("No uncategorized bank transactions to export.", true);
    return;
  }
  const curr = (state.activeClient && state.activeClient.currency) || "ZMW";
  const rows = [
    ["Date", "Bank Account", "Bank Description", "Payee", `Amount (${curr})`, "Client Clarification / Purpose", "Receipt Attached (Y/N)"],
    ...unmatched.map((t) => [
      t.tx_date || "",
      `${t.bank_account_code || ""} ${t.bank_account_name || ""}`.trim(),
      t.description || "",
      t.payee || "",
      Number(t.amount || 0).toFixed(2),
      "",
      "",
    ]),
  ];
  const csvContent = rows
    .map((r) => r.map((cell) => `"${String(cell).replace(/"/g, '""')}"`).join(","))
    .join("\n");
  const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  const clientSlug = (state.activeClient && state.activeClient.id) || "client";
  a.href = url;
  a.download = `Ask_My_Client_Uncategorized_${clientSlug}.csv`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
  showToast(`Downloaded Ask My Client CSV (${unmatched.length} items).`);
}

async function submitQuickBankTx(e) {
  e.preventDefault();
  const bankAccId =
    state.bankFilterAccountId ||
    (state.bankAccounts[0] && state.bankAccounts[0].id);
  if (!bankAccId) {
    showToast("Please select a Bank Account first.", true);
    return;
  }
  try {
    await apiPost("/api/bank/manual-transaction", {
      bank_account_id: Number(bankAccId),
      tx_date: document.getElementById("qb-date").value,
      description: document.getElementById("qb-desc").value,
      payee: document.getElementById("qb-payee").value,
      amount: Number(document.getElementById("qb-amount").value),
      account_id: document.getElementById("qb-account").value || null,
    });
    showToast("Bank transaction added.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function postSingleBankTx(txId) {
  const accSel = document.getElementById(`tx-acc-${txId}`);
  const payeeInput = document.getElementById(`tx-payee-${txId}`);
  const accId = accSel ? accSel.value : "";
  if (!accId) {
    showToast("Please select a category account before accepting.", true);
    return;
  }
  try {
    await apiPost("/api/bank/categorize", {
      tx_id: txId,
      account_id: Number(accId),
      payee: payeeInput ? payeeInput.value : "",
    });
    showToast("Transaction accepted and posted to General Ledger.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function batchAcceptSuggested() {
  const items = [];
  for (const tx of state.bankTransactions) {
    if (tx.status !== "unmatched") continue;
    const accEl = document.getElementById(`tx-acc-${tx.id}`);
    const payeeEl = document.getElementById(`tx-payee-${tx.id}`);
    const chosenAcc = accEl ? accEl.value : tx.suggested_account_id;
    if (chosenAcc) {
      items.push({
        tx_id: tx.id,
        account_id: Number(chosenAcc),
        payee: payeeEl ? payeeEl.value : tx.payee,
        memo: tx.description,
      });
    }
  }
  if (!items.length) {
    showToast("No transactions have a selected or rule-matched category yet.", true);
    return;
  }
  try {
    const res = await apiPost("/api/bank/batch-categorize", { items });
    showToast(`Accepted ${res.posted_count} transaction(s) into the General Ledger.`);
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function undoBankTx(txId) {
  try {
    await apiPost("/api/bank/uncategorize", { tx_id: txId });
    showToast("Transaction moved back to For review.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function excludeBankTx(txId) {
  try {
    await apiPost("/api/bank/exclude", { tx_id: txId });
    showToast("Transaction excluded from General Ledger.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function deleteBankTx(txId) {
  try {
    await apiDelete(`/api/bank-transaction/${txId}`);
    showToast("Bank transaction deleted.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

// ============================================================================
// 7. INVOICES & BILLS LIST VIEW (Step 3: Filter Row, Single White Table, Status Chips, Pagination)
// ============================================================================

async function renderInvoicesBills(container) {
  const [invData, billData] = await Promise.all([
    apiGet("/api/invoices"),
    apiGet("/api/bills"),
  ]);
  const invoices = invData.invoices || [];
  const bills = billData.bills || [];
  const defaultBankId = state.bankAccounts[0] ? state.bankAccounts[0].id : "";

  const bankOpts = state.bankAccounts
    .map(
      (b) =>
        `<option value="${b.id}" ${b.id === defaultBankId ? "selected" : ""}>${esc(b.code)} — ${esc(b.name)}</option>`
    )
    .join("");

  const isCreditsFx = state.arApTab === "credits-fx";
  if (isCreditsFx) {
    const [creditsData, whtRecData] = await Promise.all([
      apiGet("/api/customer-credits").catch(() => ({ credits: [], total_open_credits: 0 })),
      apiGet("/api/wht-receivable").catch(() => ({ certificates: [], total_wht_receivable: 0 })),
    ]);
    const credits = creditsData.credits || [];
    const certs = whtRecData.certificates || [];
    const openInvoices = invoices.filter((i) => i.status === "sent");
    const openInvOpts = openInvoices.map((i) => `<option value="${i.id}">${esc(i.invoice_number)} · ${esc(i.customer_name)} (Open: ${fmtCurrency(Number(i.total) - Number(i.amount_paid || 0))})</option>`).join("");
    const todayStr = new Date().toISOString().slice(0, 10);

    container.innerHTML = `
      <div class="toolbar">
        <div class="toolbar-group">
          <div class="tab-pills" role="tablist">
            <button type="button" class="tab-pill" onclick="switchView('invoices-bills', {subtab: 'invoices'})">Invoices (${invoices.length})</button>
            <button type="button" class="tab-pill" onclick="switchView('invoices-bills', {subtab: 'bills'})">Bills (${bills.length})</button>
            <button type="button" class="tab-pill active" onclick="switchView('invoices-bills', {subtab: 'credits-fx'})">Credits, Retainers &amp; FX</button>
          </div>
        </div>
      </div>

      <div class="kpi-grid" style="margin-bottom:20px;">
        <div class="kpi-card">
          <div class="kpi-label">Open Customer Credits &amp; Retainers (2500)</div>
          <div class="kpi-value">${fmtCurrency(creditsData.total_open_credits || 0)}</div>
          <div><span class="chip chip-blue">${credits.filter((c) => c.status === "open").length} open credits</span></div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">WHT Receivable Tax Credits (1360)</div>
          <div class="kpi-value">${fmtCurrency(whtRecData.total_wht_receivable || 0)}</div>
          <div><span class="chip chip-green">${certs.length} ZRA certificates</span></div>
        </div>
      </div>

      <!-- 1. Customer Credit Notes & Retainers -->
      <div class="card" style="margin-bottom:20px;">
        <div class="card-header">
          <div>
            <div class="card-title">Customer Credit Notes, Retainers &amp; Overpayments (2500 / 4900)</div>
            <div class="card-subtitle">Issue credit notes against invoices, record unearned client retainers, and apply open credits to unpaid invoices</div>
          </div>
        </div>
        <div class="card-body" style="border-bottom:1px solid var(--border-row); display:grid; grid-template-columns:repeat(auto-fit, minmax(340px, 1fr)); gap:16px;">
          <form onsubmit="submitCreditNote(event)" style="display:grid; grid-template-columns:1fr 1fr; gap:10px; align-items:end; padding:12px; background:var(--page-bg); border-radius:8px; border:1px solid var(--border-row);">
            <div style="grid-column:span 2; font-weight:700; font-size:13px;">Issue Credit Note (Dr 4900 / Cr AR or 2500)</div>
            <div class="form-field"><label for="cn-num">Credit Note # *</label><input id="cn-num" class="form-input" required value="CN-${Math.floor(100 + Math.random() * 899)}" /></div>
            <div class="form-field"><label for="cn-date">Date *</label><input type="date" id="cn-date" class="form-input" required value="${todayStr}" /></div>
            <div class="form-field"><label for="cn-customer">Customer *</label><input id="cn-customer" class="form-input" required placeholder="Customer name" /></div>
            <div class="form-field"><label for="cn-amount">Amount (Excl. VAT) *</label><input type="number" step="0.01" min="0.01" id="cn-amount" class="form-input" required placeholder="500.00" /></div>
            <div class="form-field"><label for="cn-tax">VAT Treatment</label><select id="cn-tax" class="form-select"><option value="OUT_OF_SCOPE">No VAT</option><option value="VAT_STANDARD">Standard VAT 16%</option></select></div>
            <div class="form-field"><label for="cn-inv">Apply to Invoice (Optional)</label><select id="cn-inv" class="form-select"><option value="">— Hold as Unapplied Credit —</option>${openInvOpts}</select></div>
            <div class="form-field" style="grid-column:span 2;"><label for="cn-reason">Reason</label><input id="cn-reason" class="form-input" placeholder="e.g., Billing adjustment / discount" /></div>
            <div style="grid-column:span 2;"><button type="submit" class="btn btn-primary btn-sm">Issue Credit Note</button></div>
          </form>

          <form onsubmit="submitCustomerRetainer(event)" style="display:grid; grid-template-columns:1fr 1fr; gap:10px; align-items:end; padding:12px; background:var(--page-bg); border-radius:8px; border:1px solid var(--border-row);">
            <div style="grid-column:span 2; font-weight:700; font-size:13px;">Record Client Retainer / Deposit (Dr Bank / Cr 2500)</div>
            <div class="form-field"><label for="ret-num">Retainer Ref # *</label><input id="ret-num" class="form-input" required value="RET-${Math.floor(100 + Math.random() * 899)}" /></div>
            <div class="form-field"><label for="ret-date">Date *</label><input type="date" id="ret-date" class="form-input" required value="${todayStr}" /></div>
            <div class="form-field"><label for="ret-customer">Customer *</label><input id="ret-customer" class="form-input" required placeholder="Customer name" /></div>
            <div class="form-field"><label for="ret-amount">Deposit Amount *</label><input type="number" step="0.01" min="0.01" id="ret-amount" class="form-input" required placeholder="5000.00" /></div>
            <div class="form-field" style="grid-column:span 2;"><label for="ret-bank">Deposit Bank Account *</label><select id="ret-bank" class="form-select" required>${bankOpts}</select></div>
            <div class="form-field" style="grid-column:span 2;"><label for="ret-reason">Description / Matter</label><input id="ret-reason" class="form-input" placeholder="e.g., Legal retainer deposit" /></div>
            <div style="grid-column:span 2;"><button type="submit" class="btn btn-primary btn-sm">Record Retainer</button></div>
          </form>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>Ref #</th><th>Type</th><th>Customer</th><th>Date</th><th class="num">Amount</th><th class="num">Remaining</th><th>Status</th><th class="num">Apply to Open Invoice</th></tr>
            </thead>
            <tbody>
              ${credits.length === 0 ? `<tr><td colspan="8" style="text-align:center; padding:18px; color:var(--text-muted);">No customer credit notes, retainers, or overpayments recorded yet.</td></tr>` : credits.map((c) => `
                <tr>
                  <td><strong>${esc(c.credit_number)}</strong></td>
                  <td><span class="badge badge-blue">${esc(c.credit_type)}</span></td>
                  <td>${esc(c.customer_name)}</td>
                  <td>${esc(c.issue_date)}</td>
                  <td class="num">${fmtCurrency(c.amount)}</td>
                  <td class="num font-semibold">${fmtCurrency(c.balance_remaining)}</td>
                  <td><span class="badge ${c.status === "open" ? "badge-orange" : "badge-green"}">${esc(c.status)}</span></td>
                  <td class="num">
                    ${c.status === "open" && openInvoices.length > 0 ? `
                      <div style="display:inline-flex; gap:6px; align-items:center;">
                        <select id="apply-cr-inv-${c.id}" class="input-sm">${openInvOpts}</select>
                        <button type="button" class="btn btn-sm btn-primary" onclick="applyCreditToInvoiceUI(${c.id})">Apply</button>
                      </div>
                    ` : `<span style="font-size:12px; color:var(--text-muted);">${c.status === "applied" ? "Fully Applied" : "No open invoices"}</span>`}
                  </td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>

      <!-- 2. WHT Receivable Certificate Register (1360) -->
      <div class="card" style="margin-bottom:20px;">
        <div class="card-header">
          <div>
            <div class="card-title">Withholding Tax (WHT) Receivable Certificate Register (Account 1360)</div>
            <div class="card-subtitle">WHT deducted by customers on invoice payments — claimable as tax credit against annual Corporate Income Tax</div>
          </div>
          <span class="chip chip-green">Total Creditable: ${fmtCurrency(whtRecData.total_wht_receivable || 0)}</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Date</th><th>Invoice #</th><th>Customer</th><th>ZRA Certificate #</th><th class="num">Gross Invoice</th><th class="num">WHT Credit (1360)</th></tr></thead>
            <tbody>
              ${certs.length === 0 ? `<tr><td colspan="6" style="text-align:center; padding:18px; color:var(--text-muted);">No WHT Receivable certificates recorded yet. Enter WHT Withheld when receiving an invoice payment.</td></tr>` : certs.map((c) => `
                <tr>
                  <td>${esc(c.payment_date)}</td>
                  <td><strong>${esc(c.invoice_number || `#${c.invoice_id}`)}</strong></td>
                  <td>${esc(c.customer_name)}</td>
                  <td><code>${esc(c.certificate_number || "—")}</code></td>
                  <td class="num">${fmtCurrency(c.gross_invoice_amount)}</td>
                  <td class="num font-semibold">${fmtCurrency(c.wht_amount)}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>

      <!-- 3. IAS 21 Period-End FX Revaluation -->
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">IAS 21 Period-End Foreign Currency Revaluation (4850 Gain / 6950 Loss)</div>
            <div class="card-subtitle">Revalue open foreign-currency AR invoices and AP bills at period-end closing spot rate</div>
          </div>
        </div>
        <div class="card-body">
          <div style="display:flex; flex-wrap:wrap; gap:12px; align-items:flex-end;">
            <div class="form-field"><label for="fxr-date">As-Of Date</label><input type="date" id="fxr-date" class="form-input" value="${todayStr}" /></div>
            <div class="form-field"><label for="fxr-curr">Foreign Currency</label><select id="fxr-curr" class="form-select"><option value="USD">USD</option><option value="ZAR">ZAR</option><option value="EUR">EUR</option><option value="GBP">GBP</option></select></div>
            <div class="form-field"><label for="fxr-rate">Closing Spot Rate (to Home)</label><input type="number" step="0.0001" min="0.0001" id="fxr-rate" class="form-input" placeholder="e.g. 27.50" /></div>
            <button type="button" class="btn btn-secondary" onclick="previewFxRevalUI()">Preview Unrealized Gain/Loss</button>
            <button type="button" class="btn btn-primary" onclick="postFxRevalUI()">Post IAS 21 Revaluation JE</button>
          </div>
          <div id="fx-reval-preview-box" style="margin-top:14px;"></div>
        </div>
      </div>
    `;
    return;
  }

  const isBills = state.arApTab === "bills";
  const rawList = isBills ? bills : invoices;
  const todayIso = new Date().toISOString().slice(0, 10);

  const q = (state.arApSearch || "").toLowerCase().trim();
  const filtered = rawList.filter((item) => {
    const num = String(item.invoice_number || item.bill_number || "").toLowerCase();
    const party = String(item.customer_name || item.vendor_name || "").toLowerCase();
    if (q && !num.includes(q) && !party.includes(q)) return false;
    if (state.arApStatusFilter === "paid" && item.status !== "paid") return false;
    if (state.arApStatusFilter === "open" && item.status === "paid") return false;
    return true;
  });

  const pageKey = isBills ? "bills" : "invoices";
  const pageInfo = paginateItems(filtered, pageKey);

  const rowsHtml = pageInfo.slice.length
    ? pageInfo.slice
        .map((item) => {
          const docNum = isBills ? item.bill_number : item.invoice_number;
          const partyName = isBills ? item.vendor_name : item.customer_name;
          const isVoid = item.status === "void";
          const isPaid = item.status === "paid";
          const isOverdue = !isPaid && !isVoid && item.due_date && item.due_date < todayIso;
          const statusChip = isVoid
            ? `<span class="badge badge-orange">Void / Reversed</span>`
            : isPaid
            ? `<span class="badge badge-green">Paid</span>`
            : isOverdue
            ? `<span class="badge badge-amber">Overdue</span>`
            : `<span class="badge badge-amber">Due soon</span>`;

          let actionHtml = "";
          const histBtn = `<button type="button" class="btn btn-sm btn-secondary" onclick="openEntityHistory('${isBills ? "bill" : "invoice"}', ${item.id}, '${esc(docNum)}')">History</button>`;
          if (isVoid) {
            actionHtml = `<div style="display:inline-flex;gap:6px;align-items:center;"><span style="font-size:12px;color:var(--text-muted);">Void / Reversed</span>${histBtn}</div>`;
          } else if (!isPaid) {
            actionHtml = `<div style="display:inline-flex;gap:6px;align-items:center;">
                <select id="pay-${isBills ? "bill" : "inv"}-bank-${item.id}" class="input-sm" aria-label="Payment Bank Account">${bankOpts}</select>
                <button type="button" class="btn btn-sm btn-secondary" onclick="${isBills ? `markBillPaid(${item.id})` : `openReceivePaymentModal(${item.id}, '${esc(docNum)}', '${esc(partyName)}', ${Number(item.total) - Number(item.amount_paid || 0)}, '${esc(item.currency || "ZMW")}', ${Number(item.fx_rate || 1)})`}">
                  ${isBills ? "Pay Bill" : "Receive Payment"}
                </button>
                <button type="button" class="btn btn-sm btn-secondary" onclick="openReverseDocModal('${isBills ? "bill" : "invoice"}', ${item.id}, '${esc(docNum)}')">
                  Reverse Entry
                </button>
                ${histBtn}
              </div>`;
          } else {
            actionHtml = `<div style="display:inline-flex;gap:6px;align-items:center;">
                <span style="font-size:12px;color:var(--text-muted);">Paid ${esc(item.paid_date || "")}</span>
                <button type="button" class="btn btn-sm btn-secondary" onclick="openReverseDocModal('${isBills ? "bill" : "invoice"}', ${item.id}, '${esc(docNum)}')">
                  Reverse Entry
                </button>
                ${histBtn}
              </div>`;
          }

          return `
            <tr>
              <td><strong>${esc(docNum)}</strong></td>
              <td>${esc(partyName)}</td>
              <td>${esc(item.issue_date)}</td>
              <td>${esc(item.due_date)}</td>
              <td>${statusChip}</td>
              <td class="num"><strong>${fmtCurrency(item.total)}</strong></td>
              <td class="num">${actionHtml}</td>
            </tr>
          `;
        })
        .join("")
    : `
      <tr>
        <td colspan="7">
          <div class="empty-state">
            <div class="empty-state-text">
              ${isBills ? "No vendor bills found — Record a bill to track Accounts Payable." : "No customer invoices found — Create your first invoice to track Accounts Receivable."}
            </div>
            <button type="button" class="btn btn-primary" onclick="${isBills ? "openBillModal()" : "openInvoiceModal()"}">
              ${isBills ? "+ New Bill" : "+ New Invoice"}
            </button>
          </div>
        </td>
      </tr>
    `;

  container.innerHTML = `
    <div class="toolbar">
      <div class="toolbar-group">
        <div class="tab-pills" role="tablist">
          <button type="button" class="tab-pill ${!isBills ? "active" : ""}" onclick="switchView('invoices-bills', {subtab: 'invoices'})">
            Invoices (${invoices.length})
          </button>
          <button type="button" class="tab-pill ${isBills ? "active" : ""}" onclick="switchView('invoices-bills', {subtab: 'bills'})">
            Bills (${bills.length})
          </button>
          <button type="button" class="tab-pill" onclick="switchView('invoices-bills', {subtab: 'credits-fx'})">
            Credits, Retainers &amp; FX
          </button>
        </div>

        <label for="arap-status-select">Status</label>
        <select id="arap-status-select" class="input-sm" onchange="state.arApStatusFilter=this.value; renderCurrentView();">
          <option value="all" ${state.arApStatusFilter === "all" ? "selected" : ""}>All Statuses</option>
          <option value="open" ${state.arApStatusFilter === "open" ? "selected" : ""}>Open / Overdue</option>
          <option value="paid" ${state.arApStatusFilter === "paid" ? "selected" : ""}>Paid</option>
        </select>
      </div>

      <div class="toolbar-group">
        <label for="arap-search-input" class="hidden">Search ${isBills ? "bills" : "invoices"}</label>
        <input type="text" id="arap-search-input" class="input-sm" placeholder="Search ${isBills ? "vendor or bill #" : "customer or invoice #"}..." value="${esc(state.arApSearch)}" oninput="state.arApSearch=this.value; renderCurrentView();" />
      </div>
    </div>

    <div class="card">
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>${isBills ? "Bill #" : "Invoice #"}</th>
              <th>${isBills ? "Vendor" : "Customer"}</th>
              <th>Issue Date</th>
              <th>Due Date</th>
              <th>Status</th>
              <th class="num">Amount</th>
              <th class="num">Action</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
      ${renderPaginationFooter(pageInfo, pageKey)}
    </div>
  `;
}

function openInvoiceModal() {
  showModalError("err-invoice", "");
  const today = new Date().toISOString().slice(0, 10);
  document.getElementById("inv-num").value = `INV-${Math.floor(1001 + Math.random() * 899)}`;
  document.getElementById("inv-customer").value = "";
  document.getElementById("inv-date").value = today;
  document.getElementById("inv-due").value = today;
  document.getElementById("inv-desc").value = "";
  populateAccountCombobox("inv-acc", { filterTypes: ["Revenue"], placeholder: "— Select Revenue Account —", required: true });
  document.getElementById("inv-amt").value = "";
  const taxEl = document.getElementById("inv-tax-code");
  if (taxEl) taxEl.value = "OUT_OF_SCOPE";
  document.getElementById("modal-invoice").showModal();
}

function openBillModal() {
  showModalError("err-bill", "");
  const today = new Date().toISOString().slice(0, 10);
  document.getElementById("bill-num").value = `BILL-${Math.floor(201 + Math.random() * 799)}`;
  document.getElementById("bill-vendor").value = "";
  const tpinEl = document.getElementById("bill-vendor-tpin");
  if (tpinEl) tpinEl.value = "";
  document.getElementById("bill-date").value = today;
  document.getElementById("bill-due").value = today;
  document.getElementById("bill-desc").value = "";
  populateAccountCombobox("bill-acc", { filterTypes: ["Expense", "Asset"], placeholder: "— Select Expense / Asset Account —", required: true });
  document.getElementById("bill-amt").value = "";
  const taxEl = document.getElementById("bill-tax-code");
  if (taxEl) taxEl.value = "OUT_OF_SCOPE";
  const whtEl = document.getElementById("bill-wht-category");
  if (whtEl) whtEl.value = "";
  document.getElementById("modal-bill").showModal();
}

async function markInvoicePaid(invId) {
  const bankId = document.getElementById(`pay-inv-bank-${invId}`).value;
  try {
    await apiPost("/api/invoices/pay", {
      invoice_id: invId,
      payment_date: new Date().toISOString().slice(0, 10),
      deposit_account_id: Number(bankId),
    });
    showToast("Invoice payment recorded in General Ledger.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

function openReceivePaymentModal(invId, invNum, customerName, openBal, currency, origFxRate) {
  showModalError("err-receive-payment", "");
  document.getElementById("rp-invoice-id").value = String(invId);
  document.getElementById("rp-modal-title").textContent = `Receive Payment — ${invNum}`;
  document.getElementById("rp-summary").textContent = `${customerName} · Open Balance: ${fmtCurrency(openBal)}` + (currency && currency !== "ZMW" ? ` (${currency}, booked @ ${origFxRate})` : "");
  document.getElementById("rp-date").value = new Date().toISOString().slice(0, 10);
  const bankSelect = document.getElementById("rp-bank-acc");
  const rowBankEl = document.getElementById(`pay-inv-bank-${invId}`);
  const preselected = rowBankEl ? rowBankEl.value : (state.bankAccounts[0] ? String(state.bankAccounts[0].id) : "");
  bankSelect.innerHTML = state.bankAccounts
    .map((b) => `<option value="${b.id}" ${String(b.id) === preselected ? "selected" : ""}>${esc(b.code)} — ${esc(b.name)}</option>`)
    .join("");
  document.getElementById("rp-cash").value = "";
  document.getElementById("rp-wht").value = "0";
  document.getElementById("rp-wht-cert").value = "";
  document.getElementById("rp-fx-rate").value = currency && currency !== "ZMW" ? String(origFxRate || "") : "";
  document.getElementById("modal-receive-payment").showModal();
}

async function submitCreditNote(e) {
  e.preventDefault();
  try {
    await apiPost("/api/customer-credits/credit-note", {
      credit_number: document.getElementById("cn-num").value.trim(),
      customer_name: document.getElementById("cn-customer").value.trim(),
      issue_date: document.getElementById("cn-date").value,
      amount: Number(document.getElementById("cn-amount").value || 0),
      tax_code: document.getElementById("cn-tax").value,
      original_invoice_id: document.getElementById("cn-inv").value ? Number(document.getElementById("cn-inv").value) : null,
      reason: document.getElementById("cn-reason").value.trim(),
    });
    showToast("Credit note issued and posted to General Ledger.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function submitCustomerRetainer(e) {
  e.preventDefault();
  try {
    await apiPost("/api/customer-credits/retainer", {
      credit_number: document.getElementById("ret-num").value.trim(),
      customer_name: document.getElementById("ret-customer").value.trim(),
      issue_date: document.getElementById("ret-date").value,
      amount: Number(document.getElementById("ret-amount").value || 0),
      deposit_account_id: Number(document.getElementById("ret-bank").value),
      reason: document.getElementById("ret-reason").value.trim(),
    });
    showToast("Customer retainer recorded in 2500 Unearned Revenue.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function applyCreditToInvoiceUI(creditId) {
  const invId = Number(document.getElementById(`apply-cr-inv-${creditId}`).value || 0);
  if (!invId) return;
  try {
    const res = await apiPost("/api/customer-credits/apply", {
      credit_id: creditId,
      invoice_id: invId,
      apply_date: new Date().toISOString().slice(0, 10),
    });
    showToast(`Applied ${fmtCurrency(res.applied_amount)} to invoice (Journal #${res.journal_entry_id}).`);
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function previewFxRevalUI() {
  const asOf = document.getElementById("fxr-date").value;
  const curr = document.getElementById("fxr-curr").value;
  const rate = Number(document.getElementById("fxr-rate").value || 0);
  const box = document.getElementById("fx-reval-preview-box");
  if (!rate || rate <= 0) {
    showToast("Enter a positive closing FX rate first.", true);
    return;
  }
  try {
    const data = await apiGet(`/api/fx/revaluation-preview?as_of_date=${encodeURIComponent(asOf)}&currency=${encodeURIComponent(curr)}&closing_fx_rate=${rate}`);
    const items = data.items || [];
    if (!items.length) {
      box.innerHTML = `<div style="padding:12px; background:var(--page-bg); border-radius:6px; color:var(--text-muted); font-size:13px;">No open ${esc(curr)} AR/AP items found as of ${esc(asOf)}.</div>`;
      return;
    }
    box.innerHTML = `
      <div style="margin-bottom:8px; font-weight:700; font-size:13px;">
        Net Unrealized ${data.net_unrealized_gain_loss >= 0 ? "FX Gain (Cr 4850)" : "FX Loss (Dr 6950)"}: ${fmtCurrency(Math.abs(data.net_unrealized_gain_loss))}
      </div>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr><th>Type</th><th>Number</th><th>Party</th><th class="num">Open ${esc(curr)}</th><th class="num">Booked Home</th><th class="num">Revalued</th><th class="num">Gain / (Loss)</th></tr></thead>
          <tbody>
            ${items.map((it) => `
              <tr>
                <td><span class="badge badge-blue">${esc(it.type)}</span></td>
                <td><strong>${esc(it.number)}</strong></td>
                <td>${esc(it.party)}</td>
                <td class="num">${Number(it.open_foreign).toFixed(2)}</td>
                <td class="num">${fmtCurrency(it.booked_home)}</td>
                <td class="num">${fmtCurrency(it.revalued_home)}</td>
                <td class="num font-semibold">${fmtCurrency(it.unrealized_gain_loss)}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
      </div>
    `;
  } catch (err) {
    showToast(err.message, true);
  }
}

async function postFxRevalUI() {
  const asOf = document.getElementById("fxr-date").value;
  const curr = document.getElementById("fxr-curr").value;
  const rate = Number(document.getElementById("fxr-rate").value || 0);
  if (!rate || rate <= 0) {
    showToast("Enter a positive closing FX rate first.", true);
    return;
  }
  try {
    const res = await apiPost("/api/fx/revalue", {
      as_of_date: asOf,
      currency: curr,
      closing_fx_rate: rate,
    });
    showToast(`Posted IAS 21 FX Revaluation ${res.reference} (Journal #${res.journal_entry_id}).`);
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function markBillPaid(billId) {
  const bankId = document.getElementById(`pay-bill-bank-${billId}`).value;
  try {
    await apiPost("/api/bills/pay", {
      bill_id: billId,
      payment_date: new Date().toISOString().slice(0, 10),
      payment_account_id: Number(bankId),
    });
    showToast("Bill payment posted to General Ledger.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

// ============================================================================
// 8. JOURNAL ENTRIES LIST VIEW (Step 3: Filter Row, Single White Card Table, Pagination)
// ============================================================================

function formatAuditJson(val) {
  if (!val) return "(none)";
  if (typeof val === "string") {
    try {
      const parsed = JSON.parse(val);
      return JSON.stringify(parsed, null, 2);
    } catch (_) {
      return val;
    }
  }
  return JSON.stringify(val, null, 2);
}

async function renderJournal(container) {
  state.journalTab = state.journalTab || "entries";

  if (state.journalTab === "audit") {
    const auditData = await apiGet("/api/audit-logs?limit=150");
    const logs = auditData.logs || [];
    const logRowsHtml = logs.length
      ? logs
          .map((l) => {
            let badgeClass = "badge-blue";
            const act = (l.action || "").toUpperCase();
            if (act === "CREATE" || act === "POST" || act === "CREATE_RATE" || act === "CREATE_BRACKET") badgeClass = "badge-green";
            else if (act === "REVERSE") badgeClass = "badge-orange";
            else if (act === "RECLASSIFY") badgeClass = "badge-purple";
            else if (act === "TOGGLE_ENACTMENT") badgeClass = "badge-purple";
            else if (act === "LOCK_PERIOD") badgeClass = "badge-blue";
            else if (act === "UPDATE_RATE" || act === "UPDATE_PROFILE" || act === "UPDATE_BRACKET") badgeClass = "badge-blue";
            else if (act === "DELETE") badgeClass = "badge-red";
            else badgeClass = "badge-gray";

            const beforeStr = formatAuditJson(l.before_json || l.before_state);
            const afterStr = formatAuditJson(l.after_json || l.after_state);

            return `
              <tr>
                <td><span style="font-size:12px; font-variant-numeric:tabular-nums; color:var(--text-muted);">${esc(l.timestamp)}</span></td>
                <td><strong>${esc(l.actor_id || l.actor || "Accountant")}</strong></td>
                <td><span class="badge ${badgeClass}">${esc(l.action)}</span></td>
                <td><code>${esc(l.entity_type)} #${esc(l.entity_id)}</code></td>
                <td>
                  <div>${esc(l.reason || "—")}</div>
                  <details style="margin-top:6px; font-size:12px;">
                    <summary style="cursor:pointer; color:var(--primary); font-weight:600; outline:none;">View State Diff</summary>
                    <div style="display:grid; grid-template-columns: 1fr 1fr; gap:10px; margin-top:8px; background:#F8F9FB; padding:10px; border-radius:6px; border:1px solid #E3E6EC;">
                      <div>
                        <div style="font-weight:600; font-size:11px; text-transform:uppercase; color:#6B7280; margin-bottom:4px;">Before State (before_json)</div>
                        <pre style="margin:0; font-size:11px; font-family:ui-monospace,SFMono-Regular,Consolas,monospace; white-space:pre-wrap; max-height:160px; overflow-y:auto; background:#fff; padding:8px; border:1px solid #E5E7EB; border-radius:4px; color:#1F2937;">${esc(beforeStr)}</pre>
                      </div>
                      <div>
                        <div style="font-weight:600; font-size:11px; text-transform:uppercase; color:#6B7280; margin-bottom:4px;">After State (after_json)</div>
                        <pre style="margin:0; font-size:11px; font-family:ui-monospace,SFMono-Regular,Consolas,monospace; white-space:pre-wrap; max-height:160px; overflow-y:auto; background:#fff; padding:8px; border:1px solid #E5E7EB; border-radius:4px; color:#1F2937;">${esc(afterStr)}</pre>
                      </div>
                    </div>
                  </details>
                </td>
                <td><span style="font-size:12px; color:var(--text-muted);">${esc(l.ip_address || "127.0.0.1")}</span></td>
              </tr>
            `;
          })
          .join("")
      : `
        <tr>
          <td colspan="6">
            <div class="empty-state">
              <div class="empty-state-text">No audit log entries recorded yet.</div>
            </div>
          </td>
        </tr>
      `;

    container.innerHTML = `
      <div class="filter-bar-card no-print" style="margin-bottom:16px;">
        <div class="quick-date-pills">
          <button type="button" class="btn btn-secondary btn-sm" onclick="state.journalTab='entries'; renderCurrentView();">
            Journal Entries &amp; Reversals
          </button>
          <button type="button" class="btn btn-primary btn-sm" onclick="state.journalTab='audit'; renderCurrentView();">
            Immutable Audit Trail (${logs.length} Events)
          </button>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Immutable Append-Only Audit Log (Hash-Chained)</div>
            <div class="card-subtitle">Permanent, SHA-256 tamper-evident audit record of all journal postings, reversals, imports, period locks, and AI matches</div>
          </div>
          <div style="display:flex; gap:8px; align-items:center;">
            <button type="button" class="btn btn-primary btn-sm" onclick="verifyAuditChainUI('client', (state.activeClient && state.activeClient.id) || '')">Verify Audit Chain</button>
            <a href="/api/audit-logs/export?client_id=${encodeURIComponent((state.activeClient && state.activeClient.id) || '')}" class="btn btn-secondary btn-sm" download>Export CSV</a>
          </div>
        </div>
        <div id="audit-chain-verify-result" style="padding:0 16px;"></div>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>Timestamp</th>
                <th>Actor ID</th>
                <th>Action</th>
                <th>Target Entity</th>
                <th>Reason / Description &amp; Diff</th>
                <th>IP Address</th>
              </tr>
            </thead>
            <tbody>${logRowsHtml}</tbody>
          </table>
        </div>
      </div>
    `;
    return;
  }

  const data = await apiGet("/api/journal");
  const allEntries = data.entries || [];
  const q = (state.journalSearch || "").toLowerCase().trim();
  const filtered = allEntries.filter((je) => {
    if (!q) return true;
    const hay = `${je.reference || ""} ${je.memo || ""} ${je.payee || ""}`.toLowerCase();
    return hay.includes(q);
  });

  const pageInfo = paginateItems(filtered, "journal");

  const rowsHtml = pageInfo.slice.length
    ? pageInfo.slice
        .map((je) => {
          const linesSummary = (je.lines || [])
            .map((ln) => `${esc(ln.account_code)} ${esc(ln.account_name)}`)
            .join(" · ");

          let statusBadge = `<span class="badge badge-green">Posted</span>`;
          if (je.is_reversed) {
            statusBadge = `<span class="badge badge-orange">Reversed (by REV-${esc(je.reversed_by_je_id || je.reversal_entry_id)})</span>`;
          } else if (je.source_type === "reversal") {
            statusBadge = `<span class="badge badge-purple">Reversal (of JE-${esc(je.reverses_je_id || je.source_id)})</span>`;
          } else if (je.corrects_je_id) {
            statusBadge = `<span class="badge badge-blue">Correction (of JE-${esc(je.corrects_je_id)})</span>`;
          }

          let actionButtons = `<button type="button" class="btn btn-sm btn-secondary" onclick="openEntityHistory('journal_entry', ${je.id}, '${esc(je.reference || `JE-${je.id}`)}')">History</button>`;
          if (!je.is_reversed && je.source_type !== "reversal") {
            actionButtons += `<button type="button" class="btn btn-sm btn-secondary" onclick="openReverseJournalModal(${je.id}, '${esc(je.reference || `JE-${je.id}`)}')">Reverse Entry</button>`;
          } else if (je.is_reversed) {
            actionButtons += `<span style="font-size:12px; color:var(--text-muted);">Reversed</span>`;
          } else {
            actionButtons += `<span style="font-size:12px; color:var(--text-muted);">Contra Entry</span>`;
          }

          return `
            <tr>
              <td>${esc(je.entry_date)}</td>
              <td><strong>${esc(je.reference || `JE-${je.id}`)}</strong></td>
              <td>${esc(je.payee || "—")}</td>
              <td>
                <div style="font-weight:600;">${esc(je.memo)}</div>
                <div style="font-size:12px;color:var(--text-muted);">${linesSummary}</div>
              </td>
              <td>${statusBadge}</td>
              <td class="num"><strong>${fmtCurrency(je.total_debit)}</strong></td>
              <td class="num">
                <div style="display:inline-flex; gap:6px;">
                  ${actionButtons}
                </div>
              </td>
            </tr>
          `;
        })
        .join("")
    : `
      <tr>
        <td colspan="7">
          <div class="empty-state">
            <div class="empty-state-text">No journal entries found — Record a balanced double-entry journal posting.</div>
            <button type="button" class="btn btn-primary" onclick="openJournalModal()">+ New Journal Entry</button>
          </div>
        </td>
      </tr>
    `;

  container.innerHTML = `
    <div class="filter-bar-card no-print" style="margin-bottom:16px;">
      <div class="quick-date-pills">
        <button type="button" class="btn btn-primary btn-sm" onclick="state.journalTab='entries'; renderCurrentView();">
          Journal Entries &amp; Reversals
        </button>
        <button type="button" class="btn btn-secondary btn-sm" onclick="state.journalTab='audit'; renderCurrentView();">
          Immutable Audit Trail
        </button>
      </div>
      <div class="toolbar-group">
        <button type="button" class="btn btn-primary btn-sm" onclick="openJournalModal()">+ New Journal Entry</button>
      </div>
    </div>

    <div class="toolbar">
      <div class="toolbar-group">
        <span class="badge badge-blue">${filtered.length} Balanced Entries</span>
      </div>
      <div class="toolbar-group">
        <label for="journal-search-input" class="hidden">Search journal entries</label>
        <input type="text" id="journal-search-input" class="input-sm" placeholder="Search ref, memo, or payee..." value="${esc(state.journalSearch)}" oninput="state.journalSearch=this.value; state.pages.journal=1; renderCurrentView();" />
      </div>
    </div>

    <div class="card">
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>Reference</th>
              <th>Payee / Contact</th>
              <th>Memo &amp; Accounts</th>
              <th>Status</th>
              <th class="num">Amount</th>
              <th class="num">Action</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
      ${renderPaginationFooter(pageInfo, "journal")}
    </div>
  `;
}

function openJournalModal() {
  showModalError("err-je", "");
  document.getElementById("je-date").value = new Date().toISOString().slice(0, 10);
  document.getElementById("je-ref").value = `JE-${Math.floor(100 + Math.random() * 900)}`;
  document.getElementById("je-payee").value = "";
  document.getElementById("je-memo").value = "";
  const tbody = document.getElementById("je-lines-tbody");
  tbody.innerHTML = "";
  addJeLineRow();
  addJeLineRow();
  recalcJeTotals();
  document.getElementById("modal-je").showModal();
}

function addJeLineRow(accId = "", desc = "", dr = "", cr = "") {
  const tbody = document.getElementById("je-lines-tbody");
  const tr = document.createElement("tr");
  const rowId = `je-acc-${Math.floor(100000 + Math.random() * 900000)}`;
  tr.innerHTML = `
    <td style="min-width:260px;">
      ${renderAccountCombobox({
        id: rowId,
        name: "je-line-acc",
        value: accId,
        className: "combobox-sm je-line-acc",
        placeholder: "— Select Account —",
        required: true,
        ariaLabel: "Account"
      })}
    </td>
    <td>
      <input type="text" class="je-line-desc input-sm" aria-label="Line Description" style="width:100%;" value="${esc(desc)}" placeholder="Line memo" />
    </td>
    <td class="num">
      <input type="number" step="0.01" min="0" class="je-line-dr input-sm num" aria-label="Debit Amount" style="width:100%;" value="${dr}" oninput="recalcJeTotals()" placeholder="0.00" />
    </td>
    <td class="num">
      <input type="number" step="0.01" min="0" class="je-line-cr input-sm num" aria-label="Credit Amount" style="width:100%;" value="${cr}" oninput="recalcJeTotals()" placeholder="0.00" />
    </td>
    <td style="text-align:center;">
      <button type="button" class="btn-close" aria-label="Remove journal line" onclick="this.closest('tr').remove(); recalcJeTotals();">
        <svg class="icon-svg-sm" viewBox="0 0 24 24"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
      </button>
    </td>
  `;
  tbody.appendChild(tr);
}

function recalcJeTotals() {
  let dr = 0;
  let cr = 0;
  document.querySelectorAll("#je-lines-tbody tr").forEach((tr) => {
    dr += Number(tr.querySelector(".je-line-dr").value || 0);
    cr += Number(tr.querySelector(".je-line-cr").value || 0);
  });
  document.getElementById("je-total-debit").textContent = fmtCurrency(dr);
  document.getElementById("je-total-credit").textContent = fmtCurrency(cr);
  const diff = Number((dr - cr).toFixed(2));
  const banner = document.getElementById("je-diff-banner");
  if (Math.abs(diff) < 0.01 && dr > 0) {
    banner.className = "diff-banner";
    banner.textContent = `Balanced — Debits equal Credits (${fmtCurrency(dr)})`;
  } else {
    banner.className = "diff-banner unbalanced";
    banner.textContent = `Out of balance by ${fmtCurrency(Math.abs(diff))} (Debits must equal Credits)`;
  }
}

async function deleteJournalEntry(jeId) {
  try {
    await apiDelete(`/api/journal/${jeId}`);
    showToast("Journal entry deleted.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

function openReverseJournalModal(jeId, ref) {
  openReverseDocModal("journal", jeId, ref);
}

function openReverseDocModal(docType, docId, ref) {
  const typeInput = document.getElementById("rev-doc-type");
  if (typeInput) typeInput.value = docType;
  document.getElementById("rev-je-id").value = docId;
  document.getElementById("rev-je-target-ref").textContent = ref;
  const titleEl = document.getElementById("modal-reverse-title") || document.querySelector("#modal-reverse-je h2");
  if (titleEl) {
    if (docType === "invoice") titleEl.textContent = "Reverse Customer Invoice";
    else if (docType === "bill") titleEl.textContent = "Reverse Vendor Bill";
    else titleEl.textContent = "Reverse Journal Entry";
  }
  document.getElementById("rev-je-date").value = new Date().toISOString().slice(0, 10);
  document.getElementById("rev-je-reason").value = "";
  showModalError("err-rev-je", "");
  document.getElementById("modal-reverse-je").showModal();
}

// ============================================================================
// 9. CHART OF ACCOUNTS LIST VIEW (Step 3: Filter Row, Single White Table, Pagination)
// ============================================================================

async function renderAccounts(container) {
  const q = (state.accountSearch || "").toLowerCase().trim();
  const filtered = state.accounts.filter((a) => {
    if (state.accountTypeFilter !== "all" && a.type !== state.accountTypeFilter) return false;
    if (!q) return true;
    return `${a.code} ${a.name} ${a.subtype} ${a.description || ""}`.toLowerCase().includes(q);
  });

  const pageInfo = paginateItems(filtered, "accounts");

  const rowsHtml = pageInfo.slice.length
    ? pageInfo.slice
        .map(
          (a) => `
          <tr>
            <td><strong>${esc(a.code)}</strong></td>
            <td>
              <a href="#" class="stmt-row-link" onclick="event.preventDefault(); switchView('transaction-schedule', {accountId: '${a.id}'})">
                <span class="stmt-acc-name">${esc(a.name)}</span>
              </a>
            </td>
            <td><span class="badge badge-blue">${esc(a.type)}</span></td>
            <td>${esc(a.subtype)}</td>
            <td><span class="badge badge-green">Active</span></td>
            <td class="num"><strong>${fmtCurrency(a.balance)}</strong></td>
            <td class="num">
              <div style="display:inline-flex;gap:6px;">
                <button type="button" class="btn btn-sm btn-secondary" onclick="openAccountModal(${a.id})">Edit</button>
                <button type="button" class="btn btn-sm btn-secondary" onclick="switchView('transaction-schedule', {accountId: '${a.id}'})">Schedule</button>
              </div>
            </td>
          </tr>
        `
        )
        .join("")
    : `
      <tr>
        <td colspan="7">
          <div class="empty-state">
            <div class="empty-state-text">No accounts match your filter — Add a new account to your Chart of Accounts.</div>
            <button type="button" class="btn btn-primary" onclick="openAccountModal()">+ New Account</button>
          </div>
        </td>
      </tr>
    `;

  container.innerHTML = `
    <div class="toolbar">
      <div class="toolbar-group">
        <label for="acc-type-filter">Type</label>
        <select id="acc-type-filter" class="input-sm" onchange="state.accountTypeFilter=this.value; state.pages.accounts=1; renderCurrentView();">
          <option value="all" ${state.accountTypeFilter === "all" ? "selected" : ""}>All Account Types (${state.accounts.length})</option>
          <option value="Asset" ${state.accountTypeFilter === "Asset" ? "selected" : ""}>Asset</option>
          <option value="Liability" ${state.accountTypeFilter === "Liability" ? "selected" : ""}>Liability</option>
          <option value="Equity" ${state.accountTypeFilter === "Equity" ? "selected" : ""}>Equity</option>
          <option value="Revenue" ${state.accountTypeFilter === "Revenue" ? "selected" : ""}>Revenue</option>
          <option value="Expense" ${state.accountTypeFilter === "Expense" ? "selected" : ""}>Expense</option>
        </select>
      </div>
      <div class="toolbar-group">
        <label for="acc-search-input" class="hidden">Search Chart of Accounts</label>
        <input type="text" id="acc-search-input" class="input-sm" placeholder="Filter by code or account name..." value="${esc(state.accountSearch)}" oninput="state.accountSearch=this.value; state.pages.accounts=1; renderCurrentView();" />
      </div>
    </div>

    <div class="card">
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Code</th>
              <th>Account Name</th>
              <th>Type</th>
              <th>Subtype</th>
              <th>Status</th>
              <th class="num">Balance</th>
              <th class="num">Actions</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
      ${renderPaginationFooter(pageInfo, "accounts")}
    </div>
  `;
}

function openAccountModal(accId = null) {
  showModalError("err-account", "");
  const acc = accId ? state.accounts.find((a) => a.id === accId) : null;
  document.getElementById("modal-account-title").textContent = acc
    ? `Edit Account ${acc.code}`
    : "Add Account";
  document.getElementById("acc-id").value = acc ? acc.id : "";
  document.getElementById("acc-code").value = acc ? acc.code : "";
  document.getElementById("acc-name").value = acc ? acc.name : "";
  document.getElementById("acc-type").value = acc ? acc.type : "Expense";
  document.getElementById("acc-subtype").value = acc ? acc.subtype : "Operating Expense";
  document.getElementById("acc-desc").value = acc ? acc.description : "";
  document.getElementById("modal-account").showModal();
}

// ============================================================================
// 10. BANK RULES LIST VIEW (Step 3: Filter Row, Single White Table, Pagination, Modal)
// ============================================================================

async function renderRules(container) {
  const data = await apiGet("/api/rules");
  const allRules = data.rules || [];
  const q = (state.ruleSearch || "").toLowerCase().trim();
  const filtered = allRules.filter((r) => {
    if (!q) return true;
    return `${r.name} ${r.pattern} ${r.account_code} ${r.account_name} ${r.default_payee || ""}`.toLowerCase().includes(q);
  });

  const pageInfo = paginateItems(filtered, "rules");

  const rowsHtml = pageInfo.slice.length
    ? pageInfo.slice
        .map(
          (r) => `
          <tr>
            <td><strong>${esc(r.name)}</strong></td>
            <td><span class="badge badge-gray">${esc(r.match_type)}</span> <span style="font-weight:600;">${esc(r.pattern)}</span></td>
            <td><span class="badge badge-blue">${esc(r.direction)}</span></td>
            <td><strong>${esc(r.account_code)} — ${esc(r.account_name)}</strong></td>
            <td>${esc(r.default_payee || "—")}</td>
            <td><span class="badge badge-green">Active</span></td>
            <td class="num">
              <button type="button" class="btn btn-sm btn-secondary" onclick="deleteRule(${r.id})">Delete</button>
            </td>
          </tr>
        `
        )
        .join("")
    : `
      <tr>
        <td colspan="7">
          <div class="empty-state">
            <div class="empty-state-text">No bank rules configured yet — Create a rule to automatically categorize recurring bank statement items.</div>
            <button type="button" class="btn btn-primary" onclick="openRuleModal()">+ New Bank Rule</button>
          </div>
        </td>
      </tr>
    `;

  container.innerHTML = `
    <div class="toolbar">
      <div class="toolbar-group">
        <span class="badge badge-blue">${filtered.length} Active Rules</span>
        <button type="button" class="btn btn-sm btn-secondary" onclick="runRulesNow(false)">Apply Rules to Unmatched</button>
        <button type="button" class="btn btn-sm btn-secondary" onclick="runRulesNow(true)">Auto-Match &amp; Post All</button>
      </div>
      <div class="toolbar-group">
        <label for="rule-search-input" class="hidden">Search bank rules</label>
        <input type="text" id="rule-search-input" class="input-sm" placeholder="Filter rules or keywords..." value="${esc(state.ruleSearch)}" oninput="state.ruleSearch=this.value; state.pages.rules=1; renderCurrentView();" />
      </div>
    </div>

    <div class="card">
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Rule Name</th>
              <th>Keywords / Pattern</th>
              <th>Direction</th>
              <th>Target Category</th>
              <th>Default Payee</th>
              <th>Status</th>
              <th class="num">Action</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>
      ${renderPaginationFooter(pageInfo, "rules")}
    </div>
  `;
}

function openRuleModal() {
  showModalError("err-rule", "");
  document.getElementById("rule-name").value = "";
  document.getElementById("rule-match-type").value = "contains";
  document.getElementById("rule-pattern").value = "";
  document.getElementById("rule-direction").value = "any";
  populateAccountCombobox("rule-account", { placeholder: "— Select Target Account Category —", required: true });
  document.getElementById("rule-payee").value = "";
  document.getElementById("modal-rule").showModal();
}

async function runRulesNow(autoPost = false) {
  try {
    const res = await apiPost("/api/rules/apply", { auto_post: autoPost });
    if (autoPost) {
      showToast(`Matched ${res.matched_count} and auto-posted ${res.posted_count} transactions.`);
    } else {
      showToast(`Matched ${res.matched_count} unmatched bank transactions.`);
    }
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function deleteRule(ruleId) {
  try {
    await apiDelete(`/api/rules/${ruleId}`);
    showToast("Rule deleted.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

// ============================================================================
// Split Transaction & Upload Bank Statement Modals
// ============================================================================

function openSplitModal(txId) {
  showModalError("err-split", "");
  const tx = state.bankTransactions.find((t) => t.id === txId);
  if (!tx) return;
  state.splitTargetTx = tx;
  document.getElementById("split-tx-id").value = tx.id;
  document.getElementById("split-payee").value = tx.payee || "";
  document.getElementById("split-memo").value = tx.description || "";

  const absTotal = Math.abs(Number(tx.amount));
  document.getElementById("split-tx-summary").innerHTML = `
    <div><strong>${esc(tx.tx_date)}</strong> — ${esc(tx.description)}</div>
    <div>Total: <strong>${fmtCurrency(absTotal)}</strong> (${Number(tx.amount) >= 0 ? "Deposit" : "Withdrawal"})</div>
  `;

  const tbody = document.getElementById("split-lines-tbody");
  tbody.innerHTML = "";
  const half1 = Number((absTotal / 2).toFixed(2));
  const half2 = Number((absTotal - half1).toFixed(2));
  addSplitLineRow(tx.suggested_account_id || "", tx.description, half1);
  addSplitLineRow("", tx.description, half2);
  updateSplitBalanceIndicator();

  document.getElementById("modal-split").showModal();
}

function addSplitLineRow(accountId = "", desc = "", amount = 0) {
  const tbody = document.getElementById("split-lines-tbody");
  const tr = document.createElement("tr");
  const excludeId = state.splitTargetTx ? [state.splitTargetTx.bank_account_id] : [];
  const rowId = `split-acc-${Math.floor(100000 + Math.random() * 900000)}`;
  tr.innerHTML = `
    <td style="min-width:260px;">
      ${renderAccountCombobox({
        id: rowId,
        name: "split-line-acc",
        value: accountId,
        excludeIds: excludeId,
        className: "combobox-sm split-line-acc",
        placeholder: "— Select Account —",
        required: true,
        ariaLabel: "Split Account Category"
      })}
    </td>
    <td>
      <input type="text" class="split-line-desc input-sm" aria-label="Split Line Description" style="width:100%;" value="${esc(desc)}" placeholder="Description" />
    </td>
    <td class="num">
      <input type="number" step="0.01" min="0" class="split-line-amt input-sm num" aria-label="Split Line Amount" style="width:100%;" value="${amount || ""}" oninput="updateSplitBalanceIndicator()" required />
    </td>
    <td style="text-align:center;">
      <button type="button" class="btn-close" aria-label="Remove split line" onclick="this.closest('tr').remove(); updateSplitBalanceIndicator();">
        <svg class="icon-svg-sm" viewBox="0 0 24 24"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
      </button>
    </td>
  `;
  tbody.appendChild(tr);
}

function updateSplitBalanceIndicator() {
  if (!state.splitTargetTx) return;
  const target = Math.abs(Number(state.splitTargetTx.amount));
  let sum = 0;
  document.querySelectorAll(".split-line-amt").forEach((inp) => {
    sum += Number(inp.value || 0);
  });
  const diff = Number((target - sum).toFixed(2));
  const el = document.getElementById("split-balance-indicator");
  if (Math.abs(diff) < 0.01) {
    el.innerHTML = `<span class="badge badge-green">Split Total Matches (${fmtCurrency(sum)})</span>`;
  } else {
    el.innerHTML = `<span class="badge badge-amber">Remaining to allocate: ${fmtCurrency(diff)}</span>`;
  }
}

function openUploadModal() {
  showModalError("err-upload", "");
  const sel = document.getElementById("upload-bank-account");
  sel.innerHTML = state.bankAccounts
    .map(
      (b) =>
        `<option value="${b.id}" ${String(b.id) === String(state.bankFilterAccountId) ? "selected" : ""}>${esc(b.code)} — ${esc(b.name)}</option>`
    )
    .join("");
  document.getElementById("upload-file-input").value = "";
  document.getElementById("upload-mapper-section").classList.add("hidden");
  document.getElementById("btn-commit-import").disabled = true;
  state.parsedUpload = null;
  document.getElementById("modal-upload").showModal();
}

async function handleFileSelected(file) {
  if (!file) return;
  showModalError("err-upload", "");
  const reader = new FileReader();
  reader.onload = async () => {
    try {
      const base64Content = reader.result.split(",")[1];
      const parsed = await apiPost("/api/bank/parse-file", {
        filename: file.name,
        content_base64: base64Content,
      });
      state.parsedUpload = parsed;
      populateColumnMapper(parsed);
    } catch (err) {
      showModalError("err-upload", err.message);
    }
  };
  reader.readAsDataURL(file);
}

function populateColumnMapper(parsed) {
  document.getElementById("upload-mapper-section").classList.remove("hidden");
  document.getElementById("upload-row-summary").textContent = `${parsed.total_rows} rows detected`;
  document.getElementById("btn-commit-import").disabled = false;

  const headers = parsed.headers || [];
  const map = parsed.suggested_mapping || {};

  function buildColOptions(selectedIdx, allowEmpty = true) {
    let html = allowEmpty ? `<option value="">— None —</option>` : "";
    headers.forEach((h, idx) => {
      const sel = selectedIdx !== null && selectedIdx !== undefined && Number(selectedIdx) === idx ? "selected" : "";
      html += `<option value="${idx}" ${sel}>Col ${idx + 1}: ${esc(h || `(Column ${idx + 1})`)}</option>`;
    });
    return html;
  }

  document.getElementById("map-date").innerHTML = buildColOptions(map.date, false);
  document.getElementById("map-desc").innerHTML = buildColOptions(map.description, false);
  document.getElementById("map-payee").innerHTML = buildColOptions(map.payee, true);
  document.getElementById("map-amount").innerHTML = buildColOptions(map.amount, true);
  document.getElementById("map-debit").innerHTML = buildColOptions(map.debit, true);
  document.getElementById("map-credit").innerHTML = buildColOptions(map.credit, true);
  document.getElementById("map-ref").innerHTML = buildColOptions(map.reference, true);

  const previewRows = parsed.preview_rows || [];
  const ths = headers.map((h) => `<th>${esc(h)}</th>`).join("");
  const trs = previewRows
    .slice(0, 5)
    .map((r) => `<tr>${headers.map((_, i) => `<td>${esc(r[i] || "")}</td>`).join("")}</tr>`)
    .join("");
  document.getElementById("upload-preview-table-wrap").innerHTML = `
    <table class="data-table">
      <thead><tr>${ths}</tr></thead>
      <tbody>${trs}</tbody>
    </table>
  `;
}

async function commitBankImport() {
  if (!state.parsedUpload) return;
  const bankAccId = document.getElementById("upload-bank-account").value;
  if (!bankAccId) {
    showModalError("err-upload", "Please choose a target Bank Account.");
    return;
  }
  const mapping = {
    date: document.getElementById("map-date").value,
    description: document.getElementById("map-desc").value,
    payee: document.getElementById("map-payee").value,
    amount: document.getElementById("map-amount").value,
    debit: document.getElementById("map-debit").value,
    credit: document.getElementById("map-credit").value,
    reference: document.getElementById("map-ref").value,
  };
  const invertSign = document.getElementById("map-invert-sign").checked;
  const fxRate = Number(document.getElementById("map-fx-rate")?.value || 1.0);

  try {
    const res = await apiPost("/api/bank/commit-import", {
      bank_account_id: Number(bankAccId),
      filename: state.parsedUpload.filename,
      rows: state.parsedUpload.all_rows,
      mapping,
      invert_sign: invertSign,
      fx_rate: fxRate,
    });
    document.getElementById("modal-upload").close();
    showToast(
      `Imported ${res.imported_count} rows (${res.matched_by_rules} auto-matched by rules).`
    );
    state.bankFilterAccountId = String(bankAccId);
    state.bankFilterStatus = "unmatched";
    await switchView("banking");
  } catch (err) {
    showModalError("err-upload", err.message);
  }
}

async function onUploadCurrencyChange(fromCurr) {
  const rateInput = document.getElementById("map-fx-rate");
  if (!rateInput) return;
  const homeCurr = (state.activeClient && state.activeClient.currency) || "ZMW";
  if (!fromCurr || fromCurr === "SAME" || fromCurr === homeCurr) {
    rateInput.value = "1";
    return;
  }
  try {
    const res = await apiPost("/api/online/fx-convert", {
      amount: 1,
      from_currency: fromCurr,
      to_currency: homeCurr,
    });
    rateInput.value = res.rate;
    showToast(`Live FX Rate: 1 ${fromCurr} = ${res.rate} ${homeCurr}`);
  } catch (err) {
    showModalError("err-upload", err.message);
  }
}

async function runAiSmartCategorize() {
  try {
    showToast("Asking Gemini AI to categorize unmatched bank lines...");
    const res = await apiPost("/api/online/ai-categorize", {
      bank_account_id: state.bankFilterAccountId ? Number(state.bankFilterAccountId) : null,
    });
    showToast(`Gemini AI suggested categories for ${res.matched_count} transaction(s).`);
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

// ============================================================================
// GEMINI AUTO-MATCH PANEL (Bank Transactions › For review)
// Backend: POST /api/gemini/auto-match (suggest, read-only)
//          POST /api/gemini/approve-match (posts via existing ledger methods)
// ============================================================================

const GEMINI_MATCH_TYPE_CHIPS = {
  INVOICE: ["chip-green", "Invoice payment"],
  BILL: ["chip-blue", "Bill payment"],
  PAYROLL: ["chip-blue", "Payroll run"],
  EXPENSE: ["chip-gray", "Category"],
  NO_MATCH: ["chip-orange", "No match"],
};

function isGeminiUnavailableError(msg) {
  const m = String(msg || "").toLowerCase();
  return (
    m.includes("gemini_api_key") ||
    m.includes("api key") ||
    m.includes("not installed") ||
    m.includes("unknown post endpoint")
  );
}

async function runGeminiAutoMatch(txId = null) {
  state.geminiMatch = { status: "loading", suggestions: [], message: "", scopeTxId: txId };
  await renderCurrentView();
  try {
    const res = await apiPost("/api/gemini/auto-match", {
      bank_account_id: state.bankFilterAccountId ? Number(state.bankFilterAccountId) : null,
      transaction_ids: txId ? [txId] : [],
    });
    const suggestions = res.suggestions || [];
    state.geminiMatch = {
      status: "ready",
      suggestions,
      message: res.message || (suggestions.length ? "" : "Gemini did not return any suggestions."),
      scopeTxId: txId,
    };
  } catch (err) {
    console.error("[Gemini Auto-Match] request failed:", err);
    state.geminiMatch = {
      status: isGeminiUnavailableError(err && err.message) ? "unavailable" : "error",
      suggestions: [],
      message: (err && err.message) || String(err),
      scopeTxId: txId,
    };
  }
  await renderCurrentView();
}

function dismissGeminiMatches() {
  state.geminiMatch = { status: "idle", suggestions: [], message: "", scopeTxId: null };
  renderCurrentView();
}

function renderGeminiMatchPanel() {
  const gm = state.geminiMatch || { status: "idle" };
  if (gm.status === "idle") return "";

  const curr = (state.activeClient && state.activeClient.currency) || "ZMW";
  const scopeLabel = gm.scopeTxId ? "Selected bank line" : "All lines for review";
  const header = (chipHtml, actionsHtml = "") => `
    <div class="card-header">
      <div>
        <div class="card-title">Gemini match suggestions</div>
        <div class="card-subtitle">${esc(scopeLabel)} · Review each suggestion, then Accept to post it with your normal ledger entries</div>
      </div>
      <div style="display:flex;gap:8px;align-items:center;">
        ${chipHtml}
        ${actionsHtml}
        <button type="button" class="btn btn-sm btn-secondary" onclick="dismissGeminiMatches()">Close</button>
      </div>
    </div>`;

  if (gm.status === "loading") {
    return `<div class="card">${header(`<span class="chip chip-blue">Matching…</span>`)}
      <div class="card-body"><div class="empty-state"><div class="empty-state-text">Asking Gemini to match bank lines against open invoices, bills, payroll runs and your Chart of Accounts…</div></div></div></div>`;
  }

  if (gm.status === "unavailable") {
    return `<div class="card">${header(`<span class="chip chip-orange">Unavailable</span>`)}
      <div class="card-body"><div class="empty-state">
        <div class="empty-state-title">AI suggestions unavailable</div>
        <div class="empty-state-desc">Gemini isn't configured on this computer yet. Add <strong>GEMINI_API_KEY=…</strong> to your .env file and restart the app. You can still categorize lines manually below.</div>
        <div class="empty-state-desc" style="font-size:12px;">Details: ${esc(gm.message)}</div>
      </div></div></div>`;
  }

  if (gm.status === "error") {
    return `<div class="card">${header(`<span class="chip chip-orange">Error</span>`, `<button type="button" class="btn btn-sm btn-secondary" onclick="runGeminiAutoMatch(${gm.scopeTxId || "null"})">Try again</button>`)}
      <div class="card-body"><div class="form-error-banner">Gemini matching failed: ${esc(gm.message)}</div></div></div>`;
  }

  const items = gm.suggestions || [];
  const approvable = items.filter((s) => s.match_type !== "NO_MATCH");
  if (!items.length) {
    return `<div class="card">${header(`<span class="chip chip-gray">0 suggestions</span>`)}
      <div class="card-body"><div class="empty-state"><div class="empty-state-text">${esc(gm.message || "No suggestions.")}</div></div></div></div>`;
  }

  const rows = items
    .map((s, idx) => {
      const [chipCls, chipLabel] = GEMINI_MATCH_TYPE_CHIPS[s.match_type] || GEMINI_MATCH_TYPE_CHIPS.NO_MATCH;
      const pct = Math.round(Number(s.confidence || 0) * 100);
      const target = s.record_label || s.account_label || "—";
      const isNeg = Number(s.amount) < 0;
      return `
        <tr>
          <td>${esc(s.tx_date)}</td>
          <td>
            <div style="font-weight:600;">${esc(s.description)}</div>
            <div style="font-size:12px;color:var(--text-muted);">${esc(s.reasoning || "")}</div>
          </td>
          <td><span class="chip ${chipCls}">${esc(chipLabel)}</span></td>
          <td>${esc(target)}</td>
          <td class="num"><span class="chip ${pct >= 80 ? "chip-green" : pct >= 50 ? "chip-blue" : "chip-orange"}">${pct}%</span></td>
          <td class="num ${isNeg ? "amount-neg" : "amount-pos"}">${fmtSignedMoney(Math.abs(Number(s.amount || 0)), !isNeg, curr)}</td>
          <td class="num">
            ${
              s.match_type === "NO_MATCH"
                ? `<span class="text-muted" style="font-size:12px;">Categorize manually</span>`
                : `<button type="button" class="btn btn-sm btn-primary" onclick="approveGeminiMatch(${idx})">Accept</button>`
            }
          </td>
        </tr>`;
    })
    .join("");

  return `
    <div class="card">
      ${header(
        `<span class="chip chip-blue">${items.length} suggestion${items.length === 1 ? "" : "s"}</span>`,
        approvable.length > 1
          ? `<button type="button" class="btn btn-sm btn-secondary" onclick="approveAllGeminiMatches()">Accept all (${approvable.length})</button>`
          : ""
      )}
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th style="width:100px;">Date</th>
              <th>Bank line &amp; reasoning</th>
              <th>Match type</th>
              <th>Matched to</th>
              <th class="num">Confidence</th>
              <th class="num">Amount</th>
              <th class="num">Action</th>
            </tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
    </div>`;
}

async function postGeminiSuggestion(s) {
  return apiPost("/api/gemini/approve-match", {
    transaction_id: Number(s.transaction_id),
    match_type: s.match_type,
    matched_record_id: s.matched_record_id || null,
    suggested_account_id: s.suggested_account_id ? Number(s.suggested_account_id) : null,
    suggestion_id: s.suggestion_id || `gemini-tx-${s.transaction_id}`,
    confidence: s.confidence != null ? Number(s.confidence) : null,
    actor_id: (state.firmOverview && state.firmOverview.accountant_name) || "Accountant",
  });
}

async function approveGeminiMatch(idx) {
  const gm = state.geminiMatch || {};
  const s = (gm.suggestions || [])[idx];
  if (!s) return;
  try {
    const res = await postGeminiSuggestion(s);
    gm.suggestions.splice(idx, 1);
    showToast(`Posted ${s.match_type.toLowerCase()} match (Journal #${res.journal_entry_id}).`);
  } catch (err) {
    showToast(err.message, true);
  }
  await renderCurrentView();
}

async function approveAllGeminiMatches() {
  const gm = state.geminiMatch || {};
  const pending = (gm.suggestions || []).filter((s) => s.match_type !== "NO_MATCH");
  let posted = 0;
  const failed = [];
  for (const s of pending) {
    try {
      await postGeminiSuggestion(s);
      posted += 1;
    } catch (err) {
      failed.push(s);
      console.error("[Gemini Auto-Match] approve failed for transaction", s.transaction_id, err);
    }
  }
  gm.suggestions = (gm.suggestions || []).filter((s) => s.match_type === "NO_MATCH" || failed.includes(s));
  showToast(
    failed.length
      ? `Posted ${posted} match(es); ${failed.length} could not be posted (see panel).`
      : `Posted ${posted} Gemini match(es).`,
    failed.length > 0
  );
  await renderCurrentView();
}

// ============================================================================
// 11. CLOUD SYNC, GEMINI AI & LIVE EXCHANGE RATES HUB
// ============================================================================

async function renderOnlineHub(container) {
  const homeCurr = (state.activeClient && state.activeClient.currency) || "ZMW";
  const [settings, fxData] = await Promise.all([
    apiGet("/api/online/settings"),
    apiGet(`/api/online/fx?base=${encodeURIComponent(homeCurr)}`),
  ]);

  const majorCurrencies = ["ZMW", "USD", "ZAR", "EUR", "GBP", "BWP", "KES", "CAD", "AUD", "CHF", "JPY", "INR"];
  const fxRows = majorCurrencies
    .filter((c) => c !== fxData.base && fxData.rates && fxData.rates[c] !== undefined)
    .map(
      (c) => `
      <tr>
        <td><strong>${esc(c)}</strong></td>
        <td class="num">1 ${esc(fxData.base)} = <strong>${Number(fxData.rates[c]).toFixed(4)} ${esc(c)}</strong></td>
        <td class="num">1 ${esc(c)} = <strong>${(1 / Number(fxData.rates[c])).toFixed(4)} ${esc(fxData.base)}</strong></td>
      </tr>
    `
    )
    .join("");

  container.innerHTML = `
    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">Gemini AI Integration</div>
        <div class="kpi-value" style="font-size:20px;">
          ${esc(settings.gemini_model || "gemini-2.5-flash")}
        </div>
        ${
          settings.has_gemini_key
            ? `<span class="badge badge-green">Active</span>`
            : `<span class="badge badge-amber">API key required</span>`
        }
      </div>

      <div class="kpi-card">
        <div class="kpi-label">Live Foreign Exchange (FX)</div>
        <div class="kpi-value" style="font-size:20px;">Base ${esc(fxData.base)}</div>
        <span class="badge badge-blue">${esc(fxData.source)}</span>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">Google Drive Workspace</div>
        <div class="kpi-value" style="font-size:20px;">SQLite Storage</div>
        ${
          settings.google_drive_active
            ? `<span class="badge badge-green">Up to date</span>`
            : `<span class="badge badge-gray">Local folder</span>`
        }
      </div>

      <div class="kpi-card">
        <div class="kpi-label">Remote Cloud Sync</div>
        <div class="kpi-value" style="font-size:20px;">JSON Snapshot</div>
        ${
          settings.cloud_sync_url
            ? `<span class="badge badge-green">Configured</span>`
            : `<span class="badge badge-gray">Optional</span>`
        }
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-header">
          <span class="card-title">Gemini AI &amp; Cloud Sync Configuration</span>
        </div>
        <div class="card-body">
          <form onsubmit="submitOnlineSettings(event)">
            <div class="form-group" style="margin-bottom:12px;">
              <label for="cfg-gemini-model">Gemini Model</label>
              <select id="cfg-gemini-model">
                <option value="gemini-2.5-flash" ${settings.gemini_model === "gemini-2.5-flash" ? "selected" : ""}>gemini-2.5-flash (Recommended)</option>
                <option value="gemini-2.5-pro" ${settings.gemini_model === "gemini-2.5-pro" ? "selected" : ""}>gemini-2.5-pro</option>
              </select>
            </div>
            <div class="form-group" style="margin-bottom:14px;">
              <label for="cfg-gemini-key">Gemini API Key (Stored locally in <strong>data/online_settings.json</strong>)</label>
              <input type="password" id="cfg-gemini-key" placeholder="${settings.has_gemini_key ? esc(settings.gemini_key_masked) : "AIzaSy..."}" />
            </div>

            <div class="section-divider"></div>

            <div class="form-group" style="margin-bottom:12px;">
              <label for="cfg-cloud-url">Cloud REST / Firebase Realtime DB Endpoint (Optional)</label>
              <input type="text" id="cfg-cloud-url" value="${esc(settings.cloud_sync_url)}" placeholder="https://your-project-default-rtdb.firebaseio.com" />
            </div>
            <div class="form-group" style="margin-bottom:14px;">
              <label for="cfg-cloud-key">Cloud Database Secret / Bearer Token (Optional)</label>
              <input type="password" id="cfg-cloud-key" placeholder="${settings.has_cloud_sync_key ? "••••••••" : "Optional auth token"}" />
            </div>

            <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:12px;">
              <button type="submit" class="btn btn-primary">Save Settings</button>
              <button type="button" class="btn btn-secondary" onclick="pushClientToCloud()">Push to Cloud</button>
              <button type="button" class="btn btn-secondary" onclick="pullClientFromCloud()">Pull from Cloud</button>
            </div>
          </form>

          <div class="section-divider"></div>
          <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;">
            <div>
              <strong>Portable JSON Backup</strong>
              <div style="font-size:12px;color:var(--text-muted);">Download or restore a full snapshot of this company's books</div>
            </div>
            <div style="display:flex;gap:8px;align-items:center;">
              <a href="/api/online/snapshot" class="btn btn-sm btn-secondary" download>Download (.json)</a>
              <label class="btn btn-sm btn-secondary" style="cursor:pointer;">
                <span>Restore Backup</span>
                <input type="file" accept=".json" style="display:none;" onchange="restoreSnapshotFile(this.files[0])" />
              </label>
            </div>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <span class="card-title">Live Foreign Exchange Rates (${esc(fxData.base)})</span>
          <button type="button" class="btn btn-sm btn-secondary" onclick="refreshFxRatesNow()">Refresh Rates</button>
        </div>
        <div class="card-body">
          <form onsubmit="runQuickFxConvert(event)" style="display:flex;gap:8px;align-items:flex-end;flex-wrap:wrap;margin-bottom:14px;">
            <div class="form-group" style="width:110px;">
              <label for="fx-conv-amt">Amount</label>
              <input type="number" step="0.01" id="fx-conv-amt" value="1000" required />
            </div>
            <div class="form-group" style="width:100px;">
              <label for="fx-conv-from">From</label>
              <select id="fx-conv-from">
                ${majorCurrencies.map((c) => `<option value="${c}" ${c === (homeCurr === "ZMW" ? "USD" : "ZMW") ? "selected" : ""}>${c}</option>`).join("")}
              </select>
            </div>
            <div class="form-group" style="width:100px;">
              <label for="fx-conv-to">To</label>
              <select id="fx-conv-to">
                ${majorCurrencies.map((c) => `<option value="${c}" ${c === homeCurr ? "selected" : ""}>${c}</option>`).join("")}
              </select>
            </div>
            <button type="submit" class="btn btn-primary">Convert</button>
            <div id="fx-conv-result" style="font-weight:700;padding:6px 10px;color:var(--green);"></div>
          </form>

          <div class="table-scroll">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Currency</th>
                  <th class="num">From ${esc(fxData.base)}</th>
                  <th class="num">To ${esc(fxData.base)}</th>
                </tr>
              </thead>
              <tbody>${fxRows}</tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  `;
}

async function submitOnlineSettings(e) {
  e.preventDefault();
  try {
    await apiPost("/api/online/settings", {
      gemini_model: document.getElementById("cfg-gemini-model").value,
      gemini_api_key: document.getElementById("cfg-gemini-key").value,
      cloud_sync_url: document.getElementById("cfg-cloud-url").value,
      cloud_sync_api_key: document.getElementById("cfg-cloud-key").value,
    });
    showToast("Online & AI settings saved.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function refreshFxRatesNow() {
  try {
    const homeCurr = (state.activeClient && state.activeClient.currency) || "ZMW";
    await apiGet(`/api/online/fx?base=${encodeURIComponent(homeCurr)}&refresh=1`);
    showToast("Refreshed live exchange rates.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function runQuickFxConvert(e) {
  e.preventDefault();
  try {
    const res = await apiPost("/api/online/fx-convert", {
      amount: Number(document.getElementById("fx-conv-amt").value || 0),
      from_currency: document.getElementById("fx-conv-from").value,
      to_currency: document.getElementById("fx-conv-to").value,
    });
    document.getElementById("fx-conv-result").textContent = `${res.original_amount.toLocaleString()} ${res.from_currency} = ${res.converted_amount.toLocaleString()} ${res.to_currency}`;
  } catch (err) {
    showToast(err.message, true);
  }
}

async function pushClientToCloud() {
  try {
    showToast("Pushing client ledger snapshot to cloud...");
    const res = await apiPost("/api/online/cloud-push", {});
    showToast(`Synced to cloud at ${res.synced_at}.`);
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function pullClientFromCloud() {
  try {
    showToast("Pulling client ledger snapshot from cloud...");
    const res = await apiPost("/api/online/cloud-pull", {});
    showToast(`Restored books from cloud (${res.synced_at}).`);
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

function restoreSnapshotFile(file) {
  if (!file) return;
  const reader = new FileReader();
  reader.onload = async () => {
    try {
      const snapshot = JSON.parse(reader.result);
      await apiPost("/api/online/snapshot-restore", { snapshot });
      showToast("Client books restored from JSON backup.");
      await renderCurrentView();
    } catch (err) {
      showToast(err.message, true);
    }
  };
  reader.readAsText(file);
}

// ============================================================================
// 11. BANK RECONCILIATION & PERIOD LOCK VIEW
// ============================================================================

let _currentReconcileData = null;

async function renderReconcile(container) {
  const qs = new URLSearchParams({
    bank_account_id: state.reconcileAccountId || "",
    statement_date: state.reconcileStmtDate || new Date().toISOString().slice(0, 10),
  });
  const ws = await apiGet(`/api/bank/reconciliation?${qs.toString()}`);
  _currentReconcileData = ws;

  const bankAccounts = ws.bank_accounts || [];
  const selectedAcc = ws.selected_account;
  if (selectedAcc && !state.reconcileAccountId) {
    state.reconcileAccountId = String(selectedAcc.id);
  }
  const lines = ws.unreconciled_lines || [];
  const history = ws.history || [];
  const closingDate = ws.closing_date || "";
  const curr = (state.activeClient && state.activeClient.currency) || "ZMW";

  // Default: if reconcileCheckedIds hasn't been set for this account, check all unreconciled lines up to statement date
  const validLineIds = new Set(lines.map((l) => l.line_id));
  state.reconcileCheckedIds = (state.reconcileCheckedIds || []).filter((id) => validLineIds.has(id));
  if (state.reconcileEndingBalance === "" && lines.length > 0 && state.reconcileCheckedIds.length === 0) {
    state.reconcileCheckedIds = lines.map((l) => l.line_id);
    const depSum = lines.reduce((acc, l) => acc + Number(l.deposit || 0), 0);
    const paySum = lines.reduce((acc, l) => acc + Number(l.payment || 0), 0);
    const defaultEnd = Number((Number(ws.beginning_balance || 0) + depSum - paySum).toFixed(2));
    state.reconcileEndingBalance = String(defaultEnd);
  }

  const checkedSet = new Set(state.reconcileCheckedIds);
  let clearedDeposits = 0;
  let clearedPayments = 0;
  for (const l of lines) {
    if (checkedSet.has(l.line_id)) {
      clearedDeposits += Number(l.deposit || 0);
      clearedPayments += Number(l.payment || 0);
    }
  }
  const begBal = Number(ws.beginning_balance || 0);
  const calcEnding = Number((begBal + clearedDeposits - clearedPayments).toFixed(2));
  const stmtEnding = Number(state.reconcileEndingBalance || 0);
  const diff = Number((stmtEnding - calcEnding).toFixed(2));
  const isBalanced = Math.abs(diff) < 0.01;

  container.innerHTML = `
    <!-- Top Row: Statement Inputs + Live Reconciliation Summary + Period Lock -->
    <div class="dashboard-split">
      <!-- Left: Statement-to-Ledger Reconciliation Controls -->
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Statement-to-Ledger Reconciliation</div>
            <div class="card-subtitle">Enter your bank statement ending date and balance, then check off cleared transactions until Difference is ${fmtMoney(0, curr)}</div>
          </div>
          <span id="rec-status-chip" class="chip ${isBalanced ? "chip-green" : "chip-orange"}">
            ${isBalanced ? `Balanced · Difference ${fmtMoney(0, curr)}` : `Difference: ${fmtMoney(diff, curr)}`}
          </span>
        </div>
        <div class="card-body">
          <div class="form-row-3" style="display:flex; flex-wrap:wrap; gap: 14px; margin-bottom: 18px; align-items: flex-end;">
            <div class="form-field form-field-account" style="flex: 1.5 1 320px; min-width: 280px;">
              <label for="rec-account-select">Bank / Credit Card Account</label>
              <select id="rec-account-select" class="form-select" onchange="onReconcileAccountChange(this.value)">
                ${bankAccounts
                  .map(
                    (b) =>
                      `<option value="${b.id}" ${String(b.id) === String(selectedAcc ? selectedAcc.id : "") ? "selected" : ""}>${esc(b.code)} — ${esc(b.name)} (${fmtMoney(b.ledger_balance, curr)})</option>`
                  )
                  .join("")}
              </select>
            </div>
            <div class="form-field" style="flex: 1 1 180px; min-width: 160px;">
              <label for="rec-stmt-date">Statement Ending Date</label>
              <input type="date" id="rec-stmt-date" class="form-input" value="${esc(ws.statement_date)}" onchange="onReconcileDateChange(this.value)" />
            </div>
            <div class="form-field" style="flex: 1 1 200px; min-width: 180px;">
              <label for="rec-stmt-ending">Statement Ending Balance (${esc(curr)})</label>
              <input type="number" step="0.01" id="rec-stmt-ending" class="form-input" value="${esc(state.reconcileEndingBalance)}" oninput="onReconcileEndingBalanceInput(this.value)" placeholder="0.00" />
            </div>
          </div>

          <!-- Live Equation Bar -->
          <div class="kpi-grid" style="grid-template-columns: repeat(5, 1fr); gap: 12px;">
            <div class="kpi-card" style="padding: 14px;">
              <div class="kpi-label">Beginning Balance</div>
              <div class="kpi-value" style="font-size: 18px;">${fmtMoney(begBal, curr)}</div>
            </div>
            <div class="kpi-card" style="padding: 14px;">
              <div class="kpi-label">+ Cleared Deposits</div>
              <div class="kpi-value amount-positive" id="rec-val-deposits" style="font-size: 18px;">${fmtMoney(clearedDeposits, curr)}</div>
            </div>
            <div class="kpi-card" style="padding: 14px;">
              <div class="kpi-label">− Cleared Payments</div>
              <div class="kpi-value" id="rec-val-payments" style="font-size: 18px;">${fmtMoney(clearedPayments, curr)}</div>
            </div>
            <div class="kpi-card" style="padding: 14px;">
              <div class="kpi-label">= Cleared Balance</div>
              <div class="kpi-value" id="rec-val-cleared" style="font-size: 18px;">${fmtMoney(calcEnding, curr)}</div>
            </div>
            <div class="kpi-card" style="padding: 14px; background: ${isBalanced ? "var(--green-tint)" : "var(--orange-tint)"};" id="rec-diff-card">
              <div class="kpi-label">Difference</div>
              <div class="kpi-value" id="rec-val-diff" style="font-size: 18px;">${fmtMoney(diff, curr)}</div>
            </div>
          </div>
        </div>
      </div>

      <!-- Right: Period Lock (Closing Date) Card -->
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Month-End Period Lock</div>
            <div class="card-subtitle">Prevent accidental edits or backdated entries in closed periods</div>
          </div>
          ${
            closingDate
              ? `<span class="chip chip-green">Locked ≤ ${esc(closingDate)}</span>`
              : `<span class="chip chip-blue">Unlocked</span>`
          }
        </div>
        <div class="card-body">
          <div class="form-field" style="margin-bottom: 14px;">
            <label for="lock-closing-date">Books Closed Through Date</label>
            <input type="date" id="lock-closing-date" class="form-input" value="${esc(closingDate)}" />
          </div>
          <p class="text-xs text-muted" style="margin-bottom: 16px;">
            When set, no journal entry, invoice, bill, or bank categorization can be added or deleted on or before this date until unlocked.
          </p>
          <div style="display:flex; gap: 8px; justify-content: flex-end;">
            ${
              closingDate
                ? `<button type="button" class="btn btn-secondary btn-sm" onclick="saveClosingDate('')">Unlock Period</button>`
                : ""
            }
            <button type="button" class="btn btn-primary btn-sm" onclick="saveClosingDate(document.getElementById('lock-closing-date').value)">Save Closing Date</button>
          </div>
        </div>
      </div>
    </div>

    <!-- Unreconciled Ledger Transactions Checklist -->
    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">Transactions to Clear (${lines.length})</div>
          <div class="card-subtitle">Check each deposit and payment that appears on your bank statement through ${esc(ws.statement_date)}</div>
        </div>
        <div style="display:flex; gap:8px;">
          <button type="button" class="btn btn-secondary btn-sm" onclick="toggleAllReconcileLines(true)">Check All</button>
          <button type="button" class="btn btn-secondary btn-sm" onclick="toggleAllReconcileLines(false)">Uncheck All</button>
          <button type="button" class="btn btn-primary btn-sm" onclick="finishBankReconciliation()">Finish &amp; Reconcile</button>
        </div>
      </div>
      ${
        lines.length === 0
          ? `
        <div class="card-body">
          <div class="empty-state">
            <div class="empty-state-title">All ledger transactions are reconciled</div>
            <div class="empty-state-desc">No unreconciled transactions exist for this bank account on or before ${esc(ws.statement_date)}.</div>
          </div>
        </div>
      `
          : `
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th style="width: 44px;">Clear</th>
                <th>Date</th>
                <th>Ref</th>
                <th>Payee</th>
                <th>Memo / Description</th>
                <th class="num">Payment (Out)</th>
                <th class="num">Deposit (In)</th>
              </tr>
            </thead>
            <tbody>
              ${lines
                .map(
                  (l) => `
                <tr>
                  <td>
                    <input type="checkbox" class="rec-line-check" data-line-id="${l.line_id}"
                      aria-label="Clear transaction ${esc(l.reference)}"
                      ${checkedSet.has(l.line_id) ? "checked" : ""}
                      onchange="toggleReconcileLine(${l.line_id}, this.checked)" />
                  </td>
                  <td>${esc(l.entry_date)}</td>
                  <td class="text-muted">${esc(l.reference)}</td>
                  <td class="font-medium">${esc(l.payee)}</td>
                  <td class="text-muted">${esc(l.memo)}</td>
                  <td class="num">${l.payment > 0 ? fmtMoney(l.payment, curr) : "—"}</td>
                  <td class="num amount-positive">${l.deposit > 0 ? fmtMoney(l.deposit, curr) : "—"}</td>
                </tr>
              `
                )
                .join("")}
            </tbody>
          </table>
        </div>
      `
      }
    </div>

    <!-- Past Reconciliations History -->
    ${
      history.length > 0
        ? `
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Reconciliation History</div>
            <div class="card-subtitle">Completed statement reconciliations for ${esc(selectedAcc ? selectedAcc.name : "this account")}</div>
          </div>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Statement Date</th>
                <th class="num">Beginning Balance</th>
                <th class="num">+ Cleared Deposits</th>
                <th class="num">− Cleared Payments</th>
                <th class="num">Ending Balance</th>
                <th class="num">Items Cleared</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              ${history
                .map(
                  (h) => `
                <tr>
                  <td class="font-semibold">${esc(h.statement_date)}</td>
                  <td class="num">${fmtMoney(h.beginning_balance, curr)}</td>
                  <td class="num amount-positive">${fmtMoney(h.cleared_deposits, curr)}</td>
                  <td class="num">${fmtMoney(h.cleared_payments, curr)}</td>
                  <td class="num font-semibold">${fmtMoney(h.ending_balance, curr)}</td>
                  <td class="num">${Number(h.cleared_count || 0)}</td>
                  <td><span class="chip chip-green">Reconciled</span></td>
                </tr>
              `
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </div>
    `
        : ""
    }
  `;
}

function onReconcileAccountChange(accId) {
  state.reconcileAccountId = String(accId || "");
  state.reconcileCheckedIds = [];
  state.reconcileEndingBalance = "";
  renderCurrentView();
}

function onReconcileDateChange(stmtDate) {
  state.reconcileStmtDate = stmtDate;
  state.reconcileEndingBalance = "";
  renderCurrentView();
}

function onReconcileEndingBalanceInput(val) {
  state.reconcileEndingBalance = val;
  recalcReconcileSummaryLive();
}

function toggleReconcileLine(lineId, isChecked) {
  const s = new Set(state.reconcileCheckedIds || []);
  if (isChecked) s.add(Number(lineId));
  else s.delete(Number(lineId));
  state.reconcileCheckedIds = Array.from(s);
  recalcReconcileSummaryLive();
}

function toggleAllReconcileLines(checkAll) {
  if (!_currentReconcileData) return;
  const lines = _currentReconcileData.unreconciled_lines || [];
  state.reconcileCheckedIds = checkAll ? lines.map((l) => l.line_id) : [];
  renderCurrentView();
}

function recalcReconcileSummaryLive() {
  if (!_currentReconcileData) return;
  const curr = (state.activeClient && state.activeClient.currency) || "ZMW";
  const lines = _currentReconcileData.unreconciled_lines || [];
  const checkedSet = new Set(state.reconcileCheckedIds || []);
  let dep = 0;
  let pay = 0;
  for (const l of lines) {
    if (checkedSet.has(l.line_id)) {
      dep += Number(l.deposit || 0);
      pay += Number(l.payment || 0);
    }
  }
  const beg = Number(_currentReconcileData.beginning_balance || 0);
  const cleared = Number((beg + dep - pay).toFixed(2));
  const ending = Number(state.reconcileEndingBalance || 0);
  const diff = Number((ending - cleared).toFixed(2));
  const isBal = Math.abs(diff) < 0.01;

  const depEl = document.getElementById("rec-val-deposits");
  const payEl = document.getElementById("rec-val-payments");
  const clrEl = document.getElementById("rec-val-cleared");
  const difEl = document.getElementById("rec-val-diff");
  const chipEl = document.getElementById("rec-status-chip");
  const cardEl = document.getElementById("rec-diff-card");

  if (depEl) depEl.textContent = fmtMoney(dep, curr);
  if (payEl) payEl.textContent = fmtMoney(pay, curr);
  if (clrEl) clrEl.textContent = fmtMoney(cleared, curr);
  if (difEl) difEl.textContent = fmtMoney(diff, curr);
  if (chipEl) {
    chipEl.className = `chip ${isBal ? "chip-green" : "chip-orange"}`;
    chipEl.textContent = isBal ? `Balanced · Difference ${fmtMoney(0, curr)}` : `Difference: ${fmtMoney(diff, curr)}`;
  }
  if (cardEl) {
    cardEl.style.background = isBal ? "var(--green-tint)" : "var(--orange-tint)";
  }
}

async function finishBankReconciliation() {
  if (!_currentReconcileData || !_currentReconcileData.selected_account) return;
  try {
    const res = await apiPost("/api/bank/reconcile", {
      bank_account_id: Number(_currentReconcileData.selected_account.id),
      statement_date: state.reconcileStmtDate,
      ending_balance: Number(state.reconcileEndingBalance || 0),
      line_ids: state.reconcileCheckedIds || [],
    });
    showToast(`Reconciled ${res.cleared_count} transactions successfully.`);
    state.reconcileCheckedIds = [];
    state.reconcileEndingBalance = "";
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function saveClosingDate(closingDate) {
  try {
    const prevDate = (state.activeClient && state.activeClient.closing_date) || "";
    const nextDate = String(closingDate || "").trim();
    const isUnlocking = Boolean(prevDate) && (!nextDate || nextDate < prevDate);
    let reason = "";
    if (isUnlocking) {
      reason = window.prompt(
        `Unlocking or moving back the closing date (from ${prevDate} to ${nextDate || "unlocked"}) requires an audit reason:`
      );
      if (reason === null) return; // cancelled
      reason = reason.trim();
      if (!reason) {
        showToast("A reason is mandatory to unlock a closed period.", true);
        return;
      }
    }
    const res = await apiPost("/api/clients/closing-date", {
      closing_date: nextDate,
      reason,
      actor_id: (state.firmOverview && state.firmOverview.accountant_name) || "Accountant",
    });
    showToast(
      res.closing_date
        ? `Period ${res.action === "UNLOCK" ? "adjusted" : "locked"} through ${res.closing_date}.`
        : "Period lock removed (logged to audit trail)."
    );
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function openEntityHistory(entityType, entityId, label) {
  const modal = document.getElementById("modal-history-drawer");
  const titleEl = document.getElementById("history-drawer-title");
  const subEl = document.getElementById("history-drawer-subtitle");
  const bodyEl = document.getElementById("history-drawer-body");
  if (!modal || !bodyEl) return;

  titleEl.textContent = `Audit History — ${label || `${entityType} #${entityId}`}`;
  subEl.textContent = `Entity: ${entityType} #${entityId} · Append-only SHA-256 hash-chained log`;
  bodyEl.innerHTML = `<div style="text-align:center; padding:24px; color:var(--text-muted);">Loading audit trail...</div>`;
  modal.showModal();

  try {
    const qs = new URLSearchParams({
      entity_type: entityType,
      entity_id: String(entityId),
      limit: "100",
    });
    const data = await apiGet(`/api/audit-logs?${qs.toString()}`);
    const logs = data.logs || [];
    if (!logs.length) {
      bodyEl.innerHTML = `<div class="empty-state"><div class="empty-state-text">No audit history entries recorded for this record yet.</div></div>`;
      return;
    }
    bodyEl.innerHTML = `
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Timestamp (UTC)</th>
              <th>User</th>
              <th>Action</th>
              <th>Reason &amp; State Diff</th>
              <th>SHA-256</th>
            </tr>
          </thead>
          <tbody>
            ${logs
              .map(
                (l) => `
              <tr>
                <td style="font-size:12px; color:var(--text-muted);">${esc(l.timestamp)}</td>
                <td><strong>${esc(l.user_id || l.actor_id || "system")}</strong></td>
                <td><span class="badge badge-blue">${esc(l.action)}</span></td>
                <td>
                  <div>${esc(l.reason || "—")}</div>
                  <details style="margin-top:4px; font-size:12px;">
                    <summary style="cursor:pointer; color:var(--primary); font-weight:600;">View Before / After</summary>
                    <div style="display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-top:6px;">
                      <pre style="margin:0; font-size:11px; white-space:pre-wrap; background:#F8F9FB; padding:6px; border-radius:4px;">${esc(formatAuditJson(l.before_json))}</pre>
                      <pre style="margin:0; font-size:11px; white-space:pre-wrap; background:#F8F9FB; padding:6px; border-radius:4px;">${esc(formatAuditJson(l.after_json))}</pre>
                    </div>
                  </details>
                </td>
                <td><code title="${esc(l.row_hash || "")}" style="font-size:11px;">${esc((l.row_hash || "").slice(0, 10) || "—")}</code></td>
              </tr>
            `
              )
              .join("")}
          </tbody>
        </table>
      </div>
    `;
  } catch (err) {
    bodyEl.innerHTML = `<div class="form-error-banner">${esc(err.message)}</div>`;
  }
}

async function verifyAuditChainUI(scope, clientId) {
  const outEl = document.getElementById("audit-chain-verify-result");
  try {
    const res = await apiPost("/api/audit-logs/verify", {
      scope: scope || "client",
      client_id: clientId || "",
    });
    if (res.results) {
      const ok = Boolean(res.all_valid);
      const summary = res.results
        .map((r) =>
          r.valid
            ? `✓ ${esc(r.client_name)}: ${r.checked_count} rows verified (head ${(r.head_hash || "").slice(0, 10)})`
            : `✕ ${esc(r.client_name)}: BROKEN at row #${r.first_broken_id} — ${esc(r.first_broken_reason)}`
        )
        .join("<br/>");
      if (outEl) {
        outEl.innerHTML = `
          <div style="margin:10px 0; padding:12px 14px; border-radius:8px; font-size:12px; line-height:1.5; background:${ok ? "#ECFDF5" : "#FEF2F2"}; color:${ok ? "#065F46" : "#991B1B"}; border:1px solid ${ok ? "#A7F3D0" : "#FECACA"};">
            <strong>${ok ? "Audit Hash Chain Verified (Intact)" : "TAMPERING DETECTED IN AUDIT CHAIN"}</strong><br/>
            ${summary}
          </div>
        `;
      }
      showToast(ok ? "All client audit hash chains verified intact." : "Audit chain verification failed!", !ok);
    } else {
      const ok = Boolean(res.valid);
      if (outEl) {
        outEl.innerHTML = `
          <div style="margin:10px 0; padding:12px 14px; border-radius:8px; font-size:12px; line-height:1.5; background:${ok ? "#ECFDF5" : "#FEF2F2"}; color:${ok ? "#065F46" : "#991B1B"}; border:1px solid ${ok ? "#A7F3D0" : "#FECACA"};">
            <strong>${ok ? `Audit Chain Verified (${res.checked_count} rows, head ${(res.head_hash || "").slice(0, 12)})` : `TAMPERING DETECTED at row #${res.first_broken_id}: ${esc(res.first_broken_reason)}`}</strong>
          </div>
        `;
      }
      showToast(ok ? `Audit chain verified (${res.checked_count} rows).` : `Chain broken at row #${res.first_broken_id}!`, !ok);
    }
  } catch (err) {
    showToast(err.message, true);
  }
}

// ============================================================================
// 15. FIXED ASSET REGISTER, DEPRECIATION & BULK RECLASSIFY TRANSACTIONS
// ============================================================================

function switchAssetsReclassifyTab(tab) {
  state.assetsReclassifyTab = tab;
  renderCurrentView();
}

async function renderAssetsReclassify(container) {
  const curr = (state.activeClient && state.activeClient.currency) || "ZMW";

  if (state.assetsReclassifyTab === "reclassify") {
    const qs = new URLSearchParams({
      start_date: state.reportStartDate,
      end_date: state.reportEndDate,
      account_id: state.reclassifyAccountId || "",
      search: state.reclassifySearch || "",
    });
    const data = await apiGet(`/api/accounting/reclassify-lines?${qs.toString()}`);
    const lines = data.lines || [];
    const validIds = new Set(lines.map((l) => l.line_id));
    state.reclassifySelectedIds = (state.reclassifySelectedIds || []).filter((id) => validIds.has(id));
    const selSet = new Set(state.reclassifySelectedIds);

    container.innerHTML = `
      <div class="filter-bar-card no-print">
        <div class="quick-date-pills">
          <button type="button" class="btn btn-secondary btn-sm" onclick="switchAssetsReclassifyTab('assets')">
            Fixed Asset Register &amp; Depreciation
          </button>
          <button type="button" class="btn btn-primary btn-sm" onclick="switchAssetsReclassifyTab('reclassify')">
            Bulk Reclassify Transactions (Accountant Tool)
          </button>
        </div>
        <div class="filter-group">
          <div class="filter-field">
            <label for="reclass-start">From</label>
            <input type="date" id="reclass-start" class="form-input" value="${esc(state.reportStartDate)}" onchange="state.reportStartDate=this.value; renderCurrentView();" />
          </div>
          <div class="filter-field">
            <label for="reclass-end">To</label>
            <input type="date" id="reclass-end" class="form-input" value="${esc(state.reportEndDate)}" onchange="state.reportEndDate=this.value; renderCurrentView();" />
          </div>
          <div class="filter-field form-field-account" style="min-width: 320px;">
            <label for="reclass-acc-filter">Filter Current Account</label>
            ${renderAccountCombobox({
              id: "reclass-acc-filter",
              value: state.reclassifyAccountId,
              placeholder: "All Accounts",
              onChangeAttr: "state.reclassifyAccountId=this.value; renderCurrentView();",
              ariaLabel: "Filter Current Account"
            })}
          </div>
          <div class="filter-field">
            <label for="reclass-search">Search Payee / Memo</label>
            <input type="text" id="reclass-search" class="form-input" placeholder="Keyword..." value="${esc(state.reclassifySearch)}" oninput="state.reclassifySearch=this.value; renderCurrentView();" />
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Bulk Reclassify Ledger Transactions</div>
            <div class="card-subtitle">Select misposted expense, revenue, or asset lines and move them to the correct Chart of Accounts category in one click</div>
          </div>
          <span class="chip chip-blue">${selSet.size} of ${lines.length} selected</span>
        </div>

        <div class="card-body" style="border-bottom: 1px solid var(--border-row); display:flex; gap:12px; align-items:flex-end; flex-wrap:wrap;">
          <div class="form-field form-field-account" style="flex:1.4; min-width: 320px;">
            <label for="reclass-target-acc" class="required">Move Selected Lines To Target Account</label>
            ${renderAccountCombobox({
              id: "reclass-target-acc",
              value: state.reclassifyTargetAccountId,
              placeholder: "— Select Target Account —",
              required: true,
              onChangeAttr: "state.reclassifyTargetAccountId=this.value",
              ariaLabel: "Move Selected Lines To Target Account"
            })}
          </div>
          <div class="form-field" style="flex:1; min-width:180px;">
            <label for="reclass-new-payee">Update Payee Name (Optional)</label>
            <input type="text" id="reclass-new-payee" class="form-input" placeholder="Leave blank to keep existing payee" value="${esc(state.reclassifyNewPayee)}" oninput="state.reclassifyNewPayee=this.value" />
          </div>
          <div style="display:flex; gap:8px;">
            <button type="button" class="btn btn-secondary" onclick="toggleSelectAllReclassify(${ lines.length > 0 && selSet.size === lines.length ? "false" : "true" })">
              ${lines.length > 0 && selSet.size === lines.length ? "Clear Selection" : "Select All"}
            </button>
            <button type="button" class="btn btn-primary" onclick="executeBulkReclassify()">
              Reclassify Selected (${selSet.size})
            </button>
          </div>
        </div>

        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th style="width:42px; text-align:center;">✓</th>
                <th>Date</th>
                <th>Ref</th>
                <th>Payee</th>
                <th>Description / Memo</th>
                <th>Current Account</th>
                <th class="num">Debit</th>
                <th class="num">Credit</th>
              </tr>
            </thead>
            <tbody>
              ${
                lines.length === 0
                  ? `<tr><td colspan="8" style="text-align:center; padding:28px; color:var(--text-muted);">No matching ledger lines found in this period.</td></tr>`
                  : lines
                      .map((l) => {
                        const checked = selSet.has(l.line_id);
                        return `
                      <tr class="clickable-row" onclick="toggleReclassifyLine(${l.line_id})">
                        <td style="text-align:center;" onclick="event.stopPropagation();">
                          <input type="checkbox" ${checked ? "checked" : ""} onchange="toggleReclassifyLine(${l.line_id})" aria-label="Select line ${l.line_id}" />
                        </td>
                        <td>${esc(l.entry_date)}</td>
                        <td class="text-muted">${esc(l.reference || "—")}</td>
                        <td class="font-semibold">${esc(l.payee || "—")}</td>
                        <td>${esc(l.description || l.memo || "—")}</td>
                        <td><span class="chip chip-blue">${esc(l.account_code)} — ${esc(l.account_name)}</span></td>
                        <td class="num">${l.debit > 0 ? fmtMoney(l.debit, curr) : "—"}</td>
                        <td class="num">${l.credit > 0 ? fmtMoney(l.credit, curr) : "—"}</td>
                      </tr>
                    `;
                      })
                      .join("")
              }
            </tbody>
          </table>
        </div>
      </div>
    `;
    return;
  }

  // TAB 1: Fixed Asset Register & Straight-Line Depreciation
  const faData = await apiGet("/api/fixed-assets");
  const assets = faData.assets || [];
  const totals = faData.totals || {};

  container.innerHTML = `
    <div class="filter-bar-card no-print">
      <div class="quick-date-pills">
        <button type="button" class="btn btn-primary btn-sm" onclick="switchAssetsReclassifyTab('assets')">
          Fixed Asset Register &amp; Depreciation
        </button>
        <button type="button" class="btn btn-secondary btn-sm" onclick="switchAssetsReclassifyTab('reclassify')">
          Bulk Reclassify Transactions (Accountant Tool)
        </button>
      </div>
    </div>

    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">Total Fixed Assets at Cost</div>
        <div class="kpi-value">${fmtMoney(totals.total_cost || 0, curr)}</div>
        <div><span class="chip chip-blue">${assets.length} registered asset(s)</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Accumulated Depreciation (1510)</div>
        <div class="kpi-value">${fmtMoney(totals.total_accumulated_depreciation || 0, curr)}</div>
        <div><span class="chip chip-orange">Contra-asset reserve</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Net Book Value (NBV)</div>
        <div class="kpi-value amount-positive">${fmtMoney(totals.total_net_book_value || 0, curr)}</div>
        <div><span class="chip chip-green">Carrying Balance Sheet Value</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Monthly Depreciation Run-Rate</div>
        <div class="kpi-value">${fmtMoney(totals.total_monthly_depreciation || 0, curr)}</div>
        <div><span class="chip chip-blue">Straight-Line Expense (5800)</span></div>
      </div>
    </div>

    <!-- One-Click Depreciation Journal Card + Register New Asset Form -->
    <div class="dashboard-split">
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Register New Fixed Asset</div>
            <div class="card-subtitle">Track equipment, computers, vehicles, and furniture with automatic straight-line depreciation</div>
          </div>
        </div>
        <div class="card-body">
          <form onsubmit="submitNewFixedAsset(event)" class="form-grid">
            <div class="form-group">
              <label for="fa-code">Asset Tag / Code</label>
              <input type="text" id="fa-code" placeholder="e.g. FA-001" />
            </div>
            <div class="form-group">
              <label for="fa-name">Asset Name / Description *</label>
              <input type="text" id="fa-name" required placeholder="e.g. MacBook Pro 16-inch / Toyota Hilux" />
            </div>
            <div class="form-group">
              <label for="fa-cat">Asset Category</label>
              <select id="fa-cat">
                <option value="Computers & IT">Computers &amp; IT (25% / 4 yrs)</option>
                <option value="Motor Vehicles">Motor Vehicles (20% / 5 yrs)</option>
                <option value="Office Furniture">Office Furniture (20% / 5 yrs)</option>
                <option value="Plant & Machinery">Plant &amp; Machinery (25% / 4 yrs)</option>
              </select>
            </div>
            <div class="form-group">
              <label for="fa-date">Purchase Date *</label>
              <input type="date" id="fa-date" required value="${new Date().toISOString().slice(0, 10)}" />
            </div>
            <div class="form-group">
              <label for="fa-cost">Purchase Cost (${esc(curr)}) *</label>
              <input type="number" step="0.01" min="0.01" id="fa-cost" required placeholder="35000.00" />
            </div>
            <div class="form-group">
              <label for="fa-salvage">Residual / Salvage Value (${esc(curr)})</label>
              <input type="number" step="0.01" min="0" id="fa-salvage" value="0" />
            </div>
            <div class="form-group">
              <label for="fa-life">Useful Life (Years) *</label>
              <input type="number" step="0.5" min="0.5" id="fa-life" value="4" required />
            </div>
            <div class="form-group" style="display:flex; align-items:flex-end;">
              <button type="submit" class="btn btn-primary" style="width:100%;">+ Add Fixed Asset</button>
            </div>
          </form>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">One-Click Depreciation Journal</div>
            <div class="card-subtitle">Posts Debit 5800 Depreciation Expense and Credit 1510 Accumulated Depreciation across all active assets</div>
          </div>
          <span class="chip chip-green">Auto-Balanced</span>
        </div>
        <div class="card-body">
          <div class="form-grid">
            <div class="form-group">
              <label for="dep-date">Depreciation Entry Date</label>
              <input type="date" id="dep-date" value="${esc(state.depRunDate)}" onchange="state.depRunDate=this.value" />
            </div>
            <div class="form-group">
              <label for="dep-months">Period Length (Months)</label>
              <select id="dep-months" onchange="state.depPeriodMonths=Number(this.value)">
                <option value="1" ${state.depPeriodMonths === 1 ? "selected" : ""}>1 Month (Monthly Close — ${fmtMoney(totals.total_monthly_depreciation || 0, curr)})</option>
                <option value="3" ${state.depPeriodMonths === 3 ? "selected" : ""}>3 Months (Quarterly — ${fmtMoney((totals.total_monthly_depreciation || 0) * 3, curr)})</option>
                <option value="12" ${state.depPeriodMonths === 12 ? "selected" : ""}>12 Months (Full Year — ${fmtMoney((totals.total_monthly_depreciation || 0) * 12, curr)})</option>
              </select>
            </div>
            <div class="form-group span-2">
              <label for="dep-ref">Journal Reference</label>
              <input type="text" id="dep-ref" placeholder="e.g. DEP-2026-11" value="${esc(state.depReference)}" oninput="state.depReference=this.value" />
            </div>
            <div class="form-group span-2">
              <button type="button" class="btn btn-primary" style="width:100%;" onclick="postFixedAssetDepreciationNow()">
                Post Depreciation Journal Entry
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">Fixed Asset Schedule &amp; Net Book Value Register</div>
          <div class="card-subtitle">Straight-line depreciation schedule tied to General Ledger accounts 1500, 1510, and 5800</div>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Asset</th>
              <th>Purchase Date</th>
              <th class="num">Cost</th>
              <th class="num">Accum. Dep.</th>
              <th class="num">Net Book Value</th>
              <th class="num">Monthly Dep.</th>
            </tr>
          </thead>
          <tbody>
            ${
              assets.length === 0
                ? `<tr><td colspan="6" style="text-align:center; padding:28px; color:var(--text-muted);">No fixed assets registered yet. Add an asset above to compute straight-line depreciation.</td></tr>`
                : assets
                    .map(
                      (a) => `
                  <tr>
                    <td>
                      <div class="font-semibold">${esc(a.asset_name)}</div>
                      <div class="text-xs text-muted">${esc(a.asset_code)} · ${esc(a.category)}</div>
                    </td>
                    <td class="text-muted">${esc(a.purchase_date)}</td>
                    <td class="num">${fmtMoney(a.cost, curr)}</td>
                    <td class="num">${fmtMoney(a.accumulated_depreciation, curr)}</td>
                    <td class="num font-semibold amount-positive">${fmtMoney(a.net_book_value, curr)}</td>
                    <td class="num">
                      <div>${fmtMoney(a.monthly_depreciation, curr)}</div>
                      <div class="text-xs text-muted">${Number(a.useful_life_years)} yrs</div>
                    </td>
                  </tr>
                `
                    )
                    .join("")
            }
          </tbody>
        </table>
      </div>
    </div>
  `;
}

async function submitNewFixedAsset(e) {
  e.preventDefault();
  try {
    await apiPost("/api/fixed-assets", {
      asset_code: document.getElementById("fa-code").value.trim(),
      asset_name: document.getElementById("fa-name").value.trim(),
      category: document.getElementById("fa-cat").value,
      purchase_date: document.getElementById("fa-date").value,
      cost: Number(document.getElementById("fa-cost").value || 0),
      salvage_value: Number(document.getElementById("fa-salvage").value || 0),
      useful_life_years: Number(document.getElementById("fa-life").value || 4),
    });
    showToast("Fixed asset added to register.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function postFixedAssetDepreciationNow() {
  try {
    const depDate = document.getElementById("dep-date")
      ? document.getElementById("dep-date").value
      : state.depRunDate;
    const months = document.getElementById("dep-months")
      ? Number(document.getElementById("dep-months").value || 1)
      : state.depPeriodMonths;
    const ref = document.getElementById("dep-ref")
      ? document.getElementById("dep-ref").value
      : state.depReference;

    const res = await apiPost("/api/fixed-assets/depreciate", {
      dep_date: depDate,
      period_months: months,
      reference: ref,
    });
    showToast(
      `Posted Depreciation Journal #${res.journal_entry_id} across ${res.assets_depreciated} asset(s).`
    );
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

function toggleReclassifyLine(lineId) {
  const idx = state.reclassifySelectedIds.indexOf(lineId);
  if (idx >= 0) {
    state.reclassifySelectedIds.splice(idx, 1);
  } else {
    state.reclassifySelectedIds.push(lineId);
  }
  renderCurrentView();
}

function toggleSelectAllReclassify(selectAll) {
  if (!selectAll) {
    state.reclassifySelectedIds = [];
    renderCurrentView();
    return;
  }
  const checkboxes = document.querySelectorAll("#view-container tbody input[type='checkbox']");
  // Re-fetch IDs from current rendered rows
  apiGet(
    `/api/accounting/reclassify-lines?start_date=${encodeURIComponent(state.reportStartDate)}&end_date=${encodeURIComponent(state.reportEndDate)}&account_id=${encodeURIComponent(state.reclassifyAccountId || "")}&search=${encodeURIComponent(state.reclassifySearch || "")}`
  ).then((data) => {
    state.reclassifySelectedIds = (data.lines || []).map((l) => l.line_id);
    renderCurrentView();
  });
}

async function executeBulkReclassify() {
  const targetAcc = document.getElementById("reclass-target-acc")
    ? document.getElementById("reclass-target-acc").value
    : state.reclassifyTargetAccountId;
  const newPayee = document.getElementById("reclass-new-payee")
    ? document.getElementById("reclass-new-payee").value
    : state.reclassifyNewPayee;
  if (!state.reclassifySelectedIds.length) {
    showToast("Select at least one transaction line to reclassify.", true);
    return;
  }
  if (!targetAcc) {
    showToast("Choose a Target Account category first.", true);
    return;
  }
  try {
    const res = await apiPost("/api/accounting/reclassify", {
      line_ids: state.reclassifySelectedIds,
      target_account_id: Number(targetAcc),
      new_payee: newPayee,
      reason: "Bulk accountant reclassification",
    });
    state.reclassifySelectedIds = [];
    showToast(`Audit reclassification posted (${res.reference || "JE-RECL"} — transferred ${res.reclassified_count} line balances).`);
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

// ============================================================================
// Global Event Listeners & Modal Form Submissions
// ============================================================================

function closeQbMenu() {
  const menu = document.getElementById("qb-new-menu");
  if (menu) menu.classList.add("hidden");
}

document.addEventListener("DOMContentLoaded", async () => {
  // QuickBooks "+ New" popover button and Export dropdown close on outside click
  const qbBtn = document.getElementById("btn-qb-new");
  const qbMenu = document.getElementById("qb-new-menu");
  if (qbBtn && qbMenu) {
    qbBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      qbMenu.classList.toggle("hidden");
    });
  }
  document.addEventListener("click", (e) => {
    if (qbMenu && !qbMenu.contains(e.target) && e.target !== qbBtn) {
      qbMenu.classList.add("hidden");
    }
    const expMenu = document.getElementById("export-dropdown-menu");
    if (expMenu && !expMenu.contains(e.target)) {
      expMenu.classList.add("hidden");
    }
    if (!e.target.closest(".sidebar-client-combo")) {
      const clientMenu = document.getElementById("client-dropdown-menu");
      if (clientMenu) clientMenu.classList.add("hidden");
    }
    if (!e.target.closest(".close-progress-wrap")) {
      document.querySelectorAll(".close-popover").forEach((p) => p.classList.add("hidden"));
      document.querySelectorAll(".close-progress-btn").forEach((b) => b.classList.remove("active"));
    }
    if (!e.target.closest(".dropdown-wrap")) {
      document.querySelectorAll(".row-action-menu").forEach((m) => m.classList.add("hidden"));
    }
  });

  // Keep select title tooltip in sync on value changes
  document.addEventListener("change", (e) => {
    if (e.target && e.target.tagName === "SELECT") {
      syncSelectTitle(e.target);
    }
  });

  // Sidebar navigation
  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      const extra = {};
      if (btn.dataset.subtab) {
        extra.subtab = btn.dataset.subtab;
      }
      if (btn.dataset.firmView) {
        enterFirmWorkspace(btn.dataset.firmView);
      } else if (btn.dataset.view) {
        switchView(btn.dataset.view, extra);
      }
    });
  });

  // Global search bar in topbar
  const globalSearch = document.getElementById("global-search-input");
  if (globalSearch) {
    globalSearch.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        const q = globalSearch.value.trim();
        if (state.currentView === "banking") {
          state.bankSearch = q;
          renderCurrentView();
        } else {
          state.scheduleSearch = q;
          switchView("transaction-schedule");
        }
      }
    });
  }

  // Close modal buttons
  document.querySelectorAll("[data-close-modal]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const modal = document.getElementById(btn.dataset.closeModal);
      if (modal) modal.close();
    });
  });

  // Workspace switcher: Firm Home & My Firm's Books buttons
  // Note: ws-btn-firm-home and ws-btn-my-firm already bind onclick in index.html; avoid double-firing.
  const backFirmBtn = document.getElementById("btn-back-to-firm");
  if (backFirmBtn) {
    backFirmBtn.addEventListener("click", () => enterFirmWorkspace("firm-home"));
  }
  const bannerFirmLink = document.getElementById("banner-link-firm-home");
  if (bannerFirmLink) {
    bannerFirmLink.addEventListener("click", () => enterFirmWorkspace("firm-home"));
  }

  // Searchable client dropdown filter in sidebar
  const wsClientSearch = document.getElementById("ws-client-search");
  if (wsClientSearch) {
    wsClientSearch.addEventListener("input", () => {
      updateWorkspaceChrome();
    });
  }

  // Client switcher dropdown
  document.getElementById("client-select").addEventListener("change", async (e) => {
    const targetId = e.target.value;
    if (!targetId) return;
    await enterClientWorkspace(targetId, "dashboard");
  });

  // 1. New Client Onboarding Modal
  document.getElementById("btn-new-client").addEventListener("click", () => {
    openClientModal();
  });

  document.getElementById("form-client").addEventListener("submit", async (e) => {
    e.preventDefault();
    showModalError("err-client", "");
    const name = document.getElementById("client-name").value.trim();
    if (!name) {
      showModalError("err-client", "Company / Client Name is required.");
      return;
    }
    try {
      const res = await apiPost("/api/clients", {
        name,
        status: document.getElementById("client-status") ? document.getElementById("client-status").value : "Active",
        industry: document.getElementById("client-industry").value,
        currency: document.getElementById("client-currency").value,
        tax_id: document.getElementById("client-tax-id") ? document.getElementById("client-tax-id").value : "",
        fiscal_year_end: document.getElementById("client-fye").value,
        start_date: document.getElementById("client-start-date") ? document.getElementById("client-start-date").value : "",
        contact_name: document.getElementById("client-contact-name") ? document.getElementById("client-contact-name").value : "",
        contact_email: document.getElementById("client-contact-email") ? document.getElementById("client-contact-email").value : "",
        notes: document.getElementById("client-notes") ? document.getElementById("client-notes").value : "",
        seed_default_coa: document.getElementById("client-seed-coa") ? document.getElementById("client-seed-coa").checked : true,
        seed_demo_data: document.getElementById("client-seed-demo").checked,
      });
      document.getElementById("modal-client").close();
      state.bankFilterAccountId = "";
      state.scheduleAccountId = "";
      showToast("Created client books and opened client workspace.");
      const newClientId = res && res.client ? res.client.id : res.active_client_id;
      if (newClientId) {
        await enterClientWorkspace(newClientId, "dashboard");
      } else {
        state.workspaceLevel = "client";
        await switchView("dashboard");
      }
    } catch (err) {
      showModalError("err-client", err.message);
    }
  });

  // Topbar Upload button & Sidebar Export Package button
  document.getElementById("btn-quick-upload").addEventListener("click", () => {
    openUploadModal();
  });
  document.getElementById("btn-export-package").addEventListener("click", () => {
    window.location.href = `/api/reports/export?type=financial-package&format=xlsx&start_date=${state.reportStartDate}&end_date=${state.reportEndDate}`;
  });

  // 2. Upload Statement Modal events
  document.getElementById("upload-file-input").addEventListener("change", (e) => {
    handleFileSelected(e.target.files[0]);
  });
  document.getElementById("btn-commit-import").addEventListener("click", () => {
    commitBankImport();
  });

  // 3. Split Modal events
  document.getElementById("btn-add-split-line").addEventListener("click", () => {
    addSplitLineRow();
  });
  document.getElementById("form-split").addEventListener("submit", async (e) => {
    e.preventDefault();
    showModalError("err-split", "");
    const txId = Number(document.getElementById("split-tx-id").value);
    const payee = document.getElementById("split-payee").value;
    const memo = document.getElementById("split-memo").value;
    const splits = [];
    document.querySelectorAll("#split-lines-tbody tr").forEach((tr) => {
      const accId = tr.querySelector(".split-line-acc").value;
      const desc = tr.querySelector(".split-line-desc").value;
      const amt = Number(tr.querySelector(".split-line-amt").value || 0);
      if (accId && amt > 0) {
        splits.push({ account_id: Number(accId), description: desc, amount: amt });
      }
    });
    if (splits.length < 2) {
      showModalError("err-split", "Please select an account category and positive amount for at least 2 split lines.");
      return;
    }
    try {
      await apiPost("/api/bank/categorize", {
        tx_id: txId,
        payee,
        memo,
        splits,
      });
      document.getElementById("modal-split").close();
      showToast("Split transaction posted to General Ledger.");
      await renderCurrentView();
    } catch (err) {
      showModalError("err-split", err.message);
    }
  });

  // 4. Journal Entry Modal events
  document.getElementById("btn-add-je-line").addEventListener("click", () => {
    addJeLineRow();
  });
  document.getElementById("form-je").addEventListener("submit", async (e) => {
    e.preventDefault();
    showModalError("err-je", "");
    const memo = document.getElementById("je-memo").value.trim();
    if (!memo) {
      showModalError("err-je", "Memo / Narrative is required.");
      return;
    }
    const lines = [];
    document.querySelectorAll("#je-lines-tbody tr").forEach((tr) => {
      const accId = tr.querySelector(".je-line-acc").value;
      const desc = tr.querySelector(".je-line-desc").value;
      const dr = Number(tr.querySelector(".je-line-dr").value || 0);
      const cr = Number(tr.querySelector(".je-line-cr").value || 0);
      if (accId && (dr > 0 || cr > 0)) {
        lines.push({
          account_id: Number(accId),
          description: desc,
          debit: dr,
          credit: cr,
        });
      }
    });
    if (lines.length < 2) {
      showModalError("err-je", "Please enter at least two balanced debit and credit lines.");
      return;
    }
    try {
      await apiPost("/api/journal", {
        entry_date: document.getElementById("je-date").value,
        reference: document.getElementById("je-ref").value,
        payee: document.getElementById("je-payee").value,
        memo,
        lines,
      });
      document.getElementById("modal-je").close();
      showToast("Balanced Journal Entry posted.");
      await renderCurrentView();
    } catch (err) {
      showModalError("err-je", err.message);
    }
  });

  // 5. Account Modal submit
  document.getElementById("form-account").addEventListener("submit", async (e) => {
    e.preventDefault();
    showModalError("err-account", "");
    const code = document.getElementById("acc-code").value.trim();
    const name = document.getElementById("acc-name").value.trim();
    if (!code || !name) {
      showModalError("err-account", "Account Code and Account Name are required.");
      return;
    }
    try {
      await apiPost("/api/accounts", {
        id: document.getElementById("acc-id").value || null,
        code,
        name,
        type: document.getElementById("acc-type").value,
        subtype: document.getElementById("acc-subtype").value,
        description: document.getElementById("acc-desc").value,
      });
      document.getElementById("modal-account").close();
      showToast("Account saved.");
      await renderCurrentView();
    } catch (err) {
      showModalError("err-account", err.message);
    }
  });

  // 6. Invoice Modal submit
  document.getElementById("form-invoice").addEventListener("submit", async (e) => {
    e.preventDefault();
    showModalError("err-invoice", "");
    const invNum = document.getElementById("inv-num").value.trim();
    const customer = document.getElementById("inv-customer").value.trim();
    const desc = document.getElementById("inv-desc").value.trim();
    const accId = document.getElementById("inv-acc").value;
    const amt = Number(document.getElementById("inv-amt").value || 0);
    if (!invNum || !customer || !desc || !accId || amt <= 0) {
      showModalError("err-invoice", "Please fill in all required invoice fields and a positive amount.");
      return;
    }
    try {
      const taxCode = document.getElementById("inv-tax-code") ? document.getElementById("inv-tax-code").value : "OUT_OF_SCOPE";
      const invCurr = document.getElementById("inv-currency") ? document.getElementById("inv-currency").value : "ZMW";
      const invFx = document.getElementById("inv-fx-rate") ? Number(document.getElementById("inv-fx-rate").value || 1) : 1;
      await apiPost("/api/invoices", {
        invoice_number: invNum,
        customer_name: customer,
        issue_date: document.getElementById("inv-date").value,
        due_date: document.getElementById("inv-due").value,
        currency: invCurr,
        fx_rate: invFx,
        items: [
          {
            description: desc,
            quantity: 1,
            unit_price: amt,
            account_id: Number(accId),
            tax_code: taxCode,
          },
        ],
      });
      document.getElementById("modal-invoice").close();
      showToast("Invoice created and posted to Accounts Receivable.");
      state.arApTab = "invoices";
      if (state.currentView !== "invoices-bills") {
        await switchView("invoices-bills", { subtab: "invoices" });
      } else {
        await renderCurrentView();
      }
    } catch (err) {
      showModalError("err-invoice", err.message);
    }
  });

  // 7. Bill Modal submit
  document.getElementById("form-bill").addEventListener("submit", async (e) => {
    e.preventDefault();
    showModalError("err-bill", "");
    const billNum = document.getElementById("bill-num").value.trim();
    const vendor = document.getElementById("bill-vendor").value.trim();
    const desc = document.getElementById("bill-desc").value.trim();
    const accId = document.getElementById("bill-acc").value;
    const amt = Number(document.getElementById("bill-amt").value || 0);
    if (!billNum || !vendor || !desc || !accId || amt <= 0) {
      showModalError("err-bill", "Please fill in all required bill fields and a positive amount.");
      return;
    }
    try {
      const vendorTpin = document.getElementById("bill-vendor-tpin") ? document.getElementById("bill-vendor-tpin").value.trim() : "";
      const taxCode = document.getElementById("bill-tax-code") ? document.getElementById("bill-tax-code").value : "OUT_OF_SCOPE";
      const whtCategory = document.getElementById("bill-wht-category") ? document.getElementById("bill-wht-category").value : "";
      const billCurr = document.getElementById("bill-currency") ? document.getElementById("bill-currency").value : "ZMW";
      const billFx = document.getElementById("bill-fx-rate") ? Number(document.getElementById("bill-fx-rate").value || 1) : 1;
      await apiPost("/api/bills", {
        bill_number: billNum,
        vendor_name: vendor,
        vendor_tpin: vendorTpin,
        issue_date: document.getElementById("bill-date").value,
        due_date: document.getElementById("bill-due").value,
        currency: billCurr,
        fx_rate: billFx,
        items: [
          {
            description: desc,
            amount: amt,
            account_id: Number(accId),
            tax_code: taxCode,
            wht_category: whtCategory,
          },
        ],
      });
      document.getElementById("modal-bill").close();
      showToast("Vendor bill recorded in Accounts Payable.");
      state.arApTab = "bills";
      if (state.currentView !== "invoices-bills") {
        await switchView("invoices-bills", { subtab: "bills" });
      } else {
        await renderCurrentView();
      }
    } catch (err) {
      showModalError("err-bill", err.message);
    }
  });

  // 8. Bank Rule Modal submit
  document.getElementById("form-rule").addEventListener("submit", async (e) => {
    e.preventDefault();
    showModalError("err-rule", "");
    const name = document.getElementById("rule-name").value.trim();
    const pattern = document.getElementById("rule-pattern").value.trim();
    const accId = document.getElementById("rule-account").value;
    if (!name || !pattern || !accId) {
      showModalError("err-rule", "Rule Name, Keywords, and Target Account Category are required.");
      return;
    }
    try {
      const res = await apiPost("/api/rules", {
        name,
        match_type: document.getElementById("rule-match-type").value,
        pattern,
        direction: document.getElementById("rule-direction").value,
        target_account_id: Number(accId),
        default_payee: document.getElementById("rule-payee").value,
        priority: 30,
      });
      document.getElementById("modal-rule").close();
      showToast(`Rule saved (${res.matched_count} unmatched bank items matched).`);
      if (state.currentView !== "rules") {
        await switchView("rules");
      } else {
        await renderCurrentView();
      }
    } catch (err) {
      showModalError("err-rule", err.message);
    }
  });

  // 9. Reverse Journal Entry / Invoice / Bill Modal submit
  document.getElementById("form-reverse-je").addEventListener("submit", async (e) => {
    e.preventDefault();
    showModalError("err-rev-je", "");
    const docType = document.getElementById("rev-doc-type") ? document.getElementById("rev-doc-type").value : "journal";
    const docId = Number(document.getElementById("rev-je-id").value);
    const revDate = document.getElementById("rev-je-date").value;
    const reason = document.getElementById("rev-je-reason").value.trim();
    if (!docId || !revDate || !reason) {
      showModalError("err-rev-je", "Reversal date and reason are required.");
      return;
    }
    try {
      if (docType === "invoice") {
        await apiPost("/api/invoices/reverse", {
          invoice_id: docId,
          reversal_date: revDate,
          reason,
        });
        document.getElementById("modal-reverse-je").close();
        showToast("Invoice voided and contra-reversing journal entries posted.");
      } else if (docType === "bill") {
        await apiPost("/api/bills/reverse", {
          bill_id: docId,
          reversal_date: revDate,
          reason,
        });
        document.getElementById("modal-reverse-je").close();
        showToast("Bill voided and contra-reversing journal entries posted.");
      } else {
        const res = await apiPost("/api/journal/reverse", {
          journal_entry_id: docId,
          reversal_date: revDate,
          reason,
        });
        document.getElementById("modal-reverse-je").close();
        showToast(`Journal entry reversed successfully (Reversal #${res.reversal_entry_id || res.reversal_journal_entry_id}).`);
      }
      await renderCurrentView();
    } catch (err) {
      showModalError("err-rev-je", err.message);
    }
  });

  // 10. Statutory Tax Rate Modal submit
  document.getElementById("form-statutory-rate").addEventListener("submit", async (e) => {
    e.preventDefault();
    showModalError("err-statutory-rate", "");
    const idVal = document.getElementById("rate-id").value;
    const id = idVal ? Number(idVal) : null;
    const tax_code = document.getElementById("rate-tax-code").value;
    const rate = parseFloat(document.getElementById("rate-val").value);
    const filing_due_day = parseInt(document.getElementById("rate-due-day").value, 10);
    const effective_from = document.getElementById("rate-effective-from").value;
    const effective_to = document.getElementById("rate-effective-to").value || null;
    const capVal = document.getElementById("rate-monthly-cap").value;
    const monthly_cap_zmw = capVal !== "" ? parseFloat(capVal) : null;
    const minVal = document.getElementById("rate-thresh-min").value;
    const annual_threshold_min = minVal !== "" ? parseFloat(minVal) : null;
    const maxVal = document.getElementById("rate-thresh-max").value;
    const annual_threshold_max = maxVal !== "" ? parseFloat(maxVal) : null;
    const is_enacted = document.getElementById("rate-is-enacted").checked ? 1 : 0;

    if (isNaN(rate) || !tax_code || !effective_from || isNaN(filing_due_day)) {
      showModalError("err-statutory-rate", "Please provide a valid rate, tax code, filing due day, and effective from date.");
      return;
    }
    try {
      await apiPost("/api/statutory/rates", {
        id,
        tax_code,
        rate,
        filing_due_day,
        effective_from,
        effective_to,
        monthly_cap_zmw,
        annual_threshold_min,
        annual_threshold_max,
        is_enacted,
      });
      document.getElementById("modal-statutory-rate").close();
      showToast("Statutory tax rate saved successfully.");
      await renderCurrentView();
    } catch (err) {
      showModalError("err-statutory-rate", err.message);
    }
  });

  // 11. PAYE Progressive Band Modal submit
  document.getElementById("form-paye-bracket").addEventListener("submit", async (e) => {
    e.preventDefault();
    showModalError("err-paye-bracket", "");
    const idVal = document.getElementById("bracket-id").value;
    const id = idVal ? Number(idVal) : null;
    const band_order = parseInt(document.getElementById("bracket-order").value, 10);
    const rate = parseFloat(document.getElementById("bracket-rate").value);
    const lower_bound = parseFloat(document.getElementById("bracket-lower").value);
    const upperVal = document.getElementById("bracket-upper").value;
    const upper_bound = upperVal !== "" ? parseFloat(upperVal) : null;
    const effective_from = document.getElementById("bracket-effective-from").value;
    const effective_to = document.getElementById("bracket-effective-to").value || null;
    const is_enacted = document.getElementById("bracket-is-enacted").checked ? 1 : 0;

    if (isNaN(band_order) || isNaN(rate) || isNaN(lower_bound) || !effective_from) {
      showModalError("err-paye-bracket", "Please enter valid band order, tax rate, lower bound, and effective from date.");
      return;
    }
    try {
      await apiPost("/api/statutory/brackets", {
        id,
        band_order,
        rate,
        lower_bound,
        upper_bound,
        effective_from,
        effective_to,
        is_enacted,
      });
      document.getElementById("modal-paye-bracket").close();
      showToast("PAYE progressive tax band saved successfully.");
      await renderCurrentView();
    } catch (err) {
      showModalError("err-paye-bracket", err.message);
    }
  });

  // 12. Client Tax Profile Modal submit
  document.getElementById("form-client-tax-profile").addEventListener("submit", async (e) => {
    e.preventDefault();
    showModalError("err-client-tax-profile", "");
    const industry = document.getElementById("profile-industry").value;
    const entity_type = document.getElementById("profile-entity-type").value;
    const turnoverVal = document.getElementById("profile-turnover").value;
    const annual_turnover = turnoverVal !== "" ? parseFloat(turnoverVal) : 0;
    const vat_registered = document.getElementById("profile-vat-registered") && document.getElementById("profile-vat-registered").checked ? 1 : 0;
    const has_employees = document.getElementById("profile-has-employees") && document.getElementById("profile-has-employees").checked ? 1 : 0;
    const wht_agent = document.getElementById("profile-wht-agent") && document.getElementById("profile-wht-agent").checked ? 1 : 0;
    const eligible_for_tot = document.getElementById("profile-eligible-tot") && document.getElementById("profile-eligible-tot").checked ? 1 : 0;
    const is_appointed_rent_wht_agent = document.getElementById("profile-rent-wht-agent").checked ? 1 : 0;

    try {
      await apiPost("/api/client/tax-profile", {
        industry,
        entity_type,
        annual_turnover,
        vat_registered,
        has_employees,
        wht_agent,
        eligible_for_tot,
        is_appointed_rent_wht_agent,
      });
      document.getElementById("modal-client-tax-profile").close();
      showToast("Client tax classification & registrations saved.");
      await renderCurrentView();
    } catch (err) {
      showModalError("err-client-tax-profile", err.message);
    }
  });

  // 12b. Mark Compliance Obligation Filed Modal submit
  const mfForm = document.getElementById("form-mark-filed");
  if (mfForm) {
    mfForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      showModalError("err-mark-filed", "");
      try {
        await apiPost("/api/compliance/mark-filed", {
          period_month: document.getElementById("mf-period-month").value,
          tax_code: document.getElementById("mf-tax-code").value,
          due_date: document.getElementById("mf-due-date").value,
          status: "filed",
          filed_date: document.getElementById("mf-filed-date").value,
          amount_filed: Number(document.getElementById("mf-amount-filed").value || 0),
          payment_reference: document.getElementById("mf-payment-ref").value.trim(),
          notes: document.getElementById("mf-notes").value.trim(),
          actor_id: (state.firmOverview && state.firmOverview.accountant_name) || "Accountant",
        });
        document.getElementById("modal-mark-filed").close();
        showToast("Compliance obligation marked as Filed (logged to audit trail).");
        await renderCurrentView();
      } catch (err) {
        showModalError("err-mark-filed", err.message);
      }
    });
  }

  // 12c. Receive Invoice Payment (WHT Receivable / Overpayment / FX) Modal submit
  const rpForm = document.getElementById("form-receive-payment");
  if (rpForm) {
    rpForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      showModalError("err-receive-payment", "");
      try {
        const cashVal = document.getElementById("rp-cash").value;
        const fxVal = document.getElementById("rp-fx-rate").value;
        await apiPost("/api/invoices/pay", {
          invoice_id: Number(document.getElementById("rp-invoice-id").value),
          payment_date: document.getElementById("rp-date").value,
          deposit_account_id: Number(document.getElementById("rp-bank-acc").value),
          wht_withheld: Number(document.getElementById("rp-wht").value || 0),
          wht_certificate_no: document.getElementById("rp-wht-cert").value.trim(),
          cash_received: cashVal !== "" ? Number(cashVal) : null,
          payment_fx_rate: fxVal !== "" ? Number(fxVal) : null,
        });
        document.getElementById("modal-receive-payment").close();
        showToast("Invoice payment recorded in General Ledger.");
        await renderCurrentView();
      } catch (err) {
        showModalError("err-receive-payment", err.message);
      }
    });
  }

  // 13. Firm Statutory Rate — Add New Version Modal submit
  document.getElementById("form-firm-rate-version").addEventListener("submit", async (e) => {
    e.preventDefault();
    showModalError("err-firm-rate-version", "");
    const tax_code = document.getElementById("frv-tax-code").value;
    const parameter = document.getElementById("frv-parameter").value.trim();
    const value = parseFloat(document.getElementById("frv-value").value);
    const unit = document.getElementById("frv-unit").value;
    const effective_from = document.getElementById("frv-effective-from").value;
    const effective_to = document.getElementById("frv-effective-to").value || null;
    const status = document.getElementById("frv-status").value;
    const updated_by = document.getElementById("frv-updated-by").value.trim() || "Accountant";
    const source_note = document.getElementById("frv-source-note").value.trim();
    const close_previous = document.getElementById("frv-close-prev").checked;

    if (!tax_code || !parameter || isNaN(value) || !effective_from) {
      showModalError("err-firm-rate-version", "Tax code, parameter, numeric value, and effective from date are required.");
      return;
    }
    try {
      await apiPost("/api/firm/statutory-rates", {
        tax_code,
        parameter,
        value,
        unit,
        effective_from,
        effective_to,
        status,
        source_note,
        updated_by,
        close_previous,
      });
      document.getElementById("modal-firm-rate-version").close();
      showToast(`Added new version for ${tax_code}.${parameter} effective ${effective_from}.`);
      await renderCurrentView();
    } catch (err) {
      showModalError("err-firm-rate-version", err.message);
    }
  });

  // 14. Firm Statutory Rate — Edit Status & Source Note Modal submit
  document.getElementById("form-firm-rate-meta").addEventListener("submit", async (e) => {
    e.preventDefault();
    showModalError("err-firm-rate-meta", "");
    const id = Number(document.getElementById("frm-rate-id").value);
    const status = document.getElementById("frm-status").value;
    const source_note = document.getElementById("frm-source-note").value.trim();
    try {
      await apiPost("/api/firm/statutory-rates/metadata", {
        id,
        status,
        source_note,
        updated_by: (state.firmMeta && state.firmMeta.accountant_name) || "Accountant",
      });
      document.getElementById("modal-firm-rate-meta").close();
      showToast("Updated statutory parameter status and source note.");
      await renderCurrentView();
    } catch (err) {
      showModalError("err-firm-rate-meta", err.message);
    }
  });

  // Wire UI Polish Pass interactions (Cmd+K palette, Bank shortcuts, toolbar menus)
  initPolishPassInteractions();

  // Authenticate before loading any workspace data
  await initAuthGate();

  // Initial load: land on Firm Home (practice-level workspace)
  await enterFirmWorkspace("firm-home");
});
