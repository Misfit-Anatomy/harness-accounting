"""
Phase 3 (Compliance Calendar & Firm Deadlines) automated test suite.
Runs strictly in isolated temporary SQLite databases and never mutates live client DBs.
"""

from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

from backend import database as db


def _make_temp_client_db(tmpdir: Path, cid: str = "phase3_test_client") -> sqlite3.Connection:
    orig_clients_dir = db.CLIENTS_DIR
    db.CLIENTS_DIR = tmpdir
    try:
        db.init_client_db(cid, seed_demo_data=False, seed_default_coa=True)
        conn = db.get_conn(cid)
    finally:
        db.CLIENTS_DIR = orig_clients_dir
    return conn


def test_registration_toggles_and_phase1_due_days() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        conn = _make_temp_client_db(Path(tmp))
        try:
            # Enable VAT + Employees + WHT, disable TOT
            db.update_client_tax_profile(
                conn,
                industry="Legal / Professional Services",
                entity_type="Limited Company",
                annual_turnover=1200000.0,
                is_appointed_rent_wht_agent=0,
                eligible_for_tot=0,
                vat_registered=1,
                has_employees=1,
                wht_agent=1,
            )
            cal = db.get_client_compliance_calendar(conn, 2026, 7, today_iso="2026-07-08")
            codes = {o["tax_code"]: o for o in cal["obligations"]}
            assert set(codes.keys()) == {"PAYE", "SDL", "NAPSA", "NHIMA", "WHT", "VAT"}, f"Unexpected codes: {codes.keys()}"
            assert "TOT" not in codes

            # Due dates must match Phase 1 statutory due_day parameters (10th, 14th, 18th)
            assert codes["PAYE"]["due_date"] == "2026-07-10"
            assert codes["SDL"]["due_date"] == "2026-07-10"
            assert codes["NAPSA"]["due_date"] == "2026-07-10"
            assert codes["NHIMA"]["due_date"] == "2026-07-10"
            assert codes["WHT"]["due_date"] == "2026-07-14"
            assert codes["VAT"]["due_date"] == "2026-07-18"

            # On 2026-07-08: 10th is 2 days away -> due_soon; 14th & 18th -> upcoming
            assert codes["PAYE"]["urgency"] == "due_soon"
            assert codes["WHT"]["urgency"] == "upcoming"
            assert codes["VAT"]["urgency"] == "upcoming"

            # Disable employees and VAT, enable TOT only
            db.update_client_tax_profile(
                conn,
                industry="Retail & Commerce",
                entity_type="Sole Proprietorship",
                annual_turnover=400000.0,
                is_appointed_rent_wht_agent=0,
                eligible_for_tot=1,
                vat_registered=0,
                has_employees=0,
                wht_agent=0,
            )
            cal2 = db.get_client_compliance_calendar(conn, 2026, 7, today_iso="2026-07-15")
            codes2 = {o["tax_code"]: o for o in cal2["obligations"]}
            assert set(codes2.keys()) == {"TOT"}
            assert codes2["TOT"]["due_date"] == "2026-07-14"
            assert codes2["TOT"]["urgency"] == "overdue"
        finally:
            conn.close()


def test_ledger_estimates_and_mark_filed_audit() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        conn = _make_temp_client_db(Path(tmp))
        try:
            db.update_client_tax_profile(
                conn,
                industry="Legal / Professional Services",
                entity_type="Limited Company",
                annual_turnover=1500000.0,
                is_appointed_rent_wht_agent=0,
                eligible_for_tot=0,
                vat_registered=1,
                has_employees=1,
                wht_agent=1,
            )
            rev_acc = conn.execute("SELECT id FROM accounts WHERE code = '4000'").fetchone()["id"]
            exp_acc = conn.execute("SELECT id FROM accounts WHERE code = '6600'").fetchone()["id"]
            bank_acc = conn.execute("SELECT id FROM accounts WHERE code = '1000'").fetchone()["id"]

            # Post June 2026 VAT invoice (K10,000 + K1,600 Output VAT)
            db.create_invoice(
                conn,
                invoice_number="INV-CAL-1",
                customer_name="Zambia Sugar",
                issue_date="2026-06-15",
                due_date="2026-07-15",
                items=[{"description": "Advisory", "quantity": 1, "unit_price": 10000.0, "account_id": rev_acc, "tax_code": "VAT_STANDARD"}],
            )
            # Post June 2026 WHT bill (K4,000 * 15% = K600 WHT)
            db.create_bill(
                conn,
                bill_number="BILL-CAL-1",
                vendor_name="Consultancy Ltd",
                vendor_tpin="1005556667",
                issue_date="2026-06-20",
                due_date="2026-07-20",
                items=[{"description": "Audit", "amount": 4000.0, "account_id": exp_acc, "wht_category": "resident_management_consultancy"}],
            )
            # Post June 2026 Payroll
            pr = db.post_zambian_payroll_journal(
                conn,
                pay_date="2026-06-28",
                payment_account_id=bank_acc,
                employees=[{"name": "Bwalya Zulu", "role": "Partner", "basic_pay": 20000.0, "allowances": 0.0}],
                reference="PAY-2026-06",
            )
            p_tot = pr["payroll"]["totals"]

            # July 2026 calendar shows June 2026 obligations with exact ledger estimates
            cal = db.get_client_compliance_calendar(conn, 2026, 7, today_iso="2026-07-05")
            by_code = {o["tax_code"]: o for o in cal["obligations"]}
            assert abs(by_code["VAT"]["amount_estimate"] - 1600.0) < 0.01
            assert abs(by_code["WHT"]["amount_estimate"] - 600.0) < 0.01
            assert abs(by_code["PAYE"]["amount_estimate"] - p_tot["paye"]) < 0.01
            assert abs(by_code["NAPSA"]["amount_estimate"] - (p_tot["napsa_employee"] + p_tot["napsa_employer"])) < 0.01
            assert abs(by_code["SDL"]["amount_estimate"] - p_tot["sdl_employer"]) < 0.01

            # Mark VAT as Filed and verify status + audit chain integrity
            db.mark_compliance_obligation(
                conn,
                period_month="2026-06",
                tax_code="VAT",
                status="filed",
                due_date="2026-07-18",
                filed_date="2026-07-12",
                payment_reference="ZRA-VAT-202607-001",
                amount_filed=1600.0,
                actor_id="accountant_alice",
            )
            cal_after = db.get_client_compliance_calendar(conn, 2026, 7, today_iso="2026-07-19")
            vat_ob = next(o for o in cal_after["obligations"] if o["tax_code"] == "VAT")
            assert vat_ob["status"] == "filed"
            assert vat_ob["urgency"] == "filed"
            assert vat_ob["payment_reference"] == "ZRA-VAT-202607-001"

            # Hash chain must remain 100% valid
            v = db.verify_audit_chain(conn)
            assert v["valid"] is True, f"Audit chain broken after filing update: {v}"
        finally:
            conn.close()


if __name__ == "__main__":
    test_registration_toggles_and_phase1_due_days()
    test_ledger_estimates_and_mark_filed_audit()
    print("ALL PHASE 3 COMPLIANCE CALENDAR TESTS PASSED (2/2).")
