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

interface Props {
  code: string;
  quote: Quote | null;
  onBack: () => void;
}

export default function StockPage({ code, quote, onBack }: Props) {
  const [mode, setMode] = useState<'30m' | '1d'>('30m');
  const [bars, setBars] = useState<BarsResponse | null>(null);
  const [ind, setInd] = useState<IndicatorSnapshot | null>(null);
  const chartRef = useRef<HTMLDivElement>(null);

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
    apiGet<IndicatorSnapshot>(`/api/securities/${code}/indicators`)
      .then(setInd).catch(() => { /* 指標待 eod 累積 */ });
  }, [code]);

  useEffect(() => {
    if (!chartRef.current || !bars) return;
    const el = chartRef.current;
    const chart = createChart(el, {
      height: 320,
      width: el.clientWidth,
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
          time: `${b.date.slice(0, 4)}-${b.date.slice(4, 6)}-${b.date.slice(6, 8)}` as never,
          open: b.open ?? b.close!, high: b.high ?? b.close!,
          low: b.low ?? b.close!, close: b.close!,
        })));
      const vol = chart.addHistogramSeries({ priceScaleId: 'vol', priceFormat: { type: 'volume' } });
      chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
      vol.setData(bars.bars
        .filter((b) => b.volume != null && b.close != null)
        .map((b) => ({
          time: `${b.date.slice(0, 4)}-${b.date.slice(4, 6)}-${b.date.slice(6, 8)}` as never,
          value: b.volume!,
          color: '#b0bec5',
        })));
    }
    const onResize = () => chart.applyOptions({ width: el.clientWidth });
    window.addEventListener('resize', onResize);
    return () => { window.removeEventListener('resize', onResize); chart.remove(); };
  }, [bars]);

  const chg = quote?.change_pct;
  return (
    <section>
      <div className="stock-head">
        <button className="ghost" onClick={onBack}>← 回觀察清單</button>
        <div>
          <b className="mono">{code}</b>　{quote?.name ?? ''}
          {quote?.price != null && (
            <span className="mono">　{fmtPrice(quote.price)}</span>
          )}
          {quote && <PriceKindTag kind={quote.price_kind} />}
          {chg != null && (
            <span className={`mono ${pctClass(chg)}`}>　{fmtPct(chg)}</span>
          )}
        </div>
        <div className="stock-quote dim">
          五檔（最佳）：買 {quote?.bid1 != null ? fmtPrice(quote.bid1) : '—'}
          {'　'}賣 {quote?.ask1 != null ? fmtPrice(quote.ask1) : '—'}
          {'　'}量 {quote?.cum_volume_lots != null ? fmtVolume(quote.cum_volume_lots) : '—'}
        </div>
      </div>

      <div className="toolbar">
        <button className={mode === '30m' ? 'on' : 'ghost'} onClick={() => setMode('30m')}>30 分（快照顯示價）</button>
        <button className={mode === '1d' ? 'on' : 'ghost'} onClick={() => setMode('1d')}>日 K（官方收盤）</button>
      </div>
      <div ref={chartRef} className="chart-box" />
      <p className="dim notes-p">
        30 分圖為每個快照時點的顯示價連線（MIS 無每 30 分真實 OHLC，不畫 K 棒以免誤導）；
        日 K 為盤後官方 OHLCV。圖表：TradingView lightweight-charts。
      </p>

      <h2 className="section-title">日線指標（最近盤後）</h2>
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
    </section>
  );
}
