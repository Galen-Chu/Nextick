import { useCallback, useEffect, useRef, useState } from 'react';
import { apiGet, apiSend } from '../api';
import type { AlertEvent, AlertRule, Watchlist } from '../types';
import { fmtDateTime } from '../format';

/** 與後端 domain/alerts.KIND_LABELS 對應。 */
const KIND_OPTIONS: { kind: string; label: string; hint: string }[] = [
  { kind: 'price_above', label: '價格 ≥', hint: '顯示價（延遲資料不觸發）' },
  { kind: 'price_below', label: '價格 ≤', hint: '顯示價（延遲資料不觸發）' },
  { kind: 'change_pct_above', label: '漲跌幅 ≥ %', hint: '對昨收' },
  { kind: 'change_pct_below', label: '漲跌幅 ≤ %', hint: '對昨收' },
  { kind: 'rsi_above', label: 'RSI ≥', hint: '每日盤後評估' },
  { kind: 'rsi_below', label: 'RSI ≤', hint: '每日盤後評估' },
  { kind: 'kd_golden', label: 'KD 黃金交叉', hint: '每日盤後評估；值忽略' },
  { kind: 'kd_dead', label: 'KD 死亡交叉', hint: '每日盤後評估；值忽略' },
];
const POLL_MS = 60_000;

export default function AlertsPage({ watchlist }: { watchlist: Watchlist | null }) {
  const [rules, setRules] = useState<AlertRule[]>([]);
  const [events, setEvents] = useState<AlertEvent[]>([]);
  const [code, setCode] = useState(watchlist?.themes[0]?.codes[0] ?? '2330');
  const [kind, setKind] = useState('price_above');
  const [value, setValue] = useState('');
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [permission, setPermission] = useState<string>(
    typeof Notification !== 'undefined' ? Notification.permission : 'unsupported');
  const lastTsRef = useRef<string | null>(null);

  const loadRules = useCallback(async () => {
    try { setRules((await apiGet<{ rules: AlertRule[] }>('/api/alerts/rules')).rules); }
    catch { /* 保留上一筆 */ }
  }, []);

  const pollEvents = useCallback(async (notify: boolean) => {
    try {
      const data = await apiGet<{ events: AlertEvent[] }>('/api/alerts/events');
      if (!notify) {  // 首次載入：只記基準，不回放歷史通知
        lastTsRef.current = data.events[0]?.ts ?? '';
        setEvents(data.events);
        return;
      }
      const fresh = data.events.filter((e) => !lastTsRef.current || e.ts > lastTsRef.current);
      if (fresh.length) {
        lastTsRef.current = fresh[0].ts;
        setEvents(data.events);
        if (typeof Notification !== 'undefined' && Notification.permission === 'granted') {
          for (const e of fresh.slice(0, 3)) {
            new Notification('NexTick 警示', { body: e.message, tag: e.id });
          }
        }
      }
    } catch { /* 保留上一筆 */ }
  }, []);

  useEffect(() => {
    loadRules();
    pollEvents(false);
    const timer = window.setInterval(() => pollEvents(true), POLL_MS);  // 頁面開著才輪詢（§5.6）
    return () => window.clearInterval(timer);
  }, [loadRules, pollEvents]);

  const create = async () => {
    setError('');
    const v = kind.startsWith('kd_') ? 0 : Number(value);
    if (!kind.startsWith('kd_') && (value === '' || Number.isNaN(v))) {
      setError('請輸入數字門檻'); return;
    }
    try {
      await apiSend('/api/alerts/rules', 'POST', { code, kind, value: v, note });
      setValue(''); setNote('');
      await loadRules();
    } catch (e) {
      setError(String(e));
    }
  };

  const toggle = async (r: AlertRule) => {
    await apiSend(`/api/alerts/rules/${r.id}`, 'PUT', { active: !r.active }).catch(() => { });
    await loadRules();
  };

  const remove = async (r: AlertRule) => {
    await apiSend(`/api/alerts/rules/${r.id}`, 'DELETE').catch(() => { });
    await loadRules();
  };

  const askPermission = async () => {
    if (typeof Notification === 'undefined') return;
    setPermission(await Notification.requestPermission());
  };

  const nameOf = (c: string) =>
    watchlist?.themes.flatMap((t) => t.codes).includes(c) ? c : c;

  return (
    <section>
      <div className="stat-row">
        <div className="stat"><div className="num sm">{rules.filter((r) => r.active).length}/{rules.length}</div><div>啟用中規則</div></div>
        <div className="stat"><div className="num sm">{events.length}</div><div>近 3 日事件</div></div>
        <div className="stat wide">
          {permission === 'granted'
            ? '瀏覽器通知已授權（通知只在頁面開著時有效）'
            : <button className="ghost" onClick={askPermission}>允許瀏覽器通知（通知只在頁面開著時有效）</button>}
        </div>
      </div>

      <h2 className="section-title">新增規則</h2>
      <div className="toolbar">
        <select value={code} onChange={(e) => setCode(e.target.value)}>
          {(watchlist?.themes.flatMap((t) => t.codes.map((c) => ({ c, n: t.names[c] }))) ?? [])
            .map(({ c, n }) => <option key={c} value={c}>{c} {n ?? ''}</option>)}
        </select>
        <select value={kind} onChange={(e) => setKind(e.target.value)}>
          {KIND_OPTIONS.map((o) => <option key={o.kind} value={o.kind}>{o.label}</option>)}
        </select>
        <input placeholder="門檻值" value={value} inputMode="decimal"
          disabled={kind.startsWith('kd_')}
          onChange={(e) => setValue(e.target.value)} style={{ maxWidth: 110 }} />
        <input placeholder="備註（選填）" value={note} onChange={(e) => setNote(e.target.value)} />
        <button className="ghost" onClick={create}>新增</button>
        <span className="dim">{KIND_OPTIONS.find((o) => o.kind === kind)?.hint}</span>
      </div>
      {error && <div className="banner warn">{error}</div>}

      <h2 className="section-title">規則</h2>
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>代號</th><th>條件</th><th>備註</th><th>狀態</th><th>操作</th></tr>
          </thead>
          <tbody>
            {rules.map((r) => (
              <tr key={r.id}>
                <td className="mono">{nameOf(r.code)}</td>
                <td>{KIND_OPTIONS.find((o) => o.kind === r.kind)?.label ?? r.kind} {r.value}</td>
                <td className="dim">{r.note || '—'}</td>
                <td><span className={`tag ${r.active ? 'ok' : 'dim'}`}>{r.active ? '啟用' : '停用'}</span></td>
                <td>
                  <button className="ghost" onClick={() => toggle(r)}>{r.active ? '停用' : '啟用'}</button>
                  {' '}
                  <button className="ghost" onClick={() => remove(r)}>刪除</button>
                </td>
              </tr>
            ))}
            {rules.length === 0 && <tr><td colSpan={5} className="empty-row">尚無規則</td></tr>}
          </tbody>
        </table>
      </div>

      <h2 className="section-title">觸發事件（近 3 日）</h2>
      <div className="table-wrap">
        <table>
          <thead><tr><th>時間</th><th>訊息</th></tr></thead>
          <tbody>
            {events.map((e) => (
              <tr key={e.id}><td className="mono">{fmtDateTime(e.ts)}</td><td>{e.message}</td></tr>
            ))}
            {events.length === 0 && <tr><td colSpan={2} className="empty-row">尚無事件</td></tr>}
          </tbody>
        </table>
      </div>
    </section>
  );
}
