from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_auto_rss_poller,
    get_bd_scanner,
    get_catalog_service,
    get_cover_crawler,
    get_db_session,
    get_indexer_manager,
)
from app.models.catalog import (
    BdUpgradeRule,
    BgmSubject,
    EpisodeStatus,
    SeenRelease,
    Series,
    SeriesEpisode,
    SubscriptionPreset,
)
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
from app.services.indexers.providers import MikanIndexer
from app.services.parser.subgroups import subgroup_matches_configured

router = APIRouter(prefix="/api/series", tags=["series"])


class SwitchSeriesSourceRequest(BaseModel):
    target_subgroup: str = Field(..., min_length=1, max_length=128, description="目标字幕组/压制组名称")
    source_type: Literal["web", "bd"] = Field(
        default="web", description="换源类型：web=常规追更/老番WEB换源；bd=BD全集换源"
    )
    mikan_subgroup_id: str = Field(
        default="", max_length=64, description="可选：Mikan 专属字幕组 ID（留空时自动按名称匹配）"
    )
    search_now: bool = Field(default=True, description="是否立即搜索并触发换源下载")


def _match_mikan_subgroup_id(
    subgroups: list[dict[str, Any]] | None, target_name: str
) -> str:
    target = (target_name or "").strip()
    if not target or not subgroups:
        return ""
    for sg in subgroups:
        sg_name = str(sg.get("name") or "").strip()
        sg_id = str(sg.get("id") or "").strip()
        if sg_id and sg_name and subgroup_matches_configured(sg_name, target):
            return sg_id
    return ""


async def _resolve_mikan_for_series(
    mikan: MikanIndexer,
    series: Series,
    *,
    force_rebind: bool = False,
) -> dict[str, Any]:
    """Bind/refresh `mikan_bangumi_id` and `mikan_subgroups` for a single Series."""
    if series.mikan_bangumi_id and not force_rebind:
        info = await mikan.fetch_bangumi_page_info(series.mikan_bangumi_id)
        sgs = list(info.get("subgroups") or [])
        if sgs:
            series.mikan_subgroups = sgs
            if series.locked_subgroup and not series.mikan_subgroup_id:
                series.mikan_subgroup_id = _match_mikan_subgroup_id(sgs, series.locked_subgroup)
        return {
            "status": "already_bound",
            "mikan_bangumi_id": series.mikan_bangumi_id,
            "subgroups": list(series.mikan_subgroups or []),
        }

    titles: list[str] = []
    for t in (series.title, series.original_title, *(series.search_keywords or [])):
        s = str(t or "").strip()
        if s and s not in titles:
            titles.append(s)

    info = await mikan.resolve_mikan_bangumi_id(series.bangumi_id, titles)
    if not info or not info.get("mikan_bangumi_id"):
        return {
            "status": "not_found",
            "mikan_bangumi_id": series.mikan_bangumi_id or "",
            "subgroups": list(series.mikan_subgroups or []),
        }

    series.mikan_bangumi_id = str(info["mikan_bangumi_id"])
    series.mikan_subgroups = list(info.get("subgroups") or [])
    if series.locked_subgroup:
        matched_sg = _match_mikan_subgroup_id(series.mikan_subgroups, series.locked_subgroup)
        if matched_sg:
            series.mikan_subgroup_id = matched_sg
    return {
        "status": "bound",
        "mikan_bangumi_id": series.mikan_bangumi_id,
        "subgroups": list(series.mikan_subgroups or []),
    }


@router.post("", response_model=SeriesResponse)
async def subscribe_series(
    body: SubscribeSeriesRequest,
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
    indexer_manager: IndexerManager = Depends(get_indexer_manager),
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

    # Best-effort auto-bind Mikan bangumi ID + subgroup list on subscribe
    mikan = indexer_manager.builtin.get("mikan")
    if isinstance(mikan, MikanIndexer) and not series.mikan_subgroups:
        try:
            await _resolve_mikan_for_series(mikan, series, force_rebind=False)
            await session.commit()
            await session.refresh(series)
        except Exception:
            pass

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


@router.post("/batch-resolve-mikan")
async def batch_resolve_mikan_ids(
    body: dict[str, Any] | None = None,
    session: AsyncSession = Depends(get_db_session),
    indexer_manager: IndexerManager = Depends(get_indexer_manager),
) -> dict[str, Any]:
    """Batch auto-resolve and verify `mikan_bangumi_id` (plus subgroup list) for subscribed series."""
    mikan = indexer_manager.builtin.get("mikan")
    if not isinstance(mikan, MikanIndexer):
        raise HTTPException(status_code=503, detail="Mikan 索引器未初始化")

    series_ids: list[int] | None = None
    force_rebind = False
    if body and isinstance(body.get("series_ids"), list) and body["series_ids"]:
        series_ids = [int(x) for x in body["series_ids"]]
    if body and bool(body.get("force")):
        force_rebind = True

    stmt = select(Series).order_by(Series.id.asc())
    if series_ids:
        stmt = stmt.where(Series.id.in_(series_ids))
    series_list = list((await session.execute(stmt)).scalars().all())

    bound = 0
    already_bound = 0
    not_found = 0
    failed = 0
    results: list[dict[str, Any]] = []

    for idx, s in enumerate(series_list):
        if s.mikan_bangumi_id and not force_rebind and s.mikan_subgroups:
            already_bound += 1
            results.append(
                {
                    "series_id": s.id,
                    "title": s.title,
                    "status": "already_bound",
                    "mikan_bangumi_id": s.mikan_bangumi_id,
                    "subgroup_count": len(s.mikan_subgroups or []),
                }
            )
            continue
        try:
            res = await _resolve_mikan_for_series(mikan, s, force_rebind=force_rebind)
            st = res["status"]
            if st == "bound":
                bound += 1
            elif st == "already_bound":
                already_bound += 1
            else:
                not_found += 1
            results.append(
                {
                    "series_id": s.id,
                    "title": s.title,
                    "status": st,
                    "mikan_bangumi_id": res["mikan_bangumi_id"],
                    "subgroup_count": len(res.get("subgroups") or []),
                }
            )
        except Exception as exc:
            failed += 1
            results.append(
                {
                    "series_id": s.id,
                    "title": s.title,
                    "status": "failed",
                    "error": str(exc),
                }
            )
        if idx + 1 < len(series_list):
            await asyncio.sleep(0.25)

    await session.commit()
    return {
        "total": len(series_list),
        "bound": bound,
        "already_bound": already_bound,
        "not_found": not_found,
        "failed": failed,
        "items": results,
    }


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
    old_mikan_id = series.mikan_bangumi_id
    for field_name, value in updates.items():
        setattr(series, field_name, value)
    if "mikan_bangumi_id" in updates and series.mikan_bangumi_id != old_mikan_id:
        series.mikan_subgroups = []
        if "mikan_subgroup_id" not in updates:
            series.mikan_subgroup_id = ""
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


@router.post("/{series_id}/switch-source")
async def switch_series_source(
    series_id: int,
    body: SwitchSeriesSourceRequest,
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
    poller: AutoRssPoller = Depends(get_auto_rss_poller),
    scanner: BdUpgradeScanner = Depends(get_bd_scanner),
) -> dict[str, Any]:
    """Switch a series (new airing, completed old anime, or BD) to a specific target subgroup:
    updates the series' locked subgroup & filter rules, prepares existing non-matching episodes
    for seamless replacement (old files + companion subtitles + old qB torrents cleaned up only
    after the new source finishes ingesting), clears stale SeenRelease dedup rows for this series,
    and optionally triggers an immediate search."""
    series = await session.get(Series, series_id)
    if series is None:
        raise HTTPException(status_code=404, detail=f"未找到订阅动画 {series_id}")

    target_grp = body.target_subgroup.strip()
    if not target_grp:
        raise HTTPException(status_code=400, detail="请指定目标发布组 / 字幕组")

    now_dt = datetime.now(timezone.utc)
    rules = dict(series.filter_rules or {})

    # Clear previous SeenRelease dedup entries for this series so target_grp releases can be re-grabbed
    seen_del = await session.execute(
        delete(SeenRelease).where(SeenRelease.series_id == series.id)
    )
    cleared_seen = int(seen_del.rowcount or 0)
    downgraded_eps = 0

    if body.source_type == "web":
        # Lock series to target_grp and prepend it to preferred_subgroups (deduped)
        existing_prefs = [
            str(g).strip() for g in (rules.get("preferred_subgroups") or []) if str(g).strip()
        ]
        new_prefs = [target_grp] + [
            g for g in existing_prefs if not subgroup_matches_configured(g, target_grp)
        ]
        rules["preferred_subgroups"] = new_prefs
        rules.pop("bd_target_subgroup", None)
        series.filter_rules = rules
        series.locked_subgroup = target_grp
        if body.mikan_subgroup_id.strip():
            series.mikan_subgroup_id = body.mikan_subgroup_id.strip()
        else:
            series.mikan_subgroup_id = _match_mikan_subgroup_id(
                series.mikan_subgroups, target_grp
            )
        if series.subscribe_mode == "bd_only":
            series.subscribe_mode = "web_only"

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
        for ep in eps:
            if ep.status not in (EpisodeStatus.AVAILABLE, EpisodeStatus.GRABBED):
                continue
            same_grp = bool(ep.subgroup and subgroup_matches_configured(ep.subgroup, target_grp))
            if not same_grp or ep.source_tier == "bd":
                ep.subgroup_tier = "fallback"
                if ep.source_tier == "bd":
                    ep.source_tier = "web"
                downgraded_eps += 1

        await session.commit()
        await session.refresh(series)

        search_res: dict[str, Any] | None = None
        if body.search_now:
            search_res = await poller.search_missing_for_series(
                session,
                series,
                dry_run=False,
                check_revisions=True,
                skip_bd_prefer=True,
            )
            await session.refresh(series)

        grabbed_cnt = len((search_res or {}).get("grabbed") or [])
        msg = f"已将锁定字幕组切换为「{target_grp}」（待换源旧集 {downgraded_eps} 集）"
        if body.search_now:
            if grabbed_cnt > 0:
                msg += f"，已推送 {grabbed_cnt} 个换源下载任务（入库后自动替换旧文件及外挂字幕）"
            else:
                skipped_r = (search_res or {}).get("skipped_reason")
                msg += (
                    f"，{skipped_r}"
                    if skipped_r
                    else "，暂未搜到新源资源，后续自动追番搜到后将自动替换"
                )
    else:
        # BD full-season switch: lock per-series BD target subgroup without mutating shared BdUpgradeRule
        rules["bd_target_subgroup"] = target_grp
        series.filter_rules = rules
        series.locked_subgroup = target_grp
        if body.mikan_subgroup_id.strip():
            series.mikan_subgroup_id = body.mikan_subgroup_id.strip()
        else:
            matched_bd_sg = _match_mikan_subgroup_id(series.mikan_subgroups, target_grp)
            if matched_bd_sg:
                series.mikan_subgroup_id = matched_bd_sg
        if series.subscribe_mode == "web_only":
            series.subscribe_mode = "web_and_bd"
        if series.bd_upgrade_rule_id is None:
            default_bd_rule = (
                await session.execute(
                    select(BdUpgradeRule)
                    .order_by(BdUpgradeRule.id.asc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if default_bd_rule is not None:
                series.bd_upgrade_rule_id = default_bd_rule.id

        series.bd_status = "searching"
        series.bd_subgroup_rank = None
        series.bd_empty_checks = 0
        series.bd_next_check_at = now_dt
        await session.commit()
        await session.refresh(series)

        search_res = None
        if body.search_now:
            search_res = await scanner.search_bd_for_series(
                session,
                series,
                dry_run=False,
                force=True,
                target_subgroup=target_grp,
            )
            await session.refresh(series)

        grabbed_bd = (search_res or {}).get("grabbed")
        msg = f"已将目标 BD 发布组切换为「{target_grp}」"
        if body.search_now:
            if grabbed_bd:
                msg += f"，已命中并推送全集 BD 换源任务（入库后自动替换旧文件）：{grabbed_bd.get('title', '')}"
            else:
                reason = (search_res or {}).get("reason") or "暂未搜到该发布组的全集 BD 资源"
                msg += f"，{reason}"

    data = SeriesResponse.model_validate(series).model_dump(mode="json")
    data["episode_stats"] = await catalog.get_series_episode_stats(session, series.id)
    bgm = await session.get(BgmSubject, series.bangumi_id) if series.bangumi_id else None
    _attach_bgm_meta(data, bgm)

    return {
        "ok": True,
        "target_subgroup": target_grp,
        "source_type": body.source_type,
        "downgraded_episodes_count": downgraded_eps,
        "cleared_seen_count": cleared_seen,
        "message": msg,
        "search_result": search_res,
        "series": data,
    }


@router.post("/{series_id}/resolve-mikan")
async def resolve_series_mikan(
    series_id: int,
    force: bool = Query(default=False, description="true 时忽略已有 Mikan ID 重新搜索匹配"),
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
    indexer_manager: IndexerManager = Depends(get_indexer_manager),
) -> dict[str, Any]:
    """Auto-resolve & verify Mikan bangumi ID and subgroup list for a single series."""
    series = await session.get(Series, series_id)
    if series is None:
        raise HTTPException(status_code=404, detail=f"未找到订阅动画 {series_id}")
    mikan = indexer_manager.builtin.get("mikan")
    if not isinstance(mikan, MikanIndexer):
        raise HTTPException(status_code=503, detail="Mikan 索引器未初始化")

    res = await _resolve_mikan_for_series(mikan, series, force_rebind=force)
    await session.commit()
    await session.refresh(series)

    data = SeriesResponse.model_validate(series).model_dump(mode="json")
    data["episode_stats"] = await catalog.get_series_episode_stats(session, series.id)
    bgm = await session.get(BgmSubject, series.bangumi_id) if series.bangumi_id else None
    _attach_bgm_meta(data, bgm)
    return {
        "ok": True,
        "status": res["status"],
        "mikan_bangumi_id": series.mikan_bangumi_id,
        "mikan_subgroup_id": series.mikan_subgroup_id,
        "subgroups": list(series.mikan_subgroups or []),
        "series": data,
    }


@router.get("/{series_id}/mikan-subgroups")
async def get_series_mikan_subgroups(
    series_id: int,
    refresh: bool = Query(default=False, description="true 时强制向 Mikan 重新拉取最新字幕组列表"),
    session: AsyncSession = Depends(get_db_session),
    indexer_manager: IndexerManager = Depends(get_indexer_manager),
) -> dict[str, Any]:
    """Return available Mikan subgroups for a subscribed series."""
    series = await session.get(Series, series_id)
    if series is None:
        raise HTTPException(status_code=404, detail=f"未找到订阅动画 {series_id}")

    mikan = indexer_manager.builtin.get("mikan")
    if isinstance(mikan, MikanIndexer) and series.mikan_bangumi_id:
        if refresh or not series.mikan_subgroups:
            try:
                info = await mikan.fetch_bangumi_page_info(series.mikan_bangumi_id)
                sgs = list(info.get("subgroups") or [])
                if sgs:
                    series.mikan_subgroups = sgs
                    await session.commit()
            except Exception:
                pass

    return {
        "series_id": series.id,
        "mikan_bangumi_id": series.mikan_bangumi_id,
        "mikan_subgroup_id": series.mikan_subgroup_id,
        "subgroups": list(series.mikan_subgroups or []),
    }
