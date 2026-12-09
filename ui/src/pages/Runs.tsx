import { ReactNode, useEffect, useRef, useState } from "react";
import { IconAlertCircle, IconBox, IconBrandPython, IconFolderOpen, IconLayoutSidebarLeftCollapse, IconLayoutSidebarLeftExpand, IconNotebook, IconPlayerPlay, IconPlayerStop, IconRefresh, IconRepeat } from "@tabler/icons-react";
import { api, sse } from "../api";
import { Seg } from "../components";
import { useApp } from "../store";
import type { Run, Status } from "../types";
import { basename, dur, isLive, mmss, money, when } from "../util";
import Results from "./Results";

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
  const { runs, stats, selectedRun, selectRun, settings, saveSettings } = useApp();
  const [filter, setFilter] = useState<"all" | "running" | "done" | "failed">("all");
  const hidden = !!settings?.runs_list_hidden;
  const running = runs.filter(r => isLive(r.state)).length;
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
      </div>
      <div style={{ flex: 1, minHeight: 0, display: "grid", gridTemplateColumns: `${hidden ? "54px" : "340px"} minmax(0,1fr)` }}>
        {hidden ? (
          <button className="runstrip" onClick={() => saveSettings({ runs_list_hidden: false })} title="Show recent runs" aria-label="Show recent runs">
            <IconLayoutSidebarLeftExpand size={20} />
            {running > 0 && <span className="livecount m" style={{ margin: 0 }}><span className="dot pulse" />{running}</span>}
            <span className="vtext">Recent runs</span>
          </button>
        ) : (
          <div className="runpanel">
            <div className="runhead">
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                <span className="h">Recent runs</span>
                <button className="iconbtn" onClick={() => saveSettings({ runs_list_hidden: true })} title="Hide recent runs" aria-label="Hide recent runs"><IconLayoutSidebarLeftCollapse size={20} /></button>
              </div>
              <Seg value={filter} options={[["all", "All"], ["running", running ? `Running ${running}` : "Running"], ["done", "Finished"], ["failed", "Failed"]]} onChange={setFilter} />
            </div>
            <div className="runlist">
              {live.length > 0 && <div className="sub muted" style={{ padding: "4px 14px 6px" }}>Live</div>}
              {live.map(item)}
              {old.length > 0 && <div className="sub muted" style={{ padding: "10px 14px 6px" }}>Earlier</div>}
              {old.map(item)}
              {!shown.length && (
                <div style={{ padding: "40px 16px", textAlign: "center" }}>
                  <div className="h">{runs.length ? "No runs match this filter" : "No runs yet"}</div>
                  <div className="sub" style={{ marginTop: 4 }}>{runs.length ? "Switch to All to see every run." : "Start one from New job."}</div>
                </div>
              )}
            </div>
          </div>
        )}
        <div style={{ padding: "22px 24px", overflow: "auto", minWidth: 0 }}>{sel ? <Detail key={sel.id} run={sel} /> : <div className="sub">Select a run.</div>}</div>
      </div>
    </>
  );
}

/** The time now in whole seconds, ticking while `on`: a live timer must not wait for the next status poll. */
function useNow(on: boolean) {
  const [now, setNow] = useState(() => Math.floor(Date.now() / 1000));
  useEffect(() => {
    if (!on) return;
    const t = setInterval(() => setNow(Math.floor(Date.now() / 1000)), 200);
    return () => clearInterval(t);
  }, [on]);
  return now;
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

// `run` is the list's record, re-read every few seconds, so downloads and joins show up here as they happen
function Detail({ run }: { run: Run }) {
  const { toast, ask, startFrom, refreshRuns, selectRun, go } = useApp();
  const [st, setSt] = useState<Status | null>(null);
  const [log, setLog] = useState<string[]>([]);
  const [outputs, setOutputs] = useState<number | null>(null);
  const samples = useRef<{ t: number; done: number }[]>([]);
  const [eta, setEta] = useState<number | null>(null);

  // status: poll while live, once when it ends
  useEffect(() => {
    let stop = false;
    const tick = async () => {
      try {
        const d = await api<Run & { status: Status }>(`/runs/${run.id}`);
        if (stop) return;
        setSt(d.status);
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
  }, [run.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // log stream (also replays the log of a finished run)
  useEffect(() => {
    const ac = new AbortController();
    setLog([]);
    sse(`/runs/${run.id}/events`, (ev, d) => { if (ev === "log") setLog(l => [...l.slice(-299), d.line]); }, ac.signal).catch(() => {});
    return () => ac.abort();
  }, [run.id]);

  const state = st?.state ?? run.state;
  const live = isLive(state);
  const isTest = run.kind === "test";
  const cap = run.max_cost;

  const act = async (fn: () => Promise<unknown>, ok?: string) => { try { await fn(); if (ok) toast(ok); refreshRuns(); } catch (e: any) { toast(e.message, true); } };
  const stop = async () => {
    if (await ask({ title: "Stop this run?", body: "Its GPUs shut down and billing stops. Anything already written is kept.", yes: "Stop run", danger: true }))
      act(() => api(`/runs/${run.id}/cancel`, { method: "POST" }), "Stop requested");
  };
  const repeat = () => act(async () => { const n = await api<Run>(`/runs/${run.id}/repeat`, { method: "POST" }); selectRun(n.id); }, "Started again");
  const open = () => act(() => api(`/runs/${run.id}/open-folder`, { method: "POST" }));

  const now = useNow(live);
  const elapsed = live ? Math.max(0, now - run.started) : st?.elapsed_s ?? (run.finished ? run.finished - run.started : 0);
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
         ["Outputs", outputs != null ? `${outputs} file${outputs === 1 ? "" : "s"}` : "–"]];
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
            Choose GPUs and continue to see the time and cost of the full render.
            {!e.accurate && " Only one frame was timed, so startup and render are not separated."}
          </div>
          <div style={{ marginTop: 10 }}>
            <button className="btn" onClick={() => run.origin && startFrom({ ...run.origin, count: 0 })}>Choose GPUs and continue</button>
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

      {!isTest && !live && (run.mode === "script" || (f?.done ?? 0) > 0) && <Results run={run} onCount={setOutputs} />}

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

