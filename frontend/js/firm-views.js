// ============================================================================
// 0. FIRM-LEVEL VIEWS (Firm Home, Clients Directory, Practice Reports, Settings)
// ============================================================================

async function fetchFirmOverview() {
  try {
    return await apiGet("/api/firm/overview");
  } catch (err) {
    // Fallback if server was not restarted since Firm Home routes were added
    const cRes = await apiGet("/api/clients");
    const clients = (cRes.clients || []).filter((c) => c.id !== MY_FIRM_ID && !c.is_firm);
    return {
      firm: {
        firm_name: state.firmMeta.firm_name || "Harness Bookkeeping Practice",
        accountant_name: state.firmMeta.accountant_name || "Accountant",
        home_currency: state.firmMeta.home_currency || "ZMW",
        fiscal_year_end: state.firmMeta.fiscal_year_end || "12-31",
      },
      kpis: {
        active_clients_count: clients.length,
        total_clients_count: clients.length,
        total_items_to_review: 0,
        total_overdue_invoices_amount: 0,
        total_overdue_invoices_count: 0,
        my_firm_cash: 0,
      },
      my_firm: {
        id: MY_FIRM_ID,
        name: "Harness Practice (My Firm)",
        currency: "ZMW",
        cash_in_bank: 0,
        month_income: 0,
        month_expenses: 0,
        open_invoices_amount: 0,
        items_to_review: 0,
        has_transactions: false,
      },
      clients: clients.map((c) => ({
        ...c,
        status: c.status || "Active",
        cash_in_bank: 0,
        items_to_review: 0,
        overdue_invoices_amount: 0,
        overdue_invoices_count: 0,
        last_activity_date: null,
        last_statement_date: null,
      })),
      needs_attention: [],
    };
  }
}

function openClientModal() {
  showModalError("err-client", "");
  const form = document.getElementById("form-client");
  if (form) form.reset();
  const startDateEl = document.getElementById("client-start-date");
  if (startDateEl) startDateEl.value = new Date().toISOString().slice(0, 10);
  const coaCheck = document.getElementById("client-seed-coa");
  if (coaCheck) coaCheck.checked = true;
  document.getElementById("modal-client").showModal();
}

async function renderFirmHome(container) {
  const [ov, deadlinesData] = await Promise.all([
    fetchFirmOverview(),
    apiGet("/api/firm/deadlines?days=14").catch(() => ({ grouped_by_date: [], items: [], overdue_count: 0, due_soon_count: 0, upcoming_count: 0, filed_count: 0 })),
  ]);
  state.firmOverview = ov;
  const firmInfo = ov.firm || ov;
  state.firmMeta = {
    firm_name: firmInfo.firm_name || "Harness Bookkeeping Practice",
    accountant_name: firmInfo.accountant_name || "Accountant",
    home_currency: firmInfo.home_currency || "ZMW",
    fiscal_year_end: firmInfo.fiscal_year_end || "12-31",
  };
  if (ov.my_firm) {
    state.myFirm = { ...state.myFirm, ...ov.my_firm };
  }
  updateWorkspaceChrome();

  // Dynamic greeting in header
  const hr = new Date().getHours();
  const greetWord = hr < 12 ? "Good morning" : hr < 18 ? "Good afternoon" : "Good evening";
  const accName = (state.firmMeta.accountant_name || "").trim();
  const titleEl = document.getElementById("view-title");
  const subEl = document.getElementById("view-subtitle");
  if (titleEl) {
    titleEl.textContent = accName ? `${greetWord}, ${accName}` : "Firm Home";
  }
  if (subEl) {
    subEl.textContent = "All clients and your practice at a glance";
  }

  const kpis = ov.kpis || {};
  const activeClientsCount = kpis.active_clients_count ?? kpis.active_clients ?? 0;
  const totalClientsCount = kpis.total_clients_count ?? kpis.total_clients ?? 0;
  const itemsToReviewTotal = kpis.total_items_to_review ?? kpis.items_awaiting_review ?? 0;
  const overdueTotalAmt = kpis.total_overdue_invoices_amount ?? kpis.overdue_invoices_total ?? 0;
  const overdueTotalCnt = kpis.total_overdue_invoices_count ?? kpis.overdue_invoices_count ?? 0;
  const myFirm = ov.my_firm || {};
  const homeCurr = state.firmMeta.home_currency || "ZMW";
  const attention = ov.needs_attention || [];
  const allClients = ov.clients || [];
  let clients = allClients.slice();

  // Compute per-currency overdue breakdown across clients so each client's currency is respected
  const overdueByCurrency = {};
  for (const c of allClients) {
    const cCurr = c.currency || homeCurr;
    const cOverdue = Number(c.overdue_invoices_amount ?? c.overdue_ar ?? 0);
    if (cOverdue > 0) {
      overdueByCurrency[cCurr] = (overdueByCurrency[cCurr] || 0) + cOverdue;
    }
  }
  const overdueCurrEntries = Object.entries(overdueByCurrency);
  const overdueKpiDisplay =
    overdueCurrEntries.length > 0
      ? overdueCurrEntries.map(([curr, amt]) => fmtMoney(amt, curr)).join(" · ")
      : fmtMoney(overdueTotalAmt, allClients.length === 1 ? allClients[0].currency || homeCurr : homeCurr);

  // Filter & sort clients table
  if (state.firmClientStatusFilter && state.firmClientStatusFilter !== "all") {
    clients = clients.filter((c) => (c.status || "Active") === state.firmClientStatusFilter);
  }
  if (state.firmClientSearch) {
    const q = state.firmClientSearch.toLowerCase();
    clients = clients.filter(
      (c) =>
        (c.name || "").toLowerCase().includes(q) ||
        (c.industry || "").toLowerCase().includes(q) ||
        (c.contact_name || "").toLowerCase().includes(q)
    );
  }

  const sortCol = state.firmClientSortBy || "name";
  const sortDir = state.firmClientSortDir === "desc" ? -1 : 1;
  clients.sort((a, b) => {
    if (sortCol === "cash_in_bank" || sortCol === "items_to_review" || sortCol === "overdue_invoices_amount") {
      return ((Number(a[sortCol]) || 0) - (Number(b[sortCol]) || 0)) * sortDir;
    }
    if (sortCol === "last_activity_date") {
      return String(a.last_activity_date || "").localeCompare(String(b.last_activity_date || "")) * sortDir;
    }
    return String(a[sortCol] || "").localeCompare(String(b[sortCol] || "")) * sortDir;
  });

  const totalPracticeClients = allClients.length;

  const deadlineGroups = deadlinesData.grouped_by_date || [];
  const deadlineItems = deadlinesData.items || [];
  const renderDeadlineChip = (it) => {
    if (it.urgency === "filed") return `<span class="chip chip-green">Filed</span>`;
    if (it.urgency === "overdue") return `<span class="chip chip-orange">Overdue (${Math.abs(it.days_until_due)}d)</span>`;
    if (it.urgency === "due_soon") return `<span class="chip chip-orange">${it.days_until_due === 0 ? "Due Today" : `Due in ${it.days_until_due}d`}</span>`;
    return `<span class="chip chip-blue">Upcoming (${it.days_until_due}d)</span>`;
  };
  const deadlinesCardHtml = `
    <div id="firm-deadlines-card" class="card" style="margin-bottom:0;">
      <div class="card-header">
        <div>
          <div class="card-title">Upcoming Statutory Deadlines (Next 14 Days &amp; Overdue)</div>
          <div class="card-subtitle">ZRA, NAPSA &amp; NHIMA obligations across all clients — amounts estimated live from each client's ledger</div>
        </div>
        <div style="display:flex; gap:6px; flex-wrap:wrap;">
          ${deadlinesData.overdue_count > 0 ? `<span class="chip chip-orange">${deadlinesData.overdue_count} Overdue</span>` : ""}
          ${deadlinesData.due_soon_count > 0 ? `<span class="chip chip-orange">${deadlinesData.due_soon_count} Due &le; 3d</span>` : ""}
          <span class="chip chip-blue">${deadlinesData.upcoming_count || 0} Upcoming</span>
          <span class="chip chip-green">${deadlinesData.filed_count || 0} Filed</span>
        </div>
      </div>
      ${
        deadlineGroups.length === 0
          ? `<div class="card-body" style="color:var(--text-muted); font-size:13px;">No statutory obligations due in the next 14 days.</div>`
          : `
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Due Date</th>
                <th>Client</th>
                <th>Obligation (Period)</th>
                <th>Status</th>
                <th class="num">Ledger Estimate</th>
                <th class="num">Action</th>
              </tr>
            </thead>
            <tbody>
              ${deadlineGroups
                .map((grp) =>
                  grp.items
                    .map(
                      (it, idx) => `
                  <tr>
                    <td class="nowrap">${idx === 0 ? `<strong>${esc(grp.due_date)}</strong>` : `<span style="color:var(--text-muted); font-size:12px;">↳ ${esc(grp.due_date)}</span>`}</td>
                    <td><strong>${esc(it.client_name)}</strong></td>
                    <td>
                      <span class="badge badge-blue">${esc(it.tax_code)}</span>
                      <span style="margin-left:6px;">${esc(it.label)}</span>
                      <span style="font-size:11px; color:var(--text-muted); margin-left:4px;">(${esc(it.period_month)})</span>
                    </td>
                    <td>
                      <button type="button" style="background:none; border:none; padding:0; cursor:pointer;" onclick="openComplianceCalendarForClient('${esc(it.client_id)}', '${esc(it.due_date)}')">
                        ${renderDeadlineChip(it)}
                      </button>
                    </td>
                    <td class="num font-semibold">${fmtMoney(it.amount_estimate || 0, it.currency || homeCurr)}</td>
                    <td class="num">
                      <button type="button" class="btn btn-sm btn-secondary" onclick="openComplianceWorksheet('${esc(it.client_id)}', '${esc(it.worksheet_tab || "tax")}')">Open worksheet</button>
                    </td>
                  </tr>
                `
                    )
                    .join("")
                )
                .join("")}
            </tbody>
          </table>
        </div>
      `
      }
    </div>
  `;

  const deadlineCount14d = (deadlinesData.items || []).filter((it) => it.status !== "filed").length;
  const todayStripHtml = `
    <div class="today-strip">
      <span class="today-strip-label">Today</span>
      <div class="today-strip-stats">
        <button type="button" class="today-stat-link" onclick="const el=document.getElementById('firm-client-sort'); if(el){el.value='items_to_review:desc'; el.dispatchEvent(new Event('change'));} document.getElementById('firm-clients-card')?.scrollIntoView({behavior:'smooth'});">
          <span class="chip ${Number(itemsToReviewTotal) > 0 ? "chip-orange" : "chip-green"}">${Number(itemsToReviewTotal)}</span>
          <span>Items to review</span>
        </button>
        <button type="button" class="today-stat-link" onclick="const el=document.getElementById('firm-client-sort'); if(el){el.value='overdue_invoices_amount:desc'; el.dispatchEvent(new Event('change'));} document.getElementById('firm-clients-card')?.scrollIntoView({behavior:'smooth'});">
          <span class="chip ${Number(overdueTotalCnt) > 0 ? "chip-orange" : "chip-green"}">${Number(overdueTotalCnt)}</span>
          <span>Overdue invoices</span>
        </button>
        <button type="button" class="today-stat-link" onclick="document.getElementById('firm-deadlines-card')?.scrollIntoView({behavior:'smooth'});">
          <span class="chip ${deadlineCount14d > 0 ? "chip-orange" : "chip-green"}">${deadlineCount14d}</span>
          <span>Deadlines (next 14 days)</span>
        </button>
      </div>
    </div>
  `;

  container.innerHTML = `
    <!-- 0. Compact Today Strip -->
    ${todayStripHtml}

    <!-- 1. Row of 4 Practice KPI cards -->
    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">Active clients</div>
        <div class="kpi-value">${Number(activeClientsCount)}</div>
        <div>
          <span class="chip chip-green">${Number(totalClientsCount)} total in practice</span>
        </div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">Items awaiting review</div>
        <div class="kpi-value">${Number(itemsToReviewTotal)}</div>
        <div>
          ${
            Number(itemsToReviewTotal) > 0
              ? `<span class="chip chip-orange">${Number(itemsToReviewTotal)} bank items across clients</span>`
              : `<span class="chip chip-green">All client feeds reviewed</span>`
          }
        </div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">Overdue invoices across clients</div>
        <div class="kpi-value">${overdueKpiDisplay}</div>
        <div>
          ${
            Number(overdueTotalAmt) > 0
              ? `<span class="chip chip-orange">${Number(overdueTotalCnt)} overdue invoices</span>`
              : `<span class="chip chip-green">No overdue client receivables</span>`
          }
        </div>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">My firm's cash in bank</div>
        <div class="kpi-value">${fmtMoney(kpis.my_firm_cash || 0, myFirm.currency || homeCurr)}</div>
        <div>
          <span class="chip chip-blue">Your firm · ${esc(myFirm.name || "My Firm's Books")}</span>
        </div>
      </div>
    </div>

    <!-- 1b. Statutory Compliance Deadlines Card (Next 14 Days) -->
    ${deadlinesCardHtml}

    <!-- 2. Two-column row: Needs attention (left) + My firm card (right) -->
    <div class="dashboard-split">
      <!-- Left: Needs attention card -->
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Needs attention</div>
            <div class="card-subtitle">Prioritized action items across all client books</div>
          </div>
          <span class="chip ${attention.length > 0 ? "chip-orange" : "chip-green"}">
            ${attention.length > 0 ? `${attention.length} action items` : "All clear"}
          </span>
        </div>
        <div class="card-body">
          ${
            attention.length === 0
              ? `
            <div class="empty-state" style="padding: 28px 16px;">
              <div class="empty-state-title">Every client is up to date</div>
              <div class="empty-state-desc">No uncategorized bank items, overdue statements, or unbalanced journals across your practice.</div>
            </div>
          `
              : `
            <div class="attention-list">
              ${attention
                .slice(0, 6)
                .map((item) => {
                  const descText = item.description || `${item.client_name} – ${item.message || ""}`;
                  return `
                <div class="attention-row">
                  <div class="attention-text" title="${esc(descText)}">
                    ${esc(descText)}
                  </div>
                  <button type="button" class="btn btn-secondary btn-sm btn-attention-open"
                    data-client-id="${esc(item.client_id)}"
                    data-target-view="${esc(item.target_view || "dashboard")}">
                    ${esc(item.cta_label || "Open")}
                  </button>
                </div>
              `;
                })
                .join("")}
            </div>
          `
          }
        </div>
      </div>

      <!-- Right: My Firm card -->
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">My firm</div>
            <div class="card-subtitle">${esc(myFirm.name || "Harness Practice (My Firm)")}</div>
          </div>
          <span class="chip chip-blue">Your firm</span>
        </div>
        <div class="card-body">
          ${
            !myFirm || !myFirm.id
              ? `
            <div class="empty-state-compact">
              <div class="empty-state-title">Set up your firm's books</div>
              <div class="empty-state-desc">Track your practice's own bank accounts, client fee invoices, and operating expenses.</div>
              <button type="button" class="btn btn-primary btn-sm" id="btn-setup-my-firm">Set up your firm's books</button>
            </div>
          `
              : `
            <div>
              <div class="my-firm-stat-row">
                <span class="my-firm-stat-label">Cash in bank</span>
                <span class="my-firm-stat-val">${fmtMoney(myFirm.cash_in_bank || 0, myFirm.currency)}</span>
              </div>
              <div class="my-firm-stat-row">
                <span class="my-firm-stat-label">Income this month</span>
                <span class="my-firm-stat-val amount-positive">${fmtSignedMoney(myFirm.month_income ?? myFirm.income_this_month ?? 0, true, myFirm.currency)}</span>
              </div>
              <div class="my-firm-stat-row">
                <span class="my-firm-stat-label">Expenses this month</span>
                <span class="my-firm-stat-val">${fmtSignedMoney(myFirm.month_expenses ?? myFirm.expenses_this_month ?? 0, false, myFirm.currency)}</span>
              </div>
              <div class="my-firm-stat-row">
                <span class="my-firm-stat-label">Open invoices owed to me</span>
                <span class="my-firm-stat-val">${fmtMoney(myFirm.open_invoices_amount ?? myFirm.open_ar ?? 0, myFirm.currency)}</span>
              </div>
              <div style="margin-top: 16px; display: flex; justify-content: space-between; align-items: center;">
                ${
                  Number(myFirm.items_to_review || 0) > 0
                    ? `<span class="chip chip-orange">${myFirm.items_to_review} to review</span>`
                    : `<span class="chip chip-green">Books up to date</span>`
                }
                <button type="button" class="link-btn" id="btn-card-open-my-firm">Open my firm's books →</button>
              </div>
            </div>
          `
          }
        </div>
      </div>
    </div>

    <!-- 3. Main Clients Table Card -->
    <div id="firm-clients-card" class="card">
      <div class="card-header">
        <div>
          <div class="card-title">Clients</div>
          <div class="card-subtitle">Click any client row or Open to enter that client's accounting workspace</div>
        </div>
        <button type="button" class="btn btn-primary btn-sm" id="btn-table-add-client">+ Add client</button>
      </div>

      ${
        totalPracticeClients === 0
          ? `
        <div class="card-body">
          <div class="empty-state">
            <div class="empty-state-title">Add your first client</div>
            <div class="empty-state-desc">Create a dedicated client company database with a Zambian &amp; international Chart of Accounts to begin bookkeeping.</div>
            <button type="button" class="btn btn-primary" id="btn-empty-first-client">+ Add your first client</button>
          </div>
        </div>
      `
          : `
        <div class="table-filter-bar">
          <input type="search" class="form-input table-filter-search" id="firm-client-search" placeholder="Search clients..." value="${esc(state.firmClientSearch)}" />
          <select class="form-select table-filter-status" id="firm-client-status-filter" aria-label="Filter clients by status">
            <option value="" ${state.firmClientStatusFilter === "" ? "selected" : ""}>All statuses (${totalPracticeClients})</option>
            <option value="Active" ${state.firmClientStatusFilter === "Active" ? "selected" : ""}>Active</option>
            <option value="Onboarding" ${state.firmClientStatusFilter === "Onboarding" ? "selected" : ""}>Onboarding</option>
            <option value="Paused" ${state.firmClientStatusFilter === "Paused" ? "selected" : ""}>Paused</option>
            <option value="Archived" ${state.firmClientStatusFilter === "Archived" ? "selected" : ""}>Archived</option>
          </select>
          <div class="table-filter-sort">
            <label for="firm-client-sort">Sort by</label>
            <select class="form-select" id="firm-client-sort" style="width: 195px;">
              <option value="name:asc" ${sortCol === "name" && sortDir === 1 ? "selected" : ""}>Client name (A–Z)</option>
              <option value="items_to_review:desc" ${sortCol === "items_to_review" && sortDir === -1 ? "selected" : ""}>Items to review (High–Low)</option>
              <option value="cash_in_bank:desc" ${sortCol === "cash_in_bank" && sortDir === -1 ? "selected" : ""}>Cash in bank (High–Low)</option>
              <option value="overdue_invoices_amount:desc" ${sortCol === "overdue_invoices_amount" && sortDir === -1 ? "selected" : ""}>Overdue AR (High–Low)</option>
              <option value="last_activity_date:desc" ${sortCol === "last_activity_date" && sortDir === -1 ? "selected" : ""}>Last statement (Newest)</option>
            </select>
          </div>
        </div>

        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Client</th>
                <th>Status</th>
                <th class="num">Cash in bank</th>
                <th class="num">To review</th>
                <th class="num">Overdue</th>
                <th>Last statement</th>
                <th>Month-end close</th>
                <th class="num">Actions</th>
              </tr>
            </thead>
            <tbody>
              ${
                clients.length === 0
                  ? `<tr><td colspan="8" style="text-align: center; padding: 28px; color: var(--text-muted);">No clients match your search or status filter.</td></tr>`
                  : clients
                      .map((c) => {
                        const reviewCount = Number(c.items_to_review || 0);
                        const overdueAr = Number(c.overdue_invoices_amount ?? c.overdue_ar ?? 0);
                        const lastDate = c.last_statement_date || c.last_activity_date;
                        const chk = c.checklist_status || c.closing_checklist || {};
                        const steps = [
                          { key: "statement_uploaded", short: "1·Stmt", title: "1. Bank Statement Uploaded" },
                          { key: "feed_categorized", short: "2·Feed", title: "2. Bank Feed Categorized" },
                          { key: "bank_reconciled", short: "3·Rec", title: "3. Bank Reconciled" },
                          { key: "reports_reviewed", short: "4·Rev", title: "4. Financial Reports Reviewed" },
                          { key: "pack_sent", short: "5·Pack", title: "5. Management Pack Sent" },
                        ];
                        const doneCount = steps.filter((s) => Boolean(chk[s.key])).length;
                        return `
                        <tr class="clickable-row firm-client-row" data-client-id="${esc(c.id)}">
                          <td>
                            <div style="font-size:14px;font-weight:600;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:240px;">${esc(c.name)}</div>
                            <div style="font-size:12px;color:var(--text-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:240px;">${esc(c.industry || "General Business")} · ${esc(c.currency || "ZMW")} · FYE ${esc(fmtFye(c.fiscal_year_end))}</div>
                          </td>
                          <td>${getClientStatusChip(c.status)}</td>
                          <td class="num font-semibold">${fmtMoney(c.cash_in_bank || 0, c.currency)}</td>
                          <td class="num">
                            ${
                              reviewCount > 0
                                ? `<span class="chip chip-orange">${reviewCount}</span>`
                                : `<span class="text-muted" style="font-size:13px;">0</span>`
                            }
                          </td>
                          <td class="num">
                            ${
                              overdueAr > 0
                                ? `<span class="chip chip-orange">${fmtMoney(overdueAr, c.currency)}</span>`
                                : `<span class="text-muted" style="font-size:13px;">${fmtMoney(0, c.currency)}</span>`
                            }
                          </td>
                          <td>
                            <span class="text-muted" style="font-size:13px;white-space:nowrap;">${lastDate ? esc(fmtDate(lastDate)) : "—"}</span>
                          </td>
                          <td>
                            <div class="close-progress-wrap" data-client-id="${esc(c.id)}">
                              <button type="button" class="close-progress-btn" aria-haspopup="dialog" aria-expanded="false" onclick="event.stopPropagation(); toggleClosePopover(this)" title="Month-end close: ${doneCount}/5 steps">
                                <div class="close-progress-bar">
                                  <div class="close-segment ${chk.statement_uploaded ? "done" : ""}"></div>
                                  <div class="close-segment ${chk.feed_categorized ? "done" : ""}"></div>
                                  <div class="close-segment ${chk.bank_reconciled ? "done" : ""}"></div>
                                  <div class="close-segment ${chk.reports_reviewed ? "done" : ""}"></div>
                                  <div class="close-segment ${chk.pack_sent ? "done" : ""}"></div>
                                </div>
                                <span class="close-progress-text">${doneCount}/5</span>
                              </button>
                              <div class="close-popover hidden" onclick="event.stopPropagation()">
                                <div class="close-popover-header">
                                  <span>Month-End Close</span>
                                  <span class="chip ${doneCount === 5 ? "chip-green" : "chip-orange"}">${doneCount}/5</span>
                                </div>
                                <div class="close-popover-list">
                                  ${steps
                                    .map((st) => {
                                      const isDone = Boolean(chk[st.key]);
                                      return `
                                      <button type="button" class="close-popover-item ${isDone ? "is-done" : ""}" onclick="toggleClientChecklistStep('${esc(c.id)}', '${st.key}', ${!isDone})">
                                        <span class="close-step-tick">${isDone ? "✓" : "○"}</span>
                                        <span>${esc(st.title)}</span>
                                      </button>
                                    `;
                                    })
                                    .join("")}
                                </div>
                              </div>
                            </div>
                          </td>
                          <td class="num">
                            <div class="row-actions">
                              <button type="button" class="btn btn-secondary btn-sm btn-open-client" data-client-id="${esc(c.id)}">Open</button>
                              <div class="dropdown-wrap" style="position:relative;display:inline-block;">
                                <button type="button" class="btn btn-secondary btn-sm btn-icon-more" title="More options" onclick="event.stopPropagation(); toggleRowMenu(this)">⋯</button>
                                <div class="dropdown-menu row-action-menu hidden" onclick="event.stopPropagation()">
                                  <button type="button" class="qb-menu-item" onclick="enterClientWorkspace('${esc(c.id)}', 'management-pack')">Management Pack</button>
                                  <button type="button" class="qb-menu-item" onclick="enterClientWorkspace('${esc(c.id)}', 'banking')">Bank Transactions</button>
                                  <button type="button" class="qb-menu-item" onclick="enterClientWorkspace('${esc(c.id)}', 'reconcile')">Reconcile &amp; Lock</button>
                                </div>
                              </div>
                            </div>
                          </td>
                        </tr>
                      `;
                      })
                      .join("")
              }
            </tbody>
          </table>
        </div>
      `
      }
    </div>
  `;

  // Wire Needs Attention Open buttons
  syncSelectTitles(container);
  container.querySelectorAll(".btn-attention-open").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      enterClientWorkspace(btn.dataset.clientId, btn.dataset.targetView || "dashboard");
    });
  });

  // Wire My Firm links
  const setupFirmBtn = document.getElementById("btn-setup-my-firm");
  if (setupFirmBtn) {
    setupFirmBtn.addEventListener("click", () => enterMyFirmWorkspace("dashboard"));
  }
  const openFirmBtn = document.getElementById("btn-card-open-my-firm");
  if (openFirmBtn) {
    openFirmBtn.addEventListener("click", () => enterMyFirmWorkspace("dashboard"));
  }

  // Wire Add Client buttons
  const addBtn1 = document.getElementById("btn-table-add-client");
  if (addBtn1) addBtn1.addEventListener("click", () => openClientModal());
  const addBtn2 = document.getElementById("btn-empty-first-client");
  if (addBtn2) addBtn2.addEventListener("click", () => openClientModal());

  // Wire Search, Filter, Sort controls
  const searchEl = document.getElementById("firm-client-search");
  if (searchEl) {
    searchEl.addEventListener("input", (e) => {
      state.firmClientSearch = e.target.value;
      renderFirmHome(container);
    });
  }
  const statusEl = document.getElementById("firm-client-status-filter");
  if (statusEl) {
    statusEl.addEventListener("change", (e) => {
      state.firmClientStatusFilter = e.target.value;
      renderFirmHome(container);
    });
  }
  const sortEl = document.getElementById("firm-client-sort");
  if (sortEl) {
    sortEl.addEventListener("change", (e) => {
      const [col, dir] = e.target.value.split(":");
      state.firmClientSortBy = col;
      state.firmClientSortDir = dir || "asc";
      renderFirmHome(container);
    });
  }

  // Wire Client Row and Open button clicks
  container.querySelectorAll(".firm-client-row").forEach((row) => {
    row.addEventListener("click", (e) => {
      if (e.target.closest("button") || e.target.closest("select")) return;
      enterClientWorkspace(row.dataset.clientId, "dashboard");
    });
  });
  container.querySelectorAll(".btn-open-client").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      enterClientWorkspace(btn.dataset.clientId, "dashboard");
    });
  });
}

async function toggleClientChecklistStep(clientId, stepKey, checked) {
  try {
    await apiPost("/api/clients/closing-checklist", {
      client_id: clientId,
      step_key: stepKey,
      checked: Boolean(checked),
    });
    showToast(`Updated monthly close step (${stepKey.replace(/_/g, " ")}).`);
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function renderFirmClients(container) {
  const ov = await fetchFirmOverview();
  state.firmOverview = ov;
  const allClients = ov.clients || [];
  let clients = allClients.slice();

  // Search & filter
  if (state.firmClientStatusFilter && state.firmClientStatusFilter !== "all") {
    clients = clients.filter((c) => (c.status || "Active") === state.firmClientStatusFilter);
  }
  if (state.firmClientSearch) {
    const q = state.firmClientSearch.toLowerCase();
    clients = clients.filter(
      (c) =>
        (c.name || "").toLowerCase().includes(q) ||
        (c.industry || "").toLowerCase().includes(q) ||
        (c.contact_name || "").toLowerCase().includes(q)
    );
  }

  container.innerHTML = `
    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">Practice Client Directory (${allClients.length})</div>
          <div class="card-subtitle">Manage client onboarding status, financial year ends, and workspace access</div>
        </div>
        <button type="button" class="btn btn-primary btn-sm" id="btn-dir-add-client">+ Add client</button>
      </div>

      ${
        allClients.length === 0
          ? `
        <div class="card-body">
          <div class="empty-state">
            <div class="empty-state-title">Add your first client</div>
            <div class="empty-state-desc">No client companies are registered yet.</div>
            <button type="button" class="btn btn-primary" id="btn-dir-add-first-client">+ Add client</button>
          </div>
        </div>
      `
          : `
        <div class="table-filter-bar">
          <input type="search" class="form-input table-filter-search" id="dir-client-search" placeholder="Search clients..." value="${esc(state.firmClientSearch || "")}" />
          <select class="form-select table-filter-status" id="dir-client-status-filter" aria-label="Filter clients by status">
            <option value="" ${state.firmClientStatusFilter === "" ? "selected" : ""}>All statuses (${allClients.length})</option>
            <option value="Active" ${state.firmClientStatusFilter === "Active" ? "selected" : ""}>Active</option>
            <option value="Onboarding" ${state.firmClientStatusFilter === "Onboarding" ? "selected" : ""}>Onboarding</option>
            <option value="Paused" ${state.firmClientStatusFilter === "Paused" ? "selected" : ""}>Paused</option>
            <option value="Archived" ${state.firmClientStatusFilter === "Archived" ? "selected" : ""}>Archived</option>
          </select>
        </div>

        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Client</th>
                <th>Status</th>
                <th class="num">Cash in bank</th>
                <th class="num">To review</th>
                <th class="num">Overdue</th>
                <th>Last statement</th>
                <th>Month-end close</th>
                <th class="num">Actions</th>
              </tr>
            </thead>
            <tbody>
              ${
                clients.length === 0
                  ? `<tr><td colspan="8" style="text-align: center; padding: 28px; color: var(--text-muted);">No clients match your filter.</td></tr>`
                  : clients
                      .map((c) => {
                        const reviewCount = Number(c.items_to_review || 0);
                        const overdueAr = Number(c.overdue_invoices_amount ?? c.overdue_ar ?? 0);
                        const lastDate = c.last_statement_date || c.last_activity_date;
                        const chk = c.checklist_status || c.closing_checklist || {};
                        const steps = [
                          { key: "statement_uploaded", short: "1·Stmt", title: "1. Bank Statement Uploaded" },
                          { key: "feed_categorized", short: "2·Feed", title: "2. Bank Feed Categorized" },
                          { key: "bank_reconciled", short: "3·Rec", title: "3. Bank Reconciled" },
                          { key: "reports_reviewed", short: "4·Rev", title: "4. Financial Reports Reviewed" },
                          { key: "pack_sent", short: "5·Pack", title: "5. Management Pack Sent" },
                        ];
                        const doneCount = steps.filter((s) => Boolean(chk[s.key])).length;
                        return `
                        <tr class="clickable-row dir-client-row" data-client-id="${esc(c.id)}">
                          <td>
                            <div style="font-size:14px;font-weight:600;color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:240px;">${esc(c.name)}</div>
                            <div style="font-size:12px;color:var(--text-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:240px;">${esc(c.industry || "General Business")} · ${esc(c.currency || "ZMW")} · FYE ${esc(fmtFye(c.fiscal_year_end))}</div>
                          </td>
                          <td>${getClientStatusChip(c.status)}</td>
                          <td class="num font-semibold">${fmtMoney(c.cash_in_bank || 0, c.currency)}</td>
                          <td class="num">
                            ${
                              reviewCount > 0
                                ? `<span class="chip chip-orange">${reviewCount}</span>`
                                : `<span class="text-muted" style="font-size:13px;">0</span>`
                            }
                          </td>
                          <td class="num">
                            ${
                              overdueAr > 0
                                ? `<span class="chip chip-orange">${fmtMoney(overdueAr, c.currency)}</span>`
                                : `<span class="text-muted" style="font-size:13px;">${fmtMoney(0, c.currency)}</span>`
                            }
                          </td>
                          <td>
                            <span class="text-muted" style="font-size:13px;white-space:nowrap;">${lastDate ? esc(fmtDate(lastDate)) : "—"}</span>
                          </td>
                          <td>
                            <div class="close-progress-wrap" data-client-id="${esc(c.id)}">
                              <button type="button" class="close-progress-btn" aria-haspopup="dialog" aria-expanded="false" onclick="event.stopPropagation(); toggleClosePopover(this)" title="Month-end close: ${doneCount}/5 steps">
                                <div class="close-progress-bar">
                                  <div class="close-segment ${chk.statement_uploaded ? "done" : ""}"></div>
                                  <div class="close-segment ${chk.feed_categorized ? "done" : ""}"></div>
                                  <div class="close-segment ${chk.bank_reconciled ? "done" : ""}"></div>
                                  <div class="close-segment ${chk.reports_reviewed ? "done" : ""}"></div>
                                  <div class="close-segment ${chk.pack_sent ? "done" : ""}"></div>
                                </div>
                                <span class="close-progress-text">${doneCount}/5</span>
                              </button>
                              <div class="close-popover hidden" onclick="event.stopPropagation()">
                                <div class="close-popover-header">
                                  <span>Month-End Close</span>
                                  <span class="chip ${doneCount === 5 ? "chip-green" : "chip-orange"}">${doneCount}/5</span>
                                </div>
                                <div class="close-popover-list">
                                  ${steps
                                    .map((st) => {
                                      const isDone = Boolean(chk[st.key]);
                                      return `
                                      <button type="button" class="close-popover-item ${isDone ? "is-done" : ""}" onclick="toggleClientChecklistStep('${esc(c.id)}', '${st.key}', ${!isDone})">
                                        <span class="close-step-tick">${isDone ? "✓" : "○"}</span>
                                        <span>${esc(st.title)}</span>
                                      </button>
                                    `;
                                    })
                                    .join("")}
                                </div>
                              </div>
                            </div>
                          </td>
                          <td class="num">
                            <div class="row-actions">
                              <button type="button" class="btn btn-secondary btn-sm btn-dir-open" data-client-id="${esc(c.id)}">Open</button>
                              <div class="dropdown-wrap" style="position:relative;display:inline-block;">
                                <button type="button" class="btn btn-secondary btn-sm btn-icon-more" title="More options" onclick="event.stopPropagation(); toggleRowMenu(this)">⋯</button>
                                <div class="dropdown-menu row-action-menu hidden" onclick="event.stopPropagation()">
                                  <button type="button" class="qb-menu-item" onclick="enterClientWorkspace('${esc(c.id)}', 'management-pack')">Management Pack</button>
                                  <button type="button" class="qb-menu-item" onclick="enterClientWorkspace('${esc(c.id)}', 'banking')">Bank Transactions</button>
                                  <button type="button" class="qb-menu-item" onclick="enterClientWorkspace('${esc(c.id)}', 'reconcile')">Reconcile &amp; Lock</button>
                                </div>
                              </div>
                            </div>
                          </td>
                        </tr>
                      `;
                      })
                      .join("")
              }
            </tbody>
          </table>
        </div>
      `
      }
    </div>
  `;

  const addBtn = document.getElementById("btn-dir-add-client");
  if (addBtn) addBtn.addEventListener("click", () => openClientModal());
  const addBtnFirst = document.getElementById("btn-dir-add-first-client");
  if (addBtnFirst) addBtnFirst.addEventListener("click", () => openClientModal());

  const searchInput = document.getElementById("dir-client-search");
  if (searchInput) {
    searchInput.addEventListener("input", (e) => {
      state.firmClientSearch = e.target.value;
      renderFirmClients(container);
    });
  }
  const statusFilter = document.getElementById("dir-client-status-filter");
  if (statusFilter) {
    statusFilter.addEventListener("change", (e) => {
      state.firmClientStatusFilter = e.target.value;
      renderFirmClients(container);
    });
  }

  container.querySelectorAll(".dir-client-row").forEach((row) => {
    row.addEventListener("click", (e) => {
      if (e.target.closest("button") || e.target.closest(".close-popover") || e.target.closest(".row-action-menu")) return;
      enterClientWorkspace(row.dataset.clientId, "dashboard");
    });
  });
  container.querySelectorAll(".btn-dir-open").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      enterClientWorkspace(btn.dataset.clientId, "dashboard");
    });
  });
}

async function renderPracticeReports(container) {
  let rep;
  try {
    rep = await apiGet(`/api/firm/practice-reports?start_date=${state.reportStartDate}&end_date=${state.reportEndDate}`);
  } catch (err) {
    rep = {
      start_date: state.reportStartDate,
      end_date: state.reportEndDate,
      home_currency: state.firmMeta.home_currency || "ZMW",
      clients: [],
      totals: { revenue: 0, expenses: 0, net_income: 0, cash_in_bank: 0, items_to_review: 0 },
      fees_billed: { by_client: [], total_billed: 0, total_collected: 0, total_outstanding: 0 },
    };
  }

  const rows = rep.clients || rep.client_rows || [];
  const totals = rep.totals || {};
  const feesBlock = rep.fees_billed || {};
  const fees = feesBlock.by_client || rep.fees_by_client || [];
  const totalFeesBilled = feesBlock.total_billed ?? rep.total_fees_billed ?? 0;
  const homeCurr = rep.home_currency || state.firmMeta.home_currency || "ZMW";

  container.innerHTML = `
    <div class="filter-bar-card">
      <div class="filter-group">
        <div class="filter-field">
          <label for="pr-start">From</label>
          <input type="date" id="pr-start" class="form-input" value="${esc(state.reportStartDate)}" />
        </div>
        <div class="filter-field">
          <label for="pr-end">To</label>
          <input type="date" id="pr-end" class="form-input" value="${esc(state.reportEndDate)}" />
        </div>
        <button type="button" class="btn btn-secondary btn-sm" id="btn-pr-apply">Run Period</button>
      </div>
      <div class="quick-date-pills">
        <button type="button" class="quick-pill" data-pr-preset="ytd">Year to date</button>
        <button type="button" class="quick-pill" data-pr-preset="this-month">This month</button>
        <button type="button" class="quick-pill" data-pr-preset="last-month">Last month</button>
      </div>
    </div>

    <!-- Section 1: Cross-client Financial Summary -->
    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">Cross-Client Profit &amp; Loss Summary</div>
          <div class="card-subtitle">Revenue, operating expenses, and net income per client for ${esc(state.reportStartDate)} to ${esc(state.reportEndDate)}</div>
        </div>
        <span class="chip chip-blue">${rows.length} clients</span>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Client name</th>
              <th>Status</th>
              <th class="num">Revenue</th>
              <th class="num">Expenses</th>
              <th class="num">Net Income</th>
              <th class="num">Cash in bank</th>
              <th class="num">Open action</th>
            </tr>
          </thead>
          <tbody>
            ${
              rows.length === 0
                ? `<tr><td colspan="7" style="text-align:center; padding:24px; color:var(--text-muted);">No client activity found for this period.</td></tr>`
                : rows
                    .map((r) => {
                      const cid = r.id || r.client_id;
                      const cname = r.name || r.client_name;
                      return `
                  <tr class="clickable-row pr-client-row" data-client-id="${esc(cid)}">
                    <td class="font-semibold">${esc(cname)}</td>
                    <td>${getClientStatusChip(r.status)}</td>
                    <td class="num">${fmtMoney(r.revenue || 0, r.currency)}</td>
                    <td class="num">${fmtMoney(r.expenses || 0, r.currency)}</td>
                    <td class="num font-semibold ${Number(r.net_income || 0) >= 0 ? "amount-positive" : ""}">
                      ${fmtSignedMoney(r.net_income || 0, Number(r.net_income || 0) >= 0, r.currency)}
                    </td>
                    <td class="num">${fmtMoney(r.cash_in_bank || 0, r.currency)}</td>
                    <td class="num">
                      <button type="button" class="btn btn-secondary btn-sm btn-pr-open" data-client-id="${esc(cid)}">P&amp;L →</button>
                    </td>
                  </tr>
                `;
                    })
                    .join("")
            }
          </tbody>
          ${
            rows.length > 0
              ? `
            <tfoot>
              <tr style="background: var(--page-bg); font-weight: 700;">
                <td colspan="2">Practice Total (${esc(homeCurr)})</td>
                <td class="num">${fmtMoney(totals.revenue || 0, homeCurr)}</td>
                <td class="num">${fmtMoney(totals.expenses || 0, homeCurr)}</td>
                <td class="num ${Number(totals.net_income || 0) >= 0 ? "amount-positive" : ""}">
                  ${fmtSignedMoney(totals.net_income || 0, Number(totals.net_income || 0) >= 0, homeCurr)}
                </td>
                <td class="num">${fmtMoney(totals.cash_in_bank || 0, homeCurr)}</td>
                <td></td>
              </tr>
            </tfoot>
          `
              : ""
          }
        </table>
      </div>
    </div>

    <!-- Section 2: Fees Billed to Clients (from My Firm's Invoices) -->
    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">Fees Billed to Clients (My Firm's Books)</div>
          <div class="card-subtitle">Accounting &amp; retainer invoices issued from ${esc(state.myFirm.name || "My Firm's Books")} grouped by client</div>
        </div>
        <div style="display:flex; align-items:center; gap:10px;">
          <span class="chip chip-green">Billed: ${fmtMoney(totalFeesBilled, homeCurr)}</span>
          <button type="button" class="btn btn-secondary btn-sm" id="btn-pr-open-firm-invoices">Manage Firm Invoices →</button>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Customer / Client name</th>
              <th class="num">Invoices issued</th>
              <th class="num">Total billed</th>
              <th class="num">Collected</th>
              <th class="num">Outstanding</th>
              <th>Last invoice date</th>
            </tr>
          </thead>
          <tbody>
            ${
              fees.length === 0
                ? `<tr><td colspan="6" style="text-align:center; padding:24px; color:var(--text-muted);">No client fee invoices recorded in My Firm's Books for this period.</td></tr>`
                : fees
                    .map((f) => {
                      const paidAmt = f.amount_paid ?? f.paid_amount ?? 0;
                      const outAmt = f.balance_due ?? f.outstanding_amount ?? 0;
                      return `
                  <tr>
                    <td class="font-semibold">${esc(f.customer_name)}</td>
                    <td class="num">${Number(f.invoice_count || 0)}</td>
                    <td class="num font-semibold">${fmtMoney(f.total_billed || 0, homeCurr)}</td>
                    <td class="num amount-positive">${fmtMoney(paidAmt, homeCurr)}</td>
                    <td class="num">
                      ${
                        Number(outAmt) > 0
                          ? `<span class="chip chip-orange">${fmtMoney(outAmt, homeCurr)}</span>`
                          : `<span class="chip chip-green">Paid</span>`
                      }
                    </td>
                    <td class="text-muted">${esc(f.last_invoice_date || "—")}</td>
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

  document.getElementById("btn-pr-apply").addEventListener("click", () => {
    state.reportStartDate = document.getElementById("pr-start").value || state.reportStartDate;
    state.reportEndDate = document.getElementById("pr-end").value || state.reportEndDate;
    renderPracticeReports(container);
  });

  container.querySelectorAll("[data-pr-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      applyReportDatePreset(btn.dataset.prPreset);
    });
  });

  container.querySelectorAll(".btn-pr-open").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      enterClientWorkspace(btn.dataset.clientId, "income-statement");
    });
  });
  container.querySelectorAll(".pr-client-row").forEach((row) => {
    row.addEventListener("click", (e) => {
      if (e.target.closest("button")) return;
      enterClientWorkspace(row.dataset.clientId, "income-statement");
    });
  });

  const openFirmInvBtn = document.getElementById("btn-pr-open-firm-invoices");
  if (openFirmInvBtn) {
    openFirmInvBtn.addEventListener("click", async () => {
      state.arApTab = "invoices";
      await enterMyFirmWorkspace("invoices-bills");
    });
  }
}

function formatStatutoryParamValue(val, unit) {
  const n = Number(val);
  if (unit === "decimal") return `${(n * 100).toFixed(2)}%`;
  if (unit === "ZMW") return `K ${n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  if (unit === "day_of_month") return `${Math.round(n)}th of following month`;
  return String(val);
}

function renderStatutoryStatusChip(status) {
  if (status === "active") return `<span class="badge badge-green">Active</span>`;
  if (status === "needs_verification") return `<span class="badge badge-orange">Needs Verification</span>`;
  return `<span class="badge badge-blue">Draft (Inactive)</span>`;
}

function openFirmRateVersionModal(prefill) {
  showModalError("err-firm-rate-version", "");
  document.getElementById("frv-tax-code").value = (prefill && prefill.tax_code) || "VAT";
  document.getElementById("frv-parameter").value = (prefill && prefill.parameter) || "";
  document.getElementById("frv-value").value = (prefill && prefill.value != null) ? prefill.value : "";
  document.getElementById("frv-unit").value = (prefill && prefill.unit) || "decimal";
  document.getElementById("frv-effective-from").value = new Date().toISOString().slice(0, 10);
  document.getElementById("frv-effective-to").value = "";
  document.getElementById("frv-status").value = "active";
  document.getElementById("frv-source-note").value = (prefill && prefill.source_note) || "";
  document.getElementById("frv-updated-by").value = (state.firmMeta && state.firmMeta.accountant_name) || "Accountant";
  document.getElementById("frv-close-prev").checked = true;
  document.getElementById("modal-firm-rate-version").showModal();
}

function openFirmRateMetaModal(rateObj) {
  showModalError("err-firm-rate-meta", "");
  document.getElementById("frm-rate-id").value = rateObj.id;
  document.getElementById("frm-param-label").textContent = `${rateObj.tax_code} · ${rateObj.parameter} (${formatStatutoryParamValue(rateObj.value, rateObj.unit)}, effective ${rateObj.effective_from})`;
  document.getElementById("frm-status").value = rateObj.status || "active";
  document.getElementById("frm-source-note").value = rateObj.source_note || "";
  document.getElementById("modal-firm-rate-meta").showModal();
}

async function runOneClickGdriveBackup() {
  try {
    const res = await apiPost("/api/firm/backup-gdrive", {});
    showToast(`Verified backup saved: ${res.filename} (${res.file_count} files, SHA-256 verified).`);
  } catch (err) {
    showToast(err.message, true);
  }
}

async function createNapsaCorrectingEntry(clientId, originalJeId) {
  try {
    const res = await apiPost("/api/reports/napsa-2026-impact/correct", {
      client_id: clientId,
      original_je_id: originalJeId,
      actor_id: (state.firmMeta && state.firmMeta.accountant_name) || "Accountant",
    });
    showToast(`Posted correcting entry ${res.reference} (JE #${res.adjusting_je_id}, Diff K ${Number(res.difference).toLocaleString(undefined, { minimumFractionDigits: 2 })}).`);
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function renderFirmSettings(container) {
  state.firmSettingsTab = state.firmSettingsTab || "general";
  const tab = state.firmSettingsTab;

  const tabsHtml = `
    <div class="filter-bar-card no-print" style="margin-bottom:16px;">
      <div class="quick-date-pills">
        <button type="button" class="btn ${tab === "general" ? "btn-primary" : "btn-secondary"} btn-sm" onclick="state.firmSettingsTab='general'; renderCurrentView();">
          Practice Settings
        </button>
        <button type="button" class="btn ${tab === "statutory" ? "btn-primary" : "btn-secondary"} btn-sm" onclick="state.firmSettingsTab='statutory'; renderCurrentView();">
          Statutory Rates (Zambia)
        </button>
        <button type="button" class="btn ${tab === "napsa-impact" ? "btn-primary" : "btn-secondary"} btn-sm" onclick="state.firmSettingsTab='napsa-impact'; renderCurrentView();">
          2026 NAPSA Ceiling Impact
        </button>
        ${typeof isOwner === "function" && isOwner() ? `<button type="button" class="btn ${tab === "users" ? "btn-primary" : "btn-secondary"} btn-sm" onclick="state.firmSettingsTab='users'; renderCurrentView();">Users &amp; Access</button>` : ""}
        ${typeof getCurrentUser === "function" && getCurrentUser() ? `<button type="button" class="btn ${tab === "account" ? "btn-primary" : "btn-secondary"} btn-sm" onclick="state.firmSettingsTab='account'; renderCurrentView();">My Account</button>` : ""}
      </div>
      ${tab === "statutory" ? `<button type="button" class="btn btn-primary btn-sm" onclick="openFirmRateVersionModal()">+ Add New Version</button>` : tab === "users" || tab === "account" ? "" : `<button type="button" class="btn btn-secondary btn-sm" onclick="runOneClickGdriveBackup()">Backup All Books (.zip)</button>`}
    </div>
  `;

  if (tab === "users" && typeof renderUsersManagementTab === "function") {
    await renderUsersManagementTab(container, tabsHtml);
    return;
  }

  if (tab === "account" && typeof renderMyAccountTab === "function") {
    await renderMyAccountTab(container, tabsHtml);
    return;
  }

  if (tab === "statutory") {
    const statData = await apiGet("/api/firm/statutory-rates");
    const grouped = statData.grouped || {};
    const needsVer = statData.needs_verification || [];
    const taxCodes = Object.keys(grouped);

    const verifyBannerHtml = needsVer.length
      ? `
        <div class="card" style="margin-bottom:20px; border-left:4px solid #EA580C; background:#FFF7ED;">
          <div class="card-header" style="background:transparent;">
            <div>
              <div class="card-title" style="color:#9A3412;">Action Required: ${needsVer.length} In-Use Statutory Parameter(s) Need Verification</div>
              <div class="card-subtitle" style="color:#9A3412;">Confirm these values against official ZRA / NAPSA / NHIMA publications and update their status once verified.</div>
            </div>
            <span class="badge badge-orange">Needs Verification</span>
          </div>
          <div class="card-body" style="padding-top:0;">
            <ul style="margin:0; padding-left:18px; font-size:13px; color:#7C2D12; line-height:1.6;">
              ${needsVer.map((r) => `<li><strong>${esc(r.tax_code)} · ${esc(r.parameter)}</strong> (${esc(formatStatutoryParamValue(r.value, r.unit))}, from ${esc(r.effective_from)}): ${esc(r.source_note || "Confirm with authority")}</li>`).join("")}
            </ul>
          </div>
        </div>
      `
      : "";

    const groupsHtml = taxCodes.map((code) => {
      const items = grouped[code] || [];
      const rows = items.map((r) => `
        <tr>
          <td><code>${esc(r.parameter)}</code></td>
          <td class="num font-semibold">${esc(formatStatutoryParamValue(r.value, r.unit))}</td>
          <td>${esc(r.effective_from)} → ${esc(r.effective_to || "Onwards")}</td>
          <td>${renderStatutoryStatusChip(r.status)}</td>
          <td style="max-width:300px; font-size:12px; color:var(--text-muted);">${esc(r.source_note || "—")}</td>
          <td style="font-size:12px; color:var(--text-muted);">${esc(r.updated_by || "system")}</td>
          <td class="num">
            <div style="display:inline-flex; gap:6px;">
              <button type="button" class="btn btn-sm btn-secondary" onclick='openFirmRateMetaModal(${JSON.stringify(r)})'>Edit Status / Note</button>
              <button type="button" class="btn btn-sm btn-secondary" onclick='openFirmRateVersionModal(${JSON.stringify(r)})'>+ New Version</button>
            </div>
          </td>
        </tr>
      `).join("");

      return `
        <div class="card" style="margin-bottom:18px;">
          <div class="card-header">
            <div>
              <div class="card-title">${esc(code)} Statutory Parameters</div>
              <div class="card-subtitle">Shared across all clients · Draft rows are never applied until activated</div>
            </div>
            <span class="badge badge-gray">${items.length} version(s)</span>
          </div>
          <div class="table-scroll">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Parameter</th>
                  <th class="num">Value</th>
                  <th>Effective Dates</th>
                  <th>Status</th>
                  <th>Source Note</th>
                  <th>Updated By</th>
                  <th class="num">Actions</th>
                </tr>
              </thead>
              <tbody>${rows}</tbody>
            </table>
          </div>
        </div>
      `;
    }).join("");

    container.innerHTML = `${tabsHtml}${verifyBannerHtml}${groupsHtml}`;
    return;
  }

  if (tab === "napsa-impact") {
    const impact = await apiGet("/api/reports/napsa-2026-impact");
    const runs = impact.affected_runs || [];
    const rowsHtml = runs.length
      ? runs.map((r) => `
          <tr>
            <td><strong>${esc(r.client_name)}</strong></td>
            <td>${esc(r.month)} <span style="font-size:12px; color:var(--text-muted);">(${esc(r.entry_date)})</span></td>
            <td><code>${esc(r.reference)}</code></td>
            <td class="num">${fmtMoney(r.gross_pay, "ZMW")}</td>
            <td class="num">${fmtMoney(r.posted_napsa, "ZMW")}</td>
            <td class="num font-semibold">${fmtMoney(r.correct_napsa, "ZMW")}</td>
            <td class="num font-semibold" style="color:#B91C1C;">${fmtMoney(r.difference, "ZMW")}</td>
            <td class="num">
              ${r.already_adjusted
                ? `<span class="badge badge-green">Adjusted (JE #${esc(r.adjusting_je_id)})</span>`
                : `<button type="button" class="btn btn-sm btn-primary" onclick="createNapsaCorrectingEntry('${esc(r.client_id)}', ${r.journal_entry_id})">Create correcting entry</button>`
              }
            </td>
          </tr>
        `).join("")
      : `
        <tr>
          <td colspan="8" style="text-align:center; padding:28px; color:var(--text-muted);">
            No posted 2026 payroll runs were affected by the old K34,164 NAPSA ceiling. All clients are up to date.
          </td>
        </tr>
      `;

    container.innerHTML = `
      ${tabsHtml}
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Payroll Runs Affected by the 2026 NAPSA Ceiling</div>
            <div class="card-subtitle">
              Read-only diagnostic scanning 2026 posted payroll runs where gross earnings exceeded K${Number(impact.old_ceiling || 34164).toLocaleString()} and NAPSA used the 2025 cap instead of the 2026 K${Number(impact.new_ceiling || 37236).toLocaleString()} ceiling. Original posted runs are never modified.
            </div>
          </div>
          <span class="badge ${impact.unadjusted_count > 0 ? "badge-orange" : "badge-green"}">
            ${impact.unadjusted_count} Unadjusted · Diff ${fmtMoney(impact.total_difference || 0, "ZMW")}
          </span>
        </div>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>Client</th>
                <th>Month</th>
                <th>Payroll Ref</th>
                <th class="num">Gross Pay</th>
                <th class="num">Posted NAPSA</th>
                <th class="num">Correct 2026 NAPSA</th>
                <th class="num">Difference</th>
                <th class="num">Action</th>
              </tr>
            </thead>
            <tbody>${rowsHtml}</tbody>
          </table>
        </div>
      </div>
    `;
    return;
  }

  const ov = await fetchFirmOverview();
  const firmInfo = ov.firm || ov;
  const myFirm = ov.my_firm || state.myFirm || {};

  let auditLogsHtml = "";
  if (state.firmSettingsAuditExpanded) {
    state.firmAuditFilters = state.firmAuditFilters || {
      client_id: "all",
      user_id: "",
      action: "",
      start_date: "",
      end_date: "",
    };
    const f = state.firmAuditFilters;
    const qs = new URLSearchParams({ scope: "firm", limit: "250" });
    if (f.client_id) qs.set("client_id", f.client_id);
    if (f.user_id) qs.set("user_id", f.user_id);
    if (f.action) qs.set("action", f.action);
    if (f.start_date) qs.set("start_date", f.start_date);
    if (f.end_date) qs.set("end_date", f.end_date);

    const auditData = await apiGet(`/api/audit-logs?${qs.toString()}`).catch(() => ({ logs: [] }));
    const logs = auditData.logs || [];
    const allCompanies = [myFirm, ...(ov.clients || state.clients || [])].filter((c) => c && c.id);
    const exportUrl = `/api/audit-logs/export?${qs.toString()}`;

    const logRows = logs.length
      ? logs.map((l) => {
          let badgeClass = "badge-blue";
          const act = (l.action || "").toUpperCase();
          if (act === "CREATE" || act === "POST" || act === "IMPORT") badgeClass = "badge-green";
          else if (act === "REVERSE" || act === "UNLOCK") badgeClass = "badge-orange";
          else if (act === "RECLASSIFY" || act === "AI_SUGGESTION_ACCEPTED") badgeClass = "badge-purple";
          else if (act === "LOCK" || act === "LOCK_PERIOD") badgeClass = "badge-blue";
          else if (act === "DELETE") badgeClass = "badge-red";
          else badgeClass = "badge-gray";

          const beforeStr = formatAuditJson(l.before_json || l.before_state);
          const afterStr = formatAuditJson(l.after_json || l.after_state);
          const shortHash = l.row_hash ? String(l.row_hash).slice(0, 10) : "—";

          return `
            <tr>
              <td><span style="font-size:12px; font-variant-numeric:tabular-nums; color:var(--text-muted);">${esc(l.timestamp)}</span></td>
              <td><span style="font-size:12px; font-weight:600;">${esc(l.client_name || l.client_id || "—")}</span></td>
              <td><strong>${esc(l.user_id || l.actor_id || l.actor || "system")}</strong></td>
              <td><span class="badge ${badgeClass}">${esc(l.action)}</span></td>
              <td><code>${esc(l.entity_type)} #${esc(l.entity_id)}</code></td>
              <td>
                <div>${esc(l.reason || "—")}</div>
                <details style="margin-top:6px; font-size:12px;">
                  <summary style="cursor:pointer; color:var(--primary); font-weight:600; outline:none;">View State Diff</summary>
                  <div style="display:grid; grid-template-columns: 1fr 1fr; gap:10px; margin-top:8px; background:#F8F9FB; padding:10px; border-radius:6px; border:1px solid #E3E6EC;">
                    <div>
                      <div style="font-weight:600; font-size:11px; text-transform:uppercase; color:#6B7280; margin-bottom:4px;">Before State</div>
                      <pre style="margin:0; font-size:11px; font-family:ui-monospace,SFMono-Regular,Consolas,monospace; white-space:pre-wrap; max-height:140px; overflow-y:auto; background:#fff; padding:6px; border:1px solid #E5E7EB; border-radius:4px; color:#1F2937;">${esc(beforeStr)}</pre>
                    </div>
                    <div>
                      <div style="font-weight:600; font-size:11px; text-transform:uppercase; color:#6B7280; margin-bottom:4px;">After State</div>
                      <pre style="margin:0; font-size:11px; font-family:ui-monospace,SFMono-Regular,Consolas,monospace; white-space:pre-wrap; max-height:140px; overflow-y:auto; background:#fff; padding:6px; border:1px solid #E5E7EB; border-radius:4px; color:#1F2937;">${esc(afterStr)}</pre>
                    </div>
                  </div>
                </details>
              </td>
              <td><code title="${esc(l.row_hash || "")}" style="font-size:11px; color:var(--text-muted);">${esc(shortHash)}</code></td>
            </tr>
          `;
        }).join("")
      : `<tr><td colspan="7" style="text-align:center; padding:20px; color:var(--text-muted);">No audit log events match the selected filters.</td></tr>`;

    auditLogsHtml = `
      <div style="display:flex; flex-wrap:wrap; gap:10px; align-items:flex-end; margin-bottom:14px; padding:12px; background:var(--page-bg); border:1px solid var(--border-row); border-radius:8px;">
        <div class="form-field" style="min-width:160px;">
          <label for="fa-client">Client</label>
          <select id="fa-client" class="form-select" onchange="state.firmAuditFilters.client_id=this.value; renderCurrentView();">
            <option value="all" ${f.client_id === "all" ? "selected" : ""}>All Clients &amp; My Firm</option>
            ${allCompanies.map((c) => `<option value="${esc(c.id)}" ${f.client_id === c.id ? "selected" : ""}>${esc(c.name)}</option>`).join("")}
          </select>
        </div>
        <div class="form-field" style="min-width:130px;">
          <label for="fa-action">Action</label>
          <select id="fa-action" class="form-select" onchange="state.firmAuditFilters.action=this.value; renderCurrentView();">
            <option value="" ${!f.action ? "selected" : ""}>All Actions</option>
            <option value="CREATE" ${f.action === "CREATE" ? "selected" : ""}>CREATE</option>
            <option value="UPDATE" ${f.action === "UPDATE" ? "selected" : ""}>UPDATE</option>
            <option value="REVERSE" ${f.action === "REVERSE" ? "selected" : ""}>REVERSE</option>
            <option value="LOCK" ${f.action === "LOCK" ? "selected" : ""}>LOCK</option>
            <option value="UNLOCK" ${f.action === "UNLOCK" ? "selected" : ""}>UNLOCK</option>
            <option value="IMPORT" ${f.action === "IMPORT" ? "selected" : ""}>IMPORT</option>
            <option value="AI_SUGGESTION_ACCEPTED" ${f.action === "AI_SUGGESTION_ACCEPTED" ? "selected" : ""}>AI_SUGGESTION_ACCEPTED</option>
            <option value="RECLASSIFY" ${f.action === "RECLASSIFY" ? "selected" : ""}>RECLASSIFY</option>
          </select>
        </div>
        <div class="form-field" style="min-width:130px;">
          <label for="fa-user">User</label>
          <input type="text" id="fa-user" class="form-input" placeholder="e.g. system" value="${esc(f.user_id || "")}" onchange="state.firmAuditFilters.user_id=this.value; renderCurrentView();" />
        </div>
        <div class="form-field">
          <label for="fa-start">From</label>
          <input type="date" id="fa-start" class="form-input" value="${esc(f.start_date || "")}" onchange="state.firmAuditFilters.start_date=this.value; renderCurrentView();" />
        </div>
        <div class="form-field">
          <label for="fa-end">To</label>
          <input type="date" id="fa-end" class="form-input" value="${esc(f.end_date || "")}" onchange="state.firmAuditFilters.end_date=this.value; renderCurrentView();" />
        </div>
        <div style="display:flex; gap:8px; margin-left:auto;">
          <button type="button" class="btn btn-primary btn-sm" onclick="verifyAuditChainUI('firm', state.firmAuditFilters.client_id)">Verify Audit Chain</button>
          <a href="${exportUrl}" class="btn btn-secondary btn-sm" download>Export CSV</a>
        </div>
      </div>
      <div id="audit-chain-verify-result"></div>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Timestamp (UTC)</th>
              <th>Client</th>
              <th>User</th>
              <th>Action</th>
              <th>Entity</th>
              <th>Reason &amp; Diff</th>
              <th>SHA-256</th>
            </tr>
          </thead>
          <tbody>${logRows}</tbody>
        </table>
      </div>
    `;
  }

  const storageInfo = await apiGet("/api/firm/storage-status").catch(() => null);
  const storageCardHtml = storageInfo
    ? `
    <div class="card" style="max-width: 820px; margin-top:20px;">
      <div class="card-header">
        <div>
          <div class="card-title">Database Storage &amp; Verified Google Drive Backups</div>
          <div class="card-subtitle">Live SQLite databases run on local macOS storage; SHA-256 verified .zip backups sync to Google Drive daily</div>
        </div>
        <button type="button" class="btn btn-primary btn-sm" onclick="triggerVerifiedBackupNow()">Back Up Now</button>
      </div>
      <div class="card-body">
        <div class="my-firm-stat-row">
          <span class="my-firm-stat-label">Live SQLite Location</span>
          <span class="my-firm-stat-val" style="display:flex; align-items:center; gap:8px;">
            <code style="font-size:12px;">${esc(storageInfo.data_dir)}</code>
            <span class="chip ${storageInfo.is_local_safe ? "chip-green" : "chip-orange"}">
              ${storageInfo.is_local_safe ? "Local SSD (Safe)" : "Cloud-Synced Folder"}
            </span>
          </span>
        </div>
        <div class="my-firm-stat-row">
          <span class="my-firm-stat-label">Verified Backup Folder</span>
          <span class="my-firm-stat-val"><code style="font-size:12px;">${esc(storageInfo.backup_dir)}</code></span>
        </div>
        <div class="my-firm-stat-row">
          <span class="my-firm-stat-label">Latest Verified Backup (${storageInfo.backup_count || 0} stored)</span>
          <span class="my-firm-stat-val">
            ${
              storageInfo.latest_backup
                ? `<strong>${esc(storageInfo.latest_backup.filename)}</strong> (${Math.round((storageInfo.latest_backup.size_bytes || 0) / 1024)} KB)`
                : "None yet"
            }
          </span>
        </div>
      </div>
    </div>
  `
    : "";

  container.innerHTML = `
    ${tabsHtml}
    <div class="card" style="max-width: 820px;">
      <div class="card-header">
        <div>
          <div class="card-title">Practice &amp; Firm Settings</div>
          <div class="card-subtitle">Configure your practice identity, greeting name, home currency, and My Firm's Books</div>
        </div>
      </div>
      <div class="card-body">
        <form id="form-firm-settings" class="form-grid">
          <div class="form-row-2">
            <div class="form-field">
              <label for="set-firm-name">Practice / Firm Name</label>
              <input type="text" id="set-firm-name" class="form-input" required value="${esc(firmInfo.firm_name || "Harness Bookkeeping Practice")}" />
            </div>
            <div class="form-field">
              <label for="set-accountant-name">Your Name (for Firm Home greeting)</label>
              <input type="text" id="set-accountant-name" class="form-input" value="${esc(firmInfo.accountant_name || "Accountant")}" />
            </div>
          </div>

          <div class="form-row-2">
            <div class="form-field">
              <label for="set-my-firm-books-name">My Firm's Books Company Name</label>
              <input type="text" id="set-my-firm-books-name" class="form-input" required value="${esc(myFirm.name || "Harness Practice (My Firm)")}" />
            </div>
            <div class="form-field">
              <label for="set-firm-currency">Practice Home Currency</label>
              <select id="set-firm-currency" class="form-select">
                <option value="ZMW" ${(firmInfo.home_currency || "ZMW") === "ZMW" ? "selected" : ""}>ZMW (K) – Zambian Kwacha</option>
                <option value="USD" ${firmInfo.home_currency === "USD" ? "selected" : ""}>USD ($) – US Dollar</option>
              </select>
            </div>
          </div>

          <div class="form-row-2">
            <div class="form-field">
              <label for="set-firm-fye">Practice Financial Year End</label>
              <select id="set-firm-fye" class="form-select">
                <option value="12-31" ${(firmInfo.fiscal_year_end || "12-31") === "12-31" ? "selected" : ""}>31 December (ZRA Standard)</option>
                <option value="03-31" ${firmInfo.fiscal_year_end === "03-31" ? "selected" : ""}>31 March</option>
                <option value="06-30" ${firmInfo.fiscal_year_end === "06-30" ? "selected" : ""}>30 June</option>
                <option value="09-30" ${firmInfo.fiscal_year_end === "09-30" ? "selected" : ""}>30 September</option>
              </select>
            </div>
            <div class="form-field">
              <label for="set-firm-tax-id">Practice TPIN / Tax ID</label>
              <input type="text" id="set-firm-tax-id" class="form-input" value="${esc(myFirm.tax_id || "")}" placeholder="e.g. 1004928172" />
            </div>
          </div>

          <div style="display:flex; justify-content:flex-end; gap:10px; margin-top:8px;">
            <button type="submit" class="btn btn-primary">Save Practice Settings</button>
          </div>
        </form>
      </div>
    </div>

    ${storageCardHtml}

    <!-- Collapsible Audit Trail Drawer / Card -->
    <div class="card" style="max-width: 820px; margin-top:24px;">
      <div class="card-header" style="cursor:pointer;" onclick="toggleFirmSettingsAuditTrail()">
        <div>
          <div class="card-title">Immutable Audit Trail (Append-Only Log)</div>
          <div class="card-subtitle">Permanent, tamper-evident record of all ledger transactions, reversals, and configuration changes</div>
        </div>
        <button type="button" class="btn btn-secondary btn-sm" onclick="event.stopPropagation(); toggleFirmSettingsAuditTrail();">
          ${state.firmSettingsAuditExpanded ? "Collapse Audit Trail" : "Expand Audit Trail"}
        </button>
      </div>
      ${state.firmSettingsAuditExpanded ? `<div class="card-body" style="padding-top:0;">${auditLogsHtml}</div>` : ""}
    </div>
  `;

  document.getElementById("form-firm-settings").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiPost("/api/firm/settings", {
        firm_name: document.getElementById("set-firm-name").value.trim(),
        accountant_name: document.getElementById("set-accountant-name").value.trim(),
        my_firm_name: document.getElementById("set-my-firm-books-name").value.trim(),
        home_currency: document.getElementById("set-firm-currency").value,
        fiscal_year_end: document.getElementById("set-firm-fye").value,
        tax_id: document.getElementById("set-firm-tax-id").value.trim(),
      });
      showToast("Practice settings saved.");
      await renderCurrentView();
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

function toggleFirmSettingsAuditTrail() {
  state.firmSettingsAuditExpanded = !state.firmSettingsAuditExpanded;
  renderCurrentView();
}

async function triggerVerifiedBackupNow() {
  try {
    const res = await apiPost("/api/firm/backup-gdrive", {});
    showToast(`Verified SHA-256 backup saved: ${res.filename} (${res.file_count} files).`);
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

