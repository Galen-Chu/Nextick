import { useEffect, useRef, useState } from 'react';
import { apiGet, errorText } from './api';
import type { AlertEvent } from './types';

const POLL_MS = 60_000;  // §9：觸發後 60 秒內通知

/** 警示事件輪詢與瀏覽器通知。放在 App 層：停在任何分頁都收得到（頁面開著才有效，§5.6）。 */
export function useAlertEvents(enabled: boolean): { events: AlertEvent[]; error: string | null } {
  const [events, setEvents] = useState<AlertEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const lastTsRef = useRef<string | null>(null);  // null＝還沒有基準

  useEffect(() => {
    if (!enabled) return;
    let stopped = false;
    const poll = async () => {
      try {
        const data = await apiGet<{ events: AlertEvent[] }>('/api/alerts/events');
        if (stopped) return;
        const last = lastTsRef.current;
        lastTsRef.current = data.events[0]?.ts ?? last ?? '';
        setEvents(data.events);
        setError(null);
        if (last === null) return;  // 首次載入只記基準，不回放歷史通知
        if (typeof Notification === 'undefined' || Notification.permission !== 'granted') return;
        for (const e of data.events.filter((x) => x.ts > last).slice(0, 3)) {
          try {
            new Notification('NexTick 警示', { body: e.message, tag: e.id });
          } catch { /* 部分手機瀏覽器不支援由頁面直接建立通知 */ }
        }
      } catch (e) {
        if (!stopped) setError(errorText(e));  // 保留上一筆，警示頁顯示原因
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), POLL_MS);
    return () => { stopped = true; window.clearInterval(timer); };
  }, [enabled]);

  return { events, error };
}
