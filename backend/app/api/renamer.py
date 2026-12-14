from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import delete, desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_catalog_service,
    get_db_session,
    get_renamer_engine,
    get_settings,
)
from app.core.config import Settings
from app.models.renamer import RenamerOperation, RenamerOperationItem
from app.models.task import DownloadTask, TaskStatus
from app.services.catalog.service import CatalogService
from app.services.renamer_engine import (
    BuiltinRenamerEngine,
    BuiltinRenamerError,
    create_naming_preset,
    delete_naming_preset,
    duplicate_naming_preset,
    export_naming_presets,
    import_naming_presets,
    list_naming_presets,
    list_template_fields,
    preview_template_samples,
    set_default_naming_preset,
    update_naming_preset,
)

router = APIRouter(prefix="/api/renamer", tags=["renamer"])


class NamingPresetBody(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    library_profile: str = "generic"
    templates: dict[str, Any] = Field(default_factory=dict)
    options: dict[str, Any] = Field(default_factory=dict)


class PreviewTemplateBody(BaseModel):
    templates: dict[str, Any] | None = None
    options: dict[str, Any] | None = None


class TestTmdbBody(BaseModel):
    api_key: str = ""


class RescrapeBody(BaseModel):
    overwrite: bool = True


class BatchOperationIdsBody(BaseModel):
    operation_ids: list[str] = Field(..., min_length=1, max_length=500)


class BatchOperationRescrapeBody(BaseModel):
    operation_ids: list[str] = Field(..., min_length=1, max_length=500)
    overwrite: bool = True


def _serialize_operation(
    op: RenamerOperation, items: list[RenamerOperationItem] | None = None
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": op.id,
        "task_id": op.task_id,
        "series_id": op.series_id,
        "bangumi_id": op.bangumi_id,
        "tmdb_id": op.tmdb_id,
        "work_title": op.work_title,
        "media_type": op.media_type,
        "preset_id": op.preset_id,
        "preset_name": op.preset_name,
        "source_path": op.source_path,
        "target_dir": op.target_dir,
        "transfer_mode": op.transfer_mode,
        "conflict_policy": op.conflict_policy,
        "status": op.status,
        "message": op.message,
        "counts": op.counts or {},
        "scrape_summary": op.scrape_summary,
        "scraped_files_count": len(op.scraped_files or []),
        "show_root": op.show_root,
        "created_at": op.created_at.isoformat() if op.created_at else "",
        "updated_at": op.updated_at.isoformat() if op.updated_at else "",
    }
    if items is not None:
        out["items"] = [
            {
                "id": it.id,
                "seq": it.seq,
                "category": it.category,
                "kind": it.kind,
                "season": it.season,
                "episode": it.episode,
                "ep_title": it.ep_title,
                "original_path": it.original_path,
                "target_path": it.target_path,
                "status": it.status,
                "message": it.message,
            }
            for it in items
        ]
    return out


@router.get("/fields")
async def get_template_fields() -> dict[str, Any]:
    return list_template_fields()


@router.post("/preview-template")
async def preview_template(
    body: PreviewTemplateBody,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return preview_template_samples(settings, body.templates, body.options)


@router.get("/naming-presets")
async def api_list_naming_presets(
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    presets = await list_naming_presets(session)
    return {"presets": presets}


@router.get("/naming-presets/export")
async def api_export_naming_presets(
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    return await export_naming_presets(session)


@router.post("/naming-presets/import")
async def api_import_naming_presets(
    body: dict[str, Any],
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    try:
        created = await import_naming_presets(session, body)
        return {"ok": True, "imported_count": len(created), "presets": created}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/naming-presets")
async def api_create_naming_preset(
    body: NamingPresetBody,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    try:
        preset = await create_naming_preset(session, body.model_dump())
        return {"preset": preset}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/naming-presets/{preset_id}")
async def api_update_naming_preset(
    preset_id: str,
    body: NamingPresetBody,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    try:
        preset = await update_naming_preset(session, preset_id, body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if preset is None:
        raise HTTPException(status_code=404, detail=f"未找到重命名模板预设：{preset_id}")
    return {"preset": preset}


@router.delete("/naming-presets/{preset_id}")
async def api_delete_naming_preset(
    preset_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    try:
        ok = await delete_naming_preset(session, preset_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not ok:
        raise HTTPException(status_code=404, detail=f"未找到重命名模板预设：{preset_id}")
    return {"ok": True}


@router.post("/naming-presets/{preset_id}/default")
async def api_set_default_naming_preset(
    preset_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    preset = await set_default_naming_preset(session, preset_id)
    if preset is None:
        raise HTTPException(status_code=404, detail=f"未找到重命名模板预设：{preset_id}")
    return {"preset": preset}


@router.post("/naming-presets/{preset_id}/duplicate")
async def api_duplicate_naming_preset(
    preset_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    preset = await duplicate_naming_preset(session, preset_id)
    if preset is None:
        raise HTTPException(status_code=404, detail=f"未找到重命名模板预设：{preset_id}")
    return {"preset": preset}


@router.get("/operations")
async def api_list_operations(
    status: str = Query(default=""),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    stmt = select(RenamerOperation).order_by(desc(RenamerOperation.created_at)).limit(limit)
    if status:
        stmt = stmt.where(RenamerOperation.status == status)
    ops = list((await session.execute(stmt)).scalars().all())
    return {"operations": [_serialize_operation(op) for op in ops]}


@router.post("/operations/batch-rescrape")
async def api_batch_rescrape_operations(
    body: BatchOperationRescrapeBody,
    session: AsyncSession = Depends(get_db_session),
    engine: BuiltinRenamerEngine = Depends(get_renamer_engine),
) -> dict[str, Any]:
    unique_ids = list(dict.fromkeys(x.strip() for x in body.operation_ids if x and x.strip()))
    rows = list(
        (await session.execute(select(RenamerOperation).where(RenamerOperation.id.in_(unique_ids))))
        .scalars()
        .all()
    )
    row_map = {op.id: op for op in rows}

    rescraped = 0
    skipped = 0
    failed = 0
    nfo_written = 0
    images_downloaded = 0
    errors: list[str] = []

    for op_id in unique_ids:
        op = row_map.get(op_id)
        if op is None or op.status == "undone":
            skipped += 1
            continue
        try:
            res = await engine.rescrape_operation(session, op_id, overwrite=body.overwrite)
            rescraped += 1
            summary = res.get("scrape_summary") or {}
            nfo_written += int(summary.get("nfo_written", 0) or 0)
            images_downloaded += int(summary.get("images_downloaded", 0) or 0)
        except Exception as exc:
            failed += 1
            errors.append(f"{op_id}: {exc}")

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


@router.post("/operations/batch-undo")
async def api_batch_undo_operations(
    body: BatchOperationIdsBody,
    session: AsyncSession = Depends(get_db_session),
    engine: BuiltinRenamerEngine = Depends(get_renamer_engine),
    catalog: CatalogService = Depends(get_catalog_service),
) -> dict[str, Any]:
    unique_ids = list(dict.fromkeys(x.strip() for x in body.operation_ids if x and x.strip()))
    rows = list(
        (await session.execute(select(RenamerOperation).where(RenamerOperation.id.in_(unique_ids))))
        .scalars()
        .all()
    )
    row_map = {op.id: op for op in rows}

    undone = 0
    skipped = 0
    failed = 0
    errors: list[str] = []

    for op_id in unique_ids:
        op = row_map.get(op_id)
        if op is None or op.status == "undone":
            skipped += 1
            continue
        try:
            resp = await engine.undo_operation(session, op_id)
            undone += 1
            linked_tasks = list(
                (
                    await session.execute(
                        select(DownloadTask).where(DownloadTask.renamer_operation_id == op_id)
                    )
                )
                .scalars()
                .all()
            )
            for task in linked_tasks:
                task.status = TaskStatus.UNDONE
                task.renamer_message = str(resp.get("message", "已撤销整理入库"))
                await session.commit()
                await catalog.sync_series_episodes_from_task(session, task)
        except Exception as exc:
            failed += 1
            errors.append(f"{op_id}: {exc}")

    return {
        "ok": True,
        "requested_count": len(unique_ids),
        "undone_count": undone,
        "skipped_count": skipped,
        "failed_count": failed,
        "errors": errors,
    }


@router.post("/operations/batch-delete")
async def api_batch_delete_operations(
    body: BatchOperationIdsBody,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    unique_ids = list(dict.fromkeys(x.strip() for x in body.operation_ids if x and x.strip()))
    if not unique_ids:
        return {"ok": True, "deleted_count": 0}
    await session.execute(
        delete(RenamerOperationItem).where(RenamerOperationItem.operation_id.in_(unique_ids))
    )
    res = await session.execute(
        delete(RenamerOperation).where(RenamerOperation.id.in_(unique_ids))
    )
    await session.commit()
    return {"ok": True, "deleted_count": int(res.rowcount or 0)}


@router.get("/operations/{operation_id}")
async def api_get_operation(
    operation_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    op = await session.get(RenamerOperation, operation_id)
    if op is None:
        raise HTTPException(status_code=404, detail=f"未找到整理记录：{operation_id}")
    items = list(
        (
            await session.execute(
                select(RenamerOperationItem)
                .where(RenamerOperationItem.operation_id == op.id)
                .order_by(RenamerOperationItem.seq.asc())
            )
        )
        .scalars()
        .all()
    )
    return {"operation": _serialize_operation(op, items=items)}


@router.post("/operations/{operation_id}/undo")
async def api_undo_operation(
    operation_id: str,
    session: AsyncSession = Depends(get_db_session),
    engine: BuiltinRenamerEngine = Depends(get_renamer_engine),
) -> dict[str, Any]:
    try:
        return await engine.undo_operation(session, operation_id)
    except BuiltinRenamerError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/operations/{operation_id}/rescrape")
async def api_rescrape_operation(
    operation_id: str,
    body: RescrapeBody | None = None,
    session: AsyncSession = Depends(get_db_session),
    engine: BuiltinRenamerEngine = Depends(get_renamer_engine),
) -> dict[str, Any]:
    try:
        return await engine.rescrape_operation(
            session,
            operation_id,
            overwrite=body.overwrite if body is not None else True,
        )
    except BuiltinRenamerError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/operations/{operation_id}")
async def api_delete_operation(
    operation_id: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    op = await session.get(RenamerOperation, operation_id)
    if op is None:
        raise HTTPException(status_code=404, detail=f"未找到整理记录：{operation_id}")
    await session.delete(op)
    await session.commit()
    return {"ok": True}


@router.post("/test-tmdb")
async def api_test_tmdb(
    body: TestTmdbBody | None = None,
    engine: BuiltinRenamerEngine = Depends(get_renamer_engine),
) -> dict[str, Any]:
    try:
        return await engine.test_tmdb_connection(
            api_key_override=body.api_key if body is not None else ""
        )
    except BuiltinRenamerError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
