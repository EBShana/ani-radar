from __future__ import annotations

import enum
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


class CloudDownloadState(str, enum.Enum):
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    COMPLETED = "completed"
    FAILED = "failed"
    NOT_FOUND = "not_found"


@dataclass(slots=True)
class SubmittedDownload:
    info_hash: str
    staging_parent_cid: int
    staging_folder_cid: int
    staging_folder_name: str
    ingest_relative_path: str
    raw_response: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class DownloadPollResult:
    state: CloudDownloadState
    progress: float = 0.0
    file_count: int = 0
    task_name: str = ""
    error_message: str = ""
    raw_task: dict[str, Any] = field(default_factory=dict)
    resolved_ingest_path: str = ""
    resolved_files: list[str] | None = None


class BaseDownloader(ABC):
    """Unified downloader abstraction for 115 Cloud Drive and future BT clients."""

    @abstractmethod
    async def check_connection(self) -> dict[str, Any]:
        """Verify credentials and return basic account/client info."""

    @abstractmethod
    async def submit(self, task_id: str, url: str) -> SubmittedDownload:
        """Prepare isolated staging location and submit a download task."""

    @abstractmethod
    async def poll(
        self,
        *,
        info_hash: str,
        source_url: str,
        staging_folder_cid: int,
    ) -> DownloadPollResult:
        """Check whether the download task has completed and files have landed."""

    @abstractmethod
    async def cleanup_after_ingest(
        self,
        *,
        info_hash: str,
        staging_folder_cid: int,
        delete_empty_folder: bool = True,
        delete_task_record: bool = False,
    ) -> None:
        """Optional post-ingest cleanup (only removes empty staging folder / task history)."""
