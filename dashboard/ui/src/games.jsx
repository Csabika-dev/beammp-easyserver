// Games page: the live map, races, cops and robbers, speed traps, badges, seasons, the weekly
// recap and lap times. The games themselves run in the server plugin; this page sets their rules
// and shows the results.
import { useCallback, useEffect, useRef, useState } from "react";
import * as L from "./legacy.js";
import { useApi } from "./pages.jsx";
import { CardWait, Dialog, DialogButtons, Empty, Head, Oops, PageWait, SkelCard, Toggle, Warn, ask, askChoice, askText, chk, plural, revealIn, useLoad } from "./ui.jsx";
import { CarClasses, ClassName, LapTimes, ProfileHost, Who, chalTitle, LOOK_NAMES, lookName } from "./extras.jsx";
import { canModerate } from "./players.jsx";
import { BMP_COLORS } from "./config.jsx";

const S = () => L.state();
export function canEditGames() {
  const r = L.myRole();
  if (r && r.perms) return r.perms.includes("config");
  return ["owner", "admin"].includes((r ? r.role : S().SESSION.role) || "owner");
}
const fmtSecs = s => s >= 60 ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}` : `${s} s`;

// A number box that is out of range (1.26): say which box and what range, open what folds it away, and put the
// cursor in it. gap: 0 (off) is allowed too.
function badNumber(el, label, lo, hi, gap) {
  if (el) { revealIn(el); el.focus(); }
  L.toast(gap ? `${label}: pick 0 or a number from ${lo} to ${hi}.` : `${label}: pick a number from ${lo} to ${hi}.`, 8000, "error");
}
// A whole number from lo to hi (gap: or 0), as typed in a box
const inRange = (t, lo, hi, gap) => { t = String(t).trim(); const n = Number(t); return /^\d{1,7}$/.test(t) && n <= hi && (n >= lo || (!!gap && n === 0)); };

// "This can't be undone" questions (1.26): a red OK button and the focus on Cancel
const askDanger = (title, text, ok) => ask({ title, text, ok, danger: true });

// A card further down the page (1.26): it loads only when it comes near the screen, so opening Games doesn't ask
// the server for every card at once, and the page doesn't jump while the top is read. A grey card of about the
// right height keeps its place until then. Once drawn it stays.
// places: the English card names quick search looks for (data-place), so it can find a card that isn't drawn yet.
// When quick search went to one of these names, the place is found again once the card has loaded (and its folded
// part, like "Titles and name colours", is opened), as it is for a card that was drawn already.
function Later({ h = 220, places = [], children }) {
  const [near, setNear] = useState(() => typeof IntersectionObserver !== "function");
  const box = useRef(null), sought = useRef("");
  useEffect(() => {
    if (near || !box.current) return;
    const io = new IntersectionObserver(es => {
      if (!es.some(e => e.isIntersecting)) return;
      const hit = box.current && box.current.querySelector("[data-place].found");
      sought.current = hit ? hit.dataset.place : "";
      setNear(true); io.disconnect();
    }, { rootMargin: "600px 0px" });
    io.observe(box.current);
    return () => io.disconnect();
  }, [near]);
  useEffect(() => {
    const want = sought.current;
    if (!near || !want) return;
    sought.current = "";
    const names = [want.toLowerCase(), (L.tr ? L.tr(want) : want).toLowerCase()];
    let tries = 0, timer;
    const find = () => {
      const el = [...document.querySelectorAll("main h2, main h3, main summary")].find(e => names.some(n => e.textContent.trim().toLowerCase().startsWith(n)));
      if (!el) { if (++tries < 30) timer = setTimeout(find, 150); return; }
      revealIn(el);
      const card = el.closest(".card") || el;
      card.scrollIntoView({ block: "center" });
      card.classList.add("found"); setTimeout(() => card.classList.remove("found"), 1800);
    };
    timer = setTimeout(find, 0);
    return () => clearTimeout(timer);
  }, [near]);
  return near ? children : <div ref={box}>{places.map(p => <span key={p} data-place={p} />)}<SkelCard lines={3} style={{ minHeight: h }} /></div>;
}

/* ================================================================== live map */
const ROLE = {
  cop: { label: "Cop", color: "var(--accent)" },
  robber: { label: "Robber", color: "var(--critical)" },
  race: { label: "Racing", color: "var(--good)" },
  out: { label: "Busted", color: "var(--muted)" },
  "": { label: "Driving", color: "var(--text-2)" },
};
const STEPS = [25, 50, 100, 250, 500, 1000, 2500, 5000];

function Marker({ c, u, x, y }) {
  const col = ROLE[c.role] ? ROLE[c.role].color : ROLE[""].color, r = 6 * u;
  // shape as well as colour: square = cop, triangle = robber, circle = everyone else
  if (c.role === "cop") return <rect x={x - r} y={y - r} width={2 * r} height={2 * r} rx={1.5 * u} fill={col} stroke="var(--surface)" strokeWidth={2 * u} />;
  if (c.role === "robber") return <path d={`M${x} ${y - r * 1.25}L${x + r * 1.15} ${y + r * 0.9}L${x - r * 1.15} ${y + r * 0.9}Z`} fill={col} stroke="var(--surface)" strokeWidth={2 * u} />;
  return <circle cx={x} cy={y} r={r} fill={col} stroke="var(--surface)" strokeWidth={2 * u} />;
}

// a delivery place: a map pin with its point at (x, y)
const PlacePin = ({ u, x, y }) => <path d={`M${x} ${y}l${-4.5 * u} ${-7 * u}a${5.4 * u} ${5.4 * u} 0 1 1 ${9 * u} 0z`} fill="var(--serious)" stroke="var(--surface)" strokeWidth={1.5 * u} />;

function LiveMap() {
  const [d, setD] = useState(null), [err, setErr] = useState(""), [hover, setHover] = useState(null), [fitKey, setFit] = useState(0);
  const trails = useRef(new Map()), ro = useRef(null), [aspect, setAspect] = useState(1.6);
  // the drawing has the same shape as its box, so the grid fills it on any screen
  const box = useCallback(el => {
    if (ro.current) { ro.current.disconnect(); ro.current = null; }
    if (!el) return;
    const measure = () => { const a = el.clientWidth / Math.max(1, el.clientHeight); if (a > 0.3 && a < 4) setAspect(x => Math.abs(x - a) > 0.02 ? a : x); };
    measure();
    ro.current = new ResizeObserver(measure); ro.current.observe(el);
  }, []);
  // 1.26: asks every 2 seconds (the plugin writes the positions every 3), only while the map is on the screen and the
  // tab is shown, and draws again only when something changed
  const seen = useRef(true), lastJ = useRef(""), kick = useRef(null), io = useRef(null);
  const wrap = useCallback(el => {
    if (io.current) { io.current.disconnect(); io.current = null; }
    if (!el || typeof IntersectionObserver !== "function") return;
    io.current = new IntersectionObserver(es => { const was = seen.current; seen.current = es.some(e => e.isIntersecting); if (!was && seen.current && kick.current) kick.current(); });
    io.current.observe(el);
  }, []);
  useEffect(() => {
    let stop = false, timer, busy = false;
    const poll = async () => {
      clearTimeout(timer);
      if (busy || stop) return;                 // the one that is asking now sets the next turn
      busy = true;
      if (!document.hidden && seen.current) {
        try {
          const r = await L.api("/api/livemap");
          const j = JSON.stringify(r);
          if (!stop && j !== lastJ.current) {
            lastJ.current = j;
            for (const c of r.cars) {
              const tr = trails.current.get(c.n) || [];
              const last = tr[tr.length - 1];
              if (!last || Math.hypot(last[0] - c.x, last[1] - c.y) > 400) tr.length = 0;    // a reset or teleport: start the trail again
              tr.push([c.x, c.y]);
              if (tr.length > 24) tr.shift();
              trails.current.set(c.n, tr);
            }
            for (const k of [...trails.current.keys()]) if (!r.cars.some(c => c.n === k)) trails.current.delete(k);
            setD(r);
          }
          if (!stop) setErr("");
        } catch (e) { if (!stop) setErr(e.message); }
      }
      busy = false;
      if (!stop) timer = setTimeout(poll, 2000);
    };
    kick.current = () => { if (!stop) poll(); };
    poll();
    const shown = () => { if (!document.hidden && !stop) poll(); };
    document.addEventListener("visibilitychange", shown);
    return () => { stop = true; clearTimeout(timer); kick.current = null; document.removeEventListener("visibilitychange", shown); };
  }, []);
  // The view only grows (so it doesn't jump about as cars move) until "Fit" is pressed.
  const view = useRef(null);
  useEffect(() => { view.current = null; }, [fitKey]);
  if (!d) return <div ref={wrap}><CardWait err={err} retry={() => kick.current && kick.current()} lines={6} /></div>;
  const pts = [];
  d.tracks.forEach(t => t.pts.forEach(p => pts.push(p)));
  d.traps.forEach(t => pts.push([t.x, t.y]));
  const places = d.places || [];
  places.forEach(p => pts.push([p.x, p.y]));
  d.cars.forEach(c => pts.push([c.x, c.y]));
  let v = view.current;
  if (pts.length) {
    let [x0, x1, y0, y1] = [Infinity, -Infinity, Infinity, -Infinity];
    pts.forEach(([x, y]) => { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); });
    if (v) { x0 = Math.min(x0, v.x0); x1 = Math.max(x1, v.x1); y0 = Math.min(y0, v.y0); y1 = Math.max(y1, v.y1); }
    const w = Math.max(200 * aspect, x1 - x0, (y1 - y0) * aspect) * 1.15, h = w / aspect, cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
    v = { x0: cx - w / 2, x1: cx + w / 2, y0: cy - h / 2, y1: cy + h / 2 };
    view.current = { x0, x1, y0, y1 };
  }
  const empty = !d.cars.length;
  const g = d.game || {};
  const status = g.cnr ? (g.cnr.state === "join" ? "Cops and robbers is starting" : `Cops and robbers · ${fmtSecs(g.cnr.left)} left`)
    : g.race ? `Race on ${g.race.track} · ${g.race.state === "on" ? "racing" : "about to start"}` : null;
  return (<div className="card livemap" ref={wrap}>
    <div className="row"><h2 style={{ margin: 0 }}>Live map</h2>
      {status && <span className="pill good"><span className="dot" />{status}</span>}
      {err && <span className="pill warn" role="status" title={err}><span className="dot" />{"Not updating - trying again"}</span>}
      <span className="spacer" />
      <span className="small muted">{d.cars.length === 1 ? "1 car" : `${d.cars.length} cars`}</span>
      {pts.length > 0 && <button className="btn sm ghost" onClick={() => setFit(x => x + 1)} title="Zoom to what's on the map now">Fit</button>}</div>
    <p className="small muted" style={{ margin: "4px 0 10px" }}>{"Where everyone is right now, with your tracks and speed traps. North is up. It updates every 2 seconds while you look at it. Tap or click a car to see its speed."}</p>
    {!v ? <Empty title={d.running ? "Nobody is driving right now" : "The server is stopped"}>{d.running ? "Cars show up here as soon as someone spawns one. Tracks and speed traps you make in the game show up too." : "Start the server to see the cars."}</Empty> : (() => {
      const W = v.x1 - v.x0, H = v.y1 - v.y0, u = W / 800;
      const X = x => x - v.x0, Y = y => v.y1 - y;                 // north up
      // a label in the right part of the map is written to the left of its point, so the edge doesn't cut it (1.21.1)
      const side = (x, gap) => X(x) > W * 0.6 ? { x: X(x) - gap, textAnchor: "end" } : { x: X(x) + gap };
      const step = STEPS.find(s => W / s <= 10) || 10000;
      const lines = [];
      for (let gx = Math.ceil(v.x0 / step) * step; gx <= v.x1; gx += step) lines.push(<line key={"x" + gx} x1={X(gx)} x2={X(gx)} y1={0} y2={H} />);
      for (let gy = Math.ceil(v.y0 / step) * step; gy <= v.y1; gy += step) lines.push(<line key={"y" + gy} y1={Y(gy)} y2={Y(gy)} x1={0} x2={W} />);
      return <div className="mapbox" ref={box}>
        <svg className="mapsvg" viewBox={`0 0 ${W} ${H}`} role="group" aria-label={`Live map: ${d.cars.map(c => c.n).join(", ") || "no cars"}`} onMouseLeave={() => setHover(null)}>
          <g className="grid" strokeWidth={u}>{lines}</g>
          {d.tracks.map(t => <g key={t.name}>
            <polyline points={(t.kind === "loop" ? [...t.pts, t.pts[0]] : t.pts).map(p => `${X(p[0])},${Y(p[1])}`).join(" ")} fill="none" className="trk" strokeWidth={4 * u} strokeLinejoin="round" />
            <circle cx={X(t.pts[0][0])} cy={Y(t.pts[0][1])} r={5 * u} className="trkstart" strokeWidth={2 * u} />
            <text {...side(t.pts[0][0], 8 * u)} y={Y(t.pts[0][1]) - 8 * u} fontSize={11 * u} className="maplabel">{t.name}</text></g>)}
          {d.traps.map(t => <g key={t.name}>
            <rect x={X(t.x) - 4 * u} y={Y(t.y) - 4 * u} width={8 * u} height={8 * u} transform={`rotate(45 ${X(t.x)} ${Y(t.y)})`} className="trap" />
            <text {...side(t.x, 8 * u)} y={Y(t.y) + 4 * u} fontSize={10 * u} className="maplabel muted">{"📸 " + t.name}</text></g>)}
          {places.map((p, i) => <g key={"p" + i}>
            <PlacePin u={u} x={X(p.x)} y={Y(p.y)} />
            <text {...side(p.x, 8 * u)} y={Y(p.y) - 6 * u} fontSize={10 * u} className="maplabel muted">{p.name}</text></g>)}
          {[...trails.current.entries()].map(([n, tr]) => tr.length > 1 && <polyline key={"t" + n} points={tr.map(p => `${X(p[0])},${Y(p[1])}`).join(" ")}
            fill="none" stroke={(ROLE[(d.cars.find(c => c.n === n) || {}).role] || ROLE[""]).color} strokeOpacity=".35" strokeWidth={2.5 * u} strokeLinecap="round" />)}
          {d.cars.map(c => <g key={c.n} onMouseEnter={() => setHover(c)} onFocus={() => setHover(c)} onClick={() => setHover(c)} tabIndex={0} className="carpin"
            role="button" aria-label={`${c.n} · ${c.v} km/h${c.car ? " · " + c.car : ""}`}>
            <circle cx={X(c.x)} cy={Y(c.y)} r={14 * u} fill="transparent" />
            <Marker c={c} u={u} x={X(c.x)} y={Y(c.y)} />
            <text x={X(c.x) + 10 * u} y={Y(c.y) + 4 * u} fontSize={12 * u} className="maplabel">{c.n}</text></g>)}
        </svg>
        <div className="mapscale small muted"><span style={{ width: `${(step / W) * 100}%` }} />{step >= 1000 ? `${step / 1000} km` : `${step} m`}</div>
        {hover && <div className="maptip small"><b>{hover.n}</b>{` · ${hover.v} km/h${hover.car ? " · " + hover.car : ""}${hover.role ? " · " + ROLE[hover.role].label : ""}`}</div>}
      </div>;
    })()}
    {(!empty || places.length > 0) && <div className="row small muted maplegend">{!empty && ["cop", "robber", "out", "race", ""].filter(r => r === "" || d.cars.some(c => c.role === r)).map(r =>
      <span key={r} className="row" style={{ gap: 5 }}><svg width="14" height="14" viewBox="-8 -8 16 16" aria-hidden="true"><Marker c={{ role: r }} u={1} x={0} y={0} /></svg>{ROLE[r].label}</span>)}
      {places.length > 0 && <span className="row" style={{ gap: 5 }}><svg width="14" height="14" viewBox="-8 -11 16 16" aria-hidden="true"><PlacePin u={1} x={0} y={0} /></svg>{"Delivery place"}</span>}</div>}
    {!d.plugin && <p className="small" style={{ color: "var(--warn-ink)" }}>The EasyServer plugin isn't on this server yet - run the installer again.</p>}
  </div>);
}

/* ================================================================== rules */
function Rules({ d, again }) {
  const sel = id => document.getElementById(id).value;
  const [busy, setBusy] = useState(false);
  const save = async () => {
    const body = { race: chk("g_race"), cnr: chk("g_cnr"), traps: chk("g_traps"), badges: chk("g_badges"), seasons: chk("g_seasons"), drift: chk("g_drift"),
      race_who: sel("g_rwho"), cnr_who: sel("g_cwho"), cnr_minutes: Number(sel("g_min")), cnr_catch: Number(sel("g_catch")),
      cnr_hold: Number(sel("g_hold")), cnr_busted: sel("g_busted"),
      tag: chk("g_tag"), derby: chk("g_derby"), koth: chk("g_koth"), hide: chk("g_hide"), party_who: sel("g_pwho"), party_minutes: Number(sel("g_pmin")) };
    if (body.seasons && !d.seasons && !(await ask({ title: "Turn seasons on?", text: "With seasons on, lap times, speed trap records and win counts start from zero on the 1st of every month. The winners are kept and get a badge.", ok: "Turn seasons on" }))) return;
    setBusy(true);
    try { const r = await L.api("/api/games", { json: body }); L.toast(r.note, 6000); again(); } catch (e) { L.toast(e.message, 6000); } finally { setBusy(false); }
  };
  const Who = ({ id, v, label }) => <select id={id} defaultValue={v} aria-label={label} style={{ width: "auto" }}><option value="everyone">Anyone can start one</option><option value="admins">Only admins can start one</option></select>;
  return (<div className="card" id="games-rules">
    <h2>{"Game rules"}</h2>
    <p className="small muted">{"Players start these games themselves with chat commands. Admins are the ones under Config → Moderation & anti-bot."}{" "}
      {"Credits, challenges, the track of the week, delivery jobs, bounties and roleplay have their own switch in their own card further down."}</p>
    <div className="grid g2" style={{ gap: 4 }}>
      <div><Toggle id="g_race" on={d.race} title="Races">{"/race and a track name starts one. Everyone types /race join, then a countdown starts."}</Toggle>
        <div style={{ margin: "0 0 8px 46px" }}><Who id="g_rwho" v={d.race_who} label="Who can start a race" /></div></div>
      <div><Toggle id="g_cnr" on={d.cnr} title="Cops and robbers">{"/cnr start - cops chase robbers until the time runs out"}</Toggle>
        <div style={{ margin: "0 0 8px 46px" }}><Who id="g_cwho" v={d.cnr_who} label="Who can start cops and robbers" /></div></div>
      <Toggle id="g_traps" on={d.traps} title="Speed traps">{"Admins put one up with /trap new; everyone sees the fastest with /trap"}</Toggle>
      <Toggle id="g_badges" on={d.badges} title="Badges">{"Earned for laps, wins, busts, distance and more - announced in the chat"}</Toggle>
      <Toggle id="g_seasons" on={d.seasons} title="Monthly seasons">{"Times and win counts start again every month; the winners are kept"}</Toggle>
      <Toggle id="g_drift" on={d.drift} title="Drift scoring">{"Points for sliding sideways, shown on screen, with a leaderboard for each map"}</Toggle>
    </div>
    <h3 className="ph">{"Party games"}</h3>
    <div className="grid g2" style={{ gap: 4 }}>
      <Toggle id="g_tag" on={d.tag} title="Infection">{"/tag start - one player is IT and drives into the others to make them IT too"}</Toggle>
      <Toggle id="g_derby" on={d.derby} title="Demolition derby">{"/derby start - a car that stays put, resets or leaves is out; the last one going wins"}</Toggle>
      <Toggle id="g_koth" on={d.koth} title="King of the hill">{"/koth start - every second you're alone on the hill scores a point"}</Toggle>
      <Toggle id="g_hide" on={d.hide} title="Hide and seek">{"/hide start - seekers wait a minute, then find the hiders"}</Toggle>
    </div>
    <div className="row" style={{ gap: 8, margin: "4px 0 8px", flexWrap: "wrap" }}>
      <Who id="g_pwho" v={d.party_who} label="Who can start a party game" />
      <label className="small" htmlFor="g_pmin">{"A game lasts"}</label>
      <select id="g_pmin" defaultValue={d.party_minutes} style={{ width: "auto" }}>{d.party_minutes_list.map(m => <option key={m} value={m}>{`${m} minutes`}</option>)}</select>
      <span className="small muted">{"unless the player types another number, like /derby start 10"}</span>
    </div>
    <details className="small" style={{ margin: "8px 0 4px" }}><summary>{"Cops and robbers rules"}</summary>
      <div className="grid g2" style={{ gap: 10, marginTop: 10 }}>
        <label className="small">How long a game lasts (unless /cnr start 15 says otherwise)
          <select id="g_min" defaultValue={d.cnr_minutes}>{d.minutes.map(m => <option key={m} value={m}>{`${m} minutes`}</option>)}</select></label>
        <label className="small">How close a cop has to be
          <select id="g_catch" defaultValue={d.cnr_catch}>{d.catches.map(m => <option key={m} value={m}>{`${m} m`}</option>)}</select></label>
        <label className="small">How long the robber has to be stopped
          <select id="g_hold" defaultValue={d.cnr_hold}>{d.holds.map(m => <option key={m} value={m}>{`${m} seconds`}</option>)}</select></label>
        <label className="small">A busted robber
          <select id="g_busted" defaultValue={d.cnr_busted}><option value="out">is out of the game</option><option value="cop">becomes a cop</option></select></label>
      </div>
      <p className="muted" style={{ margin: "8px 0 0" }}>{"About one player in three is a cop. Robbers get a 30-second head start. A robber is busted when a cop stays this close while the robber is going under 20 km/h. Cops get a hint every 30 seconds where the nearest robber is; robbers are warned when a cop gets close. Nobody in a game can teleport."}</p>
    </details>
    <div className="row" style={{ marginTop: 8 }}><span className="spacer" /><button className="btn primary sm" disabled={busy} onClick={save}>Save</button></div>
  </div>);
}

// The On/Off pill of a game that is switched on in Game rules (1.26): for those who can change it, a button that goes
// to its switch there, so a click on "Off" does something
function GamePill({ on, text, sw }) {
  const t = text || (on ? "On" : "Off");
  if (!sw || !canEditGames()) return <span className={"pill " + (on ? "good" : "")}><span className="dot" />{t}</span>;
  const go = () => {
    const el = document.getElementById(sw);
    if (!el) return;
    revealIn(el);
    el.scrollIntoView({ block: "center", behavior: "smooth" });
    el.focus({ preventScroll: true });
  };
  return <button type="button" className={"pill " + (on ? "good" : "")} style={{ cursor: "pointer", fontFamily: "inherit" }}
    title="Switch it on or off under Game rules" onClick={go}><span className="dot" />{t}</button>;
}

/* ================================================================== results */
const Board = ({ title, rows, unit, empty }) => <div className="card tight">
  <table><thead><tr><th colSpan={2}>{title}</th><th className="num">{unit}</th></tr></thead><tbody>
    {rows.length ? rows.map((r, i) => <tr key={r.name}><td className="num muted" style={{ width: 34 }}>{i + 1}</td><td><Who name={r.name} /></td><td className="num">{r.n}</td></tr>)
      : <tr><td colSpan={3} className="muted small">{empty}</td></tr>}</tbody></table></div>;

function Races({ d }) {
  return (<div className="card">
    <div className="row"><h2 style={{ margin: 0 }}>Races</h2><span className="spacer" /><GamePill on={d.race} sw="g_race" /></div>
    <details className="small" style={{ margin: "4px 0 10px" }}><summary>{"How it works"}</summary><p className="muted" style={{ margin: "6px 0 0" }}>{"Start one in the game with /race and a track name, like /race Canyon run 3 for three laps. Everyone types /race join within 30 seconds, then a 5-second countdown. Positions come from each car's own clock, so lag doesn't change the result."}</p></details>
    <div className="grid g2" style={{ gap: 12, alignItems: "start" }}>
      <div>{d.races.length ? d.races.slice(0, 6).map((r, i) => <div className="card tight laptrack" key={i} style={{ marginBottom: 10 }}>
        <div className="row" style={{ padding: "10px 14px 4px" }}><div><b>{r.track}</b><div className="small muted">{`${r.laps === 1 ? "1 lap" : r.laps + " laps"} · ${L.ago(r.t)}${r.by ? " · started by " + r.by : ""}`}</div></div>
          <span className="spacer" />{r.card && <ShareBtn card={r.card} server={d.server_name} />}</div>
        <table><tbody>{r.results.map((x, j) => <tr key={x.name}><td className="num muted" style={{ width: 34 }}>{j + 1}</td><td><Who name={x.name} /></td>
          <td className="num mono">{j ? x.gap : x.time}</td></tr>)}
          {r.dnf.length > 0 && <tr><td /><td colSpan={2} className="small muted">{"Didn't finish: " + r.dnf.join(", ")}</td></tr>}</tbody></table></div>)
        : <Empty title="No races yet">{d.race ? "Make a track with /track new first, then start a race with /race." : "Turn races on under Game rules."}</Empty>}</div>
      <Board title="Race wins this season" rows={d.wins} unit="Wins" empty="Wins against at least one other driver count here." />
    </div>
  </div>);
}

// The games that can give championship points (the plugin's champ_games), and how each is called here
const CHAMP_GAMES = [["race", "Races"], ["derby", "Demolition derby"], ["koth", "King of the hill"]];
const CHAMP_GAME_LABEL = Object.fromEntries(CHAMP_GAMES);
const roundsText = n => `${n === 1 ? "1 round" : `${n} rounds`}`;

// The form that starts a championship: a league (as before 1.19) or a tournament with a sign-up
function ChampStart({ d, act, cancel }) {
  const [f, setF] = useState({ name: "", format: "league", total: 5, games: ["race"], count: "all", min: 3, guests: false });
  const set = (k, v) => setF(x => ({ ...x, [k]: v }));
  const flip = (g, on) => set("games", CHAMP_GAMES.map(x => x[0]).filter(x => x === g ? on : f.games.includes(x)));
  const begin = async () => {
    const name = f.name.trim();
    if (!name) { L.toast("Give the championship a name", 5000); return; }
    if (!f.games.length) { L.toast("Pick at least one game", 5000); return; }
    if (d.champ && d.champ_rounds > 0 && !(await askDanger(`Start ${name}?`, `${d.champ_name || "The current one"} ends now and its leader is kept as the winner.`, "Create championship"))) return;
    // no round yet, but players signed up or were added: starting another one drops that list
    if (d.champ && !d.champ_rounds && d.champ_table.length > 0 && !(await askDanger(`Start ${name}?`, `${d.champ_name || "The current one"} ends now and the players on its list are removed.`, "Create championship"))) return;
    const body = { action: "champ_new", name, format: f.format, games: f.games, min: f.min, count: f.count, guests: f.guests };
    if (f.format === "cup") body.total = f.total;
    act(body);
  };
  const range = (a, b) => Array.from({ length: b - a + 1 }, (_, i) => a + i);
  return (<div className="card tight" style={{ padding: 14, marginTop: 10 }}>
    <div className="grid g2" style={{ gap: 10 }}>
      <input type="text" id="ch_name" placeholder="Name, like Winter Cup" maxLength={60} autoFocus value={f.name} style={{ gridColumn: "1 / -1" }}
        onChange={e => set("name", e.target.value)} onKeyDown={e => e.key === "Enter" && begin()} />
      <label className="small">{"Type"}
        <select id="ch_type" value={f.format} onChange={e => set("format", e.target.value)}>
          <option value="league">{"League - everyone can score, runs until you end it"}</option>
          <option value="cup">{"Tournament - players sign up, fixed number of rounds"}</option></select></label>
      {f.format === "cup" && <label className="small">{"Number of rounds"}
        <select id="ch_total" value={f.total} onChange={e => set("total", Number(e.target.value))}>{range(2, 20).map(n => <option key={n} value={n}>{n}</option>)}</select></label>}
      <label className="small">{"Who can make a round count"}
        <select id="ch_count" value={f.count} onChange={e => set("count", e.target.value)}>
          <option value="all">{"Every game"}</option><option value="admins">{"Only games started by an admin"}</option></select></label>
      <label className="small">{"Players needed for a round to count"}
        <select id="ch_min" value={f.min} onChange={e => set("min", Number(e.target.value))}>{range(2, 8).map(n => <option key={n} value={n}>{n}</option>)}</select></label>
    </div>
    <div className="small" style={{ margin: "10px 0 4px" }}>{"Which games give points"}</div>
    <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>{CHAMP_GAMES.map(([g, label]) => <label key={g} className="badge" style={{ cursor: "pointer" }}>
      <input type="checkbox" id={"ch_g_" + g} checked={f.games.includes(g)} onChange={e => flip(g, e.target.checked)} /> {label}</label>)}</div>
    <label className="small row" style={{ gap: 6, marginTop: 10, cursor: "pointer" }}>
      <input type="checkbox" id="ch_guests" checked={f.guests} onChange={e => set("guests", e.target.checked)} />{"Guests can score"}</label>
    <div className="row" style={{ gap: 8, marginTop: 10 }}><span className="spacer" />
      <button className="btn sm ghost" onClick={cancel}>Cancel</button><button className="btn primary sm" onClick={begin}>{"Create championship"}</button></div>
  </div>);
}

function Championship({ d, canEdit, again }) {
  const [start, setStart] = useState(false), [manage, setManage] = useState(false), [gone, setGone] = useState([]);
  const act = async body => { try { const r = await L.api("/api/games", { json: body }); L.toast(r.note, 6000); setStart(false); again(); } catch (e) { L.toast(e.message, 6000); } };
  const points = async e => { try { const r = await L.api("/api/games", { json: { champ_points: e.target.value } }); L.toast(r.note, 6000); again(); } catch (x) { L.toast(x.message, 6000); } };
  const scale = d.champ_scales[d.champ_points] || [];
  const cup = d.champ_format === "cup", signup = cup && d.champ_state === "signup";
  const ending = d.champ && !d.champ_done && d.champ_finish > 0;
  const live = d.champ && !d.champ_done;                     // standings the owner can still change
  const pill = !d.champ ? "Off" : d.champ_done ? "Final standings" : signup ? "Sign-up open"
    : cup && d.champ_total > 0 ? `Round ${Math.min(d.champ_rounds + 1, d.champ_total)} of ${d.champ_total}` : roundsText(d.champ_rounds);
  // a removed player is hidden at once; the name is forgotten once the standings no longer have it
  useEffect(() => { setGone(x => x.filter(n => d.champ_table.some(r => r.name === n))); }, [d.champ_table]);
  const rows = d.champ_table.filter(r => !gone.includes(r.name));
  const add = async () => {
    const n = await askText({ title: "Which player should be added?", label: "Player name", hint: "As it is written in BeamMP, like Alice_42.", maxLength: 64, ok: "Add" });
    if (n) act({ action: "champ_add", name: n });
  };
  const fix = async r => {
    const v = await askText({ title: `New points for ${r.name}`, label: "Points", type: "number", min: 0, max: 9999, value: String(r.points), ok: "Correct points" });
    if (v !== null) act({ action: "champ_fix", name: r.name, points: Number(v) });
  };
  const remove = r => {
    setGone(x => [...x, r.name]);
    const back = () => setGone(x => x.filter(n => n !== r.name));
    L.undoable(`${r.name} removed.`, "/api/games", { action: "champ_remove", name: r.name },
      { onUndo: back, after: res => { if (res && res.note) L.toast(res.note, 4000); again(); } });
  };
  const forget = async h => { if (await askDanger("Delete this championship from the list?", "This can't be undone.", "Delete")) act({ action: "champ_delete", id: h.id }); };
  const end = async () => { if (await askDanger(`End ${d.champ_name || "the championship"}?`, "Its leader is kept as the winner. This can't be undone.", "End the championship")) act({ action: "champ_end" }); };
  const games = (d.champ_games || ["race"]).filter(g => CHAMP_GAME_LABEL[g]);
  return (<div className="card">
    <div className="row"><h2 style={{ margin: 0 }}>{d.champ && d.champ_name ? <span data-notr>{d.champ_name}</span> : "Championship"}</h2><span className="spacer" />
      <span className={"pill " + (d.champ ? "good" : "")}><span className="dot" />{pill}</span></div>
    <p className="small muted">{`While a championship is on, the games you pick give points by finishing place (${scale.join("-")}). Ties get the points of the lowest place in the tie. The points are announced after each round, and players see the standings with /champ.`}</p>
    {d.champ && <div className="small" style={{ display: "grid", gridTemplateColumns: "minmax(0,max-content) minmax(0,1fr)", gap: "3px 14px", margin: "0 0 12px" }}>
      <span className="muted">{"Type"}</span><span>{cup ? "Tournament - players sign up, fixed number of rounds" : "League - everyone can score, runs until you end it"}</span>
      {cup && d.champ_total > 0 && <><span className="muted">{"Number of rounds"}</span><span>{d.champ_total}</span></>}
      <span className="muted">{"Which games give points"}</span><span>{games.map((g, i) => <span key={g}>{i > 0 && ", "}{CHAMP_GAME_LABEL[g]}</span>)}</span>
      <span className="muted">{"Who can make a round count"}</span><span>{d.champ_count === "admins" ? "Only games started by an admin" : "Every game"}</span>
      <span className="muted">{"Players needed for a round to count"}</span><span>{d.champ_min}</span>
      <span className="muted">{"Guests can score"}</span><span>{d.champ_guests ? "On" : "Off"}</span></div>}
    {ending && <p className="small">{"Ending - the winner is announced in the game within 15 seconds."}</p>}
    {d.champ && (rows.length ? <div className="card tight"><table><thead><tr><th colSpan={2}>{d.champ_done ? "Final standings" : "Standings"}</th><th className="num">{"Rounds"}</th><th className="num">{"Wins"}</th><th className="num">{"Podiums"}</th><th className="num">{"Points"}</th>
      {manage && live && <th />}</tr></thead>
      <tbody>{rows.map((r, i) => <tr key={r.name}><td className="num muted" style={{ width: 34 }}>{i + 1}</td><td><Who name={r.name} /></td>
        <td className="num">{r.races}</td><td className="num">{r.wins}</td><td className="num">{r.podiums}</td><td className="num"><b>{r.points}</b></td>
        {manage && live && <td className="num" style={{ whiteSpace: "nowrap" }}><button className="btn sm ghost" aria-label={`Correct the points of ${r.name}`} onClick={() => fix(r)}>{"Correct points"}</button>
          <button className="btn sm ghost" aria-label={`Remove ${r.name}`} onClick={() => remove(r)}>{"Remove"}</button></td>}</tr>)}</tbody></table></div>
      : signup ? <Empty title="Nobody has signed up yet">{"Players sign up in the game with /champ join."}</Empty>
        : <Empty title="No points yet">{`The first round with ${d.champ_min} or more players gives the first points.`}</Empty>)}
    {d.champ && d.champ_round_list.length > 0 && <details className="small" style={{ marginTop: 10 }}><summary>{"Rounds"}</summary>
      {d.champ_round_list.map((x, i) => <div key={i} style={{ marginTop: 8 }}>
        <div><b>{x.of > 0 ? `Round ${x.round} of ${x.of}` : `Round ${x.round}`}</b>{" · "}
          {x.kind === "race" && x.what ? <span data-notr>{x.what}</span> : <span>{CHAMP_GAME_LABEL[x.kind] || "Races"}</span>}
          <span className="muted">{" · " + L.ago(x.t)}</span></div>
        <div className="muted">{x.rows.map((r, j) => <span key={j} data-notr>{(j ? " · " : "") + `${r.place}. ${r.name} +${r.pts}`}</span>)}</div></div>)}</details>}
    {!d.champ && !canEdit && <p className="small muted">{"No championship is running right now."}</p>}
    {canEdit && d.champ && <p className="small muted" style={{ margin: "10px 0 0" }}>{"Positions come from each player's game, so a modified game can cheat. Remove a player or correct the points here if that happens."}</p>}
    {canEdit && <div className="row" style={{ gap: 8, marginTop: 10, flexWrap: "wrap" }}>
      {!start && <button className={"btn sm" + (d.champ ? "" : " primary")} onClick={() => setStart(true)}>{d.champ ? "Start a new championship" : "Start a championship"}</button>}
      {signup && !start && <button className="btn sm primary" onClick={() => act({ action: "champ_state", state: "running" })}>{"Close sign-up and start"}</button>}
      {live && !start && <button className="btn sm ghost" onClick={add}>{"Add a player"}</button>}
      {live && !start && rows.length > 0 && <button className="btn sm ghost" aria-expanded={manage} onClick={() => setManage(!manage)}>{manage ? "Done" : "Manage"}</button>}
      {d.champ && !ending && !start && <button className="btn sm danger" onClick={end}>{"End the championship"}</button>}
      <span className="spacer" />
      <label className="small" htmlFor="ch_pts">{"Points"}</label>
      <select id="ch_pts" defaultValue={d.champ_points} onChange={points} style={{ width: "auto" }}>
        <option value="f1">{"25-18-15-12-10-8-6-4-2-1 (top 10)"}</option><option value="simple">{"10-8-6-5-4-3-2-1 (top 8)"}</option></select></div>}
    {canEdit && start && <ChampStart d={d} act={act} cancel={() => setStart(false)} />}
    {d.champ_history.length > 0 && <details className="small" style={{ marginTop: 12 }}><summary>{"Past championships"}</summary>
      {d.champ_history.map((h, i) => <div key={h.id + ":" + i} style={{ marginTop: 8 }}>
        <div className="row" style={{ gap: 8, alignItems: "start" }}><div><b data-notr>{h.name}</b><div className="muted">{`${roundsText(h.races)} · ended ${L.ago(h.ended)}`}</div></div>
          <span className="spacer" /><span>{"🏆 "}<Who name={h.winner} /></span><span className="num">{`${h.points} pts`}</span>
          {canEdit && <button className="btn sm danger" aria-label={`Delete ${h.name}`} onClick={() => forget(h)}>{"Delete"}</button>}</div>
        {h.rows.length > 0 && <details style={{ margin: "4px 0 0 12px" }}><summary>{"Final standings"}</summary>
          <div style={{ overflowX: "auto" }}><table style={{ marginTop: 4 }}><thead><tr><th colSpan={2} /><th className="num">{"Rounds"}</th><th className="num">{"Wins"}</th><th className="num">{"Podiums"}</th><th className="num">{"Points"}</th></tr></thead>
            <tbody>{h.rows.map((r, j) => <tr key={j}><td className="num muted" style={{ width: 34 }}>{j + 1}</td><td><Who name={r.name} bold={false} /></td>
              <td className="num">{r.races}</td><td className="num">{r.wins}</td><td className="num">{r.podiums}</td><td className="num">{r.points}</td></tr>)}</tbody></table></div></details>}
      </div>)}</details>}
  </div>);
}

function CopsAndRobbers({ d }) {
  return (<div className="card">
    <div className="row"><h2 style={{ margin: 0 }}>Cops and robbers</h2><span className="spacer" /><GamePill on={d.cnr} sw="g_cnr" /></div>
    <details className="small" style={{ margin: "4px 0 10px" }}><summary>{"How it works"}</summary><p className="muted" style={{ margin: "6px 0 0" }}>{`Someone types /cnr start (or /cnr start 15 for 15 minutes) and everyone has 30 seconds to type /cnr join - add cop or robber to ask for a side. Robbers win if anyone is still free when the ${d.cnr_minutes} minutes are up.`}</p></details>
    <div className="grid g2" style={{ gap: 12, alignItems: "start" }}>
      <div>{d.cnr_games.length ? d.cnr_games.slice(0, 5).map((g, i) => <div className="issue info" key={i} style={{ marginBottom: 8 }}>
        <span className="ic">{g.winner === "cops" ? "🚓" : "💨"}</span>
        <span><b>{g.winner === "cops" ? "Cops won" : "Robbers won"}</b>{` · ${fmtSecs(g.seconds)} · ${g.busts.length === 1 ? "1 bust" : g.busts.length + " busts"}`}
          <div className="small muted">{`Cops: ${g.cops.join(", ") || "-"} · Robbers: ${g.robbers.join(", ") || "-"}`}</div>
          {g.escaped.length > 0 && <div className="small muted">{"Got away: " + g.escaped.join(", ")}</div>}</span>
        <span className="ln">{L.ago(g.t)}{g.card && <ShareBtn card={g.card} server={d.server_name} />}</span></div>)
        : <Empty title="No games yet">{"It needs at least 2 players. With 3 or more it's more fun."}</Empty>}</div>
      <div style={{ display: "grid", gap: 12 }}>
        <Board title="Most busts this season" rows={d.busts} unit="Busts" empty="Nobody busted yet." />
        <Board title="Most getaways this season" rows={d.escapes} unit="Escapes" empty="Nobody got away yet." /></div>
    </div>
  </div>);
}

/* ================================================================== results cards: a picture to share */
const MEDAL = ["🥇", "🥈", "🥉"];
const CARD_COLORS = { race: "#f5a524", cnr: "#3b82f6", tag: "#22c55e", derby: "#ef4444", koth: "#a855f7", hide: "#14b8a6", champ: "#eab308" };
function fitText(g, text, max) {
  let t = String(text);
  if (g.measureText(t).width <= max) return t;
  while (t.length > 1 && g.measureText(t + "…").width > max) t = t.slice(0, -1);
  return t + "…";
}
export function drawCard(card, server) {
  const W = 1080, H = 1350, c = document.createElement("canvas");
  c.width = W; c.height = H;
  const g = c.getContext("2d"), col = CARD_COLORS[card.kind] || "#f5a524", font = (w, px) => `${w} ${px}px "Segoe UI", system-ui, sans-serif`;
  const bg = g.createLinearGradient(0, 0, W, H);
  bg.addColorStop(0, "#10131a"); bg.addColorStop(1, "#1b1f2a");
  g.fillStyle = bg; g.fillRect(0, 0, W, H);
  const glow = g.createRadialGradient(W * 0.85, 120, 20, W * 0.85, 120, 700);
  glow.addColorStop(0, col + "55"); glow.addColorStop(1, col + "00");
  g.fillStyle = glow; g.fillRect(0, 0, W, H);
  g.fillStyle = col; g.fillRect(80, 110, 120, 10);
  g.textBaseline = "alphabetic";
  g.fillStyle = "#9aa3ae"; g.font = font(600, 36); g.fillText(fitText(g, server || "", W - 160), 80, 90);
  g.fillStyle = "#ffffff"; g.font = font(800, 64); g.fillText(fitText(g, card.title, W - 160), 80, 210);
  g.fillStyle = col; g.font = font(700, 50); g.fillText(fitText(g, card.headline, W - 160), 80, 300);
  let y = 410;
  card.rows.slice(0, 8).forEach((r, i) => {
    g.fillStyle = i % 2 ? "rgba(255,255,255,0.03)" : "rgba(255,255,255,0.07)";
    g.beginPath(); g.roundRect ? g.roundRect(70, y - 62, W - 140, 92, 18) : g.rect(70, y - 62, W - 140, 92); g.fill();
    g.font = font(700, 44); g.fillStyle = "#cfd6df";
    g.fillText(r.place <= 3 ? MEDAL[r.place - 1] : String(r.place), 100, y);
    g.fillStyle = "#ffffff"; g.font = font(700, 44); g.fillText(fitText(g, r.name, 560), 200, y);
    g.fillStyle = "#cfd6df"; g.font = font(600, 40); g.textAlign = "right"; g.fillText(fitText(g, r.value, 300), W - 100, y); g.textAlign = "left";
    y += 108;
  });
  if (card.note) { g.fillStyle = "#9aa3ae"; g.font = font(500, 34); g.fillText(fitText(g, card.note, W - 160), 80, Math.min(y + 10, H - 170)); }
  g.fillStyle = "rgba(255,255,255,0.12)"; g.fillRect(80, H - 140, W - 160, 2);
  g.fillStyle = "#ffffff"; g.font = font(700, 36); g.fillText("BeamMP EasyServer", 80, H - 80);
  g.fillStyle = "#9aa3ae"; g.font = font(500, 30); g.textAlign = "right";
  g.fillText(L.fmtDate(card.t, true), W - 80, H - 80); g.textAlign = "left";
  return c;
}
async function shareCard(card, server) {
  const c = drawCard(card, server);
  const blob = await new Promise(res => c.toBlob(res, "image/png"));
  const name = `${card.kind}-results-${new Date(card.t * 1000).toISOString().slice(0, 10)}.png`;
  const file = typeof File === "function" ? new File([blob], name, { type: "image/png" }) : null;
  if (file && navigator.canShare && navigator.canShare({ files: [file] })) {
    try { await navigator.share({ files: [file], title: card.title }); return; } catch (e) { if (e && e.name === "AbortError") return; }
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  L.toast("Saved the picture - share it anywhere.", 5000);
}
const ShareBtn = ({ card, server }) => <button className="btn sm ghost" title="Make a picture of these results to share" aria-label={`Share: ${card.title}`}
  onClick={() => shareCard(card, server).catch(e => L.toast(e.message, 6000))}>{"Share"}</button>;

/* ================================================================== party games */
const PARTY_ICON = { tag: "🦠", derby: "💥", koth: "👑", hide: "🙈" };
function PartyGames({ d }) {
  const on = d.tag || d.derby || d.koth || d.hide;
  return (<div className="card">
    <div className="row"><h2 style={{ margin: 0 }}>{"Party games"}</h2><span className="spacer" /><GamePill on={on} sw="g_tag" /></div>
    <details className="small" style={{ margin: "4px 0 10px" }}><summary>{"How it works"}</summary><p className="muted" style={{ margin: "6px 0 0" }}>{"Infection (/tag), demolition derby (/derby), king of the hill (/koth) and hide and seek (/hide). Someone types start, everyone types join within 30 seconds. One game of any kind runs at a time."}</p></details>
    <div className="grid g2" style={{ gap: 12, alignItems: "start" }}>
      <div>{d.party_games.length ? d.party_games.slice(0, 6).map((g, i) => <div className="issue info" key={i} style={{ marginBottom: 8 }}>
        <span className="ic">{PARTY_ICON[g.mode]}</span>
        <span><b>{g.title}</b>{` · ${fmtSecs(g.seconds)} · ${g.players.length === 1 ? "1 player" : g.players.length + " players"}`}
          <div className="small">{g.card ? g.card.headline : ""}</div>
          {g.mode === "koth" && g.rank.length > 0 && <div className="small muted">{g.rank.slice(0, 4).map(r => `${r.name} ${r.v || 0}`).join(" · ")}</div>}
          {g.mode === "derby" && g.rank.length > 1 && <div className="small muted">{"Out in this order: " + g.rank.slice(1).reverse().map(r => r.name).join(", ")}</div>}</span>
        <span className="ln">{L.ago(g.t)}{g.card && <ShareBtn card={g.card} server={d.server_name} />}</span></div>)
        : <Empty title="No party games yet">{"Each needs at least 2 players in cars. Try /derby start on an open map."}</Empty>}</div>
      <Board title="Party game wins this season" rows={d.party_board} unit="Wins" empty="Winners of party games show up here." />
    </div>
  </div>);
}

/* ================================================================== results to Discord + stream overlay */
function Spread({ d, again }) {
  const [ov, ovAgain, ovV, ovErr] = useLoad("/api/overlay");
  const act = async (url, body) => { try { const r = await L.api(url, { json: body }); L.toast(r.note, 6000); again(); ovAgain(); } catch (e) { L.toast(e.message, 6000); } };
  const link = ov && ov.path ? location.origin + ov.path : "";
  const copy = async () => { try { await navigator.clipboard.writeText(link); L.toast("Link copied.", 3000); } catch (e) { L.toast("Copy it from the box.", 4000); } };
  return (<div className="grid g2">
    <div className="card">
      <div className="row"><h2 style={{ margin: 0 }}>{"Results cards"}</h2><span className="spacer" /><span className={"pill " + (d.results_post ? "good" : "")}><span className="dot" />{d.results_post ? "On" : "Off"}</span></div>
      <p className="small muted">{"After every race, cops and robbers game and party game, a results card goes to your Discord channel. Every result on this page also has a Share button that makes a picture for Instagram, TikTok or anywhere else."}</p>
      <label className="toggle"><input type="checkbox" checked={d.results_post} onChange={e => act("/api/games", { action: "results_post", on: e.target.checked })} />
        <span><b>{"Post results cards to Discord"}</b><small>{d.webhook ? "To the channel of your Discord webhook" : "Set up the Discord webhook first (Settings → Discord)"}</small></span></label>
      {d.webhook && <div className="row" style={{ marginTop: 8 }}><span className="spacer" /><button className="btn sm" onClick={() => act("/api/games", { action: "results_test" })}>{"Post the latest one now"}</button></div>}
    </div>
    <div className="card" key={ovV}>
      <div className="row"><h2 style={{ margin: 0 }}>{"Stream overlay"}</h2><span className="spacer" /><span className={"pill " + (ov && ov.on ? "good" : "")}><span className="dot" />{ov && ov.on ? "On" : "Off"}</span></div>
      <p className="small muted">{"Streaming your server? Add this link to OBS or Streamlabs as a Browser source (about 420 × 600). It shows the race positions, the chase, party games, the newest results and your leaderboards - nothing else."}</p>
      {!ov ? <CardWait err={ovErr} retry={ovAgain} /> : ov.on ? <>
        <input type="text" readOnly value={link} onFocus={e => e.target.select()} className="mono" style={{ width: "100%" }} />
        <p className="small muted" style={{ margin: "6px 0" }}>{"Add ?pos=right to put it on the right, or ?scale=1.5 to make it bigger. Anyone with the link can see the overlay, so keep it out of the stream itself."}</p>
        <div className="row" style={{ gap: 8 }}><button className="btn sm primary" onClick={copy}>{"Copy link"}</button>
          <a className="btn sm" href={ov.path} target="_blank" rel="noopener noreferrer">{"Preview"}</a><span className="spacer" />
          <button className="btn sm ghost" onClick={() => act("/api/overlay", { action: "new" })}>{"New link"}</button>
          <button className="btn sm ghost" onClick={() => act("/api/overlay", { action: "off" })}>{"Turn off"}</button></div></>
        : <div className="row"><span className="spacer" /><button className="btn sm primary" onClick={() => act("/api/overlay", { action: "new" })}>{"Make an overlay link"}</button></div>}
    </div>
  </div>);
}

function Drift({ d, canEdit, again }) {
  const [open, setOpen] = useState(null);
  const act = async body => { try { const r = await L.api("/api/games", { json: body }); L.toast(r.note, 6000); again(); } catch (e) { L.toast(e.message, 6000); } };
  const here = d.drift_boards.filter(b => !b.map || b.map === d.map), other = d.drift_boards.filter(b => b.map && b.map !== d.map);
  const Card = ({ b }) => <div className="card tight laptrack">
    <div className="row" style={{ padding: "12px 14px 6px" }}><div><b>{b.map || "This map"}</b><div className="small muted">{b.drivers === 1 ? "1 driver" : `${b.drivers} drivers`}</div></div>
      <span className="spacer" />{canEdit && <button className="btn sm ghost" aria-expanded={open === b.id} aria-label={`Manage the drift scores on ${b.map || "this map"}`} onClick={() => setOpen(open === b.id ? null : b.id)}>Manage</button>}</div>
    {open === b.id && <div className="row" style={{ padding: "0 14px 10px", gap: 6 }}>
      <button className="btn sm danger" onClick={async () => { if (await askDanger(`Clear every drift score on ${b.map || "this map"}?`, "This can't be undone.", "Clear scores")) act({ action: "clear_drift", map: b.id }); }}>Clear scores</button></div>}
    <table><tbody>{b.top.map((r, i) => <tr key={r.name}><td className="num muted" style={{ width: 34 }}>{i + 1}</td><td><Who name={r.name} /></td>
      <td className="num mono">{r.score.toLocaleString()}</td><td className="small muted">{r.car}</td>
      {canEdit && open === b.id && <td className="num"><button className="btn sm ghost" aria-label={`Remove ${r.name}'s score`} onClick={() => act({ action: "remove_drift", map: b.id, name: r.name })}>Remove</button></td>}</tr>)}</tbody></table></div>;
  return (<div className="card">
    <div className="row"><h2 style={{ margin: 0 }}>{"Drift"}</h2><span className="spacer" /><GamePill on={d.drift} sw="g_drift" /></div>
    <details className="small" style={{ margin: "4px 0 10px" }}><summary>{"How it works"}</summary><p className="muted" style={{ margin: "6px 0 0" }}>{"Players get points for every second they slide sideways - more for a bigger angle and more speed. The score shows on screen; straighten up and it's banked, hit something and it's lost. A new record for the map is announced to everyone, and /drift shows the best. Nothing counts during a race or cops and robbers."}</p></details>
    {here.length ? <div className="grid g2" style={{ gap: 12 }}>{here.map(b => <Card key={b.id} b={b} />)}</div>
      : <Empty title="No drift scores on this map">{d.drift ? "Go sideways in the game - scores of 50 points and more count." : "Turn drift scoring on under Game rules."}</Empty>}
    {other.length > 0 && <details className="small" style={{ marginTop: 12 }}><summary>{other.length === 1 ? "Drift scores on 1 other map" : `Drift scores on ${other.length} other maps`}</summary>
      <div className="grid g2" style={{ gap: 12, marginTop: 8 }}>{other.map(b => <Card key={b.id} b={b} />)}</div></details>}
  </div>);
}

function Traps({ d, canEdit, again }) {
  const [open, setOpen] = useState(null);
  const act = async body => { try { const r = await L.api("/api/games", { json: body }); L.toast(r.note, 6000); again(); } catch (e) { L.toast(e.message, 6000); } };
  const here = d.trap_boards.filter(t => !t.map || t.map === d.map), other = d.trap_boards.filter(t => t.map && t.map !== d.map);
  const Card = ({ t }) => <div className="card tight laptrack">
    <div className="row" style={{ padding: "12px 14px 6px" }}><div><b>{t.name}</b><div className="small muted">{`${t.drivers === 1 ? "1 driver" : t.drivers + " drivers"}${t.map ? " · " + t.map : ""}`}</div></div>
      <span className="spacer" />{canEdit && <button className="btn sm ghost" aria-expanded={open === t.id} aria-label={`Manage ${t.name}`} onClick={() => setOpen(open === t.id ? null : t.id)}>Manage</button>}</div>
    {open === t.id && <div className="row" style={{ padding: "0 14px 10px", gap: 6 }}>
      <button className="btn sm danger" onClick={async () => { if (await askDanger(`Clear every speed on ${t.name}?`, "This can't be undone.", "Clear speeds")) act({ action: "clear_trap", id: t.id }); }}>Clear speeds</button>
      <button className="btn sm danger" onClick={() => L.undoable(`${t.name} deleted.`, "/api/games", { action: "delete_trap", id: t.id }, { onUndo: again, after: again })}>Delete trap</button></div>}
    {t.top.length ? <table><tbody>{t.top.map((r, i) => <tr key={r.name}><td className="num muted" style={{ width: 34 }}>{i + 1}</td><td><Who name={r.name} /></td>
      <td className="num mono">{r.shown}</td><td className="small muted">{r.car}</td>
      {canEdit && open === t.id && <td className="num"><button className="btn sm ghost" aria-label={`Remove ${r.name}'s speed`} onClick={() => act({ action: "remove_speed", id: t.id, name: r.name })}>Remove</button></td>}</tr>)}</tbody></table>
      : <p className="small muted" style={{ padding: "0 14px 12px", margin: 0 }}>No speeds yet - drive through it.</p>}</div>;
  return (<div className="card">
    <div className="row"><h2 style={{ margin: 0 }}>Speed traps</h2><span className="spacer" /><GamePill on={d.traps} sw="g_traps" /></div>
    <details className="small" style={{ margin: "4px 0 10px" }}><summary>{"How it works"}</summary><p className="muted" style={{ margin: "6px 0 0" }}>{"An admin parks where the trap should be and types /trap new followed by a name. Everyone who drives through it sees their speed; a new record is announced to everyone. /trap delete and a name removes one."}</p></details>
    {here.length ? <div className="grid g2" style={{ gap: 12 }}>{here.map(t => <Card key={t.id} t={t} />)}</div>
      : <Empty title="No speed traps on this map">{"Put one on a long straight: park there and type /trap new Main straight."}</Empty>}
    {other.length > 0 && <details className="small" style={{ marginTop: 12 }}><summary>{other.length === 1 ? "1 speed trap on other maps" : `${other.length} speed traps on other maps`}</summary>
      <div className="grid g2" style={{ gap: 12, marginTop: 8 }}>{other.map(t => <Card key={t.id} t={t} />)}</div></details>}
  </div>);
}

const BADGE_ICON = { first_lap: "⏱", laps_25: "🔁", record: "🏁", race_win: "🥇", race_5: "🏆", sheriff: "⭐", getaway: "💨", speed_demon: "📸",
  flat_out: "🔥", km_100: "🛣", km_1000: "🗺", night_owl: "🦉", season_champ: "👑",
  tag_survivor: "🦠", derby_win: "💥", koth_win: "⛰", hide_win: "🙈", champ_win: "🎖", chal_10: "🎯", chal_50: "📅",
  totw_win: "🗓", totw_5: "🏆", courier: "📦" };
function Badges({ d }) {
  const title = id => (d.badge_list.find(b => b.id === id) || {}).title || id;
  return (<div className="card">
    <div className="row"><h2 style={{ margin: 0 }}>Badges</h2><span className="spacer" /><GamePill on={d.badges} sw="g_badges" /></div>
    <p className="small muted">{`Players earn these by playing, and everyone sees it in the chat. They check theirs with /badges. ${d.players_with_badges === 1 ? "1 player has" : d.players_with_badges + " players have"} at least one.`}</p>
    <div className="badges">{d.badge_list.map(b => <div key={b.id} className={"badge" + (b.owners ? "" : " none")}>
      <span className="bi" aria-hidden="true">{BADGE_ICON[b.id] || "🏅"}</span>
      <span><b>{b.title}</b><span className="small muted">{b.how}</span></span>
      <span className="small muted bn">{b.owners === 1 ? "1 player" : `${b.owners} players`}</span></div>)}</div>
    {(d.badge_leaders.length > 0 || d.recent_badges.length > 0) && <div className="grid g2" style={{ gap: 12, marginTop: 12, alignItems: "start" }}>
      <Board title="Most badges" rows={d.badge_leaders} unit="Badges" empty="" />
      <div className="card tight"><table><thead><tr><th>{"Earned lately"}</th><th /><th className="num" /></tr></thead><tbody>
        {d.recent_badges.map((r, i) => <tr key={i}><td><Who name={r.name} /></td><td className="small">{`${BADGE_ICON[r.badge] || "🏅"} ${title(r.badge)}`}</td><td className="num small muted">{L.ago(r.t)}</td></tr>)}</tbody></table></div>
    </div>}
  </div>);
}

/* ================================================================== credits and garage */
// The settings in money.txt (the plugin's G.eco.readCfg), as [key, label]. Each key's range comes from the server.
const MONEY_EARN = [["minute", "Credits per minute of driving"], ["race_finish", "Race finished"], ["race_win", "Race won (extra)"],
  ["race_podium", "2nd or 3rd place (extra, 4 or more drivers)"], ["cnr_play", "Cops and robbers played"], ["cnr_bust", "Each bust"],
  ["cnr_escape", "Got away"], ["party_play", "Party game played"], ["party_win", "Party game won"], ["badge", "Badge earned"],
  ["start", "Starting credits for a new player"]];
const MONEY_CAPS = [["cap_play", "Most credits from driving per day"], ["cap_games", "Most credits from games per day"]];
// the daily reward (1.27): once a day after 5 minutes of driving, a little more for each day in a row
const MONEY_DAILY = [["daily_amount", "Daily reward (credits)"], ["streak_bonus", "Extra for each day in a row"],
  ["streak_days", "Days in a row that count"]];
// what the saved values pay: day 1, and the most once the streak is long enough
const dailyText = c => {
  const top = c.daily_amount + c.streak_bonus * (c.streak_days - 1);
  if (!c.streak_bonus || c.streak_days <= 1) return `Every player gets ${c.daily_amount} credits a day.`;
  return `Day 1 pays ${c.daily_amount} credits. Day ${c.streak_days} in a row and after pays ${top} credits.`;
};
// A file the server can't write (1.26): one plain sentence and what to do; the file names only under "Details"
const NoSave = ({ text, files }) => <Warn>{text}{" "}{"Run the installer again, or ask for help."}
  <details className="small" style={{ marginTop: 4 }}><summary>{"Details"}</summary>
    <span>{"Files: "}</span><span className="mono">{files.join(", ")}</span>{". "}<span>{"Check that they aren't read-only and aren't folders."}</span></details></Warn>;
const waitingText = n => n === 1 ? "1 change is waiting - it applies when the server is running." : `${n} changes are waiting - they apply when the server is running.`;
const priceText = p => p ? String(p) : "";

// Car prices: one box per car, one Save for the whole list. Only the prices that changed are sent.
function MoneyPrices({ d, again }) {
  const [draft, setDraft] = useState(() => Object.fromEntries(d.catalog.map(x => [x.jbm, priceText(x.price)])));
  const [q, setQ] = useState("");
  const max = d.limits.price[1];
  const changed = d.catalog.filter(x => (draft[x.jbm] || "").trim() !== priceText(x.price));
  const word = q.trim().toLowerCase();
  // cars first (the base game's and the server's car mods), then trailers, props and other models
  const list = d.catalog.filter(x => !word || x.label.toLowerCase().includes(word) || x.jbm.includes(word))
    .sort((a, b) => (a.kind === "car" ? 0 : 1) - (b.kind === "car" ? 0 : 1));
  const [busy, setBusy] = useState(false);
  const save = async () => {
    const prices = {};
    for (const x of changed) {
      const t = (draft[x.jbm] || "").trim();
      if (!t || /^0+$/.test(t)) { prices[x.jbm] = null; continue; }        // empty: free again
      if (!inRange(t, 1, max)) { badNumber(document.getElementById("mo_p_" + x.jbm), `Price of ${x.label}`, 1, max); return; }
      prices[x.jbm] = Number(t);
    }
    setBusy(true);
    try { const r = await L.api("/api/money", { json: { prices } }); L.toast(r.note, 6000); again(); } catch (e) { L.toast(e.message, 6000); } finally { setBusy(false); }
  };
  return (<>
    <p className="small muted" style={{ margin: "8px 0" }}>{"Leave the price empty to keep a car free for everyone."}</p>
    <input type="text" id="mo_find" placeholder="Search by name" value={q} onChange={e => setQ(e.target.value)} style={{ maxWidth: 320 }} />
    <div className="card tight" style={{ marginTop: 8, maxHeight: 420, overflowY: "auto" }}><table><tbody>
      {list.map(x => <tr key={x.jbm}>
        <td><span data-notr>{x.label}</span>{x.label !== x.jbm && <span className="small muted mono" data-notr>{" " + x.jbm}</span>}
          {x.blocked && <div className="small" style={{ color: "var(--warn-ink)" }}>{"Blocked by vehicle rules"}</div>}</td>
        <td style={{ width: 130 }}><input type="number" id={"mo_p_" + x.jbm} min={1} max={max} inputMode="numeric" placeholder="Free"
          aria-label={`Price of ${x.label}`} value={draft[x.jbm] || ""} disabled={x.blocked && !x.price}
          onChange={e => { const t = e.target.value; setDraft(o => ({ ...o, [x.jbm]: t })); }} /></td></tr>)}
      {!list.length && <tr><td className="small muted">{"Nothing found. Try another word."}</td></tr>}</tbody></table></div>
    <p className="small muted" style={{ margin: "8px 0 0" }}>{"A locked car is a game rule, not a security wall - a modified game may get around it."}</p>
    <div className="row" style={{ marginTop: 8 }}><span className="spacer" />
      <button className="btn primary sm" disabled={busy || !changed.length} onClick={save}>{"Save prices"}</button></div>
  </>);
}

/* ---------------- titles and name colours (1.20) */
// The 15 colours in BeamMP's order (the plugin's G.looks.ORDER); no ^0 black.
const LOOK_ORDER = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "a", "b", "c", "d", "e", "f"];
const LOOK_EXAMPLES = [["Drifter", 500], ["Racer", 500], ["Cruiser", 300], ["Night rider", 800], ["Legend", 5000]];
const ownsText = n => n === 1 ? "1 player owns it" : `${n} players own it`;
const titlesForSale = n => n === 1 ? "1 title for sale" : `${n} titles for sale`;
const coloursForSale = n => n === 1 ? "1 colour for sale" : `${n} colours for sale`;
const removeOwnedText = n => n === 1 ? "1 player owns this title. They keep it, but it won't show until you add it back."
  : `${n} players own this title. They keep it, but it won't show until you add it back.`;
// a colour as BeamMP draws it in the server list (white gets a border so it shows on a light page)
const Swatch = ({ c }) => <span aria-hidden="true" style={{ display: "inline-block", width: 14, height: 14, borderRadius: 4, verticalAlign: "-2px",
  marginRight: 6, background: BMP_COLORS[c], border: "1px solid var(--line)" }} />;
// the list can be filled in while the switch "Sell titles and name colours" is off: the card says so
const LOOKS_OFF = "Titles and name colours are switched off, so nobody sees or buys them.";
// a price box's text -> null (not for sale), a number, or undefined (not a valid price)
const lookPrice = (t, max) => {
  t = (t || "").trim();
  if (!t || /^0+$/.test(t)) return null;
  return /^\d{1,7}$/.test(t) && Number(t) >= 1 && Number(t) <= max ? Number(t) : undefined;
};

// The title list and the colour prices (money.txt title= and colour= lines). Admins edit them; everyone else who
// can see the card sees the list, the prices and how many players own each one (never who: /api/money is viewer-level).
function MoneyLooks({ d, canEdit, again }) {
  const saved = d.cfg.titles || [], owned = k => (d.looks_owned || {})[k] || 0;
  if (!canEdit) {
    // read-only: the titles that can show, and the colours that are for sale
    const shown = saved.filter(t => !t.problem), sold = LOOK_ORDER.filter(c => d.cfg.colours[c] > 0);
    return (<>{d.on && !d.cfg.looks && <p className="small muted" style={{ margin: "8px 0 0" }}>{LOOKS_OFF}</p>}
      <div className="card tight" style={{ marginTop: 8, overflowX: "auto" }}><table><tbody>
      {shown.map(t => <tr key={t.id}><td><span data-notr>{`[${t.text}]`}</span><div className="small muted">{ownsText(owned("title:" + t.id))}</div></td>
        <td className="num small">{t.price ? `${t.price.toLocaleString()} credits` : "Not for sale"}</td></tr>)}
      {sold.map(c => <tr key={c}><td><Swatch c={c} />{lookName(c)}<div className="small muted">{ownsText(owned("colour:" + c))}</div></td>
        <td className="num small">{`${d.cfg.colours[c].toLocaleString()} credits`}</td></tr>)}
      {!shown.length && !sold.length && <tr><td className="small muted">{"No titles are for sale here."}</td></tr>}</tbody></table></div></>);
  }
  // Two editors, each drawn again only when its own saved part changes: saving the colours must not throw away
  // titles that are being typed (and the other way round).
  return (<>
    <p className="small muted" style={{ margin: "8px 0" }}>{"Titles are 2 to 16 characters: letters, digits, spaces and - ' ! & . Staff words like admin or moderator, and words from your chat filter, aren't allowed."}</p>
    {!d.on && <p className="small" style={{ margin: "0 0 8px", color: "var(--warn-ink)" }}>{"Credits are off, so nobody sees titles or colours."}</p>}
    {d.on && !d.cfg.looks && <p className="small" style={{ margin: "0 0 8px", color: "var(--warn-ink)" }}>{LOOKS_OFF}</p>}
    <LookTitles key={JSON.stringify(saved)} d={d} owned={owned} again={again} />
    <LookColours key={JSON.stringify(d.cfg.colours)} d={d} owned={owned} again={again} />
  </>);
}

// POST /api/money with one part of the settings (the titles or the colours)
async function saveMoneyPart(body, setBusy, again) {
  setBusy(true);
  try { const r = await L.api("/api/money", { json: body }); L.toast(r.note, 6000); again(); } catch (e) { L.toast(e.message, 6000); } finally { setBusy(false); }
}

function LookTitles({ d, owned, again }) {
  const saved = d.cfg.titles || [], max = d.limits.price[1];
  const seq = useRef(0);
  const [rows, setRows] = useState(() => saved.map(t => ({ k: t.id, id: t.id, text: t.text, price: priceText(t.price), problem: t.problem })));
  const [busy, setBusy] = useState(false);
  const titlesChanged = JSON.stringify(rows.map(r => [r.id || "", r.text.trim(), lookPrice(r.price, max)]))
    !== JSON.stringify(saved.map(t => [t.id, t.text, t.price || null]));
  const set = (k, field, v) => setRows(rs => rs.map(r => r.k === k ? { ...r, [field]: v } : r));
  const add = (text = "", price = "") => { seq.current += 1; return { k: "new" + seq.current, text, price: String(price), problem: null }; };
  const remove = async r => {
    const n = r.id ? owned("title:" + r.id) : 0;
    if (n > 0 && !(await ask({ title: `Remove [${r.text}]?`, text: removeOwnedText(n), ok: "Remove" }))) return;
    setRows(rs => rs.filter(x => x.k !== r.k));
  };
  const examples = () => setRows(rs => {
    const have = new Set(rs.map(r => r.text.trim().toLowerCase()));
    const more = LOOK_EXAMPLES.filter(([t]) => !have.has(t.toLowerCase())).map(([t, p]) => add(t, p));
    return [...rs, ...more].slice(0, d.limits.titles);
  });
  const saveTitles = () => {
    const titles = [];
    for (const r of rows) {
      const price = lookPrice(r.price, max);
      if (price === undefined) { badNumber(document.getElementById("mo_tp_" + r.k), `Price of ${r.text.trim() || "Title"}`, 1, max); return; }
      titles.push(r.id ? { id: r.id, text: r.text.trim(), price } : { text: r.text.trim(), price });
    }
    saveMoneyPart({ titles }, setBusy, again);
  };
  return (<>
    <div className="card tight" style={{ overflowX: "auto" }}><table><tbody>
      {rows.map(r => <tr key={r.k}>
        <td><input type="text" id={"mo_tt_" + r.k} maxLength={16} aria-label="Title" value={r.text} onChange={e => set(r.k, "text", e.target.value)} data-notr />
          {r.id && <div className="small muted">{ownsText(owned("title:" + r.id))}</div>}
          {r.problem && r.id && r.text.trim() === (saved.find(t => t.id === r.id) || {}).text && <div className="small" style={{ color: "var(--warn-ink)" }}>{"Hidden: this title has a word from your chat filter."}</div>}</td>
        <td style={{ width: "min(140px, 28vw)", verticalAlign: "top" }}><input type="number" id={"mo_tp_" + r.k} min={1} max={max} inputMode="numeric" placeholder="Not for sale"
          aria-label={`Price of ${r.text || "Title"}`} value={r.price} onChange={e => set(r.k, "price", e.target.value)} /></td>
        <td style={{ width: 1, verticalAlign: "top" }}><button className="btn sm ghost" aria-label={`Remove ${r.text || "Title"}`} onClick={() => remove(r)}>{"Remove"}</button></td></tr>)}
      {!rows.length && <tr><td className="small muted">{"No titles are for sale here."}</td></tr>}</tbody></table></div>
    <p className="small muted" style={{ margin: "6px 0 0" }}>{"Leave the price empty to make a title only admins can give."}</p>
    <div className="row" style={{ marginTop: 8, gap: 6, flexWrap: "wrap" }}>
      <button className="btn sm" disabled={rows.length >= d.limits.titles} onClick={() => setRows(rs => [...rs, add()])}>{"Add a title"}</button>
      {rows.length < d.limits.titles && <button className="btn sm ghost" onClick={examples}>{"Add some examples"}</button>}
      <span className="spacer" /><button className="btn primary sm" disabled={busy || !titlesChanged} onClick={saveTitles}>{"Save titles"}</button></div>
  </>);
}

function LookColours({ d, owned, again }) {
  const max = d.limits.price[1];
  const [cols, setCols] = useState(() => Object.fromEntries(LOOK_ORDER.map(c => [c, priceText(d.cfg.colours[c])])));
  const [busy, setBusy] = useState(false);
  const colsChanged = LOOK_ORDER.filter(c => (cols[c] || "").trim() !== priceText(d.cfg.colours[c]));
  const saveColours = () => {
    const colours = {};
    for (const c of colsChanged) {
      const price = lookPrice(cols[c], max);
      if (price === undefined) { badNumber(document.getElementById("mo_cp_" + c), `Price of ${LOOK_NAMES[c]}`, 1, max); return; }
      colours[c] = price;
    }
    saveMoneyPart({ colours }, setBusy, again);
  };
  return (<>
    <h3 className="ph">{"Name colours"}</h3>
    <p className="small muted" style={{ margin: "0 0 8px" }}>{"The game chat must show colour codes for name colours to work. Try one on yourself first."}</p>
    <div className="card tight" style={{ overflowX: "auto" }}><table><tbody>
      {LOOK_ORDER.map(c => <tr key={c}>
        <td><Swatch c={c} />{LOOK_NAMES[c]}{owned("colour:" + c) > 0 && <div className="small muted">{ownsText(owned("colour:" + c))}</div>}</td>
        <td style={{ width: "min(140px, 28vw)" }}><input type="number" id={"mo_cp_" + c} min={1} max={max} inputMode="numeric" placeholder="Not for sale"
          aria-label={`Price of ${LOOK_NAMES[c]}`} value={cols[c]} onChange={e => { const t = e.target.value; setCols(o => ({ ...o, [c]: t })); }} /></td></tr>)}
    </tbody></table></div>
    <div className="row" style={{ marginTop: 8 }}><span className="spacer" />
      <button className="btn primary sm" disabled={busy || !colsChanged.length} onClick={saveColours}>{"Save colours"}</button></div>
  </>);
}

// "Give a title" and the other three: a list to pick from, so an admin can't mistype an id or a colour
function LookPick({ p, act, titles, close, op }) {
  const isTitle = act === "title" || act === "untitle";
  // removing: only what the player owns (1.21.1; an answer without the lists offers all, as before)
  const has = act === "untitle" ? p.owned_titles : act === "uncolour" ? p.owned_colours : null;
  const items = (isTitle ? titles.map(t => [t.id, `[${t.text}]`]) : LOOK_ORDER.map(c => [c, LOOK_NAMES[c]])).filter(([v]) => !has || has.includes(v));
  // a title that left the list is still the player's (it comes back with the list): it can be taken away here.
  // Its text went with the list, so it is named by its id.
  if (act === "untitle") for (const id of p.old_titles || []) if (!items.some(x => x[0] === id)) items.push([id, `[${id}]`]);
  const [item, setItem] = useState(items.length ? items[0][0] : "");
  const label = { title: "Give a title", untitle: "Remove a title", colour: "Give a colour", uncolour: "Remove a colour" }[act];
  return (<Dialog title={label} onClose={close} width="min(420px,100%)">
    <p className="small"><Who name={p.name} /></p>
    <label className="f"><span>{isTitle ? "Which title?" : "Which colour?"}</span>
      <select id="mo_pick" value={item} onChange={e => setItem(e.target.value)} data-autofocus="">
        {items.map(([v, t]) => <option key={v} value={v} data-notr={isTitle ? "" : undefined}>{t}</option>)}</select></label>
    {isTitle && !items.length && <p className="small muted">{"No titles are for sale here."}</p>}
    <DialogButtons>
      <button type="button" className="btn" onClick={close}>{"Cancel"}</button>
      <button type="button" className="btn primary" disabled={!item} onClick={() => op({ action: act, name: p.name, item })}>{label}</button></DialogButtons>
  </Dialog>);
}

// Who has credits or cars, for moderators; admins also give, take, move and delete from here.
// cars: the car list of Money (the model id and the name shown), for "Give a car" and "Remove a car"
// amountMax: the most credits one change gives or takes (the server's limit)
function MoneyPlayers({ canEdit, changed, looks, cars, amountMax = 1000000 }) {
  const [q, setQ] = useState(""), [find, setFind] = useState(""), [open, setOpen] = useState(null), [pick, setPick] = useState(null);
  useEffect(() => { const t = setTimeout(() => setFind(q.trim()), 300); return () => clearTimeout(t); }, [q]);
  const [d, again, , err] = useLoad("/api/money/players?q=" + encodeURIComponent(find), [find]);
  const op = async body => {
    try { const r = await L.api("/api/money/op", { json: body }); L.toast(r.note, 6000); setOpen(null); setPick(null); again(); changed(); }
    catch (e) { L.toast(e.message, 6000); }
  };
  // 1.26: the dashboard's own dialogs: a number box for credits, a list of cars, a name box with an example
  const amount = (p, title, ok) => askText({ title, label: "Credits", type: "number", min: 1, max: amountMax, ok });
  const give = async p => { const v = await amount(p, `How many credits should ${p.name} get?`, "Give credits"); if (v !== null) op({ action: "give", name: p.name, amount: Number(v) }); };
  const take = async p => { const v = await amount(p, `How many credits should ${p.name} lose?`, "Take credits"); if (v !== null) op({ action: "take", name: p.name, amount: Number(v) }); };
  // cars first, then trailers and props; the model id after the name when they differ, so two cars with one name can be told apart.
  // Last: "Another car", to type a model that isn't in the list (a car mod that was removed, still in someone's garage).
  const OTHER = "*other";            // never a model name (those are letters, digits, _ and -)
  const carList = () => [...[...cars].sort((a, b) => (a.kind === "car" ? 0 : 1) - (b.kind === "car" ? 0 : 1) || a.label.localeCompare(b.label))
    .map(x => ({ value: x.jbm, label: x.label !== x.jbm ? `${x.label} (${x.jbm})` : x.label, notr: true })), [OTHER, "Another car - type its model name"]];
  const whichCar = async (title, ok) => {
    const v = cars.length ? await askChoice({ title, label: "Car", options: carList(), ok }) : OTHER;
    if (v !== OTHER) return v;
    return askText({ title, label: "Car model", hint: "The car's model name in the game, like pickup or etk800.", maxLength: 64, ok });
  };
  const car = async p => { const v = await whichCar(`Which car should ${p.name} get?`, "Give car"); if (v !== null) op({ action: "car", name: p.name, model: v }); };
  const uncar = async p => { const v = await whichCar(`Which car should ${p.name} lose?`, "Remove car"); if (v !== null) op({ action: "uncar", name: p.name, model: v }); };
  const move = async p => {
    const v = await askText({ title: `Move the credits and cars of ${p.name} to which name?`, label: "New name", hint: "As it is written in BeamMP, like Alice_42.", maxLength: 64, ok: "Move" });
    if (v !== null) op({ action: "move", name: p.name, to: v });
  };
  const someone = async then => {
    const n = await askText({ title: "Which player?", label: "Player name", hint: "As it is written in BeamMP, like Alice_42. The player doesn't have to be in the list.", maxLength: 64, ok: "Next" });
    if (n !== null) then({ name: n });
  };
  const forget = async p => { if (await askDanger(`Delete the credits and unlocked cars of ${p.name}?`, "This can't be undone.", "Delete money data")) op({ action: "forget", name: p.name }); };
  const reset = async (what, title, ok) => { if (await askDanger(title, "This can't be undone.", ok)) op({ action: "reset", what }); };
  // titles and name colours: the four changes only once the server sells them, has a list, or someone owns one
  const lk = looks.on || looks.titles.length > 0 || looks.used || looks.damaged;
  const gap = { width: 10 };
  return (<>
    <h3 className="ph">{"Players"}</h3>
    <input type="text" id="mo_q" placeholder="Search by name" aria-label="Search by name" value={q} onChange={e => setQ(e.target.value)} style={{ maxWidth: 320 }} />
    {!d ? (err ? <Oops inline err={err} retry={again} style={{ marginTop: 8 }} /> : <SkelCard lines={3} style={{ marginTop: 8 }} />) : <>
      {d.players.length ? <div className="card tight" style={{ marginTop: 8, overflowX: "auto" }}><table>
        <thead><tr><th>{"Name"}</th><th className="num">{"Credits"}</th><th className="num">{"Cars"}</th><th>{"Last seen"}</th>{canEdit && <th />}</tr></thead>
        <tbody>{d.players.map(p => [<tr key={p.name}><td>{p.title && <span className="muted" data-notr>{`[${p.title}] `}</span>}
          {p.colour && <span title={lookName(p.colour)}><Swatch c={p.colour} /></span>}<Who name={p.name} /></td><td className="num">{p.balance.toLocaleString()}</td>
          <td className="num">{p.cars}</td><td className="small muted">{p.last_seen ? L.ago(p.last_seen) : "-"}</td>
          {canEdit && <td className="num"><button className="btn sm ghost" aria-expanded={open === p.name} aria-label={`Manage ${p.name}`} onClick={() => setOpen(open === p.name ? null : p.name)}>{"Manage"}</button></td>}</tr>,
          canEdit && open === p.name && <tr key={p.name + "/do"}><td colSpan={5}><div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
            {/* 1.26: in groups - credits, cars, titles and colours, then the rest */}
            <button className="btn sm" onClick={() => give(p)}>{"Give credits"}</button>
            <button className="btn sm" onClick={() => take(p)}>{"Take credits"}</button>
            <span style={gap} aria-hidden="true" />
            <button className="btn sm" onClick={() => car(p)}>{"Give a car"}</button>
            <button className="btn sm" onClick={() => uncar(p)}>{"Remove a car"}</button>
            {lk && <>
              <span style={gap} aria-hidden="true" />
              <button className="btn sm" onClick={() => setPick({ p, act: "title" })}>{"Give a title"}</button>
              <button className="btn sm" disabled={!!p.owned_titles && !p.owned_titles.length} onClick={() => setPick({ p, act: "untitle" })}>{"Remove a title"}</button>
              <button className="btn sm" onClick={() => setPick({ p, act: "colour" })}>{"Give a colour"}</button>
              <button className="btn sm" disabled={!!p.owned_colours && !p.owned_colours.length} onClick={() => setPick({ p, act: "uncolour" })}>{"Remove a colour"}</button></>}
            <span className="spacer" />
            <button className="btn sm ghost" onClick={() => move(p)}>{"Move to another name"}</button>
            <button className="btn sm danger" onClick={() => forget(p)}>{"Delete money data"}</button></div></td></tr>])}</tbody></table></div>
        : find ? <p className="small muted">{"Nothing found. Try another word."}</p> : <p className="small muted">{"Nobody has credits yet."}</p>}
      {d.total > d.players.length && <p className="small muted" style={{ margin: "6px 0 0" }}>{`Showing ${d.players.length} of ${d.total} players. Search by name to find the others.`}</p>}
    </>}
    {canEdit && <div className="row" style={{ gap: 6, marginTop: 10, flexWrap: "wrap" }}>
      {/* a player who isn't in the list yet (nothing earned) can still be given credits or a car */}
      <button className="btn sm ghost" onClick={() => someone(give)}>{"Give credits"}</button>
      <button className="btn sm ghost" onClick={() => someone(car)}>{"Give a car"}</button></div>}
    {/* 1.26: what changes every player is red, asks first, and sits apart in its own closed part */}
    {canEdit && <details className="small" style={{ marginTop: 10 }}><summary>{"Reset for all players"}</summary>
      <div className="row" style={{ gap: 6, marginTop: 8, flexWrap: "wrap" }}>
        <button className="btn sm danger" onClick={() => reset("credits", "Reset the credits of every player to zero?", "Reset everyone's credits")}>{"Reset everyone's credits"}</button>
        <button className="btn sm danger" onClick={() => reset("cars", "Remove the unlocked cars of every player?", "Remove everyone's unlocked cars")}>{"Remove everyone's unlocked cars"}</button>
        {lk && <button className="btn sm danger" onClick={() => reset("looks", "Remove the titles and name colours of every player?", "Remove everyone's titles and colours")}>{"Remove everyone's titles and colours"}</button>}
        <button className="btn sm danger" onClick={() => reset("all", "Reset the credits, unlocked cars, titles and name colours of every player?", "Reset everything")}>{"Reset everything"}</button></div></details>}
    {pick && <LookPick p={pick.p} act={pick.act} titles={looks.titles} close={() => setPick(null)} op={op} />}
  </>);
}

function Money({ canEdit }) {
  const [d, again, , err] = useLoad("/api/money");
  const mod = canModerate();
  const [busy, setBusy] = useState(false);
  if (!d) return <CardWait err={err} retry={again} />;
  if (!canEdit && !mod && !d.on && !d.top.length) return null;     // a viewer: nothing to see while it was never used
  const keys = [...MONEY_EARN, ...MONEY_CAPS, ...MONEY_DAILY];
  const save = async () => {
    const body = { on: chk("mo_on"), admins_free: chk("mo_free"), looks: chk("mo_looks"), daily: chk("mo_daily") };
    for (const [k, label] of keys) {
      const el = document.getElementById("mo_" + k), [lo, hi] = d.limits[k];
      if (!inRange(el.value, lo, hi)) { badNumber(el, label, lo, hi); return; }
      body[k] = Number(el.value.trim());
    }
    setBusy(true);
    try { const r = await L.api("/api/money", { json: body }); L.toast(r.note, 6000); again(); } catch (e) { L.toast(e.message, 6000); } finally { setBusy(false); }
  };
  // the money file is damaged: start again from zero (the same as "Reset everything")
  const startAgain = async () => {
    if (!(await askDanger("Start credits again from zero?", "Every player's credits, unlocked cars, titles and name colours are removed. This can't be undone.", "Start again"))) return;
    try { const r = await L.api("/api/money/op", { json: { action: "reset", what: "all" } }); L.toast(r.note, 8000); again(); } catch (e) { L.toast(e.message, 6000); }
  };
  const num = ([k, label]) => <label key={k} className="f" style={{ margin: 0 }}><span>{label}</span>
    <input type="number" id={"mo_" + k} min={d.limits[k][0]} max={d.limits[k][1]} inputMode="numeric" defaultValue={d.cfg[k]} /></label>;
  const priced = d.catalog.filter(x => x.price > 0).length;
  // the boxes are drawn again only when the saved settings (or prices) change, so a change to a player
  // (which reloads this card) doesn't throw away what is being typed; saving the prices leaves the settings boxes alone
  // (the same for the title list and the colour prices, which have their own Save buttons)
  const { prices: _p, titles: _t, colours: _c, ...settings } = d.cfg;
  const cfgKey = JSON.stringify(settings), priceKey = JSON.stringify(d.catalog.map(x => [x.jbm, x.price, x.blocked]));
  const titles = d.cfg.titles || [], used = Object.keys(d.looks_owned || {}).length > 0;
  const tSale = titles.filter(t => t.price > 0 && !t.problem).length, cSale = Object.values(d.cfg.colours || {}).filter(v => v > 0).length;
  // viewers and moderators see the list once there is something in it; admins always
  const showLooks = canEdit || titles.some(t => !t.problem) || cSale > 0;
  const selling = d.on && d.cfg.looks;      // off: the game sells and shows nothing, so nothing is "for sale"
  return (<div className="card">
    <Head title="Credits and garage" pill={d.on ? "On" : "Off"} on={d.on} />
    <p className="small muted">{"Players earn credits for driving and for games, and spend them to unlock the cars you put a price on. Off: nothing is earned and no car is locked. Credits are kept."}</p>
    {mod && d.damaged && <Warn>{"The money file on this server is damaged, so credits are paused. Restore a backup, or start again from zero."}
      {canEdit && <>{" "}<button className="btn sm danger" onClick={startAgain}>{"Start again"}</button></>}</Warn>}
    {mod && (d.unsaved || []).length > 0 && <NoSave text="EasyServer can't save the credits right now: what players earn or buy now is lost when the server restarts." files={d.unsaved} />}
    {mod && d.damaged_looks && <Warn>{"The titles file is damaged, so credits are paused. Remove everyone's titles and colours to start it again."}</Warn>}
    {mod && d.no_free_car && <Warn>{"Every car has a price. Leave at least one free, or new players can't drive."}</Warn>}
    {mod && d.pending > 0 && <p className="small">{waitingText(d.pending)}</p>}
    {canEdit && !d.plugin && <p className="small" style={{ color: "var(--warn-ink)" }}>{"The EasyServer plugin isn't on this server yet - run the installer again."}</p>}
    {canEdit && <div key={cfgKey}>
      <Toggle id="mo_on" on={d.on} title="Players earn credits and unlock cars">{"Guests never earn credits and can only drive free cars."}</Toggle>
      <h3 className="ph">{"How players earn"}</h3>
      <div className="grid g3" style={{ gap: 10 }}>{MONEY_EARN.map(num)}</div>
      <p className="small muted" style={{ margin: "8px 0 0" }}>{"Drift scores, speed traps and solo laps never pay credits, because they are easy to fake or repeat."}{" "}{"The one exception is the track of the week's weekly prizes, when it is on."}</p>
      <h3 className="ph">{"Daily limits"}</h3>
      <div className="grid g2" style={{ gap: 10 }}>{MONEY_CAPS.map(num)}</div>
      <p className="small muted" style={{ margin: "8px 0 0" }}>{"0 means no limit. A limit is safer - players with a modified game can fake driving."}</p>
      <h3 className="ph">{"Daily reward"}</h3>
      <Toggle id="mo_daily" on={d.cfg.daily} title="Give a daily reward">{"Players get credits once a day, after 5 minutes of driving. Guests never get it."}</Toggle>
      <div className="grid g3" style={{ gap: 10 }}>{MONEY_DAILY.map(num)}</div>
      <p className="small muted" style={{ margin: "8px 0 0" }}>{dailyText(d.cfg)}</p>
      <p className="small muted" style={{ margin: "4px 0 0" }}>{"A new day starts at midnight on the game server's clock. Missing a day starts the streak again."}</p>
      <Toggle id="mo_free" on={d.cfg.admins_free} title="Admins can drive every car" />
      <Toggle id="mo_looks" on={d.cfg.looks} title="Sell titles and name colours">{"Players buy a title shown before their name in the chat, and a colour for their name. Only while credits are on. Guests never get them."}</Toggle>
      <div className="row" style={{ marginTop: 8 }}><span className="spacer" /><button className="btn primary sm" disabled={busy} onClick={save}>{"Save settings"}</button></div>
    </div>}
    {canEdit && <details className="small" style={{ marginTop: 10 }}><summary>{"Car prices"}<span className="muted">{" · "}{priced === 1 ? "1 car has a price" : `${priced} cars have a price`}</span></summary>
      <MoneyPrices key={priceKey} d={d} again={again} /></details>}
    {showLooks && <details className="small" style={{ marginTop: 10 }}><summary>{"Titles and name colours"}{selling ? <span className="muted">{" · "}{titlesForSale(tSale)}{" · "}{coloursForSale(cSale)}</span>
      : <span className="muted">{" · "}{"Off"}</span>}</summary>
      <MoneyLooks d={d} canEdit={canEdit} again={again} /></details>}
    <div className="grid g2" style={{ gap: 12, marginTop: 12, alignItems: "start" }}>
      <Board title="Most credits" rows={d.top.map(r => ({ name: r.name, n: r.balance.toLocaleString() }))} unit="Credits" empty="Nobody has credits yet." /></div>
    {mod && <MoneyPlayers canEdit={canEdit} changed={again} looks={{ on: d.cfg.looks, titles, used, damaged: d.damaged_looks }} cars={d.catalog || []}
      amountMax={(d.limits && d.limits.amount && d.limits.amount[1]) || 1000000} />}
  </div>);
}

/* ================================================================== track of the week */
// The settings in totw.txt (the dashboard picks the track every Monday); the boards and the past weeks come from
// totw.tsv and totwpast.tsv, which only the plugin writes. GET /api/totw sends everything this card shows.
const TOTW_MAPS = [["prefer", "The map the server is on (any installed map when it has no track)"], ["current", "Only the map the server is on"],
  ["any", "Any installed map"]];
const TOTW_REMIND = [[0, "Never"], [30, "Every 30 minutes"], [60, "Every hour"], [120, "Every 2 hours"]];
const TOTW_PRIZES = [["first", "Prize for 1st place (credits)"], ["second", "Prize for 2nd place (credits)"], ["third", "Prize for 3rd place (credits)"]];
const driversText = n => n === 1 ? "1 driver" : `${n} drivers`;
// a week key ("2026-11-30") and a unix time as a short date in the browser's language
const totwDay = s => L.fmtDay(s);
const totwEnds = t => { const x = new Date((t - 1) * 1000); return L.fmtDay(`${x.getFullYear()}-${x.getMonth() + 1}-${x.getDate()}`, { year: false, weekday: true }); };
// a board's name: "All cars", a built-in class (translated) or an owner's own class (as written)
const TotwBoardName = ({ b }) => b.cls === "all" ? <span>{"All cars"}</span> : <ClassName id={b.cls} name={b.name} />;

// The settings: on/off, the three prizes, the fewest drivers, which maps, the reminders, Discord and the public page.
function TotwSettings({ d, again }) {
  const [busy, setBusy] = useState(false);
  const save = async () => {
    const body = { on: chk("tw_on"), discord: chk("tw_discord"), public: chk("tw_public") };
    for (const [k, lo, hi] of [["first", 0, 1000], ["second", 0, 1000], ["third", 0, 1000], ["min", 2, 20]]) {
      const el = document.getElementById("tw_" + k), label = (TOTW_PRIZES.find(x => x[0] === k) || [k, "Fewest drivers for prizes"])[1];
      if (!inRange(el.value, lo, hi)) { badNumber(el, label, lo, hi); return; }
      body[k] = Number(el.value.trim());
    }
    body.maps = document.getElementById("tw_maps").value;
    body.remind = Number(document.getElementById("tw_remind").value);
    setBusy(true);
    try { const r = await L.api("/api/totw", { json: body }); L.toast(r.note, 8000); again(); } catch (e) { L.toast(e.message, 6000); } finally { setBusy(false); }
  };
  return (<div>
    <Toggle id="tw_on" on={d.cfg.on} title="Pick a track of the week">{"Guests never take part."}</Toggle>
    <div className="grid g3" style={{ gap: 10, marginTop: 6 }}>{TOTW_PRIZES.map(([k, label]) => <label key={k} className="f" style={{ margin: 0 }}><span>{label}</span>
      <input type="number" id={"tw_" + k} min={0} max={1000} inputMode="numeric" defaultValue={d.cfg[k]} /></label>)}</div>
    <div className="grid g3" style={{ gap: 10, marginTop: 10 }}>
      <label className="f" style={{ margin: 0 }}><span>{"Fewest drivers for prizes"}</span>
        <input type="number" id="tw_min" min={2} max={20} inputMode="numeric" defaultValue={d.cfg.min} /></label>
      <label className="f" style={{ margin: 0 }}><span>{"Which maps"}</span>
        <select id="tw_maps" defaultValue={d.cfg.maps}>{TOTW_MAPS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></label>
      <label className="f" style={{ margin: 0 }}><span>{"Remind players in the chat"}</span>
        <select id="tw_remind" defaultValue={d.cfg.remind}>{TOTW_REMIND.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</select></label></div>
    <label className="toggle"><input type="checkbox" id="tw_discord" defaultChecked={!!d.cfg.discord} disabled={!d.webhook} />
      <span><b>{"Post the start, the halfway standings and the results to Discord"}</b>{!d.webhook && <small>{"Set up the Discord webhook first (Settings → Discord)"}</small>}</span></label>
    <Toggle id="tw_public" on={d.cfg.public} title="Show it on the public leaderboard">{"Only players with a public page are named."}</Toggle>
    {d.credits ? <p className="small muted" style={{ margin: "8px 0 0" }}>{"Prizes are paid in credits, outside the daily limits."}{" "}{`At most ${d.week_max.toLocaleString()} credits a week from the track of the week.`}</p>
      : <p className="small" style={{ margin: "8px 0 0", color: "var(--warn-ink)" }}>{"Credits are off, so the track of the week pays nothing. Winners still get the badge."}</p>}
    <p className="small muted" style={{ margin: "4px 0 0" }}>{"Lap times come from the players' own games. Laps where the car's clock ran slow, or that are faster than any car, don't count - but a modified game can still fake a time."}</p>
    <div className="row" style={{ marginTop: 8 }}><span className="spacer" /><button className="btn primary sm" disabled={busy} onClick={save}>{"Save"}</button></div>
  </div>);
}

// One board of this week: Place / Driver / Time / Car, with "Remove" for admins.
function TotwBoard({ b, min, remove }) {
  return (<div className="card tight" style={{ overflowX: "auto" }}>
    <table><thead><tr><th colSpan={remove ? 5 : 4}><TotwBoardName b={b} /><span className="muted small" style={{ fontWeight: 400 }}>{" · "}{driversText(b.drivers)}</span></th></tr>
      <tr><th className="small muted">{"Place"}</th><th className="small muted">{"Driver"}</th><th className="small muted">{"Time"}</th><th className="small muted">{"Car"}</th>{remove && <th />}</tr></thead><tbody>
      {b.rows.map(r => <tr key={r.name}><td className="num muted" style={{ width: 34 }}>{r.place <= 3 ? MEDAL[r.place - 1] : r.place}</td><td><Who name={r.name} /></td>
        <td className="num mono">{r.time}</td><td className="small mono" data-notr>{r.car}</td>
        {remove && <td className="num"><button className="btn sm ghost" aria-label={`Remove ${r.name}'s laps from this week`} onClick={() => remove(r.name)}>{"Remove"}</button></td>}</tr>)}
      {b.drivers < min && <tr><td colSpan={remove ? 5 : 4} className="small muted">{`Prizes need at least ${min} drivers.`}</td></tr>}</tbody></table></div>);
}

function TrackOfWeek({ canEdit }) {
  const [d, again, , err] = useLoad("/api/totw");
  const mod = canModerate();
  const [busy, setBusy] = useState(false);
  if (!d) return <CardWait err={err} retry={again} />;
  if (!canEdit && !mod && !d.on && !d.history.length) return null;     // a viewer: nothing to see while it was never used
  // q: the question to ask first ({ title, text, ok }), red when it can't be undone
  const send = async (url, body, q) => {
    if (q && !(await ask({ ...q, danger: true }))) return;
    setBusy(true);
    try { const r = await L.api(url, { json: body }); L.toast(r.note, 8000); again(); } catch (e) { L.toast(e.message, 6000); } finally { setBusy(false); }
  };
  const w = d.week, t = w.track;
  const playable = d.tracks.filter(x => x.installed && x.long_enough);
  const pickable = playable.filter(x => !x.never);
  const startAgain = () => send("/api/totw/reset", {}, { title: "Start the track of the week again from zero?", text: "This week's laps on this server are lost.", ok: "Start again" });
  const remove = name => send("/api/totw/remove", { name }, { title: `Take ${name}'s laps off this week's board?`, text: "Their new laps this week won't count either.", ok: "Remove" });
  const switchMap = () => send("/api/map", { map: t.map }, { title: "Switch the map now?", text: "The server restarts and everyone has to rejoin.", ok: "Switch the map" });
  const pickAgain = () => send("/api/totw/pick", { action: "again" }, { title: "Pick another track for this week?", text: "The laps set on this week's track so far are lost.", ok: "Pick another track" });
  const pinNext = e => { const id = e.target.value; send("/api/totw/pick", id ? { action: "next", id } : { action: "unpin" }); };
  const never = (x, on) => send("/api/totw/pick", { action: on ? "never" : "allow", id: x.id });
  // the settings boxes are drawn again only when the saved settings change, so a reload doesn't throw away typing
  const cfgKey = JSON.stringify(d.cfg);
  const noTracks = d.tracks.length === 0;
  return (<div className="card">
    <Head title="Track of the week" pill={d.on ? "On" : "Off"} on={d.on} />
    <p className="small muted">{"Every Monday the server picks one of your race tracks. The best lap by Sunday night wins credits and a badge - one winner per car class when car classes are on. Off: nothing is picked, counted or saved."}</p>
    {mod && d.damaged && <Warn>{"The track of the week file on this server is damaged, so the track of the week is paused."}
      {canEdit && <>{" "}<button className="btn sm danger" disabled={busy} onClick={startAgain}>{"Start again"}</button></>}</Warn>}
    {mod && (d.unsaved || []).length > 0 && <NoSave text="EasyServer can't save the track of the week right now: laps set now are lost when the server restarts." files={d.unsaved} />}
    {mod && !d.plugin && <p className="small" style={{ color: "var(--warn-ink)" }}>{"The EasyServer plugin isn't on this server yet - run the installer again."}</p>}
    {mod && (d.on || canEdit) && !d.laps_on && <Warn>{"Lap times are off, so no lap can count. Switch them on in Lap times above."}</Warn>}
    {mod && (d.on || canEdit) && noTracks && <Warn>{"There are no race tracks on this server yet. Admins make one in the game with /track new and a name."}</Warn>}
    {mod && (d.on || canEdit) && !noTracks && !playable.length && <Warn>{"None of your tracks is on a map this server can play."}</Warn>}
    {canEdit && <TotwSettings key={cfgKey} d={d} again={again} />}
    {(d.on || w.started) && <>
      <h3 className="ph">{"This week"}</h3>
      {t ? <div>
        <div className="row" style={{ gap: 8, alignItems: "baseline" }}><b className="mono" data-notr>{t.name}</b>
          <span className="small muted">{t.map ? `Map: ${t.map}` : ""}{t.map && w.ends ? " · " : ""}{w.ends ? `Ends ${totwEnds(w.ends)}` : ""}</span>
          <span className="spacer" />
          {canEdit && d.on && w.current && <button className="btn sm" disabled={busy} onClick={pickAgain}>{"Pick another track"}</button>}</div>
        {w.key && !w.current && <p className="small muted" style={{ margin: "4px 0 0" }}>{`Week of ${totwDay(w.key)}`}</p>}
        {!w.map_now && t.map && <p className="small" style={{ margin: "6px 0 0" }}>{"Not the map the server is on now."}
          {d.can_map && d.tracks.some(x => x.id === t.id && x.installed) && <>{" "}<button className="btn sm" disabled={busy} onClick={switchMap}>{"Switch to this map"}</button></>}</p>}
        {!w.started && d.on && <p className="small muted" style={{ margin: "6px 0 0" }}>{"The game starts this week's board while the server is running."}</p>}
        {w.started && (w.boards.length ? <div className="grid g2" style={{ gap: 12, marginTop: 10, alignItems: "start" }}>
          {w.boards.map(b => <TotwBoard key={b.cls} b={b} min={d.cfg.min} remove={canEdit && d.on ? remove : null} />)}</div>
          : <p className="small muted" style={{ margin: "6px 0 0" }}>{"No laps yet."}</p>)}
      </div> : <p className="small muted" style={{ margin: 0 }}>{w.key && w.current ? "No track this week: none of your tracks is on a map this server can play." : "Nothing is picked yet. The track is picked on Monday."}</p>}</>}
    {d.on && !noTracks && <>
      <h3 className="ph">{"Next week"}</h3>
      <div className="row" style={{ gap: 8 }}>
        <span className="small">{d.next ? <b className="mono" data-notr>{d.next.name}</b> : <span className="muted">{"None of your tracks is on a map this server can play."}</span>}
          {d.next && d.next.map && <span className="muted">{" · "}{`Map: ${d.next.map}`}</span>}</span>
        <span className="spacer" />
        {canEdit && <label className="small row" style={{ gap: 6 }}><span>{"Use next week"}</span>
          <select id="tw_next" value={d.cfg.pin && pickable.some(x => x.id === d.cfg.pin) ? d.cfg.pin : ""} disabled={busy} onChange={pinNext} style={{ width: "auto", maxWidth: 220 }}>
            <option value="">{"Picked by the server"}</option>
            {pickable.map(x => <option key={x.id} value={x.id} data-notr>{x.name}</option>)}</select></label>}</div></>}
    {canEdit && !noTracks && <details className="small" style={{ marginTop: 10 }}><summary>{"Tracks"}</summary>
      <div className="card tight" style={{ marginTop: 8, overflowX: "auto" }}><table><thead><tr><th>{"Track"}</th><th>{"Map"}</th><th>{"Never pick"}</th></tr></thead><tbody>
        {d.tracks.map(x => <tr key={x.id}><td><span className="mono" data-notr>{x.name}</span>
          {!x.installed && <>{" "}<span className="pill"><span className="dot" />{"Not installed"}</span></>}
          {x.installed && !x.long_enough && <>{" "}<span className="pill"><span className="dot" />{"Too short"}</span></>}</td>
          <td className="mono small">{x.map}</td>
          <td><input type="checkbox" checked={x.never} disabled={busy || !d.on} aria-label="Never pick" onChange={e => never(x, e.target.checked)} /></td></tr>)}
      </tbody></table></div>
      <p className="small muted" style={{ margin: "6px 0 0" }}>{"A track on a map that isn't installed, or shorter than 200 m, is never picked."}</p></details>}
    {d.history.length > 0 && <>
      <h3 className="ph">{"Past weeks"}</h3>
      <div className="grid g2" style={{ gap: 12, alignItems: "start" }}>
        <div>{d.history.map(h => <div key={h.week} className="card tight" style={{ marginBottom: 10, padding: "10px 14px", overflowX: "auto" }}>
          <div><b>{`Week of ${totwDay(h.week)}`}</b>{" · "}<span className="mono" data-notr>{h.name}</span></div>
          {h.late && <div className="small muted">{"No prizes: the server was off when the week ended."}</div>}
          {h.boards.map(b => <div key={b.cls} className="small" style={{ marginTop: 4 }}><TotwBoardName b={b} />{": "}
            {b.rows.length ? b.rows.map((r, i) => <span key={r.place}>{i > 0 && " · "}{MEDAL[r.place - 1] || r.place}{" "}<Who name={r.name} bold={r.place === 1} />{" "}
              <span className="mono">{r.time}</span>{r.reward > 0 && <span className="muted">{" "}{`${r.reward.toLocaleString()} credits`}</span>}</span>)
              : <span className="muted">{"Too few drivers for prizes."}</span>}</div>)}</div>)}</div>
        <Board title="Most weekly wins" rows={d.wins_top} unit="" empty="Nobody has won a week yet." /></div></>}
  </div>);
}

/* ================================================================== daily and weekly challenges */
// The settings in challenges.txt (the plugin's G.chal.readCfg); today's and this week's picks come from
// challenges.tsv, which only the plugin writes.
const finishedText = n => n === 1 ? "1 player finished" : `${n} players finished`;
const CHAL_SHOWN = 20;                     // names under each challenge; the rest are counted

// One period's challenges ("Today" or "This week") with who finished them.
function ChalPeriod({ title, p, credits, none }) {
  return (<div className="card tight">
    <table><thead><tr><th colSpan={2}>{title}</th></tr></thead><tbody>
      {p.picks.length ? p.picks.map(pk => <tr key={pk.id}><td>
        <b>{chalTitle(pk.kind, pk.target)}</b>
        <div className="small muted">{pk.n_done ? finishedText(pk.n_done) : "Nobody has finished it yet."}</div>
        {pk.done.length > 0 && <div className="small" style={{ overflowWrap: "anywhere" }}>
          {/* the names in .mono (never translated); "+{n} more" outside it, so it is */}
          <span className="mono">{pk.done.slice(0, CHAL_SHOWN).map((n, i) => <span key={n}>{i > 0 && ", "}<Who name={n} bold={false} /></span>)}</span>
          {pk.n_done > CHAL_SHOWN && <span className="muted">{" "}{`+${pk.n_done - CHAL_SHOWN} more`}</span>}</div>}</td>
        <td className="num small muted" style={{ whiteSpace: "nowrap", verticalAlign: "top" }}>{credits && pk.reward > 0 ? `${pk.reward.toLocaleString()} credits` : ""}</td></tr>)
        : <tr><td colSpan={2} className="small muted">{none}</td></tr>}</tbody></table></div>);
}

// The settings: on/off, how many, the admins' games rule and every challenge's on/off, target and reward.
function ChalSettings({ d, again }) {
  const [items, setItems] = useState(() => Object.fromEntries(d.catalog.map(c => {
    const it = d.cfg.items[c.id] || {};
    return [c.id, { on: it.on !== false, target: String(it.target ?? c.default_target), reward: String(it.reward ?? c.default_reward) }];
  })));
  const [busy, setBusy] = useState(false);
  const set = (id, k, v) => setItems(o => ({ ...o, [id]: { ...o[id], [k]: v } }));
  const whole = (t, lo, hi) => /^\d{1,7}$/.test(t.trim()) && Number(t) >= lo && Number(t) <= hi;
  const save = async () => {
    const body = { on: chk("ch_on"), count: chk("ch_admins") ? "admins" : "all", items: {} };
    for (const [k, label] of [["daily", "Challenges per day"], ["weekly", "Challenges per week"]]) {
      const el = document.getElementById("ch_" + k);
      if (!whole(el.value, 1, 3)) { badNumber(el, label, 1, 3); return; }
      body[k] = Number(el.value);
    }
    for (const c of d.catalog) {
      const it = items[c.id], t = Number(it.target);
      for (const [k, [lo, hi], word] of [["target", c.target, "Target"], ["reward", c.reward, "Reward (credits)"]]) {
        if (!whole(it[k], lo, hi)) {
          badNumber(document.getElementById(`ch_${k}_${c.id}`), `${chalTitle(c.kind, Number.isInteger(t) && t > 0 ? t : c.default_target)} - ${word}`, lo, hi);
          return;
        }
      }
      body.items[c.id] = { on: it.on, target: Number(it.target), reward: Number(it.reward) };
    }
    setBusy(true);
    try { const r = await L.api("/api/challenges", { json: body }); L.toast(r.note, 8000); again(); } catch (e) { L.toast(e.message, 6000); } finally { setBusy(false); }
  };
  const rows = per => d.catalog.filter(c => c.period === per).map(c => {
    const it = items[c.id], t = Number(it.target);
    return <tr key={c.id}>
      <td style={{ width: 30 }}><input type="checkbox" id={"ch_item_" + c.id} checked={it.on} onChange={e => set(c.id, "on", e.target.checked)}
        aria-label={chalTitle(c.kind, Number.isInteger(t) && t > 0 ? t : c.default_target)} /></td>
      <td><label htmlFor={"ch_item_" + c.id} className={it.on ? "" : "muted"}>{chalTitle(c.kind, Number.isInteger(t) && t > 0 ? t : c.default_target)}</label></td>
      <td style={{ width: 96 }}><input type="number" id={"ch_target_" + c.id} min={c.target[0]} max={c.target[1]} inputMode="numeric" aria-label="Target"
        value={it.target} onChange={e => set(c.id, "target", e.target.value)} /></td>
      <td style={{ width: 100 }}><input type="number" id={"ch_reward_" + c.id} min={c.reward[0]} max={c.reward[1]} inputMode="numeric" aria-label="Reward (credits)"
        value={it.reward} onChange={e => set(c.id, "reward", e.target.value)} /></td></tr>;
  });
  const head = title => <tr><th colSpan={2}>{title}</th><th>{"Target"}</th><th>{"Reward (credits)"}</th></tr>;
  return (<div>
    <Toggle id="ch_on" on={d.cfg.on} title="Players do challenges">{"Guests never take part."}</Toggle>
    <div className="grid g2" style={{ gap: 10, marginTop: 6 }}>
      <label className="f" style={{ margin: 0 }}><span>{"Challenges per day"}</span>
        <select id="ch_daily" defaultValue={String(d.cfg.daily)}>{[1, 2, 3].map(n => <option key={n} value={n}>{n}</option>)}</select></label>
      <label className="f" style={{ margin: 0 }}><span>{"Challenges per week"}</span>
        <select id="ch_weekly" defaultValue={String(d.cfg.weekly)}>{[1, 2, 3].map(n => <option key={n} value={n}>{n}</option>)}</select></label></div>
    <Toggle id="ch_admins" on={d.cfg.count === "admins"} title="Only games started by an admin count">{"Distance and deliveries always count."}</Toggle>
    {!d.credits && <p className="small" style={{ margin: "8px 0 0", color: "var(--warn-ink)" }}>{"Credits are off, so challenges pay nothing. They still count, and give badges."}</p>}
    <div className="card tight" style={{ marginTop: 8, overflowX: "auto" }}><table><tbody>
      {head("Daily")}{rows("d")}{head("Weekly")}{rows("w")}</tbody></table></div>
    <p className="small muted" style={{ margin: "8px 0 0" }}>{"New targets and rewards apply from the next day or week."}</p>
    {d.credits && <p className="small muted" style={{ margin: "4px 0 0" }}>{`At most ${d.week_max.toLocaleString()} credits a week per player from challenges.`}{" "}{"Challenge rewards don't count toward the daily limits."}</p>}
    <p className="small muted" style={{ margin: "4px 0 0" }}>{"Distance comes from the players' own games, so a modified game can fake it."}</p>
    <div className="row" style={{ marginTop: 8 }}><span className="spacer" /><button className="btn primary sm" disabled={busy} onClick={save}>{"Save"}</button></div>
  </div>);
}

function Challenges({ canEdit }) {
  const [d, again, , err] = useLoad("/api/challenges");
  const mod = canModerate();
  if (!d) return <CardWait err={err} retry={again} />;
  if (!canEdit && !mod && !d.on && !d.recent.length) return null;     // a viewer: nothing to see while it was never used
  const startAgain = async () => {
    if (!(await askDanger("Start challenges again from zero?", "Everyone's progress and totals on this server are lost.", "Start again"))) return;
    try { const r = await L.api("/api/challenges/reset", { json: {} }); L.toast(r.note, 8000); again(); } catch (e) { L.toast(e.message, 6000); }
  };
  // a period is shown while challenges are on, or while its picks are still the current ones (switched off today)
  const showDay = d.day.key && d.day.current && (d.on || d.day.picks.some(p => p.n_done > 0));
  const showWeek = d.week.key && d.week.current && (d.on || d.week.picks.some(p => p.n_done > 0));
  // the settings boxes are drawn again only when the saved settings change, so a reload doesn't throw away typing
  const cfgKey = JSON.stringify(d.cfg);
  return (<div className="card">
    <Head title="Daily and weekly challenges" pill={d.on ? "On" : "Off"} on={d.on} />
    <p className="small muted">{"Players get a few challenges each day and each week, like driving a distance or winning races. They are paid in credits when credits are on. Off: nothing is counted or saved."}</p>
    {mod && d.damaged && <Warn>{"The challenges file on this server is damaged, so challenges are paused."}
      {canEdit && <>{" "}<button className="btn sm danger" onClick={startAgain}>{"Start again"}</button></>}</Warn>}
    {mod && (d.unsaved || []).length > 0 && <NoSave text="EasyServer can't save the challenges right now: progress made now is lost when the server restarts." files={d.unsaved} />}
    {canEdit && !d.plugin && <p className="small" style={{ color: "var(--warn-ink)" }}>{"The EasyServer plugin isn't on this server yet - run the installer again."}</p>}
    {canEdit && <ChalSettings key={cfgKey} d={d} again={again} />}
    {(showDay || showWeek) && <div className="grid g2" style={{ gap: 12, marginTop: 12, alignItems: "start" }}>
      {showDay && <ChalPeriod title="Today" p={d.day} credits={d.credits} none="No challenges today - the games they need are turned off." />}
      {showWeek && <ChalPeriod title="This week" p={d.week} credits={d.credits} none="No challenges this week - the games they need are turned off." />}</div>}
    {d.on && !d.damaged && !showDay && !showWeek && <p className="small muted" style={{ marginTop: 12 }}>{"The game picks the challenges while the server is running."}</p>}
    <div className="grid g2" style={{ gap: 12, marginTop: 12, alignItems: "start" }}>
      <div className="card tight"><table><thead><tr><th colSpan={3}>{"Last 7 days"}</th></tr></thead><tbody>
        {d.recent.length ? d.recent.map((r, i) => <tr key={i}><td><Who name={r.name} /></td><td className="small">{chalTitle(r.kind, r.goal)}</td>
          <td className="num small muted" style={{ whiteSpace: "nowrap" }}>{L.ago(r.t)}</td></tr>)
          : <tr><td colSpan={3} className="small muted">{"Nobody has completed a challenge in the last 7 days."}</td></tr>}</tbody></table></div>
      <Board title="Most challenges completed" rows={d.top} unit="" empty="Nobody has completed a challenge yet." /></div>
  </div>);
}

/* ================================================================== delivery jobs */
// The settings and the places made here are in jobs.txt (the plugin's G.job.readCfg). Places made in the game are in
// jobplaces.tsv and the delivery counts in jobs.tsv, which only the plugin writes.
const placesText = n => n === 1 ? "1 place" : `${n} places`;
const JOB_NUMS = [["rate", "Credits per km", "0 means no pay per km: only the least pay is paid."], ["min_pay", "Least pay per delivery", "0 means no minimum."],
  ["max_pay", "Most pay per delivery", "0 means no maximum of its own - the daily limit for games still applies."],
  ["min_m", "Shortest delivery (m)"], ["mins_km", "Minutes allowed per km"]];

// The settings: on/off, the pay, the distances, the time, the arrival radius and the command.
function JobSettings({ d, again }) {
  const [busy, setBusy] = useState(false);
  const save = async () => {
    const body = { on: chk("jb_on"), radius: Number(document.getElementById("jb_radius").value), cmd: chk("jb_cmd") ? "delivery" : "job" };
    for (const [k, label] of JOB_NUMS) {
      const el = document.getElementById("jb_" + k), [lo, hi] = d.limits[k];
      if (!inRange(el.value, lo, hi)) { badNumber(el, label, lo, hi); return; }
      body[k] = Number(el.value.trim());
    }
    if (body.max_pay > 0 && body.min_pay > body.max_pay) {
      L.toast("The least pay can't be more than the most pay.", 6000); document.getElementById("jb_min_pay").focus(); return;
    }
    setBusy(true);
    try { const r = await L.api("/api/jobs", { json: body }); L.toast(r.note, 8000); again(); } catch (e) { L.toast(e.message, 6000); } finally { setBusy(false); }
  };
  const num = ([k, label, hint]) => <label key={k} className="f" style={{ margin: 0 }}><span>{label}</span>
    <input type="number" id={"jb_" + k} min={d.limits[k][0]} max={d.limits[k][1]} inputMode="numeric" defaultValue={d.cfg[k]} />{hint && <small>{hint}</small>}</label>;
  return (<div>
    <Toggle id="jb_on" on={d.cfg.on} title="Players can take delivery jobs">{"Guests never take part."}</Toggle>
    <div className="grid g3" style={{ gap: 10, marginTop: 6 }}>{JOB_NUMS.map(num)}
      <label className="f" style={{ margin: 0 }}><span>{"Arrived within"}</span>
        <select id="jb_radius" defaultValue={d.cfg.radius}>{d.radii.map(m => <option key={m} value={m}>{`${m} m`}</option>)}</select></label></div>
    <p className="small muted" style={{ margin: "8px 0 0" }}>{"Pay is the straight-line distance between the two places. It counts toward the daily limit for games."}</p>
    <Toggle id="jb_cmd" on={d.cfg.cmd === "delivery"} title="Only use /delivery">{"Turn this on if another plugin already uses /job."}</Toggle>
    <p className="small muted" style={{ margin: "4px 0 0" }}>{"Positions come from the players' own games, so a modified game can fake a delivery. The daily limit for games keeps that small."}</p>
    <div className="row" style={{ marginTop: 8 }}><span className="spacer" /><button className="btn primary sm" disabled={busy} onClick={save}>{"Save"}</button></div>
  </div>);
}

// "Add a place where a player's car is". While it is open it asks the live map for positions every 2 seconds, so
// the plugin (which looks at livemap.txt every 3 seconds) has written a fresh livemap.json when "Add place" is pressed.
function JobAddPlace({ online, act, busy }) {
  const [name, setName] = useState(""), [player, setPlayer] = useState("");
  useEffect(() => {
    let stop = false, timer;
    const poll = async () => {
      if (!document.hidden) { try { await L.api("/api/livemap"); } catch (e) { /* the add answers with its own sentence */ } }
      if (!stop) timer = setTimeout(poll, 2000);
    };
    poll();
    return () => { stop = true; clearTimeout(timer); };
  }, []);
  if (!online.length) return <p className="small muted" style={{ margin: "8px 0 0" }}>{"Nobody is driving right now - a place goes where a player's car is."}</p>;
  const add = async () => {
    if (!name.trim()) { L.toast("Give the place a name", 6000); document.getElementById("jb_pname").focus(); return; }
    if (!player) { L.toast("Pick a player who is driving now", 6000); document.getElementById("jb_player").focus(); return; }
    if (await act({ action: "add", name: name.trim(), player })) setName("");
  };
  return (<div className="row" style={{ gap: 8, marginTop: 8, alignItems: "flex-end" }}>
    <label className="f" style={{ margin: 0, flex: 1, minWidth: 140 }}><span>{"Name"}</span>
      <input type="text" id="jb_pname" maxLength={32} value={name} onChange={e => setName(e.target.value)} /></label>
    <label className="f" style={{ margin: 0, flex: 1, minWidth: 140 }}><span>{"Player whose car marks the spot"}</span>
      <select id="jb_player" value={player} onChange={e => setPlayer(e.target.value)}>
        <option value="">{"Pick a player"}</option>{online.map(n => <option key={n} value={n}>{n}</option>)}</select></label>
    <button className="btn primary sm" disabled={busy} onClick={add}>{"Add place"}</button></div>);
}

// The places: this map's first, then the other maps' (not used while another map is on).
function JobPlaces({ d, canEdit, again }) {
  const [open, setOpen] = useState(false), [busy, setBusy] = useState(false);
  const act = async body => {
    setBusy(true);
    try { const r = await L.api("/api/jobs/place", { json: body }); L.toast(r.note, 6000); again(); return true; }
    catch (e) { L.toast(e.message, 8000); return false; } finally { setBusy(false); }
  };
  const rename = async p => {
    const n = await askText({ title: `Rename ${p.name}`, label: "New name for the place", value: p.name, maxLength: 32, ok: "Rename" });
    if (n && n !== p.name) act({ action: "rename", id: p.id, name: n });
  };
  const del = async p => { if (await askDanger(`Delete the place ${p.name}?`, "Jobs going there are cancelled. This can't be undone.", "Delete")) act({ action: "delete", id: p.id }); };
  const list = [...d.places.filter(p => p.here), ...d.places.filter(p => !p.here)];
  const row = p => <tr key={p.id}>
    <td><span className="mono">{p.name}</span>{!p.on && <>{" "}<span className="pill"><span className="dot" />{"Off"}</span></>}
      {!p.here && <div className="small muted">{p.map_name}{" · "}{"Not used on this map"}</div>}</td>
    <td className="small muted">{p.src === "game" ? `Made in the game by ${p.by}` : "Made on the dashboard"}</td>
    {canEdit && <td className="num"><div className="row" style={{ gap: 6, justifyContent: "flex-end", flexWrap: "nowrap" }}>
      <button className="btn sm ghost" disabled={busy} aria-label={`Rename ${p.name}`} onClick={() => rename(p)}>{"Rename"}</button>
      <button className="btn sm ghost" disabled={busy} aria-label={p.on ? `Turn off ${p.name}` : `Turn on ${p.name}`} onClick={() => act({ action: p.on ? "off" : "on", id: p.id })}>{p.on ? "Turn off" : "Turn on"}</button>
      <button className="btn sm danger" disabled={busy} aria-label={`Delete ${p.name}`} onClick={() => del(p)}>{"Delete"}</button></div></td>}</tr>;
  return (<details className="small" style={{ marginTop: 10 }} onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>{"Places"}<span className="muted">{" · "}{placesText(d.places.length)}</span></summary>
    <p className="small muted" style={{ margin: "6px 0 0" }}>{"Admins add a place in the game with /job place and a name, where their car is. You can also add one here, where a player's car is now."}</p>
    {list.length ? <div className="card tight" style={{ marginTop: 8, overflowX: "auto" }}><table><tbody>{list.map(row)}</tbody></table></div>
      : <p className="small muted" style={{ margin: "8px 0 0" }}>{"No places yet."}</p>}
    {canEdit && open && <JobAddPlace online={d.online} act={act} busy={busy} />}
  </details>);
}

// Moderators and up: who made deliveries that didn't count (a hint, never acted on by itself)
function JobOdd() {
  const [d] = useLoad("/api/jobs/odd");
  const names = d ? Object.entries(d.odd || {}).sort((a, b) => b[1] - a[1]) : [];
  if (!names.length) return null;
  const list = names.map(([n, c]) => `${n} ${c}`).join(", ");
  return <p className="small muted" style={{ margin: "8px 0 0" }}>{`Didn't count (too fast, or not driven): ${list}`}</p>;
}

function DeliveryJobs({ canEdit }) {
  const [d, again, , err] = useLoad("/api/jobs");
  const mod = canModerate();
  if (!d) return <CardWait err={err} retry={again} />;
  if (!canEdit && !mod && !d.on && !d.recent.length) return null;     // a viewer: nothing to see while it was never used
  const startAgain = async () => {
    if (!(await askDanger("Start delivery jobs again from zero?", "Everyone's delivery counts on this server are lost.", "Start again"))) return;
    try { const r = await L.api("/api/jobs/reset", { json: {} }); L.toast(r.note, 8000); again(); } catch (e) { L.toast(e.message, 6000); }
  };
  const here = d.places.filter(p => p.here && p.on).length;
  const unsaved = d.unsaved || [];
  // the settings boxes are drawn again only when the saved settings change, so a reload doesn't throw away typing
  const cfgKey = JSON.stringify(d.cfg);
  return (<div className="card">
    <Head title="Delivery jobs" pill={d.on ? "On" : "Off"} on={d.on} />
    <p className="small muted">{"Players carry cargo between places you mark and get credits by distance. Off: nothing is counted or saved."}</p>
    {mod && d.damaged && <Warn>{"The delivery jobs file on this server is damaged, so jobs are paused."}
      {canEdit && <>{" "}<button className="btn sm danger" onClick={startAgain}>{"Start again"}</button></>}</Warn>}
    {mod && unsaved.includes("jobs.tsv") && <NoSave text="EasyServer can't save the deliveries right now: deliveries made now are lost when the server restarts." files={["jobs.tsv"]} />}
    {mod && unsaved.includes("jobplaces.tsv") && <NoSave text="EasyServer can't save places made in the game right now, so admins can't add or remove places in the game." files={["jobplaces.tsv"]} />}
    {mod && d.game_damaged && <Warn>{"The places file made in the game (jobplaces.tsv) is damaged, so those places aren't used. Places made here still work."}</Warn>}
    {mod && d.on && !d.credits && <Warn>{"Credits are off, so deliveries pay nothing. They still count for challenges and badges."}</Warn>}
    {mod && d.on && d.credits && d.cap_games === 0 && <Warn>{"There's no daily limit for games, so a modified game can fake deliveries without end. Set one under Credits and garage."}</Warn>}
    {mod && d.on && here < 2 && <Warn>{"Mark at least 2 places on this map before players can take jobs."}</Warn>}
    {canEdit && !d.plugin && <p className="small" style={{ color: "var(--warn-ink)" }}>{"The EasyServer plugin isn't on this server yet - run the installer again."}</p>}
    {canEdit && <JobSettings key={cfgKey} d={d} again={again} />}
    {(canEdit || mod || d.places.length > 0) && <JobPlaces d={d} canEdit={canEdit} again={again} />}
    <div className="grid g2" style={{ gap: 12, marginTop: 12, alignItems: "start" }}>
      <div className="card tight" style={{ overflowX: "auto" }}><table><thead><tr><th colSpan={4}>{"Last 7 days"}</th></tr></thead><tbody>
        {d.recent.length ? d.recent.map((r, i) => <tr key={i}><td><Who name={r.name} /></td>
          <td className="small"><span className="mono">{`${r.from} → ${r.to}`}</span><div className="muted">{`${r.km} km`}</div></td>
          <td className="num small muted" style={{ whiteSpace: "nowrap" }}>{r.paid > 0 ? `+${r.paid} credits` : ""}</td>
          <td className="num small muted" style={{ whiteSpace: "nowrap" }}>{L.ago(r.t)}</td></tr>)
          : <tr><td colSpan={4} className="small muted">{"Nobody has made a delivery in the last 7 days."}</td></tr>}</tbody></table></div>
      <Board title="Most deliveries" rows={d.top} unit="" empty="Nobody has made a delivery yet." /></div>
    {mod && <JobOdd />}
  </div>);
}

/* ================================================================== bounties (1.24.0) */
const BOUNTY_NUMS = [["min", "Least bounty (credits)"], ["max", "Most bounty (credits)"], ["fee", "Fee (%)", "The fee leaves the game. The rest comes back to the player if nobody collects it."],
  ["per_placer", "Open bounties per player"], ["per_target", "Open bounties on one player"], ["hours", "Hours before a bounty comes back"],
  ["cap_day", "Most credits one player can collect a day", "0 means no limit."], ["players", "Fewest players in the game (guests don't count)"]];

// The settings: on/off and the eight limits.
function BountySettings({ d, again }) {
  const [busy, setBusy] = useState(false);
  const save = async () => {
    const body = { on: chk("bt_on") };
    for (const [k, label] of BOUNTY_NUMS) {
      const el = document.getElementById("bt_" + k), [lo, hi] = d.limits[k];
      if (!inRange(el.value, lo, hi)) { badNumber(el, label, lo, hi); return; }
      body[k] = Number(el.value.trim());
    }
    if (body.min > body.max) { L.toast("The least bounty can't be more than the most.", 6000); document.getElementById("bt_min").focus(); return; }
    setBusy(true);
    try { const r = await L.api("/api/bounties", { json: body }); L.toast(r.note, 8000); again(); } catch (e) { L.toast(e.message, 6000); } finally { setBusy(false); }
  };
  const num = ([k, label, hint]) => <label key={k} className="f" style={{ margin: 0 }}><span>{label}</span>
    <input type="number" id={"bt_" + k} min={d.limits[k][0]} max={d.limits[k][1]} inputMode="numeric" defaultValue={d.cfg[k]} />{hint && <small>{hint}</small>}</label>;
  return (<div>
    <Toggle id="bt_on" on={d.cfg.on} title="Players can place bounties">{"Guests never take part."}</Toggle>
    <div className="grid g3" style={{ gap: 10, marginTop: 6 }}>{BOUNTY_NUMS.map(num)}</div>
    <p className="small muted" style={{ margin: "8px 0 0" }}>{"Bounties don't make credits: they move them from one player to another. A pair of players can do this once a day, and the daily limit caps what one player collects."}</p>
    <p className="small muted" style={{ margin: "4px 0 0" }}>{"Credits put into bounties show as spent under Credits and garage; collected ones show as earned from games."}</p>
    {d.start > 0 && <p className="small" style={{ margin: "4px 0 0", color: "var(--warn-ink)" }}>{"Starting credits for new players make extra accounts worth more: with bounties on, keep them low."}</p>}
    <div className="row" style={{ marginTop: 8 }}><span className="spacer" /><button className="btn primary sm" disabled={busy} onClick={save}>{"Save"}</button></div>
  </div>);
}

// Moderators and up: who placed a bounty on whom, Remove (the credits go back to the placer) and the last 7 days.
function BountyList() {
  const [d, again, , err] = useLoad("/api/bounties/list");
  const [busy, setBusy] = useState(false);
  if (!d) return <CardWait err={err} retry={again} />;
  const act = async body => {
    setBusy(true);
    try { const r = await L.api("/api/bounties/remove", { json: body }); L.toast(r.note, 8000); again(); } catch (e) { L.toast(e.message, 8000); } finally { setBusy(false); }
  };
  const remove = async b => { if (await askDanger(`Remove the bounty on ${b.on}?`, "The credits go back to the player who placed it.", "Remove")) act({ action: "remove", id: b.id }); };
  const clear = async name => { if (await askDanger(`Remove all bounties on ${name}?`, "The credits go back to the players who placed them.", "Remove all")) act({ action: "clear", player: name }); };
  const many = {};
  for (const b of d.open) if (!b.removing) many[b.on] = (many[b.on] || 0) + 1;
  const targets = Object.keys(many).filter(n => many[n] >= 2);
  return (<div className="grid g2" style={{ gap: 12, marginTop: 12, alignItems: "start" }}>
    <div className="card tight" style={{ overflowX: "auto" }}><table><thead><tr><th colSpan={4}>{"Open bounties"}</th></tr></thead><tbody>
      {d.open.length ? d.open.map(b => <tr key={b.id}><td><Who name={b.on} /><div className="small muted">{`placed by ${b.by}`}</div></td>
        <td className="num small" style={{ whiteSpace: "nowrap" }}>{`${b.held} credits`}</td>
        <td className="num small muted" style={{ whiteSpace: "nowrap" }}>{`ends ${L.fmtTime(b.until)}`}</td>
        <td className="num">{b.removing ? <span className="small muted">{"Removing..."}</span>
          : <button className="btn sm danger" disabled={busy} aria-label={`Remove the bounty on ${b.on}`} onClick={() => remove(b)}>{"Remove"}</button>}</td></tr>)
        : <tr><td colSpan={4} className="small muted">{"No open bounties."}</td></tr>}</tbody></table>
      {targets.length > 0 && <div className="row" style={{ gap: 6, marginTop: 8, flexWrap: "wrap" }}>
        {targets.map(n => <button key={n} className="btn sm danger" disabled={busy} onClick={() => clear(n)}>{`Remove all on ${n}`}</button>)}</div>}</div>
    <div className="card tight" style={{ overflowX: "auto" }}><table><thead><tr><th colSpan={3}>{"Last 7 days"}</th></tr></thead><tbody>
      {d.recent.length ? d.recent.map((r, i) => <tr key={i}><td><Who name={r.name} /><div className="small muted">{`on ${r.target}`}{" · "}{`placed by ${r.by}`}</div></td>
        <td className="num small muted" style={{ whiteSpace: "nowrap" }}>{`+${r.paid} credits`}</td>
        <td className="num small muted" style={{ whiteSpace: "nowrap" }}>{L.ago(r.t)}</td></tr>)
        : <tr><td colSpan={3} className="small muted">{"Nobody collected a bounty in the last 7 days."}</td></tr>}</tbody></table></div>
    {d.out_n > 0 && <p className="small muted" style={{ margin: 0 }}>{plural(d.out_n, "{} player turned bounties off for themselves.", "{} players turned bounties off for themselves.")}</p>}
  </div>);
}

function Bounties({ canEdit }) {
  const [d, again, , err] = useLoad("/api/bounties");
  const mod = canModerate();
  if (!d) return <CardWait err={err} retry={again} />;
  if (!canEdit && !mod && !d.on) return null;           // a viewer: nothing to see while bounties are off
  const startAgain = async () => {
    if (!(await askDanger("Start bounties again from zero?", "The credits in open bounties are lost.", "Start again"))) return;
    try { const r = await L.api("/api/bounties/reset", { json: {} }); L.toast(r.note, 8000); again(); } catch (e) { L.toast(e.message, 6000); }
  };
  const unsaved = d.unsaved || [];
  // the settings boxes are drawn again only when the saved settings change, so a reload doesn't throw away typing
  const cfgKey = JSON.stringify(d.cfg);
  return (<div className="card">
    <Head title="Bounties" pill={d.on ? "On" : "Off"} on={d.on} />
    <p className="small muted">{"Players put credits on another player's head. A cop who busts that player in cops and robbers gets them. Off: nothing is saved."}</p>
    {mod && d.damaged && <Warn>{"The bounty file on this server is damaged, so bounties are paused."}
      {canEdit && <>{" "}<button className="btn sm danger" onClick={startAgain}>{"Start again"}</button></>}</Warn>}
    {mod && unsaved.includes("bounties.tsv") && <NoSave text="EasyServer can't save the bounties right now: bounties placed now are lost when the server restarts." files={["bounties.tsv"]} />}
    {mod && d.on && !d.credits && <Warn>{"Credits are off, so bounties are paused."}</Warn>}
    {mod && d.on && !d.cnr && <Warn>{"Cops and robbers is off, so nobody can collect a bounty."}</Warn>}
    {mod && !d.plugin && <p className="small" style={{ color: "var(--warn-ink)" }}>{"The EasyServer plugin isn't on this server yet - run the installer again."}</p>}
    {canEdit && <BountySettings key={cfgKey} d={d} again={again} />}
    {(d.open_n > 0 || d.held > 0 || d.paid7.n > 0) && <p className="small" style={{ margin: "10px 0 0" }}>{`${d.open_n} open`}{" · "}{`${d.held} credits held`}{" · "}{`${d.paid7.n} collected in 7 days (${d.paid7.credits} credits)`}</p>}
    {mod && <BountyList />}
  </div>);
}

/* ================================================================== roleplay (1.25.0) */
// Police on duty, speed zones, wanted levels, stops and arrests, reset limits and fines (G.rp in the plugin).
// GET /api/roleplay (no names, every account), /api/roleplay/detail (moderators: the police list, the zones with who
// made them, the last 24 hours), POST /api/roleplay, /zone, /reset, /maxcars, /maxcars/back, /refund (admins),
// /traffic (the owner: who drives the AI traffic).
const RP_POLICE = [["cops_max", "Most police on duty at once", "0 means no limit."]];
const RP_RULES = [["grace", "Speed allowed over the limit (km/h)"], ["fine_speed", "Speeding fine (credits)"],
  ["fine_per10", "Extra per 10 km/h over"], ["wanted_over", "Wanted after this much over the limit (km/h)"],
  ["wanted_mins", "Minutes before the wanted level drops by one"], ["limit_all", "Limit everywhere outside zones (km/h, 0 = none)"],
  ["stop_radius", "Distance for a stop (m)"], ["stop_secs", "Seconds to stop"], ["catch", "Arrest distance (m)"],
  ["hold", "Seconds to hold an arrest"], ["jail", "Seconds the car is held after an arrest"],
  ["fine_arrest", "Arrest fine per wanted level"], ["ticket_max", "Highest ticket"], ["cop_reward", "Reward for an arrest"],
  ["fine_hour", "Most fines per player in an hour"], ["resets_free", "Free resets an hour"], ["reset_cost", "Cost of each reset over that"]];
const RP_EXP = [["fine_ram", "Fine for ramming"],
  ["resets_block", "Block reset keys after this many resets an hour (0 = never)", "Blocks the keys only. Menus may still reset a car; the cost still applies."]];
const RP_AI = [["ai_each", "AI cars per player"], ["ai_total", "AI cars on the whole server"], ["own_cars", "Own cars per player while AI traffic is on"]];
const RP_GAPPED = { limit_all: true, resets_block: true };        // 0 (off) or a number in the range
// AI traffic is built (experimental): the card offers to raise the car limit (the plugin then caps each player's own
// cars at own_cars). AI patrol (experimental) works only when each player's own game drives the AI cars: in shared
// mode only a line says so (1.26). "No collisions with AI cars" is not built: it isn't shown, its saved setting stays as it is.
const RP_AI_BUILT = true;
const RP_HOSTS_MAX = 4;
// A fine in the list, with its reason as part of the sentence (a single word alone can't be translated)
const RP_FINE = {
  speeding: x => `${x.name} paid ${x.n} credits (speeding)`, arrest: x => `${x.name} paid ${x.n} credits (arrest)`,
  ticket: x => `${x.name} paid ${x.n} credits (ticket)`, reset: x => `${x.name} paid ${x.n} credits (reset)`,
  ramming: x => `${x.name} paid ${x.n} credits (ramming)`,
};

// A number box of the card (by id "rp_" + key)
function RpNum({ d, k, label, hint, disabled }) {
  return <label className="f" style={{ margin: 0 }}><span>{label}</span>
    <input type="number" id={"rp_" + k} min={RP_GAPPED[k] ? 0 : d.limits[k][0]} max={d.limits[k][1]} inputMode="numeric"
      defaultValue={d.cfg[k]} disabled={disabled} />{hint && <small>{hint}</small>}</label>;
}

// The small "×" after a name in a list (1.26: a real button, big enough for a finger)
const XBtn = ({ label, onClick }) => <button type="button" className="linkbtn" aria-label={label} title={label} onClick={onClick}
  style={{ display: "inline-flex", alignItems: "center", justifyContent: "center", minWidth: 28, minHeight: 28, margin: "-6px -6px -6px 0" }}>×</button>;

// The police list: names added and removed here, saved with the settings.
function RpCops({ names, setNames }) {
  const [add, setAdd] = useState("");
  const put = () => {
    const n = add.trim();
    if (!n) return;
    if (!names.some(x => x.toLowerCase() === n.toLowerCase())) setNames([...names, n]);
    setAdd("");
  };
  return (<div style={{ marginTop: 6 }}><b className="small">{"Police list"}</b>
    <div className="row" style={{ flexWrap: "wrap", gap: 6, marginTop: 4 }}>
      {names.map(n => <span key={n} className="badge">{n}{" "}<XBtn label={`Remove ${n}`} onClick={() => setNames(names.filter(x => x !== n))} /></span>)}</div>
    <div className="row" style={{ gap: 8, marginTop: 6, flexWrap: "nowrap" }}>
      <input type="text" id="rp_add" maxLength={32} value={add} placeholder={"Add a name"} aria-label="Add a name" style={{ flex: 1, minWidth: 0 }}
        onChange={e => setAdd(e.target.value)} onKeyDown={e => { if (e.key === "Enter") { e.preventDefault(); put(); } }} />
      <button type="button" className="btn sm" onClick={put}>{"Add"}</button></div></div>);
}

// The background traffic game (1.25.0, Windows, experimental): EasyServer starts a second BeamNG.drive on this PC with
// the server; it joins as the account below and drives the shared AI traffic. GET /api/roleplay/bg (admins: checks and
// state, no paths), POST /api/roleplay/bg and the account name (/api/roleplay/traffic): the owner only.
const BG_NOT = {
  container: () => "The background traffic game can't run in Docker or Pterodactyl: there is no screen or graphics card there.",
  linux: () => "The background traffic game needs Windows. On Linux, a player's own game can drive the shared traffic instead (add their name above).",
  mac: () => "BeamNG.drive doesn't run on a Mac, so there is no background traffic game here. A player's own game can drive the shared traffic instead.",
  other: n => n ? `Server ${n} already uses the background traffic game. Only one server on a PC can.`
    : "Another server on this PC already uses the background traffic game. Only one server on a PC can.",
};
// each requirement line by its code (the server's English text is the fallback)
const BG_CHECK = {
  "steam.ok": () => "BeamNG.drive from Steam: found",
  "steam.no": () => "BeamNG.drive from Steam was not found on this PC. The AI traffic game needs your own Steam copy of the game.",
  "r1.ok": () => "Windows, with the dashboard running as you",
  "r1.no": () => "The dashboard runs with administrator rights or as a service, so it won't start a game.",
  "r2.ok": () => "BeamNG.drive found", "r2.no": () => "BeamNG.drive not found on this PC.",
  "r2.other": () => "The BeamMP launcher starts BeamNG.drive from another folder than your Steam copy.",
  "r3.ok": () => "BeamMP launcher found",
  "r3.no": () => "BeamMP launcher not found in its usual folder (%APPDATA%\\BeamMP-Launcher). Install BeamMP the normal way first.",
  "r4.ok": () => "A graphics card", "r4.no": () => "No graphics card found.",
  "r5.ok": n => `Memory: ${n} GB`, "r5.no": () => "Less than 16 GB of memory: a second game won't run well.",
  "r6.ok": () => "A folder path without spaces",
  "r6.no": () => "Your Windows user folder's path has a space, and the BeamMP launcher can't pass such a path to the game.",
  "r7.ok": () => "Launcher ports 4450 and 4451 free", "r7.no": () => "Another program uses port 4450 or 4451 on this PC.",
  "r8.ok": n => `Account: ${n}`, "r8.no": () => "Type the name of the traffic game's BeamMP account.",
  "r8.banned": n => `${n} is banned on this server.`, "r8.maint": n => `Maintenance is on and ${n} isn't on its allow list.`,
  "r8.list": () => "That name is already on another list.",
  "r9.ok": () => "Set up once", "r9.no": () => "Open the traffic game for set-up first.", "r9.check": () => "Press 'Check the set-up'.",
  "r9.folder": () => "The game didn't use its own folder. This game version may not support a second folder, so the background game can't be used.",
  "r10.ok": () => "Car and player limits raised", "r10.no": () => "Raise the car limit and add one player place for the traffic game.",
  "r10.cars": () => "Raise the car limit for the traffic game. The player limit is already at its highest.",
  "r10.restart": () =>"Restart the server so it uses the raised car and player limits.",
  "r10.top": () => "Car limit raised. The player limit is already at its highest, so the traffic game takes a normal player place.",
  "r11.invite": n => `The server is invite-only: add ${n} to the list.`,
  "r11.discord": n => `Discord members only is on: ${n} must be linked to a member.`,
  "r12.no": () => "Switch on roleplay and AI traffic first.",
};
const bgCheckText = c => BG_CHECK[c.code] ? BG_CHECK[c.code](c.arg) : c.text;
const BG_FAIL = { closed: () => "It closed by itself.", left: () => "It left the server.", still: () => "It joined but stopped moving.",
  server: () => "The server stopped before it joined.", blocked: () => "A check stopped passing before it joined.",
  nogame: () => "EasyServer couldn't find the game's processes, so it couldn't close the game. Close its BeamNG.drive window if it is still open.",
  nojoin: n => `It didn't join within 4 minutes. Open the set-up and check it is logged in with ${n}.` };
function bgLine(h, name) {
  const why = BG_FAIL[h.why] ? BG_FAIL[h.why](name || "?") : "";
  switch (h.state) {
    case "waiting": return "Traffic game: waiting for the server to start.";
    case "starting": return `Traffic game: starting (started ${new Date(h.started * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}).`;
    case "joined": return h.cars ? `Traffic game: driving ${h.cars} AI cars.` : "Traffic game: online, no AI cars yet.";
    case "stopped": return "Traffic game: stopped with the server.";
    case "backoff": return `Traffic game: ${why} Trying again in ${h.wait_min} min (try ${h.try + 1} of 3).`;
    case "gave_up": return h.why === "nogame" ? `Traffic game: stopped starting it. ${why}` : `Traffic game: gave up after 3 failed starts. ${why}`;
    case "setup": return "Traffic game: open for set-up.";
    case "blocked": return `Traffic game: not started. ${h.blocked}`;
    case "held": return "Traffic game: stopped. It starts again with the next server start.";
  }
  return "";
}

// GET /api/roleplay/bg is for admins (a custom role needs the "settings" tick-box): others don't see the section
function canSeeBg() {
  const r = L.myRole();
  if (r && r.perms) return r.perms.includes("settings");
  return ["owner", "admin"].includes((r ? r.role : S().SESSION.role) || "owner");
}

const bgHead = () => <h3 className="ph">{"Background traffic game"}{" "}<span className="badge warn">{"Experimental"}</span></h3>;

// Not offered (Docker, Linux, a Mac, another server uses it): one line, and no call to /api/roleplay/bg at all
function RpBackground({ d, det, again }) {
  const off = d.bg || {};
  if (!off.offered) return (<div style={{ marginTop: 10 }}>{bgHead()}
    <p className="small muted" style={{ margin: 0 }}>{BG_NOT[off.why] ? BG_NOT[off.why](off.other) : ""}</p></div>);
  return <RpBgOffered d={d} det={det} again={again} />;
}

function RpBgOffered({ d, det, again }) {
  const owner = isOwnerHere();
  const [bg, reload, , err] = useLoad("/api/roleplay/bg");
  const [name, setName] = useState(det ? det.bg_name : "");
  const [busy, setBusy] = useState(false);
  const head = bgHead();
  if (!bg) return <div style={{ marginTop: 10 }}>{head}<CardWait err={err} retry={reload} /></div>;
  const send = async (body, q) => {
    if (q && !(await ask({ text: q }))) return;
    setBusy(true);
    try { const r = await L.api("/api/roleplay/bg", { json: body }); L.toast(r.note, 8000); reload(); again(); } catch (e) { L.toast(e.message, 8000); reload(); } finally { setBusy(false); }
  };
  const saveName = async () => {
    setBusy(true);
    try { const r = await L.api("/api/roleplay/traffic", { json: { bg_name: name.trim() } }); L.toast(r.note, 8000); reload(); again(); } catch (e) { L.toast(e.message, 6000); } finally { setBusy(false); }
  };
  const all = bg.checks.every(c => c.ok);
  const line = bgLine(bg.h, det ? det.bg_name : "");
  const running = ["starting", "joined", "setup"].includes(bg.state);
  return (<div style={{ marginTop: 10 }}>{head}
    <p className="small muted" style={{ margin: 0 }}>{"EasyServer starts a second BeamNG.drive on this PC when the server starts and closes it when the server stops. It joins as a player and drives the shared AI traffic."}</p>
    <label className="toggle"><input type="checkbox" checked={!!bg.on} disabled={!owner || busy || (!bg.on && !all)}
      onChange={e => send({ action: e.target.checked ? "on" : "off" })} />
      <span><b>{"Start a background game for AI traffic with the server"}</b>
        <small>{"The game window stays visible on this PC; you can minimise it."}{" "}{"If you play on this PC too, your own game gets slower."}{" "}{"Keep this PC logged in and awake while the server runs."}</small></span></label>
    {line && <p className="small" style={{ margin: "4px 0 0" }}>{line}</p>}
    {bg.on && <p className="small muted" style={{ margin: "2px 0 0" }}>{bg.ok_at ? `It joined on ${new Date(bg.ok_at * 1000).toLocaleDateString()}.` : "Not seen joining yet."}</p>}
    {owner && <div className="row" style={{ gap: 6, marginTop: 6, flexWrap: "wrap" }}>
      {bg.state === "gave_up" && <button className="btn sm" disabled={busy} onClick={() => send({ action: "retry" })}>{"Try again"}</button>}
      {bg.on && running && bg.state !== "setup" && <button className="btn sm" disabled={busy} onClick={() => send({ action: "stop" })}>{"Stop the traffic game"}</button>}</div>}
    <label className="f" style={{ margin: "8px 0 0" }}><span>{"Name of the traffic game's BeamMP account"}</span>
      <div className="row" style={{ gap: 8, flexWrap: "nowrap" }}>
        <input type="text" id="rp_bgname" maxLength={32} value={name} disabled={!owner || !det} onChange={e => setName(e.target.value)} style={{ flex: 1, minWidth: 0 }} />
        {owner && det && <button type="button" className="btn sm" disabled={busy} onClick={saveName}>{"Save"}</button>}</div>
      <small>{"Pick a name that tells players what it is, like 'MyServer Traffic'."}</small></label>
    <details className="small" style={{ marginTop: 8 }}><summary>{"Set up the traffic game once:"}</summary>
      <ol className="small" style={{ margin: "6px 0 0", paddingLeft: 20 }}>
        <li>{"Make a second BeamMP account for it at forum.beammp.com. EasyServer can't do this for you. Don't use your own account: BeamMP throws out the older of two logins with the same name. Type its name above."}</li>
        <li>{"Close your own BeamMP and BeamNG.drive."}</li>
        <li>{"Press 'Open the traffic game for set-up'. BeamNG.drive opens with its own settings folder."}</li>
        <li>{"In that game: answer the first questions. Then Options -> Multiplayer -> Show advanced options -> Launcher port: 4450. Then log in with the second account. Pick low graphics. If the login doesn't show, quit and press the button again."}</li>
        <li>{"Quit the game, then press 'Check the set-up'."}</li></ol>
      <p className="small" style={{ margin: "6px 0 0", color: "var(--warn-ink)" }}>{"After the set-up, start your own BeamMP once and check that it still shows your own name."}</p>
      {owner && <div className="row" style={{ gap: 6, marginTop: 6, flexWrap: "wrap" }}>
        <button className="btn sm" disabled={busy || running} onClick={() => send({ action: "setup" })}>{"Open the traffic game for set-up"}</button>
        <button className="btn sm" disabled={busy || running} onClick={() => send({ action: "check" })}>{"Check the set-up"}</button></div>}
    </details>
    <ul className="small" style={{ listStyle: "none", padding: 0, margin: "8px 0 0" }}>
      {bg.checks.filter(c => !c.hide).map(c => <li key={c.id} style={{ margin: "2px 0" }}>
        <span aria-hidden="true" style={{ color: c.ok ? "var(--ok-ink, inherit)" : "var(--warn-ink)" }}>{c.ok ? "✓ " : "✗ "}</span>{bgCheckText(c)}
        {c.warn && <span className="muted">{" · "}{"16 GB is tight for two games."}</span>}
        {c.id === "r10" && !c.ok && c.code !== "r10.restart" && d.cfg.ai && <>{" "}<button className="btn sm" disabled={busy} onClick={async () => {
          if (!(await ask({ title: "Raise the car and player limits in the server's settings?", ok: "Raise them" }))) return;
          try { const r = await L.api("/api/roleplay/maxcars", { json: { action: "raise" } }); L.toast(r.note, 8000); reload(); again(); } catch (e) { L.toast(e.message, 6000); }
        }}>{"Raise them"}</button></>}</li>)}</ul>
    <p className="small muted" style={{ margin: "6px 0 0" }}>{"The traffic game takes one player place, so the limit goes up by one. That place is kept for the traffic game: other players still see the old limit."}</p>
    <p className="small muted" style={{ margin: "4px 0 0" }}>{"The launcher downloads BeamMP's own mod and this server's mods for the traffic game, as for any player."}</p>
    <p className="small muted" style={{ margin: "4px 0 0" }}>{"If the traffic game stops joining after a BeamMP update, start your own BeamMP once so it updates."}</p>
    <p className="small muted" style={{ margin: "4px 0 0" }}>{"It costs this PC at least as much as playing: a second game's memory and graphics card time, the physics of every AI car and every player's car, a second copy of this server's mods on disk, and upload for the AI cars."}</p>
    {owner && <label className="toggle"><input type="checkbox" checked={!!bg.minimise} disabled={busy} onChange={e => send({ action: "minimise", minimise: e.target.checked })} />
      <span><b>{"Keep its window minimised"}</b></span></label>}
  </div>);
}

// Who drives the AI cars (the owner's alone: a name here may drive up to 12 cars that skip the car rules). Others see
// the choices, and the names if they may see names (moderators).
function RpTraffic({ d, det, again }) {
  const owner = isOwnerHere();
  const [mode, setMode] = useState(d.cfg.ai_mode === "each" ? "each" : "host");
  const [fb, setFb] = useState(d.cfg.host_fallback === "each" ? "each" : "none");
  const [hosts, setHosts] = useState(det ? det.hosts : []);
  const [add, setAdd] = useState(""), [busy, setBusy] = useState(false);
  const put = () => {
    const n = add.trim();
    if (!n) return;
    if (hosts.length >= RP_HOSTS_MAX) { L.toast("Only up to 4 names.", 6000); return; }
    if (!hosts.some(x => x.toLowerCase() === n.toLowerCase())) setHosts([...hosts, n]);
    setAdd("");
  };
  const save = async () => {
    const body = { ai_mode: mode, host_fallback: fb };
    if (det) body.hosts = hosts;
    setBusy(true);
    try { const r = await L.api("/api/roleplay/traffic", { json: body }); L.toast(r.note, 8000); again(); } catch (e) { L.toast(e.message, 6000); } finally { setBusy(false); }
  };
  const radio = (name, v, cur, set, title, hint) => <label className="toggle" style={{ borderBottom: 0 }}>
    <input type="radio" name={name} checked={cur === v} disabled={!owner || busy} onChange={() => set(v)} />
    <span><b>{title}</b>{hint && <small>{hint}</small>}</span></label>;
  return (<div style={{ marginTop: 8 }}>
    <b className="small">{"Who drives the AI cars"}</b>
    {radio("rp-aimode", "host", mode, setMode, "One shared traffic game on your PC", "One BeamNG game drives every AI car and moves the traffic to where the players are. Players' PCs don't drive or send AI cars, but they still have to show every AI car near them.")}
    {radio("rp-aimode", "each", mode, setMode, "Each player's own game", "Each player's own game drives a few AI cars around them. Other players see them as that player's cars.")}
    {mode === "host" && <>
      <b className="small">{"Players whose own game may drive the shared traffic"}</b>
      <small className="muted" style={{ display: "block" }}>{"Only these BeamMP accounts. The first one online drives the traffic. Guests never can."}</small>
      {det && <div className="row" style={{ flexWrap: "wrap", gap: 6, marginTop: 4 }}>
        {hosts.map(n => <span key={n} className="badge">{n}{owner && <>{" "}<XBtn label={`Remove ${n}`} onClick={() => setHosts(hosts.filter(x => x !== n))} /></>}</span>)}</div>}
      {!det && <p className="small muted" style={{ margin: "4px 0 0" }}>{d.hosts === 1 ? "1 name" : `${d.hosts} names`}</p>}
      {owner && det && <div className="row" style={{ gap: 8, marginTop: 6, flexWrap: "nowrap" }}>
        <input type="text" id="rp_hadd" maxLength={32} value={add} placeholder={"Add a name"} aria-label="Add a name" style={{ flex: 1, minWidth: 0 }}
          onChange={e => setAdd(e.target.value)} onKeyDown={e => { if (e.key === "Enter") { e.preventDefault(); put(); } }} />
        <button type="button" className="btn sm" onClick={put}>{"Add"}</button></div>}
      <b className="small" style={{ display: "block", marginTop: 8 }}>{"When no traffic game is online"}</b>
      {radio("rp-aifb", "none", fb, setFb, "No AI cars")}
      {radio("rp-aifb", "each", fb, setFb, "Each player's own game drives a few")}
      <p className="small muted" style={{ margin: "4px 0 0" }}>{"The traffic game moves its cars between up to 16 players in turn. With more players than AI cars, each player sees few or none at a time."}</p>
      <p className="small muted" style={{ margin: "4px 0 0" }}>{"What moves to your PC: driving the AI cars, spawning them and sending them. What every player's PC still pays: it has to run every AI car near it like a real car. So the number of AI cars is what matters most: start with 6. The background game is a whole second BeamNG.drive on this PC: it needs a graphics card, a lot of memory and upload."}</p>
    </>}
    {owner && <div className="row" style={{ marginTop: 6 }}><span className="spacer" /><button className="btn sm" disabled={busy} onClick={save}>{"Save"}</button></div>}
    {d.cfg.ai_mode !== "each" && d.bg && d.bg.shown && canSeeBg() && <RpBackground d={d} det={det} again={again} />}
  </div>);
}

// The settings: on/off, the police, the rules and the experimental parts.
function RoleplaySettings({ d, det, again }) {
  const [busy, setBusy] = useState(false);
  // the AI traffic part remembers in this browser whether it was open (1.26), so it stays open after Save or a reload
  const [aiOpen, setAiOpen] = useState(() => L.store.get("es-fold:games-rp-ai", "") === "1");
  const [names, setNames] = useState(det ? det.cops : []);
  const save = async () => {
    const body = { on: chk("rp_on"), duty: document.getElementById("rp_duty").value, ticket_free: !chk("rp_ticket"), ram: chk("rp_ram"),
      ai: chk("rp_ai") };
    if (d.cfg.ai_mode === "each") body.ai_police = chk("rp_aipol") ? "nocops" : "off";   // (shared mode: kept as it is)
    for (const [k, label] of [...RP_POLICE, ...RP_RULES, ...RP_EXP, ...RP_AI]) {
      const el = document.getElementById("rp_" + k), [lo, hi] = d.limits[k];
      if (!inRange(el.value, lo, hi, RP_GAPPED[k])) { badNumber(el, label, lo, hi, RP_GAPPED[k]); return; }
      body[k] = Number(el.value.trim());
    }
    if (det) {
      body.cop = names;
      body.role_id = document.getElementById("rp_role").value.trim();
      if (body.role_id && !/^\d{5,25}$/.test(body.role_id)) { L.toast("That isn't a Discord role id.", 6000); document.getElementById("rp_role").focus(); return; }
    }
    setBusy(true);
    try { const r = await L.api("/api/roleplay", { json: body }); L.toast(r.note, 8000); again(); } catch (e) { L.toast(e.message, 6000); } finally { setBusy(false); }
  };
  const nums = list => list.map(([k, label, hint]) => <RpNum key={k} d={d} k={k} label={label} hint={hint} />);
  const shared = d.cfg.ai_mode !== "each";
  return (<div>
    <Toggle id="rp_on" on={d.cfg.on} title="Roleplay mode">{"Players on the police list go on duty with /duty, admins make speed zones with /zone new."}</Toggle>
    {!d.mod && <p className="small" style={{ margin: "4px 0 0", color: "var(--warn-ink)" }}>{"Roleplay needs the helper mod: it is added when you save."}</p>}

    <h3 className="ph">{"Police"}</h3>
    <label className="f" style={{ margin: 0 }}><span>{"Who can go on police duty"}</span>
      <select id="rp_duty" defaultValue={d.cfg.duty}><option value="list">{"Players on the list and admins"}</option>
        <option value="anyone">{"Anyone (not guests)"}</option></select></label>
    {det && <RpCops names={names} setNames={setNames} />}
    {det && <label className="f" style={{ margin: "8px 0 0" }}><span>{"Discord role for police (optional)"}</span>
      <input type="text" id="rp_role" inputMode="numeric" maxLength={25} defaultValue={det.role_id} />
      <small>{"People with this role can go on duty. Their BeamMP name must be linked."}</small></label>}
    {det && det.copd.length > 0 && <p className="small muted" style={{ margin: "4px 0 0" }}>{`From the Discord role: ${det.copd.join(", ")}`}</p>}
    <div className="grid g3" style={{ gap: 10, marginTop: 8 }}>{nums(RP_POLICE)}</div>

    <h3 className="ph">{"Rules"}</h3>
    <div className="grid g3" style={{ gap: 10 }}>{nums(RP_RULES)}</div>
    <Toggle id="rp_ticket" on={!d.cfg.ticket_free} title="Tickets only after an offence the server saw">{"Without one, a ticket is a warning. At most 4 tickets with credits per officer an hour."}</Toggle>
    <p className="small muted" style={{ margin: "8px 0 0" }}>{"Fines leave the game. With credits off, every fine is a warning."}</p>
    <p className="small muted" style={{ margin: "4px 0 0" }}>{"Guests never get credits or duty, but the rules still apply to them as warnings."}</p>
    <p className="small muted" style={{ margin: "4px 0 0" }}>{"Wanted levels, stops and reset counts are kept in memory: a server restart clears them."}</p>

    <h3 className="ph">{"Experimental"}</h3>
    <p className="small muted" style={{ margin: "0 0 6px" }}>{"These parts depend on how the game behaves in multiplayer. Nobody has tested them on every PC: switch on one at a time and watch."}</p>
    <Toggle id="rp_ram" on={d.cfg.ram} title="Ramming fines">{"Both players' games must report the same crash. A warning first, then a fine."}</Toggle>
    <div className="grid g3" style={{ gap: 10, marginTop: 6 }}>{nums(RP_EXP)}</div>
    {/* 1.26: AI traffic folded away in one part, with its warning once. "No collisions with AI cars" isn't built, so its
        switch is not shown (the saved setting is kept as it is: Save never sends it). */}
    <details style={{ marginTop: 10 }} open={aiOpen} onToggle={e => { const o = e.currentTarget.open; if (o !== aiOpen) { setAiOpen(o); L.store.set("es-fold:games-rp-ai", o ? "1" : "0"); } }}><summary><b>{"AI traffic"}</b>{" "}<span className="badge warn">{"Experimental"}</span>
      <span className="small muted">{" · "}{d.cfg.ai ? "On" : "Off"}</span></summary>
      <Toggle id="rp_ai" on={d.cfg.ai} title="AI traffic">{d.cfg.ai ? undefined : shared ? "One BeamNG game drives every AI car and moves the traffic to where the players are. Players' PCs don't drive or send AI cars, but they still have to show every AI car near them."
        : "Each player's own game drives a few AI cars around them. Other players see them as that player's cars."}</Toggle>
      <p className="small" style={{ margin: "4px 0 0", color: "var(--warn-ink)" }}>{"AI traffic hasn't been tried in a real game yet: switch it on with a friend first and watch."}</p>
      {d.cfg.ai && <RpTraffic d={d} det={det} again={again} />}
      <div className="grid g3" style={{ gap: 10, marginTop: 6 }}>{RP_AI.map(([k, label]) => <RpNum key={k} d={d} k={k} label={label}
        hint={k === "ai_total" && shared ? "The traffic game drives this many. Every player's PC still has to show each one: start with 6." : undefined} />)}</div>
      {d.cfg.ai_total > 8 && <p className="small" style={{ margin: "4px 0 0", color: "var(--warn-ink)" }}>{"More than 8 AI cars makes every player's game slower."}</p>}
      {!shared && <p className="small muted" style={{ margin: "4px 0 0" }}>{"AI cars use the players' PCs and upload. Start with 1 per player."}</p>}
      <div style={{ marginTop: 8 }}>
        {shared ? <p className="small muted" style={{ margin: 0 }}>{"AI police only works when each player's own game drives the AI cars."}</p>
          : <Toggle id="rp_aipol" on={d.cfg.ai_police === "nocops"} title="AI police when nobody is on duty">{"Each player's own game drives one AI police car that only chases that player."}</Toggle>}
        {!shared && <p className="small muted" style={{ margin: "4px 0 0" }}>{"The AI police car comes on top of the AI cars per player. When it stops a player, the fine is the arrest fine; nobody gets a reward."}</p>}
        {!shared && <p className="small muted" style={{ margin: "4px 0 0" }}>{"When the first player goes on duty (and when the last one goes off), every AI car vanishes and comes back once, without (or with) the police car."}</p>}
        {!shared && <p className="small" style={{ margin: "4px 0 0", color: "var(--warn-ink)" }}>{"AI police hasn't been tried in a real game yet: switch it on with a friend first and watch."}</p>}
      </div>
    </details>
    <div className="row" style={{ marginTop: 8 }}><span className="spacer" /><button className="btn primary sm" disabled={busy} onClick={save}>{"Save"}</button></div>
  </div>);
}

// "Add a zone at a player's car": while open it asks the live map for positions every 2 seconds (as delivery places).
function RpAddZone({ online, act, busy }) {
  const [name, setName] = useState(""), [player, setPlayer] = useState(""), [kmh, setKmh] = useState("50"), [r, setR] = useState("60");
  useEffect(() => {
    let stop = false, timer;
    const poll = async () => {
      if (!document.hidden) { try { await L.api("/api/livemap"); } catch (e) { /* the add answers with its own sentence */ } }
      if (!stop) timer = setTimeout(poll, 2000);
    };
    poll();
    return () => { stop = true; clearTimeout(timer); };
  }, []);
  if (!online.length) return <p className="small muted" style={{ margin: "8px 0 0" }}>{"Nobody is driving right now - a zone goes where a player's car is."}</p>;
  const add = async () => {
    if (!name.trim()) { L.toast("Give the zone a name", 6000); document.getElementById("rp_zname").focus(); return; }
    if (!player) { L.toast("Pick an online player", 6000); document.getElementById("rp_zplayer").focus(); return; }
    if (await act({ action: "add", name: name.trim(), player, kmh: Number(kmh), r: Number(r) })) setName("");
  };
  return (<div className="row" style={{ gap: 8, marginTop: 8, alignItems: "flex-end", flexWrap: "wrap" }}>
    <label className="f" style={{ margin: 0, flex: 2, minWidth: 140 }}><span>{"Name"}</span>
      <input type="text" id="rp_zname" maxLength={32} value={name} onChange={e => setName(e.target.value)} /></label>
    <label className="f" style={{ margin: 0, flex: 1, minWidth: 90 }}><span>{"Limit (km/h)"}</span>
      <input type="number" id="rp_zkmh" min={20} max={250} inputMode="numeric" value={kmh} onChange={e => setKmh(e.target.value)} /></label>
    <label className="f" style={{ margin: 0, flex: 1, minWidth: 90 }}><span>{"Radius (m)"}</span>
      <input type="number" id="rp_zr" min={20} max={300} inputMode="numeric" value={r} onChange={e => setR(e.target.value)} /></label>
    <label className="f" style={{ margin: 0, flex: 2, minWidth: 140 }}><span>{"Player whose car marks the spot"}</span>
      <select id="rp_zplayer" value={player} onChange={e => setPlayer(e.target.value)}>
        <option value="">{"Pick an online player"}</option>{online.map(n => <option key={n} value={n}>{n}</option>)}</select></label>
    <button className="btn primary sm" disabled={busy || !online.length} onClick={add}>{"Add a zone at a player's car"}</button></div>);
}

// The zones: this map's first, then the other maps' (not used while another map is on).
function RpZones({ det, canEdit, again }) {
  const [open, setOpen] = useState(false), [busy, setBusy] = useState(false);
  const act = async body => {
    setBusy(true);
    try { const r = await L.api("/api/roleplay/zone", { json: body }); L.toast(r.note, 6000); again(); return true; }
    catch (e) { L.toast(e.message, 8000); return false; } finally { setBusy(false); }
  };
  const rename = async z => {
    const n = await askText({ title: `Rename ${z.name}`, label: "New name for the zone", value: z.name, maxLength: 32, ok: "Rename" });
    if (n && n !== z.name) act({ action: "edit", id: z.id, name: n });
  };
  const limit = async z => {
    const n = await askText({ title: `Speed limit in ${z.name}`, label: "Limit (km/h)", type: "number", min: 20, max: 250, value: String(z.kmh), ok: "Save" });
    if (n !== null && Number(n) !== z.kmh) act({ action: "edit", id: z.id, kmh: Number(n) });
  };
  const del = async z => { if (await askDanger(`Delete the zone ${z.name}?`, "This can't be undone.", "Delete")) act({ action: "delete", id: z.id }); };
  const list = [...det.zones.filter(z => z.here), ...det.zones.filter(z => !z.here)];
  const row = z => <tr key={z.id}>
    <td><span className="mono">{z.name}</span>{!z.on && <>{" "}<span className="pill"><span className="dot" />{"Off"}</span></>}
      {!z.here && <div className="small muted">{z.map_name}{" · "}{"Not used on this map"}</div>}</td>
    <td className="num small" style={{ whiteSpace: "nowrap" }}>{`${z.kmh} km/h`}</td>
    <td className="num small muted" style={{ whiteSpace: "nowrap" }}>{`${z.r} m`}</td>
    <td className="small muted">{z.src === "game" ? <>{"Made in the game"}{z.by ? <>{" · "}<Who name={z.by} bold={false} /></> : null}</> : "Made here"}</td>
    {canEdit && <td className="num"><div className="row" style={{ gap: 6, justifyContent: "flex-end", flexWrap: "nowrap" }}>
      <button className="btn sm ghost" disabled={busy} aria-label={`Rename ${z.name}`} onClick={() => rename(z)}>{"Rename"}</button>
      <button className="btn sm ghost" disabled={busy} aria-label={`Speed limit in ${z.name}`} onClick={() => limit(z)}>{"Limit (km/h)"}</button>
      <button className="btn sm ghost" disabled={busy} aria-label={z.on ? `Turn off ${z.name}` : `Turn on ${z.name}`} onClick={() => act({ action: "edit", id: z.id, on: !z.on })}>{z.on ? "Turn off" : "Turn on"}</button>
      <button className="btn sm danger" disabled={busy} aria-label={`Delete ${z.name}`} onClick={() => del(z)}>{"Delete"}</button></div></td>}</tr>;
  return (<details className="small" style={{ marginTop: 10 }} onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>{"Speed zones"}<span className="muted">{" · "}{det.zones.length === 1 ? "1 zone" : `${det.zones.length} zones`}</span></summary>
    <p className="small muted" style={{ margin: "6px 0 0" }}>{"Admins make a zone in the game with /zone new name kmh, where their car is. You can also add one here, where a player's car is now."}</p>
    {list.length ? <div className="card tight" style={{ marginTop: 8, overflowX: "auto" }}><table>
      <thead><tr><th>{"Name"}</th><th className="num">{"Limit (km/h)"}</th><th className="num">{"Radius (m)"}</th><th>{"Made by"}</th>{canEdit && <th />}</tr></thead>
      <tbody>{list.map(row)}</tbody></table></div>
      : <p className="small muted" style={{ margin: "8px 0 0" }}>{"No speed zones on this map."}</p>}
    {canEdit && open && <RpAddZone online={det.online} act={act} busy={busy} />}
  </details>);
}

// Moderators and up: the last 24 hours. Admins give a fine back (an owner's give the plugin applies).
function RpRecent({ det, canEdit, credits, again }) {
  const [busy, setBusy] = useState(false);
  const back = async x => {
    if (!(await ask({ title: `Give ${x.n} credits back to ${x.name}?`, ok: "Give back" }))) return;
    setBusy(true);
    try { const r = await L.api("/api/roleplay/refund", { json: { event: x.id } }); L.toast(r.note, 8000); again(); } catch (e) { L.toast(e.message, 8000); } finally { setBusy(false); }
  };
  const text = x => {
    switch (x.ev) {
      case "rpfine": return RP_FINE[x.why] ? RP_FINE[x.why](x) : `${x.name} paid ${x.n} credits`;
      case "rparrest": return x.ai ? `The AI police stopped ${x.name}` : `${x.cop} arrested ${x.name}`;
      case "rpwanted": return `${x.name} is wanted (level ${x.lvl})`;
      case "rpram": return `${x.a} rammed ${x.b}`;
      case "rpcontact": return x.sides === 1 ? `${x.a} and ${x.b} touched (one report)` : `${x.a} and ${x.b} touched`;
      case "rpduty": return `${x.name} went on duty`;
      case "rpstop": return `${x.cop} pulled ${x.name} over`;
    }
    return "";
  };
  return (<div className="card tight" style={{ marginTop: 12, overflowX: "auto" }}><table><thead><tr><th colSpan={3}>{"Last 24 hours"}</th></tr></thead><tbody>
    {det.recent.length ? det.recent.map((x, i) => <tr key={i}>
      <td className="small"><span>{text(x)}</span>{x.ev === "rpwanted" && x.why === "left" && <span className="muted">{" · "}{"left during a stop"}</span>}
        {x.ev === "rpfine" && x.by && <div className="muted">{x.by}</div>}</td>
      <td className="num small muted" style={{ whiteSpace: "nowrap" }}>{L.ago(x.t)}</td>
      <td className="num">{x.ev === "rpfine" && (x.refunded ? <span className="small muted">{"Given back"}</span>
        : canEdit && credits && <button className="btn sm" disabled={busy} onClick={() => back(x)}>{"Give back"}</button>)}</td></tr>)
      : <tr><td colSpan={3} className="small muted">{"Nothing happened in the last 24 hours."}</td></tr>}</tbody></table></div>);
}

function Roleplay({ canEdit }) {
  const mod = canModerate();
  const [d, again, , err] = useLoad("/api/roleplay");
  const [det, setDet] = useState(null);
  const loadDet = async () => {
    if (!mod) return;
    try { setDet(await L.api("/api/roleplay/detail")); } catch (e) { /* a custom role without "Players": no names */ }
  };
  useEffect(() => { loadDet(); }, []);
  if (!d) return <CardWait err={err} retry={again} />;
  if (!canEdit && !mod && !d.on) return null;           // a viewer: nothing to see while roleplay is off
  const reload = () => { again(); loadDet(); };
  // q: the question to ask first ({ title, text, ok, danger })
  const post = async (url, body, q) => {
    if (q && !(await ask(q))) return;
    try { const r = await L.api(url, { json: body }); L.toast(r.note, 8000); reload(); } catch (e) { L.toast(e.message, 6000); }
  };
  const unsaved = d.unsaved || [];
  const low = RP_AI_BUILT && d.cfg.ai && typeof d.maxcars === "number" && d.maxcars < d.maxcars_need;
  // the settings boxes are drawn again only when the saved settings change, so a reload doesn't throw away typing
  const cfgKey = JSON.stringify(d.cfg) + (det ? JSON.stringify([det.cops, det.role_id, det.hosts]) : "");
  return (<div className="card">
    <Head title="Roleplay" pill={d.on ? "On" : "Off"} on={d.on} />
    <p className="small muted">{"Police, speed zones and rules that apply by themselves. Off: nothing is saved."}</p>
    {mod && d.damaged && <Warn>{"The speed zone file on this server is damaged, so speed zones are paused."}
      {canEdit && <>{" "}<button className="btn sm danger" onClick={() => post("/api/roleplay/reset", {}, { title: "Start speed zones again from zero?", text: "Zones made in the game are lost.", ok: "Start again", danger: true })}>{"Start again"}</button></>}</Warn>}
    {mod && unsaved.includes("rpzones.tsv") && <NoSave text="EasyServer can't save speed zones made in the game right now, so admins can't make or delete them in the game." files={["rpzones.tsv"]} />}
    {mod && d.on && !d.credits && <Warn>{"Credits are off, so fines are warnings."}</Warn>}
    {mod && d.on && d.cfg.ai && d.cfg.ai_mode !== "each" && !d.host_on && <Warn>{d.cfg.host_fallback === "each"
      ? "Nobody who may drive the shared traffic is online, so each player's own game drives a few."
      : "Nobody who may drive the shared traffic is online, so there are no AI cars now."}</Warn>}
    {mod && low && <Warn>{`The car limit is ${d.maxcars}. AI traffic needs at least ${d.maxcars_need}.`}
      {canEdit && <>{" "}<button className="btn sm" onClick={() => post("/api/roleplay/maxcars", { action: "raise" }, { title: "Raise the car limit in the server's settings?", ok: `Raise it to ${d.maxcars_need}` })}>{`Raise it to ${d.maxcars_need}`}</button></>}</Warn>}
    {canEdit && (d.cfg.maxcars_was > 0 || d.cfg.maxplayers_was > 0) && <div className="row" style={{ marginTop: 6 }}><span className="small muted">{d.cfg.maxplayers_was > 0
      ? "The car and player limits were raised for AI traffic." : "The car limit was raised for AI traffic."}</span>
      <span className="spacer" /><button className="btn sm" onClick={() => post("/api/roleplay/maxcars/back", {}, { title: d.cfg.maxplayers_was > 0
        ? "Put the old car and player limits back in the server's settings?" : "Put the old car limit back in the server's settings?", ok: "Put back" })}>{d.cfg.maxplayers_was > 0
        ? "Put the limits back" : "Put the car limit back"}</button></div>}
    {mod && !d.plugin && <p className="small" style={{ color: "var(--warn-ink)" }}>{"The EasyServer plugin isn't on this server yet - run the installer again."}</p>}
    {d.on && d.zones_here === 0 && <p className="small muted" style={{ margin: "6px 0 0" }}>{"No speed zones on this map."}</p>}
    {canEdit && <RoleplaySettings key={cfgKey} d={d} det={det} again={reload} />}
    {det && <RpZones det={det} canEdit={canEdit} again={reload} />}
    {det && <RpRecent det={det} canEdit={canEdit} credits={d.credits} again={reload} />}
  </div>);
}

/* ================================================================== public player pages */
// Only the owner account switches the pages on (the server refuses everyone else), so check the role on the
// server that is selected: an extra account has its own role there, whatever SESSION.role says.
export function isOwnerHere() {
  return !L.myRole() && (S().SESSION.role || "owner") === "owner";
}

function PublicPages() {
  const [d, again, v, err] = useLoad("/api/profiles");
  const [busy, setBusy] = useState(false);
  if (!d) return <CardWait err={err} retry={again} />;
  const owner = isOwnerHere();
  const send = async (url, body) => {
    setBusy(true);
    try { const r = await L.api(url, { json: body }); L.toast(r.note, 6000); again(); } catch (e) { L.toast(e.message, 6000); } finally { setBusy(false); }
  };
  const set = async (key, on) => {
    if (key === "on" && on && !(await ask({ title: "Turn on public player pages?", text: "Anyone with a link can see that player's stats.", ok: "Turn on" }))) return;
    send("/api/profiles", { [key]: on });
  };
  const hide = (p, hidden) => send("/api/profiles/hide", { name: p.name, state: hidden ? "hidden" : "shown" });
  const copy = async link => { if (await L.copyText(link)) L.toast("Link copied.", 3000); else L.toast("Copy it from the box.", 4000); };
  const board = d.base + "/leaderboard";
  return (<div className="card" key={v}>
    <Head title="Public player pages" pill={d.on ? "On" : "Off"} on={d.on} />
    <p className="small muted">{"A page for each player with their stats, badges and best times. Players turn it on themselves with /profile on, and share it with a link. No addresses or Discord names are shown."}</p>
    {owner && <>
      <label className="toggle"><input type="checkbox" id="pp_on" checked={d.on} disabled={busy} onChange={e => set("on", e.target.checked)} />
        <span><b>{"Public player pages"}</b></span></label>
      <label className="toggle"><input type="checkbox" id="pp_board" checked={d.board} disabled={busy} onChange={e => set("board", e.target.checked)} />
        <span><b>{"Public leaderboard page"}</b><small>{"One page with the top players and links to their pages."}</small></span></label>
      <label className="toggle"><input type="checkbox" id="pp_time" checked={d.time} disabled={busy} onChange={e => set("time", e.target.checked)} />
        <span><b>{"Show time played"}</b></span></label></>}
    {d.ip_hidden ? <Warn>{"While Hide my IP or the tunnel is on, players get no link in the chat and the links here work only at home, because the pages' internet address is your home IP."}</Warn>
      : !d.remote && <Warn>{"Only people on your network can open these links until access from the internet is on (Settings → Access from the internet). Players get their link in the chat once it is."}</Warn>}
    {d.on && d.board && <div className="row" style={{ gap: 8, marginTop: 8, flexWrap: "nowrap" }}>
      <input type="text" id="pp_link" readOnly value={board} onFocus={e => e.target.select()} className="mono" style={{ flex: 1, minWidth: 0 }} aria-label="Public leaderboard page" />
      <button className="btn sm primary" onClick={() => copy(board)}>{"Copy link"}</button>
      <a className="btn sm" href="/leaderboard" target="_blank" rel="noopener noreferrer">{"Open page"}</a></div>}
    <div className="row" style={{ marginTop: 12 }}><h3 className="ph" style={{ margin: 0 }}>{"Players with a public page"}</h3><span className="spacer" />
      <span className="small muted">{`${d.total === 1 ? "1 page" : `${d.total} pages`}`}</span></div>
    {d.players.length ? <div className="card tight" style={{ marginTop: 8, overflowX: "auto" }}><table><tbody>
      {d.players.map(p => <tr key={p.slug}><td><Who name={p.name} />{p.hidden && <>{" "}<span className="pill bad"><span className="dot" />{"Hidden"}</span></>}</td>
        <td className="num"><div className="row" style={{ gap: 6, justifyContent: "flex-end", flexWrap: "nowrap" }}>
          {p.visible && <a className="btn sm ghost" href={"/player/" + p.slug} target="_blank" rel="noopener noreferrer">{"Open page"}</a>}
          <button className="btn sm ghost" aria-label={`Copy the link to ${p.name}'s page`} onClick={() => copy(d.base + "/player/" + p.slug)}>{"Copy link"}</button>
          <button className="btn sm" disabled={busy} aria-label={p.hidden ? `Show ${p.name}'s page` : `Hide ${p.name}'s page`} onClick={() => hide(p, !p.hidden)}>{p.hidden ? "Show" : "Hide"}</button></div></td></tr>)}
    </tbody></table></div> : <p className="small muted">{"Nobody has a public page yet."}</p>}
  </div>);
}

function Seasons({ d }) {
  return (<div className="card">
    <div className="row"><h2 style={{ margin: 0 }}>Seasons</h2><span className="spacer" />
      <GamePill on={d.seasons} sw="g_seasons" text={d.seasons ? `Season ${d.season.season} · ${d.season.days_left === 1 ? "1 day" : d.season.days_left + " days"} left` : "Off"} /></div>
    <p className="small muted">{d.seasons ? "On the 1st of every month the plugin keeps each leaderboard's winner, gives them the Season champion badge, and starts lap times, speed traps and win counts again from zero. Players see it with /season."
      : "Turn monthly seasons on under Game rules to give everyone a fresh start every month. Until then times are kept forever."}</p>
    {d.seasons && d.season_archive.length === 0 && <p className="small muted">The first season ends on the 1st. Its winners show up here.</p>}
    {d.season_archive.map((s, i) => <details key={s.season} open={i === 0} className="small" style={{ marginTop: 8 }}><summary><b>{`Season ${s.season}`}</b></summary>
      <table style={{ marginTop: 6 }}><tbody>{s.winners.map((w, j) => <tr key={j}><td className="muted">{w.label}{w.what ? ": " + w.what : ""}</td><td><Who name={w.name} /></td><td className="num mono">{w.shown}</td></tr>)}</tbody></table></details>)}
  </div>);
}

/* ================================================================== weekly recap */
function Recap() {
  const [d, again, v, err] = useLoad("/api/recap");
  const [busy, setBusy] = useState(false);
  if (!d) return <CardWait err={err} retry={again} />;
  const sel = id => Number(document.getElementById(id).value);
  const save = async () => {
    setBusy(true);
    try { const r = await L.api("/api/recap", { json: { on: chk("rc_on"), day: sel("rc_day"), hour: sel("rc_hour") } }); L.toast(r.note, 6000); again(); } catch (e) { L.toast(e.message, 6000); } finally { setBusy(false); }
  };
  const send = async () => {
    if (!(await ask({ title: `Post this week's recap to ${d.channels.join(" and ")} now?`, ok: "Post it now" }))) return;
    try { const r = await L.api("/api/recap", { json: { send: true } }); L.toast(r.note, 6000); again(); } catch (e) { L.toast(e.message, 6000); }
  };
  return (<div className="card" key={v}>
    <div className="row"><h2 style={{ margin: 0 }}>Weekly recap</h2><span className="spacer" /><span className={"pill " + (d.on ? "good" : "")}><span className="dot" />{d.on ? "On" : "Off"}</span></div>
    <p className="small muted">{"Once a week, a short post about the week on your server: who played most, new records, races, cops and robbers and badges. It goes where your event announcements go."}</p>
    <Toggle id="rc_on" on={d.on} title="Post a recap every week">{d.channels.length ? "To " + d.channels.join(" and ") : "Set up the Discord webhook (Settings → Discord), Telegram or a custom webhook first"}</Toggle>
    <div className="row" style={{ gap: 8, margin: "6px 0" }}>
      <label className="small" htmlFor="rc_day">{"Day"}</label>
      <select id="rc_day" defaultValue={d.day} style={{ width: "auto" }}>{d.days.map((x, i) => <option key={x} value={i}>{x}</option>)}</select>
      <label className="small" htmlFor="rc_hour">{"Time"}</label>
      <select id="rc_hour" defaultValue={d.hour} style={{ width: "auto" }}>{Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{L.hourText(h)}</option>)}</select>
      <span className="spacer" /><button className="btn primary sm" disabled={busy} onClick={save}>Save</button></div>
    <h3 className="ph">This week's recap would say</h3>
    {d.preview ? <div className="recap"><b>{d.preview.title}</b>{d.preview.text.split("\n").map((l, i) => <div key={i}>{l.replace(/\\([*_~\x60|>])/g, "$1")}</div>)}</div>
      : <p className="small muted">Nobody played in the last 7 days, so there's nothing to post. A week without players is skipped.</p>}
    <div className="row" style={{ marginTop: 8 }}>{d.last && <span className="small muted">{"Last posted " + L.ago(d.last)}</span>}<span className="spacer" />
      {d.preview && d.channels.length > 0 && <button className="btn sm" onClick={send}>Post it now</button>}</div>
  </div>);
}

/* ================================================================== the page */
// The commands players type, in groups that match the cards (1.26)
const HOWTO = [
  ["Races and lap times", [["/race Canyon run 3", "start a race on a track, 3 laps"], ["/race join", "take part in the race that's starting"],
    ["/laps", "best lap times"], ["/laps Canyon run street", "best lap times of one class on a track"], ["/class", "which lap class your car is in"],
    ["/trap", "speed trap records"], ["/drift", "best drift scores on this map"]]],
  ["Cops and robbers", [["/cnr start", "start cops and robbers"], ["/cnr join cop", "join, and ask to be a cop (or robber)"]]],
  ["Party games", [["/tag start", "start infection"], ["/derby start", "start a demolition derby"], ["/koth start", "start king of the hill where you are"],
    ["/hide start", "start hide and seek"], ["/derby join", "join the party game that's starting (any of the four)"]]],
  ["Championship, badges and seasons", [["/champ", "championship standings"], ["/champ join", "sign up for the tournament that's open"],
    ["/badges", "your badges"], ["/season", "this season and last season's winners"]]],
  ["Credits and garage", [["/money", "your credits"], ["/shop", "cars you can unlock"], ["/buy pickup", "unlock a car"], ["/garage", "your cars"],
    ["/streak", "your daily reward streak (when the daily reward is on)"],
    ["/shop titles", "titles and name colours you can buy"], ["/buy title Drifter", "buy a title"], ["/title Drifter", "wear a title"],
    ["/colour orange", "use a name colour"]]],
  ["Challenges and track of the week", [["/challenges", "today's and this week's challenges"],
    ["/totw", "the track of the week and who leads"], ["/totw sport", "the track of the week board of one car class"]]],
  ["Delivery jobs", [["/job", "the nearest delivery place, or your job"], ["/job take", "take a delivery job at a delivery place"],
    ["/job cancel", "stop your delivery job"]]],
  // bounties (1.24.0)
  ["Bounties", [["/bounty name credits", "put credits on a player's head"], ["/bounties", "the open bounties"],
    ["/bounty off", "nobody can put a bounty on you"]]],
  // roleplay (1.25.0)
  ["Roleplay", [["/duty", "go on or off police duty"], ["/pullover", "pull over the nearest driver"],
    ["/ticket 50", "fine a stopped driver"], ["/release", "let a stopped driver go"],
    ["/rp", "your wanted level and resets left"], ["/zones", "speed zones on this map"]]],
  ["Events and public pages", [["/event", "the events that are coming up"], ["/event join 1", "sign up for an event and get a ping on Discord when it starts"],
    ["/event link", "link your Discord for event pings"], ["/profile on", "get a public page with your stats and a link to share"]]],
];

// The groups of the page and their jump links (1.26). Each group starts with a heading the links go to.
const GROUPS = [["games-g-play", "Games and results"], ["games-g-credits", "Credits and rewards"], ["games-g-rp", "Roleplay and police"], ["games-g-share", "Sharing"]];
const jumpTo = id => {
  const el = document.getElementById(id);
  if (!el) return;
  revealIn(el);
  const smooth = !matchMedia("(prefers-reduced-motion: reduce)").matches;
  el.scrollIntoView({ block: "start", behavior: smooth ? "smooth" : "auto" });
  el.focus({ preventScroll: true });
  // cards on the way load as they come near and grow: go there once more when they have
  setTimeout(() => el.scrollIntoView({ block: "start" }), smooth ? 1200 : 500);
};
const GroupHead = ({ id, title }) => <h2 id={id} tabIndex={-1} className="muted"
  style={{ margin: "28px 0 10px", fontSize: 13, textTransform: "uppercase", letterSpacing: ".06em", outline: "none" }}>{title}</h2>;

export function Games({ reload }) {
  const [d, err, retry] = useApi("/api/games", reload);
  const [lapsKey, setLapsKey] = useState(0);        // the Car classes card changed the boards: draw Lap times again
  if (!d) return <PageWait err={err} retry={retry} cards={4} />;
  const canEdit = canEditGames(), mod = canModerate();
  // Is a card used at all? (/api/games "used", 1.26.) A viewer doesn't get a card that would stay empty. When the
  // server doesn't say (an older answer), every card is drawn and decides for itself, as before.
  const used = d.used || d.cards_used;
  const show = k => canEdit || mod || !used || typeof used !== "object" || used[k] !== false;
  const credits = ["money", "challenges", "totw", "jobs", "bounties"].some(show), share = canEdit || mod;
  const groups = GROUPS.filter(([id]) => id === "games-g-credits" ? credits : id === "games-g-rp" ? show("roleplay") : id === "games-g-share" ? share : true);
  return (<>
    <h1>{"Games"}</h1>
    <p className="muted" style={{ marginTop: -6 }}>{"Games that players start in the chat (races, cops and robbers, party games and more), credits and rewards, roleplay with police, and ways to share the results. The list of chat commands is under Commands for players."}</p>
    {!d.plugin && <div className="issue warning"><span className="ic">⚠</span><span>{"The EasyServer plugin isn't on this server yet - run the installer again."}</span></div>}
    <nav className="row" aria-label="Parts of this page" style={{ gap: 6, flexWrap: "wrap", margin: "0 0 12px" }}>
      {groups.map(([id, title]) => <button key={id} type="button" className="btn sm ghost" onClick={() => jumpTo(id)}>{title}</button>)}
      <button type="button" className="btn sm ghost" onClick={() => jumpTo("games-howto")}>{"Commands for players"}</button></nav>
    <LiveMap />
    <details className="card howto" id="games-howto"><summary><b>{"Commands for players"}</b></summary>
      {HOWTO.map(([group, list]) => <div key={group}><h3 className="ph">{group}</h3>
        <table className="small"><tbody>{list.map(([c, w]) => <tr key={c}><td className="mono" style={{ whiteSpace: "nowrap" }}>{c}</td><td className="muted">{w}</td></tr>)}</tbody></table></div>)}
      <p className="small muted" style={{ margin: "10px 0 0" }}>{"Admins make tracks with /track new, speed traps with /trap new and delivery places with /job place. Everyone sees the list with /help."}</p></details>

    <GroupHead id="games-g-play" title="Games and results" />
    {canEdit && <Rules d={d} again={retry} />}
    <Races d={d} />
    {(d.champ || canEdit || d.champ_history.length > 0) && <Championship d={d} canEdit={canEdit} again={retry} />}
    <CopsAndRobbers d={d} />
    <PartyGames d={d} />
    <Later places={["Lap times"]}><LapTimes key={"l" + reload + "." + lapsKey} canEdit={canEdit} /></Later>
    <Later places={["Car classes"]}><CarClasses key={"k" + reload} canEdit={canEdit} onChange={() => setLapsKey(x => x + 1)} /></Later>
    <Traps d={d} canEdit={canEdit} again={retry} />
    {(d.drift || d.drift_boards.length > 0) && <Drift d={d} canEdit={canEdit} again={retry} />}
    <Badges d={d} />
    <Seasons d={d} />

    {credits && <GroupHead id="games-g-credits" title="Credits and rewards" />}
    {show("money") && <Later h={320} places={["Credits and garage", "Titles and name colours"]}><Money key={"m" + reload} canEdit={canEdit} /></Later>}
    {show("challenges") && <Later h={260} places={["Daily and weekly challenges"]}><Challenges key={"c" + reload} canEdit={canEdit} /></Later>}
    {show("totw") && <Later h={260} places={["Track of the week"]}><TrackOfWeek key={"w" + reload} canEdit={canEdit} /></Later>}
    {show("jobs") && <Later h={260} places={["Delivery jobs"]}><DeliveryJobs key={"j" + reload} canEdit={canEdit} /></Later>}
    {show("bounties") && <Later h={220} places={["Bounties"]}><Bounties key={"b" + reload} canEdit={canEdit} /></Later>}

    {show("roleplay") && <><GroupHead id="games-g-rp" title="Roleplay and police" />
      <Later h={320} places={["Roleplay"]}><Roleplay key={"r" + reload} canEdit={canEdit} /></Later></>}

    {share && <GroupHead id="games-g-share" title="Sharing" />}
    {canEdit && <Later places={["Results cards", "Stream overlay"]}><Spread d={d} again={retry} /></Later>}
    {mod && <Later places={["Public player pages"]}><PublicPages key={"p" + reload} /></Later>}
    {canEdit && <Later places={["Weekly recap"]}><Recap /></Later>}
    <ProfileHost />
  </>);
}
