"""
Gemini Auto-Match for unallocated bank transactions (google-genai SDK + Pydantic response_schema).

Read-only against the ledger: this module only SUGGESTS matches. Approvals are posted through
the existing ledger methods in `backend.database` (record_invoice_payment, record_bill_payment,
categorize_bank_transaction) — no schema or ledger logic is changed here.
"""

import os
import json
import sqlite3
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from backend import database as db
from backend.online_services import _load_dotenv_key

GEMINI_MATCH_MODEL = "gemini-3.5-flash-lite"

# Use the existing .env file (project `.env` or `~/.env`) for the key, then expose it via os.getenv.
if not os.getenv("GEMINI_API_KEY", "").strip():
    _env_key = _load_dotenv_key("GEMINI_API_KEY")
    if _env_key:
        os.environ["GEMINI_API_KEY"] = _env_key


# ==============================================================================
# Structured output schema
# ==============================================================================

class TransactionMatch(BaseModel):
    transaction_id: str
    matched_record_id: Optional[str] = Field(
        default=None,
        description="ID of the matched open record (e.g. 'INV-12', 'BILL-4', 'PAY-87'), or null if none.",
    )
    suggested_account_id: str = Field(description="Chart of Accounts id to post against.")
    match_type: Literal["INVOICE", "BILL", "PAYROLL", "EXPENSE", "NO_MATCH"]
    confidence: float = Field(description="0.0 to 1.0")
    reasoning: str


class TransactionMatchList(BaseModel):
    matches: list[TransactionMatch]


_SYSTEM_PROMPT = (
    "You are an expert bookkeeper reconciling a bank feed. For each unallocated bank transaction "
    "(positive amount = money in, negative = money out), find the best match:\n"
    "- INVOICE: a deposit that pays an open customer invoice (amount and customer/payee should agree).\n"
    "- BILL: a withdrawal that pays an open vendor bill (amount and vendor should agree).\n"
    "- PAYROLL: a withdrawal that corresponds to an already-posted payroll run (net pay amount and date close).\n"
    "- EXPENSE: no open record matches, but the line clearly belongs to a Chart of Accounts category.\n"
    "- NO_MATCH: you cannot confidently allocate it.\n"
    "Rules: matched_record_id must be one of the provided open record ids (or null). "
    "suggested_account_id must be one of the provided chart_of_accounts ids. Never match one open record "
    "to more than one transaction. Use a lower confidence when amounts differ. Keep reasoning to one sentence. "
    "Return exactly one result per transaction."
)


def _get_client():
    try:
        from google import genai
    except ImportError:
        raise ValueError("The google-genai package is not installed (run: pip install google-genai pydantic).")

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise ValueError(
            "GEMINI_API_KEY is not set. Add GEMINI_API_KEY=... to your .env file and restart the app."
        )
    return genai.Client(api_key=api_key)


# ==============================================================================
# Core helper
# ==============================================================================

def match_unallocated_transactions(
    unallocated_transactions: list[dict[str, Any]],
    open_records: list[dict[str, Any]],
    chart_of_accounts: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Ask Gemini to match bank lines to open invoices/bills/payroll runs or a CoA account."""
    if not unallocated_transactions:
        return []

    from google.genai import types

    client = _get_client()
    payload = json.dumps(
        {
            "unallocated_transactions": unallocated_transactions,
            "open_records": open_records,
            "chart_of_accounts": chart_of_accounts,
        },
        default=str,
    )
    response = client.models.generate_content(
        model=GEMINI_MATCH_MODEL,
        contents=payload,
        config=types.GenerateContentConfig(
            system_instruction=_SYSTEM_PROMPT,
            temperature=0.1,
            response_mime_type="application/json",
            response_schema=TransactionMatchList,
        ),
    )

    parsed = getattr(response, "parsed", None)
    if parsed is None:
        parsed = TransactionMatchList.model_validate_json(response.text or '{"matches": []}')
    return [m.model_dump() for m in parsed.matches]


# ==============================================================================
# Data gathering from the existing tables (read-only)
# ==============================================================================

def gather_matching_inputs(
    conn: sqlite3.Connection,
    bank_account_id: int | None = None,
    limit: int = 60,
    transaction_ids: list[int] | None = None,
) -> tuple[list[dict], list[dict], list[dict]]:
    sql = (
        "SELECT bt.id, bt.bank_account_id, bt.tx_date, bt.description, bt.payee, bt.reference, bt.amount, "
        "a.name AS bank_account_name FROM bank_transactions bt JOIN accounts a ON a.id = bt.bank_account_id "
        "WHERE bt.status = 'unmatched'"
    )
    params: list[Any] = []
    if transaction_ids:
        sql += f" AND bt.id IN ({','.join('?' for _ in transaction_ids)})"
        params.extend(int(x) for x in transaction_ids)
    elif bank_account_id:
        sql += " AND bt.bank_account_id = ?"
        params.append(int(bank_account_id))
    sql += " ORDER BY bt.tx_date DESC, bt.id DESC LIMIT ?"
    params.append(int(limit))
    txs = [
        {
            "transaction_id": str(r["id"]),
            "date": r["tx_date"],
            "description": r["description"],
            "payee": r["payee"],
            "reference": r["reference"],
            "amount": round(float(r["amount"]), 2),
            "bank_account": r["bank_account_name"],
        }
        for r in conn.execute(sql, params).fetchall()
    ]

    open_records: list[dict] = []
    for r in conn.execute(
        "SELECT id, invoice_number, customer_name, issue_date, due_date, total, amount_paid "
        "FROM invoices WHERE status = 'sent'"
    ).fetchall():
        open_records.append(
            {
                "record_id": f"INV-{r['id']}",
                "type": "INVOICE",
                "number": r["invoice_number"],
                "party": r["customer_name"],
                "date": r["issue_date"],
                "due_date": r["due_date"],
                "open_amount": round(float(r["total"]) - float(r["amount_paid"]), 2),
            }
        )
    for r in conn.execute(
        "SELECT id, bill_number, vendor_name, issue_date, due_date, total, amount_paid "
        "FROM bills WHERE status = 'open'"
    ).fetchall():
        open_records.append(
            {
                "record_id": f"BILL-{r['id']}",
                "type": "BILL",
                "number": r["bill_number"],
                "party": r["vendor_name"],
                "date": r["issue_date"],
                "due_date": r["due_date"],
                "open_amount": round(float(r["total"]) - float(r["amount_paid"]), 2),
            }
        )
    # Payroll runs posted by post_zambian_payroll_journal: the bank credit line is the net pay paid out.
    for r in conn.execute(
        """
        SELECT je.id, je.entry_date, je.reference, jl.account_id AS bank_account_id, jl.credit AS net_pay
        FROM journal_entries je
        JOIN journal_lines jl ON jl.journal_entry_id = je.id
        JOIN accounts a ON a.id = jl.account_id
        WHERE je.payee LIKE 'Staff Payroll%' AND a.subtype IN ('Bank', 'Credit Card') AND jl.credit > 0
          AND NOT EXISTS (
              SELECT 1 FROM bank_transactions bt2
              WHERE bt2.status = 'categorized' AND bt2.memo = 'Gemini auto-match: PAYROLL PAY-' || je.id
          )
        ORDER BY je.entry_date DESC LIMIT 24
        """
    ).fetchall():
        open_records.append(
            {
                "record_id": f"PAY-{r['id']}",
                "type": "PAYROLL",
                "number": r["reference"],
                "party": "Staff Payroll",
                "date": r["entry_date"],
                "open_amount": -round(float(r["net_pay"]), 2),
            }
        )

    coa = [
        {"id": str(r["id"]), "code": r["code"], "name": r["name"], "type": r["type"], "subtype": r["subtype"]}
        for r in conn.execute(
            "SELECT id, code, name, type, subtype FROM accounts WHERE is_active = 1 ORDER BY code"
        ).fetchall()
    ]
    return txs, open_records, coa


def suggest_matches(
    conn: sqlite3.Connection,
    bank_account_id: int | None = None,
    transaction_ids: list[int] | None = None,
) -> dict[str, Any]:
    """Run Gemini matching and enrich each suggestion with display labels for the UI (no writes)."""
    txs, open_records, coa = gather_matching_inputs(conn, bank_account_id, transaction_ids=transaction_ids)
    if not txs:
        return {"suggestions": [], "message": "No unallocated bank transactions to match."}

    raw = match_unallocated_transactions(txs, open_records, coa)

    tx_by_id = {t["transaction_id"]: t for t in txs}
    rec_by_id = {r["record_id"]: r for r in open_records}
    acc_by_id = {a["id"]: a for a in coa}
    used_records: set[str] = set()
    out = []
    for m in raw:
        tx = tx_by_id.get(str(m.get("transaction_id")))
        if not tx:
            continue  # ignore hallucinated ids
        rec_id = m.get("matched_record_id")
        rec = rec_by_id.get(rec_id) if rec_id else None
        if rec_id and (not rec or rec_id in used_records):
            rec, rec_id = None, None
        if rec_id:
            used_records.add(rec_id)
        acc = acc_by_id.get(str(m.get("suggested_account_id")))
        match_type = m.get("match_type") or "NO_MATCH"
        if match_type in ("INVOICE", "BILL", "PAYROLL") and not rec:
            match_type = "EXPENSE" if acc else "NO_MATCH"
        out.append(
            {
                **m,
                "transaction_id": tx["transaction_id"],
                "matched_record_id": rec_id,
                "suggested_account_id": acc["id"] if acc else None,
                "match_type": match_type,
                "confidence": max(0.0, min(1.0, float(m.get("confidence") or 0.0))),
                "tx_date": tx["date"],
                "description": tx["description"],
                "payee": tx["payee"],
                "amount": tx["amount"],
                "record_label": f"{rec['number']} · {rec['party']} ({rec['open_amount']:,.2f})" if rec else "",
                "account_label": f"{acc['code']} - {acc['name']}" if acc else "",
            }
        )
    return {"suggestions": out, "model": GEMINI_MATCH_MODEL}


# ==============================================================================
# Approval: post via EXISTING ledger methods
# ==============================================================================

def approve_match(
    conn: sqlite3.Connection,
    transaction_id: int,
    match_type: str,
    matched_record_id: str | None = None,
    suggested_account_id: int | None = None,
    suggestion_id: str | None = None,
    confidence: float | None = None,
    actor_id: str = "Accountant",
) -> dict[str, Any]:
    tx = conn.execute("SELECT * FROM bank_transactions WHERE id = ?", (int(transaction_id),)).fetchone()
    if not tx:
        raise ValueError(f"Bank transaction {transaction_id} not found.")
    if tx["status"] != "unmatched":
        raise ValueError("This bank transaction has already been allocated.")
    db.assert_period_unlocked(tx["tx_date"])

    rec_num = int(str(matched_record_id).split("-")[-1]) if matched_record_id else None

    if match_type == "INVOICE" and rec_num:
        je_id = db.record_invoice_payment(conn, rec_num, tx["tx_date"], int(tx["bank_account_id"]))
    elif match_type == "BILL" and rec_num:
        je_id = db.record_bill_payment(conn, rec_num, tx["tx_date"], int(tx["bank_account_id"]))
    elif match_type == "PAYROLL" and rec_num:
        # Payroll was already posted to the bank by the payroll run. Mark the bank line as allocated
        # WITHOUT linking journal_entry_id, so the existing Undo can never delete the payroll journal.
        conn.execute(
            "UPDATE bank_transactions SET status = 'categorized', memo = ? WHERE id = ?",
            (f"Gemini auto-match: PAYROLL PAY-{rec_num}", int(transaction_id)),
        )
        db.record_audit_log(
            conn,
            action="AI_SUGGESTION_ACCEPTED",
            entity_type="bank_transaction",
            entity_id=int(transaction_id),
            before_json={"status": "unmatched"},
            after_json={
                "suggestion_id": suggestion_id or f"gemini-tx-{transaction_id}",
                "confidence": confidence,
                "match_type": match_type,
                "matched_record_id": matched_record_id,
                "journal_entry_id": rec_num,
                "accepted_by": actor_id,
            },
            reason=f"Accepted Gemini AI {match_type} suggestion (confidence={confidence})",
            actor_id=actor_id,
            commit=False,
        )
        conn.commit()
        return {"journal_entry_id": rec_num, "match_type": match_type}
    elif match_type == "EXPENSE" and suggested_account_id:
        je_id = db.categorize_bank_transaction(conn, int(transaction_id), account_id=int(suggested_account_id))
        db.record_audit_log(
            conn,
            action="AI_SUGGESTION_ACCEPTED",
            entity_type="bank_transaction",
            entity_id=int(transaction_id),
            before_json={"status": "unmatched"},
            after_json={
                "suggestion_id": suggestion_id or f"gemini-tx-{transaction_id}",
                "confidence": confidence,
                "match_type": match_type,
                "suggested_account_id": int(suggested_account_id),
                "journal_entry_id": je_id,
                "accepted_by": actor_id,
            },
            reason=f"Accepted Gemini AI {match_type} suggestion (confidence={confidence})",
            actor_id=actor_id,
        )
        return {"journal_entry_id": je_id, "match_type": match_type}
    else:
        raise ValueError("Nothing to post for this suggestion (no matched record or account).")

    # Link the bank line to the invoice/bill payment journal so it leaves "For review".
    conn.execute(
        "UPDATE bank_transactions SET status = 'categorized', journal_entry_id = ?, memo = ? WHERE id = ?",
        (je_id, f"Gemini auto-match: {match_type} {matched_record_id}", int(transaction_id)),
    )
    db.record_audit_log(
        conn,
        action="AI_SUGGESTION_ACCEPTED",
        entity_type="bank_transaction",
        entity_id=int(transaction_id),
        before_json={"status": "unmatched"},
        after_json={
            "suggestion_id": suggestion_id or f"gemini-tx-{transaction_id}",
            "confidence": confidence,
            "match_type": match_type,
            "matched_record_id": matched_record_id,
            "journal_entry_id": je_id,
            "accepted_by": actor_id,
        },
        reason=f"Accepted Gemini AI {match_type} suggestion (confidence={confidence})",
        actor_id=actor_id,
        commit=False,
    )
    conn.commit()
    return {"journal_entry_id": je_id, "match_type": match_type}
