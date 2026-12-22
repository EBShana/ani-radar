from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_auto_rss_poller,
    get_db_session,
    get_indexer_manager,
    get_orchestrator,
)
from app.models.catalog import DiscoveredSubgroup, IndexerConfig, SeenRelease, Series
from app.schemas.catalog import CreateIndexerConfigRequest, GrabReleaseRequest
from app.schemas.task import CreateOfflineTaskRequest, DownloadTaskResponse
from app.services.indexers.auto_grabber import AutoRssPoller
from app.services.indexers.manager import IndexerManager
from app.services.indexers.providers import MikanIndexer
from app.services.ingest.orchestrator import TaskOrchestrator
from app.services.parser.anime_parser import match_subgroup_tier, parse_anime_title
from app.services.parser.subgroups import (
    BUILTIN_SUBGROUPS,
    canonicalize_subgroup,
    extract_harvestable_subgroups,
    lookup_canonical_subgroup,
    serialize_subgroup_item,
)

router = APIRouter(prefix="/api/indexers", tags=["indexers"])


@router.get("/search")
async def search_releases(
    q: str = Query(default="", description="搜索关键词（若指定 mikan_bangumi_id 可留空）"),
    channels: str = Query(default="mikan,dmhy,nyaa", description="逗号分隔: mikan,dmhy,nyaa"),
    mikan_bangumi_id: str = Query(default="", description="可选：直接拉取 Mikan 番剧专属 RSS"),
    mikan_subgroup_id: str = Query(default="", description="可选：配合 mikan_bangumi_id 筛选字幕组"),
    limit_per_channel: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
    indexers: IndexerManager = Depends(get_indexer_manager),
) -> dict[str, Any]:
    mid = mikan_bangumi_id.strip()
    if mid:
        mikan = indexers.builtin.get("mikan")
        if not isinstance(mikan, MikanIndexer):
            raise HTTPException(status_code=503, detail="Mikan 索引器未初始化")
        try:
            items = await mikan.fetch_bangumi(
                mid, subgroup_id=mikan_subgroup_id.strip(), limit=max(limit_per_channel, 50)
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"拉取 Mikan 专属 RSS 失败: {exc}") from exc
        kw_low = q.strip().lower()
        if kw_low:
            items = [it for it in items if kw_low in it.title.lower()]
        for it in items:
            it.parsed = parse_anime_title(it.title)
        indexers.record_subgroups_from_items(items)
        await indexers.flush_discovered_subgroups(session)
        return {
            "keyword": q.strip() or f"mikan:{mid}",
            "channels": ["mikan"],
            "total": len(items),
            "errors": {},
            "items": [it.to_dict() for it in items],
        }

    if not q.strip():
        raise HTTPException(status_code=400, detail="请输入搜索关键词或选择已绑定 Mikan 的动画")

    channel_list = [c.strip().lower() for c in channels.split(",") if c.strip()]
    res = await indexers.search_all(
        q.strip(), channels=channel_list, limit_per_channel=limit_per_channel
    )
    await indexers.flush_discovered_subgroups(session)
    return {
        "keyword": res["keyword"],
        "channels": res["channels"],
        "total": res["total"],
        "errors": res["errors"],
        "items": [it.to_dict() for it in res["items"]],
    }


@router.get("/latest")
async def latest_releases(
    channel: str = Query(default="mikan", description="mikan | dmhy | nyaa"),
    limit: int = Query(default=30, ge=1, le=100),
    session: AsyncSession = Depends(get_db_session),
    indexers: IndexerManager = Depends(get_indexer_manager),
) -> dict[str, Any]:
    try:
        provider = indexers.get_provider(channel)
        items = await provider.fetch_latest(limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"拉取 {channel} RSS 失败: {exc}") from exc

    for it in items:
        it.parsed = parse_anime_title(it.title)
    indexers.record_subgroups_from_items(items)
    await indexers.flush_discovered_subgroups(session)
    return {
        "channel": channel,
        "total": len(items),
        "items": [it.to_dict() for it in items],
    }


@router.get("/subgroups")
async def list_known_subgroups(
    scope: Literal["all", "web", "bd"] = Query(
        default="all", description="排序偏好: all | web(追更优先) | bd(BD压制组优先)"
    ),
    session: AsyncSession = Depends(get_db_session),
    indexers: IndexerManager = Depends(get_indexer_manager),
) -> dict[str, Any]:
    """Return merged canonical subgroup list (curated built-in + passively harvested from RSS/search),
    with precomputed pinyin & initials for instant pinyin filtering in UI."""
    await indexers.flush_discovered_subgroups(session)

    # 1. Start with curated built-in canonical groups (aliases already merged)
    merged: dict[str, dict[str, Any]] = {}
    for idx, sg in enumerate(BUILTIN_SUBGROUPS):
        merged[sg.name] = {
            "name": sg.name,
            "aliases": list(sg.aliases),
            "category": sg.category,
            "source": "builtin",
            "seen_count": 0,
            "builtin_order": idx,
        }

    # 2. Merge passively harvested subgroups from `discovered_subgroups`
    discovered_rows = list((await session.execute(select(DiscoveredSubgroup))).scalars().all())
    for row in discovered_rows:
        canon = canonicalize_subgroup(row.name)
        if not canon:
            continue
        if canon in merged:
            merged[canon]["seen_count"] += int(row.seen_count or 0)
            if row.name != canon and row.name not in merged[canon]["aliases"]:
                merged[canon]["aliases"].append(row.name)
            for a in row.aliases or []:
                if a and a != canon and a not in merged[canon]["aliases"]:
                    merged[canon]["aliases"].append(a)
        else:
            merged[canon] = {
                "name": canon,
                "aliases": [a for a in (row.aliases or []) if a and a != canon],
                "category": row.category or "web",
                "source": "discovered",
                "seen_count": int(row.seen_count or 1),
                "builtin_order": 10000,
            }

    # 3. Also harvest from historical `seen_releases` titles (for anything grabbed prior to this feature)
    seen_titles = (await session.execute(select(SeenRelease.title).limit(500))).scalars().all()
    for t in seen_titles:
        parsed = parse_anime_title(t or "")
        if not parsed.subgroup:
            continue
        is_bd = parsed.source == "BDRip"
        for canon in extract_harvestable_subgroups(parsed.subgroup):
            if canon in merged:
                merged[canon]["seen_count"] = max(merged[canon]["seen_count"], 1)
            else:
                builtin_entry = lookup_canonical_subgroup(canon)
                merged[canon] = {
                    "name": canon,
                    "aliases": list(builtin_entry.aliases) if builtin_entry else [],
                    "category": "bd" if is_bd else "web",
                    "source": "discovered",
                    "seen_count": 1,
                    "builtin_order": 10000,
                }

    def _sort_key(item: dict[str, Any]) -> tuple[int, int, int, int, str]:
        cat = item["category"]
        if scope == "bd":
            cat_rank = 0 if cat == "bd" else (1 if cat == "both" else 2)
        elif scope == "web":
            cat_rank = 0 if cat in ("web", "both") else 1
        else:
            cat_rank = 0 if cat == "both" else (1 if cat == "web" else 2)
        is_discovered = 0 if item["source"] == "builtin" else 1
        return (cat_rank, is_discovered, -int(item["seen_count"]), int(item["builtin_order"]), item["name"])

    ordered = sorted(merged.values(), key=_sort_key)
    items = [
        serialize_subgroup_item(
            name=x["name"],
            aliases=x["aliases"],
            category=x["category"],
            source=x["source"],
            seen_count=x["seen_count"],
        )
        for x in ordered
    ]
    return {"total": len(items), "scope": scope, "items": items}


@router.post("/grab", response_model=DownloadTaskResponse)
async def grab_release_to_115(
    body: GrabReleaseRequest,
    session: AsyncSession = Depends(get_db_session),
    indexers: IndexerManager = Depends(get_indexer_manager),
    orchestrator: TaskOrchestrator = Depends(get_orchestrator),
) -> Any:
    """One-click grab from Mikan / DMHY / Nyaa into an isolated 115 offline task."""
    series: Series | None = None
    if body.series_id is not None:
        series = await session.get(Series, body.series_id)
        if series is None:
            raise HTTPException(status_code=404, detail=f"未找到订阅番剧 {body.series_id}")

    bangumi_id = body.bangumi_id or (series.bangumi_id if series else None)
    tmdb_id = body.tmdb_id if body.tmdb_id is not None else (series.tmdb_id if series else None)
    if bangumi_id is None and tmdb_id is None:
        raise HTTPException(
            status_code=400,
            detail="请提供 series_id，或者至少提供 bangumi_id / tmdb_id 之一",
        )

    try:
        resolved_url = await indexers.resolve_download_url(
            download_url=body.download_url,
            magnet_url=body.magnet_url,
            torrent_url=body.torrent_url,
            info_hash=body.info_hash,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    parsed_manual = parse_anime_title(body.title) if body.title else None
    manual_subgroup = parsed_manual.subgroup if parsed_manual else ""
    manual_tier = ""
    if series is not None and manual_subgroup:
        tier_val, matched_grp, _ = match_subgroup_tier(
            manual_subgroup,
            series.filter_rules,
            locked_subgroup=series.locked_subgroup,
        )
        if tier_val in ("preferred", "fallback", "fallback_any"):
            manual_tier = "preferred" if tier_val == "preferred" else "fallback"
            manual_subgroup = matched_grp or manual_subgroup

    req = CreateOfflineTaskRequest(
        url=resolved_url,
        downloader_type=(body.downloader_type or (series.downloader_type if series else None)) or None,  # type: ignore[arg-type]
        source_title=body.title,
        series_id=series.id if series else None,
        bangumi_id=bangumi_id,
        tmdb_id=tmdb_id,
        media_type=body.media_type or (series.media_type if series else ""),  # type: ignore[arg-type]
        season=body.season if body.season is not None else (series.season if series else None),
        target_dir=series.target_dir if series else "",
        naming_preset_id=series.naming_preset_id if series else "",
        transfer_mode=series.transfer_mode if series else None,  # type: ignore[arg-type]
        subgroup=manual_subgroup,
        subgroup_tier=manual_tier,  # type: ignore[arg-type]
        release_version=parsed_manual.version if parsed_manual else 1,
    )
    task = await orchestrator.create_and_submit(session, req)

    # Record grabbed release in seen_releases for deduplication
    guid = body.guid or f"grab:{task.info_hash or task.id}"
    stmt = sqlite_insert(SeenRelease).values(
        {
            "guid": guid,
            "info_hash": task.info_hash,
            "indexer_name": body.indexer_name,
            "title": body.title or task.source_title,
            "download_url": resolved_url,
            "size_bytes": body.size_bytes,
            "series_id": series.id if series else None,
            "task_id": task.id,
            "grabbed": True,
        }
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[SeenRelease.guid],
        set_={"task_id": task.id, "grabbed": True},
    )
    await session.execute(stmt)
    await session.commit()
    return task


@router.post("/auto-poll")
async def trigger_auto_rss_poll(
    channels: str = Query(default="mikan,dmhy,nyaa", description="逗号分隔渠道列表"),
    dry_run: bool = Query(default=False, description="预演模式，只返回匹配命中的候选，不实际推送 115"),
    session: AsyncSession = Depends(get_db_session),
    poller: AutoRssPoller = Depends(get_auto_rss_poller),
) -> dict[str, Any]:
    channel_list = [c.strip().lower() for c in channels.split(",") if c.strip()]
    return await poller.poll_monitored_series(
        session, channels=channel_list, dry_run=dry_run
    )


@router.get("/configs")
async def list_indexer_configs(
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, Any]]:
    rows = list((await session.execute(select(IndexerConfig))).scalars().all())
    return [
        {
            "id": r.id,
            "name": r.name,
            "indexer_type": r.indexer_type,
            "base_url": r.base_url,
            "config_json": r.config_json,
            "enabled": r.enabled,
            "poll_interval_seconds": r.poll_interval_seconds,
            "last_polled_at": r.last_polled_at.isoformat() if r.last_polled_at else None,
            "last_error": r.last_error,
        }
        for r in rows
    ]


@router.post("/configs")
async def create_indexer_config(
    body: CreateIndexerConfigRequest,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    existing = (
        await session.execute(select(IndexerConfig).where(IndexerConfig.name == body.name))
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=400, detail=f"渠道名称 '{body.name}' 已存在")

    cfg = IndexerConfig(
        name=body.name,
        indexer_type=body.indexer_type,
        base_url=body.base_url,
        config_json=body.config_json,
        enabled=body.enabled,
        poll_interval_seconds=body.poll_interval_seconds,
    )
    session.add(cfg)
    await session.commit()
    await session.refresh(cfg)
    return {
        "id": cfg.id,
        "name": cfg.name,
        "indexer_type": cfg.indexer_type,
        "base_url": cfg.base_url,
        "enabled": cfg.enabled,
    }


@router.patch("/configs/{config_id}")
async def toggle_indexer_config(
    config_id: int,
    body: dict[str, Any],
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    cfg = await session.get(IndexerConfig, config_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail=f"未找到渠道配置 {config_id}")
    for key in ("name", "base_url", "enabled", "poll_interval_seconds", "config_json"):
        if key in body:
            setattr(cfg, key, body[key])
    await session.commit()
    await session.refresh(cfg)
    return {"ok": True, "id": cfg.id, "enabled": cfg.enabled}


@router.delete("/configs/{config_id}")
async def delete_indexer_config(
    config_id: int,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    cfg = await session.get(IndexerConfig, config_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail=f"未找到渠道配置 {config_id}")
    await session.delete(cfg)
    await session.commit()
    return {"ok": True, "deleted_id": config_id}
