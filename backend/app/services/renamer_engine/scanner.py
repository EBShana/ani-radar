"""Targeted file/directory scanner for known-ID ingestion (no full-disk discovery)."""

from __future__ import annotations

import os
import stat as stat_module
from pathlib import Path

from .filetypes import ASSET_ONLY_EXTENSIONS, CATEGORY_ORDER, VIDEO_EXTENSIONS, category_for
from .lexicon import OVA_DIR_NAMES, is_named_dir_match
from .parser import parse_asset, parse_file, renumber_specials
from .rules import BUILTIN_RULES, Rule
from .runtime_context import is_under
from .throttle import (
    is_low_io_for_paths,
    scan_dir_delay_ms,
    should_throttle_paths,
    sleep_jitter_ms,
)

IGNORED_DIRS = {
    ".git",
    ".svn",
    "__MACOSX",
    "@eaDir",
    "$RECYCLE.BIN",
    "System Volume Information",
}
MARKER_CANDIDATES = (".ignore", ".nomedia")
MAX_FILES = 20000


class ScanError(Exception):
    pass


def resolve_entry(raw: str, media_root: Path) -> Path:
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = media_root / raw
    try:
        resolved = candidate.resolve()
    except OSError as exc:
        raise ScanError(f"路径无法访问：{raw}") from exc
    if not is_under(resolved, media_root):
        raise ScanError(f"路径不在媒体根目录内：{raw}")
    if not resolved.exists():
        raise ScanError(f"路径不存在：{raw}")
    return resolved


def _split_set(value: object, fallback: tuple[str, ...] = ()) -> set[str]:
    text = str(value or "").strip()
    items = [item.strip() for item in text.split(",") if item.strip()]
    return {item.lower() for item in items} if items else {item.lower() for item in fallback}


class _Context:
    def __init__(
        self,
        settings: dict,
        root: Path,
        group_id: str,
        exclude: set[Path] | None = None,
    ) -> None:
        self.root = root
        self.group_id = group_id
        self.exclude = exclude or set()
        self.all_files = bool(settings.get("parse.scan_all_files", True))
        self.ignore_special = bool(settings.get("parse.ignore_special_dirs", True))
        self.ova_policy = str(settings.get("parse.ova_policy", "move"))
        self.special_names = _split_set(settings.get("parse.special_dir_names"))
        self.marker_names = sorted(
            _split_set(settings.get("parse.ignore_marker_files"), MARKER_CANDIDATES)
        )
        self.write_markers = bool(settings.get("parse.write_ignore_markers", True))
        try:
            self.limit = int(settings.get("parse.max_files") or MAX_FILES)
        except (TypeError, ValueError):
            self.limit = MAX_FILES
        self.found: list[tuple[Path, int | None]] = []
        self.special_videos: dict[Path, str] = {}
        self.ignored: list[dict] = []
        self.markers_written = 0
        self.settings = settings
        self.low_io = is_low_io_for_paths(settings, root)
        self.scan_delay_ms = scan_dir_delay_ms(settings)
        self._dir_listed = 0
        self.dir_cache: dict[str, list[os.DirEntry]] = {}

    def entries(self, directory: Path) -> list[os.DirEntry] | None:
        key = str(directory)
        if self.low_io:
            cached = self.dir_cache.get(key)
            if cached is not None:
                return cached
        if (
            self.scan_delay_ms > 0
            and self._dir_listed > 0
            and should_throttle_paths(self.settings, directory)
        ):
            sleep_jitter_ms(self.scan_delay_ms)
        try:
            with os.scandir(directory) as iterator:
                items = sorted(iterator, key=lambda entry: entry.name.lower())
        except OSError:
            return None
        self._dir_listed += 1
        if self.low_io:
            self.dir_cache[key] = items
        return items

    def add_ignored(self, directory: Path, reason: str) -> None:
        try:
            rel = directory.relative_to(self.root).as_posix()
        except ValueError:
            rel = str(directory)
        self.ignored.append({"group_id": self.group_id, "path": rel, "reason": reason})


def _collect_ignored_videos(
    directory: Path,
    ctx: _Context,
    folder_name: str = "",
    entries: list[os.DirEntry] | None = None,
) -> None:
    if len(ctx.found) >= ctx.limit:
        return
    folder_name = folder_name or directory.name
    if entries is None:
        entries = ctx.entries(directory)
    if entries is None:
        return
    for entry in entries:
        if len(ctx.found) >= ctx.limit:
            return
        name = entry.name
        if name.startswith("."):
            continue
        suffix = os.path.splitext(name.lower())[1]
        if suffix in VIDEO_EXTENSIONS:
            video = Path(entry.path)
            ctx.found.append((video, None))
            ctx.special_videos[video] = folder_name
            continue
        if suffix in ASSET_ONLY_EXTENSIONS:
            continue
        if entry.is_dir(follow_symlinks=False) and name not in IGNORED_DIRS:
            sub = Path(entry.path)
            _collect_ignored_videos(
                sub, ctx, folder_name, ctx.entries(sub) if ctx.low_io else None
            )


def _walk(directory: Path, ctx: _Context, entries: list[os.DirEntry] | None = None) -> None:
    if len(ctx.found) >= ctx.limit:
        return
    if entries is None:
        entries = ctx.entries(directory)
    if entries is None:
        return
    for entry in entries:
        if len(ctx.found) >= ctx.limit:
            return
        name = entry.name
        if name.startswith("."):
            continue
        try:
            is_dir = entry.is_dir(follow_symlinks=False)
        except OSError:
            continue
        if is_dir:
            if name in IGNORED_DIRS:
                continue
            sub = Path(entry.path)
            if ctx.exclude:
                try:
                    resolved = sub.resolve()
                except OSError:
                    resolved = sub
                if resolved in ctx.exclude:
                    continue
            lowered = name.lower()
            if lowered in OVA_DIR_NAMES:
                if ctx.ova_policy == "ignore":
                    ctx.add_ignored(sub, "ova")
                    continue
                _walk(sub, ctx, ctx.entries(sub))
                continue
            if ctx.ignore_special and is_named_dir_match(name, ctx.special_names):
                ctx.add_ignored(sub, "special")
                _collect_ignored_videos(sub, ctx, entries=ctx.entries(sub))
                continue
            sub_entries = ctx.entries(sub)
            if sub_entries is None:
                continue
            names = {child.name.lower() for child in sub_entries}
            if any(marker in names for marker in ctx.marker_names):
                ctx.add_ignored(sub, "marker")
                continue
            _walk(sub, ctx, sub_entries)
        else:
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if not stat_module.S_ISREG(info.st_mode):
                continue
            path = Path(entry.path)
            if ctx.all_files or path.suffix.lower() in VIDEO_EXTENSIONS:
                ctx.found.append((path, info.st_size))


def _mark_special_folder_video(row: dict, folder_name: str) -> None:
    row["special_folder"] = folder_name
    if row.get("kind") != "special":
        row["kind"] = "special"
        row["season"] = 0
        fields = row.setdefault("fields", {})
        fields["season"] = 0
        if not row.get("special_type"):
            row["special_type"] = "SP"
            fields["special_type"] = "SP"
        if row.get("special_no") is None and row.get("episode") is not None:
            row["special_no"] = row["episode"]
            fields["special_no"] = row["episode"]
            if row.get("special_no_raw") is None:
                row["special_no_raw"] = row["episode"]
                fields["special_no_raw"] = row["episode"]


def _target_excludes(group: dict, media_root: Path) -> set[Path]:
    source = Path(group["source"]).expanduser().resolve()
    target = Path(group.get("target") or group["source"]).expanduser().resolve()
    if target != source and is_under(target, source):
        return {target}
    return set()


def _collect_single_file_with_subtitles(file_path: Path, ctx: _Context) -> None:
    try:
        st = file_path.stat()
        ctx.found.append((file_path, st.st_size))
    except OSError as exc:
        raise ScanError(f"无法读取文件：{file_path}") from exc
    if category_for(file_path.suffix) == "video":
        stem_lower = file_path.stem.lower()
        try:
            for sibling in sorted(file_path.parent.iterdir(), key=lambda p: p.name.lower()):
                if sibling == file_path or not sibling.is_file():
                    continue
                if category_for(sibling.suffix) != "subtitle":
                    continue
                sib_stem = sibling.stem.lower()
                if sib_stem == stem_lower or sib_stem.startswith(stem_lower + "."):
                    try:
                        ctx.found.append((sibling, sibling.stat().st_size))
                    except OSError:
                        continue
        except OSError:
            pass


def scan_target_path(
    target_path: Path,
    group: dict,
    media_root: Path,
    settings: dict,
    rules: list[Rule] | None = None,
    explicit_files: list[Path] | None = None,
) -> dict:
    """Scan a single file, a single folder, or an explicit list of torrent files."""
    active_rules = list(rules) if rules is not None else list(BUILTIN_RULES)
    source_root = Path(group["source"]).expanduser().resolve()
    resolved_target = target_path.expanduser().resolve()
    if not resolved_target.exists():
        raise ScanError(f"指定路径不存在：{target_path}")
    if not is_under(resolved_target, media_root):
        raise ScanError(f"指定路径不在媒体根目录内：{target_path}")
    if not is_under(resolved_target, source_root):
        raise ScanError(f"指定路径不在源目录内：{target_path}")

    try:
        limit = int(settings.get("parse.max_files") or MAX_FILES)
    except (TypeError, ValueError):
        limit = MAX_FILES
    limit = max(1, min(limit, 100000))

    ctx = _Context(settings, source_root, str(group["id"]), _target_excludes(group, media_root))
    ctx.limit = limit

    if explicit_files:
        for raw_f in explicit_files:
            try:
                rf = raw_f.expanduser().resolve()
            except OSError:
                continue
            if not rf.is_file() or not is_under(rf, media_root) or not is_under(rf, source_root):
                continue
            try:
                st = rf.stat()
                if ctx.all_files or rf.suffix.lower() in VIDEO_EXTENSIONS:
                    ctx.found.append((rf, st.st_size))
            except OSError:
                continue
    elif resolved_target.is_file():
        _collect_single_file_with_subtitles(resolved_target, ctx)
    elif resolved_target.is_dir():
        _walk(resolved_target, ctx)
    else:
        raise ScanError(f"不支持的路径类型：{target_path}")

    files: list[dict] = []
    category_counts = {key: 0 for key in CATEGORY_ORDER}
    seen: set[Path] = set()
    index = 0
    for path, size in ctx.found:
        if path in seen or index >= limit:
            continue
        seen.add(path)
        category = category_for(path.suffix)
        try:
            if category == "video":
                row = parse_file(source_root, path, settings, active_rules, size)
            else:
                row = parse_asset(source_root, path, settings, active_rules, category, size)
        except (OSError, ValueError):
            continue
        special_folder = ctx.special_videos.get(path, "")
        if special_folder:
            _mark_special_folder_video(row, special_folder)
        row["id"] = f"f{index:04d}"
        row["group_id"] = str(group["id"])
        index += 1
        files.append(row)
        category_counts[category] = category_counts.get(category, 0) + 1

    renumber_specials(files, settings)

    stats: dict[str, int] = {
        "total": len(files),
        "episode": 0,
        "special": 0,
        "movie": 0,
        "unknown": 0,
        "collection": 0,
    }
    stats.update(category_counts)
    for row in files:
        if row["category"] != "video":
            continue
        if row.get("collection"):
            stats["collection"] += 1
        stats[row["kind"] if row["kind"] in ("episode", "special", "movie") else "unknown"] += 1

    return {
        "root": str(media_root),
        "groups": [
            {
                "id": str(group["id"]),
                "name": str(group.get("name") or ""),
                "source": str(group["source"]),
                "target": str(group.get("target") or group["source"]),
            }
        ],
        "sources": [str(resolved_target)],
        "files": files,
        "stats": stats,
        "truncated": len(ctx.found) >= limit,
        "max_files": limit,
        "ignored_dirs": ctx.ignored,
        "markers_written": ctx.markers_written,
    }
