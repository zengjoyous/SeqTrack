const API_ROOT = '/api/v1';
const TOKEN_KEY = 'seqtrack_token';
const UNAUTHORIZED_EVENT = 'seqtrack:unauthorized';

export class ApiError extends Error {
  constructor(message, { status = 0, code = 'REQUEST_FAILED', details = null } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function getToken() {
  return window.localStorage.getItem(TOKEN_KEY);
}

export function saveToken(token) {
  window.localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken() {
  window.localStorage.removeItem(TOKEN_KEY);
}

function notifyUnauthorized() {
  clearToken();
  window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
}

export function onUnauthorized(listener) {
  window.addEventListener(UNAUTHORIZED_EVENT, listener);
  return () => window.removeEventListener(UNAUTHORIZED_EVENT, listener);
}

function makeUrl(path, params) {
  const query = new URLSearchParams();
  Object.entries(params || {}).forEach(([key, value]) => {
    if (value != null && value !== '') query.set(key, String(value));
  });
  const suffix = query.toString();
  return `${API_ROOT}${path.startsWith('/') ? path : `/${path}`}${suffix ? `?${suffix}` : ''}`;
}

async function parsePayload(response) {
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

function responseError(response, payload) {
  if (response.status === 401) notifyUnauthorized();
  return new ApiError(
    payload?.error?.message || `请求失败（HTTP ${response.status}）`,
    {
      status: response.status,
      code: payload?.error?.code || 'HTTP_ERROR',
      details: payload?.error?.details ?? null,
    },
  );
}

async function request(path, { method = 'GET', params, body, form } = {}) {
  let response;
  try {
    response = await fetch(makeUrl(path, params), {
      method,
      headers: {
        Accept: 'application/json',
        ...(getToken() ? { Authorization: `Bearer ${getToken()}` } : {}),
        ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      },
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
      ...(form ? { body: form } : {}),
    });
  } catch (error) {
    throw new ApiError('无法连接服务器，请检查网络或 API 服务状态。', {
      code: 'NETWORK_ERROR',
      details: error.message,
    });
  }
  const payload = await parsePayload(response);
  if (!response.ok) throw responseError(response, payload);
  return payload || { data: null };
}

export const api = {
  get: (path, params) => request(path, { params }),
  post: (path, body) => request(path, { method: 'POST', body }),
  put: (path, body) => request(path, { method: 'PUT', body }),
  patch: (path, body) => request(path, { method: 'PATCH', body }),
  del: (path) => request(path, { method: 'DELETE' }),
  /** multipart/form-data; the browser sets the boundary header itself. */
  upload: (path, fields) => {
    const form = new FormData();
    Object.entries(fields).forEach(([key, value]) => form.append(key, value));
    return request(path, { method: 'POST', form });
  },
};

function downloadName(response, fallback) {
  const disposition = response.headers.get('Content-Disposition') || '';
  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  if (encoded) {
    try {
      return decodeURIComponent(encoded);
    } catch {
      // Use the regular filename below when the header is malformed.
    }
  }
  return disposition.match(/filename="?([^";]+)"?/i)?.[1] || fallback;
}

export async function downloadFile(file) {
  let response;
  try {
    response = await fetch(makeUrl(`/files/${file.file_id}/download`), {
      headers: {
        ...(getToken() ? { Authorization: `Bearer ${getToken()}` } : {}),
      },
    });
  } catch (error) {
    throw new ApiError('文件下载请求失败，请检查网络连接。', {
      code: 'NETWORK_ERROR',
      details: error.message,
    });
  }
  if (!response.ok) {
    const payload = await parsePayload(response);
    throw responseError(response, payload);
  }
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = objectUrl;
  anchor.download = downloadName(response, file.file_name || `file-${file.file_id}`);
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}
