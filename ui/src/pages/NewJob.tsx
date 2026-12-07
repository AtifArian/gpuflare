import { ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  IconAlertTriangle, IconArrowLeft, IconArrowNarrowRight, IconArrowRight, IconBolt, IconBox, IconBrandPython, IconCheck, IconCircleCheck, IconCoin,
  IconDownload, IconInfoCircle, IconLock, IconNotebook, IconPlayerPlay, IconScale, IconUpload,
} from "@tabler/icons-react";
import { api, ApiError } from "../api";
import { FileBrowser, PathField, Pill } from "../components";
import { useApp } from "../store";
import { emptyJob, EstimateTable, Inspect, Job, JobType, Preflight, Run, TableRow } from "../types";
import { basename, dirname, dur, isLive, money, splitFrames, when } from "../util";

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
  const [useProject, setUseProject] = useState(true);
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
    setType(t); setPri(pri ?? settings?.priority ?? "balanced"); setJob({ ...emptyJob(), ...j }); setSel(j.gpu); setAuto(false);
    setUseProject(!!j.project); setMaxs(4); setStep(4); setTest(null);
  }, [pri, settings?.priority]);
  useEffect(() => { if (seed && seed !== seedUsed.current) { seedUsed.current = seed; load(seed); } }, [seed, load]);

  // inspect the chosen file
  useEffect(() => {
    if (!type || !job.entry.trim()) { setInfo(null); return; }
    setInspecting(true);
    const t = setTimeout(async () => {
      try {
        const r = await api<Inspect>("/inspect", { method: "POST", json: { mode, entry: job.entry.trim() } });
        setInfo(r);
        if (r.ok && type === "blender" && scenePrefilled.current !== job.entry && r.frame_start != null) {
          scenePrefilled.current = job.entry;
          set({ frame_start: r.frame_start, frame_end: r.frame_end!, fps: r.fps ?? 24 });
        }
        if (r.ok && type !== "blender") {
          setUseProject(u => (r.folder_ok === false ? false : u));
          if (!job.requirements && r.requirements) set({ requirements: r.requirements });
        }
      } catch (e: any) { setInfo({ ok: false, errors: [e.message], warnings: [] }); }
      setInspecting(false);
    }, 350);
    return () => clearTimeout(t);
  }, [type, job.entry]); // eslint-disable-line react-hooks/exhaustive-deps

  // GPU table (prices always; times and costs only when measured)
  const tableKey = [type, job.entry, job.frame_start, job.frame_end, job.count, job.min_chunk, test?.state === "done"].join("|");
  useEffect(() => {
    if (!type) { setTable(null); return; }
    const t = setTimeout(() => {
      api<EstimateTable>("/jobs/estimate", { method: "POST", json: { mode, entry: job.entry.trim(), frame_start: job.frame_start, frame_end: Math.max(job.frame_end, job.frame_start), count: job.count, min_chunk: job.min_chunk } })
        .then(setTable).catch(() => {});
    }, 250);
    return () => clearTimeout(t);
  }, [tableKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // choose the starting GPU from the priority (and keep it when the user picks one by hand)
  useEffect(() => { if (table && pri && (auto || sel == null)) { setSel(table.rank[pri]); setAuto(true); } }, [table, pri]); // eslint-disable-line react-hooks/exhaustive-deps

  const frames = Math.max(job.frame_end - job.frame_start + 1, 1);
  const ranges = useMemo(() => (isBl ? splitFrames(job.frame_start, Math.max(job.frame_end, job.frame_start), job.count, job.min_chunk) : []), [isBl, job.frame_start, job.frame_end, job.count, job.min_chunk]);
  const gpuCount = isBl ? job.count : 1;
  const row: TableRow | undefined = table?.rows.find(r => r.name === sel);
  const estHi = row?.cost_high ?? null;

  const payload = (): Job => ({
    ...job, mode, gpu: sel ?? job.gpu, count: gpuCount, entry: job.entry.trim(),
    project: !isBl && useProject && info?.folder ? info.folder : "", requirements: isBl ? "" : job.requirements, data: isBl ? "" : job.data,
  });

  // free pre-run check when entering review (and when the job changes while there)
  useEffect(() => {
    if (step !== 4 || !type) return;
    const t = setTimeout(() => api<Preflight>("/jobs/preflight", { method: "POST", json: payload() }).then(setPf).catch(e => setPf({ ok: false, errors: [e.message], warnings: [], detected: {} })), 200);
    return () => clearTimeout(t);
  }, [step, sel, job, useProject, info?.folder]); // eslint-disable-line react-hooks/exhaustive-deps

  // test render: start, then follow it
  const startTest = async () => {
    try {
      const r = await api<Run>("/jobs/test-render", { method: "POST", json: payload() });
      setTest(r); setTesting(true); refreshRuns();
    } catch (e: any) { toast(e.message, true); }
  };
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
  const blocked = !pf ? "Checking…" : !pf.ok ? pf.errors[0] : needTest ? "Run a test render first (Settings > Jobs and spending)" : !sel ? "Pick a GPU" : "";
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
    if (step === 2 && isBl && job.frame_end < job.frame_start) return "The last frame must not be before the first";
    return "";
  };
  const next = () => { if (!canContinue() && step < 4) goStep(step + 1); };
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (e.key === "Enter" && !e.ctrlKey && !el.closest("input, textarea, button, select") && !browse) next();
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  });

  /* ---------- pieces ---------- */
  const rec = runs.filter(r => r.kind === "run" && r.state === "done" && r.spec).slice(0, 2);
  const cell = (r: TableRow) => {
    const known = r.minutes != null;
    return { per: r.s_per_frame != null ? `${r.s_per_frame.toFixed(r.s_per_frame < 10 ? 2 : 1)}s` : "–", fin: known ? `${r.minutes!.toFixed(1)} min` : "–",
      cost: known ? `$${r.cost_low!.toFixed(2)}–${r.cost_high!.toFixed(2)}` : "–" };
  };
  const measured = table?.rows.filter(r => r.minutes != null) ?? [];
  const fastest = measured.length ? measured.reduce((a, b) => (b.minutes! < a.minutes! ? b : a)).name : null;
  const mid = (r: TableRow) => (r.cost_low! + r.cost_high!) / 2;   // midpoint: a wide guess must not win on its low end
  const cheapest = measured.length ? measured.reduce((a, b) => (mid(b) < mid(a) ? b : a)).name : null;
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
            <button key={k} className={"tile" + (type === k ? " on" : "")} onClick={() => { if (type !== k) { setType(k); setMaxs(0); setInfo(null); setPf(null); set({ mode: k === "blender" ? "blender" : "script", entry: "", count: k === "blender" ? job.count : 1 }); scenePrefilled.current = ""; } }}>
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
          <div className="sub" style={{ margin: "4px 0 20px", fontSize: 13 }}>{isBl ? "gpuflare reads the file on this computer to check it before upload." : "Its folder can be uploaded with it, minus anything in .gitignore."}</div>
          <PathField value={job.entry} onChange={v => set({ entry: v })} placeholder={isBl ? "C:\\Projects\\scenes\\scene.blend" : nb ? "C:\\Projects\\kaggle\\train.ipynb" : "C:\\Projects\\ml\\train.py"} onBrowse={() => setBrowse("entry")} />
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
                  <div style={{ marginTop: 24 }}>
                    <Check ok>{<><span className="m">.blend</span> header valid <span className="muted">(Blender {info.blender_version})</span></>}</Check>
                    {info.scene_checked && <Check ok={!info.unpacked?.length} warn={!!info.unpacked?.length}>{info.unpacked?.length ? `${info.unpacked.length} image file(s) are not packed and will render pink: ${info.unpacked.slice(0, 3).map(basename).join(", ")}${info.unpacked.length > 3 ? "…" : ""}. In Blender: File, External Data, Pack Resources, then save.` : "Textures packed, no missing paths"}</Check>}
                    {info.frame_start != null && <Check ok>Frame range {info.frame_start}–{info.frame_end} at {info.fps} fps</Check>}
                    {info.warnings.map(w => <Check key={w} info>{w}</Check>)}
                  </div>
                </>
              )}
              {info.ok && !isBl && (
                <>
                  <div style={{ display: "flex", gap: 6, marginTop: 12, flexWrap: "wrap" }}>
                    <Pill>Python <span className="m" style={{ color: "var(--tx)" }}>{info.python}</span> in the cloud</Pill>
                    {info.requirements ? <Pill kind="ok"><IconCheck size={13} />requirements.txt found</Pill> : <Pill kind="warn"><IconInfoCircle size={13} />No requirements.txt</Pill>}
                    <Pill>{info.folder_files} file{info.folder_files === 1 ? "" : "s"}, {info.folder_mb} MB in this folder</Pill>
                  </div>
                  <label style={{ display: "flex", gap: 10, alignItems: "flex-start", marginTop: 20, cursor: "pointer" }}>
                    <input type="checkbox" checked={useProject} disabled={info.folder_ok === false} onChange={e => setUseProject(e.target.checked)} style={{ marginTop: 3 }} />
                    <span><span style={{ fontWeight: 500 }}>Upload this script's folder with it</span>
                      <span className="sub" style={{ display: "block" }}>Needed when it imports other files. Skips .git, caches and anything in .gitignore. Big data belongs in the Data folder on the next step.</span></span>
                  </label>
                  <div style={{ marginTop: 14 }}>{info.warnings.map(w => <Check key={w} info>{w}</Check>)}</div>
                </>
              )}
            </>
          )}
        </>
      );
    }

    if (step === 2) {
      if (isBl) {
        const per = ranges.length ? Math.ceil(frames / ranges.length) : 0;
        const mid = job.frame_start + Math.floor((frames - 1) / 2);
        return (
          <>
            <div className="q">Which frames?</div>
            <div className="sub" style={{ margin: "4px 0 20px", fontSize: 13 }}>Frames are split evenly across GPUs, one chunk each.{info?.frame_start != null && <> This scene is set to {info.frame_start}–{info.frame_end}.</>}</div>
            <div style={{ display: "flex", alignItems: "flex-end", gap: 12 }}>
              <label style={{ display: "flex", flexDirection: "column", gap: 6 }}><span className="sub">Start frame</span>
                <div className="field m" style={{ width: 120 }}><input type="number" value={job.frame_start} onChange={e => set({ frame_start: Math.floor(+e.target.value) })} /></div></label>
              <IconArrowNarrowRight size={16} color="var(--tx3)" style={{ marginBottom: 10 }} />
              <label style={{ display: "flex", flexDirection: "column", gap: 6 }}><span className="sub">End frame</span>
                <div className="field m" style={{ width: 120 }}><input type="number" value={job.frame_end} onChange={e => set({ frame_end: Math.floor(+e.target.value) })} /></div></label>
              <div style={{ marginLeft: "auto", textAlign: "right" }}>
                <div style={{ fontSize: 20, fontWeight: 600 }}>{frames.toLocaleString()} <span style={{ fontSize: 12, fontWeight: 400, color: "var(--tx3)" }}>frames</span></div>
                <div className="sub"><span className="m">~{per}</span> per GPU at {ranges.length} GPU{ranges.length === 1 ? "" : "s"}</div>
              </div>
            </div>
            <div style={{ display: "flex", gap: 4, marginTop: 20, flexWrap: "wrap" }}>
              {ranges.map(([a, b], i) => <div key={i} className={"lane m" + (mid >= a && mid <= b ? " hit" : "")} style={{ minWidth: 70 }}>{a}–{b}</div>)}
            </div>
            <div className="sub" style={{ marginTop: 8 }}>Frames around <span className="m" style={{ color: "var(--fl)" }}>#{mid}</span> are used for the test render.{ranges.length < job.count && ` Using ${ranges.length} GPU${ranges.length === 1 ? "" : "s"}: each chunk is at least ${job.min_chunk} frames, because every chunk pays 1–2 minutes of startup.`}</div>
          </>
        );
      }
      return (
        <>
          <div className="q">Inputs and output</div>
          <div className="sub" style={{ margin: "4px 0 20px", fontSize: 13 }}>Where data comes from and where results go. Your script sees <span className="m">/data</span>, <span className="m">/results</span> and <span className="m">/ckpt</span>.</div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6, marginBottom: 14 }}><span className="sub">Data folder (optional)</span>
            <PathField value={job.data} onChange={v => set({ data: v })} placeholder="C:\Projects\ml\data" onBrowse={() => setBrowse("data")} />
            <span className="sub muted">Uploaded once and only re-sent when it changes. Kaggle datasets: download them first and point to the folder.</span></div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6, marginBottom: 14 }}><span className="sub">requirements.txt (optional)</span>
            <PathField value={job.requirements} onChange={v => set({ requirements: v })} placeholder="C:\Projects\ml\requirements.txt" onBrowse={() => setBrowse("req")} /></div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}><span className="sub">Results are downloaded to</span>
            <div className="field m">{settings?.output_folder ? `${settings.output_folder}/${basename(job.entry).replace(/\.[^.]+$/, "")}` : "Not set. You choose a folder when you download."}</div>
            <span className="sub muted">Change it in Settings, Jobs and spending. {settings?.output_folder && settings.auto_download ? "Results download automatically when the run finishes." : ""}</span></div>
        </>
      );
    }

    if (step === 3) {
      const rows = table?.rows ?? [];
      const hasTimes = measured.length > 0;
      return (
        <>
          <div className="q">Which GPU?</div>
          <div className="sub" style={{ margin: "4px 0 14px", fontSize: 13 }}>
            {auto && pri ? <>Preselected for <span style={{ color: "var(--tx)" }}>{PRI[pri].n.toLowerCase()}</span>. Pick another row to change it. </> : ""}
            {hasTimes ? <>Times assume {gpuCount} GPU{gpuCount === 1 ? "" : "s"} in parallel. “est.” rows are scaled from {table?.baseline?.gpu} with a rough speed table, so treat them as a guess.</>
              : isBl ? <>No measurement for this scene yet, so times and costs are not shown. Run a test render in Review to measure the real speed (a few cents).</> : <>Script run times vary, so none are shown until you have run this script once. The spend cap is your limit.</>}
          </div>
          <div className="grow head"><span /><span>GPU</span><span>VRAM</span><span>Per hour</span><span>{isBl ? "Per frame" : "Speed"}</span><span>Finishes in</span><span style={{ textAlign: "right" }}>Est. cost</span></div>
          {rows.map(r => { const c = cell(r); const tooSmall = false; return (
            <div key={r.name} className={"grow" + (sel === r.name ? " on" : "") + (tooSmall ? " dis" : "")} onClick={() => { setSel(r.name); setAuto(false); }}>
              <span className="rad" /><span style={{ fontWeight: sel === r.name ? 600 : 500 }}>{r.name}</span>
              <span className="sub">{r.vram_gb ? `${r.vram_gb} GB` : "–"}</span><span className="m">${r.usd_per_hour.toFixed(2)}</span>
              <span className="m">{isBl ? c.per : `${r.rel_speed.toFixed(1)}×`}<span className="tag">{isBl ? (r.source === "measured" ? "measured" : r.source === "scaled" ? "est." : "") : "relative"}</span></span>
              <span className="m" style={r.name === fastest ? { color: "var(--ok)" } : undefined}>{c.fin}{r.name === fastest && <span className="tag" style={{ color: "var(--ok)" }}>fastest</span>}</span>
              <span className="m" style={{ textAlign: "right", color: r.name === cheapest ? "var(--ok)" : undefined }}>{r.name === cheapest && <span className="tag" style={{ color: "var(--ok)", margin: "0 6px 0 0" }}>cheapest</span>}{c.cost}</span>
            </div>); })}
          {isBl ? (
            <div style={{ display: "flex", alignItems: "center", gap: 16, marginTop: 18 }}>
              <span className="sub" style={{ whiteSpace: "nowrap" }}>GPU count</span>
              <input type="range" min={1} max={limit} step={1} value={Math.min(job.count, limit)} style={{ ["--p" as any]: `${limit > 1 ? (Math.min(job.count, limit) - 1) / (limit - 1) * 100 : 100}%` }} aria-label="GPU count" onChange={e => set({ count: +e.target.value })} />
              <span className="m" style={{ fontSize: 15, minWidth: 36, textAlign: "right" }}>{Math.min(job.count, limit)}×</span>
            </div>
          ) : <div className="sub" style={{ marginTop: 14 }}>Script jobs use one GPU.</div>}
          <div style={{ display: "flex", alignItems: "center", gap: 16, marginTop: 16, paddingTop: 16, borderTop: "1px solid var(--ln)" }}>
            <div><div className="h">Spend cap</div><div className="sub">Enforced by a server-side timeout, GPU time only</div></div>
            <div className="field m" style={{ width: 110, marginLeft: "auto", fontSize: 14 }}><span className="muted">$</span>
              <input type="number" min={0.05} step={0.5} value={job.max_cost} onChange={e => +e.target.value > 0 && set({ max_cost: +e.target.value })} /></div>
          </div>
          <details style={{ marginTop: 16 }}>
            <summary className="sub" style={{ cursor: "pointer" }}>Advanced options</summary>
            <div style={{ display: "flex", gap: 14, flexWrap: "wrap", marginTop: 10 }}>
              {isBl && <>
                <label className="sub">Cycles device<div className="field sm m" style={{ width: 130, marginTop: 4 }}><select value={job.device} onChange={e => set({ device: e.target.value })} style={{ background: "none", border: 0, width: "100%" }}>{["OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"].map(d => <option key={d}>{d}</option>)}</select></div></label>
                <label className="sub">Smallest chunk (frames)<div className="field sm m" style={{ width: 130, marginTop: 4 }}><input type="number" min={1} value={job.min_chunk} onChange={e => +e.target.value >= 1 && set({ min_chunk: Math.floor(+e.target.value) })} /></div></label>
                <label className="sub">Video fps (local join)<div className="field sm m" style={{ width: 130, marginTop: 4 }}><input type="number" min={1} value={job.fps} onChange={e => +e.target.value >= 1 && set({ fps: Math.floor(+e.target.value) })} /></div></label>
                <label className="sub">Blender build (e.g. 5.2.1)<div className="field sm m" style={{ width: 130, marginTop: 4 }}><input value={job.blender_build} placeholder={`${info?.blender_version ?? "5.2"}.0`} onChange={e => set({ blender_build: e.target.value.trim() })} /></div></label>
              </>}
              {!isBl && <span className="sub">No extra options for script jobs.</span>}
            </div>
          </details>
        </>
      );
    }

    // review
    const e = test?.estimate;
    return (
      <>
        <div className="q">Review{isBl ? " and test" : ""}</div>
        <div className="sub" style={{ margin: "4px 0 18px", fontSize: 13 }}>{isBl ? "A short test measures real speed on your GPU before you pay for the full run." : "Everything below is checked on this computer, for free."}</div>
        {!pf && <Check info>Checking…</Check>}
        {pf?.errors.map(x => <Check key={x} bad>{x}</Check>)}
        {pf?.ok && <Check ok>{isBl ? "Scene checks passed" : "Script and requirements found"}</Check>}
        {pf?.warnings.map(x => <Check key={x} warn>{x}</Check>)}
        {pf && gpuCount <= limit && <Check ok>Within the {limit}-GPU plan limit</Check>}
        {pf && gpuCount > limit && <Check warn>{gpuCount} GPUs is above your {limit}-GPU limit: the extra ones queue</Check>}
        {estHi != null ? (estHi <= job.max_cost ? <Check ok>High estimate fits the <span className="m">{money(job.max_cost)}</span> cap</Check> : <Check warn>High estimate (<span className="m">{money(estHi)}</span>) is above the <span className="m">{money(job.max_cost)}</span> cap: the run would stop early. Raise the cap.</Check>)
          : <Check info>{isBl ? "No measured estimate yet" : "Script run times vary: the cap is your limit"}</Check>}
        {isBl && <Check info>Cold start is typically 1–2 minutes per container</Check>}
        {isBl && (
          <div style={{ display: "flex", alignItems: "center", gap: 14, marginTop: 22, flexWrap: "wrap" }}>
            <button className="btn lg" onClick={startTest} disabled={testing || !!(pf && !pf.ok)}><IconPlayerPlay size={15} />{testing ? "Testing…" : test?.state === "done" ? "Run test again" : <>Test render frames around <span className="m">#{job.frame_start + Math.floor((frames - 1) / 2)}</span></>}</button>
            <span className="sub">
              {testing && test ? <>Running on {test.gpu}… {test.state === "uploading" ? "uploading" : "rendering"}</> :
                test?.state === "done" && e && !e.error ? <span className="ok">Measured on {e.gpu}: {dur(e.startup_s)} startup, {e.s_per_frame.toFixed(2)}s per frame</span> :
                test && !isLive(test.state) && test.state !== "done" ? <span className="bad">Test {test.state}{test.error ? `: ${test.error.message}` : ""}</span> :
                <><span className="m">~{money(0.04, 2)}</span>, optional, 3 frames on {sel ?? "your GPU"}</>}
            </span>
          </div>
        )}
        <div style={{ display: "flex", gap: 8, marginTop: 22, paddingTop: 16, borderTop: "1px solid var(--ln)" }}>
          <button className="btn" onClick={saveToml}><IconDownload size={15} />Save as job.toml</button>
          <button className="btn" onClick={() => fileIn.current?.click()}><IconUpload size={15} />Load a job.toml…</button>
        </div>
      </>
    );
  };

  const sumRows: [string, string | null, number][] = [
    ["Type", type ? TYPES[type].n : null, 0], ["Priority", pri ? PRI[pri].n : null, 0],
    [isBl ? "Scene" : type === "kaggle" ? "Notebook" : "Script", maxs >= 1 && job.entry ? basename(job.entry) : null, 1],
    [isBl ? "Frames" : "Inputs", maxs >= 2 ? (isBl ? `${job.frame_start}–${job.frame_end}` : job.data ? basename(job.data) : "script only") : null, 2],
    ["Compute", sel && maxs >= 3 ? `${gpuCount}× ${sel}` : null, 3], ["Spend cap", maxs >= 3 ? money(job.max_cost) : null, 3],
  ];
  const why = canContinue();
  const nextName = step < 4 ? steps[step + 1] : null;

  if (!settings) return null;
  return (
    <>
      <div className="top"><span className="title">New job</span>{type && <span className="t2">/ {TYPES[type].n}</span>}</div>
      <input ref={fileIn} type="file" accept=".toml,text/plain" className="hidden" onChange={e => { const f = e.target.files?.[0]; if (f) loadToml(f); e.target.value = ""; }} />
      <div className="page pad" style={{ display: "grid", gridTemplateColumns: "minmax(0,1fr) 380px", gap: 20, alignContent: "start" }}>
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
          <div className="card" style={{ padding: "28px 32px", display: "flex", flexDirection: "column", minHeight: 460 }}>
            <div style={{ flex: 1, minHeight: 0 }}>{body()}</div>
            {type && (
              <div style={{ display: "flex", alignItems: "center", gap: 8, borderTop: "1px solid var(--ln)", paddingTop: 16, marginTop: 16 }}>
                {step > 0 && <button className="btn lg" onClick={() => goStep(step - 1)}><IconArrowLeft size={15} />Back</button>}
                {nextName ? (
                  <>
                    {why && <span className="sub" style={{ marginLeft: "auto" }}>{why}</span>}
                    <button className="btn ink lg" style={{ marginLeft: why ? 8 : "auto" }} disabled={!!why} onClick={next}>Continue to {nextName.toLowerCase()}<IconArrowRight size={15} /></button>
                  </>
                ) : <span className="sub" style={{ marginLeft: "auto" }}>Launch from the panel on the right</span>}
              </div>
            )}
          </div>
        </section>

        <aside style={{ display: "flex", flexDirection: "column", gap: 14, minWidth: 0 }}>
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
              : row?.minutes != null ? (
                <>
                  <div className="m" style={{ fontSize: 26, fontWeight: 500, letterSpacing: "-.03em", marginTop: 8 }}>${row.cost_low!.toFixed(2)} <span className="muted">–</span> ${row.cost_high!.toFixed(2)}</div>
                  <div className="sub" style={{ marginTop: 2 }}>{gpuCount}× {sel}, GPU only, about {Math.round(row.minutes)} min end to end · {row.source === "measured" ? `measured on ${sel}` : `scaled from a ${table.baseline?.gpu} measurement (rough)`}</div>
                  <div style={{ height: 4, borderRadius: 4, background: "var(--ln)", overflow: "hidden", marginTop: 14 }}><div style={{ width: `${Math.min(100, row.cost_high! / job.max_cost * 100)}%`, height: "100%", background: row.cost_high! > job.max_cost ? "var(--er)" : "var(--tx)" }} /></div>
                  <div className="m muted" style={{ fontSize: 11, marginTop: 6 }}>high estimate uses {Math.round(row.cost_high! / job.max_cost * 100)}% of {money(job.max_cost)} cap</div>
                </>
              ) : (
                <div className="sub" style={{ marginTop: 8 }}>{isBl ? <>No estimate yet. Run a test render (Review step) to measure real speed. Until then the cap of <span className="m">{money(job.max_cost)}</span> is the most this job can cost.</>
                  : <>Script run times vary. The most this job can cost is the cap of <span className="m">{money(job.max_cost)}</span>. After one run, later estimates use that duration.</>}
                  {sel && <div className="m t2" style={{ marginTop: 8 }}>{sel}: ${row?.usd_per_hour.toFixed(2)}/h per GPU</div>}</div>
              )}
          </div>
          <div style={{ marginTop: "auto" }}>
            {step < 4 || !type ? <div className="locked"><IconLock size={15} />Launch opens at review</div> : (
              <>
                <button className="cta" disabled={!!blocked || launching} onPointerDown={startHold} onPointerUp={endHold} onPointerLeave={endHold} onPointerCancel={endHold}>
                  <span className="fill" style={{ width: holding ? "100%" : 0, transition: holding ? "width 1s linear" : "width .25s ease-out" }} />
                  <span className="lbl"><span className="dot" />{launching ? "Starting…" : `${needHold ? "Hold to launch" : "Launch"} ${gpuCount}× ${sel}${isBl ? " render" : " job"}`}
                    <span className="m" style={{ fontSize: 11, padding: "2px 6px", borderRadius: 5, background: "rgba(255,255,255,.12)" }}>{needHold ? "hold Ctrl ↵" : "Ctrl ↵"}</span></span>
                </button>
                <div style={{ fontSize: 11.5, color: blocked ? "var(--er)" : "var(--tx3)", textAlign: "center", marginTop: 9 }}>
                  {blocked ? blocked : `${needHold ? "Hold for one second to confirm. " : ""}All containers stop at ${money(job.max_cost)}.`}</div>
              </>
            )}
          </div>
        </aside>
      </div>
      {browse === "entry" && <FileBrowser title={isBl ? "Choose a .blend file" : "Choose a script or notebook"} mode="file" exts={type ? EXTS[type] : []} start={job.entry ? dirname(job.entry) : ""} onPick={p => { set({ entry: p }); setBrowse(null); }} onClose={() => setBrowse(null)} />}
      {browse === "data" && <FileBrowser title="Choose the data folder" mode="dir" start={job.data || (job.entry ? dirname(job.entry) : "")} onPick={p => { set({ data: p }); setBrowse(null); }} onClose={() => setBrowse(null)} />}
      {browse === "req" && <FileBrowser title="Choose requirements.txt" mode="file" exts={[".txt"]} start={job.requirements ? dirname(job.requirements) : job.entry ? dirname(job.entry) : ""} onPick={p => { set({ requirements: p }); setBrowse(null); }} onClose={() => setBrowse(null)} />}
    </>
  );
}

function Check({ children, ok, warn, bad, info }: { children: ReactNode; ok?: boolean; warn?: boolean; bad?: boolean; info?: boolean }) {
  const Ic = ok ? IconCircleCheck : info ? IconInfoCircle : IconAlertTriangle;
  const color = ok ? "var(--ok)" : bad ? "var(--er)" : warn ? "var(--wn)" : "var(--tx3)";
  return <div className="chk" style={info ? { color: "var(--tx2)" } : undefined}><Ic size={16} color={color} style={{ flex: "none" }} /><span style={{ minWidth: 0, overflowWrap: "anywhere" }}>{children}</span></div>;
}
