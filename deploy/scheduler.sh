#!/usr/bin/env bash
# 建立 §8 的兩個 Cloud Scheduler 工作（時區 Asia/Taipei）：
#   nextick-intraday  0,30 9-13 * * 1-5  → Job nextick-snapshot（每日 10 次）
#   nextick-eod       40 14 * * 1-5       → Job nextick-eod（盤後；已隨階段 2 開發上線）
# 在 Cloud Shell 執行：bash deploy/scheduler.sh <GCP_PROJECT_ID> [REGION]
# 免費額度：每帳單帳戶 3 個工作（§7），此處用 2 個。
# 重跑：已存在的排程會報錯，改用 gcloud scheduler jobs update http <名稱> … 或先刪再建。
set -euo pipefail

PROJECT=${1:?用法: scheduler.sh <GCP_PROJECT_ID> [REGION]}
REGION=${2:-asia-east1}
SA="nextick-scheduler@${PROJECT}.iam.gserviceaccount.com"

echo "→ 建立排程用服務帳戶並授予 Job 執行權…"
gcloud iam service-accounts create nextick-scheduler --project "$PROJECT" || true
for JOB in nextick-snapshot nextick-eod; do
  gcloud run jobs add-iam-policy-binding "$JOB" \
    --region "$REGION" --project "$PROJECT" \
    --member "serviceAccount:${SA}" --role roles/run.invoker >/dev/null
done

job_url() {
  echo "https://${REGION}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${PROJECT}/jobs/$1:run"
}

echo "→ 建立 nextick-intraday（09:00–13:30 每 30 分）…"
gcloud scheduler jobs create http nextick-intraday \
  --project "$PROJECT" --location "$REGION" \
  --schedule "0,30 9-13 * * 1-5" --time-zone "Asia/Taipei" \
  --uri "$(job_url nextick-snapshot)" \
  --http-method POST \
  --oauth-service-account-email "$SA"

echo "→ 建立 nextick-eod（14:40 盤後）…"
gcloud scheduler jobs create http nextick-eod \
  --project "$PROJECT" --location "$REGION" \
  --schedule "40 14 * * 1-5" --time-zone "Asia/Taipei" \
  --uri "$(job_url nextick-eod)" \
  --http-method POST \
  --oauth-service-account-email "$SA"

echo "✓ 完成。國定假日由 Job 自行判斷休市（§4.2），不需維護假日表。"
