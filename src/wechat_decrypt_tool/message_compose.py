from __future__ import annotations

import re
from pathlib import Path
from typing import Any

MESSAGE_TYPES = {
    "text",
    "emoji",
    "link",
    "image",
    "video",
    "file",
    "multi",
    "mention",
    "quote",
}

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}
VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".wmv", ".m4v"}


def clean_file_path(value: Any) -> str:
    """Normalize one local path: trim whitespace and strip paired quotes."""
    s = str(value or "").strip()
    while len(s) >= 2 and s[0] == s[-1] and s[0] in {'"', "'"}:
        s = s[1:-1].strip()
    return s


def clean_file_paths(files: list[str] | None) -> list[str]:
    out: list[str] = []
    for f in files or []:
        s = clean_file_path(f)
        if s and s not in out:
            out.append(s)
    return out


def _clean_files(files: list[str] | None) -> list[str]:
    return clean_file_paths(files)


def compose_message(
    message_type: str = "text",
    text: str = "",
    files: list[str] | None = None,
    *,
    mention_names: list[str] | None = None,
    quoted_text: str = "",
    quoted_sender: str = "",
) -> dict[str, Any]:
    """Compose a validated send payload from a logical message type.

    All composed messages still travel through the unified gateway
    (clipboard / CF_HDROP + OCR title verify + local readback). This layer only
    validates and shapes text/files; it never bypasses safety guards.
    """
    mt = str(message_type or "text").strip().lower()
    if mt not in MESSAGE_TYPES:
        raise ValueError(f"不支持的消息类型：{message_type}")
    raw_text = str(text or "").strip()
    fl = _clean_files(files)
    note = ""

    if mt == "text":
        if not raw_text:
            raise ValueError("文字消息内容不能为空")
        out_text, out_files = raw_text, fl
    elif mt == "emoji":
        if not raw_text:
            raise ValueError("表情消息内容不能为空")
        out_text, out_files = raw_text, []
    elif mt == "link":
        if not re.search(r"https?://\S+", raw_text):
            raise ValueError("链接消息需要包含 http:// 或 https:// 开头的链接")
        out_text, out_files = raw_text, []
        note = "链接以文本形式发送（微信客户端会自动识别可点击链接）"
    elif mt == "image":
        if not fl:
            raise ValueError("图片消息至少需要一个图片文件路径")
        bad = [f for f in fl if Path(f).suffix.lower() not in IMAGE_EXTS]
        if bad:
            raise ValueError(f"图片消息仅支持图片文件：{Path(bad[0]).name}")
        out_text, out_files = raw_text, fl
    elif mt == "video":
        if not fl:
            raise ValueError("视频消息至少需要一个视频文件路径")
        bad = [f for f in fl if Path(f).suffix.lower() not in VIDEO_EXTS]
        if bad:
            raise ValueError(f"视频消息仅支持视频文件：{Path(bad[0]).name}")
        out_text, out_files = raw_text, fl
        note = "视频通过文件剪贴板发送；不同微信版本可能显示为视频或文件消息"
    elif mt == "file":
        if not fl:
            raise ValueError("文件消息至少需要一个文件路径")
        out_text, out_files = raw_text, fl
    elif mt == "multi":
        if not raw_text and not fl:
            raise ValueError("混合消息至少需要文字或附件之一")
        out_text, out_files = raw_text, fl
    elif mt == "mention":
        names = []
        for n in mention_names or []:
            s = str(n or "").strip().lstrip("@")
            if s and s not in names:
                names.append(s)
        if not names:
            raise ValueError("群聊 @ 消息需要至少一个被 @ 的昵称")
        prefix = " ".join(f"@{n}" for n in names)
        out_text = f"{prefix} {raw_text}".strip()
        out_files = fl
        note = "@ 以文本前缀形式发送（零 Hook 下不触发微信原生 @ 强提醒选择框）"
    else:  # quote
        qtxt = str(quoted_text or "").strip()
        if not qtxt:
            raise ValueError("引用回复需要提供被引用的原文片段")
        if not raw_text:
            raise ValueError("引用回复内容不能为空")
        who = str(quoted_sender or "对方").strip() or "对方"
        snippet = qtxt.replace("\n", " ")[:80]
        out_text = f"【引用 {who}：{snippet}】\n{raw_text}"
        out_files = fl
        note = "引用以文本格式呈现（零 Hook 下不模拟微信右键原生引用气泡）"

    return {
        "messageType": mt,
        "text": out_text,
        "files": out_files,
        "note": note,
        "composed": True,
    }


def action_capabilities() -> list[dict[str, Any]]:
    """Honest capability matrix under the zero-Hook / no-UIA / no-injection boundary."""
    return [
        {
            "id": "msg_text",
            "group": "消息",
            "label": "文字消息",
            "status": "supported",
            "detail": "剪贴板文本 + 顶栏 OCR 校验 + 本地实时库回读",
        },
        {
            "id": "msg_emoji",
            "group": "消息",
            "label": "表情消息（Emoji 文本）",
            "status": "supported",
            "detail": "Unicode Emoji / 颜文字以文本发送；收藏表情包原生气泡暂不支持",
        },
        {
            "id": "msg_link",
            "group": "消息",
            "label": "链接消息",
            "status": "supported",
            "detail": "发送含 http(s) 链接的文本，微信自动识别为可点击链接",
        },
        {
            "id": "msg_image",
            "group": "消息",
            "label": "图片消息",
            "status": "supported",
            "detail": "CF_HDROP 图片文件粘贴发送（支持多张分组发送）",
        },
        {
            "id": "msg_video",
            "group": "消息",
            "label": "视频消息",
            "status": "supported",
            "detail": "CF_HDROP 视频文件粘贴发送，显示为视频或文件取决于微信版本",
        },
        {
            "id": "msg_file",
            "group": "消息",
            "label": "文件消息",
            "status": "supported",
            "detail": "CF_HDROP 任意文件粘贴发送，支持多文件分组发送",
        },
        {
            "id": "msg_mention",
            "group": "消息",
            "label": "群聊 @ 文本",
            "status": "supported",
            "detail": "以 @昵称 文本前缀发送，不触发原生 @ 选择框强提醒",
        },
        {
            "id": "msg_quote",
            "group": "消息",
            "label": "引用回复（文本样式）",
            "status": "supported",
            "detail": "【引用 对方：原文】+ 回复内容，不模拟右键原生引用气泡",
        },
        {
            "id": "msg_native_quote_sticker",
            "group": "消息",
            "label": "原生引用气泡 / 收藏表情包 / 名片 / 位置 / 语音 / 撤回 / 拍一拍",
            "status": "not_supported_zero_hook",
            "detail": "微信 4.2.1.11 无 UIA 控件树，上述动作依赖右键菜单/协议/非剪贴板控件；零 Hook 边界下不自动化，避免误触与封号风险",
        },
        {
            "id": "friend_request_accept",
            "group": "联系人",
            "label": "扫描并同意好友请求",
            "status": "supported_page_guard",
            "detail": "OCR 识别当前「通讯录 → 新的朋友」页面的「接受/通过验证」按钮并点击；需先停留在该页面，默认需人工确认，支持开关轮询",
        },
        {
            "id": "contact_lookup",
            "group": "联系人",
            "label": "按手机号/微信号/备注/昵称找人",
            "status": "supported",
            "detail": "只读检索本地实时联系人库，并可一键填入直发目标",
        },
        {
            "id": "group_directory",
            "group": "群聊",
            "label": "群聊列表 / 群成员读取",
            "status": "supported",
            "detail": "只读读取本地实时群聊与群成员昵称，可复制成员名单或作为群触达目标",
        },
        {
            "id": "group_modify",
            "group": "群聊",
            "label": "改群名 / 群公告 / 拉人 / 踢人 / 退群 / 群二维码 / 群接龙 / 改备注",
            "status": "not_supported_zero_hook",
            "detail": "涉及多级右键菜单、群设置面板与不可逆操作，零 Hook 下缺少稳定定位与回读；暂不自动化，避免误操作真实群聊",
        },
        {
            "id": "friend_modify",
            "group": "联系人",
            "label": "添加/删除好友、改备注、微信原生标签管理",
            "status": "not_supported_zero_hook",
            "detail": "涉及多级弹窗与不可逆操作；本地私域双层标签与备注可在高仿微信侧管理，不直接改写微信原生数据",
        },
    ]
