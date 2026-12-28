#!/usr/bin/env bash
# 部署 Cloud Run Job（snapshot＋eod）。在 Cloud Shell 執行：
#   bash deploy/deploy_jobs.sh <GCP_PROJECT_ID> [REGION]
set -euo pipefail

PROJECT=${1:?用法: deploy_jobs.sh <GCP_PROJECT_ID> [REGION]}
REGION=${2:-asia-east1}

# 日 K 用的 GCS bucket（冪等；asia-east1）
gsutil mb -l "$REGION" "gs://${PROJECT}-nextick" 2>/dev/null || echo "  bucket 已存在，略過"
# 執行帳戶要能讀寫日 K；只授予這個 bucket。新專案的預設帳戶沒有此權限，盤後會以 403 中斷（§10 地雷 17）
COMPUTE_SA="$(gcloud projects describe "$PROJECT" --format 'value(projectNumber)')-compute@developer.gserviceaccount.com"
gcloud storage buckets add-iam-policy-binding "gs://${PROJECT}-nextick" \
  --member "serviceAccount:$COMPUTE_SA" --role roles/storage.objectUser >/dev/null
echo "  已確認執行帳戶可讀寫日 K（roles/storage.objectUser）"

COMMON_ENV="NEXTICK_GCP_PROJECT=$PROJECT,NEXTICK_STORAGE=firestore,NEXTICK_AUTH_MODE=none,NEXTICK_GCS_BUCKET=${PROJECT}-nextick"

# 盤中抓取參數（§10 地雷 11–13）：每批 21 檔（101 檔＝5 批，每批 20 會多出只有 1 檔的第 6 批）、單次等待 30 秒；單輪上限 110 秒為程式預設
SNAPSHOT_ENV="$COMMON_ENV,NEXTICK_MIS_BATCH=21,NEXTICK_MIS_TIMEOUT=30"

echo "→ 建置映像並部署 nextick-snapshot Job（$REGION）…"
gcloud run jobs deploy nextick-snapshot \
  --source . \
  --region "$REGION" \
  --project "$PROJECT" \
  --task-timeout 10m \
  --max-retries 0 \
  --update-env-vars "$SNAPSHOT_ENV" \
  --command python --args=-m,nextick.jobs.snapshot_job

# 兩個 Job 用同一個映像：沿用剛建好的，不重複建置（省時間與映像儲存空間）；讀不到時才從原始碼建
IMAGE=$(gcloud run jobs describe nextick-snapshot --region "$REGION" --project "$PROJECT" \
  --format 'value(spec.template.spec.template.spec.containers[0].image)' 2>/dev/null || true)
if [ -n "$IMAGE" ]; then EOD_SRC=(--image "$IMAGE"); else EOD_SRC=(--source .); fi

echo "→ 部署 nextick-eod Job（16:30 盤後：官方收盤覆蓋、日 K、代號核對）…"
gcloud run jobs deploy nextick-eod \
  "${EOD_SRC[@]}" \
  --region "$REGION" \
  --project "$PROJECT" \
  --task-timeout 10m \
  --max-retries 0 \
  --update-env-vars "$COMMON_ENV" \
  --command python --args=-m,nextick.jobs.eod_job
# 註：--args 的值以 - 開頭，必須用 = 綁定，否則 gcloud 當成另一個旗標（expected one argument）

# 盤中不試跑：會與排程同時抓取，並與該時段的正式輪次混淆（2026-12-28 09:00 實例）
DOW=$(TZ=Asia/Taipei date +%u)
HM=$((10#$(TZ=Asia/Taipei date +%H%M)))
if [ "$DOW" -le 5 ] && [ "$HM" -ge 850 ] && [ "$HM" -le 1340 ]; then
  echo "→ 盤中（08:50–13:40）略過試跑，請看下一輪排程結果"
else
  echo "→ 立即執行一次 snapshot 驗證（非盤中會回 skipped_closed，屬正常）…"
  gcloud run jobs execute nextick-snapshot --region "$REGION" --project "$PROJECT" --wait
fi

bash "$(dirname "$0")/image_cleanup.sh" "$PROJECT" "$REGION"

echo "✓ 完成。排程見 deploy/scheduler.sh（含 nextick-eod）"
