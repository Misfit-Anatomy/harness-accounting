"""Append-only SHA-256 hash-chained audit logging, verification, and CSV export."""

from __future__ import annotations

import csv
import datetime
import io
import json
import sqlite3
from pathlib import Path
from typing import Any

from backend import database as _db


AUDIT_GENESIS_HASH = "0" * 64


def _compute_audit_row_hash(
    timestamp: str,
    user_id: str,
    client_id: str,
    entity_type: str,
    entity_id: str,
    action: str,
    before_json: str | None,
    after_json: str | None,
    reason: str,
    prev_hash: str,
) -> str:
    import hashlib

    payload = "|".join(
        [
            str(timestamp or ""),
            str(user_id or "system"),
            str(client_id or ""),
            str(entity_type or ""),
            str(entity_id or ""),
            str(action or ""),
            str(before_json if before_json is not None else ""),
            str(after_json if after_json is not None else ""),
            str(reason or ""),
            str(prev_hash or AUDIT_GENESIS_HASH),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _infer_conn_client_id(conn: sqlite3.Connection) -> str:
    try:
        db_row = conn.execute("PRAGMA database_list").fetchone()
        if db_row and db_row[2]:
            return Path(db_row[2]).stem
    except Exception:
        pass
    return ""


def record_audit_log(
    conn: sqlite3.Connection,
    action: str,
    entity_type: str,
    entity_id: Any,
    before_json: Any = None,
    after_json: Any = None,
    before_state: Any = None,
    after_state: Any = None,
    reason: str = "",
    actor_id: str = "system",
    actor: str | None = None,
    user_id: str | None = None,
    client_id: str | None = None,
    ip_address: str = "127.0.0.1",
    commit: bool = True,
) -> int:
    try:
        if commit:
            _db._ensure_extra_tables(conn)
        eff_actor = str(user_id or actor or actor_id or "system").strip() or "system"
        eff_client = str(client_id or _infer_conn_client_id(conn) or "").strip()
        b_obj = before_json if before_json is not None else before_state
        a_obj = after_json if after_json is not None else after_state
        b_str = json.dumps(b_obj, sort_keys=True) if isinstance(b_obj, (dict, list)) else (str(b_obj) if b_obj is not None else None)
        a_str = json.dumps(a_obj, sort_keys=True) if isinstance(a_obj, (dict, list)) else (str(a_obj) if a_obj is not None else "{}")
        ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        act_upper = str(action).strip().upper()
        ent_type = str(entity_type).strip()
        ent_id = str(entity_id).strip()
        clean_reason = str(reason or "").strip()

        prev_row = conn.execute("SELECT row_hash FROM audit_logs ORDER BY id DESC LIMIT 1").fetchone()
        prev_hash = (prev_row["row_hash"] if prev_row and prev_row["row_hash"] else AUDIT_GENESIS_HASH)

        row_hash = _compute_audit_row_hash(
            timestamp=ts,
            user_id=eff_actor,
            client_id=eff_client,
            entity_type=ent_type,
            entity_id=ent_id,
            action=act_upper,
            before_json=b_str,
            after_json=a_str,
            reason=clean_reason,
            prev_hash=prev_hash,
        )

        cur = conn.execute(
            """
            INSERT INTO audit_logs (
                timestamp, user_id, client_id, actor_id, actor, action, entity_type, entity_id,
                before_json, before_state, after_json, after_state, reason, ip_address,
                prev_hash, row_hash
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ts,
                eff_actor,
                eff_client,
                eff_actor,
                eff_actor,
                act_upper,
                ent_type,
                ent_id,
                b_str,
                b_str or "{}",
                a_str,
                a_str,
                clean_reason,
                ip_address,
                prev_hash,
                row_hash,
            ),
        )
        if commit:
            conn.commit()
        return int(cur.lastrowid)
    except Exception:
        return 0


def verify_audit_chain(conn: sqlite3.Connection) -> dict[str, Any]:
    """
    Re-computes the SHA-256 hash chain across every row in `audit_logs` (ORDER BY id ASC).
    Reports the first broken row if any tampering or chain break is detected.
    """
    _db._ensure_extra_tables(conn)
    rows = conn.execute("SELECT * FROM audit_logs ORDER BY id ASC").fetchall()
    expected_prev = AUDIT_GENESIS_HASH
    checked = 0
    for r in rows:
        d = dict(r)
        checked += 1
        row_id = int(d["id"])
        stored_prev = d.get("prev_hash") or ""
        stored_hash = d.get("row_hash") or ""
        if stored_prev != expected_prev:
            return {
                "valid": False,
                "checked_count": checked,
                "total_count": len(rows),
                "first_broken_id": row_id,
                "first_broken_reason": f"prev_hash mismatch on audit row #{row_id} (chain link broken).",
                "head_hash": expected_prev,
            }
        u_id = d.get("user_id") or d.get("actor_id") or d.get("actor") or "system"
        c_id = d.get("client_id") or ""
        b_json = d.get("before_json")
        a_json = d.get("after_json") if d.get("after_json") is not None else (d.get("after_state") or "{}")
        recomputed = _compute_audit_row_hash(
            timestamp=d.get("timestamp") or "",
            user_id=u_id,
            client_id=c_id,
            entity_type=d.get("entity_type") or "",
            entity_id=str(d.get("entity_id") or ""),
            action=d.get("action") or "",
            before_json=b_json,
            after_json=a_json,
            reason=d.get("reason") or "",
            prev_hash=stored_prev,
        )
        if stored_hash != recomputed:
            return {
                "valid": False,
                "checked_count": checked,
                "total_count": len(rows),
                "first_broken_id": row_id,
                "first_broken_reason": f"row_hash mismatch on audit row #{row_id} (row payload was altered).",
                "head_hash": expected_prev,
            }
        expected_prev = stored_hash

    return {
        "valid": True,
        "checked_count": checked,
        "total_count": len(rows),
        "first_broken_id": None,
        "first_broken_reason": "",
        "head_hash": expected_prev if rows else AUDIT_GENESIS_HASH,
    }


def get_audit_logs(
    conn: sqlite3.Connection,
    limit: int = 100,
    entity_type: str | None = None,
    entity_id: str | None = None,
    action: str | None = None,
    user_id: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict[str, Any]]:
    _db._ensure_extra_tables(conn)
    clauses: list[str] = []
    params: list[Any] = []
    if entity_type:
        clauses.append("entity_type = ?")
        params.append(entity_type)
    if entity_id is not None and str(entity_id).strip() != "":
        clauses.append("entity_id = ?")
        params.append(str(entity_id).strip())
    if action:
        clauses.append("UPPER(action) = ?")
        params.append(action.strip().upper())
    if user_id:
        clauses.append("(LOWER(user_id) LIKE ? OR LOWER(actor_id) LIKE ?)")
        q_u = f"%{user_id.strip().lower()}%"
        params.extend([q_u, q_u])
    if start_date:
        clauses.append("substr(timestamp, 1, 10) >= ?")
        params.append(start_date[:10])
    if end_date:
        clauses.append("substr(timestamp, 1, 10) <= ?")
        params.append(end_date[:10])

    query = "SELECT * FROM audit_logs "
    if clauses:
        query += "WHERE " + " AND ".join(clauses) + " "
    query += "ORDER BY id DESC LIMIT ?"
    params.append(int(limit))
    rows = conn.execute(query, params).fetchall()
    inferred_cid = _infer_conn_client_id(conn)
    result = []
    for r in rows:
        d = dict(r)
        d["user_id"] = d.get("user_id") or d.get("actor_id") or d.get("actor") or "system"
        d["actor_id"] = d["user_id"]
        d["actor"] = d["user_id"]
        d["client_id"] = d.get("client_id") or inferred_cid
        d["before_json"] = d.get("before_json") if d.get("before_json") is not None else d.get("before_state")
        d["before_state"] = d["before_json"]
        d["after_json"] = d.get("after_json") if d.get("after_json") is not None else (d.get("after_state") or "{}")
        d["after_state"] = d["after_json"]
        result.append(d)
    return result


def get_firm_audit_logs(
    client_id: str | None = None,
    user_id: str | None = None,
    action: str | None = None,
    entity_type: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 300,
    allowed_client_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Aggregate audit logs across authorized clients (plus security events for Owner/Admin) sorted by timestamp DESC."""
    reg = _db.load_registry()
    companies = [reg["my_firm"]] + list(reg.get("clients", []))
    if allowed_client_ids is not None:
        companies = [c for c in companies if c["id"] in allowed_client_ids]
    if client_id and client_id != "all":
        companies = [c for c in companies if c["id"] == client_id]

    all_logs: list[dict[str, Any]] = []
    for comp in companies:
        cid = comp["id"]
        db_path = _db.get_client_db_path(cid)
        if not db_path.exists():
            continue
        c_conn = _db.get_conn(cid)
        try:
            rows = get_audit_logs(
                c_conn,
                limit=limit,
                entity_type=entity_type,
                action=action,
                user_id=user_id,
                start_date=start_date,
                end_date=end_date,
            )
            for r in rows:
                r["client_id"] = cid
                r["client_name"] = comp["name"]
                all_logs.append(r)
        finally:
            c_conn.close()

    # Merge firm-level security_events for Owner/Admin when viewing all clients
    if allowed_client_ids is None and (not client_id or client_id in ("all", "security")):
        try:
            from backend import auth as _auth
            sec_events = _auth.get_security_events(
                limit=limit,
                event_type=action if action else None,
                start_date=start_date,
                end_date=end_date,
            )
            for ev in sec_events:
                if entity_type and entity_type.lower() not in ("security", "auth", "user"):
                    continue
                if user_id and user_id.lower() not in str(ev.get("actor_email") or "").lower():
                    continue
                all_logs.append({
                    "id": ev["id"],
                    "timestamp": ev["timestamp"],
                    "user_id": ev.get("actor_email") or "system",
                    "actor_id": ev.get("actor_email") or "system",
                    "actor": ev.get("actor_email") or "system",
                    "client_id": "security",
                    "client_name": "Security & Auth",
                    "action": ev["event_type"],
                    "entity_type": "security_event",
                    "entity_id": str(ev.get("target_user_id") or ""),
                    "before_json": None,
                    "before_state": None,
                    "after_json": ev.get("details_json") or "{}",
                    "after_state": ev.get("details_json") or "{}",
                    "reason": "",
                    "ip_address": ev.get("ip_address") or "",
                    "prev_hash": ev.get("prev_hash") or "",
                    "row_hash": ev.get("row_hash") or "",
                })
        except Exception:
            pass

    all_logs.sort(key=lambda x: (x.get("timestamp") or "", int(x.get("id") or 0)), reverse=True)
    return all_logs[: int(limit)]


def export_firm_audit_logs_csv(
    client_id: str | None = None,
    user_id: str | None = None,
    action: str | None = None,
    entity_type: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 2000,
    allowed_client_ids: set[str] | None = None,
) -> tuple[str, bytes]:
    logs = get_firm_audit_logs(
        client_id=client_id,
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        start_date=start_date,
        end_date=end_date,
        limit=limit,
        allowed_client_ids=allowed_client_ids,
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Timestamp (UTC)", "Client", "User", "Action", "Entity Type", "Entity ID",
        "Reason", "Before JSON", "After JSON", "Prev Hash", "Row Hash"
    ])
    for lg in logs:
        writer.writerow([
            lg.get("timestamp", ""),
            lg.get("client_name") or lg.get("client_id", ""),
            lg.get("user_id", "system"),
            lg.get("action", ""),
            lg.get("entity_type", ""),
            lg.get("entity_id", ""),
            lg.get("reason", ""),
            lg.get("before_json") or "",
            lg.get("after_json") or "",
            lg.get("prev_hash", ""),
            lg.get("row_hash", ""),
        ])
    scope_tag = client_id if (client_id and client_id != "all") else "all_clients"
    filename = f"harness_audit_log_{scope_tag}_{datetime.date.today().isoformat()}.csv"
    return filename, buf.getvalue().encode("utf-8")


def verify_firm_audit_chains(
    client_id: str | None = None,
    allowed_client_ids: set[str] | None = None,
) -> dict[str, Any]:
    reg = _db.load_registry()
    companies = [reg["my_firm"]] + list(reg.get("clients", []))
    if allowed_client_ids is not None:
        companies = [c for c in companies if c["id"] in allowed_client_ids]
    if client_id and client_id != "all":
        companies = [c for c in companies if c["id"] == client_id]

    results = []
    all_valid = True
    for comp in companies:
        cid = comp["id"]
        db_path = _db.get_client_db_path(cid)
        if not db_path.exists():
            continue
        c_conn = _db.get_conn(cid)
        try:
            v = verify_audit_chain(c_conn)
            v["client_id"] = cid
            v["client_name"] = comp["name"]
            if not v["valid"]:
                all_valid = False
            results.append(v)
        finally:
            c_conn.close()
    if allowed_client_ids is None and (not client_id or client_id == "all"):
        try:
            from backend import auth as _auth
            sv = _auth.verify_security_events_chain()
            sv["client_id"] = "security"
            sv["client_name"] = "Security & Auth Events"
            if not sv["valid"]:
                all_valid = False
            results.append(sv)
        except Exception:
            pass
    return {"all_valid": all_valid, "results": results}
