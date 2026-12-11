from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_catalog_service,
    get_cover_crawler,
    get_db_session,
    get_indexer_manager,
)
from app.models.catalog import BgmSubject, Series, SeriesEpisode
from app.schemas.catalog import (
    BatchDeleteSeriesRequest,
    BatchSubscribeSeriesRequest,
    SeriesEpisodeResponse,
    SeriesResponse,
    SubscribeSeriesRequest,
    UpdateSeriesRequest,
)
from app.services.catalog.cover_crawler import CoverCrawler
from app.services.catalog.service import CatalogService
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
            group_id=body.group_id,
            naming_preset_id=body.naming_preset_id,
            transfer_mode=body.transfer_mode,
            mikan_bangumi_id=body.mikan_bangumi_id,
            search_keywords=body.search_keywords,
            filter_rules=body.filter_rules,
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


def _attach_bgm_meta(data: dict[str, Any], bgm: BgmSubject | None) -> dict[str, Any]:
    if bgm is not None:
        if not data.get("cover_url") and bgm.cover_url and bgm.cover_url != "__none__":
            data["cover_url"] = bgm.cover_url
        data["region"] = bgm.region or ""
        data["platform"] = bgm.platform or ""
        data["studio"] = bgm.studio or ""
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
    for field_name, value in updates.items():
        setattr(series, field_name, value)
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
