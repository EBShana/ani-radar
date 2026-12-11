from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db_session, get_orchestrator, get_renamer_client
from app.schemas.task import AnimeRenamerWebhookPayload, DownloadTaskResponse
from app.services.ingest.orchestrator import TaskOrchestrator
from app.services.renamer.client import AnimeRenamerClient, AnimeRenamerError

router = APIRouter(tags=["anime-renamer"])


@router.post("/api/hooks/anime-renamer")
async def anime_renamer_webhook(
    payload: AnimeRenamerWebhookPayload,
    session: AsyncSession = Depends(get_db_session),
    orchestrator: TaskOrchestrator = Depends(get_orchestrator),
) -> dict[str, Any]:
    task = await orchestrator.handle_webhook(session, payload)
    if task is None:
        return {
            "ok": True,
            "matched": False,
            "message": "未找到对应的本地任务记录，已忽略",
        }
    return {
        "ok": True,
        "matched": True,
        "task": DownloadTaskResponse.model_validate(task).model_dump(mode="json"),
    }


@router.get("/api/renamer/test")
async def test_anime_renamer(
    renamer: AnimeRenamerClient = Depends(get_renamer_client),
) -> dict[str, Any]:
    try:
        health = await renamer.health()
        groups = await renamer.get_groups()
        presets = await renamer.get_naming_presets()
        integration_config: dict[str, Any] = {}
        try:
            integration_config = await renamer.get_integration_config()
        except Exception:
            # Older Anime Renamer versions may not expose /integration/config yet
            integration_config = {}
        return {
            "ok": True,
            "health": health,
            "groups": groups,
            "naming_presets": presets,
            "integration_config": integration_config,
            "workflow_presets": integration_config.get("workflow_presets", []),
        }
    except AnimeRenamerError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"连接 Anime Renamer 失败: {exc}") from exc


@router.get("/api/renamer/integration-config")
async def get_renamer_integration_config(
    renamer: AnimeRenamerClient = Depends(get_renamer_client),
) -> dict[str, Any]:
    try:
        return await renamer.get_integration_config()
    except AnimeRenamerError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"拉取 Anime Renamer 工作流预设失败: {exc}"
        ) from exc
