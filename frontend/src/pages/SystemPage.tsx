import type { SystemStatus } from '../types';
import { fmtDateTime, kindLabel } from '../format';
import type { PriceKind } from '../types';
import LoadError, { emptyText } from '../components/LoadError';

const statusBadge: Record<string, string> = {
  ok: 'ok', skipped_closed: 'dim', blocked: 'warn', partial: 'warn', failed: 'bad',
};

function kindsText(kinds: Record<string, number> | undefined): string {
  if (!kinds) return '—';
  return Object.entries(kinds).map(([k, n]) => `${kindLabel(k as PriceKind)}×${n}`).join('　');
}

interface Props { status: SystemStatus | null; error: string | null; onRetry: () => void }

export default function SystemPage({ status, error, onRetry }: Props) {
  const state = { error, loading: !status && !error, reload: onRetry };
  const runs = status?.runs ?? [];
  const last = runs[0];
  return (
    <section>
      <LoadError items={[['系統狀態', state]]} />
      <div className="stat-row">
        <div className="stat"><div className="num sm">{last ? last.status : '—'}</div><div>最近一輪狀態</div></div>
        <div className="stat"><div className="num sm">{last?.wall_secs != null ? `${last.wall_secs}s` : '—'}</div><div>一輪耗時（目標 ≤120s）</div></div>
        <div className="stat"><div className="num sm">{last ? `${last.priced ?? 0}/${last.resolved ?? 0}` : '—'}</div><div>有價／解析檔數</div></div>
        <div className="stat"><div className="num sm">{last?.mis_blocked ?? 0}</div><div>MIS 被擋次數</div></div>
        <div className="stat wide">最新快照：{fmtDateTime(status?.latest_generated_at)}（{status?.latest_date ?? '—'} {status?.latest_slot ?? ''}）</div>
      </div>

      <h2 className="section-title">最近執行紀錄（system/runs）</h2>
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>開始時間</th><th>類型</th><th>狀態</th><th>耗時</th><th>檔數</th><th>price_kind 分布</th><th>被擋</th><th>盤中</th></tr>
          </thead>
          <tbody>
            {runs.map((r) => (
              <tr key={r.run_id}>
                <td className="mono">{fmtDateTime(r.started_at)}</td>
                <td>{r.kind}</td>
                <td><span className={`tag ${statusBadge[r.status] ?? 'none'}`}>{r.status}</span></td>
                <td className="mono">{r.wall_secs != null ? `${r.wall_secs}s` : '—'}</td>
                <td className="mono">{r.priced ?? 0}/{r.resolved ?? 0}</td>
                <td className="dim">{kindsText(r.price_kinds)}</td>
                <td className="mono">{r.mis_blocked ?? 0}</td>
                <td>{r.market_open ? '是' : '否'}</td>
              </tr>
            ))}
            {runs.length === 0 && <tr><td colSpan={8} className="empty-row">{emptyText(state, '尚無執行紀錄')}</td></tr>}
          </tbody>
        </table>
      </div>

      <div className="notes">
        <p>· 盤中資料來源：證交所基本市況網站 MIS（唯一來源）。每批最多 40 檔、間隔至少 1 秒、重試 1 次，單輪抓取上限 110 秒（時間用完時剩餘標的顯示「延遲」）；403/429 立即停止該輪並保留上一筆快照（顯示「延遲」）。</p>
        <p>· 狀態：ok 全數取得；partial 部分批次失敗（沿用上一筆、標「延遲」，驗收不算成功）；failed 一筆都沒抓到；blocked 被 403/429；skipped_closed 休市。</p>
        <p>· 排程：Cloud Scheduler 於交易日 09:00–13:30 每 30 分鐘觸發一次（每日 10 次）；16:30 盤後作業（官方收盤覆蓋、日 K、代號核對）。</p>
        <p>· 警示的瀏覽器通知在任何分頁都會跳出，但只在頁面開啟時有效。</p>
        <p>· 指標與模型結果僅供參考，不構成投資建議。</p>
      </div>
    </section>
  );
}
