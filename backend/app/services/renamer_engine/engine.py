"""Built-in post-ID renamer & scraper engine for Ani-Radar."""

from __future__ import annotations

import asyncio
import errno
import logging
import os
import re
import threading
import time
import uuid
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.renamer import RenamerOperation, RenamerOperationItem
from app.schemas.task import IngestResultPayload, IngestTargetItem
from app.services.renamer_engine.duplicates import collect_groups
from app.services.renamer_engine.executor import (
    DirIndex,
    build_group_map,
    cleanup_written_markers,
    execute_item,
    find_existing,
    is_within,
    normalize_policy,
    normalize_transfer_mode,
    remove_empty_parents,
    undo_items,
)
from app.services.renamer_engine.lexicon import special_dir_name_set
from app.services.renamer_engine.metadata import (
    MetadataError,
    download_binary,
    test_connectivity,
)
from app.services.renamer_engine.presets_service import resolve_naming_preset
from app.services.renamer_engine.preview import build_preview
from app.services.renamer_engine.runtime_context import (
    build_engine_settings,
    get_media_root,
    is_under,
)
from app.services.renamer_engine.scanner import ScanError, resolve_entry, scan_target_path
from app.services.renamer_engine.scraper import (
    fetch_merged_metadata,
    infer_show_root,
    scrape_work,
)
from app.services.renamer_engine.throttle import (
    is_low_io_for_paths,
    item_delay_ms as configured_item_delay_ms,
    should_throttle_paths,
    sleep_jitter_ms,
)

logger = logging.getLogger(__name__)

# Serialize concurrent network-drive (115/FUSE) rename/move/scrape/undo disk I/O
_NETDRIVE_IO_LOCK = threading.Lock()
_P115_DEFAULT_ITEM_DELAY_MS = 300
_P115_DEFAULT_SCAN_DIR_DELAY_MS = 150
_P115_DEFAULT_SCRAPER_WRITE_DELAY_MS = 400

_TRANSIENT_RMDIR_ERRNOS = frozenset(
    code
    for code in (
        getattr(errno, "EBUSY", None),
        getattr(errno, "EAGAIN", None),
        getattr(errno, "ENOTEMPTY", None),
        getattr(errno, "EIO", None),
    )
    if code is not None
)


class BuiltinRenamerError(RuntimeError):
    """Raised when built-in ingest, undo, or scrape fails."""


def _generate_operation_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    return f"op-{stamp}-{uuid.uuid4().hex[:8]}"


def _to_int(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _resolve_target_dir(raw: str, media_root: Path) -> Path:
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = media_root / raw
    resolved = candidate.expanduser().resolve()
    if not is_under(resolved, media_root):
        raise BuiltinRenamerError(f"目标目录不在媒体根目录内：{raw}")
    return resolved


def _extract_episode_title_prefix(filename: str) -> str:
    """Extract the title prefix before the episode number token (e.g. `[VCB-Studio] Isekai Quartet 2 [01]` -> `Isekai Quartet 2`)."""
    no_grp = re.sub(r"^\s*\[[^\]]{1,48}\]\s*", "", str(filename or ""))
    # Split on:
    # 1) bracketed episode number like `[01]`, `(01)`, `[12.5]`
    # 2) dash episode number like ` - 01`
    # 3) bare episode number followed by a non-numeric bracketed tag like ` 05 (BDRip...)`
    parts = re.split(
        r"\s*[\[\(]\s*\d{1,3}(?:\.\d+)?\s*[\]\)]"
        r"|\s+-\s+\d{1,3}(?:\.\d+)?\b"
        r"|\s+\d{1,3}(?:\.\d+)?\s*[\(\[](?!\d{1,3}(?:\.\d+)?\s*[\)\]])",
        no_grp,
        maxsplit=1,
    )
    return parts[0].strip()


def _resolve_multi_season_pack(scan: dict[str, Any]) -> bool:
    """Detect multi-season BD/batch packs (e.g. S1 + 2nd SEASON + Final SEASON inside one folder,
    or sequel title suffixes like `Dekinai` / `Dekinai!`, `Shiteshimatta...` / `Shiteshimatta...X`,
    and trailing season digits like `Isekai Quartet` / `Isekai Quartet 2`).

    Resolves `Final Season` against sibling seasons present in the same scan and returns `True`
    when episode videos span >= 2 distinct seasons so `_bind_scan_to_metadata` preserves each
    file's season instead of flattening the whole pack into `forced_season`.
    """
    ep_rows = [
        r
        for r in (scan.get("files") or [])
        if isinstance(r, dict)
        and r.get("category") == "video"
        and r.get("kind") in ("episode", "unknown")
        and not r.get("collection")
    ]
    if len(ep_rows) < 2:
        return False

    # Check if two distinct episode prefixes inside the same folder/pack only differ by a sequel
    # marker (`!`, trailing `X`, or trailing season number `2`..`9` / Roman numeral `II`..`IV`).
    prefix_by_row: dict[int, str] = {}
    ep_rows_by_num: dict[str, list[dict[str, Any]]] = {}
    for r in ep_rows:
        prefix = _extract_episode_title_prefix(str(r.get("filename") or ""))
        prefix_by_row[id(r)] = prefix
        ep_key = str(r.get("episode_exact") or r.get("episode") or "")
        if ep_key:
            ep_rows_by_num.setdefault(ep_key, []).append(r)

    # Identify sequel suffix pairs only when there are actually colliding episode numbers
    has_prefix_collision = any(
        len({prefix_by_row.get(id(r), "") for r in grp}) >= 2
        for grp in ep_rows_by_num.values()
        if len(grp) >= 2
    )
    if has_prefix_collision:
        _ROMAN_SEASON = {"II": 2, "III": 3, "IV": 4}
        unique_prefixes = sorted({p for p in prefix_by_row.values() if p}, key=len)
        for base in unique_prefixes:
            for cand in unique_prefixes:
                if cand == base:
                    continue
                inferred_season: int | None = None
                if cand == f"{base}!" or cand == f"{base}X" or cand == f"{base} x":
                    inferred_season = 2
                else:
                    m_num = re.fullmatch(re.escape(base) + r"\s+([2-9])", cand)
                    if m_num:
                        inferred_season = int(m_num.group(1))
                    else:
                        m_rom = re.fullmatch(re.escape(base) + r"\s+(II|III|IV)", cand)
                        if m_rom:
                            inferred_season = _ROMAN_SEASON[m_rom.group(1)]
                if inferred_season is not None:
                    for r in ep_rows:
                        if prefix_by_row.get(id(r)) == cand and _to_int(r.get("explicit_season")) is None:
                            r["explicit_season"] = inferred_season
                            r["season"] = inferred_season
                            r.setdefault("fields", {})["season"] = inferred_season

    explicit_seasons: set[int] = set()
    has_unmarked = False
    has_final = False
    for r in ep_rows:
        exp = _to_int(r.get("explicit_season"))
        if exp is not None and exp > 0:
            explicit_seasons.add(exp)
        elif r.get("is_final_season"):
            has_final = True
        else:
            has_unmarked = True

    if not explicit_seasons and not has_final:
        return False

    final_season_num: int | None = None
    if has_final:
        known = set(explicit_seasons)
        if has_unmarked:
            known.add(1)
        final_season_num = (max(known) + 1) if known else 2

    resolved_seasons: set[int] = set()
    for r in ep_rows:
        exp = _to_int(r.get("explicit_season"))
        if exp is not None and exp > 0:
            resolved_seasons.add(exp)
        elif r.get("is_final_season") and final_season_num is not None:
            resolved_seasons.add(final_season_num)
        else:
            resolved_seasons.add(1)

    if len(resolved_seasons) < 2:
        return False

    for r in ep_rows:
        fields = r.setdefault("fields", {})
        exp = _to_int(r.get("explicit_season"))
        if exp is not None and exp > 0:
            target_s = exp
        elif r.get("is_final_season") and final_season_num is not None:
            target_s = final_season_num
        else:
            target_s = 1
        r["season"] = target_s
        fields["season"] = target_s

    logger.info(
        "检测到多季合集包（含 %s 季），已保留各季独立目录与季号",
        sorted(resolved_seasons),
    )
    return True


def _reclassify_colliding_bonus_subfolders(scan: dict[str, Any]) -> None:
    """Safety net for BD packs containing unrecognized bonus/extra subfolders (e.g. [变身&技能集],
    [舞蹈], [小剧场]) whose internal 01/02 numbering collides with the main episodes.

    When multiple folders inside the SAME pack collide on `(work_id, season, episode)`, pick the
    main episode folder (most episodes, tie-break shallowest path) and cleanly reclassify the
    secondary colliding bonus subfolder(s) as `special` (`Season 00`).
    """
    files = scan.get("files") or []
    dup_groups = collect_groups(files)
    if not dup_groups:
        return

    def _parent_key(row: dict[str, Any]) -> str:
        rel = str(row.get("rel_path") or "").replace("\\", "/")
        parts = [p for p in rel.split("/") if p not in ("", ".")]
        return "/".join(parts[:-1])

    # Count distinct episode numbers per (season, parent_dir)
    folder_ep_sets: dict[tuple[int, str], set[str]] = {}
    folder_rows: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for row in files:
        if (
            not isinstance(row, dict)
            or row.get("category") != "video"
            or row.get("kind") != "episode"
            or row.get("collection")
        ):
            continue
        s_val = _to_int(row.get("season")) or 1
        pkey = _parent_key(row)
        ep_key = str(row.get("episode_exact") or row.get("episode") or "")
        folder_ep_sets.setdefault((s_val, pkey), set()).add(ep_key)
        folder_rows.setdefault((s_val, pkey), []).append(row)

    secondary_folders: set[tuple[int, str]] = set()
    for rows in dup_groups.values():
        parents = {_parent_key(r) for r in rows}
        if len(parents) < 2:
            continue
        s_val = _to_int(rows[0].get("season")) or 1
        # Choose main episode folder: highest episode count, then shallowest folder depth
        ranked = sorted(
            parents,
            key=lambda p: (
                -len(folder_ep_sets.get((s_val, p), set())),
                len([x for x in p.split("/") if x]),
                len(p),
                p,
            ),
        )
        primary = ranked[0]
        primary_count = len(folder_ep_sets.get((s_val, primary), set()))
        primary_depth = len([x for x in primary.split("/") if x])
        for other in ranked[1:]:
            other_count = len(folder_ep_sets.get((s_val, other), set()))
            other_depth = len([x for x in other.split("/") if x])
            # Reclassify when strictly fewer episodes OR deeper subfolder under the pack
            if other_count < primary_count or other_depth > primary_depth:
                secondary_folders.add((s_val, other))

    if not secondary_folders:
        return

    for s_val, pkey in sorted(secondary_folders):
        folder_label = (pkey.split("/")[-1] if pkey else "SP").strip() or "SP"
        reclassified = folder_rows.get((s_val, pkey)) or []
        for row in reclassified:
            fields = row.setdefault("fields", {})
            ep_val = row.get("episode_exact") or row.get("episode")
            row["kind"] = "special"
            row["season"] = 0
            row["special_type"] = folder_label
            if row.get("special_no") is None and ep_val is not None:
                row["special_no"] = row.get("episode")
                row["special_no_raw"] = ep_val
            fields["season"] = 0
            fields["special_type"] = folder_label
            if ep_val is not None and not str(fields.get("special_no") or "").strip():
                fields["special_no"] = ep_val
                fields["special_no_raw"] = ep_val
        logger.info(
            "检测到子目录「%s」内 %d 个视频与正片集号冲突，已自动归类为特典（Season 00）",
            folder_label,
            len(reclassified),
        )


_CHS_LANG_RE = re.compile(
    r"(?:[\[\(\s._-](?:chs|sc|gb|hans)[\]\)\s._-]|简中|简体|简日)",
    re.IGNORECASE,
)
_CHT_LANG_RE = re.compile(
    r"(?:[\[\(\s._-](?:cht|tc|big5|hant)[\]\)\s._-]|繁中|繁体|繁日)",
    re.IGNORECASE,
)


def _resolve_dual_language_duplicates(scan: dict[str, Any]) -> int:
    """When a BD/batch pack bundles both Simplified Chinese (CHS) and Traditional Chinese (CHT)
    hardsubbed video copies of the exact same episode (e.g. `[CHS].mkv` vs `[CHT].mkv`),
    automatically keep the CHS copy and drop the CHT duplicate (along with its companion
    subtitles) so the pack ingests cleanly instead of being blocked as a duplicate conflict."""
    files = scan.get("files") or []
    dup_groups = collect_groups(files)
    if not dup_groups:
        return 0

    def _lang_bucket(row: dict[str, Any]) -> str:
        probe = f" {row.get('rel_path') or ''} {row.get('filename') or ''} "
        has_chs = bool(_CHS_LANG_RE.search(probe))
        has_cht = bool(_CHT_LANG_RE.search(probe))
        if has_chs and not has_cht:
            return "chs"
        if has_cht and not has_chs:
            return "cht"
        return ""

    drop_ids: set[str] = set()
    drop_video_stems: set[tuple[str, str]] = set()
    resolved_eps = 0

    for rows in dup_groups.values():
        chs_rows = [r for r in rows if _lang_bucket(r) == "chs"]
        cht_rows = [r for r in rows if _lang_bucket(r) == "cht"]
        if chs_rows and cht_rows and len(chs_rows) + len(cht_rows) == len(rows):
            resolved_eps += 1
            for r in cht_rows:
                rid = str(r.get("id") or "")
                if rid:
                    drop_ids.add(rid)
                orig = Path(str(r.get("path") or r.get("rel_path") or ""))
                drop_video_stems.add((str(orig.parent), orig.stem.lower()))

    if not drop_ids:
        return 0

    kept: list[dict[str, Any]] = []
    for row in files:
        rid = str(row.get("id") or "")
        if rid in drop_ids:
            continue
        if row.get("category") == "subtitle":
            orig = Path(str(row.get("path") or row.get("rel_path") or ""))
            stem_low = orig.stem.lower()
            parent_str = str(orig.parent)
            if any(
                p == parent_str and (stem_low == vstem or stem_low.startswith(vstem + "."))
                for p, vstem in drop_video_stems
            ):
                continue
        kept.append(row)

    scan["files"] = kept
    logger.info(
        "检测到同包简繁双版本冲突（%d 集），已自动优先保留简体版本并跳过 %d 个繁体重复文件",
        resolved_eps,
        len(drop_ids),
    )
    return len(drop_ids)


def _reclassify_colliding_spinoff_prefixes(scan: dict[str, Any], meta: dict[str, Any]) -> int:
    """When a pack bundles both the main series and a spin-off short in the SAME folder with
    colliding episode numbers (e.g. `Toji No Miko - 01..24` + `Mini Toji - 01..10`),
    keep the main series prefix as episodes and reclassify the secondary spin-off prefix
    into `Season 00` (`special`) with its prefix preserved as `special_type`."""
    files = scan.get("files") or []
    dup_groups = collect_groups(files)
    if not dup_groups:
        return 0

    def _parent_key(row: dict[str, Any]) -> str:
        rel = str(row.get("rel_path") or "").replace("\\", "/")
        parts = [p for p in rel.split("/") if p not in ("", ".")]
        return "/".join(parts[:-1])

    # Collect all episode rows grouped by (season, parent_dir, prefix)
    prefix_rows: dict[tuple[int, str, str], list[dict[str, Any]]] = {}
    prefix_ep_sets: dict[tuple[int, str, str], set[str]] = {}
    for row in files:
        if (
            not isinstance(row, dict)
            or row.get("category") != "video"
            or row.get("kind") != "episode"
            or row.get("collection")
        ):
            continue
        s_val = _to_int(row.get("season")) or 1
        pkey = _parent_key(row)
        prefix = _extract_episode_title_prefix(str(row.get("filename") or ""))
        if not prefix:
            continue
        ep_key = str(row.get("episode_exact") or row.get("episode") or "")
        prefix_rows.setdefault((s_val, pkey, prefix), []).append(row)
        prefix_ep_sets.setdefault((s_val, pkey, prefix), set()).add(ep_key)

    meta_hints = " ".join(
        str(meta.get(k) or "") for k in ("name", "original_name")
    ).lower()
    spinoff_hints = ("mini", "chibi", "petit", "short", "special", "ova", "oad", "sp", "小剧场", "迷你")

    secondary_prefixes: set[tuple[int, str, str]] = set()
    for rows in dup_groups.values():
        parents = {_parent_key(r) for r in rows}
        if len(parents) != 1:
            continue
        pkey = next(iter(parents))
        s_val = _to_int(rows[0].get("season")) or 1
        prefixes = sorted(
            {
                _extract_episode_title_prefix(str(r.get("filename") or ""))
                for r in rows
                if _extract_episode_title_prefix(str(r.get("filename") or ""))
            }
        )
        if len(prefixes) < 2:
            continue

        def _prefix_rank(p: str) -> tuple[int, int, int, int, str]:
            ep_cnt = len(prefix_ep_sets.get((s_val, pkey, p), set()))
            p_low = p.lower()
            in_meta = 1 if (p_low and (p_low in meta_hints or p_low in pkey.lower())) else 0
            looks_spinoff = 1 if any(h in p_low for h in spinoff_hints) else 0
            return (-ep_cnt, -in_meta, looks_spinoff, len(p), p)

        ranked = sorted(prefixes, key=_prefix_rank)
        primary = ranked[0]
        for other in ranked[1:]:
            if other != primary:
                secondary_prefixes.add((s_val, pkey, other))

    if not secondary_prefixes:
        return 0

    total_reclassified = 0
    for s_val, pkey, prefix in sorted(secondary_prefixes):
        rows_to_move = prefix_rows.get((s_val, pkey, prefix)) or []
        for row in rows_to_move:
            fields = row.setdefault("fields", {})
            ep_val = row.get("episode_exact") or row.get("episode")
            row["kind"] = "special"
            row["season"] = 0
            row["special_type"] = prefix
            if row.get("special_no") is None and ep_val is not None:
                row["special_no"] = row.get("episode")
                row["special_no_raw"] = ep_val
            fields["season"] = 0
            fields["special_type"] = prefix
            if ep_val is not None and not str(fields.get("special_no") or "").strip():
                fields["special_no"] = ep_val
                fields["special_no_raw"] = ep_val
        total_reclassified += len(rows_to_move)
        logger.info(
            "检测到同目录衍生短篇「%s」（%d 个视频）与正片集号冲突，已自动归类为特典（Season 00）",
            prefix,
            len(rows_to_move),
        )
    return total_reclassified


_MULTIPART_EP_RE = re.compile(
    r"(?i)(?:[\s._\-\[\(]|^)(?:(?:part|pt)\.?\s*([A-D]|[1-4]|III|II|I)|cd\s*([1-4]))(?:[\s._\-\]\)]|$)"
)
_PART_LABEL_MAP = {
    "a": "1",
    "b": "2",
    "c": "3",
    "d": "4",
    "1": "1",
    "2": "2",
    "3": "3",
    "4": "4",
    "i": "1",
    "ii": "2",
    "iii": "3",
}


def _extract_multipart_index(filename: str) -> str:
    stem = Path(filename).stem
    m = _MULTIPART_EP_RE.search(stem)
    if not m:
        return ""
    raw = (m.group(1) or m.group(2) or "").strip().lower()
    return _PART_LABEL_MAP.get(raw, "")


def _disambiguate_movie_pack_collisions(
    preview_rows: list[dict[str, Any]],
    files_by_id: dict[str, dict[str, Any]],
) -> int:
    """When multiple distinct files in a movie/multi-cut pack (e.g. Promare + SIDE Galo,
    HELLO WORLD + ANOTHER WORLD [Record 2027/2032], Pokémon 13-movie pack) collide on the
    exact same `new_path`, append a short readable disambiguator from each original filename
    and update companion subtitles together so zero files are falsely blocked."""
    # Group video error rows by their colliding target path
    vid_by_target: dict[str, list[dict[str, Any]]] = {}
    for row in preview_rows:
        if row.get("status") != "error" or row.get("action") != "rename":
            continue
        if row.get("category") != "video":
            continue
        new_p = str(row.get("new_path") or "")
        if new_p:
            vid_by_target.setdefault(new_p, []).append(row)

    if not vid_by_target:
        return 0

    def _clean_tag_suffix(orig_name: str) -> str:
        stem = Path(orig_name).stem
        # Drop leading [Subgroup] and common codec/resolution tags to leave the distinguishing title/part
        s = re.sub(r"^\s*\[[^\]]{1,48}\]\s*", "", stem)
        s = re.sub(
            r"(?i)\[(?:ma10p|hi10p|10bit|8bit|1080p|720p|2160p|4k|bdrip|bd|webrip|web-?dl|dvdrip|hevc|avc|x264|x265|flac|aac|ac3|gb|big5|chs|cht|sc|tc|eng|jpn|arabic|movie|fin|end|tv|yuv\w+|[^\]]*(?:x264|x265|flac|aac|1080p|720p|2160p|bdrip)[^\]]*)\]",
            " ",
            s,
        )
        s = re.sub(r"[\[\]\(\)（）【】/\\:*?\"<>|]", " ", s)
        s = re.sub(r"\s+", " ", s).strip(" -_.·")
        return s[:64].strip()

    video_new_path_by_orig_stem: dict[str, Path] = {}
    used_paths: set[str] = {
        str(r.get("new_path") or "")
        for r in preview_rows
        if r.get("status") != "error" and r.get("new_path")
    }
    resolved_count = 0

    for old_target_str, rows in vid_by_target.items():
        if len(rows) < 2:
            continue
        old_target = Path(old_target_str)

        # Case A: Same-episode multi-part split (e.g. `- 13 Part A` & `- 13 Part B` -> `-part1` / `-part2`)
        part_indices = [
            _extract_multipart_index(Path(str(r.get("original_path") or "")).name)
            for r in rows
        ]
        if all(part_indices) and len(set(part_indices)) == len(rows):
            for r, part_num in sorted(zip(rows, part_indices), key=lambda pair: int(pair[1])):
                orig_path = Path(str(r.get("original_path") or ""))
                candidate = old_target.with_name(f"{old_target.stem}-part{part_num}{old_target.suffix}")
                seq = 2
                while str(candidate) in used_paths:
                    candidate = old_target.with_name(f"{old_target.stem}-part{part_num} ({seq}){old_target.suffix}")
                    seq += 1
                used_paths.add(str(candidate))
                r["new_path"] = str(candidate)
                r["new_name"] = candidate.name
                r["status"] = "ok"
                r["messages"] = [f"已自动保留同集分片后缀（-part{part_num}）"]
                video_new_path_by_orig_stem[orig_path.stem.lower()] = candidate
                resolved_count += 1
            continue

        # Case B: Movie / special / multi-cut packs without duplicate-episode parse_error
        if not all(
            r.get("kind") in ("movie", "special")
            or not any("重复集" in str(m) for m in (r.get("messages") or []))
            for r in rows
        ):
            continue

        # Try keeping shortest/cleanest base name unchanged if it matches the movie pack main feature
        sorted_rows = sorted(rows, key=lambda r: (len(Path(str(r.get("original_path") or "")).name), str(r.get("original_path") or "")))
        for idx, r in enumerate(sorted_rows):
            orig_path = Path(str(r.get("original_path") or ""))
            suffix_label = _clean_tag_suffix(orig_path.name)
            if idx == 0 and old_target_str not in used_paths and all(r.get("kind") == "movie" for r in sorted_rows):
                candidate = old_target
            else:
                tag = f" - {suffix_label}" if suffix_label else f" ({idx + 1})"
                candidate = old_target.with_name(f"{old_target.stem}{tag}{old_target.suffix}")
                seq = 2
                while str(candidate) in used_paths:
                    candidate = old_target.with_name(f"{old_target.stem}{tag} ({seq}){old_target.suffix}")
                    seq += 1

            used_paths.add(str(candidate))
            r["new_path"] = str(candidate)
            r["new_name"] = candidate.name
            r["status"] = "ok"
            r["messages"] = ["已自动区分同包多视频文件避免撞名"]
            video_new_path_by_orig_stem[orig_path.stem.lower()] = candidate
            resolved_count += 1

    # Repath companion subtitles (e.g. `.chs.ass`, `.cht.ass`, `.sc.ass`, `.tc.ass`) to follow their video
    if video_new_path_by_orig_stem:
        for row in preview_rows:
            if row.get("category") != "subtitle" or row.get("action") != "rename":
                continue
            orig_name = Path(str(row.get("original_path") or "")).name
            # Match `<video_stem>.<lang>.<ext>` or `<video_stem>.<ext>`
            matched_video_stem = ""
            for v_stem in video_new_path_by_orig_stem:
                if orig_name.lower().startswith(v_stem + "."):
                    if len(v_stem) > len(matched_video_stem):
                        matched_video_stem = v_stem
            if not matched_video_stem:
                continue
            new_vid = video_new_path_by_orig_stem[matched_video_stem]
            sub_tail = orig_name[len(matched_video_stem) :]  # e.g. ".chs.ass"
            new_sub = new_vid.with_name(f"{new_vid.stem}{sub_tail}")
            if str(new_sub) not in used_paths:
                used_paths.add(str(new_sub))
                row["new_path"] = str(new_sub)
                row["new_name"] = new_sub.name
                row["status"] = "ok"
                row["messages"] = ["已自动跟随视频区分字幕文件名"]
                resolved_count += 1

    return resolved_count


def _bind_scan_to_metadata(
    scan: dict[str, Any],
    meta: dict[str, Any],
    *,
    work_key: str,
    forced_season: int | None = None,
    preserve_detected_seasons: bool = False,
) -> None:
    title = str(meta.get("name") or meta.get("original_name") or "").strip()
    year = meta.get("year")
    media_type = str(meta.get("media_type") or "tv")
    episodes_map = meta.get("episodes") if isinstance(meta.get("episodes"), dict) else {}
    tmdb_id = meta.get("tmdb_id")
    bgm_id = meta.get("bangumi_id")

    match_info = {
        "source": "tmdb" if tmdb_id else "bangumi",
        "tmdb_id": tmdb_id,
        "bangumi_id": bgm_id,
        "media_type": media_type,
        "name": title,
        "original_name": str(meta.get("original_name") or ""),
        "year": year,
        "poster": str(meta.get("poster") or ""),
    }

    non_special_videos = [
        r
        for r in (scan.get("files") or [])
        if isinstance(r, dict)
        and r.get("category") == "video"
        and r.get("kind") != "special"
        and not r.get("collection")
    ]
    single_tv_video = media_type != "movie" and len(non_special_videos) == 1

    for row in scan.get("files") or []:
        if not isinstance(row, dict):
            continue
        fields = row.setdefault("fields", {})
        if row.get("category") != "video":
            continue

        row["identify"] = {
            "work_id": work_key,
            "title": title,
            "year": year,
            "confidence": "confirmed",
            "source": "external_id",
            "segment": "",
            "needs_confirm": False,
        }
        row["match"] = dict(match_info)
        fields["series"] = title
        fields["media_type"] = media_type
        if tmdb_id:
            fields["tmdb_id"] = str(tmdb_id)
        if bgm_id:
            fields["bangumi_id"] = str(bgm_id)
        if year:
            fields["year"] = int(year)

        if media_type == "movie" and row.get("kind") != "special":
            row["kind"] = "movie"
            row["season"] = None
            row["episode"] = None
            fields["season"] = None
            fields["episode"] = None
            if meta.get("premiered") or meta.get("release_date"):
                fields["air_date"] = str(meta.get("premiered") or meta.get("release_date") or "")
            continue

        if row.get("kind") == "unknown":
            row["kind"] = "episode"
        if row.get("kind") == "episode":
            if forced_season is not None and not preserve_detected_seasons:
                fields["season"] = int(forced_season)
                row["season"] = int(forced_season)
            elif _to_int(fields.get("season")) is None:
                fields["season"] = int(forced_season) if forced_season is not None else 1
                row["season"] = int(forced_season) if forced_season is not None else 1
            else:
                row["season"] = _to_int(fields.get("season"))
            # Single-episode TV Special / OVA without an explicit episode number in filename -> default E01
            if (
                single_tv_video
                and row.get("episode") is None
                and not str(fields.get("episode") or "").strip()
            ):
                row["episode"] = 1
                fields["episode"] = 1
        elif row.get("kind") == "special" and _to_int(fields.get("season")) is None:
            fields["season"] = 0
            row["season"] = 0

        season_int = _to_int(fields.get("season"))
        ep_int = _to_int(fields.get("episode"))
        if season_int is not None and ep_int is not None:
            ep_meta = episodes_map.get(f"{season_int}:{ep_int}")
            if isinstance(ep_meta, dict):
                if ep_meta.get("name"):
                    fields["ep_title"] = str(ep_meta["name"])
                if ep_meta.get("air_date"):
                    fields["air_date"] = str(ep_meta["air_date"])

    special_decisions = scan.setdefault("special_decisions", {})
    for item in scan.get("ignored_dirs") or []:
        if not isinstance(item, dict) or item.get("reason") != "special":
            continue
        gid = str(item.get("group_id") or "")
        rel = str(item.get("path") or "").strip("/")
        if rel:
            special_decisions[f"{gid}:{rel}"] = {
                "work_id": work_key,
                "title": title,
                "year": year,
            }


def _extract_target_season_episode(
    row: dict[str, Any] | None,
    category: object,
    final_media_type: str,
) -> tuple[int | None, int | None]:
    if str(category or "") != "video" or final_media_type == "movie" or not isinstance(row, dict):
        return None, None
    kind = str(row.get("kind") or "")
    if kind == "movie":
        return None, None
    fields = row.get("fields") if isinstance(row.get("fields"), dict) else {}
    season_val = _to_int(fields.get("season"))
    episode_val = _to_int(fields.get("episode"))
    if episode_val is None and kind == "special":
        episode_val = _to_int(fields.get("special_no"))
    return season_val, episode_val


def _build_plan(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for row in rows:
        if row.get("action") != "rename":
            continue
        target_text = str(row.get("new_path") or "")
        if not target_text:
            continue
        source = Path(str(row.get("original_path") or ""))
        target = Path(target_text)
        if row.get("category") == "folder" and source.is_dir():
            existing_target = find_existing(target)
            if existing_target is not None and not existing_target.is_dir():
                items.append(
                    {
                        "group_id": row.get("group_id"),
                        "file_id": row.get("file_id"),
                        "category": "folder",
                        "original_path": str(source),
                        "target_path": str(target),
                        "status": "conflict",
                        "message": "目标路径已存在同名文件",
                    }
                )
                continue
            extracted = {str(Path(item)) for item in row.get("extracted_paths") or []}
            files = sorted(
                path
                for path in source.rglob("*")
                if path.is_file()
                and not path.name.startswith(".")
                and str(path) not in extracted
            )
            if not files:
                continue
            for file_path in files:
                try:
                    relative = file_path.relative_to(source)
                except ValueError:
                    continue
                items.append(
                    {
                        "group_id": row.get("group_id"),
                        "file_id": row.get("file_id"),
                        "category": "folder",
                        "original_path": str(file_path),
                        "target_path": str(target / relative),
                        "status": "planned",
                        "message": "",
                    }
                )
            continue
        if row.get("status") == "error":
            items.append(
                {
                    "group_id": row.get("group_id"),
                    "file_id": row.get("file_id"),
                    "category": row.get("category"),
                    "original_path": str(source),
                    "target_path": str(target),
                    "status": "failed",
                    "message": "多个文件映射到同一目标路径，请调整重命名模板",
                }
            )
            continue
        items.append(
            {
                "group_id": row.get("group_id"),
                "file_id": row.get("file_id"),
                "category": row.get("category"),
                "original_path": str(source),
                "target_path": str(target),
                "status": "planned",
                "message": "",
            }
        )
    for idx, it in enumerate(items, start=1):
        it["seq"] = idx
    return items


def _write_move_markers_sync(
    done_items: list[dict[str, Any]],
    settings: dict[str, Any],
    transfer_mode: str,
    *,
    delay_ms: int = 0,
) -> list[str]:
    if not bool(settings.get("parse.write_ignore_markers", True)):
        return []
    if str(settings.get("execution.special_video_policy") or "root") != "root":
        return []
    mode = normalize_transfer_mode(transfer_mode)
    names = special_dir_name_set(settings.get("parse.special_dir_names") or "")
    markers = [
        item.strip()
        for item in str(settings.get("parse.ignore_marker_files") or ".ignore,.nomedia").split(",")
        if item.strip()
    ]
    protected_source_dirs: set[str] = set()
    if mode == "hardlink":
        for item in done_items:
            origin = Path(str(item.get("original_path") or ""))
            if not origin.name:
                continue
            protected_source_dirs.add(str(origin.parent))
            if item.get("category") == "folder":
                protected_source_dirs.add(str(origin))
    written: set[str] = set()
    created: list[str] = []
    for item in done_items:
        target = Path(str(item.get("target_path") or ""))
        if not target.name:
            continue
        is_folder_move = item.get("category") == "folder" and target.is_dir()
        current = target if is_folder_move else target.parent
        folder = None
        while current != current.parent and current.name.lower() in names:
            folder = current
            current = current.parent
        if folder is None and is_folder_move:
            origin = Path(str(item.get("original_path") or ""))
            if origin.name.lower() in names:
                folder = target
        if folder is None or str(folder) in protected_source_dirs:
            continue
        if str(folder) in written or not folder.is_dir():
            continue
        written.add(str(folder))
        for name in markers:
            marker = folder / name
            if marker.exists():
                continue
            try:
                marker.write_text("", encoding="utf-8")
                created.append(str(marker))
                if delay_ms > 0 and should_throttle_paths(settings, marker):
                    sleep_jitter_ms(delay_ms)
            except OSError:
                pass
    return created


def _try_rmdir_if_empty(directory: Path, *, low_io: bool = False, delay_ms: int = 0) -> bool:
    try:
        with os.scandir(directory) as entries:
            if next(entries, None) is not None:
                return False
    except OSError:
        return False
    try:
        os.rmdir(directory)
        if delay_ms > 0:
            sleep_jitter_ms(delay_ms)
        return True
    except OSError as exc:
        if exc.errno in _TRANSIENT_RMDIR_ERRNOS:
            try:
                time.sleep(0.2 if low_io else 0.05)
                with os.scandir(directory) as entries:
                    if next(entries, None) is not None:
                        return False
                os.rmdir(directory)
                if delay_ms > 0:
                    sleep_jitter_ms(delay_ms)
                return True
            except OSError:
                return False
        return False


def _cleanup_moved_source_dirs(
    resolved_path: Path,
    *,
    resolved_was_dir: bool,
    group_source: Path,
    media_root: Path,
    low_io: bool = False,
    delay_ms: int = 0,
) -> None:
    """Safely remove empty subdirectories within `resolved_path` after move mode.
    Never removes `group_source`, `media_root`, or any non-empty directory."""
    try:
        group_src_r = group_source.expanduser().resolve()
        media_root_r = media_root.expanduser().resolve()
    except OSError:
        return

    def _removable(candidate: Path) -> bool:
        try:
            cand_r = candidate.expanduser().resolve()
        except OSError:
            return False
        if cand_r == group_src_r or cand_r == media_root_r:
            return False
        return is_within(cand_r, group_src_r) and is_within(cand_r, media_root_r)

    if resolved_was_dir:
        try:
            if not resolved_path.is_dir():
                return
            for current, _dirs, _files in os.walk(
                resolved_path, topdown=False, onerror=lambda _err: None
            ):
                cand = Path(current)
                if _removable(cand):
                    _try_rmdir_if_empty(cand, low_io=low_io, delay_ms=delay_ms)
        except OSError:
            return
        return

    # Single file directly in download root: do NOT remove the shared download root itself
    parent = resolved_path.parent
    if _removable(parent):
        _try_rmdir_if_empty(parent, low_io=low_io, delay_ms=delay_ms)


class BuiltinRenamerEngine:
    """In-process post-ID rename, hardlink/move, NFO/artwork scrape, and undo engine."""

    def __init__(
        self,
        settings: Settings,
        *,
        meta_fetcher: Callable[..., dict[str, Any]] | None = None,
        image_downloader: Callable[[str], bytes] = download_binary,
    ) -> None:
        self.settings = settings
        self._meta_fetcher = meta_fetcher
        self._image_downloader = image_downloader

    def _execute_ingest_sync(
        self,
        *,
        path: str,
        explicit_files: list[str] | None,
        target_dir: str,
        bangumi_id: int | None,
        tmdb_id: int | None,
        media_type: str,
        season: int | None,
        preset: dict[str, Any],
        transfer_mode: str,
        scrape: bool,
        conflict_policy: str,
        dry_run: bool,
        force_network_drive: bool = False,
    ) -> dict[str, Any]:
        media_root = get_media_root(self.settings)
        engine_settings = build_engine_settings(self.settings, preset.get("options"))
        if force_network_drive:
            engine_settings["execution.workflow_force_network_drive"] = True
            if int(engine_settings.get("execution.item_delay_ms") or 0) <= 0:
                engine_settings["execution.item_delay_ms"] = _P115_DEFAULT_ITEM_DELAY_MS
            if int(engine_settings.get("execution.scan_dir_delay_ms") or 0) <= 0:
                engine_settings["execution.scan_dir_delay_ms"] = _P115_DEFAULT_SCAN_DIR_DELAY_MS
            if int(engine_settings.get("scraper.write_delay_ms") or 0) <= 0:
                engine_settings["scraper.write_delay_ms"] = _P115_DEFAULT_SCRAPER_WRITE_DELAY_MS
            engine_settings["scraper.write_concurrency"] = 1
        effective_mode = normalize_transfer_mode(transfer_mode)
        effective_policy = normalize_policy(conflict_policy)

        try:
            resolved_path = resolve_entry(path, media_root)
        except ScanError as exc:
            raise BuiltinRenamerError(str(exc)) from exc

        resolved_target_dir = _resolve_target_dir(
            target_dir or self.settings.p115_default_target_dir or "library/anime",
            media_root,
        )
        # Source root is the parent directory of the target entry (bounded by media_root)
        # so relative paths work cleanly whether `path` is a single file or a torrent folder.
        virtual_source = resolved_path.parent
        if not is_under(virtual_source, media_root):
            virtual_source = media_root
        # When explicit_files are passed (rootless multi-file BT torrent inside download root),
        # `resolved_path` IS the download root itself.
        if explicit_files and resolved_path.is_dir():
            virtual_source = resolved_path

        group = {
            "id": "builtin",
            "name": "内置整理引擎",
            "source": str(virtual_source),
            "target": str(resolved_target_dir),
        }

        explicit_paths: list[Path] | None = None
        if explicit_files:
            explicit_paths = []
            for rel_f in explicit_files:
                cand = Path(rel_f)
                if not cand.is_absolute():
                    cand = media_root / rel_f
                explicit_paths.append(cand)

        try:
            scan = scan_target_path(
                resolved_path,
                group,
                media_root,
                engine_settings,
                explicit_files=explicit_paths,
            )
        except ScanError as exc:
            raise BuiltinRenamerError(str(exc)) from exc

        videos = [row for row in scan.get("files") or [] if row.get("category") == "video"]
        if not videos:
            raise BuiltinRenamerError(f"指定路径下没有找到视频文件：{path}")

        is_multi_season_pack = _resolve_multi_season_pack(scan)

        seasons_set: set[int] = set()
        if season is not None:
            seasons_set.add(int(season))
        for row in videos:
            s = _to_int((row.get("fields") or {}).get("season"))
            if s is not None:
                seasons_set.add(s)
            elif row.get("kind") == "special":
                seasons_set.add(0)
            else:
                seasons_set.add(1)

        fetcher = self._meta_fetcher or fetch_merged_metadata
        try:
            meta = fetcher(
                tmdb_id=tmdb_id,
                bangumi_id=bangumi_id,
                media_type=media_type,
                seasons=sorted(seasons_set) or [1],
                settings=engine_settings,
                season_for_bgm=season,
            )
        except MetadataError as exc:
            raise BuiltinRenamerError(str(exc)) from exc

        final_tmdb_id = int(meta["tmdb_id"]) if meta.get("tmdb_id") else tmdb_id
        final_bgm_id = int(meta["bangumi_id"]) if meta.get("bangumi_id") else bangumi_id
        final_media_type = str(meta.get("media_type") or media_type or "tv")
        work_title = (
            str(meta.get("name") or meta.get("original_name") or "").strip()
            or (f"Bangumi-{final_bgm_id}" if final_bgm_id else f"TMDB-{final_tmdb_id}")
        )
        if not str(meta.get("name") or "").strip():
            meta = {**meta, "name": work_title}

        work_key = f"builtin-{final_media_type}-{final_tmdb_id or final_bgm_id}"
        _bind_scan_to_metadata(
            scan,
            meta,
            work_key=work_key,
            forced_season=season,
            preserve_detected_seasons=is_multi_season_pack,
        )
        _resolve_dual_language_duplicates(scan)
        _reclassify_colliding_bonus_subfolders(scan)
        _reclassify_colliding_spinoff_prefixes(scan, meta)
        files_by_id = {str(r.get("id") or ""): r for r in scan.get("files") or []}

        preview_data = build_preview(scan, preset, engine_settings)
        preview_summary = preview_data.get("summary") or {}
        preview_rows = preview_data.get("rows") or []

        if int(preview_summary.get("error") or 0) > 0:
            disamb_n = _disambiguate_movie_pack_collisions(preview_rows, files_by_id)
            if disamb_n > 0:
                logger.info("已自动区分同包 %d 个撞名视频/字幕文件（避免整包拦截）", disamb_n)
                remaining_errs = sum(1 for r in preview_rows if r.get("status") == "error")
                preview_summary = {**preview_summary, "error": remaining_errs}

        work_info = {
            "title": work_title,
            "original_title": str(meta.get("original_name") or ""),
            "year": meta.get("year"),
            "media_type": final_media_type,
            "tmdb_id": final_tmdb_id,
            "bangumi_id": final_bgm_id,
        }

        if dry_run:
            dry_targets: list[dict[str, Any]] = []
            for row in preview_rows:
                if row.get("action") != "rename":
                    continue
                src_row = files_by_id.get(str(row.get("file_id") or ""))
                t_season, t_ep = _extract_target_season_episode(
                    src_row, row.get("category"), final_media_type
                )
                dry_targets.append(
                    {
                        "original_path": row.get("original_path") or "",
                        "target_path": row.get("new_path") or "",
                        "category": row.get("category") or "",
                        "status": row.get("status") or "",
                        "message": "；".join(row.get("messages") or []),
                        "season": t_season,
                        "episode": t_ep,
                    }
                )
            return {
                "status": "dry_run",
                "work": work_info,
                "meta": meta,
                "counts": preview_summary,
                "scrape": None,
                "scraped_files": [],
                "written_markers": [],
                "show_root": "",
                "items": dry_targets,
                "targets": dry_targets,
                "message": "演练预览完成（未改动磁盘）",
                "resolved_path": str(resolved_path),
                "resolved_target_dir": str(resolved_target_dir),
            }

        if int(preview_summary.get("error") or 0) > 0:
            err_msgs = [
                f"{Path(str(r.get('original_path') or '')).name}：{'；'.join(r.get('messages') or [])}"
                for r in preview_rows
                if r.get("status") == "error"
            ]
            raise BuiltinRenamerError(
                "目标路径冲突，已安全拦截：" + " | ".join(err_msgs[:5])
            )

        plan = _build_plan(preview_rows)
        if not plan:
            return {
                "status": "done",
                "work": work_info,
                "meta": meta,
                "counts": {"done": 0, "skipped": len(preview_rows), "failed": 0, "conflict": 0},
                "scrape": None,
                "scraped_files": [],
                "written_markers": [],
                "show_root": "",
                "items": [],
                "targets": [],
                "message": "所有文件已在目标位置，无需整理",
                "resolved_path": str(resolved_path),
                "resolved_target_dir": str(resolved_target_dir),
            }

        groups_snapshot = scan.get("groups") or [group]
        group_map = build_group_map(groups_snapshot, media_root)
        low_io = is_low_io_for_paths(
            engine_settings,
            resolved_path,
            group.get("source"),
            group.get("target"),
        )
        per_item_delay = configured_item_delay_ms(engine_settings)
        index = DirIndex(low_io=low_io)

        resolved_was_dir = resolved_path.is_dir() and not explicit_files
        executed_items: list[dict[str, Any]] = []
        done_videos_for_scrape: list[dict[str, Any]] = []
        counts = {"done": 0, "skipped": 0, "failed": 0, "conflict": 0}
        written_markers: list[str] = []
        scrape_summary: dict[str, Any] | None = None
        scraped_files: list[str] = []
        show_root_str = ""

        io_guard = _NETDRIVE_IO_LOCK if low_io else nullcontext()
        with io_guard:
            for item in plan:
                row = files_by_id.get(str(item.get("file_id") or "")) or {}
                fields = row.get("fields") or {}
                t_season, t_episode = _extract_target_season_episode(
                    row, item.get("category"), final_media_type
                )
                if item.get("status") != "planned":
                    st = str(item.get("status") or "skipped")
                    final_target = str(item.get("target_path") or "")
                    msg = str(item.get("message") or "")
                else:
                    st, final_target, msg = execute_item(
                        item,
                        group_map,
                        media_root,
                        effective_policy,
                        index=index,
                        transfer_mode=effective_mode,
                    )

                counts[st] = counts.get(st, 0) + 1
                record = {
                    "seq": int(item["seq"]),
                    "category": str(item.get("category") or "video"),
                    "kind": str(row.get("kind") or "episode"),
                    "season": t_season,
                    "episode": t_episode,
                    "ep_title": str(fields.get("ep_title") or ""),
                    "original_path": str(item.get("original_path") or ""),
                    "target_path": final_target or str(item.get("target_path") or ""),
                    "status": st,
                    "message": msg,
                }
                executed_items.append(record)

                if st == "done" and record["category"] == "video":
                    done_videos_for_scrape.append(
                        {
                            "target_path": record["target_path"],
                            "season": t_season if t_season is not None else fields.get("season"),
                            "episode": t_episode if t_episode is not None else fields.get("episode"),
                            "kind": record["kind"],
                            "ep_title": record["ep_title"],
                        }
                    )

                if per_item_delay > 0 and should_throttle_paths(
                    engine_settings, record["original_path"], record["target_path"]
                ):
                    sleep_jitter_ms(per_item_delay)

            done_items = [x for x in executed_items if x["status"] == "done"]
            try:
                written_markers = _write_move_markers_sync(
                    done_items,
                    engine_settings,
                    effective_mode,
                    delay_ms=per_item_delay,
                )
            except Exception as exc:
                logger.warning("Writing ignore markers failed: %s", exc)

            keep_empty_dirs = bool(engine_settings.get("execution.keep_empty_dirs", False))
            if effective_mode != "hardlink" and not keep_empty_dirs and done_items:
                try:
                    _cleanup_moved_source_dirs(
                        resolved_path,
                        resolved_was_dir=resolved_was_dir,
                        group_source=Path(group["source"]),
                        media_root=media_root,
                        low_io=low_io,
                        delay_ms=(
                            per_item_delay
                            if should_throttle_paths(engine_settings, resolved_path)
                            else 0
                        ),
                    )
                except Exception as exc:
                    logger.warning("Cleanup empty dirs after move failed: %s", exc)

            op_status = (
                "conflict"
                if counts["conflict"]
                else ("partial" if counts["failed"] else "done")
            )

            if done_videos_for_scrape:
                first_video = Path(str(done_videos_for_scrape[0]["target_path"]))
                show_root = infer_show_root(
                    first_video, resolved_target_dir, final_media_type, engine_settings
                )
                show_root_str = str(show_root)
                if scrape:
                    res = scrape_work(
                        show_root=show_root,
                        meta=meta,
                        video_entries=done_videos_for_scrape,
                        settings=engine_settings,
                        boundary=resolved_target_dir,
                        downloader=self._image_downloader,
                    )
                    scraped_files = list(res.get("files_written") or [])
                    scrape_summary = {
                        "works_scraped": 1,
                        "nfo_written": res["nfo_written"],
                        "images_downloaded": res["images_downloaded"],
                        "skipped": res["skipped"],
                    "failed": res["failed"],
                    "errors": (res.get("errors") or [])[:10],
                }

        msg = (
            f"入库完成（成功 {counts['done']}）"
            if op_status == "done"
            else (
                f"部分目标已存在冲突（成功 {counts['done']}，冲突 {counts['conflict']}）"
                if op_status == "conflict"
                else f"部分文件处理失败（成功 {counts['done']}，失败 {counts['failed']}）"
            )
        )

        return {
            "status": op_status,
            "work": work_info,
            "meta": meta,
            "counts": counts,
            "scrape": scrape_summary,
            "scraped_files": scraped_files,
            "written_markers": written_markers,
            "show_root": show_root_str,
            "items": executed_items,
            "targets": executed_items,
            "message": msg,
            "resolved_path": str(resolved_path),
            "resolved_target_dir": str(resolved_target_dir),
        }

    async def ingest(
        self,
        session: AsyncSession,
        *,
        path: str,
        explicit_files: list[str] | None = None,
        target_dir: str = "",
        bangumi_id: int | None = None,
        tmdb_id: int | None = None,
        media_type: str = "",
        season: int | None = None,
        naming_preset_id: str = "",
        transfer_mode: str | None = None,
        scrape: bool | None = None,
        conflict_policy: str = "",
        task_id: str = "",
        series_id: int | None = None,
        dry_run: bool = False,
        force_network_drive: bool = False,
    ) -> IngestResultPayload:
        if bangumi_id is None and tmdb_id is None:
            raise BuiltinRenamerError("bangumi_id 和 tmdb_id 至少需要提供一个")

        preset = await resolve_naming_preset(
            session,
            preset_id=naming_preset_id,
            fallback_id=self.settings.renamer_default_naming_preset_id,
        )
        effective_mode = normalize_transfer_mode(
            transfer_mode or self.settings.p115_default_transfer_mode or "move"
        )
        effective_scrape = (
            bool(scrape) if scrape is not None else bool(self.settings.renamer_scraper_enabled)
        )
        effective_policy = normalize_policy(
            conflict_policy or self.settings.renamer_default_conflict_policy or "skip"
        )

        result = await asyncio.to_thread(
            self._execute_ingest_sync,
            path=path,
            explicit_files=explicit_files,
            target_dir=target_dir,
            bangumi_id=bangumi_id,
            tmdb_id=tmdb_id,
            media_type=media_type,
            season=season,
            preset=preset,
            transfer_mode=effective_mode,
            scrape=effective_scrape,
            conflict_policy=effective_policy,
            dry_run=dry_run,
            force_network_drive=force_network_drive,
        )

        operation_id = ""
        if not dry_run and result["items"]:
            operation_id = _generate_operation_id()
            work = result["work"]
            op = RenamerOperation(
                id=operation_id,
                task_id=task_id,
                series_id=series_id,
                bangumi_id=work.get("bangumi_id"),
                tmdb_id=work.get("tmdb_id"),
                work_title=str(work.get("title") or ""),
                media_type=str(work.get("media_type") or "tv"),
                preset_id=preset["id"],
                preset_name=preset["name"],
                source_path=result["resolved_path"],
                target_dir=result["resolved_target_dir"],
                transfer_mode=effective_mode,
                conflict_policy=effective_policy,
                status=result["status"],
                message=result["message"],
                counts=result["counts"],
                scrape_summary=result["scrape"],
                scraped_files=result["scraped_files"],
                written_markers=result["written_markers"],
                meta_snapshot=result["meta"],
                show_root=result["show_root"],
            )
            session.add(op)
            for item in result["items"]:
                session.add(
                    RenamerOperationItem(
                        operation_id=operation_id,
                        seq=item["seq"],
                        category=item["category"],
                        kind=item["kind"],
                        season=item["season"],
                        episode=item["episode"],
                        ep_title=item["ep_title"],
                        original_path=item["original_path"],
                        target_path=item["target_path"],
                        status=item["status"],
                        message=item["message"],
                    )
                )
            await session.commit()

        target_models = [
            IngestTargetItem(
                original_path=str(t.get("original_path") or ""),
                target_path=str(t.get("target_path") or ""),
                category=str(t.get("category") or ""),
                status=str(t.get("status") or ""),
                message=str(t.get("message") or ""),
                season=t.get("season"),
                episode=t.get("episode"),
            )
            for t in result["targets"]
        ]

        return IngestResultPayload(
            job_id=operation_id,
            external_ref=task_id,
            status=result["status"],
            work=result["work"],
            operation_id=operation_id,
            scan_id="",
            naming_preset_id=preset["id"],
            transfer_mode=effective_mode,
            counts=result["counts"],
            scrape=result["scrape"],
            targets=target_models,
            message=result["message"],
        )

    def _execute_undo_sync(
        self,
        *,
        items: list[dict[str, Any]],
        source_root: str,
        target_dir: str,
        transfer_mode: str,
        written_markers: list[str],
        scraped_files: list[str],
    ) -> dict[str, Any]:
        media_root = get_media_root(self.settings)
        engine_settings = build_engine_settings(self.settings)
        groups = [
            {
                "id": "builtin",
                "source": source_root or str(media_root),
                "target": target_dir or str(media_root),
            }
        ]
        low_io = is_low_io_for_paths(engine_settings, source_root, target_dir)
        delay_ms = configured_item_delay_ms(engine_settings)
        if low_io and delay_ms <= 0:
            delay_ms = _P115_DEFAULT_ITEM_DELAY_MS

        io_guard = _NETDRIVE_IO_LOCK if low_io else nullcontext()
        with io_guard:
            undo_results = undo_items(
                items,
                groups,
                media_root,
                keep_empty_dirs=False,
                low_io=low_io,
                transfer_mode=transfer_mode,
                item_delay_ms=delay_ms,
            )

            # Clean up markers written by this operation
            removed_markers = cleanup_written_markers(written_markers, groups, media_root)

            # Clean up scraped NFO/artwork files written by this operation
            removed_scraped: list[str] = []
            target_root = Path(target_dir) if target_dir else media_root
            for raw_p in scraped_files:
                p = Path(str(raw_p or ""))
                if not p.name or not is_within(p, media_root) or not p.is_file():
                    continue
                try:
                    p.unlink()
                    removed_scraped.append(str(p))
                    remove_empty_parents(p, target_root)
                    if low_io and delay_ms > 0:
                        sleep_jitter_ms(delay_ms)
                except OSError:
                    continue

        counts = {"done": 0, "skipped": 0, "failed": 0}
        for r in undo_results:
            st = str(r.get("status") or "skipped")
            counts[st] = counts.get(st, 0) + 1

        return {
            "results": undo_results,
            "counts": counts,
            "removed_markers": removed_markers,
            "removed_scraped": removed_scraped,
        }

    async def undo_operation(
        self, session: AsyncSession, operation_id: str
    ) -> dict[str, Any]:
        op = await session.get(RenamerOperation, operation_id)
        if op is None:
            raise BuiltinRenamerError(f"未找到整理记录：{operation_id}")
        if op.status == "undone":
            return {
                "operation_id": op.id,
                "status": "undone",
                "message": "该整理记录已经撤销过",
                "counts": {"done": 0, "skipped": 0, "failed": 0},
            }

        item_rows = (
            await session.execute(
                select(RenamerOperationItem)
                .where(RenamerOperationItem.operation_id == op.id)
                .order_by(RenamerOperationItem.seq.asc())
            )
        ).scalars().all()

        item_dicts = [
            {
                "seq": r.seq,
                "file_id": str(r.seq),
                "group_id": "builtin",
                "category": r.category,
                "original_path": r.original_path,
                "target_path": r.target_path,
                "status": r.status,
            }
            for r in item_rows
        ]
        src_root = str(Path(op.source_path).parent) if op.source_path else str(get_media_root(self.settings))
        if not is_under(Path(src_root), get_media_root(self.settings)):
            src_root = str(get_media_root(self.settings))

        res = await asyncio.to_thread(
            self._execute_undo_sync,
            items=item_dicts,
            source_root=src_root,
            target_dir=op.target_dir,
            transfer_mode=op.transfer_mode,
            written_markers=list(op.written_markers or []),
            scraped_files=list(op.scraped_files or []),
        )

        by_seq = {int(r["file_id"]): r for r in res["results"] if r.get("file_id")}
        for row in item_rows:
            r = by_seq.get(row.seq)
            if r and r.get("status") == "done":
                row.status = "undone"
                row.message = str(r.get("message") or "已撤销")

        op.status = "undone"
        op.message = (
            f"已撤销（还原 {res['counts']['done']}，跳过 {res['counts']['skipped']}，"
            f"失败 {res['counts']['failed']}，清理刮削文件 {len(res['removed_scraped'])}）"
        )
        await session.commit()
        return {
            "operation_id": op.id,
            "status": op.status,
            "message": op.message,
            "counts": res["counts"],
            "removed_markers": len(res["removed_markers"]),
            "removed_scraped": len(res["removed_scraped"]),
        }

    def _execute_rescrape_sync(
        self,
        *,
        op: RenamerOperation,
        video_entries: list[dict[str, Any]],
        overwrite: bool,
    ) -> dict[str, Any]:
        media_root = get_media_root(self.settings)
        engine_settings = build_engine_settings(self.settings)
        engine_settings["scraper.overwrite_existing"] = bool(overwrite)

        meta = op.meta_snapshot if isinstance(op.meta_snapshot, dict) else None
        if not meta:
            seasons = sorted({int(v.get("season") or 1) for v in video_entries}) or [1]
            fetcher = self._meta_fetcher or fetch_merged_metadata
            meta = fetcher(
                tmdb_id=op.tmdb_id,
                bangumi_id=op.bangumi_id,
                media_type=op.media_type,
                seasons=seasons,
                settings=engine_settings,
            )

        boundary = Path(op.target_dir) if op.target_dir else media_root
        show_root = (
            Path(op.show_root)
            if op.show_root
            else infer_show_root(
                Path(video_entries[0]["target_path"]),
                boundary,
                str(meta.get("media_type") or op.media_type or "tv"),
                engine_settings,
            )
        )
        res = scrape_work(
            show_root=show_root,
            meta=meta,
            video_entries=video_entries,
            settings=engine_settings,
            boundary=boundary,
            downloader=self._image_downloader,
        )
        return {
            "meta": meta,
            "show_root": str(show_root),
            "files_written": list(res.get("files_written") or []),
            "summary": {
                "works_scraped": 1,
                "nfo_written": res["nfo_written"],
                "images_downloaded": res["images_downloaded"],
                "skipped": res["skipped"],
                "failed": res["failed"],
                "errors": (res.get("errors") or [])[:10],
            },
        }

    async def rescrape_operation(
        self,
        session: AsyncSession,
        operation_id: str,
        *,
        overwrite: bool = True,
    ) -> dict[str, Any]:
        op = await session.get(RenamerOperation, operation_id)
        if op is None:
            raise BuiltinRenamerError(f"未找到整理记录：{operation_id}")
        if op.status == "undone":
            raise BuiltinRenamerError("已撤销的整理记录无法重新刮削")

        item_rows = (
            await session.execute(
                select(RenamerOperationItem)
                .where(
                    RenamerOperationItem.operation_id == op.id,
                    RenamerOperationItem.category == "video",
                    RenamerOperationItem.status == "done",
                )
                .order_by(RenamerOperationItem.seq.asc())
            )
        ).scalars().all()

        video_entries = [
            {
                "target_path": r.target_path,
                "season": r.season,
                "episode": r.episode,
                "kind": r.kind or "episode",
                "ep_title": r.ep_title or "",
            }
            for r in item_rows
            if r.target_path and Path(r.target_path).exists()
        ]
        if not video_entries:
            raise BuiltinRenamerError("目标视频文件均已不存在，无法重新刮削")

        res = await asyncio.to_thread(
            self._execute_rescrape_sync,
            op=op,
            video_entries=video_entries,
            overwrite=overwrite,
        )
        op.meta_snapshot = res["meta"]
        op.show_root = res["show_root"]
        op.scrape_summary = res["summary"]
        merged_files = list(dict.fromkeys(list(op.scraped_files or []) + res["files_written"]))
        op.scraped_files = merged_files
        await session.commit()
        return {
            "operation_id": op.id,
            "scrape": res["summary"],
            "message": (
                f"重新刮削完成：写入 NFO {res['summary']['nfo_written']} 个，"
                f"下载图片 {res['summary']['images_downloaded']} 张"
            ),
        }

    async def test_tmdb_connection(self, api_key_override: str = "") -> dict[str, Any]:
        key = (api_key_override or self.settings.tmdb_api_key or "").strip()
        proxy = str(self.settings.indexer_proxy or "").strip()
        if not key:
            raise BuiltinRenamerError("请先填写 TMDB API Key")
        try:
            res = await asyncio.to_thread(test_connectivity, proxy, key)
            return res
        except MetadataError as exc:
            raise BuiltinRenamerError(str(exc)) from exc
