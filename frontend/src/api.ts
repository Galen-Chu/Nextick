const TOKEN_KEY = 'nextick_id_token';

export function getToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string) {
  try {
    sessionStorage.setItem(TOKEN_KEY, token);
  } catch {
    /* 私密視窗等情境：僅影響登入，不影響瀏覽 */
  }
}

export function clearToken() {
  try {
    sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    /* noop */
  }
}

export const unauthorizedEvent = 'nextick:unauthorized';

/** 後端有回應但不是成功。 */
export class ApiError extends Error {
  constructor(readonly status: number) {
    super(status === 401 ? '未登入或登入已過期'
      : status >= 500 ? `伺服器錯誤 ${status}` : `API 錯誤 ${status}`);
  }
}

/** 逾時與 Cloud Run 相同：沒有上限的請求會讓輪詢永遠停在那一次。 */
const TIMEOUT_MS = 60_000;

function request(path: string, init: RequestInit): Promise<Response> {
  return fetch(path, { ...init, signal: AbortSignal.timeout(TIMEOUT_MS) });
}

/** 給使用者看的失敗原因。 */
export function errorText(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  if (e instanceof DOMException && e.name === 'TimeoutError') return '逾時沒有回應';
  if (e instanceof TypeError) return '連不上伺服器';
  return '回應格式錯誤';
}

export async function apiGet<T>(path: string): Promise<T> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await request(path, { headers });
  if (res.status === 401) {
    window.dispatchEvent(new CustomEvent(unauthorizedEvent));
    throw new ApiError(401);
  }
  if (!res.ok) throw new ApiError(res.status);
  return res.json() as Promise<T>;
}

export async function apiSend<T>(path: string, method: 'POST' | 'PUT' | 'DELETE',
                                 body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const res = await request(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  if (res.status === 401) {
    window.dispatchEvent(new CustomEvent(unauthorizedEvent));
    throw new ApiError(401);
  }
  if (!res.ok) throw new ApiError(res.status);
  return res.json() as Promise<T>;
}
