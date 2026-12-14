from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from app.core.logging_setup import clear_recent_logs, get_recent_logs

router = APIRouter(prefix="/api/logs", tags=["logs"])


@router.get("")
async def list_logs(
    level: str = Query(default="", description="按级别过滤: ALL / INFO / WARNING / ERROR"),
    q: str = Query(default="", description="关键词或任务 ID 过滤"),
    limit: int = Query(default=300, ge=1, le=1500),
) -> dict[str, Any]:
    return get_recent_logs(level=level, q=q, limit=limit)


@router.delete("")
async def clear_logs() -> dict[str, Any]:
    cleared = clear_recent_logs()
    return {"ok": True, "cleared": cleared}
