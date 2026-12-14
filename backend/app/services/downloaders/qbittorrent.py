from __future__ import annotations

import json
import logging
from pathlib import PurePosixPath
from typing import Any

import httpx

from app.core.config import Settings
from app.services.downloaders.base import (
    BaseDownloader,
    CloudDownloadState,
    DownloadPollResult,
    SubmittedDownload,
)
from app.services.downloaders.p115 import extract_magnet_info_hash

logger = logging.getLogger(__name__)

# qBittorrent torrent states that indicate download has 100% finished (seeding or paused after complete)
_QB_COMPLETED_STATES = {
    "uploading",
    "stalledup",
    "queuedup",
    "forcedup",
    "pausedup",
    "stoppedup",
    "checkingup",
}
_QB_FAILED_STATES = {"error", "missingfiles"}


class QBittorrentError(RuntimeError):
    """Raised when qBittorrent Web API returns an error."""


class QBittorrentDownloader(BaseDownloader):
    """qBittorrent Web API v2 downloader with per-task isolated savepath & tag correlation.

    How tasks are passed to qBittorrent:
    1. Authenticate via `POST /api/v2/auth/login` (SID cookie).
    2. Submit via `POST /api/v2/torrents/add` with:
       - `urls`: magnet URI (or HTTP `.torrent` link)
       - `savepath`: `<qb_save_path>/<task_id>` (isolated per task so files never mix)
       - `category`: `<qb_category>` (default `ani-radar`)
       - `tags`: `<task_id>` (fixed correlation ID)
    3. Poll `GET /api/v2/torrents/info` by `hashes` (or `tag`), and once `progress >= 1.0`
       in a completed/seeding state, hand `<qb_relative_path>/<task_id>` to Anime Renamer
       with `transfer_mode="hardlink"` so seeding stays intact with zero double disk usage.
    """

    def __init__(
        self,
        settings: Settings,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self._external_client = http_client
        # Stores all session cookies returned by qBittorrent (supports legacy `SID` and v5.3+ `QBT_SID_<port>`)
        self._session_cookies: dict[str, str] = {}

    @property
    def base_url(self) -> str:
        return self.settings.qb_base_url.rstrip("/")

    def _csrf_headers(self) -> dict[str, str]:
        return {
            "Referer": self.base_url,
            "Origin": self.base_url,
        }

    async def _login(self, client: httpx.AsyncClient) -> None:
        if not self.base_url:
            raise QBittorrentError("未配置 qBittorrent 地址 (qb_base_url)")
        resp = await client.post(
            f"{self.base_url}/api/v2/auth/login",
            data={
                "username": self.settings.qb_username,
                "password": self.settings.qb_password,
            },
            headers=self._csrf_headers(),
            timeout=15.0,
        )
        text = resp.text.strip()
        if resp.status_code == 403 and "banned" in text.lower():
            raise QBittorrentError(
                "qBittorrent 因连续登录失败临时封禁了当前 IP，请重启 qBittorrent 解封（或在 qB 设置开启「对本地主机上的客户端跳过身份验证」）并核对用户名和密码"
            )
        # qBittorrent <=5.0 returns HTTP 200 "Ok."; qBittorrent >=5.1/5.3 returns HTTP 204 No Content
        login_ok = (resp.status_code == 204) or (
            resp.status_code == 200 and text.lower() == "ok."
        )
        if not login_ok:
            raise QBittorrentError(
                f"qBittorrent 登录失败 (HTTP {resp.status_code}): {text or '请检查用户名/密码或 WebUI CSRF 设置'}"
            )
        # Capture all session cookies (`SID`, `QBT_SID_<port>`, etc.)
        new_cookies = dict(resp.cookies.items())
        if new_cookies:
            self._session_cookies = new_cookies

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        retry_auth: bool = True,
    ) -> httpx.Response:
        if not self.base_url:
            raise QBittorrentError("未配置 qBittorrent 地址 (qb_base_url)")

        async def _send(client: httpx.AsyncClient) -> httpx.Response:
            if not self._session_cookies and (self.settings.qb_username or self.settings.qb_password):
                await self._login(client)
            for k, v in self._session_cookies.items():
                client.cookies.set(k, v)
            resp = await client.request(
                method,
                f"{self.base_url}{path}",
                params=params,
                data=data,
                files=files,
                headers=self._csrf_headers(),
                timeout=20.0,
            )
            if resp.status_code in (401, 403) and retry_auth and (
                self.settings.qb_username or self.settings.qb_password
            ):
                self._session_cookies = {}
                client.cookies.clear()
                await self._login(client)
                for k, v in self._session_cookies.items():
                    client.cookies.set(k, v)
                resp = await client.request(
                    method,
                    f"{self.base_url}{path}",
                    params=params,
                    data=data,
                    files=files,
                    headers=self._csrf_headers(),
                    timeout=20.0,
                )
            return resp

        if self._external_client is not None:
            resp = await _send(self._external_client)
        else:
            # Always talk to LAN/local qBittorrent directly, ignoring outbound HTTP_PROXY env vars
            async with httpx.AsyncClient(timeout=20.0, trust_env=False) as client:
                resp = await _send(client)

        if resp.status_code >= 400:
            raise QBittorrentError(
                f"qBittorrent {method} {path} 失败 (HTTP {resp.status_code}): {resp.text}"
            )
        return resp

    def reset_session(self) -> None:
        self._session_cookies = {}

    async def check_connection(self) -> dict[str, Any]:
        version_resp = await self._request("GET", "/api/v2/app/version")
        api_resp = await self._request("GET", "/api/v2/app/webapiVersion")
        return {
            "ok": True,
            "base_url": self.base_url,
            "version": version_resp.text.strip(),
            "webapi_version": api_resp.text.strip(),
            "save_path": self.settings.qb_save_path,
            "relative_path": self.settings.qb_relative_path,
            "category": self.settings.qb_category,
        }

    async def submit(self, task_id: str, url: str) -> SubmittedDownload:
        # Save directly into qb_save_path (no opaque task-xxx subfolder).
        # Exact file or torrent root folder is resolved from qB's `content_path` on completion.
        base_save = self.settings.qb_save_path.rstrip("/")

        form_data: dict[str, Any] = {
            "urls": url,
            "tags": task_id,
            "autoTMM": "false",
        }
        if base_save:
            form_data["savepath"] = base_save
        if self.settings.qb_category:
            form_data["category"] = self.settings.qb_category

        added_ids: list[str] = []
        raw_payload: Any = ""
        try:
            resp = await self._request("POST", "/api/v2/torrents/add", data=form_data)
            body = resp.text.strip()
            raw_payload = body
            if body:
                if body.startswith("{"):
                    # qBittorrent v5.3+ (WebAPI >= 2.16) returns JSON:
                    # {"added_torrent_ids":[...],"failure_count":0,"pending_count":0,"success_count":1}
                    try:
                        parsed = json.loads(body)
                    except json.JSONDecodeError as exc:
                        raise QBittorrentError(f"qBittorrent 添加任务返回异常 JSON: {body}") from exc
                    raw_payload = parsed
                    success_count = int(parsed.get("success_count", 0) or 0)
                    pending_count = int(parsed.get("pending_count", 0) or 0)
                    added_ids = [
                        str(x).strip().lower()
                        for x in (parsed.get("added_torrent_ids") or [])
                        if str(x).strip()
                    ]
                    if success_count <= 0 and pending_count <= 0 and not added_ids:
                        raise QBittorrentError(f"qBittorrent 添加任务被拒绝: {body}")
                elif body.lower() != "ok.":
                    raise QBittorrentError(f"qBittorrent 添加任务被拒绝: {body}")
        except QBittorrentError as exc:
            # qBittorrent v5.3+ returns HTTP 409 Conflict when the torrent already exists in qB.
            # If the torrent is already tracked in qB (by tag or info_hash), adopt it idempotently.
            if "HTTP 409" not in str(exc):
                raise
            mag_hash = extract_magnet_info_hash(url)
            existing_items: list[dict[str, Any]] = []
            for query_params in (
                {"tag": task_id},
                ({"hashes": mag_hash.lower()} if mag_hash else None),
            ):
                if not query_params:
                    continue
                lookup = await self._request("GET", "/api/v2/torrents/info", params=query_params)
                found = lookup.json()
                if isinstance(found, list) and found:
                    existing_items = found
                    break
            if not existing_items:
                raise
            existing_hash = str(existing_items[0].get("hash") or mag_hash).strip().lower()
            if existing_hash:
                added_ids = [existing_hash]
            raw_payload = {"adopted_existing": True, "hash": existing_hash}
            logger.info(
                "Adopted existing qBittorrent torrent on HTTP 409 for task=%s hash=%s",
                task_id,
                existing_hash,
            )

        info_hash = added_ids[0] if added_ids else extract_magnet_info_hash(url)
        raw_rel = self.settings.qb_relative_path.strip()
        rel_base = raw_rel.rstrip("/") if raw_rel != "/" else "/"

        logger.info(
            "Submitted qBittorrent task id=%s info_hash=%s savepath=%s",
            task_id,
            info_hash,
            base_save,
        )
        return SubmittedDownload(
            info_hash=info_hash,
            staging_parent_cid=0,
            staging_folder_cid=0,
            staging_folder_name="",
            ingest_relative_path=rel_base,
            raw_response={"response": raw_payload, "savepath": base_save},
        )

    async def poll(
        self,
        *,
        info_hash: str,
        source_url: str,
        staging_folder_cid: int,
        task_id: str = "",
    ) -> DownloadPollResult:
        params: dict[str, Any] = {}
        if info_hash:
            params["hashes"] = info_hash.lower()
        elif task_id:
            params["tag"] = task_id

        resp = await self._request("GET", "/api/v2/torrents/info", params=params)
        items = resp.json()
        if not isinstance(items, list) or not items:
            # Fallback lookup by tag if hash lookup returned empty (e.g. non-magnet URL)
            if info_hash and task_id:
                resp2 = await self._request("GET", "/api/v2/torrents/info", params={"tag": task_id})
                items = resp2.json()

        if not isinstance(items, list) or not items:
            return DownloadPollResult(state=CloudDownloadState.NOT_FOUND, progress=0.0)

        item = items[0]
        raw_state = str(item.get("state", "")).lower()
        progress_ratio = float(item.get("progress", 0.0) or 0.0)
        percent = round(progress_ratio * 100.0, 1)
        name = str(item.get("name", ""))

        if raw_state in _QB_FAILED_STATES:
            return DownloadPollResult(
                state=CloudDownloadState.FAILED,
                progress=percent,
                task_name=name,
                error_message=f"qBittorrent 任务异常 (state={item.get('state')})",
                raw_task=item,
            )

        if progress_ratio >= 1.0 or raw_state in _QB_COMPLETED_STATES:
            resolved_path, resolved_files = await self._resolve_completed_paths(
                item=item, info_hash=str(item.get("hash") or info_hash).strip().lower()
            )
            return DownloadPollResult(
                state=CloudDownloadState.COMPLETED,
                progress=100.0,
                file_count=len(resolved_files) if resolved_files else 1,
                task_name=name,
                raw_task=item,
                resolved_ingest_path=resolved_path,
                resolved_files=resolved_files,
            )

        dl_state = (
            CloudDownloadState.QUEUED
            if raw_state in ("queueddl", "metadl", "allocating", "stalleddl")
            else CloudDownloadState.DOWNLOADING
        )
        return DownloadPollResult(
            state=dl_state,
            progress=percent,
            task_name=name,
            raw_task=item,
        )

    async def _resolve_completed_paths(
        self, *, item: dict[str, Any], info_hash: str
    ) -> tuple[str, list[str] | None]:
        """Map qBittorrent's `content_path` (and torrent file list if rootless) onto MEDIA_ROOT."""
        raw_rel = self.settings.qb_relative_path.strip()
        rel_base = raw_rel.rstrip("/") if raw_rel != "/" else ""
        base_save = self.settings.qb_save_path.replace("\\", "/").rstrip("/")
        save_path = str(item.get("save_path") or "").replace("\\", "/").rstrip("/")
        content_path = str(item.get("content_path") or "").replace("\\", "/").rstrip("/")
        name = str(item.get("name") or "").strip()

        def _join_rel(sub: str) -> str:
            clean = sub.lstrip("/")
            if not clean:
                return rel_base
            return str(PurePosixPath(rel_base) / clean) if rel_base else clean

        # Compute sub-path relative to qb_save_path (or torrent's save_path)
        anchor = base_save or save_path
        if content_path and anchor:
            if content_path == anchor or content_path == save_path:
                # Rootless multi-file torrent directly in save_path -> query exact torrent files
                explicit: list[str] = []
                if info_hash:
                    try:
                        f_resp = await self._request(
                            "GET", "/api/v2/torrents/files", params={"hash": info_hash}
                        )
                        f_items = f_resp.json()
                        if isinstance(f_items, list):
                            sub_prefix = ""
                            if save_path and base_save and save_path.startswith(base_save + "/"):
                                sub_prefix = save_path[len(base_save) + 1 :]
                            for f in f_items:
                                fname = str(f.get("name") or "").replace("\\", "/").lstrip("/")
                                if fname:
                                    full_sub = f"{sub_prefix}/{fname}" if sub_prefix else fname
                                    explicit.append(_join_rel(full_sub))
                    except Exception as exc:
                        logger.warning(
                            "Failed to fetch qB torrent files for %s: %s", info_hash, exc
                        )
                base_dir = (
                    _join_rel(save_path[len(base_save) + 1 :])
                    if save_path and base_save and save_path.startswith(base_save + "/")
                    else rel_base
                )
                return base_dir, explicit or None
            if content_path.startswith(anchor + "/"):
                sub = content_path[len(anchor) + 1 :]
                return _join_rel(sub), None
            if save_path and content_path.startswith(save_path + "/"):
                sub = content_path[len(save_path) + 1 :]
                return _join_rel(sub), None

        # Fallback when mocked/older qB doesn't return content_path
        if name:
            return _join_rel(name), None
        return rel_base, None

    async def cleanup_after_ingest(
        self,
        *,
        info_hash: str,
        staging_folder_cid: int,
        delete_empty_folder: bool = True,
        delete_task_record: bool = False,
    ) -> None:
        # Never delete BT source files automatically on regular ingest so seeding continues uninterrupted!
        return None

    async def delete_torrents(
        self, hashes: list[str], *, delete_files: bool = True
    ) -> dict[str, Any]:
        """Remove old replaced torrents from qBittorrent (and optionally their downloaded files)."""
        cleaned = [h.strip().lower() for h in hashes if h and h.strip()]
        unique = list(dict.fromkeys(cleaned))
        if not unique:
            return {"ok": True, "deleted": 0, "hashes": []}
        await self._request(
            "POST",
            "/api/v2/torrents/delete",
            data={
                "hashes": "|".join(unique),
                "deleteFiles": "true" if delete_files else "false",
            },
        )
        logger.info(
            "Deleted %d old qBittorrent torrent(s) (deleteFiles=%s): %s",
            len(unique),
            delete_files,
            unique,
        )
        return {"ok": True, "deleted": len(unique), "hashes": unique}
