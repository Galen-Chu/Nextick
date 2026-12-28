import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { POLL_ACTIVE_MS, POLL_IDLE_MS, pollDelayMs } from './polling';

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); });

const at = (iso: string) => vi.setSystemTime(new Date(iso));
const OLD = '2026-12-01T00:00:00+08:00';

it('盤中 60 秒，收盤後退避 5 分鐘（一律以台北時間判斷）', () => {
  at('2026-12-28T09:00:00+08:00'); expect(pollDelayMs(OLD)).toBe(POLL_ACTIVE_MS);
  at('2026-12-28T13:30:00+08:00'); expect(pollDelayMs(OLD)).toBe(POLL_ACTIVE_MS);
  at('2026-12-28T13:31:00+08:00'); expect(pollDelayMs(OLD)).toBe(POLL_IDLE_MS);
  at('2026-12-27T10:00:00+08:00'); expect(pollDelayMs(OLD)).toBe(POLL_IDLE_MS);  // 週日
});

it('收盤後快照還新，或剛才讀取失敗，都維持 60 秒', () => {
  at('2026-12-28T14:45:00+08:00');
  expect(pollDelayMs('2026-12-28T14:41:00+08:00')).toBe(POLL_ACTIVE_MS);
  expect(pollDelayMs(OLD, true)).toBe(POLL_ACTIVE_MS);
});
