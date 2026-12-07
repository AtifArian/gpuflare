import { useState } from "react";
import { IconCheck, IconExternalLink, IconFlame, IconLogin } from "@tabler/icons-react";
import { api } from "../api";
import { useCopy } from "../components";
import { useApp } from "../store";

/** The one sign-in control: button, then what to do while Modal waits for the browser. */
export function SignIn({ label = "Sign in with Modal", className = "btn ink lg" }) {
  const { account, refreshAccount, toast } = useApp();
  const [starting, setStarting] = useState(false);
  const post = async (path: string) => {
    try { await api(path, { method: "POST" }); await refreshAccount(); } catch (e: any) { toast(e.message, true); }
  };
  const waiting = account?.login_running;
  return (
    <div>
      <button className={className} disabled={starting || waiting} onClick={async () => { setStarting(true); await post("/account/login"); setStarting(false); }}>
        <IconLogin size={15} />{waiting ? "Waiting for your browser…" : starting ? "Opening your browser…" : label}
      </button>
      {waiting && (
        <div className="sub" style={{ marginTop: 10 }}>
          Approve the request in your browser; this page updates by itself.
          {account.login_url && <div>Nothing opened? <a href={account.login_url} target="_blank" rel="noreferrer">Open the sign-in page</a></div>}
          {account.login_code && <div>If it asks for a code: <b className="m">{account.login_code}</b></div>}
          <button className="linkbtn" onClick={() => post("/account/login/cancel")}>Cancel</button>
        </div>
      )}
      {account?.login_failed && <div className="sub warn" style={{ marginTop: 10 }}>Sign-in did not finish. Try again, or run <span className="m">modal setup</span> in a terminal.</div>}
    </div>
  );
}

function Step({ n, done, title, children }: { n: number; done?: boolean; title: string; children: React.ReactNode }) {
  return (
    <div className="card" style={{ display: "flex", gap: 14, padding: 20, textAlign: "left" }}>
      <span style={{ flex: "none", width: 28, height: 28, borderRadius: "50%", display: "grid", placeItems: "center", fontWeight: 600,
        background: done ? "var(--ok)" : "var(--flb)", color: done ? "var(--bg)" : "var(--fl)" }}>{done ? <IconCheck size={16} /> : n}</span>
      <div style={{ minWidth: 0, flex: 1 }}>
        <div style={{ fontWeight: 600, fontSize: 15, marginBottom: 4 }}>{title}</div>
        {children}
      </div>
    </div>
  );
}

export default function Welcome() {
  const { account, closeWelcome, toast } = useApp();
  const copy = useCopy(toast);
  const signedIn = !!account?.signed_in;
  const again = !!account?.expired;
  return (
    <div style={{ height: "100%", overflow: "auto" }}>
      <div style={{ maxWidth: 560, margin: "0 auto", padding: "48px 20px", display: "flex", flexDirection: "column", gap: 14 }}>
        <div style={{ textAlign: "center", marginBottom: 8 }}>
          <IconFlame size={34} color="var(--fl)" />
          <h1 style={{ margin: "8px 0 4px", fontSize: 24 }}>{again && !signedIn ? "Sign in again" : "Welcome to gpuflare"}</h1>
          <div className="sub">{again && !signedIn ? "Your saved Modal token was deleted or has expired."
            : "Run Blender renders and Python scripts on cloud GPUs. Set up once."}</div>
        </div>

        <Step n={1} done={signedIn} title={signedIn ? `Signed in${account?.workspace ? " as " + account.workspace : ""}` : "Sign in to Modal"}>
          {!signedIn && <>
            <div className="sub" style={{ marginBottom: 12 }}>Modal is the cloud that runs your GPUs. No account yet? <a href="https://modal.com" target="_blank" rel="noreferrer">Create a free one</a> first.</div>
            <SignIn />
            <div className="sub muted" style={{ marginTop: 12 }}>
              Prefer a terminal? Run <span className="m">modal setup</span> <button className="linkbtn" onClick={() => copy("modal setup", "Command copied")}>Copy</button>
            </div>
          </>}
        </Step>

        <Step n={2} title="Add a payment method in Modal">
          <div className="sub" style={{ marginBottom: 12 }}>Modal includes <b>$30 of free compute every month</b>, but needs a card before it runs GPU jobs. Set a spending limit while you are there.</div>
          <button className="btn" onClick={() => window.open("https://modal.com/settings", "_blank", "noopener")}><IconExternalLink size={14} />Open Modal billing</button>
        </Step>

        <button className="btn ink lg" style={{ justifyContent: "center", marginTop: 6 }} disabled={!signedIn} onClick={() => closeWelcome("new")}>
          {signedIn ? "Start your first job" : "Sign in to continue"}
        </button>
        {!signedIn && <button className="linkbtn" style={{ alignSelf: "center" }} onClick={() => closeWelcome()}>Skip for now</button>}
        <div className="sub muted" style={{ textAlign: "center", marginTop: 10 }}>Anything you can do here, you can also do with Modal itself and its command line. gpuflare never sees or stores your token.</div>
      </div>
    </div>
  );
}
