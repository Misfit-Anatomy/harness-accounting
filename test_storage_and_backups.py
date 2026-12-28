"""
Move 1 (Hardened Local Storage, Missing-DB Safety Guard, and Verified Daily Backups) tests.
Runs strictly in isolated temporary directories and never mutates live client DBs.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import zipfile
from pathlib import Path

from backend import database as db


def test_missing_registered_client_db_raises_instead_of_silently_recreating() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        orig_clients = db.CLIENTS_DIR
        orig_reg = db.REGISTRY_PATH
        orig_firm_reg = db.FIRM_REGISTRY_PATH
        try:
            db.CLIENTS_DIR = tmp_dir / "clients"
            db.CLIENTS_DIR.mkdir(parents=True, exist_ok=True)
            db.REGISTRY_PATH = tmp_dir / "registry.json"
            db.FIRM_REGISTRY_PATH = tmp_dir / "firm_registry.json"

            # Register a client whose .db file is missing
            reg = {
                "firm_name": "Test Practice",
                "active_client_id": "missing-client",
                "my_firm": {"id": db.MY_FIRM_ID, "name": "My Firm"},
                "clients": [{"id": "missing-client", "name": "Missing Client Ltd"}],
            }
            db.FIRM_REGISTRY_PATH.write_text(json.dumps(reg), encoding="utf-8")
            db.REGISTRY_PATH.write_text(json.dumps(reg), encoding="utf-8")

            missing_path = db.CLIENTS_DIR / "missing-client.db"
            assert not missing_path.exists()

            try:
                db.get_conn("missing-client")
                raise AssertionError("Expected FileNotFoundError when registered client DB is missing")
            except FileNotFoundError as exc:
                assert "missing" in str(exc).lower()
            assert not missing_path.exists(), "get_conn() must NOT silently recreate a missing registered DB"
        finally:
            db.CLIENTS_DIR = orig_clients
            db.REGISTRY_PATH = orig_reg
            db.FIRM_REGISTRY_PATH = orig_firm_reg


def test_verified_backup_zip_and_daily_idempotency_and_pruning() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        bkp_dir = Path(tmp) / "Backups"
        bkp1 = db.ensure_daily_backup(backup_dir=bkp_dir, max_keep=3)
        assert bkp1["ok"] is True
        assert bkp1["created"] is True
        zip_path = Path(bkp1["path"])
        assert zip_path.exists()

        # Verify SHA-256 manifest inside zip matches every archived file
        with zipfile.ZipFile(zip_path, "r") as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            assert len(manifest["files"]) > 0
            for arc_name, meta in manifest["files"].items():
                raw = zf.read(arc_name)
                assert len(raw) == meta["size_bytes"]
                assert hashlib.sha256(raw).hexdigest() == meta["sha256"]

        # Second call same day must be idempotent (created == False)
        bkp2 = db.ensure_daily_backup(backup_dir=bkp_dir, max_keep=3)
        assert bkp2["created"] is False
        assert bkp2["filename"] == bkp1["filename"]

        # Create 4 older dummy backups and verify pruning keeps strictly max_keep=3
        for day in ("20260101", "20260102", "20260103", "20260104"):
            (bkp_dir / f"harness_backup_{day}_090000.zip").write_bytes(b"old")
        bkp3 = db.ensure_daily_backup(backup_dir=bkp_dir, max_keep=3)
        assert bkp3["total_backups"] == 3
        assert bkp3["pruned_count"] == 2


if __name__ == "__main__":
    test_missing_registered_client_db_raises_instead_of_silently_recreating()
    test_verified_backup_zip_and_daily_idempotency_and_pruning()
    print("ALL MOVE 1 STORAGE & BACKUP TESTS PASSED (2/2).")
