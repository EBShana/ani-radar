from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from app.core.config import Settings
from app.main import create_app
from app.models.task import TaskStatus
from app.services.downloaders.p115 import P115Downloader, extract_magnet_info_hash
from app.services.renamer_engine import BuiltinRenamerEngine


def fake_meta_fetcher(
    *,
    tmdb_id: int | None = None,
    bangumi_id: int | None = None,
    media_type: str = "",
    seasons: list[int] | None = None,
    settings: dict[str, Any] | None = None,
    season_for_bgm: int | None = None,
) -> dict[str, Any]:
    return {
        "source": "tmdb" if tmdb_id else "bangumi",
        "tmdb_id": tmdb_id or 209867,
        "bangumi_id": bangumi_id or 400602,
        "media_type": media_type or "tv",
        "name": "葬送的芙莉莲",
        "original_name": "葬送のフリーレン",
        "year": 2023,
        "premiered": "2023-09-29",
        "overview": "打倒魔王之后的旅程。",
        "rating": 8.8,
        "votes": 12000,
        "genres": ["奇幻", "冒险"],
        "tags": ["公路片"],
        "studios": ["MADHOUSE"],
        "actors": [{"name": "种崎敦美", "role": "芙莉莲"}],
        "directors": ["斋藤圭一郎"],
        "writers": ["铃木智寻"],
        "poster_url": "https://img.test/poster.jpg",
        "fanart_url": "https://img.test/fanart.jpg",
        "seasons": [
            {
                "season_number": 1,
                "name": "第 1 季",
                "episode_count": 28,
                "poster_url": "https://img.test/s01.jpg",
            }
        ],
        "episodes": {
            "1:1": {
                "season": 1,
                "episode": 1,
                "name": "冒险的终点",
                "overview": "勇者一行凯旋归来。",
                "air_date": "2023-09-29",
                "still_url": "https://img.test/ep01.jpg",
            },
            "1:2": {
                "season": 1,
                "episode": 2,
                "name": "没必要是魔法",
                "overview": "菲伦开始学习魔法。",
                "air_date": "2023-09-29",
                "still_url": "https://img.test/ep02.jpg",
            },
        },
    }


def fake_image_downloader(url: str) -> bytes:
    return f"IMG:{url}".encode("utf-8")


class FakeP115Client:
    """In-memory fake matching p115client.P115Client / P115OpenClient async signatures."""

    def __init__(self) -> None:
        self.next_cid = 500001
        self.folders: dict[int, list[dict[str, Any]]] = {10000: []}
        self.tasks: dict[str, dict[str, Any]] = {}
        self.deleted_cids: list[int] = []
        self.deleted_hashes: list[str] = []

    async def user_info(self, *, async_: bool = False) -> dict[str, Any]:
        return {"state": True, "data": {"user_id": 123456, "user_name": "test_user"}}

    async def user_info_open(self, *, async_: bool = False) -> dict[str, Any]:
        return {"state": True, "data": {"user_id": 123456, "user_name": "open_user"}}

    async def fs_mkdir(self, payload: dict[str, Any], *, async_: bool = False) -> dict[str, Any]:
        cid = self.next_cid
        self.next_cid += 1
        pid = int(payload["pid"])
        name = payload["cname"]
        self.folders.setdefault(pid, []).append({"cid": cid, "n": name})
        self.folders[cid] = []
        return {"state": True, "cid": cid, "cname": name}

    async def fs_mkdir_open(self, payload: dict[str, Any], *, async_: bool = False) -> dict[str, Any]:
        cid = self.next_cid
        self.next_cid += 1
        pid = int(payload["pid"])
        name = payload["file_name"]
        self.folders.setdefault(pid, []).append({"cid": cid, "fn": name, "fc": "0"})
        self.folders[cid] = []
        return {"state": True, "data": {"file_id": cid, "file_name": name}}

    async def fs_files_app(self, payload: dict[str, Any], *, async_: bool = False) -> dict[str, Any]:
        cid = int(payload["cid"])
        return {"state": True, "data": list(self.folders.get(cid, []))}

    async def fs_files_open(self, payload: dict[str, Any], *, async_: bool = False) -> dict[str, Any]:
        cid = int(payload["cid"])
        return {"state": True, "data": list(self.folders.get(cid, []))}

    async def fs_delete(self, payload: Any, *, async_: bool = False) -> dict[str, Any]:
        self.deleted_cids.append(int(payload))
        self.folders.pop(int(payload), None)
        return {"state": True}

    async def fs_delete_open(self, payload: dict[str, Any], *, async_: bool = False) -> dict[str, Any]:
        cid = int(payload["file_ids"])
        self.deleted_cids.append(cid)
        self.folders.pop(cid, None)
        return {"state": True}

    async def clouddownload_task_add_url(
        self, payload: dict[str, Any], *, async_: bool = False
    ) -> dict[str, Any]:
        url = payload["url"]
        info_hash = extract_magnet_info_hash(url) or "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        self.tasks[info_hash] = {
            "info_hash": info_hash,
            "url": url,
            "name": "[VCB-Studio] Frieren [01-02]",
            "status": 1,
            "percentDone": 10.0,
            "wp_path_id": payload["wp_path_id"],
            "file_id": 0,
        }
        return {"state": True, "info_hash": info_hash}

    async def clouddownload_task_add_urls_open(
        self, payload: dict[str, Any], *, async_: bool = False
    ) -> dict[str, Any]:
        url = payload["urls"]
        info_hash = extract_magnet_info_hash(url) or "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
        self.tasks[info_hash] = {
            "info_hash": info_hash,
            "url": url,
            "name": "[OpenAPI] Frieren",
            "status": 1,
            "percentDone": 25.0,
            "wp_path_id": payload["wp_path_id"],
            "file_id": 0,
        }
        return {"state": True, "data": [{"info_hash": info_hash, "url": url}]}

    async def clouddownload_task_list(
        self, payload: dict[str, Any], *, async_: bool = False
    ) -> dict[str, Any]:
        return {"state": True, "tasks": list(self.tasks.values()), "page_count": 1}

    async def clouddownload_task_list_open(
        self, payload: dict[str, Any], *, async_: bool = False
    ) -> dict[str, Any]:
        return {"state": True, "data": {"tasks": list(self.tasks.values()), "page_count": 1}}

    async def clouddownload_task_del(
        self, payload: dict[str, Any], *, async_: bool = False
    ) -> dict[str, Any]:
        h = payload.get("hash[0]", "")
        self.deleted_hashes.append(h)
        self.tasks.pop(h, None)
        return {"state": True}

    async def clouddownload_task_del_open(
        self, payload: dict[str, Any], *, async_: bool = False
    ) -> dict[str, Any]:
        h = payload.get("info_hash", "")
        self.deleted_hashes.append(h)
        self.tasks.pop(h, None)
        return {"state": True}


def test_extract_magnet_info_hash_hex_and_base32() -> None:
    hex_hash = "0123456789abcdef0123456789abcdef01234567"
    assert extract_magnet_info_hash(f"magnet:?xt=urn:btih:{hex_hash.upper()}&dn=test") == hex_hash

    import base64

    b32 = base64.b32encode(bytes.fromhex(hex_hash)).decode("ascii")
    assert extract_magnet_info_hash(f"magnet:?xt=urn:btih:{b32}") == hex_hash
    assert extract_magnet_info_hash("https://example.com/file.torrent") == ""


@pytest.mark.asyncio
async def test_115_direct_download_builtin_rename_scrape_rescrape_and_undo(tmp_path: Path) -> None:
    """Verifies the complete built-in post-ID loop with zero task-xxx folders:
    1. 115 submits directly to p115_staging_cid (no per-task subfolder).
    2. Completion resolves exact cloud folder name via `file_id`.
    3. Mount stability requires 2 consecutive identical checks.
    4. Built-in renamer moves videos + companion .chs.ass subtitles, scrapes NFO + artwork.
    5. Rescrape & Undo restore original files and clean up generated NFO/images cleanly.
    """
    media_root = tmp_path / "media"
    media_root.mkdir()
    db_file = tmp_path / "test.db"

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{db_file}",
        media_root=media_root,
        p115_auth_mode="cookie",
        p115_cookies="UID=1; CID=2; SEID=3",
        p115_staging_cid=10000,
        p115_staging_relative_path="115/downloads",
        p115_default_target_dir="115/library/anime",
        p115_mount_stable_checks=2,
        p115_cleanup_staging_dir_on_done=True,
        p115_cleanup_offline_record_on_done=True,
        renamer_scraper_enabled=True,
        enable_scheduler=False,
    )

    fake_115 = FakeP115Client()
    downloader = P115Downloader(cfg, client=fake_115, task_list_cache_ttl=0.0)  # type: ignore[arg-type]
    engine = BuiltinRenamerEngine(
        cfg, meta_fetcher=fake_meta_fetcher, image_downloader=fake_image_downloader
    )
    app = create_app(cfg, p115_downloader=downloader, renamer_engine=engine)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            magnet = "magnet:?xt=urn:btih:1111111111111111111111111111111111111111&dn=Frieren"
            create_resp = await client.post(
                "/api/tasks/offline",
                json={
                    "url": magnet,
                    "bangumi_id": 400602,
                    "tmdb_id": 209867,
                    "media_type": "tv",
                    "season": 1,
                },
            )
            assert create_resp.status_code == 200
            task = create_resp.json()
            task_id = task["id"]
            assert task["status"] == TaskStatus.SUBMITTED.value
            # No opaque task-xxx staging folder was created in 115!
            assert task["staging_folder_cid"] == 0
            assert task["staging_folder_name"] == ""
            assert "task-" not in task["ingest_relative_path"]
            assert fake_115.folders[10000] == []

            # 2. Poll while downloading
            r1 = (await client.post(f"/api/tasks/{task_id}/poll")).json()
            assert r1["status"] == TaskStatus.DOWNLOADING.value

            # 3. Cloud finishes with status=2, but entry not materialized in parent_cid yet
            fake_115.tasks[task["info_hash"]]["status"] = 2
            fake_115.tasks[task["info_hash"]]["file_id"] = 777001
            r2 = (await client.post(f"/api/tasks/{task_id}/poll")).json()
            assert r2["status"] == TaskStatus.DOWNLOADING.value
            assert r2["download_progress"] == 99.9

            # 4. Entry appears in parent_cid (10000) under its real torrent folder name
            folder_name = "[VCB-Studio] Frieren [01-02]"
            fake_115.folders[10000] = [{"cid": 777001, "n": folder_name}]
            r3 = (await client.post(f"/api/tasks/{task_id}/poll")).json()
            assert r3["status"] == TaskStatus.WAITING_MOUNT.value
            assert r3["ingest_relative_path"] == f"115/downloads/{folder_name}"

            # 5. Mount appears -> 1st stable hit
            src_dir = media_root / "115" / "downloads" / folder_name
            src_dir.mkdir(parents=True)
            ep1_src = src_dir / "[VCB-Studio] Sousou no Frieren [01][1080p].mkv"
            ep1_sub = src_dir / "[VCB-Studio] Sousou no Frieren [01][1080p].chs.ass"
            ep2_src = src_dir / "[VCB-Studio] Sousou no Frieren [02][1080p].mkv"
            ep1_src.write_bytes(b"video-1")
            ep1_sub.write_text("sub-1", encoding="utf-8")
            ep2_src.write_bytes(b"video-2")

            r4 = (await client.post(f"/api/tasks/{task_id}/poll")).json()
            assert r4["status"] == TaskStatus.WAITING_MOUNT.value
            assert r4["mount_stable_hits"] == 1

            # 6. 2nd consecutive stable hit -> Built-in renamer + scraper completes immediately!
            r5 = (await client.post(f"/api/tasks/{task_id}/poll")).json()
            assert r5["status"] == TaskStatus.DONE.value
            assert r5["ingested_episodes"] == ["S01E01", "S01E02"]
            op_id = r5["renamer_operation_id"]
            assert op_id.startswith("op-")
            assert task["info_hash"] in fake_115.deleted_hashes
            # Must NEVER delete the shared parent_cid (10000)
            assert 10000 not in fake_115.deleted_cids

            # Verify renamed videos, companion subtitle, NFOs, and artwork on disk
            show_root = media_root / "115" / "library" / "anime" / "葬送的芙莉莲 (2023)"
            season_dir = show_root / "Season 01"
            dst_ep1 = season_dir / "葬送的芙莉莲 - S01E01 [1080p].mkv"
            dst_sub1 = season_dir / "葬送的芙莉莲 - S01E01 [1080p].chs.ass"
            dst_ep2 = season_dir / "葬送的芙莉莲 - S01E02 [1080p].mkv"
            assert dst_ep1.exists() and dst_ep1.read_bytes() == b"video-1"
            assert dst_sub1.exists() and dst_sub1.read_text(encoding="utf-8") == "sub-1"
            assert dst_ep2.exists() and dst_ep2.read_bytes() == b"video-2"
            assert not ep1_src.exists()
            assert not src_dir.exists()  # Empty moved folder cleaned up

            assert (show_root / "tvshow.nfo").exists()
            assert (show_root / "poster.jpg").exists()
            assert (show_root / "fanart.jpg").exists()
            assert (show_root / "season01-poster.jpg").exists()
            assert (season_dir / "葬送的芙莉莲 - S01E01 [1080p].nfo").exists()
            assert (season_dir / "葬送的芙莉莲 - S01E01 [1080p]-thumb.jpg").exists()

            # 7. Check Operations History API + Detail + Rescrape
            ops_resp = (await client.get("/api/renamer/operations")).json()
            assert len(ops_resp["operations"]) == 1
            assert ops_resp["operations"][0]["id"] == op_id

            det_resp = (await client.get(f"/api/renamer/operations/{op_id}")).json()
            assert len(det_resp["operation"]["items"]) == 3  # 2 videos + 1 subtitle

            rescrape_resp = await client.post(
                f"/api/renamer/operations/{op_id}/rescrape", json={"overwrite": True}
            )
            assert rescrape_resp.status_code == 200
            assert rescrape_resp.json()["scrape"]["nfo_written"] >= 3

            # 8. Undo via task endpoint -> moves files back & cleans NFO/artwork!
            undo_resp = await client.post(f"/api/tasks/{task_id}/undo")
            assert undo_resp.status_code == 200
            assert ep1_src.exists() and ep1_sub.exists() and ep2_src.exists()
            assert not dst_ep1.exists()
            assert not (show_root / "tvshow.nfo").exists()
            assert not (show_root / "poster.jpg").exists()
            after_undo = (await client.get(f"/api/tasks/{task_id}")).json()
            assert after_undo["status"] == TaskStatus.UNDONE.value


@pytest.mark.asyncio
async def test_qb_direct_download_hardlink_and_rootless_multifile(tmp_path: Path) -> None:
    """Verifies qBittorrent saves directly into qb_save_path (no task-xxx subfolder),
    resolves exact `content_path` (single file) and `/api/v2/torrents/files` (rootless multi-file),
    creates hardlinks preserving seeding files, and safely removes only hardlinks on undo."""
    media_root = tmp_path / "media"
    dl_dir = media_root / "downloads" / "ani-radar"
    dl_dir.mkdir(parents=True)

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'qb.db'}",
        media_root=media_root,
        default_downloader_type="qbittorrent",
        qb_base_url="http://qb.test:8080",
        qb_username="admin",
        qb_password="pwd",
        qb_save_path="/downloads/ani-radar",
        qb_relative_path="downloads/ani-radar",
        qb_default_target_dir="library/anime",
        qb_default_transfer_mode="hardlink",
        renamer_scraper_enabled=False,
        enable_scheduler=False,
    )

    h1 = "2222222222222222222222222222222222222222"
    h2 = "3333333333333333333333333333333333333333"

    # Put two separate downloads side-by-side directly in downloads/ani-radar (no task-xxx folders!)
    single_mkv = dl_dir / "[LoliHouse] Frieren - 01 [1080p].mkv"
    single_sub = dl_dir / "[LoliHouse] Frieren - 01 [1080p].chs.ass"
    single_mkv.write_bytes(b"single-ep-bytes")
    single_sub.write_text("single-sub", encoding="utf-8")

    # Another torrent's unrelated file in the exact same directory must NOT be touched!
    other_mkv = dl_dir / "[Other] Unrelated - 99 [1080p].mkv"
    other_mkv.write_bytes(b"unrelated")

    # Rootless multi-file torrent directly inside dl_dir
    multi_ep2 = dl_dir / "[ANi] Frieren - 02 [1080p].mkv"
    multi_sub2 = dl_dir / "[ANi] Frieren - 02 [1080p].cht.ass"
    multi_ep2.write_bytes(b"rootless-ep2")
    multi_sub2.write_text("rootless-sub2", encoding="utf-8")

    engine = BuiltinRenamerEngine(cfg, meta_fetcher=fake_meta_fetcher)

    with respx.mock(assert_all_called=False) as mock:
        mock.post("http://qb.test:8080/api/v2/auth/login").mock(
            return_value=httpx.Response(204, headers={"Set-Cookie": "QBT_SID_8080=sid-1"})
        )
        add_route = mock.post("http://qb.test:8080/api/v2/torrents/add").mock(
            return_value=httpx.Response(200, text="Ok.")
        )

        def _info_handler(request: httpx.Request) -> httpx.Response:
            hashes = request.url.params.get("hashes", "")
            if hashes == h1:
                return httpx.Response(
                    200,
                    json=[
                        {
                            "hash": h1,
                            "name": single_mkv.name,
                            "state": "stalledUP",
                            "progress": 1.0,
                            "save_path": "/downloads/ani-radar",
                            "content_path": f"/downloads/ani-radar/{single_mkv.name}",
                        }
                    ],
                )
            if hashes == h2:
                return httpx.Response(
                    200,
                    json=[
                        {
                            "hash": h2,
                            "name": "Rootless Multi",
                            "state": "stalledUP",
                            "progress": 1.0,
                            "save_path": "/downloads/ani-radar",
                            "content_path": "/downloads/ani-radar",
                        }
                    ],
                )
            return httpx.Response(200, json=[])

        mock.get("http://qb.test:8080/api/v2/torrents/info").mock(side_effect=_info_handler)
        mock.get("http://qb.test:8080/api/v2/torrents/files").mock(
            return_value=httpx.Response(
                200,
                json=[{"name": multi_ep2.name}, {"name": multi_sub2.name}],
            )
        )

        app = create_app(cfg, renamer_engine=engine)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # 1. Single-file torrent -> hardlinked without touching unrelated file in same folder!
                t1 = (
                    await client.post(
                        "/api/tasks/offline",
                        json={
                            "url": f"magnet:?xt=urn:btih:{h1}",
                            "downloader_type": "qbittorrent",
                            "bangumi_id": 400602,
                            "season": 1,
                        },
                    )
                ).json()
                # Verify qB savepath had NO /task-xxx suffix!
                add_body = add_route.calls.last.request.read().decode("utf-8")
                assert "savepath=%2Fdownloads%2Fani-radar" in add_body
                assert "task-" not in t1["ingest_relative_path"]

                p1 = (await client.post(f"/api/tasks/{t1['id']}/poll")).json()
                assert p1["status"] == TaskStatus.DONE.value
                assert p1["ingested_episodes"] == ["S01E01"]
                assert p1["ingest_relative_path"] == f"downloads/ani-radar/{single_mkv.name}"

                season_dir = media_root / "library" / "anime" / "葬送的芙莉莲 (2023)" / "Season 01"
                hl_ep1 = season_dir / "葬送的芙莉莲 - S01E01 [1080p].mkv"
                hl_sub1 = season_dir / "葬送的芙莉莲 - S01E01 [1080p].chs.ass"
                assert hl_ep1.exists() and single_mkv.exists()
                assert hl_ep1.stat().st_ino == single_mkv.stat().st_ino  # True hardlink!
                assert hl_sub1.exists() and single_sub.exists()
                assert other_mkv.exists()  # Unrelated file untouched!

                # Undo hardlink -> deletes target hardlink while keeping seeding source intact!
                undo1 = await client.post(f"/api/tasks/{t1['id']}/undo")
                assert undo1.status_code == 200
                assert not hl_ep1.exists()
                assert single_mkv.exists()

                # 2. Rootless multi-file torrent -> uses /api/v2/torrents/files exact list!
                t2 = (
                    await client.post(
                        "/api/tasks/offline",
                        json={
                            "url": f"magnet:?xt=urn:btih:{h2}",
                            "downloader_type": "qbittorrent",
                            "bangumi_id": 400602,
                            "season": 1,
                        },
                    )
                ).json()
                p2 = (await client.post(f"/api/tasks/{t2['id']}/poll")).json()
                assert p2["status"] == TaskStatus.DONE.value
                assert p2["ingested_episodes"] == ["S01E02"]
                hl_ep2 = season_dir / "葬送的芙莉莲 - S01E02 [1080p].mkv"
                hl_sub2 = season_dir / "葬送的芙莉莲 - S01E02 [1080p].cht.ass"
                assert hl_ep2.exists() and hl_sub2.exists()
                assert other_mkv.exists()


@pytest.mark.asyncio
async def test_naming_presets_crud_and_live_template_preview(tmp_path: Path) -> None:
    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'presets.db'}",
        media_root=tmp_path / "media",
        enable_scheduler=False,
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Seeded 3 single-layer naming presets exist
            listed = (await client.get("/api/renamer/naming-presets")).json()["presets"]
            assert len(listed) == 3
            assert any(p["id"] == "preset-simple" and p["is_default"] for p in listed)

            # 2. Template fields & live WYSIWYG preview
            fields_res = (await client.get("/api/renamer/fields")).json()
            assert len(fields_res["fields"]) >= 20

            prev = (
                await client.post(
                    "/api/renamer/preview-template",
                    json={
                        "templates": {
                            "episode": {
                                "pattern": "[{group}] {series} - S{season:02}E{episode:02} - {ep_title} [{resolution}]",
                                "output_mode": "filename",
                            }
                        },
                        "options": {"show_folder_template": "{series} ({year})"},
                    },
                )
            ).json()
            assert (
                prev["samples"]["episode"]["relative_path"]
                == "葬送的芙莉莲 (2023)/Season 01/[LoliHouse] 葬送的芙莉莲 - S01E05 - 死者的幻影 [1080p].mkv"
            )
            assert prev["samples"]["episode"]["subtitle_example"].endswith(".chs.ass")

            # 3. Create, update, duplicate, set default, export/import, delete
            created = (
                await client.post(
                    "/api/renamer/naming-presets",
                    json={
                        "name": "我的极简命名",
                        "templates": {
                            "episode": {"pattern": "{series} S{season:02}E{episode:02}"},
                        },
                    },
                )
            ).json()["preset"]
            pid = created["id"]
            assert created["name"] == "我的极简命名"

            dup = (await client.post(f"/api/renamer/naming-presets/{pid}/duplicate")).json()[
                "preset"
            ]
            assert dup["name"] == "我的极简命名 副本"

            set_def = (await client.post(f"/api/renamer/naming-presets/{pid}/default")).json()[
                "preset"
            ]
            assert set_def["is_default"] is True

            exported = (await client.get("/api/renamer/naming-presets/export")).json()
            assert len(exported["naming_presets"]) == 5

            del_res = await client.delete(f"/api/renamer/naming-presets/{dup['id']}")
            assert del_res.status_code == 200


@pytest.mark.asyncio
async def test_p115_monthly_quota_blocks_when_exceeded(tmp_path: Path) -> None:
    db_file = tmp_path / "quota.db"
    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{db_file}",
        media_root=tmp_path / "media",
        p115_staging_cid=10000,
        p115_monthly_quota=2,
        enable_scheduler=False,
    )
    fake_client = FakeP115Client()
    downloader = P115Downloader(cfg, client=fake_client)
    renamer = BuiltinRenamerEngine(cfg, meta_fetcher=fake_meta_fetcher)
    app = create_app(cfg, p115_downloader=downloader, renamer_engine=renamer)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            q0 = (await client.get("/api/p115/quota")).json()
            assert q0["used"] == 0
            assert q0["limit"] == 2
            assert q0["remaining"] == 2
            assert q0["exceeded"] is False

            # Submit 2 tasks -> both succeed and consume monthly quota
            for idx in (1, 2):
                h = f"{idx:040x}"
                r = await client.post(
                    "/api/tasks/offline",
                    json={"url": f"magnet:?xt=urn:btih:{h}", "bangumi_id": 400602},
                )
                assert r.status_code == 200
                assert r.json()["status"] == TaskStatus.SUBMITTED.value

            q2 = (await client.get("/api/p115/quota")).json()
            assert q2["used"] == 2
            assert q2["remaining"] == 0
            assert q2["exceeded"] is True

            # 3rd task must be queued as PENDING BEFORE calling 115 API and NOT increment used count
            r3 = await client.post(
                "/api/tasks/offline",
                json={"url": f"magnet:?xt=urn:btih:{3:040x}", "bangumi_id": 400602},
            )
            assert r3.status_code == 200
            body3 = r3.json()
            assert body3["status"] == TaskStatus.PENDING.value
            assert body3["error_message"] == ""
            assert "本月" in body3["renamer_message"] or "每月" in body3["renamer_message"]
            assert len(fake_client.tasks) == 2

            q3 = (await client.get("/api/p115/quota")).json()
            assert q3["used"] == 2
            assert q3["queued_count"] == 1

            # Raising monthly quota & running background poll_all_active auto-resumes the queued task
            cfg.p115_monthly_quota = 3
            async with app.state.db.session_factory() as s:
                await app.state.orchestrator.poll_all_active(s)

            t3_after = (await client.get(f"/api/tasks/{body3['id']}")).json()
            assert t3_after["status"] in (
                TaskStatus.SUBMITTED.value,
                TaskStatus.DOWNLOADING.value,
            )
            assert t3_after["submitted_at"] is not None
            assert len(fake_client.tasks) == 3

            q4 = (await client.get("/api/p115/quota")).json()
            assert q4["used"] == 3
            assert q4["queued_count"] == 0


@pytest.mark.asyncio
async def test_p115_daily_quota_and_cloud_quota_queue_resume(tmp_path: Path) -> None:
    """Verify daily quota queueing + FIFO auto-resume, cloud quota inspection, and
    115 server-side quota exhaustion gracefully deferring to PENDING instead of FAILED."""
    db_file = tmp_path / "daily_quota.db"
    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{db_file}",
        media_root=tmp_path / "media",
        p115_staging_cid=10000,
        p115_monthly_quota=1500,
        p115_daily_quota=1,
        enable_scheduler=False,
    )

    class _QuotaAwareFakeClient(FakeP115Client):
        def __init__(self) -> None:
            super().__init__()
            self.fail_with_cloud_quota = False

        async def clouddownload_quota_info(self, async_: bool = True) -> dict:
            # Match real 115 Cookie API (`?ac=get_quota_info`) schema: `total` (总数) + `quota` (剩余)
            return {"state": True, "total": 1500, "quota": 1200}

        async def clouddownload_task_add_url(self, payload: dict, async_: bool = True) -> dict:
            if self.fail_with_cloud_quota:
                return {"state": False, "errno": 10004, "error_msg": "本月离线配额已用完"}
            return await super().clouddownload_task_add_url(payload, async_=async_)

    fake_client = _QuotaAwareFakeClient()
    downloader = P115Downloader(cfg, client=fake_client)
    renamer = BuiltinRenamerEngine(cfg, meta_fetcher=fake_meta_fetcher)
    app = create_app(cfg, p115_downloader=downloader, renamer_engine=renamer)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Verify cloud quota is exposed via /api/p115/quota
            q0 = (await client.get("/api/p115/quota")).json()
            assert q0["daily_limit"] == 1
            assert q0["daily_used"] == 0
            assert q0["cloud"] == {"total": 1500, "used": 300, "surplus": 1200}

            # 1st task submits; 2nd & 3rd queue due to daily_quota=1
            t1 = (
                await client.post(
                    "/api/tasks/offline",
                    json={"url": f"magnet:?xt=urn:btih:{11:040x}", "bangumi_id": 400602},
                )
            ).json()
            t2 = (
                await client.post(
                    "/api/tasks/offline",
                    json={"url": f"magnet:?xt=urn:btih:{12:040x}", "bangumi_id": 400602},
                )
            ).json()
            t3 = (
                await client.post(
                    "/api/tasks/offline",
                    json={"url": f"magnet:?xt=urn:btih:{13:040x}", "bangumi_id": 400602},
                )
            ).json()

            assert t1["status"] == TaskStatus.SUBMITTED.value
            assert t2["status"] == TaskStatus.PENDING.value
            assert t3["status"] == TaskStatus.PENDING.value
            assert "今日" in t2["renamer_message"]

            q1 = (await client.get("/api/p115/quota")).json()
            assert q1["daily_used"] == 1
            assert q1["daily_exceeded"] is True
            assert q1["queued_count"] == 2

            # Raise daily quota to 2 -> poll_all_active drains t2 (FIFO) and keeps t3 queued
            cfg.p115_daily_quota = 2
            async with app.state.db.session_factory() as s:
                await app.state.orchestrator.poll_all_active(s)

            assert (await client.get(f"/api/tasks/{t2['id']}")).json()["status"] in (
                TaskStatus.SUBMITTED.value,
                TaskStatus.DOWNLOADING.value,
            )
            assert (await client.get(f"/api/tasks/{t3['id']}")).json()["status"] == TaskStatus.PENDING.value

            # Simulate 115 server-side quota error when quota raised further -> t3 stays PENDING (not FAILED)
            cfg.p115_daily_quota = 10
            fake_client.fail_with_cloud_quota = True
            async with app.state.db.session_factory() as s:
                await app.state.orchestrator.poll_all_active(s)

            t3_after = (await client.get(f"/api/tasks/{t3['id']}")).json()
            assert t3_after["status"] == TaskStatus.PENDING.value
            assert t3_after["error_message"] == ""
            assert "配额" in t3_after["renamer_message"]


@pytest.mark.asyncio
async def test_p115_19_digit_cid_precision_and_app_api_dir_id(tmp_path: Path) -> None:
    """Verify 19-digit 64-bit 115 CIDs are extracted accurately from `fs_files_app` (using `fid`,
    NOT parent `cid`), serialized as exact strings over JSON (no JS 53-bit truncation), and passed
    verbatim as `wp_path_id` when submitting offline tasks."""
    exact_cid_str = "3104829574910284719"
    exact_cid_int = int(exact_cid_str)
    submitted_wp_path_ids: list[int] = []

    class _AppDirClient:
        async def fs_files_app(self, payload: dict, async_: bool = True) -> dict:
            # App API returns `fc="0"`, `fn` (name), `fid` (folder's OWN 19-digit ID), `pid`/`cid` (parent!)
            return {
                "state": True,
                "data": [
                    {
                        "fc": "0",
                        "fn": "离线缓存",
                        "fid": exact_cid_str,
                        "pid": "0",
                        "cid": "0",
                    },
                    {
                        "fc": "1",
                        "fn": "ignore-file.mkv",
                        "fid": "9999999999999999991",
                        "pid": "0",
                    },
                ],
            }

        async def clouddownload_task_add_url(self, payload: dict, async_: bool = True) -> dict:
            submitted_wp_path_ids.append(int(payload["wp_path_id"]))
            return {"state": True, "info_hash": "ab" * 20}

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'cid19.db'}",
        media_root=tmp_path / "media",
        p115_cookies="UID=1",
        p115_staging_cid=0,
        p115_api_min_interval_ms=0,
        enable_scheduler=False,
    )
    dl = P115Downloader(cfg, client=_AppDirClient())
    app = create_app(cfg, p115_downloader=dl)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            res = (await client.get("/api/p115/dirs", params={"cid": "0"})).json()
            assert res["ok"] is True
            assert res["parent_cid"] == "0"
            assert res["dirs"] == [{"cid": exact_cid_str, "name": "离线缓存"}]

            # Save the exact 19-digit string CID via PUT /api/settings
            saved = (
                await client.put(
                    "/api/settings",
                    json={"settings": {"p115_staging_cid": exact_cid_str}},
                )
            ).json()["settings"]
            assert saved["p115_staging_cid"] == exact_cid_str
            assert cfg.p115_staging_cid == exact_cid_int

            # Submit offline task and confirm exact uncorrupted 19-digit wp_path_id reaches 115!
            sub = (
                await client.post(
                    "/api/tasks/offline",
                    json={"url": f"magnet:?xt=urn:btih:{'ab' * 20}", "bangumi_id": 400602},
                )
            ).json()
            assert sub["status"] == TaskStatus.SUBMITTED.value
            assert submitted_wp_path_ids == [exact_cid_int]


@pytest.mark.asyncio
async def test_activity_batch_task_and_operation_actions(tmp_path: Path) -> None:
    """Verify batch-retry, batch-rescrape, batch-undo, and batch-delete endpoints for both
    DownloadTask and RenamerOperation."""
    media_root = tmp_path / "media"
    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'batch_act.db'}",
        media_root=media_root,
        p115_staging_cid=10000,
        p115_staging_relative_path="115/downloads/ani-radar",
        p115_default_target_dir="115/library/anime",
        p115_mount_stable_checks=1,
        p115_api_min_interval_ms=0,
        enable_scheduler=False,
    )
    fake_client = FakeP115Client()
    downloader = P115Downloader(cfg, client=fake_client)
    renamer = BuiltinRenamerEngine(
        cfg, meta_fetcher=fake_meta_fetcher, image_downloader=fake_image_downloader
    )
    app = create_app(cfg, p115_downloader=downloader, renamer_engine=renamer)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1) Create a task, complete download + ingest so a RenamerOperation is recorded
            h1 = f"{101:040x}"
            t1 = (
                await client.post(
                    "/api/tasks/offline",
                    json={
                        "url": f"magnet:?xt=urn:btih:{h1}",
                        "bangumi_id": 400602,
                        "season": 1,
                        "scrape": False,
                    },
                )
            ).json()
            folder_name = "[VCB-Studio] Frieren [01-02]"
            fake_client.tasks[h1]["status"] = 2
            fake_client.tasks[h1]["file_id"] = 777001
            fake_client.folders[10000] = [{"cid": 777001, "n": folder_name}]
            src_dir = media_root / "115/downloads/ani-radar" / folder_name
            src_dir.mkdir(parents=True, exist_ok=True)
            (src_dir / "[VCB-Studio] Frieren - 01 [1080p].mkv").write_bytes(b"video-data")

            polled = (await client.post(f"/api/tasks/{t1['id']}/poll")).json()
            assert polled["status"] == TaskStatus.DONE.value
            op_id = polled["renamer_operation_id"]
            assert op_id

            # 2) Create a 2nd task, force it to FAILED, then batch-retry it
            h2 = f"{102:040x}"
            t2 = (
                await client.post(
                    "/api/tasks/offline",
                    json={"url": f"magnet:?xt=urn:btih:{h2}", "bangumi_id": 400602},
                )
            ).json()
            async with app.state.db.session_factory() as s:
                from app.models.task import DownloadTask

                row2 = await s.get(DownloadTask, t2["id"])
                assert row2 is not None
                row2.status = TaskStatus.FAILED
                row2.info_hash = ""
                row2.ingest_relative_path = ""
                await s.commit()

            retry_res = (
                await client.post(
                    "/api/tasks/batch-retry",
                    json={"task_ids": [t1["id"], t2["id"]]},
                )
            ).json()
            assert retry_res["ok"] is True
            assert retry_res["succeeded_count"] == 1
            assert retry_res["skipped_count"] == 1

            # 3) Batch rescrape via operations endpoint
            rescrape_res = (
                await client.post(
                    "/api/renamer/operations/batch-rescrape",
                    json={"operation_ids": [op_id], "overwrite": True},
                )
            ).json()
            assert rescrape_res["ok"] is True
            assert rescrape_res["rescraped_count"] == 1

            # 4) Batch undo via operations endpoint (also marks linked DownloadTask as undone)
            undo_res = (
                await client.post(
                    "/api/renamer/operations/batch-undo",
                    json={"operation_ids": [op_id]},
                )
            ).json()
            assert undo_res["ok"] is True
            assert undo_res["undone_count"] == 1
            t1_after_undo = (await client.get(f"/api/tasks/{t1['id']}")).json()
            assert t1_after_undo["status"] == TaskStatus.UNDONE.value

            # 5) Batch delete operations & batch delete tasks
            del_ops = (
                await client.post(
                    "/api/renamer/operations/batch-delete",
                    json={"operation_ids": [op_id]},
                )
            ).json()
            assert del_ops["deleted_count"] == 1

            del_tasks = (
                await client.post(
                    "/api/tasks/batch-delete",
                    json={"task_ids": [t1["id"], t2["id"]]},
                )
            ).json()
            assert del_tasks["deleted_count"] == 2
            assert (await client.get("/api/tasks")).json() == []


@pytest.mark.asyncio
async def test_failed_task_finite_auto_retry_and_non_retryable_skip(tmp_path: Path) -> None:
    """Verify transient failed tasks auto-retry up to `task_auto_retry_max_attempts` with backoff
    and stop once exhausted, while permanent auth/config errors are never auto-retried."""
    from datetime import datetime, timedelta, timezone

    from app.models.task import DownloadTask

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'auto_retry.db'}",
        media_root=tmp_path / "media",
        p115_staging_cid=10000,
        p115_api_min_interval_ms=0,
        task_auto_retry_max_attempts=2,
        task_auto_retry_base_delay_seconds=30,
        enable_scheduler=False,
    )

    class _FlakyClient(FakeP115Client):
        def __init__(self) -> None:
            super().__init__()
            self.fail_mode = "timeout"  # "timeout" | "auth" | "ok"

        async def clouddownload_task_add_url(self, payload: dict, async_: bool = True) -> dict:
            if self.fail_mode == "timeout":
                raise RuntimeError("ReadTimeout: upstream network unstable")
            if self.fail_mode == "auth":
                raise RuntimeError("115 Cookie 未配置，请先扫码登录")
            return await super().clouddownload_task_add_url(payload, async_=async_)

    fake_client = _FlakyClient()
    downloader = P115Downloader(cfg, client=fake_client)
    renamer = BuiltinRenamerEngine(cfg, meta_fetcher=fake_meta_fetcher)
    app = create_app(cfg, p115_downloader=downloader, renamer_engine=renamer)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1) Transient timeout -> fails but schedules auto-retry #1
            t1 = (
                await client.post(
                    "/api/tasks/offline",
                    json={"url": f"magnet:?xt=urn:btih:{201:040x}", "bangumi_id": 400602},
                )
            ).json()
            assert t1["status"] == TaskStatus.FAILED.value
            assert t1["retry_count"] == 0
            assert t1["next_retry_at"] is not None

            # Make due -> 1st auto-retry still times out -> schedules auto-retry #2
            past = datetime.now(timezone.utc) - timedelta(seconds=5)
            async with app.state.db.session_factory() as s:
                row = await s.get(DownloadTask, t1["id"])
                assert row is not None
                row.next_retry_at = past
                await s.commit()
                await app.state.orchestrator.poll_all_active(s)

            t1_r1 = (await client.get(f"/api/tasks/{t1['id']}")).json()
            assert t1_r1["status"] == TaskStatus.FAILED.value
            assert t1_r1["retry_count"] == 1
            assert t1_r1["next_retry_at"] is not None

            # Make due -> 2nd auto-retry still times out -> reaches max_attempts=2, stops scheduling
            async with app.state.db.session_factory() as s:
                row = await s.get(DownloadTask, t1["id"])
                assert row is not None
                row.next_retry_at = past
                await s.commit()
                await app.state.orchestrator.poll_all_active(s)

            t1_r2 = (await client.get(f"/api/tasks/{t1['id']}")).json()
            assert t1_r2["status"] == TaskStatus.FAILED.value
            assert t1_r2["retry_count"] == 2
            assert t1_r2["next_retry_at"] is None
            assert "最大自动重试次数" in t1_r2["renamer_message"]

            # 2) Transient failure that recovers on 1st auto-retry -> succeeds automatically
            t2 = (
                await client.post(
                    "/api/tasks/offline",
                    json={"url": f"magnet:?xt=urn:btih:{202:040x}", "bangumi_id": 400602},
                )
            ).json()
            assert t2["status"] == TaskStatus.FAILED.value
            assert t2["next_retry_at"] is not None

            fake_client.fail_mode = "ok"
            async with app.state.db.session_factory() as s:
                row = await s.get(DownloadTask, t2["id"])
                assert row is not None
                row.next_retry_at = past
                await s.commit()
                await app.state.orchestrator.poll_all_active(s)

            t2_ok = (await client.get(f"/api/tasks/{t2['id']}")).json()
            assert t2_ok["status"] in (TaskStatus.SUBMITTED.value, TaskStatus.DOWNLOADING.value)
            assert t2_ok["retry_count"] == 1
            assert t2_ok["next_retry_at"] is None

            # 3) Permanent auth/config error -> never schedules auto-retry
            fake_client.fail_mode = "auth"
            t3 = (
                await client.post(
                    "/api/tasks/offline",
                    json={"url": f"magnet:?xt=urn:btih:{203:040x}", "bangumi_id": 400602},
                )
            ).json()
            assert t3["status"] == TaskStatus.FAILED.value
            assert t3["next_retry_at"] is None


@pytest.mark.asyncio
async def test_renamer_decimal_episode_multi_season_and_bonus_subfolders(tmp_path: Path) -> None:
    """Reproduce and verify fixes for all 3 real-world BD pack target-path conflict classes:
    1. Decimal/half-episode (`12.5` must NOT collide with `05`).
    2. Multi-season BD pack (`Magia Record` S1 + `2nd SEASON` + `Final SEASON` -> S01/S02/S03).
    3. Bonus/extras subfolders (`[变身&技能集]`, `[舞蹈]`, plus arbitrary unrecognized subfolder)
       reclassified cleanly into Season 00 without colliding with main episodes."""
    from app.core.database import DatabaseManager

    media_root = tmp_path / "media"
    dl_root = media_root / "115/downloads"
    lib_root = media_root / "115/library"
    dl_root.mkdir(parents=True)
    lib_root.mkdir(parents=True)

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'renamer_cases.db'}",
        media_root=media_root,
        p115_default_target_dir="115/library",
        renamer_scraper_enabled=False,
        enable_scheduler=False,
    )
    db = DatabaseManager(cfg.database_url)
    await db.init_models()

    def _mock_meta(**kwargs) -> dict[str, Any]:
        bgm_id = kwargs.get("bangumi_id")
        names = {
            1001: "Hentatsu",
            1002: "Magia Record",
            1003: "Healin Good Precure",
        }
        title = names.get(bgm_id, "Test Anime")
        return {
            "source": "tmdb",
            "tmdb_id": bgm_id or 1,
            "bangumi_id": bgm_id,
            "media_type": "tv",
            "name": title,
            "original_name": title,
            "year": 2020,
            "seasons": [],
            "episodes": {},
        }

    engine = BuiltinRenamerEngine(cfg, meta_fetcher=_mock_meta)

    try:
        async with db.session_factory() as session:
            # --- Case 1: Decimal episode 12.5 vs 05 ---
            c1_dir = dl_root / "[ReinForce] Hentatsu"
            c1_dir.mkdir(parents=True)
            (c1_dir / "[ReinForce] Hentatsu 05 (BDRip 1920x1080 x264 FLAC).mkv").write_bytes(b"ep05")
            (c1_dir / "[ReinForce] Hentatsu 12.5 (BDRip 1920x1080 x264 FLAC).mkv").write_bytes(b"ep12.5")

            res1 = await engine.ingest(
                session,
                path="115/downloads/[ReinForce] Hentatsu",
                target_dir="115/library",
                bangumi_id=1001,
                media_type="tv",
                season=1,
                scrape=False,
            )
            assert res1.status == "done"
            targets1 = sorted(Path(t.target_path).name for t in (res1.targets or []))
            assert len(targets1) == 2
            assert any("S01E05" in name for name in targets1)
            assert any("S01E12.5" in name for name in targets1)

            # --- Case 2: Multi-season BD pack (S1 + 2nd SEASON + Final SEASON) ---
            c2_dir = dl_root / "[VCB-Studio] Magia Record Complete"
            for sub, fname in (
                ("Season 1", "[SweetSub&EnkanRec&VCB-Studio] Magia Record [01][Ma10p_1080p][x265_flac_aac].mkv"),
                ("Season 1", "[SweetSub&EnkanRec&VCB-Studio] Magia Record [02][Ma10p_1080p][x265_flac_aac].mkv"),
                ("2nd SEASON", "[SweetSub&EnkanRec&VCB-Studio] Magia Record 2nd SEASON [01][Ma10p_1080p][x265_flac_aac].mkv"),
                ("2nd SEASON", "[SweetSub&EnkanRec&VCB-Studio] Magia Record 2nd SEASON [02][Ma10p_1080p][x265_flac_aac].mkv"),
                ("Final SEASON", "[SweetSub&EnkanRec&VCB-Studio] Magia Record Final SEASON [01][Ma10p_1080p][x265_flac_aac].mkv"),
            ):
                p = c2_dir / sub
                p.mkdir(parents=True, exist_ok=True)
                (p / fname).write_bytes(b"magia")

            res2 = await engine.ingest(
                session,
                path="115/downloads/[VCB-Studio] Magia Record Complete",
                target_dir="115/library",
                bangumi_id=1002,
                media_type="tv",
                season=1,
                scrape=False,
            )
            assert res2.status == "done"
            t2_paths = [t.target_path for t in (res2.targets or [])]
            assert len(t2_paths) == 5
            assert any("S01E01" in p for p in t2_paths)
            assert any("S02E01" in p for p in t2_paths)
            assert any("S03E01" in p for p in t2_paths)

            # --- Case 3: BD pack with Chinese bonus subfolders ([变身&技能集], [舞蹈], and arbitrary unknown folder) ---
            c3_dir = dl_root / "[DBD-Raws] Healin Good Precure"
            (c3_dir / "正片").mkdir(parents=True)
            (c3_dir / "变身&技能集").mkdir(parents=True)
            (c3_dir / "舞蹈").mkdir(parents=True)
            (c3_dir / "角色动作展示").mkdir(parents=True)  # Arbitrary non-keyword bonus subfolder!

            for i in range(1, 5):
                (
                    c3_dir
                    / "正片"
                    / f"[DBD-Raws][Healin' Good 光之美少女][{i:02d}][1080P][BDRip][HEVC-10bit][FLAC].mkv"
                ).write_bytes(b"main")
            for i in range(1, 3):
                (
                    c3_dir
                    / "变身&技能集"
                    / f"[DBD-Raws][Healin' Good 光之美少女][变身&技能集][{i:02d}][1080P][BDRip][HEVC-10bit][FLAC].mkv"
                ).write_bytes(b"henshin")
                (
                    c3_dir
                    / "舞蹈"
                    / f"[DBD-Raws][Healin' Good 光之美少女][舞蹈][{i:02d}][1080P][BDRip][HEVC-10bit][FLAC].mkv"
                ).write_bytes(b"dance")
                (
                    c3_dir
                    / "角色动作展示"
                    / f"[DBD-Raws][Healin' Good 光之美少女][{i:02d}][1080P][BDRip].mkv"
                ).write_bytes(b"unknown-bonus")

            res3 = await engine.ingest(
                session,
                path="115/downloads/[DBD-Raws] Healin Good Precure",
                target_dir="115/library",
                bangumi_id=1003,
                media_type="tv",
                season=1,
                scrape=False,
            )
            assert res3.status == "done"
            t3_paths = [t.target_path for t in (res3.targets or [])]
            # 4 main episodes -> Season 01; 6 bonus videos -> Season 00 (no target-path conflicts!)
            s01_files = [p for p in t3_paths if "Season 01" in p]
            s00_files = [p for p in t3_paths if "Season 00" in p]
            assert len(s01_files) == 4
            assert len(s00_files) == 6
            assert len(set(t3_paths)) == 10

            # --- Case 4: Single unnumbered TV Special defaults cleanly to S01E01 (never `S01E `) ---
            c4_dir = dl_root / "[Airota&Haretahoo][PERSONA5 the Animation -THE DAY BREAKERS-][BD][GB][1080P]"
            c4_dir.mkdir(parents=True)
            (
                c4_dir
                / "[Airota&Haretahoo][PERSONA5 the Animation -THE DAY BREAKERS-][BD][GB][1080P].MP4"
            ).write_bytes(b"p5-special")

            res4 = await engine.ingest(
                session,
                path="115/downloads/[Airota&Haretahoo][PERSONA5 the Animation -THE DAY BREAKERS-][BD][GB][1080P]",
                target_dir="115/library",
                bangumi_id=1004,
                media_type="tv",
                season=1,
                scrape=False,
            )
            assert res4.status == "done"
            assert res4.targets and len(res4.targets) == 1
            t4_name = Path(res4.targets[0].target_path).name
            assert "S01E01" in t4_name
            assert "S01E " not in t4_name
    finally:
        await db.dispose()


def test_eio_move_retry_and_short_ascii_keyword_matching(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify FUSE Errno 5 (EIO) transient retry in `move_one`, template dangling `S01E` folding,
    and strict single-ASCII-word title matching (rejecting `BREAKERS` in `THE DAY BREAKERS`)."""
    import errno as errno_mod
    import shutil as shutil_mod

    from app.models.catalog import Series
    from app.services.indexers.auto_grabber import _release_matches_series_keywords
    from app.services.renamer_engine import executor as executor_mod
    from app.services.renamer_engine.template import render_pattern

    # 1. Transient EIO on 1st shutil.move call succeeds on 2nd attempt
    monkeypatch.setattr(executor_mod, "_TRANSIENT_IO_RETRY_DELAYS_MS", (0, 0))
    src = tmp_path / "src" / "ep01.mkv"
    dst = tmp_path / "dst" / "Season 01" / "ep01.mkv"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"payload")

    real_move = shutil_mod.move
    attempts = {"n": 0}

    def _flaky_move(s: str, d: str):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise OSError(errno_mod.EIO, "Input/output error")
        return real_move(s, d)

    monkeypatch.setattr(executor_mod.shutil, "move", _flaky_move)
    status, final_target, msg = executor_mod.move_one(
        src, dst, policy="skip", source_root=tmp_path, target_root=tmp_path
    )
    assert status == "done"
    assert attempts["n"] == 2
    assert final_target == dst
    assert dst.exists() and not src.exists()

    # 2. Dangling `S01E` when episode is blank folds cleanly to `S01`
    rendered, errs = render_pattern(
        "{series} - S{season:02}E{episode:02} [{group}].{ext}",
        {"series": "Test", "season": 1, "episode": "", "group": "Sub", "ext": "mp4"},
        {},
    )
    assert errs == []
    assert rendered == "Test - S01 [Sub].mp4"
    assert "S01E " not in rendered

    # 3. Single ASCII word title matching prevents false positives
    s_breakers = Series(bangumi_id=1, title="BREAKERS", search_keywords=["BREAKERS"])
    assert (
        _release_matches_series_keywords(
            "[Airota&Haretahoo][PERSONA5 the Animation -THE DAY BREAKERS-][BD][GB][1080P].MP4",
            s_breakers,
        )
        is False
    )
    assert (
        _release_matches_series_keywords("[LoliHouse] BREAKERS - 01 [WebRip 1080p].mkv", s_breakers)
        is True
    )
    assert (
        _release_matches_series_keywords("[DBD-Raws][BREAKERS][01][BDRip].mkv", s_breakers)
        is True
    )

    s_frieren = Series(bangumi_id=2, title="葬送的芙莉莲", search_keywords=["Frieren"])
    assert (
        _release_matches_series_keywords(
            "[VCB-Studio] Sousou no Frieren [01-28][Ma10p_1080p].mkv", s_frieren
        )
        is True
    )

    s_air = Series(bangumi_id=3, title="AIR", search_keywords=["AIR"])
    assert _release_matches_series_keywords("[LoliHouse] Fairy Tail - 01 [1080p].mkv", s_air) is False
    assert _release_matches_series_keywords("[VCB-Studio] AIR [01-12][BDRip].mkv", s_air) is True


@pytest.mark.asyncio
async def test_renamer_real_world_v029_batch_conflicts_resolved(tmp_path: Path) -> None:
    """Regression suite covering all 12 real-world renamer conflict failures found on v0.2.8:
    - CRC32 hash tags (`[065DE8E6]`, `[87E5A903]`, `[7E1CB320]`) never mis-parsed as episodes
    - `#05`/`#08`/`#06`/`#13` hash-prefixed episodes parsed accurately
    - `Summary`, `NC.Ver`, `ノンクレジットOP2/ED2`, `- OP / - ED`, `[图集]` classified as `special`
    - Parent folder `剧场版` does NOT poison numbered TV episodes into `movie`
    - Sequel title suffixes (`!` for Bokuben S2, `X` for Hamefura S2) split cleanly into S01/S02
    - Movie packs (`Promare` + `SIDE Galo`, `HELLO WORLD` + `Record 2027/2032`, Pokémon movies)
      disambiguate cleanly with companion `.chs.ass/.cht.ass` subtitles following."""
    from app.core.database import DatabaseManager

    media_root = tmp_path / "media"
    dl_root = media_root / "115/Ani-Radar"
    lib_root = media_root / "115/Anime"
    dl_root.mkdir(parents=True)
    lib_root.mkdir(parents=True)

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'v029_cases.db'}",
        media_root=media_root,
        p115_default_target_dir="115/Anime",
        renamer_scraper_enabled=False,
        enable_scheduler=False,
    )
    db = DatabaseManager(cfg.database_url)
    await db.init_models()

    def _mock_meta(**kwargs) -> dict[str, Any]:
        bgm_id = kwargs.get("bangumi_id")
        mt = kwargs.get("media_type") or "tv"
        return {
            "source": "tmdb",
            "tmdb_id": bgm_id or 1,
            "bangumi_id": bgm_id,
            "media_type": mt,
            "name": f"Work{bgm_id}",
            "original_name": f"Work{bgm_id}",
            "year": 2020,
            "seasons": [],
            "episodes": {},
        }

    engine = BuiltinRenamerEngine(cfg, meta_fetcher=_mock_meta)

    try:
        async with db.session_factory() as session:
            # 1. Promare movie + SIDE Galo + companion subtitles
            p1 = dl_root / "[SweetSub&VCB-Studio] Promare [Ma10p_1080p]"
            p1.mkdir(parents=True)
            for fn in (
                "[SweetSub&VCB-Studio] Promare [Ma10p_1080p][x265_flac].mkv",
                "[SweetSub&VCB-Studio] Promare [Ma10p_1080p][x265_flac].chs.ass",
                "[SweetSub&VCB-Studio] Promare [Ma10p_1080p][x265_flac].cht.ass",
                "[SweetSub&VCB-Studio] Promare SIDE Galo [Ma10p_1080p][x265_flac_aac].mkv",
                "[SweetSub&VCB-Studio] Promare SIDE Galo [Ma10p_1080p][x265_flac_aac].chs.ass",
            ):
                (p1 / fn).write_bytes(b"promare")
            r1 = await engine.ingest(
                session, path="115/Ani-Radar/" + p1.name, target_dir="115/Anime",
                bangumi_id=218713, media_type="movie", season=1, scrape=False,
            )
            assert r1.status == "done"
            assert len(r1.targets or []) == 5
            assert len({t.target_path for t in (r1.targets or [])}) == 5

            # 2. PSO2 Oracle (#06 vs #13 + ノンクレジットOP2/ED2 + CRC32)
            p2 = dl_root / "[AI-Raws][PSO2 Oracle]"
            p2.mkdir(parents=True)
            for fn in (
                "[AI-Raws] ファンタシースターオンライン2 エピソード・オラクル #02 (BD HEVC 1920x1080 yuv444p10le FLAC)[4143ECDB].mkv",
                "[AI-Raws] ファンタシースターオンライン2 エピソード・オラクル #06 (BD HEVC 1920x1080 yuv444p10le FLAC)[BE42AA49].mkv",
                "[AI-Raws] ファンタシースターオンライン2 エピソード・オラクル #13 (BD HEVC 1920x1080 yuv444p10le FLAC)[065DE8E6].mkv",
                "[AI-Raws] ファンタシースターオンライン2 エピソード・オラクル ノンクレジットOP2 (BD HEVC 1920x1080 yuv444p10le FLAC)[05D509B9].mkv",
                "[AI-Raws] ファンタシースターオンライン2 エピソード・オラクル ノンクレジットED2 (BD HEVC 1920x1080 yuv444p10le FLAC)[567F31EB].mkv",
            ):
                (p2 / fn).write_bytes(b"pso2")
            r2 = await engine.ingest(
                session, path="115/Ani-Radar/" + p2.name, target_dir="115/Anime",
                bangumi_id=277217, media_type="tv", season=1, scrape=False,
            )
            assert r2.status == "done"
            t2_paths = [t.target_path for t in (r2.targets or [])]
            assert len(t2_paths) == 5
            assert len([p for p in t2_paths if "Season 01" in p]) == 3
            assert len([p for p in t2_paths if "Season 00" in p]) == 2

            # 3. Arte (01 vs 09 with CRC32 + `- OP` / `- ED`)
            p3 = dl_root / "[Athbul-Khayal] Arte [arabic][BDRip 1920x1080 HEVC FLAC]"
            p3.mkdir(parents=True)
            for fn in (
                "[Athbul-Khayal] Arte - 01 [arabic][BDRip 1920x1080 HEVC FLAC][E1C0FC0A].mkv",
                "[Athbul-Khayal] Arte - 09 [arabic][BDRip 1920x1080 HEVC FLAC][7E1CB320].mkv",
                "[Athbul-Khayal] Arte - OP [BDRip 1920x1080 HEVC FLAC].mkv",
                "[Athbul-Khayal] Arte - ED [BDRip 1920x1080 HEVC FLAC].mkv",
            ):
                (p3 / fn).write_bytes(b"arte")
            r3 = await engine.ingest(
                session, path="115/Ani-Radar/" + p3.name, target_dir="115/Anime",
                bangumi_id=286650, media_type="tv", season=1, scrape=False,
            )
            assert r3.status == "done"
            assert len(r3.targets or []) == 4
            assert len({t.target_path for t in (r3.targets or [])}) == 4

            # 4. Fate/GO Summary + Kitsutsuki [12][NC.Ver] + Wataru TV+剧场版
            p4 = dl_root / "[DBD-Raws][Fate Grand Order][00-25TV全集]"
            p4.mkdir(parents=True)
            (p4 / "[DBD-Raws][Fate Grand Order Zettai Majuu Sensen Babylonia][01][1080P][BDRip][HEVC-10bit][FLAC].mkv").write_bytes(b"fgo1")
            (p4 / "[DBD-Raws][Fate Grand Order Zettai Majuu Sensen Babylonia][Summary][01][1080P][BDRip][HEVC-10bit][FLAC].mkv").write_bytes(b"fgos")
            r4 = await engine.ingest(
                session, path="115/Ani-Radar/" + p4.name, target_dir="115/Anime",
                bangumi_id=240835, media_type="tv", season=1, scrape=False,
            )
            assert r4.status == "done"
            assert len([t for t in (r4.targets or []) if "Season 01" in t.target_path]) == 1
            assert len([t for t in (r4.targets or []) if "Season 00" in t.target_path]) == 1

            p5 = dl_root / "[DBD-Raws][Kitsutsuki]"
            p5.mkdir(parents=True)
            (p5 / "[DBD-Raws][Kitsutsuki Tanteidokoro][12][1080P][BDRip][HEVC-10bit][FLAC].mkv").write_bytes(b"k12")
            (p5 / "[DBD-Raws][Kitsutsuki Tanteidokoro][12][NC.Ver][1080P][BDRip][HEVC-10bit][FLAC].mkv").write_bytes(b"k12nc")
            r5 = await engine.ingest(
                session, path="115/Ani-Radar/" + p5.name, target_dir="115/Anime",
                bangumi_id=278801, media_type="tv", season=1, scrape=False,
            )
            assert r5.status == "done"
            assert len(r5.targets or []) == 2

            # 5. Bokuben (`Dekinai` + `Dekinai!`) & Hamefura (`...` + `...X`) auto-split into S01 / S02
            p6 = dl_root / "[ReinForce] Otome Game"
            p6.mkdir(parents=True)
            (p6 / "[ReinForce] Otome Game no Hametsu Flag shika Nai Akuyaku Reijou ni Tensei Shiteshimatta... 01 (BDRip 1920x1080 x264 FLAC).mkv").write_bytes(b"h1")
            (p6 / "[ReinForce] Otome Game no Hametsu Flag shika Nai Akuyaku Reijou ni Tensei Shiteshimatta...X 01 (BDRip 1920x1080 x264 FLAC).mkv").write_bytes(b"h2")
            r6 = await engine.ingest(
                session, path="115/Ani-Radar/" + p6.name, target_dir="115/Anime",
                bangumi_id=264089, media_type="tv", season=1, scrape=False,
            )
            assert r6.status == "done"
            t6_paths = [t.target_path for t in (r6.targets or [])]
            assert any("S01E01" in p for p in t6_paths)
            assert any("S02E01" in p for p in t6_paths)

            # 6. Wataru `[01-09TV全集+剧场版]` parent dir does not poison TV episodes into movie
            p7 = dl_root / "[DBD-Raws][魔神英雄传 七魂的龙神丸][01-09TV全集+剧场版 再会]"
            p7.mkdir(parents=True)
            (p7 / "[DBD-Raws][魔神英雄传 七魂的龙神丸][01][1080P][BDRip][HEVC-10bit][FLAC].mkv").write_bytes(b"w1")
            (p7 / "[DBD-Raws][魔神英雄传 七魂的龙神丸][02][1080P][BDRip][HEVC-10bit][FLAC].mkv").write_bytes(b"w2")
            r7 = await engine.ingest(
                session, path="115/Ani-Radar/" + p7.name, target_dir="115/Anime",
                bangumi_id=292861, media_type="tv", season=1, scrape=False,
            )
            assert r7.status == "done"
            assert any("S01E01" in t.target_path for t in (r7.targets or []))
            assert any("S01E02" in t.target_path for t in (r7.targets or []))

            # 7. Kamen Rider Geats movie + [图集][01]
            p8 = dl_root / "[DBD-Raws][假面骑士极狐][剧场版][4位王者与黑狐][正片+特典映像]"
            p8.mkdir(parents=True)
            (p8 / "[DBD-Raws][假面骑士极狐][剧场版][4位王者与黑狐][1080P][BDRip][HEVC-10bit][FLACx2].mkv").write_bytes(b"g0")
            (p8 / "[DBD-Raws][假面骑士极狐][剧场版][4位王者与黑狐][图集][01][1080P][BDRip][HEVC-10bit][FLAC].mkv").write_bytes(b"g1")
            (p8 / "[DBD-Raws][假面骑士极狐][剧场版][4位王者与黑狐][图集][02][1080P][BDRip][HEVC-10bit][FLAC].mkv").write_bytes(b"g2")
            r8 = await engine.ingest(
                session, path="115/Ani-Radar/" + p8.name, target_dir="115/Anime",
                bangumi_id=240559, media_type="movie", season=1, scrape=False,
            )
            assert r8.status == "done"
            assert len(r8.targets or []) == 3
            assert len({t.target_path for t in (r8.targets or [])}) == 3
    finally:
        await db.dispose()


@pytest.mark.asyncio
async def test_v0210_folder_merge_multipart_duallang_spinoff_and_bdmv(tmp_path: Path) -> None:
    """Regression suite for the 6 fixes in v0.2.10:
    1. Existing bonus folder (SPs/CDs/Scans) merges files instead of failing with conflict.
    2. Multi-season pack with trailing digit (`Isekai Quartet` + `Isekai Quartet 2`) splits S01/S02.
    3. Same-episode `Part A` / `Part B` splits to `-part1` / `-part2`.
    4. Dual-language `[CHS]` + `[CHT]` pack keeps CHS and skips CHT.
    5. Same-folder main show + spin-off (`Toji No Miko` + `Mini Toji`) moves spin-off to Season 00.
    6. `BDMV` / `ISO` disc images are rejected by `match_bd_release` and `evaluate_release`.
    """
    from app.core.database import DatabaseManager
    from app.services.parser.anime_parser import evaluate_release, match_bd_release, parse_anime_title
    from app.services.renamer_engine.engine import BuiltinRenamerEngine

    # 6. BDMV / ISO rejection
    bdmv_title = "[BDMV] Doraemon The Movie (2020) 映画ドラえもん のび太の新恐竜 (ISO)"
    parsed_bdmv = parse_anime_title(bdmv_title)
    ok_bd, _, _, _, reasons_bd = match_bd_release(
        bdmv_title, parsed_bdmv, {"preferred_subgroups": [], "allow_any_fallback": True}, media_type="movie"
    )
    assert ok_bd is False
    assert any("BDMV/ISO" in r for r in reasons_bd)
    ok_ev, _, reasons_ev = evaluate_release(bdmv_title, parsed_bdmv, {})
    assert ok_ev is False
    assert any("BDMV/ISO" in r for r in reasons_ev)

    media_root = tmp_path / "media"
    dl_root = media_root / "115" / "Ani-Radar"
    lib_root = media_root / "115" / "Anime"
    dl_root.mkdir(parents=True)
    lib_root.mkdir(parents=True)

    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'v0210.db'}",
        media_root=media_root,
        p115_default_target_dir="115/Anime",
        p115_default_transfer_mode="move",
        renamer_scraper_enabled=False,
        enable_scheduler=False,
    )
    db = DatabaseManager(settings.database_url)
    await db.init_models()

    def fake_meta(tmdb_id=None, bangumi_id=None, media_type="tv", seasons=None, **_kwargs):
        names = {
            277727: "Fragtime",
            262865: "Isekai Quartet",
            269534: "Virtual-san wa Miteiru",
            255980: "MIX Meisei Story",
            267018: "Toji No Miko",
        }
        return {
            "tmdb_id": tmdb_id or bangumi_id,
            "bangumi_id": bangumi_id,
            "media_type": media_type or "tv",
            "name": names.get(bangumi_id, f"Show-{bangumi_id}"),
            "original_name": names.get(bangumi_id, f"Show-{bangumi_id}"),
            "year": "2020",
            "seasons": {},
        }

    engine = BuiltinRenamerEngine(settings, meta_fetcher=fake_meta)
    try:
        async with db.session_factory() as session:
            # 1. Existing SPs folder merges instead of conflict
            existing_sps = lib_root / "Fragtime (2020)" / "SPs"
            existing_sps.mkdir(parents=True)
            (existing_sps / "already_here.txt").write_text("keep")

            p1 = dl_root / "[Beatrice-Raws] Fragtime [BDRip 1920x1080 HEVC FLAC]"
            (p1 / "SPs").mkdir(parents=True)
            (p1 / "[Beatrice-Raws] Fragtime [BDRip 1920x1080 HEVC FLAC].mkv").write_bytes(b"frag")
            (p1 / "SPs" / "new_booklet.txt").write_text("new")
            r1 = await engine.ingest(
                session, path="115/Ani-Radar/" + p1.name, target_dir="115/Anime",
                bangumi_id=277727, media_type="movie", season=1, scrape=False,
            )
            assert r1.status == "done"
            assert (existing_sps / "already_here.txt").exists()
            assert (existing_sps / "new_booklet.txt").exists()

            # 2. Trailing season digit: Isekai Quartet + Isekai Quartet 2
            p2 = dl_root / "[VCB-Studio] Isekai Quartet"
            (p2 / "S1").mkdir(parents=True)
            (p2 / "S2").mkdir(parents=True)
            (p2 / "S1" / "[Airota&VCB-Studio] Isekai Quartet [01][Ma10p_1080p][x265_flac].mkv").write_bytes(b"iq1")
            (p2 / "S2" / "[VCB-Studio] Isekai Quartet 2 [01][Ma10p_1080p][x265_flac].mkv").write_bytes(b"iq2")
            r2 = await engine.ingest(
                session, path="115/Ani-Radar/" + p2.name, target_dir="115/Anime",
                bangumi_id=262865, media_type="tv", season=1, scrape=False,
            )
            assert r2.status == "done"
            t2 = [t.target_path for t in (r2.targets or [])]
            assert any("S01E01" in p for p in t2)
            assert any("S02E01" in p for p in t2)

            # 3. Part A / Part B same-episode split
            p3 = dl_root / "[LowPower-Raws] Virtual-san (BD 1080P x265 Ma10p FLAC)"
            p3.mkdir(parents=True)
            (p3 / "[LowPower-Raws] バーチャルさんはみている - 13 Part A (BD 1080P x265 Ma10p FLAC).mkv").write_bytes(b"pa")
            (p3 / "[LowPower-Raws] バーチャルさんはみている - 13 Part B (BD 1080P x265 Ma10p FLAC).mkv").write_bytes(b"pb")
            r3 = await engine.ingest(
                session, path="115/Ani-Radar/" + p3.name, target_dir="115/Anime",
                bangumi_id=269534, media_type="tv", season=1, scrape=False,
            )
            assert r3.status == "done"
            t3 = [t.target_path for t in (r3.targets or [])]
            assert any("-part1.mkv" in p for p in t3)
            assert any("-part2.mkv" in p for p in t3)

            # 4. Dual-language CHS + CHT pack keeps CHS and skips CHT
            p4 = dl_root / "[orion origin] Mix Meisei Story S2"
            (p4 / "CHS").mkdir(parents=True)
            (p4 / "CHT").mkdir(parents=True)
            (p4 / "CHS" / "[orion origin] Mix：Meisei Story S2 [01] [BDRip] [1080p] [CHS].mkv").write_bytes(b"chs1")
            (p4 / "CHT" / "[orion origin] Mix：Meisei Story S2 [01] [BDRip] [1080p] [CHT].mkv").write_bytes(b"cht1")
            (p4 / "CHS" / "[orion origin] Mix：Meisei Story S2 [02] [BDRip] [1080p] [CHS].mkv").write_bytes(b"chs2")
            (p4 / "CHT" / "[orion origin] Mix：Meisei Story S2 [02] [BDRip] [1080p] [CHT].mkv").write_bytes(b"cht2")
            r4 = await engine.ingest(
                session, path="115/Ani-Radar/" + p4.name, target_dir="115/Anime",
                bangumi_id=255980, media_type="tv", season=2, scrape=False,
            )
            assert r4.status == "done"
            assert len(r4.targets or []) == 2
            assert all("[CHS]" in t.original_path for t in (r4.targets or []))

            # 5. Same-folder main show + spin-off (`Toji No Miko` + `Mini Toji`)
            p5 = dl_root / "[ReinForce] Toji No Miko (BDRip 1920x1080 x264 FLAC)"
            p5.mkdir(parents=True)
            for ep in ("01", "02", "03"):
                (p5 / f"[ReinForce] Toji No Miko - {ep} (BDRip 1920x1080 x264 FLAC).mkv").write_bytes(b"main")
            for ep in ("01", "02"):
                (p5 / f"[ReinForce] Mini Toji - {ep} (BDRip 1920x1080 x264 FLAC).mkv").write_bytes(b"mini")
            r5 = await engine.ingest(
                session, path="115/Ani-Radar/" + p5.name, target_dir="115/Anime",
                bangumi_id=267018, media_type="tv", season=1, scrape=False,
            )
            assert r5.status == "done"
            t5 = [t.target_path for t in (r5.targets or [])]
            assert len([p for p in t5 if "Season 01" in p]) == 3
            assert len([p for p in t5 if "Season 00" in p]) == 2
    finally:
        await db.dispose()


@pytest.mark.asyncio
async def test_mikan_bangumi_id_resolution_subgroups_and_mikan_only_flow(tmp_path: Path) -> None:
    """Verify Mikan HTML resolver (404-safe, exact Bangumi ID match, subgroup extraction)
    and Mikan-only search/backfill + BD scanner Mikan RSS priority."""
    from app.core.database import DatabaseManager
    from app.models.catalog import EpisodeStatus, Series, SeriesEpisode
    from app.services.indexers.auto_grabber import AutoRssPoller
    from app.services.indexers.base import ReleaseItem
    from app.services.indexers.manager import IndexerManager
    from app.services.indexers.providers import MikanIndexer

    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'mikan_rss.db'}",
        media_root=tmp_path / "media",
        enable_scheduler=False,
    )
    mikan = MikanIndexer(settings)

    search_html = """
    <ul class="an-ul">
      <li><a href="/Home/Bangumi/3141">S1</a></li>
      <li><a href="/Home/Bangumi/3821">S2</a></li>
    </ul>
    """
    bangumi_3821_html = """
    <div>
      <a href="https://bgm.tv/subject/515759">Bangumi</a>
      <a class="subgroup-name subgroup-37" data-anchor="#37">&#x5343;&#x590F;&#x5B57;&#x5E55;&#x7EC4;</a>
      <a class="subgroup-name subgroup-611" data-anchor="#611">LoliHouse</a>
    </div>
    """

    async def fake_fetch_text(url: str, params: dict | None = None) -> str:
        if url.endswith("/Home/Search"):
            return search_html
        if url.endswith("/Home/Bangumi/3141"):
            raise RuntimeError("404 Not Found")
        if url.endswith("/Home/Bangumi/3821"):
            return bangumi_3821_html
        raise AssertionError(f"Unexpected URL: {url}")

    mikan._fetch_text = fake_fetch_text  # type: ignore[method-assign]

    resolved = await mikan.resolve_mikan_bangumi_id(515759, ["葬送的芙莉莲 第二季"])
    assert resolved is not None
    assert resolved["mikan_bangumi_id"] == "3821"
    assert resolved["bangumi_id"] == 515759
    assert [sg["id"] for sg in resolved["subgroups"]] == ["37", "611"]
    assert resolved["subgroups"][0]["name"] == "千夏字幕组"
    assert resolved["subgroups"][1]["name"] == "LoliHouse"

    # Verify search_missing_for_series uses Mikan-only RSS (never calls keyword search_all)
    db = DatabaseManager(settings.database_url)
    await db.init_models()
    try:
        idx_mgr = IndexerManager(settings)
        fake_mikan = MikanIndexer(settings)

        mikan_calls: list[tuple[str, str]] = []

        async def fake_fetch_bangumi(mid: str, subgroup_id: str = "", *, limit: int = 50):
            mikan_calls.append((mid, subgroup_id))
            return [
                ReleaseItem(
                    guid="mikan:hash1",
                    title="[LoliHouse] Frieren S2 - 01 [WebRip 1080p HEVC-10bit AAC].mkv",
                    indexer_name="mikan",
                    download_url="magnet:?xt=urn:btih:" + "a" * 40,
                    magnet_url="magnet:?xt=urn:btih:" + "a" * 40,
                    info_hash="a" * 40,
                    verified_series=True,
                )
            ]

        fake_mikan.fetch_bangumi = fake_fetch_bangumi  # type: ignore[method-assign]
        idx_mgr.builtin["mikan"] = fake_mikan

        async def forbidden_search_all(*_args, **_kwargs):
            raise AssertionError("Keyword search_all must NOT be called when mikan_bangumi_id is bound")

        idx_mgr.search_all = forbidden_search_all  # type: ignore[method-assign]

        poller = AutoRssPoller(idx_mgr, orchestrator=None)  # type: ignore[arg-type]
        async with db.session_factory() as session:
            s = Series(
                bangumi_id=515759,
                title="葬送的芙莉莲 第二季",
                original_title="葬送のフリーレン 第2期",
                media_type="tv",
                season=2,
                total_episodes=10,
                mikan_bangumi_id="3821",
                mikan_subgroup_id="611",
                mikan_subgroups=resolved["subgroups"],
                locked_subgroup="LoliHouse",
                filter_rules={"preferred_subgroups": ["LoliHouse"]},
            )
            session.add(s)
            await session.flush()
            session.add(
                SeriesEpisode(
                    series_id=s.id,
                    season=2,
                    ep_number=1,
                    ep_type=0,
                    title="EP 1",
                    air_date="2026-01-01",
                    status=EpisodeStatus.MISSING,
                )
            )
            await session.commit()

            res = await poller.search_missing_for_series(session, s, dry_run=True)
            assert mikan_calls == [("3821", "611")]
            assert len(res["grabbed"]) == 1
            assert res["grabbed"][0]["episode_key"] == 1
    finally:
        await db.dispose()









