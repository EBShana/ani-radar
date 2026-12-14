from __future__ import annotations

import asyncio
import logging
import math
import re
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import case, delete, func, or_, select, text
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.catalog import (
    BdUpgradeRule,
    BgmEpisode,
    BgmRelation,
    BgmSubject,
    EpisodeStatus,
    SeenRelease,
    Series,
    SeriesEpisode,
    SubscriptionPreset,
)
from app.models.task import DownloadTask
from app.services.catalog.archive_importer import _clean_studio, infer_region, upsert_fts_rows
from app.services.catalog.bgm_api import BangumiApiClient
from app.services.parser.anime_parser import parse_anime_title
from app.services.renamer_engine.runtime_context import build_engine_settings, is_under
from app.services.renamer_engine.throttle import (
    item_delay_ms as configured_item_delay_ms,
    should_throttle_paths,
    sleep_jitter_ms,
)

logger = logging.getLogger(__name__)

_EP_CODE_RE = re.compile(r"^S(\d{1,3})E(\d{1,4})$", re.IGNORECASE)
_YEAR_MONTH_TAG_RE = re.compile(r"^\d{4}年(?:\d{1,2}月)?$")
_NOISE_TAGS = {"TV", "OVA", "OAD", "WEB", "剧场版", "日本", "中国", "欧美", "美国", "韩国", "动画"}
_SEASON_MONTHS: dict[str, tuple[str, ...]] = {
    "winter": ("01", "02", "03"),
    "spring": ("04", "05", "06"),
    "summer": ("07", "08", "09"),
    "fall": ("10", "11", "12"),
}
_VIDEO_EXTS = {
    ".mkv", ".mp4", ".avi", ".ts", ".m2ts", ".mov", ".wmv", ".flv", ".webm", ".m4v", ".iso"
}
_SIDECAR_EXTS = {
    ".nfo", ".jpg", ".jpeg", ".png", ".webp", ".ass", ".ssa", ".srt", ".sub", ".sup", ".vtt", ".idx"
}
_SUBTITLE_EXTS = {".ass", ".ssa", ".srt", ".sub", ".sup", ".vtt", ".idx"}
_META_EXTS = {".nfo", ".jpg", ".jpeg", ".png", ".webp"}
_SEASON_DIR_RE = re.compile(r"^(?:season\s*\d+|specials|sp)$", re.IGNORECASE)


def _extract_api_infobox_field(infobox: Any, keys: tuple[str, ...]) -> str:
    if not isinstance(infobox, list):
        return ""
    for item in infobox:
        if not isinstance(item, dict) or item.get("key") not in keys:
            continue
        val = item.get("value")
        if isinstance(val, str) and val.strip():
            return val.strip()
        if isinstance(val, list):
            parts = [str(e.get("v", "")).strip() for e in val if isinstance(e, dict) and e.get("v")]
            if parts:
                return " / ".join(parts)
    return ""


def _extract_cover(images: Any) -> str:
    if not isinstance(images, dict):
        return ""
    for key in ("large", "common", "medium", "small"):
        val = images.get(key)
        if val:
            return str(val)
    return ""


def _extract_api_aliases(infobox: Any) -> list[str]:
    if not isinstance(infobox, list):
        return []
    aliases: list[str] = []
    for item in infobox:
        if not isinstance(item, dict) or item.get("key") != "别名":
            continue
        val = item.get("value")
        if isinstance(val, str) and val.strip():
            aliases.append(val.strip())
        elif isinstance(val, list):
            for entry in val:
                if isinstance(entry, dict) and entry.get("v"):
                    aliases.append(str(entry["v"]).strip())
    return list(dict.fromkeys(aliases))


class CatalogService:
    """Unified catalog search (local Archive + FTS5 + Bangumi API fallback) and Series library."""

    def __init__(self, settings: Settings, bgm_api: BangumiApiClient) -> None:
        self.settings = settings
        self.bgm_api = bgm_api
        self._facets_cache: dict[str, Any] | None = None
        self._facets_cache_at: float = 0.0

    def invalidate_facets_cache(self) -> None:
        self._facets_cache = None
        self._facets_cache_at = 0.0

    async def upsert_subject_from_api(
        self, session: AsyncSession, payload: dict[str, Any], *, air_weekday: int | None = None
    ) -> BgmSubject:
        sid = int(payload["id"])
        existing = await session.get(BgmSubject, sid)
        cover = _extract_cover(payload.get("images"))
        aliases = _extract_api_aliases(payload.get("infobox"))
        raw_studio = _extract_api_infobox_field(
            payload.get("infobox"), ("动画制作", "制作公司", "制作", "出品")
        )
        studio = _clean_studio(raw_studio) if raw_studio else ""
        raw_region = _extract_api_infobox_field(
            payload.get("infobox"), ("国家/地区", "地区", "制片国家/地区", "国家")
        )
        rating = payload.get("rating") or {}
        score = float(rating.get("score") or payload.get("score") or 0.0)
        rank = int(rating.get("rank") or payload.get("rank") or 0)
        meta_tags = [str(t).strip() for t in (payload.get("meta_tags") or []) if str(t).strip()]
        user_tags_raw = payload.get("tags") or []
        user_tags = [
            str(t["name"]).strip() if isinstance(t, dict) else str(t).strip()
            for t in user_tags_raw[:25]
            if (isinstance(t, dict) and t.get("name")) or isinstance(t, str)
        ]
        tags = list(dict.fromkeys([*meta_tags, *user_tags]))[:25]
        region = infer_region(raw_region, meta_tags, user_tags)

        existing_cover = (
            existing.cover_url
            if existing and existing.cover_url and existing.cover_url != "__none__"
            else ""
        )

        row = {
            "id": sid,
            "name": str(payload.get("name") or (existing.name if existing else "")).strip(),
            "name_cn": str(payload.get("name_cn") or (existing.name_cn if existing else "")).strip(),
            "aliases": aliases or (existing.aliases if existing else []),
            "platform": str(payload.get("platform") or (existing.platform if existing else "")),
            "studio": studio or (existing.studio if existing else ""),
            "region": region or (existing.region if existing else ""),
            "air_date": str(
                payload.get("date")
                or payload.get("air_date")
                or (existing.air_date if existing else "")
            ),
            "air_weekday": (
                air_weekday
                if air_weekday is not None
                else (existing.air_weekday if existing else None)
            ),
            "total_episodes": int(
                payload.get("total_episodes")
                or payload.get("eps")
                or (existing.total_episodes if existing else 0)
            ),
            "summary": str(payload.get("summary") or (existing.summary if existing else "")),
            "score": score or (existing.score if existing else 0.0),
            "rank": rank or (existing.rank if existing else 0),
            "nsfw": bool(payload.get("nsfw", existing.nsfw if existing else False)),
            "tags": tags or (existing.tags if existing else []),
            "cover_url": cover or existing_cover,
            "source": "api",
            "updated_at": datetime.now(timezone.utc),
        }

        stmt = sqlite_insert(BgmSubject).values([row])
        stmt = stmt.on_conflict_do_update(
            index_elements=[BgmSubject.id],
            set_={k: getattr(stmt.excluded, k) for k in row if k != "id"},
        )
        await session.execute(stmt)
        await upsert_fts_rows(session, [row])
        await session.commit()
        if existing is not None:
            await session.refresh(existing)
            return existing
        return (await session.get(BgmSubject, sid))  # type: ignore[return-value]

    async def upsert_episodes_from_api(
        self, session: AsyncSession, subject_id: int, episodes: list[dict[str, Any]]
    ) -> int:
        if not episodes:
            return 0
        rows = [
            {
                "id": int(ep["id"]),
                "subject_id": subject_id,
                "ep_type": int(ep.get("type", 0)),
                "sort": float(ep.get("sort") or ep.get("ep") or 0.0),
                "name": str(ep.get("name") or "").strip(),
                "name_cn": str(ep.get("name_cn") or "").strip(),
                "air_date": str(ep.get("airdate") or "").strip(),
                "duration": str(ep.get("duration") or "").strip(),
            }
            for ep in episodes
        ]
        stmt = sqlite_insert(BgmEpisode).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=[BgmEpisode.id],
            set_={
                "subject_id": stmt.excluded.subject_id,
                "ep_type": stmt.excluded.ep_type,
                "sort": stmt.excluded.sort,
                "name": stmt.excluded.name,
                "name_cn": stmt.excluded.name_cn,
                "air_date": stmt.excluded.air_date,
                "duration": stmt.excluded.duration,
            },
        )
        await session.execute(stmt)
        await session.commit()
        return len(rows)

    async def sync_calendar(self, session: AsyncSession) -> list[dict[str, Any]]:
        """Pull Bangumi `/calendar` and upsert currently airing anime into local cache."""
        calendar = await self.bgm_api.get_calendar()
        synced_count = 0
        for day_block in calendar:
            weekday_id = int((day_block.get("weekday") or {}).get("id") or 0) or None
            for item in day_block.get("items") or []:
                if int(item.get("type", 2)) != 2:
                    continue
                await self.upsert_subject_from_api(session, item, air_weekday=weekday_id)
                synced_count += 1
        logger.info("Synced %d airing anime from Bangumi /calendar", synced_count)
        return calendar

    async def search(
        self,
        session: AsyncSession,
        query: str,
        *,
        limit: int = 20,
        allow_api_fallback: bool = True,
    ) -> list[BgmSubject]:
        q = query.strip()
        if not q:
            stmt = select(BgmSubject).order_by(BgmSubject.air_date.desc()).limit(limit)
            return list((await session.execute(stmt)).scalars().all())

        # Exact Bangumi ID lookup if query is purely numeric
        if q.isdigit():
            direct = await session.get(BgmSubject, int(q))
            if direct is not None:
                return [direct]
            if allow_api_fallback:
                try:
                    raw = await self.bgm_api.get_subject(int(q))
                    return [await self.upsert_subject_from_api(session, raw)]
                except Exception:
                    return []
        matched_ids: list[int] = []
        seen: set[int] = set()

        # 1. FTS5 search (fast token match across name, name_cn, aliases)
        safe_tokens = [tok for tok in re.findall(r"[\w\u4e00-\u9fff\u3040-\u30ff]+", q) if tok]
        if safe_tokens:
            fts_expr = " ".join(f'"{tok}"*' for tok in safe_tokens)
            try:
                rows = (
                    await session.execute(
                        text(
                            "SELECT subject_id FROM bgm_subjects_fts "
                            "WHERE bgm_subjects_fts MATCH :expr LIMIT :limit"
                        ),
                        {"expr": fts_expr, "limit": limit * 2},
                    )
                ).fetchall()
                for row in rows:
                    sid = int(row[0])
                    if sid not in seen:
                        seen.add(sid)
                        matched_ids.append(sid)
            except Exception as exc:
                logger.debug("FTS5 query fallback (%s): %s", fts_expr, exc)

        # 2. Substring LIKE search (covers partial CJK substrings like '芙莉莲' or '药屋')
        if len(matched_ids) < limit:
            like_pat = f"%{q}%"
            stmt = (
                select(BgmSubject.id)
                .where(
                    or_(
                        BgmSubject.name.ilike(like_pat),
                        BgmSubject.name_cn.ilike(like_pat),
                        text("CAST(aliases AS TEXT) LIKE :pat"),
                    )
                )
                .params(pat=like_pat)
                .order_by(BgmSubject.score.desc(), BgmSubject.air_date.desc())
                .limit(limit * 2)
            )
            for sid in (await session.execute(stmt)).scalars().all():
                if sid not in seen:
                    seen.add(sid)
                    matched_ids.append(sid)

        if matched_ids:
            subjects = list(
                (
                    await session.execute(
                        select(BgmSubject).where(BgmSubject.id.in_(matched_ids[:limit]))
                    )
                )
                .scalars()
                .all()
            )
            order_map = {sid: idx for idx, sid in enumerate(matched_ids)}
            subjects.sort(key=lambda s: order_map.get(s.id, 9999))
            return subjects[:limit]

        # 3. Cache-miss穿透 to Bangumi API
        if allow_api_fallback:
            try:
                api_items = await self.bgm_api.search_anime(q, limit=limit)
                results: list[BgmSubject] = []
                for item in api_items:
                    results.append(await self.upsert_subject_from_api(session, item))
                return results
            except Exception as exc:
                logger.warning("Bangumi API fallback search failed for '%s': %s", q, exc)

        return []

    async def _build_browse_query_parts(
        self,
        session: AsyncSession,
        *,
        q: str = "",
        year: str = "",
        season: str = "",
        weekday: int | None = None,
        platform: str = "",
        studio: str = "",
        region: str = "",
        tag: str = "",
        min_score: float | None = None,
        hide_nsfw: bool = True,
        sort: str = "air_date_desc",
    ) -> tuple[list[Any], list[Any], str]:
        conditions: list[Any] = []
        clean_q = q.strip()

        if hide_nsfw:
            conditions.append(BgmSubject.nsfw.is_(False))

        if clean_q:
            if clean_q.isdigit():
                conditions.append(BgmSubject.id == int(clean_q))
            else:
                fts_ids: list[int] = []
                safe_tokens = [
                    tok for tok in re.findall(r"[\w\u4e00-\u9fff\u3040-\u30ff]+", clean_q) if tok
                ]
                if safe_tokens:
                    fts_expr = " ".join(f'"{tok}"*' for tok in safe_tokens)
                    try:
                        rows = (
                            await session.execute(
                                text(
                                    "SELECT subject_id FROM bgm_subjects_fts "
                                    "WHERE bgm_subjects_fts MATCH :expr LIMIT 500"
                                ),
                                {"expr": fts_expr},
                            )
                        ).fetchall()
                        fts_ids = [int(r[0]) for r in rows]
                    except Exception:
                        fts_ids = []

                like_pat = f"%{clean_q}%"
                text_conds = [
                    BgmSubject.name.ilike(like_pat),
                    BgmSubject.name_cn.ilike(like_pat),
                    BgmSubject.studio.ilike(like_pat),
                    text(
                        "EXISTS (SELECT 1 FROM json_each(bgm_subjects.aliases) "
                        "WHERE json_each.value LIKE :q_pat)"
                    ).bindparams(q_pat=like_pat),
                ]
                if fts_ids:
                    text_conds.append(BgmSubject.id.in_(fts_ids))
                conditions.append(or_(*text_conds))

        clean_year = year.strip()
        if clean_year:
            if re.match(r"^\d{4}$", clean_year):
                conditions.append(BgmSubject.air_date.like(f"{clean_year}-%"))
            elif clean_year == "2020s":
                conditions.append(BgmSubject.air_date >= "2020-01-01")
                conditions.append(BgmSubject.air_date < "2030-01-01")
            elif clean_year == "2010s":
                conditions.append(BgmSubject.air_date >= "2010-01-01")
                conditions.append(BgmSubject.air_date < "2020-01-01")
            elif clean_year == "2000s":
                conditions.append(BgmSubject.air_date >= "2000-01-01")
                conditions.append(BgmSubject.air_date < "2010-01-01")
            elif clean_year == "classic":
                conditions.append(BgmSubject.air_date != "")
                conditions.append(BgmSubject.air_date < "2000-01-01")

        clean_season = season.strip().lower()
        if clean_season in _SEASON_MONTHS:
            months = _SEASON_MONTHS[clean_season]
            conditions.append(or_(*(BgmSubject.air_date.like(f"____-{m}-%") for m in months)))

        if weekday is not None and 1 <= weekday <= 7:
            conditions.append(BgmSubject.air_weekday == weekday)

        if platform.strip():
            conditions.append(BgmSubject.platform == platform.strip())

        if studio.strip():
            conditions.append(BgmSubject.studio.ilike(f"%{studio.strip()}%"))

        if region.strip():
            if region.strip() == "其他":
                conditions.append(or_(BgmSubject.region == "", BgmSubject.region == "其他"))
            else:
                conditions.append(BgmSubject.region == region.strip())

        if tag.strip():
            conditions.append(
                text(
                    "EXISTS (SELECT 1 FROM json_each(bgm_subjects.tags) "
                    "WHERE json_each.value = :tag_val)"
                ).bindparams(tag_val=tag.strip())
            )

        if min_score is not None and min_score > 0:
            conditions.append(BgmSubject.score >= min_score)

        # Sorting
        if sort == "score_desc":
            order_by: list[Any] = [
                case((BgmSubject.rank > 0, 0), else_=1),
                BgmSubject.score.desc(),
                BgmSubject.rank.asc(),
                BgmSubject.air_date.desc(),
            ]
        elif sort == "rank_asc":
            order_by = [
                case((BgmSubject.rank > 0, 0), else_=1),
                BgmSubject.rank.asc(),
                BgmSubject.score.desc(),
            ]
        elif sort == "id_desc":
            order_by = [BgmSubject.id.desc()]
        else:  # air_date_desc
            order_by = [BgmSubject.air_date.desc(), BgmSubject.score.desc(), BgmSubject.id.desc()]

        return conditions, order_by, clean_q

    async def browse_unsubscribed_ids(
        self,
        session: AsyncSession,
        *,
        q: str = "",
        year: str = "",
        season: str = "",
        weekday: int | None = None,
        platform: str = "",
        studio: str = "",
        region: str = "",
        tag: str = "",
        min_score: float | None = None,
        hide_nsfw: bool = True,
        sort: str = "air_date_desc",
        max_ids: int = 1000,
    ) -> dict[str, Any]:
        """Return all matching unsubscribed Bangumi subject IDs across all pages."""
        conditions, order_by, _ = await self._build_browse_query_parts(
            session,
            q=q,
            year=year,
            season=season,
            weekday=weekday,
            platform=platform,
            studio=studio,
            region=region,
            tag=tag,
            min_score=min_score,
            hide_nsfw=hide_nsfw,
            sort=sort,
        )
        conditions.append(BgmSubject.id.notin_(select(Series.bangumi_id)))

        total_unsubscribed = int(
            (await session.execute(select(func.count(BgmSubject.id)).where(*conditions))).scalar_one()
        )
        rows = (
            await session.execute(
                select(BgmSubject.id).where(*conditions).order_by(*order_by).limit(max_ids)
            )
        ).scalars().all()
        ids = [int(x) for x in rows]
        return {
            "total_unsubscribed": total_unsubscribed,
            "ids": ids,
            "truncated": total_unsubscribed > len(ids),
            "max_ids": max_ids,
        }

    async def browse(
        self,
        session: AsyncSession,
        *,
        q: str = "",
        year: str = "",
        season: str = "",
        weekday: int | None = None,
        platform: str = "",
        studio: str = "",
        region: str = "",
        tag: str = "",
        min_score: float | None = None,
        hide_nsfw: bool = True,
        hide_subscribed: bool = False,
        sort: str = "air_date_desc",
        page: int = 1,
        page_size: int = 24,
        allow_api_fallback: bool = True,
    ) -> dict[str, Any]:
        """Paginated, multi-filter Bangumi catalog browsing."""
        conditions, order_by, clean_q = await self._build_browse_query_parts(
            session,
            q=q,
            year=year,
            season=season,
            weekday=weekday,
            platform=platform,
            studio=studio,
            region=region,
            tag=tag,
            min_score=min_score,
            hide_nsfw=hide_nsfw,
            sort=sort,
        )
        if hide_subscribed:
            conditions.append(BgmSubject.id.notin_(select(Series.bangumi_id)))

        count_stmt = select(func.count(BgmSubject.id))
        if conditions:
            count_stmt = count_stmt.where(*conditions)
        total = int((await session.execute(count_stmt)).scalar_one())

        # Cache-miss API fallback when searching a fresh keyword with zero local matches
        if total == 0 and clean_q and allow_api_fallback and page == 1:
            try:
                if clean_q.isdigit():
                    raw = await self.bgm_api.get_subject(int(clean_q))
                    await self.upsert_subject_from_api(session, raw)
                else:
                    api_items = await self.bgm_api.search_anime(
                        clean_q, limit=min(page_size, 25)
                    )
                    for item in api_items:
                        await self.upsert_subject_from_api(session, item)
                total = int((await session.execute(count_stmt)).scalar_one())
            except Exception as exc:
                logger.debug("Catalog browse API fallback skipped for '%s': %s", clean_q, exc)

        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
        safe_page = min(max(1, page), total_pages)
        offset = (safe_page - 1) * page_size

        data_stmt = select(BgmSubject)
        if conditions:
            data_stmt = data_stmt.where(*conditions)
        data_stmt = data_stmt.order_by(*order_by).offset(offset).limit(page_size)
        subjects = list((await session.execute(data_stmt)).scalars().all())

        # Batch-check which subjects on this page are already subscribed in `series`
        sub_map: dict[int, int] = {}
        if subjects:
            sids = [s.id for s in subjects]
            rows = (
                await session.execute(
                    select(Series.bangumi_id, Series.id).where(Series.bangumi_id.in_(sids))
                )
            ).all()
            sub_map = {int(r[0]): int(r[1]) for r in rows}

        missing_cover_ids: list[int] = []
        serialized_items: list[dict[str, Any]] = []
        for s in subjects:
            raw_cover = s.cover_url or ""
            if not raw_cover:
                missing_cover_ids.append(s.id)
            clean_cover = "" if raw_cover == "__none__" else raw_cover
            serialized_items.append(
                {
                    "id": s.id,
                    "name": s.name,
                    "name_cn": s.name_cn,
                    "aliases": s.aliases or [],
                    "platform": s.platform or "",
                    "studio": s.studio or "",
                    "region": s.region or "",
                    "air_date": s.air_date or "",
                    "air_weekday": s.air_weekday,
                    "total_episodes": s.total_episodes or 0,
                    "summary": s.summary or "",
                    "score": s.score or 0.0,
                    "rank": s.rank or 0,
                    "nsfw": bool(s.nsfw),
                    "tags": s.tags or [],
                    "cover_url": clean_cover,
                    "source": s.source or "archive",
                    "subscribed": s.id in sub_map,
                    "series_id": sub_map.get(s.id),
                }
            )

        return {
            "items": serialized_items,
            "total": total,
            "page": safe_page,
            "page_size": page_size,
            "total_pages": total_pages,
            "missing_cover_ids": missing_cover_ids,
        }

    async def get_facets(self, session: AsyncSession, *, force: bool = False) -> dict[str, Any]:
        """Return available filter facets (years, regions, platforms, top studios, top tags)."""
        now = time.monotonic()
        if not force and self._facets_cache is not None and (now - self._facets_cache_at) < 60.0:
            return self._facets_cache

        # Years
        year_rows = (
            await session.execute(
                text(
                    "SELECT substr(air_date, 1, 4) AS y, COUNT(*) AS cnt "
                    "FROM bgm_subjects WHERE length(air_date) >= 4 "
                    "AND substr(air_date, 1, 4) GLOB '[0-9][0-9][0-9][0-9]' "
                    "GROUP BY y ORDER BY y DESC LIMIT 45"
                )
            )
        ).fetchall()
        years = [{"name": str(r[0]), "count": int(r[1])} for r in year_rows]

        # Regions
        reg_rows = (
            await session.execute(
                select(BgmSubject.region, func.count(BgmSubject.id))
                .where(BgmSubject.region != "")
                .group_by(BgmSubject.region)
                .order_by(func.count(BgmSubject.id).desc())
            )
        ).all()
        regions = [{"name": str(r[0]), "count": int(r[1])} for r in reg_rows]

        # Platforms
        plat_rows = (
            await session.execute(
                select(BgmSubject.platform, func.count(BgmSubject.id))
                .where(BgmSubject.platform != "")
                .group_by(BgmSubject.platform)
                .order_by(func.count(BgmSubject.id).desc())
            )
        ).all()
        platforms = [{"name": str(r[0]), "count": int(r[1])} for r in plat_rows]

        # Top Studios (expanded to 300 for searchable autocomplete dropdown)
        studio_rows = (
            await session.execute(
                select(BgmSubject.studio, func.count(BgmSubject.id))
                .where(BgmSubject.studio != "")
                .group_by(BgmSubject.studio)
                .order_by(func.count(BgmSubject.id).desc())
                .limit(300)
            )
        ).all()
        studios = [{"name": str(r[0]), "count": int(r[1])} for r in studio_rows]

        # Top curated/popular Tags (sampled across top 6000 ranked/recent subjects for speed)
        tag_rows = (
            await session.execute(
                select(BgmSubject.tags)
                .where(BgmSubject.nsfw.is_(False))
                .order_by(BgmSubject.score.desc(), BgmSubject.air_date.desc())
                .limit(6000)
            )
        ).scalars().all()
        tag_counter: Counter[str] = Counter()
        for tlist in tag_rows:
            if not isinstance(tlist, list):
                continue
            for t in tlist[:10]:
                ts = str(t).strip()
                if not ts or ts in _NOISE_TAGS or _YEAR_MONTH_TAG_RE.match(ts) or len(ts) > 12:
                    continue
                tag_counter[ts] += 1
        tags = [{"name": k, "count": v} for k, v in tag_counter.most_common(40)]

        facets = {
            "years": years,
            "regions": regions,
            "platforms": platforms,
            "studios": studios,
            "tags": tags,
        }
        self._facets_cache = facets
        self._facets_cache_at = now
        return facets

    async def get_subject_detail(
        self,
        session: AsyncSession,
        subject_id: int,
        *,
        refresh_from_api: bool = False,
        skip_api_fetch: bool = False,
    ) -> dict[str, Any] | None:
        subject = await session.get(BgmSubject, subject_id)
        if subject is None or (not skip_api_fetch and (refresh_from_api or not subject.cover_url)):
            try:
                raw = await self.bgm_api.get_subject(subject_id)
                subject = await self.upsert_subject_from_api(session, raw)
            except Exception as exc:
                logger.debug("Bangumi API detail supplement skipped for %s: %s", subject_id, exc)
                if subject is None:
                    return None

        episodes = list(
            (
                await session.execute(
                    select(BgmEpisode)
                    .where(BgmEpisode.subject_id == subject_id)
                    .order_by(BgmEpisode.ep_type.asc(), BgmEpisode.sort.asc())
                )
            )
            .scalars()
            .all()
        )
        if not skip_api_fetch and (not episodes or refresh_from_api):
            try:
                api_eps = await self.bgm_api.get_episodes(subject_id)
                await self.upsert_episodes_from_api(session, subject_id, api_eps)
                episodes = list(
                    (
                        await session.execute(
                            select(BgmEpisode)
                            .where(BgmEpisode.subject_id == subject_id)
                            .order_by(BgmEpisode.ep_type.asc(), BgmEpisode.sort.asc())
                        )
                    )
                    .scalars()
                    .all()
                )
            except Exception as exc:
                logger.debug("Bangumi API episodes supplement skipped for %s: %s", subject_id, exc)

        rels = list(
            (
                await session.execute(
                    select(BgmRelation).where(BgmRelation.subject_id == subject_id)
                )
            )
            .scalars()
            .all()
        )
        rel_ids = [r.related_subject_id for r in rels]
        rel_subjects_map: dict[int, BgmSubject] = {}
        if rel_ids:
            rel_subjects = (
                await session.execute(select(BgmSubject).where(BgmSubject.id.in_(rel_ids)))
            ).scalars().all()
            rel_subjects_map = {s.id: s for s in rel_subjects}

        return {
            "subject": subject,
            "episodes": episodes,
            "relations": [
                {
                    "related_subject_id": r.related_subject_id,
                    "relation_type": r.relation_type,
                    "name": rel_subjects_map[r.related_subject_id].name
                    if r.related_subject_id in rel_subjects_map
                    else "",
                    "name_cn": rel_subjects_map[r.related_subject_id].name_cn
                    if r.related_subject_id in rel_subjects_map
                    else "",
                }
                for r in rels
            ],
        }

    async def subscribe_series(
        self,
        session: AsyncSession,
        *,
        bangumi_id: int,
        tmdb_id: int | None = None,
        season: int = 1,
        media_type: str = "",
        preset_id: int | None = None,
        downloader_type: str = "",
        target_dir: str = "",
        naming_preset_id: str = "",
        transfer_mode: str = "",
        mikan_bangumi_id: str = "",
        search_keywords: list[str] | None = None,
        filter_rules: dict[str, Any] | None = None,
        subscribe_mode: str = "",
        bd_upgrade_rule_id: int | None = None,
        skip_api_fetch: bool = False,
    ) -> Series:
        existing = (
            await session.execute(select(Series).where(Series.bangumi_id == bangumi_id))
        ).scalar_one_or_none()
        if existing is not None:
            raise ValueError(f"Bangumi 条目 {bangumi_id} 已在订阅库中 (series_id={existing.id})")

        preset: SubscriptionPreset | None = None
        if preset_id is not None:
            preset = await session.get(SubscriptionPreset, preset_id)
            if preset is None:
                raise ValueError(f"未找到订阅预设 {preset_id}")

        detail = await self.get_subject_detail(
            session, bangumi_id, skip_api_fetch=skip_api_fetch
        )
        if detail is None:
            raise ValueError(f"未找到 Bangumi 条目 {bangumi_id}")

        subject: BgmSubject = detail["subject"]
        bgm_episodes: list[BgmEpisode] = detail["episodes"]

        inferred_media_type = media_type or (
            "movie" if subject.platform in ("剧场版", "Movie", "MOVIE") else "tv"
        )
        default_keywords = search_keywords or [
            k for k in dict.fromkeys([subject.name_cn, subject.name, *(subject.aliases[:3])]) if k
        ]

        resolved_downloader = (
            downloader_type
            or (preset.downloader_type if preset else "")
            or self.settings.default_downloader_type
            or "p115"
        )
        default_target = (
            self.settings.qb_default_target_dir
            if resolved_downloader == "qbittorrent"
            else self.settings.p115_default_target_dir
        )
        default_transfer = (
            self.settings.qb_default_transfer_mode
            if resolved_downloader == "qbittorrent"
            else self.settings.p115_default_transfer_mode
        )

        preset_rules: dict[str, Any] = {}
        if preset is not None:
            preset_rules = {
                "preferred_subgroups": list(preset.preferred_subgroups or []),
                "fallback_subgroups": list(preset.fallback_subgroups or []),
                "allow_any_fallback": bool(preset.allow_any_fallback),
                "include_keywords": list(preset.include_keywords or []),
                "exclude_keywords": list(preset.exclude_keywords or []),
                "preferred_resolutions": list(preset.preferred_resolutions or []),
                "preferred_languages": list(preset.preferred_languages or []),
                "channels": list(preset.channels or ["mikan", "dmhy", "nyaa"]),
            }
            if preset.min_size_mb is not None:
                preset_rules["min_size_mb"] = preset.min_size_mb
            if preset.max_size_mb is not None:
                preset_rules["max_size_mb"] = preset.max_size_mb

        merged_rules = {**preset_rules, **(filter_rules or {})}

        resolved_mode = subscribe_mode or (preset.subscribe_mode if preset else "") or "web_only"
        resolved_bd_rule_id = (
            bd_upgrade_rule_id
            if bd_upgrade_rule_id is not None
            else (preset.bd_upgrade_rule_id if preset else None)
        )
        if resolved_mode == "web_only" or resolved_bd_rule_id is None:
            initial_bd_status = "disabled"
            initial_bd_next: datetime | None = None
        elif resolved_mode == "bd_only":
            initial_bd_status = "searching"
            initial_bd_next = datetime.now(timezone.utc)
        else:
            initial_bd_status = "waiting_air"
            initial_bd_next = None

        series = Series(
            bangumi_id=bangumi_id,
            tmdb_id=tmdb_id,
            title=subject.name_cn or subject.name,
            original_title=subject.name,
            cover_url="" if subject.cover_url == "__none__" else subject.cover_url,
            media_type=inferred_media_type,
            season=season,
            monitored=True,
            air_date=subject.air_date,
            total_episodes=subject.total_episodes
            or sum(1 for e in bgm_episodes if e.ep_type == 0),
            preset_id=preset.id if preset else None,
            downloader_type=resolved_downloader,
            target_dir=target_dir or (preset.target_dir if preset else "") or default_target,
            naming_preset_id=naming_preset_id or (preset.naming_preset_id if preset else ""),
            transfer_mode=transfer_mode
            or (preset.transfer_mode if preset else "")
            or default_transfer,
            mikan_bangumi_id=mikan_bangumi_id,
            search_keywords=default_keywords,
            filter_rules=merged_rules,
            subscribe_mode=resolved_mode,
            bd_upgrade_rule_id=resolved_bd_rule_id,
            bd_status=initial_bd_status,
            bd_next_check_at=initial_bd_next,
        )
        session.add(series)
        await session.flush()

        # Populate main + SP episodes into SeriesEpisode
        seen_keys: set[tuple[int, int, int]] = set()
        created_eps: list[SeriesEpisode] = []
        for ep in bgm_episodes:
            if ep.ep_type not in (0, 1):
                continue
            ep_num = int(ep.sort)
            ep_season = 0 if ep.ep_type == 1 else season
            key = (ep_season, ep_num, ep.ep_type)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            ep_obj = SeriesEpisode(
                series_id=series.id,
                bgm_episode_id=ep.id,
                season=ep_season,
                ep_number=ep_num,
                ep_type=ep.ep_type,
                title=ep.name_cn or ep.name,
                air_date=ep.air_date,
                status=EpisodeStatus.MISSING,
            )
            session.add(ep_obj)
            created_eps.append(ep_obj)

        # If `web_and_bd` and the anime already finished airing, promote straight to `searching`
        if resolved_mode == "web_and_bd" and resolved_bd_rule_id is not None:
            from app.services.indexers.bd_scanner import is_series_finished_airing

            if is_series_finished_airing(series, created_eps):
                series.bd_status = "searching"
                series.bd_next_check_at = datetime.now(timezone.utc)

        await session.commit()
        await session.refresh(series)
        return series

    async def get_series_episode_stats(self, session: AsyncSession, series_id: int) -> dict[str, int]:
        rows = (
            await session.execute(
                select(SeriesEpisode.status, func.count(SeriesEpisode.id))
                .where(SeriesEpisode.series_id == series_id, SeriesEpisode.ep_type == 0)
                .group_by(SeriesEpisode.status)
            )
        ).all()
        counts = {str(status): int(cnt) for status, cnt in rows}
        total = sum(counts.values())
        return {
            "total": total,
            "available": counts.get(EpisodeStatus.AVAILABLE.value, 0),
            "grabbed": counts.get(EpisodeStatus.GRABBED.value, 0),
            "missing": counts.get(EpisodeStatus.MISSING.value, 0),
        }

    async def sync_series_episodes_from_task(
        self, session: AsyncSession, task: DownloadTask
    ) -> int:
        """Update subscribed SeriesEpisode records strictly from Anime Renamer's standard targets."""
        series: Series | None = None
        if task.series_id is not None:
            series = await session.get(Series, task.series_id)
        if series is None and task.bangumi_id is not None:
            series = (
                await session.execute(
                    select(Series).where(Series.bangumi_id == task.bangumi_id)
                )
            ).scalar_one_or_none()
        if series is None:
            return 0

        # If task was undone, revert episodes linked to this operation_id back to missing
        if task.status == "undone" and task.renamer_operation_id:
            eps = list(
                (
                    await session.execute(
                        select(SeriesEpisode).where(
                            SeriesEpisode.series_id == series.id,
                            SeriesEpisode.renamer_operation_id == task.renamer_operation_id,
                        )
                    )
                )
                .scalars()
                .all()
            )
            for ep in eps:
                ep.status = EpisodeStatus.MISSING
                ep.file_path = ""
                ep.renamer_operation_id = ""
                ep.subgroup = ""
                ep.subgroup_tier = ""
            await session.commit()
            return len(eps)

        # Collect all newly produced target paths (videos + subtitles + sidecars) to protect them during upgrade cleanup
        new_target_paths: set[Path] = set()
        ep_to_path: dict[tuple[int, int], str] = {}
        for target in task.ingested_targets or []:
            if str(target.get("status", "")).lower() not in ("", "done"):
                continue
            target_path = str(target.get("target_path") or "")
            if target_path:
                resolved_new = self._resolve_media_file_path(target_path)
                if resolved_new is not None:
                    new_target_paths.add(resolved_new)
            if str(target.get("category", "")).lower() not in ("", "video"):
                continue
            s_val = target.get("season")
            e_val = target.get("episode")
            if s_val is not None and e_val is not None:
                ep_to_path[(int(s_val), int(e_val))] = target_path
            else:
                m = re.search(r"\bS(\d{1,3})E(\d{1,4})\b", target_path, re.IGNORECASE)
                if m:
                    ep_to_path[(int(m.group(1)), int(m.group(2)))] = target_path

        for ep_code in task.ingested_episodes or []:
            m = _EP_CODE_RE.match(ep_code)
            if m:
                key = (int(m.group(1)), int(m.group(2)))
                ep_to_path.setdefault(key, "")

        if not ep_to_path:
            return 0

        is_bd_task = (
            task.upgrade_kind == "bd"
            or parse_anime_title(task.source_title or "").source == "BDRip"
        )
        task_source_tier = "bd" if is_bd_task else "web"
        new_qb_hash = (
            (task.info_hash or "").strip().lower()
            if task.downloader_type == "qbittorrent"
            else ""
        )

        old_paths_to_cleanup: list[str] = list(task.replaces_file_paths or [])
        extra_old_qb_hashes: list[str] = list(task.replaces_qb_hashes or [])
        updated = 0
        for (s_num, e_num), file_path in ep_to_path.items():
            ep_type = 1 if s_num == 0 else 0
            ep = (
                await session.execute(
                    select(SeriesEpisode).where(
                        SeriesEpisode.series_id == series.id,
                        SeriesEpisode.season == s_num,
                        SeriesEpisode.ep_number == e_num,
                        SeriesEpisode.ep_type == ep_type,
                    )
                )
            ).scalar_one_or_none()
            if ep is None:
                ep = SeriesEpisode(
                    series_id=series.id,
                    season=s_num,
                    ep_number=e_num,
                    ep_type=ep_type,
                    status=EpisodeStatus.AVAILABLE,
                    file_path=file_path,
                    renamer_operation_id=task.renamer_operation_id,
                    subgroup=task.subgroup or "",
                    subgroup_tier=task.subgroup_tier or "",
                    source_tier=task_source_tier,
                    qb_info_hash=new_qb_hash,
                )
                session.add(ep)
            else:
                if task.is_upgrade and ep.file_path:
                    old_paths_to_cleanup.append(ep.file_path)
                if task.is_upgrade and ep.qb_info_hash and ep.qb_info_hash.lower() != new_qb_hash:
                    extra_old_qb_hashes.append(ep.qb_info_hash.lower())
                ep.status = EpisodeStatus.AVAILABLE
                ep.file_path = file_path or ep.file_path
                ep.renamer_operation_id = task.renamer_operation_id
                if task.subgroup:
                    ep.subgroup = task.subgroup
                if task.subgroup_tier:
                    ep.subgroup_tier = task.subgroup_tier
                if is_bd_task or not ep.source_tier:
                    ep.source_tier = task_source_tier
                if new_qb_hash:
                    ep.qb_info_hash = new_qb_hash
            updated += 1

        # Persist any newly discovered replaced qB hashes back onto task for orchestrator cleanup
        if extra_old_qb_hashes:
            task.replaces_qb_hashes = list(dict.fromkeys(extra_old_qb_hashes))

        # Clean up superseded video files and stale external subtitles on upgrade
        if task.is_upgrade and old_paths_to_cleanup:
            removed = await asyncio.to_thread(
                self._cleanup_replaced_episode_files, old_paths_to_cleanup, new_target_paths
            )
            if removed > 0:
                logger.info(
                    "Upgrade cleanup for task=%s removed %d stale file(s)/subtitle(s)",
                    task.id,
                    removed,
                )

        # Update Series BD upgrade state machine when a BD release is ingested
        if is_bd_task and updated > 0:
            rule: BdUpgradeRule | None = None
            if series.bd_upgrade_rule_id is not None:
                rule = await session.get(BdUpgradeRule, series.bd_upgrade_rule_id)

            eff_rank = task.bd_subgroup_rank
            if eff_rank is None and rule is not None:
                pref_groups = [g.strip().lower() for g in (rule.preferred_subgroups or []) if g.strip()]
                sub_low = (task.subgroup or "").strip().lower()
                eff_rank = 999
                for idx, g_low in enumerate(pref_groups):
                    if sub_low and g_low in sub_low:
                        eff_rank = idx
                        break

            if task.subgroup:
                series.bd_subgroup = task.subgroup
            if eff_rank is not None and (
                series.bd_subgroup_rank is None or eff_rank < series.bd_subgroup_rank
            ):
                series.bd_subgroup_rank = eff_rank

            series.bd_empty_checks = 0
            if series.bd_subgroup_rank == 0 or (
                rule is not None and not (rule.preferred_subgroups or [])
            ):
                series.bd_status = "completed"
                series.bd_next_check_at = None
            elif rule is not None and series.subscribe_mode in ("web_and_bd", "bd_only"):
                from app.services.indexers.bd_scanner import compute_next_bd_check_at

                series.bd_status = "upgradable"
                series.bd_next_check_at = compute_next_bd_check_at(series, rule)

        await session.commit()
        return updated

    def _delete_throttle_delay_ms(self, *paths: Path) -> int:
        """Return safe jitter delay (ms) when deleting files on 115 / network-drive mounts."""
        engine_settings = build_engine_settings(self.settings)
        configured = configured_item_delay_ms(engine_settings)
        if should_throttle_paths(engine_settings, *paths):
            return configured if configured > 0 else 300
        # Also auto-protect configured 115 staging/library target directories
        p115_roots: list[Path] = []
        for raw in (self.settings.p115_staging_relative_path, self.settings.p115_default_target_dir):
            text_val = (raw or "").strip()
            if not text_val:
                continue
            cand = Path(text_val)
            if not cand.is_absolute():
                cand = self.settings.media_root / text_val.lstrip("/")
            try:
                p115_roots.append(cand.expanduser().resolve())
            except OSError:
                continue
        for p in paths:
            try:
                resolved = p.expanduser().resolve()
            except OSError:
                resolved = p
            if any(is_under(resolved, root) for root in p115_roots):
                return configured if configured > 0 else 300
        return 0

    def _cleanup_replaced_episode_files(
        self, old_paths: list[str], new_target_paths: set[Path]
    ) -> int:
        """Delete superseded fallback video files (when extension/name changed) and ANY stale
        external subtitles belonging to the replaced episode that were not output by the upgrade."""
        removed = 0
        seen_old: set[Path] = set()
        for raw in old_paths:
            old_vp = self._resolve_media_file_path(raw)
            if old_vp is None or old_vp in seen_old:
                continue
            seen_old.add(old_vp)
            parent_dir = old_vp.parent
            stem = old_vp.stem
            delay_ms = self._delete_throttle_delay_ms(old_vp)

            # 1. Remove old video file if new preferred video has a different filename/extension
            if old_vp not in new_target_paths and old_vp.exists() and old_vp.is_file():
                try:
                    old_vp.unlink()
                    removed += 1
                    if delay_ms > 0:
                        sleep_jitter_ms(delay_ms)
                except OSError as exc:
                    logger.warning("Failed to remove old fallback video %s: %s", old_vp, exc)

            if not parent_dir.exists() or not parent_dir.is_dir():
                continue

            # 2. Remove stale external subtitles (ALWAYS checked) and old NFO/thumb (if video path changed)
            video_changed = old_vp not in new_target_paths
            try:
                for sibling in list(parent_dir.iterdir()):
                    if not sibling.is_file() or sibling == old_vp:
                        continue
                    try:
                        sib_resolved = sibling.resolve()
                    except OSError:
                        continue
                    if sib_resolved in new_target_paths:
                        continue
                    ext = sibling.suffix.lower()
                    matches_stem = (
                        sibling.stem == stem
                        or sibling.name.startswith(f"{stem}.")
                        or sibling.name.startswith(f"{stem}-thumb")
                    )
                    if not matches_stem:
                        continue
                    if ext in _SUBTITLE_EXTS or (video_changed and ext in _META_EXTS):
                        try:
                            sibling.unlink()
                            removed += 1
                            if delay_ms > 0:
                                sleep_jitter_ms(delay_ms)
                        except OSError as exc:
                            logger.warning(
                                "Failed to remove stale fallback sidecar %s: %s", sibling, exc
                            )
            except OSError:
                pass
        return removed

    def _resolve_media_file_path(self, raw_path: str) -> Path | None:
        cleaned = (raw_path or "").strip()
        if not cleaned:
            return None
        p = Path(cleaned)
        if not p.is_absolute():
            p = self.settings.media_root / cleaned.lstrip("/")
        try:
            resolved = p.resolve()
            root_resolved = self.settings.media_root.resolve()
        except OSError:
            return None
        if resolved == root_resolved or (
            root_resolved != Path("/") and root_resolved not in resolved.parents
        ):
            return None
        if len(resolved.parts) < 3:
            return None
        # Never touch qBittorrent seeding/staging source folders
        for forbidden_raw in (self.settings.qb_save_path, self.settings.qb_relative_path):
            f_str = (forbidden_raw or "").strip()
            if not f_str:
                continue
            fp = Path(f_str)
            if not fp.is_absolute():
                fp = self.settings.media_root / f_str.lstrip("/")
            try:
                fp_res = fp.resolve()
                if resolved == fp_res or fp_res in resolved.parents:
                    return None
            except OSError:
                continue
        return resolved

    def _protected_root_dirs(self, series_target_dir: str = "") -> set[Path]:
        roots: set[Path] = {Path("/")}
        try:
            roots.add(self.settings.media_root.resolve())
        except OSError:
            pass
        for raw in (
            series_target_dir,
            self.settings.qb_default_target_dir,
            self.settings.p115_default_target_dir,
        ):
            r_str = (raw or "").strip()
            if not r_str:
                continue
            p = Path(r_str)
            if not p.is_absolute():
                p = self.settings.media_root / r_str.lstrip("/")
            try:
                roots.add(p.resolve())
            except OSError:
                pass
        return roots

    def _dir_has_videos(self, directory: Path) -> bool:
        try:
            for item in directory.rglob("*"):
                if item.is_file() and item.suffix.lower() in _VIDEO_EXTS:
                    return True
        except OSError:
            return True
        return False

    def _delete_ingested_files_for_series(
        self, file_paths: list[str], target_dir: str = ""
    ) -> tuple[int, int, list[str]]:
        deleted_files = 0
        deleted_dirs = 0
        errors: list[str] = []
        candidate_dirs: set[Path] = set()
        protected_roots = self._protected_root_dirs(target_dir)

        for raw in file_paths:
            vp = self._resolve_media_file_path(raw)
            if vp is None:
                continue
            parent_dir = vp.parent
            candidate_dirs.add(parent_dir)
            if _SEASON_DIR_RE.match(parent_dir.name):
                candidate_dirs.add(parent_dir.parent)

            if vp.exists() and vp.is_file():
                delay_ms = self._delete_throttle_delay_ms(vp)
                try:
                    vp.unlink()
                    deleted_files += 1
                    if delay_ms > 0:
                        sleep_jitter_ms(delay_ms)
                except OSError as exc:
                    errors.append(f"{vp}: {exc}")
                    continue

            # Delete companion sidecar files matching this episode's exact stem (.nfo, -thumb.jpg, subtitles)
            if parent_dir.exists() and parent_dir.is_dir():
                delay_ms = self._delete_throttle_delay_ms(parent_dir)
                stem = vp.stem
                try:
                    for sibling in list(parent_dir.iterdir()):
                        if not sibling.is_file() or sibling == vp:
                            continue
                        if sibling.suffix.lower() not in _SIDECAR_EXTS:
                            continue
                        if (
                            sibling.stem == stem
                            or sibling.name.startswith(f"{stem}.")
                            or sibling.name.startswith(f"{stem}-thumb")
                        ):
                            try:
                                sibling.unlink()
                                deleted_files += 1
                                if delay_ms > 0:
                                    sleep_jitter_ms(delay_ms)
                            except OSError as exc:
                                errors.append(f"{sibling}: {exc}")
                except OSError:
                    pass

        # Clean up emptied Season/Series directories (only when zero video files remain)
        for d in sorted(candidate_dirs, key=lambda p: len(p.parts), reverse=True):
            if d in protected_roots or len(d.parts) < 3:
                continue
            if not d.exists() or not d.is_dir():
                continue
            if self._dir_has_videos(d):
                continue
            delay_ms = self._delete_throttle_delay_ms(d)
            try:
                for leftover in sorted(d.rglob("*"), key=lambda p: len(p.parts), reverse=True):
                    if leftover.is_file():
                        if leftover.suffix.lower() in _SIDECAR_EXTS:
                            leftover.unlink()
                            deleted_files += 1
                            if delay_ms > 0:
                                sleep_jitter_ms(delay_ms)
                    elif leftover.is_dir():
                        try:
                            leftover.rmdir()
                            deleted_dirs += 1
                            if delay_ms > 0:
                                sleep_jitter_ms(delay_ms)
                        except OSError:
                            pass
                d.rmdir()
                deleted_dirs += 1
                if delay_ms > 0:
                    sleep_jitter_ms(delay_ms)
            except OSError:
                pass

        return deleted_files, deleted_dirs, errors

    async def delete_series_batch(
        self,
        session: AsyncSession,
        series_ids: list[int],
        *,
        delete_files: bool = False,
    ) -> dict[str, Any]:
        unique_ids = list(dict.fromkeys(series_ids))
        deleted_series_ids: list[int] = []
        not_found_ids: list[int] = []
        total_deleted_files = 0
        total_deleted_dirs = 0
        file_errors: list[str] = []

        for sid in unique_ids:
            series = await session.get(Series, sid)
            if series is None:
                not_found_ids.append(sid)
                continue

            if delete_files:
                ep_paths = list(
                    (
                        await session.execute(
                            select(SeriesEpisode.file_path).where(
                                SeriesEpisode.series_id == sid,
                                SeriesEpisode.file_path != "",
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                if ep_paths:
                    df, dd, errs = await asyncio.to_thread(
                        self._delete_ingested_files_for_series,
                        ep_paths,
                        series.target_dir,
                    )
                    total_deleted_files += df
                    total_deleted_dirs += dd
                    file_errors.extend(errs)

            await session.execute(delete(SeriesEpisode).where(SeriesEpisode.series_id == sid))
            await session.execute(delete(SeenRelease).where(SeenRelease.series_id == sid))
            await session.delete(series)
            deleted_series_ids.append(sid)

        await session.commit()
        return {
            "ok": True,
            "deleted_count": len(deleted_series_ids),
            "deleted_series_ids": deleted_series_ids,
            "not_found_ids": not_found_ids,
            "delete_files": delete_files,
            "deleted_files_count": total_deleted_files,
            "deleted_dirs_count": total_deleted_dirs,
            "file_errors": file_errors,
        }
