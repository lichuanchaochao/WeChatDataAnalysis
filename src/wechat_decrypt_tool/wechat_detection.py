"""微信数据库检测模块

提供微信安装检测和数据库发现功能。
基于PyWxDump的检测逻辑。
"""

import logging
import os
import plistlib
import re
import struct
import psutil
import ctypes
import hashlib
import sys
from pathlib import Path
from typing import List, Dict, Any, Union, Optional
from ctypes import wintypes
from datetime import datetime

from .database_filters import should_skip_source_database


logger = logging.getLogger(__name__)


COMMON_WECHAT_PATTERNS = [
    "WeChat Files",
    "Weixin Files",
    "wechat_files",
    "xwechat_files",
    "wechatMSG",
    "WeChat",
    "微信",
    "Weixin",
    "wechat",
]

SYSTEM_SCAN_SKIP_NAMES = {
    "$recycle.bin",
    "$winreagent",
    "config.msi",
    "documents and settings",
    "intel",
    "onedrivetemp",
    "perflogs",
    "program files",
    "program files (x86)",
    "programdata",
    "recovery",
    "system volume information",
    "windows",
    "windows.old",
    "windows.old(1)",
}

_NON_ACCOUNT_DIR_NAMES = frozenset({
    "all users",
    "all_users",
    "applet",
    "backup",
    "cache",
    "config",
    "keyvalue",
    "log",
    "logs",
    "login",
    "temp",
    "tmp",
    "wmpf",
})

_NON_ACCOUNT_PARENT_NAMES = frozenset({
    "all_users",
    "all users",
    "backup",
    "keyvalue",
    "login",
})

_WECHAT_TOPLEVEL_DB_PATTERN = re.compile(
    r"^(?:"
    r"biz|chat_room|contact|emoticon|favorite|ftscontact|ftsfavorite|"
    r"fts_message|ftsmsg\d*|hardlink|head_image|key_info|mediamsg\d*|"
    r"message(?:_\d+)?|micromsg|msg\d*|openim|session|sns"
    r")\.db$",
    re.IGNORECASE,
)

_IGNORED_SCAN_DIR_NAMES = frozenset({
    "__pycache__",
    "dist",
    "node_modules",
    "output",
})


def get_wx_db(msg_dir: str = None,
              db_types: Union[List[str], str] = None,
              wxids: Union[List[str], str] = None) -> List[dict]:
    r"""
    获取微信数据库路径（基于PyWxDump逻辑）
    :param msg_dir:  微信数据库目录 eg: C:\Users\user\Documents\WeChat Files （非wxid目录）
    :param db_types:  需要获取的数据库类型,如果为空,则获取所有数据库
    :param wxids:  微信id列表,如果为空,则获取所有wxid下的数据库
    :return: [{"wxid": wxid, "db_type": db_type, "db_path": db_path, "wxid_dir": wxid_dir}, ...]
    """
    result = []

    if not msg_dir or not os.path.exists(msg_dir):
        logger.warning("微信文件目录不存在: %s，将使用默认路径", msg_dir)
        msg_dir = get_wx_dir_by_reg()

    if not os.path.exists(msg_dir):
        logger.warning("目录不存在: %s", msg_dir)
        return result

    wxids = wxids.split(";") if isinstance(wxids, str) else wxids
    if not isinstance(wxids, list) or len(wxids) <= 0:
        wxids = None
    db_types = db_types.split(";") if isinstance(db_types, str) and db_types else db_types
    if not isinstance(db_types, list) or len(db_types) <= 0:
        db_types = None

    wxid_dirs = {}  # wx用户目录
    if wxids or "All Users" in os.listdir(msg_dir) or "Applet" in os.listdir(msg_dir) or "WMPF" in os.listdir(msg_dir):
        for sub_dir in os.listdir(msg_dir):
            if os.path.isdir(os.path.join(msg_dir, sub_dir)) and sub_dir not in ["All Users", "Applet", "WMPF"]:
                wxid_dirs[os.path.basename(sub_dir)] = os.path.join(msg_dir, sub_dir)
    else:
        wxid_dirs[os.path.basename(msg_dir)] = msg_dir

    for wxid, wxid_dir in wxid_dirs.items():
        if wxids and wxid not in wxids:  # 如果指定wxid,则过滤掉其他wxid
            continue
        for root, dirs, files in os.walk(wxid_dir):
            # 只处理db_storage目录下的数据库文件
            if "db_storage" not in root:
                continue
            for file_name in files:
                if not file_name.endswith(".db"):
                    continue
                if should_skip_source_database(file_name):
                    continue
                db_type = re.sub(r"\d*\.db$", "", file_name)
                if db_types and db_type not in db_types:  # 如果指定db_type,则过滤掉其他db_type
                    continue
                db_path = os.path.join(root, file_name)
                result.append({"wxid": wxid, "db_type": db_type, "db_path": db_path, "wxid_dir": wxid_dir})
    return result


# Windows API 常量和结构
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
MAX_PATH = 260
TH32CS_SNAPPROCESS = 0x00000002

# Windows API 函数仅在 Windows 初始化，避免 macOS 导入模块时失败。
if os.name == "nt":
    kernel32 = ctypes.windll.kernel32
    psapi = ctypes.windll.psapi
    OpenProcess = kernel32.OpenProcess
    CloseHandle = kernel32.CloseHandle
    GetModuleFileNameExW = psapi.GetModuleFileNameExW
    CreateToolhelp32Snapshot = kernel32.CreateToolhelp32Snapshot
    Process32FirstW = kernel32.Process32FirstW
    Process32NextW = kernel32.Process32NextW
else:
    kernel32 = psapi = None
    OpenProcess = CloseHandle = GetModuleFileNameExW = None
    CreateToolhelp32Snapshot = Process32FirstW = Process32NextW = None


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ('dwSize', wintypes.DWORD),
        ('cntUsage', wintypes.DWORD),
        ('th32ProcessID', wintypes.DWORD),
        ('th32DefaultHeapID', ctypes.POINTER(wintypes.ULONG)),
        ('th32ModuleID', wintypes.DWORD),
        ('cntThreads', wintypes.DWORD),
        ('th32ParentProcessID', wintypes.DWORD),
        ('pcPriClassBase', wintypes.LONG),
        ('dwFlags', wintypes.DWORD),
        ('szExeFile', wintypes.WCHAR * MAX_PATH)
    ]


# 删除了WeChatDecryptor类，解密功能已移至独立的wechat_decrypt.py脚本


# AES-128-CFB 解密 key（与 Rust 端 xwechat_crypt_ke 一致）
_GLOBAL_CONFIG_CRYPT_KEY = b"xwechat_crypt_ke"


def _decode_mmkv_varint(data: bytes, offset: int):
    """读取 MMKV 的 varint，返回（值, 新偏移）。"""
    shift = value = 0
    while offset < len(data):
        byte = data[offset]
        offset += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, offset
        shift += 7
    return value, offset


def _decode_mmkv_value(payload: bytes):
    """按 MMKV 存储格式解码单条 value（字符串/数字/hex）。"""
    value_len, offset = _decode_mmkv_varint(payload, 0)
    if offset + value_len == len(payload):
        try:
            return payload[offset:].decode("utf-8")
        except UnicodeDecodeError:
            return payload[offset:].hex()
    if len(payload) == 1:
        return payload[0]
    value_len, offset = _decode_mmkv_varint(payload, 0)
    return value_len if offset == len(payload) else payload.hex()


def _parse_mmkv_kv(data: bytes) -> dict:
    """解析解密后的 MMKV 明文为 KV 字典（vlen == 0 表示删除标记）。"""
    kv = {}
    pos = 4  # 跳过明文头部的 4 字节
    while pos < len(data):
        key_len, pos = _decode_mmkv_varint(data, pos)
        key = data[pos:pos + key_len].decode("utf-8", errors="replace")
        pos += key_len
        value_len, pos = _decode_mmkv_varint(data, pos)
        payload = data[pos:pos + value_len]
        pos += value_len
        if value_len == 0:
            kv.pop(key, None)
        else:
            kv[key] = _decode_mmkv_value(payload)
    return kv


def _read_global_config_plaintext(base_path: str) -> Optional[bytes]:
    """解密 all_users/config/global_config 并返回 MMKV 明文字节。"""
    config_path = os.path.join(base_path, "all_users", "config", "global_config")
    meta_path = config_path + ".crc"
    if not os.path.isfile(config_path) or not os.path.isfile(meta_path):
        return None

    raw = Path(config_path).read_bytes()
    if len(raw) < 8:
        return None
    meta = Path(meta_path).read_bytes()
    if len(meta) < 28:
        return None
    iv = meta[12:28]

    data_len = struct.unpack("<I", raw[:4])[0]
    if data_len <= 0 or 4 + data_len > len(raw):
        # 有的微信版本把文件头写成 0，真正的载荷长度在 crc 的 28..32（crc 头 4 字节是该段的 crc32）
        if len(meta) >= 32:
            data_len = struct.unpack("<I", meta[28:32])[0]
        if data_len <= 0 or 4 + data_len > len(raw):
            return None

    encrypted = raw[4:4 + data_len]
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        decryptor = Cipher(algorithms.AES(_GLOBAL_CONFIG_CRYPT_KEY), modes.CFB(iv)).decryptor()
        return decryptor.update(encrypted) + decryptor.finalize()
    except ImportError:
        from Crypto.Cipher import AES
        # PyCryptodome 中 CFB 模式默认 segment_size 是 8，需要指定为 128
        return AES.new(
            _GLOBAL_CONFIG_CRYPT_KEY, AES.MODE_CFB, iv=iv, segment_size=128
        ).decrypt(encrypted)


def parse_global_config(base_path: str) -> dict:
    """
    解析 all_users/config/global_config 获取最近登录用户信息。

    使用 global_config.crc 中偏移 12..28 的 m_vector 作为 AES-128-CFB IV，
    数据长度取文件头 4 字节小端 uint32，解密后按 MMKV varint 逐条解析 KV。
    """
    try:
        plaintext = _read_global_config_plaintext(base_path)
        if not plaintext:
            return None

        kv = _parse_mmkv_kv(plaintext)
        result = {
            "wxid": kv.get("mmkv_key_user_name"),
            "nickname": kv.get("mmkv_key_nick_name"),
            "avatar": kv.get("mmkv_key_head_img_url"),
        }
        if result["wxid"] or result["nickname"]:
            return result
        return None
    except Exception as e:
        logger.debug("解析 global_config 失败: %s", e)
        return None


def parse_all_account_profiles_from_global_config(base_path: str) -> Dict[str, Dict[str, str]]:
    """按 MMKV append 历史顺序提取所有曾在该设备登录过的账号昵称与头像。

    注意：`mmkv_key_user_info_before_login_<wxid>` 与 `mmkv_key_notify_device_*_<wxid>` 仅为设备级标志项，
    会在一次启动中批量写入所有历史账号，绝不能修改 `current_user`，否则会把当前登录账号的
    `mmkv_key_nick_name` / `mmkv_key_head_img_url` 张冠李戴到其他微信号上。
    """
    profiles: Dict[str, Dict[str, str]] = {}
    try:
        plaintext = _read_global_config_plaintext(base_path)
        if not plaintext:
            return profiles

        pos = 4
        current_user: Optional[str] = None
        passive_prefixes = (
            "mmkv_key_user_info_before_login_",
            "mmkv_key_notify_device_name_",
            "mmkv_key_notify_device_version_",
        )
        while pos < len(plaintext):
            key_len, pos = _decode_mmkv_varint(plaintext, pos)
            if key_len <= 0 or pos + key_len > len(plaintext):
                break
            key = plaintext[pos:pos + key_len].decode("utf-8", errors="replace")
            pos += key_len
            value_len, pos = _decode_mmkv_varint(plaintext, pos)
            if value_len < 0 or pos + value_len > len(plaintext):
                break
            payload = plaintext[pos:pos + value_len]
            pos += value_len
            if value_len == 0:
                continue

            val = _decode_mmkv_value(payload)
            if key in ("mmkv_key_user_name", "mmkv_key_latest_login_username"):
                if isinstance(val, str) and val.strip():
                    current_user = val.strip()
                    profiles.setdefault(current_user, {})
            elif any(key.startswith(pref) for pref in passive_prefixes):
                for pref in passive_prefixes:
                    if key.startswith(pref):
                        uid = key[len(pref):].strip()
                        if uid:
                            profiles.setdefault(uid, {})
                        break
            elif key == "mmkv_key_nick_name" and current_user:
                if isinstance(val, str) and val.strip():
                    nick = val.strip()
                    if nick.casefold() != current_user.casefold():
                        profiles[current_user]["nickname"] = nick
            elif key == "mmkv_key_head_img_url" and current_user:
                if isinstance(val, str) and val.strip():
                    profiles[current_user]["avatar"] = val.strip()
    except Exception as e:
        logger.debug("提取多账号 global_config 信息失败: %s", e)
    return profiles


def _clean_profile_nickname(value: Any, *wxid_candidates: str) -> str:
    text = str(value or "").strip()
    for ch in ("\u3164", "\u200b", "\u200c", "\u200d", "\ufeff"):
        text = text.replace(ch, "")
    text = text.strip()
    if not text:
        return ""
    lowered = {str(w or "").strip().casefold() for w in wxid_candidates if str(w or "").strip()}
    if text.casefold() in lowered:
        return ""
    return text


def _get_account_profiles_cache_path() -> Path:
    from .app_paths import get_output_dir

    return get_output_dir() / "account_profiles.json"


def load_persisted_account_profiles() -> Dict[str, Dict[str, str]]:
    """读取本地持久化的多微信账号名片索引（纯本地离线缓存）。"""
    import json

    path = _get_account_profiles_cache_path()
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return {}
        out: Dict[str, Dict[str, str]] = {}
        for k, v in raw.items():
            uid = _strip_account_dir_suffix(str(k or "").strip())
            if not uid or not isinstance(v, dict):
                continue
            entry: Dict[str, str] = {}
            for field in ("nickname", "alias", "avatar", "remark"):
                fv = str(v.get(field) or "").strip()
                if fv:
                    entry[field] = fv
            if entry:
                out[uid] = entry
        return out
    except Exception:
        return {}


def persist_account_profiles(profiles_by_wxid: Dict[str, Dict[str, Any]]) -> None:
    """将已识别出的微信昵称/微信号/头像持久化到本地 account_profiles.json，并同步已解密目录的 account.json。"""
    import json
    from .app_paths import get_output_databases_dir

    if not profiles_by_wxid:
        return
    try:
        existing = load_persisted_account_profiles()
        changed = False
        for raw_uid, prof in profiles_by_wxid.items():
            if not isinstance(prof, dict):
                continue
            uid = _strip_account_dir_suffix(str(raw_uid or "").strip())
            if not uid:
                continue
            nick = _clean_profile_nickname(prof.get("nickname"), uid, str(raw_uid or ""))
            alias = str(prof.get("alias") or "").strip()
            avatar = str(prof.get("avatar") or "").strip()
            remark = _clean_profile_nickname(prof.get("remark"), uid, str(raw_uid or ""))
            if not (nick or alias or avatar):
                continue
            cur = dict(existing.get(uid) or {})
            before = dict(cur)
            if nick:
                cur["nickname"] = nick
            if alias:
                cur["alias"] = alias
            if avatar:
                cur["avatar"] = avatar
            if remark:
                cur["remark"] = remark
            if cur != before:
                existing[uid] = cur
                changed = True

        if changed:
            cache_path = _get_account_profiles_cache_path()
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = cache_path.with_suffix(".json.tmp")
            tmp_path.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp_path.replace(cache_path)

        # 同步补全已解密账号目录下的 account.json，使「账号切换」弹窗无需启动原生连接也能秒出微信昵称
        db_root = get_output_databases_dir()
        if db_root.is_dir():
            for acc_dir in db_root.iterdir():
                if not acc_dir.is_dir():
                    continue
                base_uid = _strip_account_dir_suffix(acc_dir.name)
                prof = existing.get(base_uid)
                if not prof or not prof.get("nickname"):
                    continue
                acc_json = acc_dir / "account.json"
                cur_json: Dict[str, Any] = {}
                if acc_json.is_file():
                    try:
                        loaded = json.loads(acc_json.read_text(encoding="utf-8"))
                        if isinstance(loaded, dict):
                            cur_json = loaded
                    except Exception:
                        cur_json = {}
                updated_json = dict(cur_json)
                if not _clean_profile_nickname(updated_json.get("nickname"), base_uid, acc_dir.name):
                    updated_json["nickname"] = prof["nickname"]
                if not _clean_profile_nickname(updated_json.get("selfDisplayName"), base_uid, acc_dir.name):
                    updated_json["selfDisplayName"] = prof["nickname"]
                if prof.get("alias") and not str(updated_json.get("alias") or "").strip():
                    updated_json["alias"] = prof["alias"]
                if prof.get("avatar") and not str(updated_json.get("avatar") or "").strip():
                    updated_json["avatar"] = prof["avatar"]
                updated_json.setdefault("wxid", base_uid)
                if updated_json != cur_json:
                    try:
                        acc_json.write_text(json.dumps(updated_json, ensure_ascii=False, indent=2), encoding="utf-8")
                    except Exception:
                        pass
    except Exception as e:
        logger.debug("持久化账号名片缓存失败: %s", e)


def _lookup_decrypted_account_profile(account_name: str) -> Dict[str, str]:
    """若该账号已在本地解密过，从自身 account.json / contact.db 补充微信号(alias)、昵称和头像。"""
    import json
    import sqlite3
    from .app_paths import get_output_databases_dir

    profile: Dict[str, str] = {}
    try:
        db_root = get_output_databases_dir()
        if not db_root.is_dir():
            return profile
        base_wxid = _strip_account_dir_suffix(account_name)
        candidates = [account_name, base_wxid]
        target_dir: Optional[Path] = None
        for cand in candidates:
            p = db_root / cand
            if p.is_dir():
                target_dir = p
                break
        if target_dir is None:
            for d in db_root.iterdir():
                if d.is_dir() and _strip_account_dir_suffix(d.name) == base_wxid:
                    target_dir = d
                    break
        if target_dir is None:
            return profile

        acc_json = target_dir / "account.json"
        if acc_json.is_file():
            try:
                meta = json.loads(acc_json.read_text(encoding="utf-8"))
                if isinstance(meta, dict):
                    nick = _clean_profile_nickname(
                        meta.get("nickname") or meta.get("selfDisplayName") or meta.get("displayName"),
                        account_name,
                        base_wxid,
                    )
                    if nick:
                        profile["nickname"] = nick
                    if str(meta.get("alias") or "").strip():
                        profile["alias"] = str(meta["alias"]).strip()
                    if str(meta.get("avatar") or "").strip():
                        profile["avatar"] = str(meta["avatar"]).strip()
            except Exception:
                pass

        contact_db = target_dir / "contact.db"
        if contact_db.is_file():
            conn = sqlite3.connect(f"file:{contact_db}?mode=ro", uri=True)
            try:
                row = conn.execute(
                    "SELECT alias, nick_name, big_head_url, small_head_url "
                    "FROM contact WHERE username IN (?, ?) LIMIT 1",
                    (account_name, base_wxid),
                ).fetchone()
                if row:
                    if row[0]:
                        profile["alias"] = str(row[0]).strip()
                    nick = _clean_profile_nickname(row[1], account_name, base_wxid)
                    if nick:
                        profile["nickname"] = nick
                    if row[2] or row[3]:
                        profile["avatar"] = str(row[2] or row[3]).strip()
            finally:
                conn.close()
    except Exception as e:
        logger.debug("从已解密库读取账号资料失败 (%s): %s", account_name, e)
    return profile


def resolve_all_account_profiles(
    account_names: List[str],
    candidate_roots: Optional[List[str]] = None,
) -> Dict[str, Dict[str, str]]:
    """四级纯本地资料解析（绝不串名、无需联网）：
    1. self_db: 账号自身已解密 contact.db / account.json
    2. cross_contact_db: 本机其他已解密账号 contact.db (contact / stranger 表，适合多微信号互为好友/同群场景)
    3. global_config: all_users/config/global_config 中严格的当前登录记录
    4. profile_cache: 本地 output/account_profiles.json 历史缓存
    """
    import sqlite3
    from .app_paths import get_output_databases_dir

    clean_names = [str(n or "").strip() for n in (account_names or []) if str(n or "").strip()]
    if not clean_names:
        return {}

    base_map = {n: _strip_account_dir_suffix(n) for n in clean_names}
    query_usernames = sorted({u for pair in base_map.items() for u in pair if u})

    # 按优先级从低到高构建按 base_wxid 索引的资料表
    by_base: Dict[str, Dict[str, str]] = {}

    def _apply_layer(uid_raw: str, data: Dict[str, Any], source_name: str, *, overwrite: bool = True) -> None:
        base_uid = _strip_account_dir_suffix(str(uid_raw or "").strip())
        if not base_uid or not isinstance(data, dict):
            return
        slot = by_base.setdefault(base_uid, {})
        nick = _clean_profile_nickname(data.get("nickname"), base_uid, uid_raw)
        alias = str(data.get("alias") or "").strip()
        avatar = str(data.get("avatar") or "").strip()
        remark = _clean_profile_nickname(data.get("remark"), base_uid, uid_raw)
        updated_any = False
        if nick and (overwrite or not slot.get("nickname")):
            slot["nickname"] = nick
            updated_any = True
        if alias and (overwrite or not slot.get("alias")):
            slot["alias"] = alias
            updated_any = True
        if avatar and (overwrite or not slot.get("avatar")):
            slot["avatar"] = avatar
            updated_any = True
        if remark and (overwrite or not slot.get("remark")):
            slot["remark"] = remark
        if updated_any:
            slot["profile_source"] = source_name

    # Layer 4 (lowest): 本地持久化名片索引
    for uid, prof in load_persisted_account_profiles().items():
        _apply_layer(uid, prof, "profile_cache", overwrite=True)

    # Layer 3: all_users/config/global_config 严格登录记录
    for root_dir in dict.fromkeys(str(r).strip() for r in (candidate_roots or []) if str(r or "").strip()):
        for uid, prof in parse_all_account_profiles_from_global_config(root_dir).items():
            _apply_layer(uid, prof, "global_config", overwrite=True)

    # Layer 2: 本机所有已解密 contact.db 跨库好友/陌生人表交叉反查
    db_root = get_output_databases_dir()
    if db_root.is_dir() and query_usernames:
        placeholders = ",".join("?" for _ in query_usernames)
        for acc_dir in sorted(db_root.iterdir()):
            if not acc_dir.is_dir():
                continue
            cdb = acc_dir / "contact.db"
            if not cdb.is_file():
                continue
            owner_base = _strip_account_dir_suffix(acc_dir.name)
            try:
                conn = sqlite3.connect(f"file:{cdb}?mode=ro", uri=True)
                try:
                    tables = {
                        str(r[0])
                        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                        if r and r[0]
                    }
                    for tbl in ("stranger", "contact"):
                        if tbl not in tables:
                            continue
                        sql = (
                            f"SELECT username, alias, remark, nick_name, big_head_url, small_head_url "
                            f"FROM {tbl} WHERE username IN ({placeholders})"
                        )
                        for row in conn.execute(sql, query_usernames).fetchall():
                            uname = str(row[0] or "").strip()
                            row_base = _strip_account_dir_suffix(uname)
                            if not row_base or row_base == owner_base:
                                continue
                            nick = _clean_profile_nickname(row[3], uname, row_base)
                            rem = _clean_profile_nickname(row[2], uname, row_base)
                            _apply_layer(
                                row_base,
                                {
                                    "alias": str(row[1] or "").strip(),
                                    "nickname": nick or rem,
                                    "remark": rem if (rem and rem != nick) else "",
                                    "avatar": str(row[4] or row[5] or "").strip(),
                                },
                                "cross_contact_db",
                                overwrite=True,
                            )
                finally:
                    conn.close()
            except Exception as e:
                logger.debug("跨库反查账号昵称失败 (%s): %s", cdb, e)

    # Layer 1 (highest): 账号自身已解密库与 account.json
    for acc_name in clean_names:
        self_prof = _lookup_decrypted_account_profile(acc_name)
        if self_prof:
            _apply_layer(acc_name, self_prof, "self_db", overwrite=True)

    # 将本次识别到的资料回写持久化缓存
    persist_account_profiles(by_base)

    out: Dict[str, Dict[str, str]] = {}
    for acc_name, base_uid in base_map.items():
        if base_uid in by_base and by_base[base_uid]:
            out[acc_name] = dict(by_base[base_uid])
    return out


def detect_running_wechat_account_pids(
    accounts: List[Dict[str, Any]],
    candidate_roots: Optional[List[str]] = None,
) -> Dict[str, List[int]]:
    """通过进程打开文件句柄（db_storage + all_users/login/<wxid>/key_info.db）精准识别当前在线的所有多开微信账号及对应主进程 PID。"""
    result: Dict[str, List[int]] = {}
    if not accounts:
        return result

    target_names = _wechat_process_targets()
    raw_procs: List[Dict[str, Any]] = []
    wechat_pids: set[int] = set()
    try:
        for proc in psutil.process_iter(["pid", "ppid", "name", "cmdline"]):
            try:
                info = proc.info or {}
                pname = str(info.get("name") or "").strip().lower()
                if pname not in target_names:
                    continue
                pid = int(info.get("pid") or 0)
                if pid <= 0:
                    continue
                cmdline = " ".join(str(x) for x in (info.get("cmdline") or [])).lower()
                wechat_pids.add(pid)
                raw_procs.append(
                    {
                        "pid": pid,
                        "ppid": int(info.get("ppid") or 0),
                        "cmdline": cmdline,
                        "proc": proc,
                    }
                )
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, ValueError, TypeError):
                continue
    except Exception:
        return result

    main_procs = [
        p
        for p in raw_procs
        if "--type=" not in p["cmdline"]
        and "--utility-sub-type=" not in p["cmdline"]
        and p["ppid"] not in wechat_pids
    ]
    if not main_procs and raw_procs:
        main_procs = sorted(raw_procs, key=lambda x: len(x["cmdline"]))[:1]

    if not main_procs:
        return result

    roots = list(
        dict.fromkeys(
            os.path.normcase(os.path.normpath(str(r)))
            for r in (candidate_roots or [])
            if str(r or "").strip()
        )
    )
    account_prefixes: Dict[str, List[str]] = {}
    for acc in accounts:
        acc_name = str(acc.get("account_name") or "").strip()
        if not acc_name:
            continue
        base_uid = _strip_account_dir_suffix(acc_name)
        prefs: List[str] = []
        dd = str(acc.get("data_dir") or "").strip()
        if dd:
            norm_dd = os.path.normcase(os.path.normpath(dd))
            prefs.append(norm_dd)
            parent_root = os.path.dirname(norm_dd)
            if parent_root and parent_root not in roots:
                roots.append(parent_root)
        for root_norm in roots:
            prefs.append(os.path.normcase(os.path.join(root_norm, "all_users", "login", base_uid)))
            prefs.append(os.path.normcase(os.path.join(root_norm, "login", base_uid)))
        account_prefixes[acc_name] = list(dict.fromkeys(p for p in prefs if p))

    for item in main_procs:
        pid = int(item["pid"])
        try:
            open_files = item["proc"].open_files() or []
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
            continue
        norm_files = [
            os.path.normcase(os.path.normpath(str(getattr(f, "path", "") or "")))
            for f in open_files
            if getattr(f, "path", "")
        ]
        if not norm_files:
            continue
        for acc_name, prefs in account_prefixes.items():
            matched = False
            for fpath in norm_files:
                if any(fpath == pref or fpath.startswith(pref + os.sep) for pref in prefs):
                    matched = True
                    break
            if matched:
                pids = result.setdefault(acc_name, [])
                if pid not in pids:
                    pids.append(pid)

    return result


def get_account_last_active_time(account_name: str, data_dir: Optional[str], candidate_roots: Optional[List[str]] = None) -> Optional[float]:
    """读取账号 key_info.db(-wal) 与 session.db(-wal) 的最新活跃时间戳。"""
    base_uid = _strip_account_dir_suffix(account_name)
    candidates: List[str] = []
    if data_dir:
        candidates.extend(
            [
                os.path.join(data_dir, "db_storage", "session", "session.db"),
                os.path.join(data_dir, "db_storage", "session", "session.db-wal"),
                os.path.join(data_dir, "Msg", "MicroMsg.db"),
                os.path.join(data_dir, "Msg", "MicroMsg.db-wal"),
            ]
        )
    for r in (candidate_roots or []):
        if not r:
            continue
        for sub in (
            os.path.join(r, "all_users", "login", base_uid, "key_info.db"),
            os.path.join(r, "all_users", "login", base_uid, "key_info.db-wal"),
            os.path.join(r, "login", base_uid, "key_info.db"),
            os.path.join(r, "login", base_uid, "key_info.db-wal"),
        ):
            candidates.append(sub)
    mtimes: List[float] = []
    for p in candidates:
        try:
            if os.path.isfile(p):
                mtimes.append(float(os.path.getmtime(p)))
        except OSError:
            continue
    return max(mtimes) if mtimes else None


def _strip_account_dir_suffix(name: str) -> str:
    """将 wxid_xxxx_yyyy 目录名还原为 wxid_xxxx（非 wxid_ 目录返回原值）。"""
    s = str(name or "").strip()
    if s.startswith("wxid_"):
        parts = s.split("_")
        if len(parts) >= 3:
            return "_".join(parts[:2])
    return s


def find_wechat_databases() -> List[str]:
    """在新的xwechat_files目录中查找微信数据库文件

    返回值:
        数据库文件路径列表
    """
    db_files = []

    # 获取用户的Documents目录
    documents_dir = Path.home() / "Documents"

    # 检查新的微信4.0+目录结构
    wechat_dirs = [
        documents_dir / "xwechat_files",  # 新版微信4.0+
        documents_dir / "WeChat Files"  # 旧版微信
    ]

    for wechat_dir in wechat_dirs:
        if not wechat_dir.exists():
            continue

        # 查找用户目录（wxid_*模式）
        for user_dir in wechat_dir.iterdir():
            if not user_dir.is_dir():
                continue

            # 跳过系统目录
            if user_dir.name in ['All Users', 'Applet', 'WMPF']:
                continue

            # 查找Msg目录
            msg_dir = user_dir / "Msg"
            if msg_dir.exists():
                # 查找数据库文件
                for db_file in msg_dir.glob("*.db"):
                    if db_file.is_file():
                        db_files.append(str(db_file))

                # 同时检查Multi目录
                multi_dir = msg_dir / "Multi"
                if multi_dir.exists():
                    for db_file in multi_dir.glob("*.db"):
                        if db_file.is_file():
                            db_files.append(str(db_file))

    return db_files


def get_process_exe_path(process_id):
    """获取进程可执行文件路径"""
    if os.name != "nt":
        try:
            return psutil.Process(int(process_id)).exe()
        except (psutil.Error, OSError, TypeError, ValueError):
            return None

    h_process = OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, process_id)
    if not h_process:
        return None

    exe_path = ctypes.create_unicode_buffer(MAX_PATH)
    if GetModuleFileNameExW(h_process, None, exe_path, MAX_PATH) > 0:
        CloseHandle(h_process)
        return exe_path.value
    else:
        CloseHandle(h_process)
        return None


def get_process_list():
    """获取系统进程列表"""
    if os.name != "nt":
        result = []
        for process in psutil.process_iter(("pid", "name")):
            try:
                result.append((int(process.info["pid"]), str(process.info.get("name") or "")))
            except (psutil.Error, TypeError, ValueError):
                continue
        return result

    h_process_snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if h_process_snap == ctypes.wintypes.HANDLE(-1).value:
        return []

    pe32 = PROCESSENTRY32W()
    pe32.dwSize = ctypes.sizeof(PROCESSENTRY32W)
    process_list = []

    if not Process32FirstW(h_process_snap, ctypes.byref(pe32)):
        CloseHandle(h_process_snap)
        return []

    while True:
        process_list.append((pe32.th32ProcessID, pe32.szExeFile))
        if not Process32NextW(h_process_snap, ctypes.byref(pe32)):
            break

    CloseHandle(h_process_snap)
    return process_list


def _wechat_process_targets() -> set[str]:
    return {"wechat"} if sys.platform == "darwin" else {"weixin.exe", "wechat.exe"}


def _is_wechat_dir_candidate_name(name: str) -> bool:
    normalized = str(name or "").strip().lower()
    if not normalized:
        return False
    return any(pattern.lower() in normalized for pattern in COMMON_WECHAT_PATTERNS)


def _is_macos_version_data_dir_name(name: str) -> bool:
    return bool(re.fullmatch(r"\d+(?:\.\d+)+(?:b\d+(?:\.\d+)*)?", str(name or "").strip()))


def _is_macos_wechat_container_path(path: Path) -> bool:
    try:
        return any(part.casefold() == "com.tencent.xinwechat" for part in path.parts)
    except OSError:
        return False


def _is_ignored_scan_dir(path: Path) -> bool:
    try:
        name_cf = path.name.casefold()
        if not name_cf or name_cf.startswith(".") or name_cf in _IGNORED_SCAN_DIR_NAMES:
            return True
        if (path / "src" / "wechat_decrypt_tool").is_dir():
            return True
    except OSError:
        return False
    return False


def _safe_iter_subdirs(directory: str) -> List[tuple[str, str]]:
    items: List[tuple[str, str]] = []
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                try:
                    if not entry.is_dir():
                        continue
                    name = entry.name
                    if not name or name.startswith(".") or name.casefold() in _IGNORED_SCAN_DIR_NAMES:
                        continue
                    items.append((name, entry.path))
                except OSError:
                    continue
    except (PermissionError, OSError):
        return []
    return items


def _append_detected_dir(detected_dirs: List[str], candidate: str) -> None:
    if not candidate:
        return
    normalized = os.path.normpath(candidate)
    if normalized not in detected_dirs:
        detected_dirs.append(normalized)


def _contains_wechat_accounts_within(path: Path, *, depth: int) -> bool:
    if _is_ignored_scan_dir(path):
        return False
    if _contains_wechat_account_dirs(path):
        return True
    if depth <= 0:
        return False
    try:
        children = (
            child
            for child in path.iterdir()
            if child.is_dir() and not _is_ignored_scan_dir(child)
        )
        return any(_contains_wechat_accounts_within(child, depth=depth - 1) for child in children)
    except OSError:
        return False


def _build_auto_detect_scan_paths() -> List[str]:
    scan_paths: List[str] = []
    seen_paths = set()

    def add(path_value: str | None) -> None:
        raw = str(path_value or "").strip()
        if not raw:
            return
        normalized = os.path.normpath(raw)
        key = normalized.lower()
        if key in seen_paths:
            return
        seen_paths.add(key)
        scan_paths.append(normalized)

    home_dir = str(Path.home())

    if sys.platform == "darwin":
        container_root = Path.home() / "Library" / "Containers" / "com.tencent.xinWeChat" / "Data"
        add(str(container_root / "Documents" / "xwechat_files"))
        app_support = container_root / "Library" / "Application Support" / "com.tencent.xinWeChat"
        add(str(app_support))
        try:
            version_dirs = sorted(
                (item for item in app_support.iterdir() if item.is_dir()),
                key=lambda item: item.stat().st_mtime_ns,
                reverse=True,
            )
        except OSError:
            version_dirs = []
        for item in version_dirs:
            if re.match(r"^\d+(?:\.\d+)+(?:b\d+(?:\.\d+)*)?$", item.name):
                add(str(item))
        add(os.path.join(home_dir, "Documents"))
        add(home_dir)
        add(os.path.join(home_dir, "Desktop"))
        add(os.path.join(home_dir, "Downloads"))
        return scan_paths

    add(home_dir)
    add(os.path.join(home_dir, "Documents"))
    add(os.path.join(home_dir, "Desktop"))
    add(os.path.join(home_dir, "Downloads"))

    user_profile = str(os.environ.get("USERPROFILE") or "").strip()
    if user_profile:
        add(user_profile)
        add(os.path.join(user_profile, "Documents"))
        add(os.path.join(user_profile, "Desktop"))
        add(os.path.join(user_profile, "Downloads"))

    for drive in ("C:", "D:", "E:", "F:"):
        drive_root = drive + os.sep
        if not os.path.exists(drive_root):
            continue

        add(drive_root)

        for child_name, child_path in _safe_iter_subdirs(drive_root):
            if child_name.strip().lower() in SYSTEM_SCAN_SKIP_NAMES:
                continue
            add(child_path)

        users_dir = os.path.join(drive_root, "Users")
        add(users_dir)
        for _user_name, user_dir in _safe_iter_subdirs(users_dir):
            add(user_dir)
            add(os.path.join(user_dir, "Documents"))
            add(os.path.join(user_dir, "Desktop"))
            add(os.path.join(user_dir, "Downloads"))

    return scan_paths


# 微信 4.x（Windows）通过 %APPDATA%\Tencent\xwechat\config 下的配置文件记录数据目录。
# 文件名是配置键名的 MD5 而非随机 hex：MD5("KEY_LAST_XWEACHAT_FILE_DIR")。
XWECHAT_CONFIG_KEY_NAME = "KEY_LAST_XWEACHAT_FILE_DIR"

# CSIDL_PERSONAL（我的文档）：微信默认数据目录位于“我的文档”下。
CSIDL_PERSONAL = 0x0005


def _resolve_known_folder(csidl: int) -> str | None:
    """将 Windows 已知文件夹 CSIDL 解析为真实目录（仅 Windows）。"""
    if os.name != "nt":
        return None
    try:
        buffer = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
        result = ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buffer)
        if result == 0:
            folder_path = buffer.value
            if folder_path and os.path.isdir(folder_path):
                return folder_path
    except Exception:
        pass
    return None


def _resolve_wechat_base_dir(value: str) -> str | None:
    """解析微信配置里的数据目录父路径。

    支持两种格式：
    - 真实绝对路径，如 C:\\Users\\xxx
    - 系统 token，如 MyDocument / MyDocument: / MyDocument:<CSIDL>，
      需用已知文件夹 API 解析为真实目录
    """
    raw = str(value or "").strip()
    if not raw:
        return None

    # 真实绝对路径
    if re.match(r"^[A-Za-z]:[\\/]", raw):
        return raw

    # 系统 token：MyDocument[:<CSIDL>]
    token_match = re.match(r"^mydocument(?::(\d+))?$", raw, flags=re.IGNORECASE)
    if not token_match:
        return None

    csidl = int(token_match.group(1)) if token_match.group(1) else CSIDL_PERSONAL
    # 微信写入的 CSIDL 可能带高位标志位，只保留低 16 位的 CSIDL 值
    csidl &= 0x0000FFFF
    return _resolve_known_folder(csidl)


def _get_xwechat_data_dir_from_config() -> str | None:
    """从微信 4.x 配置文件读取数据根目录（仅 Windows）。

    配置路径：%APPDATA%\\Tencent\\xwechat\\config\\MD5("KEY_LAST_XWEACHAT_FILE_DIR").ini
    配置内容是数据目录的父路径（真实路径或系统 token），
    实际数据根目录 = 父路径 + xwechat_files。
    任何一步失败都返回 None，不阻塞后续的目录/进程扫描。
    """
    if sys.platform != "win32":
        return None
    try:
        appdata = os.environ.get("APPDATA")
        if not appdata:
            return None
        ini_name = hashlib.md5(XWECHAT_CONFIG_KEY_NAME.encode("utf-8")).hexdigest() + ".ini"
        ini_path = Path(appdata) / "Tencent" / "xwechat" / "config" / ini_name
        if not ini_path.is_file():
            return None

        raw_bytes = ini_path.read_bytes()
        if raw_bytes.startswith(b"\xff\xfe") or raw_bytes.startswith(b"\xfe\xff"):
            raw = raw_bytes.decode("utf-16", errors="ignore")
        else:
            raw = raw_bytes.decode("utf-8", errors="ignore")

        base_dir = _resolve_wechat_base_dir(raw)
        if not base_dir:
            return None

        data_root = os.path.join(base_dir, "xwechat_files")
        if not os.path.isdir(data_root):
            return None
        return data_root
    except Exception:
        return None


def auto_detect_wechat_data_dirs():
    """
    自动检测微信数据目录 - 多策略组合检测
    :return: 检测到的微信数据目录列表
    """
    detected_dirs = []

    # 策略0（仅 Windows）：微信 4.x 配置文件记录的数据根目录，优先级最高。
    # 自定义数据目录名可能不匹配 COMMON_WECHAT_PATTERNS，只有配置来源能拿到真实路径；
    # 读取失败（token 无法解析、目录不存在等）时静默跳过，不阻塞后续策略。
    if sys.platform == "win32":
        config_data_dir = _get_xwechat_data_dir_from_config()
        if config_data_dir:
            _append_detected_dir(detected_dirs, config_data_dir)
            logger.debug("配置文件检测成功: %s", config_data_dir)


    # 策略1：常见驱动器 / 用户目录 / 自定义目录的浅层扫描。
    # 这里既检查扫描根目录本身，也检查其直接子目录，兼容：
    # - C:\Users\<user>\Documents\WeChat Files
    # - D:\wechatMSG\xwechat_files
    # - D:\abc\wechatMSG\xwechat_files
    for scan_path in _build_auto_detect_scan_paths():
        if not os.path.exists(scan_path):
            continue

        scan_name = os.path.basename(os.path.normpath(scan_path))
        scan_is_candidate = _is_wechat_dir_candidate_name(scan_name) or (
            sys.platform == "darwin" and _is_macos_version_data_dir_name(scan_name)
        )
        matched_scan_root = scan_is_candidate and _contains_wechat_accounts_within(
            Path(scan_path),
            depth=2,
        )
        if matched_scan_root:
            _append_detected_dir(detected_dirs, scan_path)
            logger.debug("目录扫描检测成功: %s", scan_path)

        if matched_scan_root:
            continue

        for item_name, item_path in _safe_iter_subdirs(scan_path):
            item_is_candidate = _is_wechat_dir_candidate_name(item_name) or (
                sys.platform == "darwin" and _is_macos_version_data_dir_name(item_name)
            )
            if not item_is_candidate:
                continue
            if not _contains_wechat_accounts_within(Path(item_path), depth=2):
                continue
            _append_detected_dir(detected_dirs, item_path)
            logger.debug("目录扫描检测成功: %s", item_path)

        # macOS default candidates can already point at the data root even when
        # its version name is unfamiliar to this release.
        if (
            sys.platform == "darwin"
            and _is_macos_wechat_container_path(Path(scan_path))
            and _contains_wechat_account_dirs(Path(scan_path))
        ):
            _append_detected_dir(detected_dirs, scan_path)

    # 策略2：进程内存分析（简化版）
    try:
        process_list = get_process_list()
        process_targets = _wechat_process_targets()
        for pid, process_name in process_list:
            if process_name.lower() in process_targets:
                # 尝试获取进程的工作目录
                try:
                    import psutil
                    proc = psutil.Process(pid)
                    cwd = proc.cwd()
                    # 从进程工作目录向上查找可能的数据目录
                    parent_dirs = [cwd]
                    current = cwd
                    for _ in range(3):  # 向上查找3级目录
                        parent = os.path.dirname(current)
                        if parent != current:
                            parent_dirs.append(parent)
                            current = parent
                        else:
                            break

                    for parent_dir in parent_dirs:
                        for pattern in COMMON_WECHAT_PATTERNS:
                            potential_dir = os.path.join(parent_dir, pattern)
                            if os.path.exists(potential_dir) and has_wxid_directories(potential_dir):
                                _append_detected_dir(detected_dirs, potential_dir)
                                logger.debug("进程分析检测成功: %s", potential_dir)
                except:
                    pass
    except:
        pass

    return detected_dirs


# 删除了所有解密相关函数，解密功能已移至独立的wechat_decrypt.py脚本

def has_wxid_directories(directory):
    """
    检查目录是否包含wxid格式的子目录
    :param directory: 要检查的目录
    :return: 是否包含wxid目录
    """
    try:
        candidate = Path(directory)
        if _is_wechat_account_dir(candidate):
            return True
        for item in os.listdir(directory):
            item_path = os.path.join(directory, item)
            if os.path.isdir(item_path) and _is_wechat_account_dir(Path(item_path)):
                return True
        return False
    except:
        return False


def _is_wechat_account_dir(path: Path) -> bool:
    try:
        if not path.is_dir():
            return False
        name_cf = path.name.casefold()
        if not name_cf or name_cf.startswith(".") or name_cf in _NON_ACCOUNT_DIR_NAMES:
            return False
        if _is_ignored_scan_dir(path):
            return False
        parent_cf = path.parent.name.casefold()
        if parent_cf in _NON_ACCOUNT_PARENT_NAMES:
            return False
        if (path / "db_storage").is_dir():
            return True
        if (path / "FileStorage" / "Image").is_dir() or (path / "FileStorage" / "Image2").is_dir():
            return True
        msg_dir = path / "Msg"
        if msg_dir.is_dir() and (
            (msg_dir / "Multi").is_dir()
            or any(item.is_file() and item.suffix.lower() == ".db" for item in msg_dir.iterdir())
        ):
            return True
        if (path / "Message").is_dir() and (path / "Contact").is_dir():
            return True
        return any(
            item.is_file() and bool(_WECHAT_TOPLEVEL_DB_PATTERN.match(item.name))
            for item in path.iterdir()
        )
    except OSError:
        return False


def _contains_wechat_account_dirs(path: Path) -> bool:
    if _is_ignored_scan_dir(path):
        return False
    if _is_wechat_account_dir(path):
        return True
    try:
        return any(
            _is_wechat_account_dir(child)
            for child in path.iterdir()
            if child.is_dir() and not _is_ignored_scan_dir(child)
        )
    except OSError:
        return False


def detect_wechat_accounts_from_data_root(data_root_path: str | None = None) -> List[Dict[str, Any]]:
    roots = [Path(data_root_path).expanduser()] if data_root_path else [Path(item) for item in auto_detect_wechat_data_dirs()]
    accounts: List[Dict[str, Any]] = []
    seen: set[str] = set()

    for root in roots:
        if _is_ignored_scan_dir(root):
            continue
        candidates: list[Path] = [root] if _is_wechat_account_dir(root) else []
        if not candidates:
            try:
                children = [
                    child
                    for child in root.iterdir()
                    if child.is_dir() and not _is_ignored_scan_dir(child)
                ]
            except OSError:
                children = []
            candidates = [child for child in children if _is_wechat_account_dir(child)]
            if not candidates:
                for child in children:
                    if child.name.casefold() in _NON_ACCOUNT_DIR_NAMES:
                        continue
                    try:
                        candidates.extend(
                            grandchild
                            for grandchild in child.iterdir()
                            if grandchild.is_dir()
                            and not _is_ignored_scan_dir(grandchild)
                            and _is_wechat_account_dir(grandchild)
                        )
                    except OSError:
                        continue

        for account_dir in candidates:
            try:
                key = os.path.normcase(str(account_dir.resolve()))
            except OSError:
                key = os.path.normcase(str(account_dir))
            if key in seen:
                continue
            seen.add(key)
            databases = collect_account_databases(str(account_dir), account_dir.name)
            accounts.append(
                {
                    "account_name": account_dir.name,
                    "backup_dir": None,
                    "data_dir": str(account_dir),
                    "databases": databases,
                    "database_count": len(databases),
                }
            )
    return accounts


def get_wx_dir_by_reg(wxid="all"):
    """
    通过多种方法获取微信目录 - 改进的自动检测
    :param wxid: 微信id，如果为"all"则返回WeChat Files目录，否则返回具体wxid目录
    :return: 微信目录路径
    """
    if not wxid:
        return None

    # 使用新的自动检测方法
    detected_dirs = auto_detect_wechat_data_dirs()

    if not detected_dirs:
        logger.debug("未检测到任何微信数据目录")
        return None

    # 返回第一个检测到的目录
    wx_dir = detected_dirs[0]
    logger.debug("使用检测到的微信目录: %s", wx_dir)

    # 如果指定了具体的wxid，返回wxid目录
    if wxid and wxid != "all":
        wxid_dir = os.path.join(wx_dir, wxid)
        return wxid_dir if os.path.exists(wxid_dir) else None

    return wx_dir if os.path.exists(wx_dir) else None


def detect_wechat_accounts_from_backup(backup_base_path: str = None) -> List[Dict[str, Any]]:
    """
    从指定的备份路径检测微信账号

    Args:
        backup_base_path: 微信文件基础路径，如果为None则自动检测

    Returns:
        账号信息列表，每个账号包含：
        - account_name: 账号名
        - backup_dir: 备份目录路径
        - data_dir: 实际数据目录路径
        - databases: 数据库文件列表
    """
    accounts = []

    # 如果没有指定路径，尝试自动检测
    if backup_base_path is None:
        # 使用自动检测找到包含Backup的路径
        detected_dirs = auto_detect_wechat_data_dirs()
        for detected_dir in detected_dirs:
            # 首先检查直接的Backup目录
            backup_test_dir = os.path.join(detected_dir, "Backup")
            if os.path.exists(backup_test_dir):
                backup_base_path = detected_dir
                break

            # 然后检查子目录中的Backup目录（如xwechat_files/Backup）
            try:
                for subdir in os.listdir(detected_dir):
                    if subdir.startswith(".") or subdir.casefold() in _IGNORED_SCAN_DIR_NAMES:
                        continue
                    subdir_path = os.path.join(detected_dir, subdir)
                    if os.path.isdir(subdir_path):
                        backup_test_dir = os.path.join(subdir_path, "Backup")
                        if os.path.exists(backup_test_dir):
                            backup_base_path = subdir_path
                            break
                if backup_base_path:
                    break
            except (PermissionError, OSError):
                continue

        # 如果还是没找到，返回空列表
        if backup_base_path is None:
            return accounts

    # 检查备份目录
    backup_dir = os.path.join(backup_base_path, "Backup")
    if not os.path.exists(backup_dir):
        return accounts

    try:
        # 遍历备份目录下的所有子文件夹（每个代表一个账号）
        for item in os.listdir(backup_dir):
            if item.startswith("."):
                continue
            account_backup_path = os.path.join(backup_dir, item)
            if not os.path.isdir(account_backup_path):
                continue

            account_name = item

            # 在上级目录中查找对应的实际数据文件夹
            # 命名规则：{账号名}_{随机字符}
            data_dir = None
            try:
                for data_item in os.listdir(backup_base_path):
                    if data_item.startswith("."):
                        continue
                    data_item_path = os.path.join(backup_base_path, data_item)
                    if (os.path.isdir(data_item_path) and
                            data_item.startswith(f"{account_name}_") and
                            data_item != "Backup"):
                        data_dir = data_item_path
                        break
            except (PermissionError, OSError):
                continue

            # 若找不到实际数据目录，需校验备份目录确实属于微信账号（防止把无关程序的 Backup 子目录当成账号）
            if not data_dir:
                backup_path_obj = Path(account_backup_path)
                is_wechat_backup = (
                    account_name.startswith("wxid_")
                    or (backup_path_obj / "BackupFiles").is_dir()
                    or any(
                        p.is_file() and bool(_WECHAT_TOPLEVEL_DB_PATTERN.match(p.name))
                        for p in backup_path_obj.iterdir()
                    )
                )
                if not is_wechat_backup:
                    continue

            # 收集该账号的数据库文件
            databases = []
            if data_dir and os.path.exists(data_dir):
                databases = collect_account_databases(data_dir, account_name)

            account_info = {
                "account_name": account_name,
                "backup_dir": account_backup_path,
                "data_dir": data_dir,
                "databases": databases,
                "database_count": len(databases)
            }

            accounts.append(account_info)

    except (PermissionError, OSError) as e:
        # 如果无法访问备份目录，返回空列表
        pass

    return accounts


def _resolve_login_paths_from_base(provided_path: str) -> Dict[str, str]:
    """
    根据用户提供的路径推断 base_path 和 login_dir。

    兼容三种传入：
    - 直接传 xwechat_files 根目录
    - 传 xwechat_files/all_users
    - 传 xwechat_files/all_users/login
    """
    base_path = provided_path
    login_dir = os.path.join(provided_path, "all_users", "login")

    try:
        norm = os.path.normpath(provided_path)
        last = os.path.basename(norm).lower()
        parent = os.path.dirname(norm)
        parent_last = os.path.basename(parent).lower() if parent else ""

        if last == "login" and parent_last == "all_users":
            # .../xwechat_files/all_users/login -> base_path 为 xwechat_files
            base_path = os.path.dirname(parent)
            login_dir = norm
        elif last == "all_users":
            # .../xwechat_files/all_users -> login_dir 追加 login
            base_path = os.path.dirname(norm)
            login_dir = os.path.join(norm, "login")
        else:
            # 认为传的是 xwechat_files 根
            base_path = norm
            login_dir = os.path.join(norm, "all_users", "login")
    except Exception:
        # 兜底：保持初始推断
        pass

    return {"base_path": base_path, "login_dir": login_dir}


def detect_wechat_accounts_from_login(login_base_path: str = None) -> List[Dict[str, Any]]:
    """
    通过登录信息目录检测微信账号，并映射到实际数据目录。

    Args:
        login_base_path: 可选的微信数据根目录。

    Returns:
        账号信息列表（与 Backup 检测返回结构一致）
    """
    accounts: List[Dict[str, Any]] = []

    # 若用户提供路径，则优先按该路径推断
    if login_base_path:
        paths = _resolve_login_paths_from_base(login_base_path)
        base_path = paths["base_path"]
        login_dir = paths["login_dir"]

        if not os.path.exists(login_dir):
            return accounts
    else:
        # 自动检测：遍历候选根目录，寻找登录信息目录
        base_path = None
        login_dir = None
        detected_dirs = auto_detect_wechat_data_dirs()
        for detected_dir in detected_dirs:
            try:
                test_login = os.path.join(detected_dir, "all_users", "login")
                if os.path.exists(test_login):
                    base_path = detected_dir
                    login_dir = test_login
                    break

                # 也检查一层子目录
                for sub in os.listdir(detected_dir):
                    if sub.startswith(".") or sub.casefold() in _IGNORED_SCAN_DIR_NAMES:
                        continue
                    sub_path = os.path.join(detected_dir, sub)
                    if not os.path.isdir(sub_path):
                        continue
                    test_login = os.path.join(sub_path, "all_users", "login")
                    if os.path.exists(test_login):
                        base_path = sub_path
                        login_dir = test_login
                        break
                if base_path:
                    break
            except (PermissionError, OSError):
                continue

        if not base_path or not login_dir:
            return accounts

    # 枚举 login 目录下的子项，每个子项代表一个账号标识（可能是文件或文件夹）
    try:
        for item in os.listdir(login_dir):
            if item.startswith("."):
                continue
            account_name = item
            account_login_item_path = os.path.join(login_dir, item)
            # 无论是文件还是文件夹，都视为一个账号标识
            if not os.path.exists(account_login_item_path):
                continue
            if os.path.isfile(account_login_item_path) and item.lower().endswith(
                (".tmp", ".log", ".lock", ".txt", ".json", ".ini")
            ):
                continue

            # 在 base_path 下查找以 {account_name}_ 开头的数据目录（与 Backup 规则一致）
            data_dir = None
            try:
                for data_item in os.listdir(base_path):
                    data_item_path = os.path.join(base_path, data_item)
                    if (
                            os.path.isdir(data_item_path)
                            and data_item.startswith(f"{account_name}_")
                            and data_item not in ["Backup", "all_users"]
                    ):
                        data_dir = data_item_path
                        break
            except (PermissionError, OSError):
                pass

            databases = collect_account_databases(data_dir, account_name) if data_dir else []

            accounts.append(
                {
                    "account_name": account_name,
                    "backup_dir": None,
                    "data_dir": data_dir,
                    "databases": databases,
                    "database_count": len(databases),
                }
            )
    except (PermissionError, OSError):
        # 无权限访问时返回已收集的账号
        return accounts

    return accounts


def collect_account_databases(data_dir: str, account_name: str) -> List[Dict[str, Any]]:
    """
    收集指定账号数据目录下的所有数据库文件

    Args:
        data_dir: 账号数据目录
        account_name: 账号名

    Returns:
        数据库文件信息列表
    """
    databases = []

    if not os.path.exists(data_dir):
        return databases

    try:
        # 递归查找所有.db文件
        for root, dirs, files in os.walk(data_dir):
            for file_name in files:
                if not file_name.endswith('.db'):
                    continue

                if should_skip_source_database(file_name):
                    continue

                db_path = os.path.join(root, file_name)

                # 确定数据库类型
                db_type = re.sub(r'\d*\.db$', '', file_name)

                try:
                    file_size = os.path.getsize(db_path)
                except OSError:
                    file_size = 0

                db_info = {
                    "path": db_path,
                    "name": file_name,
                    "type": db_type,
                    "size": file_size,
                    "relative_path": os.path.relpath(db_path, data_dir)
                }

                databases.append(db_info)

    except (PermissionError, OSError):
        pass

    return databases


def detect_wechat_installation(data_root_path: str | None = None) -> Dict[str, Any]:
    """
    检测微信安装情况 - 改进的多账户检测逻辑
    """
    result = {
        "wechat_version": None,
        "platform": "macos" if sys.platform == "darwin" else "windows" if os.name == "nt" else sys.platform,
        "wechat_install_path": None,
        "wechat_exe_path": None,
        "is_running": False,
        "accounts": [],
        "total_accounts": 0,
        "total_databases": 0,
        "detection_errors": [],
        "detection_methods": [],
        # 保持向后兼容性的字段
        "wechat_data_dirs": [],
        "message_dirs": [],
        "databases": [],
        "user_accounts": []
    }

    # 1. 进程检测 - 检测微信是否运行
    result["detection_methods"].append("进程检测")
    process_list = get_process_list()

    process_targets = _wechat_process_targets()
    for pid, process_name in process_list:
        if process_name.lower() in process_targets:
            try:
                exe_path = get_process_exe_path(pid)
                if exe_path:
                    result["wechat_exe_path"] = exe_path
                    if sys.platform == "darwin" and ".app/Contents/MacOS/" in exe_path:
                        result["wechat_install_path"] = exe_path.split("/Contents/MacOS/", 1)[0]
                    else:
                        result["wechat_install_path"] = os.path.dirname(exe_path)
                    result["is_running"] = True
                    result["detection_methods"].append(f"检测到微信进程: {process_name} (PID: {pid})")

                    # 尝试获取版本信息
                    try:
                        if sys.platform == "darwin":
                            info_plist = Path(result["wechat_install_path"]) / "Contents" / "Info.plist"
                            with info_plist.open("rb") as stream:
                                info = plistlib.load(stream)
                            version = str(
                                info.get("CFBundleShortVersionString") or info.get("CFBundleVersion") or ""
                            ).strip()
                        else:
                            import win32api
                            version_info = win32api.GetFileVersionInfo(exe_path, "\\")
                            version = f"{version_info['FileVersionMS'] >> 16}.{version_info['FileVersionMS'] & 0xFFFF}.{version_info['FileVersionLS'] >> 16}.{version_info['FileVersionLS'] & 0xFFFF}"
                        result["wechat_version"] = version
                        result["detection_methods"].append(f"获取到微信版本: {version}")
                    except ImportError:
                        result["detection_errors"].append("win32api库未安装，无法获取版本信息")
                    except Exception as e:
                        result["detection_errors"].append(f"版本获取失败: {e}")
                    break
            except Exception as e:
                result["detection_errors"].append(f"进程信息获取失败: {e}")

    if not result["is_running"]:
        result["detection_methods"].append("未检测到微信进程")
        if sys.platform == "darwin":
            for app_path in (Path("/Applications/WeChat.app"), Path.home() / "Applications" / "WeChat.app"):
                executable = app_path / "Contents" / "MacOS" / "WeChat"
                if not executable.is_file():
                    continue
                result["wechat_install_path"] = str(app_path)
                result["wechat_exe_path"] = str(executable)
                try:
                    with (app_path / "Contents" / "Info.plist").open("rb") as stream:
                        info = plistlib.load(stream)
                    result["wechat_version"] = str(
                        info.get("CFBundleShortVersionString") or info.get("CFBundleVersion") or ""
                    ).strip() or None
                except (OSError, ValueError):
                    pass
                break

    # 2. 使用新的账号检测逻辑：同时支持 Backup 与登录信息目录，并合并结果
    result["detection_methods"].append("多账户检测（多来源合并）")
    try:
        # 支持前端兜底路径：若提供 data_root_path，则两种方式都以该路径为基准
        accounts_from_backup = detect_wechat_accounts_from_backup(
            backup_base_path=data_root_path
        )
        accounts_from_login = detect_wechat_accounts_from_login(
            login_base_path=data_root_path
        )
        accounts_from_data_root = detect_wechat_accounts_from_data_root(data_root_path)

        # 合并账号：按 account_name 去重，优先保留信息更完整者
        account_map: Dict[str, Dict[str, Any]] = {}

        def _account_data_dir_key(value: Any) -> str:
            raw = str(value or "").strip()
            if not raw:
                return ""
            try:
                return os.path.normcase(str(Path(raw).expanduser().resolve()))
            except OSError:
                return os.path.normcase(os.path.normpath(raw))

        def _merge_account(acc: Dict[str, Any]):
            name = acc.get("account_name")
            if not name:
                return
            target_name = name
            incoming_data_key = _account_data_dir_key(acc.get("data_dir"))
            if name not in account_map and incoming_data_key:
                for existing_name, existing in account_map.items():
                    if _account_data_dir_key(existing.get("data_dir")) == incoming_data_key:
                        target_name = existing_name
                        break

            if target_name not in account_map:
                account_map[name] = {
                    "account_name": name,
                    "backup_dir": acc.get("backup_dir"),
                    "data_dir": acc.get("data_dir"),
                    "databases": list(acc.get("databases", [])),
                    "database_count": int(acc.get("database_count", 0)),
                }
            else:
                existing = account_map[target_name]
                if not existing.get("backup_dir") and acc.get("backup_dir"):
                    existing["backup_dir"] = acc.get("backup_dir")
                if not existing.get("data_dir") and acc.get("data_dir"):
                    existing["data_dir"] = acc.get("data_dir")
                # 合并数据库（按 path 去重）
                seen_paths = {d.get("path") for d in existing.get("databases", [])}
                for db in acc.get("databases", []):
                    if db.get("path") not in seen_paths:
                        existing.setdefault("databases", []).append(db)
                        seen_paths.add(db.get("path"))
                existing["database_count"] = len(existing.get("databases", []))

        for acc in accounts_from_backup:
            _merge_account(acc)
        for acc in accounts_from_login:
            _merge_account(acc)
        for acc in accounts_from_data_root:
            _merge_account(acc)

        accounts = list(account_map.values())
        result["accounts"] = accounts
        result["total_accounts"] = len(accounts)

        # 统计总数据库数量
        total_db_count = sum(account.get("database_count", 0) for account in accounts)
        result["total_databases"] = total_db_count

        if accounts:
            result["detection_methods"].append(
                f"检测到 {len(accounts)} 个微信账户（已合并两种来源）"
            )
            result["detection_methods"].append(f"总计 {total_db_count} 个数据库文件")

            # 为每个账户添加详细信息
            for account in accounts:
                account_name = account.get("account_name")
                db_count = account.get("database_count", 0)
                data_dir_status = "已找到" if account.get("data_dir") else "未找到"
                result["detection_methods"].append(
                    f"账户 {account_name}: {db_count} 个数据库, 数据目录{data_dir_status}"
                )
        else:
            result["detection_methods"].append("未检测到微信账户")

        # 填充向后兼容性字段
        for account in accounts:
            if account.get("data_dir"):
                result["wechat_data_dirs"].append(account["data_dir"])
                result["message_dirs"].append(account["data_dir"])
            result["user_accounts"].append(account.get("account_name"))

            # 添加数据库到兼容性列表
            for db in account.get("databases", []):
                result["databases"].append({
                    "path": db["path"],
                    "name": db["name"],
                    "type": db["type"],
                    "size": db["size"],
                    "user": account.get("account_name"),
                    "user_dir": account.get("data_dir"),
                })

    except Exception as e:
        result["detection_errors"].append(f"账户检测失败: {str(e)}")

    # 3. 如果新检测方法没有找到账户，尝试旧的检测方法作为备用
    if not result["accounts"]:
        result["detection_methods"].append("备用检测方法")
        try:
            wx_dir = get_wx_dir_by_reg()
            if wx_dir and os.path.exists(wx_dir):
                result["wechat_data_dirs"].append(wx_dir)
                result["detection_methods"].append(f"通过备用方法找到微信目录: {wx_dir}")

                # 使用旧的检测逻辑
                db_list = get_wx_db(msg_dir=wx_dir)

                # 按账户组织数据库
                account_db_map = {}
                for db_info in db_list:
                    wxid = db_info["wxid"]
                    if wxid not in account_db_map:
                        account_db_map[wxid] = {
                            "account_name": wxid,
                            "backup_dir": None,
                            "data_dir": db_info["wxid_dir"],
                            "databases": [],
                            "database_count": 0
                        }

                    if os.path.exists(db_info["db_path"]):
                        db_entry = {
                            "path": db_info["db_path"],
                            "name": os.path.basename(db_info["db_path"]),
                            "type": db_info["db_type"],
                            "size": os.path.getsize(db_info["db_path"]),
                            "relative_path": os.path.relpath(db_info["db_path"], db_info["wxid_dir"])
                        }
                        account_db_map[wxid]["databases"].append(db_entry)
                        account_db_map[wxid]["database_count"] += 1

                result["accounts"] = list(account_db_map.values())
                result["total_accounts"] = len(result["accounts"])
                result["total_databases"] = sum(account["database_count"] for account in result["accounts"])

                result["detection_methods"].append(f"备用方法检测到 {result['total_accounts']} 个账户")
                result["detection_methods"].append(f"总计 {result['total_databases']} 个数据库文件")
            else:
                result["detection_methods"].append("备用检测方法未找到微信目录")
        except Exception as e:
            result["detection_errors"].append(f"备用检测失败: {str(e)}")

    return result


def detect_current_logged_in_account(base_path: str = None) -> Dict[str, Any]:
    """
    根据 key_info.db 最近活动时间推测账号，global_config 仅作为回退。

    global_config 可能保留上一个登录账号，不能单独证明当前会话。
    """
    if base_path is None:
        detected_dirs = auto_detect_wechat_data_dirs()
        if not detected_dirs:
            return {
                "current_account": None,
                "latest_time": None,
                "source": None,
                "confidence": None,
                "global_config_account": None,
                "message": "未检测到微信数据目录",
            }
        base_path = detected_dirs[0]

    parsed_config = parse_global_config(base_path)
    global_config_account = parsed_config.get("wxid") if parsed_config else None
    latest_time = None
    current_account = None

    possible_login_paths = [
        os.path.join(base_path, "all_users", "login"),
        os.path.join(base_path, "login"),
    ]

    # 也尝试在子目录中查找
    try:
        for item in os.listdir(base_path):
            item_path = os.path.join(base_path, item)
            if os.path.isdir(item_path):
                possible_login_paths.extend([
                    os.path.join(item_path, "all_users", "login"),  # 子目录中的标准路径
                    os.path.join(item_path, "login"),  # 子目录中的备选路径
                ])
    except (PermissionError, OSError):
        pass

    login_dirs = []
    for path in dict.fromkeys(possible_login_paths):
        logger.debug("检查路径: %s", path)
        if os.path.isdir(path):
            login_dirs.append(path)
            logger.debug("找到登录目录: %s", path)

    for login_dir in login_dirs:
        try:
            items = sorted(os.listdir(login_dir))
            logger.debug("登录目录内容: %s", items)
        except (PermissionError, OSError) as e:
            logger.debug("无法访问登录目录: %s，错误: %s", login_dir, e)
            continue

        for item in items:
            item_path = os.path.join(login_dir, item)
            if not os.path.isdir(item_path):
                continue

            key_info_path = os.path.join(item_path, "key_info.db")
            if not os.path.isfile(key_info_path):
                continue

            try:
                activity_paths = [key_info_path, f"{key_info_path}-wal"]
                file_time = max(
                    os.path.getmtime(path)
                    for path in activity_paths
                    if os.path.isfile(path)
                )
                file_datetime = datetime.fromtimestamp(file_time)
                logger.debug("找到 key_info.db 活动: %s，修改时间: %s", key_info_path, file_datetime)

                if latest_time is None or file_time > latest_time:
                    latest_time = file_time
                    current_account = item
                    logger.debug("更新最近活动账号: %s，时间: %s", current_account, file_datetime)
            except OSError as e:
                logger.debug("无法获取文件时间: %s，错误: %s", key_info_path, e)

    if current_account:
        logger.debug("最终结果: 最近活动账号 %s，时间 %s", current_account, latest_time)
        result = {
            "current_account": current_account,
            "latest_time": latest_time,
            "latest_time_formatted": datetime.fromtimestamp(latest_time).isoformat() if latest_time else None,
            "source": "key_info_mtime",
            "confidence": "medium",
            "global_config_account": global_config_account,
            "message": f"根据 key_info.db 最近活动推测账号: {current_account}",
        }
        if current_account == global_config_account:
            result.update({
                "nickname": parsed_config.get("nickname"),
                "avatar": parsed_config.get("avatar"),
            })
        return result

    if global_config_account:
        logger.debug("未找到 key_info.db 活动，回退使用 global_config: %s", global_config_account)
        return {
            "current_account": global_config_account,
            "nickname": parsed_config.get("nickname"),
            "avatar": parsed_config.get("avatar"),
            "latest_time": None,
            "source": "global_config",
            "confidence": "low",
            "global_config_account": global_config_account,
            "message": f"通过 global_config 读取到已保存账号: {global_config_account}",
        }

    logger.debug("最终结果: 未推测到账号")
    return {
        "current_account": None,
        "latest_time": None,
        "source": None,
        "confidence": None,
        "global_config_account": None,
        "message": (
            "未检测到账号活动"
            if login_dirs
            else f"未找到登录信息目录，尝试的路径: {possible_login_paths}"
        ),
    }


def get_wechat_info() -> Dict[str, Any]:
    """获取微信安装和数据库信息

    返回值:
        包含微信信息的字典
    """
    return detect_wechat_installation()
