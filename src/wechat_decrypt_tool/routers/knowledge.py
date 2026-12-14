from __future__ import annotations

import asyncio
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from ..ai.recent_messages import read_recent_messages_list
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


class ExtractChampionPlaybookRequest(BaseModel):
    usernames: list[str]
    title: str = "销冠聊天记录提炼话术与异议处理"
    max_per_conversation: int = 120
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
            msgs = read_recent_messages_list(acc, uname, count=per_limit)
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


@router.post("/bases/{base_id}/extract-from-chats", summary="从真实聊天记录一键提炼销冠话术、异议处理与避坑指南并入库")
async def api_extract_champion_playbook(base_id: str, req: ExtractChampionPlaybookRequest):
    base = get_base(base_id)
    if base is None:
        raise HTTPException(404, "知识库不存在。")
    usernames = [str(u).strip() for u in (req.usernames or []) if str(u).strip()][:10]
    if not usernames:
        raise HTTPException(400, "请至少勾选 1 个聊天会话（建议同时包含成交客户与砍价/丢单客户）。")

    acc = base["account"]
    per_limit = max(30, min(200, int(req.max_per_conversation or 120)))

    def _collect() -> list[str]:
        blocks: list[str] = []
        for idx, uname in enumerate(usernames, start=1):
            try:
                msgs = read_recent_messages_list(acc, uname, count=per_limit)
            except Exception:
                msgs = []
            lines = []
            for m in msgs[-80:]:
                txt = str(m.get("text") or "").strip()
                if not txt:
                    continue
                who = "我(销售)" if m.get("is_self") else "客户"
                lines.append(f"{who}: {txt[:200]}")
            if lines:
                blocks.append(f"=== 会话样本 {idx} ({uname}) ===\n" + "\n".join(lines))
        return blocks

    sample_blocks = await asyncio.to_thread(_collect)
    if not sample_blocks:
        raise HTTPException(400, "所选会话中未提取到可分析的文本消息。")

    prompt = (
        "你是私域销冠复刻教练。请分析下方真实的微信聊天记录样本，提炼出一份可直接放进企业知识库的实战《销冠话术与避坑手册》（Markdown 格式），必须包含 4 个板块：\n"
        "1. **高频客户问题与标准回答（先问后报原则）**\n"
        "2. **核心异议与砍价应对（嫌贵、比价、我考虑考虑的滑梯推进话术）**\n"
        "3. **高转化销冠沟通习惯（短句节奏、破冰方式、约下一次动作）**\n"
        "4. **丢单/踩坑警示与红线（哪些说法会把客户聊跑、哪些情况必须转人工）**\n"
        "严禁编造样本中不存在的产品参数或虚假承诺，不确定的数字用 `[待填:价格]` 占位。\n\n"
        + "\n\n".join(sample_blocks)[:24000]
    )

    ai_svc = get_ai_service()
    try:
        profile = ai_svc.models.resolve_turn(id=req.profile_id, model_id=req.model_id)
        client = ai_svc.models.client(profile)
        resp = await asyncio.to_thread(client.invoke, prompt)
        playbook_md = str(getattr(resp, "content", resp) or "").strip()
    except ProviderFailure as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, f"提炼销冠话术失败，请先在「设置 → AI 服务」配置可用模型：{exc}") from exc

    if not playbook_md:
        raise HTTPException(502, "模型未返回有效内容。")

    title = str(req.title or "销冠聊天记录提炼话术与异议处理").strip()
    chunk = add_note_chunk(
        base_id,
        title,
        playbook_md,
        source_type="champion_playbook",
        username=",".join(usernames[:3]),
    )
    return {"status": "success", "chunk": chunk, "base": get_base(base_id)}
