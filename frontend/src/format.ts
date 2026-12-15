import type { PriceKind } from './types';

export const kindLabels: Record<PriceKind, string> = {
  last: '成交價',
  prev_trade: '前筆成交',
  mid_quote: '報價推估',
  one_side_quote: '單邊報價',
  stale: '延遲',
  official_close: '收盤價',
  prev_close: '昨收',
};

export function kindLabel(kind: PriceKind | null | undefined): string {
  if (!kind) return '待補';
  return kindLabels[kind] ?? kind;
}

export function fmtPct(v: number | null | undefined): string {
  if (v == null) return '—';
  return `${v > 0 ? '+' : ''}${v.toFixed(2)}%`;
}

export function fmtPrice(v: number | null | undefined): string {
  if (v == null) return '—';
  return v.toFixed(2);
}

export function fmtVolume(v: number | null | undefined): string {
  if (v == null) return '—';
  return Math.round(v).toLocaleString('zh-TW');
}

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString('zh-TW', { hour12: false });
}

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('zh-TW', { hour12: false });
}

/** 台股慣例：漲紅跌綠（class 名，樣式在 styles.css）。 */
export function pctClass(v: number | null | undefined): string {
  if (v == null) return 'flat';
  if (v > 0) return 'up';
  if (v < 0) return 'down';
  return 'flat';
}
