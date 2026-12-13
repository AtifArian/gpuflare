import { ReactNode, useState } from "react";
import { IconArrowRight, IconCheck, IconCreditCard, IconExternalLink, IconFlame, IconLogin, IconUserCircle } from "@tabler/icons-react";
import { api } from "../api";
import { Modal, useCopy } from "../components";
import { useApp } from "../store";

/** The one sign-in control: a button, and a popup while Modal waits for the browser. */
export function SignIn({ label = "Sign in with Modal", className = "btn ink lg" }) {
  const { account, refreshAccount, toast } = useApp();
  const [starting, setStarting] = useState(false);
  const post = async (path: string) => {
    try { await api(path, { method: "POST" }); await refreshAccount(); } catch (e: any) { toast(e.message, true); }
  };
  const waiting = account?.login_running;
  return (
    <>
      <button className={className} disabled={starting || waiting} onClick={async () => { setStarting(true); await post("/account/login"); setStarting(false); }}>
        {starting ? <span className="ring sm" /> : <IconLogin size={17} />}{starting ? "Opening your browser…" : label}
      </button>
      {waiting && (
        <Modal title="Finish in your browser" small keepOpen onClose={() => post("/account/login/cancel")}>
          <div className="dialog">
            <span className="ring" />
            <div>Approve the request on Modal's page.<br /><span className="sub">This window moves on by itself.</span></div>
            {account.login_code && <div className="code m">{account.login_code}<span className="sub">Type this code if Modal asks</span></div>}
            {account.login_url && <a className="btn lg" href={account.login_url} target="_blank" rel="noreferrer"><IconExternalLink size={16} />Open the sign-in page</a>}
            <button className="linkbtn" onClick={() => post("/account/login/cancel")}>Cancel</button>
          </div>
        </Modal>
      )}
      {account?.login_failed && <div className="sub warn" style={{ marginTop: 10 }}>Sign-in did not finish. Try again, or run <span className="m">gpuflare login</span> in a terminal.</div>}
    </>
  );
}

function Step({ icon, done, title, children }: { icon: ReactNode; done?: boolean; title: string; children: ReactNode }) {
  return (
    <div className={"card step" + (done ? " done" : "")}>
      <span className="stepico">{done ? <IconCheck size={22} /> : icon}</span>
      <div style={{ minWidth: 0, flex: 1 }}>
        <div className="q2" style={{ marginBottom: 4 }}>{title}</div>
        {children}
      </div>
    </div>
  );
}

export default function Welcome() {
  const { account, screen, closeWelcome, refreshAccount, toast } = useApp();
  const copy = useCopy(toast);
  const signedIn = !!account?.signed_in;
  const returning = screen === "signin";            // signs in again, then goes straight to the app
  const others = returning ? account?.profiles.filter(p => !p.active) ?? [] : [];
  const switchTo = async (name: string) => {
    try { await api("/account/switch", { method: "POST", json: { name } }); await refreshAccount(); }
    catch (e: any) { toast(e.message, true); }
  };
  return (
    <div className="gate welcome">
      <div className="pitch">
        <span className="wordmark"><IconFlame size={18} />gpuflare</span>
        <h2>Your projects,<br /><em>on cloud GPUs.</em></h2>
        <p>Render Blender animations and train your notebooks on powerful hardware, from your own laptop.</p>
        <div className="perks"><span>$30 free compute a month</span><span>Kaggle links work</span><span>Pay by the second</span></div>
      </div>
      <div className="gatebox">
        <div style={{ marginBottom: 6 }}>
          <h1>{returning ? "Sign in again" : "Welcome to gpuflare"}</h1>
          <div className="lead">{!returning ? "Two quick steps and you are ready."
            : account?.expired ? "Your saved Modal token was deleted or has expired." : "You are signed out of Modal on this computer."}</div>
        </div>

        <Step icon={<IconUserCircle size={22} />} done={signedIn} title={signedIn ? `Signed in${account?.workspace ? " as " + account.workspace : ""}` : "Sign in to Modal"}>
          {!signedIn && <>
            <div className="sub" style={{ marginBottom: 14 }}>Modal is the cloud that runs your GPUs.{!returning && <> No account yet? <a href="https://modal.com" target="_blank" rel="noreferrer">Create a free one</a> first.</>}</div>
            <SignIn />
            <div className="sub muted" style={{ marginTop: 12 }}>
              Or run <span className="m">gpuflare login</span> in a terminal <button className="linkbtn" onClick={() => copy("gpuflare login", "Command copied")}>Copy</button>
            </div>
            {others.map(p => <button key={p.name} className="btn" style={{ marginTop: 8, marginRight: 8 }} onClick={() => switchTo(p.name)}><IconUserCircle size={16} />Use {p.name}</button>)}
          </>}
        </Step>

        {!returning && <>
          <Step icon={<IconCreditCard size={22} />} title="Add a payment method in Modal">
            <div className="sub" style={{ marginBottom: 14 }}>You get <b>$30 of free compute every month</b>. Modal needs a card before it runs GPU jobs; set a spending limit while you are there.</div>
            <button className="btn" onClick={() => window.open("https://modal.com/settings", "_blank", "noopener")}><IconExternalLink size={15} />Open Modal billing</button>
          </Step>
          <button className="btn ink lg wide" disabled={!signedIn} onClick={() => closeWelcome("new")}>
            {signedIn ? <>Next: make it yours<IconArrowRight size={18} /></> : "Sign in to continue"}
          </button>
        </>}

        <div className="sub muted" style={{ textAlign: "center", marginTop: 8 }}>Anything you can do here, you can also do with Modal itself and its command line.<br />gpuflare never sees or stores your token.</div>
      </div>
    </div>
  );
}
