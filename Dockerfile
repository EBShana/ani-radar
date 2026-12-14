# Stage 1: Build React SPA
FROM node:22-alpine AS frontend-builder
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci || npm install
COPY frontend/ ./
RUN npm run build

# Stage 2: Python FastAPI runtime
FROM python:3.12-slim

LABEL org.opencontainers.image.title="Ani-Radar" \
      org.opencontainers.image.description="Anime library manager with Bangumi catalog, Mikan/DMHY/Nyaa aggregation, 115 Cloud Drive & qBittorrent downloaders, and built-in renamer/scraper engine" \
      org.opencontainers.image.source="https://github.com/EBShana/ani-radar" \
      org.opencontainers.image.licenses="MIT"

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY backend/pyproject.toml backend/uv.lock* ./
RUN uv sync --no-dev --no-install-project --compile-bytecode

COPY backend/app ./app
COPY --from=frontend-builder /frontend/dist /app/static

RUN mkdir -p /app/data /media

ENV TZ=Asia/Shanghai \
    PYTHONWARNINGS="ignore::SyntaxWarning" \
    ANI_RADAR_HOST=0.0.0.0 \
    ANI_RADAR_PORT=8000 \
    ANI_RADAR_MEDIA_ROOT=/media \
    ANI_RADAR_DATABASE_URL=sqlite+aiosqlite:////app/data/ani_radar.db \
    ANI_RADAR_P115_COOKIES_FILE=/app/data/115_cookies.txt \
    ANI_RADAR_BGM_ARCHIVE_DIR=/app/data/bgm_archive

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" || exit 1

CMD ["uv", "run", "--no-dev", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
