from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_archive_importer,
    get_catalog_service,
    get_cover_crawler,
    get_db_manager,
    get_db_session,
    get_settings,
)
from app.core.config import Settings
from app.core.database import DatabaseManager
from app.models.catalog import BgmEpisode, BgmSubject, BgmSyncState
from app.schemas.catalog import (
    BgmEpisodeResponse,
    BgmSubjectResponse,
    BgmSyncStateResponse,
)
from app.services.catalog.archive_importer import BgmArchiveImporter
from app.services.catalog.cover_crawler import CoverCrawler
from app.services.catalog.service import CatalogService

router = APIRouter(prefix="/api/catalog", tags=["catalog"])


@router.get("/sync-status")
async def get_sync_status(
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    state = await session.get(BgmSyncState, 1)
    subject_count = int(
        (await session.execute(select(func.count(BgmSubject.id)))).scalar_one()
    )
    episode_count = int(
        (await session.execute(select(func.count(BgmEpisode.id)))).scalar_one()
    )
    return {
        "local_subjects": subject_count,
        "local_episodes": episode_count,
        "sync_state": BgmSyncStateResponse.model_validate(state).model_dump(mode="json")
        if state is not None
        else None,
    }


@router.post("/sync-archive")
async def trigger_archive_sync(
    background_tasks: BackgroundTasks,
    force: bool = Query(default=False, description="忽略 digest 校验强制重新导入"),
    local_zip_path: str = Query(default="", description="可选：直接从本地 archive zip 导入"),
    async_mode: bool = Query(default=True, description="后台异步执行，避免大包下载超时"),
    db: DatabaseManager = Depends(get_db_manager),
    session: AsyncSession = Depends(get_db_session),
    importer: BgmArchiveImporter = Depends(get_archive_importer),
) -> dict[str, Any]:
    if local_zip_path:
        path = Path(local_zip_path)
        if not path.exists():
            raise HTTPException(status_code=400, detail=f"本地归档文件不存在: {local_zip_path}")
        counts = await importer.import_from_zip(session, path)
        return {"ok": True, "mode": "local_zip", "counts": counts}

    async def _run_bg() -> None:
        async with db.session_factory() as bg_session:
            await importer.sync_latest(bg_session, force=force)

    if async_mode:
        background_tasks.add_task(_run_bg)
        return {
            "ok": True,
            "status": "queued",
            "message": "bangumi/Archive 同步任务已提交到后台，可通过 /api/catalog/sync-status 查看进度",
        }

    state = await importer.sync_latest(session, force=force)
    return {
        "ok": state.status == "done",
        "sync_state": BgmSyncStateResponse.model_validate(state).model_dump(mode="json"),
    }


@router.post("/sync-calendar")
async def sync_bangumi_calendar(
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
) -> dict[str, Any]:
    try:
        calendar = await catalog.sync_calendar(session)
        return {"ok": True, "days": len(calendar), "calendar": calendar}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"同步 Bangumi 每日放送失败: {exc}") from exc


@router.get("/search", response_model=list[BgmSubjectResponse])
async def search_catalog(
    q: str = Query(default="", description="番名、中文名、别名或 Bangumi ID"),
    limit: int = Query(default=20, ge=1, le=100),
    api_fallback: bool = Query(default=True, description="本地未命中时是否实时穿透 Bangumi API"),
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
) -> list[BgmSubject]:
    return await catalog.search(session, q, limit=limit, allow_api_fallback=api_fallback)


@router.get("/browse")
async def browse_catalog(
    q: str = Query(default="", description="番名、中文名、别名、制作公司或 Bangumi ID"),
    year: str = Query(default="", description="年份如 2026，或区间 2020s/2010s/2000s/classic"),
    season: str = Query(default="", description="季度: winter/spring/summer/fall"),
    weekday: int | None = Query(default=None, ge=1, le=7, description="放送星期 1-7"),
    platform: str = Query(default="", description="平台类型: TV/剧场版/OVA/WEB"),
    studio: str = Query(default="", description="制作公司"),
    region: str = Query(default="", description="地区: 日本/中国/欧美/韩国/其他"),
    tag: str = Query(default="", description="标签"),
    min_score: float | None = Query(default=None, ge=0.0, le=10.0),
    hide_nsfw: bool = Query(default=True),
    hide_subscribed: bool = Query(default=False),
    sort: str = Query(default="air_date_desc", description="air_date_desc|score_desc|rank_asc|id_desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=64, ge=6, le=200),
    api_fallback: bool = Query(default=True),
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
    crawler: CoverCrawler = Depends(get_cover_crawler),
) -> dict[str, Any]:
    res = await catalog.browse(
        session,
        q=q,
        year=year,
        season=season,
        weekday=weekday,
        platform=platform,
        studio=studio,
        region=region,
        tag=tag,
        min_score=min_score,
        hide_nsfw=hide_nsfw,
        hide_subscribed=hide_subscribed,
        sort=sort,
        page=page,
        page_size=page_size,
        allow_api_fallback=api_fallback,
    )
    missing_ids = res.pop("missing_cover_ids", [])
    if missing_ids:
        crawler.enqueue_priority(missing_ids)
    return res


@router.get("/browse-ids")
async def browse_catalog_unsubscribed_ids(
    q: str = Query(default=""),
    year: str = Query(default=""),
    season: str = Query(default=""),
    weekday: int | None = Query(default=None, ge=1, le=7),
    platform: str = Query(default=""),
    studio: str = Query(default=""),
    region: str = Query(default=""),
    tag: str = Query(default=""),
    min_score: float | None = Query(default=None, ge=0.0, le=10.0),
    hide_nsfw: bool = Query(default=True),
    sort: str = Query(default="air_date_desc"),
    max_ids: int = Query(default=1000, ge=1, le=2000),
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
) -> dict[str, Any]:
    """Return all matching unsubscribed subject IDs across all pages for 'Select All'."""
    return await catalog.browse_unsubscribed_ids(
        session,
        q=q,
        year=year,
        season=season,
        weekday=weekday,
        platform=platform,
        studio=studio,
        region=region,
        tag=tag,
        min_score=min_score,
        hide_nsfw=hide_nsfw,
        sort=sort,
        max_ids=max_ids,
    )


@router.get("/facets")
async def get_catalog_facets(
    force: bool = Query(default=False),
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
) -> dict[str, Any]:
    return await catalog.get_facets(session, force=force)


@router.get("/cover-crawler/status")
async def get_cover_crawler_status(
    session: AsyncSession = Depends(get_db_session),
    crawler: CoverCrawler = Depends(get_cover_crawler),
) -> dict[str, Any]:
    return await crawler.get_status(session)


@router.post("/cover-crawler/reset-none")
async def reset_cover_crawler_none(
    only_nsfw: bool = Query(default=False, description="true 时仅重置 NSFW 无图条目"),
    session: AsyncSession = Depends(get_db_session),
    crawler: CoverCrawler = Depends(get_cover_crawler),
) -> dict[str, Any]:
    reset_count = await crawler.reset_no_cover_entries(session, only_nsfw=only_nsfw)
    status = await crawler.get_status(session)
    return {"ok": True, "reset_count": reset_count, "status": status}


@router.post("/cover-crawler/start")
async def start_cover_crawler(
    session: AsyncSession = Depends(get_db_session),
    crawler: CoverCrawler = Depends(get_cover_crawler),
) -> dict[str, Any]:
    started = crawler.start()
    status = await crawler.get_status(session)
    return {"ok": True, "started": started, "status": status}


@router.post("/cover-crawler/stop")
async def stop_cover_crawler(
    session: AsyncSession = Depends(get_db_session),
    crawler: CoverCrawler = Depends(get_cover_crawler),
) -> dict[str, Any]:
    stopped = await crawler.stop()
    status = await crawler.get_status(session)
    return {"ok": True, "stopped": stopped, "status": status}


@router.post("/reindex-local-archive")
async def reindex_local_archive(
    background_tasks: BackgroundTasks,
    db: DatabaseManager = Depends(get_db_manager),
    importer: BgmArchiveImporter = Depends(get_archive_importer),
    catalog: CatalogService = Depends(get_catalog_service),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Re-parse studio/region/meta_tags from the most recent cached local archive zip without re-downloading."""
    archive_dir = Path(settings.bgm_archive_dir)
    zips = sorted(archive_dir.glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not zips:
        raise HTTPException(status_code=404, detail="本地未找到已下载的 bangumi/Archive zip，请先同步归档")
    latest_zip = zips[0]

    async def _run() -> None:
        async with db.session_factory() as bg_session:
            await importer.import_from_zip(bg_session, latest_zip)
            catalog.invalidate_facets_cache()

    background_tasks.add_task(_run)
    return {"ok": True, "zip_name": latest_zip.name, "message": f"正在后台重索引 {latest_zip.name}（补全制作公司/地区/标签）"}


@router.get("/subjects/{subject_id}")
async def get_subject_detail(
    subject_id: int,
    refresh: bool = Query(default=False, description="强制调用 Bangumi API 刷新详情与分集"),
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
) -> dict[str, Any]:
    detail = await catalog.get_subject_detail(session, subject_id, refresh_from_api=refresh)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"未找到 Bangumi 条目 {subject_id}")
    return {
        "subject": BgmSubjectResponse.model_validate(detail["subject"]).model_dump(mode="json"),
        "episodes": [
            BgmEpisodeResponse.model_validate(ep).model_dump(mode="json")
            for ep in detail["episodes"]
        ],
        "relations": detail["relations"],
    }
