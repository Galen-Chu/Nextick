# NexTick（次跳）

台股盤中趨勢儀表板：盤中每 30 分鐘抓取觀察清單（4 分類、15 題材、101 檔）快照，計算技術指標與警示，
盤後提供模型預測與評估。全部部署在 Google Cloud 免費額度內。

> 指標與模型結果僅供參考，不構成投資建議。

## 狀態

階段 1（MVP）已上線 GCP；階段 2（盤後 eod_job、日線指標＋RSI、基準模型預測、警示系統、個股頁）、
階段 3（模型評估面板、題材摘要、基本面估值＋月營收、TASK-Schedule 日報連結、指標切換）與
階段 4（量能異常、策略回測、前端切割、歷史日 K 回補、大盤與籌碼頁，收尾輪：大盤 K 線、
類股龍頭 KD 時機、摘要納入市場事實、ErrorBoundary 與安全標頭）開發完成、離線測試全過，
實機驗收尚未通過，現況與清單見 `docs/PLAN.md`。

## 文件

| 文件 | 內容 |
| --- | --- |
| [`NexTick_Spec.md`](NexTick_Spec.md) | 規格：資料來源、架構、資料結構、排程、API、頁面、各階段驗收、地雷、需求 |
| [`CLAUDE.md`](CLAUDE.md) / [`AGENTS.md`](AGENTS.md) | 給開發 Agent 的工作規則（AGENTS.md 為統一入口） |
| [`docs/PLAN.md`](docs/PLAN.md) | 開發時程評估與規劃（2026-12-15） |
| [`config/watchlist.json`](config/watchlist.json) | 觀察清單 |
| [`reference/`](reference/) | 關卡 1 實測腳本（資料擷取參考實作） |
| [SA 文件](https://claude.ai/artifact/3Vrui7p1s1LMXEFiWNWQqk) | 系統分析：背景、範圍、命名、風險（需求已整併進 Spec 附錄 A、B） |

## 與 TASK-Schedule 的關係

NexTick 是獨立專案，參考 [TASK-Schedule](https://github.com/Galen-Chu/TASK-Schedule) 的台股技術趨勢日報，
並以複製方式引用部分程式碼（註明來源與 commit），兩者沒有執行期相依。

## 本機開發

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements-dev.lock   # Windows；Linux/macOS 為 .venv/bin/pip
.venv/Scripts/python -m pytest                      # 離線測試（不連網、不碰 GCP）
.venv/Scripts/python -m nextick.jobs.snapshot_job   # 跑一輪快照（local 儲存 → data/）
.venv/Scripts/python -m uvicorn nextick.api.app:app --port 8000   # API＋前端（frontend/dist）

cd frontend
npm ci && npm test && npm run build   # Node 24；npm run dev 可代理 /api 到 127.0.0.1:8000
```

部署與 CI 只安裝 `requirements*.lock` 內的版本。`requirements*.txt` 是允許範圍；改了它或要更新版本時重新產生鎖定檔並一起提交：

```bash
for f in requirements requirements-dev; do uv pip compile --upgrade --universal --python-version 3.12 --generate-hashes --no-header $f.txt -o $f.lock; done
```

環境變數：`NEXTICK_STORAGE`（local/firestore）、`NEXTICK_AUTH_MODE`（none/google）、
`NEXTICK_ALLOWED_EMAILS`、`NEXTICK_GCP_PROJECT`、`NEXTICK_DATA_DIR`（預設 `data/`）、
`NEXTICK_GEMINI_KEY`／`NEXTICK_GEMINI_MODEL`（選配：題材摘要，見「Gemini 題材摘要」）、
`NEXTICK_DRIVE_FOLDER_ID`／`NEXTICK_DRIVE_IMPERSONATE`（選配：日報連結，見「TASK-Schedule 日報連結」）、
`NEXTICK_BACKFILL_MONTHS`／`NEXTICK_BACKFILL_PAUSE`（選配：歷史日 K 回補，見「歷史日 K 回補」）、
`NEXTICK_MIS_BATCH`／`NEXTICK_MIS_TIMEOUT`／`NEXTICK_MIS_BUDGET`（盤中抓取：每批檔數、逾時秒數、單輪上限秒數）。

## 部署（Cloud Shell）

前置：完成 [`deploy/budget.md`](deploy/budget.md)（連結帳單、1 元預算告警）。以下在 Cloud Shell 的 repo 根目錄執行。

```bash
git clone https://github.com/Galen-Chu/Nextick.git && cd Nextick
PROJECT=<PROJECT_ID>; REGION=asia-east1; EMAILS=<you@gmail.com>   # 多個 email 以逗號分隔
gcloud config set project $PROJECT
```

1. **部署服務**（API＋前端；會啟用必要 API、建立 Firestore Native 資料庫，已存在則略過）：

   ```bash
   bash deploy/deploy_service.sh $PROJECT $REGION $EMAILS
   ```

   最後印出服務 URL（`https://nextick-….run.app`）。此時開網頁會看到「管理者尚未設定 Google Client ID」，屬正常。

2. **建立 Google 登入用的 OAuth 用戶端**（Console 操作，[官方說明](https://developers.google.com/identity/gsi/web/guides/get-google-api-clientid)）：
   - Google Auth Platform → **Branding**：填應用程式名稱、支援 email → Save。
   - **Audience**：選 External；發布狀態為 Testing 時，把允許登入的 email 加進測試使用者。
   - **Clients** → Create client → 應用程式類型 **Web application**；
     「已授權的 JavaScript 來源」填步驟 1 的服務 URL（只要 `https://` 加主機名，不含路徑）。
     不需要重新導向 URI。
   - 複製產生的 Client ID（`….apps.googleusercontent.com`）。

3. **補上 Client ID**（只改環境變數，不重建映像；`--update-env-vars` 會保留其他變數）：

   ```bash
   gcloud run services update nextick --region $REGION \
     --update-env-vars NEXTICK_GOOGLE_CLIENT_ID=<CLIENT_ID>
   ```

   重新整理網頁，應出現 Google 登入按鈕；用允許清單內的帳號登入。

4. **部署 Job（snapshot＋eod）**（部署後立即試跑一次 snapshot；非盤中回 `skipped_closed` 屬正常。eod 於 16:30 排程跑：官方收盤覆蓋、日 K、代號核對）：

   ```bash
   bash deploy/deploy_jobs.sh $PROJECT $REGION
   ```

5. **建立排程**（`nextick-intraday`：台北時間週一至五 09:00–13:30 每 30 分，每日 10 次；`nextick-eod`：16:30 盤後。可重跑）：

   ```bash
   bash deploy/scheduler.sh $PROJECT $REGION
   ```

6. **啟用快照一年保留的 TTL**（一次性；快照文件已帶 `expireAt` 欄位，Firestore TTL 到期自動刪除、不計費）：

   ```bash
   gcloud firestore fields ttls update expireAt --collection-group=slots --enable-ttl --project $PROJECT
   ```

   必須帶 `--enable-ttl`（2026-12-19 實測：省略時 gcloud 報 `Exactly one of (--disable-ttl | [--enable-ttl …]) must be specified`）。

### Gemini 題材摘要（選配）

eod_job 每日以官方收盤重算題材強弱後產生一段摘要：有 Gemini API key 時呼叫 Gemini 生成，
沒有 key（或呼叫失敗）時退回**確定性樣板**（最強/最弱前 3 題材），功能不中斷。
key 只走環境變數、不進版控（`AIza…` 開頭，從 [Google AI Studio](https://aistudio.google.com/apikey) 取得；
免費額度足夠每日一次的用量）。摘要由 **eod Job** 產生，部署 Job 後設定：

```bash
gcloud run jobs update nextick-eod --region $REGION \
  --update-env-vars NEXTICK_GEMINI_KEY=<KEY>
# 可選：換模型（預設 gemini-2.5-flash）
gcloud run jobs update nextick-eod --region $REGION \
  --update-env-vars NEXTICK_GEMINI_MODEL=gemini-2.5-flash
```

> `deploy_jobs.sh` 以 `--update-env-vars` 合併設定，重跑部署腳本會保留手動設的 key。
> 不要改用 `--set-env-vars`：它會清掉其他變數（2026-12-22 事故，見 `docs/HISTORY.md`）。

### TASK-Schedule 日報連結（選配，FR-11）

TASK-Schedule 的台股趨勢日報產出在使用者 Google Drive 的「ScheduleReport」資料夾。
eod_job 每日以 Drive API 取**資料夾內最近修改檔案**的名稱與連結，放進模型頁的摘要區
（不下載內容，只給連結）。串接走**服務帳戶 OAuth**（免費、無互動式同意）：

1. **共用資料夾**：在 Google Drive 把 ScheduleReport 資料夾「共用」給 eod Job 的服務帳戶
   （檢視者）。帳號格式：`<PROJECT_NUMBER>-compute@developer.gserviceaccount.com`
   （`gcloud projects describe $PROJECT --format='value(projectNumber)'` 查）。
2. **允許 impersonation**（Cloud Run 的 token 固定 cloud-platform 範圍，需借道換 drive.readonly）：

   ```bash
   SA=<PROJECT_NUMBER>-compute@developer.gserviceaccount.com
   gcloud iam service-accounts add-iam-policy-binding $SA \
     --member="serviceAccount:$SA" --role="roles/iam.serviceAccountTokenCreator" --project $PROJECT
   ```

3. **設定環境變數**（資料夾 ID＝開啟資料夾時網址 `/folders/` 後那段；SA 同上）：

   ```bash
   gcloud run jobs update nextick-eod --region $REGION \
     --update-env-vars NEXTICK_DRIVE_FOLDER_ID=<FOLDER_ID>,NEXTICK_DRIVE_IMPERSONATE=$SA
   ```

未設定或任何步驟失敗 → 模型頁如實顯示「未取得」，不影響 eod 執行。
與 Gemini key 同：重跑 `deploy_jobs.sh` 會保留這些變數。

### 歷史日 K 回補（選配，一次性手動）

讓回測（FR-14）與趨勢預測即刻有歷史可用，不必等日 K 自然累積 105+ 個交易日。
來源為官方個股月表（上市＝證交所 STOCK_DAY、上櫃＝櫃買 tradingStock），請求間隔 1 秒、
失敗退避重試後停該來源——重跑冪等續補。**先決條件：跑過至少一次 snapshot_job**
（市場別取自 securities）。

本機（寫到 `data/bars/`）：

```bash
.venv/Scripts/python -m nextick.jobs.backfill_job
```

Cloud Shell（寫到 GCS `bars/daily/`，部署後執行一次即可）：

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.lock
NEXTICK_STORAGE=firestore NEXTICK_GCP_PROJECT=$PROJECT \
NEXTICK_GCS_BUCKET=$PROJECT-nextick .venv/bin/python -m nextick.jobs.backfill_job
```

- 月份數預設 12（`NEXTICK_BACKFILL_MONTHS`，3–24 夾限）；全程約
  101 檔 × 12 月 ≈ 1,200 個請求 × 1 秒 ≈ 25 分鐘；間隔 2 秒約 45 分鐘，
  櫃買逾時重試會再久一些。
- **盤後漏跑、只缺最近幾天**：指令最後加 `--days 10`，改用當日全市場檔，約 1–2 分鐘。
- 每檔完成印一行進度並立即寫入；中斷後重跑會略過已補齊的舊月份（最近兩個月一律重查）。
- 完成後執行（或等當日）`nextick-eod` 一次，讓指標與預測以完整歷史重算。
- 誠實邊界：回補的是日 K——回測/趨勢/MA 序列即刻有史可用；模型評估的命中率
  不以回補資料事後偽造（預測史自 eod 上線日逐日累積）。

### 部署後確認

| 項目 | 方式 | 預期 |
| --- | --- | --- |
| 服務存活 | `curl <服務 URL>/api/health` | 200 |
| 環境變數 | `gcloud run services describe nextick --region $REGION --format 'yaml(spec.template.spec.containers[0].env)'` | 5 個 `NEXTICK_*`，email 清單完整 |
| 登入保護 | 未登入時呼叫 `/api/latest` | 401 |
| 安全標頭 | `curl -sI <服務 URL>/api/health` | 含 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY` |
| 排程存在 | `gcloud scheduler jobs list --location $REGION` | 有 `nextick-intraday`、ENABLED |
| 盤中執行 | 交易日 09:00 後看網頁「系統狀態」 | 每輪 `ok`（`partial`／`failed` 不算成功）、`wall_secs` ≤ 120 |
| 費用 | 帳單頁 | 當月 0 元 |

### 備份（每月，手動）

Firestore 誤刪無法復原，建議每月在 Cloud Shell 匯出一次到 GCS（資料量 MB 級，在免費額度內）：

```bash
gsutil mb -l asia-east1 gs://$PROJECT-nextick-backup 2>/dev/null || true   # 首次建立 bucket
gcloud firestore export gs://$PROJECT-nextick-backup --project $PROJECT
```

還原：`gcloud firestore import gs://$PROJECT-nextick-backup/…（export 時印出的路徑）`。

### 常見問題

- **重跑腳本**：`deploy_service.sh`、`deploy_jobs.sh` 可重跑（會更新；服務的環境變數採合併，已設的 Client ID 會保留，
  也可用第 4 個參數直接帶入）；`scheduler.sh` 也可重跑（排程已存在則以相同設定 update，不存在才 create）。
- **`--source` 建置 PERMISSION_DENIED（default service account is missing required IAM permissions）**：
  新專案的 Compute Engine 預設服務帳戶沒有編輯者角色。`deploy_service.sh` 會自動授予 `roles/run.builder`（建置）
  與 `roles/datastore.user`（執行期讀寫 Firestore），首次授權後等 120 秒再部署；若仍失敗，等幾分鐘重跑即可。
- **登入出現 access_denied**：發布狀態為 Testing 時，該 email 必須在 Audience 的測試使用者名單內。
- **登入後 403**：email 不在 `NEXTICK_ALLOWED_EMAILS`。多個 email 含逗號，要用 gcloud 的 `^;^` 自訂分隔語法：
  `gcloud run services update nextick --region $REGION --update-env-vars "^;^NEXTICK_ALLOWED_EMAILS=a@x.com,b@y.com"`。

## 檢查開發包

```bash
python tools/verify_kit.py
```

## 授權

[MIT](LICENSE)
