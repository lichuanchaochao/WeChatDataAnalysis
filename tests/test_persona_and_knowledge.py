from __future__ import annotations

from pathlib import Path

from wechat_decrypt_tool.knowledge_store import (
    add_note_chunk,
    create_base,
    delete_answer,
    delete_base,
    delete_chunk,
    list_answers,
    list_bases,
    list_chunks,
    replace_chat_passages,
    save_answer,
    search_chunks,
    split_messages_into_passages,
)
from wechat_decrypt_tool.persona_store import (
    compute_zero_token_stats,
    create_or_get_subject,
    delete_fact,
    delete_subject,
    extract_json_object,
    get_subject_detail,
    list_subjects,
    replace_subject_facts,
    update_subject,
)


def test_persona_store_crud_and_zero_token_stats(tmp_path: Path) -> None:
    msgs = [
        {"is_self": True, "time": 1700000100, "text": "你好，下周二见"},
        {"is_self": False, "time": 1700000200, "text": "好的，到时候发报价单"},
        {"is_self": False, "time": 1700086500, "text": "我喜欢简洁直接的沟通"},
    ]
    stats = compute_zero_token_stats(msgs)
    assert stats["totalMessages"] == 3
    assert stats["selfMessages"] == 1
    assert stats["otherMessages"] == 2
    assert stats["activeDays"] >= 1

    subj = create_or_get_subject(
        "wxid_me",
        "wxid_client_a",
        display_name="张总",
        notes="大客户",
        stats=stats,
        root=tmp_path,
    )
    assert subj["displayName"] == "张总"
    assert len(list_subjects("wxid_me", root=tmp_path)) == 1

    replace_subject_facts(
        subj["id"],
        [
            {"aspect": "偏好", "content": "偏好直接看报价", "quote": "我喜欢简洁直接的沟通", "username": "wxid_client_a"},
        ],
        root=tmp_path,
    )
    updated = update_subject(subj["id"], card={"summary": "重要合作伙伴"}, analyzed=True, root=tmp_path)
    assert updated is not None
    assert updated["card"]["summary"] == "重要合作伙伴"
    assert len(updated["facts"]) == 1

    fact_id = updated["facts"][0]["id"]
    assert delete_fact(fact_id, root=tmp_path) is True
    detail = get_subject_detail(subj["id"], root=tmp_path)
    assert detail is not None and len(detail["facts"]) == 0

    assert delete_subject(subj["id"], root=tmp_path) is True
    assert list_subjects("wxid_me", root=tmp_path) == []

    assert extract_json_object('```json\n{"summary":"ok"}\n```') == {"summary": "ok"}


def test_knowledge_store_passages_fts_and_answers(tmp_path: Path) -> None:
    base = create_base("wxid_me", "项目A资料库", description="测试库", conversations=["room1@chatroom"], root=tmp_path)
    assert len(list_bases("wxid_me", root=tmp_path)) == 1

    msgs = [
        {"time": 1700000000 + i * 60, "sender": "张三" if i % 2 == 0 else "我", "text": f"第 {i} 条讨论：项目最终报价为 88000 元", "anchor": f"m:{i}"}
        for i in range(18)
    ]
    passages = split_messages_into_passages(msgs, username="room1@chatroom", conversation_title="项目A群")
    assert len(passages) >= 2

    inserted = replace_chat_passages(base["id"], passages, root=tmp_path)
    assert inserted == len(passages)

    note = add_note_chunk(base["id"], "交付节点备忘", "合同要求 12 月 30 日前完成验收交付。", root=tmp_path)
    assert list_chunks(base["id"], root=tmp_path)["total"] == inserted + 1

    hits_price = search_chunks(base["id"], "88000 报价", root=tmp_path)
    assert len(hits_price) >= 1
    assert any("88000" in h["content"] for h in hits_price)

    hits_note = search_chunks(base["id"], "验收交付", root=tmp_path)
    assert any(h["id"] == note["id"] for h in hits_note)

    ans = save_answer(base["id"], "报价是多少？", "最终报价为 88000 元 〔来源1〕。", [{"index": 1, "chunkId": hits_price[0]["id"]}], root=tmp_path)
    assert len(list_answers(base["id"], root=tmp_path)) == 1
    assert delete_answer(ans["id"], root=tmp_path) is True

    assert delete_chunk(note["id"], root=tmp_path) is True
    assert delete_base(base["id"], root=tmp_path) is True
    assert list_bases("wxid_me", root=tmp_path) == []


def test_persona_and_knowledge_routes_registered() -> None:
    from wechat_decrypt_tool.api import app

    paths = {getattr(route, "path", "") for route in app.routes}
    assert "/api/ai/persona/subjects" in paths
    assert "/api/ai/persona/subjects/{subject_id}/analyze" in paths
    assert "/api/knowledge/bases" in paths
    assert "/api/knowledge/bases/{base_id}/sync" in paths
    assert "/api/knowledge/bases/{base_id}/ask" in paths
