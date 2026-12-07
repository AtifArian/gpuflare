import { ReactNode, useEffect, useMemo, useState } from "react";
import {
  IconAdjustmentsDollar, IconBell, IconCloud, IconCloudLock, IconCode, IconColorSwatch, IconCpu, IconDatabase, IconDeviceDesktop,
  IconDownload, IconExternalLink, IconFlame, IconFolder, IconFolderOpen, IconHandFinger, IconHistory, IconKeyboard, IconLayoutDistributeHorizontal, IconLayoutBottombar,
  IconPalette, IconPhoto, IconPlayerPlay, IconPower, IconReceipt, IconRefresh, IconRotate, IconScale, IconSearch, IconShieldDollar,
  IconSparkles, IconSunMoon, IconTypography, IconUserCircle, IconVolume, IconCircleCheck, IconAlertCircle, IconCoin, IconFileText,
} from "@tabler/icons-react";
import { api } from "../api";
import { FileBrowser, Seg, Toggle, useCopy } from "../components";
import { useApp } from "../store";
import { SignIn } from "./Welcome";
import type { Settings } from "../types";
import { bytes, money } from "../util";

type Sec = "account" | "appearance" | "jobs" | "notif" | "storage" | "keys" | "updates" | "adv";
const SECS: [Sec, typeof IconUserCircle, string][] = [
  ["account", IconUserCircle, "Account"], ["appearance", IconPalette, "Appearance"], ["jobs", IconAdjustmentsDollar, "Jobs and spending"],
  ["notif", IconBell, "Notifications"], ["storage", IconDatabase, "Storage"], ["keys", IconKeyboard, "Shortcuts"],
  ["updates", IconDownload, "Updates"], ["adv", IconCode, "Advanced"],
];
const ACC: [string, string, string | null][] = [["flare", "Flare", "#E2531B"], ["cobalt", "Cobalt", "#2F6FEB"], ["violet", "Violet", "#7A5AF8"], ["teal", "Teal", "#0F9F8F"], ["graphite", "Graphite", null]];
const KEYS: [string, string][] = [["New job", "Ctrl N"], ["Runs", "Ctrl 2"], ["Doctor and setup", "Ctrl 3"], ["Settings", "Ctrl ,"], ["Continue to next step", "Enter"],
  ["Launch (hold)", "Ctrl Enter"], ["Stop selected run", "Ctrl Shift S"], ["Open output folder", "Ctrl O"]];

interface RowDef { sec: Sec; group: string; icon: typeof IconCpu; title: string; desc?: string; ctl: ReactNode }

export default function SettingsPage() {
  const { settings: s, saveSettings: save, resetSettings, account, refreshAccount, stats, toast } = useApp();
  const [sec, setSec] = useState<Sec>("appearance");
  const [q, setQ] = useState("");
  const [browse, setBrowse] = useState(false);
  const [about, setAbout] = useState<{ version: string; python: string; platform: string; home: string } | null>(null);
  const [cache, setCache] = useState<{ bytes: number; files: number } | null>(null);
  const [vol, setVol] = useState<{ volume: string; bytes: number; jobs: { job: string; bytes: number; files: number; pulled: boolean; active: boolean }[] } | null>(null);
  const [volErr, setVolErr] = useState("");
  const [confirm, setConfirm] = useState("");
  const copy = useCopy(toast);

  const loadStorage = () => api<any>("/storage").then(r => { setCache(r.cache); setVol(r.volume); setVolErr(""); }).catch(e => setVolErr(e.message));
  useEffect(() => { api<any>("/about").then(setAbout).catch(() => {}); loadStorage(); refreshAccount(); }, []);

  const switchTo = async (name: string) => {
    try { await api("/account/switch", { method: "POST", json: { name } }); await refreshAccount(); setVol(null); loadStorage(); toast(`Now using ${name}`); }
    catch (e: any) { toast(e.message, true); }
  };

  const rows = useMemo<RowDef[]>(() => {
    if (!s) return [];
    const set = <K extends keyof Settings>(k: K) => (v: Settings[K]) => save({ [k]: v } as Partial<Settings>);
    const tg = (k: "always_test" | "auto_download" | "open_on_finish" | "compact" | "motion", label: string) => <Toggle on={s[k]} onChange={set(k)} label={label} />;
    const nt = (k: keyof Settings["notify"], label: string) => <Toggle on={s.notify[k]} label={label} onChange={v => save({ notify: { ...s.notify, [k]: v } })} />;
    const money$ = (k: "default_cap" | "hold_over", min: number) => (
      <div className="field m sm" style={{ width: 96 }}><span className="muted">$</span>
        <input type="number" min={min} step="0.5" value={s[k]} onChange={e => e.target.value !== "" && +e.target.value >= min && save({ [k]: +e.target.value } as Partial<Settings>)} /></div>);
    return [
      { sec: "account", group: "Plan and billing", icon: IconCpu, title: "GPUs at once", desc: "How many GPUs your Modal plan runs in parallel (the Starter plan allows 10). Used to limit the GPU count in New job.",
        ctl: <div className="field m sm" style={{ width: 80 }}><input type="number" min={1} max={1000} value={s.gpu_limit} onChange={e => +e.target.value >= 1 && save({ gpu_limit: Math.floor(+e.target.value) })} /></div> },
      { sec: "account", group: "Plan and billing", icon: IconExternalLink, title: "Modal billing", desc: "Billing, plan and spending limits are handled by Modal.",
        ctl: <button className="btn" onClick={() => window.open("https://modal.com/settings", "_blank", "noopener")}><IconExternalLink size={14} />Open Modal billing</button> },
      { sec: "account", group: "Plan and billing", icon: IconReceipt, title: "Spent this month", desc: "On GPUs launched from gpuflare. GPU time only, approximate.", ctl: <span className="m" style={{ fontSize: 14 }}>{money(stats?.month_spend)}</span> },
      { sec: "appearance", group: "Theme", icon: IconSunMoon, title: "Theme", desc: "Follow the system, or always use light or dark",
        ctl: <Seg value={s.theme} options={[["system", "System"], ["light", "Light"], ["dark", "Dark"]]} onChange={set("theme")} /> },
      { sec: "appearance", group: "Accent", icon: IconColorSwatch, title: "Accent color", desc: "Used for selection, progress and live compute",
        ctl: <div style={{ display: "flex", gap: 6 }}>{ACC.map(([k, l, c]) => (
          <button key={k} className={"chip" + (s.accent === k ? " on" : "")} onClick={() => save({ accent: k })}>
            <span style={{ width: 12, height: 12, borderRadius: "50%", background: c || "var(--tx)" }} />{l}</button>))}</div> },
      { sec: "appearance", group: "Density and motion", icon: IconLayoutDistributeHorizontal, title: "Compact mode", desc: "Tighter rows so more fits on screen", ctl: tg("compact", "Compact mode") },
      { sec: "appearance", group: "Density and motion", icon: IconTypography, title: "Text size", desc: `${s.text_scale.toFixed(2)}×`,
        ctl: <><span className="sub" style={{ fontSize: 11 }}>A</span>
          <input type="range" min="0.9" max="1.2" step="0.05" value={s.text_scale} style={{ width: 160, ["--p" as any]: `${(s.text_scale - 0.9) / 0.3 * 100}%` }} aria-label="Text size" onChange={e => save({ text_scale: +e.target.value })} />
          <span className="sub" style={{ fontSize: 15 }}>A</span></> },
      { sec: "appearance", group: "Density and motion", icon: IconSparkles, title: "Animations", desc: "Progress pulses and panel transitions. Off also respects the system's reduced-motion setting.", ctl: tg("motion", "Animations") },
      { sec: "jobs", group: "Spending", icon: IconShieldDollar, title: "Default spend cap", desc: "Enforced by a server-side timeout, GPU time only. A new job starts with this.", ctl: money$("default_cap", 0.05) },
      { sec: "jobs", group: "Spending", icon: IconHandFinger, title: "Hold to launch", desc: "Ask for a one-second hold when the estimate (or, without one, the cap) is above", ctl: money$("hold_over", 0) },
      { sec: "jobs", group: "Spending", icon: IconPlayerPlay, title: "Always test render first", desc: "Blender jobs: run a short test before every full render so the estimate is measured", ctl: tg("always_test", "Always test render first") },
      { sec: "jobs", group: "Choosing GPUs", icon: IconScale, title: "Default priority", desc: "Preselected on the first step of New job",
        ctl: <Seg value={s.priority} options={[["cost", "Lowest cost"], ["balanced", "Balanced"], ["fast", "Fastest"]]} onChange={set("priority")} /> },
      { sec: "jobs", group: "Output", icon: IconFolder, title: "Output folder", desc: s.output_folder || "Not set. You choose a folder each time you download.",
        ctl: <><button className="btn" onClick={() => setBrowse(true)}>Change</button>{s.output_folder && <button className="btn" onClick={() => save({ output_folder: "" })}>Clear</button>}</> },
      { sec: "jobs", group: "Output", icon: IconDownload, title: "Download when a run finishes", desc: "Needs an output folder. Results go to a folder named after the job.", ctl: tg("auto_download", "Download when a run finishes") },
      { sec: "jobs", group: "Output", icon: IconFolderOpen, title: "Open the folder when it is downloaded", ctl: tg("open_on_finish", "Open folder") },
      { sec: "notif", group: "Tell me when", icon: IconCircleCheck, title: "A run finishes", desc: "Includes the final cost", ctl: nt("done", "Run finishes") },
      { sec: "notif", group: "Tell me when", icon: IconAlertCircle, title: "A run fails or hits its cap", desc: "With the reason", ctl: nt("fail", "Run fails") },
      { sec: "notif", group: "Tell me when", icon: IconCoin, title: "Spending reaches 80% of the cap", desc: "Gives you time to stop the run", ctl: nt("cap80", "80% of cap") },
      { sec: "notif", group: "Style", icon: IconVolume, title: "Play a sound", ctl: nt("sound", "Sound") },
      { sec: "storage", group: "This computer", icon: IconPhoto, title: "Preview cache", desc: cache ? `Frame previews, ${bytes(cache.bytes)} in ${cache.files} file${cache.files === 1 ? "" : "s"}` : "Frame previews",
        ctl: <button className="btn" disabled={!cache?.files} onClick={async () => { setCache(await api("/storage/cache/clear", { method: "POST" })); toast("Preview cache cleared"); }}>Clear</button> },
      { sec: "storage", group: "This computer", icon: IconHistory, title: "Keep run history", desc: "Older runs are hidden from the list, not deleted from disk",
        ctl: <Seg value={s.history_days} options={[["30", "30 days"], ["90", "90 days"], ["all", "Forever"]]} onChange={set("history_days")} /> },
      { sec: "updates", group: "Version", icon: IconFlame, title: `gpuflare ${about?.version ?? ""}`, desc: "Until the desktop installer exists, update with pipx. gpuflare never updates itself.",
        ctl: <button className="btn" onClick={() => copy("pipx upgrade gpuflare", "Command copied")}>Copy update command</button> },
      { sec: "adv", group: "Startup", icon: IconPower, title: "Start gpuflare when the computer starts", desc: "Desktop app only", ctl: <span className="sub muted">Desktop app only</span> },
      { sec: "adv", group: "Startup", icon: IconLayoutBottombar, title: "Keep running in the tray during runs", desc: "Desktop app only. Runs always continue in the cloud when the window is closed.", ctl: <span className="sub muted">Desktop app only</span> },
      { sec: "adv", group: "Diagnostics", icon: IconFileText, title: "App data folder", desc: about?.home ?? "", ctl: <button className="btn" disabled={!about} onClick={() => copy(about!.home, "Path copied")}>Copy path</button> },
      { sec: "adv", group: "Diagnostics", icon: IconDeviceDesktop, title: "Usage data and crash reports", desc: "gpuflare sends none. The only network calls are to Modal and, for the update check in Doctor, PyPI.", ctl: <span className="sub muted">Never sent</span> },
      { sec: "adv", group: "Reset", icon: IconRotate, title: "Reset all settings", desc: "Keeps your sign-in and run history",
        ctl: <button className="btn dng" onClick={async () => { await resetSettings(); toast("Settings reset"); }}>Reset</button> },
    ];
  }, [s, stats, about, cache, save, resetSettings, toast, copy]);

  if (!s) return null;
  const query = q.trim().toLowerCase();
  const visible = query ? rows.filter(r => (r.title + " " + (r.desc || "") + " " + r.group).toLowerCase().includes(query)) : rows.filter(r => r.sec === sec);
  const groups: [string, RowDef[]][] = [];
  for (const r of visible) { const k = query ? `${SECS.find(x => x[0] === r.sec)![2]} · ${r.group}` : r.group; const g = groups.find(x => x[0] === k); g ? g[1].push(r) : groups.push([k, [r]]); }

  const del = async (job: string) => {
    if (confirm !== job) { setConfirm(job); return; }
    try { await api(`/storage/volume/${job}`, { method: "DELETE" }); toast(`Deleted ${job} from Modal`); setConfirm(""); loadStorage(); }
    catch (e: any) { toast(e.message, true); }
  };
  const title = (t: string, d: string) => <><div className="q">{t}</div><div className="sub" style={{ marginTop: 4, fontSize: 13 }}>{d}</div></>;
  const heads: Record<Sec, [string, string]> = {
    account: ["Account", "Your Modal sign-in. gpuflare uses it to start GPUs."], appearance: ["Appearance", "Theme, accent, density, text size and motion. Changes apply right away."],
    jobs: ["Jobs and spending", "Defaults for every new job. Each job can still change them."], notif: ["Notifications", "System notifications, so you can leave a render running."],
    storage: ["Storage", "Space used on this computer and in your Modal account."], keys: ["Shortcuts", "Keyboard shortcuts across the app."],
    updates: ["Updates", "Which version you are running."], adv: ["Advanced", "For troubleshooting and power users."],
  };

  return (
    <>
      <div className="top"><span className="title">Settings</span></div>
      <div className="page pad" style={{ display: "grid", gridTemplateColumns: "232px minmax(0,1fr)", gap: 28, alignContent: "start" }}>
        <div className="card" style={{ padding: 10, alignSelf: "start" }}>
          <div className="field sm" style={{ marginBottom: 8 }}>
            <IconSearch size={14} color="var(--tx3)" /><input placeholder="Find a setting" value={q} onChange={e => setQ(e.target.value)} aria-label="Find a setting" />
          </div>
          {SECS.map(([k, Ic, label]) => (
            <button key={k} className={"sn" + (!query && sec === k ? " on" : "")} onClick={() => { setSec(k); setQ(""); }}>
              <Ic size={16} />{label}{k === "account" && account && !account.signed_in && <span className="dot" style={{ marginLeft: "auto" }} />}
            </button>
          ))}
        </div>
        <div style={{ maxWidth: 820, minWidth: 0 }}>
          {query ? title("Search results", `${visible.length} setting${visible.length === 1 ? "" : "s"} match “${q}”.`) : title(...heads[sec])}

          {!query && sec === "account" && !account && <div className="card sub" style={{ marginTop: 22, padding: 20 }}>Checking Modal…</div>}
          {!query && sec === "account" && account && (account.signed_in
            ? <>
              <div className="card" style={{ marginTop: 22, padding: 20, display: "flex", alignItems: "center", gap: 16, flexWrap: "wrap" }}>
                <span style={{ width: 48, height: 48, borderRadius: 12, background: "var(--flb)", color: "var(--fl)", display: "grid", placeItems: "center", fontWeight: 600, fontSize: 16 }}>{(account.workspace || "M").slice(0, 2).toUpperCase()}</span>
                <div style={{ flex: 1, minWidth: 220 }}><div style={{ fontWeight: 600, fontSize: 15 }}>{account.workspace ?? "Modal account"}</div>
                  <div className="sub" style={{ marginTop: 2 }}>Signed in on this computer. gpuflare never sees or stores your token; Modal keeps it.</div></div>
                <SignIn label="Add another account" className="btn" />
              </div>
            </>
            : <div className="card" style={{ marginTop: 22, padding: 32, textAlign: "center" }}>
                <span style={{ width: 52, height: 52, borderRadius: 14, background: "var(--s2)", border: "1px solid var(--ln)", display: "inline-grid", placeItems: "center" }}><IconCloudLock size={24} color="var(--tx2)" /></span>
                <div style={{ fontSize: 17, fontWeight: 600, marginTop: 14 }}>{account?.expired ? "Sign in again" : "Sign in to Modal"}</div>
                <div className="sub" style={{ margin: "4px auto 18px", maxWidth: 420 }}>{account?.expired && "Your saved token was deleted or has expired. "}Opens Modal in your browser. Approve the request there and you come back signed in.</div>
                <SignIn />
                <div className="sub" style={{ marginTop: 14 }}>New Modal accounts include $30 of compute per month; a payment method is needed to run GPU jobs.</div>
              </div>)}
          {!query && sec === "account" && account && account.profiles.length > 1 && <>
            <div className="grp" style={{ margin: "22px 0 8px 2px" }}>Accounts on this computer</div>
            <div className="card" style={{ padding: 0 }}>
              {account.profiles.map(p => (
                <div key={p.name} className="row">
                  <span className="rico"><IconUserCircle size={16} /></span>
                  <div style={{ minWidth: 0 }}><div className="rt">{p.name}</div>{p.workspace?.startsWith("Unknown") ? <div className="sub">{p.workspace.includes("authentication") ? "Its token was deleted or has expired" : "Could not check it just now"}</div>
                    : p.workspace && p.workspace !== p.name && <div className="sub">Workspace {p.workspace}</div>}</div>
                  {p.active ? <span className={account.signed_in ? "ok" : "warn"}>{account.signed_in ? "In use" : "Selected"}</span> : <button className="btn" onClick={() => switchTo(p.name)}>Switch to this</button>}
                </div>
              ))}
            </div>
          </>}
          {!query && sec === "account" && account?.signed_in && <>
            <div className="grp" style={{ margin: "22px 0 8px 2px" }}>Signing out</div>
            <div className="card" style={{ padding: 16 }}>
              <div className="sub">Modal has no log-out command. To cut this computer off from your account:</div>
              <ol style={{ margin: "8px 0 0", paddingLeft: 18, lineHeight: 1.8 }}>
                <li>Delete its token at <a href="https://modal.com/settings/tokens" target="_blank" rel="noreferrer">modal.com/settings/tokens</a>. It stops working at once.</li>
                <li>Optional: remove that account from the file <span className="m">.modal.toml</span> in your user folder.</li>
              </ol>
            </div>
          </>}
          {!query && sec === "account" && <div className="sub" style={{ marginTop: 16 }}>gpuflare is a front end for Modal. Anything you do here, you can also do with Modal itself and its command line.</div>}

          {groups.map(([g, rs]) => (
            <div key={g}>
              <div className="grp" style={{ margin: "22px 0 8px 2px" }}>{g}</div>
              <div className="card" style={{ padding: 0 }}>
                {rs.map(r => (
                  <div key={r.title} className="row">
                    <span className="rico"><r.icon size={16} /></span>
                    <div style={{ minWidth: 0 }}><div className="rt">{r.title}</div>{r.desc && <div className="sub" style={{ marginTop: 1, overflowWrap: "anywhere" }}>{r.desc}</div>}</div>
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>{r.ctl}</div>
                  </div>
                ))}
              </div>
            </div>
          ))}

          {!query && sec === "storage" && (
            <div>
              <div className="grp" style={{ margin: "22px 0 8px 2px" }}>Modal volume “{vol?.volume ?? "gpuflare-files"}” {vol ? `· ${bytes(vol.bytes)} in total` : ""}</div>
              <div className="card" style={{ padding: 0 }}>
                {volErr && <div className="bad" style={{ padding: 16 }}>{volErr}</div>}
                {!vol && !volErr && <div className="sub" style={{ padding: 16 }}>Loading…</div>}
                {vol && !vol.jobs.length && <div className="sub" style={{ padding: 16 }}>Nothing stored on Modal.</div>}
                {vol?.jobs.map(j => (
                  <div key={j.job} className="row" style={{ gridTemplateColumns: "34px 1fr auto auto" }}>
                    <span className="rico"><IconCloud size={16} /></span>
                    <div><div className="rt m">{j.job}</div>
                      <div className="sub">{bytes(j.bytes)}, {j.files} file{j.files === 1 ? "" : "s"} · {j.pulled ? <span className="ok">downloaded</span> : <span className="warn">not downloaded yet</span>}</div></div>
                    <span />
                    <button className={"btn" + (confirm === j.job ? " dng" : "")} disabled={j.active} title={j.active ? "A run of this job is still going" : ""} onClick={() => del(j.job)}
                      onBlur={() => setConfirm("")}>{confirm === j.job ? "Click again to delete" : "Delete from Modal"}</button>
                  </div>
                ))}
              </div>
              <div className="sub muted" style={{ marginTop: 8 }}>Storage on Modal is billed by Modal. Deleting removes the job's uploaded files, frames and results from the cloud; anything you downloaded stays on this computer.</div>
            </div>
          )}

          {!query && sec === "keys" && (
            <div className="card" style={{ marginTop: 22, padding: 0 }}>
              {KEYS.map(([a, k], i) => (
                <div key={a} className="row" style={{ gridTemplateColumns: "1fr auto", borderTop: i ? undefined : 0 }}>
                  <span>{a}</span><span style={{ display: "flex", gap: 4 }}>{k.split(" ").map(x => <span key={x} className="kbd">{x}</span>)}</span>
                </div>
              ))}
            </div>
          )}
          {!query && sec === "keys" && <div className="sub muted" style={{ marginTop: 8 }}>Some browsers reserve Ctrl N and Ctrl O. They work in the desktop app.</div>}
          {!query && sec === "updates" && <div className="sub muted" style={{ marginTop: 8 }}>Python {about?.python} on {about?.platform}. <IconRefresh size={11} style={{ verticalAlign: -1 }} /> The Doctor page checks whether the Modal client has an update.</div>}
          {query && !visible.length && <div className="sub" style={{ marginTop: 22 }}>No settings match. Try another word.</div>}
          <div style={{ height: 24 }} />
        </div>
      </div>
      {browse && <FileBrowser title="Choose the output folder" mode="dir" start={s.output_folder} onPick={p => { save({ output_folder: p }); setBrowse(false); }} onClose={() => setBrowse(false)} />}
    </>
  );
}
