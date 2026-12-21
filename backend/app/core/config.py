from __future__ import annotations

import secrets
import urllib.parse
from pathlib import Path
from typing import Any, Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

APP_VERSION = "0.2.10"
DEFAULT_BGM_USER_AGENT = f"Ani-Radar/{APP_VERSION} (self-hosted)"
LEGACY_DEFAULT_BGM_USER_AGENT = "ani-radar/0.2.0 (https://github.com/EBShana/ani-radar)"
MIN_BGM_COVER_CRAWL_INTERVAL_SECONDS = 0.8


def generate_default_bgm_user_agent() -> str:
    """Generate a neutral, per-instance Bangumi API User-Agent to isolate rate limits."""
    return f"Ani-Radar/{APP_VERSION} (self-hosted; id-{secrets.token_hex(4)})"


def normalize_proxy_url(value: str) -> str:
    """Normalize an outbound proxy URL (http://, https://, socks5://, socks5h://).
    Bare `host:port` defaults to `http://host:port`. Empty string means no explicit override."""
    text = (value or "").strip()
    if not text:
        return ""
    if "://" not in text:
        text = f"http://{text}"
    scheme = urllib.parse.urlsplit(text).scheme.lower()
    if scheme not in ("http", "https", "socks5", "socks5h"):
        raise ValueError("代理地址仅支持 http://、https://、socks5:// 或 socks5h://")
    return text


def httpx_proxy_kwargs(proxy_url: str) -> dict[str, Any]:
    """Return proxy kwargs for httpx.Client / httpx.AsyncClient.
    - Explicit proxy configured -> `proxy=...`, `trust_env=False`.
    - Blank -> `trust_env=True` so container HTTP_PROXY/HTTPS_PROXY/ALL_PROXY works."""
    proxy = normalize_proxy_url(proxy_url)
    if proxy:
        return {"proxy": proxy, "trust_env": False}
    return {"trust_env": True}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="ANI_RADAR_",
        extra="ignore",
    )

    # Server
    app_name: str = "Ani-Radar"
    host: str = "0.0.0.0"
    port: int = 8000
    debug: bool = False

    # Database
    database_url: str = "sqlite+aiosqlite:///./data/ani_radar.db"

    # Shared media root (local mount root for both downloads and organized library)
    media_root: Path = Path("/media")

    # 115 Cloud Drive settings
    default_downloader_type: Literal["p115", "qbittorrent"] = "p115"
    p115_auth_mode: Literal["cookie", "open"] = "cookie"
    p115_cookies: str = ""
    p115_cookies_file: str = "./data/115_cookies.txt"
    p115_access_token: str = ""
    p115_refresh_token: str = ""
    p115_app_id: int = 0
    # Parent directory CID in 115 where offline downloads are saved directly
    p115_staging_cid: int = 0
    # Relative path under media_root that maps to p115_staging_cid (e.g. "115/downloads/ani-radar")
    p115_staging_relative_path: str = "115/downloads/ani-radar"
    # Default target library dir (relative to media_root)
    p115_default_target_dir: str = "115/library/anime"
    p115_default_transfer_mode: Literal["move", "hardlink"] = "move"
    # How often (seconds) to poll 115 offline status & mount readiness
    p115_poll_interval_seconds: int = Field(default=20, ge=5)
    # Require the mounted local path to be visible & non-empty before running built-in renamer
    p115_check_mount_readiness: bool = True
    # Wait until file count & total size remain stable across N consecutive checks
    p115_mount_stable_checks: int = Field(default=2, ge=1)
    # Timeout (seconds) waiting for FUSE/CloudDrive2 mount cache to reflect completed 115 files
    p115_mount_wait_timeout_seconds: int = Field(default=600, ge=30)
    # Timeout (seconds) for cloud offline download itself before marking failed
    p115_download_timeout_seconds: int = Field(default=86400, ge=60)
    # Whether to clean up leftover empty source directories after move
    p115_cleanup_staging_dir_on_done: bool = True
    # Whether to delete the 115 offline task record (flag=0, keeping files) after ingest finishes
    p115_cleanup_offline_record_on_done: bool = False
    # Monthly & daily 115 offline download quotas (0 = unlimited)
    p115_monthly_quota: int = Field(default=1500, ge=0)
    p115_daily_quota: int = Field(default=0, ge=0)
    # Minimum interval (ms) between any two 115 cloud API calls (with ±20% jitter)
    p115_api_min_interval_ms: int = Field(default=800, ge=0, le=10000)
    # Automatic finite retries for transient failed tasks (0 = disabled, default 3 attempts)
    task_auto_retry_max_attempts: int = Field(default=3, ge=0, le=20)
    # Base backoff delay (seconds) before the first auto-retry (doubles each attempt, capped at 1800s)
    task_auto_retry_base_delay_seconds: int = Field(default=60, ge=10, le=3600)

    # qBittorrent BT Downloader settings
    qb_base_url: str = "http://qbittorrent:8080"
    qb_username: str = "admin"
    qb_password: str = ""
    qb_category: str = "ani-radar"
    # Directory path as seen by qBittorrent itself (torrents save directly here without task-xxx subfolders)
    qb_save_path: str = "/downloads/ani-radar"
    # Corresponding path relative to MEDIA_ROOT
    qb_relative_path: str = "downloads/ani-radar"
    qb_default_target_dir: str = "library/anime"
    qb_default_transfer_mode: Literal["hardlink", "move"] = "hardlink"

    # Built-in Renamer & Metadata / Scraper Engine settings
    renamer_default_naming_preset_id: str = "preset-simple"
    renamer_default_conflict_policy: Literal["skip", "overwrite", "suffix"] = "skip"
    renamer_keep_empty_dirs: bool = False
    renamer_asset_policy: Literal["move", "keep"] = "move"
    renamer_scan_all_files: bool = True
    renamer_ignore_special_dirs: bool = True
    renamer_special_dir_names: str = (
        "SPs,Specials,特典,映像特典,CDs,Scans,Bonus,Extras,Menu,PV,CM,Preview,Trailer,"
        "EXTRA,BDMV,OST,Soundtrack,Music,Drama,Booklet,Artbook,Fonts,Font"
    )
    renamer_write_ignore_markers: bool = True
    renamer_ignore_marker_files: str = ".ignore,.nomedia"

    # Network-drive / FUSE mount throttling (115 / CD2 / OpenList)
    renamer_network_drive_mode: bool = False
    renamer_network_drive_paths: str = ""
    renamer_item_delay_ms: int = Field(default=0, ge=0, le=10000)
    renamer_scan_dir_delay_ms: int = Field(default=0, ge=0, le=5000)

    # TMDB & Language preferences
    tmdb_api_key: str = ""
    tmdb_lang: str = "zh-CN"
    name_language_order: Literal["cn_tw_jp_en", "cn_jp_tw_en", "cn_tw_en_jp"] = "cn_tw_jp_en"

    # Local NFO & Artwork Scraper
    renamer_scraper_enabled: bool = False
    renamer_scraper_write_nfo: bool = True
    renamer_scraper_source_title: Literal["tmdb_first", "bangumi_first", "tmdb", "bangumi"] = "tmdb_first"
    renamer_scraper_source_overview: Literal["bangumi_first", "tmdb_first", "tmdb", "bangumi"] = "bangumi_first"
    renamer_scraper_source_episodes: Literal["bangumi_first", "tmdb_first", "tmdb", "bangumi"] = "bangumi_first"
    renamer_scraper_source_rating: Literal["bangumi_first", "tmdb_first", "tmdb", "bangumi"] = "bangumi_first"
    renamer_scraper_source_tags: Literal["merge", "bangumi_first", "tmdb_first", "tmdb", "bangumi"] = "merge"
    renamer_scraper_source_credits: Literal["bangumi_first", "tmdb_first", "tmdb", "bangumi"] = "bangumi_first"
    renamer_scraper_download_poster: bool = True
    renamer_scraper_source_poster: Literal["tmdb_first", "bangumi_first", "tmdb", "bangumi"] = "tmdb_first"
    renamer_scraper_download_season_poster: bool = True
    renamer_scraper_source_season_poster: Literal["tmdb_first", "bangumi_first", "tmdb", "bangumi"] = "tmdb_first"
    renamer_scraper_download_fanart: bool = True
    renamer_scraper_download_episode_thumb: bool = True
    renamer_scraper_overwrite_existing: bool = False
    renamer_scraper_write_delay_ms: int = Field(default=0, ge=0, le=10000)
    renamer_scraper_write_concurrency: int = Field(default=1, ge=1, le=8)

    # Bangumi Archive & API settings
    bgm_archive_latest_url: str = (
        "https://raw.githubusercontent.com/bangumi/Archive/master/aux/latest.json"
    )
    bgm_archive_dir: str = "./data/bgm_archive"
    bgm_api_base_url: str = "https://api.bgm.tv"
    bgm_user_agent: str = DEFAULT_BGM_USER_AGENT
    bgm_access_token: str = ""
    bgm_calendar_sync_hours: int = Field(default=12, ge=1)
    bgm_cover_crawl_enabled: bool = True
    bgm_cover_crawl_interval_seconds: float = Field(
        default=1.2, ge=MIN_BGM_COVER_CRAWL_INTERVAL_SECONDS
    )

    # Resource Indexer defaults (Mikan, DMHY, Nyaa)
    mikan_base_url: str = "https://mikanani.me"
    dmhy_base_url: str = "https://share.dmhy.org"
    nyaa_base_url: str = "https://nyaa.si"
    indexer_proxy: str = ""
    indexer_timeout_seconds: float = 20.0
    rss_auto_poll_enabled: bool = True
    rss_auto_poll_interval_minutes: int = Field(default=15, ge=1)
    rss_default_channels: list[str] = Field(default_factory=lambda: ["mikan", "dmhy", "nyaa"])

    # Default filter rules applied to newly subscribed series
    default_preferred_subgroups: list[str] = Field(
        default_factory=lambda: ["LoliHouse", "VCB-Studio", "ANi"]
    )
    default_include_keywords: list[str] = Field(default_factory=list)
    default_exclude_keywords: list[str] = Field(default_factory=lambda: ["生肉", "720p"])
    default_preferred_resolutions: list[str] = Field(
        default_factory=lambda: ["1080p", "2160p", "720p"]
    )
    default_min_size_mb: float | None = None
    default_max_size_mb: float | None = None

    # Background scheduler toggle (disable in unit tests)
    enable_scheduler: bool = True


settings = Settings()
