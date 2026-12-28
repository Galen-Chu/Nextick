import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import App from './App';

vi.mock('./pages/Overview', () => ({ default: () => <p>總覽內容</p> }));  // 圖表需要 canvas

const LATEST: Record<string, unknown> = { generated_at: '2026-12-28T10:30:00+08:00', quotes: {}, themes: [] };
let mode: 'ok' | 'down' | 401 | 500;

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date('2026-12-28T10:31:00+08:00'));
  mode = 'ok';
  delete LATEST.late;
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (mode === 'down') throw new TypeError('Failed to fetch');
    const body = path === '/api/latest' ? LATEST : path === '/api/watchlist' ? { themes: [], categories: [] }
      : path.startsWith('/api/alerts/events') ? { events: [] } : {};
    return new Response(JSON.stringify(body), { status: mode === 'ok' ? 200 : mode });
  }));
});
afterEach(() => { cleanup(); vi.useRealTimers(); });
const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

it('更新失敗時說明原因與資料時間，恢復後提示消失', async () => {
  render(<App />);
  await wait(0);
  expect(screen.queryByRole('alert')).toBeNull();
  mode = 'down';
  await wait(60_000);
  expect(screen.getByRole('alert').textContent).toMatch(/更新失敗：連不上伺服器。畫面仍是 .+ 的資料/);
  mode = 'ok';
  fireEvent.click(screen.getByText('立即重試'));
  await wait(0);
  expect(screen.queryByRole('alert')).toBeNull();
});

it('一開始就失敗時，不假裝有資料', async () => {
  mode = 500;
  render(<App />);
  await wait(0);
  expect(screen.getByRole('alert').textContent).toContain('伺服器錯誤 500。目前沒有資料可顯示');
});

it('排程停擺時說明哪一輪沒有資料', async () => {
  LATEST.late = { slot: '1100', reason: '排程沒有執行或尚未完成' };
  render(<App />);
  await wait(0);
  expect(screen.getByRole('alert').textContent).toContain('11:00 那一輪沒有資料（排程沒有執行或尚未完成）');
});

it('401 顯示登入提示，不顯示更新失敗', async () => {
  mode = 401;
  render(<App />);
  await wait(0);
  expect(screen.getByText(/需要登入/)).toBeTruthy();
  expect(screen.queryByRole('alert')).toBeNull();
});

it('大盤與模型頁讀取失敗時不寫成「尚無資料」', async () => {
  vi.useRealTimers();
  render(<App />);
  await screen.findByText('總覽內容');
  mode = 500;
  for (const tab of ['大盤', '模型']) {
    fireEvent.click(screen.getByText(tab));
    expect((await screen.findByText(/^讀取失敗：/)).textContent).toContain('伺服器錯誤 500');
    expect(screen.queryByText(/尚無/)).toBeNull();
  }
});
