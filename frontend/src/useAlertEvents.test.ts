import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useAlertEvents } from './useAlertEvents';

const ev = (id: string, hhmm: string) =>
  ({ id, ts: `2026-12-28T${hhmm}:00+08:00`, message: `事件 ${id}` });
let events: ReturnType<typeof ev>[];
let ok: boolean;
let sent: string[];

beforeEach(() => {
  vi.useFakeTimers();
  events = [ev('old', '10:00')]; ok = true; sent = [];
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ events }), { status: ok ? 200 : 500 })));
  vi.stubGlobal('Notification', class {
    static permission = 'granted';
    constructor(_t: string, o: { body: string }) { sent.push(o.body); }
  });
});
afterEach(() => { cleanup(); vi.useRealTimers(); });
const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

it('首次載入不回放舊事件，之後只通知新的', async () => {
  const { result } = renderHook(() => useAlertEvents(true));
  await wait(0);
  expect(result.current.events).toHaveLength(1);
  expect(sent).toEqual([]);
  events = [ev('new', '10:30'), ...events];
  await wait(60_000);
  await wait(60_000);
  expect(sent).toEqual(['事件 new']);
});

it('讀取失敗時保留事件並回報原因，恢復後補通知', async () => {
  const { result } = renderHook(() => useAlertEvents(true));
  await wait(0);
  ok = false; events = [ev('new', '10:30'), ...events];
  await wait(60_000);
  expect(result.current).toEqual({ events: [ev('old', '10:00')], error: '伺服器錯誤 500' });
  ok = true;
  await wait(60_000);
  expect(result.current.error).toBeNull();
  expect(sent).toEqual(['事件 new']);
});

it('未登入時不輪詢', async () => {
  renderHook(() => useAlertEvents(false));
  await wait(120_000);
  expect(fetch).not.toHaveBeenCalled();
});
