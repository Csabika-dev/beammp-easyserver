// Config page: Server styles (1.23.0). One click sets up a whole server (games, lap boards, credits, vehicle rules,
// chat messages and a weekly event) after a preview of every change, with undo for 24 hours. The styles come from
// dashboard/styles.json; GET /api/styles, GET /api/styles/preview, POST /api/styles/apply and /api/styles/undo.
// The names and about texts of the shipped styles are ordinary UI strings (translated like the rest of the page).
// Chat lines, event names and step texts go to the game in English: they are only ever React text in data-notr.
import { useEffect, useRef, useState } from "react";
import * as L from "./legacy.js";
import { S, days as dayNames, useLoad, CardWait, Fold, Oops, SkelLines, ask } from "./ui.jsx";
import { openPackLater } from "./modpacks.jsx";

// The four shipped styles: name and about text. A style the map doesn't know shows the file's own text (data-notr).
export const STYLE_NAMES = {
  "drift-night": ["Drift night", "Drift points, tandem countdowns, drift tags and a Friday drift night."],
  "race-league": ["Race league", "Races, a league, lap boards per car class, credits and challenges, and a Saturday race night."],
  "cruise-roleplay": ["Cruise and roleplay", "Role tags, cops and robbers, calm vehicle rules, credits and a Sunday cruise."],
  "derby": ["Derby", "Demolition derby, king of the hill and infection, credits, and a Saturday derby night."],
};
export const STYLE_GAMES = {
  race: "Races", cnr: "Cops and robbers", traps: "Speed traps", badges: "Badges", seasons: "Season leaderboards",
  champ: "Championship", drift: "Drift points", tag: "Infection", derby: "Demolition derby", koth: "King of the hill",
  hide: "Hide and seek",
};
const VEH_NAMES = { anything: "Anything goes", chill: "No chaos", racing: "Racing", roleplay: "Roleplay" };
const GROUPS = [["games", "Games"], ["laps", "Lap times and car classes"], ["economy", "Credits and challenges"],
  ["vehicles", "Vehicle rules"], ["extras", "Cars & chat"], ["moderation", "Moderation"], ["chat", "Chat messages"],
  ["roleplay", "Roleplay"], ["tools", "In-game tools"], ["event", "Weekly event"]];
const STEP_NAMES = { say: "Message in the chat", race: "Race", derby: "Demolition derby", tag: "Infection", hide: "Hide and seek" };

const tr = t => (L.tr ? L.tr(t) : t);
const nameOf = (id, fallback) => STYLE_NAMES[id] ? STYLE_NAMES[id][0] : String(fallback || "");
const known = id => !!STYLE_NAMES[id];
const game = g => tr(STYLE_GAMES[g] || g);
const days = ds => { const N = dayNames(); return (Array.isArray(ds) ? ds : []).map(d => N[d] || "").filter(Boolean).join(", "); };
// A sentence with chat text (or other data-file text) in it: the sentence is translated here, then filled, and the
// whole is shown as data-notr text so the English chat text is never changed by the page translation.
function fill(pattern, ...xs) {
  let i = 0;
  return tr(pattern).replace(/\{(\d*)\}/g, (_, d) => { const x = xs[d ? +d - 1 : i++]; return x == null ? "" : String(x); });
}
const Notr = ({ children }) => <span data-notr>{children}</span>;
const sizeText = (mb, all) => !(typeof mb === "number" && mb > 0) ? "" : all ? `about ${L.fmtSize(mb * 1048576)}` : `at least ${L.fmtSize(mb * 1048576)}`;
const countText = p => p.kind === "maps" ? (p.count === 1 ? "1 map" : `${p.count} maps`) : (p.count === 1 ? "1 mod" : `${p.count} mods`);

// Kept over a reload of the Config cards (reloadPage remounts them): what was just applied, so its packs stay shown.
let AFTER = null;

/* ---------------- one line of the preview: its label */
function lineLabel(l) {
  const i = l.info || {};
  switch (l.id) {
    case "laps.on": return "Turn on lap times";
    case "classes.on": return "Turn on lap boards per car class";
    case "champ.on": return <Notr>{fill("Start a league called {}", i.name)}</Notr>;
    case "money.on": return "Turn on credits";
    case "chal.on": return "Turn on daily and weekly challenges";
    case "veh.preset": return `Use the vehicle rules "${tr(VEH_NAMES[i.preset] || i.label || i.preset || "")}"`;
    case "extras.countdown": return l.kind === "off" ? "Turn off race countdowns (/countdown)" : "Turn on race countdowns (/countdown)";
    case "extras.tag": return l.kind === "off" ? "Turn off chat tags (/tag)" : "Turn on chat tags (/tag)";
    case "extras.top": return l.kind === "off" ? "Turn off /top" : "Turn on /top";
    case "extras.afk": return l.kind === "off" ? "Don't remove cars that stand still (AFK)" : "Remove cars that stand still (AFK)";
    case "extras.afk_minutes": return `AFK time: ${l.to} minutes`;
    case "extras.every": return `Clear abandoned cars every ${l.to} hours`;
    case "extras.tags": return <Notr>{fill("Add chat tags: {}", (i.add || []).join(", "))}</Notr>;
    case "mod.spam": return "Turn on anti-spam";
    case "msg.welcome": return <Notr>{i.replace ? fill("Replace your welcome message with: \"{}\"", i.text) : fill("Welcome message: \"{}\"", i.text)}</Notr>;
    case "msg.add": return "Add announcements:";
    case "msg.announce": return "Turn on announcements";
    case "event.add": return <Notr>{fill("Add the event \"{}\": {} at {}, {} minutes on {}", i.name, days(i.days), i.at, i.minutes, i.map)}</Notr>;
    case "timed.add": return <Notr>{fill("Add a timed message: \"{}\"", i.text)}</Notr>;
    // roleplay (1.25.0)
    case "rp.on": return (i.experiments_off || []).length ? "Turn on roleplay (police, speed zones and reset rules) and turn its experimental parts off"
      : "Turn on roleplay (police, speed zones and reset rules)";
    case "tools.tp": return "Turn off /tp";
    case "tools.repair": return "Make /repair free (the roleplay reset rule counts resets instead)";
  }
  if (l.id.startsWith("games.")) return l.kind === "off" ? `Turn off ${game(l.key)} (doesn't fit this style)` : `Turn on ${game(l.key)}`;
  return <Notr>{l.id}</Notr>;
}
// "now: on" under a line that changes one value
function nowText(l) {
  // "Now:" with a capital N: the translation tool skips "now: ..." (it looks like CSS to it)
  const now = v => `Now: ${v}`;
  if (l.id === "veh.preset") { const n = (l.info || {}).now; return n === "off" ? now(tr("off")) : VEH_NAMES[n] ? now(tr(VEH_NAMES[n])) : ""; }
  if (typeof l.from === "boolean") return now(tr(l.from ? "on" : "off"));
  if (typeof l.from === "number" && l.id.startsWith("extras.")) return now(l.from);
  return "";
}
// why a line starts unticked or can't run
function whyText(l, ev) {
  const i = l.info || {};
  switch (l.why) {
    case "custom": return "You changed this yourself, so it starts unticked.";
    case "suggest": return "Suggestion: tick it if you want it.";
    case "exists": return l.id === "timed.add" && ev && ev.can ? "This message is already there." : "There's already an event with this name.";
    case "full": return `Already full (at most ${i.max || 20}).`;
    case "role": return "Your role can't add events.";
    case "champ_running": return "A championship is already on, so it stays as it is.";
    case "champ_paused": return "A championship is paused. Turn it back on or end it under Games first.";
    case "prices": return "Some cars have a price. With credits on, players must buy them before they can drive them.";
    case "bad_event": return "Couldn't check this event. Make it under Events instead.";
    case "overlap": return "";       // said by the info line under it
    case "no_track": return `There's no race track on ${i.map} yet, so the race steps are left out. Make one with /track in the game, then add race steps under Events.`;
    case "no_prices": return "Players will earn credits, but no car has a price yet. Set prices under Games → Credits and garage.";
  }
  return "";
}
function stepText(s) {
  if (s.do === "say") return <Notr>{`"${s.text || ""}"`}</Notr>;
  if (s.do === "race") return <>{tr(STEP_NAMES.race)}{" · "}<Notr>{s.track || ""}</Notr>{" · "}{s.laps === 1 ? "1 lap" : `${s.laps} laps`}</>;
  return <>{tr(STEP_NAMES[s.do] || s.do)}{" · "}{`${s.minutes} min`}</>;
}

/* ---------------- one line: a checkbox (or only text for an info line) */
function Line({ l, on, set, ev }) {
  const i = l.info || {}, why = whyText(l, ev), now = nowText(l);
  if (l.kind === "info") {
    const text = l.why === "overlap" ? <Notr>{fill("It overlaps your event \"{}\", so it is added switched off.", i.name)}</Notr> : why;
    return <li className="small" style={{ margin: "4px 0 4px 24px", color: l.why === "overlap" ? "var(--warn-ink)" : undefined }}>{text}</li>;
  }
  return (<li style={{ margin: "6px 0" }}>
    <label style={{ display: "flex", gap: 8, alignItems: "flex-start", cursor: l.can ? "pointer" : "default", opacity: l.can ? 1 : 0.6 }}>
      <input type="checkbox" checked={!!on} disabled={!l.can} onChange={e => set(l.id, e.target.checked)} style={{ marginTop: 3, flex: "none" }} />
      <span style={{ minWidth: 0, overflowWrap: "anywhere" }}><span>{lineLabel(l)}</span>
        {now && <span className="small muted">{" · "}{now}</span>}
        {why && <span className="small muted" style={{ display: "block" }}>{why}</span>}
      </span>
    </label>
    {l.id === "msg.add" && <ul className="small muted" data-notr style={{ margin: "2px 0 0 24px", paddingLeft: 16, overflowWrap: "anywhere" }}>{(i.add || []).map((m, k) => <li key={k}>{m}</li>)}</ul>}
    {l.id === "event.add" && <div className="small" style={{ margin: "2px 0 0 24px", overflowWrap: "anywhere" }}>
      {i.text && <div className="muted" data-notr>{i.text}</div>}
      {(i.steps || []).length > 0 && <ul className="muted" style={{ margin: "2px 0", paddingLeft: 16 }}>{i.steps.map((s, k) => <li key={k}>{`${s.after} min`}{" · "}{stepText(s)}</li>)}</ul>}
      {i.restart && <div className="muted"><Notr>{fill("At the start the server switches to {} and restarts, so players rejoin. At the end it switches back the same way.", i.map)}</Notr></div>}
      <div className="muted">{`It is announced in the game and, if you set up a Discord webhook, in Discord, ${i.announce || 0} minutes before it starts.`}</div>
    </div>}
  </li>);
}

/* ---------------- the suggested packs: nothing is downloaded here, the button opens the pack on the Mods page */
function Packs({ packs, err, free, canAdd }) {
  if (!err && !(packs || []).length) return null;
  const open = id => { openPackLater(id); L.bridge.show("mods"); };
  return (<div style={{ marginTop: 14, borderTop: "1px solid var(--line)", paddingTop: 12 }}>
    <h3 style={{ margin: "0 0 6px", fontSize: 15 }}>{"Suggested packs (nothing is downloaded now)"}</h3>
    {err ? <div className="banner warn" style={{ margin: 0 }}>{err}</div> : <>
      {packs.map(p => <div key={p.id} className="row" style={{ flexWrap: "wrap", gap: 8, padding: "6px 0", borderBottom: "1px solid var(--line)" }}>
        {p.missing ? <><Notr>{p.id}</Notr><span className="small muted">{"This pack isn't in the list any more."}</span></>
          : <><span style={{ minWidth: 0 }}><b>{p.name}</b>{" "}<span className="badge">{p.kind === "maps" ? "Maps" : "Cars"}</span></span>
            <span className="small muted">{countText(p)}{sizeText(p.mb, p.mb_all) ? <>{" · "}{sizeText(p.mb, p.mb_all)}</> : null}{typeof p.have === "number" ? <>{" · "}{`You have ${p.have} of ${p.count}`}</> : null}</span>
            <span className="spacer" />
            {canAdd && <button type="button" className="btn sm" onClick={() => open(p.id)}>{"Open this pack"}</button>}</>}
      </div>)}
      {free != null && <p className="small muted" style={{ margin: "6px 0 0" }}>{`About ${L.fmtSize(Math.max(0, free))} free on this computer.`}</p>}
    </>}
  </div>);
}

/* ---------------- the preview of one style */
function Preview({ id, onClose, onApplied, onChanged }) {
  const [p, setP] = useState(null), [err, setErr] = useState(""), [ticks, setTicks] = useState({}), [busy, setBusy] = useState(false);
  const load = async () => {
    setErr("");
    try {
      const r = await L.api("/api/styles/preview?id=" + encodeURIComponent(id));
      setP(r); setTicks(Object.fromEntries((r.lines || []).filter(l => l.can && l.kind !== "info").map(l => [l.id, !!l.tick])));
    } catch (e) { if (e.message !== "Please log in") setErr(e.message); }
  };
  useEffect(() => { setP(null); load(); }, [id]);
  // On a phone the styles stack, so the preview opens far below the card that was tapped: bring it into view.
  const ref = useRef(null);
  useEffect(() => {
    const el = ref.current;
    if (el && el.scrollIntoView && (el.getBoundingClientRect().top < 0 || el.getBoundingClientRect().top > innerHeight - 80))
      el.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }, [id]);
  const box = { marginTop: 12, padding: "12px 14px", scrollMarginTop: 60 };
  // loading and errors look like the rest of the page (B-31)
  if (!p) return (<div ref={ref} className="card tight" style={box}>
    {err ? <><Oops inline err={err} retry={load} /><div className="row" style={{ marginTop: 8 }}><button type="button" className="btn sm" onClick={onClose}>{"Cancel"}</button></div></>
      : <SkelLines lines={4} />}</div>);
  const lines = p.lines || [], ev = lines.find(l => l.id === "event.add");
  const ids = lines.filter(l => l.can && l.kind !== "info" && ticks[l.id]).map(l => l.id), n = ids.length;
  const set = (lid, on) => setTicks(t => ({ ...t, [lid]: on }));
  const apply = async () => {
    setBusy(true);
    try {
      const r = await L.api("/api/styles/apply", { json: { id: p.id, plan: p.plan, ids } });
      L.toast(r.note, 8000);
      onApplied({ id: p.id, name: p.name, packs: r.packs || p.packs, err: p.packs_error || "", free: p.free, can: !!p.can_add_packs });
    } catch (e) {
      L.toast(e.message, 8000);
      if (e.status === 409) load();          // something changed since: show the new preview
      else if (e.status === 500) onChanged(); // part of it was written: its undo is on the card now
    }
    setBusy(false);
  };
  const name = nameOf(p.id, p.name);
  return (<div ref={ref} className="card tight" style={box} aria-live="polite">
    <h3 style={{ margin: "0 0 4px", fontSize: 16 }}>{known(p.id) ? `What ${name} changes on this server` : <Notr>{fill("What {} changes on this server", name)}</Notr>}</h3>
    {p.chat_lang && <p className="small" style={{ margin: "4px 0", color: "var(--warn-ink)" }}>{"These chat lines are in English. Your game chat is set to another language: you can edit them after applying."}</p>}
    {p.replaces_undo && <p className="small" style={{ margin: "4px 0", color: "var(--warn-ink)" }}><Notr>{fill("Applying this replaces the undo of {}: only the newest style can be undone.", p.replaces_undo.name)}</Notr></p>}
    {lines.length === 0 && <p className="small muted">{"Nothing to change."}</p>}
    {GROUPS.map(([g, title]) => {
      const ls = lines.filter(l => l.group === g);
      if (!ls.length) return null;
      return (<div key={g} style={{ marginTop: 10 }}><b className="small">{title}</b>
        <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>{ls.map(l => <Line key={l.id} l={l} on={ticks[l.id]} set={set} ev={ev} />)}</ul></div>);
    })}
    <div className="row" style={{ marginTop: 12, gap: 8, flexWrap: "wrap" }}>
      <button type="button" className="btn primary" disabled={n === 0 || busy} onClick={apply}>{n === 1 ? "Apply 1 change" : `Apply ${n} changes`}</button>
      <button type="button" className="btn" onClick={onClose}>{"Cancel"}</button>
    </div>
    <Packs packs={p.packs} err={p.packs_error} free={p.free} canAdd={!!p.can_add_packs} />
  </div>);
}

/* ---------------- the card */
export function ServerStyles({ reloadPage }) {
  const [d, again, , err] = useLoad("/api/styles");
  const [open, setOpen] = useState(null);
  const [after, setAfter] = useState(() => AFTER && AFTER.srv === S().SERVER ? AFTER : null);
  const head = <p className="small muted">{"One click sets up a whole server: games, lap boards, credits, vehicle rules, chat messages and a weekly event. You see every change first, and you can undo it for 24 hours. Nothing is downloaded unless you open a pack and tick mods yourself."}</p>;
  if (!d) return <CardWait err={err} retry={again} lines={0} style={{ marginTop: 12 }} />;
  const last = d.last, canUndo = !!(last && last.undo_until && last.undo_until * 1000 > Date.now());
  const lastName = last ? nameOf(last.id, last.name) : "";
  const preview = id => { AFTER = null; setAfter(null); setOpen(o => o === id ? null : id); };
  const applied = x => { AFTER = { ...x, srv: S().SERVER }; setAfter(AFTER); setOpen(null); reloadPage ? reloadPage() : again(); };
  const undo = async () => {
    if (!(await ask({ title: `Undo ${lastName}?`, ok: "Undo",
      text: "Settings it changed go back, and the event, messages and tags it added are removed. Things you changed since stay as they are. Mods you added from packs stay on the server, and credits players earned are kept." }))) return;
    try { const r = await L.api("/api/styles/undo", { json: { t: last.t } }); L.toast(r.note, 8000); AFTER = null; setAfter(null); reloadPage ? reloadPage() : again(); }
    catch (e) { L.toast(e.message, 8000); again(); }
  };
  // a folding card on the Config page (1.26); the pill names the style applied last, while it can be undone
  return (<Fold level={3} id="config-styles" title="Server styles" on={canUndo ? true : undefined} pill={canUndo ? lastName : undefined} style={{ marginTop: 12 }}>{head}
    {d.error ? <div className="banner warn" style={{ margin: 0 }}>{d.error}</div> : <>
      {last && <div className="row" style={{ flexWrap: "wrap", gap: 8, marginBottom: 10 }}>
        <span className="small">{known(last.id) ? `Last applied: ${lastName}, ${L.fmtTime(last.t)} by ${last.who}.` : <Notr>{fill("Last applied: {}, {} by {}.", lastName, L.fmtTime(last.t), last.who)}</Notr>}</span>
        <span className="spacer" />
        {canUndo && <button type="button" className="btn sm" onClick={undo}>{"Undo"}</button>}
      </div>}
      <div className="grid g2" style={{ gap: 10 }}>{(d.styles || []).map(s => {
        const ev = s.event, isOpen = open === s.id;
        return (<div key={s.id} className="card tight" style={{ padding: "12px 14px", minWidth: 0, ...(isOpen ? { borderColor: "var(--accent)" } : {}) }}>
          <div className="row"><b>{known(s.id) ? nameOf(s.id) : <Notr>{s.name}</Notr>}</b><span className="spacer" />
            <button type="button" className="btn sm" aria-expanded={isOpen} onClick={() => preview(s.id)}>{"Preview"}</button></div>
          <div className="small muted">{known(s.id) ? STYLE_NAMES[s.id][1] : <Notr>{s.about}</Notr>}</div>
          {(s.games_on || []).length > 0 && <div className="small" style={{ marginTop: 4 }}>{`Games: ${s.games_on.map(game).join(", ")}`}</div>}
          {ev && <div className="small" style={{ marginTop: 2 }}><Notr>{fill("Weekly event: {}, {} at {} ({})", ev.name, days(ev.days), ev.at, d.tz)}</Notr></div>}
          {(s.packs || []).length > 0 && <div className="small muted" style={{ marginTop: 2 }}>{`Suggests: ${s.packs.map(p => tr(p.name)).join(", ")}`}</div>}
        </div>);
      })}</div>
      {open && <Preview key={open} id={open} onClose={() => setOpen(null)} onApplied={applied} onChanged={() => { setOpen(null); reloadPage ? reloadPage() : again(); }} />}
      {!open && after && <div className="card tight" style={{ marginTop: 12, padding: "12px 14px" }}>
        <p className="small" style={{ margin: 0 }}>{"Done. Want the cars and maps too? Open a pack, tick the mods you want, and your server downloads them from beamng.com."}</p>
        <Packs packs={after.packs} err={after.err} free={after.free} canAdd={after.can} />
        <div className="row" style={{ marginTop: 8 }}><button type="button" className="btn sm" onClick={() => { AFTER = null; setAfter(null); }}>{"Close"}</button></div>
      </div>}
    </>}
  </Fold>);
}
