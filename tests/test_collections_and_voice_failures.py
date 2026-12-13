from __future__ import annotations

from pathlib import Path

from wechat_decrypt_tool.ai.app_effects import (
    EFFECT_LABELS,
    classify_route_effect,
    is_route_exposed,
    is_route_gated,
)
from wechat_decrypt_tool.conversation_collections import (
    add_collection_member,
    create_collection,
    delete_collection,
    list_collections,
    remove_collection_member,
)
from wechat_decrypt_tool.voice_transcription import (
    VoiceTranscriptionService,
    export_persisted_voice_failures_csv,
    list_persisted_voice_failures,
    record_voice_failure,
)


def test_conversation_collections_crud_and_cascade(tmp_path: Path) -> None:
    account_dir = tmp_path / "wxid_test"
    account_dir.mkdir(parents=True)

    assert list_collections(account_dir) == []

    col = create_collection(account_dir, "重要客户")
    assert col["name"] == "重要客户"
    assert col["memberCount"] == 0

    add_collection_member(account_dir, col["id"], "wxid_alice", "Alice")
    # Duplicate insert should be idempotent and keep memberCount == 1
    add_collection_member(account_dir, col["id"], "wxid_alice", "Alice Remark")
    add_collection_member(account_dir, col["id"], "12345@chatroom", "项目群")

    cols = list_collections(account_dir)
    assert len(cols) == 1
    assert cols[0]["memberCount"] == 2
    assert set(cols[0]["usernames"]) == {"wxid_alice", "12345@chatroom"}

    remove_collection_member(account_dir, col["id"], "wxid_alice")
    cols_after_remove = list_collections(account_dir)
    assert cols_after_remove[0]["memberCount"] == 1
    assert cols_after_remove[0]["usernames"] == ["12345@chatroom"]

    assert delete_collection(account_dir, col["id"]) is True
    assert delete_collection(account_dir, col["id"]) is False
    assert list_collections(account_dir) == []


def test_persisted_voice_failures_and_auto_clear_on_cache_write(tmp_path: Path) -> None:
    account_dir = tmp_path / "wxid_voice"
    account_dir.mkdir(parents=True)

    empty = list_persisted_voice_failures(account_dir)
    assert empty["total"] == 0
    assert empty["allTotal"] == 0

    record_voice_failure(
        account_dir,
        server_id=1001,
        code="voice_not_found",
        error="未找到本地语音文件",
        engine="faster_whisper",
    )
    record_voice_failure(
        account_dir,
        server_id=1002,
        code="decode_failed",
        error="SILK 音频解码失败",
        engine="faster_whisper",
    )

    listed = list_persisted_voice_failures(account_dir)
    assert listed["allTotal"] == 2
    assert listed["total"] == 2
    assert set(listed["serverIds"]) == {"1001", "1002"}

    csv_text = export_persisted_voice_failures_csv(account_dir)
    assert csv_text.startswith("\ufeff")
    assert "1001" in csv_text
    assert "1002" in csv_text

    # When transcription succeeds and writes cache, voice_failure for that server_id is auto-cleared
    svc = VoiceTranscriptionService()
    svc._write_cache(
        account_dir=account_dir,
        server_id=1001,
        source_hash="hash_1001",
        result={
            "text": "你好，这是一条语音",
            "language": "zh",
            "duration": 2.5,
        },
    )

    listed_after = list_persisted_voice_failures(account_dir)
    assert listed_after["allTotal"] == 1
    assert listed_after["serverIds"] == ["1002"]


def test_app_effects_route_classifier() -> None:
    assert "R" in EFFECT_LABELS and "DENIED" in EFFECT_LABELS

    assert classify_route_effect("GET", "/api/chat/sessions") == "R"
    assert is_route_exposed("GET", "/api/chat/sessions") is True
    assert is_route_gated("GET", "/api/chat/sessions") is False

    assert classify_route_effect("POST", "/api/chat/collections") == "L"
    assert is_route_exposed("POST", "/api/chat/collections") is True
    assert is_route_gated("POST", "/api/chat/collections") is False

    assert classify_route_effect("DELETE", "/api/chat/collections/col_123") == "L!"
    assert is_route_exposed("DELETE", "/api/chat/collections/col_123") is True
    assert is_route_gated("DELETE", "/api/chat/collections/col_123") is True

    # Denied security / destructive / external WeChat action routes
    for method, path in (
        ("POST", "/api/chat/actions/send-text"),
        ("GET", "/api/keys/extract"),
        ("POST", "/api/decrypt/start"),
        ("GET", "/api/chat/realtime/events"),
        ("POST", "/api/system/restart"),
    ):
        assert classify_route_effect(method, path) == "DENIED"
        assert is_route_exposed(method, path) is False


def test_api_app_imports_and_registers_new_routes() -> None:
    from wechat_decrypt_tool.api import app

    paths = {getattr(route, "path", "") for route in app.routes}
    assert "/api/chat/collections" in paths
    assert "/api/chat/media/voice/transcription/failures" in paths
