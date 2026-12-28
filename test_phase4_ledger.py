"""
Phase 4 (Ledger Additions: WHT Receivable 1360, Credit Notes/Retainers/Overpayments 2500/4900,
and IAS 21 Multi-Currency Realized & Unrealized FX Gain/Loss 4850/6950) automated test suite.
Runs strictly in isolated temporary SQLite databases.
"""

from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

from backend import database as db


def _make_temp_client_db(tmpdir: Path, cid: str = "phase4_test_client") -> sqlite3.Connection:
    orig_clients_dir = db.CLIENTS_DIR
    db.CLIENTS_DIR = tmpdir
    try:
        db.init_client_db(cid, seed_demo_data=False, seed_default_coa=True)
        conn = db.get_conn(cid)
    finally:
        db.CLIENTS_DIR = orig_clients_dir
    return conn


def test_wht_receivable_1360_and_customer_overpayment_2500() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        conn = _make_temp_client_db(Path(tmp))
        try:
            rev_id = conn.execute("SELECT id FROM accounts WHERE code = '4000'").fetchone()["id"]
            bank_id = conn.execute("SELECT id FROM accounts WHERE code = '1000'").fetchone()["id"]

            inv_id = db.create_invoice(
                conn,
                invoice_number="INV-WHTR-1",
                customer_name="FQM Kansanshi",
                issue_date="2026-08-01",
                due_date="2026-08-31",
                items=[{"description": "Legal Advisory", "quantity": 1, "unit_price": 10000.0, "account_id": rev_id}],
            )
            # Customer deducts 15% WHT (K1,500) and overpays cash by K500 (pays K9,000 instead of K8,500)
            db.record_invoice_payment(
                conn,
                invoice_id=inv_id,
                payment_date="2026-08-15",
                deposit_account_id=bank_id,
                wht_withheld=1500.0,
                wht_certificate_no="ZRA-WHT-CERT-901",
                cash_received=9000.0,
            )

            # Check 1360 WHT Receivable certificate register
            reg = db.get_wht_receivable_certificates(conn)
            assert abs(reg["total_wht_receivable"] - 1500.0) < 0.01
            assert reg["certificates"][0]["certificate_number"] == "ZRA-WHT-CERT-901"

            # Check 2500 customer overpayment credit created for K500
            credits = db.get_customer_credits(conn)
            assert abs(credits["total_open_credits"] - 500.0) < 0.01
            assert credits["credits"][0]["credit_type"] == "overpayment"

            tb = db.get_trial_balance(conn, "2026-12-31")
            assert tb["is_balanced"], "Trial balance must balance after WHT Receivable + Overpayment"
        finally:
            conn.close()


def test_credit_notes_retainers_and_application() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        conn = _make_temp_client_db(Path(tmp))
        try:
            rev_id = conn.execute("SELECT id FROM accounts WHERE code = '4000'").fetchone()["id"]
            bank_id = conn.execute("SELECT id FROM accounts WHERE code = '1000'").fetchone()["id"]

            # 1. Record K6,000 customer retainer -> Dr Bank 6,000, Cr 2500 Unearned 6,000
            ret = db.create_customer_retainer(
                conn,
                credit_number="RET-001",
                customer_name="Zanaco PLC",
                issue_date="2026-08-01",
                amount=6000.0,
                deposit_account_id=bank_id,
                reason="Q3 Retainer",
            )
            assert abs(ret["balance_remaining"] - 6000.0) < 0.01

            # 2. Issue K10,000 invoice
            inv_id = db.create_invoice(
                conn,
                invoice_number="INV-RET-1",
                customer_name="Zanaco PLC",
                issue_date="2026-08-10",
                due_date="2026-09-10",
                items=[{"description": "Retainer Work", "quantity": 1, "unit_price": 10000.0, "account_id": rev_id}],
            )

            # 3. Apply K6,000 retainer to invoice -> invoice still open for K4,000
            app = db.apply_customer_credit_to_invoice(conn, ret["id"], inv_id, "2026-08-11")
            assert abs(app["applied_amount"] - 6000.0) < 0.01
            assert abs(app["credit_balance_remaining"]) < 0.01
            assert app["invoice_status"] == "sent"

            # 4. Issue K4,000 credit note against remaining open invoice balance -> invoice becomes paid!
            cn = db.create_credit_note(
                conn,
                credit_number="CN-001",
                customer_name="Zanaco PLC",
                issue_date="2026-08-12",
                amount=4000.0,
                original_invoice_id=inv_id,
                reason="Fee adjustment",
            )
            assert cn["status"] == "applied"
            inv_row = conn.execute("SELECT status, amount_paid FROM invoices WHERE id = ?", (inv_id,)).fetchone()
            assert inv_row["status"] == "paid"
            assert abs(inv_row["amount_paid"] - 10000.0) < 0.01

            tb = db.get_trial_balance(conn, "2026-12-31")
            assert tb["is_balanced"]
        finally:
            conn.close()


def test_ias21_realized_and_unrealized_fx_gain_loss() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        conn = _make_temp_client_db(Path(tmp))
        try:
            rev_id = conn.execute("SELECT id FROM accounts WHERE code = '4000'").fetchone()["id"]
            exp_id = conn.execute("SELECT id FROM accounts WHERE code = '6100'").fetchone()["id"]
            bank_id = conn.execute("SELECT id FROM accounts WHERE code = '1000'").fetchone()["id"]

            # 1. Invoice USD 1,000 @ K25.00 = K25,000 booked AR
            inv_id = db.create_invoice(
                conn,
                invoice_number="INV-USD-1",
                customer_name="Global Donor Fund",
                issue_date="2026-08-01",
                due_date="2026-08-31",
                currency="USD",
                fx_rate=25.0,
                items=[{"description": "USD Advisory", "quantity": 1, "unit_price": 1000.0, "account_id": rev_id}],
            )
            # Settle @ K27.00 = K27,000 cash -> K2,000 Realized FX Gain (Cr 4850)
            db.record_invoice_payment(conn, inv_id, "2026-08-20", bank_id, payment_fx_rate=27.0)
            fx_gain = conn.execute(
                "SELECT COALESCE(SUM(jl.credit), 0.0) AS c FROM journal_lines jl JOIN accounts a ON a.id = jl.account_id WHERE a.code = '4850'"
            ).fetchone()["c"]
            assert abs(fx_gain - 2000.0) < 0.01, f"Expected K2,000 realized FX gain, got {fx_gain}"

            # 2. Open USD 500 Bill @ K26.00 = K13,000 booked AP; period-end closing rate = K28.00 -> K1,000 Unrealized FX Loss (Dr 6950)
            db.create_bill(
                conn,
                bill_number="BILL-USD-1",
                vendor_name="AWS Cloud",
                issue_date="2026-08-15",
                due_date="2026-09-15",
                currency="USD",
                fx_rate=26.0,
                items=[{"description": "Cloud Hosting", "amount": 500.0, "account_id": exp_id}],
            )
            prev = db.get_fx_revaluation_preview(conn, "2026-08-31", "USD", 28.0)
            assert abs(prev["net_unrealized_gain_loss"] - (-1000.0)) < 0.01

            reval = db.post_fx_revaluation(conn, "2026-08-31", "USD", 28.0)
            assert abs(reval["net_unrealized_gain_loss"] - (-1000.0)) < 0.01
            fx_loss = conn.execute(
                "SELECT COALESCE(SUM(jl.debit), 0.0) AS d FROM journal_lines jl JOIN accounts a ON a.id = jl.account_id WHERE a.code = '6950'"
            ).fetchone()["d"]
            assert abs(fx_loss - 1000.0) < 0.01

            tb = db.get_trial_balance(conn, "2026-12-31")
            assert tb["is_balanced"]
            assert db.verify_audit_chain(conn)["valid"] is True
        finally:
            conn.close()


if __name__ == "__main__":
    test_wht_receivable_1360_and_customer_overpayment_2500()
    test_credit_notes_retainers_and_application()
    test_ias21_realized_and_unrealized_fx_gain_loss()
    print("ALL PHASE 4 LEDGER ADDITIONS TESTS PASSED (3/3).")
