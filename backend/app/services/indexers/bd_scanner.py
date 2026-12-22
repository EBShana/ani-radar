from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.catalog import BdUpgradeRule, EpisodeStatus, SeenRelease, Series, SeriesEpisode
from app.models.task import DownloadTask, TaskStatus
from app.schemas.task import CreateOfflineTaskRequest
from app.services.indexers.auto_grabber import (
    _build_search_queries,
    _release_matches_series_keywords,
)
from app.services.indexers.base import ReleaseItem
from app.services.indexers.manager import IndexerManager
from app.services.indexers.providers import MikanIndexer
from app.services.ingest.orchestrator import TaskOrchestrator
from app.services.parser.anime_parser import match_bd_release, parse_anime_title
from app.services.parser.subgroups import subgroup_matches_configured

logger = logging.getLogger(__name__)


def parse_air_age_days(air_date: str, now: datetime | None = None) -> int | None:
    """Return days elapsed since `air_date` (YYYY-MM-DD / YYYY-MM / YYYY), or None."""
    raw = (air_date or "").strip()
    if not raw:
        return None
    now_dt = now or datetime.now(timezone.utc)
    for fmt, length in (("%Y-%m-%d", 10), ("%Y-%m", 7), ("%Y", 4)):
        if len(raw) >= length:
            try:
                parsed = datetime.strptime(raw[:length], fmt).replace(tzinfo=timezone.utc)
                return max(0, (now_dt - parsed).days)
            except ValueError:
                continue
    return None


def is_series_finished_airing(
    series: Series,
    episodes: list[SeriesEpisode],
    now: datetime | None = None,
) -> bool:
    """Determine if a subscribed series is eligible to enter the BD upgrade search phase."""
    if series.subscribe_mode == "bd_only":
        return True
    now_dt = now or datetime.now(timezone.utc)
    today_iso = now_dt.strftime("%Y-%m-%d")
    main_eps = [e for e in episodes if e.ep_type == 0 and e.season == series.season]
    if main_eps:
        if all(e.status == EpisodeStatus.AVAILABLE for e in main_eps):
            return True
        dated = [e.air_date[:10] for e in main_eps if e.air_date and len(e.air_date) >= 10]
        if dated and max(dated) <= today_iso:
            return True
    age = parse_air_age_days(series.air_date, now_dt)
    if age is not None:
        expected_days = 90 if series.media_type == "movie" else max(84, (series.total_episodes or 12) * 7)
        if age >= expected_days:
            return True
    return False


def compute_bd_backoff_days(
    *,
    air_date: str,
    empty_checks: int,
    has_lower_bd: bool,
    max_backoff_days: int = 90,
    now: datetime | None = None,
) -> int:
    """Stepped backoff interval (days) based on work age & consecutive empty checks.

    - < 1 year (golden BD release window): base 3d (or 7d if already has lower-rank BD)
    - 1 ~ 2 years: base 7d
    - 2 ~ 5 years: base 30d
    - > 5 years: base 90d
    Doubles every 2 consecutive empty checks, capped at `max_backoff_days`.
    """
    cap = max(1, int(max_backoff_days or 90))
    age = parse_air_age_days(air_date, now)
    if age is None or age <= 365:
        base = 7 if has_lower_bd else 3
    elif age <= 730:
        base = 7
    elif age <= 1825:
        base = 30
    else:
        base = 90

    step_power = max(0, int(empty_checks or 0) // 2)
    interval = base * (2 ** min(step_power, 4))
    return min(interval, cap)


def compute_next_bd_check_at(
    series: Series,
    rule: BdUpgradeRule | None,
    *,
    now: datetime | None = None,
) -> datetime:
    now_dt = now or datetime.now(timezone.utc)
    max_days = rule.max_backoff_days if rule is not None else 90
    days = compute_bd_backoff_days(
        air_date=series.air_date,
        empty_checks=series.bd_empty_checks or 0,
        has_lower_bd=series.bd_subgroup_rank is not None,
        max_backoff_days=max_days,
        now=now_dt,
    )
    return now_dt + timedelta(days=days)


class BdUpgradeScanner:
    """Full-season Blu-ray batch upgrade engine supporting:
    - Seamless integration with airing (`web_and_bd`) and old-anime (`bd_prefer` / `bd_only`) presets
    - Ordered BD subgroup ranking with multi-step upgrades (higher rank replaces lower rank)
    - Keyword constraints (including '|' OR syntax)
    - Independent downloader / target_dir / Anime Renamer workflow_preset_id overrides
    - Collecting replaced library files + old qBittorrent info_hashes for post-ingest cleanup
    - Stepped time-based backoff to minimize indexer queries on old/no-BD titles
    """

    def __init__(
        self,
        indexer_manager: IndexerManager,
        orchestrator: TaskOrchestrator,
    ) -> None:
        self.indexer_manager = indexer_manager
        self.orchestrator = orchestrator

    async def _collect_replaces_for_series(
        self, session: AsyncSession, series: Series
    ) -> tuple[list[str], list[str]]:
        """Collect current season library file paths AND old qBittorrent info_hashes to replace."""
        eps = list(
            (
                await session.execute(
                    select(SeriesEpisode).where(
                        SeriesEpisode.series_id == series.id,
                        SeriesEpisode.season == series.season,
                        SeriesEpisode.ep_type == 0,
                    )
                )
            )
            .scalars()
            .all()
        )
        file_paths: list[str] = []
        qb_hashes: list[str] = []
        for ep in eps:
            if ep.file_path:
                file_paths.append(ep.file_path)
            if ep.qb_info_hash:
                qb_hashes.append(ep.qb_info_hash.lower())

        # Also check completed qBittorrent DownloadTasks for this series/season in case
        # an earlier task ingested before `qb_info_hash` column existed
        old_qb_tasks = list(
            (
                await session.execute(
                    select(DownloadTask.info_hash).where(
                        DownloadTask.series_id == series.id,
                        DownloadTask.downloader_type == "qbittorrent",
                        DownloadTask.info_hash != "",
                        DownloadTask.status.in_(["done", "partial"]),
                    )
                )
            )
            .scalars()
            .all()
        )
        for h in old_qb_tasks:
            if h:
                qb_hashes.append(h.strip().lower())

        return list(dict.fromkeys(file_paths)), list(dict.fromkeys(qb_hashes))

    def _rule_to_dict(self, rule: BdUpgradeRule) -> dict[str, Any]:
        return {
            "preferred_subgroups": list(rule.preferred_subgroups or []),
            "allow_any_fallback": bool(rule.allow_any_fallback),
            "include_keywords": list(rule.include_keywords or []),
            "exclude_keywords": list(rule.exclude_keywords or []),
            "preferred_resolutions": list(rule.preferred_resolutions or ["1080p", "2160p"]),
            "channels": list(rule.channels or ["mikan", "dmhy", "nyaa"]),
        }

    async def search_bd_for_series(
        self,
        session: AsyncSession,
        series: Series,
        *,
        dry_run: bool = False,
        force: bool = False,
        now: datetime | None = None,
        target_subgroup: str | None = None,
    ) -> dict[str, Any]:
        """Search indexers for a qualifying full-season BD batch strictly better than current BD rank,
        or matching an explicitly specified `target_subgroup` for manual BD source switching."""
        now_dt = now or datetime.now(timezone.utc)
        series_bd_target = str(
            (series.filter_rules or {}).get("bd_target_subgroup") or ""
        ).strip()
        effective_target_grp = (target_subgroup or series_bd_target).strip()

        rule: BdUpgradeRule | None = None
        if series.bd_upgrade_rule_id is not None:
            rule = await session.get(BdUpgradeRule, series.bd_upgrade_rule_id)
        if rule is None and effective_target_grp:
            rule = (
                await session.execute(
                    select(BdUpgradeRule)
                    .order_by(BdUpgradeRule.id.asc())
                    .limit(1)
                )
            ).scalar_one_or_none()

        if rule is None and not effective_target_grp:
            return {
                "series_id": series.id,
                "series_title": series.title,
                "status": "skipped",
                "reason": (
                    f"绑定的 BD 洗版规则 #{series.bd_upgrade_rule_id} 不存在"
                    if series.bd_upgrade_rule_id is not None
                    else "未绑定 BD 洗版规则"
                ),
                "grabbed": None,
                "candidates_checked": 0,
                "errors": {},
            }

        if not force and series.bd_status == "completed":
            return {
                "series_id": series.id,
                "series_title": series.title,
                "status": "skipped",
                "reason": "已洗入最高顺位 BD，无需继续轮询",
                "grabbed": None,
                "candidates_checked": 0,
                "errors": {},
            }

        eps = list(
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
        if not force and not is_series_finished_airing(series, eps, now_dt):
            if series.bd_status != "waiting_air":
                series.bd_status = "waiting_air"
                await session.commit()
            return {
                "series_id": series.id,
                "series_title": series.title,
                "status": "waiting_air",
                "reason": "正片尚未完结，等待完结后再进入 BD 洗版队列",
                "grabbed": None,
                "candidates_checked": 0,
                "errors": {},
            }

        # Avoid duplicate in-flight BD upgrade task for this series
        active_bd_task = (
            await session.execute(
                select(DownloadTask).where(
                    DownloadTask.series_id == series.id,
                    DownloadTask.upgrade_kind == "bd",
                    DownloadTask.status.in_(
                        ["pending", "submitted", "downloading", "cloud_completed", "waiting_mount", "ingesting"]
                    ),
                )
            )
        ).scalar_one_or_none()
        if active_bd_task is not None and not dry_run:
            return {
                "series_id": series.id,
                "series_title": series.title,
                "status": "in_progress",
                "reason": f"已有进行中的 BD 洗版任务 ({active_bd_task.id})",
                "grabbed": None,
                "candidates_checked": 0,
                "errors": {},
            }

        seen_rows = (
            await session.execute(select(SeenRelease.guid, SeenRelease.info_hash))
        ).all()
        seen_guids = {r[0] for r in seen_rows if r[0]}
        seen_hashes = {r[1] for r in seen_rows if r[1]}

        base_titles = _build_search_queries(series)[:3]
        queries: list[str] = []
        if base_titles:
            primary = base_titles[0]
            if effective_target_grp:
                queries.append(f"{primary} {effective_target_grp} BDRip")
                queries.append(f"{primary} {effective_target_grp} BD")
                queries.append(f"{primary} {effective_target_grp}")
            queries.append(f"{primary} BDRip")
            queries.append(f"{primary} BD")
            queries.append(primary)
        for t in base_titles[1:]:
            if effective_target_grp:
                queries.append(f"{t} {effective_target_grp} BDRip")
            queries.append(f"{t} BDRip")
            queries.append(f"{t} BD")
        queries = list(dict.fromkeys(queries))[:6]

        series_channels = (series.filter_rules or {}).get("channels")
        target_channels = list(
            (rule.channels if rule is not None and rule.channels else None)
            or (series_channels if isinstance(series_channels, list) and series_channels else None)
            or ["mikan", "dmhy", "nyaa"]
        )
        all_items: dict[str, ReleaseItem] = {}
        errors: dict[str, str] = {}

        # Priority 1: If bound to Mikan's dedicated Bangumi RSS, fetch it first (zero mismatch!)
        # and avoid running fuzzy keyword search against Mikan again.
        if series.mikan_bangumi_id:
            mikan = self.indexer_manager.builtin.get("mikan")
            if isinstance(mikan, MikanIndexer):
                try:
                    mikan_items = await mikan.fetch_bangumi(series.mikan_bangumi_id, limit=100)
                    for it in mikan_items:
                        if it.guid not in all_items:
                            all_items[it.guid] = it
                    target_channels = [ch for ch in target_channels if ch != "mikan"]
                except Exception as exc:
                    errors[f"mikan:{series.mikan_bangumi_id}"] = str(exc)

        if target_channels:
            for q_str in queries:
                res = await self.indexer_manager.search_all(
                    q_str, channels=target_channels, limit_per_channel=100
                )
                for ch, err_msg in (res.get("errors") or {}).items():
                    errors[f"{ch}:{q_str}"] = err_msg
                for it in res.get("items") or []:
                    if it.guid not in all_items:
                        all_items[it.guid] = it

        if rule is not None:
            rule_dict = self._rule_to_dict(rule)
        else:
            rule_dict = {
                "preferred_subgroups": [],
                "allow_any_fallback": False,
                "include_keywords": [],
                "exclude_keywords": ["720p", "web", "webrip", "bdmv", "iso"],
                "preferred_resolutions": ["1080p", "2160p"],
                "preferred_languages": [],
                "min_size_mb": None,
                "max_size_mb": None,
            }

        effective_current_rank = series.bd_subgroup_rank
        if effective_target_grp:
            rule_dict["preferred_subgroups"] = [effective_target_grp]
            rule_dict["allow_any_fallback"] = False
            if target_subgroup or not (
                series.bd_subgroup
                and subgroup_matches_configured(series.bd_subgroup, effective_target_grp)
            ):
                effective_current_rank = None

        best: tuple[int, int, str, ReleaseItem, list[str]] | None = None
        # tuple: (cand_rank, -score, matched_subgroup, item, reasons) -> lower tuple is better
        checked = 0
        reject_counts: dict[str, int] = {}
        total_eps = series.total_episodes or len([e for e in eps if e.season == series.season])

        for raw_item in all_items.values():
            if not raw_item.verified_series and not _release_matches_series_keywords(raw_item.title, series):
                continue
            checked += 1
            if raw_item.guid in seen_guids:
                reject_counts["已抓取/去重跳过"] = reject_counts.get("已抓取/去重跳过", 0) + 1
                continue
            if raw_item.info_hash and raw_item.info_hash in seen_hashes:
                reject_counts["已抓取/去重跳过"] = reject_counts.get("已抓取/去重跳过", 0) + 1
                continue

            parsed = parse_anime_title(raw_item.title)
            ok, cand_rank, matched_grp, score, reasons = match_bd_release(
                raw_item.title,
                parsed,
                rule_dict,
                current_bd_rank=effective_current_rank,
                media_type=series.media_type,
                total_episodes=total_eps,
            )
            if not ok:
                key = reasons[0] if reasons else "未通过 BD 规则"
                reject_counts[key] = reject_counts.get(key, 0) + 1
                continue
            if best is None or (cand_rank, -score) < (best[0], best[1]):
                best = (cand_rank, -score, matched_grp, raw_item, reasons)

        if best is None:
            top_rejects = ", ".join(
                f"{k}×{v}" for k, v in sorted(reject_counts.items(), key=lambda kv: -kv[1])[:4]
            )
            logger.info(
                "BD 扫描未命中 [%s]: queries=%s, 候选=%d, 过滤统计=[%s]",
                series.title,
                queries,
                checked,
                top_rejects or "无匹配关键词条目",
            )
            if not dry_run:
                series.bd_last_checked_at = now_dt
                series.bd_empty_checks = (series.bd_empty_checks or 0) + 1
                if (
                    rule is not None
                    and rule.dormant_after_empty_checks > 0
                    and series.bd_empty_checks >= rule.dormant_after_empty_checks
                ):
                    series.bd_status = "dormant"
                    series.bd_next_check_at = None
                else:
                    series.bd_status = (
                        "upgradable" if series.bd_subgroup_rank is not None else "searching"
                    )
                    series.bd_next_check_at = (
                        compute_next_bd_check_at(series, rule, now=now_dt)
                        if rule is not None
                        else now_dt + timedelta(days=7)
                    )
                await session.commit()
            not_found_msg = (
                f"暂未找到目标发布组「{effective_target_grp}」的全集 BD 资源"
                if effective_target_grp
                else "未找到更高顺位的全集 BD 资源"
            )
            return {
                "series_id": series.id,
                "series_title": series.title,
                "status": series.bd_status,
                "reason": not_found_msg,
                "grabbed": None,
                "candidates_checked": checked,
                "next_check_at": series.bd_next_check_at.isoformat() if series.bd_next_check_at else None,
                "errors": errors,
            }

        cand_rank, neg_score, matched_grp, winner, reasons = best
        logger.info(
            "BD 扫描命中 [%s]: 顺位 #%s (%s) · %s (候选 %d 条, queries=%s)",
            series.title,
            cand_rank + 1 if cand_rank < 999 else "兜底",
            matched_grp,
            winner.title,
            checked,
            queries,
        )
        if dry_run:
            return {
                "series_id": series.id,
                "series_title": series.title,
                "status": "matched",
                "reason": "dry_run 预览命中全集 BD",
                "grabbed": {
                    "title": winner.title,
                    "indexer": winner.indexer_name,
                    "subgroup": matched_grp,
                    "bd_subgroup_rank": cand_rank,
                    "score": -neg_score,
                    "reasons": reasons,
                    "dry_run": True,
                },
                "candidates_checked": checked,
                "errors": errors,
            }

        resolved_url = await self.indexer_manager.resolve_download_url(
            download_url=winner.download_url,
            magnet_url=winner.magnet_url,
            torrent_url=winner.torrent_url,
            info_hash=winner.info_hash,
        )
        replaces_files, replaces_qb_hashes = await self._collect_replaces_for_series(session, series)

        dl_type = (rule.downloader_type if rule is not None else "") or series.downloader_type or "p115"
        transfer_mode = (rule.transfer_mode if rule is not None else "") or (
            "hardlink" if dl_type == "qbittorrent" else "move"
        )
        target_dir = (rule.target_dir if rule is not None else "") or series.target_dir
        naming_preset_id = (rule.naming_preset_id if rule is not None else "") or series.naming_preset_id

        req = CreateOfflineTaskRequest(
            url=resolved_url,
            downloader_type=dl_type,  # type: ignore[arg-type]
            source_title=winner.title,
            series_id=series.id,
            bangumi_id=series.bangumi_id,
            tmdb_id=series.tmdb_id,
            media_type=series.media_type,  # type: ignore[arg-type]
            season=series.season,
            target_dir=target_dir,
            naming_preset_id=naming_preset_id,
            transfer_mode=transfer_mode,  # type: ignore[arg-type]
            conflict_policy="overwrite",
            subgroup=matched_grp,
            subgroup_tier="preferred" if cand_rank < 999 else "fallback",
            is_upgrade=True,
            upgrade_kind="bd",
            bd_subgroup_rank=cand_rank,
            replaces_file_paths=replaces_files,
            replaces_qb_hashes=replaces_qb_hashes,
            delete_old_qb_torrents=bool(rule.delete_old_qb_torrents if rule is not None else True),
        )
        task = await self.orchestrator.create_and_submit(session, req)

        if task.status == TaskStatus.FAILED:
            logger.warning(
                "BD 洗版任务 %s 提交失败，保持原状态以便后续重试: %s",
                task.id,
                task.error_message,
            )
            return {
                "series_id": series.id,
                "series_title": series.title,
                "status": "failed",
                "reason": f"提交 BD 洗版任务失败: {task.error_message or '未知错误'}",
                "grabbed": None,
                "candidates_checked": checked,
                "errors": {**errors, "submit": task.error_message or "提交下载任务失败"},
            }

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

        # Mark missing main episodes as `grabbed` so UI reflects active BD download and
        # avoids duplicate WEB grabs while the full-season BD batch is downloading.
        for ep_row in eps:
            if ep_row.season == series.season and ep_row.status == EpisodeStatus.MISSING:
                ep_row.status = EpisodeStatus.GRABBED
                ep_row.subgroup = matched_grp
                ep_row.subgroup_tier = "preferred" if cand_rank < 999 else "fallback"

        series.bd_last_checked_at = now_dt
        series.bd_empty_checks = 0
        # Keep next check pushed out while download/ingest runs; callback finalizes status/next_check
        series.bd_next_check_at = now_dt + timedelta(days=3)
        if series.bd_status in ("waiting_air", "dormant", "disabled"):
            series.bd_status = "searching"
        await session.commit()

        queued_hint = "（已进入配额排队等待自动续传）" if task.status == TaskStatus.PENDING else ""
        return {
            "series_id": series.id,
            "series_title": series.title,
            "status": "grabbed",
            "reason": f"已抓取全集 BD（顺位 #{cand_rank + 1 if cand_rank < 999 else '兜底'} · {matched_grp}）{queued_hint}",
            "grabbed": {
                "task_id": task.id,
                "task_status": str(task.status),
                "title": winner.title,
                "indexer": winner.indexer_name,
                "subgroup": matched_grp,
                "bd_subgroup_rank": cand_rank,
                "score": -neg_score,
                "replaces_files_count": len(replaces_files),
                "replaces_qb_hashes_count": len(replaces_qb_hashes),
            },
            "candidates_checked": checked,
            "errors": errors,
        }

    async def scan_due_series(
        self,
        session: AsyncSession,
        *,
        max_series: int = 5,
        dry_run: bool = False,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Background stepped-backoff BD patrol: promote finished `waiting_air` series and
        scan up to `max_series` due series whose `bd_next_check_at <= now`."""
        now_dt = now or datetime.now(timezone.utc)

        # 1. Promote `waiting_air` series that have finished airing -> `searching` (due now)
        waiting = list(
            (
                await session.execute(
                    select(Series).where(
                        Series.monitored.is_(True),
                        Series.bd_upgrade_rule_id.is_not(None),
                        Series.subscribe_mode.in_(["web_and_bd", "bd_prefer", "bd_only"]),
                        Series.bd_status == "waiting_air",
                    )
                )
            )
            .scalars()
            .all()
        )
        promoted = 0
        for s in waiting:
            eps = list(
                (
                    await session.execute(
                        select(SeriesEpisode).where(
                            SeriesEpisode.series_id == s.id,
                            SeriesEpisode.ep_type == 0,
                        )
                    )
                )
                .scalars()
                .all()
            )
            if is_series_finished_airing(s, eps, now_dt):
                s.bd_status = "searching"
                s.bd_next_check_at = now_dt
                promoted += 1
        if promoted:
            await session.commit()

        # 2. Pick due series (bd_status in searching/upgradable and next_check_at is None or <= now)
        candidates = list(
            (
                await session.execute(
                    select(Series)
                    .where(
                        Series.monitored.is_(True),
                        Series.bd_upgrade_rule_id.is_not(None),
                        Series.subscribe_mode.in_(["web_and_bd", "bd_prefer", "bd_only"]),
                        Series.bd_status.in_(["searching", "upgradable"]),
                    )
                    .order_by(Series.bd_next_check_at.asc().nullsfirst(), Series.id.asc())
                )
            )
            .scalars()
            .all()
        )

        due_series: list[Series] = []
        for s in candidates:
            if s.bd_next_check_at is None:
                due_series.append(s)
            else:
                nxt = (
                    s.bd_next_check_at.replace(tzinfo=timezone.utc)
                    if s.bd_next_check_at.tzinfo is None
                    else s.bd_next_check_at.astimezone(timezone.utc)
                )
                if nxt <= now_dt:
                    due_series.append(s)
            if len(due_series) >= max_series:
                break

        results: list[dict[str, Any]] = []
        grabbed_count = 0
        for idx, s in enumerate(due_series):
            if idx > 0:
                await asyncio.sleep(0.5)
            try:
                res = await self.search_bd_for_series(
                    session, s, dry_run=dry_run, force=False, now=now_dt
                )
                results.append(res)
                if res.get("grabbed"):
                    grabbed_count += 1
            except Exception as exc:
                logger.warning("BD scan failed for series %s: %s", s.id, exc)
                results.append(
                    {
                        "series_id": s.id,
                        "series_title": s.title,
                        "status": "error",
                        "reason": str(exc),
                        "grabbed": None,
                    }
                )

        return {
            "promoted_from_waiting": promoted,
            "due_checked": len(due_series),
            "grabbed_count": grabbed_count,
            "results": results,
        }
