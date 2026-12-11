# Stage 1: Build React SPA
FROM node:22-alpine AS frontend-builder
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci || npm install
COPY frontend/ ./
RUN npm run build

# Stage 2: Python FastAPI runtime
FROM python:3.12-slim
WORKDIR /app

RUN pip install --no-cache-dir uv

COPY backend/pyproject.toml ./
RUN uv sync --no-dev --no-install-project

COPY backend/app ./app
COPY --from=frontend-builder /frontend/dist /app/static

RUN mkdir -p /app/data

ENV ANI_RADAR_HOST=0.0.0.0 \
    ANI_RADAR_PORT=8000 \
    ANI_RADAR_MEDIA_ROOT=/media \
    ANI_RADAR_DATABASE_URL=sqlite+aiosqlite:////app/data/ani_radar.db \
    ANI_RADAR_P115_COOKIES_FILE=/app/data/115_cookies.txt \
    ANI_RADAR_BGM_ARCHIVE_DIR=/app/data/bgm_archive

EXPOSE 8000
CMD ["uv", "run", "--no-dev", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
