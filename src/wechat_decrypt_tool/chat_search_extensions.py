from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Optional

from .chat_search_index import get_chat_search_index_db_path


def make_search_snippet(text: str, tokens: list[str], *, max_len: int = 90) -> str:
    raw = str(text or "").strip()
    if not raw or not tokens or max_len <= 0:
        return raw[:max_len]
    lower = raw.lower()
    best_idx = -1
    for tok in tokens:
        t = str(tok or "").strip().lower()
        if not t:
            continue
        pos = lower.find(t)
        if pos >= 0 and (best_idx < 0 or pos < best_idx):
            best_idx = pos
    if best_idx < 0:
        return raw[:max_len]
    left = max(0, best_idx - max_len // 2)
    right = min(len(raw), left + max_len)
    if right - left < max_len and left > 0:
        left = max(0, right - max_len)
    out = raw[left:right].strip()
    if left > 0:
        out = "…" + out
    if right < len(raw):
        out = out + "…"
    return out


def _voice_transcripts_db_path(account_dir: Path) -> Path:
    return Path(account_dir) / "_cache" / "voice_transcripts.sqlite3"


def _query_matching_voice_transcripts(
    account_dir: Path,
    tokens: list[str],
    *,
    max_rows: int = 500,
) -> dict[int, str]:
    """Return {server_id: latest_transcript_text} for voice transcripts matching all tokens."""
    clean_tokens = [str(t or "").strip() for t in tokens if str(t or "").strip()]
    if not clean_tokens:
        return {}
    db_path = _voice_transcripts_db_path(account_dir)
    if not db_path.is_file():
        return {}
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='transcript' LIMIT 1"
        ).fetchone()
        if not tbl:
            return {}
        where_parts = ["TRIM(text) != ''"]
        params: list[Any] = []
        for tok in clean_tokens:
            where_parts.append("instr(lower(text), lower(?)) > 0")
            params.append(tok)
        where_sql = " AND ".join(where_parts)
        rows = conn.execute(
            f"""
            SELECT server_id, text, updated_at
            FROM transcript
            WHERE {where_sql}
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            params + [int(max_rows)],
        ).fetchall()
        matched: dict[int, str] = {}
        for row in rows:
            sid = int(row["server_id"] or 0)
            txt = str(row["text"] or "").strip()
            if sid > 0 and txt and sid not in matched:
                matched[sid] = txt
        return matched
    except Exception:
        return {}
    finally:
        conn.close()


def _lookup_voice_rows_in_decrypted_dbs(
    account_dir: Path,
    server_ids: list[int],
    *,
    username_filter: Optional[str] = None,
    session_type: Optional[str] = None,
    start_time: Optional[int] = None,
    end_time: Optional[int] = None,
) -> list[dict[str, Any]]:
    """Fallback lookup of voice messages by server_id across decrypted message_*.db files."""
    if not server_ids:
        return []
    db_files = sorted(
        p for p in Path(account_dir).glob("message_*.db")
        if p.is_file() and not p.name.endswith("-wal") and not p.name.endswith("-shm")
    )
    if not db_files:
        return []
    target_set = set(int(x) for x in server_ids if int(x) > 0)
    found: dict[int, dict[str, Any]] = {}
    placeholders = ",".join(["?"] * len(target_set))
    sid_list = sorted(target_set)

    for db_path in db_files:
        if len(found) >= len(target_set):
            break
        conn = sqlite3.connect(str(db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            # Resolve table_name -> username via Name2Id MD5 mapping if available,
            # or fall back to session_table mapping via MD5(user_name).
            import hashlib

            md5_to_user: dict[str, str] = {}
            try:
                for nr in conn.execute("SELECT user_name FROM Name2Id").fetchall():
                    uname = str(nr["user_name"] or "").strip()
                    if uname:
                        md5_to_user[hashlib.md5(uname.encode("utf-8")).hexdigest().lower()] = uname
            except Exception:
                pass

            tables = [
                str(r["name"])
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'Msg_%'"
                ).fetchall()
            ]
            for tbl in tables:
                if len(found) >= len(target_set):
                    break
                md5_part = tbl[4:].lower() if tbl.startswith("Msg_") else ""
                conv_user = md5_to_user.get(md5_part, "")
                if username_filter and conv_user and conv_user != username_filter:
                    continue
                if session_type == "group" and conv_user and not conv_user.endswith("@chatroom"):
                    continue
                if session_type == "single" and conv_user and conv_user.endswith("@chatroom"):
                    continue
                quoted = '"' + tbl.replace('"', '""') + '"'
                try:
                    rows = conn.execute(
                        f"SELECT m.local_id, m.server_id, m.local_type, m.sort_seq, m.create_time, "
                        f"COALESCE(n.user_name, '') AS sender_username "
                        f"FROM {quoted} m LEFT JOIN Name2Id n ON m.real_sender_id = n.rowid "
                        f"WHERE m.server_id IN ({placeholders})",
                        sid_list,
                    ).fetchall()
                except Exception:
                    try:
                        rows = conn.execute(
                            f"SELECT local_id, server_id, local_type, sort_seq, create_time, '' AS sender_username "
                            f"FROM {quoted} WHERE server_id IN ({placeholders})",
                            sid_list,
                        ).fetchall()
                    except Exception:
                        continue
                for rr in rows:
                    sid = int(rr["server_id"] or 0)
                    if sid <= 0 or sid in found:
                        continue
                    ct = int(rr["create_time"] or 0)
                    if start_time is not None and ct < int(start_time):
                        continue
                    if end_time is not None and ct > int(end_time):
                        continue
                    if not conv_user:
                        continue
                    found[sid] = {
                        "username": conv_user,
                        "db_stem": db_path.stem,
                        "table_name": tbl,
                        "local_id": int(rr["local_id"] or 0),
                        "server_id": sid,
                        "local_type": int(rr["local_type"] or 34),
                        "sort_seq": int(rr["sort_seq"] or ct),
                        "create_time": ct,
                        "sender_username": str(rr["sender_username"] or "").strip(),
                    }
        finally:
            conn.close()
    return list(found.values())


def search_voice_transcript_hits(
    account_dir: Path,
    tokens: list[str],
    *,
    username: Optional[str] = None,
    sender: Optional[str] = None,
    session_type: Optional[str] = None,
    start_time: Optional[int] = None,
    end_time: Optional[int] = None,
    include_hidden: bool = False,
    include_official: bool = False,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Search locally transcribed voice texts and return standardized chat search hits."""
    matched_transcripts = _query_matching_voice_transcripts(account_dir, tokens, max_rows=500)
    if not matched_transcripts:
        return []

    server_ids = sorted(matched_transcripts.keys())
    found_rows: dict[int, dict[str, Any]] = {}

    index_db_path = get_chat_search_index_db_path(account_dir)
    if index_db_path.is_file():
        conn = sqlite3.connect(str(index_db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        try:
            has_meta = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='message_meta' LIMIT 1"
            ).fetchone()
            if has_meta:
                chunk_size = 400
                for idx in range(0, len(server_ids), chunk_size):
                    chunk = server_ids[idx : idx + chunk_size]
                    ph = ",".join(["?"] * len(chunk))
                    where_parts = [f"server_id IN ({ph})"]
                    params: list[Any] = list(chunk)
                    if username:
                        where_parts.append("username = ?")
                        params.append(username)
                    elif session_type == "group":
                        where_parts.append("username LIKE '%@chatroom'")
                    elif session_type == "single":
                        where_parts.append("username NOT LIKE '%@chatroom'")
                    if sender:
                        where_parts.append("sender_username = ?")
                        params.append(sender)
                    if start_time is not None:
                        where_parts.append("create_time >= ?")
                        params.append(int(start_time))
                    if end_time is not None:
                        where_parts.append("create_time <= ?")
                        params.append(int(end_time))
                    if not include_hidden:
                        where_parts.append("is_hidden = 0")
                    if not include_official:
                        where_parts.append("is_official = 0")
                    rows = conn.execute(
                        f"SELECT username, db_stem, table_name, local_id, server_id, local_type, "
                        f"sort_seq, create_time, sender_username "
                        f"FROM message_meta WHERE {' AND '.join(where_parts)}",
                        params,
                    ).fetchall()
                    for r in rows:
                        sid = int(r["server_id"] or 0)
                        if sid > 0 and sid not in found_rows:
                            found_rows[sid] = dict(r)
        except Exception:
            pass
        finally:
            conn.close()

    # Fallback: look up any matched server_ids not indexed in message_meta
    missing_sids = [sid for sid in server_ids if sid not in found_rows]
    if missing_sids:
        for row in _lookup_voice_rows_in_decrypted_dbs(
            account_dir,
            missing_sids,
            username_filter=username,
            session_type=session_type,
            start_time=start_time,
            end_time=end_time,
        ):
            sid = int(row["server_id"])
            if sender and str(row.get("sender_username") or "") != sender:
                continue
            found_rows[sid] = row

    hits: list[dict[str, Any]] = []
    for sid, row in found_rows.items():
        text = matched_transcripts.get(sid, "")
        if not text:
            continue
        db_stem = str(row.get("db_stem") or "").strip()
        table_name = str(row.get("table_name") or "").strip()
        local_id = int(row.get("local_id") or 0)
        conv_user = str(row.get("username") or "").strip()
        if not db_stem or not table_name or local_id <= 0 or not conv_user:
            continue
        ct = int(row.get("create_time") or 0)
        sort_seq = int(row.get("sort_seq") or ct)
        sender_u = str(row.get("sender_username") or "").strip()
        hits.append(
            {
                "id": f"{db_stem}:{table_name}:{local_id}",
                "username": conv_user,
                "localId": local_id,
                "serverId": sid,
                "serverIdStr": str(sid),
                "type": int(row.get("local_type") or 34),
                "renderType": "voice",
                "createTime": ct,
                "sortSeq": sort_seq,
                "senderUsername": sender_u,
                "senderDisplayName": "",
                "senderAvatar": "",
                "isSent": False,
                "content": f"[语音转文字] {text}",
                "snippet": make_search_snippet(f"[语音转文字] {text}", tokens),
                "voiceTranscript": text,
                "conversationName": "",
                "conversationAvatar": "",
            }
        )

    hits.sort(
        key=lambda h: (int(h.get("createTime") or 0), int(h.get("sortSeq") or 0), int(h.get("localId") or 0)),
        reverse=True,
    )
    return hits[: max(1, int(limit))]


def query_chat_search_conversations(
    account_dir: Path,
    *,
    q: str,
    tokens: list[str],
    fts_query: str,
    sender: Optional[str] = None,
    session_type: Optional[str] = None,
    start_time: Optional[int] = None,
    end_time: Optional[int] = None,
    want_types: Optional[set[str]] = None,
    include_hidden: bool = False,
    include_official: bool = False,
    limit: int = 30,
    offset: int = 0,
) -> dict[str, Any]:
    """Aggregate matched conversations with matchCount and latest hit from local FTS + voice transcripts."""
    index_db_path = get_chat_search_index_db_path(account_dir)
    if not index_db_path.is_file():
        return {
            "matchTotal": 0,
            "hasMore": False,
            "conversations": [],
        }

    # Aggregate per-conversation: {username: {matchCount, latestTime, hit}}
    agg: dict[str, dict[str, Any]] = {}

    conn = sqlite3.connect(str(index_db_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    try:
        where_parts = ["message_fts MATCH ?"]
        params: list[Any] = [fts_query]

        if session_type == "group":
            where_parts.append("username LIKE ?")
            params.append("%@chatroom")
        elif session_type == "single":
            where_parts.append("username NOT LIKE ?")
            params.append("%@chatroom")
        if sender:
            where_parts.append("sender_username = ?")
            params.append(str(sender))
        if want_types is not None:
            types_sorted = sorted(want_types)
            ph = ",".join(["?"] * len(types_sorted))
            where_parts.append(f"render_type IN ({ph})")
            params.extend(types_sorted)
        if start_time is not None:
            where_parts.append("CAST(create_time AS INTEGER) >= ?")
            params.append(int(start_time))
        if end_time is not None:
            where_parts.append("CAST(create_time AS INTEGER) <= ?")
            params.append(int(end_time))
        if not include_hidden:
            where_parts.append("CAST(is_hidden AS INTEGER) = 0")
        if not include_official:
            where_parts.append("CAST(is_official AS INTEGER) = 0")

        where_sql = " AND ".join(where_parts)
        rows = conn.execute(
            f"""
            SELECT
                username,
                COUNT(*) AS match_count,
                MAX(CAST(create_time AS INTEGER)) AS latest_time
            FROM message_fts
            WHERE {where_sql}
            GROUP BY username
            ORDER BY latest_time DESC, match_count DESC
            """,
            params,
        ).fetchall()

        for r in rows:
            uname = str(r["username"] or "").strip()
            if not uname:
                continue
            agg[uname] = {
                "username": uname,
                "matchCount": int(r["match_count"] or 0),
                "latestTime": int(r["latest_time"] or 0),
                "hit": None,
                "_needLatestFtsHit": True,
            }

        # Merge voice transcript hits if render_types allows voice
        if want_types is None or "voice" in want_types:
            voice_hits = search_voice_transcript_hits(
                account_dir,
                tokens,
                sender=sender,
                session_type=session_type,
                start_time=start_time,
                end_time=end_time,
                include_hidden=include_hidden,
                include_official=include_official,
                limit=500,
            )
            for vh in voice_hits:
                uname = str(vh.get("username") or "").strip()
                if not uname:
                    continue
                ct = int(vh.get("createTime") or 0)
                if uname not in agg:
                    agg[uname] = {
                        "username": uname,
                        "matchCount": 1,
                        "latestTime": ct,
                        "hit": vh,
                        "_needLatestFtsHit": False,
                    }
                else:
                    entry = agg[uname]
                    entry["matchCount"] = int(entry["matchCount"]) + 1
                    if ct >= int(entry["latestTime"]):
                        entry["latestTime"] = ct
                        entry["hit"] = vh
                        entry["_needLatestFtsHit"] = False

        # Sort & paginate conversations
        ordered = sorted(
            agg.values(),
            key=lambda item: (int(item["latestTime"]), int(item["matchCount"])),
            reverse=True,
        )
        match_total = sum(int(item["matchCount"]) for item in ordered)
        page_slice = ordered[int(offset) : int(offset) + int(limit)]
        has_more = (int(offset) + len(page_slice)) < len(ordered)

        # Fetch latest FTS hit only for the paginated slice
        for item in page_slice:
            if item.get("_needLatestFtsHit"):
                latest_row = conn.execute(
                    f"""
                    SELECT
                        username, db_stem, table_name, local_id, payload_json,
                        render_type, create_time, sort_seq, server_id, local_type, sender_username, text
                    FROM message_fts
                    WHERE {where_sql} AND username = ?
                    ORDER BY CAST(create_time AS INTEGER) DESC, CAST(sort_seq AS INTEGER) DESC, CAST(local_id AS INTEGER) DESC
                    LIMIT 1
                    """,
                    params + [item["username"]],
                ).fetchone()
                if latest_row is not None:
                    payload = {}
                    raw_payload = str(latest_row["payload_json"] or "").strip()
                    if raw_payload:
                        try:
                            payload = json.loads(raw_payload)
                        except Exception:
                            payload = {}
                    content = str(payload.get("content") or latest_row["text"] or "").strip()
                    db_stem = str(latest_row["db_stem"] or "").strip()
                    table_name = str(latest_row["table_name"] or "").strip()
                    local_id = int(latest_row["local_id"] or 0)
                    item["hit"] = {
                        "id": str(payload.get("id") or f"{db_stem}:{table_name}:{local_id}"),
                        "username": item["username"],
                        "localId": local_id,
                        "serverId": int(latest_row["server_id"] or 0),
                        "renderType": str(latest_row["render_type"] or "text"),
                        "createTime": int(latest_row["create_time"] or 0),
                        "sortSeq": int(latest_row["sort_seq"] or 0),
                        "senderUsername": str(latest_row["sender_username"] or "").strip(),
                        "content": content,
                        "snippet": make_search_snippet(content, tokens),
                    }
            item.pop("_needLatestFtsHit", None)

        return {
            "matchTotal": match_total,
            "totalConversations": len(ordered),
            "hasMore": has_more,
            "conversations": page_slice,
        }
    finally:
        conn.close()
