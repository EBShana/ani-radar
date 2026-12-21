from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.services.parser.subgroups import canonicalize_subgroup, subgroup_matches_configured

_SUBGROUP_RE = re.compile(r"^\s*[\[\【]([^\]\】]{1,60})[\]\】]")
_RESOLUTION_RE = re.compile(r"\b(2160p|4K|1080p|720p|480p)\b", re.IGNORECASE)
_PIXEL_DIM_RE = re.compile(r"\b(\d{3,4})\s*[x×]\s*(\d{3,4})\b", re.IGNORECASE)
_RESOLUTION_EXCLUDE_MAP = {
    "2160p": "2160p",
    "4k": "2160p",
    "1080p": "1080p",
    "720p": "720p",
    "480p": "480p",
}
_SOURCE_RE = re.compile(
    r"\b(BDRip|BD-Rip|BDMV|BDRemux|Blu[-_ ]?Ray|WEB-DL|WebRip|DVDRip|HDTV)\b", re.IGNORECASE
)
_BD_TAG_FALLBACK_RE = re.compile(
    r"(?:[\[\【\(]\s*BD(?:[-_ ]?Box)?\s*[\]\】\)]|\bBD\s*(?:1080p|2160p|4K|HEVC|AVC|x265|x264|10bit|Ma10p|Hi10p|Box)\b)",
    re.IGNORECASE,
)
_CODEC_RE = re.compile(r"\b(HEVC|x265|H\.?265|AVC|x264|H\.?264|AV1)\b", re.IGNORECASE)
_BIT_DEPTH_RE = re.compile(r"\b(10[\s-]?bit|Ma10p|Hi10p|8[\s-]?bit)\b", re.IGNORECASE)
_SPECIAL_RE = re.compile(r"\b(OVA|OAD|SP\d*|NCOP\d*|NCED\d*|PV\d*|CM\d*|Menu|Bonus)\b", re.IGNORECASE)

# Batch episode range patterns: [01-12], 01-24, 01~12, 全12集, 第01-12话, Fin, BD-Box
_RANGE_RE = re.compile(
    r"(?:[\[\【\(第\s])(\d{1,3})\s*[-~～]\s*(\d{1,3})(?:[\]\】\)话話集\s]|$)"
)
_FULL_BATCH_RE = re.compile(
    r"(?:全\s*(\d{1,3})\s*[话話集回]|全集|全季|合集|Complete|Batch|BD[-_ ]?Box|Blu[-_ ]?Ray\s*Box|\bFin\b|Vol\.?\s*1\s*[-~～]\s*\d+)",
    re.IGNORECASE,
)
_SINGLE_VOL_RE = re.compile(
    r"\bVol\.?\s*\d{1,2}\b(?!\s*[-~～]\s*\d)", re.IGNORECASE
)
# Raw Blu-ray disc images (BDMV / ISO) cannot be ingested as video files by the renamer
_DISC_IMAGE_RE = re.compile(
    r"(?:\bBDMV\b|\bISO\b|\.iso\b|蓝光原盘|BD原盘)",
    re.IGNORECASE,
)

# Single episode patterns (ordered from most explicit to general)
_EP_PATTERNS = [
    re.compile(r"\bS\d{1,2}E(\d{1,4})(?:v(\d))?\b", re.IGNORECASE),
    re.compile(r"第\s*(\d{1,4})\s*[话話集](?:\s*v(\d))?", re.IGNORECASE),
    re.compile(r"(?:\bEP?|\s-\s)\s*(\d{1,4})(?:\s*v(\d))?(?:\b|[\s\[\【\(]|$)", re.IGNORECASE),
    re.compile(r"[\[\【](\d{2,4})(?:\s*v(\d))?[\]\】]", re.IGNORECASE),
]
_STANDALONE_VERSION_RE = re.compile(
    r"(?:[\[\【\(]\s*v([2-9])\s*[\]\】\)]|\b(?:v|ver\.?)([2-9])\b)",
    re.IGNORECASE,
)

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
    version: int = 1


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
    else:
        m_dim = _PIXEL_DIM_RE.search(text)
        if m_dim:
            w, h = int(m_dim.group(1)), int(m_dim.group(2))
            if h >= 2000 or w >= 3800:
                resolution = "2160p"
            elif h >= 1000 or w >= 1900:
                resolution = "1080p"
            elif h >= 680 or w >= 1200:
                resolution = "720p"
            elif h >= 400:
                resolution = "480p"

    source = ""
    m_src = _SOURCE_RE.search(text)
    if m_src:
        raw_src = m_src.group(1).lower().replace("_", "").replace("-", "").replace(" ", "")
        if raw_src in ("bdrip", "bdmv", "bdremux", "bluray"):
            source = "BDRip"
        elif raw_src == "webdl":
            source = "WEB-DL"
        elif raw_src == "webrip":
            source = "WebRip"
        else:
            source = m_src.group(1)
    elif _BD_TAG_FALLBACK_RE.search(text):
        source = "BDRip"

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

    # Strip resolution, pixel dimensions & year tokens before episode extraction
    cleaned = re.sub(r"\b(?:2160p|1080p|720p|480p|x265|x264|h\.?265|h\.?264|10bit|8bit)\b", " ", text, flags=re.IGNORECASE)
    cleaned = _PIXEL_DIM_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\b(?:19|20)\d{2}\b", " ", cleaned)

    episode_range: tuple[int, int] | None = None
    is_batch = False
    episode: int | None = None
    version = 1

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
                    if m_ep.lastindex and m_ep.lastindex >= 2 and m_ep.group(2):
                        version = max(1, int(m_ep.group(2)))
                    break

    if version == 1:
        m_ver = _STANDALONE_VERSION_RE.search(cleaned)
        if m_ver:
            v_str = m_ver.group(1) or m_ver.group(2)
            if v_str and v_str.isdigit():
                version = max(1, int(v_str))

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
        version=version,
    )


def match_subgroup_tier(
    parsed_subgroup: str,
    rules: dict[str, Any] | None = None,
    *,
    locked_subgroup: str = "",
) -> tuple[str, str, int]:
    """Classify a release's subgroup into:
    ('preferred' | 'fallback' | 'fallback_any' | 'rejected', matched_name, priority_idx).

    Precedence:
    1. `preferred`: locked subgroup (if set) or highest-priority match in `preferred_subgroups`.
    2. `fallback`: match in configured `fallback_subgroups` (multiple sources allowed).
    3. `fallback_any`: any other passing subgroup, ONLY when `allow_any_fallback=True`
       (or when neither `preferred_subgroups` nor `fallback_subgroups` is configured, or legacy
       rules where `allow_any_fallback` is omitted and `fallback_subgroups` is empty).
    """
    cfg = rules or {}
    pref_groups = [str(g).strip() for g in (cfg.get("preferred_subgroups") or []) if str(g).strip()]
    fb_groups = [str(g).strip() for g in (cfg.get("fallback_subgroups") or []) if str(g).strip()]
    allow_any_raw = cfg.get("allow_any_fallback")
    allow_any = (not bool(fb_groups)) if allow_any_raw is None else bool(allow_any_raw)

    sub_clean = (parsed_subgroup or "").strip()
    sub_lower = sub_clean.lower()
    locked = (locked_subgroup or "").strip()

    if locked:
        if sub_lower and subgroup_matches_configured(sub_clean, locked):
            return "preferred", canonicalize_subgroup(locked), 0
    elif pref_groups and sub_lower:
        for idx, grp in enumerate(pref_groups):
            if subgroup_matches_configured(sub_clean, grp):
                return "preferred", grp, idx

    if fb_groups and sub_lower:
        for idx, grp in enumerate(fb_groups):
            if subgroup_matches_configured(sub_clean, grp):
                return "fallback", grp, idx

    if allow_any or (not pref_groups and not fb_groups and not locked):
        return "fallback_any", canonicalize_subgroup(sub_clean), 999

    return "rejected", "", 999


def evaluate_release(
    title: str,
    parsed: ParsedRelease,
    rules: dict[str, Any] | None = None,
    *,
    size_bytes: int = 0,
    locked_subgroup: str = "",
) -> tuple[bool, int, list[str]]:
    """Score and filter a release against Series filter_rules.

    Supported keys in `rules`:
    - `exclude_keywords`: list[str] (hard reject)
    - `include_keywords`: list[str] (at least one must appear if non-empty)
    - `preferred_subgroups`: list[str] (ordered preferred tier)
    - `fallback_subgroups`: list[str] (ordered fallback tier)
    - `preferred_resolutions`: list[str] (default ["1080p", "2160p", "720p"])
    - `preferred_languages`: list[str] (e.g. ["CHS", "Bilingual"])
    - `min_size_mb`: float
    - `max_size_mb`: float
    """
    cfg = rules or {}
    lower_title = title.lower()
    reasons: list[str] = []
    score = 0

    prefer_batch = bool(cfg.get("prefer_batch", False))
    _BATCH_MARKER_EXCLUDES = {"合集", "全集", "全话", "全話", "batch", "complete", "collection"}
    for kw in cfg.get("exclude_keywords") or []:
        kw_str = str(kw).strip()
        if not kw_str:
            continue
        kw_low = kw_str.lower()
        if prefer_batch and parsed.is_batch and kw_low in _BATCH_MARKER_EXCLUDES:
            continue
        if kw_low in lower_title:
            return False, -100, [f"命中排除关键词: {kw_str}"]
        res_target = _RESOLUTION_EXCLUDE_MAP.get(kw_low)
        if res_target and parsed.resolution and parsed.resolution.lower() == res_target:
            return False, -100, [f"命中排除分辨率: {kw_str} ({parsed.resolution})"]

    include_kws = [str(kw) for kw in (cfg.get("include_keywords") or []) if kw]
    explicit_disc_wanted = any(
        kw.lower() in ("bdmv", "iso", "原盘", "蓝光原盘") for kw in include_kws
    )
    if not explicit_disc_wanted and _DISC_IMAGE_RE.search(title or ""):
        return False, -100, ["跳过蓝光原盘镜像（BDMV/ISO）"]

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

    # Two-tier subgroup preference (preferred >> fallback)
    pref_groups = [str(g).strip() for g in (cfg.get("preferred_subgroups") or []) if str(g).strip()]
    fb_groups = [str(g).strip() for g in (cfg.get("fallback_subgroups") or []) if str(g).strip()]
    if (pref_groups or fb_groups or locked_subgroup) and parsed.subgroup:
        tier, matched_grp, rank_idx = match_subgroup_tier(
            parsed.subgroup, cfg, locked_subgroup=locked_subgroup
        )
        if tier == "preferred":
            bonus = max(80 - rank_idx * 8, 40)
            score += bonus
            reasons.append(f"首选字幕组 +{bonus} ({matched_grp})")
        elif tier == "fallback" and fb_groups:
            bonus = max(25 - rank_idx * 4, 8)
            score += bonus
            reasons.append(f"备选字幕组 +{bonus} ({matched_grp})")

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
    if parsed.version > 1:
        v_bonus = min((parsed.version - 1) * 12, 36)
        score += v_bonus
        reasons.append(f"修正版 v{parsed.version} +{v_bonus}")

    return True, score, reasons


def _keyword_group_matches(expr: str, lower_title: str) -> bool:
    """Match a keyword expression supporting '|' OR alternatives (e.g. '简|繁|CHS|CHT')."""
    parts = [p.strip().lower() for p in str(expr).split("|") if p.strip()]
    if not parts:
        return True
    return any(p in lower_title for p in parts)


def _passes_keyword_filters(
    lower_title: str,
    include_keywords: list[str] | None,
    exclude_keywords: list[str] | None,
    *,
    parsed_resolution: str = "",
) -> tuple[bool, str]:
    for kw in exclude_keywords or []:
        kw_str = str(kw).strip()
        if not kw_str:
            continue
        if _keyword_group_matches(kw_str, lower_title):
            return False, f"命中排除关键词: {kw_str}"
        res_target = _RESOLUTION_EXCLUDE_MAP.get(kw_str.lower())
        if res_target and parsed_resolution and parsed_resolution.lower() == res_target:
            return False, f"命中排除分辨率: {kw_str} ({parsed_resolution})"

    inc_list = [str(kw).strip() for kw in (include_keywords or []) if str(kw).strip()]
    if inc_list:
        if any("|" in kw for kw in inc_list):
            # When '|' OR syntax is used, each comma-separated entry is an AND group
            for grp in inc_list:
                if not _keyword_group_matches(grp, lower_title):
                    return False, f"未命中必须关键词组: {grp}"
        else:
            # Plain list without '|' -> any keyword matching passes (consistent with evaluate_release)
            if not any(kw.lower() in lower_title for kw in inc_list):
                return False, f"未命中必须关键词: {inc_list}"
    return True, ""


def match_bd_release(
    title: str,
    parsed: ParsedRelease,
    rule: dict[str, Any],
    *,
    current_bd_rank: int | None = None,
    media_type: str = "tv",
    total_episodes: int = 0,
) -> tuple[bool, int, str, int, list[str]]:
    """Evaluate a release as a full-season Blu-ray batch upgrade candidate.

    Returns `(passed, cand_rank, matched_subgroup, score, reasons)`.
    - `cand_rank`: 0 = top preferred BD group, 1..N = lower preferred groups, 999 = any fallback BD.
    - Strictly rejects partial volumes (e.g. Vol.1 / 01-03 of a 12-ep season) — full-season only!
    - Strictly requires `cand_rank < current_bd_rank` when `current_bd_rank is not None`
      to support multi-rank BD upgrades without oscillation.
    """
    lower_title = (title or "").lower()
    reasons: list[str] = []

    if parsed.source != "BDRip":
        return False, 999, "", -100, ["非 BD 片源"]

    inc_kws_bd = [str(kw).strip().lower() for kw in (rule.get("include_keywords") or []) if str(kw).strip()]
    if not any(kw in ("bdmv", "iso", "原盘", "蓝光原盘") for kw in inc_kws_bd):
        if _DISC_IMAGE_RE.search(title or ""):
            return False, 999, "", -100, ["跳过蓝光原盘镜像（BDMV/ISO）"]

    is_movie_or_single = media_type == "movie" or total_episodes == 1
    if not is_movie_or_single:
        # Treat classic BDRip/BDMV releases without any single-episode number or single-volume tag
        # (e.g. "[VCB-Studio] Ping Pong 10-bit 1080p HEVC BDRip") as full-season BD batches too.
        implicit_full_bd = (
            not parsed.is_batch
            and parsed.episode is None
            and not parsed.is_special
            and not _SINGLE_VOL_RE.search(title)
        )
        if not parsed.is_batch and not implicit_full_bd:
            return False, 999, "", -100, ["非全集 BD 合集（跳过单集）"]
        # Reject single-volume BD releases unless full range/complete is explicitly indicated
        if _SINGLE_VOL_RE.search(title) and not _FULL_BATCH_RE.search(title):
            if parsed.episode_range is None:
                return False, 999, "", -100, ["疑似单卷 BD（跳过分卷）"]
        if parsed.episode_range is not None and total_episodes >= 4:
            start_ep, end_ep = parsed.episode_range
            covered = end_ep - start_ep + 1
            min_required = max(total_episodes - 1, int(total_episodes * 0.8))
            if covered < min_required:
                return (
                    False,
                    999,
                    "",
                    -100,
                    [f"分卷/残缺合集 ({start_ep}-{end_ep}，共 {covered}/{total_episodes} 集)"],
                )

    kw_ok, kw_reason = _passes_keyword_filters(
        lower_title,
        rule.get("include_keywords"),
        rule.get("exclude_keywords"),
        parsed_resolution=parsed.resolution,
    )
    if not kw_ok:
        return False, 999, "", -80, [kw_reason]

    # Match ordered BD preferred subgroups (check parsed.subgroup first, then full title for joint groups)
    pref_groups = [str(g).strip() for g in (rule.get("preferred_subgroups") or []) if str(g).strip()]
    allow_any = bool(rule.get("allow_any_fallback", False))
    sub_lower = (parsed.subgroup or "").strip().lower()

    cand_rank: int | None = None
    matched_subgroup = ""
    for idx, grp in enumerate(pref_groups):
        if subgroup_matches_configured(parsed.subgroup, grp, full_title=title):
            cand_rank = idx
            matched_subgroup = grp
            reasons.append(f"BD 顺位 #{idx + 1} ({grp})")
            break

    if cand_rank is None:
        if allow_any or not pref_groups:
            cand_rank = 999
            matched_subgroup = canonicalize_subgroup(parsed.subgroup) or "BD"
            reasons.append(f"BD 兜底组 ({matched_subgroup})")
        else:
            return False, 999, "", -60, ["未命中设定的 BD 发布组"]

    if current_bd_rank is not None and cand_rank >= current_bd_rank:
        return (
            False,
            cand_rank,
            matched_subgroup,
            -40,
            [f"当前 BD 顺位 #{current_bd_rank + 1} 已不低于候选顺位 #{cand_rank + 1}"],
        )

    # Tie-breaker score within the same rank
    score = 100
    pref_res = [str(r).lower() for r in (rule.get("preferred_resolutions") or ["1080p", "2160p"])]
    if parsed.resolution and parsed.resolution.lower() in pref_res:
        r_idx = pref_res.index(parsed.resolution.lower())
        bonus = max(30 - r_idx * 8, 5)
        score += bonus
        reasons.append(f"分辨率 {parsed.resolution} +{bonus}")
    if parsed.codec == "HEVC":
        score += 8
    if parsed.bit_depth == "10bit":
        score += 5
    if "CHS" in parsed.languages or "Bilingual" in parsed.languages:
        score += 10
    if "Softsub" in parsed.languages:
        score += 5

    return True, cand_rank, matched_subgroup, score, reasons
