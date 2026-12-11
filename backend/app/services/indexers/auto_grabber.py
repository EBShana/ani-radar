from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.catalog import EpisodeStatus, SeenRelease, Series, SeriesEpisode
from app.schemas.task import CreateOfflineTaskRequest
from app.services.indexers.base import ReleaseItem
from app.services.indexers.manager import IndexerManager
from app.services.indexers.providers import MikanIndexer
from app.services.ingest.orchestrator import TaskOrchestrator
from app.services.parser.anime_parser import evaluate_release, parse_anime_title

logger = logging.getLogger(__name__)


def _release_matches_series_keywords(title: str, series: Series) -> bool:
    lower_title = title.lower()
    keywords = [k.strip() for k in (series.search_keywords or []) if k and k.strip()]
    if not keywords:
        keywords = [k for k in (series.title, series.original_title) if k]
    return any(kw.lower() in lower_title for kw in keywords)


class AutoRssPoller:
    """Monitors RSS feeds for all `monitored=True` series with missing episodes
    and automatically grabs the highest-scoring new release into 115 offline download."""

    def __init__(
        self,
        indexer_manager: IndexerManager,
        orchestrator: TaskOrchestrator,
    ) -> None:
        self.indexer_manager = indexer_manager
        self.orchestrator = orchestrator

    async def poll_monitored_series(
        self,
        session: AsyncSession,
        *,
        channels: list[str] | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        monitored = list(
            (await session.execute(select(Series).where(Series.monitored.is_(True))))
            .scalars()
            .all()
        )
        if not monitored:
            return {"monitored_series": 0, "checked_releases": 0, "grabbed": [], "errors": {}}

        # Pre-load missing main episodes per series
        series_missing: dict[int, set[int]] = {}
        for s in monitored:
            eps = list(
                (
                    await session.execute(
                        select(SeriesEpisode.ep_number).where(
                            SeriesEpisode.series_id == s.id,
                            SeriesEpisode.ep_type == 0,
                            SeriesEpisode.status == EpisodeStatus.MISSING,
                        )
                    )
                )
                .scalars()
                .all()
            )
            series_missing[s.id] = set(eps)

        # Load already seen/grabbed guids & info_hashes to avoid duplicate downloads
        seen_rows = (
            await session.execute(select(SeenRelease.guid, SeenRelease.info_hash))
        ).all()
        seen_guids = {r[0] for r in seen_rows if r[0]}
        seen_hashes = {r[1] for r in seen_rows if r[1]}

        selected_channels = channels or ["mikan", "dmhy", "nyaa"]
        errors: dict[str, str] = {}
        global_items: list[ReleaseItem] = []

        # 1. Fetch global latest RSS feeds once per cycle (efficient, low QPS)
        for ch in selected_channels:
            if ch not in self.indexer_manager.builtin:
                continue
            try:
                provider = self.indexer_manager.builtin[ch]
                fetched = await provider.fetch_latest(limit=50)
                global_items.extend(fetched)
            except Exception as exc:
                logger.warning("Auto-RSS latest fetch failed for %s: %s", ch, exc)
                errors[ch] = str(exc)

        grabbed_summary: list[dict[str, Any]] = []
        checked_count = 0

        # 2. Match candidates per monitored series
        for s in monitored:
            missing_eps = series_missing.get(s.id, set())
            # Also fetch dedicated per-Bangumi Mikan RSS if user configured `mikan_bangumi_id`
            candidates: list[ReleaseItem] = []
            if s.mikan_bangumi_id:
                try:
                    mikan = self.indexer_manager.builtin.get("mikan")
                    if isinstance(mikan, MikanIndexer):
                        candidates.extend(await mikan.fetch_bangumi(s.mikan_bangumi_id, limit=30))
                except Exception as exc:
                    errors[f"mikan:{s.mikan_bangumi_id}"] = str(exc)

            for item in global_items:
                if _release_matches_series_keywords(item.title, s):
                    candidates.append(item)

            if not candidates:
                continue

            # Score & group best candidate per missing episode (or batch)
            best_by_ep: dict[int | str, ReleaseItem] = {}
            for raw_item in candidates:
                checked_count += 1
                if raw_item.guid in seen_guids:
                    continue
                if raw_item.info_hash and raw_item.info_hash in seen_hashes:
                    continue

                parsed = parse_anime_title(raw_item.title)
                accepted, score, reasons = evaluate_release(
                    raw_item.title, parsed, s.filter_rules, size_bytes=raw_item.size_bytes
                )
                if not accepted:
                    continue

                # Determine whether this release fulfills at least one missing episode
                ep_key: int | str | None = None
                if parsed.is_batch:
                    if not missing_eps and s.total_episodes > 0:
                        continue
                    ep_key = "batch"
                elif parsed.episode is not None:
                    # If series has an episode list, only grab episodes still marked missing
                    if missing_eps and parsed.episode not in missing_eps:
                        continue
                    ep_key = parsed.episode
                else:
                    if s.media_type == "movie" and (missing_eps or s.total_episodes == 0):
                        ep_key = "movie"
                    else:
                        continue

                # Copy score/parsed onto item for selection
                raw_item.parsed = parsed
                raw_item.score = score
                raw_item.match_reasons = reasons

                prev = best_by_ep.get(ep_key)
                if prev is None or raw_item.score > prev.score:
                    best_by_ep[ep_key] = raw_item

            # Grab winners into 115 offline download
            for ep_key, winner in best_by_ep.items():
                if dry_run:
                    grabbed_summary.append(
                        {
                            "series_id": s.id,
                            "series_title": s.title,
                            "episode_key": ep_key,
                            "title": winner.title,
                            "score": winner.score,
                            "dry_run": True,
                        }
                    )
                    continue

                try:
                    resolved_url = await self.indexer_manager.resolve_download_url(
                        download_url=winner.download_url,
                        magnet_url=winner.magnet_url,
                        torrent_url=winner.torrent_url,
                        info_hash=winner.info_hash,
                    )
                    req = CreateOfflineTaskRequest(
                        url=resolved_url,
                        downloader_type=s.downloader_type or "p115",  # type: ignore[arg-type]
                        source_title=winner.title,
                        series_id=s.id,
                        bangumi_id=s.bangumi_id,
                        tmdb_id=s.tmdb_id,
                        media_type=s.media_type,  # type: ignore[arg-type]
                        season=s.season,
                        group_id=s.group_id,
                        target_dir=s.target_dir,
                        naming_preset_id=s.naming_preset_id,
                        transfer_mode=s.transfer_mode,  # type: ignore[arg-type]
                    )
                    task = await self.orchestrator.create_and_submit(session, req)

                    # Mark episode as `grabbed` if single episode
                    if isinstance(ep_key, int):
                        ep_row = (
                            await session.execute(
                                select(SeriesEpisode).where(
                                    SeriesEpisode.series_id == s.id,
                                    SeriesEpisode.season == s.season,
                                    SeriesEpisode.ep_number == ep_key,
                                    SeriesEpisode.ep_type == 0,
                                )
                            )
                        ).scalar_one_or_none()
                        if ep_row is not None and ep_row.status == EpisodeStatus.MISSING:
                            ep_row.status = EpisodeStatus.GRABBED

                    # Persist dedup record
                    stmt = sqlite_insert(SeenRelease).values(
                        {
                            "guid": winner.guid,
                            "info_hash": task.info_hash or winner.info_hash,
                            "indexer_name": winner.indexer_name,
                            "title": winner.title,
                            "download_url": resolved_url,
                            "size_bytes": winner.size_bytes,
                            "series_id": s.id,
                            "task_id": task.id,
                            "grabbed": True,
                        }
                    )
                    stmt = stmt.on_conflict_do_update(
                        index_elements=[SeenRelease.guid],
                        set_={"task_id": task.id, "grabbed": True},
                    )
                    await session.execute(stmt)
                    await session.commit()

                    seen_guids.add(winner.guid)
                    if task.info_hash:
                        seen_hashes.add(task.info_hash)

                    grabbed_summary.append(
                        {
                            "series_id": s.id,
                            "series_title": s.title,
                            "episode_key": ep_key,
                            "title": winner.title,
                            "score": winner.score,
                            "task_id": task.id,
                            "task_status": task.status,
                        }
                    )
                except Exception as exc:
                    logger.exception("Auto-grab failed for series %s (%s): %s", s.id, winner.title, exc)
                    errors[f"grab:{s.id}:{ep_key}"] = str(exc)

        return {
            "monitored_series": len(monitored),
            "checked_releases": checked_count,
            "grabbed": grabbed_summary,
            "errors": errors,
        }
