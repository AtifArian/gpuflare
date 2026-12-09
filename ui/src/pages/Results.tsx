import { useCallback, useEffect, useRef, useState } from "react";
import { IconCheck, IconChevronDown, IconChevronUp, IconCloud, IconDeviceDesktop, IconDownload, IconStar } from "@tabler/icons-react";
import { api, apiBlob, sse } from "../api";
import { FileBrowser, Modal, PathField, Seg } from "../components";
import { useApp } from "../store";
import type { Run } from "../types";
import { bytes, dur, joinPath } from "../util";

interface RemoteFile { path: string; size: number; local: boolean }
interface Listing { files: RemoteFile[]; folder: string; pulling: boolean; dest: string }
interface Progress { files_done: number; files_total: number; bytes_done: number; bytes_total: number; speed: number }

/** The folder that holds one sub-folder per job: where this run was downloaded, else the default. */
const startFolder = (run: Run, dflt?: string) => {
  const job = run.pulled_to?.replace(/[\\/](frames[^\\/]*|results)$/, "");
  if (job && job.split(/[\\/]/).pop() === run.job) return job.replace(/[\\/][^\\/]*$/, "");
  return dflt || "gpuflare-out";
};
const frameNo = (path: string) => +(path.match(/frame_(\d+)\.png$/)?.[1] ?? NaN);
const total = (files: RemoteFile[]) => bytes(files.reduce((n, f) => n + f.size, 0));

/** Everything about getting a finished run's output: choose a folder and files, download, and make a video. */
export default function Results({ run, onCount }: { run: Run; onCount: (n: number) => void }) {
  const { settings, saveSettings, toast, refreshRuns } = useApp();
  const [base, setBase] = useState(() => startFolder(run, settings?.output_folder));
  const dest = joinPath(base.trim() || "gpuflare-out", run.job);
  const [list, setList] = useState<Listing | null>(null);
  const [listError, setListError] = useState("");
  const [browse, setBrowse] = useState(false);
  const [prog, setProg] = useState<Progress | null>(null);
  const [busy, setBusy] = useState(false);
  const following = useRef(false);

  const load = useCallback(async () => {
    try {
      const r = await api<Omit<Listing, "dest">>(`/runs/${run.id}/files?dest=${encodeURIComponent(dest)}`);
      setList({ ...r, dest }); setListError(""); onCount(r.files.length);
    } catch (e: any) { setListError(e.message); }
  }, [run.id, dest, onCount]);
  useEffect(() => { const t = setTimeout(load, 300); return () => clearTimeout(t); }, [load]);   // 300ms: don't list on every keystroke

  /** Watch the running download until it ends. True if everything arrived. */
  const follow = useCallback(async () => {
    following.current = true; setBusy(true);
    let ok = false, from: { t: number; b: number } | null = null;
    try {
      await sse(`/runs/${run.id}/pull/events`, (ev, d) => {
        if (ev === "pull_progress") {
          from ??= { t: Date.now(), b: d.bytes_done };
          const secs = (Date.now() - from.t) / 1000;
          setProg({ ...d, speed: secs > 1 ? (d.bytes_done - from.b) / secs : 0 });
          const landed = new Set<string>(d.new);
          setList(l => l && { ...l, files: l.files.map(f => (landed.has(f.path) ? { ...f, local: true } : f)) });
        }
        if (ev === "pull_done") { ok = true; toast(`Downloaded to ${d.dest}`); }
        if (ev === "pull_error") toast(d.message, true);
      });
    } catch (e: any) { toast(e.message, true); }
    following.current = false; setBusy(false); setProg(null);
    refreshRuns();
    return ok;
  }, [run.id, toast, refreshRuns]);

  // a download started earlier (or by "download when a run finishes") is still going: show it
  useEffect(() => { if (list?.pulling && !following.current) follow().then(load); }, [list?.pulling]); // eslint-disable-line react-hooks/exhaustive-deps

  const pull = async (files: string[]) => {
    try { await api(`/runs/${run.id}/pull`, { method: "POST", json: { dest, files } }); }
    catch (e: any) { toast(e.message, true); return false; }
    const ok = await follow();
    load();
    return ok;
  };

  const files = list?.files ?? [];
  const missing = files.filter(f => !f.local), have = files.length - missing.length;
  const ready = !!list && list.dest === dest;                              // the list matches the folder shown
  const absBase = ready ? list.folder.replace(/([\\/][^\\/]*){2}$/, "") : "";
  const isDefault = !!settings?.output_folder && (settings.output_folder === base || settings.output_folder === absBase);
  const makeDefault = () => {
    saveSettings({ output_folder: absBase });
    setBase(absBase);
    toast(settings?.auto_download ? "Saved as default. New results download there automatically; turn that off in Settings." : "Saved as your default folder");
  };

  if (run.mode === "script" && ready && !files.length) return null;       // the script wrote nothing

  return (
    <>
      <div className="card">
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <span className="h">Download results</span>
          {ready && files.length > 0 && (
            <span className={"pill" + (missing.length ? "" : " okp")} style={{ marginLeft: "auto" }}>
              {!missing.length && <IconCheck size={14} />}{have.toLocaleString()} of {files.length.toLocaleString()} on this PC
            </span>
          )}
        </div>

        <div className="sub" style={{ margin: "12px 0 6px" }}>Save to folder</div>
        <div style={{ display: "flex", gap: 8 }}>
          <PathField value={base} onChange={setBase} onBrowse={() => setBrowse(true)} />
          {isDefault
            ? <span className="pill okp" style={{ alignSelf: "center" }}><IconStar size={13} />Default</span>
            : <button className="btn" style={{ height: 36 }} disabled={!ready} onClick={makeDefault} title="Use this folder for every run"><IconStar size={15} />Make default</button>}
        </div>
        <div className="sub muted m" style={{ marginTop: 6, overflowWrap: "anywhere" }}>{ready ? `Files go to ${list.folder}` : listError || "Looking for files on Modal…"}</div>

        {prog && <div style={{ marginTop: 12 }}>
          <div className="bar"><i style={{ width: `${prog.bytes_done / Math.max(prog.bytes_total, 1) * 100}%`, background: "var(--fl)" }} /></div>
          <div className="sub m" style={{ marginTop: 6 }}>
            {prog.files_done.toLocaleString()}/{prog.files_total.toLocaleString()} files, {bytes(prog.bytes_done)} of {bytes(prog.bytes_total)}
            {prog.speed > 0 && `, ${bytes(Math.round(prog.speed))}/s, about ${dur((prog.bytes_total - prog.bytes_done) / prog.speed)} left`}
          </div>
        </div>}

        {ready && files.length > 0 && <FileList files={files} frames={run.mode === "blender"} busy={busy} missing={missing} onDownload={pull} />}
        {ready && !files.length && <div className="sub" style={{ marginTop: 10 }}>No files on Modal for this run.</div>}
        {browse && <FileBrowser title="Choose a download folder" mode="dir" start={absBase || base} onPick={p => { setBase(p); setBrowse(false); }} onClose={() => setBrowse(false)} />}
      </div>

      {run.mode === "blender" && <Video run={run} dest={dest} ready={ready && files.length > 0} busy={busy} missing={missing} pull={pull} />}
    </>
  );
}

function FileList({ files, frames, busy, missing, onDownload }: {
  files: RemoteFile[]; frames: boolean; busy: boolean; missing: RemoteFile[]; onDownload: (paths: string[]) => Promise<boolean>;
}) {
  const [open, setOpen] = useState(!frames && files.length <= 20);
  const [filter, setFilter] = useState<"all" | "missing" | "local">("all");
  const [sel, setSel] = useState<Set<string>>(new Set());
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const last = useRef<number | null>(null);
  const shown = files.filter(f => filter === "all" || (filter === "local") === f.local);
  const chosen = missing.filter(f => sel.has(f.path));
  const downloadChosen = async () => { if (await onDownload(chosen.map(f => f.path))) setSel(new Set()); };

  const toggle = (i: number, range: boolean) => {
    const on = !sel.has(shown[i].path), next = new Set(sel);
    const j = range && last.current != null ? last.current : i;
    for (let k = Math.min(i, j); k <= Math.min(Math.max(i, j), shown.length - 1); k++) on ? next.add(shown[k].path) : next.delete(shown[k].path);
    last.current = i; setSel(next);
  };
  const selectRange = () => {
    const a = from === "" ? -Infinity : +from, b = to === "" ? Infinity : +to;
    setSel(new Set(files.filter(f => frameNo(f.path) >= a && frameNo(f.path) <= b).map(f => f.path)));
    setOpen(true);
  };

  return (
    <div style={{ marginTop: 14 }}>
      <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
        {sel.size > 0
          ? <button className="btn ink lg" disabled={busy || !chosen.length} onClick={downloadChosen}>
              <IconDownload size={16} />{busy ? "Downloading…" : chosen.length ? `Download ${chosen.length.toLocaleString()} selected (${total(chosen)})` : "Selected files are already here"}
            </button>
          : <button className="btn ink lg" disabled={busy || !missing.length} onClick={() => onDownload(missing.map(f => f.path))}>
              <IconDownload size={16} />{busy ? "Downloading…" : !missing.length ? "All downloaded"
                : `Download ${missing.length === files.length ? "all" : "the missing"} ${missing.length.toLocaleString()} (${total(missing)})`}
            </button>}
        <button className="btn lg" onClick={() => setOpen(!open)} aria-expanded={open}>
          {open ? <IconChevronUp size={16} /> : <IconChevronDown size={16} />}{open ? "Hide files" : "Choose files"}
        </button>
        {sel.size > 0 && <button className="linkbtn" onClick={() => setSel(new Set())}>Clear selection ({sel.size.toLocaleString()})</button>}
      </div>

      {open && (
        <div className="flist">
          <div className="fhead">
            <Seg value={filter} options={[["all", "All"], ["missing", `Not downloaded (${missing.length.toLocaleString()})`], ["local", "On this PC"]]}
              onChange={v => { setFilter(v); last.current = null; }} />
            <button className="linkbtn" onClick={() => setSel(new Set([...sel, ...shown.map(f => f.path)]))}>Select these {shown.length.toLocaleString()}</button>
            {frames && <span style={{ display: "flex", gap: 6, alignItems: "center", width: "100%" }}>
              <span className="sub">Or pick frames</span>
              <div className="field m sm" style={{ width: 96 }}><input type="number" placeholder="first" aria-label="First frame" value={from} onChange={e => setFrom(e.target.value)} /></div>
              <span className="sub">to</span>
              <div className="field m sm" style={{ width: 96 }}><input type="number" placeholder="last" aria-label="Last frame" value={to} onChange={e => setTo(e.target.value)} /></div>
              <button className="btn" disabled={from === "" && to === ""} onClick={selectRange}>Select</button>
            </span>}
          </div>
          <div className="frows">
            {shown.map((f, i) => (
              <label key={f.path} className={"frow" + (sel.has(f.path) ? " on" : "")}>
                <input type="checkbox" checked={sel.has(f.path)} onChange={e => toggle(i, (e.nativeEvent as MouseEvent).shiftKey)} />
                <span className="m">{f.path}</span>
                <span className="m muted">{bytes(f.size)}</span>
                <span className={"sub " + (f.local ? "ok" : "muted")}>{f.local ? "✓ On this PC" : "Not downloaded"}</span>
              </label>
            ))}
            {!shown.length && <div className="sub" style={{ padding: 14 }}>Nothing here.</div>}
          </div>
          <div className="sub muted" style={{ padding: "8px 14px" }}>Shift-click selects everything between two files.</div>
        </div>
      )}
    </div>
  );
}

function Video({ run, dest, ready, busy, missing, pull }: {
  run: Run; dest: string; ready: boolean; busy: boolean; missing: RemoteFile[]; pull: (paths: string[]) => Promise<boolean>;
}) {
  const { settings, saveSettings, toast, refreshRuns } = useApp();
  const [fps, setFps] = useState(String(run.fps ?? 24));
  const [warn, setWarn] = useState(false);
  const [never, setNever] = useState(false);
  const [frame, setFrame] = useState(String(run.start ?? 1));
  const [img, setImg] = useState<string | null>(null);
  const join = run.join;
  const joining = join?.state === "running";

  const before = useRef(join?.state);
  useEffect(() => {
    if (before.current === "running" && join?.state === "done") toast(`Video saved to ${join.output}`);
    before.current = join?.state;
  }, [join?.state, join?.output, toast]);

  const start = async (where: "pc" | "cloud") => {
    try { await api(`/runs/${run.id}/join`, { method: "POST", json: { fps: Math.round(+fps) || undefined, dest, where } }); }
    catch (e: any) { toast(e.message, true); }
    refreshRuns();
  };
  const onPc = async () => { if (!missing.length || await pull(missing.map(f => f.path))) start("pc"); };
  const onModal = () => (settings?.warn_cloud_join ? setWarn(true) : start("cloud"));
  const answer = (where: "pc" | "cloud") => {
    setWarn(false);
    if (never) saveSettings({ warn_cloud_join: false });
    where === "pc" ? onPc() : start("cloud");
  };
  const preview = async () => {
    try { const b = await apiBlob(`/runs/${run.id}/preview?frame=${encodeURIComponent(frame)}`); setImg(URL.createObjectURL(b)); }
    catch (e: any) { toast(e.message, true); }
  };

  return (
    <div className="card">
      <div className="h">Make a video</div>
      <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", marginTop: 12 }}>
        <div className="field m sm" style={{ width: 80 }}><input type="number" aria-label="Frames per second" value={fps} onChange={e => setFps(e.target.value)} /></div>
        <span className="sub">fps</span>
        <button className="btn ink" disabled={!ready || busy || joining} onClick={onPc}><IconDeviceDesktop size={16} />Join on this PC</button>
        <button className="btn" disabled={!ready || joining} onClick={onModal}><IconCloud size={16} />Join on Modal</button>
      </div>
      <div className="sub muted" style={{ marginTop: 8 }}>
        {missing.length ? `Join on this PC first downloads the ${missing.length.toLocaleString()} missing frames. It is free.` : "All frames are here. Joining on this PC is free."}
      </div>
      {joining && <div className="sub" style={{ marginTop: 8, display: "flex", gap: 8, alignItems: "center" }}>
        <span className="ring sm" />{join.where === "cloud" ? "Joining on Modal, then downloading the video. This takes a few minutes; you can leave this page." : "Joining on this PC…"}
      </div>}
      {join?.state === "done" && <div className="sub ok" style={{ marginTop: 8, overflowWrap: "anywhere" }}>Saved {join.output}</div>}
      {join?.state === "error" && <div className="sub bad" style={{ marginTop: 8, overflowWrap: "anywhere" }}>{join.error}</div>}

      <div style={{ marginTop: 14, paddingTop: 14, borderTop: "1px solid var(--ln)", display: "flex", gap: 10, alignItems: "center" }}>
        <span className="sub">Preview frame</span>
        <div className="field m sm" style={{ width: 90 }}><input type="number" aria-label="Frame to preview" value={frame} onChange={e => setFrame(e.target.value)} /></div>
        <button className="btn" onClick={preview}>Show</button>
      </div>
      {img && <img src={img} alt={`Frame ${frame}`} style={{ maxWidth: 240, border: "1px solid var(--ln)", borderRadius: 8, display: "block", marginTop: 10 }} />}

      {warn && (
        <Modal title="Joining on your PC is better" small onClose={() => setWarn(false)}>
          <div className="dialog">
            <div>On your computer it is free. On Modal it runs on a cloud CPU (never a GPU), uses a few cents of your credit, can take about 10 minutes for a long animation, and you still download the video afterwards.</div>
            <label className="sub" style={{ display: "flex", gap: 8, alignItems: "center", cursor: "pointer" }}>
              <input type="checkbox" checked={never} onChange={e => setNever(e.target.checked)} />Don't show this again
            </label>
            <div className="actions">
              <button className="btn lg" onClick={() => answer("cloud")}>Join on Modal</button>
              <button className="btn ink lg" autoFocus onClick={() => answer("pc")}>Join on this PC</button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
