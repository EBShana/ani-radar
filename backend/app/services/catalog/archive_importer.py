from __future__ import annotations

import json
import logging
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, httpx_proxy_kwargs
from app.models.catalog import BgmEpisode, BgmRelation, BgmSubject, BgmSyncState

logger = logging.getLogger(__name__)

_WEEKDAY_MAP = {
    "星期一": 1,
    "周一": 1,
    "月曜日": 1,
    "星期二": 2,
    "周二": 2,
    "火曜日": 2,
    "星期三": 3,
    "周三": 3,
    "水曜日": 3,
    "星期四": 4,
    "周四": 4,
    "木曜日": 4,
    "星期五": 5,
    "周五": 5,
    "金曜日": 5,
    "星期六": 6,
    "周六": 6,
    "土曜日": 6,
    "星期日": 7,
    "星期天": 7,
    "周日": 7,
    "日曜日": 7,
}

_PLATFORM_MAP = {
    0: "其他",
    1: "TV",
    2: "OVA",
    3: "剧场版",
    5: "WEB",
}


@dataclass(slots=True)
class InfoboxMetadata:
    aliases: list[str]
    total_episodes: int
    air_weekday: int | None
    studio: str = ""
    region: str = ""


_REGION_BUCKETS: list[tuple[str, tuple[str, ...]]] = [
    ("日本", ("日本", "日漫", "日番", "japan")),
    ("中国", ("中国", "国产", "中国大陆", "中国台湾", "中国香港", "大陆", "台湾", "香港", "china")),
    ("欧美", ("欧美", "美国", "英国", "法国", "加拿大", "德国", "俄罗斯", "澳洲", "澳大利亚", "usa", "us", "uk")),
    ("韩国", ("韩国", "korea")),
]


def _clean_studio(raw: str) -> str:
    text = raw.strip()
    if not text:
        return ""
    # Drop trailing parenthetical episode/role notes like "MADHOUSE (第1-12话)"
    text = re.sub(r"[（(][^）)]{0,40}[）)]", "", text).strip()
    # Keep first 1-2 studios separated by 、 / ,
    parts = [p.strip() for p in re.split(r"[、/,，]+", text) if p.strip()]
    return " / ".join(parts[:2])[:200]


def infer_region(infobox_region: str, meta_tags: list[str], tags: list[str]) -> str:
    """Normalize anime origin region from infobox + Bangumi meta_tags + user tags."""
    haystacks = [infobox_region, *meta_tags, *tags[:12]]
    for candidate in haystacks:
        low = (candidate or "").strip().lower()
        if not low:
            continue
        for bucket, keywords in _REGION_BUCKETS:
            if any(kw in low for kw in keywords):
                return bucket
    return ""


def parse_infobox(infobox: str) -> InfoboxMetadata:
    """Extract aliases, episode count, weekday, studio, and region from Bangumi wiki infobox."""
    aliases: list[str] = []
    seen_aliases: set[str] = set()
    total_episodes = 0
    air_weekday: int | None = None
    studio_primary = ""
    studio_fallback = ""
    studio_list: list[str] = []
    region = ""

    if not infobox:
        return InfoboxMetadata(aliases=[], total_episodes=0, air_weekday=None)

    active_block: str = ""  # "alias" | "studio" | ""
    for raw_line in infobox.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        if active_block:
            if line.startswith("}"):
                if active_block == "studio" and studio_list and not studio_primary:
                    studio_primary = _clean_studio(" / ".join(studio_list))
                active_block = ""
                continue
            m = re.match(r"^\[(?:[^|\]]+\|)?([^\]]+)\]$", line)
            if m:
                val = m.group(1).strip()
                if active_block == "alias" and val and val not in seen_aliases:
                    seen_aliases.add(val)
                    aliases.append(val)
                elif active_block == "studio" and val:
                    studio_list.append(val)
            continue

        if not line.startswith("|"):
            continue

        body = line[1:]
        if "=" not in body:
            continue
        key, val = body.split("=", 1)
        key = key.strip()
        val = val.strip()

        if key == "别名":
            if val.startswith("{"):
                active_block = "alias"
            elif val and val not in seen_aliases:
                seen_aliases.add(val)
                aliases.append(val)
        elif key == "话数" and total_episodes == 0:
            m_ep = re.search(r"(\d+)", val)
            if m_ep:
                total_episodes = int(m_ep.group(1))
        elif key == "放送星期" and air_weekday is None:
            for token, day_num in _WEEKDAY_MAP.items():
                if token in val:
                    air_weekday = day_num
                    break
        elif key in ("动画制作", "制作公司") and not studio_primary:
            if val.startswith("{"):
                active_block = "studio"
                studio_list = []
            elif val:
                studio_primary = _clean_studio(val)
        elif key in ("制作", "出品") and not studio_fallback and not val.startswith("{"):
            studio_fallback = _clean_studio(val)
        elif key in ("国家/地区", "地区", "制片国家/地区", "国家") and not region and val:
            region = val

    return InfoboxMetadata(
        aliases=aliases,
        total_episodes=total_episodes,
        air_weekday=air_weekday,
        studio=studio_primary or studio_fallback,
        region=region,
    )


def _normalize_platform(raw: Any) -> str:
    if isinstance(raw, int):
        return _PLATFORM_MAP.get(raw, str(raw))
    if isinstance(raw, str):
        stripped = raw.strip()
        if stripped.isdigit():
            return _PLATFORM_MAP.get(int(stripped), stripped)
        return stripped
    return ""


def _normalize_tags(raw_tags: Any) -> list[str]:
    if not isinstance(raw_tags, list):
        return []
    result: list[str] = []
    for item in raw_tags:
        if isinstance(item, str) and item.strip():
            result.append(item.strip())
        elif isinstance(item, dict) and item.get("name"):
            result.append(str(item["name"]).strip())
    return result[:25]


async def upsert_fts_rows(session: AsyncSession, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    ids = [int(r["id"]) for r in rows]
    # Remove old FTS entries for updated subject_ids before reinserting
    placeholders = ",".join(str(i) for i in ids)
    await session.execute(
        text(f"DELETE FROM bgm_subjects_fts WHERE subject_id IN ({placeholders})")
    )
    fts_params = [
        {
            "subject_id": int(r["id"]),
            "name": r.get("name") or "",
            "name_cn": r.get("name_cn") or "",
            "aliases": " ".join(r.get("aliases") or []),
        }
        for r in rows
    ]
    await session.execute(
        text(
            "INSERT INTO bgm_subjects_fts (subject_id, name, name_cn, aliases) "
            "VALUES (:subject_id, :name, :name_cn, :aliases)"
        ),
        fts_params,
    )


class BgmArchiveImporter:
    """Streams bangumi/Archive `.zip` dumps into local SQLite anime cache + FTS5 index."""

    def __init__(self, settings: Settings, http_client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._external_client = http_client

    async def fetch_latest_manifest(self) -> dict[str, Any]:
        url = self.settings.bgm_archive_latest_url
        if self._external_client is not None:
            resp = await self._external_client.get(url, timeout=30.0)
        else:
            proxy_kwargs = httpx_proxy_kwargs(self.settings.indexer_proxy)
            async with httpx.AsyncClient(
                timeout=30.0, follow_redirects=True, **proxy_kwargs
            ) as client:
                resp = await client.get(url)
        resp.raise_for_status()
        return resp.json()

    async def download_archive(self, download_url: str, filename: str) -> Path:
        target_dir = Path(self.settings.bgm_archive_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        dest = target_dir / filename
        tmp_dest = target_dir / f"{filename}.part"

        if self._external_client is not None:
            resp = await self._external_client.get(download_url, timeout=300.0)
            resp.raise_for_status()
            tmp_dest.write_bytes(resp.content)
        else:
            proxy_kwargs = httpx_proxy_kwargs(self.settings.indexer_proxy)
            async with httpx.AsyncClient(
                timeout=300.0, follow_redirects=True, **proxy_kwargs
            ) as client:
                async with client.stream("GET", download_url) as resp:
                    resp.raise_for_status()
                    with tmp_dest.open("wb") as fp:
                        async for chunk in resp.aiter_bytes(chunk_size=1024 * 256):
                            fp.write(chunk)
        tmp_dest.replace(dest)
        return dest

    async def import_from_zip(
        self,
        session: AsyncSession,
        zip_path: Path,
        *,
        batch_size: int = 1000,
    ) -> dict[str, int]:
        """Stream-parse subject.jsonlines, episode.jsonlines, and subject-relations.jsonlines.

        Filters strictly to anime (`type == 2`) so SQLite stays compact and fast.
        Never touches user-managed `series` or `series_episodes` tables.
        """
        anime_ids: set[int] = set()
        subjects_count = 0
        episodes_count = 0
        relations_count = 0

        with zipfile.ZipFile(zip_path, "r") as zf:
            names = zf.namelist()
            subject_member = next((n for n in names if n.endswith("subject.jsonlines")), None)
            episode_member = next((n for n in names if n.endswith("episode.jsonlines")), None)
            rel_member = next((n for n in names if n.endswith("subject-relations.jsonlines")), None)

            if not subject_member:
                raise ValueError(f"Archive zip {zip_path} does not contain subject.jsonlines")

            # 1. Stream subjects (type == 2 anime only)
            batch: list[dict[str, Any]] = []
            with zf.open(subject_member, "r") as fp:
                for raw_line in fp:
                    line = raw_line.strip()
                    if not line:
                        continue
                    obj = json.loads(line)
                    if int(obj.get("type", 0)) != 2:
                        continue
                    sid = int(obj["id"])
                    anime_ids.add(sid)
                    ib = parse_infobox(str(obj.get("infobox") or ""))
                    meta_tags = _normalize_tags(obj.get("meta_tags"))
                    user_tags = _normalize_tags(obj.get("tags"))
                    merged_tags = list(dict.fromkeys([*meta_tags, *user_tags]))[:25]
                    region = infer_region(ib.region, meta_tags, user_tags)
                    batch.append(
                        {
                            "id": sid,
                            "name": str(obj.get("name") or "").strip(),
                            "name_cn": str(obj.get("name_cn") or "").strip(),
                            "aliases": ib.aliases,
                            "platform": _normalize_platform(obj.get("platform")),
                            "studio": ib.studio,
                            "region": region,
                            "air_date": str(obj.get("date") or "").strip(),
                            "air_weekday": ib.air_weekday,
                            "total_episodes": ib.total_episodes,
                            "summary": str(obj.get("summary") or "").strip(),
                            "score": float(obj.get("score") or 0.0),
                            "rank": int(obj.get("rank") or 0),
                            "nsfw": bool(obj.get("nsfw", False)),
                            "tags": merged_tags,
                            "cover_url": "",
                            "source": "archive",
                            "updated_at": datetime.now(timezone.utc),
                        }
                    )
                    if len(batch) >= batch_size:
                        await self._upsert_subjects_batch(session, batch)
                        subjects_count += len(batch)
                        batch.clear()
            if batch:
                await self._upsert_subjects_batch(session, batch)
                subjects_count += len(batch)
                batch.clear()

            # 2. Stream episodes for imported anime IDs
            if episode_member and anime_ids:
                ep_batch: list[dict[str, Any]] = []
                with zf.open(episode_member, "r") as fp:
                    for raw_line in fp:
                        line = raw_line.strip()
                        if not line:
                            continue
                        obj = json.loads(line)
                        sid = int(obj.get("subject_id", 0))
                        if sid not in anime_ids:
                            continue
                        ep_batch.append(
                            {
                                "id": int(obj["id"]),
                                "subject_id": sid,
                                "ep_type": int(obj.get("type", 0)),
                                "sort": float(obj.get("sort") or 0.0),
                                "name": str(obj.get("name") or "").strip(),
                                "name_cn": str(obj.get("name_cn") or "").strip(),
                                "air_date": str(obj.get("airdate") or "").strip(),
                                "duration": str(obj.get("duration") or "").strip(),
                            }
                        )
                        if len(ep_batch) >= batch_size:
                            await self._upsert_episodes_batch(session, ep_batch)
                            episodes_count += len(ep_batch)
                            ep_batch.clear()
                if ep_batch:
                    await self._upsert_episodes_batch(session, ep_batch)
                    episodes_count += len(ep_batch)
                    ep_batch.clear()

            # 3. Stream anime-to-anime relations
            if rel_member and anime_ids:
                rel_batch: list[dict[str, Any]] = []
                with zf.open(rel_member, "r") as fp:
                    for raw_line in fp:
                        line = raw_line.strip()
                        if not line:
                            continue
                        obj = json.loads(line)
                        sid = int(obj.get("subject_id", 0))
                        rid = int(obj.get("related_subject_id", 0))
                        if sid not in anime_ids or rid not in anime_ids:
                            continue
                        rel_batch.append(
                            {
                                "subject_id": sid,
                                "related_subject_id": rid,
                                "relation_type": int(obj.get("relation_type", 0)),
                            }
                        )
                        if len(rel_batch) >= batch_size:
                            await self._upsert_relations_batch(session, rel_batch)
                            relations_count += len(rel_batch)
                            rel_batch.clear()
                if rel_batch:
                    await self._upsert_relations_batch(session, rel_batch)
                    relations_count += len(rel_batch)
                    rel_batch.clear()

        await session.commit()
        return {
            "subjects": subjects_count,
            "episodes": episodes_count,
            "relations": relations_count,
        }

    async def _upsert_subjects_batch(
        self, session: AsyncSession, rows: list[dict[str, Any]]
    ) -> None:
        stmt = sqlite_insert(BgmSubject).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=[BgmSubject.id],
            set_={
                "name": stmt.excluded.name,
                "name_cn": stmt.excluded.name_cn,
                "aliases": stmt.excluded.aliases,
                "platform": stmt.excluded.platform,
                "studio": stmt.excluded.studio,
                "region": stmt.excluded.region,
                "air_date": stmt.excluded.air_date,
                "air_weekday": stmt.excluded.air_weekday,
                "total_episodes": stmt.excluded.total_episodes,
                "summary": stmt.excluded.summary,
                "score": stmt.excluded.score,
                "rank": stmt.excluded.rank,
                "nsfw": stmt.excluded.nsfw,
                "tags": stmt.excluded.tags,
                # Keep previously cached API cover_url if archive row has empty cover_url
                "updated_at": stmt.excluded.updated_at,
            },
        )
        await session.execute(stmt)
        await upsert_fts_rows(session, rows)
        await session.commit()

    async def _upsert_episodes_batch(
        self, session: AsyncSession, rows: list[dict[str, Any]]
    ) -> None:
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

    async def _upsert_relations_batch(
        self, session: AsyncSession, rows: list[dict[str, Any]]
    ) -> None:
        stmt = sqlite_insert(BgmRelation).values(rows)
        stmt = stmt.on_conflict_do_nothing(
            index_elements=["subject_id", "related_subject_id", "relation_type"]
        )
        await session.execute(stmt)
        await session.commit()

    async def sync_latest(
        self, session: AsyncSession, *, force: bool = False
    ) -> BgmSyncState:
        state = await session.get(BgmSyncState, 1)
        if state is None:
            state = BgmSyncState(id=1)
            session.add(state)
            await session.commit()

        manifest = await self.fetch_latest_manifest()
        name = str(manifest.get("name") or "dump.zip")
        digest = str(manifest.get("digest") or manifest.get("updated_at") or name)
        updated_at = str(manifest.get("updated_at") or "")
        download_url = str(manifest.get("browser_download_url") or "")
        if not download_url:
            raise ValueError("bangumi/Archive manifest missing browser_download_url")

        if not force and state.status == "done" and state.archive_digest == digest:
            logger.info("Bangumi Archive already up to date (%s)", name)
            return state

        state.status = "running"
        state.error_message = ""
        await session.commit()

        try:
            zip_path = await self.download_archive(download_url, name)
            counts = await self.import_from_zip(session, zip_path)
            state.archive_name = name
            state.archive_digest = digest
            state.archive_updated_at = updated_at
            state.subjects_imported = counts["subjects"]
            state.episodes_imported = counts["episodes"]
            state.relations_imported = counts["relations"]
            state.status = "done"
            state.error_message = ""
            state.last_synced_at = datetime.now(timezone.utc)
        except Exception as exc:
            logger.exception("Bangumi Archive sync failed: %s", exc)
            state.status = "failed"
            state.error_message = str(exc)

        await session.commit()
        await session.refresh(state)
        return state
