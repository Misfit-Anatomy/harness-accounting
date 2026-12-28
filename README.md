# Harness Accounting (Offline Bookkeeping & Financial Reporting)

**Harness Accounting** is a fast, 100% offline, double-entry accounting and bookkeeping application inspired by QuickBooks Online, built with zero external dependencies using Python's standard library (`sqlite3`, `http.server`, `csv`, `zipfile`, `xml`) and a clean browser interface.

## How to Launch

- **Double-Click in Finder**: Double-click `Start Harness Accounting.command` in this folder.
- **Or via Terminal**:
  ```bash
  python3 run.py
  ```
- **Local Web Address**: http://127.0.0.1:8765

## Key Features

1. **Multi-Client Bookkeeping (`data/clients/*.db`)**:
   - Switch between different client companies from the top-left switcher or click **`+`** to create a new client company book with its own isolated SQLite file.
2. **Bank Statement Upload (`.CSV`, `.TSV`, `.XLSX`) & Column Mapping**:
   - Upload bank or credit card statements, map columns (Single Signed Amount or separate Debit/Credit columns, with optional sign inversion for credit card files), and preview rows before importing.
3. **Bank Feeds, Auto-Categorization Rules & Split Transactions**:
   - Keyword/regex rules automatically suggest accounts and payees for imported bank lines.
   - Categorize in one click, **Batch Post All Rule-Matched** transactions, or **Split** a single bank transaction across multiple accounts.
4. **Financial Statements & Schedules**:
   - **Income Statement (Profit & Loss)**: Revenue, Cost of Goods Sold, Gross Profit & Margin %, Operating Expenses, and Net Income & Margin %.
   - **Balance Sheet**: Assets, Liabilities, and Equity with automatic cumulative Retained Earnings / Net Income verification (`Assets = Liabilities + Equity`).
   - **Transaction Schedules (General Ledger Detail)**: Group by **Account**, **Payee/Vendor**, or **Chronological** order with opening balances, offset/split accounts, and running balances. Click any account row on the Income Statement or Balance Sheet to drill directly into its Transaction Schedule.
   - **Trial Balance**: Full debit/credit verification across all accounts.
5. **Invoices (AR), Vendor Bills (AP) & Manual Journal Entries**:
   - Create customer invoices and vendor bills, record payments with one click, or enter multi-line balanced Journal Entries.
6. **Excel (`.xlsx`), CSV, and Print/PDF Exports**:
   - Export any individual report to `.xlsx` or `.csv`, print/save to PDF, or click **Full Financial Package (.xlsx)** in the sidebar to download a single multi-tab Excel workbook containing the Income Statement, Balance Sheet, Trial Balance, and Transaction Schedule.
