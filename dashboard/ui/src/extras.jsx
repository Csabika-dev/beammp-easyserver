// Lap times, player profiles, the performance graphs, the first-time checklist and quick search (Ctrl+K).
import { useEffect, useMemo, useRef, useState } from "react";
import * as L from "./legacy.js";
import { CardWait, Empty, Head, Toggle, ask, askText, chk, revealIn, useLoad } from "./ui.jsx";
import { PLACES, placeShown } from "./search-places.js";

const S = () => L.state();

/* ================================================================== lap times (Players page) */
export function LapTimes({ canEdit }) {
  const [d, again, v, err] = useLoad("/api/laps");
  const [open, setOpen] = useState(null);
  const [pick, setPick] = useState({});         // the class shown on each track's board: {track id: class id}; none = All cars
  if (!d) return <CardWait err={err} retry={again} style={{ marginTop: 16 }} />;
  const classesOn = !!(d.classes && d.classes.on);
  const save = async body => { try { const r = await L.api("/api/laps", { json: body }); L.toast(r.note, 6000); again(); } catch (e) { L.toast(e.message, 6000); } };
  const rename = async t => {
    const n = await askText({ title: `Rename ${t.name}`, label: "New name", value: t.name, maxLength: 60, ok: "Rename" });
    if (n && n !== t.name) save({ action: "rename", id: t.id, name: n });
  };
  const mapName = m => (d.map_titles || {})[m] || m;      // "West Coast, USA"; a map mod keeps its id (1.26)
  const del = t => {
    // gone at once, really deleted after the Undo time
    L.undoable(`${t.name} deleted.`, "/api/laps", { action: "delete", id: t.id }, { onUndo: again, after: again });
    setOpen(null);
  };
  const here = d.tracks.filter(t => !t.map || t.map === d.map), other = d.tracks.filter(t => t.map && t.map !== d.map);
  const Board = ({ t }) => {
    // car classes (1.20): All cars plus one button per class with times on this track (lapBoard, below)
    const { boards, sel, rows, noClass, clearText, removeTitle, removeBody } = lapBoard(t, classesOn, pick[t.id]);
    const show = id => setPick(o => ({ ...o, [t.id]: id }));
    return <div className="card tight laptrack">
    <div className="row" style={{ padding: "12px 14px 6px" }}>
      <div><b>{t.name}</b><div className="small muted">{`${t.kind === "sprint" ? "Sprint" : "Loop"} · ${t.checkpoints === 1 ? "1 checkpoint" : `${t.checkpoints} checkpoints`}${t.map ? " · " + mapName(t.map) : ""} · ${t.drivers === 1 ? "1 driver" : `${t.drivers} drivers`}`}</div></div>
      <span className="spacer" />
      {canEdit && <button className="btn sm ghost" aria-expanded={open === t.id} onClick={() => setOpen(open === t.id ? null : t.id)}>Manage</button>}</div>
    {open === t.id && <div className="row" style={{ padding: "0 14px 10px", gap: 6 }}>
      <button className="btn sm" onClick={() => rename(t)}>Rename</button>
      <button className="btn sm" onClick={async () => { if (await ask({ title: "Clear times?", text: clearText, ok: "Clear times", danger: true })) save({ action: "clear", id: t.id }); }}>Clear times</button>
      <button className="btn sm danger" onClick={() => del(t)}>Delete track</button></div>}
    {boards.length > 0 && <div className="row" role="group" aria-label="Class" style={{ padding: "0 14px 8px", gap: 6 }}>
      <button className={"btn sm " + (sel ? "ghost" : "primary")} aria-pressed={!sel} onClick={() => show(null)}>{"All cars"}</button>
      {boards.map(c => <button key={c.id} className={"btn sm " + (sel === c ? "primary" : "ghost")} aria-pressed={sel === c} onClick={() => show(c.id)}>
        <ClassName id={c.id} name={c.name} />{" · "}<span>{c.drivers === 1 ? "1 driver" : `${c.drivers} drivers`}</span></button>)}</div>}
    {noClass && <p className="small muted" style={{ padding: "0 14px 6px", margin: 0 }}>{"No class times on this track yet."}</p>}
    {rows.length ? <table><tbody>{rows.map((r, i) => <tr key={r.name}>
      <td className="num muted" style={{ width: 34 }}>{i + 1}</td><td><Who name={r.name} /></td><td className="num mono">{r.time}</td>
      <td className="small muted">{r.car}</td>
      {canEdit && open === t.id && <td className="num"><button className="btn sm ghost" title={removeTitle}
        onClick={() => save(removeBody(r))}>Remove</button></td>}</tr>)}</tbody></table>
      : <p className="small muted" style={{ padding: "0 14px 12px", margin: 0 }}>No times yet - cross the start line to set one.</p>}
  </div>;
  };
  return (<div className="card" style={{ marginTop: 16 }} key={v}>
    <div className="row"><h2 style={{ margin: 0 }}>Lap times</h2><span className="spacer" />
      <span className={"pill " + (d.on ? "good" : "")}><span className="dot" />{d.on ? "On" : "Off"}</span></div>
    <p className="small muted">{"Make a track in the game and every lap on it is timed. Players see the best times with /laps, and new records are announced in the chat."}</p>
    {canEdit && <>
      <Toggle id="lp_on" on={d.on} title="Time laps on this server">Admins (Config → Moderation & anti-bot) make tracks in the game with /track</Toggle>
      <Toggle id="lp_pub" on={d.public} title="Show the best times on the public status page">{d.status_page ? "The top 10 of each track on this map" : "Turn on the public status page first (Settings → Public status page)"}</Toggle>
      <div className="row" style={{ gap: 8, margin: "6px 0 4px" }}>
        <label className="small" htmlFor="lp_rad">How wide the start line and checkpoints are</label>
        <select id="lp_rad" defaultValue={d.radius} style={{ width: "auto" }}>{d.radii.map(r => <option key={r} value={r}>{`${r} m`}</option>)}</select>
        <span className="spacer" /><button className="btn primary sm" onClick={() => save({ on: chk("lp_on"), public: chk("lp_pub"), radius: Number(document.getElementById("lp_rad").value) })}>Save</button></div>
    </>}
    <details className="small" style={{ margin: "10px 0" }}><summary>{"How to make a track"}</summary>
      <ol style={{ margin: "8px 0 0", paddingLeft: 20, lineHeight: 1.7 }}>
        <li>{"Drive to the start line and type /track new followed by a name, like /track new Canyon run."}</li>
        <li>{"Drive the route and type /track cp at each checkpoint, in order. Checkpoints stop people cutting corners."}</li>
        <li>{"For a lap that comes back to the start, type /track done. For a point-to-point sprint, type /track finish where it ends."}</li>
      </ol>
      <p className="muted" style={{ margin: "6px 0 0" }}>{"Made a mistake? /track undo removes the last checkpoint and /track cancel starts again. Tracks belong to the map they were made on. Laps are timed with each car's own game clock, so lag doesn't change the time."}</p>
    </details>
    {!d.plugin && <p className="small" style={{ color: "var(--warn-ink)" }}>The EasyServer plugin isn't on this server yet - run the installer again.</p>}
    {here.length ? <div className="grid g2" style={{ gap: 12 }}>{here.map(t => <Board key={t.id} t={t} />)}</div>
      : <Empty title="No tracks on this map yet">{d.on ? "An admin makes one in the game: drive to the start line and type /track new followed by a name." : "Turn lap times on, then make a track in the game with /track new."}</Empty>}
    {other.length > 0 && <details className="small" style={{ marginTop: 12 }}><summary>{other.length === 1 ? "1 track on other maps" : `${other.length} tracks on other maps`}</summary>
      <div className="grid g2" style={{ gap: 12, marginTop: 8 }}>{other.map(t => <Board key={t.id} t={t} />)}</div></details>}
  </div>);
}

/* ================================================================== car classes (Games page, under Lap times) */
// ---- plain logic, no JSX: tests/test_classes.py runs everything from here to "end of the plain logic" in node
// The built-in classes (dashboard.py CLASS_BUILTIN): their names are literals here so they are found for translation.
// An owner's own class is shown as written (data-notr), never translated.
export const CLASS_NAMES = { street: "Everyday cars", sport: "Sports cars", super: "Supercars", classic: "Muscle and classics",
  offroad: "Trucks and off-road", heavy: "Vans, buses and lorries", open: "Open (other cars)" };
const CLASS_ID_RE = /^[a-z][a-z0-9]{1,11}$/;                          // dashboard.py CLASS_ID_RE
const CLASS_RESERVED = ["all", "help", "class", "classes", "mine"];
const CLASS_MAX_OWN = 5, CLASS_MAX_OVER = 500;
const nameKey = n => String(n || "").normalize("NFKC").trim().replace(/\s+/g, " ").toLowerCase();
const hasOwn = (o, k) => Object.prototype.hasOwnProperty.call(o, k);

// One track's board on the Lap times card: All cars, or the picked class while classes are on and it has times here.
function lapBoard(t, classesOn, pickId) {
  const boards = classesOn && t.classes ? t.classes : [];
  const sel = boards.find(c => c.id === pickId) || null;
  return {
    boards, sel, rows: sel ? sel.top : t.top,
    noClass: classesOn && t.top.length > 0 && !boards.length,
    clearText: classesOn ? `Clear every time on ${t.name}, in all classes too? The track stays.` : `Clear every time on ${t.name}? The track stays.`,
    // All cars: the time goes from every board of the track (spec D12); a class view: only from that class's board
    removeTitle: classesOn && !sel ? "Removes this time from every board of this track." : "Remove this time",
    removeBody: r => sel ? { action: "remove_time", id: t.id, name: r.name, cls: sel.id } : { action: "remove_time", id: t.id, name: r.name },
  };
}

// The profile history line of a "lap" event: an overall record wins over a class record
function lapHist(h) {
  return h.record ? `Track record on ${h.track}: ${h.time}`
    : h.crec ? `${h.class} record on ${h.track}: ${h.time}` : `Personal best on ${h.track}: ${h.time}`;
}

// Which class each car is in with these settings: the dashboard's class_of_model (a move to a class that is on,
// else the built-in table if that class is on, else Open). {class id: [models]}
function carsByClass(classes, over, d) {
  const on = new Set(classes.filter(c => c.on).map(c => c.id)), by = {};
  const models = [...d.stock.map(c => c.jbm), ...d.mods.map(c => c.jbm), ...Object.keys(over)];
  const base = Object.fromEntries(d.stock.map(c => [c.jbm, c.base]));
  for (const m of [...new Set(models)]) {
    let c = hasOwn(base, m) && on.has(base[m]) ? base[m] : null;
    if (hasOwn(over, m) && on.has(over[m])) c = over[m];
    (by[c || "open"] = by[c || "open"] || []).push(m);
  }
  return by;
}

// The saved settings the admin's editor starts from; the editor is drawn again only when they change
const classesKey = d => JSON.stringify([d.on, d.classes, d.over]);

// The editor's changes. st = { classes, over, to }; each change returns the new st, or { error } with the server's
// own text. The server checks all of this again (and more: look-alike letters); these are only the quick answers.
// saved = the classes as saved: a saved class removed here keeps its id taken until Save, because adding the id
// again would hand the new class the old one's times, which the Remove question said are deleted.
function editClasses(st, op, a, b, saved) {
  const { classes, over } = st;
  const clean = n => String(n || "").trim().replace(/\s+/g, " ");
  const nameErr = (n, self) => {
    if (!n) return "Give the class a name";
    const k = nameKey(n);
    if (n.length > 24 || k === "track" || k === "all cars" || Object.values(CLASS_NAMES).some(x => nameKey(x) === k)
        || classes.some(c => c.id !== self && nameKey(c.name) === k)) return "That class name is taken or not allowed";
    return null;
  };
  switch (op) {
    case "add": {
      const id = String(a || "").trim().toLowerCase(), name = clean(b);
      if (classes.filter(c => !c.builtin).length >= CLASS_MAX_OWN) return { error: "Too many classes - 5 of your own at most" };
      if (!CLASS_ID_RE.test(id) || CLASS_RESERVED.includes(id) || classes.some(c => c.id === id) || saved.some(c => c.id === id))
        return { error: "That class id is taken or not allowed" };
      const err = nameErr(name, null);
      return err ? { error: err } : { ...st, classes: [...classes, { id, name, builtin: false, on: true }] };
    }
    case "rename": {
      const name = clean(b), c = classes.find(x => x.id === a && !x.builtin);
      if (!c || name === c.name) return st;
      const err = nameErr(name, a);
      return err ? { error: err } : { ...st, classes: classes.map(x => x.id === a ? { ...x, name } : x) };
    }
    case "remove": {        // an own class; its moved cars go with it (the server refuses a move to a class that's gone)
      const left = classes.filter(x => x.id !== a || x.builtin);
      return { classes: left, over: Object.fromEntries(Object.entries(over).filter(([, id]) => id !== a)), to: st.to === a ? left[0].id : st.to };
    }
    case "flip":            // a built-in class on or off; Open stays on
      return { ...st, classes: classes.map(x => x.id === a && x.builtin && x.id !== "open" ? { ...x, on: !!b } : x) };
    case "move": {
      if (!a || !classes.some(c => c.id === b)) return st;
      if (!hasOwn(over, a) && Object.keys(over).length >= CLASS_MAX_OVER) return { error: "Too many cars moved - 500 at most" };
      return { ...st, over: { ...over, [a]: b } };
    }
    case "unmove": { const o = { ...over }; delete o[a]; return { ...st, over: o }; }
    default: return st;
  }
}
// ---- end of the plain logic

export const ClassName = ({ id, name }) => CLASS_NAMES[id] ? <span>{CLASS_NAMES[id]}</span> : <span data-notr>{name}</span>;

// The class list: name and id, the cars in it, and (for an admin) the switch, Rename and Remove.
function ClassRows({ classes, by, edit }) {
  return (<div className="card tight" style={{ marginTop: 10, overflowX: "auto" }}><table><thead><tr>
    <th>{"Class"}</th><th>{"Cars"}</th></tr></thead><tbody>
    {/* two columns only, the admin's controls under the name, so the car list keeps its width on a phone */}
    {classes.map(c => <tr key={c.id}>
      <td style={{ verticalAlign: "top", width: "38%" }}><b className={c.on ? "" : "muted"}><ClassName id={c.id} name={c.name} /></b>
        <div className="small muted"><span className="mono">{c.id}</span>{!c.on && <>{" · "}<span>{"Off"}</span></>}</div>
        {edit && <div style={{ marginTop: 4 }}>{edit(c)}</div>}</td>
      <td className="small muted" data-notr style={{ overflowWrap: "break-word", verticalAlign: "top" }}>{(by[c.id] || []).join(", ") || "-"}</td></tr>)}</tbody></table></div>);
}

// The admin's editor. Drawn again only when the saved settings change, so a reload doesn't throw away typing.
function ClassEditor({ d, changed }) {
  const [st, setSt] = useState(() => ({ classes: d.classes.map(c => ({ id: c.id, name: c.name, builtin: c.builtin, on: c.on })), over: { ...d.over }, to: d.classes[0].id }));
  const { classes, over, to } = st;
  const [nid, setNid] = useState(""), [nname, setNname] = useState("");
  const cars = [...d.stock.map(c => ({ jbm: c.jbm, label: c.jbm })), ...d.mods.map(c => ({ jbm: c.jbm, label: c.name + " (" + c.mod + ")" }))];
  const [car, setCar] = useState(cars.length ? cars[0].jbm : "");
  const [busy, setBusy] = useState(false);
  const own = classes.filter(c => !c.builtin);
  const by = carsByClass(classes, over, d);
  const ed = (op, a, b) => {
    const r = editClasses(st, op, a, b, d.classes);
    if (r.error) { L.toast(r.error, 6000); return false; }
    setSt(r);
    return true;
  };
  const add = () => { if (ed("add", nid, nname)) { setNid(""); setNname(""); } };
  const rename = async c => { const n = await askText({ title: "Rename the class", label: "Class name", value: c.name, ok: "Rename" }); if (n !== null) ed("rename", c.id, n); };
  // a saved class loses its times when the settings are saved: ask first
  const remove = async c => {
    if (d.classes.some(x => x.id === c.id) && !(await ask({ title: `Remove the class ${c.name}?`, text: "Its times are deleted.", ok: "Remove", danger: true }))) return;
    ed("remove", c.id);
  };
  const save = async () => {
    const body = { action: "save", on: chk("cc_on"), classes: classes.map(c => ({ id: c.id, name: c.name, on: c.on })), over };
    setBusy(true);
    try { const r = await L.api("/api/laps/classes", { json: body }); L.toast(r.note, 8000); changed(); }
    catch (e) { L.toast(e.message, 6000); } finally { setBusy(false); }
  };
  const label = id => { const c = classes.find(x => x.id === id); return c ? <ClassName id={c.id} name={c.name} /> : <span className="mono">{id}</span>; };
  return (<div>
    <Toggle id="cc_on" on={d.on} title="Lap boards per car class">{"A lap only counts if it's driven in the same car from start to finish."}</Toggle>
    <ClassRows classes={classes} by={by} edit={c => c.builtin
      ? (c.id === "open" ? null : <label className="small" style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
        <input type="checkbox" checked={c.on} onChange={e => ed("flip", c.id, e.target.checked)} aria-label={CLASS_NAMES[c.id]} />{"On"}</label>)
      : <div className="row" style={{ gap: 4 }}><button className="btn sm ghost" onClick={() => rename(c)}>{"Rename"}</button>
        <button className="btn sm ghost" onClick={() => remove(c)}>{"Remove"}</button></div>} />
    <h3 className="ph">{"Add a class"}</h3>
    <div className="grid g2" style={{ gap: 10 }}>
      <label className="f" style={{ margin: 0 }}><span>{"Class id (what players type)"}</span>
        <input type="text" value={nid} maxLength={12} autoCapitalize="none" spellCheck={false} placeholder="covet" data-notr onChange={e => setNid(e.target.value)} /></label>
      <label className="f" style={{ margin: 0 }}><span>{"Class name"}</span>
        <input type="text" value={nname} maxLength={24} placeholder="Spec Covet" data-notr onChange={e => setNname(e.target.value)}
          onKeyDown={e => { if (e.key === "Enter") add(); }} /></label></div>
    <div className="row" style={{ marginTop: 6 }}><span className="spacer" />
      <button className="btn sm" disabled={own.length >= CLASS_MAX_OWN} onClick={add}>{"Add"}</button></div>
    <h3 className="ph">{"Move a car"}</h3>
    {cars.length > 0 && <div className="grid g2" style={{ gap: 10 }}>
      <label className="f" style={{ margin: 0 }}><span>{"Car"}</span>
        <select value={car} data-notr onChange={e => setCar(e.target.value)}>{cars.map(c => <option key={c.jbm} value={c.jbm}>{c.label}</option>)}</select></label>
      <label className="f" style={{ margin: 0 }}><span>{"Class"}</span>
        <select value={to} onChange={e => setSt({ ...st, to: e.target.value })}>{classes.map(c => <option key={c.id} value={c.id} data-notr={CLASS_NAMES[c.id] ? undefined : ""}>
          {CLASS_NAMES[c.id] || c.name}</option>)}</select></label></div>}
    <div className="row" style={{ marginTop: 6 }}><span className="spacer" /><button className="btn sm" disabled={!car} onClick={() => ed("move", car, to)}>{"Move"}</button></div>
    {Object.keys(over).length > 0 && <div className="small" style={{ marginTop: 6 }}><b>{"Moved cars"}</b>
      {Object.keys(over).sort().map(m => <div key={m} className="row" style={{ gap: 6 }}><span className="mono">{m}</span><span aria-hidden="true">{"→"}</span>{label(over[m])}
        <span className="spacer" /><button className="btn sm ghost" onClick={() => ed("unmove", m)}>{"Remove"}</button></div>)}</div>}
    <div className="row" style={{ marginTop: 10 }}><span className="spacer" /><button className="btn primary sm" disabled={busy} onClick={save}>{"Save"}</button></div>
  </div>);
}

export function CarClasses({ canEdit, onChange }) {
  const [d, again, , err] = useLoad("/api/laps/classes");
  const [busy, setBusy] = useState(false);
  if (!d) return <CardWait err={err} retry={again} style={{ marginTop: 16 }} />;
  const changed = () => { again(); onChange && onChange(); };
  const fill = async () => {
    setBusy(true);
    try { const r = await L.api("/api/laps/classes", { json: { action: "fill" } }); L.toast(r.note, 8000); changed(); }
    catch (e) { L.toast(e.message, 6000); } finally { setBusy(false); }
  };
  return (<div className="card" style={{ marginTop: 16 }}>
    <Head title="Car classes" pill={d.on ? "On" : "Off"} on={d.on} />
    <p className="small muted">{"Each track gets a board per car class next to the All cars board. Players see them with /laps followed by the track and the class."}</p>
    <p className="small muted">{"Classes go by car model. Two cars of the same model can still have very different engines and parts."}{" "}
      {"Mod cars and cars the server can't tell go in Open."}{" "}{"/class looks at the player's first car."}</p>
    {canEdit && !d.plugin && <p className="small" style={{ color: "var(--warn-ink)" }}>{"The EasyServer plugin isn't on this server yet - run the installer again."}</p>}
    {canEdit ? <ClassEditor key={classesKey(d)} d={d} changed={changed} />
      : <><ClassRows classes={d.classes} by={carsByClass(d.classes, d.over, d)} />
        {Object.keys(d.over).length > 0 && <div className="small" style={{ marginTop: 6 }}><b>{"Moved cars"}</b>
          {Object.keys(d.over).sort().map(m => { const c = d.classes.find(x => x.id === d.over[m]);
            return <div key={m}><span className="mono">{m}</span>{" → "}{c ? <ClassName id={c.id} name={c.name} /> : <span className="mono">{d.over[m]}</span>}</div>; })}</div>}</>}
    {canEdit && d.can_fill && <div style={{ marginTop: 12 }}>
      <button className="btn sm" disabled={busy} onClick={fill}>{"Fill classes from old times"}</button>
      <p className="small muted" style={{ margin: "6px 0 0" }}>{"Copies each player's old best lap into the class of the car they drove. Names that look like guest names are skipped; old times don't say for sure who was a guest."}</p></div>}
  </div>);
}

/* ================================================================== player profiles */
// Any player name on the Players page opens their profile (for people who may moderate).
const PROFILE = { open: null };
export const Who = ({ name, bold = true }) => {
  const can = canSeeProfiles();
  if (!can) return bold ? <b>{name}</b> : <span>{name}</span>;
  return <button type="button" className={"who" + (bold ? " b" : "")} onClick={() => PROFILE.open && PROFILE.open(name)} title={`${name}'s profile`}>{name}</button>;
};
function canSeeProfiles() {
  const r = L.myRole();
  if (r && r.perms) return r.perms.includes("players");
  return (r ? r.role : S().SESSION.role) !== "viewer";
}

// A daily or weekly challenge's name, from its kind and target (the kinds of CHAL_CAT in dashboard.py).
// One whole sentence per kind and count, so each one can be translated as it is.
export const chalTitle = (kind, n) => {
  switch (kind) {
    case "km": return `Drive ${n} km`;
    case "races": return n === 1 ? "Finish a race" : `Finish ${n} races`;
    case "wins": return n === 1 ? "Win a race" : `Win ${n} races`;
    case "party": return n === 1 ? "Play a party game" : `Play ${n} party games`;
    case "derby": return n === 1 ? "Finish a demolition derby" : `Finish ${n} demolition derbies`;
    case "cnr": return n === 1 ? "Play a round of cops and robbers" : `Play ${n} rounds of cops and robbers`;
    case "tracks": return `Finish races on ${n} different tracks`;
    case "partywin": return n === 1 ? "Win a party game" : `Win ${n} party games`;
    case "busts": return n === 1 ? "Bust a robber" : `Bust ${n} robbers`;
    case "jobs": return n === 1 ? "Make a delivery" : `Make ${n} deliveries`;
    default: return kind || "?";
  }
};

const chalHist = h => {
  const title = chalTitle(h.kind, h.goal);
  if (h.reward > 0) return h.period === "w" ? `Completed a weekly challenge: ${title} (+${h.reward} credits)` : `Completed a daily challenge: ${title} (+${h.reward} credits)`;
  return h.period === "w" ? `Completed a weekly challenge: ${title}` : `Completed a daily challenge: ${title}`;
};

// A place in the track of the week (the "totwwin" event; only paid places are logged, also with 0 credits when
// credits are off): the track's name as the game saved it.
const totwHist = h => {
  if (h.place === 1) return h.reward > 0 ? `Won the track of the week on ${h.track} (+${h.reward} credits)` : `Won the track of the week on ${h.track}`;
  return h.reward > 0 ? `Place ${h.place} in the track of the week on ${h.track} (+${h.reward} credits)` : `Place ${h.place} in the track of the week on ${h.track}`;
};

// "Today: 1 of 2 done · This week: 0 of 2 done", only when some current challenge has progress. A period with no
// challenges (nothing picked: the games they need are off, or the server was off since midnight) is left out
// rather than shown as "0 of 0 done"; each case is a whole sentence for the translators.
const chalNow = c => {
  const all = [...c.day, ...c.week];
  if (!all.some(x => x.progress > 0 || x.done)) return null;
  const n = list => list.filter(x => x.done).length;
  if (!c.week.length) return `Today: ${n(c.day)} of ${c.day.length} done`;
  if (!c.day.length) return `This week: ${n(c.week)} of ${c.week.length} done`;
  return `Today: ${n(c.day)} of ${c.day.length} done · This week: ${n(c.week)} of ${c.week.length} done`;
};

// The 15 name colours players can buy (BeamMP's ^1-^f; dashboard.py LOOK_COLOURS, the plugin's G.looks.COLOURS).
// The names are literals here so they are found for translation, with a capital letter because tools/i18n.py
// takes a lower-case single word ("teal") for code and never offers it to the translators.
export const LOOK_NAMES = { 1: "Dark blue", 2: "Dark green", 3: "Teal", 4: "Dark red", 5: "Purple", 6: "Orange", 7: "Grey",
  8: "Dark grey", 9: "Blue", a: "Green", b: "Aqua", c: "Red", d: "Pink", e: "Yellow", f: "White" };
export const lookName = c => LOOK_NAMES[c] || String(c || "?");

// "Owns 2 titles and 1 name colour": one whole sentence for each singular/plural pair, and for only titles or
// only colours (never "0 titles and 2 name colours")
const ownsLooks = (n, m) => !m ? (n === 1 ? "Owns 1 title" : `Owns ${n} titles`)
  : !n ? (m === 1 ? "Owns 1 name colour" : `Owns ${m} name colours`)
  : n === 1 ? (m === 1 ? "Owns 1 title and 1 name colour" : `Owns 1 title and ${m} name colours`)
  : (m === 1 ? `Owns ${n} titles and 1 name colour` : `Owns ${n} titles and ${m} name colours`);
// what a player wears, each part its own text so each sentence is translated on its own
const WornLooks = ({ lk }) => <div>{lk.title && <span>{`Title: ${"[" + lk.title + "]"}`}</span>}{lk.title && lk.colour && " · "}
  {lk.colour && <span>{`Name colour: ${lookName(lk.colour)}`}</span>}</div>;

// a delivery job (1.23.0): one that counted, with or without credits, or one that didn't (too fast, or not driven)
const jobHist = h => {
  const km = ((h.m || 0) / 1000).toFixed(1);
  if (!h.ok) return `A delivery from ${h.from} to ${h.to} didn't count`;
  return h.paid > 0 ? `Delivered from ${h.from} to ${h.to} (${km} km, +${h.paid} credits)` : `Delivered from ${h.from} to ${h.to} (${km} km)`;
};

const evText = h => {
  const by = h.by ? ` by ${h.by}` : "";
  switch (h.ev) {
    case "kick": return `Kicked${by}${h.reason ? ": " + h.reason : ""}`;
    case "ban": return `Banned${by} ${h.until ? "until " + L.fmtTime(h.until) : "forever"}${h.reason ? ": " + h.reason : ""}`;
    case "unban": return `Unbanned${by}`;
    case "mute": return `Muted for ${h.minutes} min${by}`;
    case "report": return `Reported by ${h.by}${h.reason ? ": " + h.reason : ""}`;
    case "votekick": return `Vote kick started by ${h.by}${h.reason ? ": " + h.reason : ""}`;
    case "vehblock": return `Spawned a blocked car (${h.jbm || "?"})`;
    case "vehspam": return "Spawned cars too fast";
    case "refused": return h.why === "banned" ? "Tried to join while banned" : h.why === "maintenance" ? "Tried to join during maintenance"
      : FULL_WHY.includes(h.why) ? "The server was full" : "Wasn't let in";
    case "denied": return "Not on the allow-list";
    case "lap": return lapHist(h);
    case "racepos": return `Race on ${h.track}: P${h.pos} of ${h.of}${h.time ? " in " + h.time : ""}`;
    case "bust": return h.me === "cop" ? `Busted ${h.robber} (cops and robbers)` : `Busted by ${h.cop} (cops and robbers)`;
    case "badge": return `Earned the badge ${h.title || ""}`;
    case "trap": return `Speed trap record at ${h.trap}: ${Math.round(h.kmh || 0)} km/h`;
    case "buy": return `Bought ${h.jbm} for ${h.price} credits`;
    case "chal": return chalHist(h);
    case "totwwin": return totwHist(h);
    case "job": return jobHist(h);
    case "afkkick": return `Left the server after ${h.mins} minutes away (AFK kick)`; // AFK kick (1.24): plain info, not red
    case "pingkick": return `Left the server because of high ping (about ${h.ms} ms, limit ${h.limit} ms)`; // 1.27 high-ping kick: plain info
    case "daily": return h.streak >= 2 ? `Daily reward: +${h.n} credits, day ${h.streak} in a row` : `Daily reward: +${h.n} credits`; // 1.27
    case "buylook": return h.look === "title" ? `Bought the title ${"[" + (h.text || h.id) + "]"} for ${h.price} credits`
      : `Bought the name colour ${lookName(h.id)} for ${h.price} credits`;
    case "moneyop": {
      const who = h.by || "dashboard";
      switch (h.op) {
        case "give": return `${who} gave ${h.amount} credits`;
        case "take": return `${who} took ${h.amount} credits`;
        case "car": return `${who} unlocked ${h.text}`;
        case "uncar": return `${who} removed ${h.text}`;
        case "move": return `${who} moved the credits and cars to ${h.text}`;
        case "forget": return `${who} deleted the credits and unlocked cars`;
        case "title": return `${who} gave the title ${"[" + h.text + "]"}`;
        case "untitle": return `${who} removed the title ${"[" + h.text + "]"}`;
        case "colour": return `${who} gave the name colour ${lookName(h.text)}`;
        case "uncolour": return `${who} removed the name colour ${lookName(h.text)}`;
        default: return h.ev;
      }
    }
    default: return h.ev;
  }
};
// a full server (reserved places on) isn't the player's fault: shown as plain information, not in red
const FULL_WHY = ["full", "reserved_full"];
const evKind = (ev, why) => ev === "refused" && FULL_WHY.includes(why) ? "info"
  : ["kick", "ban", "vehblock", "vehspam", "refused"].includes(ev) ? "bad" : ["mute", "report", "votekick", "denied"].includes(ev) ? "warn" : "info";

export function ProfileHost({ onBan }) {
  const [name, setName] = useState(null);
  useEffect(() => { PROFILE.open = setName; return () => { PROFILE.open = null; }; }, []);
  return name ? <Profile name={name} close={() => setName(null)} onBan={onBan} /> : null;
}

function Profile({ name, close, onBan }) {
  const [p, setP] = useState(null), [err, setErr] = useState(""), [note, setNote] = useState("");
  const box = useRef(null), back = useRef(document.activeElement);
  const load = async () => { try { setP(await L.api("/api/players/profile?name=" + encodeURIComponent(name))); setErr(""); } catch (e) { setErr(e.message); } };
  useEffect(() => { load(); }, [name]);
  useEffect(() => {
    const key = e => { if (e.key === "Escape") close(); };
    addEventListener("keydown", key);
    box.current && box.current.focus();
    return () => { removeEventListener("keydown", key); back.current && back.current.focus && back.current.focus(); };
  }, []);
  const addNote = async () => {
    const t = note.trim(); if (!t) return;
    try { const r = await L.api("/api/players/note", { json: { name: p.name, text: t } }); setNote(""); setP({ ...p, notes: r.notes }); } catch (e) { L.toast(e.message, 6000); }
  };
  const delNote = async id => { try { const r = await L.api("/api/players/note", { json: { name: p.name, delete: id } }); setP({ ...p, notes: r.notes }); } catch (e) { L.toast(e.message); } };
  const act = async body => { try { const r = await L.api("/api/players/act", { json: body }); L.toast(r.note); } catch (e) { L.toast(e.message); } };
  // a moderator's choice wins over the player's: a hidden page doesn't open even while the player has it on
  const hidePage = async hidden => {
    try { const r = await L.api("/api/profiles/hide", { json: { name: p.name, state: hidden ? "hidden" : "shown" } }); L.toast(r.note); load(); }
    catch (e) { L.toast(e.message); }
  };
  const Stat = ({ label, value }) => <div className="pstat"><div className="small muted">{label}</div><b>{value}</b></div>;
  return (<div className="modalbg" onClick={e => { if (e.target === e.currentTarget) close(); }}>
    <div className="card profile" role="dialog" aria-modal="true" aria-label={`${name}'s profile`} tabIndex={-1} ref={box}>
      <div className="row"><h2 style={{ margin: 0, fontSize: 19 }}>{p ? p.name : name}</h2>
        {p && p.online && <span className="pill good"><span className="dot" />Online</span>}
        {p && p.ban && <span className="pill bad"><span className="dot" />{p.ban.until ? `Banned until ${L.fmtTime(p.ban.until)}` : "Banned"}</span>}
        {p && p.public && (p.public.hidden ? <span className="pill bad"><span className="dot" />{"Hidden"}</span>
          : p.public.state === "on" && <span className="pill good"><span className="dot" />{"Public page"}</span>)}
        <span className="spacer" /><button className="btn sm" onClick={close}>Close</button></div>
      {!p ? (err ? <p className="small muted">{err}</p> : <div className="skel" style={{ height: 120, marginTop: 14 }} />) : <>
        {!p.seen && <p className="small muted">This name hasn't played on this server in the last year.</p>}
        <div className="pstats">
          <Stat label="Time played" value={L.fmtDur(p.seconds)} />
          <Stat label="Last 30 days" value={L.fmtDur(p.seconds_30d)} />
          <Stat label="Sessions" value={p.sessions} />
          <Stat label="Last seen" value={p.online ? "Now" : p.last_seen ? L.ago(p.last_seen) : "-"} />
        </div>
        {(p.elsewhere || []).length > 0 && <div className="small" style={{ marginTop: 8 }}><b>On your other servers</b>{p.elsewhere.map(o => <div key={o.id} className="muted">{`${o.server}: ${L.fmtDur(o.seconds)} played · ${o.online ? "online now" : o.last_seen ? "last seen " + L.ago(o.last_seen) : "-"}${o.laps[0] ? ` · best lap ${o.laps[0].time} on ${o.laps[0].track}` : ""}${o.drift ? ` · best drift ${o.drift.score}` : ""}`}</div>)}</div>}
        {p.first_seen && <p className="small muted" style={{ margin: "4px 0 0" }}>{`First played ${L.fmtTime(p.first_seen)}${p.reports_by ? ` · sent ${p.reports_by === 1 ? "1 report" : p.reports_by + " reports"}` : ""}`}</p>}
        <div className="row" style={{ gap: 6, marginTop: 12 }}>
          {p.online && <><button className="btn sm" onClick={() => act({ action: "mute", name: p.name, minutes: 10 })}>Mute 10 min</button>
            <button className="btn sm" onClick={() => act({ action: "kick", name: p.name, minutes: 10 })}>Kick</button></>}
          {p.public && <button className="btn sm" onClick={() => hidePage(!p.public.hidden)}>{p.public.hidden ? "Show public page" : "Hide public page"}</button>}
          {!p.ban && onBan && <button className="btn sm danger" onClick={() => { close(); onBan(p.name); }}>Ban…</button>}</div>
        {(p.laps.length > 0 || (p.class_laps || []).length > 0 || p.records) && <><h3 className="ph">Driving</h3>
          <div className="small">{p.laps.map(l => <div key={l.track}>{`${l.track}: `}<span className="mono">{l.time}</span>{` · P${l.pos} of ${l.of}${l.car ? " · " + l.car : ""}`}</div>)}
            {(p.class_laps || []).length > 0 && <div style={{ marginTop: 4 }}><b>{"By class"}</b>
              {/* the track and an own class's name as written; a built-in class's name and the place translated */}
              {p.class_laps.map(l => <div key={l.track + "/" + l.cls}><span data-notr>{l.track}</span>{", "}<ClassName id={l.cls} name={l.class} />{": "}
                <span className="mono">{l.time}</span>{` · P${l.pos} of ${l.of}`}</div>)}</div>}
            {p.records && <div className="muted">{`Top speed ${p.records.speed} km/h · ${p.records.dist} km driven`}</div>}</div></>}
        {(p.totw_wins > 0 || (p.games && (p.games.all || p.games.badges.length > 0)) || p.jobs || p.champ || p.challenges) && <><h3 className="ph">Games</h3>
          <div className="small">{p.champ && <div>{`Championship: place ${p.champ.pos} of ${p.champ.of}, ${p.champ.points} points`}
            <span className="muted" data-notr>{" · " + p.champ.name}</span></div>}
            {p.games && p.games.all && <div>{[`${p.games.all.races === 1 ? "1 race" : p.games.all.races + " races"}, ${p.games.all.wins === 1 ? "1 win" : p.games.all.wins + " wins"}`,
            p.games.all.cnr ? `${p.games.all.cnr === 1 ? "1 game" : p.games.all.cnr + " games"} of cops and robbers: ${p.games.all.busts} busts, ${p.games.all.escapes} getaways` : null,
            `${p.games.all.laps === 1 ? "1 timed lap" : p.games.all.laps + " timed laps"}`].filter(Boolean).join(" · ")}</div>}
            {p.games && p.games.badges.length > 0 && <div className="muted">{"Badges: " + p.games.badges.map(b => b.title).join(", ")}</div>}
            {p.challenges && <div>{`Challenges: ${p.challenges.total} completed`}</div>}
            {p.challenges && chalNow(p.challenges) && <div className="muted">{chalNow(p.challenges)}</div>}
            {p.jobs && <div>{`Deliveries: ${p.jobs.n}`}</div>}
            {p.totw_wins > 0 && <div>{`Track of the week wins: ${p.totw_wins}`}</div>}</div></>}
        {p.money && <><h3 className="ph">Money</h3>
          <div className="small"><div>{`${p.money.balance === 1 ? "1 credit" : `${p.money.balance.toLocaleString()} credits`}`}{" · "}
            {p.money.cars === 1 ? "1 car unlocked" : `${p.money.cars} cars unlocked`}</div>
            {/* starting credits count as given by the owner, as in the plugin's wallet */}
            <div className="muted">{`Earned ${p.money.from_play.toLocaleString()} from driving and ${p.money.from_games.toLocaleString()} from games, got ${p.money.from_owner.toLocaleString()} from admins and starting credits, spent ${p.money.spent.toLocaleString()}.`}</div>
            {/* the daily reward (1.27): the server sends the streak only while it is still going */}
            {p.money.streak > 0 && <div className="muted">{p.money.streak === 1 ? "Daily reward streak: 1 day" : `Daily reward streak: ${p.money.streak} days in a row`}</div>}
            {p.money.looks && (p.money.looks.title || p.money.looks.colour) && <WornLooks lk={p.money.looks} />}
            {p.money.looks && (p.money.looks.titles > 0 || p.money.looks.colours > 0) && <div className="muted">{ownsLooks(p.money.looks.titles, p.money.looks.colours)}</div>}</div></>}
        <h3 className="ph">Notes <span className="small muted" style={{ fontWeight: 400 }}>only your team sees these</span></h3>
        <div className="row" style={{ gap: 8, flexWrap: "nowrap" }}><input type="text" maxLength={500} placeholder="Warned about ramming at spawn…" value={note}
          onChange={e => setNote(e.target.value)} onKeyDown={e => { if (e.key === "Enter") addNote(); }} /><button className="btn sm primary" onClick={addNote}>Add</button></div>
        {p.notes.map(n => <div key={n.id} className="pnote"><div>{n.text}</div><div className="small muted">{`${n.by} · ${L.fmtTime(n.t)} · `}
          <button type="button" className="linkbtn" onClick={() => delNote(n.id)}>Delete</button></div></div>)}
        <h3 className="ph">History</h3>
        {p.history.length ? <div className="phist">{p.history.map((h, i) => <div key={i} className={"issue " + evKind(h.ev, h.why)}>
          <span className="ic">{evKind(h.ev, h.why) === "bad" ? "!" : evKind(h.ev, h.why) === "warn" ? "⚠" : "i"}</span><span>{evText(h)}</span><span className="ln">{L.ago(h.t)}</span></div>)}</div>
          : <p className="small muted">Nothing on record - no kicks, bans, mutes or reports.</p>}
      </>}
    </div></div>);
}

/* ================================================================== performance (Health page) */
const SERIES = [
  { i: 1, title: "Processor", unit: "%", max: 100, fmt: v => Math.round(v) + "%" },
  { i: 2, title: "Memory used", unit: "%", max: 100, fmt: v => Math.round(v) + "%" },
  { i: 3, title: "Upload", unit: "Mbit/s", fmt: v => v.toFixed(1) + " Mbit/s" },
  { i: 4, title: "Players", unit: "", fmt: v => String(Math.round(v)) },
  { i: 5, title: "Average ping", unit: "ms", fmt: v => Math.round(v) + " ms" },
];

function LineChart({ rows, s, range }) {
  const ref = useRef(null), [w, setW] = useState(320), [hover, setHover] = useState(null);
  useEffect(() => {
    const el = ref.current; if (!el) return;
    const ro = new ResizeObserver(() => setW(Math.max(200, el.clientWidth)));
    ro.observe(el); return () => ro.disconnect();
  }, []);
  const H = 110, P = 4;
  const pts = rows.filter(r => r[s.i] !== null && r[s.i] !== undefined);
  const t0 = rows.length ? rows[0][0] : 0, t1 = rows.length ? rows[rows.length - 1][0] : 1;
  const top = s.max || Math.max(1, ...pts.map(r => r[s.i])) * 1.15;
  const x = t => P + (t1 > t0 ? (t - t0) / (t1 - t0) : 0) * (w - 2 * P), y = vv => H - P - (vv / top) * (H - 2 * P);
  let d = "", prev = null;
  for (const r of rows) {
    const vv = r[s.i];
    if (vv === null || vv === undefined) { prev = null; continue; }
    d += (prev === null || r[0] - prev > (range === "day" ? 900 : 5400) ? "M" : "L") + x(r[0]).toFixed(1) + "," + y(vv).toFixed(1);
    prev = r[0];
  }
  const last = pts.length ? pts[pts.length - 1][s.i] : null;
  const move = e => {
    const b = e.currentTarget.getBoundingClientRect(), tx = t0 + (e.clientX - b.left - P) / (w - 2 * P) * (t1 - t0);
    let best = null; for (const r of pts) if (!best || Math.abs(r[0] - tx) < Math.abs(best[0] - tx)) best = r;
    setHover(best);
  };
  const fmtT = t => range === "day" ? L.fmtHour(t) : L.fmtClock(t);
  return (<div className="perf">
    <div className="row" style={{ alignItems: "baseline" }}><span className="small">{s.title}</span><span className="spacer" />
      <b className="small" style={{ fontVariantNumeric: "tabular-nums" }}>{hover ? s.fmt(hover[s.i]) : last !== null ? s.fmt(last) : "-"}</b></div>
    <div ref={ref} style={{ position: "relative" }}>
      {pts.length ? <svg width={w} height={H} role="img" aria-label={`${s.title}, ${range === "day" ? "last 24 hours" : "last 7 days"}, now ${last !== null ? s.fmt(last) : "unknown"}`}
        onMouseMove={move} onMouseLeave={() => setHover(null)} style={{ display: "block", touchAction: "pan-y" }}>
        {s.max && [50].map(g => <line key={g} x1={P} x2={w - P} y1={y(g)} y2={y(g)} stroke="var(--line)" strokeDasharray="3 4" />)}
        <line x1={P} x2={w - P} y1={H - P} y2={H - P} stroke="var(--line-strong)" />
        <path d={d} fill="none" stroke="var(--accent)" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
        {hover && <><line x1={x(hover[0])} x2={x(hover[0])} y1={P} y2={H - P} stroke="var(--muted)" strokeWidth="1" />
          <circle cx={x(hover[0])} cy={y(hover[s.i])} r="4" fill="var(--accent)" stroke="var(--surface)" strokeWidth="2" /></>}
      </svg> : <div className="small muted" style={{ height: H, display: "grid", placeItems: "center" }}>No data yet</div>}
      {hover && <div className="small muted" style={{ position: "absolute", top: 0, left: 6 }}>{fmtT(hover[0])}</div>}
    </div></div>);
}

export function Performance() {
  const [range, setRange] = useState("day");
  const [d, again, , err] = useLoad("/api/resources?range=" + range, [range]);
  if (!d) return <CardWait err={err} retry={again} style={{ marginTop: 16 }} />;
  const rows = d.series || [];
  const hasPing = rows.some(r => r[5] !== null && r[5] !== undefined);
  return (<div className="card" style={{ marginTop: 16 }}>
    <div className="row"><div><h2 style={{ margin: 0 }}>Performance</h2>
      <p className="small muted" style={{ margin: "4px 0 0" }}>How hard this computer works, and how laggy it is for players. You get a notification when it's too much for a few minutes.</p></div>
      <span className="spacer" /><div className="seg" role="group" aria-label="Time range">
        <button className={range === "day" ? "on" : ""} aria-pressed={range === "day"} onClick={() => setRange("day")}>24 hours</button>
        <button className={range === "week" ? "on" : ""} aria-pressed={range === "week"} onClick={() => setRange("week")}>7 days</button></div></div>
    {rows.length < 2 ? <Empty title="Collecting data">The graphs fill in over the next few minutes - one point every minute.</Empty>
      : <div className="grid g2" style={{ marginTop: 12 }}>{SERIES.filter(s => s.i !== 5 || hasPing).map(s => <LineChart key={s.i} rows={rows} s={s} range={range} />)}</div>}
    {rows.length >= 2 && !hasPing && <p className="small muted" style={{ marginTop: 8 }}>The ping graph appears once players are online with the updated EasyServer plugin.</p>}
  </div>);
}

/* ================================================================== first-time setup checklist (Overview) */
const STEPS = {
  name: ["Give your server a name", "It's what players see in the server list.", "Open Config"],
  authkey: ["Add an AuthKey", "The server can't start without one. It's free at keymaster.beammp.com.", "Add AuthKey"],
  mods: ["Add some mods", "Maps and cars from the BeamNG repository, virus-checked. Or keep it vanilla.", "Add mods"],
  reach: ["Check friends can reach it", "The Health page tests your port forwarding from outside.", "Run the check"],
  invite: ["Invite your friends", "A ready-made message for Discord or WhatsApp with everything they need.", "Copy invite"],
  alerts: ["Get alerts on your phone", "Crashes, reports and updates on Discord, your phone or by email.", "Set it up"],
};
// 1.26: a read-only account sees how far the setup is, without buttons it may not press
const viewerOnly = () => { const r = L.myRole(); return !(r && r.perms) && (r ? r.role : S().SESSION.role) === "viewer"; };
export function Checklist() {
  const [d, again] = useLoad("/api/checklist");
  const [busy, setBusy] = useState(false);
  if (!d || d.hidden || d.done >= d.total) return null;
  const post = async body => { setBusy(true); try { await L.api("/api/checklist", { json: body }); await again(); } catch (e) { L.toast(e.message); } setBusy(false); };
  const go = it => {
    if (it.go === "invite") { L.openInvite(); post({ invited: true }); return; }
    if (it.go === "config" && it.id === "authkey") { L.bridge.show("config"); return; }
    L.bridge.show(it.go);
  };
  const pct = Math.round(d.done / d.total * 100), viewer = viewerOnly();
  return (<div className="card checklist" style={{ margin: "16px 0" }}>
    <div className="row"><div><h2 style={{ margin: 0 }}>Get your server ready</h2>
      <p className="small muted" style={{ margin: "4px 0 0" }}>{`${d.done} of ${d.total} done. Each step ticks itself off when it's done.`}</p></div>
      <span className="spacer" />{!viewer && <button className="btn sm ghost" disabled={busy} onClick={() => post({ hidden: true })}>Hide</button>}</div>
    <div className="bar" style={{ margin: "12px 0 6px" }} role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label="Setup progress"><i style={{ width: pct + "%" }} /></div>
    <ol className="steps">{d.items.map(it => { const s = STEPS[it.id], ok = it.done || it.skipped; return (
      <li key={it.id} className={ok ? "ok" : ""}>
        <span className="tick" aria-hidden="true">{ok ? "✓" : ""}</span>
        <div><b>{s[0]}</b>{it.skipped && !it.done && <span className="small muted">{" (skipped)"}</span>}{!ok && <div className="small muted">{s[1]}</div>}</div>
        <span className="spacer" />
        {!ok && !viewer && <><button className="btn sm" onClick={() => go(it)}>{s[2]}</button>
          <button className="btn sm ghost" disabled={busy} onClick={() => post({ skip: it.id })}>Skip</button></>}
        {it.skipped && !it.done && !viewer && <button className="btn sm ghost" disabled={busy} onClick={() => post({ skip: it.id, on: false })}>Undo</button>}
      </li>); })}</ol>
    {L.dialogs.feedback && <p className="small muted" style={{ margin: "8px 0 0" }}>{"Stuck on a step? "}<button type="button" className="linkbtn" onClick={() => L.dialogs.feedback({})}>Send feedback</button></p>}
  </div>);
}

/* ================================================================== quick search (Ctrl+K) */

export function QuickSearch() {
  const [open, setOpen] = useState(false), [q, setQ] = useState(""), [sel, setSel] = useState(0);
  const input = useRef(null), back = useRef(null);
  useEffect(() => {
    const key = e => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); back.current = document.activeElement; setOpen(o => !o); }
      else if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName) && !document.activeElement.isContentEditable) { e.preventDefault(); back.current = document.activeElement; setOpen(true); }
    };
    addEventListener("keydown", key);
    window.esQuickSearch = () => { back.current = document.activeElement; setOpen(true); };
    return () => { removeEventListener("keydown", key); delete window.esQuickSearch; };
  }, []);
  useEffect(() => { if (open) { setQ(""); setSel(0); setTimeout(() => input.current && input.current.focus(), 0); } else if (back.current && back.current.focus) back.current.focus(); }, [open]);
  const allowed = new Set(L.myTabs().map(t => t[0]));
  const hits = useMemo(() => {
    const words = q.toLowerCase().split(/\s+/).filter(Boolean);
    const list = PLACES.filter(p => allowed.has(p[0]) && placeShown(p, S().SESSION.container)).map(p => {
      const label = L.tr ? L.tr(p[1]) : p[1];
      const name = (label + " " + p[1]).toLowerCase(), more = p[2].toLowerCase();
      const at = (txt, w) => (" " + txt).includes(" " + w);       // a word that starts with what was typed
      // whole-word matches in the name count most, then in the extra words, then anywhere
      const one = w => at(name, w) ? 6 : at(more, w) ? 4 : name.includes(w) ? 2 : more.includes(w) ? 1 : 0;
      const score = words.length ? (words.every(w => one(w) > 0) ? words.reduce((sum, w) => sum + one(w), 0) : -1) : 1;
      return { p, label, score };
    }).filter(x => x.score > 0);
    list.sort((a, b) => b.score - a.score);
    return list.slice(0, 9);
  }, [q]);
  if (!open) return null;
  const go = h => {
    setOpen(false);
    // every setting, not just Normal. 1.26 (V-8): the flag is read when Settings opens, and the event is sent
    // again after it opened, so it also works when Settings was already on screen
    const settings = h.p[0] === "settings", all = () => { window.esSettingsAll = true; dispatchEvent(new Event("es-settings-all")); };
    if (settings) all();
    L.bridge.show(h.p[0]);
    if (settings) { window.esSettingsAll = true; setTimeout(all, 0); }
    // after the page opens, scroll to the part that was picked and light it up for a moment
    const want = h.p[1].toLowerCase(), tr = (h.label || "").toLowerCase();
    let tries = 0;
    const find = () => {
      // a card whose title isn't a heading names its place with data-place (the English name)
      const el = [...document.querySelectorAll("main [data-place]")].find(e => e.dataset.place === h.p[1])
        || [...document.querySelectorAll("main h1, main h2, main h3, main .toggle b, main summary")]
          .find(e => { const t = e.textContent.trim().toLowerCase(); return t === want || t === tr || t.startsWith(want) || (tr && t.startsWith(tr)); });
      if (el) { revealIn(el); const box = el.closest(".card") || el; box.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); box.classList.add("found"); setTimeout(() => box.classList.remove("found"), 1800); }
      else if (++tries < 25) { if (settings && tries === 5) all(); setTimeout(find, 120); }
    };
    setTimeout(find, 150);
  };
  const key = e => {
    if (e.key === "Escape") setOpen(false);
    else if (e.key === "ArrowDown") { e.preventDefault(); setSel(s => Math.min(hits.length - 1, s + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setSel(s => Math.max(0, s - 1)); }
    else if (e.key === "Enter" && hits[sel]) go(hits[sel]);
  };
  const pageName = id => (L.TABS.find(t => t[0] === id) || [id, id])[1];
  return (<div className="modalbg qsbg" onClick={e => { if (e.target === e.currentTarget) setOpen(false); }}>
    <div className="card qs" role="dialog" aria-modal="true" aria-label="Quick search">
      <input ref={input} type="text" role="combobox" aria-expanded="true" aria-controls="qs-list" aria-activedescendant={hits[sel] ? "qs-" + sel : undefined}
        placeholder="Search pages and settings… (port, ban, backup)" value={q} onChange={e => { setQ(e.target.value); setSel(0); }} onKeyDown={key} />
      <ul id="qs-list" role="listbox">{hits.map((h, i) => <li key={h.p[0] + h.p[1]} id={"qs-" + i} role="option" aria-selected={i === sel}
        className={i === sel ? "on" : ""} onMouseEnter={() => setSel(i)} onClick={() => go(h)}>
        <span>{h.label}</span><span className="small muted">{pageName(h.p[0])}</span></li>)}
        {!hits.length && <li className="small muted" style={{ cursor: "default" }}>Nothing found. Try another word.</li>}</ul>
      <div className="small muted qsfoot"><span><kbd>↑</kbd> <kbd>↓</kbd> to move, <kbd>Enter</kbd> to open, <kbd>Esc</kbd> to close</span></div>
    </div></div>);
}
