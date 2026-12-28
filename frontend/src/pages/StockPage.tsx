import { useCallback, useEffect, useRef, useState } from 'react';
import { ColorType, createChart } from 'lightweight-charts';
import { apiGet } from '../api';
import type { BarsResponse, IndicatorSnapshot, Quote } from '../types';
import { fmtPct, fmtPrice, fmtVolume, pctClass } from '../format';
import PriceKindTag from '../components/PriceKindTag';

/** "20261215T10:30:00+08:00" → unix 秒（lightweight-charts 的 UTCTimestamp）。 */
function toTs(t: string): number {
  const y = t.slice(0, 4), mo = t.slice(4, 6), d = t.slice(6, 8);
  const timePart = t.slice(9); // 10:30:00+08:00
  return Math.floor(new Date(`${y}-${mo}-${d}T${timePart}`).getTime() / 1000);
}

const toDateStr = (d: string) => `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6, 8)}`;

interface SeriesPayload {
  dates: string[];
  close?: (number | null)[];
  ma5?: (number | null)[];
  ma20?: (number | null)[];
  ma60?: (number | null)[];
  rsi14?: (number | null)[];
  k?: (number | null)[];
  d?: (number | null)[];
}

interface BacktestBucket { n: number; mean: number; win: number; p10: number; mdd: number; }
interface BacktestDoc {
  horizon?: number; start?: string; end?: string;
  all?: BacktestBucket; bull?: BacktestBucket | null;
  range?: BacktestBucket | null; bear?: BacktestBucket | null;
  empty?: boolean; reason?: string;
}

interface Fundamentals {
  yield_rate?: number | null; per?: number | null; pbr?: number | null;
  dividend?: number | null; date?: string | null;
  revenue?: number | null; revenue_month?: string | null;
  revenue_yoy_pct?: number | null; revenue_cum_yoy_pct?: number | null;
}

const MA_COLORS = { ma5: '#1565c0', ma20: '#ef6c00', ma60: '#6a1b9a' } as const;

interface Props {
  code: string;
  quote: Quote | null;
  onBack: () => void;
}

export default function StockPage({ code, quote, onBack }: Props) {
  const [mode, setMode] = useState<'30m' | '1d'>('30m');
  const [bars, setBars] = useState<BarsResponse | null>(null);
  const [ind, setInd] = useState<(IndicatorSnapshot & { series?: SeriesPayload }) | null>(null);
  const [fund, setFund] = useState<Fundamentals | null>(null);
  const [bt, setBt] = useState<BacktestDoc | null>(null);
  const [show, setShow] = useState({ ma5: false, ma20: true, ma60: false, rsi: true, kd: false });
  const chartRef = useRef<HTMLDivElement>(null);
  const rsiRef = useRef<HTMLDivElement>(null);
  const kdRef = useRef<HTMLDivElement>(null);

  const loadBars = useCallback(async (m: '30m' | '1d') => {
    try {
      setBars(await apiGet<BarsResponse>(
        `/api/securities/${code}/bars?interval=${m}&days=${m === '30m' ? 5 : 90}`));
    } catch { /* 保留上一筆 */ }
  }, [code]);

  useEffect(() => {
    setBars(null);
    loadBars(mode);
  }, [mode, loadBars]);

  useEffect(() => {
    apiGet<IndicatorSnapshot & { series?: SeriesPayload }>(
      `/api/securities/${code}/indicators?series=1`)
      .then(setInd).catch(() => { /* 指標待 eod 累積 */ });
    apiGet<Fundamentals>(`/api/securities/${code}/fundamentals`)
      .then(setFund).catch(() => { });
    apiGet<BacktestDoc>(`/api/securities/${code}/backtest`)
      .then(setBt).catch(() => { /* 回測待日 K 累積 */ });
  }, [code]);

  const series = ind?.series;
  const maData = (key: 'ma5' | 'ma20' | 'ma60') => (series?.dates ?? [])
    .map((d, i) => ({ time: toDateStr(d) as never, value: series?.[key]?.[i] ?? null }))
    .filter((p) => p.value != null);

  // 主圖（30m 顯示價連線／1d 官方 K 棒＋MA 疊圖）
  useEffect(() => {
    if (!chartRef.current || !bars) return;
    const el = chartRef.current;
    const chart = createChart(el, {
      height: 320, width: el.clientWidth,
      layout: { background: { type: ColorType.Solid, color: '#ffffff' }, textColor: '#37474f' },
      grid: { vertLines: { color: '#eef1f3' }, horzLines: { color: '#eef1f3' } },
      rightPriceScale: { borderVisible: false },
      timeScale: { borderVisible: false },
      localization: { locale: 'zh-TW' },
    });
    if (bars.interval === '30m' && bars.points) {
      const line = chart.addLineSeries({ color: '#263238', lineWidth: 2 });
      line.setData(bars.points.map((p) => ({ time: toTs(p.t) as never, value: p.price })));
      const vol = chart.addHistogramSeries({ priceScaleId: 'vol', priceFormat: { type: 'volume' } });
      chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
      vol.setData(bars.points
        .filter((p) => p.volume != null)
        .map((p) => ({ time: toTs(p.t) as never, value: p.volume!, color: '#b0bec5' })));
    } else if (bars.bars) {
      const candles = chart.addCandlestickSeries({
        upColor: '#c62828', downColor: '#2e7d32', borderVisible: false,
        wickUpColor: '#c62828', wickDownColor: '#2e7d32',
      });
      candles.setData(bars.bars
        .filter((b) => b.close != null)
        .map((b) => ({
          time: toDateStr(b.date) as never,
          open: b.open ?? b.close!, high: b.high ?? b.close!,
          low: b.low ?? b.close!, close: b.close!,
        })));
      const vol = chart.addHistogramSeries({ priceScaleId: 'vol', priceFormat: { type: 'volume' } });
      chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
      vol.setData(bars.bars
        .filter((b) => b.volume != null && b.close != null)
        .map((b) => ({ time: toDateStr(b.date) as never, value: b.volume!, color: '#b0bec5' })));
      // MA 疊圖（FR-06：可切換）
      for (const key of ['ma5', 'ma20', 'ma60'] as const) {
        if (!show[key]) continue;
        const s = chart.addLineSeries({ color: MA_COLORS[key], lineWidth: 1 });
        s.setData(maData(key));
      }
    }
    const onResize = () => chart.applyOptions({ width: el.clientWidth });
    window.addEventListener('resize', onResize);
    return () => { window.removeEventListener('resize', onResize); chart.remove(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bars, show.ma5, show.ma20, show.ma60]);

  // RSI 子圖
  useEffect(() => {
    if (!rsiRef.current || !show.rsi || !series?.rsi14) return;
    const el = rsiRef.current;
    const chart = createChart(el, {
      height: 110, width: el.clientWidth,
      layout: { background: { type: ColorType.Solid, color: '#ffffff' }, textColor: '#78909c' },
      rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.1, bottom: 0.1 } },
      timeScale: { borderVisible: false, visible: false },
    });
    const line = chart.addLineSeries({ color: '#00838f', lineWidth: 1 });
    line.setData(series.dates
      .map((d, i) => ({ time: toDateStr(d) as never, value: series.rsi14![i] }))
      .filter((p) => p.value != null));
    for (const v of [30, 70]) {
      line.createPriceLine({ price: v, color: '#cfd8dc', lineWidth: 1,
        lineStyle: 2, axisLabelVisible: true, title: String(v) });
    }
    const onResize = () => chart.applyOptions({ width: el.clientWidth });
    window.addEventListener('resize', onResize);
    return () => { window.removeEventListener('resize', onResize); chart.remove(); };
  }, [show.rsi, series]);

  // KD 子圖
  useEffect(() => {
    if (!kdRef.current || !show.kd || !series?.k) return;
    const el = kdRef.current;
    const chart = createChart(el, {
      height: 110, width: el.clientWidth,
      layout: { background: { type: ColorType.Solid, color: '#ffffff' }, textColor: '#78909c' },
      rightPriceScale: { borderVisible: false, scaleMargins: { top: 0.1, bottom: 0.1 } },
      timeScale: { borderVisible: false, visible: false },
    });
    chart.addLineSeries({ color: '#1565c0', lineWidth: 1 }).setData(
      series.dates.map((d, i) => ({ time: toDateStr(d) as never, value: series.k![i] }))
        .filter((p) => p.value != null));
    chart.addLineSeries({ color: '#ef6c00', lineWidth: 1 }).setData(
      series.dates.map((d, i) => ({ time: toDateStr(d) as never, value: series.d![i] }))
        .filter((p) => p.value != null));
    const onResize = () => chart.applyOptions({ width: el.clientWidth });
    window.addEventListener('resize', onResize);
    return () => { window.removeEventListener('resize', onResize); chart.remove(); };
  }, [show.kd, series]);

  const chg = quote?.change_pct;
  const toggle = (k: keyof typeof show) => setShow((s) => ({ ...s, [k]: !s[k] }));

  return (
    <section>
      <div className="stock-head">
        <button className="ghost" onClick={onBack}>← 回觀察清單</button>
        <div>
          <b className="mono">{code}</b>　{quote?.name ?? ''}
          {quote?.price != null && (<span className="mono">　{fmtPrice(quote.price)}</span>)}
          {quote && <PriceKindTag kind={quote.price_kind} />}
          {chg != null && (<span className={`mono ${pctClass(chg)}`}>　{fmtPct(chg)}</span>)}
        </div>
        <div className="stock-quote dim">
          五檔（最佳）：買 {quote?.bid1 != null ? fmtPrice(quote.bid1) : '—'}
          {'　'}賣 {quote?.ask1 != null ? fmtPrice(quote.ask1) : '—'}
          {'　'}量 {quote?.cum_volume_lots != null ? fmtVolume(quote.cum_volume_lots) : '—'}
          {quote?.vol_ratio != null && (
            <span className="vol-ratio">　量比 ×{quote.vol_ratio.toFixed(1)}</span>
          )}
          {quote?.vol_spike && <span className="tag bad">量能異常</span>}
        </div>
      </div>

      <div className="toolbar">
        <button className={mode === '30m' ? 'on' : 'ghost'} onClick={() => setMode('30m')}>30 分（快照顯示價）</button>
        <button className={mode === '1d' ? 'on' : 'ghost'} onClick={() => setMode('1d')}>日 K（官方收盤）</button>
        {mode === '1d' && (
          <>
            {(['ma5', 'ma20', 'ma60'] as const).map((k) => (
              <button key={k} className={`chip ${show[k] ? 'chip-on' : ''}`}
                onClick={() => toggle(k)}>{k.toUpperCase()}</button>
            ))}
          </>
        )}
        <button className={`chip ${show.rsi ? 'chip-on' : ''}`} onClick={() => toggle('rsi')}>RSI14</button>
        <button className={`chip ${show.kd ? 'chip-on' : ''}`} onClick={() => toggle('kd')}>KD</button>
      </div>
      <div ref={chartRef} className="chart-box" />
      {show.rsi && <div ref={rsiRef} className="chart-box sub" />}
      {show.kd && <div ref={kdRef} className="chart-box sub" />}
      <p className="dim notes-p">
        30 分圖為每個快照時點的顯示價連線（MIS 無每 30 分真實 OHLC，不畫 K 棒以免誤導）；
        日 K 為盤後官方 OHLCV；MA／RSI／KD 以日 K 計算（台股慣例參數）。
        圖表：TradingView lightweight-charts。
      </p>

      <h2 className="section-title">日線指標（最近盤後{ind?.date ? `，${ind.bar_date ?? ind.date}` : ''}）</h2>
      {!ind || !ind.ready ? (
        <p className="dim">指標待 eod_job 累積日 K 後出現（趨勢判定需 ≥65 個交易日）。</p>
      ) : (
        <div className="chip-row">
          <span className="chip">均線：{ind.ma_arrangement ?? '待補'}</span>
          <span className="chip">MACD：{ind.macd_state ?? '待補'}</span>
          <span className="chip">RSI14：{ind.rsi14 != null ? ind.rsi14.toFixed(1) : '待補'}</span>
          <span className="chip">
            KD：{ind.kd ? `${ind.kd.k.toFixed(1)}/${ind.kd.d.toFixed(1)}（${ind.kd.zone_label}${ind.kd.cross === 'golden' ? '・金叉' : ind.kd.cross === 'dead' ? '・死叉' : ''}）` : '待補'}
          </span>
          <span className="chip">量比：{ind.volume_ratio != null ? ind.volume_ratio.toFixed(2) : '待補'}</span>
          <span className="chip">趨勢：{ind.trend ? `${ind.trend.label}（${ind.trend.total > 0 ? '+' : ''}${ind.trend.total} 票）` : '待補'}</span>
        </div>
      )}

      <h2 className="section-title">基本面（最近盤後{fund?.date ? `，${fund.date}` : ''}）</h2>
      {fund?.yield_rate != null || fund?.per != null || fund?.revenue != null ? (
        <div className="chip-row">
          <span className="chip">殖利率：{fund?.yield_rate != null ? `${fund.yield_rate.toFixed(2)}%` : '—'}</span>
          <span className="chip">本益比：{fund?.per != null ? fund.per.toFixed(2) : '—'}</span>
          <span className="chip">股價淨值比：{fund?.pbr != null ? fund.pbr.toFixed(2) : '—'}</span>
          {fund?.dividend != null && (
            <span className="chip">每股股利：{fund.dividend.toFixed(2)} 元（上櫃來源）</span>
          )}
          {fund?.revenue != null && (
            <span className="chip">
              月營收{fund.revenue_month ? `（${fund.revenue_month}）` : ''}：
              {(fund.revenue / 1e5).toLocaleString('zh-TW', { maximumFractionDigits: 0 })} 億
              {fund.revenue_yoy_pct != null && (
                <span className={pctClass(fund.revenue_yoy_pct)}>
                  （年增 {fund.revenue_yoy_pct >= 0 ? '+' : ''}{fund.revenue_yoy_pct.toFixed(1)}%）
                </span>
              )}
            </span>
          )}
        </div>
      ) : (
        <p className="dim">
          待補（上市估值＝證交所 BWIBBU_ALL、上櫃估值＝櫃買 peratio、月營收＝MOPS t187ap05，
          皆由 eod_job 盤後寫入；當日來源失敗或缺值如實顯示待補）。
        </p>
      )}

      <h2 className="section-title">策略回測（六票趨勢，前瞻 {bt?.horizon ?? 20} 日）</h2>
      {bt?.empty || !bt?.all ? (
        <p className="dim">
          {bt?.reason ?? '日 K 樣本不足（回測需 ≥ 105 個交易日，自 eod_job 上線起累積）。'}
        </p>
      ) : (
        <>
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>進場時趨勢</th><th>樣本</th><th>平均報酬</th><th>勝率</th><th>最差十分位</th><th>平均區間回落</th></tr>
              </thead>
              <tbody>
                {([['all', '全部'], ['bull', '多頭'], ['range', '盤整'], ['bear', '空頭']] as const)
                  .map(([k, label]) => {
                    const b = bt[k];
                    return (
                      <tr key={k}>
                        <td>{label}</td>
                        <td className="mono">{b?.n ?? '—'}</td>
                        <td className={`mono ${b ? pctClass(b.mean) : ''}`}>{b ? `${b.mean >= 0 ? '+' : ''}${b.mean}%` : '—'}</td>
                        <td className="mono">{b ? `${b.win}%` : '—'}</td>
                        <td className={`mono ${b ? pctClass(b.p10) : ''}`}>{b ? `${b.p10}%` : '—'}</td>
                        <td className="mono dim">{b ? `${b.mdd}%` : '—'}</td>
                      </tr>
                    );
                  })}
              </tbody>
            </table>
          </div>
          <p className="dim notes-p">
            樣本區間 {bt.start}～{bt.end}：每個可評估日依當時六票趨勢分桶，統計其後 {bt.horizon} 個交易日的
            報酬與區間內自進場日起的最大回落（僅供參考，不構成投資建議；演算法自 TASK-Schedule 複製）。
          </p>
        </>
      )}
    </section>
  );
}
