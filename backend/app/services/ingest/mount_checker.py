from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

from app.services.renamer_engine.throttle import sleep_jitter_ms

_IGNORED_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}
_IGNORED_SUFFIXES = (".part", ".!qB", ".tmp", ".downloading", ".aria2")


@dataclass(slots=True)
class MountSnapshot:
    exists: bool
    file_count: int
    total_size: int
    signature: str


class MountReadinessChecker:
    """Verify that files completed in 115 Cloud Drive are visible & stable on the local mount.

    Because CloudDrive2 / OpenList / rclone FUSE mounts cache directory listings,
    triggering Anime Renamer the millisecond 115 reports `status == 2` often fails
    with "no video files found". Requiring a non-empty snapshot whose (files, sizes)
    signature stays identical across N consecutive checks prevents premature ingest.
    """

    def __init__(self, media_root: Path) -> None:
        self.media_root = media_root

    def resolve_path(self, relative_path: str) -> Path:
        clean_rel = relative_path.lstrip("/")
        resolved = (self.media_root / clean_rel).resolve()
        root_resolved = self.media_root.resolve()
        if resolved != root_resolved and root_resolved not in resolved.parents:
            raise ValueError(f"Path '{relative_path}' escapes MEDIA_ROOT '{self.media_root}'")
        return resolved

    def inspect(self, relative_path: str, *, scan_dir_delay_ms: int = 0) -> MountSnapshot:
        target = self.resolve_path(relative_path)
        if not target.exists():
            return MountSnapshot(exists=False, file_count=0, total_size=0, signature="")

        entries: list[tuple[str, int]] = []
        if target.is_file():
            size = target.stat().st_size
            entries.append((target.name, size))
        else:
            dirs_visited = 0
            for dirpath, _dirnames, filenames in os.walk(target):
                if scan_dir_delay_ms > 0 and dirs_visited > 0:
                    sleep_jitter_ms(scan_dir_delay_ms)
                dirs_visited += 1
                for fname in filenames:
                    if fname in _IGNORED_NAMES or fname.startswith("."):
                        continue
                    if fname.lower().endswith(_IGNORED_SUFFIXES):
                        continue
                    full_path = Path(dirpath) / fname
                    try:
                        size = full_path.stat().st_size
                    except OSError:
                        continue
                    rel = str(full_path.relative_to(target))
                    entries.append((rel, size))

        entries.sort()
        total_size = sum(size for _, size in entries)
        digest = hashlib.sha1(
            "\n".join(f"{rel}:{size}" for rel, size in entries).encode("utf-8")
        ).hexdigest()
        return MountSnapshot(
            exists=True,
            file_count=len(entries),
            total_size=total_size,
            signature=digest if entries else "",
        )
