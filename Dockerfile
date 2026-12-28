# 多階段：前端 build → Python 執行期（同一映像供 Cloud Run 服務與 Job 使用）
FROM node:24-slim AS fe
WORKDIR /fe
COPY frontend/package*.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY requirements.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
COPY nextick ./nextick
COPY config ./config
COPY --from=fe /fe/dist ./frontend/dist
ENV NEXTICK_STORAGE=firestore \
    NEXTICK_WATCHLIST=/app/config/watchlist.json \
    PYTHONUNBUFFERED=1
# 服務：uvicorn nextick.api.app:app --host 0.0.0.0 --port 8080
# Job：  python -m nextick.jobs.snapshot_job（deploy_jobs.sh 會覆寫 command）
CMD ["uvicorn", "nextick.api.app:app", "--host", "0.0.0.0", "--port", "8080"]
