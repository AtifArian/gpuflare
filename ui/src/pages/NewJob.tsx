import { ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  IconAlertTriangle, IconArrowLeft, IconArrowNarrowRight, IconArrowRight, IconBolt, IconBox, IconBrandPython, IconCheck, IconCoin,
  IconInfoCircle, IconNotebook, IconScale, IconUpload,
} from "@tabler/icons-react";
import { api, ApiError } from "../api";
import { FileBrowser, PathField, Pill } from "../components";
import { useApp } from "../store";
import { Advanced, Callout, GpuCount, GpuSplit, GpuTable, Review, TestCard, Tile } from "./wizard";
import { emptyJob, EstimateTable, Inspect, Job, JobType, Preflight, Run, TableRow } from "../types";
import { basename, bytes, dirname, dur, isLive, kaggleHandle, money, splitFrames, when } from "../util";

type Pri = "cost" | "balanced" | "fast";
const TYPES: Record<JobType, { n: string; icon: typeof IconBox; d: string; steps: string[] }> = {
  blender: { n: "Blender render", icon: IconBox, d: "Render animation frames from a .blend file, split across GPUs.", steps: ["Job type", "Scene", "Frames", "Compute", "Review"] },
  py: { n: "Python script", icon: IconBrandPython, d: "Run a .py file with its requirements.txt on a GPU.", steps: ["Job type", "Script", "Inputs", "Compute", "Review"] },
  kaggle: { n: "Kaggle notebook", icon: IconNotebook, d: "Run an .ipynb notebook. Datasets come from a folder on this computer.", steps: ["Job type", "Notebook", "Inputs", "Compute", "Review"] },
};
const PRI: Record<Pri, { n: string; icon: typeof IconCoin; d: string }> = {
  cost: { n: "Lowest cost", icon: IconCoin, d: "Cheapest GPU for this job" },
  balanced: { n: "Balanced", icon: IconScale, d: "Good speed at a fair price" },
  fast: { n: "Fastest", icon: IconBolt, d: "Finishes soonest, costs more" },
};
const EXTS: Record<JobType, string[]> = { blender: [".blend"], py: [".py"], kaggle: [".ipynb", ".py"] };

export default function NewJob() {
  const { settings, runs, seed, go, selectRun, toast, refreshRuns } = useApp();
  const [type, setType] = useState<JobType | null>(null);
  const [pri, setPri] = useState<Pri | null>(null);
  const [step, setStep] = useState(0);
  const [maxs, setMaxs] = useState(0);
  const [job, setJob] = useState<Job>(emptyJob());
  const [sel, setSel] = useState<string | null>(null);
  const [auto, setAuto] = useState(false);
  const [recheck, setRecheck] = useState(0);        // bumps when the chosen file may have been edited
  const checked = useRef("");
  const [info, setInfo] = useState<Inspect | null>(null);
  const [inspecting, setInspecting] = useState(false);
  const [table, setTable] = useState<EstimateTable | null>(null);
  const [pf, setPf] = useState<Preflight | null>(null);
  const [test, setTest] = useState<Run | null>(null);
  const [testing, setTesting] = useState(false);
  const [browse, setBrowse] = useState<null | "entry" | "data" | "req">(null);
  const [launching, setLaunching] = useState(false);
  const scenePrefilled = useRef("");
  const seedUsed = useRef<Job | null>(null);
  const fileIn = useRef<HTMLInputElement>(null);

  const isBl = type === "blender";
  const mode = isBl ? "blender" : "script";
  const set = (p: Partial<Job>) => setJob(j => ({ ...j, ...p }));
  const limit = settings?.gpu_limit ?? 10;

  const reset = useCallback(() => {
    setType(null); setPri(null); setStep(0); setMaxs(0); setSel(null); setAuto(false); setInfo(null); setPf(null); setTest(null);
    scenePrefilled.current = "";
    setJob({ ...emptyJob(), max_cost: settings?.default_cap ?? 5 });
  }, [settings?.default_cap]);
  useEffect(() => { if (settings && !job.entry && !type) setJob(j => ({ ...j, max_cost: settings.default_cap })); }, [settings?.default_cap]); // eslint-disable-line react-hooks/exhaustive-deps

  // load a job from "Repeat", "Edit and run" or a job.toml file: straight to review
  const load = useCallback((j: Job) => {
    const t: JobType = j.mode === "blender" ? "blender" : j.entry.toLowerCase().endsWith(".ipynb") ? "kaggle" : "py";
    scenePrefilled.current = j.entry;
    setType(t); setPri(pri ?? settings?.priority ?? "balanced"); setJob({ ...emptyJob(), ...j, project: "" }); setSel(j.gpu); setAuto(false);
    setMaxs(j.count ? 4 : 3); setStep(j.count ? 4 : 3); setTest(null);
  }, [pri, settings?.priority]);
  useEffect(() => { if (seed && seed !== seedUsed.current) { seedUsed.current = seed; load(seed); } }, [seed, load]);

  // the user edits the file elsewhere and comes back: look at it again
  useEffect(() => {
    const again = () => setRecheck(n => n + 1);
    window.addEventListener("focus", again);
    return () => window.removeEventListener("focus", again);
  }, []);

  // inspect the chosen file
  useEffect(() => {
    if (!type || !job.entry.trim()) { setInfo(null); checked.current = ""; return; }
    const key = type + job.entry;
    if (checked.current !== key) setInspecting(true);          // a re-check of the same file is silent
    checked.current = key;
    const t = setTimeout(async () => {
      try {
        const r = await api<Inspect>("/inspect", { method: "POST", json: { mode, entry: job.entry.trim() } });
        setInfo(r);
        if (r.ok && type === "blender" && scenePrefilled.current !== job.entry && r.frame_start != null) {
          scenePrefilled.current = job.entry;
          set({ frame_start: r.frame_start, frame_end: r.frame_end!, fps: r.fps ?? 24 });
        }
        if (r.ok && type !== "blender" && !job.requirements && r.requirements) set({ requirements: r.requirements });
      } catch (e: any) { setInfo({ ok: false, errors: [e.message], warnings: [] }); }
      setInspecting(false);
    }, 350);
    return () => clearTimeout(t);
  }, [type, job.entry, recheck]); // eslint-disable-line react-hooks/exhaustive-deps

  // GPU table (prices always; times and costs only when measured)
  const tableKey = [type, job.entry, job.frame_start, job.frame_end, job.count, job.min_chunk, test?.state === "done"].join("|");
  useEffect(() => {
    if (!type) { setTable(null); return; }
    const t = setTimeout(() => {
      api<EstimateTable>("/jobs/estimate", { method: "POST", json: { mode, entry: job.entry.trim(), frame_start: job.frame_start, frame_end: Math.max(job.frame_end, job.frame_start), count: job.count || 1, min_chunk: job.min_chunk } })
        .then(setTable).catch(() => {});
    }, 250);
    return () => clearTimeout(t);
  }, [tableKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // choose the starting GPU from the priority (and keep it when the user picks one by hand)
  useEffect(() => { if (table && pri && (auto || sel == null)) { setSel(table.rank[pri]); setAuto(true); } }, [table, pri]); // eslint-disable-line react-hooks/exhaustive-deps

  const frames = Math.max(job.frame_end - job.frame_start + 1, 1);
  const ranges = useMemo(() => (isBl ? splitFrames(job.frame_start, Math.max(job.frame_end, job.frame_start), job.count, job.min_chunk) : []), [isBl, job.frame_start, job.frame_end, job.count, job.min_chunk]);
  const gpuCount = isBl ? job.count : 1;                     // 0 = not chosen yet
  const noCount = isBl && !job.count;
  const row: TableRow | undefined = table?.rows.find(r => r.name === sel);
  const estHi = row?.cost_high ?? null;

  const payload = (): Job => ({
    ...job, mode, gpu: sel ?? job.gpu, count: gpuCount || 1, entry: job.entry.trim(),    // a test render needs no count
    project: isBl ? "" : job.project, requirements: isBl ? "" : job.requirements, data: isBl ? "" : job.data,
  });

  // free pre-run check when entering review (and when the job changes while there)
  useEffect(() => {
    if (step !== 4 || !type) return;
    const t = setTimeout(() => api<Preflight>("/jobs/preflight", { method: "POST", json: payload() }).then(setPf).catch(e => setPf({ ok: false, errors: [e.message], warnings: [], detected: {} })), 200);
    return () => clearTimeout(t);
  }, [step, sel, job, recheck]); // eslint-disable-line react-hooks/exhaustive-deps

  // test render: start, then follow it
  const startTest = async () => {
    try {
      const r = await api<Run>("/jobs/test-render", { method: "POST", json: payload() });
      setTest(r); setTesting(true); refreshRuns();
    } catch (e: any) { toast(e.message, true); }
  };
  const stopTest = async () => { if (test) try { await api(`/runs/${test.id}/cancel`, { method: "POST" }); } catch (e: any) { toast(e.message, true); } };
  useEffect(() => { setTest(t => (t && t.spec?.entry !== job.entry.trim() ? null : t)); setTesting(false); }, [job.entry]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!testing || !test) return;
    const t = setInterval(async () => {
      try {
        const d = await api<Run>(`/runs/${test.id}`);
        setTest(d);
        if (!isLive(d.state)) { setTesting(false); refreshRuns(); }
      } catch { /* keep polling */ }
    }, 3000);
    return () => clearInterval(t);
  }, [testing, test?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const goStep = (n: number) => { setStep(n); setMaxs(m => Math.max(m, n)); };
  const steps = type ? TYPES[type].steps : TYPES.blender.steps;
  const needTest = isBl && !!settings?.always_test && test?.state !== "done";
  const blocked = !pf ? "Checking…" : !pf.ok ? pf.errors[0] : needTest ? "Run a test on the Compute step first (you turned this on in Settings)" : !sel ? "Pick a GPU" : noCount ? "Choose how many GPUs on the Compute step" : "";
  const needHold = (estHi ?? job.max_cost) > (settings?.hold_over ?? 1);

  const launch = async () => {
    if (launching || blocked) return;
    setLaunching(true);
    try {
      const r = await api<Run>("/jobs", { method: "POST", json: payload() });
      await refreshRuns(); selectRun(r.id); go("runs"); reset();
    } catch (e: any) { toast(e instanceof ApiError ? e.message : String(e), true); }
    setLaunching(false);
  };

  const saveToml = async () => {
    try {
      const r = await api<{ toml: string }>("/jobs/toml", { method: "POST", json: payload() });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([r.toml], { type: "text/plain" }));
      a.download = "job.toml"; a.click(); URL.revokeObjectURL(a.href);
    } catch (e: any) { toast(e.message, true); }
  };
  const loadToml = async (f: File) => {
    try { load(await api<Job>("/jobs/parse", { method: "POST", json: { toml: await f.text() } })); toast("Loaded " + f.name); }
    catch (e: any) { toast(e.message, true); }
  };

  /* ---------- hold to launch ---------- */
  const holdRef = useRef<{ t: number | null; done: boolean }>({ t: null, done: false });
  const [holding, setHolding] = useState(false);
  const startHold = () => {
    if (blocked || launching) return;
    if (!needHold) { launch(); return; }
    holdRef.current.done = false; setHolding(true);
    holdRef.current.t = window.setTimeout(() => { holdRef.current.done = true; setHolding(false); launch(); }, 1000);
  };
  const endHold = () => { if (holdRef.current.t) clearTimeout(holdRef.current.t); holdRef.current.t = null; setHolding(false); };
  useEffect(() => {
    if (step !== 4) return;
    const dn = (e: KeyboardEvent) => { if (e.ctrlKey && e.key === "Enter" && !e.repeat) { e.preventDefault(); startHold(); } };
    const up = (e: KeyboardEvent) => { if (e.key === "Enter" || e.key === "Control") endHold(); };
    window.addEventListener("keydown", dn); window.addEventListener("keyup", up);
    return () => { window.removeEventListener("keydown", dn); window.removeEventListener("keyup", up); };
  }); // re-bind every render so the handlers see current state

  const canContinue = (): string => {
    if (step === 0) return !type ? "Choose what you want to run" : !pri ? "Pick what matters most to continue" : "";
    if (step === 1) return !job.entry.trim() ? "Choose a file to continue" : inspecting ? "Checking the file…" : info && !info.ok ? info.errors[0] : !info ? "Checking the file…" : "";
    if (step === 2 && !isBl && job.data.includes("kaggle.com/") && !kaggleHandle(job.data)) return "Use a Kaggle dataset link, or a folder";
    if (step === 2 && isBl && job.frame_end < job.frame_start) return "The last frame must not be before the first";
    if (step === 3 && noCount) return "Choose how many GPUs to continue";
    return "";
  };
  const next = () => { if (!canContinue() && step < 4) goStep(step + 1); };
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (e.key === "Enter" && !e.ctrlKey && !e.defaultPrevented && !el.closest("input, textarea, button, select") && !browse) next();
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  });

  /* ---------- pieces ---------- */
  const rec = runs.filter(r => r.kind === "run" && r.state === "done" && r.spec).slice(0, 2);
  const preview = (p: Pri) => {
    const n = table?.rank[p]; const r = table?.rows.find(x => x.name === n);
    if (!r) return "";
    return r.minutes != null ? `${r.name}, ~$${((r.cost_low! + r.cost_high!) / 2).toFixed(2)}, ${r.minutes.toFixed(1)} min` : `${r.name}, $${r.usd_per_hour.toFixed(2)}/h per GPU`;
  };

  const body = (): ReactNode => {
    if (step === 0) return (
      <>
        <div className="q">What do you want to run?</div>
        <div className="sub" style={{ marginTop: 4, fontSize: 13 }}>Pick one to set up the next steps. You can change it later.</div>
        <div className="row3" style={{ marginTop: 20 }}>
          {(Object.keys(TYPES) as JobType[]).map(k => { const t = TYPES[k]; return (
            <button key={k} className={"tile" + (type === k ? " on" : "")} onClick={() => { if (type !== k) { setType(k); setMaxs(0); setInfo(null); setPf(null); set({ mode: k === "blender" ? "blender" : "script", entry: "", count: k === "blender" ? 0 : 1 }); scenePrefilled.current = ""; } }}>
              <span className="tick" /><span className="ico"><t.icon size={18} /></span>
              <span><span style={{ display: "block", fontWeight: 600, fontSize: 14.5 }}>{t.n}</span><span className="sub" style={{ display: "block", marginTop: 3, lineHeight: 1.45 }}>{t.d}</span></span>
            </button>); })}
        </div>
        {type ? (
          <>
            <div className="q2" style={{ marginTop: 26 }}>What matters most for this job?</div>
            <div className="sub" style={{ margin: "3px 0 12px" }}>Sets your starting GPU. You can still change it in Compute.</div>
            <div className="row3">
              {(Object.keys(PRI) as Pri[]).map(k => { const p = PRI[k]; return (
                <button key={k} className={"opt" + (pri === k ? " on" : "")} onClick={() => { setPri(k); setAuto(true); if (table) setSel(table.rank[k]); }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 600 }}><p.icon size={16} color={pri === k ? "var(--fl)" : "var(--tx2)"} />{p.n}</div>
                  <div className="sub" style={{ marginTop: 3 }}>{p.d}</div>
                  <div className="m t2" style={{ marginTop: 8 }}>{preview(k)}</div>
                </button>); })}
            </div>
          </>
        ) : (
          <>
            <div className="q2" style={{ marginTop: 28 }}>Or repeat a recent job</div>
            <div className="sub" style={{ margin: "3px 0 12px" }}>Same file and settings, straight to review.</div>
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              {rec.map(r => (
                <div key={r.id} className="rec" onClick={() => load(r.spec!)}>
                  {r.mode === "blender" ? <IconBox size={16} color="var(--tx2)" /> : <IconBrandPython size={16} color="var(--tx2)" />}
                  <span className="m" style={{ color: "var(--tx)" }}>{basename(r.spec!.entry)}</span><span className="m">{r.count}× {r.gpu}</span>
                  <span className="m">{money(r.cost)}</span><span className="sub">{when(r.started)}</span>
                  <span className="sub" style={{ color: "var(--tx)" }}>Repeat<IconArrowRight size={13} style={{ marginLeft: 4, verticalAlign: -2 }} /></span>
                </div>))}
              {!rec.length && <div className="sub">Finished jobs show up here.</div>}
            </div>
            <div style={{ marginTop: 18 }}>
              <button className="btn" onClick={() => fileIn.current?.click()}><IconUpload size={15} />Load a job.toml…</button>
              <span className="sub" style={{ marginLeft: 10 }}>The same file the <span className="m">gpuflare</span> command line uses.</span>
            </div>
          </>
        )}
      </>
    );

    if (step === 1) {
      const nb = type === "kaggle";
      return (
        <>
          <div className="q">{isBl ? "Which scene?" : `Which ${nb ? "notebook" : "script"}?`}</div>
          <div className="sub" style={{ margin: "4px 0 20px", fontSize: 13 }}>{isBl ? "gpuflare reads the file on this computer to check it before upload." : "gpuflare works out what to send and what to install. Pick the file and continue."}</div>
          <PathField value={job.entry} onChange={v => set({ entry: v, project: "" })} placeholder={isBl ? "C:\\Projects\\scenes\\scene.blend" : nb ? "C:\\Projects\\kaggle\\train.ipynb" : "C:\\Projects\\ml\\train.py"} onBrowse={() => setBrowse("entry")} />
          {job.entry.trim() && inspecting && <div className="sub" style={{ marginTop: 12 }}>Checking…</div>}
          {info && !inspecting && (
            <>
              {info.errors.length > 0 && <div style={{ marginTop: 12 }}>{info.errors.map(e => <div key={e} className="bad" style={{ display: "flex", gap: 8, alignItems: "center" }}><IconAlertTriangle size={15} />{e}</div>)}</div>}
              {info.ok && isBl && (
                <>
                  <div style={{ display: "flex", gap: 6, marginTop: 12, flexWrap: "wrap" }}>
                    <Pill>Blender <span className="m" style={{ color: "var(--tx)" }}>{info.blender_version}</span></Pill>
                    {info.resolution && <Pill><span className="m" style={{ color: "var(--tx)" }}>{info.resolution[0]} × {info.resolution[1]}</span></Pill>}
                    {info.engine && <Pill>{info.engine}</Pill>}
                    {info.scene_checked && (info.unpacked?.length ? <Pill kind="warn"><IconAlertTriangle size={13} />{info.unpacked.length} unpacked file{info.unpacked.length === 1 ? "" : "s"}</Pill> : <Pill kind="ok"><IconCheck size={13} />All textures packed</Pill>)}
                    {!info.scene_checked && <Pill kind="warn"><IconInfoCircle size={13} />Scene not checked</Pill>}
                  </div>
                  <div style={{ marginTop: 16, display: "flex", flexDirection: "column", gap: 8 }}>
                    {!!info.unpacked?.length && <Callout kind="warn" title={`${info.unpacked.length} image file${info.unpacked.length === 1 ? " is" : "s are"} not inside the .blend`}>They would render pink: {info.unpacked.slice(0, 3).map(basename).join(", ")}{info.unpacked.length > 3 ? "…" : ""}. In Blender: File, External Data, Pack Resources, then save.</Callout>}
                    {info.warnings.map(w => <Callout key={w}>{w}</Callout>)}
                    {!info.unpacked?.length && !info.warnings.length && <Callout kind="ok" title="This scene is ready for the cloud">gpuflare opened it with the Blender on your computer and found nothing to fix.</Callout>}
                  </div>
                </>
              )}
              {info.ok && !isBl && (
                <>
                  <div style={{ display: "flex", gap: 6, marginTop: 12, flexWrap: "wrap" }}>
                    <Pill>Python <span className="m" style={{ color: "var(--tx)" }}>{info.python}</span> in the cloud</Pill>
                    <Pill>{basename(job.entry)} <span className="m" style={{ color: "var(--tx)" }}>{bytes(info.size_bytes ?? 0)}</span></Pill>
                  </div>
                  <div style={{ marginTop: 16, display: "flex", flexDirection: "column", gap: 8 }}>
                    <Callout kind="ok" title={info.sends?.length ? `Sending your code and ${info.sends.length} file${info.sends.length === 1 ? "" : "s"} it uses` : "Only your code is sent"}>
                      {info.sends?.length ? `${info.sends.slice(0, 6).join(", ")}${info.sends.length > 6 ? "…" : ""} (${bytes(info.sends_bytes ?? 0)}). ` : ""}
                      {info.notebook ? "Saved outputs in the notebook are left out, so there is no need to clear them. " : ""}Nothing else in the folder is uploaded.
                    </Callout>
                    <Callout kind="ok" title={info.requirements ? "Packages come from your requirements.txt" : info.packages?.length ? "Packages are installed for you" : "No extra packages needed"}>
                      {!info.requirements && !!info.packages?.length && info.packages.join(", ")}
                    </Callout>
                    {!info.requirements && !!info.unknown_imports?.length && <Callout kind="warn" title={`Not sure which package provides: ${info.unknown_imports.join(", ")}`}>If the run fails on that import, add a requirements.txt on the next step.</Callout>}
                    {info.warnings.map(w => <Callout key={w}>{w}</Callout>)}
                  </div>
                </>
              )}
            </>
          )}
        </>
      );
    }

    if (step === 2) {
      if (isBl) {
        const seconds = frames / (job.fps || 24);
        const whole = info?.frame_start != null && job.frame_start === info.frame_start && job.frame_end === info.frame_end;
        return (
          <>
            <div className="q">Which frames?</div>
            <div className="sub" style={{ margin: "4px 0 20px", fontSize: 13 }}>Choose what to render. Next you pick the GPUs that share the work.</div>
            {info?.frame_start != null && (
              <div className="row3" style={{ marginBottom: 20 }}>
                <button type="button" className={"opt" + (whole ? " on" : "")} onClick={() => set({ frame_start: info.frame_start!, frame_end: info.frame_end! })}>
                  <div style={{ fontWeight: 600 }}>Whole animation</div><div className="sub">Frames {info.frame_start}–{info.frame_end}, as saved in the file</div></button>
                <button type="button" className={"opt" + (!whole && job.frame_end - job.frame_start === 29 ? " on" : "")} onClick={() => set({ frame_start: info.frame_start!, frame_end: Math.min(info.frame_start! + 29, info.frame_end!) })}>
                  <div style={{ fontWeight: 600 }}>Short preview</div><div className="sub">The first 30 frames, to check the look cheaply</div></button>
                <button type="button" className={"opt" + (job.frame_start === job.frame_end ? " on" : "")} onClick={() => set({ frame_end: job.frame_start })}>
                  <div style={{ fontWeight: 600 }}>Single frame</div><div className="sub">One still image</div></button>
              </div>
            )}
            <div style={{ display: "flex", alignItems: "flex-end", gap: 12 }}>
              <label style={{ display: "flex", flexDirection: "column", gap: 6 }}><span className="sub">First frame</span>
                <div className="field m" style={{ width: 130 }}><input type="number" value={job.frame_start} onChange={e => set({ frame_start: Math.floor(+e.target.value) })} /></div></label>
              <IconArrowNarrowRight size={16} color="var(--tx3)" style={{ marginBottom: 10 }} />
              <label style={{ display: "flex", flexDirection: "column", gap: 6 }}><span className="sub">Last frame</span>
                <div className="field m" style={{ width: 130 }}><input type="number" value={job.frame_end} onChange={e => set({ frame_end: Math.floor(+e.target.value) })} /></div></label>
            </div>
            <div className="block">
              <div style={{ fontSize: 26, fontWeight: 600, letterSpacing: "-.02em" }}>{frames.toLocaleString()} frame{frames === 1 ? "" : "s"}</div>
              <div className="sub">{frames === 1 ? "A single image." : `${dur(seconds)} of video at ${job.fps} fps. You get one PNG image per frame.`}</div>
            </div>
          </>
        );
      }
      return (
        <>
          <div className="q">Inputs and output</div>
          <div className="sub" style={{ margin: "4px 0 20px", fontSize: 13 }}>Where data comes from and where results go. Your script sees <span className="m">/data</span>, <span className="m">/results</span> and <span className="m">/ckpt</span>.</div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6, marginBottom: 14 }}><span className="sub">Data (optional): a Kaggle dataset link, or a folder on this computer</span>
            <PathField value={job.data} onChange={v => set({ data: v })} placeholder="https://www.kaggle.com/datasets/owner/name" onBrowse={() => setBrowse("data")} />
            {kaggleHandle(job.data)
              ? <Callout kind="ok" title={`Kaggle dataset ${kaggleHandle(job.data)}`}>Downloaded straight into the cloud, not through your computer, and kept for next time. Your code finds it in <span className="m">/data</span> and <span className="m">/kaggle/input/{kaggleHandle(job.data)!.split("/")[1]}</span>.</Callout>
              : job.data.includes("kaggle.com/")
                ? <Callout kind="bad" title="This Kaggle link can't be used">Use a dataset link (kaggle.com/datasets/owner/name). Competition data needs a Kaggle sign-in: download it, unzip it and choose that folder.</Callout>
                : <span className="sub muted">Paste a public dataset's link and no Kaggle account is needed. A folder is uploaded once and only re-sent when it changes.</span>}</div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6, marginBottom: 14 }}><span className="sub">requirements.txt (optional: without it, packages your code imports are installed)</span>
            <PathField value={job.requirements} onChange={v => set({ requirements: v })} placeholder="Not needed for most notebooks" onBrowse={() => setBrowse("req")} /></div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}><span className="sub">Results are downloaded to</span>
            <div className="field m">{settings?.output_folder ? `${settings.output_folder}/${basename(job.entry).replace(/\.[^.]+$/, "")}` : "Not set. You choose a folder when you download."}</div>
            <span className="sub muted">Change it in Settings, Jobs and spending. {settings?.output_folder && settings.auto_download ? "Results download automatically when the run finishes." : ""}</span></div>
        </>
      );
    }

    if (step === 3) {
      return (
        <>
          <div className="q">{isBl ? "How many GPUs, and which kind?" : "Which GPU?"}</div>
          {isBl ? (
            <>
              <div className="sub" style={{ margin: "4px 0 14px", fontSize: 13 }}>They share the frames and render at the same time. Choose a number.</div>
              <GpuCount value={job.count} limit={limit} frames={frames} minChunk={job.min_chunk} row={row} onChange={n => set({ count: n })} />
              {!noCount && <GpuSplit ranges={ranges} wanted={job.count} minChunk={job.min_chunk} />}
              <div className="block h" style={{ paddingBottom: 4 }}>Which kind of GPU?</div>
            </>
          ) : <div className="sub" style={{ margin: "4px 0 0", fontSize: 13 }}>Scripts and notebooks run on one GPU.</div>}
          <div className="sub" style={{ margin: "0 0 14px", fontSize: 13 }}>
            {auto && pri ? <>We picked <b style={{ color: "var(--tx)" }}>{sel}</b> for {PRI[pri].n.toLowerCase()}. Click any other row to change it.</> : <>Click a row to choose.</>}
          </div>
          {isBl && <TestCard gpu={sel} usdPerHour={row?.usd_per_hour} test={test} testing={testing} table={table} disabled={testing} onRun={startTest} onStop={stopTest} />}
          {!isBl && <Callout>{table?.baseline ? `Times are based on your earlier run on ${table.baseline.gpu}.` : "Script run times vary, so none are shown until you have run this script once. The spend cap is your limit."}</Callout>}
          {noCount && table?.baseline && <div className="sub" style={{ marginTop: 10 }}>Times and costs below are for one GPU until you choose how many.</div>}
          <GpuTable table={table} selected={sel} onSelect={n => { setSel(n); setAuto(false); }} perFrame={isBl} />

          <div className="block" style={{ display: "flex", alignItems: "center", gap: 16 }}>
            <div><div className="h">Spend cap</div><div className="sub">The most this job may cost. The GPUs are stopped when it is reached (GPU time only).</div></div>
            <div className="field m" style={{ width: 110, marginLeft: "auto", fontSize: 14 }}><span className="muted">$</span>
              <input type="number" aria-label="Spend cap in dollars" min={0.05} step={0.5} value={job.max_cost} onChange={e => +e.target.value > 0 && set({ max_cost: +e.target.value })} /></div>
          </div>
          {isBl && <Advanced job={job} set={set} version={info?.blender_version} />}
        </>
      );
    }

    // review
    const passed = [
      ...(pf?.ok ? [isBl ? "Scene checked" : "Script checked"] : []),
      ...(gpuCount <= limit ? [`Within your ${limit}-GPU limit`] : []),
      ...(estHi != null && estHi <= job.max_cost ? ["Estimate fits the spend cap"] : []),
    ];
    const warnings: ReactNode[] = [
      ...(pf?.warnings ?? []),
      ...(gpuCount > limit ? [`${gpuCount} GPUs is above your ${limit}-GPU limit: the extra ones wait in a queue.`] : []),
      ...(estHi != null && estHi > job.max_cost ? [`The high estimate (${money(estHi)}) is above your ${money(job.max_cost)} cap, so the job would stop early. Raise the cap.`] : []),
      ...(isBl && row?.minutes == null ? [<span key="notest">Time and cost are unknown because this scene has not been tested. <button type="button" className="linkbtn" onClick={() => goStep(3)}>Run a test on the Compute step</button></span>] : []),
    ];
    const measuredRow = row?.minutes != null;
    const tiles: Tile[] = [
      { label: isBl ? "Scene" : type === "kaggle" ? "Notebook" : "Script", value: basename(job.entry), detail: isBl && info?.resolution ? `${info.resolution[0]} × ${info.resolution[1]}, ${info.engine}` : undefined, step: 1 },
      isBl ? { label: "Frames", value: frames.toLocaleString(), detail: `${job.frame_start}–${job.frame_end}`, step: 2 }
        : { label: "Data", value: job.data ? kaggleHandle(job.data) ?? basename(job.data) : "Script only", detail: job.requirements ? basename(job.requirements) : "Packages installed for you", step: 2 },
      { label: "GPUs", value: `${gpuCount} × ${sel ?? "–"}`, detail: row ? `$${row.usd_per_hour.toFixed(2)}/h each` : undefined, step: 3 },
      { label: "Estimated time", value: measuredRow ? `about ${Math.max(1, Math.round(row!.minutes!))} min` : "Not known yet", detail: measuredRow ? (row!.basis ? `From ${row!.basis}` : "From an earlier run") : undefined },
      { label: "Estimated cost", value: measuredRow ? `$${row!.cost_low!.toFixed(2)}–${row!.cost_high!.toFixed(2)}` : `Up to ${money(job.max_cost)}`, detail: measuredRow ? "GPU time only" : "Your spend cap" },
      { label: "Spend cap", value: money(job.max_cost), detail: "GPUs stop here", step: 3 },
    ];
    const flow = isBl
      ? [{ title: "Upload", text: "Your .blend goes to your Modal account." },
         { title: "Render", text: gpuCount === 1 ? "One GPU renders the frames." : `${ranges.length} GPUs render at the same time.` },
         { title: "Download", text: settings?.output_folder && settings.auto_download ? "Frames download to your output folder." : "Get the frames from the Runs page." }]
      : [{ title: "Upload", text: kaggleHandle(job.data) ? "Your code goes to Modal; the dataset is fetched there." : job.data ? "Your script and data go to Modal." : "Your script goes to Modal." },
         { title: "Run", text: `It runs on one ${sel ?? "GPU"}.` },
         { title: "Download", text: "Files saved to /results come back to you." }];
    return (
      <>
        <div className="q" style={{ marginBottom: 16 }}>Review and launch</div>
        <Review checking={!pf} errors={pf?.errors ?? []} warnings={warnings} passed={passed} tiles={tiles} flow={flow} onEdit={goStep} onSave={saveToml} onLoad={() => fileIn.current?.click()} />
      </>
    );
  };

  const sumRows: [string, string | null, number][] = [
    ["Type", type ? TYPES[type].n : null, 0], ["Priority", pri ? PRI[pri].n : null, 0],
    [isBl ? "Scene" : type === "kaggle" ? "Notebook" : "Script", maxs >= 1 && job.entry ? basename(job.entry) : null, 1],
    [isBl ? "Frames" : "Inputs", maxs >= 2 ? (isBl ? `${job.frame_start}–${job.frame_end}` : job.data ? kaggleHandle(job.data) ?? basename(job.data) : "script only") : null, 2],
    ["Compute", sel && maxs >= 3 && !noCount ? `${gpuCount}× ${sel}` : null, 3], ["Spend cap", maxs >= 3 ? money(job.max_cost) : null, 3],
  ];
  const why = canContinue();
  const nextName = step < 4 ? steps[step + 1] : null;

  if (!settings) return null;
  return (
    <>
      <div className="top"><span className="title">New job</span>{type && <span className="t2">/ {TYPES[type].n}</span>}</div>
      <input ref={fileIn} type="file" accept=".toml,text/plain" className="hidden" onChange={e => { const f = e.target.files?.[0]; if (f) loadToml(f); e.target.value = ""; }} />
      <div className="page pad" style={{ display: "grid", gridTemplateColumns: step < 4 ? "minmax(0,1fr) 340px" : "minmax(0,960px)", justifyContent: "center", gap: 20, alignContent: "start", paddingBottom: 0 }}>
        <section style={{ display: "flex", flexDirection: "column", minWidth: 0, gap: 14 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, height: 30 }}>
            {steps.map((l, i) => {
              const cls = i === step ? "cur" : i <= maxs && type && pri ? "done" : "";
              const can = type && pri && i <= maxs && i !== step;
              return (
                <span key={l} style={{ display: "contents" }}>
                  {i > 0 && <span style={{ flex: 1, height: 1, background: "var(--ln)", minWidth: 16 }} />}
                  <button className={"st " + cls + (can ? " go" : "")} onClick={() => can && goStep(i)} disabled={!can}>
                    <span className="n">{cls === "done" ? <IconCheck size={12} /> : i + 1}</span>{l}</button>
                </span>);
            })}
          </div>
          <div className="card" style={{ padding: "28px 32px 0", display: "flex", flexDirection: "column", minHeight: 460 }}>
            <div style={{ flex: 1, minHeight: 0 }}>{body()}</div>
            {type ? (
              <div className="foot">
                {step > 0 && <button className="btn lg" onClick={() => goStep(step - 1)}><IconArrowLeft size={15} />Back</button>}
                {nextName ? (
                  <>
                    {why && <span className="sub" style={{ marginLeft: "auto" }}>{why}</span>}
                    <button className="btn ink lg" style={{ marginLeft: why ? 8 : "auto" }} disabled={!!why} onClick={next}>Continue to {nextName.toLowerCase()}<IconArrowRight size={15} /></button>
                  </>
                ) : (
                  <>
                    <span className={"sub" + (blocked && pf ? " bad" : "")} style={{ marginLeft: "auto", textAlign: "right", maxWidth: 360 }}>
                      {blocked ? blocked : needHold ? "Hold the button for one second to confirm." : "One click starts the job."}</span>
                    <button className="cta" disabled={!!blocked || launching} onPointerDown={startHold} onPointerUp={endHold} onPointerLeave={endHold} onPointerCancel={endHold}
                      onKeyDown={e => { if ((e.key === " " || e.key === "Enter") && !e.ctrlKey && !e.repeat) { e.preventDefault(); startHold(); } }} onKeyUp={endHold}>
                      <span className="fill" style={{ width: holding ? "100%" : 0, transition: holding ? "width 1s linear" : "width .25s ease-out" }} />
                      <span className="lbl"><span className="dot" />{launching ? "Starting…" : `${needHold ? "Hold to launch" : "Launch"} ${gpuCount}× ${sel ?? ""}${isBl ? " render" : " job"}`}</span>
                    </button>
                  </>
                )}
              </div>
            ) : <div style={{ height: 28 }} />}
          </div>
        </section>

        {step < 4 && (
        <aside style={{ display: "flex", flexDirection: "column", gap: 14, minWidth: 0, position: "sticky", top: 0, alignSelf: "start" }}>
          <div className="card" style={{ paddingBottom: 6 }}>
            <div className="h" style={{ marginBottom: 10 }}>This job</div>
            {sumRows.map(([l, v, s]) => {
              const can = v !== null && step !== s && !!type && !!pri;
              return (
                <div key={l} className={"sum" + (can ? " go" : "")} onClick={() => can && goStep(s)}>
                  <span className="sub">{l}</span><span className={s ? "m" : ""} style={{ color: v ? "var(--tx)" : "var(--tx3)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{v ?? "Not set"}</span><span className="ed">{can ? "Edit" : ""}</span>
                </div>);
            })}
          </div>
          <div className="card">
            <div className="h">Cost estimate</div>
            {!sel || !table ? <div className="sub" style={{ marginTop: 8 }}>Appears once you choose what matters most.</div>
              : noCount && step === 3 ? <div className="sub" style={{ marginTop: 8 }}>Choose how many GPUs to see time and cost.</div>
              : !noCount && row?.minutes != null ? (
                <>
                  <div className="m" style={{ fontSize: 26, fontWeight: 500, letterSpacing: "-.03em", marginTop: 8 }}>${row.cost_low!.toFixed(2)} <span className="muted">–</span> ${row.cost_high!.toFixed(2)}</div>
                  <div className="sub" style={{ marginTop: 2 }}>{gpuCount}× {sel}, GPU only, about {Math.round(row.minutes)} min end to end · {row.basis ? `from ${row.basis}` : row.source === "measured" ? `measured on ${sel}` : `scaled from a ${table.baseline?.gpu} run (rough)`}</div>
                  <div style={{ height: 4, borderRadius: 4, background: "var(--ln)", overflow: "hidden", marginTop: 14 }}><div style={{ width: `${Math.min(100, row.cost_high! / job.max_cost * 100)}%`, height: "100%", background: row.cost_high! > job.max_cost ? "var(--er)" : "var(--tx)" }} /></div>
                  <div className="m muted" style={{ fontSize: 11, marginTop: 6 }}>high estimate uses {Math.round(row.cost_high! / job.max_cost * 100)}% of {money(job.max_cost)} cap</div>
                </>
              ) : (
                <div className="sub" style={{ marginTop: 8 }}>Not known yet. This job can cost at most <span className="m">{money(job.max_cost)}</span>, your spend cap.
                  {isBl ? (step === 3 ? " Run the test to see the real figure." : " You can test it on the Compute step.") : " After one run, later estimates use that duration."}</div>
              )}
          </div>
        </aside>
        )}
      </div>
      {browse === "entry" && <FileBrowser title={isBl ? "Choose a .blend file" : "Choose a script or notebook"} mode="file" exts={type ? EXTS[type] : []} start={job.entry ? dirname(job.entry) : ""} onPick={p => { set({ entry: p, project: p === job.entry ? job.project : "" }); setRecheck(n => n + 1); setBrowse(null); }} onClose={() => setBrowse(null)} />}
      {browse === "data" && <FileBrowser title="Choose the data folder" mode="dir" start={job.data || (job.entry ? dirname(job.entry) : "")} onPick={p => { set({ data: p }); setBrowse(null); }} onClose={() => setBrowse(null)} />}
      {browse === "req" && <FileBrowser title="Choose requirements.txt" mode="file" exts={[".txt"]} start={job.requirements ? dirname(job.requirements) : job.entry ? dirname(job.entry) : ""} onPick={p => { set({ requirements: p }); setBrowse(null); }} onClose={() => setBrowse(null)} />}
    </>
  );
}
