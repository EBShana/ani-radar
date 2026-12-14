from __future__ import annotations

import asyncio
import logging
import warnings
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

# Silence benign Python 3.12 SyntaxWarning from p115client's transitive `iterdir` dependency
warnings.filterwarnings("ignore", category=SyntaxWarning, module=r"^iterdir(\.|$)")

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.auto_subscribe import router as auto_subscribe_router
from app.api.bd_rules import ensure_default_bd_rules, router as bd_rules_router
from app.api.catalog import router as catalog_router
from app.api.indexers import router as indexers_router
from app.api.logs import router as logs_router
from app.api.p115 import router as p115_router
from app.api.presets import ensure_default_presets, router as presets_router
from app.api.renamer import router as renamer_router
from app.api.series import router as series_router
from app.api.settings import router as settings_router
from app.api.tasks import router as tasks_router
from app.core.config import APP_VERSION, Settings, settings as default_settings
from app.core.database import DatabaseManager
from app.core.logging_setup import setup_app_logging
from app.services.catalog.archive_importer import BgmArchiveImporter
from app.services.catalog.auto_subscriber import AutoSubscribeService
from app.services.catalog.bgm_api import BangumiApiClient
from app.services.catalog.cover_crawler import CoverCrawler
from app.services.catalog.service import CatalogService
from app.services.downloaders.p115 import P115Downloader
from app.services.downloaders.qbittorrent import QBittorrentDownloader
from app.services.indexers.auto_grabber import AutoRssPoller
from app.services.indexers.bd_scanner import BdUpgradeScanner
from app.services.indexers.manager import IndexerManager
from app.services.ingest.mount_checker import MountReadinessChecker
from app.services.ingest.orchestrator import TaskOrchestrator
from app.services.renamer_engine import BuiltinRenamerEngine, ensure_default_naming_presets
from app.services.settings_store import load_persisted_settings

logger = logging.getLogger(__name__)


def create_app(
    app_settings: Settings | None = None,
    *,
    p115_downloader: P115Downloader | None = None,
    qb_downloader: QBittorrentDownloader | None = None,
    renamer_engine: BuiltinRenamerEngine | None = None,
    bgm_api_client: BangumiApiClient | None = None,
    archive_importer: BgmArchiveImporter | None = None,
    indexer_manager: IndexerManager | None = None,
) -> FastAPI:
    cfg = app_settings or default_settings
    setup_app_logging(cfg.database_url)
    db = DatabaseManager(cfg.database_url)
    downloader = p115_downloader or P115Downloader(cfg)
    qb = qb_downloader or QBittorrentDownloader(cfg)
    renamer = renamer_engine or BuiltinRenamerEngine(cfg)
    bgm_api = bgm_api_client or BangumiApiClient(cfg)
    importer = archive_importer or BgmArchiveImporter(cfg)
    catalog_service = CatalogService(cfg, bgm_api)
    auto_subscribe_service = AutoSubscribeService(catalog_service)
    cover_crawler = CoverCrawler(cfg, db, catalog_service)
    indexers = indexer_manager or IndexerManager(cfg)
    mount_checker = MountReadinessChecker(cfg.media_root)
    orchestrator = TaskOrchestrator(
        settings=cfg,
        downloader=downloader,
        renamer_engine=renamer,
        mount_checker=mount_checker,
        catalog_service=catalog_service,
        downloaders={"p115": downloader, "qbittorrent": qb},
    )
    bd_scanner = BdUpgradeScanner(indexers, orchestrator)
    auto_rss_poller = AutoRssPoller(indexers, orchestrator, bd_scanner=bd_scanner)
    poll_lock = asyncio.Lock()
    rss_lock = asyncio.Lock()
    bd_lock = asyncio.Lock()

    async def scheduled_poll() -> None:
        if poll_lock.locked():
            return
        async with poll_lock:
            async with db.session_factory() as session:
                await orchestrator.poll_all_active(session)

    async def scheduled_rss_poll() -> None:
        if not cfg.rss_auto_poll_enabled or rss_lock.locked():
            return
        async with rss_lock:
            async with db.session_factory() as session:
                try:
                    await auto_rss_poller.poll_monitored_series(
                        session, channels=cfg.rss_default_channels
                    )
                except Exception as exc:
                    logger.warning("Scheduled Auto-RSS poll failed: %s", exc)

    async def scheduled_calendar_sync() -> None:
        async with db.session_factory() as session:
            try:
                await catalog_service.sync_calendar(session)
                await auto_subscribe_service.run_all_enabled(session, dry_run=False)
            except Exception as exc:
                logger.warning("Scheduled Bangumi /calendar sync failed: %s", exc)

    async def scheduled_archive_sync() -> None:
        async with db.session_factory() as session:
            try:
                await importer.sync_latest(session, force=False)
                await auto_subscribe_service.run_all_enabled(session, dry_run=False)
            except Exception as exc:
                logger.warning("Scheduled bangumi/Archive sync failed: %s", exc)

    async def scheduled_bd_scan() -> None:
        if bd_lock.locked():
            return
        async with bd_lock:
            async with db.session_factory() as session:
                try:
                    await bd_scanner.scan_due_series(session, max_series=5, dry_run=False)
                except Exception as exc:
                    logger.warning("Scheduled BD upgrade scan failed: %s", exc)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await db.init_models()
        async with db.session_factory() as session:
            loaded = await load_persisted_settings(session, cfg)
            if loaded:
                mount_checker.media_root = cfg.media_root
                indexers.rebuild_builtin()
                qb.reset_session()
                logger.info("Loaded %d persisted settings from SQLite", len(loaded))
            await ensure_default_bd_rules(session)
            await ensure_default_presets(session, cfg)
            await ensure_default_naming_presets(session)
        scheduler: AsyncIOScheduler | None = None
        if cfg.enable_scheduler:
            scheduler = AsyncIOScheduler()
            scheduler.add_job(
                scheduled_poll,
                trigger="interval",
                seconds=cfg.p115_poll_interval_seconds,
                id="p115_and_ingest_poller",
                replace_existing=True,
                max_instances=1,
            )
            scheduler.add_job(
                scheduled_calendar_sync,
                trigger="interval",
                hours=cfg.bgm_calendar_sync_hours,
                id="bgm_calendar_sync",
                replace_existing=True,
                max_instances=1,
            )
            scheduler.add_job(
                scheduled_archive_sync,
                trigger="cron",
                day_of_week="wed",
                hour=6,
                minute=0,
                id="bgm_archive_weekly_sync",
                replace_existing=True,
                max_instances=1,
            )
            scheduler.add_job(
                scheduled_rss_poll,
                trigger="interval",
                minutes=cfg.rss_auto_poll_interval_minutes,
                id="auto_rss_poller",
                replace_existing=True,
                max_instances=1,
            )
            scheduler.add_job(
                scheduled_bd_scan,
                trigger="interval",
                hours=1,
                id="bd_upgrade_patrol",
                replace_existing=True,
                max_instances=1,
            )
            scheduler.start()
            logger.info(
                "Started background schedulers (115 poll=%ss, rss=%sm, calendar=%sh, archive=Wed 06:00)",
                cfg.p115_poll_interval_seconds,
                cfg.rss_auto_poll_interval_minutes,
                cfg.bgm_calendar_sync_hours,
            )
            if cfg.bgm_cover_crawl_enabled:
                cover_crawler.start()
        app.state.scheduler = scheduler
        try:
            yield
        finally:
            await cover_crawler.stop()
            if scheduler is not None:
                scheduler.shutdown(wait=False)
            await db.dispose()

    app = FastAPI(title=cfg.app_name, version=APP_VERSION, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.settings = cfg
    app.state.db = db
    app.state.p115_downloader = downloader
    app.state.qb_downloader = qb
    app.state.renamer_engine = renamer
    app.state.archive_importer = importer
    app.state.catalog_service = catalog_service
    app.state.auto_subscribe_service = auto_subscribe_service
    app.state.cover_crawler = cover_crawler
    app.state.indexer_manager = indexers
    app.state.auto_rss_poller = auto_rss_poller
    app.state.bd_scanner = bd_scanner
    app.state.orchestrator = orchestrator

    @app.get("/api/health", tags=["system"])
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": cfg.app_name, "version": APP_VERSION}

    app.include_router(p115_router)
    app.include_router(presets_router)
    app.include_router(bd_rules_router)
    app.include_router(auto_subscribe_router)
    app.include_router(catalog_router)
    app.include_router(series_router)
    app.include_router(indexers_router)
    app.include_router(settings_router)
    app.include_router(logs_router)
    app.include_router(tasks_router)
    app.include_router(renamer_router)

    # Serve compiled React SPA if present (Docker `/app/static` or local `../frontend/dist`)
    static_candidates = [
        Path("/app/static"),
        Path(__file__).resolve().parents[2] / "frontend" / "dist",
    ]
    static_dir = next((p for p in static_candidates if (p / "index.html").exists()), None)
    if static_dir is not None:
        assets_dir = static_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/", include_in_schema=False)
        async def spa_root() -> FileResponse:
            return FileResponse(static_dir / "index.html")

    return app


app = create_app()
