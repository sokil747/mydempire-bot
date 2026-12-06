"""Writ-pack client wrapper paths and payloads (mocked transport)."""

import asyncio
from unittest.mock import AsyncMock

import mde_api


def _client():
    return mde_api.MydEmpireClient.__new__(mde_api.MydEmpireClient)


def test_get_wrappers():
    c = _client()
    c.get_json = AsyncMock(return_value={})
    asyncio.run(c.writ_pack_status("bob"))
    args, kwargs = c.get_json.call_args
    assert args[0] == "/player/bob/emp-writ-pack/status"
    assert kwargs["headers"]["x-mde-actor"] == "bob"
    asyncio.run(c.foundry_balances("bob"))
    args, kwargs = c.get_json.call_args
    assert args[0] == "/player/bob/foundry-balances"
    assert kwargs["headers"]["x-mde-actor"] == "bob"
    asyncio.run(c.unopened_packs("bob"))
    c.get_json.assert_called_with("/player/bob/unopened-packs", headers={"x-mde-actor": "bob"})


def test_post_wrappers():
    c = _client()
    c.post_json = AsyncMock(return_value={})
    asyncio.run(c.writ_pack_purchase("bob", 2))
    c.post_json.assert_called_with(
        "/emp-writ-pack/purchase", {"username": "bob", "quantity": 2}
    )
    asyncio.run(c.open_pack("bob"))
    c.post_json.assert_called_with("/open-pack", {"username": "bob"})
