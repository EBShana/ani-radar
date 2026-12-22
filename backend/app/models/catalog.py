from __future__ import annotations

import enum
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class BgmSubject(Base):
    """Public Bangumi anime catalog cache (populated from bangumi/Archive + Bangumi API)."""

    __tablename__ = "bgm_subjects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(512), default="", index=True)
    name_cn: Mapped[str] = mapped_column(String(512), default="", index=True)
    aliases: Mapped[list[str]] = mapped_column(JSON, default=list)
    platform: Mapped[str] = mapped_column(String(64), default="", index=True)  # TV, 剧场版, OVA, WEB
    studio: Mapped[str] = mapped_column(String(255), default="", index=True)
    region: Mapped[str] = mapped_column(String(64), default="", index=True)
    air_date: Mapped[str] = mapped_column(String(32), default="", index=True)
    air_weekday: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1=Mon .. 7=Sun
    total_episodes: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[str] = mapped_column(Text, default="")
    score: Mapped[float] = mapped_column(Float, default=0.0)
    rank: Mapped[int] = mapped_column(Integer, default=0)
    nsfw: Mapped[bool] = mapped_column(Boolean, default=False)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    cover_url: Mapped[str] = mapped_column(String(1024), default="")
    source: Mapped[str] = mapped_column(String(16), default="archive")  # archive | api
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class BgmEpisode(Base):
    """Public Bangumi episode cache."""

    __tablename__ = "bgm_episodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    subject_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    # 0=本篇, 1=SP, 2=OP, 3=ED, 4=Trailer, 5=MAD, 6=Other
    ep_type: Mapped[int] = mapped_column(Integer, default=0, index=True)
    sort: Mapped[float] = mapped_column(Float, default=0.0)
    name: Mapped[str] = mapped_column(String(512), default="")
    name_cn: Mapped[str] = mapped_column(String(512), default="")
    air_date: Mapped[str] = mapped_column(String(32), default="")
    duration: Mapped[str] = mapped_column(String(64), default="")


class BgmRelation(Base):
    """Anime-to-anime subject relations from bangumi/Archive (sequel, prequel, spin-off, etc.)."""

    __tablename__ = "bgm_relations"
    __table_args__ = (
        UniqueConstraint(
            "subject_id",
            "related_subject_id",
            "relation_type",
            name="uq_bgm_relation_triple",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    subject_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    related_subject_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    relation_type: Mapped[int] = mapped_column(Integer, default=0)


class BgmSyncState(Base):
    """Singleton state table tracking bangumi/Archive sync status."""

    __tablename__ = "bgm_sync_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    archive_name: Mapped[str] = mapped_column(String(255), default="")
    archive_digest: Mapped[str] = mapped_column(String(128), default="")
    archive_updated_at: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(32), default="idle")  # idle|running|done|failed
    subjects_imported: Mapped[int] = mapped_column(Integer, default=0)
    episodes_imported: Mapped[int] = mapped_column(Integer, default=0)
    relations_imported: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str] = mapped_column(Text, default="")
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EpisodeStatus(str, enum.Enum):
    MISSING = "missing"
    GRABBED = "grabbed"
    AVAILABLE = "available"


class Series(Base):
    """User-managed anime subscription (isolated from public bgm_* cache overwrites)."""

    __tablename__ = "series"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bangumi_id: Mapped[int] = mapped_column(Integer, unique=True, index=True, nullable=False)
    tmdb_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    original_title: Mapped[str] = mapped_column(String(512), default="")
    cover_url: Mapped[str] = mapped_column(String(1024), default="")
    media_type: Mapped[str] = mapped_column(String(16), default="tv")  # tv | movie
    season: Mapped[int] = mapped_column(Integer, default=1)
    monitored: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    air_date: Mapped[str] = mapped_column(String(32), default="")
    total_episodes: Mapped[int] = mapped_column(Integer, default=0)

    # Anime Renamer target overrides
    preset_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    downloader_type: Mapped[str] = mapped_column(String(32), default="p115")
    group_id: Mapped[str] = mapped_column(String(64), default="")
    target_dir: Mapped[str] = mapped_column(String(1024), default="")
    naming_preset_id: Mapped[str] = mapped_column(String(64), default="")
    transfer_mode: Mapped[str] = mapped_column(String(16), default="move")

    # Resource search & filtering hints
    mikan_bangumi_id: Mapped[str] = mapped_column(String(64), default="")
    mikan_subgroup_id: Mapped[str] = mapped_column(String(64), default="")
    mikan_subgroups: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    search_keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    filter_rules: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # Locked preferred subgroup chosen from the first-found top-priority preferred subgroup
    locked_subgroup: Mapped[str] = mapped_column(String(128), default="")

    # Subscribe mode & BD upgrade tracking
    # subscribe_mode: "web_only" | "web_and_bd" | "bd_prefer" | "bd_only"
    subscribe_mode: Mapped[str] = mapped_column(String(16), default="web_only")
    bd_upgrade_rule_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # bd_status: "disabled" | "waiting_air" | "searching" | "upgradable" | "completed" | "dormant"
    bd_status: Mapped[str] = mapped_column(String(16), default="disabled", index=True)
    bd_subgroup: Mapped[str] = mapped_column(String(128), default="")
    bd_subgroup_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bd_last_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    bd_next_check_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    bd_empty_checks: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class SeriesEpisode(Base):
    """Per-episode tracking inside a subscribed Series.

    Status becomes `available` ONLY when Anime Renamer confirms standardized output targets.
    """

    __tablename__ = "series_episodes"
    __table_args__ = (
        UniqueConstraint("series_id", "season", "ep_number", "ep_type", name="uq_series_ep"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    series_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("series.id", ondelete="CASCADE"), index=True, nullable=False
    )
    bgm_episode_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    season: Mapped[int] = mapped_column(Integer, default=1)
    ep_number: Mapped[int] = mapped_column(Integer, nullable=False)
    ep_type: Mapped[int] = mapped_column(Integer, default=0)  # 0=main, 1=SP
    title: Mapped[str] = mapped_column(String(512), default="")
    air_date: Mapped[str] = mapped_column(String(32), default="")
    status: Mapped[EpisodeStatus] = mapped_column(
        String(16), default=EpisodeStatus.MISSING, index=True
    )
    file_path: Mapped[str] = mapped_column(String(1024), default="")
    renamer_operation_id: Mapped[str] = mapped_column(String(128), default="", index=True)
    subgroup: Mapped[str] = mapped_column(String(128), default="")
    subgroup_tier: Mapped[str] = mapped_column(String(16), default="")  # preferred | fallback | ""
    source_tier: Mapped[str] = mapped_column(String(16), default="")  # "" | web | bd
    release_version: Mapped[int] = mapped_column(Integer, default=1)
    qb_info_hash: Mapped[str] = mapped_column(String(128), default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class IndexerConfig(Base):
    """Configured resource channel (Mikan RSS, DMHY, Nyaa, generic RSS/Torznab)."""

    __tablename__ = "indexer_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    indexer_type: Mapped[str] = mapped_column(String(32), nullable=False)  # mikan|dmhy|nyaa|rss
    base_url: Mapped[str] = mapped_column(String(1024), default="")
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    poll_interval_seconds: Mapped[int] = mapped_column(Integer, default=900)
    last_polled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SeenRelease(Base):
    """Deduplication log for RSS/search releases already inspected or grabbed."""

    __tablename__ = "seen_releases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    guid: Mapped[str] = mapped_column(String(512), unique=True, index=True, nullable=False)
    info_hash: Mapped[str] = mapped_column(String(128), default="", index=True)
    indexer_name: Mapped[str] = mapped_column(String(128), default="")
    title: Mapped[str] = mapped_column(String(1024), default="")
    download_url: Mapped[str] = mapped_column(Text, default="")
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    series_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    task_id: Mapped[str] = mapped_column(String(64), default="")
    grabbed: Mapped[bool] = mapped_column(Boolean, default=False)
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AppSetting(Base):
    """Persistent runtime configuration key-value store edited via Web UI."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value_json: Mapped[Any] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class SubscriptionPreset(Base):
    """Reusable subscription rule preset bundling downloader, Renamer target, channels, and filter rules."""

    __tablename__ = "subscription_presets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(String(512), default="")
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, index=True)

    # Download & Anime Renamer delivery settings
    downloader_type: Mapped[str] = mapped_column(String(32), default="p115")  # p115 | qbittorrent
    transfer_mode: Mapped[str] = mapped_column(String(16), default="move")    # move | hardlink
    target_dir: Mapped[str] = mapped_column(String(1024), default="")
    group_id: Mapped[str] = mapped_column(String(64), default="")
    naming_preset_id: Mapped[str] = mapped_column(String(64), default="")
    scrape: Mapped[bool] = mapped_column(Boolean, default=True)
    conflict_policy: Mapped[str] = mapped_column(String(32), default="")

    # Indexer channels & release filter/scoring rules
    channels: Mapped[list[str]] = mapped_column(JSON, default=lambda: ["mikan", "dmhy", "nyaa"])
    preferred_subgroups: Mapped[list[str]] = mapped_column(JSON, default=list)
    fallback_subgroups: Mapped[list[str]] = mapped_column(JSON, default=list)
    allow_any_fallback: Mapped[bool] = mapped_column(Boolean, default=False)
    prefer_batch: Mapped[bool] = mapped_column(Boolean, default=False)
    include_keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    exclude_keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    preferred_resolutions: Mapped[list[str]] = mapped_column(
        JSON, default=lambda: ["1080p", "2160p", "720p"]
    )
    preferred_languages: Mapped[list[str]] = mapped_column(
        JSON, default=lambda: ["CHS", "Bilingual"]
    )
    min_size_mb: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_size_mb: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Integration with BD upgrade rules ("web_only" | "web_and_bd" | "bd_prefer" | "bd_only")
    subscribe_mode: Mapped[str] = mapped_column(String(16), default="web_only")
    bd_upgrade_rule_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class AutoSubscribeRule(Base):
    """Rule that automatically subscribes matching Bangumi catalog anime using a chosen preset."""

    __tablename__ = "auto_subscribe_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(String(512), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)

    # Matching criteria against `bgm_subjects`
    year: Mapped[str] = mapped_column(String(32), default="")  # "", "current_year", "2026", "2020s"
    season: Mapped[str] = mapped_column(String(16), default="")  # "", "winter", "spring", "summer", "fall"
    air_date_from: Mapped[str] = mapped_column(String(32), default="")  # e.g. "2026-01-01"
    regions: Mapped[list[str]] = mapped_column(JSON, default=list)
    platforms: Mapped[list[str]] = mapped_column(JSON, default=list)
    studios: Mapped[list[str]] = mapped_column(JSON, default=list)
    include_tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    tag_match_mode: Mapped[str] = mapped_column(String(8), default="any")  # any | all
    exclude_tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    include_keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    exclude_keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    min_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    hide_nsfw: Mapped[bool] = mapped_column(Boolean, default=True)

    # Subscription action
    preset_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    preferred_subgroups: Mapped[list[str]] = mapped_column(JSON, default=list)
    fallback_subgroups: Mapped[list[str]] = mapped_column(JSON, default=list)
    allow_any_fallback: Mapped[bool] = mapped_column(Boolean, default=False)
    prefer_batch: Mapped[bool] = mapped_column(Boolean, default=False)
    max_per_run: Mapped[int] = mapped_column(Integer, default=20)

    # Execution stats
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_matched_count: Mapped[int] = mapped_column(Integer, default=0)
    total_subscribed_count: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class BdUpgradeRule(Base):
    """Reusable Blu-ray full-season batch upgrade profile supporting multi-rank subgroup upgrades,
    keyword constraints, independent downloader/workflow overrides, old qB torrent cleanup,
    and stepped backoff scheduling."""

    __tablename__ = "bd_upgrade_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(String(512), default="")

    # Ordered BD release groups (index 0 = highest rank; higher rank upgrades lower rank)
    preferred_subgroups: Mapped[list[str]] = mapped_column(JSON, default=list)
    allow_any_fallback: Mapped[bool] = mapped_column(Boolean, default=False)
    include_keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    exclude_keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    preferred_resolutions: Mapped[list[str]] = mapped_column(
        JSON, default=lambda: ["1080p", "2160p"]
    )
    channels: Mapped[list[str]] = mapped_column(JSON, default=lambda: ["mikan", "dmhy", "nyaa"])

    # Independent delivery overrides (empty string = inherit series/global defaults)
    downloader_type: Mapped[str] = mapped_column(String(32), default="")  # "" | p115 | qbittorrent
    transfer_mode: Mapped[str] = mapped_column(String(16), default="")  # "" | move | hardlink
    target_dir: Mapped[str] = mapped_column(String(1024), default="")
    naming_preset_id: Mapped[str] = mapped_column(String(64), default="")

    # Cleanup & stepped backoff settings
    delete_old_qb_torrents: Mapped[bool] = mapped_column(Boolean, default=True)
    max_backoff_days: Mapped[int] = mapped_column(Integer, default=90)
    dormant_after_empty_checks: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class DiscoveredSubgroup(Base):
    """Subgroups passively harvested from RSS polling and indexer searches to supplement built-in groups."""

    __tablename__ = "discovered_subgroups"

    name: Mapped[str] = mapped_column(String(128), primary_key=True)
    aliases: Mapped[list[str]] = mapped_column(JSON, default=list)
    category: Mapped[str] = mapped_column(String(16), default="web")  # web | bd | both
    seen_count: Mapped[int] = mapped_column(Integer, default=1)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
