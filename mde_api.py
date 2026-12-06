import asyncio
import logging
from datetime import datetime, timezone

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiohttp

import config
import intervals

TIMEOUT = aiohttp.ClientTimeout(total=intervals.API_TIMEOUT_SECONDS)
_TOKEN_FILE = Path(__file__).resolve().parent / ".mde_token.json"

# REST prefix of the Industrial Investment Board (web board js/iib-board.js).
IIB_BASE = "/api/iib/v2"

logger = logging.getLogger("mde_bot.api")


class MydEmpireAPIError(Exception):
    pass


class RateLimitedError(MydEmpireAPIError):
    pass


class MydEmpireClient:
    def __init__(self, base_url: str = config.MDE_API_BASE) -> None:
        self.base_url = base_url.rstrip("/")
        self._session: aiohttp.ClientSession | None = None
        self._token: str | None = None
        self._token_expires_at: datetime | None = None
        self._auth_lock = asyncio.Lock()
        self._auth_retry_after: datetime | None = None
        self._consecutive_failures = 0
        self._breaker_open_until: datetime | None = None
        self._load_token()

    def _load_token(self) -> None:
        try:
            if _TOKEN_FILE.exists():
                data = json.loads(_TOKEN_FILE.read_text())
                token = data.get("token")
                exp = data.get("expiresAt")
                if token and exp:
                    try:
                        exp_dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
                        if exp_dt > datetime.now(timezone.utc) + timedelta(seconds=60):
                            self._token = token
                            self._token_expires_at = exp_dt
                            logger.info("Loaded cached MydEmpire token, expires %s", exp)
                    except Exception:
                        pass
        except Exception as exc:
            logger.warning("Failed to load token file: %s", exc)

    def _save_token(self, token: str, expires_at_raw: str | None) -> None:
        try:
            _TOKEN_FILE.write_text(json.dumps({"token": token, "expiresAt": expires_at_raw}))
            try:
                _TOKEN_FILE.chmod(0o600)
            except Exception:
                pass
        except Exception as exc:
            logger.warning("Failed to save token file: %s", exc)

    def _is_token_valid(self) -> bool:
        if not self._token or not self._token_expires_at:
            return False
        # consider token valid if it expires more than 60s from now
        now = datetime.now(timezone.utc)
        return self._token_expires_at > now + timedelta(seconds=60)

    async def _ensure_auth(self, force: bool = False) -> None:
        if not force and self._is_token_valid():
            return
        # respect rate-limit cooldown
        if self._auth_retry_after and datetime.now(timezone.utc) < self._auth_retry_after:
            raise RateLimitedError(f"Auth rate limited until {self._auth_retry_after.isoformat()}")
        async with self._auth_lock:
            if not force and self._is_token_valid():
                return
            if self._auth_retry_after and datetime.now(timezone.utc) < self._auth_retry_after:
                raise RateLimitedError(f"Auth rate limited until {self._auth_retry_after.isoformat()}")
            # need Hive posting key
            wif = config.HIVE_POSTING_KEY.strip()
            username = config.HIVE_USERNAME
            if not wif or not username:
                logger.warning("HIVE_POSTING_KEY or HIVE_USERNAME missing, cannot authenticate")
                return
            try:
                # 1. get challenge - use raw request without auth header to avoid recursion
                if self._session is None or self._session.closed:
                    self._session = aiohttp.ClientSession(timeout=TIMEOUT)
                url = f"{self.base_url}/auth/challenge"
                # retry once on 429 with backoff
                for attempt in range(2):
                    async with self._session.request("POST", url, json={"username": username}) as resp:
                        if resp.status == 429:
                            if attempt == 0:
                                await asyncio.sleep(5)
                                continue
                            raise RateLimitedError(f"HTTP 429 for {url}")
                        if resp.status >= 400:
                            body = (await resp.text())[:500]
                            raise MydEmpireAPIError(f"HTTP {resp.status} for {url}: {body}")
                        data = await resp.json()
                    break
                if not data.get("success", True):
                    raise MydEmpireAPIError(data.get("error", "Unknown auth challenge error"))
                challenge = data.get("challenge")
                challenge_id = data.get("challengeId")
                if not challenge or not challenge_id:
                    raise MydEmpireAPIError("Invalid challenge response")
                # 2. sign challenge with posting key (hex encoding matches backend expectation)
                try:
                    from beemgraphenebase.ecdsasig import sign_message
                except ImportError as exc:
                    raise MydEmpireAPIError(f"beem not installed for signing: {exc}")
                signature = sign_message(challenge, wif).hex()
                # 3. verify
                url2 = f"{self.base_url}/auth/verify"
                async with self._session.request(
                    "POST", url2, json={"username": username, "challengeId": challenge_id, "signature": signature}
                ) as resp:
                    if resp.status == 429:
                        raise RateLimitedError(f"HTTP 429 for {url2}")
                    if resp.status >= 400:
                        body = (await resp.text())[:500]
                        raise MydEmpireAPIError(f"HTTP {resp.status} for {url2}: {body}")
                    vdata = await resp.json()
                if not vdata.get("success"):
                    raise MydEmpireAPIError(vdata.get("error", "Unknown auth verify error"))
                token = vdata.get("token")
                expires_at_raw = vdata.get("expiresAt")
                if not token:
                    raise MydEmpireAPIError("No token in verify response")
                self._token = token
                try:
                    self._token_expires_at = datetime.fromisoformat(expires_at_raw.replace("Z", "+00:00")) if expires_at_raw else None
                except Exception:
                    self._token_expires_at = None
                self._save_token(token, expires_at_raw)
                logger.info("MydEmpire session refreshed, expires %s", expires_at_raw)
            except RateLimitedError as exc:
                self._auth_retry_after = datetime.now(timezone.utc) + timedelta(minutes=5)
                logger.warning("Auth rate limited, backing off until %s", self._auth_retry_after.isoformat())
                raise
            except Exception as exc:
                logger.exception("auth refresh failed: %s", exc)
                # keep old token if any, but clear on auth error to force retry next time
                # don't clear token here, let caller handle 401
                raise MydEmpireAPIError(f"Auth failed: {exc}") from exc

    async def _request(self, method: str, path: str, **kwargs) -> dict:
        """Send a request with retry on timeout/connection errors.

        Includes a circuit breaker: after several consecutive network
        failures, new requests fail fast for a cooldown window so Telegram
        commands stay responsive while the backend is down.
        """
        now = datetime.now(timezone.utc)
        if (
            self._breaker_open_until is not None
            and now < self._breaker_open_until
        ):
            raise MydEmpireAPIError(
                "Backend unreachable — retry in a few minutes "
                f"(circuit breaker open until {self._breaker_open_until.strftime('%H:%M:%S')} UTC)."
            )

        last_exc: Exception | None = None
        for attempt in range(intervals.API_RETRIES):
            try:
                result = await self._request_once(method, path, **kwargs)
                self._consecutive_failures = 0
                self._breaker_open_until = None
                return result
            except (asyncio.TimeoutError, aiohttp.ClientError) as exc:
                last_exc = exc
                kind = type(exc).__name__
                logger.warning(
                    "%s on %s %s (attempt %d/%d): %s",
                    kind, method, path, attempt + 1,
                    intervals.API_RETRIES, exc or kind,
                )
                if attempt < intervals.API_RETRIES - 1:
                    await asyncio.sleep(intervals.API_RETRY_BACKOFF_SECONDS * (attempt + 1))
        self._consecutive_failures += 1
        if self._consecutive_failures >= intervals.API_BREAKER_THRESHOLD:
            self._breaker_open_until = now + timedelta(
                seconds=intervals.API_BREAKER_COOLDOWN_SECONDS
            )
            logger.warning(
                "circuit breaker OPEN until %s after %s consecutive failures",
                self._breaker_open_until.isoformat(), self._consecutive_failures,
            )
        raise MydEmpireAPIError(
            f"{type(last_exc).__name__} on {method} {path} "
            f"after {intervals.API_RETRIES} attempts (backend unreachable)"
        ) from last_exc

    async def _request_once(self, method: str, path: str, **kwargs) -> dict:
        # skip auth for auth endpoints themselves
        is_auth_path = path.startswith("/auth/")
        # ensure we have a token for non-auth paths if possible, but don't fail if no posting key
        if not is_auth_path and not self._is_token_valid():
            try:
                await self._ensure_auth()
            except Exception as exc:
                # log but continue without token - request may still succeed for public endpoints or fail with 401 which will trigger retry
                logger.warning("pre-request auth ensure failed: %s", exc)

        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=TIMEOUT)
        url = f"{self.base_url}{path}"

        # inject Authorization if we have a token and not already set
        headers = kwargs.get("headers") or {}
        # copy to avoid mutating caller dict
        headers = dict(headers)
        if self._token and "Authorization" not in headers and not is_auth_path:
            headers["Authorization"] = f"Bearer {self._token}"
        kwargs["headers"] = headers

        async with self._session.request(method, url, **kwargs) as resp:
            if resp.status == 429:
                raise RateLimitedError(f"HTTP 429 rate limited for {url}")
            if resp.status == 401:
                body = (await resp.text())[:500]
                # session expired - try to refresh once and retry
                if not is_auth_path and "session" in body.lower():
                    logger.warning("401 session expired for %s, refreshing token", path)
                    try:
                        await self._ensure_auth(force=True)
                    except Exception as exc:
                        raise MydEmpireAPIError(f"HTTP 401 for {url}: {body}") from exc
                    # retry once with new token
                    headers["Authorization"] = f"Bearer {self._token}"
                    kwargs["headers"] = headers
                    async with self._session.request(method, url, **kwargs) as resp2:
                        if resp2.status == 429:
                            raise RateLimitedError(f"HTTP 429 rate limited for {url} (retry)")
                        if resp2.status >= 400:
                            body2 = (await resp2.text())[:500]
                            raise MydEmpireAPIError(f"HTTP {resp2.status} for {url}: {body2}")
                        data = await resp2.json()
                    if not data.get("success", True):
                        raise MydEmpireAPIError(data.get("error", "Unknown API error"))
                    return data
                raise MydEmpireAPIError(f"HTTP {resp.status} for {url}: {body}")
            if resp.status >= 400:
                body = (await resp.text())[:300]
                raise MydEmpireAPIError(f"HTTP {resp.status} for {url}: {body}")
            data = await resp.json()
        if not data.get("success", True):
            raise MydEmpireAPIError(data.get("error", "Unknown API error"))
        return data

    async def get_json(self, path: str, **kwargs) -> dict:
        return await self._request("GET", path, **kwargs)

    async def post_json(self, path: str, payload: dict) -> dict:
        return await self._request("POST", path, json=payload)

    async def goods_preview(self, username: str) -> dict:
        return await self.get_json(
            f"/goods/{username}/preview",
            headers={"x-mde-actor": username},
        )

    async def goods_claim(self, username: str) -> dict:
        return await self._request(
            "POST",
            f"/goods/{username}/claim",
            headers={"x-mde-actor": username},
            json={"username": username},
        )

    async def goods_inventory(self, username: str) -> dict:
        return await self.get_json(
            f"/goods/{username}/inventory",
            headers={"x-mde-actor": username},
        )

    async def goods_burn_redemption(self, username: str, goods_ids: list[int]) -> dict:
        return await self._request(
            "POST",
            f"/goods-redemption/{username}/burn",
            headers={
                "Content-Type": "application/json",
                "x-mde-actor": username,
            },
            json={"username": username, "goods_ids": goods_ids},
        )

    async def claim_rewards(self, username: str) -> dict:
        return await self.get_json(
            f"/player/{username}/claim-rewards",
            headers={"x-mde-actor": username},
        )

    async def request_withdraw(self, username: str, amount: float) -> dict:
        return await self.get_json(
            f"/player/{username}/request-withdraw/{amount:.8f}",
            headers={"x-mde-actor": username},
        )

    async def crate_history(self, username: str) -> dict:
        return await self.get_json(
            f"/crate-history/{username}",
            headers={"x-mde-actor": username},
        )

    async def open_imperial_crate(self, username: str) -> dict:
        return await self._request(
            "POST",
            "/open-imperial-crate",
            headers={
                "Content-Type": "application/json",
                "x-mde-actor": username,
            },
            json={"username": username},
        )

    async def factory_pay_maintenance(
        self, username: str, factory_id: int, days: int = 7
    ) -> dict:
        return await self._request(
            "POST",
            "/factory/pay-maintenance",
            headers={
                "Content-Type": "application/json",
                "x-mde-actor": username,
            },
            json={"username": username, "factory_id": factory_id, "days": days},
        )

    async def factory_upgrade(self, username: str, factory_id: int) -> dict:
        return await self._request(
            "POST",
            "/factory/upgrade",
            headers={
                "Content-Type": "application/json",
                "x-mde-actor": username,
            },
            json={"username": username, "factory_id": factory_id},
        )

    async def dashboard(self, username: str) -> dict:
        return await self.get_json(f"/player/{username}/dashboard")

    async def rat_cleanup(self, username: str) -> dict:
        return await self._request(
            "POST",
            f"/player/{username}/rat-cleanup",
            headers={
                "Content-Type": "application/json",
                "x-mde-actor": username,
            },
        )

    async def global_stats(self) -> dict:
        return await self.get_json("/global-stats")

    async def global_health(self) -> dict:
        return await self.get_json("/global-health")

    async def reward_summary(self, username: str) -> dict:
        return await self.get_json(f"/player/{username}/reward-summary")

    async def empire_overview(self, username: str) -> dict:
        return await self.get_json(f"/player/{username}/empire-overview")

    async def empire_operations(self, username: str) -> dict:
        return await self.get_json(f"/player/{username}/empire-operations")

    async def start_operation(
        self, username: str, operation_type: str, budget: int
    ) -> dict:
        return await self._request(
            "POST",
            "/empire-operations/start",
            headers={
                "Content-Type": "application/json",
                "x-mde-actor": username,
            },
            json={
                "username": username,
                "operation_type": operation_type,
                "budget": budget,
            },
        )

    async def collect_operation(
        self, username: str, operation_id: int
    ) -> dict:
        return await self._request(
            "POST",
            "/empire-operations/collect",
            headers={
                "Content-Type": "application/json",
                "x-mde-actor": username,
            },
            json={"username": username, "operation_id": operation_id},
        )

    async def factory_fulfillment(self, username: str) -> dict:
        return await self.get_json(
            f"/player/{username}/factory-fulfillment",
            headers={"x-mde-actor": username},
        )

    async def factory_fulfillment_claim(self, username: str) -> dict:
        return await self._request(
            "POST",
            "/factory-fulfillment/claim",
            headers={
                "Content-Type": "application/json",
                "x-mde-actor": username,
            },
            json={"username": username},
        )

    async def factory_fulfillment_start(
        self, username: str, fulfillment_type: str, industry: str
    ) -> dict:
        return await self._request(
            "POST",
            "/factory-fulfillment/start",
            headers={
                "Content-Type": "application/json",
                "x-mde-actor": username,
            },
            json={
                "username": username,
                "fulfillmentType": fulfillment_type,
                "industry": industry,
            },
        )

    async def activity_wheel(self, username: str) -> dict:
        return await self.get_json(f"/player/{username}/activity-wheel")

    async def activity_wheel_spin(self, username: str) -> dict:
        return await self._request(
            "POST",
            f"/player/{username}/activity-wheel/spin",
            headers={
                "Content-Type": "application/json",
                "x-mde-actor": username,
            },
            json={"username": username},
        )

    async def notifications(self, username: str) -> dict:
        return await self.get_json(f"/player/{username}/notifications")

    async def emp_history(self, username: str) -> dict:
        return await self.get_json(f"/player/{username}/emp-history")

    async def goods_redemption_position(self, username: str) -> dict:
        return await self.get_json(f"/goods-redemption/{username}/position")

    async def goods_redemption_leaderboard(self) -> dict:
        return await self.get_json("/goods-redemption/leaderboard")

    async def emperor_leaderboard(self) -> dict:
        return await self.get_json("/leaderboard/emperors")

    async def season_leaderboard(self) -> dict:
        return await self.get_json("/season/active/leaderboard")

    async def active_season(self) -> dict:
        return await self.get_json("/season/active")

    async def daily_empire_report(self, username: str) -> dict:
        return await self.get_json(
            f"/player/{username}/daily-empire-report",
            headers={"x-mde-actor": username},
        )

    async def daily_empire_report_claim(
        self, username: str, report_date: str, hive_author: str, hive_permlink: str
    ) -> dict:
        return await self._request(
            "POST",
            f"/player/{username}/daily-empire-report/claim",
            headers={
                "Content-Type": "application/json",
                "x-mde-actor": username,
            },
            json={
                "reportDate": report_date,
                "hiveAuthor": hive_author,
                "hivePermlink": hive_permlink,
            },
        )

    async def imperial_bank(self, username: str) -> dict:
        return await self.get_json(f"/player/{username}/imperial-bank")

    async def diwali_state(self) -> dict:
        return await self.get_json("/diwali-festival/state")

    async def diwali_player(self, username: str) -> dict:
        return await self.get_json(
            f"/diwali-festival/player/{username}",
            headers={"x-mde-actor": username},
        )

    async def diwali_submit_basket(self, username: str, goods_ids: list[int]) -> dict:
        return await self._request(
            "POST",
            f"/diwali-festival/basket/{username}",
            headers={
                "Content-Type": "application/json",
                "x-mde-actor": username,
            },
            json={"goods_ids": goods_ids},
        )

    async def diwali_open_nft(self, username: str, nft_id: str) -> dict:
        return await self._request(
            "POST",
            f"/diwali-festival/nft/{username}/{nft_id}/open",
            headers={
                "Content-Type": "application/json",
                "x-mde-actor": username,
            },
            json={"username": username},
        )

    async def imperial_bank_draw(self, username: str) -> dict:
        return await self._request(
            "POST",
            f"/player/{username}/imperial-bank/draw",
            headers={
                "Content-Type": "application/json",
                "x-mde-actor": username,
            },
            json={"username": username},
        )

    async def imperial_mint_claim(self, username: str, special_industry_id: int) -> dict:
        return await self._request(
            "POST",
            f"/player/{username}/imperial-mint/claim",
            headers={
                "Content-Type": "application/json",
                "x-mde-actor": username,
            },
            json={"special_industry_id": special_industry_id},
        )

    async def imperial_mint_maintenance(self, username: str, special_industry_id: int) -> dict:
        return await self._request(
            "POST",
            f"/player/{username}/imperial-mint/maintenance",
            headers={
                "Content-Type": "application/json",
                "x-mde-actor": username,
            },
            json={"special_industry_id": special_industry_id},
        )

    # ---- Industrial Investment Board (/api/iib/v2) ----
    # NOTE: intentionally NO /trade or purchase wrappers — the bot never
    # spends HIVE on IIC (spec non-goal).

    async def iib_market(self) -> dict:
        return await self.get_json(f"{IIB_BASE}/market")

    async def iib_history(self) -> dict:
        return await self.get_json(f"{IIB_BASE}/history")

    async def iib_leaderboard(self) -> dict:
        return await self.get_json(f"{IIB_BASE}/leaderboard")

    async def iib_investments(self) -> dict:
        return await self.get_json(f"{IIB_BASE}/investments")

    async def iib_eligibility(self, username: str) -> dict:
        return await self.get_json(
            f"{IIB_BASE}/eligibility",
            headers={"x-mde-actor": username},
        )

    async def iib_dashboard(self, username: str) -> dict:
        return await self.get_json(
            f"{IIB_BASE}/dashboard",
            headers={"x-mde-actor": username},
        )

    async def iib_enroll(self, username: str) -> dict:
        return await self.post_json(f"{IIB_BASE}/enroll", {"username": username})

    async def iib_free_invest(self, username: str, industry: str) -> dict:
        return await self.post_json(
            f"{IIB_BASE}/free-investment",
            {"username": username, "industry": industry},
        )

    # ---- Shop: Limited Writ Pack batch ----
    # NOTE: no Genesis/HIVE purchase or EMP-order wrappers exist here — the
    # bot never spends HIVE (spec non-goal).

    async def writ_pack_status(self, username: str) -> dict:
        return await self.get_json(
            f"/player/{username}/emp-writ-pack/status",
            headers={"x-mde-actor": username},
        )

    async def writ_pack_purchase(self, username: str, quantity: int) -> dict:
        return await self.post_json(
            "/emp-writ-pack/purchase",
            {"username": username, "quantity": int(quantity)},
        )

    async def unopened_packs(self, username: str) -> dict:
        return await self.get_json(
            f"/player/{username}/unopened-packs",
            headers={"x-mde-actor": username},
        )

    async def open_pack(self, username: str) -> dict:
        return await self.post_json("/open-pack", {"username": username})

    async def foundry_balances(self, username: str) -> dict:
        return await self.get_json(
            f"/player/{username}/foundry-balances",
            headers={"x-mde-actor": username},
        )

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()
