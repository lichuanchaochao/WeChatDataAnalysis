"""Local read-only group member history & removed-member tracker.

Strictly adheres to the read-only boundary toward WeChat databases:
- Never writes to live WCDB or decrypted WeChat SQLite files.
- Stores persistent group member snapshots & removed-member records in
  `get_output_databases_dir() / "ai.sqlite3"`.

Combines three read-only discovery layers so both future removals (including silent
members) and historical already-removed members are surfaced cleanly:
1. Snapshot diff (`snapshot_diff`): diffs live `chatroom_member` against previously
   observed active members in `group_member_history`.
2. Decrypted `contact.db` diff (`decrypted_contact_diff`): when reading realtime WCDB,
   compares against an older decrypted `contact.db` snapshot if present.
3. Message history speaker backfill (`message_history`): aggregates historical senders
   from `Msg_<md5>` JOIN `Name2Id` on first scan for a group and resolves their names
   from `contact` / `stranger`.
"""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Optional

from .app_paths import get_output_databases_dir
from .chat_helpers import _pick_display_name, _resolve_msg_table_name
from .logging_config import get_logger
from .media_helpers import _resolve_account_db_storage_dir

logger = get_logger(__name__)

_SYSTEM_USERNAMES = {
    "filehelper",
    "fmessage",
    "floatbottle",
    "medianote",
    "newsapp",
    "qmessage",
    "qqmail",
    "tmessage",
    "brandsessionholder",
    "brandservicesessionholder",
    "notifymessage",
    "opencustomerservicemsg",
    "notification_messages",
    "userexperience_alarm",
    "weixin",
    "wechat",
}

_BASELINE_LOCK = threading.Lock()
_BASELINE_LAST_RUN: dict[str, float] = {}
_BASELINE_IN_FLIGHT: set[str] = set()
_BASELINE_THROTTLE_SECONDS = 300.0


def _db_path(root: Path | None = None) -> Path:
    base = Path(root) if root is not None else get_output_databases_dir()
    base.mkdir(parents=True, exist_ok=True)
    return base / "ai.sqlite3"


def _connect(root: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(_db_path(root)), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    _ensure_schema(conn)
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS group_member_history (
            account TEXT NOT NULL,
            chatroom_username TEXT NOT NULL,
            member_username TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT '',
            remark TEXT NOT NULL DEFAULT '',
            nick_name TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'active',
            detect_source TEXT NOT NULL DEFAULT 'snapshot',
            first_seen_at INTEGER NOT NULL DEFAULT 0,
            last_seen_at INTEGER NOT NULL DEFAULT 0,
            removed_at INTEGER NOT NULL DEFAULT 0,
            rejoined_at INTEGER NOT NULL DEFAULT 0,
            last_message_at INTEGER NOT NULL DEFAULT 0,
            message_count INTEGER NOT NULL DEFAULT 0,
            updated_at INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (account, chatroom_username, member_username)
        );
        CREATE INDEX IF NOT EXISTS idx_gmh_acc_room_status
            ON group_member_history(account, chatroom_username, status, removed_at DESC, last_message_at DESC);

        CREATE TABLE IF NOT EXISTS group_member_sync_meta (
            account TEXT NOT NULL,
            chatroom_username TEXT NOT NULL,
            active_count INTEGER NOT NULL DEFAULT 0,
            removed_count INTEGER NOT NULL DEFAULT 0,
            history_backfilled INTEGER NOT NULL DEFAULT 0,
            last_synced_at INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (account, chatroom_username)
        );
        """
    )


def _sql_literal(value: Any) -> str:
    return "'" + str(value or "").replace("'", "''") + "'"


def _norm_str(value: Any) -> str:
    return str(value or "").strip()


def _pick_ci(row: dict[str, Any], *keys: str) -> Any:
    if not isinstance(row, dict):
        return None
    for k in keys:
        if k in row and row[k] is not None:
            return row[k]
    lower_map = {str(k).lower(): v for k, v in row.items()}
    for k in keys:
        v = lower_map.get(k.lower())
        if v is not None:
            return v
    return None


def _is_valid_group_member_username(username: str, chatroom_username: str = "") -> bool:
    u = _norm_str(username)
    if not u:
        return False
    low = u.lower()
    if chatroom_username and low == _norm_str(chatroom_username).lower():
        return False
    if low.endswith("@chatroom") or low.endswith("@im.chatroom"):
        return False
    if low.startswith("gh_") or low in _SYSTEM_USERNAMES:
        return False
    return True


def _resolve_best_display_name(
    *,
    member_username: str,
    display_name: str = "",
    remark: str = "",
    nick_name: str = "",
) -> str:
    for candidate in (remark, nick_name, display_name):
        c = _norm_str(candidate)
        if c and c != member_username:
            return c
    return _norm_str(display_name) or _norm_str(member_username)


def _row_to_removed_item(row: sqlite3.Row) -> dict[str, Any]:
    uname = _norm_str(row["member_username"])
    remark = _norm_str(row["remark"])
    nick_name = _norm_str(row["nick_name"])
    display_name = _resolve_best_display_name(
        member_username=uname,
        display_name=_norm_str(row["display_name"]),
        remark=remark,
        nick_name=nick_name,
    )
    return {
        "username": uname,
        "displayName": display_name,
        "remark": remark,
        "nickName": nick_name,
        "status": _norm_str(row["status"]) or "removed",
        "detectSource": _norm_str(row["detect_source"]) or "snapshot_diff",
        "firstSeenAt": int(row["first_seen_at"] or 0),
        "lastSeenAt": int(row["last_seen_at"] or 0),
        "removedAt": int(row["removed_at"] or 0),
        "rejoinedAt": int(row["rejoined_at"] or 0),
        "lastMessageAt": int(row["last_message_at"] or 0),
        "messageCount": int(row["message_count"] or 0),
    }


def _sync_single_group_in_conn(
    conn: sqlite3.Connection,
    account: str,
    chatroom_username: str,
    current_members: list[dict[str, Any]],
    *,
    now: int,
) -> dict[str, Any]:
    acc = _norm_str(account)
    room = _norm_str(chatroom_username)
    if not acc or not room:
        return {"activeCount": 0, "removedCount": 0, "newlyRemoved": [], "newlyRejoined": []}

    current_map: dict[str, dict[str, str]] = {}
    for m in current_members or []:
        if not isinstance(m, dict):
            continue
        uname = _norm_str(_pick_ci(m, "username", "user_name", "member_username"))
        if not _is_valid_group_member_username(uname, room):
            continue
        remark = _norm_str(_pick_ci(m, "remark"))
        nick_name = _norm_str(_pick_ci(m, "nick_name", "nickName", "nickname"))
        dname = _resolve_best_display_name(
            member_username=uname,
            display_name=_norm_str(_pick_ci(m, "displayName", "display_name")),
            remark=remark,
            nick_name=nick_name,
        )
        current_map[uname] = {
            "display_name": dname,
            "remark": remark,
            "nick_name": nick_name,
        }

    existing_rows = conn.execute(
        """
        SELECT member_username, display_name, remark, nick_name, status, detect_source,
               first_seen_at, last_seen_at, removed_at, rejoined_at, last_message_at, message_count
        FROM group_member_history
        WHERE account = ? AND chatroom_username = ?
        """,
        (acc, room),
    ).fetchall()
    existing_map = {str(r["member_username"]): r for r in existing_rows}

    newly_removed: list[str] = []
    newly_rejoined: list[str] = []

    for uname, info in current_map.items():
        prev = existing_map.get(uname)
        if prev is None:
            conn.execute(
                """
                INSERT INTO group_member_history (
                    account, chatroom_username, member_username,
                    display_name, remark, nick_name,
                    status, detect_source, first_seen_at, last_seen_at,
                    removed_at, rejoined_at, last_message_at, message_count, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'active', 'snapshot', ?, ?, 0, 0, 0, 0, ?)
                """,
                (acc, room, uname, info["display_name"], info["remark"], info["nick_name"], now, now, now),
            )
            continue

        prev_status = _norm_str(prev["status"])
        merged_remark = info["remark"] or _norm_str(prev["remark"])
        merged_nick = info["nick_name"] or _norm_str(prev["nick_name"])
        merged_display = _resolve_best_display_name(
            member_username=uname,
            display_name=info["display_name"] or _norm_str(prev["display_name"]),
            remark=merged_remark,
            nick_name=merged_nick,
        )
        if prev_status in ("removed", "ignored"):
            newly_rejoined.append(uname)
            conn.execute(
                """
                UPDATE group_member_history
                SET display_name = ?, remark = ?, nick_name = ?,
                    status = 'active', last_seen_at = ?, removed_at = 0,
                    rejoined_at = ?, updated_at = ?
                WHERE account = ? AND chatroom_username = ? AND member_username = ?
                """,
                (merged_display, merged_remark, merged_nick, now, now, now, acc, room, uname),
            )
        else:
            conn.execute(
                """
                UPDATE group_member_history
                SET display_name = ?, remark = ?, nick_name = ?,
                    last_seen_at = ?, updated_at = ?
                WHERE account = ? AND chatroom_username = ? AND member_username = ?
                """,
                (merged_display, merged_remark, merged_nick, now, now, acc, room, uname),
            )

    for uname, prev in existing_map.items():
        if uname in current_map:
            continue
        if _norm_str(prev["status"]) == "active":
            newly_removed.append(uname)
            conn.execute(
                """
                UPDATE group_member_history
                SET status = 'removed', detect_source = 'snapshot_diff',
                    removed_at = ?, updated_at = ?
                WHERE account = ? AND chatroom_username = ? AND member_username = ?
                """,
                (now, now, acc, room, uname),
            )

    removed_count_row = conn.execute(
        """
        SELECT COUNT(1) AS cnt
        FROM group_member_history
        WHERE account = ? AND chatroom_username = ? AND status = 'removed'
        """,
        (acc, room),
    ).fetchone()
    removed_count = int(removed_count_row["cnt"] if removed_count_row else 0)

    conn.execute(
        """
        INSERT INTO group_member_sync_meta (
            account, chatroom_username, active_count, removed_count, history_backfilled, last_synced_at
        ) VALUES (?, ?, ?, ?, 0, ?)
        ON CONFLICT(account, chatroom_username) DO UPDATE SET
            active_count = excluded.active_count,
            removed_count = excluded.removed_count,
            last_synced_at = excluded.last_synced_at
        """,
        (acc, room, len(current_map), removed_count, now),
    )

    return {
        "activeCount": len(current_map),
        "removedCount": removed_count,
        "newlyRemoved": newly_removed,
        "newlyRejoined": newly_rejoined,
    }


def sync_group_members_snapshot(
    account: str,
    chatroom_username: str,
    current_members: list[dict[str, Any]],
    *,
    now_ts: int | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    now = int(now_ts or time.time())
    with _connect(root) as conn:
        return _sync_single_group_in_conn(conn, account, chatroom_username, current_members, now=now)


def _open_ro_sqlite(db_path: Path) -> sqlite3.Connection:
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
    except Exception:
        conn = sqlite3.connect(str(db_path), timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def _read_decrypted_contact_group_members(account_dir: Path, chatroom_username: str) -> list[dict[str, Any]]:
    contact_db = Path(account_dir) / "contact.db"
    if not contact_db.is_file():
        return []
    sql = f"""
        SELECT nm.username AS username,
               COALESCE(NULLIF(c.remark, ''), NULLIF(s.remark, ''), '') AS remark,
               COALESCE(NULLIF(c.nick_name, ''), NULLIF(s.nick_name, ''), '') AS nick_name
        FROM chat_room cr
        JOIN chatroom_member cm ON cm.room_id = cr.id
        JOIN name2id nm ON nm.rowid = cm.member_id
        LEFT JOIN contact c ON c.username = nm.username
        LEFT JOIN stranger s ON s.username = nm.username
        WHERE cr.username = {_sql_literal(chatroom_username)}
    """
    conn = _open_ro_sqlite(contact_db)
    try:
        return [dict(r) for r in conn.execute(sql).fetchall()]
    except Exception:
        return []
    finally:
        conn.close()


def _aggregate_group_message_senders_realtime(
    account_dir: Path,
    chatroom_username: str,
    *,
    rt_conn: Any,
) -> dict[str, dict[str, int]]:
    from .chat_realtime_reader import _resolve_tables
    from .wcdb_realtime import exec_query as _wcdb_exec_query

    db_storage_dir = _resolve_account_db_storage_dir(account_dir)
    if db_storage_dir is None:
        return {}
    tables, _, _, _ = _resolve_tables(
        rt_conn=rt_conn,
        db_storage_dir=db_storage_dir,
        username=chatroom_username,
        exec_query=_wcdb_exec_query,
    )
    if not tables:
        return {}

    agg: dict[str, dict[str, int]] = {}
    for db_path, table_name in tables:
        safe_table = '"' + str(table_name).replace('"', '""') + '"'
        sql = (
            "SELECT n.user_name AS username, "
            "COUNT(1) AS message_count, "
            "COALESCE(MIN(m.create_time), 0) AS first_msg_time, "
            "COALESCE(MAX(m.create_time), 0) AS last_msg_time "
            f"FROM {safe_table} m "
            "JOIN Name2Id n ON m.real_sender_id = n.rowid "
            "WHERE m.real_sender_id IS NOT NULL AND m.real_sender_id > 0 "
            "GROUP BY n.user_name"
        )
        try:
            with rt_conn.lock:
                rows = _wcdb_exec_query(rt_conn.handle, kind="message", path=str(db_path), sql=sql)
        except Exception:
            continue
        for row in rows or []:
            uname = _norm_str(_pick_ci(row, "username", "user_name"))
            if not _is_valid_group_member_username(uname, chatroom_username):
                continue
            cnt = int(_pick_ci(row, "message_count") or 0)
            first_ts = int(_pick_ci(row, "first_msg_time") or 0)
            last_ts = int(_pick_ci(row, "last_msg_time") or 0)
            cur = agg.get(uname)
            if cur is None:
                agg[uname] = {"message_count": cnt, "first_msg_time": first_ts, "last_msg_time": last_ts}
            else:
                cur["message_count"] += cnt
                if first_ts > 0 and (cur["first_msg_time"] == 0 or first_ts < cur["first_msg_time"]):
                    cur["first_msg_time"] = first_ts
                if last_ts > cur["last_msg_time"]:
                    cur["last_msg_time"] = last_ts
    return agg


def _iter_decrypted_message_dbs(account_dir: Path) -> list[Path]:
    out: list[Path] = []
    try:
        for p in Path(account_dir).iterdir():
            if not p.is_file():
                continue
            low = p.name.lower()
            if re.match(r"^message(_\d+)?\.db$", low):
                out.append(p)
    except Exception:
        return []
    out.sort(key=lambda item: item.name.lower())
    return out


def _aggregate_group_message_senders_decrypted(
    account_dir: Path,
    chatroom_username: str,
) -> dict[str, dict[str, int]]:
    agg: dict[str, dict[str, int]] = {}
    for db_path in _iter_decrypted_message_dbs(account_dir):
        conn = _open_ro_sqlite(db_path)
        try:
            table_name = _resolve_msg_table_name(conn, chatroom_username)
            if not table_name:
                continue
            safe_table = '"' + str(table_name).replace('"', '""') + '"'
            sql = (
                "SELECT n.user_name AS username, "
                "COUNT(1) AS message_count, "
                "COALESCE(MIN(m.create_time), 0) AS first_msg_time, "
                "COALESCE(MAX(m.create_time), 0) AS last_msg_time "
                f"FROM {safe_table} m "
                "JOIN Name2Id n ON m.real_sender_id = n.rowid "
                "WHERE m.real_sender_id IS NOT NULL AND m.real_sender_id > 0 "
                "GROUP BY n.user_name"
            )
            rows = conn.execute(sql).fetchall()
        except Exception:
            continue
        finally:
            conn.close()
        for row in rows:
            uname = _norm_str(row["username"])
            if not _is_valid_group_member_username(uname, chatroom_username):
                continue
            cnt = int(row["message_count"] or 0)
            first_ts = int(row["first_msg_time"] or 0)
            last_ts = int(row["last_msg_time"] or 0)
            cur = agg.get(uname)
            if cur is None:
                agg[uname] = {"message_count": cnt, "first_msg_time": first_ts, "last_msg_time": last_ts}
            else:
                cur["message_count"] += cnt
                if first_ts > 0 and (cur["first_msg_time"] == 0 or first_ts < cur["first_msg_time"]):
                    cur["first_msg_time"] = first_ts
                if last_ts > cur["last_msg_time"]:
                    cur["last_msg_time"] = last_ts
    return agg


def _lookup_profiles_for_usernames(
    account_dir: Path,
    usernames: list[str],
    *,
    source_active: str,
    rt_conn: Any = None,
) -> dict[str, dict[str, str]]:
    uniq = list(dict.fromkeys([_norm_str(u) for u in usernames if _norm_str(u)]))
    if not uniq:
        return {}
    profiles: dict[str, dict[str, str]] = {}

    def _merge_rows(rows: list[dict[str, Any]]) -> None:
        for row in rows or []:
            u = _norm_str(_pick_ci(row, "username", "user_name"))
            if not u:
                continue
            remark = _norm_str(_pick_ci(row, "remark"))
            nick = _norm_str(_pick_ci(row, "nick_name", "nickName", "nickname"))
            prev = profiles.get(u) or {"remark": "", "nick_name": ""}
            if remark and not prev["remark"]:
                prev["remark"] = remark
            if nick and not prev["nick_name"]:
                prev["nick_name"] = nick
            profiles[u] = prev

    chunk_size = 80
    if source_active == "realtime" and rt_conn is not None:
        from .wcdb_realtime import exec_query as _wcdb_exec_query

        for i in range(0, len(uniq), chunk_size):
            chunk = uniq[i : i + chunk_size]
            in_sql = ", ".join(_sql_literal(u) for u in chunk)
            for table in ("contact", "stranger"):
                sql = f"SELECT username, remark, nick_name FROM {table} WHERE username IN ({in_sql})"
                try:
                    with rt_conn.lock:
                        rows = _wcdb_exec_query(rt_conn.handle, kind="contact", path=None, sql=sql)
                    _merge_rows(rows)
                except Exception:
                    continue

    # Fallback / supplement from decrypted contact.db if any names are still missing
    missing = [u for u in uniq if not (profiles.get(u, {}).get("remark") or profiles.get(u, {}).get("nick_name"))]
    contact_db = Path(account_dir) / "contact.db"
    if missing and contact_db.is_file():
        conn = _open_ro_sqlite(contact_db)
        try:
            for i in range(0, len(missing), chunk_size):
                chunk = missing[i : i + chunk_size]
                placeholders = ", ".join("?" for _ in chunk)
                for table in ("contact", "stranger"):
                    try:
                        rows = conn.execute(
                            f"SELECT username, remark, nick_name FROM {table} WHERE username IN ({placeholders})",
                            chunk,
                        ).fetchall()
                        _merge_rows([dict(r) for r in rows])
                    except Exception:
                        continue
        finally:
            conn.close()

    return profiles


def backfill_removed_members_from_sources(
    account_dir: Path,
    chatroom_username: str,
    current_member_ids: set[str],
    *,
    source_active: str,
    rt_conn: Any = None,
    force: bool = False,
    now_ts: int | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    acc = Path(account_dir).name
    room = _norm_str(chatroom_username)
    now = int(now_ts or time.time())
    if not acc or not room:
        return {"ran": False, "added": 0}

    with _connect(root) as conn:
        meta = conn.execute(
            "SELECT history_backfilled FROM group_member_sync_meta WHERE account = ? AND chatroom_username = ?",
            (acc, room),
        ).fetchone()
        if not force and meta is not None and int(meta["history_backfilled"] or 0) == 1:
            return {"ran": False, "added": 0}

    # Layer A: old decrypted contact.db comparison (captures silent members present at decrypt time)
    old_contact_members: dict[str, dict[str, str]] = {}
    if source_active == "realtime":
        for row in _read_decrypted_contact_group_members(account_dir, room):
            uname = _norm_str(_pick_ci(row, "username", "user_name"))
            if not _is_valid_group_member_username(uname, room) or uname in current_member_ids:
                continue
            remark = _norm_str(_pick_ci(row, "remark"))
            nick = _norm_str(_pick_ci(row, "nick_name", "nickName"))
            old_contact_members[uname] = {
                "remark": remark,
                "nick_name": nick,
                "display_name": _pick_display_name(row, uname),
            }

    # Layer B: historical message senders in this group
    sender_stats: dict[str, dict[str, int]] = {}
    if source_active == "realtime" and rt_conn is not None:
        try:
            sender_stats = _aggregate_group_message_senders_realtime(account_dir, room, rt_conn=rt_conn)
        except Exception as exc:
            logger.debug("[group-history] realtime sender scan skipped for %s: %s", room, exc)
    if not sender_stats:
        try:
            sender_stats = _aggregate_group_message_senders_decrypted(account_dir, room)
        except Exception as exc:
            logger.debug("[group-history] decrypted sender scan skipped for %s: %s", room, exc)

    removed_speakers = {
        uname: stats
        for uname, stats in sender_stats.items()
        if uname not in current_member_ids and _is_valid_group_member_username(uname, room)
    }

    candidate_usernames = list(dict.fromkeys(list(old_contact_members.keys()) + list(removed_speakers.keys())))
    profiles = _lookup_profiles_for_usernames(
        account_dir,
        candidate_usernames,
        source_active=source_active,
        rt_conn=rt_conn,
    )

    added = 0
    with _connect(root) as conn:
        existing_rows = conn.execute(
            """
            SELECT member_username, display_name, remark, nick_name, status, detect_source,
                   first_seen_at, last_seen_at, removed_at, last_message_at, message_count
            FROM group_member_history
            WHERE account = ? AND chatroom_username = ?
            """,
            (acc, room),
        ).fetchall()
        existing_map = {str(r["member_username"]): r for r in existing_rows}

        for uname in candidate_usernames:
            old_info = old_contact_members.get(uname)
            spk = removed_speakers.get(uname)
            prof = profiles.get(uname) or {}

            remark = _norm_str(prof.get("remark") or (old_info or {}).get("remark"))
            nick = _norm_str(prof.get("nick_name") or (old_info or {}).get("nick_name"))
            dname = _resolve_best_display_name(
                member_username=uname,
                display_name=_norm_str((old_info or {}).get("display_name")),
                remark=remark,
                nick_name=nick,
            )
            msg_count = int((spk or {}).get("message_count") or 0)
            first_msg = int((spk or {}).get("first_msg_time") or 0)
            last_msg = int((spk or {}).get("last_msg_time") or 0)
            detect_src = "decrypted_contact_diff" if old_info is not None else "message_history"

            prev = existing_map.get(uname)
            if prev is None:
                added += 1
                conn.execute(
                    """
                    INSERT INTO group_member_history (
                        account, chatroom_username, member_username,
                        display_name, remark, nick_name,
                        status, detect_source, first_seen_at, last_seen_at,
                        removed_at, rejoined_at, last_message_at, message_count, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'removed', ?, ?, ?, 0, 0, ?, ?, ?)
                    """,
                    (
                        acc,
                        room,
                        uname,
                        dname,
                        remark,
                        nick,
                        detect_src,
                        first_msg,
                        last_msg,
                        last_msg,
                        msg_count,
                        now,
                    ),
                )
            else:
                # Enrich existing record without overriding active/ignored status or snapshot_diff source
                merged_remark = _norm_str(prev["remark"]) or remark
                merged_nick = _norm_str(prev["nick_name"]) or nick
                merged_display = _resolve_best_display_name(
                    member_username=uname,
                    display_name=_norm_str(prev["display_name"]) or dname,
                    remark=merged_remark,
                    nick_name=merged_nick,
                )
                merged_cnt = max(int(prev["message_count"] or 0), msg_count)
                merged_last_msg = max(int(prev["last_message_at"] or 0), last_msg)
                conn.execute(
                    """
                    UPDATE group_member_history
                    SET display_name = ?, remark = ?, nick_name = ?,
                        message_count = ?, last_message_at = ?, updated_at = ?
                    WHERE account = ? AND chatroom_username = ? AND member_username = ?
                    """,
                    (merged_display, merged_remark, merged_nick, merged_cnt, merged_last_msg, now, acc, room, uname),
                )

        # Also enrich active members' message_count if convenient? Keep backfill focused on removed members.
        removed_count_row = conn.execute(
            """
            SELECT COUNT(1) AS cnt
            FROM group_member_history
            WHERE account = ? AND chatroom_username = ? AND status = 'removed'
            """,
            (acc, room),
        ).fetchone()
        removed_count = int(removed_count_row["cnt"] if removed_count_row else 0)

        conn.execute(
            """
            INSERT INTO group_member_sync_meta (
                account, chatroom_username, active_count, removed_count, history_backfilled, last_synced_at
            ) VALUES (?, ?, ?, ?, 1, ?)
            ON CONFLICT(account, chatroom_username) DO UPDATE SET
                removed_count = excluded.removed_count,
                history_backfilled = 1,
                last_synced_at = excluded.last_synced_at
            """,
            (acc, room, len(current_member_ids), removed_count, now),
        )

    return {"ran": True, "added": added}


def list_removed_group_members(
    account: str,
    chatroom_username: str,
    *,
    include_ignored: bool = False,
    root: Path | None = None,
) -> dict[str, Any]:
    acc = _norm_str(account)
    room = _norm_str(chatroom_username)
    if not acc or not room:
        return {"members": [], "removedCount": 0, "ignoredCount": 0, "historyBackfilled": False}

    with _connect(root) as conn:
        statuses = ("removed", "ignored") if include_ignored else ("removed",)
        placeholders = ", ".join("?" for _ in statuses)
        rows = conn.execute(
            f"""
            SELECT member_username, display_name, remark, nick_name, status, detect_source,
                   first_seen_at, last_seen_at, removed_at, rejoined_at, last_message_at, message_count
            FROM group_member_history
            WHERE account = ? AND chatroom_username = ? AND status IN ({placeholders})
            ORDER BY
                CASE WHEN status = 'removed' THEN 0 ELSE 1 END ASC,
                COALESCE(NULLIF(removed_at, 0), NULLIF(last_message_at, 0), last_seen_at) DESC,
                message_count DESC,
                member_username ASC
            """,
            (acc, room, *statuses),
        ).fetchall()

        counts = conn.execute(
            """
            SELECT
                SUM(CASE WHEN status = 'removed' THEN 1 ELSE 0 END) AS removed_cnt,
                SUM(CASE WHEN status = 'ignored' THEN 1 ELSE 0 END) AS ignored_cnt
            FROM group_member_history
            WHERE account = ? AND chatroom_username = ?
            """,
            (acc, room),
        ).fetchone()
        meta = conn.execute(
            "SELECT history_backfilled, last_synced_at FROM group_member_sync_meta WHERE account = ? AND chatroom_username = ?",
            (acc, room),
        ).fetchone()

    return {
        "members": [_row_to_removed_item(r) for r in rows],
        "removedCount": int((counts["removed_cnt"] if counts else 0) or 0),
        "ignoredCount": int((counts["ignored_cnt"] if counts else 0) or 0),
        "historyBackfilled": bool(meta and int(meta["history_backfilled"] or 0) == 1),
        "lastSyncedAt": int((meta["last_synced_at"] if meta else 0) or 0),
    }


def set_removed_member_ignored(
    account: str,
    chatroom_username: str,
    member_username: str,
    *,
    ignored: bool = True,
    now_ts: int | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    acc = _norm_str(account)
    room = _norm_str(chatroom_username)
    member = _norm_str(member_username)
    if not acc or not room or not member:
        raise ValueError("account, chatroom_username and member_username are required")
    now = int(now_ts or time.time())
    target_status = "ignored" if ignored else "removed"
    with _connect(root) as conn:
        row = conn.execute(
            """
            SELECT status FROM group_member_history
            WHERE account = ? AND chatroom_username = ? AND member_username = ?
            """,
            (acc, room, member),
        ).fetchone()
        if row is None:
            raise KeyError("Group member history record not found")
        if _norm_str(row["status"]) == "active":
            raise ValueError("Cannot hide an active group member")
        conn.execute(
            """
            UPDATE group_member_history
            SET status = ?, updated_at = ?
            WHERE account = ? AND chatroom_username = ? AND member_username = ?
            """,
            (target_status, now, acc, room, member),
        )
        cnt_row = conn.execute(
            """
            SELECT COUNT(1) AS cnt FROM group_member_history
            WHERE account = ? AND chatroom_username = ? AND status = 'removed'
            """,
            (acc, room),
        ).fetchone()
        conn.execute(
            """
            UPDATE group_member_sync_meta
            SET removed_count = ?, last_synced_at = ?
            WHERE account = ? AND chatroom_username = ?
            """,
            (int(cnt_row["cnt"] if cnt_row else 0), now, acc, room),
        )
    return {"ok": True, "username": member, "status": target_status}


def sync_all_groups_baseline(
    account_dir: Path,
    *,
    source_active: str,
    rt_conn: Any = None,
    now_ts: int | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """Snapshot all groups' current member rosters in one shot so future removals are captured."""
    acc = Path(account_dir).name
    now = int(now_ts or time.time())
    sql = """
        SELECT cr.username AS chatroom_username,
               nm.username AS username,
               COALESCE(NULLIF(c.remark, ''), NULLIF(s.remark, ''), '') AS remark,
               COALESCE(NULLIF(c.nick_name, ''), NULLIF(s.nick_name, ''), '') AS nick_name
        FROM chat_room cr
        JOIN chatroom_member cm ON cm.room_id = cr.id
        JOIN name2id nm ON nm.rowid = cm.member_id
        LEFT JOIN contact c ON c.username = nm.username
        LEFT JOIN stranger s ON s.username = nm.username
    """
    rows: list[dict[str, Any]] = []
    if source_active == "realtime" and rt_conn is not None:
        from .wcdb_realtime import exec_query as _wcdb_exec_query

        with rt_conn.lock:
            rows = _wcdb_exec_query(rt_conn.handle, kind="contact", path=None, sql=sql) or []
    else:
        contact_db = Path(account_dir) / "contact.db"
        if not contact_db.is_file():
            return {"groupsSynced": 0, "newlyRemovedTotal": 0}
        c_conn = _open_ro_sqlite(contact_db)
        try:
            rows = [dict(r) for r in c_conn.execute(sql).fetchall()]
        finally:
            c_conn.close()

    by_room: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        room = _norm_str(_pick_ci(row, "chatroom_username"))
        if not room or not room.endswith("@chatroom"):
            continue
        by_room.setdefault(room, []).append(row)

    newly_removed_total = 0
    with _connect(root) as conn:
        for room, members in by_room.items():
            res = _sync_single_group_in_conn(conn, acc, room, members, now=now)
            newly_removed_total += len(res.get("newlyRemoved") or [])

    return {"groupsSynced": len(by_room), "newlyRemovedTotal": newly_removed_total}


def maybe_schedule_all_groups_baseline(
    account_dir: Path,
    *,
    source_active: str,
) -> None:
    """Non-blocking throttled background baseline snapshot across all groups of an account."""
    acc = Path(account_dir).name
    if not acc:
        return
    now_mono = time.monotonic()
    with _BASELINE_LOCK:
        last_run = _BASELINE_LAST_RUN.get(acc, 0.0)
        if acc in _BASELINE_IN_FLIGHT or (now_mono - last_run) < _BASELINE_THROTTLE_SECONDS:
            return
        _BASELINE_IN_FLIGHT.add(acc)

    def _worker() -> None:
        try:
            rt_conn = None
            if source_active == "realtime":
                from .wcdb_realtime import WCDB_REALTIME

                try:
                    rt_conn = WCDB_REALTIME.ensure_connected(account_dir)
                except Exception:
                    rt_conn = None
            sync_all_groups_baseline(
                account_dir,
                source_active="realtime" if rt_conn is not None else "decrypted",
                rt_conn=rt_conn,
            )
            with _BASELINE_LOCK:
                _BASELINE_LAST_RUN[acc] = time.monotonic()
        except Exception as exc:
            logger.debug("[group-history] background baseline sync skipped for %s: %s", acc, exc)
        finally:
            with _BASELINE_LOCK:
                _BASELINE_IN_FLIGHT.discard(acc)

    threading.Thread(target=_worker, name=f"gm-baseline-{acc}", daemon=True).start()
