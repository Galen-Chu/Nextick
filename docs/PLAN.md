# NexTick — 開發時程規劃

版本：2026-12-15（評估版），2026-12-28 更新現況

## 現況與下一步（2026-12-28）

- **開發**：階段 1–4 全部完成並合併到 `main`。網站已上線，為階段 4 版本；排程 Job 的部署版本需在 GCP 確認。
- **階段 1 驗收：未通過**（五次）。12/28 8/10、12/29 8/10、12/30 7/10，0 次 403/429；12/31 盤中已部署「最後才重試」，以 1/4、1/5 兩個完整交易日重新判定。
- **盤後**：12/28 起連續 3 個交易日 `ok`；12/17–12/30 的日 K 已補齊（12/31 確認）。
- **階段 2–4 實機驗收：尚無通過紀錄**，項目見下方「延後的實機驗收清單」。
- **2026-12-28 優化**（經過見 `docs/HISTORY.md`）：單輪抓取上限 110 秒、echarts 6.1、部署腳本寫入抓取參數；當日依實測再改為每批 21 檔並更新 MIS 首頁網址。其後完成第一批（盤後日期核對等 5 項）與第二批（Node 24、套件鎖定、前端測試、讀取失敗提示、手機版面）修正，以及第三批（延遲報價誤報、盤後覆寫、模型門檻以交易日計、映像清理、快照遲到提示）。

**下一步（使用者，Cloud Shell）**：

1. `git pull && bash deploy/deploy_jobs.sh nextick-517806`：套用 12/28 盤中實測後的修正（每批 21 檔、新首頁網址）。盤後執行，不必另外執行 `jobs update`。
2. `bash deploy/deploy_service.sh nextick-517806 asia-east1 <允許登入的 email>` 重新部署網站（email 必填；用法見 README）。
3. 部署後連續 2 個完整交易日，執行 `python3 tools/acceptance.py nextick-517806`；未通過時用 `tools/diagnose.py` 看批次錯誤。
4. 階段 1 通過後，依「延後的實機驗收清單」第 4–7 項驗收階段 2–4。

5. **盤後收盤日期**（Spec §10 地雷 14）：已改用當日來源、eod 改 16:30。重新部署 Job 並執行一次 `deploy/scheduler.sh` 套用新時間；隔一個交易日 eod 顯示 `ok` 後，重跑一次 `backfill_job` 修正 12/21 起可能錯位的日 K。

**等資料累積**：量比與龍頭 KD 約需 20 個交易日，模型命中率近 20／60 日同理；沒有數值時如實顯示待補。
**待使用者決定**：各題材目標比重（Spec §11）；日 K bucket 是否搬到美國免費區域（Spec §7，先看帳單金額）。

## 2026-12-18 交接紀錄（階段 2–4 完成項目）

**使用者裁決（2026-12-18）**：暫無時間於 GCP 實機驗收——先開發、離線測試驗收，
實機驗收項目集中後補（清單見下）。FR-11 日報位置已答覆（Google Drive「ScheduleReport」，
走服務帳戶 OAuth），已實作。

**階段 4 第一輪進度**（branch `phase4/optimize`）——**開發完成，數值待資料累積**：
- [x] FR-07 量能異常：報價帶 `vol_ratio`（當時點累計量 ÷ 近 20 交易日同時點平均）與
      `vol_spike`（≥2 倍）；基準每日第一輪計算一次存 `volume_baselines/{date}`（讀取量
      約 210 次/日）；歷史 <20 交易日未就緒、單時點 <10 天不出比值（不捏造）；
      觀察清單（量比 ×n.n＋異常標記）與個股頁五檔列顯示
- [x] FR-14 策略回測：vendor 複製 TASK-Schedule `backtest_summary`（輸入改日 K 列表，
      與來源同輸入比對一致後 PINNED 釘住）＋`/api/securities/{code}/backtest`＋
      個股頁回測表（全部/多頭/盤整/空頭 × 樣本/平均報酬/勝率/最差十分位/區間回落）；
      日 K <105 根如實顯示樣本不足
- [x] 效能：前端 React.lazy 分 chunk——首屏 763→581KB，lightweight-charts 173KB 移入
      個股頁 chunk（按需載入）
- [x] 歷史日 K 回補 `backfill_job`（branch `phase4/backfill`，2026-12-18）：手動一次性，
      上市 TWSE STOCK_DAY／上櫃 TPEX tradingStock 個股月表（端點與參數逐項實測釘住，
      §4.4——TPEX 舊 st41 已 404、新端點 `date` 參數控制月份且 `d` 需並存、上櫃量張數×1000）；
      `bars.append_many` 整批 upsert；禮儀間隔 1 秒／退避重試／連續失敗停來源；當日列不寫入。
      部署後 Cloud Shell 跑一次（指令見 README）→ 回測與趨勢預測即刻有 12 個月歷史
- [x] 大盤與籌碼頁（branch `phase4/market`，2026-12-18）：eod 步驟 6（market_update）——
      加權指數日 K／32 類股累積＋籌碼（三大法人／融資融券／外資 TX 淨 OI／P/C 比／漲跌家數）；
      `/api/market`＋前端「大盤」tab（指標重用 daily_indicators，類股表含 RS20）；
      九個端點逐項實測釘住（§4.4），vendor 複製兩檔（§5.7）
- [x] 收尾輪四項優化（branch `phase4/polish`，2026-12-18，使用者指示「前四項」）：
      ①大盤 K 線圖（`/api/market?series=1`：OHLC＋成交值＋MA20/60 尾端 180 根；大盤頁
      candles 疊圖，與個股頁同 MA 定義）；②類股龍頭 KD 時機（vendor `leaders_from_openapi`
      ＋`leader_timing`；地圖 `market/leaders.json` 月更 ≥30 類才採用、每日 STOCK_DAY_ALL
      追加 HLC 到 `market/leader_bars.json`；sectors_panel 附 leader.timing）；③Gemini 摘要
      納入市場事實（market 步驟提前到 report 前，facts 餵 prompt／樣板）；④前端 ErrorBoundary
      （lazy chunk 失敗→重新載入）＋API 安全標頭（nosniff/DENY/Referrer-Policy/CSP
      frame-ancestors，保守組合不擋 Google 登入）
- [ ] FR-07 量比數值：需快照史滿 20 交易日（自然累積）；FR-10 命中率：預測史自 eod
      上線日累積（回補**不**事後偽造預測——誠實邊界，§5.4）；FR-14 回測數值在回補後即時可用；
      類股 5／20 日報酬與 RS20 需類股史累積（每日一筆，約 1 個月後齊）；**龍頭 KD 時機**需
      leader_bars 自 eod 上線累積 ≥20 日（回補不含龍頭，不足如實顯示待補）；大盤 K 線首跑
      即有當月＋前月，之後逐日累積

**階段 3 進度**——**全部完成（`phase3/model`＋`phase3/fundamentals` 兩分支），待實機驗收**：
- [x] 邊角 FR-06：個股頁指標顯示切換（MA5/20/60 疊日 K、RSI14 與 KD 子圖開關；`?series=1`）
- [x] FR-09/10 預測查詢與評估面板：`/api/predictions/latest`、`/api/evaluation`（雙基準、
      近 20/60 命中率、各代號明細）；前端「模型」頁；關卡 3 門檻（§6：樣本 ≥20 且 ≥基準+5pp）
      未達標時 verdict=insufficient，預測不上主畫面
- [x] FR-12 題材摘要：eod_job 以官方價重算題材強弱 → Gemini REST（缺 key／呼叫失敗退確定性樣板，
      不讓 eod 失敗）；`/api/reports/latest`；模型頁顯示
- [x] FR-13 基本面（**補齊**）：上市估值 BWIBBU_ALL＋上櫃估值 TPEX peratio＋月營收
      （上市 t187ap05_L／上櫃 mopsfin_t187ap05_O，千元→億元顯示＋年增%）；四來源各自
      best-effort；EPS／除息日無來源欄，如實不顯示
- [x] FR-11 日報連結：Drive API v3 取「ScheduleReport」資料夾最近檔案的 webViewLink 進
      `reports/{date}.daily_report`（模型頁顯示；服務帳戶 impersonation，設定見 README）
- [x] 欄位名以官方 swagger＋單次實測 GET 釘住（§4.4），**並更正兩個既有潛在 bug**：
      BWIBBU_ALL 實際鍵 PEratio/DividendYield/PBratio（原候選全落空）；TPEX 成交量＝
      TradingShares（原 TradeVolume 不存在，上櫃日 K 量本會全空）
- [x] 階段 2 全部項目（`phase2/eod`，149→173→189 測試）

**下一步（開發面）**：階段 4 屬「持續優化」——FR-07／FR-14 數值待資料累積後檢視；
剩餘可選項：歷史日 K 回補（加速 FR-10/14 有意義數字）、大盤與籌碼面板（§5.7 建議清單，
屬新功能範圍）——依使用者指示。
**下一步（實機）**：下方清單 7 項（部署含階段 2＋3＋4 全部；Gemini key 與 Drive 設定見 README）。

**延後的實機驗收清單（補驗時按序執行；全部通過前階段 1 不算驗收通過）**：

1. ✅ 2026-12-19 完成：Cloud Shell `git pull` → `deploy_service.sh`（revision `nextick-00003-vds`，線上探針見安全標頭、Client ID 保留）＋`deploy_jobs.sh`（snapshot 試跑成功、`nextick-eod` Job 建立）；`nextick-eod` 排程手動建立（當時 `scheduler.sh` 因 `nextick-intraday` 已存在不可整支重跑；2026-12-20 已改為可重跑），首跑 2026-12-21 14:40。
2. ✅ 2026-12-19 完成：README 部署**步驟 6** `gcloud firestore fields ttls update expireAt --collection-group=slots --enable-ttl`（首次缺 `--enable-ttl` 報錯，更正後重跑；`ttls list` 顯示 `slots/expireAt` `state: ACTIVE`）。
3. 階段 1 重驗收：連續 2 個交易日後 `python3 tools/acceptance.py nextick-517806`（§9 標準：每日 ≥9 ok、≤120 秒、0 次 403/429）。
   - **2026-12-22 第二次驗收 FAIL**（12/21 ok 8/10、12/22 5/10；403/429 全 0）：`tools/diagnose.py` 判定主因＝MIS 單批讀取逾時。處置＝`nextick-snapshot` Job 設 `NEXTICK_MIS_TIMEOUT=45`（見 HISTORY 2026-12-22）。
   - **2026-12-23/24 第三次驗收 FAIL**（12/23 10/10 ok、101/101 全取得、max wall 78.1s、0 blocked → **首次單日 PASS**；12/24 6/10 ok、max wall 199.8s、0 blocked → FAIL；詳見 HISTORY 2026-12-23～24）：發現兩處程式問題並已修正——① `snapshot_job.py` 的 `batch_failed` 誤將「第 1 次逾時但第 2 次重試成功（101/101）」判成 `partial`（改 `has_failed_batch(meta)`）；② `mis.py` 的 `Fetcher.warm()` 共用 45s timeout 且失敗靜默不重試（改專用短逾時 12s＋失敗重試 1 次＋失敗記 `mis_warm`）。另依 12/24 批次大小對照（40 檔 avg 15.5–26.7s vs 21 檔 avg 6.1s），下一步：重新部署（2026-12-28 起 `deploy_jobs.sh` 已內含 `NEXTICK_MIS_BATCH=21,NEXTICK_MIS_TIMEOUT=30`），生效後重新起算連續 2 個交易日再跑 `acceptance.py`。
4. 部署 eod：`deploy_jobs.sh` 已含 `nextick-eod` Job 與 14:40 排程；非交易日首跑回 `skipped_closed` 屬正常；盤後跑一次確認 `official_close` 覆蓋與代號核對。
   接著跑一次**歷史日 K 回補**（README「歷史日 K 回補」段落，約 25 分鐘；完成後再執行
   一次 `nextick-eod` 讓指標/預測以完整歷史重算——個股頁 MA 序列與回測表即刻有 12 個月資料）。
5. One Tap 靜默換發：開頁面逾 1 小時（token 過期）後觀察自動換發。
6. 階段 2＋3＋4 實機項目：警示觸發後 60 秒內收到瀏覽器通知（§9）；個股頁 30 分/日 K、
   指標切換、基本面 chips（估值＋月營收）與回測表（初期如實顯示樣本不足）；eod 後 latest
   覆蓋為 official_close；上櫃日 K 量有值（TradingShares 修正）；設 `NEXTICK_GEMINI_KEY`
   後 eod 摘要為 Gemini 版、無 key 為樣板；設 `NEXTICK_DRIVE_FOLDER_ID`（＋共用資料夾給 SA）
   後模型頁出現日報連結；快照滿 20 交易日後量比出現（未滿前系統紀錄有 volume_baselines
   未就緒標記屬正常）；「大盤」tab 在 eod 首跑後出現指數／籌碼／類股（各子項來源失敗時
   如實待補——T86／TAIFEX 的日期以子項標示為準）；大盤 K 線圖（首跑即有當月＋前月）、
   龍頭欄（地圖首跑即建、KD 標籤待 leader_bars ≥20 日）、回應標頭含 nosniff/DENY。
7. 12 月（與之後每月）帳單確認 0 元；GCS bars 用量對照 §7。

**診斷工具（重新驗收時若再出現 partial，查各批錯誤類型是 Timeout 還是連線重置）**：

```bash
curl -s -H "Authorization: Bearer $(gcloud auth print-access-token)" \
  "https://firestore.googleapis.com/v1/projects/$PROJECT/databases/(default)/documents/system_runs?pageSize=60" \
| jq -r '.documents[].fields | [.run_id.stringValue, .status.stringValue, (.wall_secs.doubleValue // .wall_secs.integerValue // ""),
   ((.batches.arrayValue.values // []) | map(.mapValue.fields | "\(.status.integerValue // "?")/\(.secs.doubleValue // "-")s \(.error.stringValue // "")") | join(" | "))] | @tsv' | sort
```

依據：`NexTick_Spec.md`（SA v0.3 ＋關卡 1 實測的權威版本）、`evidence/gate1_results.json`、
`tools/verify_kit.py` 本機檢查結果。假設：單一開發者＋AI 協作；台股交易日 09:00–13:30 是唯一的盤中驗證窗口。

## 優化候選清單（2026-12-18 評估）

階段 2–4 的功能見 Spec 附錄 A「交付階段」欄，不重複列。以下是全面掃描程式後找到的**額外**候選，依建議優先序。
**2026-12-18 全數完成**：第一輪 O1、O2、O3、O5、O10（branch `optimize/round-1`）；
第二輪 O4、O6、O7、O8、O9（branch `optimize/round-2`，自 round-1 堆疊——merge round-2 即含全部）。
驗證：pytest 91 全過、verify_kit 全綠、前端 build 成功（bundle 1,196→581KB）。

| # | 項目 | 問題與證據 | 作法 | 量級 |
| --- | --- | --- | --- | --- |
| O1 | Firestore 讀取量 | `/api/watchlist` 每分鐘重讀 `securities` 全集合＝101 次文件讀取；頁面全天開著約 17.7 萬讀/日，超過免費額度 5 萬/日（僅盤中 4.5 小時也用掉約 3.3 萬，即額度的 2/3）。`/api/system/status` 的 `list_runs(20)` 每 60 秒再 20 讀 | 服務端 securities 名稱快取（服務 `max-instances=1`，in-memory＋TTL 即可一致）；系統頁 20 筆清單改開啟該分頁時才抓（或加 `?limit=`） | 小；直接守住「每月 0 元」 |
| O2 | 驗收檢查工具 | §9 重驗目前靠人工看網頁彙整 | `tools/acceptance.py`：Cloud Shell 執行，讀 system_runs 自動輸出兩交易日判定表（每日 ok 數、101/101、≤120 秒、403/429） | 小；重驗即用 |
| O3 | 前端非盤中退避 | 收盤後資料不再變，仍每 60 秒打 3 個 API | 13:30 後輪詢間隔拉長（如 5 分鐘），回到盤中恢復；與 O1 相乘 | 小 |
| O4 | 資料保留（NFR-02） | snapshots 無清理機制（約 200KB/日累積）；NFR-02 要求快照保存 1 年 | Firestore 欄位型 TTL（官方：TTL 到期刪除不計費）或 eod_job 每日清理（每日 10 筆刪除遠低於免費額度）；採用前先更新 Spec §5.3 | 中 |
| O5 | CI | ~~repo 無 CI~~ **評估誤判**：690784b（2026-12-15）已有 workflow 且每 push 全綠；O5 實為等價覆寫，已還原名稱與 pip cache 並更正文件 | 保留既有 workflow（pytest＋verify_kit＋npm build） | 小 |
| O6 | 登入體驗與 fail-closed | GSI ID token 1 小時效期，過期後 401 需手動重登；且 `auth_mode=google` 但未設 client ID 時 audience 未驗（`verify_oauth2_token` 傳 None） | 401 時以 `google.accounts.id.prompt()` 靜默換發；後端在 google 模式缺 client ID 直接拒絕啟動/請求 | 小 |
| O7 | 前端 bundle 瘦身 | echarts 全量 import，單 chunk 1.2MB（gzip 396KB） | 改 `echarts/core`＋只註冊 TreemapChart／Tooltip（tree-shaking）或動態 import | 小 |
| O8 | 快照寫入一致性 | `save_snapshot` 與 `save_latest` 分開寫，中斷可能不一致（後果輕：下一輪覆蓋） | Firestore batch 包住兩者 | 小 |
| O9 | MIS 契約測試（地雷 1） | 格式變動是長期維運風險，現有測試用合成 payload | 以關卡 1 實擷的 msgArray 當 fixture，釘住欄位存在性與解析行為 | 小 |
| O10 | 備份 | Firestore 無備份，誤刪無法復原 | README 補每月手動 `gcloud firestore export` 到 GCS（免費額度內） | 小 |

§11 待決事項（非程式）：各題材目標比重、投入模式（全職／兼職）。（FR-11 日報位置已於 2026-12-18 答覆並實作。）

## 總結

- 階段 1–3 純開發量約 **7–8 週（全職）**；兼職（每日 2–3 小時）約 **3–4 個月**。
- Spec 自估（1–2／2／3 週）在全職下合理但偏樂觀，建議各預留 20–50% 緩衝，主要落在首次部署與前端頁面。
- 兩個「資料累積」日曆閘門（見下）比開發工時更決定部分功能的實際可用時間。
- 驗收標準可行性由關卡 1 實測支撐：每輪 8.6–10.5 秒（驗收上限原為 30 秒；Cloud Run 實測較慢，2026-12-18 放寬為 120 秒）、五輪 0 次 403/429、101/101 全解析。

## 各階段估計（全職）

| 階段 | Spec 自估 | 本評估 | 內容與備註 |
| --- | --- | --- | --- |
| 0 收尾 | — | 0.5–1 天 | GCP 專案／帳單／預算告警（使用者操作）；kit 修復已於 2026-12-15 完成（見文末） |
| 1 MVP | 1–2 週 | 約 2 週 | 後端約 4–5 天、前端三頁約 3 天、部署與除錯 1–2 天；驗收需連續 2 個交易日 |
| 2 指標與警示 | 2 週 | 約 2 週 | 引用 indicators.py 需以對照測試釘住行為；盤中通知驗收要挑交易日 |
| 3 模型與報告 | 3 週（Spec 自標待重估） | 3–4 週＋等資料 | 評估面板需預測史累積（見閘門 2） |
| 4 優化 | 持續 | 持續 | 量能異常需 20 交易日累積後啟用 |

## 資料累積閘門

1. **量能異常（FR-07）**：分母需要「近 20 日同時點平均」→ 從 snapshot 上線日起約 **1 個月後**才能啟用。
   MVP 早上線一天，就早一天啟用。
2. **模型評估（FR-10）**：近 20／60 日命中率需要預測史。
   **建議（待使用者確認後併入 §9）**：把基準模型的預測寫入（`predictions/{YYYYMMDD}`）提前到階段 2 的 eod_job，
   階段 3 只做評估面板與 UI，資料屆時已在累積。若照原順序到階段 3 才產預測，評估面板會空轉約一個月。

## 建議日曆（全職，2026-12-16 開工）

| 期間 | 事項 |
| --- | --- |
| 12/16–12/18 | 階段 0 收尾：GCP 三項（使用者）＋建 repo／CI 腳手架 |
| 12/19–12/31 | 階段 1；連續 2 交易日驗收排在 12/29–12/30（1/1 週五休市） |
| 1/4–1/15 | 階段 2；eod_job 上線時納入基準模型預測寫入（上述建議項） |
| 1/18–2/5 | 階段 3；2 月上旬農曆新年休市約一週（依往年慣例），驗收往前排 |
| 3 月底 | 預測史滿 60 交易日，近 60 日命中率才有完整數字 |

兼職情境全長約 3–4 個月，農曆年會落在階段 2–3 之間。休市判斷已內建在 Job（§4.2），不需維護假日表。

## 主要風險（依對排程的影響排序）

1. **投入程度**是最大變數：全職 vs 兼職直接差 1.5–2 倍。
2. **`reference/deploy_job.sh` 未實測**：首次部署可能在 IAM／Artifact Registry 卡關，預留 0.5–1 天。
3. **盤中驗收窗口剛性**：只能在交易日 09:00–13:30 驗證，驗收日要預先排。
4. **階段 3 不確定性**：TASK-Schedule 程式碼熟悉成本、walk-forward 評估邏輯複雜度。
5. MIS 格式變動屬長期維運風險（契約測試已規劃，地雷 1），不影響開發期。

## 開工前待辦

**使用者**：
- [x] GCP 專案 ID、區域（預設 `asia-east1`）、帳單連結與 1 元預算告警（§9 階段 0、§11）——2026-12-16 上線 `nextick-517806`、asia-east1
- [x] 允許登入的 Google 帳號 email（§11）——2026-12-16 已設定
- [ ] 各題材目標比重（§11；目前只有核心 80–90%、衛星 10–20% 的總原則）
- [x] 確認「基準模型預測提前到階段 2 eod_job」建議（上節閘門 2）——2026-12-18 裁決：提前
- [ ] 確認投入模式（全職／兼職），日曆即可定案

**Agent**：
- [x] 建 Galen-Chu/Nextick repo，將本開發包內容移入（含 `AGENTS.md`、`docs/`）——2026-12-15 完成，本機路徑 `D:\Nextick`
- [x] 階段 1 開工（先跑 `tools/verify_kit.py` 全綠）——2026-12-15 後端/前端/部署腳本完成，48 測試通過＋本機真實 MIS 一輪 ok（101/101，last×100＋mid_quote×1）；待 GCP 上線驗收
- [x] 部署腳本實測修正（服務帳戶角色、`--args=`、`^;^` 分隔）並上線——2026-12-16
- [x] 階段 1 驗收修正（交易日判斷、partial/failed、逾時 30 秒）——2026-12-18 完成，已併入 main
- [x] 階段 2（`phase2/eod`）與階段 3（`phase3/model`＋`phase3/fundamentals`）開發——
      2026-12-18 完成，189 測試全過；階段 3 範圍（FR-06/09/10/12/13/11）全數實作
- [x] 階段 4 第一輪（`phase4/optimize`：FR-07 量能異常、FR-14 策略回測、前端切割）——
      2026-12-18 完成，204 測試全過

## 2026-12-15 本次文件異動

- 新增 `AGENTS.md`（Agent 統一入口，與 `CLAUDE.md` 對應維護）與 `docs/PLAN.md`（本檔）。
- SA 文件不設離線副本（使用者裁決）：需求已整併進 Spec 附錄 A、B；本機搜尋確認無存檔
  （needverse／nonlyphony 的 dev-kit 有 SA 匯出檔，NexTick 的 SA 只存在 claude.ai artifact，需要時再從 Export 匯出）。
- `NexTick_Spec.md`：§5.2 目錄樹加入 `docs/`；附錄 A 新增「交付階段」欄並修正 P0 定義說明；§12、§13 更新。
- 根目錄舊 `watchlist.json`（與 `config/watchlist.json` 內容相同的棄用檔）改名為 `watchlist.json.obsolete`，
  待使用者確認後刪除；`tools/verify_kit.py` 判定根目錄不得有 `watchlist.json`。
- `tools/verify_kit.py`：修正 Windows（cp950 等 Big5 地區設定）下 subprocess 子程序輸出解碼崩潰的問題
  （補 `encoding="utf-8"`），並把 `AGENTS.md`、`docs/PLAN.md` 納入必要檔案檢查。
