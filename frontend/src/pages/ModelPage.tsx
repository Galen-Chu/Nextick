import { useApi } from '../useApi';
import LoadError, { emptyText } from '../components/LoadError';
import type { Watchlist } from '../types';
import { fmtDateTime, pctClass } from '../format';

interface CodeEval {
  code: string; n: number; hit_rate: number | null;
  hit_rate_20: number | null; n_20: number;
}

interface Evaluation {
  model: string; n: number; n_days: number;
  hit_rate: number | null; hit_rate_20: number | null; hit_rate_60: number | null;
  baseline_repeat: number | null; baseline_always_up: number | null;
  verdict: string; verdict_label: string;
  codes: CodeEval[];
}

interface ReportDoc {
  date?: string; model?: string; summary?: string; generated_at?: string;
  daily_report?: { name?: string; url?: string; modified?: string };
  empty?: boolean;
}

interface PredictionsDoc {
  date?: string; model?: string; generated_at?: string;
  predictions?: Record<string, { direction?: string | null; trend?: string }>;
  empty?: boolean;
}

function pct(v: number | null | undefined): string {
  return v == null ? '—' : `${(v * 100).toFixed(1)}%`;
}

export default function ModelPage({ watchlist }: { watchlist: Watchlist | null }) {
  const evS = useApi<Evaluation>('/api/evaluation');
  const reportS = useApi<ReportDoc>('/api/reports/latest');
  const predsS = useApi<PredictionsDoc>('/api/predictions/latest');
  const ev = evS.data, report = reportS.data, preds = predsS.data;

  const nameOf = (code: string) => {
    for (const t of watchlist?.themes ?? []) {
      const n = t.names[code];
      if (n) return n;
    }
    return '';
  };
  const latestPreds = Object.entries(preds?.predictions ?? {});
  const upCount = latestPreds.filter(([, p]) => p.direction === 'up').length;
  const downCount = latestPreds.filter(([, p]) => p.direction === 'down').length;

  return (
    <section>
      <LoadError items={[['模型評估', evS], ['題材摘要', reportS], ['最近預測', predsS]]} />
      <div className="stat-row">
        <div className="stat"><div className="num sm">{ev ? pct(ev.hit_rate) : '—'}</div><div>整體命中率（{ev?.n_days ?? 0} 日、{ev?.n ?? 0} 筆）</div></div>
        <div className="stat"><div className="num sm">{ev ? pct(ev.hit_rate_20) : '—'}</div><div>近 20 個交易日</div></div>
        <div className="stat"><div className="num sm">{ev ? pct(ev.hit_rate_60) : '—'}</div><div>近 60 個交易日</div></div>
        <div className="stat"><div className="num sm">{ev ? pct(ev.baseline_repeat) : '—'}</div><div>基準：明天同今天</div></div>
        <div className="stat"><div className="num sm">{ev ? pct(ev.baseline_always_up) : '—'}</div><div>基準：永遠猜漲</div></div>
        <div className="stat wide">
          <span className={`tag ${ev?.verdict === 'above_baseline' ? 'ok' : ev?.verdict === 'below_baseline' ? 'bad' : 'dim'}`}>
            {ev?.verdict_label ?? '—'}
          </span>
          {'　'}顯著優於基準＝累積 ≥20 個交易日且命中率高出兩基準最大值 5 個百分點（關卡 3：未達門檻前預測只顯示在本頁，不上主畫面）。
        </div>
      </div>

      <h2 className="section-title">每日題材摘要（{report?.date ?? '—'}，{report?.model === 'gemini' ? 'Gemini' : report?.model === 'template' ? '樣板' : report?.model ?? ''}）</h2>
      {report?.summary
        ? <p className="report-text">{report.summary}<span className="dim">（{fmtDateTime(report.generated_at ?? '')}）</span></p>
        : <p className="dim">{emptyText(reportS, '尚無摘要（等待 eod_job；Gemini key 未設時以樣板產生）。')}</p>}
      {report && !report.empty && (
        report.daily_report?.url ? (
          <p className="report-text">
            TASK-Schedule 台股日報：
            <a href={report.daily_report.url} target="_blank" rel="noreferrer">
              {report.daily_report.name ?? report.daily_report.url}
            </a>
            <span className="dim">（修改於 {fmtDateTime(report.daily_report.modified ?? '')}）</span>
          </p>
        ) : (
          <p className="dim">TASK-Schedule 日報連結：未取得（eod 未設定 NEXTICK_DRIVE_FOLDER_ID，或該步驟失敗——詳系統紀錄）。</p>
        )
      )}

      <h2 className="section-title">最近一輪預測（{preds?.date ?? '—'}，{preds?.model ?? ''}）</h2>
      {preds?.empty || latestPreds.length === 0 ? (
        <p className="dim">{emptyText(predsS, '尚無預測——趨勢判定需 ≥65 個交易日日 K，上線初期屬預期。')}</p>
      ) : (
        <p className="report-text">
          共 {latestPreds.length} 檔：看漲 {upCount}、看跌 {downCount}、
          盤整 {latestPreds.length - upCount - downCount}（其餘歷史不足為 null）。
        </p>
      )}

      <h2 className="section-title">各代號命中率</h2>
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>代號</th><th>名稱</th><th>樣本</th><th>命中率</th><th>近 20 日</th></tr>
          </thead>
          <tbody>
            {(ev?.codes ?? []).slice().sort((a, b) => (b.hit_rate ?? -1) - (a.hit_rate ?? -1)).map((c) => (
              <tr key={c.code}>
                <td className="mono">{c.code}</td>
                <td>{nameOf(c.code)}</td>
                <td className="mono">{c.n}</td>
                <td className={`mono ${pctClass(c.hit_rate != null ? c.hit_rate * 100 : null)}`}>{pct(c.hit_rate)}</td>
                <td className="mono dim">{pct(c.hit_rate_20)}</td>
              </tr>
            ))}
            {(ev?.codes ?? []).length === 0 && (
              <tr><td colSpan={5} className="empty-row">{emptyText(evS, '尚無可評估樣本（預測與日 K 都在累積中）')}</td></tr>
            )}
          </tbody>
        </table>
      </div>
      <div className="notes">
        <p>· 每筆預測＝「D 日盤後預測 D+1 方向」；實際＝下一個官方收盤對 D 收盤的方向（漲/跌/平各為獨立類別）。</p>
        <p>· 基準模型：六票趨勢 × KD 時機（自 TASK-Schedule 複製的指標，常數不改）。</p>
      </div>
    </section>
  );
}
