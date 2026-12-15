#!/usr/bin/env bash
# 部署 Cloud Run 服務（API＋前端）。在 Cloud Shell 執行：
#   bash deploy/deploy_service.sh <GCP_PROJECT_ID> [REGION] [ALLOWED_EMAILS]
# 前置（見 deploy/budget.md）：已連結帳單、已設預算告警。
set -euo pipefail

PROJECT=${1:?用法: deploy_service.sh <GCP_PROJECT_ID> [REGION] [ALLOWED_EMAILS]}
REGION=${2:-asia-east1}
EMAILS=${3:?需傳允許登入的 email（逗號分隔）}

echo "→ 建置映像並部署 nextick 服務（$REGION）…"
gcloud run deploy nextick \
  --source . \
  --region "$REGION" \
  --project "$PROJECT" \
  --port 8080 \
  --min-instances 0 --max-instances 1 \
  --cpu 1 --memory 512Mi \
  --concurrency 40 \
  --timeout 60s \
  --allow-unauthenticated \
  --set-env-vars "NEXTICK_GCP_PROJECT=$PROJECT,NEXTICK_STORAGE=firestore,NEXTICK_AUTH_MODE=google,NEXTICK_ALLOWED_EMAILS=$EMAILS"

echo
echo "✓ 服務 URL："
gcloud run services describe nextick --region "$REGION" --project "$PROJECT" \
  --format 'value(status.url)'
echo
echo "提醒：/api/* 由應用層 Google 登入＋email 允許清單保護（NFR-04）。"
echo "如要改用 IAM invencer 限制（不加 --allow-unauthenticated），需另為使用者授 run.invoker。"
