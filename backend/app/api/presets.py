from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db_session, get_qb_downloader
from app.core.config import Settings
from app.models.catalog import SubscriptionPreset
from app.schemas.catalog import SubscriptionPresetPayload, SubscriptionPresetResponse
from app.services.downloaders.qbittorrent import QBittorrentDownloader, QBittorrentError

router = APIRouter(tags=["presets-and-bt"])


async def ensure_default_presets(session: AsyncSession, cfg: Settings) -> None:
    """Seed two ready-to-use presets on first boot if the table is empty."""
    existing = (await session.execute(select(SubscriptionPreset.id).limit(1))).scalar_one_or_none()
    if existing is not None:
        return
    session.add_all(
        [
            SubscriptionPreset(
                name="新番追更 · 115 云端",
                description="115 离线秒传至隔离目录，云端直接移动重命名并刮削",
                is_default=True,
                downloader_type="p115",
                transfer_mode="move",
                target_dir=cfg.p115_default_target_dir,
                scrape=True,
                channels=["mikan", "dmhy", "nyaa"],
                preferred_subgroups=["LoliHouse", "VCB-Studio", "Nekomoe kissaten"],
                fallback_subgroups=["ANi", "喵萌奶茶屋"],
                include_keywords=[],
                exclude_keywords=["生肉", "720p"],
                preferred_resolutions=["1080p", "2160p", "720p"],
                preferred_languages=["CHS", "Bilingual"],
            ),
            SubscriptionPreset(
                name="本地保种 · qBittorrent 硬链接",
                description="推送至本地 qBittorrent 下载并硬链接入库，保留做种不占双倍空间",
                is_default=False,
                downloader_type="qbittorrent",
                transfer_mode="hardlink",
                target_dir=cfg.qb_default_target_dir,
                scrape=True,
                channels=["mikan", "dmhy", "nyaa"],
                preferred_subgroups=["VCB-Studio", "LoliHouse", "ReinForce"],
                fallback_subgroups=["ANi", "喵萌奶茶屋"],
                include_keywords=[],
                exclude_keywords=["生肉"],
                preferred_resolutions=["1080p", "2160p"],
                preferred_languages=["CHS", "Bilingual"],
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
