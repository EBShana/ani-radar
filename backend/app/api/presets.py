from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db_session, get_qb_downloader
from app.core.config import Settings
from app.models.catalog import BdUpgradeRule, SubscriptionPreset
from app.schemas.catalog import SubscriptionPresetPayload, SubscriptionPresetResponse
from app.services.downloaders.qbittorrent import QBittorrentDownloader, QBittorrentError

router = APIRouter(tags=["presets-and-bt"])


async def ensure_default_presets(session: AsyncSession, cfg: Settings) -> None:
    """Seed three ready-to-use presets on first boot if the table is empty."""
    existing = (await session.execute(select(SubscriptionPreset.id).limit(1))).scalar_one_or_none()
    if existing is not None:
        return
    default_bd_rule_id = (
        await session.execute(select(BdUpgradeRule.id).order_by(BdUpgradeRule.id.asc()).limit(1))
    ).scalar_one_or_none()
    session.add_all(
        [
            SubscriptionPreset(
                name="新番追更 · 115 云端",
                description="新番自动追更：115 离线下载并原地云端整理入库，完结后自动蹲守 BD 全集洗版（目标目录留空即沿用 115 全局设置）",
                is_default=True,
                downloader_type="p115",
                transfer_mode="move",
                target_dir="",
                scrape=True,
                channels=["mikan", "dmhy", "nyaa"],
                preferred_subgroups=["LoliHouse", "Nekomoe kissaten", "SweetSub", "喵萌奶茶屋"],
                fallback_subgroups=["ANi", "动漫国字幕组"],
                allow_any_fallback=True,
                prefer_batch=False,
                include_keywords=[],
                exclude_keywords=["生肉", "720p"],
                preferred_resolutions=["1080p", "2160p", "720p"],
                preferred_languages=["CHS", "Bilingual"],
                subscribe_mode="web_and_bd" if default_bd_rule_id else "web_only",
                bd_upgrade_rule_id=default_bd_rule_id,
            ),
            SubscriptionPreset(
                name="老番收藏 · 优先 BD 与合集",
                description="老番一键收藏：优先抓取 BD 全集，无 BD 时自动回退抓取 WEB 合集包，无合集再补单集（目标目录留空即沿用 115 全局设置）",
                is_default=False,
                downloader_type="p115",
                transfer_mode="move",
                target_dir="",
                scrape=True,
                channels=["mikan", "dmhy", "nyaa"],
                preferred_subgroups=["VCB-Studio", "LoliHouse", "Nekomoe kissaten", "SweetSub"],
                fallback_subgroups=["ANi", "喵萌奶茶屋"],
                allow_any_fallback=True,
                prefer_batch=True,
                include_keywords=[],
                exclude_keywords=["生肉", "720p"],
                preferred_resolutions=["1080p", "2160p"],
                preferred_languages=["CHS", "Bilingual"],
                subscribe_mode="bd_prefer" if default_bd_rule_id else "web_only",
                bd_upgrade_rule_id=default_bd_rule_id,
            ),
            SubscriptionPreset(
                name="本地保种 · qBittorrent 硬链接",
                description="本地 BT 保种：推送至 qBittorrent 下载后硬链接整理入库，保留做种不占双倍空间（目标目录留空即沿用 qB 全局设置）",
                is_default=False,
                downloader_type="qbittorrent",
                transfer_mode="hardlink",
                target_dir="",
                scrape=True,
                channels=["mikan", "dmhy", "nyaa"],
                preferred_subgroups=["LoliHouse", "VCB-Studio", "Nekomoe kissaten", "ReinForce"],
                fallback_subgroups=["ANi", "喵萌奶茶屋"],
                allow_any_fallback=True,
                prefer_batch=False,
                include_keywords=[],
                exclude_keywords=["生肉", "720p"],
                preferred_resolutions=["1080p", "2160p"],
                preferred_languages=["CHS", "Bilingual"],
                subscribe_mode="web_and_bd" if default_bd_rule_id else "web_only",
                bd_upgrade_rule_id=default_bd_rule_id,
            ),
        ]
    )
    await session.commit()


@router.get("/api/presets", response_model=list[SubscriptionPresetResponse])
async def list_presets(
    session: AsyncSession = Depends(get_db_session),
) -> list[SubscriptionPreset]:
    stmt = select(SubscriptionPreset).order_by(
        SubscriptionPreset.is_default.desc(), SubscriptionPreset.id.asc()
    )
    return list((await session.execute(stmt)).scalars().all())


@router.post("/api/presets", response_model=SubscriptionPresetResponse)
async def create_preset(
    body: SubscriptionPresetPayload,
    session: AsyncSession = Depends(get_db_session),
) -> SubscriptionPreset:
    dup = (
        await session.execute(
            select(SubscriptionPreset).where(SubscriptionPreset.name == body.name)
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(status_code=400, detail=f"预设名称「{body.name}」已存在")

    if body.is_default:
        await session.execute(update(SubscriptionPreset).values(is_default=False))

    preset = SubscriptionPreset(**body.model_dump())
    session.add(preset)
    await session.commit()
    await session.refresh(preset)
    return preset


@router.put("/api/presets/{preset_id}", response_model=SubscriptionPresetResponse)
async def update_preset(
    preset_id: int,
    body: SubscriptionPresetPayload,
    session: AsyncSession = Depends(get_db_session),
) -> SubscriptionPreset:
    preset = await session.get(SubscriptionPreset, preset_id)
    if preset is None:
        raise HTTPException(status_code=404, detail=f"未找到预设 {preset_id}")

    dup = (
        await session.execute(
            select(SubscriptionPreset).where(
                SubscriptionPreset.name == body.name, SubscriptionPreset.id != preset_id
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(status_code=400, detail=f"预设名称「{body.name}」已被占用")

    if body.is_default:
        await session.execute(
            update(SubscriptionPreset)
            .where(SubscriptionPreset.id != preset_id)
            .values(is_default=False)
        )

    for field_name, val in body.model_dump().items():
        setattr(preset, field_name, val)
    await session.commit()
    await session.refresh(preset)
    return preset


@router.post("/api/presets/{preset_id}/set-default", response_model=SubscriptionPresetResponse)
async def set_default_preset(
    preset_id: int,
    session: AsyncSession = Depends(get_db_session),
) -> SubscriptionPreset:
    preset = await session.get(SubscriptionPreset, preset_id)
    if preset is None:
        raise HTTPException(status_code=404, detail=f"未找到预设 {preset_id}")
    await session.execute(update(SubscriptionPreset).values(is_default=False))
    preset.is_default = True
    await session.commit()
    await session.refresh(preset)
    return preset


@router.delete("/api/presets/{preset_id}")
async def delete_preset(
    preset_id: int,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    preset = await session.get(SubscriptionPreset, preset_id)
    if preset is None:
        raise HTTPException(status_code=404, detail=f"未找到预设 {preset_id}")
    await session.delete(preset)
    await session.commit()
    return {"ok": True, "deleted_id": preset_id}


@router.post("/api/qb/test")
async def test_qbittorrent_connection(
    qb: QBittorrentDownloader = Depends(get_qb_downloader),
) -> dict[str, Any]:
    try:
        return await qb.check_connection()
    except QBittorrentError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"连接 qBittorrent 失败: {exc}") from exc
