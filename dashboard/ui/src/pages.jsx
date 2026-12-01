// Dashboard pages written in React. Each gets `reload` (bumped when the page should load again).
import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import * as L from "./legacy.js";
import { cacheGet, cachedApi, Empty, PageWait, Skel } from "./ui.jsx";
import { AllComputers, RaspberryPi, canSetUpPi } from "./pi.jsx";

const S = () => L.state();
// 1.21.1: a read-only account (built-in role "viewer") doesn't get buttons the server only refuses
const isViewer = () => { const r = L.myRole(); return !(r && r.perms) && (r ? r.role : S().SESSION.role) === "viewer"; };
export const Ip = ({ children }) => <span className="ipb" title="Hidden - click to show">{children}</span>;

// IP addresses inside text are blurred until clicked, like a password
const IP_RE = /(?<!\d)(?<!\d\.)(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?(?!\d|\.\d)/g;
export function Blur({ text }) {
  const s = String(text ?? ""), out = [];
  let last = 0;
  for (const m of s.matchAll(IP_RE)) { out.push(s.slice(last, m.index)); out.push(<Ip key={m.index}>{m[0]}</Ip>); last = m.index + m[0].length; }
  out.push(s.slice(last));
  return <>{out}</>;
}

// Load data for a page; again whenever `reload` or the deps change.
export function useApi(path, reload, deps = []) {
  const [state, setState] = useState(() => ({ d: cacheGet(path) ?? null, err: "" }));
  const load = useCallback(async () => {
    try { setState({ d: await cachedApi(path), err: "" }); }
    catch (e) { if (e.message !== "Please log in") setState(s => ({ ...s, err: e.message })); }
  }, [path]);
  useEffect(() => { load(); }, [load, reload, ...deps]);
  return [state.d, state.err, load];
}
const Wait = ({ err, retry }) => <PageWait err={err} retry={retry} />;
const Pill = ({ ok, yes, no, known = true }) => known ? <span className={"pill " + (ok ? "good" : "warn")}><span className="dot" />{ok ? yes : no}</span>
  : <span className="pill"><span className="dot" />{"Not checked yet"}</span>;

/* ------------------------------------------------------------------ Updates */
const isNew = (a, b) => { if (!a || !b) return false; const x = a.split(".").map(Number), y = b.split(".").map(Number); for (let i = 0; i < 3; i++) { if (x[i] !== y[i]) return x[i] > y[i]; } return false; };
// EasyServer updating itself. The quiet window is 3 hours long, starting at the hour the owner picked.
const hh = h => String(((h % 24) + 24) % 24).padStart(2, "0") + ":00";
const AUTO_OFF = {
  rolling: "Automatic updates only install Stable versions. Switch to Stable to use them.",
  mac: "Not available on Mac yet. Run the Mac install command again to update.",
  old_installer: "Run the installer once more to turn this on (one time only).",
  needs_installer: "This update needs admin rights. Run Update-BeamMP-Server.bat (Linux: the install command).",
  container: "Not available in the Docker version. Update the image instead.",
};
// why an update didn't go through, in plain words (anything else shows the short code the updater gave)
const EASY_WHY = {
  players_online: "someone was playing", busy: "something else was running", network: "no internet connection",
  timeout: "it took too long", needs_installer: "it needs admin rights", too_soon: "it was tried a moment ago",
  wrong_version: "a newer version came out meanwhile", incomplete: "it was interrupted",
};
// Start installing EasyServer version v now (owner only - the dashboard checks that itself). True when it started.
export async function easyInstall(v, retry) {
  if (!confirm(`Install EasyServer ${v} now? The dashboard restarts (about 1 minute). Nobody may be playing.`)) return false;
  try { await L.api("/api/updates/easyinstall", { json: retry ? { version: v, retry: true } : { version: v } }); L.toast(`Installing EasyServer ${v}…`, 6000); return true; }
  catch (e) { L.toast(e.message, 8000); return false; }
}

// The owner reads what can go wrong and ticks the box; only then is "Turn on" sent (with ack).
function AutoRisk({ close, done }) {
  const [sure, setSure] = useState(false), [busy, setBusy] = useState(false);
  useEffect(() => { const k = e => { if (e.key === "Escape") close(); }; addEventListener("keydown", k); return () => removeEventListener("keydown", k); }, []);
  const go = async () => {
    setBusy(true);
    try { await L.api("/api/updates/auto", { json: { on: true, ack: true } }); L.toast("Automatic updates are on"); done(); }
    catch (e) { L.toast(e.message, 8000); setBusy(false); }
  };
  return createPortal(<div className="rv-back" role="dialog" aria-modal="true" aria-labelledby="auto-title" onClick={e => { if (e.target === e.currentTarget) close(); }}><div className="rv">
    <h2 id="auto-title" style={{ marginTop: 0 }}>Turn on automatic updates?</h2>
    <p>EasyServer will install new Stable versions by itself, without asking you first.</p>
    <ul className="lic-list">
      <li>{"A new version can have bugs. If the dashboard doesn't start, the old version comes back by itself, but some bugs only show up later."}</li>
      <li>{"The dashboard restarts for about a minute. It never updates while someone is playing."}</li>
      <li>{"Updates come only from the official EasyServer releases on GitHub and are checked on download. If that project were ever taken over, a bad update could reach your PC automatically. (Linux: the updater runs as root.)"}</li>
      <li>{"Updates that need admin rights are never installed automatically. You get a message instead."}</li>
    </ul>
    <p className="small muted">You can turn this off at any time.</p>
    <div className="row" style={{ marginTop: 14, gap: 8, flexWrap: "wrap" }}>
      <label className="row" style={{ gap: 8, cursor: "pointer" }}><input type="checkbox" checked={sure} onChange={e => setSure(e.target.checked)} autoFocus /><b>I understand</b></label>
      <span className="spacer" />
      <button className="btn ghost" onClick={close}>Cancel</button>
      <button className="btn primary" disabled={!sure || busy} onClick={go}>Turn on</button>
    </div>
  </div></div>, document.body);
}

export function Updates({ reload }) {
  const [d, err, retry] = useApi("/api/updates", reload);
  const [busy, setBusy] = useState("");
  const [risk, setRisk] = useState(false);
  // while EasyServer installs itself: keep asking how it went (the dashboard is away for a minute in between),
  // and when the new version is in, load the page again so the new dashboard is the one on screen
  const pending = !!(d && d.auto && d.auto.pending), was = useRef(false);
  useEffect(() => {
    if (pending) { was.current = true; const t = setInterval(retry, 4000); return () => clearInterval(t); }
    if (was.current) { was.current = false; if (((d.auto || {}).last || {}).result === "ok") location.reload(); }
  }, [pending]);
  if (!d) return <Wait err={err} retry={retry} />;
  const srvNew = isNew(d.latest, d.installed), esNew = isNew(d.easy_latest, d.easy_installed), exp = d.channel === "experimental";
  const chan = c => async () => { try { await L.api("/api/updates/check", { json: { channel: c } }); L.toast(c === "stable" ? "Stable versions only" : "You'll hear about newer versions too"); } catch (e) { L.toast(e.message); } L.bridge.show("updates"); };
  const check = async () => { setBusy("check"); try { await L.api("/api/updates/check", { method: "POST" }); } catch (e) { L.toast(e.message); } setBusy(""); L.bridge.show("updates"); };
  const install = async () => {
    if (!confirm("Install the update now? Players will be disconnected.")) return;
    setBusy("install");
    try { const r = await L.api("/api/updates/install", { method: "POST" }); L.toast("Updated to " + (r.installed || "the newest version")); } catch (e) { L.toast(e.message); }
    setBusy(""); L.bridge.show("updates");
  };
  // --- EasyServer installing its own updates (a dashboard older than 1.18 sends no "auto": then none of this shows)
  const au = d.auto, last = (au && au.last) || null;
  const autoWhy = !au ? "" : !au.owner ? "Only the owner can change this." : (AUTO_OFF[au.reason] || "");
  const canInstall = !!au && au.owner && au.supported && !au.pending;
  const setAuto = async body => { try { await L.api("/api/updates/auto", { json: body }); } catch (e) { L.toast(e.message, 8000); } retry(); };
  const flipAuto = () => { if (!au.on) setRisk(true); else if (confirm("Turn off automatic EasyServer updates?")) setAuto({ on: false }); };
  const esInstall = async (v, again) => { setBusy("easy"); await easyInstall(v, again); setBusy(""); retry(); };
  const tryAgain = v => canInstall && <>{" "}<button className="btn sm" disabled={busy === "easy"} onClick={() => esInstall(v, true)}>Try again</button></>;
  const stuck = last && last.result !== "ok" && esNew && last.to === d.easy_latest;   // the newest version was tried and didn't go in
  // each sentence is one piece of text with the values filled in, so it can be translated as a whole
  const from = (last && last.from) || d.easy_installed, to = last ? last.to : "", newest = d.easy_latest;
  const why = last ? EASY_WHY[last.result === "incomplete" ? "incomplete" : last.code] || last.code || last.result : "";
  const t0 = au ? hh(au.hour) : "", t1 = au ? hh(au.hour + 3) : "", soak = au && au.soak_until ? L.fmtTime(au.soak_until) : "", done = last ? L.fmtTime(last.at) : "";
  const doing = au && au.pending ? au.pending.version : "", was0 = (last && last.from) || "?";
  const status = !au ? null
    : au.pending ? `Installing EasyServer ${doing}…`
    : stuck ? (last.result === "rolled_back"
      ? <>{`${to} did not start, so EasyServer went back to ${from}.`}{tryAgain(to)}</>
      : <>{`Update to ${to} failed (${why}). Still on ${from}.`}{tryAgain(to)}</>)
    : esNew && au.on && au.supported ? (soak
      ? `Next: ${newest}, after ${soak} (waiting 2 days after release).`
      : `Next: ${newest}, tonight between ${t0} and ${t1} if nobody is playing.`)
    : last && last.result === "ok" && to ? (last.trigger === "auto" ? `Last automatic update: ${was0} → ${to}, done ${done}.` : `Last update: ${was0} → ${to}, done ${done}.`)
    : null;
  const Stat = ({ label, v }) => <div className="stat"><div className="label">{label}</div><div className="value">{v || "?"}</div></div>;
  const note = !d.paid
    ? (exp ? "You hear about the Rolling release too: the newest features as soon as they're made. They may have bugs - if something breaks, install the newest Stable over it (settings and mods stay)." : "Tested versions only. Pick Rolling to get the newest features as soon as they're made (may have bugs).")
    : exp ? "You hear about every new version first. Experimental versions have the newest features but aren't fully tested - if something breaks, go back to the newest Stable download."
      : d.supporter ? "Tested versions only. Pick Experimental to try new features before everyone else." : "Tested versions only. Experimental versions (newest features first) are a thank-you for supporters - Settings → Supporter.";
  return (<>
    <div className="row"><div><h1>Updates</h1><p className="sub">{(d.checked_at ? "Last checked " + L.ago(d.checked_at) : "Not checked yet") + ". The dashboard checks every 6 hours and notifies you."}</p></div>
      <span className="spacer" /><button className="btn" disabled={busy === "check"} onClick={check}>Check now</button></div>
    {d.error && <div className="banner warn">{d.error}</div>}
    <div className="grid g2">
      <div className="card"><h2>BeamMP server</h2>
        <div className="row"><Stat label="Installed" v={d.installed} /><span className="spacer" /><Stat label="Newest" v={d.latest} /></div>
        <p><Pill ok={!srvNew} known={!!d.latest} yes="Up to date" no="Update available" /></p>
        {srvNew && <><p className="small muted">Installing stops the server for a moment (players are disconnected), then starts it again.</p>
          <button className="btn primary" disabled={busy === "install"} onClick={install}>{busy === "install" ? "Installing…" : "Install " + d.latest}</button></>}
      </div>
      <div className="card"><h2>BeamMP EasyServer (this dashboard)</h2>
        <div className="row"><Stat label="Installed" v={d.easy_installed} /><span className="spacer" /><Stat label="Newest" v={d.easy_latest} /></div>
        <p><Pill ok={!esNew} known={!!d.easy_latest} yes="Up to date" no="Update available" /></p>
        {esNew && canInstall && <p><button className="btn primary" disabled={busy === "easy"} onClick={() => esInstall(d.easy_latest)}>{`Install ${newest} now`}</button></p>}
        {esNew && S().SESSION.container && <p className="small">{"Update the image to get it."} <a href={`https://github.com/${d.repo}#docker-and-pterodactyl`} target="_blank" rel="noopener noreferrer">How to update the Docker version</a></p>}
        {esNew && !canInstall && !(au && au.pending) && !S().SESSION.container && <p className="small">Download it from <a href={`https://github.com/${d.repo}/releases/latest`} target="_blank" rel="noopener noreferrer">GitHub</a> and run the installer again - your settings and mods are kept.</p>}
        {d.easy_early && !S().SESSION.container && <div className="banner" style={{ margin: "8px 0" }}><span className="small"><b>{(exp ? (d.paid ? "Experimental" : "Rolling release") : "Early access") + " " + d.easy_early}</b> is out. <a href={d.easy_early_url || `https://github.com/${d.repo}/releases`} target="_blank" rel="noopener noreferrer">Download it</a> and run the installer again.</span></div>}
        {!S().SESSION.container && <div className="row" style={{ marginTop: 10, flexWrap: "wrap", gap: 6 }}><span className="small"><b>Version:</b></span>
          <button className={"btn sm" + (exp ? "" : " on")} onClick={chan("stable")}>Stable</button>
          {d.paid
            ? <button className={"btn sm" + (exp ? " on" : "")} disabled={!d.supporter} title={d.supporter ? undefined : "Supporters only"} onClick={chan("experimental")}>{"Experimental" + (d.supporter ? "" : " ❤")}</button>
            : <button className={"btn sm" + (exp ? " on" : "")} onClick={chan("experimental")}>Rolling</button>}
        </div>}
        {!S().SESSION.container && <p className="small muted" style={{ margin: "6px 0 0" }}>{note}</p>}
        {au && <div style={{ marginTop: 12, borderTop: "1px solid var(--line)" }}>
          <label className="toggle" style={{ borderBottom: 0 }}><input type="checkbox" checked={!!au.on} disabled={!au.owner || (!au.on && !au.supported)} onChange={flipAuto} />
            <span><b>Install EasyServer updates automatically</b>{autoWhy && <small>{autoWhy}</small>}</span></label>
          <p className="small muted" style={{ margin: 0 }}>{"Only Stable versions, at least 2 days after release. Installed between "}
            <select value={au.hour} disabled={!au.owner} aria-label="Start of the quiet hours" style={{ width: "auto", padding: "2px 6px" }} onChange={e => setAuto({ hour: +e.target.value })}>
              {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{hh(h)}</option>)}</select>
            {` and ${t1} when nobody is playing.`}</p>
          {status && <p className="small" style={{ margin: "8px 0 0" }}>{status}</p>}
        </div>}
      </div>
    </div>
    {risk && <AutoRisk close={() => setRisk(false)} done={() => { setRisk(false); retry(); }} />}
  </>);
}

/* ------------------------------------------------------------------ Notifications */
export function Notifications({ reload }) {
  const [d, err, retry] = useApi("/api/notifications", reload);
  const [cleared, setCleared] = useState(false);   // cleared, waiting for the Undo time to pass
  useEffect(() => { if (d && d.items.some(n => !n.read)) L.api("/api/notifications/read", { method: "POST" }).then(() => L.bridge.setUnread(0)).catch(() => {}); }, [d]);
  if (!d) return <Wait err={err} retry={retry} />;
  const items = cleared ? [] : d.items;
  const read = async () => { await L.api("/api/notifications/read", { method: "POST" }); L.bridge.setUnread(0); L.bridge.show("notifications"); };
  const clear = () => {
    setCleared(true); L.bridge.setUnread(0);
    L.undoable("Notifications cleared.", "/api/notifications/clear", {}, { onUndo: () => setCleared(false), after: () => L.bridge.show("notifications") });
  };
  return (<>
    <div className="row"><div><h1>Notifications</h1><p className="sub">Crashes, updates, blocked mods and security events. Choose where they're sent under Settings.</p></div><span className="spacer" />
      <button className="btn" onClick={read}>Mark all read</button>{!isViewer() && <button className="btn danger" onClick={clear} disabled={!items.length}>Clear</button>}</div>
    <div className="card tight">
      {items.length ? items.map((n, i) => (
        <div key={i} className={"notif" + (n.read ? "" : " unread")}><span className={"lv " + n.level} /><div><b>{n.title}</b>
          <div className="small" style={{ whiteSpace: "pre-wrap" }}><Blur text={n.message} /></div>
          <div className="small muted">{L.fmtTime(n.t) + (n.delivery && n.delivery.length ? " · sent: " + n.delivery.join(", ") : "")}</div></div></div>
      )) : <Empty title="No notifications" actions={<button className="btn" onClick={() => L.bridge.show("settings")}>Choose where they're sent</button>}>
        Crashes, updates, blocked mods and security events show up here, and on your phone or Discord if you turn that on.</Empty>}
    </div>
  </>);
}

/* ------------------------------------------------------------------ Logs */
const LV = { error: ["error", "!"], warning: ["warning", "⚠"], info: ["info", "i"] };
function Issue({ x }) {
  return (
    <div className={"issue " + x.level}><span className="ic">{LV[x.level] ? LV[x.level][1] : "i"}</span><span>
      <b>{x.title}</b>{x.count ? <span className="muted small">{" ×" + x.count + (x.last ? " · last " + x.last : "")}</span> : null}<br />
      {x.what}<br /><b>What to do:</b> {x.fix}
      {x.example && <div className="mono muted small" style={{ marginTop: 4 }}><Blur text={x.example} /></div>}
    </span></div>
  );
}
const VIA = { dashboard: "Dashboard", discord: "Discord", game: "In game" };
function Activity() {
  const [who, setWho] = useState(""), [via, setVia] = useState(""), [d, setD] = useState(null);
  const load = useCallback(async () => { try { setD(await L.api("/api/activity?limit=500&who=" + encodeURIComponent(who) + "&via=" + encodeURIComponent(via))); } catch (e) { L.toast(e.message); } }, [who, via]);
  useEffect(() => { load(); }, []);                 // eslint-disable-line react-hooks/exhaustive-deps
  const { SERVERS } = S();
  return (
    <div className="card tight" style={{ padding: "12px 14px" }}>
      <p className="small muted" style={{ margin: "0 0 8px" }}>Every change made by an admin: in the dashboard, with Discord commands and with in-game admin commands - who, what, when and from where.</p>
      <div className="row" style={{ gap: 8, marginBottom: 8 }}>
        <input placeholder="Filter by name" value={who} onChange={e => setWho(e.target.value)} style={{ maxWidth: 200 }} />
        <select value={via} onChange={e => setVia(e.target.value)} style={{ width: "auto" }}><option value="">Everywhere</option>{Object.entries(VIA).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
        <button className="btn sm" onClick={load}>Filter</button></div>
      {!d ? <div aria-busy="true">{[96, 88, 92, 70, 84].map((w, i) => <Skel key={i} w={w + "%"} style={{ marginTop: 10 }} />)}</div> : d.rows.length ? (
        <table className="small" style={{ width: "100%", borderCollapse: "collapse" }}><tbody>
          {d.rows.map((r, i) => (
            <tr key={i} style={{ borderTop: "1px solid var(--line)" }}>
              <td style={{ padding: "4px 6px", whiteSpace: "nowrap" }} className="muted">{L.fmtTime(r.t)}</td>
              <td style={{ padding: "4px 6px" }}><b>{r.who}</b></td>
              <td style={{ padding: "4px 6px" }}>{r.ok === false && <span style={{ color: "var(--crit-ink)" }}>✕ </span>}{r.action}
                {SERVERS.length > 1 && r.server && <span className="muted">{" (" + ((SERVERS.find(x => x.id === r.server) || {}).name || r.server) + ")"}</span>}</td>
              <td style={{ padding: "4px 6px" }} className="muted">{VIA[r.via] || r.via}{r.ip && <> · <Ip>{r.ip}</Ip></>}</td>
            </tr>))}
        </tbody></table>) : <p className="muted small">Nothing yet.</p>}
    </div>
  );
}
export function Logs({ reload }) {
  const ses = S().SESSION, canAct = ses.role === "owner" || ses.role === "admin";
  const [view, setView] = useState("server"), [lines, setLines] = useState(300);
  const [d, setD] = useState(null), [err, setErr] = useState("");
  const [open, setOpen] = useState({});              // line number -> explanation (or null while loading)
  const [explained, setExplained] = useState(null);
  const box = useRef(null), follow = useRef(true), first = useRef(true);
  const draw = useCallback(async () => {
    try { setD(await L.api("/api/logs?lines=" + lines)); setErr(""); } catch (e) { if (e.message !== "Please log in") setErr(e.message); }
  }, [lines]);
  useEffect(() => { setView("server"); setOpen({}); setExplained(null); follow.current = true; first.current = true; }, [reload]);
  useEffect(() => {
    if (view !== "server") return;
    draw();
    const t = setInterval(() => { if (!Object.keys(open).length) draw(); }, 5000);    // an explanation is open - don't redraw under it
    return () => clearInterval(t);
  }, [draw, view, open, reload]);
  // keep following the end of the log, unless you scrolled up or opened a line
  const atBottom = useRef(true);
  const onScroll = () => { const b = box.current; atBottom.current = b.scrollTop + b.clientHeight >= b.scrollHeight - 30; };
  useEffect(() => { const b = box.current; if (b && (first.current || (follow.current && atBottom.current))) { b.scrollTop = b.scrollHeight; first.current = false; } }, [d]);
  const explainAll = async () => {
    setExplained("loading");
    try { setExplained(await L.api("/api/logs/explain")); } catch (e) { setExplained(null); L.toast(e.message); }
  };
  const explainLine = async (i, text) => {
    if (i in open) { const o = { ...open }; delete o[i]; return setOpen(o); }
    follow.current = false;
    setOpen(o => ({ ...o, [i]: null }));
    try { const r = await L.api("/api/logs/explain", { json: { line: text } }); setOpen(o => ({ ...o, [i]: r.explain || false })); }
    catch (e) { L.toast(e.message); setOpen(o => { const x = { ...o }; delete x[i]; return x; }); }
  };
  const tabLink = (v, label) => <a href="#" onClick={e => { e.preventDefault(); if (v === "server") L.bridge.show("logs"); else setView(v); }}>{view === v ? <b>{label}</b> : label}</a>;
  return (<>
    <div className="row"><div><h1>Logs</h1><p className="sub">{canAct ? <>{tabLink("server", "Server log")} · {tabLink("activity", "Activity log")}</> : "Live view of Server.log. Refreshes every 5 seconds."}</p></div><span className="spacer" />
      {view === "server" && <select value={lines} onChange={e => setLines(+e.target.value)} style={{ width: "auto" }}><option value="300">Last 300 lines</option><option value="1000">Last 1000 lines</option><option value="2000">Last 2000 lines</option></select>}</div>
    {view === "activity" ? <Activity /> : <>
      {err && <div className="banner bad">{err}</div>}
      {d && d.hints.length > 0 && <div className="card" style={{ marginBottom: 16 }}><h2>What the log is telling you</h2>
        {d.hints.map((x, i) => <div key={i} className="issue warning"><span className="ic">⚠</span><span><b>{x.title + "."}</b> {x.text}<div className="mono muted" style={{ marginTop: 4 }}>{x.line}</div></span></div>)}</div>}
      <div className="row" style={{ margin: "0 0 10px", gap: 8 }}><button className="btn sm" onClick={explainAll}>Explain the whole log</button><span className="small muted">or click a red or yellow line</span></div>
      {explained === "loading" ? <p className="small muted">Reading the log…</p> : explained && (
        <div className="card" style={{ marginBottom: 16 }}><div className="row"><h2 style={{ margin: 0 }}>What happened</h2><span className="spacer" /><button className="btn sm" onClick={() => setExplained(null)}>Close</button></div>
          <p className="small muted">{explained.note + " Grouped by problem, most important first."}</p>
          {explained.groups.length ? explained.groups.map((x, i) => <Issue key={i} x={x} />) : <div className="issue info"><span className="ic">✓</span><span>No errors or warnings found.</span></div>}</div>)}
      <div className="log" ref={box} onScroll={onScroll}>
        {!d ? null : d.lines.length ? d.lines.map((l, i) => {
          const cls = /\[ERROR\]/.test(l) ? "e" : /\[WARN\]/.test(l) ? "w" : "";
          return <Fragment key={i}>
            <div className={cls} onClick={cls ? () => explainLine(i, l) : undefined}><Blur text={l} /></div>
            {i in open && <div className="xpl" style={{ whiteSpace: "normal", fontFamily: "inherit", margin: "4px 0 8px" }}>
              {open[i] === null ? <p className="small muted">…</p> : open[i] ? <Issue x={open[i]} /> : <div className="issue info"><span className="ic">i</span><span>Nothing known about this line.</span></div>}</div>}
          </Fragment>;
        }) : <span className="muted">The log is empty. It fills up once the server has started.</span>}
      </div>
    </>}
  </>);
}

/* ------------------------------------------------------------------ Servers */
const STATE = { running: ["good", "Running"], stopped: ["", "Stopped"], failed: ["bad", "Crashed"], starting: ["warn", "Starting"], restarting: ["warn", "Restarting"], stopping: ["warn", "Stopping"] };
export function StatePill({ state }) {
  const [cls, label] = STATE[state] || ["", state || "Unknown"];
  return <span className={"pill " + cls}><span className="dot" />{label}</span>;
}
const MAPS = ["gridmap_v2", "west_coast_usa", "east_coast_usa", "utah", "italy", "jungle_rock_island", "industrial", "small_island", "automation_test_track", "hirochi_raceway", "johnson_valley", "derby", "driver_training"];
const fmtCpu = c => c == null ? "-" : c < 0.01 ? "0" : c.toFixed(2);
async function refreshServers() { L.setServers((await L.api("/api/servers")).servers); L.bridge.refreshShell(); }

function ServerCard({ x, sys, win }) {
  const { SERVER } = S(), lim0 = x.limits || {}, u = x.usage || {};
  const [open, setOpen] = useState(false), [busy, setBusy] = useState(false);
  const [lim, setLim] = useState({ cpu: lim0.cpu_cores || 0, ram: lim0.ram_mb || 0, up: lim0.upload_kbps || 0 });
  const limText = [lim0.cpu_cores ? lim0.cpu_cores + (lim0.cpu_cores == 1 ? " core" : " cores") : "",
    lim0.ram_mb ? (lim0.ram_mb >= 1024 ? (lim0.ram_mb / 1024).toFixed(1) + " GB" : lim0.ram_mb + " MB") + " RAM" : "",
    lim0.upload_kbps ? (lim0.upload_kbps >= 1000 ? (lim0.upload_kbps / 1000).toFixed(1) + " Mbit/s" : lim0.upload_kbps + " kbit/s") + " mods" : ""].filter(Boolean).join(" · ") || "No limits";
  const act = a => async () => {
    if (a !== "start" && !confirm((a === "stop" ? "Stop " : "Restart ") + x.name + "? Players on it are disconnected.")) return;
    if (a === "start" && !(await L.reviewGate(x.id))) return;
    setBusy(true);
    try { await L.serverActionApi(a, { "X-ES-Server": x.id }); L.toast(a === "stop" ? x.name + " stopped" : x.name + " starting…"); } catch (e) { L.toast(e.message); }
    setTimeout(() => L.bridge.show("servers"), 1500);
  };
  const saveLim = async () => { try { const r = await L.api("/api/servers/limits", { json: { id: x.id, cpu_cores: lim.cpu, ram_mb: lim.ram, upload_kbps: lim.up } }); L.toast(r.note, 8000); L.bridge.show("servers"); } catch (e) { L.toast(e.message); } };
  const rename = async () => {
    const n = prompt("New name for " + x.name + " (shown in this dashboard)", x.name);
    if (!n) return;
    try { await L.api("/api/servers/settings", { json: { id: x.id, name: n } }); await refreshServers(); L.bridge.show("servers"); } catch (e) { L.toast(e.message); }
  };
  const del = async () => {
    const c = prompt("Delete " + x.name + " for good?\n\nIts config, mods, allow-list and player statistics are removed. This can't be undone.\n\nType the server's name to confirm:");
    if (c === null) return;
    try { const r = await L.api("/api/servers/delete", { json: { id: x.id, confirm: c } }); L.toast(r.note); if (S().SERVER === x.id) L.setServer("main"); await refreshServers(); L.bridge.show("servers"); } catch (e) { L.toast(e.message); }
  };
  return (
    <div className="card" style={{ marginTop: 12 }} data-limopen={open ? "1" : undefined}>
      <div className="row"><div><h2 style={{ margin: 0 }}>{x.name}{x.id === SERVER && <> <span className="badge">selected</span></>}</h2>
        <p className="small muted" style={{ margin: "4px 0 0" }}>{"Port " + (x.port ?? "?") + " · " + (x.map || "?") + " · " + x.online + "/" + (x.max_players ?? "?") + " players" + (x.has_authkey ? "" : " · no AuthKey")}</p></div>
        <span className="spacer" /><StatePill state={x.status.state} /></div>
      <div className="grid g3" style={{ marginTop: 12 }}>
        <div className="stat"><div className="label">CPU now</div><div className="value" style={{ fontSize: 20 }}>{fmtCpu(u.cpu_cores)}<span className="muted small"> cores</span></div></div>
        <div className="stat"><div className="label">RAM now</div><div className="value" style={{ fontSize: 20 }}>{u.mem_mb == null ? "-" : u.mem_mb}<span className="muted small"> MB</span></div></div>
        {!S().SESSION.container && <div className="stat"><div className="label">Limits</div><div className="note" style={{ marginTop: 6 }}>{limText}</div></div>}
      </div>
      <div className="row" style={{ marginTop: 12, flexWrap: "wrap" }}>
        {x.id !== SERVER && <button className="btn sm primary" onClick={() => L.bridge.switchServer(x.id)}>Manage this server</button>}
        {x.status.state === "running" ? <><button className="btn sm" disabled={busy} onClick={act("restart")}>Restart</button><button className="btn sm danger" disabled={busy} onClick={act("stop")}>Stop</button></>
          : <button className="btn sm" disabled={busy} onClick={act("start")}>Start</button>}
        {!S().SESSION.container && <button className="btn sm" onClick={() => setOpen(!open)}>Limits…</button>}
        <button className="btn sm" onClick={rename}>Rename</button>
        {x.id !== "main" && <button className="btn sm danger" onClick={del}>Delete</button>}
      </div>
      {open && <div style={{ marginTop: 12, borderTop: "1px solid var(--line)", paddingTop: 12 }}>
        <p className="small muted">{"0 = no limit. This computer has " + sys.cpu_cores + " CPU cores" + (sys.ram_mb ? " and " + (sys.ram_mb / 1024).toFixed(1) + " GB RAM" : "") + ". " + (win ? "On Windows the CPU and RAM limits apply while the dashboard is running; the mod download limit needs a one-time Yes on the server PC." : "Applied right away, and again after every restart.")}</p>
        <div className="lim">
          <label className="f"><span>CPU (cores)</span><input type="number" step="0.25" min="0" max={sys.cpu_cores} value={lim.cpu} onChange={e => setLim({ ...lim, cpu: e.target.value })} /><small>e.g. 1.5 = one and a half cores</small></label>
          <label className="f"><span>RAM (MB)</span><input type="number" step="256" min="0" value={lim.ram} onChange={e => setLim({ ...lim, ram: e.target.value })} /><small>The server restarts if it uses more</small></label>
          <label className="f"><span>Mod downloads (kbit/s)</span><input type="number" step="1000" min="0" value={lim.up} onChange={e => setLim({ ...lim, up: e.target.value })} /><small>Upload speed for players downloading mods. 10000 = 10 Mbit/s</small></label>
        </div>
        <div className="row"><button className="btn primary sm" onClick={saveLim}>Apply limits</button></div>
      </div>}
    </div>
  );
}

function AddServer({ servers }) {
  const used = servers.map(x => x.port).filter(Boolean);
  let next = 30814; while (used.includes(next) || next === 30815) next += 10;
  const [f, setF] = useState({ clone_from: "", name: "", port: next, max_players: 8, map: "gridmap_v2", authkey: "", private: false, start: true });
  const [busy, setBusy] = useState(false);
  const set = k => e => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const go = async () => {
    if (!confirm("Create \"" + f.name + "\" on port " + f.port + "?\n\nThis changes your network settings:\n• This computer's firewall opens port " + f.port + " (TCP + UDP)\n• Your router is NOT changed - forward port " + f.port + " there yourself for internet play")) return;
    setBusy(true);
    try { const r = await L.api("/api/servers/create", { json: f }); L.toast(r.note, 9000); await refreshServers(); L.bridge.show("servers"); }
    catch (e) { L.toast(e.message); setBusy(false); }
  };
  return (
    <div className="card" style={{ marginTop: 16 }}><h2>Add a server</h2>
      <p className="small muted">The new server starts with your main server's settings and its own empty mods folder. Each server that should be public needs its own AuthKey from <span className="mono">keymaster.beammp.com</span>.</p>
      <div className="grid g2">
        <label className="f"><span>Start from</span><select value={f.clone_from} onChange={set("clone_from")}><option value="">A fresh server (main server's basics)</option>{servers.map(x => <option key={x.id} value={x.id}>{"A copy of " + x.name}</option>)}</select><small>A copy takes over the config, who can join, moderation, bans, chat messages, events and restart times. Mods aren't copied - use Mods → Your mod packs → Share or move</small></label>
        <label className="f"><span>Name</span><input type="text" maxLength={60} placeholder="e.g. Racing server" value={f.name} onChange={set("name")} /></label>
        <label className="f"><span>Port</span><input type="number" min="1024" max="65535" value={f.port} onChange={set("port")} /><small>Forward it (TCP + UDP) on your router for internet play</small></label>
        <label className="f"><span>Max players</span><input type="number" min="1" max="100" value={f.max_players} onChange={set("max_players")} /></label>
        <label className="f"><span>Map</span><select value={f.map} onChange={set("map")}>{MAPS.map(x => <option key={x}>{x}</option>)}</select></label>
        <label className="f"><span>AuthKey (optional)</span><input type="password" autoComplete="off" placeholder="Paste a new key for this server" value={f.authkey} onChange={set("authkey")} /><small>Without one the server is only reachable directly by IP</small></label>
        <div><label className="toggle"><input type="checkbox" checked={f.private} onChange={set("private")} /><span><b>Private</b><small>Hide it from the public list</small></span></label>
          <label className="toggle"><input type="checkbox" checked={f.start} onChange={set("start")} /><span><b>Start it now</b><small>And whenever the computer starts</small></span></label></div>
      </div>
      <div className="row"><button className="btn primary" disabled={busy} onClick={go}>Create server</button></div>
    </div>
  );
}

/* ---------------- import an existing BeamMP server (owner only; spec-120/import.md 8) */
const MIG_WORKING = ["checking", "placing", "starting"];
const MIG_STEP = { checking: "Checking mods for viruses…", placing: "Putting everything in place…", starting: "Starting the server…" };
const migVal = v => typeof v === "boolean" ? (v ? "true" : "false") : String(v);
const migWrap = { overflowX: "auto", maxHeight: 260, overflowY: "auto" };
const migMono = { wordBreak: "break-all" };

function ImportServer({ servers }) {
  const [d, setD] = useState(null), [o, setO] = useState(null), [busy, setBusy] = useState("");
  const [path, setPath] = useState(""), [found, setFound] = useState(null), [msg, setMsg] = useState("");
  const file = useRef(null), was = useRef("");
  const load = useCallback(async () => {
    try { const r = await L.api("/api/migrate"); setD(r); return r; }
    catch (e) { if (e.message !== "Please log in") setMsg(e.message); }
  }, []);
  useEffect(() => { load(); }, [load]);
  const job = d && d.job, pv = job && job.preview, state = job ? job.state : "";
  // the ticks start from what the dashboard suggests, again for every new preview or other "Where to"
  useEffect(() => { setO(job && state === "preview" ? { ...job.defaults } : null); }, [job && job.job, pv && pv.target, state === "preview"]);
  // while Import works: look again every 2 s (a GET, so it is not written to the activity log)
  useEffect(() => {
    if (!MIG_WORKING.includes(state)) return;
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [state, load]);
  // a new server is there now: the Server menu and the cards above show it
  useEffect(() => {
    if (MIG_WORKING.includes(was.current) && (state === "done" || state === "failed")) refreshServers().catch(() => {});
    was.current = state;
  }, [state]);
  // the card is there at once (the page search looks for its title), the rest comes with the answer
  if (!d) return <div className="card" style={{ marginTop: 16 }}><h2>{"Import a BeamMP server"}</h2>{msg ? <div className="banner bad">{msg}</div> : <Skel h={40} />}</div>;

  const post = async (body, what) => {
    setBusy(what); setMsg("");
    try { const r = await L.api("/api/migrate", { json: body }); if (r.note && what !== "close") L.toast(r.note); if (what !== "find") await load(); return r; }
    catch (e) { setMsg(e.message); if (e.status === 404 || e.status === 409) await load(); }
    finally { setBusy(""); }
  };
  const upload = async e => {
    const f = e.target.files[0]; e.target.value = ""; if (!f) return;
    setBusy("upload"); setMsg("");
    try {
      const { CSRF, SERVER } = S();
      const r = await fetch("/api/migrate/upload?name=" + encodeURIComponent(f.name), { method: "PUT", headers: { "X-ES-CSRF": CSRF, "X-ES-Server": SERVER }, body: f });
      let j = {}; try { j = await r.json(); } catch (x) {}
      if (!r.ok) setMsg(j.error || ("Error " + r.status));
      await load();
    } catch (x) { setMsg(x.message); }
    finally { setBusy(""); }
  };
  const find = async () => { setFound(null); const r = await post({ action: "find" }, "find"); if (r) setFound(r.found || []); };
  const pickFile = () => file.current.click();
  const uploadInput = <input ref={file} type="file" accept=".zip" hidden onChange={upload} />;
  const cmd = "sudo beammp import /path/to/your/old/server";
  const head = <><h2>{"Import a BeamMP server"}</h2>
    <p className="small muted">Already run a BeamMP server? Bring it into EasyServer. You see everything that will be imported before anything changes. Your old server folder is not changed.</p></>;
  const banner = msg && <div className="banner bad" style={{ margin: "8px 0" }}>{msg}</div>;

  // 1. no job yet: the ways in for this computer
  if (!job) {
    const inbox = d.inbox || [];
    return (<div className="card" style={{ marginTop: 16 }}>{head}{banner}{uploadInput}
      {inbox.length > 0 && <div style={{ marginBottom: 12 }}><h3>{"Waiting to be imported"}</h3>
        {inbox.map(x => <div key={x.file} className="row" style={{ flexWrap: "wrap", gap: 6, padding: "6px 0", borderBottom: "1px solid var(--line)" }}>
          <div style={{ flex: "1 1 220px", minWidth: 0 }}><span className="mono" style={migMono}>{x.file}</span><span className="small muted">{" · " + L.fmtSize(x.size) + " · " + L.fmtTime(x.t)}</span>
            <div className="small muted">Sent with beammp import{x.from && <span className="mono" data-notr style={migMono}>{" · " + x.from}</span>}</div></div>
          <button className="btn sm primary" disabled={!!busy} onClick={() => post({ action: "inbox", file: x.file }, "open")}>Open</button>
          <button className="btn sm danger" disabled={!!busy} onClick={() => post({ action: "delete_inbox", file: x.file }, "del")}>Delete</button>
        </div>)}</div>}
      {busy === "upload" ? <p className="muted">Uploading…</p> : busy === "open" || busy === "folder" ? <p className="muted">Reading the server…</p> : null}
      {d.container ? <div className="row"><button className="btn" disabled={!!busy} onClick={pickFile}>Upload a .zip of the server folder</button></div>
        : d.platform === "windows" ? (d.lan ? <>
          <label className="f"><span>{"Folder of your old server"}</span><input type="text" maxLength={400} placeholder={"For example D:\\BeamMP-Server"} value={path} onChange={e => setPath(e.target.value)} onKeyDown={e => { if (e.key === "Enter" && path.trim() && !busy) post({ action: "folder", path: path.trim() }, "folder"); }} /></label>
          <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>
            <button className="btn primary" disabled={!!busy || !path.trim()} onClick={() => post({ action: "folder", path: path.trim() }, "folder")}>Look at this folder</button>
            <button className="btn" disabled={!!busy} onClick={find}>Find servers on this computer</button>
            <button className="btn" disabled={!!busy} onClick={pickFile}>Upload a .zip instead</button></div>
          {busy === "find" && <p className="muted">Looking for BeamMP servers…</p>}
          {found && (found.length ? <div style={{ marginTop: 8 }}>{found.map(x => <div key={x.path} className="row" style={{ flexWrap: "wrap", gap: 6, padding: "6px 0", borderBottom: "1px solid var(--line)" }}>
            <div style={{ flex: "1 1 220px", minWidth: 0 }}><span className="mono" style={migMono}>{x.path}</span>{(x.name || x.port) && <div className="small muted" data-notr>{[x.name, x.port].filter(Boolean).join(" · ")}</div>}</div>
            <button className="btn sm" disabled={!!busy} onClick={() => { setPath(x.path); setFound(null); post({ action: "folder", path: x.path }, "folder"); }}>Use this one</button></div>)}</div>
            : <p className="small muted">No BeamMP server folders found. Type the path of the folder that holds ServerConfig.toml.</p>)}
        </> : <><p className="small">Importing from a folder only works from your home network. Upload a .zip instead.</p>
          <div className="row"><button className="btn" disabled={!!busy} onClick={pickFile}>Upload a .zip of the server folder</button></div></>)
        : d.platform === "mac" ? <><p className="small">On your Mac, right-click your server folder in Finder and choose Compress. Then upload the .zip here.</p>
          <p className="small muted">Your Mac's EasyServer has a 20 GB disk, so it can import a server with up to a few GB of mods.</p>
          <div className="row"><button className="btn primary" disabled={!!busy} onClick={pickFile}>Upload a .zip of the server folder</button></div></>
        : <><p className="small">On the server computer, run this command, then press Check again:</p>
          <div className="row" style={{ flexWrap: "wrap", gap: 6 }}><code className="mono" data-notr style={{ ...migMono, flex: "1 1 220px", padding: "6px 8px", background: "var(--surface-2)", borderRadius: 6 }}>{cmd}</code>
            <button className="btn sm" onClick={async () => L.toast(await L.copyText(cmd) ? "Copied" : cmd)}>Copy</button></div>
          <div className="row" style={{ flexWrap: "wrap", gap: 6, marginTop: 8 }}><button className="btn" disabled={!!busy} onClick={() => { setMsg(""); load(); }}>Check again</button>
            <button className="btn" disabled={!!busy} onClick={pickFile}>Upload a .zip instead</button></div></>}
    </div>);
  }

  // 3. Import is working
  if (MIG_WORKING.includes(state)) {
    const pct = job.total ? Math.round(100 * job.done / job.total) : 0;
    return (<div className="card" style={{ marginTop: 16 }}><h2>{"Import a BeamMP server"}</h2>{banner}
      <p><b>Importing…</b></p>
      <p className="small">{MIG_STEP[state]}</p>
      {job.step && job.step !== MIG_STEP[state] && <p className="small muted">{job.step}</p>}
      {job.total > 0 && <div className="bar" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label="Import progress"><i style={{ width: pct + "%" }} /></div>}
      {state === "checking" && <div className="row" style={{ marginTop: 10 }}><button className="btn" disabled={!!busy} onClick={() => post({ action: "cancel", job: job.job }, "cancel")}>Cancel</button></div>}
    </div>);
  }

  // 4. finished, stopped or cancelled
  if (state !== "preview") {
    const r = job.result || {}, added = r.mods_added || [], blocked = r.mods_blocked || [], kept = r.mods_kept || [], skippedMods = r.mods_skipped || [];
    const ok = state === "done";
    return (<div className="card" style={{ marginTop: 16 }}><h2>{"Import a BeamMP server"}</h2>{banner}
      <div className={"banner " + (ok ? "info" : state === "failed" ? "bad" : "")} style={{ margin: "8px 0" }}><span>
        <b>{ok ? "Import finished." : state === "failed" ? "The import stopped." : "Import cancelled."}</b>{" "}{state === "failed" ? (job.error !== "The import stopped." && job.error) : ok && r.note}</span></div>
      {r.server && <p className="small"><span className="mono" data-notr>{r.name}</span></p>}
      {(r.notes || []).map((n, i) => <p key={i} className="small">{n}</p>)}
      {r.map_note && <p className="small">{r.map_note}</p>}
      {r.server && <p className="small">{added.length === 1 ? `Imported ${added.length} mod.` : `Imported ${added.length} mods.`}</p>}
      {blocked.length > 0 && <><p className="small"><b>{blocked.length === 1 ? `${blocked.length} mod was blocked by the virus check.` : `${blocked.length} mods were blocked by the virus check.`}</b></p>
        <div style={migWrap}><table><tbody>{blocked.map(b => <tr key={b.name}><td className="mono" data-notr style={migMono}>{b.name}</td><td className="small">{(b.reasons || []).join(" · ")}</td></tr>)}</tbody></table></div></>}
      {kept.length > 0 && <div style={migWrap}><table><tbody>{kept.map(n => <tr key={n}><td className="mono" data-notr style={migMono}>{n}</td><td className="small muted">already there - yours is kept</td></tr>)}</tbody></table></div>}
      {skippedMods.length > 0 && <><h3>{"Skipped"}</h3><div style={migWrap}><table><tbody>{skippedMods.map(s => <tr key={s.name}><td className="mono" data-notr style={migMono}>{s.name}</td><td className="small muted">{s.why}</td></tr>)}</tbody></table></div></>}
      {(r.plugins || []).length > 0 && <><h3>{"Server plugins"}</h3><div style={migWrap}><table><tbody>{r.plugins.map(p => <tr key={p.folder}><td className="mono" data-notr style={migMono}>{p.folder}</td><td className="small">{p.note}</td></tr>)}</tbody></table></div>
        {r.plugins.some(p => p.ok) && <p className="small muted">Imported plugins arrive turned off. Turn them on under Mods → Server plugins.</p>}</>}
      {r.undo && <p className="small">How things were before is saved as a backup: <span className="mono" data-notr style={migMono}>{r.undo}</span></p>}
      <div className="row" style={{ flexWrap: "wrap", gap: 6, marginTop: 8 }}>
        {r.server && r.server !== S().SERVER && <button className="btn primary" onClick={() => L.bridge.switchServer(r.server)}>Manage this server</button>}
        <button className="btn" disabled={!!busy} onClick={() => post({ action: "cancel", job: job.job }, "close")}>Close</button></div>
    </div>);
  }

  // 2. the preview: "This is what will be imported"
  if (!o) return null;
  const set = k => e => setO({ ...o, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const others = servers;
  const into = pv.target !== "new";
  const retarget = t => post({ action: "target", job: job.job, target: t }, "target");
  const usable = pv.plugins.filter(p => !p.own && !p.too_big);
  const tick = f => e => setO({ ...o, plugins: e.target.checked ? [...o.plugins, f] : o.plugins.filter(x => x !== f) });
  const noRoom = pv.space_needed > pv.space_free;
  const port = parseInt(o.port, 10);
  const tname = (servers.find(x => x.id === pv.target) || {}).name || pv.target;
  // Docker with BEAMMP_AUTH_KEY set in the hosting panel: the import never takes the old key, so there is no tick
  // and no "this replaces the AuthKey" warning. A key the Docker version saves itself is not encrypted.
  const panelKey = !!S().SESSION.authkey_from_panel;
  const apply = async () => {
    if (!confirm(into ? `Import into "${tname}"? Its settings are replaced. A backup of how it is now is made first.` : `Import "${o.name}" as a new server on port ${port}?`)) return;
    await post({ action: "apply", job: job.job, target: pv.target, name: o.name, port, settings: true, authkey: !!o.authkey && !panelKey, mods: !!o.mods,
      plugins: o.plugins, trust: !!o.trust, start: !!o.start }, "apply");
  };
  return (<div className="card" style={{ marginTop: 16 }}>{head}{banner}
    <h3>{"This is what will be imported"}</h3>
    <p className="small muted"><span className="mono" data-notr style={migMono}>{job.label}</span></p>

    <h3>{"Where to"}</h3>
    {!d.container && <label className="toggle" style={{ borderBottom: 0 }}><input type="radio" name="mig-target" checked={!into} disabled={!pv.can_new || !!busy} onChange={() => retarget("new")} />
      <span><b>{"As a new server"}</b>{!pv.can_new && <small>{"You already have 20 servers - that's the limit."}</small>}</span></label>}
    <label className="toggle" style={{ borderBottom: 0 }}><input type="radio" name="mig-target" checked={into} disabled={!!busy} onChange={() => retarget(pv.target_default !== "new" ? pv.target_default : (others[0] || {}).id || "main")} />
      <span><b>{"Into the selected server (its settings are replaced - a backup is made first)"}</b></span></label>
    {into && <label className="f"><select value={pv.target} disabled={!!busy} onChange={e => retarget(e.target.value)} data-notr>{others.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>}
    {busy === "target" && <p className="muted">Reading the server…</p>}

    <div className="grid g2" style={{ marginTop: 8 }}>
      <label className="f"><span>Name</span><input type="text" maxLength={60} value={o.name} onChange={set("name")} /></label>
      <label className="f"><span>Port</span><input type="number" min="1024" max="65535" value={o.port} disabled={!!d.container} onChange={set("port")} />{pv.port_note && <small>{pv.port_note}</small>}</label>
    </div>
    {pv.port_busy && port === pv.port && <div className="banner warn" style={{ margin: "4px 0 8px" }}>{`Port ${pv.port} is in use right now - probably by your old server. Stop it before you start this one, or pick another port.`}</div>}
    {pv.other_running && <div className="banner warn" style={{ margin: "4px 0 8px" }}>Another BeamMP server is running on this computer (not started by EasyServer).</div>}

    <h3>{"Settings that will be taken over"}</h3>
    {pv.settings.length > 0 && <div style={migWrap}><table><tbody>{pv.settings.map(s => <tr key={s.key}><td className="mono">{s.key}</td><td className="mono" data-notr style={migMono}>{migVal(s.value)}</td></tr>)}</tbody></table></div>}
    {pv.dropped.length > 0 && <details style={{ marginTop: 6 }}><summary className="small"><b>{"Not taken over"}</b>{" (" + pv.dropped.length + ")"}</summary>
      <div style={migWrap}><table><tbody>{pv.dropped.map((x, i) => <tr key={i}><td className="mono" style={migMono}>{x.key}</td><td className="small muted">{x.why}</td></tr>)}</tbody></table></div></details>}

    <h3>AuthKey</h3>
    {panelKey ? <p className="small">{"Your AuthKey is set in the hosting panel."}</p>
      : pv.authkey ? <><p className="small">{d.container ? "Found - it will be saved." : "Found - it will be saved encrypted."}</p>
      <label className="toggle" style={{ borderBottom: 0 }}><input type="checkbox" checked={!!o.authkey} onChange={set("authkey")} /><span><b>{"Take over the AuthKey"}</b>
        <small>{"Don't run your old server with the same AuthKey at the same time - BeamMP refuses one of them."}</small></span></label>
      {pv.authkey_replaces && <div className="banner warn" style={{ margin: "4px 0 8px" }}>This replaces the AuthKey this server has now. The backup can't bring the old key back.</div>}</>
      : pv.authkey_unreadable ? <p className="small">There is an AuthKey line, but it couldn't be read (it needs "quotes").</p>
      : <p className="small">Not found in ServerConfig.toml - add it later under Config → AuthKey.</p>}

    <h3>Mods</h3>
    <p className="small">{pv.mods.length === 1 ? `${pv.mods.length} mod, ${L.fmtSize(pv.mods_size)}` : `${pv.mods.length} mods, ${L.fmtSize(pv.mods_size)}`}</p>
    {pv.mods.length > 0 && <><label className="toggle" style={{ borderBottom: 0 }}><input type="checkbox" checked={!!o.mods} onChange={set("mods")} /><span><b>{"Take over the mods"}</b><small>{"Every mod is virus-checked before it is added."}</small></span></label>
      <div style={migWrap}><table><tbody>{pv.mods.map(m => <tr key={m.name}><td className="mono" data-notr style={migMono}>{m.name}</td><td className="small">{L.fmtSize(m.size)}</td>
        <td className="small muted">{m.dup ? "already there - yours is kept" : m.note}</td></tr>)}</tbody></table></div></>}

    {pv.plugins.length > 0 && <><h3>{"Server plugins"}</h3>
      <p className="small">Server plugins run their own code on this computer. Only tick the ones you trust.</p>
      {pv.plugins.map(p => <label key={p.folder} className="toggle" style={{ borderBottom: 0 }}>
        <input type="checkbox" checked={o.plugins.includes(p.folder)} disabled={p.own || p.too_big} onChange={tick(p.folder)} />
        <span><b className="mono" data-notr style={migMono}>{p.folder}</b><small>{`${p.files} files, ${p.lua} Lua files, ${L.fmtSize(p.size)}`}</small>{p.note && <small style={{ display: "block" }}>{p.note}</small>}</span></label>)}
      {o.plugins.length > 0 && <label className="toggle" style={{ borderBottom: 0 }}><input type="checkbox" checked={!!o.trust} onChange={set("trust")} /><span><b>{"I trust the authors of the plugins I ticked"}</b></span></label>}
      {usable.length > 0 && <p className="small muted">Imported plugins arrive turned off. Turn them on under Mods → Server plugins.</p>}</>}

    {pv.skipped_count > 0 && <details style={{ marginTop: 10 }}><summary className="small"><b>{"Skipped"}</b>{" · "}{pv.skipped_count === 1 ? `${pv.skipped_count} file skipped` : `${pv.skipped_count} files skipped`}</summary>
      <div style={migWrap}><table><tbody>{pv.skipped.map((s, i) => <tr key={i}><td className="mono" data-notr style={migMono}>{s.path}</td><td className="small muted">{s.why}</td></tr>)}</tbody></table></div></details>}

    <div className="row" style={{ flexWrap: "wrap", gap: 12, marginTop: 12 }}><span className="small"><b>{"Space needed"}</b>{" " + L.fmtSize(pv.space_needed)}</span><span className="small"><b>Free</b>{" " + L.fmtSize(pv.space_free)}</span></div>
    {noRoom && <div className="banner bad" style={{ margin: "6px 0" }}>There isn't enough free space on this computer for this import.</div>}
    <label className="toggle" style={{ borderBottom: 0 }}><input type="checkbox" checked={!!o.start} onChange={set("start")} /><span><b>{"Start it when the import is done"}</b></span></label>
    <p className="small muted">Your old server folder is not changed.</p>
    <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>
      <button className="btn primary" disabled={!!busy || noRoom || (o.plugins.length > 0 && !o.trust)} onClick={apply}>{busy === "apply" ? "Importing…" : "Import"}</button>
      <button className="btn" disabled={!!busy} onClick={() => post({ action: "cancel", job: job.job }, "cancel")}>Cancel</button></div>
  </div>);
}

export function Servers({ reload }) {
  const [d, err, load] = useApi("/api/servers", reload);
  const main = useRef(null);
  useEffect(() => { if (d) L.setServers(d.servers); }, [d]);
  // refresh every 15 s, but not while a Limits box is open
  useEffect(() => {
    const t = setInterval(() => { const m = document.getElementById("main"); if (m && !m.querySelector("[data-limopen]")) load(); }, 15000);
    return () => clearInterval(t);
  }, [load]);
  if (!d) return <Wait err={err} retry={load} />;
  return (<div ref={main}>
    <div className="row"><div><h1>Servers</h1><p className="sub">Run several BeamMP servers on this computer. Each has its own port, mods, config, allow-list and limits. The other pages show the server picked in the Server menu.</p></div></div>
    {d.servers.map(x => <ServerCard key={x.id + ":" + reload} x={x} sys={d.system} win={d.platform === "windows"} />)}
    {!S().SESSION.container && <AddServer key={"add" + reload} servers={d.servers} />}
    {(S().SESSION.role === "owner" || !S().SESSION.role) && <ImportServer key={"imp" + reload} servers={d.servers} />}
    {canSetUpPi() && !S().SESSION.container && <AllComputers key={"all" + reload} />}
    {canSetUpPi() && !S().SESSION.container && <RaspberryPi key={"pi" + reload} />}
  </div>);
}
