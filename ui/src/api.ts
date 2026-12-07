// The token arrives in the URL fragment (`#token=...`), is cleared from the address bar at once and kept only in memory.
// EventSource cannot send an Authorization header, so event streams are read with fetch.
let TOKEN = new URLSearchParams(location.hash.slice(1)).get("token") || sessionStorage.getItem("gf-token") || "";
if (TOKEN) {
  sessionStorage.setItem("gf-token", TOKEN);   // survives a reload of this tab only; cleared when the tab closes
  history.replaceState(null, "", location.pathname);
}
export const hasToken = () => !!TOKEN;

export class ApiError extends Error {
  code: string;
  constructor(code: string, message: string) { super(message); this.code = code; }
}

export async function api<T = any>(path: string, opts: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...rest } = opts;
  const r = await fetch("/api" + path, {
    ...rest,
    body: json !== undefined ? JSON.stringify(json) : rest.body,
    headers: { Authorization: "Bearer " + TOKEN, ...(json !== undefined ? { "Content-Type": "application/json" } : {}), ...(rest.headers || {}) },
  });
  if (!r.ok) {
    let code = String(r.status), msg = `${r.status} ${r.statusText}`;
    try {
      const j = await r.json();
      if (j.error) { code = j.error.code; msg = j.error.message; }
      else if (Array.isArray(j.detail)) msg = j.detail.map((d: any) => `${(d.loc || []).slice(1).join(".")}: ${d.msg}`).join("; ");
      else if (j.detail) msg = j.detail;
    } catch { /* keep the status text */ }
    throw new ApiError(code, msg);
  }
  return r.status === 204 ? (undefined as T) : r.json();
}

export async function apiBlob(path: string): Promise<Blob> {
  const r = await fetch("/api" + path, { headers: { Authorization: "Bearer " + TOKEN } });
  if (!r.ok) {
    let msg = `${r.status}`;
    try { msg = (await r.json()).error.message; } catch { /* ignore */ }
    throw new ApiError(String(r.status), msg);
  }
  return r.blob();
}

/** Read a Server-Sent Events stream with fetch (so the Authorization header can be sent). Resolves when it ends. */
export async function sse(path: string, onEvent: (ev: string, data: any) => void, signal?: AbortSignal): Promise<void> {
  const r = await fetch("/api" + path, { headers: { Authorization: "Bearer " + TOKEN }, signal });
  if (!r.ok || !r.body) throw new ApiError(String(r.status), `stream failed (${r.status})`);
  const reader = r.body.getReader(), dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buf += dec.decode(value, { stream: true });
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, i); buf = buf.slice(i + 2);
      let ev = "message", data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) ev = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (data) onEvent(ev, JSON.parse(data));
    }
  }
}
