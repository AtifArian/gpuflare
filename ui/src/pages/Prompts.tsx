import { useEffect, useState } from "react";
import { IconBrandPython, IconBox, IconCopy } from "@tabler/icons-react";
import { api } from "../api";
import { useCopy } from "../components";
import { useApp } from "../store";

const SECTIONS = [
  { mode: "script", icon: IconBrandPython, title: "Adapt a script or Kaggle notebook",
    how: ["Copy the prompt below.", "Paste it into ChatGPT, Claude or any assistant, then paste your code after it.", "Save the script it returns (and the requirements.txt) and pick it in New job."] },
  { mode: "blender", icon: IconBox, title: "Before you render a Blender scene",
    how: ["Work through this checklist in Blender before you save the file.", "gpuflare then reads the file on this computer and warns about anything it finds.", "No AI is needed for this one."] },
] as const;

export default function Prompts() {
  const { toast } = useApp();
  const copy = useCopy(toast);
  const [text, setText] = useState<Record<string, string>>({});
  useEffect(() => {
    Promise.all(SECTIONS.map(s => api<{ text: string }>(`/prompts/${s.mode}`).then(r => setText(t => ({ ...t, [s.mode]: r.text })))))
      .catch(e => toast(e.message, true));          // one popup, however many fail
  }, [toast]);
  return (
    <>
      <div className="top"><span className="title">AI prompts</span></div>
      <div className="page pad">
        <div style={{ maxWidth: 820 }}>
          <div className="q">Get your code ready for the cloud</div>
          <div className="sub" style={{ marginTop: 4, fontSize: 13 }}>Scripts run unattended in a cloud container. They read inputs from <span className="m">/data</span>, write to <span className="m">/results</span> and save checkpoints to <span className="m">/ckpt</span>. These prompts get your code there.</div>
          {SECTIONS.map(s => (
            <div key={s.mode} className="card" style={{ marginTop: 18 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                <span className="ico"><s.icon size={18} /></span>
                <div><div className="h" style={{ fontSize: 14.5 }}>{s.title}</div></div>
                <button className="btn ink" style={{ marginLeft: "auto" }} disabled={!text[s.mode]} onClick={() => copy(text[s.mode], "Prompt copied")}><IconCopy size={15} />Copy</button>
              </div>
              <ol className="sub" style={{ margin: "12px 0 12px 18px", lineHeight: 1.7 }}>{s.how.map(h => <li key={h}>{h}</li>)}</ol>
              <pre className="m" style={{ background: "var(--s2)", border: "1px solid var(--ln)", borderRadius: 8, padding: 14, whiteSpace: "pre-wrap", lineHeight: 1.6, color: "var(--tx2)", userSelect: "text" }}>{text[s.mode] ?? "Loading…"}</pre>
            </div>
          ))}
        </div>
      </div>
    </>
  );
}
