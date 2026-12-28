import { useCallback, useEffect, useState } from 'react';
import { apiGet, errorText } from './api';

export interface ApiState<T> {
  data: T | null;
  error: string | null;   // 最近一次讀取失敗的原因；成功後清除
  loading: boolean;
  reload: () => void;
}

/** 讀一個 GET 端點。換路徑時清空舊資料並忽略較慢的舊回應；重試失敗時保留上一筆。 */
export function useApi<T>(path: string): ApiState<T> {
  const [state, setState] = useState<{ path: string; data: T | null; error: string | null; loading: boolean }>(
    { path, data: null, error: null, loading: true });
  const [round, setRound] = useState(0);

  useEffect(() => {
    let stale = false;
    setState((s) => ({ path, data: s.path === path ? s.data : null, error: null, loading: true }));
    apiGet<T>(path).then(
      (data) => { if (!stale) setState({ path, data, error: null, loading: false }); },
      (e) => { if (!stale) setState((s) => ({ ...s, error: errorText(e), loading: false })); });
    return () => { stale = true; };
  }, [path, round]);

  const reload = useCallback(() => setRound((n) => n + 1), []);
  const current = state.path === path;   // 剛換路徑、effect 還沒跑：不可顯示上一個路徑的資料
  return {
    data: current ? state.data : null, error: current ? state.error : null,
    loading: !current || state.loading, reload,
  };
}
