# Ani-Radar

类似 Sonarr 的一体化**动画追番与资源库管理平台**。以 [Bangumi Archive](https://github.com/bangumi/Archive) + Bangumi API 为目录底座，聚合 Mikan / DMHY / Nyaa 多渠道资源检索，支持 **115 网盘云端离线** 与 **qBittorrent BT 硬链接保种** 双下载通道，并直接内置后半段**精准重命名与本地 NFO/海报/剧照刮削引擎**（携带固定 Bangumi ID / TMDB ID，无需靠文件名猜番名，也无需额外拆分部署外部重命名服务）。

- GitHub 仓库：`https://github.com/EBShana/ani-radar`
- Docker Hub 镜像：`ebshana/ani-radar:latest`

---

## 核心特性

### 1. Bangumi 全量目录与后台封面补全
- **离线归档底座 + API 实时补充**：支持一键同步 `bangumi/Archive` 离线归档，内置 SQLite FTS5 全文检索，按年份/季度/星期/地区/形式/制作公司（300 家联想选取）/热门标签/评分多维筛选、自定义每页显示数量（64/128/200）及条件记忆。
- **温和后台封面慢爬**：自动优先为当前浏览页与高分新番补全封面（支持填写 Bangumi Access Token 解锁 NSFW 条目与更高配额）。
- **批量订阅与自动订阅规则**：支持本页/全条件批量订阅，以及按年份、季度、地区、类型、制作公司、标签、评分、排名自动扫描并订阅新番的规则引擎。

### 2. 智能聚合检索与三层洗版策略
- **多站同步检索与统一外网代理**：内置 Mikan RSS、DMHY 动漫花园、Nyaa，并支持自定义 RSS/Torznab 渠道；支持在 Web UI 统一配置 HTTP/HTTPS/SOCKS5 外网代理（同时作用于资源站、TMDB、Bangumi API 与 GitHub 离线归档，亦兼容容器 `HTTP_PROXY`/`HTTPS_PROXY`），同时确保 115 与本地 qBittorrent 始终直连不受影响。
- **两级字幕组锁源与洗版**：支持「首选字幕组（多顺位拖动排序，首次命中自动锁源）」+「备选字幕组（支持多源，可选任意组兜底）」；备选入库后若后续扫到首选，自动覆盖洗版并同步清理旧视频、旧外挂字幕与旧 qB 种子。
- **首选定向补搜**：补全缺失剧集时若通用番名结果被多组刷满，自动追加 `番名 + 首选字幕组` 定向补搜，防止前几集漏掉首选组。
- **`v2` / `v3` 修正版优先与自动洗版**：自动解析 `06v2` / `[01v3]` / `S01E02v2` 等修正版，首次抓取直接选最新版，后续发布更高版本自动同组洗版替换。
- **BD 全集多顺位洗版与老番合集优先**：
  - 支持四种订阅模式：「仅追 WEB」、「追更 WEB + 完结洗 BD」、「**老番优先 BD（无 BD 自动回退 WEB）**」、「老番仅等 BD 全集」；
  - 支持「**老番合集优先**」选项：缺失 ≥ 2 集且搜到同等/更高字幕组顺位的合集包时优先 1 个任务打包下载（节省 115 月配额），无合集时自动回退单集补齐；
  - 全集 BD 按发布组顺位可多次升阶洗版，并按放送时长自动阶梯延长轮询间隔（含空查休眠机制）。

### 3. 双下载通道 + 115 全流程防风控
- **115 网盘云端离线**：支持扫码登录（独占小程序终端防互踢）与 Cookie 持久化；直接下载到指定暂存目录（不建多余 `task-xxx` 子目录），通过云端状态 + 挂载盘连续稳态检测确认落盘后原地云端秒移。
- **115 每月离线配额与全流程限速**：
  - 默认每月离线下载限额 **1500 条**（可在 Web UI 调整或设为 `0` 不限），超限前自动拦截并实时展示当月已用/剩余配额。
  - 全链路内置串行锁、低 IO 目录缓存与 ±20% 随机抖动延时，覆盖 **115 云端 API（默认 800ms + 10021/429 自动 15s 冷却）→ 挂载探活 → 扫描 → 重命名/移动 → 写忽略标记 → 清理空目录 → 刮削写盘 → 洗版/删除旧文件 → 撤销回滚**。
- **qBittorrent (BT)**：通过 Web API 推送种子到指定分类与保存目录，完成后精准定位文件，默认 `hardlink` 硬链接保种入库，洗版成功后可自动删除旧种子与做种源文件释放空间。

### 4. 内置重命名与本地刮削引擎
- **所见即所得模板预设**：单层「重命名模板预设」，支持正片 / 特典 / 剧场版自定义模板与实时预览，支持光标处点选插入变量标签，导入/导出预设 JSON。
- **Emby / Jellyfin / Kodi 本地刮削**：直接利用已绑定的 TMDB ID / Bangumi ID 拉取并按字段来源偏好合并元数据，生成 `tvshow.nfo`、`movie.nfo`、单集 `.nfo`、`poster.jpg`、`seasonXX-poster.jpg`、`fanart.jpg`、单集 `-thumb.jpg`；支持特典目录识别并自动写入 `.ignore` / `.nomedia` 忽略标记。
- **全流程可撤销 & 媒体库文件校验**：完整记录每次整理操作，支持一键撤销回滚；提供带 **115 掉挂载保护** 的低 IO 媒体库文件校验、单集手动重置及失败任务删除联动回退。

---

## Docker 快速部署

### 1. 使用 `docker-compose.yml`（推荐）

```yaml
services:
  ani-radar:
    image: ebshana/ani-radar:latest
    container_name: ani-radar
    restart: unless-stopped
    ports:
      - "8000:8000"
    environment:
      - TZ=Asia/Shanghai
      - ANI_RADAR_MEDIA_ROOT=/media
    volumes:
      - ./data:/app/data
      # 方案 1：统一媒体根目录（115 与本地库在同一上级目录下）
      - /mnt/media:/media:rslave
      # 方案 2：115 挂载盘与本地媒体库在不同位置时，也可分别挂到 /media 的子目录：
      # - /mnt/clouddrive/115:/media/115:rslave
      # - /data/media:/media/local
```

启动服务：

```bash
docker compose up -d
```

打开浏览器访问：`http://<你的服务器IP>:8000`

### 2. 使用 `docker run`

```bash
docker run -d \
  --name ani-radar \
  --restart unless-stopped \
  -p 8000:8000 \
  -e TZ=Asia/Shanghai \
  -e ANI_RADAR_MEDIA_ROOT=/media \
  -v $(pwd)/data:/app/data \
  -v /mnt/media:/media:rslave \
  ebshana/ani-radar:latest
```

---

## 路径映射填写指南（重要）

所有路径均在 Web UI「**系统设置中心**」里配置并实时热生效，无需重启容器。

### 场景 A：115 网盘云端整理（配合 CloudDrive2 / OpenList）

假设宿主机把 **115 网盘根目录** 挂载到了 `/mnt/media/115`，容器内映射为 `/media/115`（挂载选项务必带 `:rslave`）：

| 设置项 | 示例值 | 说明 |
|---|---|---|
| 内置整理 → `MEDIA_ROOT` | `/media` | 容器内媒体根目录 |
| 115 → `115 离线下载目录 CID` | 点击「浏览 115 目录」点选 `云下载` | 115 云端离线保存目标 |
| 115 → `对应挂载相对路径` | `115/云下载` | 上述云端目录在 `/media` 下的位置 |
| 115 → `默认入库目标媒体库目录` | `115/媒体库/动画` | 整理后的成品动画库位置 |
| 115 → `默认整理模式` | `move` | 同挂载盘下直接云端秒移，0 本地流量 |

> **关键提示**：`对应挂载相对路径` 与 `默认入库目标媒体库目录` 必须位于**同一个 115 挂载点**下，才能保证 `move` 是毫秒级云端移动而不会触发下载再上传。

### 场景 B：qBittorrent 硬链接保种

假设宿主机 `/mnt/media` 挂载给 Ani-Radar 为 `/media`，宿主机 `/mnt/media/downloads` 挂载给 qBittorrent 为 `/downloads`：

| 设置项 | 示例值 | 说明 |
|---|---|---|
| 内置整理 → `MEDIA_ROOT` | `/media` | Ani-Radar 看到的媒体根目录 |
| qB → `qB 下载保存目录` | `/downloads/ani-radar` | **给 qB 看的绝对路径**（务必以 `/` 开头） |
| qB → `对应相对 MEDIA_ROOT 的路径` | `downloads/ani-radar` | **给 Ani-Radar 看的路径**，与上面指向同一物理目录 |
| qB → `BT 默认目标媒体库目录` | `library/anime` | 与下载目录处于同一硬盘/同一挂载卷，支持 `hardlink` 保种 |
| qB → `BT 默认整理模式` | `hardlink` | 硬链接不占双份空间且保持做种 |

---

## 首次上手步骤

1. **配置下载器与代理**：在「系统设置中心」完成 **115 扫码登录**（推荐 `alipaymini` 槽位）或配置 **qBittorrent** 并测试连通；如 NAS 访问 TMDB / Bangumi / 资源站需代理，在「元数据」或「资源渠道」任一处填入 `http://` 或 `socks5://` 代理（Docker 中填宿主机局域网 IP，且开启代理软件的允许局域网连接）。
2. **配置元数据**：在「系统设置中心 → 元数据」填写 **TMDB API Key**（可选，推荐填写以获得最稳的多季总标题、单集剧照与背景图）及 **Bangumi Access Token**（可选），点击「同步最新 bangumi/Archive」导入离线目录（Bangumi 请求 User-Agent 首次启动自动生成独立随机实例标识，无需手动配置）。
3. **开箱即用预设**：系统内置「新番追更 · 115 云端」、「老番收藏 · 优先 BD 与合集」、「本地保种 · qBittorrent 硬链接」三套预设及「默认 BD 全集洗版」规则，默认自动沿用你在系统设置中填好的目标动画库目录，开箱即可直接订阅，也可在「规则中心」按需微调。
4. **订阅追番**：在「Bangumi 动画目录」挑选想追的动画（支持单部或批量订阅），订阅后可在「动画库」一键「搜索补全缺失剧集」，后续将由后台自动追更、自动 v2 洗版与完结后 BD 洗版。

---

## 环境变量说明

绝大多数配置均通过 Web UI 持久化保存在 SQLite（`/app/data/ani_radar.db`）中，日常部署通常只需配置以下基础环境变量：

| 变量名 | 默认值 | 说明 |
|---|---|---|
| `TZ` | `Asia/Shanghai` | 容器时区（用于定时任务与自然月 115 配额统计） |
| `ANI_RADAR_HOST` | `0.0.0.0` | 监听地址 |
| `ANI_RADAR_PORT` | `8000` | Web UI 与 API 端口 |
| `ANI_RADAR_MEDIA_ROOT` | `/media` | 媒体根目录安全边界 |
| `ANI_RADAR_DATABASE_URL` | `sqlite+aiosqlite:////app/data/ani_radar.db` | SQLite 数据库路径 |
| `ANI_RADAR_P115_COOKIES_FILE` | `/app/data/115_cookies.txt` | 115 登录凭证保存文件 |
| `ANI_RADAR_BGM_ARCHIVE_DIR` | `/app/data/bgm_archive` | Bangumi Archive 归档包缓存目录 |

---

## 本地源码开发与测试

### 后端（Python 3.12 + FastAPI + uv）

```bash
cd backend
uv sync
uv run pytest -v
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

### 前端（React 19 + TypeScript + Vite + Tailwind CSS v4）

```bash
cd frontend
npm install
npm run dev      # 开发模式
npm run build    # 生产构建（输出到 frontend/dist，后端自动托管）
```

---

## 致谢

- 目录底座与元数据：[bangumi/Archive](https://github.com/bangumi/Archive)、[Bangumi API](https://bangumi.github.io/api/)、[TMDB](https://www.themoviedb.org/)
- 115 协议客户端：[p115client](https://github.com/ChenyangGao/p115client)
- 内置重命名与刮削引擎整合自 [EBShana/ani-renamer](https://github.com/EBShana/ani-renamer)
