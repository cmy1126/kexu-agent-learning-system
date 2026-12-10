FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci
COPY index.html vite.config.mjs styles.css ./
COPY frontend ./frontend
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=10000 \
    KEXU_DATABASE_URL=sqlite:////app/storage/kexu.sqlite3 \
    KEXU_WHISPER_BACKEND=api \
    KEXU_WHISPER_MODEL=whisper-1 \
    HF_HOME=/app/storage/models/huggingface
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY deploy ./deploy
COPY styles.css app.js index.html ./
COPY --from=frontend /build/dist ./dist
RUN mkdir -p /app/storage/uploads /app/data
EXPOSE 10000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.getenv('PORT', '10000') + '/api/health', timeout=4)" || exit 1
CMD ["python", "deploy/start.py"]
