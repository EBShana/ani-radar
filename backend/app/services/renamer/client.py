from __future__ import annotations

from typing import Any

import httpx

from app.core.config import Settings


class AnimeRenamerError(RuntimeError):
    """Raised when Anime Renamer returns an error or cannot be reached."""


class AnimeRenamerClient:
    """Async HTTP client implementing the Anime Renamer external integration protocol."""

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self._external_client = http_client

    @property
    def base_url(self) -> str:
        return self.settings.anime_renamer_base_url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.settings.anime_renamer_api_key:
            headers["X-API-Key"] = self.settings.anime_renamer_api_key
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        json_body: dict[str, Any] | None = None,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        if self._external_client is not None:
            resp = await self._external_client.request(
                method, url, json=json_body, headers=self._headers(), timeout=timeout
            )
        else:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.request(
                    method, url, json=json_body, headers=self._headers()
                )

        if resp.status_code >= 400:
            raise AnimeRenamerError(
                f"Anime Renamer {method} {path} failed ({resp.status_code}): {resp.text}"
            )
        return resp.json()

    async def health(self) -> dict[str, Any]:
        return await self._request("GET", "/health")

    async def get_groups(self) -> Any:
        return await self._request("GET", "/groups")

    async def get_naming_presets(self) -> Any:
        return await self._request("GET", "/naming-presets")

    async def get_integration_config(self) -> dict[str, Any]:
        return await self._request("GET", "/integration/config")

    async def get_workflow_presets(self) -> Any:
        return await self._request("GET", "/workflow-presets")

    async def ingest(
        self,
        *,
        path: str,
        external_ref: str,
        bangumi_id: int | None = None,
        tmdb_id: int | None = None,
        media_type: str = "",
        season: int | None = None,
        group_id: str = "",
        target_dir: str = "",
        workflow_preset_id: str = "",
        naming_preset_id: str = "",
        transfer_mode: str | None = None,
        scrape: bool | None = None,
        conflict_policy: str = "",
        dry_run: bool = False,
        async_mode: bool = True,
        webhook_url: str = "",
    ) -> dict[str, Any]:
        # Omit unset optional override fields so Anime Renamer's workflow_preset_id / external default takes effect:
        # explicit params > workflow_preset_id > Anime Renamer external default workflow preset > global settings.
        payload: dict[str, Any] = {
            "path": path,
            "external_ref": external_ref,
            "dry_run": dry_run,
            "async_mode": async_mode,
        }
        if bangumi_id is not None:
            payload["bangumi_id"] = bangumi_id
        if tmdb_id is not None:
            payload["tmdb_id"] = tmdb_id
        if media_type:
            payload["media_type"] = media_type
        if season is not None:
            payload["season"] = season
        if group_id:
            payload["group_id"] = group_id
        if target_dir:
            payload["target_dir"] = target_dir
        if workflow_preset_id:
            payload["workflow_preset_id"] = workflow_preset_id
        if naming_preset_id:
            payload["naming_preset_id"] = naming_preset_id
        if transfer_mode:
            payload["transfer_mode"] = transfer_mode
        if scrape is not None:
            payload["scrape"] = scrape
        if conflict_policy:
            payload["conflict_policy"] = conflict_policy
        if webhook_url:
            payload["webhook_url"] = webhook_url

        return await self._request("POST", "/integration/ingest", json_body=payload)

    async def get_job(self, job_id: str) -> dict[str, Any]:
        return await self._request("GET", f"/integration/jobs/{job_id}")

    async def undo_operation(self, operation_id: str) -> dict[str, Any]:
        return await self._request("POST", f"/history/{operation_id}/undo")

    async def rescrape_operation(self, operation_id: str) -> dict[str, Any]:
        return await self._request("POST", f"/history/{operation_id}/scrape")
