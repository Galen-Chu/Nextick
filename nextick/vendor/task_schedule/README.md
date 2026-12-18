# vendor/task_schedule——自 TASK-Schedule 複製的程式碼（§5.7）

NexTick 與 [TASK-Schedule](https://github.com/Galen-Chu/TASK-Schedule) 沒有執行期相依；
此目錄的檔案以「複製」方式引用（不跨 repo import、不當套件安裝），複製後可自由改寫，
但改寫要更新對照測試並記入 Spec §13。

| 檔案 | 來源路徑（TASK-Schedule） | 來源 commit | 複製日期 | 授權 | 對照測試 |
| --- | --- | --- | --- | --- | --- |
| `indicators.py` | `Investigation_Intelligence/indicators.py` | `fd3d2335d1961e177bc2e22240bdc028ea5fc3f0` | 2026-12-18 | MIT | `tests/test_vendor_indicators.py`（以來源版本輸出釘住） |
| `backtest.py` | `Investigation_Intelligence/analysis.py` 的 `backtest_summary`（輸入形態改為日 K 列表，演算法不改） | `fd3d2335d1961e177bc2e22240bdc028ea5fc3f0` | 2026-12-18 | MIT | `tests/test_vendor_backtest.py`（與來源版本同輸入比對） |
