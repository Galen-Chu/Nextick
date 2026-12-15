# NexTick（次跳）

台股盤中趨勢儀表板：盤中每 30 分鐘抓取觀察清單（4 分類、15 題材、101 檔）快照，計算技術指標與警示，
盤後提供模型預測與評估。全部部署在 Google Cloud 免費額度內。

> 指標與模型結果僅供參考，不構成投資建議。

## 狀態

階段 1（MVP）開發中：後端（MIS Adapter、snapshot job、本地/Firestore 儲存、FastAPI）、
前端（總覽熱力圖、觀察清單、系統狀態）與部署腳本已就緒；待 GCP 專案設定後上線驗收（見 `docs/PLAN.md`）。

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
.venv/Scripts/pip install -r requirements-dev.txt   # Windows；Linux/macOS 為 .venv/bin/pip
.venv/Scripts/python -m pytest                      # 離線測試（不連網、不碰 GCP）
.venv/Scripts/python -m nextick.jobs.snapshot_job   # 跑一輪快照（local 儲存 → data/）
.venv/Scripts/python -m uvicorn nextick.api.app:app --port 8000   # API＋前端（frontend/dist）

cd frontend
npm install && npm run build      # 建置前端；npm run dev 可代理 /api 到 127.0.0.1:8000
```

環境變數：`NEXTICK_STORAGE`（local/firestore）、`NEXTICK_AUTH_MODE`（none/google）、
`NEXTICK_ALLOWED_EMAILS`、`NEXTICK_GCP_PROJECT`、`NEXTICK_DATA_DIR`（預設 `data/`）。

## 部署（Cloud Shell）

```bash
bash deploy/deploy_service.sh <PROJECT_ID> <REGION> <ALLOWED_EMAILS>   # 服務（API＋前端）
bash deploy/deploy_jobs.sh    <PROJECT_ID> <REGION>                    # snapshot Job
bash deploy/scheduler.sh      <PROJECT_ID> <REGION>                    # 每日 10 次排程
```

部署前先完成 [`deploy/budget.md`](deploy/budget.md)（連結帳單、1 元預算告警）。

## 檢查開發包

```bash
python tools/verify_kit.py
```

## 授權

[MIT](LICENSE)
