import { useEffect, useRef } from 'react';
import { ColorType, createChart } from 'lightweight-charts';
import { useApi } from '../useApi';
import LoadError, { emptyText } from '../components/LoadError';
import { fmtPct, pctClass } from '../format';

interface TaiexPanel {
  date?: string; close?: number; chg_pts?: number | null; chg_pct?: number | null;
  turnover?: number | null; sessions?: number;
  trend?: { key: string; label: string; total: number } | null;
  ma_arrangement?: string; macd_state?: string;
  rsi14?: number | null; vol_ratio?: number | null;
}

interface LeaderTiming {
  k?: number; d?: number; zone?: string; zone_label?: string;
  cross?: string | null; date?: string; close?: number;
}

interface SectorRow {
  name: string; group: string;
  chg1: number | null; ret5: number | null; ret20: number | null; rs20: number | null;
  turnover: number | null; turnover_share?: number | null; sessions: number;
  leader?: { code: string; name: string; cap?: number; timing?: LeaderTiming | null };
}

interface ChipsPanel {
  date?: string;
  insti_date?: string; foreign_net_lots?: number; trust_net_lots?: number;
  margin_balance?: number; short_balance?: number;
  futures_date?: string; tx_net_oi?: number; tx_trade_net?: number | null;
  pcr_date?: string; pc_oi?: number; pc_volume?: number | null;
  breadth_date?: string; advance?: number; decline?: number;
}

interface TaiexSeries {
  dates: string[];
  close: (number | null)[];
  ma20: (number | null)[];
  ma60: (number | null)[];
  ohlc: number[][];
  turnover: (number | null)[];
}

interface MarketDoc {
  taiex?: TaiexPanel | null;
  sectors?: SectorRow[];
  chips?: ChipsPanel | null;
  series?: TaiexSeries | null;
}

const MA_COLORS = { ma20: '#ef6c00', ma60: '#6a1b9a' } as const;
const toDateStr = (d: string) => `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6, 8)}`;

const lots = (v?: number) => (v == null ? '—' : v.toLocaleString('zh-TW'));

const CROSS_LABEL: Record<string, string> = { golden: '黃金交叉', dead: '死亡交叉' };

function LeaderCell({ s }: { s: SectorRow }) {
  const lead = s.leader;
  if (!lead) return <span className="dim">—</span>;
  const t = lead.timing;
  return (
    <span>
      {lead.name}
      {t ? (
        <span className={`tag ${t.zone === 'low' ? 'ok' : t.zone === 'high' ? 'bad' : 'dim'}`}
          title={`K ${t.k?.toFixed(1)}／D ${t.d?.toFixed(1)}（${t.date}收 ${t.close}）`}>
          {t.zone_label}
          {t.cross && CROSS_LABEL[t.cross] ? `·${CROSS_LABEL[t.cross]}` : ''}
        </span>
      ) : (
        <span className="tag">KD 待補</span>
      )}
    </span>
  );
}

export default function MarketPage() {
  const market = useApi<MarketDoc>('/api/market?series=1');
  const m = market.data;
  const chartRef = useRef<HTMLDivElement>(null);
  const series = m?.series;

  // 加權指數日 K：K 棒＋MA20／MA60 疊圖＋成交值（億元）直條
  useEffect(() => {
    if (!chartRef.current || !series || series.dates.length === 0) return;
    const el = chartRef.current;
    const chart = createChart(el, {
      height: 320, width: el.clientWidth,
      layout: { background: { type: ColorType.Solid, color: '#ffffff' }, textColor: '#37474f' },
      grid: { vertLines: { color: '#eef1f3' }, horzLines: { color: '#eef1f3' } },
      rightPriceScale: { borderVisible: false },
      timeScale: { borderVisible: false },
      localization: { locale: 'zh-TW' },
    });
    const candles = chart.addCandlestickSeries({
      upColor: '#c62828', downColor: '#2e7d32', borderVisible: false,
      wickUpColor: '#c62828', wickDownColor: '#2e7d32',
    });
    candles.setData(series.dates
      .map((d, i) => ({ time: toDateStr(d) as never, ohlc: series.ohlc[i] }))
      .filter((p) => p.ohlc != null && p.ohlc.every((v) => v != null))
      .map((p) => ({
        time: p.time,
        open: p.ohlc[0], high: p.ohlc[1], low: p.ohlc[2], close: p.ohlc[3],
      })));
    const vol = chart.addHistogramSeries({ priceScaleId: 'vol', priceFormat: { type: 'volume' } });
    chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.8, bottom: 0 } });
    vol.setData(series.dates
      .map((d, i) => ({ time: toDateStr(d) as never, value: series.turnover[i] }))
      .filter((p) => p.value != null)
      .map((p) => ({ ...p, color: '#b0bec5' })));
    for (const key of ['ma20', 'ma60'] as const) {
      const s = chart.addLineSeries({ color: MA_COLORS[key], lineWidth: 1, title: key.toUpperCase() });
      s.setData(series.dates
        .map((d, i) => ({ time: toDateStr(d) as never, value: series[key][i] }))
        .filter((p) => p.value != null));
    }
    const onResize = () => chart.applyOptions({ width: el.clientWidth });
    window.addEventListener('resize', onResize);
    return () => { window.removeEventListener('resize', onResize); chart.remove(); };
  }, [series]);

  const t = m?.taiex;
  const c = m?.chips;
  const hasChips = !!(c && (c.foreign_net_lots != null || c.margin_balance != null
    || c.tx_net_oi != null || c.advance != null));

  return (
    <section>
      <LoadError items={[['大盤資料', market]]} />
      <div className="stat-row">
        <div className="stat">
          <div className={`num sm ${t?.chg_pct != null ? pctClass(t.chg_pct) : ''}`}>
            {t?.close != null ? t.close.toLocaleString('zh-TW', { maximumFractionDigits: 2 }) : '—'}
          </div>
          <div>加權指數{t?.date ? `（${t.date}）` : ''}{t?.chg_pct != null && (
            <span className={pctClass(t.chg_pct)}>　{fmtPct(t.chg_pct)}（{t.chg_pts ?? 0 > 0 ? '+' : ''}{t.chg_pts} 點）</span>
          )}</div>
        </div>
        <div className="stat"><div className="num sm">{t?.turnover ?? '—'}</div><div>成交值（億元）</div></div>
        {t?.trend ? (
          <div className="stat"><div className="num sm">{t.trend.label}</div><div>趨勢（{t.trend.total > 0 ? '+' : ''}{t.trend.total} 票／{t.sessions} 日）</div></div>
        ) : (
          <div className="stat"><div className="num sm">—</div><div>趨勢（需 ≥65 日累積）</div></div>
        )}
        {c?.advance != null && (
          <div className="stat">
            <div className="num sm">{c.advance}<span className="dim">／{c.decline}</span></div>
            <div>上市漲／跌家數{c.breadth_date ? `（${c.breadth_date}）` : ''}</div>
          </div>
        )}
      </div>

      {t && (t.ma_arrangement || t.rsi14 != null) && (
        <div className="chip-row" style={{ margin: '8px 0' }}>
          <span className="chip">均線：{t.ma_arrangement ?? '待補'}</span>
          <span className="chip">MACD：{t.macd_state ?? '待補'}</span>
          <span className="chip">RSI14：{t.rsi14 != null ? t.rsi14.toFixed(1) : '待補'}</span>
          <span className="chip">量比：{t.vol_ratio != null ? t.vol_ratio.toFixed(2) : '待補'}</span>
        </div>
      )}
      {!t && <p className="dim">{emptyText(market, '尚無大盤資料（eod_job 步驟 6 每日更新；首次部署後出現）。')}</p>}

      {series && series.dates.length > 0 ? (
        <>
          <h2 className="section-title">加權指數日 K（近 {series.dates.length} 日）</h2>
          <div ref={chartRef} />
          <p className="dim" style={{ marginTop: 4 }}>
            疊圖：<span style={{ color: MA_COLORS.ma20 }}>■ MA20</span>
            {'　'}<span style={{ color: MA_COLORS.ma60 }}>■ MA60</span>
            {'　'}下方直條為成交值（億元）；MA 定義與個股頁相同。
          </p>
        </>
      ) : t && (
        <p className="dim">指數 K 線圖待 eod_job 累積日 K 後出現。</p>
      )}

      <h2 className="section-title">籌碼（最近盤後）</h2>
      {hasChips ? (
        <div className="stat-row">
          {c?.foreign_net_lots != null && (
            <div className="stat">
              <div className={`num sm ${pctClass(c.foreign_net_lots)}`}>{lots(c.foreign_net_lots)}</div>
              <div>外資買賣超（張）{c.insti_date ? `（${c.insti_date}）` : ''}</div>
            </div>
          )}
          {c?.trust_net_lots != null && (
            <div className="stat">
              <div className={`num sm ${pctClass(c.trust_net_lots)}`}>{lots(c.trust_net_lots)}</div>
              <div>投信買賣超（張）</div>
            </div>
          )}
          {c?.margin_balance != null && (
            <div className="stat"><div className="num sm">{lots(c.margin_balance)}</div><div>融資餘額（張）</div></div>
          )}
          {c?.short_balance != null && (
            <div className="stat"><div className="num sm">{lots(c.short_balance)}</div><div>融券餘額（張）</div></div>
          )}
          {c?.tx_net_oi != null && (
            <div className="stat">
              <div className={`num sm ${pctClass(c.tx_net_oi)}`}>{lots(c.tx_net_oi)}</div>
              <div>外資 TX 淨未平倉（口）{c.futures_date ? `（${c.futures_date}）` : ''}</div>
            </div>
          )}
          {c?.pc_oi != null && (
            <div className="stat"><div className="num sm">{c.pc_oi}%</div><div>P/C 未平倉比{c.pcr_date ? `（${c.pcr_date}）` : ''}</div></div>
          )}
        </div>
      ) : (
        <p className="dim">{emptyText(market, '尚無籌碼資料（eod_job 步驟 6 每日更新；各子項來源失敗時如實顯示待補）。')}</p>
      )}

      <h2 className="section-title">類股（32 產業，依當日漲跌）</h2>
      {(m?.sectors?.length ?? 0) > 0 ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>類股</th><th>當日</th><th>5 日</th><th>20 日</th><th>相對大盤 20 日</th><th>成交值（億）</th><th>佔比</th><th>龍頭（KD 時機）</th></tr>
            </thead>
            <tbody>
              {(m?.sectors ?? []).map((s) => (
                <tr key={s.name}>
                  <td>{s.name}<span className="dim">（{s.group}）</span></td>
                  <td className={`mono ${pctClass(s.chg1)}`}>{fmtPct(s.chg1)}</td>
                  <td className={`mono ${pctClass(s.ret5)}`}>{fmtPct(s.ret5)}</td>
                  <td className={`mono ${pctClass(s.ret20)}`}>{fmtPct(s.ret20)}</td>
                  <td className={`mono ${pctClass(s.rs20)}`}>{fmtPct(s.rs20)}</td>
                  <td className="mono">{s.turnover ?? '—'}</td>
                  <td className="mono dim">{s.turnover_share != null ? `${s.turnover_share}%` : '—'}</td>
                  <td><LeaderCell s={s} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="dim">{emptyText(market, '尚無類股資料（eod_job 步驟 6 每日累積；RS 與 5／20 日報酬需歷史）。')}</p>
      )}
      <div className="notes">
        <p>· 資料為最近盤後（eod_job 更新）；加權指數指標與個股同一套六票趨勢參數，可比較。</p>
        <p>· 類股 5／20 日報酬與相對強弱需累積對應天數的歷史，不足時如實顯示 —；外資／投信買賣超以張呈現（來源為股數）。</p>
        <p>· 龍頭＝各類股市值最大者（每月以 t187ap03_L × 當日收盤重算）；KD 時機需該股 ≥20 日 HLC（eod 上線起累積），滑過標籤可看 K／D 值。</p>
      </div>
    </section>
  );
}
