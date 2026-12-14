from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class NamingPreset(Base):
    """Single-layer renaming template preset (templates + naming/layout options)."""

    __tablename__ = "naming_presets"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    library_profile: Mapped[str] = mapped_column(String(32), default="generic")
    # {"episode": {"pattern": ..., "output_mode": "filename"}, "special": ..., "movie": ...}
    templates: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # Naming/layout options (subtitle_mode, show_folder_template, season_folder_template, etc.)
    options: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class RenamerOperation(Base):
    """History record for a built-in rename/hardlink/scrape execution (supports undo & rescrape)."""

    __tablename__ = "renamer_operations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    series_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    bangumi_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    tmdb_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    work_title: Mapped[str] = mapped_column(String(512), default="")
    media_type: Mapped[str] = mapped_column(String(16), default="tv")

    preset_id: Mapped[str] = mapped_column(String(64), default="")
    preset_name: Mapped[str] = mapped_column(String(128), default="")
    source_path: Mapped[str] = mapped_column(String(1024), default="")
    target_dir: Mapped[str] = mapped_column(String(1024), default="")
    transfer_mode: Mapped[str] = mapped_column(String(16), default="move")
    conflict_policy: Mapped[str] = mapped_column(String(16), default="skip")

    # done | conflict | partial | failed | undone
    status: Mapped[str] = mapped_column(String(32), default="done", index=True)
    message: Mapped[str] = mapped_column(Text, default="")
    counts: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    scrape_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    scraped_files: Mapped[list[str]] = mapped_column(JSON, default=list)
    written_markers: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Cached metadata snapshot + show_root so rescrape can run without re-identifying
    meta_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    show_root: Mapped[str] = mapped_column(String(1024), default="")

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class RenamerOperationItem(Base):
    """Per-file movement / hardlink record within a RenamerOperation (used for undo & audit)."""

    __tablename__ = "renamer_operation_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    operation_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("renamer_operations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, default=1)
    category: Mapped[str] = mapped_column(String(32), default="video")  # video|subtitle|asset|folder
    kind: Mapped[str] = mapped_column(String(32), default="episode")    # episode|special|movie
    season: Mapped[int | None] = mapped_column(Integer, nullable=True)
    episode: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ep_title: Mapped[str] = mapped_column(String(512), default="")
    original_path: Mapped[str] = mapped_column(String(1024), default="")
    target_path: Mapped[str] = mapped_column(String(1024), default="")
    status: Mapped[str] = mapped_column(String(32), default="done")  # done|skipped|failed|conflict|undone
    message: Mapped[str] = mapped_column(Text, default="")
