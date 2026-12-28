import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { useApi } from './useApi';

afterEach(cleanup);
const json = (v: unknown, status = 200) => new Response(JSON.stringify(v), { status });

it('失敗回報原因；重試失敗保留上一筆，成功後清除錯誤', async () => {
  const f = vi.fn().mockResolvedValueOnce(json(1)).mockRejectedValueOnce(new TypeError('x')).mockResolvedValueOnce(json(2));
  vi.stubGlobal('fetch', f);
  const { result } = renderHook(() => useApi<number>('/api/a'));
  expect(result.current.loading).toBe(true);
  await waitFor(() => expect(result.current.data).toBe(1));
  act(() => result.current.reload());
  await waitFor(() => expect(result.current.error).toBe('連不上伺服器'));
  expect(result.current.data).toBe(1);
  act(() => result.current.reload());
  await waitFor(() => expect(result.current.data).toBe(2));
  expect(result.current.error).toBeNull();
});

it('切換路徑後，較慢的舊回應不可蓋掉新資料', async () => {
  const done: Record<string, (r: Response) => void> = {};
  vi.stubGlobal('fetch', vi.fn((p: string) => new Promise<Response>((r) => { done[p] = r; })));
  const { result, rerender } = renderHook(({ p }) => useApi<string>(p), { initialProps: { p: '/api/old' } });
  rerender({ p: '/api/new' });
  await act(async () => done['/api/new'](json('new')));
  await act(async () => done['/api/old'](json('old')));
  expect(result.current.data).toBe('new');
});
