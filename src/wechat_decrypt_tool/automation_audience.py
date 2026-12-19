from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from .automation_store import list_auto_reply_takeovers
from .crm_store import (
    HARD_ISOLATED_POOLS,
    VALID_INTENT_TIER_IDS,
    VALID_POOL_IDS,
    VALID_STAGE_IDS,
    get_active_snooze_map,
    get_crm_contact,
    is_non_customer_account,
    list_crm_contacts,
)

DND_TAGS = {"勿扰", "勿扰客户", "无效", "无效客户", "不打扰"}


def _norm_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        raw = value.replace("，", ",").split(",")
    elif isinstance(value, (list, tuple, set)):
        raw = list(value)
    else:
        raw = [value]
    out: list[str] = []
    for item in raw:
        s = str(item or "").strip()
        if s and s not in out:
            out.append(s)
    return out


def _contact_tags(contact: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for key in ("manualTags", "aiTags", "tags"):
        for t in _norm_list(contact.get(key)):
            if t not in out:
                out.append(t)
    return out


def resolve_audience(
    account: str,
    filters: dict[str, Any] | None = None,
    *,
    root: Path | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Resolve and safety-filter broadcast/journey audience.

    Selection filters: pools, intent_tiers, journey_stages, tags_any, tags_all,
    usernames, include_groups + groups. Safety skips are returned with reasons
    so the preview room can show exactly who is excluded and why.
    """
    acc = str(account or "").strip()
    f = filters if isinstance(filters, dict) else {}
    now = float(now_ts if now_ts is not None else time.time())
    raw_groups = f.get("groups") if isinstance(f.get("groups"), list) else []
    has_explicit_groups = any(
        (
            str(g.get("username") or g.get("wxid") or "").strip()
            if isinstance(g, dict)
            else str(g or "").strip()
        )
        for g in raw_groups
    )
    include_groups = bool(f.get("include_groups", False)) or has_explicit_groups
    allow_won = bool(f.get("allow_won", False))
    allow_invalid = bool(f.get("allow_invalid", False))
    allow_snoozed = bool(f.get("allow_snoozed", False))
    allow_takeover = bool(f.get("allow_takeover", False))
    allow_hard_isolated = bool(f.get("allow_hard_isolated", False))

    pools = {p for p in _norm_list(f.get("pools") or f.get("pool")) if p in VALID_POOL_IDS}
    tiers = {
        t
        for t in _norm_list(f.get("intent_tiers") or f.get("intentTiers") or f.get("intent_tier"))
        if t in VALID_INTENT_TIER_IDS
    }
    stages = {
        s
        for s in _norm_list(f.get("journey_stages") or f.get("journeyStages") or f.get("stages"))
        if s in VALID_STAGE_IDS
    }
    tags_any = _norm_list(f.get("tags_any") or f.get("tagsAny"))
    tags_all = _norm_list(f.get("tags_all") or f.get("tagsAll"))
    usernames = _norm_list(f.get("usernames"))

    contacts = (
        []
        if has_explicit_groups and not (pools or tiers or stages or tags_any or tags_all or usernames)
        else list_crm_contacts(acc, root=root)
    )
    known_users = {str(c.get("username") or "").strip() for c in contacts if str(c.get("username") or "").strip()}
    snooze_map = get_active_snooze_map(acc, now_ts=int(now), root=root)
    takeover_users = {str(t.get("username") or "") for t in list_auto_reply_takeovers(acc, root=root)}

    eligible: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _skip(uname: str, display: str, reason: str, **extra: Any) -> None:
        seen.add(uname)
        skipped.append(
            {"username": uname, "displayName": display or uname, "skipReason": reason, **extra}
        )

    for c in contacts:
        uname = str(c.get("username") or "").strip()
        if not uname:
            continue
        display = str(c.get("displayName") or uname).strip()
        tags = _contact_tags(c)
        tag_set = set(tags)

        # ---- explicit selection filters ----
        if usernames and uname not in usernames:
            continue
        if pools and str(c.get("pool") or "") not in pools:
            continue
        tier = str(c.get("intentTier") or "")
        stage = str(c.get("journeyStage") or "")
        if tiers and tier not in tiers:
            continue
        if stages and stage not in stages:
            continue
        if tags_any and not any(t in tag_set for t in tags_any):
            continue
        if tags_all and not all(t in tag_set for t in tags_all):
            continue
        is_group = uname.endswith("@chatroom")
        if is_group and not include_groups:
            continue
        if not is_group and is_non_customer_account(uname, display):
            _skip(uname, display, "non_customer")
            continue

        # ---- safety skips ----
        if str(c.get("pool") or "") in HARD_ISOLATED_POOLS and not allow_hard_isolated:
            _skip(uname, display, "hard_isolated_pool")
            continue
        if uname in snooze_map and not allow_snoozed:
            _skip(uname, display, "snoozed")
            continue
        if uname in takeover_users and not allow_takeover:
            _skip(uname, display, "human_takeover")
            continue
        if tier == "won" and not allow_won:
            _skip(uname, display, "intent_won")
            continue
        if tier == "invalid" and not allow_invalid:
            _skip(uname, display, "intent_invalid")
            continue
        if (tag_set & DND_TAGS) and not allow_invalid:
            _skip(uname, display, "tag_dnd")
            continue

        seen.add(uname)
        eligible.append(
            {
                "username": uname,
                "displayName": display,
                "avatar": str(c.get("avatar") or ""),
                "type": "group" if is_group else "friend",
                "pool": str(c.get("pool") or ""),
                "journeyStage": stage,
                "intentTier": tier,
                "tags": tags,
                "stageEnteredAt": int(c.get("stageEnteredAt") or 0),
            }
        )

    # ---- explicit group targets (not stored in CRM) ----
    if include_groups and raw_groups:
        for g in raw_groups:
            if isinstance(g, str):
                g_uname, g_display = g.strip(), g.strip()
            elif isinstance(g, dict):
                g_uname = str(g.get("username") or g.get("wxid") or "").strip()
                g_display = str(g.get("displayName") or g.get("name") or g_uname).strip()
            else:
                continue
            if not g_uname:
                _skip("", g_display, "missing_username")
                continue
            if g_uname in seen:
                continue
            if g_uname in takeover_users and not allow_takeover:
                _skip(g_uname, g_display, "human_takeover", type="group")
                continue
            if g_uname in snooze_map and not allow_snoozed:
                _skip(g_uname, g_display, "snoozed", type="group")
                continue
            seen.add(g_uname)
            eligible.append(
                {
                    "username": g_uname,
                    "displayName": g_display or g_uname,
                    "avatar": "",
                    "type": "group",
                    "pool": "",
                    "journeyStage": "",
                    "intentTier": "",
                    "tags": [],
                    "stageEnteredAt": 0,
                }
            )

    for u in usernames:
        if u not in seen:
            _skip(u, u, "filtered_out" if u in known_users else "not_in_crm")

    skipped_by_reason: dict[str, int] = {}
    for s in skipped:
        r = str(s.get("skipReason") or "skipped")
        skipped_by_reason[r] = skipped_by_reason.get(r, 0) + 1

    return {
        "account": acc,
        "eligible": eligible,
        "skipped": skipped,
        "stats": {
            "eligibleCount": len(eligible),
            "skippedCount": len(skipped),
            "totalCandidates": len(eligible) + len(skipped),
            "skippedByReason": skipped_by_reason,
        },
    }


def should_exit_journey(
    account: str,
    username: str,
    *,
    root: Path | None = None,
    now_ts: float | None = None,
    allow_won: bool = False,
    allow_invalid: bool = False,
    allow_takeover: bool = False,
    allow_snoozed: bool = False,
    allow_hard_isolated: bool = False,
) -> dict[str, Any]:
    """Return whether a contact must exit/skip automation for safety or lifecycle reasons."""
    acc = str(account or "").strip()
    uname = str(username or "").strip()
    if not acc or not uname:
        return {"exit": False, "reason": ""}
    now = int(now_ts if now_ts is not None else time.time())
    if is_non_customer_account(uname, ""):
        return {"exit": True, "reason": "non_customer"}
    takeover_users = {
        str(t.get("username") or "") for t in list_auto_reply_takeovers(acc, root=root)
    }
    if uname in takeover_users and not allow_takeover:
        return {"exit": True, "reason": "human_takeover"}
    snooze_map = get_active_snooze_map(acc, now_ts=now, root=root)
    if uname in snooze_map and not allow_snoozed:
        return {"exit": True, "reason": "snoozed"}
    contact = get_crm_contact(acc, uname, root=root)
    if not contact:
        return {"exit": False, "reason": ""}
    if str(contact.get("pool") or "") in HARD_ISOLATED_POOLS and not allow_hard_isolated:
        return {"exit": True, "reason": "hard_isolated_pool"}
    tier = str(contact.get("intentTier") or "")
    if tier == "won" and not allow_won:
        return {"exit": True, "reason": "intent_won"}
    if tier == "invalid" and not allow_invalid:
        return {"exit": True, "reason": "intent_invalid"}
    if set(_contact_tags(contact)) & DND_TAGS and not allow_invalid:
        return {"exit": True, "reason": "tag_dnd"}
    return {"exit": False, "reason": ""}
