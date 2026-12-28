import { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, apiGet, clearToken, errorText, getToken, setToken, unauthorizedEvent } from './api';
import ErrorBoundary from './components/ErrorBoundary';
import type { AppConfig, Latest, SystemStatus, Watchlist } from './types';
import { fmtDateTime } from './format';
import { pollDelayMs } from './polling';
import { useAlertEvents } from './useAlertEvents';
import Overview from './pages/Overview';
import WatchlistPage from './pages/WatchlistPage';
// 效能（階段 4）：非首頁延後載入——lightweight-charts 只在個股頁 chunk，
// 首屏 bundle 不含圖表庫。
const SystemPage = lazy(() => import('./pages/SystemPage'));
const StockPage = lazy(() => import('./pages/StockPage'));
const AlertsPage = lazy(() => import('./pages/AlertsPage'));
const ModelPage = lazy(() => import('./pages/ModelPage'));
const MarketPage = lazy(() => import('./pages/MarketPage'));

type Tab = 'overview' | 'watchlist' | 'stock' | 'market' | 'alerts' | 'model' | 'system';

export default function App() {
  const [tab, setTab] = useState<Tab>('overview');
  const [stockCode, setStockCode] = useState<string | null>(null);
  const [latest, setLatest] = useState<Latest | null>(null);
  const [watchlist, setWatchlist] = useState<Watchlist | null>(null);
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [coreError, setCoreError] = useState<string | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [needLogin, setNeedLogin] = useState(false);
  const [config, setConfig] = useState<AppConfig | null>(null);
  const [loadedAt, setLoadedAt] = useState<Date | null>(null);
  const [themeFilter, setThemeFilter] = useState<string | null>(null);
  const loginRef = useRef<HTMLDivElement>(null);
  const latestRef = useRef<Latest | null>(null);
  const alerts = useAlertEvents(latest !== null && !needLogin);  // 核心資料載入成功＝已登入

  const refreshCore = useCallback(async (): Promise<boolean> => {
    try {
      const [l, w] = await Promise.all([
        apiGet<Latest>('/api/latest'),
        apiGet<Watchlist>('/api/watchlist'),
      ]);
      setLatest(l);
      setWatchlist(w);
      setNeedLogin(false);
      setLoadedAt(new Date());
      setCoreError(null);
      latestRef.current = l;
      return true;
    } catch (e) {
      // 保留上一筆畫面並說明原因；401 已透過事件改顯示登入提示
      setCoreError(e instanceof ApiError && e.status === 401 ? null : errorText(e));
      return false;
    }
  }, []);

  const refreshStatus = useCallback(async () => {
    try {
      setStatus(await apiGet<SystemStatus>('/api/system/status'));
      setStatusError(null);
    } catch (e) {
      setStatusError(errorText(e));
    }
  }, []);

  // 輪詢：核心資料每輪都抓；系統狀態只在系統分頁抓（O1）。
  // 節奏由 pollDelayMs 決定——盤中 60 秒、收盤後退避 5 分鐘（O3）。
  useEffect(() => {
    let stopped = false;
    let timer = 0;
    const tick = async () => {
      if (stopped) return;
      const [ok] = await Promise.all([refreshCore(), tab === 'system' ? refreshStatus() : Promise.resolve()]);
      if (!stopped) timer = window.setTimeout(tick, pollDelayMs(latestRef.current?.generated_at, !ok));
    };
    void tick();
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [tab, refreshCore, refreshStatus]);

  useEffect(() => {
    const on401 = () => {
      setNeedLogin(true);
      clearToken();
      // O6：ID token（1 小時效期）過期時嘗試以 One Tap 靜默換發——
      // 有 Google 工作階段時免手動再登入；換發成功走既有的 callback → refreshCore。
      try { window.google?.accounts.id.prompt(); } catch { /* GSI 未載入 */ }
    };
    window.addEventListener(unauthorizedEvent, on401);
    return () => window.removeEventListener(unauthorizedEvent, on401);
  }, []);

  // 執行期設定（登入模式與 client ID 由後端 /api/config 提供，映像不需重建）
  useEffect(() => {
    apiGet<AppConfig>('/api/config').then(setConfig).catch(() => { /* 保留預設 */ });
  }, []);

  // Google 登入（google 模式且有 client ID 才會出現按鈕）
  useEffect(() => {
    const clientId = config?.google_client_id;
    if (!clientId || !window.google) return;
    window.google.accounts.id.initialize({
      client_id: clientId,
      callback: (r) => {
        setToken(r.credential);
        setNeedLogin(false);
        refreshCore();
      },
    });
    if (loginRef.current) window.google.accounts.id.renderButton(loginRef.current, {});
  }, [config, refreshCore]);

  const quotes = latest?.quotes ?? {};
  const ups = Object.values(quotes).filter((q) => (q.change_pct ?? 0) > 0).length;
  const downs = Object.values(quotes).filter((q) => (q.change_pct ?? 0) < 0).length;
  const flats = Object.values(quotes).length - ups - downs;

  return (
    <div className="app">
      <header className="header">
        <div className="brand">
          <span className="logo">次</span>
          <div>
            <h1>NexTick 次跳</h1>
            <p className="sub">
              台股盤中趨勢儀表板　·　最後更新 {fmtDateTime(latest?.generated_at)}　·　盤中每 60 秒輪詢
            </p>
          </div>
        </div>
        <nav className="tabs">
          <button className={tab === 'overview' ? 'on' : ''} onClick={() => setTab('overview')}>總覽</button>
          <button className={tab === 'watchlist' ? 'on' : ''} onClick={() => setTab('watchlist')}>觀察清單</button>
          <button className={tab === 'market' ? 'on' : ''} onClick={() => setTab('market')}>大盤</button>
          <button className={tab === 'alerts' ? 'on' : ''} onClick={() => setTab('alerts')}>警示</button>
          <button className={tab === 'model' ? 'on' : ''} onClick={() => setTab('model')}>模型</button>
          <button className={tab === 'system' ? 'on' : ''} onClick={() => setTab('system')}>系統</button>
        </nav>
        <div className="header-right">
          {getToken() && !needLogin ? (
            <button className="ghost" onClick={() => { clearToken(); refreshCore(); }}>登出</button>
          ) : (
            <div ref={loginRef} />
          )}
        </div>
      </header>

      {needLogin && (
        <div className="banner warn">
          需要登入：請使用允許清單內的 Google 帳號。
          {config?.auth_mode === 'google' && !config.google_client_id && '（管理者尚未設定 Google Client ID）'}
        </div>
      )}
      {coreError && !needLogin && (
        <div className="banner warn" role="alert">
          更新失敗：{coreError}。
          {latest ? `畫面仍是 ${fmtDateTime(latest.generated_at)} 的資料，` : '目前沒有資料可顯示，'}
          每 60 秒自動重試。{' '}
          <button className="ghost" onClick={() => void refreshCore()}>立即重試</button>
        </div>
      )}
      {latest?.late && !needLogin && !coreError && (
        <div className="banner warn" role="alert">
          盤中快照遲到：{latest.late.slot.slice(0, 2)}:{latest.late.slot.slice(2)} 那一輪沒有資料（{latest.late.reason}），畫面是 {fmtDateTime(latest.generated_at)} 的資料。詳見「系統」分頁。
        </div>
      )}
      {latest?.empty && (
        <div className="banner info">{latest.reason ?? '尚無快照資料。'}</div>
      )}

      <main>
        {tab === 'overview' && (
          <Overview latest={latest} watchlist={watchlist} ups={ups} downs={downs} flats={flats}
            onPickTheme={(id) => { setThemeFilter(id); setTab('watchlist'); }} />
        )}
        {tab === 'watchlist' && (
          <WatchlistPage latest={latest} watchlist={watchlist} themeFilter={themeFilter}
            setThemeFilter={setThemeFilter}
            onPickStock={(c) => { setStockCode(c); setTab('stock'); }} />
        )}
        <Suspense fallback={<p className="dim">載入中…</p>}>
          <ErrorBoundary>
            {tab === 'stock' && stockCode && (
              <StockPage code={stockCode}
                quote={latest?.quotes?.[stockCode] ?? null}
                onBack={() => setTab('watchlist')} />
            )}
            {tab === 'market' && <MarketPage />}
            {tab === 'alerts' && <AlertsPage watchlist={watchlist} events={alerts.events} eventsError={alerts.error} />}
            {tab === 'model' && <ModelPage watchlist={watchlist} />}
            {tab === 'system' && <SystemPage status={status} error={statusError} onRetry={() => void refreshStatus()} />}
          </ErrorBoundary>
        </Suspense>
      </main>

      <footer className="footer">
        資料來源：證交所基本市況網站（MIS）。盤中多數標的為報價推估價，滑鼠看「類型」欄。
        指標與模型結果僅供參考，<b>不構成投資建議</b>。
        圖表：TradingView <a href="https://www.tradingview.com/lightweight-charts/" target="_blank" rel="noreferrer">lightweight-charts</a>（Apache-2.0）。
        {loadedAt && <span>　頁面更新：{fmtDateTime(loadedAt.toISOString())}</span>}
      </footer>
    </div>
  );
}
