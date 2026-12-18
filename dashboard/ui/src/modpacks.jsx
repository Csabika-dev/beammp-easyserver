// Mods page: the ready-made mod packs (lists of mods on the official BeamNG repository, shipped in
// dashboard/modpacks.json) and the progress of a batch of downloads (from a pack or a share code).
// Mod titles come from beamng.com: they are only ever shown as React text, never translated. The packs' own names,
// descriptions and themes are ours (modpacks.json) and are translated like the rest of the page (1.21.1).
import { useEffect, useRef, useState } from "react";
import * as L from "./legacy.js";
import { Fold, Oops, SkelLines, plural } from "./ui.jsx";

const NEW_TAB = { target: "_blank", rel: "noopener noreferrer" };
// The page link is always built from the id here, never taken from a response.
const pageOf = id => `https://www.beamng.com/resources/${Number(id) | 0}/`;
const mods = n => n === 1 ? "1 mod" : `${n} mods`;
// Sizes ("mb") come from the pack file: whole MB on the day the list was made. A mod without one counts as 0,
// and then a total says "at least".
const okMb = v => typeof v === "number" && v > 0 && isFinite(v);
const mbText = v => L.fmtSize(v * 1048576);
const sizeOf = list => list.reduce((a, m) => [a[0] + (okMb(m.mb) ? m.mb : 0), a[1] && okMb(m.mb)], [0, true]);
function packLine(n, mb, all) {
  if (!okMb(mb)) return mods(n);
  const s = mbText(mb);
  if (all) return n === 1 ? `1 mod · about ${s}` : `${n} mods · about ${s}`;
  return n === 1 ? `1 mod · at least ${s}` : `${n} mods · at least ${s}`;
}
function tickedLine(n, mb, all) {
  if (n === 0) return "Nothing ticked.";
  if (!okMb(mb)) return n === 1 ? "1 mod ticked. Its size isn't known." : `${n} mods ticked. Their size isn't known.`;
  const s = mbText(mb);
  if (all) return n === 1 ? `1 mod ticked, about ${s} to download.` : `${n} mods ticked, about ${s} to download.`;
  return n === 1 ? `1 mod ticked, at least ${s} to download.` : `${n} mods ticked, at least ${s} to download.`;
}
// Map packs (1.22). The count comes first, as on the car packs, so the rows line up (V-20).
const MAP_BIG_MB = 5120;
const isMaps = p => !!p && p.kind === "maps";          // a pack without kind (an older server) is cars
function mapPackLine(n, mb, all) {
  if (!okMb(mb)) return n === 1 ? "1 map" : `${n} maps`;
  const s = mbText(mb);
  if (all) return n === 1 ? `1 map · about ${s}` : `${n} maps · about ${s}`;
  return n === 1 ? `1 map · at least ${s}` : `${n} maps · at least ${s}`;
}
function mapTickedLine(n, mb, all) {
  if (n === 0) return "Nothing ticked.";
  if (!okMb(mb)) return n === 1 ? "1 map ticked. Its size isn't known." : `${n} maps ticked. Their size isn't known.`;
  const s = mbText(mb);
  if (all) return n === 1 ? `1 map ticked, about ${s} to download.` : `${n} maps ticked, about ${s} to download.`;
  return n === 1 ? `1 map ticked, at least ${s} to download.` : `${n} maps ticked, at least ${s} to download.`;
}
function listDate(s) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s || ""));
  if (!m || +m[2] < 1 || +m[2] > 12) return "";
  try { return new Date(Date.UTC(+m[1], +m[2] - 1, +m[3])).toLocaleDateString(L.locale(), { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }); }
  catch (e) { return m[0]; }
}
// Where the lists come from (the shipped file, or the website's newer copy).
function listsLine(date, d) {
  if (d.source === "web") return `Lists from ${date}, updated from the EasyServer website.`;
  if (!d.web) return `Lists from ${date}.`;
  return d.web.on ? `Lists from ${date}. New lists come from the EasyServer website once a day.` : `Lists from ${date}. Getting new lists from the website is off (Settings → Notify me about).`;
}
// GET /api/mods/packs/batch may answer {"batch": {...} | null} or the batch itself.
// "May be broken" (1.22): one plain sentence per reason code. w is a mod's warning from GET /api/mods
// ({codes, log_n, log_last}), or nothing on a pack card.
export function warnReason(c, w) {
  if (c === "zip") return "The file is damaged (it isn't a readable .zip). Players can't download it.";
  if (c === "gone") return "beamng.com doesn't offer this mod any more (it was removed, hidden or made paid).";
  if (c === "outdated") return "On beamng.com it's marked \"Outdated\": it may not work with the current game.";
  if (c === "unsupported") return "On beamng.com it's marked \"Unsupported\": it may not work with the current game.";
  if (c !== "log") return "";
  const n = (w && w.log_n) || 0, t = w && w.log_last;
  if (!n || !t) return "The server log named it in errors or warnings.";
  return n === 1 ? `The server log named it in an error or warning (${L.ago(t)}).` : `The server log named it in ${n} errors or warnings (the last one ${L.ago(t)}).`;
}
const warnCodes = m => Array.isArray(m.warn) ? m.warn : [];
const batchOf = r => !r || typeof r !== "object" ? null : r.batch !== undefined ? (r.batch && typeof r.batch === "object" ? r.batch : null) : Array.isArray(r.items) ? r : null;
const isRunning = b => !!b && typeof b === "object" && !b.finished;

/* ---------------- one car (or add-on) of an open pack */
function Car({ m, ticked, onTick, locked, map }) {
  const on = m.state === "on", off = m.state === "off";
  return (<li className="mp-car">
    <label className="mp-pick"><input type="checkbox" checked={on || ticked} disabled={on || locked} onChange={e => onTick(m.id, e.target.checked)} />
      <span className="mp-title" data-notr>{m.title}</span>{okMb(m.mb) && <span className={map ? "mp-size big badge" : "mp-size small muted"}>{mbText(m.mb)}</span>}</label>
    <span className="mp-side">
      {on ? <span className="badge good">{m.parked ? "On the server, waits for its map" : "On the server"}</span>
        : <>{off && <span className="badge">On the server, turned off</span>}<a className="small" href={pageOf(m.id)} title="Open on beamng.com" {...NEW_TAB}>{"Page ↗"}</a></>}
      {warnCodes(m).length > 0 && <span className="badge warn" title={warnReason(warnCodes(m)[0])}>{"May be broken"}</span>}
    </span>
    {(m.author || m.note) && <span className="mp-by small muted">{m.author ? `by ${m.author}` : ""}{m.author && m.note ? " · " : ""}{m.note ? <span data-notr>{m.note}</span> : null}</span>}
  </li>);
}

/* ---------------- the card: Ready-made mod packs */
// Another page (Server styles) can ask for a pack to be open when the Mods page shows next: read once on mount,
// then cleared. Only the pack opens; nothing in it is ticked.
let PACK_LATER = null;
export function openPackLater(id) { PACK_LATER = typeof id === "string" && id ? id : null; }
export function ReadyPacks({ tick, busyHere, onStarted, onInfo, startOpen }) {
  const [d, setD] = useState(null), [err, setErr] = useState("");
  const [open, setOpen] = useState(null), [pk, setPk] = useState(null), [pkErr, setPkErr] = useState("");
  const [pkTry, setPkTry] = useState(0), [ticked, setTicked] = useState(() => new Set()), [addErr, setAddErr] = useState(""), [note, setNote] = useState(""), [posting, setPosting] = useState(false);
  const [kind, setKind] = useState("all"), [lightTick, setLightTick] = useState(true);
  const load = async () => {
    try { const r = await L.api("/api/mods/packs"); setD(r); setErr(""); onInfo && onInfo({ can_add: !!r.can_add, auto_apply: r.auto_apply !== false }); }
    catch (e) { if (e.message !== "Please log in") setErr(e.message); }
  };
  useEffect(() => { load(); }, [tick]);
  const jump = useRef(null);
  useEffect(() => { const id = PACK_LATER; PACK_LATER = null; if (id) { jump.current = id; setKind("all"); setOpen(id); } }, []);
  useEffect(() => {
    if (!jump.current || !d) return;
    const fold = document.querySelector('details[data-fold="mods-ready"]');
    if (fold) fold.open = true;                       // the card folds (1.26): open it for "Open this pack"
    const el = document.getElementById("mp-pack-" + jump.current);
    jump.current = null;
    const row = el && el.parentElement && el.parentElement.querySelector(".mp-row");
    if (row) row.scrollIntoView({ block: "center", behavior: "smooth" });      // its name in view, below the page's top bar
  }, [d, open]);
  useEffect(() => { if (!busyHere) setNote(""); }, [busyHere]);      // the "Downloading n mods…" note is over
  useEffect(() => {
    if (!open) { setPk(null); return; }
    let live = true;
    L.api("/api/mods/packs?pack=" + encodeURIComponent(open)).then(r => {
      if (!live) return;
      setPk(r); setPkErr("");
      // ticks of mods that are on by now are dropped (they show as on)
      const on = new Set((r.mods || []).filter(m => m.state === "on").map(m => m.id));
      setTicked(t => { const n = new Set([...t].filter(id => !on.has(id))); return n.size === t.size ? t : n; });
    }, e => { if (live && e.message !== "Please log in") { setPk(null); setPkErr(e.message); } });
    return () => { live = false; };
  }, [open, tick, pkTry]);

  const toggle = id => {
    setOpen(o => o === id ? null : id);
    setTicked(new Set()); setAddErr(""); setNote(""); setPkErr(""); setLightTick(true);
    if (open !== id) setPk(null);
  };
  const pickKind = k => { setKind(k); setOpen(null); setTicked(new Set()); setAddErr(""); setNote(""); setPkErr(""); };
  const onTick = (id, on) => setTicked(t => { const n = new Set(t); on ? n.add(id) : n.delete(id); return n; });
  const head = <>
    <p className="small muted" style={{ margin: "4px 0 0" }}>{"Lists of cars, car add-ons and maps from the official BeamNG repository, picked by rating and how recently they were updated."}{" "}
      {"Open a pack, tick the mods you want, and your server downloads them from beamng.com and virus-checks each one."}{" "}
      {"We haven't driven any of these mods, so untick anything you don't want."}</p>
  </>;
  // a folding card (1.26), closed once the server has mods; loading and errors look like the rest of the page (B-31)
  // (a function, not a component: the card must stay the same element between draws)
  const card = (children, pill) => <Fold id="mods-ready" title="Ready-made mod packs" pill={pill} open={!!startOpen} style={{ marginBottom: 16 }}>{head}{children}</Fold>;
  if (!d) return card(err ? <Oops inline err={err} retry={load} style={{ marginTop: 10 }} /> : <SkelLines lines={4} style={{ marginTop: 12 }} />);
  if (d.error) return card(<div className="banner warn" style={{ marginTop: 10 }}>{d.error}</div>);

  const canAdd = !!d.can_add, here = busyHere || isRunning(d.batch), elsewhere = !!d.busy_elsewhere && !here;
  const locked = !canAdd;
  const pmods = pk && pk.id === open ? pk.mods || [] : null;
  const n = ticked.size;
  const [tickMb, tickAll] = sizeOf((pmods || []).filter(m => ticked.has(m.id)));
  // Tick all leaves out mods marked "may be broken" that are on the server but turned off (most likely on purpose)
  const warnedOff = new Set((pmods || []).filter(m => m.state === "off" && warnCodes(m).length).map(m => m.id));
  const all = d.packs || [], openPack = all.find(p => p.id === open), mapOpen = isMaps(openPack);
  const both = all.some(isMaps) && all.some(p => !isMaps(p));
  const shown = !both || kind === "all" ? all : all.filter(p => isMaps(p) === (kind === "maps"));
  const lightOn = !!d.light, askLight = mapOpen && !lightOn && lightTick;
  const add = async () => {
    setPosting(true); setAddErr(""); setNote("");
    try {
      const r = await L.api("/api/mods/packs/add", { json: askLight ? { pack: open, ids: [...ticked], light: true } : { pack: open, ids: [...ticked] } });
      setTicked(new Set());
      if (r.batch) { setNote(r.note || ""); onStarted && onStarted(); }
      else { if (r.note) L.toast(r.note, 8000); onStarted && onStarted(false); }
    } catch (e) { setAddErr(e.message); }
    setPosting(false);
  };
  const date = listDate(d.updated);
  return card(<>
    {locked && <p className="small" style={{ margin: "8px 0 0" }}>{"Your account can look at the packs but can't add mods."}</p>}
    {elsewhere && <p className="small" style={{ margin: "8px 0 0", color: "var(--warn-ink)" }}>{"Another server on this dashboard is adding mods right now. Only one server can add mods at a time: wait for it to finish."}</p>}
    {both && <div className="seg mp-filter" role="group" aria-label="Show packs">
      <button type="button" className={kind === "all" ? "on" : ""} aria-pressed={kind === "all"} onClick={() => pickKind("all")}>All</button>
      <button type="button" className={kind === "cars" ? "on" : ""} aria-pressed={kind === "cars"} onClick={() => pickKind("cars")}>Cars</button>
      <button type="button" className={kind === "maps" ? "on" : ""} aria-pressed={kind === "maps"} onClick={() => pickKind("maps")}>Maps</button>
    </div>}
    <div className="mp-packs">{shown.map(p => {
      const isOpen = open === p.id, box = "mp-pack-" + p.id, map = isMaps(p);
      return (<div key={p.id} className="mp-pack">
        <button type="button" className="mp-row" aria-expanded={isOpen} aria-controls={box} onClick={() => toggle(p.id)}>
          <span className="mp-name">{p.theme ? <span className="badge">{p.theme}</span> : null}<b>{p.name}</b>{p.desc ? <span className="muted">{" · "}<span>{p.desc}</span></span> : null}</span>
          <span className={map ? "mp-count small" : "mp-count small muted"}>{map ? mapPackLine(p.count || 0, p.mb, !!p.mb_all) : p.mb_all === undefined ? mods(p.count || 0) : packLine(p.count || 0, p.mb, !!p.mb_all)}{p.have > 0 ? <>{" · "}{`${p.have} on your server`}</> : null}{p.warn > 0 ? <>{" · "}<span style={{ color: "var(--warn-ink)" }}>{`${p.warn} may be broken here`}</span></> : null}</span>
          <span className="mp-arrow" aria-hidden="true">{isOpen ? "▾" : "▸"}</span>
        </button>
        {isOpen && <div id={box} className="mp-open">
          {pkErr ? <Oops inline err={pkErr} title="This pack couldn't load" retry={async () => { setPkErr(""); setPkTry(t => t + 1); }} />
            : !pmods ? <SkelLines lines={3} style={{ margin: "4px 0 8px" }} />
              : <>
                <div className="row mp-tools">
                  <button type="button" className="btn sm" disabled={locked} onClick={() => setTicked(new Set(pmods.filter(m => m.state !== "on" && !warnedOff.has(m.id)).map(m => m.id)))}>Tick all</button>
                  <button type="button" className="btn sm" disabled={locked} onClick={() => setTicked(new Set())}>Tick none</button>
                  <span className="spacer" /><span className="small muted">{`${n} ticked`}</span>
                </div>
                {warnedOff.size > 0 && <p className="small muted" style={{ margin: "0 0 6px" }}>{"Mods marked \"may be broken\" aren't ticked by Tick all."}</p>}
                <ul className="mp-cars" aria-label={p.name}>{pmods.map(m => <Car key={m.id} m={m} ticked={ticked.has(m.id)} onTick={onTick} locked={locked} map={map} />)}</ul>
                {map ? <>
                  <p className="small" style={{ margin: "10px 0 0" }}><b aria-live="polite">{mapTickedLine(n, tickMb, tickAll)}</b></p>
                  {okMb(tickMb) && tickMb > MAP_BIG_MB && <p className="small" style={{ margin: "4px 0 0", color: "var(--warn-ink)" }}>{"That's a lot to download and store. Check the free space below."}</p>}
                  {okMb(tickMb) && pk.free != null && tickMb * 1048576 > pk.free && <p className="small" style={{ margin: "4px 0 0", color: "var(--warn-ink)" }}>{"More than the free space on this computer. Adding stops when space runs out."}</p>}
                </> : <p className="small" style={{ margin: "10px 0 0" }}><b aria-live="polite">{tickedLine(n, tickMb, tickAll)}</b>{" "}
                  <span className="muted">{"Players download every mod that is turned on when they join. Each car adds to that: pick the ones you'll really drive."}</span></p>}
                {!(map && (lightOn || lightTick)) && <p className="small muted" style={{ margin: "4px 0 0" }}>{d.auto_apply !== false ? "The new mods are turned on together when the last one is in, and the server restarts once." : "The new mods are turned on together when the last one is in. Restart the server then."}</p>}
                {pk.free != null && <p className="small muted" style={{ margin: "4px 0 0" }}>{`About ${L.fmtSize(Math.max(0, pk.free))} free on this computer.`}</p>}
                {map && (lightOn ? <p className="small mp-light">{"Light mode is on: new maps wait on the server, and players only download the map being played. Pick a map on the Overview page."}</p>
                  : <div className="mp-light">
                    <label className="mp-pick small"><input type="checkbox" checked={lightTick} disabled={locked} onChange={e => setLightTick(e.target.checked)} /><b>{"Turn on light mode too (recommended)"}</b></label>
                    <p className="small muted" style={{ margin: "2px 0 0 24px" }}>{"Players then only download the map being played. Your other map mods wait too until their map is picked. Without it, every player downloads every map that is on when they join."}</p>
                  </div>)}
                <button type="button" className="btn primary mp-add" disabled={n === 0 || locked || here || elsewhere || posting} onClick={add}>{here || posting ? "Adding…" : map ? (n === 1 ? "Add 1 map" : `Add ${n} maps`) : n === 1 ? "Add 1 mod" : `Add ${n} mods`}</button>
                {addErr && <p className="small" role="alert" style={{ margin: "6px 0 0", color: "var(--crit-ink)" }}>{addErr}</p>}
                {note && !addErr && <p className="small muted" style={{ margin: "6px 0 0" }}>{note}</p>}
              </>}
        </div>}
      </div>);
    })}</div>
    <p className="small muted" style={{ margin: "10px 0 0" }}>{date ? <>{listsLine(date, d)}{" "}{"The mods belong to their authors."}{" "}{`Sizes are from ${date} and can change.`}</>
      : "Sizes are from the day the lists were made and can change."}</p>
  </>, (d.packs || []).length ? plural(d.packs.length, "1 pack", "{} packs") : undefined);
}

/* ---------------- progress of a batch (a pack or a code), with Stop and "Save as a mod pack" */
const CLOSED = new Set();          // finished batches the owner closed (this page visit only)
const WORDS = { installed: "Added", there: "Already there", already: "Already there", skipped: "Skipped", failed: "Didn't work", stopped: "Not started" };
function SaveAs({ name, sets, onSaved }) {
  const [v, setV] = useState(name || ""), [err, setErr] = useState(""), [busy, setBusy] = useState(false), [done, setDone] = useState("");
  const n = v.replace(/\s+/g, " ").trim();
  const clash = n && (sets || []).find(x => x.name.toLowerCase() === n.toLowerCase());
  const save = async e => {
    e.preventDefault(); if (!n) return;
    setBusy(true); setErr("");
    try { const r = await L.api("/api/mods/sets", { json: { action: "save", name: n } }); setDone(r.note || ""); L.toast(r.note || "Saved", 8000); onSaved(); }
    catch (x) { setErr(x.message); }
    setBusy(false);
  };
  if (done) return <p className="small" style={{ margin: "10px 0 0", color: "var(--good-ink)" }}>{done}</p>;
  return (<form className="mp-save" onSubmit={save}>
    <label className="f" style={{ margin: 0, flex: "1 1 220px" }}><span className="small">{"Name for the new pack"}</span>
      <input type="text" maxLength={40} value={v} onChange={e => { setV(e.target.value); setErr(""); }} /></label>
    <button className="btn sm primary" disabled={!n || busy}>{clash ? `Replace ${clash.name}` : "Save as a mod pack"}</button>
    <p className="small muted" style={{ margin: 0, flexBasis: "100%" }}>{clash ? `There's already a pack called ${clash.name}. Saving replaces it with the mods that are on now.` : "Saves every mod that is on now under this name, so you can switch back in one click."}</p>
    {err && <p className="small" role="alert" style={{ margin: 0, flexBasis: "100%", color: "var(--crit-ink)" }}>{err}</p>}
  </form>);
}

export function BatchProgress({ tick, focusReq, onChange, onFinished, sets, canAdd = true, autoApply = true }) {
  const [b, setB] = useState(null), [now, setNow] = useState(null), [stopping, setStopping] = useState(false), [, setClosedN] = useState(0);
  const bRef = useRef(null), root = useRef(null), focused = useRef(focusReq), sawRunning = useRef(new Set()), reported = useRef(new Set());
  useEffect(() => {
    let live = true, timer = null;
    const poll = async () => {
      let r;
      try { r = await L.api("/api/mods/packs/batch"); }
      catch (e) { if (live && isRunning(bRef.current)) timer = setTimeout(poll, 3000); return; }
      if (!live) return;
      const x = batchOf(r);
      let cur = null;
      if (isRunning(x)) {
        sawRunning.current.add(x.id);
        const it = (x.items || []).find(i => i.state === "running");
        if (it) {
          cur = { title: it.title, pct: it.total ? Math.round(100 * it.done / it.total) : null };
          if (typeof it.done !== "number" && it.job) {
            try { const j = await L.api("/api/modbrowser/job?job=" + encodeURIComponent(it.job)); cur = { title: j.title || it.title, pct: j.total ? Math.round(100 * j.done / j.total) : null }; } catch (e) {}
          }
        }
      } else setStopping(false);
      if (!live) return;
      bRef.current = x; setB(x); setNow(cur); onChange && onChange(x);
      if (x && x.finished && sawRunning.current.has(x.id) && !reported.current.has(x.id)) { reported.current.add(x.id); onFinished && onFinished(); }
      if (isRunning(x)) timer = setTimeout(poll, 1500);
    };
    poll();
    return () => { live = false; clearTimeout(timer); };
  }, [tick]);
  useEffect(() => {
    if (b && root.current && focusReq !== focused.current) { focused.current = focusReq; root.current.focus(); }
  }, [b, focusReq]);
  if (!b || (b.finished && CLOSED.has(b.id))) return null;

  const items = Array.isArray(b.items) ? b.items : [];
  const count = s => items.filter(i => i.state === s).length;
  const total = items.length, done = items.filter(i => !["waiting", "running"].includes(i.state)).length;
  const added = count("installed"), skipped = count("skipped"), failed = count("failed"), stopped = count("stopped");
  const already = typeof b.already === "number" ? b.already : count("there") + count("already");
  const name = b.kind === "pack" ? b.name || "" : "";
  const stop = async () => {
    setStopping(true);
    try { const r = await L.api("/api/mods/packs/cancel", { json: {} }); if (r.note) L.toast(r.note, 6000); }
    catch (e) { setStopping(false); L.toast(e.message, 7000); }
  };
  const close = () => { CLOSED.add(b.id); setClosedN(n => n + 1); onChange && onChange(null); };
  const odd = items.filter(i => ["skipped", "failed", "stopped"].includes(i.state));
  const applied = typeof b.note === "string" && b.note ? b.note : autoApply ? "The server restarts by itself ~15 s after a change." : "Restart the server after changes.";
  return (<div className="card mp-batch" style={{ marginBottom: 16 }} tabIndex={-1} ref={root}>
    {!b.finished ? <>
      <div className="row">
        <b aria-live="polite">{b.kind === "update" ? `Updating mods: ${done} of ${total}` : b.kind === "pack" ? `Adding mods from ${name}: ${done} of ${total}` : `Adding mods from a code: ${done} of ${total}`}</b>
        <span className="spacer" />
        {canAdd && <button type="button" className="btn sm" disabled={stopping || !!b.cancel} onClick={stop}>{stopping || b.cancel ? "Stopping after this mod…" : "Stop"}</button>}
      </div>
      <div className="bar"><i style={{ width: (total ? Math.round(done / total * 100) : 0) + "%" }} /></div>
      {now && now.title && <div className="small" style={{ marginTop: 6 }}><span>{"Now: "}</span><span data-notr>{now.title}</span>{now.pct != null ? ` (${now.pct}%)` : ""}</div>}
      {b.kind === "update" ? <p className="small muted" style={{ margin: "4px 0 0" }} aria-live="polite">{b.wait || "The new versions go in together when the last one is ready."}</p>
        : <p className="small muted" style={{ margin: "4px 0 0" }}>{"New mods stay off until the last one is in."}</p>}
    </> : b.kind === "update" ? <>
      <div className="row"><b>{`Done: ${added} updated, ${skipped} skipped, ${failed} didn't work${stopped ? `, ${stopped} not installed` : ""}.`}</b><span className="spacer" /><button type="button" className="btn sm" onClick={close}>Close</button></div>
      {added > 0 && <p className="small muted" style={{ margin: "4px 0 0" }}>{applied}</p>}
      {added > 0 && <p className="small muted" style={{ margin: "4px 0 0" }}>{"Players download the new versions when they join next."}</p>}
      {b.reused && <p className="small muted" style={{ margin: "4px 0 0" }}>{b.reused}</p>}
      {odd.length > 0 && <details style={{ marginTop: 8 }}><summary className="small">Show details</summary>
        <ul className="mp-odd small">{odd.map(i => <li key={i.job || i.id}><b data-notr>{i.title || `Mod ${i.id}`}</b>{i.error ? " · " + i.error : ""}{" · "}<a href={pageOf(i.id)} title="Open on beamng.com" {...NEW_TAB}>{"Page ↗"}</a></li>)}</ul></details>}
    </> : <>
      <div className="row"><b>{stopped ? `Done: ${added} added, ${already} already there, ${skipped} skipped, ${failed} didn't work, ${stopped} stopped.`
        : `Done: ${added} added, ${already} already there, ${skipped} skipped, ${failed} didn't work.`}</b><span className="spacer" /><button type="button" className="btn sm" onClick={close}>Close</button></div>
      {b.turned_on > 0 && <p className="small muted" style={{ margin: "4px 0 0" }}>{applied}</p>}
      {b.turned_on > 0 && <p className="small muted" style={{ margin: "4px 0 0" }}>{"Players download every mod that is on when they join, so they wait longer now."}</p>}
      {b.reused && <p className="small muted" style={{ margin: "4px 0 0" }}>{b.reused}</p>}
      {b.parked > 0 && <p className="small" style={{ margin: "4px 0 0" }}>{b.parked === 1 ? "1 new map waits for its map (light mode). Pick it on the Overview page." : `${b.parked} new maps wait for their map (light mode). Pick one on the Overview page.`}</p>}
      {odd.length > 0 && <details style={{ marginTop: 8 }}><summary className="small">Show details</summary>
        <ul className="mp-odd small">{odd.map(i => <li key={i.id}><b data-notr>{i.title || `Mod ${i.id}`}</b>{" · "}{i.error && (i.error.startsWith(WORDS[i.state] || "\u0000") || i.error === "Stopped.") ? i.error : <>{WORDS[i.state] || i.state}{i.error ? " · " + i.error : ""}</>}{" · "}<a href={pageOf(i.id)} title="Open on beamng.com" {...NEW_TAB}>{"Page ↗"}</a></li>)}</ul></details>}
      {b.kind === "pack" && added > 0 && canAdd && <SaveAs key={b.id} name={name} sets={sets} onSaved={() => onFinished && onFinished()} />}
    </>}
  </div>);
}
