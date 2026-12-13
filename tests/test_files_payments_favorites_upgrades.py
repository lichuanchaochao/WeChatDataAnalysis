from __future__ import annotations

from wechat_decrypt_tool.routers.general import (
    _parse_payment_amount_yuan,
    _resolve_payment_direction,
)


def test_payment_direction_and_amount_helpers() -> None:
    assert (
        _resolve_payment_direction(
            {"kind": "transfer", "payPayer": "wxid_me", "payReceiver": "wxid_other", "paySubType": 1},
            "wxid_me",
        )
        == "out"
    )
    assert (
        _resolve_payment_direction(
            {"kind": "transfer", "payPayer": "wxid_other", "payReceiver": "wxid_me", "paySubType": 3},
            "wxid_me",
        )
        == "in"
    )
    assert (
        _resolve_payment_direction(
            {"kind": "redpacket", "senderUserName": "wxid_me"},
            "wxid_me",
        )
        == "out"
    )
    assert (
        _resolve_payment_direction(
            {"kind": "redpacket", "senderUserName": "wxid_friend"},
            "wxid_me",
        )
        == "in"
    )

    assert _parse_payment_amount_yuan({"amount": "￥1,234.50"}) == 1234.50
    assert _parse_payment_amount_yuan({"feeDesc": "¥88.00"}) == 88.0
    assert _parse_payment_amount_yuan({}) == 0.0


def test_new_data_page_routes_registered() -> None:
    from wechat_decrypt_tool.api import app

    paths = {getattr(route, "path", "") for route in app.routes}
    assert "/api/files/list" in paths
    assert "/api/general/payments" in paths
    assert "/api/general/payments/export.csv" in paths
    assert "/api/favorites" in paths
