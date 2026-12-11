from app.services.downloaders.base import (
    BaseDownloader,
    CloudDownloadState,
    DownloadPollResult,
    SubmittedDownload,
)
from app.services.downloaders.p115 import P115Downloader, extract_magnet_info_hash
from app.services.downloaders.qbittorrent import QBittorrentDownloader, QBittorrentError

__all__ = [
    "BaseDownloader",
    "CloudDownloadState",
    "DownloadPollResult",
    "P115Downloader",
    "QBittorrentDownloader",
    "QBittorrentError",
    "SubmittedDownload",
    "extract_magnet_info_hash",
]
