from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_SUBGROUP_RE = re.compile(r"^\s*[\[\【]([^\]\】]{1,60})[\]\】]")
_RESOLUTION_RE = re.compile(r"\b(2160p|4K|1080p|720p|480p)\b", re.IGNORECASE)
_SOURCE_RE = re.compile(r"\b(BDRip|BDMV|BluRay|Blu-Ray|WEB-DL|WebRip|DVDRip|HDTV)\b", re.IGNORECASE)
_CODEC_RE = re.compile(r"\b(HEVC|x265|H\.?265|AVC|x264|H\.?264|AV1)\b", re.IGNORECASE)
_BIT_DEPTH_RE = re.compile(r"\b(10[\s-]?bit|Ma10p|Hi10p|8[\s-]?bit)\b", re.IGNORECASE)
_SPECIAL_RE = re.compile(r"\b(OVA|OAD|SP\d*|NCOP\d*|NCED\d*|PV\d*|CM\d*|Menu|Bonus)\b", re.IGNORECASE)

# Batch episode range patterns: [01-12], 01-24, 01~12, 全12集, 第01-12话
_RANGE_RE = re.compile(
    r"(?:[\[\【\(第\s])(\d{1,3})\s*[-~～]\s*(\d{1,3})(?:[\]\】\)话話集\s]|$)"
)
_FULL_BATCH_RE = re.compile(r"(?:全\s*(\d{1,3})\s*[话話集]|合集|Complete|Batch)", re.IGNORECASE)

# Single episode patterns (ordered from most explicit to general)
_EP_PATTERNS = [
    re.compile(r"\bS\d{1,2}E(\d{1,4})(?:v\d)?\b", re.IGNORECASE),
    re.compile(r"第\s*(\d{1,4})\s*[话話集]"),
    re.compile(r"(?:\bEP?|\s-\s)\s*(\d{1,4})(?:v\d)?(?:\b|[\s\[\【\(]|$)", re.IGNORECASE),
    re.compile(r"[\[\【](\d{2,4})(?:v\d)?[\]\】]"),
]

_LANG_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("CHS", re.compile(r"(?:CHS|GB|SC|简日|简繁|简体|简中)", re.IGNORECASE)),
    ("CHT", re.compile(r"(?:CHT|BIG5|TC|繁日|简繁|繁体|繁中)", re.IGNORECASE)),
    ("Bilingual", re.compile(r"(?:简日|繁日|双语|雙語|JPSC|JPTC)", re.IGNORECASE)),
    ("Softsub", re.compile(r"(?:内封|內封|外挂|外掛|ASS|SRT|MKV)", re.IGNORECASE)),
    ("Hardsub", re.compile(r"(?:内嵌|內嵌)", re.IGNORECASE)),
]


@dataclass(slots=True)
class ParsedRelease:
    subgroup: str = ""
    resolution: str = ""
    source: str = ""
    codec: str = ""
    bit_depth: str = ""
    languages: list[str] = field(default_factory=list)
    episode: int | None = None
    episode_range: tuple[int, int] | None = None
    is_batch: bool = False
    is_special: bool = False


def parse_anime_title(title: str) -> ParsedRelease:
    """Parse common anime fansub release names (Mikan / DMHY / Nyaa)."""
    text = (title or "").strip()
    if not text:
        return ParsedRelease()

    subgroup = ""
    m_sub = _SUBGROUP_RE.match(text)
    if m_sub:
        subgroup = m_sub.group(1).strip()

    resolution = ""
    m_res = _RESOLUTION_RE.search(text)
    if m_res:
        val = m_res.group(1).upper()
        resolution = "2160p" if val in ("4K", "2160P") else val.lower()

    source = ""
    m_src = _SOURCE_RE.search(text)
    if m_src:
        raw_src = m_src.group(1).lower()
        if raw_src in ("bdrip", "bdmv", "bluray", "blu-ray"):
            source = "BDRip"
        elif raw_src == "web-dl":
            source = "WEB-DL"
        elif raw_src == "webrip":
            source = "WebRip"
        else:
            source = m_src.group(1)

    codec = ""
    m_cod = _CODEC_RE.search(text)
    if m_cod:
        raw_cod = m_cod.group(1).lower()
        if any(k in raw_cod for k in ("hevc", "265")):
            codec = "HEVC"
        elif any(k in raw_cod for k in ("avc", "264")):
            codec = "AVC"
        elif "av1" in raw_cod:
            codec = "AV1"

    bit_depth = ""
    m_bit = _BIT_DEPTH_RE.search(text)
    if m_bit:
        bit_depth = "10bit" if "10" in m_bit.group(1) else "8bit"

    languages = [label for label, pat in _LANG_PATTERNS if pat.search(text)]
    is_special = bool(_SPECIAL_RE.search(text))

    # Strip resolution & year tokens before episode extraction to avoid false matches (e.g. 1080, 2024)
    cleaned = re.sub(r"\b(?:2160p|1080p|720p|480p|x265|x264|h\.?265|h\.?264|10bit|8bit)\b", " ", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b(?:19|20)\d{2}\b", " ", cleaned)

    episode_range: tuple[int, int] | None = None
    is_batch = False
    episode: int | None = None

    m_range = _RANGE_RE.search(cleaned)
    if m_range:
        start_ep, end_ep = int(m_range.group(1)), int(m_range.group(2))
        if 0 <= start_ep < end_ep <= 1500:
            episode_range = (start_ep, end_ep)
            is_batch = True

    if not is_batch:
        m_full = _FULL_BATCH_RE.search(cleaned)
        if m_full:
            is_batch = True
            if m_full.group(1):
                episode_range = (1, int(m_full.group(1)))

    if not is_batch:
        for pat in _EP_PATTERNS:
            m_ep = pat.search(cleaned)
            if m_ep:
                val = int(m_ep.group(1))
                if 0 <= val <= 2000:
                    episode = val
                    break

    return ParsedRelease(
        subgroup=subgroup,
        resolution=resolution,
        source=source,
        codec=codec,
        bit_depth=bit_depth,
        languages=languages,
        episode=episode,
        episode_range=episode_range,
        is_batch=is_batch,
        is_special=is_special,
    )


def evaluate_release(
    title: str,
    parsed: ParsedRelease,
    rules: dict[str, Any] | None = None,
    *,
    size_bytes: int = 0,
) -> tuple[bool, int, list[str]]:
    """Score and filter a release against Series filter_rules.

    Supported keys in `rules`:
    - `exclude_keywords`: list[str] (hard reject)
    - `include_keywords`: list[str] (at least one must appear if non-empty)
    - `preferred_subgroups`: list[str] (ordered bonus points)
    - `preferred_resolutions`: list[str] (default ["1080p", "2160p", "720p"])
    - `preferred_languages`: list[str] (e.g. ["CHS", "Bilingual"])
    - `min_size_mb`: float
    - `max_size_mb`: float
    """
    cfg = rules or {}
    lower_title = title.lower()
    reasons: list[str] = []
    score = 0

    for kw in cfg.get("exclude_keywords") or []:
        if kw and str(kw).lower() in lower_title:
            return False, -100, [f"命中排除关键词: {kw}"]

    include_kws = [str(kw) for kw in (cfg.get("include_keywords") or []) if kw]
    if include_kws:
        if not any(kw.lower() in lower_title for kw in include_kws):
            return False, -50, [f"未命中必须关键词: {include_kws}"]
        score += 15
        reasons.append("命中包含关键词")

    if size_bytes > 0:
        size_mb = size_bytes / (1024 * 1024)
        min_mb = cfg.get("min_size_mb")
        max_mb = cfg.get("max_size_mb")
        if min_mb is not None and size_mb < float(min_mb):
            return False, -50, [f"体积过小 ({size_mb:.1f}MB < {min_mb}MB)"]
        if max_mb is not None and size_mb > float(max_mb):
            return False, -50, [f"体积过大 ({size_mb:.1f}MB > {max_mb}MB)"]

    # Subgroup preference
    pref_groups = [str(g) for g in (cfg.get("preferred_subgroups") or []) if g]
    if pref_groups and parsed.subgroup:
        sub_lower = parsed.subgroup.lower()
        for idx, grp in enumerate(pref_groups):
            if grp.lower() in sub_lower:
                bonus = max(40 - idx * 8, 10)
                score += bonus
                reasons.append(f"字幕组偏好 +{bonus} ({grp})")
                break

    # Resolution score
    pref_res = [str(r).lower() for r in (cfg.get("preferred_resolutions") or ["1080p", "2160p", "720p"])]
    if parsed.resolution and parsed.resolution.lower() in pref_res:
        idx = pref_res.index(parsed.resolution.lower())
        bonus = max(30 - idx * 8, 5)
        score += bonus
        reasons.append(f"分辨率 {parsed.resolution} +{bonus}")

    # Source quality score
    source_scores = {"BDRip": 25, "WEB-DL": 15, "WebRip": 12}
    if parsed.source in source_scores:
        score += source_scores[parsed.source]
        reasons.append(f"片源 {parsed.source} +{source_scores[parsed.source]}")

    # Language preference
    pref_langs = cfg.get("preferred_languages") or ["CHS", "Bilingual"]
    for lang in pref_langs:
        if lang in parsed.languages:
            score += 10
            reasons.append(f"语言 {lang} +10")

    if parsed.codec == "HEVC":
        score += 5
    if parsed.bit_depth == "10bit":
        score += 3

    return True, score, reasons
