// Health page: health report, "someone can't join?", automatic port forwarding, network check.
import { useEffect, useState } from "react";
import * as L from "./legacy.js";
import { Blur, Ip } from "./pages.jsx";
import { ask, cacheGet, cachedApi, Oops, Skel, SkelCard } from "./ui.jsx";
import { Performance } from "./extras.jsx";
import { openFeedback } from "./feedback.jsx";

const MARK = { pass: ["ok", "✓"], ok: ["ok", "✓"], fail: ["bad", "✕"], bad: ["bad", "✕"], warn: ["warn", "!"], info: ["info", "i"] };
const Check = ({ state, children }) => { const k = MARK[state] || MARK.info; return <div className="check"><span className={"mark " + k[0]}>{k[1]}</span><div>{children}</div></div>; };
const srv = () => encodeURIComponent(L.state().SERVER || "");
const NEW_TAB = { target: "_blank", rel: "noopener noreferrer" };
// who may see the tunnel card: the owner (changes it) and admins (read only); the server refuses everyone else too
const tunnelRole = () => {
  const ses = L.state().SESSION, r = L.myRole();
  if (r && r.perms) return "";                      // custom roles: never (the routes refuse them)
  const role = r ? r.role : ses.role || "owner";   // an extra account has its own role on each server
  return role === "owner" ? "owner" : role === "admin" ? "admin" : "";
};
const toTunnel = () => { const el = document.getElementById("tunnel-card"); if (el) { const c = el.querySelector("details.cmp"); if (c) c.open = true; el.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); el.classList.add("found"); setTimeout(() => el.classList.remove("found"), 1800); } };

/* ---------------- Docker: the host or the panel opens the ports, so this replaces the port forwarding card */
function PanelPorts() {
  const [d, setD] = useState(() => cacheGet("/api/overview") ?? null);
  useEffect(() => { cachedApi("/api/overview").then(setD, () => {}); }, []);
  const port = d && d.port;
  return (<div className="card" style={{ marginTop: 16 }}><h2>Port</h2>
    <p className="small muted">Ports are handled by your hosting panel or Docker.</p>
    {port ? <p className="small">{`Players join on port ${port}.`}</p> : null}
    <p className="small muted" style={{ margin: "8px 0 0" }}>Friends can't reach you and you can't open ports? You can run playit.gg's own container next to this one - see the README (Docker → Join without port forwarding).</p>
  </div>);
}

/* ---------------- join without port forwarding (a tunnel through playit.gg, switched on by the owner) */
const TUNNEL_BADGE = {
  off: ["", "Off"], running: ["good", "On"], starting: ["good", "On"], waiting: ["good", "On"], stopped: ["good", "On"],
  not_installed: ["warn", "Setting up"], downloading: ["warn", "Setting up"], no_key: ["warn", "Setting up"], no_address: ["warn", "Setting up"],
  crashing: ["bad", "Problem"], changed: ["bad", "Problem"], failed: ["bad", "Problem"],
};
function tunnelStatus(state) {
  if (state === "running" || state === "starting") return ["ok", "playit.gg program: running"];
  if (state === "crashing" || state === "failed") return ["bad", "playit.gg program: keeps stopping - check the secret key on playit.gg"];
  if (state === "changed") return ["bad", "playit.gg program: the file was changed, so it wasn't started - press Download again"];
  if (state === "not_installed" || state === "downloading") return ["warn", "playit.gg program: not downloaded yet"];
  return ["info", "playit.gg program: stopped - it starts when a server starts"];
}
function Tunnel() {
  const who = tunnelRole(), container = L.state().SESSION.container;
  const [d, setD] = useState(null), [err, setErr] = useState(""), [busy, setBusy] = useState(""), [agree, setAgree] = useState(false);
  const [key, setKey] = useState(""), [editKey, setEditKey] = useState(false), [addrs, setAddrs] = useState({}), [test, setTest] = useState(null);
  const load = async () => {
    try { const x = await L.api("/api/tunnel"); setD(x); setErr(""); setAddrs(a => { const o = {}; x.servers.forEach(s => { o[s.id] = s.id in a && a[s.id] !== s.address ? a[s.id] : s.address; }); return o; }); }
    catch (e) { setErr(e.status === 403 ? "hide" : e.message); }
  };
  useEffect(() => { if (who && !container) load(); }, []);
  const job = d && d.job, jobRuns = !!(job && !job.finished);
  useEffect(() => { if (!jobRuns) return; const t = setTimeout(load, 1500); return () => clearTimeout(t); }, [d]);
  if (!who || err === "hide") return null;
  if (container) return (<div className="card" id="tunnel-card" style={{ marginTop: 16 }}>
    <div className="row"><h2 style={{ margin: 0 }}>Join without port forwarding <span className="badge">Not available</span></h2></div>
    <p className="small muted" style={{ margin: "8px 0 0" }}>Not available here - see the README (Docker → Join without port forwarding).</p></div>);
  if (err && !d) return <Oops id="tunnel-card" err={err} retry={load} title="Join without port forwarding couldn't load" style={{ marginTop: 16 }} />;
  if (!d) return <SkelCard lines={3} style={{ marginTop: 16 }} />;
  const owner = who === "owner";
  const post = async (path, body, k, done) => {
    setBusy(k);
    try { const r = await L.api(path, { json: body }); if (r.tunnel) setD(r.tunnel); done && done(r); } catch (e) { L.toast(e.message, 8000); }
    setBusy(""); load();
  };
  const turnOn = () => post("/api/tunnel/switch", { on: true, accept: "playit" }, "on", r => L.toast(r.downloading ? "Tunnel turned on - downloading the playit.gg program" : "Saved"));
  const turnOff = async () => {
    if (await ask({ title: "Turn off the tunnel?", text: "Friends then need your home address and port forwarding again (if Automatic port forwarding is on, it opens the port by itself). Your playit.gg account and tunnels stay - delete them on playit.gg if you don't need them.", ok: "Turn off", danger: true }))
      post("/api/tunnel/switch", { on: false }, "off", () => L.toast("Tunnel turned off"));
  };
  const remove = async () => {
    if (await ask({ title: "Remove the playit.gg program and its key from this computer?", text: "To use the tunnel again you'll need a new secret key from playit.gg.", ok: "Remove", danger: true }))
      post("/api/tunnel/remove", {}, "remove", () => { setAgree(false); L.toast("Removed"); });
  };
  const download = () => post("/api/tunnel/download", {}, "download");
  const saveKey = () => { const v = key.trim(); if (!v) return; post("/api/tunnel/key", { key: v }, "key", r => { setKey(""); setEditKey(false); L.toast(r.note || "Key saved."); }); setKey(""); };
  const saveAddrs = () => post("/api/tunnel/address", { addrs: Object.fromEntries(d.servers.map(s => [s.id, (addrs[s.id] || "").trim()])) }, "addr", () => { setTest(null); L.toast("Addresses saved"); });
  const runTest = async () => { setBusy("test"); try { setTest((await L.api("/api/tunnel/test")).results); } catch (e) { L.toast(e.message, 8000); } setBusy(""); };
  const [bcls, blabel] = !d.available ? ["", "Not available"] : job && job.finished && job.ok === false && d.state === "not_installed" ? ["bad", "Problem"] : TUNNEL_BADGE[d.state] || ["", "Off"];
  const mac = d.platform === "mac", win = d.platform === "windows";
  const results = {}; (test || d.servers.map(s => s.test).filter(Boolean)).forEach(r => { results[r.id] = r; });
  const tunneled = d.servers.filter(s => s.address);
  const intro = <p className="small muted" style={{ margin: "8px 0 0" }}>Your router can't forward ports, or your internet provider shares one address between many homes? A tunnel gives your server an internet address of its own. Friends join it like any other address and install nothing.</p>;
  const company = <p className="small" style={{ margin: "6px 0" }}>The tunnel is run by playit.gg, a company that isn't part of EasyServer. Their program runs on this computer and keeps a connection open to their servers.</p>;
  const fTraffic = <li><b>All game traffic goes through playit.gg. They can see who connects and when, and could read what is sent.</b></li>;
  const fPremium = <li>BeamMP needs TCP and UDP. playit.gg only offers that with playit Premium, a paid plan - see their website for the price. EasyServer gets no money from it.</li>;
  const fAccount = <li>You make the playit.gg account yourself, on their website. The dashboard never sees your playit.gg password.</li>;
  const fLag = <li>Players get a little more lag, because the game traffic takes a detour through playit.gg's servers.</li>;
  const fRights = <li>{win ? "On Windows the program runs with your account's rights, like any program you install. It could read your files and the keys the dashboard saved, and a tunnel made on playit.gg could reach other programs on this PC and devices on your home network. Keep your playit.gg account safe."
    : "It runs in a locked-down account that can't read your server or dashboard files. On this computer it can only reach your game ports, and on your home network only devices that have a public address of their own (and name lookups)."}</li>;
  const fDown = <li>If playit.gg changes its plans or is down, friends can't join through the tunnel until it's back - or until you turn this off and use port forwarding.</li>;
  const facts = <>{company}<ul className="small" style={{ margin: "4px 0" }}>{fTraffic}{fPremium}{fAccount}{fLag}{fRights}{fDown}</ul></>;
  // port forwarding and the tunnel side by side, so the owner can choose (shown open while off, folded away while on)
  const compare = <>
    <h3 className="ph" style={{ margin: "12px 0 4px" }}>Two ways to let friends in</h3>
    <div className="grid g2" style={{ margin: "6px 0" }}>
      <div className="card tight" style={{ padding: "10px 14px" }}><b>Open a port on your router</b>
        <ul className="small" style={{ margin: "4px 0" }}>
          <li>Free. EasyServer can open it for you if your router allows it (UPnP); otherwise you set it up once in the router.</li>
          <li>Won't work if your internet provider shares one address between many homes, or if you can't change your router's settings.</li>
          <li>Players connect to your home address and can see it. A public server shows it in the BeamMP list too.</li>
          <li>Nothing extra runs on this computer. EasyServer opens only the game port, never the dashboard.</li>
        </ul></div>
      <div className="card tight" style={{ padding: "10px 14px" }}><b>Tunnel through playit.gg</b>
        <ul className="small" style={{ margin: "4px 0" }}>
          <li>Works without your router, even when your provider shares one address between many homes.</li>
          <li>Needs playit Premium, a paid plan from playit.gg. If it ends or playit.gg is down, friends can't join this way.</li>
          <li>Invites, the status page and Discord give the tunnel address instead of your home address. A public server's list entry still shows your home address.</li>
          <li>playit.gg sees every player's IP address and all game traffic.</li>
          <li>{win ? "Their program runs on this computer with your account's rights. EasyServer checks the file before every start and keeps it away from the dashboard."
            : "Their program runs on this computer in a locked-down account. EasyServer checks the file before every start and keeps it away from the dashboard."}</li>
          <li>All players arrive from one address, so "Max players from one internet connection" and the BeamMP-only guard can't tell them apart. Bans and the join check work by name and keep working.</li>
          <li>A little more lag, because the game traffic takes a detour through playit.gg's servers.</li>
        </ul></div>
    </div>
    <p className="small"><b>Which should I pick?</b> If you can change your router's settings, start with port forwarding: it's free and direct. Use the tunnel when port forwarding can't work for you. You can switch back at any time.</p></>;
  const version = <p className="small muted" style={{ margin: "6px 0 0" }}>{`Version ${d.version} from github.com/playit-cloud/playit-agent. Before it runs - every time - the dashboard checks that the file is exactly the one EasyServer was tested with.`}</p>;
  const head = <div className="row" style={{ flexWrap: "wrap", gap: 6 }}><h2 style={{ margin: 0 }}>Join without port forwarding <span className={"badge " + bcls}>{blabel}</span></h2><span className="spacer" />
    {owner && d.on && <button className="btn sm" disabled={busy === "off"} onClick={turnOff}>Turn off</button>}</div>;
  if (!d.available) return (<div className="card" id="tunnel-card" style={{ marginTop: 16 }}>{head}
    <p className="small muted" style={{ margin: "8px 0 0" }}>Not available on this computer: playit.gg has no program for it.</p></div>);
  if (!d.on) return (<div className="card" id="tunnel-card" style={{ marginTop: 16 }}>{head}{intro}
    <details className="cmp" style={{ margin: "8px 0" }}><summary className="small"><b>Port forwarding or tunnel?</b></summary>{compare}</details>
    <h3 className="ph" style={{ margin: "12px 0 4px" }}>Before you turn it on</h3>
    <ul className="small" style={{ margin: "4px 0" }}>{fTraffic}{fPremium}{fRights}</ul>
    <details style={{ margin: "8px 0" }}><summary className="small"><b>What to know about playit.gg</b></summary>{company}<ul className="small" style={{ margin: "4px 0" }}>{fAccount}{fLag}{fDown}</ul>{version}</details>
    {owner ? <>
      <label className="toggle" style={{ marginTop: 8 }}><input type="checkbox" checked={agree} onChange={e => setAgree(e.target.checked)} /><span><b>I understand that the playit.gg program will run on this computer and that the game traffic goes through playit.gg.</b></span></label>
      <div className="row" style={{ marginTop: 8 }}><button className="btn primary" disabled={!agree || busy === "on"} onClick={turnOn}>Turn on and download</button></div>
      {(d.installed || d.key) && <div className="row" style={{ marginTop: 8 }}><button className="btn sm" disabled={busy === "remove"} onClick={remove}>Remove the playit.gg program</button></div>}
    </> : <p className="small muted" style={{ margin: "8px 0 0" }}>Only the owner can change this.</p>}
  </div>);
  const [scls, stext] = tunnelStatus(d.state);
  const canDownload = owner && !jobRuns && (d.state === "changed" || d.state === "not_installed" || d.installed !== d.version);
  return (<div className="card" id="tunnel-card" style={{ marginTop: 16 }}>{head}{intro}
    {!owner && <p className="small muted" style={{ margin: "6px 0 0" }}>Only the owner can change this.</p>}
    <details className="cmp" style={{ margin: "8px 0" }}><summary className="small"><b>Port forwarding or tunnel?</b></summary>{compare}</details>
    <details style={{ margin: "8px 0" }}><summary className="small"><b>What to know about playit.gg</b></summary>{facts}{version}</details>
    <Check state={scls}><b>{stext}</b>
      {jobRuns && <div className="small muted">{`Downloading the playit.gg program… ${job.percent || 0}%`}</div>}
      {job && job.finished && job.ok === false && job.error && <div className="small"><Blur text={job.error} /></div>}
      {d.error && <div className="small"><Blur text={d.error} /></div>}
      {canDownload && <div style={{ marginTop: 6 }}><button className="btn sm" disabled={busy === "download"} onClick={download}>Download again</button></div>}</Check>
    {mac && d.mac_ports_open && tunneled.length > 0 && <div className="banner warn" style={{ margin: "10px 0 0" }}><span className="small">{`Your Mac still opens port ${tunneled.map(s => s.port).join(", ")} on your router, so your home address can still be reached. To stop that, run the Mac installer again and don't let it open the port.`}</span></div>}

    <h3 className="ph" style={{ margin: "14px 0 4px" }}>Connect it to your playit.gg account</h3>
    <ol className="small" style={{ margin: "4px 0", paddingLeft: 0, listStyle: "none" }}>
      <li>1. Open playit.gg, log in or make an account, and get playit Premium. <a href="https://playit.gg" {...NEW_TAB} data-notr>{"playit.gg ↗"}</a></li>
      <li>2. Add an agent for a server without a screen (playit.gg calls it Docker or manual setup). It shows a secret key - copy it.</li>
      <li>3. Paste the secret key here. It's stored encrypted and never shown again.</li></ol>
    {d.key && !editKey ? <div className="row small" style={{ marginTop: 6 }}><span className="mark ok">✓</span><span>Key saved.</span>
      {owner && <button className="btn sm" onClick={() => setEditKey(true)}>Change the key</button>}</div>
      : owner ? <div className="row" style={{ marginTop: 6, flexWrap: "wrap", gap: 6 }}>
        <label className="f" style={{ flex: "1 1 260px", margin: 0 }}><span>Agent secret key</span>
          <input type="password" autoComplete="off" spellCheck={false} value={key} onChange={e => setKey(e.target.value)} onKeyDown={e => { if (e.key === "Enter") saveKey(); }} /></label>
        <button className="btn primary" style={{ alignSelf: "flex-end" }} disabled={busy === "key" || !key.trim()} onClick={saveKey}>Save key</button></div> : null}

    <h3 className="ph" style={{ margin: "14px 0 4px" }}>Make a tunnel for each server</h3>
    {d.servers.map(s => { const r = results[s.id]; return (<div key={s.id} style={{ margin: "8px 0" }}>
      <p className="small" style={{ margin: "0 0 4px" }}>{`On playit.gg, add a tunnel to this agent: type TCP+UDP (or BeamMP), 1 port, local address 127.0.0.1, local port ${s.port}. Then copy the address playit.gg shows and paste it here.`}</p>
      <p className="small" style={{ margin: "0 0 4px", color: "var(--warn-ink)" }}>{`Use the game port ${s.port} only. Never make a tunnel to the dashboard's port (${d.dashport}) or to anything else on this computer.`}</p>
      <label className="f" style={{ margin: 0 }}><span>{`Address for ${s.name}`}</span>
        {owner ? <input type="text" autoComplete="off" spellCheck={false} placeholder="e.g. name.gl.at.ply.gg:12345" value={addrs[s.id] ?? ""} onChange={e => setAddrs(a => ({ ...a, [s.id]: e.target.value }))} style={{ maxWidth: 360 }} />
          : <span className="mono">{s.address ? <Ip>{s.address}</Ip> : "-"}</span>}
        {owner && <small>Paste it with the port. Leave empty if this server doesn't use the tunnel.</small>}</label>
      {!s.address ? <Check state="warn"><span className="small">No tunnel address - friends need port forwarding for this server.</span></Check>
        : r && r.address === s.address ? <Check state={r.ok ? "ok" : "bad"}><span className="small">{r.ok ? `Answers (${r.ms} ms). UDP can't be tested from here - join once to be sure.` : `Nothing answers. Is the server running, and does the tunnel on playit.gg point to local port ${s.port}?`}</span></Check> : null}
      {s.address && !s.private && <div className="banner warn" style={{ margin: "6px 0 0" }}><span className="small">{`${s.name} is on the public BeamMP list. The list shows your home address, which players can't reach without port forwarding, and shows your home IP to everyone. Make it private and share the tunnel address instead.`}{" "}
        <button className="btn sm" onClick={() => { if (s.id !== L.state().SERVER) L.bridge.switchServer(s.id); L.bridge.show("config"); }}>Open Config</button></span></div>}
    </div>); })}
    <div className="row" style={{ marginTop: 8, flexWrap: "wrap", gap: 6 }}>
      {owner && <button className="btn primary" disabled={busy === "addr"} onClick={saveAddrs}>Save addresses</button>}
      <button className="btn" disabled={busy === "test" || !tunneled.length} onClick={runTest}>{busy === "test" ? "Testing…" : "Test now"}</button>
      <span className="spacer" />
      {owner && <button className="btn sm" disabled={busy === "remove"} onClick={remove}>Remove the playit.gg program</button>}</div>
  </div>);
}

/* ---------------- server health report */
function HealthReport({ tick }) {
  const [st, setSt] = useState(() => ({ h: cacheGet("/api/health") ?? null, reps: cacheGet("/api/health/reports") ?? null, err: "" }));
  const [deep, setDeep] = useState(false);
  const load = async d => {
    setDeep(!!d);
    try { const [h, reps] = await Promise.all([d ? L.api("/api/health?deep=1") : cachedApi("/api/health"), cachedApi("/api/health/reports")]); setSt({ h, reps, err: "" }); }
    catch (e) { setSt(s => ({ ...s, err: e.message })); }
    setDeep(false);
  };
  useEffect(() => { load(false); }, [tick]);
  const { h, reps, err } = st;
  if (err && !h) return <Oops err={err} retry={() => load(false)} title="The health report couldn't load" />;
  if (!h) return <SkelCard lines={7} />;
  const pill = h.overall === "fail" ? <span className="badge bad">{h.failed > 1 ? `${h.failed} problems` : `${h.failed} problem`}</span>
    : h.overall === "warn" ? <span className="badge warn">{h.warned > 1 ? `${h.warned} warnings` : `${h.warned} warning`}</span> : <span className="badge good">All good</span>;
  const word = s => s === "pass" ? "Passed" : s === "fail" ? "Failed" : s === "warn" ? "Warning" : "";
  return (<div className="card">
    <div className="row"><h2 style={{ margin: 0 }}>Server health report {pill}</h2><span className="spacer" />
      <button className="btn sm" onClick={() => load(false)}>Check again</button>
      <button className="btn sm" disabled={deep} onClick={() => load(true)}>{deep ? "Checking…" : "Full check"}</button>
      <a className={"btn sm" + (h.failed ? " primary" : "")} href={"/api/health/report?srv=" + srv()} download>Download diagnostic report</a>
      {h.failed > 0 && <button type="button" className="btn sm" onClick={() => openFeedback({ kind: "bug", failed: h.checks.filter(c => c.state === "fail").map(c => c.title) })}>Report this problem</button>}</div>
    <div style={{ marginTop: 8 }}>{h.checks.map((c, i) => <Check key={i} state={c.state}>
      <b>{c.title}</b> <span className="small muted">{word(c.state)}</span>
      <div className="small muted">{String(c.detail ?? "").split("\n").map((l, j) => <div key={j}><Blur text={l} /></div>)}</div>
      {c.fix && <div className="small"><b>What to do:</b> <Blur text={c.fix} />
        {c.go && c.go !== L.state().TAB && c.state !== "pass" && L.myTabs().some(t => t[0] === c.go) && <>{" "}<button className="btn sm" style={{ marginLeft: 4 }}
          onClick={() => { if (c.go === "settings") window.esSettingsAll = true; L.bridge.show(c.go); }}>{"Fix it"}</button></>}</div>}
    </Check>)}</div>
    <p className="small muted" style={{ margin: "8px 0 0" }}>{h.failed
      ? <>Something failed - the <b>diagnostic report</b> has everything needed to get help (versions, checks, settings, the end of the log). Keys, tokens and your public IP are removed from it.</>
      : "The diagnostic report collects versions, these checks, settings and the end of the log for when you need help - keys, tokens and your public IP are removed."}{" The dashboard re-checks every 30 minutes and saves a report by itself when something breaks."}</p>
    {reps && reps.reports.length > 0 && <details style={{ marginTop: 6 }}><summary className="small"><b>{`Saved reports (${reps.reports.length})`}</b></summary>
      {reps.reports.map(r => <div className="row small" style={{ padding: "3px 0" }} key={r.file}><span>{L.fmtTime(r.t)}</span><span className="spacer" />
        <a href={"/api/health/saved?file=" + encodeURIComponent(r.file) + "&srv=" + srv()} download>Download</a></div>)}</details>}
  </div>);
}

/* ---------------- someone can't join? */
function JoinDoctor() {
  const [name, setName] = useState(""), [busy, setBusy] = useState(false), [found, setFound] = useState(null);
  const go = async () => {
    setBusy(true);
    try { setFound((await L.api("/api/health/join?player=" + encodeURIComponent(name.trim()))).findings); } catch (e) { L.toast(e.message); }
    setBusy(false);
  };
  return (<div className="card" style={{ marginTop: 16 }}>
    <h2>Someone can't join?</h2><p className="small muted">Type their BeamMP name - the dashboard looks at what the server recorded for them (refused, banned, not on the list, server full…) and the usual network problems.</p>
    <div className="row"><input type="text" placeholder="Player name (optional)" maxLength={40} style={{ maxWidth: 260 }} autoComplete="off" spellCheck={false}
      value={name} onChange={e => setName(e.target.value)} onKeyDown={e => { if (e.key === "Enter") go(); }} />
      <button className="btn primary" disabled={busy} onClick={go}>Find out why</button></div>
    {found && <div style={{ marginTop: 10 }}>{found.map((f, i) => <Check key={i} state={f.state}><b>{f.title}</b><div className="small muted" style={{ whiteSpace: "pre-wrap" }}><Blur text={f.text} /></div></Check>)}</div>}
  </div>);
}

/* ---------------- automatic port forwarding (UPnP) */
function PortForward({ onChange }) {
  const [d, setD] = useState(null), [err, setErr] = useState(""), [busy, setBusy] = useState("");
  const load = async check => {
    try { setD(await L.api("/api/upnp" + (check ? "?check=1" : ""))); setErr(""); } catch (e) { setErr(e.message); }
    setBusy("");
  };
  useEffect(() => { load(false); }, []);
  // the router's own internet address says port forwarding can't (or may not) work: the Network check has the words
  const [natTip, setNatTip] = useState("");
  const natBad = !!(d && !d.relay && ["cgnat", "double", "mismatch"].includes(d.nat));
  useEffect(() => { if (natBad) cachedApi("/api/network").then(n => setNatTip(n.nat_tip || ""), () => {}); }, [natBad]);
  if (err && !d) return <Oops err={err} retry={() => load(false)} title="Automatic port forwarding couldn't load" style={{ marginTop: 16 }} />;
  if (!d) return <SkelCard lines={2} style={{ marginTop: 16 }} />;
  const ports = [...new Set(d.ports.map(x => x.port))].join(", ");
  const relayTxt = d.tunnel ? "Players join through the tunnel (Join without port forwarding), so nothing has to be opened on your router."
    : "\"Hide my IP\" is on: players join through the relay, so nothing has to be opened on your router.";
  const natLine = natBad && (natTip || tunnelRole()) && <div className="banner warn" style={{ margin: "10px 0 0" }}><span className="small">{natTip && <Blur text={natTip} />}{natTip ? " " : ""}
    {tunnelRole() && <button className="btn sm" onClick={toTunnel}>Use a tunnel instead</button>}</span></div>;
  const send = async (body, key) => {
    setBusy(key);
    try { const r = await L.api("/api/upnp", { json: body }); L.toast(r.note, 8000); } catch (e) { L.toast(e.message, 8000); }
    load(false); if ("on" in body) onChange();
  };
  if (d.mac) {
    const ip = d.mac_ip ? <Ip>{d.mac_ip}</Ip> : "your Mac";
    const badge = d.relay ? <span className="badge">Not needed</span> : !d.on ? <span className="badge">Off</span> : d.mac_upnp === "ok" ? <span className="badge good">{`Port ${ports} open`}</span> : <span className="badge warn">Problem</span>;
    return (<div className="card" style={{ marginTop: 16 }}>
      <div className="row"><b>Automatic port forwarding</b><span className="spacer" />{badge}</div>
      <p className="small muted" style={{ margin: "8px 0 0" }}>{d.relay ? relayTxt
        : d.on ? (d.mac_upnp === "ok"
          ? <>{`Your Mac asks the router to keep port ${ports} (TCP + UDP) open to `}{ip}{d.mac_upnp_at ? ` while the Mac is on, and checks it every 20 minutes (last time ${L.fmtTime(d.mac_upnp_at)}).` : " while the Mac is on, and checks it every 20 minutes."}</>
          : <>{d.state && d.state.error ? `Your Mac asked the router to open port ${ports} but it said no (${d.state.error}). Forward port ${ports} TCP + UDP to ` : `Your Mac asked the router to open port ${ports} but it said no. Forward port ${ports} TCP + UDP to `}{ip}{" by hand in your router's settings page, or turn on Settings → Hide my IP."}</>)
        : <>{`Forward port ${ports} TCP + UDP to `}{ip}{" in your router's settings page (search \""}<i>your router model</i>{" port forwarding\"). Or run the Mac installer again and pick "}<b>Do it for me</b>{" to have the Mac open it."}</>}</p>
    </div>);
  }
  const s = d.state || {}, rows = s.ports || [];
  const needed = d.mode === "needed", sleeping = d.on && needed && !d.is_open && !s.error;
  const allOk = d.on && rows.length && rows.every(r => r.ok) && !s.error;
  const badge = d.relay ? <span className="badge">Not needed</span> : sleeping ? <span className="badge">Closed - opens when needed</span>
    : allOk ? <span className="badge good">{`Port ${ports} open`}</span> : d.on ? <span className="badge warn">Problem</span> : <span className="badge">Off</span>;
  const left = d.open_until - Date.now() / 1000;
  const modeTxt = !d.on || d.relay ? "" : needed
    ? (d.is_open ? (d.players ? `Open - ${d.players} playing. Closes ${Math.round(d.idle / 60)} minutes after the last player leaves.` : left > 0 ? `Open for about ${L.fmtDur(left)} more (or as long as someone is playing).` : "Closing…")
      : "Closed right now, so nobody can reach your server from outside. Copying an invite or /join in Discord opens it.")
    : "Open all the time.";
  const B = ({ k, cls = "btn sm", body, label, wait }) => <button className={cls} disabled={busy === k} onClick={() => send(body, k)}>{busy === k && wait ? wait : label}</button>;
  return (<div className="card" style={{ marginTop: 16 }}>
    <div className="row"><h2 style={{ margin: 0 }}>Automatic port forwarding {badge}</h2><span className="spacer" />
      {d.relay ? null : d.on ? <><button className="btn sm" disabled={busy === "check"} onClick={() => { setBusy("check"); load(true); }}>Check again</button>
        <B k="off" body={{ on: false }} label="Turn off" wait="Closing…" /></>
        : <B k="on" cls="btn primary" body={{ on: true }} label={`Open port ${ports} automatically`} wait="Asking your router…" />}</div>
    <p className="small muted" style={{ margin: "8px 0 0" }}>{d.relay ? relayTxt
      : `Friends outside your home can only join when your router forwards port ${ports} (TCP + UDP) to this computer. Most routers let the dashboard do that itself (UPnP) - one click, no router settings page. It's checked every 20 minutes and put back after a router restart.`}</p>
    {tunnelRole() && !d.relay && !natLine && <div className="row small" style={{ marginTop: 6, flexWrap: "wrap", gap: 6 }}><span>Can't open a port? A tunnel is the other way in.</span>
      <button className="btn sm" onClick={toTunnel}>Compare</button></div>}
    {d.on && !d.relay && <>
      <div className="row" style={{ marginTop: 10, flexWrap: "wrap", gap: 6 }}><span className="small"><b>When:</b></span>
        <B k="always" cls={"btn sm" + (needed ? "" : " on")} body={{ mode: "always" }} label="Always open" />
        <B k="needed" cls={"btn sm" + (needed ? " on" : "")} body={{ mode: "needed" }} label="Only when needed" />
        {needed && (d.is_open ? <B k="close" body={{ close_now: true }} label="Close now" /> : <B k="open" body={{ open_for: 3600 }} label="Open for 1 hour" />)}</div>
      <p className="small muted" style={{ margin: "6px 0 0" }}>{modeTxt}{needed ? " Your router can't tell the dashboard that someone is knocking on a closed port, so the port opens when you invite people, press Open, or a friend types /join in your Discord (when the Discord bot is set up), and stays open while anyone plays. Strangers from the public server list can't join while it's closed." : ""}</p>
    </>}
    {s.router && <p className="small" style={{ margin: "6px 0 0" }}>Router: <b>{s.router}</b>{s.external_ip && <>{" · internet address "}<Ip>{s.external_ip}</Ip></>}{s.local_ip && <>{" · this computer "}<Ip>{s.local_ip}</Ip></>}</p>}
    {rows.length > 0 && <div style={{ marginTop: 6 }}>{rows.map((r, i) => <Check key={i} state={r.ok ? "ok" : "bad"}><b>{`${r.port} ${r.proto}`}</b> <span className="small muted">{r.ok ? (r.lease ? "open (renewed every day)" : "open") : r.error}</span></Check>)}</div>}
    {s.error && <div className="banner warn" style={{ margin: "10px 0 0" }}><span className="small">{s.error}</span></div>}
    {natLine}
    {!d.relay && (s.error || rows.some(r => !r.ok)) && <p className="small muted" style={{ margin: "8px 0 0" }}>{`No luck? Forward port ${ports} TCP + UDP to `}{s.local_ip ? <Ip>{s.local_ip}</Ip> : "this computer"}{" by hand in your router's settings page (search \""}<i>your router model</i>{" port forwarding\"), or turn on Settings → Hide my IP to use a relay instead."}</p>}
  </div>);
}

/* ---------------- network check */
function NetworkCheck({ tick }) {
  const [d, setD] = useState(() => cacheGet("/api/network") ?? null), [err, setErr] = useState(""), [deep, setDeep] = useState(false);
  const load = async dp => {
    setDeep(!!dp);
    try { setD(await (dp ? L.api("/api/network?deep=1") : cachedApi("/api/network"))); setErr(""); } catch (e) { setErr(e.message); }
    setDeep(false);
  };
  useEffect(() => { load(false); }, [tick]);
  if (!d) return <div style={{ marginTop: 24 }}>{err ? <Oops err={err} retry={() => load(false)} /> : <><Skel w={180} h={20} /><Skel w="45%" style={{ margin: "10px 0 16px" }} /><div className="grid g3">{[0, 1, 2].map(i => <SkelCard key={i} lines={2} />)}</div></>}</div>;
  const Stat = ({ label, v, note, mono = true }) => <div className="card stat"><div className="label">{label}</div><div className={"value" + (mono ? " mono" : "")}>{v}</div><div className="note">{note}</div></div>;
  return (<div style={{ marginTop: 24 }}>
    <div className="row"><div><h2>Network check</h2><p className="sub">{`Finds out whether players can reach your server on port ${d.port}.`}</p></div><span className="spacer" />
      <button className="btn" onClick={() => load(false)}>Check again</button>
      <button className="btn primary" disabled={deep} onClick={() => load(true)}>{deep ? "Checking…" : "Check server list"}</button></div>
    <p className="small muted" style={{ margin: "0 0 12px" }}>"Check server list" downloads BeamMP's public list (a few MB) to see whether your server shows up - the most reliable test that internet players can find you.</p>
    <div className="grid g3" style={{ marginBottom: 16 }}>
      {d.lan_ip && <Stat label="Home network address" v={<Ip>{d.lan_ip + ":" + d.port}</Ip>} note="For friends on your Wi-Fi" />}
      {d.relay ? <Stat label="Internet address (relay)" v={<Ip>{d.relay}</Ip>} note="Your home address is hidden" />
        : <Stat label="Internet address" v={d.public_ip ? <Ip>{d.public_ip + ":" + d.port}</Ip> : d.ip_hidden ? "Hidden" : "unknown"}
          note={d.ip_hidden ? "Only accounts that may change the settings see it" : "For friends anywhere else"} />}
      <Stat label="Port" v={d.port} mono={false} note={d.relay ? "No router port forward needed" : L.state().SESSION.container ? "Ports are handled by your hosting panel or Docker." : "Forward TCP + UDP on your router"} />
    </div>
    <div className="card tight">{d.checks.map((c, i) => <Check key={i} state={c.state}><b>{c.name}</b><div className="small muted"><Blur text={c.detail} /></div></Check>)}</div>
    {d.tips.length > 0 && <div className="card" style={{ marginTop: 16 }}><h2>What to do</h2><ul>{d.tips.map((t, i) => <li key={i}><Blur text={t} /></li>)}</ul></div>}
  </div>);
}

/* ---------------- 1.27: send feedback (every role sees the Health page, so everyone can reach it) */
const FeedbackCard = () => <div className="card" id="feedback-card" data-place="Send feedback" style={{ marginTop: 16 }}>
  <h2>Send feedback</h2>
  <p className="small muted">Stuck, found a bug, or missing something? Tell us. You see everything before it leaves this computer.</p>
  <button type="button" className="btn primary" onClick={() => openFeedback({})}>Send feedback</button></div>;

export function Health({ reload }) {
  const [net, setNet] = useState(0);
  return (<>
    <div className="row"><div><h1>Health</h1><p className="sub">Is everything working? What's wrong, and what to do about it.</p></div></div>
    <HealthReport tick={reload} />
    <FeedbackCard />
    {L.state().SESSION.container ? <PanelPorts key={reload} /> : <PortForward key={reload} onChange={() => setNet(n => n + 1)} />}
    <Tunnel key={"t" + reload} />
    <JoinDoctor />
    <NetworkCheck tick={reload + ":" + net} />
    <Performance key={"p" + reload} />
  </>);
}
