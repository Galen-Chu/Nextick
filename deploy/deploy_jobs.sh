#!/usr/bin/env bash
# 部署 Cloud Run Job（snapshot）。在 Cloud Shell 執行：
#   bash deploy/deploy_jobs.sh <GCP_PROJECT_ID> [REGION]
set -euo pipefail

PROJECT=${1:?用法: deploy_jobs.sh <GCP_PROJECT_ID> [REGION]}
REGION=${2:-asia-east1}

echo "→ 建置映像並部署 nextick-snapshot Job（$REGION）…"
gcloud run jobs deploy nextick-snapshot \
  --source . \
  --region "$REGION" \
  --project "$PROJECT" \
  --task-timeout 10m \
  --max-retries 0 \
  --set-env-vars "NEXTICK_GCP_PROJECT=$PROJECT,NEXTICK_STORAGE=firestore,NEXTICK_AUTH_MODE=none" \
  --command python --args=-m,nextick.jobs.snapshot_job
# 註：--args 的值以 - 開頭，必須用 = 綁定，否則 gcloud 當成另一個旗標（expected one argument）

echo "→ 立即執行一次驗證（非盤中會回 skipped_closed，屬正常）…"
gcloud run jobs execute nextick-snapshot --region "$REGION" --project "$PROJECT" --wait

echo "✓ 完成。排程見 deploy/scheduler.sh"
