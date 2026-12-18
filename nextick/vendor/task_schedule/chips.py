"""自 TASK-Schedule 複製（NexTick Spec §5.7）。

來源：https://github.com/Galen-Chu/TASK-Schedule
commit fd3d233 的 core/data/fetchers.py（2026-12-18 複製）。來源授權 MIT。

複製內容（僅台股籌碼解析，改成吃 payload 的純函式；抓取與重試由
nextick/jobs/market_update.py 以自身禮儀規範組裝）：
- t86_net_shares ← fetch_twse_institutional：三大法人買賣超股數加總（外陸資／投信）。
- margn_totals ← fetch_twse_margin：全市場融資／融券今日餘額加總（張）。
- taifex_tx_oi ← _taifex_tx_oi_from_rows：外資臺股期貨（TX）淨未平倉——
  **Date 欄是資料實際交易日**（API 對無資料日期會靜默回退），日期必取自 row。
- put_call_latest ← _put_call_from_rows：API 忽略日期範圍、回多日降冪，
  取 Date ≤ ymd 的最新一列。
- breadth_from_mi_index ← _breadth_from_mi_index：MI_INDEX type=ALL 的
  「漲跌證券數合計」表 → 上市股票漲／跌家數（值可能帶「(漲停)」後綴，取括號前）。

之後若刻意改寫，更新 tests/test_vendor_market.py 並記入 Spec §13。
"""
from __future__ import annotations

def t86_net_shares(payload):
    """T86（三大法人買賣超日報，selectType=ALL）→ {foreign_net_shares, trust_net_shares}
    （單位：股，全市場加總）。stat 非 OK／缺欄 → None。"""
    if not isinstance(payload, dict) or payload.get("stat") != "OK":
        return None
    fields = payload.get("fields") or []
    rows = payload.get("data") or []
    if not rows:
        return None

    def _col(sub):
        for i, f in enumerate(fields):
            if sub in str(f):
                return i
        return None

    fi, ti = _col("外陸資買賣超"), _col("投信買賣超")
    if fi is None or ti is None:
        return None
    foreign = trust = 0
    for r in rows:
        for idx, acc in ((fi, "foreign"), (ti, "trust")):
            if idx >= len(r):
                continue
            v = str(r[idx]).replace(",", "").replace(" ", "")
            if v and (v.lstrip("-").isdigit()):
                if acc == "foreign":
                    foreign += int(v)
                else:
                    trust += int(v)
    if not (foreign or trust):
        return None
    return {"foreign_net_shares": foreign, "trust_net_shares": trust}


def margn_totals(rows):
    """MI_MARGN（openapi 個股明細列）→ {margin_balance, short_balance}（張）。"""
    if not isinstance(rows, list) or not rows:
        return None
    margin = short = 0
    for r in rows:
        mv = str(r.get("融資今日餘額", "")).replace(",", "")
        sv = str(r.get("融券今日餘額", "")).replace(",", "")
        if mv.isdigit():
            margin += int(mv)
        if sv.isdigit():
            short += int(sv)
    if not margin:
        return None
    return {"margin_balance": margin, "short_balance": short}


def taifex_tx_oi(rows):
    """TAIFEX「三大法人-區分各期貨契約」rows → 外資臺股期貨（TX）淨部位。
    回傳 {"date"(ISO), "net_oi", "trade_net"} 或 None。"""
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        if str(r.get("Item", "")).strip() != "外資及陸資":
            continue
        if str(r.get("ContractCode", "")).strip() != "臺股期貨":
            continue

        def _int(v):
            v = str(v or "").replace(",", "").strip()
            return int(v) if v.lstrip("-").isdigit() else None

        oi = _int(r.get("OpenInterest(Net)"))
        d = str(r.get("Date", ""))
        if oi is None or not d.isdigit():
            return None
        return {"date": f"{d[:4]}-{d[4:6]}-{d[6:8]}",
                "net_oi": oi, "trade_net": _int(r.get("TradingVolume(Net)"))}
    return None


def put_call_latest(rows, ymd):
    """PutCallRatio rows（多日降冪）→ Date ≤ ymd 最新一列 {pc_oi, pc_volume, date}。"""
    best = None
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        d = str(r.get("Date", ""))
        if not d.isdigit() or d > ymd:
            continue
        if best is None or d > best[0]:
            best = (d, r)
    if not best:
        return None

    def _f(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    oi = _f(best[1].get("PutCallOIRatio%"))
    if oi is None:
        return None
    d = best[0]
    return {"pc_oi": oi, "pc_volume": _f(best[1].get("PutCallVolumeRatio%")),
            "date": f"{d[:4]}-{d[4:6]}-{d[6:8]}"}


def breadth_from_mi_index(payload):
    """MI_INDEX type=ALL 的「漲跌證券數合計」表 → {advance, decline}（股票欄）。"""
    tables = payload.get("tables") if isinstance(payload, dict) else None
    for t in tables or []:
        if "漲跌證券數合計" not in str(t.get("title", "")):
            continue
        fields = [str(f) for f in (t.get("fields") or [])]
        if "股票" not in fields:
            break
        ci = fields.index("股票")
        got = {}
        for r in (t.get("data") or t.get("rows") or []):
            kind = str(r[0]) if r else ""
            val = str(r[ci]) if ci < len(r) else ""
            num = val.split("(")[0].replace(",", "").strip()
            if not num.isdigit():
                continue
            if kind.startswith("上漲"):
                got["advance"] = int(num)
            elif kind.startswith("下跌"):
                got["decline"] = int(num)
        if got.get("advance") is not None and got.get("decline") is not None:
            return got
        break
    return None
