#!/usr/bin/env bash
# 建立或更新 §8 的兩個 Cloud Scheduler 工作（時區 Asia/Taipei）：
#   nextick-intraday  0,30 9-13 * * 1-5  → Job nextick-snapshot（每日 10 次）
#   nextick-eod       30 16 * * 1-5       → Job nextick-eod（盤後；14:40 時官方收盤尚未出版，§10 地雷 14）
# 在 Cloud Shell 執行：bash deploy/scheduler.sh <GCP_PROJECT_ID> [REGION]
# 免費額度：每帳單帳戶 3 個工作（§7），此處用 2 個。
# 可重跑（冪等）：服務帳戶已存在則略過；排程已存在則以 update 套用相同設定，不存在才 create。
set -euo pipefail

PROJECT=${1:?用法: scheduler.sh <GCP_PROJECT_ID> [REGION]}
REGION=${2:-asia-east1}
SA="nextick-scheduler@${PROJECT}.iam.gserviceaccount.com"

echo "→ 排程用服務帳戶…"
if gcloud iam service-accounts describe "$SA" --project "$PROJECT" >/dev/null 2>&1; then
  echo "  $SA 已存在，略過"
else
  gcloud iam service-accounts create nextick-scheduler --project "$PROJECT"
fi

echo "→ 授予 Job 執行權（roles/run.invoker；已有則不變）…"
for JOB in nextick-snapshot nextick-eod; do
  gcloud run jobs add-iam-policy-binding "$JOB" \
    --region "$REGION" --project "$PROJECT" \
    --member "serviceAccount:${SA}" --role roles/run.invoker >/dev/null
done

job_url() {
  echo "https://${REGION}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${PROJECT}/jobs/$1:run"
}

# upsert_schedule <排程名稱> <cron> <目標 Job>：已存在 → update，否則 → create（參數相同）
upsert_schedule() {
  local name=$1 cron=$2 job=$3 action=create
  if gcloud scheduler jobs describe "$name" --project "$PROJECT" --location "$REGION" >/dev/null 2>&1; then
    action=update
  fi
  echo "→ ${action} ${name}（${cron}）…"
  gcloud scheduler jobs "$action" http "$name" \
    --project "$PROJECT" --location "$REGION" \
    --schedule "$cron" --time-zone "Asia/Taipei" \
    --uri "$(job_url "$job")" \
    --http-method POST \
    --oauth-service-account-email "$SA" >/dev/null
  echo "  ${name}：${action} 完成"
}

upsert_schedule nextick-intraday "0,30 9-13 * * 1-5" nextick-snapshot
upsert_schedule nextick-eod      "30 16 * * 1-5"      nextick-eod

echo "✓ 完成。國定假日由 Job 自行判斷休市（§4.2），不需維護假日表。"
gcloud scheduler jobs list --project "$PROJECT" --location "$REGION" \
  --format 'table(name.basename(), schedule, state)'
