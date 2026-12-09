// Building blocks of the New job wizard. Rule for all of them: a first-time user understands the screen at a glance.
import { ReactNode, useState } from "react";
import {
  IconAdjustments, IconAlertTriangle, IconArrowRight, IconCheck, IconChevronDown, IconCircleCheck, IconCloudUpload, IconCpu, IconDownload,
  IconInfoCircle, IconLoader2, IconPlayerPlay, IconStopwatch, IconUpload,
} from "@tabler/icons-react";
import type { EstimateTable, Job, Run, TableRow } from "../types";
import { dur, isLive, money, splitFrames } from "../util";

export function Callout({ kind, icon, title, children, action }: { kind?: "ok" | "warn" | "bad" | "accent"; icon?: ReactNode; title?: ReactNode; children?: ReactNode; action?: ReactNode }) {
  const Default = kind === "ok" ? IconCircleCheck : kind === "warn" || kind === "bad" ? IconAlertTriangle : IconInfoCircle;
  const color = kind === "ok" ? "var(--ok)" : kind === "warn" ? "var(--wn)" : kind === "bad" ? "var(--er)" : kind === "accent" ? "var(--fl)" : "var(--tx3)";
  return (
    <div className={"callout" + (kind ? " is-" + kind : "")}>
      <span style={{ color, flex: "none", display: "flex" }}>{icon ?? <Default size={20} />}</span>
      <div style={{ flex: 1, minWidth: 0, overflowWrap: "anywhere" }}>
        {title && <div style={{ fontWeight: 600, fontSize: "1.05em" }}>{title}</div>}
        {children && <div className="sub" style={{ marginTop: title ? 2 : 0 }}>{children}</div>}
      </div>
      {action}
    </div>
  );
}

/** Which GPU renders which frames. Lives next to the GPU count so changing one visibly changes the other. */
export function GpuSplit({ ranges, wanted, minChunk }: { ranges: [number, number][]; wanted: number; minChunk: number }) {
  const n = ranges.length;
  return (
    <div style={{ marginTop: 14 }}>
      <div className="sub" style={{ marginBottom: 8 }}>
        {n === 1 ? "One GPU renders every frame." : <><b style={{ color: "var(--tx)" }}>{n} GPUs work at the same time.</b> Each renders its own block of frames, so the job finishes much sooner.</>}
      </div>
      <div className="splitgrid">
        {ranges.map(([a, b], i) => (
          <div key={i} className="gcard">
            <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}><IconCpu size={13} color="var(--fl)" />GPU {i + 1}</div>
            <div className="m" style={{ marginTop: 4 }}>{a === b ? `frame ${a}` : `frames ${a}–${b}`}</div>
            <div className="sub muted">{(b - a + 1).toLocaleString()} frame{a === b ? "" : "s"}</div>
          </div>
        ))}
      </div>
      {n < wanted && <div className="sub" style={{ marginTop: 8 }}>You asked for {wanted} GPUs, but {n} is enough here: every GPU spends 1–2 minutes starting up, so each gets at least {minChunk} frames.</div>}
    </div>
  );
}

/** How many GPUs share the render. Nothing is preselected: it decides the bill as much as the speed.
 *  With a test measurement for the selected GPU type it also compares real times and costs. */
export function GpuCount({ value, limit, frames, minChunk, row, onChange }: {
  value: number; limit: number; frames: number; minChunk: number; row?: TableRow; onChange: (n: number) => void;
}) {
  const quick = Array.from({ length: Math.min(limit, 10) }, (_, i) => i + 1);
  const spf = row?.s_per_frame, start = row?.startup_s;
  const compare = spf == null || start == null ? [] : [...new Set([1, 2, 5, limit, value].filter(n => n >= 1 && n <= limit))]
    .sort((a, b) => a - b).map(n => {
      const used = splitFrames(1, frames, n, minChunk).length;           // a short job may not use all of them
      const secs = start + Math.ceil(frames / used) * spf;
      return { n, used, secs, cost: used * secs * row!.usd_per_hour / 3600 };
    }).filter((x, i, all) => x.n === value || all.findIndex(y => y.used === x.used) === i);
  return (
    <div>
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }} role="radiogroup" aria-label="How many GPUs">
        {quick.map(n => (
          <button key={n} type="button" role="radio" aria-checked={value === n} className={"chip num m" + (value === n ? " on" : "")} onClick={() => onChange(n)}>{n}</button>
        ))}
        {limit > 10 && <>
          <span className="sub">or</span>
          <div className="field m sm" style={{ width: 96 }}><input type="number" min={1} max={limit} placeholder="more" aria-label="Another number of GPUs"
            value={value > 10 ? value : ""} onChange={e => onChange(Math.min(limit, Math.max(0, Math.floor(+e.target.value))))} /></div>
        </>}
      </div>

      {compare.length > 1 && (
        <div style={{ marginTop: 14 }}>
          <div className="sub" style={{ marginBottom: 8 }}>On {row!.name}, from {row!.basis}. Click one to choose it.</div>
          <div className="splitgrid">
            {compare.map(c => (
              <button key={c.n} type="button" className={"opt" + (c.n === value ? " on" : "")} onClick={() => onChange(c.n)}>
                <div style={{ fontWeight: 600 }}>{c.n} GPU{c.n === 1 ? "" : "s"}</div>
                <div className="m">{dur(c.secs)}</div>
                <div className="sub">about {money(c.cost)}</div>
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="hint">
        <div>
          <div className="hinthead">Fewer GPUs (1–2) are better when</div>
          <ul><li>the render is short: under about 10 minutes on one GPU</li><li>you are previewing or checking the look</li><li>you want the lowest cost and can wait</li></ul>
        </div>
        <div>
          <div className="hinthead">More GPUs are better when</div>
          <ul><li>the animation is long or each frame is slow</li><li>you need the result soon</li></ul>
        </div>
        <div className="sub why">Why: every GPU takes 1–2 minutes to start, and you pay for that on each one.{spf == null && " Run the test below to compare real times and costs."}</div>
      </div>
    </div>
  );
}

/** The benchmark that turns "–" into real times and costs. Sits above the GPU table, where the numbers are needed. */
export function TestCard({ gpu, usdPerHour, test, testing, table, disabled, onRun, onStop }: {
  gpu: string | null; usdPerHour?: number; test: Run | null; testing: boolean; table: EstimateTable | null; disabled: boolean; onRun: () => void; onStop: () => void;
}) {
  const baseline = table?.baseline;
  const adjusted = table?.adjusted ? ` Your finished renders took ${table.adjusted.toFixed(1)}× as long as their tests predicted, so test times are adjusted by that.` : "";
  const e = test?.estimate;
  const price = usdPerHour ? money(Math.max(usdPerHour * 2 / 60, 0.01)) : "a few cents";     // about 2 GPU-minutes
  const button = (label: string, primary = true) => (
    <button className={"btn lg" + (primary ? " ink" : "")} disabled={disabled || !gpu} onClick={onRun}><IconPlayerPlay size={15} />{label}</button>
  );
  if (testing && test) {
    const uploading = test.state === "uploading";
    return (
      <Callout kind="accent" icon={<IconLoader2 size={20} className="spin" />} title={`Testing your scene on ${test.gpu}…`} action={<button className="btn" onClick={onStop}>Stop test</button>}>
        <div style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 6, flexWrap: "wrap" }}>
          <span className={"pill" + (uploading ? "" : " okp")}>{uploading ? <IconCloudUpload size={13} /> : <IconCheck size={13} />}1. Upload</span>
          <IconArrowRight size={13} />
          <span className="pill" style={uploading ? { opacity: .5 } : undefined}><IconStopwatch size={13} />2. Start the GPU and render 3 frames</span>
          <span>Usually 1–3 minutes. You can keep setting up the job.</span>
        </div>
      </Callout>
    );
  }
  if (test && !isLive(test.state) && test.state !== "done") {
    return <Callout kind="bad" title={`The test ${test.state === "cancelled" ? "was stopped" : "did not finish"}`} action={button("Try again", false)}>{test.error?.message ?? "No times were measured."}</Callout>;
  }
  if (test?.state === "done" && e && !e.error) {
    return (
      <Callout kind="ok" title={<>Measured on {e.gpu}: {e.s_per_frame.toFixed(2)} s per frame, {dur(e.startup_s)} startup</>} action={button("Test again", false)}>
        The table below now shows times and costs. Rows marked “est.” are rough guesses scaled from this test.{adjusted}
      </Callout>
    );
  }
  if (baseline) {
    const again = button(gpu && gpu !== baseline.gpu ? `Test on ${gpu}` : "Test again", false);
    return baseline.source === "render"
      ? <Callout kind="ok" title={`Using your finished render of this scene on ${baseline.gpu}`} action={again}>Times and costs below come from what it really took.</Callout>
      : <Callout kind="ok" title={`Using your earlier test on ${baseline.gpu}`} action={again}>Times and costs below come from it.{adjusted}</Callout>;
  }
  return (
    <Callout kind="accent" icon={<IconStopwatch size={22} />} title="See how long it takes and what it costs" action={button(`Run test on ${gpu ?? "a GPU"}`)}>
      Renders 3 frames of your scene on {gpu ?? "the selected GPU"}. About 2 minutes and {price}. Optional, but without it times and costs are unknown.
    </Callout>
  );
}

/** GPU picker. Without a measurement it shows what is known (memory, price, relative speed) instead of columns of dashes. */
export function GpuTable({ table, selected, onSelect, perFrame }: { table: EstimateTable | null; selected: string | null; onSelect: (n: string) => void; perFrame: boolean }) {
  const rows = table?.rows ?? [];
  const measured = rows.filter(r => r.minutes != null);
  const has = measured.length > 0;
  const mid = (r: TableRow) => (r.cost_low! + r.cost_high!) / 2;        // midpoint: a wide guess must not win on its low end
  const fastest = has ? measured.reduce((a, b) => (b.minutes! < a.minutes! ? b : a)).name : null;
  const cheapest = has ? measured.reduce((a, b) => (mid(b) < mid(a) ? b : a)).name : null;
  const top = Math.max(...rows.map(r => r.rel_speed), 1);
  const cls = "grow" + (has ? "" : " simple");
  return (
    <div className="gtable" role="radiogroup" aria-label="GPU">
      <div className={cls + " head"}>
        <span /><span>GPU</span><span>Memory</span><span>Price per GPU</span>
        {has ? <><span>{perFrame ? "Per frame" : "Speed"}</span><span>Finishes in</span><span style={{ textAlign: "right" }}>Total cost</span></> : <span>Speed (rough, longer is faster)</span>}
      </div>
      {rows.map(r => (
        <div key={r.name} className={cls + (selected === r.name ? " on" : "")} role="radio" aria-checked={selected === r.name} tabIndex={0}
          onClick={() => onSelect(r.name)} onKeyDown={ev => (ev.key === " " || ev.key === "Enter") && (ev.preventDefault(), onSelect(r.name))}>
          <span className="rad" /><span style={{ fontWeight: selected === r.name ? 600 : 500 }}>{r.name}</span>
          <span className="sub">{r.vram_gb ? `${r.vram_gb} GB` : "–"}</span><span className="m">${r.usd_per_hour.toFixed(2)}/h</span>
          {has ? <>
            <span className="m">{perFrame && r.s_per_frame != null ? `${r.s_per_frame.toFixed(2)}s` : `${r.rel_speed.toFixed(1)}×`}<span className="tag" title={r.basis ?? undefined}>{r.source === "measured" ? (r.basis?.startsWith("your") ? "rendered" : "measured") : r.source === "scaled" ? "est." : ""}</span></span>
            <span className="m" style={r.name === fastest ? { color: "var(--ok)" } : undefined}>{r.minutes != null ? `${r.minutes.toFixed(1)} min` : "–"}{r.name === fastest && <span className="tag" style={{ color: "var(--ok)" }}>fastest</span>}</span>
            <span className="m" style={{ textAlign: "right", color: r.name === cheapest ? "var(--ok)" : undefined }}>{r.name === cheapest && <span className="tag" style={{ color: "var(--ok)", margin: "0 6px 0 0" }}>cheapest</span>}{r.cost_low != null ? `$${r.cost_low.toFixed(2)}–${r.cost_high!.toFixed(2)}` : "–"}</span>
          </> : <span className="bar" style={{ marginRight: 12 }}><i style={{ width: `${r.rel_speed / top * 100}%`, background: selected === r.name ? "var(--fl)" : "var(--tx3)" }} /></span>}
        </div>
      ))}
    </div>
  );
}

function Opt({ label, help, children }: { label: string; help: string; children: ReactNode }) {
  return (
    <label style={{ display: "flex", flexDirection: "column", gap: 5 }}>
      <span style={{ fontWeight: 500 }}>{label}</span>
      <div className="field sm m">{children}</div>
      <span className="sub muted">{help}</span>
    </label>
  );
}

/** Advanced settings as a clearly clickable card that shows the current values while closed. */
export function Advanced({ job, set, version }: { job: Job; set: (p: Partial<Job>) => void; version?: string }) {
  const [open, setOpen] = useState(false);
  const build = job.blender_build || `${version ?? "5.2"}.0`;
  return (
    <div className="disc">
      <button type="button" aria-expanded={open} onClick={() => setOpen(o => !o)}>
        <span className="ico"><IconAdjustments size={17} /></span>
        <span style={{ textAlign: "left", flex: 1, minWidth: 0 }}>
          <span style={{ display: "block", fontWeight: 600 }}>Advanced options</span>
          <span className="sub" style={{ display: "block" }}>Blender {build} · {job.device} · {job.fps} fps video · at least {job.min_chunk} frames per GPU</span>
        </span>
        <span className="sub">{open ? "Hide" : "Change"}</span>
        <IconChevronDown size={18} style={{ transform: open ? "rotate(180deg)" : undefined, transition: "transform .2s" }} />
      </button>
      {open && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0,1fr))", gap: 16, padding: "4px 16px 18px" }}>
          <Opt label="Blender version" help="Matched to your file. Change it only if you saved with a newer patch, such as 5.2.1.">
            <input value={job.blender_build} placeholder={`${version ?? "5.2"}.0`} onChange={e => set({ blender_build: e.target.value.trim() })} /></Opt>
          <Opt label="Cycles device" help="Used by Cycles only. Eevee ignores it.">
            <select value={job.device} onChange={e => set({ device: e.target.value })} style={{ background: "none", border: 0, width: "100%" }}>{["OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"].map(d => <option key={d}>{d}</option>)}</select></Opt>
          <Opt label="Video frame rate" help="Used if you join the frames into a video on this computer.">
            <input type="number" min={1} value={job.fps} onChange={e => +e.target.value >= 1 && set({ fps: Math.floor(+e.target.value) })} /></Opt>
          <Opt label="Fewest frames per GPU" help="Keeps short jobs from paying startup time on many GPUs.">
            <input type="number" min={1} value={job.min_chunk} onChange={e => +e.target.value >= 1 && set({ min_chunk: Math.floor(+e.target.value) })} /></Opt>
        </div>
      )}
    </div>
  );
}

export interface Tile { label: string; value: ReactNode; detail?: ReactNode; step?: number }

/** The last screen: a verdict first, then what will happen, then only the things that need attention. */
export function Review({ checking, errors, warnings, passed, tiles, flow, onEdit, onSave, onLoad }: {
  checking: boolean; errors: string[]; warnings: ReactNode[]; passed: string[]; tiles: Tile[]; flow: { title: string; text: string }[];
  onEdit: (step: number) => void; onSave: () => void; onLoad: () => void;
}) {
  const icons = [IconUpload, IconCpu, IconDownload];
  return (
    <>
      {checking ? <Callout icon={<IconLoader2 size={22} className="spin" />} title="Checking your job…">This is free and runs on your computer.</Callout>
        : errors.length ? <Callout kind="bad" title="Fix this before you can launch">{errors.map(e => <div key={e}>{e}</div>)}</Callout>
        : <Callout kind={warnings.length ? "warn" : "ok"} title={warnings.length ? `Ready to launch, with ${warnings.length} thing${warnings.length === 1 ? "" : "s"} to check` : "Everything is ready to launch"}>
            <div style={{ display: "flex", gap: 14, flexWrap: "wrap" }}>{passed.map(p => <span key={p} style={{ display: "inline-flex", alignItems: "center", gap: 5 }}><IconCheck size={13} color="var(--ok)" />{p}</span>)}</div>
          </Callout>}
      {!errors.length && warnings.map((w, i) => <div key={i} style={{ marginTop: 8 }}><Callout kind="warn">{w}</Callout></div>)}

      <div className="q2" style={{ margin: "22px 0 10px" }}>Your job</div>
      <div className="tiles">
        {tiles.map(t => (
          <button key={t.label} type="button" className="sumtile" disabled={t.step === undefined} onClick={() => t.step !== undefined && onEdit(t.step)}>
            <span className="sl">{t.label}{t.step !== undefined && <span className="edit">Edit</span>}</span>
            <span className="tv">{t.value}</span>
            {t.detail && <span className="sub">{t.detail}</span>}
          </button>
        ))}
      </div>

      <div className="q2" style={{ margin: "22px 0 10px" }}>What happens when you launch</div>
      <div className="flow">
        {flow.map((f, i) => {
          const Ic = icons[i];
          return (
            <div key={f.title} style={{ display: "contents" }}>
              {i > 0 && <IconArrowRight size={16} color="var(--tx3)" style={{ alignSelf: "center", flex: "none" }} />}
              <div className="flowstep">
                <span className="ico"><Ic size={17} /></span>
                <div><div style={{ fontWeight: 600 }}>{f.title}</div><div className="sub">{f.text}</div></div>
              </div>
            </div>
          );
        })}
      </div>

      <div className="sub" style={{ marginTop: 18, display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
        Want to reuse these settings?
        <button type="button" className="linkbtn" onClick={onSave}>Save as a file (job.toml)</button> or
        <button type="button" className="linkbtn" onClick={onLoad}>load one</button>
      </div>
    </>
  );
}
