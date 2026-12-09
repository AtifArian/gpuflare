import { lazy, Suspense, useEffect } from "react";
import { IconFlame, IconLayoutSidebarLeftCollapse, IconLayoutSidebarLeftExpand, IconListDetails, IconMessage2, IconPlus, IconSettings, IconStethoscope } from "@tabler/icons-react";
import { api, hasToken } from "./api";
import { Page, Provider, useApp } from "./store";
import { isLive } from "./util";
import NewJob from "./pages/NewJob";
import Runs from "./pages/Runs";
import Prompts from "./pages/Prompts";
import Doctor from "./pages/Doctor";
import SettingsPage from "./pages/Settings";
import Welcome from "./pages/Welcome";
import Setup from "./pages/Setup";

const Scene = lazy(() => import("./scene"));        // three.js: only fetched for the screens that show it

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

/** Shown for the few seconds the sign-in check takes, so no screen appears only to be replaced. */
function Checking() {
  const { accountError, refreshAccount } = useApp();
  return (
    <div className="gate center" role="status">
      <div className="orbit"><IconFlame size={30} /></div>
      {accountError ? <>
        <div>Could not check your sign-in. Is <span className="m">gpuflare ui</span> still running?</div>
        <button className="btn ink" onClick={refreshAccount}>Try again</button>
      </> : <div className="sub">Checking your Modal sign-in…</div>}
    </div>
  );
}

const NAV: [Page, string, typeof IconPlus][] = [["new", "New job", IconPlus], ["runs", "Runs", IconListDetails], ["prompts", "AI prompts", IconMessage2], ["doctor", "Doctor and setup", IconStethoscope]];

function Shell() {
  const { page, go, runs, account, settings, saveSettings, selectedRun, toast, screen } = useApp();
  const mini = !!settings?.nav_collapsed;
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

  if (screen !== "app") {
    return (
      <div className="gatewrap">
        {/* one backdrop for all these screens, so it doesn't restart between them */}
        <Suspense fallback={null}><Scene layout={screen === "welcome" || screen === "signin" ? "hero" : "around"} /></Suspense>
        {screen === "checking" ? <Checking /> : screen === "setup" ? <Setup /> : <Welcome />}
      </div>
    );
  }
  return (
    <div className={"app" + (settings?.compact ? " cmp" : "")}>
      <aside className={"side" + (mini ? " mini" : "")}>
        <div className="brand"><IconFlame size={18} color="var(--fl)" /><span className="nl">gpuflare</span></div>
        {NAV.map(([p, label, Icon]) => (
          <button key={p} className={"nav" + (page === p ? " on" : "")} onClick={() => go(p)} title={mini ? label : undefined} aria-label={label}>
            <Icon size={16} /><span className="nl">{label}</span>
            {p === "runs" && live > 0 && <span className="livecount m"><span className="dot pulse" />{live}</span>}
          </button>
        ))}
        <div style={{ marginTop: "auto" }} />
        <button className="nav" onClick={() => saveSettings({ nav_collapsed: !mini })} title={mini ? "Expand sidebar" : undefined} aria-label={mini ? "Expand sidebar" : "Collapse sidebar"} aria-expanded={!mini}>
          {mini ? <IconLayoutSidebarLeftExpand size={16} /> : <IconLayoutSidebarLeftCollapse size={16} />}<span className="nl">Collapse sidebar</span>
        </button>
        <button className={"nav" + (page === "settings" ? " on" : "")} style={{ marginBottom: 10 }} onClick={() => go("settings")} title={mini ? "Settings" : undefined} aria-label="Settings"><IconSettings size={16} /><span className="nl">Settings</span></button>
        <div className="conn" title={mini ? (account?.signed_in ? `Modal connected${account.workspace ? ": " + account.workspace : ""}` : "Not signed in") : undefined}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12.5 }}>
            <span style={{ width: 7, height: 7, borderRadius: "50%", flex: "none", background: account?.signed_in ? "var(--ok)" : "var(--tx3)" }} />
            <span className="nl">{account == null ? "Checking Modal…" : account.signed_in ? "Modal connected" : "Not signed in"}</span>
          </div>
          <div className="nl" style={{ fontSize: 11.5, color: "var(--tx3)", marginTop: 3, paddingLeft: 15 }}>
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
