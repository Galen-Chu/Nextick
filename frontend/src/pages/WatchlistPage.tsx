import { useMemo, useState } from 'react';
import type { Latest, Quote, Watchlist } from '../types';
import { fmtPct, fmtPrice, fmtTime, fmtVolume, pctClass } from '../format';
import PriceKindTag from '../components/PriceKindTag';

interface Props {
  latest: Latest | null;
  watchlist: Watchlist | null;
  themeFilter: string | null;
  setThemeFilter: (v: string | null) => void;
  onPickStock: (code: string) => void;
}

type SortKey = 'code' | 'name' | 'price' | 'change_pct' | 'cum_volume_lots';

export default function WatchlistPage({ latest, watchlist, themeFilter, setThemeFilter, onPickStock }: Props) {
  const [sortKey, setSortKey] = useState<SortKey>('code');
  const [asc, setAsc] = useState(true);
  const [search, setSearch] = useState('');

  const themeName = useMemo(() => new Map((watchlist?.themes ?? []).map((t) => [t.id, t.name])), [watchlist]);

  const rows = useMemo(() => {
    const quotes = latest?.quotes ?? {};
    let list: Quote[] = Object.values(quotes);
    if (themeFilter) list = list.filter((q) => (q.themes ?? []).includes(themeFilter));
    if (search.trim()) {
      const s = search.trim().toLowerCase();
      list = list.filter((q) => q.code.includes(s) || (q.name ?? '').toLowerCase().includes(s));
    }
    const dir = asc ? 1 : -1;
    const val = (q: Quote): number | string => {
      switch (sortKey) {
        case 'price': return q.price ?? -1e9;
        case 'change_pct': return q.change_pct ?? -1e9;
        case 'cum_volume_lots': return q.cum_volume_lots ?? -1e9;
        case 'name': return q.name ?? '';
        default: return q.code;
      }
    };
    return [...list].sort((a, b) => {
      const va = val(a), vb = val(b);
      if (typeof va === 'number' && typeof vb === 'number') return (va - vb) * dir;
      return String(va).localeCompare(String(vb), 'zh-TW') * dir;
    });
  }, [latest, themeFilter, search, sortKey, asc]);

  const onSort = (key: SortKey) => {
    if (key === sortKey) setAsc(!asc);
    else { setSortKey(key); setAsc(true); }
  };

  const Th = ({ k, label, num }: { k: SortKey; label: string; num?: boolean }) => (
    <th onClick={() => onSort(k)} className={sortKey === k ? 'sorted' : ''}>
      {label}{sortKey === k ? (asc ? ' ▲' : ' ▼') : ''}{num ? <span className="num-col" /> : null}
    </th>
  );

  return (
    <section>
      <div className="toolbar">
        <select value={themeFilter ?? ''} onChange={(e) => setThemeFilter(e.target.value || null)}>
          <option value="">全部題材（{rows.length} 檔）</option>
          {watchlist?.themes.map((t) => (
            <option key={t.id} value={t.id}>{t.name}</option>
          ))}
        </select>
        <input placeholder="搜尋代號或名稱" value={search}
          onChange={(e) => setSearch(e.target.value)} />
        {themeFilter && (
          <button className="ghost" onClick={() => setThemeFilter(null)}>清除篩選</button>
        )}
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <Th k="code" label="代號" />
              <Th k="name" label="名稱" />
              <th className="tags-cell">題材</th>
              <Th k="price" label="顯示價" num />
              <th>類型</th>
              <Th k="change_pct" label="漲跌幅" num />
              <Th k="cum_volume_lots" label="累計量（張）" num />
              <th>資料時間</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((q) => (
              <tr key={q.code} className="clickable" onClick={() => onPickStock(q.code)}>
                <td className="mono">{q.code}</td>
                <td>{q.name ?? '—'}</td>
                <td className="tags-cell">
                  {(q.themes ?? []).map((t) => (
                    <button key={t} className="chip" title={t}
                      onClick={() => setThemeFilter(t)}>{themeName.get(t) ?? t}</button>
                  ))}
                </td>
                <td className="mono">{fmtPrice(q.price)}</td>
                <td><PriceKindTag kind={q.price_kind} /></td>
                <td className={`mono ${pctClass(q.change_pct)}`}>{fmtPct(q.change_pct)}</td>
                <td className="mono">
                  {fmtVolume(q.cum_volume_lots)}
                  {q.vol_ratio != null && (
                    <span className="vol-ratio" title="量比：當時點累計量 ÷ 近 20 日同時點平均（FR-07）">
                      {' '}×{q.vol_ratio.toFixed(1)}
                    </span>
                  )}
                  {q.vol_spike && <span className="tag bad">量能異常</span>}
                </td>
                <td className="mono dim">{fmtTime(q.data_time)}</td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr><td colSpan={8} className="empty-row">沒有資料（尚無快照或篩選無結果）</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
