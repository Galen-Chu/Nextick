# 複製自 TASK-Schedule（獨立 repo，MIT 授權）：
#   來源路徑：Investigation_Intelligence/indicators.py
#   來源 commit：fd3d2335d1961e177bc2e22240bdc028ea5fc3f0
#   複製日期：2026-12-18（依 NexTick_Spec.md §5.7 整檔複製、常數不改；
#   對照測試 tests/test_vendor_indicators.py 以來源版本輸出釘住行為）
# ------------------------------------------------------------------------
"""Technical indicators + the rule-based trend / entry model (pure functions).

Everything here is deterministic list math — no I/O — so the thresholds the
PDF prints and the ones the model uses are literally the same constants
(the 「表列與模型同檻」 invariant from the Financial report).

Conventions follow the Taiwan broker defaults:

* MA  — simple moving average of the close (MA5/20/60/120/240)
* MACD(12, 26, 9) — DIF = EMA12 − EMA26, DEA (訊號線) = EMA9(DIF),
  OSC (柱狀體) = DIF − DEA; EMAs seeded with the first value
* KD(9, 3, 3) — RSV = (C − L9) / (H9 − L9) × 100,
  K = 2/3·K(prev) + 1/3·RSV, D = 2/3·D(prev) + 1/3·K, both seeded at 50
* 量比 — today's turnover / MA20(turnover)

Trend model (six ±1 votes, total −6…+6):

  1. 收盤 vs MA20          2. MA20 vs MA60         3. MA60 五日斜率
  4. MACD DIF vs 零軸       5. OSC 柱狀體正負       6. 量價配合（5 日漲跌 × 5/20 日均量比）

  total ≥ +3 → 多頭，≤ −3 → 空頭，其餘 → 盤整.

Entry model = trend × KD timing (see ENTRY_MATRIX). KD is an oscillator, so
it only decides *timing* inside a trend, never the trend itself.
"""

TREND_BULL = 3          # total ≥ +3 → 多頭
TREND_BEAR = -3         # total ≤ −3 → 空頭
KD_LOW = 30             # K < 30（或 K<50 的黃金交叉）→ 低檔
KD_HIGH = 80            # K > 80 → 高檔
VOL_CONFIRM = 1.0       # 5 日均量 / 20 日均量 ≥ 1.0 才算「有量」
MA_SLOPE_LAG = 5        # MA60 斜率比較 5 個交易日前
MIN_SESSIONS = 60 + MA_SLOPE_LAG   # 趨勢判定所需最少交易日

TREND_LABELS = {"bull": "多頭", "range": "盤整", "bear": "空頭"}

# (trend, timing) → (light, headline). light ∈ buy / hold / sell.
ENTRY_MATRIX = {
    ("bull", "low"):   ("buy", "適合買進・多頭回檔"),
    ("bull", "mid"):   ("buy", "可分批買進・順勢"),
    ("bull", "high"):  ("hold", "續抱・不追高"),
    ("range", "low"):  ("hold", "區間低檔・小量試單"),
    ("range", "mid"):  ("hold", "觀望・等待方向"),
    ("range", "high"): ("hold", "區間高檔・不追價"),
    ("bear", "low"):   ("hold", "超跌・等待止跌確認"),
    ("bear", "mid"):   ("sell", "不宜買進・空頭趨勢"),
    ("bear", "high"):  ("sell", "不宜買進・反彈減碼"),
}
TIMING_LABELS = {"low": "低檔", "mid": "中性", "high": "高檔"}


# ---- primitive series --------------------------------------------------------
def sma(values, n):
    out, acc, window = [], 0.0, []
    for v in values:
        if v is None:
            out.append(None)
            continue
        window.append(v)
        acc += v
        if len(window) > n:
            acc -= window.pop(0)
        out.append(acc / n if len(window) == n else None)
    return out


def ema(values, n):
    k = 2.0 / (n + 1)
    out, prev = [], None
    for v in values:
        if v is None:
            out.append(prev)
            continue
        prev = v if prev is None else prev + k * (v - prev)
        out.append(prev)
    return out


def macd(closes, fast=12, slow=26, signal=9):
    ef, es = ema(closes, fast), ema(closes, slow)
    dif = [None if a is None or b is None else a - b for a, b in zip(ef, es)]
    dea = ema(dif, signal)
    osc = [None if a is None or b is None else a - b for a, b in zip(dif, dea)]
    return dif, dea, osc


def kd(highs, lows, closes, n=9):
    ks, ds = [], []
    k = d = 50.0
    for i in range(len(closes)):
        lo_w = [x for x in lows[max(0, i - n + 1):i + 1] if x is not None]
        hi_w = [x for x in highs[max(0, i - n + 1):i + 1] if x is not None]
        c = closes[i]
        if i < n - 1 or c is None or not lo_w or not hi_w:
            ks.append(None)
            ds.append(None)
            continue
        lo, hi = min(lo_w), max(hi_w)
        rsv = 50.0 if hi == lo else (c - lo) / (hi - lo) * 100
        k = k * 2 / 3 + rsv / 3
        d = d * 2 / 3 + k / 3
        ks.append(k)
        ds.append(d)
    return ks, ds


def pct_change(values, i, lag):
    if i - lag < 0 or values[i] is None or not values[i - lag]:
        return None
    return (values[i] / values[i - lag] - 1) * 100


def analyze(closes, volumes=None, highs=None, lows=None):
    """All indicator series for one price series (lists aligned to dates)."""
    s = {"close": closes}
    for n in (5, 20, 60, 120, 240):
        s[f"ma{n}"] = sma(closes, n)
    s["dif"], s["dea"], s["osc"] = macd(closes)
    if volumes is not None:
        s["vol"] = volumes
        s["vol_ma5"] = sma(volumes, 5)
        s["vol_ma20"] = sma(volumes, 20)
    if highs is not None and lows is not None:
        s["k"], s["d"] = kd(highs, lows, closes)
    return s


# ---- point-in-time readings ------------------------------------------------------
def _at(series, key, i):
    v = series.get(key)
    return v[i] if v is not None and 0 <= i < len(v) else None


def trend_at(series, i):
    """Six-vote trend breakdown at index ``i``; None when history is too short."""
    c, ma20, ma60 = _at(series, "close", i), _at(series, "ma20", i), _at(series, "ma60", i)
    ma60_prev = _at(series, "ma60", i - MA_SLOPE_LAG)
    dif, osc = _at(series, "dif", i), _at(series, "osc", i)
    if None in (c, ma20, ma60, ma60_prev, dif, osc) or i < MIN_SESSIONS - 1:
        return None

    def vote(cond):
        return 1 if cond else -1

    votes = {
        "price_ma20": vote(c > ma20),
        "ma20_ma60": vote(ma20 > ma60),
        "ma60_slope": vote(ma60 > ma60_prev),
        "macd_zero": vote(dif > 0),
        "macd_osc": vote(osc > 0),
    }
    v5, v20 = _at(series, "vol_ma5", i), _at(series, "vol_ma20", i)
    r5 = pct_change(series["close"], i, 5)
    if v5 is None or not v20 or r5 is None:
        votes["volume"] = 0
        vol_ratio = None
    else:
        vol_ratio = v5 / v20
        votes["volume"] = (0 if vol_ratio < VOL_CONFIRM else (1 if r5 > 0 else -1))
    total = sum(votes.values())
    key = "bull" if total >= TREND_BULL else ("bear" if total <= TREND_BEAR else "range")
    return {"key": key, "label": TREND_LABELS[key], "total": total, "votes": votes,
            "vol_ratio_5_20": vol_ratio}


def kd_timing(series, i):
    """KD timing zone at ``i`` → {k, d, zone, cross} or None."""
    k, d = _at(series, "k", i), _at(series, "d", i)
    if k is None or d is None:
        return None
    kp, dp = _at(series, "k", i - 1), _at(series, "d", i - 1)
    cross = None
    if kp is not None and dp is not None:
        if kp <= dp and k > d:
            cross = "golden"
        elif kp >= dp and k < d:
            cross = "dead"
    if k < KD_LOW or (cross == "golden" and k < 50):
        zone = "low"
    elif k > KD_HIGH:
        zone = "high"
    else:
        zone = "mid"
    return {"k": k, "d": d, "zone": zone, "zone_label": TIMING_LABELS[zone], "cross": cross}


def entry_verdict(trend, timing):
    """(light, headline) from the trend × timing matrix; neutral when unknown."""
    if trend is None:
        return ("neutral", "數據待補")
    zone = timing["zone"] if timing else "mid"
    return ENTRY_MATRIX[(trend["key"], zone)]


def ma_arrangement(series, i):
    c, m5, m20, m60 = (_at(series, k, i) for k in ("close", "ma5", "ma20", "ma60"))
    if None in (c, m5, m20, m60):
        return "待補"
    if m5 > m20 > m60 and c > m20:
        return "多頭排列"
    if m5 < m20 < m60 and c < m20:
        return "空頭排列"
    return "站上月線" if c > m20 else "跌破月線"


def macd_state(series, i):
    dif, osc, osc_p = _at(series, "dif", i), _at(series, "osc", i), _at(series, "osc", i - 1)
    if dif is None or osc is None or osc_p is None:
        return "待補"
    zero = "零軸上" if dif > 0 else "零軸下"
    if osc_p <= 0 < osc:
        return f"{zero}・黃金交叉"
    if osc_p >= 0 > osc:
        return f"{zero}・死亡交叉"
    if osc > 0:
        return f"{zero}・多方{'擴張' if osc >= osc_p else '收斂'}"
    return f"{zero}・空方{'擴張' if osc <= osc_p else '收斂'}"


def volume_ratio(series, i):
    v, v20 = _at(series, "vol", i), _at(series, "vol_ma20", i)
    return v / v20 if v is not None and v20 else None
