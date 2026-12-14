from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from .app_paths import get_output_dir

_KB_LOCK = threading.RLock()
PASSAGE_MAX_LINES = 12
PASSAGE_MAX_CHARS = 600
PASSAGE_OVERLAP_LINES = 3


def _db_path(root: Optional[Path] = None) -> Path:
    base = Path(root) if root is not None else (get_output_dir() / "ai")
    base.mkdir(parents=True, exist_ok=True)
    return base / "ai.sqlite3"


def _connect(root: Optional[Path] = None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(_db_path(root)), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS knowledge_bases (
            id TEXT PRIMARY KEY,
            account TEXT NOT NULL,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            conversations_json TEXT NOT NULL DEFAULT '[]',
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_kb_bases_account ON knowledge_bases(account, updated_at DESC)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS knowledge_chunks (
            rowid INTEGER PRIMARY KEY AUTOINCREMENT,
            id TEXT NOT NULL UNIQUE,
            base_id TEXT NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
            source_type TEXT NOT NULL DEFAULT 'chat_passage',
            username TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL DEFAULT '',
            content TEXT NOT NULL,
            anchor_id TEXT NOT NULL DEFAULT '',
            create_time INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_kb_chunks_base ON knowledge_chunks(base_id, create_time DESC)"
    )
    conn.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_chunks_fts USING fts5(
            title,
            content,
            base_id UNINDEXED,
            chunk_id UNINDEXED,
            tokenize='unicode61'
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS knowledge_answers (
            id TEXT PRIMARY KEY,
            base_id TEXT NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
            question TEXT NOT NULL,
            answer TEXT NOT NULL,
            citations_json TEXT NOT NULL DEFAULT '[]',
            created_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_kb_answers_base ON knowledge_answers(base_id, created_at DESC)"
    )
    return conn


def split_messages_into_passages(
    messages: list[dict[str, Any]],
    *,
    username: str,
    conversation_title: str = "",
    max_lines: int = PASSAGE_MAX_LINES,
    max_chars: int = PASSAGE_MAX_CHARS,
    overlap: int = PASSAGE_OVERLAP_LINES,
) -> list[dict[str, Any]]:
    """Split chat messages into overlapping readable passages (12 lines / 600 chars / 3-line overlap)."""
    lines: list[dict[str, Any]] = []
    for m in messages:
        text = str(m.get("text") or m.get("content") or "").strip()
        if not text:
            continue
        ts = int(m.get("time") or m.get("createTime") or 0)
        sender = str(m.get("sender") or ("我" if m.get("is_self") else "对方")).strip()
        time_str = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts > 0 else ""
        anchor = str(m.get("anchor") or m.get("id") or "").strip()
        formatted = f"[{time_str}] {sender}: {text}" if time_str else f"{sender}: {text}"
        lines.append({"line": formatted, "time": ts, "anchor": anchor})

    if not lines:
        return []

    passages: list[dict[str, Any]] = []
    idx = 0
    n = len(lines)
    title_prefix = conversation_title or username
    while idx < n:
        buf: list[dict[str, Any]] = []
        char_len = 0
        j = idx
        while j < n and len(buf) < max_lines:
            ln = lines[j]["line"]
            if buf and (char_len + len(ln) + 1) > max_chars:
                break
            buf.append(lines[j])
            char_len += len(ln) + 1
            j += 1
        if not buf:
            buf.append(lines[j])
            j += 1

        content = "\n".join(item["line"] for item in buf)
        first_ts = int(buf[0]["time"] or 0)
        date_tag = datetime.fromtimestamp(first_ts).strftime("%Y-%m-%d") if first_ts else ""
        passages.append(
            {
                "source_type": "chat_passage",
                "username": username,
                "title": f"{title_prefix} · {date_tag}" if date_tag else title_prefix,
                "content": content,
                "anchor_id": buf[0]["anchor"],
                "create_time": int(buf[-1]["time"] or first_ts),
            }
        )
        if j >= n:
            break
        step = max(1, len(buf) - max(0, int(overlap)))
        idx += step
    return passages


def _row_to_base(row: sqlite3.Row, chunk_count: int = 0) -> dict[str, Any]:
    try:
        convs = json.loads(row["conversations_json"] or "[]")
    except Exception:
        convs = []
    return {
        "id": str(row["id"]),
        "account": str(row["account"]),
        "name": str(row["name"]),
        "description": str(row["description"] or ""),
        "conversations": convs if isinstance(convs, list) else [],
        "chunkCount": int(chunk_count),
        "createdAt": float(row["created_at"] or 0),
        "updatedAt": float(row["updated_at"] or 0),
    }


def list_bases(account: str, *, root: Optional[Path] = None) -> list[dict[str, Any]]:
    acc = str(account or "").strip()
    if not acc:
        return []
    with _KB_LOCK:
        conn = _connect(root)
        try:
            rows = conn.execute(
                "SELECT * FROM knowledge_bases WHERE account = ? ORDER BY updated_at DESC",
                (acc,),
            ).fetchall()
            counts = {
                str(r["base_id"]): int(r["cnt"] or 0)
                for r in conn.execute(
                    "SELECT base_id, COUNT(*) AS cnt FROM knowledge_chunks GROUP BY base_id"
                ).fetchall()
            }
            return [_row_to_base(r, counts.get(str(r["id"]), 0)) for r in rows]
        finally:
            conn.close()


def create_base(
    account: str,
    name: str,
    *,
    description: str = "",
    conversations: Optional[list[str]] = None,
    root: Optional[Path] = None,
) -> dict[str, Any]:
    acc = str(account or "").strip()
    clean_name = str(name or "").strip()
    if not acc or not clean_name:
        raise ValueError("知识库名称不能为空。")
    now = time.time()
    bid = f"kb_{uuid.uuid4().hex[:12]}"
    conv_list = [str(u).strip() for u in (conversations or []) if str(u).strip()]
    with _KB_LOCK:
        conn = _connect(root)
        try:
            conn.execute(
                """
                INSERT INTO knowledge_bases (id, account, name, description, conversations_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (bid, acc, clean_name[:80], str(description or "")[:500], json.dumps(conv_list, ensure_ascii=False), now, now),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM knowledge_bases WHERE id = ?", (bid,)).fetchone()
            return _row_to_base(row, 0)
        finally:
            conn.close()


def get_base(base_id: str, *, root: Optional[Path] = None) -> Optional[dict[str, Any]]:
    bid = str(base_id or "").strip()
    if not bid:
        return None
    with _KB_LOCK:
        conn = _connect(root)
        try:
            row = conn.execute("SELECT * FROM knowledge_bases WHERE id = ?", (bid,)).fetchone()
            if row is None:
                return None
            cnt = conn.execute("SELECT COUNT(*) FROM knowledge_chunks WHERE base_id = ?", (bid,)).fetchone()[0]
            return _row_to_base(row, int(cnt or 0))
        finally:
            conn.close()


def update_base(
    base_id: str,
    *,
    name: Optional[str] = None,
    description: Optional[str] = None,
    conversations: Optional[list[str]] = None,
    root: Optional[Path] = None,
) -> Optional[dict[str, Any]]:
    bid = str(base_id or "").strip()
    if not bid:
        return None
    now = time.time()
    with _KB_LOCK:
        conn = _connect(root)
        try:
            row = conn.execute("SELECT * FROM knowledge_bases WHERE id = ?", (bid,)).fetchone()
            if row is None:
                return None
            sets = ["updated_at = ?"]
            params: list[Any] = [now]
            if name is not None and str(name).strip():
                sets.append("name = ?")
                params.append(str(name).strip()[:80])
            if description is not None:
                sets.append("description = ?")
                params.append(str(description)[:500])
            if conversations is not None:
                clean_convs = [str(u).strip() for u in conversations if str(u).strip()]
                sets.append("conversations_json = ?")
                params.append(json.dumps(clean_convs, ensure_ascii=False))
            params.append(bid)
            conn.execute(f"UPDATE knowledge_bases SET {', '.join(sets)} WHERE id = ?", params)
            conn.commit()
        finally:
            conn.close()
    return get_base(bid, root=root)


def delete_base(base_id: str, *, root: Optional[Path] = None) -> bool:
    bid = str(base_id or "").strip()
    if not bid:
        return False
    with _KB_LOCK:
        conn = _connect(root)
        try:
            conn.execute("DELETE FROM knowledge_chunks_fts WHERE base_id = ?", (bid,))
            cur = conn.execute("DELETE FROM knowledge_bases WHERE id = ?", (bid,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def replace_chat_passages(
    base_id: str,
    passages: list[dict[str, Any]],
    *,
    root: Optional[Path] = None,
) -> int:
    """Replace auto-synced chat_passage chunks for a knowledge base and rebuild their FTS rows."""
    bid = str(base_id or "").strip()
    now = time.time()
    with _KB_LOCK:
        conn = _connect(root)
        try:
            old_ids = [
                str(r["id"])
                for r in conn.execute(
                    "SELECT id FROM knowledge_chunks WHERE base_id = ? AND source_type = 'chat_passage'",
                    (bid,),
                ).fetchall()
            ]
            for cid in old_ids:
                conn.execute("DELETE FROM knowledge_chunks_fts WHERE chunk_id = ?", (cid,))
            conn.execute(
                "DELETE FROM knowledge_chunks WHERE base_id = ? AND source_type = 'chat_passage'",
                (bid,),
            )
            inserted = 0
            for p in passages:
                content = str(p.get("content") or "").strip()
                if not content:
                    continue
                cid = f"kc_{uuid.uuid4().hex[:12]}"
                title = str(p.get("title") or "")[:200]
                conn.execute(
                    """
                    INSERT INTO knowledge_chunks
                        (id, base_id, source_type, username, title, content, anchor_id, create_time, created_at)
                    VALUES (?, ?, 'chat_passage', ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cid,
                        bid,
                        str(p.get("username") or "")[:120],
                        title,
                        content,
                        str(p.get("anchor_id") or "")[:120],
                        int(p.get("create_time") or 0),
                        now,
                    ),
                )
                conn.execute(
                    "INSERT INTO knowledge_chunks_fts (title, content, base_id, chunk_id) VALUES (?, ?, ?, ?)",
                    (title, content, bid, cid),
                )
                inserted += 1
            conn.execute("UPDATE knowledge_bases SET updated_at = ? WHERE id = ?", (now, bid))
            conn.commit()
            return inserted
        finally:
            conn.close()


def add_note_chunk(
    base_id: str,
    title: str,
    content: str,
    *,
    source_type: str = "note",
    username: str = "",
    anchor_id: str = "",
    root: Optional[Path] = None,
) -> dict[str, Any]:
    bid = str(base_id or "").strip()
    clean_content = str(content or "").strip()
    if not bid or not clean_content:
        raise ValueError("内容不能为空。")
    clean_title = str(title or "手动笔记").strip()[:200]
    now = time.time()
    cid = f"kc_{uuid.uuid4().hex[:12]}"
    with _KB_LOCK:
        conn = _connect(root)
        try:
            conn.execute(
                """
                INSERT INTO knowledge_chunks
                    (id, base_id, source_type, username, title, content, anchor_id, create_time, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (cid, bid, source_type, username, clean_title, clean_content, anchor_id, int(now), now),
            )
            conn.execute(
                "INSERT INTO knowledge_chunks_fts (title, content, base_id, chunk_id) VALUES (?, ?, ?, ?)",
                (clean_title, clean_content, bid, cid),
            )
            conn.execute("UPDATE knowledge_bases SET updated_at = ? WHERE id = ?", (now, bid))
            conn.commit()
        finally:
            conn.close()
    return {
        "id": cid,
        "baseId": bid,
        "sourceType": source_type,
        "username": username,
        "title": clean_title,
        "content": clean_content,
        "anchorId": anchor_id,
        "createTime": int(now),
    }


def list_chunks(base_id: str, *, limit: int = 80, offset: int = 0, root: Optional[Path] = None) -> dict[str, Any]:
    bid = str(base_id or "").strip()
    with _KB_LOCK:
        conn = _connect(root)
        try:
            total = int(
                conn.execute("SELECT COUNT(*) FROM knowledge_chunks WHERE base_id = ?", (bid,)).fetchone()[0] or 0
            )
            rows = conn.execute(
                "SELECT * FROM knowledge_chunks WHERE base_id = ? ORDER BY create_time DESC, rowid DESC LIMIT ? OFFSET ?",
                (bid, int(limit), int(offset)),
            ).fetchall()
            items = [
                {
                    "id": str(r["id"]),
                    "baseId": str(r["base_id"]),
                    "sourceType": str(r["source_type"]),
                    "username": str(r["username"] or ""),
                    "title": str(r["title"] or ""),
                    "content": str(r["content"] or ""),
                    "anchorId": str(r["anchor_id"] or ""),
                    "createTime": int(r["create_time"] or 0),
                }
                for r in rows
            ]
            return {"total": total, "items": items, "hasMore": (int(offset) + len(items)) < total}
        finally:
            conn.close()


def delete_chunk(chunk_id: str, *, root: Optional[Path] = None) -> bool:
    cid = str(chunk_id or "").strip()
    if not cid:
        return False
    with _KB_LOCK:
        conn = _connect(root)
        try:
            conn.execute("DELETE FROM knowledge_chunks_fts WHERE chunk_id = ?", (cid,))
            cur = conn.execute("DELETE FROM knowledge_chunks WHERE id = ?", (cid,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def search_chunks(
    base_id: str,
    q: str,
    *,
    limit: int = 12,
    root: Optional[Path] = None,
) -> list[dict[str, Any]]:
    """Hybrid FTS5 + substring fallback search inside a local knowledge base."""
    bid = str(base_id or "").strip()
    tokens = [t.strip() for t in re.split(r"[\s,，。？?!！]+", str(q or "")) if t.strip()]
    if not bid or not tokens:
        return []
    fts_expr = " OR ".join('"' + tok.replace('"', '""') + '"' for tok in tokens[:8])
    with _KB_LOCK:
        conn = _connect(root)
        try:
            hits: list[dict[str, Any]] = []
            seen: set[str] = set()
            try:
                rows = conn.execute(
                    """
                    SELECT c.*, bm25(knowledge_chunks_fts) AS rank_score
                    FROM knowledge_chunks_fts f
                    JOIN knowledge_chunks c ON c.id = f.chunk_id
                    WHERE f.base_id = ? AND knowledge_chunks_fts MATCH ?
                    ORDER BY rank_score ASC, c.create_time DESC
                    LIMIT ?
                    """,
                    (bid, fts_expr, int(limit)),
                ).fetchall()
                for r in rows:
                    cid = str(r["id"])
                    if cid in seen:
                        continue
                    seen.add(cid)
                    hits.append(
                        {
                            "id": cid,
                            "baseId": str(r["base_id"]),
                            "sourceType": str(r["source_type"]),
                            "username": str(r["username"] or ""),
                            "title": str(r["title"] or ""),
                            "content": str(r["content"] or ""),
                            "anchorId": str(r["anchor_id"] or ""),
                            "createTime": int(r["create_time"] or 0),
                            "matchMode": "fts5",
                        }
                    )
            except Exception:
                pass

            # Substring fallback for CJK partial substrings that unicode61 tokenizer splits differently
            if len(hits) < int(limit):
                where_sub = " OR ".join("(instr(lower(content), lower(?)) > 0 OR instr(lower(title), lower(?)) > 0)" for _ in tokens[:6])
                sub_params: list[Any] = [bid]
                for tok in tokens[:6]:
                    sub_params.extend([tok, tok])
                sub_rows = conn.execute(
                    f"""
                    SELECT * FROM knowledge_chunks
                    WHERE base_id = ? AND ({where_sub})
                    ORDER BY create_time DESC
                    LIMIT ?
                    """,
                    sub_params + [int(limit)],
                ).fetchall()
                for r in sub_rows:
                    cid = str(r["id"])
                    if cid in seen:
                        continue
                    seen.add(cid)
                    hits.append(
                        {
                            "id": cid,
                            "baseId": str(r["base_id"]),
                            "sourceType": str(r["source_type"]),
                            "username": str(r["username"] or ""),
                            "title": str(r["title"] or ""),
                            "content": str(r["content"] or ""),
                            "anchorId": str(r["anchor_id"] or ""),
                            "createTime": int(r["create_time"] or 0),
                            "matchMode": "substring",
                        }
                    )
                    if len(hits) >= int(limit):
                        break
            return hits
        finally:
            conn.close()


def save_answer(
    base_id: str,
    question: str,
    answer: str,
    citations: list[dict[str, Any]],
    *,
    root: Optional[Path] = None,
) -> dict[str, Any]:
    bid = str(base_id or "").strip()
    now = time.time()
    aid = f"ka_{uuid.uuid4().hex[:12]}"
    with _KB_LOCK:
        conn = _connect(root)
        try:
            conn.execute(
                """
                INSERT INTO knowledge_answers (id, base_id, question, answer, citations_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (aid, bid, str(question), str(answer), json.dumps(citations, ensure_ascii=False), now),
            )
            conn.commit()
        finally:
            conn.close()
    return {
        "id": aid,
        "baseId": bid,
        "question": str(question),
        "answer": str(answer),
        "citations": citations,
        "createdAt": now,
    }


def list_answers(base_id: str, *, limit: int = 30, root: Optional[Path] = None) -> list[dict[str, Any]]:
    bid = str(base_id or "").strip()
    with _KB_LOCK:
        conn = _connect(root)
        try:
            rows = conn.execute(
                "SELECT * FROM knowledge_answers WHERE base_id = ? ORDER BY created_at DESC LIMIT ?",
                (bid, int(limit)),
            ).fetchall()
            out = []
            for r in rows:
                try:
                    cits = json.loads(r["citations_json"] or "[]")
                except Exception:
                    cits = []
                out.append(
                    {
                        "id": str(r["id"]),
                        "baseId": str(r["base_id"]),
                        "question": str(r["question"]),
                        "answer": str(r["answer"]),
                        "citations": cits if isinstance(cits, list) else [],
                        "createdAt": float(r["created_at"] or 0),
                    }
                )
            return out
        finally:
            conn.close()


def delete_answer(answer_id: str, *, root: Optional[Path] = None) -> bool:
    aid = str(answer_id or "").strip()
    if not aid:
        return False
    with _KB_LOCK:
        conn = _connect(root)
        try:
            cur = conn.execute("DELETE FROM knowledge_answers WHERE id = ?", (aid,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()
