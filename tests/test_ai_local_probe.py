from __future__ import annotations

from wechat_decrypt_tool.ai.local_context_probe import (
    _is_local_or_lan_host,
    parse_lmstudio_context_window,
    parse_ollama_context_window,
    probe_local_context_window,
)


def test_local_host_guard() -> None:
    assert _is_local_or_lan_host("http://127.0.0.1:11434/v1") is True
    assert _is_local_or_lan_host("http://localhost:1234/v1") is True
    assert _is_local_or_lan_host("http://192.168.1.10:11434/v1") is True
    assert _is_local_or_lan_host("https://api.openai.com/v1") is False
    assert _is_local_or_lan_host("https://api.deepseek.com/v1") is False
    # External hosts must never be probed
    assert probe_local_context_window("ollama", "https://api.openai.com/v1", "gpt-4o") is None


def test_parse_ollama_context_window() -> None:
    ps = {"models": [{"name": "qwen2.5:14b", "context_length": 65536}]}
    assert parse_ollama_context_window(ps_payload=ps, model="qwen2.5:14b") == 65536

    show_param = {"parameters": "temperature 0.7\nnum_ctx 16384\n"}
    assert parse_ollama_context_window(show_payload=show_param, model="qwen2.5:14b") == 16384

    show_info = {"model_info": {"qwen2.context_length": 131072}}
    assert parse_ollama_context_window(show_payload=show_info, model="qwen2.5:14b") == 131072


def test_parse_lmstudio_context_window() -> None:
    payload = {
        "data": [
            {"id": "qwen2.5-7b-instruct", "loaded_context_length": 32768, "max_context_length": 131072},
            {"id": "llama-3.1-8b", "max_context_length": 65536},
        ]
    }
    assert parse_lmstudio_context_window(payload, model="qwen2.5-7b-instruct") == 32768
    assert parse_lmstudio_context_window(payload, model="llama-3.1-8b") == 65536
    assert parse_lmstudio_context_window(payload, model="missing-model") is None
