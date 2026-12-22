from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.catalog import EpisodeStatus, SeenRelease, Series, SeriesEpisode
from app.models.task import DownloadTask, TaskStatus
from app.schemas.task import CreateOfflineTaskRequest
from app.services.indexers.base import ReleaseItem
from app.services.indexers.manager import IndexerManager
from app.services.indexers.providers import MikanIndexer
from app.services.ingest.orchestrator import TaskOrchestrator
from app.services.parser.anime_parser import (
    evaluate_release,
    match_subgroup_tier,
    parse_anime_title,
)
from app.services.parser.subgroups import subgroup_matches_configured

logger = logging.getLogger(__name__)

_NORM_TITLE_RE = re.compile(r"[\s!！?？:：·・,，.。'\"「」『』【】\[\]()（）\-_/]+")
_TRAILING_PUNCT_RE = re.compile(r"[!！?？。…\s]+$")
_SEASON_SUFFIX_RE = re.compile(
    r"\s*(?:第[一二三四五六七八九十\d]+[季期部]|第\d+部分|Season\s*\d+|S\d+|Part\s*\d+|2nd\s+Season|3rd\s+Season|\d+th\s+Season)\s*$",
    re.IGNORECASE,
)


def _norm_match_text(s: str) -> str:
    return _NORM_TITLE_RE.sub("", s.lower())


def _build_search_queries(series: Series) -> list[str]:
    raw_kws = [k.strip() for k in (series.search_keywords or []) if k and k.strip()]
    if not raw_kws:
        raw_kws = [k.strip() for k in (series.title, series.original_title) if k and k.strip()]
    queries: list[str] = []
    seen: set[str] = set()

    def _add(q: str) -> None:
        cleaned = _TRAILING_PUNCT_RE.sub("", q).strip()
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            queries.append(cleaned)

    for kw in raw_kws[:3]:
        _add(kw)
    # Add season-stripped fallback for multi-season anime (e.g. "药屋少女的呢喃 第三季" -> "药屋少女的呢喃")
    for kw in raw_kws[:2]:
        stripped = _SEASON_SUFFIX_RE.sub("", _TRAILING_PUNCT_RE.sub("", kw)).strip()
        if stripped and len(stripped) >= 2:
            _add(stripped)
    return queries[:4]


_SINGLE_ASCII_WORD_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_ASCII_WORD_RE = re.compile(r"[A-Za-z0-9]+")
_LEADING_GROUP_TAG_RE = re.compile(r"^(?:\s*[\[\(【][^\]\)】]{1,48}[\]\)】])+")
_TECH_OR_EP_STOP_WORDS = {
    "bd", "bdrip", "bdbox", "blu", "ray", "bluray", "web", "webrip", "webdl",
    "dvd", "dvdrip", "1080p", "720p", "2160p", "4k", "hevc", "x265", "x264",
    "10bit", "ma10p", "hi10p", "aac", "flac", "chs", "cht", "gb", "big5",
    "srt", "ass", "mkv", "mp4", "fin", "end", "complete", "season", "s01",
    "s02", "s03", "s1", "s2", "s3", "ova", "oad", "sp", "tv", "v2", "v3",
}


def _extract_release_title_segments(title: str) -> list[str]:
    """Split a release title into candidate work-title segments (excluding subgroup/tech tags)."""
    raw = (title or "").strip()
    if not raw:
        return []
    # Strip the leading [Subgroup] tag if followed by more content
    no_head = re.sub(r"^\s*[\[\(【][^\]\)】]{1,48}[\]\)】]\s*", "", raw, count=1)
    work = no_head if no_head else raw
    parts = re.split(r"[\[\]【】\(\)/|]|(?:\s+-\s+)", work)
    segments: list[str] = []
    for part in parts:
        cleaned = part.strip(" -_.·:：~")
        if not cleaned:
            continue
        # Strip trailing episode numbers / season suffixes for comparison
        cleaned = re.sub(r"(?i)\s+(?:ep?\s*)?\d{1,3}(?:\s*[-~]\s*\d{1,3})?(?:v\d)?$", "", cleaned).strip()
        if cleaned:
            segments.append(cleaned)
    return segments or [raw]


def _matches_single_ascii_keyword(title: str, kw: str) -> bool:
    """Strict word-boundary + title-dominance matcher for single ASCII word titles
    (e.g. `BREAKERS`, `AIR`, `K`) so unrelated titles like `PERSONA5 the Animation -THE DAY BREAKERS-`
    or `Fairy Tail` are never falsely matched."""
    kw_lower = kw.lower()
    boundary_re = re.compile(rf"(?<![a-z0-9]){re.escape(kw_lower)}(?![a-z0-9])", re.IGNORECASE)
    if not boundary_re.search(title):
        return False

    kw_words = {w.lower() for w in _ASCII_WORD_RE.findall(kw_lower)}
    kw_len = sum(len(w) for w in kw_words)

    for seg in _extract_release_title_segments(title):
        m = boundary_re.search(seg)
        if not m:
            continue
        seg_words = [
            w.lower()
            for w in _ASCII_WORD_RE.findall(seg)
            if w.lower() not in _TECH_OR_EP_STOP_WORDS and not w.isdigit()
        ]
        if not seg_words:
            continue
        extra_words = [w for w in seg_words if w not in kw_words]
        # Ultra-short ASCII title (<= 3 chars like "K", "AIR", "ONE"): must match the title segment cleanly
        if kw_len <= 3:
            if not extra_words:
                return True
            continue
        # If kw only appears after an inline `-` / `:` subtitle marker with another ASCII title before it
        # (e.g. "PERSONA5 the Animation -THE DAY BREAKERS-"), reject unless it dominates the segment
        prefix = seg[: m.start()]
        prefix_words = [
            w.lower()
            for w in _ASCII_WORD_RE.findall(prefix)
            if w.lower() not in _TECH_OR_EP_STOP_WORDS and not w.isdigit()
        ]
        if any(sep in prefix for sep in ("-", ":", "：", "~")) and len(prefix_words) >= 2:
            continue
        total_ascii_len = sum(len(w) for w in seg_words)
        ratio = kw_len / max(1, total_ascii_len)
        if len(extra_words) >= 3 and ratio < 0.35:
            continue
        return True
    return False


def _release_matches_series_keywords(title: str, series: Series) -> bool:
    lower_title = title.lower()
    norm_title = _norm_match_text(title)
    keywords = [k.strip() for k in (series.search_keywords or []) if k and k.strip()]
    if not keywords:
        keywords = [k for k in (series.title, series.original_title) if k]
    for kw in keywords:
        if _SINGLE_ASCII_WORD_RE.fullmatch(kw):
            if _matches_single_ascii_keyword(title, kw):
                return True
            continue
        if kw.lower() in lower_title:
            return True
        norm_kw = _norm_match_text(kw)
        if len(norm_kw) >= 2 and norm_kw in norm_title:
            return True
    return False


@dataclass(slots=True)
class _ScoredCandidate:
    item: ReleaseItem
    tier: str  # "preferred" | "fallback" | "fallback_any"
    subgroup: str
    rank_idx: int
    score: int
    version: int = 1


@dataclass(slots=True)
class _SelectedWinner:
    ep_key: int | str
    cand: _ScoredCandidate
    is_upgrade: bool
    replaces_file_paths: list[str]
    upgrade_kind: str = ""  # "" | "subgroup" | "version"
    replaces_qb_hashes: list[str] | None = None


def _tier_weight(tier: str) -> int:
    """Priority order: preferred (3) > configured fallback (2) > any fallback (1)."""
    if tier == "preferred":
        return 3
    if tier == "fallback":
        return 2
    if tier == "fallback_any":
        return 1
    return 0


def _stored_tier(tier: str) -> str:
    """Normalize runtime tier for DB persistence ('fallback_any' -> 'fallback')."""
    return "preferred" if tier == "preferred" else "fallback"


def _is_better_candidate(a: _ScoredCandidate, b: _ScoredCandidate | None) -> bool:
    """Preferred > configured fallback > any fallback.
    Within the same subgroup (or both preferred), higher revision version (v2 > v1) ALWAYS wins;
    otherwise higher score wins (with version as tie-breaker)."""
    if b is None:
        return True
    tier_a = _tier_weight(a.tier)
    tier_b = _tier_weight(b.tier)
    if tier_a != tier_b:
        return tier_a > tier_b
    same_group = (
        (a.tier == "preferred" and b.tier == "preferred")
        or (
            bool(a.subgroup)
            and bool(b.subgroup)
            and subgroup_matches_configured(a.subgroup, b.subgroup)
        )
    )
    if same_group and a.version != b.version:
        return a.version > b.version
    if a.score != b.score:
        return a.score > b.score
    return a.version > b.version


class AutoRssPoller:
    """Monitors RSS feeds and performs active missing-episode searches with two-tier
    subgroup rules (locked first-priority preferred subgroup + multi-source fallback
    subgroups + automatic fallback->preferred upgrade replacement)."""

    def __init__(
        self,
        indexer_manager: IndexerManager,
        orchestrator: TaskOrchestrator,
        bd_scanner: Any | None = None,
    ) -> None:
        self.indexer_manager = indexer_manager
        self.orchestrator = orchestrator
        self.bd_scanner = bd_scanner

    async def _load_series_episode_state(
        self,
        session: AsyncSession,
        series: Series,
        *,
        aired_only: bool,
    ) -> tuple[dict[int, SeriesEpisode], set[int], dict[int, SeriesEpisode], bool]:
        """Return (ep_map, missing_ep_nums, upgradeable_eps, has_ep_records).

        - `missing_ep_nums`: main episodes in `missing` state (filtered to aired if `aired_only=True`).
        - `upgradeable_eps`: main episodes already `available` or `grabbed` from a non-preferred
          (fallback) subgroup, eligible to be replaced when a locked `preferred` release arrives.
        """
        today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        all_main_eps = list(
            (
                await session.execute(
                    select(SeriesEpisode).where(
                        SeriesEpisode.series_id == series.id,
                        SeriesEpisode.ep_type == 0,
                    )
                )
            )
            .scalars()
            .all()
        )
        if not all_main_eps:
            return {}, set(), {}, False

        ep_map: dict[int, SeriesEpisode] = {}
        missing_eps: set[int] = set()
        upgradeable_eps: dict[int, SeriesEpisode] = {}
        current_locked = (series.locked_subgroup or "").strip()
        has_pref_configured = bool(
            (series.filter_rules or {}).get("preferred_subgroups") or current_locked
        )

        for ep in all_main_eps:
            ep_map[ep.ep_number] = ep
            if ep.status == EpisodeStatus.MISSING:
                if aired_only and ep.air_date and len(ep.air_date) >= 10 and ep.air_date[:10] > today_iso:
                    continue
                missing_eps.add(ep.ep_number)
            elif (
                has_pref_configured
                and ep.status in (EpisodeStatus.AVAILABLE, EpisodeStatus.GRABBED)
                and ep.source_tier != "bd"
                and (
                    ep.subgroup_tier != "preferred"
                    or (
                        current_locked
                        and ep.subgroup
                        and not subgroup_matches_configured(ep.subgroup, current_locked)
                    )
                )
            ):
                upgradeable_eps[ep.ep_number] = ep

        return ep_map, missing_eps, upgradeable_eps, True

    def _select_winners(
        self,
        series: Series,
        candidates: list[ReleaseItem],
        *,
        missing_eps: set[int],
        upgradeable_eps: dict[int, SeriesEpisode],
        has_ep_records: bool,
        seen_guids: set[str],
        seen_hashes: set[str],
        existing_eps: dict[int, SeriesEpisode] | None = None,
    ) -> tuple[list[_SelectedWinner], str, int]:
        """Evaluate candidates with preferred-source locking, fallback->preferred upgrades,
        and v2/v3 revision upgrades.

        Returns `(winners, newly_locked_subgroup, checked_count)`.
        """
        if series.subscribe_mode == "bd_only":
            return [], "", 0
        checked_count = 0
        initial_pool: list[_ScoredCandidate] = []
        current_locked = (series.locked_subgroup or "").strip()

        for raw_item in candidates:
            checked_count += 1
            if raw_item.guid in seen_guids:
                continue
            if raw_item.info_hash and raw_item.info_hash in seen_hashes:
                continue

            parsed = parse_anime_title(raw_item.title)
            accepted, score, reasons = evaluate_release(
                raw_item.title,
                parsed,
                series.filter_rules,
                size_bytes=raw_item.size_bytes,
                locked_subgroup=current_locked,
            )
            if not accepted:
                continue

            tier, matched_grp, rank_idx = match_subgroup_tier(
                parsed.subgroup,
                series.filter_rules,
                locked_subgroup=current_locked,
            )
            if tier == "rejected":
                continue

            raw_item.parsed = parsed
            raw_item.score = score
            raw_item.match_reasons = reasons
            initial_pool.append(
                _ScoredCandidate(
                    item=raw_item,
                    tier=tier,
                    subgroup=matched_grp or parsed.subgroup,
                    rank_idx=rank_idx,
                    score=score,
                    version=max(1, int(parsed.version or 1)),
                )
            )

        # Lock preferred subgroup on first search to the highest-priority preferred subgroup found!
        newly_locked = ""
        effective_locked = current_locked
        if not effective_locked:
            pref_found = [c for c in initial_pool if c.tier == "preferred"]
            if pref_found:
                # Lowest rank_idx = highest priority in `preferred_subgroups`
                best_pref = min(pref_found, key=lambda c: (c.rank_idx, -c.score))
                effective_locked = best_pref.subgroup
                newly_locked = effective_locked

        # Re-classify pool against effective_locked so preferred source is strictly uniform
        pool: list[_ScoredCandidate] = []
        for cand in initial_pool:
            if newly_locked:
                tier, matched_grp, rank_idx = match_subgroup_tier(
                    cand.item.parsed.subgroup if cand.item.parsed else "",
                    series.filter_rules,
                    locked_subgroup=effective_locked,
                )
                if tier == "rejected":
                    continue
                cand = _ScoredCandidate(
                    item=cand.item,
                    tier=tier,
                    subgroup=matched_grp or (cand.item.parsed.subgroup if cand.item.parsed else ""),
                    rank_idx=rank_idx,
                    score=cand.score,
                    version=cand.version,
                )
            pool.append(cand)

        def _can_revision_upgrade(cand: _ScoredCandidate, existing_ep: SeriesEpisode | None) -> bool:
            if existing_ep is None:
                return False
            if existing_ep.status not in (EpisodeStatus.AVAILABLE, EpisodeStatus.GRABBED):
                return False
            if existing_ep.source_tier == "bd":
                return False
            cur_ver = max(1, int(getattr(existing_ep, "release_version", 1) or 1))
            if cand.version <= cur_ver:
                return False
            # Never downgrade from preferred to a fallback group just for v2
            if existing_ep.subgroup_tier == "preferred":
                return cand.tier == "preferred"
            # For fallback episodes, allow preferred OR same fallback subgroup v2
            if cand.tier == "preferred":
                return True
            if existing_ep.subgroup and cand.subgroup:
                return subgroup_matches_configured(cand.subgroup, existing_ep.subgroup)
            return False

        # tuple: (cand, is_upgrade, upgrade_kind, replaces_file_paths, replaces_qb_hashes)
        best_single: dict[int, tuple[_ScoredCandidate, bool, str, list[str], list[str]]] = {}
        best_batch: tuple[_ScoredCandidate, bool, str, list[str], list[str]] | None = None
        best_movie: tuple[_ScoredCandidate, bool, str, list[str], list[str]] | None = None
        ep_lookup = existing_eps or {}

        for cand in pool:
            parsed = cand.item.parsed
            if parsed is None:
                continue

            if parsed.is_batch:
                can_fill_missing = bool(missing_eps) or (not has_ep_records and series.total_episodes == 0)
                can_upgrade_batch = cand.tier == "preferred" and bool(upgradeable_eps)
                if not can_fill_missing and not can_upgrade_batch:
                    continue
                is_upg = can_upgrade_batch
                replaces: list[str] = []
                rep_qb: list[str] = []
                if is_upg:
                    rng = parsed.episode_range
                    for ep_n, old_ep in upgradeable_eps.items():
                        if rng is None or (rng[0] <= ep_n <= rng[1]):
                            if old_ep.file_path:
                                replaces.append(old_ep.file_path)
                            if old_ep.qb_info_hash:
                                rep_qb.append(old_ep.qb_info_hash)
                if best_batch is None or _is_better_candidate(cand, best_batch[0]):
                    best_batch = (cand, is_upg, "subgroup" if is_upg else "", replaces, rep_qb)
            elif parsed.episode is not None:
                ep_num = parsed.episode
                is_missing = (ep_num in missing_eps) or (not has_ep_records)
                old_upg_ep = upgradeable_eps.get(ep_num)
                existing_ep = ep_lookup.get(ep_num)
                is_subgroup_upgrade = (not is_missing) and (old_upg_ep is not None) and (cand.tier == "preferred")
                is_version_upgrade = (
                    (not is_missing)
                    and (not is_subgroup_upgrade)
                    and _can_revision_upgrade(cand, existing_ep)
                )
                is_upgrade = is_subgroup_upgrade or is_version_upgrade
                if not is_missing and not is_upgrade:
                    continue
                target_old = old_upg_ep if is_subgroup_upgrade else (existing_ep if is_version_upgrade else None)
                upg_kind = "subgroup" if is_subgroup_upgrade else ("version" if is_version_upgrade else "")
                replaces = [target_old.file_path] if (target_old and target_old.file_path) else []
                rep_qb = [target_old.qb_info_hash] if (target_old and target_old.qb_info_hash) else []
                prev = best_single.get(ep_num)
                if prev is None or _is_better_candidate(cand, prev[0]):
                    best_single[ep_num] = (cand, is_upgrade, upg_kind, replaces, rep_qb)
            elif series.media_type == "movie":
                is_missing = bool(missing_eps) or (not has_ep_records)
                old_upg_ep = upgradeable_eps.get(1)
                existing_ep = ep_lookup.get(1)
                is_subgroup_upgrade = (not is_missing) and (old_upg_ep is not None) and (cand.tier == "preferred")
                is_version_upgrade = (
                    (not is_missing)
                    and (not is_subgroup_upgrade)
                    and _can_revision_upgrade(cand, existing_ep)
                )
                is_upgrade = is_subgroup_upgrade or is_version_upgrade
                if not is_missing and not is_upgrade:
                    continue
                target_old = old_upg_ep if is_subgroup_upgrade else (existing_ep if is_version_upgrade else None)
                upg_kind = "subgroup" if is_subgroup_upgrade else ("version" if is_version_upgrade else "")
                replaces = [target_old.file_path] if (target_old and target_old.file_path) else []
                rep_qb = [target_old.qb_info_hash] if (target_old and target_old.qb_info_hash) else []
                if best_movie is None or _is_better_candidate(cand, best_movie[0]):
                    best_movie = (cand, is_upgrade, upg_kind, replaces, rep_qb)

        winners: list[_SelectedWinner] = []
        prefer_batch = bool((series.filter_rules or {}).get("prefer_batch", False))
        uncovered_missing = missing_eps - set(best_single.keys()) if has_ep_records else set()

        prefer_batch_ok = False
        if prefer_batch and best_batch is not None:
            b_cand_pb, b_upg_pb, _, _, _ = best_batch
            target_needed = missing_eps | (set(upgradeable_eps.keys()) if b_upg_pb else set())
            if not has_ep_records:
                covered_count = 2
            else:
                rng_pb = b_cand_pb.item.parsed.episode_range if b_cand_pb.item.parsed else None
                if rng_pb is not None:
                    covered_count = sum(1 for e in target_needed if rng_pb[0] <= e <= rng_pb[1])
                else:
                    covered_count = len(target_needed)
            batch_tier_w = _tier_weight(b_cand_pb.tier)
            single_max_tier_w = max(
                (_tier_weight(v[0].tier) for v in best_single.values()),
                default=0,
            )
            prefer_batch_ok = covered_count >= 2 and batch_tier_w >= single_max_tier_w

        use_batch = best_batch is not None and (
            prefer_batch_ok
            or len(uncovered_missing) >= 2
            or (
                not best_single
                and (
                    len(missing_eps) >= 2
                    or not has_ep_records
                    or (best_batch[1] and len(upgradeable_eps) >= 2)
                )
            )
        )
        if use_batch and best_batch is not None:
            b_cand, b_upg, b_kind, b_replaces, b_qb = best_batch
            winners.append(
                _SelectedWinner(
                    ep_key="batch",
                    cand=b_cand,
                    is_upgrade=b_upg,
                    replaces_file_paths=b_replaces,
                    upgrade_kind=b_kind,
                    replaces_qb_hashes=b_qb,
                )
            )
            rng = b_cand.item.parsed.episode_range if b_cand.item.parsed else None
            if rng is not None:
                for ep_num in sorted(best_single.keys()):
                    if rng[0] <= ep_num <= rng[1]:
                        continue
                    s_cand, s_upg, s_kind, s_rep, s_qb = best_single[ep_num]
                    winners.append(
                        _SelectedWinner(
                            ep_key=ep_num,
                            cand=s_cand,
                            is_upgrade=s_upg,
                            replaces_file_paths=s_rep,
                            upgrade_kind=s_kind,
                            replaces_qb_hashes=s_qb,
                        )
                    )
        else:
            for ep_num in sorted(best_single.keys()):
                s_cand, s_upg, s_kind, s_rep, s_qb = best_single[ep_num]
                winners.append(
                    _SelectedWinner(
                        ep_key=ep_num,
                        cand=s_cand,
                        is_upgrade=s_upg,
                        replaces_file_paths=s_rep,
                        upgrade_kind=s_kind,
                        replaces_qb_hashes=s_qb,
                    )
                )
            if not winners and best_movie is not None:
                m_cand, m_upg, m_kind, m_rep, m_qb = best_movie
                winners.append(
                    _SelectedWinner(
                        ep_key="movie",
                        cand=m_cand,
                        is_upgrade=m_upg,
                        replaces_file_paths=m_rep,
                        upgrade_kind=m_kind,
                        replaces_qb_hashes=m_qb,
                    )
                )

        # Only persist lock if at least one preferred winner is actually chosen
        if newly_locked and not any(w.cand.tier == "preferred" for w in winners):
            newly_locked = ""

        return winners, newly_locked, checked_count

    async def _commit_winners(
        self,
        session: AsyncSession,
        series: Series,
        winners: list[_SelectedWinner],
        newly_locked_subgroup: str,
        *,
        dry_run: bool,
        seen_guids: set[str],
        seen_hashes: set[str],
        errors: dict[str, str],
    ) -> list[dict[str, Any]]:
        grabbed_summary: list[dict[str, Any]] = []
        series_id = series.id

        if newly_locked_subgroup and not dry_run and not series.locked_subgroup:
            series.locked_subgroup = newly_locked_subgroup
            if not series.mikan_subgroup_id and series.mikan_subgroups:
                for sg in series.mikan_subgroups:
                    sg_name = str(sg.get("name") or "").strip()
                    sg_id = str(sg.get("id") or "").strip()
                    if sg_id and sg_name and subgroup_matches_configured(sg_name, newly_locked_subgroup):
                        series.mikan_subgroup_id = sg_id
                        break

        for w in winners:
            winner = w.cand.item
            persisted_tier = _stored_tier(w.cand.tier)
            if dry_run:
                grabbed_summary.append(
                    {
                        "series_id": series.id,
                        "series_title": series.title,
                        "episode_key": w.ep_key,
                        "title": winner.title,
                        "indexer": winner.indexer_name,
                        "score": w.cand.score,
                        "subgroup": w.cand.subgroup,
                        "subgroup_tier": persisted_tier,
                        "version": w.cand.version,
                        "is_upgrade": w.is_upgrade,
                        "upgrade_kind": w.upgrade_kind,
                        "dry_run": True,
                    }
                )
                continue

            try:
                resolved_url = await self.indexer_manager.resolve_download_url(
                    download_url=winner.download_url,
                    magnet_url=winner.magnet_url,
                    torrent_url=winner.torrent_url,
                    info_hash=winner.info_hash,
                )
                req = CreateOfflineTaskRequest(
                    url=resolved_url,
                    downloader_type=series.downloader_type or "p115",  # type: ignore[arg-type]
                    source_title=winner.title,
                    series_id=series.id,
                    bangumi_id=series.bangumi_id,
                    tmdb_id=series.tmdb_id,
                    media_type=series.media_type,  # type: ignore[arg-type]
                    season=series.season,
                    target_dir=series.target_dir,
                    naming_preset_id=series.naming_preset_id,
                    transfer_mode=series.transfer_mode,  # type: ignore[arg-type]
                    conflict_policy="overwrite" if w.is_upgrade else "",
                    subgroup=w.cand.subgroup,
                    subgroup_tier=persisted_tier,  # type: ignore[arg-type]
                    release_version=w.cand.version,
                    is_upgrade=w.is_upgrade,
                    upgrade_kind=w.upgrade_kind,  # type: ignore[arg-type]
                    replaces_file_paths=w.replaces_file_paths,
                    replaces_qb_hashes=list(w.replaces_qb_hashes or []),
                    delete_old_qb_torrents=bool(w.is_upgrade and w.replaces_qb_hashes),
                )
                task = await self.orchestrator.create_and_submit(session, req)

                if task.status == TaskStatus.FAILED:
                    logger.warning(
                        "任务 %s 提交失败，不标记分集为已抓取也不写入去重记录: %s",
                        task.id,
                        task.error_message,
                    )
                    errors[f"series:{series_id}:ep:{w.ep_key}"] = (
                        task.error_message or "下载任务提交失败"
                    )
                    continue

                if isinstance(w.ep_key, int):
                    ep_row = (
                        await session.execute(
                            select(SeriesEpisode).where(
                                SeriesEpisode.series_id == series.id,
                                SeriesEpisode.season == series.season,
                                SeriesEpisode.ep_number == w.ep_key,
                                SeriesEpisode.ep_type == 0,
                            )
                        )
                    ).scalar_one_or_none()
                    if ep_row is not None:
                        if ep_row.status == EpisodeStatus.MISSING:
                            ep_row.status = EpisodeStatus.GRABBED
                            ep_row.subgroup = w.cand.subgroup
                            ep_row.subgroup_tier = persisted_tier
                            ep_row.release_version = max(1, w.cand.version)
                        elif w.is_upgrade and ep_row.status == EpisodeStatus.GRABBED:
                            ep_row.subgroup = w.cand.subgroup
                            ep_row.subgroup_tier = persisted_tier
                            ep_row.release_version = max(1, w.cand.version)
                elif w.ep_key == "batch":
                    rng = winner.parsed.episode_range if winner.parsed else None
                    batch_eps = list(
                        (
                            await session.execute(
                                select(SeriesEpisode).where(
                                    SeriesEpisode.series_id == series.id,
                                    SeriesEpisode.season == series.season,
                                    SeriesEpisode.ep_type == 0,
                                )
                            )
                        )
                        .scalars()
                        .all()
                    )
                    for ep_row in batch_eps:
                        if rng is not None and not (rng[0] <= ep_row.ep_number <= rng[1]):
                            continue
                        if ep_row.status == EpisodeStatus.MISSING:
                            ep_row.status = EpisodeStatus.GRABBED
                            ep_row.subgroup = w.cand.subgroup
                            ep_row.subgroup_tier = persisted_tier
                            ep_row.release_version = max(1, w.cand.version)
                        elif w.is_upgrade and ep_row.status == EpisodeStatus.GRABBED:
                            ep_row.subgroup = w.cand.subgroup
                            ep_row.subgroup_tier = persisted_tier
                            ep_row.release_version = max(1, w.cand.version)

                stmt = sqlite_insert(SeenRelease).values(
                    {
                        "guid": winner.guid,
                        "info_hash": task.info_hash or winner.info_hash,
                        "indexer_name": winner.indexer_name,
                        "title": winner.title,
                        "download_url": resolved_url,
                        "size_bytes": winner.size_bytes,
                        "series_id": series.id,
                        "task_id": task.id,
                        "grabbed": True,
                    }
                )
                stmt = stmt.on_conflict_do_update(
                    index_elements=[SeenRelease.guid],
                    set_={"task_id": task.id, "grabbed": True},
                )
                await session.execute(stmt)
                await session.commit()

                seen_guids.add(winner.guid)
                if task.info_hash:
                    seen_hashes.add(task.info_hash)

                grabbed_summary.append(
                    {
                        "series_id": series.id,
                        "series_title": series.title,
                        "episode_key": w.ep_key,
                        "title": winner.title,
                        "indexer": winner.indexer_name,
                        "score": w.cand.score,
                        "subgroup": w.cand.subgroup,
                        "subgroup_tier": persisted_tier,
                        "version": w.cand.version,
                        "is_upgrade": w.is_upgrade,
                        "upgrade_kind": w.upgrade_kind,
                        "task_id": task.id,
                        "task_status": str(task.status),
                    }
                )
            except Exception as exc:
                await session.rollback()
                logger.warning(
                    "Grab failed for series %s ep=%s: %s", series_id, w.ep_key, exc
                )
                errors[f"series:{series_id}:ep:{w.ep_key}"] = str(exc)

        return grabbed_summary

    async def poll_monitored_series(
        self,
        session: AsyncSession,
        *,
        channels: list[str] | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        monitored = list(
            (await session.execute(select(Series).where(Series.monitored.is_(True))))
            .scalars()
            .all()
        )
        if not monitored:
            return {"monitored_series": 0, "checked_releases": 0, "grabbed": [], "errors": {}}

        seen_rows = (
            await session.execute(select(SeenRelease.guid, SeenRelease.info_hash))
        ).all()
        seen_guids = {r[0] for r in seen_rows if r[0]}
        seen_hashes = {r[1] for r in seen_rows if r[1]}

        selected_channels = channels or ["mikan", "dmhy", "nyaa"]
        errors: dict[str, str] = {}
        global_items: list[ReleaseItem] = []

        # 1. Fetch global latest RSS feeds once per cycle (efficient, low QPS)
        for ch in selected_channels:
            if ch not in self.indexer_manager.builtin:
                continue
            try:
                provider = self.indexer_manager.builtin[ch]
                fetched = await provider.fetch_latest(limit=50)
                global_items.extend(fetched)
            except Exception as exc:
                logger.warning("Auto-RSS latest fetch failed for %s: %s", ch, exc)
                errors[ch] = str(exc)

        if global_items:
            self.indexer_manager.record_subgroups_from_items(global_items)
            try:
                await self.indexer_manager.flush_discovered_subgroups(session)
            except Exception as exc:
                logger.debug("Subgroup flush skipped: %s", exc)

        grabbed_summary: list[dict[str, Any]] = []
        checked_count = 0

        # 2. Match candidates per monitored series (handles both missing & fallback->preferred upgrade)
        for s in monitored:
            if s.subscribe_mode == "bd_only":
                continue
            if s.subscribe_mode == "bd_prefer" and s.bd_upgrade_rule_id is not None:
                # Hold off WEB RSS grabs until the first BD scan has run or while a BD task is in progress
                if s.bd_status == "searching" and s.bd_last_checked_at is None:
                    continue
                active_bd = (
                    await session.execute(
                        select(DownloadTask.id).where(
                            DownloadTask.series_id == s.id,
                            DownloadTask.upgrade_kind == "bd",
                            DownloadTask.status.in_(
                                [
                                    "pending",
                                    "submitted",
                                    "downloading",
                                    "cloud_completed",
                                    "waiting_mount",
                                    "ingesting",
                                ]
                            ),
                        )
                    )
                ).scalar_one_or_none()
                if active_bd is not None:
                    continue

            ep_map, missing_eps, upgradeable_eps, has_ep_records = await self._load_series_episode_state(
                session, s, aired_only=False
            )
            candidates: list[ReleaseItem] = []
            if s.mikan_bangumi_id:
                # Series is bound to Mikan's dedicated Bangumi RSS: use Mikan-only feed
                # (with locked subgroup_id if set) for zero-mismatch airing updates.
                try:
                    mikan = self.indexer_manager.builtin.get("mikan")
                    if isinstance(mikan, MikanIndexer):
                        candidates.extend(
                            await mikan.fetch_bangumi(
                                s.mikan_bangumi_id,
                                subgroup_id=(s.mikan_subgroup_id or ""),
                                limit=50,
                            )
                        )
                except Exception as exc:
                    errors[f"mikan:{s.mikan_bangumi_id}"] = str(exc)
            else:
                for item in global_items:
                    if _release_matches_series_keywords(item.title, s):
                        candidates.append(item)

            if not candidates:
                continue

            winners, newly_locked, checked = self._select_winners(
                s,
                candidates,
                missing_eps=missing_eps,
                upgradeable_eps=upgradeable_eps,
                has_ep_records=has_ep_records,
                seen_guids=seen_guids,
                seen_hashes=seen_hashes,
                existing_eps=ep_map,
            )
            checked_count += checked
            if not winners:
                continue

            grabbed = await self._commit_winners(
                session,
                s,
                winners,
                newly_locked,
                dry_run=dry_run,
                seen_guids=seen_guids,
                seen_hashes=seen_hashes,
                errors=errors,
            )
            grabbed_summary.extend(grabbed)

        return {
            "monitored_series": len(monitored),
            "checked_releases": checked_count,
            "grabbed": grabbed_summary,
            "errors": errors,
        }

    async def search_missing_for_series(
        self,
        session: AsyncSession,
        series: Series,
        *,
        channels: list[str] | None = None,
        dry_run: bool = False,
        seen_guids: set[str] | None = None,
        seen_hashes: set[str] | None = None,
        check_revisions: bool = False,
        skip_bd_prefer: bool = False,
    ) -> dict[str, Any]:
        """Actively query indexers by keyword for a single series to find and grab
        all aired missing episodes, upgrade fallback episodes to the locked preferred subgroup,
        and upgrade v1 episodes when v2/v3 revisions are published."""
        if series.subscribe_mode == "bd_only":
            return {
                "series_id": series.id,
                "series_title": series.title,
                "aired_missing_count": 0,
                "upgradeable_count": 0,
                "locked_subgroup": series.locked_subgroup,
                "searched_queries": [],
                "checked_releases": 0,
                "grabbed": [],
                "errors": {},
                "skipped_reason": "该作品设为「老番仅等 BD 全集」，已跳过 WEB 单集搜索（请使用 BD 洗版搜索）",
            }
        today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        ep_map, aired_missing, upgradeable_eps, has_ep_records = await self._load_series_episode_state(
            session, series, aired_only=True
        )
        has_web_eps_for_rev = any(
            ep.status in (EpisodeStatus.AVAILABLE, EpisodeStatus.GRABBED) and ep.source_tier != "bd"
            for ep in ep_map.values()
        )

        if has_ep_records and not aired_missing and not upgradeable_eps and not (check_revisions and has_web_eps_for_rev):
            return {
                "series_id": series.id,
                "series_title": series.title,
                "aired_missing_count": 0,
                "upgradeable_count": 0,
                "locked_subgroup": series.locked_subgroup,
                "searched_queries": [],
                "checked_releases": 0,
                "grabbed": [],
                "errors": {},
                "skipped_reason": "无已播出的缺失剧集或待洗版备选剧集",
            }
        if (
            not has_ep_records
            and series.air_date
            and len(series.air_date) >= 10
            and series.air_date[:10] > today_iso
        ):
            return {
                "series_id": series.id,
                "series_title": series.title,
                "aired_missing_count": 0,
                "upgradeable_count": 0,
                "locked_subgroup": series.locked_subgroup,
                "searched_queries": [],
                "checked_releases": 0,
                "grabbed": [],
                "errors": {},
                "skipped_reason": f"尚未开播 ({series.air_date})",
            }

        # `bd_prefer` mode: for finished/old anime with a bound BD rule, try full-season BD batch FIRST.
        # Only fall back to WEB search if no qualifying BD batch is found.
        bd_fallback_reason = ""
        bd_result: dict[str, Any] | None = None
        if (
            not skip_bd_prefer
            and series.subscribe_mode == "bd_prefer"
            and self.bd_scanner is not None
            and series.bd_upgrade_rule_id is not None
            and series.bd_status != "completed"
            and (aired_missing or not has_ep_records or upgradeable_eps)
        ):
            from app.services.indexers.bd_scanner import is_series_finished_airing

            bd_eligible = (not has_ep_records) or is_series_finished_airing(
                series, list(ep_map.values())
            )
            if bd_eligible:
                bd_res = await self.bd_scanner.search_bd_for_series(
                    session, series, dry_run=dry_run, force=True
                )
                bd_result = bd_res
                if bd_res.get("status") == "in_progress":
                    return {
                        "series_id": series.id,
                        "series_title": series.title,
                        "aired_missing_count": len(aired_missing),
                        "upgradeable_count": len(upgradeable_eps),
                        "locked_subgroup": series.locked_subgroup,
                        "searched_queries": ["[BD 优先扫描]"],
                        "checked_releases": int(bd_res.get("candidates_checked") or 0),
                        "grabbed": [],
                        "errors": dict(bd_res.get("errors") or {}),
                        "skipped_reason": str(bd_res.get("reason") or "已有进行中的 BD 下载任务"),
                        "bd_result": bd_res,
                    }
                if bd_res.get("grabbed"):
                    bd_g = bd_res["grabbed"]
                    rank_val = bd_g.get("bd_subgroup_rank")
                    bd_grab_item: dict[str, Any] = {
                        "series_id": series.id,
                        "series_title": series.title,
                        "episode_key": "bd_batch",
                        "title": bd_g.get("title", ""),
                        "indexer": bd_g.get("indexer", ""),
                        "score": bd_g.get("score", 0),
                        "subgroup": bd_g.get("subgroup", ""),
                        "subgroup_tier": "preferred" if (rank_val is not None and int(rank_val) < 999) else "fallback",
                        "is_upgrade": True,
                        "upgrade_kind": "bd",
                        "dry_run": dry_run,
                    }
                    if not dry_run:
                        bd_grab_item["task_id"] = bd_g.get("task_id", "")
                        bd_grab_item["task_status"] = bd_g.get("task_status", "")
                    return {
                        "series_id": series.id,
                        "series_title": series.title,
                        "aired_missing_count": len(aired_missing),
                        "upgradeable_count": len(upgradeable_eps),
                        "locked_subgroup": series.locked_subgroup,
                        "searched_queries": ["[BD 优先命中]"],
                        "checked_releases": int(bd_res.get("candidates_checked") or 0),
                        "grabbed": [bd_grab_item],
                        "errors": dict(bd_res.get("errors") or {}),
                        "bd_preferred_hit": True,
                        "bd_result": bd_res,
                    }
                bd_fallback_reason = str(
                    bd_res.get("reason") or "未找到符合规则的 BD 全集，已自动回退搜索 WEB"
                )

        if seen_guids is None or seen_hashes is None:
            seen_rows = (
                await session.execute(select(SeenRelease.guid, SeenRelease.info_hash))
            ).all()
            seen_guids = {r[0] for r in seen_rows if r[0]}
            seen_hashes = {r[1] for r in seen_rows if r[1]}

        rule_channels = (
            series.filter_rules.get("channels")
            if isinstance(series.filter_rules, dict)
            else None
        )
        selected_channels = (
            channels
            or (rule_channels if isinstance(rule_channels, list) and rule_channels else None)
            or ["mikan", "dmhy", "nyaa"]
        )

        errors: dict[str, str] = {}
        candidates: list[ReleaseItem] = []
        searched_queries: list[str] = []

        if series.mikan_bangumi_id:
            try:
                mikan = self.indexer_manager.builtin.get("mikan")
                if isinstance(mikan, MikanIndexer):
                    sg_id = (series.mikan_subgroup_id or "").strip()
                    candidates.extend(
                        await mikan.fetch_bangumi(
                            series.mikan_bangumi_id,
                            subgroup_id=sg_id,
                            limit=100,
                        )
                    )
                    searched_queries.append(
                        f"mikan_id:{series.mikan_bangumi_id}"
                        + (f":sg={sg_id}" if sg_id else "")
                    )
            except Exception as exc:
                errors[f"mikan:{series.mikan_bangumi_id}"] = str(exc)

        queries = [] if series.mikan_bangumi_id else _build_search_queries(series)
        seen_cand_guids: set[str] = {c.guid for c in candidates if c.guid}
        target_eps = aired_missing | set(upgradeable_eps.keys())

        pref_groups_cfg = [
            str(g).strip()
            for g in ((series.filter_rules or {}).get("preferred_subgroups") or [])
            if str(g).strip()
        ]
        current_locked = (series.locked_subgroup or "").strip()
        has_pref_rules = bool(current_locked or pref_groups_cfg)
        prefer_batch = bool((series.filter_rules or {}).get("prefer_batch", False))

        def _inspect_coverage(
            items: list[ReleaseItem],
        ) -> tuple[set[int], set[int], str, bool, bool]:
            """Return (all_accepted_eps, preferred_eps_for_top_group, top_preferred_group_found,
            has_any_batch, has_preferred_batch)."""
            all_eps: set[int] = set()
            pref_eps_by_grp: dict[str, tuple[int, set[int]]] = {}
            has_any_batch = False
            has_pref_batch = False
            for c in items:
                p = parse_anime_title(c.title)
                if p.episode is None and not p.is_batch:
                    continue
                ok, _, _ = evaluate_release(
                    c.title,
                    p,
                    series.filter_rules,
                    size_bytes=c.size_bytes,
                    locked_subgroup=current_locked,
                )
                if not ok:
                    continue
                tier, grp, rank_idx = match_subgroup_tier(
                    p.subgroup, series.filter_rules, locked_subgroup=current_locked
                )
                if p.is_batch:
                    has_any_batch = True
                    if tier == "preferred":
                        has_pref_batch = True
                    continue
                if p.episode is None:
                    continue
                all_eps.add(p.episode)
                if tier == "preferred":
                    gkey = grp or p.subgroup
                    if gkey not in pref_eps_by_grp:
                        pref_eps_by_grp[gkey] = (rank_idx, set())
                    pref_eps_by_grp[gkey][1].add(p.episode)
            if pref_eps_by_grp:
                best_grp = min(pref_eps_by_grp.items(), key=lambda kv: kv[1][0])[0]
                return all_eps, pref_eps_by_grp[best_grp][1], best_grp, has_any_batch, has_pref_batch
            return all_eps, set(), "", has_any_batch, has_pref_batch

        async def _run_query(kw: str) -> None:
            res = await self.indexer_manager.search_all(
                kw, channels=selected_channels, limit_per_channel=100
            )
            searched_queries.append(kw)
            for ch_name, err_msg in (res.get("errors") or {}).items():
                errors[ch_name] = err_msg
            for item in res.get("items") or []:
                if item.guid and item.guid in seen_cand_guids:
                    continue
                if item.guid:
                    seen_cand_guids.add(item.guid)
                candidates.append(item)

        for idx, kw in enumerate(queries):
            if idx > 0 and candidates and target_eps:
                all_cov, pref_cov, _, has_any_b, has_pref_b = _inspect_coverage(candidates)
                need_batch = prefer_batch and len(target_eps) >= 2
                if has_pref_rules:
                    if target_eps.issubset(pref_cov) and (not need_batch or has_pref_b):
                        break
                elif target_eps.issubset(all_cov) and (not need_batch or has_any_b):
                    break
            await _run_query(kw)

        # Targeted preferred-subgroup follow-up search:
        # Popular anime often have 60-200+ torrents across many groups, pushing earlier episodes
        # (e.g. EP 01-05) of the preferred subgroup off the general RSS feed window.
        # Querying "<title> <preferred_subgroup>" retrieves the full episode list of that group!
        if has_pref_rules and queries and (target_eps or (check_revisions and current_locked)):
            _, pref_cov, top_pref_found, _, has_pref_b = _inspect_coverage(candidates)
            need_pref_batch = prefer_batch and len(target_eps) >= 2 and not has_pref_b
            if (not target_eps) or (not target_eps.issubset(pref_cov)) or need_pref_batch:
                primary_kw = queries[0]
                if current_locked:
                    targeted_groups = [current_locked]
                elif top_pref_found:
                    targeted_groups = [top_pref_found]
                else:
                    targeted_groups = pref_groups_cfg[:2]
                for grp in targeted_groups:
                    sub_q = f"{primary_kw} {grp}".strip()
                    if sub_q in searched_queries:
                        continue
                    await _run_query(sub_q)
                    _, pref_cov_after, found_after, _, has_pref_b_after = _inspect_coverage(candidates)
                    if (
                        (target_eps.issubset(pref_cov_after) and (not (prefer_batch and len(target_eps) >= 2) or has_pref_b_after))
                        or (not top_pref_found and found_after and not need_pref_batch)
                    ):
                        break

        # If `prefer_batch` is enabled for a multi-episode backfill and no batch has been seen yet,
        # run one lightweight `<title> 合集` query to surface buried season packs.
        if prefer_batch and queries and len(target_eps) >= 2:
            _, _, _, has_any_b, has_pref_b = _inspect_coverage(candidates)
            if not (has_pref_b if has_pref_rules else has_any_b):
                batch_q = f"{queries[0]} 合集".strip()
                if batch_q not in searched_queries:
                    await _run_query(batch_q)

        winners, newly_locked, checked_count = self._select_winners(
            series,
            candidates,
            missing_eps=aired_missing,
            upgradeable_eps=upgradeable_eps,
            has_ep_records=has_ep_records,
            seen_guids=seen_guids,
            seen_hashes=seen_hashes,
            existing_eps=ep_map,
        )
        grabbed_summary = await self._commit_winners(
            session,
            series,
            winners,
            newly_locked,
            dry_run=dry_run,
            seen_guids=seen_guids,
            seen_hashes=seen_hashes,
            errors=errors,
        )

        logger.info(
            "缺失集补全 [%s] (模式=%s, 合集优先=%s): queries=%s, 候选=%d, 新推送=%d%s",
            series.title,
            series.subscribe_mode,
            prefer_batch,
            searched_queries,
            checked_count,
            len(grabbed_summary),
            f" | {bd_fallback_reason}" if bd_fallback_reason else "",
        )
        out: dict[str, Any] = {
            "series_id": series.id,
            "series_title": series.title,
            "aired_missing_count": len(aired_missing),
            "upgradeable_count": len(upgradeable_eps),
            "locked_subgroup": series.locked_subgroup or newly_locked,
            "searched_queries": searched_queries,
            "checked_releases": checked_count,
            "grabbed": grabbed_summary,
            "errors": errors,
        }
        if bd_fallback_reason:
            out["bd_fallback_reason"] = bd_fallback_reason
        if bd_result is not None:
            out["bd_result"] = bd_result
        return out

    async def search_missing_all(
        self,
        session: AsyncSession,
        *,
        series_ids: list[int] | None = None,
        channels: list[str] | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        stmt = select(Series)
        if series_ids:
            stmt = stmt.where(Series.id.in_(series_ids))
        else:
            stmt = stmt.where(Series.monitored.is_(True))
        target_series = list(
            (await session.execute(stmt.order_by(Series.id.asc()))).scalars().all()
        )

        seen_rows = (
            await session.execute(select(SeenRelease.guid, SeenRelease.info_hash))
        ).all()
        seen_guids = {r[0] for r in seen_rows if r[0]}
        seen_hashes = {r[1] for r in seen_rows if r[1]}

        all_grabbed: list[dict[str, Any]] = []
        all_errors: dict[str, str] = {}
        series_results: list[dict[str, Any]] = []
        checked_series_count = 0
        searched_series_count = 0

        for idx, s in enumerate(target_series):
            checked_series_count += 1
            res = await self.search_missing_for_series(
                session,
                s,
                channels=channels,
                dry_run=dry_run,
                seen_guids=seen_guids,
                seen_hashes=seen_hashes,
            )
            series_results.append(res)
            if res["searched_queries"]:
                searched_series_count += 1
                if idx < len(target_series) - 1:
                    await asyncio.sleep(0.25)
            all_grabbed.extend(res["grabbed"])
            for k, v in (res.get("errors") or {}).items():
                all_errors[f"{s.title}:{k}"] = v

        return {
            "ok": True,
            "dry_run": dry_run,
            "total_series_checked": checked_series_count,
            "searched_series_count": searched_series_count,
            "total_grabbed": len(all_grabbed),
            "grabbed": all_grabbed,
            "series_results": series_results,
            "errors": all_errors,
        }
