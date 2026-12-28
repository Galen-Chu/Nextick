#!/usr/bin/env bash
# 設定部署映像的自動清理：每個映像保留最近 3 版，其餘超過 1 天即刪（deploy/image-cleanup.json）。
# Artifact Registry 免費額度為每個帳單帳戶 0.5 GB（§7），不清理會隨每次部署累積。
# 由兩個部署腳本自動呼叫；可重跑。設定失敗只提醒，不影響部署結果。
set -euo pipefail

PROJECT=${1:?用法: image_cleanup.sh <GCP_PROJECT_ID> [REGION]}
REGION=${2:-asia-east1}

echo "→ 設定舊映像自動清理（保留最近 3 版）…"
gcloud artifacts repositories set-cleanup-policies cloud-run-source-deploy \
  --location "$REGION" --project "$PROJECT" \
  --policy "$(dirname "$0")/image-cleanup.json" --no-dry-run >/dev/null \
  || echo "  ⚠ 清理政策設定失敗（不影響這次部署）；請把上面的錯誤訊息回報"
