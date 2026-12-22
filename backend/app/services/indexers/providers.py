from __future__ import annotations

import html as html_mod
import logging
import re
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import quote

from app.core.config import Settings
from app.services.downloaders.p115 import extract_magnet_info_hash
from app.services.indexers.base import (
    BaseIndexer,
    ReleaseItem,
    parse_human_size,
    parse_rss_datetime,
)

logger = logging.getLogger(__name__)

_HEX40_RE = re.compile(r"\b([0-9a-fA-F]{40})\b")
_MIKAN_BANGUMI_HREF_RE = re.compile(r"/Home/Bangumi/(\d+)")
_MIKAN_BGM_SUBJECT_RE = re.compile(r"(?:bgm\.tv|bangumi\.tv|chii\.in)/subject/(\d+)", re.IGNORECASE)
_MIKAN_SUBGROUP_ANCHOR_RE = re.compile(
    r'data-anchor="#(\d+)"[^>]*>([^<]+)<', re.IGNORECASE
)
_MIKAN_SUBGROUP_RSS_RE = re.compile(
    r"/RSS/Bangumi\?bangumiId=\d+&(?:amp;)?subgroupid=(\d+)", re.IGNORECASE
)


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
        items = self._parse_feed(xml_text, limit=limit)
        for item in items:
            item.verified_series = True
        return items

    async def search_bangumi_candidates(self, keyword: str, *, limit: int = 12) -> list[str]:
        """Search Mikan's web catalog page and return deduplicated candidate Mikan bangumi IDs."""
        kw = (keyword or "").strip()
        if not kw:
            return []
        html_text = await self._fetch_text(
            f"{self.base_url}/Home/Search", params={"searchstr": kw}
        )
        seen: set[str] = set()
        out: list[str] = []
        for mid in _MIKAN_BANGUMI_HREF_RE.findall(html_text):
            if mid not in seen:
                seen.add(mid)
                out.append(mid)
                if len(out) >= limit:
                    break
        return out

    async def fetch_bangumi_page_info(self, mikan_bangumi_id: str) -> dict[str, Any]:
        """Fetch `/Home/Bangumi/{mikan_id}` and extract its verified Bangumi subject ID
        and the list of available subgroups (`id`, `name`, `rss_url`)."""
        mid = str(mikan_bangumi_id or "").strip()
        if not mid:
            return {"mikan_bangumi_id": "", "bangumi_id": None, "subgroups": []}
        html_text = await self._fetch_text(f"{self.base_url}/Home/Bangumi/{mid}")
        bgm_match = _MIKAN_BGM_SUBJECT_RE.search(html_text)
        bgm_id = int(bgm_match.group(1)) if bgm_match else None

        subgroups: list[dict[str, str]] = []
        seen_sg: set[str] = set()
        for sg_id, raw_name in _MIKAN_SUBGROUP_ANCHOR_RE.findall(html_text):
            if sg_id in seen_sg:
                continue
            name = html_mod.unescape(raw_name).strip()
            if not name:
                continue
            seen_sg.add(sg_id)
            subgroups.append(
                {
                    "id": sg_id,
                    "name": name,
                    "rss_url": f"{self.base_url}/RSS/Bangumi?bangumiId={mid}&subgroupid={sg_id}",
                }
            )
        if not subgroups:
            for sg_id in _MIKAN_SUBGROUP_RSS_RE.findall(html_text):
                if sg_id in seen_sg:
                    continue
                seen_sg.add(sg_id)
                subgroups.append(
                    {
                        "id": sg_id,
                        "name": f"Subgroup #{sg_id}",
                        "rss_url": f"{self.base_url}/RSS/Bangumi?bangumiId={mid}&subgroupid={sg_id}",
                    }
                )
        return {
            "mikan_bangumi_id": mid,
            "bangumi_id": bgm_id,
            "subgroups": subgroups,
            "rss_url": f"{self.base_url}/RSS/Bangumi?bangumiId={mid}",
        }

    async def resolve_mikan_bangumi_id(
        self,
        bangumi_id: int,
        titles: list[str],
        *,
        max_candidates: int = 8,
    ) -> dict[str, Any] | None:
        """Resolve a Bangumi subject ID to its exact verified Mikan bangumi ID by searching
        candidate titles and verifying the `bgm.tv/subject/{bangumi_id}` link on each Mikan page."""
        if not bangumi_id:
            return None
        candidate_ids: list[str] = []
        seen_cands: set[str] = set()
        tried_queries: set[str] = set()
        for raw_title in titles:
            q = re.sub(r"\s+", " ", str(raw_title or "")).strip()
            if not q or q.lower() in tried_queries:
                continue
            tried_queries.add(q.lower())
            try:
                mids = await self.search_bangumi_candidates(q, limit=max_candidates)
            except Exception as exc:
                logger.debug("Mikan candidate search failed for %r: %s", q, exc)
                continue
            for mid in mids:
                if mid not in seen_cands:
                    seen_cands.add(mid)
                    candidate_ids.append(mid)
            if len(candidate_ids) >= max_candidates:
                break

        for mid in candidate_ids[:max_candidates]:
            try:
                info = await self.fetch_bangumi_page_info(mid)
            except Exception as exc:
                # Some removed/DMCA'd Mikan pages return 404; skip and check remaining candidates
                logger.debug("Mikan page %s fetch skipped: %s", mid, exc)
                continue
            if info.get("bangumi_id") == int(bangumi_id):
                return info
        return None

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
