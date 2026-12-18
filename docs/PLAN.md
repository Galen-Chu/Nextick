# NexTick — 開發時程規劃

版本：2026-12-15（評估版），2026-12-18 更新現況　狀態：階段 1 已上線；驗收修正已完成（branch `fix/phase1-acceptance`，未 push），待重新部署與重驗（見下方「下一步」）

## 下一步（2026-12-18，交接給下一位 Agent）

**現況**：服務、snapshot Job、排程 `nextick-intraday` 已在 GCP（`nextick-517806`、asia-east1）運作中。
12/16、17 驗收未通過：誤判休市 7 次、部分批次逾時、每輪多超過 30 秒（數據與診斷見 `docs/HISTORY.md`）。
使用者已裁決：`partial` 不算成功、MIS 逾時 30 秒、每輪上限 120 秒。

**修正已完成（2026-12-18，branch `fix/phase1-acceptance`，共 4 個 commit，尚未 push）**：

1. 交易日判斷改用全部批次；零筆有效資料 → `failed`（§4.2）。
2. 新增 `partial`／`failed` 狀態；結束碼僅 `ok`、`skipped_closed` 為 0；前端系統頁狀態色補上
   （`partial`→warn、`failed`→紅）。
3. MIS 逾時 15 → 30 秒（批次 40、間隔 1 秒、重試 1 次不變）。
4. 單元測試：首批失敗→`partial` 非休市、全部失敗→`failed`＋結束碼非 0、零有效資料→`failed`、
   partial 沿用上一筆 stale、逾時參數 30——pytest 60 全過；`verify_kit` 全綠；前端 build 成功。
5. README 部署後確認表：`wall_secs` ≤ 120、預期狀態 `ok`（`partial` 不算成功）。
6. Spec〔待實作〕標記全數移除，§13 已記錄。

**待使用者**：

1. ~~核准 `fix/phase1-acceptance` merge 進 main 並 push。~~（2026-12-18 已核准，merge＋push 完成）
2. Cloud Shell `git pull` 後重跑 `bash deploy/deploy_jobs.sh $PROJECT $REGION`，**並重跑**
   `bash deploy/deploy_service.sh …`（本次有改前端 SystemPage 與樣式，服務需一併重新部署）。
3. 決定重新驗收起算日（建議連續兩個交易日，自部署完成隔日起算）。
4. 12 月月底帳單確認 0 元。

**診斷工具（重新驗收時若再出現 partial，查各批錯誤類型是 Timeout 還是連線重置）**：

```bash
curl -s -H "Authorization: Bearer $(gcloud auth print-access-token)" \
  "https://firestore.googleapis.com/v1/projects/$PROJECT/databases/(default)/documents/system_runs?pageSize=60" \
| jq -r '.documents[].fields | [.run_id.stringValue, .status.stringValue, (.wall_secs.doubleValue // .wall_secs.integerValue // ""),
   ((.batches.arrayValue.values // []) | map(.mapValue.fields | "\(.status.integerValue // "?")/\(.secs.doubleValue // "-")s \(.error.stringValue // "")") | join(" | "))] | @tsv' | sort
```

依據：`NexTick_Spec.md`（SA v0.3 ＋關卡 1 實測的權威版本）、`evidence/gate1_results.json`、
`tools/verify_kit.py` 本機檢查結果。假設：單一開發者＋AI 協作；台股交易日 09:00–13:30 是唯一的盤中驗證窗口。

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
- [ ] 確認「基準模型預測提前到階段 2 eod_job」建議（上節閘門 2）
- [ ] 確認投入模式（全職／兼職），日曆即可定案

**Agent**：
- [x] 建 Galen-Chu/Nextick repo，將本開發包內容移入（含 `AGENTS.md`、`docs/`）——2026-12-15 完成，本機路徑 `D:\Nextick`
- [x] 階段 1 開工（先跑 `tools/verify_kit.py` 全綠）——2026-12-15 後端/前端/部署腳本完成，48 測試通過＋本機真實 MIS 一輪 ok（101/101，last×100＋mid_quote×1）；待 GCP 上線驗收
- [x] 部署腳本實測修正（服務帳戶角色、`--args=`、`^;^` 分隔）並上線——2026-12-16
- [x] 階段 1 驗收修正（交易日判斷、partial/failed、逾時 30 秒）——2026-12-18 完成（branch `fix/phase1-acceptance`，未 push）；待使用者核准、重新部署（jobs＋服務）與重新驗收

## 2026-12-15 本次文件異動

- 新增 `AGENTS.md`（Agent 統一入口，與 `CLAUDE.md` 對應維護）與 `docs/PLAN.md`（本檔）。
- SA 文件不設離線副本（使用者裁決）：需求已整併進 Spec 附錄 A、B；本機搜尋確認無存檔
  （needverse／nonlyphony 的 dev-kit 有 SA 匯出檔，NexTick 的 SA 只存在 claude.ai artifact，需要時再從 Export 匯出）。
- `NexTick_Spec.md`：§5.2 目錄樹加入 `docs/`；附錄 A 新增「交付階段」欄並修正 P0 定義說明；§12、§13 更新。
- 根目錄舊 `watchlist.json`（與 `config/watchlist.json` 內容相同的棄用檔）改名為 `watchlist.json.obsolete`，
  待使用者確認後刪除；`tools/verify_kit.py` 判定根目錄不得有 `watchlist.json`。
- `tools/verify_kit.py`：修正 Windows（cp950 等 Big5 地區設定）下 subprocess 子程序輸出解碼崩潰的問題
  （補 `encoding="utf-8"`），並把 `AGENTS.md`、`docs/PLAN.md` 納入必要檔案檢查。
