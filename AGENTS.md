# NexTick — 開發 Agent 工作規則（AGENTS.md）

本檔是所有開發 Agent（Claude Code、Codex、Cursor 等）的統一入口，內容與 `CLAUDE.md` 對應維護；
兩者不一致時，以 `NexTick_Spec.md` 為準並回報使用者。規則異動時兩檔同步更新。

## 要做的事

在這個 repo（[Galen-Chu/Nextick](https://github.com/Galen-Chu/Nextick)）做出台股盤中儀表板：
每 30 分鐘抓一次觀察清單快照，計算指標與警示，網頁呈現，全部跑在 Google Cloud 免費額度內（每月 0 元）。

規格：`NexTick_Spec.md`（以下 § 皆指該檔章節）。時程與階段規劃：`docs/PLAN.md`。

NexTick 是**獨立專案**。它參考 [TASK-Schedule](https://github.com/Galen-Chu/TASK-Schedule)，也可以引用其程式碼，
但要照 §5.7 複製進本 repo 的 `nextick/vendor/task_schedule/`，不跨 repo import、不建立執行期相依。

## 開工前

1. 執行 `python3 tools/verify_kit.py`（Windows 用 `python`），必須全部通過。
2. 閱讀順序：`NexTick_Spec.md` → `config/watchlist.json` → `reference/probe_gate1.py`（已實測的資料擷取參考實作）
   → TASK-Schedule 的 `CLAUDE.md`（參考它的 fail-visible 原則與地雷紀錄寫法）→ Spec 附錄 A、B（功能與非功能需求）。
3. **現況與待辦**看 `docs/PLAN.md` 開頭「下一步」；開發歷程與驗收紀錄在 `docs/HISTORY.md`（只追加）。

## 不可違反的規則

1. **每月 0 元**：不得新增付費服務、付費 API 或常駐 VM；新增任何 GCP 資源前先對照 §7 免費額度。
2. **盤中只用證交所 MIS**（`getStockInfo`）。Yahoo 從雲端被擋，不得放進雲端排程路徑。
3. **不捏造數值**：來源失敗時沿用上一筆並標「延遲」，或顯示「待補」。
4. **每檔都帶 `price_kind`**：報價推估價不可當成交價顯示（§4.3）。
5. **不打擾來源**：MIS 每批 ≤ 40 檔、間隔 ≥ 1 秒、重試 ≤ 1 次；收到 403/429 立即停止該輪，不得換 IP 或 User-Agent 規避。
6. **金鑰不進前端、不進版控**：Gemini key 等放 Secret Manager 或 Cloud Run 環境變數（`.gitignore` 已排除 `.env`）。
7. **引用 TASK-Schedule 只能複製**：照 §5.7 註明來源路徑與 commit，並用測試釘住行為。
8. **資料擷取先參考 `reference/probe_gate1.py`**，不要重新發明；其離線測試可作為 Adapter 測試範本。

## 工作方式

- **每個階段做完就停**：跑完 §9 的驗收，把結果回報使用者，確認後才進下一階段。時程與建議日曆見 `docs/PLAN.md`。
- **§11 的待決事項**：遇到時先問使用者，不要自行決定。
- **維護 Spec**：每個階段驗收時，把新的決策、實測數據、地雷補進 `NexTick_Spec.md` 對應章節，
  並在 §13 變更紀錄加一行。Spec 與程式不一致時，先問使用者以哪個為準。
- **README.md**：隨開發補上安裝、執行、部署說明，保持簡短；規格細節留在 Spec。
- **授權**：MIT（`LICENSE`）。新增套件限 MIT、Apache-2.0、BSD 等相容授權；TradingView lightweight-charts 需保留出處標示。
