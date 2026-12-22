from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class BgmSubjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    name_cn: str
    aliases: list[str]
    platform: str
    studio: str = ""
    region: str = ""
    air_date: str
    air_weekday: int | None
    total_episodes: int
    summary: str
    score: float
    rank: int
    nsfw: bool
    tags: list[str]
    cover_url: str
    source: str


class BgmEpisodeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    subject_id: int
    ep_type: int
    sort: float
    name: str
    name_cn: str
    air_date: str
    duration: str


class BgmSyncStateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    archive_name: str
    archive_digest: str
    archive_updated_at: str
    status: str
    subjects_imported: int
    episodes_imported: int
    relations_imported: int
    error_message: str
    last_synced_at: datetime | None


class SubscribeSeriesRequest(BaseModel):
    bangumi_id: int
    tmdb_id: int | None = None
    season: int = Field(default=1, ge=0)
    media_type: Literal["", "tv", "movie"] = ""
    preset_id: int | None = None
    downloader_type: Literal["", "p115", "qbittorrent"] = ""
    target_dir: str = ""
    naming_preset_id: str = ""
    transfer_mode: Literal["", "move", "hardlink"] = ""
    mikan_bangumi_id: str = ""
    search_keywords: list[str] | None = None
    filter_rules: dict[str, Any] | None = None
    subscribe_mode: Literal["", "web_only", "web_and_bd", "bd_prefer", "bd_only"] = ""
    bd_upgrade_rule_id: int | None = None


class BatchSubscribeSeriesRequest(BaseModel):
    bangumi_ids: list[int] = Field(..., min_length=1, max_length=1000)
    preset_id: int | None = None
    season: int = Field(default=1, ge=0)
    filter_rules: dict[str, Any] | None = None
    subscribe_mode: Literal["", "web_only", "web_and_bd", "bd_prefer", "bd_only"] = ""
    bd_upgrade_rule_id: int | None = None


class BatchDeleteSeriesRequest(BaseModel):
    series_ids: list[int] = Field(..., min_length=1, max_length=1000)
    delete_files: bool = False


class BatchUpdateSeriesRequest(BaseModel):
    series_ids: list[int] = Field(..., min_length=1, max_length=1000)
    apply_preset_id: int | None = None
    monitored: bool | None = None
    downloader_type: Literal["p115", "qbittorrent"] | None = None
    subscribe_mode: Literal["web_only", "web_and_bd", "bd_prefer", "bd_only"] | None = None
    bd_upgrade_rule_id: int | None = None
    clear_bd_upgrade_rule: bool = False


class UpdateSeriesRequest(BaseModel):
    tmdb_id: int | None = None
    season: int | None = Field(default=None, ge=0)
    media_type: Literal["tv", "movie"] | None = None
    monitored: bool | None = None
    preset_id: int | None = None
    downloader_type: Literal["p115", "qbittorrent"] | None = None
    target_dir: str | None = None
    naming_preset_id: str | None = None
    transfer_mode: Literal["", "move", "hardlink"] | None = None
    mikan_bangumi_id: str | None = None
    mikan_subgroup_id: str | None = None
    search_keywords: list[str] | None = None
    filter_rules: dict[str, Any] | None = None
    locked_subgroup: str | None = None
    subscribe_mode: Literal["web_only", "web_and_bd", "bd_prefer", "bd_only"] | None = None
    bd_upgrade_rule_id: int | None = None
    clear_bd_upgrade_rule: bool = False
    reset_bd_state: bool = False


class SeriesEpisodeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    series_id: int
    bgm_episode_id: int | None
    season: int
    ep_number: int
    ep_type: int
    title: str
    air_date: str
    status: str
    file_path: str
    renamer_operation_id: str
    subgroup: str = ""
    subgroup_tier: str = ""
    source_tier: str = ""
    release_version: int = 1
    qb_info_hash: str = ""


class SeriesResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    bangumi_id: int
    tmdb_id: int | None
    title: str
    original_title: str
    cover_url: str
    media_type: str
    season: int
    monitored: bool
    air_date: str
    total_episodes: int
    preset_id: int | None = None
    downloader_type: str = "p115"
    target_dir: str
    naming_preset_id: str
    transfer_mode: str
    mikan_bangumi_id: str
    mikan_subgroup_id: str = ""
    mikan_subgroups: list[dict[str, Any]] = Field(default_factory=list)
    search_keywords: list[str]
    filter_rules: dict[str, Any]
    locked_subgroup: str = ""
    subscribe_mode: str = "web_only"
    bd_upgrade_rule_id: int | None = None
    bd_status: str = "disabled"
    bd_subgroup: str = ""
    bd_subgroup_rank: int | None = None
    bd_last_checked_at: datetime | None = None
    bd_next_check_at: datetime | None = None
    bd_empty_checks: int = 0
    created_at: datetime
    updated_at: datetime
    episode_stats: dict[str, int] | None = None
    # Enriched catalog metadata from `bgm_subjects` for rich library filtering
    region: str = ""
    platform: str = ""
    studio: str = ""
    summary: str = ""
    tags: list[str] = Field(default_factory=list)
    score: float = 0.0
    rank: int = 0
    air_weekday: int | None = None


class GrabReleaseRequest(BaseModel):
    """One-click grab from indexer search/RSS straight into 115 or qBittorrent."""

    series_id: int | None = None
    downloader_type: Literal["", "p115", "qbittorrent"] = ""
    bangumi_id: int | None = None
    tmdb_id: int | None = None
    media_type: Literal["", "tv", "movie"] = ""
    season: int | None = Field(default=None, ge=0)
    title: str = ""
    guid: str = ""
    indexer_name: str = ""
    download_url: str = ""
    magnet_url: str = ""
    torrent_url: str = ""
    info_hash: str = ""
    size_bytes: int = 0


class CreateIndexerConfigRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    indexer_type: Literal["mikan", "dmhy", "nyaa", "rss"]
    base_url: str = ""
    config_json: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = True
    poll_interval_seconds: int = Field(default=900, ge=60)


class SubscriptionPresetPayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    description: str = ""
    is_default: bool = False
    downloader_type: Literal["p115", "qbittorrent"] = "p115"
    transfer_mode: Literal["", "move", "hardlink"] = "move"
    target_dir: str = ""
    naming_preset_id: str = ""
    scrape: bool = True
    conflict_policy: Literal["", "skip", "overwrite", "suffix"] = ""
    channels: list[str] = Field(default_factory=lambda: ["mikan", "dmhy", "nyaa"])
    preferred_subgroups: list[str] = Field(default_factory=list)
    fallback_subgroups: list[str] = Field(default_factory=list)
    allow_any_fallback: bool = False
    prefer_batch: bool = False
    include_keywords: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)
    preferred_resolutions: list[str] = Field(default_factory=lambda: ["1080p", "2160p", "720p"])
    preferred_languages: list[str] = Field(default_factory=lambda: ["CHS", "Bilingual"])
    min_size_mb: float | None = None
    max_size_mb: float | None = None
    subscribe_mode: Literal["web_only", "web_and_bd", "bd_prefer", "bd_only"] = "web_only"
    bd_upgrade_rule_id: int | None = None


class SubscriptionPresetResponse(SubscriptionPresetPayload):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    updated_at: datetime


class BdUpgradeRulePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    description: str = ""
    preferred_subgroups: list[str] = Field(default_factory=list)
    allow_any_fallback: bool = False
    include_keywords: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)
    preferred_resolutions: list[str] = Field(default_factory=lambda: ["1080p", "2160p"])
    channels: list[str] = Field(default_factory=lambda: ["mikan", "dmhy", "nyaa"])
    downloader_type: Literal["", "p115", "qbittorrent"] = ""
    transfer_mode: Literal["", "move", "hardlink"] = ""
    target_dir: str = ""
    naming_preset_id: str = ""
    delete_old_qb_torrents: bool = True
    max_backoff_days: int = Field(default=90, ge=1, le=365)
    dormant_after_empty_checks: int = Field(default=0, ge=0, le=500)


class BdUpgradeRuleResponse(BdUpgradeRulePayload):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    updated_at: datetime


class AutoSubscribeRulePayload(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    description: str = ""
    enabled: bool = True
    year: str = ""
    season: Literal["", "winter", "spring", "summer", "fall"] = ""
    air_date_from: str = ""
    regions: list[str] = Field(default_factory=list)
    platforms: list[str] = Field(default_factory=list)
    studios: list[str] = Field(default_factory=list)
    include_tags: list[str] = Field(default_factory=list)
    tag_match_mode: Literal["any", "all"] = "any"
    exclude_tags: list[str] = Field(default_factory=list)
    include_keywords: list[str] = Field(default_factory=list)
    exclude_keywords: list[str] = Field(default_factory=list)
    min_score: float | None = Field(default=None, ge=0.0, le=10.0)
    max_rank: int | None = Field(default=None, ge=1)
    hide_nsfw: bool = True
    preset_id: int | None = None
    preferred_subgroups: list[str] = Field(default_factory=list)
    fallback_subgroups: list[str] = Field(default_factory=list)
    allow_any_fallback: bool = False
    prefer_batch: bool = False
    max_per_run: int = Field(default=20, ge=1, le=200)


class AutoSubscribeRuleResponse(AutoSubscribeRulePayload):
    model_config = ConfigDict(from_attributes=True)

    id: int
    last_run_at: datetime | None
    last_matched_count: int
    total_subscribed_count: int
    created_at: datetime
    updated_at: datetime
