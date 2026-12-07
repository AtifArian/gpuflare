import { useCallback, useEffect, useState } from "react";
import { IconAlertTriangle, IconCircleCheck, IconCircleX, IconExternalLink, IconHeartRateMonitor, IconInfoCircle, IconLoader2, IconRefresh } from "@tabler/icons-react";
import { api } from "../api";
import { FileBrowser, Seg, useCopy } from "../components";
import { useApp } from "../store";
import type { Doctor as D } from "../types";

const ICON = {
  ok: [IconCircleCheck, "var(--ok)"], warn: [IconAlertTriangle, "var(--wn)"], fail: [IconCircleX, "var(--er)"], info: [IconInfoCircle, "var(--tx3)"],
} as const;

export default function Doctor() {
  const { account, refreshAccount, settings, saveSettings, go, toast } = useApp();
  const [d, setD] = useState<D | null>(null);
  const [busy, setBusy] = useState(false);
  const [browse, setBrowse] = useState(false);
  const copy = useCopy(toast);

  const run = useCallback(async () => {
    setBusy(true);
    try { setD(await api<D>("/doctor")); } catch (e: any) { toast(e.message, true); }
    setBusy(false);
  }, [toast]);
  useEffect(() => { run(); }, [run]);

  // after "Sign in", Modal's own browser flow finishes on its own: poll until it does
  useEffect(() => {
    if (!account?.login_running) return;
    const t = setInterval(async () => { await refreshAccount(); }, 3000);
    return () => clearInterval(t);
  }, [account?.login_running, refreshAccount]);
  useEffect(() => { if (account?.signed_in && d && d.checks.some(c => c.id === "token" && c.state === "fail")) run(); }, [account?.signed_in]); // eslint-disable-line react-hooks/exhaustive-deps

  const act = async (a: NonNullable<D["checks"][number]["action"]>) => {
    if (a.kind === "copy") copy(a.value, "Command copied. Run it in a terminal.");
    else if (a.kind === "login") { try { await api("/account/login", { method: "POST" }); toast("Finish signing in in your browser"); refreshAccount(); } catch (e: any) { toast(e.message, true); } }
  };

  let group = "";
  const warn = d?.checks.filter(c => c.state === "warn" || c.state === "fail").length ?? 0;
  const OverallIcon = busy ? IconLoader2 : warn ? IconAlertTriangle : IconHeartRateMonitor;
  if (!settings) return null;
  return (
    <>
      <div className="top"><span className="title">Doctor and setup</span></div>
      <div className="page pad" style={{ display: "grid", gridTemplateColumns: "minmax(0,1fr) 400px", gap: 20, alignContent: "start" }}>
        <section className="card" style={{ padding: "20px 24px", minWidth: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
            <span style={{ width: 40, height: 40, borderRadius: 10, display: "grid", placeItems: "center", background: busy ? "var(--s2)" : warn ? "var(--wnb)" : "var(--okb)", border: busy ? "1px solid var(--ln)" : undefined }}>
              <OverallIcon size={20} className={busy ? "spin" : ""} color={busy ? "var(--tx3)" : warn ? "var(--wn)" : "var(--ok)"} />
            </span>
            <div>
              <div style={{ fontSize: 18, fontWeight: 600, letterSpacing: "-.02em" }}>
                {busy && !d ? "Checking…" : d ? (warn ? `${d.ok} of ${d.total} checks pass. ${warn} need${warn === 1 ? "s" : ""} attention.` : "Everything is ready to launch") : "Could not run the checks"}
              </div>
              <div className="sub" style={{ marginTop: 2 }}>{d ? `Last checked ${new Date(d.checked_at * 1000).toLocaleTimeString()}` : ""}</div>
            </div>
            <button className="btn ink" style={{ marginLeft: "auto" }} onClick={run} disabled={busy}><IconRefresh size={15} />Run all checks</button>
          </div>
          <div style={{ marginTop: 6 }}>
            {d?.checks.map(c => {
              const head = c.group !== group ? (group = c.group, <div key={"g" + c.group} className="grp">{c.group}</div>) : null;
              const [Ic, color] = ICON[c.state];
              return (
                <div key={c.id}>
                  {head}
                  <div className={"ck" + (c.state === "warn" ? " warn" : c.state === "fail" ? " fail" : "")}>
                    <Ic size={18} color={color} />
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontWeight: 500 }}>{c.name}</div>
                      <div className="sub" style={{ marginTop: 1, overflowWrap: "anywhere" }}>{c.detail}</div>
                    </div>
                    {c.action && <button className={"btn" + (c.state !== "ok" ? " ink" : "")} onClick={() => act(c.action!)}>{c.action.label}</button>}
                  </div>
                </div>
              );
            })}
          </div>
          {d && <div className="sub" style={{ marginTop: 18, paddingTop: 14, borderTop: "1px solid var(--ln)" }}>{d.note}</div>}
        </section>

        <aside style={{ display: "flex", flexDirection: "column", gap: 14, minWidth: 0 }}>
          <div className="card">
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 6 }}>
              <span className="h">Modal account</span>
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12, color: account?.signed_in ? "var(--ok)" : "var(--tx3)" }}>
                <span style={{ width: 6, height: 6, borderRadius: "50%", background: account?.signed_in ? "var(--ok)" : "var(--tx3)" }} />{account?.signed_in ? "Connected" : "Not signed in"}
              </span>
            </div>
            <div className="kv"><span className="sub">Workspace</span><span className="m">{account?.workspace ?? "–"}</span><span /></div>
            <div className="kv"><span className="sub">GPU limit</span><span>Up to {settings.gpu_limit} at once</span><button className="btn" onClick={() => go("settings")}>Change</button></div>
            <div style={{ display: "flex", gap: 8, marginTop: 12 }}>
              {!account?.signed_in && <button className="btn ink" style={{ flex: 1, justifyContent: "center" }} onClick={() => act({ label: "", kind: "login", value: "" })}>{account?.login_running ? "Waiting for your browser…" : "Sign in with Modal"}</button>}
              <button className="btn" style={{ flex: 1, justifyContent: "center" }} onClick={() => window.open("https://modal.com/settings", "_blank", "noopener")}><IconExternalLink size={14} />Open Modal billing</button>
            </div>
            <div className="sub muted" style={{ marginTop: 10 }}>gpuflare never sees or stores your Modal token; sign-in is Modal's own browser flow.</div>
          </div>

          <div className="card" style={{ flex: 1 }}>
            <div className="h" style={{ marginBottom: 4 }}>Defaults for new jobs</div>
            <div className="sub" style={{ marginBottom: 10 }}>Each job can still change these.</div>
            <div className="kv"><span className="sub">Spend cap</span>
              <div className="field m sm" style={{ width: 100 }}><span className="muted">$</span><input type="number" min="0.05" step="0.5" value={settings.default_cap} onChange={e => +e.target.value > 0 && saveSettings({ default_cap: +e.target.value })} /></div><span /></div>
            <div className="kv"><span className="sub">Priority</span><Seg value={settings.priority} options={[["cost", "Lowest cost"], ["balanced", "Balanced"], ["fast", "Fastest"]]} onChange={v => saveSettings({ priority: v })} /><span /></div>
            <div className="kv"><span className="sub">Hold to launch</span><span>Above <span className="m">${settings.hold_over.toFixed(2)}</span></span><button className="btn" onClick={() => go("settings")}>Change</button></div>
            <div className="kv"><span className="sub">Output folder</span>
              <span className="m" style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{settings.output_folder || "Not set"}</span>
              <button className="btn" onClick={() => setBrowse(true)}>Change</button></div>
          </div>
        </aside>
      </div>
      {browse && <FileBrowser title="Choose the output folder" mode="dir" start={settings.output_folder} onPick={p => { saveSettings({ output_folder: p }); setBrowse(false); run(); }} onClose={() => setBrowse(false)} />}
    </>
  );
}
