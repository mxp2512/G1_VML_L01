from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
_FARM_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,32}$")
_FARM_ID_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_PBKDF2_ITERATIONS = 200_000


def utc_now_iso(dt: Optional[datetime] = None) -> str:
    """Return an ISO-8601 UTC timestamp string (second precision)."""
    current = dt if dt is not None else datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    else:
        current = current.astimezone(timezone.utc)
    return current.strftime("%Y-%m-%dT%H:%M:%SZ")


def validate_farm_id(farm_id: str) -> str:
    """Normalize and validate a farm ID to prevent path traversal."""
    cleaned = str(farm_id or "").strip().upper()
    if not _FARM_ID_RE.match(cleaned):
        raise ValueError(
            "Farm ID must be 3-32 characters of letters, digits, '-' or '_'."
        )
    return cleaned


def _hash_password(password: str, salt_hex: str) -> str:
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt_hex),
        _PBKDF2_ITERATIONS,
    )
    return dk.hex()


class SystemDB:
    """Central SQLite store for user accounts, farm registry, and zone RBAC."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self, autocommit: bool = False):
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=5.0,
            isolation_level=None if autocommit else "",
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return closing(conn)

    def _init_schema(self) -> None:
        with self._connect() as conn:
            with conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS users (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                        password_hash TEXT NOT NULL,
                        salt TEXT NOT NULL,
                        is_system_admin INTEGER NOT NULL DEFAULT 0,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                cols = {
                    row["name"]
                    for row in conn.execute("PRAGMA table_info(users)").fetchall()
                }
                if "is_system_admin" not in cols:
                    conn.execute(
                        "ALTER TABLE users ADD COLUMN is_system_admin INTEGER NOT NULL DEFAULT 0"
                    )
                admin_cnt = conn.execute(
                    "SELECT COUNT(*) FROM users WHERE is_system_admin = 1"
                ).fetchone()[0]
                if admin_cnt == 0:
                    total_cnt = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                    if total_cnt > 0:
                        conn.execute(
                            "UPDATE users SET is_system_admin = 1 WHERE id = (SELECT MIN(id) FROM users)"
                        )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS farms (
                        farm_id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        admin_user_id INTEGER NOT NULL,
                        created_at TEXT NOT NULL,
                        FOREIGN KEY (admin_user_id) REFERENCES users(id)
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS farm_permissions (
                        farm_id TEXT NOT NULL,
                        user_id INTEGER NOT NULL,
                        role TEXT NOT NULL CHECK(role IN ('admin', 'operator', 'viewer')),
                        allowed_zones_json TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (farm_id, user_id),
                        FOREIGN KEY (farm_id) REFERENCES farms(farm_id) ON DELETE CASCADE,
                        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                    )
                    """
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_farm_permissions_user ON farm_permissions(user_id)"
                )
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_farms_admin ON farms(admin_user_id)"
                )

    def has_any_user(self) -> bool:
        """Return True if at least one user account exists (System Admin already created)."""
        with self._connect() as conn:
            row = conn.execute("SELECT 1 FROM users LIMIT 1").fetchone()
        return row is not None

    def register_user(self, username: str, password: str) -> dict:
        """Create a new user account with salted PBKDF2-SHA256 credentials."""
        uname = str(username or "").strip()
        if not _USERNAME_RE.match(uname):
            raise ValueError(
                "Username must be 3-32 characters (letters, numbers, '.', '-', '_')."
            )
        if not password or len(password) < 4:
            raise ValueError("Password must be at least 4 characters.")

        salt = secrets.token_hex(16)
        pw_hash = _hash_password(password, salt)
        now = utc_now_iso()

        with self._connect(autocommit=True) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                existing = conn.execute(
                    "SELECT id FROM users WHERE username = ?", (uname,)
                ).fetchone()
                if existing is not None:
                    raise ValueError(f"Username '{uname}' is already registered.")
                is_first = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
                is_sys_admin = 1 if is_first else 0
                cur = conn.execute(
                    """
                    INSERT INTO users (username, password_hash, salt, is_system_admin, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (uname, pw_hash, salt, is_sys_admin, now),
                )
                user_id = int(cur.lastrowid)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return {
            "id": user_id,
            "username": uname,
            "is_system_admin": bool(is_sys_admin),
            "created_at": now,
        }

    def authenticate_user(self, username: str, password: str) -> Optional[dict]:
        """Verify username and password, returning user metadata or None."""
        uname = str(username or "").strip()
        if not uname or not password:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, username, password_hash, salt, is_system_admin, created_at FROM users WHERE username = ?",
                (uname,),
            ).fetchone()
        if row is None:
            return None
        computed = _hash_password(password, row["salt"])
        if not hmac.compare_digest(computed, row["password_hash"]):
            return None
        return {
            "id": int(row["id"]),
            "username": row["username"],
            "is_system_admin": bool(row["is_system_admin"]),
            "created_at": row["created_at"],
        }

    def get_user_by_id(self, user_id: int) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, username, is_system_admin, created_at FROM users WHERE id = ?",
                (int(user_id),),
            ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["is_system_admin"] = bool(d["is_system_admin"])
        return d

    def get_user_by_username(self, username: str) -> Optional[dict]:
        uname = str(username or "").strip()
        if not uname:
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, username, is_system_admin, created_at FROM users WHERE username = ?",
                (uname,),
            ).fetchone()
        if row is None:
            return None
        d = dict(row)
        d["is_system_admin"] = bool(d["is_system_admin"])
        return d

    def _generate_unique_farm_id(self, conn: sqlite3.Connection) -> str:
        for _ in range(32):
            suffix = "".join(secrets.choice(_FARM_ID_ALPHABET) for _ in range(6))
            candidate = f"VFL-{suffix}"
            row = conn.execute(
                "SELECT 1 FROM farms WHERE farm_id = ?", (candidate,)
            ).fetchone()
            if row is None:
                return candidate
        raise RuntimeError("Failed to generate a unique farm ID.")

    def create_farm(
        self, admin_user_id: int, name: str, farm_id: Optional[str] = None
    ) -> dict:
        """Register a new farm and grant its creator full admin ownership (System Admin only)."""
        clean_name = str(name or "").strip()
        if not clean_name or len(clean_name) > 80:
            raise ValueError("Farm name must be between 1 and 80 characters.")

        now = utc_now_iso()
        with self._connect() as conn:
            owner = conn.execute(
                "SELECT id, username, is_system_admin FROM users WHERE id = ?",
                (int(admin_user_id),),
            ).fetchone()
            if owner is None:
                raise LookupError("Admin user account not found.")
            if not bool(owner["is_system_admin"]):
                raise PermissionError("Only the System Admin can create new farms.")

            if farm_id is not None:
                fid = validate_farm_id(farm_id)
                exists = conn.execute(
                    "SELECT 1 FROM farms WHERE farm_id = ?", (fid,)
                ).fetchone()
                if exists is not None:
                    raise ValueError(f"Farm ID '{fid}' already exists.")
            else:
                fid = self._generate_unique_farm_id(conn)

            with conn:
                conn.execute(
                    "INSERT INTO farms (farm_id, name, admin_user_id, created_at) VALUES (?, ?, ?, ?)",
                    (fid, clean_name, int(admin_user_id), now),
                )
                conn.execute(
                    """
                    INSERT INTO farm_permissions (farm_id, user_id, role, allowed_zones_json, updated_at)
                    VALUES (?, ?, 'admin', '["*"]', ?)
                    """,
                    (fid, int(admin_user_id), now),
                )
        return {
            "farm_id": fid,
            "name": clean_name,
            "admin_user_id": int(admin_user_id),
            "admin_username": owner["username"],
            "created_at": now,
        }

    def get_farm(self, farm_id: str) -> Optional[dict]:
        fid = validate_farm_id(farm_id)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT f.farm_id, f.name, f.admin_user_id, u.username AS admin_username, f.created_at
                FROM farms f
                JOIN users u ON u.id = f.admin_user_id
                WHERE f.farm_id = ?
                """,
                (fid,),
            ).fetchone()
        return dict(row) if row is not None else None

    def list_user_farms(self, user_id: int) -> List[dict]:
        """List all farms the user owns or has been granted access to."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT f.farm_id, f.name, f.admin_user_id, u.username AS admin_username,
                       f.created_at, p.role, p.allowed_zones_json, p.updated_at
                FROM farm_permissions p
                JOIN farms f ON f.farm_id = p.farm_id
                JOIN users u ON u.id = f.admin_user_id
                WHERE p.user_id = ?
                ORDER BY (p.role = 'admin') DESC, f.created_at DESC
                """,
                (int(user_id),),
            ).fetchall()
        results: List[dict] = []
        for row in rows:
            d = dict(row)
            d["allowed_zones"] = json.loads(d.pop("allowed_zones_json"))
            results.append(d)
        return results

    def check_access(self, user_id: int, farm_id: str) -> dict:
        """Verify farm existence and explicit RBAC permission for user_id."""
        fid = validate_farm_id(farm_id)
        with self._connect() as conn:
            farm_row = conn.execute(
                "SELECT farm_id, name, admin_user_id FROM farms WHERE farm_id = ?",
                (fid,),
            ).fetchone()
            if farm_row is None:
                raise LookupError(f"Farm ID '{fid}' not found.")
            perm_row = conn.execute(
                """
                SELECT role, allowed_zones_json
                FROM farm_permissions
                WHERE farm_id = ? AND user_id = ?
                """,
                (fid, int(user_id)),
            ).fetchone()
            if perm_row is None:
                raise PermissionError(
                    f"Access denied: Farm Admin of '{fid}' has not granted you access."
                )

        role = perm_row["role"]
        allowed_zones = json.loads(perm_row["allowed_zones_json"])
        is_admin = role == "admin" and int(farm_row["admin_user_id"]) == int(user_id)
        return {
            "farm_id": fid,
            "farm_name": farm_row["name"],
            "admin_user_id": int(farm_row["admin_user_id"]),
            "user_id": int(user_id),
            "role": role,
            "allowed_zones": list(allowed_zones),
            "is_admin": is_admin,
        }

    def _require_admin(self, conn: sqlite3.Connection, fid: str, acting_user_id: int) -> sqlite3.Row:
        farm_row = conn.execute(
            "SELECT farm_id, name, admin_user_id, created_at FROM farms WHERE farm_id = ?",
            (fid,),
        ).fetchone()
        if farm_row is None:
            raise LookupError(f"Farm ID '{fid}' not found.")
        if int(farm_row["admin_user_id"]) != int(acting_user_id):
            raise PermissionError("Only the Farm Admin can perform this administrative action.")
        return farm_row

    def grant_permission(
        self,
        farm_id: str,
        acting_user_id: int,
        target_username: str,
        role: str,
        allowed_zones: List[str],
    ) -> dict:
        """Grant or update a member's role and allowed zone list on a farm."""
        fid = validate_farm_id(farm_id)
        clean_role = str(role or "").strip().lower()
        if clean_role not in ("operator", "viewer"):
            raise ValueError("Member role must be 'operator' or 'viewer'.")

        zones_clean = sorted({str(z).strip() for z in allowed_zones if str(z).strip()})
        if not zones_clean:
            raise ValueError("At least one allowed zone must be assigned.")

        uname = str(target_username or "").strip()
        now = utc_now_iso()

        with self._connect() as conn:
            self._require_admin(conn, fid, acting_user_id)
            target = conn.execute(
                "SELECT id, username FROM users WHERE username = ?", (uname,)
            ).fetchone()
            if target is None:
                raise LookupError(
                    f"User '{uname}' not found. Ask them to register an account first."
                )
            target_uid = int(target["id"])
            if target_uid == int(acting_user_id):
                raise ValueError("Cannot modify the Farm Admin's own role.")

            with conn:
                conn.execute(
                    """
                    INSERT INTO farm_permissions (farm_id, user_id, role, allowed_zones_json, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(farm_id, user_id) DO UPDATE SET
                        role = excluded.role,
                        allowed_zones_json = excluded.allowed_zones_json,
                        updated_at = excluded.updated_at
                    """,
                    (fid, target_uid, clean_role, json.dumps(zones_clean), now),
                )
        return {
            "farm_id": fid,
            "user_id": target_uid,
            "username": target["username"],
            "role": clean_role,
            "allowed_zones": zones_clean,
            "updated_at": now,
        }

    def revoke_permission(
        self, farm_id: str, acting_user_id: int, target_username: str
    ) -> bool:
        """Remove a non-admin user's permission to access a farm."""
        fid = validate_farm_id(farm_id)
        uname = str(target_username or "").strip()
        with self._connect() as conn:
            self._require_admin(conn, fid, acting_user_id)
            target = conn.execute(
                "SELECT id FROM users WHERE username = ?", (uname,)
            ).fetchone()
            if target is None:
                return False
            target_uid = int(target["id"])
            if target_uid == int(acting_user_id):
                raise ValueError("Cannot revoke the Farm Admin's own access.")
            with conn:
                cur = conn.execute(
                    "DELETE FROM farm_permissions WHERE farm_id = ? AND user_id = ?",
                    (fid, target_uid),
                )
                return cur.rowcount > 0

    def list_farm_permissions(self, farm_id: str, acting_user_id: int) -> List[dict]:
        """List all members granted access to the farm (Admin-only)."""
        fid = validate_farm_id(farm_id)
        with self._connect() as conn:
            self._require_admin(conn, fid, acting_user_id)
            rows = conn.execute(
                """
                SELECT p.user_id, u.username, p.role, p.allowed_zones_json, p.updated_at
                FROM farm_permissions p
                JOIN users u ON u.id = p.user_id
                WHERE p.farm_id = ?
                ORDER BY (p.role = 'admin') DESC, LOWER(u.username) ASC
                """,
                (fid,),
            ).fetchall()
        out: List[dict] = []
        for row in rows:
            d = dict(row)
            d["allowed_zones"] = json.loads(d.pop("allowed_zones_json"))
            out.append(d)
        return out

    def prune_obsolete_zone_grants(self, farm_id: str, valid_zone_ids: List[str]) -> None:
        """Intersect non-admin allowed_zones with valid_zone_ids after a map layout change."""
        fid = validate_farm_id(farm_id)
        valid_set = set(valid_zone_ids)
        now = utc_now_iso()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT user_id, allowed_zones_json FROM farm_permissions WHERE farm_id = ? AND role != 'admin'",
                (fid,),
            ).fetchall()
            with conn:
                for row in rows:
                    zones = json.loads(row["allowed_zones_json"])
                    filtered = [z for z in zones if z in valid_set]
                    if filtered != zones:
                        conn.execute(
                            """
                            UPDATE farm_permissions
                            SET allowed_zones_json = ?, updated_at = ?
                            WHERE farm_id = ? AND user_id = ?
                            """,
                            (json.dumps(filtered), now, fid, int(row["user_id"])),
                        )

    def delete_farm_record(self, farm_id: str, acting_user_id: int) -> dict:
        """Delete farm metadata and cascaded permissions (strictly Admin-only)."""
        fid = validate_farm_id(farm_id)
        with self._connect() as conn:
            farm_row = self._require_admin(conn, fid, acting_user_id)
            deleted = dict(farm_row)
            with conn:
                conn.execute("DELETE FROM farms WHERE farm_id = ?", (fid,))
        return deleted
