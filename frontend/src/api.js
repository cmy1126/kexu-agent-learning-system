export const TOKEN_KEY = 'ke-xu-auth-token';

export class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

export function errorDetail(payload, status) {
  const detail = payload.detail ?? payload.error;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map(item => {
    if (typeof item === 'string') return item;
    const field = (item.loc || []).filter(part => part !== 'body').join('.');
    return `${field ? `${field}：` : ''}${item.msg || item.message || '请求参数无效'}`;
  }).join('；');
  return detail?.message || `请求失败（HTTP ${status}）`;
}

// The session that issued a request owns its response. A stale 401 must never
// clear a newer login, and logout must never display an older user's response.
export async function request(path, options = {}) {
  const token = localStorage.getItem(TOKEN_KEY);
  const headers = new Headers(options.headers);
  if (token) headers.set('Authorization', `Bearer ${token}`);
  if (options.body !== undefined && !(options.body instanceof FormData)) headers.set('Content-Type', 'application/json');
  let response;
  try { response = await fetch(path, { ...options, headers }); }
  catch (error) {
    if (error.name === 'AbortError') throw error;
    throw new ApiError('无法连接后端，请检查服务后重试', 0);
  }
  if (localStorage.getItem(TOKEN_KEY) !== token) throw new DOMException('登录状态已改变', 'AbortError');
  const payload = await response.json().catch(() => ({}));
  if (response.status === 401 && token && localStorage.getItem(TOKEN_KEY) === token) {
    localStorage.removeItem(TOKEN_KEY);
    window.dispatchEvent(new Event('kexu:session-expired'));
  }
  if (!response.ok) throw new ApiError(errorDetail(payload, response.status), response.status);
  return payload;
}

export const send = (path, method, body) => request(path, {
  method, ...(body === undefined ? {} : { body: body instanceof FormData ? body : JSON.stringify(body) }),
});
