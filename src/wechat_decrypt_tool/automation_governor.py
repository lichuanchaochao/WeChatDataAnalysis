from __future__ import annotations

import hashlib
import json
import random
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .automation_store import (
    DEFAULT_GOVERNOR_CONFIG,
    _upsert_account_state,
    count_account_sends,
    count_outbox_in_window,
    get_account_state,
)

ROUTING_STATES = {"dispatched", "accepted", "outcome_unknown"}


def compute_args_digest(args: dict[str, Any]) -> str:
    """Deterministic SHA-256 digest for idempotent operation replay checks."""
    try:
        canonical = json.dumps(args or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except Exception:
        canonical = str(args or "")
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _parse_hhmm(text: str) -> int | None:
    s = str(text or "").strip()
    if ":" not in s:
        return None
    try:
        hh, mm = s.split(":", 1)
        h = int(hh)
        m = int(mm)
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h * 60 + m
    except (TypeError, ValueError):
        pass
    return None


def is_quiet_hours(cfg: dict[str, Any], now_dt: datetime | None = None) -> bool:
    """Check whether now falls inside configured quiet hours (supports overnight range)."""
    if not cfg.get("quiet_hours_enabled", True):
        return False
    start = _parse_hhmm(str(cfg.get("quiet_start") or "22:30"))
    end = _parse_hhmm(str(cfg.get("quiet_end") or "08:00"))
    if start is None or end is None or start == end:
        return False
    dt = now_dt or datetime.now()
    cur = dt.hour * 60 + dt.minute
    if start < end:
        return start <= cur < end
    return cur >= start or cur < end


def get_recent_conversation_last_ts(
    account_dir: Path | None,
    target_username: str,
    *,
    now_ts: int | None = None,
) -> int:
    """Return latest message timestamp for target_username from WCDB_REALTIME (0 if unavailable)."""
    if not account_dir or not target_username:
        return 0
    try:
        from . import wcdb_realtime as wr

        conn = wr.WCDB_REALTIME.ensure_connected(Path(account_dir))
        rows = wr.get_messages(conn.handle, target_username, limit=3, offset=0)
        best = 0
        for r in rows or []:
            try:
                ctime = int(r.get("create_time") or 0)
                if ctime > best:
                    best = ctime
            except (TypeError, ValueError):
                continue
        return best
    except Exception:
        return 0


def check_active_conversation(
    account_dir: Path | None,
    target_username: str,
    cfg: dict[str, Any],
    *,
    now_ts: int | None = None,
) -> tuple[bool, int]:
    """Return (is_recently_active, last_msg_ts)."""
    if not cfg.get("active_conversation_skip_enabled", True):
        return False, 0
    try:
        skip_minutes = max(0, int(cfg.get("active_conversation_skip_minutes") or 120))
    except (TypeError, ValueError):
        skip_minutes = 120
    if skip_minutes <= 0:
        return False, 0
    now = int(now_ts or time.time())
    last_ts = get_recent_conversation_last_ts(account_dir, target_username, now_ts=now)
    if last_ts and (now - last_ts) < skip_minutes * 60:
        return True, last_ts
    return False, last_ts


def sample_proactive_interval_seconds(cfg: dict[str, Any] | None = None) -> float:
    """Return a random delay in [interval_min_seconds, interval_max_seconds] for proactive sends."""
    merged = dict(DEFAULT_GOVERNOR_CONFIG)
    if isinstance(cfg, dict):
        merged.update(cfg)
    lo = max(0.0, float(merged.get("interval_min_seconds") or 0.0))
    hi = max(lo, float(merged.get("interval_max_seconds") or lo))
    if hi <= 0:
        return 0.0
    return round(random.uniform(lo, hi), 2)


def check_governor(
    account: str,
    target_username: str,
    cfg: dict[str, Any] | None = None,
    *,
    now_ts: int | None = None,
    manual: bool = False,
    bypass_quiet: bool = False,
    account_dir: Path | None = None,
    skip_active_check: bool = False,
    exclude_operation_id: str = "",
    root: Path | None = None,
) -> dict[str, Any]:
    """Evaluate all governor guards before sending.

    Returns {
      "allowed": bool,
      "reason": str,          # empty when allowed
      "code": str,            # short machine code
      "waitSeconds": float,   # proactive pacing wait if needed (informational)
      "details": {...}
    }
    """
    merged = dict(DEFAULT_GOVERNOR_CONFIG)
    if isinstance(cfg, dict):
        merged.update(cfg)
    now = int(now_ts or time.time())
    state = get_account_state(account, root=root)

    # 1. Circuit breaker (applies to every mode)
    if state.get("circuitOpen"):
        return {
            "allowed": False,
            "code": "circuit_open",
            "reason": state.get("circuitReason") or "账号已触发连续失败熔断，请人工检查后重置",
            "waitSeconds": 0.0,
            "details": {"state": state},
        }

    # 2. Quiet hours (manual click can bypass if caller explicitly sets bypass_quiet)
    if not bypass_quiet and is_quiet_hours(merged, datetime.fromtimestamp(now)):
        return {
            "allowed": False,
            "code": "quiet_hours",
            "reason": f"当前处于免打扰时段（{merged.get('quiet_start')}–{merged.get('quiet_end')}），已拦截发送",
            "waitSeconds": 0.0,
            "details": {"quietStart": merged.get("quiet_start"), "quietEnd": merged.get("quiet_end")},
        }

    # 3. Rate limits (rolling windows)
    per_chat_hourly = int(merged.get("per_chat_hourly") or 0)
    if per_chat_hourly > 0 and target_username:
        cnt = count_outbox_in_window(
            account,
            now - 3600,
            target_username=target_username,
            exclude_operation_id=exclude_operation_id,
            root=root,
        )
        if cnt >= per_chat_hourly:
            return {
                "allowed": False,
                "code": "per_chat_hourly_limit",
                "reason": f"同一会话每小时已达上限（{cnt}/{per_chat_hourly} 次），已拦截",
                "waitSeconds": 0.0,
                "details": {"count": cnt, "limit": per_chat_hourly},
            }

    per_chat_daily = int(merged.get("per_chat_daily") or 0)
    if per_chat_daily > 0 and target_username:
        cnt = count_outbox_in_window(
            account,
            now - 86400,
            target_username=target_username,
            exclude_operation_id=exclude_operation_id,
            root=root,
        )
        if cnt >= per_chat_daily:
            return {
                "allowed": False,
                "code": "per_chat_daily_limit",
                "reason": f"同一会话每日已达上限（{cnt}/{per_chat_daily} 次），已拦截",
                "waitSeconds": 0.0,
                "details": {"count": cnt, "limit": per_chat_daily},
            }

    per_account_daily = int(merged.get("per_account_daily") or 0)
    if per_account_daily > 0:
        cnt = count_outbox_in_window(
            account, now - 86400, exclude_operation_id=exclude_operation_id, root=root
        )
        if cnt >= per_account_daily:
            return {
                "allowed": False,
                "code": "per_account_daily_limit",
                "reason": f"本账号每日发送已达上限（{cnt}/{per_account_daily} 次），已拦截",
                "waitSeconds": 0.0,
                "details": {"count": cnt, "limit": per_account_daily},
            }

    # 4. Proactive pacing / active conversation skip (only for automated tasks, not explicit manual click)
    wait_seconds = 0.0
    if not manual:
        if not skip_active_check:
            active, last_msg_ts = check_active_conversation(
                account_dir, target_username, merged, now_ts=now
            )
            if active:
                return {
                    "allowed": False,
                    "code": "active_conversation_recent",
                    "reason": f"检测到最近 {merged.get('active_conversation_skip_minutes')} 分钟内刚聊过（活跃度活检），已自动跳过",
                    "waitSeconds": 0.0,
                    "details": {"lastMessageAt": last_msg_ts},
                }

        last_sent_at = float(state.get("lastSentAt") or 0.0)
        sends_since_rest = int(state.get("sendsSinceRest") or 0)
        rest_every_n = int(merged.get("rest_every_n") or 0)
        rest_min = float(merged.get("rest_min_seconds") or 0.0)
        if rest_every_n > 0 and sends_since_rest >= rest_every_n and last_sent_at > 0:
            elapsed = now - last_sent_at
            if elapsed < rest_min:
                return {
                    "allowed": False,
                    "code": "rest_interval_active",
                    "reason": f"已连续触达 {sends_since_rest} 人，正在随机休息保护中（还差 {int(rest_min - elapsed)} 秒）",
                    "waitSeconds": rest_min - elapsed,
                    "details": {"sendsSinceRest": sends_since_rest, "restMinSeconds": rest_min},
                }
        interval_min = float(merged.get("interval_min_seconds") or 0.0)
        interval_max = float(merged.get("interval_max_seconds") or interval_min)
        if interval_min > 0 and last_sent_at > 0:
            elapsed = now - last_sent_at
            if elapsed < interval_min:
                # Never silently ignore pacing: reject with min_interval_active so
                # schedulers / AI reply runners sleep a random delay in [min, max] and retry.
                remaining = max(0.0, interval_min - elapsed)
                return {
                    "allowed": False,
                    "code": "min_interval_active",
                    "reason": (
                        f"距离上次发送仅 {int(elapsed)} 秒，处于随机间隔保护期"
                        f"（{int(max(remaining, 1))}~{int(max(interval_max - elapsed, remaining, 1))} 秒后重试）"
                    ),
                    "waitSeconds": round(remaining, 2),
                    "intervalRange": [interval_min, interval_max],
                    "details": {"elapsed": round(elapsed, 2), "intervalMin": interval_min, "intervalMax": interval_max},
                }
            wait_seconds = 0.0
    return {
        "allowed": True,
        "code": "ok",
        "reason": "",
        "waitSeconds": wait_seconds,
        "details": {"manual": manual, "state": state},
    }


def record_send_outcome(
    account: str,
    *,
    state_name: str,
    succeeded: bool,
    reason: str = "",
    cfg: dict[str, Any] | None = None,
    now_ts: int | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """Update circuit-breaker / pacing state after a send attempt."""
    merged = dict(DEFAULT_GOVERNOR_CONFIG)
    if isinstance(cfg, dict):
        merged.update(cfg)
    now = float(now_ts if now_ts is not None else time.time())
    state = get_account_state(account, root=root)
    consecutive = int(state.get("consecutiveFailures") or 0)
    circuit_open = bool(state.get("circuitOpen"))
    circuit_reason = str(state.get("circuitReason") or "")
    last_sent_at = float(state.get("lastSentAt") or 0.0)
    sends_since_rest = int(state.get("sendsSinceRest") or 0)

    threshold = max(1, int(merged.get("failure_pause_threshold") or 3))
    if succeeded and state_name == "accepted":
        if sends_since_rest >= int(merged.get("rest_every_n") or 0) > 0 and last_sent_at > 0:
            if now - last_sent_at >= float(merged.get("rest_min_seconds") or 0.0):
                sends_since_rest = 0
        consecutive = 0
        last_sent_at = now
        sends_since_rest += 1
    elif state_name == "outcome_unknown":
        # Unknown outcome must count toward the consecutive failure circuit breaker so
        # locked-screen / DB-disconnect loops can never spin forever.
        consecutive += 1
        last_sent_at = now
        sends_since_rest += 1
        if consecutive >= threshold:
            circuit_open = True
            circuit_reason = (
                f"连续发送异常（含结果未知）达到 {threshold} 次，已自动熔断暂停所有自动任务。"
                f"最近原因：{reason or 'outcome_unknown'}"
            )
    elif state_name in {"failed", "target_mismatch", "not_attempted"}:
        consecutive += 1
        if consecutive >= threshold:
            circuit_open = True
            circuit_reason = (
                f"连续发送失败达到 {threshold} 次，已自动熔断暂停所有自动任务。"
                f"最近原因：{reason or state_name}"
            )

    return _upsert_account_state(
        account,
        root=root,
        consecutiveFailures=consecutive,
        circuitOpen=circuit_open,
        circuitReason=circuit_reason,
        lastSentAt=last_sent_at,
        sendsSinceRest=sends_since_rest,
    )
