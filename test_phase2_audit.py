"""
Phase 2 (Immutable Ledger & SHA-256 Hash-Chained Audit Log) automated test suite.
Runs strictly in isolated temporary SQLite databases and never mutates live client DBs.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
from pathlib import Path

from backend import database as db
from backend import gemini_matcher


def _make_temp_client_db(tmpdir: Path, cid: str = "phase2_test_client") -> sqlite3.Connection:
    orig_clients_dir = db.CLIENTS_DIR
    db.CLIENTS_DIR = tmpdir
    try:
        db.init_client_db(cid, seed_demo_data=False, seed_default_coa=True)
        conn = db.get_conn(cid)
    finally:
        db.CLIENTS_DIR = orig_clients_dir
    return conn


def test_posted_entries_and_audit_logs_cannot_be_updated_or_deleted() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        conn = _make_temp_client_db(Path(tmp))
        try:
            bank_id = conn.execute("SELECT id FROM accounts WHERE code = '1000'").fetchone()["id"]
            rev_id = conn.execute("SELECT id FROM accounts WHERE code = '4000'").fetchone()["id"]

            je_id = db.create_journal_entry(
                conn,
                entry_date="2026-07-01",
                reference="JE-IMMUT-1",
                memo="Advisory retainer receipt",
                lines=[
                    {"account_id": bank_id, "debit": 5000.0, "credit": 0.0},
                    {"account_id": rev_id, "debit": 0.0, "credit": 5000.0},
                ],
                actor_id="accountant_alice",
            )

            # 1. Backend delete must fail
            try:
                db.delete_journal_entry(conn, je_id)
                raise AssertionError("Expected ValueError on delete_journal_entry for POSTED entry")
            except ValueError:
                pass

            # 2. Direct SQL DELETE on posted journal_entries must fail via DB trigger
            try:
                conn.execute("DELETE FROM journal_entries WHERE id = ?", (je_id,))
                raise AssertionError("Expected IntegrityError deleting posted journal_entries")
            except sqlite3.IntegrityError:
                pass

            # 3. Direct SQL UPDATE of monetary amount on posted journal_lines must fail via DB trigger
            try:
                conn.execute("UPDATE journal_lines SET debit = 9999.0 WHERE journal_entry_id = ? AND debit > 0", (je_id,))
                raise AssertionError("Expected IntegrityError updating posted journal_lines")
            except sqlite3.IntegrityError:
                pass

            # 4. Direct SQL UPDATE and DELETE on audit_logs must fail via DB triggers
            log_id = conn.execute("SELECT id FROM audit_logs ORDER BY id ASC LIMIT 1").fetchone()["id"]
            try:
                conn.execute("UPDATE audit_logs SET reason = 'tampered' WHERE id = ?", (log_id,))
                raise AssertionError("Expected IntegrityError updating audit_logs")
            except sqlite3.IntegrityError:
                pass

            try:
                conn.execute("DELETE FROM audit_logs WHERE id = ?", (log_id,))
                raise AssertionError("Expected IntegrityError deleting audit_logs")
            except sqlite3.IntegrityError:
                pass
        finally:
            conn.close()


def test_reversal_nets_to_zero_and_reenter_links_chain() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        conn = _make_temp_client_db(Path(tmp))
        try:
            bank_id = conn.execute("SELECT id FROM accounts WHERE code = '1000'").fetchone()["id"]
            rev_id = conn.execute("SELECT id FROM accounts WHERE code = '4000'").fetchone()["id"]

            orig_id = db.create_journal_entry(
                conn,
                entry_date="2026-07-05",
                reference="JE-ORIG-1",
                memo="Wrong amount posted",
                lines=[
                    {"account_id": bank_id, "debit": 1200.0, "credit": 0.0},
                    {"account_id": rev_id, "debit": 0.0, "credit": 1200.0},
                ],
            )

            res = db.reverse_and_reenter_journal_entry(
                conn,
                je_id=orig_id,
                reversal_date="2026-07-06",
                reason="Wrong amount — should be K1,500",
                new_entry_date="2026-07-06",
                new_reference="JE-CORR-1",
                new_memo="Corrected amount K1,500",
                new_lines=[
                    {"account_id": bank_id, "debit": 1500.0, "credit": 0.0},
                    {"account_id": rev_id, "debit": 0.0, "credit": 1500.0},
                ],
                actor_id="accountant_bob",
            )
            rev_je_id = res["reversal_entry_id"]
            corr_je_id = res["corrected_entry_id"]

            # Original + Reversal net strictly to zero per account
            net_rows = conn.execute(
                """
                SELECT account_id, ROUND(SUM(debit - credit), 2) AS net
                FROM journal_lines
                WHERE journal_entry_id IN (?, ?)
                GROUP BY account_id
                """,
                (orig_id, rev_je_id),
            ).fetchall()
            for r in net_rows:
                assert abs(float(r["net"])) < 0.005, f"Original + reversal did not net to zero: {dict(r)}"

            # Verify links: Original -> Reversal, Correction -> Original
            orig = conn.execute("SELECT is_reversed, reversed_by_je_id FROM journal_entries WHERE id = ?", (orig_id,)).fetchone()
            corr = conn.execute("SELECT corrects_je_id FROM journal_entries WHERE id = ?", (corr_je_id,)).fetchone()
            assert orig["is_reversed"] == 1
            assert orig["reversed_by_je_id"] == rev_je_id
            assert corr["corrects_je_id"] == orig_id

            # Final Trial Balance reflects only K1,500
            tb = db.get_trial_balance(conn, "2026-12-31")
            assert tb["is_balanced"]
            assert abs(tb["total_debit"] - 1500.0) < 0.01
        finally:
            conn.close()


def test_ai_suggestion_acceptance_audit_log() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        conn = _make_temp_client_db(Path(tmp))
        try:
            bank_id = conn.execute("SELECT id FROM accounts WHERE code = '1000'").fetchone()["id"]
            exp_id = conn.execute("SELECT id FROM accounts WHERE code = '6600'").fetchone()["id"]
            cur = conn.execute(
                """
                INSERT INTO bank_transactions (bank_account_id, tx_date, description, payee, reference, amount, status)
                VALUES (?, '2026-07-10', 'ZRA CONSULTANCY FEE', 'BDO Zambia', 'TX-AI-1', -2500.0, 'unmatched')
                """,
                (bank_id,),
            )
            tx_id = int(cur.lastrowid)
            conn.commit()

            gemini_matcher.approve_match(
                conn,
                transaction_id=tx_id,
                match_type="EXPENSE",
                suggested_account_id=exp_id,
                suggestion_id="gem-sug-777",
                confidence=0.94,
                actor_id="accountant_carol",
            )
            logs = db.get_audit_logs(conn, action="AI_SUGGESTION_ACCEPTED", entity_type="bank_transaction", entity_id=str(tx_id))
            assert len(logs) == 1
            after = json.loads(logs[0]["after_json"])
            assert after["suggestion_id"] == "gem-sug-777"
            assert abs(after["confidence"] - 0.94) < 0.001
            assert after["accepted_by"] == "accountant_carol"
        finally:
            conn.close()


def test_hash_chain_verification_and_tamper_detection() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        conn = _make_temp_client_db(Path(tmp))
        try:
            db.record_audit_log(conn, action="CREATE", entity_type="invoice", entity_id=101, after_json={"total": 1000}, actor_id="alice")
            db.record_audit_log(conn, action="UPDATE", entity_type="invoice", entity_id=101, before_json={"status": "sent"}, after_json={"status": "paid"}, actor_id="alice")
            db.record_audit_log(conn, action="LOCK", entity_type="period_lock", entity_id="c1", after_json={"closing_date": "2026-06-30"}, actor_id="bob")

            # 1. Intact chain must verify cleanly
            v_ok = db.verify_audit_chain(conn)
            assert v_ok["valid"] is True, f"Expected intact chain, got {v_ok}"
            assert v_ok["checked_count"] == 3
            assert v_ok["first_broken_id"] is None

            # 2. Simulate an attacker bypassing the DB trigger on the test copy and tampering with row #2
            target_row_id = conn.execute("SELECT id FROM audit_logs ORDER BY id ASC LIMIT 1 OFFSET 1").fetchone()["id"]
            conn.execute("DROP TRIGGER IF EXISTS audit_logs_no_update")
            conn.execute("UPDATE audit_logs SET reason = 'FORGED REASON' WHERE id = ?", (target_row_id,))
            conn.commit()

            v_bad = db.verify_audit_chain(conn)
            assert v_bad["valid"] is False, "Expected tamper detection to fail verification"
            assert v_bad["first_broken_id"] == target_row_id, f"Expected broken row #{target_row_id}, got {v_bad}"
        finally:
            conn.close()


if __name__ == "__main__":
    test_posted_entries_and_audit_logs_cannot_be_updated_or_deleted()
    test_reversal_nets_to_zero_and_reenter_links_chain()
    test_ai_suggestion_acceptance_audit_log()
    test_hash_chain_verification_and_tamper_detection()
    print("ALL PHASE 2 IMMUTABLE LEDGER & AUDIT CHAIN TESTS PASSED (4/4).")
