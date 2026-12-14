from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import (
    DEFAULT_BGM_USER_AGENT,
    LEGACY_DEFAULT_BGM_USER_AGENT,
    MIN_BGM_COVER_CRAWL_INTERVAL_SECONDS,
    Settings,
    generate_default_bgm_user_agent,
)
from app.models.catalog import AppSetting

logger = logging.getLogger(__name__)

# Every runtime-editable field exposed to the Web UI and persisted in SQLite `app_settings`
EDITABLE_SETTING_KEYS: tuple[str, ...] = (
    # General / Shared Paths
    "media_root",
    "default_downloader_type",
    # 115 Cloud Drive
    "p115_staging_cid",
    "p115_staging_relative_path",
    "p115_default_target_dir",
    "p115_default_transfer_mode",
    "p115_poll_interval_seconds",
    "p115_check_mount_readiness",
    "p115_mount_stable_checks",
    "p115_mount_wait_timeout_seconds",
    "p115_download_timeout_seconds",
    "p115_monthly_quota",
    "p115_daily_quota",
    "p115_api_min_interval_ms",
    "task_auto_retry_max_attempts",
    "task_auto_retry_base_delay_seconds",
    "p115_cleanup_staging_dir_on_done",
    "p115_cleanup_offline_record_on_done",
    # qBittorrent BT Downloader
    "qb_base_url",
    "qb_username",
    "qb_password",
    "qb_category",
    "qb_save_path",
    "qb_relative_path",
    "qb_default_target_dir",
    "qb_default_transfer_mode",
    # Built-in Renamer & Metadata / Scraper Engine
    "renamer_default_naming_preset_id",
    "renamer_default_conflict_policy",
    "renamer_keep_empty_dirs",
    "renamer_asset_policy",
    "renamer_scan_all_files",
    "renamer_ignore_special_dirs",
    "renamer_special_dir_names",
    "renamer_write_ignore_markers",
    "renamer_ignore_marker_files",
    "renamer_network_drive_mode",
    "renamer_network_drive_paths",
    "renamer_item_delay_ms",
    "renamer_scan_dir_delay_ms",
    "tmdb_api_key",
    "tmdb_lang",
    "name_language_order",
    "renamer_scraper_enabled",
    "renamer_scraper_write_nfo",
    "renamer_scraper_source_title",
    "renamer_scraper_source_overview",
    "renamer_scraper_source_episodes",
    "renamer_scraper_source_rating",
    "renamer_scraper_source_tags",
    "renamer_scraper_source_credits",
    "renamer_scraper_download_poster",
    "renamer_scraper_source_poster",
    "renamer_scraper_download_season_poster",
    "renamer_scraper_source_season_poster",
    "renamer_scraper_download_fanart",
    "renamer_scraper_download_episode_thumb",
    "renamer_scraper_overwrite_existing",
    "renamer_scraper_write_delay_ms",
    "renamer_scraper_write_concurrency",
    # Bangumi Archive & API
    "bgm_archive_latest_url",
    "bgm_api_base_url",
    "bgm_user_agent",
    "bgm_access_token",
    "bgm_calendar_sync_hours",
    "bgm_cover_crawl_enabled",
    "bgm_cover_crawl_interval_seconds",
    # Indexers & Auto-RSS
    "mikan_base_url",
    "dmhy_base_url",
    "nyaa_base_url",
    "indexer_proxy",
    "indexer_timeout_seconds",
    "rss_auto_poll_enabled",
    "rss_auto_poll_interval_minutes",
    "rss_default_channels",
    # Default Series Filter Rules
    "default_preferred_subgroups",
    "default_include_keywords",
    "default_exclude_keywords",
    "default_preferred_resolutions",
    "default_min_size_mb",
    "default_max_size_mb",
)

_INT_KEYS = {
    "p115_staging_cid",
    "p115_poll_interval_seconds",
    "p115_mount_stable_checks",
    "p115_mount_wait_timeout_seconds",
    "p115_download_timeout_seconds",
    "p115_monthly_quota",
    "p115_daily_quota",
    "p115_api_min_interval_ms",
    "task_auto_retry_max_attempts",
    "task_auto_retry_base_delay_seconds",
    "renamer_item_delay_ms",
    "renamer_scan_dir_delay_ms",
    "renamer_scraper_write_delay_ms",
    "renamer_scraper_write_concurrency",
    "bgm_calendar_sync_hours",
    "rss_auto_poll_interval_minutes",
}

_FLOAT_KEYS = {
    "indexer_timeout_seconds",
    "bgm_cover_crawl_interval_seconds",
}

_NULLABLE_FLOAT_KEYS = {
    "default_min_size_mb",
    "default_max_size_mb",
}

_BOOL_KEYS = {
    "p115_check_mount_readiness",
    "p115_cleanup_staging_dir_on_done",
    "p115_cleanup_offline_record_on_done",
    "renamer_keep_empty_dirs",
    "renamer_scan_all_files",
    "renamer_ignore_special_dirs",
    "renamer_write_ignore_markers",
    "renamer_network_drive_mode",
    "renamer_scraper_enabled",
    "renamer_scraper_write_nfo",
    "renamer_scraper_download_poster",
    "renamer_scraper_download_season_poster",
    "renamer_scraper_download_fanart",
    "renamer_scraper_download_episode_thumb",
    "renamer_scraper_overwrite_existing",
    "rss_auto_poll_enabled",
    "bgm_cover_crawl_enabled",
}

_LIST_STR_KEYS = {
    "rss_default_channels",
    "default_preferred_subgroups",
    "default_include_keywords",
    "default_exclude_keywords",
    "default_preferred_resolutions",
}


def serialize_settings(cfg: Settings) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in EDITABLE_SETTING_KEYS:
        val = getattr(cfg, key)
        if key == "p115_staging_cid":
            # Serialize 64-bit 115 CID as exact string to prevent JS 53-bit precision loss
            out[key] = str(val)
        else:
            out[key] = str(val) if isinstance(val, Path) else val
    return out


def _coerce_value(key: str, raw: Any) -> Any:
    if key == "media_root":
        return Path(str(raw).strip() or "/media")
    if key == "p115_staging_cid":
        text = "" if raw is None else str(raw).strip()
        return int(text) if text else 0
    if key in _INT_KEYS:
        return int(raw)
    if key in _FLOAT_KEYS:
        val = float(raw)
        if key == "bgm_cover_crawl_interval_seconds":
            return max(MIN_BGM_COVER_CRAWL_INTERVAL_SECONDS, val)
        return val
    if key in _NULLABLE_FLOAT_KEYS:
        if raw in (None, ""):
            return None
        return float(raw)
    if key in _BOOL_KEYS:
        if isinstance(raw, str):
            return raw.strip().lower() in ("true", "1", "yes", "on")
        return bool(raw)
    if key in _LIST_STR_KEYS:
        if isinstance(raw, str):
            return [x.strip() for x in raw.replace("，", ",").split(",") if x.strip()]
        if isinstance(raw, list):
            return [str(x).strip() for x in raw if str(x).strip()]
        return []
    text = "" if raw is None else str(raw).strip()
    if key == "bgm_user_agent" and not text:
        return generate_default_bgm_user_agent()
    return text


def apply_setting_value(cfg: Settings, key: str, raw: Any) -> Any:
    if key not in EDITABLE_SETTING_KEYS:
        return None
    coerced = _coerce_value(key, raw)
    setattr(cfg, key, coerced)
    if key == "p115_staging_cid":
        return str(coerced)
    return str(coerced) if isinstance(coerced, Path) else coerced


async def load_persisted_settings(session: AsyncSession, cfg: Settings) -> dict[str, Any]:
    """Load persisted settings from SQLite and apply onto the live Settings object."""
    rows = (await session.execute(select(AppSetting))).scalars().all()
    loaded: dict[str, Any] = {}
    for row in rows:
        if row.key not in EDITABLE_SETTING_KEYS:
            continue
        try:
            loaded[row.key] = apply_setting_value(cfg, row.key, row.value_json)
        except Exception as exc:
            logger.warning("Skipping invalid persisted setting %s=%r: %s", row.key, row.value_json, exc)

    # Ensure each deployment has its own isolated neutral Bangumi User-Agent persisted in SQLite.
    # Respect explicit custom env/DB values; auto-generate only when unset, generic default, or legacy default.
    current_ua = (cfg.bgm_user_agent or "").strip()
    if not current_ua or current_ua in (DEFAULT_BGM_USER_AGENT, LEGACY_DEFAULT_BGM_USER_AGENT):
        generated_ua = generate_default_bgm_user_agent()
        cfg.bgm_user_agent = generated_ua
        stmt = sqlite_insert(AppSetting).values(key="bgm_user_agent", value_json=generated_ua)
        stmt = stmt.on_conflict_do_update(
            index_elements=[AppSetting.key],
            set_={"value_json": generated_ua},
        )
        await session.execute(stmt)
        await session.commit()
        loaded["bgm_user_agent"] = generated_ua
        logger.info("Initialized per-instance Bangumi User-Agent: %s", generated_ua)

    return loaded


async def save_persisted_settings(
    session: AsyncSession,
    cfg: Settings,
    updates: dict[str, Any],
) -> dict[str, Any]:
    """Validate, apply in-memory, and persist runtime settings to SQLite."""
    for key, raw_val in updates.items():
        if key not in EDITABLE_SETTING_KEYS:
            continue
        stored_val = apply_setting_value(cfg, key, raw_val)
        stmt = sqlite_insert(AppSetting).values(key=key, value_json=stored_val)
        stmt = stmt.on_conflict_do_update(
            index_elements=[AppSetting.key],
            set_={"value_json": stored_val},
        )
        await session.execute(stmt)
    await session.commit()
    return serialize_settings(cfg)
