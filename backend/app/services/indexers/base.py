from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from app.core.config import Settings, httpx_proxy_kwargs
from app.services.parser.anime_parser import ParsedRelease

_SIZE_RE = re.compile(r"([\d.]+)\s*(B|KiB|KB|MiB|MB|GiB|GB|TiB|TB)", re.IGNORECASE)
_SIZE_UNITS = {
    "b": 1,
    "kb": 1000,
    "kib": 1024,
    "mb": 1000**2,
    "mib": 1024**2,
    "gb": 1000**3,
    "gib": 1024**3,
    "tb": 1000**4,
    "tib": 1024**4,
}


def parse_human_size(text: str) -> int:
    if not text:
        return 0
    if text.strip().isdigit():
        return int(text.strip())
    m = _SIZE_RE.search(text)
    if not m:
        return 0
    num = float(m.group(1))
    unit = m.group(2).lower()
    return int(num * _SIZE_UNITS.get(unit, 1))


def parse_rss_datetime(text: str) -> datetime | None:
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        return parsedate_to_datetime(raw)
    except Exception:
        pass
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except Exception:
        return None


@dataclass(slots=True)
class ReleaseItem:
    guid: str
    title: str
    indexer_name: str
    download_url: str
    magnet_url: str = ""
    torrent_url: str = ""
    info_hash: str = ""
    size_bytes: int = 0
    seeders: int | None = None
    leechers: int | None = None
    published_at: datetime | None = None
    page_url: str = ""
    parsed: ParsedRelease = field(default_factory=ParsedRelease)
    accepted: bool = True
    score: int = 0
    match_reasons: list[str] = field(default_factory=list)
    verified_series: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "guid": self.guid,
            "title": self.title,
            "indexer_name": self.indexer_name,
            "download_url": self.download_url,
            "magnet_url": self.magnet_url,
            "torrent_url": self.torrent_url,
            "info_hash": self.info_hash,
            "size_bytes": self.size_bytes,
            "seeders": self.seeders,
            "leechers": self.leechers,
            "published_at": self.published_at.isoformat() if self.published_at else None,
            "page_url": self.page_url,
            "parsed": {
                "subgroup": self.parsed.subgroup,
                "resolution": self.parsed.resolution,
                "source": self.parsed.source,
                "codec": self.parsed.codec,
                "bit_depth": self.parsed.bit_depth,
                "languages": self.parsed.languages,
                "episode": self.parsed.episode,
                "episode_range": list(self.parsed.episode_range)
                if self.parsed.episode_range
                else None,
                "is_batch": self.parsed.is_batch,
                "is_special": self.parsed.is_special,
                "version": self.parsed.version,
            },
            "accepted": self.accepted,
            "score": self.score,
            "match_reasons": self.match_reasons,
        }


class BaseIndexer(ABC):
    name: str = "base"

    def __init__(
        self,
        settings: Settings,
        *,
        base_url: str = "",
        name: str = "",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        if base_url:
            self.base_url = base_url.rstrip("/")
        if name:
            self.name = name
        self._external_client = http_client

    async def _fetch_text(self, url: str, params: dict[str, Any] | None = None) -> str:
        headers = {
            "User-Agent": self.settings.bgm_user_agent,
            "Accept": "application/rss+xml, application/xml, text/xml, */*",
        }
        if self._external_client is not None:
            resp = await self._external_client.get(
                url, params=params, headers=headers, timeout=self.settings.indexer_timeout_seconds
            )
            resp.raise_for_status()
            return resp.text

        client_kwargs: dict[str, Any] = {
            "timeout": self.settings.indexer_timeout_seconds,
            "follow_redirects": True,
            **httpx_proxy_kwargs(self.settings.indexer_proxy),
        }
        async with httpx.AsyncClient(**client_kwargs) as client:
            resp = await client.get(url, params=params, headers=headers)
            resp.raise_for_status()
            return resp.text

    @abstractmethod
    async def search(self, keyword: str, *, limit: int = 30) -> list[ReleaseItem]:
        """Search releases matching a keyword."""

    @abstractmethod
    async def fetch_latest(self, *, limit: int = 50) -> list[ReleaseItem]:
        """Fetch latest releases from RSS feed."""
