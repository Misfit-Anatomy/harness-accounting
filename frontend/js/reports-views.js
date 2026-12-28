// ============================================================================
// 1. DASHBOARD VIEW (Step 3: 4 KPIs, 1.7fr/1fr Chart + Bank List, Recent Table)
// ============================================================================

async function renderDashboard(container) {
  const [d, invData, billData, journalData] = await Promise.all([
    apiGet("/api/dashboard"),
    apiGet("/api/invoices"),
    apiGet("/api/bills"),
    apiGet("/api/journal"),
  ]);
  updateUnmatchedBadge(d.unmatched_bank_count);

  const todayIso = new Date().toISOString().slice(0, 10);
  const nextWeekDate = new Date(Date.now() + 7 * 86400000).toISOString().slice(0, 10);

  // Overdue Invoices amount
  const invoices = invData.invoices || [];
  let overdueInvoicesAmt = 0;
  for (const inv of invoices) {
    if (inv.status !== "paid" && inv.due_date && inv.due_date < todayIso) {
      overdueInvoicesAmt += Number(inv.total || 0);
    }
  }

  // Bills due this week amount
  const bills = billData.bills || [];
  let dueThisWeekAmt = 0;
  for (const b of bills) {
    if (b.status !== "paid" && b.due_date && b.due_date <= nextWeekDate) {
      dueThisWeekAmt += Number(b.total || 0);
    }
  }

  // Monthly Income vs Expenses (last 6 months from journal entries)
  const entries = journalData.entries || [];
  const monthNames = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const now = new Date();
  const monthsBuckets = [];
  for (let i = 5; i >= 0; i--) {
    const dt = new Date(now.getFullYear(), now.getMonth() - i, 1);
    const ym = `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}`;
    monthsBuckets.push({
      ym,
      label: `${monthNames[dt.getMonth()]}`,
      income: 0,
      expense: 0,
    });
  }
  const bucketMap = Object.fromEntries(monthsBuckets.map((b) => [b.ym, b]));
  const accTypeById = Object.fromEntries(state.accounts.map((a) => [a.id, a.type]));

  for (const je of entries) {
    const ym = String(je.entry_date || "").slice(0, 7);
    const b = bucketMap[ym];
    for (const ln of je.lines || []) {
      const aType = accTypeById[ln.account_id];
      if (aType === "Revenue") {
        const val = Number(ln.credit || 0) - Number(ln.debit || 0);
        if (b && val > 0) b.income += val;
      } else if (aType === "Expense") {
        const val = Number(ln.debit || 0) - Number(ln.credit || 0);
        if (b && val > 0) b.expense += val;
      }
    }
  }

  const maxChartVal = Math.max(
    1,
    ...monthsBuckets.map((m) => Math.max(m.income, m.expense))
  );
  const hasAnyChartActivity =
    entries.length > 0 &&
    (d.ytd_revenue > 0 || d.ytd_expenses > 0 || monthsBuckets.some((m) => m.income > 0 || m.expense > 0));

  const chartBodyHtml = hasAnyChartActivity
    ? `
      <div class="chart-bars-wrap" role="img" aria-label="Monthly Income versus Expenses Bar Chart">
        ${monthsBuckets
          .map((m) => {
            const incPct = m.income > 0 ? Math.max(4, Math.round((m.income / maxChartVal) * 100)) : 2;
            const expPct = m.expense > 0 ? Math.max(4, Math.round((m.expense / maxChartVal) * 100)) : 2;
            return `
              <div class="chart-month-col">
                <div class="chart-bar-pair">
                  <div class="chart-bar income" style="height:${incPct}%;" title="${esc(m.label)} Income: ${esc(fmtCurrency(m.income))}"></div>
                  <div class="chart-bar expense" style="height:${expPct}%;" title="${esc(m.label)} Expenses: ${esc(fmtCurrency(m.expense))}"></div>
                </div>
                <div class="chart-month-label">${esc(m.label)}</div>
              </div>
            `;
          })
          .join("")}
      </div>
      <div style="display:flex;justify-content:space-between;align-items:center;padding-top:14px;font-size:13px;color:var(--text-muted);">
        <span>YTD Revenue: <strong style="color:var(--text);">${fmtCurrency(d.ytd_revenue)}</strong></span>
        <span>YTD Expenses: <strong style="color:var(--text);">${fmtCurrency(d.ytd_expenses)}</strong></span>
      </div>
    `
    : `
      <div class="empty-state-compact">
        <div class="empty-state-text">No monthly income or expense activity yet.</div>
      </div>
    `;

  const bankListHtml = d.bank_accounts.length
    ? `
      <div class="bank-list">
        ${d.bank_accounts
          .map((b) => {
            // Show a credit card balance as negative
            const displayBal =
              b.subtype === "Credit Card" && Number(b.balance) !== 0
                ? -Math.abs(Number(b.balance))
                : Number(b.balance);
            const chipHtml =
              b.unmatched_count > 0
                ? `<span class="badge badge-amber">${b.unmatched_count} to review</span>`
                : `<span class="badge badge-green">Up to date</span>`;
            return `
              <div class="bank-list-item" onclick="switchView('banking', {bankAccountId: '${b.id}', bankStatus: '${b.unmatched_count > 0 ? "unmatched" : "all"}'})">
                <div>
                  <div class="bank-item-name">${esc(b.name)}</div>
                  <div class="bank-item-meta">${esc(b.code)} · ${esc(b.subtype)}</div>
                </div>
                <div class="bank-item-right">
                  <div class="bank-item-bal">${fmtCurrency(displayBal)}</div>
                  ${chipHtml}
                </div>
              </div>
            `;
          })
          .join("")}
      </div>
    `
    : `
      <div class="empty-state">
        <div class="empty-state-text">No bank or credit card accounts configured yet.</div>
        <button type="button" class="btn btn-primary" onclick="openAccountModal()">+ Add Bank Account</button>
      </div>
    `;

  // Build Recent Transactions rows (Date, Payee, Description, Account, Amount with + / −)
  const recentTxRows = entries.slice(0, 8).map((je) => {
    const lines = je.lines || [];
    // Determine primary category line (prefer non-bank line if present)
    const primaryLine =
      lines.find((ln) => {
        const acc = state.accounts.find((a) => a.id === ln.account_id);
        return acc && !["Bank", "Credit Card"].includes(acc.subtype);
      }) || lines[0];

    const accName = primaryLine
      ? `${primaryLine.account_code} · ${primaryLine.account_name}`
      : "Split Entry";

    // Determine whether transaction is income (+) or expense/outflow (−)
    let isIncome = false;
    if (primaryLine) {
      const aType = accTypeById[primaryLine.account_id];
      if (aType === "Revenue" && Number(primaryLine.credit) > 0) {
        isIncome = true;
      }
    }
    const amtVal = Number(je.total_debit || 0);
    const signedStr = isIncome ? `+${fmtCurrency(amtVal)}` : `−${fmtCurrency(amtVal)}`;
    const amtClass = isIncome ? "amount-pos" : "amount-neg";

    return `
      <tr>
        <td>${esc(je.entry_date)}</td>
        <td><strong>${esc(je.payee || "—")}</strong></td>
        <td>${esc(je.memo || "—")}</td>
        <td><span class="badge badge-gray">${esc(accName)}</span></td>
        <td class="num ${amtClass}">${signedStr}</td>
      </tr>
    `;
  });

  const recentTableContent = entries.length
    ? `
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>Payee</th>
              <th>Description</th>
              <th>Account</th>
              <th class="num">Amount</th>
            </tr>
          </thead>
          <tbody>${recentTxRows.join("")}</tbody>
        </table>
      </div>
    `
    : `
      <div class="empty-state-compact">
        <div class="empty-state-text">No posted ledger transactions yet.</div>
      </div>
    `;

  const step1Done = d.unmatched_bank_count > 0 || entries.length > 0;
  const step2Done = entries.length > 0 && d.unmatched_bank_count === 0;
  const step3Done = Boolean(state.activeClient && state.activeClient.closing_date);
  const step4Done = entries.length > 0 && step3Done;
  const gsSteps = [
    { num: 1, title: "Upload a bank statement", done: step1Done, ctaLabel: "Upload statement", ctaAction: "openUploadModal()" },
    { num: 2, title: "Review and categorize", done: step2Done, ctaLabel: "Review bank feed", ctaAction: "switchView('banking')" },
    { num: 3, title: "Reconcile accounts", done: step3Done, ctaLabel: "Reconcile now", ctaAction: "switchView('reconcile')" },
    { num: 4, title: "Review reports", done: step4Done, ctaLabel: "Open Profit & Loss", ctaAction: "switchView('income-statement')" },
  ];
  const gsDoneCount = gsSteps.filter((s) => s.done).length;
  const firstIncompleteIdx = gsSteps.findIndex((s) => !s.done);
  const showGetStarted = entries.length === 0;
  const getStartedCardHtml = showGetStarted
    ? `
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Get started</div>
            <div class="card-subtitle">${gsDoneCount} of 4 onboarding steps complete</div>
          </div>
          <span class="chip chip-blue">${Math.round((gsDoneCount / 4) * 100)}% complete</span>
        </div>
        <div class="card-body">
          <div class="get-started-progress-track">
            <div class="get-started-progress-fill" style="width:${Math.round((gsDoneCount / 4) * 100)}%;"></div>
          </div>
          <div class="get-started-steps">
            ${gsSteps
              .map((st, idx) => {
                const isNext = idx === firstIncompleteIdx;
                return `
                  <div class="get-started-step ${st.done ? "is-done" : ""} ${isNext ? "is-next" : ""}">
                    <div class="get-started-step-head">
                      <span class="step-tick">${st.done ? "✓" : st.num}</span>
                      <span>${esc(st.title)}</span>
                    </div>
                    ${isNext ? `<button type="button" class="btn btn-primary btn-sm" onclick="${st.ctaAction}">${esc(st.ctaLabel)}</button>` : ""}
                  </div>
                `;
              })
              .join("")}
          </div>
        </div>
      </div>
    `
    : "";

  container.innerHTML = `
    ${getStartedCardHtml}
    <!-- 1. Row of 4 KPI Cards -->
    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">Cash in bank</div>
        <div class="kpi-value">${fmtCurrency(d.total_cash)}</div>
        ${
          d.unmatched_bank_count > 0
            ? `<span class="badge badge-amber">${d.unmatched_bank_count} items to review</span>`
            : `<span class="badge badge-green">Up to date</span>`
        }
      </div>

      <div class="kpi-card">
        <div class="kpi-label">Net income YTD</div>
        <div class="kpi-value" style="color:${d.ytd_net_income >= 0 ? "var(--green)" : "var(--text)"}">
          ${fmtCurrency(d.ytd_net_income, { explicitSign: true })}
        </div>
        <span class="badge badge-green">Margin ${d.net_margin_pct}%</span>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">Owed to you / open invoices</div>
        <div class="kpi-value">${fmtCurrency(d.open_invoices_amount)}</div>
        <span class="badge badge-amber">${fmtCurrency(overdueInvoicesAmt)} overdue · ${d.open_invoices_count} open</span>
      </div>

      <div class="kpi-card">
        <div class="kpi-label">You owe / open bills</div>
        <div class="kpi-value">${fmtCurrency(d.open_bills_amount)}</div>
        <span class="badge ${dueThisWeekAmt > 0 ? "badge-amber" : "badge-blue"}">${fmtCurrency(dueThisWeekAmt)} due this week</span>
      </div>
    </div>

    <!-- 2. Two-Column Row (1.7fr / 1fr): Income vs Expenses & Bank Accounts -->
    <div class="dash-split-row">
      <div class="card">
        <div class="card-header">
          <div style="display:flex;align-items:center;gap:16px;flex-wrap:wrap;">
            <span class="card-title">Income vs expenses</span>
            <div class="chart-legend">
              <span class="legend-item"><span class="legend-swatch" style="background:var(--green);"></span>Income</span>
              <span class="legend-item"><span class="legend-swatch" style="background:var(--blue);"></span>Expenses</span>
            </div>
          </div>
          <a href="#" class="link-green" onclick="event.preventDefault(); switchView('income-statement')">Full report →</a>
        </div>
        <div class="card-body">
          ${chartBodyHtml}
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <span class="card-title">Bank accounts</span>
          <a href="#" class="link-green" onclick="event.preventDefault(); switchView('banking')">Bank feed →</a>
        </div>
        ${bankListHtml}
      </div>
    </div>

    <!-- 3. Full-Width Card: Recent Transactions Table -->
    <div class="card">
      <div class="card-header">
        <span class="card-title">Recent transactions</span>
        <a href="#" class="link-green" onclick="event.preventDefault(); switchView('transaction-schedule')">View all →</a>
      </div>
      ${recentTableContent}
    </div>
  `;
}

function updateUnmatchedBadge(count) {
  const badge = document.getElementById("nav-unmatched-badge");
  if (!badge) return;
  if (count > 0) {
    badge.textContent = count;
    badge.classList.remove("hidden");
  } else {
    badge.classList.add("hidden");
  }
}

// ============================================================================
// SHARED REPORT FILTER BAR (Step 3: From/To, YTD/This Month/Last Month, Compare Toggle)
// ============================================================================

function renderReportFilterBar(mode = "range", extraControlsHtml = "") {
  return `
    <div class="toolbar no-print">
      <div class="toolbar-group">
        ${
          mode === "range"
            ? `
              <label for="rpt-start-date">From</label>
              <input type="date" id="rpt-start-date" class="input-sm" value="${state.reportStartDate}" onchange="state.reportStartDate=this.value; renderCurrentView();" />
              <label for="rpt-end-date">To</label>
              <input type="date" id="rpt-end-date" class="input-sm" value="${state.reportEndDate}" onchange="state.reportEndDate=this.value; renderCurrentView();" />
            `
            : `
              <label for="rpt-as-of-date">From / As of</label>
              <input type="date" id="rpt-as-of-date" class="input-sm" value="${state.reportAsOfDate}" onchange="state.reportAsOfDate=this.value; renderCurrentView();" />
            `
        }
        <button type="button" class="btn btn-sm btn-secondary" onclick="setReportDatePreset('ytd')">Year to date</button>
        <button type="button" class="btn btn-sm btn-secondary" onclick="setReportDatePreset('month')">This month</button>
        <button type="button" class="btn btn-sm btn-secondary" onclick="setReportDatePreset('last_month')">Last month</button>
        ${extraControlsHtml}
      </div>
      <div class="toolbar-group">
        <label class="checkbox-label">
          <input type="checkbox" ${state.compareLastYear ? "checked" : ""} onchange="state.compareLastYear=this.checked; renderCurrentView();" />
          <span>Compare to last year</span>
        </label>
      </div>
    </div>
  `;
}

function setReportDatePreset(preset) {
  const now = new Date();
  const y = now.getFullYear();
  const m = now.getMonth();
  const mStr = String(m + 1).padStart(2, "0");
  const todayStr = now.toISOString().slice(0, 10);

  if (preset === "ytd") {
    state.reportStartDate = `${y}-01-01`;
    state.reportEndDate = todayStr;
    state.reportAsOfDate = todayStr;
  } else if (preset === "month" || preset === "this-month") {
    state.reportStartDate = `${y}-${mStr}-01`;
    state.reportEndDate = todayStr;
    state.reportAsOfDate = todayStr;
  } else if (preset === "last_month" || preset === "last-month") {
    const firstLastMonth = new Date(y, m - 1, 1);
    const lastLastMonth = new Date(y, m, 0);
    const ly = firstLastMonth.getFullYear();
    const lm = String(firstLastMonth.getMonth() + 1).padStart(2, "0");
    const ld = String(lastLastMonth.getDate()).padStart(2, "0");
    state.reportStartDate = `${ly}-${lm}-01`;
    state.reportEndDate = `${ly}-${lm}-${ld}`;
    state.reportAsOfDate = `${ly}-${lm}-${ld}`;
  }
  renderCurrentView();
}

function applyReportDatePreset(preset) {
  setReportDatePreset(preset);
}

// ============================================================================
// 2. PROFIT & LOSS (INCOME STATEMENT) REPORT
// ============================================================================

async function renderIncomeStatement(container) {
  const qs = new URLSearchParams({
    start_date: state.reportStartDate,
    end_date: state.reportEndDate,
  });
  const requests = [apiGet(`/api/reports/income-statement?${qs.toString()}`)];
  if (state.compareLastYear) {
    const prevQs = new URLSearchParams({
      start_date: shiftIsoDateYears(state.reportStartDate, -1),
      end_date: shiftIsoDateYears(state.reportEndDate, -1),
    });
    requests.push(apiGet(`/api/reports/income-statement?${prevQs.toString()}`));
  }

  const [pnl, prevPnl] = await Promise.all(requests);
  const clientName = state.activeClient ? state.activeClient.name : "Client Books";

  const prevMap = {};
  if (prevPnl) {
    for (const r of [...(prevPnl.revenue || []), ...(prevPnl.cogs || []), ...(prevPnl.operating_expenses || [])]) {
      prevMap[r.account_id] = r.amount;
    }
  }

  const renderStmtLine = (r) => `
    <a href="#" class="stmt-row stmt-row-link" onclick="event.preventDefault(); switchView('transaction-schedule', {accountId: '${r.account_id}'})">
      <span class="stmt-acc-name">${esc(r.code)} — ${esc(r.name)}</span>
      <span class="stmt-compare-cols">
        <span class="num stmt-compare-col">${fmtCurrency(r.amount)}</span>
        ${prevPnl ? `<span class="num stmt-compare-col" style="color:var(--text-muted);">${fmtCurrency(prevMap[r.account_id] || 0)}</span>` : ""}
      </span>
    </a>
  `;

  const renderSubtotalNums = (currVal, prevVal) => `
    <span class="stmt-compare-cols">
      <span class="num stmt-compare-col">${fmtCurrency(currVal)}</span>
      ${prevPnl ? `<span class="num stmt-compare-col">${fmtCurrency(prevVal || 0)}</span>` : ""}
    </span>
  `;

  const revRows = pnl.revenue.length
    ? pnl.revenue.map(renderStmtLine).join("")
    : `<div class="stmt-row"><span style="color:var(--text-muted);">No revenue recorded in period</span><span class="num">${fmtCurrency(0)}</span></div>`;

  const cogsSection = pnl.cogs.length
    ? `
      <div class="stmt-section-title">Cost of Goods Sold</div>
      ${pnl.cogs.map(renderStmtLine).join("")}
      <div class="stmt-subtotal">
        <span>Total Cost of Goods Sold</span>
        ${renderSubtotalNums(pnl.total_cogs, prevPnl?.total_cogs)}
      </div>
    `
    : "";

  const expRows = pnl.operating_expenses.length
    ? pnl.operating_expenses.map(renderStmtLine).join("")
    : `<div class="stmt-row"><span style="color:var(--text-muted);">No operating expenses in period</span><span class="num">${fmtCurrency(0)}</span></div>`;

  const colHeadersHtml = prevPnl
    ? `
      <div style="display:flex;justify-content:flex-end;gap:20px;padding:0 12px 6px;font-size:12px;font-weight:600;color:var(--text-muted);">
        <span class="stmt-compare-col">Current Period</span>
        <span class="stmt-compare-col">Prior Year</span>
      </div>
    `
    : "";

  container.innerHTML = `
    ${renderReportFilterBar("range")}

    <div class="report-paper">
      <div class="report-header">
        <div>
          <div class="report-company">${esc(clientName)}</div>
          <div class="report-title">Profit &amp; Loss</div>
          <div class="report-period">For the Period ${esc(pnl.start_date)} to ${esc(pnl.end_date)}</div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <span class="badge badge-blue">Gross Margin ${pnl.gross_margin_pct}%</span>
          <span class="badge badge-green">Net Margin ${pnl.net_margin_pct}%</span>
        </div>
      </div>

      ${colHeadersHtml}

      <div class="stmt-section-title">Operating Revenue &amp; Income</div>
      ${revRows}
      <div class="stmt-subtotal">
        <span>Total Revenue</span>
        ${renderSubtotalNums(pnl.total_revenue, prevPnl?.total_revenue)}
      </div>

      ${cogsSection}

      <div class="stmt-subtotal stmt-gross-profit">
        <span>Gross Profit</span>
        ${renderSubtotalNums(pnl.gross_profit, prevPnl?.gross_profit)}
      </div>

      <div class="stmt-section-title">Operating Expenses</div>
      ${expRows}
      <div class="stmt-subtotal">
        <span>Total Operating Expenses</span>
        ${renderSubtotalNums(pnl.total_operating_expenses, prevPnl?.total_operating_expenses)}
      </div>

      <div class="stmt-grandtotal">
        <span>Net Income</span>
        ${renderSubtotalNums(pnl.net_income, prevPnl?.net_income)}
      </div>
    </div>
  `;
}

// ============================================================================
// 3. BALANCE SHEET REPORT
// ============================================================================

async function renderBalanceSheet(container) {
  const qs = new URLSearchParams({ as_of_date: state.reportAsOfDate });
  const requests = [apiGet(`/api/reports/balance-sheet?${qs.toString()}`)];
  if (state.compareLastYear) {
    const prevQs = new URLSearchParams({
      as_of_date: shiftIsoDateYears(state.reportAsOfDate, -1),
    });
    requests.push(apiGet(`/api/reports/balance-sheet?${prevQs.toString()}`));
  }
  const [bs, prevBs] = await Promise.all(requests);
  const clientName = state.activeClient ? state.activeClient.name : "Client Books";

  const prevMap = {};
  if (prevBs) {
    for (const r of [...(prevBs.assets || []), ...(prevBs.liabilities || []), ...(prevBs.equity || [])]) {
      prevMap[r.code] = r.amount;
    }
  }

  const renderLines = (items) =>
    items.length
      ? items
          .map((r) => {
            const amountCols = `
              <span class="stmt-compare-cols">
                <span class="num stmt-compare-col">${fmtCurrency(r.amount)}</span>
                ${prevBs ? `<span class="num stmt-compare-col" style="color:var(--text-muted);">${fmtCurrency(prevMap[r.code] || 0)}</span>` : ""}
              </span>
            `;
            return r.account_id
              ? `<a href="#" class="stmt-row stmt-row-link" onclick="event.preventDefault(); switchView('transaction-schedule', {accountId: '${r.account_id}'})">
                  <span class="stmt-acc-name">${esc(r.code)} — ${esc(r.name)}</span>
                  ${amountCols}
                </a>`
              : `<div class="stmt-row">
                  <span class="stmt-acc-name">${esc(r.code)} — ${esc(r.name)}</span>
                  ${amountCols}
                </div>`;
          })
          .join("")
      : `<div class="stmt-row"><span style="color:var(--text-muted);">None</span><span class="num">${fmtCurrency(0)}</span></div>`;

  const renderSubtotalNums = (currVal, prevVal) => `
    <span class="stmt-compare-cols">
      <span class="num stmt-compare-col">${fmtCurrency(currVal)}</span>
      ${prevBs ? `<span class="num stmt-compare-col">${fmtCurrency(prevVal || 0)}</span>` : ""}
    </span>
  `;

  container.innerHTML = `
    ${renderReportFilterBar("as_of")}

    <div class="report-paper">
      <div class="report-header">
        <div>
          <div class="report-company">${esc(clientName)}</div>
          <div class="report-title">Balance Sheet</div>
          <div class="report-period">As of ${esc(bs.as_of_date)}</div>
        </div>
        <div>
          ${
            bs.is_balanced
              ? `<span class="badge badge-green">Balanced (Assets = Liabilities + Equity)</span>`
              : `<span class="badge badge-amber">Out of Balance</span>`
          }
        </div>
      </div>

      <div class="stmt-section-title">Assets</div>
      ${renderLines(bs.assets)}
      <div class="stmt-subtotal">
        <span>Total Assets</span>
        ${renderSubtotalNums(bs.total_assets, prevBs?.total_assets)}
      </div>

      <div class="stmt-section-title">Liabilities</div>
      ${renderLines(bs.liabilities)}
      <div class="stmt-subtotal">
        <span>Total Liabilities</span>
        ${renderSubtotalNums(bs.total_liabilities, prevBs?.total_liabilities)}
      </div>

      <div class="stmt-section-title">Equity</div>
      ${renderLines(bs.equity)}
      <div class="stmt-subtotal">
        <span>Total Equity</span>
        ${renderSubtotalNums(bs.total_equity, prevBs?.total_equity)}
      </div>

      <div class="stmt-grandtotal">
        <span>Total Liabilities &amp; Equity</span>
        ${renderSubtotalNums(bs.total_liabilities_and_equity, prevBs?.total_liabilities_and_equity)}
      </div>
    </div>
  `;
}

// ============================================================================
// 4. TRIAL BALANCE REPORT
// ============================================================================

async function renderTrialBalance(container) {
  const requests = [apiGet(`/api/reports/trial-balance?as_of_date=${state.reportAsOfDate}`)];
  if (state.compareLastYear) {
    const prevDate = shiftIsoDateYears(state.reportAsOfDate, -1);
    requests.push(apiGet(`/api/reports/trial-balance?as_of_date=${prevDate}`));
  }
  const [tb, prevTb] = await Promise.all(requests);
  const clientName = state.activeClient ? state.activeClient.name : "Client Books";

  const prevNetMap = {};
  if (prevTb) {
    for (const r of prevTb.lines || []) {
      prevNetMap[r.account_id] = Number(r.debit || 0) - Number(r.credit || 0);
    }
  }

  const rowsHtml = tb.lines.length
    ? tb.lines
        .map(
          (r) => `
          <tr>
            <td style="padding-left:20px;">
              <a href="#" class="stmt-row-link" onclick="event.preventDefault(); switchView('transaction-schedule', {accountId: '${r.account_id}'})">
                <span class="stmt-acc-name">${esc(r.code)} — ${esc(r.name)}</span>
              </a>
            </td>
            <td><span class="badge badge-gray">${esc(r.type)}</span></td>
            <td class="num">${r.debit > 0 ? fmtCurrency(r.debit) : "—"}</td>
            <td class="num">${r.credit > 0 ? fmtCurrency(r.credit) : "—"}</td>
            ${prevTb ? `<td class="num" style="color:var(--text-muted);">${fmtCurrency(prevNetMap[r.account_id] || 0)}</td>` : ""}
          </tr>
        `
        )
        .join("")
    : `<tr><td colspan="${prevTb ? 5 : 4}" style="text-align:center;padding:24px;color:var(--text-muted);">No account balances recorded as of ${esc(tb.as_of_date)}.</td></tr>`;

  container.innerHTML = `
    ${renderReportFilterBar("as_of")}

    <div class="report-paper">
      <div class="report-header">
        <div>
          <div class="report-company">${esc(clientName)}</div>
          <div class="report-title">Trial Balance</div>
          <div class="report-period">As of ${esc(tb.as_of_date)}</div>
        </div>
        <div>
          ${
            tb.is_balanced
              ? `<span class="badge badge-green">In Balance (Debits = Credits)</span>`
              : `<span class="badge badge-amber">Unbalanced</span>`
          }
        </div>
      </div>

      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Account</th>
              <th>Type</th>
              <th class="num">Debit Balance</th>
              <th class="num">Credit Balance</th>
              ${prevTb ? `<th class="num">Prior Year Net</th>` : ""}
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
      </div>

      <div class="stmt-grandtotal">
        <span>Total Trial Balance</span>
        <span class="stmt-compare-cols">
          <span class="num">Dr ${fmtCurrency(tb.total_debit)}</span>
          <span class="num">Cr ${fmtCurrency(tb.total_credit)}</span>
        </span>
      </div>
    </div>
  `;
}

// ============================================================================
// 5. TRANSACTION SCHEDULES REPORT
// ============================================================================

async function renderTransactionSchedule(container) {
  const qs = new URLSearchParams({
    start_date: state.reportStartDate,
    end_date: state.reportEndDate,
    account_id: state.scheduleAccountId || "",
    group_by: state.scheduleGroupBy || "account",
    search: state.scheduleSearch || "",
  });
  const sched = await apiGet(`/api/reports/transaction-schedule?${qs.toString()}`);
  const clientName = state.activeClient ? state.activeClient.name : "Client Books";

  const extraControlsHtml = `
    <label for="sched-acc-select">Account</label>
    <div style="min-width: 260px; display: inline-block;">
      ${renderAccountCombobox({
        id: "sched-acc-select",
        value: state.scheduleAccountId,
        placeholder: "All Accounts",
        className: "combobox-sm",
        onChangeAttr: "state.scheduleAccountId=this.value; renderCurrentView();",
        ariaLabel: "Account"
      })}
    </div>
    <label for="sched-group-select">Group</label>
    <select id="sched-group-select" class="input-sm" onchange="state.scheduleGroupBy=this.value; renderCurrentView();">
      <option value="account" ${state.scheduleGroupBy === "account" ? "selected" : ""}>By Account</option>
      <option value="payee" ${state.scheduleGroupBy === "payee" ? "selected" : ""}>By Payee</option>
      <option value="chronological" ${state.scheduleGroupBy === "chronological" ? "selected" : ""}>Chronological</option>
    </select>
    <input type="text" class="input-sm" aria-label="Filter schedule memo or payee" placeholder="Filter memo or payee..." value="${esc(state.scheduleSearch)}" oninput="onScheduleSearch(this.value)" />
  `;

  const groupsHtml = sched.groups.length
    ? sched.groups
        .map(
          (g) => `
          <div style="margin-bottom:24px;">
            <div class="stmt-section-title">${esc(g.group_key)} · ${esc(g.account_type || "Schedule")}</div>
            <div class="table-scroll">
              <table class="data-table">
                <thead>
                  <tr>
                    <th>Date</th>
                    <th>Ref</th>
                    <th>Payee</th>
                    <th>Description</th>
                    <th>Offset Account</th>
                    <th class="num">Debit</th>
                    <th class="num">Credit</th>
                    <th class="num">Balance</th>
                  </tr>
                </thead>
                <tbody>
                  ${g.lines
                    .map(
                      (ln) => `
                    <tr>
                      <td>${esc(ln.entry_date)}</td>
                      <td><span class="badge badge-gray">${esc(ln.reference)}</span></td>
                      <td>${esc(ln.payee || "—")}</td>
                      <td>${esc(ln.description || "—")}</td>
                      <td style="font-size:12.5px;color:var(--text-muted);">${esc(ln.offset_account)}</td>
                      <td class="num">${ln.debit > 0 ? fmtCurrency(ln.debit) : "—"}</td>
                      <td class="num">${ln.credit > 0 ? fmtCurrency(ln.credit) : "—"}</td>
                      <td class="num"><strong>${fmtCurrency(ln.running_balance)}</strong></td>
                    </tr>
                  `
                    )
                    .join("")}
                </tbody>
              </table>
            </div>
            <div class="stmt-subtotal">
              <span>Subtotal — ${esc(g.group_key)} (${g.lines.length} items)</span>
              <span class="num">Closing ${fmtCurrency(g.closing_balance)}</span>
            </div>
          </div>
        `
        )
        .join("")
    : `
      <div class="empty-state">
        <div class="empty-state-text">No transactions match the selected date range and filters.</div>
        <button type="button" class="btn btn-primary" onclick="openUploadModal()">Upload a bank statement</button>
      </div>
    `;

  container.innerHTML = `
    ${renderReportFilterBar("range", extraControlsHtml)}

    <div class="report-paper report-paper-wide">
      <div class="report-header">
        <div>
          <div class="report-company">${esc(clientName)}</div>
          <div class="report-title">Transaction Schedules</div>
          <div class="report-period">Period ${esc(sched.start_date)} to ${esc(sched.end_date)}</div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <span class="badge badge-blue">${sched.total_count} Line Items</span>
          <span class="badge badge-green">Debits ${fmtCurrency(sched.total_debit)}</span>
        </div>
      </div>

      ${groupsHtml}

      <div class="stmt-grandtotal">
        <span>Total Schedule Activity</span>
        <span class="stmt-compare-cols">
          <span class="num">Dr ${fmtCurrency(sched.total_debit)}</span>
          <span class="num">Cr ${fmtCurrency(sched.total_credit)}</span>
        </span>
      </div>
    </div>
  `;
}

let schedSearchTimer = null;
function onScheduleSearch(val) {
  state.scheduleSearch = val;
  clearTimeout(schedSearchTimer);
  schedSearchTimer = setTimeout(() => {
    renderCurrentView();
  }, 260);
}



// ============================================================================
// 12. STATEMENT OF CASH FLOWS REPORT VIEW
// ============================================================================

async function renderCashFlow(container) {
  const qs = new URLSearchParams({
    start_date: state.reportStartDate,
    end_date: state.reportEndDate,
  });
  const cf = await apiGet(`/api/reports/cash-flow?${qs.toString()}`);
  const clientName = state.activeClient ? state.activeClient.name : "Client Books";
  const curr = (state.activeClient && state.activeClient.currency) || "ZMW";

  const renderCfRows = (items) => {
    if (!items || items.length === 0) {
      return `<div class="stmt-row"><span class="stmt-acc-name text-muted">No activity in period</span><span class="num">${fmtMoney(0, curr)}</span></div>`;
    }
    return items
      .map(
        (r) => `
      <a href="#" class="stmt-row stmt-row-link" onclick="event.preventDefault(); switchView('transaction-schedule', {accountId: '${r.account_id}'})">
        <span class="stmt-acc-name">${esc(r.code)} — ${esc(r.name)}</span>
        <span class="num ${r.amount >= 0 ? "amount-positive" : ""}">${fmtSignedMoney(r.amount, r.amount >= 0, curr)}</span>
      </a>
    `
      )
      .join("");
  };

  container.innerHTML = `
    ${renderReportFilterBar("range")}

    <div class="report-sheet">
      <div class="report-sheet-header">
        <div>
          <div class="report-company-label">${esc(clientName)}</div>
          <h2 class="report-sheet-title">Statement of Cash Flows</h2>
          <div class="report-sheet-period">Indirect Method · Period: ${esc(cf.start_date)} to ${esc(cf.end_date)}</div>
        </div>
        <div class="report-header-chips">
          <span class="chip ${cf.net_change_in_cash >= 0 ? "chip-green" : "chip-orange"}">
            Net Cash Change: ${fmtSignedMoney(cf.net_change_in_cash, cf.net_change_in_cash >= 0, curr)}
          </span>
        </div>
      </div>

      <!-- OPERATING ACTIVITIES -->
      <div class="stmt-section-title">Operating Activities</div>
      <div class="stmt-row">
        <span class="stmt-acc-name font-semibold">Net Income (from Profit &amp; Loss)</span>
        <span class="num font-semibold ${cf.net_income >= 0 ? "amount-positive" : ""}">${fmtSignedMoney(cf.net_income, cf.net_income >= 0, curr)}</span>
      </div>
      ${renderCfRows(cf.operating_adjustments)}
      <div class="stmt-subtotal-row">
        <span>Net Cash Provided by Operating Activities</span>
        <span class="num">${fmtMoney(cf.net_cash_operating, curr)}</span>
      </div>

      <!-- INVESTING ACTIVITIES -->
      <div class="stmt-section-title">Investing Activities</div>
      ${renderCfRows(cf.investing_items)}
      <div class="stmt-subtotal-row">
        <span>Net Cash Used in Investing Activities</span>
        <span class="num">${fmtMoney(cf.net_cash_investing, curr)}</span>
      </div>

      <!-- FINANCING ACTIVITIES -->
      <div class="stmt-section-title">Financing Activities</div>
      ${renderCfRows(cf.financing_items)}
      <div class="stmt-subtotal-row">
        <span>Net Cash Provided by Financing Activities</span>
        <span class="num">${fmtMoney(cf.net_cash_financing, curr)}</span>
      </div>

      <!-- CASH SUMMARY TIE-OUT -->
      <div class="stmt-gross-profit-row" style="margin-top: 18px;">
        <span>Beginning Cash in Bank (${esc(cf.start_date)})</span>
        <span class="num">${fmtMoney(cf.beginning_cash, curr)}</span>
      </div>
      <div class="stmt-subtotal-row">
        <span>Net Increase / (Decrease) in Cash</span>
        <span class="num">${fmtSignedMoney(cf.net_change_in_cash, cf.net_change_in_cash >= 0, curr)}</span>
      </div>
      <div class="stmt-final-bar">
        <span>Ending Cash in Bank (${esc(cf.end_date)})</span>
        <span class="num">${fmtMoney(cf.ending_cash, curr)}</span>
      </div>
    </div>
  `;
}

// ============================================================================
// 13. AR & AP AGING SUMMARY REPORT VIEW
// ============================================================================

async function renderAgingReport(container) {
  const qs = new URLSearchParams({ as_of_date: state.reportAsOfDate });
  const data = await apiGet(`/api/reports/aging?${qs.toString()}`);
  const clientName = state.activeClient ? state.activeClient.name : "Client Books";
  const curr = (state.activeClient && state.activeClient.currency) || "ZMW";

  const isAp = state.agingTab === "ap";
  const activeBlock = isAp ? data.ap_aging : data.ar_aging;
  const summaryRows = (activeBlock && activeBlock.summary) || [];
  const detailRows = (activeBlock && activeBlock.details) || [];
  const totals = (activeBlock && activeBlock.totals) || {
    current: 0,
    days_1_30: 0,
    days_31_60: 0,
    days_61_90: 0,
    days_90_plus: 0,
    total: 0,
  };

  container.innerHTML = `
    <div class="filter-bar-card no-print">
      <div class="filter-group">
        <div class="filter-field">
          <label for="aging-as-of">As of Date</label>
          <input type="date" id="aging-as-of" class="form-input" value="${esc(state.reportAsOfDate)}" onchange="state.reportAsOfDate=this.value; renderCurrentView();" />
        </div>
      </div>
      <div class="quick-date-pills">
        <button type="button" class="btn ${!isAp ? "btn-primary" : "btn-secondary"} btn-sm" onclick="state.agingTab='ar'; renderCurrentView();">
          Accounts Receivable (Customers)
        </button>
        <button type="button" class="btn ${isAp ? "btn-primary" : "btn-secondary"} btn-sm" onclick="state.agingTab='ap'; renderCurrentView();">
          Accounts Payable (Vendors)
        </button>
      </div>
    </div>

    <div class="report-sheet" style="max-width: 1020px;">
      <div class="report-sheet-header">
        <div>
          <div class="report-company-label">${esc(clientName)}</div>
          <h2 class="report-sheet-title">${isAp ? "Accounts Payable Aging Summary" : "Accounts Receivable Aging Summary"}</h2>
          <div class="report-sheet-period">As of ${esc(data.as_of_date)} · Amounts in ${esc(curr)}</div>
        </div>
        <div class="report-header-chips">
          <span class="chip ${totals.total > 0 ? "chip-orange" : "chip-green"}">
            Total Outstanding: ${fmtMoney(totals.total, curr)}
          </span>
        </div>
      </div>

      <div class="table-wrap" style="margin-bottom: 24px;">
        <table>
          <thead>
            <tr>
              <th>${isAp ? "Vendor" : "Customer"}</th>
              <th class="num">Current</th>
              <th class="num">1–30 Days</th>
              <th class="num">31–60 Days</th>
              <th class="num">61–90 Days</th>
              <th class="num">90+ Days</th>
              <th class="num">Total</th>
            </tr>
          </thead>
          <tbody>
            ${
              summaryRows.length === 0
                ? `<tr><td colspan="7" style="text-align:center; padding: 28px; color: var(--text-muted);">No unpaid ${isAp ? "vendor bills" : "customer invoices"} as of ${esc(data.as_of_date)}.</td></tr>`
                : summaryRows
                    .map(
                      (r) => `
                  <tr>
                    <td class="font-semibold">${esc(r.party_name)}</td>
                    <td class="num">${fmtMoney(r.current, curr)}</td>
                    <td class="num">${fmtMoney(r.days_1_30, curr)}</td>
                    <td class="num">${fmtMoney(r.days_31_60, curr)}</td>
                    <td class="num">${fmtMoney(r.days_61_90, curr)}</td>
                    <td class="num ${r.days_90_plus > 0 ? "font-semibold" : ""}">${fmtMoney(r.days_90_plus, curr)}</td>
                    <td class="num font-semibold">${fmtMoney(r.total, curr)}</td>
                  </tr>
                `
                    )
                    .join("")
            }
          </tbody>
          <tfoot>
            <tr style="background: var(--page-bg); font-weight: 700;">
              <td>Total</td>
              <td class="num">${fmtMoney(totals.current, curr)}</td>
              <td class="num">${fmtMoney(totals.days_1_30, curr)}</td>
              <td class="num">${fmtMoney(totals.days_31_60, curr)}</td>
              <td class="num">${fmtMoney(totals.days_61_90, curr)}</td>
              <td class="num">${fmtMoney(totals.days_90_plus, curr)}</td>
              <td class="num">${fmtMoney(totals.total, curr)}</td>
            </tr>
          </tfoot>
        </table>
      </div>

      ${
        detailRows.length > 0
          ? `
        <div class="stmt-section-title">Open ${isAp ? "Bill" : "Invoice"} Details</div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>${isAp ? "Bill #" : "Invoice #"}</th>
                <th>${isAp ? "Vendor" : "Customer"}</th>
                <th>Issue Date</th>
                <th>Due Date</th>
                <th class="num">Days Past Due</th>
                <th class="num">Balance Due</th>
              </tr>
            </thead>
            <tbody>
              ${detailRows
                .map(
                  (d) => `
                <tr>
                  <td class="font-semibold">${esc(d.doc_number)}</td>
                  <td>${esc(d.party_name)}</td>
                  <td>${esc(d.issue_date)}</td>
                  <td>${esc(d.due_date)}</td>
                  <td class="num">
                    ${
                      d.days_overdue > 0
                        ? `<span class="chip chip-orange">${d.days_overdue} days</span>`
                        : `<span class="chip chip-green">Current</span>`
                    }
                  </td>
                  <td class="num font-semibold">${fmtMoney(d.balance_due, curr)}</td>
                </tr>
              `
                )
                .join("")}
            </tbody>
          </table>
        </div>
      `
          : ""
      }
    </div>
  `;
}



// ============================================================================
// 16. BRANDED CLIENT MANAGEMENT PACK ("ONE-CLICK BOARD PACK")
// ============================================================================

async function renderManagementPack(container) {
  const qs = new URLSearchParams({
    start_date: state.reportStartDate,
    end_date: state.reportEndDate,
  });
  const pack = await apiGet(`/api/reports/management-pack?${qs.toString()}`);
  const company = pack.company || state.activeClient || {};
  const curr = company.currency || "ZMW";
  const pnl = pack.pnl || {};
  const bs = pack.balance_sheet || {};
  const cf = pack.cash_flow || {};
  const aging = pack.aging || {};
  const arTotals = (aging.ar_aging && aging.ar_aging.totals) || (aging.ar && aging.ar.totals) || { total: 0 };
  const apTotals = (aging.ap_aging && aging.ap_aging.totals) || (aging.ap && aging.ap.totals) || { total: 0 };
  const netOperatingCash = cf.net_cash_operating != null ? cf.net_cash_operating : (cf.net_operating_cash || 0);

  const defaultCommentary =
    pack.management_notes ||
    `1. Profitability: ${company.name || "The company"} generated ${fmtMoney(pnl.total_revenue || 0, curr)} in total revenue and ${fmtMoney(pnl.net_income || 0, curr)} in net income (${pnl.net_margin_pct || 0}% net margin) for the period ${pack.start_date} to ${pack.end_date}.\n2. Cash & Liquidity: Ending cash in bank stands at ${fmtMoney(cf.ending_cash || 0, curr)}, with ${fmtMoney(arTotals.total || 0, curr)} in open Accounts Receivable and ${fmtMoney(apTotals.total || 0, curr)} in open Accounts Payable.`;

  container.innerHTML = `
    ${renderReportFilterBar("range")}

    <!-- Editable Executive Commentary Editor (hidden when printing) -->
    <div class="card no-print" style="margin-bottom: 18px;">
      <div class="card-header">
        <div>
          <div class="card-title">Accountant's Executive Commentary &amp; Board Notes</div>
          <div class="card-subtitle">Customize your management commentary below — saved per client and included on the printed PDF Board Pack</div>
        </div>
        <button type="button" class="btn btn-primary btn-sm" onclick="saveManagementPackNotes()">Save Commentary</button>
      </div>
      <div class="card-body">
        <label for="mgmt-pack-notes" class="hidden">Executive Commentary</label>
        <textarea id="mgmt-pack-notes" class="form-input" rows="3" style="height:auto; padding:10px 12px; width:100%; font-family:inherit;">${esc(defaultCommentary)}</textarea>
      </div>
    </div>

    <!-- Printable Executive Board Pack Paper -->
    <div class="report-paper">
      <div class="report-header" style="border-bottom: 2px solid var(--green); padding-bottom: 18px; margin-bottom: 22px;">
        <div>
          <div class="report-company">Prepared by ${esc(pack.firm_name || "Harness Accounting Practice")}</div>
          <div class="report-title" style="font-size: 24px;">${esc(company.name || "Client")} — Executive Management Pack</div>
          <div class="report-period">For the Period ${esc(pack.start_date)} to ${esc(pack.end_date)} · Currency: ${esc(curr)} · FYE ${esc(fmtFye(company.fiscal_year_end || "12-31"))}</div>
        </div>
        <div style="display:flex; gap:8px; flex-wrap:wrap;">
          <span class="badge badge-green">Net Margin ${pnl.net_margin_pct || 0}%</span>
          <span class="badge badge-blue">${bs.is_balanced ? "Balance Sheet Verified" : "Review Required"}</span>
        </div>
      </div>

      <!-- 1. Executive KPI Highlights -->
      <div class="kpi-grid" style="margin-bottom: 22px;">
        <div class="kpi-card" style="padding: 14px;">
          <div class="kpi-label">Total Revenue</div>
          <div class="kpi-value" style="font-size: 20px;">${fmtMoney(pnl.total_revenue || 0, curr)}</div>
        </div>
        <div class="kpi-card" style="padding: 14px;">
          <div class="kpi-label">Net Income</div>
          <div class="kpi-value amount-positive" style="font-size: 20px;">${fmtMoney(pnl.net_income || 0, curr)}</div>
        </div>
        <div class="kpi-card" style="padding: 14px;">
          <div class="kpi-label">Ending Cash Position</div>
          <div class="kpi-value" style="font-size: 20px;">${fmtMoney(cf.ending_cash || 0, curr)}</div>
        </div>
        <div class="kpi-card" style="padding: 14px;">
          <div class="kpi-label">Open AR / Open AP</div>
          <div class="kpi-value" style="font-size: 16px;">${fmtMoney(arTotals.total || 0, curr)} / ${fmtMoney(apTotals.total || 0, curr)}</div>
        </div>
      </div>

      <!-- 2. Executive Commentary Box -->
      <div class="stmt-section-title">1. Executive Summary &amp; Accountant's Commentary</div>
      <div style="background: var(--page-bg); border-left: 4px solid var(--green); padding: 14px 16px; border-radius: 8px; margin-bottom: 22px; white-space: pre-line; font-size: 13.5px; line-height: 1.55;">${esc(defaultCommentary)}</div>

      <!-- 3. Summarized Profit & Loss -->
      <div class="stmt-section-title">2. Summarized Profit &amp; Loss (${esc(pack.start_date)} to ${esc(pack.end_date)})</div>
      <div class="stmt-row"><span>Total Operating Revenue</span><span class="num font-semibold">${fmtMoney(pnl.total_revenue || 0, curr)}</span></div>
      <div class="stmt-row"><span>Less: Cost of Goods Sold</span><span class="num">${fmtMoney(pnl.total_cogs || 0, curr)}</span></div>
      <div class="stmt-subtotal stmt-gross-profit"><span>Gross Profit (${pnl.gross_margin_pct || 0}%)</span><span class="num">${fmtMoney(pnl.gross_profit || 0, curr)}</span></div>
      <div class="stmt-row"><span>Less: Operating Expenses</span><span class="num">${fmtMoney(pnl.total_operating_expenses || 0, curr)}</span></div>
      <div class="stmt-grandtotal" style="margin-bottom: 24px;"><span>Net Income (${pnl.net_margin_pct || 0}%)</span><span class="num">${fmtMoney(pnl.net_income || 0, curr)}</span></div>

      <!-- 4. Summarized Balance Sheet & Cash Flow -->
      <div class="stmt-section-title">3. Balance Sheet &amp; Cash Flow Position (As of ${esc(pack.end_date)})</div>
      <div class="stmt-row"><span>Total Assets</span><span class="num font-semibold">${fmtMoney(bs.total_assets || 0, curr)}</span></div>
      <div class="stmt-row"><span>Total Liabilities</span><span class="num">${fmtMoney(bs.total_liabilities || 0, curr)}</span></div>
      <div class="stmt-row"><span>Total Equity (including Retained Earnings)</span><span class="num">${fmtMoney(bs.total_equity || 0, curr)}</span></div>
      <div class="stmt-subtotal"><span>Net Cash from Operating Activities</span><span class="num">${fmtMoney(netOperatingCash, curr)}</span></div>
      <div class="stmt-subtotal"><span>Ending Cash &amp; Bank Balances</span><span class="num font-semibold">${fmtMoney(cf.ending_cash || 0, curr)}</span></div>
    </div>
  `;
}

async function saveManagementPackNotes() {
  const el = document.getElementById("mgmt-pack-notes");
  if (!el) return;
  try {
    await apiPost("/api/clients/management-notes", {
      client_id: state.activeClientId,
      notes: el.value,
    });
    showToast("Saved executive commentary to client management pack.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

