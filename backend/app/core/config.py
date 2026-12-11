from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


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

    # Shared media root (must match Anime Renamer's MEDIA_ROOT view)
    media_root: Path = Path("/media")

    # 115 Cloud Drive settings
    default_downloader_type: Literal["p115", "qbittorrent"] = "p115"
    p115_auth_mode: Literal["cookie", "open"] = "cookie"
    p115_cookies: str = ""
    p115_cookies_file: str = "./data/115_cookies.txt"
    p115_access_token: str = ""
    p115_refresh_token: str = ""
    p115_app_id: int = 0
    # Parent directory CID in 115 where per-task staging folders (task-<id>) are created
    p115_staging_cid: int = 0
    # Relative path under media_root that maps to p115_staging_cid (e.g. "115/downloads/ani-radar")
    p115_staging_relative_path: str = "115/downloads/ani-radar"
    # Default target library dir (relative to media_root) passed to Anime Renamer
    p115_default_target_dir: str = "115/library/anime"
    p115_default_transfer_mode: Literal["", "move", "hardlink"] = "move"
    p115_workflow_preset_id: str = ""
    # How often (seconds) to poll 115 offline status & mount readiness
    p115_poll_interval_seconds: int = Field(default=20, ge=5)
    # Require the mounted local path to be visible & non-empty before triggering Anime Renamer
    p115_check_mount_readiness: bool = True
    # Wait until file count & total size remain stable across N consecutive checks
    p115_mount_stable_checks: int = Field(default=2, ge=1)
    # Timeout (seconds) waiting for FUSE/CloudDrive2 mount cache to reflect completed 115 files
    p115_mount_wait_timeout_seconds: int = Field(default=600, ge=30)
    # Timeout (seconds) for cloud offline download itself before marking failed
    p115_download_timeout_seconds: int = Field(default=86400, ge=60)
    # Whether to clean up the empty task staging folder in 115 after Anime Renamer finishes
    p115_cleanup_staging_dir_on_done: bool = True
    # Whether to delete the 115 offline task record (flag=0, keeping files) after Anime Renamer finishes
    p115_cleanup_offline_record_on_done: bool = False

    # qBittorrent BT Downloader settings
    qb_base_url: str = "http://qbittorrent:8080"
    qb_username: str = "admin"
    qb_password: str = ""
    qb_category: str = "ani-radar"
    # Directory path as seen by qBittorrent itself (each task downloads to <qb_save_path>/<task_id>)
    qb_save_path: str = "/downloads/ani-radar"
    # Corresponding path relative to Ani-Radar/Anime Renamer's MEDIA_ROOT
    qb_relative_path: str = "downloads/ani-radar"
    qb_default_target_dir: str = "library/anime"
    qb_default_transfer_mode: Literal["", "hardlink", "move"] = "hardlink"
    qb_workflow_preset_id: str = ""

    # Anime Renamer integration
    anime_renamer_base_url: str = "http://anime-renamer:8080/api"
    anime_renamer_api_key: str = ""
    anime_renamer_default_group_id: str = ""
    anime_renamer_default_workflow_preset_id: str = ""
    anime_renamer_default_naming_preset_id: str = ""
    anime_renamer_default_scrape: bool | None = None
    anime_renamer_default_conflict_policy: Literal["", "skip", "overwrite", "suffix"] = ""
    # Public/Docker-internal base URL of Ani-Radar for Anime Renamer webhook callbacks
    webhook_base_url: str = "http://ani-radar:8000"
    anime_renamer_reconcile_interval_seconds: int = Field(default=30, ge=10)

    # Bangumi Archive & API settings
    bgm_archive_latest_url: str = (
        "https://raw.githubusercontent.com/bangumi/Archive/master/aux/latest.json"
    )
    bgm_archive_dir: str = "./data/bgm_archive"
    bgm_api_base_url: str = "https://api.bgm.tv"
    bgm_user_agent: str = "ani-radar/0.1.0 (https://github.com/ani-radar)"
    bgm_access_token: str = ""
    bgm_calendar_sync_hours: int = Field(default=12, ge=1)
    bgm_cover_crawl_enabled: bool = True
    bgm_cover_crawl_interval_seconds: float = Field(default=1.2, ge=0.3)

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
