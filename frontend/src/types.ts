export type PriceKind =
  | 'last' | 'prev_trade' | 'mid_quote' | 'one_side_quote'
  | 'stale' | 'official_close' | 'prev_close';

export interface Quote {
  code: string;
  name: string | null;
  market: string | null;
  price: number | null;
  price_kind: PriceKind | null;
  last_trade_price: number | null;
  prev_close: number | null;
  change_pct: number | null;
  cum_volume_lots: number | null;
  data_time: string | null;
  bid1?: number | null;  // 五檔最佳買價（FR-03）
  ask1?: number | null;
  vol_ratio?: number | null;   // 量能異常（FR-07）：當時點累計量 ÷ 近 20 日同時點平均
  vol_spike?: boolean;         // ≥ 2 倍
  source?: string;
  themes?: string[];
}

export interface ThemeStrength {
  id: string;
  name: string;
  role: string;
  category: string;
  driver: string;
  member_count: number;
  priced_count: number;
  avg_change_pct: number | null;
  advancers: number;
  decliners: number;
}

export interface Latest {
  empty?: boolean;
  reason?: string;
  date?: string;
  slot?: string;
  generated_at?: string;
  late?: { slot: string; reason: string } | null;  // 應有的最近一輪沒有快照
  market_open?: boolean;
  run_id?: string;
  quotes?: Record<string, Quote>;
  themes?: ThemeStrength[];
}

export interface WatchlistTheme {
  id: string;
  name: string;
  role: string;
  category: string;
  driver: string;
  codes: string[];
  names: Record<string, string | null>;
}

export interface Category {
  id: string;
  name: string;
  role: string;
  themes: string[];
}

export interface Watchlist {
  version?: string;
  categories: Category[];
  themes: WatchlistTheme[];
}

export interface RunRec {
  run_id: string;
  kind: string;
  date: string;
  slot: string;
  started_at: string;
  finished_at?: string;
  status: string;
  wall_secs?: number;
  resolved?: number;
  priced?: number;
  price_kinds?: Record<string, number>;
  mis_blocked?: number;
  market_open?: boolean;
  errors?: { step?: string; status?: number; error?: string }[];
}

export interface SystemStatus {
  now: string;
  latest_generated_at?: string | null;
  latest_date?: string;
  latest_slot?: string;
  runs: RunRec[];
}

export interface AppConfig {
  auth_mode: 'none' | 'google';
  google_client_id?: string | null;
  version?: string;
}

// ---- 階段 2：個股與警示 ----

export interface DailyBar {
  date: string;
  open: number | null; high: number | null; low: number | null;
  close: number | null; volume: number | null;
}

export interface IntradayPoint {
  t: string;  // 20261215T1030 形式（快照時點）
  price: number;
  price_kind: PriceKind | null;
  volume: number | null;
  cum_volume_lots: number | null;
}

export interface BarsResponse {
  code: string;
  interval: '1d' | '30m';
  bars?: DailyBar[];
  points?: IntradayPoint[];
}

export interface IndicatorSnapshot {
  code?: string;
  date?: string | null;
  bar_date?: string;  // 指標所依據的最後一根日 K（來源未出版今日收盤時會早於 date）
  ready?: boolean;
  ma_arrangement?: string;
  macd_state?: string;
  rsi14?: number | null;
  volume_ratio?: number | null;
  kd?: { k: number; d: number; zone: string; zone_label: string; cross: string | null } | null;
  trend?: { key: string; label: string; total: number; votes: Record<string, number> } | null;
}

export interface AlertRule {
  id: string;
  code: string;
  kind: string;
  value: number;
  note: string;
  active: boolean;
  created_at?: string;
}

export interface AlertEvent {
  id: string;
  ts: string;
  slot?: string;
  rule_id: string;
  code: string;
  kind: string;
  threshold?: number;
  value?: number;
  message: string;
}
