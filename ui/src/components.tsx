import { ReactNode, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { IconArrowUp, IconFile, IconFolder, IconFolderOpen, IconHome, IconX } from "@tabler/icons-react";
import { api } from "./api";
import type { FsListing } from "./types";
import { bytes } from "./util";

export function Toggle({ on, onChange, label }: { on: boolean; onChange: (v: boolean) => void; label: string }) {
  return <button className={"tg" + (on ? " on" : "")} role="switch" aria-checked={on} aria-label={label} onClick={() => onChange(!on)} />;
}

export function Seg<T extends string>({ value, options, onChange }: { value: T; options: [T, string][]; onChange: (v: T) => void }) {
  return (
    <div className="seg">
      {options.map(([v, label]) => <button key={v} className={value === v ? "on" : ""} onClick={() => onChange(v)}>{label}</button>)}
    </div>
  );
}

export function Pill({ children, kind }: { children: ReactNode; kind?: "ok" | "warn" }) {
  return <span className={"pill" + (kind === "ok" ? " okp" : kind === "warn" ? " wnp" : "")}>{children}</span>;
}

/** Text input with an optional Browse button. onChange fires on every edit. */
export function PathField({ value, onChange, placeholder, onBrowse, width }: { value: string; onChange: (v: string) => void; placeholder?: string; onBrowse?: () => void; width?: number }) {
  return (
    <div style={{ display: "flex", gap: 8, flex: width ? "none" : 1, width }}>
      <div className="field m" style={{ flex: 1 }}>
        <input value={value} placeholder={placeholder} spellCheck={false} onChange={e => onChange(e.target.value)} />
      </div>
      {onBrowse && <button className="btn" style={{ height: 36 }} onClick={onBrowse}><IconFolderOpen size={15} />Browse…</button>}
    </div>
  );
}

/** A dialog in the middle of the window. `keepOpen`: a click outside doesn't close it. */
export function Modal({ title, onClose, children, small, keepOpen }: { title: string; onClose: () => void; children: ReactNode; small?: boolean; keepOpen?: boolean }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  // on <body>: inside a blurred or animated panel, "fixed" would mean fixed to that panel
  return createPortal(
    <div className="scrim" onMouseDown={e => !keepOpen && e.target === e.currentTarget && onClose()}>
      <div className={"modal" + (small ? " small" : "")} role="dialog" aria-modal="true" aria-label={title}>
        <div className="modalhead">
          <span className="q2">{title}</span>
          <button className="btn" style={{ marginLeft: "auto", minHeight: 32, padding: "0 9px" }} onClick={onClose} aria-label="Close"><IconX size={15} /></button>
        </div>
        {children}
      </div>
    </div>, document.body);
}

/** Browse this computer's files through the local API (works in a browser as well as in the desktop app). */
export function FileBrowser({ title, mode, exts, start, onPick, onClose }: {
  title: string; mode: "file" | "dir"; exts?: string[]; start?: string; onPick: (path: string) => void; onClose: () => void;
}) {
  const [l, setL] = useState<FsListing | null>(null);
  const [err, setErr] = useState("");
  const [typed, setTyped] = useState("");
  const load = (path: string) => {
    const q = new URLSearchParams({ path, ...(exts?.length ? { exts: exts.join(",") } : {}), ...(mode === "dir" ? { dirs_only: "true" } : {}) });
    api<FsListing>("/fs?" + q).then(x => { setL(x); setTyped(x.path); setErr(""); }).catch(e => setErr(e.message));
  };
  useEffect(() => load(start || ""), []); // eslint-disable-line react-hooks/exhaustive-deps
  const sep = l?.path.includes("\\") ? "\\" : "/";
  const child = (n: string) => (l ? l.path.replace(/[\\/]+$/, "") + sep + n : n);
  return (
    <Modal title={title} onClose={onClose}>
      <div style={{ padding: "12px 18px", display: "flex", gap: 8 }}>
        <button className="btn" onClick={() => l?.parent && load(l.parent)} disabled={!l?.parent} aria-label="Up one folder"><IconArrowUp size={14} /></button>
        <button className="btn" onClick={() => load("")} aria-label="Home folder"><IconHome size={14} /></button>
        <div className="field m sm" style={{ flex: 1 }}>
          <input value={typed} onChange={e => setTyped(e.target.value)} onKeyDown={e => e.key === "Enter" && load(typed)} spellCheck={false} />
        </div>
      </div>
      {l && l.drives.length > 1 && (
        <div style={{ padding: "0 18px 8px", display: "flex", gap: 6, flexWrap: "wrap" }}>
          {l.drives.map(d => <button key={d} className="chip m" onClick={() => load(d)}>{d}</button>)}
        </div>
      )}
      <div style={{ overflow: "auto", flex: 1, minHeight: 200, borderTop: "1px solid var(--ln)" }}>
        {err && <div className="bad" style={{ padding: 16 }}>{err}</div>}
        {l && !l.entries.length && !err && <div className="sub" style={{ padding: 16 }}>{mode === "dir" ? "No subfolders here." : "Nothing matching here."}</div>}
        {l?.entries.map(e => (
          <div key={e.name} className="fb-row" style={{ borderTop: 0, borderBottom: "1px solid var(--ln)" }}
            onClick={() => (e.dir ? load(child(e.name)) : mode === "file" && onPick(child(e.name)))}>
            {e.dir ? <IconFolder size={16} color="var(--fl)" /> : <IconFile size={16} color="var(--tx3)" />}
            <span className="m" style={{ color: e.name.startsWith(".") ? "var(--tx3)" : "var(--tx)" }}>{e.name}</span>
            {e.size != null && <span className="sub" style={{ marginLeft: "auto" }}>{bytes(e.size)}</span>}
          </div>
        ))}
        {l?.truncated && <div className="sub" style={{ padding: 12 }}>Showing the first entries only. Type a path above to go deeper.</div>}
      </div>
      {mode === "dir" && (
        <div style={{ padding: "12px 18px", borderTop: "1px solid var(--ln)", display: "flex", alignItems: "center", gap: 10 }}>
          <span className="sub m" style={{ flex: 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{l?.path}</span>
          <button className="btn ink" disabled={!l} onClick={() => l && onPick(l.path)}>Use this folder</button>
        </div>
      )}
    </Modal>
  );
}

export function useCopy(toast: (m: string, e?: boolean) => void) {
  return async (text: string, what = "Copied") => {
    try { await navigator.clipboard.writeText(text); toast(what); }
    catch { toast("Could not copy. Select the text and copy it by hand.", true); }
  };
}
