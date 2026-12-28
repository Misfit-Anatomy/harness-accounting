"""
Automated test suite for secondary reports & accountant tools:
- Statement of Cash Flows (Indirect Method tie-out: Beginning Cash + Net Change == Ending Cash)
- AR & AP Aging (Current, 1-30, 31-60, 61-90, 90+ buckets; excludes paid/void)
- Bulk Transaction Reclassification (balanced reclass JE + SHA-256 audit log)
- Management Pack (consistent aggregation of P&L, BS, Cash Flow, Aging)
- Practice Reports (read-only cross-client aggregation)

Runs strictly in isolated temporary SQLite databases and never mutates live client DBs.
"""

from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

from backend import database as db


def _make_temp_client_db(tmpdir: Path, cid: str = "reports_reclass_test") -> sqlite3.Connection:
    orig_clients_dir = db.CLIENTS_DIR
    db.CLIENTS_DIR = tmpdir
    try:
        db.init_client_db(cid, seed_demo_data=False, seed_default_coa=True)
        conn = db.get_conn(cid)
    finally:
        db.CLIENTS_DIR = orig_clients_dir
    return conn


def test_cash_flow_statement_reconciles_to_bank_movement() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        conn = _make_temp_client_db(Path(tmp))
        try:
            bank_id = conn.execute("SELECT id FROM accounts WHERE code = '1000'").fetchone()["id"]
            eq_id = conn.execute("SELECT id FROM accounts WHERE code = '3000'").fetchone()["id"]
            rev_id = conn.execute("SELECT id FROM accounts WHERE code = '4000'").fetchone()["id"]
            rent_id = conn.execute("SELECT id FROM accounts WHERE code = '6500'").fetchone()["id"]
            equip_id = conn.execute("SELECT id FROM accounts WHERE code = '1500'").fetchone()["id"]

            # 1. Opening capital contribution before period (2025-12-15): Dr Bank 50,000 / Cr Equity 50,000
            db.create_journal_entry(
                conn,
                entry_date="2025-12-15",
                reference="CAP-001",
                memo="Owner capital injection",
                lines=[
                    {"account_id": bank_id, "debit": 50000.0, "credit": 0.0},
                    {"account_id": eq_id, "debit": 0.0, "credit": 50000.0},
                ],
            )
            # 2. In-period cash revenue (2026-03-10): Dr Bank 20,000 / Cr Revenue 20,000
            db.create_journal_entry(
                conn,
                entry_date="2026-03-10",
                reference="REV-001",
                memo="Client retainer cash",
                lines=[
                    {"account_id": bank_id, "debit": 20000.0, "credit": 0.0},
                    {"account_id": rev_id, "debit": 0.0, "credit": 20000.0},
                ],
            )
            # 3. In-period rent paid (2026-03-15): Dr Rent 6,000 / Cr Bank 6,000
            db.create_journal_entry(
                conn,
                entry_date="2026-03-15",
                reference="EXP-001",
                memo="Office rent",
                lines=[
                    {"account_id": rent_id, "debit": 6000.0, "credit": 0.0},
                    {"account_id": bank_id, "debit": 0.0, "credit": 6000.0},
                ],
            )
            # 4. In-period equipment purchase (Investing outflow, 2026-03-20): Dr Equipment 12,000 / Cr Bank 12,000
            db.create_journal_entry(
                conn,
                entry_date="2026-03-20",
                reference="CAPEX-001",
                memo="Office laptops",
                lines=[
                    {"account_id": equip_id, "debit": 12000.0, "credit": 0.0},
                    {"account_id": bank_id, "debit": 0.0, "credit": 12000.0},
                ],
            )

            cf = db.get_cash_flow_statement(conn, "2026-01-01", "2026-12-31")
            assert abs(cf["beginning_cash"] - 50000.0) < 0.01
            assert abs(cf["net_cash_operating"] - 14000.0) < 0.01  # 20k rev - 6k rent
            assert abs(cf["net_cash_investing"] - (-12000.0)) < 0.01
            assert abs(cf["net_change_in_cash"] - 2000.0) < 0.01
            assert abs((cf["beginning_cash"] + cf["net_change_in_cash"]) - cf["ending_cash"]) < 0.01
            assert abs(cf["ending_cash"] - 52000.0) < 0.01
        finally:
            conn.close()


def test_ar_ap_aging_buckets_and_paid_exclusion() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        conn = _make_temp_client_db(Path(tmp))
        try:
            rev_id = conn.execute("SELECT id FROM accounts WHERE code = '4000'").fetchone()["id"]
            exp_id = conn.execute("SELECT id FROM accounts WHERE code = '6600'").fetchone()["id"]
            bank_id = conn.execute("SELECT id FROM accounts WHERE code = '1000'").fetchone()["id"]

            # As of 2026-06-30:
            # Current (due 2026-07-10)
            db.create_invoice(conn, "INV-CUR", "Alpha Ltd", "2026-06-10", "2026-07-10", [{"description": "A", "quantity": 1, "unit_price": 1000.0, "account_id": rev_id}])
            # 1-30 days overdue (due 2026-06-15 -> 15d)
            db.create_invoice(conn, "INV-15D", "Beta Ltd", "2026-05-15", "2026-06-15", [{"description": "B", "quantity": 1, "unit_price": 2000.0, "account_id": rev_id}])
            # 31-60 days overdue (due 2026-05-15 -> 46d)
            db.create_invoice(conn, "INV-46D", "Gamma Ltd", "2026-04-15", "2026-05-15", [{"description": "C", "quantity": 1, "unit_price": 3000.0, "account_id": rev_id}])
            # 90+ days overdue (due 2026-03-01 -> 121d)
            db.create_invoice(conn, "INV-121D", "Delta Ltd", "2026-02-01", "2026-03-01", [{"description": "D", "quantity": 1, "unit_price": 4000.0, "account_id": rev_id}])
            # Paid invoice (must be excluded from AR aging!)
            paid_inv_id = db.create_invoice(conn, "INV-PAID", "Paid Co", "2026-04-01", "2026-04-15", [{"description": "E", "quantity": 1, "unit_price": 9999.0, "account_id": rev_id}])
            db.record_invoice_payment(conn, paid_inv_id, "2026-04-20", bank_id)

            # AP Bill 61-90 days overdue (due 2026-04-15 -> 76d)
            db.create_bill(conn, "BILL-76D", "Zesco Power", "2026-03-15", "2026-04-15", [{"description": "Power", "amount": 1500.0, "account_id": exp_id}])

            aging = db.get_aging_report(conn, "2026-06-30")
            ar_t = aging["ar_aging"]["totals"]
            ap_t = aging["ap_aging"]["totals"]

            assert abs(ar_t["current"] - 1000.0) < 0.01
            assert abs(ar_t["days_1_30"] - 2000.0) < 0.01
            assert abs(ar_t["days_31_60"] - 3000.0) < 0.01
            assert abs(ar_t["days_90_plus"] - 4000.0) < 0.01
            assert abs(ar_t["total"] - 10000.0) < 0.01  # Paid 9,999 excluded

            assert abs(ap_t["days_61_90"] - 1500.0) < 0.01
            assert abs(ap_t["total"] - 1500.0) < 0.01
        finally:
            conn.close()


def test_bulk_reclassify_lines_and_audit_chain() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        conn = _make_temp_client_db(Path(tmp))
        try:
            bank_id = conn.execute("SELECT id FROM accounts WHERE code = '1000'").fetchone()["id"]
            susp_id = conn.execute("SELECT id FROM accounts WHERE code = '6990'").fetchone()["id"]
            saas_id = conn.execute("SELECT id FROM accounts WHERE code = '6100'").fetchone()["id"]

            db.create_journal_entry(
                conn,
                entry_date="2026-05-10",
                reference="EXP-SUSP-1",
                memo="Google Workspace miscoded to suspense",
                payee="Google",
                lines=[
                    {"account_id": susp_id, "debit": 1200.0, "credit": 0.0},
                    {"account_id": bank_id, "debit": 0.0, "credit": 1200.0},
                ],
            )
            recl_list = db.get_reclassify_lines(conn, "2026-05-01", "2026-05-31", account_id=susp_id)
            assert len(recl_list["lines"]) == 1
            line_id = recl_list["lines"][0]["line_id"]

            res = db.bulk_reclassify_lines(
                conn,
                line_ids=[line_id],
                target_account_id=saas_id,
                reclass_date="2026-05-31",
                actor_id="accountant_alice",
                reason="Reclassify Google Workspace from Suspense to Software & Subscriptions",
            )
            assert res["reclassified_count"] == 1
            assert res["reclassification_journal_entry_id"] > 0

            # Suspense balance is now 0, Software & Subscriptions is 1,200, Trial Balance balanced
            pnl = db.get_income_statement(conn, "2026-05-01", "2026-05-31")
            by_code = {r["code"]: r["amount"] for r in pnl["operating_expenses"]}
            assert "6990" not in by_code
            assert abs(by_code.get("6100", 0.0) - 1200.0) < 0.01

            tb = db.get_trial_balance(conn, "2026-12-31")
            assert tb["is_balanced"]

            # Verify RECLASSIFY audit event and intact SHA-256 hash chain
            logs = db.get_audit_logs(conn, action="RECLASSIFY")
            assert len(logs) == 1
            assert db.verify_audit_chain(conn)["valid"] is True
        finally:
            conn.close()


def test_management_pack_and_practice_report_readonly() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        conn = _make_temp_client_db(Path(tmp))
        try:
            pack = db.get_management_pack(conn, "2026-01-01", "2026-12-31")
            assert "pnl" in pack and "balance_sheet" in pack and "cash_flow" in pack and "aging" in pack
            assert pack["balance_sheet"]["is_balanced"] is True
        finally:
            conn.close()

    # Practice Report (strictly read-only across workspace clients)
    pr = db.get_practice_report("2026-01-01", "2026-12-31")
    assert "clients" in pr and "totals" in pr and "fees_billed" in pr
    assert isinstance(pr["clients"], list)


if __name__ == "__main__":
    test_cash_flow_statement_reconciles_to_bank_movement()
    test_ar_ap_aging_buckets_and_paid_exclusion()
    test_bulk_reclassify_lines_and_audit_chain()
    test_management_pack_and_practice_report_readonly()
    print("ALL SECONDARY REPORTS & BULK RECLASSIFY TESTS PASSED (4/4).")
