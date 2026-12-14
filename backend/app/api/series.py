from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_auto_rss_poller,
    get_bd_scanner,
    get_catalog_service,
    get_cover_crawler,
    get_db_session,
    get_indexer_manager,
)
from app.models.catalog import BgmSubject, Series, SeriesEpisode, SubscriptionPreset
from app.schemas.catalog import (
    BatchDeleteSeriesRequest,
    BatchSubscribeSeriesRequest,
    BatchUpdateSeriesRequest,
    SeriesEpisodeResponse,
    SeriesResponse,
    SubscribeSeriesRequest,
    UpdateSeriesRequest,
)
from app.services.catalog.cover_crawler import CoverCrawler
from app.services.catalog.service import CatalogService
from app.services.indexers.auto_grabber import AutoRssPoller
from app.services.indexers.bd_scanner import BdUpgradeScanner, is_series_finished_airing
from app.services.indexers.manager import IndexerManager

router = APIRouter(prefix="/api/series", tags=["series"])


@router.post("", response_model=SeriesResponse)
async def subscribe_series(
    body: SubscribeSeriesRequest,
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
) -> dict[str, Any]:
    try:
        series = await catalog.subscribe_series(
            session,
            bangumi_id=body.bangumi_id,
            tmdb_id=body.tmdb_id,
            season=body.season,
            media_type=body.media_type,
            preset_id=body.preset_id,
            downloader_type=body.downloader_type,
            target_dir=body.target_dir,
            naming_preset_id=body.naming_preset_id,
            transfer_mode=body.transfer_mode,
            mikan_bangumi_id=body.mikan_bangumi_id,
            search_keywords=body.search_keywords,
            filter_rules=body.filter_rules,
            subscribe_mode=body.subscribe_mode,
            bd_upgrade_rule_id=body.bd_upgrade_rule_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    stats = await catalog.get_series_episode_stats(session, series.id)
    data = SeriesResponse.model_validate(series).model_dump()
    data["episode_stats"] = stats
    return data


@router.post("/batch")
async def batch_subscribe_series(
    body: BatchSubscribeSeriesRequest,
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
    crawler: CoverCrawler = Depends(get_cover_crawler),
) -> dict[str, Any]:
    """Batch subscribe multiple Bangumi subjects in one request, skipping already-subscribed ones."""
    unique_ids = list(dict.fromkeys(body.bangumi_ids))
    existing_ids = set(
        (
            await session.execute(
                select(Series.bangumi_id).where(Series.bangumi_id.in_(unique_ids))
            )
        )
        .scalars()
        .all()
    )

    subscribed: list[dict[str, Any]] = []
    skipped_ids: list[int] = []
    missing_cover_ids: list[int] = []
    errors: list[str] = []

    for bgm_id in unique_ids:
        if bgm_id in existing_ids:
            skipped_ids.append(bgm_id)
            continue
        try:
            series = await catalog.subscribe_series(
                session,
                bangumi_id=bgm_id,
                season=body.season,
                preset_id=body.preset_id,
                filter_rules=body.filter_rules,
                subscribe_mode=body.subscribe_mode,
                bd_upgrade_rule_id=body.bd_upgrade_rule_id,
                skip_api_fetch=True,
            )
            if not series.cover_url:
                missing_cover_ids.append(bgm_id)
            subscribed.append(
                {
                    "series_id": series.id,
                    "bangumi_id": series.bangumi_id,
                    "title": series.title,
                }
            )
        except Exception as exc:
            errors.append(f"BGM #{bgm_id}: {exc}")

    if missing_cover_ids:
        crawler.enqueue_priority(missing_cover_ids)

    return {
        "ok": True,
        "requested_count": len(unique_ids),
        "subscribed_count": len(subscribed),
        "skipped_count": len(skipped_ids),
        "failed_count": len(errors),
        "subscribed": subscribed,
        "skipped_ids": skipped_ids,
        "errors": errors,
    }


@router.post("/batch-delete")
async def batch_delete_series(
    body: BatchDeleteSeriesRequest,
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
) -> dict[str, Any]:
    """Batch delete subscribed series, optionally deleting ingested local media files too."""
    return await catalog.delete_series_batch(
        session, body.series_ids, delete_files=body.delete_files
    )


@router.post("/batch-update")
async def batch_update_series(
    body: BatchUpdateSeriesRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Batch update monitored/downloader/BD upgrade mode & rule or apply a preset across selected series."""
    unique_ids = list(dict.fromkeys(body.series_ids))
    preset: SubscriptionPreset | None = None
    if body.apply_preset_id is not None:
        preset = await session.get(SubscriptionPreset, body.apply_preset_id)
        if preset is None:
            raise HTTPException(status_code=404, detail=f"未找到订阅预设 {body.apply_preset_id}")

    rows = list(
        (await session.execute(select(Series).where(Series.id.in_(unique_ids)))).scalars().all()
    )
    now_dt = datetime.now(timezone.utc)
    updated_count = 0

    for series in rows:
        bd_touched = False
        if preset is not None:
            series.preset_id = preset.id
            series.downloader_type = preset.downloader_type or series.downloader_type
            series.transfer_mode = preset.transfer_mode or series.transfer_mode
            if preset.target_dir:
                series.target_dir = preset.target_dir
            series.filter_rules = {
                **(series.filter_rules or {}),
                "preferred_subgroups": list(preset.preferred_subgroups or []),
                "fallback_subgroups": list(preset.fallback_subgroups or []),
                "allow_any_fallback": bool(preset.allow_any_fallback),
                "prefer_batch": bool(preset.prefer_batch),
                "include_keywords": list(preset.include_keywords or []),
                "exclude_keywords": list(preset.exclude_keywords or []),
                "preferred_resolutions": list(preset.preferred_resolutions or []),
                "preferred_languages": list(preset.preferred_languages or []),
                "channels": list(preset.channels or ["mikan", "dmhy", "nyaa"]),
            }
            series.subscribe_mode = preset.subscribe_mode or "web_only"
            series.bd_upgrade_rule_id = preset.bd_upgrade_rule_id
            bd_touched = True

        if body.monitored is not None:
            series.monitored = body.monitored
        if body.downloader_type is not None:
            series.downloader_type = body.downloader_type
            series.transfer_mode = "hardlink" if body.downloader_type == "qbittorrent" else "move"
        if body.subscribe_mode is not None:
            series.subscribe_mode = body.subscribe_mode
            bd_touched = True
        if body.clear_bd_upgrade_rule:
            series.bd_upgrade_rule_id = None
            bd_touched = True
        elif body.bd_upgrade_rule_id is not None:
            series.bd_upgrade_rule_id = body.bd_upgrade_rule_id
            bd_touched = True

        if bd_touched:
            if series.subscribe_mode == "web_only" or series.bd_upgrade_rule_id is None:
                series.bd_status = "disabled"
                series.bd_next_check_at = None
            elif series.bd_subgroup_rank == 0:
                series.bd_status = "completed"
                series.bd_next_check_at = None
            else:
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
                if is_series_finished_airing(series, eps, now_dt):
                    series.bd_status = (
                        "upgradable" if series.bd_subgroup_rank is not None else "searching"
                    )
                    series.bd_next_check_at = now_dt
                else:
                    series.bd_status = "waiting_air"
                    series.bd_next_check_at = None

        updated_count += 1

    await session.commit()
    return {"ok": True, "updated_count": updated_count}


@router.post("/search-missing-all")
async def search_missing_all_series(
    dry_run: bool = Query(default=False, description="true 时仅预览命中结果，不实际提交下载"),
    channels: str = Query(default="", description="可选，逗号分隔渠道，留空沿用番剧规则"),
    body: dict[str, Any] | None = None,
    session: AsyncSession = Depends(get_db_session),
    poller: AutoRssPoller = Depends(get_auto_rss_poller),
) -> dict[str, Any]:
    """Actively search indexers for aired missing episodes across monitored (or specified) series."""
    series_ids: list[int] | None = None
    if body and isinstance(body.get("series_ids"), list) and body["series_ids"]:
        series_ids = [int(x) for x in body["series_ids"]]
    channel_list = [c.strip().lower() for c in channels.split(",") if c.strip()] or None
    return await poller.search_missing_all(
        session, series_ids=series_ids, channels=channel_list, dry_run=dry_run
    )


@router.post("/verify-files")
async def verify_all_series_files(
    body: dict[str, Any] | None = None,
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
) -> dict[str, Any]:
    """Verify on-disk files for all (or specified) subscribed series with mount-drop protection."""
    series_ids: list[int] | None = None
    if body and isinstance(body.get("series_ids"), list) and body["series_ids"]:
        series_ids = [int(x) for x in body["series_ids"]]
    return await catalog.verify_series_files(
        session, series_ids=series_ids, allow_empty_root=False
    )


def _attach_bgm_meta(data: dict[str, Any], bgm: BgmSubject | None) -> dict[str, Any]:
    if bgm is not None:
        if not data.get("cover_url") and bgm.cover_url and bgm.cover_url != "__none__":
            data["cover_url"] = bgm.cover_url
        data["region"] = bgm.region or ""
        data["platform"] = bgm.platform or ""
        data["studio"] = bgm.studio or ""
        data["summary"] = bgm.summary or ""
        data["tags"] = list(bgm.tags or [])
        data["score"] = float(bgm.score or 0.0)
        data["rank"] = int(bgm.rank or 0)
        data["air_weekday"] = bgm.air_weekday
    return data


@router.get("", response_model=list[SeriesResponse])
async def list_series(
    monitored: bool | None = Query(default=None),
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
) -> list[dict[str, Any]]:
    stmt = select(Series).order_by(desc(Series.updated_at))
    if monitored is not None:
        stmt = stmt.where(Series.monitored == monitored)
    items = list((await session.execute(stmt)).scalars().all())
    bgm_map: dict[int, BgmSubject] = {}
    if items:
        bgm_ids = [s.bangumi_id for s in items if s.bangumi_id]
        if bgm_ids:
            bgm_rows = (
                await session.execute(select(BgmSubject).where(BgmSubject.id.in_(bgm_ids)))
            ).scalars().all()
            bgm_map = {b.id: b for b in bgm_rows}

    result: list[dict[str, Any]] = []
    for item in items:
        data = SeriesResponse.model_validate(item).model_dump()
        data["episode_stats"] = await catalog.get_series_episode_stats(session, item.id)
        _attach_bgm_meta(data, bgm_map.get(item.bangumi_id))
        result.append(data)
    return result


@router.get("/{series_id}")
async def get_series_detail(
    series_id: int,
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
) -> dict[str, Any]:
    series = await session.get(Series, series_id)
    if series is None:
        raise HTTPException(status_code=404, detail=f"未找到订阅番剧 {series_id}")
    eps = list(
        (
            await session.execute(
                select(SeriesEpisode)
                .where(SeriesEpisode.series_id == series.id)
                .order_by(SeriesEpisode.ep_type.asc(), SeriesEpisode.season.asc(), SeriesEpisode.ep_number.asc())
            )
        )
        .scalars()
        .all()
    )
    data = SeriesResponse.model_validate(series).model_dump(mode="json")
    data["episode_stats"] = await catalog.get_series_episode_stats(session, series.id)
    bgm = await session.get(BgmSubject, series.bangumi_id) if series.bangumi_id else None
    _attach_bgm_meta(data, bgm)
    return {
        "series": data,
        "episodes": [SeriesEpisodeResponse.model_validate(e).model_dump(mode="json") for e in eps],
    }


@router.patch("/{series_id}", response_model=SeriesResponse)
async def update_series(
    series_id: int,
    body: UpdateSeriesRequest,
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
) -> dict[str, Any]:
    series = await session.get(Series, series_id)
    if series is None:
        raise HTTPException(status_code=404, detail=f"未找到订阅番剧 {series_id}")

    updates = body.model_dump(exclude_unset=True)
    clear_bd_rule = bool(updates.pop("clear_bd_upgrade_rule", False))
    reset_bd_state = bool(updates.pop("reset_bd_state", False))

    bd_config_touched = (
        clear_bd_rule
        or reset_bd_state
        or "subscribe_mode" in updates
        or "bd_upgrade_rule_id" in updates
    )
    for field_name, value in updates.items():
        setattr(series, field_name, value)
    if clear_bd_rule:
        series.bd_upgrade_rule_id = None

    if reset_bd_state:
        series.bd_subgroup = ""
        series.bd_subgroup_rank = None
        series.bd_empty_checks = 0
        series.bd_last_checked_at = None

    if bd_config_touched:
        if series.subscribe_mode == "web_only" or series.bd_upgrade_rule_id is None:
            series.bd_status = "disabled"
            series.bd_next_check_at = None
        elif series.bd_subgroup_rank == 0 and not reset_bd_state:
            series.bd_status = "completed"
            series.bd_next_check_at = None
        else:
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
            now_dt = datetime.now(timezone.utc)
            if is_series_finished_airing(series, eps, now_dt):
                series.bd_status = (
                    "upgradable" if series.bd_subgroup_rank is not None else "searching"
                )
                series.bd_next_check_at = now_dt
            else:
                series.bd_status = "waiting_air"
                series.bd_next_check_at = None

    await session.commit()
    await session.refresh(series)

    data = SeriesResponse.model_validate(series).model_dump()
    data["episode_stats"] = await catalog.get_series_episode_stats(session, series.id)
    return data


@router.delete("/{series_id}")
async def delete_series(
    series_id: int,
    delete_files: bool = Query(default=False, description="是否同时删除已入库的本地视频及相关文件"),
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
) -> dict[str, Any]:
    series = await session.get(Series, series_id)
    if series is None:
        raise HTTPException(status_code=404, detail=f"未找到订阅番剧 {series_id}")
    res = await catalog.delete_series_batch(session, [series_id], delete_files=delete_files)
    return {
        "ok": True,
        "deleted_series_id": series_id,
        "deleted_files_count": res["deleted_files_count"],
        "deleted_dirs_count": res["deleted_dirs_count"],
        "file_errors": res["file_errors"],
    }


@router.get("/{series_id}/search")
async def search_series_releases(
    series_id: int,
    keyword: str = Query(default="", description="留空使用番剧配置的第一个搜索关键词"),
    channels: str = Query(default="mikan,dmhy,nyaa", description="逗号分隔渠道列表"),
    only_accepted: bool = Query(default=False),
    session: AsyncSession = Depends(get_db_session),
    indexers: IndexerManager = Depends(get_indexer_manager),
) -> dict[str, Any]:
    series = await session.get(Series, series_id)
    if series is None:
        raise HTTPException(status_code=404, detail=f"未找到订阅番剧 {series_id}")

    query_str = keyword.strip() or (
        series.search_keywords[0] if series.search_keywords else series.title
    )
    channel_list = [c.strip().lower() for c in channels.split(",") if c.strip()]
    res = await indexers.search_all(
        query_str,
        channels=channel_list,
        limit_per_channel=80,
        filter_rules=series.filter_rules,
        only_accepted=only_accepted,
    )
    return {
        "series_id": series.id,
        "series_title": series.title,
        "keyword": res["keyword"],
        "channels": res["channels"],
        "total": res["total"],
        "errors": res["errors"],
        "items": [it.to_dict() for it in res["items"]],
    }


@router.post("/{series_id}/search-missing")
async def search_missing_single_series(
    series_id: int,
    dry_run: bool = Query(default=False, description="true 时仅预览，不提交下载"),
    channels: str = Query(default="", description="可选，逗号分隔渠道"),
    session: AsyncSession = Depends(get_db_session),
    poller: AutoRssPoller = Depends(get_auto_rss_poller),
) -> dict[str, Any]:
    """Actively search indexers and grab aired missing episodes for one subscribed series."""
    series = await session.get(Series, series_id)
    if series is None:
        raise HTTPException(status_code=404, detail=f"未找到订阅番剧 {series_id}")
    channel_list = [c.strip().lower() for c in channels.split(",") if c.strip()] or None
    return await poller.search_missing_for_series(
        session, series, channels=channel_list, dry_run=dry_run, check_revisions=True
    )


@router.post("/{series_id}/verify-files")
async def verify_single_series_files(
    series_id: int,
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
) -> dict[str, Any]:
    """Verify on-disk files & orphan grabbed states for one subscribed series."""
    series = await session.get(Series, series_id)
    if series is None:
        raise HTTPException(status_code=404, detail=f"未找到订阅动画 {series_id}")
    return await catalog.verify_series_files(
        session, series_ids=[series_id], allow_empty_root=True
    )


@router.post("/{series_id}/episodes/{episode_id}/reset")
async def reset_single_series_episode(
    series_id: int,
    episode_id: int,
    body: dict[str, Any] | None = None,
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
) -> dict[str, Any]:
    """Manually reset one episode back to missing (clearing its SeenRelease dedup entries)."""
    delete_file = bool((body or {}).get("delete_file", False))
    try:
        return await catalog.reset_series_episode(
            session, series_id, episode_id, delete_file=delete_file
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{series_id}/search-bd")
async def search_bd_single_series(
    series_id: int,
    dry_run: bool = Query(default=False, description="true 时仅预览命中全集 BD，不提交下载"),
    session: AsyncSession = Depends(get_db_session),
    scanner: BdUpgradeScanner = Depends(get_bd_scanner),
) -> dict[str, Any]:
    """Manually search indexers immediately for a qualifying full-season BD batch upgrade."""
    series = await session.get(Series, series_id)
    if series is None:
        raise HTTPException(status_code=404, detail=f"未找到订阅番剧 {series_id}")
    return await scanner.search_bd_for_series(session, series, dry_run=dry_run, force=True)
