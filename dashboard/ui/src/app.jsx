// The dashboard's React app: logging in, the frame around every page (menu, server picker, theme,
// language, security alerts) and the Overview page. The other pages are in their own files; the
// helpers in legacy.js reach the app through `bridge`.
import { useCallback, useEffect, useRef, useState } from "react";
import * as L from "./legacy.js";
import { Logs, Notifications, Servers, Updates, easyInstall } from "./pages.jsx";
import { Health } from "./health.jsx";
import { Players } from "./players.jsx";
import { Mods } from "./mods.jsx";
import { Config } from "./config.jsx";
import { Settings, TwoStep } from "./settings.jsx";
import { cacheGet, cachedApi, cacheClear, PageWait, Skel, SkelCard, ask, plural, everyVisible, useEveryVisible } from "./ui.jsx";
import { Checklist, QuickSearch } from "./extras.jsx";
import { Games } from "./games.jsx";
import "./feedback.jsx";           // 1.27: registers L.dialogs.feedback (Send feedback, "Report a problem" on error cards)

// What the most used pages ask for first: fetched quietly in the background after logging in, so they open
// without waiting. [page, path]: only the pages this account can open, and only when the browser is idle (1.26).
const PREFETCH = [["overview", "/api/overview"], ["overview", "/api/checklist"], ["players", "/api/players"], ["players", "/api/bans"],
  ["config", "/api/config"], ["config", "/api/allowlist"], ["config", "/api/mapvote"], ["config", "/api/restarts"], ["config", "/api/vehicles"],
  ["config", "/api/tools"], ["config", "/api/preset"], ["config", "/api/timed"], ["config", "/api/config/history"], ["config", "/api/templates"],
  ["config", "/api/rotation"], ["config", "/api/messages"], ["config", "/api/events"], ["config", "/api/moderation"], ["config", "/api/extras"],
  ["config", "/api/joinalerts"], ["mods", "/api/mods"], ["mods", "/api/mods/updates"], ["mods", "/api/plugins"],
  ["games", "/api/games"], ["games", "/api/laps"], ["games", "/api/laps/classes"]];
// Runs once the frame is drawn and the browser has a quiet moment; one call at a time. It stops when the
// tab is hidden or the frame goes away, and is skipped on "save data" and very slow connections.
function startPrefetch() {
  const c = navigator.connection || {};
  if (c.saveData || /2g/.test(c.effectiveType || "")) return () => {};
  const mine = new Set(L.myTabs().map(t => t[0]));
  const list = PREFETCH.filter(([t]) => mine.has(t)).map(([, p]) => p);
  let stop = false, idle = 0;
  const run = async () => {
    for (const p of list) {
      if (stop || document.hidden) return;
      if (cacheGet(p) !== undefined) continue;
      try { await cachedApi(p); } catch (e) {}
      await new Promise(r => setTimeout(r, 60));
    }
  };
  const t = setTimeout(() => { idle = window.requestIdleCallback ? window.requestIdleCallback(run, { timeout: 4000 }) : setTimeout(run, 0); }, 900);
  return () => { stop = true; clearTimeout(t); if (idle && window.cancelIdleCallback) window.cancelIdleCallback(idle); };
}

// The browser tab's name: "Logs - Racing server - BeamMP EasyServer", with ⚠️ while a security alert is on.
const TITLE = { page: "", alert: false };
function setTitle(x) {
  Object.assign(TITLE, x);
  const { SERVERS, SERVER } = S(), srv = SERVERS.length > 1 && (SERVERS.find(s => s.id === SERVER) || {}).name;
  document.title = (TITLE.alert ? "⚠️ " : "") + [TITLE.page && L.tr(TITLE.page), srv, "BeamMP EasyServer"].filter(Boolean).join(" - ");
}

const S = () => L.state();
// 1.21.1: a read-only account (built-in role "viewer") doesn't get buttons the server only refuses
const isViewer = () => { const r = L.myRole(); return !(r && r.perms) && (r ? r.role : S().SESSION.role) === "viewer"; };
const Icon = ({ n, style }) => <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" style={style} dangerouslySetInnerHTML={{ __html: L.I[n] }} />;
const Logo = () => <div className="logo" dangerouslySetInnerHTML={{ __html: L.LOGO_SVG }} />;
const Ip = ({ children }) => <span className="ipb" title="Hidden - click to show">{children}</span>;

function LangSelect({ onChange, style }) {
  const { LANG, LANGS } = S();
  return (
    <select className="langpick" aria-label="Language" data-notr value={LANG} style={style} onChange={e => onChange(e.target.value)}>
      {LANGS.map(([c, n]) => <option key={c} value={c}>{n}</option>)}
    </select>
  );
}

/* ------------------------------------------------------------------ before logging in */
function AuthCard({ onLang, children }) {
  return (
    <div className="center"><div className="card authcard">
      <div className="row"><Logo /><span className="spacer" /><LangSelect onChange={onLang} /></div>
      {children}
    </div></div>
  );
}

// 1.26: every sign-in screen shows its error the same way: red, read out by screen readers, and it stays
// until the next try. The line keeps its space, so the card doesn't jump when an error appears.
const FormError = ({ msg }) => <p className="small" role="alert" style={{ color: "var(--critical)", minHeight: "1.5em", margin: "8px 0 0" }}>{msg}</p>;

// "Forgot your password?" on the login screen: what to do on this kind of server. Under it (1.27) "Report a problem":
// no session here, so no report, only a plain link to GitHub's issue forms.
function ForgotHelp() {
  const [open, setOpen] = useState(false);
  const ses = S().SESSION || {};
  return (
    <div style={{ marginTop: 10 }}>
      <button type="button" className="btn ghost sm" aria-expanded={open} onClick={() => setOpen(!open)}>Forgot your password?</button>
      {open && <div className="small muted" style={{ marginTop: 8 }}>
        <p>Team members: ask the owner. The owner can set a new password for you in Settings → Users &amp; roles.</p>
        {ses.container ? <p>Owner: set Reset dashboard login (EASY_RESET_LOGIN) to 1 in your hosting panel and restart the server. Then log in with the password from EASY_OWNER_PASSWORD.</p>
          : ses.platform === "windows" ? <p>Owner: on the server computer, double-click Reset-Dashboard-Login.bat in the BeamMP server folder. Then open the dashboard on that computer and make a new password.</p>
          : ses.mac ? <p>{"Owner on a Mac: in Terminal, run "}<span className="mono">limactl shell easyserver -- sudo beammp reset-login</span></p>
          : <p>{"Owner on Linux: on the server computer, run "}<span className="mono">sudo beammp reset-login</span></p>}
      </div>}
      <p className="small" style={{ margin: "8px 0 0" }}><a href="https://github.com/Csabika-dev/beammp-easyserver/issues/new/choose" target="_blank" rel="noopener noreferrer">Report a problem</a></p>
    </div>
  );
}

function Setup({ onLang, boot }) {
  const [p1, setP1] = useState(""), [p2, setP2] = useState(""), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  // Docker: there is no screen on the server, so the first password comes from the hosting panel
  if (S().SESSION.container) return (
    <AuthCard onLang={onLang}><h1>{"Set a password in your hosting panel"}</h1>
      <p className="sub">Put a password of at least 12 characters in EASY_OWNER_PASSWORD (Pterodactyl: the "Dashboard password" field on the Startup tab), then restart the server.</p>
    </AuthCard>
  );
  if (!S().SESSION.setup_allowed) return (
    <AuthCard onLang={onLang}><h1>Almost ready</h1>
      <p className="sub">Open this dashboard once on the server computer itself (<span className="mono">http://localhost:{location.port || 30815}</span>) to create the password.</p>
    </AuthCard>
  );
  // A real form (1.26): Enter sends it, and a problem shows under the button instead of a short toast
  const go = async ev => {
    ev.preventDefault();
    if (busy) return;                                     // no double submit
    if (p1.length < 8) return setErr("Use at least 8 characters");
    if (p1 !== p2) return setErr("The passwords don't match");
    setErr(""); setBusy(true);
    try { await L.api("/api/setup", { json: { password: p1 } }); boot(); } catch (e) { setBusy(false); setErr(e.message); }
  };
  return (
    <AuthCard onLang={onLang}><h1>Create a password</h1><p className="sub">You'll use it to open the dashboard from any device.</p>
      <form onSubmit={go}>
        <label className="f"><span>Password</span><input type="password" autoComplete="new-password" autoFocus value={p1} onChange={e => setP1(e.target.value)} /><small>At least 8 characters. 12+ if you want access from the internet later.</small></label>
        <label className="f"><span>Repeat password</span><input type="password" autoComplete="new-password" value={p2} onChange={e => setP2(e.target.value)} /></label>
        <button className="btn primary" type="submit" disabled={busy}>Create password</button>
        <FormError msg={err} />
      </form>
    </AuthCard>
  );
}

function Login({ onLang, boot, msg: msg0, needCode: need0 }) {
  const ses = S().SESSION;
  const [user, setUser] = useState(""), [pw, setPw] = useState(""), [code, setCode] = useState("");
  const [needCode, setNeedCode] = useState(!!(need0 || ses.totp));
  const [remember, setRemember] = useState(L.store.get("es-remember", L.IN_APP ? "1" : "0") === "1");
  const [msg, setMsg] = useState(msg0 || ""), [busy, setBusy] = useState(false);
  const submit = async ev => {
    ev.preventDefault();
    setBusy(true); setMsg(""); L.store.set("es-remember", remember ? "1" : "0");
    try {
      await L.api("/api/login", { json: { user: user.trim(), password: pw, code, remember } });
      // Lets the browser's password manager offer to save the password (Chrome / Edge / Android; others save on submit)
      try { if (window.PasswordCredential) await navigator.credentials.store(new window.PasswordCredential({ id: user.trim() || "owner", password: pw, name: "BeamMP Dashboard" })); } catch (e) {}
      boot();
    } catch (e) { setMsg(e.message); if (e.data && e.data.need_code) setNeedCode(true); setBusy(false); }
  };
  const discord = async () => {
    L.store.set("es-remember", remember ? "1" : "0");
    try { location.href = (await L.api("/api/discord/start", { method: "POST" })).url; } catch (e) { setMsg(e.message); }
  };
  return (
    <AuthCard onLang={onLang}><h1>BeamMP EasyServer</h1><p className="sub">Log in to manage your server.</p>
      <form autoComplete="on" onSubmit={submit}>
        <label className="f"><span>Name <span className="muted">(leave empty if you're the owner)</span></span><input type="text" autoComplete="username" spellCheck="false" maxLength={24} value={user} onChange={e => setUser(e.target.value)} /></label>
        <label className="f"><span>Password</span><input type="password" autoComplete="current-password" autoFocus value={pw} onChange={e => setPw(e.target.value)} /></label>
        {needCode && <label className="f"><span>Two-step code</span><input type="text" inputMode="numeric" autoComplete="one-time-code" maxLength={7} placeholder="123456" value={code} onChange={e => setCode(e.target.value)} /><small>From your authenticator app (only if two-step login is on for your account)</small></label>}
        <label className="toggle" style={{ border: 0, padding: "4px 0 12px" }}><input type="checkbox" checked={remember} onChange={e => setRemember(e.target.checked)} /><span><b>Stay logged in on this device</b><small>For 30 days. Only turn this on on your own phone or computer. Log out (or Settings → Remembered devices) to forget it</small></span></label>
        <button className="btn primary" type="submit" disabled={busy}>Log in</button>
        {ses.discord_login && <button className="btn" type="button" style={{ marginLeft: 8 }} onClick={discord}>Sign in with Discord</button>}
        <FormError msg={msg} />
      </form>
      <ForgotHelp />
    </AuthCard>
  );
}

function DiscordCode({ onLang, retry, onCode }) {
  const [code, setCode] = useState("");
  return (
    <AuthCard onLang={onLang}><h1>Two-step code</h1><p className="sub">Discord said it's you. Now the code from your authenticator app.</p>
      <form onSubmit={e => { e.preventDefault(); onCode(code); }}>
        <label className="f"><span>Two-step code</span><input type="text" inputMode="numeric" autoComplete="one-time-code" maxLength={7} placeholder="123456" autoFocus value={code} onChange={e => setCode(e.target.value)} /></label>
        <button className="btn primary" type="submit">Log in</button><FormError msg={retry ? "That code didn't work - try the next one." : ""} />
      </form>
    </AuthCard>
  );
}

const Qr = ({ size, path, px = 200, label }) => {
  const n = Number(size) || 0, qp = /^[MhvzZ0-9 -]*$/.test(path || "") ? path : "";
  if (!n || !qp) return null;
  return (
    <div style={{ background: "#fff", padding: 12, borderRadius: 8, display: "inline-block", margin: "6px 0" }}>
      <svg width={px} height={px} viewBox={`-4 -4 ${n + 8} ${n + 8}`} shapeRendering="crispEdges" role="img" aria-label={label}>
        <rect x="-4" y="-4" width={n + 8} height={n + 8} fill="#fff" /><path d={qp} fill="#000" />
      </svg>
    </div>
  );
};

function TeamInvite({ onLang, tok, boot }) {
  const [d, setD] = useState(null);
  const [f, setF] = useState({ name: "", pw: "", pw2: "", code: "" }), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  useEffect(() => { (async () => { try { setD(await (await fetch("/api/teaminvite/info?t=" + encodeURIComponent(tok))).json()); } catch (e) { setD({ error: e.message }); } })(); }, [tok]);
  const set = k => e => setF({ ...f, [k]: e.target.value });
  const toLogin = () => { history.replaceState(null, "", location.pathname); boot(); };
  if (!d) return <AuthCard onLang={onLang}><p className="muted">Loading…</p></AuthCard>;
  if (d.error) return <AuthCard onLang={onLang}><h1>Invite</h1><p className="sub">{d.error}</p><button className="btn" onClick={toLogin}>Go to the login page</button></AuthCard>;
  const t = d.totp;
  const go = async ev => {
    ev.preventDefault();
    if (busy) return;
    if (f.pw !== f.pw2) return setErr("The passwords don't match");
    setErr(""); setBusy(true);
    try {
      const r = await fetch("/api/teaminvite/accept", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ t: tok, name: f.name.trim(), password: f.pw, code: t ? f.code : "" }) });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || "Didn't work");
      L.toast("Done - log in with your new name and password", 8000); toLogin();
    } catch (e) { setErr(e.message); setBusy(false); }
  };
  return (
    <AuthCard onLang={onLang}><h1>Join the team</h1>
      <p className="sub">You're invited to help run <b>{d.server}</b> as <b>{d.role}</b>{d.servers ? " (" + d.servers.join(", ") + ")" : ""}. Pick your login:</p>
      <form onSubmit={go}>
      <label className="f"><span>Your name</span><input type="text" maxLength={24} autoComplete="username" spellCheck="false" autoFocus placeholder="letters, numbers, . _ -" value={f.name} onChange={set("name")} /></label>
      <label className="f"><span>Password</span><input type="password" autoComplete="new-password" placeholder="at least 10 characters" value={f.pw} onChange={set("pw")} /></label>
      <label className="f"><span>Repeat password</span><input type="password" autoComplete="new-password" value={f.pw2} onChange={set("pw2")} /></label>
      {t && <>
        <p className="small">You may log in from the internet, so your account gets <b>two-step login</b>. Scan this with an authenticator app (Google Authenticator, Microsoft Authenticator, Aegis…):</p>
        <Qr size={t.qr_size} path={t.qr_path} label="QR code for two-step login" />
        <p className="small muted">Or type this key in the app: <span className="mono">{t.secret}</span></p>
        <label className="f"><span>6-digit code from the app</span><input type="text" inputMode="numeric" maxLength={7} autoComplete="one-time-code" value={f.code} onChange={set("code")} /></label>
      </>}
      <button className="btn primary" type="submit" disabled={busy}>Create my login</button><FormError msg={err} />
      </form>
    </AuthCard>
  );
}

// Docker: two-step login is required before anything else (the dashboard refuses everything else until then),
// so after the first login with the panel's password only this screen shows.
function TwoStepFirst({ onLang, boot, logout }) {
  return (
    <div className="center"><div style={{ width: "100%", maxWidth: 560 }}>
      <div className="card authcard" style={{ maxWidth: "none" }}><div className="row"><Logo /><span className="spacer" /><LangSelect onChange={onLang} /></div>
        <h1>Set up two-step login</h1><p className="sub">In the Docker version two-step login is required before you can use the dashboard.</p></div>
      <TwoStep s={{ totp: false }} reloadPage={boot} />
      <div className="row" style={{ marginTop: 12 }}><span className="spacer" /><button className="btn ghost sm" onClick={logout}>Log out</button></div>
    </div></div>
  );
}

/* ------------------------------------------------------------------ the frame */
function SecurityBar() {
  const [d, setD] = useState(null);
  const seen = useRef(new Set());
  const load = useCallback(async () => {
    const x = await L.api("/api/security");
    const a = x.active || [];
    setTitle({ alert: a.length > 0 });
    setD(x);
    // pop-up on this device (needs permission, given under Settings); clicking it stops the alert
    if (window.Notification && Notification.permission === "granted") a.filter(y => !seen.current.has(y.id + ":" + y.sent)).forEach(y => {
      seen.current.add(y.id + ":" + y.sent);
      try { const n = new Notification("⚠️ " + y.title, { body: "Click to stop these alerts.", tag: y.id, requireInteraction: true }); n.onclick = () => { window.focus(); L.stopAlerts(y.id); n.close(); }; } catch (e) {}
    });
  }, []);
  useEffect(() => {
    L.bridge.checkSecurity = () => load().catch(() => {});
    load().catch(() => {});
    const stop = everyVisible(() => load().catch(() => {}), 30000);     // rests while the tab is hidden (1.26)
    return () => { stop(); L.bridge.checkSecurity = async () => {}; };
  }, [load]);
  const a = (d && d.active) || [];
  if (!a.length) return <div id="secbar" />;
  return (
    <div id="secbar"><div className="secbar" role="alert"><div style={{ flex: 1 }}>
      <b>⚠️ Security alert{a.length > 1 ? "s (" + a.length + ")" : ""}</b>
      {a.slice(0, 3).map(x => <div className="small" key={x.id}><b>{x.title}</b>{(x.count > 1 ? " · " + x.count + " times" : "") + " · last " + L.fmtTime(x.last)}</div>)}
      <div className="small">{d.reminders && d.enabled ? "Sent to all your notification channels and repeated every 15 minutes until you stop it." : "Details under Notifications."}</div>
    </div><button className="btn sm" onClick={() => L.stopAlerts("all")}>Got it - stop alerts</button></div></div>
  );
}

// A required update (EASY_REQUIRED on the Stable branch is newer than this dashboard): red, on every page,
// and it can't be closed - it goes away once EasyServer is updated.
function RequiredBar() {
  const need = S().SESSION.easy_required;
  if (!need || !need.version) return null;
  // Automatic updates are on and nothing went wrong so far: it installs itself in tonight's quiet hours
  // (a required update doesn't wait the two days). The owner can also start it right away.
  const au = S().SESSION.easy_auto, owner = (S().SESSION.role || "owner") === "owner";
  const auto = !!(au && au.on && au.next_window && (!au.last_result || au.last_result === "ok"));
  const h = auto ? new Date(au.next_window * 1000).getHours() : 0, hh = x => L.hourText(x);
  const ver = need.version, t0 = hh(h), t1 = hh(h + 3);
  const now = async () => {
    let u = null;
    try { u = await L.api("/api/updates"); } catch (e) {}
    const v = u && u.auto && u.auto.supported && !u.auto.pending && u.easy_latest;
    if (v) await easyInstall(v);
    L.bridge.show("updates");
  };
  return (
    <div className="secbar" role="alert"><div style={{ flex: 1 }}>
      <b>{"Required update: EasyServer " + need.version}</b>
      {need.why && <div className="small">{need.why}</div>}
      <div className="small">{auto ? `Required update ${ver}: installs automatically tonight between ${t0} and ${t1}.`
        : "You have " + S().SESSION.version + ". Please update as soon as you can."}</div>
    </div>{auto && owner ? <button className="btn sm" onClick={now}>Install now</button>
      : <button className="btn sm" onClick={() => L.bridge.show("updates")}>How to update</button>}</div>
  );
}

// The licence screen: someone who logs in reads what GPL-3.0 means once and presses "I understand"
// (remembered per person on the server). The dashboard waits behind it. 1.26: short and plain; a brand-new
// install doesn't show it (the server marks it as seen when the first password is made).
const LICENSE_URL = "https://github.com/Csabika-dev/beammp-easyserver/blob/main/LICENSE";
function LicenseGate({ done }) {
  const [busy, setBusy] = useState(false);
  const ok = async () => {
    setBusy(true);
    try { await L.api("/api/license/ok", { method: "POST" }); S().SESSION.license_ok = true; done(); }
    catch (e) { L.toast(e.message); setBusy(false); }
  };
  const list = xs => <ul className="lic-list">{xs.map(x => <li key={x}>{x}</li>)}</ul>;
  return (
    <div className="rv-back" role="dialog" aria-modal="true" aria-labelledby="lic-title"><div className="rv lic">
      <h2 id="lic-title">About the EasyServer license</h2>
      <p className="muted">EasyServer is free and open source, under the GPL-3.0 license. You only see this once.</p>
      {list(["You can use it for free, for anything. Servers that take donations or sell VIP perks are fine too.",
        "You can change it and share copies.",
        "If you share a copy, changed or not, share its full source code too, under the same license.",
        "It comes without any warranty."])}
      <p className="small muted">Just running EasyServer for your own servers asks nothing else of you. Versions up to 1.16.1 were released under the MIT license.</p>
      <div className="row" style={{ marginTop: 14 }}>
        <a className="btn ghost" href={LICENSE_URL} target="_blank" rel="noopener">Read the full license</a>
        <span className="spacer" />
        <button className="btn primary" disabled={busy} onClick={ok} autoFocus>I understand</button>
      </div>
    </div></div>
  );
}

function ServerPick() {
  const { SERVERS, SERVER } = S();
  if (SERVERS.length < 2) return null;
  return (
    <label className="srvpick"><span className="small muted">Server</span>
      <select value={SERVER} onChange={e => L.bridge.switchServer(e.target.value)}>
        {SERVERS.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}
      </select>
    </label>
  );
}

function Shell({ tab, reload, unread, modUpd, onLang, logout }) {
  const [, redraw] = useState(0);
  const ses = S().SESSION, role = L.myRole();
  const bar = useRef(null);
  useEffect(() => startPrefetch(), []);
  // The tab's name says the page (and the server when there are several)
  useEffect(() => { setTitle({ page: (L.myTabs().find(t => t[0] === tab) || [])[1] || "" }); }, [tab]);
  // Phone bar: the open page is scrolled into view, so you can see where you are
  useEffect(() => {
    const b = bar.current, a = b && b.querySelector(".nav.active");
    if (a && b.scrollWidth > b.clientWidth) b.scrollLeft = Math.max(0, a.offsetLeft - (b.clientWidth - a.offsetWidth) / 2);
  }, [tab]);
  const dark = document.documentElement.dataset.theme === "dark";
  const glass = L.store.get("es-look", "glass") !== "classic";
  const flipLook = () => { L.store.set("es-look", glass ? "classic" : "glass"); L.applyTheme(); redraw(x => x + 1); };
  // Light / dark: Automatic (follows the device) -> the other one -> the same one -> Automatic again (1.26),
  // so the first click always changes what you see and "Automatic" can be picked again.
  const pref = L.store.get("es-theme", "auto"), sysDark = matchMedia("(prefers-color-scheme: dark)").matches;
  const nextPref = pref === "auto" ? (sysDark ? "light" : "dark") : pref === (sysDark ? "light" : "dark") ? (sysDark ? "dark" : "light") : "auto";
  const themeLabel = pref === "dark" ? "Light or dark: always dark" : pref === "light" ? "Light or dark: always light" : "Light or dark: follows your device";
  const flip = () => { L.store.set("es-theme", nextPref); L.applyTheme(); redraw(x => x + 1); if (tab === "players") L.bridge.show("players"); };
  const ICO = { display: "block", width: 18, height: 18 };        // the phone bar hides page icons; these buttons are only an icon
  const navBtn = ([k, label]) => (
    <button key={k} className={"nav" + (k === tab ? " active" : "")} aria-current={k === tab ? "page" : undefined} onClick={() => L.bridge.show(k)}>
      <Icon n={k} /><span>{label}</span>{k === "notifications" && <span className={"count" + (unread ? "" : " hidden")}>{unread}</span>}
      {k === "mods" && <span className={"count" + (modUpd ? "" : " hidden")} title={modUpd === 1 ? "1 mod update" : `${modUpd} mod updates`}>{modUpd}</span>}
    </button>
  );
  // The menu in groups: the server itself, keeping an eye on it, and (down in the corner) the
  // dashboard's own setup. Someone who may only see some pages gets only those; empty groups go.
  const mine = L.myTabs(), has = new Map(mine);
  const group = keys => keys.filter(k => has.has(k)).map(k => [k, has.get(k)]);
  const GROUPS = [[null, group(["overview"])], ["Server", group(["config", "mods", "players", "games"])], ["Keep an eye on", group(["network", "logs", "notifications"])]];
  const corner = group(["servers", "updates", "settings"]);
  const navs = [...GROUPS.flatMap(g => g[1]), ...corner].map(navBtn);   // the phone bar: one row in the same order
  // A page slides in once when you open it. After that, parts that finish loading or refresh
  // appear in place, so nothing slides around under your finger.
  const settle = useCallback(el => { if (el) setTimeout(() => el.classList.remove("enter"), 900); }, []);
  return (
    <div className="app">
      <aside className="side">
        <div className="brand"><Logo /><div>BeamMP EasyServer<small>{"Dashboard " + ses.version + (ses.supporter ? " · ❤ Supporter" : "")}</small></div></div>
        <button type="button" className="searchbtn" onClick={() => window.esQuickSearch && window.esQuickSearch()} aria-keyshortcuts="Control+K">
          <Icon n="search" /><span>Search</span><kbd>{/Mac|iPhone|iPad/.test(navigator.platform) ? "⌘K" : "Ctrl K"}</kbd></button>
        <ServerPick />
        {GROUPS.filter(g => g[1].length).map(([title, items], i) => <div className="navgroup" key={i} role="group" aria-label={title || undefined}>
          {title && <div className="navhead">{title}</div>}{items.map(navBtn)}</div>)}
        <div className="grow" />
        {corner.length > 0 && <div className="navgroup corner" role="group" aria-label="Dashboard setup">{corner.map(navBtn)}</div>}
        <div className="foot">
          <button className="iconbtn" title={themeLabel} aria-label={themeLabel} onClick={flip}><Icon n={dark ? "sun" : "moon"} /></button>
          <button className="iconbtn" title="Glass look" aria-label="Glass look" aria-pressed={glass} onClick={flipLook}><Icon n="glass" /></button>
          <button className="small muted" title="My account" style={{ background: "none", border: 0, cursor: "pointer", padding: 0, color: "inherit" }} onClick={() => L.openMyAccount()}>{ses.user || "owner"}{role ? " · " + role.name : ""}</button>
          <span className="spacer" /><LangSelect onChange={onLang} />
          <button className="iconbtn" title="Log out" aria-label="Log out" onClick={logout}><Icon n="logout" /></button>
        </div>
      </aside>
      <div>
        {/* The phone bar (1.26): pages, then your own things at the end: light/dark, look, language, My account, Log out */}
        <nav className="mobilebar" ref={bar} aria-label="Pages"><ServerPick /><button className="nav" title="Search" aria-label="Search" style={{ padding: "7px 9px" }} onClick={() => window.esQuickSearch && window.esQuickSearch()}><Icon n="search" style={ICO} /></button>{navs}
          <button className="nav" title={themeLabel} aria-label={themeLabel} style={{ padding: "7px 9px" }} onClick={flip}><Icon n={dark ? "sun" : "moon"} style={ICO} /></button>
          <button className="nav" title="Glass look" aria-label="Glass look" aria-pressed={glass} style={{ padding: "7px 9px" }} onClick={flipLook}><Icon n="glass" style={ICO} /></button>
          <LangSelect onChange={onLang} style={{ flex: "none", alignSelf: "center" }} />
          <button className="nav" onClick={() => L.openMyAccount()}>My account</button>
          <button className="nav" onClick={logout}>Log out</button></nav>
        <SecurityBar />
        <RequiredBar />
        <QuickSearch />
        <main id="main" className="enter" key={tab} ref={settle}>{(P => <P reload={reload} />)(PAGES[tab] || Overview)}</main>
      </div>
      {!ses.license_ok && <LicenseGate done={() => redraw(x => x + 1)} />}
    </div>
  );
}

/* ------------------------------------------------------------------ Overview */
const PILL = { running: ["good", "Running"], stopped: ["", "Stopped"], failed: ["bad", "Crashed"], starting: ["warn", "Starting"], restarting: ["warn", "Restarting"], stopping: ["warn", "Stopping"] };
function StatePill({ state }) {
  const [cls, label] = PILL[state] || ["", state || "Unknown"];
  return <span className={"pill " + cls}><span className="dot" />{label}</span>;
}
// While the server is on its way between two states, the Start / Stop part says so instead of offering Start (1.26)
const BUSY = { starting: "Starting…", stopping: "Stopping…", restarting: "Restarting…" };
// One pattern for every banner (1.26): a short sentence with a full stop, a plain next step, and a button only
// for someone who may press it
const Banner = ({ kind, title, note, btn, primary, onClick }) => (
  <div className={"banner " + kind}><b>{title}</b>{note && <span className="muted">{note}</span>}<span className="spacer" />
    {btn && <button className={"btn sm" + (primary ? " primary" : "")} onClick={onClick}>{btn}</button>}</div>
);

// "New in …" after an update: dashboard/whatsnew.json is made from CHANGELOG.md with the website.
// Shown once per version in each browser until "Got it" is pressed. An install that began with this version
// (1.26: the session's first_version) has nothing "new" to show: it counts as seen.
let NEWS = null;
function News() {
  const [n, setN] = useState(null);
  useEffect(() => {
    let live = true;
    (async () => {
      try { NEWS = NEWS || await (await fetch("/whatsnew.json", { cache: "no-cache" })).json(); } catch (e) { return; }
      const Ls = NEWS.languages || {}, x = Ls[S().LANG] || Ls.en;
      // whatsnew.json names the release ("1.25"), the install its full version ("1.25.0")
      const fv = S().SESSION.first_version || "";
      if (NEWS.version && fv && (fv === NEWS.version || fv.startsWith(NEWS.version + "."))) { L.store.set("es-news-seen", NEWS.version); return; }
      if (live && NEWS.version && x && x.items && x.items.length && L.store.get("es-news-seen", "") !== NEWS.version) setN(x);
    })();
    return () => { live = false; };
  }, []);
  if (!n) return null;
  return (
    <div className="card news">
      <div className="head"><h2>{n.title}</h2><span className="muted small">{n.note}</span><span className="spacer" />
        <a className="btn ghost sm" href="https://github.com/Csabika-dev/beammp-easyserver/blob/main/CHANGELOG.md" target="_blank" rel="noopener">All changes</a>
        <button className="btn sm" onClick={() => { L.store.set("es-news-seen", NEWS.version); setN(null); }}>Got it</button></div>
      <div className="items">{n.items.map(([t, x]) => <div className="item" key={t}><b>{t}</b><p>{x}</p></div>)}</div>
    </div>
  );
}

// The Overview's own placeholder (1.26): four small tiles and three cards, like the page that comes
const OverviewWait = () => <div aria-busy="true" aria-label="Loading">
  <Skel w={220} h={28} /><Skel w="40%" h={13} style={{ margin: "12px 0 22px" }} />
  <div className="grid g4">{[0, 1, 2, 3].map(i => <div key={i} className="card stat skelcard" aria-hidden="true"><Skel w="55%" h={12} /><Skel w="35%" h={24} style={{ marginTop: 12 }} /></div>)}</div>
  <div className="grid g3" style={{ marginTop: 16 }}>{[0, 1, 2].map(i => <SkelCard key={i} lines={2} />)}</div></div>;

function Overview({ reload }) {
  const [c0] = useState(() => cacheGet("/api/overview") ?? null);
  const [d, setD] = useState(c0), [err, setErr] = useState(""), [map, setMap] = useState((c0 || {}).map || ""), [sleeping, setSleeping] = useState(false);
  const [stale, setStale] = useState(false);
  const last = useRef(c0 ? JSON.stringify(c0) : ""), served = useRef((c0 || {}).map), fails = useRef(0);
  // A new answer redraws the page whenever anything in it changed (1.26: before, only the state, the number of
  // players and the unread count did). The Map box keeps what you picked, unless the server's map changed.
  const take = useCallback(x => {
    fails.current = 0; setStale(false);
    L.bridge.setUnread(x.unread);
    if (L.bridge.setModUpd) L.bridge.setModUpd(x.mod_updates);
    const j = JSON.stringify(x);
    if (j === last.current) return;
    last.current = j; setD(x);
    if (x.map !== served.current) { served.current = x.map; setMap(x.map || ""); }
  }, []);
  const load = useCallback(async () => take(await cachedApi("/api/overview")), [take]);
  useEffect(() => { setErr(""); load().catch(e => { if (e.message !== "Please log in") setErr(e.message); }); }, [load, reload]);
  // Every 10 seconds while the tab is shown. After two failed tries in a row it says the numbers may be old.
  useEveryVisible(async () => {
    try { take(await cachedApi("/api/overview")); }
    catch (e) { if (e.message !== "Please log in" && ++fails.current >= 2) setStale(true); }
  }, 10000);
  if (!d) return err ? <PageWait err={err} retry={() => load().then(() => setErr(""), e => setErr(e.message))} /> : <OverviewWait />;
  const s = d.status, online = d.online || [], go = v => () => L.bridge.show(v);
  // a banner only offers a page this account can open (a viewer or moderator has no Config, Mods or Updates)
  const can = v => L.myTabs().some(t => t[0] === v);
  const viewer = isViewer(), running = s.state === "running";
  const act = a => e => L.serverAction(a, e.currentTarget);
  const mapTitle = id => (d.map_titles || {})[id] || id;     // "West Coast, USA"; a map mod keeps its id
  const applyMap = async e => {
    const b = e.currentTarget;
    if (map === d.map) { L.toast("That's already the current map"); return; }
    if (running && !(await ask({ title: `Switch to ${mapTitle(map)}?`, ok: "Switch map", danger: online.length > 0,
      text: online.length ? plural(online.length, "The server restarts now, and {} player is disconnected for a moment.", "The server restarts now, and {} players are disconnected for a moment.")
        : "The server restarts now." }))) return;
    b.disabled = true;
    try { const r = await L.api("/api/map", { json: { map } }); L.toast(r.note, 6000); } catch (x) { L.toast(x.message); }
    setTimeout(() => L.bridge.show("overview"), 1500);
  };
  const groups = [["Built-in maps", d.maps.builtin], ["Map mods", d.maps.mods]].filter(g => g[1].length);
  const known = d.maps.builtin.includes(d.map) || d.maps.mods.includes(d.map);
  const canSleep = L.myTabs().some(t => t[0] === "settings") && !S().SESSION.container;
  // Start / Stop for every state: Restart and Stop while it runs, the state's own word while it is on its way,
  // Start when it is stopped or crashed
  const control = viewer ? null
    : running ? <><button className="btn" onClick={act("restart")}>Restart</button><button className="btn danger" onClick={act("stop")}>Stop</button></>
    : BUSY[s.state] ? <button className="btn" disabled aria-busy="true">{BUSY[s.state]}</button>
    : <><button className="btn primary" onClick={act("start")}>Start server</button>
      {s.state === "failed" && <button className="btn ghost" onClick={go("logs")}>Open logs</button>}</>;
  const nobody = "Nobody is playing right now.";
  return (<>
    <div className="row">
      <div><h1>{d.name || "BeamMP server"}</h1>
        <p className="sub">{d.lan_ip && <><Ip>{d.lan_ip + ":" + d.port}</Ip>{" · "}</>}{d.map && <><span data-notr="">{mapTitle(d.map)}</span>{" · "}</>}{d.private ? "Private" : "Public"}{d.relay && <>{" · players join via "}<Ip>{d.relay}</Ip></>}</p></div>
      <span className="spacer" />
      <button className="btn sm" title="A ready-to-paste message with the address" onClick={() => L.openInvite()}>Copy invite</button><StatePill state={s.state} />
    </div>
    {/* 1.26: Start / Stop right under the name and status, so on a phone it is on the first screen even with notices */}
    {(control || canSleep) && <div className="card" style={{ marginTop: 12 }}><h2>Server control</h2><p className="muted small">Start, stop or restart the BeamMP server. A restart disconnects everyone who is playing.</p>
      <div className="row">
        {control}
        {L.myTabs().some(t => t[0] === "settings") && !S().SESSION.container && <><span className="spacer" />
          <button className="btn" disabled={sleeping} title="Put the server computer to sleep - wake it with the phone app's Wake up button or its power button" onClick={async () => { if (await L.sleepComputer()) setSleeping(true); }}>{sleeping ? "Going to sleep…" : "Sleep PC"}</button></>}
      </div></div>}
    {stale && <div className="banner warn" role="status" style={{ marginTop: 12 }}>Can't reach the dashboard right now. The numbers below may be old.</div>}
    {!d.reviewed && !viewer && <div className="banner info" style={{ marginTop: 12 }}>{running ? "Your server is running. Take a quick look at its settings." : "Before this server goes live, look over its settings once."} <a href="#" onClick={async e => { e.preventDefault(); if (await L.reviewGate(undefined, false)) { L.toast("Thanks - this server is ready to start"); L.bridge.show("overview"); } }}>Review settings</a></div>}
    {d.restart_needed && <Banner kind="info" title="Restart needed." note="Your changes apply after a restart." btn={viewer ? "" : "Restart now"} primary onClick={act("restart")} />}
    {s.state === "failed" && <Banner kind="bad" title="The server crashed." note="The Logs page shows why." btn="Open logs" onClick={go("logs")} />}
    {!!d.config_errors && <Banner kind="bad" title={plural(d.config_errors, "{} problem in the server settings.", "{} problems in the server settings.")} note={can("config") ? "Config shows what to change." : ""} btn={can("config") ? "Open Config" : ""} onClick={go("config")} />}
    {!d.has_authkey && <Banner kind="warn" title="No AuthKey yet." note="The server can't start without one. Get a free key at keymaster.beammp.com." btn={can("config") ? "Add AuthKey" : ""} onClick={go("config")} />}
    {d.update_available && <Banner kind="info" title="A BeamMP server update is available." btn={can("updates") ? "See update" : ""} onClick={go("updates")} />}
    {!!d.quarantined && <Banner kind="warn" title={plural(d.quarantined, "{} mod was blocked by the virus check.", "{} mods were blocked by the virus check.")} btn={can("mods") ? "Review" : ""} onClick={go("mods")} />}
    {/* 1.26: the server comes first, the checklist and "New in …" after it */}
    <div className="grid g4">
      <div className="card stat"><div className="label">Players online</div><div className="value">{online.length}{d.max_players != null && <span className="muted small"> / {d.max_players}</span>}{d.reserved ? <span className="muted small">{` +${d.reserved} reserved`}</span> : null}</div><div className="note">{online.length ? online.slice(0, 3).join(", ") + (online.length > 3 ? "…" : "") : nobody}</div></div>
      <div className="card stat"><div className="label">Uptime</div><div className="value">{running ? L.fmtDur(s.uptime) : "Not running"}</div>
        <div className="note">{s.restarts ? plural(s.restarts, "{} automatic restart", "{} automatic restarts") : running ? "No crashes" : s.state === "failed" ? "The server crashed." : BUSY[s.state] || "The server is stopped."}</div></div>
      <div className="card stat"><div className="label">Mods</div><div className="value">{d.mods}</div><div className="note">{d.quarantined ? d.quarantined + " blocked" : d.mods ? "All virus-checked" : "No mods yet"}</div></div>
      <div className="card stat"><div className="label">BeamMP server</div><div className="value">{d.installed_version || "Unknown"}</div><div className="note">{d.update_available ? "Update available" : d.update_checked === false ? "Not checked yet" : "Up to date"}</div></div>
    </div>
    <div className="grid g2" style={{ marginTop: 16 }}>
      <div className="card"><h2>Map</h2><p className="muted small">{viewer ? "The map the server plays now." : "Switch the map in one click. The server restarts, so players are disconnected for a moment and reconnect on the new map."}</p>
        <div className="row">
          <select style={{ flex: 1, minWidth: 0 }} value={map} disabled={viewer} aria-label="Map" onChange={e => setMap(e.target.value)}>
            {groups.map(([l, xs]) => <optgroup key={l} label={l}>{xs.map(x => <option key={x} value={x} data-notr="">{mapTitle(x)}</option>)}</optgroup>)}
            {d.map && !known && <option value={d.map} data-notr="">{mapTitle(d.map)}</option>}
          </select>
          {!viewer && <button className="btn primary" onClick={applyMap}>Apply</button>}</div></div>
      <div className="card"><h2>Who's online</h2>{online.length ? <div className="row">{online.map(p => <span className="pill" key={p}><span className="dot" />{p}</span>)}</div> : <p className="muted">{nobody}</p>}</div>
    </div>
    <Checklist />
    <News />
  </>);
}

// Pages drawn by React; the rest are still in legacy.js
const PAGES = { overview: Overview, servers: Servers, updates: Updates, logs: Logs, notifications: Notifications, network: Health, players: Players, games: Games, mods: Mods, config: Config, settings: Settings };

/* ------------------------------------------------------------------ the app */
// The first screen while the dashboard answers (1.26: "Loading…" instead of an empty page)
const Loading = () => <div className="center"><div className="card authcard" aria-busy="true"><Logo /><p className="muted" role="status">Loading…</p></div></div>;

// The dashboard didn't answer (often: it is restarting after an update). Says so in words, with a button.
function NoAnswer({ msg, retry }) {
  const [busy, setBusy] = useState(false);
  const again = async () => { setBusy(true); try { await retry(); } finally { setBusy(false); } };
  return (
    <div className="center"><div className="card authcard" role="alert">
      <Logo /><h2>Can't reach the dashboard</h2>
      <p className="sub">The dashboard is not answering. It may be restarting after an update. Try again in a minute.</p>
      {msg && <p className="small muted">{msg}</p>}
      <button className="btn primary" disabled={busy} onClick={again}>{busy ? "Trying again…" : "Try again"}</button>
    </div></div>
  );
}

export function App({ firstSession, ready }) {
  const [screen, setScreen] = useState({ kind: "loading" });
  const [tab, setTabState] = useState("overview"), [reload, setReload] = useState(0), [unread, setUnread] = useState(0), [modUpd, setModUpd] = useState(0);
  const [epoch, setEpoch] = useState(0);              // a new language draws everything again from scratch
  const tabRef = useRef("overview"), screenRef = useRef("loading");
  const first = useRef(firstSession || null);         // main.jsx already asked for the session (1.26: side by side with the language)
  screenRef.current = screen.kind;

  // show(): open a page, or draw it again when it's already open. open(): just make it the open page
  // (after logging in or a language change the frame is drawn from scratch anyway).
  const open = useCallback(t => { history.replaceState(null, "", "#" + t); L.setTab(t); tabRef.current = t; setTabState(t); }, []);
  const show = useCallback(t => {
    L.clearTimer();
    // Drawing the open page again (after saving something) keeps your place; only a new page starts at the top.
    // A new page gets its own history step (1.26), so the browser's Back button goes back to the page before.
    if (t === tabRef.current) { history.replaceState(null, "", "#" + t); setReload(r => r + 1); }
    else { if (location.hash !== "#" + t) history.pushState(null, "", "#" + t); open(t); window.scrollTo(0, 0); }
  }, [open]);

  const finishDiscord = useCallback(async (note, code) => {
    try {
      const r = await L.api("/api/discord/finish", { json: { a: note, code: code || "", remember: L.store.get("es-remember", "0") === "1" } });
      await boot();
      if (r.linked) L.toast("Discord linked: " + r.linked + ". Next time you can press \"Sign in with Discord\".", 7000);
    } catch (e) {
      if (e.data && e.data.need_code) return setScreen({ kind: "dccode", note, retry: !!code });
      if (S().SESSION.logged_in) { await boot(); L.toast(e.message, 8000); } else setScreen({ kind: "login", msg: e.message });
    }
  }, []);

  const boot = useCallback(async () => {
    L.clearTimer();
    let ses;
    try { const p = first.current || L.api("/api/session"); first.current = null; ses = await p; }
    catch (e) { await ready; return setScreen({ kind: "error", msg: e.status ? e.message : "" }); }   // a network error's own text says nothing
    await ready;                                      // the language is there before the first real screen
    L.setSession(ses);
    if (ses.needs_setup) return setScreen({ kind: "setup" });
    const h = location.hash;
    if (h.startsWith("#team=")) return setScreen({ kind: "team", tok: h.slice(6) });
    if (h.startsWith("#dc=") || h.startsWith("#dc_err=")) {      // back from "Sign in with Discord"
      history.replaceState(null, "", location.pathname);
      if (h.startsWith("#dc_err=")) {
        const denied = h === "#dc_err=denied";
        if (!ses.logged_in) return setScreen({ kind: "login", msg: denied ? "Discord sign-in was cancelled." : "Discord sign-in didn't work - try again." });
        L.toast(denied ? "Discord sign-in was cancelled" : "Discord sign-in didn't work - try again");
      } else return finishDiscord(h.slice(4));
    }
    if (!ses.logged_in) return setScreen({ kind: "login" });
    if (ses.container && !ses.totp) return setScreen({ kind: "twostep" });
    try { L.setServers((await L.api("/api/servers")).servers); } catch (e) { L.setServers([{ id: "main", name: "Main server" }]); }
    const { SERVERS, SERVER } = S();
    if (!SERVERS.some(x => x.id === SERVER)) L.setServer(SERVERS[0] ? SERVERS[0].id : "main"); else L.setServer(SERVER);
    const hash = location.hash.slice(1);
    setScreen({ kind: "app" });
    if (/^ack=[a-f0-9]{16}$/.test(hash)) { history.replaceState(null, "", location.pathname + "#overview"); await L.stopAlerts(hash.slice(4)); return open("overview"); }
    if (hash.startsWith("approve=")) { let n = ""; try { n = decodeURIComponent(hash.slice(8)).slice(0, 40); } catch (e) {} open("overview"); return setTimeout(() => L.approveFromLink(n), 0); }
    open(L.myTabs().some(t => t[0] === hash) ? hash : "overview");
  }, [open, finishDiscord, ready]);

  // Back / Forward, and a #page link pasted into the address bar, open that page (1.26). Only pages this
  // account can open; anything else puts the open page's name back in the address.
  useEffect(() => {
    const onHash = () => {
      const h = location.hash.slice(1);
      if (/^(team|dc|dc_err|ack|approve)=/.test(h)) return void L.bridge.boot();   // a link that boot() handles
      if (screenRef.current !== "app") return;
      const t = h || "overview";
      if (t === tabRef.current) return;
      if (!L.myTabs().some(x => x[0] === t)) return void history.replaceState(null, "", "#" + tabRef.current);
      L.clearTimer(); open(t); window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", onHash); window.addEventListener("popstate", onHash);
    return () => { window.removeEventListener("hashchange", onHash); window.removeEventListener("popstate", onHash); };
  }, [open]);
  useEffect(() => { if (screen.kind !== "app") { Object.assign(TITLE, { page: "", alert: false }); document.title = "BeamMP EasyServer"; } }, [screen.kind]);

  useEffect(() => {
    Object.assign(L.bridge, {
      boot, show,
      refreshShell: () => setEpoch(e => e + 0.001),      // redraw the frame (new server names, roles …)
      setUnread: n => setUnread(n || 0),
      setModUpd: n => setModUpd(n || 0),
      switchServer: id => {
        setModUpd(0);                    // the count is per server: the next Overview or Mods page sets it
        L.setServer(id);
        const u = new URL(location.href); u.searchParams.delete("srv"); history.replaceState(null, "", u.pathname + "#" + tabRef.current);
        const t = tabRef.current === "servers" || !L.myTabs().some(x => x[0] === tabRef.current) ? "overview" : tabRef.current;
        setEpoch(e => e + 1); tabRef.current = t; setTabState(t); L.setTab(t);
      },
    });
    boot();
  }, [boot, show]);

  const onLang = async code => { L.store.set("es-lang", code); await L.loadLang(code); setEpoch(e => Math.floor(e) + 1); boot(); };
  const logout = async () => {
    try { await L.api("/api/logout", { method: "POST" }); } catch (e) {}
    cacheClear();
    try { if ("caches" in window) (await caches.open("es-shell-v2")).delete("/__wake.json"); } catch (e) {}
    boot();
  };

  const k = "e" + Math.floor(epoch);
  switch (screen.kind) {
    case "loading": return <Loading />;
    case "error": return <NoAnswer msg={screen.msg} retry={boot} />;
    case "setup": return <Setup key={k} onLang={onLang} boot={boot} />;
    case "login": return <Login key={k + (screen.msg || "")} onLang={onLang} boot={boot} msg={screen.msg} />;
    case "dccode": return <DiscordCode key={k} onLang={onLang} retry={screen.retry} onCode={c => finishDiscord(screen.note, c)} />;
    case "team": return <TeamInvite key={k} onLang={onLang} tok={screen.tok} boot={boot} />;
    case "twostep": return <TwoStepFirst key={k} onLang={onLang} boot={boot} logout={logout} />;
    default: return <Shell key={k} tab={tab} reload={reload} unread={unread} modUpd={modUpd} onLang={onLang} logout={logout} epoch={epoch} />;
  }
}
