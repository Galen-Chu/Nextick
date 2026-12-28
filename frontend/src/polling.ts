/** 輪詢節奏（O3）：盤中 60 秒；收盤後且最新快照已冷（>10 分鐘）退避到 5 分鐘。
 * 快照仍新（例如 13:30 那輪剛寫入、或階段 2 的盤後更新）時維持 60 秒。
 */
export const POLL_ACTIVE_MS = 60_000;
export const POLL_IDLE_MS = 5 * 60_000;
const STALE_AFTER_MS = 10 * 60_000;

function tpeNow(): Date {
  const d = new Date();
  return new Date(d.getTime() + (d.getTimezoneOffset() + 480) * 60_000);
}

export function inMarketHoursTPE(): boolean {
  const t = tpeNow();
  const mins = t.getHours() * 60 + t.getMinutes();
  return t.getDay() >= 1 && t.getDay() <= 5 && mins >= 9 * 60 && mins <= 13 * 60 + 30;
}

/** failed＝剛才讀取失敗：不論盤中盤後都 60 秒後再試，不等 5 分鐘。 */
export function pollDelayMs(generatedAt?: string | null, failed = false): number {
  const gen = generatedAt ? Date.parse(generatedAt) : NaN;
  const fresh = Number.isFinite(gen) && Date.now() - gen < STALE_AFTER_MS;
  return failed || inMarketHoursTPE() || fresh ? POLL_ACTIVE_MS : POLL_IDLE_MS;
}
