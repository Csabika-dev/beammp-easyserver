// Players page: maintenance mode, reports, moderation and bans, chat history, statistics, records, maps.
import { useCallback, useEffect, useRef, useState } from "react";
import * as L from "./legacy.js";
import { useApi } from "./pages.jsx";
import { ask, cacheGet, cachedApi, CardWait, Empty, Fold, Oops, PageWait, SkelCard, Warn } from "./ui.jsx";
import { ProfileHost, Who } from "./extras.jsx";

const S = () => L.state();
// 1.21.1: a read-only account (built-in role "viewer") doesn't get buttons the server only refuses
const isViewer = () => { const r = L.myRole(); return !(r && r.perms) && (r ? r.role : S().SESSION.role) === "viewer"; };
const pad2 = n => String(n).padStart(2, "0");
const fmtClock = t => L.fmtClock(t);
// One card's data: like useApi, but it also says when the account may not see the card (403), so the card can hide.
function useCard(path) {
  const [st, setSt] = useState(() => ({ d: cacheGet(path) ?? null, err: "", hide: false }));
  const load = useCallback(async () => {
    try { setSt({ d: await cachedApi(path), err: "", hide: false }); }
    catch (e) { if (e.message !== "Please log in") setSt(s => ({ ...s, err: e.message, hide: e.status === 403 })); }
  }, [path]);
  useEffect(() => { load(); }, [load]);
  return [st.d, st.err, load, st.hide];
}
export function canModerate() {
  const r = L.myRole();
  if (r && r.perms) return r.perms.includes("players");
  return (r ? r.role : S().SESSION.role) !== "viewer";
}


/* ---------------- bar chart (players per day, busiest hours) */
function BarChart({ values, labels, tip, said, title, h = 190, labelsMax = 8, whole = false }) {
  const box = useRef(null), [W, setW] = useState(640), [hover, setHover] = useState(-1);
  useEffect(() => {
    const el = box.current; if (!el) return;
    const measure = () => setW(Math.max(280, Math.round(el.clientWidth || 640)));
    measure();
    const ro = new ResizeObserver(measure); ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const H = h, padL = 30, padB = 22, padT = 10, n = values.length;
  const max = Math.max(1, ...values), step = (W - padL) / n, bw = Math.max(2, Math.min(28, step - 2));
  const nice = max <= 4 ? Math.ceil(max) : Math.ceil(max / 4) * 4;
  const y = v => padT + (H - padT - padB) * (1 - v / nice);
  const every = Math.ceil(n / Math.max(3, Math.min(labelsMax, Math.floor((W - padL) / 52))));
  // whole: counts of players, so the axis never shows part players (0, 0.3, 0.5...)
  const ticks = whole && nice < 4 ? Array.from({ length: nice + 1 }, (_, i) => i) : [0, 1, 2, 3, 4].map(i => nice * i / 4);
  const sc = box.current ? (box.current.getBoundingClientRect().width || W) / W : 1;
  return (<div ref={box}><div className="chart">
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title}>
      <g className="grid">{ticks.map((v, i) => <line key={i} x1={padL} x2={W} y1={y(v)} y2={y(v)} />)}</g>
      <g className="axis">{ticks.map((v, i) => <text key={"t" + i} x={padL - 6} y={y(v) + 4} textAnchor="end">{Number.isInteger(v) ? v : v.toFixed(1)}</text>)}
        {labels.map((l, i) => i % every === 0 && <text key={"l" + i} x={padL + step * i + step / 2} y={H - 6} textAnchor="middle">{l}</text>)}</g>
      <g className="bars">
        {values.map((v, i) => {
          if (!(v > 0)) return null;
          const x = padL + step * i + (step - bw) / 2, top = y(v), base = y(0), r = Math.min(4, bw / 2, base - top);
          return <path key={"b" + i} fill="var(--accent)" style={{ opacity: hover < 0 || hover === i ? 1 : .35 }} d={`M${x},${base}V${top + r}q0,-${r} ${r},-${r}h${bw - 2 * r}q${r},0 ${r},${r}V${base}Z`} />;
        })}
        {values.map((_, i) => <rect key={"h" + i} className="hit" x={padL + step * i} y={padT} width={step} height={H - padT - padB} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(-1)} onPointerDown={e => { if (e.pointerType !== "mouse") setHover(h => h === i ? -1 : i); }} />)}
      </g>
    </svg>
    {hover >= 0 && <div className="tip" style={{ left: (padL + step * hover + step / 2) * sc, top: y(values[hover]) * sc }}>{tip(hover)}</div>}
  </div>{said && <ul className="sr">{values.map((_, i) => <li key={i}>{said(i)}</li>)}</ul>}</div>);
}

/* ---------------- who comes back */
function Returning({ r }) {
  if (!r || !r.weeks) return null;
  const max = Math.max(1, ...r.weeks.map(w => w.active));
  return (<div className="card" style={{ marginTop: 16 }}><h2>{"Who comes back"}</h2>
    <p className="small muted">{"New players and players who came back, week by week (Monday to Sunday). New means not seen in the last 90 days."}</p>
    <div className="grid g3" style={{ marginBottom: 14 }}>
      <div className="stat"><div className="label">{"New players (30 days)"}</div><div className="value">{r.new_30d}</div></div>
      <div className="stat"><div className="label">{"Came back (30 days)"}</div><div className="value">{r.returning_30d}</div><div className="note">{"played before and came again"}</div></div>
      <div className="stat"><div className="label">{"Played again within a week"}</div><div className="value">{r.came_back_pct === null ? "-" : r.came_back_pct + "%"}</div>
        <div className="note">{r.came_back_of ? `${r.came_back} of ${r.came_back_of} new players` : "not enough new players yet"}</div></div>
    </div>
    <div className="weeks" role="img" aria-label="New and returning players per week">{r.weeks.map(w => <div key={w.week} className="wk" title={`${L.fmtDay(w.week, { year: false })}: ${w.new} new, ${w.returning} came back`}>
      <div className="col"><i style={{ height: `${100 * w.returning / max}%`, background: "var(--good)" }} /><i style={{ height: `${100 * w.new / max}%`, background: "var(--accent)" }} /></div>
      <span>{L.fmtDay(w.week, { year: false })}</span></div>)}</div>
    <ul className="sr">{r.weeks.map(w => <li key={w.week}>{`${w.week}: ${w.new} new, ${w.returning} came back`}</li>)}</ul>
    <div className="legend"><i style={{ background: "var(--accent)" }} />{"new"}<i style={{ background: "var(--good)", marginLeft: 10 }} />{"came back"}</div>
  </div>);
}

/* ---------------- maintenance mode */
// Off: a closed folding card (rarely used). On: an open card with a yellow edge, so nobody forgets it.
function Maintenance() {
  const [mt, err, load, hide] = useCard("/api/maintenance");
  const [f, setF] = useState(null);
  useEffect(() => { if (mt) setF({ message: mt.message, allow: mt.allow.join("\n"), kick: !!mt.kick }); }, [mt]);
  if (hide) return null;
  if (!mt || !f) return <CardWait err={err} retry={load} lines={2} style={{ marginBottom: 16 }} />;
  const go = async st => { try { const r = await L.api("/api/maintenance", { json: { state: st, ...f } }); L.toast(r.note, 7000); load(); } catch (e) { L.toast(e.message, 6000); } };
  const start = async () => { if (await ask({ title: "Start maintenance?", text: "Only admins and the listed players can join until you end it.", ok: "Start maintenance" })) go("on"); };
  const body = <>
    <p className="small muted">Close the server while you work on it: only admins (Config → Moderation & anti-bot) and the names below can join. Everyone else sees your message. Works right away, no restart.</p>
    <label className="f"><span>Message players see</span><input type="text" maxLength={200} value={f.message} onChange={e => setF({ ...f, message: e.target.value })} /></label>
    <label className="f"><span>May still join (one name per line)</span><textarea rows={2} spellCheck={false} style={{ minHeight: 52 }} value={f.allow} onChange={e => setF({ ...f, allow: e.target.value })} /></label>
    <label className="toggle"><input type="checkbox" checked={f.kick} onChange={e => setF({ ...f, kick: e.target.checked })} /><span><b>Disconnect the other players</b><small>They get a 10-second warning in the chat first</small></span></label>
    <div className="row" style={{ marginTop: 10 }}>{mt.on
      ? <><button className="btn primary" onClick={() => go("off")}>End maintenance</button><button className="btn" onClick={() => go("on")}>Save changes</button></>
      : <button className="btn primary" onClick={start}>Start maintenance</button>}</div></>;
  if (!mt.on) return <Fold id="players-maintenance" title="Maintenance mode" on={false} style={{ marginBottom: 16 }}>{body}</Fold>;
  return (<div className="card" style={{ marginBottom: 16, borderColor: "var(--warning)" }}>
    <div className="row"><h2 style={{ margin: 0 }}>Maintenance mode</h2><span className="spacer" />
      <span className="pill warn"><span className="dot" />{`On since ${L.fmtTime(mt.since)}`}</span></div>
    {body}
  </div>);
}

/* ---------------- chat lines (reports and chat history) */
const ChatRows = ({ lines, onPick }) => lines.map((c, i) => <div key={i} className={"chatline" + (c.hid ? " hid" : "")} onClick={onPick ? () => onPick(c.t) : undefined}>
  <span className="muted">{fmtClock(c.t)}</span> <b>{c.name}</b> {c.msg}{c.hid && <> <span className="badge" title="Players didn't see this: the sender was muted or the chat filter caught it">hidden</span></>}</div>);

/* ---------------- player reports */
let SHOW_CLOSED = false;
function Reports({ onBan }) {
  const [d, err, load, hide] = useCard("/api/reports");
  const [all, setAll] = useState(SHOW_CLOSED);
  if (hide) return null;
  if (!d) return err ? <Oops err={err} retry={load} title="Reports couldn't load" style={{ marginBottom: 16 }} /> : null;   // usually empty: no placeholder
  if (!d.items.length) return null;      // no report ever: no card (a new server's page stays short)
  const list = d.items.filter(x => all || x.open);
  const close = async id => {
    if (id === "all" && !(await ask({ title: `Mark all ${d.open} open reports as handled?`, text: "They move to the handled list. Nothing is sent to the players.", ok: "Mark all handled" }))) return;
    try { await L.api("/api/reports/close", { json: { id } }); load(); } catch (e) { L.toast(e.message); }
  };
  return (<div className="card" style={{ marginBottom: 16 }}>
    <div className="row"><h2 style={{ margin: 0 }}>Reports</h2>{d.open > 0 && <span className="badge warn">{`${d.open} open`}</span>}<span className="spacer" />
      <label className="small muted" style={{ display: "flex", gap: 6, alignItems: "center" }}><input type="checkbox" checked={all} onChange={e => { SHOW_CLOSED = e.target.checked; setAll(e.target.checked); }} /> Show handled</label>
      {d.open > 1 && <button className="btn sm" onClick={() => close("all")}>Mark all handled</button>}</div>
    {!d.on && <p className="small muted">Reports are turned off (Config → Moderation & anti-bot).</p>}
    {list.length ? list.map(r => <div key={r.id} className={"report" + (r.open ? "" : " done")}>
      <div className="row"><div><b>{r.by}</b> reported <b>{r.target}</b> <span className="muted small">{"· " + fmtClock(r.t)}</span><div>{r.reason}</div></div><span className="spacer" />
        {r.open ? <><button className="btn sm danger" onClick={() => onBan(r.target)}>Ban…</button><button className="btn sm" onClick={() => close(r.id)}>Handled</button></>
          : <span className="small muted">{`Handled by ${r.closed_by || "?"}`}</span>}</div>
      {r.chat && r.chat.length > 0 && <details style={{ marginTop: 6 }}><summary className="small">{`Chat before the report (${r.chat.length})`}</summary><div className="chatbox"><ChatRows lines={r.chat} /></div></details>}
    </div>) : <p className="small muted" style={{ margin: "8px 0 0" }}>No open reports.</p>}
  </div>);
}

/* ---------------- ban appeals (1.24.0 rules and ban appeals): a banned player gets a code, appeals with it (Discord
   /appeal or passed on by hand), a moderator answers. The appeal text is always shown as plain text. */
// the settings: built-in owners and admins, or a custom role with "Players" (the server checks it again)
const canSetAppeals = () => { const r = L.myRole(); if (r && r.perms) return r.perms.includes("players"); return ["owner", "admin"].includes((r ? r.role : S().SESSION.role) || "owner"); };
const banUntil = until => until ? "until " + L.fmtTime(until) : "forever";
function AppealAnswer({ name, onAnswer }) {
  const [ans, setAns] = useState(""), [short, setShort] = useState(false);
  const unban = async () => { if (await ask({ title: `Unban ${name}?`, text: "They can join again right away.", ok: "Unban" })) onAnswer({ action: "unban", answer: ans }); };
  // the answer reaches the player (maybe through Discord) and can't be taken back
  const refuse = async () => {
    const said = ans.trim() ? `The player gets your answer: "${ans.trim()}".` : "The player is told that the appeal was refused.";
    if (await ask({ title: `Refuse ${name}'s appeal?`, text: said + "\nThe ban stays. This can't be taken back.", ok: "Refuse", danger: true })) onAnswer({ action: "refuse", answer: ans });
  };
  return (<div className="row" style={{ gap: 8, marginTop: 8, flexWrap: "wrap" }}>
    <input type="text" placeholder="Short answer the player sees (optional)" maxLength={120} style={{ maxWidth: 320 }} value={ans} onChange={e => setAns(e.target.value)} />
    <button className="btn sm" onClick={unban}>Unban</button>
    {short ? <select style={{ maxWidth: 170 }} value="" onChange={e => e.target.value && onAnswer({ action: "shorten", minutes: Number(e.target.value), answer: ans })}>
      <option value="" disabled>Shorten…</option><option value="60">Ends in 1 hour</option><option value="1440">Ends in 1 day</option><option value="10080">Ends in 7 days</option></select>
      : <button className="btn sm" onClick={() => setShort(true)}>Shorten…</button>}
    <button className="btn sm danger" onClick={refuse}>Refuse</button>
  </div>);
}
let SHOW_ANSWERED = false;
function Appeals({ onChanged }) {
  const [d, err, load, hide] = useCard("/api/appeals");
  const [all, setAll] = useState(SHOW_ANSWERED), [f, setF] = useState(null);
  const [code, setCode] = useState(""), [found, setFound] = useState(null);
  useEffect(() => { if (d) setF({ on: !!d.on, contact: d.contact || "" }); }, [d]);
  if (hide) return null;              // a 403: an account that may not see appeals gets no card
  if (!d || !f) return <CardWait err={err} retry={load} lines={3} style={{ marginBottom: 16 }} />;
  const admin = canSetAppeals();
  const save = async () => { try { const r = await L.api("/api/appeals", { json: f }); L.toast(r.note); load(); } catch (e) { L.toast(e.message, 6000); } };
  const answer = async body => {
    try { const r = await L.api("/api/appeals/answer", { json: body }); L.toast(r.note, 7000); setFound(null); setCode(""); load(); onChanged(); }
    catch (e) { L.toast(e.message, 6000); }
  };
  const find = async () => {
    const c = code.trim().toUpperCase(); if (!c) return;
    try { const r = await L.api("/api/appeals?code=" + encodeURIComponent(c)); setFound({ ...(r.find || { none: true }), code: c }); } catch (e) { L.toast(e.message, 6000); }
  };
  const list = d.items.filter(x => all || x.state === "open");
  return (<div className="card" style={{ marginBottom: 16 }}>
    <div className="row"><h2 style={{ margin: 0 }}>Ban appeals</h2>{d.open > 0 && <span className="badge warn">{`${d.open} open`}</span>}<span className="spacer" />
      {d.items.length > 0 && <label className="small muted" style={{ display: "flex", gap: 6, alignItems: "center" }}><input type="checkbox" checked={all} onChange={e => { SHOW_ANSWERED = e.target.checked; setAll(e.target.checked); }} /> Show handled</label>}</div>
    <details style={{ margin: "8px 0" }} open={!d.on}><summary className="small"><b>{"Appeal settings"}</b>{" · "}{d.on ? "On" : "Off"}</summary>
    <label className="toggle"><input type="checkbox" disabled={!admin} checked={f.on} onChange={e => setF({ ...f, on: e.target.checked })} /><span><b>{"Let banned players appeal"}</b><small>{"A banned player sees a short code when they try to join. With it they can ask you to lift the ban."}</small></span></label>
    {!d.plugin && <Warn>{"The EasyServerStats plugin is missing, so this can't work. Run the installer's Update once."}</Warn>}
    <p className="small muted">{d.discord.ready ? "Players send their appeal with /appeal in your Discord." : "The Discord bot isn't set up, so players must send you their code another way. Set up the bot under Settings → Discord bot to get appeals here."}</p>
    {d.discord.ready && !d.discord.online && <Warn>{"The Discord bot is offline right now, so /appeal doesn't work until it's back."}</Warn>}
    <label className="f"><span>{"Where to reach you (optional, shown to banned players)"}</span><input type="text" maxLength={80} placeholder="discord.gg/yourserver" disabled={!admin} value={f.contact} onChange={e => setF({ ...f, contact: e.target.value })} /><small className="muted">Up to 80 characters, for example your Discord invite.</small></label>
    <p className="small muted">Only bans longer than 1 day get a code. Kicks, short bans and the anti-bot checks don't.</p>
    {admin && <div className="row" style={{ marginTop: 6 }}><button className="btn primary" onClick={save}>Save</button></div>}</details>
    <div className="row" style={{ gap: 8, marginTop: 14, flexWrap: "wrap" }}>
      <input type="text" placeholder="Appeal code" maxLength={12} spellCheck={false} style={{ maxWidth: 180 }} value={code} onChange={e => setCode(e.target.value)} onKeyDown={e => { if (e.key === "Enter") find(); }} />
      <button className="btn sm" onClick={find}>Find</button></div>
    {found && (found.none ? <p className="small muted">No ban has this code (it may be over).</p>
      : <div className="report"><div><b>{`${found.name} · banned ${banUntil(found.until)}`}</b></div><AppealAnswer key={found.code} name={found.name} onAnswer={b => answer({ ...b, code: found.code })} /></div>)}
    {list.map(x => <div key={x.id} className={"report" + (x.state === "open" ? "" : " done")}>
      <div><b>{x.name}</b> {"appealed"} <span className="muted small">{` · ${L.ago(x.t)}`}{x.from === "hand" ? " · code passed on by hand" : ` · via Discord (${x.who})`}</span></div>
      {x.text && <div style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{x.text}</div>}
      <div className="small muted">{`Ban: ${x.ban.reason || "no reason given"} · since ${L.fmtTime(x.ban.at)} · ${banUntil(x.ban.until)}`}</div>
      {x.state === "open" ? <AppealAnswer name={x.name} onAnswer={b => answer({ ...b, id: x.id })} />
        : <div className="small muted">{(x.state === "ended" ? "The ban ended before anyone answered" : x.state === "unbanned" ? `Unbanned by ${x.by}` : x.state === "shortened" ? `Made shorter by ${x.by}` : `Refused by ${x.by}`) + (x.answer ? ` · "${x.answer}"` : "")}</div>}
    </div>)}
    {!d.items.length && <p className="small muted" style={{ margin: "8px 0 0" }}>No appeals yet.</p>}
  </div>);
}

/* ---------------- chat history */
function Chat() {
  const [opts, setOpts] = useState({}), [d, setD] = useState(null), [q, setQ] = useState(""), [player, setPlayer] = useState("");
  const [err, setErr] = useState(""), [hide, setHide] = useState(false);
  const box = useRef(null);
  const load = async o => {
    const qs = new URLSearchParams();
    if (o.q) qs.set("q", o.q); if (o.player) qs.set("player", o.player); if (o.around) qs.set("around", o.around);
    try { setD(await L.api("/api/chat?" + qs)); setErr(""); setOpts(o); setQ(o.q || ""); setPlayer(o.player || ""); }
    catch (e) { if (e.status === 403) setHide(true); else if (d) L.toast(e.message); else setErr(e.message); }
  };
  useEffect(() => { load({}); }, []);
  useEffect(() => { if (box.current) box.current.scrollTop = box.current.scrollHeight; }, [d]);
  if (hide) return null;
  if (!d) return <CardWait err={err} retry={() => load({})} lines={4} style={{ marginBottom: 16 }} />;
  const role = S().SESSION.role;
  const go = () => load({ q: q.trim(), player });
  // Deleted with Undo: the messages disappear now and are really deleted a few seconds later.
  const clear = () => {
    const before = d;
    setD({ ...d, lines: [], total: 0 });
    L.undoable("Chat history deleted.", "/api/chat/clear", {}, { onUndo: () => setD(before), after: r => { if (r && r.note) L.toast(r.note); load({}); } });
  };
  return (<div className="card" style={{ marginBottom: 16 }}>
    <div className="row"><h2 style={{ margin: 0 }}>Chat history</h2><span className="spacer" />
      {(role === "owner" || role === "admin" || !role) && <button className="btn sm ghost" onClick={clear}>Delete history</button>}</div>
    {!d.on && <p className="small muted">{d.total ? "The chat history is turned off (Config → Moderation & anti-bot). Older messages are still here." : "The chat history is turned off (Config → Moderation & anti-bot)."}</p>}
    <div className="row" style={{ gap: 8, margin: "10px 0", flexWrap: "wrap" }}>
      <input type="text" placeholder="Search words or names" style={{ maxWidth: 260 }} value={q} onChange={e => setQ(e.target.value)} onKeyDown={e => { if (e.key === "Enter") go(); }} />
      <select style={{ maxWidth: 200 }} value={player} onChange={e => setPlayer(e.target.value)}><option value="">Everyone</option>{(opts.player ? [opts.player] : d.players).map(n => <option key={n} value={n}>{n}</option>)}</select>
      <button className="btn sm" onClick={go}>Search</button>{(opts.q || opts.player || opts.around) && <button className="btn sm ghost" onClick={() => load({})}>Show all</button>}</div>
    {opts.around && <p className="small muted">{`The 10 minutes around ${fmtClock(opts.around)}.`}</p>}
    {d.lines.length ? <><div className="chatbox" ref={box}><ChatRows lines={d.lines} onPick={t => load({ around: t })} /></div>
      <p className="small muted" style={{ margin: "6px 0 0" }}>{(d.total > d.lines.length ? `Newest ${d.lines.length} of ${d.total} messages. ` : "") + "Click a message to see what was said around it."}</p></>
      : <p className="small muted">{opts.q || opts.player ? "Nothing found." : "No chat yet."}</p>}
  </div>);
}

/* ---------------- online now, moderation, bans */
/* high-ping kick (1.27): the player's ping from online.json (up to 30 s old) after the name; nothing without a car.
   Over the limit (only while High-ping kick is on) it has the warning colour. Old answers without "pings" still work. */
function PingTag({ ms, limit }) {
  if (typeof ms !== "number") return null;
  const over = typeof limit === "number" && ms > limit;
  return <span className="small muted" style={{ marginLeft: 8, ...(over ? { color: "var(--warn-ink)" } : {}) }}
    title={over ? "Over this server's ping limit" : undefined}>{`${ms} ms`}</span>;
}

function Moderation({ d, bn, ban, setBan, reload }) {
  const reasonRef = useRef(null), [say, setSay] = useState("");
  const act = async body => { try { const r = await L.api("/api/players/act", { json: body }); L.toast(r.note); } catch (e) { L.toast(e.message); } };
  const doBan = async () => {
    const name = ban.name.trim(); if (!name) return L.toast("Type the player's name");
    if (ban.len === "0" && !(await ask({ title: `Ban ${name} forever?`, text: "They can't join again until you unban them.", ok: "Ban forever", danger: true }))) return;
    try { const r = await L.api("/api/bans/add", { json: { name, minutes: Number(ban.len), reason: ban.reason } }); L.toast(r.note); reload(); } catch (e) { L.toast(e.message); }
  };
  const unban = async name => { try { const r = await L.api("/api/bans/remove", { json: { name } }); L.toast(r.note); reload(); } catch (e) { L.toast(e.message); } };
  const send = async () => { const t = say.trim(); if (!t) return; await act({ action: "say", name: "x", text: t }); setSay(""); };
  return (<div className="card" style={{ marginBottom: 16 }}>
    <div className="row"><h2 style={{ margin: 0 }}>Online now &amp; moderation</h2><span className="spacer" /><span className="small muted">Takes a second to reach the game</span></div>
    {bn.online.length ? <table style={{ marginTop: 8 }}><tbody>{bn.online.map(n => <tr key={n}><td><Who name={n} /><PingTag ms={(bn.pings || {})[n]} limit={bn.ping_limit} /></td><td className="num"><div className="row" style={{ justifyContent: "flex-end", gap: 8, flexWrap: "wrap" }}>
      <button className="btn sm" onClick={() => act({ action: "mute", name: n, minutes: 10 })}>Mute 10 min</button>
      <button className="btn sm" onClick={() => act({ action: "unmute", name: n })}>Unmute</button>
      <button className="btn sm" onClick={() => act({ action: "kick", name: n, minutes: 10 })}>Kick</button>
      <button className="btn sm danger" onClick={() => { setBan({ ...ban, name: n }); reasonRef.current && reasonRef.current.focus(); }}>Ban…</button></div></td></tr>)}</tbody></table>
      : <p className="small muted">{d.online.fresh ? "Nobody is online right now." : "Nobody is online right now (or the server isn't reporting)."}</p>}
    <div className="row" style={{ gap: 8, marginTop: 12, flexWrap: "wrap" }}>
      <input type="text" id="ban_name" placeholder="Player name" style={{ maxWidth: 180 }} maxLength={64} value={ban.name} onChange={e => setBan({ ...ban, name: e.target.value })} />
      <select style={{ maxWidth: 150 }} value={ban.len} onChange={e => setBan({ ...ban, len: e.target.value })}>
        <option value="60">1 hour</option><option value="1440">1 day</option><option value="10080">7 days</option><option value="43200">30 days</option><option value="0">Forever</option></select>
      <input type="text" ref={reasonRef} placeholder="Reason (players see it)" style={{ maxWidth: 240 }} maxLength={200} value={ban.reason} onChange={e => setBan({ ...ban, reason: e.target.value })} />
      <button className="btn danger" onClick={doBan}>Ban</button></div>
    <div className="row" style={{ gap: 8, marginTop: 10 }}><input type="text" placeholder="Send a message to everyone in the game chat" maxLength={300} value={say} onChange={e => setSay(e.target.value)} /><button className="btn" onClick={send}>Send</button></div>
    <h2 style={{ marginTop: 18 }}>{`Banned players (${bn.bans.length})`}</h2>
    {bn.bans.length ? <table><thead><tr><th>Player</th><th>Until</th><th>Reason</th><th>By</th><th></th></tr></thead><tbody>{bn.bans.map(b => <tr key={b.name}>
      <td><Who name={b.name} /></td><td className="muted">{b.until ? L.fmtTime(b.until) : "Forever"}</td><td>{b.reason || "-"}</td><td className="muted">{b.by || "-"}</td>
      <td className="num"><button className="btn sm" onClick={() => unban(b.name)}>Unban</button></td></tr>)}</tbody></table>
      : <p className="small muted">Nobody is banned. Admins you set under Config → Moderation & anti-bot can also ban from the game chat.</p>}
  </div>);
}

/* ---------------- per-map statistics */
function MapStats() {
  const [days, setDays] = useState(30);
  const [d, err, load] = useCard("/api/players/maps?days=" + days);
  if (!d) return <div style={{ marginTop: 22 }}><h2>Maps</h2>{err ? <Oops err={err} retry={load} /> : <SkelCard lines={3} />}</div>;
  const rows = d.maps, top = Math.max(0.01, ...rows.map(r => r.player_hours));
  const busy = rows.filter(r => r.map_hours >= 2).sort((a, b) => b.per_hour - a.per_hour);
  return (<div>
    <div className="row" style={{ margin: "22px 0 10px" }}><h2 style={{ margin: 0 }}>Maps</h2><span className="spacer" />
      <div className="seg">{[7, 30, 90].map(n => <button key={n} className={n === days ? "on" : ""} onClick={() => setDays(n)}>{`${n} days`}</button>)}</div></div>
    {rows.length ? <><div className="card tight"><table><thead><tr><th>Map</th><th>Time played by everyone</th><th className="num">Players</th><th className="num">Avg. stay</th><th className="num">Peak</th><th className="num">Map was on</th></tr></thead><tbody>
      {rows.map(r => <tr key={r.map}><td><b>{r.map}</b>{r.map === d.current && <> <span className="badge">now</span></>}</td>
        <td><div className="row" style={{ gap: 8, flexWrap: "nowrap" }}><div style={{ flex: 1, minWidth: 60, maxWidth: 220, height: 8, borderRadius: 4, background: "var(--surface-2)" }}><div style={{ width: Math.round(r.player_hours / top * 100) + "%", height: "100%", borderRadius: 4, background: "var(--accent)" }} /></div>
          <span className="small">{r.player_hours >= 0.1 ? r.player_hours + " h" : r.players ? "<0.1 h" : "0 h"}</span></div></td>
        <td className="num">{r.players}</td><td className="num">{r.avg_session_min ? r.avg_session_min + " min" : "-"}</td><td className="num">{r.peak}</td><td className="num muted">{r.map_hours >= 0.1 ? r.map_hours + " h" : "<0.1 h"}</td></tr>)}</tbody></table></div>
      <p className="small muted" style={{ marginTop: 6 }}>{busy.length > 1 && <>Busiest map per hour it's on: <b>{busy[0].map}</b>{` (${busy[0].per_hour} players on average). Quietest: `}<b>{busy[busy.length - 1].map}</b>{` (${busy[busy.length - 1].per_hour}).`} </>}{`Counted since ${L.fmtTime(d.since)}.`}</p></>
      : <p className="small muted">{d.since ? `Nobody has played since ${L.fmtTime(d.since)}.` : "Map statistics start now - they appear once people have played on this server."}</p>}
  </div>);
}

/* ---------------- server records */
function Records({ d }) {
  const R = d.records || {}, any = ["speed", "dist", "streak"].some(k => (R[k] || []).length);
  if (!any && !d.records_on) return null;
  const Col = ({ title, list, val }) => <div className="card tight"><table><thead><tr><th>{title}</th><th className="num"></th></tr></thead><tbody>
    {(list || []).length ? list.map((r, i) => <tr key={i}><td>{`${i + 1}. `}<Who name={r.name} /></td><td className="num">{val(r)}</td></tr>) : <tr><td colSpan={2} className="muted">Nobody yet</td></tr>}</tbody></table></div>;
  return (<>
    <h2 style={{ margin: "22px 0 10px" }}>Server records</h2>
    {!d.records_on && <p className="small muted">Records are paused - turn on "/top server records" under Config → Cars &amp; chat.</p>}
    <div className="grid g3">
      <Col title="Top speed" list={R.speed} val={r => Math.round(r.speed) + " km/h"} />
      <Col title="Distance driven" list={R.dist} val={r => r.dist.toFixed(1) + " km"} />
      <Col title="Longest drive without a reset" list={R.streak} val={r => L.fmtDur(r.streak)} />
    </div>
  </>);
}

/* ---------------- the page */
export function Players({ reload }) {
  const [tick, setTick] = useState(0);
  const [d, err, loadD] = useApi("/api/players", reload, [tick]);
  const [bn, bnErr, loadB] = useApi("/api/bans", reload, [tick]);
  const [ban, setBan] = useState({ name: "", len: "1440", reason: "" });     // 1 day: Forever is a choice, never the start
  if (!d || !bn) return <PageWait err={(!d && err) || (!bn && bnErr)} retry={() => Promise.all([loadD(), loadB()])} />;
  const s = d.summary, hm = d.heatmap, hmMax = Math.max(0.0001, ...hm.flat().filter(v => v !== null));
  const DAYS = L.dayNames(), hr = L.hourText;      // day names and hours in the chosen language (1.26)
  const shade = v => v === null ? "var(--surface-2)" : `var(--heat-${Math.min(6, Math.round(v / hmMax * 6))})`;
  const again = () => { setBan({ name: "", len: "1440", reason: "" }); setTick(t => t + 1); };
  const clear = async () => {
    if (!(await ask({ title: "Delete all player statistics?", text: "Every number, chart and table on this page starts again from zero. This can't be undone.", ok: "Delete statistics", danger: true }))) return;
    try { await L.api("/api/players/clear", { method: "POST" }); L.toast("Player statistics deleted", 5000, "ok"); } catch (e) { L.toast(e.message); }
    setTick(t => t + 1);
  };
  const onBan = name => { setBan(b => ({ ...b, name })); const i = document.getElementById("ban_name"); if (i) { i.scrollIntoView({ block: "center" }); i.focus(); } };
  const mod = canModerate();
  return (<>
    <div className="row"><div><h1>Players</h1><p className="sub">Activity over the last 30 days. Recorded by the EasyServerStats plugin on your server.</p></div></div>
    {!d.has_data && <div className="card" style={{ marginBottom: 16 }}><Empty title="No players yet"
      actions={<><button className="btn primary" onClick={() => L.openInvite()}>Invite friends</button><button className="btn" onClick={() => L.bridge.show("network")}>Check friends can join</button></>}>
      Statistics start once the server runs and someone plays. Send your friends the join info, or check the network if they can't get in.</Empty></div>}
    {/* no data yet: no zeros and no empty charts, only the one card above */}
    {d.has_data && <><div className="grid g4">
      <div className="card stat"><div className="label">Online now</div><div className="value">{d.online.players.length}</div><div className="note">{d.online.fresh ? d.online.players.slice(0, 3).join(", ") || "Nobody" : "Server not reporting"}</div></div>
      <div className="card stat"><div className="label">Players (30 days)</div><div className="value">{s.unique_30d}</div><div className="note">{`${s.unique_7d} in the last 7 days`}</div></div>
      <div className="card stat"><div className="label">Peak at once</div><div className="value">{s.peak}</div><div className="note">{s.peak_at ? L.fmtTime(s.peak_at) : "-"}</div></div>
      <div className="card stat"><div className="label">Time with players</div><div className="value">{s.utilization + "%"}</div><div className="note">{`of the last 30 days · avg ${s.avg_players} players · ${s.hours_30d} h played`}</div></div>
    </div>
    <div className="card" style={{ margin: "16px 0" }}><h2>Players per day</h2>
      <BarChart title="Players per day" labelsMax={10} whole values={d.days.map(x => x.players)} labels={d.days.map(x => L.fmtDay(x.date, { year: false }))}
        tip={i => <><b>{L.fmtDay(d.days[i].date, { year: false, weekday: true })}</b><br />{`${d.days[i].players} players · peak ${d.days[i].peak} · ${d.days[i].hours} h played`}</>}
        said={i => `${L.fmtDay(d.days[i].date, { year: false, weekday: true })}: ${d.days[i].players} players · peak ${d.days[i].peak} · ${d.days[i].hours} h played`} /></div></>}
    <Moderation d={d} bn={bn} ban={ban} setBan={setBan} reload={again} />
    {mod && <Reports key={"r" + reload} onBan={onBan} />}
    {mod && <Appeals key={"a" + reload} onChanged={() => setTick(t => t + 1)} />}{/* 1.24.0 rules and ban appeals */}
    {mod && <Chat key={"c" + reload} />}
    {!isViewer() && <Maintenance key={"m" + reload} />}
    {d.has_data && <><div className="grid g2" style={{ marginTop: 16 }}>
      <div className="card"><h2>Busiest hours</h2><p className="small muted">{s.busiest_hour !== null ? `Average players online by time of day · busiest around ${hr(s.busiest_hour)}` : "Average players online by time of day"}</p>
        <BarChart title="Average players by hour" labelsMax={8} h={170} values={d.hourly} labels={d.hourly.map((_, i) => pad2(i))}
          tip={i => <><b>{hr(i)}</b><br />{`${d.hourly[i]} players on average`}</>} said={i => `${hr(i)}: ${d.hourly[i]} players on average`} /></div>
      <div className="card"><h2>Week overview</h2><p className="small muted">Average players by day and hour</p>
        <div className="heat" role="img" aria-label={s.busiest_hour !== null ? `Average players by day and hour · busiest around ${hr(s.busiest_hour)}` : "Average players by day and hour"}><span />{Array.from({ length: 24 }, (_, i) => <span key={"h" + i} className="lab">{i % 6 === 0 ? i : ""}</span>)}
          {hm.map((row, di) => [<span key={"d" + di} className="lab rl">{DAYS[di]}</span>,
            ...row.map((v, hh) => <span key={di + ":" + hh} className="c" style={{ background: shade(v) }} title={`${DAYS[di]} ${hr(hh)} · ` + (v === null ? "no data" : `${v} players avg`)} />)])}</div>
        <div className="legend">fewer {[0, 2, 4, 6].map(i => <i key={i} style={{ background: `var(--heat-${i})` }} />)} more</div></div>
    </div>
    <div className="grid g2" style={{ marginTop: 16 }}>
      <div className="card tight"><table><thead><tr><th>Top players (30 days)</th><th className="num">Time played</th><th className="num">Sessions</th></tr></thead><tbody>
        {d.top.length ? d.top.map(p => <tr key={p.name}><td><Who name={p.name} /><div className="small muted">{`last seen ${L.ago(p.last_seen)}`}</div></td><td className="num">{L.fmtDur(p.seconds)}</td><td className="num">{p.sessions}</td></tr>)
          : <tr><td colSpan={3} className="muted">No players yet</td></tr>}</tbody></table></div>
      <div className="card tight"><table><thead><tr><th>Recent sessions</th><th className="num">Started</th><th className="num">Length</th></tr></thead><tbody>
        {d.recent.length ? d.recent.slice(0, 12).map((r, i) => <tr key={i}><td><Who name={r.name} bold={false} /></td><td className="num muted">{L.fmtTime(r.start)}</td><td className="num">{r.minutes + " min"}</td></tr>)
          : <tr><td colSpan={3} className="muted">No sessions yet</td></tr>}</tbody></table></div>
    </div>
    <Returning r={d.retention} />
    <Records d={d} />
    <MapStats key={"s" + reload} /></>}
    {/* one verb (Delete), red, asks once, and far from the daily buttons */}
    {!isViewer() && d.has_data && <div className="row" style={{ marginTop: 24 }}><span className="spacer" /><button className="btn sm danger" onClick={clear}>Delete statistics</button></div>}
    <ProfileHost onBan={onBan} />
  </>);
}
