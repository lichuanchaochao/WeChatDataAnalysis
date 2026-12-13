from __future__ import annotations

"""Pure-local route side-effect classifier.

Classifies HTTP API routes into explicit safety tiers so AI assistants, MCP tools,
and internal automation never touch destructive, security-sensitive, or external
WeChat mutation endpoints without explicit boundaries.
"""

from typing import Literal

EffectCode = Literal["R", "L", "L!", "DENIED"]

EFFECT_LABELS: dict[str, str] = {
    "R": "只读本机数据",
    "L": "写本应用本地状态（分组/缓存/设置）",
    "L!": "本地删除或取消（需显式确认）",
    "DENIED": "禁止自动化（系统/密钥/解密/外部动作）",
}

GATED_EFFECTS = frozenset({"L!"})
DENIED_EFFECTS = frozenset({"DENIED"})

_DENIED_PREFIXES = (
    "/api/decrypt",
    "/api/keys",
    "/api/system",
    "/api/admin",
    "/api/mcp",
    "/api/ai",
    "/api/advanced",
    "/api/membership",
    "/api/automation",
    "/api/chat/actions",
)


def classify_route_effect(method: str, path: str) -> EffectCode:
    m = str(method or "GET").strip().upper()
    p = str(path or "").strip()
    if not p.startswith("/"):
        p = "/" + p
    p_lower = p.lower()

    if any(p_lower.startswith(prefix) for prefix in _DENIED_PREFIXES):
        return "DENIED"

    if m in {"GET", "HEAD", "OPTIONS"}:
        if "/events" in p_lower or "/stream" in p_lower:
            return "DENIED"
        return "R"

    if m == "DELETE":
        return "L!"

    if m in {"POST", "PUT", "PATCH"}:
        if any(
            p_lower.startswith(prefix)
            for prefix in (
                "/api/chat/collections",
                "/api/chat/media/voice/transcription",
                "/api/chat/exports",
                "/api/records/export",
                "/api/sns/exports",
                "/api/chat/contacts/export",
            )
        ):
            return "L"
        return "DENIED"

    return "DENIED"


def is_route_exposed(method: str, path: str) -> bool:
    return classify_route_effect(method, path) not in DENIED_EFFECTS


def is_route_gated(method: str, path: str) -> bool:
    return classify_route_effect(method, path) in GATED_EFFECTS
