from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from urllib.parse import quote

from app.core.config import Settings
from app.services.downloaders.p115 import extract_magnet_info_hash
from app.services.indexers.base import (
    BaseIndexer,
    ReleaseItem,
    parse_human_size,
    parse_rss_datetime,
)

_HEX40_RE = re.compile(r"\b([0-9a-fA-F]{40})\b")


def _child_text(el: ET.Element, *tag_names: str) -> str:
    for name in tag_names:
        found = el.find(name)
        if found is not None and found.text:
            return found.text.strip()
    # Fallback namespace-agnostic local-name lookup
    wanted = {name.split("}")[-1].lower() for name in tag_names}
    for child in el:
        local = child.tag.split("}")[-1].lower()
        if local in wanted and child.text:
            return child.text.strip()
    return ""


def _iter_rss_items(xml_text: str) -> list[ET.Element]:
    root = ET.fromstring(xml_text.strip())
    items = root.findall(".//item")
    if items:
        return items
    # Atom fallback
    return [el for el in root.iter() if el.tag.split("}")[-1].lower() == "entry"]


class MikanIndexer(BaseIndexer):
    """Mikan Project (蜜柑计划) RSS indexer supporting Search, Classic, and per-Bangumi feeds."""

    name = "mikan"

    def __init__(self, settings: Settings, **kwargs) -> None:
        self.base_url = settings.mikan_base_url.rstrip("/")
        super().__init__(settings, **kwargs)

    async def search(self, keyword: str, *, limit: int = 30) -> list[ReleaseItem]:
        xml_text = await self._fetch_text(
            f"{self.base_url}/RSS/Search", params={"searchstr": keyword}
        )
        return self._parse_feed(xml_text, limit=limit)

    async def fetch_latest(self, *, limit: int = 50) -> list[ReleaseItem]:
        xml_text = await self._fetch_text(f"{self.base_url}/RSS/Classic")
        return self._parse_feed(xml_text, limit=limit)

    async def fetch_bangumi(
        self, mikan_bangumi_id: str, subgroup_id: str = "", *, limit: int = 50
    ) -> list[ReleaseItem]:
        params = {"bangumiId": mikan_bangumi_id}
        if subgroup_id:
            params["subgroupid"] = subgroup_id
        xml_text = await self._fetch_text(f"{self.base_url}/RSS/Bangumi", params=params)
        return self._parse_feed(xml_text, limit=limit)

    def _parse_feed(self, xml_text: str, *, limit: int) -> list[ReleaseItem]:
        results: list[ReleaseItem] = []
        for item in _iter_rss_items(xml_text)[:limit]:
            title = _child_text(item, "title")
            link = _child_text(item, "link")
            guid = _child_text(item, "guid") or link or title

            enclosure = item.find("enclosure")
            torrent_url = enclosure.attrib.get("url", "").strip() if enclosure is not None else ""
            size_bytes = 0
            if enclosure is not None and enclosure.attrib.get("length"):
                size_bytes = parse_human_size(enclosure.attrib["length"])

            # Mikan nests <torrent><contentLength> and <pubDate> under its namespace
            pub_text = _child_text(item, "pubDate")
            for sub in item.iter():
                local = sub.tag.split("}")[-1].lower()
                if local == "contentlength" and sub.text and size_bytes == 0:
                    size_bytes = parse_human_size(sub.text)
                elif local == "pubdate" and sub.text and not pub_text:
                    pub_text = sub.text.strip()

            info_hash = ""
            m_hash = _HEX40_RE.search(torrent_url) or _HEX40_RE.search(link)
            if m_hash:
                info_hash = m_hash.group(1).lower()

            magnet_url = (
                f"magnet:?xt=urn:btih:{info_hash}&dn={quote(title)}" if info_hash else ""
            )
            download_url = torrent_url or magnet_url or link
            if not title or not download_url:
                continue

            results.append(
                ReleaseItem(
                    guid=f"mikan:{info_hash or guid}",
                    title=title,
                    indexer_name=self.name,
                    download_url=download_url,
                    magnet_url=magnet_url,
                    torrent_url=torrent_url,
                    info_hash=info_hash,
                    size_bytes=size_bytes,
                    published_at=parse_rss_datetime(pub_text),
                    page_url=link,
                )
            )
        return results


class DmhyIndexer(BaseIndexer):
    """DMHY (动漫花园) RSS search & latest feed indexer."""

    name = "dmhy"

    def __init__(self, settings: Settings, **kwargs) -> None:
        self.base_url = settings.dmhy_base_url.rstrip("/")
        super().__init__(settings, **kwargs)

    async def search(self, keyword: str, *, limit: int = 30) -> list[ReleaseItem]:
        xml_text = await self._fetch_text(
            f"{self.base_url}/topics/rss/rss.xml", params={"keyword": keyword}
        )
        return self._parse_feed(xml_text, limit=limit)

    async def fetch_latest(self, *, limit: int = 50) -> list[ReleaseItem]:
        xml_text = await self._fetch_text(f"{self.base_url}/topics/rss/rss.xml")
        return self._parse_feed(xml_text, limit=limit)

    def _parse_feed(self, xml_text: str, *, limit: int) -> list[ReleaseItem]:
        results: list[ReleaseItem] = []
        for item in _iter_rss_items(xml_text)[:limit]:
            title = _child_text(item, "title")
            link = _child_text(item, "link")
            guid = _child_text(item, "guid") or link or title
            pub_text = _child_text(item, "pubDate")

            enclosure = item.find("enclosure")
            enc_url = enclosure.attrib.get("url", "").strip() if enclosure is not None else ""
            size_bytes = (
                parse_human_size(enclosure.attrib.get("length", ""))
                if enclosure is not None
                else 0
            )

            magnet_url = enc_url if enc_url.lower().startswith("magnet:") else ""
            torrent_url = enc_url if enc_url and not magnet_url else ""
            info_hash = extract_magnet_info_hash(magnet_url)
            download_url = magnet_url or torrent_url or link
            if not title or not download_url:
                continue

            results.append(
                ReleaseItem(
                    guid=f"dmhy:{info_hash or guid}",
                    title=title,
                    indexer_name=self.name,
                    download_url=download_url,
                    magnet_url=magnet_url,
                    torrent_url=torrent_url,
                    info_hash=info_hash,
                    size_bytes=size_bytes,
                    published_at=parse_rss_datetime(pub_text),
                    page_url=link,
                )
            )
        return results


class NyaaIndexer(BaseIndexer):
    """Nyaa.si RSS indexer (anime category 1_0 by default)."""

    name = "nyaa"

    def __init__(self, settings: Settings, **kwargs) -> None:
        self.base_url = settings.nyaa_base_url.rstrip("/")
        super().__init__(settings, **kwargs)

    async def search(
        self, keyword: str, *, limit: int = 30, category: str = "1_0"
    ) -> list[ReleaseItem]:
        xml_text = await self._fetch_text(
            f"{self.base_url}/",
            params={"page": "rss", "q": keyword, "c": category, "f": "0"},
        )
        return self._parse_feed(xml_text, limit=limit)

    async def fetch_latest(self, *, limit: int = 50, category: str = "1_0") -> list[ReleaseItem]:
        xml_text = await self._fetch_text(
            f"{self.base_url}/",
            params={"page": "rss", "c": category, "f": "0"},
        )
        return self._parse_feed(xml_text, limit=limit)

    def _parse_feed(self, xml_text: str, *, limit: int) -> list[ReleaseItem]:
        results: list[ReleaseItem] = []
        for item in _iter_rss_items(xml_text)[:limit]:
            title = _child_text(item, "title")
            torrent_url = _child_text(item, "link")
            guid = _child_text(item, "guid") or torrent_url or title
            pub_text = _child_text(item, "pubDate")

            info_hash = _child_text(item, "infoHash").lower()
            seeders_raw = _child_text(item, "seeders")
            leechers_raw = _child_text(item, "leechers")
            size_raw = _child_text(item, "size")

            magnet_url = (
                f"magnet:?xt=urn:btih:{info_hash}&dn={quote(title)}" if info_hash else ""
            )
            download_url = magnet_url or torrent_url
            if not title or not download_url:
                continue

            results.append(
                ReleaseItem(
                    guid=f"nyaa:{info_hash or guid}",
                    title=title,
                    indexer_name=self.name,
                    download_url=download_url,
                    magnet_url=magnet_url,
                    torrent_url=torrent_url,
                    info_hash=info_hash,
                    size_bytes=parse_human_size(size_raw),
                    seeders=int(seeders_raw) if seeders_raw.isdigit() else None,
                    leechers=int(leechers_raw) if leechers_raw.isdigit() else None,
                    published_at=parse_rss_datetime(pub_text),
                    page_url=guid if guid.startswith("http") else "",
                )
            )
        return results


class GenericRssIndexer(BaseIndexer):
    """Generic RSS / Torznab (Prowlarr / Jackett / custom feed) indexer."""

    name = "rss"

    def __init__(self, settings: Settings, feed_url: str, **kwargs) -> None:
        self.feed_url = feed_url
        self.base_url = feed_url
        super().__init__(settings, **kwargs)

    async def search(self, keyword: str, *, limit: int = 30) -> list[ReleaseItem]:
        items = await self.fetch_latest(limit=200)
        kw = keyword.strip().lower()
        if not kw:
            return items[:limit]
        return [it for it in items if kw in it.title.lower()][:limit]

    async def fetch_latest(self, *, limit: int = 50) -> list[ReleaseItem]:
        xml_text = await self._fetch_text(self.feed_url)
        results: list[ReleaseItem] = []
        for item in _iter_rss_items(xml_text)[:limit]:
            title = _child_text(item, "title")
            link = _child_text(item, "link")
            guid = _child_text(item, "guid") or link or title
            pub_text = _child_text(item, "pubDate")
            enclosure = item.find("enclosure")
            enc_url = enclosure.attrib.get("url", "").strip() if enclosure is not None else ""
            size_bytes = (
                parse_human_size(enclosure.attrib.get("length", ""))
                if enclosure is not None
                else 0
            )
            magnet_url = enc_url if enc_url.lower().startswith("magnet:") else ""
            torrent_url = enc_url if enc_url and not magnet_url else ""
            info_hash = extract_magnet_info_hash(magnet_url)
            download_url = magnet_url or torrent_url or link
            if not title or not download_url:
                continue
            results.append(
                ReleaseItem(
                    guid=f"{self.name}:{info_hash or guid}",
                    title=title,
                    indexer_name=self.name,
                    download_url=download_url,
                    magnet_url=magnet_url,
                    torrent_url=torrent_url,
                    info_hash=info_hash,
                    size_bytes=size_bytes,
                    published_at=parse_rss_datetime(pub_text),
                    page_url=link,
                )
            )
        return results
