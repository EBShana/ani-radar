from __future__ import annotations

import asyncio
import base64
import logging
import random
import re
import time
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import parse_qs, urlparse

from p115client import P115Client, P115OpenClient

from app.core.config import Settings
from app.services.downloaders.base import (
    BaseDownloader,
    CloudDownloadState,
    DownloadPollResult,
    SubmittedDownload,
)

logger = logging.getLogger(__name__)

_BTIH_HEX_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_BTIH_B32_RE = re.compile(r"^[A-Z2-7a-z]{32}$")


def extract_magnet_info_hash(url: str) -> str:
    """Extract normalized 40-char lowercase hex info_hash from a magnet URI.

    Supports both 40-char hex and 32-char Base32 btih hashes.
    Returns empty string if the URL is not a magnet URI or has no btih.
    """
    text = (url or "").strip()
    if not text.lower().startswith("magnet:?"):
        return ""
    parsed = urlparse(text)
    query = parse_qs(parsed.query)
    for xt in query.get("xt", []):
        lower_xt = xt.strip()
        prefix = "urn:btih:"
        if not lower_xt.lower().startswith(prefix):
            continue
        raw_hash = lower_xt[len(prefix) :].strip()
        if _BTIH_HEX_RE.match(raw_hash):
            return raw_hash.lower()
        if _BTIH_B32_RE.match(raw_hash):
            try:
                decoded = base64.b32decode(raw_hash.upper())
                return decoded.hex().lower()
            except Exception:
                return raw_hash.lower()
    return ""


def _is_115_ok(resp: Any) -> bool:
    if not isinstance(resp, dict):
        return False
    if "state" in resp:
        return bool(resp["state"])
    if "errno" in resp:
        return int(resp["errno"]) == 0
    if "errNo" in resp:
        return int(resp["errNo"]) == 0
    if "code" in resp:
        return int(resp["code"]) == 0
    return True


def _extract_115_error(resp: Any) -> str:
    if not isinstance(resp, dict):
        return str(resp)
    for key in ("error_msg", "error", "message", "msg"):
        val = resp.get(key)
        if val:
            code = resp.get("errno") or resp.get("errNo") or resp.get("errcode") or resp.get("code")
            return f"{val} (code={code})" if code not in (None, 0, "") else str(val)
    return str(resp)


def _extract_cid_from_mkdir(resp: dict[str, Any]) -> int:
    candidates: list[Any] = [
        resp.get("cid"),
        resp.get("file_id"),
        resp.get("aid"),
    ]
    data = resp.get("data")
    if isinstance(data, dict):
        candidates.extend([data.get("file_id"), data.get("cid"), data.get("id")])
    for value in candidates:
        if value is not None and str(value).isdigit() and int(value) > 0:
            return int(value)
    return 0


def _extract_info_hash_from_add_resp(resp: dict[str, Any]) -> str:
    if not isinstance(resp, dict):
        return ""
    if resp.get("info_hash"):
        return str(resp["info_hash"]).strip().lower()
    for container_key in ("result", "data"):
        container = resp.get(container_key)
        if isinstance(container, dict) and container.get("info_hash"):
            return str(container["info_hash"]).strip().lower()
        if isinstance(container, list) and container:
            first = container[0]
            if isinstance(first, dict) and first.get("info_hash"):
                return str(first["info_hash"]).strip().lower()
    return ""


def _extract_entry_id(item: dict[str, Any]) -> str:
    """Extract an entry's OWN id (file or folder) from 115 app API or web API.

    - App API (`fn` or `fc` present): `fid` is always the entry's own ID (`cid`/`pid` is parent).
    - Web API: files have `fid` as own ID (`cid` is parent); folders have `cid` as own ID (no `fid`).
    """
    if "fn" in item or "fc" in item:
        candidates = (item.get("fid"), item.get("file_id"), item.get("cid"))
    elif item.get("fid"):
        candidates = (item.get("fid"), item.get("file_id"))
    else:
        candidates = (item.get("cid"), item.get("file_id"))
    for raw in candidates:
        if raw is not None and str(raw).strip():
            return str(raw).strip()
    return ""


def _extract_dir_cid(item: dict[str, Any]) -> int | None:
    """Extract a directory's OWN cid from either 115 app API (`fs_files_app`) or web API (`fs_files`).

    - App API (`fn` or `fc` present): `fid` is the folder's own ID, whereas `pid`/`cid` is parent.
    - Web API (no `fn`/`fc`): `cid` is the folder's own ID, `pid` is parent.
    """
    if "fn" in item or "fc" in item:
        candidates = (item.get("fid"), item.get("file_id"), item.get("cid"))
    else:
        candidates = (item.get("cid"), item.get("fid"), item.get("file_id"))
    for raw in candidates:
        if raw is not None and str(raw).strip().isdigit():
            return int(str(raw).strip())
    return None


def _extract_file_list(resp: dict[str, Any]) -> list[dict[str, Any]]:
    data = resp.get("data")
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        for key in ("list", "files", "data"):
            val = data.get(key)
            if isinstance(val, list):
                return [item for item in val if isinstance(item, dict)]
    return []


def _extract_task_list(resp: dict[str, Any]) -> list[dict[str, Any]]:
    tasks = resp.get("tasks")
    if isinstance(tasks, list):
        return [item for item in tasks if isinstance(item, dict)]
    data = resp.get("data")
    if isinstance(data, dict):
        for key in ("tasks", "list"):
            val = data.get(key)
            if isinstance(val, list):
                return [item for item in val if isinstance(item, dict)]
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    return []


_P115_RATE_LIMIT_CODES = {"10021", "429", "990001"}
_P115_RATE_LIMIT_HINTS = ("10021", "429", "too many requests", "rate limit", "过于频繁", "操作频繁", "限流")
_P115_QUOTA_CODES = {"10004", "10014", "10015"}
_P115_QUOTA_HINTS = ("配额", "额度", "次数已用完", "离线次数", "离线配额", "已达上限", "配额不足", "quota")


def _is_115_rate_limit_resp(resp: Any) -> bool:
    if not isinstance(resp, dict):
        return False
    for key in ("errcode", "errno", "errNo", "code"):
        val = resp.get(key)
        if val is not None and str(val).strip() in _P115_RATE_LIMIT_CODES:
            return True
    msg = " ".join(str(resp.get(k) or "") for k in ("error_msg", "error", "message", "msg")).lower()
    return any(hint in msg for hint in _P115_RATE_LIMIT_HINTS)


def _is_115_quota_resp(resp: Any) -> bool:
    if not isinstance(resp, dict):
        return False
    for key in ("errcode", "errno", "errNo", "code"):
        val = resp.get(key)
        if val is not None and str(val).strip() in _P115_QUOTA_CODES:
            return True
    msg = " ".join(str(resp.get(k) or "") for k in ("error_msg", "error", "message", "msg")).lower()
    return any(hint in msg for hint in _P115_QUOTA_HINTS)


def _parse_int_field(obj: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        raw = obj.get(key)
        if raw is None or raw == "":
            continue
        try:
            return int(raw)
        except (TypeError, ValueError):
            continue
    return None


class P115Error(RuntimeError):
    """Raised when a 115 API call fails."""


class P115QuotaError(P115Error):
    """Raised when 115 cloud server rejects submission due to offline quota exhaustion."""


class P115RateLimitError(P115Error):
    """Raised when 115 cloud server rejects submission due to temporary rate limiting."""


class P115Downloader(BaseDownloader):
    """115 Cloud Drive offline downloader supporting both Cookie and Open API modes.

    Key design guarantees:
    1. Every task gets an isolated cloud folder under `p115_staging_cid` named after
       `task_id` (`external_ref`), so files from different tasks can never mix.
    2. Completion detection combines:
       - 115 offline task status (`status == 2`), AND
       - Cloud folder materialization verification (`fs_files` count > 0), with
         fallback to folder check when instant-transfer tasks vanish from `task_list`.
    """

    def __init__(
        self,
        settings: Settings,
        client: P115Client | P115OpenClient | None = None,
        task_list_cache_ttl: float = 10.0,
        dir_cache_ttl: float = 5.0,
        api_min_interval_ms: int | None = None,
    ) -> None:
        self.settings = settings
        self._client = client
        # In-memory QR login sessions: uid -> {uid, time, sign, app}
        self._qr_sessions: dict[str, dict[str, Any]] = {}
        # Short TTL cache for offline task list to respect 115 QPS limits (avoids errcode 10021)
        self._task_list_cache_ttl: float = task_list_cache_ttl
        self._task_list_cache_at: float = 0.0
        self._task_list_cache: list[dict[str, Any]] = []
        # Short TTL cache for staging directory listing to prevent redundant fs_files bursts
        self._dir_cache_ttl: float = 0.0 if task_list_cache_ttl <= 0 else dir_cache_ttl
        self._dir_cache: dict[int, tuple[float, list[dict[str, Any]]]] = {}
        # Global serialized rate limiter for ALL 115 cloud API calls (with ±20% jitter + 10021 cooldown)
        self._api_lock = asyncio.Lock()
        self._last_api_at: float = 0.0
        self._cooldown_until: float = 0.0
        # 115 cloud quota cache (5 min TTL) + pause window when server-side quota is exhausted
        self._quota_cache_ttl: float = 0.0 if task_list_cache_ttl <= 0 else 300.0
        self._quota_cache_at: float = 0.0
        self._quota_cache: dict[str, Any] | None = None
        self._cloud_quota_pause_until: float = 0.0
        self._cloud_quota_pause_reason: str = ""
        self._cloud_quota_pause_month: str = ""
        # Default 0ms when a mock client is injected in unit tests unless explicitly specified
        self._api_interval_override_ms: int | None = (
            api_min_interval_ms if api_min_interval_ms is not None else (0 if client is not None else None)
        )

    def _effective_api_interval_ms(self) -> int:
        if self._api_interval_override_ms is not None:
            return max(0, self._api_interval_override_ms)
        return max(0, int(getattr(self.settings, "p115_api_min_interval_ms", 800) or 0))

    async def _call_115(self, coro_factory: Callable[[], Awaitable[Any]]) -> Any:
        """Execute any 115 cloud API request under a global serial rate-limiter with ±20% jitter
        and automatic 15s backoff cooldown upon 115 rate-limit error codes (e.g. 10021 / 429)."""
        async with self._api_lock:
            now = time.monotonic()
            if self._cooldown_until > now:
                wait_cd = self._cooldown_until - now
                logger.warning("115 API 处于防风控冷却期，等待 %.1fs 后继续请求", wait_cd)
                await asyncio.sleep(wait_cd)
                now = time.monotonic()

            interval_ms = self._effective_api_interval_ms()
            if interval_ms > 0 and self._last_api_at > 0:
                jittered = (interval_ms / 1000.0) * random.uniform(0.8, 1.2)
                elapsed = now - self._last_api_at
                if elapsed < jittered:
                    await asyncio.sleep(jittered - elapsed)

            try:
                resp = await coro_factory()
            finally:
                self._last_api_at = time.monotonic()

            if _is_115_rate_limit_resp(resp):
                self._cooldown_until = time.monotonic() + 15.0
                logger.warning(
                    "检测到 115 接口频率风控响应（将自动冷却 15s）: %s",
                    _extract_115_error(resp),
                )
            return resp

    @property
    def is_open_mode(self) -> bool:
        return self.settings.p115_auth_mode == "open"

    def _load_cookies(self) -> str:
        if self.settings.p115_cookies.strip():
            return self.settings.p115_cookies.strip()
        cookie_file = Path(self.settings.p115_cookies_file)
        if cookie_file.exists():
            return cookie_file.read_text(encoding="utf-8").strip()
        return ""

    def save_cookies(self, cookies: str) -> None:
        self.settings.p115_cookies = cookies.strip()
        cookie_file = Path(self.settings.p115_cookies_file)
        cookie_file.parent.mkdir(parents=True, exist_ok=True)
        cookie_file.write_text(cookies.strip(), encoding="utf-8")
        # Reset cached client so next call uses fresh cookies
        self._client = None

    def get_client(self) -> P115Client | P115OpenClient:
        if self._client is not None:
            return self._client

        if self.is_open_mode:
            if not self.settings.p115_access_token and not self.settings.p115_refresh_token:
                raise P115Error("115 Open API 未配置 access_token / refresh_token")
            self._client = P115OpenClient(
                access_token=self.settings.p115_access_token,
                refresh_token=self.settings.p115_refresh_token,
                app_id=self.settings.p115_app_id,
                console_qrcode=False,
            )
            return self._client

        cookies = self._load_cookies()
        if not cookies:
            raise P115Error("115 Cookie 未配置，请先配置 ANI_RADAR_P115_COOKIES 或使用扫码登录")
        self._client = P115Client(cookies, console_qrcode=False)
        return self._client

    def reset_client(self) -> None:
        self._client = None
        self._quota_cache_at = 0.0
        self._quota_cache = None
        self.clear_cloud_quota_pause()

    def clear_cloud_quota_pause(self) -> None:
        self._cloud_quota_pause_until = 0.0
        self._cloud_quota_pause_reason = ""
        self._cloud_quota_pause_month = ""

    def mark_cloud_quota_paused(self, reason: str, pause_seconds: float = 1800.0) -> None:
        self._cloud_quota_pause_until = time.monotonic() + max(60.0, pause_seconds)
        self._cloud_quota_pause_reason = reason
        self._cloud_quota_pause_month = datetime.now().astimezone().strftime("%Y-%m")
        self._quota_cache_at = 0.0

    def needs_cloud_quota_reprobe(self) -> bool:
        """True when a previous cloud-quota pause window has expired and should be re-checked."""
        return (
            self._cloud_quota_pause_until > 0
            and time.monotonic() >= self._cloud_quota_pause_until
        )

    def get_defer_state(self) -> tuple[str, str] | None:
        """Return `(kind, reason)` if 115 cloud-side quota pause or rate-limit cooldown is active."""
        now = time.monotonic()
        current_month = datetime.now().astimezone().strftime("%Y-%m")
        if self._cloud_quota_pause_until > 0:
            if self._cloud_quota_pause_month and self._cloud_quota_pause_month != current_month:
                # Calendar month rolled over -> immediately clear cloud quota pause so queue resumes
                self.clear_cloud_quota_pause()
            elif self._cloud_quota_pause_until > now:
                return (
                    "cloud_quota",
                    self._cloud_quota_pause_reason
                    or "115 云端离线配额已用完，已自动排队等待配额恢复后继续提交",
                )
        if self._cooldown_until > now:
            wait_sec = max(1, int(self._cooldown_until - now) + 1)
            return (
                "rate_limit",
                f"115 接口频控冷却中，约 {wait_sec} 秒后自动继续提交",
            )
        return None

    async def get_cloud_quota(self, *, force_refresh: bool = False) -> dict[str, Any] | None:
        """Query 115's official cloud offline quota (`get_quota_info`) with a 5-min TTL cache.

        Returns `{"total": int, "used": int, "surplus": int}` when available, or `None` if
        unauthenticated / unsupported / temporarily unreachable (graceful fallback).
        """
        now = time.monotonic()
        if (
            not force_refresh
            and self._quota_cache is not None
            and self._quota_cache_ttl > 0
            and (now - self._quota_cache_at) < self._quota_cache_ttl
        ):
            return dict(self._quota_cache)

        try:
            client = self.get_client()
        except Exception:
            return None

        method_name = "clouddownload_quota_info_open" if self.is_open_mode else "clouddownload_quota_info"
        fn = getattr(client, method_name, None)
        if fn is None:
            return None

        try:
            resp = await self._call_115(lambda: fn(async_=True))
        except Exception as exc:
            logger.debug("查询 115 云端配额失败（忽略，回退本地配额统计）: %s", exc)
            return None

        if not isinstance(resp, dict) or not _is_115_ok(resp):
            return None

        payload = resp.get("data") if isinstance(resp.get("data"), dict) else resp
        total = _parse_int_field(payload, "total", "count")
        # 115 Cookie API (`?ac=get_quota_info`) returns `total` (总数) & `quota` (剩余);
        # 115 Open API (`/open/offline/get_quota_info`) returns `count` (总数), `surplus` (剩余), `used` (已用).
        surplus = _parse_int_field(payload, "surplus", "quota", "left", "remain", "remaining")
        used = _parse_int_field(payload, "used")

        if (total is None or surplus is None) and isinstance(payload.get("package"), list):
            pkg_list = [p for p in payload["package"] if isinstance(p, dict)]
            if pkg_list:
                pkg_total = sum(_parse_int_field(p, "count", "total") or 0 for p in pkg_list)
                pkg_surplus = sum(_parse_int_field(p, "surplus", "quota", "left") or 0 for p in pkg_list)
                pkg_used = sum(_parse_int_field(p, "used") or 0 for p in pkg_list)
                if total is None and pkg_total > 0:
                    total = pkg_total
                if surplus is None and (pkg_surplus > 0 or pkg_total > 0):
                    surplus = pkg_surplus
                if used is None and pkg_used > 0:
                    used = pkg_used

        if surplus is None and total is not None and used is not None:
            surplus = max(0, total - used)
        if used is None and total is not None and surplus is not None:
            used = max(0, total - surplus)

        # Never fabricate surplus=0 when the response lacks a valid remaining quota field
        if surplus is None:
            logger.debug("115 云端配额响应缺少剩余字段，忽略: keys=%s", list(payload.keys()))
            return None

        info: dict[str, Any] = {
            "total": total if total is not None else ((used or 0) + surplus),
            "used": used if used is not None else 0,
            "surplus": surplus,
        }
        self._quota_cache = info
        self._quota_cache_at = time.monotonic()

        if info["total"] > 0 and info["surplus"] <= 0:
            self.mark_cloud_quota_paused(
                f"115 账号云端离线配额已用完（{info['used']} / {info['total']}），已自动排队等待配额恢复",
                pause_seconds=1800.0,
            )
        elif info["surplus"] > 0 and self._cloud_quota_pause_until > 0:
            self.clear_cloud_quota_pause()
        return dict(info)

    async def start_qrcode_login(self, app: str = "alipaymini") -> dict[str, Any]:
        """Generate a 115 QR code for login (defaults to alipaymini to avoid web IP risk).

        Follows p115client's own login_with_qrcode pattern: obtain token/QR via the
        universal web token endpoint, then bind the target device slot (`app`) when
        exchanging `uid` in `login_qrcode_scan_result`.
        """
        token_resp = await P115Client.login_qrcode_token(app="web", async_=True)
        if not _is_115_ok(token_resp) or "data" not in token_resp:
            raise P115Error(f"获取 115 登录二维码失败: {_extract_115_error(token_resp)}")
        data = token_resp["data"]
        uid = data["uid"]
        self._qr_sessions[uid] = {
            "uid": uid,
            "time": data.get("time"),
            "sign": data.get("sign"),
            "app": app,
        }
        # Workaround for p115client==0.0.9.8 bug: login_qrcode() builds payload={"uid": uid}
        # but forgets to pass `params=payload` to get_request().
        png_bytes = await P115Client.login_qrcode(
            uid, app="web", params={"uid": uid}, async_=True
        )
        return {
            "uid": uid,
            "app": app,
            "qrcode_content": data.get("qrcode", f"https://115.com/scan/dg-{uid}"),
            "qrcode_image_base64": base64.b64encode(png_bytes).decode("ascii"),
        }

    async def check_qrcode_login(self, uid: str, wait_timeout: float = 3.0) -> dict[str, Any]:
        """Poll QR login status; persists cookies automatically once confirmed.

        Note: 115's `/get/status/` is a ~30s long-polling endpoint. We bound each
        poll by `wait_timeout` seconds so HTTP callers receive `waiting` promptly
        without hanging or timing out.
        """
        session = self._qr_sessions.get(uid)
        if not session:
            raise P115Error(f"未找到扫码会话 uid={uid}，请重新生成二维码")
        try:
            status_resp = await asyncio.wait_for(
                P115Client.login_qrcode_scan_status(
                    {"uid": session["uid"], "time": session["time"], "sign": session["sign"]},
                    async_=True,
                ),
                timeout=wait_timeout,
            )
        except TimeoutError:
            return {"status": "waiting", "message": "等待扫码"}
        data = status_resp.get("data", {}) if isinstance(status_resp, dict) else {}
        qr_status = data.get("status")
        # 115 QR status: 0=waiting, 1=scanned waiting confirm, 2=confirmed, -1=expired, -2=canceled
        if qr_status == 2:
            result = await P115Client.login_qrcode_scan_result(
                uid, app=session["app"], async_=True
            )
            cookie_dict = (result.get("data") or {}).get("cookie") or {}
            if not cookie_dict:
                raise P115Error(f"扫码确认后未拿到 Cookie: {_extract_115_error(result)}")
            cookie_str = "; ".join(f"{k}={v}" for k, v in cookie_dict.items())
            self.save_cookies(cookie_str)
            self._qr_sessions.pop(uid, None)
            return {"status": "confirmed", "message": "115 扫码登录成功，Cookie 已保存"}
        if qr_status == 1:
            return {"status": "scanned", "message": "已扫码，请在手机端确认登录"}
        if qr_status in (-1, -2):
            self._qr_sessions.pop(uid, None)
            return {"status": "expired", "message": "二维码已过期或被取消，请重新获取"}
        return {"status": "waiting", "message": "等待扫码"}

    async def check_connection(self) -> dict[str, Any]:
        client = self.get_client()
        if self.is_open_mode:
            resp = await self._call_115(lambda: client.user_info_open(async_=True))
        else:
            resp = await self._call_115(lambda: client.user_info(async_=True))
        if not _is_115_ok(resp):
            raise P115Error(f"115 账号校验失败: {_extract_115_error(resp)}")
        return {
            "ok": True,
            "auth_mode": self.settings.p115_auth_mode,
            "staging_cid": str(self.settings.p115_staging_cid),
            "staging_relative_path": self.settings.p115_staging_relative_path,
            "user": resp.get("data", resp),
        }

    async def _list_dir_entries(
        self, cid: int, limit: int = 100, *, force_refresh: bool = False
    ) -> list[dict[str, Any]]:
        now = time.monotonic()
        if not force_refresh and self._dir_cache_ttl > 0:
            cached = self._dir_cache.get(cid)
            if cached is not None and (now - cached[0]) < self._dir_cache_ttl:
                return cached[1]

        client = self.get_client()
        if self.is_open_mode:
            resp = await self._call_115(
                lambda: client.fs_files_open(
                    {"cid": cid, "limit": limit, "show_dir": 1, "o": "user_utime", "asc": 0},
                    async_=True,
                )
            )
        else:
            # Prefer fs_files_app over webapi fs_files to reduce rate-limit risk;
            # sort newest-first (`user_utime` desc) so recently completed offline items appear first.
            resp = await self._call_115(
                lambda: client.fs_files_app(
                    {
                        "cid": cid,
                        "limit": limit,
                        "show_dir": 1,
                        "cur": 1,
                        "o": "user_utime",
                        "asc": 0,
                        "record_open_time": 0,
                    },
                    async_=True,
                )
            )
        if not _is_115_ok(resp):
            raise P115Error(f"读取 115 目录 cid={cid} 失败: {_extract_115_error(resp)}")
        entries = _extract_file_list(resp)
        if self._dir_cache_ttl > 0 and entries:
            self._dir_cache[cid] = (time.monotonic(), entries)
        return entries

    async def create_staging_folder(self, folder_name: str, parent_cid: int) -> int:
        """Create an isolated staging directory for a single download task."""
        client = self.get_client()
        if self.is_open_mode:
            resp = await self._call_115(
                lambda: client.fs_mkdir_open(
                    {"file_name": folder_name, "pid": parent_cid}, async_=True
                )
            )
        else:
            resp = await self._call_115(
                lambda: client.fs_mkdir(
                    {"cname": folder_name, "pid": parent_cid}, async_=True
                )
            )
        self._dir_cache.pop(parent_cid, None)

        if _is_115_ok(resp):
            cid = _extract_cid_from_mkdir(resp)
            if cid > 0:
                return cid

        # If folder already exists (e.g. errno 20004), locate it in parent_cid
        entries = await self._list_dir_entries(parent_cid, limit=200, force_refresh=True)
        for item in entries:
            name = item.get("n") or item.get("fn") or item.get("file_name") or ""
            is_dir = ("fid" not in item and "cid" in item) or str(item.get("fc", "")) == "0"
            if name == folder_name and is_dir:
                found_cid = _extract_dir_cid(item)
                if found_cid is not None:
                    return found_cid

        raise P115Error(
            f"在 115 父目录 cid={parent_cid} 下创建任务隔离目录 '{folder_name}' 失败: {_extract_115_error(resp)}"
        )

    async def submit(self, task_id: str, url: str) -> SubmittedDownload:
        # Download directly into p115_staging_cid (no opaque task-xxx subfolder).
        # Upon completion, `poll()` matches the task's cloud `file_id` / `name` to resolve
        # the exact file or folder path inside `p115_staging_relative_path`.
        parent_cid = self.settings.p115_staging_cid

        client = self.get_client()
        if self.is_open_mode:
            resp = await self._call_115(
                lambda: client.clouddownload_task_add_urls_open(
                    {"urls": url, "wp_path_id": parent_cid}, async_=True
                )
            )
        else:
            resp = await self._call_115(
                lambda: client.clouddownload_task_add_url(
                    {"url": url, "wp_path_id": parent_cid}, async_=True
                )
            )

        # Handle duplicate task gracefully (115 errcode/errno 10008 = task already exists)
        errcode = resp.get("errcode") or resp.get("errno") or resp.get("code")
        if not _is_115_ok(resp) and str(errcode) != "10008":
            err_text = _extract_115_error(resp)
            if _is_115_quota_resp(resp):
                reason = f"115 云端离线配额不足（{err_text}），已自动排队等待配额恢复后继续提交"
                self.mark_cloud_quota_paused(reason, pause_seconds=1800.0)
                raise P115QuotaError(reason)
            if _is_115_rate_limit_resp(resp):
                raise P115RateLimitError(
                    f"115 接口触发频控限流（{err_text}），冷却后将自动继续提交"
                )
            raise P115Error(f"提交 115 离线下载失败: {err_text}")

        info_hash = _extract_info_hash_from_add_resp(resp) or extract_magnet_info_hash(url)
        # Invalidate cached task list & staging dir listing so next poll sees the fresh state
        self._task_list_cache_at = 0.0
        self._dir_cache.pop(parent_cid, None)
        if self._quota_cache is not None and str(errcode) != "10008":
            if self._quota_cache.get("surplus", 0) > 0:
                self._quota_cache["surplus"] = max(0, int(self._quota_cache["surplus"]) - 1)
                self._quota_cache["used"] = int(self._quota_cache.get("used", 0)) + 1
        raw_rel = self.settings.p115_staging_relative_path.strip()
        rel_base = raw_rel.rstrip("/") if raw_rel != "/" else "/"

        logger.info(
            "Submitted 115 offline task id=%s info_hash=%s parent_cid=%s",
            task_id,
            info_hash,
            parent_cid,
        )
        return SubmittedDownload(
            info_hash=info_hash,
            staging_parent_cid=parent_cid,
            staging_folder_cid=0,
            staging_folder_name="",
            ingest_relative_path=rel_base,
            raw_response=resp if isinstance(resp, dict) else {},
        )

    async def list_directories(self, parent_cid: int = 0, limit: int = 100) -> list[dict[str, Any]]:
        """List child folders under `parent_cid` so users can pick `staging_cid`.
        Returns `cid` as exact string to prevent JavaScript 53-bit integer precision loss on 19-digit 115 CIDs."""
        entries = await self._list_dir_entries(parent_cid, limit=limit, force_refresh=True)
        dirs: list[dict[str, Any]] = []
        for item in entries:
            is_dir = str(item.get("fc", "")) == "0" or ("fid" not in item and "cid" in item)
            if not is_dir:
                continue
            cid_int = _extract_dir_cid(item)
            name_val = item.get("fn") or item.get("n") or item.get("file_name") or ""
            if cid_int is not None:
                dirs.append({"cid": str(cid_int), "name": str(name_val)})
        return dirs

    async def _fetch_recent_offline_tasks(self, *, force_refresh: bool = False) -> list[dict[str, Any]]:
        """Fetch recent offline tasks via `clouddownload_task_list` with a short TTL cache.

        Note: Always prefer `clouddownload_task_list` (`?ac=task_lists`) over
        `clouddownload_task` (`?ac=get_user_task`) because:
        1. `task_lists` consistently reports `status == 2` for completed tasks, whereas
           `get_user_task` reports `status == 1` even when finished.
        2. One `task_lists` call covers 30 tasks at once, preventing 115 `errcode=10021`
           frequency limits when monitoring multiple active downloads.
        """
        now = time.monotonic()
        if (
            not force_refresh
            and self._task_list_cache_at > 0
            and (now - self._task_list_cache_at) < self._task_list_cache_ttl
        ):
            return self._task_list_cache

        client = self.get_client()
        collected: list[dict[str, Any]] = []
        for page in range(1, 6):
            if self.is_open_mode:
                resp = await self._call_115(
                    lambda p=page: client.clouddownload_task_list_open({"page": p}, async_=True)
                )
            else:
                resp = await self._call_115(
                    lambda p=page: client.clouddownload_task_list(
                        {"page": p, "page_size": 30}, async_=True
                    )
                )
            if not _is_115_ok(resp):
                raise P115Error(f"查询 115 离线列表失败: {_extract_115_error(resp)}")

            tasks = _extract_task_list(resp)
            if not tasks:
                break
            collected.extend(tasks)

            page_count = resp.get("page_count") or (resp.get("data") or {}).get("page_count")
            if page_count is not None and page >= int(page_count):
                break
            if len(tasks) < 30:
                break

        self._task_list_cache = collected
        self._task_list_cache_at = time.monotonic()
        return collected

    async def _find_offline_task(self, info_hash: str, source_url: str) -> dict[str, Any] | None:
        target_hash = info_hash.strip().lower()
        target_url = source_url.strip()

        tasks = await self._fetch_recent_offline_tasks()
        for item in tasks:
            item_hash = str(item.get("info_hash", "")).strip().lower()
            item_url = str(item.get("url", "")).strip()
            if target_hash and item_hash == target_hash:
                return item
            if target_url and item_url == target_url:
                return item
        return None

    async def poll(
        self,
        *,
        info_hash: str,
        source_url: str,
        staging_folder_cid: int,
    ) -> DownloadPollResult:
        """Detect whether the 115 offline task is truly completed.

        Two-step verification:
        1. Check 115 offline task status (`status == 2` means completed, `-1` means failed).
        2. Verify files have actually materialized in `staging_folder_cid` (also serves
           as a fallback when instant-transfer tasks disappear from the task list).
        """
        task_item = await self._find_offline_task(info_hash, source_url)

        if task_item is None:
            # Instant-transfer or cleared task record fallback: inspect isolated task folder
            if staging_folder_cid > 0:
                entries = await self._list_dir_entries(staging_folder_cid, limit=50)
                if entries:
                    return DownloadPollResult(
                        state=CloudDownloadState.COMPLETED,
                        progress=100.0,
                        file_count=len(entries),
                        task_name="",
                    )
            return DownloadPollResult(
                state=CloudDownloadState.NOT_FOUND,
                progress=0.0,
                file_count=0,
            )

        raw_status = int(task_item.get("status", 0))
        display_status = str(task_item.get("display_status", "")).strip().lower()
        status_text = str(task_item.get("status_text", "")).strip()
        display_percent = task_item.get("display_percent")
        raw_percent = task_item.get("percentDone", task_item.get("percent", 0.0))
        percent = float(
            display_percent
            if display_percent not in (None, "", 0)
            else (raw_percent or 0.0)
        )
        task_name = str(task_item.get("name", ""))

        # Failure detection (legacy status < 0 OR new display_status failure strings)
        is_failed = raw_status < 0 or display_status in (
            "failed",
            "error",
            "illegal",
            "expired",
            "canceled",
            "cancelled",
        )
        if is_failed:
            err_msg = (
                str(
                    task_item.get("err_msg")
                    or task_item.get("errmsg")
                    or (status_text if status_text and status_text != "下载成功" else "")
                )
                or f"115 离线任务失败 (status={raw_status}, display_status={display_status}, errcode={task_item.get('errcode', '')})"
            )
            return DownloadPollResult(
                state=CloudDownloadState.FAILED,
                progress=percent,
                task_name=task_name,
                error_message=err_msg,
                raw_task=task_item,
            )

        # Completion detection:
        # - Legacy 115 tasks: status == 2 (often with percentDone == 99)
        # - New 115 tasks: status == 1 + display_status == "finished" / status_text == "下载成功"
        is_completed = (
            raw_status == 2
            or display_status in ("finished", "done", "completed", "success")
            or status_text in ("下载成功", "已完成")
        )
        if is_completed:
            raw_rel = self.settings.p115_staging_relative_path.strip()
            rel_base = raw_rel.rstrip("/") if raw_rel != "/" else ""
            # Legacy per-task folder compatibility (when staging_folder_cid > 0)
            if staging_folder_cid > 0:
                entries = await self._list_dir_entries(staging_folder_cid, limit=50)
                file_count = len(entries)
                if file_count == 0:
                    return DownloadPollResult(
                        state=CloudDownloadState.DOWNLOADING,
                        progress=99.9,
                        file_count=0,
                        task_name=task_name,
                        raw_task=task_item,
                    )
                return DownloadPollResult(
                    state=CloudDownloadState.COMPLETED,
                    progress=100.0,
                    file_count=file_count,
                    task_name=task_name,
                    raw_task=task_item,
                )

            # Direct download into p115_staging_cid: resolve exact file/folder name via file_id or task_name
            actual_wp_path_id = str(task_item.get("wp_path_id") or "").strip()
            if (
                actual_wp_path_id.isdigit()
                and self.settings.p115_staging_cid > 0
                and int(actual_wp_path_id) != self.settings.p115_staging_cid
            ):
                logger.warning(
                    "115 offline task '%s' landed in wp_path_id=%s instead of configured p115_staging_cid=%s",
                    task_name,
                    actual_wp_path_id,
                    self.settings.p115_staging_cid,
                )
            target_fid = str(
                task_item.get("file_id") or task_item.get("delete_file_id") or ""
            ).strip()
            matched_name = ""

            def _match_in_entries(items: list[dict[str, Any]]) -> str:
                if target_fid and target_fid != "0":
                    for item in items:
                        item_fid = _extract_entry_id(item)
                        if item_fid == target_fid:
                            return str(
                                item.get("fn") or item.get("n") or item.get("file_name") or ""
                            ).strip()
                if task_name:
                    task_stem = PurePosixPath(task_name).stem.lower()
                    for item in items:
                        nm = str(
                            item.get("fn") or item.get("n") or item.get("file_name") or ""
                        ).strip()
                        if nm == task_name:
                            return nm
                    for item in items:
                        nm = str(
                            item.get("fn") or item.get("n") or item.get("file_name") or ""
                        ).strip()
                        if nm and PurePosixPath(nm).stem.lower() == task_stem:
                            return nm
                return ""

            lookup_cid = (
                self.settings.p115_staging_cid
                if self.settings.p115_staging_cid > 0
                else (int(actual_wp_path_id) if actual_wp_path_id.isdigit() else 0)
            )
            entries = await self._list_dir_entries(lookup_cid, limit=200)
            matched_name = _match_in_entries(entries)
            if not matched_name and self._dir_cache_ttl > 0:
                entries = await self._list_dir_entries(
                    lookup_cid, limit=200, force_refresh=True
                )
                matched_name = _match_in_entries(entries)
            if not matched_name:
                if entries and task_name:
                    matched_name = task_name
                else:
                    # Cloud listing hasn't settled yet
                    return DownloadPollResult(
                        state=CloudDownloadState.DOWNLOADING,
                        progress=99.9,
                        file_count=0,
                        task_name=task_name,
                        raw_task=task_item,
                    )

            resolved_path = (
                str(PurePosixPath(rel_base) / matched_name) if rel_base else matched_name
            )
            logger.info(
                "115 离线完成解析: task='%s', lookup_cid=%s, wp_path_id=%s, file_id=%s -> 匹配='%s', 挂载路径='%s'",
                task_name,
                lookup_cid,
                actual_wp_path_id or "-",
                target_fid or "-",
                matched_name,
                resolved_path,
            )
            return DownloadPollResult(
                state=CloudDownloadState.COMPLETED,
                progress=100.0,
                file_count=1,
                task_name=matched_name or task_name,
                raw_task=task_item,
                resolved_ingest_path=resolved_path,
            )

        state = CloudDownloadState.DOWNLOADING if raw_status == 1 else CloudDownloadState.QUEUED
        return DownloadPollResult(
            state=state,
            progress=percent,
            task_name=task_name,
            raw_task=task_item,
        )

    async def cleanup_after_ingest(
        self,
        *,
        info_hash: str,
        staging_folder_cid: int,
        delete_empty_folder: bool = True,
        delete_task_record: bool = False,
    ) -> None:
        client = self.get_client()

        if delete_task_record and info_hash:
            try:
                if self.is_open_mode:
                    await self._call_115(
                        lambda: client.clouddownload_task_del_open(
                            {"info_hash": info_hash, "del_source_file": 0}, async_=True
                        )
                    )
                else:
                    await self._call_115(
                        lambda: client.clouddownload_task_del(
                            {"hash[0]": info_hash, "flag": 0}, async_=True
                        )
                    )
                self._task_list_cache_at = 0.0
            except Exception as exc:
                logger.warning("Failed to clean 115 offline record %s: %s", info_hash, exc)

        # Only remove legacy per-task folders; never delete the shared p115_staging_cid root
        if (
            delete_empty_folder
            and staging_folder_cid > 0
            and staging_folder_cid != self.settings.p115_staging_cid
        ):
            try:
                entries = await self._list_dir_entries(
                    staging_folder_cid, limit=5, force_refresh=True
                )
                if not entries:
                    if self.is_open_mode:
                        await self._call_115(
                            lambda: client.fs_delete_open(
                                {"file_ids": staging_folder_cid}, async_=True
                            )
                        )
                    else:
                        await self._call_115(
                            lambda: client.fs_delete(staging_folder_cid, async_=True)
                        )
                    self._dir_cache.pop(staging_folder_cid, None)
                    logger.info("Cleaned empty 115 staging folder cid=%s", staging_folder_cid)
            except Exception as exc:
                logger.warning(
                    "Failed to clean empty 115 staging folder cid=%s: %s",
                    staging_folder_cid,
                    exc,
                )
