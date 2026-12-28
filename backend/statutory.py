"""
Firm-level Effective-Dated Statutory Rates Engine (Zambia).
Stored in `data/firm.db` so all client workspaces share one canonical,
versioned source of truth for PAYE, NAPSA, NHIMA, SDL, VAT, TOT, WHT, and filing due dates.

Rules:
- `get_rate(tax_code, parameter, as_of_date)` ALWAYS uses the caller-provided
  `as_of_date` (payroll month, invoice date, or period end) — NEVER today's date.
- Rows with `status = 'draft'` are NEVER selected by `get_rate()`.
- Historical rows are never overwritten; changes are added as new effective-dated versions.
- `needs_verification` rows are usable in calculations (with prominent UI warnings)
  and must never be silently marked verified by code.
"""

from __future__ import annotations

import datetime
import os
import sqlite3
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
LEGACY_DATA_DIR = BASE_DIR / "data"


def resolve_data_dir() -> Path:
    """
    Resolves the canonical live SQLite data directory.
    - Respects `HARNESS_DATA_DIR` environment override when set.
    - On macOS, prefers `~/Library/Application Support/HarnessAccounting/data` so live
      SQLite WAL/SHM files never sit inside a cloud-synced Google Drive folder.
    - Falls back cleanly to `<workspace>/data` if Application Support is not writable.
    """
    env_dir = os.environ.get("HARNESS_DATA_DIR", "").strip()
    if env_dir:
        p = Path(env_dir).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        return p
    local_dir = Path.home() / "Library" / "Application Support" / "HarnessAccounting" / "data"
    try:
        local_dir.mkdir(parents=True, exist_ok=True)
        probe = local_dir / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return local_dir
    except Exception:
        return LEGACY_DATA_DIR


DATA_DIR = resolve_data_dir()
FIRM_DB_PATH = DATA_DIR / "firm.db"

VALID_STATUSES = ("active", "draft", "needs_verification")

WHT_CATEGORIES = (
    ("resident_management_consultancy", "Resident Management / Consultancy Fees", "resident_management_consultancy_rate"),
    ("rent", "Rent & Property Lease", "rent_rate"),
    ("resident_contractors", "Resident Contractors", "resident_contractors_rate"),
    ("non_resident_contractors", "Non-Resident Contractors", "non_resident_contractors_rate"),
    ("non_resident_management_consultancy", "Non-Resident Management / Consultancy Fees", "non_resident_management_consultancy_rate"),
)

# Canonical Phase 1 seed data:
# (tax_code, parameter, value, unit, effective_from, effective_to, status, source_note)
DEFAULT_STATUTORY_RATES: list[tuple[str, str, float, str, str, str | None, str, str]] = [
    # --- PAYE (Monthly progressive bands — needs_verification) ---
    ("PAYE", "band_1_upper", 5100.0, "ZMW", "2025-01-01", None, "needs_verification", "confirm against current official ZRA PAYE table"),
    ("PAYE", "band_1_rate", 0.0, "decimal", "2025-01-01", None, "needs_verification", "confirm against current official ZRA PAYE table"),
    ("PAYE", "band_2_upper", 7100.0, "ZMW", "2025-01-01", None, "needs_verification", "confirm against current official ZRA PAYE table"),
    ("PAYE", "band_2_rate", 0.20, "decimal", "2025-01-01", None, "needs_verification", "confirm against current official ZRA PAYE table"),
    ("PAYE", "band_3_upper", 9200.0, "ZMW", "2025-01-01", None, "needs_verification", "confirm against current official ZRA PAYE table"),
    ("PAYE", "band_3_rate", 0.30, "decimal", "2025-01-01", None, "needs_verification", "confirm against current official ZRA PAYE table"),
    ("PAYE", "band_4_rate", 0.37, "decimal", "2025-01-01", None, "needs_verification", "confirm against current official ZRA PAYE table"),
    ("PAYE", "filing_due_day", 10.0, "day_of_month", "2025-01-01", None, "active", "ZRA monthly PAYE return due 10th of following month"),

    # --- NAPSA (5% EE + 5% ER; 2025 ceiling K34,164 -> 2026 ceiling K37,236) ---
    ("NAPSA", "employee_rate", 0.05, "decimal", "2025-01-01", None, "active", "NAPSA statutory employee contribution 5%"),
    ("NAPSA", "employer_rate", 0.05, "decimal", "2025-01-01", None, "active", "NAPSA statutory employer contribution 5%"),
    ("NAPSA", "monthly_insurable_ceiling", 34164.0, "ZMW", "2025-01-01", "2025-12-31", "active", "2025 NAPSA monthly insurable earnings ceiling (max K1,708.20 each)"),
    ("NAPSA", "monthly_max_contribution", 1708.20, "ZMW", "2025-01-01", "2025-12-31", "active", "2025 NAPSA max monthly contribution each (5% of K34,164)"),
    ("NAPSA", "monthly_insurable_ceiling", 37236.0, "ZMW", "2026-01-01", None, "active", "2026 NAPSA monthly insurable earnings ceiling (max K1,861.80 each)"),
    ("NAPSA", "monthly_max_contribution", 1861.80, "ZMW", "2026-01-01", None, "active", "2026 NAPSA max monthly contribution each (5% of K37,236)"),
    ("NAPSA", "filing_due_day", 10.0, "day_of_month", "2025-01-01", None, "needs_verification", "sources conflict - confirm official NAPSA monthly filing due date"),

    # --- NHIMA (1% EE + 1% ER on basic salary, no cap) ---
    ("NHIMA", "employee_rate", 0.01, "decimal", "2025-01-01", None, "active", "NHIMA 1% employee contribution on basic salary, uncapped"),
    ("NHIMA", "employer_rate", 0.01, "decimal", "2025-01-01", None, "active", "NHIMA 1% employer contribution on basic salary, uncapped"),
    ("NHIMA", "filing_due_day", 10.0, "day_of_month", "2025-01-01", None, "needs_verification", "sources conflict - confirm official NHIMA monthly filing due date"),

    # --- SDL (Skills Development Levy: 0.5% employer-only on gross emoluments) ---
    ("SDL", "employer_rate", 0.005, "decimal", "2026-01-01", None, "needs_verification", "0.5% employer-only on gross emoluments - confirm current SDL rate and applicability"),
    ("SDL", "annual_turnover_threshold", 800000.0, "ZMW", "2026-01-01", None, "needs_verification", "Employers below K800,000 annual turnover exempt - confirm with ZRA"),
    ("SDL", "filing_due_day", 10.0, "day_of_month", "2026-01-01", None, "active", "ZRA monthly SDL return due 10th of following month"),

    # --- VAT (16% standard rate, K800,000 registration threshold) ---
    ("VAT", "standard_rate", 0.16, "decimal", "2025-01-01", None, "active", "Standard Zambian VAT rate 16%"),
    ("VAT", "registration_threshold", 800000.0, "ZMW", "2025-01-01", None, "active", "VAT registration threshold K800,000 annual turnover"),
    ("VAT", "filing_due_day", 18.0, "day_of_month", "2025-01-01", None, "active", "ZRA monthly VAT return due 18th of following month"),

    # --- Turnover Tax (TOT — needs_verification, conflicting sources) ---
    (
        "TOT",
        "rate",
        0.05,
        "decimal",
        "2026-01-01",
        None,
        "needs_verification",
        "Sources conflict: 4% vs 5%; threshold K800,000; consultancy/professional-services businesses may be excluded from TOT - confirm with ZRA.",
    ),
    (
        "TOT",
        "annual_threshold",
        800000.0,
        "ZMW",
        "2026-01-01",
        None,
        "needs_verification",
        "Sources conflict: 4% vs 5%; threshold K800,000; consultancy/professional-services businesses may be excluded from TOT - confirm with ZRA.",
    ),
    ("TOT", "filing_due_day", 14.0, "day_of_month", "2026-01-01", None, "active", "ZRA monthly Turnover Tax return due 14th of following month"),

    # --- Withholding Tax (WHT — category-specific rates) ---
    ("WHT", "resident_management_consultancy_rate", 0.15, "decimal", "2025-01-01", None, "active", "Resident management/consultancy fees WHT 15%"),
    (
        "WHT",
        "rent_rate",
        0.10,
        "decimal",
        "2025-01-01",
        None,
        "needs_verification",
        "rent WHT may apply only where a ZRA-appointed WHT-on-rent agent is involved",
    ),
    ("WHT", "resident_contractors_rate", 0.00, "decimal", "2025-01-01", None, "active", "Resident contractors WHT 0%"),
    ("WHT", "non_resident_contractors_rate", 0.20, "decimal", "2025-01-01", None, "active", "Non-resident contractors WHT 20%"),
    ("WHT", "non_resident_management_consultancy_rate", 0.20, "decimal", "2025-01-01", None, "active", "Non-resident management/consultancy fees WHT 20%"),
    ("WHT", "filing_due_day", 14.0, "day_of_month", "2025-01-01", None, "active", "ZRA monthly WHT return due 14th of following month"),

    # --- 2027 BUDGET PROPOSALS (status = 'draft', INACTIVE until explicitly activated) ---
    ("PAYE", "band_4_upper", 37000.0, "ZMW", "2027-01-01", None, "draft", "proposal, not yet law"),
    ("PAYE", "band_5_rate", 0.395, "decimal", "2027-01-01", None, "draft", "proposal, not yet law"),
    ("VAT", "standard_rate", 0.165, "decimal", "2027-01-01", None, "draft", "proposal, not yet law"),
]


_INITIALIZED_FIRM_DBS: set[str] = set()


def get_firm_conn(firm_db_path: Path | str | None = None) -> sqlite3.Connection:
    path = Path(firm_db_path) if firm_db_path else FIRM_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000;")
    try:
        conn.execute("PRAGMA journal_mode = WAL;")
    except Exception:
        pass
    conn.execute("PRAGMA foreign_keys = ON;")
    key = str(path.resolve())
    if key not in _INITIALIZED_FIRM_DBS:
        _ensure_firm_schema(conn)
        _INITIALIZED_FIRM_DBS.add(key)
    return conn


def _ensure_firm_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS statutory_rates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tax_code TEXT NOT NULL,
            parameter TEXT NOT NULL,
            value REAL NOT NULL,
            unit TEXT NOT NULL DEFAULT 'decimal',
            effective_from TEXT NOT NULL,
            effective_to TEXT,
            status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'draft', 'needs_verification')),
            source_note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
            updated_by TEXT NOT NULL DEFAULT 'system'
        );
        CREATE INDEX IF NOT EXISTS idx_firm_stat_rates_lookup
            ON statutory_rates(tax_code, parameter, status, effective_from, effective_to);
        """
    )
    conn.commit()
    _seed_default_rates(conn)


def _seed_default_rates(conn: sqlite3.Connection) -> None:
    """Idempotent seed: inserts missing canonical rows without overwriting existing user-edited rows."""
    for tax_code, param, val, unit, eff_from, eff_to, status, note in DEFAULT_STATUTORY_RATES:
        exists = conn.execute(
            """
            SELECT id FROM statutory_rates
            WHERE tax_code = ? AND parameter = ? AND effective_from = ?
              AND ((effective_to IS NULL AND ? IS NULL) OR effective_to = ?)
            LIMIT 1
            """,
            (tax_code, param, eff_from, eff_to, eff_to),
        ).fetchone()
        if not exists:
            conn.execute(
                """
                INSERT INTO statutory_rates
                    (tax_code, parameter, value, unit, effective_from, effective_to, status, source_note, updated_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'system')
                """,
                (tax_code, param, val, unit, eff_from, eff_to, status, note),
            )
    conn.commit()


def _validate_iso_date(as_of_date: str) -> str:
    s = str(as_of_date or "").strip()
    if len(s) < 10:
        raise ValueError(f"Invalid as_of_date '{as_of_date}'. Must be YYYY-MM-DD.")
    s = s[:10]
    datetime.date.fromisoformat(s)
    return s


def get_rate_row(
    tax_code: str,
    parameter: str,
    as_of_date: str,
    firm_db_path: Path | str | None = None,
) -> dict[str, Any] | None:
    """
    Looks up the effective statutory parameter row as of `as_of_date`.
    NEVER selects rows with status = 'draft'.
    """
    date_str = _validate_iso_date(as_of_date)
    code = str(tax_code).strip().upper()
    param = str(parameter).strip()
    conn = get_firm_conn(firm_db_path)
    try:
        row = conn.execute(
            """
            SELECT * FROM statutory_rates
            WHERE tax_code = ?
              AND parameter = ?
              AND status IN ('active', 'needs_verification')
              AND effective_from <= ?
              AND (effective_to IS NULL OR effective_to = '' OR effective_to >= ?)
            ORDER BY effective_from DESC, id DESC
            LIMIT 1
            """,
            (code, param, date_str, date_str),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_rate(
    tax_code: str,
    parameter: str,
    as_of_date: str,
    firm_db_path: Path | str | None = None,
    default: float | None = None,
) -> float:
    """
    Canonical statutory parameter lookup.
    Raises KeyError if no non-draft effective row exists for `as_of_date` and no default is given.
    """
    row = get_rate_row(tax_code, parameter, as_of_date, firm_db_path=firm_db_path)
    if row is not None:
        return float(row["value"])
    if default is not None:
        return float(default)
    raise KeyError(f"No active statutory rate found for {tax_code}.{parameter} as of {as_of_date}")


def get_paye_bands(as_of_date: str, firm_db_path: Path | str | None = None) -> list[dict[str, Any]]:
    """
    Builds ordered progressive monthly PAYE bands from firm `statutory_rates` as of `as_of_date`.
    Automatically includes Band 5 (e.g., 2027 39.5% above K37,000) ONLY if activated (not draft).
    """
    date_str = _validate_iso_date(as_of_date)
    b1_upper = get_rate("PAYE", "band_1_upper", date_str, firm_db_path=firm_db_path)
    b1_rate = get_rate("PAYE", "band_1_rate", date_str, firm_db_path=firm_db_path)
    b2_upper = get_rate("PAYE", "band_2_upper", date_str, firm_db_path=firm_db_path)
    b2_rate = get_rate("PAYE", "band_2_rate", date_str, firm_db_path=firm_db_path)
    b3_upper = get_rate("PAYE", "band_3_upper", date_str, firm_db_path=firm_db_path)
    b3_rate = get_rate("PAYE", "band_3_rate", date_str, firm_db_path=firm_db_path)
    b4_rate = get_rate("PAYE", "band_4_rate", date_str, firm_db_path=firm_db_path)

    b4_upper_row = get_rate_row("PAYE", "band_4_upper", date_str, firm_db_path=firm_db_path)
    b5_rate_row = get_rate_row("PAYE", "band_5_rate", date_str, firm_db_path=firm_db_path)

    bands: list[dict[str, Any]] = [
        {"band_order": 1, "lower_bound": 0.0, "upper_bound": b1_upper, "rate": b1_rate},
        {"band_order": 2, "lower_bound": b1_upper, "upper_bound": b2_upper, "rate": b2_rate},
        {"band_order": 3, "lower_bound": b2_upper, "upper_bound": b3_upper, "rate": b3_rate},
    ]
    if b4_upper_row is not None and b5_rate_row is not None:
        b4_upper = float(b4_upper_row["value"])
        bands.append({"band_order": 4, "lower_bound": b3_upper, "upper_bound": b4_upper, "rate": b4_rate})
        bands.append({"band_order": 5, "lower_bound": b4_upper, "upper_bound": None, "rate": float(b5_rate_row["value"])})
    else:
        bands.append({"band_order": 4, "lower_bound": b3_upper, "upper_bound": None, "rate": b4_rate})
    return bands


def list_statutory_rates(firm_db_path: Path | str | None = None) -> dict[str, Any]:
    """
    Returns all statutory_rates rows, grouped by tax_code, plus all in-use `needs_verification` items.
    """
    conn = get_firm_conn(firm_db_path)
    try:
        rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT * FROM statutory_rates
                ORDER BY
                    CASE tax_code
                        WHEN 'PAYE' THEN 1
                        WHEN 'NAPSA' THEN 2
                        WHEN 'NHIMA' THEN 3
                        WHEN 'SDL' THEN 4
                        WHEN 'VAT' THEN 5
                        WHEN 'TOT' THEN 6
                        WHEN 'WHT' THEN 7
                        ELSE 8
                    END,
                    parameter ASC,
                    effective_from DESC,
                    id DESC
                """
            ).fetchall()
        ]
        grouped: dict[str, list[dict[str, Any]]] = {}
        needs_verification: list[dict[str, Any]] = []
        draft_rows: list[dict[str, Any]] = []
        for r in rows:
            grouped.setdefault(r["tax_code"], []).append(r)
            if r["status"] == "needs_verification":
                needs_verification.append(r)
            elif r["status"] == "draft":
                draft_rows.append(r)
        return {
            "rates": rows,
            "grouped": grouped,
            "needs_verification": needs_verification,
            "drafts": draft_rows,
            "wht_categories": [
                {"code": c[0], "label": c[1], "parameter": c[2]} for c in WHT_CATEGORIES
            ],
        }
    finally:
        conn.close()


def add_statutory_rate_version(
    tax_code: str,
    parameter: str,
    value: float,
    unit: str,
    effective_from: str,
    effective_to: str | None = None,
    status: str = "active",
    source_note: str = "",
    updated_by: str = "Accountant",
    close_previous: bool = False,
    firm_db_path: Path | str | None = None,
) -> dict[str, Any]:
    """
    Adds a NEW versioned row to `statutory_rates`. Never overwrites an existing historical row.
    If `close_previous=True` and status != 'draft', sets `effective_to` on the immediately preceding
    open-ended row to the day before `effective_from`.
    """
    code = str(tax_code or "").strip().upper()
    param = str(parameter or "").strip()
    if not code or not param:
        raise ValueError("tax_code and parameter are required.")
    if status not in VALID_STATUSES:
        raise ValueError(f"Invalid status '{status}'. Must be one of {VALID_STATUSES}.")
    eff_from = _validate_iso_date(effective_from)
    eff_to = _validate_iso_date(effective_to) if effective_to else None
    if eff_to and eff_to < eff_from:
        raise ValueError("effective_to cannot be earlier than effective_from.")

    conn = get_firm_conn(firm_db_path)
    try:
        if close_previous and status != "draft":
            prev_end = (datetime.date.fromisoformat(eff_from) - datetime.timedelta(days=1)).isoformat()
            conn.execute(
                """
                UPDATE statutory_rates
                SET effective_to = ?
                WHERE tax_code = ? AND parameter = ?
                  AND status IN ('active', 'needs_verification')
                  AND effective_from < ?
                  AND (effective_to IS NULL OR effective_to = '')
                """,
                (prev_end, code, param, eff_from),
            )
        cur = conn.execute(
            """
            INSERT INTO statutory_rates
                (tax_code, parameter, value, unit, effective_from, effective_to, status, source_note, updated_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                code,
                param,
                float(value),
                str(unit or "decimal").strip(),
                eff_from,
                eff_to,
                status,
                str(source_note or "").strip(),
                str(updated_by or "Accountant").strip(),
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM statutory_rates WHERE id = ?", (int(cur.lastrowid),)).fetchone()
        return dict(row)
    finally:
        conn.close()


def update_statutory_rate_metadata(
    rate_id: int,
    status: str | None = None,
    source_note: str | None = None,
    updated_by: str = "Accountant",
    firm_db_path: Path | str | None = None,
) -> dict[str, Any]:
    """
    Updates ONLY `status` and/or `source_note` on an existing row.
    Historical numerical values and effective dates are NEVER overwritten.
    """
    conn = get_firm_conn(firm_db_path)
    try:
        row = conn.execute("SELECT * FROM statutory_rates WHERE id = ?", (int(rate_id),)).fetchone()
        if not row:
            raise ValueError(f"Statutory rate #{rate_id} not found.")
        new_status = status if status is not None else row["status"]
        if new_status not in VALID_STATUSES:
            raise ValueError(f"Invalid status '{new_status}'. Must be one of {VALID_STATUSES}.")
        new_note = source_note.strip() if source_note is not None else row["source_note"]
        conn.execute(
            """
            UPDATE statutory_rates
            SET status = ?, source_note = ?, updated_by = ?
            WHERE id = ?
            """,
            (new_status, new_note, str(updated_by or "Accountant").strip(), int(rate_id)),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM statutory_rates WHERE id = ?", (int(rate_id),)).fetchone()
        return dict(updated)
    finally:
        conn.close()
