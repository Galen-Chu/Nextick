#!/usr/bin/env bash
# NexTick 關卡 1：把實測腳本部署成 Cloud Run Job 並執行一次（在 Cloud Shell 執行）
# 用法：bash deploy_job.sh <PROJECT_ID> [REGION]
set -euo pipefail
PROJECT_ID="${1:?請給 GCP 專案 ID，例如 bash deploy_job.sh my-nextick}"
REGION="${2:-asia-east1}"
JOB=nextick-gate1

gcloud config set project "$PROJECT_ID"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com

# 以 Dockerfile 建置並部署（不保留任何常駐資源；Job 只在執行時計費，落在免費額度內）
gcloud run jobs deploy "$JOB" \
  --source . \
  --region "$REGION" \
  --tasks 1 --max-retries 0 --task-timeout 10m \
  --memory 512Mi --cpu 1

# 執行一次並等待結束
gcloud run jobs execute "$JOB" --region "$REGION" --wait || true

# 取出摘要那一行
sleep 10
gcloud logging read \
  "resource.type=cloud_run_job AND resource.labels.job_name=$JOB AND textPayload:\"GATE1_REPORT\"" \
  --limit 1 --format "value(textPayload)" --freshness 1h

echo
echo "要再跑一次：gcloud run jobs execute $JOB --region $REGION --wait"
echo "實測結束後刪除：gcloud run jobs delete $JOB --region $REGION --quiet"
