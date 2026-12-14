"""Single-layer Naming Preset storage (SQLite) & live template preview."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.renamer import NamingPreset
from app.services.renamer_engine.fields import field_payload
from app.services.renamer_engine.preview_helpers import _season_folder, _show_folder
from app.services.renamer_engine.runtime_context import (
    DEFAULT_NAMING_OPTIONS,
    DEFAULT_TEMPLATES,
    SEED_NAMING_PRESETS,
    build_engine_settings,
    normalize_naming_options,
    normalize_templates,
)
from app.services.renamer_engine.template import build_filename, validate_template


def serialize_naming_preset(row: NamingPreset) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "is_default": bool(row.is_default),
        "library_profile": row.library_profile or "generic",
        "templates": normalize_templates(row.templates),
        "options": normalize_naming_options(row.options),
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
    }


async def ensure_default_naming_presets(session: AsyncSession) -> None:
    existing = (await session.execute(select(NamingPreset.id))).scalars().all()
    if existing:
        return
    for item in SEED_NAMING_PRESETS:
        session.add(
            NamingPreset(
                id=item["id"],
                name=item["name"],
                is_default=bool(item["is_default"]),
                library_profile=item["library_profile"],
                templates=normalize_templates(item["templates"]),
                options=normalize_naming_options(item["options"]),
            )
        )
    await session.commit()


async def list_naming_presets(session: AsyncSession) -> list[dict[str, Any]]:
    await ensure_default_naming_presets(session)
    rows = (
        await session.execute(
            select(NamingPreset).order_by(NamingPreset.is_default.desc(), NamingPreset.name.asc())
        )
    ).scalars().all()
    return [serialize_naming_preset(r) for r in rows]


async def get_naming_preset(session: AsyncSession, preset_id: str) -> dict[str, Any] | None:
    await ensure_default_naming_presets(session)
    if preset_id:
        row = await session.get(NamingPreset, preset_id)
        if row is not None:
            return serialize_naming_preset(row)
    return None


async def resolve_naming_preset(
    session: AsyncSession,
    preset_id: str = "",
    fallback_id: str = "",
) -> dict[str, Any]:
    await ensure_default_naming_presets(session)
    for pid in (preset_id, fallback_id):
        if pid:
            found = await session.get(NamingPreset, pid)
            if found is not None:
                return serialize_naming_preset(found)
    default_row = (
        await session.execute(
            select(NamingPreset).where(NamingPreset.is_default.is_(True)).limit(1)
        )
    ).scalar_one_or_none()
    if default_row is not None:
        return serialize_naming_preset(default_row)
    first_row = (await session.execute(select(NamingPreset).limit(1))).scalar_one_or_none()
    if first_row is not None:
        return serialize_naming_preset(first_row)
    return dict(SEED_NAMING_PRESETS[0])


async def create_naming_preset(
    session: AsyncSession, payload: dict[str, Any]
) -> dict[str, Any]:
    await ensure_default_naming_presets(session)
    name = str(payload.get("name") or "").strip()[:120]
    if not name:
        raise ValueError("预设名称不能为空")
    preset_id = str(payload.get("id") or "").strip() or f"naming-{uuid.uuid4().hex[:10]}"
    if await session.get(NamingPreset, preset_id) is not None:
        preset_id = f"naming-{uuid.uuid4().hex[:10]}"
    row = NamingPreset(
        id=preset_id,
        name=name,
        is_default=False,
        library_profile=str(payload.get("library_profile") or "generic")[:32],
        templates=normalize_templates(payload.get("templates")),
        options=normalize_naming_options(payload.get("options")),
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return serialize_naming_preset(row)


async def update_naming_preset(
    session: AsyncSession, preset_id: str, payload: dict[str, Any]
) -> dict[str, Any] | None:
    row = await session.get(NamingPreset, preset_id)
    if row is None:
        return None
    if "name" in payload:
        new_name = str(payload.get("name") or "").strip()[:120]
        if not new_name:
            raise ValueError("预设名称不能为空")
        row.name = new_name
    if "library_profile" in payload and payload["library_profile"] is not None:
        row.library_profile = str(payload["library_profile"])[:32]
    if "templates" in payload and payload["templates"] is not None:
        row.templates = normalize_templates(payload["templates"])
    if "options" in payload and payload["options"] is not None:
        row.options = normalize_naming_options(payload["options"])
    await session.commit()
    await session.refresh(row)
    return serialize_naming_preset(row)


async def delete_naming_preset(session: AsyncSession, preset_id: str) -> bool:
    row = await session.get(NamingPreset, preset_id)
    if row is None:
        return False
    all_rows = (await session.execute(select(NamingPreset))).scalars().all()
    if len(all_rows) <= 1:
        raise ValueError("至少需要保留一个重命名模板预设")
    was_default = row.is_default
    await session.delete(row)
    await session.flush()
    if was_default:
        replacement = (await session.execute(select(NamingPreset).limit(1))).scalar_one_or_none()
        if replacement is not None:
            replacement.is_default = True
    await session.commit()
    return True


async def set_default_naming_preset(
    session: AsyncSession, preset_id: str
) -> dict[str, Any] | None:
    row = await session.get(NamingPreset, preset_id)
    if row is None:
        return None
    all_rows = (await session.execute(select(NamingPreset))).scalars().all()
    for item in all_rows:
        item.is_default = item.id == preset_id
    await session.commit()
    await session.refresh(row)
    return serialize_naming_preset(row)


async def duplicate_naming_preset(
    session: AsyncSession, preset_id: str
) -> dict[str, Any] | None:
    source = await session.get(NamingPreset, preset_id)
    if source is None:
        return None
    return await create_naming_preset(
        session,
        {
            "name": f"{source.name} 副本",
            "library_profile": source.library_profile,
            "templates": source.templates,
            "options": source.options,
        },
    )


async def export_naming_presets(session: AsyncSession) -> dict[str, Any]:
    items = await list_naming_presets(session)
    cleaned = []
    for item in items:
        cleaned.append(
            {
                "name": item["name"],
                "library_profile": item["library_profile"],
                "templates": item["templates"],
                "options": item["options"],
            }
        )
    return {"version": 1, "naming_presets": cleaned}


async def import_naming_presets(
    session: AsyncSession, payload: dict[str, Any]
) -> list[dict[str, Any]]:
    raw_list = payload.get("naming_presets")
    if not isinstance(raw_list, list):
        raw_list = payload.get("presets")
    if not isinstance(raw_list, list):
        raise ValueError("导入格式不正确：缺少 naming_presets 列表")
    created: list[dict[str, Any]] = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        created.append(await create_naming_preset(session, item))
    return created


def list_template_fields() -> dict[str, Any]:
    return field_payload()


def preview_template_samples(
    cfg: Settings,
    templates: dict[str, Any] | None,
    options: dict[str, Any] | None,
) -> dict[str, Any]:
    """Render live example paths for episode, special, and movie templates."""
    norm_templates = normalize_templates(templates)
    norm_options = normalize_naming_options(options)
    engine_settings = build_engine_settings(cfg, norm_options)

    samples = {
        "episode": {
            "kind": "episode",
            "fields": {
                "series": "葬送的芙莉莲",
                "original_title": "葬送のフリーレン",
                "year": 2023,
                "season": 1,
                "episode": 5,
                "ep_title": "死者的幻影",
                "group": "LoliHouse",
                "resolution": "1080p",
                "codec": "HEVC",
                "audio": "FLAC",
                "source": "BDRip",
                "bit_depth": "10bit",
                "lang": "CHS",
                "version": "2",
                "tmdb_id": "209867",
                "bangumi_id": "400602",
                "ext": "mkv",
            },
        },
        "special": {
            "kind": "special",
            "fields": {
                "series": "葬送的芙莉莲",
                "original_title": "葬送のフリーレン",
                "year": 2023,
                "season": 0,
                "source_season": "S01",
                "special_type": "NCOP",
                "special_no": "01",
                "group": "VCB-Studio",
                "resolution": "1080p",
                "codec": "HEVC",
                "version": "",
                "tmdb_id": "209867",
                "bangumi_id": "400602",
                "ext": "mkv",
            },
        },
        "movie": {
            "kind": "movie",
            "fields": {
                "series": "你的名字。",
                "original_title": "君の名は。",
                "year": 2016,
                "group": "VCB-Studio",
                "resolution": "2160p",
                "codec": "HEVC",
                "audio": "FLAC",
                "source": "BDRip",
                "bit_depth": "10bit",
                "version": "",
                "tmdb_id": "372058",
                "bangumi_id": "160209",
                "ext": "mkv",
            },
        },
    }

    preserve = bool(norm_options.get("preserve_structure", False))
    specials_dir = str(norm_options.get("specials_dir") or "Season 00")
    movie_layout = str(norm_options.get("movie_layout") or "folder")
    subtitle_mode = str(norm_options.get("subtitle_mode") or "follow")

    out: dict[str, Any] = {}
    for kind, sample in samples.items():
        tpl = norm_templates[kind]
        validation = validate_template(tpl["pattern"], "filename", engine_settings)
        filename, errors, warnings = build_filename(sample, tpl, engine_settings)
        show_dir = _show_folder(sample["fields"], engine_settings)
        if preserve:
            rel_path = f"<原相对目录>/{filename}"
        elif kind == "episode":
            season_dir = _season_folder(sample["fields"], 1, engine_settings)
            rel_path = f"{show_dir}/{season_dir}/{filename}"
        elif kind == "special":
            rel_path = f"{show_dir}/{specials_dir}/{filename}"
        else:
            if movie_layout == "special":
                rel_path = f"{show_dir}/{specials_dir}/{filename}"
            else:
                rel_path = f"{show_dir}/{filename}"

        subtitle_example = ""
        if kind == "episode":
            stem = filename.rsplit(".", 1)[0] if "." in filename else filename
            subtitle_example = (
                f"{stem}.chs.ass"
                if subtitle_mode == "follow"
                else "[LoliHouse] Frieren - 05.chs.ass（保持原名）"
            )

        out[kind] = {
            "pattern": tpl["pattern"],
            "filename": filename,
            "relative_path": rel_path,
            "subtitle_example": subtitle_example,
            "errors": list(dict.fromkeys(validation["errors"] + errors)),
            "warnings": list(dict.fromkeys(validation["warnings"] + warnings)),
        }
    return {
        "samples": out,
        "defaults": {
            "templates": DEFAULT_TEMPLATES,
            "options": DEFAULT_NAMING_OPTIONS,
        },
    }
