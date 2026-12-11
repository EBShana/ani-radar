from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.task import TaskStatus


class CreateOfflineTaskRequest(BaseModel):
    url: str = Field(..., min_length=4, description="磁力链、ed2k、HTTP/HTTPS 等下载链接")
    downloader_type: Literal["p115", "qbittorrent"] | None = Field(
        default=None, description="下载渠道：p115 或 qbittorrent，留空使用全局默认"
    )
    source_title: str = Field(default="", description="可选：资源原始标题，仅用于展示")
    series_id: int | None = Field(default=None, description="可选：关联的已订阅番剧 ID")
    bangumi_id: int | None = Field(default=None, description="Bangumi 条目 ID")
    tmdb_id: int | None = Field(default=None, description="TMDB 作品 ID")
    media_type: Literal["", "tv", "movie"] = Field(default="", description="作品类型，留空自动推断")
    season: int | None = Field(default=None, ge=0, description="季号")
    group_id: str = Field(default="", description="Anime Renamer 目录组 ID")
    target_dir: str = Field(default="", description="目标媒体库路径（相对 MEDIA_ROOT），留空用默认配置")
    workflow_preset_id: str = Field(
        default="", description="Anime Renamer 工作流预设 ID，留空跟随下载器/全局配置或 Renamer 默认"
    )
    naming_preset_id: str = Field(default="", description="Anime Renamer 命名预设 ID（留空跟随工作流预设）")
    transfer_mode: Literal["", "move", "hardlink"] | None = Field(
        default=None, description="整理模式；留空/None 跟随配置或工作流预设"
    )
    scrape: bool | None = Field(
        default=None, description="是否触发本地刮削；None 跟随工作流预设或默认配置"
    )
    conflict_policy: Literal["", "skip", "overwrite", "suffix"] = Field(default="")
    subgroup: str = Field(default="", description="发布字幕组名称")
    subgroup_tier: Literal["", "preferred", "fallback"] = Field(
        default="", description="字幕组层级：preferred(首选) / fallback(备选)"
    )
    is_upgrade: bool = Field(default=False, description="是否为洗版替换任务")
    upgrade_kind: Literal["", "subgroup", "bd"] = Field(
        default="", description="洗版类型：subgroup(字幕组洗版) / bd(BD全集洗版)"
    )
    bd_subgroup_rank: int | None = Field(
        default=None, description="BD洗版目标发布组顺位（0为最高顺位，999为兜底）"
    )
    replaces_file_paths: list[str] = Field(
        default_factory=list, description="洗版成功后需同步清理的旧文件路径"
    )
    replaces_qb_hashes: list[str] = Field(
        default_factory=list, description="洗版成功后需从 qBittorrent 删除的旧种子 info_hash 列表"
    )
    delete_old_qb_torrents: bool = Field(
        default=False, description="是否在洗版完成后自动删除旧 qBittorrent 种子及做种源文件"
    )

    @model_validator(mode="after")
    def validate_work_id(self) -> CreateOfflineTaskRequest:
        if self.bangumi_id is None and self.tmdb_id is None:
            raise ValueError("bangumi_id 和 tmdb_id 至少需要提供一个，以确保入库不混杂")
        return self


class DownloadTaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    downloader_type: str
    source_url: str
    source_title: str
    info_hash: str
    staging_parent_cid: int
    staging_folder_cid: int
    staging_folder_name: str
    ingest_relative_path: str
    series_id: int | None
    bangumi_id: int | None
    tmdb_id: int | None
    media_type: str
    season: int | None
    group_id: str
    target_dir: str
    workflow_preset_id: str = ""
    naming_preset_id: str
    transfer_mode: str
    scrape: bool | None
    conflict_policy: str
    subgroup: str = ""
    subgroup_tier: str = ""
    is_upgrade: bool = False
    upgrade_kind: str = ""
    bd_subgroup_rank: int | None = None
    replaces_file_paths: list[str] = Field(default_factory=list)
    replaces_qb_hashes: list[str] = Field(default_factory=list)
    delete_old_qb_torrents: bool = False
    status: TaskStatus
    download_progress: float
    cloud_file_count: int
    mount_stable_hits: int
    cloud_completed_at: datetime | None
    renamer_job_id: str
    renamer_operation_id: str
    renamer_scan_id: str
    renamer_status: str
    renamer_message: str
    renamer_work: dict[str, Any] | None
    renamer_counts: dict[str, Any] | None
    renamer_scrape: dict[str, Any] | None
    ingested_targets: list[dict[str, Any]] | None
    ingested_episodes: list[str] | None
    error_message: str
    created_at: datetime
    updated_at: datetime


class IngestTargetItem(BaseModel):
    original_path: str = ""
    target_path: str = ""
    category: str = ""
    status: str = ""
    message: str = ""
    season: int | None = None
    episode: int | None = None

    @field_validator("original_path", "target_path", "category", "status", "message", mode="before")
    @classmethod
    def _none_to_empty_str(cls, v: Any) -> str:
        return "" if v is None else str(v)


class AnimeRenamerWebhookPayload(BaseModel):
    """Webhook payload sent by Anime Renamer upon ingest completion.

    Supports both the current documented payload and an optional `targets` list
    (recommended enhancement to Anime Renamer so Ani-Radar receives exact renamed files directly).
    """

    event: str = "integration.ingest.completed"
    job_id: str = ""
    external_ref: str = ""
    status: str = ""
    work: dict[str, Any] | None = None
    operation_id: str = ""
    scan_id: str = ""
    workflow_preset_id: str = ""
    naming_preset_id: str = ""
    transfer_mode: str = ""
    counts: dict[str, Any] | None = None
    scrape: dict[str, Any] | None = None
    targets: list[IngestTargetItem] | None = None
    message: str = ""

    @field_validator("scrape", mode="before")
    @classmethod
    def _coerce_scrape_summary(cls, v: Any) -> dict[str, Any] | None:
        # Anime Renamer job status / skipped-ingest webhooks may pass `scrape: true/false` (bool)
        # instead of a scrape stats dictionary.
        return v if isinstance(v, dict) else None

    @field_validator(
        "event",
        "job_id",
        "external_ref",
        "status",
        "operation_id",
        "scan_id",
        "workflow_preset_id",
        "naming_preset_id",
        "transfer_mode",
        "message",
        mode="before",
    )
    @classmethod
    def _coerce_nullable_str(cls, v: Any) -> str:
        return "" if v is None else str(v)


class P115AuthConfigRequest(BaseModel):
    auth_mode: Literal["cookie", "open"] | None = None
    cookies: str | None = None
    access_token: str | None = None
    refresh_token: str | None = None
    app_id: int | None = None
    staging_cid: int | None = None
    staging_relative_path: str | None = None
