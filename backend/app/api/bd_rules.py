from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_bd_scanner, get_db_session
from app.models.catalog import BdUpgradeRule, Series, SubscriptionPreset
from app.schemas.catalog import BdUpgradeRulePayload, BdUpgradeRuleResponse
from app.services.indexers.bd_scanner import BdUpgradeScanner

router = APIRouter(prefix="/api/bd-rules", tags=["bd-upgrade-rules"])


async def ensure_default_bd_rules(session: AsyncSession) -> None:
    """Seed one ready-to-use default BD upgrade rule if the table is empty."""
    existing = (await session.execute(select(BdUpgradeRule.id).limit(1))).scalar_one_or_none()
    if existing is not None:
        return
    session.add(
        BdUpgradeRule(
            name="默认 BD 全集洗版",
            description="优先 VCB-Studio / Snow-Raws / LoliHouse / SweetSub / ReinForce 等全集 BDRip，高顺位压制组更新时自动多次洗版并清理旧种",
            preferred_subgroups=[
                "VCB-Studio",
                "Snow-Raws",
                "LoliHouse",
                "SweetSub",
                "ReinForce",
                "U2-Rip",
                "千夏字幕组",
                "诸神字幕组",
            ],
            allow_any_fallback=False,
            include_keywords=[],
            exclude_keywords=["生肉", "720p", "RAW", "BDMV", "ISO", "原盘"],
            preferred_resolutions=["1080p", "2160p"],
            channels=["mikan", "dmhy", "nyaa"],
            downloader_type="",
            transfer_mode="",
            target_dir="",
            naming_preset_id="",
            delete_old_qb_torrents=True,
            max_backoff_days=90,
            dormant_after_empty_checks=0,
        )
    )
    await session.commit()


@router.get("", response_model=list[BdUpgradeRuleResponse])
async def list_bd_rules(
    session: AsyncSession = Depends(get_db_session),
) -> list[BdUpgradeRule]:
    stmt = select(BdUpgradeRule).order_by(BdUpgradeRule.id.asc())
    return list((await session.execute(stmt)).scalars().all())


@router.post("", response_model=BdUpgradeRuleResponse)
async def create_bd_rule(
    body: BdUpgradeRulePayload,
    session: AsyncSession = Depends(get_db_session),
) -> BdUpgradeRule:
    dup = (
        await session.execute(select(BdUpgradeRule).where(BdUpgradeRule.name == body.name))
    ).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(status_code=400, detail=f"BD 洗版规则名称「{body.name}」已存在")

    rule = BdUpgradeRule(**body.model_dump())
    session.add(rule)
    await session.commit()
    await session.refresh(rule)
    return rule


@router.put("/{rule_id}", response_model=BdUpgradeRuleResponse)
async def update_bd_rule(
    rule_id: int,
    body: BdUpgradeRulePayload,
    session: AsyncSession = Depends(get_db_session),
) -> BdUpgradeRule:
    rule = await session.get(BdUpgradeRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail=f"未找到 BD 洗版规则 {rule_id}")
    dup = (
        await session.execute(
            select(BdUpgradeRule).where(BdUpgradeRule.name == body.name, BdUpgradeRule.id != rule_id)
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(status_code=400, detail=f"BD 洗版规则名称「{body.name}」已被占用")

    for k, v in body.model_dump().items():
        setattr(rule, k, v)
    await session.commit()
    await session.refresh(rule)
    return rule


@router.delete("/{rule_id}")
async def delete_bd_rule(
    rule_id: int,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    rule = await session.get(BdUpgradeRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail=f"未找到 BD 洗版规则 {rule_id}")

    # Detach references from presets & series cleanly
    await session.execute(
        update(SubscriptionPreset)
        .where(SubscriptionPreset.bd_upgrade_rule_id == rule_id)
        .values(bd_upgrade_rule_id=None)
    )
    await session.execute(
        update(Series)
        .where(Series.bd_upgrade_rule_id == rule_id)
        .values(bd_upgrade_rule_id=None, bd_status="disabled", bd_next_check_at=None)
    )
    await session.delete(rule)
    await session.commit()
    return {"ok": True, "deleted_id": rule_id}


@router.post("/scan-due")
async def scan_due_bd_upgrades(
    max_series: int = Query(default=5, ge=1, le=50),
    dry_run: bool = Query(default=False),
    session: AsyncSession = Depends(get_db_session),
    scanner: BdUpgradeScanner = Depends(get_bd_scanner),
) -> dict[str, Any]:
    """Run stepped-backoff BD upgrade patrol immediately for due series."""
    return await scanner.scan_due_series(session, max_series=max_series, dry_run=dry_run)
