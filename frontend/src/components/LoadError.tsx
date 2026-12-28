import type { ApiState } from '../useApi';

type Item = [label: string, state: Pick<ApiState<unknown>, 'error' | 'loading' | 'reload'>];

/** 讀取失敗要看得見：列出哪一塊失敗與原因，並可重試。沒有失敗時不顯示。 */
export default function LoadError({ items }: { items: Item[] }) {
  const failed = items.filter(([, s]) => s.error);
  if (failed.length === 0) return null;
  return (
    <div className="banner warn" role="alert">
      讀取失敗：{failed.map(([label, s]) => `${label}（${s.error}）`).join('、')}。{' '}
      <button className="ghost" onClick={() => failed.forEach(([, s]) => s.reload())}>重試</button>
    </div>
  );
}

/** 區塊沒有內容時的說明：分清楚「讀取中」「讀取失敗」與「真的還沒有資料」。 */
export function emptyText(s: Pick<ApiState<unknown>, 'error' | 'loading'>, none: string): string {
  if (s.loading) return '載入中…';
  return s.error ? '讀取失敗，請按上方「重試」。' : none;
}
