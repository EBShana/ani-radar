from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pypinyin import Style, lazy_pinyin


@dataclass(frozen=True, slots=True)
class CanonicalSubgroup:
    name: str
    aliases: tuple[str, ...]
    category: str  # "web" | "bd" | "both"


# Curated common Chinese/international anime fansub & BD release groups with merged aliases.
BUILTIN_SUBGROUPS: tuple[CanonicalSubgroup, ...] = (
    # Both WEB & BD powerhouses
    CanonicalSubgroup("LoliHouse", ("Loli",), "both"),
    CanonicalSubgroup("喵萌奶茶屋", ("Nekomoe kissaten", "Nekomoe", "喵萌生产队"), "both"),
    CanonicalSubgroup("澄空学园", ("SumiSora", "澄空學園"), "both"),
    CanonicalSubgroup("千夏字幕组", ("Airota", "千夏字幕組"), "both"),
    CanonicalSubgroup("诸神字幕组", ("Kamigami", "諸神字幕組", "诸神"), "both"),
    CanonicalSubgroup("桜都字幕组", ("Sakurato", "樱都字幕组", "櫻都字幕組"), "both"),
    CanonicalSubgroup("SweetSub", (), "both"),
    CanonicalSubgroup("星空字幕组", ("XKsub", "XKSub", "星空字幕組"), "both"),
    CanonicalSubgroup("漫游字幕组", ("POPGO", "MMSUB", "漫游"), "both"),
    CanonicalSubgroup("悠哈璃羽字幕社", ("UHA-WINGS", "UHA", "悠哈C9字幕社"), "both"),
    CanonicalSubgroup("豌豆字幕组", ("BeanSub", "豌豆字幕組"), "both"),
    CanonicalSubgroup("霜庭云花Sub", ("STYHSub", "霜庭雲花Sub"), "both"),
    CanonicalSubgroup("轻之国度", ("LKSub", "LightNovel", "輕之國度"), "both"),
    CanonicalSubgroup("雪飘工作室", ("FLsnow", "雪飄工作室"), "both"),
    # BD Rip / Collection specialists
    CanonicalSubgroup("VCB-Studio", ("VCB-S", "VCB"), "bd"),
    CanonicalSubgroup("Snow-Raws", ("SnowRaws",), "bd"),
    CanonicalSubgroup("Moozzi2", (), "bd"),
    CanonicalSubgroup("ReinForce", ("RF",), "bd"),
    CanonicalSubgroup("ANK-Raws", (), "bd"),
    CanonicalSubgroup("Beatrice-Raws", (), "bd"),
    CanonicalSubgroup("LowPower-Raws", (), "bd"),
    CanonicalSubgroup("Philosophy-Raws", (), "bd"),
    CanonicalSubgroup("Judas", (), "bd"),
    CanonicalSubgroup("EMBER", (), "bd"),
    CanonicalSubgroup("T.H.X", ("THX",), "bd"),
    # Seasonal WEB / TV fansubs
    CanonicalSubgroup("ANi", ("ANi_Open",), "web"),
    CanonicalSubgroup("北宇治字幕组", ("KitaujiSub", "Kitauji", "北宇治字幕組"), "web"),
    CanonicalSubgroup("华盟字幕社", ("HKG", "華盟字幕社", "华盟"), "web"),
    CanonicalSubgroup("幻樱字幕组", ("HYSUB", "幻櫻字幕組"), "web"),
    CanonicalSubgroup("漫猫字幕组", ("Comicat", "漫貓字幕組"), "web"),
    CanonicalSubgroup("爱恋字幕社", ("KissSub", "愛戀字幕社"), "web"),
    CanonicalSubgroup("织梦字幕组", ("ZhiMeng", "織夢字幕組"), "web"),
    CanonicalSubgroup("Lilith-Raws", (), "web"),
    CanonicalSubgroup("MingYSub", ("MingY",), "web"),
    CanonicalSubgroup("离谱Sub", ("LiPuSub", "離譜Sub"), "web"),
    CanonicalSubgroup("动漫国字幕组", ("DMG", "動漫國字幕組"), "web"),
    CanonicalSubgroup("极影字幕社", ("KTXP", "極影字幕社"), "web"),
    CanonicalSubgroup("风之圣殿", ("FZSD", "風之聖殿"), "web"),
    CanonicalSubgroup("恶魔岛字幕组", ("EMD", "惡魔島字幕組"), "web"),
    CanonicalSubgroup("白月字幕组", ("BaiYue", "白月字幕組"), "web"),
    CanonicalSubgroup("森之屋动漫", ("SenZhiWu", "森之屋動漫"), "web"),
    CanonicalSubgroup("黒ネズミたち", ("KuroNezumi", "黑鼠字幕组", "黑ネズミたち"), "web"),
    CanonicalSubgroup("GM-Team", ("国漫组", "國漫組"), "web"),
    CanonicalSubgroup("天月动漫画", ("TianYue", "天月動漫", "天月字幕组"), "web"),
    CanonicalSubgroup("TSDM字幕组", ("TSDM", "天使动漫", "天使動漫"), "web"),
    CanonicalSubgroup("亿次研同好会", ("YCY", "億次研同好會"), "web"),
    CanonicalSubgroup("拨雪寻春", ("BXXC", "撥雪尋春"), "web"),
    CanonicalSubgroup("银色子弹字幕组", ("SBSub", "銀色子彈字幕組"), "web"),
    CanonicalSubgroup("幻之字幕组", ("HuanZhi", "幻之字幕組"), "web"),
    CanonicalSubgroup("天香字幕社", ("TianXiang", "天香字幕社"), "web"),
    CanonicalSubgroup("黑猫字幕组", ("HeiMao", "黑貓字幕組"), "web"),
    CanonicalSubgroup("绿茶字幕组", ("LvCha", "綠茶字幕組"), "web"),
    CanonicalSubgroup("SubsPlease", (), "web"),
    CanonicalSubgroup("Erai-raws", ("EraiRaws",), "web"),
    CanonicalSubgroup("ASW", (), "web"),
)


def _norm_key(text: str) -> str:
    return re.sub(r"[\s_\-]+", "", (text or "").strip().lower())


_CANONICAL_BY_KEY: dict[str, CanonicalSubgroup] = {}
for _sg in BUILTIN_SUBGROUPS:
    _CANONICAL_BY_KEY[_norm_key(_sg.name)] = _sg
    for _alias in _sg.aliases:
        _CANONICAL_BY_KEY[_norm_key(_alias)] = _sg

_COLLAB_SPLIT_RE = re.compile(r"\s*(?:&|＆|×|\+|/|｜|\|)\s*")
_NOISE_SUBGROUP_RE = re.compile(
    r"^(?:"
    r"\d{2,4}p?|4k|8k|bd|bdrip|bdmv|bluray|blu-ray|web|web-dl|webrip|dvdrip|hdtv|raw|raws|"
    r"new|fin|end|complete|batch|ova|oad|sp\d*|movie|tv|hevc|avc|x265|x264|10bit|8bit|"
    r"chs|cht|gb|big5|jp|sc|tc|jpsc|jptc|sub|ass|srt|mkv|mp4|"
    r"新番|合集|全集|完结|完結|生肉|简体|繁体|簡體|繁體|双语|雙語|内封|內封|内嵌|內嵌|外挂|外掛|搬运|搬運|招募"
    r")$",
    re.IGNORECASE,
)


def lookup_canonical_subgroup(name: str) -> CanonicalSubgroup | None:
    key = _norm_key(name)
    if not key:
        return None
    return _CANONICAL_BY_KEY.get(key)


def canonicalize_subgroup(name: str) -> str:
    """Return canonical display name if `name` matches any known alias, else stripped original."""
    cleaned = (name or "").strip()
    if not cleaned:
        return ""
    entry = lookup_canonical_subgroup(cleaned)
    return entry.name if entry is not None else cleaned


def get_subgroup_variants(name: str) -> list[str]:
    """Return all normalized matching variants (canonical + all aliases) for a subgroup name."""
    cleaned = (name or "").strip()
    if not cleaned:
        return []
    entry = lookup_canonical_subgroup(cleaned)
    if entry is None:
        return [cleaned]
    return [entry.name, *entry.aliases]


def subgroup_matches_configured(
    release_subgroup: str,
    configured_group: str,
    *,
    full_title: str = "",
) -> bool:
    """True if `release_subgroup` (or bracketed collab inside `full_title`) matches
    `configured_group` or any of its merged canonical aliases."""
    variants = get_subgroup_variants(configured_group)
    if not variants:
        return False

    sub_clean = (release_subgroup or "").strip()
    sub_low = sub_clean.lower()
    sub_norm = _norm_key(sub_clean)
    title_low = (full_title or "").lower()

    for v in variants:
        v_low = v.lower()
        v_norm = _norm_key(v)
        if not v_low:
            continue
        if sub_low and (v_low in sub_low or (len(v_norm) >= 2 and v_norm == sub_norm)):
            return True
        if title_low and (
            f"[{v_low}" in title_low
            or f"【{v_low}" in title_low
            or f"&{v_low}" in title_low
            or f"×{v_low}" in title_low
        ):
            return True
    return False


def extract_harvestable_subgroups(raw_subgroup: str) -> list[str]:
    """Extract clean, deduplicated canonical subgroup names from a parsed `[subgroup]` string,
    splitting collaborations (e.g. `喵萌奶茶屋&LoliHouse`) and filtering noise tags."""
    raw = (raw_subgroup or "").strip()
    if not raw:
        return []

    out: list[str] = []
    seen_keys: set[str] = set()
    for part in _COLLAB_SPLIT_RE.split(raw):
        token = part.strip(" -_[]【】()（）")
        if len(token) < 2 or len(token) > 36:
            continue
        if _NOISE_SUBGROUP_RE.match(token):
            continue
        if re.fullmatch(r"[\d\W]+", token):
            continue
        canon = canonicalize_subgroup(token)
        k = _norm_key(canon)
        if k and k not in seen_keys:
            seen_keys.add(k)
            out.append(canon)
    return out


def compute_pinyin_keys(name: str, aliases: list[str] | tuple[str, ...] = ()) -> tuple[str, str]:
    """Return `(full_pinyin, initials)` covering canonical name + aliases for instant pinyin search."""
    texts = [name, *aliases]
    full_parts: list[str] = []
    init_parts: list[str] = []

    for txt in texts:
        clean = (txt or "").strip()
        if not clean:
            continue
        py_tokens = lazy_pinyin(clean, style=Style.NORMAL, errors="default")
        init_tokens = lazy_pinyin(clean, style=Style.FIRST_LETTER, errors="default")
        full_norm = re.sub(r"[^a-z0-9]+", "", "".join(py_tokens).lower())
        init_norm = re.sub(r"[^a-z0-9]+", "", "".join(init_tokens).lower())
        if full_norm:
            full_parts.append(full_norm)
        if init_norm:
            init_parts.append(init_norm)

    return " ".join(dict.fromkeys(full_parts)), " ".join(dict.fromkeys(init_parts))


def serialize_subgroup_item(
    *,
    name: str,
    aliases: list[str] | tuple[str, ...],
    category: str,
    source: str,
    seen_count: int = 0,
) -> dict[str, Any]:
    full_py, initials = compute_pinyin_keys(name, aliases)
    return {
        "name": name,
        "aliases": list(dict.fromkeys(a for a in aliases if a and a.lower() != name.lower())),
        "category": category,
        "source": source,
        "seen_count": seen_count,
        "pinyin": full_py,
        "initials": initials,
    }
