from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.task import TERMINAL_STATUSES, DownloadTask, TaskStatus
from app.schemas.task import CreateOfflineTaskRequest, IngestResultPayload
from app.services.catalog.service import CatalogService
from app.services.downloaders.base import BaseDownloader, CloudDownloadState
from app.services.downloaders.p115 import P115Downloader, P115QuotaError, P115RateLimitError
from app.services.ingest.mount_checker import MountReadinessChecker
from app.services.renamer_engine.engine import BuiltinRenamerEngine

logger = logging.getLogger(__name__)

_STD_EP_RE = re.compile(r"\bS(\d{1,3})E(\d{1,4})\b", re.IGNORECASE)
MAX_PENDING_SUBMITS_PER_POLL = 5
MAX_AUTO_RETRIES_PER_POLL = 5

# Permanent configuration / user-action errors that should NOT be auto-retried
_NON_RETRYABLE_ERROR_HINTS = (
    "未配置",
    "cookie",
    "access_token",
    "登录失败",
    "unauthorized",
    "forbidden",
    "401",
    "403",
    "不支持的下载器",
    "不在同一文件系统",
    "cross-device",
    "可能已被手动删除",
    "至少需要提供一个",
)


def _is_retryable_failure(error_message: str) -> bool:
    text = (error_message or "").strip().lower()
    if not text:
        return True
    return not any(hint in text for hint in _NON_RETRYABLE_ERROR_HINTS)


def generate_task_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"task-{stamp}-{uuid.uuid4().hex[:10]}"


def extract_standard_episodes(targets: list[dict[str, Any]] | None) -> list[str]:
    """Extract normalized episode identifiers (e.g. 'S01E01') strictly from standardized
    output targets produced by the built-in renamer engine."""
    if not targets:
        return []
    episodes: list[str] = []
    seen: set[str] = set()
    for item in targets:
        status = str(item.get("status", "")).lower()
        category = str(item.get("category", "")).lower()
        if status and status != "done":
            continue
        if category and category != "video":
            continue

        season = item.get("season")
        episode = item.get("episode")
        ep_key = ""
        if season is not None and episode is not None:
            ep_key = f"S{int(season):02d}E{int(episode):02d}"
        else:
            target_path = str(item.get("target_path", ""))
            match = _STD_EP_RE.search(target_path)
            if match:
                ep_key = f"S{int(match.group(1)):02d}E{int(match.group(2)):02d}"

        if ep_key and ep_key not in seen:
            seen.add(ep_key)
            episodes.append(ep_key)
    return episodes


def _map_renamer_status(status_str: str) -> TaskStatus:
    normalized = (status_str or "").strip().lower()
    if normalized == "done":
        return TaskStatus.DONE
    if normalized == "conflict":
        return TaskStatus.CONFLICT
    if normalized == "partial":
        return TaskStatus.PARTIAL
    return TaskStatus.FAILED


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


async def query_p115_monthly_quota(
    session: AsyncSession,
    settings: Settings,
    *,
    downloader: P115Downloader | None = None,
    include_cloud: bool = False,
    refresh_cloud: bool = False,
) -> dict[str, Any]:
    """Return 115 offline download usage, daily/monthly remaining quota, queued count,
    and optionally real 115 cloud-side quota info (`get_quota_info`)."""
    now_local = datetime.now().astimezone()
    month_start_local = now_local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    month_start_naive = month_start_local.astimezone(timezone.utc).replace(tzinfo=None)
    day_start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    day_start_naive = day_start_local.astimezone(timezone.utc).replace(tzinfo=None)

    effective_ts = func.coalesce(DownloadTask.submitted_at, DownloadTask.created_at)
    consumed_cond = or_(
        DownloadTask.status.notin_((TaskStatus.PENDING, TaskStatus.FAILED)),
        DownloadTask.info_hash != "",
    )

    used_month = int(
        (
            await session.execute(
                select(func.count(DownloadTask.id)).where(
                    DownloadTask.downloader_type == "p115",
                    effective_ts >= month_start_naive,
                    consumed_cond,
                )
            )
        ).scalar_one()
    )
    used_today = int(
        (
            await session.execute(
                select(func.count(DownloadTask.id)).where(
                    DownloadTask.downloader_type == "p115",
                    effective_ts >= day_start_naive,
                    consumed_cond,
                )
            )
        ).scalar_one()
    )
    queued_count = int(
        (
            await session.execute(
                select(func.count(DownloadTask.id)).where(
                    DownloadTask.downloader_type == "p115",
                    DownloadTask.status == TaskStatus.PENDING,
                )
            )
        ).scalar_one()
    )

    monthly_limit = max(0, int(getattr(settings, "p115_monthly_quota", 1500) or 0))
    daily_limit = max(0, int(getattr(settings, "p115_daily_quota", 0) or 0))
    monthly_remaining = max(0, monthly_limit - used_month) if monthly_limit > 0 else None
    daily_remaining = max(0, daily_limit - used_today) if daily_limit > 0 else None
    monthly_exceeded = monthly_limit > 0 and used_month >= monthly_limit
    daily_exceeded = daily_limit > 0 and used_today >= daily_limit

    cloud_info: dict[str, Any] | None = None
    cloud_exceeded = False
    defer_reason = ""
    if downloader is not None:
        if include_cloud:
            cloud_info = await downloader.get_cloud_quota(force_refresh=refresh_cloud)
        defer_state = downloader.get_defer_state()
        if defer_state is not None:
            defer_kind, defer_msg = defer_state
            if defer_kind == "cloud_quota":
                cloud_exceeded = True
                defer_reason = defer_msg
            elif not defer_reason:
                defer_reason = defer_msg
        if cloud_info and cloud_info.get("total", 0) > 0 and cloud_info.get("surplus", 0) <= 0:
            cloud_exceeded = True

    exceeded_reason = ""
    if daily_exceeded:
        exceeded_reason = "daily"
    elif monthly_exceeded:
        exceeded_reason = "monthly"
    elif cloud_exceeded:
        exceeded_reason = "cloud"

    return {
        "month": now_local.strftime("%Y-%m"),
        "used": used_month,
        "limit": monthly_limit,
        "remaining": monthly_remaining,
        "monthly_exceeded": monthly_exceeded,
        "daily_date": now_local.strftime("%Y-%m-%d"),
        "daily_used": used_today,
        "daily_limit": daily_limit,
        "daily_remaining": daily_remaining,
        "daily_exceeded": daily_exceeded,
        "cloud": cloud_info,
        "cloud_exceeded": cloud_exceeded,
        "exceeded": monthly_exceeded or daily_exceeded or cloud_exceeded,
        "exceeded_reason": exceeded_reason,
        "defer_reason": defer_reason,
        "queued_count": queued_count,
    }


query_p115_quota = query_p115_monthly_quota


class TaskOrchestrator:
    """Drives the end-to-end closed loop:
    create task -> 115/qB direct download (no task-xxx subfolder) -> completion & mount check
    -> built-in renamer & scraper engine -> SeriesEpisode sync & upgrade cleanup.
    """

    def __init__(
        self,
        settings: Settings,
        downloader: BaseDownloader,
        renamer_engine: BuiltinRenamerEngine,
        mount_checker: MountReadinessChecker | None = None,
        catalog_service: CatalogService | None = None,
        downloaders: dict[str, BaseDownloader] | None = None,
    ) -> None:
        self.settings = settings
        self.downloader = downloader
        self.downloaders: dict[str, BaseDownloader] = {"p115": downloader}
        if downloaders:
            self.downloaders.update(downloaders)
        self.renamer_engine = renamer_engine
        self.mount_checker = mount_checker or MountReadinessChecker(settings.media_root)
        self.catalog_service = catalog_service

    def _get_downloader(self, downloader_type: str) -> BaseDownloader:
        key = (downloader_type or "p115").strip().lower()
        if key in self.downloaders:
            return self.downloaders[key]
        raise ValueError(f"不支持的下载器类型: {downloader_type}")

    async def _check_p115_defer_reason(
        self, session: AsyncSession, dl: BaseDownloader
    ) -> str | None:
        """Check whether submitting to 115 should currently be deferred into the PENDING queue."""
        p115_dl = dl if isinstance(dl, P115Downloader) else None
        quota = await query_p115_monthly_quota(
            session, self.settings, downloader=p115_dl, include_cloud=False
        )
        if quota["daily_exceeded"]:
            return (
                f"已达到 115 今日下载限额（{quota['daily_used']} / {quota['daily_limit']}，"
                f"{quota['daily_date']}），已自动排队，明日 00:00 或调高限额后自动续传"
            )
        if quota["monthly_exceeded"]:
            return (
                f"已达到 115 本月下载限额（{quota['used']} / {quota['limit']}，"
                f"{quota['month']}），已自动排队，次月 1 日或调高限额后自动续传"
            )
        if p115_dl is not None:
            defer_state = p115_dl.get_defer_state()
            if defer_state is not None:
                return defer_state[1]
        return None

    def _schedule_auto_retry(self, task: DownloadTask, error_message: str) -> None:
        """Schedule a finite exponential-backoff auto-retry if the failure looks transient."""
        max_attempts = max(
            0, int(getattr(self.settings, "task_auto_retry_max_attempts", 3) or 0)
        )
        current_retries = int(task.retry_count or 0)
        if max_attempts <= 0 or not _is_retryable_failure(error_message):
            task.next_retry_at = None
            return
        if current_retries >= max_attempts:
            task.next_retry_at = None
            task.renamer_message = (
                f"已达到最大自动重试次数（{current_retries}/{max_attempts}），请排查后手动重试"
            )
            return
        base_delay = max(
            10, int(getattr(self.settings, "task_auto_retry_base_delay_seconds", 60) or 60)
        )
        delay_seconds = min(1800, base_delay * (2**current_retries))
        task.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=delay_seconds)
        task.renamer_message = (
            f"临时异常，将在约 {delay_seconds} 秒后自动重试"
            f"（第 {current_retries + 1}/{max_attempts} 次）"
        )
        logger.info(
            "任务 %s 失败，已排期自动重试 (%d/%d, %ds 后): %s",
            task.id,
            current_retries + 1,
            max_attempts,
            delay_seconds,
            error_message,
        )

    async def _try_submit_pending_task(
        self, session: AsyncSession, task: DownloadTask
    ) -> tuple[DownloadTask, bool]:
        """Attempt to submit a PENDING task. Returns `(task, blocked_for_queue)` where
        `blocked_for_queue=True` indicates a quota/rate-limit pause so batch draining should stop."""
        dl_type = task.downloader_type or self.settings.default_downloader_type or "p115"
        dl = self._get_downloader(dl_type)

        if dl_type == "p115":
            defer_reason = await self._check_p115_defer_reason(session, dl)
            if defer_reason:
                if task.renamer_message != defer_reason or task.error_message:
                    task.renamer_message = defer_reason
                    task.error_message = ""
                    await session.commit()
                    await session.refresh(task)
                return task, True

        try:
            submitted = await dl.submit(task_id=task.id, url=task.source_url)
            now_utc = datetime.now(timezone.utc)
            task.info_hash = submitted.info_hash
            task.staging_parent_cid = submitted.staging_parent_cid
            task.staging_folder_cid = submitted.staging_folder_cid
            task.staging_folder_name = submitted.staging_folder_name
            task.ingest_relative_path = submitted.ingest_relative_path
            task.submitted_at = now_utc
            task.status = TaskStatus.SUBMITTED
            task.next_retry_at = None
            task.renamer_message = ""
            task.error_message = ""
            logger.info(
                "已提交任务 %s [%s] '%s' -> staging_cid=%s, ingest_path='%s', target='%s'",
                task.id,
                dl_type,
                task.source_title or task.source_url[:60],
                task.staging_parent_cid,
                task.ingest_relative_path,
                task.target_dir,
            )
            await session.commit()
            await session.refresh(task)
            if (
                isinstance(submitted.raw_response, dict)
                and submitted.raw_response.get("adopted_existing")
            ):
                task = await self.poll_task(session, task)
            return task, False
        except (P115QuotaError, P115RateLimitError) as exc:
            logger.warning(
                "115 配额/频控暂缓提交任务 %s '%s': %s",
                task.id,
                task.source_title or task.source_url[:60],
                exc,
            )
            task.status = TaskStatus.PENDING
            task.renamer_message = str(exc)
            task.error_message = ""
            await session.commit()
            await session.refresh(task)
            return task, True
        except Exception as exc:
            logger.exception("Failed to submit %s download task %s", dl_type, task.id)
            task.status = TaskStatus.FAILED
            task.error_message = str(exc)
            self._schedule_auto_retry(task, task.error_message)
            await session.commit()
            await session.refresh(task)
            return task, False

    async def create_and_submit(
        self, session: AsyncSession, req: CreateOfflineTaskRequest
    ) -> DownloadTask:
        task_id = generate_task_id()
        dl_type = req.downloader_type or self.settings.default_downloader_type or "p115"
        default_target = (
            self.settings.qb_default_target_dir
            if dl_type == "qbittorrent"
            else self.settings.p115_default_target_dir
        )
        default_transfer = (
            self.settings.qb_default_transfer_mode
            if dl_type == "qbittorrent"
            else self.settings.p115_default_transfer_mode
        )
        resolved_transfer = (
            req.transfer_mode if req.transfer_mode is not None else default_transfer
        )
        task = DownloadTask(
            id=task_id,
            downloader_type=dl_type,
            source_url=req.url.strip(),
            source_title=req.source_title.strip(),
            series_id=req.series_id,
            bangumi_id=req.bangumi_id,
            tmdb_id=req.tmdb_id,
            media_type=req.media_type,
            season=req.season,
            target_dir=req.target_dir or default_target,
            naming_preset_id=req.naming_preset_id or self.settings.renamer_default_naming_preset_id,
            transfer_mode=resolved_transfer or default_transfer,
            scrape=req.scrape,
            conflict_policy=req.conflict_policy or self.settings.renamer_default_conflict_policy,
            subgroup=req.subgroup,
            subgroup_tier=req.subgroup_tier,
            release_version=max(1, int(req.release_version or 1)),
            is_upgrade=req.is_upgrade,
            upgrade_kind=req.upgrade_kind,
            bd_subgroup_rank=req.bd_subgroup_rank,
            replaces_file_paths=list(req.replaces_file_paths or []),
            replaces_qb_hashes=list(req.replaces_qb_hashes or []),
            delete_old_qb_torrents=bool(req.delete_old_qb_torrents),
            status=TaskStatus.PENDING,
        )
        session.add(task)
        await session.commit()

        task, deferred = await self._try_submit_pending_task(session, task)
        if deferred:
            logger.info(
                "任务 %s [%s] '%s' 已进入配额排队等待自动续传: %s",
                task.id,
                dl_type,
                task.source_title or task.source_url[:60],
                task.renamer_message,
            )
        return task

    async def poll_task(self, session: AsyncSession, task: DownloadTask) -> DownloadTask:
        if task.status in TERMINAL_STATUSES:
            return task

        if task.status == TaskStatus.PENDING:
            task, _ = await self._try_submit_pending_task(session, task)
            return task

        now = datetime.now(timezone.utc)

        # Stage 1: Poll downloader status (115 offline or qBittorrent)
        if task.status in (TaskStatus.SUBMITTED, TaskStatus.DOWNLOADING):
            started_at = _as_utc(task.submitted_at or task.created_at)
            elapsed = (now - started_at).total_seconds()
            if elapsed > self.settings.p115_download_timeout_seconds:
                task.status = TaskStatus.FAILED
                task.error_message = (
                    f"下载超时（超过 {self.settings.p115_download_timeout_seconds} 秒）"
                )
                self._schedule_auto_retry(task, task.error_message)
                await session.commit()
                await session.refresh(task)
                return task

            dl = self._get_downloader(task.downloader_type)
            poll_kwargs: dict[str, Any] = {
                "info_hash": task.info_hash,
                "source_url": task.source_url,
                "staging_folder_cid": task.staging_folder_cid,
            }
            if task.downloader_type == "qbittorrent":
                poll_kwargs["task_id"] = task.id
            result = await dl.poll(**poll_kwargs)
            if result.task_name and not task.source_title:
                task.source_title = result.task_name

            if result.state == CloudDownloadState.FAILED:
                task.status = TaskStatus.FAILED
                task.download_progress = result.progress
                task.error_message = result.error_message or "下载任务失败"
                logger.warning(
                    "下载任务失败 %s [%s] '%s': %s",
                    task.id,
                    task.downloader_type,
                    task.source_title,
                    task.error_message,
                )
                self._schedule_auto_retry(task, task.error_message)
                await session.commit()
                await session.refresh(task)
                return task

            if result.state in (CloudDownloadState.QUEUED, CloudDownloadState.DOWNLOADING):
                prev_status = task.status
                task.status = TaskStatus.DOWNLOADING
                task.download_progress = result.progress
                if prev_status != TaskStatus.DOWNLOADING:
                    logger.info(
                        "任务开始下载 %s [%s] '%s' (%.1f%%)",
                        task.id,
                        task.downloader_type,
                        task.source_title,
                        result.progress,
                    )
                await session.commit()
                await session.refresh(task)
                return task

            if result.state == CloudDownloadState.NOT_FOUND:
                if elapsed > 120:
                    task.status = TaskStatus.FAILED
                    task.error_message = "下载器中未找到该任务，可能已被手动删除或失效"
                    logger.warning("下载器中未找到任务 %s [%s]，已标记失败", task.id, task.downloader_type)
                    await session.commit()
                    await session.refresh(task)
                return task

            if result.state == CloudDownloadState.COMPLETED:
                task.status = TaskStatus.CLOUD_COMPLETED
                task.download_progress = 100.0
                task.cloud_file_count = result.file_count
                task.cloud_completed_at = now
                if result.resolved_ingest_path:
                    task.ingest_relative_path = result.resolved_ingest_path
                if result.resolved_files is not None:
                    task.ingest_explicit_files = list(result.resolved_files)
                logger.info(
                    "下载完成 %s [%s] '%s' -> 待整理路径='%s' (文件数=%d)",
                    task.id,
                    task.downloader_type,
                    task.source_title,
                    task.ingest_relative_path,
                    result.file_count,
                )
                await session.commit()
                # Fall through immediately to check mount readiness & run built-in renamer

        # Stage 2: Check local mount visibility & stability (for 115 FUSE mounts)
        if task.status in (TaskStatus.CLOUD_COMPLETED, TaskStatus.WAITING_MOUNT):
            need_mount_check = (
                self.settings.p115_check_mount_readiness
                and task.downloader_type == "p115"
            )
            if need_mount_check:
                completed_at = _as_utc(task.cloud_completed_at or task.updated_at or now)
                mount_wait = (now - completed_at).total_seconds()
                if mount_wait > self.settings.p115_mount_wait_timeout_seconds:
                    task.status = TaskStatus.FAILED
                    task.error_message = (
                        f"115 云端已下载完成，但本地挂载路径 '{task.ingest_relative_path}' "
                        f"在 {self.settings.p115_mount_wait_timeout_seconds} 秒内未就绪"
                    )
                    self._schedule_auto_retry(task, task.error_message)
                    await session.commit()
                    await session.refresh(task)
                    return task

                scan_delay = max(
                    int(getattr(self.settings, "renamer_scan_dir_delay_ms", 0) or 0),
                    150 if task.downloader_type == "p115" else 0,
                )
                snap = await asyncio.to_thread(
                    self.mount_checker.inspect,
                    task.ingest_relative_path,
                    scan_dir_delay_ms=scan_delay,
                )
                if not snap.exists or snap.file_count == 0 or not snap.signature:
                    prev_wait = task.status == TaskStatus.WAITING_MOUNT
                    task.status = TaskStatus.WAITING_MOUNT
                    task.mount_stable_hits = 0
                    task.mount_last_signature = ""
                    expected_abs = self.mount_checker.resolve_path(task.ingest_relative_path)
                    task.renamer_message = (
                        f"等待本地挂载盘可见：{expected_abs}"
                        if not snap.exists
                        else f"等待本地挂载盘文件就绪（当前 0 个文件）：{expected_abs}"
                    )
                    if not prev_wait:
                        logger.info("任务 %s %s", task.id, task.renamer_message)
                    await session.commit()
                    await session.refresh(task)
                    return task

                if snap.signature == task.mount_last_signature:
                    task.mount_stable_hits += 1
                else:
                    task.mount_last_signature = snap.signature
                    task.mount_stable_hits = 1

                if task.mount_stable_hits < self.settings.p115_mount_stable_checks:
                    task.status = TaskStatus.WAITING_MOUNT
                    task.renamer_message = (
                        f"挂载盘已检测到 {snap.file_count} 个文件，稳态校验 "
                        f"{task.mount_stable_hits}/{self.settings.p115_mount_stable_checks}"
                    )
                    await session.commit()
                    await session.refresh(task)
                    return task

            # Ready -> Stage 3: Execute built-in renamer & scraper directly in-process
            await self._trigger_renamer(session, task)
            return task

        await session.refresh(task)
        return task

    async def _trigger_renamer(self, session: AsyncSession, task: DownloadTask) -> None:
        task.status = TaskStatus.INGESTING
        task.renamer_status = "running"
        task.renamer_message = "正在执行内置重命名与刮削"
        task.error_message = ""
        await session.commit()

        try:
            payload = await self.renamer_engine.ingest(
                session,
                path=task.ingest_relative_path,
                explicit_files=list(task.ingest_explicit_files or []) or None,
                target_dir=task.target_dir,
                bangumi_id=task.bangumi_id,
                tmdb_id=task.tmdb_id,
                media_type=task.media_type,
                season=task.season,
                naming_preset_id=task.naming_preset_id,
                transfer_mode=task.transfer_mode or None,
                scrape=task.scrape,
                conflict_policy=task.conflict_policy,
                task_id=task.id,
                series_id=task.series_id,
                dry_run=False,
                force_network_drive=(task.downloader_type == "p115"),
            )
            await self._apply_renamer_result(session, task, payload)
        except Exception as exc:
            logger.exception("Built-in renamer ingest failed for task %s", task.id)
            task.status = TaskStatus.FAILED
            task.renamer_status = "failed"
            task.error_message = f"内置整理引擎入库失败: {exc}"
            self._schedule_auto_retry(task, task.error_message)
            await session.commit()
            await session.refresh(task)

    async def _apply_renamer_result(
        self,
        session: AsyncSession,
        task: DownloadTask,
        payload: IngestResultPayload,
    ) -> None:
        raw_targets = (
            [
                t.model_dump() if hasattr(t, "model_dump") else dict(t)
                for t in payload.targets
            ]
            if payload.targets is not None
            else None
        )
        task.renamer_job_id = payload.job_id or task.renamer_job_id
        task.renamer_operation_id = payload.operation_id or task.renamer_operation_id
        task.renamer_scan_id = payload.scan_id or task.renamer_scan_id
        if payload.naming_preset_id:
            task.naming_preset_id = payload.naming_preset_id
        task.renamer_status = payload.status
        task.renamer_message = payload.message
        task.renamer_work = payload.work
        task.renamer_counts = payload.counts
        task.renamer_scrape = payload.scrape
        task.ingested_targets = raw_targets
        task.ingested_episodes = extract_standard_episodes(raw_targets)
        task.status = _map_renamer_status(payload.status)
        if task.status == TaskStatus.FAILED:
            task.error_message = payload.message or "内置整理入库失败"
            logger.warning(
                "整理入库失败 %s '%s': %s (src='%s' -> target='%s')",
                task.id,
                task.source_title,
                task.error_message,
                task.ingest_relative_path,
                task.target_dir,
            )
            self._schedule_auto_retry(task, task.error_message)
        elif task.status == TaskStatus.PARTIAL:
            failed_msgs = [
                str(it.get("message") or "").strip()
                for it in (raw_targets or [])
                if str(it.get("status") or "").lower() == "failed" and it.get("message")
            ]
            task.error_message = (
                "；".join(dict.fromkeys(failed_msgs[:3]))
                if failed_msgs
                else (payload.message or "部分文件整理入库失败")
            )
            logger.warning(
                "整理部分失败 %s '%s': %s (src='%s' -> target='%s')",
                task.id,
                task.source_title,
                task.error_message,
                task.ingest_relative_path,
                task.target_dir,
            )
            self._schedule_auto_retry(task, task.error_message)
        else:
            task.error_message = ""
            task.next_retry_at = None
            logger.info(
                "整理入库完成 %s '%s': status=%s, 入库文件=%d, 集数=%s (%s)",
                task.id,
                task.source_title,
                task.status,
                len(raw_targets or []),
                task.ingested_episodes,
                payload.message,
            )

        await session.commit()
        await session.refresh(task)

        # Sync standardized episode results back to subscribed SeriesEpisode records
        if self.catalog_service is not None and task.status in (TaskStatus.DONE, TaskStatus.PARTIAL):
            try:
                await self.catalog_service.sync_series_episodes_from_task(session, task)
            except Exception as exc:
                logger.warning("Failed to sync SeriesEpisode for task %s: %s", task.id, exc)

        # Delete superseded qBittorrent torrents + seeding files ONLY after ingest confirms DONE
        if (
            task.status == TaskStatus.DONE
            and task.is_upgrade
            and task.delete_old_qb_torrents
            and task.replaces_qb_hashes
        ):
            new_hash = (task.info_hash or "").strip().lower()
            hashes_to_delete = [
                h.strip().lower()
                for h in (task.replaces_qb_hashes or [])
                if h and h.strip().lower() != new_hash
            ]
            qb_dl = self.downloaders.get("qbittorrent")
            if hashes_to_delete and qb_dl is not None and hasattr(qb_dl, "delete_torrents"):
                try:
                    await qb_dl.delete_torrents(hashes_to_delete, delete_files=True)  # type: ignore[attr-defined]
                except Exception as exc:
                    logger.warning(
                        "Failed to delete replaced qBittorrent torrent(s) %s for task %s: %s",
                        hashes_to_delete,
                        task.id,
                        exc,
                    )

        # Optional post-ingest 115 offline record / legacy folder cleanup
        if (
            task.status == TaskStatus.DONE
            and task.downloader_type == "p115"
            and (
                self.settings.p115_cleanup_staging_dir_on_done
                or self.settings.p115_cleanup_offline_record_on_done
            )
        ):
            dl = self._get_downloader(task.downloader_type)
            await dl.cleanup_after_ingest(
                info_hash=task.info_hash,
                staging_folder_cid=task.staging_folder_cid,
                delete_empty_folder=self.settings.p115_cleanup_staging_dir_on_done,
                delete_task_record=self.settings.p115_cleanup_offline_record_on_done,
            )

    async def poll_all_active(self, session: AsyncSession) -> list[DownloadTask]:
        updated: list[DownloadTask] = []

        # Stage 0: Smoothly drain queued PENDING tasks in FIFO order when quota/cooldown permits
        pending_stmt = (
            select(DownloadTask)
            .where(DownloadTask.status == TaskStatus.PENDING)
            .order_by(DownloadTask.created_at.asc())
        )
        pending_tasks = list((await session.execute(pending_stmt)).scalars().all())
        if pending_tasks:
            p115_dl = self.downloaders.get("p115")
            if isinstance(p115_dl, P115Downloader) and p115_dl.needs_cloud_quota_reprobe():
                # Pause window elapsed: re-probe 115 cloud quota once before attempting submit
                await p115_dl.get_cloud_quota(force_refresh=True)

            p115_submitted = 0
            p115_blocked = False
            for task in pending_tasks:
                dl_type = task.downloader_type or "p115"
                if dl_type == "p115":
                    if p115_blocked or p115_submitted >= MAX_PENDING_SUBMITS_PER_POLL:
                        continue
                try:
                    res, blocked = await self._try_submit_pending_task(session, task)
                    updated.append(res)
                    if dl_type == "p115":
                        if blocked:
                            p115_blocked = True
                        elif res.status != TaskStatus.PENDING:
                            p115_submitted += 1
                            if res.status == TaskStatus.SUBMITTED:
                                logger.info(
                                    "配额已恢复，自动续传排队任务 %s '%s'",
                                    res.id,
                                    res.source_title or res.source_url[:60],
                                )
                except Exception as exc:
                    logger.exception("Error draining pending task %s: %s", task.id, exc)

        # Stage 0.5: Automatically retry due transient FAILED / PARTIAL tasks (up to max attempts)
        max_auto_attempts = max(
            0, int(getattr(self.settings, "task_auto_retry_max_attempts", 3) or 0)
        )
        if max_auto_attempts > 0:
            now_utc = datetime.now(timezone.utc)
            retry_candidates = list(
                (
                    await session.execute(
                        select(DownloadTask)
                        .where(
                            DownloadTask.status.in_((TaskStatus.FAILED, TaskStatus.PARTIAL)),
                            DownloadTask.next_retry_at.is_not(None),
                        )
                        .order_by(DownloadTask.next_retry_at.asc())
                    )
                )
                .scalars()
                .all()
            )
            due_retries = [
                t
                for t in retry_candidates
                if t.next_retry_at is not None and _as_utc(t.next_retry_at) <= now_utc
            ][:MAX_AUTO_RETRIES_PER_POLL]
            for task in due_retries:
                try:
                    task.retry_count = int(task.retry_count or 0) + 1
                    task.next_retry_at = None
                    logger.info(
                        "执行第 %d/%d 次自动重试任务 %s [%s] '%s'",
                        task.retry_count,
                        max_auto_attempts,
                        task.id,
                        task.downloader_type,
                        task.source_title or task.source_url[:60],
                    )
                    updated.append(await self.retry_task(session, task, is_auto=True))
                except Exception as exc:
                    logger.exception("Auto-retry failed for task %s: %s", task.id, exc)

        # Stage 1+: Poll active submitted / downloading / waiting_mount / ingesting tasks
        stmt = select(DownloadTask).where(
            DownloadTask.status.notin_(
                [s.value for s in TERMINAL_STATUSES] + [TaskStatus.PENDING.value]
            )
        )
        tasks = list((await session.execute(stmt)).scalars().all())
        for task in tasks:
            try:
                updated.append(await self.poll_task(session, task))
            except Exception as exc:
                logger.exception("Error polling task %s: %s", task.id, exc)
        return updated

    async def undo_task(self, session: AsyncSession, task: DownloadTask) -> dict[str, Any]:
        if not task.renamer_operation_id:
            raise ValueError("该任务尚未生成整理记录，无法撤销")
        resp = await self.renamer_engine.undo_operation(session, task.renamer_operation_id)
        task.status = TaskStatus.UNDONE
        task.renamer_message = str(resp.get("message", "已撤销整理入库"))
        await session.commit()
        await session.refresh(task)
        if self.catalog_service is not None:
            try:
                await self.catalog_service.sync_series_episodes_from_task(session, task)
            except Exception as exc:
                logger.warning("Failed to revert SeriesEpisode on undo for task %s: %s", task.id, exc)
        return resp

    async def retry_task(
        self, session: AsyncSession, task: DownloadTask, *, is_auto: bool = False
    ) -> DownloadTask:
        """Retry a failed / conflict / partial / undone task from its appropriate stage."""
        retryable = {
            TaskStatus.FAILED,
            TaskStatus.CONFLICT,
            TaskStatus.PARTIAL,
            TaskStatus.UNDONE,
        }
        if task.status not in retryable:
            raise ValueError(f"当前状态 ({task.status.value}) 无需重试")

        dl_type = task.downloader_type or self.settings.default_downloader_type or "p115"
        default_target = (
            self.settings.qb_default_target_dir
            if dl_type == "qbittorrent"
            else self.settings.p115_default_target_dir
        )

        if not task.target_dir or (
            default_target.startswith("/") and not task.target_dir.startswith("/")
        ):
            task.target_dir = default_target
        if not task.naming_preset_id:
            task.naming_preset_id = self.settings.renamer_default_naming_preset_id

        if not is_auto:
            task.retry_count = 0
        task.next_retry_at = None
        task.error_message = ""
        task.renamer_job_id = ""
        task.renamer_status = ""
        task.renamer_message = ""
        task.mount_stable_hits = 0
        task.mount_last_signature = ""

        # Case 1: Never successfully submitted to downloader -> re-submit (or re-queue if quota full)
        if not task.info_hash and not task.ingest_relative_path:
            task.status = TaskStatus.PENDING
            await session.commit()
            task, _ = await self._try_submit_pending_task(session, task)
            return task

        # Case 2: Already downloaded -> re-trigger mount check / built-in renamer directly
        if task.ingest_relative_path and (
            task.cloud_completed_at is not None or task.download_progress >= 100.0
        ):
            task.status = TaskStatus.CLOUD_COMPLETED
            task.cloud_completed_at = datetime.now(timezone.utc)
            await session.commit()
            return await self.poll_task(session, task)

        # Case 3: Submitted previously but failed during download polling -> resume polling
        task.status = TaskStatus.DOWNLOADING
        task.submitted_at = datetime.now(timezone.utc)
        await session.commit()
        return await self.poll_task(session, task)

    async def retry_all_failed(
        self, session: AsyncSession, *, limit: int = 100
    ) -> dict[str, Any]:
        stmt = (
            select(DownloadTask)
            .where(DownloadTask.status == TaskStatus.FAILED)
            .order_by(DownloadTask.created_at.desc())
            .limit(limit)
        )
        failed_tasks = list((await session.execute(stmt)).scalars().all())
        retried: list[DownloadTask] = []
        still_failed = 0
        for task in failed_tasks:
            try:
                res = await self.retry_task(session, task)
                retried.append(res)
                if res.status == TaskStatus.FAILED:
                    still_failed += 1
            except Exception as exc:
                logger.warning("Failed to retry task %s: %s", task.id, exc)
                still_failed += 1

        return {
            "ok": True,
            "total_retried": len(failed_tasks),
            "succeeded_count": len(failed_tasks) - still_failed,
            "still_failed_count": still_failed,
            "tasks": retried,
        }
