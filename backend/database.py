"""
SQLite Database & Accounting Engine for Harness Accounting.
Supports multiple client company files (each stored as an isolated SQLite database in `data/clients/<slug>.db`,
tracked in `data/registry.json`).
Enforces strict double-entry bookkeeping (Debits == Credits) across:
- Bank Feed Categorization (single & split transactions)
- Manual Journal Entries
- Invoices (Accounts Receivable) & Invoice Payments
- Bills (Accounts Payable) & Bill Payments
- Financial Reports: Income Statement (P&L), Balance Sheet, Trial Balance, and Transaction Schedules / General Ledger.
"""

import os
import re
import csv
import io
import json
import sqlite3
import datetime
from pathlib import Path
from typing import Any

from backend import statutory

get_rate = statutory.get_rate


BASE_DIR = Path(__file__).resolve().parent.parent
LEGACY_DATA_DIR = BASE_DIR / "data"
DATA_DIR = statutory.DATA_DIR
CLIENTS_DIR = DATA_DIR / "clients"
REGISTRY_PATH = DATA_DIR / "registry.json"
FIRM_REGISTRY_PATH = DATA_DIR / "firm_registry.json"
BACKUP_DIR = BASE_DIR / "Backups"
MY_FIRM_ID = "my-firm-books"

_FIRM_SUMMARY_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}


DEFAULT_CHART_OF_ACCOUNTS = [
    # Assets (1000 - 1999) - Normal Debit
    ("1000", "Operating Checking Account", "Asset", "Bank", "Primary business checking account", 1),
    ("1010", "Business Savings Account", "Asset", "Bank", "High-yield savings / reserve account", 1),
    ("1050", "Petty Cash", "Asset", "Bank", "Cash on hand", 1),
    ("1100", "Accounts Receivable", "Asset", "Accounts Receivable", "Unpaid customer invoices", 1),
    ("1200", "Inventory", "Asset", "Current Asset", "Goods held for resale", 0),
    ("1300", "Prepaid Expenses", "Asset", "Current Asset", "Prepaid insurance, subscriptions, rent", 0),
    ("1500", "Computer & Office Equipment", "Asset", "Fixed Asset", "Laptops, monitors, furniture, equipment", 0),
    ("1590", "Accumulated Depreciation", "Asset", "Fixed Asset", "Accumulated depreciation on fixed assets", 0),

    # Liabilities (2000 - 2999) - Normal Credit
    ("2000", "Accounts Payable", "Liability", "Accounts Payable", "Unpaid vendor bills", 1),
    ("2050", "Business Credit Card", "Liability", "Credit Card", "Corporate credit card payable", 1),
    ("2100", "Accrued Expenses", "Liability", "Current Liability", "Accrued liabilities & wages", 0),
    ("2200", "Sales Tax / VAT Payable", "Liability", "Current Liability", "Collected sales tax or VAT payable", 0),
    ("2300", "Payroll Liabilities", "Liability", "Current Liability", "Payroll taxes and withholdings", 0),
    ("2500", "Unearned / Deferred Revenue", "Liability", "Current Liability", "Customer deposits & retainers", 0),
    ("2700", "Bank Loan / Note Payable", "Liability", "Long-Term Liability", "Term loans and lines of credit", 0),

    # Equity (3000 - 3999) - Normal Credit
    ("3000", "Owner's Equity / Capital", "Equity", "Equity", "Owner capital contributions & investment", 1),
    ("3100", "Owner's Draw / Distributions", "Equity", "Equity", "Owner personal withdrawals / distributions", 1),
    ("3200", "Retained Earnings", "Equity", "Retained Earnings", "Accumulated historical net income", 1),
    ("3900", "Opening Balance Equity", "Equity", "Equity", "Offset account for beginning balances", 1),

    # Revenue / Income (4000 - 4999) - Normal Credit
    ("4000", "Sales / Service Revenue", "Revenue", "Operating Revenue", "Primary revenue from services or products", 1),
    ("4100", "Consulting & Retainer Income", "Revenue", "Operating Revenue", "Advisory and monthly retainer fees", 0),
    ("4200", "Product Sales", "Revenue", "Operating Revenue", "Merchandise and product sales", 0),
    ("4800", "Interest & Other Income", "Revenue", "Other Income", "Bank interest, refunds, miscellaneous income", 0),
    ("4900", "Discounts & Refunds Given", "Revenue", "Contra Revenue", "Customer discounts and allowances", 0),

    # Cost of Goods Sold (5000 - 5999) - Normal Debit
    ("5000", "Cost of Goods Sold (COGS)", "Expense", "Cost of Goods Sold", "Direct materials and inventory cost", 0),
    ("5100", "Subcontractors & Direct Labor", "Expense", "Cost of Goods Sold", "Direct contractor costs for client delivery", 0),
    ("5200", "Merchant & Payment Processing Fees", "Expense", "Cost of Goods Sold", "Stripe, PayPal, Square processing fees", 0),

    # Operating Expenses (6000 - 6999) - Normal Debit
    ("6000", "Advertising & Marketing", "Expense", "Operating Expense", "Google Ads, Meta Ads, promotions, branding", 0),
    ("6050", "Bank Charges & Service Fees", "Expense", "Operating Expense", "Monthly wire and account maintenance fees", 0),
    ("6100", "Software & Subscriptions", "Expense", "Operating Expense", "SaaS tools, cloud hosting, licenses", 0),
    ("6150", "Contractors & Freelancers", "Expense", "Operating Expense", "Outside administrative or specialist contractors", 0),
    ("6200", "Insurance Expense", "Expense", "Operating Expense", "General liability, E&O, cyber insurance", 0),
    ("6250", "Legal & Professional Fees", "Expense", "Operating Expense", "Accounting, bookkeeping, legal, tax prep", 0),
    ("6300", "Meals & Entertainment", "Expense", "Operating Expense", "Client and business meals", 0),
    ("6350", "Office Supplies & Postage", "Expense", "Operating Expense", "Stationery, printing, shipping, office consumables", 0),
    ("6400", "Payroll & Salaries Expense", "Expense", "Operating Expense", "Employee gross wages and salaries", 0),
    ("6450", "Payroll Taxes & Benefits", "Expense", "Operating Expense", "Employer payroll tax and employee health benefits", 0),
    ("6500", "Rent & Coworking Lease", "Expense", "Operating Expense", "Office rent, lease, and workspace fees", 0),
    ("6550", "Repairs & Maintenance", "Expense", "Operating Expense", "Equipment and facility maintenance", 0),
    ("6600", "Telephone & Internet", "Expense", "Operating Expense", "Mobile phones, fiber internet, telecom", 0),
    ("6650", "Travel & Lodging", "Expense", "Operating Expense", "Flights, hotels, rideshare, mileage, parking", 0),
    ("6700", "Utilities", "Expense", "Operating Expense", "Electricity, water, gas, trash", 0),
    ("6800", "Depreciation Expense", "Expense", "Operating Expense", "Periodic depreciation of fixed assets", 0),
    ("6900", "Taxes & Licenses", "Expense", "Operating Expense", "State franchise taxes, business permits", 0),
    ("6990", "Uncategorized / Suspense Expense", "Expense", "Operating Expense", "Temporary holding account for review", 0),
]

DEFAULT_RULES = [
    ("Cloud & SaaS Subscriptions", "contains", "AWS,AMAZON WEB SERVICES,GOOGLE WORKSPACE,GITHUB,SLACK,NOTION,ADOBE,ZOOM,MICROSOFT,DROPBOX,OPENAI,FIGMA", "any", "6100", "Software Vendor", 10),
    ("Advertising & Social Media Ads", "contains", "GOOGLE ADS,FACEBK,META ADS,LINKEDIN ADS,MAILCHIMP", "outflow", "6000", "Advertising Platform", 15),
    ("Rideshare & Travel", "contains", "UBER,LYFT,DELTA,UNITED AIR,AIRBNB,MARRIOTT,HILTON,EXPEDIA", "outflow", "6650", "Travel Provider", 20),
    ("Meals & Coffee", "contains", "STARBUCKS,DOORDASH,UBER EATS,GRUBHUB,CHIPOTLE,PANERA,CAFE,RESTAURANT", "outflow", "6300", "Restaurant / Dining", 25),
    ("Office Supplies & Amazon", "contains", "STAPLES,OFFICE DEPOT,USPS,FEDEX,UPS,AMAZON MKTPL", "outflow", "6350", "Office Supplier", 30),
    ("Telecom & Internet", "contains", "VERIZON,AT&T,T-MOBILE,COMCAST,XFINITY,SPECTRUM", "outflow", "6600", "Telecom Provider", 35),
    ("Rent & Workspace", "contains", "WEWORK,REGUS,PROPERTY MGMT,OFFICE RENT,LEASE", "outflow", "6500", "Landlord / Property Mgmt", 40),
    ("Utilities", "contains", "CON EDISON,PG&E,ELECTRIC,WATER DEPT,GAS CO", "outflow", "6700", "Utility Provider", 45),
    ("Payroll Runs", "contains", "GUSTO,ADP,PAYCHEX,RIPPLING,PAYROLL", "outflow", "6400", "Payroll Provider", 50),
    ("Merchant Payouts / Stripe Deposits", "contains", "STRIPE TRANSFER,SQUARE INC,PAYPAL TRANSFER,CLIENT PAYMENT,INVOICE PAYMENT,ACH CREDIT", "inflow", "4000", "Customer Deposit", 55),
    ("Bank Service Fees", "contains", "MONTHLY MAINTENANCE FEE,WIRE FEE,OVERDRAFT FEE,SERVICE CHARGE", "outflow", "6050", "Bank", 60),
    ("Interest Income", "contains", "INTEREST PAYMENT,INTEREST EARNED,APY", "inflow", "4800", "Bank", 65),
    ("Owner Draw", "contains", "OWNER DRAW,PARTNER DISTRIBUTION,PERSONAL TRANSFER", "outflow", "3100", "Owner", 70),
]


def _normalize_client_entry(c: dict[str, Any]) -> dict[str, Any]:
    cid = c.get("id") or slugify(c.get("name") or "client")
    return {
        "id": cid,
        "name": c.get("name") or cid,
        "currency": (c.get("currency") or "ZMW").strip().upper(),
        "fiscal_year_end": (c.get("fiscal_year_end") or "12-31").strip(),
        "status": c.get("status") or "Active",
        "db_file": f"data/clients/{cid}.db",
        "start_date": c.get("start_date") or c.get("created_at") or datetime.date.today().isoformat(),
        "contact_name": c.get("contact_name") or "",
        "contact_email": c.get("contact_email") or "",
        "notes": c.get("notes") or "",
        "tax_id": c.get("tax_id") or "",
        "industry": c.get("industry") or "Professional Services",
        "entity_type": c.get("entity_type") or "Limited Company",
        "annual_turnover": float(c.get("annual_turnover") or 0.0),
        "is_appointed_rent_wht_agent": int(c.get("is_appointed_rent_wht_agent") or 0),
        "closing_date": c.get("closing_date") or "",
        "closing_checklist": c.get("closing_checklist") or {},
        "management_notes": c.get("management_notes") or "",
        "created_at": c.get("created_at") or datetime.date.today().isoformat(),
        "is_firm": False,
    }


def _default_my_firm_entry(firm_name: str = "Harness Accounting Practice", home_currency: str = "ZMW", fye: str = "12-31") -> dict[str, Any]:
    return {
        "id": MY_FIRM_ID,
        "name": firm_name,
        "currency": home_currency,
        "fiscal_year_end": fye,
        "status": "Active",
        "db_file": f"data/clients/{MY_FIRM_ID}.db",
        "is_firm": True,
        "industry": "Accounting & Bookkeeping Practice",
        "entity_type": "Limited Company",
        "annual_turnover": 0.0,
        "is_appointed_rent_wht_agent": 0,
        "tax_id": "",
        "closing_date": "",
        "closing_checklist": {},
        "management_notes": "",
        "created_at": datetime.date.today().isoformat(),
    }


def invalidate_firm_cache() -> None:
    _FIRM_SUMMARY_CACHE["ts"] = 0.0
    _FIRM_SUMMARY_CACHE["data"] = None


def ensure_dirs() -> None:
    CLIENTS_DIR.mkdir(parents=True, exist_ok=True)
    if not REGISTRY_PATH.exists():
        default_client = _normalize_client_entry({
            "id": "acme-consulting",
            "name": "Acme Consulting Ltd (Sample Client)",
            "currency": "ZMW",
            "fiscal_year_end": "12-31",
            "status": "Active",
            "tax_id": "1002948102",
            "industry": "Professional Services",
            "created_at": datetime.date.today().isoformat(),
        })
        registry = {
            "active_client_id": "acme-consulting",
            "clients": [default_client],
        }
        REGISTRY_PATH.write_text(json.dumps(registry, indent=2), encoding="utf-8")
        init_client_db("acme-consulting", seed_demo_data=True)

    # Ensure My Firm's isolated SQLite database exists once
    my_firm_db = CLIENTS_DIR / f"{MY_FIRM_ID}.db"
    if not my_firm_db.exists():
        init_client_db(MY_FIRM_ID, seed_demo_data=False, seed_default_coa=True)

    # Ensure firm_registry.json exists and stays synchronized with client list
    if not FIRM_REGISTRY_PATH.exists():
        reg_raw = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        clients_list = [
            _normalize_client_entry(c)
            for c in reg_raw.get("clients", [])
            if c.get("id") != MY_FIRM_ID and not c.get("is_firm")
        ]
        firm_reg = {
            "firm_name": "Harness Accounting Practice",
            "accountant_name": "",
            "home_currency": "ZMW",
            "fiscal_year_end": "12-31",
            "my_firm": _default_my_firm_entry("Harness Accounting Practice", "ZMW", "12-31"),
            "clients": clients_list,
        }
        FIRM_REGISTRY_PATH.write_text(json.dumps(firm_reg, indent=2), encoding="utf-8")


def load_firm_registry() -> dict[str, Any]:
    ensure_dirs()
    firm_reg = json.loads(FIRM_REGISTRY_PATH.read_text(encoding="utf-8"))
    reg_raw = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))

    # Merge any clients created in registry.json into firm_registry.json (excluding MY_FIRM_ID)
    by_id: dict[str, dict[str, Any]] = {}
    for c in firm_reg.get("clients", []):
        if c.get("id") and c.get("id") != MY_FIRM_ID and not c.get("is_firm"):
            by_id[c["id"]] = _normalize_client_entry(c)
    for c in reg_raw.get("clients", []):
        cid = c.get("id")
        if cid and cid != MY_FIRM_ID and not c.get("is_firm"):
            if cid in by_id:
                merged = {**by_id[cid], **c}
                by_id[cid] = _normalize_client_entry(merged)
            else:
                by_id[cid] = _normalize_client_entry(c)

    firm_name = firm_reg.get("firm_name") or "Harness Accounting Practice"
    home_curr = (firm_reg.get("home_currency") or "ZMW").strip().upper()
    fye = (firm_reg.get("fiscal_year_end") or "12-31").strip()
    my_firm = firm_reg.get("my_firm") or _default_my_firm_entry(firm_name, home_curr, fye)
    my_firm["id"] = MY_FIRM_ID
    my_firm["name"] = firm_name
    my_firm["currency"] = home_curr
    my_firm["fiscal_year_end"] = fye
    my_firm["is_firm"] = True
    my_firm["db_file"] = f"data/clients/{MY_FIRM_ID}.db"

    firm_reg["firm_name"] = firm_name
    firm_reg["home_currency"] = home_curr
    firm_reg["fiscal_year_end"] = fye
    firm_reg["my_firm"] = my_firm
    firm_reg["clients"] = list(by_id.values())
    return firm_reg


def save_firm_registry(firm_reg: dict[str, Any]) -> None:
    clean_clients = [
        _normalize_client_entry(c)
        for c in firm_reg.get("clients", [])
        if c.get("id") != MY_FIRM_ID and not c.get("is_firm")
    ]
    firm_reg["clients"] = clean_clients
    FIRM_REGISTRY_PATH.write_text(json.dumps(firm_reg, indent=2), encoding="utf-8")
    # Keep registry.json in sync
    if REGISTRY_PATH.exists():
        reg = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    else:
        reg = {"active_client_id": clean_clients[0]["id"] if clean_clients else MY_FIRM_ID}
    reg["clients"] = clean_clients
    reg["firm_name"] = firm_reg.get("firm_name", "Harness Accounting Practice")
    reg["accountant_name"] = firm_reg.get("accountant_name", "")
    reg["home_currency"] = firm_reg.get("home_currency", "ZMW")
    reg["my_firm"] = firm_reg.get("my_firm")
    REGISTRY_PATH.write_text(json.dumps(reg, indent=2), encoding="utf-8")
    invalidate_firm_cache()


def load_registry() -> dict[str, Any]:
    ensure_dirs()
    data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    firm_reg = load_firm_registry()
    data["clients"] = firm_reg["clients"]
    data["firm_name"] = firm_reg["firm_name"]
    data["accountant_name"] = firm_reg.get("accountant_name", "")
    data["home_currency"] = firm_reg["home_currency"]
    data["fiscal_year_end"] = firm_reg["fiscal_year_end"]
    data["my_firm"] = firm_reg["my_firm"]
    return data


def save_registry(data: dict[str, Any]) -> None:
    clean_clients = [
        _normalize_client_entry(c)
        for c in data.get("clients", [])
        if c.get("id") != MY_FIRM_ID and not c.get("is_firm")
    ]
    data["clients"] = clean_clients
    REGISTRY_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")
    if FIRM_REGISTRY_PATH.exists():
        firm_reg = json.loads(FIRM_REGISTRY_PATH.read_text(encoding="utf-8"))
        firm_reg["clients"] = clean_clients
        FIRM_REGISTRY_PATH.write_text(json.dumps(firm_reg, indent=2), encoding="utf-8")
    invalidate_firm_cache()


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "client"


def get_client_db_path(client_id: str) -> Path:
    CLIENTS_DIR.mkdir(parents=True, exist_ok=True)
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", client_id)
    return CLIENTS_DIR / f"{safe_id}.db"


def get_conn(client_id: str | None = None, allow_create: bool = False) -> sqlite3.Connection:
    reg = load_registry()
    cid = client_id or reg.get("active_client_id") or (reg["clients"][0]["id"] if reg["clients"] else MY_FIRM_ID)
    db_path = get_client_db_path(cid)
    needs_init = not db_path.exists()
    if needs_init and not allow_create:
        registered_ids = {MY_FIRM_ID} | {str(c.get("id") or "") for c in reg.get("clients", [])}
        if cid in registered_ids:
            raise FileNotFoundError(
                f"Database file for registered workspace '{cid}' is missing at {db_path}. "
                f"Refusing to silently create an empty database. Restore it from your latest verified backup in {BACKUP_DIR}."
            )
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000;")
    try:
        conn.execute("PRAGMA journal_mode = WAL;")
    except Exception:
        pass
    conn.execute("PRAGMA foreign_keys = ON;")
    if needs_init:
        _create_schema(conn)
        _seed_chart_and_rules(conn)
    else:
        _ensure_extra_tables(conn)
    return conn


def init_client_db(client_id: str, seed_demo_data: bool = False, seed_default_coa: bool = True) -> None:
    db_path = get_client_db_path(client_id)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    _create_schema(conn)
    if seed_default_coa:
        _seed_chart_and_rules(conn)
    else:
        # Always seed core system accounts required for AR/AP/Retained Earnings/Bank even if minimal COA selected
        minimal = [a for a in DEFAULT_CHART_OF_ACCOUNTS if a[5] == 1]
        for code, name, acc_type, subtype, desc, is_sys in minimal:
            conn.execute(
                """
                INSERT OR IGNORE INTO accounts (code, name, type, subtype, description, is_system, is_active)
                VALUES (?, ?, ?, ?, ?, ?, 1)
                """,
                (code, name, acc_type, subtype, desc, is_sys),
            )
        conn.commit()
    if seed_demo_data and seed_default_coa:
        _seed_sample_transactions(conn)
    _ensure_extra_tables(conn)
    conn.close()


def _create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            type TEXT NOT NULL CHECK (type IN ('Asset', 'Liability', 'Equity', 'Revenue', 'Expense')),
            subtype TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            is_system INTEGER NOT NULL DEFAULT 0,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS journal_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entry_date TEXT NOT NULL,
            reference TEXT NOT NULL DEFAULT '',
            memo TEXT NOT NULL DEFAULT '',
            payee TEXT NOT NULL DEFAULT '',
            source_type TEXT NOT NULL DEFAULT 'manual', -- 'manual', 'bank_feed', 'invoice', 'invoice_payment', 'bill', 'bill_payment', 'opening', 'reversal', 'reclassify'
            source_id INTEGER,
            status TEXT NOT NULL DEFAULT 'POSTED',
            is_reconciled INTEGER NOT NULL DEFAULT 0,
            is_reversed INTEGER NOT NULL DEFAULT 0,
            reversed_by_je_id INTEGER REFERENCES journal_entries(id),
            reverses_je_id INTEGER REFERENCES journal_entries(id),
            reversal_entry_id INTEGER REFERENCES journal_entries(id),
            corrects_je_id INTEGER REFERENCES journal_entries(id),
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS journal_lines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            journal_entry_id INTEGER NOT NULL REFERENCES journal_entries(id) ON DELETE CASCADE,
            account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE RESTRICT,
            description TEXT NOT NULL DEFAULT '',
            contact_name TEXT NOT NULL DEFAULT '',
            debit REAL NOT NULL DEFAULT 0.0,
            credit REAL NOT NULL DEFAULT 0.0,
            reconciled INTEGER NOT NULL DEFAULT 0
        );

        CREATE INDEX IF NOT EXISTS idx_journal_entries_date ON journal_entries(entry_date);
        CREATE INDEX IF NOT EXISTS idx_journal_lines_entry ON journal_lines(journal_entry_id);
        CREATE INDEX IF NOT EXISTS idx_journal_lines_account ON journal_lines(account_id);

        CREATE TABLE IF NOT EXISTS bank_imports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bank_account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            filename TEXT NOT NULL,
            row_count INTEGER NOT NULL DEFAULT 0,
            imported_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS bank_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bank_account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            import_id INTEGER REFERENCES bank_imports(id) ON DELETE SET NULL,
            tx_date TEXT NOT NULL,
            description TEXT NOT NULL,
            payee TEXT NOT NULL DEFAULT '',
            reference TEXT NOT NULL DEFAULT '',
            amount REAL NOT NULL, -- Positive = Deposit/Money In, Negative = Withdrawal/Money Out
            status TEXT NOT NULL DEFAULT 'unmatched' CHECK (status IN ('unmatched', 'categorized', 'excluded')),
            suggested_account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
            matched_rule_id INTEGER,
            journal_entry_id INTEGER REFERENCES journal_entries(id) ON DELETE SET NULL,
            splits_json TEXT NOT NULL DEFAULT '[]',
            memo TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE INDEX IF NOT EXISTS idx_bank_tx_account_status ON bank_transactions(bank_account_id, status);
        CREATE INDEX IF NOT EXISTS idx_bank_tx_date ON bank_transactions(tx_date);

        CREATE TABLE IF NOT EXISTS categorization_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            match_type TEXT NOT NULL DEFAULT 'contains', -- 'contains', 'starts_with', 'exact', 'regex'
            pattern TEXT NOT NULL, -- comma-separated keywords or regex
            direction TEXT NOT NULL DEFAULT 'any', -- 'any', 'inflow', 'outflow'
            target_account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            default_payee TEXT NOT NULL DEFAULT '',
            priority INTEGER NOT NULL DEFAULT 50,
            is_active INTEGER NOT NULL DEFAULT 1
        );

        CREATE TABLE IF NOT EXISTS invoices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            invoice_number TEXT NOT NULL UNIQUE,
            customer_name TEXT NOT NULL,
            customer_email TEXT NOT NULL DEFAULT '',
            issue_date TEXT NOT NULL,
            due_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'sent' CHECK (status IN ('draft', 'sent', 'paid', 'void')),
            subtotal REAL NOT NULL DEFAULT 0.0,
            tax_amount REAL NOT NULL DEFAULT 0.0,
            total REAL NOT NULL DEFAULT 0.0,
            amount_paid REAL NOT NULL DEFAULT 0.0,
            notes TEXT NOT NULL DEFAULT '',
            items_json TEXT NOT NULL DEFAULT '[]',
            journal_entry_id INTEGER REFERENCES journal_entries(id) ON DELETE SET NULL,
            payment_journal_entry_id INTEGER REFERENCES journal_entries(id) ON DELETE SET NULL,
            paid_date TEXT,
            deposit_account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS bills (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bill_number TEXT NOT NULL,
            vendor_name TEXT NOT NULL,
            issue_date TEXT NOT NULL,
            due_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'paid', 'void')),
            total REAL NOT NULL DEFAULT 0.0,
            amount_paid REAL NOT NULL DEFAULT 0.0,
            notes TEXT NOT NULL DEFAULT '',
            items_json TEXT NOT NULL DEFAULT '[]',
            journal_entry_id INTEGER REFERENCES journal_entries(id) ON DELETE SET NULL,
            payment_journal_entry_id INTEGER REFERENCES journal_entries(id) ON DELETE SET NULL,
            paid_date TEXT,
            payment_account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS bank_reconciliations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bank_account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            statement_date TEXT NOT NULL,
            beginning_balance REAL NOT NULL DEFAULT 0.0,
            ending_balance REAL NOT NULL DEFAULT 0.0,
            cleared_deposits REAL NOT NULL DEFAULT 0.0,
            cleared_payments REAL NOT NULL DEFAULT 0.0,
            cleared_count INTEGER NOT NULL DEFAULT 0,
            line_ids_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS staff_advances (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_name TEXT NOT NULL,
            advance_date TEXT NOT NULL,
            amount REAL NOT NULL,
            amount_recovered REAL NOT NULL DEFAULT 0.0,
            monthly_deduction REAL NOT NULL DEFAULT 0.0,
            bank_account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
            journal_entry_id INTEGER REFERENCES journal_entries(id) ON DELETE SET NULL,
            notes TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'repaid')),
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS fixed_assets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_code TEXT NOT NULL,
            asset_name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'Equipment',
            purchase_date TEXT NOT NULL,
            cost REAL NOT NULL,
            salvage_value REAL NOT NULL DEFAULT 0.0,
            useful_life_years REAL NOT NULL DEFAULT 4.0,
            accumulated_depreciation REAL NOT NULL DEFAULT 0.0,
            last_depreciation_date TEXT,
            status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disposed')),
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS statutory_rates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tax_code TEXT NOT NULL,
            rate REAL NOT NULL,
            monthly_cap_zmw REAL,
            annual_threshold_min REAL,
            annual_threshold_max REAL,
            filing_due_day INTEGER NOT NULL DEFAULT 10,
            effective_from TEXT NOT NULL,
            effective_to TEXT,
            is_enacted INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_statutory_rates_code ON statutory_rates(tax_code, is_enacted, effective_from);

        CREATE TABLE IF NOT EXISTS paye_brackets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            band_order INTEGER NOT NULL,
            lower_bound REAL NOT NULL,
            upper_bound REAL,
            rate REAL NOT NULL,
            effective_from TEXT NOT NULL,
            effective_to TEXT,
            is_enacted INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_paye_brackets_order ON paye_brackets(is_enacted, effective_from, band_order);

        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL DEFAULT (datetime('now')),
            actor TEXT NOT NULL DEFAULT 'System / Accountant',
            action TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            before_state TEXT NOT NULL DEFAULT '{}',
            after_state TEXT NOT NULL DEFAULT '{}',
            reason TEXT NOT NULL DEFAULT '',
            ip_address TEXT NOT NULL DEFAULT '127.0.0.1'
        );
        CREATE INDEX IF NOT EXISTS idx_audit_logs_timestamp ON audit_logs(timestamp DESC);
        CREATE INDEX IF NOT EXISTS idx_audit_logs_entity ON audit_logs(entity_type, entity_id);

        CREATE TABLE IF NOT EXISTS client_tax_profile (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            industry TEXT NOT NULL DEFAULT 'Professional Services',
            entity_type TEXT NOT NULL DEFAULT 'Limited Company',
            annual_turnover REAL NOT NULL DEFAULT 0.0,
            is_appointed_rent_wht_agent INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )
    conn.commit()
    _ensure_statutory_rates_and_brackets(conn)
    _ensure_client_tax_profile(conn)
    _ensure_statutory_payroll_accounts(conn)


def create_verified_backup_zip(backup_dir: Path | str | None = None) -> dict[str, Any]:
    """
    Creates a safe, consistent, timestamped .zip backup of ALL client SQLite databases,
    `firm.db`, and JSON registries using SQLite's online `.backup()` API, plus a SHA-256
    `manifest.json` so backups are verifiable and never suffer mid-write Google Drive corruption.
    """
    import hashlib
    import tempfile
    import zipfile

    out_dir = Path(backup_dir) if backup_dir else (BASE_DIR / "Backups")
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = out_dir / f"harness_backup_{ts}.zip"
    manifest: dict[str, Any] = {
        "created_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "files": {},
    }

    with tempfile.TemporaryDirectory(prefix="harness_bkp_") as tmp:
        tmp_dir = Path(tmp)
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            # 1. Online-backup every client .db + firm.db
            db_targets: list[tuple[Path, str]] = []
            if statutory.FIRM_DB_PATH.exists():
                db_targets.append((statutory.FIRM_DB_PATH, "firm.db"))
            if CLIENTS_DIR.exists():
                for db_file in sorted(CLIENTS_DIR.glob("*.db")):
                    db_targets.append((db_file, f"clients/{db_file.name}"))

            for src_path, arc_name in db_targets:
                snap_file = tmp_dir / arc_name.replace("/", "_")
                src_conn = sqlite3.connect(str(src_path), timeout=30.0)
                dst_conn = sqlite3.connect(str(snap_file))
                try:
                    src_conn.backup(dst_conn)
                finally:
                    dst_conn.close()
                    src_conn.close()
                raw = snap_file.read_bytes()
                manifest["files"][arc_name] = {
                    "size_bytes": len(raw),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                }
                zf.writestr(arc_name, raw)

            # 2. Include JSON registries/settings
            for jname in ("registry.json", "firm_registry.json"):
                jpath = DATA_DIR / jname
                if jpath.exists():
                    raw = jpath.read_bytes()
                    manifest["files"][jname] = {
                        "size_bytes": len(raw),
                        "sha256": hashlib.sha256(raw).hexdigest(),
                    }
                    zf.writestr(jname, raw)

            zf.writestr("manifest.json", json.dumps(manifest, indent=2))

    return {
        "ok": True,
        "filename": zip_path.name,
        "path": str(zip_path),
        "file_count": len(manifest["files"]),
        "manifest": manifest,
    }


def migrate_legacy_gdrive_data_if_needed() -> dict[str, Any]:
    """
    Safe, idempotent one-time migration of live SQLite databases & JSON registries from
    `<workspace>/data` (e.g., Google Drive) into local non-synced `DATA_DIR`
    (`~/Library/Application Support/HarnessAccounting/data`).
    Uses SQLite's online `.backup()` API and leaves the legacy folder untouched as an archive.
    """
    marker = DATA_DIR / ".migrated_from_workspace"
    if DATA_DIR.resolve() == LEGACY_DATA_DIR.resolve():
        return {"migrated": False, "reason": "already_using_workspace_dir", "data_dir": str(DATA_DIR)}
    if marker.exists():
        return {"migrated": False, "reason": "already_migrated", "data_dir": str(DATA_DIR)}
    if not LEGACY_DATA_DIR.exists():
        return {"migrated": False, "reason": "no_legacy_data", "data_dir": str(DATA_DIR)}

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CLIENTS_DIR.mkdir(parents=True, exist_ok=True)
    copied_files: list[str] = []

    # 1. Online-backup firm.db
    legacy_firm_db = LEGACY_DATA_DIR / "firm.db"
    if legacy_firm_db.exists() and not statutory.FIRM_DB_PATH.exists():
        src = sqlite3.connect(str(legacy_firm_db), timeout=30.0)
        dst = sqlite3.connect(str(statutory.FIRM_DB_PATH))
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        copied_files.append("firm.db")

    # 2. Online-backup every client .db
    legacy_clients = LEGACY_DATA_DIR / "clients"
    if legacy_clients.exists():
        for src_db in sorted(legacy_clients.glob("*.db")):
            dst_db = CLIENTS_DIR / src_db.name
            if not dst_db.exists():
                src = sqlite3.connect(str(src_db), timeout=30.0)
                dst = sqlite3.connect(str(dst_db))
                try:
                    src.backup(dst)
                finally:
                    dst.close()
                    src.close()
                copied_files.append(f"clients/{src_db.name}")

    # 3. Copy JSON registries and settings
    for jname in ("registry.json", "firm_registry.json", "online_settings.json", "fx_cache.json"):
        src_j = LEGACY_DATA_DIR / jname
        dst_j = DATA_DIR / jname
        if src_j.exists() and not dst_j.exists():
            dst_j.write_bytes(src_j.read_bytes())
            copied_files.append(jname)

    marker.write_text(
        json.dumps(
            {
                "migrated_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "source": str(LEGACY_DATA_DIR),
                "destination": str(DATA_DIR),
                "copied_files": copied_files,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return {"migrated": True, "copied_count": len(copied_files), "copied_files": copied_files, "data_dir": str(DATA_DIR)}


def ensure_daily_backup(backup_dir: Path | str | None = None, max_keep: int = 30) -> dict[str, Any]:
    """
    Ensures at least one SHA-256 verified `.zip` backup exists for today in `Backups/`
    (Google Drive synced) and prunes oldest backups beyond `max_keep`.
    """
    out_dir = Path(backup_dir) if backup_dir else BACKUP_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    today_ymd = datetime.date.today().strftime("%Y%m%d")
    todays = sorted(out_dir.glob(f"harness_backup_{today_ymd}_*.zip"))
    created = False
    if todays:
        latest = todays[-1]
        res = {"ok": True, "created": False, "filename": latest.name, "path": str(latest)}
    else:
        bkp = create_verified_backup_zip(backup_dir=out_dir)
        created = True
        res = {**bkp, "created": True}

    # Prune oldest backups beyond max_keep
    all_bkps = sorted(out_dir.glob("harness_backup_*.zip"))
    pruned = 0
    if max_keep > 0 and len(all_bkps) > max_keep:
        for old_zip in all_bkps[: len(all_bkps) - max_keep]:
            try:
                old_zip.unlink()
                pruned += 1
            except Exception:
                pass
    res["pruned_count"] = pruned
    res["total_backups"] = len(list(out_dir.glob("harness_backup_*.zip")))
    res["created"] = created
    return res


def get_storage_and_backup_status() -> dict[str, Any]:
    """Returns live SQLite storage location, cloud-sync safety flag, and Google Drive backup status."""
    resolved_data = str(DATA_DIR.resolve())
    in_cloud_folder = any(tok in resolved_data for tok in ("GoogleDrive", "My Drive", "Dropbox", "OneDrive", "iCloud"))
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    bkps = sorted(BACKUP_DIR.glob("harness_backup_*.zip"))
    latest_info = None
    if bkps:
        lp = bkps[-1]
        st = lp.stat()
        latest_info = {
            "filename": lp.name,
            "path": str(lp),
            "size_bytes": st.st_size,
            "modified_utc": datetime.datetime.fromtimestamp(st.st_mtime, tz=datetime.timezone.utc).isoformat(),
        }
    db_files = []
    if CLIENTS_DIR.exists():
        for f in sorted(CLIENTS_DIR.glob("*.db")):
            db_files.append({"name": f.name, "size_bytes": f.stat().st_size})
    return {
        "data_dir": resolved_data,
        "is_local_safe": not in_cloud_folder,
        "backup_dir": str(BACKUP_DIR.resolve()),
        "backup_count": len(bkps),
        "latest_backup": latest_info,
        "client_db_count": len(db_files),
        "client_dbs": db_files,
    }


def _ensure_extra_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS bank_reconciliations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bank_account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            statement_date TEXT NOT NULL,
            beginning_balance REAL NOT NULL DEFAULT 0.0,
            ending_balance REAL NOT NULL DEFAULT 0.0,
            cleared_deposits REAL NOT NULL DEFAULT 0.0,
            cleared_payments REAL NOT NULL DEFAULT 0.0,
            cleared_count INTEGER NOT NULL DEFAULT 0,
            line_ids_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS staff_advances (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_name TEXT NOT NULL,
            advance_date TEXT NOT NULL,
            amount REAL NOT NULL,
            amount_recovered REAL NOT NULL DEFAULT 0.0,
            monthly_deduction REAL NOT NULL DEFAULT 0.0,
            bank_account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
            journal_entry_id INTEGER REFERENCES journal_entries(id) ON DELETE SET NULL,
            notes TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'repaid')),
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS fixed_assets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_code TEXT NOT NULL,
            asset_name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'Equipment',
            purchase_date TEXT NOT NULL,
            cost REAL NOT NULL,
            salvage_value REAL NOT NULL DEFAULT 0.0,
            useful_life_years REAL NOT NULL DEFAULT 4.0,
            accumulated_depreciation REAL NOT NULL DEFAULT 0.0,
            last_depreciation_date TEXT,
            status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disposed')),
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS statutory_rates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tax_code TEXT NOT NULL,
            rate REAL NOT NULL,
            monthly_cap_zmw REAL,
            annual_threshold_min REAL,
            annual_threshold_max REAL,
            filing_due_day INTEGER NOT NULL DEFAULT 10,
            effective_from TEXT NOT NULL,
            effective_to TEXT,
            is_enacted INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_statutory_rates_code ON statutory_rates(tax_code, is_enacted, effective_from);

        CREATE TABLE IF NOT EXISTS paye_brackets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            band_order INTEGER NOT NULL,
            lower_bound REAL NOT NULL,
            upper_bound REAL,
            rate REAL NOT NULL,
            effective_from TEXT NOT NULL,
            effective_to TEXT,
            is_enacted INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_paye_brackets_order ON paye_brackets(is_enacted, effective_from, band_order);

        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
            user_id TEXT NOT NULL DEFAULT 'system',
            client_id TEXT NOT NULL DEFAULT '',
            actor_id TEXT NOT NULL DEFAULT 'System / Accountant',
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            action TEXT NOT NULL,
            before_json TEXT,
            after_json TEXT NOT NULL DEFAULT '{}',
            actor TEXT NOT NULL DEFAULT 'System / Accountant',
            before_state TEXT NOT NULL DEFAULT '{}',
            after_state TEXT NOT NULL DEFAULT '{}',
            reason TEXT NOT NULL DEFAULT '',
            ip_address TEXT NOT NULL DEFAULT '127.0.0.1',
            prev_hash TEXT NOT NULL DEFAULT '',
            row_hash TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_audit_logs_timestamp ON audit_logs(timestamp DESC);
        CREATE INDEX IF NOT EXISTS idx_audit_logs_entity ON audit_logs(entity_type, entity_id);

        -- Strict immutability triggers for audit_logs
        CREATE TRIGGER IF NOT EXISTS audit_logs_no_update
        BEFORE UPDATE ON audit_logs
        BEGIN
            SELECT RAISE(ABORT, 'Audit logs are strictly immutable');
        END;

        CREATE TRIGGER IF NOT EXISTS audit_logs_no_delete
        BEFORE DELETE ON audit_logs
        BEGIN
            SELECT RAISE(ABORT, 'Audit logs are strictly immutable');
        END;

        -- Strict immutability trigger for reconciled bank transactions
        CREATE TRIGGER IF NOT EXISTS bank_transactions_no_delete_reconciled
        BEFORE DELETE ON bank_transactions
        FOR EACH ROW
        WHEN OLD.journal_entry_id IS NOT NULL
          AND EXISTS (SELECT 1 FROM journal_lines WHERE journal_entry_id = OLD.journal_entry_id AND reconciled = 1)
        BEGIN
            SELECT RAISE(ABORT, 'Reconciled bank transactions are strictly immutable and cannot be deleted.');
        END;

        -- Strict immutability triggers for posted journal lines
        CREATE TRIGGER IF NOT EXISTS journal_lines_no_delete_posted
        BEFORE DELETE ON journal_lines
        FOR EACH ROW
        WHEN (SELECT status FROM journal_entries WHERE id = OLD.journal_entry_id) = 'POSTED'
        BEGIN
            SELECT RAISE(ABORT, 'Posted journal lines are strictly immutable and cannot be deleted. Post a reversing entry instead.');
        END;

        CREATE TRIGGER IF NOT EXISTS journal_lines_no_update_posted
        BEFORE UPDATE ON journal_lines
        FOR EACH ROW
        WHEN (SELECT status FROM journal_entries WHERE id = OLD.journal_entry_id) = 'POSTED'
          AND (NEW.account_id != OLD.account_id OR NEW.debit != OLD.debit OR NEW.credit != OLD.credit OR NEW.journal_entry_id != OLD.journal_entry_id)
        BEGIN
            SELECT RAISE(ABORT, 'Posted journal lines are strictly immutable. Monetary amounts, accounts, and line items cannot be modified. Post a reversing entry or reclassification instead.');
        END;

        -- Strict immutability triggers for posted journal entries
        CREATE TRIGGER IF NOT EXISTS journal_entries_no_delete_posted
        BEFORE DELETE ON journal_entries
        FOR EACH ROW
        WHEN OLD.status = 'POSTED'
        BEGIN
            SELECT RAISE(ABORT, 'Posted journal entries are strictly immutable and cannot be deleted. Post a reversing entry instead.');
        END;

        CREATE TRIGGER IF NOT EXISTS journal_entries_no_update_core
        BEFORE UPDATE ON journal_entries
        FOR EACH ROW
        WHEN OLD.status = 'POSTED' AND (NEW.entry_date != OLD.entry_date OR NEW.reference != OLD.reference OR NEW.status != OLD.status)
        BEGIN
            SELECT RAISE(ABORT, 'Posted journal entry dates, references, and status are strictly immutable. Post a reversing entry instead.');
        END;

        CREATE TABLE IF NOT EXISTS client_tax_profile (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            industry TEXT NOT NULL DEFAULT 'Professional Services',
            entity_type TEXT NOT NULL DEFAULT 'Limited Company',
            annual_turnover REAL NOT NULL DEFAULT 0.0,
            is_appointed_rent_wht_agent INTEGER NOT NULL DEFAULT 0,
            eligible_for_tot INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS wht_account_mappings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id INTEGER NOT NULL UNIQUE REFERENCES accounts(id) ON DELETE CASCADE,
            wht_category TEXT NOT NULL CHECK (wht_category IN (
                'resident_management_consultancy',
                'rent',
                'resident_contractors',
                'non_resident_contractors',
                'non_resident_management_consultancy'
            )),
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        );

        CREATE TABLE IF NOT EXISTS napsa_ceiling_adjustments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            original_je_id INTEGER NOT NULL UNIQUE REFERENCES journal_entries(id),
            adjusting_je_id INTEGER NOT NULL REFERENCES journal_entries(id),
            posted_napsa REAL NOT NULL,
            correct_napsa REAL NOT NULL,
            difference REAL NOT NULL,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        );

        CREATE TABLE IF NOT EXISTS employees (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_code TEXT NOT NULL DEFAULT '',
            full_name TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'Staff',
            nrc_number TEXT NOT NULL DEFAULT '',
            tpin TEXT NOT NULL DEFAULT '',
            napsa_number TEXT NOT NULL DEFAULT '',
            nhima_number TEXT NOT NULL DEFAULT '',
            basic_pay REAL NOT NULL DEFAULT 0.0,
            allowances REAL NOT NULL DEFAULT 0.0,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        );

        CREATE TABLE IF NOT EXISTS payroll_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pay_date TEXT NOT NULL,
            pay_month TEXT NOT NULL,
            reference TEXT NOT NULL DEFAULT '',
            payment_account_id INTEGER REFERENCES accounts(id),
            journal_entry_id INTEGER REFERENCES journal_entries(id),
            employee_count INTEGER NOT NULL DEFAULT 0,
            total_gross REAL NOT NULL DEFAULT 0.0,
            total_paye REAL NOT NULL DEFAULT 0.0,
            total_napsa_ee REAL NOT NULL DEFAULT 0.0,
            total_napsa_er REAL NOT NULL DEFAULT 0.0,
            total_nhima_ee REAL NOT NULL DEFAULT 0.0,
            total_nhima_er REAL NOT NULL DEFAULT 0.0,
            total_sdl_er REAL NOT NULL DEFAULT 0.0,
            total_advances REAL NOT NULL DEFAULT 0.0,
            total_net REAL NOT NULL DEFAULT 0.0,
            total_employer_cost REAL NOT NULL DEFAULT 0.0,
            status TEXT NOT NULL DEFAULT 'POSTED',
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        );

        CREATE TABLE IF NOT EXISTS payroll_run_lines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            payroll_run_id INTEGER NOT NULL REFERENCES payroll_runs(id) ON DELETE CASCADE,
            employee_id INTEGER REFERENCES employees(id),
            employee_name TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT '',
            nrc_number TEXT NOT NULL DEFAULT '',
            tpin TEXT NOT NULL DEFAULT '',
            napsa_number TEXT NOT NULL DEFAULT '',
            nhima_number TEXT NOT NULL DEFAULT '',
            basic_pay REAL NOT NULL DEFAULT 0.0,
            allowances REAL NOT NULL DEFAULT 0.0,
            gross_pay REAL NOT NULL DEFAULT 0.0,
            paye REAL NOT NULL DEFAULT 0.0,
            napsa_employee REAL NOT NULL DEFAULT 0.0,
            napsa_employer REAL NOT NULL DEFAULT 0.0,
            nhima_employee REAL NOT NULL DEFAULT 0.0,
            nhima_employer REAL NOT NULL DEFAULT 0.0,
            sdl_employer REAL NOT NULL DEFAULT 0.0,
            advance_deduction REAL NOT NULL DEFAULT 0.0,
            net_pay REAL NOT NULL DEFAULT 0.0,
            total_employer_cost REAL NOT NULL DEFAULT 0.0
        );

        CREATE TABLE IF NOT EXISTS compliance_filings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            period_month TEXT NOT NULL,
            tax_code TEXT NOT NULL,
            due_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'filed')),
            filed_date TEXT,
            payment_reference TEXT NOT NULL DEFAULT '',
            amount_filed REAL NOT NULL DEFAULT 0.0,
            notes TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
            UNIQUE(period_month, tax_code)
        );
        CREATE INDEX IF NOT EXISTS idx_compliance_filings_period ON compliance_filings(period_month, tax_code);

        CREATE TABLE IF NOT EXISTS wht_receivable_certificates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            invoice_id INTEGER REFERENCES invoices(id),
            customer_name TEXT NOT NULL,
            payment_date TEXT NOT NULL,
            gross_invoice_amount REAL NOT NULL DEFAULT 0.0,
            wht_amount REAL NOT NULL DEFAULT 0.0,
            certificate_number TEXT NOT NULL DEFAULT '',
            journal_entry_id INTEGER REFERENCES journal_entries(id),
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        );

        CREATE TABLE IF NOT EXISTS customer_credits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            credit_number TEXT NOT NULL,
            credit_type TEXT NOT NULL CHECK (credit_type IN ('credit_note', 'retainer', 'overpayment')),
            customer_name TEXT NOT NULL,
            issue_date TEXT NOT NULL,
            original_invoice_id INTEGER REFERENCES invoices(id),
            amount REAL NOT NULL,
            amount_applied REAL NOT NULL DEFAULT 0.0,
            balance_remaining REAL NOT NULL DEFAULT 0.0,
            status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'applied', 'void')),
            reason TEXT NOT NULL DEFAULT '',
            journal_entry_id INTEGER REFERENCES journal_entries(id),
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        );

        CREATE TABLE IF NOT EXISTS fx_revaluations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            as_of_date TEXT NOT NULL,
            currency TEXT NOT NULL,
            closing_fx_rate REAL NOT NULL,
            net_gain_loss REAL NOT NULL DEFAULT 0.0,
            items_count INTEGER NOT NULL DEFAULT 0,
            journal_entry_id INTEGER REFERENCES journal_entries(id),
            created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        );
        """
    )
    # Check invoices & bills columns for Stage 1 (VAT/WHT) and Phase 4 (IAS 21 Multi-Currency)
    try:
        inv_cols = [r["name"] for r in conn.execute("PRAGMA table_info(invoices)").fetchall()]
        if "currency" not in inv_cols:
            conn.execute("ALTER TABLE invoices ADD COLUMN currency TEXT NOT NULL DEFAULT 'ZMW'")
        if "fx_rate" not in inv_cols:
            conn.execute("ALTER TABLE invoices ADD COLUMN fx_rate REAL NOT NULL DEFAULT 1.0")
        if "foreign_total" not in inv_cols:
            conn.execute("ALTER TABLE invoices ADD COLUMN foreign_total REAL NOT NULL DEFAULT 0.0")
    except Exception:
        pass
    try:
        bill_cols = [r["name"] for r in conn.execute("PRAGMA table_info(bills)").fetchall()]
        if "subtotal" not in bill_cols:
            conn.execute("ALTER TABLE bills ADD COLUMN subtotal REAL NOT NULL DEFAULT 0.0")
            conn.execute("UPDATE bills SET subtotal = total WHERE subtotal = 0.0")
        if "tax_amount" not in bill_cols:
            conn.execute("ALTER TABLE bills ADD COLUMN tax_amount REAL NOT NULL DEFAULT 0.0")
        if "wht_amount" not in bill_cols:
            conn.execute("ALTER TABLE bills ADD COLUMN wht_amount REAL NOT NULL DEFAULT 0.0")
        if "vendor_tpin" not in bill_cols:
            conn.execute("ALTER TABLE bills ADD COLUMN vendor_tpin TEXT NOT NULL DEFAULT ''")
        if "currency" not in bill_cols:
            conn.execute("ALTER TABLE bills ADD COLUMN currency TEXT NOT NULL DEFAULT 'ZMW'")
        if "fx_rate" not in bill_cols:
            conn.execute("ALTER TABLE bills ADD COLUMN fx_rate REAL NOT NULL DEFAULT 1.0")
        if "foreign_total" not in bill_cols:
            conn.execute("ALTER TABLE bills ADD COLUMN foreign_total REAL NOT NULL DEFAULT 0.0")
    except Exception:
        pass
    # Check journal_entries, audit_logs, and client_tax_profile columns defensively
    try:
        ctp_cols = [r["name"] for r in conn.execute("PRAGMA table_info(client_tax_profile)").fetchall()]
        if "eligible_for_tot" not in ctp_cols:
            conn.execute("ALTER TABLE client_tax_profile ADD COLUMN eligible_for_tot INTEGER NOT NULL DEFAULT 0")
            # Default off (0) for professional services / law firms / partnerships; on (1) for other industries
            conn.execute(
                """
                UPDATE client_tax_profile
                SET eligible_for_tot = CASE
                    WHEN lower(industry) LIKE '%legal%'
                      OR lower(industry) LIKE '%law%'
                      OR lower(industry) LIKE '%professional%'
                      OR lower(industry) LIKE '%consult%'
                      OR lower(entity_type) LIKE '%partnership%'
                    THEN 0
                    ELSE 1
                END
                """
            )
        if "vat_registered" not in ctp_cols:
            conn.execute("ALTER TABLE client_tax_profile ADD COLUMN vat_registered INTEGER NOT NULL DEFAULT 0")
            conn.execute("UPDATE client_tax_profile SET vat_registered = CASE WHEN annual_turnover >= 800000 THEN 1 ELSE 0 END")
        if "has_employees" not in ctp_cols:
            conn.execute("ALTER TABLE client_tax_profile ADD COLUMN has_employees INTEGER NOT NULL DEFAULT 1")
        if "wht_agent" not in ctp_cols:
            conn.execute("ALTER TABLE client_tax_profile ADD COLUMN wht_agent INTEGER NOT NULL DEFAULT 1")
    except Exception:
        pass

    try:
        je_cols = [r["name"] for r in conn.execute("PRAGMA table_info(journal_entries)").fetchall()]
        if "status" not in je_cols:
            conn.execute("ALTER TABLE journal_entries ADD COLUMN status TEXT NOT NULL DEFAULT 'POSTED'")
        if "reversed_by_je_id" not in je_cols:
            conn.execute("ALTER TABLE journal_entries ADD COLUMN reversed_by_je_id INTEGER REFERENCES journal_entries(id)")
        if "reverses_je_id" not in je_cols:
            conn.execute("ALTER TABLE journal_entries ADD COLUMN reverses_je_id INTEGER REFERENCES journal_entries(id)")
        if "is_reversed" not in je_cols:
            conn.execute("ALTER TABLE journal_entries ADD COLUMN is_reversed INTEGER NOT NULL DEFAULT 0")
        if "reversal_entry_id" not in je_cols:
            conn.execute("ALTER TABLE journal_entries ADD COLUMN reversal_entry_id INTEGER REFERENCES journal_entries(id)")
        if "corrects_je_id" not in je_cols:
            conn.execute("ALTER TABLE journal_entries ADD COLUMN corrects_je_id INTEGER REFERENCES journal_entries(id)")
    except Exception:
        pass

    try:
        al_cols = [r["name"] for r in conn.execute("PRAGMA table_info(audit_logs)").fetchall()]
        if "user_id" not in al_cols:
            conn.execute("ALTER TABLE audit_logs ADD COLUMN user_id TEXT NOT NULL DEFAULT 'system'")
        if "client_id" not in al_cols:
            conn.execute("ALTER TABLE audit_logs ADD COLUMN client_id TEXT NOT NULL DEFAULT ''")
        if "actor_id" not in al_cols:
            conn.execute("ALTER TABLE audit_logs ADD COLUMN actor_id TEXT NOT NULL DEFAULT 'System / Accountant'")
        if "before_json" not in al_cols:
            conn.execute("ALTER TABLE audit_logs ADD COLUMN before_json TEXT")
        if "after_json" not in al_cols:
            conn.execute("ALTER TABLE audit_logs ADD COLUMN after_json TEXT NOT NULL DEFAULT '{}'")
        if "actor" not in al_cols:
            conn.execute("ALTER TABLE audit_logs ADD COLUMN actor TEXT NOT NULL DEFAULT 'System / Accountant'")
        if "before_state" not in al_cols:
            conn.execute("ALTER TABLE audit_logs ADD COLUMN before_state TEXT NOT NULL DEFAULT '{}'")
        if "after_state" not in al_cols:
            conn.execute("ALTER TABLE audit_logs ADD COLUMN after_state TEXT NOT NULL DEFAULT '{}'")
        if "prev_hash" not in al_cols:
            conn.execute("ALTER TABLE audit_logs ADD COLUMN prev_hash TEXT NOT NULL DEFAULT ''")
        if "row_hash" not in al_cols:
            conn.execute("ALTER TABLE audit_logs ADD COLUMN row_hash TEXT NOT NULL DEFAULT ''")

        # One-time idempotent hash backfill for any legacy audit_logs rows created prior to Phase 2
        unhashed_cnt = conn.execute("SELECT COUNT(*) AS c FROM audit_logs WHERE row_hash = '' OR row_hash IS NULL").fetchone()["c"]
        if unhashed_cnt > 0:
            conn.execute("DROP TRIGGER IF EXISTS audit_logs_no_update")
            all_rows = conn.execute("SELECT * FROM audit_logs ORDER BY id ASC").fetchall()
            prev_h = AUDIT_GENESIS_HASH
            for r in all_rows:
                r_dict = dict(r)
                u_id = r_dict.get("user_id") or r_dict.get("actor_id") or r_dict.get("actor") or "system"
                c_id = r_dict.get("client_id") or ""
                b_json = r_dict.get("before_json")
                a_json = r_dict.get("after_json") if r_dict.get("after_json") is not None else (r_dict.get("after_state") or "{}")
                r_hash = _compute_audit_row_hash(
                    timestamp=r_dict.get("timestamp") or "",
                    user_id=u_id,
                    client_id=c_id,
                    entity_type=r_dict.get("entity_type") or "",
                    entity_id=str(r_dict.get("entity_id") or ""),
                    action=r_dict.get("action") or "",
                    before_json=b_json,
                    after_json=a_json,
                    reason=r_dict.get("reason") or "",
                    prev_hash=prev_h,
                )
                conn.execute(
                    "UPDATE audit_logs SET user_id = ?, prev_hash = ?, row_hash = ? WHERE id = ?",
                    (u_id, prev_h, r_hash, r_dict["id"]),
                )
                prev_h = r_hash
            conn.execute(
                """
                CREATE TRIGGER IF NOT EXISTS audit_logs_no_update
                BEFORE UPDATE ON audit_logs
                BEGIN
                    SELECT RAISE(ABORT, 'Audit logs are strictly immutable');
                END;
                """
            )
    except Exception:
        pass

    conn.commit()
    _ensure_statutory_rates_and_brackets(conn)
    _ensure_client_tax_profile(conn)
    _ensure_statutory_payroll_accounts(conn)
    _ensure_default_wht_mappings(conn)


# ==============================================================================
# Statutory Tax Tables, Effective-Dated Engine & Audit Logging
# ==============================================================================

def _ensure_statutory_rates_and_brackets(conn: sqlite3.Connection) -> None:
    rates_to_seed = [
        # Active 2026 Rules (effective_from = '2026-01-01', is_enacted = 1)
        ("VAT_STANDARD", 0.16, None, None, None, 18, "2026-01-01", None, 1),
        ("TURNOVER_TAX", 0.05, None, 30000.0, 5000000.0, 14, "2026-01-01", None, 1),
        ("NAPSA_EE", 0.05, 1861.80, None, None, 10, "2026-01-01", None, 1),
        ("NAPSA_ER", 0.05, 1861.80, None, None, 10, "2026-01-01", None, 1),
        ("NHIMA_EE", 0.01, None, None, None, 10, "2026-01-01", None, 1),
        ("NHIMA_ER", 0.01, None, None, None, 10, "2026-01-01", None, 1),
        ("SDL_ER", 0.005, None, 800000.0, None, 10, "2026-01-01", None, 1),
        ("WHT_MANAGEMENT_RES", 0.15, None, None, None, 14, "2026-01-01", None, 1),
        ("WHT_RENT_NON_RES", 0.20, None, None, None, 14, "2026-01-01", None, 1),
        ("WHT_CONTRACTOR_NON_RES", 0.20, None, None, None, 14, "2026-01-01", None, 1),
        # Staged 2027 Budget Proposals (effective_from = '2027-01-01', is_enacted = 0)
        ("VAT_STANDARD", 0.165, None, None, None, 18, "2027-01-01", None, 0),
    ]

    for code, rate, cap, thresh_min, thresh_max, due_day, eff_from, eff_to, enacted in rates_to_seed:
        cnt = conn.execute(
            "SELECT COUNT(*) AS c FROM statutory_rates WHERE tax_code = ? AND effective_from = ?",
            (code, eff_from),
        ).fetchone()["c"]
        if cnt == 0:
            conn.execute(
                """
                INSERT INTO statutory_rates
                    (tax_code, rate, monthly_cap_zmw, annual_threshold_min, annual_threshold_max,
                     filing_due_day, effective_from, effective_to, is_enacted)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (code, rate, cap, thresh_min, thresh_max, due_day, eff_from, eff_to, enacted),
            )

    brackets_to_seed = [
        # Active 2026 PAYE Bands (effective_from = '2026-01-01', is_enacted = 1)
        (1, 0.0, 5100.0, 0.0, "2026-01-01", None, 1),
        (2, 5100.0, 7100.0, 0.20, "2026-01-01", None, 1),
        (3, 7100.0, 9200.0, 0.30, "2026-01-01", None, 1),
        (4, 9200.0, None, 0.37, "2026-01-01", None, 1),
        # Staged 2027 PAYE Budget Proposal (is_enacted = 0, proposed 39.5% top band for > K37,000)
        (1, 0.0, 5100.0, 0.0, "2027-01-01", None, 0),
        (2, 5100.0, 7100.0, 0.20, "2027-01-01", None, 0),
        (3, 7100.0, 9200.0, 0.30, "2027-01-01", None, 0),
        (4, 9200.0, 37000.0, 0.37, "2027-01-01", None, 0),
        (5, 37000.0, None, 0.395, "2027-01-01", None, 0),
    ]

    for order, lb, ub, r, eff_from, eff_to, enacted in brackets_to_seed:
        cnt = conn.execute(
            """
            SELECT COUNT(*) AS c FROM paye_brackets
            WHERE band_order = ? AND effective_from = ? AND is_enacted = ?
            """,
            (order, eff_from, enacted),
        ).fetchone()["c"]
        if cnt == 0:
            conn.execute(
                """
                INSERT INTO paye_brackets
                    (band_order, lower_bound, upper_bound, rate, effective_from, effective_to, is_enacted)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (order, lb, ub, r, eff_from, eff_to, enacted),
            )
    conn.commit()


def _ensure_client_tax_profile(conn: sqlite3.Connection, client_id: str | None = None) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM client_tax_profile WHERE id = 1").fetchone()
    if not row:
        ind = "Professional Services"
        ent = "Limited Company"
        turnover = 0.0
        wht_agent = 0
        try:
            reg = load_registry()
            active_id = client_id or reg.get("active_client_id")
            for c in reg.get("clients", []):
                if c.get("id") == active_id:
                    ind = c.get("industry") or ind
                    ent = c.get("entity_type") or ent
                    turnover = float(c.get("annual_turnover") or 0.0)
                    wht_agent = int(c.get("is_appointed_rent_wht_agent") or 0)
                    break
        except Exception:
            pass
        conn.execute(
            """
            INSERT OR IGNORE INTO client_tax_profile (id, industry, entity_type, annual_turnover, is_appointed_rent_wht_agent)
            VALUES (1, ?, ?, ?, ?)
            """,
            (ind, ent, turnover, wht_agent),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM client_tax_profile WHERE id = 1").fetchone()
    return dict(row) if row else {
        "id": 1,
        "industry": "Professional Services",
        "entity_type": "Limited Company",
        "annual_turnover": 0.0,
        "is_appointed_rent_wht_agent": 0,
    }




def get_effective_statutory_rate(
    conn: sqlite3.Connection, tax_code: str, as_of_date: str | None = None
) -> dict[str, Any] | None:
    _ensure_extra_tables(conn)
    date_str = as_of_date or datetime.date.today().isoformat()
    row = conn.execute(
        """
        SELECT * FROM statutory_rates
        WHERE tax_code = ? AND is_enacted = 1
          AND effective_from <= ?
          AND (effective_to IS NULL OR effective_to >= ?)
        ORDER BY effective_from DESC, id DESC
        LIMIT 1
        """,
        (tax_code, date_str, date_str),
    ).fetchone()
    return dict(row) if row else None


def get_all_statutory_rates(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    _ensure_extra_tables(conn)
    rows = conn.execute(
        """
        SELECT * FROM statutory_rates
        ORDER BY tax_code ASC, effective_from DESC, id DESC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def upsert_statutory_rate(
    conn: sqlite3.Connection,
    tax_code: str,
    rate: float,
    filing_due_day: int,
    effective_from: str,
    effective_to: str | None = None,
    monthly_cap_zmw: float | None = None,
    annual_threshold_min: float | None = None,
    annual_threshold_max: float | None = None,
    is_enacted: int = 1,
    rate_id: int | None = None,
    actor: str = "Admin",
) -> int:
    _ensure_extra_tables(conn)
    if rate_id:
        old = conn.execute("SELECT * FROM statutory_rates WHERE id = ?", (rate_id,)).fetchone()
        conn.execute(
            """
            UPDATE statutory_rates
            SET tax_code = ?, rate = ?, monthly_cap_zmw = ?, annual_threshold_min = ?,
                annual_threshold_max = ?, filing_due_day = ?, effective_from = ?,
                effective_to = ?, is_enacted = ?
            WHERE id = ?
            """,
            (
                tax_code,
                rate,
                monthly_cap_zmw,
                annual_threshold_min,
                annual_threshold_max,
                filing_due_day,
                effective_from,
                effective_to,
                is_enacted,
                rate_id,
            ),
        )
        conn.commit()
        record_audit_log(
            conn,
            action="UPDATE_RATE",
            entity_type="statutory_rate",
            entity_id=rate_id,
            before_state=dict(old) if old else {},
            after_state={
                "tax_code": tax_code,
                "rate": rate,
                "is_enacted": is_enacted,
                "filing_due_day": filing_due_day,
            },
            reason=f"Updated statutory rate for {tax_code}",
            actor=actor,
        )
        return rate_id
    else:
        cur = conn.execute(
            """
            INSERT INTO statutory_rates
                (tax_code, rate, monthly_cap_zmw, annual_threshold_min, annual_threshold_max,
                 filing_due_day, effective_from, effective_to, is_enacted)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tax_code,
                rate,
                monthly_cap_zmw,
                annual_threshold_min,
                annual_threshold_max,
                filing_due_day,
                effective_from,
                effective_to,
                is_enacted,
            ),
        )
        conn.commit()
        new_id = int(cur.lastrowid)
        record_audit_log(
            conn,
            action="CREATE_RATE",
            entity_type="statutory_rate",
            entity_id=new_id,
            after_state={
                "tax_code": tax_code,
                "rate": rate,
                "is_enacted": is_enacted,
                "filing_due_day": filing_due_day,
            },
            reason=f"Created statutory rate {tax_code}",
            actor=actor,
        )
        return new_id


def toggle_statutory_rate(
    conn: sqlite3.Connection, rate_id: int, actor: str = "Admin"
) -> dict[str, Any]:
    _ensure_extra_tables(conn)
    row = conn.execute("SELECT * FROM statutory_rates WHERE id = ?", (rate_id,)).fetchone()
    if not row:
        raise ValueError(f"Rate #{rate_id} not found.")
    curr = int(row["is_enacted"])
    new_val = 0 if curr == 1 else 1
    conn.execute("UPDATE statutory_rates SET is_enacted = ? WHERE id = ?", (new_val, rate_id))
    conn.commit()
    record_audit_log(
        conn,
        action="TOGGLE_ENACTMENT",
        entity_type="statutory_rate",
        entity_id=rate_id,
        before_state={"id": rate_id, "is_enacted": curr},
        after_state={"id": rate_id, "is_enacted": new_val},
        reason=f"Toggled enactment of {row['tax_code']} ({row['effective_from']}) to {'Enacted' if new_val == 1 else 'Staged / Inactive'}",
        actor=actor,
    )
    return {"id": rate_id, "is_enacted": new_val, "tax_code": row["tax_code"]}


def get_effective_paye_brackets(
    conn: sqlite3.Connection, as_of_date: str | None = None
) -> list[dict[str, Any]]:
    _ensure_extra_tables(conn)
    date_str = as_of_date or datetime.date.today().isoformat()
    # Find the latest effective date on or before date_str that has enacted brackets
    row = conn.execute(
        """
        SELECT DISTINCT effective_from FROM paye_brackets
        WHERE is_enacted = 1 AND effective_from <= ?
          AND (effective_to IS NULL OR effective_to >= ?)
        ORDER BY effective_from DESC
        LIMIT 1
        """,
        (date_str, date_str),
    ).fetchone()

    if not row:
        # Fallback to any enacted brackets
        row = conn.execute(
            """
            SELECT DISTINCT effective_from FROM paye_brackets
            WHERE is_enacted = 1
            ORDER BY effective_from DESC
            LIMIT 1
            """
        ).fetchone()

    if not row:
        return [
            {"band_order": 1, "lower_bound": 0.0, "upper_bound": 5100.0, "rate": 0.0},
            {"band_order": 2, "lower_bound": 5100.0, "upper_bound": 7100.0, "rate": 0.20},
            {"band_order": 3, "lower_bound": 7100.0, "upper_bound": 9200.0, "rate": 0.30},
            {"band_order": 4, "lower_bound": 9200.0, "upper_bound": None, "rate": 0.37},
        ]

    eff_from = row["effective_from"]
    b_rows = conn.execute(
        """
        SELECT * FROM paye_brackets
        WHERE is_enacted = 1 AND effective_from = ?
        ORDER BY band_order ASC
        """,
        (eff_from,),
    ).fetchall()
    return [dict(b) for b in b_rows]


def get_all_paye_brackets(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    _ensure_extra_tables(conn)
    rows = conn.execute(
        """
        SELECT * FROM paye_brackets
        ORDER BY effective_from DESC, band_order ASC, id ASC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def upsert_paye_bracket(
    conn: sqlite3.Connection,
    band_order: int,
    lower_bound: float,
    rate: float,
    effective_from: str,
    upper_bound: float | None = None,
    effective_to: str | None = None,
    is_enacted: int = 1,
    bracket_id: int | None = None,
    actor: str = "Admin",
) -> int:
    _ensure_extra_tables(conn)
    if bracket_id:
        old = conn.execute("SELECT * FROM paye_brackets WHERE id = ?", (bracket_id,)).fetchone()
        conn.execute(
            """
            UPDATE paye_brackets
            SET band_order = ?, lower_bound = ?, upper_bound = ?, rate = ?,
                effective_from = ?, effective_to = ?, is_enacted = ?
            WHERE id = ?
            """,
            (
                band_order,
                lower_bound,
                upper_bound,
                rate,
                effective_from,
                effective_to,
                is_enacted,
                bracket_id,
            ),
        )
        conn.commit()
        record_audit_log(
            conn,
            action="UPDATE_BRACKET",
            entity_type="paye_bracket",
            entity_id=bracket_id,
            before_state=dict(old) if old else {},
            after_state={"band_order": band_order, "rate": rate, "is_enacted": is_enacted},
            reason=f"Updated PAYE Bracket Band {band_order}",
            actor=actor,
        )
        return bracket_id
    else:
        cur = conn.execute(
            """
            INSERT INTO paye_brackets
                (band_order, lower_bound, upper_bound, rate, effective_from, effective_to, is_enacted)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (band_order, lower_bound, upper_bound, rate, effective_from, effective_to, is_enacted),
        )
        conn.commit()
        new_id = int(cur.lastrowid)
        record_audit_log(
            conn,
            action="CREATE_BRACKET",
            entity_type="paye_bracket",
            entity_id=new_id,
            after_state={"band_order": band_order, "rate": rate, "is_enacted": is_enacted},
            reason=f"Created PAYE Bracket Band {band_order}",
            actor=actor,
        )
        return new_id


def toggle_paye_bracket(
    conn: sqlite3.Connection, bracket_id: int, actor: str = "Admin"
) -> dict[str, Any]:
    _ensure_extra_tables(conn)
    row = conn.execute("SELECT * FROM paye_brackets WHERE id = ?", (bracket_id,)).fetchone()
    if not row:
        raise ValueError(f"PAYE bracket #{bracket_id} not found.")
    curr = int(row["is_enacted"])
    new_val = 0 if curr == 1 else 1
    conn.execute("UPDATE paye_brackets SET is_enacted = ? WHERE id = ?", (new_val, bracket_id))
    conn.commit()
    record_audit_log(
        conn,
        action="TOGGLE_ENACTMENT",
        entity_type="paye_bracket",
        entity_id=bracket_id,
        before_state={"id": bracket_id, "is_enacted": curr},
        after_state={"id": bracket_id, "is_enacted": new_val},
        reason=f"Toggled enactment of PAYE Band {row['band_order']} ({row['effective_from']}) to {'Enacted' if new_val == 1 else 'Staged / Inactive'}",
        actor=actor,
    )
    return {"id": bracket_id, "is_enacted": new_val, "band_order": row["band_order"]}


def _ensure_default_wht_mappings(conn: sqlite3.Connection) -> None:
    """
    Idempotently seeds WHT category mappings for existing expense accounts if none exist yet.
    Rent, professional/management fees, and contractor accounts each map to their own WHT category.
    """
    existing = conn.execute("SELECT COUNT(*) AS cnt FROM wht_account_mappings").fetchone()["cnt"]
    if existing > 0:
        return
    accounts = conn.execute(
        "SELECT id, code, name, type FROM accounts WHERE type = 'Expense' AND is_active = 1"
    ).fetchall()
    for acc in accounts:
        name_l = (acc["name"] or "").lower()
        cat = None
        if "rent" in name_l or "lease" in name_l:
            cat = "rent"
        elif any(kw in name_l for kw in ("legal", "audit", "consult", "professional", "management fee", "commission")):
            cat = "resident_management_consultancy"
        elif any(kw in name_l for kw in ("contractor", "subcontractor", "freelancer")):
            cat = "resident_contractors"
        if cat:
            conn.execute(
                "INSERT OR IGNORE INTO wht_account_mappings (account_id, wht_category) VALUES (?, ?)",
                (int(acc["id"]), cat),
            )
    conn.commit()


def get_wht_account_mappings(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    _ensure_extra_tables(conn)
    rows = conn.execute(
        """
        SELECT m.id, m.account_id, m.wht_category, m.updated_at,
               a.code AS account_code, a.name AS account_name, a.type AS account_type
        FROM wht_account_mappings m
        JOIN accounts a ON a.id = m.account_id
        ORDER BY a.code ASC
        """
    ).fetchall()
    return [dict(r) for r in rows]


def set_wht_account_mapping(
    conn: sqlite3.Connection, account_id: int, wht_category: str, actor: str = "Accountant"
) -> dict[str, Any]:
    _ensure_extra_tables(conn)
    valid_cats = {c[0] for c in statutory.WHT_CATEGORIES}
    if wht_category not in valid_cats:
        raise ValueError(f"Invalid WHT category '{wht_category}'.")
    acc = conn.execute("SELECT id, code, name FROM accounts WHERE id = ?", (int(account_id),)).fetchone()
    if not acc:
        raise ValueError(f"Account #{account_id} not found.")
    old_row = conn.execute("SELECT * FROM wht_account_mappings WHERE account_id = ?", (int(account_id),)).fetchone()
    conn.execute(
        """
        INSERT INTO wht_account_mappings (account_id, wht_category, updated_at)
        VALUES (?, ?, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        ON CONFLICT(account_id) DO UPDATE SET
            wht_category = excluded.wht_category,
            updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
        """,
        (int(account_id), wht_category),
    )
    conn.commit()
    new_row = conn.execute(
        """
        SELECT m.id, m.account_id, m.wht_category, m.updated_at,
               a.code AS account_code, a.name AS account_name
        FROM wht_account_mappings m
        JOIN accounts a ON a.id = m.account_id
        WHERE m.account_id = ?
        """,
        (int(account_id),),
    ).fetchone()
    record_audit_log(
        conn,
        action="CONFIG_CHANGE",
        entity_type="wht_account_mapping",
        entity_id=account_id,
        before_json=dict(old_row) if old_row else None,
        after_json=dict(new_row),
        reason=f"Mapped account {acc['code']} {acc['name']} to WHT category '{wht_category}'",
        actor_id=actor,
    )
    return dict(new_row)


def delete_wht_account_mapping(
    conn: sqlite3.Connection, account_id: int, actor: str = "Accountant"
) -> None:
    _ensure_extra_tables(conn)
    old_row = conn.execute("SELECT * FROM wht_account_mappings WHERE account_id = ?", (int(account_id),)).fetchone()
    conn.execute("DELETE FROM wht_account_mappings WHERE account_id = ?", (int(account_id),))
    conn.commit()
    if old_row:
        record_audit_log(
            conn,
            action="CONFIG_CHANGE",
            entity_type="wht_account_mapping",
            entity_id=account_id,
            before_json=dict(old_row),
            after_json={"deleted": True},
            reason=f"Removed WHT category mapping for account #{account_id}",
            actor_id=actor,
        )


def get_client_tax_profile(conn: sqlite3.Connection) -> dict[str, Any]:
    _ensure_extra_tables(conn)
    return _ensure_client_tax_profile(conn)


def update_client_tax_profile(
    conn: sqlite3.Connection,
    industry: str,
    entity_type: str,
    annual_turnover: float,
    is_appointed_rent_wht_agent: int,
    eligible_for_tot: int | None = None,
    vat_registered: int | None = None,
    has_employees: int | None = None,
    wht_agent: int | None = None,
    client_id: str | None = None,
    actor: str = "Admin",
) -> dict[str, Any]:
    _ensure_extra_tables(conn)
    old = get_client_tax_profile(conn)
    tot_elig = int(eligible_for_tot) if eligible_for_tot is not None else int(old.get("eligible_for_tot") or 0)
    vat_reg = int(vat_registered) if vat_registered is not None else int(old.get("vat_registered") or 0)
    has_emp = int(has_employees) if has_employees is not None else int(old.get("has_employees") if old.get("has_employees") is not None else 1)
    wht_ag = int(wht_agent) if wht_agent is not None else int(old.get("wht_agent") if old.get("wht_agent") is not None else 1)
    conn.execute(
        """
        UPDATE client_tax_profile
        SET industry = ?, entity_type = ?, annual_turnover = ?,
            is_appointed_rent_wht_agent = ?, eligible_for_tot = ?,
            vat_registered = ?, has_employees = ?, wht_agent = ?,
            updated_at = datetime('now')
        WHERE id = 1
        """,
        (
            industry.strip(),
            entity_type.strip(),
            float(annual_turnover or 0.0),
            int(is_appointed_rent_wht_agent),
            tot_elig,
            vat_reg,
            has_emp,
            wht_ag,
        ),
    )
    conn.commit()
    new_p = get_client_tax_profile(conn)

    # Sync into registry.json if client_id is known
    try:
        reg = load_registry()
        active_id = client_id or reg.get("active_client_id")
        for c in reg.get("clients", []):
            if c.get("id") == active_id:
                c["industry"] = new_p["industry"]
                c["entity_type"] = new_p["entity_type"]
                c["annual_turnover"] = new_p["annual_turnover"]
                c["is_appointed_rent_wht_agent"] = new_p["is_appointed_rent_wht_agent"]
                c["eligible_for_tot"] = new_p.get("eligible_for_tot", 0)
                save_registry(reg)
                break
    except Exception:
        pass

    record_audit_log(
        conn,
        action="UPDATE_PROFILE",
        entity_type="client_tax_profile",
        entity_id=1,
        before_state=old,
        after_state=new_p,
        reason="Updated client tax classification & ZRA profile flags",
        actor=actor,
    )
    return new_p


def reverse_journal_entry(
    conn: sqlite3.Connection,
    je_id: int,
    reversal_date: str,
    reason: str,
    actor_id: str = "Accountant",
    actor: str | None = None,
    ip_address: str = "127.0.0.1",
    commit: bool = True,
) -> int:
    """
    Creates an immutable append-only reversing journal entry.
    Inverts debits and credits of the original journal entry lines,
    marks the original entry as is_reversed = 1, links to the reversal entry,
    and records an audit log event.
    """
    if commit:
        _ensure_extra_tables(conn)
    row = conn.execute("SELECT * FROM journal_entries WHERE id = ?", (je_id,)).fetchone()
    if not row:
        raise ValueError(f"Journal entry #{je_id} not found.")
    d_row = dict(row)
    if d_row.get("is_reversed"):
        raise ValueError(
            f"Journal entry #{je_id} has already been reversed by entry #{d_row.get('reversed_by_je_id') or d_row.get('reversal_entry_id')}."
        )
    if d_row.get("source_type") == "reversal":
        raise ValueError(f"Journal entry #{je_id} is a reversing entry and cannot be reversed again.")

    assert_period_unlocked(reversal_date)

    lines = conn.execute(
        "SELECT * FROM journal_lines WHERE journal_entry_id = ? ORDER BY id ASC", (je_id,)
    ).fetchall()
    if not lines:
        raise ValueError(f"Journal entry #{je_id} has no lines to reverse.")

    rev_lines = []
    for ln in lines:
        desc = str(ln["description"] or d_row["memo"] or "").strip()
        rev_lines.append(
            {
                "account_id": ln["account_id"],
                "description": f"Reversal of JE-{je_id}: {desc}".strip(),
                "contact_name": ln["contact_name"],
                "debit": float(ln["credit"]),  # Invert!
                "credit": float(ln["debit"]),  # Invert!
            }
        )

    orig_ref = d_row["reference"] or f"JE-{je_id}"
    rev_ref = f"JE-REV-{je_id}"
    memo_reason = f"Reversal of JE-{je_id}" + (f": {reason.strip()}" if reason.strip() else "")

    rev_je_id = create_journal_entry(
        conn,
        entry_date=reversal_date,
        reference=rev_ref,
        memo=memo_reason,
        lines=rev_lines,
        payee=d_row["payee"],
        source_type="reversal",
        source_id=je_id,
        reverses_je_id=je_id,
        status="POSTED",
        commit=False,
    )

    conn.execute(
        "UPDATE journal_entries SET is_reversed = 1, reversed_by_je_id = ?, reversal_entry_id = ? WHERE id = ?",
        (rev_je_id, rev_je_id, je_id),
    )

    eff_actor = str(actor or actor_id or "Accountant").strip()
    record_audit_log(
        conn,
        action="REVERSE",
        entity_type="journal_entry",
        entity_id=je_id,
        before_json={"id": je_id, "reference": d_row.get("reference"), "memo": d_row.get("memo"), "is_reversed": 0, "reversed_by_je_id": None},
        after_json={"id": je_id, "is_reversed": 1, "reversed_by_je_id": rev_je_id, "reversal_entry_reference": rev_ref, "reversal_date": reversal_date},
        reason=reason.strip() or f"Reversed by entry #{rev_je_id}",
        actor_id=eff_actor,
        ip_address=ip_address,
        commit=False,
    )
    if commit:
        conn.commit()
    return rev_je_id


def reverse_and_reenter_journal_entry(
    conn: sqlite3.Connection,
    je_id: int,
    reversal_date: str,
    reason: str,
    new_entry_date: str,
    new_reference: str,
    new_memo: str,
    new_lines: list[dict[str, Any]],
    new_payee: str = "",
    actor_id: str = "Accountant",
    ip_address: str = "127.0.0.1",
) -> dict[str, Any]:
    """
    Atomically reverses an existing posted journal entry and posts a new corrected entry
    linked via `corrects_je_id`, preserving the full Original -> Reversal -> Correction chain.
    """
    _ensure_extra_tables(conn)
    if not str(reason or "").strip():
        raise ValueError("A reason is required to reverse and re-enter a posted journal entry.")
    try:
        rev_je_id = reverse_journal_entry(
            conn,
            je_id=je_id,
            reversal_date=reversal_date,
            reason=reason,
            actor_id=actor_id,
            ip_address=ip_address,
            commit=False,
        )
        new_je_id = create_journal_entry(
            conn,
            entry_date=new_entry_date,
            reference=new_reference or f"CORR-{je_id}",
            memo=new_memo or f"Corrected re-entry of JE-{je_id}: {reason.strip()}",
            lines=new_lines,
            payee=new_payee,
            source_type="manual",
            corrects_je_id=je_id,
            status="POSTED",
            commit=False,
        )
        conn.commit()
        return {
            "original_je_id": je_id,
            "reversal_entry_id": rev_je_id,
            "corrected_entry_id": new_je_id,
        }
    except Exception:
        conn.rollback()
        raise


def reverse_invoice(
    conn: sqlite3.Connection,
    invoice_id: int,
    reversal_date: str,
    reason: str,
    actor_id: str = "Accountant",
    ip_address: str = "127.0.0.1",
) -> dict[str, Any]:
    _ensure_extra_tables(conn)
    inv = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
    if not inv:
        raise ValueError(f"Invoice #{invoice_id} not found.")
    d_inv = dict(inv)
    if d_inv.get("status") == "void":
        raise ValueError(f"Invoice #{d_inv.get('invoice_number', invoice_id)} is already void / reversed.")

    assert_period_unlocked(reversal_date)
    reversed_jes = []

    # 1. Reverse invoice journal entry
    if d_inv.get("journal_entry_id"):
        je_row = conn.execute("SELECT is_reversed FROM journal_entries WHERE id = ?", (d_inv["journal_entry_id"],)).fetchone()
        if je_row and not je_row["is_reversed"]:
            rev_id = reverse_journal_entry(
                conn,
                d_inv["journal_entry_id"],
                reversal_date=reversal_date,
                reason=f"Invoice #{d_inv['invoice_number']} reversal: {reason}",
                actor_id=actor_id,
                ip_address=ip_address,
            )
            reversed_jes.append(rev_id)

    # 2. Reverse payment journal entry if paid
    if d_inv.get("payment_journal_entry_id"):
        pay_je_row = conn.execute("SELECT is_reversed FROM journal_entries WHERE id = ?", (d_inv["payment_journal_entry_id"],)).fetchone()
        if pay_je_row and not pay_je_row["is_reversed"]:
            pay_rev_id = reverse_journal_entry(
                conn,
                d_inv["payment_journal_entry_id"],
                reversal_date=reversal_date,
                reason=f"Invoice #{d_inv['invoice_number']} payment reversal: {reason}",
                actor_id=actor_id,
                ip_address=ip_address,
            )
            reversed_jes.append(pay_rev_id)

    conn.execute("UPDATE invoices SET status = 'void' WHERE id = ?", (invoice_id,))
    conn.commit()

    record_audit_log(
        conn,
        action="REVERSE",
        entity_type="invoice",
        entity_id=invoice_id,
        before_json={"id": invoice_id, "invoice_number": d_inv["invoice_number"], "status": d_inv["status"], "total": d_inv["total"]},
        after_json={"id": invoice_id, "invoice_number": d_inv["invoice_number"], "status": "void", "reversed_journal_entries": reversed_jes},
        reason=reason.strip() or f"Voided and reversed invoice #{d_inv['invoice_number']}",
        actor_id=actor_id,
        ip_address=ip_address,
    )
    return {"invoice_id": invoice_id, "reversed_journal_entries": reversed_jes}


def reverse_bill(
    conn: sqlite3.Connection,
    bill_id: int,
    reversal_date: str,
    reason: str,
    actor_id: str = "Accountant",
    ip_address: str = "127.0.0.1",
) -> dict[str, Any]:
    _ensure_extra_tables(conn)
    b = conn.execute("SELECT * FROM bills WHERE id = ?", (bill_id,)).fetchone()
    if not b:
        raise ValueError(f"Bill #{bill_id} not found.")
    d_bill = dict(b)
    if d_bill.get("status") == "void":
        raise ValueError(f"Bill #{d_bill.get('bill_number', bill_id)} is already void / reversed.")

    assert_period_unlocked(reversal_date)
    reversed_jes = []

    # 1. Reverse bill journal entry
    if d_bill.get("journal_entry_id"):
        je_row = conn.execute("SELECT is_reversed FROM journal_entries WHERE id = ?", (d_bill["journal_entry_id"],)).fetchone()
        if je_row and not je_row["is_reversed"]:
            rev_id = reverse_journal_entry(
                conn,
                d_bill["journal_entry_id"],
                reversal_date=reversal_date,
                reason=f"Bill #{d_bill['bill_number']} reversal: {reason}",
                actor_id=actor_id,
                ip_address=ip_address,
            )
            reversed_jes.append(rev_id)

    # 2. Reverse payment journal entry if paid
    if d_bill.get("payment_journal_entry_id"):
        pay_je_row = conn.execute("SELECT is_reversed FROM journal_entries WHERE id = ?", (d_bill["payment_journal_entry_id"],)).fetchone()
        if pay_je_row and not pay_je_row["is_reversed"]:
            pay_rev_id = reverse_journal_entry(
                conn,
                d_bill["payment_journal_entry_id"],
                reversal_date=reversal_date,
                reason=f"Bill #{d_bill['bill_number']} payment reversal: {reason}",
                actor_id=actor_id,
                ip_address=ip_address,
            )
            reversed_jes.append(pay_rev_id)

    conn.execute("UPDATE bills SET status = 'void' WHERE id = ?", (bill_id,))
    conn.commit()

    record_audit_log(
        conn,
        action="REVERSE",
        entity_type="bill",
        entity_id=bill_id,
        before_json={"id": bill_id, "bill_number": d_bill["bill_number"], "status": d_bill["status"], "total": d_bill["total"]},
        after_json={"id": bill_id, "bill_number": d_bill["bill_number"], "status": "void", "reversed_journal_entries": reversed_jes},
        reason=reason.strip() or f"Voided and reversed bill #{d_bill['bill_number']}",
        actor_id=actor_id,
        ip_address=ip_address,
    )
    return {"bill_id": bill_id, "reversed_journal_entries": reversed_jes}


def _seed_chart_and_rules(conn: sqlite3.Connection) -> None:
    for code, name, acc_type, subtype, desc, is_sys in DEFAULT_CHART_OF_ACCOUNTS:
        conn.execute(
            """
            INSERT OR IGNORE INTO accounts (code, name, type, subtype, description, is_system, is_active)
            VALUES (?, ?, ?, ?, ?, ?, 1)
            """,
            (code, name, acc_type, subtype, desc, is_sys),
        )

    code_to_id = {
        r["code"]: r["id"]
        for r in conn.execute("SELECT id, code FROM accounts").fetchall()
    }

    for name, match_type, pattern, direction, target_code, default_payee, priority in DEFAULT_RULES:
        target_id = code_to_id.get(target_code)
        if target_id:
            conn.execute(
                """
                INSERT INTO categorization_rules
                (name, match_type, pattern, direction, target_account_id, default_payee, priority, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (name, match_type, pattern, direction, target_id, default_payee, priority),
            )
    conn.commit()


def _seed_sample_transactions(conn: sqlite3.Connection) -> None:
    """
    Populate realistic bookkeeping entries for the sample client so the user immediately sees:
    - Balanced Opening Equity & Cash
    - Categorized Bank Transactions
    - Uncategorized Bank Feed items ready for 1-click categorization or rule matching
    - Sample Invoices (AR) and Bills (AP)
    - Rich Income Statement, Balance Sheet, and Transaction Schedules
    """
    cnt = conn.execute("SELECT COUNT(*) AS c FROM journal_entries").fetchone()["c"]
    if cnt > 0:
        return

    code_map = {
        r["code"]: r["id"]
        for r in conn.execute("SELECT id, code FROM accounts").fetchall()
    }

    today = datetime.date.today()
    y = today.year
    m = today.month
    first_of_year = f"{y}-01-01"
    m1 = f"{y}-{max(1, m-2):02d}"
    m2 = f"{y}-{max(1, m-1):02d}"
    m3 = f"{y}-{m:02d}"

    # 1. Opening Balance Journal Entry
    je_id = create_journal_entry(
        conn,
        entry_date=first_of_year,
        reference="OB-001",
        memo="Opening Balance - Capital & Equipment",
        payee="Owner Contribution",
        source_type="opening",
        lines=[
            {"account_id": code_map["1000"], "description": "Initial Operating Checking Deposit", "debit": 45000.00, "credit": 0.0},
            {"account_id": code_map["1010"], "description": "Initial Reserve Savings Deposit", "debit": 20000.00, "credit": 0.0},
            {"account_id": code_map["1500"], "description": "MacBook Pros & Studio Displays", "debit": 8500.00, "credit": 0.0},
            {"account_id": code_map["3000"], "description": "Owner Initial Capital", "debit": 0.0, "credit": 73500.00},
        ],
    )

    # 2. Sample Bank Statement Upload (with both Categorized and Unmatched rows for Review)
    cur = conn.execute(
        "INSERT INTO bank_imports (bank_account_id, filename, row_count) VALUES (?, ?, ?)",
        (code_map["1000"], f"Chase_Checking_{m3}_Statement.csv", 14),
    )
    import_id = cur.lastrowid

    sample_bank_rows = [
        # Already categorized historical transactions
        (f"{m1}-05", "STRIPE TRANSFER - CLIENT RETAINER", "Apex Ventures", "ACH-9910", 14500.00, "4000", True),
        (f"{m1}-10", "WEWORK OFFICE LEASE", "WeWork Workspace", "ACH-9914", -2400.00, "6500", True),
        (f"{m1}-15", "GUSTO PAYROLL RUN", "Gusto Payroll", "ACH-9922", -6800.00, "6400", True),
        (f"{m1}-18", "GOOGLE WORKSPACE & AWS CLOUD", "Google / AWS", "CARD-104", -420.50, "6100", True),
        (f"{m2}-04", "ACH CREDIT - HORIZON LABS CONSULTING", "Horizon Labs", "ACH-1002", 18200.00, "4100", True),
        (f"{m2}-10", "WEWORK OFFICE LEASE", "WeWork Workspace", "ACH-1019", -2400.00, "6500", True),
        (f"{m2}-15", "GUSTO PAYROLL RUN", "Gusto Payroll", "ACH-1035", -6800.00, "6400", True),
        (f"{m2}-21", "VERIZON BUSINESS FIBER", "Verizon", "AUTOPAY", -185.00, "6600", True),
        (f"{m2}-25", "OWNER DRAW TRANSFER", "Managing Partner", "XFER-88", -3500.00, "3100", True),
        # Unmatched (For Review in Bank Feeds!)
        (f"{m3}-02", "STRIPE TRANSFER - MONTHLY ADVISORY", "Northstar Retail", "ACH-1102", 9600.00, None, False),
        (f"{m3}-04", "AMAZON WEB SERVICES EMEA/US", "AWS Cloud", "CARD-441", -312.80, None, False),
        (f"{m3}-06", "STARBUCKS COFFEE #10492 CLIENT MTG", "Starbucks", "CARD-449", -48.75, None, False),
        (f"{m3}-08", "UNITED AIRLINES TICKET NYC CONF", "United Airlines", "CARD-455", -640.00, None, False),
        (f"{m3}-09", "STAPLES OFFICE SUPPLIES #029", "Staples", "CARD-460", -129.40, None, False),
    ]

    for tx_date, desc, payee, ref, amount, cat_code, categorize_now in sample_bank_rows:
        cur_tx = conn.execute(
            """
            INSERT INTO bank_transactions
            (bank_account_id, import_id, tx_date, description, payee, reference, amount, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'unmatched')
            """,
            (code_map["1000"], import_id, tx_date, desc, payee, ref, amount),
        )
        tx_id = cur_tx.lastrowid
        if categorize_now and cat_code:
            categorize_bank_transaction(
                conn,
                tx_id=tx_id,
                account_id=code_map[cat_code],
                payee=payee,
                memo=desc,
            )

    # Run auto-rule suggestions on the remaining unmatched transactions
    apply_rules_to_unmatched(conn, bank_account_id=code_map["1000"])

    # 3. Sample Invoice (AR)
    create_invoice(
        conn,
        invoice_number="INV-1001",
        customer_name="BluePeak Logistics Inc.",
        customer_email="ap@bluepeak.example.com",
        issue_date=f"{m3}-01",
        due_date=f"{m3}-28",
        notes="Q4 Financial Modeling & Monthly Bookkeeping Retainer",
        items=[
            {"description": "Monthly Bookkeeping & Financial Reporting", "quantity": 1, "unit_price": 3200.00, "account_id": code_map["4000"]},
            {"description": "CFO Advisory & Cash Flow Forecast", "quantity": 10, "unit_price": 225.00, "account_id": code_map["4100"]},
        ],
    )

    # 4. Sample Bill (AP)
    create_bill(
        conn,
        bill_number="BILL-204",
        vendor_name="Morrison & Associates CPA",
        issue_date=f"{m3}-03",
        due_date=f"{m3}-25",
        notes="Annual State Tax Filing & Corporate Compliance Review",
        items=[
            {"description": "Corporate Tax Preparation & Advisory", "amount": 1450.00, "account_id": code_map["6250"]},
        ],
    )
    conn.commit()


# ==============================================================================
# Core Double-Entry Journal Functions
# ==============================================================================

def get_active_closing_date(client_id: str | None = None) -> str:
    try:
        reg = load_registry()
        cid = client_id or reg.get("active_client_id")
        if cid == MY_FIRM_ID and reg.get("my_firm"):
            return str(reg["my_firm"].get("closing_date") or "").strip()
        for c in reg.get("clients", []):
            if c.get("id") == cid:
                return str(c.get("closing_date") or "").strip()
    except Exception:
        pass
    return ""


def assert_period_unlocked(tx_date: str, client_id: str | None = None) -> None:
    lock_date = get_active_closing_date(client_id)
    if lock_date and tx_date and str(tx_date)[:10] <= lock_date[:10]:
        raise ValueError(
            f"Period is locked: Books are closed through {lock_date}. Unlock or change the Closing Date on the Reconcile & Period Lock screen to post or modify entries on or before {lock_date}."
        )


def set_company_closing_date(
    closing_date: str,
    client_id: str | None = None,
    reason: str = "",
    actor_id: str = "Accountant",
) -> dict[str, Any]:
    clean_date = str(closing_date or "").strip()[:10]
    reg = load_registry()
    firm_reg = load_firm_registry()
    cid = client_id or reg.get("active_client_id")
    old_date = ""
    if cid == MY_FIRM_ID:
        old_date = str(firm_reg["my_firm"].get("closing_date") or "").strip()[:10]
    else:
        for c in firm_reg.get("clients", []):
            if c.get("id") == cid:
                old_date = str(c.get("closing_date") or "").strip()[:10]
                break

    # Unlocking = clearing an existing lock date OR moving the lock date earlier
    is_unlocking = bool(old_date) and (not clean_date or clean_date < old_date)
    clean_reason = str(reason or "").strip()
    if is_unlocking and not clean_reason:
        raise ValueError("A mandatory reason is required to unlock or move back the period closing date.")

    if cid == MY_FIRM_ID:
        firm_reg["my_firm"]["closing_date"] = clean_date
    else:
        for c in firm_reg.get("clients", []):
            if c.get("id") == cid:
                c["closing_date"] = clean_date
    save_firm_registry(firm_reg)

    # Record LOCK / UNLOCK in the client's hash-chained audit_logs
    action_name = "UNLOCK" if is_unlocking else "LOCK"
    try:
        c_conn = get_conn(cid)
        try:
            record_audit_log(
                c_conn,
                action=action_name,
                entity_type="period_lock",
                entity_id=cid,
                before_json={"closing_date": old_date or None},
                after_json={"closing_date": clean_date or None},
                reason=clean_reason or (f"Locked books through {clean_date}" if clean_date else "Period unlocked"),
                actor_id=actor_id,
                client_id=cid,
            )
        finally:
            c_conn.close()
    except Exception:
        pass

    return {
        "client_id": cid,
        "closing_date": clean_date,
        "previous_closing_date": old_date,
        "action": action_name,
    }


def create_journal_entry(
    conn: sqlite3.Connection,
    entry_date: str,
    reference: str,
    memo: str,
    lines: list[dict[str, Any]],
    payee: str = "",
    source_type: str = "manual",
    source_id: int | None = None,
    reverses_je_id: int | None = None,
    corrects_je_id: int | None = None,
    status: str = "POSTED",
    commit: bool = True,
    actor_id: str = "system",
) -> int:
    """
    Create a balanced double-entry journal entry.
    Validates that total debits == total credits (within $0.005 rounding tolerance) and >= 2 lines.
    """
    if source_type != "opening":
        assert_period_unlocked(entry_date)
    cleaned_lines = []
    total_debit = 0.0
    total_credit = 0.0

    for ln in lines:
        debit = round(float(ln.get("debit") or 0.0), 2)
        credit = round(float(ln.get("credit") or 0.0), 2)
        if debit < 0 or credit < 0:
            raise ValueError("Debit and Credit amounts must be non-negative.")
        if debit == 0 and credit == 0:
            continue
        if debit > 0 and credit > 0:
            # Normalize net line if user typed both
            if debit > credit:
                debit = round(debit - credit, 2)
                credit = 0.0
            else:
                credit = round(credit - debit, 2)
                debit = 0.0
        acc_id = int(ln["account_id"])
        total_debit = round(total_debit + debit, 2)
        total_credit = round(total_credit + credit, 2)
        cleaned_lines.append(
            {
                "account_id": acc_id,
                "description": str(ln.get("description") or memo or "").strip(),
                "contact_name": str(ln.get("contact_name") or payee or "").strip(),
                "debit": debit,
                "credit": credit,
            }
        )

    if len(cleaned_lines) < 2:
        raise ValueError("A journal entry requires at least two non-zero lines.")
    if abs(total_debit - total_credit) > 0.009:
        raise ValueError(
            f"Journal entry is out of balance: Total Debits (${total_debit:,.2f}) != Total Credits (${total_credit:,.2f})."
        )

    cur = conn.execute(
        """
        INSERT INTO journal_entries (entry_date, reference, memo, payee, source_type, source_id, reverses_je_id, corrects_je_id, status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (entry_date, reference.strip(), memo.strip(), payee.strip(), source_type, source_id, reverses_je_id, corrects_je_id, status),
    )
    je_id = int(cur.lastrowid)

    for ln in cleaned_lines:
        conn.execute(
            """
            INSERT INTO journal_lines (journal_entry_id, account_id, description, contact_name, debit, credit)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (je_id, ln["account_id"], ln["description"], ln["contact_name"], ln["debit"], ln["credit"]),
        )
    if source_type != "reversal":
        record_audit_log(
            conn,
            action="CREATE",
            entity_type="journal_entry",
            entity_id=je_id,
            before_json=None,
            after_json={
                "id": je_id,
                "entry_date": entry_date,
                "reference": reference.strip(),
                "memo": memo.strip(),
                "source_type": source_type,
                "total": total_debit,
                "corrects_je_id": corrects_je_id,
            },
            reason=f"Posted {source_type} journal entry" + (f" (correcting JE-{corrects_je_id})" if corrects_je_id else ""),
            actor_id=actor_id,
            commit=False,
        )
    if commit:
        conn.commit()
    return je_id


def delete_journal_entry(conn: sqlite3.Connection, je_id: int) -> None:
    row = conn.execute("SELECT status, entry_date FROM journal_entries WHERE id = ?", (je_id,)).fetchone()
    if not row:
        return
    if row["status"] == "POSTED":
        raise ValueError("Posted journal entries are strictly immutable and cannot be deleted. Post a reversing entry instead.")
    assert_period_unlocked(row["entry_date"])
    # If linked to a bank transaction, reset bank transaction to unmatched
    conn.execute(
        """
        UPDATE bank_transactions
        SET status = 'unmatched', journal_entry_id = NULL, splits_json = '[]'
        WHERE journal_entry_id = ?
        """,
        (je_id,),
    )
    conn.execute("DELETE FROM journal_entries WHERE id = ?", (je_id,))
    conn.commit()


# ==============================================================================
# Bank Statement Parsing, Auto-Rules & Categorization
# ==============================================================================

def parse_date_flexible(raw: str) -> str:
    """
    Parse common bank date formats into ISO YYYY-MM-DD.
    Supports: YYYY-MM-DD, MM/DD/YYYY, DD/MM/YYYY, MM-DD-YYYY, M/D/YY, YYYY/MM/DD, 'Nov 5, 2026', etc.
    """
    s = str(raw or "").strip()
    if not s:
        raise ValueError("Empty date")

    # Strip timestamp if present
    if "T" in s and len(s) > 10:
        s = s.split("T")[0].strip()
    elif " " in s and any(ch.isdigit() for ch in s.split(" ")[0]) and ":" in s:
        s = s.split(" ")[0].strip()

    formats = [
        "%Y-%m-%d",
        "%m/%d/%Y",
        "%m/%d/%y",
        "%d/%m/%Y",
        "%d/%m/%y",
        "%Y/%m/%d",
        "%m-%d-%Y",
        "%d-%m-%Y",
        "%b %d, %Y",
        "%B %d, %Y",
        "%d %b %Y",
        "%d %B %Y",
        "%b %d %Y",
    ]
    for fmt in formats:
        try:
            dt = datetime.datetime.strptime(s, fmt).date()
            if dt.year < 100:
                dt = dt.replace(year=dt.year + 2000)
            return dt.isoformat()
        except ValueError:
            continue

    raise ValueError(f"Unrecognized date format: '{raw}'")


def parse_amount_flexible(raw: Any) -> float:
    """
    Parse bank currency strings like '$1,240.50', '(45.20)', '-120.00', '120.00 CR', '45.00 DR'.
    """
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        return round(float(raw), 2)
    s = str(raw).strip()
    if not s or s == "-":
        return 0.0

    is_negative = False
    if s.startswith("(") and s.endswith(")"):
        is_negative = True
        s = s[1:-1].strip()
    upper = s.upper()
    if upper.endswith("DR") or upper.endswith("DEBIT"):
        is_negative = True
        s = re.sub(r"(?i)(DR|DEBIT)$", "", s).strip()
    elif upper.endswith("CR") or upper.endswith("CREDIT"):
        s = re.sub(r"(?i)(CR|CREDIT)$", "", s).strip()

    if s.startswith("-"):
        is_negative = True
        s = s[1:].strip()
    elif s.endswith("-"):
        is_negative = True
        s = s[:-1].strip()

    # Remove currency symbols and thousands separators
    cleaned = re.sub(r"[^0-9.]", "", s)
    if not cleaned:
        return 0.0
    val = round(float(cleaned), 2)
    return -val if is_negative else val


def apply_rules_to_unmatched(conn: sqlite3.Connection, bank_account_id: int | None = None) -> int:
    """
    Match active categorization rules against unmatched bank transactions and populate
    `suggested_account_id`, `matched_rule_id`, and default `payee` (if blank).
    Returns number of transactions matched.
    """
    rules = conn.execute(
        """
        SELECT * FROM categorization_rules
        WHERE is_active = 1
        ORDER BY priority ASC, id ASC
        """
    ).fetchall()

    query = "SELECT * FROM bank_transactions WHERE status = 'unmatched'"
    params: list[Any] = []
    if bank_account_id is not None:
        query += " AND bank_account_id = ?"
        params.append(bank_account_id)

    txs = conn.execute(query, params).fetchall()
    matched_count = 0

    for tx in txs:
        desc_upper = (tx["description"] or "").upper()
        payee_upper = (tx["payee"] or "").upper()
        combined = f"{desc_upper} {payee_upper}".strip()
        amount = float(tx["amount"])
        tx_dir = "inflow" if amount >= 0 else "outflow"

        matched_rule = None
        for rule in rules:
            r_dir = rule["direction"]
            if r_dir in ("inflow", "outflow") and r_dir != tx_dir:
                continue

            m_type = rule["match_type"]
            raw_pattern = rule["pattern"] or ""
            keywords = [k.strip().upper() for k in raw_pattern.split(",") if k.strip()]

            is_hit = False
            if m_type == "contains":
                is_hit = any(k in combined for k in keywords)
            elif m_type == "starts_with":
                is_hit = any(desc_upper.startswith(k) for k in keywords)
            elif m_type == "exact":
                is_hit = any(desc_upper == k for k in keywords)
            elif m_type == "regex":
                try:
                    is_hit = bool(re.search(raw_pattern, tx["description"] or "", re.IGNORECASE))
                except re.error:
                    is_hit = False

            if is_hit:
                matched_rule = rule
                break

        if matched_rule:
            new_payee = tx["payee"] or matched_rule["default_payee"] or ""
            conn.execute(
                """
                UPDATE bank_transactions
                SET suggested_account_id = ?, matched_rule_id = ?, payee = ?
                WHERE id = ?
                """,
                (matched_rule["target_account_id"], matched_rule["id"], new_payee, tx["id"]),
            )
            matched_count += 1

    conn.commit()
    return matched_count


def categorize_bank_transaction(
    conn: sqlite3.Connection,
    tx_id: int,
    account_id: int | None = None,
    payee: str | None = None,
    memo: str | None = None,
    splits: list[dict[str, Any]] | None = None,
) -> int:
    """
    Post a bank feed transaction (either single category or multi-line split) to the General Ledger.
    Handles both Asset (Bank) and Liability (Credit Card) accounts seamlessly:
    - If amount > 0 (Money In / Deposit):
        DEBIT the Bank/Card Account by `amount`
        CREDIT the target Category Account(s) by `amount`
    - If amount < 0 (Money Out / Withdrawal / Charge):
        CREDIT the Bank/Card Account by `abs(amount)`
        DEBIT the target Category Account(s) by `abs(amount)`
    """
    tx = conn.execute("SELECT * FROM bank_transactions WHERE id = ?", (tx_id,)).fetchone()
    if not tx:
        raise ValueError(f"Bank transaction {tx_id} not found.")

    # If already posted, reverse prior journal entry first so re-categorization preserves ledger immutability
    if tx["journal_entry_id"]:
        prior_je = conn.execute(
            "SELECT is_reversed FROM journal_entries WHERE id = ?",
            (tx["journal_entry_id"],),
        ).fetchone()
        if prior_je and not prior_je["is_reversed"]:
            reverse_journal_entry(
                conn,
                je_id=int(tx["journal_entry_id"]),
                reversal_date=str(tx["tx_date"] or datetime.date.today().isoformat()),
                reason=f"Bank feed transaction #{tx_id} re-categorized",
                actor_id="Accountant",
            )

    bank_acc_id = int(tx["bank_account_id"])
    amount = round(float(tx["amount"]), 2)
    abs_amount = round(abs(amount), 2)
    if abs_amount == 0:
        raise ValueError("Cannot post a zero-amount bank transaction.")

    final_payee = (payee if payee is not None else tx["payee"]) or ""
    final_memo = (memo if memo is not None else (tx["memo"] or tx["description"])) or ""
    ref = tx["reference"] or f"BANK-{tx_id}"

    je_lines: list[dict[str, Any]] = []
    # Line 1: The Bank / Credit Card Account itself
    if amount > 0:
        je_lines.append(
            {
                "account_id": bank_acc_id,
                "description": tx["description"],
                "contact_name": final_payee,
                "debit": abs_amount,
                "credit": 0.0,
            }
        )
    else:
        je_lines.append(
            {
                "account_id": bank_acc_id,
                "description": tx["description"],
                "contact_name": final_payee,
                "debit": 0.0,
                "credit": abs_amount,
            }
        )

    # Line 2+: Split lines or single category account
    normalized_splits = []
    if splits and len(splits) > 0:
        split_sum = 0.0
        for sp in splits:
            sp_acc = int(sp["account_id"])
            sp_amt = round(abs(float(sp["amount"])), 2)
            if sp_amt <= 0:
                continue
            sp_desc = str(sp.get("description") or final_memo).strip()
            split_sum = round(split_sum + sp_amt, 2)
            normalized_splits.append({"account_id": sp_acc, "amount": sp_amt, "description": sp_desc})
            if amount > 0:
                je_lines.append(
                    {
                        "account_id": sp_acc,
                        "description": sp_desc,
                        "contact_name": final_payee,
                        "debit": 0.0,
                        "credit": sp_amt,
                    }
                )
            else:
                je_lines.append(
                    {
                        "account_id": sp_acc,
                        "description": sp_desc,
                        "contact_name": final_payee,
                        "debit": sp_amt,
                        "credit": 0.0,
                    }
                )
        if abs(split_sum - abs_amount) > 0.01:
            raise ValueError(
                f"Split amounts (${split_sum:,.2f}) must equal the transaction total (${abs_amount:,.2f})."
            )
    else:
        target_acc = int(account_id or tx["suggested_account_id"] or 0)
        if not target_acc:
            raise ValueError("Please select an account category for this transaction.")
        normalized_splits.append({"account_id": target_acc, "amount": abs_amount, "description": final_memo})
        if amount > 0:
            je_lines.append(
                {
                    "account_id": target_acc,
                    "description": final_memo,
                    "contact_name": final_payee,
                    "debit": 0.0,
                    "credit": abs_amount,
                }
            )
        else:
            je_lines.append(
                {
                    "account_id": target_acc,
                    "description": final_memo,
                    "contact_name": final_payee,
                    "debit": abs_amount,
                    "credit": 0.0,
                }
            )

    je_id = create_journal_entry(
        conn,
        entry_date=tx["tx_date"],
        reference=ref,
        memo=final_memo,
        payee=final_payee,
        source_type="bank_feed",
        source_id=tx_id,
        lines=je_lines,
    )

    conn.execute(
        """
        UPDATE bank_transactions
        SET status = 'categorized',
            payee = ?,
            memo = ?,
            journal_entry_id = ?,
            splits_json = ?
        WHERE id = ?
        """,
        (final_payee, final_memo, je_id, json.dumps(normalized_splits), tx_id),
    )
    record_audit_log(
        conn,
        action="UPDATE",
        entity_type="bank_transaction",
        entity_id=tx_id,
        before_json={"status": tx["status"], "journal_entry_id": tx["journal_entry_id"]},
        after_json={"status": "categorized", "journal_entry_id": je_id, "payee": final_payee, "memo": final_memo},
        reason="Categorized bank transaction to General Ledger",
        commit=False,
    )
    conn.commit()
    return je_id


def _assert_bank_tx_unreconciled(conn: sqlite3.Connection, tx: sqlite3.Row, action_verb: str = "modifying") -> None:
    """
    Blocks undo/delete/exclude on a bank transaction whose journal entry or any of its lines
    (including split lines) has been marked reconciled.
    """
    je_id = tx["journal_entry_id"]
    if not je_id:
        return
    je = conn.execute(
        "SELECT is_reconciled, entry_date FROM journal_entries WHERE id = ?",
        (int(je_id),),
    ).fetchone()
    if je and int(je["is_reconciled"] or 0) == 1:
        raise ValueError(f"Unreconcile this transaction before {action_verb}.")
    rec_line = conn.execute(
        "SELECT 1 FROM journal_lines WHERE journal_entry_id = ? AND reconciled = 1 LIMIT 1",
        (int(je_id),),
    ).fetchone()
    if rec_line:
        raise ValueError(f"Unreconcile this transaction before {action_verb}.")


def uncategorize_bank_transaction(
    conn: sqlite3.Connection,
    tx_id: int,
    action_verb: str = "undoing",
    commit: bool = True,
) -> None:
    """
    Atomically reverses the posted journal entry (including all split lines) for a bank feed
    transaction and resets the bank transaction back to `unmatched`.
    Rejects reconciled or period-locked transactions with a clear ValueError.
    """
    tx = conn.execute("SELECT * FROM bank_transactions WHERE id = ?", (int(tx_id),)).fetchone()
    if not tx:
        raise ValueError(f"Bank transaction #{tx_id} not found.")

    _assert_bank_tx_unreconciled(conn, tx, action_verb=action_verb)
    tx_date = str(tx["tx_date"] or datetime.date.today().isoformat())
    assert_period_unlocked(tx_date)

    try:
        if tx["journal_entry_id"]:
            prior_je = conn.execute(
                "SELECT id, is_reversed, entry_date FROM journal_entries WHERE id = ?",
                (int(tx["journal_entry_id"]),),
            ).fetchone()
            if prior_je:
                assert_period_unlocked(str(prior_je["entry_date"]))
                if not prior_je["is_reversed"]:
                    reverse_journal_entry(
                        conn,
                        je_id=int(tx["journal_entry_id"]),
                        reversal_date=tx_date,
                        reason=f"Bank feed transaction #{tx_id} {action_verb}",
                        actor_id="Accountant",
                        commit=False,
                    )
        conn.execute(
            """
            UPDATE bank_transactions
            SET status = 'unmatched', journal_entry_id = NULL, splits_json = '[]'
            WHERE id = ?
            """,
            (int(tx_id),),
        )
        if commit:
            conn.commit()
    except Exception:
        conn.rollback()
        raise


def delete_bank_transaction(conn: sqlite3.Connection, tx_id: int) -> None:
    """
    Atomically unlinks/reverses any associated posted journal entry (including split lines)
    and deletes the bank feed row in a single SQLite transaction.
    Rejects reconciled or period-locked transactions with a clear ValueError.
    """
    try:
        uncategorize_bank_transaction(conn, tx_id, action_verb="deleting", commit=False)
        conn.execute("DELETE FROM bank_transactions WHERE id = ?", (int(tx_id),))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


# ==============================================================================
# Invoices (AR) & Bills (AP)
# ==============================================================================

def _get_system_account_id(conn: sqlite3.Connection, code: str, fallback_subtype: str) -> int:
    row = conn.execute("SELECT id FROM accounts WHERE code = ?", (code,)).fetchone()
    if row:
        return int(row["id"])
    row2 = conn.execute("SELECT id FROM accounts WHERE subtype = ? LIMIT 1", (fallback_subtype,)).fetchone()
    if row2:
        return int(row2["id"])
    raise ValueError(f"Required account ({code} / {fallback_subtype}) not found.")


def create_invoice(
    conn: sqlite3.Connection,
    invoice_number: str,
    customer_name: str,
    issue_date: str,
    due_date: str,
    items: list[dict[str, Any]],
    customer_email: str = "",
    notes: str = "",
    tax_amount: float = 0.0,
    currency: str = "ZMW",
    fx_rate: float = 1.0,
) -> int:
    _ensure_extra_tables(conn)
    ar_acc_id = _get_system_account_id(conn, "1100", "Accounts Receivable")
    tax_acc_id = _get_system_account_id(conn, "2200", "Current Liability")
    vat_std_rate = statutory.get_rate("VAT", "standard_rate", issue_date, default=0.16)
    eff_curr = str(currency or "ZMW").strip().upper() or "ZMW"
    eff_fx = float(fx_rate or 1.0)
    if eff_fx <= 0:
        raise ValueError("FX rate must be greater than zero.")

    subtotal = 0.0
    computed_tax = 0.0
    foreign_subtotal = 0.0
    foreign_tax = 0.0
    cleaned_items = []
    je_lines: list[dict[str, Any]] = []

    for it in items:
        qty = float(it.get("quantity") or 1.0)
        price = float(it.get("unit_price") or it.get("amount") or 0.0)
        raw_line_total = round(qty * price, 2)
        if raw_line_total <= 0:
            continue
        line_total = round(raw_line_total * eff_fx, 2)
        rev_acc_id = int(it["account_id"])
        desc = str(it.get("description") or "Services Rendered").strip()
        tax_code = str(it.get("tax_code") or "OUT_OF_SCOPE").strip().upper()
        raw_line_tax = round(raw_line_total * vat_std_rate, 2) if tax_code == "VAT_STANDARD" else 0.0
        line_tax = round(raw_line_tax * eff_fx, 2)
        subtotal = round(subtotal + line_total, 2)
        computed_tax = round(computed_tax + line_tax, 2)
        foreign_subtotal = round(foreign_subtotal + raw_line_total, 2)
        foreign_tax = round(foreign_tax + raw_line_tax, 2)
        cleaned_items.append(
            {
                "description": desc,
                "quantity": qty,
                "unit_price": price,
                "amount": line_total,
                "foreign_amount": raw_line_total if abs(eff_fx - 1.0) > 1e-6 else 0.0,
                "account_id": rev_acc_id,
                "tax_code": tax_code,
                "tax_amount": line_tax,
            }
        )
        je_lines.append(
            {
                "account_id": rev_acc_id,
                "description": f"{invoice_number} - {desc}" + (f" ({eff_curr} {raw_line_total:,.2f} @ {eff_fx})" if abs(eff_fx - 1.0) > 1e-6 else ""),
                "contact_name": customer_name,
                "debit": 0.0,
                "credit": line_total,
            }
        )

    tax_val = round(computed_tax if computed_tax > 0 else float(tax_amount or 0.0) * eff_fx, 2)
    if tax_val > 0:
        je_lines.append(
            {
                "account_id": tax_acc_id,
                "description": f"{invoice_number} - Output VAT ({round(vat_std_rate * 100, 1)}%)",
                "contact_name": customer_name,
                "debit": 0.0,
                "credit": tax_val,
            }
        )

    total = round(subtotal + tax_val, 2)
    foreign_total = round(foreign_subtotal + foreign_tax, 2) if abs(eff_fx - 1.0) > 1e-6 else 0.0
    if total <= 0:
        raise ValueError("Invoice total must be greater than zero.")

    # Debit Accounts Receivable
    je_lines.insert(
        0,
        {
            "account_id": ar_acc_id,
            "description": f"Invoice {invoice_number} - {customer_name}",
            "contact_name": customer_name,
            "debit": total,
            "credit": 0.0,
        },
    )

    cur = conn.execute(
        """
        INSERT INTO invoices
        (invoice_number, customer_name, customer_email, issue_date, due_date, status, subtotal, tax_amount, total, amount_paid, notes, items_json, currency, fx_rate, foreign_total)
        VALUES (?, ?, ?, ?, ?, 'sent', ?, ?, ?, 0.0, ?, ?, ?, ?, ?)
        """,
        (
            invoice_number.strip(),
            customer_name.strip(),
            customer_email.strip(),
            issue_date,
            due_date,
            subtotal,
            tax_val,
            total,
            notes.strip(),
            json.dumps(cleaned_items),
            eff_curr,
            eff_fx,
            foreign_total,
        ),
    )
    inv_id = int(cur.lastrowid)

    je_id = create_journal_entry(
        conn,
        entry_date=issue_date,
        reference=invoice_number.strip(),
        memo=f"Invoice {invoice_number} to {customer_name}",
        payee=customer_name,
        source_type="invoice",
        source_id=inv_id,
        lines=je_lines,
    )
    conn.execute("UPDATE invoices SET journal_entry_id = ? WHERE id = ?", (je_id, inv_id))
    record_audit_log(
        conn,
        action="CREATE",
        entity_type="invoice",
        entity_id=inv_id,
        before_json=None,
        after_json={
            "invoice_number": invoice_number.strip(),
            "customer_name": customer_name.strip(),
            "subtotal": subtotal,
            "tax_amount": tax_val,
            "total": total,
            "journal_entry_id": je_id,
        },
        reason=f"Created invoice {invoice_number.strip()}",
        commit=False,
    )
    conn.commit()
    return inv_id


def record_invoice_payment(
    conn: sqlite3.Connection,
    invoice_id: int,
    payment_date: str,
    deposit_account_id: int,
    wht_withheld: float = 0.0,
    wht_certificate_no: str = "",
    cash_received: float | None = None,
    payment_fx_rate: float | None = None,
) -> int:
    _ensure_extra_tables(conn)
    inv = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
    if not inv:
        raise ValueError("Invoice not found.")
    if inv["status"] == "paid":
        raise ValueError("Invoice is already marked as paid.")
    if inv["status"] == "void":
        raise ValueError("Cannot record payment on a void / reversed invoice.")

    ar_acc_id = _get_system_account_id(conn, "1100", "Accounts Receivable")
    unearned_acc_id = _get_system_account_id(conn, "2500", "Current Liability")
    stat_accs = _ensure_statutory_payroll_accounts(conn)
    wht_rec_acc_id = stat_accs["1360"]
    fx_gain_acc_id = stat_accs["4850"]
    fx_loss_acc_id = stat_accs["6950"]

    inv_dict = dict(inv)
    open_ar = round(max(0.0, float(inv_dict["total"]) - float(inv_dict.get("amount_paid") or 0.0)), 2)
    if open_ar <= 0:
        raise ValueError("Invoice has no remaining open balance.")

    wht_val = round(max(0.0, float(wht_withheld or 0.0)), 2)
    if wht_val > open_ar:
        raise ValueError("WHT withheld cannot exceed the open invoice balance.")

    # IAS 21 Realized FX Gain / Loss when settling a foreign-currency invoice at a new spot rate
    foreign_total = float(inv_dict.get("foreign_total") or 0.0)
    orig_fx = float(inv_dict.get("fx_rate") or 1.0)
    settled_home = open_ar
    fx_diff = 0.0
    if foreign_total > 0 and payment_fx_rate is not None and float(payment_fx_rate) > 0:
        # Proportion of foreign_total still open
        open_ratio = open_ar / float(inv_dict["total"]) if float(inv_dict["total"]) > 0 else 1.0
        open_foreign = round(foreign_total * open_ratio, 2)
        settled_home = round(open_foreign * float(payment_fx_rate), 2)
        fx_diff = round(settled_home - open_ar, 2)

    expected_cash = round(settled_home - wht_val, 2)
    actual_cash = round(float(cash_received), 2) if cash_received is not None and float(cash_received) > 0 else expected_cash
    overpayment = round(max(0.0, actual_cash - expected_cash), 2)

    je_lines: list[dict[str, Any]] = []
    if actual_cash > 0:
        je_lines.append(
            {
                "account_id": deposit_account_id,
                "description": f"Payment for {inv['invoice_number']}",
                "contact_name": inv["customer_name"],
                "debit": actual_cash,
                "credit": 0.0,
            }
        )
    if wht_val > 0:
        je_lines.append(
            {
                "account_id": wht_rec_acc_id,
                "description": f"WHT Receivable on {inv['invoice_number']}" + (f" (Cert {wht_certificate_no.strip()})" if wht_certificate_no.strip() else ""),
                "contact_name": inv["customer_name"],
                "debit": wht_val,
                "credit": 0.0,
            }
        )
    if fx_diff < 0:
        je_lines.append(
            {
                "account_id": fx_loss_acc_id,
                "description": f"Realized FX Loss (IAS 21) on {inv['invoice_number']}",
                "contact_name": inv["customer_name"],
                "debit": abs(fx_diff),
                "credit": 0.0,
            }
        )

    # Credit AR for the booked open AR amount
    je_lines.append(
        {
            "account_id": ar_acc_id,
            "description": f"Payment for {inv['invoice_number']}",
            "contact_name": inv["customer_name"],
            "debit": 0.0,
            "credit": open_ar,
        }
    )
    if fx_diff > 0:
        je_lines.append(
            {
                "account_id": fx_gain_acc_id,
                "description": f"Realized FX Gain (IAS 21) on {inv['invoice_number']}",
                "contact_name": inv["customer_name"],
                "debit": 0.0,
                "credit": fx_diff,
            }
        )
    if overpayment > 0:
        je_lines.append(
            {
                "account_id": unearned_acc_id,
                "description": f"Customer overpayment credit on {inv['invoice_number']}",
                "contact_name": inv["customer_name"],
                "debit": 0.0,
                "credit": overpayment,
            }
        )

    je_id = create_journal_entry(
        conn,
        entry_date=payment_date,
        reference=f"PMT-{inv['invoice_number']}",
        memo=f"Payment received for {inv['invoice_number']} ({inv['customer_name']})" + (f" [WHT K{wht_val:,.2f}]" if wht_val > 0 else ""),
        payee=inv["customer_name"],
        source_type="invoice_payment",
        source_id=invoice_id,
        lines=je_lines,
        commit=False,
    )
    conn.execute(
        """
        UPDATE invoices
        SET status = 'paid', amount_paid = total, paid_date = ?, deposit_account_id = ?, payment_journal_entry_id = ?
        WHERE id = ?
        """,
        (payment_date, deposit_account_id, je_id, invoice_id),
    )

    if wht_val > 0:
        conn.execute(
            """
            INSERT INTO wht_receivable_certificates
                (invoice_id, customer_name, payment_date, gross_invoice_amount, wht_amount, certificate_number, journal_entry_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (invoice_id, inv["customer_name"], payment_date, open_ar, wht_val, str(wht_certificate_no or "").strip(), je_id),
        )

    if overpayment > 0:
        conn.execute(
            """
            INSERT INTO customer_credits
                (credit_number, credit_type, customer_name, issue_date, original_invoice_id, amount, amount_applied, balance_remaining, status, reason, journal_entry_id)
            VALUES (?, 'overpayment', ?, ?, ?, ?, 0.0, ?, 'open', ?, ?)
            """,
            (
                f"OVP-{inv['invoice_number']}",
                inv["customer_name"],
                payment_date,
                invoice_id,
                overpayment,
                overpayment,
                f"Overpayment received on invoice {inv['invoice_number']}",
                je_id,
            ),
        )

    record_audit_log(
        conn,
        action="UPDATE",
        entity_type="invoice",
        entity_id=invoice_id,
        before_json={"status": inv["status"], "amount_paid": float(inv["amount_paid"] or 0.0)},
        after_json={
            "status": "paid",
            "amount_paid": float(inv["total"]),
            "paid_date": payment_date,
            "wht_withheld": wht_val,
            "overpayment": overpayment,
            "realized_fx_diff": fx_diff,
            "payment_journal_entry_id": je_id,
        },
        reason=f"Recorded payment for invoice {inv['invoice_number']}",
        commit=False,
    )
    conn.commit()
    return je_id


def create_bill(
    conn: sqlite3.Connection,
    bill_number: str,
    vendor_name: str,
    issue_date: str,
    due_date: str,
    items: list[dict[str, Any]],
    notes: str = "",
    vendor_tpin: str = "",
    currency: str = "ZMW",
    fx_rate: float = 1.0,
) -> int:
    _ensure_extra_tables(conn)
    ap_acc_id = _get_system_account_id(conn, "2000", "Accounts Payable")
    vat_acc_id = _get_system_account_id(conn, "2200", "Current Liability")
    stat_accs = _ensure_statutory_payroll_accounts(conn)
    wht_acc_id = stat_accs["2250"]
    eff_curr = str(currency or "ZMW").strip().upper() or "ZMW"
    eff_fx = float(fx_rate or 1.0)
    if eff_fx <= 0:
        raise ValueError("FX rate must be greater than zero.")

    vat_std_rate = statutory.get_rate("VAT", "standard_rate", issue_date, default=0.16)
    wht_param_by_cat = {c[0]: c[2] for c in statutory.WHT_CATEGORIES}

    subtotal = 0.0
    input_vat_total = 0.0
    wht_total = 0.0
    foreign_subtotal = 0.0
    foreign_vat = 0.0
    foreign_wht = 0.0
    cleaned_items = []
    je_lines: list[dict[str, Any]] = []

    for it in items:
        raw_amt = round(float(it.get("amount") or 0.0), 2)
        if raw_amt <= 0:
            continue
        amt = round(raw_amt * eff_fx, 2)
        exp_acc_id = int(it["account_id"])
        desc = str(it.get("description") or "Vendor Bill").strip()
        tax_code = str(it.get("tax_code") or "OUT_OF_SCOPE").strip().upper()
        wht_cat = str(it.get("wht_category") or "").strip()

        raw_vat = round(raw_amt * vat_std_rate, 2) if tax_code == "VAT_STANDARD" else 0.0
        line_vat = round(raw_vat * eff_fx, 2)
        raw_wht = 0.0
        line_wht = 0.0
        line_wht_rate = 0.0
        if wht_cat and wht_cat in wht_param_by_cat:
            line_wht_rate = statutory.get_rate("WHT", wht_param_by_cat[wht_cat], issue_date, default=0.0)
            raw_wht = round(raw_amt * line_wht_rate, 2)
            line_wht = round(raw_wht * eff_fx, 2)

        subtotal = round(subtotal + amt, 2)
        input_vat_total = round(input_vat_total + line_vat, 2)
        wht_total = round(wht_total + line_wht, 2)
        foreign_subtotal = round(foreign_subtotal + raw_amt, 2)
        foreign_vat = round(foreign_vat + raw_vat, 2)
        foreign_wht = round(foreign_wht + raw_wht, 2)

        cleaned_items.append(
            {
                "description": desc,
                "amount": amt,
                "foreign_amount": raw_amt if abs(eff_fx - 1.0) > 1e-6 else 0.0,
                "account_id": exp_acc_id,
                "tax_code": tax_code,
                "tax_amount": line_vat,
                "wht_category": wht_cat,
                "wht_rate_pct": round(line_wht_rate * 100, 2),
                "wht_amount": line_wht,
            }
        )
        je_lines.append(
            {
                "account_id": exp_acc_id,
                "description": f"{bill_number} - {desc}" + (f" ({eff_curr} {raw_amt:,.2f} @ {eff_fx})" if abs(eff_fx - 1.0) > 1e-6 else ""),
                "contact_name": vendor_name,
                "debit": amt,
                "credit": 0.0,
            }
        )

    if subtotal <= 0:
        raise ValueError("Bill total must be greater than zero.")

    if input_vat_total > 0:
        je_lines.append(
            {
                "account_id": vat_acc_id,
                "description": f"{bill_number} - Input VAT ({round(vat_std_rate * 100, 1)}%)",
                "contact_name": vendor_name,
                "debit": input_vat_total,
                "credit": 0.0,
            }
        )

    if wht_total > 0:
        je_lines.append(
            {
                "account_id": wht_acc_id,
                "description": f"{bill_number} - ZRA Withholding Tax deducted ({vendor_name})",
                "contact_name": vendor_name,
                "debit": 0.0,
                "credit": wht_total,
            }
        )

    net_ap = round(subtotal + input_vat_total - wht_total, 2)
    foreign_total = round(foreign_subtotal + foreign_vat - foreign_wht, 2) if abs(eff_fx - 1.0) > 1e-6 else 0.0
    if net_ap < 0:
        raise ValueError("WHT deduction cannot exceed gross bill amount.")

    if net_ap > 0:
        je_lines.append(
            {
                "account_id": ap_acc_id,
                "description": f"Bill {bill_number} - {vendor_name}" + (" (net of WHT)" if wht_total > 0 else ""),
                "contact_name": vendor_name,
                "debit": 0.0,
                "credit": net_ap,
            }
        )

    cur = conn.execute(
        """
        INSERT INTO bills
        (bill_number, vendor_name, vendor_tpin, issue_date, due_date, status, subtotal, tax_amount, wht_amount, total, amount_paid, notes, items_json, currency, fx_rate, foreign_total)
        VALUES (?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, 0.0, ?, ?, ?, ?, ?)
        """,
        (
            bill_number.strip(),
            vendor_name.strip(),
            vendor_tpin.strip(),
            issue_date,
            due_date,
            subtotal,
            input_vat_total,
            wht_total,
            net_ap,
            notes.strip(),
            json.dumps(cleaned_items),
            eff_curr,
            eff_fx,
            foreign_total,
        ),
    )
    bill_id = int(cur.lastrowid)

    je_id = create_journal_entry(
        conn,
        entry_date=issue_date,
        reference=bill_number.strip(),
        memo=f"Bill {bill_number} from {vendor_name}" + (f" (WHT K{wht_total:,.2f})" if wht_total > 0 else ""),
        payee=vendor_name,
        source_type="bill",
        source_id=bill_id,
        lines=je_lines,
    )
    conn.execute("UPDATE bills SET journal_entry_id = ? WHERE id = ?", (je_id, bill_id))
    record_audit_log(
        conn,
        action="CREATE",
        entity_type="bill",
        entity_id=bill_id,
        before_json=None,
        after_json={
            "bill_number": bill_number.strip(),
            "vendor_name": vendor_name.strip(),
            "vendor_tpin": vendor_tpin.strip(),
            "subtotal": subtotal,
            "tax_amount": input_vat_total,
            "wht_amount": wht_total,
            "total": net_ap,
            "journal_entry_id": je_id,
        },
        reason=f"Recorded vendor bill {bill_number.strip()}",
        commit=False,
    )
    conn.commit()
    return bill_id


def record_bill_payment(
    conn: sqlite3.Connection,
    bill_id: int,
    payment_date: str,
    payment_account_id: int,
    payment_fx_rate: float | None = None,
) -> int:
    _ensure_extra_tables(conn)
    bill = conn.execute("SELECT * FROM bills WHERE id = ?", (bill_id,)).fetchone()
    if not bill:
        raise ValueError("Bill not found.")
    if bill["status"] == "paid":
        raise ValueError("Bill is already paid.")
    if bill["status"] == "void":
        raise ValueError("Cannot record payment on a void / reversed bill.")

    ap_acc_id = _get_system_account_id(conn, "2000", "Accounts Payable")
    stat_accs = _ensure_statutory_payroll_accounts(conn)
    fx_gain_acc_id = stat_accs["4850"]
    fx_loss_acc_id = stat_accs["6950"]

    bill_dict = dict(bill)
    open_ap = round(max(0.0, float(bill_dict["total"]) - float(bill_dict.get("amount_paid") or 0.0)), 2)
    foreign_total = float(bill_dict.get("foreign_total") or 0.0)
    cash_paid = open_ap
    fx_diff = 0.0  # positive = FX gain (paid less home currency than booked AP)
    if foreign_total > 0 and payment_fx_rate is not None and float(payment_fx_rate) > 0:
        ratio = open_ap / float(bill_dict["total"]) if float(bill_dict["total"]) > 0 else 1.0
        open_foreign = round(foreign_total * ratio, 2)
        cash_paid = round(open_foreign * float(payment_fx_rate), 2)
        fx_diff = round(open_ap - cash_paid, 2)

    je_lines: list[dict[str, Any]] = [
        {
            "account_id": ap_acc_id,
            "description": f"Payment for Bill {bill['bill_number']}",
            "contact_name": bill["vendor_name"],
            "debit": open_ap,
            "credit": 0.0,
        },
        {
            "account_id": payment_account_id,
            "description": f"Payment for Bill {bill['bill_number']}",
            "contact_name": bill["vendor_name"],
            "debit": 0.0,
            "credit": cash_paid,
        },
    ]
    if fx_diff > 0:
        je_lines.append(
            {
                "account_id": fx_gain_acc_id,
                "description": f"Realized FX Gain (IAS 21) on Bill {bill['bill_number']}",
                "contact_name": bill["vendor_name"],
                "debit": 0.0,
                "credit": fx_diff,
            }
        )
    elif fx_diff < 0:
        je_lines.append(
            {
                "account_id": fx_loss_acc_id,
                "description": f"Realized FX Loss (IAS 21) on Bill {bill['bill_number']}",
                "contact_name": bill["vendor_name"],
                "debit": abs(fx_diff),
                "credit": 0.0,
            }
        )

    je_id = create_journal_entry(
        conn,
        entry_date=payment_date,
        reference=f"BP-{bill['bill_number']}",
        memo=f"Bill payment for {bill['bill_number']} ({bill['vendor_name']})",
        payee=bill["vendor_name"],
        source_type="bill_payment",
        source_id=bill_id,
        lines=je_lines,
        commit=False,
    )
    conn.execute(
        """
        UPDATE bills
        SET status = 'paid', amount_paid = total, paid_date = ?, payment_account_id = ?, payment_journal_entry_id = ?
        WHERE id = ?
        """,
        (payment_date, payment_account_id, je_id, bill_id),
    )
    record_audit_log(
        conn,
        action="UPDATE",
        entity_type="bill",
        entity_id=bill_id,
        before_json={"status": bill["status"], "amount_paid": float(bill["amount_paid"] or 0.0)},
        after_json={"status": "paid", "amount_paid": float(bill["total"]), "paid_date": payment_date, "realized_fx_diff": fx_diff, "payment_journal_entry_id": je_id},
        reason=f"Recorded payment for bill {bill['bill_number']}",
        commit=False,
    )
    conn.commit()
    return je_id




# ==============================================================================
# Bank Reconciliation & Period Lock
# ==============================================================================

def get_reconciliation_workspace(
    conn: sqlite3.Connection,
    bank_account_id: int | None = None,
    statement_date: str | None = None,
) -> dict[str, Any]:
    _ensure_extra_tables(conn)
    stmt_date = statement_date or datetime.date.today().isoformat()

    bank_accounts_raw = conn.execute(
        """
        SELECT
            a.id, a.code, a.name, a.type, a.subtype,
            COALESCE(SUM(jl.debit), 0.0) AS dr,
            COALESCE(SUM(jl.credit), 0.0) AS cr
        FROM accounts a
        LEFT JOIN journal_lines jl ON jl.account_id = a.id
        WHERE a.subtype IN ('Bank', 'Credit Card') AND a.is_active = 1
        GROUP BY a.id
        ORDER BY a.code ASC
        """
    ).fetchall()

    bank_accounts = []
    for b in bank_accounts_raw:
        bal = _normal_balance(b["type"], float(b["dr"]), float(b["cr"]))
        bank_accounts.append(
            {
                "id": b["id"],
                "code": b["code"],
                "name": b["name"],
                "type": b["type"],
                "subtype": b["subtype"],
                "ledger_balance": bal,
            }
        )

    selected_id = bank_account_id or (bank_accounts[0]["id"] if bank_accounts else None)
    selected_acc = next((b for b in bank_accounts if b["id"] == selected_id), None)

    if not selected_acc:
        return {
            "bank_accounts": [],
            "selected_account": None,
            "statement_date": stmt_date,
            "beginning_balance": 0.0,
            "ledger_balance": 0.0,
            "unreconciled_lines": [],
            "history": [],
            "closing_date": get_active_closing_date(),
        }

    # Beginning balance = sum of already-reconciled lines on this account
    rec_row = conn.execute(
        """
        SELECT
            COALESCE(SUM(jl.debit), 0.0) AS dr,
            COALESCE(SUM(jl.credit), 0.0) AS cr
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.journal_entry_id
        WHERE jl.account_id = ? AND jl.reconciled = 1
        """,
        (selected_id,),
    ).fetchone()
    beginning_balance = _normal_balance(
        selected_acc["type"], float(rec_row["dr"]), float(rec_row["cr"])
    )

    # Unreconciled lines on or before statement_date
    lines_raw = conn.execute(
        """
        SELECT
            jl.id AS line_id,
            jl.journal_entry_id,
            je.entry_date,
            je.reference,
            je.payee,
            je.memo,
            jl.description,
            jl.debit,
            jl.credit,
            jl.reconciled
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.journal_entry_id
        WHERE jl.account_id = ? AND jl.reconciled = 0 AND je.entry_date <= ?
        ORDER BY je.entry_date ASC, je.id ASC
        """,
        (selected_id, stmt_date),
    ).fetchall()

    is_asset = selected_acc["type"] == "Asset"
    unreconciled_lines = []
    for r in lines_raw:
        dr = float(r["debit"] or 0.0)
        cr = float(r["credit"] or 0.0)
        # For a Bank (Asset): Debit = Deposit (+), Credit = Payment (-)
        # For a Credit Card (Liability): Credit = Charge (-), Debit = Payment (+)
        deposit = dr if is_asset else cr
        payment = cr if is_asset else dr
        signed = round(dr - cr, 2) if is_asset else round(cr - dr, 2)
        unreconciled_lines.append(
            {
                "line_id": r["line_id"],
                "journal_entry_id": r["journal_entry_id"],
                "entry_date": r["entry_date"],
                "reference": r["reference"] or f"JE-{r['journal_entry_id']}",
                "payee": r["payee"] or "—",
                "memo": r["description"] or r["memo"] or "",
                "deposit": round(deposit, 2),
                "payment": round(payment, 2),
                "signed_amount": signed,
            }
        )

    history_rows = conn.execute(
        """
        SELECT id, statement_date, beginning_balance, ending_balance,
               cleared_deposits, cleared_payments, cleared_count, created_at
        FROM bank_reconciliations
        WHERE bank_account_id = ?
        ORDER BY statement_date DESC, id DESC
        LIMIT 12
        """,
        (selected_id,),
    ).fetchall()

    return {
        "bank_accounts": bank_accounts,
        "selected_account": selected_acc,
        "statement_date": stmt_date,
        "beginning_balance": beginning_balance,
        "ledger_balance": selected_acc["ledger_balance"],
        "unreconciled_lines": unreconciled_lines,
        "history": [dict(h) for h in history_rows],
        "closing_date": get_active_closing_date(),
    }


def complete_bank_reconciliation(
    conn: sqlite3.Connection,
    bank_account_id: int,
    statement_date: str,
    ending_balance: float,
    line_ids: list[int],
) -> dict[str, Any]:
    _ensure_extra_tables(conn)
    clean_ids = [int(x) for x in (line_ids or []) if x]
    if not clean_ids:
        raise ValueError("Please check at least one cleared transaction to reconcile.")

    ws = get_reconciliation_workspace(conn, bank_account_id, statement_date)
    selected_acc = ws["selected_account"]
    if not selected_acc:
        raise ValueError("Bank account not found.")

    beginning_balance = float(ws["beginning_balance"] or 0.0)
    is_asset = selected_acc["type"] == "Asset"

    placeholders = ",".join("?" for _ in clean_ids)
    rows = conn.execute(
        f"""
        SELECT id, journal_entry_id, debit, credit
        FROM journal_lines
        WHERE account_id = ? AND reconciled = 0 AND id IN ({placeholders})
        """,
        [bank_account_id, *clean_ids],
    ).fetchall()

    if not rows:
        raise ValueError("No matching unreconciled transactions found.")

    cleared_deposits = 0.0
    cleared_payments = 0.0
    je_ids = set()
    for r in rows:
        dr = float(r["debit"] or 0.0)
        cr = float(r["credit"] or 0.0)
        je_ids.add(int(r["journal_entry_id"]))
        if is_asset:
            cleared_deposits += dr
            cleared_payments += cr
        else:
            cleared_deposits += cr
            cleared_payments += dr

    cleared_deposits = round(cleared_deposits, 2)
    cleared_payments = round(cleared_payments, 2)
    calculated_ending = round(beginning_balance + cleared_deposits - cleared_payments, 2)
    target_ending = round(float(ending_balance), 2)
    diff = round(target_ending - calculated_ending, 2)

    if abs(diff) > 0.01:
        raise ValueError(
            f"Cannot finish reconciliation while Difference is {diff:,.2f}. Statement Ending Balance ({target_ending:,.2f}) must match Cleared Balance ({calculated_ending:,.2f})."
        )

    conn.execute(
        f"UPDATE journal_lines SET reconciled = 1 WHERE id IN ({placeholders})",
        clean_ids,
    )
    if je_ids:
        je_ph = ",".join("?" for _ in je_ids)
        conn.execute(
            f"UPDATE journal_entries SET is_reconciled = 1 WHERE id IN ({je_ph})",
            list(je_ids),
        )

    cur = conn.execute(
        """
        INSERT INTO bank_reconciliations
            (bank_account_id, statement_date, beginning_balance, ending_balance, cleared_deposits, cleared_payments, cleared_count, line_ids_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            bank_account_id,
            statement_date,
            beginning_balance,
            target_ending,
            cleared_deposits,
            cleared_payments,
            len(rows),
            json.dumps(clean_ids),
        ),
    )
    conn.commit()
    return {
        "reconciliation_id": int(cur.lastrowid),
        "cleared_count": len(rows),
        "ending_balance": target_ending,
    }




# ==============================================================================
# ZRA Tax Summary (VAT 16%, Turnover Tax 5%, WHT 15%) & Zambian Payroll (PAYE, NAPSA, NHIMA, SDL)
# ==============================================================================

def get_zra_tax_summary(
    conn: sqlite3.Connection,
    start_date: str,
    end_date: str,
    firm_db_path: Path | str | None = None,
) -> dict[str, Any]:
    """
    Computes effective-dated ZRA VAT, Turnover Tax (respecting per-client eligible_for_tot),
    and Withholding Tax (using wht_account_mappings + category-specific firm statutory rates)
    as of `end_date` — NEVER today's date.
    """
    _ensure_extra_tables(conn)
    pnl = get_income_statement(conn, start_date, end_date)
    gross_revenue = round(float(pnl["total_revenue"]), 2)
    total_cogs = round(float(pnl["total_cogs"]), 2)

    # Fetch effective statutory parameters from firm-level statutory_rates as of period end_date
    vat_rate = statutory.get_rate("VAT", "standard_rate", end_date, firm_db_path=firm_db_path)
    vat_reg_threshold = statutory.get_rate("VAT", "registration_threshold", end_date, firm_db_path=firm_db_path)
    vat_due_day = int(statutory.get_rate("VAT", "filing_due_day", end_date, firm_db_path=firm_db_path))

    tot_rate_row = statutory.get_rate_row("TOT", "rate", end_date, firm_db_path=firm_db_path)
    tot_thresh_row = statutory.get_rate_row("TOT", "annual_threshold", end_date, firm_db_path=firm_db_path)
    tot_rate = float(tot_rate_row["value"]) if tot_rate_row else statutory.get_rate("TOT", "rate", end_date, firm_db_path=firm_db_path)
    tot_threshold = float(tot_thresh_row["value"]) if tot_thresh_row else statutory.get_rate("TOT", "annual_threshold", end_date, firm_db_path=firm_db_path)
    tot_due_day = int(statutory.get_rate("TOT", "filing_due_day", end_date, firm_db_path=firm_db_path))

    wht_due_day = int(statutory.get_rate("WHT", "filing_due_day", end_date, firm_db_path=firm_db_path))
    wht_rates_by_cat: dict[str, dict[str, Any]] = {}
    for cat_code, cat_label, param_name in statutory.WHT_CATEGORIES:
        r_row = statutory.get_rate_row("WHT", param_name, end_date, firm_db_path=firm_db_path)
        wht_rates_by_cat[cat_code] = {
            "label": cat_label,
            "rate": float(r_row["value"]) if r_row else 0.0,
            "status": r_row["status"] if r_row else "active",
            "source_note": r_row["source_note"] if r_row else "",
        }

    # Fetch client tax profile flags & per-client WHT account mappings
    profile = get_client_tax_profile(conn)
    industry = str(profile.get("industry") or "Professional Services")
    entity_type = str(profile.get("entity_type") or "Limited Company")
    is_wht_agent = bool(profile.get("is_appointed_rent_wht_agent"))
    eligible_for_tot = bool(profile.get("eligible_for_tot"))

    mappings_rows = get_wht_account_mappings(conn)
    wht_map_by_acc_id = {int(m["account_id"]): m["wht_category"] for m in mappings_rows}

    vatable_expenses = 0.0
    wht_qualifying_expenses = 0.0
    wht_breakdown = []
    unwithheld_rent_expenses = 0.0

    # Combine operating expenses and COGS for WHT mapping evaluation; operating expenses for Input VAT
    all_expense_rows = list(pnl["operating_expenses"]) + list(pnl.get("cogs", []))
    seen_wht_ids: set[int] = set()

    for exp in pnl["operating_expenses"]:
        name_l = exp["name"].lower()
        amt = float(exp["amount"] or 0.0)
        # Exclude salaries, payroll, depreciation, bank charges, taxes from Input VAT base
        if not any(
            kw in name_l
            for kw in ("salary", "salaries", "wages", "napsa", "nhima", "paye", "sdl", "skills development", "depreciation", "bank charge", "interest", "tax")
        ):
            vatable_expenses += amt

    for exp in all_expense_rows:
        acc_id = int(exp["account_id"])
        if acc_id in seen_wht_ids:
            continue
        seen_wht_ids.add(acc_id)
        amt = float(exp["amount"] or 0.0)
        if amt <= 0:
            continue

        cat = wht_map_by_acc_id.get(acc_id)
        if not cat:
            continue

        cat_info = wht_rates_by_cat.get(cat, {"label": cat, "rate": 0.0, "status": "active", "source_note": ""})
        rate_val = float(cat_info["rate"])

        if cat == "rent":
            if is_wht_agent:
                wht_amt = round(amt * rate_val, 2)
                wht_qualifying_expenses += amt
                wht_breakdown.append(
                    {
                        "account_id": acc_id,
                        "code": exp["code"],
                        "name": exp["name"],
                        "gross_amount": round(amt, 2),
                        "wht_rate_pct": round(rate_val * 100, 2),
                        "wht_amount": wht_amt,
                        "category_code": cat,
                        "category": f"{cat_info['label']} (Appointed Agent)",
                        "status": cat_info["status"],
                        "source_note": cat_info["source_note"],
                        "filing_due_day": wht_due_day,
                    }
                )
            else:
                unwithheld_rent_expenses += amt
        else:
            wht_amt = round(amt * rate_val, 2)
            wht_qualifying_expenses += amt
            wht_breakdown.append(
                {
                    "account_id": acc_id,
                    "code": exp["code"],
                    "name": exp["name"],
                    "gross_amount": round(amt, 2),
                    "wht_rate_pct": round(rate_val * 100, 2),
                    "wht_amount": wht_amt,
                    "category_code": cat,
                    "category": cat_info["label"],
                    "status": cat_info["status"],
                    "source_note": cat_info["source_note"],
                    "filing_due_day": wht_due_day,
                }
            )

    vatable_inputs_base = round(total_cogs + vatable_expenses, 2)
    output_vat = round(gross_revenue * vat_rate, 2)
    input_vat = round(vatable_inputs_base * vat_rate, 2)
    net_vat_payable = round(output_vat - input_vat, 2)

    # Turnover Tax eligibility respects the per-client `eligible_for_tot` setting + threshold
    is_tot_excluded = False
    tot_exclusion_reason = ""

    if not eligible_for_tot:
        is_tot_excluded = True
        tot_exclusion_reason = (
            "Client setting 'Eligible for Turnover Tax' is disabled (default off for legal/professional services & partnerships). "
            "Enable in Client Tax Classification if registered for TOT."
        )
    elif gross_revenue > tot_threshold:
        is_tot_excluded = True
        tot_exclusion_reason = f"Turnover (K{gross_revenue:,.2f}) exceeds the configured Turnover Tax threshold (K{tot_threshold:,.2f})."

    tot_tax_payable = 0.0 if is_tot_excluded else round(gross_revenue * tot_rate, 2)
    total_wht = round(sum(b["wht_amount"] for b in wht_breakdown), 2)

    # Actual posted VAT Control (2200) ledger figures for [start_date, end_date]
    vat_ctrl_row = conn.execute(
        """
        SELECT
            COALESCE(SUM(jl.credit), 0.0) AS output_vat_posted,
            COALESCE(SUM(jl.debit), 0.0) AS input_vat_posted
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.journal_entry_id
        JOIN accounts a ON a.id = jl.account_id
        WHERE a.code = '2200'
          AND je.entry_date >= ? AND je.entry_date <= ?
        """,
        (start_date, end_date),
    ).fetchone()
    posted_output_vat = round(float(vat_ctrl_row["output_vat_posted"] or 0.0), 2) if vat_ctrl_row else 0.0
    posted_input_vat = round(float(vat_ctrl_row["input_vat_posted"] or 0.0), 2) if vat_ctrl_row else 0.0
    posted_net_vat = round(posted_output_vat - posted_input_vat, 2)

    # Actual posted WHT Payable (2250) + Supplier WHT Return Schedule from non-void bills
    wht_ctrl_row = conn.execute(
        """
        SELECT COALESCE(SUM(jl.credit - jl.debit), 0.0) AS wht_posted
        FROM journal_lines jl
        JOIN journal_entries je ON je.id = jl.journal_entry_id
        JOIN accounts a ON a.id = jl.account_id
        WHERE a.code = '2250'
          AND je.entry_date >= ? AND je.entry_date <= ?
        """,
        (start_date, end_date),
    ).fetchone()
    posted_wht_payable = round(float(wht_ctrl_row["wht_posted"] or 0.0), 2) if wht_ctrl_row else 0.0

    wht_bill_rows = conn.execute(
        """
        SELECT id, bill_number, vendor_name, vendor_tpin, issue_date, subtotal, tax_amount, wht_amount, total, items_json
        FROM bills
        WHERE status != 'void' AND wht_amount > 0
          AND issue_date >= ? AND issue_date <= ?
        ORDER BY issue_date ASC, id ASC
        """,
        (start_date, end_date),
    ).fetchall()
    wht_supplier_schedule = []
    for br in wht_bill_rows:
        items_list = []
        try:
            items_list = json.loads(br["items_json"] or "[]")
        except Exception:
            pass
        cats = sorted({str(it.get("wht_category") or "") for it in items_list if it.get("wht_category")})
        wht_supplier_schedule.append(
            {
                "bill_id": int(br["id"]),
                "bill_number": br["bill_number"],
                "vendor_name": br["vendor_name"],
                "vendor_tpin": br["vendor_tpin"] or "—",
                "issue_date": br["issue_date"],
                "gross_amount": round(float(br["subtotal"] or br["total"] or 0.0), 2),
                "wht_amount": round(float(br["wht_amount"] or 0.0), 2),
                "net_payable": round(float(br["total"] or 0.0), 2),
                "wht_categories": ", ".join(cats) or "WHT",
            }
        )

    return {
        "start_date": start_date,
        "end_date": end_date,
        "as_of_date": end_date,
        "gross_revenue": gross_revenue,
        "client_profile": {
            "industry": industry,
            "entity_type": entity_type,
            "is_appointed_rent_wht_agent": 1 if is_wht_agent else 0,
            "eligible_for_tot": 1 if eligible_for_tot else 0,
            "annual_turnover": float(profile.get("annual_turnover") or gross_revenue),
        },
        "wht_mappings": mappings_rows,
        "vat": {
            "rate_pct": round(vat_rate * 100, 2),
            "registration_threshold": vat_reg_threshold,
            "filing_due_day": vat_due_day,
            "taxable_sales": gross_revenue,
            "output_vat": output_vat,
            "taxable_purchases": vatable_inputs_base,
            "input_vat": input_vat,
            "net_vat_payable": net_vat_payable,
            "posted_output_vat": posted_output_vat,
            "posted_input_vat": posted_input_vat,
            "posted_net_vat_payable": posted_net_vat,
            "has_posted_vat": (posted_output_vat > 0 or posted_input_vat > 0),
        },
        "turnover_tax": {
            "rate_pct": round(tot_rate * 100, 2),
            "annual_threshold": tot_threshold,
            "filing_due_day": tot_due_day,
            "taxable_turnover": gross_revenue,
            "tax_payable": tot_tax_payable,
            "is_eligible": not is_tot_excluded,
            "exclusion_reason": tot_exclusion_reason,
            "status": tot_rate_row["status"] if tot_rate_row else "needs_verification",
            "source_note": tot_rate_row["source_note"] if tot_rate_row else "",
        },
        "withholding_tax": {
            "rate_pct": round(wht_rates_by_cat["resident_management_consultancy"]["rate"] * 100, 2),
            "rates_by_category": wht_rates_by_cat,
            "filing_due_day": wht_due_day,
            "qualifying_payments": round(wht_qualifying_expenses, 2),
            "wht_payable": total_wht,
            "posted_wht_payable": posted_wht_payable,
            "supplier_schedule": wht_supplier_schedule,
            "breakdown": wht_breakdown,
            "unwithheld_resident_rent": round(unwithheld_rent_expenses, 2),
            "is_appointed_rent_wht_agent": is_wht_agent,
            "rent_agent_notice": (
                ""
                if is_wht_agent
                else "Resident rent WHT not auto-withheld because client is not an appointed Rent Withholding Tax agent (rent WHT may apply only where a ZRA-appointed WHT-on-rent agent is involved)."
            ),
        },
    }


def calculate_zambian_payroll(
    conn_or_employees: Any,
    employees: list[dict[str, Any]] | None = None,
    pay_date: str | None = None,
    firm_db_path: Path | str | None = None,
) -> dict[str, Any]:
    """
    Calculates monthly Zambian statutory payroll deductions per employee using firm-level
    effective-dated `statutory_rates` as of `pay_date` (NEVER today's date for historical runs):
    - NAPSA: employee_rate + employer_rate capped at monthly_insurable_ceiling (2025: K34,164 -> K1,708.20; 2026: K37,236 -> K1,861.80)
    - NHIMA: employee_rate + employer_rate on basic salary (uncapped)
    - SDL (Skills Development Levy): employer_rate (0.5%) on gross emoluments (employer-only)
    - ZRA PAYE: Progressive effective-dated bands from `statutory_rates` (draft 2027 rows never selected)
    - Salary Advance Recovery: Deducted post-statutory up to available net earnings
    """
    if isinstance(conn_or_employees, sqlite3.Connection):
        conn = conn_or_employees
        emp_list = employees or []
    else:
        conn = None
        emp_list = conn_or_employees or []

    as_of = str(pay_date or "").strip()[:10] or datetime.date.today().isoformat()

    # Fetch effective rates from firm-level statutory_rates as of `as_of`
    napsa_ee_rate = statutory.get_rate("NAPSA", "employee_rate", as_of, firm_db_path=firm_db_path)
    napsa_er_rate = statutory.get_rate("NAPSA", "employer_rate", as_of, firm_db_path=firm_db_path)
    napsa_ceiling = statutory.get_rate("NAPSA", "monthly_insurable_ceiling", as_of, firm_db_path=firm_db_path)
    napsa_max_contrib = statutory.get_rate(
        "NAPSA", "monthly_max_contribution", as_of, firm_db_path=firm_db_path, default=round(napsa_ceiling * napsa_ee_rate, 2)
    )

    nhima_ee_rate = statutory.get_rate("NHIMA", "employee_rate", as_of, firm_db_path=firm_db_path)
    nhima_er_rate = statutory.get_rate("NHIMA", "employer_rate", as_of, firm_db_path=firm_db_path)

    sdl_rate_row = statutory.get_rate_row("SDL", "employer_rate", as_of, firm_db_path=firm_db_path)
    sdl_rate = float(sdl_rate_row["value"]) if sdl_rate_row else 0.0
    sdl_thresh_row = statutory.get_rate_row("SDL", "annual_turnover_threshold", as_of, firm_db_path=firm_db_path)
    sdl_thresh_min = float(sdl_thresh_row["value"]) if sdl_thresh_row else 800000.0

    # Check client annual turnover for SDL exemption (if turnover is explicitly set > 0 and below threshold -> exempt)
    profile = get_client_tax_profile(conn) if conn else {"annual_turnover": 0.0}
    turnover = float(profile.get("annual_turnover") or 0.0)
    is_sdl_exempt = (sdl_rate <= 0.0) or (turnover > 0.0 and turnover < sdl_thresh_min)
    sdl_reason = (
        f"Exempt: Annual turnover (K{turnover:,.2f}) is below statutory threshold (K{sdl_thresh_min:,.2f})"
        if (turnover > 0.0 and turnover < sdl_thresh_min)
        else (
            "SDL not active for this historical period"
            if sdl_rate <= 0.0
            else f"Subject to {round(sdl_rate * 100, 2)}% SDL employer-only on gross emoluments"
        )
    )

    # Load effective PAYE progressive bands from firm-level statutory_rates
    brackets = statutory.get_paye_bands(as_of, firm_db_path=firm_db_path)

    rows = []
    totals = {
        "basic_pay": 0.0,
        "allowances": 0.0,
        "gross_pay": 0.0,
        "napsa_employee": 0.0,
        "napsa_employer": 0.0,
        "nhima_employee": 0.0,
        "nhima_employer": 0.0,
        "sdl_employer": 0.0,
        "paye": 0.0,
        "advance_deduction": 0.0,
        "net_pay": 0.0,
        "total_employer_cost": 0.0,
    }

    for emp in emp_list:
        name = str(emp.get("name") or "").strip() or "Employee"
        role = str(emp.get("role") or "").strip()
        basic = max(0.0, round(float(emp.get("basic_pay") or 0.0), 2))
        allow = max(0.0, round(float(emp.get("allowances") or 0.0), 2))
        req_adv = max(0.0, round(float(emp.get("advance_deduction") or 0.0), 2))
        gross = round(basic + allow, 2)
        if gross <= 0:
            continue

        insurable_earnings = min(gross, napsa_ceiling)
        napsa_emp = round(min(insurable_earnings * napsa_ee_rate, napsa_max_contrib), 2)
        napsa_er = round(min(insurable_earnings * napsa_er_rate, napsa_max_contrib), 2)
        nhima_emp = round((basic if basic > 0 else gross) * nhima_ee_rate, 2)
        nhima_er = round((basic if basic > 0 else gross) * nhima_er_rate, 2)

        # Progressive PAYE calculation using effective bands as of `as_of`
        paye = 0.0
        for b in brackets:
            lb = float(b["lower_bound"])
            ub = float(b["upper_bound"]) if b["upper_bound"] is not None else None
            r = float(b["rate"])
            if gross > lb:
                chunk = (min(gross, ub) - lb) if ub is not None else (gross - lb)
                paye += chunk * r
        paye = round(paye, 2)

        # Employer-only Skills Development Levy
        sdl_er = 0.0 if is_sdl_exempt else round(gross * sdl_rate, 2)

        pay_after_statutory = max(0.0, round(gross - napsa_emp - nhima_emp - paye, 2))
        advance_deduction = round(min(req_adv, pay_after_statutory), 2)
        net_pay = round(pay_after_statutory - advance_deduction, 2)
        employer_cost = round(gross + napsa_er + nhima_er + sdl_er, 2)

        rows.append(
            {
                "name": name,
                "role": role,
                "basic_pay": basic,
                "allowances": allow,
                "gross_pay": gross,
                "napsa_employee": napsa_emp,
                "napsa_employer": napsa_er,
                "nhima_employee": nhima_emp,
                "nhima_employer": nhima_er,
                "sdl_employer": sdl_er,
                "paye": paye,
                "advance_deduction": advance_deduction,
                "net_pay": net_pay,
                "total_employer_cost": employer_cost,
            }
        )

        for k in totals:
            if k in rows[-1]:
                totals[k] = round(totals[k] + rows[-1][k], 2)

    totals["is_sdl_exempt"] = is_sdl_exempt
    totals["sdl_exemption_reason"] = sdl_reason
    return {
        "employees": rows,
        "totals": totals,
        "applied_rates": {
            "as_of_date": as_of,
            "napsa_employee_rate": napsa_ee_rate,
            "napsa_employer_rate": napsa_er_rate,
            "napsa_ceiling": napsa_ceiling,
            "napsa_max_contribution": napsa_max_contrib,
            "nhima_employee_rate": nhima_ee_rate,
            "nhima_employer_rate": nhima_er_rate,
            "sdl_employer_rate": sdl_rate,
            "sdl_turnover_threshold": sdl_thresh_min,
            "paye_bands": brackets,
        },
    }


def _ensure_statutory_payroll_accounts(conn: sqlite3.Connection) -> dict[str, int]:
    """
    Ensures standard Zambian payroll, staff advance receivable, dedicated SDL expense (5220),
    and statutory liability accounts (including 2240 SDL Payable) exist in COA.
    """
    required = [
        ("1350", "Staff Advances & Loans Receivable", "Asset", "Current Asset", "Salary advances and short-term loans receivable from employees"),
        ("6400", "Payroll & Salaries Expense", "Expense", "Operating Expense", "Employee gross wages and salaries"),
        ("5210", "Employer Statutory Contributions (NAPSA & NHIMA)", "Expense", "Operating Expense", "Statutory employer NAPSA (5%) and NHIMA (1%) contributions"),
        ("5220", "Skills Development Levy Expense", "Expense", "Operating Expense", "Employer-only Skills Development Levy (0.5%) expense on gross emoluments"),
        ("2210", "PAYE Payable (ZRA)", "Liability", "Current Liability", "ZRA Pay As You Earn income tax withheld from employees"),
        ("2220", "NAPSA Payable", "Liability", "Current Liability", "Employee (5%) and Employer (5%) NAPSA pension contributions payable"),
        ("2230", "NHIMA Payable", "Liability", "Current Liability", "Employee (1%) and Employer (1%) NHIMA health insurance payable"),
        ("2240", "SDL Payable (ZRA)", "Liability", "Current Liability", "Skills Development Levy (0.5%) employer contributions payable to ZRA"),
        ("2250", "Withholding Tax (WHT) Payable (ZRA)", "Liability", "Current Liability", "ZRA Withholding Tax deducted on qualifying vendor bills and payments"),
        ("1360", "Withholding Tax (WHT) Receivable (ZRA)", "Asset", "Current Asset", "WHT deducted by customers on invoices — creditable against Corporate Income Tax"),
        ("4850", "Foreign Exchange Gain (IAS 21)", "Revenue", "Other Income", "Realized and unrealized foreign currency translation gains (IAS 21)"),
        ("6950", "Foreign Exchange Loss (IAS 21)", "Expense", "Other Expense", "Realized and unrealized foreign currency translation losses (IAS 21)"),
    ]
    ids = {}
    for code, name, acc_type, subtype, desc in required:
        row = conn.execute("SELECT id FROM accounts WHERE code = ?", (code,)).fetchone()
        if row:
            ids[code] = int(row["id"])
        else:
            cur = conn.execute(
                """
                INSERT INTO accounts (code, name, type, subtype, description, is_system, is_active)
                VALUES (?, ?, ?, ?, ?, 0, 1)
                """,
                (code, name, acc_type, subtype, desc),
            )
            ids[code] = int(cur.lastrowid)
    conn.commit()
    return ids


def get_staff_advances(conn: sqlite3.Connection) -> dict[str, Any]:
    _ensure_extra_tables(conn)
    rows = conn.execute(
        """
        SELECT sa.*, a.name AS bank_account_name
        FROM staff_advances sa
        LEFT JOIN accounts a ON a.id = sa.bank_account_id
        ORDER BY CASE WHEN sa.status = 'active' THEN 0 ELSE 1 END, sa.advance_date DESC, sa.id DESC
        """
    ).fetchall()
    items = []
    total_advanced = 0.0
    total_recovered = 0.0
    total_outstanding = 0.0
    for r in rows:
        d = dict(r)
        amt = round(float(d.get("amount") or 0.0), 2)
        rec = round(float(d.get("amount_recovered") or 0.0), 2)
        rem = round(max(0.0, amt - rec), 2)
        d["balance_remaining"] = rem
        items.append(d)
        total_advanced = round(total_advanced + amt, 2)
        total_recovered = round(total_recovered + rec, 2)
        if d.get("status") == "active":
            total_outstanding = round(total_outstanding + rem, 2)
    return {
        "advances": items,
        "total_outstanding": total_outstanding,
        "totals": {
            "total_advanced": total_advanced,
            "total_recovered": total_recovered,
            "total_outstanding": total_outstanding,
        },
    }


def create_staff_advance(
    conn: sqlite3.Connection,
    employee_name: str,
    advance_date: str,
    amount: float,
    bank_account_id: int,
    monthly_deduction: float = 0.0,
    notes: str = "",
) -> dict[str, Any]:
    _ensure_extra_tables(conn)
    emp = str(employee_name or "").strip()
    if not emp:
        raise ValueError("Employee name is required.")
    amt = round(float(amount or 0.0), 2)
    if amt <= 0:
        raise ValueError("Advance amount must be greater than zero.")
    ded = round(float(monthly_deduction or 0.0), 2)
    if ded <= 0:
        ded = amt

    acc_ids = _ensure_statutory_payroll_accounts(conn)
    je_id = create_journal_entry(
        conn,
        entry_date=advance_date,
        reference=f"ADV-{advance_date[:7]}",
        memo=f"Staff salary advance disbursed to {emp}" + (f" — {notes}" if notes else ""),
        payee=emp,
        lines=[
            {
                "account_id": acc_ids["1350"],
                "description": f"Salary advance receivable — {emp}",
                "debit": amt,
                "credit": 0.0,
            },
            {
                "account_id": int(bank_account_id),
                "description": f"Salary advance paid to {emp}",
                "debit": 0.0,
                "credit": amt,
            },
        ],
    )
    cur = conn.execute(
        """
        INSERT INTO staff_advances
            (employee_name, advance_date, amount, amount_recovered, monthly_deduction, bank_account_id, journal_entry_id, notes, status)
        VALUES (?, ?, ?, 0.0, ?, ?, ?, ?, 'active')
        """,
        (emp, advance_date, amt, ded, int(bank_account_id), je_id, notes.strip()),
    )
    conn.commit()
    return {"advance_id": int(cur.lastrowid), "journal_entry_id": je_id}


def post_zambian_payroll_journal(
    conn: sqlite3.Connection,
    pay_date: str,
    payment_account_id: int,
    employees: list[dict[str, Any]],
    reference: str = "",
) -> dict[str, Any]:
    _ensure_extra_tables(conn)
    calc = calculate_zambian_payroll(conn, employees, pay_date)
    if not calc["employees"]:
        raise ValueError("Please add at least one employee with a positive salary.")

    t = calc["totals"]
    acc_ids = _ensure_statutory_payroll_accounts(conn)
    sdl_total = round(float(t.get("sdl_employer") or 0.0), 2)
    employer_napsa_nhima = round(t["napsa_employer"] + t["nhima_employer"], 2)
    total_napsa = round(t["napsa_employee"] + t["napsa_employer"], 2)
    total_nhima = round(t["nhima_employee"] + t["nhima_employer"], 2)
    total_adv_recovered = round(t.get("advance_deduction") or 0.0, 2)

    ref = reference.strip() or f"PAY-{pay_date[:7]}"
    memo = f"Monthly Payroll & Statutory Deductions (PAYE, NAPSA, NHIMA" + (", SDL" if sdl_total > 0 else "") + f") — {len(calc['employees'])} staff"

    lines = [
        {
            "account_id": acc_ids["6400"],
            "description": f"Gross Salaries & Wages ({len(calc['employees'])} employees)",
            "debit": t["gross_pay"],
            "credit": 0.0,
        },
        {
            "account_id": acc_ids["5210"],
            "description": "Employer NAPSA (5%) & NHIMA (1%) statutory contributions",
            "debit": employer_napsa_nhima,
            "credit": 0.0,
        },
        {
            "account_id": int(payment_account_id),
            "description": "Net take-home salaries paid",
            "debit": 0.0,
            "credit": t["net_pay"],
        },
        {
            "account_id": acc_ids["2210"],
            "description": "ZRA PAYE withheld",
            "debit": 0.0,
            "credit": t["paye"],
        },
        {
            "account_id": acc_ids["2220"],
            "description": "NAPSA (Employee 5% + Employer 5%) payable",
            "debit": 0.0,
            "credit": total_napsa,
        },
        {
            "account_id": acc_ids["2230"],
            "description": "NHIMA (Employee 1% + Employer 1%) payable",
            "debit": 0.0,
            "credit": total_nhima,
        },
    ]

    if sdl_total > 0:
        lines.append(
            {
                "account_id": acc_ids["5220"],
                "description": "Skills Development Levy (0.5% SDL) employer expense",
                "debit": sdl_total,
                "credit": 0.0,
            }
        )
        lines.append(
            {
                "account_id": acc_ids["2240"],
                "description": "Skills Development Levy (0.5% SDL) employer contributions payable to ZRA",
                "debit": 0.0,
                "credit": sdl_total,
            }
        )

    if total_adv_recovered > 0:
        lines.append(
            {
                "account_id": acc_ids["1350"],
                "description": "Staff salary advances recovered from payroll",
                "debit": 0.0,
                "credit": total_adv_recovered,
            }
        )

    je_id = create_journal_entry(
        conn,
        entry_date=pay_date,
        reference=ref,
        memo=memo,
        lines=lines,
        payee="Staff Payroll & ZRA / NAPSA / NHIMA",
        source_type="manual",
    )

    # Apply recovered advance deductions against active staff_advances records for each employee
    for emp_row in calc["employees"]:
        ded = float(emp_row.get("advance_deduction") or 0.0)
        if ded <= 0:
            continue
        active_advs = conn.execute(
            """
            SELECT id, amount, amount_recovered
            FROM staff_advances
            WHERE lower(employee_name) = lower(?) AND status = 'active'
            ORDER BY advance_date ASC, id ASC
            """,
            (emp_row["name"],),
        ).fetchall()
        rem_to_apply = ded
        for adv in active_advs:
            if rem_to_apply <= 0:
                break
            avail = round(float(adv["amount"]) - float(adv["amount_recovered"]), 2)
            if avail <= 0:
                continue
            applied = round(min(rem_to_apply, avail), 2)
            new_rec = round(float(adv["amount_recovered"]) + applied, 2)
            new_status = "repaid" if (float(adv["amount"]) - new_rec) <= 0.009 else "active"
            conn.execute(
                "UPDATE staff_advances SET amount_recovered = ?, status = ? WHERE id = ?",
                (new_rec, new_status, adv["id"]),
            )
            rem_to_apply = round(rem_to_apply - applied, 2)
    # Persist payroll_runs header + per-employee payroll_run_lines for ZRA/NAPSA/NHIMA audit schedules
    emp_lookup = {
        r["full_name"].strip().lower(): dict(r)
        for r in conn.execute("SELECT * FROM employees").fetchall()
    }
    run_cur = conn.execute(
        """
        INSERT INTO payroll_runs (
            pay_date, pay_month, reference, payment_account_id, journal_entry_id,
            employee_count, total_gross, total_paye, total_napsa_ee, total_napsa_er,
            total_nhima_ee, total_nhima_er, total_sdl_er, total_advances, total_net, total_employer_cost, status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'POSTED')
        """,
        (
            pay_date,
            str(pay_date)[:7],
            ref,
            int(payment_account_id),
            je_id,
            len(calc["employees"]),
            t["gross_pay"],
            t["paye"],
            t["napsa_employee"],
            t["napsa_employer"],
            t["nhima_employee"],
            t["nhima_employer"],
            sdl_total,
            total_adv_recovered,
            t["net_pay"],
            t["total_employer_cost"],
        ),
    )
    payroll_run_id = int(run_cur.lastrowid)

    for emp_row in calc["employees"]:
        meta = emp_lookup.get(str(emp_row["name"]).strip().lower()) or {}
        conn.execute(
            """
            INSERT INTO payroll_run_lines (
                payroll_run_id, employee_id, employee_name, role,
                nrc_number, tpin, napsa_number, nhima_number,
                basic_pay, allowances, gross_pay, paye,
                napsa_employee, napsa_employer, nhima_employee, nhima_employer,
                sdl_employer, advance_deduction, net_pay, total_employer_cost
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payroll_run_id,
                meta.get("id"),
                emp_row["name"],
                emp_row.get("role") or meta.get("role") or "",
                meta.get("nrc_number") or "",
                meta.get("tpin") or "",
                meta.get("napsa_number") or "",
                meta.get("nhima_number") or "",
                emp_row["basic_pay"],
                emp_row["allowances"],
                emp_row["gross_pay"],
                emp_row["paye"],
                emp_row["napsa_employee"],
                emp_row["napsa_employer"],
                emp_row["nhima_employee"],
                emp_row["nhima_employer"],
                emp_row["sdl_employer"],
                emp_row["advance_deduction"],
                emp_row["net_pay"],
                emp_row["total_employer_cost"],
            ),
        )

    conn.commit()
    return {"journal_entry_id": je_id, "payroll_run_id": payroll_run_id, "payroll": calc}


def get_employees(conn: sqlite3.Connection, active_only: bool = True) -> list[dict[str, Any]]:
    _ensure_extra_tables(conn)
    sql = "SELECT * FROM employees "
    if active_only:
        sql += "WHERE is_active = 1 "
    sql += "ORDER BY full_name ASC, id ASC"
    return [dict(r) for r in conn.execute(sql).fetchall()]


def upsert_employee(
    conn: sqlite3.Connection,
    full_name: str,
    role: str = "Staff",
    nrc_number: str = "",
    tpin: str = "",
    napsa_number: str = "",
    nhima_number: str = "",
    basic_pay: float = 0.0,
    allowances: float = 0.0,
    employee_code: str = "",
    employee_id: int | None = None,
) -> dict[str, Any]:
    _ensure_extra_tables(conn)
    name = str(full_name or "").strip()
    if not name:
        raise ValueError("Employee full name is required.")
    if employee_id:
        conn.execute(
            """
            UPDATE employees
            SET employee_code = ?, full_name = ?, role = ?, nrc_number = ?, tpin = ?,
                napsa_number = ?, nhima_number = ?, basic_pay = ?, allowances = ?
            WHERE id = ?
            """,
            (
                str(employee_code or "").strip(),
                name,
                str(role or "Staff").strip(),
                str(nrc_number or "").strip(),
                str(tpin or "").strip(),
                str(napsa_number or "").strip(),
                str(nhima_number or "").strip(),
                round(max(0.0, float(basic_pay or 0.0)), 2),
                round(max(0.0, float(allowances or 0.0)), 2),
                int(employee_id),
            ),
        )
        emp_id = int(employee_id)
    else:
        cur = conn.execute(
            """
            INSERT INTO employees
                (employee_code, full_name, role, nrc_number, tpin, napsa_number, nhima_number, basic_pay, allowances, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (
                str(employee_code or "").strip(),
                name,
                str(role or "Staff").strip(),
                str(nrc_number or "").strip(),
                str(tpin or "").strip(),
                str(napsa_number or "").strip(),
                str(nhima_number or "").strip(),
                round(max(0.0, float(basic_pay or 0.0)), 2),
                round(max(0.0, float(allowances or 0.0)), 2),
            ),
        )
        emp_id = int(cur.lastrowid)
    conn.commit()
    return dict(conn.execute("SELECT * FROM employees WHERE id = ?", (emp_id,)).fetchone())


def deactivate_employee(conn: sqlite3.Connection, employee_id: int) -> None:
    _ensure_extra_tables(conn)
    conn.execute("UPDATE employees SET is_active = 0 WHERE id = ?", (int(employee_id),))
    conn.commit()


def get_payroll_runs(conn: sqlite3.Connection, limit: int = 50) -> list[dict[str, Any]]:
    _ensure_extra_tables(conn)
    runs = [
        dict(r)
        for r in conn.execute(
            "SELECT * FROM payroll_runs ORDER BY pay_date DESC, id DESC LIMIT ?", (int(limit),)
        ).fetchall()
    ]
    for run in runs:
        run["lines"] = [
            dict(ln)
            for ln in conn.execute(
                "SELECT * FROM payroll_run_lines WHERE payroll_run_id = ? ORDER BY id ASC",
                (run["id"],),
            ).fetchall()
        ]
    return runs


def export_payroll_run_csv(conn: sqlite3.Connection, run_id: int) -> tuple[str, bytes]:
    _ensure_extra_tables(conn)
    run = conn.execute("SELECT * FROM payroll_runs WHERE id = ?", (int(run_id),)).fetchone()
    if not run:
        raise ValueError(f"Payroll run #{run_id} not found.")
    lines = conn.execute(
        "SELECT * FROM payroll_run_lines WHERE payroll_run_id = ? ORDER BY id ASC", (int(run_id),)
    ).fetchall()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Pay Month", "Reference", "Employee Name", "Role", "NRC Number", "TPIN",
        "NAPSA Number", "NHIMA Number", "Basic Pay", "Allowances", "Gross Pay",
        "PAYE (ZRA)", "NAPSA Employee (5%)", "NAPSA Employer (5%)",
        "NHIMA Employee (1%)", "NHIMA Employer (1%)", "SDL Employer (0.5%)",
        "Advance Recovery", "Net Pay", "Total Employer Cost"
    ])
    for ln in lines:
        writer.writerow([
            run["pay_month"], run["reference"], ln["employee_name"], ln["role"],
            ln["nrc_number"], ln["tpin"], ln["napsa_number"], ln["nhima_number"],
            f"{ln['basic_pay']:.2f}", f"{ln['allowances']:.2f}", f"{ln['gross_pay']:.2f}",
            f"{ln['paye']:.2f}", f"{ln['napsa_employee']:.2f}", f"{ln['napsa_employer']:.2f}",
            f"{ln['nhima_employee']:.2f}", f"{ln['nhima_employer']:.2f}", f"{ln['sdl_employer']:.2f}",
            f"{ln['advance_deduction']:.2f}", f"{ln['net_pay']:.2f}", f"{ln['total_employer_cost']:.2f}",
        ])
    filename = f"zra_napsa_payroll_{run['pay_month']}_{run['reference'] or run_id}.csv"
    return filename, buf.getvalue().encode("utf-8")


def _scan_client_napsa_2026_impact(
    conn: sqlite3.Connection,
    client_id: str,
    client_name: str,
    firm_db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    _ensure_extra_tables(conn)
    ee_rate = statutory.get_rate("NAPSA", "employee_rate", "2026-06-30", firm_db_path=firm_db_path)
    er_rate = statutory.get_rate("NAPSA", "employer_rate", "2026-06-30", firm_db_path=firm_db_path)
    combined_rate = ee_rate + er_rate

    old_ceiling = statutory.get_rate("NAPSA", "monthly_insurable_ceiling", "2025-12-31", firm_db_path=firm_db_path)
    old_max_each = statutory.get_rate("NAPSA", "monthly_max_contribution", "2025-12-31", firm_db_path=firm_db_path)
    old_max_combined = round(old_max_each * 2, 2)

    new_ceiling = statutory.get_rate("NAPSA", "monthly_insurable_ceiling", "2026-06-30", firm_db_path=firm_db_path)
    new_max_each = statutory.get_rate("NAPSA", "monthly_max_contribution", "2026-06-30", firm_db_path=firm_db_path)
    new_max_combined = round(new_max_each * 2, 2)

    rows = conn.execute(
        """
        SELECT
            je.id AS journal_entry_id,
            je.entry_date,
            je.reference,
            je.memo,
            SUM(CASE WHEN a.code IN ('6400', '5200') THEN jl.debit ELSE 0 END) AS gross_pay,
            SUM(CASE WHEN a.code = '2220' THEN jl.credit ELSE 0 END) AS posted_napsa
        FROM journal_entries je
        JOIN journal_lines jl ON jl.journal_entry_id = je.id
        JOIN accounts a ON a.id = jl.account_id
        WHERE je.entry_date >= '2026-01-01' AND je.entry_date <= '2026-12-31'
          AND je.is_reversed = 0
          AND je.source_type != 'reversal'
        GROUP BY je.id
        HAVING gross_pay > ? AND posted_napsa > 0
        ORDER BY je.entry_date ASC, je.id ASC
        """,
        (old_ceiling,),
    ).fetchall()

    adj_map = {
        int(r["original_je_id"]): dict(r)
        for r in conn.execute("SELECT * FROM napsa_ceiling_adjustments").fetchall()
    }

    affected: list[dict[str, Any]] = []
    for r in rows:
        gross = round(float(r["gross_pay"] or 0.0), 2)
        posted_napsa = round(float(r["posted_napsa"] or 0.0), 2)
        expected_old = round(min(gross, old_ceiling) * combined_rate, 2)
        correct_napsa = round(min(min(gross, new_ceiling) * combined_rate, new_max_combined), 2)

        # Flag run if gross exceeded old ceiling AND posted NAPSA was capped at the old ceiling (below 2026 correct amount)
        if posted_napsa <= (old_max_combined + 0.05) and posted_napsa < (correct_napsa - 0.01) and abs(posted_napsa - expected_old) <= 0.05:
            diff = round(correct_napsa - posted_napsa, 2)
            er_diff = round(diff / 2.0, 2)
            ee_diff = round(diff - er_diff, 2)
            je_id = int(r["journal_entry_id"])
            adj = adj_map.get(je_id)
            affected.append(
                {
                    "client_id": client_id,
                    "client_name": client_name,
                    "journal_entry_id": je_id,
                    "entry_date": r["entry_date"],
                    "month": str(r["entry_date"])[:7],
                    "reference": r["reference"] or f"JE-{je_id}",
                    "memo": r["memo"] or "",
                    "gross_pay": gross,
                    "old_ceiling": old_ceiling,
                    "new_ceiling": new_ceiling,
                    "posted_napsa": posted_napsa,
                    "correct_napsa": correct_napsa,
                    "difference": diff,
                    "employer_diff": er_diff,
                    "employee_diff": ee_diff,
                    "already_adjusted": adj is not None,
                    "adjusting_je_id": int(adj["adjusting_je_id"]) if adj else None,
                }
            )
    return affected


def get_napsa_2026_ceiling_impact_report(
    client_id: str | None = None,
    firm_db_path: Path | str | None = None,
) -> dict[str, Any]:
    """
    Read-only diagnostic report across all clients (or a single client) listing 2026 posted
    payroll runs where gross earnings exceeded the 2025 NAPSA ceiling (K34,164) and NAPSA was
    computed using the old cap (K1,708.20 each) instead of the 2026 cap (K1,861.80 each).
    NEVER modifies posted payroll data.
    """
    reg = load_registry()
    targets: list[tuple[str, str]] = []
    if client_id:
        if client_id == MY_FIRM_ID:
            mf = reg.get("my_firm") or {"id": MY_FIRM_ID, "name": "My Firm's Books"}
            targets.append((MY_FIRM_ID, mf.get("name", "My Firm's Books")))
        else:
            c = next((x for x in reg.get("clients", []) if x["id"] == client_id), None)
            targets.append((client_id, c["name"] if c else client_id))
    else:
        if reg.get("my_firm"):
            targets.append((MY_FIRM_ID, reg["my_firm"].get("name", "My Firm's Books")))
        for c in reg.get("clients", []):
            targets.append((c["id"], c.get("name", c["id"])))

    all_items: list[dict[str, Any]] = []
    for cid, cname in targets:
        db_path = get_client_db_path(cid)
        if not db_path.exists():
            continue
        c_conn = get_conn(cid)
        try:
            all_items.extend(_scan_client_napsa_2026_impact(c_conn, cid, cname, firm_db_path=firm_db_path))
        finally:
            c_conn.close()

    total_diff = round(sum(item["difference"] for item in all_items), 2)
    unadjusted_count = sum(1 for item in all_items if not item["already_adjusted"])
    return {
        "affected_runs": all_items,
        "affected_count": len(all_items),
        "unadjusted_count": unadjusted_count,
        "total_difference": total_diff,
        "old_ceiling": statutory.get_rate("NAPSA", "monthly_insurable_ceiling", "2025-12-31", firm_db_path=firm_db_path),
        "new_ceiling": statutory.get_rate("NAPSA", "monthly_insurable_ceiling", "2026-06-30", firm_db_path=firm_db_path),
    }


def create_napsa_ceiling_correcting_entry(
    client_id: str,
    original_je_id: int,
    adjustment_date: str | None = None,
    actor_id: str = "Accountant",
    firm_db_path: Path | str | None = None,
) -> dict[str, Any]:
    """
    Posts a clearly labeled adjusting journal entry for a specific 2026 payroll run affected
    by the 2026 NAPSA ceiling increase (K34,164 -> K37,236). Only called on explicit user action.
    Original posted payroll entry is NEVER modified.
    """
    conn = get_conn(client_id)
    try:
        _ensure_extra_tables(conn)
        existing = conn.execute(
            "SELECT * FROM napsa_ceiling_adjustments WHERE original_je_id = ?",
            (int(original_je_id),),
        ).fetchone()
        if existing:
            raise ValueError(
                f"A NAPSA ceiling correcting entry (JE #{existing['adjusting_je_id']}) has already been posted for JE #{original_je_id}."
            )

        items = _scan_client_napsa_2026_impact(conn, client_id, client_id, firm_db_path=firm_db_path)
        target = next((it for it in items if int(it["journal_entry_id"]) == int(original_je_id)), None)
        if not target:
            raise ValueError(f"Journal entry #{original_je_id} is not an unadjusted 2026 NAPSA ceiling-affected payroll run.")

        adj_date = str(adjustment_date or datetime.date.today().isoformat())[:10]
        assert_period_unlocked(adj_date)

        acc_ids = _ensure_statutory_payroll_accounts(conn)
        diff = target["difference"]
        er_diff = target["employer_diff"]
        ee_diff = target["employee_diff"]
        ref = f"JE-ADJ-NAPSA-{original_je_id}"
        memo = (
            f"2026 NAPSA Ceiling Adjustment for {target['reference']} ({target['month']}): "
            f"Posted K{target['posted_napsa']:,.2f} vs 2026 Ceiling K{target['correct_napsa']:,.2f} (Diff K{diff:,.2f})"
        )

        lines = [
            {
                "account_id": acc_ids["5210"],
                "description": f"Employer NAPSA 2026 ceiling adjustment (5% share) — {target['reference']}",
                "debit": er_diff,
                "credit": 0.0,
            },
            {
                "account_id": acc_ids["1350"],
                "description": f"Employee NAPSA 2026 ceiling adjustment (recoverable on next payroll) — {target['reference']}",
                "debit": ee_diff,
                "credit": 0.0,
            },
            {
                "account_id": acc_ids["2220"],
                "description": f"Additional NAPSA Payable (2026 K37,236 ceiling catch-up) — {target['reference']}",
                "debit": 0.0,
                "credit": diff,
            },
        ]

        adj_je_id = create_journal_entry(
            conn,
            entry_date=adj_date,
            reference=ref,
            memo=memo,
            lines=lines,
            payee="NAPSA (2026 Ceiling Catch-Up)",
            source_type="manual",
            status="POSTED",
        )

        conn.execute(
            """
            INSERT INTO napsa_ceiling_adjustments
                (original_je_id, adjusting_je_id, posted_napsa, correct_napsa, difference)
            VALUES (?, ?, ?, ?, ?)
            """,
            (int(original_je_id), adj_je_id, target["posted_napsa"], target["correct_napsa"], diff),
        )
        conn.commit()

        record_audit_log(
            conn,
            action="CREATE",
            entity_type="journal_entry",
            entity_id=adj_je_id,
            before_json={"original_je_id": original_je_id, "posted_napsa": target["posted_napsa"]},
            after_json={"adjusting_je_id": adj_je_id, "reference": ref, "correct_napsa": target["correct_napsa"], "difference": diff},
            reason=f"2026 NAPSA ceiling correcting entry for {target['reference']}",
            actor_id=actor_id,
        )

        return {
            "adjusting_je_id": adj_je_id,
            "reference": ref,
            "original_je_id": int(original_je_id),
            "difference": diff,
            "employer_diff": er_diff,
            "employee_diff": ee_diff,
        }
    finally:
        conn.close()


# ==============================================================================
# Facade Re-Exports from Extracted Domain Modules (Move 3 Modularization)
# ==============================================================================
from backend.audit import (  # noqa: E402, F401
    AUDIT_GENESIS_HASH,
    _compute_audit_row_hash,
    _infer_conn_client_id,
    export_firm_audit_logs_csv,
    get_audit_logs,
    get_firm_audit_logs,
    record_audit_log,
    verify_audit_chain,
    verify_firm_audit_chains,
)
from backend.compliance import (  # noqa: E402, F401
    COMPLIANCE_TAX_META,
    _estimate_period_tax_amounts,
    _month_date_bounds,
    _prev_year_month,
    get_client_compliance_calendar,
    get_firm_upcoming_deadlines,
    mark_compliance_obligation,
)
from backend.ledger_extras import (  # noqa: E402, F401
    _ensure_fixed_asset_accounts,
    apply_customer_credit_to_invoice,
    bulk_reclassify_lines,
    create_credit_note,
    create_customer_retainer,
    create_fixed_asset,
    get_customer_credits,
    get_fixed_assets,
    get_fx_revaluation_preview,
    get_reclassify_lines,
    get_wht_receivable_certificates,
    post_fixed_asset_depreciation,
    post_fx_revaluation,
)
from backend.reports import (  # noqa: E402, F401
    _normal_balance,
    get_aging_report,
    get_balance_sheet,
    get_cash_flow_statement,
    get_company_summary_readonly,
    get_firm_overview,
    get_income_statement,
    get_management_pack,
    get_practice_report,
    get_transaction_schedule,
    get_trial_balance,
    save_client_management_notes,
    update_client_closing_checklist,
)
