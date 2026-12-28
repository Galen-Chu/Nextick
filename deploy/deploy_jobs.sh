#!/usr/bin/env bash
# 部署 Cloud Run Job（snapshot＋eod）。在 Cloud Shell 執行：
#   bash deploy/deploy_jobs.sh <GCP_PROJECT_ID> [REGION]
set -euo pipefail

PROJECT=${1:?用法: deploy_jobs.sh <GCP_PROJECT_ID> [REGION]}
REGION=${2:-asia-east1}

# 日 K 用的 GCS bucket（冪等；asia-east1）
gsutil mb -l "$REGION" "gs://${PROJECT}-nextick" 2>/dev/null || echo "  bucket 已存在，略過"

COMMON_ENV="NEXTICK_GCP_PROJECT=$PROJECT,NEXTICK_STORAGE=firestore,NEXTICK_AUTH_MODE=none,NEXTICK_GCS_BUCKET=${PROJECT}-nextick"

# 盤中抓取參數（§10 地雷 11、12）：每批 20 檔、單次等待 30 秒；單輪上限 110 秒為程式預設
SNAPSHOT_ENV="$COMMON_ENV,NEXTICK_MIS_BATCH=20,NEXTICK_MIS_TIMEOUT=30"

echo "→ 建置映像並部署 nextick-snapshot Job（$REGION）…"
gcloud run jobs deploy nextick-snapshot \
  --source . \
  --region "$REGION" \
  --project "$PROJECT" \
  --task-timeout 10m \
  --max-retries 0 \
  --update-env-vars "$SNAPSHOT_ENV" \
  --command python --args=-m,nextick.jobs.snapshot_job

echo "→ 部署 nextick-eod Job（14:40 盤後：官方收盤覆蓋、日 K、代號核對）…"
gcloud run jobs deploy nextick-eod \
  --source . \
  --region "$REGION" \
  --project "$PROJECT" \
  --task-timeout 10m \
  --max-retries 0 \
  --update-env-vars "$COMMON_ENV" \
  --command python --args=-m,nextick.jobs.eod_job
# 註：--args 的值以 - 開頭，必須用 = 綁定，否則 gcloud 當成另一個旗標（expected one argument）

echo "→ 立即執行一次 snapshot 驗證（非盤中會回 skipped_closed，屬正常）…"
gcloud run jobs execute nextick-snapshot --region "$REGION" --project "$PROJECT" --wait

echo "✓ 完成。排程見 deploy/scheduler.sh（含 nextick-eod）"
