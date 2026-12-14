from __future__ import annotations

import enum
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TaskStatus(str, enum.Enum):
    """Lifecycle of a download-to-ingest task tracked by a fixed external_ref."""

    PENDING = "pending"                  # Created locally, not yet sent to downloader
    SUBMITTED = "submitted"              # Sent to 115/BT downloader, awaiting progress
    DOWNLOADING = "downloading"          # Cloud/BT downloading in progress
    CLOUD_COMPLETED = "cloud_completed"  # 115 reports finished + files confirmed in staging CID
    WAITING_MOUNT = "waiting_mount"      # Waiting for local FUSE/CD2 mount path to become visible & stable
    INGESTING = "ingesting"              # Submitted to Anime Renamer (/api/integration/ingest), waiting callback
    DONE = "done"                        # Anime Renamer finished cleanly
    CONFLICT = "conflict"                # Anime Renamer reported target conflict
    PARTIAL = "partial"                  # Anime Renamer reported partial failure
    FAILED = "failed"                    # Download, mount timeout, or ingest failed
    UNDONE = "undone"                    # Rolled back via Anime Renamer /api/history/{operation_id}/undo


TERMINAL_STATUSES = {
    TaskStatus.DONE,
    TaskStatus.CONFLICT,
    TaskStatus.PARTIAL,
    TaskStatus.FAILED,
    TaskStatus.UNDONE,
}


class DownloadTask(Base):
    """Fixed-ID correlation record spanning acquisition -> 115 offline -> Anime Renamer -> callback."""

    __tablename__ = "download_tasks"

    # Fixed correlation ID sent as Anime Renamer's `external_ref` and used as the 115 staging folder name
    id: Mapped[str] = mapped_column(String(64), primary_key=True)

    # Downloader metadata
    downloader_type: Mapped[str] = mapped_column(String(32), default="p115", index=True)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    source_title: Mapped[str] = mapped_column(String(512), default="")
    info_hash: Mapped[str] = mapped_column(String(128), default="", index=True)

    # 115 staging directory isolation
    staging_parent_cid: Mapped[int] = mapped_column(Integer, default=0)
    staging_folder_cid: Mapped[int] = mapped_column(Integer, default=0)
    staging_folder_name: Mapped[str] = mapped_column(String(255), default="")
    # Path passed to built-in renamer (relative to MEDIA_ROOT)
    ingest_relative_path: Mapped[str] = mapped_column(String(1024), default="")
    # Optional explicit file paths (relative to MEDIA_ROOT) for rootless multi-file BT torrents
    ingest_explicit_files: Mapped[list[str]] = mapped_column(JSON, default=list)

    # Work identification bound upfront (never guessed from messy download filenames)
    series_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    bangumi_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    tmdb_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    media_type: Mapped[str] = mapped_column(String(16), default="")
    season: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Built-in renamer ingest options
    target_dir: Mapped[str] = mapped_column(String(1024), default="")
    naming_preset_id: Mapped[str] = mapped_column(String(64), default="")
    transfer_mode: Mapped[str] = mapped_column(String(16), default="")
    scrape: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)
    conflict_policy: Mapped[str] = mapped_column(String(32), default="")

    # Two-tier subgroup & BD upgrade tracking
    subgroup: Mapped[str] = mapped_column(String(128), default="")
    subgroup_tier: Mapped[str] = mapped_column(String(16), default="")
    release_version: Mapped[int] = mapped_column(Integer, default=1)
    is_upgrade: Mapped[bool] = mapped_column(Boolean, default=False)
    upgrade_kind: Mapped[str] = mapped_column(String(16), default="")  # "" | "subgroup" | "version" | "bd"
    bd_subgroup_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    replaces_file_paths: Mapped[list[str]] = mapped_column(JSON, default=list)
    replaces_qb_hashes: Mapped[list[str]] = mapped_column(JSON, default=list)
    delete_old_qb_torrents: Mapped[bool] = mapped_column(Boolean, default=False)

    # Progress & state machine
    status: Mapped[TaskStatus] = mapped_column(
        String(32), default=TaskStatus.PENDING, index=True
    )
    download_progress: Mapped[float] = mapped_column(Float, default=0.0)
    cloud_file_count: Mapped[int] = mapped_column(Integer, default=0)
    mount_stable_hits: Mapped[int] = mapped_column(Integer, default=0)
    mount_last_signature: Mapped[str] = mapped_column(String(255), default="")
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cloud_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Anime Renamer tracking & returned standard results (Single Source of Truth)
    renamer_job_id: Mapped[str] = mapped_column(String(128), default="", index=True)
    renamer_operation_id: Mapped[str] = mapped_column(String(128), default="", index=True)
    renamer_scan_id: Mapped[str] = mapped_column(String(128), default="")
    renamer_status: Mapped[str] = mapped_column(String(32), default="")
    renamer_message: Mapped[str] = mapped_column(Text, default="")
    renamer_work: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    renamer_counts: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    renamer_scrape: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # Standardized files returned by Anime Renamer (`targets`)
    ingested_targets: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    # Parsed standard episode keys from ingested_targets (e.g. ["S01E01", "S01E02"])
    ingested_episodes: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)

    error_message: Mapped[str] = mapped_column(Text, default="")
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
