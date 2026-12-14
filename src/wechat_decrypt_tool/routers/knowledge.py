from __future__ import annotations

import asyncio
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from ..ai.messages import read_messages
from ..ai.providers import ProviderFailure
from ..ai.service import get_ai_service
from ..chat_helpers import _resolve_account_dir
from ..knowledge_store import (
    add_note_chunk,
    create_base,
    delete_answer,
    delete_base,
    delete_chunk,
    get_base,
    list_answers,
    list_bases,
    list_chunks,
    replace_chat_passages,
    save_answer,
    search_chunks,
    split_messages_into_passages,
    update_base,
)
from .ai import local_only

router = APIRouter(prefix="/api/knowledge", dependencies=[Depends(local_only)])


class CreateBaseRequest(BaseModel):
    account: Optional[str] = None
    name: str
    description: str = ""
    conversations: list[str] = []


class UpdateBaseRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    conversations: Optional[list[str]] = None


class AddNoteRequest(BaseModel):
    title: str = "手动笔记"
    content: str
    source_type: str = "note"
    username: str = ""
    anchor_id: str = ""


class SyncBaseRequest(BaseModel):
    max_per_conversation: int = 400


class AskBaseRequest(BaseModel):
    question: str
    top_k: int = 8
    profile_id: str = ""
    model_id: str = ""


@router.get("/bases", summary="获取本地知识库列表")
def api_list_knowledge_bases(account: Optional[str] = None):
    acc = _resolve_account_dir(account).name
    return {"status": "success", "account": acc, "bases": list_bases(acc)}


@router.post("/bases", summary="新建本地知识库")
def api_create_knowledge_base(req: CreateBaseRequest):
    acc = _resolve_account_dir(req.account).name
    try:
        base = create_base(acc, req.name, description=req.description, conversations=req.conversations)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"status": "success", "base": base}


@router.get("/bases/{base_id}", summary="获取单个本地知识库信息")
def api_get_knowledge_base(base_id: str):
    base = get_base(base_id)
    if base is None:
        raise HTTPException(404, "知识库不存在。")
    return {"status": "success", "base": base}


@router.patch("/bases/{base_id}", summary="更新本地知识库配置")
def api_update_knowledge_base(base_id: str, req: UpdateBaseRequest):
    updated = update_base(
        base_id,
        name=req.name,
        description=req.description,
        conversations=req.conversations,
    )
    if updated is None:
        raise HTTPException(404, "知识库不存在。")
    return {"status": "success", "base": updated}


@router.delete("/bases/{base_id}", summary="删除本地知识库及其全部片段与问答历史")
def api_delete_knowledge_base(base_id: str):
    ok = delete_base(base_id)
    if not ok:
        raise HTTPException(404, "知识库不存在。")
    return {"status": "success", "deleted": True}


def _sync_base_worker(base: dict[str, Any], max_per_conv: int) -> int:
    acc = base["account"]
    convs = list(base.get("conversations") or [])
    all_passages: list[dict[str, Any]] = []
    per_limit = max(50, min(1500, int(max_per_conv or 400)))
    for uname in convs:
        try:
            msgs = read_messages(acc, uname, start=None, end=None, count=per_limit)
        except Exception:
            msgs = []
        if not msgs:
            continue
        passages = split_messages_into_passages(msgs, username=uname)
        all_passages.extend(passages)
    return replace_chat_passages(base["id"], all_passages)


@router.post("/bases/{base_id}/sync", summary="同步关联会话最新消息并切分建索引")
async def api_sync_knowledge_base(base_id: str, req: SyncBaseRequest):
    base = get_base(base_id)
    if base is None:
        raise HTTPException(404, "知识库不存在。")
    if not base.get("conversations"):
        raise HTTPException(400, "请先在库配置中关联至少一个群聊或联系人。")
    synced_count = await asyncio.to_thread(_sync_base_worker, base, req.max_per_conversation)
    return {"status": "success", "syncedChunks": synced_count, "base": get_base(base_id)}


@router.get("/bases/{base_id}/chunks", summary="分页浏览知识库材料与片段")
def api_list_knowledge_chunks(
    base_id: str,
    limit: int = Query(60, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    if get_base(base_id) is None:
        raise HTTPException(404, "知识库不存在。")
    return {"status": "success", **list_chunks(base_id, limit=limit, offset=offset)}


@router.post("/bases/{base_id}/notes", summary="手动添加笔记或外部文本到知识库")
def api_add_knowledge_note(base_id: str, req: AddNoteRequest):
    if get_base(base_id) is None:
        raise HTTPException(404, "知识库不存在。")
    try:
        chunk = add_note_chunk(
            base_id,
            req.title,
            req.content,
            source_type=req.source_type or "note",
            username=req.username,
            anchor_id=req.anchor_id,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"status": "success", "chunk": chunk, "base": get_base(base_id)}


@router.delete("/chunks/{chunk_id}", summary="删除单条知识库片段")
def api_delete_knowledge_chunk(chunk_id: str):
    ok = delete_chunk(chunk_id)
    if not ok:
        raise HTTPException(404, "片段不存在。")
    return {"status": "success", "deleted": True}


@router.get("/bases/{base_id}/search", summary="知识库 FTS5 关键词召回测试")
def api_search_knowledge_base(
    base_id: str,
    q: str = Query(..., min_length=1),
    limit: int = Query(12, ge=1, le=50),
):
    if get_base(base_id) is None:
        raise HTTPException(404, "知识库不存在。")
    hits = search_chunks(base_id, q, limit=limit)
    return {"status": "success", "q": q, "total": len(hits), "hits": hits}


@router.get("/bases/{base_id}/answers", summary="获取知识库历史问答记录")
def api_list_knowledge_answers(base_id: str, limit: int = Query(30, ge=1, le=100)):
    if get_base(base_id) is None:
        raise HTTPException(404, "知识库不存在。")
    return {"status": "success", "answers": list_answers(base_id, limit=limit)}


@router.delete("/answers/{answer_id}", summary="删除单条知识库历史问答")
def api_delete_knowledge_answer(answer_id: str):
    ok = delete_answer(answer_id)
    if not ok:
        raise HTTPException(404, "问答记录不存在。")
    return {"status": "success", "deleted": True}


@router.post("/bases/{base_id}/ask", summary="基于本地知识库召回片段进行带出处 AI 问答")
async def api_ask_knowledge_base(base_id: str, req: AskBaseRequest):
    base = get_base(base_id)
    if base is None:
        raise HTTPException(404, "知识库不存在。")
    question = str(req.question or "").strip()
    if not question:
        raise HTTPException(400, "请输入问题。")

    top_k = max(1, min(16, int(req.top_k or 8)))
    hits = search_chunks(base_id, question, limit=top_k)
    if not hits:
        # Fallback to latest chunks when query is broad (e.g. "帮我总结这个库")
        recent = list_chunks(base_id, limit=min(6, top_k), offset=0)
        hits = recent.get("items") or []

    if not hits:
        raise HTTPException(400, "该知识库暂无可用片段，请先同步会话或添加笔记。")

    citations: list[dict[str, Any]] = []
    evidence_blocks: list[str] = []
    for i, h in enumerate(hits, start=1):
        citations.append(
            {
                "index": i,
                "chunkId": h["id"],
                "title": h.get("title") or "",
                "username": h.get("username") or "",
                "anchorId": h.get("anchorId") or "",
                "snippet": str(h.get("content") or "")[:300],
            }
        )
        evidence_blocks.append(f"〔来源{i}〕({h.get('title') or h.get('username') or '片段'})\n{h.get('content')}")

    prompt = (
        f"你是本地知识库「{base['name']}」的问答助手。请严格依据以下检索到的资料回答用户问题，"
        "在每个结论句末使用 〔来源1〕、〔来源2〕 标注出处；若资料中未提及，请明确说明「资料中未找到相关记录」，切勿编造。\n\n"
        f"用户问题：{question}\n\n"
        "<检索资料>\n" + "\n\n".join(evidence_blocks) + "\n</检索资料>"
    )

    ai_svc = get_ai_service()
    try:
        profile = ai_svc.models.resolve_turn(id=req.profile_id, model_id=req.model_id)
        client = ai_svc.models.client(profile)
    except ProviderFailure as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, f"请先在「设置 → AI 服务」配置可用模型：{exc}") from exc

    try:
        resp = await asyncio.to_thread(client.invoke, prompt)
        answer_text = str(getattr(resp, "content", resp) or "").strip()
    except Exception as exc:
        raise HTTPException(502, f"调用 AI 模型失败：{exc}") from exc

    record = save_answer(base_id, question, answer_text, citations)
    return {"status": "success", "answer": record}
