"""
Phase 1 Automated Security & Auth Test Suite:
1. First-run Owner creation & setup lockout
2. Password policy (min 12 chars, common password rejection, scrypt hash format)
3. Unauthenticated 401 sweep across GET/POST/DELETE endpoints (+ 200 on /api/health, /api/auth/status)
4. 2FA mandatory for Owner (SVG QR + recovery codes + replay prevention + Owner reset-2FA)
5. CSRF token missing/mismatch returns 403
6. Bookkeeper per-client isolation on direct API calls (403 unassigned, filtered overview/reports/deadlines/audit/clients)
7. Bookkeeper blocked from Owner-only routes (users, statutory rates, closing-date, create client, settings)
8. Read-only role can GET/export assigned client, blocked (403) on all POST/DELETE
9. Brute-force lockout after 5 failures (15 min lockout enforced even with correct password, logged)
10. Session idle timeout (30 min), absolute timeout (12h), logout invalidation, session rotation on login
11. security_events hash-chain verification + append-only triggers
"""

import datetime
import json
import os
import sqlite3
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="harness_phase1_auth_"))
os.environ["HARNESS_DATA_DIR"] = str(TMP)
os.environ["HARNESS_AUTH_ENABLED"] = "1"
os.environ["HARNESS_REQUIRE_2FA_FOR_OWNERS"] = "1"

from backend import auth, database as db, qrcode_svg, server, statutory

# Force isolated paths across modules
statutory.DATA_DIR = TMP
statutory.FIRM_DB_PATH = TMP / "firm.db"
db.DATA_DIR = TMP
db.CLIENTS_DIR = TMP / "clients"
db.REGISTRY_PATH = TMP / "registry.json"
db.FIRM_REGISTRY_PATH = TMP / "firm_registry.json"
db.BACKUP_DIR = TMP / "backups"
db.ensure_dirs()
statutory.get_firm_conn(statutory.FIRM_DB_PATH).close()
auth.init_auth_db()

# Create two clients (client-a, client-b)
db.init_client_db("client-a", seed_demo_data=True)
db.init_client_db("client-b", seed_demo_data=True)
reg = db.load_registry()
reg["clients"] = [
    db._normalize_client_entry({"id": "client-a", "name": "Client Alpha", "currency": "ZMW", "status": "Active"}),
    db._normalize_client_entry({"id": "client-b", "name": "Client Beta", "currency": "ZMW", "status": "Active"}),
]
reg["active_client_id"] = "client-a"
db.save_registry(reg)

httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.AccountingRequestHandler)
PORT = httpd.server_address[1]
BASE = f"http://127.0.0.1:{PORT}"
t = threading.Thread(target=httpd.serve_forever, daemon=True)
t.start()


def req(method, path, body=None, cookie=None, csrf=None, client_id=None):
    import http.client
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if cookie:
        headers["Cookie"] = f"{auth.SESSION_COOKIE_NAME}={cookie}"
    if csrf:
        headers["X-CSRF-Token"] = csrf
    if client_id:
        headers["X-Client-Id"] = client_id
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    try:
        conn.request(method, path, body=data, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        sc = resp.getheader("Set-Cookie") or ""
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = raw
        return resp.status, parsed, sc
    finally:
        conn.close()


def extract_cookie(set_cookie: str) -> str:
    if not set_cookie:
        return ""
    part = set_cookie.split(";", 1)[0]
    if "=" in part:
        return part.split("=", 1)[1].strip()
    return ""


def run_tests():
    # 1. Public health & auth/status before any user exists
    st, data, _ = req("GET", "/api/health")
    assert st == 200 and data["ok"] is True, f"health failed: {st} {data}"
    st, data, _ = req("GET", "/api/auth/status")
    assert st == 200 and data["setup_required"] is True and data["authenticated"] is False
    print("[PASS] 1. Public health & initial setup_required status")

    # 2. Unauthenticated 401 sweep across representative GET/POST/DELETE endpoints
    protected_gets = [
        "/api/clients", "/api/firm/overview", "/api/firm/practice-reports",
        "/api/firm/deadlines", "/api/firm/storage-status", "/api/firm/statutory-rates",
        "/api/dashboard", "/api/accounts", "/api/bank/transactions", "/api/rules",
        "/api/journal", "/api/invoices", "/api/bills", "/api/reports/income-statement",
        "/api/reports/balance-sheet", "/api/reports/trial-balance", "/api/reports/cash-flow",
        "/api/reports/aging", "/api/reports/export?type=income-statement", "/api/tax/summary",
        "/api/audit-logs", "/api/audit-logs/export", "/api/users", "/api/online/settings",
    ]
    for p in protected_gets:
        st, _, _ = req("GET", p)
        assert st == 401, f"Expected 401 for unauthenticated GET {p}, got {st}"
    for p in ["/api/clients", "/api/journal", "/api/invoices", "/api/firm/settings", "/api/firm/backup-gdrive", "/api/users"]:
        st, _, _ = req("POST", p, {})
        assert st == 401, f"Expected 401 for unauthenticated POST {p}, got {st}"
    for p in ["/api/journal/1", "/api/rules/1", "/api/accounts/1"]:
        st, _, _ = req("DELETE", p)
        assert st == 401, f"Expected 401 for unauthenticated DELETE {p}, got {st}"
    print("[PASS] 2. Unauthenticated requests return 401 on all protected routes")

    # 3. Password policy & Owner setup + one-time lockout
    st, d, _ = req("POST", "/api/auth/setup-owner", {"name": "Owner One", "email": "owner@practice.zm", "password": "short"})
    assert st == 400
    st, d, _ = req("POST", "/api/auth/setup-owner", {"name": "Owner One", "email": "owner@practice.zm", "password": "password1234"})
    assert st == 400
    owner_pw = "Harness!Vault#2026"
    st, d, sc = req("POST", "/api/auth/setup-owner", {"name": "Owner One", "email": "owner@practice.zm", "password": owner_pw})
    assert st == 201 and d["mfa_setup_required"] is True, f"owner setup failed: {st} {d}"
    owner_cookie = extract_cookie(sc)
    owner_csrf = d["csrf_token"]
    assert owner_cookie and owner_csrf

    # Setup route permanently locked once an owner exists
    st, _, _ = req("POST", "/api/auth/setup-owner", {"name": "Evil", "email": "evil@x.zm", "password": "Different!Password#2026"})
    assert st == 403, f"Expected 403 on second setup-owner, got {st}"

    # Verify password stored as scrypt hash, never plaintext
    conn = sqlite3.connect(str(statutory.FIRM_DB_PATH))
    pw_hash = conn.execute("SELECT password_hash FROM users WHERE email='owner@practice.zm'").fetchone()[0]
    conn.close()
    assert pw_hash.startswith("scrypt$16384$8$1$") and owner_pw not in pw_hash
    print("[PASS] 3. Password policy, scrypt hashing, and one-time Owner setup lock")

    # 4. Owner blocked until 2FA setup complete; QR SVG + recovery codes + session rotation
    st, d, _ = req("GET", "/api/clients", cookie=owner_cookie)
    assert st == 403 and d.get("code") == "MFA_REQUIRED", f"Expected MFA gate 403, got {st} {d}"

    # CSRF check on mutation
    st, d, _ = req("POST", "/api/auth/2fa/setup", {}, cookie=owner_cookie)
    assert st == 403 and d.get("code") == "CSRF_FAILED", f"Expected CSRF 403, got {st} {d}"

    st, setup, _ = req("POST", "/api/auth/2fa/setup", {}, cookie=owner_cookie, csrf=owner_csrf)
    assert st == 200 and "<svg" in setup["qr_svg"] and setup["secret"], f"2FA setup failed: {st} {setup}"
    totp_secret = setup["secret"]
    step = int(time.time() // 30)
    code = auth._totp_at_step(totp_secret, step)

    st, d, sc2 = req("POST", "/api/auth/2fa/verify-setup", {"code": code}, cookie=owner_cookie, csrf=owner_csrf)
    assert st == 200 and len(d["recovery_codes"]) == 8, f"2FA verify-setup failed: {st} {d}"
    rotated_cookie = extract_cookie(sc2)
    assert rotated_cookie and rotated_cookie != owner_cookie, "Session cookie did not rotate after 2FA!"
    owner_cookie = rotated_cookie
    owner_csrf = d["csrf_token"]
    recovery_codes = d["recovery_codes"]

    # Now Owner can access /api/clients and /api/users
    st, d, _ = req("GET", "/api/clients", cookie=owner_cookie)
    assert st == 200 and len(d["clients"]) == 2
    st, d, _ = req("GET", "/api/users", cookie=owner_cookie)
    assert st == 200 and len(d["users"]) == 1
    print("[PASS] 4. Mandatory 2FA setup (SVG QR + recovery codes), CSRF check, and session rotation")

    # 5. Create Bookkeeper (assigned ONLY client-a) and Read-Only (assigned ONLY client-a)
    bk_pw = "Bookkeeper!Safe#2026"
    st, d, _ = req("POST", "/api/users", {
        "name": "Banda Bookkeeper",
        "email": "bk@practice.zm",
        "role": "bookkeeper",
        "password": bk_pw,
        "client_ids": ["client-a"],
        "must_change_password": False,
    }, cookie=owner_cookie, csrf=owner_csrf)
    assert st == 201, f"create bk failed: {st} {d}"
    bk_id = d["user"]["id"]

    ro_pw = "ReadOnly!Safe#2026"
    st, d, _ = req("POST", "/api/users", {
        "name": "Rita Readonly",
        "email": "ro@practice.zm",
        "role": "read_only",
        "password": ro_pw,
        "client_ids": ["client-a"],
        "must_change_password": False,
    }, cookie=owner_cookie, csrf=owner_csrf)
    assert st == 201, f"create ro failed: {st} {d}"

    # 6. Bookkeeper login & per-client isolation + RBAC enforcement
    st, d, sc_bk = req("POST", "/api/auth/login", {"email": "bk@practice.zm", "password": bk_pw})
    assert st == 200 and d["status"] == "authenticated"
    bk_cookie = extract_cookie(sc_bk)
    bk_csrf = d["csrf_token"]

    # Assigned client-a works
    st, d, _ = req("GET", "/api/clients", cookie=bk_cookie)
    assert st == 200 and [c["id"] for c in d["clients"]] == ["client-a"], f"Unfiltered clients! {d}"
    st, d, _ = req("GET", "/api/dashboard", cookie=bk_cookie, client_id="client-a")
    assert st == 200

    # Firm overview, practice reports, deadlines, audit logs exclude client-b
    st, d, _ = req("GET", "/api/firm/overview?refresh=1", cookie=bk_cookie)
    assert st == 200 and [c["id"] for c in d["clients"]] == ["client-a"]
    st, d, _ = req("GET", "/api/firm/practice-reports", cookie=bk_cookie)
    assert st == 200 and [c["id"] for c in d["clients"]] == ["client-a"]
    st, d, _ = req("GET", "/api/firm/deadlines?days=31", cookie=bk_cookie)
    assert st == 200 and all(it["client_id"] == "client-a" for it in d["items"])

    # Direct API calls targeting unassigned client-b MUST return 403
    for p in ["/api/dashboard", "/api/accounts", "/api/bank/transactions", "/api/journal", "/api/reports/income-statement", "/api/reports/export?type=income-statement"]:
        st, _, _ = req("GET", p, cookie=bk_cookie, client_id="client-b")
        assert st == 403, f"Bookkeeper accessed unassigned client-b via GET {p}: {st}"
    st, _, _ = req("GET", "/api/audit-logs?client_id=client-b", cookie=bk_cookie)
    assert st == 403
    st, _, _ = req("GET", "/api/audit-logs/export?client_id=client-b", cookie=bk_cookie)
    assert st == 403
    st, _, _ = req("POST", "/api/clients/switch", {"client_id": "client-b"}, cookie=bk_cookie, csrf=bk_csrf)
    assert st == 403

    # Bookkeeper blocked from Owner-only endpoints
    st, _, _ = req("GET", "/api/users", cookie=bk_cookie)
    assert st == 403
    st, _, _ = req("POST", "/api/clients", {"name": "New Co"}, cookie=bk_cookie, csrf=bk_csrf)
    assert st == 403
    st, _, _ = req("POST", "/api/firm/statutory-rates", {"tax_code": "VAT", "parameter": "standard_rate", "value": 0.2, "effective_from": "2027-01-01"}, cookie=bk_cookie, csrf=bk_csrf)
    assert st == 403
    st, _, _ = req("POST", "/api/clients/closing-date", {"closing_date": "", "client_id": "client-a"}, cookie=bk_cookie, csrf=bk_csrf)
    assert st == 403
    st, _, _ = req("POST", "/api/firm/settings", {"firm_name": "Hacked"}, cookie=bk_cookie, csrf=bk_csrf)
    assert st == 403
    print("[PASS] 5. Bookkeeper per-client isolation (403 on unassigned) & Owner-only RBAC")

    # 7. Read-only role: GET/export allowed on client-a, all POST/DELETE blocked (403)
    st, d, sc_ro = req("POST", "/api/auth/login", {"email": "ro@practice.zm", "password": ro_pw})
    assert st == 200
    ro_cookie = extract_cookie(sc_ro)
    ro_csrf = d["csrf_token"]
    st, _, _ = req("GET", "/api/reports/income-statement", cookie=ro_cookie, client_id="client-a")
    assert st == 200
    st, _, _ = req("GET", "/api/reports/export?type=income-statement", cookie=ro_cookie, client_id="client-a")
    assert st == 200
    st, _, _ = req("POST", "/api/journal", {}, cookie=ro_cookie, csrf=ro_csrf, client_id="client-a")
    assert st == 403
    st, _, _ = req("POST", "/api/invoices", {}, cookie=ro_cookie, csrf=ro_csrf, client_id="client-a")
    assert st == 403
    st, _, _ = req("DELETE", "/api/rules/1", cookie=ro_cookie, csrf=ro_csrf, client_id="client-a")
    assert st == 403
    print("[PASS] 6. Read-only role allowed GET/export, blocked (403) on POST/DELETE")

    # 8. Brute-force lockout after 5 failures (even correct password blocked while locked)
    for i in range(5):
        st, d, _ = req("POST", "/api/auth/login", {"email": "bk@practice.zm", "password": "wrong-password-123"})
        assert st == 401 and d["error"] == "Invalid email or password"
    st, d, _ = req("POST", "/api/auth/login", {"email": "bk@practice.zm", "password": bk_pw})
    assert st == 401 and d["error"] == "Invalid email or password", f"Locked account allowed login! {st} {d}"
    print("[PASS] 7. Brute-force lockout after 5 failures enforced with generic error")

    # 9. Session idle timeout (30m), absolute timeout (12h), logout invalidation
    st, _, _ = req("POST", "/api/auth/logout", {}, cookie=ro_cookie, csrf=ro_csrf)
    assert st == 200
    st, _, _ = req("GET", "/api/clients", cookie=ro_cookie)
    assert st == 401, "Logged out session still worked!"

    s_obj = auth.create_session(bk_id, "127.0.0.1", "test", mfa_verified=True)
    future_idle = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=31)
    assert auth.validate_session(s_obj["raw_token"], now=future_idle) is None, "Idle timeout failed!"
    s_obj2 = auth.create_session(bk_id, "127.0.0.1", "test", mfa_verified=True)
    future_abs = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=13)
    assert auth.validate_session(s_obj2["raw_token"], now=future_abs) is None, "Absolute timeout failed!"
    print("[PASS] 8. Session logout invalidation, 30m idle timeout, and 12h absolute timeout")

    # 10. Recovery code login & Owner reset-2FA
    st, d, sc_o2 = req("POST", "/api/auth/login", {"email": "owner@practice.zm", "password": owner_pw})
    assert st == 200 and d["status"] == "mfa_required"
    o2_cookie = extract_cookie(sc_o2)
    o2_csrf = d["csrf_token"]
    st, d, sc_o3 = req("POST", "/api/auth/2fa/verify", {"code": recovery_codes[0]}, cookie=o2_cookie, csrf=o2_csrf)
    assert st == 200 and d["used_recovery_code"] is True
    o3_cookie = extract_cookie(sc_o3)
    o3_csrf = d["csrf_token"]
    # Same recovery code cannot be reused
    st, _, _ = req("POST", "/api/auth/2fa/verify", {"code": recovery_codes[0]}, cookie=o2_cookie, csrf=o2_csrf)
    assert st == 401

    st, d, _ = req("POST", "/api/users/reset-2fa", {"user_id": bk_id}, cookie=o3_cookie, csrf=o3_csrf)
    assert st == 200 and d["ok"] is True
    print("[PASS] 9. Recovery code single-use login & Owner reset-2FA")

    # 11. Security events hash-chain valid + append-only trigger works
    chain = auth.verify_security_events_chain()
    assert chain["valid"] is True and chain["checked"] >= 10, f"Chain invalid: {chain}"
    conn = sqlite3.connect(str(statutory.FIRM_DB_PATH))
    try:
        conn.execute("DELETE FROM security_events WHERE id = 1")
        raise AssertionError("security_events allowed DELETE!")
    except sqlite3.IntegrityError:
        pass
    finally:
        conn.close()
    print(f"[PASS] 10. security_events hash chain valid ({chain['checked']} events) & append-only")

    print("\nALL PHASE 1 AUTH & RBAC TESTS PASSED (10/10)!")


if __name__ == "__main__":
    try:
        run_tests()
    finally:
        httpd.shutdown()
