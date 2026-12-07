import { useEffect } from "react";
import { IconFlame, IconListDetails, IconMessage2, IconPlus, IconSettings, IconStethoscope } from "@tabler/icons-react";
import { api, hasToken } from "./api";
import { Page, Provider, useApp } from "./store";
import { isLive } from "./util";
import NewJob from "./pages/NewJob";
import Runs from "./pages/Runs";
import Prompts from "./pages/Prompts";
import Doctor from "./pages/Doctor";
import SettingsPage from "./pages/Settings";
import Welcome from "./pages/Welcome";

export default function App() {
  if (!hasToken()) {
    return (
      <div style={{ display: "grid", placeItems: "center", height: "100%" }}>
        <div className="card" style={{ maxWidth: 420 }}>
          <div className="h">No access token</div>
          <div className="sub" style={{ marginTop: 6 }}>Open gpuflare with <span className="m">gpuflare ui</span>. It starts the app and opens this page with the token it needs.</div>
        </div>
      </div>
    );
  }
  return <Provider><Shell /></Provider>;
}

const NAV: [Page, string, typeof IconPlus][] = [["new", "New job", IconPlus], ["runs", "Runs", IconListDetails], ["prompts", "AI prompts", IconMessage2], ["doctor", "Doctor and setup", IconStethoscope]];

function Shell() {
  const { page, go, runs, account, settings, selectedRun, toast, welcome } = useApp();
  const live = runs.filter(r => isLive(r.state)).length;

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      if (!mod) return;
      const k = e.key.toLowerCase();
      const to = (p: Page) => { e.preventDefault(); go(p); };
      if (k === "n" && !e.shiftKey) to("new");
      else if (k === "2") to("runs");
      else if (k === "3") to("doctor");
      else if (k === ",") to("settings");
      else if (k === "s" && e.shiftKey && selectedRun) { e.preventDefault(); api(`/runs/${selectedRun}/cancel`, { method: "POST" }).then(() => toast("Stop requested")).catch(x => toast(x.message, true)); }
      else if (k === "o" && selectedRun) { e.preventDefault(); api(`/runs/${selectedRun}/open-folder`, { method: "POST" }).catch(x => toast(x.message, true)); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go, selectedRun, toast]);

  if (welcome) return <Welcome />;
  return (
    <div className={"app" + (settings?.compact ? " cmp" : "") + (settings && !settings.motion ? " still" : "")}>
      <aside className="side">
        <div className="brand"><IconFlame size={18} color="var(--fl)" />gpuflare</div>
        {NAV.map(([p, label, Icon]) => (
          <button key={p} className={"nav" + (page === p ? " on" : "")} onClick={() => go(p)}>
            <Icon size={16} />{label}
            {p === "runs" && live > 0 && <span className="livecount m"><span className="dot pulse" />{live}</span>}
          </button>
        ))}
        <div style={{ marginTop: "auto" }} />
        <button className={"nav" + (page === "settings" ? " on" : "")} style={{ marginBottom: 10 }} onClick={() => go("settings")}><IconSettings size={16} />Settings</button>
        <div className="conn">
          <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12.5 }}>
            <span style={{ width: 7, height: 7, borderRadius: "50%", background: account?.signed_in ? "var(--ok)" : "var(--tx3)" }} />
            {account == null ? "Checking Modal…" : account.signed_in ? "Modal connected" : "Not signed in"}
          </div>
          <div style={{ fontSize: 11.5, color: "var(--tx3)", marginTop: 3, paddingLeft: 15 }}>
            {account?.signed_in ? `${account.workspace ? account.workspace + ", " : ""}up to ${settings?.gpu_limit ?? 10} GPUs` : "Sign in to launch jobs"}
          </div>
        </div>
      </aside>
      <div className="mainwrap">
        <div style={{ display: page === "new" ? "contents" : "none" }}><NewJob /></div>
        {page === "runs" && <Runs />}
        {page === "prompts" && <Prompts />}
        {page === "doctor" && <Doctor />}
        {page === "settings" && <SettingsPage />}
      </div>
    </div>
  );
}
