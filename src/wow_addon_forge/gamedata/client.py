"""Battle.net Game Data client for WoW: Forever (created 2026-11-19, T-070).

Invariants owned by this file:
- Credentials come from the environment at call time (BATTLENET_CLIENT_ID /
  BATTLENET_CLIENT_SECRET); the secret is never logged, cached, or returned.
- The OAuth token lives in memory for the client's lifetime only.
- Every URL opened starts with an allow-listed Blizzard host; anything else is
  refused before a socket is touched (the UrlFetcher pattern from apidocs.py).
- Search pagination is broken in the served build (docs/gate/forever-api-verify.md):
  callers must treat pageCount>1 or resultCountCapped as "subdivide", never "page".
"""

from __future__ import annotations

import base64
import http.client
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from typing import Any, Protocol

# [2026-11-19 T-070] The only hosts this client may open. Region hosts are the four
# documented Forever regions; the token host is the global OAuth endpoint proven in
# T-069 (us.battle.net/oauth/token also answers, but one host keeps the rule simple).
_ALLOWED_PREFIXES: tuple[str, ...] = (
    "https://oauth.battle.net/",
    "https://us.api.blizzard.com/",
    "https://eu.api.blizzard.com/",
    "https://kr.api.blizzard.com/",
    "https://tw.api.blizzard.com/",
)
REGIONS: tuple[str, ...] = ("us", "eu", "kr", "tw")
_TOKEN_URL = "https://oauth.battle.net/token"


class GameDataError(Exception):
    """A foreseeable gamedata failure with a stable code and corrective hint.

    Why this exists: the tool layer maps this to the SPEC-PLUGIN §3 error envelope
    without parsing message text, and no message may carry a credential value.
    """

    def __init__(self, code: str, message: str, hint: str) -> None:
        self.code = code
        self.message = message
        self.hint = hint
        super().__init__(message)


class HttpTransport(Protocol):
    """The narrow HTTP surface the client needs; tests inject a fake.

    Returns ``(status, headers, body)`` for any HTTP response, including 4xx/5xx;
    raises ``GameDataError`` only when no response could be obtained at all.
    """

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        body: bytes | None,
    ) -> tuple[int, dict[str, str], bytes]:
        """Perform one HTTP request and return status, headers and raw body."""
        ...


def _urlopen_raw(
    method: str, url: str, headers: Mapping[str, str], body: bytes | None, timeout: float
) -> tuple[int, dict[str, str], bytes]:  # pragma: no cover - live network
    req = urllib.request.Request(url, data=body, method=method)
    for key, value in headers.items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return (
                int(response.status),
                {k.lower(): v for k, v in response.headers.items()},
                bytes(response.read()),
            )
    except urllib.error.HTTPError as exc:
        # [2026-11-19 T-070] A chunked error body can end mid-stream (IncompleteRead,
        # found by the first live sync); the status is still usable, the body is not.
        try:
            error_body = bytes(exc.read()) if exc.fp else b""
        except Exception:
            error_body = b""
        return (
            int(exc.code),
            {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {},
            error_body,
        )


class RealHttpTransport:
    """Production transport over urllib, restricted to Blizzard hosts.

    Why this exists: one adapter touches the network; the allow-list refusal lives
    here so no caller can fetch past it (mirrors apidocs.UrlFetcher).
    """

    def __init__(self, timeout: float = 60.0) -> None:
        self._timeout = timeout

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str],
        body: bytes | None,
    ) -> tuple[int, dict[str, str], bytes]:
        """Open one allow-listed URL; refuse anything else before the socket."""
        if not url.startswith(_ALLOWED_PREFIXES):
            raise GameDataError(
                "fetch-refused",
                "Refused a gamedata URL outside the Blizzard allow-list.",
                "This is a bug in wow-addon-forge; please report it.",
            )
        try:
            return _urlopen_raw(method, url, headers, body, self._timeout)
        except (OSError, ValueError, http.client.HTTPException) as exc:
            # [2026-11-19 T-070] IncompleteRead and friends are HTTPException, not
            # OSError; the first live sync crashed on one. Every transport failure
            # becomes the same retryable GameDataError so a 36k-request crawl survives
            # a flaky response instead of aborting.
            raise GameDataError(
                "fetch-failed",
                f"The Battle.net API request failed: {type(exc).__name__}.",
                "Check the network connection and try again.",
            ) from exc


class ApiReply:
    """One API response: status, lower-cased headers, and decoded JSON (or None)."""

    def __init__(self, status: int, headers: dict[str, str], data: dict[str, Any] | None) -> None:
        self.status = status
        self.headers = headers
        self.data = data


class BattleNetClient:
    """OAuth client-credentials access to the Forever Game Data / Profile API.

    Why this exists: T-069 proved the namespaces answer with a free app token; this
    client is the stdlib-only seam (no new dependency) the pipeline and tests share.

    Args:
        region: one of REGIONS; selects the API host and the forever namespaces.
        transport: injected HTTP seam; RealHttpTransport when None.
        env: environment mapping; os.environ when None. Tests inject a fake.
        client_id: non-secret fallback id (the plugin setting); the environment wins.
        clock: sleep function for retry backoff; time.sleep when None (tests inject).

    Failure modes: GameDataError for missing credentials, refused URLs, transport
    failures, and non-retryable API statuses. Messages never contain secret values.
    """

    def __init__(
        self,
        region: str = "us",
        *,
        transport: HttpTransport | None = None,
        env: Mapping[str, str] | None = None,
        client_id: str | None = None,
        clock: Any = None,
        pace_interval: float = 0.035,
    ) -> None:
        if region not in REGIONS:
            raise GameDataError(
                "bad-argument",
                f"region must be one of {REGIONS}, got {region!r}.",
                "Pass region us, eu, kr or tw.",
            )
        environ = os.environ if env is None else env
        self._client_id = (environ.get("BATTLENET_CLIENT_ID") or client_id or "").strip()
        self._secret = environ.get("BATTLENET_CLIENT_SECRET") or ""
        self._transport = transport if transport is not None else RealHttpTransport()
        self._sleep = time.sleep if clock is None else clock
        self._region = region
        self._host = f"https://{region}.api.blizzard.com"
        self._token: str | None = None
        self._lock = threading.Lock()
        # [2026-11-19 T-070] Shared pacing across worker threads: the first live
        # sync died on a late 429. ~28 req/s stays well under the documented
        # 100/s limit while 8-12 workers would otherwise burst past it.
        self._pace_interval = pace_interval
        self._pace_lock = threading.Lock()
        self._last_request = 0.0

    def _pace(self) -> None:
        if self._pace_interval <= 0:
            return
        with self._pace_lock:
            now = time.monotonic()
            wait = self._last_request + self._pace_interval - now
            if wait > 0:
                self._sleep(wait)
                now += wait
            self._last_request = now

    @property
    def region(self) -> str:
        """The region this client talks to."""
        return self._region

    def static_namespace(self) -> str:
        """The static game-data namespace alias for this region."""
        return f"static-forever-{self._region}"

    def profile_namespace(self) -> str:
        """The character/guild profile namespace alias for this region."""
        return f"profile-forever-{self._region}"

    def dynamic_namespace(self) -> str:
        """The ruleset/auction namespace alias for this region."""
        return f"dynamic-forever-{self._region}"

    def _ensure_token(self) -> str:
        with self._lock:
            if self._token is not None:
                return self._token
            if not self._client_id or not self._secret:
                raise GameDataError(
                    "missing-credentials",
                    "BATTLENET_CLIENT_ID and BATTLENET_CLIENT_SECRET must be set in the "
                    "environment (the user's ~/.hermes/.env) for wow_data sync.",
                    "Create a free client at develop.battle.net/access/clients, add both "
                    "lines to ~/.hermes/.env, and restart Hermes.",
                )
            credential = base64.b64encode(f"{self._client_id}:{self._secret}".encode()).decode()
            status, _headers, body = self._transport.request(
                "POST",
                _TOKEN_URL,
                headers={
                    "Authorization": f"Basic {credential}",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                body=b"grant_type=client_credentials",
            )
            if status != 200:
                raise GameDataError(
                    "token-failed",
                    f"The OAuth token request returned status {status}.",
                    "Check the client id and secret in ~/.hermes/.env.",
                )
            try:
                token = json.loads(body)["access_token"]
            except (ValueError, KeyError) as exc:
                raise GameDataError(
                    "token-failed",
                    "The OAuth token response was not valid JSON with an access_token.",
                    "Try again; if it persists, report it as a bug.",
                ) from exc
            self._token = str(token)
            return self._token

    def get(
        self,
        path: str,
        namespace: str,
        params: Mapping[str, str] | None = None,
        *,
        retry_auth: bool = True,
    ) -> ApiReply:
        """GET one API document; 404 returns data=None (the crawl expects misses).

        Retries 429/5xx up to five times honouring Retry-After (capped 30 s, with
        an exponential floor); a 401 refreshes the token once. Any other 4xx
        raises GameDataError("api-error"). Requests are paced across threads.
        """
        query = {"namespace": namespace, "locale": "en_US"}
        query.update(params or {})
        url = f"{self._host}{path}?{urllib.parse.urlencode(query)}"
        for attempt in range(5):
            token = self._ensure_token()
            self._pace()
            try:
                status, headers, body = self._transport.request(
                    "GET", url, headers={"Authorization": f"Bearer {token}"}, body=None
                )
            except GameDataError as exc:
                # [2026-11-19 T-070] Transient transport failures are retried like a
                # 5xx; a long crawl must survive one flaky response.
                if exc.code == "fetch-failed" and attempt < 4:
                    self._sleep(float(attempt + 1))
                    continue
                raise
            if status == 401 and retry_auth:
                with self._lock:
                    self._token = None
                return self.get(path, namespace, params, retry_auth=False)
            if status in (429, 500, 502, 503) and attempt < 4:
                retry_after = float(headers.get("retry-after", "1") or "1")
                delay = min(max(retry_after, 2.0**attempt), 30.0)
                self._sleep(delay)
                continue
            if status == 404:
                return ApiReply(status, headers, None)
            if status != 200:
                raise GameDataError(
                    "api-error",
                    f"The Battle.net API returned status {status} for {path}.",
                    "The Forever API is undocumented and may change; re-run wow_data sync "
                    "later or check docs/gate/forever-api-verify.md.",
                )
            try:
                data = json.loads(body) if body else None
            except ValueError as exc:
                raise GameDataError(
                    "api-error",
                    f"The Battle.net API response for {path} was not valid JSON.",
                    "Try again; if it persists, report it as a bug.",
                ) from exc
            return ApiReply(status, headers, data if isinstance(data, dict) else None)
        raise GameDataError(
            "api-error",
            f"The Battle.net API kept failing for {path} after retries.",
            "Try again later; the rate limit may be saturated.",
        )

    def search_items(self, filters: Mapping[str, str]) -> ApiReply:
        """One item-search slice, ordered by id. Never pass a page parameter:
        pagination is broken in the served build (T-069); subdivide instead."""
        params = {"orderby": "id"}
        params.update(filters)
        return self.get("/data/wow/search/item", self.static_namespace(), params)
