"""警示規則與判定（FR-08，§5.6 警示頁；事件寫 alert_events/{YYYYMMDD}）。

規則種類（kind）：
- snapshot 盤中評估：`price_above`／`price_below`（顯示價，stale 不觸發——規則 3：
  不用延遲資料誤報）、`change_pct_above`／`change_pct_below`（對昨收，stale 同樣不觸發）
- eod 盤後評估：`rsi_above`／`rsi_below`（RSI14）、`kd_golden`／`kd_dead`（KD 交叉）

同一規則同一天只觸發一次（job 層以事件檔去重），避免 10 個時段重複通知。
"""
from __future__ import annotations

SNAPSHOT_KINDS = ("price_above", "price_below", "change_pct_above", "change_pct_below")
EOD_KINDS = ("rsi_above", "rsi_below", "kd_golden", "kd_dead")
KIND_LABELS = {
    "price_above": "價格 ≥", "price_below": "價格 ≤",
    "change_pct_above": "漲跌幅 ≥%", "change_pct_below": "漲跌幅 ≤%",
    "rsi_above": "RSI ≥", "rsi_below": "RSI ≤",
    "kd_golden": "KD 黃金交叉", "kd_dead": "KD 死亡交叉",
}


def _hit(kind: str, v: float, value: float) -> bool:
    return v >= value if kind.endswith("_above") else v <= value


def evaluate_snapshot_rule(rule: dict, quote: dict) -> bool:
    kind = rule["kind"]
    if kind not in SNAPSHOT_KINDS or not rule.get("active", True):
        return False
    if quote.get("price") is None or quote.get("price_kind") in ("stale", None):
        return False  # 延遲／待補不觸發（規則 3）：漲跌幅也是上一筆的
    if kind.startswith("price"):
        return _hit(kind, quote["price"], float(rule["value"]))
    chg = quote.get("change_pct")
    return chg is not None and _hit(kind, chg, float(rule["value"]))


def evaluate_eod_rule(rule: dict, ind: dict) -> bool:
    """ind 為 daily_indicators() 的輸出（eod 寫入 indicators/{date}）。"""
    kind = rule["kind"]
    if kind not in EOD_KINDS or not rule.get("active", True):
        return False
    if kind.startswith("rsi"):
        rsi = (ind or {}).get("rsi14")
        return rsi is not None and _hit(kind, rsi, float(rule["value"]))
    cross = ((ind or {}).get("kd") or {}).get("cross")
    return cross == kind[len("kd_"):]  # golden / dead


def rule_message(rule: dict, code: str, name: str | None, value) -> str:
    label = KIND_LABELS.get(rule["kind"], rule["kind"])
    if rule["kind"] in ("kd_golden", "kd_dead"):
        return f"{code} {name or ''}：KD {'黃金' if rule['kind'] == 'kd_golden' else '死亡'}交叉（K {value}）"
    return f"{code} {name or ''}：{label} {rule['value']}（目前 {value}）"


def triggered_event(rule: dict, code: str, name: str | None, value,
                    ts: str, slot: str) -> dict:
    return {
        "id": f"{rule['kind']}-{rule['id']}",
        "ts": ts, "slot": slot, "rule_id": rule["id"],
        "code": code, "kind": rule["kind"], "threshold": rule["value"],
        "value": value, "message": rule_message(rule, code, name, value),
    }
