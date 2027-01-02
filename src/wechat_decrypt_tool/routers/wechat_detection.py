from typing import Optional
import sys
import psutil
from fastapi import APIRouter

from ..logging_config import get_logger
from ..path_fix import PathFixRoute

logger = get_logger(__name__)

router = APIRouter(route_class=PathFixRoute)


@router.get("/api/wechat-detection", summary="详细检测微信安装信息")
async def detect_wechat_detailed(data_root_path: Optional[str] = None):
    """详细检测微信安装信息，包括版本、路径、消息目录、多开在线状态与全部本地可识别微信昵称/头像。"""
    import datetime as _dt
    import os

    logger.info("[account-audit] wechat_detection start: data_root_path=%s", str(data_root_path or ""))
    try:
        from ..chat_accounts import list_chat_account_contexts
        from ..wechat_detection import (
            _strip_account_dir_suffix,
            detect_current_logged_in_account,
            detect_running_wechat_account_pids,
            detect_wechat_installation,
            get_account_last_active_time,
            resolve_all_account_profiles,
        )

        info = detect_wechat_installation(data_root_path=data_root_path)
        accounts = list(info.get("accounts") or [])

        candidate_roots: list[str] = []
        if data_root_path:
            candidate_roots.append(str(data_root_path))
        for acc in accounts:
            dd = str(acc.get("data_dir") or "").strip()
            if dd:
                candidate_roots.append(os.path.dirname(os.path.normpath(dd)))
        dedup_roots = list(dict.fromkeys(r for r in candidate_roots if r))

        # 1) 四级纯本地资料解析（自身库 > 本机跨库好友表 > 严格 global_config > 本地持久化缓存）
        account_names = [str(acc.get("account_name") or "").strip() for acc in accounts]
        resolved_profiles = resolve_all_account_profiles(account_names, dedup_roots)

        # 2) 已接入本软件的账号映射（支持一键直接进入聊天）
        onboarded_by_base: dict[str, dict[str, object]] = {}
        try:
            for ctx in list_chat_account_contexts():
                if not (ctx.has_decrypted_dbs or ctx.db_key_present):
                    continue
                base_c = _strip_account_dir_suffix(ctx.name)
                onboarded_by_base[base_c] = {
                    "account": ctx.name,
                    "has_decrypted_dbs": bool(ctx.has_decrypted_dbs),
                    "db_key_present": bool(ctx.db_key_present),
                    "image_key_present": bool(ctx.image_key_present),
                }
        except Exception:
            pass

        # 3) 多开微信在线主进程 PID 精准绑定（同时识别 3~6 个在线微信）
        online_pids_by_acc = detect_running_wechat_account_pids(accounts, dedup_roots)

        audit_items: list[str] = []
        for acc in accounts:
            acc_name = str(acc.get("account_name") or "").strip()
            base_wxid = _strip_account_dir_suffix(acc_name)
            acc["base_wxid"] = base_wxid

            dd = str(acc.get("data_dir") or "").strip()
            folder_name = os.path.basename(os.path.normpath(dd)) if dd else acc_name
            acc["folder_name"] = folder_name
            acc["dir_suffix"] = (
                folder_name[len(base_wxid) + 1:]
                if folder_name.lower().startswith(base_wxid.lower() + "_")
                else ""
            )

            merged = resolved_profiles.get(acc_name) or {}
            if merged.get("nickname") and not acc.get("nickname"):
                acc["nickname"] = merged["nickname"]
            if merged.get("avatar") and not acc.get("avatar"):
                acc["avatar"] = merged["avatar"]
            if merged.get("alias") and not acc.get("alias"):
                acc["alias"] = merged["alias"]
            if merged.get("remark") and not acc.get("remark"):
                acc["remark"] = merged["remark"]
            acc["profile_source"] = str(merged.get("profile_source") or ("existing" if acc.get("nickname") else "none"))

            pids = online_pids_by_acc.get(acc_name) or []
            acc["logged_in_pids"] = pids
            acc["is_logged_in"] = bool(pids)

            last_ts = get_account_last_active_time(acc_name, dd or None, dedup_roots)
            acc["last_active_time"] = last_ts
            acc["last_active_formatted"] = (
                _dt.datetime.fromtimestamp(last_ts).strftime("%Y-%m-%d %H:%M")
                if last_ts
                else None
            )

            onb = onboarded_by_base.get(base_wxid)
            acc["is_onboarded"] = bool(onb)
            acc["onboarded_account"] = str(onb["account"]) if onb else ""
            acc["has_image_key"] = bool(onb.get("image_key_present")) if onb else False

            audit_items.append(
                f"{acc_name}(folder={folder_name},nick={acc.get('nickname') or '-'},alias={acc.get('alias') or '-'},"
                f"src={acc.get('profile_source')},online_pids={pids},onboarded={bool(onb)})"
            )

        # 检测当前登录账号（若有真实在线进程句柄，优先取在线且最近活跃的账号，标记为 live_session）
        current_account_info = detect_current_logged_in_account(data_root_path)
        online_accounts = [a for a in accounts if a.get("is_logged_in")]
        if online_accounts:
            best_online = max(online_accounts, key=lambda a: float(a.get("last_active_time") or 0.0))
            current_account_info = {
                "current_account": best_online.get("base_wxid") or best_online.get("account_name"),
                "matched_folder": best_online.get("account_name"),
                "nickname": best_online.get("nickname"),
                "avatar": best_online.get("avatar"),
                "latest_time": best_online.get("last_active_time"),
                "latest_time_formatted": best_online.get("last_active_formatted"),
                "source": "live_session",
                "confidence": "high",
                "logged_in_pids": best_online.get("logged_in_pids") or [],
                "online_account_count": len(online_accounts),
                "message": f"检测到 {len(online_accounts)} 个电脑端当前已登录微信账号",
            }
        elif current_account_info and current_account_info.get("current_account"):
            base_wxid = current_account_info["current_account"]
            current_account_info["matched_folder"] = base_wxid
            for acc in accounts:
                acc_name = acc["account_name"]
                if acc_name == base_wxid or acc_name.startswith(f"{base_wxid}_"):
                    current_account_info["matched_folder"] = acc_name
                    if acc.get("nickname") and not current_account_info.get("nickname"):
                        current_account_info["nickname"] = acc["nickname"]
                    if acc.get("avatar") and not current_account_info.get("avatar"):
                        current_account_info["avatar"] = acc["avatar"]
                    break

        info["current_account"] = current_account_info

        stats = {
            "total_databases": len(info["databases"]),
            "total_user_accounts": len(info["user_accounts"]),
            "total_message_dirs": len(info["message_dirs"]),
            "online_wechat_accounts": len(online_accounts),
            "has_wechat_installed": info["wechat_install_path"] is not None,
            "detection_time": _dt.datetime.now().isoformat(),
        }

        logger.info(
            "[account-audit] wechat_detection_complete: total=%s dbs=%s online=%s details=[%s]",
            stats["total_user_accounts"],
            stats["total_databases"],
            len(online_accounts),
            "; ".join(audit_items),
        )

        return {
            "status": "success",
            "data": info,
            "statistics": stats,
        }
    except Exception as e:
        logger.exception("微信检测失败")
        return {
            'status': 'error',
            'error': str(e),
            'data': None,
            'statistics': None,
        }


@router.get("/api/current-account", summary="检测当前登录账号")
async def detect_current_account(data_root_path: Optional[str] = None):
    """检测当前登录的微信账号"""
    logger.info("开始检测当前登录账号")
    try:
        from ..wechat_detection import detect_current_logged_in_account

        result = detect_current_logged_in_account(data_root_path)

        logger.info(f"当前账号检测完成: {result.get('message', '无结果')}")

        return {
            'status': 'success',
            'data': result,
        }
    except Exception as e:
        logger.exception("当前账号检测失败")
        return {
            'status': 'error',
            'error': str(e),
            'data': None,
        }


@router.get("/api/wechat/status", summary="检查微信运行状态")
async def check_wechat_status():
    """
    检查系统微信主进程状态
    逻辑：
    1. 匹配进程名 Weixin.exe 或 WeChat.exe
    2. 校验命令行必须包含 exe 名称（排除崩溃后的残留/无效进程）
    3. 在有效进程中选择命令行最短的一个作为主进程
    """
    process_name_targets = ["WeChat"] if sys.platform == "darwin" else ["Weixin.exe", "WeChat.exe"]

    wx_status = {
        "is_running": False,
        "pid": None,
        "exe_path": None,
        "memory_usage_mb": 0.0
    }

    try:
        candidates = []

        for proc in psutil.process_iter(['pid', 'name', 'exe', 'memory_info', 'cmdline']):
            try:
                p_name = proc.info.get('name')
                if p_name and str(p_name).casefold() in {name.casefold() for name in process_name_targets}:
                    # 获取命令行并合并为字符串
                    cmdline_list = proc.info.get('cmdline') or []
                    cmdline_str = " ".join(cmdline_list).lower()

                    if (
                        sys.platform == "darwin"
                        or any(target.lower() in cmdline_str for target in process_name_targets)
                    ):
                        candidates.append({
                            "pid": proc.info['pid'],
                            "exe_path": proc.info['exe'],
                            "cmd_len": len(cmdline_str),
                            "memory_info": proc.info['memory_info']
                        })
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue

        if candidates:
            main_proc = min(candidates, key=lambda x: x['cmd_len'])

            wx_status["is_running"] = True
            wx_status["pid"] = main_proc["pid"]
            wx_status["exe_path"] = main_proc["exe_path"]

            mem = main_proc["memory_info"]
            if mem:
                wx_status["memory_usage_mb"] = round(mem.rss / (1024 * 1024), 2)

        return {
            "status": 0,
            "errmsg": "ok",
            "wx_status": wx_status
        }

    except Exception as e:
        return {
            "status": -1,
            "errmsg": f"检查微信主进程失败: {str(e)}",
            "wx_status": wx_status
        }
