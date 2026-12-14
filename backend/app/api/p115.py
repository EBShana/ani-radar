from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse

from app.api.deps import get_db_session, get_p115_downloader, get_settings
from app.core.config import Settings
from app.schemas.task import P115AuthConfigRequest
from app.services.downloaders.p115 import P115Downloader, P115Error
from app.services.ingest.orchestrator import query_p115_monthly_quota
from app.services.settings_store import save_persisted_settings
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/api/p115", tags=["115"])


@router.post("/config")
async def update_p115_config(
    body: P115AuthConfigRequest,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    downloader: P115Downloader = Depends(get_p115_downloader),
) -> dict[str, Any]:
    if body.auth_mode is not None:
        settings.p115_auth_mode = body.auth_mode
    if body.cookies is not None:
        downloader.save_cookies(body.cookies)
    if body.access_token is not None:
        settings.p115_access_token = body.access_token
    if body.refresh_token is not None:
        settings.p115_refresh_token = body.refresh_token
    if body.app_id is not None:
        settings.p115_app_id = body.app_id
    persist_updates: dict[str, Any] = {}
    if body.staging_cid is not None:
        persist_updates["p115_staging_cid"] = body.staging_cid
    if body.staging_relative_path is not None:
        persist_updates["p115_staging_relative_path"] = body.staging_relative_path
    if persist_updates:
        await save_persisted_settings(session, settings, persist_updates)
    downloader.reset_client()
    return {
        "ok": True,
        "auth_mode": settings.p115_auth_mode,
        "staging_cid": str(settings.p115_staging_cid),
        "staging_relative_path": settings.p115_staging_relative_path,
    }


@router.get("/quota")
async def get_p115_monthly_quota(
    refresh_cloud: bool = Query(default=False, description="是否强制刷新 115 云端剩余配额"),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    downloader: P115Downloader = Depends(get_p115_downloader),
) -> dict[str, Any]:
    return await query_p115_monthly_quota(
        session,
        settings,
        downloader=downloader,
        include_cloud=True,
        refresh_cloud=refresh_cloud,
    )


@router.post("/test")
async def test_p115_connection(
    downloader: P115Downloader = Depends(get_p115_downloader),
) -> dict[str, Any]:
    try:
        return await downloader.check_connection()
    except P115Error as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/dirs")
async def list_p115_dirs(
    cid: str = Query(default="0", description="父目录 CID（字符串形式，0 为网盘根目录）"),
    downloader: P115Downloader = Depends(get_p115_downloader),
) -> dict[str, Any]:
    raw_cid = (cid or "0").strip()
    if not raw_cid.isdigit():
        raise HTTPException(status_code=400, detail=f"无效的目录 CID: {cid}")
    cid_int = int(raw_cid)
    try:
        dirs = await downloader.list_directories(parent_cid=cid_int)
        return {"ok": True, "parent_cid": str(cid_int), "dirs": dirs}
    except P115Error as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/qrcode")
async def create_qrcode(
    app: str = Query(default="alipaymini", description="登录端类型，推荐 alipaymini 或 qandroid"),
    downloader: P115Downloader = Depends(get_p115_downloader),
) -> dict[str, Any]:
    try:
        return await downloader.start_qrcode_login(app=app)
    except P115Error as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/qrcode/{uid}")
async def check_qrcode(
    uid: str,
    downloader: P115Downloader = Depends(get_p115_downloader),
) -> dict[str, Any]:
    try:
        return await downloader.check_qrcode_login(uid)
    except P115Error as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/login", response_class=HTMLResponse)
async def qrcode_login_page() -> str:
    """Minimal interactive QR login page for testing 115 login directly in browser."""
    return """<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <title>Ani-Radar · 115 扫码登录测试</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 480px; margin: 40px auto; padding: 0 16px; color: #1f2937; }
    .card { border: 1px solid #e5e7eb; border-radius: 12px; padding: 24px; text-align: center; box-shadow: 0 2px 8px rgba(0,0,0,.04); }
    select, button { padding: 8px 14px; border-radius: 8px; border: 1px solid #d1d5db; font-size: 14px; }
    button { background: #2563eb; color: #fff; border: none; cursor: pointer; margin-left: 8px; }
    button:hover { background: #1d4ed8; }
    #qr { width: 220px; height: 220px; image-rendering: pixelated; margin: 18px auto; display: none; border: 1px solid #f3f4f6; }
    #status { margin-top: 12px; font-size: 14px; color: #4b5563; white-space: pre-wrap; }
    pre { text-align: left; background: #f9fafb; padding: 12px; border-radius: 8px; overflow: auto; font-size: 12px; display: none; }
  </style>
</head>
<body>
  <div class="card">
    <h2>115 扫码登录测试</h2>
    <div>
      <label>绑定终端：</label>
      <select id="app">
        <option value="alipaymini" selected>alipaymini (支付宝小程序 · 推荐)</option>
        <option value="wechatmini">wechatmini (微信小程序)</option>
        <option value="apple_tv">apple_tv (Apple TV)</option>
        <option value="tv">tv (安卓 TV)</option>
        <option value="os_linux">os_linux (Linux 端)</option>
        <option value="qandroid">qandroid (115管理安卓)</option>
      </select>
      <button onclick="startLogin()">生成二维码</button>
    </div>
    <img id="qr" alt="115 登录二维码" />
    <div id="status">点击「生成二维码」后用 115 App 扫码</div>
    <pre id="result"></pre>
  </div>
  <script>
    let currentUid = null;
    let polling = false;

    async function startLogin() {
      currentUid = null;
      polling = false;
      const app = document.getElementById('app').value;
      const statusEl = document.getElementById('status');
      const qrEl = document.getElementById('qr');
      const resEl = document.getElementById('result');
      resEl.style.display = 'none';
      statusEl.textContent = '正在向 115 申请二维码...';
      const resp = await fetch('/api/p115/qrcode?app=' + encodeURIComponent(app), { method: 'POST' });
      const data = await resp.json();
      if (!resp.ok) {
        statusEl.textContent = '获取失败: ' + (data.detail || JSON.stringify(data));
        return;
      }
      currentUid = data.uid;
      qrEl.src = 'data:image/png;base64,' + data.qrcode_image_base64;
      qrEl.style.display = 'block';
      statusEl.textContent = `请用 115 App 扫码 (绑定端: ${data.app})`;
      polling = true;
      poll(data.uid);
    }

    async function poll(uid) {
      while (polling && currentUid === uid) {
        try {
          const resp = await fetch('/api/p115/qrcode/' + encodeURIComponent(uid));
          const data = await resp.json();
          if (!resp.ok) {
            document.getElementById('status').textContent = '轮询出错: ' + (data.detail || JSON.stringify(data));
            return;
          }
          document.getElementById('status').textContent = data.message || data.status;
          if (data.status === 'confirmed') {
            polling = false;
            const testResp = await fetch('/api/p115/test', { method: 'POST' });
            const testData = await testResp.json();
            const resEl = document.getElementById('result');
            resEl.textContent = JSON.stringify(testData, null, 2);
            resEl.style.display = 'block';
            return;
          }
          if (data.status === 'expired') {
            polling = false;
            return;
          }
        } catch (e) {
          document.getElementById('status').textContent = '网络异常: ' + e;
          return;
        }
      }
    }
  </script>
</body>
</html>"""
