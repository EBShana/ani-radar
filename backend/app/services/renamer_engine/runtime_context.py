from __future__ import annotations

from pathlib import Path
from typing import Any

from app.core.config import Settings, settings as global_settings
from app.services.renamer_engine.lexicon import (
    DEFAULT_GENERIC_DIR_NAMES,
    DEFAULT_SPECIAL_DIR_NAMES,
    DEFAULT_SPECIALS_DIR_NAME,
)

DEFAULT_TEMPLATES: dict[str, dict[str, str]] = {
    "episode": {
        "pattern": "{series} - S{season:02}E{episode:02} [{resolution}] [v{version}]",
        "output_mode": "filename",
    },
    "special": {
        "pattern": "{series} - {source_season} {special_type}{special_no}[v{version}]",
        "output_mode": "filename",
    },
    "movie": {
        "pattern": "{series} ({year})",
        "output_mode": "filename",
    },
}

DEFAULT_NAMING_OPTIONS: dict[str, Any] = {
    "subtitle_mode": "follow",
    "auto_append_ext": True,
    "auto_episode_padding": True,
    "max_filename_bytes": 240,
    "forbidden_chars": '<>:"/\\|?*',
    "show_folder_template": "{series} ({year})",
    "season_folder_template": "Season {season:02}",
    "specials_dir": DEFAULT_SPECIALS_DIR_NAME,
    "preserve_structure": False,
    "movie_layout": "folder",
    "special_folder_suffix": "{name} {source_season}",
    "default_season": 1,
    "special_season_zero": True,
    "ova_policy": "move",
    "special_video_policy": "root",
    "special_folder_conflict": "season",
}

NAMING_OPTION_TO_SETTING: dict[str, str] = {
    "subtitle_mode": "naming.subtitle_mode",
    "auto_append_ext": "naming.auto_append_ext",
    "auto_episode_padding": "naming.auto_episode_padding",
    "max_filename_bytes": "naming.max_filename_bytes",
    "forbidden_chars": "naming.forbidden_chars",
    "show_folder_template": "naming.show_folder_template",
    "season_folder_template": "naming.season_folder_template",
    "specials_dir": "naming.specials_dir",
    "preserve_structure": "naming.preserve_structure",
    "movie_layout": "naming.movie_layout",
    "special_folder_suffix": "naming.special_folder_suffix",
    "default_season": "parse.default_season",
    "special_season_zero": "parse.special_season_zero",
    "ova_policy": "parse.ova_policy",
    "special_video_policy": "execution.special_video_policy",
    "special_folder_conflict": "execution.special_folder_conflict",
}

SEED_NAMING_PRESETS: list[dict[str, Any]] = [
    {
        "id": "preset-simple",
        "name": "简洁命名",
        "is_default": True,
        "library_profile": "generic",
        "templates": DEFAULT_TEMPLATES,
        "options": dict(DEFAULT_NAMING_OPTIONS),
    },
    {
        "id": "preset-technical",
        "name": "保留技术信息",
        "is_default": False,
        "library_profile": "generic",
        "templates": {
            "episode": {
                "pattern": "[{group}] {series} - S{season:02}E{episode:02} [{resolution}][{codec}]",
                "output_mode": "filename",
            },
            "special": {
                "pattern": "[{group}] {series} - {source_season} {special_type}{special_no}[v{version}] [{resolution}]",
                "output_mode": "filename",
            },
            "movie": {
                "pattern": "[{group}] {series} ({year}) [{resolution}][{codec}]",
                "output_mode": "filename",
            },
        },
        "options": dict(DEFAULT_NAMING_OPTIONS),
    },
    {
        "id": "preset-jellyfin",
        "name": "Jellyfin 媒体库目录",
        "is_default": False,
        "library_profile": "jellyfin",
        "templates": {
            "episode": {
                "pattern": "{series} - S{season:02}E{episode:02} [{resolution}] [v{version}]",
                "output_mode": "filename",
            },
            "special": {
                "pattern": "{series} - {source_season} {special_type}{special_no}[v{version}]",
                "output_mode": "filename",
            },
            "movie": {
                "pattern": "{series} ({year})",
                "output_mode": "filename",
            },
        },
        "options": dict(DEFAULT_NAMING_OPTIONS),
    },
]


def is_under(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def get_media_root(cfg: Settings | None = None) -> Path:
    active = cfg or global_settings
    return Path(active.media_root).expanduser().resolve()


def normalize_naming_options(options: dict[str, Any] | None) -> dict[str, Any]:
    out = dict(DEFAULT_NAMING_OPTIONS)
    if not isinstance(options, dict):
        return out
    for key, default in DEFAULT_NAMING_OPTIONS.items():
        if key not in options or options[key] is None:
            continue
        val = options[key]
        if isinstance(default, bool):
            out[key] = bool(val)
        elif isinstance(default, int):
            try:
                out[key] = int(val)
            except (TypeError, ValueError):
                pass
        else:
            text = str(val)
            out[key] = text if text.strip() or not default else default
    return out


def normalize_templates(templates: dict[str, Any] | None) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for kind in ("episode", "special", "movie"):
        base = DEFAULT_TEMPLATES[kind]
        raw = templates.get(kind) if isinstance(templates, dict) else None
        if isinstance(raw, dict):
            pat = str(raw.get("pattern") or base["pattern"]).strip()[:2000]
            out[kind] = {"pattern": pat or base["pattern"], "output_mode": "filename"}
        elif isinstance(raw, str) and raw.strip():
            out[kind] = {"pattern": raw.strip()[:2000], "output_mode": "filename"}
        else:
            out[kind] = dict(base)
    return out


def build_engine_settings(
    cfg: Settings | None = None,
    naming_options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Translate Ani-Radar Settings + NamingPreset.options into the engine settings dictionary."""
    active = cfg or global_settings
    opts = normalize_naming_options(naming_options)

    result: dict[str, Any] = {
        # Parse & scanning
        "parse.default_season": opts["default_season"],
        "parse.special_season_zero": opts["special_season_zero"],
        "parse.generic_dir_names": DEFAULT_GENERIC_DIR_NAMES,
        "parse.min_title_length": 2,
        "parse.scan_all_files": bool(active.renamer_scan_all_files),
        "parse.ignore_special_dirs": bool(active.renamer_ignore_special_dirs),
        "parse.ova_policy": opts["ova_policy"],
        "parse.special_dir_names": str(
            active.renamer_special_dir_names or DEFAULT_SPECIAL_DIR_NAMES
        ),
        "parse.ignore_marker_files": str(
            active.renamer_ignore_marker_files or ".ignore,.nomedia"
        ),
        "parse.write_ignore_markers": bool(active.renamer_write_ignore_markers),
        "parse.max_files": 20000,
        # Naming & layout (from NamingPreset.options)
        "naming.subtitle_mode": opts["subtitle_mode"],
        "naming.auto_append_ext": opts["auto_append_ext"],
        "naming.auto_episode_padding": opts["auto_episode_padding"],
        "naming.max_filename_bytes": opts["max_filename_bytes"],
        "naming.forbidden_chars": opts["forbidden_chars"],
        "naming.show_folder_template": opts["show_folder_template"],
        "naming.season_folder_template": opts["season_folder_template"],
        "naming.specials_dir": opts["specials_dir"],
        "naming.preserve_structure": opts["preserve_structure"],
        "naming.movie_layout": opts["movie_layout"],
        "naming.special_folder_suffix": opts["special_folder_suffix"],
        # Providers (reusing Ani-Radar's proxy and Bangumi token!)
        "providers.proxy_url": str(active.indexer_proxy or ""),
        "providers.tmdb_api_key": str(active.tmdb_api_key or ""),
        "providers.tmdb_lang": str(active.tmdb_lang or "zh-CN"),
        "providers.bangumi_token": str(active.bgm_access_token or ""),
        "metadata.name_language_order": str(active.name_language_order or "cn_tw_jp_en"),
        # Execution & throttling
        "execution.conflict_policy": str(active.renamer_default_conflict_policy or "skip"),
        "execution.transfer_mode": str(active.p115_default_transfer_mode or "move"),
        "execution.keep_empty_dirs": bool(active.renamer_keep_empty_dirs),
        "execution.asset_policy": str(active.renamer_asset_policy or "move"),
        "execution.special_video_policy": opts["special_video_policy"],
        "execution.special_folder_conflict": opts["special_folder_conflict"],
        "execution.network_drive_mode": bool(active.renamer_network_drive_mode),
        "execution.network_drive_paths": str(active.renamer_network_drive_paths or ""),
        "execution.item_delay_ms": int(active.renamer_item_delay_ms or 0),
        "execution.scan_dir_delay_ms": int(active.renamer_scan_dir_delay_ms or 0),
        "execution.workflow_force_network_drive": False,
        # Scraper
        "scraper.enabled": bool(active.renamer_scraper_enabled),
        "scraper.write_nfo": bool(active.renamer_scraper_write_nfo),
        "scraper.source_title": str(active.renamer_scraper_source_title or "tmdb_first"),
        "scraper.source_overview": str(active.renamer_scraper_source_overview or "bangumi_first"),
        "scraper.source_episodes": str(active.renamer_scraper_source_episodes or "bangumi_first"),
        "scraper.source_rating": str(active.renamer_scraper_source_rating or "bangumi_first"),
        "scraper.source_tags": str(active.renamer_scraper_source_tags or "merge"),
        "scraper.source_credits": str(active.renamer_scraper_source_credits or "bangumi_first"),
        "scraper.download_poster": bool(active.renamer_scraper_download_poster),
        "scraper.source_poster": str(active.renamer_scraper_source_poster or "tmdb_first"),
        "scraper.download_season_poster": bool(active.renamer_scraper_download_season_poster),
        "scraper.source_season_poster": str(
            active.renamer_scraper_source_season_poster or "tmdb_first"
        ),
        "scraper.download_fanart": bool(active.renamer_scraper_download_fanart),
        "scraper.download_episode_thumb": bool(active.renamer_scraper_download_episode_thumb),
        "scraper.overwrite_existing": bool(active.renamer_scraper_overwrite_existing),
        "scraper.write_delay_ms": int(active.renamer_scraper_write_delay_ms or 0),
        "scraper.write_concurrency": int(active.renamer_scraper_write_concurrency or 1),
    }
    return result


def load_settings() -> dict[str, Any]:
    """Compatibility shim for ported metadata/preview helpers."""
    return build_engine_settings(global_settings)


def get_fallback_preset() -> dict[str, Any]:
    return dict(SEED_NAMING_PRESETS[0])
