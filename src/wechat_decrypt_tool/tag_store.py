from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

from .crm_store import (
    INTENT_TIERS,
    VALID_INTENT_TIER_IDS,
    VALID_POOL_IDS,
    VALID_STAGE_IDS,
    _connect,
    get_crm_contact,
    upsert_crm_contact,
)

LOCKABLE_FIELDS = {"intent_tier", "journey_stage", "pool", "tags"}


def _clean_tags(values: Any, *, limit: int = 20) -> list[str]:
    out: list[str] = []
    if not isinstance(values, list):
        return out
    for v in values:
        t = str(v or "").strip().lstrip("#").strip()
        if t and len(t) <= 30 and t not in out:
            out.append(t)
        if len(out) >= limit:
            break
    return out


def _normalize_lock_field(field: str) -> str:
    f = str(field or "").strip()
    if f.startswith("tag:"):
        tag = f[4:].strip()
        return f"tag:{tag}" if tag else ""
    if f in LOCKABLE_FIELDS:
        return f
    return ""


def get_tag_locks(account: str, username: str, root: Path | None = None) -> dict[str, Any]:
    with _connect(root) as conn:
        rows = conn.execute(
            "SELECT field, locked FROM crm_tag_locks WHERE account=? AND username=?",
            (account, username),
        ).fetchall()
    fields: dict[str, bool] = {}
    locked_tags: list[str] = []
    for r in rows:
        if not int(r["locked"] or 0):
            continue
        f = str(r["field"] or "")
        if f.startswith("tag:"):
            locked_tags.append(f[4:])
        elif f:
            fields[f] = True
    return {"fields": fields, "tags": locked_tags}


def set_tag_lock(
    account: str,
    username: str,
    field: str,
    locked: bool = True,
    *,
    root: Path | None = None,
) -> dict[str, Any]:
    norm = _normalize_lock_field(field)
    if not norm or not username:
        raise ValueError("无效的锁定字段")
    now = int(time.time())
    with _connect(root) as conn:
        if locked:
            conn.execute(
                """
                INSERT INTO crm_tag_locks(account, username, field, locked, updated_at)
                VALUES(?, ?, ?, 1, ?)
                ON CONFLICT(account, username, field) DO UPDATE SET locked=1, updated_at=excluded.updated_at
                """,
                (account, username, norm, now),
            )
        else:
            conn.execute(
                "DELETE FROM crm_tag_locks WHERE account=? AND username=? AND field=?",
                (account, username, norm),
            )
        conn.commit()
    return get_tag_locks(account, username, root=root)


def _insert_audit(
    account: str,
    username: str,
    *,
    field: str,
    source: str,
    before: Any,
    after: Any,
    reason: str = "",
    evidence_quote: str = "",
    confidence: str = "",
    applied: bool = True,
    created_at: int | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    aid = uuid.uuid4().hex
    now = int(created_at or time.time())
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO crm_tag_audit(
                id, account, username, field, source, before_json, after_json,
                reason, evidence_quote, confidence, applied, created_at
            ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                aid,
                str(account or "").strip(),
                str(username or "").strip(),
                str(field or ""),
                str(source or "ai"),
                json.dumps(before, ensure_ascii=False),
                json.dumps(after, ensure_ascii=False),
                str(reason or "")[:300],
                str(evidence_quote or "")[:300],
                str(confidence or "")[:20],
                1 if applied else 0,
                now,
            ),
        )
        conn.commit()
    return {
        "id": aid,
        "account": account,
        "username": username,
        "field": field,
        "source": source,
        "before": before,
        "after": after,
        "reason": reason,
        "evidenceQuote": evidence_quote,
        "confidence": confidence,
        "applied": bool(applied),
        "createdAt": now,
    }


def list_tag_audit(
    account: str,
    *,
    username: str = "",
    limit: int = 80,
    offset: int = 0,
    root: Path | None = None,
) -> dict[str, Any]:
    lim = max(1, min(300, int(limit or 80)))
    off = max(0, int(offset or 0))
    clauses = ["account=?"]
    params: list[Any] = [str(account or "").strip()]
    if username:
        clauses.append("username=?")
        params.append(str(username).strip())
    where = " AND ".join(clauses)
    with _connect(root) as conn:
        total = int(conn.execute(f"SELECT COUNT(*) FROM crm_tag_audit WHERE {where}", params).fetchone()[0])
        rows = conn.execute(
            f"SELECT * FROM crm_tag_audit WHERE {where} ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?",
            [*params, lim, off],
        ).fetchall()
    items: list[dict[str, Any]] = []
    for r in rows:
        try:
            before = json.loads(r["before_json"] or "{}")
        except Exception:
            before = {}
        try:
            after = json.loads(r["after_json"] or "{}")
        except Exception:
            after = {}
        items.append(
            {
                "id": r["id"],
                "account": r["account"],
                "username": r["username"],
                "field": r["field"],
                "source": r["source"],
                "before": before,
                "after": after,
                "reason": r["reason"],
                "evidenceQuote": r["evidence_quote"],
                "confidence": r["confidence"],
                "applied": bool(r["applied"]),
                "createdAt": int(r["created_at"] or 0),
            }
        )
    return {"items": items, "total": total}


def apply_ai_tag_update(
    account: str,
    username: str,
    suggestion: dict[str, Any],
    *,
    display_name: str = "",
    avatar: str = "",
    source: str = "ai",
    reason: str = "",
    evidence_quote: str = "",
    confidence: str = "",
    created_at: int | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """Apply an AI tagging/tiering suggestion while respecting manual locks and writing audit logs.

    Suggestion keys (camelCase or snake_case accepted):
      intent_tier / intentTier, journey_stage / journeyStage, pool,
      add_tags, remove_tags, tags (legacy full list), reason, evidence_quote, confidence
    """
    acc = str(account or "").strip()
    uname = str(username or "").strip()
    if not acc or not uname:
        raise ValueError("缺少 account 或 username")
    sug = suggestion if isinstance(suggestion, dict) else {}
    reason_txt = str(sug.get("reason") or reason or "").strip()
    quote_txt = str(sug.get("evidence_quote") or sug.get("evidenceQuote") or evidence_quote or "").strip()
    conf_txt = str(sug.get("confidence") or confidence or "").strip()

    contact = get_crm_contact(acc, uname, root=root)
    if contact is None:
        contact = upsert_crm_contact(
            acc,
            uname,
            display_name=display_name or uname,
            avatar=avatar or "",
            pool="nurture",
            journey_stage="new_icebreak",
            root=root,
        )

    locks = get_tag_locks(acc, uname, root=root)
    locked_fields = locks["fields"]
    locked_tags = set(locks["tags"])

    cur_tier = str(contact.get("intentTier") or "")
    cur_stage = str(contact.get("journeyStage") or "new_icebreak")
    cur_pool = str(contact.get("pool") or "nurture")
    cur_manual = list(contact.get("manualTags") or [])
    cur_ai = list(contact.get("aiTags") or [])

    next_tier = cur_tier
    next_stage = cur_stage
    next_pool = cur_pool
    next_ai = list(cur_ai)

    changes: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    audits_to_write: list[dict[str, Any]] = []

    def _handle_field(field: str, raw_val: Any, valid_set: set[str], cur_val: str) -> str:
        if raw_val is None:
            return cur_val
        val = str(raw_val or "").strip()
        if not val or val not in valid_set or val == cur_val:
            return cur_val
        if locked_fields.get(field):
            skipped.append({"field": field, "current": cur_val, "suggested": val, "reason": "manual_locked"})
            audits_to_write.append(
                {"field": field, "before": cur_val, "after": val, "applied": False, "reason": reason_txt or "人工已锁定，AI 建议未覆盖"}
            )
            return cur_val
        changes.append({"field": field, "before": cur_val, "after": val})
        audits_to_write.append({"field": field, "before": cur_val, "after": val, "applied": True})
        return val

    raw_tier = sug.get("intent_tier") if "intent_tier" in sug else sug.get("intentTier")
    next_tier = _handle_field("intent_tier", raw_tier, VALID_INTENT_TIER_IDS, cur_tier)

    raw_stage = sug.get("journey_stage") if "journey_stage" in sug else sug.get("journeyStage")
    next_stage = _handle_field("journey_stage", raw_stage, VALID_STAGE_IDS, cur_stage)

    raw_pool = sug.get("pool")
    next_pool = _handle_field("pool", raw_pool, VALID_POOL_IDS, cur_pool)

    # ---- Tag changes (AI manages ai_tags; manual tags are always preserved) ----
    add_tags = _clean_tags(sug.get("add_tags") or [], limit=12)
    remove_tags = _clean_tags(sug.get("remove_tags") or [], limit=12)
    has_delta_keys = ("add_tags" in sug) or ("remove_tags" in sug)
    legacy_tags = _clean_tags(sug.get("tags") or [], limit=12) if "tags" in sug else None

    if locked_fields.get("tags"):
        if add_tags or remove_tags or legacy_tags:
            audits_to_write.append(
                {
                    "field": "ai_tags",
                    "before": cur_ai,
                    "after": cur_ai,
                    "applied": False,
                    "reason": reason_txt or "人工已锁定标签，AI 建议未覆盖",
                }
            )
            skipped.append({"field": "ai_tags", "reason": "manual_locked", "add_tags": add_tags, "remove_tags": remove_tags})
    else:
        before_ai = list(cur_ai)
        if has_delta_keys:
            for t in remove_tags:
                if t in locked_tags:
                    skipped.append({"field": "ai_tags", "tag": t, "reason": "tag_locked"})
                    continue
                if t in next_ai:
                    next_ai.remove(t)
        elif legacy_tags is not None:
            # Legacy full-list suggestion: keep locked AI tags even if omitted by model
            preserved = [t for t in cur_ai if t in locked_tags]
            next_ai = _clean_tags([*legacy_tags, *preserved], limit=12)
        for t in add_tags:
            if t not in next_ai and t not in cur_manual:
                next_ai.append(t)
        next_ai = _clean_tags(next_ai, limit=20)
        if next_ai != before_ai:
            changes.append({"field": "ai_tags", "before": before_ai, "after": next_ai})
            audits_to_write.append({"field": "ai_tags", "before": before_ai, "after": next_ai, "applied": True})

    # ---- Persist contact ----
    if changes:
        updated = upsert_crm_contact(
            acc,
            uname,
            display_name=contact.get("displayName") or display_name or uname,
            avatar=contact.get("avatar") or avatar or "",
            pool=next_pool,
            journey_stage=next_stage,
            intent_tier=next_tier,
            manual_tags=cur_manual,
            ai_tags=next_ai,
            root=root,
        )
    else:
        updated = contact

    if changes:
        _cancel_queued_runs_on_exit(
            acc, uname, next_tier, next_pool, [*cur_manual, *next_ai], root
        )

    # ---- Persist audit logs ----
    written_audits: list[dict[str, Any]] = []
    for a in audits_to_write:
        written_audits.append(
            _insert_audit(
                acc,
                uname,
                field=a["field"],
                source=source,
                before=a["before"],
                after=a["after"],
                reason=a.get("reason") or reason_txt,
                evidence_quote=quote_txt,
                confidence=conf_txt,
                applied=bool(a.get("applied", True)),
                created_at=created_at,
                root=root,
            )
        )

    return {
        "contact": updated,
        "applied": bool(changes),
        "changes": changes,
        "skipped": skipped,
        "audits": written_audits,
    }


def _cancel_queued_runs_on_exit(
    acc: str, uname: str, tier: str, pool: str, tags: list[str], root: Path | None
) -> None:
    """Proactively cancel queued broadcast/journey runs when a contact enters exit states."""
    dnd_tags = {"勿扰", "勿扰客户", "无效", "无效客户", "不打扰"}
    reason = ""
    if tier == "won":
        reason = "intent_won"
    elif tier == "invalid":
        reason = "intent_invalid"
    elif pool in {"dnd", "acquaintance"}:
        reason = "hard_isolated_pool"
    elif set(tags) & dnd_tags:
        reason = "tag_dnd"
    if not reason:
        return
    try:
        from .automation_store import cancel_pending_runs_for_contact

        cancel_pending_runs_for_contact(acc, uname, reason=f"exit:{reason}", root=root)
    except Exception:
        pass


def apply_manual_tag_update(
    account: str,
    username: str,
    *,
    display_name: str = "",
    intent_tier: str | None = None,
    journey_stage: str | None = None,
    pool: str | None = None,
    manual_tags: list[str] | None = None,
    note: str = "",
    lock_changed: bool = False,
    root: Path | None = None,
) -> dict[str, Any]:
    """Manual update of local tags/tiers with audit logging and optional auto-lock (source='manual')."""
    acc = str(account or "").strip()
    uname = str(username or "").strip()
    if not acc or not uname:
        raise ValueError("缺少 account 或 username")
    contact = get_crm_contact(acc, uname, root=root)
    if contact is None:
        contact = upsert_crm_contact(
            acc, uname, display_name=display_name or uname, pool="nurture", journey_stage="new_icebreak", root=root
        )
    cur_tier = str(contact.get("intentTier") or "")
    cur_stage = str(contact.get("journeyStage") or "new_icebreak")
    cur_pool = str(contact.get("pool") or "nurture")
    cur_manual = list(contact.get("manualTags") or [])

    next_tier = cur_tier
    next_stage = cur_stage
    next_pool = cur_pool
    next_manual = cur_manual
    audits_to_write: list[dict[str, Any]] = []
    changes: list[dict[str, Any]] = []

    if intent_tier is not None and str(intent_tier).strip() != cur_tier:
        val = str(intent_tier).strip()
        if val in VALID_INTENT_TIER_IDS or val == "":
            next_tier = val
            changes.append({"field": "intent_tier", "before": cur_tier, "after": val})
            audits_to_write.append({"field": "intent_tier", "before": cur_tier, "after": val})
            if lock_changed:
                set_tag_lock(acc, uname, "intent_tier", True, root=root)
    if journey_stage is not None and str(journey_stage).strip() != cur_stage:
        val = str(journey_stage).strip()
        if val in VALID_STAGE_IDS:
            next_stage = val
            changes.append({"field": "journey_stage", "before": cur_stage, "after": val})
            audits_to_write.append({"field": "journey_stage", "before": cur_stage, "after": val})
            if lock_changed:
                set_tag_lock(acc, uname, "journey_stage", True, root=root)
    if pool is not None and str(pool).strip() != cur_pool:
        val = str(pool).strip()
        if val in VALID_POOL_IDS:
            next_pool = val
            changes.append({"field": "pool", "before": cur_pool, "after": val})
            audits_to_write.append({"field": "pool", "before": cur_pool, "after": val})
            if lock_changed:
                set_tag_lock(acc, uname, "pool", True, root=root)
    if manual_tags is not None:
        cleaned = _clean_tags(manual_tags, limit=20)
        if cleaned != cur_manual:
            next_manual = cleaned
            changes.append({"field": "manual_tags", "before": cur_manual, "after": cleaned})
            audits_to_write.append({"field": "manual_tags", "before": cur_manual, "after": cleaned})
            if lock_changed:
                set_tag_lock(acc, uname, "tags", True, root=root)

    updated = contact
    if changes:
        updated = upsert_crm_contact(
            acc,
            uname,
            display_name=contact.get("displayName") or display_name or uname,
            avatar=contact.get("avatar") or "",
            pool=next_pool,
            journey_stage=next_stage,
            intent_tier=next_tier,
            manual_tags=next_manual,
            root=root,
        )
    written = []
    for a in audits_to_write:
        written.append(
            _insert_audit(
                acc,
                uname,
                field=a["field"],
                source="manual",
                before=a["before"],
                after=a["after"],
                reason=note or "人工修改",
                applied=True,
                root=root,
            )
        )
    if changes:
        _cancel_queued_runs_on_exit(
            acc,
            uname,
            next_tier,
            next_pool,
            [*next_manual, *(updated.get("aiTags") or [])],
            root,
        )
    return {"contact": updated, "applied": bool(changes), "changes": changes, "audits": written, "tagLocks": get_tag_locks(acc, uname, root=root)}


def list_intent_tiers() -> list[dict[str, str]]:
    return [dict(t) for t in INTENT_TIERS]
