// ============================================================================
// 14. ZRA TAX (VAT 16%, TOT 4%, WHT 15%) & ZAMBIAN PAYROLL (PAYE, NAPSA, NHIMA)
// ============================================================================

function switchTaxPayrollTab(tab) {
  state.taxPayrollTab = tab;
  renderCurrentView();
}

async function renderTaxPayroll(container) {
  if (state.taxPayrollTab === "rates") {
    const statData = await apiGet("/api/statutory/rates");
    const rates = statData.rates || [];
    const brackets = statData.brackets || [];
    const profile = statData.client_profile || {};
    const curr = (state.activeClient && state.activeClient.currency) || "ZMW";

    const activeRates = rates.filter((r) => r.is_enacted === 1);
    const stagedRates = rates.filter((r) => r.is_enacted === 0);
    const activeBrackets = brackets.filter((b) => b.is_enacted === 1);
    const stagedBrackets = brackets.filter((b) => b.is_enacted === 0);

    const stagedHtml = (stagedRates.length || stagedBrackets.length)
      ? `
        <div class="card" style="margin-bottom:20px; border-left:4px solid #8B5CF6;">
          <div class="card-header">
            <div>
              <div class="card-title">Staged Budget Proposals (Draft / Not Yet Enacted)</div>
              <div class="card-subtitle">Proposed tax rates and PAYE bands awaiting enactment. Toggle on once enacted into law by Parliament.</div>
            </div>
            <span class="badge badge-purple">Staged Proposals</span>
          </div>
          <div class="table-scroll">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Type</th>
                  <th>Tax Code / Band</th>
                  <th class="num">Proposed Rate</th>
                  <th>Effective Date</th>
                  <th>Due Day / Bounds</th>
                  <th>Status</th>
                  <th class="num">Action</th>
                </tr>
              </thead>
              <tbody>
                ${stagedRates.map(r => `
                  <tr>
                    <td><strong>Statutory Rate</strong></td>
                    <td><code>${esc(r.tax_code)}</code></td>
                    <td class="num font-semibold">${(r.rate * 100).toFixed(2)}%</td>
                    <td>${esc(r.effective_from)}</td>
                    <td>Due Day: ${r.filing_due_day}th</td>
                    <td><span class="badge badge-purple">Staged (Inactive)</span></td>
                    <td class="num">
                      <button type="button" class="btn btn-sm btn-primary" onclick="toggleStatutoryRate(${r.id})">Enact Proposal</button>
                    </td>
                  </tr>
                `).join("")}
                ${stagedBrackets.map(b => `
                  <tr>
                    <td><strong>PAYE Band</strong></td>
                    <td><code>Band ${b.band_order}</code></td>
                    <td class="num font-semibold">${(b.rate * 100).toFixed(2)}%</td>
                    <td>${esc(b.effective_from)}</td>
                    <td>K${Number(b.lower_bound).toLocaleString()}${b.upper_bound ? ' – K' + Number(b.upper_bound).toLocaleString() : ' and above'}</td>
                    <td><span class="badge badge-purple">Staged (Inactive)</span></td>
                    <td class="num">
                      <button type="button" class="btn btn-sm btn-primary" onclick="togglePayeBracket(${b.id})">Enact Band</button>
                    </td>
                  </tr>
                `).join("")}
              </tbody>
            </table>
          </div>
        </div>
      `
      : "";

    const activeRatesHtml = activeRates.map(r => `
      <tr>
        <td><code>${esc(r.tax_code)}</code></td>
        <td class="num font-semibold">${(r.rate * 100).toFixed(2)}%</td>
        <td>${r.filing_due_day}th of next month</td>
        <td>${esc(r.effective_from)}${r.effective_to ? ' to ' + esc(r.effective_to) : ' onwards'}</td>
        <td>${r.monthly_cap_zmw ? 'Cap: K' + Number(r.monthly_cap_zmw).toLocaleString() : (r.annual_threshold_min ? 'Min: K' + Number(r.annual_threshold_min).toLocaleString() : '—')}</td>
        <td><span class="badge badge-green">Enacted (Active)</span></td>
        <td class="num">
          <div style="display:inline-flex; gap:6px;">
            <button type="button" class="btn btn-sm btn-secondary" onclick='openStatutoryRateModal(${JSON.stringify(r)})'>Edit</button>
            <button type="button" class="btn btn-sm btn-secondary" onclick="toggleStatutoryRate(${r.id})">Stage</button>
          </div>
        </td>
      </tr>
    `).join("");

    const activeBracketsHtml = activeBrackets.map(b => `
      <tr>
        <td><strong>Band ${b.band_order}</strong></td>
        <td>K${Number(b.lower_bound).toLocaleString()}${b.upper_bound ? ' – K' + Number(b.upper_bound).toLocaleString() : ' and above'}</td>
        <td class="num font-semibold">${(b.rate * 100).toFixed(1)}%</td>
        <td>${esc(b.effective_from)}</td>
        <td><span class="badge badge-green">Enacted</span></td>
        <td class="num">
          <button type="button" class="btn btn-sm btn-secondary" onclick='openPayeBracketModal(${JSON.stringify(b)})'>Edit</button>
        </td>
      </tr>
    `).join("");

    container.innerHTML = `
      <div class="toolbar no-print" style="margin-bottom:0;">
        <div class="tab-pills" role="tablist">
          <button type="button" class="tab-pill" onclick="switchTaxPayrollTab('tax')">Tax Summary</button>
          <button type="button" class="tab-pill" onclick="switchTaxPayrollTab('payroll')">Payroll &amp; Advances</button>
          <button type="button" class="tab-pill active" onclick="switchTaxPayrollTab('rates')">Statutory Rates</button>
        </div>
      </div>

      <!-- Client Tax Classification Card -->
      <div class="card" style="margin-bottom:20px;">
        <div class="card-header">
          <div>
            <div class="card-title">Client Tax Classification &amp; ZRA Settings</div>
            <div class="card-subtitle">Configures industry exclusions (TOT legal exemption), entity structure, and Rent WHT agent appointment</div>
          </div>
          <button type="button" class="btn btn-primary btn-sm" onclick='openClientTaxProfileModal(${JSON.stringify(profile)})'>Edit Classification</button>
        </div>
        <div class="card-body">
          <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap:16px;">
            <div class="kpi-card" style="background:var(--page-bg); border:1px solid var(--border-row);">
              <div class="kpi-label">Industry Sector</div>
              <div style="font-size:15px; font-weight:600; color:var(--text);">${esc(profile.industry || "Professional Services")}</div>
              <div style="margin-top:6px;">
                ${(profile.industry || "").toLowerCase().includes("legal") || (profile.industry || "").toLowerCase().includes("professional")
                  ? '<span class="badge badge-orange">TOT Excluded (Legal/Prof)</span>'
                  : '<span class="badge badge-green">Standard</span>'}
              </div>
            </div>
            <div class="kpi-card" style="background:var(--page-bg); border:1px solid var(--border-row);">
              <div class="kpi-label">Legal Entity Structure</div>
              <div style="font-size:15px; font-weight:600; color:var(--text);">${esc(profile.entity_type || "Limited Company")}</div>
              <div style="margin-top:6px;">
                ${(profile.entity_type || "").toLowerCase().includes("partnership")
                  ? '<span class="badge badge-orange">Partnership (TOT Excluded)</span>'
                  : '<span class="badge badge-green">Corporate Entity</span>'}
              </div>
            </div>
            <div class="kpi-card" style="background:var(--page-bg); border:1px solid var(--border-row);">
              <div class="kpi-label">Annual Turnover (SDL Exemption)</div>
              <div style="font-size:15px; font-weight:600; color:var(--text);">${fmtMoney(profile.annual_turnover || 0, curr)}</div>
              <div style="margin-top:6px;">
                ${(profile.annual_turnover || 0) < 800000
                  ? '<span class="badge badge-blue">SDL Exempt (&lt; K800k)</span>'
                  : '<span class="badge badge-green">SDL Liable (0.5%)</span>'}
              </div>
            </div>
            <div class="kpi-card" style="background:var(--page-bg); border:1px solid var(--border-row);">
              <div class="kpi-label">Eligible for Turnover Tax (TOT)</div>
              <div style="font-size:15px; font-weight:600; color:var(--text);">${profile.eligible_for_tot ? "Yes (TOT Enabled)" : "No (Excluded / Off)"}</div>
              <div style="margin-top:6px;">
                ${profile.eligible_for_tot
                  ? '<span class="badge badge-green">TOT Active on Worksheet</span>'
                  : '<span class="badge badge-orange">TOT Disabled</span>'}
              </div>
            </div>
            <div class="kpi-card" style="background:var(--page-bg); border:1px solid var(--border-row);">
              <div class="kpi-label">Appointed Rent WHT Agent</div>
              <div style="font-size:15px; font-weight:600; color:var(--text);">${profile.is_appointed_rent_wht_agent ? "Yes" : "No"}</div>
              <div style="margin-top:6px;">
                ${profile.is_appointed_rent_wht_agent
                  ? '<span class="badge badge-green">Appointed (Auto-WHT on Rent)</span>'
                  : '<span class="badge badge-gray">Not Appointed (No Auto-WHT)</span>'}
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- Per-Client WHT Account Category Mappings Card -->
      <div class="card" style="margin-bottom:20px;">
        <div class="card-header">
          <div>
            <div class="card-title">Withholding Tax (WHT) Account Category Mappings</div>
            <div class="card-subtitle">Maps expense accounts to their specific ZRA WHT category (rates are pulled from Firm Settings &gt; Statutory Rates)</div>
          </div>
          <button type="button" class="btn btn-secondary btn-sm" onclick="openFirmStatutoryRatesSettings()">Open Firm Statutory Rates</button>
        </div>
        <div class="card-body" style="border-bottom:1px solid var(--border-row); display:flex; gap:12px; align-items:flex-end; flex-wrap:wrap;">
          <div class="form-field form-field-account" style="flex:1.4; min-width:300px;">
            <label for="wht-map-account">Expense Account</label>
            ${renderAccountCombobox({
              id: "wht-map-account",
              filterTypes: ["Expense"],
              placeholder: "— Select Expense Account —",
              ariaLabel: "Expense Account for WHT Mapping"
            })}
          </div>
          <div class="form-field" style="flex:1.2; min-width:260px;">
            <label for="wht-map-category">WHT Category</label>
            <select id="wht-map-category" class="form-select">
              <option value="resident_management_consultancy">Resident Management / Consultancy (15%)</option>
              <option value="rent">Rent &amp; Property Lease (10% — Agent only)</option>
              <option value="resident_contractors">Resident Contractors (0%)</option>
              <option value="non_resident_contractors">Non-Resident Contractors (20%)</option>
              <option value="non_resident_management_consultancy">Non-Resident Management / Consultancy (20%)</option>
            </select>
          </div>
          <div>
            <button type="button" class="btn btn-primary" onclick="saveWhtAccountMapping()">Save Mapping</button>
          </div>
        </div>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>Account</th>
                <th>WHT Category</th>
                <th class="num">Action</th>
              </tr>
            </thead>
            <tbody>
              ${(statData.wht_mappings || []).length
                ? (statData.wht_mappings || []).map((m) => `
                    <tr>
                      <td><strong>${esc(m.account_code)} — ${esc(m.account_name)}</strong></td>
                      <td><code>${esc(m.wht_category)}</code></td>
                      <td class="num">
                        <button type="button" class="btn btn-sm btn-secondary" onclick="removeWhtAccountMapping(${m.account_id})">Remove</button>
                      </td>
                    </tr>
                  `).join("")
                : `<tr><td colspan="3" style="text-align:center; padding:18px; color:var(--text-muted);">No WHT account mappings configured yet.</td></tr>`
              }
            </tbody>
          </table>
        </div>
      </div>

      <!-- Shared Firm Statutory Rates Summary (canonical firm.db) -->
      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Active Firm-Level Zambian Statutory Rates (Shared Across All Clients)</div>
            <div class="card-subtitle">All PAYE, NAPSA, NHIMA, SDL, VAT, TOT, and WHT calculations read from the canonical versioned table in Settings &gt; Statutory Rates</div>
          </div>
          <button type="button" class="btn btn-primary btn-sm" onclick="openFirmStatutoryRatesSettings()">Manage in Settings &gt; Statutory Rates</button>
        </div>
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>Tax Code</th>
                <th>Parameter</th>
                <th class="num">Value</th>
                <th>Effective Range</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              ${((statData.firm_statutory && statData.firm_statutory.rates) || []).map((r) => `
                <tr>
                  <td><strong>${esc(r.tax_code)}</strong></td>
                  <td><code>${esc(r.parameter)}</code></td>
                  <td class="num font-semibold">${esc(formatStatutoryParamValue(r.value, r.unit))}</td>
                  <td>${esc(r.effective_from)} → ${esc(r.effective_to || "Onwards")}</td>
                  <td>${renderStatutoryStatusChip(r.status)}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </div>
    `;
    return;
  }

  const qs = new URLSearchParams({
    start_date: state.reportStartDate,
    end_date: state.reportEndDate,
  });
  const [taxData, advData, empData, runsData] = await Promise.all([
    apiGet(`/api/tax/summary?${qs.toString()}`),
    apiGet("/api/payroll/advances").catch(() => ({ advances: [], total_outstanding: 0 })),
    apiGet("/api/employees").catch(() => ({ employees: [] })),
    apiGet("/api/payroll/runs").catch(() => ({ runs: [] })),
  ]);

  const advances = advData.advances || [];
  const totalAdvOutstanding = Number(advData.total_outstanding || 0);
  const persistedEmployees = empData.employees || [];
  const payrollRuns = runsData.runs || [];
  const activeClientId = (state.activeClient && state.activeClient.id) || "";

  // Sync payroll working schedule from persisted employees on client switch or when persisted staff exist
  if (state.payrollEmployeesClientId !== activeClientId) {
    state.payrollEmployeesClientId = activeClientId;
    state.payrollAdvancesSynced = false;
    if (persistedEmployees.length > 0) {
      state.payrollEmployees = persistedEmployees.map((e) => ({
        id: e.id,
        name: e.full_name,
        role: e.role || "Staff",
        nrc_number: e.nrc_number || "",
        tpin: e.tpin || "",
        napsa_number: e.napsa_number || "",
        nhima_number: e.nhima_number || "",
        basic_pay: Number(e.basic_pay || 0),
        allowances: Number(e.allowances || 0),
        advance_deduction: 0,
      }));
    }
  }

  // Auto-populate advance_deduction from active staff advances if not manually overridden
  if (!state.payrollAdvancesSynced && advances.length > 0) {
    for (const emp of state.payrollEmployees || []) {
      const activeForEmp = advances.filter(
        (a) => a.status === "active" && String(a.employee_name || "").toLowerCase() === String(emp.name || "").toLowerCase()
      );
      if (activeForEmp.length > 0) {
        const suggestedDed = activeForEmp.reduce(
          (sum, a) => sum + Math.min(Number(a.monthly_deduction || a.balance_remaining || 0), Number(a.balance_remaining || 0)),
          0
        );
        emp.advance_deduction = Number(suggestedDed.toFixed(2));
      }
    }
    state.payrollAdvancesSynced = true;
  }

  const payrollCalc = await apiPost("/api/payroll/calculate", {
    employees: state.payrollEmployees || [],
    pay_date: state.payrollPayDate || new Date().toISOString().slice(0, 10),
  });

  const curr = (state.activeClient && state.activeClient.currency) || "ZMW";
  const vat = taxData.vat || {};
  const tot = taxData.turnover_tax || {};
  const wht = taxData.withholding_tax || {};
  const pRows = payrollCalc.employees || [];
  const pTotals = payrollCalc.totals || {};

  if (!state.payrollBankAccountId && state.bankAccounts.length > 0) {
    state.payrollBankAccountId = String(state.bankAccounts[0].id);
  }

  const vatRateLabel = vat.rate_pct != null ? `${vat.rate_pct}%` : "—";
  const totRateLabel = tot.rate_pct != null ? `${tot.rate_pct}%` : "—";
  const totVerifyChip = tot.status === "needs_verification" ? ` <span class="chip chip-orange" style="font-size:10.5px; padding:1px 6px;" title="${esc(tot.source_note || "Verify against official ZRA circular")}">Verify</span>` : "";
  const whtCats = wht.rates_by_category || {};
  const whtCatOrder = [
    ["resident_management_consultancy", "Resident Mgmt / Consultancy"],
    ["rent", "Rent & Property Lease"],
    ["resident_contractors", "Resident Contractors"],
    ["non_resident_contractors", "Non-Resident Contractors"],
    ["non_resident_management_consultancy", "Non-Resident Mgmt / Consultancy"],
  ];
  const whtAmountByCat = {};
  for (const b of wht.breakdown || []) {
    const key = b.wht_category || b.category || "";
    whtAmountByCat[key] = (whtAmountByCat[key] || 0) + Number(b.wht_amount || 0);
  }
  const whtCatRowsHtml = whtCatOrder
    .map(([key, fallbackLabel]) => {
      const info = whtCats[key] || {};
      const ratePct = info.rate != null ? `${(Number(info.rate) * 100).toFixed(1).replace(/\.0$/, "")}%` : "—";
      const verifyTag = info.status === "needs_verification" ? ` <span class="chip chip-orange" style="font-size:10px; padding:1px 6px;" title="${esc(info.source_note || "Verify with ZRA")}">Verify</span>` : "";
      const amt = whtAmountByCat[key] || 0;
      return `
        <tr>
          <td style="white-space:normal; word-break:break-word;">${esc(info.label || fallbackLabel)}${verifyTag}</td>
          <td class="num">${esc(ratePct)}</td>
          <td class="num font-semibold">${fmtMoney(amt, curr)}</td>
        </tr>
      `;
    })
    .join("");

  container.innerHTML = `
    <!-- Sub-navigation tabs (compact so all 3 fit on one row at 1024px) + Single-row Date Filter -->
    <div class="toolbar no-print">
      <div class="tab-pills" role="tablist">
        <button type="button" class="tab-pill ${state.taxPayrollTab === "tax" || !state.taxPayrollTab ? "active" : ""}" onclick="switchTaxPayrollTab('tax')">
          Tax Summary
        </button>
        <button type="button" class="tab-pill ${state.taxPayrollTab === "payroll" ? "active" : ""}" onclick="switchTaxPayrollTab('payroll')">
          Payroll &amp; Advances
        </button>
        <button type="button" class="tab-pill ${state.taxPayrollTab === "rates" ? "active" : ""}" onclick="switchTaxPayrollTab('rates')">
          Statutory Rates
        </button>
      </div>
      ${
        state.taxPayrollTab !== "payroll" && state.taxPayrollTab !== "rates"
          ? `
        <div class="date-filter-row">
          <div class="date-filter-pair">
            <label for="zra-start">From</label>
            <input type="date" id="zra-start" class="form-input" value="${esc(state.reportStartDate)}" onchange="state.reportStartDate=this.value; renderCurrentView();" />
          </div>
          <div class="date-filter-pair">
            <label for="zra-end">To</label>
            <input type="date" id="zra-end" class="form-input" value="${esc(state.reportEndDate)}" onchange="state.reportEndDate=this.value; renderCurrentView();" />
          </div>
          <div style="display:inline-flex; gap:6px;">
            <button type="button" class="btn btn-sm btn-secondary" onclick="applyQuickDatePreset('ytd')">Year to date</button>
            <button type="button" class="btn btn-sm btn-secondary" onclick="applyQuickDatePreset('this_month')">This month</button>
            <button type="button" class="btn btn-sm btn-secondary" onclick="applyQuickDatePreset('last_month')">Last month</button>
          </div>
        </div>
      `
          : ""
      }
    </div>

    ${
      state.taxPayrollTab !== "payroll"
        ? `
      <!-- TAB 1: ZRA TAX RETURN SUMMARY -->
      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">Output VAT (${esc(vatRateLabel)} on Sales)</div>
          <div class="kpi-value">${fmtMoney(vat.output_vat || 0, curr)}</div>
          <div><span class="chip chip-blue">Taxable Sales: ${fmtMoney(vat.taxable_sales || 0, curr)}</span></div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Input VAT (${esc(vatRateLabel)} Claimable)</div>
          <div class="kpi-value">${fmtMoney(vat.input_vat || 0, curr)}</div>
          <div><span class="chip chip-green">Taxable Inputs: ${fmtMoney(vat.taxable_purchases || 0, curr)}</span></div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Net ZRA VAT Payable</div>
          <div class="kpi-value">${fmtMoney(vat.net_vat_payable || 0, curr)}</div>
          <div>
            <span class="chip ${(vat.net_vat_payable || 0) > 0 ? "chip-orange" : "chip-green"}">
              ${(vat.net_vat_payable || 0) > 0 ? `Due by ${vat.filing_due_day || 18}th of next month` : "Net VAT Credit"}
            </span>
          </div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label" style="display:flex; align-items:center; gap:6px; flex-wrap:wrap;">
            <span>Turnover Tax (${esc(totRateLabel)})</span>${totVerifyChip}
            ${!tot.is_eligible ? `<span title="${esc(tot.exclusion_reason || "Not eligible for Turnover Tax")}" style="cursor:help; color:var(--text-muted);" aria-label="Turnover tax eligibility info">ⓘ</span>` : ""}
          </div>
          <div class="kpi-value" style="${!tot.is_eligible ? "font-size:15px; font-weight:500; color:var(--text-muted); white-space:normal;" : ""}">
            ${tot.is_eligible ? fmtMoney(tot.tax_payable || 0, curr) : "Not applicable for this client"}
          </div>
          <div><span class="chip chip-orange">WHT: ${fmtMoney(wht.wht_payable || 0, curr)}</span></div>
        </div>
      </div>

      ${
        !tot.is_eligible
          ? `<div style="font-size:12.5px; color:var(--text-muted); padding:0 4px;">ⓘ Turnover Tax is disabled for this client (${esc(tot.exclusion_reason || "excluded by client tax profile")}).</div>`
          : ""
      }

      <div class="dashboard-split">
        <!-- VAT & Turnover Tax Schedule -->
        <div class="card">
          <div class="card-header">
            <div>
              <div class="card-title">ZRA VAT (${esc(vatRateLabel)}) &amp; Turnover Tax (${esc(totRateLabel)}) Worksheet${totVerifyChip}</div>
              <div class="card-subtitle">Period: ${esc(taxData.start_date)} to ${esc(taxData.end_date)}</div>
            </div>
            <span class="chip chip-green">ZRA Effective Rules</span>
          </div>
          <div class="card-body">
            <div class="my-firm-stat-row">
              <span class="my-firm-stat-label">Gross Revenue / Turnover</span>
              <span class="my-firm-stat-val">${fmtMoney(taxData.gross_revenue || 0, curr)}</span>
            </div>
            <div class="my-firm-stat-row">
              <span class="my-firm-stat-label">Standard Output VAT (${esc(vatRateLabel)})</span>
              <span class="my-firm-stat-val">${fmtMoney(vat.output_vat || 0, curr)}</span>
            </div>
            <div class="my-firm-stat-row">
              <span class="my-firm-stat-label">Less: Claimable Input VAT (${esc(vatRateLabel)})</span>
              <span class="my-firm-stat-val">${fmtMoney(vat.input_vat || 0, curr)}</span>
            </div>
            <div class="my-firm-stat-row" style="font-weight:700;">
              <span>Estimated Net VAT Payable / (Refundable)</span>
              <span class="my-firm-stat-val">${fmtMoney(vat.net_vat_payable || 0, curr)}</span>
            </div>
            <div style="margin-top:12px; padding:12px 14px; background:var(--page-bg); border:1px solid var(--border-row); border-radius:8px;">
              <div style="font-size:12px; font-weight:700; color:var(--text); margin-bottom:6px;">
                Posted VAT Control Account (2200) — Actual Ledger Entries
              </div>
              <div class="my-firm-stat-row" style="padding:3px 0;">
                <span class="my-firm-stat-label">Posted Output VAT (Cr 2200)</span>
                <span class="my-firm-stat-val">${fmtMoney(vat.posted_output_vat || 0, curr)}</span>
              </div>
              <div class="my-firm-stat-row" style="padding:3px 0;">
                <span class="my-firm-stat-label">Posted Input VAT (Dr 2200)</span>
                <span class="my-firm-stat-val">${fmtMoney(vat.posted_input_vat || 0, curr)}</span>
              </div>
              <div class="my-firm-stat-row" style="padding:3px 0; font-weight:700;">
                <span>Net Posted VAT Control Balance</span>
                <span class="my-firm-stat-val">${fmtMoney(vat.posted_net_vat_payable || 0, curr)}</span>
              </div>
            </div>
            <div class="my-firm-stat-row" style="margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--border);">
              <span class="my-firm-stat-label">Alternative: Turnover Tax (${esc(totRateLabel)} on Gross Turnover)</span>
              <span class="my-firm-stat-val">${tot.is_eligible ? fmtMoney(tot.tax_payable || 0, curr) : "Not applicable"}</span>
            </div>
          </div>
        </div>

        <!-- Withholding Tax Schedule (Category / Rate / Amount table reading directly from statutory rates) -->
        <div class="card">
          <div class="card-header">
            <div>
              <div class="card-title">Withholding Tax (WHT) Schedule</div>
              <div class="card-subtitle">Rates by category from effective-dated statutory table</div>
            </div>
            <span class="chip chip-orange">Due ${wht.filing_due_day || 14}th of next month</span>
          </div>
          <div class="table-wrap">
            <table style="min-width:0;">
              <thead>
                <tr>
                  <th>Category</th>
                  <th class="num">Rate</th>
                  <th class="num">Amount</th>
                </tr>
              </thead>
              <tbody>
                ${whtCatRowsHtml}
              </tbody>
              <tfoot>
                <tr class="table-total-row">
                  <td colspan="2">Total Estimated WHT</td>
                  <td class="num">${fmtMoney(wht.wht_payable || 0, curr)}</td>
                </tr>
              </tfoot>
            </table>
          </div>
          ${
            wht.unwithheld_resident_rent > 0
              ? `
            <div style="padding:12px 16px; border-top:1px solid var(--border-row); font-size:12px; color:var(--text-muted); background:var(--page-bg); line-height:1.45;">
              ⓘ Resident rent payments totaling <strong>${fmtMoney(wht.unwithheld_resident_rent, curr)}</strong> were not subjected to WHT (client not appointed as Rent WHT agent).
            </div>
          `
              : ""
          }
        </div>
      </div>

      <!-- Posted WHT Payable (2250) — ZRA Supplier WHT Return Schedule -->
      <div class="card" style="margin-top:20px;">
        <div class="card-header">
          <div>
            <div class="card-title">ZRA Withholding Tax Return Schedule — Posted WHT Payable (Account 2250)</div>
            <div class="card-subtitle">Actual WHT deducted on vendor bills during ${esc(taxData.start_date)} to ${esc(taxData.end_date)} by Supplier TPIN</div>
          </div>
          <span class="chip ${(wht.posted_wht_payable || 0) > 0 ? "chip-orange" : "chip-green"}">
            Posted WHT Payable (2250): ${fmtMoney(wht.posted_wht_payable || 0, curr)}
          </span>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Date</th>
                <th>Bill #</th>
                <th>Supplier / Vendor</th>
                <th>Vendor TPIN</th>
                <th>WHT Category</th>
                <th class="num">Gross Amount</th>
                <th class="num">WHT Deducted</th>
                <th class="num">Net AP Payable</th>
              </tr>
            </thead>
            <tbody>
              ${
                (wht.supplier_schedule || []).length === 0
                  ? `<tr><td colspan="8" style="text-align:center; padding:20px; color:var(--text-muted);">No bills with WHT deducted in this period. Select a WHT category when recording a vendor bill to populate the ZRA WHT Return Schedule.</td></tr>`
                  : (wht.supplier_schedule || [])
                      .map(
                        (s) => `
                    <tr>
                      <td>${esc(s.issue_date)}</td>
                      <td><strong>${esc(s.bill_number)}</strong></td>
                      <td>${esc(s.vendor_name)}</td>
                      <td><code>${esc(s.vendor_tpin || "—")}</code></td>
                      <td><span class="badge badge-orange">${esc(s.wht_categories)}</span></td>
                      <td class="num">${fmtMoney(s.gross_amount, curr)}</td>
                      <td class="num font-semibold">${fmtMoney(s.wht_amount, curr)}</td>
                      <td class="num">${fmtMoney(s.net_payable, curr)}</td>
                    </tr>
                  `
                      )
                      .join("")
              }
            </tbody>
          </table>
        </div>
      </div>
    `
        : `
      <!-- TAB 2: ZAMBIAN PAYROLL, STATUTORY DEDUCTIONS & SALARY ADVANCE RECOVERY -->
      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">Total Gross Payroll</div>
          <div class="kpi-value">${fmtMoney(pTotals.gross_pay || 0, curr)}</div>
          <div><span class="chip chip-blue">${pRows.length} employees</span></div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">PAYE + NAPSA + NHIMA + SDL</div>
          <div class="kpi-value">${fmtMoney((pTotals.paye || 0) + (pTotals.napsa_employee || 0) + (pTotals.nhima_employee || 0) + (pTotals.sdl_employer || 0), curr)}</div>
          <div><span class="chip chip-orange">PAYE: ${fmtMoney(pTotals.paye || 0, curr)} · SDL: ${fmtMoney(pTotals.sdl_employer || 0, curr)}</span></div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Salary Advances Recovered</div>
          <div class="kpi-value">${fmtMoney(pTotals.advance_deduction || 0, curr)}</div>
          <div>
            <span class="chip ${totalAdvOutstanding > 0 ? "chip-orange" : "chip-green"}">
              Outstanding Balance: ${fmtMoney(totalAdvOutstanding, curr)}
            </span>
          </div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Net Take-Home Pay</div>
          <div class="kpi-value amount-positive">${fmtMoney(pTotals.net_pay || 0, curr)}</div>
          <div><span class="chip chip-green">Employer Cost: ${fmtMoney(pTotals.total_employer_cost || 0, curr)}</span></div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">Monthly Payroll Schedule &amp; One-Click Ledger Posting</div>
            <div class="card-subtitle">Computes ZRA PAYE bands (K5,100 tax-free), NAPSA (5%+5%), NHIMA (1%+1%), SDL (0.5%), and deducts Staff Advances (1350)</div>
          </div>
          <div style="display:flex; gap:8px;">
            <button type="button" class="btn btn-secondary btn-sm" onclick="syncAdvancesIntoPayroll()">Auto-Fill Advance Deductions</button>
            <button type="button" class="btn btn-secondary btn-sm" onclick="addPayrollEmployeeRow()">+ Add Employee Row</button>
          </div>
        </div>

        <div class="card-body" style="border-bottom: 1px solid var(--border-row);">
          <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; align-items: end;">
            <div class="form-field">
              <label for="pay-run-date">Payroll Date</label>
              <input type="date" id="pay-run-date" class="form-input" value="${esc(state.payrollPayDate)}" onchange="state.payrollPayDate=this.value" />
            </div>
            <div class="form-field form-field-account" style="min-width: 0;">
              <label for="pay-bank-account" class="required">Pay Net Salaries From Account</label>
              ${renderAccountCombobox({
                id: "pay-bank-account",
                value: state.payrollBankAccountId,
                filterTypes: ["Bank"],
                placeholder: "— Select Bank Account —",
                required: true,
                onChangeAttr: "state.payrollBankAccountId=this.value",
                ariaLabel: "Pay Net Salaries From Account"
              })}
            </div>
            <div class="form-field">
              <label for="pay-ref-input">Payroll Reference</label>
              <input type="text" id="pay-ref-input" class="form-input" placeholder="e.g. PAY-2026-11" value="${esc(state.payrollReference)}" oninput="state.payrollReference=this.value" />
            </div>
            <div>
              <button type="button" class="btn btn-primary" style="width:100%;" onclick="postMonthlyPayrollJournal()">Post Balanced Payroll Journal</button>
            </div>
          </div>
        </div>

        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Employee Name</th>
                <th>Role / Title</th>
                <th class="num">Basic Pay</th>
                <th class="num">Allowances</th>
                <th class="num">Gross Pay</th>
                <th class="num">NAPSA (5%)</th>
                <th class="num">NHIMA (1%)</th>
                <th class="num">SDL (0.5%)</th>
                <th class="num">ZRA PAYE</th>
                <th class="num">Advance Ded.</th>
                <th class="num">Net Pay</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              ${(state.payrollEmployees || [])
                .map((emp, idx) => {
                  const calcRow = pRows[idx] || {
                    gross_pay: 0,
                    napsa_employee: 0,
                    nhima_employee: 0,
                    sdl_employer: 0,
                    paye: 0,
                    advance_deduction: 0,
                    net_pay: 0,
                  };
                  return `
                  <tr>
                    <td>
                      <input type="text" class="form-input" value="${esc(emp.name)}" aria-label="Employee name" onchange="updatePayrollEmployeeField(${idx}, 'name', this.value)" />
                    </td>
                    <td>
                      <input type="text" class="form-input" value="${esc(emp.role || "")}" aria-label="Employee role" onchange="updatePayrollEmployeeField(${idx}, 'role', this.value)" />
                    </td>
                    <td class="num">
                      <input type="number" step="0.01" class="form-input" style="text-align:right; width:110px;" value="${Number(emp.basic_pay || 0)}" aria-label="Basic pay" onchange="updatePayrollEmployeeField(${idx}, 'basic_pay', this.value)" />
                    </td>
                    <td class="num">
                      <input type="number" step="0.01" class="form-input" style="text-align:right; width:100px;" value="${Number(emp.allowances || 0)}" aria-label="Allowances" onchange="updatePayrollEmployeeField(${idx}, 'allowances', this.value)" />
                    </td>
                    <td class="num font-semibold">${fmtMoney(calcRow.gross_pay, curr)}</td>
                    <td class="num">${fmtMoney(calcRow.napsa_employee, curr)}</td>
                    <td class="num">${fmtMoney(calcRow.nhima_employee, curr)}</td>
                    <td class="num">${calcRow.sdl_employer > 0 ? fmtMoney(calcRow.sdl_employer, curr) : '<span style="color:var(--text-muted);font-size:11px;">Exempt</span>'}</td>
                    <td class="num">${fmtMoney(calcRow.paye, curr)}</td>
                    <td class="num">
                      <input type="number" step="0.01" min="0" class="form-input" style="text-align:right; width:105px;" value="${Number(emp.advance_deduction || 0)}" aria-label="Advance deduction" onchange="updatePayrollEmployeeField(${idx}, 'advance_deduction', this.value)" />
                    </td>
                    <td class="num font-semibold amount-positive">${fmtMoney(calcRow.net_pay, curr)}</td>
                    <td class="num">
                      <button type="button" class="btn-close" aria-label="Remove employee" onclick="removePayrollEmployeeRow(${idx})">×</button>
                    </td>
                  </tr>
                `;
                })
                .join("")}
            </tbody>
            <tfoot>
              <tr style="background: var(--page-bg); font-weight: 700;">
                <td colspan="2">Monthly Totals</td>
                <td class="num">${fmtMoney(pTotals.basic_pay || 0, curr)}</td>
                <td class="num">${fmtMoney(pTotals.allowances || 0, curr)}</td>
                <td class="num">${fmtMoney(pTotals.gross_pay || 0, curr)}</td>
                <td class="num">${fmtMoney(pTotals.napsa_employee || 0, curr)}</td>
                <td class="num">${fmtMoney(pTotals.nhima_employee || 0, curr)}</td>
                <td class="num">${pTotals.sdl_employer > 0 ? fmtMoney(pTotals.sdl_employer, curr) : '<span style="color:var(--text-muted);font-size:11px;">K 0.00 (Exempt)</span>'}</td>
                <td class="num">${fmtMoney(pTotals.paye || 0, curr)}</td>
                <td class="num">${fmtMoney(pTotals.advance_deduction || 0, curr)}</td>
                <td class="num amount-positive">${fmtMoney(pTotals.net_pay || 0, curr)}</td>
                <td></td>
              </tr>
            </tfoot>
          </table>
        </div>
      </div>

      <!-- Persisted Employee Directory (NRC, TPIN, NAPSA #, NHIMA #) -->
      <div class="card" style="margin-top:20px;">
        <div class="card-header">
          <div>
            <div class="card-title">Employee Directory (Persisted Statutory Register)</div>
            <div class="card-subtitle">Saved per-client employees with NRC, ZRA TPIN, NAPSA, and NHIMA numbers for monthly payroll runs and ZRA/NAPSA CSV schedules</div>
          </div>
          <span class="chip chip-blue">${persistedEmployees.length} active staff</span>
        </div>
        <div class="card-body" style="border-bottom: 1px solid var(--border-row);">
          <form onsubmit="submitNewEmployee(event)" style="display:grid; grid-template-columns: repeat(auto-fit, minmax(165px, 1fr)); gap: 12px; align-items: end;">
            <div class="form-field">
              <label for="emp-full-name">Full Name *</label>
              <input type="text" id="emp-full-name" class="form-input" required placeholder="e.g. Mutale Banda" />
            </div>
            <div class="form-field">
              <label for="emp-role">Role / Title</label>
              <input type="text" id="emp-role" class="form-input" placeholder="e.g. Associate" value="Staff" />
            </div>
            <div class="form-field">
              <label for="emp-nrc">NRC Number</label>
              <input type="text" id="emp-nrc" class="form-input" placeholder="123456/10/1" />
            </div>
            <div class="form-field">
              <label for="emp-tpin">ZRA TPIN</label>
              <input type="text" id="emp-tpin" class="form-input" placeholder="1001234567" />
            </div>
            <div class="form-field">
              <label for="emp-napsa">NAPSA #</label>
              <input type="text" id="emp-napsa" class="form-input" placeholder="NAPSA SSN" />
            </div>
            <div class="form-field">
              <label for="emp-nhima">NHIMA #</label>
              <input type="text" id="emp-nhima" class="form-input" placeholder="NHIMA ID" />
            </div>
            <div class="form-field">
              <label for="emp-basic">Basic Pay (${esc(curr)}) *</label>
              <input type="number" step="0.01" min="0" id="emp-basic" class="form-input" required placeholder="12000.00" />
            </div>
            <div class="form-field">
              <label for="emp-allow">Allowances (${esc(curr)})</label>
              <input type="number" step="0.01" min="0" id="emp-allow" class="form-input" value="0" />
            </div>
            <div>
              <button type="submit" class="btn btn-primary" style="width:100%;">+ Save Employee</button>
            </div>
          </form>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Employee</th>
                <th>NRC</th>
                <th>TPIN</th>
                <th>NAPSA #</th>
                <th>NHIMA #</th>
                <th class="num">Basic Pay</th>
                <th class="num">Allowances</th>
                <th class="num">Action</th>
              </tr>
            </thead>
            <tbody>
              ${
                persistedEmployees.length === 0
                  ? `<tr><td colspan="8" style="text-align:center; padding:18px; color:var(--text-muted);">No persisted employees yet. Add employees above to save them permanently to this client's database.</td></tr>`
                  : persistedEmployees
                      .map(
                        (e) => `
                    <tr>
                      <td><strong>${esc(e.full_name)}</strong><div style="font-size:11px; color:var(--text-muted);">${esc(e.role || "Staff")}</div></td>
                      <td><code>${esc(e.nrc_number || "—")}</code></td>
                      <td><code>${esc(e.tpin || "—")}</code></td>
                      <td><code>${esc(e.napsa_number || "—")}</code></td>
                      <td><code>${esc(e.nhima_number || "—")}</code></td>
                      <td class="num">${fmtMoney(e.basic_pay, curr)}</td>
                      <td class="num">${fmtMoney(e.allowances, curr)}</td>
                      <td class="num">
                        <button type="button" class="btn btn-sm btn-secondary" onclick="deactivateEmployeeRecord(${e.id})">Deactivate</button>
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

      <!-- Posted Payroll Runs History & ZRA/NAPSA CSV Export -->
      <div class="card" style="margin-top:20px;">
        <div class="card-header">
          <div>
            <div class="card-title">Posted Payroll Runs History &amp; ZRA / NAPSA Schedule Export</div>
            <div class="card-subtitle">Immutable monthly payroll runs persisted with per-employee PAYE, NAPSA, NHIMA, and SDL breakdowns</div>
          </div>
          <span class="chip chip-green">${payrollRuns.length} posted runs</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Pay Month</th>
                <th>Pay Date</th>
                <th>Reference</th>
                <th class="num">Staff</th>
                <th class="num">Gross Pay</th>
                <th class="num">PAYE</th>
                <th class="num">NAPSA (EE+ER)</th>
                <th class="num">NHIMA (EE+ER)</th>
                <th class="num">SDL</th>
                <th class="num">Net Pay</th>
                <th class="num">Schedule</th>
              </tr>
            </thead>
            <tbody>
              ${
                payrollRuns.length === 0
                  ? `<tr><td colspan="11" style="text-align:center; padding:20px; color:var(--text-muted);">No payroll runs posted yet. Click "Post Balanced Payroll Journal" above to record and persist a monthly run.</td></tr>`
                  : payrollRuns
                      .map(
                        (r) => `
                    <tr>
                      <td><strong>${esc(r.pay_month)}</strong></td>
                      <td>${esc(r.pay_date)}</td>
                      <td><code>${esc(r.reference || "JE-" + r.journal_entry_id)}</code></td>
                      <td class="num">${r.employee_count}</td>
                      <td class="num">${fmtMoney(r.total_gross, curr)}</td>
                      <td class="num">${fmtMoney(r.total_paye, curr)}</td>
                      <td class="num">${fmtMoney((r.total_napsa_ee || 0) + (r.total_napsa_er || 0), curr)}</td>
                      <td class="num">${fmtMoney((r.total_nhima_ee || 0) + (r.total_nhima_er || 0), curr)}</td>
                      <td class="num">${fmtMoney(r.total_sdl_er || 0, curr)}</td>
                      <td class="num font-semibold amount-positive">${fmtMoney(r.total_net, curr)}</td>
                      <td class="num">
                        <a href="/api/payroll/runs/export?run_id=${r.id}" class="btn btn-sm btn-secondary" download>Export CSV</a>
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

      <!-- Staff Salary Advances & Loan Recovery Register Card -->
      <div class="card" style="margin-top:20px;">
        <div class="card-header">
          <div>
            <div class="card-title">Staff Salary Advance Tracking &amp; Disbursement (Account 1350)</div>
            <div class="card-subtitle">Disburse employee salary advances from bank and automatically recover installments through monthly payroll</div>
          </div>
          <span class="chip ${totalAdvOutstanding > 0 ? "chip-orange" : "chip-green"}">
            ${totalAdvOutstanding > 0 ? `Active Advances: ${fmtMoney(totalAdvOutstanding, curr)}` : "No Active Advances"}
          </span>
        </div>
        <div class="card-body" style="border-bottom: 1px solid var(--border-row);">
          <form onsubmit="submitNewStaffAdvance(event)" style="display:grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 14px; align-items: end;">
            <div class="form-field">
              <label for="adv-emp-name">Employee Name *</label>
              <input type="text" id="adv-emp-name" class="form-input" required placeholder="e.g. Chanda Mulenga" list="payroll-emp-datalist" />
              <datalist id="payroll-emp-datalist">
                ${(state.payrollEmployees || []).map((e) => `<option value="${esc(e.name)}"></option>`).join("")}
              </datalist>
            </div>
            <div class="form-field">
              <label for="adv-date">Advance Date *</label>
              <input type="date" id="adv-date" class="form-input" required value="${new Date().toISOString().slice(0, 10)}" />
            </div>
            <div class="form-field">
              <label for="adv-amount">Advance Amount (${esc(curr)}) *</label>
              <input type="number" step="0.01" min="0.01" id="adv-amount" class="form-input" required placeholder="2000.00" />
            </div>
            <div class="form-field">
              <label for="adv-monthly-ded">Monthly Deduction (${esc(curr)})</label>
              <input type="number" step="0.01" min="0" id="adv-monthly-ded" class="form-input" placeholder="1000.00 (defaults to full)" />
            </div>
            <div class="form-field form-field-account" style="min-width: 280px; grid-column: span 2;">
              <label for="adv-bank-acc" class="required">Disburse From Bank</label>
              ${renderAccountCombobox({
                id: "adv-bank-acc",
                filterTypes: ["Bank"],
                placeholder: "— Select Bank Account —",
                required: true,
                ariaLabel: "Disburse From Bank"
              })}
            </div>
            <div class="form-field">
              <label for="adv-notes">Reason / Notes</label>
              <input type="text" id="adv-notes" class="form-input" placeholder="Mid-month salary advance" />
            </div>
            <div>
              <button type="submit" class="btn btn-primary" style="width:100%;">Disburse Advance</button>
            </div>
          </form>
        </div>

        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Date</th>
                <th>Employee Name</th>
                <th>Notes</th>
                <th class="num">Advance Amount</th>
                <th class="num">Monthly Deduction</th>
                <th class="num">Recovered</th>
                <th class="num">Balance Remaining</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              ${
                advances.length === 0
                  ? `<tr><td colspan="8" style="text-align:center; padding:24px; color:var(--text-muted);">No staff salary advances recorded yet. Use the form above to disburse an advance and track payroll deductions.</td></tr>`
                  : advances
                      .map(
                        (a) => `
                    <tr>
                      <td>${esc(a.advance_date)}</td>
                      <td class="font-semibold">${esc(a.employee_name)}</td>
                      <td class="text-muted">${esc(a.notes || "—")}</td>
                      <td class="num font-semibold">${fmtMoney(a.amount, curr)}</td>
                      <td class="num">${fmtMoney(a.monthly_deduction, curr)}</td>
                      <td class="num amount-positive">${fmtMoney(a.amount_recovered, curr)}</td>
                      <td class="num font-semibold">${fmtMoney(a.balance_remaining, curr)}</td>
                      <td>
                        <span class="chip ${a.status === "repaid" ? "chip-green" : "chip-orange"}">
                          ${a.status === "repaid" ? "Repaid" : "Active"}
                        </span>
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
    `
    }
  `;
}

function addPayrollEmployeeRow() {
  state.payrollEmployees.push({
    name: "New Employee",
    role: "Staff",
    basic_pay: 5500,
    allowances: 0,
    advance_deduction: 0,
  });
  renderCurrentView();
}

async function submitNewEmployee(e) {
  e.preventDefault();
  try {
    const fullName = document.getElementById("emp-full-name").value.trim();
    const role = document.getElementById("emp-role").value.trim() || "Staff";
    const nrc = document.getElementById("emp-nrc").value.trim();
    const tpin = document.getElementById("emp-tpin").value.trim();
    const napsa = document.getElementById("emp-napsa").value.trim();
    const nhima = document.getElementById("emp-nhima").value.trim();
    const basicPay = Number(document.getElementById("emp-basic").value || 0);
    const allowances = Number(document.getElementById("emp-allow").value || 0);
    await apiPost("/api/employees", {
      full_name: fullName,
      role,
      nrc_number: nrc,
      tpin,
      napsa_number: napsa,
      nhima_number: nhima,
      basic_pay: basicPay,
      allowances,
    });
    state.payrollEmployeesClientId = null; // trigger re-sync from persisted register
    showToast(`Saved employee ${fullName} to statutory register.`);
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function deactivateEmployeeRecord(empId) {
  if (!confirm("Deactivate this employee from the active payroll register?")) return;
  try {
    await apiDelete(`/api/employees/${empId}`);
    state.payrollEmployeesClientId = null;
    showToast("Employee deactivated.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

function removePayrollEmployeeRow(idx) {
  state.payrollEmployees.splice(idx, 1);
  renderCurrentView();
}

function updatePayrollEmployeeField(idx, field, val) {
  if (!state.payrollEmployees[idx]) return;
  if (field === "basic_pay" || field === "allowances" || field === "advance_deduction") {
    state.payrollEmployees[idx][field] = Number(val || 0);
  } else {
    state.payrollEmployees[idx][field] = val;
  }
  renderCurrentView();
}

async function syncAdvancesIntoPayroll() {
  state.payrollAdvancesSynced = false;
  await renderCurrentView();
  showToast("Synced active staff advance deductions into payroll schedule.");
}

async function submitNewStaffAdvance(e) {
  e.preventDefault();
  try {
    const empName = document.getElementById("adv-emp-name").value.trim();
    const advDate = document.getElementById("adv-date").value;
    const amount = Number(document.getElementById("adv-amount").value || 0);
    const monthlyDed = Number(document.getElementById("adv-monthly-ded").value || amount);
    const bankAccId = Number(document.getElementById("adv-bank-acc").value || 0);
    const notes = document.getElementById("adv-notes").value.trim();

    const res = await apiPost("/api/payroll/advances", {
      employee_name: empName,
      advance_date: advDate,
      amount,
      monthly_deduction: monthlyDed,
      bank_account_id: bankAccId,
      notes,
    });
    state.payrollAdvancesSynced = false;
    showToast(`Disbursed salary advance to ${empName} (Journal #${res.journal_entry_id}).`);
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function postMonthlyPayrollJournal() {
  const payDate = document.getElementById("pay-run-date")
    ? document.getElementById("pay-run-date").value
    : state.payrollPayDate;
  const bankAccId = document.getElementById("pay-bank-account")
    ? document.getElementById("pay-bank-account").value
    : state.payrollBankAccountId;
  const ref = document.getElementById("pay-ref-input")
    ? document.getElementById("pay-ref-input").value
    : state.payrollReference;

  if (!bankAccId) {
    showToast("Please select a Bank Account to pay net salaries from.", true);
    return;
  }
  try {
    const res = await apiPost("/api/payroll/post-journal", {
      pay_date: payDate,
      payment_account_id: Number(bankAccId),
      reference: ref,
      employees: state.payrollEmployees || [],
    });
    state.payrollAdvancesSynced = false;
    showToast(`Posted Payroll Journal Entry #${res.journal_entry_id} (Salaries, PAYE, NAPSA, NHIMA & Advance Recovery).`);
    await switchView("journal");
  } catch (err) {
    showToast(err.message, true);
  }
}

function openStatutoryRateModal(rateObj) {
  if (rateObj) {
    document.getElementById("modal-statutory-rate-title").textContent = "Edit Statutory Tax Rate";
    document.getElementById("rate-id").value = rateObj.id || "";
    document.getElementById("rate-tax-code").value = rateObj.tax_code || "VAT_STANDARD";
    document.getElementById("rate-val").value = rateObj.rate != null ? rateObj.rate : "";
    document.getElementById("rate-due-day").value = rateObj.filing_due_day || 10;
    document.getElementById("rate-effective-from").value = rateObj.effective_from || new Date().toISOString().slice(0, 10);
    document.getElementById("rate-effective-to").value = rateObj.effective_to || "";
    document.getElementById("rate-monthly-cap").value = rateObj.monthly_cap_zmw != null ? rateObj.monthly_cap_zmw : "";
    document.getElementById("rate-thresh-min").value = rateObj.annual_threshold_min != null ? rateObj.annual_threshold_min : "";
    document.getElementById("rate-thresh-max").value = rateObj.annual_threshold_max != null ? rateObj.annual_threshold_max : "";
    document.getElementById("rate-is-enacted").checked = rateObj.is_enacted !== 0;
  } else {
    document.getElementById("modal-statutory-rate-title").textContent = "Add Effective-Dated Tax Rate";
    document.getElementById("rate-id").value = "";
    document.getElementById("rate-tax-code").value = "VAT_STANDARD";
    document.getElementById("rate-val").value = "0.16";
    document.getElementById("rate-due-day").value = 10;
    document.getElementById("rate-effective-from").value = new Date().toISOString().slice(0, 10);
    document.getElementById("rate-effective-to").value = "";
    document.getElementById("rate-monthly-cap").value = "";
    document.getElementById("rate-thresh-min").value = "";
    document.getElementById("rate-thresh-max").value = "";
    document.getElementById("rate-is-enacted").checked = true;
  }
  showModalError("err-statutory-rate", "");
  document.getElementById("modal-statutory-rate").showModal();
}

function openPayeBracketModal(bracketObj) {
  if (bracketObj) {
    document.getElementById("modal-paye-bracket-title").textContent = "Edit PAYE Progressive Band";
    document.getElementById("bracket-id").value = bracketObj.id || "";
    document.getElementById("bracket-order").value = bracketObj.band_order || 1;
    document.getElementById("bracket-rate").value = bracketObj.rate != null ? bracketObj.rate : "";
    document.getElementById("bracket-lower").value = bracketObj.lower_bound != null ? bracketObj.lower_bound : 0;
    document.getElementById("bracket-upper").value = bracketObj.upper_bound != null ? bracketObj.upper_bound : "";
    document.getElementById("bracket-effective-from").value = bracketObj.effective_from || new Date().toISOString().slice(0, 10);
    document.getElementById("bracket-effective-to").value = bracketObj.effective_to || "";
    document.getElementById("bracket-is-enacted").checked = bracketObj.is_enacted !== 0;
  } else {
    document.getElementById("modal-paye-bracket-title").textContent = "Add PAYE Progressive Band";
    document.getElementById("bracket-id").value = "";
    document.getElementById("bracket-order").value = 1;
    document.getElementById("bracket-rate").value = "0.20";
    document.getElementById("bracket-lower").value = "0";
    document.getElementById("bracket-upper").value = "";
    document.getElementById("bracket-effective-from").value = new Date().toISOString().slice(0, 10);
    document.getElementById("bracket-effective-to").value = "";
    document.getElementById("bracket-is-enacted").checked = true;
  }
  showModalError("err-paye-bracket", "");
  document.getElementById("modal-paye-bracket").showModal();
}

function openClientTaxProfileModal(profileObj) {
  if (profileObj) {
    document.getElementById("profile-industry").value = profileObj.industry || "Legal / Professional Services";
    document.getElementById("profile-entity-type").value = profileObj.entity_type || "Limited Company";
    document.getElementById("profile-turnover").value = profileObj.annual_turnover != null ? profileObj.annual_turnover : "";
    const vatEl = document.getElementById("profile-vat-registered");
    if (vatEl) vatEl.checked = !!profileObj.vat_registered;
    const empEl = document.getElementById("profile-has-employees");
    if (empEl) empEl.checked = profileObj.has_employees !== undefined ? !!profileObj.has_employees : true;
    const whtEl = document.getElementById("profile-wht-agent");
    if (whtEl) whtEl.checked = profileObj.wht_agent !== undefined ? !!profileObj.wht_agent : true;
    const totEl = document.getElementById("profile-eligible-tot");
    if (totEl) totEl.checked = !!profileObj.eligible_for_tot;
    document.getElementById("profile-rent-wht-agent").checked = !!profileObj.is_appointed_rent_wht_agent;
  }
  showModalError("err-client-tax-profile", "");
  document.getElementById("modal-client-tax-profile").showModal();
}

async function openComplianceWorksheet(clientId, worksheetTab) {
  state.taxPayrollTab = worksheetTab || "tax";
  if (clientId === MY_FIRM_ID) {
    await enterMyFirmWorkspace("tax-payroll");
  } else {
    await enterClientWorkspace(clientId, "tax-payroll");
  }
}

async function openComplianceCalendarForClient(clientId, dueDate) {
  if (dueDate && dueDate.length >= 7) {
    const parts = dueDate.split("-");
    state.complianceYear = parseInt(parts[0], 10);
    state.complianceMonth = parseInt(parts[1], 10);
  }
  if (clientId === MY_FIRM_ID) {
    await enterMyFirmWorkspace("compliance-calendar");
  } else {
    await enterClientWorkspace(clientId, "compliance-calendar");
  }
}

function shiftComplianceMonth(delta) {
  const now = new Date();
  let yr = state.complianceYear || now.getFullYear();
  let mo = (state.complianceMonth || (now.getMonth() + 1)) + delta;
  if (mo < 1) {
    mo = 12;
    yr -= 1;
  } else if (mo > 12) {
    mo = 1;
    yr += 1;
  }
  state.complianceYear = yr;
  state.complianceMonth = mo;
  renderCurrentView();
}

function openMarkFiledModal(periodMonth, taxCode, dueDate, estAmount, label) {
  showModalError("err-mark-filed", "");
  document.getElementById("mf-modal-title").textContent = `Mark ${taxCode} (${periodMonth}) as Filed`;
  document.getElementById("mf-summary-text").textContent = `${label} — Due ${dueDate}. Recording this filing updates the Compliance Calendar and appends an immutable SHA-256 audit log entry.`;
  document.getElementById("mf-period-month").value = periodMonth;
  document.getElementById("mf-tax-code").value = taxCode;
  document.getElementById("mf-due-date").value = dueDate;
  document.getElementById("mf-filed-date").value = new Date().toISOString().slice(0, 10);
  document.getElementById("mf-amount-filed").value = Number(estAmount || 0).toFixed(2);
  document.getElementById("mf-payment-ref").value = "";
  document.getElementById("mf-notes").value = "";
  document.getElementById("modal-mark-filed").showModal();
}

async function reopenComplianceObligation(periodMonth, taxCode, dueDate) {
  try {
    await apiPost("/api/compliance/mark-filed", {
      period_month: periodMonth,
      tax_code: taxCode,
      due_date: dueDate,
      status: "pending",
      actor_id: (state.firmOverview && state.firmOverview.accountant_name) || "Accountant",
    });
    showToast(`Reopened ${taxCode} (${periodMonth}) as pending.`);
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function renderComplianceCalendar(container) {
  const now = new Date();
  const yr = state.complianceYear || now.getFullYear();
  const mo = state.complianceMonth || (now.getMonth() + 1);
  state.complianceYear = yr;
  state.complianceMonth = mo;
  state.complianceViewMode = state.complianceViewMode || "month";

  const [cal, statData] = await Promise.all([
    apiGet(`/api/compliance/calendar?year=${yr}&month=${mo}`),
    apiGet("/api/statutory/rates").catch(() => ({ client_profile: {} })),
  ]);
  const fullProfile = statData.client_profile || cal.profile || {};
  const obligations = cal.obligations || [];
  const sum = cal.summary || {};
  const curr = (state.activeClient && state.activeClient.currency) || "ZMW";

  const monthNames = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
  ];
  const monthLabel = `${monthNames[mo - 1]} ${yr}`;

  const titleEl = document.getElementById("view-title");
  const subEl = document.getElementById("view-subtitle");
  if (titleEl) titleEl.textContent = "Compliance Calendar";
  if (subEl) subEl.textContent = `Statutory filings due in ${monthLabel} (for tax period ${cal.period_month})`;

  const chipFor = (ob) => {
    if (ob.urgency === "filed") return `<span class="chip chip-green">Filed${ob.filed_date ? ` · ${esc(ob.filed_date)}` : ""}</span>`;
    if (ob.urgency === "overdue") return `<span class="chip chip-orange">Overdue (${Math.abs(ob.days_until_due)}d)</span>`;
    if (ob.urgency === "due_soon") return `<span class="chip chip-orange">${ob.days_until_due === 0 ? "Due Today" : `Due in ${ob.days_until_due}d`}</span>`;
    return `<span class="chip chip-blue">Upcoming (${ob.days_until_due}d)</span>`;
  };

  // Build Month Grid HTML
  const firstDow = new Date(yr, mo - 1, 1).getDay(); // 0=Sun
  const daysInMonth = new Date(yr, mo, 0).getDate();
  const obsByDay = {};
  for (const ob of obligations) {
    obsByDay[ob.due_day] = obsByDay[ob.due_day] || [];
    obsByDay[ob.due_day].push(ob);
  }
  const dayCells = [];
  for (let i = 0; i < firstDow; i++) {
    dayCells.push(`<div style="min-height:92px; background:var(--page-bg); border:1px solid var(--border-row); border-radius:6px; opacity:0.45;"></div>`);
  }
  for (let d = 1; d <= daysInMonth; d++) {
    const dayObs = obsByDay[d] || [];
    const isoDay = `${yr}-${String(mo).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
    const isToday = isoDay === cal.today;
    dayCells.push(`
      <div style="min-height:92px; padding:6px 8px; background:#fff; border:1px solid ${isToday ? "var(--primary)" : "var(--border-row)"}; border-radius:6px; display:flex; flex-direction:column; gap:4px;">
        <div style="font-size:12px; font-weight:${isToday ? "700" : "600"}; color:${isToday ? "var(--primary)" : "var(--text-muted)"};">${d}${isToday ? " · Today" : ""}</div>
        ${dayObs
          .map((ob) => {
            const bg = ob.urgency === "filed" ? "#ECFDF5" : ob.urgency === "upcoming" ? "#EFF6FF" : "#FFF7ED";
            const fg = ob.urgency === "filed" ? "#065F46" : ob.urgency === "upcoming" ? "#1D4ED8" : "#C2410C";
            const bd = ob.urgency === "filed" ? "#A7F3D0" : ob.urgency === "upcoming" ? "#BFDBFE" : "#FED7AA";
            return `
              <button type="button"
                onclick="${ob.status === "filed" ? `reopenComplianceObligation('${esc(ob.period_month)}', '${esc(ob.tax_code)}', '${esc(ob.due_date)}')` : `openMarkFiledModal('${esc(ob.period_month)}', '${esc(ob.tax_code)}', '${esc(ob.due_date)}', ${Number(ob.amount_estimate || 0)}, '${esc(ob.label)}')`}"
                style="text-align:left; font-size:11px; padding:4px 6px; border-radius:4px; border:1px solid ${bd}; background:${bg}; color:${fg}; cursor:pointer; font-weight:600; line-height:1.25;">
                ${esc(ob.tax_code)} · ${fmtMoney(ob.amount_estimate || 0, curr)}
                <div style="font-weight:400; font-size:10px;">${ob.status === "filed" ? "✓ Filed" : "Click to mark filed"}</div>
              </button>
            `;
          })
          .join("")}
      </div>
    `);
  }

  const monthViewHtml = `
    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">${esc(monthLabel)} — Filing Due Dates</div>
          <div class="card-subtitle">Click any obligation pill on the calendar to mark it as Filed or reopen it</div>
        </div>
      </div>
      <div class="card-body">
        <div style="display:grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap:6px; margin-bottom:6px; font-size:11px; font-weight:700; color:var(--text-muted); text-align:center;">
          <div>Sun</div><div>Mon</div><div>Tue</div><div>Wed</div><div>Thu</div><div>Fri</div><div>Sat</div>
        </div>
        <div style="display:grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap:6px;">
          ${dayCells.join("")}
        </div>
      </div>
    </div>
  `;

  const listViewHtml = `
    <div class="card">
      <div class="card-header">
        <div>
          <div class="card-title">Obligations Due in ${esc(monthLabel)} (Period ${esc(cal.period_month)})</div>
          <div class="card-subtitle">Generated from firm effective-dated due days and this client's active tax registrations</div>
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Tax</th>
              <th>Authority</th>
              <th>Period</th>
              <th>Due Date</th>
              <th class="num">Ledger Estimate</th>
              <th>Status</th>
              <th>Filing Reference</th>
              <th class="num">Actions</th>
            </tr>
          </thead>
          <tbody>
            ${
              obligations.length === 0
                ? `<tr><td colspan="8" style="text-align:center; padding:24px; color:var(--text-muted);">No tax registrations enabled for this client. Click "Edit Tax Registrations" above to configure VAT, TOT, WHT, or Employees.</td></tr>`
                : obligations
                    .map(
                      (ob) => `
                  <tr>
                    <td><strong>${esc(ob.tax_code)}</strong><div style="font-size:11px; color:var(--text-muted);">${esc(ob.label)}</div></td>
                    <td>${esc(ob.authority)}</td>
                    <td><code>${esc(ob.period_month)}</code></td>
                    <td><strong>${esc(ob.due_date)}</strong></td>
                    <td class="num font-semibold">${fmtMoney(ob.amount_estimate || 0, curr)}</td>
                    <td>${chipFor(ob)}</td>
                    <td><code style="font-size:12px;">${esc(ob.payment_reference || "—")}</code></td>
                    <td class="num">
                      <div style="display:inline-flex; gap:6px;">
                        <button type="button" class="btn btn-sm btn-secondary" onclick="state.taxPayrollTab='${esc(ob.worksheet_tab)}'; switchView('tax-payroll');">Worksheet</button>
                        ${
                          ob.status === "filed"
                            ? `<button type="button" class="btn btn-sm btn-secondary" onclick="reopenComplianceObligation('${esc(ob.period_month)}', '${esc(ob.tax_code)}', '${esc(ob.due_date)}')">Reopen</button>`
                            : `<button type="button" class="btn btn-sm btn-primary" onclick="openMarkFiledModal('${esc(ob.period_month)}', '${esc(ob.tax_code)}', '${esc(ob.due_date)}', ${Number(ob.amount_estimate || 0)}, '${esc(ob.label)}')">Mark Filed</button>`
                        }
                      </div>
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

  const p = cal.profile || {};
  container.innerHTML = `
    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">Obligations This Month</div>
        <div class="kpi-value">${sum.total || 0}</div>
        <div><span class="chip chip-blue">Period ${esc(cal.period_month)}</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Overdue / Due &le; 3 Days</div>
        <div class="kpi-value">${(sum.overdue || 0) + (sum.due_soon || 0)}</div>
        <div><span class="chip ${(sum.overdue || 0) + (sum.due_soon || 0) > 0 ? "chip-orange" : "chip-green"}">${sum.overdue || 0} overdue · ${sum.due_soon || 0} due soon</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Upcoming</div>
        <div class="kpi-value">${sum.upcoming || 0}</div>
        <div><span class="chip chip-blue">Scheduled</span></div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">Filed</div>
        <div class="kpi-value">${sum.filed || 0}</div>
        <div><span class="chip chip-green">${sum.total ? Math.round(((sum.filed || 0) / sum.total) * 100) : 100}% complete</span></div>
      </div>
    </div>

    <div class="filter-bar-card no-print" style="margin-bottom:16px; display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:12px;">
      <div style="display:flex; align-items:center; gap:8px;">
        <button type="button" class="btn btn-secondary btn-sm" onclick="shiftComplianceMonth(-1)">← Prev</button>
        <strong style="min-width:130px; text-align:center;">${esc(monthLabel)}</strong>
        <button type="button" class="btn btn-secondary btn-sm" onclick="shiftComplianceMonth(1)">Next →</button>
      </div>
      <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
        <span class="badge ${p.vat_registered ? "badge-green" : "badge-gray"}">VAT: ${p.vat_registered ? "On" : "Off"}</span>
        <span class="badge ${p.eligible_for_tot ? "badge-green" : "badge-gray"}">TOT: ${p.eligible_for_tot ? "On" : "Off"}</span>
        <span class="badge ${p.has_employees ? "badge-green" : "badge-gray"}">Employees: ${p.has_employees ? "On" : "Off"}</span>
        <span class="badge ${p.wht_agent ? "badge-green" : "badge-gray"}">WHT: ${p.wht_agent ? "On" : "Off"}</span>
        <button type="button" class="btn btn-secondary btn-sm" onclick='openClientTaxProfileModal(${JSON.stringify(fullProfile)})'>Edit Tax Registrations</button>
      </div>
      <div class="quick-date-pills">
        <button type="button" class="btn ${state.complianceViewMode === "month" ? "btn-primary" : "btn-secondary"} btn-sm" onclick="state.complianceViewMode='month'; renderCurrentView();">Month View</button>
        <button type="button" class="btn ${state.complianceViewMode === "list" ? "btn-primary" : "btn-secondary"} btn-sm" onclick="state.complianceViewMode='list'; renderCurrentView();">List View</button>
      </div>
    </div>

    ${state.complianceViewMode === "list" ? listViewHtml : monthViewHtml}
  `;
}

async function openFirmStatutoryRatesSettings() {
  state.firmSettingsTab = "statutory";
  await enterFirmWorkspace("firm-settings");
}

async function saveWhtAccountMapping() {
  const accEl = document.getElementById("wht-map-account");
  const catEl = document.getElementById("wht-map-category");
  const accountId = accEl ? Number(accEl.value || 0) : 0;
  const whtCategory = catEl ? catEl.value : "";
  if (!accountId) {
    showToast("Please select an Expense Account to map.", true);
    return;
  }
  try {
    await apiPost("/api/client/wht-mappings", { account_id: accountId, wht_category: whtCategory });
    showToast("Saved WHT account category mapping.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function removeWhtAccountMapping(accountId) {
  try {
    await apiPost("/api/client/wht-mappings", { account_id: Number(accountId), wht_category: "" });
    showToast("Removed WHT account mapping.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function toggleStatutoryRate(id) {
  try {
    await apiPost("/api/statutory/rates/toggle", { id });
    showToast("Statutory rate enactment status updated.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function togglePayeBracket(id) {
  try {
    await apiPost("/api/statutory/brackets/toggle", { id });
    showToast("PAYE progressive band enactment status updated.");
    await renderCurrentView();
  } catch (err) {
    showToast(err.message, true);
  }
}

