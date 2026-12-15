# NexTick 關卡 1 實測：雲端盤中抓得到免費資料嗎？

> 這是 NexTick 關卡 1 實測腳本的使用說明（2026-12-09 已在 Cloud Shell 實測通過）。開發時把 `probe_gate1.py` 當作資料擷取的參考實作；`deploy_job.sh` 尚未實測。

要回答的問題：**從 Google 的雲端主機，盤中每 30 分鐘抓一次觀察清單（101 檔），
免費資料源會不會被節流或封鎖？** 這決定 NexTick 能不能用 0 元架構上線。

腳本只用 Python 標準函式庫，不需安裝任何套件。

## 什麼時候跑

一定要在**盤中（週一到週五 09:00–13:30）**跑，盤前或收盤後只能驗證連線與解析。
建議同一天跑兩次：**09:30 左右**與 **12:30 左右**（避開開盤第一分鐘的尖峰）。

## 做法 A：Cloud Shell（最快、免費、不需開帳單）

Cloud Shell 本身就是 Google 資料中心的主機，結果可以代表 Cloud Run 的 IP 處境。

1. 打開 https://shell.cloud.google.com （用你的 Google 帳號登入即可）
2. 右上角「⋮ → 上傳」，上傳 `probe_gate1.py`
3. 執行：
   ```bash
   python3 probe_gate1.py
   ```
4. 把最後的 `GATE1_REPORT {...}` 那一行（或 `gate1_reports/` 裡的 JSON 檔）貼回給 Claude

想一次測三輪（每 30 分鐘一輪）：`python3 probe_gate1.py --rounds 3 --interval 30`
（Cloud Shell 閒置太久會斷線，長時間測試建議用做法 B）

## 做法 B：Cloud Run Job（與正式環境完全相同）

需要一個已連結帳單帳戶的 GCP 專案（免費額度也要求連結帳單）。先在
「帳單 → 預算與快訊」設定 1 元預算告警。

```bash
# 在 Cloud Shell，把 probe_gate1.py、Dockerfile、deploy_job.sh 放同一個資料夾
bash deploy_job.sh <你的專案 ID>           # 預設區域 asia-east1（台灣）
```

腳本會部署 Job、執行一次、印出 `GATE1_REPORT` 那一行。測完記得刪除 Job（腳本最後有指令）。

## 做法 C（選做）：自己電腦跑一次當對照組

```bash
python3 probe_gate1.py
```
家用網路的結果若明顯比雲端好，就證實來源有針對資料中心 IP 節流。

## 怎麼看結果

| 判定 | 意思 | 下一步 |
| --- | --- | --- |
| PASS | 覆蓋率 ≥ 95%、MIS ≥ 90%、一輪 ≤ 120 秒、資料落後 ≤ 5 分鐘、沒被擋 | 關卡 1 通過，照 SA 文件開發 |
| WARN | 能用但有隱憂（例如 Yahoo 備援被擋、MIS 不夠靠備援補；或非盤中時段） | 看 `warns` 欄位，盤中再跑確認 |
| FAIL | 證交所 MIS 回 403/429、覆蓋率不足、或太慢 | 改走退路：本機排程抓取後上傳，或調整批次大小重測 |

盤前／收盤後沒有當日成交時，價格以昨收代替並標成 `prev_close`；盤中不會這樣做。
Yahoo 連續 3 次被擋就停止備援，不會持續打擾來源。

報告也會列出 `unresolved_codes`：兩種市場別都查不到的代號（多半是興櫃或代號有誤），
可直接拿來修正 SA 文件的觀察清單。

## 參數

| 參數 | 預設 | 說明 |
| --- | --- | --- |
| `--rounds` | 1 | 輪數 |
| `--interval` | 30 | 每輪間隔（分鐘） |
| `--batch` | 40 | 每次請求的標的數 |
| `--pause` | 1.0 | 請求間隔秒數，避免打擾來源 |
| `--retries` | 1 | 批次失敗重試次數 |
| `--mock` | 關 | 不連網，用模擬資料檢查腳本本身 |

離線測試：`python3 -m unittest test_probe_gate1 -v`
