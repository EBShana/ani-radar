from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db_session, get_settings
from app.core.config import Settings
from app.services.settings_store import save_persisted_settings, serialize_settings

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("")
async def get_all_settings(
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return {"settings": serialize_settings(settings)}


@router.put("")
async def update_all_settings(
    body: dict[str, Any],
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    payload = body.get("settings") if isinstance(body.get("settings"), dict) else body
    prev_bgm_token = settings.bgm_access_token
    updated = await save_persisted_settings(session, settings, payload)

    # Hot-apply runtime references across modules without restarting
    app = request.app
    if hasattr(app.state, "orchestrator"):
        app.state.orchestrator.mount_checker.media_root = settings.media_root
    if hasattr(app.state, "indexer_manager"):
        app.state.indexer_manager.rebuild_builtin()
    if hasattr(app.state, "qb_downloader"):
        app.state.qb_downloader.reset_session()
    if hasattr(app.state, "cover_crawler"):
        # If user just configured or updated a Bangumi Access Token, re-queue previously 404'd NSFW entries
        if settings.bgm_access_token and settings.bgm_access_token != prev_bgm_token:
            await app.state.cover_crawler.reset_no_cover_entries(session, only_nsfw=True)
        if settings.bgm_cover_crawl_enabled:
            app.state.cover_crawler.start()
        else:
            await app.state.cover_crawler.stop()

    # Reschedule APScheduler intervals live if running
    scheduler = getattr(app.state, "scheduler", None)
    if scheduler is not None:
        if scheduler.get_job("p115_and_ingest_poller"):
            scheduler.reschedule_job(
                "p115_and_ingest_poller",
                trigger="interval",
                seconds=settings.p115_poll_interval_seconds,
            )
        if scheduler.get_job("auto_rss_poller"):
            scheduler.reschedule_job(
                "auto_rss_poller",
                trigger="interval",
                minutes=settings.rss_auto_poll_interval_minutes,
            )
        if scheduler.get_job("bgm_calendar_sync"):
            scheduler.reschedule_job(
                "bgm_calendar_sync",
                trigger="interval",
                hours=settings.bgm_calendar_sync_hours,
            )

    return {"ok": True, "settings": updated}
