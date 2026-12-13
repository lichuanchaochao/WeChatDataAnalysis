from __future__ import annotations

import ipaddress
import re
import time
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

_PROBE_CACHE: dict[tuple[str, str], tuple[float, Optional[int]]] = {}
_CACHE_TTL_SECONDS = 60.0
DEFAULT_LOCAL_CONTEXT_WINDOW = 32768


def _is_local_or_lan_host(base_url: str) -> bool:
    try:
        host = (urlparse(str(base_url or "")).hostname or "").strip().lower()
    except Exception:
        return False
    if not host:
        return False
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private
    except ValueError:
        return False


def _root_origin(base_url: str) -> str:
    raw = str(base_url or "").strip().rstrip("/")
    if raw.endswith("/v1"):
        raw = raw[:-3].rstrip("/")
    return raw


def parse_ollama_context_window(ps_payload: Any = None, show_payload: Any = None, model: str = "") -> Optional[int]:
    """Extract active or declared context window from Ollama /api/ps and /api/show responses."""
    target = str(model or "").strip().lower()
    if isinstance(ps_payload, dict):
        for item in ps_payload.get("models") or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or item.get("model") or "").strip().lower()
            if target and name and name != target and not name.startswith(target + ":"):
                continue
            ctx = item.get("context_length")
            if isinstance(ctx, int) and ctx >= 1024:
                return ctx

    if isinstance(show_payload, dict):
        params = str(show_payload.get("parameters") or "")
        m = re.search(r"num_ctx\s+(\d+)", params)
        if m:
            val = int(m.group(1))
            if val >= 1024:
                return val
        model_info = show_payload.get("model_info")
        if isinstance(model_info, dict):
            for k, v in model_info.items():
                if str(k).endswith(".context_length") and isinstance(v, int) and v >= 1024:
                    return v
    return None


def parse_lmstudio_context_window(models_payload: Any = None, model: str = "") -> Optional[int]:
    """Extract loaded or max context window from LM Studio /api/v0/models response."""
    target = str(model or "").strip().lower()
    if not isinstance(models_payload, dict):
        return None
    items = models_payload.get("data")
    if not isinstance(items, list):
        return None
    for item in items:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("id") or "").strip().lower()
        if target and mid != target:
            continue
        for key in ("loaded_context_length", "max_context_length", "context_length"):
            val = item.get(key)
            if isinstance(val, int) and val >= 1024:
                return val
    return None


def probe_local_context_window(
    provider: str,
    base_url: str,
    model: str,
    *,
    timeout: float = 1.5,
) -> Optional[int]:
    """Read-only probe of local Ollama or LM Studio context window. Never touches external hosts."""
    origin = _root_origin(base_url)
    model_name = str(model or "").strip()
    if not origin or not model_name or not _is_local_or_lan_host(origin):
        return None

    prov = str(provider or "").strip().lower()
    if prov not in {"ollama", "lmstudio"}:
        if ":11434" in origin:
            prov = "ollama"
        elif ":1234" in origin:
            prov = "lmstudio"
        else:
            return None

    cache_key = (f"{prov}:{origin}", model_name)
    now = time.monotonic()
    cached = _PROBE_CACHE.get(cache_key)
    if cached and (now - cached[0]) < _CACHE_TTL_SECONDS:
        return cached[1]

    detected: Optional[int] = None
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            if prov == "ollama":
                ps_data = None
                show_data = None
                try:
                    r_ps = client.get(f"{origin}/api/ps")
                    if r_ps.status_code == 200:
                        ps_data = r_ps.json()
                except Exception:
                    pass
                detected = parse_ollama_context_window(ps_payload=ps_data, model=model_name)
                if detected is None:
                    try:
                        r_show = client.post(f"{origin}/api/show", json={"name": model_name})
                        if r_show.status_code == 200:
                            show_data = r_show.json()
                    except Exception:
                        pass
                    detected = parse_ollama_context_window(show_payload=show_data, model=model_name)
            elif prov == "lmstudio":
                try:
                    r_lms = client.get(f"{origin}/api/v0/models")
                    if r_lms.status_code == 200:
                        detected = parse_lmstudio_context_window(r_lms.json(), model=model_name)
                except Exception:
                    pass
    except Exception:
        detected = None

    _PROBE_CACHE[cache_key] = (now, detected)
    return detected
