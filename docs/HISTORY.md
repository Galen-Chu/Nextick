# NexTick — 開發歷程（append-only）

> 開發時間軸、驗收紀錄、事故經過寫在這裡，**只往後追加、原封保留**。規則與地雷的一行版本在 `NexTick_Spec.md` §10。

## 2026-12-15～18　階段 1 首次部署與第一次驗收（未通過）

### 部署（Cloud Shell，專案 `nextick-517806`，asia-east1）

- 服務 URL：https://nextick-4lskedmcdq-de.a.run.app （Google 登入＋email 允許清單；Client ID 以 `/api/config` 執行期提供）。
- 線上探針（2026-12-16）：`/api/health` 200（`storage: firestore`）；未登入 `/api/latest`、`/api/system/status` 皆 401；首頁載入前端 bundle 與 GSI。
- 排程 `nextick-intraday`（`0,30 9-13 * * 1-5`，Asia/Taipei），首次觸發 2026-12-16 09:00，以 `nextick-scheduler` 服務帳戶執行。
- 部署途中三個問題（已修進 `deploy/`，commit `b804e25`、`77282e5`、`6232396`）：
  1. `--source` 建置 PERMISSION_DENIED：新專案 Compute 預設服務帳戶無編輯者角色 → 授 `roles/run.builder`，並預先授 `roles/datastore.user`（執行期 Firestore）。
  2. `deploy_jobs.sh`：`--args "-m,…"` 被 gcloud 當成旗標（expected one argument）→ `--args=-m,…`。
  3. 多個 email 含逗號會拆壞 `--set-env-vars` → `^;^` 自訂分隔＋`--update-env-vars`（合併，重跑不清掉 Client ID）。單一 email 已實測解析正確；多 email 尚未實測。

### 第一次驗收結果（排程 10 次／日；12/16 08:31 為手動執行，不計）

來源：`gcloud logging read … textPayload:"NEX_RUN"`（使用者 2026-12-18 貼回）。

| 日期 | `ok`（≥ 9） | 其中 101 檔全取得 | 每輪 ≤ 30 秒 | 403/429 | 判定 |
| --- | --- | --- | --- | --- | --- |
| 12/16 | 8/10 | 6 | 1/10 | 0 | 未過 |
| 12/17 | 5/10 | 4 | 5/10 | 0 | 未過 |

逐輪（status／wall_secs／resolved／stale）：

| slot | 12/16 | 12/17 |
| --- | --- | --- |
| 09:00 | ok／20.43／101 | ok／19.00／101 |
| 09:30 | ok／31.98／101 | ok／73.89／61／stale 40 |
| 10:00 | ok／47.01／101 | ok／19.68／101 |
| 10:30 | **skipped_closed**／48.36 | **skipped_closed**／44.48 |
| 11:00 | ok／106.24／80／stale 21 | **skipped_closed**／33.33 |
| 11:30 | **skipped_closed**／30.41 | ok／40.36／101 |
| 12:00 | ok／46.27／61／stale 40 | **skipped_closed**／33.36 |
| 12:30 | ok／49.57／101 | **skipped_closed**／22.97 |
| 13:00 | ok／35.05／101 | ok／26.98／101 |
| 13:30 | ok／31.69／101 | **skipped_closed**／18.56 |

### 診斷（讀 `nextick/jobs/snapshot_job.py`、`nextick/adapters/mis.py`）

1. **誤判休市（bug）**：`is_trading_day()` 只看第一批 40 檔；第一批逾時＋重試皆失敗 → 無任何 `d` → 回 False → `skipped_closed`，Job 結束碼 0，執行清單顯示 ✔，失敗被藏起來。7 次都在交易日盤中、耗時 18–48 秒，符合「15 秒逾時＋重試」而非真休市（真休市第一批會快速回應）。
2. **雲端 MIS 慢**：關卡 1（Cloud Shell）每批 2–3 秒、每輪 8.6–10.5 秒；Cloud Run Job 全成功輪次也 31–50 秒，每批十幾秒，逼近 15 秒逾時 → 整批失敗、沿用上一筆（`stale` 40／21 正好是一整批）。
3. 0 次 403/429：未觸發節流封鎖，屬「慢」而非「擋」。
4. **待補證據**：各批錯誤類型（TimeoutError 或 ConnectionReset 等）存在 Firestore `system_runs/{run_id}.batches[].error`，log 沒有；查詢指令見 `docs/PLAN.md`「下一步」。

### 使用者裁決（2026-12-18）

- `partial`（部分批次失敗、有 stale）**驗收不算成功**。
- MIS 逾時 15 → **30 秒**（重試仍 ≤ 1 次、間隔仍 ≥ 1 秒，不違反規則 5）。
- 每輪上限 30 → **120 秒**。
- 程式修正交由後續 Agent 處理；本次只更新 Spec（標〔待實作〕）、PLAN、HISTORY。

## 2026-12-18（續）　驗收修正實作（branch `fix/phase1-acceptance`）

依使用者上述裁決完成程式修正，4 個分層 commit（未 push，待核准）：

1. **交易日判斷改用全部批次**（`fix(job)`）：`snapshot_job` 改為一次 `fetch_channels(channels)` 抓完全部批次，
   再以所有回應判斷交易日；零筆有效資料（無任何 `d`）→ `status=failed`，不可回 `skipped_closed`。
2. **新增 `partial`／`failed` 狀態**（同上 commit）：任一批重試後仍失敗 → `partial`（失敗批留在 `run.errors`）；
   結束碼抽成 `exit_code()`，僅 `ok`、`skipped_closed` 為 0（Cloud Run 執行清單可見失敗）。
3. **MIS 逾時 15 → 30 秒**（`fix(mis)`）：`Fetcher` 預設 30、`MisAdapter(timeout=…)`、`Settings` 預設
   `NEXTICK_MIS_TIMEOUT=30`、`snapshot_job` 接線；批次 40／間隔 1 秒／重試 1 次不變。
4. **前端**（`fix(frontend)`）：`SystemPage` 狀態色補 `partial`→warn、`failed`→紅（新增 `.tag.bad`）；
   耗時目標文案 ≤30s→≤120s、逾時 15→30 秒；補一行狀態意義說明。
5. **測試**：`FakeMisAdapter` 改為自行分批並新增 `fail_batches` 情境；新增 6 個測試
   （首批失敗→partial 非休市、partial 沿用 stale、全失敗→failed、零有效資料→failed、結束碼對應、逾時參數 30）。
   pytest 60 全過、`verify_kit` 全綠、前端 `npm run build` 成功。

**注意**：本次有改前端，重新部署時 `deploy_jobs.sh` **與** `deploy_service.sh` 都要重跑。
文件同步：Spec 移除全部〔待實作〕並加 §13 紀錄；README 確認表改 `wall_secs` ≤ 120、預期 `ok`；PLAN「下一步」改為待使用者事項。

## 2026-12-18（續二）　優化第一輪（branch `optimize/round-1`）

依 PLAN 優化候選清單完成 5 項（76 測試全過、verify_kit 全綠、前端 build 成功）：

1. **O1 Firestore 讀取量**（`perf(api)`、`perf(frontend)`）：`/api/watchlist` 原本每 60 秒輪詢重讀
   securities 全集合（101 讀/次；頁面全天開著約 17.7 萬讀/日，超過免費額度 5 萬/日）。
   改為 `SecuritiesNameCache`（in-memory、TTL 600 秒、查無名稱不快取；服務 max-instances=1 單進程即一致）＋
   `/api/system/status` 加 `?runs=`（1–50）。前端系統狀態改成只在系統分頁輪詢。
2. **O3 非盤中退避**：`frontend/src/polling.ts`——盤中或快照仍新（<10 分）每 60 秒，否則 5 分鐘。
3. **O2 驗收工具**（`feat(tools)`）：`tools/acceptance.py` 在 Cloud Shell 讀 system_runs，
   自動輸出 §9 判定表（≥9 ok／≤120 秒／0 403/429；休市不計、未滿 10 輪標資料不足）。
   結束碼 0/2/1；判定邏輯純函式＋9 個測試。
4. **O5 CI**（`ci`）：`.github/workflows/ci.yml`——pytest＋verify_kit＋前端 npm build（GitHub 免費額度）。
5. **O10 備份**：README 部署後確認段補每月手動 `gcloud firestore export` 指令。

待辦不變：使用者重新部署（jobs＋服務）與重驗（可用 `tools/acceptance.py`）；O4、O6–O9 未做。

## 2026-12-18（續三）　優化第二輪（branch `optimize/round-2`，自 round-1 堆疊）

完成其餘 5 項候選（pytest 91 全過、verify_kit 全綠、前端 build 成功）：

1. **O4 快照保留（NFR-02）**（`feat(storage)`）：`FirestoreRepo.save_snapshot` 注入 `expireAt`
   （寫入日＋365 天）；README 部署步驟 6 補一次性 `gcloud firestore fields ttls update expireAt
   --collection-group=slots`（Firestore TTL 到期刪除不計費）。`latest`／`securities`／
   `system_runs` 不過期。Spec §5.3 已補機制。**gcloud TTL 指令本機未實測**，部署時執行、
   錯誤訊息貼回即可修正。
2. **O8 寫入一致性**（同上 commit）：`save_snapshot_and_latest` 把快照與 `latest/current`
   包進同一 Firestore batch；snapshot_job 改用之。
3. **O6 fail-closed**（`fix(auth)`）：`auth_mode=google` 但缺 `NEXTICK_GOOGLE_CLIENT_ID` 時，
  受保護端點回 503（原本 `audience=None` 等於不驗對象）；health／api/config 仍可診斷。
4. **O6 前端換發**（`fix(frontend)`）：401 事件觸發 `google.accounts.id.prompt()`（One Tap），
   有 Google 工作階段即靜默換發 ID token，每小時過期不再需手動登入。
5. **O7 bundle 瘦身**（`perf(frontend)`）：echarts 改 `echarts/core`＋Treemap＋Tooltip＋Canvas
   按需註冊，1,196KB → 581KB（gzip 396→195KB）。
6. **O9 MIS 契約測試**（`test(mis)`）：`tests/fixtures/mis_msg_sample.json`（關卡 1 欄位格式）
   ＋雙層測試（原始欄位存在／格式、各 price_kind 解析值）；改版時換 fixture 重擷樣本即可。

### 補正（同日，merge 後檢查 Actions 發現）

- **O5 評估有誤**：repo 自 `690784b`（2026-12-15 前端 MVP commit）就有 `.github/workflows/ci.yml`
  （名稱 `CI`；backend＝requirements-dev＋pytest＋verify_kit、frontend＝npm ci＋build），且每個 push 全綠。
  本輪 O5 在未察覺下以等價內容覆寫該檔——已還原 workflow 名稱 `CI` 並補回 pip cache，無功能損失；
  PLAN O5 與 Spec §13 的「repo 無 CI」敘述一併更正。教訓：盤點 repo 時根目錄的隱藏目錄（`.github/`）也要看。

## 2026-12-18（續五）　階段 2 開工；實機驗收延後（branch `phase2/eod`）

### 使用者裁決

1. **實機驗收延後**：暫無時間於 GCP 實機驗收，先進階段 2 開發（離線測試驗收）；
   實機項目集中後補（清單：部署兩腳本＋TTL、階段 1 重驗、eod 首跑、One Tap、警示通知、月帳單——見 PLAN）。
2. **基準模型預測提前到階段 2 eod_job**（§11 原待決）：預測史自上線日累積，FR-10 不空等。

### eod_job 骨幡（本日完成，105 測試全過、verify_kit 全綠、前端 build 成功）

- `nextick/adapters/twse_openapi.py`／`tpex_openapi.py`（§4.4 端點；TPEX 價量欄位名以輪詢候選處理，
  **實際欄位名待實機首跑確認**——錯了改 `PRICE_CANDIDATES` 一處即可）。
- `nextick/storage/bars.py`：LocalBars＋GcsBars（`gs://{project}-nextick`，deploy_jobs.sh 建 bucket），
  同日重跑冪等。
- `nextick/jobs/eod_job.py`：官方收盤覆蓋（`official_close`、`last_trade_price` 不動、漲幅重算）、
  日 K 追加、代號核對（`active=false`＋系統頁可見；**來源失敗的市場不判失效**）、
  狀態 `ok/partial/failed/skipped_closed` 與結束碼同 §5.4。交易日以「今日有快照」判斷。
- 部署：`deploy_jobs.sh` 部署 `nextick-eod`、`scheduler.sh` 建 14:40 排程（免費額度 2/3 個）。
- Spec §5.4 步驟 3（指標＋RSI）與步驟 4（基準預測）標〔待實作〕——階段 2 下一塊，連同
  vendor 複製 TASK-Schedule `indicators.py`（來源 HEAD `fd3d233`）。

### 指標與基準預測（同日完成，125 測試全過）

- `nextick/vendor/task_schedule/indicators.py`：自 TASK-Schedule `fd3d233` 整檔複製
  （§5.7：檔頭註明來源路徑／commit／日期／MIT，`vendor/task_schedule/README.md` 列清單，常數不改）。
- `nextick/domain/indicators.py`：RSI(14)（Wilder：前 14 檔變化簡單平均初始化即得第 14 檔值，
  之後平滑——實作時踩過 off-by-one，測試以手算值 2000/34 釘住）、`daily_indicators()`
  （日 K→最新一期讀數）、`baseline_predict()`（direction＝趨勢映射，confidence＝|票數|/6）。
- eod_job 步驟 3–4 上線：`indicators/{date}`、`predictions/{date}`（model `baseline_v1`），
  兩種儲存（Local／Firestore）都有 save/load。
- **對照測試**（§9 階段 2 驗收第 1 條）：`tests/test_vendor_indicators.py` 的 PINNED 值由
  來源版本（本機 D:\TASK-Schedule @ fd3d233）以固定輸入實際執行產生；改寫 vendor 需重產並記 §13。
- 注意：趨勢判定需 ≥65 個交易日 bars——上線初期（約前三個月）預測 direction=null，
  屬預期；若要加速，可評估盤後 OpenAPI 回補歷史日 K（未排程）。

### 警示系統與個股頁（同日完成，149 測試全過、前端 build 成功）

- **警示（FR-08）**：`domain/alerts` 八種規則——盤中 price/change_pct（≥/≤、stale 不觸發）、
  盤後 RSI（≥/≤）與 KD 金/死叉；snapshot_job／eod_job 各評估所轄 kind，觸發寫
  `alert_events/{date}`（同規則同日去重）並計入 run.alerts。API：rules CRUD（驗證）、
  events?since=。前端警示頁：60 秒輪詢、瀏覽器 Notification（首次載入不回放歷史；
  「只在頁面開著時有效」如實標示）。
- **個股頁（FR-02/03/06）**：lightweight-charts 4.2.3（Apache-2.0，footer 出處標示）。
  30 分圖＝快照顯示價連線＋量差（MIS 無真實 30 分 OHLC，不畫假 K 棒——詮釋記於 Spec §5.6）；
  日 K＝官方 OHLCV candles；五檔最佳買賣（FR-03）；指標籽（均線排列/MACD/RSI/KD/量比/趨勢）。
- 熱力圖 tooltip 補題材成交量合計（FR-05 完整版）；觀察清單點列進個股頁。
- **未做（如實）**：FR-06「參數可調」只到固定讀數（未做切換 UI，待驗收回饋）；
  瀏覽器通知的 60 秒送達屬實機驗收項目（延後清單第 6 項）。

## 2026-12-18（續六）　階段 2 邊角＋階段 3：模型評估、題材摘要、基本面（branch `phase3/model`）

使用者指示：「先補階段 2 邊角並接續開發階段 3，一起測試驗收」。173 測試全過、verify_kit 全綠、前端 build 成功。

### 邊角：FR-06 指標顯示切換

- `nextick/domain/indicators.py` 新增 `indicator_series()`（MA5/20/60/120/240、MACD 三線、RSI14、KD 全序列）；
  `/api/securities/{code}/indicators?series=1` 附 `indicator_series`。
- 個股頁：日 K 疊 MA 線（ma5/ma20/ma60 開關，各配色）、RSI 子圖（30/70 參考線）與 KD 子圖（K/D 兩線）開關。
  30 分圖不動（MIS 無對應資料）。「參數可調」仍限於顯示切換——調整指標參數（如 RSI 週期）需改程式，屬預期。

### FR-09/10 預測查詢與評估面板

- `nextick/domain/evaluation.py`：`evaluate_predictions()`——每筆預測＝D 盤後預測 D+1 方向，實際＝下一個
  **官方收盤**方向（漲/跌/平為獨立三類別）；統計整體與近 20/60 筆命中率、雙基準（重複昨天方向／永遠猜漲）、
  各代號明細。關卡 3 門檻（Spec §6 已記）：樣本 ≥20 且命中率 ≥兩基準最大值＋5pp 才算 above_baseline。
- API：`/api/predictions/latest`（回推 10 個交易日）、`/api/evaluation?days=90`；bars 10 分鐘 in-memory 快取
  （評估一次讀全代號 365 筆，避免多人輪詢放大 Firestore/GCS 讀取）。
- 前端「模型」頁：評估卡片（命中率＋基準對照＋verdict badge）、各代號命中率表、最近一輪預測概況、
  空狀態如實說明（預測史自 eod 上線日累積；<65 交易日 direction=null）。

### FR-12 題材摘要

- `nextick/domain/report.py`：`template_summary()`（確定性樣板：最強/最弱前 3）與 `gemini_summary()`
  （REST `generateContent`，模型預設 `gemini-2.5-flash` 可用 env 覆寫；回應無文字拋 ValueError）。
- eod_job 新增步驟 5：官方價重算 `theme_strengths` → 有 key 走 Gemini，**任何 Exception 退樣板**
  （errors 記 `{"step":"report"}`，不讓 eod 失敗）→ `reports/{date}`。`adapters/base.py` 新增 `http_post_json`。
- key 只走 `NEXTICK_GEMINI_KEY` 環境變數（服務端；不進前端、不進版控）。README 補設定說明
  （`gcloud run jobs update nextick-eod`；`deploy_jobs.sh` 用 `--set-env-vars`，重跑會清掉需補回）。

### FR-13 基本面（部分完成）

- `twse_openapi.py` 新增 `BWIBBU_ALL`（上市估值）：殖利率/PER/PBR/EPS——欄位名以 `VALUATION_FIELDS`
  輪詢處理，**實際欄位名待實機首跑確認**（與 TPEX `PRICE_CANDIDATES` 同模式）。eod best-effort
  寫 `fundamentals/{date}`（HttpError 只記 errors 不影響 status）。
- API `/api/securities/{code}/fundamentals`＋個股頁基本面 chips（缺值顯示「待補」與原因）。
- **未做（如實）**：上櫃估值（TPEX 對應端點待查）、月營收（BWIBBU 無此欄，需另接 OpenAPI）。

### 未完成與待決

- **FR-11（日報連結）blocked**：TASK-Schedule 日報輸出位置與存取方式未知——Spec §11 新增第 6 項待決，
  需使用者提供後實作。
- 實機驗收項目併入 PLAN 延後清單第 6 項（BWIBBU 欄位名、Gemini 實測、指標切換顯示）。

## 2026-12-18（續七）　上櫃估值＋月營收＋Drive 日報連結（branch `phase3/fundamentals`）

使用者指示：繼續開發上櫃估值與月營收；FR-11 日報在使用者 Google Drive「ScheduleReport」，
可走 Google 帳號／雲端 OAuth。189 測試全過、verify_kit 全綠、前端 build 成功。

### 端點查證（先查證再實作，不猜欄位名）

下載兩份官方 swagger.json（TWSE／TPEX）比對，並對四個端點各做**單次**實測 GET 釘住欄位：
- 上市月營收 `t187ap05_L`（1,090 筆）／上櫃月營收 `mopsfin_t187ap05_O`（900 筆）：同一套
  MOPS 中文鍵、單位新台幣千元、民國年月（11511→2026-11）。注意「公開發行」版 `t187ap05_P`
  只有 296 筆（非上市櫃的公開發行公司），**不是**上市＋上櫃的超集——上市要用 `_L`。
- 上櫃估值 `tpex_mainboard_peratio_analysis`（896 筆）：PriceEarningRatio/YieldRatio/
  PriceBookRatio/DividendPerShare（每股股利）。
- **更正一（既有 bug）**：BWIBBU_ALL 實際回應鍵為 `PEratio/DividendYield/PBratio` 且**無
  EPS 欄**——上一輪按 swagger 文件寫的候選 `YieldRate/PER/PBR/FiscalQuarterEPS` 全落空，
  上市估值本會全空（原列「待實機確認」的項目，這次直接抓到）。
- **更正二（既有 bug）**：TPEX `tpex_mainboard_quotes` 成交量欄位是 `TradingShares`
  （成交股數），`PRICE_CANDIDATES` 原列的 TradeVolume/Volume 不存在——上櫃日 K 的量
  本會全空。已改候選首位並更新 Spec §4.4。

### 實作

- `twse_openapi`：VALUATION_FIELDS 改實測鍵（eps 移除）；`fetch_monthly_revenue()`＋共用
  `revenue_rows_to_map()`（中文鍵解析、民國年月轉西元、全空列不保留——月份不算數值）。
- `tpex_openapi`：`fetch_valuation()`（peratio）＋`fetch_monthly_revenue()`（複用 MOPS 解析）；
  volume 候選首位改 TradingShares。
- `domain/fundamentals.py`：`merge_fundamentals()`——四來源以代號合併、只留觀察清單、
  None 不覆寫已有值。
- `adapters/google_drive.py`（FR-11）：`latest_report_link()`（files.list orderBy modifiedTime
  desc 取首筆 webViewLink；`http_get_json` 加 headers 參數）＋`default_token()`
  （ADC→impersonated_credentials 換 drive.readonly，任何失敗回 None）。
- eod_job：四基本面來源各自 best-effort（step 名 fundamentals_twse/tpex、revenue_twse/tpex），
  Drive 連結 best-effort 進 `reports/{date}.daily_report`；run 摘要加 `fundamentals` 計數。
- 前端：個股頁基本面 chips（殖利率/本益比/股價淨值比/每股股利(上櫃)/月營收億元＋年增%）；
  模型頁摘要下日報連結（有→連結＋修改時間；無→如實標原因）。

### 測試（173→189）

- 新 `tests/test_google_drive.py`（7）：link 解析/空夾/無 token 不發請求/HttpError 傳播；
  token 的 impersonation 與無 ADC 路徑（patch 真實 google-auth 模組屬性）。
- adapter 測試改用實測鍵名 fixture；eod_job 加四來源合併、單源失敗不致命、Drive 成功/
  失敗/未設定三態；**autouse fixture 把基本面四 fetcher 預設換空 map**——此前
  TestPhase3Steps 未注入 valuation_fetch，單元測試其實悄悄連了真實 OpenAPI（best-effort
  吞掉錯誤所以沒紅），一併杜絕。
- Settings/conftest 補 drive_folder_id、drive_impersonate。

### 待實機

Drive 全鏈路（共用資料夾→TokenCreator→env→模型頁連結）與 Gemini 首跑，併入 PLAN 延後
清單第 6 項；README 已寫完整設定步驟（三步）。EPS／除息日無免費來源欄位，如實不顯示。

## 2026-12-18（續八）　階段 4 第一輪：量能異常、策略回測、前端切割（branch `phase4/optimize`）

使用者指示「可以繼續下一階段」（階段 4：策略回測、效能調校、量能異常）。
204 測試全過、verify_kit 全綠、前端 build 成功（首屏 763→581KB）。

### FR-07 量能異常（Spec §6：某時點累計量 ÷ 近 20 個交易日同時點平均，≥2 倍警示）

- `nextick/domain/volume.py`：`collect_past_day_dates()`（往回找有快照的交易日，上限 45
  日曆天）、`build_baseline()`（每 slot 每 code 的 20 日平均；code 取最新一天清單、缺值不計、
  同日重複 slot 只算一次；<20 天回 None）、`attach_volume_flags()`（vol_ratio 二位小數、
  ≥2 標 vol_spike；未就緒/時點不在基準/參與天數 <10/分母 0 一律不標——規則 3）。
- snapshot_job 新增步驟 5：基準**每日只計算一次**（當日尚無/僅 1 個 slot 時），存
  `volume_baselines/{date}`（Firestore 讀取 ≈210 次/日：首輪掃 20 天各 10 slot、
  其餘各輪 1 次）；不足 20 日存 `ready:false` 標記本日不重試；整段 best-effort 包 try，
  儲存層失敗只記 errors。run 摘要加 `vol_spikes` 計數。
- 前端：觀察清單累計量欄加「量比 ×n.n」（≥2 另加「量能異常」紅標）、個股頁五檔列同款。

### FR-14 策略回測（§5.7 複製 TASK-Schedule `backtest_summary`）

- `nextick/vendor/task_schedule/backtest.py`：自 `Investigation_Intelligence/analysis.py`
  @fd3d233 複製，輸入形態自 {date:[o,h,l,c,v]} 改為日 K 列表；演算法與常數不改
  （MIN_SESSIONS＋horizon＋20 門檻、六票趨勢分桶、fwd/mdd/p10 定義）。
- **對照**：同一組 150 根固定種子日 K 同時餵來源版（D:\TASK-Schedule @fd3d233）與改寫版，
  輸出完全一致後以 PINNED 值釘進 `tests/test_vendor_backtest.py`（改寫需重產並記 §13）。
- API `/api/securities/{code}/backtest?horizon=`（5–60 夾限）；個股頁回測表
  （全部/多頭/盤整/空頭 × 樣本/平均報酬/勝率/最差十分位/平均區間回落）；日 K <105 根
  如實顯示「樣本不足，自 eod_job 上線起累積」。

### 效能：前端 code-splitting

- App.tsx 對 StockPage/ModelPage/AlertsPage/SystemPage 改 `React.lazy`＋Suspense：
  lightweight-charts（173KB gzip 55KB）移入個股頁 chunk 按需載入，首屏 bundle
  763KB→581KB（gzip 253→196KB）。總覽（echarts）維持首屏同步載入（預設分頁）。

### 測試（189→204）

- `tests/test_volume.py`（10）：collect/baseline/attach 的門檻與邊界（含 ≥2 含界、
  分母 0、天數不足、時點不在基準、同日重複 slot、最新日 code 清單）。
- `tests/test_snapshot_job.py` 加 `TestVolumeSpike`（2）：種 20 個過去交易日的 1030 slot →
  快照後 2330（2.5×）標異常、3081 比值 1.0；種 5 天 → 未就緒標記、無比值。
- `tests/test_vendor_backtest.py`（3）＋`tests/test_api.py` 加回測端點（足夠/不足）。

## 2026-12-18（續九）　歷史日 K 回補（branch `phase4/backfill`）

使用者指示「繼續開發歷史日K回補」。217 測試全過、verify_kit 全綠、adapter 對真實端點
各實測一次（2330/5483 各 21 根 11 月日 K）。

### 端點查證（OpenAPI 沒有歷史，逐一挖掘傳統 JSON 端點）

- TWSE：`/rwd/zh/afterTrading/STOCK_DAY?date=YYYYMM01&stockNo=<code>&response=json`
  （TASK-Schedule 307 教訓沿用：過速→HTTP 307 轉封鎖頁→非 JSON→視為失敗退避）。
- TPEX：舊 `st41.php` 已 404。由 404 頁 footer 找到新頁 → 反查 tables.js 得
  `API_PATTERN="/www/{LANG}/{ACTION}"`、action=`afterTrading/tradingStock`。
  **參數地雷（逐一實測釘住）**：月份由 `date`（西元 YYYY/MM/01）控制；只給 `d`（民國年/月）
  會被忽略永遠回當月；只給 `date` 回「參數輸入錯誤」——兩者並用才正確。歷史深度至
  民國 113 年無虞。上櫃量為**張數**（×1000 轉股數，與 eod TradingShares 同單位）。

### 實作

- `nextick/adapters/history_quotes.py`：純解析器（parse_twse_month／parse_tpex_month，
  fixture 為實擷值）＋月份 fetch（stat 非 OK／空 tables＝當月無資料，非錯誤）。
- `nextick/jobs/backfill_job.py`：手動一次性（不排程）。市場別取自 securities（缺→跳過
  並記錄）；月份數 NEXTICK_BACKFILL_MONTHS（3–24 夾限）；請求間隔 ≥1 秒；失敗退避
  20×attempt 秒重試 ≤2，仍失敗**停止該來源**（已落地月份保留、重跑冪等續補）；
  **當日列不寫入**（今天由 eod_job 擁有）；結束寫 system_runs（kind=backfill，
  含各來源統計與「日 K <65 根」代號數）。狀態 ok／partial／failed。
- `bars.append_many`：整批 upsert——GCS 從逐筆讀寫（~250×2 操作/檔）改每檔 1 讀 1 寫。
- 誠實邊界（Spec §5.4 已記）：回補的是日 K——回測／趨勢預測／MA 序列即刻有史；
  FR-10 命中率不以回補資料事後偽造（預測史自上線日累積）。

### 測試（204→217）

`tests/test_backfill.py`（13）：解析器（含張→股、stat 非 OK、空表）、URL 釘住（TPEX
雙日期參數）、月份序列跨年、run_backfill 五態（ok／當日排除／中停 partial＋另一來源
照常＋退避 20 秒／無市場別全跳過／below_trend_gate 計滿）。Settings 補
backfill_months／backfill_pause（conftest＋test_api 三處）。

## 2026-12-18（續十）　大盤與籌碼頁（branch `phase4/market`）

使用者指示「先執行下一步開發」（§5.7 建議清單的大盤／籌碼）。239 測試全過、verify_kit
全綠、前端 build 成功（MarketPage 5.6KB 獨立 chunk，首屏不變）。

### 端點查證（九個，全部單次實測釘住，Spec §4.4）

大盤/類股（自 TASK-Schedule `twse_history.py` 已驗證的清單）：MI_5MINS_HIST＋FMTQIK
（加權指數月表，13 筆/月）、MI_INDEX type=IND（32 類指數）、BFIAMU（類股成交值）。
籌碼（自 `fetchers.py`）：T86（三大法人，16,423 列；假日回「查無資料」→回看）、MI_MARGN
（融資融券個股明細加總）、TAIFEX 期貨三大法人（外資 TX 淨 OI −101,935 口實測；
**API 對無資料日期靜默回退——日期必取自 row 的 Date 欄**）、TAIFEX PutCallRatio
（**日期參數被忽略、回多日降冪→取 ≤ 今日最新列**）、MI_INDEX type=ALL（5.7MB，
只取「漲跌證券數合計」表：股票 841 漲/189 跌）。

### 實作

- §5.7 vendor 複製兩檔（README 已列）：`twse_history.py`（32 類股常數＋三個解析器，
  刪去來源的檔案 I/O 與 update_* 迴圈）、`chips.py`（五個籌碼解析改成吃 payload 的
  純函式）。fixtures＝2026-12-18 實擷（大檔修剪），PINNED 值釘住（tests/test_vendor_market.py）。
- `jobs/market_update.py`＝eod 步驟 6（best-effort、間隔 ≥1 秒、可注入 fetch/sleeper）：
  加權指數當月＋缺漏前月（2–4 請求）、類股當日（週末跳過、非交易日記 no_trade 只查一次）、
  籌碼五項（T86 回看 ≤5 天）→ GCS/local `market/{taiex,sectors,chips}.json`
  （`storage/market.py`，每日各 1 讀 1 寫；chips 各子項自帶實際資料日期）。
- `domain/market.py`＋`/api/market`：加權指數直接餵 `daily_indicators`（與個股同一套
  六票趨勢/MA/MACD/RSI/量比——常數一致可比較）；類股 chg1/ret5/ret20/RS20（歷史不足
  如實 None）；籌碼外資/投信以張呈現。
- 前端「大盤」tab（lazy chunk）：指數卡＋指標 chips＋籌碼卡（各子項標資料日期）＋
  32 類股表（當日漲跌排序）。空狀態如實說明等待 eod。
- eod 測試的 autouse 離線防護擴及 market 步驟。

### 測試（217→239）

test_vendor_market（8）：解析器 PINNED（含回看/日期過濾/空表）。test_market（12）：
面板計算（短史無指標、lots 換入銀行家捨入、缺史 None、排序）、market_update 編排
（全綠輪、taiex 失敗不致命、週末不打類股端點）、API 端點（seeded/空）。test_eod_job
加 TestMarketStep（2）。

## 2026-12-18（續十一）　階段 4 收尾輪：四項優化（branch `phase4/polish`）

使用者指示「前四項可以先做優化，測試驗收成功後，確定沒問題就可以更新文件與規檔收尾」
（第五項自動月備份維持手動，O10 已有 README 說明）。256 測試全過、verify_kit 全綠、
前端 build＋tsc 成功（MarketPage 8.5KB chunk，lightweight-charts 與個股頁共用獨立 chunk）。

### ①大盤 K 線圖

`/api/market?series=1` 附 `taiex_series`（重用 `indicator_series` 的 ma20/ma60＋OHLC／
成交值，尾端 180 根）；大盤頁 lightweight-charts candles＋MA 疊圖＋成交值直條
（與個股頁同一套 MA 定義與配色）。

### ②類股龍頭 KD 時機

- §5.7 vendor 複製（與來源逐字核對）：`leaders_from_openapi`（twse_history——t187ap03_L×
  STOCK_DAY_ALL 市值取各類股最大者）與 `leader_timing`（analysis.py `_leader_timing` 更名，
  輸入形態相同）。**不抄 FALLBACK_LEADERS**（規則 3：缺地圖就待補）。
- market_update 加 leaders 步驟：每日 1 個 STOCK_DAY_ALL GET（週末跳過）→ 各龍頭 HLC
  冪等追加 `market/leader_bars.json`（日期取 row 的 Date 民國字串、留 130 日）；地圖
  `market/leaders.json` 月更，**≥30 類才採用**（來源不完整記錯誤、不覆蓋不採用）。
- `sectors_panel` 每列附 `leader:{code,name,cap,timing}`；timing＝vendor `leader_timing`
  （≥20 日 HLC 才有值，否則 None）。
- 端點欄位實測釘住：t187ap03_L（1,099 筆：公司代號/簡稱/產業別/已發行普通股數）、
  STOCK_DAY_ALL（1,401 筆：Date 民國、HighestPrice/LowestPrice/ClosingPrice）→
  fixtures `mkt_t187.json`／`mkt_stockdayall.json`（5 類股各前 3 大市值＋無報價陪襯，
  期望值以 2026-12-17 實價釘住：台泥/華城/和泰車/台積電/文曄）。

### ③Gemini 摘要納入市場事實

market_update 結尾輸出 `facts`（taiex/chips 面板——只含當日實得子項）；eod_job 把步驟 6
**提前到 report 之前**，facts 餵 `gemini_fn(themes, date, market)` 與樣板
（`domain/report.market_fact_lines`：大盤漲跌/成交值/廣度/外資投信張數/TX OI/P/C；
不可用的子項整行不出現）。

### ④前端 ErrorBoundary＋API 安全標頭

`components/ErrorBoundary.tsx`（class，攔 lazy chunk 載入失敗——部署新版後舊 chunk 消失——
與分頁渲染錯誤，fallback 附「重新載入」；標頭不包，導覽可用）。`api/app.py` middleware：
nosniff／X-Frame-Options DENY／Referrer-Policy／CSP `frame-ancestors 'none'; base-uri 'self';
object-src 'none'`（保守組合——完整 script-src 會擋 GSI 與 Vite 產物）。

### 順手修的既有問題

- `sectors_panel` 對單元素類股值（`[close]` 無成交值）潛在 IndexError——改 `_close/_turnover`
  安全取值（新測試釘住）。
- `tools/verify_kit.py` 的 unittest 子程序在 Windows 管線下以 cp950 編碼、印「✗」即炸——
  subprocess 補 `PYTHONIOENCODING=utf-8`（本機環境差異，非程式邏輯問題）。

### 測試（239→256）

test_vendor_backtest（+2：leader_timing 常數 KD 釘 k=d=50、黃金交叉與三種門檻）。
test_vendor_market（+2：leaders_from_openapi PINNED／邊界）。test_market（+5：
taiex_series、leader_hlc 解析（民國日期＋缺價略過）、sectors_panel 龍頭欄、leaders
編排（月更不重抓／不完整不採用／失敗不致命／週末跳過併入原測）、API series=1＋leaders、
安全標頭）。test_report（+2：facts 行為與部分可用）。test_eod_job（+2：facts 進樣板、
facts 傳 Gemini；既有 gemini fake 簽名加第三參數）。


## 2026-12-22 階段 1 第二次驗收（FAIL）與診斷

- Cloud Shell 跑 `tools/acceptance.py nextick-517806`：12/21 ok 8/10、12/22 ok 5/10（標準 ≥9）；403/429 兩日全 0；12/22 1200 輪 wall 124.7s 超過 120 秒上限。12/16–18 為舊修訂數據（僅參考）。
- 新增 `tools/diagnose.py`（本日 744c3aa 起）：攤開非 ok 輪次的批次錯誤——兩日共 10×`TimeoutError: The read operation timed out`＋2×`non-JSON response ('')`，全為單批讀取逾時（30 秒），非被擋。
- 處置（待使用者於 Cloud Shell 執行）：`gcloud run services update nextick --region asia-east1 --update-env-vars NEXTICK_MIS_TIMEOUT=45`。選 45 的理由：最壞單批 45+45＋間隔 ≈93s，加其他批仍 <120s，不會為了救 ok 率弄破 wall 標準；重試 ≤1 次（紅線）不變。若 45 仍不足再評估 60。
- 之後：連續 2 個交易日（調整生效起算）重跑 acceptance.py；diagnose.py 順手修批次欄位名（size）。
- 同日指令修正紀錄：最初的處置指令誤寫為兩種錯誤形式，實際執行皆失敗——
  ① 服務名誤給 `nextick-intraday`（那是 Scheduler 工作名稱；Cloud Run 服務名為 `nextick`）→ "could not be found"；
  ② 服務名改正後誤用 `--set-env-vars NEXTICK_MIS_TIMEOUT=45`——該語意是**整組取代**，清掉了 `NEXTICK_GCP_PROJECT`／`NEXTICK_STORAGE=firestore`／`NEXTICK_AUTH_MODE=google`／`NEXTICK_ALLOWED_EMAILS`，`settings.from_env` 退回 local/none 預設，新修訂 nextick-00004-s74 容器開機即失敗（未監聽 PORT=8080）。失敗修訂不接流量，線上仍由 nextick-00003-vds 服務，未影響營運。
  地雷：Cloud Run 改環境變數一律用 `--update-env-vars`（合併），`deploy/deploy_service.sh` 的註解本就有此警告。
- 追記（同日第三次失敗與真因）：改用 `--update-env-vars NEXTICK_MIS_TIMEOUT=45` 後仍失敗（nextick-00005-4lp 同樣未監聽 8080）。真因：**`--set-env-vars` 的破壞會寫進服務 spec 並留存**——即使該次部署失敗、修訂不接流量，`services describe` 可見 spec 只剩 `NEXTICK_MIS_TIMEOUT=45` 一個變數；之後的 `--update-env-vars` 是在殘缺 spec 上合併，救不回被清掉的變數。恢復程序：① 從最後健康修訂 `gcloud run revisions describe nextick-00003-vds --format 'yaml(spec.containers[0].env)'` 抄回全部鍵值；② 一次 `--update-env-vars "^;^K=v;…"` 設回（email 含逗號，必須用 `^;^` 分隔，同 deploy_service.sh 的做法）；③ describe 驗收全員到齊。舊修訂組態凍結不受影響，服務於修復期間照常運作。
- 追記（同日復原完成，但發現真正的目標是 Job）：使用者從 nextick-00003-vds 抄回五項變數後兩次 update 復原——第一次誤帶範本佔位符（00006-wdv 短暫上線），隨即以正確值重設，**00007-wr4 服務中**；describe 驗收六項到齊（五原值＋NEXTICK_MIS_TIMEOUT=45）。服務網址區域格式 https://nextick-43620778264.asia-east1.run.app（與原 a.run.app 同服務）。
- **關鍵釐清**：§9 看的 snapshot 是 **Cloud Run Job**（`nextick-snapshot`，排程器打 Job 的 `:run`），Job 有自己的環境變數（`deploy_jobs.sh` 的 COMMON_ENV），**服務 env 改了不影響它**——timeout 還要設在 Job 上：`gcloud run jobs update nextick-snapshot --region asia-east1 --update-env-vars NEXTICK_MIS_TIMEOUT=45`（Job 的 env 未被破壞，merge 即可）。`nextick-eod` 不碰 MIS（無 MisAdapter/timeout 引用），不需設。`deploy_jobs.sh` 兩處 `--set-env-vars` 改 `--update-env-vars`（關閉 12-16 記過的「重跑清掉需補回」地雷）。
- 追記（同日 Job 更新完成）：使用者執行 `jobs update --update-env-vars NEXTICK_MIS_TIMEOUT=45` 成功，並手動 `jobs execute` 煙霧測試通過（nextick-snapshot-98jw5，1/1 complete；非盤中屬 skipped_closed 正常）。註：`jobs describe --format 'yaml(spec.template.spec.containers[0].env)'` 印出 null，是該 format 路徑對 Job 資源不適用的顯示問題，驗證 env 請用 `--format yaml | grep -A2 "name: NEXTICK"`。至此調整全部到位，待 12-23/12-24 以 45 秒 timeout 的實跑數據驗收 §9。

## 2026-12-23～24 階段 1 第三次驗收（FAIL）與程式修正

### 實測結果（`NEXTICK_MIS_TIMEOUT=45`、`NEXTICK_MIS_BATCH=40`）

| 日期 | `ok`（≥ 9） | 101 檔全取得 | 最長耗時（≤ 120s） | 403/429 | 判定 |
| --- | --- | --- | --- | --- | --- |
| 20261223 | 10/10 | 10/10 | 78.1s | 0 | **PASS（首次單日 PASS）** |
| 20261224 | 6/10 | — | 199.8s | 0 | FAIL |

12/24 四個非 `ok` 輪次明細：
- **0930 `partial`**（`resolved=101`、`wall=199.82s`）：b1(40) a1 timeout → a2 38.3s｜b2(40) a1 timeout → a2 12.9s｜b3(21) a1 5.9s（`warm()` 約耗 45s）。
- **1000 `failed`**（`resolved=0`、`wall=9.48s`）：全部 6 次嘗試皆 `RemoteDisconnected`（`warm()` 靜默失敗導致 CookieJar 為空）。
- **1030 `partial`**（`resolved=101`、`wall=138.69s`）：b1(40) a1 18.7s｜b2(40) a1 28.1s｜b3(21) a1 timeout → a2 9.8s（`warm()` 約耗 32s）。
- **1300 `partial`**（`resolved=61`、`wall=174.66s`）：b1(40) a1 22.8s｜b2(40) a1/a2 皆 timeout｜b3(21) a1 timeout → a2 6.2s。

12/24 批次大小與耗時對照：
- Batch 1（40 檔）：平均 15.5s（max 38.3s）
- Batch 2（40 檔）：平均 26.7s（max 44.4s＋雙逾時）
- Batch 3（21 檔）：平均 6.1s（max 11.5s）

### 診斷與本次修正（2026-12-25）

1. **`batch_failed` 誤判 bug**（`nextick/jobs/snapshot_job.py`）：原程式 `any(b.get("error") for b in meta)` 只要第 1 次失敗就會把整輪判為 `partial`，即便第 2 次重試成功且 101 檔全取得（如 12/24 0930、1030）。改為 `has_failed_batch(meta)`，僅在某批重試後仍失敗（下一筆不是該批的後續重試）時才標 `partial`，與 docstring 及 Spec §5.4 一致；於 `tests/test_snapshot_job.py` 補回歸測試（`FakeMisAdapter` 補 `retry_ok_batches`）。
2. **`Fetcher.warm()` 加固**（`nextick/adapters/mis.py`）：原本共用完整批次 timeout（45s）且失敗靜默略過不重試，既可能單獨燒掉 32–45s，也可能留下空 CookieJar 導致後續 6 次嘗試全 `RemoteDisconnected`。改為專用短逾時 `WARM_TIMEOUT=12` 秒（不超過 `timeout`）、失敗重試 1 次（間隔 `WARM_PAUSE=1.0` 秒，403/429 立即拋 `MisBlocked`，守規則 5）、回傳 `bool` 並記錄 `last_warm_error`；`snapshot_job` 若遇 `warm()` 仍失敗即記錄 `mis_warm` 進 `run.errors`（fail-visible）。於 `tests/test_mis.py` 補 `TestWarm` 測試。
3. **順手修正日期相依測試**（`tests/test_api.py`）：`test_bars_30m_from_snapshots` 與 `test_indicators_endpoint` 原以固定 `TRADING_DATE=20261215` 搭配真實 `now_tpe()`，2026-12-25 起滿 10 天超出 API 回看視窗而失敗；改為 `monkeypatch.setattr("nextick.api.app.now_tpe", lambda: NOW)` 保持決定性。
4. **部署參數調整（待使用者於 Cloud Shell 執行）**：重部署 `nextick-snapshot` 並設定 `NEXTICK_MIS_BATCH=20,NEXTICK_MIS_TIMEOUT=30`（仍守 §4.1 紅線：每批 ≤40、間隔 ≥1s、重試 ≤1 次），生效後連續 2 個交易日再以 `tools/acceptance.py` 驗收。


## 2026-12-28　三項優化（單輪時間上限、echarts 升級、文件與部署參數）

1. **單輪抓取上限 110 秒**（`nextick/adapters/mis.py`、`NEXTICK_MIS_BUDGET`）：原本只有逐批逾時，最壞情況（預熱與 6 批全部逾時重試）估計約 400 秒。
   改為從 `warm()` 起算總時間，剩餘不足 5 秒就不再發請求；未發出的批次在 meta 標 `skipped` 並帶錯誤訊息，該輪判 `partial`。
   110 秒內仍容得下兩次「逾時後重試成功」。批次、間隔、重試、403/429 規則不變。
2. **順手修正**：`resolve_markets()` 抓取失敗時，代號原本會被當成「查無」而以上市（tse）存檔，上櫃股會因此一直抓不到；改記為失敗、下一輪再問。
3. **echarts 5.5→6.1**：修中度 XSS（GHSA-fgmj-fm8m-jvvx），`npm audit` 0 項。以固定資料比對桌機升級前後的熱力圖，外觀一致；提示與點選結果在桌機、手機皆相同。主 bundle 582→609 kB。
4. **部署參數**：`deploy_jobs.sh` 的 snapshot Job 固定帶每批 20 檔、逾時 30 秒，覆蓋先前手動設的 45 秒。
5. **測試**：新增單輪上限（假時鐘）與真實 socket 測試。後者抓到一個開發中的錯誤：回應讀完後 http.client 已關閉 socket，再設逾時會丟 `Bad file descriptor`，若上線會讓每批都失敗。

線上探針（2026-12-28）：`/api/health` 正常、受保護端點未登入 401、安全標頭齊全、前端 bundle 與當時的 `main` 建置一致。排程 Job 的部署版本未確認（需 GCP 權限）。

### 部署後盤中實測（同日，約 09:00 部署完成）

| 輪次 | 狀態 | 取得 | 耗時 |
| --- | --- | --- | --- |
| 09:00 排程 | ok | 101/101 | 26.0s |
| 09:00 部署腳本試跑（與排程同時執行） | partial | 100/101 | 106.0s |
| 09:30 排程 | ok | 101/101 | 71.5s |

- 試跑各批 18.4／27.0／23.9／18.3／8.2 秒，都一次成功；第 6 批只有 1 檔，因剩餘時間不足 5 秒未發出請求。單輪上限如設計運作，但問題出在切出了只有 1 檔的尾批 → 改每批 21 檔，共 5 批。
- MIS 首頁 `index.jsp` 回 404（Cloud Shell 實測；`stock/index` 與 `stock/index?lang=zhHant` 為 200）。無 cookie 仍可取得資料；新首頁是否改善速度待觀察。
- 部署腳本的試跑在盤中會與排程同時抓取 → 改為平日 08:50–13:40 略過。

## 2026-12-28　第一批優化修正（全專案檢查後）

全部先在本機重現，再寫會失敗的測試，最後修正。

| 問題 | 重現結果 | 修正後 |
| --- | --- | --- |
| eod_job 不核對來源日期 | 餵 12/24 的官方檔給 12/28 的盤後程式：存成 12/28 官方收盤，狀態 `ok` | 存進 12/24 的日 K，顯示價不變，狀態 `failed` 並記錄原因 |
| 模型頁讀取佔住整個服務 | 模擬每檔讀取 0.08 秒：評估 9.5 秒，期間 `/api/health` 等 9.2 秒 | 評估 1.1 秒，其他請求不等待 |
| 警示門檻可存 `nan` | 存入後規則清單一直回 500 | 回 400；代號不在觀察清單也回 400 |
| 30 分 K 跨日成交量 | 每日第一筆減到前一天累計量（−48,800 張） | 每日從 0 起算；延遲報價不計量 |
| 只有警示分頁會通知 | 輪詢寫在該頁元件內 | 移到 App 層；瀏覽器實測總覽、大盤頁都會通知，不重播舊事件 |

- 摘要提示詞原本寫死「15 個題材」「官方收盤價」，改用實際題材數並拿掉不一定成立的說法。
- 觀察清單擴充（101→118 檔）已完成但先移出本次修正，等階段 1 驗收通過後另開 PR。

## 2026-12-28　第二批優化修正

| 項目 | 修正前 | 修正後 |
| --- | --- | --- |
| Node 版本 | 映像與 CI 用 Node 20（2026-04 已停止維護） | Node 24 LTS（維護到 2028-04），實際以 24.24.0 安裝、測試、建置通過 |
| Python 套件 | 每次部署安裝當下最新版，CI 與正式環境可能不同 | `requirements*.lock` 固定版本與雜湊，映像與 CI 都以 `--require-hashes` 安裝 |
| 前端測試 | 無 | vitest 11 項：輪詢節奏、警示通知、讀取失敗、舊回應不可蓋掉新資料；CI 另加部署映像建置 |
| 讀取失敗 | 靜默略過；大盤、模型、個股等頁寫成「尚無資料」，請求沒有逾時、卡住就停止輪詢 | 顯示原因、資料時間與重試鈕；60 秒逾時；失敗後 60 秒再試 |
| 手機版面 | 導覽列文字直排、題材名稱被截成「…」、觀察清單的價格在畫面外 | 導覽列一行、題材名稱完整、價格與漲跌直接可見（題材欄在手機隱藏，用上方篩選） |

- 320、390、1280 px 逐頁檢查：沒有頁面橫向溢出，也沒有 JavaScript 錯誤。
- 個股頁快速切換「30 分／日 K」時，較慢的舊回應原本可能蓋掉新圖，一併修正。

## 2026-12-28　第三批優化修正

前四項先在本機重現，再寫會失敗的測試，最後修正。

| 問題 | 重現結果 | 修正後 |
| --- | --- | --- |
| 延遲報價觸發漲跌幅警示 | 沿用前一天 +10% 的報價，「≥6%」規則觸發 | 與價格警示相同，延遲／待補一律不觸發 |
| 延遲報價標成量能異常 | 前一天全日量 ÷ 今天 09:00 平均＝62.5 倍 | 不計量比，也不納入基準 |
| 盤後執行 snapshot 蓋掉官方收盤 | 20:05 試跑後 2330 由 `official_close` 變回 `last` | 直接結束，不抓取、不寫入；隔天照常 |
| 模型一天即可通過門檻 | 101 檔、1 個交易日就判「顯著優於基準」 | 需 ≥20 個交易日；近 20／60 改為交易日 |
| 映像檔累積 | 每次部署建 3 份，沒有清理規則 | 兩個 Job 共用一份；每個映像保留最近 3 版 |
| 排程停擺沒有提示 | 網站照常回應舊資料 | 超過 10 分鐘沒有應有的快照時顯示哪一輪、什麼原因；休市不提示 |

- 清理規則以 gcloud 本身的程式轉換並對照官方文件格式；尚未對真實專案執行過，設定失敗只會提醒，不影響部署。

## 2026-12-28　盤後改用當日收盤來源

| 時間 | 來源 | 結果 |
| --- | --- | --- |
| 14:42 | OpenAPI `STOCK_DAY_ALL`、`tpex_mainboard_quotes` | 都是 12/24 |
| 14:42 | 櫃買 `dailyQuotes?date=2026/12/28` | 0 筆 |
| 14:53 | 證交所 `MI_INDEX?date=20261228`、櫃買 `dailyQuotes` | 都已有 12/28 收盤 |
| 14:55 | 證交所 `T86`（三大法人） | 尚無資料 |

- 休市日（12/25）兩個新來源都回空表，不會回別天的資料。
- 櫃買該端點約 2 MB，未壓縮時 5 次出現 1 次 525、1 次 50 秒傳不完；改用 gzip 並重試。
- 以當日真實來源在本機跑完整 eod：101／101 檔官方收盤、狀態 `ok`、52 秒。
- 同時修正：來源空表曾會把該市場全部代號標成失效；類股空表曾會把當天永久記成非交易日。

## 2026-12-28　盤後 403 與階段 1 第四次驗收

- **盤後**：Cloud Logging 顯示 12/22–12/24 的 eod 都在寫 `daily/0056.json` 時被拒（缺 `storage.objects.create`）。官方收盤在此之前已存，日 K、指標、預測、摘要都沒有。程式中斷時不寫 `system_runs`，所以網頁看不到失敗。
- 12/28 15:15 後手動補跑也失敗，當日紀錄尚未取得，原因待確認。
- **階段 1 驗收 FAIL**：12/28 ok 8/10。10:30 前兩批逾時、碰到 110 秒上限；11:30 每批都被來源中斷連線（19.7 秒）。403/429 為 0。
- **補上結果**：授予 bucket 權限後，12/28 16:30 排程的 eod 為 `ok`（官方收盤 101、日 K 101、124.6 秒）。同日 16:32 三大法人已出版（14:55 尚未）。

## 2026-12-29　回補可續跑

- 使用者執行 12 個月回補時畫面沒有任何訊息，等待過久而中斷；原本重跑要從頭查。改為每檔印進度、重跑略過已補齊的月份。
- 單次查詢實測：證交所 0.2–0.3 秒；櫃買 0.4 秒，但 3 次中有 1 次 30 秒逾時。間隔 2 秒時全程估計約 45 分鐘，另加逾時重試。

## 2026-12-30　只補最近幾天的快速回補

- 使用者重跑逐檔回補：21 檔花 21 分鐘，後段每檔約 2 分鐘，遠慢於前一天估計的全程 45 分鐘。這 21 檔的舊月份都已存在，實際只需補最近幾天。
- 新增 `--days N`：改用盤後的當日全市場檔，10 個日曆天約 14–16 個請求；以真實來源在本機實測 83 秒、101 檔、6 個交易日共 605 根。

## 2026-12-31　階段 1 第五次驗收（未通過）與重試時機

| 日期 | ok | 失敗輪次 |
| --- | --- | --- |
| 12/29 | 8/10 | 10:30 逾時、13:00 全部斷線（16.5 秒） |
| 12/30 | 7/10 | 10:30、11:00、13:00 逾時 |

- 12/30 10:30 整輪 84.8 秒，其中約 62 秒是同一批兩次逾時；其餘批次平均約 5 秒。原本失敗後隔 2 秒就重試，常落在同一波故障裡，也擠掉後面批次的時間。
- 改為全部批次抓完才重試、距離失敗 ≥45 秒（時間不足時縮短）。模擬：整輪斷線持續 20–40 秒時，舊順序一批都拿不到，新順序五批全部取得，整輪約 75 秒。請求次數、批次大小、最短間隔都不變。效果需盤中實測，離線測試只驗證順序與時間上限。
- `tools/diagnose.py` 增列各次請求的順序與耗時（`--all` 可看成功輪次）。
- eod：12/28、12/29、12/30 連續三天 `ok`（12/30 官方收盤 100 檔，1 檔上櫃當日無收盤價）。

## 2026-12-31　部署重試修正，快速回補改善

- 重試時機的修正於 12/31 盤中部署（09:30 輪之後、11:37 之前）；當天 09:00、09:30 兩輪仍是舊版，兩輪都 `ok`。1/1 休市，部署後第一個完整交易日是 1/4。
- `--days 14` 兩次被使用者中斷：抓取階段都完成（12/17–12/30 共 9 個交易日），之後逐檔讀寫 GCS 沒有任何訊息，看起來像卡住。第一次停在最後統計筆數，此時 101 檔的寫入已全部完成。
- 改為每檔只讀一次、內容沒變就不上傳、每 10 檔印一行進度；雲端往返由每檔約 5 次降為 2–3 次。
