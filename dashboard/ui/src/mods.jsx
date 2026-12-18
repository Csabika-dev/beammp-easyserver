// Mods page: upload, download size and disk space, light mode, ready-made mod packs, your own mod packs (mod sets),
// share code and .zip, the mod list, server plugins, quarantine.
import { useEffect, useRef, useState } from "react";
import * as L from "./legacy.js";
import { cacheGet, cachedApi, Dialog, DialogButtons, Empty, Fold, Oops, PageWait, SkelCard, ask as askFirst, plural, revealIn, useEveryVisible } from "./ui.jsx";
import { BatchProgress, ReadyPacks, warnReason } from "./modpacks.jsx";

const S = () => L.state();
const NEW_TAB = { target: "_blank", rel: "noopener noreferrer" };
// one short set of words for the virus check (B-29): what it found, not a promise
const SAFETY = { clean: ["good", "Checked"], warning: ["warn", "Needs a look"], unchecked: ["", "Not checked yet"], blocked: ["bad", "Blocked"] };
const noZip = n => String(n).replace(/\.zip$/i, "");
// How long a new player waits for the mods: the download size over the upload speed (or the mod download limit).
const waitFmt = s => s < 90 ? `${Math.max(1, s)} seconds` : `${Math.round(s / 60)} minutes`;
// What joining really took: measured by the game plugin, from "joining" to driving.
function RealWaits({ w }) {
  if (!w || (!w.joins && !w.gave_up)) return null;
  const slow = w.joins >= 10 && w.slowest > w.typical * 1.5;
  return <div className="small" style={{ marginTop: 4 }}>
    {w.joins > 0 && `Last ${w.days} days: joining took ${waitFmt(w.typical)} for most players${slow ? ` (1 in 10 waited over ${waitFmt(w.slowest)})` : ""}.`}
    {w.gave_up > 0 && <>{" "}<b style={{ color: w.gave_up * 5 >= w.joins + w.gave_up ? "var(--crit-ink)" : undefined }}>{`${w.gave_up === 1 ? "1 player" : w.gave_up + " players"} left while still loading`}</b>{` (after ${waitFmt(w.gave_up_after)}).`}</>}
  </div>;
}
function JoinTime({ d }) {
  if (!d.download) return <RealWaits w={d.waits} />;
  const up = (d.upload_mbit || 0) * 1000, lim = d.limit_kbps || 0;
  const kbps = up && lim ? Math.min(up, lim) : up || lim;
  if (!kbps) return <><div className="small muted" style={{ marginTop: 4 }}>{"Enter your upload speed under Settings → Computer load to see how long joining takes."}</div><RealWaits w={d.waits} /></>;
  const secs = d.download * 8 / (kbps * 1000), min = Math.round(secs / 60);
  const t = secs < 90 ? `${Math.max(1, Math.round(secs))} seconds` : min === 1 ? "1 minute" : `${min} minutes`;
  const on = d.mods.filter(m => m.enabled).sort((a, b) => b.size - a.size), top = on.slice(0, 3);
  const share = Math.round(top.reduce((a, m) => a + m.size, 0) / d.download * 100);
  return <div className="small" style={{ marginTop: 4 }}>
    {`A new player waits about ${t} for it${lim && (!up || lim < up) ? " (with your mod download limit)" : ""} - longer if several join at once or their internet is slower.`}
    {on.length > 3 && share >= 50 && <>{" "}{`${top.map(m => m.name.replace(/\.zip$/i, "")).join(", ")} are ${share}% of it.`}</>}
  <RealWaits w={d.waits} /></div>;
}
// Smart mod manager: mods players download but don't use, and what turning them off saves
const KIND = { unused: "Not used", map: "Map not played", double: "Duplicate" };
function ModAdvice({ version, onChange }) {
  const [a, setA] = useState(null), [open, setOpen] = useState(false);
  useEffect(() => { L.api("/api/mods/advice").then(setA).catch(() => setA(null)); }, [version]);
  if (!a || !a.items.length) return null;
  const off = async name => { try { const r = await L.api("/api/mods/action", { json: { action: "off", name } }); L.toast(r.note || "Turned off"); onChange(); } catch (e) { L.toast(e.message); } };
  const fmt = s => s < 90 ? `${Math.max(1, s)} seconds` : `${Math.round(s / 60)} minutes`;
  return <div className="card" style={{ marginBottom: 16 }}>
    <div className="row"><b>{plural(a.items.length, "1 mod players download but don't use", "{} mods players download but don't use")}</b><span className="spacer" /><button className="btn sm" onClick={() => setOpen(!open)}>{open ? "Hide" : "Show"}</button></div>
    <p className="small muted" style={{ margin: "4px 0 0" }}>{`Turning them off saves every new player ${L.fmtSize(a.save)}`}{a.secs_now != null ? ` - joining goes from about ${fmt(a.secs_now)} to ${fmt(a.secs_after)}.` : "."}{" Turned-off mods stay on the Mods page, so you can turn them back on any time."}</p>
    {!a.enough && <p className="small muted" style={{ margin: "4px 0 0" }}>{"Unused vehicles show up here after a week of playing."}</p>}
    {open && a.items.map(x => <div key={x.name} className="row small" style={{ padding: "8px 0", borderTop: "1px solid var(--line)", gap: 8 }}>
      <span className="badge">{KIND[x.kind] || x.kind}</span>
      <div style={{ flex: 1, minWidth: 0 }}><b>{x.name.replace(/\.zip$/i, "")}</b> <span className="muted">{L.fmtSize(x.size)}</span><div className="muted">{x.why}</div></div>
      <button className="btn sm" onClick={() => off(x.name)}>Turn off</button></div>)}
  </div>;
}
// A file name as text: bidi control characters left out (a hand-copied name with U+202E would show the wrong way round)
// and the name isolated, so right-to-left letters in it don't move the badges next to it.
const BIDI = /[\u200e\u200f\u202a-\u202e\u2066-\u2069\u061c]/g;
const FileName = ({ n }) => <bdi data-notr>{String(n).replace(BIDI, "")}</bdi>;
const Lines = ({ items, pre = "" }) => items.map((t, i) => <span key={i}>{i > 0 && <br />}{pre + t}</span>);

// "May be broken" (1.22): mods EasyServer noticed problems with, the reason for each, Turn it off / Not broken.
// Every text is plain React text (the log line too): never HTML.
function BrokenMods({ mods, hidden, later, onChange }) {
  const rows = mods.filter(x => x.warn && !x.builtin && !hidden.has("warn:" + x.name));
  const isOn = x => x.enabled || x.parked;
  const anyOn = rows.some(isOn);
  const [open, setOpen] = useState(null);           // null: open while a mod that is on has a warning
  const [busy, setBusy] = useState(() => new Set());  // "Turn it off" sent and not answered yet: no second request
  const sent = useRef(new Set());                     // the same, at once (two clicks before the page redraws)
  if (!rows.length) return null;
  const shown = open === null ? anyOn : open;
  rows.sort((a, b) => (isOn(b) ? 1 : 0) - (isOn(a) ? 1 : 0) || a.name.localeCompare(b.name));
  const mark = (name, on) => { on ? sent.current.add(name) : sent.current.delete(name); setBusy(new Set(sent.current)); };
  const off = async name => {
    if (sent.current.has(name)) return;
    mark(name, true);
    try { const r = await L.api("/api/mods/action", { json: { action: "off", name } }); L.toast(r.note || "Turned off"); onChange(); }
    catch (e) { L.toast(e.message, 7000); }
    mark(name, false);
  };
  const fine = name => later("warn:" + name, `Marked ${name} as not broken.`, "/api/mods/broken", { action: "dismiss", name });
  return <div className="card" style={{ marginBottom: 16 }}>
    <div className="row"><b data-place="Broken mods">{plural(rows.length, "1 mod may be broken", "{} mods may be broken")}</b><span className="spacer" />
      <button type="button" className="btn sm" aria-expanded={shown} onClick={() => setOpen(!shown)}>{shown ? "Hide" : "Show"}</button></div>
    <p className="small muted" style={{ margin: "4px 0 0" }}>{"EasyServer noticed problems with these mods. Turning a mod off keeps the file: you can turn it back on any time."}</p>
    {shown && rows.map(x => { const w = x.warn, codes = Array.isArray(w.codes) ? w.codes : [];
      return <div key={x.name} className="row small mb-row" style={{ padding: "8px 0", borderTop: "1px solid var(--line)", gap: 8, flexWrap: "wrap" }}>
        <div style={{ flex: "1 1 240px", minWidth: 0, overflowWrap: "anywhere" }}><b><FileName n={x.name.replace(/\.zip$/i, "")} /></b>{!isOn(x) && <> <span className="badge">off</span></>}
          {codes.map(c => warnReason(c, w)).filter(Boolean).map((t, i) => <div key={i}>{t}</div>)}
          {!isOn(x) && <div className="muted">{"It's turned off, so players don't get it."}</div>}
          {w.line && codes.includes("log") && <details style={{ marginTop: 4 }}><summary className="small">{"Show the log line"}</summary>
            <code data-notr style={{ display: "block", whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{w.line}</code></details>}</div>
        <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
          {w.rid ? <a className="btn sm" href={`https://www.beamng.com/resources/${Number(w.rid) | 0}/`} title="Open on beamng.com" {...NEW_TAB}>Page</a> : null}
          {isOn(x) && <button type="button" className="btn sm" disabled={busy.has(x.name)} onClick={() => off(x.name)}>{"Turn it off"}</button>}
          <button type="button" className="btn sm" onClick={() => fine(x.name)}>{"Not broken"}</button></div>
      </div>; })}
  </div>;
}

// A dialog drawn by React (B-22): now the shared Dialog of ui.jsx (Escape, focus kept inside and given back,
// role="dialog"). Kept so older callers in other files go on working; new code uses Dialog itself.
export function Modal({ children, onClose, width }) {
  return <Dialog onClose={onClose} width={width}>{children}</Dialog>;
}

/* ---------------- uploads (drag & drop) */
function Uploads({ roomLeft, onDone }) {
  const [items, setItems] = useState([]), [over, setOver] = useState(false);
  const file = useRef(null), room = useRef(roomLeft);
  useEffect(() => { room.current = roomLeft; }, [roomLeft]);
  const set = (id, patch) => setItems(xs => xs.map(x => x.id === id ? { ...x, ...patch } : x));
  // msg: still working (grey, with the bar); bad: it failed (red, no bar); blocked / ok: finished (B-20)
  const one = (f, id) => new Promise(res => {
    if (!/\.zip$/i.test(f.name)) { set(id, { msg: null, bad: "Only .zip files" }); return res(); }
    if (room.current != null && f.size > room.current) { set(id, { msg: null, bad: `Not enough space: this mod is ${L.fmtSize(f.size)} and only ${L.fmtSize(room.current)} is free. Delete or turn off mods you don't play, or use a bigger drive.` }); return res(); }
    const { CSRF, SERVER } = S(), x = new XMLHttpRequest();
    x.open("PUT", "/api/mods/upload?name=" + encodeURIComponent(f.name));
    x.setRequestHeader("X-ES-CSRF", CSRF); x.setRequestHeader("X-ES-Server", SERVER);
    x.upload.onprogress = e => { if (e.lengthComputable) set(id, { pct: e.loaded / e.total * 100 }); };
    x.upload.onload = () => set(id, { msg: "Checking for viruses…" });
    x.onload = () => {
      let j = {}; try { j = JSON.parse(x.responseText); } catch (e) {}
      if (x.status === 422) set(id, { msg: null, blocked: j.reasons || [] });
      else if (x.status !== 200) set(id, { msg: null, bad: j.error || "Upload failed" });
      else { if (room.current != null) room.current = Math.max(0, room.current - f.size); set(id, { msg: null, ok: j }); }
      res();
    };
    x.onerror = () => { set(id, { msg: null, bad: "Upload failed" }); res(); };
    x.send(f);
  });
  const upload = async files => {
    const added = files.map((f, i) => ({ id: Date.now() + ":" + i, name: f.name, pct: 0, msg: "Uploading…" }));
    setItems(xs => [...xs, ...added]);
    for (let i = 0; i < files.length; i++) await one(files[i], added[i].id);
    onDone();
  };
  const drag = on => e => { e.preventDefault(); setOver(on); };
  const choose = () => file.current.click();
  const done = items.filter(u => !u.msg);
  // the drop zone is a real button for the keyboard and screen readers (B-21)
  return (<>
    <div className={"drop" + (over ? " over" : "")} role="button" tabIndex={0} aria-label="Upload mods: choose .zip files"
      onClick={choose} onKeyDown={e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); choose(); } }}
      onDragEnter={drag(true)} onDragOver={drag(true)} onDragLeave={drag(false)}
      onDrop={e => { e.preventDefault(); setOver(false); upload([...e.dataTransfer.files]); }}>
      <b>Drag &amp; drop mods here</b><br /><span className="muted">or click to choose files</span>
      <input ref={file} id="mod_files" type="file" accept=".zip" multiple hidden onChange={e => { upload([...e.target.files]); e.target.value = ""; }} /></div>
    {done.length > 0 && <div className="row" style={{ marginTop: 8 }}><span className="spacer" />
      <button type="button" className="btn sm ghost" onClick={() => setItems(xs => xs.filter(u => u.msg))}>{"Clear finished"}</button></div>}
    <div>{items.map(u => <div key={u.id} className="card" style={{ marginTop: 10 }}><b><FileName n={u.name} /></b>{u.msg && <div className="bar"><i style={{ width: u.pct + "%" }} /></div>}
      <div className="small muted" role={u.bad || u.blocked ? "alert" : undefined}>{u.msg ? u.msg
        : u.bad ? <span style={{ color: "var(--crit-ink)" }}>{u.bad}</span>
          : u.blocked ? <><b style={{ color: "var(--crit-ink)" }}>Blocked - not uploaded.</b><br /><Lines items={u.blocked} /></>
            : u.ok ? <><span style={{ color: "var(--good-ink)" }}>{`✓ Uploaded and checked (${(u.ok.checks || []).join(" + ")})`}</span>{u.ok.maps && u.ok.maps.length ? ` · contains map ${u.ok.maps.join(", ")}` : ""}
              {u.ok.safety === "warning" && <div style={{ color: "var(--warn-ink)" }}><Lines items={u.ok.reasons} pre="⚠ " /></div>}</> : null}</div></div>)}</div>
  </>);
}

/* ---------------- plugin install review */
function PluginReview({ j, onClose }) {
  const pl = j.plan, [trust, setTrust] = useState(false), [busy, setBusy] = useState(false);
  const ok = async () => {
    setBusy(true);
    try { const r = await L.api("/api/plugins/install", { json: { job: j.job, trust } }); L.toast(r.note, 9000); onClose(true); }
    catch (e) { L.toast(e.message, 8000); setBusy(false); }
  };
  // the shared Dialog (B-22): Escape and a click outside cancel, the focus starts on Cancel (a trust decision).
  // While it installs, the box waits for the answer: closing it then would skip reloading the list.
  return (<Dialog title={`Install ${j.name}?`} onClose={() => { if (!busy) onClose(false); }} mustAnswer={busy} width="min(620px,100%)">
    <p className="small muted">{`${j.version || ""} · ${L.fmtSize(j.size || 0)}`}{" · "}<span className="mono" title={"SHA-256: " + (j.sha256 || "")}>{(j.sha256 || "").slice(0, 16) + "…"}</span></p>
    <p className="small"><b>Goes on the server</b>{" (the server's plugin folder):"}</p>
    <ul className="small">{pl.server.length ? pl.server.map(s => <li key={s.folder}><span className="mono">{s.folder}</span>{" - "}{plural(s.files, "1 file", "{} files")}{", "}{plural(s.lua, "1 script", "{} scripts")}</li>) : <li>nothing</li>}</ul>
    <p className="small"><b>Players download</b>{" (virus-checked):"}</p>
    <ul className="small">{pl.client.length ? pl.client.map(c => <li key={c} className="mono">{c}</li>) : <li>nothing</li>}</ul>
    {pl.skipped > 0 && <p className="small muted">{plural(pl.skipped, "1 other file (readme, licence …) is left out.", "{} other files (readme, licence …) are left out.")}</p>}
    {!j.entry && <label className="toggle"><input type="checkbox" checked={trust} onChange={e => setTrust(e.target.checked)} /><span><b>I trust this plugin's author</b><small>It isn't on the list. A server plugin can read and change files the server can reach.</small></span></label>}
    <DialogButtons><button type="button" className="btn" data-autofocus="" disabled={busy} onClick={() => onClose(false)}>Cancel</button>
      <button type="button" className="btn primary" disabled={busy} onClick={ok}>{busy ? "Installing…" : "Install"}</button></DialogButtons>
  </Dialog>);
}

/* ---------------- server plugins */
function Plugins() {
  const [d, setD] = useState(() => cacheGet("/api/plugins") ?? null), [busy, setBusy] = useState({}), [review, setReview] = useState(null);
  const [gone, setGone] = useState(() => new Set()), [err, setErr] = useState(""), [sending, setSending] = useState(false);
  const file = useRef(null);
  const load = async () => { try { setD(await cachedApi("/api/plugins")); setErr(""); } catch (e) { if (e.message !== "Please log in") setErr(e.message); } };
  useEffect(() => { load(); }, []);
  if (!d) return err ? <Oops err={err} retry={load} style={{ marginTop: 16 }} /> : <SkelCard lines={1} style={{ marginTop: 16 }} />;
  const inst = Object.fromEntries(d.installed.filter(p => !p.id.startsWith("file-") && !p.id.startsWith("manual-")).map(p => [p.id, p]));
  const Errs = ({ p }) => p.errors ? <div className="small" style={{ color: "var(--crit-ink)" }}>{plural(p.errors, "1 script error in the log:", "{} script errors in the log:")}{" "}<span className="mono">{p.last_error}</span></div> : null;
  const call = async (path, body) => { try { const r = await L.api(path, { json: body }); if (r.note) L.toast(r.note, 7000); load(); } catch (e) { L.toast(e.message, 7000); } };
  const askReview = j => new Promise(res => setReview({ j, res }));
  const get = async id => {
    setBusy(b => ({ ...b, [id]: "Starting…" }));
    let r; try { r = await L.api("/api/plugins/fetch", { json: { id } }); } catch (e) { setBusy(b => ({ ...b, [id]: null })); return L.toast(e.message, 7000); }
    const tick = async () => {
      let j; try { j = await L.api("/api/plugins/job?job=" + r.job); } catch (e) { setBusy(b => ({ ...b, [id]: null })); return L.toast(e.message); }
      if (!j.finished) { setBusy(b => ({ ...b, [id]: j.total ? Math.round(100 * j.done / j.total) + "%" : j.done ? L.fmtSize(j.done) : j.state })); return setTimeout(tick, 800); }
      setBusy(b => ({ ...b, [id]: null }));
      if (!j.ok) return L.toast(j.error, 10000);
      if (await askReview(j)) load();
    };
    tick();
  };
  // a .zip from this computer: "Checking the file…" on the button until the review box shows (B-23)
  const upload = async e => {
    const f = e.target.files[0]; if (!f) return;
    e.target.value = "";
    const { CSRF, SERVER } = S();
    setSending(true);
    let r, j = {};
    try { r = await fetch("/api/plugins/upload?name=" + encodeURIComponent(f.name), { method: "PUT", headers: { "X-ES-CSRF": CSRF, "X-ES-Server": SERVER }, body: f }); }
    catch (x) { setSending(false); return L.toast("Can't reach the dashboard. Check your connection and try again.", 9000, "error"); }
    try { j = await r.json(); } catch (x) {}
    setSending(false);
    if (!r.ok) return L.toast(j.error || "Upload failed", 9000, "error");
    if (await askReview(j)) load();
  };
  // Removed with Undo: its files (and any data it keeps in its folder) are deleted after a few seconds.
  const remove = p => {
    const hide = on => setGone(g => { const n = new Set(g); on ? n.add(p.id) : n.delete(p.id); return n; });
    hide(true);
    L.undoable(`${p.name} removed.`, "/api/plugins/remove", { id: p.id }, { onUndo: () => hide(false), after: r => { if (r && r.note) L.toast(r.note, 7000); load(); } });
  };
  const installed = d.installed.filter(p => !gone.has(p.id));
  // folds closed like the packs; open at first when plugins are installed (a script error then shows at once)
  return (<Fold id="mods-plugins" title="Server plugins" on={installed.some(p => p.on) ? true : undefined} pill={installed.length ? plural(installed.length, "1 installed", "{} installed") : undefined}
    open={installed.length > 0 || d.own_errors > 0} style={{ marginTop: 16 }}>
    <p className="small muted">Plugins add game modes and tools that run on the server (scripts in the server's plugin folder). EasyServer downloads each one from its author's own GitHub page, shows you what goes where, and installs it only when you say so. <b>A plugin can do anything the server can</b> - only install ones you trust. Restart the server after a change.</p>
    {!d.writable && <div className="banner warn">EasyServer can't write to the server's plugin folder yet. Run the installer once more - it updates the folder permissions.</div>}
    {installed.length > 0 && <><h3>Installed</h3><table><tbody>{installed.map(p => <tr key={p.id}><td><b className={p.on ? "" : "muted"}>{p.name}</b> {!p.on && <span className="badge">off</span>}{!p.catalog && <span className="badge warn">not from the list</span>}
      <div className="small muted">{(p.author ? `By ${p.author} · ` : "") + (p.version || "") + (p.client.length ? ` · players download: ${p.client.join(", ")}` : "")}{p.page && <>{" · "}<a href={p.page} {...NEW_TAB}>page</a></>}</div><Errs p={p} /></td>
      <td className="num">{d.owner && <div className="row" style={{ justifyContent: "flex-end", gap: 6 }}><button className="btn sm" onClick={() => call("/api/plugins/toggle", { id: p.id, on: !p.on })}>{p.on ? "Turn off" : "Turn on"}</button>
        <button className="btn sm danger" onClick={() => remove(p)}>Remove</button></div>}</td></tr>)}</tbody></table></>}
    {d.other.length > 0 && <><h3>Copied in by hand</h3><table><tbody>{d.other.map(p => <tr key={p.folder}><td><b>{p.folder}</b><Errs p={p} /></td>
      <td className="num">{d.owner && <button className="btn sm" onClick={() => call("/api/plugins/adopt", { folder: p.folder })}>Manage</button>}</td></tr>)}</tbody></table></>}
    {d.own_errors > 0 && <div className="banner warn">{plural(d.own_errors, "EasyServer's own plugin has 1 script error in the log - another plugin may be interfering. Check Logs.", "EasyServer's own plugin has {} script errors in the log - another plugin may be interfering. Check Logs.")}</div>}
    <h3>Community plugins</h3>
    <div className="grid g2" style={{ gap: 10 }}>{d.catalog.map(p => <div key={p.id} className="card tight" style={{ padding: "12px 14px" }}>
      <div className="row"><b>{p.name}</b><span className="spacer" />{inst[p.id] && <span className="badge good">installed</span>}</div>
      <div className="small">{p.about}</div>
      <div className="small muted" style={{ marginTop: 4 }}>By <b>{p.author}</b>{" · "}<a href={p.page} {...NEW_TAB}>{p.repo}</a>{p.license ? ` · License: ${p.license}` : ""}</div>
      {p.notes.length > 0 && <ul className="small" style={{ margin: "6px 0 0 16px", padding: 0 }}>{p.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
      {d.owner && <div className="row" style={{ marginTop: 8 }}><button className={"btn sm " + (inst[p.id] ? "" : "primary")} disabled={!!busy[p.id]} onClick={() => get(p.id)}>{busy[p.id] || (inst[p.id] ? "Update" : "Install…")}</button></div>}
    </div>)}</div>
    <p className="small muted" style={{ marginTop: 8 }}>Plugins belong to their authors - thank them on their pages! Missing one? It can be added to the list on GitHub.</p>
    {d.owner && <div className="row" style={{ marginTop: 6 }}><button type="button" className="btn sm" disabled={sending} onClick={() => file.current.click()}>{sending ? "Checking the file…" : "Install a plugin from a .zip file…"}</button><input ref={file} type="file" accept=".zip" hidden onChange={upload} /></div>}
    {review && <PluginReview j={review.j} onClose={ok => { review.res(ok); setReview(null); }} />}
  </Fold>);
}

/* ---------------- one row of the mod list */
function ModRow({ x, u, act, useMap, update, warnHidden }) {
  const [b, setB] = useState(false);
  const sf = SAFETY[x.safety] || SAFETY.unchecked, wc = x.warn && !warnHidden && Array.isArray(x.warn.codes) ? x.warn.codes : [];
  // the name without ".zip", as in the other cards (B-28); the full file name is in the tooltip
  return (<tr><td style={{ overflowWrap: "anywhere" }}><b className={x.enabled ? "" : "muted"} title={x.name}><FileName n={noZip(x.name)} /></b>
    {x.builtin ? <span className="badge good">EasyServer tools</span> : <span className={"badge " + sf[0]}>{sf[1]}</span>}
    {!x.builtin && wc.length > 0 && <span className="badge warn" title={warnReason(wc[0], x.warn)}>{"May be broken"}</span>}
    {x.enabled ? null : x.parked ? <span className="badge">waiting - light mode</span> : <span className="badge">off</span>}
    {x.maps.map(mp => <span key={mp} className="badge">{`map: ${mp}`}</span>)}
    {(x.needs || []).length > 0 && <span className="badge warn" title="This mod adds parts to a vehicle that isn't in the game or in your other mods, so it does nothing on its own. Add the mod that has this vehicle.">{`needs the mod for: ${x.needs.join(", ")}`}</span>}
    {u ? (u.update ? <span className="badge warn">{`update ${u.have || "?"} → ${u.latest || "new"}`}</span> : <span className="badge good">{u.have ? `up to date (${u.have})` : "up to date"}</span>) : null}
    {x.reasons.length > 0 && <div className="small" style={{ color: "var(--warn-ink)", marginTop: 4 }}><Lines items={x.reasons} /></div>}</td>
    <td className="num muted">{L.fmtSize(x.size)}</td>
    <td className="num"><div className="row" style={{ justifyContent: "flex-end", flexWrap: "wrap", gap: 6 }}>
      {u && u.update && <><button className="btn sm primary" disabled={b} onClick={async () => { setB(true); if (!(await update(x.name))) setB(false); }}>Update</button><a className="btn sm" href={u.page} {...NEW_TAB}>Page</a></>}
      {x.maps.length > 0 && (x.enabled || x.parked) && <button className="btn sm" onClick={() => useMap(x.maps[0])}>Use map</button>}
      {x.builtin ? <span className="small muted">Config → In-game tools: commands, teleport &amp; repair</span>
        : <>{!x.parked && <button className="btn sm" onClick={() => act("toggle", x.name)}>{x.enabled ? "Turn off" : "Turn on"}</button>}<button className="btn sm danger" onClick={() => act("delete", x.name)}>Delete</button></>}
    </div></td></tr>);
}

/* ---------------- mod updates: newer versions on beamng.com, Update / Update all, and when they go in by themselves */
// the reasons of a mod's "may be broken" warning, each its own sentence
const warnLines = w => ((w && w.codes) || []).map(c => warnReason(c, w)).filter(Boolean);
// one choice, shown as one row of buttons (V-18): [value, button, what it does]
const MU_MODES = [
  ["off", "Off - only tell me", (n, daily) => daily ? "The dashboard still checks once a day and tells you when an update is out. Press Update when it suits you." : "You get a notification when an update is out. Press Update when it suits you."],
  ["empty", "When nobody is playing", () => "Updates go in by themselves while the server is empty. A running server restarts for them."],
  ["always", "Always, as soon as an update is found", n => `The server restarts with the new mod even while people play: they have to rejoin and download it. They get a chat warning a minute before the restart, and a running race, tournament round, party game or event step can finish first (at most ${n} minutes).`],
];
function ModUpdates({ mu, mods, busyHere, onStarted, onChange }) {
  const [checking, setChecking] = useState(false), [starting, setStarting] = useState(false), [ask, setAsk] = useState(false);
  const [mode, setMode] = useState(mu.mode || "off"), [saving, setSaving] = useState(false), [msg, setMsg] = useState("");
  const okBtn = useRef(null);
  useEffect(() => { setMode(mu.mode || "off"); }, [mu.mode]);
  useEffect(() => { if (ask && okBtn.current) okBtn.current.focus(); }, [ask]);
  const U = mu.mods || {}, repoN = Object.keys(U).length, byName = Object.fromEntries(mods.map(m => [m.name, m]));
  const list = Object.entries(U).filter(([, u]) => u.update).sort((a, b) => (a[1].title || a[0]).localeCompare(b[1].title || b[0]));
  const locked = busyHere || starting;
  const check = async () => {
    setChecking(true); setMsg("Asking beamng.com…");
    try { const r = await L.api("/api/mods/updates", { json: {} }); setMsg(r.note); onChange(); } catch (e) { setMsg(e.message); }
    setChecking(false);
  };
  const start = async name => {
    setAsk(false); setStarting(true);
    try { const r = name ? await L.api("/api/mods/update", { json: { name } }) : await L.api("/api/mods/updateall", { json: {} }); setMsg(r.note); onStarted(); }
    catch (e) { setMsg(e.message); }
    setStarting(false);
  };
  const pick = async v => {
    if (v === mode) return;
    // "Always" can restart the server while people play: asked once, in red (B-25)
    if (v === "always" && !(await askFirst({ title: "Install mod updates even while people play?", text: MU_MODES[2][2](mu.wait_max || 15), ok: "Yes, always", danger: true }))) return;
    const was = mode; setMode(v); setSaving(true);
    try { const r = await L.api("/api/mods/updates", { json: { mode: v } }); setMsg(r.note); onChange(); } catch (e) { setMode(was); setMsg(e.message); }
    setSaving(false);
  };
  // an install that had the daily check off before 1.22 (the old "Check every day" switch): Off alone can't turn it on
  // (with "Off" the daily check can be turned off too: then beamng.com is only asked on Check now)
  const daily = async on => {
    setSaving(true);
    try { const r = await L.api("/api/mods/updates", { json: { on } }); setMsg(r.note || ""); onChange(); } catch (e) { setMsg(e.message); }
    setSaving(false);
  };
  return (<div className="card" style={{ marginBottom: 16 }} onKeyDown={e => { if (e.key === "Escape" && ask) { e.stopPropagation(); setAsk(false); } }}>
    <div className="row"><h2 style={{ margin: 0 }}>Mod updates</h2>{list.length > 0 && <span className="badge warn">{list.length === 1 ? "1 update" : `${list.length} updates`}</span>}
      <span className="spacer" /><button type="button" className="btn sm" disabled={checking} onClick={check}>{checking ? "Checking…" : "Check now"}</button></div>
    {/* the answer to Check now, Update and the choice below: right under the button (B-24) */}
    <p className="small" aria-live="polite" style={{ margin: msg ? "6px 0 0" : 0 }}>{msg}</p>
    <p className="small muted" style={{ margin: "4px 0 0" }}>{mu.checked ? `Last check: ${L.ago(mu.checked)}.` : "Not checked yet."}{" "}
      {mu.on !== false ? "Once a day the dashboard asks beamng.com for newer versions of your mods from the BeamNG repository." : "The daily check is off: updates are only looked for when you press Check now."}
      {mu.can_mode !== false && (mu.on === false ? <>{" "}<button type="button" className="linkbtn small" disabled={saving} onClick={() => daily(true)}>{"Turn on the daily check"}</button></>
        : mode === "off" && <>{" "}<button type="button" className="linkbtn small" disabled={saving} onClick={() => daily(false)}>{"Turn off the daily check"}</button></>)}</p>
    {list.length > 0 ? <table style={{ marginTop: 10 }}><tbody>{list.map(([n, u]) => {
      const m = byName[n] || {}, size = u.size != null ? u.size : m.size, w = warnLines(m.warn);
      return (<tr key={n}><td><b data-notr>{u.title || n}</b>
        <div className="small">{`${u.have || "?"} → ${u.latest || "new version"}`}{size ? <span className="muted">{` · now ${L.fmtSize(size)}`}</span> : null}{u.enabled === false && <span className="muted">{" · turned off"}</span>}</div>
        {w.map((t, i) => <div key={i} className="small" style={{ color: "var(--warn-ink)" }}>{"⚠ "}{t}</div>)}</td>
        <td className="num"><div className="row" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="btn sm primary" disabled={locked} onClick={() => start(n)}>Update</button><a className="btn sm" href={u.page} {...NEW_TAB}>Page</a></div></td></tr>);
    })}</tbody></table>
      : <p className="small" style={{ margin: "10px 0 0" }}>{repoN ? (repoN === 1 ? "Your mod from the BeamNG repository is up to date." : `All ${repoN} mods from the BeamNG repository are up to date.`)
        : mu.checked ? "None of your mods come from the BeamNG repository." : "Press Check now to look for updates."}</p>}
    {list.length > 1 && (ask ? <div className="row small" role="group" aria-label="Update all" style={{ marginTop: 8 }}>
      <span style={{ flex: "1 1 220px" }}>{`Download and install ${list.length} mod updates? Each one is virus-checked first.`}</span>
      <button ref={okBtn} type="button" className="btn sm primary" disabled={locked} onClick={() => start(null)}>Update all</button>
      <button type="button" className="btn sm" onClick={() => setAsk(false)}>Cancel</button></div>
      : <div className="row" style={{ marginTop: 8 }}><button type="button" className="btn sm primary" disabled={locked} onClick={() => setAsk(true)}>{`Update all (${list.length})`}</button></div>)}
    <p className="small muted" style={{ margin: "8px 0 0" }}>{"Updates come from beamng.com one at a time, and each one is virus-checked. The new versions go in together, so the server restarts once."}</p>
    {mu.hand > 0 && <p className="small muted" style={{ margin: "4px 0 0" }}>{mu.hand === 1 ? "1 mod was uploaded by hand (not from the BeamNG repository), so it can't be checked for updates."
      : `${mu.hand} mods were uploaded by hand (not from the BeamNG repository), so they can't be checked for updates.`}</p>}
    {/* one choice: a row of buttons, like Normal / Advanced in Settings, and what the picked one does (V-18) */}
    <div style={{ margin: "12px 0 0" }}>
      <div className="small" id="mu-mode-l"><b>{"Install updates by themselves"}</b></div>
      <div className="seg" role="radiogroup" aria-labelledby="mu-mode-l" style={{ marginTop: 6, flexWrap: "wrap" }}>
        {MU_MODES.map(([v, title]) => <button key={v} type="button" role="radio" aria-checked={mode === v} className={mode === v ? "on" : ""}
          disabled={saving || mu.can_mode === false} onClick={() => pick(v)}>{title}</button>)}</div>
      <p className="small muted" style={{ margin: "6px 0 0" }}>{(MU_MODES.find(m => m[0] === mode) || MU_MODES[0])[2](mu.wait_max || 15, mu.on !== false)}</p>
    </div>
    {mu.can_mode === false && <p className="small muted" style={{ margin: "4px 0 0" }}>{"Only an account with access to every server can change this."}</p>}
  </div>);
}

/* ---------------- your mod packs (saved mod sets), share code and .zip */
// The same names the server takes (clean_set_name): Python's \w is Unicode, so letters and numbers of any language.
const PACK_NAME = /^[\p{L}\p{N}_ .,'!&()+#-]+$/u;
function YourPacks({ sets, anyOn, nameRef, owner, later, onChange, onStarted, startOpen }) {
  const [v, setV] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const [ask, setAsk] = useState(null);           // {name, a: "apply" | "save"}: the one open confirm row
  const [mpres, setMpres] = useState("");
  const okBtn = useRef(null), mpfile = useRef(null), back = useRef(null);
  useEffect(() => { if (ask && okBtn.current) okBtn.current.focus(); }, [ask]);
  const n = v.replace(/\s+/g, " ").trim();
  const badChars = !!n && !PACK_NAME.test(n);
  const clash = n ? sets.find(x => x.name.toLowerCase() === n.toLowerCase()) : null;
  const post = async (action, name) => {
    const r = await L.api("/api/mods/sets", { json: { action, name } });
    L.toast(r.note, 8000); onChange(); return r;
  };
  const save = async e => {
    e.preventDefault();
    if (!n || badChars) return;
    setBusy(true); setErr("");
    try { await post("save", n); setV(""); } catch (x) { setErr(x.message); }
    setBusy(false);
  };
  const open = (name, a, e) => { back.current = e.currentTarget; setAsk({ name, a }); };
  // the row's buttons are only hidden while it asks, so focus can go back to the one that opened it
  const shut = () => { setAsk(null); const b = back.current; if (b) setTimeout(() => b.isConnected && b.focus()); };
  const confirmGo = async () => {
    const a = ask;
    // "Switch to this pack" is gone once the pack is on: focus then goes to the row's "Replace", not to the page
    if (a.a === "apply" && back.current) back.current = back.current.parentElement.querySelector("[data-upd]") || back.current;
    shut();
    try { await post(a.a, a.name); } catch (x) { L.toast(x.message, 6000); }
  };
  const importPack = async e => {
    const f = e.target.files[0]; if (!f) return;
    setMpres("Importing and virus-checking…");
    const { CSRF, SERVER } = S();
    const r = await fetch("/api/import?settings=0", { method: "PUT", headers: { "X-ES-CSRF": CSRF, "X-ES-Server": SERVER }, body: f });
    let j = {}; try { j = await r.json(); } catch (x) {}
    e.target.value = "";
    if (!r.ok) return setMpres(j.error || "Import failed");
    if (!j.report.modpack) return setMpres("That was a full server export - it was imported as one.");
    setMpres(""); L.toast(j.note, 8000);
    if (j.report.mods_blocked.length) { const n = j.report.mods_blocked.length; setTimeout(() => L.toast(plural(n, "1 mod was blocked by the virus check.", "{} mods were blocked by the virus check."), 8000, "error"), 2600); } onChange();
  };
  const onKey = e => { if (e.key === "Escape" && ask) { e.stopPropagation(); shut(); } };
  const asking = x => ask && ask.name === x.name;
  return (<Fold id="mods-yourpacks" title="Your mod packs" pill={sets.length ? plural(sets.length, "1 pack", "{} packs") : undefined} open={startOpen} style={{ marginBottom: 16 }}>
    <div onKeyDown={onKey}>
    <p className="small muted" style={{ margin: "4px 0 0" }}>{"Put the mods you want on the server and turn them on, then save them as a mod pack."}{" "}{"Switch between packs in one click: mods outside the pack are turned off, not deleted."}</p>
    <form className="mp-save" onSubmit={save} style={{ marginTop: 10 }}>
      <label className="f"><span className="small">{"Name for the new pack"}</span>
        <input ref={nameRef} type="text" maxLength={40} value={v} placeholder="Drift night" aria-invalid={badChars ? "true" : undefined} onChange={e => { setV(e.target.value); setErr(""); }} /></label>
      <button className="btn sm primary" disabled={!n || badChars || busy}>{clash ? `Replace ${clash.name}` : "Save as a mod pack"}</button>
      {badChars && <p className="small mp-line" role="alert" style={{ color: "var(--warn-ink)" }}>{"Use letters, numbers, spaces and . , ' ! & ( ) + # -"}</p>}
      {clash && !badChars && <p className="small muted mp-line">{`There's already a pack called ${clash.name}. Saving replaces it with the mods that are on now.`}</p>}
      {err && <p className="small mp-line" role="alert" style={{ color: "var(--crit-ink)" }}>{err}</p>}
    </form>
    {sets.length ? <table style={{ marginTop: 10 }}><tbody>{sets.map(x => <tr key={x.name}><td>
      <b data-notr>{x.name}</b>{x.active && <span className="badge good">on now</span>}
      <div className="small muted">{x.mods.length === 1 ? "1 mod" : `${x.mods.length} mods`}{" · " + L.fmtSize(x.size)}{x.missing.length > 0 && <>{" · "}<span style={{ color: "var(--warn-ink)" }}>{`${x.missing.length} no longer on the server`}</span></>}</div>
      {asking(x) && <div className="row small" role="group" aria-label={x.name} style={{ marginTop: 6 }}>
        <span style={{ flex: "1 1 220px" }}>{ask.a === "apply" ? `Switch to ${x.name}? Mods that aren't in this pack are turned off (not deleted).` : `Replace ${x.name} with the mods that are on now?`}</span>
        <button ref={okBtn} type="button" className="btn sm primary" onClick={confirmGo}>{ask.a === "apply" ? "Switch" : "Replace"}</button>
        <button type="button" className="btn sm" onClick={shut}>Cancel</button></div>}</td>
      <td className="num"><div className="row" style={{ justifyContent: "flex-end", display: asking(x) ? "none" : undefined }}>{!x.active && <button type="button" className="btn sm primary" onClick={e => open(x.name, "apply", e)}>Switch to this pack</button>}
        <button type="button" data-upd className="btn sm" title="Replace this pack with the mods that are on now" onClick={e => open(x.name, "save", e)}>Replace</button>
        <button type="button" className="btn sm danger" onClick={() => { setAsk(null); later("set:" + x.name, `Mod pack ${x.name} deleted.`, "/api/mods/sets", { action: "delete", name: x.name }); }}>Delete</button></div></td></tr>)}</tbody></table>
      : <p className="small muted" style={{ margin: "10px 0 0" }}>{anyOn ? "No packs yet. Turn on the mods for one kind of night, then save them here." : "No packs yet. Add some mods first."}</p>}
    <h3 style={{ margin: "16px 0 6px" }}>Share or move</h3>
    <div className="mp-share">
      <button type="button" className="btn sm" onClick={() => L.modpackCode(onStarted)}>Share code…</button>
      <span className="small muted">{"A short code with the mods from the BeamNG repository that are on now. Another EasyServer pastes it and downloads them. Codes from the website go in here too."}</span>
      <a className="btn sm" href={"/api/modpack?srv=" + encodeURIComponent(S().SERVER)} download {...(anyOn ? {} : { "aria-disabled": "true", tabIndex: -1, style: { pointerEvents: "none", opacity: .5 } })}>Download as .zip</a>
      <span className="small muted">{"One .zip with every mod that's turned on, plus a list with checksums. Share it with another server owner, move mods to another server, or give it to players with slow internet so they can copy the mods before joining."}</span>
      {owner && <><button type="button" className="btn sm" onClick={() => mpfile.current.click()}>Import a .zip…</button><input ref={mpfile} type="file" accept=".zip" hidden onChange={importPack} /><span className="small muted">{mpres}</span></>}
    </div>
    </div>
  </Fold>);
}

/* ---------------- a whole mods folder that is a symbolic link: did the owner make it? (1.27.2, owner only) */
function LinkAsk({ ask, onChange }) {
  const [busy, setBusy] = useState(false);
  if (!ask || !ask.length) return null;
  const yes = async x => {
    setBusy(true);
    try { const r = await L.api("/api/mods/folder", { json: { action: "link", which: x.which, target: x.target } }); L.toast(r.note, 6000); }
    catch (e) { L.toast(e.message, 7000); }
    setBusy(false); onChange();
  };
  return <>{ask.map(x => <div className="card" style={{ marginBottom: 16 }} key={x.which}>
    <h2 style={{ margin: 0 }}>{"Did you make this link?"}</h2>
    <p className="small" style={{ margin: "8px 0 0", overflowWrap: "anywhere" }}><span>{"This folder of the server is a link:"}</span>{" "}<span className="mono">{"Resources/" + x.which}</span></p>
    <p className="small" style={{ margin: "4px 0 0", overflowWrap: "anywhere" }}><span>{"It leads to:"}</span>{" "}<span className="mono">{x.target}</span></p>
    <p style={{ margin: "10px 0 0" }}><button type="button" className="btn sm" disabled={busy} onClick={() => yes(x)}>{"Yes, I made it"}</button></p>
    <p className="small muted" style={{ margin: "8px 0 0" }}>{"If you didn't make it, a server plugin may have. Stop the server, delete the link (only the link) and remove server plugins you don't know."}</p>
  </div>)}</>;
}

/* ---------------- files in the mods folder that aren't used as mods (1.27.2) */
const NOT_USED = { shortcut: "a shortcut", link: "a link", folder: "a folder with .zip files in it", archive: "not a .zip file" };
function UnusedFiles({ u, canMove }) {
  if (!u || !u.n) return null;
  return <div className="card" style={{ marginBottom: 16 }}>
    <h2 style={{ margin: 0 }}>{"Some files in the mods folder aren't used"}</h2>
    <ul className="small" style={{ margin: "8px 0", paddingLeft: 20 }}>{u.items.map((x, i) => <li key={i}><b><FileName n={x.name} /></b>{" "}<span className="muted">{NOT_USED[x.kind]}</span></li>)}
      {u.n > u.items.length && <li className="muted">{plural(u.n - u.items.length, "1 more", "{} more")}</li>}</ul>
    <p className="small muted" style={{ margin: 0 }}>{"Only .zip files right in the mods folder are used. Copy the .zip file itself there. Unpack .rar and .7z files first."}</p>
    {canMove && <p className="small muted" style={{ margin: "4px 0 0" }}>{"Is this drive too small for the mods? Use “Where the mods are kept” below."}</p>}
  </div>;
}

/* ---------------- where the mods are kept (1.27.2, Windows, owner only): on another drive when this one is full */
const KEPT = { home: "In the server folder:", own: "On another drive, in a folder that EasyServer made:", link: "In a folder that you linked yourself:" };
function ModsFolder({ f, onChange }) {
  const [job, setJob] = useState(null), [path, setPath] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const running = !!job && !job.finished, pct = job && job.total ? Math.min(100, Math.round(job.done / job.total * 100)) : 0;
  const load = async () => { const r = await L.api("/api/mods/folder"); setJob(r.job); return r.job; };
  useEffect(() => { load().catch(() => {}); }, [f.kind, f.path, f.moving]);
  useEveryVisible(() => { load().then(j => { if (!j || j.finished) onChange(); }, () => {}); }, running ? 1500 : 0);
  const send = async json => {
    setErr(""); setBusy(true);
    try {
      let r;
      try { r = await L.api("/api/mods/folder", { json }); }
      catch (e) {      // a removable drive: asked first
        if (!(e.data && e.data.removable)) throw e;
        if (!(await askFirst({ title: "Use this drive?", text: e.message, ok: "Move the mods there" }))) { setBusy(false); return; }
        r = await L.api("/api/mods/folder", { json: { ...json, sure: true } });
      }
      if (r.note) L.toast(r.note);
      if (r.job) setJob(r.job); else { await load(); onChange(); }
    } catch (e) { setErr(e.message); }
    setBusy(false);
  };
  const fresh = async () => {
    if (await askFirst({ title: "Use a new, empty mods folder?", text: "Only do this when the other drive is gone for good. The mods on it stay there, but this server doesn't use them any more.", ok: "Use an empty folder", danger: true })) send({ action: "fresh" });
  };
  return <div style={{ marginTop: 16 }}>
    <h3 style={{ margin: 0 }}>{"Where the mods are kept"}</h3>
    <p className="small" style={{ margin: "4px 0 0", overflowWrap: "anywhere" }}><span>{KEPT[f.kind]}</span>{" "}<span className="mono">{f.path}</span></p>
    {running ? <div style={{ marginTop: 8 }} aria-live="polite">
      <div className="row small"><span>{job.state === "copy" ? `Copying the mods: ${L.fmtSize(job.done)} of ${L.fmtSize(job.total)}` : job.state === "switch" ? "Switching over to the copy…" : "Deleting the old files…"}</span><span className="spacer" />
        {job.state === "copy" && <button type="button" className="btn sm" disabled={busy} onClick={() => send({ action: "cancel" })}>Cancel</button>}</div>
      <div className="bar" style={{ margin: "6px 0 0" }} role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label="Progress"><i style={{ width: pct + "%" }} /></div>
      <p className="small muted" style={{ margin: "6px 0 0" }}>{"The server can't start until this is done. You can leave this page."}</p>
    </div> : <>
      {job && <p className="small" aria-live="polite" style={{ margin: "6px 0 0", color: job.state === "failed" ? "var(--crit-ink)" : undefined }}>
        {job.error ? <span>{job.error}</span> : job.state === "done" ? <span>{"The mods were moved."}</span> : job.state === "cancelled" ? <span>{"Cancelled. The mods are where they were."}</span> : null}
        {job.left && <>{" "}<span>{"Some old files are still open in a program. They are deleted the next time the dashboard starts."}</span></>}
        {job.state === "done" && job.kept && <>{" "}<span>{"The folder you linked yourself is still there. Delete it yourself when you don't need it:"}</span>{" "}<span className="mono">{job.kept}</span></>}</p>}
      {f.gone ? <p style={{ margin: "10px 0 0" }}><button type="button" className="btn sm" disabled={busy} onClick={fresh}>{"Use a new, empty mods folder"}</button></p>
        : <form className="row" style={{ marginTop: 10, flexWrap: "wrap", gap: 8, alignItems: "flex-end" }} onSubmit={e => { e.preventDefault(); if (path.trim()) send({ action: "move", path }); }}>
          <label className="f" style={{ flex: "1 1 220px", margin: 0 }}><span>{"Folder on another drive"}</span>
            <input type="text" value={path} onChange={e => setPath(e.target.value)} placeholder="D:\BeamMP mods" maxLength={200} autoComplete="off" spellCheck={false} /></label>
          <button type="submit" className="btn" disabled={busy || !path.trim()}>{"Move the mods there"}</button>
          {f.kind !== "home" && <button type="button" className="btn ghost" disabled={busy} onClick={() => send({ action: "back" })}>{"Move them back"}</button>}</form>}
      {!f.gone && <p className="small muted" style={{ margin: "6px 0 0" }}>{"Stop the server first. EasyServer makes its own folder there, copies the mods, checks every copy and then deletes the old files. The server needs that drive from then on."}</p>}
    </>}
    {err && <p className="small" role="alert" style={{ margin: "6px 0 0", color: "var(--crit-ink)" }}>{err}</p>}
  </div>;
}

/* ---------------- the page */
export function Mods({ reload }) {
  const [tick, setTick] = useState(0), [err, setErr] = useState("");
  const [data, setData] = useState(() => cacheGet("/api/mods") && cacheGet("/api/mods/updates") ? { d: cacheGet("/api/mods"), mu: cacheGet("/api/mods/updates") } : null);
  const [sort, setSort] = useState(() => L.store.get("es-modsort", "name"));
  const [scan, setScan] = useState(false), [scanMsg, setScanMsg] = useState(null);
  const [gone, setGone] = useState(() => new Set());   // deleted, waiting for the Undo time to pass
  const [batch, setBatch] = useState(null), [focusBatch, setFocusBatch] = useState(0), [packInfo, setPackInfo] = useState(null);
  const nameRef = useRef(null);
  const again = () => setTick(t => t + 1);
  // a batch of downloads started (from a ready-made pack or a share code): show its progress and move focus there
  const started = (show = true) => { again(); if (show !== false) setFocusBatch(n => n + 1); };
  useEffect(() => {
    let live = true;
    Promise.all([cachedApi("/api/mods"), cachedApi("/api/mods/updates").catch(() => ({ mods: {} }))])
      .then(([d, mu]) => { if (live) { setData({ d, mu }); setErr(""); } }, e => { if (live && e.message !== "Please log in") setErr(e.message); });
    return () => { live = false; };
  }, [reload, tick]);
  // the count next to "Mods" in the menu
  useEffect(() => { if (data && L.bridge.setModUpd) L.bridge.setModUpd(Object.values(data.mu.mods || {}).filter(u => u.update).length); }, [data]);
  if (!data) return <PageWait err={err} retry={async () => again()} />;
  const { d, mu } = data, U = mu.mods || {}, nUpd = Object.values(U).filter(u => u.update).length, ST = d.storage || {}, SETS = (d.sets || []).filter(x => !gone.has("set:" + x.name));
  const roomLeft = ST.free == null ? null : Math.max(0, ST.free - (ST.spare || 0));
  const mods = (sort === "size" ? [...d.mods].sort((a, b) => b.size - a.size) : d.mods).filter(x => !gone.has(x.name));
  const hide = (k, on) => setGone(g => { const n = new Set(g); on ? n.add(k) : n.delete(k); return n; });
  // Delete with Undo: it disappears now and is really deleted a few seconds later.
  const later = (k, msg, path, json) => { hide(k, true); L.undoable(msg, path, json, { onUndo: () => hide(k, false), after: r => { if (r && r.note) L.toast(r.note); again(); } }); };
  const { SESSION } = S();
  const FOLDER = d.folder || {}, canMove = !!FOLDER.can && (SESSION.role === "owner" || !SESSION.role);

  const toggleSetting = (path, on, ms = 8000, refresh = true) => async e => {
    const el = e.target;
    try { const r = await L.api(path, { json: { [on]: el.checked } }); L.toast(r.note, ms); if (refresh) again(); } catch (x) { L.toast(x.message, 6000); el.checked = !el.checked; }
  };
  const act = async (action, name) => {
    if (action.includes("delete")) return later(name, `${name} deleted.`, "/api/mods/action", { action, name });
    try { const r = await L.api("/api/mods/action", { json: { action, name } }); L.toast(r.note || "Done"); again(); } catch (e) { L.toast(e.message); }
  };
  // the map changes for everyone on the server: red, and asked once (B-30)
  const useMap = async map => {
    if (!(await askFirst({ title: `Switch the server to the map ${map}?`, text: "If the server is running, it restarts and everyone has to join again.", ok: "Switch map", danger: true }))) return;
    try { const r = await L.api("/api/config/save", { json: { fields: [{ section: "General", key: "Map", value: map }] } }); L.toast(r.note || `Map set to ${map}.`, 7000, "ok"); }
    catch (e) { L.toast(e.message, 7000, "error"); }
  };
  // one mod's Update in the list: a batch of one, with the same progress panel as the "Mod updates" card
  const update = async name => {
    try { const r = await L.api("/api/mods/update", { json: { name } }); L.toast(r.note, 7000); started(); return true; }
    catch (e) { L.toast(e.message, 9000); return false; }
  };
  // the virus check again: the answer stays as a line in the mod list card (B-32), not only in a toast
  const rescan = async all => {
    if (all && !(await askFirst({ title: "Check every mod again?", text: "Big mod folders can take a few minutes.", ok: "Check all" }))) return;
    setScan(true); setScanMsg({ text: all ? "Checking every mod again…" : "Checking new mods…" });
    try {
      const r = await L.api("/api/mods/rescan", { json: { all } });
      const bad = r.results.filter(x => x.verdict === "blocked" && !x.skipped).length;
      const text = bad ? plural(bad, "1 mod blocked", "{} mods blocked")
        : !r.checked ? plural(r.skipped, "Nothing new to check - the 1 mod was checked before", "Nothing new to check - all {} mods were checked before")
          : r.skipped ? `${plural(r.checked, "1 mod checked, all passed", "{} mods checked, all passed")} ${plural(r.skipped, "(1 already checked)", "({} already checked)")}`
            : plural(r.checked, "1 mod checked, all passed", "{} mods checked, all passed");
      setScanMsg({ text, bad: bad > 0 });
      L.toast(text, 6000, bad ? "error" : "ok");
    } catch (e) { setScanMsg({ text: e.message, bad: true }); L.toast(e.message, 7000, "error"); }
    setScan(false); again();
  };
  const anyOn = d.mods.some(x => x.enabled);
  // "upload, then click save": jump to the name field of "Your mod packs"
  const savePack = () => {
    const el = nameRef.current; if (!el) return;
    revealIn(el);           // "Your mod packs" folds: open it first
    el.closest(".card").scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    el.focus({ preventScroll: true });
  };

  return (<>
    <div className="row"><div><h1>Mods</h1><p className="sub">Drop mod .zip files here, or find mods in the BeamNG repository. Every mod is virus-checked before players can download it.</p></div><span className="spacer" /><button className="btn primary" onClick={() => L.modBrowser()}>Browse mods</button></div>
    {FOLDER.trouble && <div className="card" role="alert" style={{ marginBottom: 16, borderColor: "var(--crit-ink)" }}><h2 style={{ margin: 0 }}>{"The mods can't be used right now"}</h2>
      <p className="small" style={{ margin: "6px 0 0" }}>{FOLDER.trouble}</p></div>}
    <Uploads roomLeft={roomLeft} onDone={again} />
    {anyOn && <div className="row" style={{ marginTop: 8 }}><button type="button" className="linkbtn small mp-jump" onClick={savePack}>{"Save the mods that are on as a mod pack"}</button></div>}
    <div style={{ height: 16 }} />
    <BatchProgress tick={tick} focusReq={focusBatch} onChange={setBatch} onFinished={again} sets={SETS} canAdd={packInfo ? packInfo.can_add : true} autoApply={packInfo ? packInfo.auto_apply : !!d.auto_apply} />
    {/* the mod list comes first, right under the drop zone, with its virus check buttons (B-19, V-19, B-32) */}
    <div className="card" style={{ marginBottom: 16, padding: 0 }}>
      <div style={{ padding: "16px 18px 12px" }}>
        <div className="row" style={{ flexWrap: "wrap", gap: 8 }}><h2 style={{ margin: 0 }}>{"Your mods"}</h2><span className="spacer" />
          {mods.length > 1 && <><label className="small muted" htmlFor="modsort">Sort</label>
            <select id="modsort" style={{ width: "auto" }} value={sort} onChange={e => { setSort(e.target.value); L.store.set("es-modsort", e.target.value); }}><option value="name">By name</option><option value="size">Biggest first</option></select></>}</div>
        <p className="small muted" style={{ margin: "6px 0 0" }}>{`Active checks: ${d.checks.map(x => L.tr(x)).join(" + ")}. ${d.auto_apply ? "The server restarts by itself ~15 s after a change." : "Restart the server after changes."}`}</p>
        {mods.length > 0 && <div className="row" style={{ marginTop: 8, flexWrap: "wrap", gap: 6 }}>
          <button type="button" className="btn sm" disabled={scan} title="Checks only mods that are new or changed since their last check" onClick={() => rescan(false)}>Check new mods</button>
          <button type="button" className="btn sm ghost" disabled={scan} title="Checks every mod again, e.g. after your antivirus got new virus definitions" onClick={() => rescan(true)}>Check all again</button>
          <span className="small muted">{"Checks the mods for viruses again."}</span></div>}
        {scanMsg && <p className="small" aria-live="polite" style={{ margin: "6px 0 0", color: scanMsg.bad ? "var(--crit-ink)" : undefined }}>{scanMsg.text}</p>}
      </div>
      {mods.length ? <div className="card tight" style={{ border: 0, borderTop: "1px solid var(--line)", borderRadius: "0 0 var(--r) var(--r)", boxShadow: "none" }}><table><thead><tr><th>Mod</th><th className="num">Size</th><th></th></tr></thead><tbody>
        {mods.map(x => <ModRow key={x.name} x={x} u={U[x.name]} act={act} useMap={useMap} update={update} warnHidden={gone.has("warn:" + x.name)} />)}
      </tbody></table></div>
        : <div style={{ padding: "0 18px 18px" }}><Empty title="No mods yet" actions={<><button type="button" className="btn primary" onClick={() => L.modBrowser()}>Browse mods</button>
            <button type="button" className="btn" onClick={() => document.getElementById("mod_files")?.click()}>Upload a .zip</button></>}>
            Drag a mod .zip onto this page, pick one from the BeamNG repository, or open a ready-made pack below. Each one is virus-checked before players can download it.</Empty></div>}
    </div>
    <LinkAsk ask={FOLDER.ask} onChange={again} />
    <UnusedFiles u={d.unused} canMove={canMove} />
    <ModUpdates mu={mu} mods={d.mods} busyHere={!!batch && !batch.finished} onStarted={started} onChange={again} />
    <BrokenMods mods={d.mods} hidden={gone} later={later} onChange={again} />
    <ModAdvice version={d} onChange={again} />
    <div className="card" style={{ marginBottom: 16 }}>
      <div className="row"><div><div className="small muted">Players download before they can join</div><div style={{ fontSize: 22, fontWeight: 650 }}>{d.download ? L.fmtSize(d.download) : "Nothing - vanilla"}</div>
        <JoinTime d={d} />
        {d.maps_size > 0 && !d.light && <div className="small muted">{`${L.fmtSize(d.maps_size)} of that is map mods. Light mode (below) sends only the map being played.`}</div>}
        {d.light && d.all_maps_size > d.maps_size && <div className="small" style={{ color: "var(--good-ink)" }}>{`Light mode saves players ${L.fmtSize(d.all_maps_size - d.maps_size)} of map downloads.`}</div>}</div></div>
      {ST.free != null && <div style={{ marginTop: 12 }}>
        <div className="row small"><span>Mods take <b>{L.fmtSize(ST.mods)}</b> on this drive</span><span className="spacer" />
          <span className={ST.low ? "" : "muted"} style={ST.low ? { color: "var(--warn-ink)", fontWeight: 600 } : undefined}>{`${L.fmtSize(ST.free)} free of ${L.fmtSize(ST.total)}`}</span></div>
        <div className="bar" role="img" aria-label={`Disk space: ${L.fmtSize(ST.total - ST.free)} used of ${L.fmtSize(ST.total)}`}><i style={{ width: Math.min(100, Math.round((ST.total - ST.free) / ST.total * 100)) + "%", ...(ST.low ? { background: "var(--warning)" } : {}) }} /></div>
        {ST.low && canMove && <p className="small" style={{ color: "var(--warn-ink)", margin: "6px 0 0" }}>{"This drive is almost full. Delete mods you don't play (sort by size below), or move the mods to another drive here."}</p>}
        {ST.low && !canMove && <p className="small" style={{ color: "var(--warn-ink)", margin: "6px 0 0" }}>This drive is almost full. Turn off or delete mods you don't play (sort by size below), or move the server to a bigger drive. On a Raspberry Pi, a USB 3 stick or SSD is faster and bigger than the SD card.</p>}
      </div>}
      {canMove && <ModsFolder f={FOLDER} onChange={again} />}
      <label className="toggle" style={{ marginTop: 10 }}><input type="checkbox" defaultChecked={!!d.light} key={"l" + !!d.light} onChange={toggleSetting("/api/mods/light", "on")} /><span><b>Light mode: only send the map being played</b><small>Map mods for other maps wait and come back by themselves when you switch to their map (Config, map vote, rotation or events). Mods that aren't maps are always sent. Players join much faster on servers with several map mods</small></span></label>
      <label className="toggle" style={{ marginTop: 10 }}><input type="checkbox" defaultChecked={!!d.desc_modsize} key={"d" + !!d.desc_modsize} onChange={toggleSetting("/api/mods/desc", "enabled", 7000, false)} /><span><b>Show the download size in the server description</b><small>{`Adds "| Mods: ${d.download ? L.fmtSize(d.download) : "0"}" to the end of the description in the BeamMP server list and keeps it up to date. Takes effect after the server restarts`}</small></span></label>
    </div>
    {/* the packs fold closed once there are mods (B-19) */}
    <ReadyPacks tick={tick} busyHere={!!batch && !batch.finished} onStarted={started} onInfo={setPackInfo} startOpen={!d.mods.length} />
    <YourPacks sets={SETS} anyOn={anyOn} nameRef={nameRef} owner={SESSION.role === "owner" || !SESSION.role} later={later} onChange={again} onStarted={started} startOpen={!d.mods.length} />
    <Plugins key={"p" + reload + ":" + tick} />
    {d.quarantine.length > 0 && <div className="card" style={{ marginTop: 16, padding: 0 }}>
      <div style={{ padding: "16px 18px 10px" }}><h2 style={{ margin: 0 }}>{"Blocked mods"}</h2>
        <p className="small muted" style={{ margin: "4px 0 0" }}>{"The virus check stopped these files. Players can't download them."}</p></div>
      <div className="card tight" style={{ border: 0, borderTop: "1px solid var(--line)", borderRadius: "0 0 var(--r) var(--r)", boxShadow: "none" }}><table><tbody>{d.quarantine.map(q => <tr key={q.name}>
      <td><b><FileName n={q.name} /></b><div className="small" style={{ color: "var(--crit-ink)", whiteSpace: "pre-wrap" }}>{q.why}</div></td>
      <td className="num"><button type="button" className="btn sm danger" onClick={() => act("qdelete", q.name)}>Delete</button></td></tr>)}</tbody></table></div></div>}
  </>);
}
