export class ApiError extends Error { constructor(m, status, data = {}) { super(m); this.status = status; this.data = data; } }
export async function api(path, { method = "GET", body } = {}) {
  let r;
  try {
    r = await fetch("/api" + path, { method, credentials: "same-origin",
      headers: { "X-HM": "1", ...(body ? { "Content-Type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
  } catch { throw new ApiError("No internet connection. Please try again.", 0); }
  let data = {};
  try { data = await r.json(); } catch { /* empty */ }
  if (r.status === 401 && path !== "/auth/login") window.dispatchEvent(new Event("hm:unauth"));
  if (!r.ok) throw new ApiError(data.error || "Something went wrong.", r.status, data);
  return data;
}
export const get = (p) => api(p);
export const post = (p, body = {}) => api(p, { method: "POST", body });
export const patch = (p, body = {}) => api(p, { method: "PATCH", body });
export const del = (p) => api(p, { method: "DELETE", body: {} });
