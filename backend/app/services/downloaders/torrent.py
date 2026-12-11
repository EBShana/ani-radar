from __future__ import annotations

import hashlib
from dataclasses import dataclass
from urllib.parse import quote


@dataclass(slots=True)
class TorrentInfo:
    info_hash: str
    name: str
    magnet_url: str


def _bdecode(buf: bytes, idx: int = 0) -> tuple[object, int, bytes | None]:
    c = buf[idx : idx + 1]
    if c == b"i":
        end = buf.index(b"e", idx)
        return int(buf[idx + 1 : end]), end + 1, None
    if c == b"l":
        items: list[object] = []
        idx += 1
        while buf[idx : idx + 1] != b"e":
            val, idx, _ = _bdecode(buf, idx)
            items.append(val)
        return items, idx + 1, None
    if c == b"d":
        mapping: dict[bytes, object] = {}
        idx += 1
        info_raw: bytes | None = None
        while buf[idx : idx + 1] != b"e":
            key, idx, _ = _bdecode(buf, idx)
            val_start = idx
            val, idx, _ = _bdecode(buf, idx)
            if isinstance(key, bytes):
                if key == b"info" and info_raw is None:
                    info_raw = buf[val_start:idx]
                mapping[key] = val
        return mapping, idx + 1, info_raw
    colon = buf.index(b":", idx)
    length = int(buf[idx:colon])
    start = colon + 1
    return buf[start : start + length], start + length, None


def torrent_bytes_to_magnet(data: bytes) -> TorrentInfo:
    """Parse a `.torrent` payload and build its canonical magnet URI with info_hash, name, and trackers."""
    meta, _, info_raw = _bdecode(data)
    if not isinstance(meta, dict) or info_raw is None:
        raise ValueError("无效的 .torrent 文件：缺少 info 字典")

    info_hash = hashlib.sha1(info_raw).hexdigest().lower()
    info_dict = meta.get(b"info")
    raw_name = info_dict.get(b"name", b"") if isinstance(info_dict, dict) else b""
    name = raw_name.decode("utf-8", errors="replace") if isinstance(raw_name, bytes) else ""

    parts = [f"xt=urn:btih:{info_hash}"]
    if name:
        parts.append(f"dn={quote(name)}")

    trackers: list[str] = []
    announce = meta.get(b"announce")
    if isinstance(announce, bytes) and announce:
        trackers.append(announce.decode("utf-8", errors="ignore"))
    announce_list = meta.get(b"announce-list")
    if isinstance(announce_list, list):
        for tier in announce_list:
            if isinstance(tier, list):
                for tr in tier:
                    if isinstance(tr, bytes) and tr:
                        url = tr.decode("utf-8", errors="ignore")
                        if url not in trackers:
                            trackers.append(url)
    for tr in trackers[:5]:
        parts.append(f"tr={quote(tr, safe='')}")

    return TorrentInfo(
        info_hash=info_hash,
        name=name,
        magnet_url="magnet:?" + "&".join(parts),
    )
