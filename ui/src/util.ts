export const money = (n: number | null | undefined, d = 2) => (n == null ? "–" : n > 0 && n < 0.005 ? "<$0.01" : "$" + n.toFixed(d));
export const basename = (p: string) => p.replace(/\\/g, "/").split("/").filter(Boolean).pop() || p;
export const dirname = (p: string) => p.replace(/\\/g, "/").replace(/\/[^/]*$/, "");

export function dur(sec: number): string {
  sec = Math.max(0, Math.round(sec));
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  if (h) return `${h}h ${m}m`;
  if (m) return `${m}m ${String(s).padStart(2, "0")}s`;
  return `${s}s`;
}
export const mmss = (t: number) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`;

export function bytes(n: number): string {
  if (n < 1e3) return `${n} B`;
  if (n < 1e6) return `${(n / 1e3).toFixed(0)} KB`;
  if (n < 1e9) return `${(n / 1e6).toFixed(n < 1e7 ? 1 : 0)} MB`;
  return `${(n / 1e9).toFixed(1)} GB`;
}

export function when(ts: number): string {
  const d = new Date(ts * 1000), now = new Date();
  const hm = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hour12: false });
  if (d.toDateString() === now.toDateString()) return `Today ${hm}`;
  const y = new Date(now.getTime() - 86400000);
  if (d.toDateString() === y.toDateString()) return `Yesterday ${hm}`;
  return d.toLocaleDateString([], { month: "short", day: "numeric" }) + ", " + hm;
}

/** Same split as the backend (chunks.split_frames): at most `gpus` chunks, none smaller than minChunk. */
export function splitFrames(start: number, end: number, gpus: number, minChunk: number): [number, number][] {
  const total = end - start + 1;
  if (total < 1) return [];
  const n = Math.max(1, Math.min(gpus, Math.floor(total / Math.max(1, minChunk))));
  const base = Math.floor(total / n), extra = total % n;
  const out: [number, number][] = [];
  let cur = start;
  for (let i = 0; i < n; i++) {
    const size = base + (i < extra ? 1 : 0);
    out.push([cur, cur + size - 1]);
    cur += size;
  }
  return out;
}

/** "owner/name" for a Kaggle dataset link (same forms the backend accepts), else null. */
export const kaggleHandle = (s: string) => {
  const m = s.trim().match(/(?:kaggle\.com\/datasets\/|^kaggle:|dataset_download\(\s*['"])([\w-]+)\/([\w.-]+)/);
  return m ? `${m[1]}/${m[2].replace(/\.+$/, "")}` : null;
};
export const joinPath = (a: string, b: string) => a.replace(/[\\/]+$/, "") + "/" + b;
export const FINAL = ["done", "failed", "cancelled", "capped"];
export const isLive = (s: string) => s === "running" || s === "uploading";
