from __future__ import annotations

import sqlite3
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from .app_paths import get_output_databases_dir
from .crm_store import is_non_customer_account

SYSTEM_PREFIXES = ("filehelper", "weixin", "fmessage", "newsapp", "medianote", "qmessage")


def _account_dir(account: str) -> Path | None:
    acc = str(account or "").strip()
    if not acc:
        return None
    try:
        p = get_output_databases_dir() / acc
        return p if p.exists() else p
    except Exception:
        return None


def _contact_type(username: str) -> str:
    if username.endswith("@chatroom"):
        return "group"
    if username.startswith("gh_"):
        return "official"
    if username.startswith(SYSTEM_PREFIXES):
        return "system"
    return "friend"


def _normalize_contact(raw: dict[str, Any]) -> dict[str, Any]:
    username = str(
        raw.get("username")
        or raw.get("wxid")
        or raw.get("userName")
        or raw.get("user_name")
        or ""
    ).strip()
    remark = str(raw.get("remark") or raw.get("remarkName") or "").strip()
    nickname = str(raw.get("nickname") or raw.get("nick_name") or raw.get("nickName") or "").strip()
    alias = str(raw.get("alias") or "").strip()
    display = str(raw.get("displayName") or raw.get("display_name") or remark or nickname or alias or username).strip()
    return {
        "username": username,
        "displayName": display or username,
        "remark": remark,
        "nickname": nickname,
        "alias": alias,
        "type": _contact_type(username),
    }


def load_live_contacts(account: str) -> tuple[list[dict[str, Any]], str]:
    """Read-only live contacts from WCDB realtime or contact.db (never writes)."""
    acc_dir = _account_dir(account)
    if acc_dir and acc_dir.exists():
        try:
            from . import wcdb_realtime as wr

            conn = wr.WCDB_REALTIME.ensure_connected(acc_dir)
            lock = getattr(conn, "lock", None)
            ctx = lock if lock is not None else nullcontext()
            with ctx:
                rows = wr.get_contacts_compact(conn.handle)
            if isinstance(rows, list) and rows:
                return [_normalize_contact(r) for r in rows if isinstance(r, dict)], "live_wcdb"
        except Exception:
            pass
        db_path = acc_dir / "contact.db"
        if db_path.exists():
            try:
                conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=3.0)
                conn.row_factory = sqlite3.Row
                cur = conn.cursor()
                cols = {r[1] for r in cur.execute("PRAGMA table_info(contact)").fetchall()}
                if cols:
                    parts = []
                    for cand in ("username", "remark", "nick_name", "alias", "local_type"):
                        parts.append(f"{cand} AS {cand}" if cand in cols else f"'' AS {cand}")
                    rows = [
                        dict(r)
                        for r in cur.execute(f"SELECT {', '.join(parts)} FROM contact").fetchall()
                    ]
                    conn.close()
                    return [_normalize_contact(r) for r in rows], "local_contact_db"
                conn.close()
            except Exception:
                pass
    return [], "local_empty"


def list_groups(account: str, *, query: str = "", limit: int = 300) -> dict[str, Any]:
    acc = str(account or "").strip()
    rows, source = load_live_contacts(acc)
    q = str(query or "").strip().lower()
    groups: list[dict[str, Any]] = []
    for c in rows:
        if c.get("type") != "group":
            continue
        if q and q not in (c["displayName"] + " " + c["username"]).lower():
            continue
        groups.append(
            {
                "username": c["username"],
                "displayName": c["displayName"],
                "remark": c.get("remark") or "",
                "nickname": c.get("nickname") or "",
            }
        )
    groups.sort(key=lambda x: x["displayName"])
    lim = max(1, min(1000, int(limit or 300)))
    return {
        "status": "success",
        "account": acc,
        "source": source,
        "total": len(groups),
        "items": groups[:lim],
    }


def list_group_members(account: str, chatroom: str, *, limit: int = 500) -> dict[str, Any]:
    acc = str(account or "").strip()
    chat = str(chatroom or "").strip()
    if not chat:
        raise ValueError("缺少群聊 username")
    acc_dir = _account_dir(acc)
    if not acc_dir or not acc_dir.exists():
        return {
            "status": "success",
            "account": acc,
            "chatroom": chat,
            "source": "unavailable",
            "total": 0,
            "members": [],
            "message": "本地账号数据目录不存在",
        }
    try:
        from . import wcdb_realtime as wr

        conn = wr.WCDB_REALTIME.ensure_connected(acc_dir)
        lock = getattr(conn, "lock", None)
        ctx = lock if lock is not None else nullcontext()
        with ctx:
            members_raw = wr.get_group_members(conn.handle, chat) or []
            try:
                nick_map = wr.get_group_nicknames(conn.handle, chat) or {}
            except Exception:
                nick_map = {}
    except Exception as exc:
        return {
            "status": "success",
            "account": acc,
            "chatroom": chat,
            "source": "unavailable",
            "total": 0,
            "members": [],
            "message": f"读取群成员失败：{exc}",
        }
    members: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in members_raw if isinstance(members_raw, list) else []:
        if not isinstance(m, dict):
            continue
        uname = str(
            m.get("username") or m.get("wxid") or m.get("memberUsername") or m.get("user_name") or ""
        ).strip()
        if not uname or uname in seen:
            continue
        seen.add(uname)
        group_nick = str((nick_map or {}).get(uname) or m.get("groupNickname") or "").strip()
        base_nick = ""
        for key in ("nickname", "displayName", "remark", "originalName"):
            val = str(m.get(key) or "").strip()
            if val:
                base_nick = val
                break
        members.append(
            {
                "username": uname,
                "displayName": group_nick or base_nick or uname,
                "groupNickname": group_nick,
                "nickname": base_nick,
            }
        )
    lim = max(1, min(2000, int(limit or 500)))
    return {
        "status": "success",
        "account": acc,
        "chatroom": chat,
        "source": "live_wcdb",
        "total": len(members),
        "members": members[:lim],
    }


def get_group_info(account: str, chatroom: str) -> dict[str, Any]:
    """Read-only group metadata from decrypted contact.db (owner, announcement, member count)."""
    acc = str(account or "").strip()
    chat = str(chatroom or "").strip()
    if not chat:
        raise ValueError("缺少群聊 username")
    empty = {
        "status": "success",
        "account": acc,
        "chatroom": chat,
        "found": False,
        "displayName": chat,
        "ownerUsername": "",
        "ownerDisplayName": "",
        "announcement": "",
        "announcementEditor": "",
        "announcementPublishTime": 0,
        "memberCount": 0,
        "source": "unavailable",
    }
    acc_dir = _account_dir(acc)
    db_path = (acc_dir / "contact.db") if acc_dir else None
    if not db_path or not db_path.exists():
        return empty
    conn = None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=3.0)
        conn.row_factory = sqlite3.Row
        tables = {
            str(r[0])
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        contact_display = chat
        if "contact" in tables:
            row = conn.execute(
                "SELECT remark, nick_name, alias FROM contact WHERE username=?", (chat,)
            ).fetchone()
            if row:
                contact_display = (
                    str(row["remark"] or "").strip()
                    or str(row["nick_name"] or "").strip()
                    or str(row["alias"] or "").strip()
                    or chat
                )
        room_row = None
        if "chat_room" in tables:
            room_row = conn.execute(
                "SELECT id, owner FROM chat_room WHERE username=?", (chat,)
            ).fetchone()
        owner_username = str(room_row["owner"] or "").strip() if room_row else ""
        owner_display = owner_username
        if owner_username and "contact" in tables:
            orow = conn.execute(
                "SELECT remark, nick_name, alias FROM contact WHERE username=?",
                (owner_username,),
            ).fetchone()
            if orow:
                owner_display = (
                    str(orow["remark"] or "").strip()
                    or str(orow["nick_name"] or "").strip()
                    or str(orow["alias"] or "").strip()
                    or owner_username
                )
        detail_row = None
        if "chat_room_info_detail" in tables:
            detail_row = conn.execute(
                "SELECT announcement_, announcement_editor_, announcement_publish_time_ "
                "FROM chat_room_info_detail WHERE username_=?",
                (chat,),
            ).fetchone()
            if detail_row is None and room_row is not None:
                detail_row = conn.execute(
                    "SELECT announcement_, announcement_editor_, announcement_publish_time_ "
                    "FROM chat_room_info_detail WHERE room_id_=?",
                    (int(room_row["id"]),),
                ).fetchone()
        member_count = 0
        if "chatroom_member" in tables and room_row is not None:
            cnt = conn.execute(
                "SELECT COUNT(*) FROM chatroom_member WHERE room_id=?",
                (int(room_row["id"]),),
            ).fetchone()
            member_count = int(cnt[0] or 0) if cnt else 0
        found = bool(room_row or detail_row or contact_display != chat)
        return {
            "status": "success",
            "account": acc,
            "chatroom": chat,
            "found": found,
            "displayName": contact_display or chat,
            "ownerUsername": owner_username,
            "ownerDisplayName": owner_display,
            "announcement": str((detail_row["announcement_"] if detail_row else "") or ""),
            "announcementEditor": str(
                (detail_row["announcement_editor_"] if detail_row else "") or ""
            ),
            "announcementPublishTime": int(
                (detail_row["announcement_publish_time_"] if detail_row else 0) or 0
            ),
            "memberCount": member_count,
            "source": "contact_db",
        }
    except Exception as exc:
        return {**empty, "message": f"读取群资料失败：{exc}"}
    finally:
        try:
            if conn is not None:
                conn.close()
        except Exception:
            pass


def search_contacts(account: str, query: str, *, limit: int = 50) -> dict[str, Any]:
    acc = str(account or "").strip()
    q = str(query or "").strip().lower()
    rows, source = load_live_contacts(acc)
    lim = max(1, min(200, int(limit or 50)))
    if not q:
        return {
            "status": "success",
            "account": acc,
            "source": source,
            "query": "",
            "total": 0,
            "items": [],
        }
    matches: list[dict[str, Any]] = []
    for c in rows:
        uname = c.get("username") or ""
        hay = " ".join(
            [
                c.get("displayName") or "",
                c.get("remark") or "",
                c.get("nickname") or "",
                c.get("alias") or "",
                uname,
            ]
        ).lower()
        if q not in hay:
            continue
        if c.get("type") == "official":
            continue
        if c.get("type") == "friend" and is_non_customer_account(uname, c.get("displayName") or ""):
            continue
        matches.append(c)
    matches.sort(key=lambda x: (0 if q in (x.get("displayName") or "").lower() else 1, x.get("displayName") or ""))
    return {
        "status": "success",
        "account": acc,
        "source": source,
        "query": q,
        "total": len(matches),
        "items": matches[:lim],
    }
