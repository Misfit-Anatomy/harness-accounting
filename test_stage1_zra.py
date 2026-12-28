"""
Stage 1 (Audit-Grade ZRA Compliance) automated test suite.
Runs in an isolated temporary SQLite database and never mutates live client DBs.
"""

from __future__ import annotations

import csv
import io
import sqlite3
import tempfile
from pathlib import Path

from backend import database as db


def _make_temp_client_db(tmpdir: Path) -> tuple[sqlite3.Connection, Path]:
    orig_clients_dir = db.CLIENTS_DIR
    db.CLIENTS_DIR = tmpdir
    try:
        db.init_client_db("stage1_test_client", seed_demo_data=False, seed_default_coa=True)
        conn = db.get_conn("stage1_test_client")
    finally:
        db.CLIENTS_DIR = orig_clients_dir
    return conn, orig_clients_dir


def test_invoice_line_level_vat_posts_to_2200() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        conn, _ = _make_temp_client_db(Path(tmp))
        try:
            rev_acc = conn.execute("SELECT id FROM accounts WHERE code = '4000'").fetchone()["id"]
            inv_id = db.create_invoice(
                conn,
                invoice_number="INV-VAT-001",
                customer_name="Zambeef Products PLC",
                customer_email="ap@zambeef.co.zm",
                issue_date="2026-06-15",
                due_date="2026-07-15",
                items=[
                    {
                        "description": "Legal Retainer (Standard Rated)",
                        "quantity": 1,
                        "unit_price": 10000.0,
                        "account_id": rev_acc,
                        "tax_code": "VAT_STANDARD",
                    },
                    {
                        "description": "Zero-Rated Export Advisory",
                        "quantity": 1,
                        "unit_price": 5000.0,
                        "account_id": rev_acc,
                        "tax_code": "VAT_ZERO",
                    },
                ],
            )
            inv = conn.execute("SELECT * FROM invoices WHERE id = ?", (inv_id,)).fetchone()
            assert abs(inv["subtotal"] - 15000.0) < 0.01, f"Expected subtotal 15000, got {inv['subtotal']}"
            assert abs(inv["tax_amount"] - 1600.0) < 0.01, f"Expected VAT 1600 (16% of 10000), got {inv['tax_amount']}"
            assert abs(inv["total"] - 16600.0) < 0.01, f"Expected total 16600, got {inv['total']}"

            # Verify GL lines: Dr 1200 AR 16600, Cr 4000 Rev 15000, Cr 2200 VAT Control 1600
            vat_cr = conn.execute(
                """
                SELECT COALESCE(SUM(jl.credit), 0.0) AS c
                FROM journal_lines jl
                JOIN accounts a ON a.id = jl.account_id
                WHERE jl.journal_entry_id = ? AND a.code = '2200'
                """,
                (inv["journal_entry_id"],),
            ).fetchone()["c"]
            assert abs(vat_cr - 1600.0) < 0.01, f"Expected Cr 2200 = 1600, got {vat_cr}"

            tb = db.get_trial_balance(conn, "2026-12-31")
            assert tb["is_balanced"], "Trial balance must balance after VAT invoice"
        finally:
            conn.close()


def test_bill_input_vat_and_wht_payable_2250() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        conn, _ = _make_temp_client_db(Path(tmp))
        try:
            exp_acc = conn.execute("SELECT id FROM accounts WHERE code = '6600'").fetchone()["id"]
            bill_id = db.create_bill(
                conn,
                bill_number="BILL-WHT-001",
                vendor_name="KPMG Zambia Advisory",
                issue_date="2026-06-20",
                due_date="2026-07-20",
                vendor_tpin="1009876543",
                items=[
                    {
                        "description": "Tax Advisory Consultancy",
                        "amount": 20000.0,
                        "account_id": exp_acc,
                        "tax_code": "VAT_STANDARD",
                        "wht_category": "resident_management_consultancy",
                    }
                ],
            )
            bill = conn.execute("SELECT * FROM bills WHERE id = ?", (bill_id,)).fetchone()
            # Subtotal 20,000; Input VAT 16% = 3,200; WHT 15% = 3,000; Net AP Payable = 20,000 + 3,200 - 3,000 = 20,200
            assert abs(bill["subtotal"] - 20000.0) < 0.01
            assert abs(bill["tax_amount"] - 3200.0) < 0.01
            assert abs(bill["wht_amount"] - 3000.0) < 0.01
            assert abs(bill["total"] - 20200.0) < 0.01
            assert bill["vendor_tpin"] == "1009876543"

            # Verify ZRA Tax Summary reflects posted VAT Control (2200) and WHT Payable (2250) + supplier schedule
            summary = db.get_zra_tax_summary(conn, "2026-06-01", "2026-06-30")
            assert abs(summary["vat"]["posted_input_vat"] - 3200.0) < 0.01
            assert abs(summary["withholding_tax"]["posted_wht_payable"] - 3000.0) < 0.01
            sched = summary["withholding_tax"]["supplier_schedule"]
            assert len(sched) == 1
            assert sched[0]["vendor_tpin"] == "1009876543"
            assert abs(sched[0]["wht_amount"] - 3000.0) < 0.01

            tb = db.get_trial_balance(conn, "2026-12-31")
            assert tb["is_balanced"], "Trial balance must balance after VAT + WHT bill"
        finally:
            conn.close()


def test_persisted_employees_payroll_runs_and_csv_export() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        conn, _ = _make_temp_client_db(Path(tmp))
        try:
            emp1 = db.upsert_employee(
                conn,
                full_name="Chanda Mulenga",
                role="Managing Partner",
                nrc_number="123456/10/1",
                tpin="1001112223",
                napsa_number="NAP-9001",
                nhima_number="NHI-8001",
                basic_pay=40000.0,
                allowances=5000.0,
            )
            emp2 = db.upsert_employee(
                conn,
                full_name="Lombe Phiri",
                role="Junior Accountant",
                nrc_number="654321/10/1",
                tpin="1004445556",
                napsa_number="NAP-9002",
                nhima_number="NHI-8002",
                basic_pay=8000.0,
                allowances=0.0,
            )
            active = db.get_employees(conn)
            assert len(active) == 2

            bank_acc = conn.execute("SELECT id FROM accounts WHERE code = '1000'").fetchone()["id"]
            res = db.post_zambian_payroll_journal(
                conn,
                pay_date="2026-06-28",
                payment_account_id=bank_acc,
                employees=[
                    {"id": emp1["id"], "name": emp1["full_name"], "role": emp1["role"], "basic_pay": 40000.0, "allowances": 5000.0},
                    {"id": emp2["id"], "name": emp2["full_name"], "role": emp2["role"], "basic_pay": 8000.0, "allowances": 0.0},
                ],
                reference="PAY-2026-06",
            )
            assert res["journal_entry_id"] > 0
            assert res["payroll_run_id"] > 0

            runs = db.get_payroll_runs(conn)
            assert len(runs) == 1
            assert runs[0]["pay_month"] == "2026-06"
            assert runs[0]["employee_count"] == 2
            assert len(runs[0]["lines"]) == 2
            # Chanda Mulenga gross 45,000 > 2026 NAPSA ceiling 37,236 => capped at 1,861.80
            chanda_line = next(ln for ln in runs[0]["lines"] if ln["employee_name"] == "Chanda Mulenga")
            assert chanda_line["nrc_number"] == "123456/10/1"
            assert chanda_line["tpin"] == "1001112223"
            assert abs(chanda_line["napsa_employee"] - 1861.80) < 0.01

            filename, csv_bytes = db.export_payroll_run_csv(conn, res["payroll_run_id"])
            assert filename.endswith(".csv")
            rows = list(csv.reader(io.StringIO(csv_bytes.decode("utf-8"))))
            assert len(rows) == 3  # header + 2 employees
            assert "NRC Number" in rows[0]
            assert "123456/10/1" in rows[1]

            db.deactivate_employee(conn, emp2["id"])
            assert len(db.get_employees(conn, active_only=True)) == 1

            tb = db.get_trial_balance(conn, "2026-12-31")
            assert tb["is_balanced"], "Trial balance must balance after payroll run"
        finally:
            conn.close()


if __name__ == "__main__":
    test_invoice_line_level_vat_posts_to_2200()
    test_bill_input_vat_and_wht_payable_2250()
    test_persisted_employees_payroll_runs_and_csv_export()
    print("ALL STAGE 1 ZRA COMPLIANCE TESTS PASSED (3/3).")
