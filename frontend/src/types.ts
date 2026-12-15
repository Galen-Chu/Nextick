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
