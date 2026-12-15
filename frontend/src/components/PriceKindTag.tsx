import type { PriceKind } from '../types';
import { kindLabel } from '../format';

/** 價格類型標籤（§4.3／規則 4：每檔都帶 price_kind，推估不得當成交價顯示）。 */
export default function PriceKindTag({ kind }: { kind: PriceKind | null | undefined }) {
  if (!kind) return <span className="tag none">待補</span>;
  const cls =
    kind === 'last' || kind === 'official_close' ? 'ok'
    : kind === 'stale' ? 'warn'
    : kind === 'prev_close' ? 'dim'
    : 'est';
  return <span className={`tag ${cls}`}>{kindLabel(kind)}</span>;
}
