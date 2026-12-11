from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import delete, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db_session, get_orchestrator
from app.models.task import DownloadTask, TaskStatus
from app.schemas.task import CreateOfflineTaskRequest, DownloadTaskResponse
from app.services.ingest.orchestrator import TaskOrchestrator

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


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


@router.delete("/cleanup")
async def cleanup_terminal_tasks(
    scope: Literal["done", "failed", "terminal"] = Query(
        default="done",
        description="done=已完成/已撤销，failed=失败/冲突/部分失败，terminal=全部已结束任务",
    ),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Remove historical finished/failed task records from Activity Queue (never deletes active tasks)."""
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
    res = await session.execute(delete(DownloadTask).where(DownloadTask.status.in_(statuses)))
    await session.commit()
    return {"ok": True, "scope": scope, "deleted_count": int(res.rowcount or 0)}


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
