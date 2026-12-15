#!/usr/bin/env bash
# 部署 Cloud Run 服務（API＋前端）。在 Cloud Shell 執行：
#   bash deploy/deploy_service.sh <GCP_PROJECT_ID> [REGION] [ALLOWED_EMAILS] [GOOGLE_CLIENT_ID]
# 前置（見 deploy/budget.md）：已連結帳單、已設預算告警。
# GOOGLE_CLIENT_ID 可先不傳、部署拿到服務 URL 建立 OAuth 用戶端後再補（見 README 部署段）。
set -euo pipefail

PROJECT=${1:?用法: deploy_service.sh <GCP_PROJECT_ID> [REGION] [ALLOWED_EMAILS] [GOOGLE_CLIENT_ID]}
REGION=${2:-asia-east1}
EMAILS=${3:?需傳允許登入的 email（逗號分隔）}
CLIENT_ID=${4:-}

echo "→ 啟用必要 API…"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com firestore.googleapis.com cloudscheduler.googleapis.com \
  --project "$PROJECT"

echo "→ 建立 Firestore（Native mode，$REGION；已存在則略過）…"
gcloud firestore databases create --location "$REGION" --project "$PROJECT" 2>/dev/null \
  || echo "  已存在或另建於其他區域，略過"

# 環境變數以 ; 分隔（gcloud 的 ^;^ 自訂分隔語法）：多個 email 含逗號，預設逗號分隔會拆壞。
# 用 --update-env-vars（合併）而非 --set-env-vars（整組取代）：重跑時沒傳 CLIENT_ID 也不會清掉已設定的值。
ENV_VARS="^;^NEXTICK_GCP_PROJECT=$PROJECT;NEXTICK_STORAGE=firestore;NEXTICK_AUTH_MODE=google;NEXTICK_ALLOWED_EMAILS=$EMAILS"
if [ -n "$CLIENT_ID" ]; then ENV_VARS="$ENV_VARS;NEXTICK_GOOGLE_CLIENT_ID=$CLIENT_ID"; fi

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
  --update-env-vars "$ENV_VARS"

echo
echo "✓ 服務 URL："
gcloud run services describe nextick --region "$REGION" --project "$PROJECT" \
  --format 'value(status.url)'
echo
echo "提醒：/api/* 由應用層 Google 登入＋email 允許清單保護（NFR-04）。"
echo "如要改用 IAM 限制（不加 --allow-unauthenticated），需另為使用者授 run.invoker。"
echo "補 Client ID（見 README 部署步驟 2–3）：gcloud run services update nextick --region $REGION \\"
echo "  --update-env-vars NEXTICK_GOOGLE_CLIENT_ID=<ID>"
