import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { IconCheck, IconX } from "@tabler/icons-react";
import { api, sse } from "./api";
import { Modal } from "./components";
import type { Account, Gpu, Job, Run, Settings, Stats } from "./types";
import { joinPath, isLive } from "./util";

export type Page = "new" | "runs" | "prompts" | "doctor" | "settings";
interface Toast { id: number; msg: string; err?: boolean }
/** A yes/no popup before something that can't be taken back. */
export interface Question { title: string; body: string; yes: string; danger?: boolean }

/** What the window shows. Nothing of the app is drawn until the sign-in check has answered. */
export type Screen = "checking" | "signin" | "welcome" | "setup" | "app";
interface Ctx {
  settings: Settings | null; saveSettings: (p: Partial<Settings>) => Promise<void>; resetSettings: () => Promise<void>;
  gpus: Gpu[]; runs: Run[]; refreshRuns: () => Promise<void>; stats: Stats | null;
  account: Account | null; refreshAccount: () => Promise<void>;
  ask: (q: Question) => Promise<boolean>;
  screen: Screen; accountError: boolean; openWelcome: () => void; closeWelcome: (to: Page) => void; openSetup: () => void; finishSetup: () => void;
  toast: (msg: string, err?: boolean) => void;
  page: Page; go: (p: Page) => void;
  selectedRun: string | null; selectRun: (id: string | null) => void;
  seed: Job | null; startFrom: (j: Job) => void;
}
const C = createContext<Ctx>(null as unknown as Ctx);
export const useApp = () => useContext(C);

const ACCENTS: Record<string, string | null> = { flare: "#E2531B", cobalt: "#2F6FEB", violet: "#7A5AF8", teal: "#0F9F8F", graphite: null };
const hexA = (h: string, a: number) => { const n = parseInt(h.slice(1), 16); return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`; };

export function Provider({ children }: { children: ReactNode }) {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [gpus, setGpus] = useState<Gpu[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [account, setAccount] = useState<Account | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [page, setPage] = useState<Page>("runs");
  const [selectedRun, selectRun] = useState<string | null>(null);
  const [screen, setScreen] = useState<Screen>("checking");
  const [accountError, setAccountError] = useState(false);
  const [question, setQuestion] = useState<(Question & { answer: (yes: boolean) => void }) | null>(null);
  const ask = useCallback((q: Question) => new Promise<boolean>(resolve =>
    setQuestion({ ...q, answer: yes => { setQuestion(null); resolve(yes); } })), []);
  const [seed, setSeed] = useState<Job | null>(null);
  const seen = useRef<Record<string, string>>({});          // run id -> last seen state, to notice transitions
  const warned = useRef<Set<string>>(new Set());            // runs already warned about 80% of the cap
  const first = useRef(true);

  const toast = useCallback((msg: string, err = false) => {
    const id = Date.now() + Math.random();
    setToasts(t => [...t, { id, msg, err }]);
    if (!err) setTimeout(() => setToasts(t => t.filter(x => x.id !== id)), 2200);      // errors wait for "OK"
  }, []);

  const refreshRuns = useCallback(async () => { try { setRuns(await api<Run[]>("/runs")); } catch { /* offline: keep the last list */ } }, []);
  const refreshAccount = useCallback(async () => {
    try { setAccount(await api<Account>("/account")); setAccountError(false); } catch { setAccountError(true); }
  }, []);

  const saveSettings = useCallback(async (p: Partial<Settings>) => {
    setSettings(s => (s ? { ...s, ...p } as Settings : s));          // optimistic: the page reacts at once
    try { setSettings(await api<Settings>("/settings", { method: "PUT", json: p })); }
    catch (e: any) { toast(e.message, true); setSettings(await api<Settings>("/settings")); }
  }, [toast]);
  const resetSettings = useCallback(async () => { setSettings(await api<Settings>("/settings/reset", { method: "POST" })); }, []);

  useEffect(() => {
    api<Settings>("/settings").then(setSettings).catch(e => toast(e.message, true));
    api<{ gpus: Gpu[] }>("/gpus").then(g => setGpus(g.gpus)).catch(() => {});
    refreshAccount(); refreshRuns();
    window.addEventListener("focus", refreshAccount);       // back from modal.com or a terminal: the sign-in may have changed
    const a = setInterval(refreshRuns, 4000);
    const b = setInterval(() => api<Stats>("/stats").then(setStats).catch(() => {}), 6000);
    api<Stats>("/stats").then(setStats).catch(() => {});
    return () => { clearInterval(a); clearInterval(b); window.removeEventListener("focus", refreshAccount); };
  }, [refreshAccount, refreshRuns, toast]);

  // Signing in to Modal is required: nothing of the app is reachable without it, at start-up or later.
  // People who have used gpuflare before go straight back once signed in; first-timers also see the payment step.
  // Then, once, the look-and-feel setup. Both answers are awaited first, so no screen appears only to be replaced.
  useEffect(() => {
    if (!account || !settings) return;
    if (!account.signed_in) {
      if (screen === "checking" || screen === "app" || screen === "setup") setScreen(screen !== "checking" || account.expired || runs.length ? "signin" : "welcome");
    } else if (screen === "checking" || screen === "signin") setScreen(settings.onboarded ? "app" : "setup");
  }, [account, settings, screen, runs.length]);
  const openWelcome = useCallback(() => setScreen("welcome"), []);
  const closeWelcome = useCallback((to: Page) => { setPage(to); setScreen(settings?.onboarded ? "app" : "setup"); }, [settings?.onboarded]);
  const openSetup = useCallback(() => setScreen("setup"), []);
  const finishSetup = useCallback(() => { saveSettings({ onboarded: true }); setScreen("app"); }, [saveSettings]);

  // Modal's browser sign-in finishes on its own: poll until it does
  useEffect(() => {
    if (!account?.login_running) return;
    const t = setInterval(refreshAccount, 2000);
    return () => clearInterval(t);
  }, [account?.login_running, refreshAccount]);

  // a sign-in started here has just succeeded
  const wasWaiting = useRef(false);
  useEffect(() => {
    if (wasWaiting.current && account && !account.login_running && account.signed_in && !account.login_failed) toast("Signed in to Modal");
    wasWaiting.current = !!account?.login_running;
  }, [account, toast]);

  // appearance
  useEffect(() => {
    if (!settings) return;
    const dark = settings.theme === "dark" || (settings.theme === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
    const r = document.documentElement;
    r.dataset.theme = dark ? "dark" : "light";
    const acc = ACCENTS[settings.accent] ?? (dark ? "#ECEDEF" : "#17171A");
    r.style.setProperty("--fl", acc);
    r.style.setProperty("--flb", settings.accent === "graphite" ? (dark ? "rgba(255,255,255,.07)" : "rgba(23,23,26,.06)") : hexA(acc, dark ? .16 : .08));
    r.style.setProperty("--fs", (14 * settings.text_scale).toFixed(1) + "px");
    r.style.setProperty("--on-fl", settings.accent === "graphite" && dark ? "#090A10" : "#FFFFFF");
    r.dataset.motion = settings.motion ? "on" : "off";
  }, [settings?.theme, settings?.accent, settings?.text_scale, settings?.motion]); // eslint-disable-line react-hooks/exhaustive-deps

  // when a run ends: tell the user, then download it if they asked for that
  useEffect(() => {
    if (!settings || !runs.length) return;
    const rate = Object.fromEntries(gpus.map(g => [g.name, g.usd_per_second]));
    for (const r of runs) {
      const prev = seen.current[r.id];
      seen.current[r.id] = r.state;
      if (r.state === "running" && r.spawned && rate[r.gpu] && !warned.current.has(r.id)) {
        const spent = r.count * Math.min(Date.now() / 1000 - r.spawned, r.timeout_s) * rate[r.gpu];
        if (spent >= 0.8 * r.max_cost) { warned.current.add(r.id); if (settings.notify.cap80) notify(`Spending reached 80% of the $${r.max_cost.toFixed(2)} cap`, r.job, settings.notify.sound); }
      }
      if (first.current || !prev || !isLive(prev) || isLive(r.state)) continue;
      const name = r.kind === "test" ? `${r.job} test render` : r.job;
      if (r.state === "done") {
        if (settings.notify.done) notify(`${name} finished`, r.cost != null ? `Cost about $${r.cost.toFixed(2)}` : "", settings.notify.sound);
        toast(`${name} finished`);
        if (r.kind === "run" && settings.auto_download && settings.output_folder) autoPull(r);
      } else if (settings.notify.fail) {
        notify(`${name} ${r.state === "capped" ? "hit the spend cap" : r.state}`, r.error?.message || "", settings.notify.sound);
        toast(`${name} ${r.state}`, r.state !== "cancelled");
      }
    }
    first.current = false;
    async function autoPull(r: Run) {
      const dest = joinPath(settings!.output_folder, r.job);
      try {
        await api(`/runs/${r.id}/pull`, { method: "POST", json: { dest } });
        await sse(`/runs/${r.id}/pull/events`, (ev, d) => {
          if (ev === "pull_done") { toast(`Downloaded to ${d.dest}`); if (settings!.open_on_finish) api(`/runs/${r.id}/open-folder`, { method: "POST" }).catch(() => {}); }
          if (ev === "pull_error") toast(`Download failed: ${d.message}`, true);
        });
      } catch (e: any) { toast(`Download failed: ${e.message}`, true); }
    }
  }, [runs]); // eslint-disable-line react-hooks/exhaustive-deps

  const value = useMemo<Ctx>(() => ({
    settings, saveSettings, resetSettings, gpus, runs, refreshRuns, stats, account, refreshAccount, toast, ask, screen, accountError, openWelcome, closeWelcome, openSetup, finishSetup,
    page, go: setPage, selectedRun, selectRun, seed, startFrom: (j: Job) => { setSeed(j); setPage("new"); },
  }), [settings, saveSettings, resetSettings, gpus, runs, refreshRuns, stats, account, refreshAccount, toast, ask, screen, accountError, openWelcome, closeWelcome, openSetup, finishSetup, page, selectedRun, seed]);

  const pop = toasts[toasts.length - 1];      // one popup at a time, newest first
  return (
    <C.Provider value={value}>
      {children}
      {pop && (
        <div className={"popwrap" + (pop.err ? " block" : "")} role={pop.err ? "alertdialog" : "status"}>
          <div className={"pop" + (pop.err ? " err" : "")} key={pop.id}>
            <span className="popico">{pop.err ? <IconX size={30} /> : <IconCheck size={30} />}</span>
            <div>{pop.msg}</div>
            {pop.err && <button className="btn ink lg" autoFocus onClick={() => setToasts(t => t.filter(x => x.id !== pop.id))}>OK</button>}
          </div>
        </div>
      )}
      {question && (
        <Modal title={question.title} small onClose={() => question.answer(false)}>
          <div className="dialog">
            <div>{question.body}</div>
            <div className="actions">
              <button className="btn lg" onClick={() => question.answer(false)}>Cancel</button>
              <button className={"btn ink lg" + (question.danger ? " dng" : "")} autoFocus onClick={() => question.answer(true)}>{question.yes}</button>
            </div>
          </div>
        </Modal>
      )}
    </C.Provider>
  );
}

function notify(title: string, body: string, sound: boolean) {
  try {
    if (!("Notification" in window)) return;
    const show = () => { new Notification(title, { body, silent: !sound }); };
    if (Notification.permission === "granted") show();
    else if (Notification.permission === "default") Notification.requestPermission().then(p => p === "granted" && show());
  } catch { /* notifications are a nicety */ }
}
export { notify };
