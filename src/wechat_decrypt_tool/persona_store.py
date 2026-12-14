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

_PERSONA_LOCK = threading.RLock()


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
        CREATE TABLE IF NOT EXISTS persona_subjects (
            id TEXT PRIMARY KEY,
            account TEXT NOT NULL,
            username TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT '',
            avatar TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            stats_json TEXT NOT NULL DEFAULT '{}',
            card_json TEXT NOT NULL DEFAULT '{}',
            last_analyzed_at REAL NOT NULL DEFAULT 0,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            UNIQUE(account, username)
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_persona_subjects_account ON persona_subjects(account, updated_at DESC)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS persona_facts (
            id TEXT PRIMARY KEY,
            subject_id TEXT NOT NULL REFERENCES persona_subjects(id) ON DELETE CASCADE,
            aspect TEXT NOT NULL DEFAULT 'general',
            content TEXT NOT NULL,
            quote TEXT NOT NULL DEFAULT '',
            anchor_id TEXT NOT NULL DEFAULT '',
            username TEXT NOT NULL DEFAULT '',
            create_time INTEGER NOT NULL DEFAULT 0,
            confidence TEXT NOT NULL DEFAULT 'medium',
            created_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_persona_facts_subject ON persona_facts(subject_id, create_time DESC)"
    )
    return conn


def _row_to_subject(row: sqlite3.Row, fact_count: int = 0) -> dict[str, Any]:
    try:
        stats = json.loads(row["stats_json"] or "{}")
    except Exception:
        stats = {}
    try:
        card = json.loads(row["card_json"] or "{}")
    except Exception:
        card = {}
    return {
        "id": str(row["id"]),
        "account": str(row["account"]),
        "username": str(row["username"]),
        "displayName": str(row["display_name"] or row["username"]),
        "avatar": str(row["avatar"] or ""),
        "notes": str(row["notes"] or ""),
        "stats": stats if isinstance(stats, dict) else {},
        "card": card if isinstance(card, dict) else {},
        "factCount": int(fact_count),
        "lastAnalyzedAt": float(row["last_analyzed_at"] or 0),
        "createdAt": float(row["created_at"] or 0),
        "updatedAt": float(row["updated_at"] or 0),
    }


def compute_zero_token_stats(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """Zero-token local behavioral statistics from read-only message list."""
    total = len(messages)
    if total == 0:
        return {
            "totalMessages": 0,
            "selfMessages": 0,
            "otherMessages": 0,
            "selfRatio": 0.0,
            "firstTime": 0,
            "lastTime": 0,
            "firstTimeText": "",
            "lastTimeText": "",
            "peakHour": None,
            "activeDays": 0,
            "topMonths": [],
        }

    self_cnt = 0
    other_cnt = 0
    times: list[int] = []
    hour_counts: dict[int, int] = {}
    day_set: set[str] = set()
    month_counts: dict[str, int] = {}

    for m in messages:
        is_self = bool(m.get("is_self") or m.get("isSent"))
        if is_self:
            self_cnt += 1
        else:
            other_cnt += 1
        ts = int(m.get("time") or m.get("createTime") or 0)
        if ts > 0:
            times.append(ts)
            try:
                dt = datetime.fromtimestamp(ts)
                hour_counts[dt.hour] = hour_counts.get(dt.hour, 0) + 1
                day_set.add(dt.strftime("%Y-%m-%d"))
                ym = dt.strftime("%Y-%m")
                month_counts[ym] = month_counts.get(ym, 0) + 1
            except Exception:
                pass

    first_ts = min(times) if times else 0
    last_ts = max(times) if times else 0
    peak_hour = max(hour_counts.items(), key=lambda kv: kv[1])[0] if hour_counts else None
    top_months = [
        {"month": k, "count": v}
        for k, v in sorted(month_counts.items(), key=lambda kv: kv[1], reverse=True)[:5]
    ]

    return {
        "totalMessages": total,
        "selfMessages": self_cnt,
        "otherMessages": other_cnt,
        "selfRatio": round(self_cnt / total, 3) if total else 0.0,
        "firstTime": first_ts,
        "lastTime": last_ts,
        "firstTimeText": datetime.fromtimestamp(first_ts).strftime("%Y-%m-%d") if first_ts else "",
        "lastTimeText": datetime.fromtimestamp(last_ts).strftime("%Y-%m-%d") if last_ts else "",
        "peakHour": peak_hour,
        "activeDays": len(day_set),
        "topMonths": top_months,
    }


def list_subjects(account: str, *, root: Optional[Path] = None) -> list[dict[str, Any]]:
    acc = str(account or "").strip()
    if not acc:
        return []
    with _PERSONA_LOCK:
        conn = _connect(root)
        try:
            rows = conn.execute(
                "SELECT * FROM persona_subjects WHERE account = ? ORDER BY updated_at DESC",
                (acc,),
            ).fetchall()
            counts = {
                str(r["subject_id"]): int(r["cnt"] or 0)
                for r in conn.execute(
                    "SELECT subject_id, COUNT(*) AS cnt FROM persona_facts GROUP BY subject_id"
                ).fetchall()
            }
            return [_row_to_subject(r, counts.get(str(r["id"]), 0)) for r in rows]
        finally:
            conn.close()


def create_or_get_subject(
    account: str,
    username: str,
    *,
    display_name: str = "",
    avatar: str = "",
    notes: str = "",
    stats: Optional[dict[str, Any]] = None,
    root: Optional[Path] = None,
) -> dict[str, Any]:
    acc = str(account or "").strip()
    uname = str(username or "").strip()
    if not acc or not uname:
        raise ValueError("缺少账号或联系人标识。")
    now = time.time()
    with _PERSONA_LOCK:
        conn = _connect(root)
        try:
            existing = conn.execute(
                "SELECT * FROM persona_subjects WHERE account = ? AND username = ?",
                (acc, uname),
            ).fetchone()
            if existing is not None:
                sid = str(existing["id"])
                if stats is not None:
                    conn.execute(
                        "UPDATE persona_subjects SET stats_json = ?, display_name = COALESCE(NULLIF(?, ''), display_name), "
                        "avatar = COALESCE(NULLIF(?, ''), avatar), updated_at = ? WHERE id = ?",
                        (json.dumps(stats, ensure_ascii=False), display_name, avatar, now, sid),
                    )
                    conn.commit()
                    existing = conn.execute("SELECT * FROM persona_subjects WHERE id = ?", (sid,)).fetchone()
                cnt = conn.execute("SELECT COUNT(*) FROM persona_facts WHERE subject_id = ?", (sid,)).fetchone()[0]
                return _row_to_subject(existing, int(cnt or 0))

            sid = f"ps_{uuid.uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO persona_subjects
                    (id, account, username, display_name, avatar, notes, stats_json, card_json, last_analyzed_at, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, '{}', 0, ?, ?)
                """,
                (
                    sid,
                    acc,
                    uname,
                    str(display_name or uname),
                    str(avatar or ""),
                    str(notes or "")[:10000],
                    json.dumps(stats or {}, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM persona_subjects WHERE id = ?", (sid,)).fetchone()
            return _row_to_subject(row, 0)
        finally:
            conn.close()


def get_subject_detail(subject_id: str, *, root: Optional[Path] = None) -> Optional[dict[str, Any]]:
    sid = str(subject_id or "").strip()
    if not sid:
        return None
    with _PERSONA_LOCK:
        conn = _connect(root)
        try:
            row = conn.execute("SELECT * FROM persona_subjects WHERE id = ?", (sid,)).fetchone()
            if row is None:
                return None
            fact_rows = conn.execute(
                "SELECT * FROM persona_facts WHERE subject_id = ? ORDER BY create_time DESC, created_at DESC",
                (sid,),
            ).fetchall()
            facts = [
                {
                    "id": str(f["id"]),
                    "subjectId": str(f["subject_id"]),
                    "aspect": str(f["aspect"]),
                    "content": str(f["content"]),
                    "quote": str(f["quote"] or ""),
                    "anchorId": str(f["anchor_id"] or ""),
                    "username": str(f["username"] or ""),
                    "createTime": int(f["create_time"] or 0),
                    "confidence": str(f["confidence"] or "medium"),
                }
                for f in fact_rows
            ]
            data = _row_to_subject(row, len(facts))
            data["facts"] = facts
            return data
        finally:
            conn.close()


def update_subject(
    subject_id: str,
    *,
    notes: Optional[str] = None,
    card: Optional[dict[str, Any]] = None,
    stats: Optional[dict[str, Any]] = None,
    analyzed: bool = False,
    root: Optional[Path] = None,
) -> Optional[dict[str, Any]]:
    sid = str(subject_id or "").strip()
    if not sid:
        return None
    now = time.time()
    with _PERSONA_LOCK:
        conn = _connect(root)
        try:
            row = conn.execute("SELECT * FROM persona_subjects WHERE id = ?", (sid,)).fetchone()
            if row is None:
                return None
            sets = ["updated_at = ?"]
            params: list[Any] = [now]
            if notes is not None:
                sets.append("notes = ?")
                params.append(str(notes)[:10000])
            if card is not None:
                sets.append("card_json = ?")
                params.append(json.dumps(card, ensure_ascii=False))
            if stats is not None:
                sets.append("stats_json = ?")
                params.append(json.dumps(stats, ensure_ascii=False))
            if analyzed:
                sets.append("last_analyzed_at = ?")
                params.append(now)
            params.append(sid)
            conn.execute(f"UPDATE persona_subjects SET {', '.join(sets)} WHERE id = ?", params)
            conn.commit()
        finally:
            conn.close()
    return get_subject_detail(sid, root=root)


def replace_subject_facts(
    subject_id: str,
    facts: list[dict[str, Any]],
    *,
    root: Optional[Path] = None,
) -> None:
    sid = str(subject_id or "").strip()
    now = time.time()
    with _PERSONA_LOCK:
        conn = _connect(root)
        try:
            conn.execute("DELETE FROM persona_facts WHERE subject_id = ?", (sid,))
            for f in facts:
                content = str(f.get("content") or "").strip()
                if not content:
                    continue
                fid = f"pf_{uuid.uuid4().hex[:12]}"
                conn.execute(
                    """
                    INSERT INTO persona_facts
                        (id, subject_id, aspect, content, quote, anchor_id, username, create_time, confidence, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        fid,
                        sid,
                        str(f.get("aspect") or "general")[:40],
                        content[:500],
                        str(f.get("quote") or "")[:300],
                        str(f.get("anchorId") or f.get("anchor_id") or "")[:120],
                        str(f.get("username") or "")[:120],
                        int(f.get("createTime") or f.get("create_time") or 0),
                        str(f.get("confidence") or "medium")[:20],
                        now,
                    ),
                )
            conn.commit()
        finally:
            conn.close()


def delete_subject(subject_id: str, *, root: Optional[Path] = None) -> bool:
    sid = str(subject_id or "").strip()
    if not sid:
        return False
    with _PERSONA_LOCK:
        conn = _connect(root)
        try:
            cur = conn.execute("DELETE FROM persona_subjects WHERE id = ?", (sid,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def delete_fact(fact_id: str, *, root: Optional[Path] = None) -> bool:
    fid = str(fact_id or "").strip()
    if not fid:
        return False
    with _PERSONA_LOCK:
        conn = _connect(root)
        try:
            cur = conn.execute("DELETE FROM persona_facts WHERE id = ?", (fid,))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Robustly extract a JSON object from an LLM response (handles fenced ```json blocks)."""
    text = str(raw_text or "").strip()
    if not text:
        return {}
    fenced = re.search(r"```(?:json)?\s*(\{[\s\S]*\})\s*```", text)
    if fenced:
        text = fenced.group(1).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            obj = json.loads(text[start : end + 1])
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}
    return {}
