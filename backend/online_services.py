"""
Online Integrations & Cloud Sync Engine for Harness Accounting:
1. Gemini AI Integration (`GEMINI_API_KEY`):
   - PDF / Image Bank Statement & Receipt Extraction into structured rows (Date, Description, Payee, Amount, Reference)
   - AI-Assisted Smart Categorization for unmatched bank feed lines against the client's Chart of Accounts
2. Live Foreign Currency Exchange Rates:
   - Fetches live FX rates from open.er-api.com / api.frankfurter.app with local caching (`data/fx_cache.json`)
   - Converts foreign currency bank statements or transactions into the client's home currency automatically
3. Cloud Sync (Firebase Realtime DB / Firestore REST or Custom Webhook + Google Drive Sync status):
   - Push & Pull full client ledger snapshots to/from a configured cloud endpoint (`cloud_sync_url` / Firebase URL)
   - Generate standalone shareable interactive HTML financial report packages for clients
"""

import os
import re
import ssl
import json
import base64
import datetime
import urllib.request
import urllib.error
from pathlib import Path
from typing import Any

import certifi
from backend import database as db


DATA_DIR = db.DATA_DIR
SETTINGS_PATH = DATA_DIR / "online_settings.json"
FX_CACHE_PATH = DATA_DIR / "fx_cache.json"

FALLBACK_FX_RATES_USD = {
    "USD": 1.0,
    "EUR": 0.92,
    "GBP": 0.79,
    "ZAR": 18.15,
    "CAD": 1.38,
    "AUD": 1.52,
    "JPY": 153.20,
    "CHF": 0.88,
    "INR": 84.10,
    "KES": 129.00,
    "NGN": 1620.00,
    "BWP": 13.55,
    "ZMW": 26.80,
}


def _ssl_context() -> ssl.SSLContext:
    try:
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _load_dotenv_key(key_name: str) -> str:
    """Check environment, project `.env`, or `~/.env` without printing secrets."""
    val = os.environ.get(key_name, "").strip()
    if val:
        return val
    for env_path in (db.BASE_DIR / ".env", DATA_DIR.parent / ".env", Path.home() / ".env"):
        if env_path.exists():
            try:
                for line in env_path.read_text(encoding="utf-8").splitlines():
                    line_s = line.strip()
                    if line_s.startswith(f"{key_name}="):
                        return line_s.split("=", 1)[1].strip().strip('"').strip("'")
            except Exception:
                pass
    return ""


def get_online_settings() -> dict[str, Any]:
    db.ensure_dirs()
    defaults = {
        "gemini_model": "gemini-2.5-flash",
        "gemini_api_key": "",
        "cloud_sync_url": "",
        "cloud_sync_api_key": "",
        "last_cloud_sync": None,
        "base_currency": "ZMW",
    }
    if SETTINGS_PATH.exists():
        try:
            saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            defaults.update(saved)
        except Exception:
            pass

    env_key = _load_dotenv_key("GEMINI_API_KEY")
    has_gemini_key = bool(defaults.get("gemini_api_key") or env_key)
    is_gdrive = "GoogleDrive" in str(DATA_DIR.resolve()) or "My Drive" in str(DATA_DIR.resolve())

    return {
        "gemini_model": defaults.get("gemini_model") or "gemini-2.5-flash",
        "has_gemini_key": has_gemini_key,
        "gemini_key_masked": "••••••••" + (defaults["gemini_api_key"][-4:] if len(defaults.get("gemini_api_key", "")) >= 4 else ("(from .env)" if env_key else "")),
        "cloud_sync_url": defaults.get("cloud_sync_url") or "",
        "has_cloud_sync_key": bool(defaults.get("cloud_sync_api_key")),
        "last_cloud_sync": defaults.get("last_cloud_sync"),
        "google_drive_active": is_gdrive,
        "workspace_path": str(DATA_DIR.resolve()),
    }


def save_online_settings(payload: dict[str, Any]) -> dict[str, Any]:
    db.ensure_dirs()
    current = {}
    if SETTINGS_PATH.exists():
        try:
            current = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        except Exception:
            current = {}

    if "gemini_model" in payload and payload["gemini_model"]:
        current["gemini_model"] = str(payload["gemini_model"]).strip()
    if "gemini_api_key" in payload:
        k = str(payload["gemini_api_key"]).strip()
        if k and not k.startswith("••••"):
            current["gemini_api_key"] = k
        elif k == "":
            current["gemini_api_key"] = ""
    if "cloud_sync_url" in payload:
        current["cloud_sync_url"] = str(payload["cloud_sync_url"]).strip()
    if "cloud_sync_api_key" in payload:
        ck = str(payload["cloud_sync_api_key"]).strip()
        if ck and not ck.startswith("••••"):
            current["cloud_sync_api_key"] = ck
        elif ck == "":
            current["cloud_sync_api_key"] = ""

    SETTINGS_PATH.write_text(json.dumps(current, indent=2), encoding="utf-8")
    return get_online_settings()


def _resolve_gemini_key() -> str:
    if SETTINGS_PATH.exists():
        try:
            saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if saved.get("gemini_api_key"):
                return str(saved["gemini_api_key"]).strip()
        except Exception:
            pass
    return _load_dotenv_key("GEMINI_API_KEY")


def _resolve_gemini_model() -> str:
    if SETTINGS_PATH.exists():
        try:
            saved = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if saved.get("gemini_model"):
                return str(saved["gemini_model"]).strip()
        except Exception:
            pass
    return "gemini-2.5-flash"


# ==============================================================================
# 1. Live Foreign Exchange (FX) Rate Engine
# ==============================================================================

def get_fx_rates(base_currency: str = "ZMW", force_refresh: bool = False) -> dict[str, Any]:
    """
    Fetch live exchange rates for `base_currency` from open.er-api.com (free, no API key needed),
    falling back to cached or built-in rates if offline.
    """
    base = (base_currency or "ZMW").upper().strip()
    db.ensure_dirs()

    # Check local cache first (valid for 12 hours unless force_refresh)
    if FX_CACHE_PATH.exists() and not force_refresh:
        try:
            cached = json.loads(FX_CACHE_PATH.read_text(encoding="utf-8"))
            if cached.get("base") == base and cached.get("rates"):
                fetched_at = cached.get("fetched_at", "")
                if fetched_at:
                    dt = datetime.datetime.fromisoformat(fetched_at)
                    age_hours = (datetime.datetime.now() - dt).total_seconds() / 3600.0
                    if age_hours < 12:
                        return cached
        except Exception:
            pass

    url = f"https://open.er-api.com/v6/latest/{base}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "HarnessAccounting/2.0"})
        with urllib.request.urlopen(req, timeout=8, context=_ssl_context()) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if data.get("result") == "success" and data.get("rates"):
                out = {
                    "base": base,
                    "source": "live (open.er-api.com)",
                    "fetched_at": datetime.datetime.now().isoformat(timespec="seconds"),
                    "rates": data["rates"],
                }
                FX_CACHE_PATH.write_text(json.dumps(out, indent=2), encoding="utf-8")
                return out
    except Exception:
        pass

    # Fallback calculation using FALLBACK_FX_RATES_USD
    base_in_usd = FALLBACK_FX_RATES_USD.get(base, 1.0)
    computed_rates = {
        curr: round(rate / base_in_usd, 6)
        for curr, rate in FALLBACK_FX_RATES_USD.items()
    }
    return {
        "base": base,
        "source": "offline-fallback",
        "fetched_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "rates": computed_rates,
    }


def convert_currency_amount(amount: float, from_currency: str, to_currency: str) -> dict[str, Any]:
    from_c = (from_currency or "USD").upper().strip()
    to_c = (to_currency or "USD").upper().strip()
    if from_c == to_c:
        return {
            "original_amount": round(float(amount), 2),
            "from_currency": from_c,
            "to_currency": to_c,
            "rate": 1.0,
            "converted_amount": round(float(amount), 2),
            "source": "same-currency",
        }
    fx_data = get_fx_rates(base_currency=from_c)
    rates = fx_data.get("rates", {})
    if to_c not in rates:
        raise ValueError(f"Exchange rate for {from_c} -> {to_c} not found.")
    rate = float(rates[to_c])
    converted = round(float(amount) * rate, 2)
    return {
        "original_amount": round(float(amount), 2),
        "from_currency": from_c,
        "to_currency": to_c,
        "rate": round(rate, 6),
        "converted_amount": converted,
        "source": fx_data.get("source", "live"),
    }


# ==============================================================================
# 2. Gemini AI Integration: Smart Categorization & PDF/Image Statement Extraction
# ==============================================================================

def _call_gemini_json(parts: list[dict[str, Any]], system_instruction: str) -> Any:
    api_key = _resolve_gemini_key()
    if not api_key:
        raise ValueError(
            "Gemini API key is not configured yet. Open 'Cloud, AI & FX' in the sidebar to enter your Gemini API Key (or set GEMINI_API_KEY in ~/.env)."
        )
    model = _resolve_gemini_model()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"

    payload = {
        "systemInstruction": {"parts": [{"text": system_instruction}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=45, context=_ssl_context()) as resp:
            resp_data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        raise ValueError(f"Gemini API HTTP {e.code}: {err_body[:300]}")
    except Exception as e:
        raise ValueError(f"Failed to reach Gemini API: {e}")

    candidates = resp_data.get("candidates") or []
    if not candidates:
        raise ValueError("Gemini API returned no candidates.")
    text = candidates[0].get("content", {}).get("parts", [{}])[0].get("text", "")
    text_clean = text.strip()
    if text_clean.startswith("```"):
        text_clean = re.sub(r"^```(?:json)?|```$", "", text_clean, flags=re.MULTILINE).strip()
    return json.loads(text_clean)


def ai_categorize_unmatched_transactions(
    conn, bank_account_id: int | None = None
) -> dict[str, Any]:
    """
    Use Gemini AI to analyze all unmatched bank transactions and map each one to the most
    appropriate account in the client's Chart of Accounts + clean up the Payee name.
    """
    accounts = [
        {
            "id": r["id"],
            "code": r["code"],
            "name": r["name"],
            "type": r["type"],
            "subtype": r["subtype"],
        }
        for r in conn.execute("SELECT id, code, name, type, subtype FROM accounts WHERE is_active = 1 ORDER BY code ASC").fetchall()
    ]

    sql = "SELECT id, tx_date, description, payee, amount FROM bank_transactions WHERE status = 'unmatched'"
    params: list[Any] = []
    if bank_account_id:
        sql += " AND bank_account_id = ?"
        params.append(int(bank_account_id))
    sql += " ORDER BY tx_date DESC LIMIT 50"

    txs = [dict(r) for r in conn.execute(sql, params).fetchall()]
    if not txs:
        return {"matched_count": 0, "message": "No unmatched bank transactions to categorize."}

    sys_prompt = (
        "You are an expert CPA and bookkeeper. Given a client's Chart of Accounts and a list of unmatched bank transactions "
        "(where positive amount = Money In/Deposit and negative amount = Money Out/Withdrawal), assign the best matching "
        "`account_id` from the Chart of Accounts and a clean `payee` name for each transaction.\n"
        "Return a JSON array of objects with keys: `tx_id` (int), `account_id` (int), `payee` (string), `confidence` (string: high/medium)."
    )
    user_prompt = json.dumps(
        {
            "chart_of_accounts": accounts,
            "unmatched_transactions": txs,
        }
    )

    suggestions = _call_gemini_json([{"text": user_prompt}], sys_prompt)
    if isinstance(suggestions, dict) and "suggestions" in suggestions:
        suggestions = suggestions["suggestions"]

    valid_account_ids = {a["id"] for a in accounts}
    updated = 0
    if isinstance(suggestions, list):
        for item in suggestions:
            tx_id = item.get("tx_id")
            acc_id = item.get("account_id")
            payee = str(item.get("payee") or "").strip()
            if tx_id and acc_id and int(acc_id) in valid_account_ids:
                conn.execute(
                    """
                    UPDATE bank_transactions
                    SET suggested_account_id = ?,
                        payee = CASE WHEN payee = '' THEN ? ELSE payee END
                    WHERE id = ? AND status = 'unmatched'
                    """,
                    (int(acc_id), payee, int(tx_id)),
                )
                updated += 1
    conn.commit()
    return {"matched_count": updated}


def ai_extract_pdf_or_image_statement(filename: str, content_b64: str) -> dict[str, Any]:
    """
    Use Gemini Multimodal API to extract bank statement rows or receipt details from a PDF or image file
    into the exact structure expected by the Bank Statement Column Mapper.
    """
    lower = filename.lower()
    if lower.endswith(".pdf"):
        mime_type = "application/pdf"
    elif lower.endswith(".png"):
        mime_type = "image/png"
    elif lower.endswith(".webp"):
        mime_type = "image/webp"
    else:
        mime_type = "image/jpeg"

    sys_prompt = (
        "You are a financial document extraction engine. Extract all bank statement transactions (or receipt line items) "
        "from the attached PDF or image.\n"
        "Return a JSON object with a single key `rows`, where each element is an array of 5 strings:\n"
        "[Date (YYYY-MM-DD), Description, Payee, Reference, SignedAmount]\n"
        "Important: Deposits / Money In must be positive numbers (e.g. '1250.00'), and Withdrawals / Charges / Money Out "
        "must be negative numbers (e.g. '-45.20')."
    )

    parts = [
        {"inlineData": {"mimeType": mime_type, "data": content_b64}},
        {"text": f"Extract all transactions from '{filename}' into JSON with `rows`: [[Date, Description, Payee, Reference, Amount], ...]"},
    ]
    res = _call_gemini_json(parts, sys_prompt)
    extracted_rows = res.get("rows", []) if isinstance(res, dict) else (res if isinstance(res, list) else [])

    headers = ["Date", "Description", "Payee", "Reference", "Amount"]
    cleaned_rows = []
    for r in extracted_rows:
        if isinstance(r, list) and len(r) >= 2:
            row5 = [str(r[i]).strip() if i < len(r) else "" for i in range(5)]
            cleaned_rows.append(row5)
        elif isinstance(r, dict):
            cleaned_rows.append(
                [
                    str(r.get("date") or r.get("Date") or ""),
                    str(r.get("description") or r.get("Description") or ""),
                    str(r.get("payee") or r.get("Payee") or ""),
                    str(r.get("reference") or r.get("Reference") or ""),
                    str(r.get("amount") or r.get("Amount") or "0"),
                ]
            )

    if not cleaned_rows:
        raise ValueError("Gemini could not find any transaction rows in the uploaded PDF/image.")

    return {
        "filename": filename,
        "headers": headers,
        "suggested_mapping": {
            "date": 0,
            "description": 1,
            "payee": 2,
            "reference": 3,
            "amount": 4,
            "debit": None,
            "credit": None,
        },
        "preview_rows": cleaned_rows[:15],
        "all_rows": cleaned_rows,
        "total_rows": len(cleaned_rows),
        "extracted_by_ai": True,
    }


# ==============================================================================
# 3. Cloud Sync (Firebase Realtime DB / Custom REST Endpoint) & Snapshot Export
# ==============================================================================

def export_client_snapshot(conn, client_meta: dict[str, Any]) -> dict[str, Any]:
    """Serialize an entire client's SQLite database into a portable JSON cloud snapshot."""
    tables = [
        "accounts",
        "journal_entries",
        "journal_lines",
        "bank_imports",
        "bank_transactions",
        "categorization_rules",
        "invoices",
        "bills",
    ]
    dump: dict[str, list[dict[str, Any]]] = {}
    for tbl in tables:
        rows = conn.execute(f"SELECT * FROM {tbl} ORDER BY id ASC").fetchall()
        dump[tbl] = [dict(r) for r in rows]

    return {
        "schema_version": 2,
        "exported_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "client": client_meta,
        "tables": dump,
    }


def import_client_snapshot(conn, snapshot: dict[str, Any]) -> None:
    """Restore a client's SQLite database from a cloud snapshot."""
    tables_data = snapshot.get("tables") or {}
    if not tables_data:
        raise ValueError("Invalid snapshot: missing `tables` data.")

    conn.execute("PRAGMA foreign_keys = OFF;")
    conn.execute("DROP TRIGGER IF EXISTS journal_lines_no_delete_posted;")
    conn.execute("DROP TRIGGER IF EXISTS journal_lines_no_update_posted;")
    conn.execute("DROP TRIGGER IF EXISTS journal_entries_no_delete_posted;")
    conn.execute("DROP TRIGGER IF EXISTS journal_entries_no_update_core;")
    conn.execute("DROP TRIGGER IF EXISTS audit_logs_no_delete;")
    conn.execute("DROP TRIGGER IF EXISTS audit_logs_no_update;")
    try:
        for tbl in [
            "bills",
            "invoices",
            "categorization_rules",
            "bank_transactions",
            "bank_imports",
            "journal_lines",
            "journal_entries",
            "accounts",
        ]:
            if tbl in tables_data:
                conn.execute(f"DELETE FROM {tbl};")
                rows = tables_data[tbl]
                for r in rows:
                    cols = list(r.keys())
                    placeholders = ",".join("?" for _ in cols)
                    col_names = ",".join(cols)
                    conn.execute(
                        f"INSERT INTO {tbl} ({col_names}) VALUES ({placeholders})",
                        [r[c] for c in cols],
                    )
        conn.commit()
    finally:
        conn.execute("PRAGMA foreign_keys = ON;")
        import backend.database as db
        db._ensure_extra_tables(conn)


def cloud_sync_push(conn, client_meta: dict[str, Any]) -> dict[str, Any]:
    """Push the active client's accounting book snapshot to the configured Firebase / Cloud REST URL."""
    settings = {}
    if SETTINGS_PATH.exists():
        settings = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))

    base_url = (settings.get("cloud_sync_url") or "").strip().rstrip("/")
    if not base_url:
        raise ValueError("Cloud Sync URL is not configured. Enter your Firebase Realtime Database URL or Cloud Webhook URL in Cloud & AI Settings.")

    snapshot = export_client_snapshot(conn, client_meta)
    client_id = client_meta["id"]

    # Support Firebase Realtime Database URLs automatically (`https://<project>.firebaseio.com`)
    if "firebaseio.com" in base_url or "firebasedatabase.app" in base_url:
        target_url = f"{base_url}/harness_accounting/clients/{client_id}.json"
        if settings.get("cloud_sync_api_key"):
            target_url += f"?auth={settings['cloud_sync_api_key']}"
    else:
        target_url = f"{base_url}/{client_id}"

    headers = {"Content-Type": "application/json", "User-Agent": "HarnessAccounting/2.0"}
    if settings.get("cloud_sync_api_key") and "firebase" not in base_url:
        headers["Authorization"] = f"Bearer {settings['cloud_sync_api_key']}"

    req = urllib.request.Request(
        target_url,
        data=json.dumps(snapshot).encode("utf-8"),
        headers=headers,
        method="PUT",
    )
    with urllib.request.urlopen(req, timeout=20, context=_ssl_context()) as resp:
        _ = resp.read()

    settings["last_cloud_sync"] = datetime.datetime.now().isoformat(timespec="seconds")
    SETTINGS_PATH.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    return {"ok": True, "synced_at": settings["last_cloud_sync"], "target_url": target_url}


def cloud_sync_pull(conn, client_meta: dict[str, Any]) -> dict[str, Any]:
    """Pull and restore the active client's accounting book snapshot from the configured Firebase / Cloud REST URL."""
    settings = {}
    if SETTINGS_PATH.exists():
        settings = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))

    base_url = (settings.get("cloud_sync_url") or "").strip().rstrip("/")
    if not base_url:
        raise ValueError("Cloud Sync URL is not configured.")

    client_id = client_meta["id"]
    if "firebaseio.com" in base_url or "firebasedatabase.app" in base_url:
        target_url = f"{base_url}/harness_accounting/clients/{client_id}.json"
        if settings.get("cloud_sync_api_key"):
            target_url += f"?auth={settings['cloud_sync_api_key']}"
    else:
        target_url = f"{base_url}/{client_id}"

    headers = {"Accept": "application/json", "User-Agent": "HarnessAccounting/2.0"}
    if settings.get("cloud_sync_api_key") and "firebase" not in base_url:
        headers["Authorization"] = f"Bearer {settings['cloud_sync_api_key']}"

    req = urllib.request.Request(target_url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=20, context=_ssl_context()) as resp:
        snapshot = json.loads(resp.read().decode("utf-8"))

    if not snapshot or not isinstance(snapshot, dict) or "tables" not in snapshot:
        raise ValueError(f"No cloud backup found at {target_url} for client '{client_id}'.")

    import_client_snapshot(conn, snapshot)
    settings["last_cloud_sync"] = datetime.datetime.now().isoformat(timespec="seconds")
    SETTINGS_PATH.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    return {"ok": True, "synced_at": settings["last_cloud_sync"]}
