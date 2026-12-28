"""Financial statements (P&L, BS, TB, Cash Flow, Aging, Schedules, Management Pack & Practice Reports)."""

from __future__ import annotations

import datetime
import sqlite3
import time
from typing import Any

from backend import database as _db


# ==============================================================================
# Financial Reports: Income Statement, Balance Sheet, Trial Balance, Schedules
# ==============================================================================

def _normal_balance(acc_type: str, debit_sum: float, credit_sum: float) -> float:
    """
    Compute natural signed balance for an account type:
    - Asset, Expense: Debit - Credit
    - Liability, Equity, Revenue: Credit - Debit
    """
    if acc_type in ("Asset", "Expense"):
        return round(debit_sum - credit_sum, 2)
    return round(credit_sum - debit_sum, 2)


def get_income_statement(conn: sqlite3.Connection, start_date: str, end_date: str) -> dict[str, Any]:
    """
    Generate a full Income Statement (Profit & Loss) for [start_date, end_date]:
    - Operating Revenue & Other Income
    - Cost of Goods Sold (COGS)
    - Gross Profit & Gross Margin %
    - Operating Expenses
    - Net Income & Net Profit Margin %
    """
    rows = conn.execute(
        """
        SELECT
            a.id, a.code, a.name, a.type, a.subtype,
            COALESCE(SUM(CASE WHEN je.id IS NOT NULL THEN jl.debit ELSE 0.0 END), 0.0) AS total_debit,
            COALESCE(SUM(CASE WHEN je.id IS NOT NULL THEN jl.credit ELSE 0.0 END), 0.0) AS total_credit
        FROM accounts a
        LEFT JOIN journal_lines jl ON jl.account_id = a.id
        LEFT JOIN journal_entries je ON je.id = jl.journal_entry_id
            AND je.entry_date >= ? AND je.entry_date <= ?
        WHERE a.type IN ('Revenue', 'Expense')
        GROUP BY a.id
        ORDER BY a.code ASC
        """,
        (start_date, end_date),
    ).fetchall()

    revenue_items = []
    cogs_items = []
    expense_items = []

    total_revenue = 0.0
    total_cogs = 0.0
    total_expenses = 0.0

    for r in rows:
        # Only include rows that have activity in period
        bal = _normal_balance(r["type"], float(r["total_debit"]), float(r["total_credit"]))
        if abs(bal) < 0.005:
            continue
        item = {
            "account_id": r["id"],
            "code": r["code"],
            "name": r["name"],
            "type": r["type"],
            "subtype": r["subtype"],
            "amount": bal,
        }
        if r["type"] == "Revenue":
            revenue_items.append(item)
            total_revenue = round(total_revenue + bal, 2)
        elif r["subtype"] == "Cost of Goods Sold":
            cogs_items.append(item)
            total_cogs = round(total_cogs + bal, 2)
        else:
            expense_items.append(item)
            total_expenses = round(total_expenses + bal, 2)

    gross_profit = round(total_revenue - total_cogs, 2)
    net_income = round(gross_profit - total_expenses, 2)
    gross_margin_pct = round((gross_profit / total_revenue) * 100, 1) if total_revenue > 0 else 0.0
    net_margin_pct = round((net_income / total_revenue) * 100, 1) if total_revenue > 0 else 0.0

    return {
        "report": "Income Statement",
        "start_date": start_date,
        "end_date": end_date,
        "revenue": revenue_items,
        "total_revenue": total_revenue,
        "cogs": cogs_items,
        "total_cogs": total_cogs,
        "gross_profit": gross_profit,
        "gross_margin_pct": gross_margin_pct,
        "operating_expenses": expense_items,
        "total_operating_expenses": total_expenses,
        "net_income": net_income,
        "net_margin_pct": net_margin_pct,
    }


def get_balance_sheet(conn: sqlite3.Connection, as_of_date: str) -> dict[str, Any]:
    """
    Generate a cumulative Balance Sheet as of `as_of_date`.
    Automatically computes cumulative Net Income (Retained Earnings / Current Year Earnings)
    through `as_of_date` so Assets == Liabilities + Equity is guaranteed whenever all JEs balance.
    """
    rows = conn.execute(
        """
        SELECT
            a.id, a.code, a.name, a.type, a.subtype,
            COALESCE(SUM(CASE WHEN je.id IS NOT NULL THEN jl.debit ELSE 0.0 END), 0.0) AS total_debit,
            COALESCE(SUM(CASE WHEN je.id IS NOT NULL THEN jl.credit ELSE 0.0 END), 0.0) AS total_credit
        FROM accounts a
        LEFT JOIN journal_lines jl ON jl.account_id = a.id
        LEFT JOIN journal_entries je ON je.id = jl.journal_entry_id
            AND je.entry_date <= ?
        GROUP BY a.id
        ORDER BY a.code ASC
        """,
        (as_of_date,),
    ).fetchall()

    assets = []
    liabilities = []
    equity = []

    total_assets = 0.0
    total_liabilities = 0.0
    total_equity = 0.0

    cumulative_revenue = 0.0
    cumulative_expense = 0.0

    for r in rows:
        bal = _normal_balance(r["type"], float(r["total_debit"]), float(r["total_credit"]))
        if r["type"] == "Revenue":
            cumulative_revenue = round(cumulative_revenue + bal, 2)
            continue
        if r["type"] == "Expense":
            cumulative_expense = round(cumulative_expense + bal, 2)
            continue

        if abs(bal) < 0.005:
            continue

        item = {
            "account_id": r["id"],
            "code": r["code"],
            "name": r["name"],
            "type": r["type"],
            "subtype": r["subtype"],
            "amount": bal,
        }
        if r["type"] == "Asset":
            assets.append(item)
            total_assets = round(total_assets + bal, 2)
        elif r["type"] == "Liability":
            liabilities.append(item)
            total_liabilities = round(total_liabilities + bal, 2)
        elif r["type"] == "Equity":
            equity.append(item)
            total_equity = round(total_equity + bal, 2)

    net_income_to_date = round(cumulative_revenue - cumulative_expense, 2)
    if abs(net_income_to_date) >= 0.005:
        equity.append(
            {
                "account_id": None,
                "code": "3999",
                "name": "Net Income (Retained Earnings to Date)",
                "type": "Equity",
                "subtype": "Net Income",
                "amount": net_income_to_date,
            }
        )
        total_equity = round(total_equity + net_income_to_date, 2)

    total_liabilities_and_equity = round(total_liabilities + total_equity, 2)
    is_balanced = abs(total_assets - total_liabilities_and_equity) < 0.01

    return {
        "report": "Balance Sheet",
        "as_of_date": as_of_date,
        "assets": assets,
        "total_assets": total_assets,
        "liabilities": liabilities,
        "total_liabilities": total_liabilities,
        "equity": equity,
        "total_equity": total_equity,
        "total_liabilities_and_equity": total_liabilities_and_equity,
        "is_balanced": is_balanced,
    }


def get_trial_balance(conn: sqlite3.Connection, as_of_date: str) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT
            a.id, a.code, a.name, a.type, a.subtype,
            COALESCE(SUM(CASE WHEN je.id IS NOT NULL THEN jl.debit ELSE 0.0 END), 0.0) AS sum_debit,
            COALESCE(SUM(CASE WHEN je.id IS NOT NULL THEN jl.credit ELSE 0.0 END), 0.0) AS sum_credit
        FROM accounts a
        LEFT JOIN journal_lines jl ON jl.account_id = a.id
        LEFT JOIN journal_entries je ON je.id = jl.journal_entry_id
            AND je.entry_date <= ?
        GROUP BY a.id
        ORDER BY a.code ASC
        """,
        (as_of_date,),
    ).fetchall()

    lines = []
    total_debit = 0.0
    total_credit = 0.0

    for r in rows:
        net = round(float(r["sum_debit"]) - float(r["sum_credit"]), 2)
        if abs(net) < 0.005:
            continue
        dr = net if net > 0 else 0.0
        cr = abs(net) if net < 0 else 0.0
        total_debit = round(total_debit + dr, 2)
        total_credit = round(total_credit + cr, 2)
        lines.append(
            {
                "account_id": r["id"],
                "code": r["code"],
                "name": r["name"],
                "type": r["type"],
                "debit": dr,
                "credit": cr,
            }
        )

    return {
        "report": "Trial Balance",
        "as_of_date": as_of_date,
        "lines": lines,
        "total_debit": total_debit,
        "total_credit": total_credit,
        "is_balanced": abs(total_debit - total_credit) < 0.01,
    }


def get_transaction_schedule(
    conn: sqlite3.Connection,
    start_date: str,
    end_date: str,
    account_id: int | None = None,
    search: str = "",
    group_by: str = "account",  # 'account', 'chronological', 'payee'
) -> dict[str, Any]:
    """
    Produce a detailed Transaction Schedule / General Ledger Schedule with:
    - Opening balance per account (prior to `start_date`)
    - Every posted transaction line in `[start_date, end_date]` with Date, Reference, Source, Payee, Description, Offset Account, Debit, Credit, Signed Amount, and Running Balance
    - Summary totals by group and overall Debit/Credit totals.
    """
    accounts_map = {
        r["id"]: dict(r)
        for r in conn.execute("SELECT * FROM accounts ORDER BY code ASC").fetchall()
    }

    # Compute opening balances prior to start_date per account
    opening_rows = conn.execute(
        """
        SELECT
            jl.account_id,
            COALESCE(SUM(jl.debit), 0.0) AS dr,
            COALESCE(SUM(jl.credit), 0.0) AS cr
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.journal_entry_id
        WHERE je.entry_date < ?
        GROUP BY jl.account_id
        """,
        (start_date,),
    ).fetchall()

    opening_balances: dict[int, float] = {}
    for r in opening_rows:
        aid = int(r["account_id"])
        acc = accounts_map.get(aid)
        if acc:
            opening_balances[aid] = _normal_balance(acc["type"], float(r["dr"]), float(r["cr"]))

    # Query all lines in period
    sql = """
        SELECT
            jl.id AS line_id,
            jl.journal_entry_id,
            jl.account_id,
            a.code AS account_code,
            a.name AS account_name,
            a.type AS account_type,
            a.subtype AS account_subtype,
            je.entry_date,
            je.reference,
            je.memo AS entry_memo,
            je.payee AS entry_payee,
            je.source_type,
            jl.description AS line_description,
            jl.contact_name,
            jl.debit,
            jl.credit
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.journal_entry_id
        JOIN accounts a ON a.id = jl.account_id
        WHERE je.entry_date >= ? AND je.entry_date <= ?
    """
    params: list[Any] = [start_date, end_date]
    if account_id:
        sql += " AND jl.account_id = ?"
        params.append(int(account_id))
    if search.strip():
        q = f"%{search.strip()}%"
        sql += " AND (jl.description LIKE ? OR je.memo LIKE ? OR je.payee LIKE ? OR jl.contact_name LIKE ? OR je.reference LIKE ? OR a.name LIKE ?)"
        params.extend([q, q, q, q, q, q])

    sql += " ORDER BY je.entry_date ASC, je.id ASC, jl.id ASC"
    raw_lines = conn.execute(sql, params).fetchall()

    # Build a lookup of offset accounts per journal_entry_id
    entry_ids = list({int(r["journal_entry_id"]) for r in raw_lines})
    split_accounts_by_je: dict[int, list[str]] = {}
    if entry_ids:
        placeholders = ",".join("?" for _ in entry_ids)
        split_rows = conn.execute(
            f"""
            SELECT jl.journal_entry_id, a.code, a.name
            FROM journal_lines jl
            JOIN accounts a ON a.id = jl.account_id
            WHERE jl.journal_entry_id IN ({placeholders})
            """,
            entry_ids,
        ).fetchall()
        for sr in split_rows:
            je_id = int(sr["journal_entry_id"])
            split_accounts_by_je.setdefault(je_id, []).append(f"{sr['code']} {sr['name']}")

    items = []
    total_debit = 0.0
    total_credit = 0.0
    running_by_account: dict[int, float] = dict(opening_balances)

    for r in raw_lines:
        aid = int(r["account_id"])
        acc_type = r["account_type"]
        dr = round(float(r["debit"]), 2)
        cr = round(float(r["credit"]), 2)
        signed_change = _normal_balance(acc_type, dr, cr)
        prev_bal = running_by_account.get(aid, 0.0)
        new_bal = round(prev_bal + signed_change, 2)
        running_by_account[aid] = new_bal

        total_debit = round(total_debit + dr, 2)
        total_credit = round(total_credit + cr, 2)

        this_label = f"{r['account_code']} {r['account_name']}"
        other_labels = [
            lbl for lbl in split_accounts_by_je.get(int(r["journal_entry_id"]), []) if lbl != this_label
        ]
        offset_account = other_labels[0] if len(other_labels) == 1 else ("Split (" + ", ".join(other_labels[:2]) + ")" if other_labels else "-")

        payee = r["contact_name"] or r["entry_payee"] or "-"
        desc = r["line_description"] or r["entry_memo"] or "-"

        items.append(
            {
                "line_id": r["line_id"],
                "journal_entry_id": r["journal_entry_id"],
                "entry_date": r["entry_date"],
                "reference": r["reference"] or f"JE-{r['journal_entry_id']}",
                "source_type": r["source_type"],
                "account_id": aid,
                "account_code": r["account_code"],
                "account_name": r["account_name"],
                "account_type": acc_type,
                "payee": payee,
                "description": desc,
                "offset_account": offset_account,
                "debit": dr,
                "credit": cr,
                "signed_amount": signed_change,
                "running_balance": new_bal,
            }
        )

    # Group items if requested
    groups = []
    if group_by == "account":
        by_acc: dict[int, list[dict[str, Any]]] = {}
        for it in items:
            by_acc.setdefault(it["account_id"], []).append(it)
        for aid in sorted(by_acc.keys(), key=lambda x: accounts_map[x]["code"]):
            acc = accounts_map[aid]
            acc_lines = by_acc[aid]
            open_bal = round(opening_balances.get(aid, 0.0), 2)
            net_change = round(sum(x["signed_amount"] for x in acc_lines), 2)
            close_bal = round(open_bal + net_change, 2)
            groups.append(
                {
                    "group_key": f"{acc['code']} - {acc['name']}",
                    "account_type": acc["type"],
                    "opening_balance": open_bal,
                    "net_change": net_change,
                    "closing_balance": close_bal,
                    "total_debit": round(sum(x["debit"] for x in acc_lines), 2),
                    "total_credit": round(sum(x["credit"] for x in acc_lines), 2),
                    "lines": acc_lines,
                }
            )
    elif group_by == "payee":
        by_payee: dict[str, list[dict[str, Any]]] = {}
        for it in items:
            by_payee.setdefault(it["payee"], []).append(it)
        for p_name in sorted(by_payee.keys()):
            p_lines = by_payee[p_name]
            groups.append(
                {
                    "group_key": p_name,
                    "account_type": "Payee / Contact",
                    "opening_balance": 0.0,
                    "net_change": round(sum(x["signed_amount"] for x in p_lines), 2),
                    "closing_balance": round(sum(x["signed_amount"] for x in p_lines), 2),
                    "total_debit": round(sum(x["debit"] for x in p_lines), 2),
                    "total_credit": round(sum(x["credit"] for x in p_lines), 2),
                    "lines": p_lines,
                }
            )
    else:
        groups.append(
            {
                "group_key": "All Transactions (Chronological)",
                "account_type": "All",
                "opening_balance": 0.0,
                "net_change": round(sum(x["signed_amount"] for x in items), 2),
                "closing_balance": 0.0,
                "total_debit": total_debit,
                "total_credit": total_credit,
                "lines": items,
            }
        )

    return {
        "report": "Transaction Schedule",
        "start_date": start_date,
        "end_date": end_date,
        "group_by": group_by,
        "account_id": account_id,
        "total_count": len(items),
        "total_debit": total_debit,
        "total_credit": total_credit,
        "groups": groups,
        "items": items,
    }


# ==============================================================================
# Firm Level Read-Only Summary & Practice Report Queries
# ==============================================================================


def get_company_summary_readonly(company_meta: dict[str, Any]) -> dict[str, Any]:
    """
    Strictly read-only summary query against a single company SQLite database.
    Never modifies or writes to the database.
    """
    cid = company_meta["id"]
    db_path = _db.get_client_db_path(cid)
    if not db_path.exists():
        _db.init_client_db(cid, seed_demo_data=False)

    today = datetime.date.today()
    today_iso = today.isoformat()
    year_start = f"{today.year}-01-01"
    month_start = f"{today.year}-{today.month:02d}-01"

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        # 1. Cash in bank (sum of normal balances of Bank subtype accounts)
        bank_rows = conn.execute(
            """
            SELECT a.type, COALESCE(SUM(jl.debit), 0.0) AS dr, COALESCE(SUM(jl.credit), 0.0) AS cr
            FROM accounts a
            LEFT JOIN journal_lines jl ON jl.account_id = a.id
            WHERE a.subtype = 'Bank' AND a.is_active = 1
            GROUP BY a.id
            """
        ).fetchall()
        cash_in_bank = round(
            sum(_normal_balance(r["type"], float(r["dr"]), float(r["cr"])) for r in bank_rows),
            2,
        )

        # 2. Items to review (unmatched bank transactions)
        items_to_review = int(
            conn.execute("SELECT COUNT(*) AS c FROM bank_transactions WHERE status = 'unmatched'").fetchone()["c"]
        )

        # 3. Open & Overdue Invoices (AR)
        open_inv = conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(total - amount_paid), 0.0) AS amt FROM invoices WHERE status = 'sent'"
        ).fetchone()
        overdue_inv = conn.execute(
            "SELECT COUNT(*) AS cnt, COALESCE(SUM(total - amount_paid), 0.0) AS amt FROM invoices WHERE status = 'sent' AND due_date < ?",
            (today_iso,),
        ).fetchone()

        # 4. Current Month Income & Expenses
        month_pnl = get_income_statement(conn, month_start, today_iso)
        ytd_pnl = get_income_statement(conn, year_start, today_iso)

        # 5. Last statement / last activity dates
        last_import_row = conn.execute("SELECT MAX(substr(imported_at, 1, 10)) AS d FROM bank_imports").fetchone()
        last_btx_row = conn.execute("SELECT MAX(tx_date) AS d FROM bank_transactions").fetchone()
        last_je_row = conn.execute("SELECT MAX(entry_date) AS d FROM journal_entries").fetchone()

        last_statement_date = (last_import_row["d"] if last_import_row and last_import_row["d"] else None) or (
            last_btx_row["d"] if last_btx_row and last_btx_row["d"] else None
        )
        candidates = [
            d for d in [last_statement_date, last_je_row["d"] if last_je_row else None] if d
        ]
        last_activity_date = max(candidates) if candidates else None

        days_since_statement = None
        if last_statement_date:
            try:
                dt = datetime.date.fromisoformat(last_statement_date[:10])
                days_since_statement = (today - dt).days
            except Exception:
                days_since_statement = None

        # 6. Check for any unbalanced journal entries
        unbalanced_row = conn.execute(
            """
            SELECT COUNT(*) AS cnt FROM (
                SELECT journal_entry_id
                FROM journal_lines
                GROUP BY journal_entry_id
                HAVING ABS(SUM(debit) - SUM(credit)) > 0.01
            )
            """
        ).fetchone()
        unbalanced_journal_count = int(unbalanced_row["cnt"]) if unbalanced_row else 0

        je_count = int(conn.execute("SELECT COUNT(*) AS c FROM journal_entries").fetchone()["c"])
        btx_count = int(conn.execute("SELECT COUNT(*) AS c FROM bank_transactions").fetchone()["c"])
        rec_line_count = int(conn.execute("SELECT COUNT(*) AS c FROM journal_lines WHERE reconciled = 1").fetchone()["c"])

        manual_chk = company_meta.get("closing_checklist") or {}
        checklist_status = {
            "statement_uploaded": bool(manual_chk.get("statement_uploaded", btx_count > 0 or last_statement_date is not None)),
            "feed_categorized": bool(manual_chk.get("feed_categorized", (btx_count > 0 or je_count > 0) and items_to_review == 0)),
            "bank_reconciled": bool(manual_chk.get("bank_reconciled", rec_line_count > 0 or bool(company_meta.get("closing_date")))),
            "reports_reviewed": bool(manual_chk.get("reports_reviewed", False)),
            "pack_sent": bool(manual_chk.get("pack_sent", False)),
        }
        closing_steps_done = sum(1 for v in checklist_status.values() if v)

        return {
            **company_meta,
            "cash_in_bank": cash_in_bank,
            "items_to_review": items_to_review,
            "open_invoices_count": int(open_inv["cnt"]),
            "open_invoices_amount": round(float(open_inv["amt"]), 2),
            "overdue_invoices_count": int(overdue_inv["cnt"]),
            "overdue_invoices_amount": round(float(overdue_inv["amt"]), 2),
            "month_income": month_pnl["total_revenue"],
            "month_expenses": round(month_pnl["total_cogs"] + month_pnl["total_operating_expenses"], 2),
            "month_net_income": month_pnl["net_income"],
            "ytd_revenue": ytd_pnl["total_revenue"],
            "ytd_expenses": round(ytd_pnl["total_cogs"] + ytd_pnl["total_operating_expenses"], 2),
            "ytd_net_income": ytd_pnl["net_income"],
            "last_statement_date": last_statement_date,
            "last_activity_date": last_activity_date,
            "days_since_statement": days_since_statement,
            "unbalanced_journal_count": unbalanced_journal_count,
            "has_transactions": (je_count + btx_count) > 0,
            "checklist_status": checklist_status,
            "closing_steps_done": closing_steps_done,
        }
    finally:
        conn.close()


def get_firm_overview(force_refresh: bool = False, allowed_client_ids: set[str] | None = None) -> dict[str, Any]:
    """
    Computes the Firm Home overview across all clients and My Firm's Books,
    with a brief 3-second cache for fast loading. When `allowed_client_ids` is
    provided, bypasses cache and restricts results/totals strictly to those IDs.
    """
    import time

    now_ts = time.time()
    if allowed_client_ids is None and not force_refresh and _db._FIRM_SUMMARY_CACHE["data"] and (now_ts - _db._FIRM_SUMMARY_CACHE["ts"] < 3.0):
        return _db._FIRM_SUMMARY_CACHE["data"]

    firm_reg = _db.load_firm_registry()
    if allowed_client_ids is None or _db.MY_FIRM_ID in allowed_client_ids:
        my_firm_summary = get_company_summary_readonly(firm_reg["my_firm"])
    else:
        my_firm_summary = {
            "id": _db.MY_FIRM_ID,
            "name": firm_reg["my_firm"].get("name", "My Firm's Books"),
            "is_firm": True,
            "restricted": True,
            "cash_in_bank": 0.0,
            "month_income": 0.0,
            "month_expenses": 0.0,
            "items_to_review": 0,
            "overdue_invoices_count": 0,
            "overdue_invoices_amount": 0.0,
        }

    client_summaries = [
        get_company_summary_readonly(c)
        for c in firm_reg.get("clients", [])
        if c.get("id") != _db.MY_FIRM_ID
        and not c.get("is_firm")
        and (allowed_client_ids is None or c.get("id") in allowed_client_ids)
    ]

    active_clients_count = sum(1 for c in client_summaries if c.get("status") == "Active")
    onboarding_clients_count = sum(1 for c in client_summaries if c.get("status") == "Onboarding")
    total_items_to_review = sum(c["items_to_review"] for c in client_summaries)
    clients_with_review = sum(1 for c in client_summaries if c["items_to_review"] > 0)
    total_overdue_ar = round(sum(c["overdue_invoices_amount"] for c in client_summaries), 2)
    total_overdue_count = sum(c["overdue_invoices_count"] for c in client_summaries)

    # Build prioritized "Needs attention" list across all clients
    needs_attention: list[dict[str, Any]] = []
    for c in client_summaries:
        if c.get("status") == "Archived":
            continue
        cid = c["id"]
        cname = c["name"]
        if c["unbalanced_journal_count"] > 0:
            needs_attention.append(
                {
                    "priority": 1,
                    "client_id": cid,
                    "client_name": cname,
                    "issue_type": "unbalanced_journal",
                    "badge": "Unbalanced",
                    "badge_class": "badge-amber",
                    "description": f"{cname} – {c['unbalanced_journal_count']} unbalanced journal entry",
                    "target_view": "trial-balance",
                    "cta_label": "Open",
                }
            )
        if c["items_to_review"] > 0:
            needs_attention.append(
                {
                    "priority": 2,
                    "client_id": cid,
                    "client_name": cname,
                    "issue_type": "bank_review",
                    "badge": f"{c['items_to_review']} to review",
                    "badge_class": "badge-amber",
                    "description": f"{cname} – {c['items_to_review']} bank item{'s' if c['items_to_review'] != 1 else ''} to review",
                    "target_view": "banking",
                    "cta_label": "Open",
                }
            )
        if c["overdue_invoices_count"] > 0:
            needs_attention.append(
                {
                    "priority": 3,
                    "client_id": cid,
                    "client_name": cname,
                    "issue_type": "overdue_invoices",
                    "badge": "Overdue AR",
                    "badge_class": "badge-amber",
                    "description": f"{cname} – {c['overdue_invoices_count']} overdue invoice{'s' if c['overdue_invoices_count'] != 1 else ''}",
                    "target_view": "invoices-bills",
                    "cta_label": "Open",
                }
            )
        if c["last_statement_date"] is None or (c["days_since_statement"] is not None and c["days_since_statement"] >= 30):
            days_msg = (
                "no statement uploaded in 30 days"
                if c["last_statement_date"] is None
                else f"no statement uploaded in {c['days_since_statement']} days"
            )
            needs_attention.append(
                {
                    "priority": 4,
                    "client_id": cid,
                    "client_name": cname,
                    "issue_type": "stale_statement",
                    "badge": "Statement due",
                    "badge_class": "badge-blue",
                    "description": f"{cname} – {days_msg}",
                    "target_view": "banking",
                    "cta_label": "Open",
                }
            )

    needs_attention.sort(key=lambda x: (x["priority"], x["client_name"]))

    result = {
        "firm": {
            "firm_name": firm_reg["firm_name"],
            "accountant_name": firm_reg.get("accountant_name", ""),
            "home_currency": firm_reg["home_currency"],
            "fiscal_year_end": firm_reg["fiscal_year_end"],
        },
        "my_firm": my_firm_summary,
        "kpis": {
            "active_clients_count": active_clients_count,
            "total_clients_count": len(client_summaries),
            "onboarding_clients_count": onboarding_clients_count,
            "total_items_to_review": total_items_to_review,
            "clients_with_review_items": clients_with_review,
            "total_overdue_invoices_amount": total_overdue_ar,
            "total_overdue_invoices_count": total_overdue_count,
            "my_firm_cash": my_firm_summary["cash_in_bank"],
        },
        "needs_attention": needs_attention,
        "clients": client_summaries,
    }
    if allowed_client_ids is None:
        _db._FIRM_SUMMARY_CACHE["ts"] = now_ts
        _db._FIRM_SUMMARY_CACHE["data"] = result
    return result


def get_practice_report(
    start_date: str,
    end_date: str,
    allowed_client_ids: set[str] | None = None,
) -> dict[str, Any]:
    """
    Phase 2 Practice Reports:
    1. Cross-client P&L and cash summary table for start_date..end_date (read-only).
    2. Fees billed to clients from My Firm's invoices, grouped by client.
    When `allowed_client_ids` is provided, strictly excludes unauthorized clients.
    """
    firm_reg = _db.load_firm_registry()
    client_rows: list[dict[str, Any]] = []
    totals = {
        "revenue": 0.0,
        "expenses": 0.0,
        "net_income": 0.0,
        "cash_in_bank": 0.0,
        "items_to_review": 0,
    }

    for c in firm_reg.get("clients", []):
        if c.get("id") == _db.MY_FIRM_ID or c.get("is_firm"):
            continue
        if allowed_client_ids is not None and c.get("id") not in allowed_client_ids:
            continue
        cid = c["id"]
        db_path = _db.get_client_db_path(cid)
        if not db_path.exists():
            _db.init_client_db(cid, seed_demo_data=False)

        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            pnl = get_income_statement(conn, start_date, end_date)
            summary = get_company_summary_readonly(c)
            rev = pnl["total_revenue"]
            exp = round(pnl["total_cogs"] + pnl["total_operating_expenses"], 2)
            net = pnl["net_income"]
            client_rows.append(
                {
                    "id": cid,
                    "name": c["name"],
                    "status": c.get("status", "Active"),
                    "currency": c.get("currency", "ZMW"),
                    "fiscal_year_end": c.get("fiscal_year_end", "12-31"),
                    "revenue": rev,
                    "expenses": exp,
                    "net_income": net,
                    "net_margin_pct": pnl["net_margin_pct"],
                    "cash_in_bank": summary["cash_in_bank"],
                    "items_to_review": summary["items_to_review"],
                }
            )
            totals["revenue"] = round(totals["revenue"] + rev, 2)
            totals["expenses"] = round(totals["expenses"] + exp, 2)
            totals["net_income"] = round(totals["net_income"] + net, 2)
            totals["cash_in_bank"] = round(totals["cash_in_bank"] + summary["cash_in_bank"], 2)
            totals["items_to_review"] += summary["items_to_review"]
        finally:
            conn.close()

    # Fees billed to clients from My Firm's own invoices
    my_firm_db = _db.get_client_db_path(_db.MY_FIRM_ID)
    fees_by_client: list[dict[str, Any]] = []
    total_billed = 0.0
    total_collected = 0.0
    total_outstanding = 0.0

    if my_firm_db.exists() and (allowed_client_ids is None or _db.MY_FIRM_ID in allowed_client_ids):
        fconn = sqlite3.connect(f"file:{my_firm_db}?mode=ro", uri=True)
        fconn.row_factory = sqlite3.Row
        try:
            inv_rows = fconn.execute(
                """
                SELECT
                    customer_name,
                    COUNT(*) AS invoice_count,
                    COALESCE(SUM(total), 0.0) AS total_billed,
                    COALESCE(SUM(CASE WHEN status = 'paid' THEN total ELSE amount_paid END), 0.0) AS amount_paid,
                    MAX(issue_date) AS last_invoice_date
                FROM invoices
                WHERE status != 'void' AND issue_date >= ? AND issue_date <= ?
                GROUP BY customer_name
                ORDER BY total_billed DESC
                """,
                (start_date, end_date),
            ).fetchall()
            for r in inv_rows:
                billed = round(float(r["total_billed"]), 2)
                paid = round(float(r["amount_paid"]), 2)
                due = round(max(0.0, billed - paid), 2)
                total_billed = round(total_billed + billed, 2)
                total_collected = round(total_collected + paid, 2)
                total_outstanding = round(total_outstanding + due, 2)
                fees_by_client.append(
                    {
                        "customer_name": r["customer_name"],
                        "invoice_count": int(r["invoice_count"]),
                        "total_billed": billed,
                        "amount_paid": paid,
                        "balance_due": due,
                        "last_invoice_date": r["last_invoice_date"],
                    }
                )
        finally:
            fconn.close()

    return {
        "start_date": start_date,
        "end_date": end_date,
        "clients": client_rows,
        "totals": totals,
        "fees_billed": {
            "by_client": fees_by_client,
            "total_billed": total_billed,
            "total_collected": total_collected,
            "total_outstanding": total_outstanding,
        },
    }


# ==============================================================================
# Statement of Cash Flows & AR/AP Aging Reports
# ==============================================================================

def get_cash_flow_statement(
    conn: sqlite3.Connection, start_date: str, end_date: str
) -> dict[str, Any]:
    """
    Computes the Statement of Cash Flows (Indirect Method) for start_date .. end_date,
    tying out Beginning Cash + Net Change in Cash = Ending Cash.
    """
    pnl = get_income_statement(conn, start_date, end_date)
    net_income = round(float(pnl["net_income"]), 2)

    # Beginning Cash (all Bank accounts strictly before start_date)
    beg_cash_row = conn.execute(
        """
        SELECT
            COALESCE(SUM(jl.debit), 0.0) AS dr,
            COALESCE(SUM(jl.credit), 0.0) AS cr
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.journal_entry_id
        JOIN accounts a ON a.id = jl.account_id
        WHERE a.subtype = 'Bank' AND a.is_active = 1 AND je.entry_date < ?
        """,
        (start_date,),
    ).fetchone()
    beginning_cash = round(float(beg_cash_row["dr"]) - float(beg_cash_row["cr"]), 2)

    # Ending Cash (all Bank accounts on or before end_date)
    end_cash_row = conn.execute(
        """
        SELECT
            COALESCE(SUM(jl.debit), 0.0) AS dr,
            COALESCE(SUM(jl.credit), 0.0) AS cr
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.journal_entry_id
        JOIN accounts a ON a.id = jl.account_id
        WHERE a.subtype = 'Bank' AND a.is_active = 1 AND je.entry_date <= ?
        """,
        (end_date,),
    ).fetchone()
    ending_cash = round(float(end_cash_row["dr"]) - float(end_cash_row["cr"]), 2)

    # Activity on non-bank Balance Sheet & Depreciation accounts in start_date..end_date
    rows = conn.execute(
        """
        SELECT
            a.id, a.code, a.name, a.type, a.subtype,
            COALESCE(SUM(jl.debit), 0.0) AS dr,
            COALESCE(SUM(jl.credit), 0.0) AS cr
        FROM accounts a
        JOIN journal_lines jl ON jl.account_id = a.id
        JOIN journal_entries je ON je.id = jl.journal_entry_id
        WHERE je.entry_date >= ? AND je.entry_date <= ? AND a.subtype != 'Bank'
        GROUP BY a.id
        ORDER BY a.code ASC
        """,
        (start_date, end_date),
    ).fetchall()

    operating_adjustments = []
    investing_items = []
    financing_items = []

    for r in rows:
        acc_type = r["type"]
        subtype = r["subtype"] or ""
        dr = float(r["dr"] or 0.0)
        cr = float(r["cr"] or 0.0)

        # Cash impact of change in a non-cash account:
        # Increase in Asset (dr > cr) uses cash (cr - dr < 0)
        # Increase in Liability/Equity (cr > dr) provides cash (cr - dr > 0)
        cash_impact = round(cr - dr, 2)
        if abs(cash_impact) < 0.005:
            continue

        # Non-cash depreciation expense (already deducted in Net Income, add back if contra-asset / depreciation)
        if acc_type in ("Revenue", "Expense"):
            continue

        if subtype in ("Fixed Asset", "Non-Current Asset"):
            if "depreciation" in r["name"].lower():
                operating_adjustments.append(
                    {
                        "account_id": r["id"],
                        "code": r["code"],
                        "name": f"{r['name']} (Non-cash adjustment)",
                        "amount": cash_impact,
                    }
                )
            else:
                investing_items.append(
                    {
                        "account_id": r["id"],
                        "code": r["code"],
                        "name": r["name"],
                        "amount": cash_impact,
                    }
                )
        elif acc_type == "Equity" or subtype in ("Long-Term Liability", "Loan"):
            financing_items.append(
                {
                    "account_id": r["id"],
                    "code": r["code"],
                    "name": r["name"],
                    "amount": cash_impact,
                }
            )
        else:
            # Working capital (AR, Inventory, Prepaids, AP, Credit Cards, Tax/Payroll Liabilities)
            operating_adjustments.append(
                {
                    "account_id": r["id"],
                    "code": r["code"],
                    "name": f"Change in {r['name']}",
                    "amount": cash_impact,
                }
            )

    net_operating = round(
        net_income + sum(x["amount"] for x in operating_adjustments), 2
    )
    net_investing = round(sum(x["amount"] for x in investing_items), 2)
    net_financing = round(sum(x["amount"] for x in financing_items), 2)
    net_change_in_cash = round(net_operating + net_investing + net_financing, 2)

    return {
        "start_date": start_date,
        "end_date": end_date,
        "net_income": net_income,
        "operating_adjustments": operating_adjustments,
        "net_cash_operating": net_operating,
        "investing_items": investing_items,
        "net_cash_investing": net_investing,
        "financing_items": financing_items,
        "net_cash_financing": net_financing,
        "beginning_cash": beginning_cash,
        "net_change_in_cash": net_change_in_cash,
        "ending_cash": ending_cash,
    }


def get_aging_report(conn: sqlite3.Connection, as_of_date: str) -> dict[str, Any]:
    """
    Computes AR Aging (open customer invoices) and AP Aging (open vendor bills)
    as of as_of_date across Current, 1-30, 31-60, 61-90, and 90+ days past due.
    """
    try:
        ref_date = datetime.date.fromisoformat(as_of_date[:10])
    except Exception:
        ref_date = datetime.date.today()

    def _bucket_items(rows: list[sqlite3.Row], party_col: str, num_col: str) -> dict[str, Any]:
        by_party: dict[str, dict[str, Any]] = {}
        details = []
        totals = {
            "current": 0.0,
            "days_1_30": 0.0,
            "days_31_60": 0.0,
            "days_61_90": 0.0,
            "days_90_plus": 0.0,
            "total": 0.0,
        }

        for r in rows:
            bal = round(float(r["total"] or 0.0) - float(r["amount_paid"] or 0.0), 2)
            if bal <= 0.005:
                continue
            party = r[party_col] or "Unknown"
            due_str = r["due_date"] or r["issue_date"] or as_of_date
            try:
                due_dt = datetime.date.fromisoformat(str(due_str)[:10])
                days_overdue = (ref_date - due_dt).days
            except Exception:
                days_overdue = 0

            if days_overdue <= 0:
                bkey = "current"
            elif days_overdue <= 30:
                bkey = "days_1_30"
            elif days_overdue <= 60:
                bkey = "days_31_60"
            elif days_overdue <= 90:
                bkey = "days_61_90"
            else:
                bkey = "days_90_plus"

            if party not in by_party:
                by_party[party] = {
                    "party_name": party,
                    "current": 0.0,
                    "days_1_30": 0.0,
                    "days_31_60": 0.0,
                    "days_61_90": 0.0,
                    "days_90_plus": 0.0,
                    "total": 0.0,
                }
            by_party[party][bkey] = round(by_party[party][bkey] + bal, 2)
            by_party[party]["total"] = round(by_party[party]["total"] + bal, 2)
            totals[bkey] = round(totals[bkey] + bal, 2)
            totals["total"] = round(totals["total"] + bal, 2)

            details.append(
                {
                    "id": r["id"],
                    "doc_number": r[num_col],
                    "party_name": party,
                    "issue_date": r["issue_date"],
                    "due_date": r["due_date"],
                    "days_overdue": max(0, days_overdue),
                    "bucket": bkey,
                    "balance_due": bal,
                }
            )

        summary_rows = sorted(by_party.values(), key=lambda x: (-x["total"], x["party_name"]))
        return {
            "summary": summary_rows,
            "details": details,
            "totals": totals,
        }

    inv_rows = conn.execute(
        """
        SELECT id, invoice_number, customer_name, issue_date, due_date, total, amount_paid
        FROM invoices
        WHERE status != 'void' AND status != 'paid' AND issue_date <= ?
        ORDER BY due_date ASC
        """,
        (as_of_date,),
    ).fetchall()

    bill_rows = conn.execute(
        """
        SELECT id, bill_number, vendor_name, issue_date, due_date, total, amount_paid
        FROM bills
        WHERE status != 'void' AND status != 'paid' AND issue_date <= ?
        ORDER BY due_date ASC
        """,
        (as_of_date,),
    ).fetchall()

    return {
        "as_of_date": as_of_date,
        "ar_aging": _bucket_items(inv_rows, "customer_name", "invoice_number"),
        "ap_aging": _bucket_items(bill_rows, "vendor_name", "bill_number"),
    }


# ==============================================================================
# Month-End Closing Checklist & Branded Management Pack (Board Pack)
# ==============================================================================

def update_client_closing_checklist(
    client_id: str, step_key: str, checked: bool
) -> dict[str, Any]:
    valid_keys = {
        "statement_uploaded",
        "feed_categorized",
        "bank_reconciled",
        "reports_reviewed",
        "pack_sent",
    }
    if step_key not in valid_keys:
        raise ValueError(f"Invalid checklist step: {step_key}")

    firm_reg = _db.load_firm_registry()
    target = None
    if client_id == _db.MY_FIRM_ID:
        target = firm_reg["my_firm"]
    else:
        for c in firm_reg.get("clients", []):
            if c.get("id") == client_id:
                target = c
                break
    if not target:
        raise ValueError("Client not found.")

    chk = dict(target.get("closing_checklist") or {})
    chk[step_key] = bool(checked)
    target["closing_checklist"] = chk
    _db.save_firm_registry(firm_reg)
    return {"client_id": client_id, "closing_checklist": chk}


def save_client_management_notes(client_id: str, notes: str) -> dict[str, Any]:
    firm_reg = _db.load_firm_registry()
    cid = client_id or _db.load_registry().get("active_client_id")
    if cid == _db.MY_FIRM_ID:
        firm_reg["my_firm"]["management_notes"] = str(notes or "").strip()
    else:
        for c in firm_reg.get("clients", []):
            if c.get("id") == cid:
                c["management_notes"] = str(notes or "").strip()
    _db.save_firm_registry(firm_reg)
    return {"client_id": cid, "management_notes": str(notes or "").strip()}


def get_management_pack(
    conn: sqlite3.Connection, start_date: str, end_date: str
) -> dict[str, Any]:
    reg = _db.load_registry()
    cid = reg.get("active_client_id")
    company = (
        reg.get("my_firm")
        if cid == _db.MY_FIRM_ID
        else next((c for c in reg.get("clients", []) if c.get("id") == cid), {})
    )
    pnl = get_income_statement(conn, start_date, end_date)
    bs = get_balance_sheet(conn, end_date)
    cf = get_cash_flow_statement(conn, start_date, end_date)
    aging = get_aging_report(conn, end_date)
    return {
        "company": company,
        "firm_name": reg.get("firm_name", "Harness Accounting Practice"),
        "start_date": start_date,
        "end_date": end_date,
        "management_notes": (company or {}).get("management_notes") or "",
        "pnl": pnl,
        "balance_sheet": bs,
        "cash_flow": cf,
        "aging": aging,
    }
