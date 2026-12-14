from __future__ import annotations

import logging
from typing import Any

import httpx

from app.core.config import Settings, httpx_proxy_kwargs

logger = logging.getLogger(__name__)


class BangumiApiClient:
    """Real-time Bangumi API supplement (daily calendar, newly airing anime, covers, cache-miss search)."""

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self._external_client = http_client

    @property
    def base_url(self) -> str:
        return self.settings.bgm_api_base_url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        headers = {
            "User-Agent": self.settings.bgm_user_agent,
            "Accept": "application/json",
        }
        if self.settings.bgm_access_token:
            headers["Authorization"] = f"Bearer {self.settings.bgm_access_token}"
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout: float = 20.0,
    ) -> Any:
        url = f"{self.base_url}{path}"
        if self._external_client is not None:
            resp = await self._external_client.request(
                method,
                url,
                params=params,
                json=json_body,
                headers=self._headers(),
                timeout=timeout,
            )
        else:
            proxy_kwargs = httpx_proxy_kwargs(self.settings.indexer_proxy)
            async with httpx.AsyncClient(
                timeout=timeout, follow_redirects=True, **proxy_kwargs
            ) as client:
                resp = await client.request(
                    method,
                    url,
                    params=params,
                    json=json_body,
                    headers=self._headers(),
                )
        resp.raise_for_status()
        return resp.json()

    async def get_calendar(self) -> list[dict[str, Any]]:
        """GET /calendar — daily broadcast schedule for currently airing anime."""
        data = await self._request("GET", "/calendar")
        return data if isinstance(data, list) else []

    async def get_subject(self, subject_id: int) -> dict[str, Any]:
        """GET /v0/subjects/{subject_id} — live metadata & cover image URL."""
        return await self._request("GET", f"/v0/subjects/{subject_id}")

    async def get_episodes(self, subject_id: int, limit: int = 100) -> list[dict[str, Any]]:
        """GET /v0/episodes?subject_id={id} — paginate all episodes for a subject."""
        collected: list[dict[str, Any]] = []
        offset = 0
        while True:
            resp = await self._request(
                "GET",
                "/v0/episodes",
                params={"subject_id": subject_id, "limit": limit, "offset": offset},
            )
            items = resp.get("data", []) if isinstance(resp, dict) else []
            if not items:
                break
            collected.extend(items)
            total = int(resp.get("total", len(collected)))
            offset += len(items)
            if offset >= total or len(items) < limit:
                break
        return collected

    async def search_anime(self, keyword: str, limit: int = 20) -> list[dict[str, Any]]:
        """POST /v0/search/subjects — cache-miss fallback filtered to type=2 (anime)."""
        resp = await self._request(
            "POST",
            "/v0/search/subjects",
            params={"limit": limit, "offset": 0},
            json_body={"keyword": keyword, "filter": {"type": [2]}},
        )
        return resp.get("data", []) if isinstance(resp, dict) else []
