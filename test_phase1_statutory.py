"""
Phase 1 Unit & Integration Tests:
- Effective-dated firm-level `statutory_rates` (`get_rate`) across 2025, 2026, and 2027 dates.
- Draft rows (2027 budget proposals) are NEVER selected until explicitly activated.
- Payroll tests for earnings below ceiling, exactly at ceiling, and above ceiling for 2025 vs 2026.
- Dedicated SDL expense (5220) and payable (2240) posting with strict double-entry balance.
- Per-client `eligible_for_tot` flag and `wht_account_mappings` (category-specific WHT rates).
- 2026 NAPSA ceiling impact report & correcting entry creation without mutating posted runs.
"""

import os
import tempfile
from pathlib import Path

from backend import database as db
from backend import statutory


def run_phase1_tests() -> None:
    tmp_dir = Path(tempfile.mkdtemp(prefix="harness_p1_"))
    test_firm_db = tmp_dir / "firm_test.db"

    # ------------------------------------------------------------------
    # 1. get_rate across effective dates + draft exclusion
    # ------------------------------------------------------------------
    # NAPSA ceilings: 2025 vs 2026
    assert statutory.get_rate("NAPSA", "monthly_insurable_ceiling", "2025-06-30", firm_db_path=test_firm_db) == 34164.0
    assert statutory.get_rate("NAPSA", "monthly_max_contribution", "2025-12-31", firm_db_path=test_firm_db) == 1708.20
    assert statutory.get_rate("NAPSA", "monthly_insurable_ceiling", "2026-01-01", firm_db_path=test_firm_db) == 37236.0
    assert statutory.get_rate("NAPSA", "monthly_max_contribution", "2026-06-30", firm_db_path=test_firm_db) == 1861.80

    # Due dates
    assert int(statutory.get_rate("PAYE", "filing_due_day", "2026-06-30", firm_db_path=test_firm_db)) == 10
    assert int(statutory.get_rate("SDL", "filing_due_day", "2026-06-30", firm_db_path=test_firm_db)) == 10
    assert int(statutory.get_rate("WHT", "filing_due_day", "2026-06-30", firm_db_path=test_firm_db)) == 14
    assert int(statutory.get_rate("TOT", "filing_due_day", "2026-06-30", firm_db_path=test_firm_db)) == 14
    assert int(statutory.get_rate("VAT", "filing_due_day", "2026-06-30", firm_db_path=test_firm_db)) == 18
    assert int(statutory.get_rate("NAPSA", "filing_due_day", "2026-06-30", firm_db_path=test_firm_db)) == 10
    assert int(statutory.get_rate("NHIMA", "filing_due_day", "2026-06-30", firm_db_path=test_firm_db)) == 10

    # WHT category-specific rates
    assert statutory.get_rate("WHT", "resident_management_consultancy_rate", "2026-06-30", firm_db_path=test_firm_db) == 0.15
    assert statutory.get_rate("WHT", "rent_rate", "2026-06-30", firm_db_path=test_firm_db) == 0.10
    assert statutory.get_rate("WHT", "resident_contractors_rate", "2026-06-30", firm_db_path=test_firm_db) == 0.00
    assert statutory.get_rate("WHT", "non_resident_contractors_rate", "2026-06-30", firm_db_path=test_firm_db) == 0.20
    assert statutory.get_rate("WHT", "non_resident_management_consultancy_rate", "2026-06-30", firm_db_path=test_firm_db) == 0.20

    # Draft rows (2027 proposals) MUST NEVER be selected!
    assert statutory.get_rate("VAT", "standard_rate", "2027-06-30", firm_db_path=test_firm_db) == 0.16
    bands_2027_draft = statutory.get_paye_bands("2027-06-30", firm_db_path=test_firm_db)
    assert len(bands_2027_draft) == 4
    assert bands_2027_draft[-1]["rate"] == 0.37

    # Activating the 2027 VAT draft only affects 2027+, NOT 2026!
    all_rates = statutory.list_statutory_rates(firm_db_path=test_firm_db)["rates"]
    vat_2027_row = next(r for r in all_rates if r["tax_code"] == "VAT" and r["parameter"] == "standard_rate" and r["effective_from"] == "2027-01-01")
    assert vat_2027_row["status"] == "draft"
    statutory.update_statutory_rate_metadata(vat_2027_row["id"], status="active", firm_db_path=test_firm_db)
    assert statutory.get_rate("VAT", "standard_rate", "2027-06-30", firm_db_path=test_firm_db) == 0.165
    assert statutory.get_rate("VAT", "standard_rate", "2026-12-31", firm_db_path=test_firm_db) == 0.16
    # Revert back to draft
    statutory.update_statutory_rate_metadata(vat_2027_row["id"], status="draft", firm_db_path=test_firm_db)
    assert statutory.get_rate("VAT", "standard_rate", "2027-06-30", firm_db_path=test_firm_db) == 0.16
    print("[PASS] 1. get_rate effective dating & draft exclusion")

    # ------------------------------------------------------------------
    # 2. Payroll tests: below, at, and above ceiling for 2025 vs 2026
    # ------------------------------------------------------------------
    cid = "test_phase1_client"
    db_path = db.get_client_db_path(cid)
    if db_path.exists():
        os.remove(db_path)

    db.init_client_db(cid, seed_default_coa=True)
    conn = db.get_conn(cid)
    try:
        db.update_client_tax_profile(
            conn,
            industry="Information Technology",
            entity_type="Limited Company",
            annual_turnover=1500000.0,
            is_appointed_rent_wht_agent=1,
            eligible_for_tot=0,
        )

        # 2025 month (ceiling K34,164 -> max K1,708.20 each)
        p25 = db.calculate_zambian_payroll(
            conn,
            [
                {"name": "Below25", "basic_pay": 20000.0, "allowances": 0.0},
                {"name": "At25", "basic_pay": 34164.0, "allowances": 0.0},
                {"name": "Above25", "basic_pay": 45000.0, "allowances": 0.0},
            ],
            pay_date="2025-06-30",
            firm_db_path=test_firm_db,
        )
        by_name_25 = {e["name"]: e for e in p25["employees"]}
        assert by_name_25["Below25"]["napsa_employee"] == 1000.00
        assert by_name_25["Below25"]["napsa_employer"] == 1000.00
        assert by_name_25["At25"]["napsa_employee"] == 1708.20
        assert by_name_25["At25"]["napsa_employer"] == 1708.20
        assert by_name_25["Above25"]["napsa_employee"] == 1708.20
        assert by_name_25["Above25"]["napsa_employer"] == 1708.20

        # 2026 month (ceiling K37,236 -> max K1,861.80 each, SDL 0.5%)
        p26 = db.calculate_zambian_payroll(
            conn,
            [
                {"name": "Below26", "basic_pay": 20000.0, "allowances": 0.0},
                {"name": "At26", "basic_pay": 37236.0, "allowances": 0.0},
                {"name": "Above26", "basic_pay": 45000.0, "allowances": 0.0},
            ],
            pay_date="2026-06-30",
            firm_db_path=test_firm_db,
        )
        by_name_26 = {e["name"]: e for e in p26["employees"]}
        assert by_name_26["Below26"]["napsa_employee"] == 1000.00
        assert by_name_26["At26"]["napsa_employee"] == 1861.80
        assert by_name_26["At26"]["napsa_employer"] == 1861.80
        assert by_name_26["Above26"]["napsa_employee"] == 1861.80
        assert by_name_26["Above26"]["napsa_employer"] == 1861.80
        assert by_name_26["Above26"]["nhima_employee"] == 450.00
        assert by_name_26["Above26"]["sdl_employer"] == 225.00
        print("[PASS] 2. Payroll below/at/above ceiling for 2025 & 2026")

        # ------------------------------------------------------------------
        # 3. Dedicated SDL accounts (5220 Expense & 2240 Payable) + balance
        # ------------------------------------------------------------------
        bank_acc = conn.execute("SELECT id FROM accounts WHERE subtype = 'Bank' LIMIT 1").fetchone()["id"]
        post_res = db.post_zambian_payroll_journal(
            conn,
            pay_date="2026-06-30",
            payment_account_id=bank_acc,
            employees=[{"name": "Exec", "basic_pay": 40000.0, "allowances": 0.0}],
            reference="PAY-2026-06",
        )
        je_id = post_res["journal_entry_id"]
        lines = conn.execute(
            """
            SELECT a.code, jl.debit, jl.credit
            FROM journal_lines jl
            JOIN accounts a ON a.id = jl.account_id
            WHERE jl.journal_entry_id = ?
            """,
            (je_id,),
        ).fetchall()
        by_code = {r["code"]: (r["debit"], r["credit"]) for r in lines}
        assert by_code["5220"] == (200.0, 0.0), f"Expected Dr 5220 = 200.0, got {by_code.get('5220')}"
        assert by_code["2240"] == (0.0, 200.0), f"Expected Cr 2240 = 200.0, got {by_code.get('2240')}"
        assert abs(sum(r["debit"] for r in lines) - sum(r["credit"] for r in lines)) < 0.001
        print("[PASS] 3. Dedicated SDL accounts (5220 Expense / 2240 Payable) balanced")

        # ------------------------------------------------------------------
        # 4. WHT Account Mappings & per-client TOT eligibility
        # ------------------------------------------------------------------
        rent_acc = conn.execute("SELECT id FROM accounts WHERE code = '6500'").fetchone()["id"]
        prof_acc = conn.execute("SELECT id FROM accounts WHERE code = '6250'").fetchone()["id"]
        contr_acc = conn.execute("SELECT id FROM accounts WHERE code = '6150'").fetchone()["id"]

        db.set_wht_account_mapping(conn, rent_acc, "rent")
        db.set_wht_account_mapping(conn, prof_acc, "resident_management_consultancy")
        db.set_wht_account_mapping(conn, contr_acc, "non_resident_contractors")

        db.create_journal_entry(
            conn,
            entry_date="2026-05-15",
            reference="EXP-WHT-TEST",
            memo="Rent, Legal, and Non-Res Contractor expenses",
            lines=[
                {"account_id": rent_acc, "debit": 10000.0, "credit": 0.0},
                {"account_id": prof_acc, "debit": 10000.0, "credit": 0.0},
                {"account_id": contr_acc, "debit": 10000.0, "credit": 0.0},
                {"account_id": bank_acc, "debit": 0.0, "credit": 30000.0},
            ],
        )

        zra = db.get_zra_tax_summary(conn, "2026-05-01", "2026-05-31", firm_db_path=test_firm_db)
        assert zra["turnover_tax"]["is_eligible"] is False
        wht_by_code = {b["code"]: b for b in zra["withholding_tax"]["breakdown"]}
        assert wht_by_code["6500"]["wht_amount"] == 1000.0  # 10% Rent WHT (appointed agent)
        assert wht_by_code["6250"]["wht_amount"] == 1500.0  # 15% Resident Management/Consultancy
        assert wht_by_code["6150"]["wht_amount"] == 2000.0  # 20% Non-Resident Contractors
        assert zra["withholding_tax"]["wht_payable"] == 4500.0
        print("[PASS] 4. WHT category mappings (10% / 15% / 20%) & TOT eligibility")

        # ------------------------------------------------------------------
        # 5. 2026 NAPSA Ceiling Impact Report & Correcting Entry
        # ------------------------------------------------------------------
        acc_ids = db._ensure_statutory_payroll_accounts(conn)
        # Simulate an existing 2026 posted payroll run that used the OLD 2025 cap (K1,708.20 each = K3,416.40 combined)
        old_cap_je_id = db.create_journal_entry(
            conn,
            entry_date="2026-01-31",
            reference="PAY-2026-01-OLDCAP",
            memo="Jan 2026 Payroll posted under old NAPSA cap",
            lines=[
                {"account_id": acc_ids["6400"], "debit": 40000.0, "credit": 0.0},
                {"account_id": acc_ids["5210"], "debit": 2108.20, "credit": 0.0},
                {"account_id": bank_acc, "debit": 0.0, "credit": 38691.80},
                {"account_id": acc_ids["2220"], "debit": 0.0, "credit": 3416.40},
            ],
        )

        impact = db.get_napsa_2026_ceiling_impact_report(client_id=cid, firm_db_path=test_firm_db)
        assert impact["affected_count"] == 1, f"Expected 1 affected run, got {impact}"
        run = impact["affected_runs"][0]
        assert run["journal_entry_id"] == old_cap_je_id
        assert run["posted_napsa"] == 3416.40
        assert run["correct_napsa"] == 3723.60
        assert run["difference"] == 307.20
        assert run["already_adjusted"] is False

        # Create correcting entry ONLY when explicitly triggered
        adj = db.create_napsa_ceiling_correcting_entry(
            client_id=cid,
            original_je_id=old_cap_je_id,
            adjustment_date="2026-02-05",
            actor_id="TestAdmin",
            firm_db_path=test_firm_db,
        )
        assert adj["difference"] == 307.20
        assert adj["reference"] == f"JE-ADJ-NAPSA-{old_cap_je_id}"

        # Original posted JE MUST remain completely untouched
        orig_napsa = conn.execute(
            "SELECT credit FROM journal_lines WHERE journal_entry_id = ? AND account_id = ?",
            (old_cap_je_id, acc_ids["2220"]),
        ).fetchone()["credit"]
        assert orig_napsa == 3416.40

        # Report now shows already_adjusted = True
        impact_after = db.get_napsa_2026_ceiling_impact_report(client_id=cid, firm_db_path=test_firm_db)
        assert impact_after["affected_runs"][0]["already_adjusted"] is True
        assert impact_after["unadjusted_count"] == 0

        # Trial balance strictly balanced
        tb = db.get_trial_balance(conn, "2026-12-31")
        assert tb["is_balanced"]
        print("[PASS] 5. 2026 NAPSA ceiling impact report & non-destructive correcting entry")

    finally:
        conn.close()
        if db_path.exists():
            os.remove(db_path)
        if test_firm_db.exists():
            os.remove(test_firm_db)
        try:
            tmp_dir.rmdir()
        except Exception:
            pass

    print("\nALL PHASE 1 STATUTORY TABLE & PAYROLL TESTS PASSED!")


if __name__ == "__main__":
    run_phase1_tests()
