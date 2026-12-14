from __future__ import annotations

from collections.abc import AsyncIterator
from typing import cast

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import DatabaseManager
from app.services.catalog.archive_importer import BgmArchiveImporter
from app.services.catalog.auto_subscriber import AutoSubscribeService
from app.services.catalog.cover_crawler import CoverCrawler
from app.services.catalog.service import CatalogService
from app.services.downloaders.p115 import P115Downloader
from app.services.downloaders.qbittorrent import QBittorrentDownloader
from app.services.indexers.auto_grabber import AutoRssPoller
from app.services.indexers.bd_scanner import BdUpgradeScanner
from app.services.indexers.manager import IndexerManager
from app.services.ingest.orchestrator import TaskOrchestrator
from app.services.renamer_engine import BuiltinRenamerEngine


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    db = cast(DatabaseManager, request.app.state.db)
    async for session in db.session():
        yield session


def get_db_manager(request: Request) -> DatabaseManager:
    return cast(DatabaseManager, request.app.state.db)


def get_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def get_p115_downloader(request: Request) -> P115Downloader:
    return cast(P115Downloader, request.app.state.p115_downloader)


def get_qb_downloader(request: Request) -> QBittorrentDownloader:
    return cast(QBittorrentDownloader, request.app.state.qb_downloader)


def get_renamer_engine(request: Request) -> BuiltinRenamerEngine:
    return cast(BuiltinRenamerEngine, request.app.state.renamer_engine)


def get_orchestrator(request: Request) -> TaskOrchestrator:
    return cast(TaskOrchestrator, request.app.state.orchestrator)


def get_archive_importer(request: Request) -> BgmArchiveImporter:
    return cast(BgmArchiveImporter, request.app.state.archive_importer)


def get_catalog_service(request: Request) -> CatalogService:
    return cast(CatalogService, request.app.state.catalog_service)


def get_cover_crawler(request: Request) -> CoverCrawler:
    return cast(CoverCrawler, request.app.state.cover_crawler)


def get_auto_subscribe_service(request: Request) -> AutoSubscribeService:
    return cast(AutoSubscribeService, request.app.state.auto_subscribe_service)


def get_indexer_manager(request: Request) -> IndexerManager:
    return cast(IndexerManager, request.app.state.indexer_manager)


def get_auto_rss_poller(request: Request) -> AutoRssPoller:
    return cast(AutoRssPoller, request.app.state.auto_rss_poller)


def get_bd_scanner(request: Request) -> BdUpgradeScanner:
    return cast(BdUpgradeScanner, request.app.state.bd_scanner)
