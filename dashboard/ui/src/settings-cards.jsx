// Settings page cards: supporter, phone app, Discord bot, other apps, status page, sleep & wake-up, users, devices,
// backups, DuckDNS and computer load.
import { useEffect, useRef, useState } from "react";
import * as L from "./legacy.js";
import { Blur, Ip } from "./pages.jsx";
import { $, S, val, chk, TIME, Pill, Mono, Toggle, Warn, useLoad, post, SkelCard, Oops } from "./ui.jsx";
import { ask, askText, askChecks, everyVisible, Dialog, DialogButtons } from "./ui.jsx";
import { clock, CardWait } from "./ui.jsx";   // 1.24 weekly report

const NEW_TAB = { target: "_blank", rel: "noopener noreferrer" };
const isOwner = () => { const r = S().SESSION.role; return r === "owner" || !r; };

// A card that couldn't load: its name, then the same "couldn't load" box as everywhere (why, and Try again).
const Failed = ({ title, err, retry }) => <><h2>{title}</h2><Oops inline err={err} retry={retry} /></>;
// A text pointed to "Settings → Access from the internet": show every card, then go there.
const toRemote = () => { dispatchEvent(new Event("es-settings-all")); setTimeout(() => { const el = $("remote-card"); if (el) el.scrollIntoView({ block: "start" }); }, 60); };
const QR = ({ q, px }) => q ? <svg viewBox={`-4 -4 ${q[0] + 8} ${q[0] + 8}`} width={px} height={px} style={{ background: "#fff", borderRadius: 8, display: "block" }} role="img" aria-label="QR code"><path d={q[1]} fill="#000" /></svg> : null;
// A QR code drawn from a path the server sent (only path letters and numbers are allowed through)
export const KeyQR = ({ r, px, label }) => {
  const n = Number(r.qr_size) || 0, qp = /^[MhvzZ0-9 -]*$/.test(r.qr_path || "") ? r.qr_path : "";
  if (!n || !qp) return null;
  return <div style={{ background: "#fff", padding: 12, borderRadius: 8, display: "inline-block", margin: "6px 0" }}><svg width={px} height={px} viewBox={`-4 -4 ${n + 8} ${n + 8}`} shapeRendering="crispEdges" role="img" aria-label={label}><rect x={-4} y={-4} width={n + 8} height={n + 8} fill="#fff" /><path d={qp} fill="#000" /></svg></div>;
};

/* ---------------- supporter */
export function Supporter() {
  const [d, again, v, err] = useLoad("/api/supporter");
  const [busy, setBusy] = useState(false);
  if (err || (d && d.off)) return null;
  if (!d) return <SkelCard lines={2} style={{ marginBottom: 16 }} />;
  const owner = (S().SESSION.role || "owner") === "owner";
  const activate = async () => { setBusy(true); try { const r = await L.api("/api/supporter", { json: { key: val("sup_key").trim() } }); L.toast(r.note, 7000); L.bridge.refreshShell(); L.bridge.show("settings"); } catch (e) { L.toast(e.message, 8000); setBusy(false); } };
  const remove = async () => {
    if (!(await ask({ title: "Remove the supporter licence from this computer?", text: "You can activate it again here or on another computer.", ok: "Remove" }))) return;
    try { const r = await L.api("/api/supporter", { json: { action: "remove" } }); L.toast(r.note, 6000); L.bridge.show("settings"); } catch (e) { L.toast(e.message); }
  };
  const early = async e => { try { await L.api("/api/supporter", { json: { early_access: e.target.checked } }); L.toast("Saved"); } catch (x) { L.toast(x.message); } };
  return (<div className="card" style={{ marginBottom: 16 }} key={v}>{d.active ? <>
    <div className="row"><h2 style={{ margin: 0 }}>Supporter <span className="badge good">Active</span></h2><span className="spacer" />{owner && <button className="btn sm" onClick={remove}>Remove from this computer</button>}</div>
    <p className="small" style={{ margin: "8px 0" }}>{"Thank you for supporting EasyServer! " + (d.plan ? d.plan + " · " : "") + (d.email ? d.email + " · " : "") + (d.expires_at ? "renews/ends " + String(d.expires_at).slice(0, 10) : "no end date")}</p>
    <label className="toggle"><input type="checkbox" defaultChecked={!!d.early_access} disabled={!owner} onChange={early} /><span><b>Experimental versions</b><small>{"Get the newest features first, before they're fully tested" + (d.early ? " - " + d.early + " is ready now" : "")}</small></span></label>
    {d.early && d.early_url && <p className="small"><a href={d.early_url} target="_blank" rel="noopener">{`Download EasyServer ${d.early} (preview)`}</a></p>}
  </> : <>
    <div className="row"><h2 style={{ margin: 0 }}>Support EasyServer</h2><span className="spacer" /><a className="btn sm" href={d.url} target="_blank" rel="noopener">{d.shop_open ? "Become a supporter" : "Coming soon"}</a></div>
    <p className="small muted" style={{ margin: "8px 0" }}>EasyServer is free and stays free - every feature works without paying. Supporters get early access to new versions and a bigger say in what gets built next.</p>
    {d.status && d.status !== "active" && <div className="banner warn"><span className="small">{`Your licence isn't active (${d.status}). Supporter extras are off - everything else keeps working.`}</span></div>}
    {owner && <div className="row"><input type="text" id="sup_key" placeholder="Licence key from your email" maxLength={80} spellCheck={false} autoComplete="off" style={{ flex: 1 }} /><button className="btn primary" disabled={busy} onClick={activate}>Activate</button></div>}
  </>}</div>);
}

/* ---------------- phone app + push notifications */
export function Phone() {
  const [d, again, v, err] = useLoad(["/api/phoneapp", "/api/ntfy"]);
  if (err && !d) return <div className="card" style={{ margin: "0 0 16px" }}><Failed title="Phone app" err={err} retry={again} /></div>;
  if (!d) return <SkelCard style={{ margin: "0 0 16px" }} />;
  const [pa, nt] = d;
  const standalone = matchMedia("(display-mode: standalone)").matches || navigator.standalone;
  const topic = nt.subscribe ? nt.subscribe.split("/").pop() : "";
  const save = async () => { try { await L.api("/api/ntfy", { json: { enabled: chk("nt_on") } }); L.toast("Saved"); again(); } catch (e) { L.toast(e.message); } };
  const test = async () => { try { await L.api("/api/ntfy", { json: { test: true } }); L.toast("Test sent - check your phone"); } catch (e) { L.toast(e.message, 6000); } };
  const fresh = async () => { if (!(await ask({ title: "Make a new topic?", text: "Phones subscribed to the old one stop getting notifications.", ok: "Make a new topic", danger: true }))) return; try { await L.api("/api/ntfy", { json: { new_topic: true } }); again(); } catch (e) { L.toast(e.message); } };
  return (<div className="card" style={{ margin: "0 0 16px" }} key={v}><h2>Phone app</h2>
    <p className="small muted">Manage your servers from your phone like a normal app - with its own icon, full screen, no browser bar.{standalone && <> <b>You're using it as an app right now.</b></>}</p>
    <div className="grid g2" style={{ gap: 12, marginTop: 6 }}>
      <div className="card tight" style={{ padding: "12px 14px" }}><b>Android</b>
        <ol className="small" style={{ margin: "6px 0" }}>
          <li>On the phone, download <b>BeamMP-EasyServer.apk</b> from <a href={pa.apk} {...NEW_TAB}>the latest release</a> and open it (allow "install unknown apps" for your browser when asked).</li>
          <li>{"Open the app and scan this code with the phone's camera - the app connects to this dashboard" + (pa.https ? " and remembers its certificate, so nobody can pretend to be your server" : "") + "."}</li></ol>
        <p className="small muted" style={{ margin: "0 0 6px" }}>Updating the app? Uninstall the old EasyServer app first, then install the new file and scan the code again.</p>
        {pa.https ? <QR q={pa.qr} px={170} /> : <><Warn>Turn on <b>HTTPS</b> (Settings → Access from the internet) first - the app only connects over an encrypted connection.</Warn>
          <button className="btn sm" style={{ marginTop: 6 }} onClick={toRemote}>{"Open Access from the internet"}</button></>}
        {pa.https && <div className="small muted" style={{ marginTop: 6 }}>Address: <span className="mono"><Blur text={pa.url} /></span></div>}
      </div>
      <div className="card tight" style={{ padding: "12px 14px" }}><b>iPhone</b>
        <ol className="small" style={{ margin: "6px 0" }}>
          <li>Open this dashboard in <b>Safari</b> on the iPhone (same address as on this computer).</li>
          <li>Tap the <b>Share</b> button, then <b>Add to Home Screen</b> → Add.</li>
          <li>Open it from the new <b>BeamMP</b> icon - it opens full screen like an app.</li></ol>
        <p className="small muted">Apple only allows apps from the App Store, so on iPhone it's a home-screen app. Android phones can do the same in Chrome (⋮ → Add to Home screen) instead of the .apk.</p>
      </div>
    </div>
    <h3 style={{ margin: "16px 0 4px" }}>Push notifications on the phone</h3>
    <p className="small muted">Get crashes, security alerts, joins and everything else you picked under "Notify me about" as real phone notifications - through the free <b>ntfy</b> app (Android and iPhone), even when the dashboard isn't open.</p>
    {nt.home_links && <p className="small muted">While Hide my IP or the tunnel is on, the dashboard links in alerts use your home network address, so they open only at home.</p>}
    <Toggle id="nt_on" on={nt.enabled} title="Send notifications to my phone">Off by default</Toggle>
    {nt.has_topic && <><div className="row" style={{ alignItems: "flex-start", gap: 14, margin: "8px 0", flexWrap: "wrap" }}><QR q={nt.qr} px={150} />
      <ol className="small" style={{ margin: 0, flex: 1, minWidth: 220 }}><li>Install <b>ntfy</b> from the Play Store / App Store.</li>
        <li>In ntfy tap <b>+</b> (subscribe to topic), paste this topic and subscribe:<br /><span className="mono" style={{ wordBreak: "break-all" }}>{topic}</span> <button className="btn sm" onClick={() => navigator.clipboard && navigator.clipboard.writeText(topic).then(() => L.toast("Copied"))}>Copy</button></li>
        <li>Or on the phone just open: <a href={nt.app_link}>{nt.app_link}</a></li>
        <li>Press <b>Send test</b> below.</li></ol></div>
      <p className="small muted">Keep the topic secret - anyone who knows it can read your notifications. "New topic" makes a new one (subscribe again on the phone).</p></>}
    <div className="row"><button className="btn primary" onClick={save}>Save</button>{nt.has_topic && <><button className="btn" onClick={test}>Send test</button><button className="btn" onClick={fresh}>New topic</button></>}</div>
  </div>);
}

/* ---------------- weekly report to the owner (owner only; 1.24 weekly report) */
// "a", "a and b", "a, b and c" (channel labels as the server sends them)
const wrList = xs => xs.length < 2 ? xs.join("") : xs.slice(0, -1).join(", ") + " and " + xs[xs.length - 1];
// the report is plain text and never translated: shown as text (never as HTML), line breaks kept
const WrBox = ({ title, text }) => <div className="recap" data-notr style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", margin: "6px 0" }}>{title && <b>{title}</b>}<div>{text}</div></div>;

export function WeeklyReport() {
  const [d, again, v, err] = useLoad("/api/weeklyreport");
  const [names, setNames] = useState(null), [busy, setBusy] = useState(false);
  useEffect(() => { if (d) setNames(!!d.names); }, [v]);
  if (!d) return <CardWait err={err} retry={again} style={{ margin: "0 0 16px" }} />;
  const sel = id => Number(val(id));
  const nm = names === null ? !!d.names : names;
  const ch = d.channels || [], last = d.last, hh = h => String(h).padStart(2, "0");
  const save = () => post("/api/weeklyreport", { on: chk("wr_on"), day: sel("wr_day"), hour: sel("wr_hour"), names: chk("wr_names") }, 6000, again);
  const test = async () => { if (busy) return; setBusy(true); try { await post("/api/weeklyreport/test", {}, 10000, again); } finally { setBusy(false); } };
  const sent = !last ? "Not sent yet."
    : last.skipped === "late" ? "This week's report was skipped: the computer was asleep or off at the planned time."
    : last.skipped === "recent" ? "This week's report was skipped: one was sent less than 6 days before."
    : !last.t ? "Not sent yet."
    : (last.where || []).length ? `Last sent ${clock(last.t)} to ${wrList(last.where)}.` : `Last sent ${clock(last.t)}.`;
  return (<div className="card" style={{ margin: "0 0 16px" }} key={v}>
    <div className="row"><h2 style={{ margin: 0 }}>Weekly report</h2><span className="spacer" /><Pill on={d.on}>{d.on ? `On · ${d.days[d.day]} ${hh(d.hour)}:00` : "Off"}</Pill></div>
    <p className="small muted">Once a week, a short summary of your servers goes to the same places as your notifications: how many people played, the busiest time, player reports, crashes, backups and updates.</p>
    <Toggle id="wr_on" on={d.on} title="Send me a weekly report">Off by default</Toggle>
    <div className="row" style={{ gap: 8, margin: "6px 0", flexWrap: "wrap" }}>
      <label className="small" htmlFor="wr_day">{"Day"}</label>
      <select id="wr_day" defaultValue={d.day} style={{ width: "auto" }}>{d.days.map((x, i) => <option key={x} value={i}>{x}</option>)}</select>
      <label className="small" htmlFor="wr_hour">{"Time"}</label>
      <select id="wr_hour" defaultValue={d.hour} style={{ width: "auto" }}>{Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{`${hh(h)}:00`}</option>)}</select></div>
    <p className="small muted" style={{ margin: "0 0 8px" }}>{`This computer's clock says ${clock(d.now)} now.`}{d.container && <>{" "}{"In the Docker version this is the container's clock (UTC unless your panel sets TZ)."}</>}</p>
    <label className="toggle"><input type="checkbox" id="wr_names" defaultChecked={!!d.names} onChange={e => setNames(e.target.checked)} /><span><b>{"Show player names"}</b><small>{"Off: only numbers. On: the 3 players who played most and the names of new players. The report never lists who was reported or banned."}</small></span></label>
    {ch.length > 0 && <><p className="small" style={{ margin: "8px 0 2px" }}>{`Goes to: ${wrList(ch)}.`}</p>
      <p className="small muted" style={{ margin: "0 0 8px" }}>The Notifications page only gets a short note that it was sent, because every team member can read that page.</p></>}
    {!ch.length && <Warn>{"No alert channel is on, so the report is only kept here on this card. Turn on Discord, email, the phone app or Telegram first."}</Warn>}
    {d.shared_discord && <Warn>{"Your Discord alerts use the same channel as your community posts (chat bridge, events, recap or results). Players there will see this report too, including crashes and waiting updates."}</Warn>}
    {nm && d.names_public && <Warn>{"Discord, Telegram and webhook channels can often be read by other people. With names on, they see who played."}</Warn>}
    <div className="row" style={{ gap: 6, margin: "10px 0" }}><button className="btn primary" onClick={save}>Save</button>
      <button className="btn" disabled={busy} onClick={test}>{busy ? "Sending…" : "Send a test now"}</button></div>
    <h3 style={{ margin: "14px 0 4px" }}>{"Preview (the last 7 full days)"}</h3>
    {d.preview && <WrBox title={d.preview.title} text={d.preview.text} />}
    <h3 style={{ margin: "14px 0 4px" }}>{"Last report"}</h3>
    <p className="small" style={{ margin: "0 0 4px" }}>{sent}</p>
    {last && (last.failed || []).length > 0 && <p className="small" style={{ color: "var(--warn-ink)", margin: "0 0 4px", overflowWrap: "anywhere" }}>{`Didn't arrive: ${last.failed.join("; ")}`}</p>}
    {d.on && d.next && <p className="small muted" style={{ margin: "0 0 4px" }}>{`Next report: ${clock(d.next)}`}</p>}
    {last && last.text && <details style={{ marginTop: 6 }}><summary className="small">{"Show the last report"}</summary><WrBox text={last.text} /></details>}
  </div>);
}

/* ---------------- Discord bot */
export function DiscordBot() {
  const [keepOpen, setKeepOpen] = useState(false);
  const [b, again, v, err] = useLoad("/api/discordbot");
  if (err && !b) return <div className="card" style={{ margin: "0 0 16px" }}><Failed title="Discord bot" err={err} retry={again} /></div>;
  if (!b) return <SkelCard style={{ margin: "0 0 16px" }} />;
  const pill = !b.enabled ? <span className="badge">Off</span> : !b.has_token ? <span className="badge warn">No token yet</span> : b.state === "online" ? <span className="badge good">{"Online" + (b.bot_name ? " as " + b.bot_name : "")}</span>
    : b.state === "error" ? <span className="badge bad">Problem</span> : <span className="badge warn">Connecting…</span>;
  const g = b.guilds.find(x => x.id === b.guild);
  const refresh = () => { setKeepOpen(true); again(); };
  const save = async () => {
    const body = { enabled: chk("bot_on"), users: val("bot_users"), status_msg: chk("bot_status"), bridge: chk("bot_bridge") };
    if ($("bot_bserver")) body.bridge_server = val("bot_bserver");
    const t = val("bot_token").trim(); if (t) body.token = t;
    if ($("bot_guild")) body.guild = val("bot_guild");
    try { await L.api("/api/discordbot", { json: body }); L.toast(body.enabled ? "Saved - connecting to Discord…" : "Saved"); setTimeout(refresh, body.enabled ? 4000 : 0); }
    catch (e) { L.toast(e.message, 6000); }
  };
  return (<div className="card" style={{ margin: "0 0 16px" }} key={v}><div className="row"><h2 style={{ margin: 0 }}>Discord bot</h2><span className="spacer" />{pill}</div>
    <p className="small muted">{"Control your servers from Discord with slash commands."}</p>
    <details style={{ margin: "8px 0" }}><summary className="small"><b>{"Which commands?"}</b></summary>
    <p className="small muted">{"Anyone in your Discord can use "}<b>/status</b> (players, map, CPU, memory), <b>/top</b> (who played most), <b>/events</b>, <b>/player</b>, <b>/leaderboard</b>, <b>/results</b> and <b>/join</b>. <b>/start</b>, <b>/stop</b>, <b>/restart</b>, <b>/sleep</b> and <b>/whitelist</b> (add, remove, list, on, off) only work for people with <b>Manage Server</b> in your Discord, or the people you list below. A server has to be started from the dashboard once (to check its settings) before Discord can start it.</p></details>
    {b.error && b.enabled && <div className="issue error"><span className="ic">✕</span><span>{b.error}</span></div>}
    <details style={{ margin: "8px 0" }} open={!(b.has_token && !keepOpen)}><summary className="small"><b>How to set it up (5 minutes)</b></summary><ol className="small">
      <li>Open <a href="https://discord.com/developers/applications" {...NEW_TAB}>discord.com/developers/applications</a> → <b>New Application</b> → give it a name (for example "BeamMP server").</li>
      <li>Open <b>Bot</b> on the left → <b>Reset Token</b> → <b>Copy</b>. On the same page turn <b>Public Bot</b> off, so only you can add it to a Discord server.</li>
      <li>Paste the token below, turn the bot on and press Save.</li>
      <li>When it says <b>Online</b>, click <b>Add the bot to your Discord</b> and pick your Discord server.</li>
      <li>Type <b>/status</b> in any channel. (New commands can take a minute to show up - restart Discord if they don't.)</li></ol></details>
    <Toggle id="bot_on" on={b.enabled} title="Turn on the Discord bot">Off by default. The bot connects out to Discord - no port forwarding needed</Toggle>
    <label className="f" style={{ marginTop: 10 }}><span>Bot token</span><input type="password" id="bot_token" placeholder={b.has_token ? "Saved (encrypted) - paste a new one to replace" : "Paste the bot token"} autoComplete="off" spellCheck={false} /><small>Keep it secret - anyone with the token can control the bot. Stored encrypted.</small></label>
    {b.invite && <p><a className="btn sm" href={b.invite} {...NEW_TAB}>Add the bot to your Discord</a></p>}
    {b.invite && b.events_perm !== "ok" && <p className="small muted" style={{ marginTop: -4 }}>{`The bot needs "Create Events" to show your events in Discord's Events list.`}</p>}
    {b.guilds.length ? <label className="f"><span>Discord server the bot answers in</span><select id="bot_guild" defaultValue={b.guild || ""}><option value="">- pick one -</option>{b.guilds.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}</select><small>Commands only appear and only work there. If someone else adds your bot to another Discord, it ignores them.</small></label>
      : b.enabled && b.state === "online" ? <p className="small muted">The bot isn't in any Discord server yet - use the button above.</p> : null}
    {b.guild && !g && b.guilds.length > 0 && <p className="small" style={{ color: "var(--warn-ink)" }}>The bot is no longer in the Discord server it was set up for - pick another one.</p>}
    <label className="f"><span>Also allow these people to start/stop (optional)</span><textarea id="bot_users" rows={2} spellCheck={false} placeholder="123456789012345678" style={{ minHeight: 60 }} defaultValue={b.users.join("\n")} /><small>Discord user IDs, one per line. In Discord: Settings → Advanced → Developer Mode, then right-click a person → Copy User ID. People with Manage Server can always use the commands.</small></label>
    <h3 style={{ margin: "16px 0 4px" }}>In your Discord channel</h3>
    <p className="small muted">These use the channel of your Discord webhook (Settings → Notifications).{!b.has_webhook && <> <b>Add the webhook first.</b></>}</p>
    <Toggle id="bot_status" on={b.status_msg} title="Live status message">One message that shows every server, its players, CPU and memory and the next events - updated every minute. Pin it in the channel. Works without the bot</Toggle>
    <Toggle id="bot_bridge" on={b.bridge} title="Chat bridge">The game chat shows up in the channel, and messages written there appear in the game as [Discord] name: text. Needs the bot, and MESSAGE CONTENT INTENT turned on (Developer Portal → Bot). Commands, muted players and filtered words are never sent</Toggle>
    {b.servers.length > 1 && <label className="f"><span>Bridge which server</span><select id="bot_bserver" style={{ maxWidth: 260 }} defaultValue={b.bridge_server}>{b.servers.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>}
    <div className="row"><button className="btn primary" onClick={save}>Save</button><button className="btn" onClick={refresh}>Check again</button></div>
  </div>);
}

/* ---------------- Discord role rewards (owner only; 1.23) */
const RW_KINDS = [["champ", "Last championship or tournament winner"], ["season", "Last season's winners"], ["badge", "Everyone with a badge"], ["board", "Top players of a leaderboard"]];
const RW_DO = { give: "give", take: "take back", keep: "keep", skip: "leave alone" };
const rwField = { margin: 0, flex: "1 1 190px", minWidth: 0 };
// why a saved reward isn't working (its state from the last pass); "" while it works
const rwWhy = s => !s || s.state === "ok" ? "" : s.state === "server_gone" ? "This server was deleted. Remove the reward."
  : s.state === "too_many" ? "More than 300 linked players have this. Pick a rarer badge." : s.why || "";
// one reward as the route wants it: only the fields its kind uses
const rwOut = r => {
  const o = { id: r.id || "", kind: r.kind, server: r.server, role: r.role };
  if (r.kind === "badge") o.badge = r.badge;
  if (r.kind === "season") o.cat = r.cat || "any";
  if (r.kind === "board") { o.board = r.board; o.top = Number(r.top) || 0; }
  return o;
};

function RewardsPreview({ pv, canOn, onOn, onClose }) {
  return (<Dialog title="Preview: nothing changes in Discord until you turn it on." onClose={onClose} width="min(760px,100%)">
    <p className="small"><b>{`${pv.give} roles to give, ${pv.take} to take back. About ${pv.minutes} minutes.`}</b></p>
    {pv.rows.length ? <div style={{ overflowX: "auto", margin: "0 0 10px" }}><table className="small"><thead><tr><th>{"Change"}</th><th>{"Reward"}</th><th>{"Role"}</th><th>{"Player"}</th><th>{"Discord"}</th></tr></thead>
      <tbody>{pv.rows.map((x, i) => <tr key={i}><td>{RW_DO[x.do] || x.do}</td><td>{x.reward}</td><td data-notr>{x.role}</td><td data-notr>{x.name}</td><td data-notr>{x.user}</td></tr>)}</tbody></table></div>
      : <p className="small muted">Nothing to change right now.</p>}
    {pv.unlinked.map((u, i) => <p key={"u" + i} className="small muted" style={{ margin: "4px 0" }}>{`${u.n} players earned "${u.reward}" but didn't link their Discord.`}</p>)}
    {pv.problems.map((p, i) => <div key={"p" + i} className="issue warning"><span className="ic">⚠</span><span><b>{p.reward}</b>{": "}{p.why}</span></div>)}
    <DialogButtons><button className="btn" onClick={onClose}>Close</button>{canOn && <button className="btn primary" data-autofocus="" onClick={onOn}>Turn on</button>}</DialogButtons>
  </Dialog>);
}

export function DiscordRewards() {
  const T_ = "Discord role rewards";
  const [d, again, v, err] = useLoad("/api/discordroles");
  const [rows, setRows] = useState([]), [perMin, setPerMin] = useState(10);
  const [pv, setPv] = useState(null), [busy, setBusy] = useState(false);
  const keep = useRef(false);     // "Check again" must not throw away rows the owner is still editing
  useEffect(() => { if (!d) return; if (keep.current) { keep.current = false; return; } setRows(d.rewards.map(r => ({ ...r }))); setPerMin(d.per_min); }, [v]);
  if (err && !d) return <div className="card" style={{ margin: "0 0 16px" }}><Failed title={T_} err={err} retry={again} /></div>;
  if (!d) return <SkelCard style={{ margin: "0 0 16px" }} />;
  const dirty = JSON.stringify(rows.map(rwOut)) !== JSON.stringify(d.rewards.map(rwOut)) || Number(perMin) !== d.per_min;
  const pill = d.bot !== "online" ? <span className="badge warn">Bot is off</span>
    : d.perm === "missing" ? <span className="badge warn">Needs a permission</span>
    : ["error", "other_guild", "full"].includes(d.status) || d.rewards.some(r => r.state !== "ok") ? <span className="badge bad">Problem</span>
    : d.on ? <span className="badge good">On</span> : <span className="badge">Off</span>;
  const run = async f => { if (busy) return; setBusy(true); try { await f(); } finally { setBusy(false); } };
  const send = async body => { try { const r = await L.api("/api/discordroles", { json: body }); if (r.note) L.toast(r.note, 8000); again(); return r; } catch (e) { L.toast(e.message, 8000); return null; } };
  const save = () => {
    const n = Number(perMin);
    if (!Number.isInteger(n) || n < 1 || n > 30) { L.toast("Changes a minute: pick a number from 1 to 30.", 7000, "error"); return Promise.resolve(null); }
    return send({ action: "save", rewards: rows.map(rwOut), per_min: Number(perMin) });
  };
  // Preview (and Turn on) show what is saved: unsaved changes are saved first while role rewards are off
  const preview = on => run(async () => {
    if (dirty && !(await save())) return;
    try { setPv({ ...(await L.api("/api/discordroles/preview")), on }); } catch (e) { L.toast(e.message, 8000); }
  });
  const turnOn = () => run(async () => { const r = await send({ action: "on", seen: pv.hash }); if (r) setPv(null); });
  const off = take => run(async () => {
    if (!(await ask(take ? { title: "Take back the roles the bot gave?", text: "This happens over the next minutes.", ok: "Take back roles", danger: true }
      : { title: "Turn off and keep the roles?", text: "The bot forgets which roles it gave and never takes them back.", ok: "Keep roles", danger: true }))) return;
    await send({ action: "off", take_back: take });
  });
  const check = () => run(() => { keep.current = true; return send({ action: "check" }); });
  const put = (i, patch) => setRows(xs => xs.map((x, k) => k === i ? { ...x, ...patch } : x));
  const add = () => setRows(xs => [...xs, { id: "", kind: "champ", server: (d.servers[0] || {}).id || "main", cat: "any", badge: (d.badges.find(b => b.id === "season_champ") || d.badges[0] || {}).id || "", board: "time", top: 3, role: "" }]);
  const offButtons = (d.on || d.given > 0) && <>
    {d.on && <button className="btn" disabled={busy} onClick={() => off(true)}>Turn off and take back roles</button>}
    <button className="btn" disabled={busy} onClick={() => off(false)}>Turn off and keep roles</button></>;
  const head = <><div className="row"><h2 style={{ margin: 0 }}>{T_}</h2><span className="spacer" />{pill}</div>
    <p className="small muted">Give a role in your Discord to the players who earned it: the last champion, last month's season winners, everyone with a badge, or the top players. The bot also takes the role back when the reason ends.</p>
    <p className="small muted">Only players who linked their Discord get roles: they type /discord in the game, then /link with the code in your Discord. The bot never creates or deletes roles, never gives a role with powerful permissions, and only takes back roles it gave itself.</p></>;
  if (d.bot !== "online") return (<div className="card" style={{ margin: "0 0 16px" }} key={v}>{head}
    <p className="small" style={{ fontWeight: 600 }}>Set up the Discord bot above first. The role list comes from your Discord.</p>
    {(d.on || d.given > 0) && <><p className="small muted">{d.note}</p><div className="row">{offButtons}</div></>}
  </div>);
  const roleIds = new Set(d.roles.map(r => r.id));
  return (<div className="card" style={{ margin: "0 0 16px" }} key={v}>{head}
    <details style={{ margin: "8px 0" }}><summary className="small"><b>{"More about role rewards"}</b></summary>
    <p className="small muted">Privacy: the dashboard keeps a list of which reward role it gave to which Discord account (account numbers and BeamMP names, on this computer only). Nothing is sent anywhere except to your Discord.</p>
    {d.perm !== "ok" && <div className="issue warning"><span className="ic">⚠</span><div><div style={{ fontWeight: 600 }}>The bot can't change roles yet. In Discord:</div>
      <ol className="small" style={{ margin: "6px 0", paddingLeft: 18 }}>
        <li>{"Open Server Settings → Roles."}</li>
        <li>{"Click the bot's role (it has the bot's name) → Permissions → turn on Manage Roles → Save Changes."}</li>
        <li>{"Drag the bot's role above every role you want to give as a reward → Save."}</li>
        <li>{"Press Check again."}</li></ol>
      <div className="row" style={{ gap: 6 }}><button className="btn sm primary" disabled={busy} onClick={check}>Check again</button>
        {d.invite && <a className="btn sm" style={{ textDecoration: "none" }} href={d.invite} {...NEW_TAB}>Add the bot again with Manage Roles</a>}</div></div></div>}
    <p className="small muted">{"Use plain roles made for rewards (a name and a colour). A role that opens a private channel is fine; a role with moderator permissions is refused."}</p>
    <p className="small muted">Reward roles need no permissions. If a role is refused for its permissions, open it in Discord → Permissions and turn every permission off.</p></details>
    {rows.map((r, i) => <div key={i} style={{ border: "1px solid var(--line)", borderRadius: 10, padding: 10, margin: "0 0 10px" }}>
      <div className="row" style={{ alignItems: "flex-start", gap: 8 }}>
        <label className="f" style={rwField}><span>{"What"}</span><select value={r.kind} onChange={e => put(i, { kind: e.target.value })}>{RW_KINDS.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></label>
        {r.kind === "badge" && <label className="f" style={rwField}><span>{"Badge"}</span><select value={r.badge} onChange={e => put(i, { badge: e.target.value })}>{d.badges.map(b => <option key={b.id} value={b.id}>{b.title}</option>)}</select>
          <small>{"Pick badges that are hard to fake, like Trophy winner or Season champion. Lap times and speeds come from the players' own games."}</small></label>}
        {r.kind === "season" && <label className="f" style={rwField}><span>{"Category"}</span><select value={r.cat || "any"} onChange={e => put(i, { cat: e.target.value })}><option value="any">Every category</option>{d.season_cats.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>}
        {r.kind === "board" && <label className="f" style={rwField}><span>{"Leaderboard"}</span><select value={r.board} onChange={e => put(i, { board: e.target.value })}>{d.boards.map(b => <option key={b.id} value={b.id}>{b.name}</option>)}</select>
          <small>{"Leaderboards are counted again every 6 hours."}</small></label>}
        {r.kind === "board" && <label className="f" style={{ margin: 0, flex: "0 1 110px" }}><span>{"Top places"}</span><input type="number" min={1} max={10} value={r.top} onChange={e => put(i, { top: e.target.value })} /></label>}
        {d.servers.length > 1 && <label className="f" style={rwField}><span>{"Server"}</span><select value={r.server} data-notr onChange={e => put(i, { server: e.target.value })}>{!d.servers.some(s => s.id === r.server) && <option value={r.server}>{r.server}</option>}{d.servers.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>}
        <label className="f" style={rwField}><span>{"Role"}</span><select value={r.role} data-notr onChange={e => put(i, { role: e.target.value })}>
          <option value="">{L.tr ? L.tr("- pick a role -") : "- pick a role -"}</option>
          {r.role && !roleIds.has(r.role) && <option value={r.role}>{r.role}</option>}
          {d.roles.map(x => <option key={x.id} value={x.id} disabled={!x.ok && x.id !== r.role}>{x.ok ? x.name : `${x.name} (${L.tr ? L.tr(x.why) : x.why})`}</option>)}</select>
          <small>{"Role names come from your Discord."}</small></label>
        <button className="btn sm" style={{ marginTop: 26 }} onClick={() => setRows(xs => xs.filter((_, k) => k !== i))}>Remove</button>
      </div>
      {rwWhy(d.rewards.find(x => x.id && x.id === r.id)) && <p className="small" style={{ color: "var(--warn-ink)", margin: "6px 0 0" }}>{rwWhy(d.rewards.find(x => x.id === r.id))}</p>}
    </div>)}
    <div className="row" style={{ margin: "0 0 14px" }}><button className="btn sm" disabled={rows.length >= d.max} onClick={add}>Add a reward</button></div>
    <label className="f" style={{ maxWidth: 360 }}><span>{"Changes a minute"}</span><input type="number" min={1} max={30} value={perMin} onChange={e => setPerMin(e.target.value)} aria-invalid={!(Number(perMin) >= 1 && Number(perMin) <= 30) ? "true" : undefined} />
      <small>{"Discord allows only a few role changes at a time. Many changes are spread over several minutes."}</small></label>
    <p className="small">{`Given: ${d.given} roles to ${d.people} people. Waiting: ${d.waiting}.`}{d.note && <> {d.note}</>}</p>
    {d.stuck > 0 && <p className="small" style={{ color: "var(--warn-ink)" }}>{`${d.stuck} roles can't be taken back right now: ${d.stuck_why}`}</p>}
    <div className="row">
      <button className="btn primary" disabled={busy} onClick={() => run(save)}>Save</button>
      <button className="btn" disabled={busy || (d.on && dirty)} onClick={() => preview(false)}>Preview</button>
      {!d.on && <button className="btn" disabled={busy || !rows.length} onClick={() => preview(true)}>Turn on</button>}
      {offButtons}
      {d.perm === "ok" && <button className="btn sm" disabled={busy} onClick={check}>Check again</button>}
    </div>
    <p className="small muted" style={{ marginTop: 10 }}>Moving to another computer: set this up again there. Roles given here stay in Discord.</p>
    {pv && <RewardsPreview pv={pv} canOn={pv.on && !d.on} onOn={turnOn} onClose={() => setPv(null)} />}
  </div>);
}

/* ---------------- Telegram, Slack & other apps */
export function Integrations() {
  const [d, again, v, err] = useLoad("/api/integrations");
  const T_ = "Telegram, Slack & other apps";
  if (err && !d) return <div className="card" style={{ margin: "0 0 16px" }}><Failed title={T_} err={err} retry={again} /></div>;
  if (!d) return <SkelCard style={{ margin: "0 0 16px" }} />;
  const T = d.telegram, W = d.webhook;
  const send = async (body, re = true) => { try { const r = await L.api("/api/integrations", { json: body }); L.toast(r.note, 6000); if (re) again(); } catch (e) { L.toast(e.message, 8000); } };
  const tgSave = () => { const b = { telegram_enabled: chk("tg_on"), telegram_chat: val("tg_chat") }; if (val("tg_token").trim()) b.telegram_token = val("tg_token").trim(); send(b); };
  // Find only suggests the newest chat that wrote to the bot (anyone can): it is saved after the owner says it is theirs
  const tgFind = async () => { try { const r = await L.api("/api/integrations", { json: { telegram_find: true } }); if (r.found && await ask({ title: "Use this chat?", text: r.note, ok: "Use this chat" })) send({ telegram_chat: r.found.id }); } catch (e) { L.toast(e.message, 8000); } };
  const tgRemove = async () => { if (await ask({ title: "Remove the Telegram bot token?", text: "Alerts then stop going to Telegram.", ok: "Remove" })) send({ telegram_token: "" }); };
  const whRemove = async () => { if (await ask({ title: "Remove the webhook?", text: "Alerts then stop going to that app.", ok: "Remove" })) send({ webhook_url: "" }); };
  const whSave = () => { const b = { webhook_enabled: chk("wh_on") }; if (val("wh_url").trim()) b.webhook_url = val("wh_url").trim(); send(b); };
  return (<div className="card" style={{ margin: "0 0 16px" }} key={v}><h2>{T_}</h2>
    <p className="small muted">The same alerts as Discord and email (the switches under Notifications decide which), sent to more places. Security alerts always go to every channel that is set up.</p>
    <div className="grid g2" style={{ gap: 16 }}>
      <div><h3 style={{ margin: "0 0 6px", fontSize: 15 }}>Telegram</h3>
        <ol className="small muted" style={{ margin: "0 0 8px", paddingLeft: 18 }}><li>In Telegram, open <b>@BotFather</b>, send <Mono>/newbot</Mono> and copy the token.</li><li>Paste it below and save.</li><li>Send your new bot a message (or add it to a group), then click <b>Find my chat</b>.</li></ol>
        <label className="f"><span>Bot token</span><input type="password" id="tg_token" autoComplete="off" placeholder={T.has_token ? "Saved (encrypted) - paste a new one to replace" : "123456789:ABC…"} /></label>
        <label className="f"><span>Chat ID</span><div className="row" style={{ gap: 6 }}><input type="text" id="tg_chat" defaultValue={T.chat} placeholder="found automatically" /><button className="btn sm" disabled={!T.has_token} onClick={tgFind}>Find my chat</button></div></label>
        <label className="toggle"><input type="checkbox" id="tg_on" defaultChecked={!!T.enabled} /><span><b>Send alerts to Telegram</b></span></label>
        <div className="row" style={{ gap: 6 }}><button className="btn primary" onClick={tgSave}>Save</button><button className="btn" disabled={!(T.has_token && T.chat)} onClick={() => send({ test: "telegram" }, false)}>Send test</button>
          {T.has_token && <button className="btn" onClick={tgRemove}>Remove</button>}</div></div>
      <div><h3 style={{ margin: "0 0 6px", fontSize: 15 }}>Any app with a webhook</h3>
        <p className="small muted" style={{ margin: "0 0 8px" }}>Slack, Mattermost, Rocket.Chat, Google Chat, Microsoft Teams (Workflows), Home Assistant, n8n, Zapier… Paste the incoming-webhook address the app gives you.</p>
        <label className="f"><span>Webhook address</span><input type="password" id="wh_url" autoComplete="off" placeholder={W.has_url ? `Saved: ${W.host} - paste a new one to replace` : "https://hooks.slack.com/services/…"} /></label>
        <label className="toggle"><input type="checkbox" id="wh_on" defaultChecked={!!W.enabled} /><span><b>Send alerts to the webhook</b></span></label>
        <div className="row" style={{ gap: 6 }}><button className="btn primary" onClick={whSave}>Save</button><button className="btn" disabled={!W.has_url} onClick={() => send({ test: "webhook" }, false)}>Send test</button>
          {W.has_url && <button className="btn" onClick={whRemove}>Remove</button>}</div></div>
    </div>
    <div style={{ borderTop: "1px solid var(--line)", marginTop: 14, paddingTop: 12 }}>
      <label className="toggle"><input type="checkbox" defaultChecked={!!d.event_ads} onChange={e => send({ event_ads: e.target.checked })} /><span><b>Advertise events automatically</b><small>{"Saves right away. "}{`Posts to ${d.discord ? "Discord" : "Discord (once the webhook is set)"}, Telegram and the webhook when you plan a new event and the day before it, and reminds players in the game chat every 30 minutes in the 3 hours before. Events are set up in Config → Events`}</small></span></label></div>
  </div>);
}

/* ---------------- public status page */
export function StatusPage() {
  const [d, again, v, err] = useLoad("/api/statuspage");
  if (err && !d) return <div className="card" style={{ margin: "0 0 16px" }}><Failed title="Public status page" err={err} retry={again} /></div>;
  if (!d) return <SkelCard style={{ margin: "0 0 16px" }} />;
  const P = d.preview;
  const save = async () => {
    if (chk("sp_on") && !d.on && !(await ask({ title: "Turn on the public status page?", text: "Anyone who can reach your dashboard address can see it without logging in.", ok: "Turn on" }))) return;
    post("/api/statuspage", { on: chk("sp_on"), players: chk("sp_players"), map: chk("sp_map"), mods: chk("sp_mods"), address: chk("sp_addr"), credit: chk("sp_credit"), title: val("sp_title"), about: val("sp_about"), discord: val("sp_discord") }, 6000, again);
  };
  return (<div className="card" style={{ margin: "0 0 16px" }} key={v}>
    <div className="row"><h2 style={{ margin: 0 }}>Public status page</h2><span className="spacer" /><Pill on={d.on}>{d.on ? "On" : "Off"}</Pill></div>
    <p className="small muted">A simple page anyone can open without logging in: is the server up, how many players, the map, how to join and how long the first join takes, the coming events, lap times, drift and championship standings, and the uptime of the last 30 days. No settings or admin buttons, and no address unless you turn it on below. Also as JSON for bots and websites (<Mono>/status.json</Mono>).</p>
    <label className="toggle"><input type="checkbox" id="sp_on" defaultChecked={!!d.on} /><span><b>Turn on the status page</b></span></label>
    <Toggle id="sp_players" on={d.players} title="Show the names of online players">Off = only the number</Toggle>
    <Toggle id="sp_map" on={d.map} title="Show a map with where the cars are">Updates every minute. Only dots, unless player names are on too - anyone with the link can see where people drive</Toggle>
    <Toggle id="sp_mods" on={d.mods} title="Show the mods and the download size">So players know what they'll download before they launch the game</Toggle>
    <Toggle id="sp_addr" on={d.address} title="Show the address to join with">{d.relay ? "Your relay's address - your home IP stays hidden" : d.tunnel_all ? "The tunnel's address - your home IP stays hidden" : d.tunnel ? "Servers with a tunnel address show that address. Your other servers show your home IP to anyone with the link - give them a tunnel address or turn on Hide my IP first if that matters to you" : "BeamMP has no join links, so players copy the address into Direct Connect. This shows your home IP to anyone with the link - turn on Hide my IP first if that matters to you"}</Toggle>
    <Toggle id="sp_credit" on={d.credit} title={"\"Hosted with BeamMP EasyServer\" at the bottom"}>A small link, so players who want their own server can find it</Toggle>
    <label className="f"><span>Page title</span><input type="text" id="sp_title" maxLength={80} defaultValue={d.title} placeholder={P.title} /></label>
    <label className="f"><span>About your server (optional)</span><textarea id="sp_about" rows={3} maxLength={500} defaultValue={d.about} placeholder="Friendly drift and racing server. Race night every Friday at 20:00!" /></label>
    <label className="f"><span>Discord invite link (optional)</span><input type="text" id="sp_discord" maxLength={80} defaultValue={d.discord} placeholder="https://discord.gg/abc123" /><small className="muted">Shows a Join our Discord button. Shared links show the title, players and map as a preview.</small></label>
    {d.on && <p className="small">{d.lan_url && <>On your network: <a href={d.lan_url} target="_blank" rel="noopener">{d.lan_url}</a><br /></>}{d.remote ? <>On the internet: <a href={d.url} target="_blank" rel="noopener">{d.url}</a></>
      : <span className="muted">Players outside your network can only open it once internet access to the dashboard is on (Network). Or share the Discord status message instead.</span>}</p>}
    <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>{P.servers.map((x, i) => <span key={i} className="badge">{`${x.name}: ${x.state}` + (x.history.d30 != null ? ` · ${x.history.d30}% (30 d)` : "")}</span>)}</div>
    <div className="row" style={{ marginTop: 10 }}><button className="btn primary" onClick={save}>Save</button></div>
  </div>);
}

/* ---------------- remembered devices */
export function Devices({ tick }) {
  const [d, again, v, err] = useLoad("/api/devices", [tick]);
  if (err && !d) return <div className="card" style={{ marginTop: 16 }}><Failed title="Remembered devices" err={err} retry={again} /></div>;
  if (!d) return <SkelCard style={{ marginTop: 16 }} />;
  const owner = S().SESSION.role === "owner";
  const call = async body => { try { await L.api("/api/devices", { json: body }); L.toast("Forgotten"); again(); } catch (e) { L.toast(e.message); } };
  return (<div className="card" style={{ marginTop: 16 }} key={v}><h2>Remembered devices</h2>
    <p className="small muted">{`Phones and browsers where "Stay logged in" was turned on. They log in by themselves for ${d.days} days after the last visit. Forget a device you lost or don't recognise - changing the password forgets all of them.`}</p>
    {d.devices.length ? <><table><tbody>{d.devices.map(x => <tr key={x.id}>
      <td>{x.name || "Browser"}{x.this && <> <span className="pill good">this device</span></>}{owner && x.user !== "owner" && <> <span className="muted small">{"· " + x.user}</span></>}</td>
      <td className="small muted">{L.ago(x.last)}<br />{x.ip}</td><td className="small muted">{"since " + L.fmtTime(x.created)}</td>
      <td className="num"><button className="btn sm" onClick={() => call({ action: "forget", id: x.id })}>Forget</button></td></tr>)}</tbody></table>
      <div className="row" style={{ marginTop: 10 }}><button className="btn sm danger" onClick={async () => { if (await ask({ title: "Forget every remembered device?", text: "They'll have to log in again.", ok: "Forget all", danger: true })) call({ action: "forget_all" }); }}>Forget all</button></div></>
      : <p className="small muted">None yet.</p>}
  </div>);
}

/* ---------------- users & roles (owner only) */
const RL = { admin: "Admin - everything except accounts, passwords, internet access and plugins", moderator: "Moderator - players: kick, mute, ban, allow-list, chat, start/restart", viewer: "Viewer - can look, can't change anything" };
function UserServers({ u, d, allRoles, rname, onSave, onClose }) {
  const [all, setAll] = useState(u.servers === "all");
  const save = () => {
    const map = {}; document.querySelectorAll("[data-sv]").forEach(s => { if (s.value) map[s.dataset.sv] = s.value; });
    onClose(); onSave(all ? "all" : map);
  };
  return (<Dialog title={`Servers for ${u.name}`} onClose={onClose}>
    <label className="toggle"><input type="checkbox" checked={all} onChange={e => setAll(e.target.checked)} /><span><b>All servers, same role</b><small>{`${rname(u.role)} everywhere - change it in the list`}</small></span></label>
    <div style={{ opacity: all ? .4 : 1 }}>{d.servers.map(s => <div key={s.id} className="row small" style={{ gap: 8, padding: "4px 0" }}><b style={{ minWidth: 140 }}>{s.name}</b>
      <select data-sv={s.id} style={{ width: "auto" }} defaultValue={u.servers === "all" ? "" : (u.servers[s.id] || "")}><option value="">No access</option>{allRoles.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}</select></div>)}</div>
    <p className="small muted">With only some servers, the account can't change dashboard-wide settings.</p>
    <DialogButtons><button className="btn" onClick={onClose}>Cancel</button><button className="btn primary" onClick={save}>Save</button></DialogButtons>
  </Dialog>);
}
export function Users() {
  const [d, again, v, err] = useLoad("/api/users");
  const [srvFor, setSrvFor] = useState(null), [invite, setInvite] = useState(null);
  if (err && !d) return <div className="card" style={{ margin: "0 0 16px" }}><Failed title="Users & roles" err={err} retry={again} /></div>;
  if (!d) return <SkelCard style={{ margin: "0 0 16px" }} />;
  const allRoles = [...d.roles.map(r => ({ id: r, name: r })), ...d.custom_roles.map(r => ({ id: r.id, name: r.name }))];
  const rname = id => (allRoles.find(r => r.id === id) || { name: "deleted role" }).name;
  const RoleSel = props => <select style={{ width: "auto" }} {...props}>{allRoles.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}</select>;
  const many = d.servers.length > 1;
  const svName = sid => (d.servers.find(s => s.id === sid) || { name: sid }).name;
  const svText = u => u.servers === "all" ? (many ? "all servers" : "") : Object.entries(u.servers).map(([sid, r]) => `${svName(sid)}: ${rname(r)}`).join(", ");
  const call = async (body, msg) => { try { const r = await L.api("/api/users", { json: body }); again(); L.toast(r.note || msg || "Saved", 8000); } catch (e) { L.toast(e.message, 6000); } };
  const roleCall = async body => { try { await L.api("/api/roles", { json: body }); again(); L.toast("Saved"); } catch (e) { L.toast(e.message, 7000); } };
  const makeInvite = async () => {
    const srv = $("iv_srv") ? val("iv_srv") : "all", role = val("iv_role");
    try { setInvite(await L.api("/api/teaminvite", { json: { role, servers: srv === "all" ? "all" : { [srv]: role }, remote: S().SESSION.container ? true : chk("iv_remote") } })); } catch (e) { L.toast(e.message, 6000); }
  };
  const discordLogin = async e => { const on = e.target.checked; try { await L.api("/api/discordlogin", { json: { on } }); L.toast(on ? "Discord sign-in is on" : "Discord sign-in is off"); } catch (x) { L.toast(x.message, 7000); again(); } };
  const resetTwoStep = async u => { if (await ask({ title: `Turn off two-step login for ${u.name}?`, text: "They'll be logged out and can set it up again (at home).", ok: "Turn off two-step" })) call({ action: "reset_2fa", name: u.name }); };
  const unlink = async u => { if (await ask({ title: `Unlink Discord from ${u.name}?`, text: "They'll be logged out.", ok: "Unlink" })) call({ action: "discord_unlink", name: u.name }); };
  const newPw = async u => {
    const pw = await askText({ title: `New password for ${u.name}`, label: "New password", type: "password", autocomplete: "new-password", hint: "At least 10 characters.", ok: "Set password", check: x => x.length < 10 ? "Use at least 10 characters." : "" });
    if (pw) call({ action: "password", name: u.name, password: pw });
  };
  const delUser = async u => { if (await ask({ title: `Delete the account ${u.name}?`, text: "They can't log in any more. This can't be undone.", ok: "Delete", danger: true })) call({ action: "delete", name: u.name }); };
  const delRole = async id => { if (await ask({ title: "Delete this role?", text: "This can't be undone.", ok: "Delete", danger: true })) roleCall({ action: "delete", id }); };
  const saveRole = id => { const c = document.querySelector(`[data-crole="${CSS.escape(id)}"]`); roleCall({ action: "save", id, name: c.querySelector('[data-k="name"]').value, perms: [...c.querySelectorAll("[data-perm]:checked")].map(x => x.dataset.perm) }); };
  return (<div className="card" style={{ margin: "0 0 16px" }} key={v}><h2>Users &amp; roles</h2>
    <p className="small muted">Give friends their own login with only the rights they need. You (the owner) log in with the main password and an empty name. Everything they do shows up in Logs → Activity log.</p>
    {d.users.length ? d.users.map(u => <div key={u.name} className="small" style={{ padding: "8px 0", borderTop: "1px solid var(--line)" }}>
      <div className="row" style={{ gap: 8, flexWrap: "wrap" }}><b>{u.name}</b>{u.disabled && <span className="badge warn">disabled</span>}{u.totp && <span className="badge good">two-step on</span>}
        {u.remote && <span className={"badge " + (u.totp ? "good" : "warn")}>{u.totp ? "can log in from the internet" : "internet: needs two-step"}</span>}{u.discord && <span className="badge">{`Discord: ${u.discord}`}</span>}
        {u.servers === "all" ? <RoleSel defaultValue={u.role} onChange={e => call({ action: "role", name: u.name, role: e.target.value })} /> : <span className="muted">{svText(u)}</span>}
        <span className="muted">{(u.last_login ? `last login ${L.ago(u.last_login)}` : "never logged in") + (u.invited_by ? " · invited" : "")}</span><span className="spacer" /></div>
      <div className="row" style={{ gap: 6, flexWrap: "wrap", marginTop: 6 }}>{many && <button className="btn sm" onClick={() => setSrvFor(u)}>Servers…</button>}
        {!S().SESSION.container && <label className="small" style={{ display: "flex", gap: 4, alignItems: "center" }}><input type="checkbox" defaultChecked={!!u.remote} onChange={e => call({ action: "remote", name: u.name, remote: e.target.checked })} /> From the internet</label>}
        {u.totp && !S().SESSION.container && <button className="btn sm" onClick={() => resetTwoStep(u)}>Reset two-step</button>}
        {u.discord && <button className="btn sm" onClick={() => unlink(u)}>Unlink Discord</button>}
        <button className="btn sm" onClick={() => newPw(u)}>New password</button>
        <button className="btn sm" onClick={() => call({ action: "disable", name: u.name })}>{u.disabled ? "Enable" : "Disable"}</button>
        <span className="spacer" /><button className="btn sm danger" onClick={() => delUser(u)}>Delete</button></div></div>)
      : <p className="small muted">No extra accounts yet.</p>}
    {d.discord_login.available && <label className="toggle" style={{ marginTop: 12 }}><input type="checkbox" defaultChecked={!!d.discord_login.on} onChange={discordLogin} /><span><b>Let team members sign in with Discord</b><small>They link their Discord once under My account, then sign in with one click instead of typing a password. Two-step login and the internet rules stay the same. You (the owner) always use your password. It goes through a small EasyServer sign-in service, which stores nothing.</small></span></label>}
    <h3 style={{ marginTop: 16 }}>Invite someone</h3>
    <p className="small muted">{`Easiest: send a link. They pick their own name and password${d.remote_enabled ? " (and set up two-step login if they may log in from the internet)" : ""} - you never handle their password. The link works once and stops working after 1 hour, so send it right away.`}</p>
    <div className="row" style={{ gap: 8, flexWrap: "wrap" }}><label className="small">Role <RoleSel id="iv_role" defaultValue="moderator" /></label>
      {many && <label className="small">Servers <select id="iv_srv" style={{ width: "auto" }}><option value="all">All servers</option>{d.servers.map(s => <option key={s.id} value={s.id}>{`Only ${s.name}`}</option>)}</select></label>}
      {!S().SESSION.container && <label className="small" style={{ display: "flex", gap: 4, alignItems: "center" }}><input type="checkbox" id="iv_remote" disabled={!d.remote_enabled} />{d.remote_enabled ? " May log in from the internet" : " May log in from the internet (turn on Access from the internet first)"}</label>}
      <button className="btn sm primary" onClick={makeInvite}>Make invite link</button></div>
    {S().SESSION.container && <p className="small muted">{"In the Docker version everyone logs in over the internet, so every account needs two-step login. They set it up when they open the invite link. If someone loses their phone, delete the account and invite them again."}</p>}
    {invite && <div className="card tight" style={{ padding: "10px 12px", marginTop: 8 }}><div className="small">{invite.note}</div><textarea readOnly rows={2} className="mono" style={{ marginTop: 6 }} value={invite.link} />
      <div className="row" style={{ marginTop: 6 }}><button className="btn sm primary" onClick={async () => L.toast(await L.copyText(invite.link) ? "Link copied" : "Select the link and press Ctrl+C")}>Copy link</button>
        {invite.internet_link && invite.link !== invite.internet_link && <span className="small muted">Home network link. They need to be on your Wi-Fi to use it.</span>}</div></div>}
    {d.invites.length > 0 && <div className="small" style={{ marginTop: 8 }}>{d.invites.map(x => <div key={x.id} className="row" style={{ gap: 8, padding: "4px 0" }}>Open invite: <b>{rname(x.role)}</b>
      {(x.servers ? " · " + Object.keys(x.servers).map(svName).join(", ") : "") + (x.remote ? " · internet" : "")} <span className="muted">{`until ${L.fmtTime(x.expires)}`}</span><span className="spacer" />
      <button className="btn sm" onClick={async () => { try { await L.api("/api/teaminvite", { json: { action: "revoke", id: x.id } }); again(); } catch (e) { L.toast(e.message); } }}>Revoke</button></div>)}</div>}
    {!S().SESSION.container && <details style={{ marginTop: 12 }}><summary className="small">Or add an account yourself (you set the password)</summary>
      <div className="grid g2" style={{ gap: "0 12px", marginTop: 10 }}>
        <label className="f"><span>Name</span><input id="nu_name" maxLength={24} autoComplete="off" spellCheck={false} placeholder="e.g. dani" /></label>
        <label className="f"><span>Role</span><RoleSel id="nu_role" defaultValue="moderator" /></label>
        <label className="f"><span>Password</span><input id="nu_pw" type="password" autoComplete="new-password" placeholder="at least 10 characters" /></label>
        <div className="small muted" style={{ alignSelf: "center" }}>{Object.entries(RL).map(([k, t]) => <div key={k}>{t}</div>)}</div></div>
      <button className="btn" onClick={() => call({ action: "add", name: val("nu_name").trim(), role: val("nu_role"), password: val("nu_pw") })}>Add account</button></details>}
    <h3 style={{ marginTop: 16 }}>Custom roles</h3>
    <p className="small muted">Make your own role by ticking what it may do, e.g. "Map master": maps &amp; events plus mods, but no banning.</p>
    {d.custom_roles.map(r => <div key={r.id} className="card tight" style={{ padding: "10px 12px", marginTop: 8 }} data-crole={r.id}>
      <div className="row"><input type="text" data-k="name" defaultValue={r.name} maxLength={40} style={{ maxWidth: 220 }} /><span className="spacer" />
        <button className="btn sm" onClick={() => saveRole(r.id)}>Save</button><button className="btn sm danger" onClick={() => delRole(r.id)}>Delete</button></div>
      <div className="row small" style={{ flexWrap: "wrap", gap: 10, marginTop: 6 }}>{d.perm_groups.map(g => <label key={g.id} title={g.about} style={{ display: "flex", gap: 4, alignItems: "center" }}><input type="checkbox" data-perm={g.id} defaultChecked={r.perms.includes(g.id)} /> {g.name}</label>)}</div></div>)}
    <div className="row" style={{ marginTop: 8, gap: 8 }}><input type="text" id="cr_name" maxLength={40} placeholder="New role name" style={{ maxWidth: 220 }} /><button className="btn sm" onClick={() => roleCall({ action: "save", name: val("cr_name"), perms: ["map"] })}>Add role</button></div>
    <p className="small muted">{"Every role can look at everything. Only you can manage accounts, passwords, internet access and server plugins. "}{d.perm_groups.map((g, i) => <span key={g.id}>{i > 0 && " · "}<b>{g.name}</b>{": " + g.about}</span>)}</p>
    {srvFor && <UserServers u={srvFor} d={d} allRoles={allRoles} rname={rname} onClose={() => setSrvFor(null)} onSave={servers => call({ action: "servers", name: srvFor.name, servers })} />}
  </div>);
}

/* ---------------- backups, DuckDNS, computer load */
function LoadGraphs({ upMbit }) {
  const [r, setR] = useState(null);
  useEffect(() => { L.api("/api/resources?n=1440").then(setR, () => {}); }, []);
  if (!r) return <div style={{ margin: "8px 0 12px" }} />;
  const h = r.history || [];
  if (h.length < 3) return <div style={{ margin: "8px 0 12px" }}><p className="small muted">Graphs appear after a few minutes - one point per minute, last 24 hours (kept while the dashboard runs).</p></div>;
  const W = 560, H = 90, t0 = h[0].t, t1 = h[h.length - 1].t || t0 + 1;
  const Chart = ({ title, k, max, fmt, note }) => {
    const pts = h.filter(p => p[k] != null);
    if (!pts.length) return null;
    const top = Math.max(max || 0, ...pts.map(p => p[k])) || 1;
    const xy = p => [((p.t - t0) / Math.max(1, t1 - t0)) * W, H - (p[k] / top) * (H - 6) - 2];
    const line = pts.map(p => xy(p).map(n => n.toFixed(1)).join(",")).join(" ");
    return (<div className="card tight" style={{ padding: "10px 12px" }}><div className="row small"><b>{title}</b><span className="spacer" /><span>{"now " + fmt(pts[pts.length - 1][k])}</span></div>
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" style={{ width: "100%", height: 70, display: "block", marginTop: 4 }} role="img" aria-label={`${title} over the last ${Math.round((t1 - t0) / 3600) || 1} hours`}>
        <line x1={0} y1={H - 1} x2={W} y2={H - 1} stroke="currentColor" strokeOpacity=".15" />
        <polyline points={line} fill="none" stroke="var(--accent)" strokeWidth={2} vectorEffect="non-scaling-stroke" strokeLinejoin="round" /></svg>
      <div className="row small muted"><span>{L.fmtTime(t0)}</span><span className="spacer" /><span>{note || "max " + fmt(top)}</span></div></div>);
  };
  const mb = v => L.fmtSize(v * 1048576);
  const up = k => k >= 1000 ? (k / 1000).toFixed(1) + " Mbit/s" : Math.round(k) + " kbit/s";
  return (<div style={{ margin: "8px 0 12px" }}><div className="grid g2" style={{ gap: 10 }}>
    <Chart title="Processor" k="cpu" max={100} fmt={v => Math.round(v) + "%"} note="0-100%" />
    <Chart title="Free memory" k="mem_free" max={0} fmt={mb} />
    <Chart title="Upload" k="up_kbps" max={upMbit ? upMbit * 1000 : 0} fmt={up} note={upMbit ? `line top = your ${upMbit} Mbit/s` : ""} />
    <Chart title="Players online" k="players" max={1} fmt={v => String(v)} /></div></div>);
}
function BackupCopy({ bk, again }) {
  const [kind, setKind] = useState(bk.copy === "computer" && S().SESSION.container ? "" : bk.copy || "");   // Docker: no other computers
  const [path, setPath] = useState(bk.copy_path || "");
  const [ip, setIp] = useState(bk.copy_ip || (bk.computers[0] || {}).ip || "");
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try { const r = await L.api("/api/backups", { json: { copy: kind, copy_path: path, copy_ip: ip } }); L.toast(r.note); again(); }
    catch (e) { L.toast(e.message, 9000); }
    setBusy(false);
  };
  const last = bk.copy_last;
  return <div style={{ marginTop: 14, paddingTop: 12, borderTop: "1px solid var(--line)" }}>
    <b>{"Keep a copy somewhere else"}</b>
    <p className="small muted" style={{ margin: "4px 0 8px" }}>{`If this computer's disk dies, the backups on it are gone too. After every backup a copy goes to a USB drive or another computer at home, and the last ${bk.keep} are kept there.`}</p>
    <label className="f"><span>{"Copy to"}</span><select value={kind} onChange={e => setKind(e.target.value)}>
      <option value="">{"Nowhere - only this computer"}</option>
      <option value="folder">{"A USB drive or folder"}</option>
      {(bk.computers.length > 0 || kind === "computer") && !S().SESSION.container && <option value="computer">{"Another computer at home"}</option>}</select></label>
    {kind === "folder" && <>
      <label className="f"><span>{"Folder"}</span><input type="text" value={path} onChange={e => setPath(e.target.value)} placeholder={bk.folder.includes("\\") ? "E:\\" : "/media/usb"} spellCheck={false} autoComplete="off" />
        <small>{`A "${bk.copy_dir}" folder is made in it.`}</small></label>
      {bk.drives.length > 0 && <div className="row small" style={{ gap: 6, flexWrap: "wrap", margin: "-4px 0 10px" }}>
        <span className="muted">{"Drives:"}</span>{bk.drives.map(x => <button key={x.path} className="btn sm ghost" onClick={() => setPath(x.path)}>{x.usb ? `${x.path} (USB)` : x.path}</button>)}</div>}</>}
    {kind === "computer" && <label className="f"><span>{"Computer"}</span><select value={ip} onChange={e => setIp(e.target.value)}>
      {bk.computers.map(c => <option key={c.ip} value={c.ip}>{`${c.name} (${c.ip})`}</option>)}</select>
      <small>{"Saved in the easyserver-backups folder of the user it was set up with. Set computers up under Servers → Other computers at home."}</small></label>}
    <button className="btn" disabled={busy} onClick={save}>{"Save"}</button>
    {last && <p className="small" style={{ marginTop: 8, color: last.ok ? "var(--good-ink)" : "var(--warning)" }}>{`${last.ok ? "Last copy" : "The last copy failed"} (${L.fmtTime(last.t)}): ${last.note}`}</p>}
  </div>;
}

/* ---------------- Google Drive copies + rescue */
function GoogleDrive() {
  const [d, setD] = useState(null), [err, setErr] = useState(""), [busy, setBusy] = useState(""), [tick, setTick] = useState(0);
  const load = () => L.api("/api/gdrive?details=1").then(x => { setD(x); setErr(""); }).catch(e => setErr(e.message));
  useEffect(() => { load(); }, [tick]);
  const waiting = d && d.flow && d.flow.state === "waiting";
  useEffect(() => {
    if (!waiting) return;
    return everyVisible(() => L.api("/api/gdrive").then(x => { if (!x.flow || x.flow.state !== "waiting") setTick(n => n + 1); else setD(o => ({ ...o, flow: x.flow })); }).catch(() => {}), 3000);
  }, [waiting]);
  if (!d) return err ? <Oops err={err} retry={load} style={{ marginTop: 16 }} /> : <SkelCard lines={3} style={{ marginTop: 16 }} />;
  const act = async (action, extra, msg) => {
    if (msg && !(await ask(msg))) return;
    setBusy(action);
    try { const r = await L.api("/api/gdrive", { json: { action, ...extra } }); if (r.note) L.toast(r.note, 8000); if (r.flow) setD(o => ({ ...o, flow: r.flow })); else setTick(n => n + 1); }
    catch (e) { L.toast(e.message, 9000); }
    setBusy("");
  };
  const est = d.estimate, dr = d.drive, f = d.flow;
  const tooBig = dr && dr.free != null && est.known && est.total - (d.used_by_us || 0) > dr.free;
  // one dialog with two tick boxes: Cancel always cancels (C-22)
  const restore = async x => {
    const from = x.computer === d.computer ? "" : ` (from the computer ${x.computer})`;
    const r = await askRestore(`Restore the backup from ${L.fmtTime(x.t)}${from} onto this server?`, x.mods);
    if (r) act("restore", { id: x.id, mods: !!r.mods, alerts: !!r.alerts });
  };
  const useText = est.known ? `About ${L.fmtSize(est.total)} of your Google Drive: the last ${est.keep} nightly backups, ${L.fmtSize(est.per_night)} each. Older ones are deleted by themselves.`
    : `It keeps the last ${est.keep} nightly backups there. They're usually small (settings only) - the exact size shows after the first backup.`;
  return (<div className="card" style={{ marginTop: 16 }}>
    <div className="row"><h2 style={{ margin: 0 }}>Google Drive</h2><span className="spacer" /><Pill on={d.connected && d.on}>{d.connected ? (d.on ? "Copying nightly" : "Paused") : "Not connected"}</Pill></div>
    <p className="small muted">{"A copy of every nightly backup in your own Google Drive, so nothing is lost even if this computer breaks or is stolen. On a new computer, connect the same Google account and press Restore - your server is back as it was. EasyServer only sees the files it makes itself, nothing else in your Drive. Keys and passwords are never in a backup."}</p>
    {!d.connected && <p className="small"><b>{"Space it needs: "}</b>{useText}{" A free Google account has 15 GB."}</p>}
    {!d.backups_on && <Warn>{"Nightly backups are off - turn them on above, otherwise nothing new goes to the Drive."}</Warn>}
    {d.connected ? <>
      <p className="small" style={{ margin: "6px 0" }}>{"Connected to "}<b>{d.account || "your Google account"}</b>{` · folder "${d.folder}"`}</p>
      {dr && <div style={{ margin: "8px 0" }}>
        <div className="row small"><span>{`EasyServer's copies use ${L.fmtSize(d.used_by_us || 0)}${est.known ? ` (about ${L.fmtSize(est.total)} once ${est.keep} are kept)` : ""}`}</span><span className="spacer" />
          {dr.limit ? <span className={tooBig ? "" : "muted"} style={tooBig ? { color: "var(--warn-ink)", fontWeight: 600 } : undefined}>{`${L.fmtSize(dr.free)} free of ${L.fmtSize(dr.limit)}`}</span> : <span className="muted">{"Unlimited storage"}</span>}</div>
        {dr.limit ? <div className="bar" role="img" aria-label={`Google Drive: ${L.fmtSize(dr.used)} used of ${L.fmtSize(dr.limit)}`}><i style={{ width: Math.min(100, Math.round(dr.used / dr.limit * 100)) + "%", ...(tooBig ? { background: "var(--warning)" } : {}) }} /></div> : null}
        {tooBig && <Warn>{"Your Drive is almost full - the next copies may not fit. Free up space in Google Drive or turn off Include the mods."}</Warn>}</div>}
      {d.error && <Warn>{d.error}</Warn>}
      <label className="toggle"><input type="checkbox" checked={d.on} disabled={busy === "on"} onChange={e => act("on", { on: e.target.checked })} /><span><b>{"Copy every nightly backup to Google Drive"}</b><small>{`The last ${est.keep} of each server are kept there`}</small></span></label>
      {d.last && <p className="small" style={{ marginTop: 4, color: d.last.ok ? "var(--good-ink)" : "var(--warning)" }}>{`${d.last.ok ? "Last copy" : "The last copy failed"} (${L.fmtTime(d.last.t)}): ${d.last.note}`}</p>}
      <div className="row" style={{ gap: 8 }}><button className="btn" disabled={busy === "now"} onClick={() => act("now")}>{"Copy now"}</button>
        <button className="btn ghost" disabled={busy === "disconnect"} onClick={() => act("disconnect", {}, { title: "Disconnect Google Drive?", text: "No more copies go there. The copies already in your Drive stay - delete the folder there if you don't want them.", ok: "Disconnect" })}>{"Disconnect"}</button></div>
      {d.files.length > 0 && <details style={{ marginTop: 12 }}><summary className="small"><b>{`Backups in your Drive (${d.files.length})`}</b>{" - restore one onto this server"}</summary>
        {d.files.map(x => <div key={x.id} className="row small" style={{ padding: "3px 0" }}><span>{L.fmtTime(x.t) + (x.computer !== d.computer ? ` · from ${x.computer}` : "") + ` · server ${x.server}` + (x.mods ? " · with mods" : "") + " · " + L.fmtSize(x.size)}</span><span className="spacer" />
          <button className="btn sm" disabled={busy === "restore"} onClick={() => restore(x)}>{"Restore"}</button></div>)}</details>}
    </> : f && f.state === "waiting" ? <div className="card tight" style={{ padding: "14px 16px", margin: "8px 0" }}>
      <div className="small">{"1. Open "}<a href={f.url} {...NEW_TAB}><b>{f.url.replace(/^https:\/\//, "")}</b></a>{" on your phone or this computer"}</div>
      <div className="small" style={{ marginTop: 4 }}>{"2. Sign in to Google and type this code:"}</div>
      <div className="mono" style={{ fontSize: 28, fontWeight: 700, letterSpacing: 3, margin: "6px 0", userSelect: "all" }}>{f.code}</div>
      <div className="small">{"3. Press Allow. This page notices by itself."}</div>
      <div className="row small muted" style={{ marginTop: 8 }}><span>{`Waiting… the code works until ${L.fmtTime(f.until)}`}</span><span className="spacer" /><button className="btn sm ghost" onClick={() => act("cancel")}>{"Cancel"}</button></div>
    </div> : <>
      {f && f.state === "failed" && <Warn>{f.note}</Warn>}
      {d.ready ? <button className="btn primary" disabled={busy === "connect"} onClick={() => act("connect")}>{"Connect Google Drive"}</button>
        : <p className="small">{"Google Drive needs a one-time setup in this version: use your own Google app below (free, about 5 minutes)."}</p>}
    </>}
    <details style={{ marginTop: 12 }} open={!d.ready && !d.connected}><summary className="small muted">{d.own_app ? "Using your own Google app" : "Use your own Google app (advanced)"}</summary>
      <ol className="small" style={{ margin: "6px 0 10px" }}>
        <li>{"Open "}<a href="https://console.cloud.google.com/projectcreate" {...NEW_TAB}>{"console.cloud.google.com"}</a>{" and make a new project (any name)."}</li>
        <li>{"APIs & Services → Library: search for "}<b>{"Google Drive API"}</b>{" and press Enable."}</li>
        <li>{"Google Auth Platform → Branding: give the app a name and your email. Audience: pick External, then press "}<b>{"Publish app"}</b>{" - otherwise Google cuts the connection after 7 days."}</li>
        <li>{"Clients → Create client → type "}<b>{"TVs and Limited Input devices"}</b>{". Paste the Client ID and Client secret here."}</li></ol>
      <label className="f"><span>{"Client ID"}</span><input type="text" id="gd_cid" defaultValue={d.own_client_id} placeholder="1234567890-abc….apps.googleusercontent.com" autoComplete="off" spellCheck={false} /></label>
      <label className="f"><span>{"Client secret"}</span><input type="password" id="gd_sec" placeholder={d.own_app ? "Saved (encrypted) - paste a new one to replace" : "GOCSPX-…"} autoComplete="off" /></label>
      <button className="btn" disabled={busy === "own_app"} onClick={() => act("own_app", { client_id: val("gd_cid"), client_secret: val("gd_sec") }, d.connected ? { title: "Switch the Google app?", text: "Switching the Google app disconnects Google Drive - you connect it again after.", ok: "Switch" } : null)}>{"Save"}</button>
    </details>
  </div>);
}

// Restoring a backup: one question with two tick boxes, { mods, alerts } or null (Cancel).
// A backup's alert and email settings only come back when the owner ticks it (the file could be someone else's).
const askRestore = (title, hasMods) => askChecks({ title, ok: "Restore", danger: true,
  text: "Its config, allow-list, bans, moderation, messages and game records go back to how they were then. How things are right now is saved as a backup first.",
  checks: [...(hasMods ? [{ key: "mods", label: "Also put back the mods", hint: "This backup has the mods in it too.", on: true }] : []),
    { key: "alerts", label: "Also put back the alert and email settings", hint: "Off: your current ones stay." }] });

export function Backups() {
  const [d, again, v, err] = useLoad(["/api/backups", "/api/settings", "/api/resources"]);
  const [busy, setBusy] = useState("");
  if (err && !d) return <Oops err={err} retry={again} style={{ marginTop: 16 }} />;
  if (!d) return <div className="grid g2" style={{ marginTop: 16 }}><SkelCard lines={5} /><SkelCard lines={5} /></div>;
  const [bk, st, rs] = d, n = rs.now || {}, owner = isOwner();
  const fmtUp = k => k == null ? "-" : k >= 1000 ? (k / 1000).toFixed(1) + " Mbit/s" : Math.round(k) + " kbit/s";
  const restore = async b => {
    const r = await askRestore(`Restore the backup from ${L.fmtTime(b.t)}?`, !!b.mods);
    if (!r) return;
    const mods = !!r.mods, alerts = !!r.alerts;
    setBusy(b.file); L.toast("Restoring…", 20000);
    try { const r = await L.api("/api/backups/restore", { json: { file: b.file, mods, alerts } }); L.toast(r.note, 9000); again(); } catch (e) { L.toast(e.message, 8000); }
    setBusy("");
  };
  const now = async () => { setBusy("now"); try { const r = await L.api("/api/backups/now", { json: { mods: chk("bk_mods") } }); L.toast(r.note); again(); } catch (e) { L.toast(e.message, 6000); } setBusy(""); };
  const duck = async () => { setBusy("duck"); try { const r = await L.api("/api/duckdns", { json: { domain: val("dk_dom"), token: val("dk_tok") } }); L.toast(r.note, 7000); again(); } catch (e) { L.toast(e.message, 7000); } setBusy(""); };
  return (<div key={v}>
    <div className="grid g2" style={{ marginTop: 16 }}>
      <div className="card"><div className="row"><h2 style={{ margin: 0 }}>Automatic backups</h2><span className="spacer" /><Pill on={bk.on}>{bk.on ? "Nightly " + bk.at : "Off"}</Pill></div>
        <p className="small muted">{`Every night the settings and game records of all servers (config, allow-list, bans, moderation, messages, rotation, events, credits, lap times) are saved. The last ${bk.keep} are kept. ` + (owner ? "Click Restore to put one back - how things are right now is saved first, so you can undo it." : "The owner can restore one.")}</p>
        <Toggle id="bk_on" on={bk.on} title="Back up every night">On by default. Keys and passwords are never in a backup</Toggle>
        <Toggle id="bk_mods" on={bk.mods} title="Include the mods">Can use a lot of disk space</Toggle>
        <label className="f"><span>At</span><input type="time" id="bk_at" defaultValue={bk.at} style={{ maxWidth: 160, ...TIME }} /></label>
        <div className="row"><button className="btn primary" onClick={() => post("/api/backups", { on: chk("bk_on"), mods: chk("bk_mods"), at: val("bk_at") }, undefined, again)}>Save</button><button className="btn" disabled={busy === "now"} onClick={now}>Back up now</button></div>
        {bk.items.length ? <div style={{ marginTop: 10 }}>{bk.items.map(b => <div key={b.file} className="row small" style={{ padding: "3px 0" }}><span>{L.fmtTime(b.t) + (b.mods ? " · with mods" : "") + " · " + L.fmtSize(b.size)}</span><span className="spacer" />
          {owner && <button className="btn sm" disabled={busy === b.file} onClick={() => restore(b)}>Restore</button>}<a href={"/api/backups/download?file=" + encodeURIComponent(b.file) + "&srv=" + encodeURIComponent(S().SERVER)} download>Download</a></div>)}</div>
          : <p className="small muted" style={{ marginTop: 8 }}>No backups of this server yet.</p>}
        {owner && <BackupCopy bk={bk} again={again} />}
      </div>
      {!S().SESSION.container && <div className="card"><div className="row"><h2 style={{ margin: 0 }}>Fixed address (DuckDNS)</h2><span className="spacer" /><span className={"pill " + (st.duckdns_domain ? (st.duck_err ? "warn" : "good") : "")}><span className="dot" />{st.duckdns_domain ? st.duckdns_domain + ".duckdns.org" : "Off"}</span></div>
        <p className="small muted">Most home internet gets a new IP address now and then, and your friends' saved address stops working. With a free DuckDNS name they always use <b>yourname.duckdns.org</b> - the dashboard keeps it pointing at your home.</p>
        {st.duck_err && <Warn>{`Last update failed: ${st.duck_err}`}</Warn>}
        <ol className="small" style={{ margin: "6px 0 10px" }}><li>Sign in at <a href="https://www.duckdns.org" {...NEW_TAB}>duckdns.org</a> (free, with Google, GitHub, Reddit...).</li><li>Type a name under "sub domain" and click <b>add domain</b>.</li><li>Copy the <b>token</b> from the top of the page and paste both below.</li></ol>
        <label className="f"><span>DuckDNS name</span><input type="text" id="dk_dom" defaultValue={st.duckdns_domain || ""} placeholder="myserver" autoComplete="off" spellCheck={false} /><small>Just the name - .duckdns.org is added. Empty + Save turns it off</small></label>
        <label className="f"><span>Token</span><input type="password" id="dk_tok" placeholder={st.has_duck ? "Saved (encrypted) - paste a new one to replace" : "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"} autoComplete="off" /></label>
        <button className="btn primary" disabled={busy === "duck"} onClick={duck}>Save</button>
        {st.duckdns_domain && <p className="small" style={{ marginTop: 8 }}>Friends join at <span className="mono">{`${st.duckdns_domain}.duckdns.org:${st.port_main || 30814}`}</span> (the game port still has to be forwarded on your router).</p>}
      </div>}
    </div>
    {owner && <GoogleDrive />}
    <div className="card" style={{ marginTop: 16 }}><h2>Computer load</h2>
      <p className="small muted">You get a warning when this computer runs out of memory, the processor is maxed out for 5 minutes, or the server uses almost all of your upload - with a suggested player limit.</p>
      <div className="grid g3" style={{ gap: 10, margin: "8px 0" }}>
        <div className="card tight stat" style={{ padding: "10px 14px" }}><div className="label">Processor</div><div className="value">{n.cpu == null ? "-" : Math.round(n.cpu) + "%"}</div><div className="note">{`${rs.cpus} cores`}</div></div>
        <div className="card tight stat" style={{ padding: "10px 14px" }}><div className="label">Free memory</div><div className="value">{n.mem_free == null ? "-" : L.fmtSize(n.mem_free * 1048576)}</div><div className="note">{"of " + (n.mem_total == null ? "?" : L.fmtSize(n.mem_total * 1048576))}</div></div>
        <div className="card tight stat" style={{ padding: "10px 14px" }}><div className="label">Upload used</div><div className="value">{fmtUp(n.up_kbps)}</div><div className="note">{rs.upload_mbit ? `of ${rs.upload_mbit} Mbit/s` : "set your speed below"}</div></div>
      </div>
      <LoadGraphs upMbit={rs.upload_mbit} />
      <label className="f"><span>Your upload speed (Mbit/s)</span><div className="row"><input type="number" id="up_mbit" min={0} max={10000} step={0.1} defaultValue={rs.upload_mbit || ""} placeholder="e.g. 20" style={{ maxWidth: 160 }} />
        <button className="btn" onClick={() => post("/api/resources", { upload_mbit: val("up_mbit") }, undefined, again)}>Save</button></div>
        <small>Run a speed test (for example speedtest.net) on this computer and enter the <b>upload</b> number. Without it you only get memory and processor warnings.</small></label>
    </div>
  </div>);
}
