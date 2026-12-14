from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_catalog_service,
    get_db_session,
    get_orchestrator,
    get_renamer_engine,
)
from app.models.catalog import EpisodeStatus, SeenRelease, Series, SeriesEpisode
from app.models.task import TERMINAL_STATUSES, DownloadTask, TaskStatus
from app.schemas.task import CreateOfflineTaskRequest, DownloadTaskResponse
from app.services.catalog.service import CatalogService
from app.services.ingest.orchestrator import TaskOrchestrator
from app.services.parser.anime_parser import parse_anime_title
from app.services.renamer_engine import BuiltinRenamerEngine

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


class BatchTaskIdsRequest(BaseModel):
    task_ids: list[str] = Field(..., min_length=1, max_length=500)


class BatchTaskRescrapeRequest(BaseModel):
    task_ids: list[str] = Field(..., min_length=1, max_length=500)
    overwrite: bool = True


@router.post("/offline", response_model=DownloadTaskResponse)
async def create_offline_task(
    body: CreateOfflineTaskRequest,
    session: AsyncSession = Depends(get_db_session),
    orchestrator: TaskOrchestrator = Depends(get_orchestrator),
) -> DownloadTask:
    return await orchestrator.create_and_submit(session, body)


@router.get("", response_model=list[DownloadTaskResponse])
async def list_tasks(
    status: TaskStatus | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
) -> list[DownloadTask]:
    stmt = select(DownloadTask).order_by(desc(DownloadTask.created_at)).limit(limit)
    if status is not None:
        stmt = stmt.where(DownloadTask.status == status)
    return list((await session.execute(stmt)).scalars().all())


@router.post("/retry-failed")
async def retry_all_failed_tasks(
    limit: int = Query(default=100, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
    orchestrator: TaskOrchestrator = Depends(get_orchestrator),
) -> dict[str, Any]:
    res = await orchestrator.retry_all_failed(session, limit=limit)
    return {
        "ok": True,
        "total_retried": res["total_retried"],
        "succeeded_count": res["succeeded_count"],
        "still_failed_count": res["still_failed_count"],
        "tasks": [
            DownloadTaskResponse.model_validate(t).model_dump(mode="json") for t in res["tasks"]
        ],
    }


@router.post("/batch-retry")
async def batch_retry_tasks(
    body: BatchTaskIdsRequest,
    session: AsyncSession = Depends(get_db_session),
    orchestrator: TaskOrchestrator = Depends(get_orchestrator),
) -> dict[str, Any]:
    """Retry a selected set of tasks (skips tasks whose status is not retryable)."""
    unique_ids = list(dict.fromkeys(x.strip() for x in body.task_ids if x and x.strip()))
    rows = list(
        (await session.execute(select(DownloadTask).where(DownloadTask.id.in_(unique_ids))))
        .scalars()
        .all()
    )
    row_map = {t.id: t for t in rows}

    retryable = {TaskStatus.FAILED, TaskStatus.CONFLICT, TaskStatus.PARTIAL, TaskStatus.UNDONE}
    succeeded = 0
    queued = 0
    skipped = 0
    failed = 0
    errors: list[str] = []

    for tid in unique_ids:
        task = row_map.get(tid)
        if task is None or task.status not in retryable:
            skipped += 1
            continue
        try:
            res = await orchestrator.retry_task(session, task)
            if res.status == TaskStatus.FAILED:
                failed += 1
                errors.append(f"{tid}: {res.error_message or '重试仍失败'}")
            elif res.status == TaskStatus.PENDING:
                queued += 1
            else:
                succeeded += 1
        except Exception as exc:
            failed += 1
            errors.append(f"{tid}: {exc}")

    return {
        "ok": True,
        "requested_count": len(unique_ids),
        "succeeded_count": succeeded,
        "queued_count": queued,
        "skipped_count": skipped,
        "failed_count": failed,
        "errors": errors,
    }


@router.post("/batch-undo")
async def batch_undo_tasks(
    body: BatchTaskIdsRequest,
    session: AsyncSession = Depends(get_db_session),
    orchestrator: TaskOrchestrator = Depends(get_orchestrator),
) -> dict[str, Any]:
    """Undo ingest for selected tasks that have a non-undone renamer operation."""
    unique_ids = list(dict.fromkeys(x.strip() for x in body.task_ids if x and x.strip()))
    rows = list(
        (await session.execute(select(DownloadTask).where(DownloadTask.id.in_(unique_ids))))
        .scalars()
        .all()
    )
    row_map = {t.id: t for t in rows}

    undone = 0
    skipped = 0
    failed = 0
    errors: list[str] = []

    for tid in unique_ids:
        task = row_map.get(tid)
        if task is None or not task.renamer_operation_id or task.status == TaskStatus.UNDONE:
            skipped += 1
            continue
        try:
            await orchestrator.undo_task(session, task)
            undone += 1
        except Exception as exc:
            failed += 1
            errors.append(f"{tid}: {exc}")

    return {
        "ok": True,
        "requested_count": len(unique_ids),
        "undone_count": undone,
        "skipped_count": skipped,
        "failed_count": failed,
        "errors": errors,
    }


@router.post("/batch-rescrape")
async def batch_rescrape_tasks(
    body: BatchTaskRescrapeRequest,
    session: AsyncSession = Depends(get_db_session),
    engine: BuiltinRenamerEngine = Depends(get_renamer_engine),
) -> dict[str, Any]:
    """Re-scrape NFO & artwork for selected tasks' associated renamer operations."""
    unique_ids = list(dict.fromkeys(x.strip() for x in body.task_ids if x and x.strip()))
    rows = list(
        (await session.execute(select(DownloadTask).where(DownloadTask.id.in_(unique_ids))))
        .scalars()
        .all()
    )
    row_map = {t.id: t for t in rows}

    seen_ops: set[str] = set()
    rescraped = 0
    skipped = 0
    failed = 0
    nfo_written = 0
    images_downloaded = 0
    errors: list[str] = []

    for tid in unique_ids:
        task = row_map.get(tid)
        if (
            task is None
            or not task.renamer_operation_id
            or task.status == TaskStatus.UNDONE
        ):
            skipped += 1
            continue
        op_id = task.renamer_operation_id
        if op_id in seen_ops:
            skipped += 1
            continue
        seen_ops.add(op_id)
        try:
            res = await engine.rescrape_operation(session, op_id, overwrite=body.overwrite)
            rescraped += 1
            summary = res.get("scrape_summary") or {}
            nfo_written += int(summary.get("nfo_written", 0) or 0)
            images_downloaded += int(summary.get("images_downloaded", 0) or 0)
        except Exception as exc:
            failed += 1
            errors.append(f"{tid} ({op_id}): {exc}")

    return {
        "ok": True,
        "requested_count": len(unique_ids),
        "rescraped_count": rescraped,
        "skipped_count": skipped,
        "failed_count": failed,
        "nfo_written": nfo_written,
        "images_downloaded": images_downloaded,
        "errors": errors,
    }


@router.post("/batch-delete")
async def batch_delete_tasks(
    body: BatchTaskIdsRequest,
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
) -> dict[str, Any]:
    """Delete selected task records and reconcile any orphaned grabbed episodes & dedup rows."""
    unique_ids = list(dict.fromkeys(x.strip() for x in body.task_ids if x and x.strip()))
    target_tasks = list(
        (await session.execute(select(DownloadTask).where(DownloadTask.id.in_(unique_ids))))
        .scalars()
        .all()
    )
    if not target_tasks:
        return {
            "ok": True,
            "deleted_count": 0,
            "reverted_episodes_count": 0,
            "cleared_seen_count": 0,
        }
    target_ids = [t.id for t in target_tasks]
    res = await session.execute(delete(DownloadTask).where(DownloadTask.id.in_(target_ids)))
    reverted_eps, cleared_seen = await _reconcile_after_task_deletion(
        session, target_tasks, catalog
    )
    await session.commit()
    return {
        "ok": True,
        "deleted_count": int(res.rowcount or 0),
        "reverted_episodes_count": reverted_eps,
        "cleared_seen_count": cleared_seen,
    }


async def _reconcile_after_task_deletion(
    session: AsyncSession,
    removed_tasks: list[DownloadTask],
    catalog: CatalogService,
) -> tuple[int, int]:
    """When failed / conflict / partial / active tasks are deleted, clear their SeenRelease
    dedup records and revert any orphaned `grabbed` episodes (with no remaining active task)
    back to `missing` so future searches can re-grab them."""
    non_done_tasks = [t for t in removed_tasks if t.status != TaskStatus.DONE]
    if not non_done_tasks:
        return 0, 0

    task_ids = [t.id for t in non_done_tasks]
    seen_res = await session.execute(
        delete(SeenRelease).where(SeenRelease.task_id.in_(task_ids))
    )
    cleared_seen = int(seen_res.rowcount or 0)

    affected_series_ids = sorted({t.series_id for t in non_done_tasks if t.series_id is not None})
    reverted_eps = 0
    if affected_series_ids:
        active_rows = (
            await session.execute(
                select(DownloadTask.series_id, DownloadTask.source_title).where(
                    DownloadTask.series_id.in_(affected_series_ids),
                    DownloadTask.status.notin_([st.value for st in TERMINAL_STATUSES]),
                )
            )
        ).all()
        active_by_series: dict[int, set[int] | None] = {}
        for t_sid, t_title in active_rows:
            if t_sid is None:
                continue
            p = parse_anime_title(t_title or "")
            if p.is_batch or p.episode is None:
                active_by_series[t_sid] = None
            elif active_by_series.get(t_sid) is not None or t_sid not in active_by_series:
                cur_set = active_by_series.setdefault(t_sid, set())
                if cur_set is not None:
                    cur_set.add(p.episode)

        grabbed_eps = list(
            (
                await session.execute(
                    select(SeriesEpisode).where(
                        SeriesEpisode.series_id.in_(affected_series_ids),
                        SeriesEpisode.status == EpisodeStatus.GRABBED,
                    )
                )
            )
            .scalars()
            .all()
        )
        touched_series: set[int] = set()
        for ep in grabbed_eps:
            if ep.series_id in active_by_series:
                covered = active_by_series[ep.series_id]
                if covered is None or ep.ep_number in covered:
                    continue
            catalog._reset_episode_fields(ep)
            reverted_eps += 1
            touched_series.add(ep.series_id)

        for sid in touched_series:
            series = await session.get(Series, sid)
            if series is not None:
                await catalog._reconcile_series_metadata_after_reset(session, series)

    return reverted_eps, cleared_seen


@router.delete("/cleanup")
async def cleanup_terminal_tasks(
    scope: Literal["done", "failed", "terminal"] = Query(
        default="done",
        description="done=已完成/已撤销，failed=失败/冲突/部分失败，terminal=全部已结束任务",
    ),
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
) -> dict[str, Any]:
    """Remove historical finished/failed task records from Activity Queue (never deletes active tasks).
    For failed/conflict/partial/undone tasks, also clears their SeenRelease dedup entries and reverts
    orphaned `grabbed` episodes back to `missing`."""
    if scope == "done":
        statuses = [TaskStatus.DONE.value, TaskStatus.UNDONE.value]
    elif scope == "failed":
        statuses = [TaskStatus.FAILED.value, TaskStatus.CONFLICT.value, TaskStatus.PARTIAL.value]
    else:
        statuses = [
            TaskStatus.DONE.value,
            TaskStatus.UNDONE.value,
            TaskStatus.FAILED.value,
            TaskStatus.CONFLICT.value,
            TaskStatus.PARTIAL.value,
        ]
    target_tasks = list(
        (await session.execute(select(DownloadTask).where(DownloadTask.status.in_(statuses))))
        .scalars()
        .all()
    )
    res = await session.execute(delete(DownloadTask).where(DownloadTask.status.in_(statuses)))
    reverted_eps, cleared_seen = await _reconcile_after_task_deletion(
        session, target_tasks, catalog
    )
    await session.commit()
    return {
        "ok": True,
        "scope": scope,
        "deleted_count": int(res.rowcount or 0),
        "reverted_episodes_count": reverted_eps,
        "cleared_seen_count": cleared_seen,
    }


@router.delete("/{task_id}")
async def delete_single_task(
    task_id: str,
    session: AsyncSession = Depends(get_db_session),
    catalog: CatalogService = Depends(get_catalog_service),
) -> dict[str, Any]:
    """Delete a single task record and reconcile any orphaned `grabbed` episodes & dedup entries."""
    task = await session.get(DownloadTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"未找到任务 {task_id}")
    await session.delete(task)
    await session.flush()
    reverted_eps, cleared_seen = await _reconcile_after_task_deletion(session, [task], catalog)
    await session.commit()
    return {
        "ok": True,
        "task_id": task_id,
        "reverted_episodes_count": reverted_eps,
        "cleared_seen_count": cleared_seen,
    }


@router.get("/{task_id}", response_model=DownloadTaskResponse)
async def get_task(
    task_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> DownloadTask:
    task = await session.get(DownloadTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"未找到任务 {task_id}")
    return task


@router.post("/{task_id}/poll", response_model=DownloadTaskResponse)
async def poll_task_now(
    task_id: str,
    session: AsyncSession = Depends(get_db_session),
    orchestrator: TaskOrchestrator = Depends(get_orchestrator),
) -> DownloadTask:
    task = await session.get(DownloadTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"未找到任务 {task_id}")
    return await orchestrator.poll_task(session, task)


@router.post("/{task_id}/retry", response_model=DownloadTaskResponse)
async def retry_task_now(
    task_id: str,
    session: AsyncSession = Depends(get_db_session),
    orchestrator: TaskOrchestrator = Depends(get_orchestrator),
) -> DownloadTask:
    task = await session.get(DownloadTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"未找到任务 {task_id}")
    try:
        return await orchestrator.retry_task(session, task)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{task_id}/undo")
async def undo_task_ingest(
    task_id: str,
    session: AsyncSession = Depends(get_db_session),
    orchestrator: TaskOrchestrator = Depends(get_orchestrator),
) -> dict[str, Any]:
    task = await session.get(DownloadTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"未找到任务 {task_id}")
    try:
        resp = await orchestrator.undo_task(session, task)
        return {"ok": True, "task_id": task.id, "renamer_response": resp}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
