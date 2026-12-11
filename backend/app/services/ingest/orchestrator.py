from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.task import TERMINAL_STATUSES, DownloadTask, TaskStatus
from app.schemas.task import AnimeRenamerWebhookPayload, CreateOfflineTaskRequest, IngestTargetItem
from app.services.catalog.service import CatalogService
from app.services.downloaders.base import BaseDownloader, CloudDownloadState
from app.services.ingest.mount_checker import MountReadinessChecker
from app.services.renamer.client import AnimeRenamerClient

logger = logging.getLogger(__name__)

_STD_EP_RE = re.compile(r"\bS(\d{1,3})E(\d{1,4})\b", re.IGNORECASE)


def generate_task_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"task-{stamp}-{uuid.uuid4().hex[:10]}"


def extract_standard_episodes(targets: list[dict[str, Any]] | None) -> list[str]:
    """Extract normalized episode identifiers (e.g. 'S01E01') strictly from Anime Renamer's
    standardized output targets — never from raw downloaded filenames."""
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


class TaskOrchestrator:
    """Drives the fixed-ID closed loop:
    create task -> 115 isolated staging download -> completion & mount check
    -> trigger Anime Renamer -> receive standardized targets via webhook/reconcile.
    """

    def __init__(
        self,
        settings: Settings,
        downloader: BaseDownloader,
        renamer_client: AnimeRenamerClient,
        mount_checker: MountReadinessChecker | None = None,
        catalog_service: CatalogService | None = None,
        downloaders: dict[str, BaseDownloader] | None = None,
    ) -> None:
        self.settings = settings
        self.downloader = downloader
        self.downloaders: dict[str, BaseDownloader] = {"p115": downloader}
        if downloaders:
            self.downloaders.update(downloaders)
        self.renamer_client = renamer_client
        self.mount_checker = mount_checker or MountReadinessChecker(settings.media_root)
        self.catalog_service = catalog_service

    def _get_downloader(self, downloader_type: str) -> BaseDownloader:
        key = (downloader_type or "p115").strip().lower()
        if key in self.downloaders:
            return self.downloaders[key]
        raise ValueError(f"不支持的下载器类型: {downloader_type}")

    def _webhook_url(self) -> str:
        base = self.settings.webhook_base_url.rstrip("/")
        if not base:
            return ""
        return f"{base}/api/hooks/anime-renamer"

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
        default_workflow = (
            self.settings.qb_workflow_preset_id
            if dl_type == "qbittorrent"
            else self.settings.p115_workflow_preset_id
        ) or self.settings.anime_renamer_default_workflow_preset_id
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
            group_id=req.group_id or self.settings.anime_renamer_default_group_id,
            target_dir=req.target_dir or default_target,
            workflow_preset_id=req.workflow_preset_id or default_workflow,
            naming_preset_id=req.naming_preset_id or self.settings.anime_renamer_default_naming_preset_id,
            transfer_mode=resolved_transfer,
            scrape=req.scrape if req.scrape is not None else self.settings.anime_renamer_default_scrape,
            conflict_policy=req.conflict_policy or self.settings.anime_renamer_default_conflict_policy,
            subgroup=req.subgroup,
            subgroup_tier=req.subgroup_tier,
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
            dl = self._get_downloader(dl_type)
            submitted = await dl.submit(task_id=task.id, url=task.source_url)
            task.info_hash = submitted.info_hash
            task.staging_parent_cid = submitted.staging_parent_cid
            task.staging_folder_cid = submitted.staging_folder_cid
            task.staging_folder_name = submitted.staging_folder_name
            task.ingest_relative_path = submitted.ingest_relative_path
            task.status = TaskStatus.SUBMITTED
            task.error_message = ""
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

        # Stage 1: Poll 115 cloud offline download status
        if task.status in (TaskStatus.SUBMITTED, TaskStatus.DOWNLOADING):
            elapsed = (now - _as_utc(task.created_at)).total_seconds()
            if elapsed > self.settings.p115_download_timeout_seconds:
                task.status = TaskStatus.FAILED
                task.error_message = (
                    f"115 离线下载超时（超过 {self.settings.p115_download_timeout_seconds} 秒）"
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
                task.error_message = result.error_message or "115 离线下载失败"
                await session.commit()
                await session.refresh(task)
                return task

            if result.state in (CloudDownloadState.QUEUED, CloudDownloadState.DOWNLOADING):
                task.status = TaskStatus.DOWNLOADING
                task.download_progress = result.progress
                await session.commit()
                await session.refresh(task)
                return task

            if result.state == CloudDownloadState.NOT_FOUND:
                # Tolerate brief propagation delay right after submission (e.g. 120s)
                if elapsed > 120:
                    task.status = TaskStatus.FAILED
                    task.error_message = "115 离线列表中未找到任务且专属目录为空，可能已被手动删除或失效"
                    await session.commit()
                    await session.refresh(task)
                return task

            if result.state == CloudDownloadState.COMPLETED:
                task.status = TaskStatus.CLOUD_COMPLETED
                task.download_progress = 100.0
                task.cloud_file_count = result.file_count
                task.cloud_completed_at = now
                await session.commit()
                # Fall through immediately to check mount readiness & trigger Anime Renamer

        # Stage 2: Check local mount visibility & stability (for 115 FUSE mounts; local qB can skip mount wait if disabled)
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
                        f"115 云端已下载完成，但本地挂载目录 '{task.ingest_relative_path}' "
                        f"在 {self.settings.p115_mount_wait_timeout_seconds} 秒内未就绪"
                    )
                    await session.commit()
                    await session.refresh(task)
                    return task

                snap = self.mount_checker.inspect(task.ingest_relative_path)
                if not snap.exists or snap.file_count == 0 or not snap.signature:
                    task.status = TaskStatus.WAITING_MOUNT
                    task.mount_stable_hits = 0
                    task.mount_last_signature = ""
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
                    await session.commit()
                    await session.refresh(task)
                    return task

            # Ready -> Stage 3: Trigger Anime Renamer
            await self._trigger_renamer(session, task)
            return task

        # Stage 3 fallback: Reconcile ingesting tasks in case webhook was missed
        if task.status == TaskStatus.INGESTING and task.renamer_job_id:
            try:
                job = await self.renamer_client.get_job(task.renamer_job_id)
                job_status = str(job.get("status", "")).lower()
                if job_status and job_status not in ("queued", "running"):
                    summary = job.get("summary") if isinstance(job.get("summary"), dict) else {}
                    job_counts = job.get("counts") or summary.get("counts")
                    job_targets = (
                        job.get("targets")
                        if isinstance(job.get("targets"), list)
                        else summary.get("targets")
                    )
                    payload = AnimeRenamerWebhookPayload(
                        job_id=task.renamer_job_id,
                        external_ref=task.id,
                        status=job_status,
                        work=job.get("work"),
                        operation_id=str(job.get("operation_id") or ""),
                        scan_id=str(job.get("scan_id") or ""),
                        workflow_preset_id=str(job.get("workflow_preset_id") or ""),
                        naming_preset_id=str(job.get("naming_preset_id") or ""),
                        transfer_mode=str(job.get("transfer_mode") or task.transfer_mode),
                        counts=job_counts,
                        scrape=job.get("scrape"),
                        targets=job_targets,
                        message=str(job.get("message") or ""),
                    )
                    await self._apply_renamer_result(session, task, payload)
            except Exception as exc:
                logger.warning(
                    "Failed to reconcile Anime Renamer job %s for task %s: %s",
                    task.renamer_job_id,
                    task.id,
                    exc,
                )

        await session.refresh(task)
        return task

    async def _trigger_renamer(self, session: AsyncSession, task: DownloadTask) -> None:
        try:
            resp = await self.renamer_client.ingest(
                path=task.ingest_relative_path,
                external_ref=task.id,
                bangumi_id=task.bangumi_id,
                tmdb_id=task.tmdb_id,
                media_type=task.media_type,
                season=task.season,
                group_id=task.group_id,
                target_dir=task.target_dir,
                workflow_preset_id=task.workflow_preset_id,
                naming_preset_id=task.naming_preset_id,
                transfer_mode=task.transfer_mode or None,
                scrape=task.scrape,
                conflict_policy=task.conflict_policy,
                dry_run=False,
                async_mode=True,
                webhook_url=self._webhook_url(),
            )
            task.renamer_job_id = str(resp.get("job_id", ""))
            task.renamer_status = str(resp.get("status", "queued"))
            task.renamer_message = str(resp.get("message", ""))
            effective_wf = str(resp.get("workflow_preset_id") or "")
            effective_np = str(resp.get("naming_preset_id") or "")
            if effective_wf:
                task.workflow_preset_id = effective_wf
            if effective_np:
                task.naming_preset_id = effective_np
            task.status = TaskStatus.INGESTING
            task.error_message = ""
            logger.info(
                "Triggered Anime Renamer ingest for task=%s job_id=%s path=%s workflow_preset=%s naming_preset=%s",
                task.id,
                task.renamer_job_id,
                task.ingest_relative_path,
                effective_wf or task.workflow_preset_id or "(renamer-default)",
                effective_np or task.naming_preset_id or "(preset-default)",
            )
        except Exception as exc:
            logger.exception("Failed to trigger Anime Renamer for task %s", task.id)
            task.status = TaskStatus.FAILED
            task.error_message = f"调用 Anime Renamer 入库接口失败: {exc}"

        await session.commit()
        await session.refresh(task)

    async def handle_webhook(
        self, session: AsyncSession, payload: AnimeRenamerWebhookPayload
    ) -> DownloadTask | None:
        task: DownloadTask | None = None
        if payload.external_ref:
            task = await session.get(DownloadTask, payload.external_ref)
        if task is None and payload.job_id:
            stmt = select(DownloadTask).where(DownloadTask.renamer_job_id == payload.job_id)
            task = (await session.execute(stmt)).scalar_one_or_none()
        if task is None:
            logger.warning(
                "Received Anime Renamer webhook for unknown task external_ref=%s job_id=%s",
                payload.external_ref,
                payload.job_id,
            )
            return None

        # If webhook didn't include targets yet, try fetching full job details from Anime Renamer
        if payload.targets is None and (payload.job_id or task.renamer_job_id):
            job_id = payload.job_id or task.renamer_job_id
            try:
                job = await self.renamer_client.get_job(job_id)
                summary = job.get("summary") if isinstance(job.get("summary"), dict) else {}
                raw_job_targets = (
                    job.get("targets")
                    if isinstance(job.get("targets"), list)
                    else summary.get("targets")
                )
                if isinstance(raw_job_targets, list):
                    validated_targets = [
                        IngestTargetItem.model_validate(item) for item in raw_job_targets
                    ]
                    payload = payload.model_copy(update={"targets": validated_targets})
            except Exception as exc:
                logger.debug("Optional job detail fetch for targets skipped (%s): %s", job_id, exc)

        await self._apply_renamer_result(session, task, payload)
        return task

    async def _apply_renamer_result(
        self,
        session: AsyncSession,
        task: DownloadTask,
        payload: AnimeRenamerWebhookPayload,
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
        if payload.workflow_preset_id:
            task.workflow_preset_id = payload.workflow_preset_id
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
            task.error_message = payload.message or "Anime Renamer 入库失败"
        else:
            task.error_message = ""

        await session.commit()
        await session.refresh(task)

        # Sync standardized episode results back to subscribed SeriesEpisode records
        if self.catalog_service is not None and task.status in (TaskStatus.DONE, TaskStatus.PARTIAL):
            try:
                await self.catalog_service.sync_series_episodes_from_task(session, task)
            except Exception as exc:
                logger.warning("Failed to sync SeriesEpisode for task %s: %s", task.id, exc)

        # Delete superseded qBittorrent torrents + seeding files ONLY after Anime Renamer confirms DONE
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

        # Clean up empty 115 staging directory once Anime Renamer finishes cleanly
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
            raise ValueError("该任务尚未生成 Anime Renamer operation_id，无法撤销")
        resp = await self.renamer_client.undo_operation(task.renamer_operation_id)
        task.status = TaskStatus.UNDONE
        task.renamer_message = str(resp.get("message", "已通过 Anime Renamer 撤销入库"))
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
        default_workflow = (
            self.settings.qb_workflow_preset_id
            if dl_type == "qbittorrent"
            else self.settings.p115_workflow_preset_id
        ) or self.settings.anime_renamer_default_workflow_preset_id

        # Refresh Renamer routing config so stale deleted group_id / old paths are healed
        task.group_id = self.settings.anime_renamer_default_group_id
        if not task.target_dir or (
            default_target.startswith("/") and not task.target_dir.startswith("/")
        ):
            task.target_dir = default_target
        if not task.workflow_preset_id and default_workflow:
            task.workflow_preset_id = default_workflow

        if task.staging_folder_name:
            raw_rel = (
                self.settings.qb_relative_path
                if dl_type == "qbittorrent"
                else self.settings.p115_staging_relative_path
            ).strip()
            rel_base = raw_rel.rstrip("/") if raw_rel != "/" else "/"
            task.ingest_relative_path = (
                str(PurePosixPath(rel_base) / task.staging_folder_name)
                if rel_base
                else task.staging_folder_name
            )

        task.error_message = ""
        task.renamer_job_id = ""
        task.renamer_status = ""
        task.renamer_message = ""
        task.mount_stable_hits = 0
        task.mount_last_signature = ""

        # Case 1: Never successfully submitted to downloader -> re-submit now
        if not task.info_hash and not task.staging_folder_name:
            try:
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

        # Case 2: Already downloaded -> re-trigger mount check / Anime Renamer ingest directly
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
