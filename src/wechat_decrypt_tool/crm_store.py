from __future__ import annotations

import json
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .app_paths import get_output_dir

CUSTOMER_POOLS: list[dict[str, str]] = [
    {"id": "nurture", "label": "培育池", "desc": "新加/有意向客户，持续培育信任与需求"},
    {"id": "activate", "label": "激活池", "desc": "沉默老客户，用历史细节与时间节点唤醒"},
    {"id": "repurchase", "label": "复购池", "desc": "已成交客户，促使用起来与续费转介绍"},
    {"id": "care", "label": "关怀池", "desc": "高净值/高价值客户，低频高质深度关怀"},
    {"id": "long_term", "label": "长期跟进池", "desc": "有需求但不着急，按时间线长线推进"},
    {"id": "dnd", "label": "勿扰池", "desc": "大 KA 客户，只线下/关键节点维护，不进入高频激活"},
    {"id": "acquaintance", "label": "熟人池", "desc": "亲友/家人/同事，彻底隔离，不进入营销雷达"},
]
VALID_POOL_IDS = {p["id"] for p in CUSTOMER_POOLS}

JOURNEY_STAGES: list[dict[str, str]] = [
    {"id": "new_icebreak", "label": "新加破冰", "order": "1"},
    {"id": "diagnose", "label": "需求诊断", "order": "2"},
    {"id": "quoted", "label": "方案报价", "order": "3"},
    {"id": "closing", "label": "临门成交", "order": "4"},
    {"id": "won", "label": "已成交复购", "order": "5"},
    {"id": "dormant", "label": "沉默待激活", "order": "6"},
]
VALID_STAGE_IDS = {s["id"] for s in JOURNEY_STAGES}

DEFAULT_HANDOFF_TRIGGERS: list[dict[str, Any]] = [
    {
        "id": "meetup",
        "label": "要求见面 / 到店 / 上门",
        "keywords": ["见面", "到店", "上门", "来公司", "约见", "过去看看", "地址发我", "碰个面"],
    },
    {
        "id": "payment",
        "label": "准备付款 / 问定金与账号",
        "keywords": ["定金", "打款", "收款码", "怎么付", "对公账户", "转账", "开发票", "下单链接"],
    },
    {
        "id": "contract",
        "label": "涉及合同条款或售后承诺",
        "keywords": ["合同", "协议", "盖章", "违约", "退款", "保修", "质保", "包赔", "承诺书"],
    },
    {
        "id": "complaint",
        "label": "客户情绪激动或投诉",
        "keywords": ["投诉", "骗子", "垃圾", "退钱", "报警", "12315", "挂你们", "太差了", "差评"],
    },
    {
        "id": "discount_floor",
        "label": "极限砍价 / 试探底价",
        "keywords": ["最低多少", "底价", "便宜点", "打几折", "再少点", "隔壁才", "别人家只要"],
    },
]


def _db_path(root: Path | None = None) -> Path:
    base = Path(root) if root is not None else get_output_dir()
    path = base / "ai" / "ai.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _connect(root: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(_db_path(root)), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    _ensure_schema(conn)
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS crm_contacts (
            account TEXT NOT NULL,
            username TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT '',
            avatar TEXT NOT NULL DEFAULT '',
            pool TEXT NOT NULL DEFAULT 'nurture',
            journey_stage TEXT NOT NULL DEFAULT 'new_icebreak',
            tags_json TEXT NOT NULL DEFAULT '[]',
            milestone_text TEXT NOT NULL DEFAULT '',
            milestone_date TEXT NOT NULL DEFAULT '',
            next_touch_at INTEGER NOT NULL DEFAULT 0,
            last_touch_at INTEGER NOT NULL DEFAULT 0,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY (account, username)
        );
        CREATE INDEX IF NOT EXISTS idx_crm_contacts_pool
            ON crm_contacts(account, pool, updated_at DESC);

        CREATE TABLE IF NOT EXISTS crm_guardrails (
            account TEXT PRIMARY KEY,
            price_floor_rule TEXT NOT NULL DEFAULT '',
            forbidden_promises TEXT NOT NULL DEFAULT '',
            handoff_triggers_json TEXT NOT NULL DEFAULT '[]',
            updated_at INTEGER NOT NULL
        );
        """
    )


def _compute_milestone_days(date_str: str, now_ts: int | None = None) -> int | None:
    s = str(date_str or "").strip()
    if not s:
        return None
    try:
        dt = datetime.strptime(s[:10], "%Y-%m-%d")
        now_dt = datetime.fromtimestamp(int(now_ts or time.time())).replace(hour=0, minute=0, second=0, microsecond=0)
        return (dt - now_dt).days
    except Exception:
        return None


def _row_to_contact(row: sqlite3.Row, now_ts: int | None = None) -> dict[str, Any]:
    try:
        tags = json.loads(row["tags_json"] or "[]")
        if not isinstance(tags, list):
            tags = []
    except Exception:
        tags = []
    m_date = str(row["milestone_date"] or "")
    return {
        "account": row["account"],
        "username": row["username"],
        "displayName": row["display_name"] or row["username"],
        "avatar": row["avatar"] or "",
        "pool": row["pool"] if row["pool"] in VALID_POOL_IDS else "nurture",
        "journeyStage": row["journey_stage"] if row["journey_stage"] in VALID_STAGE_IDS else "new_icebreak",
        "tags": [str(t).strip() for t in tags if str(t).strip()],
        "milestoneText": row["milestone_text"] or "",
        "milestoneDate": m_date,
        "milestoneDaysLeft": _compute_milestone_days(m_date, now_ts=now_ts),
        "nextTouchAt": int(row["next_touch_at"] or 0),
        "lastTouchAt": int(row["last_touch_at"] or 0),
        "updatedAt": int(row["updated_at"] or 0),
    }


def list_crm_contacts(account: str, *, pool: str = "", stage: str = "", root: Path | None = None) -> list[dict[str, Any]]:
    now_ts = int(time.time())
    with _connect(root) as conn:
        clauses = ["account=?"]
        params: list[Any] = [account]
        if pool and pool in VALID_POOL_IDS:
            clauses.append("pool=?")
            params.append(pool)
        if stage and stage in VALID_STAGE_IDS:
            clauses.append("journey_stage=?")
            params.append(stage)
        rows = conn.execute(
            f"SELECT * FROM crm_contacts WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC",
            tuple(params),
        ).fetchall()
    return [_row_to_contact(r, now_ts=now_ts) for r in rows]


def get_crm_contacts_map(account: str, root: Path | None = None) -> dict[str, dict[str, Any]]:
    return {c["username"]: c for c in list_crm_contacts(account, root=root)}


def get_crm_contact(account: str, username: str, root: Path | None = None) -> dict[str, Any] | None:
    with _connect(root) as conn:
        row = conn.execute(
            "SELECT * FROM crm_contacts WHERE account=? AND username=?",
            (account, username),
        ).fetchone()
    return _row_to_contact(row) if row else None


def upsert_crm_contact(
    account: str,
    username: str,
    *,
    display_name: str | None = None,
    avatar: str | None = None,
    pool: str | None = None,
    journey_stage: str | None = None,
    tags: list[str] | None = None,
    milestone_text: str | None = None,
    milestone_date: str | None = None,
    next_touch_at: int | None = None,
    last_touch_at: int | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    now = int(time.time())
    with _connect(root) as conn:
        cur = conn.execute(
            "SELECT * FROM crm_contacts WHERE account=? AND username=?",
            (account, username),
        ).fetchone()
        cur_dict = _row_to_contact(cur) if cur else {}
        next_pool = pool if (pool and pool in VALID_POOL_IDS) else cur_dict.get("pool", "nurture")
        next_stage = (
            journey_stage
            if (journey_stage and journey_stage in VALID_STAGE_IDS)
            else cur_dict.get("journeyStage", "new_icebreak")
        )
        next_tags = (
            [str(t).strip() for t in tags if str(t).strip()][:20]
            if tags is not None
            else cur_dict.get("tags", [])
        )
        next_name = (
            str(display_name).strip()
            if display_name is not None and str(display_name).strip()
            else cur_dict.get("displayName", username)
        )
        next_avatar = str(avatar) if avatar is not None else cur_dict.get("avatar", "")
        next_m_text = str(milestone_text).strip() if milestone_text is not None else cur_dict.get("milestoneText", "")
        next_m_date = str(milestone_date).strip()[:10] if milestone_date is not None else cur_dict.get("milestoneDate", "")
        next_nt = int(next_touch_at) if next_touch_at is not None else int(cur_dict.get("nextTouchAt", 0))
        next_lt = int(last_touch_at) if last_touch_at is not None else int(cur_dict.get("lastTouchAt", 0))

        conn.execute(
            """
            INSERT INTO crm_contacts (
                account, username, display_name, avatar, pool, journey_stage,
                tags_json, milestone_text, milestone_date, next_touch_at, last_touch_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(account, username) DO UPDATE SET
                display_name=excluded.display_name,
                avatar=excluded.avatar,
                pool=excluded.pool,
                journey_stage=excluded.journey_stage,
                tags_json=excluded.tags_json,
                milestone_text=excluded.milestone_text,
                milestone_date=excluded.milestone_date,
                next_touch_at=excluded.next_touch_at,
                last_touch_at=excluded.last_touch_at,
                updated_at=excluded.updated_at
            """,
            (
                account,
                username,
                next_name,
                next_avatar,
                next_pool,
                next_stage,
                json.dumps(next_tags, ensure_ascii=False),
                next_m_text,
                next_m_date,
                next_nt,
                next_lt,
                now,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM crm_contacts WHERE account=? AND username=?",
            (account, username),
        ).fetchone()
    return _row_to_contact(row)


def batch_assign_pool(
    account: str,
    items: list[dict[str, str]],
    pool: str,
    root: Path | None = None,
) -> int:
    if pool not in VALID_POOL_IDS:
        raise ValueError(f"无效客户池：{pool}")
    count = 0
    for it in items:
        uname = str(it.get("username") or "").strip()
        if not uname:
            continue
        upsert_crm_contact(
            account,
            uname,
            display_name=str(it.get("displayName") or uname),
            avatar=str(it.get("avatar") or ""),
            pool=pool,
            root=root,
        )
        count += 1
    return count


def get_guardrails(account: str, root: Path | None = None) -> dict[str, Any]:
    with _connect(root) as conn:
        row = conn.execute("SELECT * FROM crm_guardrails WHERE account=?", (account,)).fetchone()
    if not row:
        return {
            "account": account,
            "priceFloorRule": "严禁擅自打折或编造未在知识库列明的优惠；价格未明时先反问需求再给区间。",
            "forbiddenPromises": "不承诺绝对效果、不口头承诺无条件退款、不擅自修改交付周期与合同条款。",
            "handoffTriggers": DEFAULT_HANDOFF_TRIGGERS,
            "updatedAt": 0,
        }
    try:
        triggers = json.loads(row["handoff_triggers_json"] or "[]")
        if not isinstance(triggers, list) or not triggers:
            triggers = DEFAULT_HANDOFF_TRIGGERS
    except Exception:
        triggers = DEFAULT_HANDOFF_TRIGGERS
    return {
        "account": row["account"],
        "priceFloorRule": row["price_floor_rule"] or "",
        "forbiddenPromises": row["forbidden_promises"] or "",
        "handoffTriggers": triggers,
        "updatedAt": int(row["updated_at"] or 0),
    }


def save_guardrails(
    account: str,
    *,
    price_floor_rule: str = "",
    forbidden_promises: str = "",
    handoff_triggers: list[dict[str, Any]] | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    now = int(time.time())
    triggers = handoff_triggers if isinstance(handoff_triggers, list) and handoff_triggers else DEFAULT_HANDOFF_TRIGGERS
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO crm_guardrails (account, price_floor_rule, forbidden_promises, handoff_triggers_json, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(account) DO UPDATE SET
                price_floor_rule=excluded.price_floor_rule,
                forbidden_promises=excluded.forbidden_promises,
                handoff_triggers_json=excluded.handoff_triggers_json,
                updated_at=excluded.updated_at
            """,
            (
                account,
                str(price_floor_rule or "").strip(),
                str(forbidden_promises or "").strip(),
                json.dumps(triggers, ensure_ascii=False),
                now,
            ),
        )
        conn.commit()
    return get_guardrails(account, root=root)


def bucket_silent_days(last_msg_ts: int, now_ts: int | None = None) -> tuple[int, str]:
    now = int(now_ts or time.time())
    if not last_msg_ts or last_msg_ts <= 0 or last_msg_ts > now:
        return 0, ""
    days = int((now - last_msg_ts) // 86400)
    if days >= 180:
        return days, "180d"
    if days >= 90:
        return days, "90d"
    if days >= 60:
        return days, "60d"
    if days >= 30:
        return days, "30d"
    if days >= 15:
        return days, "15d"
    return days, ""


def detect_redlines(
    recent_messages: list[dict[str, Any]],
    guardrails: dict[str, Any] | None = None,
    *,
    knowledge_hit: bool | None = None,
) -> list[dict[str, str]]:
    """Detect Chunyang's 5 'stop & handoff to human' redlines from recent customer messages."""
    triggers = (guardrails or {}).get("handoffTriggers") or DEFAULT_HANDOFF_TRIGGERS
    customer_texts = [
        str(m.get("text") or "").strip()
        for m in recent_messages[-6:]
        if not m.get("is_self") and str(m.get("text") or "").strip()
    ]
    joined = "\n".join(customer_texts)
    hits: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for trig in triggers:
        if not isinstance(trig, dict):
            continue
        tid = str(trig.get("id") or "")
        label = str(trig.get("label") or tid)
        kws = trig.get("keywords") or []
        matched = [str(k) for k in kws if str(k).strip() and str(k).strip() in joined]
        if matched and tid not in seen_ids:
            seen_ids.add(tid)
            hits.append(
                {
                    "id": tid,
                    "label": label,
                    "matched": "、".join(matched[:3]),
                    "advice": "命中人工接管红线，请亲自确认细节后再发，避免 AI 擅自承诺。",
                }
            )
    if knowledge_hit is False:
        hits.append(
            {
                "id": "kb_miss",
                "label": "知识库未收录该问题",
                "matched": "未命中本地知识库",
                "advice": "未查到对应产品/报价依据，严禁编造，建议先说「我确认一下再回您」。",
            }
        )
    return hits


def split_into_human_bubbles(text: str, max_len: int = 34) -> list[str]:
    """Split a draft into 2-3 short natural WeChat-style bubbles."""
    cleaned = str(text or "").strip()
    if not cleaned:
        return []
    # First split by explicit newlines
    raw_lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    if len(raw_lines) >= 2:
        return raw_lines[:4]
    if len(cleaned) <= max_len:
        return [cleaned]
    parts = [p.strip() for p in re.split(r"(?<=[。！？!?])", cleaned) if p.strip()]
    if len(parts) <= 1:
        parts = [p.strip() for p in re.split(r"(?<=[，,])", cleaned) if p.strip()]
    bubbles: list[str] = []
    buf = ""
    for p in parts:
        if not buf:
            buf = p
        elif len(buf) + len(p) <= max_len:
            buf += p
        else:
            bubbles.append(buf)
            buf = p
    if buf:
        bubbles.append(buf)
    if len(bubbles) > 3:
        bubbles = bubbles[:2] + ["".join(bubbles[2:])]
    return bubbles
