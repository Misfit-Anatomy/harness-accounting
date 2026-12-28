"""
Harness Accounting - Local HTTP & REST API Server.
Uses only Python's standard library (`http.server`, `sqlite3`, `csv`, `json`, `zipfile`, `xml`)
so it runs 100% offline with zero external package installation required.
"""

import io
import os
import csv
import hmac
import json
import base64
import datetime
import traceback
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

from backend import auth
from backend import database as db
from backend import online_services as online
from backend.xlsx_utils import read_xlsx_bytes, write_xlsx_bytes


PUBLIC_API_ROUTES: frozenset[tuple[str, str]] = frozenset({
    ("GET", "/api/health"),
    ("GET", "/api/auth/status"),
    ("POST", "/api/auth/setup-owner"),
    ("POST", "/api/auth/login"),
})

MFA_ALLOWED_API_ROUTES: frozenset[tuple[str, str]] = frozenset({
    ("GET", "/api/auth/me"),
    ("POST", "/api/auth/logout"),
    ("POST", "/api/auth/2fa/setup"),
    ("POST", "/api/auth/2fa/verify-setup"),
    ("POST", "/api/auth/2fa/verify"),
    ("POST", "/api/auth/change-password"),
})

PASSWORD_CHANGE_ALLOWED_ROUTES: frozenset[tuple[str, str]] = frozenset({
    ("GET", "/api/auth/me"),
    ("POST", "/api/auth/logout"),
    ("POST", "/api/auth/change-password"),
    ("POST", "/api/auth/2fa/setup"),
    ("POST", "/api/auth/2fa/verify-setup"),
    ("POST", "/api/auth/2fa/verify"),
})

OWNER_ONLY_POST_PATHS: frozenset[str] = frozenset({
    "/api/users",
    "/api/users/update",
    "/api/users/reset-password",
    "/api/users/reset-2fa",
    "/api/firm/settings",
    "/api/firm/backup-gdrive",
    "/api/clients",
    "/api/statutory/rates",
    "/api/statutory/rates/toggle",
    "/api/statutory/brackets",
    "/api/statutory/brackets/toggle",
    "/api/firm/statutory-rates",
    "/api/firm/statutory-rates/metadata",
    "/api/clients/closing-date",
})


FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


def _detect_columns(headers: list[str]) -> dict[str, int | None]:
    """Heuristically guess Date, Description, Payee, Reference, Amount, Debit, Credit columns."""
    mapping: dict[str, int | None] = {
        "date": None,
        "description": None,
        "payee": None,
        "reference": None,
        "amount": None,
        "debit": None,
        "credit": None,
    }
    for idx, h in enumerate(headers):
        hl = (h or "").strip().lower()
        if mapping["date"] is None and any(k in hl for k in ("date", "posted", "trans dt", "tx_date")):
            mapping["date"] = idx
        elif mapping["description"] is None and any(k in hl for k in ("description", "memo", "narrative", "details", "particulars", "merchant")):
            mapping["description"] = idx
        elif mapping["payee"] is None and any(k in hl for k in ("payee", "vendor", "customer", "counterparty", "name")):
            mapping["payee"] = idx
        elif mapping["reference"] is None and any(k in hl for k in ("ref", "check", "cheque", "id", "number")):
            mapping["reference"] = idx
        elif mapping["amount"] is None and hl in ("amount", "amt", "net amount", "transaction amount", "value"):
            mapping["amount"] = idx
        elif mapping["debit"] is None and any(k in hl for k in ("debit", "withdrawal", "money out", "paid out", "outflow", "charge")):
            mapping["debit"] = idx
        elif mapping["credit"] is None and any(k in hl for k in ("credit", "deposit", "money in", "paid in", "inflow", "payment received")):
            mapping["credit"] = idx

    # Fallbacks if headers are generic
    if mapping["date"] is None and len(headers) >= 1:
        mapping["date"] = 0
    if mapping["description"] is None and len(headers) >= 2:
        mapping["description"] = 1
    if mapping["amount"] is None and mapping["debit"] is None and len(headers) >= 3:
        mapping["amount"] = len(headers) - 1
    return mapping


def _parse_uploaded_statement(filename: str, content_b64: str) -> dict:
    raw_bytes = base64.b64decode(content_b64)
    lower = filename.lower()
    rows: list[list[str]] = []

    if lower.endswith((".pdf", ".png", ".jpg", ".jpeg", ".webp")):
        return online.ai_extract_pdf_or_image_statement(filename, content_b64)

    if lower.endswith(".xlsx"):
        rows = read_xlsx_bytes(raw_bytes)
    else:
        # Decode text (UTF-8 with BOM or Latin-1 fallback)
        try:
            text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw_bytes.decode("latin-1")

        # Sniff delimiter (comma, semicolon, tab)
        sample = text[:4096]
        dialect_delim = ","
        if "\t" in sample and sample.count("\t") > sample.count(","):
            dialect_delim = "\t"
        elif ";" in sample and sample.count(";") > sample.count(","):
            dialect_delim = ";"

        reader = csv.reader(io.StringIO(text), delimiter=dialect_delim)
        for r in reader:
            cleaned = [c.strip() for c in r]
            if any(c != "" for c in cleaned):
                rows.append(cleaned)

    if not rows:
        raise ValueError("The uploaded file appears to be empty.")

    # Find header row (first row with at least 2 non-empty cells)
    header_idx = 0
    for i, r in enumerate(rows[:10]):
        non_empty = [c for c in r if c != ""]
        if len(non_empty) >= 2 and any(
            any(k in c.lower() for k in ("date", "desc", "amount", "debit", "credit", "memo", "detail"))
            for c in non_empty
        ):
            header_idx = i
            break

    headers = rows[header_idx]
    data_rows = rows[header_idx + 1 :]
    suggested_map = _detect_columns(headers)

    return {
        "filename": filename,
        "headers": headers,
        "suggested_mapping": suggested_map,
        "preview_rows": data_rows[:15],
        "all_rows": data_rows,
        "total_rows": len(data_rows),
    }


class AccountingRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        # Quiet clean logging
        pass

    def send_response(self, code: int, message: str | None = None) -> None:
        self._response_sent = True
        super().send_response(code, message)

    def handle_one_request(self) -> None:
        """
        Top-level request lifecycle guard: ensures NO unhandled exception ever drops
        the socket without sending a valid HTTP JSON error response (prevents ERR_EMPTY_RESPONSE).
        """
        self._response_sent = False
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception as exc:
            traceback.print_exc()
            if not getattr(self, "_response_sent", False):
                try:
                    self._send_json({"error": f"Internal server error: {exc}"}, status=500)
                except Exception:
                    self.close_connection = True

    def _send_json(self, data: dict | list, status: int = 200, extra_headers: list[tuple[str, str]] | None = None) -> None:
        body = json.dumps(data, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers:
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _is_https_request(self) -> bool:
        if os.environ.get("HARNESS_COOKIE_SECURE", "").strip() == "1":
            return True
        proto = (self.headers.get("X-Forwarded-Proto") or "").strip().lower() if hasattr(self, "headers") and self.headers else ""
        return proto == "https"

    def _get_client_ip(self) -> str:
        if hasattr(self, "client_address") and self.client_address:
            return str(self.client_address[0])
        return "127.0.0.1"

    def _get_user_agent(self) -> str:
        if hasattr(self, "headers") and self.headers:
            return str(self.headers.get("User-Agent") or "")[:255]
        return ""

    def _get_session_cookie(self) -> str | None:
        raw_cookie = (self.headers.get("Cookie") or "") if hasattr(self, "headers") and self.headers else ""
        if not raw_cookie:
            return None
        jar = SimpleCookie()
        try:
            jar.load(raw_cookie)
        except Exception:
            return None
        morsel = jar.get(auth.SESSION_COOKIE_NAME)
        return morsel.value if morsel else None

    def _build_session_cookie_header(self, raw_token: str) -> tuple[str, str]:
        parts = [
            f"{auth.SESSION_COOKIE_NAME}={raw_token}",
            "Path=/",
            "HttpOnly",
            "SameSite=Lax",
            f"Max-Age={auth.ABSOLUTE_TIMEOUT_SECONDS}",
        ]
        if self._is_https_request():
            parts.append("Secure")
        return ("Set-Cookie", "; ".join(parts))

    def _build_clear_cookie_header(self) -> tuple[str, str]:
        parts = [
            f"{auth.SESSION_COOKIE_NAME}=",
            "Path=/",
            "HttpOnly",
            "SameSite=Lax",
            "Max-Age=0",
        ]
        if self._is_https_request():
            parts.append("Secure")
        return ("Set-Cookie", "; ".join(parts))

    def _is_auth_enabled(self) -> bool:
        return os.environ.get("HARNESS_AUTH_ENABLED", "0").strip() == "1"

    def _authenticate_and_authorize(self, method: str, path: str) -> bool:
        """
        Central deny-by-default auth, CSRF, MFA, password-change, and role gate.
        When HARNESS_AUTH_ENABLED != '1' (local design mode), bypasses login cleanly.
        """
        self._current_session = None
        self._current_user = None
        self._allowed_client_ids = None

        if not self._is_auth_enabled():
            self._current_user = {
                "id": 0,
                "name": "Local Owner",
                "email": "local@harness",
                "role": "owner",
                "is_active": True,
                "must_change_password": False,
            }
            self._allowed_client_ids = None
            return True

        if (method, path) in PUBLIC_API_ROUTES:
            return True

        raw_tok = self._get_session_cookie()
        sess = auth.validate_session(raw_tok)
        if not sess:
            self._send_json({"error": "Authentication required", "code": "UNAUTHENTICATED"}, status=401)
            return False

        user = sess["user"]
        self._current_session = sess
        self._current_user = user
        self._allowed_client_ids = sess["allowed_client_ids"]

        # CSRF check on every state-changing request
        if method in ("POST", "PUT", "PATCH", "DELETE"):
            sent_csrf = (self.headers.get("X-CSRF-Token") or "").strip() if hasattr(self, "headers") and self.headers else ""
            if not sent_csrf or not hmac.compare_digest(sent_csrf, sess["csrf_token"]):
                self._send_json({"error": "Invalid or missing CSRF token", "code": "CSRF_FAILED"}, status=403)
                return False

        # Enforce MFA gate before accessing any app data
        if not sess["mfa_verified"]:
            if (method, path) not in MFA_ALLOWED_API_ROUTES:
                self._send_json(
                    {"error": "Two-factor authentication required", "code": "MFA_REQUIRED"},
                    status=403,
                )
                return False
            return True

        # Enforce forced password change
        if user.get("must_change_password"):
            if (method, path) not in PASSWORD_CHANGE_ALLOWED_ROUTES:
                self._send_json(
                    {"error": "Password change required", "code": "PASSWORD_CHANGE_REQUIRED"},
                    status=403,
                )
                return False
            return True

        role = str(user.get("role") or "").lower()

        # Client viewer role is reserved for a future portal
        if role == "client_viewer" and not path.startswith("/api/auth/"):
            self._send_json({"error": "Access denied for client viewer role", "code": "FORBIDDEN"}, status=403)
            return False

        # Owner-only endpoints
        if (method == "GET" and path == "/api/users") or (path.startswith("/api/users/") or path in OWNER_ONLY_POST_PATHS and method != "GET"):
            if path.startswith("/api/users") and role != "owner":
                self._send_json({"error": "Owner permission required", "code": "FORBIDDEN"}, status=403)
                return False
            if method != "GET" and path in OWNER_ONLY_POST_PATHS and role not in ("owner", "admin"):
                self._send_json({"error": "Owner permission required", "code": "FORBIDDEN"}, status=403)
                return False
            if method != "GET" and path in ("/api/users", "/api/users/update", "/api/users/reset-password", "/api/users/reset-2fa") and role != "owner":
                self._send_json({"error": "Owner permission required", "code": "FORBIDDEN"}, status=403)
                return False

        # Read-only role cannot mutate anything outside /api/auth/*
        if role == "read_only" and method in ("POST", "PUT", "PATCH", "DELETE") and not path.startswith("/api/auth/"):
            self._send_json({"error": "Read-only users cannot modify records", "code": "FORBIDDEN"}, status=403)
            return False

        # Bookkeeper cannot delete clients, change statutory rates, unlock periods, or manage firm settings/users
        if role == "bookkeeper" and method in ("POST", "PUT", "PATCH", "DELETE"):
            if path in OWNER_ONLY_POST_PATHS or path.startswith("/api/users"):
                self._send_json({"error": "Insufficient role permissions", "code": "FORBIDDEN"}, status=403)
                return False

        return True

    def _require_client_access(self, client_id: str) -> bool:
        user = getattr(self, "_current_user", None)
        if not user:
            self._send_json({"error": "Authentication required"}, status=401)
            return False
        if not auth.user_can_access_client(user, str(client_id)):
            self._send_json({"error": "Access denied to this client", "code": "CLIENT_FORBIDDEN"}, status=403)
            return False
        return True

    def _resolve_authorized_client_id(self, explicit_id: str | None = None) -> str | None:
        """
        Resolves the client ID for a client-scoped API request and enforces per-client ACL.
        Raises AuthError(403) if an explicit ID is unauthorized or the user has no assigned clients.
        """
        user = getattr(self, "_current_user", None)
        allowed = getattr(self, "_allowed_client_ids", None)
        req_id = (explicit_id or "").strip() or self._get_request_client_id()
        if req_id:
            if not auth.user_can_access_client(user, req_id):
                raise auth.AuthError("Access denied to this client", status=403, code="CLIENT_FORBIDDEN")
            return req_id

        reg = db.load_registry()
        active_id = reg.get("active_client_id")
        if allowed is None:
            return active_id
        if active_id and active_id in allowed:
            return active_id
        if allowed:
            return sorted(allowed)[0]
        raise auth.AuthError("No clients are assigned to your account.", status=403, code="NO_ASSIGNED_CLIENTS")

    def _filter_registry_for_user(self, reg: dict) -> dict:
        allowed = getattr(self, "_allowed_client_ids", None)
        if allowed is None:
            return reg
        filtered_clients = [c for c in reg.get("clients", []) if c.get("id") in allowed]
        out = dict(reg)
        out["clients"] = filtered_clients
        if db.MY_FIRM_ID not in allowed:
            out["my_firm"] = None
        if out.get("active_client_id") not in allowed:
            out["active_client_id"] = filtered_clients[0]["id"] if filtered_clients else (db.MY_FIRM_ID if db.MY_FIRM_ID in allowed else "")
        return out

    def _send_bytes(self, content: bytes, content_type: str, filename: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(content)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        def qval(key: str, default: str = "") -> str:
            vals = qs.get(key)
            return vals[0] if vals else default

        if path.startswith("/api/"):
            try:
                if not self._authenticate_and_authorize("GET", path):
                    return
                self._handle_api_get(path, qval)
            except auth.AuthError as exc:
                self._send_json({"error": exc.message, "code": exc.code}, status=exc.status)
            except Exception as exc:
                traceback.print_exc()
                self._send_json({"error": str(exc)}, status=400)
            return

        # Serve static frontend files
        if path == "/" or path == "":
            file_path = FRONTEND_DIR / "index.html"
        else:
            rel = path.lstrip("/")
            file_path = (FRONTEND_DIR / rel).resolve()
            if not str(file_path).startswith(str(FRONTEND_DIR.resolve())):
                self.send_error(403, "Forbidden")
                return

        if not file_path.exists() or not file_path.is_file():
            file_path = FRONTEND_DIR / "index.html"

        ext = file_path.suffix.lower()
        mime = MIME_TYPES.get(ext, "application/octet-stream")
        content = file_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(content)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_header("Allow", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Client-Id, X-CSRF-Token")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if not self._authenticate_and_authorize("POST", path):
                return
            body = self._read_json_body()
            self._handle_api_post(path, body)
        except auth.AuthError as exc:
            self._send_json({"error": exc.message, "code": exc.code}, status=exc.status)
        except ValueError as exc:
            self._send_json({"error": str(exc)}, status=400)
        except Exception as exc:
            traceback.print_exc()
            self._send_json({"error": str(exc)}, status=500)

    def do_PUT(self) -> None:
        parsed = urlparse(self.path)
        if not self._authenticate_and_authorize("PUT", parsed.path):
            return
        self._send_json({"error": f"Unknown PUT endpoint: {parsed.path}"}, status=404)

    def do_PATCH(self) -> None:
        parsed = urlparse(self.path)
        if not self._authenticate_and_authorize("PATCH", parsed.path):
            return
        self._send_json({"error": f"Unknown PATCH endpoint: {parsed.path}"}, status=404)

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if not self._authenticate_and_authorize("DELETE", path):
                return
            # Drain any optional request body so HTTP/1.1 connections never reset
            length = int(self.headers.get("Content-Length") or 0)
            if length > 0:
                self.rfile.read(length)
            self._handle_api_delete(path)
        except auth.AuthError as exc:
            self._send_json({"error": exc.message, "code": exc.code}, status=exc.status)
        except ValueError as exc:
            self._send_json({"error": str(exc)}, status=400)
        except Exception as exc:
            traceback.print_exc()
            self._send_json({"error": str(exc)}, status=500)

    def _get_request_client_id(self) -> str | None:
        hdr = (self.headers.get("X-Client-Id") or "").strip() if hasattr(self, "headers") and self.headers else ""
        return hdr or None

    def _get_active_company(self, reg: dict) -> dict:
        aid = self._get_request_client_id()
        if not aid and hasattr(self, "_current_user") and self._current_user:
            aid = self._resolve_authorized_client_id()
        if not aid:
            aid = reg.get("active_client_id")
        if aid == db.MY_FIRM_ID and reg.get("my_firm"):
            return reg["my_firm"]
        return next(
            (c for c in reg["clients"] if c["id"] == aid),
            reg["clients"][0] if reg["clients"] else reg.get("my_firm"),
        )

    # ==========================================================================
    # GET API Handlers
    # ==========================================================================
    def _handle_api_get(self, path: str, qval) -> None:
        # Public endpoints
        if path == "/api/health":
            self._send_json({"ok": True, "service": "harness-accounting"})
            return

        if path == "/api/auth/status":
            if not self._is_auth_enabled():
                self._send_json({
                    "authenticated": True,
                    "auth_disabled": True,
                    "setup_required": False,
                    "mfa_verified": True,
                    "mfa_setup_required": False,
                    "must_change_password": False,
                    "user": None,
                    "csrf_token": "",
                })
                return
            has_users = auth.has_any_users()
            sess = auth.validate_session(self._get_session_cookie())
            if not sess:
                self._send_json({
                    "authenticated": False,
                    "setup_required": not has_users,
                })
                return
            self._send_json({
                "authenticated": True,
                "setup_required": False,
                "mfa_verified": sess["mfa_verified"],
                "mfa_setup_required": (not sess["mfa_verified"] and not sess["user"]["totp_enabled"] and auth.role_requires_2fa(sess["user"]["role"])),
                "must_change_password": sess["user"]["must_change_password"],
                "user": sess["user"],
                "csrf_token": sess["csrf_token"],
            })
            return

        if path == "/api/auth/me":
            sess = self._current_session
            self._send_json({
                "user": sess["user"],
                "csrf_token": sess["csrf_token"],
                "mfa_verified": sess["mfa_verified"],
                "mfa_setup_required": (not sess["mfa_verified"] and not sess["user"]["totp_enabled"] and auth.role_requires_2fa(sess["user"]["role"])),
                "must_change_password": sess["user"]["must_change_password"],
                "expires_at": sess["expires_at"],
            })
            return

        if path == "/api/auth/sessions":
            sess = self._current_session
            self._send_json({
                "sessions": auth.list_user_sessions(sess["user"]["id"], current_session_id=sess["session_id"]),
            })
            return

        if path == "/api/users":
            self._send_json({"users": auth.list_users()})
            return

        if path == "/api/clients":
            reg = db.load_registry()
            self._send_json(self._filter_registry_for_user(reg))
            return

        if path == "/api/firm/overview":
            force = qval("refresh", "0") == "1"
            self._send_json(db.get_firm_overview(force_refresh=force, allowed_client_ids=self._allowed_client_ids))
            return

        if path == "/api/firm/practice-reports":
            today = datetime.date.today()
            start_date = qval("start_date", f"{today.year}-01-01")
            end_date = qval("end_date", today.isoformat())
            self._send_json(db.get_practice_report(start_date, end_date, allowed_client_ids=self._allowed_client_ids))
            return

        if path == "/api/firm/deadlines":
            days = int(qval("days", "14"))
            self._send_json(db.get_firm_upcoming_deadlines(days_ahead=days, allowed_client_ids=self._allowed_client_ids))
            return

        if path == "/api/firm/storage-status":
            if self._current_user["role"] not in ("owner", "admin"):
                self._send_json({"error": "Owner permission required", "code": "FORBIDDEN"}, status=403)
                return
            self._send_json(db.get_storage_and_backup_status())
            return

        if path == "/api/firm/statutory-rates":
            self._send_json(db.statutory.list_statutory_rates())
            return

        if path == "/api/audit-logs":
            limit = int(qval("limit", "200"))
            entity_type = qval("entity_type", "") or None
            entity_id = qval("entity_id", "") or None
            action = qval("action", "") or None
            user_id = qval("user_id", "") or None
            start_date = qval("start_date", "") or None
            end_date = qval("end_date", "") or None
            target_client_id = qval("client_id", "")
            scope = qval("scope", "")

            if scope == "firm" or target_client_id == "all":
                logs = db.get_firm_audit_logs(
                    client_id=target_client_id or "all",
                    user_id=user_id,
                    action=action,
                    entity_type=entity_type,
                    start_date=start_date,
                    end_date=end_date,
                    limit=limit,
                    allowed_client_ids=self._allowed_client_ids,
                )
            elif target_client_id:
                if target_client_id == "security":
                    if self._allowed_client_ids is not None:
                        self._send_json({"error": "Owner permission required", "code": "FORBIDDEN"}, status=403)
                        return
                    logs = db.get_firm_audit_logs(client_id="security", user_id=user_id, action=action, entity_type=entity_type, start_date=start_date, end_date=end_date, limit=limit, allowed_client_ids=None)
                else:
                    if not self._require_client_access(target_client_id):
                        return
                    target_conn = db.get_conn(target_client_id)
                    try:
                        logs = db.get_audit_logs(target_conn, limit=limit, entity_type=entity_type, entity_id=entity_id, action=action, user_id=user_id, start_date=start_date, end_date=end_date)
                    finally:
                        target_conn.close()
            else:
                cid = self._resolve_authorized_client_id()
                target_conn = db.get_conn(cid)
                try:
                    logs = db.get_audit_logs(target_conn, limit=limit, entity_type=entity_type, entity_id=entity_id, action=action, user_id=user_id, start_date=start_date, end_date=end_date)
                finally:
                    target_conn.close()
            self._send_json({"logs": logs})
            return

        if path == "/api/audit-logs/export":
            target_client_id = qval("client_id", "") or "all"
            if target_client_id not in ("all", "security") and not self._require_client_access(target_client_id):
                return
            if target_client_id == "security" and self._allowed_client_ids is not None:
                self._send_json({"error": "Owner permission required", "code": "FORBIDDEN"}, status=403)
                return
            filename, csv_bytes = db.export_firm_audit_logs_csv(
                client_id=target_client_id,
                user_id=qval("user_id", "") or None,
                action=qval("action", "") or None,
                entity_type=qval("entity_type", "") or None,
                start_date=qval("start_date", "") or None,
                end_date=qval("end_date", "") or None,
                allowed_client_ids=self._allowed_client_ids,
            )
            self._send_bytes(csv_bytes, "text/csv; charset=utf-8", filename)
            return

        if path == "/api/reports/napsa-2026-impact":
            cid = self._resolve_authorized_client_id(qval("client_id", "") or None)
            self._send_json(db.get_napsa_2026_ceiling_impact_report(client_id=cid))
            return

        authorized_cid = self._resolve_authorized_client_id()
        conn = db.get_conn(authorized_cid)
        try:
            if path == "/api/dashboard":
                today = datetime.date.today().isoformat()
                year_start = f"{datetime.date.today().year}-01-01"
                pnl = db.get_income_statement(conn, year_start, today)
                bs = db.get_balance_sheet(conn, today)

                # Bank & Credit Card accounts with current balances and unmatched count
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
                total_cash = 0.0
                for b in bank_accounts_raw:
                    bal = db._normal_balance(b["type"], float(b["dr"]), float(b["cr"]))
                    if b["subtype"] == "Bank":
                        total_cash = round(total_cash + bal, 2)
                    unmatched_cnt = conn.execute(
                        "SELECT COUNT(*) AS c FROM bank_transactions WHERE bank_account_id = ? AND status = 'unmatched'",
                        (b["id"],),
                    ).fetchone()["c"]
                    bank_accounts.append(
                        {
                            "id": b["id"],
                            "code": b["code"],
                            "name": b["name"],
                            "type": b["type"],
                            "subtype": b["subtype"],
                            "balance": bal,
                            "unmatched_count": unmatched_cnt,
                        }
                    )

                unmatched_total = sum(b["unmatched_count"] for b in bank_accounts)
                open_invoices = conn.execute(
                    "SELECT COUNT(*) AS cnt, COALESCE(SUM(total - amount_paid), 0.0) AS amt FROM invoices WHERE status = 'sent'"
                ).fetchone()
                open_bills = conn.execute(
                    "SELECT COUNT(*) AS cnt, COALESCE(SUM(total - amount_paid), 0.0) AS amt FROM bills WHERE status = 'open'"
                ).fetchone()

                recent_jes = conn.execute(
                    """
                    SELECT
                        je.id, je.entry_date, je.reference, je.memo, je.payee, je.source_type,
                        COALESCE(SUM(jl.debit), 0.0) AS total_amount
                    FROM journal_entries je
                    LEFT JOIN journal_lines jl ON jl.journal_entry_id = je.id
                    GROUP BY je.id
                    ORDER BY je.entry_date DESC, je.id DESC
                    LIMIT 10
                    """
                ).fetchall()

                self._send_json(
                    {
                        "total_cash": total_cash,
                        "ytd_revenue": pnl["total_revenue"],
                        "ytd_expenses": round(pnl["total_cogs"] + pnl["total_operating_expenses"], 2),
                        "ytd_net_income": pnl["net_income"],
                        "net_margin_pct": pnl["net_margin_pct"],
                        "total_assets": bs["total_assets"],
                        "total_liabilities": bs["total_liabilities"],
                        "total_equity": bs["total_equity"],
                        "is_balanced": bs["is_balanced"],
                        "unmatched_bank_count": unmatched_total,
                        "open_invoices_count": open_invoices["cnt"],
                        "open_invoices_amount": round(float(open_invoices["amt"]), 2),
                        "open_bills_count": open_bills["cnt"],
                        "open_bills_amount": round(float(open_bills["amt"]), 2),
                        "bank_accounts": bank_accounts,
                        "recent_entries": [dict(r) for r in recent_jes],
                        "top_expenses": sorted(pnl["operating_expenses"], key=lambda x: x["amount"], reverse=True)[:6],
                    }
                )
                return

            if path == "/api/accounts":
                rows = conn.execute(
                    """
                    SELECT
                        a.*,
                        COALESCE(SUM(jl.debit), 0.0) AS total_debit,
                        COALESCE(SUM(jl.credit), 0.0) AS total_credit,
                        COUNT(jl.id) AS tx_count
                    FROM accounts a
                    LEFT JOIN journal_lines jl ON jl.account_id = a.id
                    GROUP BY a.id
                    ORDER BY a.code ASC
                    """
                ).fetchall()
                out = []
                for r in rows:
                    d = dict(r)
                    d["balance"] = db._normal_balance(r["type"], float(r["total_debit"]), float(r["total_credit"]))
                    out.append(d)
                self._send_json({"accounts": out})
                return

            if path == "/api/bank/transactions":
                bank_acc_id = qval("bank_account_id")
                status = qval("status", "all")
                search = qval("search", "").strip()

                sql = """
                    SELECT
                        bt.*,
                        ba.code AS bank_account_code,
                        ba.name AS bank_account_name,
                        sa.code AS suggested_account_code,
                        sa.name AS suggested_account_name,
                        cr.name AS rule_name
                    FROM bank_transactions bt
                    JOIN accounts ba ON ba.id = bt.bank_account_id
                    LEFT JOIN accounts sa ON sa.id = bt.suggested_account_id
                    LEFT JOIN categorization_rules cr ON cr.id = bt.matched_rule_id
                    WHERE 1=1
                """
                params = []
                if bank_acc_id:
                    sql += " AND bt.bank_account_id = ?"
                    params.append(int(bank_acc_id))
                if status and status != "all":
                    sql += " AND bt.status = ?"
                    params.append(status)
                if search:
                    q = f"%{search}%"
                    sql += " AND (bt.description LIKE ? OR bt.payee LIKE ? OR bt.reference LIKE ? OR bt.memo LIKE ?)"
                    params.extend([q, q, q, q])

                sql += " ORDER BY bt.tx_date DESC, bt.id DESC"
                rows = conn.execute(sql, params).fetchall()
                items = []
                for r in rows:
                    d = dict(r)
                    try:
                        d["splits"] = json.loads(d.get("splits_json") or "[]")
                    except Exception:
                        d["splits"] = []
                    items.append(d)

                # Counts per status for tabs
                cnt_sql = "SELECT status, COUNT(*) AS cnt FROM bank_transactions"
                cnt_params = []
                if bank_acc_id:
                    cnt_sql += " WHERE bank_account_id = ?"
                    cnt_params.append(int(bank_acc_id))
                cnt_sql += " GROUP BY status"
                counts = {"unmatched": 0, "categorized": 0, "excluded": 0}
                for cr in conn.execute(cnt_sql, cnt_params).fetchall():
                    counts[cr["status"]] = cr["cnt"]

                self._send_json({"transactions": items, "counts": counts})
                return

            if path == "/api/rules":
                rows = conn.execute(
                    """
                    SELECT
                        r.*,
                        a.code AS account_code,
                        a.name AS account_name
                    FROM categorization_rules r
                    JOIN accounts a ON a.id = r.target_account_id
                    ORDER BY r.priority ASC, r.id ASC
                    """
                ).fetchall()
                self._send_json({"rules": [dict(r) for r in rows]})
                return

            if path == "/api/journal":
                start_date = qval("start_date", "2000-01-01")
                end_date = qval("end_date", "2099-12-31")
                entries = conn.execute(
                    """
                    SELECT * FROM journal_entries
                    WHERE entry_date >= ? AND entry_date <= ?
                    ORDER BY entry_date DESC, id DESC
                    """,
                    (start_date, end_date),
                ).fetchall()
                lines_raw = conn.execute(
                    """
                    SELECT
                        jl.*,
                        a.code AS account_code,
                        a.name AS account_name,
                        a.type AS account_type
                    FROM journal_lines jl
                    JOIN accounts a ON a.id = jl.account_id
                    ORDER BY jl.id ASC
                    """
                ).fetchall()
                by_je: dict[int, list[dict]] = {}
                for lr in lines_raw:
                    by_je.setdefault(lr["journal_entry_id"], []).append(dict(lr))

                out = []
                for e in entries:
                    ed = dict(e)
                    jlines = by_je.get(e["id"], [])
                    ed["lines"] = jlines
                    ed["total_debit"] = round(sum(float(x["debit"]) for x in jlines), 2)
                    ed["total_credit"] = round(sum(float(x["credit"]) for x in jlines), 2)
                    out.append(ed)
                self._send_json({"entries": out})
                return

            if path == "/api/invoices":
                rows = conn.execute("SELECT * FROM invoices ORDER BY issue_date DESC, id DESC").fetchall()
                out = []
                for r in rows:
                    d = dict(r)
                    d["items"] = json.loads(d.get("items_json") or "[]")
                    out.append(d)
                self._send_json({"invoices": out})
                return

            if path == "/api/bills":
                rows = conn.execute("SELECT * FROM bills ORDER BY issue_date DESC, id DESC").fetchall()
                out = []
                for r in rows:
                    d = dict(r)
                    d["items"] = json.loads(d.get("items_json") or "[]")
                    out.append(d)
                self._send_json({"bills": out})
                return

            if path == "/api/reports/income-statement":
                today = datetime.date.today()
                start_date = qval("start_date", f"{today.year}-01-01")
                end_date = qval("end_date", today.isoformat())
                data = db.get_income_statement(conn, start_date, end_date)
                self._send_json(data)
                return

            if path == "/api/reports/balance-sheet":
                today = datetime.date.today().isoformat()
                as_of_date = qval("as_of_date", today)
                data = db.get_balance_sheet(conn, as_of_date)
                self._send_json(data)
                return

            if path == "/api/reports/trial-balance":
                today = datetime.date.today().isoformat()
                as_of_date = qval("as_of_date", today)
                data = db.get_trial_balance(conn, as_of_date)
                self._send_json(data)
                return

            if path == "/api/reports/transaction-schedule":
                today = datetime.date.today()
                start_date = qval("start_date", f"{today.year}-01-01")
                end_date = qval("end_date", today.isoformat())
                acc_id_str = qval("account_id", "")
                acc_id = int(acc_id_str) if acc_id_str else None
                search = qval("search", "")
                group_by = qval("group_by", "account")
                data = db.get_transaction_schedule(
                    conn,
                    start_date=start_date,
                    end_date=end_date,
                    account_id=acc_id,
                    search=search,
                    group_by=group_by,
                )
                self._send_json(data)
                return

            if path == "/api/bank/reconciliation":
                today = datetime.date.today().isoformat()
                acc_id_str = qval("bank_account_id", "")
                acc_id = int(acc_id_str) if acc_id_str else None
                stmt_date = qval("statement_date", today)
                self._send_json(db.get_reconciliation_workspace(conn, acc_id, stmt_date))
                return

            if path == "/api/reports/cash-flow":
                today = datetime.date.today()
                start_date = qval("start_date", f"{today.year}-01-01")
                end_date = qval("end_date", today.isoformat())
                self._send_json(db.get_cash_flow_statement(conn, start_date, end_date))
                return

            if path == "/api/reports/aging":
                today = datetime.date.today().isoformat()
                as_of_date = qval("as_of_date", today)
                self._send_json(db.get_aging_report(conn, as_of_date))
                return

            if path == "/api/tax/summary":
                today = datetime.date.today()
                start_date = qval("start_date", f"{today.year}-01-01")
                end_date = qval("end_date", today.isoformat())
                self._send_json(db.get_zra_tax_summary(conn, start_date, end_date))
                return

            if path == "/api/statutory/rates":
                rates = db.get_all_statutory_rates(conn)
                brackets = db.get_all_paye_brackets(conn)
                profile = db.get_client_tax_profile(conn)
                firm_stat = db.statutory.list_statutory_rates()
                wht_mappings = db.get_wht_account_mappings(conn)
                self._send_json(
                    {
                        "rates": rates,
                        "brackets": brackets,
                        "client_profile": profile,
                        "firm_statutory": firm_stat,
                        "wht_mappings": wht_mappings,
                    }
                )
                return

            if path == "/api/firm/statutory-rates":
                self._send_json(db.statutory.list_statutory_rates())
                return

            if path == "/api/firm/storage-status":
                self._send_json(db.get_storage_and_backup_status())
                return

            if path == "/api/client/wht-mappings":
                self._send_json(
                    {
                        "mappings": db.get_wht_account_mappings(conn),
                        "categories": [
                            {"code": c[0], "label": c[1], "parameter": c[2]}
                            for c in db.statutory.WHT_CATEGORIES
                        ],
                    }
                )
                return

            if path == "/api/reports/napsa-2026-impact":
                cid = qval("client_id", "") or None
                self._send_json(db.get_napsa_2026_ceiling_impact_report(client_id=cid))
                return

            if path == "/api/compliance/calendar":
                today = datetime.date.today()
                yr = int(qval("year", str(today.year)))
                mo = int(qval("month", str(today.month)))
                self._send_json(db.get_client_compliance_calendar(conn, yr, mo))
                return

            if path == "/api/firm/deadlines":
                days = int(qval("days", "14"))
                self._send_json(db.get_firm_upcoming_deadlines(days_ahead=days))
                return

            if path == "/api/wht-receivable":
                self._send_json(db.get_wht_receivable_certificates(conn))
                return

            if path == "/api/customer-credits":
                self._send_json(db.get_customer_credits(conn))
                return

            if path == "/api/fx/revaluation-preview":
                as_of = qval("as_of_date", datetime.date.today().isoformat())
                curr = qval("currency", "USD")
                rate = float(qval("closing_fx_rate", "0") or 0.0)
                self._send_json(db.get_fx_revaluation_preview(conn, as_of, curr, rate))
                return

            if path == "/api/audit-logs":
                limit = int(qval("limit", "200"))
                entity_type = qval("entity_type", "") or None
                entity_id = qval("entity_id", "") or None
                action = qval("action", "") or None
                user_id = qval("user_id", "") or None
                start_date = qval("start_date", "") or None
                end_date = qval("end_date", "") or None
                target_client_id = qval("client_id", "")
                scope = qval("scope", "")

                if scope == "firm" or target_client_id == "all":
                    logs = db.get_firm_audit_logs(
                        client_id=target_client_id or "all",
                        user_id=user_id,
                        action=action,
                        entity_type=entity_type,
                        start_date=start_date,
                        end_date=end_date,
                        limit=limit,
                    )
                elif target_client_id:
                    target_conn = db.get_conn(target_client_id)
                    try:
                        logs = db.get_audit_logs(
                            target_conn,
                            limit=limit,
                            entity_type=entity_type,
                            entity_id=entity_id,
                            action=action,
                            user_id=user_id,
                            start_date=start_date,
                            end_date=end_date,
                        )
                    finally:
                        target_conn.close()
                else:
                    logs = db.get_audit_logs(
                        conn,
                        limit=limit,
                        entity_type=entity_type,
                        entity_id=entity_id,
                        action=action,
                        user_id=user_id,
                        start_date=start_date,
                        end_date=end_date,
                    )
                self._send_json({"logs": logs})
                return

            if path == "/api/audit-logs/export":
                target_client_id = qval("client_id", "") or "all"
                entity_type = qval("entity_type", "") or None
                action = qval("action", "") or None
                user_id = qval("user_id", "") or None
                start_date = qval("start_date", "") or None
                end_date = qval("end_date", "") or None
                filename, csv_bytes = db.export_firm_audit_logs_csv(
                    client_id=target_client_id,
                    user_id=user_id,
                    action=action,
                    entity_type=entity_type,
                    start_date=start_date,
                    end_date=end_date,
                )
                self._send_bytes(csv_bytes, "text/csv; charset=utf-8", filename)
                return

            if path == "/api/payroll/advances":
                self._send_json(db.get_staff_advances(conn))
                return

            if path == "/api/employees":
                active_only = qval("active_only", "1") != "0"
                self._send_json({"employees": db.get_employees(conn, active_only=active_only)})
                return

            if path == "/api/payroll/runs":
                limit = int(qval("limit", "50"))
                self._send_json({"runs": db.get_payroll_runs(conn, limit=limit)})
                return

            if path == "/api/payroll/runs/export":
                run_id = int(qval("run_id", "0"))
                if not run_id:
                    raise ValueError("run_id query parameter is required.")
                filename, csv_bytes = db.export_payroll_run_csv(conn, run_id)
                self._send_bytes(csv_bytes, "text/csv; charset=utf-8", filename)
                return

            if path == "/api/fixed-assets":
                self._send_json(db.get_fixed_assets(conn))
                return

            if path == "/api/accounting/reclassify-lines":
                today = datetime.date.today()
                start_date = qval("start_date", f"{today.year}-01-01")
                end_date = qval("end_date", today.isoformat())
                acc_id_str = qval("account_id", "")
                acc_id = int(acc_id_str) if acc_id_str else None
                search = qval("search", "")
                self._send_json(db.get_reclassify_lines(conn, start_date, end_date, acc_id, search))
                return

            if path == "/api/reports/management-pack":
                today = datetime.date.today()
                start_date = qval("start_date", f"{today.year}-01-01")
                end_date = qval("end_date", today.isoformat())
                self._send_json(db.get_management_pack(conn, start_date, end_date))
                return

            if path == "/api/reports/export":
                self._handle_report_export(conn, qval)
                return

            if path == "/api/online/settings":
                self._send_json(online.get_online_settings())
                return

            if path == "/api/online/fx":
                reg = db.load_registry()
                active_client = self._get_active_company(reg)
                base_curr = qval("base", active_client.get("currency") or "ZMW")
                refresh = qval("refresh", "0") == "1"
                self._send_json(online.get_fx_rates(base_currency=base_curr, force_refresh=refresh))
                return

            if path == "/api/online/snapshot":
                reg = db.load_registry()
                active_client = self._get_active_company(reg)
                snap = online.export_client_snapshot(conn, active_client)
                self._send_bytes(
                    json.dumps(snap, indent=2).encode("utf-8"),
                    "application/json; charset=utf-8",
                    f"{active_client['id']}_cloud_backup.json",
                )
                return

            if path == "/api/sample-bank-csv":
                today = datetime.date.today()
                ym = f"{today.year}-{today.month:02d}"
                csv_text = "\n".join(
                    [
                        "Date,Description,Payee,Reference,Amount",
                        f"{ym}-03,STRIPE TRANSFER - CLIENT RETAINER,BrightSide Media,ACH-501,6400.00",
                        f"{ym}-05,GOOGLE WORKSPACE SUBSCRIPTION,Google,CARD-901,-144.00",
                        f"{ym}-07,WEWORK COWORKING MEMBERSHIP,WeWork,ACH-509,-1850.00",
                        f"{ym}-11,DELTA AIR LINES CLIENT VISIT,Delta Air Lines,CARD-912,-485.20",
                        f"{ym}-14,STARBUCKS COFFEE TEAM MTG,Starbucks,CARD-918,-36.40",
                        f"{ym}-18,CLIENT INVOICE PAYMENT ACH,Summit Architecture,ACH-522,4250.00",
                        f"{ym}-20,VERIZON FIBER BUSINESS INTERNET,Verizon,AUTOPAY,-165.00",
                        f"{ym}-24,MONTHLY MAINTENANCE FEE,Chase Bank,FEE-01,-15.00",
                    ]
                )
                self._send_bytes(
                    csv_text.encode("utf-8"),
                    "text/csv; charset=utf-8",
                    f"Sample_Bank_Statement_{ym}.csv",
                )
                return

            self._send_json({"error": f"Unknown endpoint: {path}"}, status=404)
        finally:
            conn.close()

    # ==========================================================================
    # Report Export Handler (.xlsx and .csv)
    # ==========================================================================
    def _handle_report_export(self, conn, qval) -> None:
        report_type = qval("type", "income-statement")
        fmt = qval("format", "xlsx").lower()
        today = datetime.date.today()
        start_date = qval("start_date", f"{today.year}-01-01")
        end_date = qval("end_date", today.isoformat())
        as_of_date = qval("as_of_date", today.isoformat())

        reg = db.load_registry()
        active_client = self._get_active_company(reg)
        client_name = active_client["name"]

        rows: list[list] = []
        sheet_title = "Report"
        file_stem = "Report"

        if report_type == "practice-summary":
            pr = db.get_practice_report(start_date, end_date)
            sheet_title = "Practice Summary"
            file_stem = f"Practice_Summary_{start_date}_to_{end_date}"
            rows.append([reg.get("firm_name", "Harness Accounting Practice")])
            rows.append(["CROSS-CLIENT PRACTICE SUMMARY & FEES BILLED"])
            rows.append([f"Period: {start_date} to {end_date}"])
            rows.append([])
            rows.append(["Client Name", "Status", "Currency", "FYE", "Revenue", "Expenses", "Net Income", "Net Margin %", "Cash in Bank", "Items to Review"])
            for c in pr["clients"]:
                rows.append([
                    c["name"],
                    c["status"],
                    c["currency"],
                    c["fiscal_year_end"],
                    c["revenue"],
                    c["expenses"],
                    c["net_income"],
                    c["net_margin_pct"],
                    c["cash_in_bank"],
                    c["items_to_review"],
                ])
            t = pr["totals"]
            rows.append(["TOTAL ALL CLIENTS", "", "", "", t["revenue"], t["expenses"], t["net_income"], "", t["cash_in_bank"], t["items_to_review"]])
            rows.append([])
            rows.append(["FEES BILLED TO CLIENTS (FROM MY FIRM'S INVOICES)"])
            rows.append(["Client / Customer", "Invoices Count", "Total Billed", "Amount Paid", "Balance Due", "Last Invoice Date"])
            for f in pr["fees_billed"]["by_client"]:
                rows.append([
                    f["customer_name"],
                    f["invoice_count"],
                    f["total_billed"],
                    f["amount_paid"],
                    f["balance_due"],
                    f["last_invoice_date"],
                ])
            fb = pr["fees_billed"]
            rows.append(["TOTAL FEES BILLED", "", fb["total_billed"], fb["total_collected"], fb["total_outstanding"], ""])

        elif report_type == "income-statement":
            pnl = db.get_income_statement(conn, start_date, end_date)
            sheet_title = "Income Statement"
            file_stem = f"Income_Statement_{start_date}_to_{end_date}"
            rows.append([client_name])
            rows.append(["INCOME STATEMENT (PROFIT & LOSS)"])
            rows.append([f"Period: {start_date} to {end_date}"])
            rows.append(["Account", "Amount"])
            rows.append(["REVENUE", ""])
            for r in pnl["revenue"]:
                rows.append([f"  {r['code']} - {r['name']}", r["amount"]])
            rows.append(["TOTAL REVENUE", pnl["total_revenue"]])
            rows.append(["", ""])
            if pnl["cogs"]:
                rows.append(["COST OF GOODS SOLD", ""])
                for r in pnl["cogs"]:
                    rows.append([f"  {r['code']} - {r['name']}", r["amount"]])
                rows.append(["TOTAL COST OF GOODS SOLD", pnl["total_cogs"]])
                rows.append(["GROSS PROFIT", pnl["gross_profit"]])
                rows.append(["", ""])
            rows.append(["OPERATING EXPENSES", ""])
            for r in pnl["operating_expenses"]:
                rows.append([f"  {r['code']} - {r['name']}", r["amount"]])
            rows.append(["TOTAL OPERATING EXPENSES", pnl["total_operating_expenses"]])
            rows.append(["", ""])
            rows.append(["NET INCOME", pnl["net_income"]])

        elif report_type == "balance-sheet":
            bs = db.get_balance_sheet(conn, as_of_date)
            sheet_title = "Balance Sheet"
            file_stem = f"Balance_Sheet_as_of_{as_of_date}"
            rows.append([client_name])
            rows.append(["BALANCE SHEET"])
            rows.append([f"As of {as_of_date}"])
            rows.append(["Account", "Balance"])
            rows.append(["ASSETS", ""])
            for r in bs["assets"]:
                rows.append([f"  {r['code']} - {r['name']}", r["amount"]])
            rows.append(["TOTAL ASSETS", bs["total_assets"]])
            rows.append(["", ""])
            rows.append(["LIABILITIES", ""])
            for r in bs["liabilities"]:
                rows.append([f"  {r['code']} - {r['name']}", r["amount"]])
            rows.append(["TOTAL LIABILITIES", bs["total_liabilities"]])
            rows.append(["", ""])
            rows.append(["EQUITY", ""])
            for r in bs["equity"]:
                rows.append([f"  {r['code']} - {r['name']}", r["amount"]])
            rows.append(["TOTAL EQUITY", bs["total_equity"]])
            rows.append(["", ""])
            rows.append(["TOTAL LIABILITIES & EQUITY", bs["total_liabilities_and_equity"]])

        elif report_type == "trial-balance":
            tb = db.get_trial_balance(conn, as_of_date)
            sheet_title = "Trial Balance"
            file_stem = f"Trial_Balance_as_of_{as_of_date}"
            rows.append([client_name])
            rows.append(["TRIAL BALANCE"])
            rows.append([f"As of {as_of_date}"])
            rows.append(["Account", "Type", "Debit", "Credit"])
            for r in tb["lines"]:
                rows.append([f"{r['code']} - {r['name']}", r["type"], r["debit"], r["credit"]])
            rows.append(["TOTAL", "", tb["total_debit"], tb["total_credit"]])

        elif report_type == "financial-package":
            # Multi-sheet Excel workbook with Income Statement, Balance Sheet, Trial Balance, and Transaction Schedule!
            pnl = db.get_income_statement(conn, start_date, end_date)
            bs = db.get_balance_sheet(conn, end_date)
            tb = db.get_trial_balance(conn, end_date)
            sched = db.get_transaction_schedule(conn, start_date, end_date, group_by="account")

            pnl_rows = [
                [client_name],
                ["INCOME STATEMENT"],
                [f"Period: {start_date} to {end_date}"],
                ["Account", "Amount"],
                ["REVENUE", ""],
                *[[f"  {r['code']} - {r['name']}", r["amount"]] for r in pnl["revenue"]],
                ["TOTAL REVENUE", pnl["total_revenue"]],
                ["", ""],
                ["COST OF GOODS SOLD", ""],
                *[[f"  {r['code']} - {r['name']}", r["amount"]] for r in pnl["cogs"]],
                ["TOTAL COGS", pnl["total_cogs"]],
                ["GROSS PROFIT", pnl["gross_profit"]],
                ["", ""],
                ["OPERATING EXPENSES", ""],
                *[[f"  {r['code']} - {r['name']}", r["amount"]] for r in pnl["operating_expenses"]],
                ["TOTAL OPERATING EXPENSES", pnl["total_operating_expenses"]],
                ["", ""],
                ["NET INCOME", pnl["net_income"]],
            ]
            bs_rows = [
                [client_name],
                ["BALANCE SHEET"],
                [f"As of {end_date}"],
                ["Account", "Balance"],
                ["ASSETS", ""],
                *[[f"  {r['code']} - {r['name']}", r["amount"]] for r in bs["assets"]],
                ["TOTAL ASSETS", bs["total_assets"]],
                ["", ""],
                ["LIABILITIES", ""],
                *[[f"  {r['code']} - {r['name']}", r["amount"]] for r in bs["liabilities"]],
                ["TOTAL LIABILITIES", bs["total_liabilities"]],
                ["", ""],
                ["EQUITY", ""],
                *[[f"  {r['code']} - {r['name']}", r["amount"]] for r in bs["equity"]],
                ["TOTAL EQUITY", bs["total_equity"]],
                ["TOTAL LIABILITIES & EQUITY", bs["total_liabilities_and_equity"]],
            ]
            tb_rows = [
                [client_name],
                ["TRIAL BALANCE"],
                [f"As of {end_date}"],
                ["Account", "Type", "Debit", "Credit"],
                *[[f"{r['code']} - {r['name']}", r["type"], r["debit"], r["credit"]] for r in tb["lines"]],
                ["TOTAL", "", tb["total_debit"], tb["total_credit"]],
            ]
            sched_rows = [
                [client_name],
                ["TRANSACTION SCHEDULE (GENERAL LEDGER)"],
                [f"Period: {start_date} to {end_date}"],
                ["Date", "Ref", "Source", "Account", "Payee", "Description", "Offset Account", "Debit", "Credit", "Running Balance"],
                *[
                    [
                        it["entry_date"],
                        it["reference"],
                        it["source_type"],
                        f"{it['account_code']} - {it['account_name']}",
                        it["payee"],
                        it["description"],
                        it["offset_account"],
                        it["debit"],
                        it["credit"],
                        it["running_balance"],
                    ]
                    for it in sched["items"]
                ],
                ["TOTAL", "", "", "", "", "", "", sched["total_debit"], sched["total_credit"], ""],
            ]
            xlsx_bytes = write_xlsx_bytes(
                [
                    {"name": "Income Statement", "rows": pnl_rows},
                    {"name": "Balance Sheet", "rows": bs_rows},
                    {"name": "Trial Balance", "rows": tb_rows},
                    {"name": "Transaction Schedule", "rows": sched_rows},
                ]
            )
            self._send_bytes(
                xlsx_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                f"Financial_Package_{start_date}_to_{end_date}.xlsx",
            )
            return

        else:
            acc_id_str = qval("account_id", "")
            acc_id = int(acc_id_str) if acc_id_str else None
            search = qval("search", "")
            group_by = qval("group_by", "account")
            sched = db.get_transaction_schedule(
                conn,
                start_date=start_date,
                end_date=end_date,
                account_id=acc_id,
                search=search,
                group_by=group_by,
            )
            sheet_title = "Transaction Schedule"
            file_stem = f"Transaction_Schedule_{start_date}_to_{end_date}"
            rows.append([client_name])
            rows.append(["TRANSACTION SCHEDULE"])
            rows.append([f"Period: {start_date} to {end_date}"])
            rows.append(
                ["Date", "Ref", "Source", "Account", "Payee", "Description", "Offset Account", "Debit", "Credit", "Signed Amount", "Running Balance"]
            )
            for it in sched["items"]:
                rows.append(
                    [
                        it["entry_date"],
                        it["reference"],
                        it["source_type"],
                        f"{it['account_code']} - {it['account_name']}",
                        it["payee"],
                        it["description"],
                        it["offset_account"],
                        it["debit"],
                        it["credit"],
                        it["signed_amount"],
                        it["running_balance"],
                    ]
                )
            rows.append(["TOTAL", "", "", "", "", "", "", sched["total_debit"], sched["total_credit"], "", ""])

        if fmt == "csv":
            sio = io.StringIO()
            writer = csv.writer(sio)
            for r in rows:
                writer.writerow(r)
            self._send_bytes(sio.getvalue().encode("utf-8"), "text/csv; charset=utf-8", f"{file_stem}.csv")
        else:
            xlsx_bytes = write_xlsx_bytes([{"name": sheet_title, "rows": rows}])
            self._send_bytes(
                xlsx_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                f"{file_stem}.xlsx",
            )

    # ==========================================================================
    # POST API Handlers
    # ==========================================================================
    def _handle_api_post(self, path: str, body: dict) -> None:
        # ---- Auth & Session endpoints (no client DB needed) ----
        ip = self._get_client_ip()
        ua = self._get_user_agent()

        if path == "/api/auth/setup-owner":
            res = auth.create_first_owner(
                name=body.get("name", ""),
                email=body.get("email", ""),
                password=body.get("password", ""),
                ip_address=ip,
                user_agent=ua,
            )
            sess = res["session"]
            self._send_json(
                {
                    "ok": True,
                    "status": res["status"],
                    "user": res["user"],
                    "csrf_token": sess["csrf_token"],
                    "mfa_verified": sess["mfa_verified"],
                    "mfa_setup_required": res["status"] == "mfa_setup_required",
                },
                status=201,
                extra_headers=[self._build_session_cookie_header(sess["raw_token"])],
            )
            return

        if path == "/api/auth/login":
            old_sess = auth.validate_session(self._get_session_cookie())
            res = auth.authenticate_user(
                email=body.get("email", ""),
                password=body.get("password", ""),
                ip_address=ip,
                user_agent=ua,
                old_session_id=old_sess["session_id"] if old_sess else None,
            )
            sess = res["session"]
            self._send_json(
                {
                    "ok": True,
                    "status": res["status"],
                    "user": res["user"],
                    "csrf_token": sess["csrf_token"],
                    "mfa_verified": sess["mfa_verified"],
                    "mfa_setup_required": res["status"] == "mfa_setup_required",
                    "must_change_password": res["user"]["must_change_password"],
                },
                extra_headers=[self._build_session_cookie_header(sess["raw_token"])],
            )
            return

        if path == "/api/auth/logout":
            sess = self._current_session
            if sess:
                auth.revoke_session(sess["session_id"])
                auth.record_security_event(
                    "LOGOUT",
                    actor_user_id=sess["user"]["id"],
                    actor_email=sess["user"]["email"],
                    target_user_id=sess["user"]["id"],
                    ip_address=ip,
                )
            self._send_json({"ok": True}, extra_headers=[self._build_clear_cookie_header()])
            return

        if path == "/api/auth/logout-all":
            sess = self._current_session
            count = auth.revoke_all_user_sessions(sess["user"]["id"])
            auth.record_security_event(
                "LOGOUT_ALL",
                actor_user_id=sess["user"]["id"],
                actor_email=sess["user"]["email"],
                target_user_id=sess["user"]["id"],
                ip_address=ip,
                details={"revoked_sessions": count},
            )
            self._send_json({"ok": True, "revoked": count}, extra_headers=[self._build_clear_cookie_header()])
            return

        if path == "/api/auth/change-password":
            sess = self._current_session
            auth.change_own_password(
                user=sess["user"],
                current_password=str(body.get("current_password") or ""),
                new_password=str(body.get("new_password") or ""),
                current_session_id=sess["session_id"],
                ip_address=ip,
            )
            # Rotate session after password change
            new_sess = auth.rotate_session(
                old_session_id=sess["session_id"],
                user_id=sess["user"]["id"],
                ip_address=ip,
                user_agent=ua,
                mfa_verified=sess["mfa_verified"],
            )
            self._send_json(
                {"ok": True, "csrf_token": new_sess["csrf_token"]},
                extra_headers=[self._build_session_cookie_header(new_sess["raw_token"])],
            )
            return

        if path == "/api/auth/2fa/setup":
            res = auth.begin_totp_setup(self._current_user["id"])
            self._send_json(res)
            return

        if path == "/api/auth/2fa/verify-setup":
            sess = self._current_session
            res = auth.confirm_totp_setup(
                user_id=sess["user"]["id"],
                code=str(body.get("code") or ""),
                session_id=sess["session_id"],
                ip_address=ip,
                user_agent=ua,
            )
            new_sess = res["session"]
            self._send_json(
                {
                    "ok": True,
                    "recovery_codes": res["recovery_codes"],
                    "user": res["user"],
                    "csrf_token": new_sess["csrf_token"],
                },
                extra_headers=[self._build_session_cookie_header(new_sess["raw_token"])],
            )
            return

        if path == "/api/auth/2fa/verify":
            sess = self._current_session
            res = auth.verify_mfa_challenge(
                user_id=sess["user"]["id"],
                code=str(body.get("code") or ""),
                session_id=sess["session_id"],
                ip_address=ip,
                user_agent=ua,
            )
            new_sess = res["session"]
            self._send_json(
                {
                    "ok": True,
                    "used_recovery_code": res["used_recovery_code"],
                    "user": res["user"],
                    "csrf_token": new_sess["csrf_token"],
                },
                extra_headers=[self._build_session_cookie_header(new_sess["raw_token"])],
            )
            return

        if path == "/api/auth/2fa/disable":
            auth.disable_own_2fa(
                user_id=self._current_user["id"],
                password=str(body.get("password") or ""),
                ip_address=ip,
            )
            self._send_json({"ok": True})
            return

        # ---- Owner-only User Management endpoints ----
        if path == "/api/users":
            res = auth.create_user(
                actor=self._current_user,
                name=body.get("name", ""),
                email=body.get("email", ""),
                role=body.get("role", "bookkeeper"),
                password=body.get("password") or None,
                client_ids=body.get("client_ids") or [],
                must_change_password=bool(body.get("must_change_password", True)),
                ip_address=ip,
            )
            self._send_json(res, status=201)
            return

        if path == "/api/users/update":
            user = auth.update_user(
                actor=self._current_user,
                target_id=int(body["user_id"]),
                name=body.get("name"),
                role=body.get("role"),
                is_active=body.get("is_active"),
                client_ids=body.get("client_ids"),
                must_change_password=body.get("must_change_password"),
                ip_address=ip,
            )
            self._send_json({"ok": True, "user": user})
            return

        if path == "/api/users/reset-password":
            res = auth.reset_user_password(
                actor=self._current_user,
                target_id=int(body["user_id"]),
                new_password=body.get("new_password") or None,
                ip_address=ip,
            )
            self._send_json(res)
            return

        if path == "/api/users/reset-2fa":
            res = auth.reset_user_2fa(
                actor=self._current_user,
                target_id=int(body["user_id"]),
                ip_address=ip,
            )
            self._send_json(res)
            return

        db.invalidate_firm_cache()

        if path == "/api/firm/backup-gdrive":
            self._send_json(db.create_verified_backup_zip(), status=201)
            return

        if path == "/api/firm/settings":
            firm_reg = db.load_firm_registry()
            if "firm_name" in body and str(body["firm_name"]).strip():
                firm_reg["firm_name"] = str(body["firm_name"]).strip()
            if "accountant_name" in body:
                firm_reg["accountant_name"] = str(body.get("accountant_name") or "").strip()
            if "home_currency" in body and str(body["home_currency"]).strip():
                firm_reg["home_currency"] = str(body["home_currency"]).strip().upper()
            if "fiscal_year_end" in body and str(body["fiscal_year_end"]).strip():
                firm_reg["fiscal_year_end"] = str(body["fiscal_year_end"]).strip()
            if "my_firm_name" in body and str(body["my_firm_name"]).strip():
                firm_reg["my_firm"]["name"] = str(body["my_firm_name"]).strip()
            else:
                firm_reg["my_firm"]["name"] = firm_reg["firm_name"]
            if "tax_id" in body:
                firm_reg["my_firm"]["tax_id"] = str(body.get("tax_id") or "").strip()
            firm_reg["my_firm"]["currency"] = firm_reg["home_currency"]
            firm_reg["my_firm"]["fiscal_year_end"] = firm_reg["fiscal_year_end"]
            db.save_firm_registry(firm_reg)
            self._send_json(db.load_registry())
            return

        if path == "/api/clients/update":
            cid = str(body.get("id") or "").strip()
            if not self._require_client_access(cid):
                return
            firm_reg = db.load_firm_registry()
            target = next((c for c in firm_reg["clients"] if c["id"] == cid), None)
            if not target:
                raise ValueError(f"Client '{cid}' not found.")
            for field in ("name", "status", "currency", "fiscal_year_end", "start_date", "contact_name", "contact_email", "notes", "tax_id", "industry"):
                if field in body and body[field] is not None:
                    target[field] = str(body[field]).strip()
            db.save_firm_registry(firm_reg)
            self._send_json(self._filter_registry_for_user(db.load_registry()))
            return

        if path == "/api/clients":
            name = (body.get("name") or "").strip()
            if not name:
                raise ValueError("Client / Company name is required.")
            reg = db.load_registry()
            base_slug = db.slugify(name)
            if base_slug == db.MY_FIRM_ID:
                base_slug = "client-firm"
            slug = base_slug
            existing_ids = {c["id"] for c in reg["clients"]} | {db.MY_FIRM_ID}
            counter = 2
            while slug in existing_ids:
                slug = f"{base_slug}-{counter}"
                counter += 1

            today_iso = datetime.date.today().isoformat()
            new_client = db._normalize_client_entry({
                "id": slug,
                "name": name,
                "currency": (body.get("currency") or "ZMW").strip().upper(),
                "fiscal_year_end": (body.get("fiscal_year_end") or "12-31").strip(),
                "status": (body.get("status") or "Active").strip(),
                "start_date": (body.get("start_date") or today_iso).strip(),
                "contact_name": (body.get("contact_name") or "").strip(),
                "contact_email": (body.get("contact_email") or "").strip(),
                "notes": (body.get("notes") or "").strip(),
                "tax_id": (body.get("tax_id") or "").strip(),
                "industry": (body.get("industry") or "General Business").strip(),
                "created_at": today_iso,
            })
            seed_demo = bool(body.get("seed_demo_data", False))
            seed_coa = bool(body.get("seed_default_coa", True))
            db.init_client_db(slug, seed_demo_data=seed_demo, seed_default_coa=seed_coa)
            reg["clients"].append(new_client)
            reg["active_client_id"] = slug
            db.save_registry(reg)
            self._send_json(reg)
            return

        if path == "/api/clients/switch":
            client_id = (body.get("client_id") or "").strip()
            if not self._require_client_access(client_id):
                return
            reg = db.load_registry()
            valid_ids = {c["id"] for c in reg["clients"]} | {db.MY_FIRM_ID}
            if client_id not in valid_ids:
                raise ValueError(f"Company '{client_id}' not found.")
            if self._allowed_client_ids is None:
                reg["active_client_id"] = client_id
                db.save_registry(reg)
            self._send_json(self._filter_registry_for_user(reg))
            return

        if path == "/api/audit-logs/verify":
            scope = str(body.get("scope") or "").strip()
            cid = str(body.get("client_id") or "").strip()
            if scope == "firm" or cid == "all":
                self._send_json(db.verify_firm_audit_chains(client_id=cid or "all", allowed_client_ids=self._allowed_client_ids))
            elif cid:
                if not self._require_client_access(cid):
                    return
                t_conn = db.get_conn(cid)
                try:
                    self._send_json(db.verify_audit_chain(t_conn))
                finally:
                    t_conn.close()
            else:
                auth_cid = self._resolve_authorized_client_id()
                t_conn = db.get_conn(auth_cid)
                try:
                    self._send_json(db.verify_audit_chain(t_conn))
                finally:
                    t_conn.close()
            return

        authorized_cid = self._resolve_authorized_client_id()
        conn = db.get_conn(authorized_cid)
        try:
            if path == "/api/accounts":
                acc_id = body.get("id")
                code = str(body.get("code") or "").strip()
                name = str(body.get("name") or "").strip()
                acc_type = str(body.get("type") or "Expense").strip()
                subtype = str(body.get("subtype") or acc_type).strip()
                desc = str(body.get("description") or "").strip()
                if not code or not name:
                    raise ValueError("Account Code and Account Name are required.")

                if acc_id:
                    conn.execute(
                        """
                        UPDATE accounts
                        SET code = ?, name = ?, type = ?, subtype = ?, description = ?
                        WHERE id = ?
                        """,
                        (code, name, acc_type, subtype, desc, int(acc_id)),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO accounts (code, name, type, subtype, description, is_system, is_active)
                        VALUES (?, ?, ?, ?, ?, 0, 1)
                        """,
                        (code, name, acc_type, subtype, desc),
                    )
                conn.commit()
                self._send_json({"ok": True})
                return

            if path == "/api/bank/parse-file":
                filename = str(body.get("filename") or "statement.csv")
                content_b64 = str(body.get("content_base64") or "")
                if not content_b64:
                    raise ValueError("No file content provided.")
                parsed_data = _parse_uploaded_statement(filename, content_b64)
                self._send_json(parsed_data)
                return

            if path == "/api/bank/commit-import":
                bank_account_id = int(body["bank_account_id"])
                filename = str(body.get("filename") or "Bank_Upload.csv")
                rows = body.get("rows") or []
                mapping = body.get("mapping") or {}
                invert_sign = bool(body.get("invert_sign", False))
                fx_rate = float(body.get("fx_rate") or 1.0)
                if fx_rate <= 0:
                    fx_rate = 1.0

                date_col = mapping.get("date")
                desc_col = mapping.get("description")
                payee_col = mapping.get("payee")
                ref_col = mapping.get("reference")
                amount_col = mapping.get("amount")
                debit_col = mapping.get("debit")
                credit_col = mapping.get("credit")

                if date_col is None or desc_col is None:
                    raise ValueError("Date and Description columns must be mapped.")

                cur = conn.execute(
                    "INSERT INTO bank_imports (bank_account_id, filename, row_count) VALUES (?, ?, 0)",
                    (bank_account_id, filename),
                )
                import_id = int(cur.lastrowid)
                imported_count = 0
                skipped_rows = 0

                for r in rows:
                    try:
                        def cell(col_idx) -> str:
                            if col_idx is None or col_idx == "" or int(col_idx) < 0 or int(col_idx) >= len(r):
                                return ""
                            return str(r[int(col_idx)]).strip()

                        raw_date = cell(date_col)
                        if not raw_date:
                            skipped_rows += 1
                            continue
                        tx_date = db.parse_date_flexible(raw_date)
                        desc = cell(desc_col) or "Bank Transaction"
                        payee = cell(payee_col)
                        ref = cell(ref_col)

                        amount = 0.0
                        if debit_col is not None and debit_col != "" and credit_col is not None and credit_col != "":
                            dr_val = abs(db.parse_amount_flexible(cell(debit_col)))
                            cr_val = abs(db.parse_amount_flexible(cell(credit_col)))
                            amount = round(cr_val - dr_val, 2)
                        elif amount_col is not None and amount_col != "":
                            amount = db.parse_amount_flexible(cell(amount_col))
                        else:
                            skipped_rows += 1
                            continue

                        if invert_sign:
                            amount = -amount

                        if abs(fx_rate - 1.0) > 1e-6:
                            amount = round(amount * fx_rate, 2)

                        if abs(amount) < 0.005:
                            skipped_rows += 1
                            continue

                        conn.execute(
                            """
                            INSERT INTO bank_transactions
                            (bank_account_id, import_id, tx_date, description, payee, reference, amount, status)
                            VALUES (?, ?, ?, ?, ?, ?, ?, 'unmatched')
                            """,
                            (bank_account_id, import_id, tx_date, desc, payee, ref, amount),
                        )
                        imported_count += 1
                    except Exception:
                        skipped_rows += 1

                conn.execute("UPDATE bank_imports SET row_count = ? WHERE id = ?", (imported_count, import_id))
                db.record_audit_log(
                    conn,
                    action="IMPORT",
                    entity_type="bank_import",
                    entity_id=import_id,
                    before_json=None,
                    after_json={
                        "import_id": import_id,
                        "bank_account_id": bank_account_id,
                        "filename": filename,
                        "imported_count": imported_count,
                        "skipped_rows": skipped_rows,
                    },
                    reason=f"Imported bank statement {filename} ({imported_count} rows)",
                    actor_id=str(body.get("actor_id") or "Accountant"),
                    commit=False,
                )
                conn.commit()
                matched_by_rules = db.apply_rules_to_unmatched(conn, bank_account_id=bank_account_id)
                self._send_json(
                    {
                        "ok": True,
                        "imported_count": imported_count,
                        "skipped_rows": skipped_rows,
                        "matched_by_rules": matched_by_rules,
                    }
                )
                return

            if path == "/api/bank/manual-transaction":
                bank_account_id = int(body["bank_account_id"])
                tx_date = db.parse_date_flexible(body["tx_date"])
                description = str(body.get("description") or "").strip()
                payee = str(body.get("payee") or "").strip()
                reference = str(body.get("reference") or "").strip()
                amount = float(body["amount"])
                account_id = body.get("account_id")

                cur = conn.execute(
                    """
                    INSERT INTO bank_transactions
                    (bank_account_id, tx_date, description, payee, reference, amount, status)
                    VALUES (?, ?, ?, ?, ?, ?, 'unmatched')
                    """,
                    (bank_account_id, tx_date, description, payee, reference, amount),
                )
                tx_id = int(cur.lastrowid)
                if account_id:
                    db.categorize_bank_transaction(
                        conn,
                        tx_id=tx_id,
                        account_id=int(account_id),
                        payee=payee,
                        memo=description,
                    )
                else:
                    db.apply_rules_to_unmatched(conn, bank_account_id=bank_account_id)
                conn.commit()
                self._send_json({"ok": True, "tx_id": tx_id})
                return

            if path == "/api/bank/categorize":
                tx_id = int(body["tx_id"])
                account_id = body.get("account_id")
                payee = body.get("payee")
                memo = body.get("memo")
                splits = body.get("splits")
                je_id = db.categorize_bank_transaction(
                    conn,
                    tx_id=tx_id,
                    account_id=int(account_id) if account_id else None,
                    payee=payee,
                    memo=memo,
                    splits=splits,
                )
                self._send_json({"ok": True, "journal_entry_id": je_id})
                return

            if path == "/api/bank/batch-categorize":
                items = body.get("items") or []
                posted = 0
                for it in items:
                    tx_id = int(it["tx_id"])
                    acc_id = int(it["account_id"])
                    payee = it.get("payee")
                    memo = it.get("memo")
                    db.categorize_bank_transaction(conn, tx_id=tx_id, account_id=acc_id, payee=payee, memo=memo)
                    posted += 1
                self._send_json({"ok": True, "posted_count": posted})
                return

            if path == "/api/bank/uncategorize":
                tx_id = int(body["tx_id"])
                db.uncategorize_bank_transaction(conn, tx_id, action_verb="undoing")
                self._send_json({"ok": True})
                return

            if path == "/api/bank/exclude":
                tx_id = int(body["tx_id"])
                try:
                    db.uncategorize_bank_transaction(conn, tx_id, action_verb="excluding", commit=False)
                    conn.execute("UPDATE bank_transactions SET status = 'excluded' WHERE id = ?", (tx_id,))
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
                self._send_json({"ok": True})
                return

            if path == "/api/rules":
                rule_id = body.get("id")
                name = str(body.get("name") or "").strip()
                match_type = str(body.get("match_type") or "contains").strip()
                pattern = str(body.get("pattern") or "").strip()
                direction = str(body.get("direction") or "any").strip()
                target_account_id = int(body["target_account_id"])
                default_payee = str(body.get("default_payee") or "").strip()
                priority = int(body.get("priority") or 50)
                if not name or not pattern:
                    raise ValueError("Rule name and keyword pattern are required.")

                if rule_id:
                    conn.execute(
                        """
                        UPDATE categorization_rules
                        SET name = ?, match_type = ?, pattern = ?, direction = ?,
                            target_account_id = ?, default_payee = ?, priority = ?
                        WHERE id = ?
                        """,
                        (name, match_type, pattern, direction, target_account_id, default_payee, priority, int(rule_id)),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO categorization_rules
                        (name, match_type, pattern, direction, target_account_id, default_payee, priority, is_active)
                        VALUES (?, ?, ?, ?, ?, ?, ?, 1)
                        """,
                        (name, match_type, pattern, direction, target_account_id, default_payee, priority),
                    )
                conn.commit()
                matched = db.apply_rules_to_unmatched(conn)
                self._send_json({"ok": True, "matched_count": matched})
                return

            if path == "/api/rules/apply":
                bank_acc_id = body.get("bank_account_id")
                matched = db.apply_rules_to_unmatched(conn, int(bank_acc_id) if bank_acc_id else None)
                auto_post = bool(body.get("auto_post", False))
                posted = 0
                if auto_post:
                    rows = conn.execute(
                        """
                        SELECT id, suggested_account_id, payee, description
                        FROM bank_transactions
                        WHERE status = 'unmatched' AND suggested_account_id IS NOT NULL
                        """
                        + (" AND bank_account_id = ?" if bank_acc_id else ""),
                        ([int(bank_acc_id)] if bank_acc_id else []),
                    ).fetchall()
                    for r in rows:
                        db.categorize_bank_transaction(
                            conn,
                            tx_id=r["id"],
                            account_id=r["suggested_account_id"],
                            payee=r["payee"],
                            memo=r["description"],
                        )
                        posted += 1
                self._send_json({"ok": True, "matched_count": matched, "posted_count": posted})
                return

            if path == "/api/journal":
                entry_date = db.parse_date_flexible(body["entry_date"])
                reference = str(body.get("reference") or "")
                memo = str(body.get("memo") or "")
                payee = str(body.get("payee") or "")
                lines = body.get("lines") or []
                je_id = db.create_journal_entry(
                    conn,
                    entry_date=entry_date,
                    reference=reference,
                    memo=memo,
                    payee=payee,
                    source_type="manual",
                    lines=lines,
                )
                self._send_json({"ok": True, "journal_entry_id": je_id})
                return

            if path == "/api/invoices":
                inv_id = db.create_invoice(
                    conn,
                    invoice_number=str(body["invoice_number"]),
                    customer_name=str(body["customer_name"]),
                    customer_email=str(body.get("customer_email") or ""),
                    issue_date=db.parse_date_flexible(body["issue_date"]),
                    due_date=db.parse_date_flexible(body["due_date"]),
                    notes=str(body.get("notes") or ""),
                    tax_amount=float(body.get("tax_amount") or 0.0),
                    items=body.get("items") or [],
                    currency=str(body.get("currency") or "ZMW"),
                    fx_rate=float(body.get("fx_rate") or 1.0),
                )
                self._send_json({"ok": True, "invoice_id": inv_id})
                return

            if path == "/api/invoices/pay":
                je_id = db.record_invoice_payment(
                    conn,
                    invoice_id=int(body["invoice_id"]),
                    payment_date=db.parse_date_flexible(body["payment_date"]),
                    deposit_account_id=int(body["deposit_account_id"]),
                    wht_withheld=float(body.get("wht_withheld") or 0.0),
                    wht_certificate_no=str(body.get("wht_certificate_no") or ""),
                    cash_received=float(body["cash_received"]) if body.get("cash_received") not in (None, "") else None,
                    payment_fx_rate=float(body["payment_fx_rate"]) if body.get("payment_fx_rate") not in (None, "") else None,
                )
                self._send_json({"ok": True, "journal_entry_id": je_id})
                return

            if path == "/api/bills":
                bill_id = db.create_bill(
                    conn,
                    bill_number=str(body["bill_number"]),
                    vendor_name=str(body["vendor_name"]),
                    issue_date=db.parse_date_flexible(body["issue_date"]),
                    due_date=db.parse_date_flexible(body["due_date"]),
                    notes=str(body.get("notes") or ""),
                    items=body.get("items") or [],
                    vendor_tpin=str(body.get("vendor_tpin") or ""),
                    currency=str(body.get("currency") or "ZMW"),
                    fx_rate=float(body.get("fx_rate") or 1.0),
                )
                self._send_json({"ok": True, "bill_id": bill_id})
                return

            if path == "/api/bills/pay":
                je_id = db.record_bill_payment(
                    conn,
                    bill_id=int(body["bill_id"]),
                    payment_date=db.parse_date_flexible(body["payment_date"]),
                    payment_account_id=int(body["payment_account_id"]),
                    payment_fx_rate=float(body["payment_fx_rate"]) if body.get("payment_fx_rate") not in (None, "") else None,
                )
                self._send_json({"ok": True, "journal_entry_id": je_id})
                return

            if path == "/api/customer-credits/credit-note":
                res = db.create_credit_note(
                    conn,
                    credit_number=str(body["credit_number"]),
                    customer_name=str(body["customer_name"]),
                    issue_date=db.parse_date_flexible(body["issue_date"]),
                    amount=float(body["amount"]),
                    original_invoice_id=int(body["original_invoice_id"]) if body.get("original_invoice_id") else None,
                    tax_code=str(body.get("tax_code") or "OUT_OF_SCOPE"),
                    reason=str(body.get("reason") or ""),
                    actor_id=str(body.get("actor_id") or "Accountant").strip(),
                )
                self._send_json({"ok": True, "credit": res}, status=201)
                return

            if path == "/api/customer-credits/retainer":
                res = db.create_customer_retainer(
                    conn,
                    credit_number=str(body["credit_number"]),
                    customer_name=str(body["customer_name"]),
                    issue_date=db.parse_date_flexible(body["issue_date"]),
                    amount=float(body["amount"]),
                    deposit_account_id=int(body["deposit_account_id"]),
                    reason=str(body.get("reason") or ""),
                    actor_id=str(body.get("actor_id") or "Accountant").strip(),
                )
                self._send_json({"ok": True, "credit": res}, status=201)
                return

            if path == "/api/customer-credits/apply":
                res = db.apply_customer_credit_to_invoice(
                    conn,
                    credit_id=int(body["credit_id"]),
                    invoice_id=int(body["invoice_id"]),
                    apply_date=db.parse_date_flexible(body.get("apply_date") or datetime.date.today().isoformat()),
                    amount_to_apply=float(body["amount_to_apply"]) if body.get("amount_to_apply") not in (None, "") else None,
                    actor_id=str(body.get("actor_id") or "Accountant").strip(),
                )
                self._send_json({"ok": True, **res})
                return

            if path == "/api/fx/revalue":
                res = db.post_fx_revaluation(
                    conn,
                    as_of_date=db.parse_date_flexible(body["as_of_date"]),
                    currency=str(body["currency"]),
                    closing_fx_rate=float(body["closing_fx_rate"]),
                    reference=str(body.get("reference") or ""),
                    actor_id=str(body.get("actor_id") or "Accountant").strip(),
                )
                self._send_json({"ok": True, **res}, status=201)
                return

            if path == "/api/online/settings":
                updated = online.save_online_settings(body)
                self._send_json(updated)
                return

            if path == "/api/online/ai-categorize":
                bank_acc_id = body.get("bank_account_id")
                res = online.ai_categorize_unmatched_transactions(
                    conn, int(bank_acc_id) if bank_acc_id else None
                )
                self._send_json(res)
                return

            if path == "/api/gemini/auto-match":
                from backend import gemini_matcher

                bank_acc_id = body.get("bank_account_id")
                tx_ids = [int(x) for x in (body.get("transaction_ids") or []) if x]
                self._send_json(
                    gemini_matcher.suggest_matches(
                        conn, int(bank_acc_id) if bank_acc_id else None, transaction_ids=tx_ids or None
                    )
                )
                return

            if path == "/api/gemini/approve-match":
                from backend import gemini_matcher

                acc_id = body.get("suggested_account_id")
                conf_val = body.get("confidence")
                res = gemini_matcher.approve_match(
                    conn,
                    transaction_id=int(body["transaction_id"]),
                    match_type=str(body.get("match_type") or ""),
                    matched_record_id=body.get("matched_record_id") or None,
                    suggested_account_id=int(acc_id) if acc_id else None,
                    suggestion_id=str(body.get("suggestion_id") or "") or None,
                    confidence=float(conf_val) if conf_val not in (None, "") else None,
                    actor_id=str(body.get("actor_id") or "Accountant").strip(),
                )
                self._send_json({"ok": True, **res})
                return

            if path == "/api/online/fx-convert":
                res = online.convert_currency_amount(
                    amount=float(body.get("amount") or 0.0),
                    from_currency=str(body.get("from_currency") or "USD"),
                    to_currency=str(body.get("to_currency") or "ZMW"),
                )
                self._send_json(res)
                return

            if path == "/api/online/cloud-push":
                reg = db.load_registry()
                active_client = self._get_active_company(reg)
                res = online.cloud_sync_push(conn, active_client)
                self._send_json(res)
                return

            if path == "/api/online/cloud-pull":
                reg = db.load_registry()
                active_client = self._get_active_company(reg)
                res = online.cloud_sync_pull(conn, active_client)
                self._send_json(res)
                return

            if path == "/api/online/snapshot-restore":
                snapshot = body.get("snapshot") or {}
                online.import_client_snapshot(conn, snapshot)
                self._send_json({"ok": True})
                return

            if path == "/api/bank/reconcile":
                bank_account_id = int(body.get("bank_account_id") or 0)
                statement_date = str(body.get("statement_date") or datetime.date.today().isoformat())
                ending_balance = float(body.get("ending_balance") or 0.0)
                line_ids = body.get("line_ids") or []
                res = db.complete_bank_reconciliation(
                    conn, bank_account_id, statement_date, ending_balance, line_ids
                )
                self._send_json({"ok": True, **res})
                return

            if path == "/api/clients/closing-date":
                closing_date = str(body.get("closing_date") or "").strip()
                client_id = self._resolve_authorized_client_id(str(body.get("client_id") or "").strip() or None)
                reason = str(body.get("reason") or "").strip()
                actor_id = self._current_user["email"] if self._current_user else "Accountant"
                res = db.set_company_closing_date(closing_date, client_id, reason=reason, actor_id=actor_id)
                self._send_json({"ok": True, **res})
                return

            if path == "/api/audit-logs/verify":
                scope = str(body.get("scope") or "").strip()
                cid = str(body.get("client_id") or "").strip()
                if scope == "firm" or cid == "all":
                    self._send_json(db.verify_firm_audit_chains(client_id=cid or "all"))
                elif cid:
                    t_conn = db.get_conn(cid)
                    try:
                        self._send_json(db.verify_audit_chain(t_conn))
                    finally:
                        t_conn.close()
                else:
                    self._send_json(db.verify_audit_chain(conn))
                return

            if path == "/api/journal/reverse-and-reenter":
                je_id = int(body["journal_entry_id"])
                reversal_date = db.parse_date_flexible(body.get("reversal_date") or datetime.date.today().isoformat())
                reason = str(body.get("reason") or "").strip()
                new_entry_date = db.parse_date_flexible(body.get("new_entry_date") or reversal_date)
                new_reference = str(body.get("new_reference") or "")
                new_memo = str(body.get("new_memo") or "")
                new_payee = str(body.get("new_payee") or "")
                new_lines = body.get("lines") or []
                actor = str(body.get("actor_id") or body.get("actor") or "Accountant").strip()
                client_ip = self.client_address[0] if (hasattr(self, "client_address") and self.client_address) else "127.0.0.1"
                res = db.reverse_and_reenter_journal_entry(
                    conn,
                    je_id=je_id,
                    reversal_date=reversal_date,
                    reason=reason,
                    new_entry_date=new_entry_date,
                    new_reference=new_reference,
                    new_memo=new_memo,
                    new_lines=new_lines,
                    new_payee=new_payee,
                    actor_id=actor,
                    ip_address=client_ip,
                )
                self._send_json({"ok": True, **res})
                return

            if path == "/api/journal/reverse":
                je_id = int(body["journal_entry_id"])
                reversal_date = db.parse_date_flexible(body.get("reversal_date") or datetime.date.today().isoformat())
                reason = str(body.get("reason") or "").strip()
                actor = str(body.get("actor_id") or body.get("actor") or "Accountant").strip()
                client_ip = self.client_address[0] if (hasattr(self, "client_address") and self.client_address) else "127.0.0.1"
                rev_id = db.reverse_journal_entry(
                    conn,
                    je_id=je_id,
                    reversal_date=reversal_date,
                    reason=reason,
                    actor_id=actor,
                    ip_address=client_ip,
                )
                self._send_json({"ok": True, "reversal_entry_id": rev_id})
                return

            if path == "/api/invoices/reverse":
                inv_id = int(body["invoice_id"])
                reversal_date = db.parse_date_flexible(body.get("reversal_date") or datetime.date.today().isoformat())
                reason = str(body.get("reason") or "").strip()
                actor = str(body.get("actor_id") or body.get("actor") or "Accountant").strip()
                client_ip = self.client_address[0] if (hasattr(self, "client_address") and self.client_address) else "127.0.0.1"
                res = db.reverse_invoice(
                    conn,
                    invoice_id=inv_id,
                    reversal_date=reversal_date,
                    reason=reason,
                    actor_id=actor,
                    ip_address=client_ip,
                )
                self._send_json({"ok": True, **res})
                return

            if path == "/api/bills/reverse":
                bill_id = int(body["bill_id"])
                reversal_date = db.parse_date_flexible(body.get("reversal_date") or datetime.date.today().isoformat())
                reason = str(body.get("reason") or "").strip()
                actor = str(body.get("actor_id") or body.get("actor") or "Accountant").strip()
                client_ip = self.client_address[0] if (hasattr(self, "client_address") and self.client_address) else "127.0.0.1"
                res = db.reverse_bill(
                    conn,
                    bill_id=bill_id,
                    reversal_date=reversal_date,
                    reason=reason,
                    actor_id=actor,
                    ip_address=client_ip,
                )
                self._send_json({"ok": True, **res})
                return

            if path == "/api/statutory/rates":
                tax_code = str(body["tax_code"]).strip().upper()
                rate = float(body["rate"])
                filing_due_day = int(body.get("filing_due_day") or 10)
                effective_from = db.parse_date_flexible(body["effective_from"])
                effective_to = db.parse_date_flexible(body["effective_to"]) if body.get("effective_to") else None
                cap = float(body["monthly_cap_zmw"]) if body.get("monthly_cap_zmw") not in (None, "") else None
                t_min = float(body["annual_threshold_min"]) if body.get("annual_threshold_min") not in (None, "") else None
                t_max = float(body["annual_threshold_max"]) if body.get("annual_threshold_max") not in (None, "") else None
                enacted = int(body.get("is_enacted", 1))
                rate_id = int(body["rate_id"]) if body.get("rate_id") else None
                new_id = db.upsert_statutory_rate(
                    conn,
                    tax_code=tax_code,
                    rate=rate,
                    filing_due_day=filing_due_day,
                    effective_from=effective_from,
                    effective_to=effective_to,
                    monthly_cap_zmw=cap,
                    annual_threshold_min=t_min,
                    annual_threshold_max=t_max,
                    is_enacted=enacted,
                    rate_id=rate_id,
                )
                self._send_json({"ok": True, "id": new_id})
                return

            if path == "/api/statutory/rates/toggle":
                rate_id = int(body["rate_id"])
                res = db.toggle_statutory_rate(conn, rate_id)
                self._send_json({"ok": True, **res})
                return

            if path == "/api/statutory/brackets":
                order = int(body["band_order"])
                lower = float(body["lower_bound"])
                upper = float(body["upper_bound"]) if body.get("upper_bound") not in (None, "") else None
                rate = float(body["rate"])
                effective_from = db.parse_date_flexible(body["effective_from"])
                effective_to = db.parse_date_flexible(body["effective_to"]) if body.get("effective_to") else None
                enacted = int(body.get("is_enacted", 1))
                b_id = int(body["bracket_id"]) if body.get("bracket_id") else None
                new_id = db.upsert_paye_bracket(
                    conn,
                    band_order=order,
                    lower_bound=lower,
                    upper_bound=upper,
                    rate=rate,
                    effective_from=effective_from,
                    effective_to=effective_to,
                    is_enacted=enacted,
                    bracket_id=b_id,
                )
                self._send_json({"ok": True, "id": new_id})
                return

            if path == "/api/statutory/brackets/toggle":
                bracket_id = int(body["bracket_id"])
                res = db.toggle_paye_bracket(conn, bracket_id)
                self._send_json({"ok": True, **res})
                return

            if path == "/api/firm/statutory-rates":
                row = db.statutory.add_statutory_rate_version(
                    tax_code=str(body["tax_code"]).strip().upper(),
                    parameter=str(body["parameter"]).strip(),
                    value=float(body["value"]),
                    unit=str(body.get("unit") or "decimal").strip(),
                    effective_from=db.parse_date_flexible(body["effective_from"]),
                    effective_to=db.parse_date_flexible(body["effective_to"]) if body.get("effective_to") else None,
                    status=str(body.get("status") or "active").strip(),
                    source_note=str(body.get("source_note") or "").strip(),
                    updated_by=str(body.get("updated_by") or "Accountant").strip(),
                    close_previous=bool(body.get("close_previous", False)),
                )
                self._send_json({"ok": True, "rate": row}, status=201)
                return

            if path == "/api/firm/statutory-rates/metadata":
                rate_id = int(body["id"])
                status = body.get("status")
                source_note = body.get("source_note")
                updated_by = str(body.get("updated_by") or "Accountant").strip()
                row = db.statutory.update_statutory_rate_metadata(
                    rate_id=rate_id,
                    status=status,
                    source_note=source_note,
                    updated_by=updated_by,
                )
                self._send_json({"ok": True, "rate": row})
                return

            if path == "/api/client/wht-mappings":
                account_id = int(body["account_id"])
                wht_category = str(body.get("wht_category") or "").strip()
                if not wht_category:
                    db.delete_wht_account_mapping(conn, account_id)
                    self._send_json({"ok": True, "deleted": True})
                else:
                    res = db.set_wht_account_mapping(conn, account_id, wht_category)
                    self._send_json({"ok": True, "mapping": res})
                return

            if path == "/api/reports/napsa-2026-impact/correct":
                cid = self._resolve_authorized_client_id(str(body.get("client_id") or "").strip() or None)
                orig_je_id = int(body["original_je_id"])
                adj_date = db.parse_date_flexible(body["adjustment_date"]) if body.get("adjustment_date") else None
                actor_id = self._current_user["email"] if self._current_user else "Accountant"
                res = db.create_napsa_ceiling_correcting_entry(
                    client_id=cid,
                    original_je_id=orig_je_id,
                    adjustment_date=adj_date,
                    actor_id=actor_id,
                )
                self._send_json({"ok": True, **res}, status=201)
                return

            if path == "/api/client/tax-profile":
                industry = str(body.get("industry") or "Professional Services")
                entity_type = str(body.get("entity_type") or "Limited Company")
                turnover = float(body.get("annual_turnover") or 0.0)
                is_wht_agent = int(body.get("is_appointed_rent_wht_agent") or 0)
                eligible_for_tot = body.get("eligible_for_tot")
                vat_registered = body.get("vat_registered")
                has_employees = body.get("has_employees")
                wht_agent = body.get("wht_agent")
                res = db.update_client_tax_profile(
                    conn,
                    industry=industry,
                    entity_type=entity_type,
                    annual_turnover=turnover,
                    is_appointed_rent_wht_agent=is_wht_agent,
                    eligible_for_tot=int(eligible_for_tot) if eligible_for_tot is not None else None,
                    vat_registered=int(vat_registered) if vat_registered is not None else None,
                    has_employees=int(has_employees) if has_employees is not None else None,
                    wht_agent=int(wht_agent) if wht_agent is not None else None,
                )
                self._send_json({"ok": True, "client_profile": res})
                return

            if path == "/api/compliance/mark-filed":
                res = db.mark_compliance_obligation(
                    conn,
                    period_month=str(body["period_month"]),
                    tax_code=str(body["tax_code"]),
                    status=str(body.get("status") or "filed"),
                    due_date=str(body.get("due_date") or ""),
                    filed_date=str(body.get("filed_date") or "") or None,
                    payment_reference=str(body.get("payment_reference") or ""),
                    amount_filed=float(body.get("amount_filed") or 0.0),
                    notes=str(body.get("notes") or ""),
                    actor_id=str(body.get("actor_id") or "Accountant").strip(),
                )
                self._send_json({"ok": True, "filing": res})
                return

            if path == "/api/payroll/calculate":
                employees = body.get("employees") or []
                pay_date = body.get("pay_date")
                self._send_json(db.calculate_zambian_payroll(conn, employees, pay_date))
                return

            if path == "/api/payroll/post-journal":
                pay_date = str(body.get("pay_date") or datetime.date.today().isoformat())
                payment_account_id = int(body.get("payment_account_id") or 0)
                employees = body.get("employees") or []
                reference = str(body.get("reference") or "")
                res = db.post_zambian_payroll_journal(
                    conn, pay_date, payment_account_id, employees, reference
                )
                self._send_json({"ok": True, **res}, status=201)
                return

            if path == "/api/payroll/advances":
                emp_name = str(body.get("employee_name") or "").strip()
                adv_date = str(body.get("advance_date") or datetime.date.today().isoformat())
                amount = float(body.get("amount") or 0.0)
                bank_acc_id = int(body.get("bank_account_id") or 0)
                monthly_ded = float(body.get("monthly_deduction") or 0.0)
                notes = str(body.get("notes") or "")
                res = db.create_staff_advance(
                    conn, emp_name, adv_date, amount, bank_acc_id, monthly_ded, notes
                )
                self._send_json({"ok": True, **res}, status=201)
                return

            if path == "/api/employees":
                emp_id = int(body["id"]) if body.get("id") else None
                emp = db.upsert_employee(
                    conn,
                    full_name=str(body.get("full_name") or body.get("name") or "").strip(),
                    role=str(body.get("role") or "Staff").strip(),
                    nrc_number=str(body.get("nrc_number") or "").strip(),
                    tpin=str(body.get("tpin") or "").strip(),
                    napsa_number=str(body.get("napsa_number") or "").strip(),
                    nhima_number=str(body.get("nhima_number") or "").strip(),
                    basic_pay=float(body.get("basic_pay") or 0.0),
                    allowances=float(body.get("allowances") or 0.0),
                    employee_code=str(body.get("employee_code") or "").strip(),
                    employee_id=emp_id,
                )
                self._send_json({"ok": True, "employee": emp}, status=201 if not emp_id else 200)
                return

            if path == "/api/fixed-assets":
                asset_code = str(body.get("asset_code") or "")
                asset_name = str(body.get("asset_name") or "")
                category = str(body.get("category") or "Equipment")
                purchase_date = str(body.get("purchase_date") or datetime.date.today().isoformat())
                cost = float(body.get("cost") or 0.0)
                salvage_value = float(body.get("salvage_value") or 0.0)
                useful_life = float(body.get("useful_life_years") or 4.0)
                res = db.create_fixed_asset(
                    conn, asset_code, asset_name, category, purchase_date, cost, salvage_value, useful_life
                )
                self._send_json({"ok": True, **res}, status=201)
                return

            if path == "/api/fixed-assets/depreciate":
                dep_date = str(body.get("dep_date") or datetime.date.today().isoformat())
                period_months = int(body.get("period_months") or 1)
                reference = str(body.get("reference") or "")
                res = db.post_fixed_asset_depreciation(conn, dep_date, period_months, reference)
                self._send_json({"ok": True, **res}, status=201)
                return

            if path == "/api/accounting/reclassify":
                line_ids = body.get("line_ids") or []
                target_account_id = int(body.get("target_account_id") or 0)
                new_payee = body.get("new_payee")
                reclass_date = db.parse_date_flexible(body.get("reclass_date") or datetime.date.today().isoformat())
                actor_id = str(body.get("actor_id") or body.get("actor") or "Accountant").strip()
                reason = str(body.get("reason") or "").strip()
                res = db.bulk_reclassify_lines(conn, line_ids, target_account_id, new_payee, reclass_date, actor_id, reason)
                self._send_json({"ok": True, **res})
                return

            if path == "/api/clients/closing-checklist":
                client_id = self._resolve_authorized_client_id(str(body.get("client_id") or "").strip() or None)
                step_key = str(body.get("step_key") or "")
                checked = bool(body.get("checked"))
                res = db.update_client_closing_checklist(client_id, step_key, checked)
                self._send_json({"ok": True, **res})
                return

            if path == "/api/clients/management-notes":
                client_id = self._resolve_authorized_client_id(str(body.get("client_id") or "").strip() or None)
                notes = str(body.get("notes") or "")
                res = db.save_client_management_notes(client_id, notes)
                self._send_json({"ok": True, **res})
                return

            self._send_json({"error": f"Unknown POST endpoint: {path}"}, status=404)
        finally:
            conn.close()

    # ==========================================================================
    # DELETE API Handlers
    # ==========================================================================
    def _handle_api_delete(self, path: str) -> None:
        db.invalidate_firm_cache()
        authorized_cid = self._resolve_authorized_client_id()
        conn = db.get_conn(authorized_cid)
        try:
            parts = path.strip("/").split("/")
            if len(parts) == 3 and parts[0] == "api" and parts[1] == "journal":
                je_id = int(parts[2])
                db.delete_journal_entry(conn, je_id)
                self._send_json({"ok": True})
                return

            if len(parts) == 3 and parts[0] == "api" and parts[1] == "rules":
                rule_id = int(parts[2])
                conn.execute("DELETE FROM categorization_rules WHERE id = ?", (rule_id,))
                conn.commit()
                self._send_json({"ok": True})
                return

            if len(parts) == 3 and parts[0] == "api" and parts[1] == "accounts":
                acc_id = int(parts[2])
                acc = conn.execute("SELECT is_system FROM accounts WHERE id = ?", (acc_id,)).fetchone()
                if acc and acc["is_system"]:
                    raise ValueError("System accounts cannot be deleted.")
                cnt = conn.execute("SELECT COUNT(*) AS c FROM journal_lines WHERE account_id = ?", (acc_id,)).fetchone()["c"]
                if cnt > 0:
                    raise ValueError("Cannot delete an account that has posted journal transactions.")
                conn.execute("DELETE FROM accounts WHERE id = ?", (acc_id,))
                conn.commit()
                self._send_json({"ok": True})
                return

            if len(parts) == 3 and parts[0] == "api" and parts[1] == "bank-transaction":
                tx_id = int(parts[2])
                db.delete_bank_transaction(conn, tx_id)
                self._send_json({"ok": True})
                return

            if len(parts) == 3 and parts[0] == "api" and parts[1] == "employees":
                emp_id = int(parts[2])
                db.deactivate_employee(conn, emp_id)
                self._send_json({"ok": True})
                return

            self._send_json({"error": f"Unknown DELETE endpoint: {path}"}, status=404)
        finally:
            conn.close()


def _start_daily_backup_thread() -> None:
    import threading
    import time

    def _loop() -> None:
        while True:
            time.sleep(86400)
            try:
                db.ensure_daily_backup(max_keep=30)
            except Exception:
                pass

    t = threading.Thread(target=_loop, name="harness-daily-backup", daemon=True)
    t.start()


def run_server(host: str = "127.0.0.1", port: int = 8765) -> None:
    mig = db.migrate_legacy_gdrive_data_if_needed()
    db.ensure_dirs()
    auth.init_auth_db()
    bkp = db.ensure_daily_backup(max_keep=30)
    _start_daily_backup_thread()
    server = ThreadingHTTPServer((host, port), AccountingRequestHandler)
    print(f"============================================================")
    print(f"  Harness Accounting (Offline Bookkeeping & Reporting Suite)")
    print(f"  Running locally at: http://{host}:{port}")
    print(f"  Live Data directory: {db.DATA_DIR}")
    print(f"  Verified Backups:    {db.BACKUP_DIR} ({bkp.get('filename', 'ready')})")
    if mig.get("migrated"):
        print(f"  Migrated {mig.get('copied_count', 0)} file(s) from Google Drive into local storage.")
    print(f"============================================================")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down Harness Accounting server.")
        server.server_close()


if __name__ == "__main__":
    port_env = int(os.environ.get("PORT", "8765"))
    run_server(port=port_env)
