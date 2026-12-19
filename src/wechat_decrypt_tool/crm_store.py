from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .app_paths import get_output_dir

CUSTOMER_POOLS: list[dict[str, str]] = [
    {"id": "nurture", "label": "培育池", "desc": "新加/有意向客户，持续培育信任与需求"},
    {"id": "activate", "label": "激活池", "desc": "沉默老客户，用历史细节与时间节点唤醒"},
    {"id": "repurchase", "label": "复购池", "desc": "已成交客户，促使用起来与续费转介绍"},
    {"id": "care", "label": "关怀池", "desc": "高净值/高价值客户，低频高质深度关怀"},
    {"id": "long_term", "label": "长期跟进池", "desc": "有需求但不着急，按时间线长线推进"},
    {"id": "dnd", "label": "勿扰池", "desc": "大 KA 客户，只线下/关键节点维护，硬隔离不生成营销推荐"},
    {"id": "acquaintance", "label": "熟人池", "desc": "亲友/家人/同事，硬隔离不进入营销雷达与推荐"},
]
VALID_POOL_IDS = {p["id"] for p in CUSTOMER_POOLS}
HARD_ISOLATED_POOLS = {"dnd", "acquaintance"}

JOURNEY_STAGES: list[dict[str, str]] = [
    {"id": "new_icebreak", "label": "新加破冰", "order": "1"},
    {"id": "diagnose", "label": "需求诊断", "order": "2"},
    {"id": "quoted", "label": "方案报价", "order": "3"},
    {"id": "closing", "label": "临门成交", "order": "4"},
    {"id": "won", "label": "已成交复购", "order": "5"},
    {"id": "dormant", "label": "沉默待激活", "order": "6"},
]
VALID_STAGE_IDS = {s["id"] for s in JOURNEY_STAGES}

# 互斥意向分层（与 7 大客户池 / 6 阶段旅途正交，供 AI 自动分层与标签体系使用）
INTENT_TIERS: list[dict[str, str]] = [
    {"id": "A_high", "label": "A类高意向", "desc": "预算与时间明确，近期可推进成交"},
    {"id": "B_following", "label": "B类跟进中", "desc": "有需求正在了解，持续培育信任"},
    {"id": "C_observing", "label": "C类观望", "desc": "需求模糊或价格敏感，低频案例种草"},
    {"id": "won", "label": "D已成交", "desc": "已成交客户，售后关怀与复购转介绍"},
    {"id": "invalid", "label": "E无效/勿扰", "desc": "非客户/明确拒绝/勿扰，停止自动触达"},
]
VALID_INTENT_TIER_IDS = {t["id"] for t in INTENT_TIERS}

MEMORY_CATEGORIES: list[dict[str, str]] = [
    {"id": "fact", "label": "硬事实", "desc": "身份、户型、行业、预算、家庭成员等客观背景"},
    {"id": "concern", "label": "顾虑痛点", "desc": "客户明确表达过的担心、异议或卡点"},
    {"id": "promise", "label": "历史承诺", "desc": "我方或对方答应过但尚未完全兑现的事项"},
    {"id": "time_anchor", "label": "时间锚", "desc": "交房、婚期、开学、孕周、续约等可动态算日子的节点"},
    {"id": "taboo", "label": "否定偏好/禁忌", "desc": "不喜欢语音、讨厌催单、怕甲醛、忌讳某话题等雷区"},
]
VALID_MEMORY_CATEGORIES = {m["id"] for m in MEMORY_CATEGORIES}

FORBIDDEN_OPENING_PHRASES = [
    "在吗",
    "在不在",
    "忙吗",
    "忙不忙",
    "考虑得怎么样",
    "考虑的怎么样",
    "最近有活动",
    "最近有优惠",
    "限时优惠",
    "立减",
]

REJECT_REASONS = [
    {"id": "data_gap", "label": "数据缺口"},
    {"id": "rule_false_positive", "label": "规则误判"},
    {"id": "bad_timing", "label": "时机不对"},
    {"id": "weak_content", "label": "内容不中"},
    {"id": "kb_error", "label": "知识错误"},
    {"id": "handoff_false_positive", "label": "接管误判"},
]

DEFAULT_HANDOFF_TRIGGERS: list[dict[str, Any]] = [
    {
        "id": "meetup",
        "label": "要求见面 / 到店 / 上门",
        "keywords": ["见面", "到店", "上门", "来公司", "约见", "过去看看", "地址发我", "碰个面"],
    },
    {
        "id": "payment",
        "label": "准备付款 / 问定金与账号",
        "keywords": ["定金", "打款", "收款码", "怎么付", "对公账户", "转账", "开发票", "下单链接"],
    },
    {
        "id": "contract",
        "label": "涉及合同条款或售后承诺",
        "keywords": ["合同", "协议", "盖章", "违约", "退款", "保修", "质保", "包赔", "承诺书"],
    },
    {
        "id": "complaint",
        "label": "客户情绪激动或投诉",
        "keywords": ["投诉", "骗子", "垃圾", "退钱", "报警", "12315", "挂你们", "太差了", "差评"],
    },
    {
        "id": "discount_floor",
        "label": "极限砍价 / 试探底价",
        "keywords": ["最低多少", "底价", "便宜点", "打几折", "再少点", "隔壁才", "别人家只要"],
    },
]


def _db_path(root: Path | None = None) -> Path:
    base = Path(root) if root is not None else get_output_dir()
    path = base / "ai" / "ai.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _connect(root: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(str(_db_path(root)), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    _ensure_schema(conn)
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS crm_contacts (
            account TEXT NOT NULL,
            username TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT '',
            avatar TEXT NOT NULL DEFAULT '',
            pool TEXT NOT NULL DEFAULT 'nurture',
            journey_stage TEXT NOT NULL DEFAULT 'new_icebreak',
            tags_json TEXT NOT NULL DEFAULT '[]',
            milestone_text TEXT NOT NULL DEFAULT '',
            milestone_date TEXT NOT NULL DEFAULT '',
            next_touch_at INTEGER NOT NULL DEFAULT 0,
            last_touch_at INTEGER NOT NULL DEFAULT 0,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY (account, username)
        );
        CREATE INDEX IF NOT EXISTS idx_crm_contacts_pool
            ON crm_contacts(account, pool, updated_at DESC);

        CREATE TABLE IF NOT EXISTS crm_guardrails (
            account TEXT PRIMARY KEY,
            price_floor_rule TEXT NOT NULL DEFAULT '',
            forbidden_promises TEXT NOT NULL DEFAULT '',
            handoff_triggers_json TEXT NOT NULL DEFAULT '[]',
            updated_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS crm_memories (
            id TEXT PRIMARY KEY,
            account TEXT NOT NULL,
            username TEXT NOT NULL,
            category TEXT NOT NULL,
            content TEXT NOT NULL,
            quote TEXT NOT NULL DEFAULT '',
            anchor_id TEXT NOT NULL DEFAULT '',
            msg_time INTEGER NOT NULL DEFAULT 0,
            target_date TEXT NOT NULL DEFAULT '',
            confidence TEXT NOT NULL DEFAULT 'medium',
            status TEXT NOT NULL DEFAULT 'pending_confirm',
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_crm_memories_user
            ON crm_memories(account, username, status, category);

        CREATE TABLE IF NOT EXISTS crm_snooze_rules (
            account TEXT NOT NULL,
            username TEXT NOT NULL,
            snooze_until INTEGER NOT NULL DEFAULT 0,
            reason TEXT NOT NULL DEFAULT '',
            updated_at INTEGER NOT NULL,
            PRIMARY KEY (account, username)
        );

        CREATE TABLE IF NOT EXISTS crm_content_assets (
            id TEXT PRIMARY KEY,
            account TEXT NOT NULL,
            title TEXT NOT NULL,
            stance TEXT NOT NULL DEFAULT '价值洞察',
            stage TEXT NOT NULL DEFAULT '',
            pool TEXT NOT NULL DEFAULT '',
            channel TEXT NOT NULL DEFAULT '1v1',
            body TEXT NOT NULL,
            used_count INTEGER NOT NULL DEFAULT 0,
            reply_count INTEGER NOT NULL DEFAULT 0,
            progress_count INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'active',
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_crm_content_assets_acc
            ON crm_content_assets(account, status, updated_at DESC);

        CREATE TABLE IF NOT EXISTS crm_touch_logs (
            id TEXT PRIMARY KEY,
            account TEXT NOT NULL,
            username TEXT NOT NULL,
            display_name TEXT NOT NULL DEFAULT '',
            channel TEXT NOT NULL DEFAULT '1v1',
            action_type TEXT NOT NULL DEFAULT 'nba',
            content_snapshot TEXT NOT NULL DEFAULT '',
            asset_id TEXT NOT NULL DEFAULT '',
            outcome TEXT NOT NULL DEFAULT 'sent',
            reject_reason TEXT NOT NULL DEFAULT '',
            redline_hit INTEGER NOT NULL DEFAULT 0,
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_crm_touch_logs_acc
            ON crm_touch_logs(account, created_at DESC);

        CREATE TABLE IF NOT EXISTS crm_silent_config (
            account TEXT PRIMARY KEY,
            master_enabled INTEGER NOT NULL DEFAULT 1,
            rules_json TEXT NOT NULL DEFAULT '[]',
            updated_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS crm_journey_sops (
            account TEXT PRIMARY KEY,
            sops_json TEXT NOT NULL DEFAULT '{}',
            updated_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS crm_journey_completions (
            account TEXT NOT NULL,
            username TEXT NOT NULL,
            stage TEXT NOT NULL,
            step_id TEXT NOT NULL,
            completed_at INTEGER NOT NULL,
            PRIMARY KEY (account, username, stage, step_id)
        );

        CREATE TABLE IF NOT EXISTS crm_tag_locks (
            account TEXT NOT NULL,
            username TEXT NOT NULL,
            field TEXT NOT NULL,
            locked INTEGER NOT NULL DEFAULT 1,
            updated_at INTEGER NOT NULL,
            PRIMARY KEY (account, username, field)
        );

        CREATE TABLE IF NOT EXISTS crm_tag_audit (
            id TEXT PRIMARY KEY,
            account TEXT NOT NULL,
            username TEXT NOT NULL,
            field TEXT NOT NULL,
            source TEXT NOT NULL,
            before_json TEXT NOT NULL DEFAULT '{}',
            after_json TEXT NOT NULL DEFAULT '{}',
            reason TEXT NOT NULL DEFAULT '',
            evidence_quote TEXT NOT NULL DEFAULT '',
            confidence TEXT NOT NULL DEFAULT '',
            applied INTEGER NOT NULL DEFAULT 1,
            created_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_crm_tag_audit_account_time
            ON crm_tag_audit(account, created_at DESC);
        """
    )
    # 增量迁移：为 crm_guardrails 补充自定义分层提示词字段
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(crm_guardrails)").fetchall()}
    if "classify_prompt" not in cols:
        conn.execute("ALTER TABLE crm_guardrails ADD COLUMN classify_prompt TEXT NOT NULL DEFAULT ''")
    # 增量迁移：为 crm_contacts 补充 stage_entered_at（进入当前旅途阶段的时间戳，用于自动计算第 N 天 SOP）
    c_cols = {r["name"] for r in conn.execute("PRAGMA table_info(crm_contacts)").fetchall()}
    if "stage_entered_at" not in c_cols:
        conn.execute("ALTER TABLE crm_contacts ADD COLUMN stage_entered_at INTEGER NOT NULL DEFAULT 0")
    # Phase 2 增量迁移：互斥意向分层 + 人工标签 / AI 标签双层存储
    if "intent_tier" not in c_cols:
        conn.execute("ALTER TABLE crm_contacts ADD COLUMN intent_tier TEXT NOT NULL DEFAULT ''")
    if "manual_tags_json" not in c_cols:
        conn.execute("ALTER TABLE crm_contacts ADD COLUMN manual_tags_json TEXT NOT NULL DEFAULT '[]'")
    if "ai_tags_json" not in c_cols:
        conn.execute("ALTER TABLE crm_contacts ADD COLUMN ai_tags_json TEXT NOT NULL DEFAULT '[]'")
    conn.commit()


DEFAULT_JOURNEY_SOPS: dict[str, list[dict[str, Any]]] = {
    "new_icebreak": [
        {"id": "ni_d0", "dayOffset": 0, "title": "D0 欢迎与轻破冰", "channel": "1v1", "content": "您好，刚通过好友先打个招呼，后续有需要随时找我，不打扰您。"},
        {"id": "ni_d1", "dayOffset": 1, "title": "D1 送一份避坑清单", "channel": "1v1", "content": "顺手发您一份我们整理的常见避坑清单，哪怕暂时用不上留着参考也挺省心。"},
        {"id": "ni_d3", "dayOffset": 3, "title": "D3 同类客户真实案例", "channel": "1v1", "content": "想起您之前关注的方向，刚好有个同情况的落地案例发您看下效果。"},
        {"id": "ni_d7", "dayOffset": 7, "title": "D7 温和摸底需求", "channel": "1v1", "content": "您这边目前大概计划什么时间推进？我提前帮您留个时间线，不着急定。"},
    ],
    "diagnose": [
        {"id": "dg_d1", "dayOffset": 1, "title": "D1 确认核心痛点", "channel": "1v1", "content": "把咱们上次聊的几个核心诉求帮您理了一下，您看还有没有漏掉的？"},
        {"id": "dg_d3", "dayOffset": 3, "title": "D3 对应场景对比参考", "channel": "1v1", "content": "按您的情况挑了 2 套最稳妥的对比方案，先给您看个大概方向。"},
        {"id": "dg_d7", "dayOffset": 7, "title": "D7 邀约详细方案/测算", "channel": "1v1", "content": "如果您方便的话，我这周帮您把具体方案和预算明细列出来？"},
    ],
    "quoted": [
        {"id": "qt_d1", "dayOffset": 1, "title": "D1 报价拆解与答疑", "channel": "1v1", "content": "昨天的报价单您看有没有哪项不太清楚，我可以一项项帮您拆开讲。"},
        {"id": "qt_d3", "dayOffset": 3, "title": "D3 化解顾虑/备选降阶", "channel": "1v1", "content": "如果预算或周期有顾虑，我们也可以先做轻量版把最关键的部分跑起来。"},
        {"id": "qt_d7", "dayOffset": 7, "title": "D7 轻推进确认时间线", "channel": "1v1", "content": "不催您定，只是帮您看下排期节点，您大概打算这月还是下月启动？"},
    ],
    "closing": [
        {"id": "cl_d1", "dayOffset": 1, "title": "D1 确认交付时间线", "channel": "1v1", "content": "把启动后的每一步交付节点发您确认下，确保咱们预期完全对齐。"},
        {"id": "cl_d3", "dayOffset": 3, "title": "D3 敲定细节与签约", "channel": "1v1", "content": "合同和售后保障条款我都核对好了，您看什么时候方便最终确认下？"},
    ],
    "won": [
        {"id": "wn_d7", "dayOffset": 7, "title": "D7 交付使用回访", "channel": "1v1", "content": "这周用下来体验怎么样？有任何不顺手的地方随时跟我说，我第一时间帮您处理。"},
        {"id": "wn_d30", "dayOffset": 30, "title": "D30 满月效果关怀", "channel": "1v1", "content": "转眼满一个月啦，顺口问下目前效果还满意吗？有新需求随时喊我。"},
        {"id": "wn_d90", "dayOffset": 90, "title": "D90 老客复购/转介绍", "channel": "1v1", "content": "最近刚好上了老客专属升级权益，顺便问下身边有朋友需要的话也可以帮着引荐下。"},
    ],
    "dormant": [
        {"id": "dm_d1", "dayOffset": 1, "title": "D1 四零件记忆破冰", "channel": "1v1", "content": "（建议点中栏「生成四零件破冰」，结合历史细节+算日子+轻价值+退让句发送）"},
        {"id": "dm_d7", "dayOffset": 7, "title": "D7 轻价值资料二次触达", "channel": "1v1", "content": "整理了一份最新行业参考资料发您留存，不用回复，需要时随时找我。"},
    ],
}


DEFAULT_CLASSIFY_PROMPT = (
    "你是私域 CRM 客户分层专家。今天是 {today}。请根据下方我与「{display_name}」的聊天记录，"
    "判断其所属的私域客户池、客户旅途阶段、3~5个高价值标签，以及对方提过的关键时间节点。\n"
    "pool 可选值：\n"
    "- nurture（培育池）：新加/有意向客户，持续培育信任\n"
    "- activate（激活池）：沉默老客户，需要用历史细节/算日子破冰\n"
    "- repurchase（复购池）：已成交客户，促使用起来与二次复购\n"
    "- care（关怀池）：高净值/高价值老客户，低频高质感关怀\n"
    "- long_term（长期跟进池）：有需求但不着急，按未来时间线跟进\n"
    "- dnd（勿扰池）：大KA/明确表示不需要/只走线下，硬隔离\n"
    "- acquaintance（熟人池）：亲友/同事/非商业联系人，硬隔离\n"
    "journeyStage 可选值：new_icebreak(新加破冰), diagnose(需求诊断), quoted(方案报价), closing(临门成交), won(已成交复购), dormant(沉默待激活)\n"
    "请严格依据真实聊天内容判断，严禁臆测；尽量输出具体、可复用的业务标签。"
)

DEFAULT_SILENT_RULES: list[dict[str, Any]] = [
    {"id": "30m", "label": "沉默 30 分钟", "minutes": 30, "enabled": True, "strategy": "刚聊一半突然没回，先轻提醒不逼单", "template": ""},
    {"id": "4h", "label": "沉默 4 小时", "minutes": 240, "enabled": False, "strategy": "半天未回，补一个轻价值资料或帮对方省事的选项", "template": ""},
    {"id": "3d", "label": "沉默 3 天", "minutes": 4320, "enabled": True, "strategy": "3天未联系，用上次聊到的具体细节+退让句自然衔接", "template": ""},
    {"id": "7d", "label": "沉默 7 天", "minutes": 10080, "enabled": False, "strategy": "一周未联系，结合客户痛点发一份避坑清单或案例", "template": ""},
    {"id": "15d", "label": "沉默 15 天", "minutes": 21600, "enabled": True, "strategy": "半月沉默老客，用四零件公式（事实+算账+轻价值+退让）破冰", "template": ""},
    {"id": "22d", "label": "沉默 22 天", "minutes": 31680, "enabled": False, "strategy": "三周沉默，换一个轻松角度分享近况或实用资料", "template": ""},
    {"id": "30d", "label": "沉默 30 天", "minutes": 43200, "enabled": True, "strategy": "满月沉默，翻一年历史算日子节点激活", "template": ""},
    {"id": "60d", "label": "沉默 60 天", "minutes": 86400, "enabled": False, "strategy": "两月沉默，先给不买也有用的干货重新建立好感", "template": ""},
    {"id": "180d", "label": "沉默 180 天", "minutes": 259200, "enabled": False, "strategy": "半年老客，用历史记忆点温和问候+留退路", "template": ""},
]

NON_CUSTOMER_USERNAMES = {
    "filehelper",
    "weixin",
    "fmessage",
    "newsapp",
    "qmessage",
    "tmessage",
    "floatbottle",
    "medianote",
    "qqmail",
    "mphelper",
    "brandsessionholder",
    "notifymessage",
    "exmail_tool",
    "weibo",
    "qqsync",
    "voiceinputapp",
    "lbsapp",
    "shakeapp",
    "officialaccounts",
    "service_notification",
}


def is_non_customer_account(username: str, display_name: str = "") -> bool:
    """Filter out WeChat system/helper/official accounts that should never enter private-domain customer pools."""
    u = str(username or "").strip().lower()
    if not u:
        return True
    if u in NON_CUSTOMER_USERNAMES:
        return True
    if u.startswith("gh_") or u.startswith("brandservice") or u.endswith("@kefu.openim") or u.endswith("@app"):
        return True
    name = str(display_name or "").strip()
    if name in {"文件传输助手", "微信团队", "服务通知", "微信支付", "腾讯新闻"}:
        return True
    return False


def _compute_milestone_days(date_str: str, now_ts: int | None = None) -> int | None:
    s = str(date_str or "").strip()
    if not s:
        return None
    try:
        dt = datetime.strptime(s[:10], "%Y-%m-%d")
        now_dt = datetime.fromtimestamp(int(now_ts or time.time())).replace(hour=0, minute=0, second=0, microsecond=0)
        return (dt - now_dt).days
    except Exception:
        return None


def _row_to_contact(row: sqlite3.Row, now_ts: int | None = None) -> dict[str, Any]:
    keys = row.keys()
    try:
        tags = json.loads(row["tags_json"] or "[]")
        if not isinstance(tags, list):
            tags = []
    except Exception:
        tags = []
    manual_tags: list[str] = []
    ai_tags: list[str] = []
    if "manual_tags_json" in keys:
        try:
            manual_tags = json.loads(row["manual_tags_json"] or "[]")
            if not isinstance(manual_tags, list):
                manual_tags = []
        except Exception:
            manual_tags = []
    if "ai_tags_json" in keys:
        try:
            ai_tags = json.loads(row["ai_tags_json"] or "[]")
            if not isinstance(ai_tags, list):
                ai_tags = []
        except Exception:
            ai_tags = []
    if not manual_tags and not ai_tags and tags:
        # Legacy rows before Phase 2: treat existing tags as manual
        manual_tags = tags
    intent = str(row["intent_tier"] or "").strip() if "intent_tier" in keys else ""
    m_date = str(row["milestone_date"] or "")
    return {
        "account": row["account"],
        "username": row["username"],
        "displayName": row["display_name"] or row["username"],
        "avatar": row["avatar"] or "",
        "pool": row["pool"] if row["pool"] in VALID_POOL_IDS else "nurture",
        "journeyStage": row["journey_stage"] if row["journey_stage"] in VALID_STAGE_IDS else "new_icebreak",
        "intentTier": intent if intent in VALID_INTENT_TIER_IDS else "",
        "tags": [str(t).strip() for t in tags if str(t).strip()],
        "manualTags": [str(t).strip() for t in manual_tags if str(t).strip()],
        "aiTags": [str(t).strip() for t in ai_tags if str(t).strip()],
        "milestoneText": row["milestone_text"] or "",
        "milestoneDate": m_date,
        "milestoneDaysLeft": _compute_milestone_days(m_date, now_ts=now_ts),
        "nextTouchAt": int(row["next_touch_at"] or 0),
        "lastTouchAt": int(row["last_touch_at"] or 0),
        "stageEnteredAt": int(row["stage_entered_at"] or row["updated_at"] or 0) if "stage_entered_at" in keys else int(row["updated_at"] or 0),
        "updatedAt": int(row["updated_at"] or 0),
    }


def list_crm_contacts(account: str, *, pool: str = "", stage: str = "", root: Path | None = None) -> list[dict[str, Any]]:
    now_ts = int(time.time())
    with _connect(root) as conn:
        clauses = ["account=?"]
        params: list[Any] = [account]
        if pool and pool in VALID_POOL_IDS:
            clauses.append("pool=?")
            params.append(pool)
        if stage and stage in VALID_STAGE_IDS:
            clauses.append("journey_stage=?")
            params.append(stage)
        rows = conn.execute(
            f"SELECT * FROM crm_contacts WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC",
            tuple(params),
        ).fetchall()
    return [_row_to_contact(r, now_ts=now_ts) for r in rows]


def get_crm_contacts_map(account: str, root: Path | None = None) -> dict[str, dict[str, Any]]:
    return {c["username"]: c for c in list_crm_contacts(account, root=root)}


def get_crm_contact(account: str, username: str, root: Path | None = None) -> dict[str, Any] | None:
    with _connect(root) as conn:
        row = conn.execute(
            "SELECT * FROM crm_contacts WHERE account=? AND username=?",
            (account, username),
        ).fetchone()
    return _row_to_contact(row) if row else None


def delete_crm_contact(account: str, username: str, *, clear_memories: bool = False, root: Path | None = None) -> bool:
    """Remove a contact from private-domain CRM pools (never touches original WeChat chat DB)."""
    u = str(username or "").strip()
    if not u:
        return False
    with _connect(root) as conn:
        cur = conn.execute("DELETE FROM crm_contacts WHERE account=? AND username=?", (account, u))
        conn.execute("DELETE FROM crm_snooze_rules WHERE account=? AND username=?", (account, u))
        if clear_memories:
            conn.execute("DELETE FROM crm_memories WHERE account=? AND username=?", (account, u))
        # Also detach persona subject if present so the contact completely disappears from the CRM 7-pool list
        try:
            conn.execute("DELETE FROM persona_subjects WHERE account=? AND username=?", (account, u))
        except Exception:
            pass
        conn.commit()
    return cur.rowcount > 0 or True


def batch_delete_crm_contacts(account: str, usernames: list[str], *, clear_memories: bool = False, root: Path | None = None) -> int:
    count = 0
    for raw in usernames:
        u = str(raw or "").strip()
        if not u:
            continue
        delete_crm_contact(account, u, clear_memories=clear_memories, root=root)
        count += 1
    return count


def get_silent_rules(account: str, root: Path | None = None) -> dict[str, Any]:
    with _connect(root) as conn:
        row = conn.execute("SELECT * FROM crm_silent_config WHERE account=?", (account,)).fetchone()
    if not row:
        return {
            "account": account,
            "masterEnabled": True,
            "rules": [dict(r) for r in DEFAULT_SILENT_RULES],
            "updatedAt": 0,
        }
    try:
        rules = json.loads(row["rules_json"] or "[]")
        if not isinstance(rules, list) or not rules:
            rules = [dict(r) for r in DEFAULT_SILENT_RULES]
    except Exception:
        rules = [dict(r) for r in DEFAULT_SILENT_RULES]
    return {
        "account": row["account"],
        "masterEnabled": bool(row["master_enabled"]),
        "rules": rules,
        "updatedAt": int(row["updated_at"] or 0),
    }


def save_silent_rules(
    account: str,
    *,
    master_enabled: bool = True,
    rules: list[dict[str, Any]] | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    now = int(time.time())
    clean_rules: list[dict[str, Any]] = []
    for idx, r in enumerate(rules or DEFAULT_SILENT_RULES):
        if not isinstance(r, dict):
            continue
        mins = max(5, int(r.get("minutes") or 30))
        rid = str(r.get("id") or f"custom_{mins}m_{idx}").strip()[:40]
        label = str(r.get("label") or f"沉默 {mins} 分钟").strip()[:40]
        clean_rules.append(
            {
                "id": rid,
                "label": label,
                "minutes": mins,
                "enabled": bool(r.get("enabled", False)),
                "strategy": str(r.get("strategy") or "").strip()[:240],
                "template": str(r.get("template") or "").strip()[:600],
            }
        )
    clean_rules.sort(key=lambda x: x["minutes"])
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO crm_silent_config (account, master_enabled, rules_json, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(account) DO UPDATE SET
                master_enabled=excluded.master_enabled,
                rules_json=excluded.rules_json,
                updated_at=excluded.updated_at
            """,
            (account, 1 if master_enabled else 0, json.dumps(clean_rules, ensure_ascii=False), now),
        )
        conn.commit()
    return get_silent_rules(account, root=root)


def upsert_crm_contact(
    account: str,
    username: str,
    *,
    display_name: str | None = None,
    avatar: str | None = None,
    pool: str | None = None,
    journey_stage: str | None = None,
    intent_tier: str | None = None,
    tags: list[str] | None = None,
    manual_tags: list[str] | None = None,
    ai_tags: list[str] | None = None,
    milestone_text: str | None = None,
    milestone_date: str | None = None,
    next_touch_at: int | None = None,
    last_touch_at: int | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    now = int(time.time())
    with _connect(root) as conn:
        cur = conn.execute(
            "SELECT * FROM crm_contacts WHERE account=? AND username=?",
            (account, username),
        ).fetchone()
        cur_dict = _row_to_contact(cur) if cur else {}
        next_pool = pool if (pool and pool in VALID_POOL_IDS) else cur_dict.get("pool", "nurture")
        next_stage = (
            journey_stage
            if (journey_stage and journey_stage in VALID_STAGE_IDS)
            else cur_dict.get("journeyStage", "new_icebreak")
        )
        prev_tier = cur_dict.get("intentTier", "")
        if intent_tier is not None:
            clean_tier = str(intent_tier or "").strip()
            next_tier = clean_tier if clean_tier in VALID_INTENT_TIER_IDS else ""
        else:
            next_tier = prev_tier

        # Dual-layer tags: manual tags & AI tags stored separately, merged into tags_json
        prev_manual = list(cur_dict.get("manualTags", []) or [])
        prev_ai = list(cur_dict.get("aiTags", []) or [])
        if manual_tags is not None:
            next_manual = [str(t).strip() for t in manual_tags if str(t).strip()][:20]
        elif tags is not None:
            next_manual = [str(t).strip() for t in tags if str(t).strip()][:20]
        else:
            next_manual = prev_manual
        next_ai = (
            [str(t).strip() for t in ai_tags if str(t).strip()][:20]
            if ai_tags is not None
            else prev_ai
        )
        merged_tags: list[str] = []
        for t in [*next_manual, *next_ai]:
            if t and t not in merged_tags:
                merged_tags.append(t)
        next_tags = merged_tags[:24]

        next_name = (
            str(display_name).strip()
            if display_name is not None and str(display_name).strip()
            else cur_dict.get("displayName", username)
        )
        next_avatar = str(avatar) if avatar is not None else cur_dict.get("avatar", "")
        next_m_text = str(milestone_text).strip() if milestone_text is not None else cur_dict.get("milestoneText", "")
        next_m_date = str(milestone_date).strip()[:10] if milestone_date is not None else cur_dict.get("milestoneDate", "")
        next_nt = int(next_touch_at) if next_touch_at is not None else int(cur_dict.get("nextTouchAt", 0))
        next_lt = int(last_touch_at) if last_touch_at is not None else int(cur_dict.get("lastTouchAt", 0))
        prev_stage = cur_dict.get("journeyStage")
        prev_entered = int(cur_dict.get("stageEnteredAt") or 0)
        next_entered = now if (not cur or prev_stage != next_stage or prev_entered <= 0) else prev_entered

        conn.execute(
            """
            INSERT INTO crm_contacts (
                account, username, display_name, avatar, pool, journey_stage,
                intent_tier, tags_json, manual_tags_json, ai_tags_json,
                milestone_text, milestone_date, next_touch_at, last_touch_at, stage_entered_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(account, username) DO UPDATE SET
                display_name=excluded.display_name,
                avatar=excluded.avatar,
                pool=excluded.pool,
                journey_stage=excluded.journey_stage,
                intent_tier=excluded.intent_tier,
                tags_json=excluded.tags_json,
                manual_tags_json=excluded.manual_tags_json,
                ai_tags_json=excluded.ai_tags_json,
                milestone_text=excluded.milestone_text,
                milestone_date=excluded.milestone_date,
                next_touch_at=excluded.next_touch_at,
                last_touch_at=excluded.last_touch_at,
                stage_entered_at=excluded.stage_entered_at,
                updated_at=excluded.updated_at
            """,
            (
                account,
                username,
                next_name,
                next_avatar,
                next_pool,
                next_stage,
                next_tier,
                json.dumps(next_tags, ensure_ascii=False),
                json.dumps(next_manual, ensure_ascii=False),
                json.dumps(next_ai, ensure_ascii=False),
                next_m_text,
                next_m_date,
                next_nt,
                next_lt,
                next_entered,
                now,
            ),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM crm_contacts WHERE account=? AND username=?",
            (account, username),
        ).fetchone()
    return _row_to_contact(row)


def batch_assign_pool(
    account: str,
    items: list[dict[str, str]],
    pool: str,
    root: Path | None = None,
) -> int:
    if pool not in VALID_POOL_IDS:
        raise ValueError(f"无效客户池：{pool}")
    count = 0
    for it in items:
        uname = str(it.get("username") or "").strip()
        if not uname:
            continue
        upsert_crm_contact(
            account,
            uname,
            display_name=str(it.get("displayName") or uname),
            avatar=str(it.get("avatar") or ""),
            pool=pool,
            root=root,
        )
        count += 1
    return count


# ==================== 五类结构化记忆库（待确认 / 已确认） ====================

def _row_to_memory(row: sqlite3.Row, now_ts: int | None = None) -> dict[str, Any]:
    t_date = str(row["target_date"] or "")
    days_left = _compute_milestone_days(t_date, now_ts=now_ts) if t_date else None
    calc_note = ""
    if days_left is not None:
        if days_left > 0:
            calc_note = f"按今天动态计算：距离目标日期 {t_date} 还剩 {days_left} 天"
        elif days_left == 0:
            calc_note = f"按今天动态计算：目标日期 {t_date} 就是今天"
        else:
            calc_note = f"按今天动态计算：目标日期 {t_date} 已过去 {-days_left} 天"
    return {
        "id": row["id"],
        "account": row["account"],
        "username": row["username"],
        "category": row["category"],
        "content": row["content"],
        "quote": row["quote"] or "",
        "anchorId": row["anchor_id"] or "",
        "msgTime": int(row["msg_time"] or 0),
        "targetDate": t_date,
        "daysLeft": days_left,
        "calcNote": calc_note,
        "confidence": row["confidence"] or "medium",
        "status": row["status"] or "pending_confirm",
        "createdAt": int(row["created_at"] or 0),
        "updatedAt": int(row["updated_at"] or 0),
    }


def list_memories(
    account: str,
    *,
    username: str = "",
    status: str = "",
    category: str = "",
    root: Path | None = None,
) -> list[dict[str, Any]]:
    now_ts = int(time.time())
    with _connect(root) as conn:
        clauses = ["account=?"]
        params: list[Any] = [account]
        if username:
            clauses.append("username=?")
            params.append(username)
        if status:
            clauses.append("status=?")
            params.append(status)
        if category and category in VALID_MEMORY_CATEGORIES:
            clauses.append("category=?")
            params.append(category)
        rows = conn.execute(
            f"SELECT * FROM crm_memories WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC",
            tuple(params),
        ).fetchall()
    return [_row_to_memory(r, now_ts=now_ts) for r in rows]


def add_memory(
    account: str,
    username: str,
    *,
    category: str,
    content: str,
    quote: str = "",
    anchor_id: str = "",
    msg_time: int = 0,
    target_date: str = "",
    confidence: str = "medium",
    status: str = "pending_confirm",
    root: Path | None = None,
) -> dict[str, Any]:
    cat = category if category in VALID_MEMORY_CATEGORIES else "fact"
    clean_content = str(content or "").strip()
    if not clean_content:
        raise ValueError("记忆内容不能为空")
    st = status if status in {"pending_confirm", "confirmed", "rejected"} else "pending_confirm"
    now = int(time.time())
    mid = uuid.uuid4().hex[:16]
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO crm_memories (
                id, account, username, category, content, quote, anchor_id,
                msg_time, target_date, confidence, status, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                mid,
                account,
                username,
                cat,
                clean_content,
                str(quote or "").strip()[:300],
                str(anchor_id or "").strip(),
                int(msg_time or 0),
                str(target_date or "").strip()[:10],
                str(confidence or "medium").strip(),
                st,
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM crm_memories WHERE id=?", (mid,)).fetchone()
    return _row_to_memory(row)


def update_memory_status(
    memory_id: str,
    *,
    status: str | None = None,
    content: str | None = None,
    target_date: str | None = None,
    root: Path | None = None,
) -> dict[str, Any] | None:
    now = int(time.time())
    with _connect(root) as conn:
        cur = conn.execute("SELECT * FROM crm_memories WHERE id=?", (memory_id,)).fetchone()
        if not cur:
            return None
        next_status = status if status in {"pending_confirm", "confirmed", "rejected"} else cur["status"]
        next_content = str(content).strip() if (content is not None and str(content).strip()) else cur["content"]
        next_date = str(target_date).strip()[:10] if target_date is not None else cur["target_date"]
        conn.execute(
            "UPDATE crm_memories SET status=?, content=?, target_date=?, updated_at=? WHERE id=?",
            (next_status, next_content, next_date, now, memory_id),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM crm_memories WHERE id=?", (memory_id,)).fetchone()
    return _row_to_memory(row)


def delete_memory(memory_id: str, root: Path | None = None) -> bool:
    with _connect(root) as conn:
        cur = conn.execute("DELETE FROM crm_memories WHERE id=?", (memory_id,))
        conn.commit()
        return cur.rowcount > 0


# ==================== 稍后 / 不打扰 / 频控 ====================

def set_contact_snooze(
    account: str,
    username: str,
    *,
    days: int = 7,
    reason: str = "",
    now_ts: int | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    now = int(now_ts or time.time())
    until = now + max(1, int(days)) * 86400
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO crm_snooze_rules (account, username, snooze_until, reason, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(account, username) DO UPDATE SET
                snooze_until=excluded.snooze_until,
                reason=excluded.reason,
                updated_at=excluded.updated_at
            """,
            (account, username, until, str(reason or "").strip(), now),
        )
        conn.commit()
    return {"account": account, "username": username, "snoozeUntil": until, "reason": str(reason or "").strip()}


def get_active_snooze_map(account: str, now_ts: int | None = None, root: Path | None = None) -> dict[str, dict[str, Any]]:
    now = int(now_ts or time.time())
    with _connect(root) as conn:
        rows = conn.execute(
            "SELECT * FROM crm_snooze_rules WHERE account=? AND snooze_until > ?",
            (account, now),
        ).fetchall()
    return {
        r["username"]: {"snoozeUntil": int(r["snooze_until"]), "reason": r["reason"] or ""}
        for r in rows
    }


# ==================== 内容资产库（按立场/阶段/池/渠道复用与淘汰） ====================

def _row_to_asset(row: sqlite3.Row) -> dict[str, Any]:
    used = int(row["used_count"] or 0)
    replied = int(row["reply_count"] or 0)
    progressed = int(row["progress_count"] or 0)
    hit_rate = round((replied / used) * 100.0, 1) if used > 0 else None
    return {
        "id": row["id"],
        "account": row["account"],
        "title": row["title"],
        "stance": row["stance"],
        "stage": row["stage"],
        "pool": row["pool"],
        "channel": row["channel"],
        "body": row["body"],
        "usedCount": used,
        "replyCount": replied,
        "progressCount": progressed,
        "hitRate": hit_rate,
        "shouldRetire": bool(used >= 5 and hit_rate is not None and hit_rate < 10.0),
        "status": row["status"],
        "createdAt": int(row["created_at"] or 0),
        "updatedAt": int(row["updated_at"] or 0),
    }


def list_content_assets(account: str, *, channel: str = "", stage: str = "", root: Path | None = None) -> list[dict[str, Any]]:
    with _connect(root) as conn:
        clauses = ["account=?"]
        params: list[Any] = [account]
        if channel:
            clauses.append("channel=?")
            params.append(channel)
        if stage:
            clauses.append("stage=?")
            params.append(stage)
        rows = conn.execute(
            f"SELECT * FROM crm_content_assets WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC",
            tuple(params),
        ).fetchall()
    return [_row_to_asset(r) for r in rows]


def create_content_asset(
    account: str,
    *,
    title: str,
    body: str,
    stance: str = "价值洞察",
    stage: str = "",
    pool: str = "",
    channel: str = "1v1",
    root: Path | None = None,
) -> dict[str, Any]:
    clean_body = str(body or "").strip()
    if not clean_body:
        raise ValueError("内容正文不能为空")
    now = int(time.time())
    aid = uuid.uuid4().hex[:16]
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO crm_content_assets (
                id, account, title, stance, stage, pool, channel, body, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                aid,
                account,
                str(title or "私域素材").strip(),
                str(stance or "价值洞察").strip(),
                str(stage or "").strip(),
                str(pool or "").strip(),
                channel if channel in {"1v1", "moments", "group"} else "1v1",
                clean_body,
                now,
                now,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM crm_content_assets WHERE id=?", (aid,)).fetchone()
    return _row_to_asset(row)


def delete_content_asset(asset_id: str, root: Path | None = None) -> bool:
    with _connect(root) as conn:
        cur = conn.execute("DELETE FROM crm_content_assets WHERE id=?", (asset_id,))
        conn.commit()
        return cur.rowcount > 0


# ==================== 触达回填（touch_log）与周复盘 ====================

def _row_to_touch_log(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "account": row["account"],
        "username": row["username"],
        "displayName": row["display_name"] or row["username"],
        "channel": row["channel"],
        "actionType": row["action_type"],
        "contentSnapshot": row["content_snapshot"],
        "assetId": row["asset_id"],
        "outcome": row["outcome"],
        "rejectReason": row["reject_reason"],
        "redlineHit": bool(row["redline_hit"]),
        "createdAt": int(row["created_at"] or 0),
        "updatedAt": int(row["updated_at"] or 0),
    }


def record_touch_log(
    account: str,
    username: str,
    *,
    display_name: str = "",
    channel: str = "1v1",
    action_type: str = "nba",
    content_snapshot: str = "",
    asset_id: str = "",
    outcome: str = "sent",
    reject_reason: str = "",
    redline_hit: bool = False,
    root: Path | None = None,
) -> dict[str, Any]:
    now = int(time.time())
    lid = uuid.uuid4().hex[:16]
    clean_outcome = outcome if outcome in {"sent", "replied", "progressed", "rejected", "snoozed", "unknown"} else "sent"
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO crm_touch_logs (
                id, account, username, display_name, channel, action_type,
                content_snapshot, asset_id, outcome, reject_reason, redline_hit, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lid,
                account,
                username,
                str(display_name or username).strip(),
                channel,
                action_type,
                str(content_snapshot or "").strip()[:800],
                str(asset_id or "").strip(),
                clean_outcome,
                str(reject_reason or "").strip(),
                1 if redline_hit else 0,
                now,
                now,
            ),
        )
        if asset_id:
            if clean_outcome in {"sent", "replied", "progressed"}:
                conn.execute(
                    "UPDATE crm_content_assets SET used_count = used_count + 1, updated_at=? WHERE id=?",
                    (now, asset_id),
                )
            if clean_outcome in {"replied", "progressed"}:
                conn.execute(
                    "UPDATE crm_content_assets SET reply_count = reply_count + 1, updated_at=? WHERE id=?",
                    (now, asset_id),
                )
            if clean_outcome == "progressed":
                conn.execute(
                    "UPDATE crm_content_assets SET progress_count = progress_count + 1, updated_at=? WHERE id=?",
                    (now, asset_id),
                )
        if clean_outcome == "sent":
            conn.execute(
                "UPDATE crm_contacts SET last_touch_at=?, updated_at=? WHERE account=? AND username=?",
                (now, now, account, username),
            )
        conn.commit()
        row = conn.execute("SELECT * FROM crm_touch_logs WHERE id=?", (lid,)).fetchone()
    return _row_to_touch_log(row)


def get_recent_touch_counts(account: str, *, days: int = 7, now_ts: int | None = None, root: Path | None = None) -> dict[str, int]:
    now = int(now_ts or time.time())
    since = now - max(1, int(days)) * 86400
    with _connect(root) as conn:
        rows = conn.execute(
            "SELECT username, COUNT(*) as cnt FROM crm_touch_logs WHERE account=? AND outcome IN ('sent','replied','progressed') AND created_at >= ? GROUP BY username",
            (account, since),
        ).fetchall()
    return {r["username"]: int(r["cnt"]) for r in rows}


def compute_weekly_review(account: str, *, days: int = 7, now_ts: int | None = None, root: Path | None = None) -> dict[str, Any]:
    now = int(now_ts or time.time())
    since = now - max(1, int(days)) * 86400
    with _connect(root) as conn:
        logs = conn.execute(
            "SELECT * FROM crm_touch_logs WHERE account=? AND created_at >= ? ORDER BY created_at DESC",
            (account, since),
        ).fetchall()
    log_dicts = [_row_to_touch_log(r) for r in logs]
    sent_logs = [l for l in log_dicts if l["outcome"] in {"sent", "replied", "progressed"}]
    replied_logs = [l for l in log_dicts if l["outcome"] in {"replied", "progressed"}]
    progressed_logs = [l for l in log_dicts if l["outcome"] == "progressed"]
    rejected_logs = [l for l in log_dicts if l["outcome"] == "rejected"]
    redline_logs = [l for l in log_dicts if l["redlineHit"]]

    total_decisions = len(sent_logs) + len(rejected_logs)
    adoption_rate = round((len(sent_logs) / total_decisions) * 100.0, 1) if total_decisions > 0 else None
    reply_rate = round((len(replied_logs) / len(sent_logs)) * 100.0, 1) if sent_logs else None

    reject_breakdown: dict[str, int] = {}
    for rl in rejected_logs:
        key = rl["rejectReason"] or "unspecified"
        reject_breakdown[key] = reject_breakdown.get(key, 0) + 1

    assets = list_content_assets(account, root=root)
    low_hit_assets = [a for a in assets if a["shouldRetire"]]

    return {
        "windowDays": days,
        "dataSourceNotice": "统计仅基于本机已回填的 touch_log；微信好友删除、线下成交、未回填发送等不可观测数据均标为 unknown，绝不编造。",
        "metrics": {
            "sentCount": len(sent_logs),
            "repliedCount": len(replied_logs),
            "progressedCount": len(progressed_logs),
            "rejectedCount": len(rejected_logs),
            "redlineInterceptCount": len(redline_logs),
            "adoptionRate": adoption_rate,
            "replyRate": reply_rate,
            "deleteRate": "unknown（纯本地只读无法自动观测好友删除）",
            "closedRevenue": "unknown（需人工确认成交回填）",
        },
        "rejectBreakdown": reject_breakdown,
        "lowHitAssets": low_hit_assets,
        "recentLogs": log_dicts[:30],
    }


# ==================== 红线、禁句拦截、人工接管包与 NBA 推荐引擎 ====================

def get_guardrails(account: str, root: Path | None = None) -> dict[str, Any]:
    with _connect(root) as conn:
        row = conn.execute("SELECT * FROM crm_guardrails WHERE account=?", (account,)).fetchone()
    if not row:
        return {
            "account": account,
            "priceFloorRule": "严禁擅自打折或编造未在知识库列明的优惠；价格未明时先反问需求再给区间。",
            "forbiddenPromises": "不承诺绝对效果、不口头承诺无条件退款、不擅自修改交付周期与合同条款。",
            "handoffTriggers": DEFAULT_HANDOFF_TRIGGERS,
            "classifyPrompt": "",
            "defaultClassifyPrompt": DEFAULT_CLASSIFY_PROMPT,
            "updatedAt": 0,
        }
    try:
        triggers = json.loads(row["handoff_triggers_json"] or "[]")
        if not isinstance(triggers, list) or not triggers:
            triggers = DEFAULT_HANDOFF_TRIGGERS
    except Exception:
        triggers = DEFAULT_HANDOFF_TRIGGERS
    return {
        "account": row["account"],
        "priceFloorRule": row["price_floor_rule"] or "",
        "forbiddenPromises": row["forbidden_promises"] or "",
        "handoffTriggers": triggers,
        "classifyPrompt": row["classify_prompt"] if "classify_prompt" in row.keys() else "",
        "defaultClassifyPrompt": DEFAULT_CLASSIFY_PROMPT,
        "updatedAt": int(row["updated_at"] or 0),
    }


def save_guardrails(
    account: str,
    *,
    price_floor_rule: str = "",
    forbidden_promises: str = "",
    handoff_triggers: list[dict[str, Any]] | None = None,
    classify_prompt: str | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    now = int(time.time())
    existing = get_guardrails(account, root=root)
    triggers = handoff_triggers if isinstance(handoff_triggers, list) and handoff_triggers else existing["handoffTriggers"]
    next_classify = (
        str(classify_prompt).strip()
        if classify_prompt is not None
        else str(existing.get("classifyPrompt") or "")
    )
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO crm_guardrails (account, price_floor_rule, forbidden_promises, handoff_triggers_json, classify_prompt, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(account) DO UPDATE SET
                price_floor_rule=excluded.price_floor_rule,
                forbidden_promises=excluded.forbidden_promises,
                handoff_triggers_json=excluded.handoff_triggers_json,
                classify_prompt=excluded.classify_prompt,
                updated_at=excluded.updated_at
            """,
            (
                account,
                str(price_floor_rule or "").strip(),
                str(forbidden_promises or "").strip(),
                json.dumps(triggers, ensure_ascii=False),
                next_classify,
                now,
            ),
        )
        conn.commit()
    return get_guardrails(account, root=root)


def bucket_silent_days(last_msg_ts: int, now_ts: int | None = None) -> tuple[int, str]:
    now = int(now_ts or time.time())
    if not last_msg_ts or last_msg_ts <= 0 or last_msg_ts > now:
        return 0, ""
    days = int((now - last_msg_ts) // 86400)
    if days >= 180:
        return days, "180d"
    if days >= 90:
        return days, "90d"
    if days >= 60:
        return days, "60d"
    if days >= 30:
        return days, "30d"
    if days >= 15:
        return days, "15d"
    return days, ""


def detect_redlines(
    recent_messages: list[dict[str, Any]],
    guardrails: dict[str, Any] | None = None,
    *,
    knowledge_hit: bool | None = None,
) -> list[dict[str, str]]:
    """Detect Chunyang's 5 'stop & handoff to human' redlines from recent customer messages."""
    triggers = (guardrails or {}).get("handoffTriggers") or DEFAULT_HANDOFF_TRIGGERS
    customer_texts = [
        str(m.get("text") or "").strip()
        for m in recent_messages[-6:]
        if not m.get("is_self") and str(m.get("text") or "").strip()
    ]
    joined = "\n".join(customer_texts)
    hits: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for trig in triggers:
        if not isinstance(trig, dict):
            continue
        tid = str(trig.get("id") or "")
        label = str(trig.get("label") or tid)
        kws = trig.get("keywords") or []
        matched = [str(k) for k in kws if str(k).strip() and str(k).strip() in joined]
        if matched and tid not in seen_ids:
            seen_ids.add(tid)
            hits.append(
                {
                    "id": tid,
                    "label": label,
                    "matched": "、".join(matched[:3]),
                    "advice": "命中人工接管红线，AI 已停止擅自承诺，请亲自确认细节后回复。",
                }
            )
    if knowledge_hit is False:
        hits.append(
            {
                "id": "kb_miss",
                "label": "知识库未收录该问题",
                "matched": "未命中本地知识库",
                "advice": "未查到对应产品/报价依据，严禁编造，建议先说「我确认一下再回您」。",
            }
        )
    return hits


def build_handoff_pack(
    *,
    username: str,
    display_name: str,
    recent_messages: list[dict[str, Any]],
    redlines: list[dict[str, str]],
    confirmed_memories: list[dict[str, Any]],
    active_promises: list[dict[str, Any]],
    crm_contact: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """When any of the 5 redlines hits, produce a structured Human Handoff Pack instead of blind AI drafting."""
    if not redlines:
        return None
    last_customer = next(
        (m for m in reversed(recent_messages) if not m.get("is_self") and str(m.get("text") or "").strip()),
        None,
    )
    taboos = [m["content"] for m in confirmed_memories if m.get("category") == "taboo"][:4]
    facts = [m["content"] for m in confirmed_memories if m.get("category") in {"fact", "concern"}][:4]
    open_promises = [p["content"] for p in active_promises if p.get("status") in {"pending_confirm", "active"}][:4]

    hit_ids = {r["id"] for r in redlines}
    if "complaint" in hit_ids:
        first_line = f"{display_name}您好，刚才看到您反馈的情况，我马上亲自帮您核实处理，您先消消气。"
        sla = "建议 5 分钟内人工介入安抚"
    elif "payment" in hit_ids:
        first_line = f"{display_name}您好，付款和对公/定金细节我亲自给您发一份书面确认，确保每项都清清楚楚。"
        sla = "高意向成交窗口，建议 10 分钟内人工接管"
    elif "meetup" in hit_ids:
        first_line = f"{display_name}您好，欢迎过来当面聊聊，您看周几方便，我提前把时间和地址留出来。"
        sla = "高意向约见，建议 15 分钟内人工确认"
    elif "contract" in hit_ids:
        first_line = f"{display_name}您好，合同与售后条款我按公司正式版本核对后亲自发您确认。"
        sla = "涉及法律/售后边界，必须人工把关"
    else:
        first_line = f"{display_name}您好，这个问题我先帮您核实一下准确口径，确认完马上回您。"
        sla = "建议 30 分钟内人工核实回复"

    return {
        "required": True,
        "username": username,
        "displayName": display_name,
        "sla": sla,
        "triggers": redlines,
        "lastCustomerQuote": str((last_customer or {}).get("text") or "")[:240],
        "lastCustomerAnchorId": str((last_customer or {}).get("anchor") or ""),
        "pool": (crm_contact or {}).get("pool", "nurture"),
        "journeyStage": (crm_contact or {}).get("journeyStage", "new_icebreak"),
        "keyFacts": facts,
        "taboos": taboos,
        "unfulfilledPromises": open_promises,
        "suggestedHumanFirstLine": first_line,
    }


def check_forbidden_opening_phrases(bubbles: list[str]) -> list[str]:
    joined = "\n".join(str(b or "") for b in bubbles)
    return [p for p in FORBIDDEN_OPENING_PHRASES if p in joined]


def strip_forbidden_opening_phrases(bubbles: list[str]) -> tuple[list[str], list[str]]:
    """Hard code-level interceptor for Chunyang's 4 forbidden zero-info phrases."""
    intercepted = check_forbidden_opening_phrases(bubbles)
    if not intercepted:
        return bubbles, []
    cleaned: list[str] = []
    for b in bubbles:
        s = str(b or "")
        for p in FORBIDDEN_OPENING_PHRASES:
            s = s.replace(p, "")
        s = re.sub(r"^[，,。！？!?\s~～]+", "", s).strip()
        if s:
            cleaned.append(s)
    return cleaned, intercepted


def score_nba_candidate(
    *,
    username: str,
    display_name: str,
    avatar: str,
    crm_contact: dict[str, Any] | None,
    recent_messages: list[dict[str, Any]],
    confirmed_memories: list[dict[str, Any]],
    promises: list[dict[str, Any]],
    guardrails: dict[str, Any],
    snooze_info: dict[str, Any] | None,
    touches_last_7d: int,
    now_ts: int | None = None,
) -> dict[str, Any] | None:
    """Deterministic Next-Best-Action engine. Returns None for hard-isolated or snoozed contacts."""
    now = int(now_ts or time.time())
    pool = (crm_contact or {}).get("pool", "nurture")
    # P0 验收 #2：勿扰池、熟人池硬隔离，绝不产生任何营销推荐
    if pool in HARD_ISOLATED_POOLS:
        return None
    # P0 验收 #8：稍后/不打扰期间不出现原客户推荐
    if snooze_info and int(snooze_info.get("snoozeUntil") or 0) > now:
        return None
    if not recent_messages:
        return None

    last_msg = recent_messages[-1]
    last_ts = int(last_msg.get("time") or 0)
    last_is_self = bool(last_msg.get("is_self"))
    last_text = str(last_msg.get("text") or "").strip()
    last_anchor = str(last_msg.get("anchor") or "")

    redlines = detect_redlines(recent_messages, guardrails)
    handoff_pack = build_handoff_pack(
        username=username,
        display_name=display_name,
        recent_messages=recent_messages,
        redlines=redlines,
        confirmed_memories=confirmed_memories,
        active_promises=promises,
        crm_contact=crm_contact,
    )

    taboos = [m["content"] for m in confirmed_memories if m.get("category") == "taboo"][:3]
    forbidden_hints = ["禁用「在吗/忙吗/考虑得怎么样/有优惠」"] + [f"忌讳：{t}" for t in taboos]

    # 1. 最高优先级：命中 5 大停手红线（人工接管优先，不受频控限制）
    if handoff_pack is not None:
        return {
            "username": username,
            "displayName": display_name,
            "avatar": avatar,
            "pool": pool,
            "journeyStage": (crm_contact or {}).get("journeyStage", "new_icebreak"),
            "score": 100,
            "category": "handoff",
            "priorityTag": "人工接管",
            "whyNow": "命中停手红线：" + "、".join(r["label"] for r in redlines),
            "suggestedAction": handoff_pack["sla"] + "（已为你备好人工接管包）",
            "evidenceRef": {
                "quote": handoff_pack["lastCustomerQuote"] or last_text[:160],
                "anchorId": handoff_pack["lastCustomerAnchorId"] or last_anchor,
                "msgTime": last_ts,
            },
            "forbiddenHints": forbidden_hints,
            "handoffPack": handoff_pack,
            "confidence": "high",
            "aiNotice": "规则命中 · 建议人工亲自回复（未发送）",
        }

    # 频控安全阀：近 7 天已主动触达 >= 2 次且客户未回复，避免骚扰
    if touches_last_7d >= 2 and last_is_self:
        return None

    # 2. 次高优先级：客户最后发了消息、我方尚未回复（真漏，且自动暂停旧沉默序列）
    if not last_is_self and last_ts > 0 and (now - last_ts) <= 14 * 86400:
        wait_mins = max(1, (now - last_ts) // 60)
        wait_str = f"{wait_mins // 60} 小时" if wait_mins >= 60 else f"{wait_mins} 分钟"
        return {
            "username": username,
            "displayName": display_name,
            "avatar": avatar,
            "pool": pool,
            "journeyStage": (crm_contact or {}).get("journeyStage", "new_icebreak"),
            "score": 88,
            "category": "need_reply",
            "priorityTag": "真漏待回",
            "whyNow": f"对方在 {wait_str}前 发来最新消息，我方尚未回复（已自动暂停旧跟进序列）",
            "suggestedAction": "直接在右侧查看上下文，用「帮我回 2.0」生成 2~3 条短句回复",
            "evidenceRef": {"quote": last_text[:180], "anchorId": last_anchor, "msgTime": last_ts},
            "forbiddenHints": forbidden_hints,
            "handoffPack": None,
            "confidence": "high",
            "aiNotice": "规则计算 · 建议人工确认后发送（未发送）",
        }

    # 3. 时间锚临期（动态重算天数：优先查已确认时间锚记忆，再查 CRM milestoneDate）
    upcoming_anchor = None
    for m in confirmed_memories:
        if m.get("category") == "time_anchor" and m.get("daysLeft") is not None and -3 <= m["daysLeft"] <= 14:
            upcoming_anchor = m
            break
    if upcoming_anchor is not None:
        return {
            "username": username,
            "displayName": display_name,
            "avatar": avatar,
            "pool": pool,
            "journeyStage": (crm_contact or {}).get("journeyStage", "new_icebreak"),
            "score": 85,
            "category": "time_anchor",
            "priorityTag": "时间锚临期",
            "whyNow": f"时间锚临近：{upcoming_anchor['content']}（{upcoming_anchor['calcNote']}）",
            "suggestedAction": "用「四零件记忆破冰」顺口提醒时间线并附一个不买也有用的清单",
            "evidenceRef": {
                "quote": upcoming_anchor["quote"] or upcoming_anchor["content"],
                "anchorId": upcoming_anchor["anchorId"],
                "msgTime": upcoming_anchor["msgTime"] or last_ts,
            },
            "forbiddenHints": forbidden_hints,
            "handoffPack": None,
            "confidence": "high",
            "aiNotice": "时间锚动态重算 · 建议人工确认后发送（未发送）",
        }

    if crm_contact and crm_contact.get("milestoneText") and crm_contact.get("milestoneDaysLeft") is not None:
        dl = int(crm_contact["milestoneDaysLeft"])
        if -3 <= dl <= 14:
            calc_txt = f"还剩 {dl} 天" if dl >= 0 else f"已过 {-dl} 天"
            return {
                "username": username,
                "displayName": display_name,
                "avatar": avatar,
                "pool": pool,
                "journeyStage": crm_contact.get("journeyStage", "new_icebreak"),
                "score": 83,
                "category": "time_anchor",
                "priorityTag": "关键日子临期",
                "whyNow": f"关键节点「{crm_contact['milestoneText']}」({crm_contact['milestoneDate']}) 按今天计算{calc_txt}",
                "suggestedAction": "用「四零件记忆破冰」替对方算日子，不推销、不逼单",
                "evidenceRef": {"quote": last_text[:180], "anchorId": last_anchor, "msgTime": last_ts},
                "forbiddenHints": forbidden_hints,
                "handoffPack": None,
                "confidence": "high",
                "aiNotice": "时间锚动态重算 · 建议人工确认后发送（未发送）",
            }

    # 4. 有未兑现承诺（进行中或待确认）
    open_p = next((p for p in promises if p.get("status") in {"active", "pending_confirm"}), None)
    if open_p is not None:
        return {
            "username": username,
            "displayName": display_name,
            "avatar": avatar,
            "pool": pool,
            "journeyStage": (crm_contact or {}).get("journeyStage", "new_icebreak"),
            "score": 78,
            "category": "promise_due",
            "priorityTag": "承诺待兑现",
            "whyNow": f"存在未闭环承诺：{open_p['content']}",
            "suggestedAction": "兑现承诺或同步最新进展，避免信用折损",
            "evidenceRef": {
                "quote": open_p.get("quote") or open_p["content"],
                "anchorId": open_p.get("anchorId") or last_anchor,
                "msgTime": last_ts,
            },
            "forbiddenHints": forbidden_hints,
            "handoffPack": None,
            "confidence": "medium",
            "aiNotice": "承诺台账触发 · 建议人工确认后发送（未发送）",
        }

    # 5. 沉默老客激活窗口（>=15 天未互动）
    silent_days, bucket = bucket_silent_days(last_ts, now_ts=now)
    if bucket:
        has_fact = any(m.get("category") in {"fact", "concern"} for m in confirmed_memories)
        return {
            "username": username,
            "displayName": display_name,
            "avatar": avatar,
            "pool": pool,
            "journeyStage": (crm_contact or {}).get("journeyStage", "dormant"),
            "score": 60 + min(15, silent_days // 15),
            "category": "silent_window",
            "priorityTag": f"沉默 {silent_days} 天",
            "whyNow": f"已沉默 {silent_days} 天" + ("，且已有已确认记忆事实可做专属破冰" if has_fact else "，建议先抽取历史五类记忆再破冰"),
            "suggestedAction": "先确认历史记忆点，再生成「四零件记忆破冰」短句",
            "evidenceRef": {"quote": last_text[:180], "anchorId": last_anchor, "msgTime": last_ts},
            "forbiddenHints": forbidden_hints,
            "handoffPack": None,
            "confidence": "medium" if has_fact else "low",
            "aiNotice": "沉默窗口触发 · 建议人工确认后发送（未发送）",
        }

    return None


def split_into_human_bubbles(text: str, max_len: int = 34) -> list[str]:
    """Split a draft into 2-3 short natural WeChat-style bubbles."""
    cleaned = str(text or "").strip()
    if not cleaned:
        return []
    raw_lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    if len(raw_lines) >= 2:
        return raw_lines[:4]
    if len(cleaned) <= max_len:
        return [cleaned]
    parts = [p.strip() for p in re.split(r"(?<=[。！？!?])", cleaned) if p.strip()]
    if len(parts) <= 1:
        parts = [p.strip() for p in re.split(r"(?<=[，,])", cleaned) if p.strip()]
    bubbles: list[str] = []
    buf = ""
    for p in parts:
        if not buf:
            buf = p
        elif len(buf) + len(p) <= max_len:
            buf += p
        else:
            bubbles.append(buf)
            buf = p
    if buf:
        bubbles.append(buf)
    if len(bubbles) > 3:
        bubbles = bubbles[:2] + ["".join(bubbles[2:])]
    return bubbles


# ==================== 客户旅途 SOP 引擎 & 私域运营日历 ====================

def get_journey_sops(account: str, root: Path | None = None) -> dict[str, list[dict[str, Any]]]:
    with _connect(root) as conn:
        row = conn.execute("SELECT sops_json FROM crm_journey_sops WHERE account=?", (account,)).fetchone()
    if not row:
        return {k: [dict(s) for s in v] for k, v in DEFAULT_JOURNEY_SOPS.items()}
    try:
        parsed = json.loads(row["sops_json"] or "{}")
        if not isinstance(parsed, dict):
            parsed = {}
    except Exception:
        parsed = {}
    out: dict[str, list[dict[str, Any]]] = {}
    for st in JOURNEY_STAGES:
        sid = st["id"]
        raw_steps = parsed.get(sid)
        if isinstance(raw_steps, list):
            out[sid] = [dict(s) for s in raw_steps if isinstance(s, dict)]
        else:
            out[sid] = [dict(s) for s in DEFAULT_JOURNEY_SOPS.get(sid, [])]
    return out


def save_journey_sops(account: str, sops: dict[str, list[dict[str, Any]]], root: Path | None = None) -> dict[str, list[dict[str, Any]]]:
    now = int(time.time())
    clean: dict[str, list[dict[str, Any]]] = {}
    for st in JOURNEY_STAGES:
        sid = st["id"]
        raw = sops.get(sid) if isinstance(sops, dict) else None
        if not isinstance(raw, list):
            raw = DEFAULT_JOURNEY_SOPS.get(sid, [])
        steps: list[dict[str, Any]] = []
        for idx, item in enumerate(raw):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            steps.append(
                {
                    "id": str(item.get("id") or f"{sid}_{idx}_{uuid.uuid4().hex[:6]}").strip()[:40],
                    "dayOffset": max(0, int(item.get("dayOffset") or 0)),
                    "title": title[:80],
                    "channel": str(item.get("channel") or "1v1").strip() if str(item.get("channel") or "1v1") in {"1v1", "moments", "group"} else "1v1",
                    "content": str(item.get("content") or "").strip()[:600],
                }
            )
        steps.sort(key=lambda x: x["dayOffset"])
        clean[sid] = steps
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT INTO crm_journey_sops (account, sops_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(account) DO UPDATE SET sops_json=excluded.sops_json, updated_at=excluded.updated_at
            """,
            (account, json.dumps(clean, ensure_ascii=False), now),
        )
        conn.commit()
    return get_journey_sops(account, root=root)


def list_completed_journey_steps(account: str, *, username: str = "", root: Path | None = None) -> set[tuple[str, str, str]]:
    with _connect(root) as conn:
        if username:
            rows = conn.execute(
                "SELECT username, stage, step_id FROM crm_journey_completions WHERE account=? AND username=?",
                (account, username),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT username, stage, step_id FROM crm_journey_completions WHERE account=?",
                (account,),
            ).fetchall()
    return {(str(r["username"]), str(r["stage"]), str(r["step_id"])) for r in rows}


def complete_journey_step(
    account: str,
    username: str,
    stage: str,
    step_id: str,
    *,
    now_ts: int | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    now = int(now_ts or time.time())
    u = str(username or "").strip()
    st = str(stage or "").strip()
    sid = str(step_id or "").strip()
    if not u or not st or not sid:
        raise ValueError("缺少必填参数")
    with _connect(root) as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO crm_journey_completions (account, username, stage, step_id, completed_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (account, u, st, sid, now),
        )
        conn.execute(
            "UPDATE crm_contacts SET last_touch_at=?, updated_at=? WHERE account=? AND username=?",
            (now, now, account, u),
        )
        conn.commit()
    return {"username": u, "stage": st, "stepId": sid, "completedAt": now}


def compute_journey_due_tasks(account: str, *, now_ts: int | None = None, root: Path | None = None) -> list[dict[str, Any]]:
    """Compute today's due/overdue Journey SOP tasks for all active CRM contacts (hard-isolating dnd/acquaintance/snoozed)."""
    now = int(now_ts or time.time())
    today_start = int(datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    sops = get_journey_sops(account, root=root)
    completed = list_completed_journey_steps(account, root=root)
    snooze_map = get_active_snooze_map(account, now_ts=now, root=root)
    contacts = list_crm_contacts(account, root=root)
    due_tasks: list[dict[str, Any]] = []

    for c in contacts:
        uname = c["username"]
        if c["pool"] in HARD_ISOLATED_POOLS or uname in snooze_map or is_non_customer_account(uname, c["displayName"]):
            continue
        stage = c["journeyStage"]
        steps = sops.get(stage) or []
        if not steps:
            continue
        entered_ts = int(c.get("stageEnteredAt") or c.get("updatedAt") or now)
        entered_day_start = int(datetime.fromtimestamp(entered_ts).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        # 找到该客户当前阶段第一个未完成且已到期（due_ts <= today_start）的 SOP 节点
        for st_item in steps:
            step_id = str(st_item.get("id") or "")
            if (uname, stage, step_id) in completed:
                continue
            day_offset = max(0, int(st_item.get("dayOffset") or 0))
            due_day_start = entered_day_start + day_offset * 86400
            if due_day_start <= today_start:
                overdue_days = max(0, int((today_start - due_day_start) // 86400))
                due_date_str = datetime.fromtimestamp(due_day_start).strftime("%Y-%m-%d")
                due_tasks.append(
                    {
                        "username": uname,
                        "displayName": c["displayName"],
                        "avatar": c["avatar"],
                        "pool": c["pool"],
                        "journeyStage": stage,
                        "stepId": step_id,
                        "stepTitle": st_item.get("title") or f"D{day_offset} 跟进",
                        "dayOffset": day_offset,
                        "channel": st_item.get("channel") or "1v1",
                        "content": st_item.get("content") or "",
                        "dueDate": due_date_str,
                        "overdueDays": overdue_days,
                    }
                )
            # 同一客户只取当前最早一条待办，防止多条撞车轰炸
            break
    due_tasks.sort(key=lambda x: (-x["overdueDays"], x["dayOffset"]))
    return due_tasks


def compute_operation_calendar(
    account: str,
    *,
    year: int,
    month: int,
    span_months: int = 1,
    promises: list[dict[str, Any]] | None = None,
    now_ts: int | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """Build a monthly or 180-day (6-month) Private-Domain Operation Calendar aggregating Journey SOP dates, milestones, and promises."""
    import calendar as _cal

    y = max(2020, min(2100, int(year)))
    m = max(1, min(12, int(month)))
    span = max(1, min(12, int(span_months or 1)))
    _, days_in_month = _cal.monthrange(y, m)
    months_meta: list[dict[str, int]] = []
    valid_prefixes: set[str] = set()
    cy, cm = y, m
    for _ in range(span):
        _, dim = _cal.monthrange(cy, cm)
        months_meta.append({"year": cy, "month": cm, "daysInMonth": dim})
        valid_prefixes.add(f"{cy:04d}-{cm:02d}-")
        cm += 1
        if cm > 12:
            cm = 1
            cy += 1
    now = int(now_ts or time.time())

    sops = get_journey_sops(account, root=root)
    completed = list_completed_journey_steps(account, root=root)
    snooze_map = get_active_snooze_map(account, now_ts=now, root=root)
    contacts = list_crm_contacts(account, root=root)

    events_by_date: dict[str, list[dict[str, Any]]] = {}

    def _push(date_str: str, ev: dict[str, Any]) -> None:
        if len(date_str) < 10 or date_str[:8] not in valid_prefixes:
            return
        events_by_date.setdefault(date_str[:10], []).append(ev)

    for c in contacts:
        uname = c["username"]
        if c["pool"] in HARD_ISOLATED_POOLS or uname in snooze_map or is_non_customer_account(uname, c["displayName"]):
            continue
        # 1. 关键日子（交房/婚期/开学/续约）
        m_date = str(c.get("milestoneDate") or "").strip()[:10]
        if m_date and c.get("milestoneText"):
            _push(
                m_date,
                {
                    "type": "milestone",
                    "badge": "关键日子",
                    "username": uname,
                    "displayName": c["displayName"],
                    "avatar": c["avatar"],
                    "pool": c["pool"],
                    "journeyStage": c["journeyStage"],
                    "title": f"📅 {c['milestoneText']}",
                    "content": f"客户关键节点：{c['milestoneText']}（{m_date}），建议用四零件记忆破冰提前算日子关怀。",
                },
            )
        # 2. 该客户当前旅途阶段的未完成 SOP 排期
        stage = c["journeyStage"]
        steps = sops.get(stage) or []
        entered_ts = int(c.get("stageEnteredAt") or c.get("updatedAt") or now)
        entered_day = datetime.fromtimestamp(entered_ts).replace(hour=0, minute=0, second=0, microsecond=0)
        for st_item in steps:
            sid = str(st_item.get("id") or "")
            if (uname, stage, sid) in completed:
                continue
            day_offset = max(0, int(st_item.get("dayOffset") or 0))
            due_dt = datetime.fromtimestamp(int(entered_day.timestamp()) + day_offset * 86400)
            due_str = due_dt.strftime("%Y-%m-%d")
            _push(
                due_str,
                {
                    "type": "journey_sop",
                    "badge": "旅途SOP",
                    "username": uname,
                    "displayName": c["displayName"],
                    "avatar": c["avatar"],
                    "pool": c["pool"],
                    "journeyStage": stage,
                    "stepId": sid,
                    "title": str(st_item.get("title") or f"D{day_offset} 跟进"),
                    "content": str(st_item.get("content") or ""),
                },
            )

    # 3. 带截止日期的未兑现承诺
    for p in promises or []:
        if p.get("status") not in {"active", "pending_confirm"}:
            continue
        due_txt = str(p.get("dueText") or p.get("dueDate") or "").strip()
        if len(due_txt) >= 10 and due_txt[:8] in valid_prefixes:
            _push(
                due_txt[:10],
                {
                    "type": "promise",
                    "badge": "承诺到期",
                    "username": str(p.get("username") or ""),
                    "displayName": str(p.get("displayName") or p.get("username") or ""),
                    "avatar": "",
                    "pool": "nurture",
                    "journeyStage": "diagnose",
                    "title": f"📌 {str(p.get('content') or '')[:50]}",
                    "content": str(p.get("content") or ""),
                },
            )

    return {
        "year": y,
        "month": m,
        "spanMonths": span,
        "months": months_meta,
        "daysInMonth": days_in_month,
        "eventsByDate": events_by_date,
        "totalEvents": sum(len(v) for v in events_by_date.values()),
    }
