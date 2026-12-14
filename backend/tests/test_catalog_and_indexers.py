from __future__ import annotations

import json
import zipfile
from pathlib import Path

import httpx
import pytest
import respx

from app.core.config import Settings
from app.main import create_app
from app.services.catalog.archive_importer import BgmArchiveImporter, parse_infobox
from app.services.catalog.bgm_api import BangumiApiClient
from app.services.downloaders.p115 import P115Downloader
from app.services.indexers.manager import IndexerManager
from app.services.parser.anime_parser import evaluate_release, parse_anime_title
from app.services.renamer_engine import BuiltinRenamerEngine
from tests.test_p115_offline_flow import FakeP115Client, fake_meta_fetcher


def _build_sample_archive_zip(dest: Path) -> Path:
    subjects = [
        # type=2 anime (should be imported)
        {
            "id": 400602,
            "type": 2,
            "name": "葬送のフリーレン",
            "name_cn": "葬送的芙莉莲",
            "platform": 1,
            "date": "2023-09-29",
            "summary": "勇者一行打倒魔王之后的物语",
            "score": 8.6,
            "rank": 15,
            "nsfw": False,
            "tags": [{"name": "奇幻"}, {"name": "治愈"}],
            "infobox": (
                "{{Infobox animanga/TVAnime\n"
                "|中文名= 葬送的芙莉莲\n"
                "|别名={\n"
                "[Frieren: Beyond Journey's End]\n"
                "[en|Sousou no Frieren]\n"
                "}\n"
                "|话数= 28\n"
                "|放送星期= 星期五\n"
                "}}"
            ),
        },
        # type=2 sequel anime (for relation test)
        {
            "id": 515759,
            "type": 2,
            "name": "葬送のフリーレン 第2期",
            "name_cn": "葬送的芙莉莲 第二季",
            "platform": 1,
            "date": "2026-01-16",
            "summary": "第二季",
            "score": 8.8,
            "rank": 10,
            "nsfw": False,
            "infobox": "|话数= 12\n|放送星期= 星期五\n",
        },
        # type=1 manga (MUST be ignored!)
        {
            "id": 304799,
            "type": 1,
            "name": "葬送のフリーレン (漫画)",
            "name_cn": "葬送的芙莉莲 漫画",
            "platform": 0,
            "date": "2020-04-28",
            "infobox": "",
        },
    ]
    episodes = [
        {
            "id": 120001,
            "subject_id": 400602,
            "type": 0,
            "sort": 1,
            "name": "冒険の終わり",
            "name_cn": "冒险的终点",
            "airdate": "2023-09-29",
            "duration": "00:24:00",
        },
        {
            "id": 120002,
            "subject_id": 400602,
            "type": 0,
            "sort": 2,
            "name": "別に魔法じゃなくたって…",
            "name_cn": "不一定要是魔法",
            "airdate": "2023-09-29",
            "duration": "00:24:00",
        },
        # Episode belonging to ignored manga -> must be skipped
        {
            "id": 999999,
            "subject_id": 304799,
            "type": 0,
            "sort": 1,
            "name": "Ch1",
            "name_cn": "",
            "airdate": "",
            "duration": "",
        },
    ]
    relations = [
        {"subject_id": 400602, "related_subject_id": 515759, "relation_type": 3},
        {"subject_id": 400602, "related_subject_id": 304799, "relation_type": 1},  # non-anime ignored
    ]

    with zipfile.ZipFile(dest, "w") as zf:
        zf.writestr("subject.jsonlines", "\n".join(json.dumps(x, ensure_ascii=False) for x in subjects))
        zf.writestr("episode.jsonlines", "\n".join(json.dumps(x, ensure_ascii=False) for x in episodes))
        zf.writestr(
            "subject-relations.jsonlines",
            "\n".join(json.dumps(x, ensure_ascii=False) for x in relations),
        )
    return dest


def test_infobox_and_anime_title_parser() -> None:
    ib = parse_infobox(
        "|别名={\n[Sousou no Frieren]\n[zh|葬送的芙莉莲]\n}\n|话数= 28\n|放送星期= 星期五"
    )
    assert ib.aliases == ["Sousou no Frieren", "葬送的芙莉莲"]
    assert ib.total_episodes == 28
    assert ib.air_weekday == 5

    p1 = parse_anime_title(
        "[Nekomoe kissaten&LoliHouse] Kusuriya no Hitorigoto - 49 [WebRip 1080p HEVC-10bit AAC ASSx2].mkv"
    )
    assert p1.subgroup == "Nekomoe kissaten&LoliHouse"
    assert p1.episode == 49
    assert p1.resolution == "1080p"
    assert p1.source == "WebRip"
    assert p1.codec == "HEVC"
    assert p1.bit_depth == "10bit"
    assert p1.is_batch is False

    p2 = parse_anime_title("[VCB-Studio] Sousou no Frieren [01-28][Ma10p_1080p][x265_flac][简日内封]")
    assert p2.subgroup == "VCB-Studio"
    assert p2.is_batch is True
    assert p2.episode_range == (1, 28)
    assert "CHS" in p2.languages and "Bilingual" in p2.languages

    ok, score, _ = evaluate_release(
        "[VCB-Studio] Sousou no Frieren [01-28][1080p][BDRip][简日]",
        p2,
        {"preferred_subgroups": ["VCB-Studio", "LoliHouse"], "exclude_keywords": ["720p"]},
    )
    assert ok is True and score > 50

    rejected, _, reasons = evaluate_release(
        "[Raw] Sousou no Frieren [720p][生肉]",
        parse_anime_title("[Raw] Sousou no Frieren [720p][生肉]"),
        {"exclude_keywords": ["生肉"]},
    )
    assert rejected is False and "生肉" in reasons[0]


@pytest.mark.asyncio
async def test_archive_import_series_search_grab_to_115_and_episode_sync(tmp_path: Path) -> None:
    """Full end-to-end test:
    Archive zip import -> FTS5/CJK search -> API fallback -> Subscribe Series
    -> Search Mikan+DMHY+Nyaa -> One-click Grab (.torrent -> magnet) to 115
    -> Anime Renamer Webhook -> SeriesEpisode flips missing->available -> Undo flips back!
    """
    media_root = tmp_path / "media"
    media_root.mkdir()
    archive_zip = _build_sample_archive_zip(tmp_path / "dump-test.zip")

    # Minimal valid .torrent returned when grabbing from Mikan
    sample_torrent = (
        b"d8:announce25:http://tracker.test/annou4:info"
        b"d6:lengthi4096e4:name16:frieren_ep01.mkv12:piece lengthi16384e6:pieces20:"
        + b"\x11" * 20
        + b"ee"
    )

    mikan_rss = """<?xml version="1.0" encoding="utf-8"?>
    <rss version="2.0"><channel><title>Mikan</title>
      <item>
        <guid>https://mikanani.me/Home/Episode/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa</guid>
        <link>https://mikanani.me/Home/Episode/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa</link>
        <title>[LoliHouse] 葬送的芙莉莲 / Sousou no Frieren - 01 [WebRip 1080p HEVC-10bit 简日内封]</title>
        <torrent xmlns="https://mikanani.me/0.1/">
          <contentLength>385140735</contentLength>
          <pubDate>2026-12-01T12:00:00</pubDate>
        </torrent>
        <enclosure type="application/x-bittorrent" length="385140735"
          url="https://mikanani.me/Download/20261201/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.torrent" />
      </item>
    </channel></rss>"""

    dmhy_rss = """<?xml version="1.0" encoding="utf-8"?>
    <rss version="2.0"><channel><title>DMHY</title>
      <item>
        <title>[ANi] 葬送的芙莉莲 - 01 [1080P][WEB-DL][CHT]</title>
        <link>https://share.dmhy.org/topics/view/123</link>
        <pubDate>Mon, 01 Dec 2026 11:00:00 +0800</pubDate>
        <enclosure url="magnet:?xt=urn:btih:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb&amp;dn=ANi" type="application/x-bittorrent" />
      </item>
    </channel></rss>"""

    nyaa_rss = """<?xml version="1.0" encoding="utf-8"?>
    <rss version="2.0" xmlns:nyaa="https://nyaa.si/xmlns/nyaa"><channel><title>Nyaa</title>
      <item>
        <title>[LoliHouse] 葬送的芙莉莲 / Sousou no Frieren - 01 [WebRip 1080p HEVC-10bit 简日内封]</title>
        <link>https://nyaa.si/download/999.torrent</link>
        <guid>https://nyaa.si/view/999</guid>
        <pubDate>Mon, 01 Dec 2026 12:00:00 -0000</pubDate>
        <nyaa:seeders>120</nyaa:seeders>
        <nyaa:leechers>5</nyaa:leechers>
        <nyaa:infoHash>aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa</nyaa:infoHash>
        <nyaa:size>367.3 MiB</nyaa:size>
      </item>
      <item>
        <title>[BadGroup] Frieren - 01 [720p][生肉]</title>
        <link>https://nyaa.si/download/1000.torrent</link>
        <guid>https://nyaa.si/view/1000</guid>
        <nyaa:seeders>2</nyaa:seeders>
        <nyaa:infoHash>cccccccccccccccccccccccccccccccccccccccc</nyaa:infoHash>
        <nyaa:size>120 MiB</nyaa:size>
      </item>
    </channel></rss>"""

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'full.db'}",
        media_root=media_root,
        p115_auth_mode="cookie",
        p115_cookies="UID=1",
        p115_staging_cid=10000,
        p115_staging_relative_path="115/downloads/ani-radar",
        p115_check_mount_readiness=False,
        p115_cleanup_staging_dir_on_done=False,
        anime_renamer_base_url="http://anime-renamer:8080/api",
        webhook_base_url="http://ani-radar:8000",
        enable_scheduler=False,
    )

    fake_115 = FakeP115Client()
    downloader = P115Downloader(cfg, client=fake_115, task_list_cache_ttl=0.0)  # type: ignore[arg-type]

    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://api.bgm.tv/v0/subjects/400602").mock(
            return_value=httpx.Response(
                200,
                json={
                    "id": 400602,
                    "name": "葬送のフリーレン",
                    "name_cn": "葬送的芙莉莲",
                    "images": {"large": "https://lain.bgm.tv/pic/cover/l/frieren.jpg"},
                    "total_episodes": 28,
                },
            )
        )
        mock.post("https://api.bgm.tv/v0/search/subjects").mock(
            return_value=httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": 999001,
                            "name": "New Season Anime",
                            "name_cn": "最新季未入归档新番",
                            "date": "2026-12-05",
                            "images": {"common": "https://lain.bgm.tv/pic/cover/c/new.jpg"},
                        }
                    ]
                },
            )
        )
        mock.get("https://mikanani.me/RSS/Search").mock(return_value=httpx.Response(200, text=mikan_rss))
        mock.get("https://share.dmhy.org/topics/rss/rss.xml").mock(
            return_value=httpx.Response(200, text=dmhy_rss)
        )
        mock.get("https://nyaa.si/").mock(return_value=httpx.Response(200, text=nyaa_rss))
        mock.get(
            "https://mikanani.me/Download/20261201/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.torrent"
        ).mock(return_value=httpx.Response(200, content=sample_torrent))

        app = create_app(
            cfg,
            p115_downloader=downloader,
            renamer_engine=BuiltinRenamerEngine(cfg, meta_fetcher=fake_meta_fetcher),
            bgm_api_client=BangumiApiClient(cfg),
            archive_importer=BgmArchiveImporter(cfg),
            indexer_manager=IndexerManager(cfg),
        )

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # 1. Import local bangumi/Archive zip (must keep type==2 anime & ignore manga)
                imp = await client.post(
                    "/api/catalog/sync-archive",
                    params={"local_zip_path": str(archive_zip), "async_mode": False},
                )
                assert imp.status_code == 200
                assert imp.json()["counts"] == {"subjects": 2, "episodes": 2, "relations": 1}

                # 2. Local search by CJK substring & alias (no API call needed!)
                s_cn = (await client.get("/api/catalog/search", params={"q": "芙莉莲"})).json()
                assert {s["id"] for s in s_cn} == {400602, 515759}
                s_alias = (await client.get("/api/catalog/search", params={"q": "Sousou"})).json()
                assert len(s_alias) == 1 and s_alias[0]["id"] == 400602

                # 3. Cache-miss fallback to Bangumi API
                s_api = (
                    await client.get("/api/catalog/search", params={"q": "未入归档新番"})
                ).json()
                assert len(s_api) == 1 and s_api[0]["id"] == 999001

                # 4. Subject detail lazily supplements cover URL & shows sequel relation
                detail = (await client.get("/api/catalog/subjects/400602")).json()
                assert detail["subject"]["cover_url"].endswith("frieren.jpg")
                assert len(detail["episodes"]) == 2
                assert detail["relations"][0]["related_subject_id"] == 515759

                # 5. Subscribe to Series with custom TMDB ID & filter rules
                sub = (
                    await client.post(
                        "/api/series",
                        json={
                            "bangumi_id": 400602,
                            "tmdb_id": 209867,
                            "season": 1,
                            "filter_rules": {
                                "preferred_subgroups": ["LoliHouse"],
                                "exclude_keywords": ["生肉"],
                            },
                        },
                    )
                ).json()
                series_id = sub["id"]
                assert sub["episode_stats"] == {"total": 2, "available": 0, "grabbed": 0, "missing": 2}

                # 6. Re-importing Archive must NOT overwrite user's Series config
                await client.post(
                    "/api/catalog/sync-archive",
                    params={"local_zip_path": str(archive_zip), "async_mode": False},
                )
                still_ok = (await client.get(f"/api/series/{series_id}")).json()
                assert still_ok["series"]["tmdb_id"] == 209867

                # 7. Search Mikan + DMHY + Nyaa via series endpoint (dedupes shared hash & filters 生肉!)
                rel_res = (
                    await client.get(
                        f"/api/series/{series_id}/search",
                        params={"only_accepted": True},
                    )
                ).json()
                # 4 total items across 3 feeds: 1 duplicate hash (mikan==nyaa) + 1 rejected (生肉) -> 2 accepted!
                assert rel_res["total"] == 2
                top_item = rel_res["items"][0]
                assert top_item["parsed"]["subgroup"] == "LoliHouse"
                assert top_item["score"] > rel_res["items"][1]["score"]

                # 8. One-click Grab Mikan `.torrent` URL -> auto-converts to magnet -> submits to 115!
                grab_resp = await client.post(
                    "/api/indexers/grab",
                    json={
                        "series_id": series_id,
                        "title": top_item["title"],
                        "guid": top_item["guid"],
                        "indexer_name": top_item["indexer_name"],
                        "torrent_url": top_item["torrent_url"],
                        "size_bytes": top_item["size_bytes"],
                    },
                )
                assert grab_resp.status_code == 200
                task = grab_resp.json()
                assert task["series_id"] == series_id
                assert task["bangumi_id"] == 400602
                assert task["tmdb_id"] == 209867
                assert task["source_url"].startswith("magnet:?xt=urn:btih:")

                # 9. Simulate 115 completion -> Built-in renamer ingests S01E01 directly!
                ep1_name = "[LoliHouse] 葬送的芙莉莲 - 01 [WebRip 1080p].mkv"
                dl_file = media_root / "115" / "downloads" / "ani-radar" / ep1_name
                dl_file.parent.mkdir(parents=True, exist_ok=True)
                dl_file.write_bytes(b"ep1-video")
                fake_115.tasks[task["info_hash"]].update(
                    {"status": 2, "percentDone": 100.0, "file_id": 5001, "name": ep1_name}
                )
                fake_115.folders[10000] = [{"fid": 5001, "fn": ep1_name}]
                polled = (await client.post(f"/api/tasks/{task['id']}/poll")).json()
                assert polled["status"] == "done"
                op_id = polled["renamer_operation_id"]
                assert op_id.startswith("op-")

                # Verify SeriesEpisode #1 automatically became `available` while #2 remains `missing`!
                after_ingest = (await client.get(f"/api/series/{series_id}")).json()
                assert after_ingest["series"]["episode_stats"]["available"] == 1
                assert after_ingest["series"]["episode_stats"]["missing"] == 1
                ep1 = next(e for e in after_ingest["episodes"] if e["ep_number"] == 1)
                assert ep1["status"] == "available"
                assert ep1["renamer_operation_id"] == op_id

                # 10. Undo task -> SeriesEpisode #1 reverts cleanly back to `missing`!
                await client.post(f"/api/tasks/{task['id']}/undo")
                after_undo = (await client.get(f"/api/series/{series_id}")).json()
                assert after_undo["series"]["episode_stats"]["available"] == 0
                assert after_undo["series"]["episode_stats"]["missing"] == 2


@pytest.mark.asyncio
async def test_auto_rss_poller_selects_best_and_deduplicates(tmp_path: Path) -> None:
    media_root = tmp_path / "media"
    media_root.mkdir()
    archive_zip = _build_sample_archive_zip(tmp_path / "dump-auto.zip")

    dmhy_latest = """<?xml version="1.0" encoding="utf-8"?>
    <rss version="2.0"><channel><title>DMHY</title>
      <item>
        <title>[ANi] 葬送的芙莉莲 - 02 [1080P][WEB-DL][CHT]</title>
        <link>https://share.dmhy.org/topics/view/201</link>
        <enclosure url="magnet:?xt=urn:btih:1212121212121212121212121212121212121212" />
      </item>
      <item>
        <title>[LoliHouse] 葬送的芙莉莲 - 02 [WebRip 1080p HEVC-10bit 简日内封]</title>
        <link>https://share.dmhy.org/topics/view/202</link>
        <enclosure url="magnet:?xt=urn:btih:3434343434343434343434343434343434343434" />
      </item>
      <item>
        <title>[Unrelated] Some Other Anime - 02 [1080p]</title>
        <link>https://share.dmhy.org/topics/view/203</link>
        <enclosure url="magnet:?xt=urn:btih:5656565656565656565656565656565656565656" />
      </item>
    </channel></rss>"""

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'auto.db'}",
        media_root=media_root,
        p115_auth_mode="cookie",
        p115_cookies="UID=1",
        p115_staging_cid=10000,
        enable_scheduler=False,
    )
    fake_115 = FakeP115Client()
    downloader = P115Downloader(cfg, client=fake_115, task_list_cache_ttl=0.0)  # type: ignore[arg-type]

    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://api.bgm.tv/v0/subjects/400602").mock(
            return_value=httpx.Response(200, json={"id": 400602, "name": "葬送のフリーレン", "name_cn": "葬送的芙莉莲"})
        )
        mock.get("https://share.dmhy.org/topics/rss/rss.xml").mock(
            return_value=httpx.Response(200, text=dmhy_latest)
        )

        app = create_app(
            cfg,
            p115_downloader=downloader,
            renamer_engine=BuiltinRenamerEngine(cfg, meta_fetcher=fake_meta_fetcher),
            bgm_api_client=BangumiApiClient(cfg),
            archive_importer=BgmArchiveImporter(cfg),
            indexer_manager=IndexerManager(cfg),
        )
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                await client.post(
                    "/api/catalog/sync-archive",
                    params={"local_zip_path": str(archive_zip), "async_mode": False},
                )
                sub = (
                    await client.post(
                        "/api/series",
                        json={
                            "bangumi_id": 400602,
                            "tmdb_id": 209867,
                            "season": 1,
                            "filter_rules": {"preferred_subgroups": ["LoliHouse"]},
                        },
                    )
                ).json()
                series_id = sub["id"]

                # 1. Dry-run picks LoliHouse over ANi for ep 02 without submitting
                dry = (
                    await client.post(
                        "/api/indexers/auto-poll",
                        params={"channels": "dmhy", "dry_run": True},
                    )
                ).json()
                assert len(dry["grabbed"]) == 1
                assert "LoliHouse" in dry["grabbed"][0]["title"]
                assert len((await client.get("/api/tasks")).json()) == 0

                # 2. Real auto-poll grabs ep 02 -> creates 1 task & marks ep 02 `grabbed`
                real = (
                    await client.post(
                        "/api/indexers/auto-poll",
                        params={"channels": "dmhy", "dry_run": False},
                    )
                ).json()
                assert len(real["grabbed"]) == 1
                assert real["grabbed"][0]["episode_key"] == 2
                detail = (await client.get(f"/api/series/{series_id}")).json()
                assert detail["series"]["episode_stats"]["grabbed"] == 1

                # 3. Running auto-poll a second time must NOT re-grab ep 02!
                second = (
                    await client.post(
                        "/api/indexers/auto-poll",
                        params={"channels": "dmhy", "dry_run": False},
                    )
                ).json()
                assert len(second["grabbed"]) == 0

                # 4. Active 'Search Missing Episodes' finds ep 01 via keyword search & skips grabbed ep 02
                search_rss = """<?xml version="1.0" encoding="utf-8"?>
                <rss version="2.0"><channel><title>DMHY</title>
                  <item>
                    <title>[LoliHouse] 葬送的芙莉莲 - 01 [WebRip 1080p][简繁内封]</title>
                    <link>https://share.dmhy.org/topics/view/200</link>
                    <enclosure url="magnet:?xt=urn:btih:5555555555555555555555555555555555555555" />
                  </item>
                  <item>
                    <title>[LoliHouse] 葬送的芙莉莲 - 02 [WebRip 1080p][简繁内封]</title>
                    <link>https://share.dmhy.org/topics/view/202</link>
                    <enclosure url="magnet:?xt=urn:btih:3434343434343434343434343434343434343434" />
                  </item>
                </channel></rss>"""
                mock.get("https://share.dmhy.org/topics/rss/rss.xml").mock(
                    return_value=httpx.Response(200, text=search_rss)
                )
                miss_dry = (
                    await client.post(
                        f"/api/series/{series_id}/search-missing",
                        params={"channels": "dmhy", "dry_run": True},
                    )
                ).json()
                assert len(miss_dry["grabbed"]) == 1
                assert miss_dry["grabbed"][0]["episode_key"] == 1

                miss_all = (
                    await client.post(
                        "/api/series/search-missing-all",
                        params={"channels": "dmhy", "dry_run": False},
                    )
                ).json()
                assert miss_all["ok"] is True
                assert miss_all["total_grabbed"] == 1
                assert miss_all["grabbed"][0]["episode_key"] == 1
                # Second call finds 0 missing episodes left
                miss_again = (
                    await client.post(
                        "/api/series/search-missing-all",
                        params={"channels": "dmhy", "dry_run": False},
                    )
                ).json()
                assert miss_again["total_grabbed"] == 0


@pytest.mark.asyncio
async def test_settings_persistence_across_restart_and_custom_indexer_crud(tmp_path: Path) -> None:
    db_url = f"sqlite+aiosqlite:///{tmp_path / 'settings.db'}"
    cfg1 = Settings(database_url=db_url, media_root=tmp_path / "m1", enable_scheduler=False)
    app1 = create_app(cfg1)

    async with app1.router.lifespan_context(app1):
        transport = httpx.ASGITransport(app=app1)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Update settings across all modules via PUT /api/settings
            put_resp = await client.put(
                "/api/settings",
                json={
                    "settings": {
                        "media_root": str(tmp_path / "m2"),
                        "p115_staging_cid": "1956504836899139039",
                        "p115_poll_interval_seconds": 35,
                        "tmdb_api_key": "tmdb-k-123",
                        "renamer_default_conflict_policy": "skip",
                        "renamer_scraper_enabled": True,
                        "mikan_base_url": "https://mikanime.tv",
                        "indexer_proxy": "http://127.0.0.1:7890",
                        "rss_auto_poll_enabled": False,
                        "default_preferred_subgroups": ["VCB-Studio", "LoliHouse"],
                    }
                },
            )
            assert put_resp.status_code == 200
            saved = put_resp.json()["settings"]
            assert saved["p115_staging_cid"] == "1956504836899139039"
            assert cfg1.p115_staging_cid == 1956504836899139039
            assert saved["mikan_base_url"] == "https://mikanime.tv"
            assert saved["rss_auto_poll_enabled"] is False

            # Custom indexer CRUD
            c = (
                await client.post(
                    "/api/indexers/configs",
                    json={"name": "Prowlarr", "indexer_type": "rss", "base_url": "http://prowlarr/rss"},
                )
            ).json()
            assert (await client.patch(f"/api/indexers/configs/{c['id']}", json={"enabled": False})).json()["enabled"] is False
            assert (await client.delete(f"/api/indexers/configs/{c['id']}")).json()["ok"] is True

    # Simulate container restart with fresh Settings instance -> SQLite overrides must load!
    cfg2 = Settings(database_url=db_url, media_root=tmp_path / "m1", enable_scheduler=False)
    app2 = create_app(cfg2)
    async with app2.router.lifespan_context(app2):
        transport = httpx.ASGITransport(app=app2)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            loaded = (await client.get("/api/settings")).json()["settings"]
            assert loaded["media_root"] == str(tmp_path / "m2")
            assert loaded["p115_staging_cid"] == "1956504836899139039"
            assert cfg2.p115_staging_cid == 1956504836899139039
            assert loaded["p115_poll_interval_seconds"] == 35
            assert loaded["tmdb_api_key"] == "tmdb-k-123"
            assert loaded["renamer_scraper_enabled"] is True
            assert loaded["mikan_base_url"] == "https://mikanime.tv"
            assert loaded["indexer_proxy"] == "http://127.0.0.1:7890"
            assert loaded["rss_auto_poll_enabled"] is False
            assert loaded["default_preferred_subgroups"] == ["VCB-Studio", "LoliHouse"]


@pytest.mark.asyncio
async def test_catalog_browse_filters_pagination_facets_and_cover_crawler(tmp_path: Path) -> None:
    archive_zip = tmp_path / "dump-rich.zip"
    subjects = [
        {
            "id": 400602,
            "type": 2,
            "name": "葬送のフリーレン",
            "name_cn": "葬送的芙莉莲",
            "platform": 1,
            "date": "2023-09-29",
            "score": 8.6,
            "rank": 43,
            "meta_tags": ["TV", "日本", "奇幻", "漫画改"],
            "tags": [{"name": "治愈", "count": 5000}],
            "infobox": "|动画制作= MADHOUSE\n|话数= 28\n|放送星期= 星期五\n",
        },
        {
            "id": 328609,
            "type": 2,
            "name": "ぼっち・ざ・ろっく！",
            "name_cn": "孤独摇滚！",
            "platform": 1,
            "date": "2022-10-08",
            "score": 8.4,
            "rank": 73,
            "meta_tags": ["TV", "日本", "音乐", "日常"],
            "tags": [{"name": "轻百合", "count": 4000}],
            "infobox": "|动画制作= CloverWorks\n|话数= 12\n|放送星期= 星期六\n",
        },
        {
            "id": 700001,
            "type": 2,
            "name": "时光代理人",
            "name_cn": "时光代理人",
            "platform": 5,
            "date": "2021-04-30",
            "score": 7.9,
            "rank": 400,
            "meta_tags": ["WEB", "中国", "悬疑", "原创"],
            "tags": [{"name": "国产", "count": 2000}],
            "infobox": "|动画制作= 澜映画\n|话数= 11\n",
        },
    ]
    with zipfile.ZipFile(archive_zip, "w") as zf:
        zf.writestr("subject.jsonlines", "\n".join(json.dumps(x, ensure_ascii=False) for x in subjects))

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'browse.db'}",
        media_root=tmp_path / "media",
        enable_scheduler=False,
    )

    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://api.bgm.tv/v0/subjects/400602").mock(
            return_value=httpx.Response(
                200,
                json={
                    "id": 400602,
                    "name": "葬送のフリーレン",
                    "name_cn": "葬送的芙莉莲",
                    "images": {"large": "https://lain.bgm.tv/pic/cover/l/400602.jpg"},
                },
            )
        )
        mock.get("https://api.bgm.tv/v0/subjects/700001").mock(return_value=httpx.Response(404))

        app = create_app(cfg)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                await client.post(
                    "/api/catalog/sync-archive",
                    params={"local_zip_path": str(archive_zip), "async_mode": False},
                )

                # Filter by studio, region, season, tag, min_score & pagination
                by_studio = (await client.get("/api/catalog/browse", params={"studio": "MADHOUSE"})).json()
                assert by_studio["total"] == 1 and by_studio["items"][0]["id"] == 400602
                assert by_studio["items"][0]["region"] == "日本"

                by_region = (await client.get("/api/catalog/browse", params={"region": "中国"})).json()
                assert by_region["total"] == 1 and by_region["items"][0]["id"] == 700001

                by_season = (await client.get("/api/catalog/browse", params={"year": "2022", "season": "fall"})).json()
                assert by_season["total"] == 1 and by_season["items"][0]["id"] == 328609

                by_tag = (await client.get("/api/catalog/browse", params={"tag": "悬疑"})).json()
                assert by_tag["total"] == 1 and by_tag["items"][0]["id"] == 700001

                # Pagination
                p1 = (await client.get("/api/catalog/browse", params={"page": 1, "page_size": 6, "sort": "score_desc"})).json()
                assert p1["total"] == 3 and p1["total_pages"] == 1
                assert [i["id"] for i in p1["items"]] == [400602, 328609, 700001]

                # Facets
                facets = (await client.get("/api/catalog/facets")).json()
                assert any(r["name"] == "中国" for r in facets["regions"])
                assert any(st["name"] == "MADHOUSE" for st in facets["studios"])
                assert any(t["name"] == "奇幻" for t in facets["tags"])

                # Cover crawler: browse enqueued missing IDs -> crawl_one fills cover & marks 404 sentinel
                crawler = app.state.cover_crawler
                async with app.state.db.session_factory() as s:
                    ok = await crawler.crawl_one(s, 400602)
                    assert ok is True
                    miss = await crawler.crawl_one(s, 700001)
                    assert miss is False

                st = (await client.get("/api/catalog/cover-crawler/status")).json()
                assert st["covered_subjects"] == 1
                # 700001 got marked __none__ so only 328609 remains missing!
                assert st["missing_subjects"] == 1

                # Verify 404 sentinel is hidden as empty string in browse response
                after = (await client.get("/api/catalog/browse", params={"region": "中国"})).json()
                assert after["items"][0]["cover_url"] == ""


@pytest.mark.asyncio
async def test_subscription_presets_and_qbittorrent_hardlink_flow(tmp_path: Path) -> None:
    """Verify multi-preset CRUD, subscribing with a qBittorrent preset, submitting to qB Web API,
    detecting completion, and triggering Anime Renamer with transfer_mode='hardlink'."""
    archive_zip = _build_sample_archive_zip(tmp_path / "dump-qb.zip")
    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'qb.db'}",
        media_root=tmp_path / "media",
        qb_base_url="http://qbittorrent:8080",
        qb_username="admin",
        qb_password="pwd",
        qb_category="ani-radar",
        qb_save_path="/downloads/ani-radar",
        qb_relative_path="downloads/ani-radar",
        qb_default_target_dir="library/anime",
        qb_default_transfer_mode="hardlink",
        renamer_scraper_enabled=False,
        enable_scheduler=False,
    )

    media_root = tmp_path / "media"
    dl_folder = media_root / "downloads" / "ani-radar" / "Frieren S01"
    dl_folder.mkdir(parents=True)
    src_ep = dl_folder / "[VCB-Studio] Frieren - 01 [1080p].mkv"
    src_ep.write_bytes(b"qb-hardlink-ep1")

    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://api.bgm.tv/v0/subjects/400602").mock(
            return_value=httpx.Response(200, json={"id": 400602, "name": "葬送のフリーレン", "name_cn": "葬送的芙莉莲"})
        )
        mock.post("http://qbittorrent:8080/api/v2/auth/login").mock(
            return_value=httpx.Response(204, headers={"Set-Cookie": "QBT_SID_8080=test-sid-531"})
        )
        mock.get("http://qbittorrent:8080/api/v2/app/version").mock(
            return_value=httpx.Response(200, text="v5.0.3")
        )
        mock.get("http://qbittorrent:8080/api/v2/app/webapiVersion").mock(
            return_value=httpx.Response(200, text="2.11.2")
        )
        add_route = mock.post("http://qbittorrent:8080/api/v2/torrents/add").mock(
            return_value=httpx.Response(200, text="Ok.")
        )
        qb_info_route = mock.get("http://qbittorrent:8080/api/v2/torrents/info").mock(
            side_effect=[
                httpx.Response(
                    200,
                    json=[{"name": "Frieren S01", "state": "downloading", "progress": 0.45}],
                ),
                httpx.Response(
                    200,
                    json=[
                        {
                            "name": "Frieren S01",
                            "state": "stalledUP",
                            "progress": 1.0,
                            "save_path": "/downloads/ani-radar",
                            "content_path": "/downloads/ani-radar/Frieren S01",
                        }
                    ],
                ),
            ]
        )

        app = create_app(
            cfg,
            renamer_engine=BuiltinRenamerEngine(cfg, meta_fetcher=fake_meta_fetcher),
        )
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # 1. Default presets auto-seeded (New Airing 115 + Old Anime BD-Prefer + qBittorrent)
                presets = (await client.get("/api/presets")).json()
                assert len(presets) == 3
                qb_preset = next(p for p in presets if p["downloader_type"] == "qbittorrent")

                # 2. Test qBittorrent connection
                qb_test = (await client.post("/api/qb/test")).json()
                assert qb_test["ok"] is True and qb_test["version"] == "v5.0.3"

                # 3. Create custom preset & verify update/set-default
                custom = (
                    await client.post(
                        "/api/presets",
                        json={
                            "name": "BD收藏",
                            "downloader_type": "qbittorrent",
                            "transfer_mode": "hardlink",
                            "target_dir": "library/bd",
                            "preferred_subgroups": ["VCB-Studio"],
                        },
                    )
                ).json()
                assert custom["downloader_type"] == "qbittorrent"

                # 4. Subscribe series using the qBittorrent preset
                await client.post(
                    "/api/catalog/sync-archive",
                    params={"local_zip_path": str(archive_zip), "async_mode": False},
                )
                series = (
                    await client.post(
                        "/api/series",
                        json={
                            "bangumi_id": 400602,
                            "tmdb_id": 209867,
                            "season": 1,
                            "preset_id": qb_preset["id"],
                        },
                    )
                ).json()
                assert series["downloader_type"] == "qbittorrent"
                assert series["transfer_mode"] == "hardlink"

                # 5. Grab magnet -> routes automatically to qBittorrent!
                task = (
                    await client.post(
                        "/api/indexers/grab",
                        json={
                            "series_id": series["id"],
                            "title": "[VCB-Studio] Frieren 01",
                            "magnet_url": "magnet:?xt=urn:btih:9999999999999999999999999999999999999999",
                        },
                    )
                ).json()
                assert task["downloader_type"] == "qbittorrent"
                assert task["transfer_mode"] == "hardlink"
                assert task["ingest_relative_path"] == "downloads/ani-radar"
                assert add_route.called

                # 6. Poll #1 (downloading 45%) -> stays downloading
                p1 = (await client.post(f"/api/tasks/{task['id']}/poll")).json()
                assert p1["status"] == "downloading"
                assert p1["download_progress"] == 45.0

                # 7. Poll #2 (stalledUP 100%) -> resolves content_path & runs built-in renamer with hardlink!
                p2 = (await client.post(f"/api/tasks/{task['id']}/poll")).json()
                assert p2["status"] == "done"
                assert p2["ingest_relative_path"] == "downloads/ani-radar/Frieren S01"
                assert p2["ingested_episodes"] == ["S01E01"]
                assert qb_info_route.call_count == 2
                dst_hl = Path(p2["ingested_targets"][0]["target_path"])
                assert dst_hl.exists() and src_ep.exists()
                assert dst_hl.stat().st_ino == src_ep.stat().st_ino

                # 8. Regression: delete series -> re-subscribe must NOT leave orphan episodes!
                del_resp = await client.delete(f"/api/series/{series['id']}")
                assert del_resp.status_code == 200
                resub_resp = await client.post(
                    "/api/series",
                    json={"bangumi_id": 400602, "season": 1, "preset_id": qb_preset["id"]},
                )
                assert resub_resp.status_code == 200
                assert resub_resp.json()["episode_stats"]["total"] == 2


@pytest.mark.asyncio
async def test_auto_subscribe_rules_preview_execute_and_dedup(tmp_path: Path) -> None:
    archive_zip = tmp_path / "dump-autosub.zip"
    subjects = [
        {
            "id": 400602,
            "type": 2,
            "name": "葬送のフリーレン",
            "name_cn": "葬送的芙莉莲",
            "platform": 1,
            "date": "2026-04-05",
            "score": 8.6,
            "rank": 43,
            "meta_tags": ["TV", "日本", "奇幻"],
            "tags": [{"name": "治愈", "count": 5000}],
            "infobox": "|动画制作= MADHOUSE\n|话数= 28\n",
        },
        {
            "id": 700002,
            "type": 2,
            "name": "低分测试番",
            "name_cn": "低分测试番",
            "platform": 1,
            "date": "2026-04-05",
            "score": 5.5,
            "rank": 9000,
            "meta_tags": ["TV", "日本", "奇幻"],
            "tags": [],
            "infobox": "|动画制作= SomeStudio\n|话数= 12\n",
        },
    ]
    with zipfile.ZipFile(archive_zip, "w") as zf:
        zf.writestr("subject.jsonlines", "\n".join(json.dumps(x, ensure_ascii=False) for x in subjects))

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'autosub.db'}",
        media_root=tmp_path / "media",
        enable_scheduler=False,
    )

    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://api.bgm.tv/v0/subjects/400602").mock(
            return_value=httpx.Response(200, json={"id": 400602, "name": "葬送のフリーレン", "name_cn": "葬送的芙莉莲"})
        )
        mock.get("https://api.bgm.tv/v0/episodes").mock(return_value=httpx.Response(200, json={"data": [], "total": 0}))

        app = create_app(cfg)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                await client.post(
                    "/api/catalog/sync-archive",
                    params={"local_zip_path": str(archive_zip), "async_mode": False},
                )
                presets = (await client.get("/api/presets")).json()
                qb_preset = next(p for p in presets if p["downloader_type"] == "qbittorrent")

                rule = (
                    await client.post(
                        "/api/auto-subscribe/rules",
                        json={
                            "name": "2026高分奇幻日漫",
                            "year": "2026",
                            "season": "spring",
                            "regions": ["日本"],
                            "platforms": ["TV"],
                            "studios": ["MADHOUSE"],
                            "include_tags": ["奇幻"],
                            "min_score": 8.0,
                            "preset_id": qb_preset["id"],
                            "preferred_subgroups": ["喵萌奶茶屋", "LoliHouse"],
                        },
                    )
                ).json()
                assert rule["preferred_subgroups"] == ["喵萌奶茶屋", "LoliHouse"]

                # 1. Dry-run preview matches 400602 only (skips low-score 700002)
                preview = (
                    await client.post(f"/api/auto-subscribe/rules/{rule['id']}/run", params={"dry_run": True})
                ).json()
                assert preview["matched_count"] == 1
                assert preview["items"][0]["bangumi_id"] == 400602
                assert len((await client.get("/api/series")).json()) == 0

                # 2. Execute -> subscribes 400602 with qb_preset and rule's preferred_subgroups!
                run_res = (await client.post("/api/auto-subscribe/run-all")).json()
                assert run_res["total_subscribed"] == 1
                series_list = (await client.get("/api/series")).json()
                assert len(series_list) == 1
                assert series_list[0]["bangumi_id"] == 400602
                assert series_list[0]["downloader_type"] == "qbittorrent"
                assert series_list[0]["filter_rules"]["preferred_subgroups"] == ["喵萌奶茶屋", "LoliHouse"]

                # 3. Second run does not duplicate
                run2 = (await client.post("/api/auto-subscribe/run-all")).json()
                assert run2["total_subscribed"] == 0

                # 4. Verify catalog browse supports page_size up to 200
                browse200 = await client.get("/api/catalog/browse", params={"page_size": 200})
                assert browse200.status_code == 200
                assert browse200.json()["page_size"] == 200

                # 5. Verify batch subscribe endpoint skips already-subscribed 400602 and adds 700002
                mock.get("https://api.bgm.tv/v0/subjects/700002").mock(
                    return_value=httpx.Response(200, json={"id": 700002, "name": "低分测试番", "name_cn": "低分测试番"})
                )
                batch_res = (
                    await client.post(
                        "/api/series/batch",
                        json={"bangumi_ids": [400602, 700002], "preset_id": qb_preset["id"]},
                    )
                ).json()
                assert batch_res["ok"] is True
                assert batch_res["subscribed_count"] == 1
                assert batch_res["skipped_count"] == 1
                assert batch_res["subscribed"][0]["bangumi_id"] == 700002
                # Inherits preferred_subgroups from preset & enriches Bangumi catalog metadata for library filtering
                all_series = (await client.get("/api/series")).json()
                s700002 = next(s for s in all_series if s["bangumi_id"] == 700002)
                assert s700002["filter_rules"]["preferred_subgroups"] == qb_preset["preferred_subgroups"]
                assert s700002["region"] == "日本"
                assert s700002["platform"] == "TV"
                assert s700002["studio"] == "SomeStudio"
                assert "奇幻" in s700002["tags"]

                # 6. Verify /api/catalog/browse-ids excludes already-subscribed items
                ids_res = (await client.get("/api/catalog/browse-ids")).json()
                assert ids_res["total_unsubscribed"] == 0
                assert ids_res["ids"] == []

                # 7. Verify batch-delete (entry-only keeps files; delete_files=True deletes video + sidecars + empty dirs)
                media_root = tmp_path / "media"
                show_dir_1 = media_root / "library" / "anime" / "ShowOne (2026)" / "Season 01"
                show_dir_2 = media_root / "library" / "anime" / "ShowTwo (2026)" / "Season 01"
                show_dir_1.mkdir(parents=True)
                show_dir_2.mkdir(parents=True)
                ep1_video = show_dir_1 / "ShowOne - S01E01.mp4"
                ep1_video.write_bytes(b"video-1")
                ep2_video = show_dir_2 / "ShowTwo - S01E01.mp4"
                ep2_nfo = show_dir_2 / "ShowTwo - S01E01.nfo"
                ep2_thumb = show_dir_2 / "ShowTwo - S01E01-thumb.jpg"
                show2_tvnfo = show_dir_2.parent / "tvshow.nfo"
                ep2_video.write_bytes(b"video-2")
                ep2_nfo.write_text("<episodedetails/>", encoding="utf-8")
                ep2_thumb.write_bytes(b"jpg")
                show2_tvnfo.write_text("<tvshow/>", encoding="utf-8")

                # Attach ingested file_path records into series_episodes
                from app.models.catalog import EpisodeStatus, SeriesEpisode

                s400602 = next(s for s in all_series if s["bangumi_id"] == 400602)
                async with app.state.db.session_factory() as db_sess:
                    db_sess.add_all(
                        [
                            SeriesEpisode(
                                series_id=s400602["id"],
                                season=1,
                                ep_number=1,
                                ep_type=0,
                                status=EpisodeStatus.AVAILABLE,
                                file_path=str(ep1_video),
                            ),
                            SeriesEpisode(
                                series_id=s700002["id"],
                                season=1,
                                ep_number=1,
                                ep_type=0,
                                status=EpisodeStatus.AVAILABLE,
                                file_path=str(ep2_video),
                            ),
                        ]
                    )
                    await db_sess.commit()

                # 7a. Entry-only delete -> keeps ep1_video on disk
                del1 = (
                    await client.post(
                        "/api/series/batch-delete",
                        json={"series_ids": [s400602["id"]], "delete_files": False},
                    )
                ).json()
                assert del1["deleted_count"] == 1
                assert del1["deleted_files_count"] == 0
                assert ep1_video.exists()

                # 7b. Delete entry + files -> deletes ep2 video, sidecars, tvshow.nfo, and emptied ShowTwo dirs
                del2 = (
                    await client.post(
                        "/api/series/batch-delete",
                        json={"series_ids": [s700002["id"]], "delete_files": True},
                    )
                ).json()
                assert del2["deleted_count"] == 1
                assert del2["deleted_files_count"] == 4
                assert not ep2_video.exists()
                assert not ep2_nfo.exists()
                assert not show_dir_2.parent.exists()
                # Protected library/anime root and ShowOne untouched
                assert ep1_video.exists()
                assert (media_root / "library" / "anime").exists()

                # After deleting both, browse-ids sees both unsubscribed again
                ids_after = (await client.get("/api/catalog/browse-ids")).json()
                assert ids_after["total_unsubscribed"] == 2
                assert set(ids_after["ids"]) == {400602, 700002}


@pytest.mark.asyncio
async def test_two_tier_subgroup_locking_and_upgrade_with_subtitle_cleanup(tmp_path: Path) -> None:
    """Verify:
    1. Multi-source fallback allowed when no preferred subgroup is available yet.
    2. First-found top-priority preferred subgroup locks `series.locked_subgroup` uniformly.
    3. Preferred release upgrades existing fallback episode (conflict_policy='overwrite')
       and cleans up old fallback video + old external subtitles while keeping new subtitles."""
    media_root = tmp_path / "media"
    media_root.mkdir()
    archive_zip = _build_sample_archive_zip(tmp_path / "dump-tier.zip")

    wave1_rss = """<?xml version="1.0" encoding="utf-8"?>
    <rss version="2.0"><channel><title>DMHY</title>
      <item>
        <title>[ANi] 葬送的芙莉莲 - 01 [1080P][WEB-DL][CHT]</title>
        <link>https://share.dmhy.org/topics/view/301</link>
        <enclosure url="magnet:?xt=urn:btih:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" />
      </item>
      <item>
        <title>[RandomGroup] 葬送的芙莉莲 - 01 [1080P][BDRip][HEVC 10bit]</title>
        <link>https://share.dmhy.org/topics/view/302</link>
        <enclosure url="magnet:?xt=urn:btih:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb" />
      </item>
      <item>
        <title>[TSDM] 葬送的芙莉莲 - 02 [1080P][WEB-DL][CHS]</title>
        <link>https://share.dmhy.org/topics/view/303</link>
        <enclosure url="magnet:?xt=urn:btih:cccccccccccccccccccccccccccccccccccccccc" />
      </item>
    </channel></rss>"""

    wave2_rss = """<?xml version="1.0" encoding="utf-8"?>
    <rss version="2.0"><channel><title>DMHY</title>
      <item>
        <title>[Nekomoe] 葬送的芙莉莲 - 01 [1080P][WebRip][简日内封]</title>
        <link>https://share.dmhy.org/topics/view/304</link>
        <enclosure url="magnet:?xt=urn:btih:dddddddddddddddddddddddddddddddddddddddd" />
      </item>
      <item>
        <title>[LoliHouse] 葬送的芙莉莲 - 01 [1080P][WebRip][简繁内封]</title>
        <link>https://share.dmhy.org/topics/view/305</link>
        <enclosure url="magnet:?xt=urn:btih:eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee" />
      </item>
      <item>
        <title>[Nekomoe] 葬送的芙莉莲 - 02 [1080P][WebRip][简日内封]</title>
        <link>https://share.dmhy.org/topics/view/306</link>
        <enclosure url="magnet:?xt=urn:btih:ffffffffffffffffffffffffffffffffffffffff" />
      </item>
    </channel></rss>"""

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'tier.db'}",
        media_root=media_root,
        p115_auth_mode="cookie",
        p115_cookies="UID=1",
        p115_staging_cid=10000,
        p115_check_mount_readiness=False,
        anime_renamer_base_url="http://renamer.test/api",
        enable_scheduler=False,
    )
    fake_115 = FakeP115Client()
    downloader = P115Downloader(cfg, client=fake_115, task_list_cache_ttl=0.0)  # type: ignore[arg-type]

    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://api.bgm.tv/v0/subjects/400602").mock(
            return_value=httpx.Response(200, json={"id": 400602, "name": "葬送のフリーレン", "name_cn": "葬送的芙莉莲"})
        )
        dmhy_route = mock.get("https://share.dmhy.org/topics/rss/rss.xml").mock(
            return_value=httpx.Response(200, text=wave1_rss)
        )

        app = create_app(
            cfg,
            p115_downloader=downloader,
            renamer_engine=BuiltinRenamerEngine(cfg, meta_fetcher=fake_meta_fetcher),
            bgm_api_client=BangumiApiClient(cfg),
            archive_importer=BgmArchiveImporter(cfg),
            indexer_manager=IndexerManager(cfg),
        )
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                await client.post(
                    "/api/catalog/sync-archive",
                    params={"local_zip_path": str(archive_zip), "async_mode": False},
                )
                preset = (
                    await client.post(
                        "/api/presets",
                        json={
                            "name": "两级字幕组测试预设",
                            "downloader_type": "p115",
                            "transfer_mode": "move",
                            "preferred_subgroups": ["VCB-Studio", "LoliHouse", "Nekomoe"],
                            "fallback_subgroups": ["ANi", "TSDM"],
                        },
                    )
                ).json()
                assert preset["fallback_subgroups"] == ["ANi", "TSDM"]

                sub = (
                    await client.post(
                        "/api/series",
                        json={"bangumi_id": 400602, "preset_id": preset["id"], "season": 1},
                    )
                ).json()
                series_id = sub["id"]

                # Wave 1: Multi-source fallback grabs EP1(ANi) and EP2(TSDM); RandomGroup rejected; locked_subgroup stays ""
                res1 = (
                    await client.post(
                        f"/api/series/{series_id}/search-missing",
                        params={"channels": "dmhy", "dry_run": False},
                    )
                ).json()
                assert len(res1["grabbed"]) == 2
                by_ep1 = {g["episode_key"]: g for g in res1["grabbed"]}
                assert by_ep1[1]["subgroup"] == "ANi"
                assert by_ep1[1]["subgroup_tier"] == "fallback"
                assert by_ep1[2]["subgroup"] == "TSDM"
                assert by_ep1[2]["subgroup_tier"] == "fallback"
                assert res1["locked_subgroup"] == ""

                # Simulate EP1 fallback finished via built-in renamer with .mp4 + external subtitles (.sc.ass, .tc.ass)
                dl_root = media_root / "115" / "downloads" / "ani-radar"
                fb_dir = dl_root / "[ANi] Frieren - 01 [1080p]"
                fb_dir.mkdir(parents=True)
                (fb_dir / "[ANi] 葬送的芙莉莲 - 01 [1080p].mp4").write_bytes(b"old-fallback-video")
                (fb_dir / "[ANi] 葬送的芙莉莲 - 01 [1080p].sc.ass").write_text("old-sc-sub", encoding="utf-8")
                (fb_dir / "[ANi] 葬送的芙莉莲 - 01 [1080p].tc.ass").write_text("old-tc-sub", encoding="utf-8")

                ep1_task_id = by_ep1[1]["task_id"]
                ep1_task = (await client.get(f"/api/tasks/{ep1_task_id}")).json()
                fake_115.tasks[ep1_task["info_hash"]].update(
                    {"status": 2, "percentDone": 100, "file_id": 6001, "name": fb_dir.name}
                )
                fake_115.folders[10000] = [{"cid": 6001, "n": fb_dir.name}]
                p_fb = (await client.post(f"/api/tasks/{ep1_task_id}/poll")).json()
                assert p_fb["status"] == "done"

                season_dir = media_root / "115" / "library" / "anime" / "葬送的芙莉莲 (2023)" / "Season 01"
                old_mp4 = season_dir / "葬送的芙莉莲 - S01E01 [1080p].mp4"
                old_nfo = season_dir / "葬送的芙莉莲 - S01E01 [1080p].nfo"
                old_sub_sc = season_dir / "葬送的芙莉莲 - S01E01 [1080p].sc.ass"
                old_sub_tc = season_dir / "葬送的芙莉莲 - S01E01 [1080p].tc.ass"
                old_nfo.write_text("<episodedetails/>", encoding="utf-8")
                assert old_mp4.exists() and old_sub_sc.exists() and old_sub_tc.exists()

                # Wave 2: LoliHouse (idx 1) + Nekomoe (idx 2) appear
                # -> Locks `LoliHouse`, upgrades EP1 only, does NOT grab EP2 from Nekomoe!
                dmhy_route.mock(return_value=httpx.Response(200, text=wave2_rss))
                res2 = (
                    await client.post(
                        f"/api/series/{series_id}/search-missing",
                        params={"channels": "dmhy", "dry_run": False},
                    )
                ).json()
                assert res2["locked_subgroup"] == "LoliHouse"
                assert len(res2["grabbed"]) == 1
                upg = res2["grabbed"][0]
                assert upg["episode_key"] == 1
                assert upg["subgroup"] == "LoliHouse"
                assert upg["subgroup_tier"] == "preferred"
                assert upg["is_upgrade"] is True

                upg_task = (await client.get(f"/api/tasks/{upg['task_id']}")).json()
                assert upg_task["conflict_policy"] == "overwrite"
                assert upg_task["is_upgrade"] is True
                assert str(old_mp4) in upg_task["replaces_file_paths"]

                # Complete upgrade task through built-in renamer -> new .mkv + new .chs.ass
                upg_dir = dl_root / "[LoliHouse] Frieren - 01 [1080p]"
                upg_dir.mkdir(parents=True)
                (upg_dir / "[LoliHouse] 葬送的芙莉莲 - 01 [1080p].mkv").write_bytes(b"new-preferred-video")
                (upg_dir / "[LoliHouse] 葬送的芙莉莲 - 01 [1080p].chs.ass").write_text("new-chs-sub", encoding="utf-8")
                fake_115.tasks[upg_task["info_hash"]].update(
                    {"status": 2, "percentDone": 100, "file_id": 6002, "name": upg_dir.name}
                )
                fake_115.folders[10000] = [{"cid": 6002, "n": upg_dir.name}]
                p_upg = (await client.post(f"/api/tasks/{upg_task['id']}/poll")).json()
                assert p_upg["status"] == "done"

                new_mkv = season_dir / "葬送的芙莉莲 - S01E01 [1080p].mkv"
                new_sub_chs = season_dir / "葬送的芙莉莲 - S01E01 [1080p].chs.ass"

                # Verify old fallback video, old NFO, and old external subtitles are cleaned up; new files kept!
                assert not old_mp4.exists()
                assert not old_nfo.exists()
                assert not old_sub_sc.exists()
                assert not old_sub_tc.exists()
                assert new_mkv.exists()
                assert new_sub_chs.exists()

                detail_after = (await client.get(f"/api/series/{series_id}")).json()
                assert detail_after["series"]["locked_subgroup"] == "LoliHouse"
                ep1_after = next(e for e in detail_after["episodes"] if e["ep_number"] == 1)
                assert ep1_after["subgroup"] == "LoliHouse"
                assert ep1_after["subgroup_tier"] == "preferred"
                assert ep1_after["file_path"] == str(new_mkv)


@pytest.mark.asyncio
async def test_allow_any_fallback_precedence_and_upgrade(tmp_path: Path) -> None:
    """Verify allow_any_fallback option:
    - When False: unconfigured groups are rejected.
    - When True: configured fallback strictly beats unconfigured groups (even with higher score),
      unconfigured groups fill episodes missing both preferred & configured fallback (stored as 'fallback'),
      and later preferred releases upgrade them cleanly.
    """
    from app.services.parser.anime_parser import match_subgroup_tier

    rules_strict = {
        "preferred_subgroups": ["LoliHouse"],
        "fallback_subgroups": ["ANi"],
        "allow_any_fallback": False,
    }
    assert match_subgroup_tier("LoliHouse", rules_strict)[0] == "preferred"
    assert match_subgroup_tier("ANi", rules_strict)[0] == "fallback"
    assert match_subgroup_tier("RandomGroup", rules_strict)[0] == "rejected"

    rules_open = {**rules_strict, "allow_any_fallback": True}
    assert match_subgroup_tier("LoliHouse", rules_open)[0] == "preferred"
    assert match_subgroup_tier("ANi", rules_open)[0] == "fallback"
    assert match_subgroup_tier("RandomGroup", rules_open)[0] == "fallback_any"

    archive_zip = _build_sample_archive_zip(tmp_path / "dump-anyfb.zip")
    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'anyfb.db'}",
        media_root=tmp_path / "media",
        p115_auth_mode="cookie",
        p115_cookies="UID=1",
        p115_staging_cid=10000,
        p115_check_mount_readiness=False,
        anime_renamer_base_url="http://anime-renamer:8080/api",
        webhook_base_url="http://ani-radar:8000",
        enable_scheduler=False,
    )
    fake_115 = FakeP115Client()
    downloader = P115Downloader(cfg, client=fake_115, task_list_cache_ttl=0.0)  # type: ignore[arg-type]

    wave1_rss = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>DMHY</title>
      <item>
        <title>[ANi] 葬送的芙莉莲 - 01 [1080P][Baha][WEB-DL][CHS]</title>
        <guid>anyfb-ani-01</guid>
        <enclosure url="magnet:?xt=urn:btih:1010101010101010101010101010101010101010" type="application/x-bittorrent" />
      </item>
      <item>
        <title>[RandomGroup] 葬送的芙莉莲 - 01 [2160P][WEB-DL][简日双语]</title>
        <guid>anyfb-rand-01</guid>
        <enclosure url="magnet:?xt=urn:btih:2020202020202020202020202020202020202020" type="application/x-bittorrent" />
      </item>
      <item>
        <title>[RandomGroup] 葬送的芙莉莲 - 02 [1080P][WEB-DL][CHS]</title>
        <guid>anyfb-rand-02</guid>
        <enclosure url="magnet:?xt=urn:btih:3030303030303030303030303030303030303030" type="application/x-bittorrent" />
      </item>
    </channel></rss>
    """
    wave2_rss = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>DMHY</title>
      <item>
        <title>[LoliHouse] 葬送的芙莉莲 - 02 [WebRip 1080p][简繁内封字幕]</title>
        <guid>anyfb-loli-02</guid>
        <enclosure url="magnet:?xt=urn:btih:4040404040404040404040404040404040404040" type="application/x-bittorrent" />
      </item>
    </channel></rss>
    """

    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://api.bgm.tv/v0/subjects/400602").mock(
            return_value=httpx.Response(200, json={"id": 400602, "name": "葬送のフリーレン", "name_cn": "葬送的芙莉莲"})
        )
        dmhy_route = mock.get("https://share.dmhy.org/topics/rss/rss.xml").mock(
            return_value=httpx.Response(200, text=wave1_rss)
        )

        app = create_app(
            cfg,
            p115_downloader=downloader,
            renamer_engine=BuiltinRenamerEngine(cfg, meta_fetcher=fake_meta_fetcher),
            bgm_api_client=BangumiApiClient(cfg),
            archive_importer=BgmArchiveImporter(cfg),
            indexer_manager=IndexerManager(cfg),
        )
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                await client.post(
                    "/api/catalog/sync-archive",
                    params={"local_zip_path": str(archive_zip), "async_mode": False},
                )
                preset = (
                    await client.post(
                        "/api/presets",
                        json={
                            "name": "允许任意兜底测试预设",
                            "downloader_type": "p115",
                            "transfer_mode": "move",
                            "preferred_subgroups": ["LoliHouse"],
                            "fallback_subgroups": ["ANi"],
                            "allow_any_fallback": True,
                        },
                    )
                ).json()
                assert preset["allow_any_fallback"] is True

                sub = (
                    await client.post(
                        "/api/series",
                        json={"bangumi_id": 400602, "preset_id": preset["id"], "season": 1},
                    )
                ).json()
                series_id = sub["id"]

                # Wave 1: EP1 chooses configured fallback ANi over higher-res RandomGroup;
                # EP2 falls back to RandomGroup (stored as 'fallback').
                res1 = (
                    await client.post(
                        f"/api/series/{series_id}/search-missing",
                        params={"channels": "dmhy", "dry_run": False},
                    )
                ).json()
                by_ep = {g["episode_key"]: g for g in res1["grabbed"]}
                assert by_ep[1]["subgroup"] == "ANi"
                assert by_ep[1]["subgroup_tier"] == "fallback"
                assert by_ep[2]["subgroup"] == "RandomGroup"
                assert by_ep[2]["subgroup_tier"] == "fallback"
                assert res1["locked_subgroup"] == ""

                # Wave 2: Preferred LoliHouse arrives for EP2 -> locks & upgrades RandomGroup EP2!
                dmhy_route.mock(return_value=httpx.Response(200, text=wave2_rss))
                res2 = (
                    await client.post(
                        f"/api/series/{series_id}/search-missing",
                        params={"channels": "dmhy", "dry_run": False},
                    )
                ).json()
                assert res2["locked_subgroup"] == "LoliHouse"
                assert len(res2["grabbed"]) == 1
                assert res2["grabbed"][0]["episode_key"] == 2
                assert res2["grabbed"][0]["subgroup"] == "LoliHouse"
                assert res2["grabbed"][0]["subgroup_tier"] == "preferred"
                assert res2["grabbed"][0]["is_upgrade"] is True


@pytest.mark.asyncio
async def test_bd_upgrade_multi_rank_backoff_and_qb_cleanup(tmp_path: Path) -> None:
    """End-to-end verification of:
    1. Stepped backoff intervals by work age & empty checks.
    2. Full-season batch only (rejects single-ep BD and partial Vol.1 01-03).
    3. Keyword constraints with '|' OR syntax.
    4. `bd_only` old-anime mode skips WEB grabbing.
    5. Multi-rank BD upgrade: WEB -> LoliHouse BD (rank 1) -> VCB-Studio BD (rank 0, completed),
       sending rule's `workflow_preset_id`, cleaning up stale subtitles/videos, and deleting
       old qBittorrent torrents with `deleteFiles=true` after Anime Renamer confirms done.
    """
    from datetime import datetime, timezone

    from app.services.indexers.bd_scanner import compute_bd_backoff_days
    from app.services.parser.anime_parser import match_bd_release, parse_anime_title

    now_ref = datetime(2026, 12, 11, tzinfo=timezone.utc)
    assert compute_bd_backoff_days(air_date="2026-04-01", empty_checks=0, has_lower_bd=False, now=now_ref) == 3
    assert compute_bd_backoff_days(air_date="2026-04-01", empty_checks=2, has_lower_bd=False, now=now_ref) == 6
    assert compute_bd_backoff_days(air_date="2026-04-01", empty_checks=0, has_lower_bd=True, now=now_ref) == 7
    assert compute_bd_backoff_days(air_date="2023-04-01", empty_checks=0, has_lower_bd=False, now=now_ref) == 30
    assert compute_bd_backoff_days(air_date="2018-04-01", empty_checks=0, has_lower_bd=False, now=now_ref) == 90
    assert compute_bd_backoff_days(air_date="2018-04-01", empty_checks=10, has_lower_bd=False, max_backoff_days=60, now=now_ref) == 60

    rule_sample = {
        "preferred_subgroups": ["VCB-Studio", "LoliHouse", "ReinForce"],
        "allow_any_fallback": False,
        "include_keywords": ["简|繁|CHS|CHT|字幕"],
        "exclude_keywords": ["生肉", "720p"],
        "preferred_resolutions": ["1080p", "2160p"],
    }
    # Reject single ep, partial vol, and raw without subtitle keyword
    p_single = parse_anime_title("[VCB-Studio] Frieren - 01 [BDRip 1080p][CHS]")
    assert match_bd_release("[VCB-Studio] Frieren - 01 [BDRip 1080p][CHS]", p_single, rule_sample, total_episodes=12)[0] is False
    p_vol = parse_anime_title("[VCB-Studio] Frieren [01-03][BDRip 1080p][CHS]")
    assert match_bd_release("[VCB-Studio] Frieren [01-03][BDRip 1080p][CHS]", p_vol, rule_sample, total_episodes=12)[0] is False
    p_raw = parse_anime_title("[VCB-Studio] Frieren [01-12 Fin][BDRip 1080p]")
    assert match_bd_release("[VCB-Studio] Frieren [01-12 Fin][BDRip 1080p]", p_raw, rule_sample, total_episodes=12)[0] is False
    # Accept full batch with CHS
    p_ok = parse_anime_title("[LoliHouse] Frieren [01-12 合集][BDRip 1080p][简繁内封字幕]")
    ok, rank, grp, _, _ = match_bd_release(
        "[LoliHouse] Frieren [01-12 合集][BDRip 1080p][简繁内封字幕]",
        p_ok,
        rule_sample,
        total_episodes=12,
    )
    assert ok is True and rank == 1 and grp == "LoliHouse"

    # Full closed-loop HTTP test with qBittorrent deletion + multi-rank BD wash
    media_root = tmp_path / "media"
    media_root.mkdir()
    archive_zip = _build_sample_archive_zip(tmp_path / "dump-bd.zip")

    old_web_hash = "1111111111111111111111111111111111111111"
    loli_bd_hash = "2222222222222222222222222222222222222222"
    vcb_bd_hash = "3333333333333333333333333333333333333333"

    wave1_bd_rss = f"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>DMHY</title>
      <item>
        <title>[LoliHouse] 葬送的芙莉莲 [01-28 合集][BDRip 1080p][简繁内封字幕]</title>
        <guid>bd-loli-batch</guid>
        <enclosure url="magnet:?xt=urn:btih:{loli_bd_hash}" type="application/x-bittorrent" />
      </item>
      <item>
        <title>[ReinForce] 葬送的芙莉莲 [01-28 Fin][BDRip 1080p][CHS]</title>
        <guid>bd-rf-batch</guid>
        <enclosure url="magnet:?xt=urn:btih:4444444444444444444444444444444444444444" type="application/x-bittorrent" />
      </item>
    </channel></rss>"""

    wave2_bd_rss = f"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>DMHY</title>
      <item>
        <title>[VCB-Studio] 葬送的芙莉莲 [01-28 Complete][BDRip 1080p][简日双语字幕]</title>
        <guid>bd-vcb-batch</guid>
        <enclosure url="magnet:?xt=urn:btih:{vcb_bd_hash}" type="application/x-bittorrent" />
      </item>
    </channel></rss>"""

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'bd.db'}",
        media_root=media_root,
        qb_base_url="http://qb.test:8080",
        qb_username="admin",
        qb_password="pwd",
        qb_save_path="/downloads/ani-radar",
        qb_relative_path="downloads/ani-radar",
        renamer_scraper_enabled=False,
        enable_scheduler=False,
    )

    dl_dir = media_root / "downloads" / "ani-radar"
    web_src = dl_dir / "[ANi] 葬送的芙莉莲 - 01 [1080p].mp4"
    web_sub = dl_dir / "[ANi] 葬送的芙莉莲 - 01 [1080p].sc.ass"
    loli_dir = dl_dir / "[LoliHouse] Frieren BD"
    vcb_dir = dl_dir / "[VCB-Studio] Frieren BD"
    loli_dir.mkdir(parents=True)
    vcb_dir.mkdir(parents=True)
    web_src.write_bytes(b"old-web")
    web_sub.write_text("old-web-sub", encoding="utf-8")
    (loli_dir / "[LoliHouse] 葬送的芙莉莲 - 01 [BDRip 1080p].mkv").write_bytes(b"loli-bd")
    (loli_dir / "[LoliHouse] 葬送的芙莉莲 - 01 [BDRip 1080p].chs.ass").write_text("loli-sub", encoding="utf-8")
    (vcb_dir / "[VCB-Studio] 葬送的芙莉莲 - 01 [BDRip 1080p HEVC].mkv").write_bytes(b"vcb-bd")

    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://api.bgm.tv/v0/subjects/400602").mock(
            return_value=httpx.Response(
                200,
                json={"id": 400602, "name": "葬送のフリーレン", "name_cn": "葬送的芙莉莲", "date": "2023-09-29"},
            )
        )
        mock.post("http://qb.test:8080/api/v2/auth/login").mock(
            return_value=httpx.Response(204, headers={"Set-Cookie": "QBT_SID_8080=sid-bd"})
        )
        mock.post("http://qb.test:8080/api/v2/torrents/add").mock(
            return_value=httpx.Response(200, text="Ok.")
        )

        def _qb_info(request: httpx.Request) -> httpx.Response:
            h = request.url.params.get("hashes", "")
            if h == old_web_hash:
                return httpx.Response(
                    200,
                    json=[
                        {
                            "hash": old_web_hash,
                            "name": web_src.name,
                            "state": "stalledUP",
                            "progress": 1.0,
                            "save_path": "/downloads/ani-radar",
                            "content_path": f"/downloads/ani-radar/{web_src.name}",
                        }
                    ],
                )
            if h == loli_bd_hash:
                return httpx.Response(
                    200,
                    json=[
                        {
                            "hash": loli_bd_hash,
                            "name": loli_dir.name,
                            "state": "stalledUP",
                            "progress": 1.0,
                            "save_path": "/downloads/ani-radar",
                            "content_path": f"/downloads/ani-radar/{loli_dir.name}",
                        }
                    ],
                )
            return httpx.Response(
                200,
                json=[
                    {
                        "hash": vcb_bd_hash,
                        "name": vcb_dir.name,
                        "state": "stalledUP",
                        "progress": 1.0,
                        "save_path": "/downloads/ani-radar",
                        "content_path": f"/downloads/ani-radar/{vcb_dir.name}",
                    }
                ],
            )

        mock.get("http://qb.test:8080/api/v2/torrents/info").mock(side_effect=_qb_info)
        qb_delete_route = mock.post("http://qb.test:8080/api/v2/torrents/delete").mock(
            return_value=httpx.Response(200, text="")
        )
        dmhy_route = mock.get("https://share.dmhy.org/topics/rss/rss.xml").mock(
            return_value=httpx.Response(200, text=wave1_bd_rss)
        )

        app = create_app(
            cfg,
            renamer_engine=BuiltinRenamerEngine(cfg, meta_fetcher=fake_meta_fetcher),
        )
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                await client.post(
                    "/api/catalog/sync-archive",
                    params={"local_zip_path": str(archive_zip), "async_mode": False},
                )

                # 1. Create BD upgrade rule with independent qB + naming_preset_id + delete old qB
                bd_rule = (
                    await client.post(
                        "/api/bd-rules",
                        json={
                            "name": "终极 BD 洗版",
                            "preferred_subgroups": ["VCB-Studio", "LoliHouse", "ReinForce"],
                            "allow_any_fallback": False,
                            "include_keywords": ["简|繁|CHS|CHT|字幕"],
                            "exclude_keywords": ["生肉"],
                            "channels": ["dmhy"],
                            "downloader_type": "qbittorrent",
                            "transfer_mode": "hardlink",
                            "target_dir": "library/bd",
                            "naming_preset_id": "preset-technical",
                            "delete_old_qb_torrents": True,
                            "max_backoff_days": 90,
                        },
                    )
                ).json()

                # 2. Create `bd_only` preset bound to this BD rule & subscribe old anime
                preset = (
                    await client.post(
                        "/api/presets",
                        json={
                            "name": "老番仅收BD",
                            "downloader_type": "qbittorrent",
                            "transfer_mode": "hardlink",
                            "subscribe_mode": "bd_only",
                            "bd_upgrade_rule_id": bd_rule["id"],
                        },
                    )
                ).json()
                assert preset["subscribe_mode"] == "bd_only"

                sub = (
                    await client.post(
                        "/api/series",
                        json={"bangumi_id": 400602, "preset_id": preset["id"], "season": 1},
                    )
                ).json()
                series_id = sub["id"]
                assert sub["bd_status"] == "searching"

                # Verify `bd_only` skips WEB search-missing
                skip_web = (await client.post(f"/api/series/{series_id}/search-missing")).json()
                assert skip_web["grabbed"] == [] and "BD" in skip_web.get("skipped_reason", "")

                # Simulate an earlier qB WEB ingest on EP1 via built-in renamer
                web_task = (
                    await client.post(
                        "/api/indexers/grab",
                        json={
                            "series_id": series_id,
                            "title": "[ANi] 葬送的芙莉莲 - 01 [WEB-DL]",
                            "magnet_url": f"magnet:?xt=urn:btih:{old_web_hash}",
                        },
                    )
                ).json()
                p_web = (await client.post(f"/api/tasks/{web_task['id']}/poll")).json()
                assert p_web["status"] == "done"
                old_web_mp4 = Path(
                    next(t["target_path"] for t in p_web["ingested_targets"] if t["category"] == "video")
                )
                old_web_sub = Path(
                    next(t["target_path"] for t in p_web["ingested_targets"] if t["category"] == "subtitle")
                )
                assert old_web_mp4.exists() and old_web_sub.exists()

                # 3. Wave 1 BD scan -> picks LoliHouse (rank 1) over ReinForce (rank 2)
                bd_res1 = (await client.post(f"/api/series/{series_id}/search-bd")).json()
                assert bd_res1["status"] == "grabbed"
                assert bd_res1["grabbed"]["subgroup"] == "LoliHouse"
                assert bd_res1["grabbed"]["bd_subgroup_rank"] == 1
                loli_task_id = bd_res1["grabbed"]["task_id"]

                # Poll -> built-in renamer uses BD rule's naming_preset_id ("preset-technical"),
                # cleans up old WEB file + subtitle, AND deletes old_web_hash in qB!
                p_loli = (await client.post(f"/api/tasks/{loli_task_id}/poll")).json()
                assert p_loli["status"] == "done"
                assert p_loli["naming_preset_id"] == "preset-technical"
                loli_mkv = Path(
                    next(t["target_path"] for t in p_loli["ingested_targets"] if t["category"] == "video")
                )
                loli_sub = Path(
                    next(t["target_path"] for t in p_loli["ingested_targets"] if t["category"] == "subtitle")
                )
                assert "[LoliHouse]" in loli_mkv.name
                assert not old_web_mp4.exists()
                assert not old_web_sub.exists()
                assert loli_mkv.exists() and loli_sub.exists()
                assert qb_delete_route.call_count == 1
                del_body1 = qb_delete_route.calls.last.request.read().decode("utf-8")
                assert old_web_hash in del_body1 and "deleteFiles=true" in del_body1

                det1 = (await client.get(f"/api/series/{series_id}")).json()
                assert det1["series"]["bd_status"] == "upgradable"
                assert det1["series"]["bd_subgroup"] == "LoliHouse"
                assert det1["series"]["bd_subgroup_rank"] == 1
                assert det1["episodes"][0]["source_tier"] == "bd"

                # 4. Wave 2: VCB-Studio (rank 0) arrives -> upgrades LoliHouse BD -> completed + deletes LoliHouse qB torrent!
                dmhy_route.mock(return_value=httpx.Response(200, text=wave2_bd_rss))
                bd_res2 = (await client.post(f"/api/series/{series_id}/search-bd")).json()
                assert bd_res2["status"] == "grabbed"
                assert bd_res2["grabbed"]["subgroup"] == "VCB-Studio"
                assert bd_res2["grabbed"]["bd_subgroup_rank"] == 0
                vcb_task_id = bd_res2["grabbed"]["task_id"]

                p_vcb = (await client.post(f"/api/tasks/{vcb_task_id}/poll")).json()
                assert p_vcb["status"] == "done"
                vcb_mkv = Path(
                    next(t["target_path"] for t in p_vcb["ingested_targets"] if t["category"] == "video")
                )
                assert "[VCB-Studio]" in vcb_mkv.name
                assert not loli_mkv.exists()
                assert not loli_sub.exists()
                assert vcb_mkv.exists()
                assert qb_delete_route.call_count == 2
                del_body2 = qb_delete_route.calls.last.request.read().decode("utf-8")
                assert loli_bd_hash in del_body2 and "deleteFiles=true" in del_body2

                det2 = (await client.get(f"/api/series/{series_id}")).json()
                assert det2["series"]["bd_status"] == "completed"
                assert det2["series"]["bd_subgroup"] == "VCB-Studio"
                assert det2["series"]["bd_subgroup_rank"] == 0
                assert det2["series"]["bd_next_check_at"] is None

                # 5. Verify hide_subscribed catalog filter, batch-update series, and terminal task cleanup
                browse_all = (await client.get("/api/catalog/browse")).json()
                assert browse_all["total"] >= 1
                browse_unsub = (
                    await client.get("/api/catalog/browse", params={"hide_subscribed": True})
                ).json()
                assert all(it["id"] != 400602 for it in browse_unsub["items"])

                bu_res = (
                    await client.post(
                        "/api/series/batch-update",
                        json={
                            "series_ids": [series_id],
                            "monitored": False,
                            "downloader_type": "p115",
                        },
                    )
                ).json()
                assert bu_res["updated_count"] == 1
                det3 = (await client.get(f"/api/series/{series_id}")).json()
                assert det3["series"]["monitored"] is False
                assert det3["series"]["downloader_type"] == "p115"

                clean_res = (await client.delete("/api/tasks/cleanup", params={"scope": "done"})).json()
                assert clean_res["deleted_count"] >= 1


@pytest.mark.asyncio
async def test_subgroup_registry_alias_merging_pinyin_and_rss_harvesting(tmp_path: Path) -> None:
    """Verify canonical alias merging, pinyin generation, alias-aware matcher,
    and passive harvesting from indexer searches into /api/indexers/subgroups."""
    from app.services.parser.anime_parser import match_subgroup_tier
    from app.services.parser.subgroups import canonicalize_subgroup, compute_pinyin_keys

    # 1. Alias merging & cross-alias matching
    assert canonicalize_subgroup("Nekomoe kissaten") == "喵萌奶茶屋"
    assert canonicalize_subgroup("SumiSora") == "澄空学园"
    assert canonicalize_subgroup("VCB-S") == "VCB-Studio"
    tier, matched, rank = match_subgroup_tier(
        "Nekomoe kissaten", {"preferred_subgroups": ["喵萌奶茶屋"]}
    )
    assert tier == "preferred" and matched == "喵萌奶茶屋" and rank == 0

    py, init = compute_pinyin_keys("喵萌奶茶屋", ("Nekomoe kissaten",))
    assert "miaomengnaichawu" in py and "mmncw" in init

    # 2. Passive harvesting via /api/indexers/search -> /api/indexers/subgroups
    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>DMHY</title>
      <item>
        <title>[Nekomoe kissaten&amp;LoliHouse] 葬送的芙莉莲 - 01 [1080P][CHS]</title>
        <guid>sg-1</guid>
        <enclosure url="magnet:?xt=urn:btih:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" type="application/x-bittorrent" />
      </item>
      <item>
        <title>[星尘新锐字幕组] 葬送的芙莉莲 - 02 [1080P][CHS]</title>
        <guid>sg-2</guid>
        <enclosure url="magnet:?xt=urn:btih:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb" type="application/x-bittorrent" />
      </item>
      <item>
        <title>[1080P] 葬送的芙莉莲 - 03 [WEB-DL]</title>
        <guid>sg-3</guid>
        <enclosure url="magnet:?xt=urn:btih:cccccccccccccccccccccccccccccccccccccccc" type="application/x-bittorrent" />
      </item>
    </channel></rss>"""

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'subgroups.db'}",
        media_root=tmp_path / "media",
        enable_scheduler=False,
    )

    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://share.dmhy.org/topics/rss/rss.xml").mock(
            return_value=httpx.Response(200, text=rss_xml)
        )
        app = create_app(cfg)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                await client.get("/api/indexers/search", params={"q": "芙莉莲", "channels": "dmhy"})

                sub_res = (await client.get("/api/indexers/subgroups", params={"scope": "web"})).json()
                names = [it["name"] for it in sub_res["items"]]
                # Merged: Nekomoe kissaten does NOT appear as a duplicate entry
                assert "喵萌奶茶屋" in names
                assert "Nekomoe kissaten" not in names
                # Harvested brand-new Chinese group gets pinyin & initials automatically!
                assert "星尘新锐字幕组" in names
                new_grp = next(it for it in sub_res["items"] if it["name"] == "星尘新锐字幕组")
                assert new_grp["source"] == "discovered"
                assert "xingchen" in new_grp["pinyin"]
                assert "xcxr" in new_grp["initials"]
                # Noise tag rejected
                assert "1080P" not in names


@pytest.mark.asyncio
async def test_targeted_preferred_search_and_v2_revision_upgrade(tmp_path: Path) -> None:
    """Verify:
    1. parse_anime_title accurately extracts v2/v3 release revision numbers.
    2. When general search misses earlier episodes of the preferred subgroup (crowded out by
       other groups), targeted "<title> <preferred_subgroup>" follow-up finds them instead of
       falling back to a fallback subgroup.
    3. When both v1 and v2 exist, v2 is picked immediately; when v2 arrives later for an
       already-grabbed preferred v1 episode, it triggers `upgrade_kind='version'`; fallback v2
       NEVER downgrades an existing preferred v1 episode.
    4. Series detail endpoint includes Bangumi `summary`.
    """
    p1 = parse_anime_title("[LoliHouse] 某暗部的少女共栖 - 06v2 [WebRip 1080p HEVC-10bit AAC]")
    assert p1.episode == 6 and p1.version == 2
    p2 = parse_anime_title("[喵萌奶茶屋][葬送的芙莉莲][01v3][1080p]")
    assert p2.episode == 1 and p2.version == 3
    p3 = parse_anime_title("[LoliHouse] 葬送的芙莉莲 S01E02v2 [1080p]")
    assert p3.episode == 2 and p3.version == 2
    p4 = parse_anime_title("[LoliHouse] 葬送的芙莉莲 - 01 [WebRip 1080p]")
    assert p4.episode == 1 and p4.version == 1

    media_root = tmp_path / "media"
    media_root.mkdir()
    archive_zip = _build_sample_archive_zip(tmp_path / "dump-v2.zip")

    # General query only returns fallback for EP 01 and preferred (both v1 & v2!) for EP 02
    general_rss = """<?xml version="1.0" encoding="utf-8"?>
    <rss version="2.0"><channel><title>DMHY</title>
      <item>
        <title>[ANi] 葬送的芙莉莲 - 01 [1080P][WEB-DL][CHS]</title>
        <link>https://share.dmhy.org/topics/view/801</link>
        <enclosure url="magnet:?xt=urn:btih:1111111111111111111111111111111111111101" />
      </item>
      <item>
        <title>[LoliHouse] 葬送的芙莉莲 - 02 [WebRip 1080p][简繁内封]</title>
        <link>https://share.dmhy.org/topics/view/802</link>
        <enclosure url="magnet:?xt=urn:btih:1111111111111111111111111111111111111102" />
      </item>
      <item>
        <title>[LoliHouse] 葬送的芙莉莲 - 02v2 [WebRip 1080p][简繁内封]</title>
        <link>https://share.dmhy.org/topics/view/803</link>
        <enclosure url="magnet:?xt=urn:btih:1111111111111111111111111111111111111103" />
      </item>
    </channel></rss>"""

    # Targeted "<title> LoliHouse" query finds LoliHouse EP 01 (v1) that fell off general results!
    targeted_rss = """<?xml version="1.0" encoding="utf-8"?>
    <rss version="2.0"><channel><title>DMHY</title>
      <item>
        <title>[LoliHouse] 葬送的芙莉莲 - 01 [WebRip 1080p][简繁内封]</title>
        <link>https://share.dmhy.org/topics/view/804</link>
        <enclosure url="magnet:?xt=urn:btih:1111111111111111111111111111111111111104" />
      </item>
      <item>
        <title>[LoliHouse] 葬送的芙莉莲 - 02v2 [WebRip 1080p][简繁内封]</title>
        <link>https://share.dmhy.org/topics/view/803</link>
        <enclosure url="magnet:?xt=urn:btih:1111111111111111111111111111111111111103" />
      </item>
    </channel></rss>"""

    # Later wave: ANi releases 01v2 (must NOT replace preferred LoliHouse 01!)
    # and LoliHouse releases 01v2 (MUST trigger version upgrade!)
    wave2_rss = """<?xml version="1.0" encoding="utf-8"?>
    <rss version="2.0"><channel><title>DMHY</title>
      <item>
        <title>[ANi] 葬送的芙莉莲 - 01v2 [1080P][WEB-DL][CHS]</title>
        <link>https://share.dmhy.org/topics/view/805</link>
        <enclosure url="magnet:?xt=urn:btih:1111111111111111111111111111111111111105" />
      </item>
      <item>
        <title>[LoliHouse] 葬送的芙莉莲 - 01v2 [WebRip 1080p][简繁内封]</title>
        <link>https://share.dmhy.org/topics/view/806</link>
        <enclosure url="magnet:?xt=urn:btih:1111111111111111111111111111111111111106" />
      </item>
    </channel></rss>"""

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'v2.db'}",
        media_root=media_root,
        p115_auth_mode="cookie",
        p115_cookies="UID=1",
        p115_staging_cid=10000,
        p115_check_mount_readiness=False,
        enable_scheduler=False,
    )
    fake_115 = FakeP115Client()
    downloader = P115Downloader(cfg, client=fake_115, task_list_cache_ttl=0.0)  # type: ignore[arg-type]

    phase = {"wave": 1}

    def dmhy_handler(request: httpx.Request) -> httpx.Response:
        kw = request.url.params.get("keyword", "")
        if phase["wave"] == 2:
            return httpx.Response(200, text=wave2_rss)
        if "LoliHouse" in kw:
            return httpx.Response(200, text=targeted_rss)
        return httpx.Response(200, text=general_rss)

    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://share.dmhy.org/topics/rss/rss.xml").mock(side_effect=dmhy_handler)
        app = create_app(
            cfg,
            p115_downloader=downloader,
            renamer_engine=BuiltinRenamerEngine(cfg, meta_fetcher=fake_meta_fetcher),
            bgm_api_client=BangumiApiClient(cfg),
            archive_importer=BgmArchiveImporter(cfg),
            indexer_manager=IndexerManager(cfg),
        )
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                await client.post(
                    "/api/catalog/sync-archive",
                    params={"local_zip_path": str(archive_zip), "async_mode": False},
                )
                sub = (
                    await client.post(
                        "/api/series",
                        json={
                            "bangumi_id": 400602,
                            "filter_rules": {
                                "preferred_subgroups": ["LoliHouse"],
                                "fallback_subgroups": ["ANi"],
                                "channels": ["dmhy"],
                            },
                        },
                    )
                ).json()
                sid = sub["id"]

                # Detail endpoint returns Bangumi summary
                detail0 = (await client.get(f"/api/series/{sid}")).json()
                assert "打倒魔王" in detail0["series"]["summary"]

                # Wave 1: missing search runs targeted LoliHouse follow-up!
                # EP 01 gets LoliHouse v1 (NOT ANi fallback), EP 02 gets LoliHouse v2 directly!
                res1 = (await client.post(f"/api/series/{sid}/search-missing")).json()
                assert any("LoliHouse" in q for q in res1["searched_queries"])
                grabbed_by_ep = {g["episode_key"]: g for g in res1["grabbed"]}
                assert grabbed_by_ep[1]["subgroup"] == "LoliHouse"
                assert grabbed_by_ep[1]["version"] == 1
                assert grabbed_by_ep[2]["subgroup"] == "LoliHouse"
                assert grabbed_by_ep[2]["version"] == 2

                # Wave 2: LoliHouse 01v2 arrives -> triggers revision upgrade!
                phase["wave"] = 2
                res2 = (await client.post(f"/api/series/{sid}/search-missing")).json()
                assert len(res2["grabbed"]) == 1
                upg = res2["grabbed"][0]
                assert upg["episode_key"] == 1
                assert upg["subgroup"] == "LoliHouse"
                assert upg["version"] == 2
                assert upg["is_upgrade"] is True
                assert upg["upgrade_kind"] == "version"

                # Episode record now reflects release_version == 2
                detail_after = (await client.get(f"/api/series/{sid}")).json()
                ep1 = next(e for e in detail_after["episodes"] if e["ep_number"] == 1)
                assert ep1["release_version"] == 2


@pytest.mark.asyncio
async def test_library_file_verification_mount_guard_episode_reset_and_task_delete(
    tmp_path: Path,
) -> None:
    """Verify:
    1. Mount-drop guard skips verification when target root is missing (never wipes library).
    2. Manually deleted ingested file is detected via grouped scandir -> episode reset to
       missing, SeenRelease cleared, intact episode preserved.
    3. Single-episode reset endpoint resets status & clears SeenRelease.
    4. Deleting a failed/non-done task reverts orphaned `grabbed` episodes back to `missing`.
    """
    media_root = tmp_path / "media"
    media_root.mkdir()
    archive_zip = _build_sample_archive_zip(tmp_path / "dump-verify.zip")

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'verify.db'}",
        media_root=media_root,
        p115_staging_cid=10000,
        p115_default_target_dir="115/library/anime",
        enable_scheduler=False,
    )
    fake_115 = FakeP115Client()
    downloader = P115Downloader(cfg, client=fake_115, task_list_cache_ttl=0.0)  # type: ignore[arg-type]

    app = create_app(
        cfg,
        p115_downloader=downloader,
        renamer_engine=BuiltinRenamerEngine(cfg, meta_fetcher=fake_meta_fetcher),
        bgm_api_client=BangumiApiClient(cfg),
        archive_importer=BgmArchiveImporter(cfg),
        indexer_manager=IndexerManager(cfg),
    )

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            await client.post(
                "/api/catalog/sync-archive",
                params={"local_zip_path": str(archive_zip), "async_mode": False},
            )
            sub = (await client.post("/api/series", json={"bangumi_id": 400602})).json()
            sid = sub["id"]

            # Seed EP 01 & EP 02 as available under 115/library/anime, EP 03 as grabbed
            show_dir = media_root / "115" / "library" / "anime" / "葬送的芙莉莲 (2023)" / "Season 01"
            ep1_file = show_dir / "葬送的芙莉莲 - S01E01.mkv"
            ep2_file = show_dir / "葬送的芙莉莲 - S01E02.mkv"

            async with app.state.db.session_factory() as db_sess:
                from sqlalchemy import select as sa_select
                from app.models.catalog import EpisodeStatus, SeenRelease, SeriesEpisode
                from app.models.task import DownloadTask, TaskStatus

                eps = list(
                    (
                        await db_sess.execute(
                            sa_select(SeriesEpisode).where(SeriesEpisode.series_id == sid)
                        )
                    )
                    .scalars()
                    .all()
                )
                ep_map = {e.ep_number: e for e in eps}
                ep_map[1].status = EpisodeStatus.AVAILABLE
                ep_map[1].file_path = str(ep1_file)
                ep_map[1].subgroup = "LoliHouse"
                ep_map[1].subgroup_tier = "preferred"

                ep_map[2].status = EpisodeStatus.AVAILABLE
                ep_map[2].file_path = str(ep2_file)
                ep_map[2].subgroup = "LoliHouse"
                ep_map[2].subgroup_tier = "preferred"

                # Failed task + grabbed EP 03 (if we had EP 03, use EP 02 later; here test EP 01/02)
                db_sess.add(
                    SeenRelease(
                        guid="verify-ep1",
                        info_hash="aa" * 20,
                        indexer_name="dmhy",
                        title="[LoliHouse] 葬送的芙莉莲 - 01 [1080p]",
                        download_url="magnet:?xt=urn:btih:" + "aa" * 20,
                        series_id=sid,
                        task_id="task-ep1",
                        grabbed=True,
                    )
                )
                db_sess.add(
                    SeenRelease(
                        guid="verify-ep2",
                        info_hash="bb" * 20,
                        indexer_name="dmhy",
                        title="[LoliHouse] 葬送的芙莉莲 - 02 [1080p]",
                        download_url="magnet:?xt=urn:btih:" + "bb" * 20,
                        series_id=sid,
                        task_id="task-ep2",
                        grabbed=True,
                    )
                )
                await db_sess.commit()

            # 1. Mount root does not exist yet -> verify-files MUST skip and NOT wipe episodes!
            v0 = (await client.post("/api/series/verify-files")).json()
            assert v0["missing_reset_count"] == 0
            assert len(v0["skipped_roots"]) == 1
            d0 = (await client.get(f"/api/series/{sid}")).json()
            assert all(e["status"] == "available" for e in d0["episodes"] if e["ep_number"] in (1, 2))

            # 2. Mount root exists with ONLY EP 02 on disk (EP 01 manually deleted!)
            show_dir.mkdir(parents=True, exist_ok=True)
            ep2_file.write_bytes(b"VALID_VIDEO_DATA")

            v1 = (await client.post(f"/api/series/{sid}/verify-files")).json()
            assert v1["missing_reset_count"] == 1
            assert v1["cleared_seen_count"] == 1

            d1 = (await client.get(f"/api/series/{sid}")).json()
            ep1_after = next(e for e in d1["episodes"] if e["ep_number"] == 1)
            ep2_after = next(e for e in d1["episodes"] if e["ep_number"] == 2)
            assert ep1_after["status"] == "missing"
            assert ep1_after["file_path"] == ""
            assert ep2_after["status"] == "available"

            # 3. Manual single-episode reset on EP 02
            rst = (
                await client.post(
                    f"/api/series/{sid}/episodes/{ep2_after['id']}/reset",
                    json={"delete_file": False},
                )
            ).json()
            assert rst["ok"] is True
            assert rst["cleared_seen_count"] == 1
            assert ep2_file.exists()  # delete_file=False preserved file
            d2 = (await client.get(f"/api/series/{sid}")).json()
            assert next(e for e in d2["episodes"] if e["ep_number"] == 2)["status"] == "missing"

            # 4. Deleting a failed task reverts its orphaned `grabbed` episode back to `missing`
            async with app.state.db.session_factory() as db_sess:
                from sqlalchemy import select as sa_select
                from app.models.catalog import EpisodeStatus, SeenRelease, SeriesEpisode
                from app.models.task import DownloadTask, TaskStatus

                ep1_row = (
                    await db_sess.execute(
                        sa_select(SeriesEpisode).where(
                            SeriesEpisode.series_id == sid, SeriesEpisode.ep_number == 1
                        )
                    )
                ).scalar_one()
                ep1_row.status = EpisodeStatus.GRABBED
                ep1_row.subgroup = "LoliHouse"
                db_sess.add(
                    DownloadTask(
                        id="task-failed-ep1",
                        downloader_type="qbittorrent",
                        source_url="magnet:?xt=urn:btih:" + "cc" * 20,
                        source_title="[LoliHouse] 葬送的芙莉莲 - 01 [1080p]",
                        series_id=sid,
                        bangumi_id=400602,
                        status=TaskStatus.FAILED,
                    )
                )
                db_sess.add(
                    SeenRelease(
                        guid="failed-ep1",
                        info_hash="cc" * 20,
                        indexer_name="dmhy",
                        title="[LoliHouse] 葬送的芙莉莲 - 01 [1080p]",
                        download_url="magnet:?xt=urn:btih:" + "cc" * 20,
                        series_id=sid,
                        task_id="task-failed-ep1",
                        grabbed=True,
                    )
                )
                await db_sess.commit()

            del_task_res = (await client.delete("/api/tasks/task-failed-ep1")).json()
            assert del_task_res["reverted_episodes_count"] == 1
            assert del_task_res["cleared_seen_count"] == 1
            d3 = (await client.get(f"/api/series/{sid}")).json()
            assert next(e for e in d3["episodes"] if e["ep_number"] == 1)["status"] == "missing"


@pytest.mark.asyncio
async def test_per_instance_bgm_user_agent_and_crawl_interval_floor(tmp_path: Path) -> None:
    """Fresh instances auto-generate a neutral per-instance Bangumi UA, migrate legacy default UA,
    regenerate when cleared, and enforce the >= 0.8s cover crawl floor."""
    from app.core.config import APP_VERSION, LEGACY_DEFAULT_BGM_USER_AGENT
    from app.core.database import DatabaseManager
    from app.models.catalog import AppSetting
    from app.services.settings_store import load_persisted_settings, save_persisted_settings

    db_url = f"sqlite+aiosqlite:///{tmp_path / 'ua_test.db'}"
    db = DatabaseManager(db_url)
    await db.init_models()
    expected_prefix = f"Ani-Radar/{APP_VERSION} (self-hosted; id-"

    try:
        # 1. Fresh startup generates neutral per-instance UA and persists it
        cfg1 = Settings(database_url=db_url, media_root=tmp_path, enable_scheduler=False)
        async with db.session_factory() as session:
            await load_persisted_settings(session, cfg1)
        ua1 = cfg1.bgm_user_agent
        assert ua1.startswith(expected_prefix)
        assert "EBShana" not in ua1

        # 2. Subsequent restart reloads the exact same persisted UA
        cfg2 = Settings(database_url=db_url, media_root=tmp_path, enable_scheduler=False)
        async with db.session_factory() as session:
            await load_persisted_settings(session, cfg2)
        assert cfg2.bgm_user_agent == ua1

        # 3. Clearing bgm_user_agent via save regenerates a new non-empty UA, and crawl interval is clamped >= 0.8
        async with db.session_factory() as session:
            saved = await save_persisted_settings(
                session,
                cfg2,
                {"bgm_user_agent": "   ", "bgm_cover_crawl_interval_seconds": 0.2},
            )
        assert saved["bgm_user_agent"].startswith(expected_prefix)
        assert saved["bgm_cover_crawl_interval_seconds"] == pytest.approx(0.8)

        # 4. Legacy EBShana default UA persisted in older DBs auto-migrates on load
        async with db.session_factory() as session:
            row = await session.get(AppSetting, "bgm_user_agent")
            assert row is not None
            row.value_json = LEGACY_DEFAULT_BGM_USER_AGENT
            await session.commit()
        cfg3 = Settings(database_url=db_url, media_root=tmp_path, enable_scheduler=False)
        async with db.session_factory() as session:
            await load_persisted_settings(session, cfg3)
        assert cfg3.bgm_user_agent.startswith(expected_prefix)
        assert "EBShana" not in cfg3.bgm_user_agent
    finally:
        await db.dispose()


@pytest.mark.asyncio
async def test_bd_prefer_and_prefer_batch_old_anime_flow(tmp_path: Path) -> None:
    """Verify `bd_prefer` mode (try BD first, fall back to WEB if absent) and `prefer_batch`
    (prefer WEB season batch over individual episodes when >=2 eps missing without downgrading tier)."""
    archive_zip = _build_sample_archive_zip(tmp_path / "archive.zip")
    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'bd_prefer.db'}",
        media_root=tmp_path / "media",
        qb_base_url="http://qb.test:8080",
        qb_username="admin",
        qb_password="pw",
        qb_relative_path="downloads/ani-radar",
        qb_default_target_dir="library/anime",
        enable_scheduler=False,
    )

    bd_hash = "11" * 20
    web_batch_hash = "22" * 20
    ep1_hash = "33" * 20
    ep2_hash = "44" * 20
    fb_batch_hash = "55" * 20

    rss_with_bd_and_web = f"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>DMHY</title>
      <item>
        <title>[VCB-Studio] 葬送的芙莉莲 [01-28 合集][BDRip 1080p HEVC-10bit 简繁外挂]</title>
        <guid>dmhy-bd-frieren</guid>
        <enclosure url="magnet:?xt=urn:btih:{bd_hash}" type="application/x-bittorrent" length="4000000000" />
      </item>
      <item>
        <title>[LoliHouse] 葬送的芙莉莲 [01-02 合集][WebRip 1080p HEVC-10bit 简繁内封]</title>
        <guid>dmhy-web-batch-frieren</guid>
        <enclosure url="magnet:?xt=urn:btih:{web_batch_hash}" type="application/x-bittorrent" length="1500000000" />
      </item>
      <item>
        <title>[LoliHouse] 葬送的芙莉莲 - 01 [WebRip 1080p HEVC-10bit 简繁内封]</title>
        <guid>dmhy-web-ep1-frieren</guid>
        <enclosure url="magnet:?xt=urn:btih:{ep1_hash}" type="application/x-bittorrent" length="700000000" />
      </item>
      <item>
        <title>[LoliHouse] 葬送的芙莉莲 - 02 [WebRip 1080p HEVC-10bit 简繁内封]</title>
        <guid>dmhy-web-ep2-frieren</guid>
        <enclosure url="magnet:?xt=urn:btih:{ep2_hash}" type="application/x-bittorrent" length="700000000" />
      </item>
    </channel></rss>"""

    rss_web_batch_and_singles_only = f"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>DMHY</title>
      <item>
        <title>[LoliHouse] 葬送的芙莉莲 [01-02 合集][WebRip 1080p HEVC-10bit 简繁内封]</title>
        <guid>dmhy-web-batch-only</guid>
        <enclosure url="magnet:?xt=urn:btih:{web_batch_hash}" type="application/x-bittorrent" length="1500000000" />
      </item>
      <item>
        <title>[LoliHouse] 葬送的芙莉莲 - 01 [WebRip 1080p HEVC-10bit 简繁内封]</title>
        <guid>dmhy-web-ep1-only</guid>
        <enclosure url="magnet:?xt=urn:btih:{ep1_hash}" type="application/x-bittorrent" length="700000000" />
      </item>
      <item>
        <title>[LoliHouse] 葬送的芙莉莲 - 02 [WebRip 1080p HEVC-10bit 简繁内封]</title>
        <guid>dmhy-web-ep2-only</guid>
        <enclosure url="magnet:?xt=urn:btih:{ep2_hash}" type="application/x-bittorrent" length="700000000" />
      </item>
    </channel></rss>"""

    rss_fallback_batch_vs_pref_singles = f"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>DMHY</title>
      <item>
        <title>[ANi] 葬送的芙莉莲 [01-02 合集][WebRip 1080p 简日]</title>
        <guid>dmhy-fb-batch</guid>
        <enclosure url="magnet:?xt=urn:btih:{fb_batch_hash}" type="application/x-bittorrent" length="1400000000" />
      </item>
      <item>
        <title>[LoliHouse] 葬送的芙莉莲 - 01 [WebRip 1080p 简日]</title>
        <guid>dmhy-pref-ep1</guid>
        <enclosure url="magnet:?xt=urn:btih:{ep1_hash}" type="application/x-bittorrent" length="700000000" />
      </item>
      <item>
        <title>[LoliHouse] 葬送的芙莉莲 - 02 [WebRip 1080p 简日]</title>
        <guid>dmhy-pref-ep2</guid>
        <enclosure url="magnet:?xt=urn:btih:{ep2_hash}" type="application/x-bittorrent" length="700000000" />
      </item>
    </channel></rss>"""

    with respx.mock(assert_all_called=False) as mock:
        mock.post("http://qb.test:8080/api/v2/auth/login").mock(
            return_value=httpx.Response(200, text="Ok.")
        )
        mock.post("http://qb.test:8080/api/v2/torrents/add").mock(
            return_value=httpx.Response(200, text="Ok.")
        )
        dmhy_route = mock.get("https://share.dmhy.org/topics/rss/rss.xml").mock(
            return_value=httpx.Response(200, text=rss_with_bd_and_web)
        )

        app = create_app(cfg)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                await client.post(
                    "/api/catalog/sync-archive",
                    params={"local_zip_path": str(archive_zip), "async_mode": False},
                )

                bd_rule = (
                    await client.post(
                        "/api/bd-rules",
                        json={
                            "name": "老番BD规则",
                            "preferred_subgroups": ["VCB-Studio", "LoliHouse"],
                            "allow_any_fallback": False,
                            "include_keywords": ["简|繁|CHS"],
                            "exclude_keywords": ["生肉"],
                            "channels": ["dmhy"],
                            "downloader_type": "qbittorrent",
                            "transfer_mode": "hardlink",
                            "target_dir": "library/bd",
                        },
                    )
                ).json()

                preset = (
                    await client.post(
                        "/api/presets",
                        json={
                            "name": "老番优先BD+合集",
                            "downloader_type": "qbittorrent",
                            "transfer_mode": "hardlink",
                            "channels": ["dmhy"],
                            "preferred_subgroups": ["LoliHouse"],
                            "fallback_subgroups": ["ANi"],
                            "exclude_keywords": ["生肉", "合集"],
                            "prefer_batch": True,
                            "subscribe_mode": "bd_prefer",
                            "bd_upgrade_rule_id": bd_rule["id"],
                        },
                    )
                ).json()
                assert preset["subscribe_mode"] == "bd_prefer"
                assert preset["prefer_batch"] is True

                sub = (
                    await client.post(
                        "/api/series",
                        json={"bangumi_id": 400602, "preset_id": preset["id"]},
                    )
                ).json()
                sid = sub["id"]
                assert sub["subscribe_mode"] == "bd_prefer"
                assert sub["filter_rules"]["prefer_batch"] is True

                # 1. Scenario A: BD exists -> `bd_prefer` hits BD first & skips WEB completely
                r_bd = (await client.post(f"/api/series/{sid}/search-missing")).json()
                assert r_bd.get("bd_preferred_hit") is True
                assert len(r_bd["grabbed"]) == 1
                assert r_bd["grabbed"][0]["episode_key"] == "bd_batch"
                assert "VCB-Studio" in r_bd["grabbed"][0]["title"]

                # Missing episodes are now marked grabbed so duplicate WEB won't trigger
                detail_after_bd = (await client.get(f"/api/series/{sid}")).json()
                assert all(e["status"] == "grabbed" for e in detail_after_bd["episodes"])

                # Delete that BD task -> episodes revert to missing for Scenario B
                bd_task_id = r_bd["grabbed"][0]["task_id"]
                await client.delete(f"/api/tasks/{bd_task_id}")

                # 2. Scenario B: No BD available -> falls back to WEB; `prefer_batch=True` picks 1 batch
                # over 2 singles (and ignores "合集" in exclude_keywords!)
                dmhy_route.mock(return_value=httpx.Response(200, text=rss_web_batch_and_singles_only))
                r_fb = (await client.post(f"/api/series/{sid}/search-missing")).json()
                assert not r_fb.get("bd_preferred_hit")
                assert r_fb.get("bd_fallback_reason")
                assert len(r_fb["grabbed"]) == 1
                assert r_fb["grabbed"][0]["episode_key"] == "batch"
                assert "01-02 合集" in r_fb["grabbed"][0]["title"]

                detail_after_batch = (await client.get(f"/api/series/{sid}")).json()
                assert all(e["status"] == "grabbed" for e in detail_after_batch["episodes"])

                # Delete batch task -> episodes revert to missing for Scenario C
                await client.delete(f"/api/tasks/{r_fb['grabbed'][0]['task_id']}")

                # 3. Scenario C: Fallback batch vs Preferred singles -> preferred singles win (no downgrade!)
                dmhy_route.mock(return_value=httpx.Response(200, text=rss_fallback_batch_vs_pref_singles))
                r_tier = (await client.post(f"/api/series/{sid}/search-missing")).json()
                assert len(r_tier["grabbed"]) == 2
                assert all(g["subgroup"] == "LoliHouse" for g in r_tier["grabbed"])
                assert {g["episode_key"] for g in r_tier["grabbed"]} == {1, 2}


@pytest.mark.asyncio
async def test_unified_outbound_proxy_for_bgm_archive_tmdb_and_direct_qb(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify `indexer_proxy` applies uniformly to Bangumi API, Bangumi Archive, and TMDB
    (supporting HTTP & SOCKS5 + env proxy fallback), while qBittorrent stays direct (`trust_env=False`)."""
    from app.core.config import httpx_proxy_kwargs, normalize_proxy_url
    from app.services.catalog.archive_importer import BgmArchiveImporter
    from app.services.catalog.bgm_api import BangumiApiClient
    from app.services.downloaders.qbittorrent import QBittorrentDownloader
    from app.services.renamer_engine import metadata as renamer_meta

    # 1. URL normalization & httpx kwargs
    assert normalize_proxy_url("192.168.1.2:7890") == "http://192.168.1.2:7890"
    assert normalize_proxy_url("socks5://192.168.1.2:7891") == "socks5://192.168.1.2:7891"
    assert normalize_proxy_url("socks5h://192.168.1.2:7891") == "socks5h://192.168.1.2:7891"
    with pytest.raises(ValueError):
        normalize_proxy_url("ftp://192.168.1.2:21")

    assert httpx_proxy_kwargs("socks5://192.168.1.2:7891") == {
        "proxy": "socks5://192.168.1.2:7891",
        "trust_env": False,
    }
    assert httpx_proxy_kwargs("") == {"trust_env": True}

    # 2. TMDB `_build_client` supports SOCKS5 & honors HTTPS_PROXY env var when blank
    with renamer_meta._build_client("socks5://192.168.1.2:7891") as c_socks:
        assert c_socks._trust_env is False
    monkeypatch.setenv("HTTPS_PROXY", "http://192.168.1.2:7890")
    assert renamer_meta._has_env_proxy() is True
    with renamer_meta._build_client("") as c_env:
        assert c_env._trust_env is True

    # 3. Verify BangumiApiClient, BgmArchiveImporter pass `proxy`, and QBittorrent sets `trust_env=False`
    recorded_clients: list[dict[str, Any]] = []
    real_async_client = httpx.AsyncClient

    class _SpyAsyncClient(real_async_client):  # type: ignore[misc]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            recorded_clients.append(dict(kwargs))
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _SpyAsyncClient)
    cfg = Settings(
        indexer_proxy="socks5://192.168.1.2:7891",
        qb_base_url="http://qb.local:8080",
        qb_username="admin",
        qb_password="pw",
    )

    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://api.bgm.tv/calendar").mock(return_value=httpx.Response(200, json=[]))
        mock.get(cfg.bgm_archive_latest_url).mock(
            return_value=httpx.Response(200, json={"name": "dump.zip"})
        )
        mock.post("http://qb.local:8080/api/v2/auth/login").mock(
            return_value=httpx.Response(200, text="Ok.")
        )
        mock.get("http://qb.local:8080/api/v2/app/version").mock(
            return_value=httpx.Response(200, text="v5.0.0")
        )
        mock.get("http://qb.local:8080/api/v2/app/webapiVersion").mock(
            return_value=httpx.Response(200, text="2.11.0")
        )

        bgm = BangumiApiClient(cfg)
        assert await bgm.get_calendar() == []
        assert recorded_clients[-1].get("proxy") == "socks5://192.168.1.2:7891"
        assert recorded_clients[-1].get("trust_env") is False

        importer = BgmArchiveImporter(cfg)
        assert (await importer.fetch_latest_manifest())["name"] == "dump.zip"
        assert recorded_clients[-1].get("proxy") == "socks5://192.168.1.2:7891"
        assert recorded_clients[-1].get("trust_env") is False

        qb = QBittorrentDownloader(cfg)
        res_qb = await qb.check_connection()
        assert res_qb["ok"] is True
        assert "proxy" not in recorded_clients[-1]
        assert recorded_clients[-1].get("trust_env") is False


@pytest.mark.asyncio
async def test_classic_anime_bd_parser_pixel_res_exclusion_and_logs_api(tmp_path: Path) -> None:
    """Verify:
    1. Pixel dimensions like 1280x720 / 1920x1080 parse to 720p / 1080p, and exclude_keywords=['720p']
       blocks [1280x720] old-anime WEB releases.
    2. Classic BDRip releases like '[VCB-Studio] Ping Pong 10-bit 1080p HEVC BDRip' (without '简/繁'
       or explicit '01-11') pass match_bd_release cleanly.
    3. /api/health returns APP_VERSION and /api/logs exposes structured runtime logs."""
    import logging
    from app.core.config import APP_VERSION
    from app.services.parser.anime_parser import evaluate_release, match_bd_release, parse_anime_title

    # 1. Pixel-dimension resolution parsing + 720p exclude blocking 1280x720
    p720 = parse_anime_title("[豌豆字幕组] 乒乓 - 01 [1280x720][GB][MP4]")
    assert p720.resolution == "720p"
    assert p720.episode == 1
    ok720, _, reasons720 = evaluate_release(
        "[豌豆字幕组] 乒乓 - 01 [1280x720][GB][MP4]",
        p720,
        {"exclude_keywords": ["生肉", "720p"]},
    )
    assert ok720 is False
    assert any("720p" in r for r in reasons720)

    p1080 = parse_anime_title("[VCB-Studio] Ping Pong [1920x1080 HEVC BDRip]")
    assert p1080.resolution == "1080p"
    assert p1080.source == "BDRip"

    # 2. Classic BD release without explicit episode range or subtitle keyword passes default BD rule
    p_bd = parse_anime_title("[VCB-Studio] Ping Pong 10-bit 1080p HEVC BDRip")
    ok_bd, rank_bd, grp_bd, _, _ = match_bd_release(
        "[VCB-Studio] Ping Pong 10-bit 1080p HEVC BDRip",
        p_bd,
        {
            "preferred_subgroups": ["VCB-Studio", "Snow-Raws"],
            "allow_any_fallback": False,
            "include_keywords": [],
            "exclude_keywords": ["生肉", "720p", "RAW"],
            "preferred_resolutions": ["1080p", "2160p"],
        },
        media_type="tv",
        total_episodes=11,
    )
    assert ok_bd is True
    assert rank_bd == 0
    assert grp_bd == "VCB-Studio"

    # Single-volume BD is still strictly rejected
    p_vol = parse_anime_title("[VCB-Studio] Ping Pong Vol.1 1080p BDRip")
    ok_vol, _, _, _, _ = match_bd_release(
        "[VCB-Studio] Ping Pong Vol.1 1080p BDRip",
        p_vol,
        {"preferred_subgroups": ["VCB-Studio"], "allow_any_fallback": False},
        media_type="tv",
        total_episodes=11,
    )
    assert ok_vol is False

    # 3. Health version & /api/logs API
    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'logs.db'}",
        media_root=tmp_path / "media",
        enable_scheduler=False,
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            health = (await client.get("/api/health")).json()
            assert health["status"] == "ok"
            assert health["version"] == APP_VERSION

            logging.getLogger("app.test_marker").info("PINGPONG_LOG_PROBE_123")
            logs_res = (await client.get("/api/logs", params={"q": "PINGPONG_LOG_PROBE_123"})).json()
            assert logs_res["total"] >= 1
            assert any("PINGPONG_LOG_PROBE_123" in it["message"] for it in logs_res["items"])

            clr = (await client.delete("/api/logs")).json()
            assert clr["ok"] is True
            logs_after = (await client.get("/api/logs", params={"q": "PINGPONG_LOG_PROBE_123"})).json()
            assert logs_after["total"] == 0


@pytest.mark.asyncio
async def test_manual_switch_source_for_web_and_bd(tmp_path: Path) -> None:
    """Verify POST /api/series/{id}/switch-source for both WEB (new/old anime) and BD:
    1. WEB switch updates locked_subgroup + preferred_subgroups[0], downgrades non-target
       already-available episodes, clears stale SeenRelease rows, and immediately grabs
       new subgroup upgrades with `replaces_file_paths`.
    2. BD switch can replace an already-completed rank-0 BD with a user-specified BD subgroup
       without mutating the shared BdUpgradeRule."""
    from app.models.catalog import BdUpgradeRule, EpisodeStatus, SeenRelease, Series, SeriesEpisode
    from app.models.task import DownloadTask
    from app.services.downloaders.base import BaseDownloader, CloudDownloadState, DownloadPollResult, SubmittedDownload
    from app.services.indexers.base import ReleaseItem

    class _DummyDownloader(BaseDownloader):
        def __init__(self) -> None:
            self.submitted: list[tuple[str, str]] = []

        async def submit(self, *, task_id: str, url: str) -> SubmittedDownload:
            self.submitted.append((task_id, url))
            return SubmittedDownload(
                info_hash=f"{len(self.submitted):040x}",
                staging_parent_cid=10000,
                staging_folder_cid=0,
                staging_folder_name="",
                ingest_relative_path="115/downloads",
            )

        async def poll(self, **kwargs) -> DownloadPollResult:  # type: ignore[override]
            return DownloadPollResult(state=CloudDownloadState.DOWNLOADING, progress=10.0, file_count=0)

        async def check_connection(self) -> dict:
            return {"ok": True}

        async def cleanup_after_ingest(self, **kwargs) -> None:  # type: ignore[override]
            return None

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'switch_src.db'}",
        media_root=tmp_path / "media",
        enable_scheduler=False,
    )
    dl = _DummyDownloader()
    app = create_app(cfg, p115_downloader=dl)

    fake_releases = [
        ReleaseItem(
            guid="rel-lolihouse-01",
            title="[LoliHouse] Sousou no Frieren - 01 [WebRip 1080p HEVC-10bit AAC].mkv",
            indexer_name="mikan",
            download_url="magnet:?xt=urn:btih:" + "11" * 20,
            magnet_url="magnet:?xt=urn:btih:" + "11" * 20,
            info_hash="11" * 20,
            size_bytes=500 * 1024 * 1024,
        ),
        ReleaseItem(
            guid="rel-moozzi2-bd",
            title="[Moozzi2] Sousou no Frieren [01-02 Fin][BDRip 1080p HEVC-10bit]",
            indexer_name="nyaa",
            download_url="magnet:?xt=urn:btih:" + "22" * 20,
            magnet_url="magnet:?xt=urn:btih:" + "22" * 20,
            info_hash="22" * 20,
            size_bytes=4000 * 1024 * 1024,
        ),
    ]

    async def _fake_search_all(keyword: str, *, channels=None, limit_per_channel=100, **kwargs):
        return {
            "keyword": keyword,
            "channels": channels or ["mikan", "nyaa"],
            "total": len(fake_releases),
            "errors": {},
            "items": list(fake_releases),
        }

    async with app.router.lifespan_context(app):
        app.state.indexer_manager.search_all = _fake_search_all  # type: ignore[method-assign]

        async with app.state.db.session_factory() as s:
            bd_rule = BdUpgradeRule(
                name="默认 BD 规则",
                preferred_subgroups=["VCB-Studio"],
                allow_any_fallback=False,
                exclude_keywords=["720p", "web"],
                preferred_resolutions=["1080p", "2160p"],
            )
            s.add(bd_rule)
            await s.flush()

            series = Series(
                bangumi_id=400602,
                title="Sousou no Frieren",
                original_title="葬送のフリーレン",
                media_type="tv",
                season=1,
                total_episodes=2,
                air_date="2023-09-29",
                locked_subgroup="ANi",
                subscribe_mode="web_and_bd",
                bd_upgrade_rule_id=bd_rule.id,
                bd_status="searching",
                search_keywords=["Sousou no Frieren"],
                filter_rules={
                    "preferred_subgroups": ["ANi"],
                    "fallback_subgroups": [],
                    "allow_any_fallback": False,
                    "exclude_keywords": ["720p"],
                },
            )
            s.add(series)
            await s.flush()

            ep1 = SeriesEpisode(
                series_id=series.id,
                season=1,
                ep_number=1,
                ep_type=0,
                air_date="2023-09-29",
                status=EpisodeStatus.AVAILABLE,
                file_path="/media/anime/Frieren/S01E01-ANi.mkv",
                subgroup="ANi",
                subgroup_tier="preferred",
                source_tier="web",
            )
            ep2 = SeriesEpisode(
                series_id=series.id,
                season=1,
                ep_number=2,
                ep_type=0,
                air_date="2023-10-06",
                status=EpisodeStatus.AVAILABLE,
                file_path="/media/anime/Frieren/S01E02-ANi.mkv",
                subgroup="ANi",
                subgroup_tier="preferred",
                source_tier="web",
            )
            s.add_all([ep1, ep2])
            # Plant a stale SeenRelease for LoliHouse EP01 to prove switch-source clears it
            s.add(
                SeenRelease(
                    guid="rel-lolihouse-01",
                    info_hash="11" * 20,
                    indexer_name="mikan",
                    title="stale",
                    download_url="magnet:?xt=urn:btih:" + "11" * 20,
                    series_id=series.id,
                    grabbed=True,
                )
            )
            await s.commit()
            sid = series.id
            bd_rule_id = bd_rule.id

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1) WEB switch ANi -> LoliHouse
            res_web = (
                await client.post(
                    f"/api/series/{sid}/switch-source",
                    json={"target_subgroup": "LoliHouse", "source_type": "web", "search_now": True},
                )
            ).json()
            assert res_web["ok"] is True
            assert res_web["downgraded_episodes_count"] == 2
            assert res_web["cleared_seen_count"] == 1
            assert res_web["series"]["locked_subgroup"] == "LoliHouse"
            assert res_web["series"]["filter_rules"]["preferred_subgroups"][0] == "LoliHouse"
            grabbed_web = res_web["search_result"]["grabbed"]
            assert len(grabbed_web) == 1
            assert grabbed_web[0]["subgroup"] == "LoliHouse"
            assert grabbed_web[0]["is_upgrade"] is True
            assert grabbed_web[0]["upgrade_kind"] == "subgroup"

            async with app.state.db.session_factory() as s:
                web_task = await s.get(DownloadTask, grabbed_web[0]["task_id"])
                assert web_task is not None
                assert web_task.replaces_file_paths == ["/media/anime/Frieren/S01E01-ANi.mkv"]
                # Mark series as already completed rank-0 BD from VCB-Studio
                sr = await s.get(Series, sid)
                assert sr is not None
                sr.bd_status = "completed"
                sr.bd_subgroup = "VCB-Studio"
                sr.bd_subgroup_rank = 0
                await s.commit()

            # 2) BD switch VCB-Studio (rank 0 completed) -> Moozzi2 without touching shared BdUpgradeRule
            res_bd = (
                await client.post(
                    f"/api/series/{sid}/switch-source",
                    json={"target_subgroup": "Moozzi2", "source_type": "bd", "search_now": True},
                )
            ).json()
            assert res_bd["ok"] is True
            assert res_bd["series"]["locked_subgroup"] == "Moozzi2"
            assert res_bd["series"]["filter_rules"]["bd_target_subgroup"] == "Moozzi2"
            grabbed_bd = res_bd["search_result"]["grabbed"]
            assert grabbed_bd is not None
            assert grabbed_bd["subgroup"] == "Moozzi2"
            assert grabbed_bd["replaces_files_count"] == 2

            # Verify shared BdUpgradeRule stayed untouched (still VCB-Studio only)
            async with app.state.db.session_factory() as s:
                rule_after = await s.get(BdUpgradeRule, bd_rule_id)
                assert rule_after is not None
                assert rule_after.preferred_subgroups == ["VCB-Studio"]







