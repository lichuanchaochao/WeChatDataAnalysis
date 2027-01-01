from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

import pytest
from fastapi import HTTPException

from wechat_decrypt_tool import media_helpers as mh
from wechat_decrypt_tool import anti_revoke_feed as arf
from wechat_decrypt_tool.routers import chat_media as cm


def test_fallback_search_file_by_name_and_md5(tmp_path: Path) -> None:
    wxid_dir = tmp_path / "wxid_demo_0001"
    month_dir = wxid_dir / "msg" / "file" / "2027-01"
    month_dir.mkdir(parents=True)

    payload = b"%PDF-1.7 test proposal content"
    md5_hex = hashlib.md5(payload).hexdigest()
    pdf_path = month_dir / "代理销售管理系统开发方案及报价书.pdf"
    pdf_path.write_bytes(payload)

    # 1) Found by filename + matching md5
    found1 = mh._fallback_search_file_by_name_or_md5(
        wxid_dir,
        file_name="代理销售管理系统开发方案及报价书.pdf",
        md5=md5_hex,
    )
    assert found1 == pdf_path

    # 2) Found by md5 ONLY (even without file_name)
    found2 = mh._fallback_search_file_by_name_or_md5(wxid_dir, md5=md5_hex)
    assert found2 == pdf_path

    # 3) Found by filename ONLY (even without md5)
    found3 = mh._fallback_search_file_by_name_or_md5(
        wxid_dir,
        file_name="代理销售管理系统开发方案及报价书.pdf",
    )
    assert found3 == pdf_path

    # 4) Duplicate suffix disambiguated by MD5
    dup_payload = b"%PDF-1.7 newer version"
    dup_md5 = hashlib.md5(dup_payload).hexdigest()
    dup_path = month_dir / "代理销售管理系统开发方案及报价书(1).pdf"
    dup_path.write_bytes(dup_payload)
    found4 = mh._fallback_search_file_by_name_or_md5(
        wxid_dir,
        file_name="代理销售管理系统开发方案及报价书.pdf",
        md5=dup_md5,
    )
    assert found4 == dup_path


def test_open_folder_returns_friendly_chinese_hint_when_not_downloaded(tmp_path: Path, monkeypatch) -> None:
    account_dir = tmp_path / "wxid_acc"
    account_dir.mkdir(parents=True)
    monkeypatch.setattr(cm, "_resolve_account_dir", lambda _acc=None: account_dir)
    monkeypatch.setattr(cm, "_resolve_media_path_for_kind", lambda *a, **kw: None)
    monkeypatch.setattr(cm, "_resolve_account_wxid_dir", lambda _d: None)
    monkeypatch.setattr(cm, "_resolve_account_db_storage_dir", lambda _d: None)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(
            cm.open_chat_media_folder(
                kind="file",
                md5="a" * 32,
                file_name="未下载的大文件.zip",
                account=account_dir.name,
            )
        )
    assert exc.value.status_code == 404
    assert "尚未下载到本机" in str(exc.value.detail)
    assert "文件自动下载" in str(exc.value.detail)


def test_open_folder_voice_uses_live_load_voice_data_without_media_0_db(tmp_path: Path, monkeypatch) -> None:
    account_dir = tmp_path / "wxid_voice"
    account_dir.mkdir(parents=True)
    monkeypatch.setattr(cm, "_resolve_account_dir", lambda _acc=None: account_dir)
    monkeypatch.setattr(cm, "load_voice_data", lambda _d, _sid: b"ID3fake-mp3-audio")
    launched: list[list[str]] = []
    monkeypatch.setattr(cm.subprocess, "Popen", lambda cmd, *a, **kw: launched.append(list(cmd)))

    res = asyncio.run(cm.open_chat_media_folder(kind="voice", server_id=123456, account=account_dir.name))
    assert res["status"] == "success"
    out_file = Path(res["path"])
    assert out_file.is_file()
    assert out_file.read_bytes() == b"ID3fake-mp3-audio"
    assert launched


def test_anti_revoke_parse_original_extracts_file_and_video_metadata() -> None:
    file_xml = (
        '<msg><appmsg><title>代理销售管理系统开发方案及报价书.pdf</title>'
        '<type>6</type><appattach><totallen>198002</totallen>'
        '<md5>5b3206b2f7585749dc930f9189c5fbe2</md5></appattach></appmsg></msg>'
    )
    parsed_file = arf._parse_original_message(
        {
            "local_id": 10,
            "server_id": 9001,
            "local_type": 49,
            "create_time": 1798800000,
            "real_sender_id": 1,
            "message_content": file_xml,
            "compress_content": None,
            "packed_info_data": None,
        },
        account="wxid_acc",
        session_username="44708658091@chatroom",
        is_chatroom=True,
        rowid_to_username={1: "wxid_starfish"},
        self_rowid=2,
        native_wxid="wxid_self",
    )
    assert parsed_file["messageType"] == "file"
    assert parsed_file["meta"]["fileName"] == "代理销售管理系统开发方案及报价书.pdf"
    assert parsed_file["meta"]["fileMd5"] == "5b3206b2f7585749dc930f9189c5fbe2"

    video_xml = '<msg><videomsg md5="11223344556677889900aabbccddeeff" /></msg>'
    parsed_vid = arf._parse_original_message(
        {
            "local_id": 11,
            "server_id": 9002,
            "local_type": 43,
            "create_time": 1798800010,
            "real_sender_id": 1,
            "message_content": video_xml,
            "compress_content": None,
            "packed_info_data": None,
        },
        account="wxid_acc",
        session_username="44708658091@chatroom",
        is_chatroom=True,
        rowid_to_username={1: "wxid_starfish"},
        self_rowid=2,
        native_wxid="wxid_self",
    )
    assert parsed_vid["messageType"] == "video"
    assert parsed_vid["meta"]["videoMd5"] == "11223344556677889900aabbccddeeff"
    assert parsed_vid["meta"]["fileId"] == "11_1798800010"
