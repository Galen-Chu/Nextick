# NexTick — 台股即時趨勢儀表板 規格

版本：2026-12-09　狀態：關卡 1 已通過（早盤、尾盤前各一次 PASS），可進入階段 1（MVP）
背景與決策脈絡見 SA 文件：https://claude.ai/artifact/3Vrui7p1s1LMXEFiWNWQqk （本規格與 SA 文件衝突時以本規格為準）

本規格隨開發持續更新：每個階段驗收時，把新的決策、實測數據與地雷補進對應章節，並在 §13 變更紀錄加一行。
給開發 Agent 的工作規則在 repo 根目錄的 `CLAUDE.md`。

NexTick 是**獨立專案**（repo：[Galen-Chu/Nextick](https://github.com/Galen-Chu/Nextick)），獨立開發、部署與版本控管。它參考 [TASK-Schedule](https://github.com/Galen-Chu/TASK-Schedule) 的實作經驗，並可引用其程式碼，但兩者沒有執行期相依，規則見 §5.7。


## 1. 專案摘要

| 項目 | 內容 |
| --- | --- |
| 名稱 | NexTick（中文名「次跳」） |
| 使用者 | 單一使用者（個人投資人兼開發者），以高股息 ETF 為核心、題材股為衛星 |
| 核心價值 | 盤中每 30 分鐘看到 15 個題材、101 檔的價格、強弱、指標與警示；盤後看模型預測與評估 |
| 題材分類 | 4 類：收益防禦（核心：高股息 ETF、金融、電信、生活消費）、半導體與 AI 硬體、前瞻科技、能源與醫療（後三類為衛星）；定義在 `config/watchlist.json` 的 `categories` |
| 範圍外（第一版） | 下單、興櫃、期貨選擇權、多使用者、對外公開、行動 App |
| 免責 | 指標與模型僅供參考，畫面需顯示「非投資建議」 |

---

## 2. 已定案決策

| 決策 | 內容 |
| --- | --- |
| 預算 | 每月 0 元 |
| 盤中資料 | 證交所基本市況網站 MIS（`getStockInfo`），**唯一盤中來源** |
| 更新頻率 | 盤中 09:00–13:30 每 30 分鐘，一天 10 次 |
| 盤後資料 | 證交所 OpenAPI、櫃買中心 OpenAPI（官方、免金鑰）；FinMind 免費額度僅作補充 |
| 不使用 | Yahoo（從 Google 機房 IP 全部回 403/429）；Fugle／Shioaji（付費或需開戶，列為未來升級） |
| 部署 | Google Cloud：Cloud Scheduler → Cloud Run Job（抓取）＋ Cloud Run 服務（API＋前端）＋ Firestore ＋ Cloud Storage |
| 排程 | Cloud Scheduler（GitHub Actions cron 在 TASK-Schedule 實測延遲 2.5–7 小時，不可用於盤中） |
| 專案關係 | 獨立 repo；參考並可引用 TASK-Schedule 程式碼（複製進本 repo，不跨 repo import，§5.7） |
| 摘要 | Gemini，參考 TASK-Schedule `core/llm.py` 的做法（缺 key 自動退回樣板） |
| 警示 | 瀏覽器通知（Notification API），不用外部推播服務 |
| 後端 | Python 3.12 ＋ FastAPI |
| 前端 | React ＋ TypeScript（Vite），由 Cloud Run 服務提供靜態檔 |
| 圖表 | TradingView lightweight-charts（K 線）、ECharts（熱力圖、評估圖） |

---

## 3. 關卡 1 實測證據（2026-12-09，Google Cloud Shell）

| 時間 | 時段 | 判定 | 取得價格 | 一輪耗時 | 每批耗時 | 資料落後中位數 | MIS 被擋 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 13:19 | 盤中（尾盤前） | PASS（1 批失敗後重試成功） | 101 / 101 | 9.8 秒 | 1.9 秒 | 78 秒 | 0 |
| 09:38 | 盤中 | PASS | 101 / 101 | 8.6 秒 | 2.0 秒 | 53 秒 | 0 |
| 09:34 | 盤中 | 單輪 PASS（解析步驟網路不穩） | 101 / 101 | 10.5 秒 | 3.0 秒 | 33 秒 | 0 |
| 08:50 | 開盤前 | WARN（非盤中） | 100 / 100 | 3.3 秒 | 0.1 秒 | 12 秒 | 0 |

**必須寫進設計的四個發現**

1. **Yahoo 在雲端完全不可用**：200 次請求全部 403/429。雲端上沒有盤中備援，MIS 失敗時保留上一次快照並標示「延遲」。
2. **盤中多數價格不是成交價**：有最新成交價（`z`）的只有 3 檔（09:38）到 13 檔（13:19），其餘 85–97 檔只能用買一賣一中間價或單邊報價。
   → 系統必須保存「每檔最後一次真正的成交價」與「本次報價推估價」兩個欄位，畫面標示價格類型（§4.3）。
3. **盤中回應慢 20–30 倍**：每批 0.1 秒 → 2–3 秒。維持批次 40、間隔 1 秒，一輪約 10 秒，遠低於上限 120 秒。
4. **代號會失效**：5371 中光電已由 3718 中光電投控取代、6806 森崴能源已下市。系統每天盤後要用官方清單核對代號（§5.4）。

---

## 4. 資料來源契約

### 4.1 MIS（盤中，唯一來源）

參考實作：`reference/probe_gate1.py` 的 `Fetcher`、`mis_batch`、`parse_mis_item`、`resolve_exchanges`（含 17 個離線測試）。

- **端點**：`GET https://mis.twse.com.tw/stock/api/getStockInfo.jsp`
- **參數**：`ex_ch=tse_2330.tw|otc_3081.tw|…`（上市 `tse_`、上櫃 `otc_`，以 `|` 串接）、`json=1`、`delay=0`、`_=<毫秒時間戳>`
- **前置**：先 GET `https://mis.twse.com.tw/stock/index?lang=zhHant` 取 cookie（舊 `index.jsp` 已 404，見 §10 地雷 13）（專用短逾時 12 秒、失敗重試 1 次、403/429 立即停，見 §10 地雷 11）；請求帶 `Referer` 為該頁、一般瀏覽器 User-Agent
- **節流參數**：批次 40（上限；實務可調小如 20）、批次間隔 1 秒、逾時 30 秒、重試 1 次（逾時 2026-12-18 由 15 秒調為 30 秒，見 §10 地雷 8、11）
- **重試時機**：失敗的批次先跳過，全部批次抓完後才重試，且距離該批失敗 ≥45 秒（時間不足時縮短，留 30 秒給重試）。次數與間隔不變（見 §10 地雷 18）
- **單輪上限**：從前置步驟起算 110 秒（`NEXTICK_MIS_BUDGET`，夾 30–110）。時間用完就不再發請求，剩餘批次記為失敗、該輪判 `partial`（見 §10 地雷 12）
- **上市/上櫃判斷**：新代號第一次出現時，`tse_` 與 `otc_` 都問一次，以回應的 `ex` 欄位為準並存起來
- **欄位對應**

| MIS 欄位 | 意義 | NexTick 欄位 |
| --- | --- | --- |
| `c` / `n` / `ex` | 代號／名稱／市場別 | `code` / `name` / `market` |
| `z` | 最近成交價（常為 `-`） | `last_trade_price`（有值才更新） |
| `pz` | 前一筆成交價（開盤前試撮也會出現） | 備用 |
| `b` / `a` | 五檔買價／賣價（`_` 分隔，最佳價在第一個） | `bid1` / `ask1` |
| `y` | 昨收 | `prev_close` |
| `v` | 累計成交量（張） | `cum_volume_lots` |
| `o` / `h` / `l` | 開／高／低 | `open` / `high` / `low` |
| `tlong`（毫秒）或 `d`＋`t` | 資料時間 | `data_time` |

### 4.2 交易日判斷

不另外呼叫休市日 API。Job 抓完**全部批次**後，以所有有回應的標的判斷：多數標的的 `d`（YYYYMMDD）不等於今天 → 判定休市（`skipped_closed`），記錄後結束、不寫快照。

**一筆資料都沒抓到不是休市，是失敗**（`status=failed`，Job 以非 0 結束、系統頁亮紅燈）。2026-12-16／17 舊版只看第一批、
第一批失敗就判休市，交易日盤中誤判 7 次（見 §10 地雷 9）；2026-12-18 已修正為抓完全部批次再判斷，零筆有效資料回 `failed`。

### 4.3 價格規則（重要）

依序取第一個有值者，並記錄 `price_kind`：

| 順序 | 來源 | `price_kind` | 畫面標示 |
| --- | --- | --- | --- |
| 1 | `z` | `last` | 成交價 |
| 2 | `pz` | `prev_trade` | 前一筆成交 |
| 3 | `b`、`a` 第一檔中間值 | `mid_quote` | 報價推估 |
| 4 | 只有一邊報價 | `one_side_quote` | 報價推估 |
| 5 | 盤中都沒有 → 沿用上一次快照 | `stale` | 延遲（顯示資料時間） |
| 盤後 | 官方收盤價覆蓋當日最後一筆 | `official_close` | 收盤價 |

- `last_trade_price` 只在 `z` 有值時更新，跨快照保留（存於 `latest/current`）。
- 漲跌幅以「顯示價格」對 `y` 計算，並一律帶 `price_kind`。

### 4.4 盤後來源

| 來源 | 端點 | 用途 |
| --- | --- | --- |
| 證交所網站 JSON | `https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date=YYYYMMDD&type=ALLBUT0999&response=json`（2026-12-28 實測 1,406 筆） | 上市當日收盤、代號核對、類股龍頭每日 HLC |
| 證交所 OpenAPI | `…/v1/exchangeReport/STOCK_DAY_ALL`（最近出版日，非當日） | 類股龍頭地圖（月更） |
| 櫃買網站 JSON | `https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes?date=YYYY/MM/DD&type=EW&response=json`（2026-12-28 實測 13,797 筆含權證；2 MB，以 gzip 傳輸 0.36 MB） | 上櫃當日收盤、代號核對 |
| 證交所 OpenAPI | `…/v1/exchangeReport/BWIBBU_ALL`（2026-12-18 實測 1,087 筆） | 上市估值（FR-13） |
| 櫃買 OpenAPI | `…/openapi/v1/tpex_mainboard_peratio_analysis`（2026-12-18 實測 896 筆） | 上櫃估值（FR-13） |
| 證交所 OpenAPI | `…/v1/opendata/t187ap03_L`（2026-12-18 實測 1,099 筆） | 上市公司基本資料：類股龍頭地圖（月更，市值最大者） |
| 證交所 OpenAPI | `…/v1/opendata/t187ap05_L`（2026-12-18 實測 1,090 筆；MOPS 表） | 上市公司月營收（FR-13） |
| 櫃買 OpenAPI | `…/openapi/v1/mopsfin_t187ap05_O`（2026-12-18 實測 900 筆；同 MOPS 欄位） | 上櫃公司月營收（FR-13） |
| Google Drive API v3 | `GET https://www.googleapis.com/drive/v3/files`（資料夾最近檔案；OAuth 見 §5.4 步驟 5） | TASK-Schedule 日報連結（FR-11） |
| TWSE 傳統 JSON（非 OpenAPI） | `/rwd/zh/afterTrading/STOCK_DAY?date=YYYYMM01&stockNo=<code>&response=json`（個股×月） | 歷史日 K 回補（上市） |
| 櫃買傳統 JSON（非 OpenAPI） | `/www/zh-tw/afterTrading/tradingStock?d=<民國年/月>&date=<西元YYYY/MM/01>&code=<code>`（個股×月） | 歷史日 K 回補（上櫃） |
| TWSE 傳統 JSON | `/rwd/zh/TAIEX/MI_5MINS_HIST`＋`/rwd/zh/afterTrading/FMTQIK`（月，2026-12-18 實測 13 筆/月） | 加權指數日 K（大盤頁） |
| TWSE 傳統 JSON | `/rwd/zh/afterTrading/MI_INDEX?type=IND`＋`BFIAMU`（日） | 32 類股收盤＋成交值 |
| TWSE 傳統 JSON | `/fund/T86?date=&selectType=ALL`（假日回看 ≤5 天）；`/exchangeReport/MI_INDEX?type=ALL`（4–5MB，取漲跌證券數合計表） | 三大法人買賣超；上市漲跌家數 |
| 證交所 OpenAPI | `…/v1/exchangeReport/MI_MARGN`（全市場個股明細，加總） | 融資融券餘額（張） |
| TAIFEX OpenAPI | `…/v1/MarketDataOfMajor…FuturesContractsBytheDate?dateStart=&dateEnd=`；`…/v1/PutCallRatio`（Cloudflare 前緣需瀏覽器 UA；日期參數會被忽略/靜默回退——**日期以 row 的 Date 欄為準**） | 外資 TX 淨未平倉；Put/Call 比 |
| TASK-Schedule 可引用的實作 | ~~`core/data/twse_history.py`、`core/data/fetchers.py`~~ 已依 §5.7 複製（vendor `twse_history.py`（含 `leaders_from_openapi`）＋`chips.py`＋`backtest.py`（含 `leader_timing`）） | 大盤與籌碼面板、類股龍頭、回測（已上線） |

上市代號欄位為 `Code`，上櫃為 `SecuritiesCompanyCode`（參考實作 `check_eod` 已處理）。

**欄位名（2026-12-18 以官方 swagger＋單次實測 GET 釘住）**：
- `BWIBBU_ALL` 實際回應鍵為 `Code/Name/PEratio/DividendYield/PBratio`（**無 EPS 欄**；
  swagger 文件上的 `YieldRate/PER/PBR` 與實際回應不一致——以實測為準，adapter 留候選輪詢後備）。
- `tpex_mainboard_quotes` 成交量＝`TradingShares`（成交股數；無 `TradeVolume` 鍵），
  其餘價欄 `Open/High/Low/Close`。
- `tpex_mainboard_peratio_analysis` 鍵為 `SecuritiesCompanyCode/PriceEarningRatio/
  YieldRatio/PriceBookRatio/DividendPerShare`（與 swagger 一致）。
- 月營收兩表（上市/上櫃）同一套中文鍵：`公司代號/資料年月（民國）/營業收入-當月營收/
  營業收入-去年同月增減(%)/累計營業收入-前期比較增減(%)`，金額單位新台幣千元。
- **回補來源（2026-12-18 逐項實測釘住，均為傳統 JSON 端點——OpenAPI 只給最近一日）**：
  TWSE `STOCK_DAY` 日期民國、量＝股數、`stat!="OK"`＝當月無資料（非錯誤）；TPEX
  `tradingStock` 量＝**張數（×1000 轉股數）**，且**月份由 `date`（西元月首日）控制**——
  只給 `d` 會被忽略永遠回當月、只給 `date` 回參數錯誤，兩者並用才正確。TWSE 對過速以
  HTTP 307 轉址到封鎖頁（隨頁非 JSON → HttpError），退避 20 秒重試 ≤2、連續失敗停該來源。

### 4.5 不使用的來源

- Yahoo（TASK-Schedule `core/data/fetchers.py` 的 `fetch_yahoo_*`）：雲端被擋，**不要引用進 NexTick 的雲端排程路徑**。

---

## 5. 系統設計

### 5.1 架構

```
Cloud Scheduler ──(09:00–13:30 每 30 分)──▶ Cloud Run Job: snapshot ──▶ MIS
                └─(16:30)──────────────────▶ Cloud Run Job: eod ──────▶ 證交所／櫃買 OpenAPI、Gemini
                                                    │
                                                    ▼
                                    Firestore（快照、最新狀態、指標、警示、預測）
                                    Cloud Storage（日 K 歷史 JSON）
                                                    │
                                                    ▼
                         Cloud Run 服務：FastAPI（/api/*）＋ 前端靜態檔
                                                    │
                                                    ▼
                         瀏覽器：每 60 秒輪詢；觸發警示時以 Notification API 通知
```

### 5.2 目錄結構（Nextick repo 根目錄）

```
Nextick/
├── README.md                     # 專案說明（開發中由 Agent 擴充）
├── LICENSE                       # MIT
├── CLAUDE.md                     # 給開發 Agent 的工作規則
├── AGENTS.md                     # Agent 統一入口（與 CLAUDE.md 對應維護）
├── NexTick_Spec.md               # 本規格（持續更新）
├── docs/                         # PLAN.md（時程規劃）
├── config/
│   └── watchlist.json            # 4 分類、15 題材、101 檔
├── reference/                    # 關卡 1 實測腳本（參考實作，勿直接部署）
├── evidence/                     # 實測證據
├── tools/                        # verify_kit.py
├── nextick/
│   ├── adapters/                 # base.py（Adapter 介面）、mis.py、twse_openapi.py、tpex_openapi.py
│   ├── domain/                   # models.py、pricing.py（§4.3）、indicators.py、alerts.py、themes.py
│   ├── storage/                  # firestore_repo.py、gcs_archive.py
│   ├── jobs/                     # snapshot_job.py、eod_job.py
│   ├── api/                      # FastAPI app 與路由
│   ├── vendor/task_schedule/     # 從 TASK-Schedule 複製的程式碼（§5.7）
│   └── settings.py
├── frontend/                     # React + TS（Vite）
├── tests/
├── Dockerfile                    # python:3.12-slim，只裝 NexTick 需要的套件
└── deploy/                       # deploy_service.sh、deploy_jobs.sh、scheduler.sh、budget.md
```

### 5.3 Firestore 資料模型（以寫入次數最少為原則）

| 集合／文件 | 內容 | 寫入頻率 |
| --- | --- | --- |
| `snapshots/{YYYYMMDD}/slots/{HHMM}` | 一個文件裝該時點全部 101 檔（約 20 KB） | 每日 10 次 |
| `latest/current` | 最新顯示價、`price_kind`、`last_trade_price`、資料時間、題材強弱 | 每日 10 次 |
| `securities/{code}` | 名稱、市場別、所屬題材、`active`、最後出現日 | 有變動才寫 |
| `themes/{id}` | 名稱、角色（core/satellite）、成員、目標比重 | 使用者編輯時 |
| `indicators/{YYYYMMDD}` | 當日全部標的的日線指標（一個文件） | 每日 1 次 |
| `alert_rules/{id}`、`alert_events/{YYYYMMDD}` | 警示規則與觸發紀錄 | 低 |
| `predictions/{YYYYMMDD}`、`evaluations/{model}` | 模型預測與滾動評估（階段 3） | 每日 1 次 |
| `reports/{YYYYMMDD}`、`fundamentals/{YYYYMMDD}` | 題材摘要（含 FR-11 日報連結）與基本面（階段 3） | 每日 1 次 |
| `volume_baselines/{YYYYMMDD}` | 量能基準（FR-07）：每 slot 的 20 日同時點平均；含未就緒標記 | 每日 1 次 |
| `system/runs/{run_id}` | 每次 Job 的耗時、成功檔數、錯誤、price_kind 分布 | 每日約 11 次 |

- 日 K 歷史放 Cloud Storage：`bars/daily/{code}.json`（每日盤後追加）；大盤資料
  `market/{taiex|sectors|chips}.json`（每日 eod 各 1 讀 1 寫——加權指數日 K 累積、
  32 類股逐日、籌碼逐日各子項自帶資料日期）與 `market/{leaders|leader_bars}.json`
  （龍頭地圖**月更**（當月市值最大者，≥30 類才採用）；龍頭 HLC 每日自 STOCK_DAY_ALL
  追加——日期取自 row 的 `Date`（民國），冪等覆蓋、只留最近 130 日）。
- **快照保留 1 年（NFR-02，2026-12-18 起）**：snapshot 文件寫入時帶 `expireAt`（寫入日＋365 天，
  `firestore_repo.expire_at()`），搭配 Firestore TTL policy（collection group `slots`，部署後以
  `gcloud firestore fields ttls update expireAt --collection-group=slots` 一次性啟用）到期自動刪除；
  官方計價 TTL 刪除不計費。`latest/current`、`securities`、`themes`、`system_runs` 不過期。
- 估計每日寫入 < 100 次、讀取 < 2,000 次（前端每 60 秒讀 `latest/current` 一次），遠低於免費額度。

### 5.4 Job 行為

**snapshot_job（盤中，每 30 分鐘）**
1. 讀 `securities`，以 MIS 批次抓取全部標的；新代號先解析市場別。
2. 判斷交易日（§4.2）：休市 → `skipped_closed` 結束；一筆都沒抓到 → `failed` 結束。
3. 依 §4.3 計算顯示價；更新 `last_trade_price`。
4. 計算題材強弱（成員顯示價漲跌幅等權平均）與警示，寫入 Firestore。
5. 量能異常標記（FR-07，2026-12-18 實作）：報價加 `vol_ratio`（當時點累計量 ÷ 近
   20 個交易日同時點平均）與 `vol_spike`（≥2 倍）；基準每日第一輪計算一次、存
   `volume_baselines/{date}`（之後各輪讀同一份，控制讀取量）；歷史 <20 交易日存
   「未就緒」標記本日不再重試；單一時點參與天數 <10 不出比值（規則 3）；
   best-effort——儲存層失敗只記 errors，不影響本輪狀態。
6. 寫 `system/runs`，`status` 取值：
   - `ok`：全部批次成功（101 檔皆本輪取得）
   - `partial`：部分批次重試後仍失敗、有標的沿用上一筆（`stale`）——**驗收不算成功**
   - `failed`：一筆都沒抓到（零筆有效資料，§4.2）
   - `blocked`：任一批 403/429 → 停止本輪、保留上一筆快照
   - `skipped_closed`：休市（§4.2）

   Job 結束碼：`ok`、`skipped_closed` 為 0，其餘非 0（Cloud Run 執行清單顯示失敗，失敗可見）。
6. 一輪目標 ≤ 120 秒（2026-12-18 由 30 秒放寬：Cloud Run 實測每批十幾秒，見 §10 地雷 8），抓取本身上限 110 秒（§4.1），Job 逾時上限 10 分鐘。

**eod_job（16:30）**（2026-12-18 上線：五個步驟皆完成）
1. 抓證交所、櫃買指定日期的全市場收盤（§4.4；失敗隔 20 秒重試 ≤2 次，403/429 立即停），覆蓋 `latest` 的顯示價（`official_close`，§4.3；
   `last_trade_price` 不動），追加日 K 到 GCS（`bars/daily/{code}.json`，同日冪等）。
   交易日以「今日有快照」判斷：無 → `skipped_closed`；單一來源失敗 → `partial`
   （該市場不覆蓋、不判失效）；兩來源皆失敗或零筆官方收盤 → `failed`（結束碼非 0）。
   **每列資料日期必須是今天才算官方收盤**（§10 地雷 14）：來源尚未出版今天的檔案時，舊資料只補進它
   自己日期的日 K，不覆蓋顯示價、不產生今日預測、不觸發盤後警示；其餘步驟照常，狀態 `partial`／`failed`。
2. 代號核對：觀察清單中不在兩份清單的代號 → `securities.active=false`，並在系統頁提示使用者
   （不要自動替換代號；來源失敗的市場不據此判失效——規則 3）。
3. 以 `nextick/vendor/task_schedule/indicators.py`（自 TASK-Schedule `fd3d233` 複製，§5.7）計算日線指標，
   新增 RSI(14)（`nextick/domain/indicators.py`），寫入 `indicators/{YYYYMMDD}`；與來源版本的一致性由
   `tests/test_vendor_indicators.py` 的固定資料對照測試釘住（§9 階段 2 驗收第 1 條的離線部分）。
4. 基準模型（六票趨勢 × KD 時機）每日預測寫入 `predictions/{YYYYMMDD}`
   （2026-12-18 使用者裁決自階段 3 提前，使預測史及早累積）；趨勢判定需 ≥65 個交易日 bars，
   上線初期 `direction` 為 null（不捏造）；滾動評估面板與 Gemini 題材摘要（缺 key 退回樣板）屬階段 3。
5. 題材摘要寫 `reports/{YYYYMMDD}`（FR-12：以官方收盤重算的題材強弱為本；Gemini 優先、
   缺 key／任何失敗退確定性樣板——金鑰只從環境變數 `NEXTICK_GEMINI_KEY`／`NEXTICK_GEMINI_MODEL`，
   規則 6）。同文件附 TASK-Schedule 日報連結 `daily_report: {name, url, modified}`（FR-11：
   設 `NEXTICK_DRIVE_FOLDER_ID` 時以 Drive API v3 取資料夾內最近修改檔案的 `webViewLink`；
   驗證走服務帳戶 impersonation 換 `drive.readonly`——使用者先把 ScheduleReport 資料夾共用給
   eod 服務帳戶並授予 `roles/iam.serviceAccountTokenCreator`，見 README；未設定／失敗只記錄、
   不加連結，絕不失敗本輪）。基本面寫 `fundamentals/{YYYYMMDD}`（FR-13：四來源
   上市估值 `BWIBBU_ALL`＋上櫃估值 `peratio`＋上市月營收 `t187ap05_L`＋上櫃月營收
   `t187ap05_O`，各自 best-effort、單一來源失敗只記錄；EPS／除息日無對應欄，如實不顯示）。
   摘要**納入市場事實**（2026-12-18 起）：步驟 6 提前於本步驟執行，`market_update`
   回傳的 `facts`（大盤漲跌／成交值／漲跌家數／外資投信張數／TX 淨 OI／P/C——只含
   當日實際取得的子項）餵給 Gemini prompt 與樣板（`domain/report.market_fact_lines`）。
6. 大盤與籌碼（2026-12-18 實作，`jobs/market_update.py`；§5.7 vendor 複製 TASK-Schedule
   解析器）：加權指數日 K（MI_5MINS_HIST＋FMTQIK，當月＋缺漏前月 2–4 請求）與 32 類股
   當日（MI_INDEX IND＋BFIAMU；週末跳過；空表記錯誤、重跑可補，不記成非交易日）累積到
   GCS `market/*.json`；籌碼（T86 三大法人回看 ≤5 天／MI_MARGN 融資融券／TAIFEX 外資
   TX 淨 OI 與 Put-Call 比——**日期取自資料列本身**／MI_INDEX type=ALL 漲跌家數）寫
   `market/chips.json`（各子項自帶實際資料日期）。類股龍頭（2026-12-18 加入）：以步驟 1 的
   當日全市場收盤追加各類股龍頭 HLC 到 `market/leader_bars.json`（週末跳過）；
   地圖 `market/leaders.json` 月更（`t187ap03_L` × STOCK_DAY_ALL 市值取最大，**≥30 類才
   採用**——來源不完整就不覆蓋也不採用，不用內建名單 fallback，規則 3）。結尾輸出
   `facts`（taiex/chips 面板）供步驟 5 摘要。全部 best-effort、請求間隔 ≥1 秒，
   單項失敗只記 errors 不影響 eod 狀態。

**backfill_job（手動一次性，2026-12-18 實作；不在排程內）**
- 目的：歷史日 K 回補——FR-10 評估與 FR-14 回測不必等日 K 自然累積 105+ 交易日（§6 閘門）。
- 來源：上市 TWSE `STOCK_DAY`、上櫃 TPEX `tradingStock`（§4.4，個股×月；上櫃張數 ×1000 轉股數）。
- 禮儀：請求間隔 `NEXTICK_BACKFILL_PAUSE`（預設 1 秒，夾 ≥0.5）；失敗退避 20×attempt 秒重試
  ≤2，仍失敗**停止該來源本輪**（已取得月份照常落地，重跑冪等續補；不規避）。
- 月份數 `NEXTICK_BACKFILL_MONTHS`（預設 12，夾 3–24）；**當日列不寫入**（今天的官方收盤由
  eod_job 擁有）；市場別取自 `securities`（第一次 snapshot 後才有，缺的代號跳過並記錄）。
- 只補最近幾天：`--days N`（1–31 個日曆天，不含今天），用 `daily_quotes` 全市場檔，每平日每市場 1 個請求、間隔 ≥3 秒。
- 重跑續補（2026-12-29）：舊月份已有 ≥15 根即略過、最近兩個月一律重查；每檔完成印進度。
- 寫入 `bars.append_many`（每檔讀兩次寫一次）；結束寫 `system_runs`（kind=backfill，
  含各來源統計、錯誤與「日 K <65 根」代號數——fail-visible）。狀態 ok／partial／failed。
- 邊界（如實）：回補的是**日 K**——趨勢預測、回測、MA/RSI/KD 序列即刻有歷史可用；
  FR-10 的命中率**不以回補資料事後偽造**（預測史仍自 eod 上線日逐日累積）。

### 5.5 API（FastAPI）

| 方法與路徑 | 用途 |
| --- | --- |
| `GET /api/latest` | 最新快照（含 `price_kind`、資料時間、題材強弱） |
| `GET /api/themes`、`GET /api/themes/{id}` | 題材與成員 |
| `GET /api/securities/{code}/bars?interval=30m\|1d` | 30 分 K（由快照組成）、日 K |
| `GET /api/securities/{code}/indicators` | 指標序列 |
| `GET /api/securities/{code}/backtest?horizon=` | FR-14 策略回測（六票趨勢分桶前瞻統計；日 K 不足如實回 empty） |
| `GET/POST/PUT/DELETE /api/alerts/rules` | 警示規則 |
| `GET /api/alerts/events?since=` | 觸發紀錄（前端輪詢後發瀏覽器通知） |
| `GET /api/predictions/latest`、`GET /api/evaluation` | FR-09／10（已上線；關卡 3：未顯著優於基準前，預測只出現在評估頁） |
| `GET /api/reports/latest`、`GET /api/securities/{code}/fundamentals` | FR-12 每日摘要（含 FR-11 日報連結）／FR-13 基本面（估值＋月營收） |
| `GET /api/market[?series=1]` | 大盤面板：加權指數（六票趨勢等指標）／32 類股（含龍頭 KD 時機）／籌碼（最近盤後；eod 步驟 6 更新）；`series=1` 附指數 K 線序列（OHLC＋成交值＋MA20／MA60，尾端 180 根） |
| `GET /api/system/status` | 最近幾次 Job 狀態 |

**登入**：Google 登入（Google Identity Services ID token），後端驗證 email 在允許清單（環境變數）。

### 5.6 前端頁面

1. **總覽**：15 題材熱力圖，依 4 個分類分區（`config/watchlist.json` 的 `categories`）、大盤狀態、最後更新時間。
2. **觀察清單**：表格（代號、名稱、顯示價＋價格類型標籤、漲跌幅、累計量＋量比（FR-07，
   ≥2 倍另標「量能異常」）、資料時間），可依題材篩選與排序。
3. **個股頁**：30 分 K＋日 K（lightweight-charts，Apache-2.0 出處標示於頁尾）、MA／KD／MACD／RSI、基本面（階段 3）。
   **詮釋（2026-12-18 實作）**：30 分圖以快照顯示價連線＋量差長條呈現（MIS 無每 30 分真實 OHLC，
   不畫 K 棒以免誤導——規則 3／4）；日 K 為官方 OHLCV candles＋可切換 MA5/20/60 疊圖與
   RSI14／KD 子圖（FR-06）；指標為最近盤後讀數。基本面 chips：殖利率／本益比／股價淨值比／
   每股股利（上櫃來源）／月營收（億元＋年增%，MOPS 千元換算）；EPS 與除息日無來源欄位，
   如實不顯示（規則 3）。五檔列附量比（FR-07，≥2 倍標「量能異常」）。
   **策略回測（FR-14，2026-12-18 實作）**：六票趨勢分桶（全部／多頭／盤整／空頭）的前瞻
   horizon 日統計（樣本數、平均報酬、勝率、最差十分位、平均區間內最大回落）；演算法自
   TASK-Schedule `backtest_summary` 複製（§5.7，輸入形態改日 K 列表、對照測試釘住）；
   日 K <105 根如實顯示樣本不足。
4. **警示**：規則管理（價格、漲跌幅、RSI、KD 交叉）；開啟頁面時每 60 秒輪詢，觸發時跳瀏覽器通知。
   **實作註記**：同一規則同日僅首次觸發（去重）；延遲（stale）／待補資料不觸發（價格與漲跌幅皆然）；價格與漲跌幅在
   snapshot 盤中評估、RSI／KD 交叉在 eod 盤後評估。
5. **模型評估**（2026-12-18 上線）：命中率（整體／近 20／近 60）、與「明天同今天方向」「永遠猜上漲」
   兩基準比較、各代號命中率表、每日題材摘要、TASK-Schedule 日報連結（`daily_report` 有值時顯示，
   無值如實標未取得原因）；未達門檻（≥20 個交易日且 ≥ 基準最大值＋5pp）時標「未顯著
   優於基準」，預測只在本頁顯示、不上主畫面（關卡 3）。
5b. **大盤**（2026-12-18 上線，§5.7 引用 TASK-Schedule 解析器）：加權指數（收盤／漲跌／
   成交值＋與個股同一套六票趨勢／MA／MACD／RSI14／量比——常數一致可比較，需 ≥65 日累積）、
   指數日 K 圖（2026-12-18 加入；lightweight-charts candles＋MA20／MA60 疊圖＋成交值直條，
   與個股頁同一套 MA 定義）、籌碼卡（外資／投信買賣超張數、融資融券餘額、外資 TX 淨未平倉口數、
   P/C 比、上市漲跌家數——各子項標實際資料日期）、32 產業類股表（當日漲跌排序＋5／20 日報酬＋
   相對大盤強弱＋成交值佔比＋**龍頭 KD 時機**——龍頭＝各類股市值最大者（月更），KD 需該股
   ≥20 日 HLC 累積，標籤帶低檔／中性／高檔與黃金／死亡交叉，hover 看 K／D 值；歷史不足
   如實顯示 —／待補）。全部最近盤後（eod 步驟 6 更新）。
6. **系統狀態**：最近 Job、成功檔數、price_kind 分布、被擋次數、資料延遲。

**前端穩健性（2026-12-18 加入）**：主要內容區以 `ErrorBoundary`（class component）包住——
分頁渲染錯誤或 React.lazy chunk 載入失敗（部署新版後舊 chunk 消失是常態）顯示「重新載入」
按鈕而非白畫面；標頭與頁籤不包在內，導覽保持可用。API 全回應帶基本安全標頭
（`X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy:
strict-origin-when-cross-origin`、CSP `frame-ancestors 'none'; base-uri 'self';
object-src 'none'`——保守組合，不做 script-src 限制以免弄壞 Google 登入與 Vite 產物）。

瀏覽器通知在任何分頁都會跳出（輪詢在 App 層），但只在頁面開著時有效（背景推播需外部推播服務，不在範圍內），畫面上要說明這點。

---

### 5.7 引用 TASK-Schedule 程式碼的規則

NexTick 與 TASK-Schedule 是兩個獨立專案：各自的 repo、部署、GCP 資源與版本，**沒有執行期相依**。
TASK-Schedule 同樣是 MIT 授權、同一作者，可以引用其程式碼，但一律用「複製」而不是「連結」：

- **不跨 repo import**：不用 git submodule、不把 TASK-Schedule 當 pip 套件安裝、不在部署時抓取它的檔案。
- **複製到 `nextick/vendor/task_schedule/`**：每個檔案開頭註明來源路徑、來源 commit SHA、複製日期與 MIT 授權。
  並在 `nextick/vendor/task_schedule/README.md` 列出清單，複製後可以自由改寫。
- **以測試釘住行為**：複製的指標函式要有固定資料的對照測試，確保和來源版本結果一致；之後若刻意改寫，要更新測試並記入 §13。
- **建議引用清單**（只取需要的部分）：

| 來源（TASK-Schedule） | 引用內容 | 注意 |
| --- | --- | --- |
| `Investigation_Intelligence/indicators.py` | SMA、EMA、MACD、KD、趨勢投票、KD 時機、量比（純函式，台灣券商慣例參數） | 整檔複製，常數不改 |
| `core/data/twse_history.py` | 證交所免金鑰端點與解析方式（大盤、32 類股、龍頭股） | 改寫成 NexTick 的 Adapter，儲存改 Firestore／GCS |
| `core/data/fetchers.py` | 融資融券、三大法人、期貨未平倉、市場廣度 | 不要引用 Yahoo 相關函式 |
| `core/llm.py` | Gemini 呼叫與缺 key 退回樣板的做法 | 只取需要的部分 |
| `Investigation_Intelligence/analysis.py` | `backtest_summary` 自我回測 | 作為模型評估的起點 |
| `CLAUDE.md` | fail-visible 原則、資料源地雷紀錄的寫法 | 參考，不複製 |

---

## 6. 指標與模型

- **引用**（自 TASK-Schedule `Investigation_Intelligence/indicators.py` 複製，§5.7）： `sma`、`ema`、`macd`、`kd`、`analyze`、`trend_at`、`kd_timing`、
  `entry_verdict`、`volume_ratio`（台灣券商慣例參數，勿更改常數）。
- **新增**：RSI(14)；量能異常（某時點累計量 ÷ 過去 20 個交易日同時點平均，≥ 2 倍警示，需累積 20 天後才啟用）；題材強弱。
- **VWAP 第一版不做**：MIS 快照沒有可靠的累計成交金額。
- **模型**：先以 TASK-Schedule 的規則模型（六票趨勢 × KD 時機）當基準模型——**預測寫入提前到階段 2 的 eod_job**
  （使用者 2026-12-18 裁決：預測史自上線日累積，FR-10 評估面板屆時不必空等）；評估面板與 LightGBM
  評估屬階段 3（須確認 Cloud Run Job 記憶體與耗時仍在免費額度）。
- **評估**：walk-forward、禁止使用未來資料；與「明天同今天方向」「永遠猜上漲」兩個基準比較；顯示近 20／60 日命中率。
  實作定義（2026-12-18，`domain/evaluation.py`）：每筆＝「D 盤後預測 D+1 方向」、實際＝下一個官方收盤對 D 收盤
  的方向（漲/跌/平為獨立類別）；**顯著優於基準＝累積 ≥20 個交易日且命中率 ≥ 兩基準最大值＋5 個百分點**（關卡 3 門檻）；
  基準在同一評估集合上計算（公平比較）。視窗與門檻都以交易日計（2026-12-28）：一天約百檔且結果高度相關，以筆數計只要一天就會過門檻。

---

## 7. 免費額度與成本防護

| 服務 | 免費額度（官方頁面，2026-12） | NexTick 用量 |
| --- | --- | --- |
| Cloud Scheduler | 每個帳單帳戶 3 個工作 | 2 個 |
| Cloud Run | 每月 200 萬次請求；CPU／記憶體有免費秒數 | 低 |
| Firestore | 1 GiB、每日讀 5 萬、寫 2 萬（每專案 1 個免費資料庫） | 每日寫 < 100、讀 < 2,000 |
| Cloud Storage | 5 GB，**只限美國 us-east1／us-west1／us-central1** | 日 K JSON，數 MB；bucket 在 asia-east1，不適用免費額度（金額待帳單確認） |
| Artifact Registry | 每個帳單帳戶 0.5 GB | 部署映像；`deploy/image-cleanup.json` 每個映像保留最近 3 版 |

- 部署前：連結帳單帳戶、設定 **1 元預算告警**（寫在 `deploy/budget.md`）。
- Cloud Run 服務最小執行個體數 = 0；Job 不常駐。
- 區域預設 `asia-east1`，上線前到帳單頁確認免費額度適用（待決事項）。

---

## 8. Cloud Scheduler 設定

| 工作 | cron（時區 Asia/Taipei） | 目標 |
| --- | --- | --- |
| `nextick-intraday` | `0,30 9-13 * * 1-5`（09:00 到 13:30，共 10 次） | Cloud Run Job `nextick-snapshot` |
| `nextick-eod` | `30 16 * * 1-5` | Cloud Run Job `nextick-eod` |

國定假日由 Job 自行判斷休市（§4.2），不需維護假日表。

---

## 9. 開發階段與驗收

### 階段 0：準備（已完成大部分）
- [x] 關卡 1：MIS 從 Google 機房 IP 盤中可用
- [x] 觀察清單 101 檔代號核對
- [ ] 建立 GCP 專案、連結帳單、預算告警（需使用者操作）

### 階段 1：MVP（預估 1–2 週）
範圍：MIS Adapter、snapshot_job、Firestore、`/api/latest`、觀察清單頁、總覽熱力圖、系統狀態頁、部署腳本。
驗收：
- 連續 2 個交易日，每日 10 次快照至少 9 次 `status=ok`（`system/runs` 可查；`partial`、`failed`、`blocked`、交易日的 `skipped_closed` 都不算成功）。
- 每輪 ≤ 120 秒（2026-12-18 使用者裁決由 30 秒放寬）；0 次 403/429。
- 第一次驗收（2026-12-16、17）未通過，紀錄見 `docs/HISTORY.md`；修正後重新起算。
- **實機重驗延後（使用者 2026-12-18 裁決）**：先進階段 2 開發（離線測試驗收），實機驗收項目集中後補
  （清單見 `docs/PLAN.md`「延後的實機驗收清單」）。補驗通過前，階段 1 的驗收狀態維持「未通過」。
- 畫面每檔都顯示 `price_kind` 與資料時間；MIS 失敗時顯示「延遲」而非空白或假值。
- 離線測試（以參考實作的 mock 模式為範本）全部通過。
- 帳單頁確認當月費用 0。

### 階段 2：指標與警示（預估 2 週）
範圍：eod_job（官方收盤覆蓋、日 K、代號核對、日線指標＋RSI）、個股頁、警示規則與瀏覽器通知、題材熱力圖完整版。
驗收：
- 指標與 TASK-Schedule 同版本 `indicators.py` 的計算結果一致（以固定資料的對照測試驗證）。
- 盤後代號核對能把失效代號標成 inactive 並在系統頁提示。
- 設定一條價格警示，盤中觸發後 60 秒內收到瀏覽器通知。

### 階段 3：模型與報告（預估 3 週，工時待程式碼熟悉後重估）
範圍：基準模型預測、walk-forward 評估面板、基本面（股利、月營收）、連結 TASK-Schedule 台股日報、Gemini 題材摘要。
**關卡 3**：模型命中率未顯著優於基準時，預測只出現在評估頁，不上主畫面。
2026-12-18 進度：FR-09／10（預測查詢與評估面板，含關卡 3 門檻實作）、FR-12（Gemini／樣板摘要）、
FR-13（上市＋上櫃估值、月營收——EPS／除息日無來源欄，如實不顯示）、FR-11（Drive 日報連結，
2026-12-18 下午使用者提供位置後實作）全數完成，189 離線測試全過；實機驗收項目見 `docs/PLAN.md`。

### 階段 4：優化（持續）
策略回測、效能調校、量能異常（累積 20 天後啟用）。
2026-12-18 進度：FR-07（量能異常標記——基準每日計算一次存 `volume_baselines`，歷史 <20 日
未就緒、單時點 <10 天不出比值）、FR-14（策略回測——vendor 複製 TASK-Schedule
`backtest_summary`＋`/api/securities/{code}/backtest`＋個股頁回測表）、前端 code-splitting
（首屏 bundle 763→581KB，lightweight-charts 173KB 移入個股頁 chunk）、**歷史日 K 回補
`backfill_job`**（手動一次性：上市/上櫃個股月表回補，§4.4／§5.4；部署後在 Cloud Shell
執行一次即可讓回測/趨勢預測即刻有 12 個月歷史，評估命中率仍不事後偽造）、**大盤與籌碼頁**
（eod 步驟 6：加權指數日 K／32 類股／三大法人／融資融券／外資 TX 淨 OI／P/C 比／漲跌家數，
`/api/market`＋前端「大盤」tab；解析器依 §5.7 複製自 TASK-Schedule）已實作。
**收尾輪（branch `phase4/polish`）**：大盤 K 線圖（`?series=1`＋candles／MA20/60／成交值）、
類股龍頭 KD 時機（vendor `leaders_from_openapi`＋`leader_timing`；地圖月更 ≥30 類才採用、
每日 STOCK_DAY_ALL 追加 HLC）、Gemini 摘要納入市場事實（步驟 6 提前、facts 餵 prompt／
樣板）、前端 ErrorBoundary＋API 安全標頭（§5.6）。256 離線測試全過；
FR-07 的量比數值需快照史滿 20 交易日後才有（如實顯示未就緒）；龍頭 KD 需 eod 上線起
累積 ≥20 日 HLC（回補不涵蓋龍頭，如實顯示待補）。

---

## 10. 地雷（2026-12-09 實測與 TASK-Schedule 教訓）

1. **MIS 是網頁內部介面，不是正式 API**：格式可能變動。所有解析集中在 `adapters/mis.py`，要有以真實回應存檔的契約測試；解析失敗時系統頁要亮紅燈。
2. **資料中心 IP 節流**：TASK-Schedule 的 CI 盤中慢 8–10 倍；NexTick 實測盤中慢 20–30 倍。不要縮短間隔或加大並行。
3. **`z` 常為 `-`**：見 §4.3，不可把報價推估價當成交價顯示。
4. **代號異動**：股份轉換（5371→3718）、下市（6806）都發生過；不要寫死名稱，名稱取自 MIS `n`。
5. **GitHub Actions cron 不準時**：不要用來跑盤中任務。
6. **Firestore 免費額度每日於太平洋時間午夜重置**，不是台北午夜。
7. **引用的程式碼不會自動同步**：TASK-Schedule 之後修正的 bug 不會自動進到 NexTick；引用時記下來源 commit，需要時手動比對更新（§5.7）。
8. **Cloud Run Job 連 MIS 比 Cloud Shell 慢很多**：關卡 1（Cloud Shell）每批 2–3 秒；2026-12-16／17 Cloud Run Job 全成功的輪次也要 31–50 秒、每批十幾秒，逼近 15 秒逾時而整批失敗。逾時 30 秒、每輪上限 120 秒；不可用加大並行或換 IP 規避（規則 5）。
9. **抓取失敗不可當休市**：交易日判斷要用全部有回應的資料；零筆資料 = `failed`。舊版只看第一批，誤判休市讓失敗被藏成 ✔。
10. **部署（2026-12-15／16 Cloud Shell 實測）**：新專案的 Compute 預設服務帳戶沒有編輯者角色，需授 `roles/run.builder`（`--source` 建置）與 `roles/datastore.user`（執行期 Firestore）；gcloud 旗標值以 `-` 開頭要寫 `--args=-m,…`；env 值含逗號（多個 email）要用 `^;^` 分隔語法。三者已寫進 `deploy/` 腳本。
11. **`warm()` 不可共用長逾時或靜默失敗，且單批 40 檔在尖峰偏慢（2026-12-23／24 實測）**：`Fetcher.warm()` 原本共用批次 timeout（45 秒）且失敗不重試，12/24 兩輪耗掉 32–45 秒、10:00 輪疑無 cookie 致 6 次全 `RemoteDisconnected`；已改專用短逾時 12 秒＋失敗重試 1 次（403/429 立即停）＋失敗記 `mis_warm`。另 12/24 40 檔批次平均 15.5–26.7 秒（含雙逾時），21 檔批次平均僅 6.1 秒，故雲端 Job 改設 `NEXTICK_MIS_BATCH=20,NEXTICK_MIS_TIMEOUT=30`（仍守 ≤40 檔紅線）。
12. **逐批逾時不等於單輪有上限**：每批 20 檔時共 6 批，每次逾時重試約多 32 秒，三批逾時就可能超過 120 秒；任一輪超過，當天驗收就不通過。因此另設單輪上限 110 秒，把損失限制在該輪（`partial`，每日容許 1 次）。另外 urllib 的 `timeout` 只限單次等待，擋不住緩慢吐資料的回應，所以分段讀取並逐段檢查剩餘時間。
13. **首頁網址會換，尾批不可太小（2026-12-28 盤中實測）**：舊首頁 `index.jsp` 回 404，過去失敗被靜默略過，直到記錄 `mis_warm` 才發現；改用 `stock/index?lang=zhHant`。另每批 20 檔時第 6 批只有 1 檔，慢的輪次會剛好卡在單輪上限而判 `partial`；改每批 21 檔（21×4＋17＝5 批）。觀察清單檔數變動時要重新確認尾批大小（有測試）。
14. **盤後 OpenAPI 的檔案不一定是今天的（2026-12-28 發現）**：`STOCK_DAY_ALL` 與 `tpex_mainboard_quotes` 給的是「最近出版的交易日」，每列有民國日期 `Date`。eod_job 原本不看日期，會把前一交易日的收盤存成今天的官方收盤與日 K，狀態仍是 `ok`。12/28 上午實測上市檔 `Last-Modified` 為當日 05:20（台北）、內容為 12/24。14:40 是否已出版當日檔案待實測；若沒有，需另找當日來源或調整執行時間。修正前（12/21 起）存入的日 K 可能錯位，重跑 `backfill_job` 可用官方月表覆蓋。**2026-12-28 14:42 實測證實**：兩者仍是 12/24（證交所檔案於當日 05:20 更新）；指定日期的網站查詢在 14:53 已有當日資料，故改用後者並於 16:30 執行。

15. **延遲報價整筆都是上一筆的，不只價格（2026-12-28 重現）**：開盤第一輪沿用的是前一天的漲跌幅與全日成交量；原本只有價格警示排除，漲跌幅會誤發警示、量比會算出數十倍。凡是用到 `quotes` 的新功能，都要先看 `price_kind`。
16. **盤後執行 snapshot 會蓋掉官方收盤（2026-12-28 重現）**：部署腳本會試跑一次；已套用當日官方收盤時，snapshot_job 直接回 `skipped_closed`，不抓取也不寫入。
17. **日 K 的 bucket 要明確授權（2026-12-28 發現）**：新專案的預設服務帳戶沒有 Cloud Storage 寫入權限；`deploy_jobs.sh` 只建 bucket、沒有授權，12/22–12/24 的 eod 都在寫第一檔日 K 時以 403 中斷，且沒有寫入 `system_runs`，網頁上看不出來。現由腳本授予該 bucket 的 `roles/storage.objectUser`；寫入失敗改記錯誤、狀態 `partial`。
18. **立刻重試多半落在同一波故障裡（2026-12-28～30 實測）**：三天 30 輪中 7 輪失敗，5 輪是同一批連續兩次逾時（占掉約 62 秒，後面批次沒時間抓），2 輪是 16–20 秒內每批都被斷線。平常每批只要約 5 秒。故改為最後再重試，並在 `tools/diagnose.py` 列出各次請求的順序與耗時。

---

## 11. 待使用者決定（遇到時先問）

1. ~~GCP 專案 ID、區域與預算告警~~（2026-12-16 已定並上線：`nextick-517806`、asia-east1）。
2. ~~允許登入的 Google 帳號 email~~（2026-12-16 已設定）。
3. 各題材目標比重（`config/watchlist.json` 只有核心 80–90%、衛星 10–20% 的總原則）——未決。
4. NexTick 名稱在 GitHub、npm、PyPI 的可用性與商標查核（若要發佈套件才需要）——暫不需要。
5. ~~基準模型預測是否提前到階段 2 eod_job~~（2026-12-18 裁決：提前，見 §6）。
6. ~~**FR-11 日報連結**：TASK-Schedule 台股趨勢日報的輸出位置與存取方式~~
   （2026-12-18 使用者答覆：日報在使用者 Google Drive 的「ScheduleReport」資料夾，
   可走 Google 帳號／雲端 OAuth 串接——採**服務帳戶共用＋impersonation**實作，見 §5.4 步驟 5
   與 README 設定說明；使用者操作：共用資料夾給 SA email、授予 TokenCreator、設環境變數）。

---

## 12. 參考檔案

| 檔案 | 說明 |
| --- | --- |
| `README.md`、`LICENSE` | 專案說明（開發中擴充）、MIT 授權 |
| `CLAUDE.md`、`AGENTS.md` | 給開發 Agent 的工作規則與閱讀順序；AGENTS.md 是統一入口，兩檔對應維護 |
| `docs/PLAN.md` | 開發時程評估與規劃（2026-12-15）；開頭「下一步」為現況與待辦 |
| `docs/HISTORY.md` | 開發歷程、部署與驗收紀錄（只追加） |
| `config/watchlist.json` | 4 分類、15 題材、101 檔，含角色與驅動因子 |
| `reference/probe_gate1.py` | 關卡 1 實測腳本：MIS 擷取、市場別解析、價格規則、盤後清單核對、判定邏輯 |
| `reference/test_probe_gate1.py` | 17 個離線測試，可作為 Adapter 測試範本 |
| `evidence/gate1_results.json` | 關卡 1 五次實測的摘要數據 |
| `reference/README.md`、`Dockerfile`、`deploy_job.sh` | 實測腳本的 Cloud Shell／Cloud Run Job 執行說明（Cloud Shell 已實測；Cloud Run Job 部署腳本未實測） |
| `tools/verify_kit.py` | 檢查開發包的一致性並執行參考測試 |
| SA 文件 | https://claude.ai/artifact/3Vrui7p1s1LMXEFiWNWQqk （背景與決策脈絡；需求已整併進本規格附錄 A、B，不另存離線副本，需要時從 Export 選單匯出） |

---

## 13. 變更紀錄

| 日期 | 版本 | 變更 |
| --- | --- | --- |
| 2026-12-09 | 初版 | 由 SA 文件 v0.3 與關卡 1 實測結果整理；觀察清單 101 檔（5371→3718、移除 6806）；確定為獨立 repo（Galen-Chu/Nextick），引用 TASK-Schedule 程式碼的規則見 §5.7 |
| 2026-12-15 | 文件更新 | 新增 AGENTS.md、docs/PLAN.md（時程規劃）；附錄 A 新增「交付階段」欄並修正 P0 定義（P0 表重要性、不必然在階段 1 交付）；§5.2、§12 配合更新；根目錄舊 watchlist.json 改名 .obsolete 待刪；verify_kit.py 修正 Windows 編碼崩潰並納入新檔檢查。SA 文件經確認不設離線副本（需求已整併進附錄 A、B，本機亦無存檔） |
| 2026-12-18 | 階段 1 首次驗收（未通過） | GCP 上線（`nextick-517806`、asia-east1）；12/16、17 驗收未過（誤判休市 7 次、部分批次失敗、每輪多超過 30 秒）。使用者裁決：`partial` 不算成功、MIS 逾時 15→30 秒、每輪上限 30→120 秒。§4.1、§4.2、§5.4、§9 階段 1 驗收、§10 地雷 8–10 更新；標〔待實作〕者程式尚未修改，任務見 `docs/PLAN.md`，經過見 `docs/HISTORY.md` |
| 2026-12-18 | 驗收修正實作 | 依使用者裁決完成程式修正（branch `fix/phase1-acceptance`）：snapshot_job 抓完全部批次再判交易日、零筆有效資料 → `failed`（§4.2）；新增 `partial` 狀態、結束碼僅 `ok`／`skipped_closed` 為 0（§5.4）；MIS 逾時 30 秒（§4.1）；前端系統頁狀態色（partial→warn、failed→紅）與文案；README 部署後確認表改 `wall_secs` ≤ 120。60 測試全過、verify_kit 全綠；〔待實作〕標記移除。待重新部署（jobs＋服務）與重新驗收 |
| 2026-12-18 | 優化第一輪 | 依 PLAN 優化候選完成 O1/O2/O3/O5/O10（branch `optimize/round-1`）：API 層 securities 名稱快取與 `?runs=`（削減 Firestore 讀取，避免輪詢超過免費額度）、前端非盤中退避與系統分頁輪詢、`tools/acceptance.py` 驗收判定工具、GitHub Actions CI（事後補正：repo 自 690784b 即有 CI，O5 屬等價覆寫，見 HISTORY）、README 備份指令。API 契約向後相容（新增查詢參數）；76 測試全過。候選清單見 `docs/PLAN.md` |
| 2026-12-22 | 階段 1 第二次驗收（未通過）與診斷 | 12/21、12/22 驗收 FAIL（每日 ok 8/10、5/10；403/429 全程 0；12/22 一輪 wall 124.7s 超標）。新增 `tools/diagnose.py`（system_runs 批次錯誤攤開＋類型統計）判定主因＝MIS 單批讀取逾時（10×Timeout＋2×空回應，30 秒讀滿即斷）。處置建議：Cloud Run 環境變數 `NEXTICK_MIS_TIMEOUT` 30→45（單批最壞 45+45＋間隔仍 <120 秒；重試 ≤1 次與批次上限不變）——待使用者執行後再連續 2 交易日重跑 acceptance.py。12/16–18 舊修訂數據僅供參考 |
| 2026-12-18 | 優化第二輪 | 完成 O4/O6/O7/O8/O9（branch `optimize/round-2`）：快照 `expireAt`＋Firestore TTL 一年保留（§5.3 已補，NFR-02）、snapshot/latest 同 batch、google 模式缺 Client ID fail-closed（503）、401 時 One Tap 靜默換發、echarts 按需註冊（bundle -51%）、MIS 契約測試 fixture（地雷 1）。91 測試全過 |
| 2026-12-18 | 階段 2 開工＋驗收延後裁決 | 使用者裁決：實機驗收延後（清單見 `docs/PLAN.md`），先進階段 2 開發（離線測試驗收）；§11 裁決基準模型預測提前到 eod_job（§6 更新）。第一塊（branch `phase2/eod`）：eod_job 骨幹——OpenAPI Adapter×2、官方收盤覆蓋、日 K（GCS/local，冪等）、代號核對（來源失敗不判失效）、`nextick-eod` Job 與 14:40 排程進 deploy 腳本。§5.4 eod_job 步驟 1–2 完成、3–4 標〔待實作〕；105 測試全過。TPEX 價量欄位名以實機首跑為準 |
| 2026-12-18 | 階段 2 第二塊：指標與基準預測 | vendor 複製 TASK-Schedule `indicators.py`（來源 `fd3d233`，§5.7 檔頭註明＋README 清單）；新增 RSI(14)（Wilder）；`daily_indicators()` 寫 `indicators/{date}`、`baseline_predict()`（六票趨勢×KD 時機，<65 日 direction=null 不捏造）寫 `predictions/{date}`；eod_job §5.4 步驟 3–4 全數完成。指標與來源一致性以來源版本輸出釘住的對照測試覆蓋（離線）。125 測試全過 |
| 2026-12-18 | 階段 2 第三塊：警示與個股頁 | 警示系統（FR-08）：8 種規則（價格/漲跌幅盤中、RSI/KD 交叉盤後）、同規則同日去重、stale 不觸發、CRUD API＋事件查詢；前端警示頁（60 秒輪詢＋瀏覽器通知，首載不回放）。個股頁（FR-02/03/06）：30 分圖＝快照顯示價連線（MIS 無真實 30 分 OHLC，詮釋記於 §5.6）、日 K＝官方 candles、五檔最佳買賣、指標讀數；lightweight-charts 4.2.3（Apache-2.0，出處標示）。熱力圖 tooltip 補題材成交量（FR-05 完整版）。§5.5 階段 2 端點全數上線。149 測試全過；FR-06「參數可調」暫以固定讀數呈現，調整 UI 待驗收回饋 |
| 2026-12-18 | 階段 2 邊角＋階段 3 | 邊角：FR-06 完成——個股頁 MA5/20/60 疊圖切換、RSI14/KD 子圖切換（indicators?series=1）。階段 3（branch `phase3/model`）：FR-09/10 預測查詢與評估面板（雙基準比較、近 20/60 命中率、關卡 3 門檻＝樣本 ≥20 且 ≥基準+5pp，§6 已記定義；bars 10 分鐘快取）；FR-12 題材摘要（官方價重算強弱→Gemini REST，缺 key/失敗退確定性樣板，key 只走環境變數）；FR-13 上市估值（BWIBBU_ALL 欄位輪詢待實機；上櫃待補；月營收未含）。FR-11 日報連結待使用者提供輸出位置（§11-6）。173 測試全過 |
| 2026-12-18 | 階段 3 收尾：上櫃估值＋月營收＋日報連結（branch `phase3/fundamentals`） | FR-13 補齊：上櫃估值（TPEX peratio）、月營收（上市 t187ap05_L／上櫃 mopsfin_t187ap05_O，四來源各自 best-effort 合併，單位千元→前端億元）；FR-11 實作（§11-6 使用者答覆 Drive「ScheduleReport」）：Drive API v3 取資料夾最近檔案連結進 `reports/{date}.daily_report`，服務帳戶 impersonation 換 drive.readonly，失敗只記錄。**欄位名以官方 swagger＋單次實測 GET 釘住（§4.4）**，並據此更正兩處：BWIBBU_ALL 實際鍵為 PEratio/DividendYield/PBratio 且無 EPS（原輪詢候選全落空——上市估值本會全空）；TPEX 成交量＝TradingShares（原 TradeVolume 候選不存在——上櫃日 K 量本會全空）。eod 測試加 autouse fixture 杜絕基本面來源的意外連網。189 測試全過 |
| 2026-12-18 | 階段 4 第一輪（branch `phase4/optimize`） | FR-07 量能異常：snapshot_job 計算當時點累計量 ÷ 近 20 交易日同時點平均（`domain/volume.py`；基準每日第一輪計算一次存 `volume_baselines/{date}`，歷史 <20 日存未就緒標記；單時點 <10 天不出比值），報價帶 vol_ratio／vol_spike，觀察清單與個股頁顯示。FR-14 策略回測：vendor 複製 TASK-Schedule `analysis.backtest_summary`（§5.7，輸入改日 K 列表；與來源版本同輸入比對一致後以 PINNED 釘住）＋`/api/securities/{code}/backtest`＋個股頁回測表（分桶統計，樣本不足如實顯示）。效能：前端 React.lazy 分 chunk（首屏 763→581KB，lightweight-charts 173KB 移入個股頁 chunk）。204 測試全過 |
| 2026-12-18 | 歷史日 K 回補（branch `phase4/backfill`） | `backfill_job`（手動一次性）：上市 TWSE `STOCK_DAY`／上櫃 TPEX `tradingStock` 個股月表 → `bars.append_many` 整批 upsert（每檔 1 讀 1 寫）。來源端點與參數逐項實測釘住（§4.4）：TPEX 舊 st41 已 404、新端點**月份由 `date`（西元月首日）控制且 `d` 必須並存**（只給 d 回當月、只給 date 參數錯誤）、上櫃量為張數需 ×1000。禮儀：間隔 ≥1 秒、退避 20 秒重試 ≤2、連續失敗停該來源（TWSE 307 封鎖頁教訓）；當日列不寫入（eod 擁有今天）；市場別缺的代號跳過。誠實邊界：回測/趨勢即刻有史，FR-10 命中率不事後偽造。217 測試全過。（補記：本輪兩個 commit 曾誤落在本地 main，即時以 branch 標記＋reset 復原，main 未受影響、未 push 過錯誤狀態） |
| 2026-12-18 | 大盤與籌碼頁（branch `phase4/market`） | eod_job 步驟 6＝`jobs/market_update.py`（best-effort、間隔 ≥1 秒）：加權指數日 K（MI_5MINS_HIST＋FMTQIK 月表，當月＋缺漏前月）與 32 類股（MI_INDEX IND＋BFIAMU）累積 GCS `market/*.json`；籌碼（T86 回看 ≤5 天／MI_MARGN／TAIFEX TX 淨 OI 與 P/C——日期取自資料列／MI_INDEX ALL 漲跌家數）各子項自帶資料日期。§5.7 vendor 複製 TASK-Schedule `twse_history.py`（解析器＋32 類股常數）與 `chips.py`（五個籌碼解析），fixtures 為 2026-12-18 實擷（PINNED）。API `/api/market`＋前端「大盤」tab（指數＋六票趨勢等指標重用 daily_indicators、籌碼卡、類股表——歷史不足如實 —）。九個端點全部逐項實測釘住（§4.4）。239 測試全過 |
| 2026-12-18 | 階段 4 收尾輪：四項優化（branch `phase4/polish`） | ①大盤 K 線圖：`/api/market?series=1`（`taiex_series`：OHLC＋成交值＋MA20/60 尾端 180 根）＋大盤頁 candles 疊圖（與個股頁同 MA 定義）。②類股龍頭 KD 時機：vendor 複製 `leaders_from_openapi`（twse_history）與 `leader_timing`（analysis.py `_leader_timing` 更名，其餘逐字）；market_update 加 leaders 步驟——`market/leaders.json` 月更（t187ap03_L×STOCK_DAY_ALL 市值最大，**≥30 類才採用、不 fallback 內建名單**）、`market/leader_bars.json` 每日自 STOCK_DAY_ALL 追加（日期取 row 的 Date、冪等、留 130 日；週末跳過）；sectors_panel 每列附 leader.timing。③Gemini 摘要增強：market 步驟提前到 report 之前，facts（大盤漲跌/成交值/廣度/外資投信/TX OI/P/C——只含實得子項）餵 prompt 與樣板（`market_fact_lines`）。④穩健性：前端 ErrorBoundary（lazy chunk 載入失敗→重新載入按鈕）＋API 安全標頭 middleware（nosniff/DENY/Referrer-Policy/CSP frame-ancestors）。t187ap03_L 與 STOCK_DAY_ALL 欄位以實擷釘住（§4.4，fixtures `mkt_t187`/`mkt_stockdayall`）；另修 sectors_panel 單元素值 IndexError 潛在 bug、verify_kit 子程序在 Windows 管線下 cp950 編不了「✗」（補 PYTHONIOENCODING=utf-8）。256 測試全過 |
| 2026-12-25 | 階段 1 第三次驗收（未通過）與穩定性修正 | `NEXTICK_MIS_TIMEOUT=45,BATCH=40` 兩日實測：12/23 10/10 ok（101/101、max 78.1s、0 blocked → 首次單日 PASS），12/24 6/10 ok（max 199.8s、0 blocked → FAIL；批次耗時 40 檔 avg 15.5–26.7s vs 21 檔 6.1s）。修正三項：① `snapshot_job.has_failed_batch()` 僅在批次重試後仍失敗才判 `partial`，不再把第 2 次重試成功（101/101）誤標 `partial`；② `mis.Fetcher.warm()` 改專用短逾時 12 秒（`WARM_TIMEOUT`）＋失敗重試 1 次（間隔 1 秒；403/429 立即拋 `MisBlocked`）＋失敗記 `mis_warm`，避免單次燒掉 45 秒或靜默無 cookie 引發 `RemoteDisconnected`（§4.1、§10 地雷 11）；③ 補齊 `tests/test_api.py` 兩支日期相依測試的 `now_tpe` 釘住。待於 Cloud Shell 重部署 `nextick-snapshot` 並改設 `NEXTICK_MIS_BATCH=20,NEXTICK_MIS_TIMEOUT=30`（仍守 §4.1 紅線）後再連續 2 個交易日重驗（詳見 `docs/HISTORY.md`）。270 測試全過 |
| 2026-12-28 | 三項優化 | ①單輪抓取上限 110 秒（§4.1、§5.4、§10 地雷 12），市場別解析失敗不再被當成查無代號；②echarts 5→6.1（修 GHSA-fgmj-fm8m-jvvx）；③`deploy_jobs.sh` 寫入每批 20 檔、逾時 30 秒，PLAN／README 更新現況。待重新部署與重新驗收 |
| 2026-12-28 | 盤中實測後調整 | MIS 首頁改 `stock/index?lang=zhHant`（舊址 404）；Job 每批 20→21 檔（6 批→5 批）；`deploy_jobs.sh` 盤中不試跑（§4.1、§10 地雷 13） |
| 2026-12-28 | 第一批優化修正 | ①eod_job 核對來源資料日期（§5.4、§10 地雷 14）；②需登入的 API 改在執行緒池執行，日 K 平行讀取；③警示門檻拒絕 nan／inf、代號須在觀察清單內；④30 分 K 成交量每日從 0 起算，延遲報價不計量；⑤警示通知移到 App 層，任何分頁都會跳。295 測試全過 |
| 2026-12-28 | 第二批優化修正 | ①建置與 CI 改用 Node 24；②Python 套件以 `requirements*.lock` 固定版本與雜湊；③前端加入 vitest，CI 另建置部署映像；④讀取失敗顯示原因與重試，請求 60 秒逾時；⑤手機版面（導覽列、數字卡、熱力圖、觀察清單） |
| 2026-12-28 | 第三批優化修正 | ①延遲報價不觸發漲跌幅警示、不計量比與量能基準；②官方收盤已套用時 snapshot 不再覆寫；③模型視窗與門檻改以交易日計（§6）；④部署映像自動清理、兩個 Job 共用映像（§7）；⑤`/api/latest` 加 `late`，盤中快照遲到時畫面說明（`domain/freshness.py`）；⑥§10 地雷 15–16 |
| 2026-12-28 | 當日收盤來源 | 實測 14:42 兩個 OpenAPI 仍是 12/24：每日收盤改用指定日期的 `MI_INDEX`／`dailyQuotes`（§4.4、`adapters/daily_quotes.py`），eod 由 14:40 改為 16:30（§8）；尚未出版不可據此判代號失效；類股空表不再記成非交易日；龍頭 HLC 用同一份當日收盤 |
| 2026-12-28 | 日 K 寫入權限 | `deploy_jobs.sh` 授予執行帳戶該 bucket 的讀寫權限；eod 遇寫入失敗記錯誤並續行；`deploy_service.sh` 拒絕非 email 的允許名單（§10 地雷 17） |
| 2026-12-29 | 回補可續跑 | `backfill_job` 每檔印進度，中斷後重跑略過已補齊的月份（§5.4） |
| 2026-12-30 | 回補最近幾天 | `backfill_job --days N`：逐檔月表在 Cloud Shell 實測每檔 1–2 分鐘，eod 漏跑改用全市場檔補（§5.4） |
| 2026-12-31 | 階段 1 第五次驗收（未通過）與重試時機 | 12/29 8/10、12/30 7/10；失敗批次改為全部抓完後才重試、間隔 ≥45 秒（§4.1、§10 地雷 18） |

---

## 附錄 A：功能需求（取自 SA 文件 v0.3）

優先序 P0＞P1＞P2 表示重要性（沿用 SA 文件 v0.3）；「交付階段」欄為實際排程，依 §9 為準——P0 是 MVP 核心必備，但不必然在階段 1 交付（FR-02／06／08 排在階段 2）。

| 編號 | 模組 | 需求 | 優先 | 交付階段 |
| --- | --- | --- | --- | --- |
| FR-01 | 即時行情 | 盤中每 30 分鐘抓取觀察清單快照，顯示成交價、漲跌幅、累計成交量與資料時間 | P0 | 1 |
| FR-02 | 即時行情 | 個股頁顯示 30 分 K 與日 K，盤中隨快照延伸 | P0 | 2（個股頁） |
| FR-03 | 即時行情 | 顯示五檔買賣（MIS `a`、`b`） | P1 | 2（個股頁） |
| FR-04 | 觀察清單 | 依題材建立、編輯、排序清單，一檔可屬多個題材 | P0 | 1（顯示）；編輯 2+（題材寫入 API 尚未定義，§5.5） |
| FR-05 | 觀察清單 | 題材熱力圖：各題材平均漲跌幅與成交量變化，依 4 分類分區 | P1 | 1（基本）→ 2（完整） |
| FR-06 | 技術指標 | MA、RSI、KD、MACD，參數可調（VWAP 第一版不做） | P0 | 2 |
| FR-07 | 技術指標 | 量能異常：某時點累計量 ÷ 近 20 日同時點平均，≥ 2 倍警示 | P1 | 4（需先累積 20 交易日資料） |
| FR-08 | 警示 | 自訂價格、漲跌幅、指標交叉條件，觸發時以瀏覽器通知與頁面提示 | P0 | 2 |
| FR-09 | 模型 | 顯示盤後模型對次日方向／區間的預測與信心度 | P1 | 3 |
| FR-10 | 模型 | 評估面板：命中率、與基準比較、預測與實際對照圖 | P1 | 3（近 60 日命中率需預測史累積） |
| FR-11 | 報告 | 連結 TASK-Schedule 產出的台股趨勢日報（讀取其輸出位置，兩專案不共用執行環境），可依日期查詢 | P2 | 3 |
| FR-12 | 報告 | 每日盤後自動產生題材摘要（Gemini，缺 key 退回樣板） | P2 | 3 |
| FR-13 | 基本面 | 個股頁顯示月營收、殖利率／本益比／股價淨值比／每股股利（EPS 與除息日無免費來源欄位，如實不顯示） | P1 | 3 |
| FR-14 | 回測 | 指標策略歷史回測 | P2 | 4 |
| FR-15 | 系統 | 資料源狀態、最後更新時間、被擋次數、price_kind 分布 | P0 | 1 |

## 附錄 B：非功能需求

| 編號 | 類別 | 需求 |
| --- | --- | --- |
| NFR-01 | 時效 | 盤中快照間隔 ≤ 30 分鐘；畫面一律標示資料時間與價格類型 |
| NFR-02 | 容量 | 追蹤 101 檔、可擴充至 200 檔；快照保存 1 年、日 K 至少 3 年 |
| NFR-03 | 可用性 | 每日 10 次快照至少成功 9 次；MIS 失敗時沿用上一次快照並標「延遲」，缺值顯示「待補」 |
| NFR-04 | 安全 | 金鑰只放 Secret Manager／環境變數；儀表板需 Google 登入並驗證允許清單 |
| NFR-05 | 合規 | 遵守來源使用條款與請求頻率；僅供個人使用，不對外轉發行情 |
| NFR-06 | 成本 | 每月 0 元，全部在 Google Cloud 免費額度內，設定 1 元預算告警 |
| NFR-07 | 可維護性 | 資料源以 Adapter 介面抽象，未來換付費即時源不動其他模組 |
| NFR-08 | 可觀測性 | 每次 Job 記錄來源、耗時、成功檔數、錯誤、price_kind 分布 |
| NFR-09 | 相容性 | 桌面版 Chrome、Edge、Safari；手機以響應式版面瀏覽 |
