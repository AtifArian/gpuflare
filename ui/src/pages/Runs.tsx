import { ReactNode, useEffect, useRef, useState } from "react";
import { IconAlertCircle, IconBox, IconBrandPython, IconDownload, IconFolderOpen, IconNotebook, IconPlayerPlay, IconPlayerStop, IconRefresh, IconRepeat, IconVideo } from "@tabler/icons-react";
import { api, apiBlob, sse } from "../api";
import { FileBrowser, PathField } from "../components";
import { useApp } from "../store";
import type { Run, Status } from "../types";
import { basename, bytes, dur, isLive, joinPath, mmss, money, when } from "../util";

const BADGE: Record<string, [string, string, string]> = {
  uploading: ["Starting", "var(--fl)", "var(--flb)"], running: ["Running", "var(--fl)", "var(--flb)"],
  done: ["Finished", "var(--ok)", "var(--okb)"], failed: ["Failed", "var(--er)", "var(--erb)"],
  capped: ["Spend cap", "var(--er)", "var(--erb)"], cancelled: ["Stopped", "var(--tx2)", "var(--s2)"],
};
function Badge({ state, test }: { state: string; test?: boolean }) {
  const [label, fg, bg] = BADGE[state] || [state, "var(--tx2)", "var(--s2)"];
  return <span className="badge" style={{ color: fg, background: bg }}>{isLive(state) && <span className="dot pulse" />}{test && state === "done" ? "Test done" : label}</span>;
}
const runName = (r: Run) => basename(r.origin?.entry || r.spec?.entry || r.job);
function RunIcon({ r }: { r: Run }) {
  const Ic = r.kind === "test" ? IconPlayerPlay : r.mode === "blender" ? IconBox : (r.spec?.entry || "").endsWith(".ipynb") ? IconNotebook : IconBrandPython;
  return <Ic size={16} color="var(--tx2)" style={{ marginTop: 1 }} />;
}
const cfg = (r: Run) => r.kind === "test" ? `1× ${r.gpu}, frames #${r.start}–#${r.end}` : `${r.count}× ${r.gpu}`;

export default function Runs() {
  const { runs, stats, selectedRun, selectRun } = useApp();
  const [filter, setFilter] = useState("all");
  const shown = runs.filter(r => filter === "all" || (filter === "running" && isLive(r.state)) || (filter === "done" && r.state === "done") ||
    (filter === "failed" && ["failed", "capped", "cancelled"].includes(r.state)));
  const live = shown.filter(r => isLive(r.state)), old = shown.filter(r => !isLive(r.state));
  useEffect(() => { if (!selectedRun && runs.length) selectRun(runs[0].id); }, [runs, selectedRun, selectRun]);
  const sel = runs.find(r => r.id === selectedRun);

  const item = (r: Run) => (
    <div key={r.id} className={"ri" + (r.id === selectedRun ? " on" : "")} onClick={() => selectRun(r.id)}>
      <RunIcon r={r} />
      <div style={{ minWidth: 0 }}>
        <div className="m" style={{ fontSize: 12.5, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{runName(r)}</div>
        <div className="sub" style={{ marginTop: 2 }}>{cfg(r)}</div>
        <div style={{ marginTop: 8 }}><Badge state={r.state} test={r.kind === "test"} /></div>
      </div>
      <div style={{ textAlign: "right" }}>
        <span className="m t2">{r.cost != null ? money(r.cost) : ""}</span>
        <div className="sub muted" style={{ marginTop: 2 }}>{when(r.started)}</div>
      </div>
    </div>
  );

  return (
    <>
      <div className="top">
        <span className="title">Runs</span>
        <span className="sub">This month <span className="m" style={{ color: "var(--tx)" }}>{money(stats?.month_spend)}</span> on GPUs</span>
        <div className="seg" style={{ marginLeft: "auto" }}>
          {[["all", "All"], ["running", "Running"], ["done", "Finished"], ["failed", "Failed"]].map(([k, l]) => (
            <button key={k} className={filter === k ? "on" : ""} onClick={() => setFilter(k)}>
              {l}{k === "running" && runs.some(r => isLive(r.state)) && <span className="m" style={{ color: "var(--fl)", fontSize: 11 }}>{runs.filter(r => isLive(r.state)).length}</span>}
            </button>
          ))}
        </div>
      </div>
      <div style={{ flex: 1, minHeight: 0, display: "grid", gridTemplateColumns: "360px minmax(0,1fr)" }}>
        <div style={{ borderRight: "1px solid var(--ln)", padding: "16px 12px", display: "flex", flexDirection: "column", gap: 2, overflow: "auto" }}>
          {live.length > 0 && <div className="sub muted" style={{ padding: "4px 14px 6px" }}>Live</div>}
          {live.map(item)}
          {old.length > 0 && <div className="sub muted" style={{ padding: "14px 14px 6px" }}>Earlier</div>}
          {old.map(item)}
          {!shown.length && (
            <div style={{ padding: "40px 16px", textAlign: "center" }}>
              <div className="h">{runs.length ? "No runs match this filter" : "No runs yet"}</div>
              <div className="sub" style={{ marginTop: 4 }}>{runs.length ? "Switch to All to see every run." : "Start one from New job."}</div>
            </div>
          )}
        </div>
        <div style={{ padding: "22px 24px", overflow: "auto", minWidth: 0 }}>{sel ? <Detail key={sel.id} run={sel} /> : <div className="sub">Select a run.</div>}</div>
      </div>
    </>
  );
}

function Stats({ items }: { items: [string, ReactNode, string?, string?][] }) {
  return (
    <div className="stats" style={{ gridTemplateColumns: `repeat(${items.length},1fr)` }}>
      {items.map(([l, v, color, sub]) => (
        <div key={l} className="stat">
          <div className="sl">{l}</div>
          <div className="sv" style={color ? { color } : undefined}>{v}</div>
          {sub && <div className="sub" style={{ marginTop: 2 }}>{sub}</div>}
        </div>
      ))}
    </div>
  );
}

function Detail({ run: listRun }: { run: Run }) {
  const { settings, toast, startFrom, refreshRuns, selectRun, go } = useApp();
  const [run, setRun] = useState<Run>(listRun);
  const [st, setSt] = useState<Status | null>(null);
  const [log, setLog] = useState<string[]>([]);
  const [files, setFiles] = useState<{ count: number; bytes: number; files: { path: string; size: number }[] } | null>(null);
  const samples = useRef<{ t: number; done: number }[]>([]);
  const [eta, setEta] = useState<number | null>(null);

  // status: poll while live, once when it ends
  useEffect(() => {
    let stop = false;
    const tick = async () => {
      try {
        const d = await api<Run & { status: Status }>(`/runs/${listRun.id}`);
        if (stop) return;
        setRun(d); setSt(d.status);
        const f = d.status.frames;
        if (f && f.done != null && isLive(d.status.state)) {
          const now = Date.now() / 1000;
          samples.current = [...samples.current.filter(s => now - s.t < 60), { t: now, done: f.done }];
          const a = samples.current[0], b = samples.current[samples.current.length - 1];
          setEta(b.t > a.t && b.done > a.done ? (f.total - b.done) / ((b.done - a.done) / (b.t - a.t)) : null);
        }
        if (isLive(d.status.state)) setTimeout(tick, 3000);
        else refreshRuns();
      } catch { if (!stop) setTimeout(tick, 5000); }
    };
    tick();
    return () => { stop = true; };
  }, [listRun.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // log stream (also replays the log of a finished run)
  useEffect(() => {
    const ac = new AbortController();
    setLog([]);
    sse(`/runs/${listRun.id}/events`, (ev, d) => { if (ev === "log") setLog(l => [...l.slice(-299), d.line]); }, ac.signal).catch(() => {});
    return () => ac.abort();
  }, [listRun.id]);

  const state = st?.state ?? run.state;
  const live = isLive(state);
  const isTest = run.kind === "test";
  const cap = run.max_cost;
  useEffect(() => {
    if (state === "done" && run.mode === "script" && !isTest) api<any>(`/runs/${run.id}/files`).then(setFiles).catch(() => {});
  }, [state, run.id, run.mode, isTest]);

  const act = async (fn: () => Promise<unknown>, ok?: string) => { try { await fn(); if (ok) toast(ok); refreshRuns(); } catch (e: any) { toast(e.message, true); } };
  const stop = () => act(() => api(`/runs/${run.id}/cancel`, { method: "POST" }), "Stop requested");
  const repeat = () => act(async () => { const n = await api<Run>(`/runs/${run.id}/repeat`, { method: "POST" }); selectRun(n.id); }, "Started again");
  const open = () => act(() => api(`/runs/${run.id}/open-folder`, { method: "POST" }));

  const elapsed = st?.elapsed_s ?? 0;
  const spent = live ? st?.cost_so_far ?? 0 : run.cost ?? st?.cost_final ?? 0;
  const f = st?.frames;
  const btns: ReactNode[] = [];
  if (!live && run.pulled_to) btns.push(<button key="o" className="btn" onClick={open}><IconFolderOpen size={15} />Open output folder</button>);
  if (live) btns.push(<button key="s" className="btn dng" onClick={stop}><IconPlayerStop size={15} />Stop run</button>);
  else if (state === "failed" || state === "capped") btns.push(<button key="r" className="btn" onClick={repeat}><IconRefresh size={15} />Retry run</button>);
  else btns.push(<button key="r" className="btn" onClick={repeat}><IconRepeat size={15} />Repeat run</button>);
  if (!live && run.spec && !isTest) btns.push(<button key="e" className="btn" onClick={() => startFrom(run.spec!)}>Edit and run</button>);

  let stats: [string, ReactNode, string?, string?][];
  const e = run.estimate;
  if (isTest) {
    stats = live || !e || e.error ? [["Frames", `#${run.start}–#${run.end}`], ["Elapsed", mmss(elapsed)], ["Cost", money(spent)]]
      : [["Frames timed", `#${run.start}–#${run.end}`], ["Startup", dur(e.startup_s)], ["Render", `${e.s_per_frame.toFixed(2)}s`, undefined, "per frame"], ["Cost", money(spent)]];
  } else if (run.mode === "blender") {
    const total = f?.total ?? ((run.end ?? 0) - (run.start ?? 0) + 1);
    stats = live
      ? [["Frames saved", <>{(f?.done ?? 0).toLocaleString()}<span className="muted" style={{ fontSize: 13 }}> / {total.toLocaleString()}</span></>],
         ["Elapsed", mmss(elapsed)], ["Spent so far", money(spent), "var(--fl)", `of ${money(cap)} cap`],
         ["Finishes in", eta != null ? "~" + mmss(eta) : "–", undefined, eta != null ? "from current speed" : "measuring…"]]
      : [["Frames saved", <>{(f?.done ?? 0).toLocaleString()}<span className="muted" style={{ fontSize: 13 }}> / {total.toLocaleString()}</span></>],
         ["Duration", dur(elapsed)], ["Cost", money(spent), state === "done" ? "var(--ok)" : undefined, cap ? `${Math.round(spent / cap * 100)}% of cap` : undefined], ["GPUs", `${run.count}× ${run.gpu}`]];
  } else {
    stats = live ? [["Elapsed", mmss(elapsed)], ["Spent so far", money(spent), "var(--fl)", `of ${money(cap)} cap`], ["GPU", run.gpu]]
      : [["Duration", dur(elapsed)], ["Cost", money(spent), state === "done" ? "var(--ok)" : undefined, cap ? `${Math.round(spent / cap * 100)}% of cap` : undefined],
         ["Exit", state === "done" ? "0" : state === "cancelled" ? "Stopped" : "Error", state === "done" ? "var(--ok)" : "var(--er)", state === "done" ? "no errors" : undefined],
         ["Outputs", files ? `${files.count} file${files.count === 1 ? "" : "s"}` : "–"]];
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div style={{ display: "flex", alignItems: "flex-start", gap: 14 }}>
        <div style={{ minWidth: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <span className="m" style={{ fontSize: 20, fontWeight: 500, letterSpacing: "-.02em" }}>{runName(run)}</span>
            <Badge state={state} test={isTest} />
          </div>
          <div className="sub" style={{ marginTop: 4 }}>{cfg(run)}, {when(run.started).toLowerCase()}{isTest ? ", test render" : ""}</div>
        </div>
        <div style={{ marginLeft: "auto", display: "flex", gap: 8, flexWrap: "wrap", justifyContent: "flex-end" }}>{btns}</div>
      </div>

      <Stats items={stats} />
      {run.mode === "blender" && !isTest && f && f.done != null && (
        <div className="bar" style={{ height: 8 }}><i style={{ width: `${f.done / Math.max(f.total, 1) * 100}%`, background: state === "done" ? "var(--ok)" : "var(--fl)" }} /></div>
      )}

      {(state === "failed" || state === "capped") && run.error && (
        <div className="card" style={{ borderColor: "rgba(200,50,58,.3)", background: "var(--erb)" }}>
          <div style={{ display: "flex", gap: 10, alignItems: "center", color: "var(--er)", fontWeight: 600 }}><IconAlertCircle size={18} />{run.error.message}</div>
          <div className="sub" style={{ margin: "8px 0 0 28px", color: "var(--tx)" }}>
            {run.error.code === "capped" ? "Raise the spend cap or use more GPUs, then retry. Anything already saved is kept."
              : run.error.code === "preflight" ? "Fix this in your file, then start a new job. Nothing was uploaded or billed."
              : "The log below shows what happened. Fix the cause, then retry."}
          </div>
        </div>
      )}
      {run.warnings && run.warnings.length > 0 && live && (
        <div className="card" style={{ background: "var(--wnb)", borderColor: "rgba(214,140,20,.3)" }}>
          {run.warnings.map(w => <div key={w} className="sub" style={{ color: "var(--tx)" }}>{w}</div>)}
        </div>
      )}

      {isTest && state === "done" && e && !e.error && (
        <div className="card">
          <div className="h">Used for the estimate</div>
          <div className="sub" style={{ marginTop: 4 }}>
            Measured on {e.gpu}: {dur(e.startup_s)} startup{e.breakdown ? ` (${dur(e.breakdown.cold_start_s)} cold start, ${dur(e.breakdown.load_and_compile_s ?? 0)} loading and compiling)` : ""} and {e.s_per_frame.toFixed(2)}s per frame.
            For the full {e.projected.frames.toLocaleString()} frames on {e.projected.containers} GPU{e.projected.containers === 1 ? "" : "s"}: about {dur(e.projected.seconds_per_container)} and {money(e.projected.cost_low)} to {money(e.projected.cost_high)} (GPU only, approximate).
            {!e.accurate && " Only one frame was timed, so startup and render are not separated."}
          </div>
          <div style={{ marginTop: 10 }}>
            <button className="btn" onClick={() => run.origin && startFrom(run.origin)}>Continue with this job</button>
          </div>
        </div>
      )}
      {isTest && state === "done" && e?.error && <div className="card bad">{e.error}</div>}

      {run.mode === "blender" && !isTest && st?.chunks && (
        <div className="card" style={{ padding: "16px 20px" }}>
          <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 8 }}><span className="h">GPUs</span><span className="sub">One chunk of frames per container</span></div>
          {st.chunks.map(c => {
            const col = c.state === "done" ? "var(--ok)" : c.state === "starting" ? "var(--ln2)" : c.state === "failed" || c.state === "capped" ? "var(--er)" : "var(--fl)";
            const label = { starting: "Cold start", rendering: "Rendering", done: "Done", failed: "Failed", capped: "Spend cap", stopped: "Stopped" }[c.state] ?? c.state;
            return (
              <div key={c.index} className="lr">
                <span className="sub">GPU {c.index + 1}</span><span className="m t2">{c.start}–{c.end}</span>
                <div className="bar"><i style={{ width: `${(c.done ?? 0) / c.total * 100}%`, background: col }} /></div>
                <span className="m" style={{ textAlign: "right" }}>{c.done ?? "–"}/{c.total}</span>
                <span className="sub" style={{ textAlign: "right", color: c.state === "done" ? "var(--ok)" : c.state === "starting" ? "var(--tx3)" : undefined }}>{label}</span>
              </div>
            );
          })}
        </div>
      )}

      {state === "done" && run.mode === "script" && !isTest && files && files.count > 0 && (
        <div className="card">
          <div className="h" style={{ marginBottom: 8 }}>Output files</div>
          {files.files.slice(0, 30).map(x => (
            <div key={x.path} style={{ display: "flex", justifyContent: "space-between", padding: "8px 0", borderTop: "1px solid var(--ln)" }}>
              <span className="m">{x.path}</span><span className="m muted">{bytes(x.size)}</span>
            </div>
          ))}
          {files.count > 30 && <div className="sub" style={{ paddingTop: 8 }}>and {files.count - 30} more</div>}
        </div>
      )}

      {!isTest && ["done", "cancelled", "capped", "failed"].includes(state) && (run.mode === "script" ? state === "done" || !!files : (f?.done ?? 0) > 0) && (
        <Download run={run} defaultDest={settings?.output_folder ? joinPath(settings.output_folder, run.job) : `gpuflare-out/${run.job}`} onDone={() => refreshRuns()} />
      )}

      <div className="card" style={{ padding: "14px 20px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 8 }}>
          <span className="h">Log</span>
          <span className="sub">{live ? (state === "uploading" ? "Waiting for the run to start" : "Latest lines from all containers") : log.length ? "Replayed from Modal" : "Loading the log…"}</span>
        </div>
        <LogBox lines={log} />
      </div>
      {live && <div className="sub muted">GPU cost only. CPU and memory are billed by Modal on top, and the figures are approximate. <a href="#" onClick={e => { e.preventDefault(); go("doctor"); }} style={{ color: "inherit" }}>Setup and billing</a></div>}
    </div>
  );
}

function LogBox({ lines }: { lines: string[] }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { if (ref.current) ref.current.scrollTop = ref.current.scrollHeight; }, [lines]);
  return <div ref={ref} className="logbox">{lines.length ? lines.join("\n") : "…"}</div>;
}

function Download({ run, defaultDest, onDone }: { run: Run; defaultDest: string; onDone: () => void }) {
  const { toast } = useApp();
  const [dest, setDest] = useState(run.pulled_to ? run.pulled_to.replace(/[\\/](frames|results)$/, "") : defaultDest);
  const [browse, setBrowse] = useState(false);
  const [prog, setProg] = useState<{ files_done: number; files_total: number; bytes_done: number; bytes_total: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const [frame, setFrame] = useState(String(run.start ?? 1));
  const [img, setImg] = useState<string | null>(null);
  const [fps, setFps] = useState(String(run.fps ?? 24));

  const pull = async () => {
    setBusy(true); setProg(null);
    try {
      await api(`/runs/${run.id}/pull`, { method: "POST", json: { dest } });
      await sse(`/runs/${run.id}/pull/events`, (ev, d) => {
        if (ev === "pull_progress") setProg(d);
        if (ev === "pull_done") { toast(`Downloaded to ${d.dest}`); onDone(); }
        if (ev === "pull_error") toast(d.message, true);
      });
    } catch (e: any) { toast(e.message, true); }
    setBusy(false);
  };
  const preview = async () => {
    try { const b = await apiBlob(`/runs/${run.id}/preview?frame=${encodeURIComponent(frame)}`); setImg(URL.createObjectURL(b)); }
    catch (e: any) { toast(e.message, true); }
  };
  const join = async () => {
    try { await api(`/runs/${run.id}/join`, { method: "POST", json: { fps: Math.round(+fps) || undefined } }); toast("Joining on this computer…"); onDone(); }
    catch (e: any) { toast(e.message, true); }
  };
  return (
    <div className="card">
      <div className="h">Download results</div>
      <div className="sub" style={{ margin: "2px 0 10px" }}>{run.pulled_to ? `Downloaded to ${run.pulled_to}. Files already there are skipped.` : "Saves to this computer. Files already there are skipped, so you can resume."}</div>
      <div style={{ display: "flex", gap: 8 }}>
        <PathField value={dest} onChange={setDest} onBrowse={() => setBrowse(true)} />
        <button className="btn ink lg" disabled={busy || !dest.trim()} onClick={pull}><IconDownload size={15} />{busy ? "Downloading…" : run.pulled_to ? "Download again" : "Download"}</button>
      </div>
      {prog && <div style={{ marginTop: 10 }}>
        <div className="bar"><i style={{ width: `${prog.bytes_done / Math.max(prog.bytes_total, 1) * 100}%`, background: "var(--fl)" }} /></div>
        <div className="sub m" style={{ marginTop: 4 }}>{prog.files_done}/{prog.files_total} files, {bytes(prog.bytes_done)} of {bytes(prog.bytes_total)}</div>
      </div>}
      {run.mode === "blender" && (
        <div style={{ marginTop: 14, paddingTop: 14, borderTop: "1px solid var(--ln)" }}>
          <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
            <span className="sub">Preview frame</span>
            <div className="field m sm" style={{ width: 90 }}><input type="number" value={frame} onChange={e => setFrame(e.target.value)} /></div>
            <button className="btn" onClick={preview}>Show</button>
            <span style={{ flex: 1 }} />
            <span className="sub">Video at</span>
            <div className="field m sm" style={{ width: 64 }}><input type="number" value={fps} onChange={e => setFps(e.target.value)} /></div>
            <span className="sub">fps</span>
            <button className="btn" disabled={!run.pulled_to || run.join?.state === "running"} onClick={join}><IconVideo size={15} />Join into mp4 on this PC</button>
          </div>
          {run.join && <div className={"sub " + (run.join.state === "error" ? "bad" : "")} style={{ marginTop: 6 }}>
            {run.join.state === "running" ? "Joining…" : run.join.state === "done" ? `Saved ${run.join.output}` : run.join.error}</div>}
          {!run.pulled_to && <div className="sub muted" style={{ marginTop: 6 }}>Joining runs on your computer with ffmpeg, never on cloud GPUs. Download the frames first.</div>}
          {img && <img src={img} alt={`Frame ${frame}`} style={{ maxWidth: 240, border: "1px solid var(--ln)", borderRadius: 8, display: "block", marginTop: 10 }} />}
        </div>
      )}
      {browse && <FileBrowser title="Choose a download folder" mode="dir" start={dest} onPick={p => { setDest(p); setBrowse(false); }} onClose={() => setBrowse(false)} />}
    </div>
  );
}
