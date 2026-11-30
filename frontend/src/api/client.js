import axios from 'axios';

const api = axios.create({
  baseURL: '/api',
  timeout: 120000,
  headers: {
    'Content-Type': 'application/json',
  },
});

// ── Client response cache for instant (<1 ms) tab switches ─────────
const _responseCache = new Map();
const _inflightGets = new Map();
const DEFAULT_CLIENT_TTL_MS = 10 * 60 * 1000; // 10 minutes (cleared automatically after uploads)

function _buildCacheKey(url, config = {}) {
  const params = config?.params ? Object.entries(config.params)
    .filter(([, v]) => v !== undefined && v !== null && v !== '')
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([k, v]) => `${k}=${v}`)
    .join('&') : '';
  return params ? `${url}::${params}` : url;
}

export function getCachedSync(url, config = {}, ttlMs = DEFAULT_CLIENT_TTL_MS) {
  const key = _buildCacheKey(url, config);
  const hit = _responseCache.get(key);
  if (hit && (Date.now() - hit.ts) < ttlMs) {
    return hit.data;
  }
  return undefined;
}

export async function cachedGet(url, config = {}, opts = {}) {
  const ttlMs = opts.ttlMs ?? DEFAULT_CLIENT_TTL_MS;
  const forceRefresh = opts.forceRefresh ?? false;
  const key = _buildCacheKey(url, config);

  if (!forceRefresh) {
    const hit = _responseCache.get(key);
    if (hit && (Date.now() - hit.ts) < ttlMs) {
      return { data: hit.data, fromCache: true };
    }
    if (_inflightGets.has(key)) {
      return _inflightGets.get(key);
    }
  }

  const reqPromise = api.get(url, config).then((res) => {
    _responseCache.set(key, { ts: Date.now(), data: res.data });
    _inflightGets.delete(key);
    return res;
  }).catch((err) => {
    _inflightGets.delete(key);
    throw err;
  });

  _inflightGets.set(key, reqPromise);
  return reqPromise;
}

export function clearApiCache() {
  _responseCache.clear();
  _inflightGets.clear();
}

// ── Attach JWT token to every request (from sessionStorage) ────────
api.interceptors.request.use((config) => {
  const token = sessionStorage.getItem('pt_token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// ── Response interceptor ───────────────────────────────────────────
api.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error.response?.status;

    // 401 Unauthorized → force logout
    if (status === 401) {
      clearApiCache();
      sessionStorage.removeItem('pt_token');
      sessionStorage.removeItem('pt_user');
      window.location.href = '/login';
      return Promise.reject(error);
    }

    // 429 Rate limited
    if (status === 429) {
      console.warn('[SECURITY] Rate limited by server');
    }

    return Promise.reject(error);
  }
);

export default api;
