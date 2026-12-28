"""
Isolated Double-Entry Accounting & Stage 0 Regression Test Suite.
NEVER touches live client databases — runs exclusively on temporary isolated SQLite databases.
"""

import os
import tempfile
import zipfile
from pathlib import Path

from backend import database as db
from backend import online_services as online


def run_tests() -> None:
    cid = "test_isolated_accounting_suite"
    db_path = db.get_client_db_path(cid)
    if db_path.exists():
        os.remove(db_path)

    db.init_client_db(cid, seed_demo_data=True, seed_default_coa=True)
    conn = db.get_conn(cid)

    try:
        # 1. Verify Trial Balance is strictly balanced (Debits == Credits)
        tb = db.get_trial_balance(conn, "2026-12-31")
        assert tb["is_balanced"], f"Trial balance out of balance: {tb}"
        assert tb["total_debit"] > 0

        # 2. Verify Balance Sheet obeys Assets == Liabilities + Equity
        bs = db.get_balance_sheet(conn, "2026-12-31")
        assert bs["is_balanced"], f"Balance sheet out of balance: {bs}"

        # 3. Verify Income Statement STRICTLY respects date filters (Stage 0 critical fix!)
        pnl_2026 = db.get_income_statement(conn, "2026-01-01", "2026-12-31")
        pnl_empty_future = db.get_income_statement(conn, "2099-01-01", "2099-12-31")
        assert pnl_empty_future["total_revenue"] == 0.0, f"Future P&L leaked revenue: {pnl_empty_future['total_revenue']}"
        assert pnl_empty_future["total_cogs"] == 0.0, f"Future P&L leaked COGS: {pnl_empty_future['total_cogs']}"
        assert pnl_empty_future["total_operating_expenses"] == 0.0, f"Future P&L leaked OpEx: {pnl_empty_future['total_operating_expenses']}"
        assert pnl_empty_future["net_income"] == 0.0

        # 4. Verify Split Transaction Posting
        unmatched = conn.execute(
            "SELECT id, amount FROM bank_transactions WHERE status = 'unmatched' AND amount < 0 LIMIT 1"
        ).fetchone()
        if unmatched:
            tx_id = unmatched["id"]
            amt = abs(float(unmatched["amount"]))
            part1 = round(amt * 0.6, 2)
            part2 = round(amt - part1, 2)
            acc1 = conn.execute("SELECT id FROM accounts WHERE code = '6350'").fetchone()["id"]
            acc2 = conn.execute("SELECT id FROM accounts WHERE code = '6100'").fetchone()["id"]
            db.categorize_bank_transaction(
                conn,
                tx_id,
                payee="Split Test Vendor",
                memo="Testing multi-line split",
                splits=[
                    {"account_id": acc1, "amount": part1, "description": "Office Supplies portion"},
                    {"account_id": acc2, "amount": part2, "description": "Software portion"},
                ],
            )
            tb_after = db.get_trial_balance(conn, "2026-12-31")
            bs_after = db.get_balance_sheet(conn, "2026-12-31")
            assert tb_after["is_balanced"], "Trial balance unbalanced after split!"
            assert bs_after["is_balanced"], "Balance sheet unbalanced after split!"

        # 5. Verify Payroll posts Gross Salaries to 6400 (NOT 5200 COGS!) and SDL to 5220/2240
        bank_acc = conn.execute("SELECT id FROM accounts WHERE subtype = 'Bank' LIMIT 1").fetchone()["id"]
        pr = db.post_zambian_payroll_journal(
            conn,
            pay_date="2026-07-31",
            payment_account_id=bank_acc,
            employees=[{"name": "Test Staff", "basic_pay": 10000.0, "allowances": 0.0}],
            reference="PAY-STAGE0-TEST",
        )
        pr_codes = {
            r["code"]: (r["debit"], r["credit"])
            for r in conn.execute(
                "SELECT a.code, jl.debit, jl.credit FROM journal_lines jl JOIN accounts a ON a.id = jl.account_id WHERE jl.journal_entry_id = ?",
                (pr["journal_entry_id"],),
            ).fetchall()
        }
        assert "6400" in pr_codes and pr_codes["6400"] == (10000.0, 0.0), f"Payroll must debit 6400, got {pr_codes}"
        assert "5200" not in pr_codes, f"Payroll must NOT collide with 5200 COGS: {pr_codes}"
        assert "5220" in pr_codes and "2240" in pr_codes

        # 6. Verify Void Invoice / Bill payment guards
        rev_acc = conn.execute("SELECT id FROM accounts WHERE code = '4000'").fetchone()["id"]
        inv_id = db.create_invoice(
            conn,
            invoice_number="INV-VOID-TEST",
            customer_name="Void Test Client",
            issue_date="2026-07-01",
            due_date="2026-07-31",
            items=[{"description": "Test", "amount": 500.0, "account_id": rev_acc}],
        )
        db.reverse_invoice(conn, inv_id, "2026-07-02", "Cancelled")
        try:
            db.record_invoice_payment(conn, inv_id, "2026-07-03", bank_acc)
            assert False, "Must reject payment on void invoice"
        except ValueError as e:
            assert "void" in str(e).lower()

        # 7. Verify Transaction Schedule / General Ledger export
        sched = db.get_transaction_schedule(conn, "2026-01-01", "2026-12-31")
        assert len(sched["items"]) > 0

        # 8. Verify Snapshot Export & Import Round-Trip on isolated DB
        snap = online.export_client_snapshot(conn, {"id": cid, "name": "Test Isolated"})
        online.import_client_snapshot(conn, snap)
        tb_reimport = db.get_trial_balance(conn, "2026-12-31")
        assert tb_reimport["is_balanced"], "Trial balance unbalanced after snapshot restore!"

        # 9. Verify One-Click Verified Backup ZIP (SQLite online .backup() + SHA-256 manifest)
        with tempfile.TemporaryDirectory() as tmp_bkp:
            res = db.create_verified_backup_zip(backup_dir=Path(tmp_bkp))
            assert res["ok"] and res["file_count"] >= 2
            with zipfile.ZipFile(res["path"], "r") as zf:
                names = set(zf.namelist())
                assert "manifest.json" in names
                assert "firm.db" in names

        print("ALL ACCOUNTING & REPORT TESTS PASSED SUCCESSFULLY!")
    finally:
        conn.close()
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(db_path) + suffix)
            if p.exists():
                os.remove(p)


if __name__ == "__main__":
    run_tests()
