from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.task import TERMINAL_STATUSES, DownloadTask, TaskStatus
from app.schemas.task import CreateOfflineTaskRequest, IngestResultPayload
from app.services.catalog.service import CatalogService
from app.services.downloaders.base import BaseDownloader, CloudDownloadState
from app.services.ingest.mount_checker import MountReadinessChecker
from app.services.renamer_engine.engine import BuiltinRenamerEngine

logger = logging.getLogger(__name__)

_STD_EP_RE = re.compile(r"\bS(\d{1,3})E(\d{1,4})\b", re.IGNORECASE)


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
    session: AsyncSession, settings: Settings
) -> dict[str, Any]:
    """Return 115 offline download usage & remaining quota for the current calendar month."""
    now_local = datetime.now().astimezone()
    month_start_local = now_local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    month_start_utc = month_start_local.astimezone(timezone.utc)
    month_start_naive = month_start_utc.replace(tzinfo=None)

    used = int(
        (
            await session.execute(
                select(func.count(DownloadTask.id)).where(
                    DownloadTask.downloader_type == "p115",
                    DownloadTask.created_at >= month_start_naive,
                    or_(
                        DownloadTask.status.notin_((TaskStatus.PENDING, TaskStatus.FAILED)),
                        DownloadTask.info_hash != "",
                    ),
                )
            )
        ).scalar_one()
    )
    limit = max(0, int(getattr(settings, "p115_monthly_quota", 1500) or 0))
    remaining = max(0, limit - used) if limit > 0 else None
    return {
        "month": now_local.strftime("%Y-%m"),
        "used": used,
        "limit": limit,
        "remaining": remaining,
        "exceeded": limit > 0 and used >= limit,
    }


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

        try:
            if dl_type == "p115":
                quota = await query_p115_monthly_quota(session, self.settings)
                if quota["exceeded"]:
                    raise RuntimeError(
                        f"已达到 115 本月离线下载限额（{quota['used']} / {quota['limit']}，{quota['month']}），"
                        f"已自动拦截提交以防风控，可在「设置 → 115 网盘」调整每月限额"
                    )
            dl = self._get_downloader(dl_type)
            submitted = await dl.submit(task_id=task.id, url=task.source_url)
            task.info_hash = submitted.info_hash
            task.staging_parent_cid = submitted.staging_parent_cid
            task.staging_folder_cid = submitted.staging_folder_cid
            task.staging_folder_name = submitted.staging_folder_name
            task.ingest_relative_path = submitted.ingest_relative_path
            task.status = TaskStatus.SUBMITTED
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
        except Exception as exc:
            logger.exception("Failed to submit %s download task %s", dl_type, task.id)
            task.status = TaskStatus.FAILED
            task.error_message = str(exc)

        await session.commit()
        await session.refresh(task)
        return task

    async def poll_task(self, session: AsyncSession, task: DownloadTask) -> DownloadTask:
        if task.status in TERMINAL_STATUSES:
            return task

        now = datetime.now(timezone.utc)

        # Stage 1: Poll downloader status (115 offline or qBittorrent)
        if task.status in (TaskStatus.SUBMITTED, TaskStatus.DOWNLOADING):
            elapsed = (now - _as_utc(task.created_at)).total_seconds()
            if elapsed > self.settings.p115_download_timeout_seconds:
                task.status = TaskStatus.FAILED
                task.error_message = (
                    f"下载超时（超过 {self.settings.p115_download_timeout_seconds} 秒）"
                )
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
        else:
            task.error_message = ""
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
        stmt = select(DownloadTask).where(
            DownloadTask.status.notin_([s.value for s in TERMINAL_STATUSES])
        )
        tasks = list((await session.execute(stmt)).scalars().all())
        updated: list[DownloadTask] = []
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

    async def retry_task(self, session: AsyncSession, task: DownloadTask) -> DownloadTask:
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

        task.error_message = ""
        task.renamer_job_id = ""
        task.renamer_status = ""
        task.renamer_message = ""
        task.mount_stable_hits = 0
        task.mount_last_signature = ""

        # Case 1: Never successfully submitted to downloader -> re-submit now
        if not task.info_hash and not task.ingest_relative_path:
            try:
                if dl_type == "p115":
                    quota = await query_p115_monthly_quota(session, self.settings)
                    if quota["exceeded"]:
                        raise RuntimeError(
                            f"已达到 115 本月离线下载限额（{quota['used']} / {quota['limit']}，{quota['month']}），"
                            f"已自动拦截提交以防风控，可在「设置 → 115 网盘」调整每月限额"
                        )
                dl = self._get_downloader(dl_type)
                submitted = await dl.submit(task_id=task.id, url=task.source_url)
                task.info_hash = submitted.info_hash
                task.staging_parent_cid = submitted.staging_parent_cid
                task.staging_folder_cid = submitted.staging_folder_cid
                task.staging_folder_name = submitted.staging_folder_name
                task.ingest_relative_path = submitted.ingest_relative_path
                task.created_at = datetime.now(timezone.utc)
                task.status = TaskStatus.SUBMITTED
                task.error_message = ""
                await session.commit()
                if (
                    isinstance(submitted.raw_response, dict)
                    and submitted.raw_response.get("adopted_existing")
                ):
                    return await self.poll_task(session, task)
            except Exception as exc:
                logger.exception("Retry submit failed for %s task %s", dl_type, task.id)
                task.status = TaskStatus.FAILED
                task.error_message = str(exc)
                await session.commit()
            await session.refresh(task)
            return task

        # Case 2: Already downloaded -> re-trigger mount check / built-in renamer directly
        if task.ingest_relative_path and (
            task.cloud_completed_at is not None or task.download_progress >= 100.0
        ):
            task.status = TaskStatus.CLOUD_COMPLETED
            await session.commit()
            return await self.poll_task(session, task)

        # Case 3: Submitted previously but failed during download polling -> resume polling
        task.status = TaskStatus.DOWNLOADING
        task.created_at = datetime.now(timezone.utc)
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
