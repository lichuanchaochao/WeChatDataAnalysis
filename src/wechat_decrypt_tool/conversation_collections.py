from __future__ import annotations

import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any


_COLLECTIONS_LOCK = threading.RLock()
_COLLECTIONS_DB_NAME = "collections.sqlite3"


def _collections_db_path(account_dir: Path) -> Path:
    cache_dir = Path(account_dir) / "_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir / _COLLECTIONS_DB_NAME


def _connect(account_dir: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(_collections_db_path(account_dir)), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS collections (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 1,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS collections_created ON collections(created_at DESC, id DESC)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS collection_members (
            collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
            username TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT '',
            added_at REAL NOT NULL,
            PRIMARY KEY (collection_id, username)
        )
        """
    )
    return conn


def list_collections(account_dir: Path) -> list[dict[str, Any]]:
    with _COLLECTIONS_LOCK:
        conn = _connect(account_dir)
        try:
            cols = conn.execute(
                "SELECT id, name, revision, created_at, updated_at FROM collections ORDER BY created_at ASC, id ASC"
            ).fetchall()
            members = conn.execute(
                "SELECT collection_id, username, display_name, added_at FROM collection_members ORDER BY added_at DESC"
            ).fetchall()
        finally:
            conn.close()

    by_col: dict[str, list[dict[str, Any]]] = {}
    for m in members:
        cid = str(m["collection_id"])
        by_col.setdefault(cid, []).append(
            {
                "username": str(m["username"]),
                "displayName": str(m["display_name"] or ""),
                "addedAt": float(m["added_at"] or 0),
            }
        )

    out: list[dict[str, Any]] = []
    for c in cols:
        cid = str(c["id"])
        m_list = by_col.get(cid, [])
        out.append(
            {
                "id": cid,
                "name": str(c["name"]),
                "revision": int(c["revision"] or 1),
                "createdAt": float(c["created_at"] or 0),
                "updatedAt": float(c["updated_at"] or 0),
                "memberCount": len(m_list),
                "usernames": [m["username"] for m in m_list],
                "members": m_list,
            }
        )
    return out


def create_collection(account_dir: Path, name: str) -> dict[str, Any]:
    clean = str(name or "").strip()
    if not clean:
        raise ValueError("分组名称不能为空。")
    if len(clean) > 40:
        raise ValueError("分组名称不能超过 40 个字符。")
    now = time.time()
    cid = f"col_{uuid.uuid4().hex[:12]}"
    with _COLLECTIONS_LOCK:
        conn = _connect(account_dir)
        try:
            conn.execute(
                "INSERT INTO collections (id, name, revision, created_at, updated_at) VALUES (?, ?, 1, ?, ?)",
                (cid, clean, now, now),
            )
            conn.commit()
        finally:
            conn.close()
    return {
        "id": cid,
        "name": clean,
        "revision": 1,
        "createdAt": now,
        "updatedAt": now,
        "memberCount": 0,
        "usernames": [],
        "members": [],
    }


def delete_collection(account_dir: Path, collection_id: str) -> bool:
    cid = str(collection_id or "").strip()
    if not cid:
        return False
    with _COLLECTIONS_LOCK:
        conn = _connect(account_dir)
        try:
            cur = conn.execute("DELETE FROM collections WHERE id = ?", (cid,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def add_collection_member(
    account_dir: Path,
    collection_id: str,
    username: str,
    display_name: str = "",
) -> dict[str, Any]:
    cid = str(collection_id or "").strip()
    uname = str(username or "").strip()
    if not cid or not uname:
        raise ValueError("缺少分组 ID 或会话账号。")
    now = time.time()
    with _COLLECTIONS_LOCK:
        conn = _connect(account_dir)
        try:
            row = conn.execute("SELECT id FROM collections WHERE id = ?", (cid,)).fetchone()
            if row is None:
                raise KeyError("分组不存在。")
            conn.execute(
                """
                INSERT INTO collection_members (collection_id, username, display_name, added_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(collection_id, username) DO UPDATE SET
                    display_name = excluded.display_name,
                    added_at = excluded.added_at
                """,
                (cid, uname, str(display_name or "").strip(), now),
            )
            conn.execute(
                "UPDATE collections SET revision = revision + 1, updated_at = ? WHERE id = ?",
                (now, cid),
            )
            conn.commit()
        finally:
            conn.close()
    return {"collectionId": cid, "username": uname, "displayName": str(display_name or "").strip(), "addedAt": now}


def remove_collection_member(account_dir: Path, collection_id: str, username: str) -> bool:
    cid = str(collection_id or "").strip()
    uname = str(username or "").strip()
    if not cid or not uname:
        return False
    now = time.time()
    with _COLLECTIONS_LOCK:
        conn = _connect(account_dir)
        try:
            cur = conn.execute(
                "DELETE FROM collection_members WHERE collection_id = ? AND username = ?",
                (cid, uname),
            )
            if cur.rowcount > 0:
                conn.execute(
                    "UPDATE collections SET revision = revision + 1, updated_at = ? WHERE id = ?",
                    (now, cid),
                )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()
