"""Unified anti-revoke message feed service.

Scans encrypted WeChat message shards (via native_core_realtime / SQLCipher WAL
reader) to aggregate:
1. Intercepted revoke attempts (`local_type=10000`, `对方尝试撤回此消息`) paired
   with their restored original message rows via shared `server_id` (falling back
   to `sort_seq - 1` when `server_id == 0`).
2. Historical un-intercepted revoke notices (`local_type=10000`, `撤回了一条消息`
   / `<revokemsg>`) so users can optionally inspect pre-installation history.

Supports both fast single-conversation lookups (querying only 1 `Msg_<md5>` table)
and full cross-conversation overviews with batched `UNION ALL` scans and DB/WAL
file-signature caching.
"""

from __future__ import annotations

import hashlib
import html
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote

from .anti_revoke_service import _is_valid_chat_session, _resolve_account_info
from .chat_helpers import (
    _decode_message_content,
    _extract_md5_from_blob,
    _extract_md5_from_packed_info,
    _extract_sender_from_group_xml,
    _extract_xml_attr,
    _extract_xml_tag_text,
    _infer_message_brief_by_local_type,
    _parse_app_message,
    _parse_location_message,
    _parse_quote_message,
    _split_group_sender_prefix,
    _strip_cdata,
)
from .logging_config import get_logger
from .native_core_realtime import (
    close_account,
    exec_query,
    get_avatar_urls,
    get_display_names,
    get_group_nicknames,
    open_account,
)

logger = get_logger(__name__)

_SKIP_DB_NAMES = {
    "message_fts.db",
    "message_resource.db",
}
_BATCH_UNION_SIZE = 40
_FEED_CACHE_SCHEMA_VERSION = 2
_CACHE_LOCK = threading.RLock()
# key: account -> (signature_tuple, cached_at_monotonic, items_list)
_GLOBAL_FEED_CACHE: Dict[str, Tuple[Tuple[Tuple[str, int, int], ...], float, List[Dict[str, Any]]]] = {}
_CACHE_MAX_AGE_SECONDS = 120.0

_NOTICE_SENDER_RE = re.compile(r'^[“"「](.+?)[”"」]\s*撤回了一条消息')


def _iter_target_message_dbs(db_storage_dir: Path) -> List[Path]:
    msg_dir = db_storage_dir / "message"
    if not msg_dir.is_dir():
        return []
    out: List[Path] = []
    for p in sorted(msg_dir.glob("*.db"), key=lambda x: x.name.lower()):
        lower = p.name.lower()
        if lower in _SKIP_DB_NAMES:
            continue
        if lower.startswith(("media_", "biz_message_", "weclaw")):
            continue
        if not lower.startswith("message"):
            continue
        out.append(p)
    return out


def _compute_db_signature(db_files: Iterable[Path]) -> Tuple[Tuple[str, int, int], ...]:
    sig: List[Tuple[str, int, int]] = [("__schema__", _FEED_CACHE_SCHEMA_VERSION, 0)]
    for p in db_files:
        for candidate in (p, Path(f"{p}-wal")):
            try:
                st = candidate.stat()
                sig.append((candidate.name, int(st.st_mtime_ns), int(st.st_size)))
            except OSError:
                continue
    return tuple(sig)


def _format_time_text(ts: int) -> str:
    if not ts or ts <= 0:
        return ""
    try:
        return datetime.fromtimestamp(int(ts)).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return ""


def _clean_revoke_notice_text(raw_text: str) -> str:
    text = str(raw_text or "").strip()
    if not text:
        return ""
    if "<revokemsg" in text.lower() or "<replacemsg" in text.lower():
        repl = _strip_cdata(_extract_xml_tag_text(text, "replacemsg")).strip()
        if repl:
            return repl
    # Strip any residual XML tags for system text
    if text.startswith("<") and text.endswith(">"):
        plain = re.sub(r"<[^>]+>", "", text).strip()
        if plain:
            return plain
    return text


def _is_revoke_notice_text(text: str) -> Tuple[bool, str]:
    """Return (is_revoke, kind) where kind is 'intercepted' | 'notice_only' | ''."""
    t = str(text or "").strip()
    if not t:
        return False, ""
    if "尝试撤回" in t:
        return True, "intercepted"
    lower = t.lower()
    if "撤回了一条消息" in t or "撤回了" in t or "<revokemsg" in lower:
        return True, "notice_only"
    return False, ""


def _extract_notice_actor_name(notice_text: str) -> str:
    t = str(notice_text or "").strip()
    if not t:
        return ""
    m = _NOTICE_SENDER_RE.match(t)
    if m:
        return m.group(1).strip()
    if t.startswith("你撤回了"):
        return "我"
    return ""


def _normalize_xml_url_text(raw: Any) -> str:
    return html.unescape(str(raw or "")).strip()


def _is_hex_md5(value: Any) -> bool:
    s = str(value or "").strip().lower()
    return len(s) == 32 and all(c in "0123456789abcdef" for c in s)


def _lookup_resource_md5_by_sids(
    db_files: List[Path],
    query_fn: Callable[[Path, str], List[Dict[str, Any]]],
    server_ids: Iterable[int],
) -> Dict[int, str]:
    """Best-effort batch lookup of WeChat 4.x on-disk resource MD5s from message_resource.db."""
    sids = sorted({int(s) for s in server_ids if int(s or 0) > 0})
    if not sids or not db_files:
        return {}
    res_db = db_files[0].parent / "message_resource.db"
    if not res_db.is_file():
        return {}
    out: Dict[int, str] = {}
    for i in range(0, len(sids), 200):
        chunk = sids[i : i + 200]
        in_sql = ",".join(str(x) for x in chunk)
        try:
            rows = query_fn(
                res_db,
                f"SELECT message_svr_id, packed_info FROM MessageResourceInfo "
                f"WHERE message_svr_id IN ({in_sql})",
            )
        except Exception:
            break
        for r in rows or []:
            try:
                sid = int(r.get("message_svr_id") or 0)
            except Exception:
                sid = 0
            if sid <= 0 or sid in out:
                continue
            md5 = str(_extract_md5_from_packed_info(r.get("packed_info")) or "").strip().lower()
            if _is_hex_md5(md5):
                out[sid] = md5
    return out


def _parse_original_message(
    row: Dict[str, Any],
    *,
    account: str,
    session_username: str,
    is_chatroom: bool,
    rowid_to_username: Dict[int, str],
    self_rowid: Optional[int],
    native_wxid: str,
    base_url: str = "",
    resource_md5: str = "",
) -> Dict[str, Any]:
    """Parse a restored original message row into structured preview fields."""
    local_type = int(row.get("local_type") or 0)
    local_id = int(row.get("local_id") or 0)
    server_id = int(row.get("server_id") or 0)
    create_time = int(row.get("create_time") or 0)
    real_sender_id = int(row.get("real_sender_id") or 0)

    decoded = _decode_message_content(row.get("compress_content"), row.get("message_content"))
    sender_from_rowid = str(rowid_to_username.get(real_sender_id) or "").strip()
    sender_username = sender_from_rowid
    body = decoded

    if is_chatroom:
        prefix_sender, stripped = _split_group_sender_prefix(
            decoded,
            known_sender_username=sender_from_rowid,
        )
        if prefix_sender:
            sender_username = prefix_sender
            body = stripped
        elif not sender_username and body:
            xml_sender = _extract_sender_from_group_xml(body)
            if xml_sender:
                sender_username = xml_sender
    else:
        if self_rowid is not None and real_sender_id == self_rowid:
            sender_username = native_wxid or sender_username
        elif not sender_username or sender_username == session_username:
            sender_username = session_username

    is_self = bool(
        (self_rowid is not None and real_sender_id == self_rowid)
        or (native_wxid and sender_username == native_wxid)
    )

    msg_type = "other"
    type_label = "消息"
    content_text = ""
    extra_meta: Dict[str, Any] = {}
    image_url = ""
    video_thumb_url = ""
    video_url = ""
    emoji_url = ""
    prefix = base_url.rstrip("/") if base_url else ""
    res_md5_clean = str(resource_md5 or "").strip().lower() if _is_hex_md5(resource_md5) else ""

    if local_type == 1:
        msg_type = "text"
        type_label = "文本"
        content_text = body.strip()
    elif local_type == 3:
        msg_type = "image"
        type_label = "图片"
        content_text = "[图片]"
        packed_md5 = str(_extract_md5_from_packed_info(row.get("packed_info_data")) or "").strip().lower()
        if not _is_hex_md5(packed_md5):
            packed_md5 = res_md5_clean
        xml_md5 = (_extract_xml_attr(body, "md5") or _extract_xml_tag_text(body, "md5")).strip().lower()
        if not _is_hex_md5(xml_md5):
            xml_md5 = ""
            for attr_key in (
                "cdnthumbmd5",
                "cdnthumd5",
                "cdnmidimgmd5",
                "cdnbigimgmd5",
                "hdmd5",
                "hevc_mid_md5",
                "hevc_md5",
                "imgmd5",
                "filemd5",
            ):
                cand = (_extract_xml_attr(body, attr_key) or _extract_xml_tag_text(body, attr_key)).strip().lower()
                if _is_hex_md5(cand):
                    xml_md5 = cand
                    break
        blob_md5 = str(_extract_md5_from_blob(row.get("message_content")) or "").strip().lower()
        if not _is_hex_md5(blob_md5):
            blob_md5 = ""
        # Prefer WeChat 4.x packed_info / message_resource MD5 (matches on-disk *_t.dat / *.dat basename),
        # while passing XML md5 as alt_md5 fallback so both live attach files and legacy caches hit.
        md5 = packed_md5 or xml_md5 or blob_md5
        alt_md5 = xml_md5 if (packed_md5 and xml_md5 and packed_md5 != xml_md5) else ""
        cdn_url_or_id = _normalize_xml_url_text(
            _extract_xml_attr(body, "cdnthumburl")
            or _extract_xml_attr(body, "cdnthumurl")
            or _extract_xml_attr(body, "cdnmidimgurl")
            or _extract_xml_attr(body, "cdnbigimgurl")
            or _extract_xml_tag_text(body, "cdnthumburl")
            or _extract_xml_tag_text(body, "cdnmidimgurl")
            or _extract_xml_tag_text(body, "cdnbigimgurl")
        )
        cdn_http = cdn_url_or_id if cdn_url_or_id.lower().startswith(("http://", "https://")) else ""
        local_fid = f"{local_id}_{create_time}" if (local_id > 0 and create_time > 0) else ""
        file_id_param = local_fid or ("" if cdn_http else cdn_url_or_id)

        parts = [f"account={quote(account)}", f"username={quote(session_username)}"]
        if md5:
            parts.append(f"md5={quote(md5)}")
            extra_meta["md5"] = md5
        if alt_md5:
            parts.append(f"alt_md5={quote(alt_md5)}")
            extra_meta["xmlMd5"] = alt_md5
        if file_id_param:
            parts.append(f"file_id={quote(file_id_param)}")
            extra_meta["fileId"] = file_id_param
        if server_id > 0:
            parts.append(f"server_id={server_id}")
        if md5 or file_id_param or server_id > 0:
            image_url = f"{prefix}/api/chat/media/image?" + "&".join(parts)
        elif cdn_http:
            image_url = cdn_http
    elif local_type == 34:
        msg_type = "voice"
        type_label = "语音"
        dur_ms = _extract_xml_attr(body, "voicelength")
        sec = 0
        try:
            sec = max(1, round(int(dur_ms) / 1000)) if dur_ms else 0
        except Exception:
            sec = 0
        content_text = f"[语音 {sec}″]" if sec else "[语音]"
    elif local_type in (43, 62):
        msg_type = "video"
        type_label = "视频"
        play_len_raw = _extract_xml_attr(body, "playlength") or _extract_xml_tag_text(body, "playlength")
        dur_sec = 0
        try:
            dur_sec = max(0, int(str(play_len_raw or "").strip()))
        except Exception:
            dur_sec = 0
        content_text = f"[视频 {dur_sec}″]" if dur_sec > 0 else "[视频]"
        if dur_sec > 0:
            extra_meta["duration"] = dur_sec

        packed_vid = str(_extract_md5_from_packed_info(row.get("packed_info_data")) or "").strip().lower()
        if not _is_hex_md5(packed_vid):
            packed_vid = res_md5_clean
        xml_vid_md5 = (_extract_xml_attr(body, "md5") or _extract_xml_tag_text(body, "md5")).strip().lower()
        if not _is_hex_md5(xml_vid_md5):
            xml_vid_md5 = ""
        xml_thumb_md5 = (
            _extract_xml_attr(body, "cdnthumbmd5") or _extract_xml_tag_text(body, "cdnthumbmd5")
        ).strip().lower()
        if not _is_hex_md5(xml_thumb_md5):
            xml_thumb_md5 = ""

        vid_md5 = packed_vid or xml_vid_md5 or xml_thumb_md5
        thumb_md5 = packed_vid or xml_thumb_md5 or xml_vid_md5
        alt_vid_md5 = xml_vid_md5 if (packed_vid and xml_vid_md5 and packed_vid != xml_vid_md5) else ""
        alt_thumb_cand = xml_thumb_md5 or xml_vid_md5
        alt_thumb_md5 = alt_thumb_cand if (packed_vid and alt_thumb_cand and packed_vid != alt_thumb_cand) else ""

        cdn_thumb_or_id = _normalize_xml_url_text(
            _extract_xml_attr(body, "cdnthumburl") or _extract_xml_tag_text(body, "cdnthumburl")
        )
        cdn_video_or_id = _normalize_xml_url_text(
            _extract_xml_attr(body, "cdnvideourl") or _extract_xml_tag_text(body, "cdnvideourl")
        )
        local_fid = f"{local_id}_{create_time}" if (local_id > 0 and create_time > 0) else ""
        thumb_http = cdn_thumb_or_id if cdn_thumb_or_id.lower().startswith(("http://", "https://")) else ""
        video_http = cdn_video_or_id if cdn_video_or_id.lower().startswith(("http://", "https://")) else ""
        thumb_fid = ("" if thumb_http else cdn_thumb_or_id) or local_fid
        video_fid = ("" if video_http else cdn_video_or_id) or local_fid

        if vid_md5:
            extra_meta["videoMd5"] = vid_md5
        if thumb_md5:
            extra_meta["videoThumbMd5"] = thumb_md5
        if local_fid:
            extra_meta["fileId"] = local_fid
        elif video_fid:
            extra_meta["fileId"] = video_fid

        if thumb_http:
            video_thumb_url = thumb_http
        elif thumb_md5 or thumb_fid:
            tparts = [f"account={quote(account)}", f"username={quote(session_username)}"]
            if thumb_md5:
                tparts.append(f"md5={quote(thumb_md5)}")
            if alt_thumb_md5:
                tparts.append(f"alt_md5={quote(alt_thumb_md5)}")
            if thumb_fid:
                tparts.append(f"file_id={quote(thumb_fid)}")
            if server_id > 0:
                tparts.append(f"server_id={server_id}")
            video_thumb_url = f"{prefix}/api/chat/media/video_thumb?" + "&".join(tparts)

        if video_http:
            video_url = video_http
        elif vid_md5 or video_fid:
            vparts = [f"account={quote(account)}", f"username={quote(session_username)}"]
            if vid_md5:
                vparts.append(f"md5={quote(vid_md5)}")
            if alt_vid_md5:
                vparts.append(f"alt_md5={quote(alt_vid_md5)}")
            if video_fid:
                vparts.append(f"file_id={quote(video_fid)}")
            if server_id > 0:
                vparts.append(f"server_id={server_id}")
            video_url = f"{prefix}/api/chat/media/video?" + "&".join(vparts)
    elif local_type == 47:
        msg_type = "emoji"
        type_label = "表情"
        content_text = "[动画表情]"
        em_md5 = (
            _extract_xml_attr(body, "md5")
            or _extract_xml_tag_text(body, "md5")
            or str(_extract_md5_from_packed_info(row.get("packed_info_data")) or "")
            or res_md5_clean
        ).strip().lower()
        if not _is_hex_md5(em_md5):
            em_md5 = ""
        cdn_emoji = _normalize_xml_url_text(
            _extract_xml_attr(body, "cdnurl")
            or _extract_xml_tag_text(body, "cdn_url")
            or _extract_xml_tag_text(body, "cdnurl")
        )
        aes_key = (_extract_xml_attr(body, "aeskey") or _extract_xml_tag_text(body, "aeskey")).strip()
        if em_md5:
            extra_meta["emojiMd5"] = em_md5
            eparts = [
                f"account={quote(account)}",
                f"username={quote(session_username)}",
                f"md5={quote(em_md5)}",
            ]
            if cdn_emoji.lower().startswith(("http://", "https://")):
                eparts.append(f"emoji_url={quote(cdn_emoji)}")
            if aes_key:
                eparts.append(f"aes_key={quote(aes_key)}")
            emoji_url = f"{prefix}/api/chat/media/emoji?" + "&".join(eparts)
        elif cdn_emoji.lower().startswith(("http://", "https://")):
            emoji_url = cdn_emoji
    elif local_type == 42:
        msg_type = "card"
        type_label = "名片"
        nick = _extract_xml_attr(body, "nickname")
        content_text = f"[名片] {nick}" if nick else "[名片]"
    elif local_type == 48:
        msg_type = "location"
        type_label = "位置"
        loc = _parse_location_message(body)
        label = str(loc.get("poiname") or loc.get("label") or "").strip()
        content_text = f"[位置] {label}" if label else "[位置]"
    elif local_type in (49, 244813135921) or (local_type & 0xFFFFFFFF) == 49:
        app_info = _parse_app_message(body) if body else {}
        render_type = str(app_info.get("renderType") or "")
        title = str(app_info.get("title") or app_info.get("content") or "").strip()
        if render_type == "quote":
            msg_type = "quote"
            type_label = "引用"
            q_text = str(app_info.get("content") or _parse_quote_message(body) or title).strip()
            q_ref = str(app_info.get("quoteContent") or "").strip()
            content_text = q_text or "[引用消息]"
            if q_ref:
                extra_meta["quoteContent"] = q_ref[:200]
        elif render_type == "file":
            msg_type = "file"
            type_label = "文件"
            content_text = f"[文件] {title}" if title else "[文件]"
            if title:
                extra_meta["fileName"] = title
            f_md5 = str(
                app_info.get("fileMd5")
                or _extract_xml_tag_text(body, "md5")
                or _extract_xml_attr(body, "md5")
                or _extract_md5_from_packed_info(row.get("packed_info_data"))
                or ""
            ).strip()
            if f_md5:
                extra_meta["fileMd5"] = f_md5
            if app_info.get("fileSize"):
                extra_meta["fileSize"] = app_info["fileSize"]
        elif render_type == "link":
            msg_type = "link"
            type_label = "链接"
            content_text = f"[链接] {title}" if title else "[链接]"
            if app_info.get("url"):
                extra_meta["url"] = str(app_info["url"])
        elif render_type == "chatHistory":
            msg_type = "chat_history"
            type_label = "聊天记录"
            content_text = f"[聊天记录] {title}" if title else "[聊天记录]"
        else:
            msg_type = render_type or "app"
            type_label = "卡片"
            content_text = title or _infer_message_brief_by_local_type(local_type) or "[消息]"
    else:
        brief = _infer_message_brief_by_local_type(local_type)
        content_text = brief or (body.strip()[:240] if body and not body.lstrip().startswith("<") else "[消息]")

    return {
        "localId": local_id,
        "serverId": server_id,
        "localType": local_type,
        "createTime": create_time,
        "createTimeText": _format_time_text(create_time),
        "senderUsername": sender_username,
        "isSelf": is_self,
        "messageType": msg_type,
        "messageTypeLabel": type_label,
        "contentText": content_text,
        "imageUrl": image_url,
        "videoThumbUrl": video_thumb_url,
        "videoUrl": video_url,
        "emojiUrl": emoji_url,
        "meta": extra_meta,
    }


def _scan_message_dbs(
    *,
    account: str,
    native_wxid: str,
    db_files: List[Path],
    query_fn: Callable[[Path, str], List[Dict[str, Any]]],
    target_username: str = "",
    base_url: str = "",
) -> List[Dict[str, Any]]:
    """Core scanner working over any SQL query callback (realtime handle or local sqlite)."""
    target_u = str(target_username or "").strip()
    target_tbl_name = f"Msg_{hashlib.md5(target_u.encode('utf-8')).hexdigest()}" if target_u else ""

    records: List[Dict[str, Any]] = []

    for db_path in db_files:
        # 1. Load Name2Id mapping for this shard
        rowid_to_username: Dict[int, str] = {}
        tbl_to_username: Dict[str, str] = {}
        self_rowid: Optional[int] = None
        try:
            n2i_rows = query_fn(db_path, "SELECT rowid, user_name FROM Name2Id")
            for r in n2i_rows or []:
                uname = str(r.get("user_name") or "").strip()
                rid_raw = r.get("rowid")
                if not uname:
                    continue
                try:
                    rid = int(rid_raw)
                except Exception:
                    rid = 0
                if rid > 0:
                    rowid_to_username[rid] = uname
                    if native_wxid and uname == native_wxid:
                        self_rowid = rid
                tbl_key = f"Msg_{hashlib.md5(uname.encode('utf-8')).hexdigest()}".lower()
                tbl_to_username[tbl_key] = uname
        except Exception as exc:
            logger.debug(f"anti_revoke_feed: Name2Id load skipped for {db_path.name}: {exc}")

        if target_u:
            tbl_to_username[target_tbl_name.lower()] = target_u

        # 2. Discover candidate Msg_* tables in this shard
        try:
            tbl_rows = query_fn(
                db_path,
                "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'Msg_%'",
            )
        except Exception as exc:
            logger.debug(f"anti_revoke_feed: table list failed for {db_path.name}: {exc}")
            continue

        candidate_tables: List[Tuple[str, str]] = []
        for tr in tbl_rows or []:
            tname = str(tr.get("name") or "").strip()
            if not tname:
                continue
            if target_tbl_name:
                if tname.lower() != target_tbl_name.lower():
                    continue
                candidate_tables.append((tname, target_u))
                break
            uname = tbl_to_username.get(tname.lower(), "")
            if uname and not _is_valid_chat_session(uname):
                continue
            candidate_tables.append((tname, uname))

        if not candidate_tables:
            continue

        # 3. Batched UNION ALL scan for local_type = 10000 revoke notices
        shard_notices: List[Dict[str, Any]] = []
        for idx in range(0, len(candidate_tables), _BATCH_UNION_SIZE):
            chunk = candidate_tables[idx : idx + _BATCH_UNION_SIZE]
            union_parts = []
            for tname, _uname in chunk:
                safe_t = tname.replace('"', '""')
                lit_t = tname.replace("'", "''")
                union_parts.append(
                    f"SELECT '{lit_t}' AS _tbl, local_id, server_id, sort_seq, create_time, "
                    f"real_sender_id, message_content, compress_content "
                    f'FROM "{safe_t}" '
                    f"WHERE local_type = 10000 AND ("
                    f"CAST(message_content AS TEXT) LIKE '%尝试撤回%' OR "
                    f"CAST(message_content AS TEXT) LIKE '%撤回了%' OR "
                    f"CAST(message_content AS TEXT) LIKE '%revokemsg%')"
                )
            sql = " UNION ALL ".join(union_parts)
            try:
                rows = query_fn(db_path, sql)
            except Exception:
                # Fallback per-table if a single table in chunk has unusual schema
                rows = []
                for part in union_parts:
                    try:
                        rows.extend(query_fn(db_path, part))
                    except Exception:
                        continue
            shard_notices.extend(rows or [])

        if not shard_notices:
            continue

        # 4. Classify notices & group intercepted rows by table to batch-fetch originals
        classified_notices: List[Tuple[str, str, Dict[str, Any], str, str]] = []
        orig_need_by_tbl: Dict[str, Dict[str, set]] = {}

        for nr in shard_notices:
            tname = str(nr.get("_tbl") or "").strip()
            decoded_notice = _decode_message_content(nr.get("compress_content"), nr.get("message_content"))
            clean_notice = _clean_revoke_notice_text(decoded_notice)
            is_rev, kind = _is_revoke_notice_text(clean_notice or decoded_notice)
            if not is_rev:
                continue
            session_u = tbl_to_username.get(tname.lower(), "") or target_u
            if session_u and not _is_valid_chat_session(session_u):
                continue
            classified_notices.append((tname, session_u, nr, kind, clean_notice))
            if kind == "intercepted":
                bucket = orig_need_by_tbl.setdefault(tname, {"server_ids": set(), "sort_seqs": set()})
                sid = int(nr.get("server_id") or 0)
                sseq = int(nr.get("sort_seq") or 0)
                if sid > 0:
                    bucket["server_ids"].add(sid)
                if sseq > 0:
                    bucket["sort_seqs"].add(sseq - 1)

        # 5. Batch-fetch original messages for intercepted notices per table
        orig_by_tbl_sid: Dict[Tuple[str, int], Dict[str, Any]] = {}
        orig_by_tbl_seq: Dict[Tuple[str, int], Dict[str, Any]] = {}

        for tname, needs in orig_need_by_tbl.items():
            safe_t = tname.replace('"', '""')
            sids = sorted(needs["server_ids"])
            for i in range(0, len(sids), 200):
                batch_sids = sids[i : i + 200]
                in_clause = ",".join(str(x) for x in batch_sids)
                try:
                    orows = query_fn(
                        db_path,
                        f"SELECT local_id, server_id, local_type, sort_seq, create_time, "
                        f"real_sender_id, message_content, compress_content, packed_info_data "
                        f'FROM "{safe_t}" '
                        f"WHERE local_type != 10000 AND server_id IN ({in_clause})",
                    )
                    for o in orows or []:
                        osid = int(o.get("server_id") or 0)
                        if osid > 0:
                            orig_by_tbl_sid[(tname, osid)] = o
                except Exception as exc:
                    logger.debug(f"anti_revoke_feed: original batch lookup failed on {tname}: {exc}")

            # Fallback for rows whose server_id was 0 or not matched by server_id
            missing_seqs = sorted(
                seq
                for seq in needs["sort_seqs"]
                if not any(
                    (tname, int(nr.get("server_id") or 0)) in orig_by_tbl_sid
                    for _t, _u, nr, _k, _cn in classified_notices
                    if _t == tname and _k == "intercepted" and int(nr.get("sort_seq") or 0) - 1 == seq
                )
            )
            for i in range(0, len(missing_seqs), 200):
                batch_seqs = missing_seqs[i : i + 200]
                in_clause = ",".join(str(x) for x in batch_seqs)
                try:
                    orows = query_fn(
                        db_path,
                        f"SELECT local_id, server_id, local_type, sort_seq, create_time, "
                        f"real_sender_id, message_content, compress_content, packed_info_data "
                        f'FROM "{safe_t}" '
                        f"WHERE local_type != 10000 AND sort_seq IN ({in_clause})",
                    )
                    for o in orows or []:
                        oseq = int(o.get("sort_seq") or 0)
                        if oseq > 0:
                            orig_by_tbl_seq[(tname, oseq)] = o
                except Exception:
                    pass

        # 5b. Batch lookup message_resource.db MD5s for intercepted media rows missing packed_info_data
        media_sids_needing_res: List[int] = []
        for o in [*orig_by_tbl_sid.values(), *orig_by_tbl_seq.values()]:
            ltype = int(o.get("local_type") or 0)
            osid = int(o.get("server_id") or 0)
            if ltype in (3, 43, 47, 62) and osid > 0:
                if not _is_hex_md5(_extract_md5_from_packed_info(o.get("packed_info_data"))):
                    media_sids_needing_res.append(osid)
        resource_md5_by_sid = _lookup_resource_md5_by_sids(db_files, query_fn, media_sids_needing_res)

        # 6. Assemble normalized records
        db_stem = db_path.stem
        for tname, session_u, nr, kind, clean_notice in classified_notices:
            notice_lid = int(nr.get("local_id") or 0)
            notice_sid = int(nr.get("server_id") or 0)
            notice_seq = int(nr.get("sort_seq") or 0)
            revoke_time = int(nr.get("create_time") or 0)
            is_chatroom = session_u.endswith("@chatroom")

            orig_row = None
            if kind == "intercepted":
                if notice_sid > 0:
                    orig_row = orig_by_tbl_sid.get((tname, notice_sid))
                if orig_row is None and notice_seq > 0:
                    orig_row = orig_by_tbl_seq.get((tname, notice_seq - 1))

            if orig_row is not None:
                orig_sid = int(orig_row.get("server_id") or 0)
                parsed = _parse_original_message(
                    orig_row,
                    account=account,
                    session_username=session_u,
                    is_chatroom=is_chatroom,
                    rowid_to_username=rowid_to_username,
                    self_rowid=self_rowid,
                    native_wxid=native_wxid,
                    base_url=base_url,
                    resource_md5=resource_md5_by_sid.get(orig_sid, ""),
                )
                anchor_lid = parsed["localId"] or notice_lid
                records.append({
                    "id": f"{db_stem}:{tname}:{notice_lid}",
                    "anchorId": f"{db_stem}:{tname}:{anchor_lid}",
                    "dbStem": db_stem,
                    "tableName": tname,
                    "status": "intercepted",
                    "statusLabel": "防撤回拦截",
                    "hasOriginal": True,
                    "sessionUsername": session_u,
                    "isChatroom": is_chatroom,
                    "revokeTime": revoke_time,
                    "revokeTimeText": _format_time_text(revoke_time),
                    "originalCreateTime": parsed["createTime"],
                    "originalCreateTimeText": parsed["createTimeText"],
                    "noticeText": clean_notice or "对方尝试撤回此消息",
                    "senderUsername": parsed["senderUsername"],
                    "senderFallbackName": "",
                    "isSelf": parsed["isSelf"],
                    "messageType": parsed["messageType"],
                    "messageTypeLabel": parsed["messageTypeLabel"],
                    "contentText": parsed["contentText"],
                    "imageUrl": parsed["imageUrl"],
                    "videoThumbUrl": parsed["videoThumbUrl"],
                    "videoUrl": parsed["videoUrl"],
                    "emojiUrl": parsed["emojiUrl"],
                    "meta": parsed["meta"],
                    "serverId": str(parsed["serverId"] or notice_sid or 0),
                })
            else:
                actor_name = _extract_notice_actor_name(clean_notice)
                sender_u = ""
                is_self = actor_name == "我"
                if not is_chatroom and not is_self and session_u:
                    sender_u = session_u
                records.append({
                    "id": f"{db_stem}:{tname}:{notice_lid}",
                    "anchorId": f"{db_stem}:{tname}:{notice_lid}",
                    "dbStem": db_stem,
                    "tableName": tname,
                    "status": kind,
                    "statusLabel": "防撤回拦截" if kind == "intercepted" else "未拦截提示",
                    "hasOriginal": False,
                    "sessionUsername": session_u,
                    "isChatroom": is_chatroom,
                    "revokeTime": revoke_time,
                    "revokeTimeText": _format_time_text(revoke_time),
                    "originalCreateTime": revoke_time,
                    "originalCreateTimeText": _format_time_text(revoke_time),
                    "noticeText": clean_notice,
                    "senderUsername": sender_u,
                    "senderFallbackName": actor_name,
                    "isSelf": is_self,
                    "messageType": "system",
                    "messageTypeLabel": "撤回提示",
                    "contentText": clean_notice,
                    "imageUrl": "",
                    "videoThumbUrl": "",
                    "videoUrl": "",
                    "emojiUrl": "",
                    "meta": {},
                    "serverId": str(notice_sid or 0),
                })

    records.sort(key=lambda x: (int(x.get("revokeTime") or 0), str(x.get("id") or "")), reverse=True)
    return records


def _enrich_records_with_profiles(
    records: List[Dict[str, Any]],
    *,
    handle: int,
) -> None:
    """Attach human-readable session names, sender names (incl. group nicknames), and avatars."""
    if not records:
        return
    all_usernames: set[str] = set()
    chatrooms_with_senders: set[str] = set()
    for r in records:
        su = str(r.get("sessionUsername") or "").strip()
        if su:
            all_usernames.add(su)
        sender_u = str(r.get("senderUsername") or "").strip()
        if sender_u:
            all_usernames.add(sender_u)
            if r.get("isChatroom") and su:
                chatrooms_with_senders.add(su)

    names_list = sorted(all_usernames)
    display_names: Dict[str, str] = {}
    avatar_urls: Dict[str, str] = {}
    if names_list:
        try:
            display_names = get_display_names(handle, names_list) or {}
        except Exception as exc:
            logger.debug(f"anti_revoke_feed: get_display_names failed: {exc}")
        try:
            avatar_urls = get_avatar_urls(handle, names_list) or {}
        except Exception as exc:
            logger.debug(f"anti_revoke_feed: get_avatar_urls failed: {exc}")

    group_nick_maps: Dict[str, Dict[str, str]] = {}
    for room in chatrooms_with_senders:
        try:
            nicks = get_group_nicknames(handle, room) or {}
            if nicks:
                group_nick_maps[room] = nicks
        except Exception:
            continue

    for r in records:
        su = str(r.get("sessionUsername") or "").strip()
        sender_u = str(r.get("senderUsername") or "").strip()
        r["sessionDisplayName"] = (
            display_names.get(su)
            or (su if su else ("未知群聊" if r.get("isChatroom") else "未知会话"))
        )
        r["sessionAvatarUrl"] = avatar_urls.get(su) or ""

        if r.get("isSelf"):
            r["senderDisplayName"] = "我"
            r["senderAvatarUrl"] = avatar_urls.get(sender_u) or ""
        elif sender_u:
            gnick = (group_nick_maps.get(su) or {}).get(sender_u) if r.get("isChatroom") else ""
            r["senderDisplayName"] = (
                gnick
                or display_names.get(sender_u)
                or r.get("senderFallbackName")
                or sender_u
            )
            r["senderAvatarUrl"] = avatar_urls.get(sender_u) or ""
        else:
            r["senderDisplayName"] = r.get("senderFallbackName") or ("群成员" if r.get("isChatroom") else r["sessionDisplayName"])
            r["senderAvatarUrl"] = "" if r.get("isChatroom") else r["sessionAvatarUrl"]


def _load_records_for_account(
    account: str,
    *,
    username: str = "",
    include_all_sessions: bool = False,
    refresh: bool = False,
    base_url: str = "",
) -> List[Dict[str, Any]]:
    db_storage_dir, native_wxid, hex_key = _resolve_account_info(account)
    db_files = _iter_target_message_dbs(db_storage_dir)
    if not db_files:
        return []

    target_u = "" if include_all_sessions else str(username or "").strip()
    sig = _compute_db_signature(db_files)

    # Check cache: if global cache is fresh, return the full list so downstream
    # filter_and_paginate_revoke_records can slice `items` by `username` while still
    # preserving the complete `sessions` dropdown list and global badge counts.
    if not refresh:
        with _CACHE_LOCK:
            cached = _GLOBAL_FEED_CACHE.get(account)
            if cached is not None:
                c_sig, c_at, c_items = cached
                if c_sig == sig and (time.monotonic() - c_at) < _CACHE_MAX_AGE_SECONDS:
                    return c_items

    session_db = db_storage_dir / "session" / "session.db"
    handle = open_account(
        account=account,
        native_wxid=native_wxid,
        db_storage_dir=db_storage_dir,
        session_db_path=session_db,
        key_hex=hex_key,
    )
    try:
        def _query(db_path: Path, sql: str) -> List[Dict[str, Any]]:
            return exec_query(handle, kind="message", path=str(db_path), sql=sql)

        items = _scan_message_dbs(
            account=account,
            native_wxid=native_wxid,
            db_files=db_files,
            query_fn=_query,
            target_username=target_u,
            base_url="",
        )
        _enrich_records_with_profiles(items, handle=handle)
    finally:
        close_account(handle)

    if not target_u:
        with _CACHE_LOCK:
            _GLOBAL_FEED_CACHE[account] = (sig, time.monotonic(), items)

    return items


def clear_anti_revoke_feed_cache(account: Optional[str] = None) -> None:
    with _CACHE_LOCK:
        if account:
            _GLOBAL_FEED_CACHE.pop(account, None)
        else:
            _GLOBAL_FEED_CACHE.clear()


def filter_and_paginate_revoke_records(
    records: List[Dict[str, Any]],
    *,
    username: str = "",
    session_type: str = "all",
    mode: str = "intercepted",
    sender: str = "",
    q: str = "",
    limit: int = 50,
    offset: int = 0,
) -> Dict[str, Any]:
    """Pure filter/aggregate/paginate step (easy to unit-test independently)."""
    target_u = str(username or "").strip()
    stype = str(session_type or "all").strip().lower()
    mode_norm = str(mode or "intercepted").strip().lower()
    sender_q = str(sender or "").strip()
    kw = str(q or "").strip().lower()
    lim = max(1, min(200, int(limit or 50)))
    off = max(0, int(offset or 0))

    # Scope by session first (so counts & session dropdown reflect current scope accurately)
    scoped = records
    if target_u:
        scoped = [r for r in scoped if r.get("sessionUsername") == target_u]
    elif stype == "single":
        scoped = [r for r in scoped if not r.get("isChatroom")]
    elif stype == "group":
        scoped = [r for r in scoped if bool(r.get("isChatroom"))]

    intercepted_total = sum(1 for r in scoped if r.get("status") == "intercepted")
    notice_only_total = sum(1 for r in scoped if r.get("status") != "intercepted")

    # Mode filter
    if mode_norm == "intercepted":
        mode_filtered = [r for r in scoped if r.get("status") == "intercepted"]
    elif mode_norm == "notice_only":
        mode_filtered = [r for r in scoped if r.get("status") != "intercepted"]
    else:
        mode_filtered = list(scoped)

    # Build available sessions summary (from mode-filtered records across all sessions so dropdown stays rich)
    session_source = [
        r
        for r in records
        if (mode_norm == "all")
        or (mode_norm == "intercepted" and r.get("status") == "intercepted")
        or (mode_norm == "notice_only" and r.get("status") != "intercepted")
    ]
    if stype == "single":
        session_source = [r for r in session_source if not r.get("isChatroom")]
    elif stype == "group":
        session_source = [r for r in session_source if bool(r.get("isChatroom"))]

    sessions_agg: Dict[str, Dict[str, Any]] = {}
    for r in session_source:
        su = str(r.get("sessionUsername") or "").strip()
        if not su:
            continue
        cur = sessions_agg.get(su)
        rt = int(r.get("revokeTime") or 0)
        if cur is None:
            sessions_agg[su] = {
                "username": su,
                "displayName": r.get("sessionDisplayName") or su,
                "avatarUrl": r.get("sessionAvatarUrl") or "",
                "isChatroom": bool(r.get("isChatroom")),
                "count": 1,
                "interceptedCount": 1 if r.get("status") == "intercepted" else 0,
                "latestRevokeTime": rt,
            }
        else:
            cur["count"] += 1
            if r.get("status") == "intercepted":
                cur["interceptedCount"] += 1
            if rt > cur["latestRevokeTime"]:
                cur["latestRevokeTime"] = rt
    sessions_list = sorted(
        sessions_agg.values(),
        key=lambda x: (-int(x["latestRevokeTime"]), -int(x["count"])),
    )

    # Build senders summary (especially useful inside a group chat)
    senders_agg: Dict[str, Dict[str, Any]] = {}
    for r in mode_filtered:
        skey = str(r.get("senderUsername") or r.get("senderDisplayName") or "").strip()
        if not skey:
            continue
        cur = senders_agg.get(skey)
        rt = int(r.get("revokeTime") or 0)
        if cur is None:
            senders_agg[skey] = {
                "senderKey": skey,
                "username": str(r.get("senderUsername") or ""),
                "displayName": r.get("senderDisplayName") or skey,
                "avatarUrl": r.get("senderAvatarUrl") or "",
                "count": 1,
                "latestRevokeTime": rt,
            }
        else:
            cur["count"] += 1
            if rt > cur["latestRevokeTime"]:
                cur["latestRevokeTime"] = rt
    senders_list = sorted(
        senders_agg.values(),
        key=lambda x: (-int(x["count"]), -int(x["latestRevokeTime"])),
    )

    # Apply sender & keyword filters
    final_items = mode_filtered
    if sender_q:
        final_items = [
            r
            for r in final_items
            if r.get("senderUsername") == sender_q or r.get("senderDisplayName") == sender_q
        ]
    if kw:
        final_items = [
            r
            for r in final_items
            if (
                kw in str(r.get("contentText") or "").lower()
                or kw in str(r.get("noticeText") or "").lower()
                or kw in str(r.get("sessionDisplayName") or "").lower()
                or kw in str(r.get("sessionUsername") or "").lower()
                or kw in str(r.get("senderDisplayName") or "").lower()
                or kw in str(r.get("senderUsername") or "").lower()
            )
        ]

    # Time-window summary stats on intercepted items in current scope
    now_ts = int(time.time())
    start_of_today = int(datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    seven_days_ago = now_ts - 7 * 86400
    today_intercepted = sum(
        1 for r in scoped if r.get("status") == "intercepted" and int(r.get("revokeTime") or 0) >= start_of_today
    )
    week_intercepted = sum(
        1 for r in scoped if r.get("status") == "intercepted" and int(r.get("revokeTime") or 0) >= seven_days_ago
    )

    global_intercepted_total = sum(1 for r in records if r.get("status") == "intercepted")
    total = len(final_items)
    sliced = final_items[off : off + lim]
    return {
        "success": True,
        "total": total,
        "interceptedTotal": intercepted_total,
        "globalInterceptedTotal": global_intercepted_total,
        "noticeOnlyTotal": notice_only_total,
        "allTotal": intercepted_total + notice_only_total,
        "todayIntercepted": today_intercepted,
        "weekIntercepted": week_intercepted,
        "sessionCount": len(sessions_list),
        "hasMore": (off + len(sliced)) < total,
        "items": sliced,
        "sessions": sessions_list[:200],
        "senders": senders_list[:100],
    }


def get_anti_revoke_messages(
    account: str,
    *,
    username: str = "",
    session_type: str = "all",
    mode: str = "intercepted",
    sender: str = "",
    q: str = "",
    limit: int = 50,
    offset: int = 0,
    refresh: bool = False,
    include_all_sessions: bool = False,
    base_url: str = "",
) -> Dict[str, Any]:
    """Fetch anti-revoke messages (global or per-conversation), newest first."""
    records = _load_records_for_account(
        account,
        username=username,
        include_all_sessions=include_all_sessions,
        refresh=refresh,
        base_url=base_url,
    )
    res = filter_and_paginate_revoke_records(
        records,
        username=username,
        session_type=session_type,
        mode=mode,
        sender=sender,
        q=q,
        limit=limit,
        offset=offset,
    )
    prefix = str(base_url or "").strip().rstrip("/")
    if prefix and isinstance(res.get("items"), list):
        hydrated: List[Dict[str, Any]] = []
        for item in res["items"]:
            updates: Dict[str, Any] = {}
            for url_key in ("imageUrl", "videoThumbUrl", "videoUrl", "emojiUrl"):
                raw_u = str(item.get(url_key) or "").strip()
                if raw_u.startswith("/"):
                    updates[url_key] = f"{prefix}{raw_u}"
            hydrated.append({**item, **updates} if updates else item)
        res["items"] = hydrated
    res["account"] = account
    return res


def get_anti_revoke_session_count(account: str, username: str) -> Dict[str, Any]:
    """Fast single-conversation badge counter (<20ms) for the chat header button."""
    target_u = str(username or "").strip()
    if not target_u:
        return {"success": True, "username": "", "interceptedCount": 0, "totalCount": 0}
    records = _load_records_for_account(account, username=target_u, refresh=False)
    scoped = [r for r in records if r.get("sessionUsername") == target_u]
    intercepted = sum(1 for r in scoped if r.get("status") == "intercepted")
    return {
        "success": True,
        "username": target_u,
        "interceptedCount": intercepted,
        "totalCount": len(scoped),
    }


_WARMUP_LOCK = threading.Lock()
_WARMUP_IN_FLIGHT: set[str] = set()


def schedule_anti_revoke_warmup(account: str) -> bool:
    """Kick off a non-blocking background warmup of the account's global revoke cache."""
    acc = str(account or "").strip()
    if not acc:
        return False
    with _WARMUP_LOCK:
        if acc in _WARMUP_IN_FLIGHT:
            return False
        _WARMUP_IN_FLIGHT.add(acc)

    def _run() -> None:
        try:
            _load_records_for_account(acc, include_all_sessions=True, refresh=False)
        except Exception as exc:
            logger.debug(f"anti_revoke_feed: background warmup skipped for {acc}: {exc}")
        finally:
            with _WARMUP_LOCK:
                _WARMUP_IN_FLIGHT.discard(acc)

    t = threading.Thread(target=_run, name=f"wda-revoke-warmup-{acc[:12]}", daemon=True)
    t.start()
    return True


def get_anti_revoke_unread_badge(
    account: str,
    *,
    since_ts: int = 0,
    warmup: bool = True,
) -> Dict[str, Any]:
    """Return unread intercepted revoke count since `since_ts` without blocking cold UI loads.

    If the global cache is already warm and fresh, responds in <5ms.
    If cold and `warmup=True`, kicks off an async background scan and returns immediately
    with `warming=True` so the next poll (or page open) is instant.
    """
    acc = str(account or "").strip()
    if not acc:
        return {"success": True, "unreadCount": 0, "latestRevokeTime": 0, "interceptedTotal": 0, "warmed": False}
    try:
        db_storage_dir, _native_wxid, _hex_key = _resolve_account_info(acc)
        db_files = _iter_target_message_dbs(db_storage_dir)
    except Exception:
        return {"success": True, "unreadCount": 0, "latestRevokeTime": 0, "interceptedTotal": 0, "warmed": False}
    if not db_files:
        return {"success": True, "unreadCount": 0, "latestRevokeTime": 0, "interceptedTotal": 0, "warmed": True}

    sig = _compute_db_signature(db_files)
    cached_items: Optional[List[Dict[str, Any]]] = None
    with _CACHE_LOCK:
        cached = _GLOBAL_FEED_CACHE.get(acc)
        if cached is not None:
            c_sig, c_at, c_items = cached
            if c_sig == sig and (time.monotonic() - c_at) < _CACHE_MAX_AGE_SECONDS:
                cached_items = c_items

    if cached_items is None:
        if warmup:
            schedule_anti_revoke_warmup(acc)
        return {
            "success": True,
            "unreadCount": 0,
            "latestRevokeTime": 0,
            "interceptedTotal": 0,
            "warmed": False,
            "warming": True,
        }

    intercepted = [r for r in cached_items if r.get("status") == "intercepted"]
    latest_ts = max((int(r.get("revokeTime") or 0) for r in intercepted), default=0)
    since = int(since_ts or 0)
    unread = sum(1 for r in intercepted if int(r.get("revokeTime") or 0) > since) if since > 0 else 0
    return {
        "success": True,
        "unreadCount": unread,
        "latestRevokeTime": latest_ts,
        "interceptedTotal": len(intercepted),
        "warmed": True,
        "warming": False,
    }


_XML_LINK_TAG_RE = re.compile(r"<_wc_custom_link_[^>]*>(.*?)</_wc_custom_link_>", re.DOTALL | re.IGNORECASE)
_ANY_XML_TAG_RE = re.compile(r"<[^>]+>")


def _clean_group_system_text(raw_text: str) -> str:
    t = str(raw_text or "").strip()
    if not t:
        return ""
    if "<sysmsg" in t.lower() or "<template" in t.lower():
        # Extract pat / system template text if XML-wrapped
        tpl = _strip_cdata(_extract_xml_tag_text(t, "template")).strip()
        if tpl:
            t = tpl
    # Replace WeChat custom links with their inner display text
    t = _XML_LINK_TAG_RE.sub(r"\1", t)
    t = _strip_cdata(t)
    if "<" in t and ">" in t:
        t = _ANY_XML_TAG_RE.sub("", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _classify_group_system_event(text: str) -> Tuple[str, str]:
    t = str(text or "")
    if not t:
        return "other", "动态"
    if any(k in t for k in ("邀请", "加入了群聊", "通过扫描", "加入群聊", "二维码加入")):
        return "join", "进群"
    if any(k in t for k in ("修改群名为", "修改了群名", "修改群名称")):
        return "rename", "改群名"
    if any(k in t for k in ("移出了群聊", "移出群聊", "退出了群聊", "退出群聊")):
        return "remove", "移出/退群"
    if any(k in t for k in ("群公告", "置顶了一条消息", "移除了置顶")):
        return "announce", "公告/置顶"
    if "拍了拍" in t:
        return "pat", "拍一拍"
    return "other", "群动态"


def _scan_group_system_events_from_dbs(
    *,
    username: str,
    db_files: List[Path],
    query_fn: Callable[[Path, str], List[Dict[str, Any]]],
    category: str = "all",
    limit: int = 100,
) -> Dict[str, Any]:
    target_u = str(username or "").strip()
    if not target_u:
        return {"success": True, "username": "", "total": 0, "counts": {}, "items": []}

    target_tbl = f"Msg_{hashlib.md5(target_u.encode('utf-8')).hexdigest()}"
    events: List[Dict[str, Any]] = []

    for db_path in db_files:
        try:
            tbls = query_fn(
                db_path,
                f"SELECT name FROM sqlite_master WHERE type='table' AND LOWER(name) = LOWER('{target_tbl}') LIMIT 1",
            )
        except Exception:
            continue
        if not tbls:
            continue
        actual_tbl = str(tbls[0].get("name") or target_tbl)
        safe_t = actual_tbl.replace('"', '""')
        try:
            rows = query_fn(
                db_path,
                f"SELECT local_id, server_id, create_time, message_content, compress_content "
                f'FROM "{safe_t}" '
                f"WHERE local_type = 10000 "
                f"ORDER BY create_time DESC, local_id DESC LIMIT 500",
            )
        except Exception:
            continue

        db_stem = db_path.stem
        for r in rows or []:
            decoded = _decode_message_content(r.get("compress_content"), r.get("message_content"))
            is_rev, _kind = _is_revoke_notice_text(decoded)
            if is_rev:
                continue
            clean = _clean_group_system_text(decoded)
            if not clean or len(clean) < 2:
                continue
            # Filter out bare template placeholders or noise
            if clean.startswith("$") and clean.endswith("$"):
                continue
            cat, cat_label = _classify_group_system_event(clean)
            lid = int(r.get("local_id") or 0)
            ctime = int(r.get("create_time") or 0)
            events.append({
                "id": f"{db_stem}:{actual_tbl}:{lid}",
                "anchorId": f"{db_stem}:{actual_tbl}:{lid}",
                "category": cat,
                "categoryLabel": cat_label,
                "text": clean,
                "createTime": ctime,
                "createTimeText": _format_time_text(ctime),
            })

    events.sort(key=lambda x: (int(x.get("createTime") or 0), str(x.get("id") or "")), reverse=True)
    counts = {
        "all": len(events),
        "join": sum(1 for e in events if e["category"] == "join"),
        "rename": sum(1 for e in events if e["category"] == "rename"),
        "remove": sum(1 for e in events if e["category"] == "remove"),
        "announce": sum(1 for e in events if e["category"] == "announce"),
        "pat": sum(1 for e in events if e["category"] == "pat"),
        "other": sum(1 for e in events if e["category"] == "other"),
    }
    cat_norm = str(category or "all").strip().lower()
    filtered = events if cat_norm in ("", "all") else [e for e in events if e["category"] == cat_norm]
    lim = max(1, min(300, int(limit or 100)))
    return {
        "success": True,
        "username": target_u,
        "total": len(filtered),
        "counts": counts,
        "items": filtered[:lim],
    }


def list_group_system_events(
    account: str,
    username: str,
    *,
    category: str = "all",
    limit: int = 100,
) -> Dict[str, Any]:
    """List group system events (join/rename/remove/announce/pat) for one chatroom (<20ms)."""
    db_storage_dir, native_wxid, hex_key = _resolve_account_info(account)
    db_files = _iter_target_message_dbs(db_storage_dir)
    if not db_files:
        return {"success": True, "username": username, "total": 0, "counts": {}, "items": []}

    session_db = db_storage_dir / "session" / "session.db"
    handle = open_account(
        account=account,
        native_wxid=native_wxid,
        db_storage_dir=db_storage_dir,
        session_db_path=session_db,
        key_hex=hex_key,
    )
    try:
        def _query(db_path: Path, sql: str) -> List[Dict[str, Any]]:
            return exec_query(handle, kind="message", path=str(db_path), sql=sql)

        return _scan_group_system_events_from_dbs(
            username=username,
            db_files=db_files,
            query_fn=_query,
            category=category,
            limit=limit,
        )
    finally:
        close_account(handle)
