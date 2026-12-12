// Small pieces shared by the React pages (forms keep their values in the inputs; Save reads them by id).
// How to use the shared parts (Dialog, ask, askText, Fold, plural, everyVisible ...): see SHARED-API.md.
import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { createRoot } from "react-dom/client";
import * as L from "./legacy.js";

export const S = () => L.state();
export const $ = id => document.getElementById(id);
export const val = id => $(id).value, chk = id => $(id).checked;
export const lines = id => val(id).split("\n").map(x => x.trim()).filter(Boolean);
export const commas = id => val(id).split(",").map(x => x.trim()).filter(Boolean);
export const TIME = { colorScheme: "light dark", color: "inherit" };
// Short day names, Monday first, in the chosen language (1.26: no fixed English "Mon Tue"). Call it while drawing.
export const days = () => L.dayNames();
export const clock = t => L.fmtClock(t);
export const Pill = ({ on, children }) => <span className={"pill " + (on ? "good" : "")}><span className="dot" />{children}</span>;
export const Mono = ({ children }) => <span className="mono">{children}</span>;
export const Toggle = ({ id, on, title, children, style }) => <label className="toggle" style={style}><input type="checkbox" id={id} defaultChecked={!!on} /><span><b>{title}</b>{children !== undefined && <small>{children}</small>}</span></label>;
export const Warn = ({ children }) => <div className="issue warning"><span className="ic">⚠</span><span>{children}</span></div>;
export const Head = ({ title, pill, on }) => <div className="row"><h2 style={{ margin: 0 }}>{title}</h2><span className="spacer" /><Pill on={on}>{pill}</Pill></div>;
export const everyText = n => n === 24 ? "Once a day" : n === 1 ? "Every hour" : `Every ${n} hours`;
export const warnText = n => n ? (n === 1 ? "1 minute before" : `${n} minutes before`) : "No countdown";

/* ---------------- remembered answers: pages open instantly with what they showed last time,
   then update quietly. Kept per server, only while this tab is open. */
const CACHE = new Map();
const ckey = path => (L.state().SERVER || "") + "|" + path;
export const cacheGet = path => CACHE.get(ckey(path));
export const cacheClear = () => CACHE.clear();
export async function cachedApi(path) { const d = await L.api(path); CACHE.set(ckey(path), d); return d; }
const fetchSrc = src => typeof src === "string" ? cachedApi(src) : Array.isArray(src) ? Promise.all(src.map(cachedApi)) : src();
const fromCache = src => {
  if (typeof src === "string") return cacheGet(src) ?? null;
  if (Array.isArray(src)) { const xs = src.map(cacheGet); return xs.every(x => x !== undefined) ? xs : null; }
  return null;
};
// Fetch a few answers in the background (one at a time, so the dashboard stays quick), so the pages are ready.
export async function prefetch(paths) {
  for (const p of paths) {
    if (CACHE.has(ckey(p))) continue;
    try { await cachedApi(p); } catch (e) {}
    await new Promise(r => setTimeout(r, 60));
  }
}

// Load data for one card: a path, a list of paths, or a function. `again()` loads it again; the card's inputs
// are drawn again (v goes up) only when the answer changed, so typing isn't lost when a fresh copy arrives.
export function useLoad(src, deps = []) {
  const [st, setSt] = useState(() => { const d = fromCache(src); return { d, v: d ? 1 : 0, err: "", j: d ? JSON.stringify(d) : "" }; });
  const again = async () => {
    try {
      const d = await fetchSrc(src), j = JSON.stringify(d);
      setSt(s => s.j === j ? { ...s, err: "" } : { d, v: s.v + 1, err: "", j });
    } catch (e) { if (e.message !== "Please log in") setSt(s => ({ ...s, err: e.message })); }
  };
  useEffect(() => { again(); }, deps);
  return [st.d, again, st.v, st.err];
}

/* ---------------- placeholders while a page loads (grey shapes that shimmer, then the page rises in) */
const W = [100, 92, 78, 96, 64, 88];
export const Skel = ({ w = "100%", h = 12, style }) => <div className="skel" style={{ width: w, height: h, ...style }} />;
export const SkelCard = ({ lines = 3, style }) => <div className="card skelcard" aria-hidden="true" style={style}>
  <Skel w="38%" h={16} style={{ marginBottom: 16 }} />{Array.from({ length: lines }, (_, i) => <Skel key={i} w={W[i % W.length] + "%"} style={{ marginTop: 10 }} />)}</div>;
export const SkelPage = ({ cards = 4 }) => <div aria-busy="true" aria-label="Loading">
  <Skel w={220} h={28} /><Skel w="48%" h={13} style={{ margin: "12px 0 22px" }} />
  <div className="grid g2">{Array.from({ length: cards }, (_, i) => <SkelCard key={i} lines={i % 2 ? 4 : 3} />)}</div></div>;

/* ---------------- when something can't load: say so, and offer to try again.
   inline: inside a card that is already there (no card of its own). title: another heading.
   1.27: "Report a problem" opens the feedback dialog (feedback.jsx registers L.dialogs.feedback) with the heading and
   the error filled in; noReport leaves it out (the dialog's own error box, so it never offers to report itself). */
export function Oops({ err, retry, page, inline, title, style, id, noReport }) {
  const [busy, setBusy] = useState(false);
  const go = async () => { setBusy(true); try { await retry(); } finally { setBusy(false); } };
  const head = inline ? (title || "This part couldn't load") : (title || (page ? "This page couldn't load" : "This part couldn't load"));
  const report = !noReport && L.dialogs.feedback;
  return <div className={(inline ? "oops inline" : "card oops") + (page ? " page" : "")} role="alert" style={style} id={id}>
    {inline ? <b>{head}</b> : <h2>{head}</h2>}
    <p className="small muted">{err}</p>
    {retry && <button type="button" className="btn sm primary" onClick={go} disabled={busy}>{busy ? "Trying again…" : "Try again"}</button>}
    {report && <>{" "}<button type="button" className="btn sm ghost" onClick={() => L.dialogs.feedback({ kind: "bug", message: head + ": " + (err ?? "") })}>Report a problem</button></>}
  </div>;
}
// Grey lines that shimmer, inside a card that is already there (while one part of it loads).
export const SkelLines = ({ lines = 3, style }) => <div aria-busy="true" aria-label="Loading" style={style}>
  {Array.from({ length: lines }, (_, i) => <Skel key={i} w={W[i % W.length] + "%"} style={{ marginTop: i ? 10 : 0 }} />)}</div>;
// A card's placeholder: the shimmer while it loads, or Oops if it failed.
export const CardWait = ({ err, retry, lines, style }) => err ? <Oops err={err} retry={retry} style={style} /> : <SkelCard lines={lines} style={style} />;
export const PageWait = ({ err, retry, cards }) => err ? <Oops err={err} retry={retry} page /> : <SkelPage cards={cards} />;

/* ---------------- an empty list: what goes here, and the button to add the first one */
export const Empty = ({ title, children, actions }) => <div className="empty">
  <svg viewBox="0 0 48 48" width="40" height="40" aria-hidden="true"><path d="M4 34h40M10 34l4-12h20l4 12" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" /><path d="M14 40h4M30 40h4" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" /><path d="M20 28h8" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" opacity=".5" /></svg>
  <b>{title}</b>{children && <p className="small muted">{children}</p>}{actions && <div className="row">{actions}</div>}</div>;

export const post = async (path, body, ms, after) => {
  try { const r = await L.api(path, { json: body }); L.toast(r.note, ms); if (after) after(r); return r; } catch (e) { L.toast(e.message, 6000, "error"); }
};

/* ---------------- counting words: plural(3, '{} mod', '{} mods') gives '3 mods' (no more 'mod(s)').
   Both texts are whole, so each language can translate "{} mod" and "{} mods" on its own. */
export const plural = (n, one, many) => (Number(n) === 1 ? one : many).replace("{}", String(n));

/* ---------------- timers that rest while nobody looks: fn runs every ms, but not while the tab is
   hidden (phone locked, another tab in front); when it is shown again fn runs once at once, if a turn
   was missed. Returns a function that stops it. useEveryVisible does the same inside a component. */
export function everyVisible(fn, ms) {
  let missed = false;
  const tick = () => { if (document.hidden) missed = true; else fn(); };
  const seen = () => { if (!document.hidden && missed) { missed = false; fn(); } };
  const t = setInterval(tick, ms);
  document.addEventListener("visibilitychange", seen);
  return () => { clearInterval(t); document.removeEventListener("visibilitychange", seen); };
}
export function useEveryVisible(fn, ms, deps = []) {
  const f = useRef(fn); f.current = fn;
  useEffect(() => ms > 0 ? everyVisible(() => f.current(), ms) : undefined, [ms, ...deps]);
}

/* ---------------- a card that folds: the title (and an On/Off pill) always shows, the rest opens on a
   click. It remembers open or closed per card (id) in this browser. What is inside stays on the page
   while it is closed, so Save buttons that read inputs by id still work. level: the title's heading level (2, or 3
   on a page where a group heading (h2) stands above the cards, like Config). */
const foldKey = id => "es-fold:" + id;
export function Fold({ id, title, sub, pill, on, open: dflt = false, level = 2, children, className, style }) {
  const [open, setOpen] = useState(() => { const v = id ? L.store.get(foldKey(id), "") : ""; return v ? v === "1" : !!dflt; });
  const text = pill !== undefined ? pill : on === undefined ? null : on ? "On" : "Off";
  return <details className={"card fold" + (className ? " " + className : "")} style={style} open={open} data-fold={id}
    onToggle={e => { const o = e.currentTarget.open; if (o !== open) { setOpen(o); if (id) L.store.set(foldKey(id), o ? "1" : "0"); } }}>
    <summary><span className="fold-t">{level === 3 ? <h3>{title}</h3> : <h2>{title}</h2>}{sub && <span className="small muted">{sub}</span>}</span>
      {text !== null && <Pill on={on}>{text}</Pill>}<span className="fold-chev" aria-hidden="true" /></summary>
    <div className="fold-body">{children}</div>
  </details>;
}
// Open every folded card around an element (quick search, "go to" links), so it can be seen.
export function revealIn(el) {
  for (let d = el && el.closest ? el.closest("details") : null; d; d = d.parentElement ? d.parentElement.closest("details") : null) d.open = true;
}

/* ================ the dashboard's own dialog, in place of the browser's grey boxes ================
   <Dialog title onClose>…</Dialog>: Escape and a click outside call onClose (not when mustAnswer), Tab
   stays inside, and the focus goes back to the button that opened it. Put the buttons in <DialogButtons>.
   A field or button with data-autofocus gets the focus first; otherwise the dialog itself has it. */
export function Dialog({ title, children, onClose, mustAnswer = false, width, className, back }) {
  const box = useRef(null), id = useId();
  const opener = useRef(undefined);
  if (opener.current === undefined) opener.current = back || document.activeElement;   // before anything inside takes the focus
  const close = useRef(onClose); close.current = onClose;
  const must = useRef(mustAnswer); must.current = mustAnswer;
  useEffect(() => L.holdFocus(box.current, { close: () => close.current && close.current(), mustAnswer: () => must.current, back: opener.current }), []);
  const bg = useRef(null);
  useEffect(() => L.backdropClose(bg.current, () => { if (!must.current && close.current) close.current(); }), []);
  return createPortal(<div className="modalbg" ref={bg}>
    <div ref={box} className={"card dialog" + (className ? " " + className : "")} role="dialog" aria-modal="true"
      aria-labelledby={title ? id : undefined} tabIndex={-1} style={width ? { width } : undefined}>
      {title && <h2 id={id} className="dlg-title">{title}</h2>}
      {children}
    </div></div>, document.body);
}
export const DialogButtons = ({ children }) => <div className="dlg-btns">{children}</div>;
// Text for a dialog: "\n\n" starts a new paragraph, "\n" a new line (each line is translated on its own).
export const DialogText = ({ text }) => typeof text !== "string" ? (text ?? null)
  : text.split(/\n{2,}/).map((p, i) => <p key={i} className="dlg-text">{p.split("\n").map((l, j) => <span key={j}>{j > 0 && <br />}{l}</span>)}</p>);

// Draw a dialog outside the page's React tree and wait for its answer.
let dlgRoots = 0;
export function openDialog(draw) {
  const back = document.activeElement;
  return new Promise(resolve => {
    const host = document.createElement("div");
    document.body.appendChild(host);
    const root = createRoot(host, { identifierPrefix: "dlg" + (++dlgRoots) + "-" });   // ids unlike the page's own
    let over = false;
    // the focus goes back to the opener before the caller hears the answer: a second dialog opened right
    // after this one then returns to the same button (not to one that is about to disappear)
    const done = v => {
      if (over) return; over = true;
      const a = document.activeElement;
      if (back && back !== document.body && back.isConnected && (!a || a === document.body || host.contains(a) || a.closest(".modalbg"))) {
        try { back.focus({ preventScroll: true }); } catch (e) {}
      }
      resolve(v); setTimeout(() => { root.unmount(); host.remove(); }, 0);
    };
    root.render(draw(done, back));
  });
}

// ask({ title, text, ok, cancel, danger, mustAnswer }) gives true (OK) or false (Cancel, Escape, a click outside)
export function ask({ title, text, ok = "OK", cancel = "Cancel", danger = false, mustAnswer = false } = {}) {
  return openDialog((done, back) => <Dialog title={title} onClose={() => done(false)} mustAnswer={mustAnswer} back={back}>
    <DialogText text={text} />
    <DialogButtons>
      <button type="button" className="btn" onClick={() => done(false)} data-autofocus={danger ? "" : undefined}>{cancel}</button>
      <button type="button" className={danger ? "btn danger fill" : "btn primary"} onClick={() => done(true)} data-autofocus={danger ? undefined : ""}>{ok}</button>
    </DialogButtons>
  </Dialog>);
}

/* askText({ title, text, label, value, type, placeholder, hint, ok, cancel, danger, min, max, step,
   maxLength, required, mustMatch, check, autocomplete }) gives the text typed (a string), or null.
   type "password" shows dots; type "number" checks min and max. mustMatch: OK works only when exactly
   this was typed (to type a name before deleting it). check(value) returns an error text to show, or nothing. */
function AskText({ o, done, back }) {
  const { title, text, label, value = "", type = "text", placeholder, hint, ok = "OK", cancel = "Cancel", danger = false,
    min, max, step, maxLength, required = true, mustMatch, check, autocomplete } = o;
  const [v, setV] = useState(String(value ?? "")), [err, setErr] = useState("");
  const fid = useId();
  const blocked = (required && !v.trim()) || (mustMatch !== undefined && v.trim() !== String(mustMatch));
  const submit = e => {
    e.preventDefault();
    if (blocked) return;
    if (type === "number") {
      const n = Number(v);
      if (v.trim() === "" || !isFinite(n) || (min !== undefined && n < min) || (max !== undefined && n > max) || (step === undefined && !Number.isInteger(n))) {
        return setErr(min !== undefined && max !== undefined ? `Pick a number from ${min} to ${max}.` : min !== undefined ? `Pick a number of ${min} or more.` : "Type a number.");
      }
    }
    const bad = check ? check(type === "password" ? v : v.trim()) : "";
    if (bad) return setErr(bad);
    done(type === "password" ? v : v.trim());
  };
  return <Dialog title={title} onClose={() => done(null)} back={back}>
    <form onSubmit={submit} noValidate>
      <DialogText text={text} />
      <label className="f" htmlFor={fid}><span>{label}</span>
        <input id={fid} data-autofocus="" type={type} value={v} placeholder={placeholder} min={min} max={max} step={step} maxLength={maxLength}
          inputMode={type === "number" ? (step === undefined ? "numeric" : "decimal") : undefined} spellCheck={type === "text" ? false : undefined}
          autoComplete={autocomplete || (type === "password" ? "current-password" : "off")} aria-invalid={err ? "true" : undefined}
          aria-describedby={err ? fid + "e" : undefined} onChange={e => { setV(e.target.value); setErr(""); }} />
        {hint && <small>{hint}</small>}
        {err && <small id={fid + "e"} className="dlg-err" role="alert">{err}</small>}
      </label>
      <DialogButtons>
        <button type="button" className="btn" onClick={() => done(null)}>{cancel}</button>
        <button type="submit" className={danger ? "btn danger fill" : "btn primary"} disabled={blocked}>{ok}</button>
      </DialogButtons>
    </form>
  </Dialog>;
}
export const askText = (o = {}) => openDialog((done, back) => <AskText o={o} done={done} back={back} />);

/* askChoice({ title, text, label, options, value, ok, cancel, danger }) gives the value picked, or null.
   options: [{ value, label, hint, notr }] or [[value, label]]. notr: true keeps a label (a car or player name) out of
   the page translation. Up to 6 options show as a list to tick, more as a drop-down. */
function AskChoice({ o, done, back }) {
  const { title, text, label, value, ok = "OK", cancel = "Cancel", danger = false } = o;
  const opts = (o.options || []).map(x => Array.isArray(x) ? { value: x[0], label: x[1] } : x);
  const [v, setV] = useState(value !== undefined ? value : opts.length ? opts[0].value : null);
  const name = useId();
  const submit = e => { e.preventDefault(); if (v !== null && v !== undefined) done(v); };
  return <Dialog title={title} onClose={() => done(null)} back={back}>
    <form onSubmit={submit}>
      <DialogText text={text} />
      {opts.length > 6
        ? <label className="f"><span>{label}</span>
          <select data-autofocus="" value={String(v)} onChange={e => setV(opts.find(x => String(x.value) === e.target.value).value)}>
            {opts.map(x => <option key={String(x.value)} value={String(x.value)} data-notr={x.notr ? "" : undefined}>{x.label}</option>)}</select></label>
        : <fieldset className="dlg-choice"><legend className={label ? "" : "sr"}>{label || title}</legend>
          {opts.map((x, i) => <label key={String(x.value)} className="dlg-opt"><input type="radio" name={name} checked={v === x.value} data-autofocus={(v === x.value || (v == null && !i)) ? "" : undefined}
            onChange={() => setV(x.value)} /><span><b data-notr={x.notr ? "" : undefined}>{x.label}</b>{x.hint && <small>{x.hint}</small>}</span></label>)}</fieldset>}
      <DialogButtons>
        <button type="button" className="btn" onClick={() => done(null)}>{cancel}</button>
        <button type="submit" className={danger ? "btn danger fill" : "btn primary"} disabled={v === null || v === undefined}>{ok}</button>
      </DialogButtons>
    </form>
  </Dialog>;
}
export const askChoice = (o = {}) => openDialog((done, back) => <AskChoice o={o} done={done} back={back} />);

/* askChecks({ title, text, checks, ok, cancel, danger }) gives { key: true/false, ... } (OK), or null (Cancel).
   checks: [{ key, label, hint, on }] - tick boxes asked in the same dialog (e.g. "Also restore the mods"). */
function AskChecks({ o, done, back }) {
  const { title, text, ok = "OK", cancel = "Cancel", danger = false } = o;
  const checks = o.checks || [];
  const [v, setV] = useState(() => Object.fromEntries(checks.map(c => [c.key, !!c.on])));
  return <Dialog title={title} onClose={() => done(null)} back={back}>
    <DialogText text={text} />
    <div className="dlg-checks">{checks.map(c => <label key={c.key} className="toggle"><input type="checkbox" checked={v[c.key]}
      onChange={e => setV(s => ({ ...s, [c.key]: e.target.checked }))} /><span><b>{c.label}</b>{c.hint && <small>{c.hint}</small>}</span></label>)}</div>
    <DialogButtons>
      <button type="button" className="btn" onClick={() => done(null)} data-autofocus={danger ? "" : undefined}>{cancel}</button>
      <button type="button" className={danger ? "btn danger fill" : "btn primary"} onClick={() => done(v)} data-autofocus={danger ? undefined : ""}>{ok}</button>
    </DialogButtons>
  </Dialog>;
}
export const askChecks = (o = {}) => openDialog((done, back) => <AskChecks o={o} done={done} back={back} />);

// the pop-ups that legacy.js draws itself use these too
L.dialogs.ask = ask;
L.dialogs.askText = askText;
