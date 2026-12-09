// First-run setup, like a game's options screen: one question at a time, big tiles, arrows and Enter,
// and every choice shows on screen the moment it is picked. Nothing has to be changed to continue.
import { ReactNode, useEffect, useState } from "react";
import { IconArrowLeft, IconArrowRight, IconCheck, IconPlayerPlay } from "@tabler/icons-react";
import { useApp } from "../store";
import type { Settings } from "../types";

interface Option { key: string; label: string; note: string; art: ReactNode; patch: Partial<Settings>; on: boolean }

const ACCENTS: [string, string, string][] = [["flare", "Flare", "#E2531B"], ["cobalt", "Cobalt", "#2F6FEB"], ["violet", "Violet", "#7A5AF8"], ["teal", "Teal", "#0F9F8F"], ["graphite", "Graphite", "var(--tx)"]];
const SIZES: [number, string][] = [[0.9, "Small"], [1, "Normal"], [1.1, "Large"], [1.2, "Huge"]];

const win = (kind: string) => <span className={"miniwin " + kind}><i /><i /><i /></span>;

export default function Setup() {
  const { settings, saveSettings, finishSetup } = useApp();
  const [step, setStep] = useState(0);
  const s = settings!;
  const size = SIZES.reduce((a, b) => (Math.abs(b[0] - s.text_scale) < Math.abs(a[0] - s.text_scale) ? b : a))[0];

  const steps: { title: string; sub: string; options: Option[] }[] = [
    { title: "Light or dark?", sub: "Pick the look you like to work in.", options: ([["system", "Match my PC", "Follows your system"], ["light", "Light", "Bright and clean"], ["dark", "Dark", "Easy at night"]] as const)
      .map(([k, label, note]) => ({ key: k, label, note, art: win(k), patch: { theme: k }, on: s.theme === k })) },
    { title: "Choose your colour", sub: "Buttons, progress bars and the flame take it on.", options: ACCENTS.map(([k, label, colour]) => ({
      key: k, label, note: "", art: <span className="orb" style={{ ["--orb" as any]: colour }} />, patch: { accent: k }, on: s.accent === k })) },
    { title: "How big should text be?", sub: "Try one: the whole screen changes.", options: SIZES.map(([v, label]) => ({
      key: label, label, note: "", art: <span className="aa" style={{ fontSize: Math.round(34 * v * v) }}>Aa</span>, patch: { text_scale: v }, on: size === v })) },
    { title: "Animations?", sub: "You can change all of this later in Settings.", options: [
      { key: "on", label: "Lively", note: "Moving backgrounds and transitions", art: <span className="orb bounce" style={{ ["--orb" as any]: "var(--fl)" }} />, patch: { motion: true }, on: s.motion },
      { key: "off", label: "Calm", note: "Everything stays still", art: <span className="orb" style={{ ["--orb" as any]: "var(--tx3)" }} />, patch: { motion: false }, on: !s.motion },
    ] },
  ];
  const cur = steps[step], last = step === steps.length - 1;
  const next = () => (last ? finishSetup() : setStep(step + 1));
  const back = () => setStep(Math.max(0, step - 1));

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const move = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
      if (move) {
        const at = cur.options.findIndex(o => o.on);
        saveSettings(cur.options[(at + move + cur.options.length) % cur.options.length].patch);
      } else if (e.key === "Enter" && !(e.target as HTMLElement).closest("button")) next();
      else if (e.key === "Escape") back();
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });

  return (
    <div className="gate">
      <div className="setup">
        <div className="levels" aria-label={`Step ${step + 1} of ${steps.length}`}>
          <span className="m">{step + 1} / {steps.length}</span>
          {steps.map((x, i) => <i key={x.title} className={i <= step ? "on" : ""} />)}
        </div>
        <div className="card setupcard" key={step}>
          <h1>{cur.title}</h1>
          <div className="lead">{cur.sub}</div>
          <div className="picks" role="radiogroup" aria-label={cur.title}>
            {cur.options.map(o => (
              <button key={o.key} type="button" role="radio" aria-checked={o.on} className={"pick" + (o.on ? " on" : "")} onClick={() => saveSettings(o.patch)}>
                {o.on && <span className="tickmark"><IconCheck size={14} /></span>}
                <span className="art">{o.art}</span>
                <span className="pickname">{o.label}</span>
                {o.note && <span className="sub">{o.note}</span>}
              </button>
            ))}
          </div>
          <div className="mock" aria-hidden="true">
            <span className="rico"><IconPlayerPlay size={18} /></span>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div className="rt">my_project.blend</div>
              <div className="bar"><i style={{ width: "68%", background: "var(--fl)" }} /></div>
            </div>
            <span className="btn ink">Download</span>
          </div>
          <div className="setupfoot">
            <button className="btn lg" onClick={back} style={{ visibility: step ? "visible" : "hidden" }}><IconArrowLeft size={16} />Back</button>
            <span className="sub muted keys"><span className="kbd">←</span><span className="kbd">→</span> choose <span className="kbd">Enter</span> next</span>
            <button className="btn ink lg" autoFocus onClick={next}>{last ? "Let's go" : "Next"}<IconArrowRight size={17} /></button>
          </div>
        </div>
      </div>
    </div>
  );
}
