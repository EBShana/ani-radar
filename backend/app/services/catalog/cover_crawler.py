from __future__ import annotations

import asyncio
import logging
from collections import deque
from typing import Any

import httpx
from sqlalchemy import case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import DatabaseManager
from app.models.catalog import BgmSubject
from app.services.catalog.service import CatalogService

logger = logging.getLogger(__name__)

# Sentinel value written when Bangumi returns 404 or no cover image, preventing infinite retries
NO_COVER_SENTINEL = "__none__"


class CoverCrawler:
    """Gentle, resumable background crawler that fills missing cover images (and studio/region)
    for bangumi/Archive entries via Bangumi API without tripping rate limits.

    Priority order:
    1. P0 Priority Queue: subjects on the page the user is actively viewing right now.
    2. P1 Background Queue: popular & recent anime first (ranked -> high score -> newest).
    """

    def __init__(
        self,
        settings: Settings,
        db: DatabaseManager,
        catalog_service: CatalogService,
    ) -> None:
        self.settings = settings
        self.db = db
        self.catalog_service = catalog_service
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._priority_queue: deque[int] = deque()
        self._priority_set: set[int] = set()

        self.crawled_this_session: int = 0
        self.last_subject_id: int | None = None
        self.last_subject_name: str = ""
        self.last_error: str = ""

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    def enqueue_priority(self, subject_ids: list[int]) -> int:
        """Push currently viewed page's missing-cover IDs to the front of the crawl queue."""
        added = 0
        # Limit queue size so rapid paging doesn't accumulate stale items
        while len(self._priority_queue) > 200:
            old = self._priority_queue.pop()
            self._priority_set.discard(old)
        for sid in reversed(subject_ids):
            if sid not in self._priority_set:
                self._priority_set.add(sid)
                self._priority_queue.appendleft(sid)
                added += 1
        return added

    def start(self) -> bool:
        if self.is_running:
            return False
        self._stop_event.clear()
        self.last_error = ""
        self._task = asyncio.create_task(self._run_loop(), name="bgm_cover_crawler")
        logger.info(
            "Started gentle Bangumi cover crawler (interval=%.2fs)",
            self.settings.bgm_cover_crawl_interval_seconds,
        )
        return True

    async def stop(self) -> bool:
        if not self.is_running:
            return False
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        logger.info("Stopped Bangumi cover crawler")
        return True

    async def _pick_next_subject_id(self, session: AsyncSession) -> int | None:
        while self._priority_queue:
            sid = self._priority_queue.popleft()
            self._priority_set.discard(sid)
            sub = await session.get(BgmSubject, sid)
            if sub is not None and not sub.cover_url:
                return sid

        # Background smart order: ranked & popular & recent anime first
        stmt = (
            select(BgmSubject.id)
            .where((BgmSubject.cover_url == "") | (BgmSubject.cover_url.is_(None)))
            .order_by(
                case((BgmSubject.rank > 0, 0), else_=1),
                BgmSubject.score.desc(),
                BgmSubject.air_date.desc(),
                BgmSubject.id.desc(),
            )
            .limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def crawl_one(self, session: AsyncSession, subject_id: int) -> bool:
        """Fetch a single subject from Bangumi API and persist cover + studio/region metadata."""
        try:
            raw = await self.catalog_service.bgm_api.get_subject(subject_id)
            updated = await self.catalog_service.upsert_subject_from_api(session, raw)
            if not updated.cover_url:
                updated.cover_url = NO_COVER_SENTINEL
                await session.commit()
            self.crawled_this_session += 1
            self.last_subject_id = updated.id
            self.last_subject_name = updated.name_cn or updated.name
            self.last_error = ""
            return True
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            if code in (404, 410):
                sub = await session.get(BgmSubject, subject_id)
                if sub is not None:
                    sub.cover_url = NO_COVER_SENTINEL
                    await session.commit()
                return False
            if code == 429 or code >= 500:
                self.last_error = f"Bangumi API 限流/异常 (HTTP {code})，自动退避 30 秒"
                logger.warning("Cover crawler backoff on HTTP %s for subject %s", code, subject_id)
                await asyncio.sleep(30.0)
                return False
            self.last_error = f"HTTP {code}: {exc}"
            return False
        except Exception as exc:
            self.last_error = str(exc)
            logger.debug("Cover crawl error for subject %s: %s", subject_id, exc)
            await asyncio.sleep(5.0)
            return False

    async def _run_loop(self) -> None:
        try:
            while not self._stop_event.is_set():
                async with self.db.session_factory() as session:
                    sid = await self._pick_next_subject_id(session)
                    if sid is None:
                        # All subjects covered — idle quietly and check again in 60s
                        await asyncio.sleep(60.0)
                        continue
                    await self.crawl_one(session, sid)

                interval = max(0.3, float(self.settings.bgm_cover_crawl_interval_seconds))
                await asyncio.sleep(interval)
        except asyncio.CancelledError:
            raise

    async def reset_no_cover_entries(
        self, session: AsyncSession, *, only_nsfw: bool = False
    ) -> int:
        """Reset `__none__` sentinel entries back to empty so they will be re-crawled
        (e.g., after configuring a Bangumi Access Token for NSFW subjects)."""
        stmt = update(BgmSubject).where(BgmSubject.cover_url == NO_COVER_SENTINEL)
        if only_nsfw:
            stmt = stmt.where(BgmSubject.nsfw.is_(True))
        stmt = stmt.values(cover_url="")
        res = await session.execute(stmt)
        await session.commit()
        count = int(res.rowcount or 0)
        logger.info(
            "Reset %d __none__ cover entries for re-crawl (only_nsfw=%s)", count, only_nsfw
        )
        # Wake crawler immediately if running in idle sleep
        if count > 0 and self.settings.bgm_cover_crawl_enabled:
            if self.is_running:
                await self.stop()
            self.start()
        return count

    async def get_status(self, session: AsyncSession) -> dict[str, Any]:
        total = int((await session.execute(select(func.count(BgmSubject.id)))).scalar_one())
        covered = int(
            (
                await session.execute(
                    select(func.count(BgmSubject.id)).where(
                        BgmSubject.cover_url != "",
                        BgmSubject.cover_url != NO_COVER_SENTINEL,
                        BgmSubject.cover_url.is_not(None),
                    )
                )
            ).scalar_one()
        )
        no_cover = int(
            (
                await session.execute(
                    select(func.count(BgmSubject.id)).where(
                        BgmSubject.cover_url == NO_COVER_SENTINEL
                    )
                )
            ).scalar_one()
        )
        missing = int(
            (
                await session.execute(
                    select(func.count(BgmSubject.id)).where(
                        (BgmSubject.cover_url == "") | (BgmSubject.cover_url.is_(None))
                    )
                )
            ).scalar_one()
        )
        return {
            "running": self.is_running,
            "enabled": self.settings.bgm_cover_crawl_enabled,
            "interval_seconds": self.settings.bgm_cover_crawl_interval_seconds,
            "total_subjects": total,
            "covered_subjects": covered,
            "no_cover_subjects": no_cover,
            "processed_subjects": covered + no_cover,
            "missing_subjects": missing,
            "priority_queue_size": len(self._priority_queue),
            "crawled_this_session": self.crawled_this_session,
            "last_subject_id": self.last_subject_id,
            "last_subject_name": self.last_subject_name,
            "last_error": self.last_error,
        }
