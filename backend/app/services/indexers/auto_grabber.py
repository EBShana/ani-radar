from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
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
from app.services.parser.anime_parser import (
    evaluate_release,
    match_subgroup_tier,
    parse_anime_title,
)

logger = logging.getLogger(__name__)

_NORM_TITLE_RE = re.compile(r"[\s!！?？:：·・,，.。'\"「」『』【】\[\]()（）\-_/]+")
_TRAILING_PUNCT_RE = re.compile(r"[!！?？。…\s]+$")
_SEASON_SUFFIX_RE = re.compile(
    r"\s*(?:第[一二三四五六七八九十\d]+[季期部]|第\d+部分|Season\s*\d+|S\d+|Part\s*\d+|2nd\s+Season|3rd\s+Season|\d+th\s+Season)\s*$",
    re.IGNORECASE,
)


def _norm_match_text(s: str) -> str:
    return _NORM_TITLE_RE.sub("", s.lower())


def _build_search_queries(series: Series) -> list[str]:
    raw_kws = [k.strip() for k in (series.search_keywords or []) if k and k.strip()]
    if not raw_kws:
        raw_kws = [k.strip() for k in (series.title, series.original_title) if k and k.strip()]
    queries: list[str] = []
    seen: set[str] = set()

    def _add(q: str) -> None:
        cleaned = _TRAILING_PUNCT_RE.sub("", q).strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            queries.append(cleaned)

    for kw in raw_kws[:3]:
        _add(kw)
    # Add season-stripped fallback for multi-season anime (e.g. "药屋少女的呢喃 第三季" -> "药屋少女的呢喃")
    for kw in raw_kws[:2]:
        stripped = _SEASON_SUFFIX_RE.sub("", _TRAILING_PUNCT_RE.sub("", kw)).strip()
        if stripped and len(stripped) >= 2:
            _add(stripped)
    return queries[:4]


def _release_matches_series_keywords(title: str, series: Series) -> bool:
    lower_title = title.lower()
    norm_title = _norm_match_text(title)
    keywords = [k.strip() for k in (series.search_keywords or []) if k and k.strip()]
    if not keywords:
        keywords = [k for k in (series.title, series.original_title) if k]
    for kw in keywords:
        if kw.lower() in lower_title:
            return True
        norm_kw = _norm_match_text(kw)
        if len(norm_kw) >= 2 and norm_kw in norm_title:
            return True
    return False


@dataclass(slots=True)
class _ScoredCandidate:
    item: ReleaseItem
    tier: str  # "preferred" | "fallback" | "fallback_any"
    subgroup: str
    rank_idx: int
    score: int


@dataclass(slots=True)
class _SelectedWinner:
    ep_key: int | str
    cand: _ScoredCandidate
    is_upgrade: bool
    replaces_file_paths: list[str]


def _tier_weight(tier: str) -> int:
    """Priority order: preferred (3) > configured fallback (2) > any fallback (1)."""
    if tier == "preferred":
        return 3
    if tier == "fallback":
        return 2
    if tier == "fallback_any":
        return 1
    return 0


def _stored_tier(tier: str) -> str:
    """Normalize runtime tier for DB persistence ('fallback_any' -> 'fallback')."""
    return "preferred" if tier == "preferred" else "fallback"


def _is_better_candidate(a: _ScoredCandidate, b: _ScoredCandidate | None) -> bool:
    """Preferred > configured fallback > any fallback; within same tier, higher score wins."""
    if b is None:
        return True
    tier_a = _tier_weight(a.tier)
    tier_b = _tier_weight(b.tier)
    if tier_a != tier_b:
        return tier_a > tier_b
    return a.score > b.score


class AutoRssPoller:
    """Monitors RSS feeds and performs active missing-episode searches with two-tier
    subgroup rules (locked first-priority preferred subgroup + multi-source fallback
    subgroups + automatic fallback->preferred upgrade replacement)."""

    def __init__(
        self,
        indexer_manager: IndexerManager,
        orchestrator: TaskOrchestrator,
    ) -> None:
        self.indexer_manager = indexer_manager
        self.orchestrator = orchestrator

    async def _load_series_episode_state(
        self,
        session: AsyncSession,
        series: Series,
        *,
        aired_only: bool,
    ) -> tuple[dict[int, SeriesEpisode], set[int], dict[int, SeriesEpisode], bool]:
        """Return (ep_map, missing_ep_nums, upgradeable_eps, has_ep_records).

        - `missing_ep_nums`: main episodes in `missing` state (filtered to aired if `aired_only=True`).
        - `upgradeable_eps`: main episodes already `available` or `grabbed` from a non-preferred
          (fallback) subgroup, eligible to be replaced when a locked `preferred` release arrives.
        """
        today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        all_main_eps = list(
            (
                await session.execute(
                    select(SeriesEpisode).where(
                        SeriesEpisode.series_id == series.id,
                        SeriesEpisode.ep_type == 0,
                    )
                )
            )
            .scalars()
            .all()
        )
        if not all_main_eps:
            return {}, set(), {}, False

        ep_map: dict[int, SeriesEpisode] = {}
        missing_eps: set[int] = set()
        upgradeable_eps: dict[int, SeriesEpisode] = {}
        has_pref_configured = bool(
            (series.filter_rules or {}).get("preferred_subgroups") or series.locked_subgroup
        )

        for ep in all_main_eps:
            ep_map[ep.ep_number] = ep
            if ep.status == EpisodeStatus.MISSING:
                if aired_only and ep.air_date and len(ep.air_date) >= 10 and ep.air_date[:10] > today_iso:
                    continue
                missing_eps.add(ep.ep_number)
            elif (
                has_pref_configured
                and ep.status in (EpisodeStatus.AVAILABLE, EpisodeStatus.GRABBED)
                and ep.subgroup_tier != "preferred"
                and ep.source_tier != "bd"
            ):
                upgradeable_eps[ep.ep_number] = ep

        return ep_map, missing_eps, upgradeable_eps, True

    def _select_winners(
        self,
        series: Series,
        candidates: list[ReleaseItem],
        *,
        missing_eps: set[int],
        upgradeable_eps: dict[int, SeriesEpisode],
        has_ep_records: bool,
        seen_guids: set[str],
        seen_hashes: set[str],
    ) -> tuple[list[_SelectedWinner], str, int]:
        """Evaluate candidates with preferred-source locking & fallback->preferred upgrade selection.

        Returns `(winners, newly_locked_subgroup, checked_count)`.
        """
        if series.subscribe_mode == "bd_only":
            return [], "", 0
        checked_count = 0
        initial_pool: list[_ScoredCandidate] = []
        current_locked = (series.locked_subgroup or "").strip()

        for raw_item in candidates:
            checked_count += 1
            if raw_item.guid in seen_guids:
                continue
            if raw_item.info_hash and raw_item.info_hash in seen_hashes:
                continue

            parsed = parse_anime_title(raw_item.title)
            accepted, score, reasons = evaluate_release(
                raw_item.title,
                parsed,
                series.filter_rules,
                size_bytes=raw_item.size_bytes,
                locked_subgroup=current_locked,
            )
            if not accepted:
                continue

            tier, matched_grp, rank_idx = match_subgroup_tier(
                parsed.subgroup,
                series.filter_rules,
                locked_subgroup=current_locked,
            )
            if tier == "rejected":
                continue

            raw_item.parsed = parsed
            raw_item.score = score
            raw_item.match_reasons = reasons
            initial_pool.append(
                _ScoredCandidate(
                    item=raw_item,
                    tier=tier,
                    subgroup=matched_grp or parsed.subgroup,
                    rank_idx=rank_idx,
                    score=score,
                )
            )

        # Lock preferred subgroup on first search to the highest-priority preferred subgroup found!
        newly_locked = ""
        effective_locked = current_locked
        if not effective_locked:
            pref_found = [c for c in initial_pool if c.tier == "preferred"]
            if pref_found:
                # Lowest rank_idx = highest priority in `preferred_subgroups`
                best_pref = min(pref_found, key=lambda c: (c.rank_idx, -c.score))
                effective_locked = best_pref.subgroup
                newly_locked = effective_locked

        # Re-classify pool against effective_locked so preferred source is strictly uniform
        pool: list[_ScoredCandidate] = []
        for cand in initial_pool:
            if newly_locked:
                tier, matched_grp, rank_idx = match_subgroup_tier(
                    cand.item.parsed.subgroup if cand.item.parsed else "",
                    series.filter_rules,
                    locked_subgroup=effective_locked,
                )
                if tier == "rejected":
                    continue
                cand = _ScoredCandidate(
                    item=cand.item,
                    tier=tier,
                    subgroup=matched_grp or (cand.item.parsed.subgroup if cand.item.parsed else ""),
                    rank_idx=rank_idx,
                    score=cand.score,
                )
            pool.append(cand)

        best_single: dict[int, tuple[_ScoredCandidate, bool, list[str]]] = {}
        best_batch: tuple[_ScoredCandidate, bool, list[str]] | None = None
        best_movie: tuple[_ScoredCandidate, bool, list[str]] | None = None

        for cand in pool:
            parsed = cand.item.parsed
            if parsed is None:
                continue

            if parsed.is_batch:
                can_fill_missing = bool(missing_eps) or (not has_ep_records and series.total_episodes == 0)
                can_upgrade_batch = cand.tier == "preferred" and bool(upgradeable_eps)
                if not can_fill_missing and not can_upgrade_batch:
                    continue
                is_upg = can_upgrade_batch
                replaces: list[str] = []
                if is_upg:
                    rng = parsed.episode_range
                    for ep_n, old_ep in upgradeable_eps.items():
                        if rng is None or (rng[0] <= ep_n <= rng[1]):
                            if old_ep.file_path:
                                replaces.append(old_ep.file_path)
                if best_batch is None or _is_better_candidate(cand, best_batch[0]):
                    best_batch = (cand, is_upg, replaces)
            elif parsed.episode is not None:
                ep_num = parsed.episode
                is_missing = (ep_num in missing_eps) or (not has_ep_records)
                old_upg_ep = upgradeable_eps.get(ep_num)
                is_upgrade = (not is_missing) and (old_upg_ep is not None) and (cand.tier == "preferred")
                if not is_missing and not is_upgrade:
                    continue
                replaces = [old_upg_ep.file_path] if (is_upgrade and old_upg_ep and old_upg_ep.file_path) else []
                prev = best_single.get(ep_num)
                if prev is None or _is_better_candidate(cand, prev[0]):
                    best_single[ep_num] = (cand, is_upgrade, replaces)
            elif series.media_type == "movie":
                is_missing = bool(missing_eps) or (not has_ep_records)
                old_upg_ep = upgradeable_eps.get(1)
                is_upgrade = (not is_missing) and (old_upg_ep is not None) and (cand.tier == "preferred")
                if not is_missing and not is_upgrade:
                    continue
                replaces = [old_upg_ep.file_path] if (is_upgrade and old_upg_ep and old_upg_ep.file_path) else []
                if best_movie is None or _is_better_candidate(cand, best_movie[0]):
                    best_movie = (cand, is_upgrade, replaces)

        winners: list[_SelectedWinner] = []
        uncovered_missing = missing_eps - set(best_single.keys()) if has_ep_records else set()
        use_batch = best_batch is not None and (
            len(uncovered_missing) >= 2
            or (
                not best_single
                and (
                    len(missing_eps) >= 2
                    or not has_ep_records
                    or (best_batch[1] and len(upgradeable_eps) >= 2)
                )
            )
        )
        if use_batch and best_batch is not None:
            b_cand, b_upg, b_replaces = best_batch
            winners.append(
                _SelectedWinner(
                    ep_key="batch",
                    cand=b_cand,
                    is_upgrade=b_upg,
                    replaces_file_paths=b_replaces,
                )
            )
            rng = b_cand.item.parsed.episode_range if b_cand.item.parsed else None
            if rng is not None:
                for ep_num in sorted(best_single.keys()):
                    if rng[0] <= ep_num <= rng[1]:
                        continue
                    s_cand, s_upg, s_rep = best_single[ep_num]
                    winners.append(
                        _SelectedWinner(
                            ep_key=ep_num,
                            cand=s_cand,
                            is_upgrade=s_upg,
                            replaces_file_paths=s_rep,
                        )
                    )
        else:
            for ep_num in sorted(best_single.keys()):
                s_cand, s_upg, s_rep = best_single[ep_num]
                winners.append(
                    _SelectedWinner(
                        ep_key=ep_num,
                        cand=s_cand,
                        is_upgrade=s_upg,
                        replaces_file_paths=s_rep,
                    )
                )
            if not winners and best_movie is not None:
                m_cand, m_upg, m_rep = best_movie
                winners.append(
                    _SelectedWinner(
                        ep_key="movie",
                        cand=m_cand,
                        is_upgrade=m_upg,
                        replaces_file_paths=m_rep,
                    )
                )

        # Only persist lock if at least one preferred winner is actually chosen
        if newly_locked and not any(w.cand.tier == "preferred" for w in winners):
            newly_locked = ""

        return winners, newly_locked, checked_count

    async def _commit_winners(
        self,
        session: AsyncSession,
        series: Series,
        winners: list[_SelectedWinner],
        newly_locked_subgroup: str,
        *,
        dry_run: bool,
        seen_guids: set[str],
        seen_hashes: set[str],
        errors: dict[str, str],
    ) -> list[dict[str, Any]]:
        grabbed_summary: list[dict[str, Any]] = []

        if newly_locked_subgroup and not dry_run and not series.locked_subgroup:
            series.locked_subgroup = newly_locked_subgroup

        for w in winners:
            winner = w.cand.item
            persisted_tier = _stored_tier(w.cand.tier)
            if dry_run:
                grabbed_summary.append(
                    {
                        "series_id": series.id,
                        "series_title": series.title,
                        "episode_key": w.ep_key,
                        "title": winner.title,
                        "indexer": winner.indexer_name,
                        "score": w.cand.score,
                        "subgroup": w.cand.subgroup,
                        "subgroup_tier": persisted_tier,
                        "is_upgrade": w.is_upgrade,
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
                    downloader_type=series.downloader_type or "p115",  # type: ignore[arg-type]
                    source_title=winner.title,
                    series_id=series.id,
                    bangumi_id=series.bangumi_id,
                    tmdb_id=series.tmdb_id,
                    media_type=series.media_type,  # type: ignore[arg-type]
                    season=series.season,
                    group_id=series.group_id,
                    target_dir=series.target_dir,
                    naming_preset_id=series.naming_preset_id,
                    transfer_mode=series.transfer_mode,  # type: ignore[arg-type]
                    conflict_policy="overwrite" if w.is_upgrade else "",
                    subgroup=w.cand.subgroup,
                    subgroup_tier=persisted_tier,  # type: ignore[arg-type]
                    is_upgrade=w.is_upgrade,
                    replaces_file_paths=w.replaces_file_paths,
                )
                task = await self.orchestrator.create_and_submit(session, req)

                if isinstance(w.ep_key, int):
                    ep_row = (
                        await session.execute(
                            select(SeriesEpisode).where(
                                SeriesEpisode.series_id == series.id,
                                SeriesEpisode.season == series.season,
                                SeriesEpisode.ep_number == w.ep_key,
                                SeriesEpisode.ep_type == 0,
                            )
                        )
                    ).scalar_one_or_none()
                    if ep_row is not None:
                        if ep_row.status == EpisodeStatus.MISSING:
                            ep_row.status = EpisodeStatus.GRABBED
                            ep_row.subgroup = w.cand.subgroup
                            ep_row.subgroup_tier = persisted_tier
                        elif w.is_upgrade and ep_row.status == EpisodeStatus.GRABBED:
                            ep_row.subgroup = w.cand.subgroup
                            ep_row.subgroup_tier = persisted_tier

                stmt = sqlite_insert(SeenRelease).values(
                    {
                        "guid": winner.guid,
                        "info_hash": task.info_hash or winner.info_hash,
                        "indexer_name": winner.indexer_name,
                        "title": winner.title,
                        "download_url": resolved_url,
                        "size_bytes": winner.size_bytes,
                        "series_id": series.id,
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
                        "series_id": series.id,
                        "series_title": series.title,
                        "episode_key": w.ep_key,
                        "title": winner.title,
                        "indexer": winner.indexer_name,
                        "score": w.cand.score,
                        "subgroup": w.cand.subgroup,
                        "subgroup_tier": persisted_tier,
                        "is_upgrade": w.is_upgrade,
                        "task_id": task.id,
                        "task_status": str(task.status),
                    }
                )
            except Exception as exc:
                logger.warning(
                    "Grab failed for series %s ep=%s: %s", series.id, w.ep_key, exc
                )
                errors[f"series:{series.id}:ep:{w.ep_key}"] = str(exc)

        return grabbed_summary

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

        if global_items:
            self.indexer_manager.record_subgroups_from_items(global_items)
            try:
                await self.indexer_manager.flush_discovered_subgroups(session)
            except Exception as exc:
                logger.debug("Subgroup flush skipped: %s", exc)

        grabbed_summary: list[dict[str, Any]] = []
        checked_count = 0

        # 2. Match candidates per monitored series (handles both missing & fallback->preferred upgrade)
        for s in monitored:
            _, missing_eps, upgradeable_eps, has_ep_records = await self._load_series_episode_state(
                session, s, aired_only=False
            )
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

            winners, newly_locked, checked = self._select_winners(
                s,
                candidates,
                missing_eps=missing_eps,
                upgradeable_eps=upgradeable_eps,
                has_ep_records=has_ep_records,
                seen_guids=seen_guids,
                seen_hashes=seen_hashes,
            )
            checked_count += checked
            if not winners:
                continue

            grabbed = await self._commit_winners(
                session,
                s,
                winners,
                newly_locked,
                dry_run=dry_run,
                seen_guids=seen_guids,
                seen_hashes=seen_hashes,
                errors=errors,
            )
            grabbed_summary.extend(grabbed)

        return {
            "monitored_series": len(monitored),
            "checked_releases": checked_count,
            "grabbed": grabbed_summary,
            "errors": errors,
        }

    async def search_missing_for_series(
        self,
        session: AsyncSession,
        series: Series,
        *,
        channels: list[str] | None = None,
        dry_run: bool = False,
        seen_guids: set[str] | None = None,
        seen_hashes: set[str] | None = None,
    ) -> dict[str, Any]:
        """Actively query indexers by keyword for a single series to find and grab
        all aired missing episodes AND upgrade any fallback episodes to the locked preferred subgroup."""
        if series.subscribe_mode == "bd_only":
            return {
                "series_id": series.id,
                "series_title": series.title,
                "aired_missing_count": 0,
                "upgradeable_count": 0,
                "locked_subgroup": series.locked_subgroup,
                "searched_queries": [],
                "checked_releases": 0,
                "grabbed": [],
                "errors": {},
                "skipped_reason": "该作品设为「老番仅等 BD 全集」，已跳过 WEB 单集搜索（请使用 BD 洗版搜索）",
            }
        today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        _, aired_missing, upgradeable_eps, has_ep_records = await self._load_series_episode_state(
            session, series, aired_only=True
        )

        if has_ep_records and not aired_missing and not upgradeable_eps:
            return {
                "series_id": series.id,
                "series_title": series.title,
                "aired_missing_count": 0,
                "upgradeable_count": 0,
                "locked_subgroup": series.locked_subgroup,
                "searched_queries": [],
                "checked_releases": 0,
                "grabbed": [],
                "errors": {},
                "skipped_reason": "无已播出的缺失剧集或待洗版备选剧集",
            }
        if (
            not has_ep_records
            and series.air_date
            and len(series.air_date) >= 10
            and series.air_date[:10] > today_iso
        ):
            return {
                "series_id": series.id,
                "series_title": series.title,
                "aired_missing_count": 0,
                "upgradeable_count": 0,
                "locked_subgroup": series.locked_subgroup,
                "searched_queries": [],
                "checked_releases": 0,
                "grabbed": [],
                "errors": {},
                "skipped_reason": f"尚未开播 ({series.air_date})",
            }

        if seen_guids is None or seen_hashes is None:
            seen_rows = (
                await session.execute(select(SeenRelease.guid, SeenRelease.info_hash))
            ).all()
            seen_guids = {r[0] for r in seen_rows if r[0]}
            seen_hashes = {r[1] for r in seen_rows if r[1]}

        rule_channels = (
            series.filter_rules.get("channels")
            if isinstance(series.filter_rules, dict)
            else None
        )
        selected_channels = (
            channels
            or (rule_channels if isinstance(rule_channels, list) and rule_channels else None)
            or ["mikan", "dmhy", "nyaa"]
        )

        errors: dict[str, str] = {}
        candidates: list[ReleaseItem] = []
        searched_queries: list[str] = []

        if series.mikan_bangumi_id:
            try:
                mikan = self.indexer_manager.builtin.get("mikan")
                if isinstance(mikan, MikanIndexer):
                    candidates.extend(await mikan.fetch_bangumi(series.mikan_bangumi_id, limit=50))
                    searched_queries.append(f"mikan_id:{series.mikan_bangumi_id}")
            except Exception as exc:
                errors[f"mikan:{series.mikan_bangumi_id}"] = str(exc)

        queries = _build_search_queries(series)
        seen_cand_guids: set[str] = {c.guid for c in candidates if c.guid}
        target_eps = aired_missing | set(upgradeable_eps.keys())

        for idx, kw in enumerate(queries):
            if idx > 0 and candidates and target_eps:
                covered_eps = set()
                for c in candidates:
                    p = parse_anime_title(c.title)
                    if p.episode is not None:
                        covered_eps.add(p.episode)
                if target_eps.issubset(covered_eps):
                    break
            res = await self.indexer_manager.search_all(
                kw, channels=selected_channels, limit_per_channel=30
            )
            searched_queries.append(kw)
            for ch_name, err_msg in (res.get("errors") or {}).items():
                errors[ch_name] = err_msg
            for item in res.get("items") or []:
                if item.guid and item.guid in seen_cand_guids:
                    continue
                if item.guid:
                    seen_cand_guids.add(item.guid)
                candidates.append(item)

        winners, newly_locked, checked_count = self._select_winners(
            series,
            candidates,
            missing_eps=aired_missing,
            upgradeable_eps=upgradeable_eps,
            has_ep_records=has_ep_records,
            seen_guids=seen_guids,
            seen_hashes=seen_hashes,
        )
        grabbed_summary = await self._commit_winners(
            session,
            series,
            winners,
            newly_locked,
            dry_run=dry_run,
            seen_guids=seen_guids,
            seen_hashes=seen_hashes,
            errors=errors,
        )

        return {
            "series_id": series.id,
            "series_title": series.title,
            "aired_missing_count": len(aired_missing),
            "upgradeable_count": len(upgradeable_eps),
            "locked_subgroup": series.locked_subgroup or newly_locked,
            "searched_queries": searched_queries,
            "checked_releases": checked_count,
            "grabbed": grabbed_summary,
            "errors": errors,
        }

    async def search_missing_all(
        self,
        session: AsyncSession,
        *,
        series_ids: list[int] | None = None,
        channels: list[str] | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        stmt = select(Series)
        if series_ids:
            stmt = stmt.where(Series.id.in_(series_ids))
        else:
            stmt = stmt.where(Series.monitored.is_(True))
        target_series = list(
            (await session.execute(stmt.order_by(Series.id.asc()))).scalars().all()
        )

        seen_rows = (
            await session.execute(select(SeenRelease.guid, SeenRelease.info_hash))
        ).all()
        seen_guids = {r[0] for r in seen_rows if r[0]}
        seen_hashes = {r[1] for r in seen_rows if r[1]}

        all_grabbed: list[dict[str, Any]] = []
        all_errors: dict[str, str] = {}
        series_results: list[dict[str, Any]] = []
        checked_series_count = 0
        searched_series_count = 0

        for idx, s in enumerate(target_series):
            checked_series_count += 1
            res = await self.search_missing_for_series(
                session,
                s,
                channels=channels,
                dry_run=dry_run,
                seen_guids=seen_guids,
                seen_hashes=seen_hashes,
            )
            series_results.append(res)
            if res["searched_queries"]:
                searched_series_count += 1
                if idx < len(target_series) - 1:
                    await asyncio.sleep(0.25)
            all_grabbed.extend(res["grabbed"])
            for k, v in (res.get("errors") or {}).items():
                all_errors[f"{s.title}:{k}"] = v

        return {
            "ok": True,
            "dry_run": dry_run,
            "total_series_checked": checked_series_count,
            "searched_series_count": searched_series_count,
            "total_grabbed": len(all_grabbed),
            "grabbed": all_grabbed,
            "series_results": series_results,
            "errors": all_errors,
        }
