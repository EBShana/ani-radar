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
from app.services.renamer.client import AnimeRenamerClient
from tests.test_p115_offline_flow import FakeP115Client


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

        mock.post("http://anime-renamer:8080/api/integration/ingest").mock(
            return_value=httpx.Response(200, json={"job_id": "job-e2e-1", "status": "queued"})
        )
        mock.post("http://anime-renamer:8080/api/history/op-e2e-1/undo").mock(
            return_value=httpx.Response(200, json={"ok": True})
        )

        app = create_app(
            cfg,
            p115_downloader=downloader,
            renamer_client=AnimeRenamerClient(cfg),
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

                # 9. Simulate 115 completion -> Anime Renamer ingest -> Webhook returns S01E01
                fake_115.tasks[task["info_hash"]]["status"] = 2
                fake_115.folders[task["staging_folder_cid"]] = [{"fid": 1, "fn": "ep01.mkv"}]
                polled = (await client.post(f"/api/tasks/{task['id']}/poll")).json()
                assert polled["status"] == "ingesting"

                await client.post(
                    "/api/hooks/anime-renamer",
                    json={
                        "event": "integration.ingest.completed",
                        "job_id": "job-e2e-1",
                        "external_ref": task["id"],
                        "status": "done",
                        "operation_id": "op-e2e-1",
                        "targets": [
                            {
                                "target_path": "/media/115/library/anime/葬送的芙莉莲/Season 01/葬送的芙莉莲 - S01E01.mkv",
                                "category": "video",
                                "status": "done",
                                "season": 1,
                                "episode": 1,
                            }
                        ],
                    },
                )

                # Verify SeriesEpisode #1 automatically became `available` while #2 remains `missing`!
                after_ingest = (await client.get(f"/api/series/{series_id}")).json()
                assert after_ingest["series"]["episode_stats"]["available"] == 1
                assert after_ingest["series"]["episode_stats"]["missing"] == 1
                ep1 = next(e for e in after_ingest["episodes"] if e["ep_number"] == 1)
                assert ep1["status"] == "available"
                assert ep1["renamer_operation_id"] == "op-e2e-1"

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
            renamer_client=AnimeRenamerClient(cfg),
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
                        "p115_staging_cid": 1956504836899139039,
                        "p115_poll_interval_seconds": 35,
                        "anime_renamer_base_url": "http://127.0.0.1:8080/api",
                        "anime_renamer_api_key": "k-123",
                        "anime_renamer_default_conflict_policy": "skip",
                        "mikan_base_url": "https://mikanime.tv",
                        "indexer_proxy": "http://127.0.0.1:7890",
                        "rss_auto_poll_enabled": False,
                        "default_preferred_subgroups": ["VCB-Studio", "LoliHouse"],
                    }
                },
            )
            assert put_resp.status_code == 200
            saved = put_resp.json()["settings"]
            assert saved["p115_staging_cid"] == 1956504836899139039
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
            assert loaded["p115_staging_cid"] == 1956504836899139039
            assert loaded["p115_poll_interval_seconds"] == 35
            assert loaded["anime_renamer_api_key"] == "k-123"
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
        anime_renamer_base_url="http://anime-renamer:8080/api",
        webhook_base_url="http://ani-radar:8000",
        enable_scheduler=False,
    )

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
                    json=[{"name": "Frieren S01", "state": "stalledUP", "progress": 1.0}],
                ),
            ]
        )
        ingest_route = mock.post("http://anime-renamer:8080/api/integration/ingest").mock(
            return_value=httpx.Response(200, json={"job_id": "job-qb-1", "status": "queued"})
        )

        app = create_app(cfg)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # 1. Default presets auto-seeded (115 + qBittorrent)
                presets = (await client.get("/api/presets")).json()
                assert len(presets) == 2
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
                assert task["ingest_relative_path"] == f"downloads/ani-radar/{task['id']}"
                assert add_route.called

                # 6. Poll #1 (downloading 45%) -> stays downloading
                p1 = (await client.post(f"/api/tasks/{task['id']}/poll")).json()
                assert p1["status"] == "downloading"
                assert p1["download_progress"] == 45.0

                # 7. Poll #2 (stalledUP 100%) -> triggers Anime Renamer with hardlink!
                p2 = (await client.post(f"/api/tasks/{task['id']}/poll")).json()
                assert p2["status"] == "ingesting"
                assert qb_info_route.call_count == 2
                assert ingest_route.called
                sent = ingest_route.calls.last.request.read().decode("utf-8").replace(" ", "")
                assert '"transfer_mode":"hardlink"' in sent
                assert f'"path":"downloads/ani-radar/{task["id"]}"' in sent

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
