"""Phase 3: ZRA / NAPSA / NHIMA Compliance Calendar & Firm Deadlines Engine."""

from __future__ import annotations

import datetime
import sqlite3
from pathlib import Path
from typing import Any

from backend import database as _db
from backend import statutory


# ==============================================================================
# Phase 3: ZRA / NAPSA / NHIMA Compliance Calendar & Firm Deadlines Engine
# ==============================================================================

COMPLIANCE_TAX_META: dict[str, dict[str, Any]] = {
    "PAYE": {"label": "ZRA PAYE Return", "authority": "ZRA", "worksheet_tab": "payroll", "default_due_day": 10},
    "SDL": {"label": "Skills Development Levy (SDL)", "authority": "ZRA", "worksheet_tab": "payroll", "default_due_day": 10},
    "NAPSA": {"label": "NAPSA Monthly Contributions", "authority": "NAPSA", "worksheet_tab": "payroll", "default_due_day": 10},
    "NHIMA": {"label": "NHIMA Health Insurance", "authority": "NHIMA", "worksheet_tab": "payroll", "default_due_day": 10},
    "WHT": {"label": "ZRA Withholding Tax (WHT)", "authority": "ZRA", "worksheet_tab": "tax", "default_due_day": 14},
    "TOT": {"label": "ZRA Turnover Tax (TOT)", "authority": "ZRA", "worksheet_tab": "tax", "default_due_day": 14},
    "VAT": {"label": "ZRA Value Added Tax (VAT)", "authority": "ZRA", "worksheet_tab": "tax", "default_due_day": 18},
}


def _month_date_bounds(year: int, month: int) -> tuple[str, str]:
    import calendar as _cal

    last_day = _cal.monthrange(year, month)[1]
    return f"{year:04d}-{month:02d}-01", f"{year:04d}-{month:02d}-{last_day:02d}"


def _prev_year_month(year: int, month: int) -> tuple[int, int]:
    if month == 1:
        return year - 1, 12
    return year, month - 1


def _estimate_period_tax_amounts(
    conn: sqlite3.Connection,
    period_year: int,
    period_month_num: int,
    firm_db_path: Path | str | None = None,
) -> dict[str, float]:
    p_start, p_end = _month_date_bounds(period_year, period_month_num)
    p_ym = f"{period_year:04d}-{period_month_num:02d}"

    # 1. VAT, TOT, WHT from ZRA Tax Summary (prefers posted Control accounts 2200/2250 when present)
    tax_sum = _db.get_zra_tax_summary(conn, p_start, p_end, firm_db_path=firm_db_path)
    vat_info = tax_sum.get("vat") or {}
    tot_info = tax_sum.get("turnover_tax") or {}
    wht_info = tax_sum.get("withholding_tax") or {}

    vat_est = float(vat_info["posted_net_vat_payable"]) if vat_info.get("has_posted_vat") else float(vat_info.get("net_vat_payable") or 0.0)
    tot_est = float(tot_info.get("tax_payable") or 0.0) if tot_info.get("is_eligible") else 0.0
    wht_est = float(wht_info["posted_wht_payable"]) if float(wht_info.get("posted_wht_payable") or 0.0) > 0 else float(wht_info.get("wht_payable") or 0.0)

    # 2. PAYE, NAPSA, NHIMA, SDL from persisted payroll_runs for p_ym, with fallback to GL payable lines
    pr_row = conn.execute(
        """
        SELECT
            COALESCE(SUM(total_paye), 0.0) AS paye,
            COALESCE(SUM(total_napsa_ee + total_napsa_er), 0.0) AS napsa,
            COALESCE(SUM(total_nhima_ee + total_nhima_er), 0.0) AS nhima,
            COALESCE(SUM(total_sdl_er), 0.0) AS sdl,
            COUNT(*) AS cnt
        FROM payroll_runs
        WHERE pay_month = ?
        """,
        (p_ym,),
    ).fetchone()

    if pr_row and int(pr_row["cnt"] or 0) > 0:
        paye_est = round(float(pr_row["paye"] or 0.0), 2)
        napsa_est = round(float(pr_row["napsa"] or 0.0), 2)
        nhima_est = round(float(pr_row["nhima"] or 0.0), 2)
        sdl_est = round(float(pr_row["sdl"] or 0.0), 2)
    else:
        gl_rows = conn.execute(
            """
            SELECT a.code, COALESCE(SUM(jl.credit), 0.0) AS cr
            FROM journal_lines jl
            JOIN journal_entries je ON je.id = jl.journal_entry_id
            JOIN accounts a ON a.id = jl.account_id
            WHERE a.code IN ('2210', '2220', '2230', '2240')
              AND je.entry_date >= ? AND je.entry_date <= ?
              AND COALESCE(je.is_reversed, 0) = 0
              AND je.source_type != 'reversal'
            GROUP BY a.code
            """,
            (p_start, p_end),
        ).fetchall()
        by_code = {r["code"]: round(float(r["cr"] or 0.0), 2) for r in gl_rows}
        paye_est = by_code.get("2210", 0.0)
        napsa_est = by_code.get("2220", 0.0)
        nhima_est = by_code.get("2230", 0.0)
        sdl_est = by_code.get("2240", 0.0)

    return {
        "VAT": round(vat_est, 2),
        "TOT": round(tot_est, 2),
        "WHT": round(wht_est, 2),
        "PAYE": paye_est,
        "NAPSA": napsa_est,
        "NHIMA": nhima_est,
        "SDL": sdl_est,
    }


def get_client_compliance_calendar(
    conn: sqlite3.Connection,
    year: int,
    month: int,
    today_iso: str | None = None,
    firm_db_path: Path | str | None = None,
) -> dict[str, Any]:
    """
    Generate the monthly compliance obligations due in `(year, month)` for a single client.
    Due days are pulled strictly from Phase 1 `statutory.get_rate(tax_code, 'due_day', as_of_date)`.
    Only taxes the client is registered for are generated.
    """
    import calendar as _cal

    _db._ensure_extra_tables(conn)
    today_d = datetime.date.fromisoformat((today_iso or datetime.date.today().isoformat())[:10])
    p_year, p_month_num = _prev_year_month(year, month)
    period_ym = f"{p_year:04d}-{p_month_num:02d}"
    _, period_end_iso = _month_date_bounds(p_year, p_month_num)
    max_day_in_due_month = _cal.monthrange(year, month)[1]

    profile = _db.get_client_tax_profile(conn)
    vat_reg = int(profile.get("vat_registered") or 0) == 1
    tot_elig = int(profile.get("eligible_for_tot") or 0) == 1
    has_emp = int(profile.get("has_employees") if profile.get("has_employees") is not None else 1) == 1
    wht_ag = (int(profile.get("wht_agent") if profile.get("wht_agent") is not None else 1) == 1) or (
        int(profile.get("is_appointed_rent_wht_agent") or 0) == 1
    )

    registered_taxes: list[str] = []
    if has_emp:
        registered_taxes.extend(["PAYE", "SDL", "NAPSA", "NHIMA"])
    if wht_ag:
        registered_taxes.append("WHT")
    if tot_elig:
        registered_taxes.append("TOT")
    if vat_reg:
        registered_taxes.append("VAT")

    estimates = _estimate_period_tax_amounts(conn, p_year, p_month_num, firm_db_path=firm_db_path)

    existing_filings = {
        r["tax_code"]: dict(r)
        for r in conn.execute(
            "SELECT * FROM compliance_filings WHERE period_month = ?", (period_ym,)
        ).fetchall()
    }

    obligations: list[dict[str, Any]] = []
    counts = {"total": 0, "filed": 0, "overdue": 0, "due_soon": 0, "upcoming": 0}

    for tax_code in registered_taxes:
        meta = COMPLIANCE_TAX_META[tax_code]
        due_day_val = int(
            statutory.get_rate(
                tax_code,
                "due_day",
                period_end_iso,
                default=meta["default_due_day"],
                firm_db_path=firm_db_path,
            )
        )
        clamped_day = max(1, min(due_day_val, max_day_in_due_month))
        due_d = datetime.date(year, month, clamped_day)
        due_iso = due_d.isoformat()

        filing = existing_filings.get(tax_code)
        is_filed = bool(filing and filing.get("status") == "filed")
        days_until = (due_d - today_d).days

        if is_filed:
            urgency = "filed"
            counts["filed"] += 1
        elif days_until < 0:
            urgency = "overdue"
            counts["overdue"] += 1
        elif days_until <= 3:
            urgency = "due_soon"
            counts["due_soon"] += 1
        else:
            urgency = "upcoming"
            counts["upcoming"] += 1
        counts["total"] += 1

        obligations.append(
            {
                "tax_code": tax_code,
                "label": meta["label"],
                "authority": meta["authority"],
                "worksheet_tab": meta["worksheet_tab"],
                "period_month": period_ym,
                "due_date": due_iso,
                "due_day": clamped_day,
                "days_until_due": days_until,
                "amount_estimate": estimates.get(tax_code, 0.0),
                "status": "filed" if is_filed else "pending",
                "urgency": urgency,
                "filed_date": filing.get("filed_date") if filing else None,
                "payment_reference": filing.get("payment_reference") if filing else "",
                "amount_filed": float(filing.get("amount_filed") or 0.0) if filing else 0.0,
                "notes": filing.get("notes") if filing else "",
            }
        )

    obligations.sort(key=lambda x: (x["due_date"], x["tax_code"]))
    return {
        "year": year,
        "month": month,
        "due_month": f"{year:04d}-{month:02d}",
        "period_month": period_ym,
        "today": today_d.isoformat(),
        "profile": {
            "vat_registered": 1 if vat_reg else 0,
            "eligible_for_tot": 1 if tot_elig else 0,
            "has_employees": 1 if has_emp else 0,
            "wht_agent": 1 if wht_ag else 0,
            "is_appointed_rent_wht_agent": int(profile.get("is_appointed_rent_wht_agent") or 0),
        },
        "obligations": obligations,
        "summary": counts,
    }


def mark_compliance_obligation(
    conn: sqlite3.Connection,
    period_month: str,
    tax_code: str,
    status: str = "filed",
    due_date: str = "",
    filed_date: str | None = None,
    payment_reference: str = "",
    amount_filed: float = 0.0,
    notes: str = "",
    actor_id: str = "Accountant",
) -> dict[str, Any]:
    _db._ensure_extra_tables(conn)
    tc = str(tax_code or "").strip().upper()
    if tc not in COMPLIANCE_TAX_META:
        raise ValueError(f"Unknown tax code '{tax_code}'.")
    st = str(status or "filed").strip().lower()
    if st not in ("pending", "filed"):
        raise ValueError("Status must be 'pending' or 'filed'.")
    pm = str(period_month or "").strip()[:7]
    if len(pm) != 7 or pm[4] != "-":
        raise ValueError("period_month must be in YYYY-MM format.")

    old_row = conn.execute(
        "SELECT * FROM compliance_filings WHERE period_month = ? AND tax_code = ?",
        (pm, tc),
    ).fetchone()
    old_dict = dict(old_row) if old_row else None

    eff_filed_date = (filed_date or datetime.date.today().isoformat())[:10] if st == "filed" else None
    eff_due = due_date or (old_dict["due_date"] if old_dict else f"{pm}-10")

    conn.execute(
        """
        INSERT INTO compliance_filings
            (period_month, tax_code, due_date, status, filed_date, payment_reference, amount_filed, notes, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        ON CONFLICT(period_month, tax_code) DO UPDATE SET
            due_date = excluded.due_date,
            status = excluded.status,
            filed_date = excluded.filed_date,
            payment_reference = excluded.payment_reference,
            amount_filed = excluded.amount_filed,
            notes = excluded.notes,
            updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
        """,
        (
            pm,
            tc,
            eff_due,
            st,
            eff_filed_date,
            str(payment_reference or "").strip(),
            round(float(amount_filed or 0.0), 2),
            str(notes or "").strip(),
        ),
    )
    new_row = dict(
        conn.execute(
            "SELECT * FROM compliance_filings WHERE period_month = ? AND tax_code = ?",
            (pm, tc),
        ).fetchone()
    )
    _db.record_audit_log(
        conn,
        action="UPDATE",
        entity_type="compliance_filing",
        entity_id=f"{pm}:{tc}",
        before_json=old_dict,
        after_json=new_row,
        reason=f"Marked {tc} for {pm} as {st}" + (f" (ref: {payment_reference.strip()})" if payment_reference.strip() else ""),
        actor_id=actor_id,
        commit=False,
    )
    conn.commit()
    return new_row


def get_firm_upcoming_deadlines(
    days_ahead: int = 14,
    today_iso: str | None = None,
    firm_db_path: Path | str | None = None,
    allowed_client_ids: set[str] | None = None,
) -> dict[str, Any]:
    """
    Aggregates compliance obligations across all active clients (plus My Firm) due within
    the next `days_ahead` days, plus any overdue unfiled obligations from the current/prior month.
    """
    today_d = datetime.date.fromisoformat((today_iso or datetime.date.today().isoformat())[:10])
    horizon_d = today_d + datetime.timedelta(days=int(days_ahead))

    # Candidate due months to scan: current month and next month (if horizon crosses month boundary)
    months_to_scan: list[tuple[int, int]] = [(today_d.year, today_d.month)]
    if (horizon_d.year, horizon_d.month) != (today_d.year, today_d.month):
        months_to_scan.append((horizon_d.year, horizon_d.month))

    reg = _db.load_registry()
    companies = [reg["my_firm"]] + [
        c for c in reg.get("clients", []) if str(c.get("status") or "Active").lower() != "archived"
    ]
    if allowed_client_ids is not None:
        companies = [c for c in companies if c.get("id") in allowed_client_ids]

    items: list[dict[str, Any]] = []
    for comp in companies:
        cid = comp["id"]
        db_path = _db.get_client_db_path(cid)
        if not db_path.exists():
            continue
        c_conn = _db.get_conn(cid)
        try:
            for yr, mo in months_to_scan:
                cal = get_client_compliance_calendar(
                    c_conn, yr, mo, today_iso=today_d.isoformat(), firm_db_path=firm_db_path
                )
                for ob in cal["obligations"]:
                    due_d = datetime.date.fromisoformat(ob["due_date"])
                    # Include if: (a) within [today, horizon], OR (b) overdue and not yet filed
                    in_window = today_d <= due_d <= horizon_d
                    is_overdue_unfiled = (due_d < today_d) and (ob["status"] != "filed")
                    if in_window or is_overdue_unfiled:
                        items.append(
                            {
                                **ob,
                                "client_id": cid,
                                "client_name": comp["name"],
                                "currency": comp.get("currency") or "ZMW",
                            }
                        )
        finally:
            c_conn.close()

    items.sort(key=lambda x: (x["due_date"], x["client_name"], x["tax_code"]))

    grouped_map: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        grouped_map.setdefault(it["due_date"], []).append(it)
    grouped = [{"due_date": d, "items": grouped_map[d]} for d in sorted(grouped_map.keys())]

    return {
        "today": today_d.isoformat(),
        "horizon_date": horizon_d.isoformat(),
        "days_ahead": int(days_ahead),
        "items": items,
        "grouped_by_date": grouped,
        "overdue_count": sum(1 for x in items if x["urgency"] == "overdue"),
        "due_soon_count": sum(1 for x in items if x["urgency"] == "due_soon"),
        "upcoming_count": sum(1 for x in items if x["urgency"] == "upcoming"),
        "filed_count": sum(1 for x in items if x["urgency"] == "filed"),
    }
