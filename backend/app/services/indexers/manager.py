from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.catalog import DiscoveredSubgroup
from app.services.downloaders.p115 import extract_magnet_info_hash
from app.services.downloaders.torrent import torrent_bytes_to_magnet
from app.services.indexers.base import BaseIndexer, ReleaseItem
from app.services.indexers.providers import (
    DmhyIndexer,
    GenericRssIndexer,
    MikanIndexer,
    NyaaIndexer,
)
from app.services.parser.anime_parser import evaluate_release, parse_anime_title
from app.services.parser.subgroups import extract_harvestable_subgroups

logger = logging.getLogger(__name__)


class IndexerManager:
    """Aggregates Mikan / DMHY / Nyaa / custom RSS indexers with anime title parsing & scoring."""

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings
        self._http_client = http_client
        self.builtin: dict[str, BaseIndexer] = {}
        self._pending_subgroups: dict[str, dict[str, Any]] = {}
        self.rebuild_builtin()

    def record_subgroups_from_items(self, items: list[ReleaseItem]) -> None:
        """Passively harvest canonical subgroup names from RSS / search results."""
        for item in items:
            parsed = item.parsed or parse_anime_title(item.title)
            if not parsed.subgroup:
                continue
            is_bd = parsed.source == "BDRip"
            for canon in extract_harvestable_subgroups(parsed.subgroup):
                rec = self._pending_subgroups.get(canon)
                if rec is None:
                    self._pending_subgroups[canon] = {
                        "count": 1,
                        "is_bd": is_bd,
                        "is_web": not is_bd,
                    }
                else:
                    rec["count"] += 1
                    if is_bd:
                        rec["is_bd"] = True
                    else:
                        rec["is_web"] = True

    async def flush_discovered_subgroups(self, session: AsyncSession) -> int:
        """Persist buffered harvested subgroups into `discovered_subgroups`."""
        if not self._pending_subgroups:
            return 0
        pending = dict(self._pending_subgroups)
        self._pending_subgroups.clear()

        now_dt = datetime.now(timezone.utc)
        flushed = 0
        for name, meta in pending.items():
            row = await session.get(DiscoveredSubgroup, name)
            new_cat = (
                "both"
                if (meta["is_bd"] and meta["is_web"])
                else ("bd" if meta["is_bd"] else "web")
            )
            if row is None:
                session.add(
                    DiscoveredSubgroup(
                        name=name,
                        aliases=[],
                        category=new_cat,
                        seen_count=int(meta["count"]),
                        last_seen_at=now_dt,
                    )
                )
            else:
                row.seen_count = (row.seen_count or 0) + int(meta["count"])
                row.last_seen_at = now_dt
                if row.category != new_cat and row.category != "both":
                    row.category = "both"
            flushed += 1
        await session.commit()
        return flushed

    def rebuild_builtin(self) -> None:
        self.builtin = {
            "mikan": MikanIndexer(self.settings, http_client=self._http_client),
            "dmhy": DmhyIndexer(self.settings, http_client=self._http_client),
            "nyaa": NyaaIndexer(self.settings, http_client=self._http_client),
        }

    def get_provider(self, indexer_type: str, *, base_url: str = "", name: str = "") -> BaseIndexer:
        key = indexer_type.lower()
        if not base_url and key in self.builtin:
            return self.builtin[key]
        if key == "mikan":
            return MikanIndexer(
                self.settings, base_url=base_url, name=name or "mikan", http_client=self._http_client
            )
        if key == "dmhy":
            return DmhyIndexer(
                self.settings, base_url=base_url, name=name or "dmhy", http_client=self._http_client
            )
        if key == "nyaa":
            return NyaaIndexer(
                self.settings, base_url=base_url, name=name or "nyaa", http_client=self._http_client
            )
        if key == "rss":
            return GenericRssIndexer(
                self.settings, feed_url=base_url, name=name or "rss", http_client=self._http_client
            )
        raise ValueError(f"Unsupported indexer type: {indexer_type}")

    async def search_all(
        self,
        keyword: str,
        *,
        channels: list[str] | None = None,
        limit_per_channel: int = 25,
        filter_rules: dict[str, Any] | None = None,
        only_accepted: bool = False,
    ) -> dict[str, Any]:
        selected = channels or ["mikan", "dmhy", "nyaa"]
        providers = [self.builtin[c] for c in selected if c in self.builtin]

        async def _run_one(provider: BaseIndexer) -> tuple[str, list[ReleaseItem], str]:
            try:
                items = await provider.search(keyword, limit=limit_per_channel)
                return provider.name, items, ""
            except Exception as exc:
                logger.warning("Indexer '%s' search failed for '%s': %s", provider.name, keyword, exc)
                return provider.name, [], str(exc)

        results = await asyncio.gather(*(_run_one(p) for p in providers))

        errors: dict[str, str] = {}
        deduped: list[ReleaseItem] = []
        seen_hashes: set[str] = set()
        seen_guids: set[str] = set()

        for name, items, err in results:
            if err:
                errors[name] = err
            for item in items:
                if item.info_hash and item.info_hash in seen_hashes:
                    continue
                if item.guid in seen_guids:
                    continue
                if item.info_hash:
                    seen_hashes.add(item.info_hash)
                seen_guids.add(item.guid)

                item.parsed = parse_anime_title(item.title)
                accepted, score, reasons = evaluate_release(
                    item.title, item.parsed, filter_rules, size_bytes=item.size_bytes
                )
                item.accepted = accepted
                item.score = score
                item.match_reasons = reasons
                if only_accepted and not accepted:
                    continue
                deduped.append(item)

        # Passively harvest subgroups from all fetched releases
        self.record_subgroups_from_items(deduped)

        # Sort: accepted first, then higher score, then newer publish date
        deduped.sort(
            key=lambda it: (
                it.accepted,
                it.score,
                it.published_at.timestamp() if it.published_at else 0.0,
            ),
            reverse=True,
        )
        return {
            "keyword": keyword,
            "channels": [p.name for p in providers],
            "total": len(deduped),
            "errors": errors,
            "items": deduped,
        }

    async def resolve_download_url(
        self,
        *,
        download_url: str = "",
        magnet_url: str = "",
        torrent_url: str = "",
        info_hash: str = "",
    ) -> str:
        """Convert a release's magnet or `.torrent` URL into a 115-ready magnet URI."""
        if magnet_url and magnet_url.lower().startswith("magnet:?"):
            return magnet_url
        if download_url and download_url.lower().startswith("magnet:?"):
            return download_url

        candidate_torrent = torrent_url or download_url
        if candidate_torrent and candidate_torrent.lower().startswith(("http://", "https://")):
            try:
                if self._http_client is not None:
                    resp = await self._http_client.get(
                        candidate_torrent, timeout=self.settings.indexer_timeout_seconds
                    )
                else:
                    client_kwargs: dict[str, Any] = {
                        "timeout": self.settings.indexer_timeout_seconds,
                        "follow_redirects": True,
                    }
                    if self.settings.indexer_proxy:
                        client_kwargs["proxy"] = self.settings.indexer_proxy
                    async with httpx.AsyncClient(**client_kwargs) as client:
                        resp = await client.get(candidate_torrent)
                resp.raise_for_status()
                tinfo = torrent_bytes_to_magnet(resp.content)
                return tinfo.magnet_url
            except Exception as exc:
                logger.warning("Failed to fetch/convert torrent %s: %s", candidate_torrent, exc)

        clean_hash = info_hash.strip().lower() or extract_magnet_info_hash(download_url)
        if clean_hash:
            return f"magnet:?xt=urn:btih:{clean_hash}"

        if download_url:
            return download_url
        raise ValueError("无法解析有效的磁力链接或种子下载地址")
