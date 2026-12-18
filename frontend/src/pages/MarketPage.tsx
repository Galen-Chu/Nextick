import { useEffect, useState } from 'react';
import { apiGet } from '../api';
import { fmtPct, pctClass } from '../format';

interface TaiexPanel {
  date?: string; close?: number; chg_pts?: number | null; chg_pct?: number | null;
  turnover?: number | null; sessions?: number;
  trend?: { key: string; label: string; total: number } | null;
  ma_arrangement?: string; macd_state?: string;
  rsi14?: number | null; vol_ratio?: number | null;
}

interface SectorRow {
  name: string; group: string;
  chg1: number | null; ret5: number | null; ret20: number | null; rs20: number | null;
  turnover: number | null; turnover_share?: number | null; sessions: number;
}

interface ChipsPanel {
  date?: string;
  insti_date?: string; foreign_net_lots?: number; trust_net_lots?: number;
  margin_balance?: number; short_balance?: number;
  futures_date?: string; tx_net_oi?: number; tx_trade_net?: number | null;
  pcr_date?: string; pc_oi?: number; pc_volume?: number | null;
  breadth_date?: string; advance?: number; decline?: number;
}

interface MarketDoc {
  taiex?: TaiexPanel | null;
  sectors?: SectorRow[];
  chips?: ChipsPanel | null;
}

const lots = (v?: number) => (v == null ? '—' : v.toLocaleString('zh-TW'));

export default function MarketPage() {
  const [m, setM] = useState<MarketDoc | null>(null);

  useEffect(() => {
    apiGet<MarketDoc>('/api/market').then(setM).catch(() => { });
  }, []);

  const t = m?.taiex;
  const c = m?.chips;
  const hasChips = !!(c && (c.foreign_net_lots != null || c.margin_balance != null
    || c.tx_net_oi != null || c.advance != null));

  return (
    <section>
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
      {!t && <p className="dim">尚無大盤資料（eod_job 步驟 6 每日更新；首次部署後出現）。</p>}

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
        <p className="dim">尚無籌碼資料（eod_job 步驟 6 每日更新；各子項來源失敗時如實顯示待補）。</p>
      )}

      <h2 className="section-title">類股（32 產業，依當日漲跌）</h2>
      {(m?.sectors?.length ?? 0) > 0 ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>類股</th><th>當日</th><th>5 日</th><th>20 日</th><th>相對大盤 20 日</th><th>成交值（億）</th><th>佔比</th></tr>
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
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="dim">尚無類股資料（eod_job 步驟 6 每日累積；RS 與 5／20 日報酬需歷史）。</p>
      )}
      <div className="notes">
        <p>· 資料為最近盤後（eod_job 更新）；加權指數指標與個股同一套六票趨勢參數，可比較。</p>
        <p>· 類股 5／20 日報酬與相對強弱需累積對應天數的歷史，不足時如實顯示 —；外資／投信買賣超以張呈現（來源為股數）。</p>
      </div>
    </section>
  );
}
