from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, select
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
