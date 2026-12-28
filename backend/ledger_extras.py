"""Fixed Assets, Bulk Reclassification, WHT Receivable Register, Credit Notes, Retainers & IAS 21 FX Revaluation."""

from __future__ import annotations

import datetime
import sqlite3
from typing import Any

from backend import database as _db
from backend import statutory


# ==============================================================================
# Fixed Asset Register, Depreciation & Bulk Reclassify Transactions
# ==============================================================================

def _ensure_fixed_asset_accounts(conn: sqlite3.Connection) -> dict[str, int]:
    required = [
        ("1500", "Computer & Office Equipment", "Asset", "Fixed Asset", "Laptops, monitors, furniture, equipment"),
        ("1590", "Accumulated Depreciation", "Asset", "Fixed Asset", "Accumulated depreciation on fixed assets"),
        ("6800", "Depreciation Expense", "Expense", "Operating Expense", "Periodic depreciation of fixed assets"),
    ]
    ids = {}
    for code, name, acc_type, subtype, desc in required:
        row = conn.execute("SELECT id FROM accounts WHERE code = ?", (code,)).fetchone()
        if row:
            ids[code] = int(row["id"])
        else:
            cur = conn.execute(
                """
                INSERT INTO accounts (code, name, type, subtype, description, is_system, is_active)
                VALUES (?, ?, ?, ?, ?, 0, 1)
                """,
                (code, name, acc_type, subtype, desc),
            )
            ids[code] = int(cur.lastrowid)
    conn.commit()
    return ids


def get_fixed_assets(conn: sqlite3.Connection) -> dict[str, Any]:
    _db._ensure_extra_tables(conn)
    rows = conn.execute(
        "SELECT * FROM fixed_assets ORDER BY purchase_date DESC, id DESC"
    ).fetchall()
    assets = []
    total_cost = 0.0
    total_accum = 0.0
    total_nbv = 0.0
    total_monthly_dep = 0.0

    for r in rows:
        d = dict(r)
        cost = round(float(d.get("cost") or 0.0), 2)
        salvage = round(float(d.get("salvage_value") or 0.0), 2)
        life_yrs = max(0.5, float(d.get("useful_life_years") or 4.0))
        accum = round(float(d.get("accumulated_depreciation") or 0.0), 2)
        depreciable = max(0.0, round(cost - salvage, 2))
        annual_dep = round(depreciable / life_yrs, 2)
        monthly_dep = round(annual_dep / 12.0, 2)
        nbv = round(max(salvage, cost - accum), 2)
        rem_depreciable = max(0.0, round(depreciable - accum, 2))
        eff_monthly = round(min(monthly_dep, rem_depreciable), 2) if d.get("status") == "active" else 0.0

        d["annual_depreciation"] = annual_dep
        d["monthly_depreciation"] = eff_monthly
        d["net_book_value"] = nbv
        assets.append(d)

        if d.get("status") == "active":
            total_cost = round(total_cost + cost, 2)
            total_accum = round(total_accum + accum, 2)
            total_nbv = round(total_nbv + nbv, 2)
            total_monthly_dep = round(total_monthly_dep + eff_monthly, 2)

    return {
        "assets": assets,
        "totals": {
            "total_cost": total_cost,
            "total_accumulated_depreciation": total_accum,
            "total_net_book_value": total_nbv,
            "total_monthly_depreciation": total_monthly_dep,
        },
    }


def create_fixed_asset(
    conn: sqlite3.Connection,
    asset_code: str,
    asset_name: str,
    category: str,
    purchase_date: str,
    cost: float,
    salvage_value: float = 0.0,
    useful_life_years: float = 4.0,
) -> dict[str, Any]:
    _db._ensure_extra_tables(conn)
    name = str(asset_name or "").strip()
    code = str(asset_code or "").strip() or f"FA-{datetime.date.today().strftime('%Y%m')}"
    if not name:
        raise ValueError("Asset name is required.")
    c_val = round(float(cost or 0.0), 2)
    if c_val <= 0:
        raise ValueError("Purchase cost must be greater than zero.")
    s_val = max(0.0, round(float(salvage_value or 0.0), 2))
    life = max(0.5, float(useful_life_years or 4.0))

    cur = conn.execute(
        """
        INSERT INTO fixed_assets
            (asset_code, asset_name, category, purchase_date, cost, salvage_value, useful_life_years, accumulated_depreciation, status)
        VALUES (?, ?, ?, ?, ?, ?, ?, 0.0, 'active')
        """,
        (code, name, category or "Equipment", purchase_date, c_val, s_val, life),
    )
    conn.commit()
    return {"asset_id": int(cur.lastrowid)}


def post_fixed_asset_depreciation(
    conn: sqlite3.Connection,
    dep_date: str,
    period_months: int = 1,
    reference: str = "",
) -> dict[str, Any]:
    _db._ensure_extra_tables(conn)
    fa_data = get_fixed_assets(conn)
    months = max(1, min(12, int(period_months or 1)))
    acc_ids = _ensure_fixed_asset_accounts(conn)

    total_dep = 0.0
    updated_count = 0
    for a in fa_data["assets"]:
        if a.get("status") != "active":
            continue
        cost = float(a["cost"] or 0.0)
        salvage = float(a["salvage_value"] or 0.0)
        accum = float(a["accumulated_depreciation"] or 0.0)
        rem = max(0.0, round((cost - salvage) - accum, 2))
        if rem <= 0.009:
            continue
        amt = round(min(rem, float(a["monthly_depreciation"] or 0.0) * months), 2)
        if amt <= 0:
            continue
        new_accum = round(accum + amt, 2)
        conn.execute(
            "UPDATE fixed_assets SET accumulated_depreciation = ?, last_depreciation_date = ? WHERE id = ?",
            (new_accum, dep_date, a["id"]),
        )
        total_dep = round(total_dep + amt, 2)
        updated_count += 1

    if total_dep <= 0:
        raise ValueError("No active fixed assets have remaining depreciable value.")

    ref = reference.strip() or f"DEP-{dep_date[:7]}"
    je_id = _db.create_journal_entry(
        conn,
        entry_date=dep_date,
        reference=ref,
        memo=f"Straight-line depreciation ({months} month{'s' if months != 1 else ''}) across {updated_count} fixed asset(s)",
        payee="Fixed Asset Depreciation",
        lines=[
            {
                "account_id": acc_ids["6800"],
                "description": f"Depreciation expense ({updated_count} assets)",
                "debit": total_dep,
                "credit": 0.0,
            },
            {
                "account_id": acc_ids["1590"],
                "description": f"Accumulated depreciation ({updated_count} assets)",
                "debit": 0.0,
                "credit": total_dep,
            },
        ],
    )
    return {"journal_entry_id": je_id, "total_depreciation": total_dep, "assets_depreciated": updated_count}


def get_reclassify_lines(
    conn: sqlite3.Connection,
    start_date: str,
    end_date: str,
    account_id: int | None = None,
    search: str = "",
) -> dict[str, Any]:
    """
    Returns non-bank journal lines for bulk reclassification (QuickBooks Accountant 'Reclassify Transactions').
    """
    sql = """
        SELECT
            jl.id AS line_id,
            jl.journal_entry_id,
            je.entry_date,
            je.reference,
            je.payee,
            je.memo,
            jl.description,
            jl.debit,
            jl.credit,
            jl.account_id,
            a.code AS account_code,
            a.name AS account_name,
            a.type AS account_type,
            a.subtype AS account_subtype
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.journal_entry_id
        JOIN accounts a ON a.id = jl.account_id
        WHERE je.entry_date >= ? AND je.entry_date <= ?
          AND a.subtype NOT IN ('Bank', 'Credit Card', 'Accounts Receivable', 'Accounts Payable')
    """
    params: list[Any] = [start_date, end_date]
    if account_id:
        sql += " AND jl.account_id = ?"
        params.append(int(account_id))
    if search.strip():
        q = f"%{search.strip().lower()}%"
        sql += " AND (lower(je.payee) LIKE ? OR lower(je.memo) LIKE ? OR lower(jl.description) LIKE ? OR lower(a.name) LIKE ?)"
        params.extend([q, q, q, q])
    sql += " ORDER BY je.entry_date DESC, jl.id DESC LIMIT 250"
    rows = conn.execute(sql, params).fetchall()
    return {"lines": [dict(r) for r in rows]}


def bulk_reclassify_lines(
    conn: sqlite3.Connection,
    line_ids: list[int],
    target_account_id: int,
    new_payee: str | None = None,
    reclass_date: str | None = None,
    actor_id: str = "System / Accountant",
    reason: str = "",
) -> dict[str, Any]:
    _db._ensure_extra_tables(conn)
    clean_ids = [int(x) for x in (line_ids or []) if x]
    if not clean_ids:
        raise ValueError("Please select at least one transaction line to reclassify.")
    if not target_account_id:
        raise ValueError("Please choose a target account.")

    tgt_acc = conn.execute("SELECT id, code, name FROM accounts WHERE id = ?", (int(target_account_id),)).fetchone()
    if not tgt_acc:
        raise ValueError(f"Target account #{target_account_id} not found.")

    ph = ",".join("?" for _ in clean_ids)
    rows = conn.execute(
        f"""
        SELECT jl.id, jl.journal_entry_id, jl.account_id, jl.description, jl.contact_name,
               jl.debit, jl.credit, je.entry_date, je.reference, je.payee,
               a.code AS old_acc_code, a.name AS old_acc_name
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.journal_entry_id
        JOIN accounts a ON a.id = jl.account_id
        WHERE jl.id IN ({ph})
        ORDER BY je.entry_date ASC, jl.id ASC
        """,
        clean_ids,
    ).fetchall()

    if not rows:
        raise ValueError("Selected transaction lines could not be found.")

    entry_date = reclass_date or datetime.date.today().isoformat()
    _db.assert_period_unlocked(entry_date)

    reclass_lines = []
    before_audit = []
    total_reclass_dr = 0.0

    for r in rows:
        dr = round(float(r["debit"] or 0.0), 2)
        cr = round(float(r["credit"] or 0.0), 2)
        old_acc_id = r["account_id"]
        desc = r["description"] or f"Reclassification of {r['reference']}"

        before_audit.append({
            "line_id": r["id"],
            "journal_entry_id": r["journal_entry_id"],
            "old_account_id": old_acc_id,
            "old_account_code": r["old_acc_code"],
            "old_account_name": r["old_acc_name"],
            "debit": dr,
            "credit": cr,
            "description": desc,
        })

        if old_acc_id == int(target_account_id):
            continue

        if dr > 0:
            reclass_lines.append({
                "account_id": int(target_account_id),
                "description": f"Reclass to {tgt_acc['code']} {tgt_acc['name']} (ex Line #{r['id']}): {desc}",
                "contact_name": r["contact_name"] or new_payee or r["payee"] or "",
                "debit": dr,
                "credit": 0.0,
            })
            reclass_lines.append({
                "account_id": old_acc_id,
                "description": f"Reclass from {r['old_acc_code']} {r['old_acc_name']} (ex Line #{r['id']}): {desc}",
                "contact_name": r["contact_name"] or new_payee or r["payee"] or "",
                "debit": 0.0,
                "credit": dr,
            })
            total_reclass_dr += dr
        elif cr > 0:
            reclass_lines.append({
                "account_id": int(target_account_id),
                "description": f"Reclass to {tgt_acc['code']} {tgt_acc['name']} (ex Line #{r['id']}): {desc}",
                "contact_name": r["contact_name"] or new_payee or r["payee"] or "",
                "debit": 0.0,
                "credit": cr,
            })
            reclass_lines.append({
                "account_id": old_acc_id,
                "description": f"Reclass from {r['old_acc_code']} {r['old_acc_name']} (ex Line #{r['id']}): {desc}",
                "contact_name": r["contact_name"] or new_payee or r["payee"] or "",
                "debit": cr,
                "credit": 0.0,
            })
            total_reclass_dr += cr

    if not reclass_lines:
        raise ValueError("Selected transaction lines are already in the target account.")

    timestamp_seq = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
    recl_ref = f"JE-RECL-{timestamp_seq}"
    memo = f"Bulk Audit Reclassification of {len(clean_ids)} lines into {tgt_acc['code']} {tgt_acc['name']}" + (f": {reason}" if reason else "")

    je_id = _db.create_journal_entry(
        conn,
        entry_date=entry_date,
        reference=recl_ref,
        memo=memo,
        lines=reclass_lines,
        payee=new_payee or "Audit Reclassification",
        source_type="reclassify",
        status="POSTED",
    )

    after_audit = {
        "reclassification_journal_entry_id": je_id,
        "reference": recl_ref,
        "entry_date": entry_date,
        "target_account_id": int(target_account_id),
        "target_account_code": tgt_acc["code"],
        "target_account_name": tgt_acc["name"],
        "reclassified_lines_count": len(clean_ids),
        "total_amount": round(total_reclass_dr, 2),
    }

    _db.record_audit_log(
        conn,
        action="RECLASSIFY",
        entity_type="journal_entry",
        entity_id=je_id,
        before_json=before_audit,
        after_json=after_audit,
        actor_id=actor_id,
        reason=reason or f"Bulk audit reclassification of {len(clean_ids)} lines to {tgt_acc['code']} {tgt_acc['name']}",
    )

    return {
        "reclassified_count": len(clean_ids),
        "reclassification_journal_entry_id": je_id,
        "reference": recl_ref,
    }


# ==============================================================================
# Phase 4: WHT Receivable Register, Credit Notes, Retainers & IAS 21 FX Reval
# ==============================================================================

def get_wht_receivable_certificates(conn: sqlite3.Connection) -> dict[str, Any]:
    _db._ensure_extra_tables(conn)
    rows = [
        dict(r)
        for r in conn.execute(
            """
            SELECT c.*, i.invoice_number
            FROM wht_receivable_certificates c
            LEFT JOIN invoices i ON i.id = c.invoice_id
            ORDER BY c.payment_date DESC, c.id DESC
            """
        ).fetchall()
    ]
    total_wht = round(sum(float(r.get("wht_amount") or 0.0) for r in rows), 2)
    return {"certificates": rows, "total_wht_receivable": total_wht}


def get_customer_credits(conn: sqlite3.Connection) -> dict[str, Any]:
    _db._ensure_extra_tables(conn)
    rows = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM customer_credits ORDER BY issue_date DESC, id DESC"
        ).fetchall()
    ]
    total_open = round(sum(float(r.get("balance_remaining") or 0.0) for r in rows if r.get("status") == "open"), 2)
    return {"credits": rows, "total_open_credits": total_open}


def create_credit_note(
    conn: sqlite3.Connection,
    credit_number: str,
    customer_name: str,
    issue_date: str,
    amount: float,
    original_invoice_id: int | None = None,
    tax_code: str = "OUT_OF_SCOPE",
    reason: str = "",
    actor_id: str = "Accountant",
) -> dict[str, Any]:
    _db._ensure_extra_tables(conn)
    amt = round(float(amount or 0.0), 2)
    if amt <= 0:
        raise ValueError("Credit note amount must be greater than zero.")
    ar_acc_id = _db._get_system_account_id(conn, "1100", "Accounts Receivable")
    vat_acc_id = _db._get_system_account_id(conn, "2200", "Current Liability")
    unearned_acc_id = _db._get_system_account_id(conn, "2500", "Current Liability")
    contra_rev_acc_id = _db._get_system_account_id(conn, "4900", "Revenue")

    vat_rate = statutory.get_rate("VAT", "standard_rate", issue_date, default=0.16)
    tc = str(tax_code or "OUT_OF_SCOPE").strip().upper()
    vat_rev = round(amt * vat_rate, 2) if tc == "VAT_STANDARD" else 0.0
    total_credit = round(amt + vat_rev, 2)

    je_lines: list[dict[str, Any]] = [
        {
            "account_id": contra_rev_acc_id,
            "description": f"Credit Note {credit_number} - {reason or customer_name}",
            "contact_name": customer_name,
            "debit": amt,
            "credit": 0.0,
        }
    ]
    if vat_rev > 0:
        je_lines.append(
            {
                "account_id": vat_acc_id,
                "description": f"Credit Note {credit_number} - Output VAT reversal",
                "contact_name": customer_name,
                "debit": vat_rev,
                "credit": 0.0,
            }
        )

    applied_to_inv = 0.0
    if original_invoice_id:
        inv = conn.execute("SELECT * FROM invoices WHERE id = ?", (int(original_invoice_id),)).fetchone()
        if inv and inv["status"] == "sent":
            open_bal = round(max(0.0, float(inv["total"]) - float(inv["amount_paid"] or 0.0)), 2)
            applied_to_inv = round(min(total_credit, open_bal), 2)

    unapplied = round(total_credit - applied_to_inv, 2)
    if applied_to_inv > 0:
        je_lines.append(
            {
                "account_id": ar_acc_id,
                "description": f"Credit Note {credit_number} applied to Invoice #{original_invoice_id}",
                "contact_name": customer_name,
                "debit": 0.0,
                "credit": applied_to_inv,
            }
        )
    if unapplied > 0:
        je_lines.append(
            {
                "account_id": unearned_acc_id,
                "description": f"Unapplied customer credit {credit_number}",
                "contact_name": customer_name,
                "debit": 0.0,
                "credit": unapplied,
            }
        )

    je_id = _db.create_journal_entry(
        conn,
        entry_date=issue_date,
        reference=credit_number.strip(),
        memo=f"Credit Note {credit_number} for {customer_name}" + (f": {reason.strip()}" if reason.strip() else ""),
        payee=customer_name,
        source_type="credit_note",
        lines=je_lines,
        actor_id=actor_id,
        commit=False,
    )

    if applied_to_inv > 0 and original_invoice_id:
        inv = conn.execute("SELECT total, amount_paid FROM invoices WHERE id = ?", (int(original_invoice_id),)).fetchone()
        new_paid = round(float(inv["amount_paid"] or 0.0) + applied_to_inv, 2)
        new_status = "paid" if new_paid >= float(inv["total"]) - 0.005 else "sent"
        conn.execute(
            "UPDATE invoices SET amount_paid = ?, status = ? WHERE id = ?",
            (new_paid, new_status, int(original_invoice_id)),
        )

    status_credit = "applied" if unapplied <= 0.005 else "open"
    cur = conn.execute(
        """
        INSERT INTO customer_credits
            (credit_number, credit_type, customer_name, issue_date, original_invoice_id, amount, amount_applied, balance_remaining, status, reason, journal_entry_id)
        VALUES (?, 'credit_note', ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            credit_number.strip(),
            customer_name.strip(),
            issue_date,
            int(original_invoice_id) if original_invoice_id else None,
            total_credit,
            applied_to_inv,
            unapplied,
            status_credit,
            reason.strip(),
            je_id,
        ),
    )
    credit_id = int(cur.lastrowid)
    _db.record_audit_log(
        conn,
        action="CREATE",
        entity_type="customer_credit",
        entity_id=credit_id,
        after_json={
            "credit_number": credit_number.strip(),
            "credit_type": "credit_note",
            "customer_name": customer_name.strip(),
            "amount": total_credit,
            "applied_to_invoice": applied_to_inv,
            "balance_remaining": unapplied,
            "journal_entry_id": je_id,
        },
        reason=reason.strip() or f"Issued credit note {credit_number.strip()}",
        actor_id=actor_id,
        commit=False,
    )
    conn.commit()
    return dict(conn.execute("SELECT * FROM customer_credits WHERE id = ?", (credit_id,)).fetchone())


def create_customer_retainer(
    conn: sqlite3.Connection,
    credit_number: str,
    customer_name: str,
    issue_date: str,
    amount: float,
    deposit_account_id: int,
    reason: str = "",
    actor_id: str = "Accountant",
) -> dict[str, Any]:
    _db._ensure_extra_tables(conn)
    amt = round(float(amount or 0.0), 2)
    if amt <= 0:
        raise ValueError("Retainer deposit amount must be greater than zero.")
    unearned_acc_id = _db._get_system_account_id(conn, "2500", "Current Liability")

    je_id = _db.create_journal_entry(
        conn,
        entry_date=issue_date,
        reference=credit_number.strip(),
        memo=f"Customer Retainer / Deposit {credit_number} from {customer_name}",
        payee=customer_name,
        source_type="retainer",
        lines=[
            {
                "account_id": int(deposit_account_id),
                "description": f"Retainer deposit {credit_number} - {customer_name}",
                "contact_name": customer_name,
                "debit": amt,
                "credit": 0.0,
            },
            {
                "account_id": unearned_acc_id,
                "description": f"Unearned retainer {credit_number} - {customer_name}",
                "contact_name": customer_name,
                "debit": 0.0,
                "credit": amt,
            },
        ],
        actor_id=actor_id,
        commit=False,
    )
    cur = conn.execute(
        """
        INSERT INTO customer_credits
            (credit_number, credit_type, customer_name, issue_date, original_invoice_id, amount, amount_applied, balance_remaining, status, reason, journal_entry_id)
        VALUES (?, 'retainer', ?, ?, NULL, ?, 0.0, ?, 'open', ?, ?)
        """,
        (credit_number.strip(), customer_name.strip(), issue_date, amt, amt, reason.strip(), je_id),
    )
    credit_id = int(cur.lastrowid)
    _db.record_audit_log(
        conn,
        action="CREATE",
        entity_type="customer_credit",
        entity_id=credit_id,
        after_json={
            "credit_number": credit_number.strip(),
            "credit_type": "retainer",
            "customer_name": customer_name.strip(),
            "amount": amt,
            "journal_entry_id": je_id,
        },
        reason=reason.strip() or f"Received customer retainer {credit_number.strip()}",
        actor_id=actor_id,
        commit=False,
    )
    conn.commit()
    return dict(conn.execute("SELECT * FROM customer_credits WHERE id = ?", (credit_id,)).fetchone())


def apply_customer_credit_to_invoice(
    conn: sqlite3.Connection,
    credit_id: int,
    invoice_id: int,
    apply_date: str,
    amount_to_apply: float | None = None,
    actor_id: str = "Accountant",
) -> dict[str, Any]:
    _db._ensure_extra_tables(conn)
    cr = conn.execute("SELECT * FROM customer_credits WHERE id = ?", (int(credit_id),)).fetchone()
    if not cr or cr["status"] != "open" or float(cr["balance_remaining"]) <= 0:
        raise ValueError("Customer credit is not open or has zero remaining balance.")
    inv = conn.execute("SELECT * FROM invoices WHERE id = ?", (int(invoice_id),)).fetchone()
    if not inv or inv["status"] != "sent":
        raise ValueError("Target invoice must be open ('sent') to apply a customer credit.")

    inv_open = round(max(0.0, float(inv["total"]) - float(inv["amount_paid"] or 0.0)), 2)
    cr_open = round(float(cr["balance_remaining"]), 2)
    req_amt = round(float(amount_to_apply), 2) if amount_to_apply is not None else min(inv_open, cr_open)
    apply_amt = round(min(req_amt, inv_open, cr_open), 2)
    if apply_amt <= 0:
        raise ValueError("Amount to apply must be greater than zero.")

    ar_acc_id = _db._get_system_account_id(conn, "1100", "Accounts Receivable")
    unearned_acc_id = _db._get_system_account_id(conn, "2500", "Current Liability")

    je_id = _db.create_journal_entry(
        conn,
        entry_date=apply_date,
        reference=f"APP-{cr['credit_number']}",
        memo=f"Apply {cr['credit_type']} {cr['credit_number']} to {inv['invoice_number']}",
        payee=inv["customer_name"],
        source_type="credit_application",
        lines=[
            {
                "account_id": unearned_acc_id,
                "description": f"Apply {cr['credit_number']} to {inv['invoice_number']}",
                "contact_name": inv["customer_name"],
                "debit": apply_amt,
                "credit": 0.0,
            },
            {
                "account_id": ar_acc_id,
                "description": f"Credit applied from {cr['credit_number']}",
                "contact_name": inv["customer_name"],
                "debit": 0.0,
                "credit": apply_amt,
            },
        ],
        actor_id=actor_id,
        commit=False,
    )

    new_cr_applied = round(float(cr["amount_applied"]) + apply_amt, 2)
    new_cr_rem = round(max(0.0, float(cr["amount"]) - new_cr_applied), 2)
    new_cr_status = "applied" if new_cr_rem <= 0.005 else "open"
    conn.execute(
        "UPDATE customer_credits SET amount_applied = ?, balance_remaining = ?, status = ? WHERE id = ?",
        (new_cr_applied, new_cr_rem, new_cr_status, int(credit_id)),
    )

    new_inv_paid = round(float(inv["amount_paid"] or 0.0) + apply_amt, 2)
    new_inv_status = "paid" if new_inv_paid >= float(inv["total"]) - 0.005 else "sent"
    conn.execute(
        "UPDATE invoices SET amount_paid = ?, status = ?, paid_date = CASE WHEN ? = 'paid' THEN ? ELSE paid_date END WHERE id = ?",
        (new_inv_paid, new_inv_status, new_inv_status, apply_date, int(invoice_id)),
    )
    _db.record_audit_log(
        conn,
        action="UPDATE",
        entity_type="customer_credit",
        entity_id=credit_id,
        before_json={"balance_remaining": cr_open, "invoice_paid": float(inv["amount_paid"] or 0.0)},
        after_json={"applied_amount": apply_amt, "balance_remaining": new_cr_rem, "invoice_id": invoice_id, "journal_entry_id": je_id},
        reason=f"Applied {cr['credit_number']} to invoice {inv['invoice_number']}",
        actor_id=actor_id,
        commit=False,
    )
    conn.commit()
    return {"journal_entry_id": je_id, "applied_amount": apply_amt, "credit_balance_remaining": new_cr_rem, "invoice_status": new_inv_status}


def get_fx_revaluation_preview(
    conn: sqlite3.Connection,
    as_of_date: str,
    currency: str,
    closing_fx_rate: float,
) -> dict[str, Any]:
    """IAS 21.23 preview of unrealized FX gain/loss on open foreign-currency AR invoices and AP bills."""
    _db._ensure_extra_tables(conn)
    curr = str(currency or "USD").strip().upper()
    rate = float(closing_fx_rate or 0.0)
    if rate <= 0:
        raise ValueError("Closing FX rate must be greater than zero.")

    items: list[dict[str, Any]] = []
    total_gain_loss = 0.0

    # Open AR invoices in foreign currency
    inv_rows = conn.execute(
        """
        SELECT id, invoice_number, customer_name, issue_date, total, amount_paid, currency, fx_rate, foreign_total
        FROM invoices
        WHERE status = 'sent' AND UPPER(currency) = ? AND foreign_total > 0 AND issue_date <= ?
        ORDER BY issue_date ASC
        """,
        (curr, as_of_date),
    ).fetchall()
    for r in inv_rows:
        open_home = round(max(0.0, float(r["total"]) - float(r["amount_paid"] or 0.0)), 2)
        if open_home <= 0:
            continue
        ratio = open_home / float(r["total"]) if float(r["total"]) > 0 else 1.0
        open_foreign = round(float(r["foreign_total"]) * ratio, 2)
        revalued_home = round(open_foreign * rate, 2)
        diff = round(revalued_home - open_home, 2)  # positive = FX gain on AR asset
        total_gain_loss = round(total_gain_loss + diff, 2)
        items.append(
            {
                "type": "AR_INVOICE",
                "id": int(r["id"]),
                "number": r["invoice_number"],
                "party": r["customer_name"],
                "issue_date": r["issue_date"],
                "currency": curr,
                "booked_fx_rate": float(r["fx_rate"]),
                "open_foreign": open_foreign,
                "booked_home": open_home,
                "revalued_home": revalued_home,
                "unrealized_gain_loss": diff,
            }
        )

    # Open AP bills in foreign currency
    bill_rows = conn.execute(
        """
        SELECT id, bill_number, vendor_name, issue_date, total, amount_paid, currency, fx_rate, foreign_total
        FROM bills
        WHERE status = 'open' AND UPPER(currency) = ? AND foreign_total > 0 AND issue_date <= ?
        ORDER BY issue_date ASC
        """,
        (curr, as_of_date),
    ).fetchall()
    for r in bill_rows:
        open_home = round(max(0.0, float(r["total"]) - float(r["amount_paid"] or 0.0)), 2)
        if open_home <= 0:
            continue
        ratio = open_home / float(r["total"]) if float(r["total"]) > 0 else 1.0
        open_foreign = round(float(r["foreign_total"]) * ratio, 2)
        revalued_home = round(open_foreign * rate, 2)
        diff = round(open_home - revalued_home, 2)  # positive = FX gain (liability shrunk)
        total_gain_loss = round(total_gain_loss + diff, 2)
        items.append(
            {
                "type": "AP_BILL",
                "id": int(r["id"]),
                "number": r["bill_number"],
                "party": r["vendor_name"],
                "issue_date": r["issue_date"],
                "currency": curr,
                "booked_fx_rate": float(r["fx_rate"]),
                "open_foreign": open_foreign,
                "booked_home": open_home,
                "revalued_home": revalued_home,
                "unrealized_gain_loss": diff,
            }
        )

    return {
        "as_of_date": as_of_date,
        "currency": curr,
        "closing_fx_rate": rate,
        "items": items,
        "net_unrealized_gain_loss": total_gain_loss,
    }


def post_fx_revaluation(
    conn: sqlite3.Connection,
    as_of_date: str,
    currency: str,
    closing_fx_rate: float,
    reference: str = "",
    actor_id: str = "Accountant",
) -> dict[str, Any]:
    preview = get_fx_revaluation_preview(conn, as_of_date, currency, closing_fx_rate)
    items = preview["items"]
    if not items:
        raise ValueError(f"No open {currency} monetary items (AR/AP) found as of {as_of_date}.")

    ar_acc_id = _db._get_system_account_id(conn, "1100", "Accounts Receivable")
    ap_acc_id = _db._get_system_account_id(conn, "2000", "Accounts Payable")
    stat_accs = _db._ensure_statutory_payroll_accounts(conn)
    fx_gain_acc_id = stat_accs["4850"]
    fx_loss_acc_id = stat_accs["6950"]

    ar_adj = round(sum(it["unrealized_gain_loss"] for it in items if it["type"] == "AR_INVOICE"), 2)
    ap_adj = round(sum(it["unrealized_gain_loss"] for it in items if it["type"] == "AP_BILL"), 2)
    net_gl = round(ar_adj + ap_adj, 2)
    if abs(ar_adj) < 0.005 and abs(ap_adj) < 0.005:
        raise ValueError("Unrealized FX difference is zero at the specified closing rate.")

    je_lines: list[dict[str, Any]] = []
    if ar_adj > 0:
        je_lines.append({"account_id": ar_acc_id, "description": f"IAS 21 AR Revaluation ({currency} @ {closing_fx_rate})", "debit": ar_adj, "credit": 0.0})
    elif ar_adj < 0:
        je_lines.append({"account_id": ar_acc_id, "description": f"IAS 21 AR Revaluation ({currency} @ {closing_fx_rate})", "debit": 0.0, "credit": abs(ar_adj)})

    if ap_adj > 0:
        je_lines.append({"account_id": ap_acc_id, "description": f"IAS 21 AP Revaluation ({currency} @ {closing_fx_rate})", "debit": ap_adj, "credit": 0.0})
    elif ap_adj < 0:
        je_lines.append({"account_id": ap_acc_id, "description": f"IAS 21 AP Revaluation ({currency} @ {closing_fx_rate})", "debit": 0.0, "credit": abs(ap_adj)})

    if net_gl > 0:
        je_lines.append({"account_id": fx_gain_acc_id, "description": f"Unrealized FX Gain (IAS 21) {currency} @ {closing_fx_rate}", "debit": 0.0, "credit": net_gl})
    elif net_gl < 0:
        je_lines.append({"account_id": fx_loss_acc_id, "description": f"Unrealized FX Loss (IAS 21) {currency} @ {closing_fx_rate}", "debit": abs(net_gl), "credit": 0.0})

    ref = reference.strip() or f"FX-REVAL-{currency}-{as_of_date[:7]}"
    je_id = _db.create_journal_entry(
        conn,
        entry_date=as_of_date,
        reference=ref,
        memo=f"IAS 21 Period-End FX Revaluation ({currency} @ {closing_fx_rate})",
        payee="IAS 21 FX Revaluation",
        source_type="fx_revaluation",
        lines=je_lines,
        actor_id=actor_id,
        commit=False,
    )
    conn.execute(
        """
        INSERT INTO fx_revaluations (as_of_date, currency, closing_fx_rate, net_gain_loss, items_count, journal_entry_id)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (as_of_date, preview["currency"], float(closing_fx_rate), net_gl, len(items), je_id),
    )
    conn.commit()
    return {"journal_entry_id": je_id, "reference": ref, "net_unrealized_gain_loss": net_gl, "items_count": len(items)}
