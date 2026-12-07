// fetch wrappers for the server API (docs/spec.md §5). Every non-GET request carries "X-Roadmap: 1", errors
// come back as ApiError {status, code, message}, and a 401 is handed to the page (it shows the landing page).

export class ApiError extends Error {
  constructor(status, code, message) {
    super(message || code);
    this.status = status;
    this.code = code;
  }
}

let unauthorized = null;
/** Called with the ApiError on any 401 (not_signed_in, reauth). */
export function onUnauthorized(fn) { unauthorized = fn; }

export async function request(method, path, body, {keepalive = false} = {}) {
  const opts = {method, headers: {}, credentials: "same-origin", keepalive};
  if (method !== "GET") opts.headers["X-Roadmap"] = "1";
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(path, opts);
  } catch (e) {
    throw new ApiError(0, "network", "the server can't be reached");
  }
  const text = await res.text();
  let data = null;
  if (text) { try { data = JSON.parse(text); } catch { data = null; } }
  if (!res.ok) {
    const err = new ApiError(res.status, (data && data.error) || `http_${res.status}`, (data && data.message) || res.statusText);
    if (res.status === 401 && unauthorized) unauthorized(err);
    throw err;
  }
  return data;
}

export const api = {
  get: path => request("GET", path),
  post: (path, body, opts) => request("POST", path, body, opts),
  put: (path, body, opts) => request("PUT", path, body, opts),
  del: path => request("DELETE", path),
};

/** One of the generic data files (data/<name>.json). With a fallback, a missing file gives the fallback. */
export async function loadData(name, fallback) {
  const res = await fetch(`/data/${name}.json`);
  if (!res.ok) {
    if (fallback !== undefined) return fallback;
    throw new ApiError(res.status, "data", `data/${name}.json could not be loaded`);
  }
  return res.json();
}
