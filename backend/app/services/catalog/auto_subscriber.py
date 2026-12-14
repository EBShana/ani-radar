from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import case, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.catalog import AutoSubscribeRule, BgmSubject, Series
from app.services.catalog.service import CatalogService

logger = logging.getLogger(__name__)

_SEASON_MONTHS: dict[str, tuple[str, ...]] = {
    "winter": ("01", "02", "03"),
    "spring": ("04", "05", "06"),
    "summer": ("07", "08", "09"),
    "fall": ("10", "11", "12"),
}


class AutoSubscribeService:
    """Evaluates AutoSubscribeRule definitions against local Bangumi catalog and subscribes matches."""

    def __init__(self, catalog_service: CatalogService) -> None:
        self.catalog_service = catalog_service

    async def find_matches(
        self,
        session: AsyncSession,
        rule: AutoSubscribeRule,
        *,
        limit: int | None = None,
    ) -> list[BgmSubject]:
        conditions = []

        # Exclude subjects already in the user's subscribed Series table
        subscribed_subq = select(Series.bangumi_id)
        conditions.append(BgmSubject.id.notin_(subscribed_subq))

        if rule.hide_nsfw:
            conditions.append(BgmSubject.nsfw.is_(False))

        # Year / broadcast date range
        year_val = (rule.year or "").strip()
        if year_val == "current_year":
            year_val = str(datetime.now(timezone.utc).year)
        if year_val:
            if re.match(r"^\d{4}$", year_val):
                conditions.append(BgmSubject.air_date.like(f"{year_val}-%"))
            elif year_val == "2020s":
                conditions.append(BgmSubject.air_date >= "2020-01-01")
                conditions.append(BgmSubject.air_date < "2030-01-01")
            elif year_val == "2010s":
                conditions.append(BgmSubject.air_date >= "2010-01-01")
                conditions.append(BgmSubject.air_date < "2020-01-01")

        if rule.air_date_from and rule.air_date_from.strip():
            conditions.append(BgmSubject.air_date >= rule.air_date_from.strip())

        season_val = (rule.season or "").strip().lower()
        if season_val in _SEASON_MONTHS:
            months = _SEASON_MONTHS[season_val]
            conditions.append(or_(*(BgmSubject.air_date.like(f"____-{m}-%") for m in months)))

        regions = [r.strip() for r in (rule.regions or []) if r and r.strip()]
        if regions:
            conditions.append(BgmSubject.region.in_(regions))

        platforms = [p.strip() for p in (rule.platforms or []) if p and p.strip()]
        if platforms:
            conditions.append(BgmSubject.platform.in_(platforms))

        studios = [s.strip() for s in (rule.studios or []) if s and s.strip()]
        if studios:
            conditions.append(or_(*(BgmSubject.studio.ilike(f"%{st}%") for st in studios)))

        include_tags = [t.strip() for t in (rule.include_tags or []) if t and t.strip()]
        if include_tags:
            tag_clauses = [
                text(
                    f"EXISTS (SELECT 1 FROM json_each(bgm_subjects.tags) "
                    f"WHERE json_each.value = :inc_tag_{idx})"
                ).bindparams(**{f"inc_tag_{idx}": t})
                for idx, t in enumerate(include_tags)
            ]
            if rule.tag_match_mode == "all":
                conditions.extend(tag_clauses)
            else:
                conditions.append(or_(*tag_clauses))

        exclude_tags = [t.strip() for t in (rule.exclude_tags or []) if t and t.strip()]
        for idx, t in enumerate(exclude_tags):
            conditions.append(
                text(
                    f"NOT EXISTS (SELECT 1 FROM json_each(bgm_subjects.tags) "
                    f"WHERE json_each.value = :exc_tag_{idx})"
                ).bindparams(**{f"exc_tag_{idx}": t})
            )

        if rule.min_score is not None and rule.min_score > 0:
            conditions.append(BgmSubject.score >= rule.min_score)

        if rule.max_rank is not None and rule.max_rank > 0:
            conditions.append(BgmSubject.rank > 0)
            conditions.append(BgmSubject.rank <= rule.max_rank)

        cap = limit if limit is not None else max(1, int(rule.max_per_run or 20))

        # Fetch a slightly wider pool if keyword filtering will be applied in Python
        fetch_limit = cap * 3 if (rule.include_keywords or rule.exclude_keywords) else cap

        stmt = (
            select(BgmSubject)
            .where(*conditions)
            .order_by(
                BgmSubject.air_date.desc(),
                case((BgmSubject.rank > 0, 0), else_=1),
                BgmSubject.score.desc(),
                BgmSubject.id.desc(),
            )
            .limit(fetch_limit)
        )
        candidates = list((await session.execute(stmt)).scalars().all())

        inc_kws = [k.strip().lower() for k in (rule.include_keywords or []) if k and k.strip()]
        exc_kws = [k.strip().lower() for k in (rule.exclude_keywords or []) if k and k.strip()]

        matched: list[BgmSubject] = []
        for sub in candidates:
            haystack = " ".join(
                [sub.name or "", sub.name_cn or "", *(sub.aliases or [])]
            ).lower()
            if exc_kws and any(kw in haystack for kw in exc_kws):
                continue
            if inc_kws and not any(kw in haystack for kw in inc_kws):
                continue
            matched.append(sub)
            if len(matched) >= cap:
                break

        return matched

    async def run_rule(
        self,
        session: AsyncSession,
        rule: AutoSubscribeRule,
        *,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        matches = await self.find_matches(session, rule)
        subscribed: list[dict[str, Any]] = []
        errors: list[str] = []

        if dry_run:
            return {
                "rule_id": rule.id,
                "rule_name": rule.name,
                "dry_run": True,
                "matched_count": len(matches),
                "items": [
                    {
                        "bangumi_id": s.id,
                        "title": s.name_cn or s.name,
                        "original_title": s.name,
                        "air_date": s.air_date,
                        "platform": s.platform,
                        "region": s.region,
                        "studio": s.studio,
                        "score": s.score,
                        "rank": s.rank,
                        "cover_url": "" if s.cover_url == "__none__" else s.cover_url,
                    }
                    for s in matches
                ],
                "errors": [],
            }

        rule_subgroups = [
            s.strip() for s in (rule.preferred_subgroups or []) if s and s.strip()
        ]
        rule_fallbacks = [
            s.strip() for s in (rule.fallback_subgroups or []) if s and s.strip()
        ]
        rule_filter_override: dict[str, Any] = {
            "allow_any_fallback": bool(rule.allow_any_fallback),
            "prefer_batch": bool(rule.prefer_batch),
        }
        if rule_subgroups:
            rule_filter_override["preferred_subgroups"] = rule_subgroups
        if rule_fallbacks:
            rule_filter_override["fallback_subgroups"] = rule_fallbacks
        final_override = rule_filter_override

        for sub in matches:
            try:
                series = await self.catalog_service.subscribe_series(
                    session,
                    bangumi_id=sub.id,
                    preset_id=rule.preset_id,
                    filter_rules=final_override,
                )
                subscribed.append(
                    {
                        "series_id": series.id,
                        "bangumi_id": series.bangumi_id,
                        "title": series.title,
                        "downloader_type": series.downloader_type,
                    }
                )
            except Exception as exc:
                logger.warning("Auto-subscribe rule %s failed for bgm#%s: %s", rule.id, sub.id, exc)
                errors.append(f"BGM #{sub.id}: {exc}")

        rule.last_run_at = datetime.now(timezone.utc)
        rule.last_matched_count = len(matches)
        rule.total_subscribed_count = (rule.total_subscribed_count or 0) + len(subscribed)
        await session.commit()
        await session.refresh(rule)

        return {
            "rule_id": rule.id,
            "rule_name": rule.name,
            "dry_run": False,
            "matched_count": len(matches),
            "subscribed_count": len(subscribed),
            "items": subscribed,
            "errors": errors,
        }

    async def run_all_enabled(
        self, session: AsyncSession, *, dry_run: bool = False
    ) -> dict[str, Any]:
        rules = list(
            (
                await session.execute(
                    select(AutoSubscribeRule)
                    .where(AutoSubscribeRule.enabled.is_(True))
                    .order_by(AutoSubscribeRule.id.asc())
                )
            )
            .scalars()
            .all()
        )
        results: list[dict[str, Any]] = []
        total_new = 0
        for rule in rules:
            res = await self.run_rule(session, rule, dry_run=dry_run)
            results.append(res)
            total_new += int(res.get("subscribed_count", res.get("matched_count", 0)))
        return {
            "dry_run": dry_run,
            "rules_evaluated": len(rules),
            "total_subscribed": total_new,
            "results": results,
        }
