from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_auto_subscribe_service, get_db_session
from app.models.catalog import AutoSubscribeRule
from app.schemas.catalog import AutoSubscribeRulePayload, AutoSubscribeRuleResponse
from app.services.catalog.auto_subscriber import AutoSubscribeService

router = APIRouter(prefix="/api/auto-subscribe", tags=["auto-subscribe"])


@router.get("/rules", response_model=list[AutoSubscribeRuleResponse])
async def list_rules(
    session: AsyncSession = Depends(get_db_session),
) -> list[AutoSubscribeRule]:
    stmt = select(AutoSubscribeRule).order_by(AutoSubscribeRule.id.asc())
    return list((await session.execute(stmt)).scalars().all())


@router.post("/rules", response_model=AutoSubscribeRuleResponse)
async def create_rule(
    body: AutoSubscribeRulePayload,
    session: AsyncSession = Depends(get_db_session),
) -> AutoSubscribeRule:
    dup = (
        await session.execute(
            select(AutoSubscribeRule).where(AutoSubscribeRule.name == body.name)
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(status_code=400, detail=f"规则名称「{body.name}」已存在")

    rule = AutoSubscribeRule(**body.model_dump())
    session.add(rule)
    await session.commit()
    await session.refresh(rule)
    return rule


@router.put("/rules/{rule_id}", response_model=AutoSubscribeRuleResponse)
async def update_rule(
    rule_id: int,
    body: AutoSubscribeRulePayload,
    session: AsyncSession = Depends(get_db_session),
) -> AutoSubscribeRule:
    rule = await session.get(AutoSubscribeRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail=f"未找到自动订阅规则 {rule_id}")
    dup = (
        await session.execute(
            select(AutoSubscribeRule).where(
                AutoSubscribeRule.name == body.name, AutoSubscribeRule.id != rule_id
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(status_code=400, detail=f"规则名称「{body.name}」已被占用")

    for k, v in body.model_dump().items():
        setattr(rule, k, v)
    await session.commit()
    await session.refresh(rule)
    return rule


@router.patch("/rules/{rule_id}", response_model=AutoSubscribeRuleResponse)
async def toggle_rule(
    rule_id: int,
    body: dict[str, Any],
    session: AsyncSession = Depends(get_db_session),
) -> AutoSubscribeRule:
    rule = await session.get(AutoSubscribeRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail=f"未找到自动订阅规则 {rule_id}")
    if "enabled" in body:
        rule.enabled = bool(body["enabled"])
    await session.commit()
    await session.refresh(rule)
    return rule


@router.delete("/rules/{rule_id}")
async def delete_rule(
    rule_id: int,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    rule = await session.get(AutoSubscribeRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail=f"未找到自动订阅规则 {rule_id}")
    await session.delete(rule)
    await session.commit()
    return {"ok": True, "deleted_id": rule_id}


@router.post("/rules/{rule_id}/run")
async def run_single_rule(
    rule_id: int,
    dry_run: bool = Query(default=False, description="true 时仅预览命中条目，不实际订阅"),
    session: AsyncSession = Depends(get_db_session),
    svc: AutoSubscribeService = Depends(get_auto_subscribe_service),
) -> dict[str, Any]:
    rule = await session.get(AutoSubscribeRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail=f"未找到自动订阅规则 {rule_id}")
    return await svc.run_rule(session, rule, dry_run=dry_run)


@router.post("/run-all")
async def run_all_rules(
    dry_run: bool = Query(default=False, description="true 时仅预览"),
    session: AsyncSession = Depends(get_db_session),
    svc: AutoSubscribeService = Depends(get_auto_subscribe_service),
) -> dict[str, Any]:
    return await svc.run_all_enabled(session, dry_run=dry_run)
