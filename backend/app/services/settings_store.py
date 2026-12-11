from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.catalog import AppSetting

logger = logging.getLogger(__name__)

# Every runtime-editable field exposed to the Web UI and persisted in SQLite `app_settings`
EDITABLE_SETTING_KEYS: tuple[str, ...] = (
    # General / Shared Paths
    "media_root",
    "webhook_base_url",
    "default_downloader_type",
    # 115 Cloud Drive
    "p115_staging_cid",
    "p115_staging_relative_path",
    "p115_default_target_dir",
    "p115_default_transfer_mode",
    "p115_workflow_preset_id",
    "p115_poll_interval_seconds",
    "p115_check_mount_readiness",
    "p115_mount_stable_checks",
    "p115_mount_wait_timeout_seconds",
    "p115_download_timeout_seconds",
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
    "qb_workflow_preset_id",
    # Anime Renamer Integration
    "anime_renamer_base_url",
    "anime_renamer_api_key",
    "anime_renamer_default_group_id",
    "anime_renamer_default_workflow_preset_id",
    "anime_renamer_default_naming_preset_id",
    "anime_renamer_default_scrape",
    "anime_renamer_default_conflict_policy",
    "anime_renamer_reconcile_interval_seconds",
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


def serialize_settings(cfg: Settings) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in EDITABLE_SETTING_KEYS:
        val = getattr(cfg, key)
        out[key] = str(val) if isinstance(val, Path) else val
    return out


def _coerce_value(key: str, raw: Any) -> Any:
    if key == "media_root":
        return Path(str(raw).strip() or "/media")
    if key in (
        "p115_staging_cid",
        "p115_poll_interval_seconds",
        "p115_mount_stable_checks",
        "p115_mount_wait_timeout_seconds",
        "p115_download_timeout_seconds",
        "anime_renamer_reconcile_interval_seconds",
        "bgm_calendar_sync_hours",
        "rss_auto_poll_interval_minutes",
    ):
        return int(raw)
    if key in ("indexer_timeout_seconds", "bgm_cover_crawl_interval_seconds"):
        return float(raw)
    if key in ("default_min_size_mb", "default_max_size_mb"):
        if raw in (None, ""):
            return None
        return float(raw)
    if key == "anime_renamer_default_scrape":
        if raw in (None, ""):
            return None
        if isinstance(raw, str):
            low = raw.strip().lower()
            if low in ("true", "1", "yes"):
                return True
            if low in ("false", "0", "no"):
                return False
            return None
        return bool(raw)
    if key in (
        "p115_check_mount_readiness",
        "p115_cleanup_staging_dir_on_done",
        "p115_cleanup_offline_record_on_done",
        "rss_auto_poll_enabled",
        "bgm_cover_crawl_enabled",
    ):
        return bool(raw)
    if key in (
        "rss_default_channels",
        "default_preferred_subgroups",
        "default_include_keywords",
        "default_exclude_keywords",
        "default_preferred_resolutions",
    ):
        if isinstance(raw, str):
            return [s.strip() for s in raw.split(",") if s.strip()]
        if isinstance(raw, list):
            return [str(s).strip() for s in raw if str(s).strip()]
        return []
    return str(raw).strip() if isinstance(raw, str) else raw


def apply_updates_to_settings(cfg: Settings, updates: dict[str, Any]) -> dict[str, Any]:
    """Validate and apply updates onto the live Settings object in-place."""
    applied: dict[str, Any] = {}
    for key, raw_val in updates.items():
        if key not in EDITABLE_SETTING_KEYS:
            continue
        coerced = _coerce_value(key, raw_val)
        # Enforce sane minimums on intervals/counts
        if key == "p115_poll_interval_seconds":
            coerced = max(5, coerced)
        elif key == "p115_mount_stable_checks":
            coerced = max(1, coerced)
        elif key == "p115_mount_wait_timeout_seconds":
            coerced = max(30, coerced)
        elif key == "p115_download_timeout_seconds":
            coerced = max(60, coerced)
        elif key == "bgm_calendar_sync_hours":
            coerced = max(1, coerced)
        elif key == "rss_auto_poll_interval_minutes":
            coerced = max(1, coerced)
        elif key == "indexer_timeout_seconds":
            coerced = max(3.0, coerced)
        elif key == "bgm_cover_crawl_interval_seconds":
            coerced = max(0.3, coerced)
        setattr(cfg, key, coerced)
        applied[key] = str(coerced) if isinstance(coerced, Path) else coerced
    return applied


async def load_persisted_settings(session: AsyncSession, cfg: Settings) -> dict[str, Any]:
    rows = list((await session.execute(select(AppSetting))).scalars().all())
    stored = {r.key: r.value_json for r in rows}
    if not stored:
        return {}
    return apply_updates_to_settings(cfg, stored)


async def save_persisted_settings(
    session: AsyncSession, cfg: Settings, updates: dict[str, Any]
) -> dict[str, Any]:
    applied = apply_updates_to_settings(cfg, updates)
    if not applied:
        return serialize_settings(cfg)

    rows = [{"key": k, "value_json": v} for k, v in applied.items()]
    stmt = sqlite_insert(AppSetting).values(rows)
    stmt = stmt.on_conflict_do_update(
        index_elements=[AppSetting.key],
        set_={"value_json": stmt.excluded.value_json},
    )
    await session.execute(stmt)
    await session.commit()
    logger.info("Persisted %d setting keys to SQLite: %s", len(applied), sorted(applied.keys()))
    return serialize_settings(cfg)
