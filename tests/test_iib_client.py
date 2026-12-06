"""Client wrapper paths and payloads for the IIB endpoints (mocked transport)."""

import asyncio
from unittest.mock import AsyncMock

import mde_api


def _client():
    return mde_api.MydEmpireClient.__new__(mde_api.MydEmpireClient)


def test_public_get_paths():
    c = _client()
    c.get_json = AsyncMock(return_value={})
    asyncio.run(c.iib_market())
    c.get_json.assert_called_with("/api/iib/v2/market")
    asyncio.run(c.iib_history())
    c.get_json.assert_called_with("/api/iib/v2/history")
    asyncio.run(c.iib_leaderboard())
    c.get_json.assert_called_with("/api/iib/v2/leaderboard")
    asyncio.run(c.iib_investments())
    c.get_json.assert_called_with("/api/iib/v2/investments")


def test_actor_get_paths():
    c = _client()
    c.get_json = AsyncMock(return_value={})
    asyncio.run(c.iib_eligibility("bob"))
    args, kwargs = c.get_json.call_args
    assert args[0] == "/api/iib/v2/eligibility"
    assert kwargs["headers"]["x-mde-actor"] == "bob"
    asyncio.run(c.iib_dashboard("bob"))
    args, kwargs = c.get_json.call_args
    assert args[0] == "/api/iib/v2/dashboard"
    assert kwargs["headers"]["x-mde-actor"] == "bob"


def test_post_paths_and_bodies():
    c = _client()
    c.post_json = AsyncMock(return_value={})
    asyncio.run(c.iib_enroll("bob"))
    c.post_json.assert_called_with("/api/iib/v2/enroll", {"username": "bob"})
    asyncio.run(c.iib_free_invest("bob", "pharma"))
    c.post_json.assert_called_with(
        "/api/iib/v2/free-investment", {"username": "bob", "industry": "pharma"}
    )
