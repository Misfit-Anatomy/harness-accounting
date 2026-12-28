"""
Firm-level Authentication, Sessions, TOTP 2FA, RBAC, Per-Client Access,
and Append-Only Hash-Chained Security Events (Python stdlib only).

Stored in `firm.db` via `backend.statutory.FIRM_DB_PATH` (resolved dynamically
so tests overriding `statutory.FIRM_DB_PATH` work seamlessly).
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import struct
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from backend import qrcode_svg
from backend import statutory

# Constants
SESSION_COOKIE_NAME = "harness_session"
IDLE_TIMEOUT_SECONDS = 1800          # 30 minutes
ABSOLUTE_TIMEOUT_SECONDS = 43200     # 12 hours
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15
IP_RATE_LIMIT_MAX = 20
IP_RATE_LIMIT_WINDOW_MIN = 15

VALID_ROLES = ("owner", "admin", "bookkeeper", "read_only", "client_viewer")
ROLES_REQUIRING_2FA = ("owner", "admin")
UNRESTRICTED_CLIENT_ROLES = ("owner", "admin")

SCRYPT_N = 16384
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_DKLEN = 32

AUDIT_GENESIS_HASH = "0" * 64
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Curated common weak passwords (checked case-insensitively)
COMMON_PASSWORDS = frozenset({
    "password", "password1", "password12", "password123", "password1234",
    "password12345", "password123456", "password!123", "passw0rd1234",
    "p@ssword1234", "p@ssw0rd1234", "123456789012", "1234567890123",
    "12345678901234", "123456789101", "111111111111", "000000000000",
    "222222222222", "999999999999", "qwertyuiop12", "qwerty123456",
    "qwertyuiopas", "asdfghjkl123", "zxcvbnm12345", "letmein12345",
    "welcome12345", "welcome123456", "admin1234567", "admin12345678",
    "administrator", "administrator1", "changeme1234", "default12345",
    "iloveyou1234", "monkey123456", "dragon123456", "master123456",
    "sunshine1234", "football1234", "baseball1234", "superman1234",
    "trustno12345", "starwars1234", "access123456", "shadow123456",
    "freedom12345", "secret123456", "correcthorse", "abc123456789",
    "abcdef123456", "abcdefghijkl", "harness12345", "harness123456",
    "harnessadmin", "accounting12", "accounting123", "accounting1234",
    "bookkeeping1", "bookkeeping12", "lusakazambia", "zambia123456",
    "finance12345", "finance123456", "company12345", "office123456",
    "manager12345", "owner1234567", "test12345678", "testing12345",
    "temp12345678", "temporary123", "newpassword1", "newpassword12",
    "mypassword12", "yourpassword", "login1234567", "portal123456",
    "system123456", "server123456", "client123456", "guest1234567",
    "user12345678", "sample123456", "demo12345678", "summer2025!!",
    "summer2026!!", "winter2025!!", "winter2026!!", "spring2026!!",
    "autumn2026!!", "monday123456", "friday123456", "january12345",
    "december1234", "football2026", "liverpool123", "arsenal12345",
    "chelsea12345", "manchester12", "barcelona123", "aaaaaaaaaaaa",
    "bbbbbbbbbbbb", "cccccccccccc", "121212121212", "123123123123",
    "123412341234", "098765432109", "987654321098", "1q2w3e4r5t6y",
    "1qaz2wsx3edc", "qazwsxedcrfv", "zaq12wsxcde3", "qwertyqwerty",
    "passpasspass", "wordwordword", "testtesttest", "adminadmin12",
    "secure123456", "security1234", "private12345", "business1234",
    "invoice12345", "payroll12345", "taxreturn123", "balance12345",
    "ledger123456", "audit1234567", "compliance12", "practice1234",
    "lawfirm12345", "legal1234567", "counsel12345", "attorney1234",
    "partner12345", "director1234", "founder12345", "chanda123456",
    "mutale123456", "banda1234567", "mulenga12345", "mwamba123456",
    "phiri1234567", "tembo1234567", "bwalya123456", "kabwe1234567",
})

# Precomputed dummy hash so failed lookups spend equal scrypt time
_DUMMY_HASH: str | None = None

AUTH_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('owner','admin','bookkeeper','read_only','client_viewer')),
    is_active INTEGER NOT NULL DEFAULT 1,
    totp_secret TEXT,
    totp_enabled INTEGER NOT NULL DEFAULT 0,
    totp_last_step INTEGER NOT NULL DEFAULT 0,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT,
    created_at TEXT NOT NULL,
    last_login_at TEXT,
    must_change_password INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS user_client_access (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    client_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, client_id)
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    token_hash TEXT NOT NULL UNIQUE,
    csrf_token TEXT NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    ip_address TEXT NOT NULL DEFAULT '',
    user_agent TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    mfa_verified INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_token_hash ON sessions(token_hash);

CREATE TABLE IF NOT EXISTS totp_recovery_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code_hash TEXT NOT NULL,
    used_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_recovery_codes_user_id ON totp_recovery_codes(user_id);

CREATE TABLE IF NOT EXISTS login_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ip_address TEXT NOT NULL,
    email TEXT NOT NULL,
    succeeded INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_login_attempts_ip_time ON login_attempts(ip_address, created_at);

CREATE TABLE IF NOT EXISTS security_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    event_type TEXT NOT NULL,
    actor_user_id INTEGER,
    actor_email TEXT NOT NULL DEFAULT '',
    target_user_id INTEGER,
    ip_address TEXT NOT NULL DEFAULT '',
    details_json TEXT NOT NULL DEFAULT '{}',
    prev_hash TEXT NOT NULL,
    row_hash TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS trg_security_events_no_update
BEFORE UPDATE ON security_events
BEGIN
    SELECT RAISE(ABORT, 'security_events table is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_security_events_no_delete
BEFORE DELETE ON security_events
BEGIN
    SELECT RAISE(ABORT, 'security_events table is append-only');
END;
"""


class AuthError(Exception):
    """Structured auth/RBAC error with an HTTP status code."""

    def __init__(self, message: str, status: int = 401, code: str = "AUTH_ERROR") -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def _utc_now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def _utc_iso(dt: datetime.datetime | None = None) -> str:
    d = dt or _utc_now()
    return d.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _parse_iso(val: str | None) -> datetime.datetime | None:
    if not val:
        return None
    s = str(val).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt
    except Exception:
        return None


def _get_firm_conn() -> sqlite3.Connection:
    db_path = Path(statutory.FIRM_DB_PATH)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        conn.execute("PRAGMA journal_mode = WAL;")
    except Exception:
        pass
    return conn


def init_auth_db() -> None:
    """Idempotent creation of auth/RBAC/session/security_events tables in firm.db."""
    conn = _get_firm_conn()
    try:
        conn.executescript(AUTH_SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()


# =============================================================================
# Authenticated Encryption (stdlib HMAC-SHA256 CTR + Encrypt-then-MAC)
# =============================================================================

def _get_encryption_key() -> bytes:
    env_key = os.environ.get("HARNESS_ENCRYPTION_KEY", "").strip()
    if env_key:
        return hashlib.sha256(env_key.encode("utf-8")).digest()
    key_path = Path(statutory.FIRM_DB_PATH).parent / ".auth_secret"
    key_path.parent.mkdir(parents=True, exist_ok=True)
    if key_path.exists():
        raw = key_path.read_bytes().strip()
        if len(raw) >= 32:
            return hashlib.sha256(raw).digest()
    new_key = secrets.token_bytes(32)
    key_path.write_bytes(new_key)
    try:
        os.chmod(key_path, 0o600)
    except OSError:
        pass
    return hashlib.sha256(new_key).digest()


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hmac.new(
            enc_key, nonce + struct.pack(">Q", counter), hashlib.sha256
        ).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def encrypt_secret(plaintext: str) -> str:
    if not plaintext:
        return ""
    master = _get_encryption_key()
    enc_key = hashlib.sha256(b"enc:" + master).digest()
    mac_key = hashlib.sha256(b"mac:" + master).digest()
    nonce = secrets.token_bytes(16)
    pt_bytes = plaintext.encode("utf-8")
    ks = _keystream(enc_key, nonce, len(pt_bytes))
    ct = bytes(a ^ b for a, b in zip(pt_bytes, ks))
    tag = hmac.new(mac_key, b"encv1|" + nonce + ct, hashlib.sha256).digest()
    return f"encv1${nonce.hex()}${ct.hex()}${tag.hex()}"


def decrypt_secret(token: str | None) -> str:
    if not token:
        return ""
    parts = token.split("$")
    if len(parts) != 4 or parts[0] != "encv1":
        raise ValueError("Corrupted encrypted secret format.")
    nonce = bytes.fromhex(parts[1])
    ct = bytes.fromhex(parts[2])
    tag = bytes.fromhex(parts[3])
    master = _get_encryption_key()
    enc_key = hashlib.sha256(b"enc:" + master).digest()
    mac_key = hashlib.sha256(b"mac:" + master).digest()
    expected = hmac.new(mac_key, b"encv1|" + nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("Encrypted secret integrity verification failed.")
    ks = _keystream(enc_key, nonce, len(ct))
    return bytes(a ^ b for a, b in zip(ct, ks)).decode("utf-8")


# =============================================================================
# Password Policy & Scrypt Hashing
# =============================================================================

def validate_password(password: str, email: str = "") -> None:
    if not isinstance(password, str):
        raise ValueError("Password must be a string.")
    if len(password) < 12:
        raise ValueError("Password must be at least 12 characters long.")
    if len(password) > 256:
        raise ValueError("Password must be 256 characters or fewer.")
    lower = password.lower().strip()
    if lower in COMMON_PASSWORDS:
        raise ValueError("This password is too common. Please choose a stronger password.")
    if len(set(lower)) <= 2:
        raise ValueError("Password is too repetitive. Please choose a stronger password.")
    local = (email or "").split("@", 1)[0].strip().lower()
    if len(local) >= 4 and local in lower:
        raise ValueError("Password must not contain your email address.")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_DKLEN,
    )
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    if not stored_hash or not password:
        return False
    try:
        parts = stored_hash.split("$")
        if len(parts) != 6 or parts[0] != "scrypt":
            return False
        n = int(parts[1])
        r = int(parts[2])
        p = int(parts[3])
        salt = bytes.fromhex(parts[4])
        expected = bytes.fromhex(parts[5])
        dk = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=len(expected),
        )
        return hmac.compare_digest(dk, expected)
    except Exception:
        return False


def _get_dummy_hash() -> str:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(secrets.token_urlsafe(24))
    return _DUMMY_HASH


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def generate_temp_password(length: int = 16) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789!@#$%&*"
    while True:
        pwd = "".join(secrets.choice(alphabet) for _ in range(length))
        if (
            any(c.isupper() for c in pwd)
            and any(c.islower() for c in pwd)
            and any(c.isdigit() for c in pwd)
            and any(c in "!@#$%&*" for c in pwd)
        ):
            return pwd


# =============================================================================
# TOTP (RFC 6238) & Recovery Codes
# =============================================================================

def generate_totp_secret() -> str:
    raw = secrets.token_bytes(20)
    return base64.b32encode(raw).decode("ascii").rstrip("=")


def build_totp_uri(email: str, secret: str, issuer: str = "Harness Accounting") -> str:
    label = f"{quote(issuer)}:{quote(email)}"
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"


def _totp_at_step(secret: str, step: int) -> str:
    padded = secret.upper().replace(" ", "")
    padded += "=" * ((8 - len(padded) % 8) % 8)
    key = base64.b32decode(padded, casefold=True)
    counter = struct.pack(">Q", step)
    digest = hmac.new(key, counter, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset: offset + 4])[0] & 0x7FFFFFFF
    return f"{code_int % 1_000_000:06d}"


def verify_totp_code(
    secret: str,
    code: str,
    last_step: int = 0,
    now: float | None = None,
    window: int = 1,
) -> tuple[bool, int]:
    cleaned = re.sub(r"\s+", "", str(code or ""))
    if not (len(cleaned) == 6 and cleaned.isdigit()):
        return False, 0
    ts = time.time() if now is None else now
    current_step = int(ts // 30)
    for delta in range(-window, window + 1):
        step = current_step + delta
        if step <= int(last_step or 0):
            continue
        expected = _totp_at_step(secret, step)
        if hmac.compare_digest(expected, cleaned):
            return True, step
    return False, 0


def generate_recovery_codes(count: int = 8) -> list[str]:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    codes: list[str] = []
    for _ in range(count):
        part1 = "".join(secrets.choice(alphabet) for _ in range(4))
        part2 = "".join(secrets.choice(alphabet) for _ in range(4))
        codes.append(f"{part1}-{part2}")
    return codes


def _hash_recovery_code(code: str) -> str:
    norm = re.sub(r"[^A-Z0-9]", "", code.upper())
    salt = secrets.token_hex(8)
    digest = hashlib.sha256(f"{salt}:{norm}".encode("utf-8")).hexdigest()
    return f"rc1${salt}${digest}"


def _verify_recovery_code(code: str, stored: str) -> bool:
    parts = (stored or "").split("$")
    if len(parts) != 3 or parts[0] != "rc1":
        return False
    norm = re.sub(r"[^A-Z0-9]", "", (code or "").upper())
    digest = hashlib.sha256(f"{parts[1]}:{norm}".encode("utf-8")).hexdigest()
    return hmac.compare_digest(digest, parts[2])


def role_requires_2fa(role: str) -> bool:
    """Optional by default for simple email/password login; set HARNESS_REQUIRE_2FA_FOR_OWNERS=1 to enforce."""
    if os.environ.get("HARNESS_REQUIRE_2FA_FOR_OWNERS", "0").strip() != "1":
        return False
    return str(role or "").lower() in ROLES_REQUIRING_2FA


# =============================================================================
# Security Events (Append-Only Hash-Chained)
# =============================================================================

def _compute_security_event_hash(
    timestamp: str,
    event_type: str,
    actor_user_id: Any,
    actor_email: str,
    target_user_id: Any,
    ip_address: str,
    details_json: str,
    prev_hash: str,
) -> str:
    payload = "|".join([
        timestamp,
        event_type,
        "" if actor_user_id is None else str(actor_user_id),
        actor_email or "",
        "" if target_user_id is None else str(target_user_id),
        ip_address or "",
        details_json or "{}",
        prev_hash or AUDIT_GENESIS_HASH,
    ])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def record_security_event(
    event_type: str,
    actor_user_id: int | None = None,
    actor_email: str = "",
    target_user_id: int | None = None,
    ip_address: str = "",
    details: dict[str, Any] | None = None,
    conn: sqlite3.Connection | None = None,
) -> int:
    owns_conn = conn is None
    if owns_conn:
        init_auth_db()
        conn = _get_firm_conn()
    try:
        ts = _utc_iso()
        ev = str(event_type).strip().upper()
        d_json = json.dumps(details or {}, sort_keys=True)
        prev_row = conn.execute(
            "SELECT row_hash FROM security_events ORDER BY id DESC LIMIT 1"
        ).fetchone()
        prev_hash = prev_row["row_hash"] if prev_row and prev_row["row_hash"] else AUDIT_GENESIS_HASH
        row_hash = _compute_security_event_hash(
            ts, ev, actor_user_id, actor_email, target_user_id, ip_address, d_json, prev_hash
        )
        cur = conn.execute(
            """
            INSERT INTO security_events (
                timestamp, event_type, actor_user_id, actor_email,
                target_user_id, ip_address, details_json, prev_hash, row_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (ts, ev, actor_user_id, actor_email, target_user_id, ip_address, d_json, prev_hash, row_hash),
        )
        if owns_conn:
            conn.commit()
        return int(cur.lastrowid)
    finally:
        if owns_conn:
            conn.close()


def verify_security_events_chain() -> dict[str, Any]:
    init_auth_db()
    conn = _get_firm_conn()
    try:
        rows = conn.execute("SELECT * FROM security_events ORDER BY id ASC").fetchall()
        expected_prev = AUDIT_GENESIS_HASH
        for r in rows:
            if r["prev_hash"] != expected_prev:
                return {"valid": False, "checked": len(rows), "broken_id": r["id"], "reason": "prev_hash mismatch"}
            calc = _compute_security_event_hash(
                r["timestamp"], r["event_type"], r["actor_user_id"], r["actor_email"],
                r["target_user_id"], r["ip_address"], r["details_json"], r["prev_hash"],
            )
            if calc != r["row_hash"]:
                return {"valid": False, "checked": len(rows), "broken_id": r["id"], "reason": "row_hash mismatch"}
            expected_prev = r["row_hash"]
        return {"valid": True, "checked": len(rows), "head_hash": expected_prev}
    finally:
        conn.close()


def get_security_events(
    limit: int = 200,
    event_type: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict[str, Any]]:
    init_auth_db()
    conn = _get_firm_conn()
    try:
        sql = "SELECT * FROM security_events WHERE 1=1 "
        params: list[Any] = []
        if event_type:
            sql += "AND event_type = ? "
            params.append(event_type.strip().upper())
        if start_date:
            sql += "AND substr(timestamp, 1, 10) >= ? "
            params.append(start_date.strip())
        if end_date:
            sql += "AND substr(timestamp, 1, 10) <= ? "
            params.append(end_date.strip())
        sql += "ORDER BY id DESC LIMIT ?"
        params.append(int(limit))
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# =============================================================================
# Roles & Per-Client Access
# =============================================================================

def _fetch_user_client_ids(conn: sqlite3.Connection, user_id: int) -> list[str]:
    rows = conn.execute(
        "SELECT client_id FROM user_client_access WHERE user_id = ? ORDER BY client_id ASC",
        (int(user_id),),
    ).fetchall()
    return [r["client_id"] for r in rows]


def get_allowed_client_ids(user: dict[str, Any] | None) -> set[str] | None:
    """Return None if unrestricted (owner/admin), else a set of assigned client IDs."""
    if not user:
        return set()
    if str(user.get("role") or "").lower() in UNRESTRICTED_CLIENT_ROLES:
        return None
    if "client_ids" in user and user["client_ids"] is not None:
        return set(str(c) for c in user["client_ids"])
    init_auth_db()
    conn = _get_firm_conn()
    try:
        return set(_fetch_user_client_ids(conn, int(user["id"])))
    finally:
        conn.close()


def user_can_access_client(user: dict[str, Any] | None, client_id: str) -> bool:
    if not user:
        return False
    allowed = get_allowed_client_ids(user)
    if allowed is None:
        return True
    return str(client_id) in allowed


def _serialize_user(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    client_ids = _fetch_user_client_ids(conn, int(row["id"]))
    return {
        "id": int(row["id"]),
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "is_active": bool(row["is_active"]),
        "totp_enabled": bool(row["totp_enabled"]),
        "requires_2fa": role_requires_2fa(row["role"]),
        "failed_attempts": int(row["failed_attempts"] or 0),
        "locked_until": row["locked_until"],
        "created_at": row["created_at"],
        "last_login_at": row["last_login_at"],
        "must_change_password": bool(row["must_change_password"]),
        "client_ids": client_ids,
    }


# =============================================================================
# Sessions
# =============================================================================

def create_session(
    user_id: int,
    ip_address: str = "",
    user_agent: str = "",
    mfa_verified: bool = True,
    revoke_session_id: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    owns_conn = conn is None
    if owns_conn:
        init_auth_db()
        conn = _get_firm_conn()
    try:
        now = _utc_now()
        if revoke_session_id:
            conn.execute(
                "UPDATE sessions SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                (_utc_iso(now), revoke_session_id),
            )
        sid = secrets.token_hex(16)
        raw_token = secrets.token_urlsafe(32)
        token_hash = _hash_token(raw_token)
        csrf_token = secrets.token_urlsafe(32)
        expires = now + datetime.timedelta(seconds=ABSOLUTE_TIMEOUT_SECONDS)
        conn.execute(
            """
            INSERT INTO sessions (
                id, token_hash, csrf_token, user_id, ip_address, user_agent,
                created_at, last_seen_at, expires_at, revoked_at, mfa_verified
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
            """,
            (
                sid, token_hash, csrf_token, int(user_id),
                str(ip_address or "")[:64], str(user_agent or "")[:255],
                _utc_iso(now), _utc_iso(now), _utc_iso(expires),
                1 if mfa_verified else 0,
            ),
        )
        if owns_conn:
            conn.commit()
        return {
            "session_id": sid,
            "raw_token": raw_token,
            "csrf_token": csrf_token,
            "expires_at": _utc_iso(expires),
            "mfa_verified": bool(mfa_verified),
        }
    finally:
        if owns_conn:
            conn.close()


def rotate_session(
    old_session_id: str,
    user_id: int,
    ip_address: str = "",
    user_agent: str = "",
    mfa_verified: bool = True,
) -> dict[str, Any]:
    return create_session(
        user_id=user_id,
        ip_address=ip_address,
        user_agent=user_agent,
        mfa_verified=mfa_verified,
        revoke_session_id=old_session_id,
    )


def validate_session(
    raw_token: str | None,
    now: datetime.datetime | None = None,
) -> dict[str, Any] | None:
    if not raw_token:
        return None
    init_auth_db()
    conn = _get_firm_conn()
    try:
        token_hash = _hash_token(raw_token)
        row = conn.execute(
            """
            SELECT s.id AS session_id, s.csrf_token, s.user_id, s.ip_address,
                   s.user_agent, s.created_at AS session_created_at,
                   s.last_seen_at, s.expires_at, s.revoked_at, s.mfa_verified,
                   u.*
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ?
            """,
            (token_hash,),
        ).fetchone()
        if not row:
            return None
        if row["revoked_at"] is not None:
            return None
        if not row["is_active"]:
            return None

        cur = now or _utc_now()
        expires_at = _parse_iso(row["expires_at"])
        last_seen_at = _parse_iso(row["last_seen_at"])
        if not expires_at or cur > expires_at:
            conn.execute("UPDATE sessions SET revoked_at = ? WHERE id = ?", (_utc_iso(cur), row["session_id"]))
            conn.commit()
            return None
        if not last_seen_at or (cur - last_seen_at).total_seconds() > IDLE_TIMEOUT_SECONDS:
            conn.execute("UPDATE sessions SET revoked_at = ? WHERE id = ?", (_utc_iso(cur), row["session_id"]))
            conn.commit()
            return None

        conn.execute(
            "UPDATE sessions SET last_seen_at = ? WHERE id = ?",
            (_utc_iso(cur), row["session_id"]),
        )
        conn.commit()

        user = _serialize_user(conn, row)
        effective_mfa = bool(row["mfa_verified"]) or (not user["totp_enabled"] and not role_requires_2fa(user["role"]))
        return {
            "session_id": row["session_id"],
            "csrf_token": row["csrf_token"],
            "mfa_verified": effective_mfa,
            "expires_at": row["expires_at"],
            "last_seen_at": _utc_iso(cur),
            "user": user,
            "allowed_client_ids": None if user["role"] in UNRESTRICTED_CLIENT_ROLES else set(user["client_ids"]),
        }
    finally:
        conn.close()


def revoke_session(session_id: str) -> None:
    if not session_id:
        return
    init_auth_db()
    conn = _get_firm_conn()
    try:
        conn.execute(
            "UPDATE sessions SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
            (_utc_iso(), session_id),
        )
        conn.commit()
    finally:
        conn.close()


def revoke_all_user_sessions(user_id: int, except_session_id: str | None = None) -> int:
    init_auth_db()
    conn = _get_firm_conn()
    try:
        now_s = _utc_iso()
        if except_session_id:
            cur = conn.execute(
                "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND id != ? AND revoked_at IS NULL",
                (now_s, int(user_id), except_session_id),
            )
        else:
            cur = conn.execute(
                "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (now_s, int(user_id)),
            )
        conn.commit()
        return int(cur.rowcount or 0)
    finally:
        conn.close()


def list_user_sessions(user_id: int, current_session_id: str | None = None) -> list[dict[str, Any]]:
    init_auth_db()
    conn = _get_firm_conn()
    try:
        rows = conn.execute(
            """
            SELECT id, ip_address, user_agent, created_at, last_seen_at, expires_at, mfa_verified
            FROM sessions
            WHERE user_id = ? AND revoked_at IS NULL
            ORDER BY last_seen_at DESC
            """,
            (int(user_id),),
        ).fetchall()
        now = _utc_now()
        out = []
        for r in rows:
            exp = _parse_iso(r["expires_at"])
            seen = _parse_iso(r["last_seen_at"])
            if not exp or now > exp:
                continue
            if not seen or (now - seen).total_seconds() > IDLE_TIMEOUT_SECONDS:
                continue
            out.append({
                "id": r["id"],
                "ip_address": r["ip_address"],
                "user_agent": r["user_agent"],
                "created_at": r["created_at"],
                "last_seen_at": r["last_seen_at"],
                "expires_at": r["expires_at"],
                "mfa_verified": bool(r["mfa_verified"]),
                "is_current": r["id"] == current_session_id,
            })
        return out
    finally:
        conn.close()


# =============================================================================
# First-Run Setup & Login / Brute-Force Protection
# =============================================================================

def has_any_users() -> bool:
    init_auth_db()
    conn = _get_firm_conn()
    try:
        cnt = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        return int(cnt) > 0
    finally:
        conn.close()


def create_first_owner(
    name: str,
    email: str,
    password: str,
    ip_address: str = "",
    user_agent: str = "",
) -> dict[str, Any]:
    init_auth_db()
    clean_name = str(name or "").strip()
    clean_email = str(email or "").strip().lower()
    if not clean_name:
        raise AuthError("Name is required.", status=400, code="INVALID_INPUT")
    if not EMAIL_RE.match(clean_email):
        raise AuthError("A valid email address is required.", status=400, code="INVALID_INPUT")
    try:
        validate_password(password, clean_email)
    except ValueError as exc:
        raise AuthError(str(exc), status=400, code="WEAK_PASSWORD") from exc

    pw_hash = hash_password(password)
    conn = _get_firm_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cnt = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        if int(cnt) > 0:
            conn.rollback()
            raise AuthError("Initial owner setup is already complete.", status=403, code="SETUP_LOCKED")
        now_s = _utc_iso()
        cur = conn.execute(
            """
            INSERT INTO users (
                name, email, password_hash, role, is_active,
                totp_enabled, created_at, last_login_at, must_change_password
            ) VALUES (?, ?, ?, 'owner', 1, 0, ?, ?, 0)
            """,
            (clean_name, clean_email, pw_hash, now_s, now_s),
        )
        uid = int(cur.lastrowid)
        require_mfa = role_requires_2fa("owner")
        session = create_session(
            user_id=uid,
            ip_address=ip_address,
            user_agent=user_agent,
            mfa_verified=not require_mfa,
            conn=conn,
        )
        record_security_event(
            "OWNER_SETUP",
            actor_user_id=uid,
            actor_email=clean_email,
            target_user_id=uid,
            ip_address=ip_address,
            details={"name": clean_name},
            conn=conn,
        )
        row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        user = _serialize_user(conn, row)
        conn.commit()
        return {
            "status": "mfa_setup_required" if require_mfa else "authenticated",
            "user": user,
            "session": session,
        }
    finally:
        conn.close()


def _check_ip_rate_limit(conn: sqlite3.Connection, ip_address: str, now: datetime.datetime) -> bool:
    cutoff = _utc_iso(now - datetime.timedelta(minutes=IP_RATE_LIMIT_WINDOW_MIN))
    cnt = conn.execute(
        "SELECT COUNT(*) AS c FROM login_attempts WHERE ip_address = ? AND succeeded = 0 AND created_at >= ?",
        (str(ip_address or ""), cutoff),
    ).fetchone()["c"]
    return int(cnt) < IP_RATE_LIMIT_MAX


def authenticate_user(
    email: str,
    password: str,
    ip_address: str = "",
    user_agent: str = "",
    old_session_id: str | None = None,
) -> dict[str, Any]:
    init_auth_db()
    clean_email = str(email or "").strip().lower()
    raw_password = str(password or "")
    ip = str(ip_address or "")[:64]
    now = _utc_now()
    now_s = _utc_iso(now)

    conn = _get_firm_conn()
    try:
        if not _check_ip_rate_limit(conn, ip, now):
            record_security_event(
                "LOGIN_RATE_LIMITED",
                actor_email=clean_email,
                ip_address=ip,
                details={"window_minutes": IP_RATE_LIMIT_WINDOW_MIN},
                conn=conn,
            )
            conn.commit()
            raise AuthError(
                "Too many login attempts. Please wait 15 minutes and try again.",
                status=429,
                code="RATE_LIMITED",
            )

        row = conn.execute(
            "SELECT * FROM users WHERE LOWER(email) = ?",
            (clean_email,),
        ).fetchone()

        if not row:
            verify_password(raw_password, _get_dummy_hash())
            conn.execute(
                "INSERT INTO login_attempts (ip_address, email, succeeded, created_at) VALUES (?, ?, 0, ?)",
                (ip, clean_email, now_s),
            )
            record_security_event(
                "LOGIN_FAILED",
                actor_email=clean_email,
                ip_address=ip,
                details={"reason": "unknown_user"},
                conn=conn,
            )
            conn.commit()
            raise AuthError("Invalid email or password", status=401, code="INVALID_CREDENTIALS")

        locked_until = _parse_iso(row["locked_until"])
        if locked_until and now < locked_until:
            verify_password(raw_password, _get_dummy_hash())
            conn.execute(
                "INSERT INTO login_attempts (ip_address, email, succeeded, created_at) VALUES (?, ?, 0, ?)",
                (ip, clean_email, now_s),
            )
            record_security_event(
                "LOGIN_FAILED",
                actor_user_id=int(row["id"]),
                actor_email=clean_email,
                target_user_id=int(row["id"]),
                ip_address=ip,
                details={"reason": "account_locked"},
                conn=conn,
            )
            conn.commit()
            raise AuthError("Invalid email or password", status=401, code="INVALID_CREDENTIALS")

        pw_ok = verify_password(raw_password, row["password_hash"])
        if not pw_ok or not row["is_active"]:
            conn.execute(
                "INSERT INTO login_attempts (ip_address, email, succeeded, created_at) VALUES (?, ?, 0, ?)",
                (ip, clean_email, now_s),
            )
            new_fails = int(row["failed_attempts"] or 0) + 1
            new_lock = None
            if new_fails >= MAX_FAILED_ATTEMPTS:
                new_lock = _utc_iso(now + datetime.timedelta(minutes=LOCKOUT_MINUTES))
            conn.execute(
                "UPDATE users SET failed_attempts = ?, locked_until = ? WHERE id = ?",
                (new_fails, new_lock, int(row["id"])),
            )
            record_security_event(
                "LOGIN_FAILED",
                actor_user_id=int(row["id"]),
                actor_email=clean_email,
                target_user_id=int(row["id"]),
                ip_address=ip,
                details={
                    "reason": "inactive" if not row["is_active"] else "bad_password",
                    "failed_attempts": new_fails,
                },
                conn=conn,
            )
            if new_lock:
                record_security_event(
                    "ACCOUNT_LOCKED",
                    actor_user_id=int(row["id"]),
                    actor_email=clean_email,
                    target_user_id=int(row["id"]),
                    ip_address=ip,
                    details={"locked_until": new_lock, "failed_attempts": new_fails},
                    conn=conn,
                )
            conn.commit()
            raise AuthError("Invalid email or password", status=401, code="INVALID_CREDENTIALS")

        # Success
        conn.execute(
            "INSERT INTO login_attempts (ip_address, email, succeeded, created_at) VALUES (?, ?, 1, ?)",
            (ip, clean_email, now_s),
        )
        conn.execute(
            "UPDATE users SET failed_attempts = 0, locked_until = NULL, last_login_at = ? WHERE id = ?",
            (now_s, int(row["id"])),
        )
        user = _serialize_user(conn, row)
        if user["totp_enabled"]:
            mfa_verified = False
            status_str = "mfa_required"
        elif role_requires_2fa(user["role"]):
            mfa_verified = False
            status_str = "mfa_setup_required"
        else:
            mfa_verified = True
            status_str = "authenticated"

        session = create_session(
            user_id=user["id"],
            ip_address=ip,
            user_agent=user_agent,
            mfa_verified=mfa_verified,
            revoke_session_id=old_session_id,
            conn=conn,
        )
        record_security_event(
            "LOGIN_SUCCESS",
            actor_user_id=user["id"],
            actor_email=user["email"],
            target_user_id=user["id"],
            ip_address=ip,
            details={"mfa_status": status_str},
            conn=conn,
        )
        conn.commit()
        return {"status": status_str, "user": user, "session": session}
    finally:
        conn.close()


# =============================================================================
# 2FA Setup, Verification, Recovery Codes & Disable/Reset
# =============================================================================

def begin_totp_setup(user_id: int) -> dict[str, Any]:
    init_auth_db()
    conn = _get_firm_conn()
    try:
        row = conn.execute("SELECT id, email FROM users WHERE id = ?", (int(user_id),)).fetchone()
        if not row:
            raise AuthError("User not found.", status=404, code="NOT_FOUND")
        secret = generate_totp_secret()
        enc = encrypt_secret(secret)
        conn.execute(
            "UPDATE users SET totp_secret = ?, totp_enabled = 0, totp_last_step = 0 WHERE id = ?",
            (enc, int(user_id)),
        )
        conn.commit()
        uri = build_totp_uri(row["email"], secret)
        qr_svg = qrcode_svg.generate_qr_svg(uri, module_size=5, border=3)
        return {"secret": secret, "otpauth_uri": uri, "qr_svg": qr_svg}
    finally:
        conn.close()


def confirm_totp_setup(
    user_id: int,
    code: str,
    session_id: str,
    ip_address: str = "",
    user_agent: str = "",
) -> dict[str, Any]:
    init_auth_db()
    conn = _get_firm_conn()
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (int(user_id),)).fetchone()
        if not row or not row["totp_secret"]:
            raise AuthError("Two-factor setup has not been started.", status=400, code="MFA_NOT_STARTED")
        secret = decrypt_secret(row["totp_secret"])
        ok, step = verify_totp_code(secret, code, last_step=0)
        if not ok:
            record_security_event(
                "TOTP_SETUP_FAILED",
                actor_user_id=int(row["id"]),
                actor_email=row["email"],
                target_user_id=int(row["id"]),
                ip_address=ip_address,
                conn=conn,
            )
            conn.commit()
            raise AuthError("Invalid verification code. Please try again.", status=400, code="INVALID_TOTP")

        conn.execute(
            "UPDATE users SET totp_enabled = 1, totp_last_step = ? WHERE id = ?",
            (step, int(row["id"])),
        )
        conn.execute("DELETE FROM totp_recovery_codes WHERE user_id = ?", (int(row["id"]),))
        plain_codes = generate_recovery_codes(8)
        for rc in plain_codes:
            conn.execute(
                "INSERT INTO totp_recovery_codes (user_id, code_hash, used_at) VALUES (?, ?, NULL)",
                (int(row["id"]), _hash_recovery_code(rc)),
            )
        new_session = create_session(
            user_id=int(row["id"]),
            ip_address=ip_address,
            user_agent=user_agent,
            mfa_verified=True,
            revoke_session_id=session_id,
            conn=conn,
        )
        record_security_event(
            "TOTP_ENABLED",
            actor_user_id=int(row["id"]),
            actor_email=row["email"],
            target_user_id=int(row["id"]),
            ip_address=ip_address,
            conn=conn,
        )
        updated_row = conn.execute("SELECT * FROM users WHERE id = ?", (int(row["id"]),)).fetchone()
        user = _serialize_user(conn, updated_row)
        conn.commit()
        return {"ok": True, "recovery_codes": plain_codes, "session": new_session, "user": user}
    finally:
        conn.close()


def verify_mfa_challenge(
    user_id: int,
    code: str,
    session_id: str,
    ip_address: str = "",
    user_agent: str = "",
) -> dict[str, Any]:
    init_auth_db()
    conn = _get_firm_conn()
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (int(user_id),)).fetchone()
        if not row or not row["totp_enabled"] or not row["totp_secret"]:
            raise AuthError("Two-factor authentication is not enabled.", status=400, code="MFA_NOT_ENABLED")
        secret = decrypt_secret(row["totp_secret"])
        ok, step = verify_totp_code(secret, code, last_step=int(row["totp_last_step"] or 0))
        used_recovery = False
        if ok:
            conn.execute("UPDATE users SET totp_last_step = ? WHERE id = ?", (step, int(row["id"])))
        else:
            # Try one-time recovery codes
            rc_rows = conn.execute(
                "SELECT id, code_hash FROM totp_recovery_codes WHERE user_id = ? AND used_at IS NULL",
                (int(row["id"]),),
            ).fetchall()
            matched_id = None
            for rcr in rc_rows:
                if _verify_recovery_code(code, rcr["code_hash"]):
                    matched_id = int(rcr["id"])
                    break
            if matched_id is not None:
                conn.execute(
                    "UPDATE totp_recovery_codes SET used_at = ? WHERE id = ?",
                    (_utc_iso(), matched_id),
                )
                used_recovery = True
            else:
                record_security_event(
                    "TOTP_VERIFY_FAILED",
                    actor_user_id=int(row["id"]),
                    actor_email=row["email"],
                    target_user_id=int(row["id"]),
                    ip_address=ip_address,
                    conn=conn,
                )
                conn.commit()
                raise AuthError("Invalid authentication code.", status=401, code="INVALID_TOTP")

        new_session = create_session(
            user_id=int(row["id"]),
            ip_address=ip_address,
            user_agent=user_agent,
            mfa_verified=True,
            revoke_session_id=session_id,
            conn=conn,
        )
        record_security_event(
            "TOTP_RECOVERY_USED" if used_recovery else "TOTP_VERIFIED",
            actor_user_id=int(row["id"]),
            actor_email=row["email"],
            target_user_id=int(row["id"]),
            ip_address=ip_address,
            conn=conn,
        )
        user = _serialize_user(conn, row)
        conn.commit()
        return {"ok": True, "used_recovery_code": used_recovery, "session": new_session, "user": user}
    finally:
        conn.close()


def disable_own_2fa(user_id: int, password: str, ip_address: str = "") -> dict[str, Any]:
    init_auth_db()
    conn = _get_firm_conn()
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (int(user_id),)).fetchone()
        if not row:
            raise AuthError("User not found.", status=404, code="NOT_FOUND")
        if role_requires_2fa(row["role"]):
            raise AuthError("Two-factor authentication is mandatory for Owner and Admin roles.", status=403, code="MFA_REQUIRED")
        if not verify_password(password, row["password_hash"]):
            raise AuthError("Current password is incorrect.", status=401, code="INVALID_PASSWORD")
        conn.execute(
            "UPDATE users SET totp_secret = NULL, totp_enabled = 0, totp_last_step = 0 WHERE id = ?",
            (int(user_id),),
        )
        conn.execute("DELETE FROM totp_recovery_codes WHERE user_id = ?", (int(user_id),))
        record_security_event(
            "TOTP_DISABLED",
            actor_user_id=int(row["id"]),
            actor_email=row["email"],
            target_user_id=int(row["id"]),
            ip_address=ip_address,
            conn=conn,
        )
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


# =============================================================================
# User Management (Owner) & My Account
# =============================================================================

def list_users() -> list[dict[str, Any]]:
    init_auth_db()
    conn = _get_firm_conn()
    try:
        rows = conn.execute("SELECT * FROM users ORDER BY id ASC").fetchall()
        return [_serialize_user(conn, r) for r in rows]
    finally:
        conn.close()


def create_user(
    actor: dict[str, Any],
    name: str,
    email: str,
    role: str,
    password: str | None = None,
    client_ids: list[str] | None = None,
    must_change_password: bool = True,
    ip_address: str = "",
) -> dict[str, Any]:
    init_auth_db()
    clean_name = str(name or "").strip()
    clean_email = str(email or "").strip().lower()
    clean_role = str(role or "bookkeeper").strip().lower()
    if not clean_name:
        raise AuthError("Name is required.", status=400, code="INVALID_INPUT")
    if not EMAIL_RE.match(clean_email):
        raise AuthError("A valid email address is required.", status=400, code="INVALID_INPUT")
    if clean_role not in VALID_ROLES:
        raise AuthError(f"Invalid role: {clean_role}", status=400, code="INVALID_ROLE")

    generated_temp = None
    eff_password = password
    if not eff_password:
        generated_temp = generate_temp_password()
        eff_password = generated_temp
    else:
        try:
            validate_password(eff_password, clean_email)
        except ValueError as exc:
            raise AuthError(str(exc), status=400, code="WEAK_PASSWORD") from exc

    pw_hash = hash_password(eff_password)
    conn = _get_firm_conn()
    try:
        existing = conn.execute("SELECT id FROM users WHERE LOWER(email) = ?", (clean_email,)).fetchone()
        if existing:
            raise AuthError("A user with this email already exists.", status=400, code="DUPLICATE_EMAIL")
        now_s = _utc_iso()
        cur = conn.execute(
            """
            INSERT INTO users (
                name, email, password_hash, role, is_active,
                totp_enabled, created_at, must_change_password
            ) VALUES (?, ?, ?, ?, 1, 0, ?, ?)
            """,
            (clean_name, clean_email, pw_hash, clean_role, now_s, 1 if must_change_password else 0),
        )
        uid = int(cur.lastrowid)
        clean_clients = sorted({str(c).strip() for c in (client_ids or []) if str(c).strip()})
        for cid in clean_clients:
            conn.execute(
                "INSERT OR IGNORE INTO user_client_access (user_id, client_id, created_at) VALUES (?, ?, ?)",
                (uid, cid, now_s),
            )
        record_security_event(
            "USER_CREATED",
            actor_user_id=actor["id"],
            actor_email=actor["email"],
            target_user_id=uid,
            ip_address=ip_address,
            details={"email": clean_email, "role": clean_role, "client_ids": clean_clients},
            conn=conn,
        )
        row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        user = _serialize_user(conn, row)
        conn.commit()
        res: dict[str, Any] = {"user": user}
        if generated_temp is not None:
            res["temporary_password"] = generated_temp
        return res
    finally:
        conn.close()


def update_user(
    actor: dict[str, Any],
    target_id: int,
    name: str | None = None,
    role: str | None = None,
    is_active: bool | None = None,
    client_ids: list[str] | None = None,
    must_change_password: bool | None = None,
    ip_address: str = "",
) -> dict[str, Any]:
    init_auth_db()
    conn = _get_firm_conn()
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (int(target_id),)).fetchone()
        if not row:
            raise AuthError("User not found.", status=404, code="NOT_FOUND")
        old_role = row["role"]
        old_active = bool(row["is_active"])
        old_clients = _fetch_user_client_ids(conn, int(target_id))

        new_name = row["name"] if name is None else str(name).strip()
        if not new_name:
            raise AuthError("Name cannot be empty.", status=400, code="INVALID_INPUT")
        new_role = old_role if role is None else str(role).strip().lower()
        if new_role not in VALID_ROLES:
            raise AuthError(f"Invalid role: {new_role}", status=400, code="INVALID_ROLE")
        new_active = old_active if is_active is None else bool(is_active)
        new_mcp = bool(row["must_change_password"]) if must_change_password is None else bool(must_change_password)

        # Prevent removing or deactivating the last active owner
        if old_role == "owner" and (new_role != "owner" or not new_active):
            owner_cnt = conn.execute(
                "SELECT COUNT(*) AS c FROM users WHERE role = 'owner' AND is_active = 1"
            ).fetchone()["c"]
            if int(owner_cnt) <= 1:
                raise AuthError("Cannot demote or deactivate the last active Owner.", status=400, code="LAST_OWNER")

        conn.execute(
            "UPDATE users SET name = ?, role = ?, is_active = ?, must_change_password = ? WHERE id = ?",
            (new_name, new_role, 1 if new_active else 0, 1 if new_mcp else 0, int(target_id)),
        )

        if not new_active:
            conn.execute(
                "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (_utc_iso(), int(target_id)),
            )

        if client_ids is not None:
            new_clients = sorted({str(c).strip() for c in client_ids if str(c).strip()})
            conn.execute("DELETE FROM user_client_access WHERE user_id = ?", (int(target_id),))
            now_s = _utc_iso()
            for cid in new_clients:
                conn.execute(
                    "INSERT OR IGNORE INTO user_client_access (user_id, client_id, created_at) VALUES (?, ?, ?)",
                    (int(target_id), cid, now_s),
                )
            if new_clients != old_clients:
                record_security_event(
                    "CLIENT_ASSIGNMENT_CHANGED",
                    actor_user_id=actor["id"],
                    actor_email=actor["email"],
                    target_user_id=int(target_id),
                    ip_address=ip_address,
                    details={"before": old_clients, "after": new_clients},
                    conn=conn,
                )

        if new_role != old_role:
            record_security_event(
                "ROLE_CHANGED",
                actor_user_id=actor["id"],
                actor_email=actor["email"],
                target_user_id=int(target_id),
                ip_address=ip_address,
                details={"before": old_role, "after": new_role},
                conn=conn,
            )

        if new_active != old_active:
            record_security_event(
                "USER_ACTIVATED" if new_active else "USER_DEACTIVATED",
                actor_user_id=actor["id"],
                actor_email=actor["email"],
                target_user_id=int(target_id),
                ip_address=ip_address,
                details={"email": row["email"]},
                conn=conn,
            )

        updated = conn.execute("SELECT * FROM users WHERE id = ?", (int(target_id),)).fetchone()
        user = _serialize_user(conn, updated)
        conn.commit()
        return user
    finally:
        conn.close()


def reset_user_password(
    actor: dict[str, Any],
    target_id: int,
    new_password: str | None = None,
    ip_address: str = "",
) -> dict[str, Any]:
    init_auth_db()
    conn = _get_firm_conn()
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (int(target_id),)).fetchone()
        if not row:
            raise AuthError("User not found.", status=404, code="NOT_FOUND")
        temp_pwd = new_password or generate_temp_password()
        try:
            validate_password(temp_pwd, row["email"])
        except ValueError as exc:
            raise AuthError(str(exc), status=400, code="WEAK_PASSWORD") from exc
        pw_hash = hash_password(temp_pwd)
        conn.execute(
            """
            UPDATE users
            SET password_hash = ?, must_change_password = 1, failed_attempts = 0, locked_until = NULL
            WHERE id = ?
            """,
            (pw_hash, int(target_id)),
        )
        conn.execute(
            "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
            (_utc_iso(), int(target_id)),
        )
        record_security_event(
            "PASSWORD_RESET_BY_OWNER",
            actor_user_id=actor["id"],
            actor_email=actor["email"],
            target_user_id=int(target_id),
            ip_address=ip_address,
            details={"target_email": row["email"]},
            conn=conn,
        )
        conn.commit()
        return {"ok": True, "temporary_password": temp_pwd}
    finally:
        conn.close()


def reset_user_2fa(
    actor: dict[str, Any],
    target_id: int,
    ip_address: str = "",
) -> dict[str, Any]:
    init_auth_db()
    conn = _get_firm_conn()
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (int(target_id),)).fetchone()
        if not row:
            raise AuthError("User not found.", status=404, code="NOT_FOUND")
        conn.execute(
            "UPDATE users SET totp_secret = NULL, totp_enabled = 0, totp_last_step = 0 WHERE id = ?",
            (int(target_id),),
        )
        conn.execute("DELETE FROM totp_recovery_codes WHERE user_id = ?", (int(target_id),))
        conn.execute(
            "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
            (_utc_iso(), int(target_id)),
        )
        record_security_event(
            "TOTP_RESET_BY_OWNER",
            actor_user_id=actor["id"],
            actor_email=actor["email"],
            target_user_id=int(target_id),
            ip_address=ip_address,
            details={"target_email": row["email"]},
            conn=conn,
        )
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


def change_own_password(
    user: dict[str, Any],
    current_password: str,
    new_password: str,
    current_session_id: str,
    ip_address: str = "",
) -> dict[str, Any]:
    init_auth_db()
    conn = _get_firm_conn()
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (int(user["id"]),)).fetchone()
        if not row:
            raise AuthError("User not found.", status=404, code="NOT_FOUND")
        if not verify_password(current_password, row["password_hash"]):
            raise AuthError("Current password is incorrect.", status=401, code="INVALID_PASSWORD")
        if new_password == current_password:
            raise AuthError("New password must differ from your current password.", status=400, code="SAME_PASSWORD")
        try:
            validate_password(new_password, row["email"])
        except ValueError as exc:
            raise AuthError(str(exc), status=400, code="WEAK_PASSWORD") from exc
        pw_hash = hash_password(new_password)
        conn.execute(
            "UPDATE users SET password_hash = ?, must_change_password = 0 WHERE id = ?",
            (pw_hash, int(row["id"])),
        )
        # Revoke all OTHER sessions on password change
        conn.execute(
            "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND id != ? AND revoked_at IS NULL",
            (_utc_iso(), int(row["id"]), current_session_id),
        )
        record_security_event(
            "PASSWORD_CHANGED",
            actor_user_id=int(row["id"]),
            actor_email=row["email"],
            target_user_id=int(row["id"]),
            ip_address=ip_address,
            conn=conn,
        )
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()
