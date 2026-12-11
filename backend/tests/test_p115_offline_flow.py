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
from app.services.renamer.client import AnimeRenamerClient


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
        }
        return {"state": True, "data": [{"info_hash": info_hash, "url": url}]}

    async def clouddownload_task(
        self, payload: dict[str, Any], *, async_: bool = False
    ) -> dict[str, Any]:
        h = payload["info_hash"].lower()
        if h not in self.tasks:
            return {"state": False, "error": "not found"}
        return {"state": True, "task": self.tasks[h]}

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

    # Base32 encoding of bytes 0x0123...4567 -> AEJUKZ4JVV6N4AJAJFGWJLZ6AEJUKZ4J
    import base64

    b32 = base64.b32encode(bytes.fromhex(hex_hash)).decode("ascii")
    assert extract_magnet_info_hash(f"magnet:?xt=urn:btih:{b32}") == hex_hash
    assert extract_magnet_info_hash("https://example.com/file.torrent") == ""


@pytest.mark.asyncio
async def test_full_115_offline_to_anime_renamer_closed_loop(tmp_path: Path) -> None:
    media_root = tmp_path / "media"
    media_root.mkdir()
    db_file = tmp_path / "test.db"

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{db_file}",
        media_root=media_root,
        p115_auth_mode="cookie",
        p115_cookies="UID=1; CID=2; SEID=3",
        p115_staging_cid=10000,
        p115_staging_relative_path="115/downloads/ani-radar",
        p115_default_target_dir="115/library/anime",
        p115_mount_stable_checks=2,
        p115_cleanup_staging_dir_on_done=True,
        p115_cleanup_offline_record_on_done=True,
        anime_renamer_base_url="http://anime-renamer:8080/api",
        anime_renamer_api_key="secret-key",
        webhook_base_url="http://ani-radar:8000",
        enable_scheduler=False,
    )

    fake_115 = FakeP115Client()
    downloader = P115Downloader(cfg, client=fake_115, task_list_cache_ttl=0.0)  # type: ignore[arg-type]

    with respx.mock(assert_all_called=False) as mock:
        ingest_route = mock.post("http://anime-renamer:8080/api/integration/ingest").mock(
            return_value=httpx.Response(
                200,
                json={
                    "job_id": "job-9999",
                    "status": "queued",
                    "async_mode": True,
                    "transfer_mode": "move",
                    "scrape": True,
                    "message": "任务已提交",
                },
            )
        )
        undo_route = mock.post("http://anime-renamer:8080/api/history/op-8888/undo").mock(
            return_value=httpx.Response(200, json={"ok": True, "message": "已撤销"})
        )

        renamer_client = AnimeRenamerClient(cfg)
        app = create_app(cfg, p115_downloader=downloader, renamer_client=renamer_client)

        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # 1. Submit 115 offline task bound to Bangumi/TMDB IDs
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
                task_cid = task["staging_folder_cid"]
                assert task["status"] == TaskStatus.SUBMITTED.value
                assert task["info_hash"] == "1111111111111111111111111111111111111111"
                assert task["ingest_relative_path"] == f"115/downloads/ani-radar/{task_id}"
                assert task_cid == 500001

                # 2. Poll while still downloading (status=1)
                r1 = (await client.post(f"/api/tasks/{task_id}/poll")).json()
                assert r1["status"] == TaskStatus.DOWNLOADING.value
                assert r1["download_progress"] == 10.0

                # 3. Cloud flips status=2, BUT folder is still empty -> must NOT trigger Renamer yet!
                fake_115.tasks[task["info_hash"]]["status"] = 2
                fake_115.tasks[task["info_hash"]]["percentDone"] = 100.0
                r2 = (await client.post(f"/api/tasks/{task_id}/poll")).json()
                assert r2["status"] == TaskStatus.DOWNLOADING.value
                assert r2["download_progress"] == 99.9
                assert not ingest_route.called

                # 4. Files materialize in 115 cloud folder, but local FUSE mount hasn't refreshed yet
                fake_115.folders[task_cid] = [
                    {"fid": 9001, "n": "raw_01.mkv"},
                    {"fid": 9002, "n": "raw_02.mkv"},
                ]
                r3 = (await client.post(f"/api/tasks/{task_id}/poll")).json()
                assert r3["status"] == TaskStatus.WAITING_MOUNT.value
                assert r3["cloud_file_count"] == 2
                assert not ingest_route.called

                # 5. Mount path appears -> 1st stable hit (needs 2 consecutive identical hits)
                mounted_dir = media_root / task["ingest_relative_path"]
                mounted_dir.mkdir(parents=True)
                (mounted_dir / "raw_01.mkv").write_bytes(b"video-bytes-1")
                (mounted_dir / "raw_02.mkv").write_bytes(b"video-bytes-2")
                r4 = (await client.post(f"/api/tasks/{task_id}/poll")).json()
                assert r4["status"] == TaskStatus.WAITING_MOUNT.value
                assert r4["mount_stable_hits"] == 1
                assert not ingest_route.called

                # 6. 2nd consecutive stable hit -> triggers Anime Renamer!
                r5 = (await client.post(f"/api/tasks/{task_id}/poll")).json()
                assert r5["status"] == TaskStatus.INGESTING.value
                assert r5["renamer_job_id"] == "job-9999"
                assert ingest_route.called

                sent_req = ingest_route.calls.last.request
                assert sent_req.headers["X-API-Key"] == "secret-key"
                sent_body = sent_req.read().decode("utf-8")
                assert f'"external_ref":"{task_id}"' in sent_body.replace(" ", "")
                assert '"bangumi_id":400602' in sent_body.replace(" ", "")
                assert '"tmdb_id":209867' in sent_body.replace(" ", "")
                assert '"transfer_mode":"move"' in sent_body.replace(" ", "")

                # Simulate Anime Renamer moved all files out of 115 staging folder
                fake_115.folders[task_cid] = []

                # 7. Anime Renamer sends Webhook back with standardized targets
                hook_resp = await client.post(
                    "/api/hooks/anime-renamer",
                    json={
                        "event": "integration.ingest.completed",
                        "job_id": "job-9999",
                        "external_ref": task_id,
                        "status": "done",
                        "operation_id": "op-8888",
                        "scan_id": "scan-7777",
                        "transfer_mode": "move",
                        "work": {
                            "title": "葬送的芙莉莲",
                            "tmdb_id": 209867,
                            "bangumi_id": 400602,
                        },
                        "counts": {"done": 2, "failed": 0, "total": 2},
                        "targets": [
                            {
                                "original_path": f"/media/{task['ingest_relative_path']}/raw_01.mkv",
                                "target_path": "/media/115/library/anime/葬送的芙莉莲 (2023)/Season 01/葬送的芙莉莲 - S01E01 [1080p].mkv",
                                "category": "video",
                                "status": "done",
                            },
                            {
                                "original_path": f"/media/{task['ingest_relative_path']}/raw_02.mkv",
                                "target_path": "/media/115/library/anime/葬送的芙莉莲 (2023)/Season 01/葬送的芙莉莲 - S01E02 [1080p].mkv",
                                "category": "video",
                                "status": "done",
                            },
                        ],
                        "message": "入库完成（成功 2）",
                    },
                )
                assert hook_resp.status_code == 200
                hook_data = hook_resp.json()
                assert hook_data["matched"] is True
                final_task = hook_data["task"]
                assert final_task["status"] == TaskStatus.DONE.value
                assert final_task["renamer_operation_id"] == "op-8888"
                assert final_task["ingested_episodes"] == ["S01E01", "S01E02"]
                # Verify empty staging folder & offline record were cleaned up
                assert task_cid in fake_115.deleted_cids
                assert task["info_hash"] in fake_115.deleted_hashes

                # 8. Test Undo via Anime Renamer
                undo_resp = await client.post(f"/api/tasks/{task_id}/undo")
                assert undo_resp.status_code == 200
                assert undo_route.called
                after_undo = (await client.get(f"/api/tasks/{task_id}")).json()
                assert after_undo["status"] == TaskStatus.UNDONE.value


@pytest.mark.asyncio
async def test_instant_transfer_vanished_from_list_and_webhook_without_targets(tmp_path: Path) -> None:
    """Covers two real-world edge cases:
    1. 115 instant-transfer task vanishes from task_list -> detected via isolated folder files.
    2. Anime Renamer webhook omits `targets` -> Ani-Radar fetches `/api/integration/jobs/{job_id}`.
    """
    media_root = tmp_path / "media"
    media_root.mkdir()
    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test2.db'}",
        media_root=media_root,
        p115_auth_mode="open",
        p115_access_token="tok",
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
        mock.post("http://anime-renamer:8080/api/integration/ingest").mock(
            return_value=httpx.Response(200, json={"job_id": "job-open-1", "status": "queued"})
        )
        job_detail_route = mock.get("http://anime-renamer:8080/api/integration/jobs/job-open-1").mock(
            return_value=httpx.Response(
                200,
                json={
                    "job_id": "job-open-1",
                    "status": "done",
                    "operation_id": "op-open-1",
                    "targets": [
                        {
                            "target_path": "/media/115/library/anime/Test/Season 02/Test - S02E05.mkv",
                            "category": "video",
                            "status": "done",
                        }
                    ],
                },
            )
        )

        app = create_app(cfg, p115_downloader=downloader, renamer_client=AnimeRenamerClient(cfg))
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                task = (
                    await client.post(
                        "/api/tasks/offline",
                        json={
                            "url": "magnet:?xt=urn:btih:2222222222222222222222222222222222222222",
                            "bangumi_id": 500001,
                            "season": 2,
                        },
                    )
                ).json()
                task_id = task["id"]
                task_cid = task["staging_folder_cid"]

                # Simulate instant-transfer: task removed from offline list, file already in staging folder
                fake_115.tasks.clear()
                fake_115.folders[task_cid] = [{"fid": 1, "fn": "ep05.mkv"}]

                polled = (await client.post(f"/api/tasks/{task_id}/poll")).json()
                assert polled["status"] == TaskStatus.INGESTING.value
                assert polled["renamer_job_id"] == "job-open-1"

                # Webhook without `targets` -> should fetch job detail automatically
                hook = (
                    await client.post(
                        "/api/hooks/anime-renamer",
                        json={
                            "event": "integration.ingest.completed",
                            "job_id": "job-open-1",
                            "external_ref": task_id,
                            "status": "done",
                            "operation_id": "op-open-1",
                            "counts": {"done": 1, "total": 1},
                        },
                    )
                ).json()
                assert job_detail_route.called
                assert hook["task"]["status"] == TaskStatus.DONE.value
                assert hook["task"]["ingested_episodes"] == ["S02E05"]


@pytest.mark.asyncio
async def test_115_failure_and_missed_webhook_reconcile(tmp_path: Path) -> None:
    media_root = tmp_path / "media"
    media_root.mkdir()
    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test3.db'}",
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
        ingest_route = mock.post("http://anime-renamer:8080/api/integration/ingest").mock(
            return_value=httpx.Response(200, json={"job_id": "job-rec-1", "status": "queued"})
        )
        mock.get("http://anime-renamer:8080/api/integration/jobs/job-rec-1").mock(
            return_value=httpx.Response(
                200,
                json={
                    "job_id": "job-rec-1",
                    "status": "done",
                    "operation_id": "op-rec-1",
                    "targets": [
                        {
                            "target_path": "/media/115/library/anime/Show/Season 01/Show - S01E03.mkv",
                            "category": "video",
                            "status": "done",
                            "season": 1,
                            "episode": 3,
                        }
                    ],
                },
            )
        )

        app = create_app(cfg, p115_downloader=downloader, renamer_client=AnimeRenamerClient(cfg))
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # Case A: 115 offline fails (status=-1) -> should NOT trigger Anime Renamer
                failed_task = (
                    await client.post(
                        "/api/tasks/offline",
                        json={
                            "url": "magnet:?xt=urn:btih:3333333333333333333333333333333333333333",
                            "bangumi_id": 600001,
                        },
                    )
                ).json()
                fake_115.tasks[failed_task["info_hash"]]["status"] = -1
                fake_115.tasks[failed_task["info_hash"]]["errmsg"] = "违规资源无法离线"
                res_fail = (await client.post(f"/api/tasks/{failed_task['id']}/poll")).json()
                assert res_fail["status"] == TaskStatus.FAILED.value
                assert "违规资源" in res_fail["error_message"]
                assert not ingest_route.called

                # Case B: Webhook missed -> poll reconciles via GET /api/integration/jobs/{job_id}
                rec_task = (
                    await client.post(
                        "/api/tasks/offline",
                        json={
                            "url": "magnet:?xt=urn:btih:4444444444444444444444444444444444444444",
                            "bangumi_id": 600002,
                            "season": 1,
                        },
                    )
                ).json()
                fake_115.tasks[rec_task["info_hash"]]["status"] = 2
                fake_115.folders[rec_task["staging_folder_cid"]] = [{"fid": 10, "n": "03.mkv"}]
                # First poll submits to Anime Renamer
                r_ingest = (await client.post(f"/api/tasks/{rec_task['id']}/poll")).json()
                assert r_ingest["status"] == TaskStatus.INGESTING.value
                # Next poll reconciles finished job without receiving webhook
                r_done = (await client.post(f"/api/tasks/{rec_task['id']}/poll")).json()
                assert r_done["status"] == TaskStatus.DONE.value
                assert r_done["renamer_operation_id"] == "op-rec-1"
                assert r_done["ingested_episodes"] == ["S01E03"]


@pytest.mark.asyncio
async def test_p115_edge_cases_and_api_validation(tmp_path: Path) -> None:
    """Verify config API, validation, duplicate 10008, existing folder fallback,
    mount size-change stability guard, conflict status, and path traversal guard."""
    from app.services.ingest.mount_checker import MountReadinessChecker

    media_root = tmp_path / "media"
    media_root.mkdir()
    cookies_file = tmp_path / "cookies.txt"

    # 1. Path traversal guard in MountReadinessChecker
    checker = MountReadinessChecker(media_root)
    with pytest.raises(ValueError, match="escapes MEDIA_ROOT"):
        checker.resolve_path("../../etc/passwd")

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test4.db'}",
        media_root=media_root,
        p115_auth_mode="cookie",
        p115_cookies="",
        p115_cookies_file=str(cookies_file),
        p115_staging_cid=10000,
        p115_staging_relative_path="115/downloads/ani-radar",
        p115_mount_stable_checks=2,
        anime_renamer_base_url="http://anime-renamer:8080/api",
        webhook_base_url="http://ani-radar:8000",
        enable_scheduler=False,
    )

    class EdgeCaseFakeP115(FakeP115Client):
        async def fs_mkdir(self, payload: dict[str, Any], *, async_: bool = False) -> dict[str, Any]:
            # Simulate folder already exists -> must fall back to listing parent_cid
            pid = int(payload["pid"])
            name = payload["cname"]
            existing_cid = 777777
            self.folders.setdefault(pid, []).append({"cid": existing_cid, "n": name})
            self.folders.setdefault(existing_cid, [])
            return {"state": False, "errno": 20004, "error": "该目录名称已存在"}

        async def clouddownload_task_add_url(
            self, payload: dict[str, Any], *, async_: bool = False
        ) -> dict[str, Any]:
            # Simulate 115 errcode=10008 (task already exists)
            url = payload["url"]
            h = extract_magnet_info_hash(url)
            self.tasks[h] = {
                "info_hash": h,
                "url": url,
                "name": "DuplicateMagnet",
                "status": 2,
                "percentDone": 100.0,
                "wp_path_id": payload["wp_path_id"],
            }
            return {"state": False, "errcode": 10008, "error_msg": "任务已存在"}

    fake_115 = EdgeCaseFakeP115()
    downloader = P115Downloader(cfg, client=None, task_list_cache_ttl=0.0)

    with respx.mock(assert_all_called=False) as mock:
        mock.get("http://anime-renamer:8080/api/health").mock(
            return_value=httpx.Response(200, json={"status": "ok"})
        )
        mock.get("http://anime-renamer:8080/api/groups").mock(
            return_value=httpx.Response(200, json=[{"id": "g1", "name": "Anime"}])
        )
        mock.get("http://anime-renamer:8080/api/naming-presets").mock(
            return_value=httpx.Response(200, json=[{"id": "p1", "name": "Default"}])
        )
        ingest_route = mock.post("http://anime-renamer:8080/api/integration/ingest").mock(
            return_value=httpx.Response(200, json={"job_id": "job-edge-1", "status": "queued"})
        )

        app = create_app(cfg, p115_downloader=downloader, renamer_client=AnimeRenamerClient(cfg))
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # Health & Renamer test endpoint
                assert (await client.get("/api/health")).json()["status"] == "ok"
                renamer_test = await client.get("/api/renamer/test")
                assert renamer_test.status_code == 200
                assert renamer_test.json()["ok"] is True

                # Unconfigured 115 test returns 400 cleanly
                bad_test = await client.post("/api/p115/test")
                assert bad_test.status_code == 400

                # Update config via API & verify cookie persisted to disk
                cfg_resp = await client.post(
                    "/api/p115/config",
                    json={"cookies": "UID=99; CID=88; SEID=77", "staging_cid": 10000},
                )
                assert cfg_resp.status_code == 200
                assert cookies_file.read_text(encoding="utf-8") == "UID=99; CID=88; SEID=77"

                # Inject fake client after config reset to test authenticated paths
                downloader._client = fake_115  # type: ignore[assignment]
                ok_test = await client.post("/api/p115/test")
                assert ok_test.status_code == 200
                assert ok_test.json()["ok"] is True

                # Validation: missing both bangumi_id and tmdb_id -> 422
                bad_task = await client.post(
                    "/api/tasks/offline",
                    json={"url": "magnet:?xt=urn:btih:5555555555555555555555555555555555555555"},
                )
                assert bad_task.status_code == 422

                # Submit with duplicate 10008 + existing folder fallback
                task = (
                    await client.post(
                        "/api/tasks/offline",
                        json={
                            "url": "magnet:?xt=urn:btih:5555555555555555555555555555555555555555",
                            "tmdb_id": 209867,
                            "season": 1,
                        },
                    )
                ).json()
                task_id = task["id"]
                assert task["status"] == TaskStatus.SUBMITTED.value
                assert task["staging_folder_cid"] == 777777

                # Undo before operation_id exists -> 400
                assert (await client.post(f"/api/tasks/{task_id}/undo")).status_code == 400

                # Cloud has file, mount directory appears, then file size grows -> resets stability!
                fake_115.folders[777777] = [{"fid": 1, "n": "ep01.mkv"}]
                mounted_dir = media_root / task["ingest_relative_path"]
                mounted_dir.mkdir(parents=True)
                (mounted_dir / "ep01.mkv").write_bytes(b"12345")

                p1 = (await client.post(f"/api/tasks/{task_id}/poll")).json()
                assert p1["status"] == TaskStatus.WAITING_MOUNT.value
                assert p1["mount_stable_hits"] == 1
                assert not ingest_route.called

                # File size changes (still syncing) -> must reset hits to 1 and NOT trigger!
                (mounted_dir / "ep01.mkv").write_bytes(b"1234567890")
                p2 = (await client.post(f"/api/tasks/{task_id}/poll")).json()
                assert p2["status"] == TaskStatus.WAITING_MOUNT.value
                assert p2["mount_stable_hits"] == 1
                assert not ingest_route.called

                # Next poll with unchanged size -> hits reaches 2 -> triggers Renamer!
                p3 = (await client.post(f"/api/tasks/{task_id}/poll")).json()
                assert p3["status"] == TaskStatus.INGESTING.value
                assert ingest_route.called

                # Webhook reports `conflict` -> status becomes conflict, folder NOT deleted
                hook = (
                    await client.post(
                        "/api/hooks/anime-renamer",
                        json={
                            "event": "integration.ingest.completed",
                            "job_id": "job-edge-1",
                            "external_ref": task_id,
                            "status": "conflict",
                            "operation_id": "op-conflict-1",
                            "counts": {"done": 0, "conflict": 1, "total": 1},
                            "targets": [],
                            "message": "目标文件已存在冲突",
                        },
                    )
                ).json()
                assert hook["task"]["status"] == TaskStatus.CONFLICT.value
                assert 777777 not in fake_115.deleted_cids

                # List tasks filtered by status=conflict & 404 check
                listed = (await client.get("/api/tasks", params={"status": "conflict"})).json()
                assert len(listed) == 1 and listed[0]["id"] == task_id
                assert (await client.get("/api/tasks/non-existent")).status_code == 404


@pytest.mark.asyncio
async def test_115_new_display_status_finished_and_torrent_to_magnet(tmp_path: Path) -> None:
    """Lock in real 2026 115 response format where finished tasks report
    status=1, percentDone=0, display_status='finished', display_percent=100."""
    from app.services.downloaders.torrent import torrent_bytes_to_magnet

    # Minimal valid bencoded .torrent payload
    torrent_bytes = (
        b"d8:announce25:http://tracker.test/annou4:info"
        b"d6:lengthi1024e4:name10:ep01_t.mkv12:piece lengthi16384e6:pieces20:"
        + b"\x00" * 20
        + b"ee"
    )
    tinfo = torrent_bytes_to_magnet(torrent_bytes)
    assert len(tinfo.info_hash) == 40
    assert tinfo.name == "ep01_t.mkv"
    assert f"xt=urn:btih:{tinfo.info_hash}" in tinfo.magnet_url

    cfg = Settings(p115_staging_cid=10000)
    fake_115 = FakeP115Client()
    downloader = P115Downloader(cfg, client=fake_115, task_list_cache_ttl=0.0)  # type: ignore[arg-type]

    submitted = await downloader.submit("task-new-fmt", tinfo.magnet_url)
    fake_115.tasks[submitted.info_hash].update(
        {
            "status": 1,
            "percentDone": 0,
            "display_percent": 100,
            "display_status": "finished",
            "status_text": "下载成功",
        }
    )
    fake_115.folders[submitted.staging_folder_cid] = [{"fid": "999", "fn": "ep01_t.mkv", "fc": "1"}]

    poll_res = await downloader.poll(
        info_hash=submitted.info_hash,
        source_url=tinfo.magnet_url,
        staging_folder_cid=submitted.staging_folder_cid,
    )
    assert poll_res.state.value == "completed"
    assert poll_res.progress == 100.0
    assert poll_res.file_count == 1


@pytest.mark.asyncio
async def test_qbittorrent_v5_3_login_and_json_torrents_add() -> None:
    """Verify qBittorrent v5.3+ WebAPI (HTTP 204 login, QBT_SID_<port> cookie, JSON torrents/add)."""
    from app.services.downloaders.qbittorrent import QBittorrentDownloader, QBittorrentError

    cfg = Settings(
        qb_base_url="http://qb.test:8081",
        qb_username="admin",
        qb_password="secret",
        qb_save_path="/downloads/ani-radar",
        qb_relative_path="downloads/ani-radar",
        qb_category="ani-radar",
    )

    with respx.mock(assert_all_called=False) as mock:
        mock.post("http://qb.test:8081/api/v2/auth/login").mock(
            return_value=httpx.Response(
                204,
                headers={"Set-Cookie": "QBT_SID_8081=abc123; HttpOnly; Path=/"},
            )
        )
        mock.post("http://qb.test:8081/api/v2/torrents/add").mock(
            side_effect=[
                # v5.3+ success JSON with added_torrent_ids (even for non-magnet HTTP .torrent URL)
                httpx.Response(
                    200,
                    json={
                        "added_torrent_ids": ["58600a47de0792351a0227d621e67298c518413b"],
                        "failure_count": 0,
                        "pending_count": 0,
                        "success_count": 1,
                    },
                ),
                # v5.3+ rejected JSON
                httpx.Response(
                    200,
                    json={
                        "added_torrent_ids": [],
                        "failure_count": 1,
                        "pending_count": 0,
                        "success_count": 0,
                    },
                ),
                # legacy <=5.2 plain-text Ok.
                httpx.Response(200, text="Ok."),
            ]
        )

        qb = QBittorrentDownloader(cfg)
        sub = await qb.submit("task-qb-v53", "https://mikanani.me/Download/test.torrent")
        assert sub.info_hash == "58600a47de0792351a0227d621e67298c518413b"
        assert sub.ingest_relative_path == "downloads/ani-radar/task-qb-v53"

        with pytest.raises(QBittorrentError):
            await qb.submit("task-qb-fail", "https://mikanani.me/Download/bad.torrent")

        sub_legacy = await qb.submit(
            "task-qb-legacy",
            "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
        )
        assert sub_legacy.info_hash == "0123456789abcdef0123456789abcdef01234567"


@pytest.mark.asyncio
async def test_workflow_preset_integration_and_precedence(tmp_path: Path) -> None:
    """Verify workflow_preset_id config (global + per-downloader), omission of unset overrides
    so Anime Renamer's workflow preset controls transfer_mode/scrape, and /api/renamer/integration-config."""
    import json

    cfg = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'wf.db'}",
        media_root=tmp_path / "media",
        p115_staging_cid=10000,
        p115_default_transfer_mode="",
        p115_workflow_preset_id="wf-115-move",
        qb_default_transfer_mode="",
        qb_workflow_preset_id="wf-qb-hardlink",
        anime_renamer_base_url="http://renamer.test/api",
        anime_renamer_api_key="wf-key",
        anime_renamer_default_workflow_preset_id="wf-global",
        anime_renamer_default_scrape=None,
        p115_check_mount_readiness=False,
        enable_scheduler=False,
    )
    fake_115 = FakeP115Client()
    downloader = P115Downloader(cfg, client=fake_115, task_list_cache_ttl=0.0)  # type: ignore[arg-type]

    with respx.mock(assert_all_called=False) as mock:
        mock.get("http://renamer.test/api/health").mock(
            return_value=httpx.Response(200, json={"status": "ok"})
        )
        mock.get("http://renamer.test/api/groups").mock(
            return_value=httpx.Response(200, json={"groups": []})
        )
        mock.get("http://renamer.test/api/naming-presets").mock(
            return_value=httpx.Response(200, json={"presets": []})
        )
        mock.get("http://renamer.test/api/integration/config").mock(
            return_value=httpx.Response(
                200,
                json={
                    "default_workflow_preset_id": "preset-simple",
                    "default_workflow_preset_name": "简洁命名",
                    "workflow_presets": [
                        {
                            "id": "wf-115-move",
                            "name": "115 云端整理",
                            "naming_preset_id": "preset-jellyfin",
                            "transfer_mode": "move",
                            "scraper_enabled": False,
                            "is_default": False,
                        }
                    ],
                },
            )
        )
        ingest_route = mock.post("http://renamer.test/api/integration/ingest").mock(
            return_value=httpx.Response(
                200,
                json={
                    "job_id": "job-wf-1",
                    "status": "queued",
                    "workflow_preset_id": "wf-115-move",
                    "naming_preset_id": "preset-jellyfin",
                    "message": "queued",
                },
            )
        )

        renamer_client = AnimeRenamerClient(cfg)
        app = create_app(cfg, p115_downloader=downloader, renamer_client=renamer_client)
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # 1. Verify /api/renamer/test and /api/renamer/integration-config expose workflow_presets
                test_res = (await client.get("/api/renamer/test")).json()
                assert test_res["ok"] is True
                assert len(test_res["workflow_presets"]) == 1
                assert test_res["workflow_presets"][0]["id"] == "wf-115-move"

                cfg_res = (await client.get("/api/renamer/integration-config")).json()
                assert cfg_res["default_workflow_preset_id"] == "preset-simple"

                # 2. Submit a 115 task without explicit transfer_mode / scrape -> inherits p115_workflow_preset_id
                #    and OMITS transfer_mode & scrape from /api/integration/ingest body!
                created = (
                    await client.post(
                        "/api/tasks/offline",
                        json={
                            "url": "magnet:?xt=urn:btih:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                            "bangumi_id": 505550,
                        },
                    )
                ).json()
                task_id = created["id"]
                assert created["workflow_preset_id"] == "wf-115-move"
                assert created["transfer_mode"] == ""
                assert created["scrape"] is None

                # Mark 115 download finished & poll to trigger ingest
                fake_115.tasks[created["info_hash"]].update({"status": 2, "percentDone": 100})
                fake_115.folders[created["staging_folder_cid"]] = [{"fid": 1, "n": "ep01.mp4"}]
                polled = (await client.post(f"/api/tasks/{task_id}/poll")).json()
                assert polled["status"] == TaskStatus.INGESTING.value
                assert polled["workflow_preset_id"] == "wf-115-move"
                assert polled["naming_preset_id"] == "preset-jellyfin"

                sent_json = json.loads(ingest_route.calls.last.request.read().decode("utf-8"))
                assert sent_json["workflow_preset_id"] == "wf-115-move"
                assert "transfer_mode" not in sent_json
                assert "scrape" not in sent_json
                assert "naming_preset_id" not in sent_json
                assert "conflict_policy" not in sent_json

                # 3. Verify explicit per-task overrides ARE sent when provided
                created2 = (
                    await client.post(
                        "/api/tasks/offline",
                        json={
                            "url": "magnet:?xt=urn:btih:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
                            "bangumi_id": 505550,
                            "workflow_preset_id": "wf-custom",
                            "transfer_mode": "move",
                            "scrape": True,
                            "conflict_policy": "overwrite",
                        },
                    )
                ).json()
                fake_115.tasks[created2["info_hash"]].update({"status": 2, "percentDone": 100})
                fake_115.folders[created2["staging_folder_cid"]] = [{"fid": 2, "n": "ep02.mp4"}]
                await client.post(f"/api/tasks/{created2['id']}/poll")

                sent_json2 = json.loads(ingest_route.calls.last.request.read().decode("utf-8"))
                assert sent_json2["workflow_preset_id"] == "wf-custom"
                assert sent_json2["transfer_mode"] == "move"
                assert sent_json2["scrape"] is True
                assert sent_json2["conflict_policy"] == "overwrite"

                # 4. Verify retry heals a failed task (e.g. stale deleted group_id) and re-triggers ingest
                mock.post("http://renamer.test/api/integration/ingest").mock(
                    side_effect=[
                        httpx.Response(404, json={"detail": "指定的目录组不存在：group-old"}),
                        httpx.Response(
                            200,
                            json={
                                "job_id": "job-wf-retry",
                                "status": "queued",
                                "workflow_preset_id": "wf-115-move",
                                "message": "queued",
                            },
                        ),
                    ]
                )
                created3 = (
                    await client.post(
                        "/api/tasks/offline",
                        json={
                            "url": "magnet:?xt=urn:btih:cccccccccccccccccccccccccccccccccccccccc",
                            "bangumi_id": 505550,
                            "group_id": "group-old",
                        },
                    )
                ).json()
                fake_115.tasks[created3["info_hash"]].update({"status": 2, "percentDone": 100})
                fake_115.folders[created3["staging_folder_cid"]] = [{"fid": 3, "n": "ep03.mp4"}]
                failed3 = (await client.post(f"/api/tasks/{created3['id']}/poll")).json()
                assert failed3["status"] == TaskStatus.FAILED.value
                assert "group-old" in failed3["error_message"]

                # Batch retry clears stale group_id from current settings ("") and succeeds!
                retry_batch = (await client.post("/api/tasks/retry-failed")).json()
                assert retry_batch["ok"] is True
                assert retry_batch["total_retried"] == 1
                assert retry_batch["succeeded_count"] == 1
                assert retry_batch["tasks"][0]["status"] == TaskStatus.INGESTING.value
                assert retry_batch["tasks"][0]["group_id"] == ""
                assert retry_batch["tasks"][0]["renamer_job_id"] == "job-wf-retry"
