// Config page. The forms keep their values in the inputs themselves (uncontrolled); Save reads them by id (see ui.jsx).
import { useEffect, useRef, useState } from "react";
import * as L from "./legacy.js";
import { $, S, val, chk, lines, commas, TIME, days, clock, Mono, Toggle, Warn, everyText, warnText, useLoad, post, CardWait, PageWait, Fold, ask, plural } from "./ui.jsx";
import { canModerate } from "./players.jsx";
import { ServerStyles } from "./serverstyles.jsx";

/* ---------------- problems found in the config. The line number only means something in the text file view (B-4). */
const Issue = ({ i, showLine }) => <div className={"issue " + i.level}><span className="ic">{i.level === "error" ? "!" : i.level === "warning" ? "⚠" : "i"}</span><span>{i.message}</span>{showLine && i.line ? <span className="ln">{`line ${i.line}`}</span> : null}</div>;
const Issues = ({ list, showLine }) => list.length ? list.map((i, k) => <Issue key={k} i={i} showLine={showLine} />)
  : <div className="issue info"><span className="ic">✓</span><span>No problems found.</span></div>;

/* ---------------- 1.26: the cards fold closed (Fold in ui.jsx), in groups, each with the same Save button */
const GROUP = { margin: "30px 0 0", fontSize: 13, fontWeight: 650, color: "var(--muted)", letterSpacing: ".02em" };
const FOLD = { marginTop: 12 };
const Group = ({ title }) => <h2 style={GROUP}>{title}</h2>;   // the cards under it are h3 (Fold level 3)
// a card's place while it loads: a folded card is small, so only its title bar shimmers
const Wait = ({ err, retry }) => <CardWait err={err} retry={retry} lines={0} style={FOLD} />;
const SaveRow = ({ onClick, children }) => <div className="row" style={{ marginTop: 14, gap: 8, flexWrap: "wrap" }}><button type="button" className="btn primary" onClick={onClick}>Save</button>{children}</div>;
// "How it works": the long help of a card, folded away under one line (B-13)
const More = ({ children }) => <details style={{ marginTop: 12 }}><summary className="small">{"How it works"}</summary><div style={{ marginTop: 6 }}>{children}</div></details>;

/* ---------------- the form: basics, options, AuthKey, advanced */
function Field({ f, maps }) {
  const id = "f_" + f.section + "_" + f.key;
  if (f.type === "bool") return <Toggle id={id} on={f.value} title={f.label}>{f.help}</Toggle>;
  if (f.type === "map") {
    const cur = f.value;
    return <label className="f"><span>{f.label}</span><select id={id} defaultValue={cur}>
      <optgroup label="Built-in maps">{maps.builtin.map(x => <option key={x}>{x}</option>)}</optgroup>
      {maps.mods.length > 0 && <optgroup label="Map mods">{maps.mods.map(x => <option key={x}>{x}</option>)}</optgroup>}
      {cur && !maps.builtin.includes(cur) && !maps.mods.includes(cur) && <optgroup label="Current"><option>{cur}</option></optgroup>}
    </select><small>{f.help}</small></label>;
  }
  const t = f.type === "int" ? { type: "number", min: f.min ?? "", max: f.max ?? "" } : { type: "text", maxLength: f.max ?? 500 };
  // Docker: the game port belongs to the hosting panel (SERVER_PORT); the dashboard refuses another one
  if (f.key === "Port" && S().SESSION.container) return <label className="f"><span>{f.label}</span><input {...t} id={id} defaultValue={f.value ?? ""} readOnly /><small>{"Set by your hosting panel."}</small></label>;
  return <label className="f"><span>{f.label}</span><input {...t} id={id} defaultValue={f.value ?? ""} /><small>{f.help}</small></label>;
}

/* ---------------- who can join (allow-list) */
function WhoCanJoin() {
  const [al, again, v, alErr] = useLoad("/api/allowlist");
  if (!al) return <Wait err={alErr} retry={again} />;
  const denied = al.denied.filter(x => !al.names.some(n => n.toLowerCase() === x.name.toLowerCase()));
  const allow = (e, name) => {
    e.preventDefault();
    const ta = $("al_names"), have = ta.value.split("\n").map(x => x.trim().toLowerCase());
    if (!have.includes(name.toLowerCase())) ta.value = (ta.value.trim() ? ta.value.trim() + "\n" : "") + name;
    L.toast(`${name} added. Press Save to keep it.`);
  };
  const save = async () => {
    const on = chk("al_on"), names = lines("al_names");
    if (on && !names.length) return L.toast("Add at least one player name first");
    // affects everyone who wants to join: red, and asked once (pattern 6)
    if (on && !al.enabled && !(await ask({ title: "Make the server invite-only?", ok: "Make invite-only", danger: true,
      text: plural(names.length, "• Only this player can join:", "• Only these {} players can join:") + "\n" + names.slice(0, 8).join(", ") + (names.length > 8 ? ", …" : "")
        + "\n\n• Everyone else and all guests get an \"invite-only\" message\n• Players already online stay connected" }))) return;
    if (!on && al.enabled && !(await ask({ title: "Turn the allow-list off?", text: "Anyone will be able to join again.", ok: "Turn it off", danger: true }))) return;
    post("/api/allowlist", { enabled: on, names }, undefined, again);
  };
  return (<Fold level={3} id="config-allowlist" title="Who can join" on={al.enabled} pill={al.enabled ? "Invite-only" : "Anyone can join"} style={FOLD} key={v}>
    <p className="small muted">BeamMP has no join password, so this works as an allow-list: when it's on, only the BeamMP usernames below can join and everyone else gets a friendly "invite-only" message. Guests (players without an account) are refused while it's on. Changes work immediately - no restart.</p>
    {!al.plugin && <Warn>The EasyServerStats plugin is missing, so the list can't be enforced. Run the installer's Update once.</Warn>}
    <Toggle id="al_on" on={al.enabled} title="Only let in players on the list">Players already online are not kicked</Toggle>
    <label className="f"><span>Allowed players (one BeamMP username per line, not case-sensitive)</span><textarea id="al_names" rows={6} spellCheck={false} placeholder={"Bazsi\nDani\nZoli"} style={{ minHeight: 120 }} defaultValue={al.names.join("\n")} /><small>{`${al.names.length} on the list`}</small></label>
    {denied.length > 0 && <><p className="small" style={{ margin: "14px 0 6px" }}><b>Recently refused</b> <span className="muted">(last 7 days)</span></p>
      <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>{denied.map(x => <span key={x.name} className="badge">{x.name + (x.guest ? " · guest" : "") + " · " + L.ago(x.t)}{!x.guest && <> <a href="#" onClick={e => allow(e, x.name)}>+ allow</a></>}</span>)}</div></>}
    <SaveRow onClick={save} />
  </Fold>);
}

/* ---------------- how the server looks in BeamMP's server list */
// BeamMP's formatting codes: ^0-^f colours, ^l bold, ^m strike, ^n underline, ^o italic, ^r reset
export const BMP_COLORS = { 0: "#000000", 1: "#0000aa", 2: "#00aa00", 3: "#00aaaa", 4: "#aa0000", 5: "#aa00aa", 6: "#ffaa00", 7: "#aaaaaa",
  8: "#555555", 9: "#5555ff", a: "#55ff55", b: "#55ffff", c: "#ff5555", d: "#ff55ff", e: "#ffff55", f: "#ffffff" };
function bmpText(text) {
  const out = []; let st = {}, buf = "", k = 0;
  const flush = () => { if (buf) out.push(<span key={k++} style={{ ...st }}>{buf}</span>); buf = ""; };
  for (let i = 0; i < text.length; i++) {
    const c = text[i], n = (text[i + 1] || "").toLowerCase();
    if (c === "^" && n && (BMP_COLORS[n] || "lmnor".includes(n))) {
      flush();
      if (BMP_COLORS[n]) st = { ...st, color: BMP_COLORS[n] };
      else if (n === "l") st = { ...st, fontWeight: 700 };
      else if (n === "m") st = { ...st, textDecoration: "line-through" };
      else if (n === "n") st = { ...st, textDecoration: "underline" };
      else if (n === "o") st = { ...st, fontStyle: "italic" };
      else st = {};
      i++; continue;
    }
    buf += c;
  }
  flush();
  return out;
}
const plainName = s => s.replace(/\^[0-9a-flmnor]/gi, "");
function listTips({ name, desc, tags, priv }) {
  const tips = [], plain = plainName(name).trim(), letters = plain.replace(/[^A-Za-z]/g, "");
  if (priv) tips.push(["warn", "It's a private server, so it isn't in the list at all. Friends join with Direct Connect."]);
  if (!plain || /^(beammp server|test server|my server|server)$/i.test(plain)) tips.push(["warn", "Give it a name players remember - what you do there, like \"Friday Drift Club\"."]);
  if (plain.length > 50) tips.push(["", "Long names get cut off in the list. Put the important words first."]);
  if (letters.length > 8 && letters === letters.toUpperCase()) tips.push(["", "A name in capitals is hard to read - most servers that stand out use normal letters and one colour."]);
  const codes = (name.match(/\^[0-9a-f]/gi) || []).length;
  if (plain && !codes) tips.push(["", "Add a colour: ^6 makes what follows orange, ^l bold, ^r goes back to normal. For example: ^6^lFriday^r Drift Club"]);
  if (codes > 5) tips.push(["", "Lots of colours are hard to read in the list. One or two stand out more."]);
  if (!plainName(desc).trim()) tips.push(["warn", "Add a description: what players can do there (drift, races, roleplay), the rules in a few words, and your Discord."]);
  if (!tags.trim()) tips.push(["", "Add tags (Freeroam, Drift, Racing, Roleplay …) - players filter the list by them."]);
  return tips;
}
function ListPreview({ d }) {
  const get = k => { const el = $("f_General_" + k); return el ? (el.type === "checkbox" ? el.checked : el.value) : (d.fields.find(f => f.key === k) || {}).value; };
  const read = () => ({ name: String(get("Name") || ""), desc: String(get("Description") || ""), tags: String(get("Tags") || ""),
    map: String(get("Map") || ""), max: get("MaxPlayers"), priv: !!get("Private") });
  const [p, setP] = useState(read);
  useEffect(() => {
    const on = () => setP(read());
    document.addEventListener("input", on); document.addEventListener("change", on);
    const t = setTimeout(on, 0);
    return () => { document.removeEventListener("input", on); document.removeEventListener("change", on); clearTimeout(t); };
  }, []);
  const map = p.map.replace(/^\/?levels\//, "").replace(/\/info\.json$/, "").replace(/\/$/, "");
  const tips = listTips(p);
  return (<div className="card" style={{ marginTop: 16 }}>
    <h2>How it looks in the server list</h2>
    <div className="bmp-list">
      <div className="bmp-row"><span className="bmp-name">{bmpText(p.name || "(no name)")}</span><span className="bmp-cell">{map || "?"}</span><span className="bmp-cell">{`0/${p.max || "?"}`}</span></div>
      <div className="bmp-desc">{p.desc ? bmpText(p.desc) : <span style={{ opacity: .5 }}>No description</span>}</div>
      {p.tags.trim() && <div className="bmp-tags">{p.tags.split(",").map(t => t.trim()).filter(Boolean).slice(0, 8).map(t => <span key={t}>{t}</span>)}</div>}
    </div>
    <p className="small muted" style={{ margin: "8px 0 0" }}>{"A close look-alike - the game's own list may differ a little. Updates as you type; press Save to use it."}</p>
    {tips.length > 0 && <ul className="small" style={{ margin: "10px 0 0", paddingLeft: 18 }}>{tips.map(([k, t]) => <li key={t} style={k === "warn" ? { color: "var(--warn-ink)" } : undefined}>{t}</li>)}</ul>}
  </div>);
}

/* ---------------- Discord members only */
function DiscordOnly() {
  const [g, again, v, gErr] = useLoad("/api/discordgate");
  if (!g) return <Wait err={gErr} retry={again} />;
  const save = async () => {
    const on = chk("dg_on");
    if (on && !g.on && !(await ask({ title: "Only let in members of your Discord?", ok: "Turn it on", danger: true,
      text: "• Everyone else gets a code to type in your Discord (/link CODE), then joins again\n• Players on the allow-list above and your admins always get in\n• Players already online stay connected" }))) return;
    post("/api/discordgate", { on, role: val("dg_role") }, undefined, again);
  };
  const unlink = async name => {
    if (!(await ask({ title: `Unlink ${name}?`, text: g.on ? "They get a new code the next time they try to join." : "They need a new code to link again.", ok: "Unlink" }))) return;
    post("/api/discordgate/unlink", { name }, undefined, again);
  };
  const ok = g.links.filter(x => x.allowed).length;
  return (<Fold level={3} id="config-discordonly" title="Discord members only" on={g.on} style={FOLD} key={v}>
    <p className="small muted">Only players who are in your Discord can join - optionally only with a role (Members, Verified …). A new player gets a short code in the game and types <Mono>/link CODE</Mono> in your Discord once. Only they can see the code, so nobody can link someone else's name. Leaving the Discord or losing the role locks them out again (checked every 15 minutes).</p>
    {!g.plugin && <Warn>The EasyServerStats plugin is missing, so this can't be enforced. Run the installer's Update once.</Warn>}
    {!g.bot_setup ? <Warn>Set up the Discord bot first (Settings → Discord bot) - players link their name with it.</Warn>
      : !g.bot && <Warn>The Discord bot isn't connected right now, so new players can't link. Check Settings → Discord bot.</Warn>}
    <Toggle id="dg_on" on={g.on} title="Only let in members of my Discord">Players on the allow-list and your admins always get in</Toggle>
    <label className="f"><span>Role they need</span><select id="dg_role" defaultValue={g.role}>
      <option value="">Any member of the Discord</option>
      {g.roles.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
      {g.role && !g.roles.some(r => r.id === g.role) && <option value={g.role}>{"(a role that's gone)"}</option>}
    </select><small>{g.roles.length ? "The roles of your Discord server." : "The roles show up once the bot is connected."}</small></label>
    {!g.invite && <p className="small muted">{"Tip: add your Discord invite link under Settings → Public status page - refused players see it in the game."}</p>}
    {g.links.length > 0 && <details style={{ marginTop: 10 }}><summary className="small"><b>{`Linked players (${ok} can join${g.links.length > ok ? `, ${g.links.length - ok} can't` : ""})`}</b></summary>
      {g.links.map(x => <div key={x.name} className="row small" style={{ padding: "6px 0", borderTop: "1px solid var(--line)", gap: 8 }}>
        <div style={{ flex: 1, minWidth: 0 }}><b>{x.name}</b> <span className="muted">{`Discord: ${x.user} · ${L.ago(x.t)}`}</span></div>
        {!x.allowed && <span className="badge warn">{x.member ? "no role" : "left the Discord"}</span>}
        <button className="btn sm" onClick={() => unlink(x.name)}>Unlink</button></div>)}</details>}
    <SaveRow onClick={save} />
  </Fold>);
}

/* ---------------- reserved places: extra places above Max players for the owner's people (never kicks anyone) */
// Viewers can't read the list (it holds players' names), so the card isn't drawn for them at all.
const ReservedPlaces = () => canModerate() ? <ReservedCard /> : null;
function ReservedCard() {
  const [d, again, v, dErr] = useLoad("/api/reserved");
  const [n, setN] = useState(null);
  useEffect(() => { setN(null); }, [v]);
  if (!d) return <Wait err={dErr} retry={again} />;
  const c = d.counts, max = d.max, places = n ?? d.places;
  // how many people the new settings reach: the saved count when the groups didn't change, else a close estimate
  const people = () => {
    const admins = chk("rp_admins"), team = chk("rp_team"), role = val("rp_role"), friends = lines("rp_friends");
    if (admins === d.admins && team === d.team && role === d.role && friends.join("\n") === d.friends.join("\n")) return c.total;
    const names = new Set(friends.map(x => x.toLowerCase()));
    if (team) d.team_names.forEach(x => names.add(x.toLowerCase()));
    return names.size + (admins ? c.admins : 0) + (role && role === d.role ? c.discord : 0);
  };
  const save = async () => {
    const on = chk("rp_on"), p = Number(val("rp_places"));
    if (on && !d.on && !(await ask({ title: plural(p, "Keep 1 extra place for your people?", "Keep {} extra places for your people?"), ok: "Turn it on",
      text: `• When the server is full, only the ${people()} people on your reserved list can still join\n• While they're on, the server list shows more players than Max players (for example ${max + 1}/${max})\n• Nobody already playing is kicked` }))) return;
    if (!on && d.on && !(await ask({ title: "Turn reserved places off?", text: "Players already on a reserved place stay connected.", ok: "Turn it off" }))) return;
    post("/api/reserved", { on, places: p, admins: chk("rp_admins"), team: chk("rp_team"), friends: lines("rp_friends"), role: val("rp_role") }, 6000, again);
  };
  const linkNote = <p className="small muted" style={{ margin: "2px 0 10px" }}>{"Only players who linked their BeamMP name in your Discord count here. They get a link code from Discord members only, by typing /event link in the game when event sign-up uses Discord, or by typing /discord in the game when the Discord bot is set up (role rewards)."}</p>;
  return (<Fold level={3} id="config-reserved" title="Reserved places" on={d.on} pill={d.on ? (d.places === 1 ? "On · 1 place" : `On · ${d.places} places`) : "Off"} style={FOLD} key={v}>
    <p className="small muted">{"Keep a few extra places for you, your admins and chosen friends. When the server is full, they can still join and everyone else sees that it's full. Nobody who is already playing is ever kicked. Works right away, no restart."}</p>
    {!d.plugin && <Warn>{"The EasyServerStats plugin is missing, so this can't work. Run the installer's Update once."}</Warn>}
    {d.on && d.no_limit && <Warn>{"Reserved places do nothing right now: this BeamMP-Server doesn't tell the plugin its player limit. Update it on the Updates page."}</Warn>}
    {d.on && d.bypass_miss && <Warn>{`A reserved player was let past the limit but didn't get in (${L.ago(d.bypass_miss.t)}). Your BeamMP-Server may be too old for reserved places - update it on the Updates page.`}</Warn>}
    {d.container && <Warn>{`Your hosting plan may limit how many players you may have. Reserved places can go over Max players by up to ${places} - check your host's rules first.`}</Warn>}
    <Toggle id="rp_on" on={d.on} title="Keep places for my people">{"Only matters when the server is full - otherwise everyone joins as usual"}</Toggle>
    <label className="f" style={{ maxWidth: 420 }}><span>Extra places</span><select id="rp_places" defaultValue={d.places} onChange={e => setN(Number(e.target.value))}>
      {[1, 2, 3, 4, 5].map(k => <option key={k} value={k}>{k}</option>)}</select>
      <small>{`On top of Max players (${max}). While they're used, the server list shows more players than the maximum, for example ${max + 1}/${max}.`}</small></label>
    <Toggle id="rp_admins" on={d.admins} title="In-game admins">{`The admins under Config → Moderation & anti-bot (${c.admins})`}</Toggle>
    <Toggle id="rp_team" on={d.team} title="Dashboard team">{`Admins and moderators of this server who linked their Discord and their BeamMP name (${c.team})`}</Toggle>
    <label className="f"><span>Friends (one BeamMP username per line, not case-sensitive)</span><textarea id="rp_friends" rows={5} spellCheck={false} placeholder={"Bazsi\nDani"} style={{ minHeight: 100 }} defaultValue={d.friends.join("\n")} /><small>{`${c.friends} on the list`}</small></label>
    <label className="f" style={{ maxWidth: 420 }}><span>Discord role (optional)</span><select id="rp_role" defaultValue={d.role}>
      <option value="">Nobody from Discord</option>
      {d.roles.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
      {d.role && !d.roles.some(r => r.id === d.role) && <option value={d.role}>{"(a role that's gone)"}</option>}
    </select><small>{d.roles.length ? "Players who linked their BeamMP name in your Discord and have this role." : "The roles show up once the bot is connected."}</small></label>
    {!d.bot_setup && <Warn>{"Set up the Discord bot first (Settings → Discord bot) to use a role."}</Warn>}
    <p className="small muted" style={{ margin: "4px 0 0" }}>{plural(c.total, "1 person can use a reserved place.", "{} people can use a reserved place.")} {d.used_7d ? plural(d.used_7d, "Used once in the last 7 days.", "Used {} times in the last 7 days.") : "Not used in the last 7 days."}</p>
    <More>{linkNote}
      <p className="small muted">{"Reserved places don't get anyone past bans, maintenance, the allow-list or Discord members only. Guests never get one."}</p></More>
    <SaveRow onClick={save} />
  </Fold>);
}

/* ---------------- map vote */
function MapVote() {
  const [mv, again, v, mvErr] = useLoad("/api/mapvote");
  if (!mv) return <Wait err={mvErr} retry={again} />;
  const save = () => post("/api/mapvote", { enabled: chk("mv_on"), maps: [...document.querySelectorAll("[data-vm]")].filter(x => x.checked).map(x => x.dataset.vm) }, undefined, again);
  return (<Fold level={3} id="config-mapvote" title="Map vote" on={mv.enabled} style={FOLD} key={v}>
    <p className="small muted">Players type <Mono>/vote</Mono> in the game chat to see the maps, then <Mono>/vote 2</Mono> to pick one. When more than half of the players online agree, everyone is told and the server switches about 30 seconds later. At most one change every 5 minutes.</p>
    <Toggle id="mv_on" on={mv.enabled} title="Let players vote for the map">Pick at least two maps below</Toggle>
    <MapTicks maps={mv.available} data="vm" ticked={x => mv.maps.includes(x) || !mv.maps.length} />
    <SaveRow onClick={save} />
  </Fold>);
}
// the maps to tick for map vote and map rotation; with fewer than two there is nothing to choose from (B-10)
function MapTicks({ maps, data, ticked }) {
  return (<>
    <div className="row" style={{ flexWrap: "wrap", gap: 6, margin: "8px 0" }}>{maps.map(x => <label key={x} className="badge" style={{ cursor: "pointer" }}><input type="checkbox" {...{ ["data-" + data]: x }} defaultChecked={ticked(x)} /> {x}</label>)}</div>
    {maps.length < 2 && <p className="small muted" style={{ margin: "4px 0 0" }}>{"Only one map is available. Add a map mod on the Mods page to use this."}</p>}
  </>);
}

/* ---------------- day and night votes (1.24.0) */
// Players vote for day or night, in-game admins set it, or the owner fixes one. The helper mod sets only the time of
// day on each player's screen. Viewers see the card; the server refuses their Save with the role message.
const SKY_WORD = { day: "day", night: "night" };
const skyLasts = n => n === 0 ? "Until the server restarts" : n === 60 ? "1 hour" : `${n} minutes`;
function DayNight() {
  const [d, again, v, dErr] = useLoad("/api/sky");
  if (!d) return <Wait err={dErr} retry={again} />;
  const word = w => SKY_WORD[w] || SKY_WORD.day;
  // Never set up: votes and both choices start ticked, so the main switch and one Save are enough the first time.
  const fresh = !d.on && !d.votes && !d.admin && !d.day && !d.night && d.fixed === "off";
  const nowLine = () => {
    const n = d.now;
    if (n && n.until > 0) return n.by === "vote" ? `Right now: ${word(n.set)}, set by a vote, until ${clock(n.until)}.` : `Right now: ${word(n.set)}, set by an admin, until ${clock(n.until)}.`;
    if (n) return `Right now: ${word(n.set)}, until the server restarts.`;
    if (d.fixed !== "off") return `Right now: always ${word(d.fixed)}.`;
    return "Right now: the map's own time.";
  };
  const save = async () => {
    const on = chk("sk_on");
    if (on && !d.on && !(await ask({ title: "Turn on day and night?", ok: "Turn it on",
      text: "• Players download a tiny helper mod when they join (already used by the in-game tools and games)\n• The time stands still while a vote, an admin or the fixed setting chose it\n• A restart may be needed before players get the mod" }))) return;
    post("/api/sky", { on, votes: chk("sk_votes"), admin: chk("sk_admin"), day: chk("sk_day"), night: chk("sk_night"), fixed: val("sk_fixed"),
      minutes: Number(val("sk_minutes")), cooldown: Number(val("sk_cooldown")), min: Number(val("sk_min")) }, 8000, again);
  };
  return (<Fold level={3} id="config-daynight" title="Day and night" on={d.on} style={FOLD} key={v}>
    <p className="small muted">{"Players can vote for day or night, or you can fix one for the whole server. The time stands still while it's set, so everyone sees the same light. Only the time of day changes - cars, physics and positions are never touched."}</p>
    {!d.plugin && <Warn>{"The EasyServerStats plugin is missing, so this can't work. Run the installer's Update once."}</Warn>}
    {d.on && !d.mod && <Warn>{"The helper mod isn't in place yet. Restart the server so players get it."}</Warn>}
    <Toggle id="sk_on" on={d.on} title="Day and night">{"Uses the small helper mod players already download for the in-game tools and games"}</Toggle>
    <Toggle id="sk_votes" on={d.votes || fresh} title="Let players vote">{`Players type /vote night or /vote day, others type /yes. More than half of the players online must agree.`}</Toggle>
    <div className="f"><span>{"Choices"}</span>
      <div className="row" style={{ flexWrap: "wrap", gap: 6, marginTop: 4 }}>
        <label className="badge" style={{ cursor: "pointer" }}><input type="checkbox" id="sk_day" defaultChecked={d.day || fresh} /> {"Day (noon)"}</label>
        <label className="badge" style={{ cursor: "pointer" }}><input type="checkbox" id="sk_night" defaultChecked={d.night || fresh} /> {"Night (midnight)"}</label>
      </div>
      <small>{"Votes and the admin command can only pick what's ticked."}</small></div>
    <div className="grid g3" style={{ gap: 12, margin: "4px 0 8px" }}>
      <label className="f" style={{ margin: 0 }}><span>{"How long it lasts"}</span><select id="sk_minutes" defaultValue={d.minutes}>{d.minutes_choices.map(n => <option key={n} value={n}>{skyLasts(n)}</option>)}</select></label>
      <label className="f" style={{ margin: 0 }}><span>{"Wait between votes"}</span><select id="sk_cooldown" defaultValue={d.cooldown}>{d.cooldown_choices.map(n => <option key={n} value={n}>{`${n} minutes`}</option>)}</select></label>
      <label className="f" style={{ margin: 0 }}><span>{"Fewest players for a vote"}</span><input type="number" id="sk_min" min={1} max={20} defaultValue={d.min} /><small>{"Logged-in players online. Guests can't vote."}</small></label>
    </div>
    <Toggle id="sk_admin" on={d.admin} title="Admin command">{`In-game admins type /sky night, /sky day or /sky normal - no vote needed.`}</Toggle>
    <label className="f" style={{ maxWidth: 420 }}><span>{"Fixed setting"}</span><select id="sk_fixed" defaultValue={d.fixed}>
      <option value="off">{"None - the map's own time"}</option><option value="day">Always day</option><option value="night">Always night</option></select>
      <small>{"Votes and admins can change it for a while, then it comes back."}</small></label>
    {d.on && <p className="small" style={{ margin: "4px 0 0" }}><b>{nowLine()}</b></p>}
    {d.on && <p className="small muted" style={{ margin: "4px 0 0" }}>{"Rain and fog aren't offered: the game can only make them on some maps, and the server can't tell if it worked."}</p>}
    <p className="small muted" style={{ margin: "4px 0 0" }}>{"The server can't see each player's screen. A player whose game didn't load the helper mod sees the map's normal time."}</p>
    <SaveRow onClick={save} />
  </Fold>);
}

/* ---------------- restarts & updates */
function Restarts() {
  const [rs, again, v, rsErr] = useLoad("/api/restarts");
  if (!rs) return <Wait err={rsErr} retry={again} />;
  const save = () => {
    const body = { on: chk("rs_on"), every: Number(val("rs_every")), at: val("rs_at"), warn: Number(val("rs_warn")), when: val("rs_when") };
    if ($("rs_auto")) body.auto_update = chk("rs_auto");
    post("/api/restarts", body, 6000, again);
  };
  return (<Fold level={3} id="config-restarts" title="Restarts & updates" on={rs.on} pill={rs.on ? "Restart " + (rs.every === 24 ? "daily " + rs.at : "every " + rs.every + " h") : "Off"} style={FOLD} key={v}>
    <p className="small muted">A fresh start now and then keeps a long-running server smooth. Players get a countdown in the chat first and can rejoin right after.</p>
    <Toggle id="rs_on" on={rs.on} title="Restart the server on a schedule">Off by default</Toggle>
    <div className="grid g3" style={{ gap: 12, margin: "4px 0 8px" }}>
      <label className="f" style={{ margin: 0 }}><span>How often</span><select id="rs_every" defaultValue={rs.every}>{rs.every_choices.map(n => <option key={n} value={n}>{everyText(n)}</option>)}</select></label>
      <label className="f" style={{ margin: 0 }}><span>{rs.every === 24 ? "At" : "Starting at"}</span><input type="time" id="rs_at" defaultValue={rs.at} style={TIME} /><small>This computer's time</small></label>
      <label className="f" style={{ margin: 0 }}><span>Countdown in chat</span><select id="rs_warn" defaultValue={rs.warn}>{rs.warn_choices.map(n => <option key={n} value={n}>{warnText(n)}</option>)}</select></label>
    </div>
    <label className="f"><span>If players are online</span><select id="rs_when" defaultValue={rs.when}><option value="countdown">Restart anyway, after the countdown</option><option value="empty">Wait until nobody is online (up to 2 hours, then skip)</option></select></label>
    {rs.next ? <p className="small muted">Next restart: <b>{clock(rs.next)}</b></p> : null}
    {S().SERVER === "main" && <Toggle id="rs_auto" on={rs.auto_update} title="Install BeamMP updates automatically">At the scheduled restart, if a new BeamMP server version is out. All servers use the same BeamMP program, so the others restart too.{rs.update_available && <> <b>An update is available now.</b></>}</Toggle>}
    <SaveRow onClick={save} />
  </Fold>);
}

/* ---------------- vehicle rules */
function VehicleRules() {
  const [v, again, ver, vErr] = useLoad("/api/vehicles");
  if (!v) return <Wait err={vErr} retry={again} />;
  const r = v.rules, act = v.activity;
  const blockedSet = new Set(v.blocked.map(b => b.jbm.toLowerCase()));
  const sugg = v.mods.filter(m => (m.heavy || m.kind !== "car") && !blockedSet.has(m.jbm.toLowerCase()));
  const Kind = ({ k }) => k === "unknown" ? null : <span className={"badge " + (/heavy/.test(k) ? "warn" : "")}>{k}</span>;
  const list = id => val(id).split(/[\s,]+/).map(x => x.trim()).filter(Boolean);
  const save = () => post("/api/vehicles", { on: chk("vr_on"), props: chk("vr_props"), heavyprops: chk("vr_hprops"), trailers: chk("vr_trail"), heavymods: chk("vr_hmods"), exempt: chk("vr_exempt"), only: chk("vr_only"), cooldown: val("vr_cd"), spam: val("vr_spam"), cars: list("vr_cars"), allow: list("vr_allow"),
    longtrailers: chk("vr_long"), maxprops: val("vr_mprops"), maxtrailers: val("vr_mtrail") }, 7000, again);   // prop and trailer rules (1.24)
  const block = (jbm, on) => post("/api/vehicles/block", { jbm, block: on }, 6000, again);
  return (<Fold level={3} id="config-vehicles" title="Vehicle rules: block props, heavy cars & spawn spam" on={r.on} pill={r.on ? `${v.blocked.length} blocked` : "Off"} style={FOLD} key={ver}>
    <p className="small muted">The server refuses a blocked car or prop before anyone sees it, and tells the player why. Works within 10 seconds, no restart, no extra mod for players.</p>
    <div className="grid g2" style={{ gap: 10 }}>{v.presets.map(p => <div key={p.id} className="card tight" style={{ padding: "12px 14px", ...(p.id === v.preset ? { borderColor: "var(--accent)" } : {}) }}>
      <div className="row"><b>{p.label}</b><span className="spacer" /><button className="btn sm" disabled={p.id === v.preset} onClick={() => post("/api/vehicles/preset", { preset: p.id }, 6000, again)}>{p.id === v.preset ? "In use" : "Use"}</button></div><div className="small muted">{p.about}</div></div>)}</div>
    <Toggle id="vr_on" on={r.on} title="Vehicle rules on" style={{ marginTop: 12 }}>Turn off to allow everything without losing your choices</Toggle>
    <Toggle id="vr_props" on={r.props} title="Block props">{`Cones, barrels, balls, ramps, walls … (${v.base.props.length} game props + prop mods)`}</Toggle>
    <Toggle id="vr_hprops" on={r.heavyprops} title="Block big physics props">Crushers, spinners, giant rollers, shipping containers, bridges - the usual cause of sudden server-wide lag</Toggle>
    <Toggle id="vr_trail" on={r.trailers} title="Block trailers">Caravans, flatbeds, tankers, dry vans …</Toggle>
    {/* prop and trailer rules (1.24) */}
    <Toggle id="vr_long" on={r.longtrailers} title="Block long trailers">Semi-trailers: dry vans, tankers, flatbeds, dump trailers and the dolly for double trailers. Small trailers and caravans stay allowed.</Toggle>
    <Toggle id="vr_hmods" on={r.heavymods} title="Block heavy mod cars (auto-detected)">{`EasyServer looks inside your car mods and counts how complex they are (over ${v.heavy_limits.nodes.toLocaleString()} nodes or ${v.heavy_limits.beams.toLocaleString()} beams). Very complex cars make everyone's game slower.`}</Toggle>
    <Toggle id="vr_exempt" on={r.exempt} title="Admins may spawn anything">Admins are set under Moderation</Toggle>
    <div className="grid g2" style={{ gap: 12 }}>
      <label className="f" style={{ margin: 0 }}><span>Seconds between spawns</span><input type="number" id="vr_cd" min={0} max={3600} defaultValue={r.cooldown} /><small>0 = no wait</small></label>
      <label className="f" style={{ margin: 0 }}><span>Max spawns per minute</span><input type="number" id="vr_spam" min={0} max={120} defaultValue={r.spam} /><small>Stops spawn spam. 0 = no limit</small></label></div>
    {/* prop and trailer rules (1.24) */}
    <div className="grid g2" style={{ gap: 12, marginTop: 12 }}>
      <label className="f" style={{ margin: 0 }}><span>{"Props per player"}</span><input type="number" id="vr_mprops" min={0} max={20} defaultValue={r.maxprops || 0} /><small>{"0 = no limit. Doesn't matter while \"Block props\" is on."}</small></label>
      <label className="f" style={{ margin: 0 }}><span>{"Trailers per player"}</span><input type="number" id="vr_mtrail" min={0} max={10} defaultValue={r.maxtrailers || 0} /><small>{"0 = no limit. 1 also stops double trailers (the dolly counts as a trailer)."}</small></label></div>
    <More><p className="small muted">{"Limits count what each player has spawned. The server can't see which car a trailer is hooked to. To limit all vehicles together, use \"Cars per player\" under Basics at the top of this page (needs a restart)."}</p>
      <p className="small muted">Mod props and trailers count only if the mod says what they are. Others count as cars.</p></More>
    <label className="f"><span>Also block these cars (model names)</span><input type="text" id="vr_cars" defaultValue={r.cars.join(", ")} placeholder="e.g. bolide, sbr" spellCheck={false} /><small>Use the Block buttons below, or type model names separated by commas</small></label>
    <Toggle id="vr_only" on={r.only} title="Only allow these cars">One-make racing: everything else is refused</Toggle>
    <label className="f"><span>Allowed cars (when "only" is on)</span><input type="text" id="vr_allow" defaultValue={r.allow.join(", ")} placeholder="e.g. covet" spellCheck={false} /></label>
    <SaveRow onClick={save} />
    {sugg.length > 0 && <><h4 style={{ marginTop: 16 }}>Found in your mods</h4><p className="small muted">Auto-detected props, trailers and heavy cars that are still allowed.</p>
      <table><tbody>{sugg.slice(0, 20).map(m => <tr key={m.jbm + m.mod}><td><b>{m.name || m.jbm}</b> <span className="small muted mono">{m.jbm}</span> <Kind k={(m.heavy && m.kind === "car" ? "heavy " : "") + m.kind} />
        <div className="small muted">{`${m.mod} · ${m.nodes.toLocaleString()} nodes, ${m.beams.toLocaleString()} beams`}</div></td><td className="num"><button className="btn sm" onClick={() => block(m.jbm, true)}>Block</button></td></tr>)}</tbody></table></>}
    <h4 style={{ marginTop: 16 }}>{`Spawned on this server (last ${act.days} days)`}</h4>
    {act.seen.length ? <table><tbody>{act.seen.slice(0, 25).map(s => <tr key={s.jbm}><td><span className="mono">{s.jbm}</span> <Kind k={s.kind} />{s.blocked && <span className="badge bad">blocked</span>}
      <div className="small muted">{s.players === 1 ? `${s.count}× by 1 player · last ${L.fmtTime(s.last)}` : `${s.count}× by ${s.players} players · last ${L.fmtTime(s.last)}`}</div></td>
      <td className="num">{r.cars.some(c => c.toLowerCase() === s.jbm.toLowerCase()) ? <button className="btn sm" onClick={() => block(s.jbm, false)}>Allow</button> : s.blocked ? null : <button className="btn sm" onClick={() => block(s.jbm, true)}>Block</button>}</td></tr>)}</tbody></table>
      : <p className="small muted">Nothing yet - the list fills up as players spawn cars.</p>}
    {(act.blocked.length > 0 || act.spam.length > 0) && <><h4 style={{ marginTop: 16 }}>Refused lately</h4><ul className="small">
      {act.blocked.slice(0, 10).map((b, i) => <li key={"b" + i}>{L.fmtTime(b.t) + ": "}<b>{b.name}</b> tried <span className="mono">{b.jbm}</span>{` (${b.why})`}</li>)}
      {act.spam.slice(0, 5).map((b, i) => <li key={"s" + i}>{L.fmtTime(b.t) + ": "}<b>{b.name}</b> spawned too many cars in a minute</li>)}</ul></>}
  </Fold>);
}

/* ---------------- in-game tools */
function Tools() {
  const [tl, again, v, terr] = useLoad("/api/tools");
  if (!tl) return <Wait err={terr} retry={again} />;
  const save = () => post("/api/tools", { suggest: chk("tl_sug"), tp: chk("tl_tp"), tp_cd: val("tl_tpcd"), repair: val("tl_rep"), repair_cd: val("tl_repcd") }, 8000, again);
  return (<Fold level={3} id="config-tools" title="In-game tools: commands, teleport & repair" on={tl.installed} style={FOLD} key={v}>
    <p className="small muted">{`Chat commands players can use. They need a tiny helper mod (${L.fmtSize(tl.size)}) that players download automatically when they join - EasyServer adds and removes it for you. It only shows this server's commands, and moves or repairs the player's own car when the server allows it.`}</p>
    <Toggle id="tl_sug" on={tl.suggest} title="Command suggestions in the chat">When players type "/" in the chat they see the commands of this server and can press Tab to complete them. A mistyped command gets a "did you mean ...?" answer either way.</Toggle>
    <Toggle id="tl_tp" on={tl.tp} title="/tp name - teleport to another player">The other player has to type /tpaccept, so nobody can be followed against their will</Toggle>
    <label className="f" style={{ maxWidth: 260 }}><span>Wait between teleports (seconds)</span><input type="number" id="tl_tpcd" min={0} max={3600} defaultValue={tl.tp_cd} /></label>
    <label className="f" style={{ maxWidth: 420 }}><span>Repairing cars</span><select id="tl_rep" defaultValue={tl.repair}>
      <option value="free">Normal - reset keys work (and /repair)</option>
      <option value="cooldown">Realism - reset keys off, /repair every few minutes</option>
      <option value="off">Hardcore - no resets, no repairs</option></select>
      <small>Realism and Hardcore turn off the reset / recover / teleport keys for everyone on this server (good for roleplay and realism servers)</small></label>
    <label className="f" style={{ maxWidth: 260 }}><span>Minutes between repairs (Realism)</span><input type="number" id="tl_repcd" min={1} max={120} defaultValue={tl.repair_cd} /></label>
    <SaveRow onClick={save} />
  </Fold>);
}

/* ---------------- security presets */
function Presets({ reloadPage }) {
  const [pr, prAgain, , prErr] = useLoad("/api/preset");
  if (!pr) return <Wait err={prErr} retry={prAgain} />;
  const use = async p => {
    if (!(await ask({ title: `Use the "${p.label}" preset?`, text: p.about + "\n\nYou can change every setting afterwards, or go back under What changed? at the bottom of this page.", ok: "Use preset" }))) return;
    post("/api/preset", { id: p.id, preset: p.label }, 8000, reloadPage);
  };
  const cur = pr.current && pr.presets.find(x => x.id === pr.current);
  return (<Fold level={3} id="config-presets" title="Security presets" on={cur ? true : undefined} pill={cur ? cur.label : undefined} style={FOLD}>
    <p className="small muted">{"One click sets who can join, guests, anti-bot checks, the chat filter and flood protection together. "}{cur ? <>Right now this server matches <b>{cur.label}</b>.</> : "Your current settings are a custom mix."}</p>
    <div className="grid g2" style={{ gap: 10 }}>{pr.presets.map(p => <div key={p.id} className="card tight" style={{ padding: "12px 14px", ...(p.id === pr.current ? { borderColor: "var(--accent)" } : {}) }}>
      <div className="row"><b>{p.label}</b>{p.id === "most_secure" && <> <span className="badge">recommended</span></>}<span className="spacer" /><button className="btn sm" disabled={p.id === pr.current} onClick={() => use(p)}>{p.id === pr.current ? "In use" : "Use"}</button></div>
      <div className="small muted">{p.about}</div></div>)}</div>
  </Fold>);
}

/* ---------------- announcements at set times */
function Timed() {
  const [tm, again, v, tmErr] = useLoad("/api/timed");
  const [rows, setRows] = useState([]);
  useEffect(() => { if (tm) setRows(tm.items.map((x, i) => ({ ...x, _k: i }))); }, [tm, v]);
  if (!tm) return <Wait err={tmErr} retry={again} />;
  const set = (i, patch) => setRows(rs => rs.map((r, j) => j === i ? { ...r, ...patch } : r));
  const add = () => { if (rows.length >= 20) return L.toast("At most 20"); setRows([...rows, { at: "20:00", days: [4, 5], text: "", discord: false, on: true, _k: Date.now() }]); };
  const save = () => post("/api/timed", { items: rows.map(({ _k, ...x }) => x) }, undefined, again);
  const nOn = tm.items.filter(x => x.on !== false).length;
  return (<Fold level={3} id="config-timed" title="Announcements at set times" on={nOn > 0} pill={tm.items.length ? plural(nOn, "{} on", "{} on") : "None"} style={FOLD}>
    <p className="small muted">{`Say something in the game chat at a fixed time, e.g. "Race night starts at 21:00!" every Friday at 20:30. Only sent when someone is online${tm.discord ? "; tick Discord to post it there too (and to Telegram / the webhook if set up)" : ""}.`}</p>
    {rows.length > 0 && <p className="small muted" style={{ margin: "0 0 4px" }}>{"This computer's time"}</p>}
    <div>{rows.length ? rows.map((x, i) => <div key={x._k} className="card tight" style={{ padding: "10px 12px", marginTop: 8 }}>
      <div className="row" style={{ flexWrap: "wrap", gap: 8 }}><input type="time" value={x.at || "20:00"} onChange={e => set(i, { at: e.target.value })} style={{ width: "auto", ...TIME }} aria-label="Time" title="This computer's time" />
        {days().map((d, j) => <label key={j} className="badge" style={{ cursor: "pointer" }}><input type="checkbox" checked={(x.days || []).includes(j)} onChange={e => set(i, { days: e.target.checked ? [...(x.days || []), j].sort() : (x.days || []).filter(k => k !== j) })} /> {d}</label>)}
        <span className="spacer" /><label className="small"><input type="checkbox" checked={!!x.discord} onChange={e => set(i, { discord: e.target.checked })} /> Discord</label>
        <label className="small"><input type="checkbox" checked={x.on !== false} onChange={e => set(i, { on: e.target.checked })} /> On</label>
        <button type="button" className="btn sm danger" aria-label="Remove this announcement" title="Remove this announcement (until you press Save)" onClick={() => setRows(rows.filter((_, j) => j !== i))}>Remove</button></div>
      <textarea rows={2} maxLength={600} style={{ minHeight: 44, marginTop: 6 }} placeholder="Up to 3 lines" value={x.text || ""} onChange={e => set(i, { text: e.target.value })} /></div>)
      : <p className="small muted">None yet.</p>}</div>
    <div className="row" style={{ marginTop: 8 }}><button type="button" className="btn sm" onClick={add}>+ Add</button></div>
    <SaveRow onClick={save} />
  </Fold>);
}

/* ---------------- config history */
function History({ reloadPage }) {
  const [hi, hiAgain, , hiErr] = useLoad("/api/config/history");
  const [diff, setDiff] = useState(null), other = useRef(null);
  if (!hi) return <Wait err={hiErr} retry={hiAgain} />;
  const others = S().SERVERS.filter(x => x.id !== S().SERVER);
  const show = async q => { try { setDiff(await L.api("/api/config/diff?" + q)); } catch (e) { L.toast(e.message); } };
  const cmp = (v, i) => show(i === 0 && hi.items[1] ? "v=" + encodeURIComponent(hi.items[1].id) + "&w=" + encodeURIComponent(hi.items[0].id) : "v=" + encodeURIComponent(v.id));
  const restore = async v => { if (await ask({ title: "Go back to this version of the config?", text: "The current one is kept in the history too.", ok: "Restore" })) post("/api/config/restore", { v: v.id }, 7000, reloadPage); };
  const fmt = v => v === undefined || v === null ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v);
  return (<Fold level={3} id="config-history" title="What changed?" sub={`Last ${hi.keep} versions are kept`} style={FOLD}>
    <p className="small muted">Every time the config is saved - here, by a template, a preset or a map switch - the old version is kept. Compare and go back with one click.</p>
    {hi.items.length ? <table style={{ marginTop: 6 }}><tbody>{hi.items.slice(0, 15).map((v, i) => <tr key={v.id}><td>{L.fmtTime(v.t)}</td><td>{v.who}</td><td className="small muted">{v.why || ""}</td>
      <td className="num"><div className="row" style={{ justifyContent: "flex-end", gap: 6 }}><button className="btn sm" onClick={() => cmp(v, i)}>{i === 0 ? "Show change" : "Compare with now"}</button>
        {i > 0 && <button className="btn sm" onClick={() => restore(v)}>Restore</button>}</div></td></tr>)}</tbody></table>
      : <p className="small muted">No changes saved yet.</p>}
    {others.length > 0 && <div className="row" style={{ marginTop: 10, gap: 8 }}><span className="small">Compare with another server:</span>
      <select ref={other} style={{ maxWidth: 220 }}>{others.map(x => <option key={x.id} value={x.id}>{x.name}</option>)}</select>
      <button className="btn sm" onClick={() => show("other=" + encodeURIComponent(other.current.value))}>Compare</button></div>}
    {diff && <div style={{ marginTop: 12, borderTop: "1px solid var(--line)", paddingTop: 12 }}><p className="small"><b>{diff.a}</b> → <b>{diff.b}</b></p>
      {diff.changes.length ? <table><thead><tr><th>Setting</th><th>Before</th><th>After</th></tr></thead><tbody>{diff.changes.map(c => <tr key={c.key}><td className="mono">{c.key}</td><td>{fmt(c.old)}</td><td><b>{fmt(c.new)}</b></td></tr>)}</tbody></table>
        : <p className="small muted">No setting changed (only spacing or comments).</p>}
      {diff.lines.length > 0 && <details style={{ marginTop: 8 }}><summary className="small">Show the exact lines</summary><pre className="mono small" style={{ whiteSpace: "pre-wrap" }}>
        {diff.lines.map((l, i) => <span key={i} style={{ color: l[0] === "+" ? "var(--good-ink)" : l[0] === "-" ? "var(--crit-ink)" : "inherit" }}>{l + "\n"}</span>)}</pre></details>}</div>}
  </Fold>);
}

/* ---------------- templates, map rotation, welcome & announcements */
function Templates({ reloadPage }) {
  const [tp, tpAgain, , tpErr] = useLoad("/api/templates");
  if (!tp) return <Wait err={tpErr} retry={tpAgain} />;
  const use = async t => {
    const map = chk("tpl_map");
    if (!(await ask({ title: `Use the ${t.label} template?`, ok: "Use template",
      text: (map ? `It changes the player limit, car cleanup, AFK removal, chat tags, chat rules, the welcome message, the games and lap times, and switches the map to ${t.map}.`
        : "It changes the player limit, car cleanup, AFK removal, chat tags, chat rules, the welcome message, the games and lap times.")
        + "\n\nYou can go back under What changed? at the bottom of this page." }))) return;
    let r;
    try { r = await L.api("/api/template", { json: { id: t.id, map } }); } catch (e) { return L.toast(e.message, 8000); }
    L.toast(r.note, 6000); reloadPage();
    if (r.search && await ask({ title: "Find mods for it?", text: `This opens the mod browser with a search for "${r.search}".`, ok: "Find mods", cancel: "Not now" })) L.modBrowser(r.search);
  };
  const cur = tp.templates.find(t => t.id === tp.current);
  return (<Fold level={3} id="config-templates" title="Quick setup: server templates" on={cur ? true : undefined} pill={cur ? cur.label : undefined} style={FOLD}>
    <p className="small muted">One click sets the player limit, car cleanup, AFK removal, chat tags, chat rules, a welcome message and tips for the kind of server you want. You can change everything afterwards.</p>
    <p className="small muted">{"For a whole server with games, credits and a weekly event, use Server styles at the top of this page."}</p>
    <div className="grid g2" style={{ gap: 10 }}>{tp.templates.map(t => <div key={t.id} className="card tight" style={{ padding: "12px 14px" }}>
      <div className="row"><b>{t.label}</b>{tp.current === t.id && <span className="badge good" style={{ marginLeft: 6 }}>{"In use"}</span>}<span className="spacer" /><button className="btn sm" onClick={() => use(t)}>Use</button></div>
      <div className="small muted">{t.about}</div><div className="small" style={{ marginTop: 4 }}>{`Map ${t.map} · ${t.max_players} players · tags ${t.tags.join(", ")}`}</div>
      {t.games.length > 0 && <div className="small muted">{`Games: ${t.games.join(", ")}${t.laps ? " · lap times" : ""}`}</div>}</div>)}</div>
    <Toggle id="tpl_map" on title="Also switch to the template's map" style={{ marginTop: 8 }}>Restarts the server if it's running</Toggle>
  </Fold>);
}
const everyOpt = (list, day) => list.map(n => <option key={n} value={n}>{n === 24 && day ? "Once a day" : day ? (n === 1 ? "Every hour" : `Every ${n} hours`) : `Every ${n} minutes`}</option>);
function Rotation() {
  const [ro, again, v, roErr] = useLoad("/api/rotation");
  if (!ro) return <Wait err={roErr} retry={again} />;
  const save = () => post("/api/rotation", { on: chk("ro_on"), maps: [...document.querySelectorAll("[data-rm]")].filter(x => x.checked).map(x => x.dataset.rm), every: Number(val("ro_every")), at: val("ro_at"), warn: Number(val("ro_warn")), empty_only: chk("ro_empty") }, 6000, again);
  return (<Fold level={3} id="config-rotation" title="Map rotation" on={ro.on} style={FOLD} key={v}>
    <p className="small muted">Switch to the next map in the list every few hours, so the server doesn't get boring. Players get a countdown in the chat. Now playing: <b>{ro.current || "?"}</b>{(ro.next ? ` · next change ${L.fmtTime(ro.next)}` : "") + "."}</p>
    <Toggle id="ro_on" on={ro.on} title="Rotate the map">Off by default. Pick at least two maps, in order</Toggle>
    {/* like map vote: with no maps picked yet, all start ticked (B-10) */}
    <MapTicks maps={ro.available} data="rm" ticked={x => ro.maps.includes(x) || !ro.maps.length} />
    <div className="grid g3" style={{ gap: 12, margin: "4px 0 8px" }}>
      <label className="f" style={{ margin: 0 }}><span>How often</span><select id="ro_every" defaultValue={ro.every}>{everyOpt(ro.every_choices, true)}</select></label>
      <label className="f" style={{ margin: 0 }}><span>Starting at</span><input type="time" id="ro_at" defaultValue={ro.at} style={TIME} /></label>
      <label className="f" style={{ margin: 0 }}><span>Countdown in chat</span><select id="ro_warn" defaultValue={ro.warn}>{ro.warn_choices.map(n => <option key={n} value={n}>{warnText(n)}</option>)}</select></label>
    </div>
    <Toggle id="ro_empty" on={ro.empty_only} title="Only change the map when nobody is online">Waits up to 2 hours, then skips that change</Toggle>
    <SaveRow onClick={save} />
  </Fold>);
}
function Messages() {
  const [ms, again, v, msErr] = useLoad("/api/messages");
  if (!ms) return <Wait err={msErr} retry={again} />;
  const save = () => post("/api/messages", { welcome: chk("ms_welcome"), welcome_text: val("ms_wtext"), announce: chk("ms_announce"), every: Number(val("ms_every")), messages: val("ms_list") }, undefined, again);
  return (<Fold level={3} id="config-messages" title="Welcome message & announcements" on={ms.welcome || ms.announce} pill={ms.welcome && ms.announce ? "Both on" : ms.welcome ? "Welcome on" : ms.announce ? "Announcements on" : "Off"} style={FOLD} key={v}>
    <label className="f" style={{ marginTop: 0 }}><span>{"Language of the game chat"}</span>
      <select id="ms_lang" style={{ maxWidth: 260 }} defaultValue={ms.chat_lang} onChange={e => post("/api/messages", { chat_lang: e.target.value }, undefined, again)}>
        <option value="">English</option>
        {ms.languages.map(l => <option key={l.code} value={l.code}>{l.name}</option>)}
      </select></label>
    <p className="small muted" style={{ marginTop: 4 }}>{"What the server says in the chat - races, votes, warnings, the /help list - and the text on players' screens. Your own messages below are sent exactly as you write them."}</p>
    <p className="small muted">Use <Mono>{"{name}"}</Mono> for the player's name and <Mono>{"{players}"}</Mono> for how many are online. Works right away, no restart needed.{!ms.plugin && <> <b>Start the server once</b> so the stats plugin is installed.</>}</p>
    <Toggle id="ms_welcome" on={ms.welcome} title="Greet players when they join">Only the new player sees it. One line per chat message (up to 5)</Toggle>
    <textarea id="ms_wtext" rows={2} spellCheck={false} style={{ minHeight: 60 }} defaultValue={ms.welcome_text.join("\n")} />
    <Toggle id="ms_announce" on={ms.announce} title="Post announcements in the chat" style={{ marginTop: 10 }}>One message to everyone, in turn - only while someone is online</Toggle>
    <label className="f"><span>Every</span><select id="ms_every" style={{ maxWidth: 220 }} defaultValue={ms.every}>{everyOpt(ms.every_choices, false)}</select></label>
    <label className="f"><span>Announcements (one per line, up to 30)</span><textarea id="ms_list" rows={4} spellCheck={false} placeholder={"Join our Discord: discord.gg/...\nType /help for the commands\nNo ramming - be nice!"} style={{ minHeight: 90 }} defaultValue={ms.messages.join("\n")} /></label>
    <SaveRow onClick={save} />
  </Fold>);
}

/* ---------------- server rules (1.24.0 rules and ban appeals): shown to new players, /accept agrees, /rules shows them */
function ServerRules() {
  const [d, again, v, dErr] = useLoad("/api/rules");
  const [changed, setChanged] = useState(false);
  useEffect(() => { setChanged(false); }, [v]);
  if (!d) return <Wait err={dErr} retry={again} />;
  const typed = () => lines("ru_lines");
  const save = async () => {
    const strict = chk("ru_strict");
    if (strict && !d.strict && !(await ask({ title: "Turn on \"No car until they agree\"?", ok: "Turn it on",
      text: "• New players can't spawn a car until they type /accept\n• Admins, and players who agreed before, are not affected\n• Players already driving keep their car" }))) return;
    post("/api/rules", { on: chk("ru_on"), strict, lines: typed(), again: !!($("ru_again") && chk("ru_again")) }, 6000, again);
  };
  return (<Fold level={3} id="config-rules" title="Server rules" on={d.on} pill={d.on ? (d.strict ? "On · strict" : "On") : "Off"} style={FOLD} key={v}>
    <p className="small muted">{"Show your rules to new players when they join. They agree by typing /accept in the chat, and /rules shows them again at any time. Your text is sent exactly as you write it."}</p>
    {!d.plugin && <Warn>{"The EasyServerStats plugin is missing, so this can't work. Run the installer's Update once."}</Warn>}
    <Toggle id="ru_on" on={d.on} title="Show the rules to new players">{"Players who haven't agreed get a reminder every 2 minutes, 3 times a visit."}</Toggle>
    <label className="f"><span>{"Rules (one per line, up to 8, each up to 150 characters)"}</span><textarea id="ru_lines" rows={5} spellCheck={false} placeholder={"No ramming or blocking the road.\nBe nice in the chat.\nNo cheating or mod menus."} style={{ minHeight: 100 }} defaultValue={d.lines.join("\n")}
      onChange={() => setChanged(d.lines.length > 0 && typed().join("\n") !== d.lines.join("\n"))} /></label>
    <Toggle id="ru_strict" on={d.strict} title="No car until they agree">{"New players can't spawn a car until they type /accept. Admins can always spawn, and players who already have a car keep it."}</Toggle>
    {changed && <Toggle id="ru_again" on={false} title="Ask everyone to agree again">{"For real changes to the rules. Leave it off for small fixes like typos."}</Toggle>}
    <p className="small muted" style={{ margin: "4px 0 0" }}>{plural(d.agreed, "1 player agreed to these rules.", "{} players agreed to these rules.")}{d.older ? <>{" "}{`${d.older} agreed to an older version.`}</> : ""}</p>
    <p className="small muted">{"Guests see the rules too, but nothing is saved for them: they agree again on every visit."}</p>
    <SaveRow onClick={save} />
  </Fold>);
}

/* ---------------- scheduled events */
const LASTS = [30, 60, 90, 120, 180, 240, 360], ANNOUNCE = [[0, "Only when it starts"], [10, "10 minutes before"], [30, "30 minutes before"], [60, "1 hour before"], [120, "2 hours before"], [1440, "1 day before"]];
const ALL_DAYS = [0, 1, 2, 3, 4, 5, 6];
const daily = e => !e.date && ALL_DAYS.every(k => (e.days || []).includes(k));
const dayText = t => L.fmtDate(t);
const dateText = s => L.fmtDay(s, { year: false, weekday: true });
const STEP_KINDS = [["say", "Message in the chat"], ["race", "Race"], ["derby", "Demolition derby"], ["tag", "Infection"], ["hide", "Hide and seek"]];
function EventSteps({ e, d, setSteps }) {
  const steps = e.steps || [];
  const map = e.map || d.maps[0];
  const tracks = (d.tracks || []).filter(t => t.map === map || t.map === "");
  const put = (k, patch) => setSteps(steps.map((s, j) => j === k ? { ...s, ...patch } : s));
  const kind = (k, what) => {
    const base = { after: steps[k].after, do: what };
    setSteps(steps.map((x, j) => j !== k ? x : what === "say" ? { ...base, text: "" } : what === "race" ? { ...base, track: tracks[0] ? tracks[0].name : "", laps: 3 } : { ...base, minutes: 10 }));
  };
  const add = () => { const last = steps[steps.length - 1]; setSteps([...steps, { after: last ? Math.min(Number(last.after) + 15, (e.minutes || 120) - 1) : 5, do: "derby", minutes: 10 }]); };
  return (<div style={{ marginTop: 8 }}>
    <div className="small"><b>{"Steps"}</b></div>
    <p className="small muted" style={{ margin: "2px 0 4px" }}>{"Steps run in order after the start. Players need a few minutes to rejoin after a map switch, so games start 3 minutes in at the earliest."}</p>
    {steps.map((s, k) => <div key={k} className="row" style={{ flexWrap: "wrap", gap: 6, alignItems: "flex-end", marginTop: 4 }}>
      <label className="f" style={{ margin: 0, width: 110 }}><span>{"After (minutes)"}</span><input type="number" min={0} max={(e.minutes || 120) - 1} value={s.after} onChange={x => put(k, { after: Number(x.target.value) })} /></label>
      <label className="f" style={{ margin: 0, minWidth: 150 }}><span>{"Step"}</span><select value={s.do} onChange={x => kind(k, x.target.value)}>{STEP_KINDS.map(([id, l]) => <option key={id} value={id}>{l}</option>)}</select></label>
      {s.do === "say" ? <label className="f" style={{ margin: 0, flex: "1 1 180px" }}><span>{"Message"}</span><input type="text" maxLength={150} value={s.text || ""} onChange={x => put(k, { text: x.target.value })} placeholder="Welcome to derby night!" /></label>
        : s.do === "race" ? <>
          <label className="f" style={{ margin: 0, minWidth: 150 }}><span>{"Track"}</span><select value={s.track || ""} onChange={x => put(k, { track: x.target.value })} data-notr>{!tracks.some(t => t.name === s.track) && <option value={s.track || ""}>{s.track || "-"}</option>}{tracks.map(t => <option key={t.name} value={t.name}>{t.name}</option>)}</select></label>
          <label className="f" style={{ margin: 0, width: 80 }}><span>{"Laps"}</span><input type="number" min={1} max={20} value={s.laps ?? 3} onChange={x => put(k, { laps: Number(x.target.value) })} /></label></>
          : <label className="f" style={{ margin: 0, width: 90 }}><span>{"Minutes"}</span><input type="number" min={3} max={30} value={s.minutes ?? 10} onChange={x => put(k, { minutes: Number(x.target.value) })} /></label>}
      <button className="btn sm danger" onClick={() => setSteps(steps.filter((_, j) => j !== k))}>Remove</button>
    </div>)}
    {steps.length < 6 && <button className="btn sm" style={{ marginTop: 6 }} onClick={add}>Add step</button>}
  </div>);
}
/* sign-up and Discord's Events list (1.20) */
// ---- plain logic (event sign-up): no JSX, run in node by tests/test_events120.py
export const SU_REMIND = [[0, "Don't remind"], [10, "10 minutes before"], [15, "15 minutes before"], [30, "30 minutes before"], [60, "1 hour before"]];
export const SU_DEFAULT = { on: false, remind: 0, max: 50, interested: false };
// The settings block as Save events sends it (only the keys post_events reads).
export const signupBody = su => ({ on: !!su.on, remind: Number(su.remind) || 0, max: Math.max(2, Math.min(200, Math.round(Number(su.max) || 50))), interested: !!su.interested });
// Turning sign-up on unticks "Ping @everyone" on every event in the edited list (owner decision D18): only the
// players who signed up get a ping. Returns [new list, how many were unticked]. Turning it off changes nothing back.
export const untickPings = list => [list.map(e => e.ping ? { ...e, ping: false } : e), list.filter(e => e.ping).length];
// The sign-up line under an event: counts only (every role sees it). Two parts, each drawn as its own text node,
// so each is one whole text for translation ("{} signed up" and " · {} interested in Discord"); "" = nothing.
export const signedText = (n, k) => [n > 1 ? `${n} signed up` : n === 1 ? "1 signed up" : "Nobody signed up yet.",
  k > 1 ? ` · ${k} interested in Discord` : k === 1 ? " · 1 interested in Discord" : ""];
// After a name was taken off a list: the new counts from GET /api/events, put into the edited list by event id,
// so unsaved changes in the editor stay.
export const patchCounts = (list, evs) => list.map(e => {
  const x = e.id ? evs.find(y => y.id === e.id) : null;
  return x ? { ...e, signed: x.signed || 0, interested: x.interested || 0, bad_names: x.bad_names || 0 } : e;
});
// The line under "Show events in Discord's Events list" (discord_events_view's state).
export const dcStateText = dc => dc.state === "botoff" ? "Discord events are paused while the bot is off."
  : dc.state === "perm" ? `The bot can't make Discord events. Give its role "Create Events" (Discord: Server Settings → Roles), or invite it again from Settings → Discord bot.`
    : dc.state === "error" ? (dc.err ? `Discord events couldn't be updated: ${dc.err}. Trying again in a few minutes.` : "Your Discord has too many events. Remove some old ones in Discord.")
      : "Up to date.";
export const badNamesText = n => n === 1 ? "1 sign-up has a name the dashboard can't use." : `${n} sign-ups have names the dashboard can't use.`;
// ---- end of the plain logic (event sign-up)
function DiscordState({ dc }) {
  if (!dc) return null;
  const txt = dcStateText(dc);
  return <p className="small" style={{ margin: "2px 0 6px", color: dc.state === "ok" ? "var(--muted)" : "var(--warn-ink)" }}>{txt}</p>;
}
function EventSignupSettings({ d, su, setSu, dc, setDc, notice }) {
  const botReady = d.discord && d.discord.state !== "botoff";
  return (<div className="card tight" style={{ padding: "10px 14px", marginTop: 10 }}>
    <label className="toggle"><input type="checkbox" checked={!!su.on} disabled={!d.has_webhook && !su.on} onChange={x => setSu({ ...su, on: x.target.checked })} />
      <span><b>{"Let players sign up in the game"}</b><small>{"Players type /event in the game to see what's coming and /event join 1 to sign up. When the event starts, everyone who signed up gets a ping in your Discord."}</small></span></label>
    {!d.has_webhook && !su.on && <p className="small muted" style={{ margin: "0 0 6px" }}>{"Add your Discord webhook under Settings → Discord first."}</p>}
    {notice && <div className="issue info"><span className="ic">i</span><span>{`Only players who signed up get a ping now. "Ping @everyone" was turned off on your events - turn it on again if you still want it.`}</span></div>}
    {su.on && <>
      <div className="grid g2" style={{ gap: 10, marginTop: 4 }}>
        <label className="f" style={{ margin: 0 }}><span>{"Remind them before it starts"}</span><select value={su.remind || 0} onChange={x => setSu({ ...su, remind: Number(x.target.value) })}>{SU_REMIND.map(([n, l]) => <option key={n} value={n}>{l}</option>)}</select></label>
        <label className="f" style={{ margin: 0 }}><span>{"Places per event"}</span><input type="number" min={2} max={200} value={su.max ?? 50} onChange={x => setSu({ ...su, max: x.target.value })} /></label>
      </div>
      {!d.has_bot && <p className="small muted" style={{ margin: "6px 0 0" }}>{"Players can sign up, but they need the Discord bot to link their account and get a ping. Set it up in Settings → Discord bot."}</p>}
      <p className="small muted" style={{ margin: "6px 0 0" }}>{"Pinged players must be able to see the webhook's channel."}</p>
      {d.signup && d.signup.damaged && <Warn>{"The sign-up list can't be read. Delete signups.tsv in the server's stats folder to start a new one."}</Warn>}
    </>}
    <label className="toggle" style={{ marginTop: 8 }}><input type="checkbox" checked={!!dc.on} disabled={!botReady && !dc.on} onChange={x => setDc({ ...dc, on: x.target.checked })} />
      <span><b>{"Show events in Discord's Events list"}</b></span></label>
    {!botReady && !dc.on && <p className="small muted" style={{ margin: "0 0 6px" }}>{"Set up the Discord bot first (Settings → Discord bot)."}</p>}
    {dc.on && d.discord && d.discord.on && <DiscordState dc={d.discord} />}
    {su.on && dc.on && <label className="toggle"><input type="checkbox" checked={!!su.interested} onChange={x => setSu({ ...su, interested: x.target.checked })} />
      <span><b>{"Also ping people who clicked Interested in Discord"}</b></span></label>}
  </div>);
}
// Who signed up for one event (moderators and roles with "Players"; viewers only see the counts).
function EventSignups({ e, d, mayList, after }) {
  const [rows, setRows] = useState(null);
  if (!d.signup || !d.signup.on || !e.id || !e.next) return null;
  const occ = `${e.id}@${e.next}`;
  const [sa, sb] = signedText(e.signed || 0, e.interested || 0);
  const load = async () => { try { const r = await L.api("/api/events/signups"); setRows((r.events || []).find(x => x.id === e.id && x.st === e.next) || { players: [] }); } catch (x) { L.toast(x.message); } };
  const remove = async name => { try { const r = await L.api("/api/events/signups/remove", { json: { action: occ, name } }); L.toast(r.note); load(); after(); } catch (x) { L.toast(x.message, 6000); } };
  return (<div className="small" style={{ marginTop: 6 }}>
    <div className="row" style={{ gap: 8, flexWrap: "wrap" }}><span className="muted"><span>{sa}</span>{sb ? <span>{sb}</span> : null}</span>
      {mayList && ((e.signed || 0) + (e.interested || 0) > 0 || rows) ? <button className="btn sm ghost" onClick={() => rows ? setRows(null) : load()}>{rows ? "Hide" : "Show"}</button> : null}</div>
    {e.bad_names > 0 && <div className="muted">{badNamesText(e.bad_names)}</div>}
    {rows && <div style={{ marginTop: 4 }}>{rows.players.map(p => <div key={p.name} className="row" style={{ gap: 8, padding: "2px 0" }}>
      <span className="mono" data-notr>{p.name}</span>
      {p.discord ? <span className="muted">{`(Discord)`}</span> : !p.linked ? <span className="muted">{"no Discord link"}</span> : null}
      {!p.discord && <button className="btn sm danger" style={{ marginLeft: "auto" }} onClick={() => remove(p.name)}>Remove</button>}</div>)}</div>}
  </div>);
}
// "More options" of one event: open from the start when one of its parts is in use. The start is read once,
// so the box doesn't close by itself while someone edits in it.
function MoreOptions({ start, children }) {
  const [o] = useState(start);
  return <details style={{ marginTop: 10 }} open={o || undefined}><summary className="small"><b>{"More options"}</b></summary>{children}</details>;
}
function Events() {
  const [d, again, v, dErr] = useLoad("/api/events");
  const [list, setList] = useState([]);
  const [su, setSuRaw] = useState(SU_DEFAULT), [dc, setDc] = useState({ on: false }), [notice, setNotice] = useState(false);
  useEffect(() => {
    if (!d) return;
    setList(d.events.map((e, i) => ({ ...e, _k: i })));
    setSuRaw({ ...SU_DEFAULT, ...(d.signup || {}) });
    setDc({ on: !!(d.discord && d.discord.on) });
  }, [d, v]);
  if (!d) return <Wait err={dErr} retry={again} />;
  const set = (i, patch) => setList(xs => xs.map((x, j) => j === i ? { ...x, ...patch } : x));
  const flip = (arr, x, on) => on ? [...(arr || []), x] : (arr || []).filter(y => y !== x);
  const setSu = next => {
    if (next.on && !su.on) {
      const [l, n] = untickPings(list);
      if (n) { setList(l); setNotice(true); }
    }
    setSuRaw(next);
  };
  const mayList = canModerate();
  // after a removal: only the counts are refreshed (again() would throw away unsaved changes in the editor)
  const recount = async () => { try { const r = await L.api("/api/events"); setList(xs => patchCounts(xs, r.events || [])); } catch (x) { /* the counts update on the next load */ } };
  const save = () => post("/api/events", { events: list.map(({ _k, ...e }) => ({ ...e, map: e.map || d.maps[0] })), signup: signupBody(su), discord: { on: !!dc.on } },
    undefined, () => { setNotice(false); again(); });
  const stop = async () => { try { const r = await L.api("/api/events/stop", { method: "POST" }); L.toast(r.note); setTimeout(again, 4000); } catch (e) { L.toast(e.message); } };
  return (<Fold level={3} id="config-events" title="Events" on={list.some(e => e.on !== false)} pill={list.length ? `${list.length} planned` : "None"} style={FOLD}>
    <p className="small muted">{`Weekly or one-off events like "Friday 20:00 drift night": announced in Discord${d.has_webhook ? "" : " (add a webhook under Settings → Discord)"} and the game chat, then the server switches to the event's map and mods, and back to your normal map when it's over. Players can type `}<Mono>/events</Mono> in Discord to see what's coming.</p>
    {d.last && d.last.results && <div className="small muted" style={{ margin: "6px 0" }}>{`Last event: ${d.last.name} · ${d.last.results.players.length} players`}{d.last.results.laps[0] ? ` · fastest lap ${d.last.results.laps[0].name} ${d.last.results.laps[0].time}` : ""}{d.last.results.drifts[0] ? ` · best drift ${d.last.results.drifts[0].name} ${d.last.results.drifts[0].score}` : ""}</div>}
    {d.tz && <p className="small muted" style={{ margin: "4px 0" }}>{`Times are this computer's time: ${d.tz}.`}</p>}
    <EventSignupSettings d={d} su={su} setSu={setSu} dc={dc} setDc={setDc} notice={notice} />
    {d.active && <div className="issue info"><span className="ic">★</span><span><b>{d.active.name}</b>{` is running until ${L.fmtTime(d.active.end)}.`}</span><button className="btn sm" style={{ marginLeft: "auto" }} onClick={stop}>End now</button></div>}
    <div>{list.map((e, i) => <div key={e._k} className="card tight" style={{ padding: "12px 14px", marginTop: 10 }}>
      <div className="row"><input type="text" value={e.name || ""} onChange={x => set(i, { name: x.target.value })} placeholder="Friday drift night" style={{ flex: 1, fontWeight: 600 }} />
        <label className="toggle" style={{ margin: "0 0 0 10px" }}><input type="checkbox" checked={e.on !== false} onChange={x => set(i, { on: x.target.checked })} /><span><b>On</b></span></label>
        <button className="btn sm danger" style={{ marginLeft: 8 }} onClick={() => setList(list.filter((_, j) => j !== i))}>Remove</button></div>
      <div className="row" style={{ flexWrap: "wrap", gap: 6, margin: "8px 0" }}>
        <div className="seg"><button className={!e.date && !daily(e) ? "on" : ""} onClick={() => set(i, { date: "", days: (e.days || []).length && !daily(e) ? e.days : [4] })}>Every week</button>
          <button className={!e.date && daily(e) ? "on" : ""} onClick={() => set(i, { date: "", days: ALL_DAYS })}>Every day</button>
          <button className={e.date ? "on" : ""} onClick={() => set(i, { date: e.date || d.today })}>One date</button></div>
        {e.date ? <input type="date" value={e.date} min={d.today} onChange={x => set(i, { date: x.target.value })} style={TIME} />
          : daily(e) ? null : days().map((n, k) => <label key={k} className="badge" style={{ cursor: "pointer" }}><input type="checkbox" checked={(e.days || []).includes(k)} onChange={x => set(i, { days: flip(e.days, k, x.target.checked).sort() })} /> {n}</label>)}</div>
      <div className="grid g3" style={{ gap: 10 }}>
        <label className="f" style={{ margin: 0 }}><span>Starts at</span><input type="time" value={e.at || "20:00"} onChange={x => set(i, { at: x.target.value })} style={TIME} /></label>
        <label className="f" style={{ margin: 0 }}><span>Lasts</span><select value={e.minutes || 120} onChange={x => set(i, { minutes: Number(x.target.value) })}>{LASTS.map(m => <option key={m} value={m}>{m < 60 ? `${m} minutes` : m === 60 ? "1 hour" : `${m / 60} hours`}</option>)}</select></label>
        <label className="f" style={{ margin: 0 }}><span>Map</span><select value={e.map || d.maps[0]} onChange={x => set(i, { map: x.target.value })}>{d.maps.map(m => <option key={m}>{m}</option>)}</select></label>
      </div>
      <div className="grid g3" style={{ gap: 10, marginTop: 8 }}>
        <label className="f" style={{ margin: 0 }}><span>Announce in Discord and the game</span><select value={e.announce ?? 30} onChange={x => set(i, { announce: Number(x.target.value) })}>{ANNOUNCE.map(([n, l]) => <option key={n} value={n}>{l}</option>)}</select></label>
        <label className="f" style={{ margin: 0 }}><span>Extra text (optional)</span><input type="text" value={e.text || ""} onChange={x => set(i, { text: x.target.value })} placeholder="Bring your best drift car!" /></label>
        <label className="f" style={{ margin: 0 }}><span>Game during the event</span><select value={e.game || ""} onChange={x => set(i, { game: x.target.value })}><option value="">Just driving</option>{(d.games || []).map(g => <option key={g.id} value={g.id}>{g.label}</option>)}</select></label>
      </div>
      {/^02:/.test(e.at || "") && <p className="small muted" style={{ margin: "4px 0" }}>{"Daylight saving time can move a start between 02:00 and 03:00 by an hour."}</p>}
      {/* the parts most events don't need, folded away (B-12); open at once when one of them is in use */}
      <MoreOptions start={!!((e.mods || []).length || (e.steps || []).length || e.results || e.ping || e.empty === "skip" || e.power === "start")}>
      {d.mods.length > 0 && <><div className="small" style={{ margin: "8px 0 2px" }}>Turn these mods on during the event (they're turned off again after):</div>
        <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>{d.mods.map(m => <label key={m} className="badge" style={{ cursor: "pointer" }}><input type="checkbox" checked={(e.mods || []).includes(m)} onChange={x => set(i, { mods: flip(e.mods, m, x.target.checked) })} /> {m}</label>)}</div></>}
      <label className="toggle"><input type="checkbox" checked={!!e.results} onChange={x => set(i, { results: x.target.checked })} /><span><b>Post the results in Discord afterwards</b><small>Who came, the fastest laps and the best drifts during the event</small></span></label>
      <label className="toggle"><input type="checkbox" checked={!!e.ping} onChange={x => set(i, { ping: x.target.checked })} /><span><b>Ping @everyone in Discord</b><small>Only in the announcement</small></span></label>
      {dc.on && <label className="toggle"><input type="checkbox" checked={e.discord !== false} onChange={x => set(i, { discord: x.target.checked })} /><span><b>{"Show in Discord's Events list"}</b></span></label>}
      <EventSteps e={e} d={d} setSteps={steps => set(i, { steps })} />
      <div className="grid g2" style={{ gap: 10, marginTop: 8 }}>
        <label className="f" style={{ margin: 0 }}><span>{"If nobody is around"}</span><select value={e.empty || "run"} onChange={x => set(i, { empty: x.target.value })}><option value="run">Run it anyway</option><option value="skip">Skip this time</option></select>
          {e.empty === "skip" && <small className="muted">{"Skips only when nobody is on the server and nobody signed up."}</small>}</label>
        <label className="f" style={{ margin: 0 }}><span>{"If the server is off"}</span><select value={e.power || "leave"} onChange={x => set(i, { power: x.target.value })}><option value="leave">Leave it off</option><option value="start">Start the server</option></select></label>
      </div>
      </MoreOptions>
      <div className="row small muted" style={{ flexWrap: "wrap", gap: 8, marginTop: 8 }}>
        {e.next ? <span>{`Next: ${L.fmtTime(e.next)}`}</span> : null}
        {(e.next3 || []).length > 1 ? <span>{`Then: ${e.next3.slice(1).map(dayText).join(", ")}`}</span> : null}
        {e.next_date && !(e.skip || []).includes(e.next_date) ? <button className="btn sm" onClick={() => set(i, { skip: [...(e.skip || []), e.next_date].sort() })}>Skip next</button> : null}
      </div>
      {(e.skip || []).filter(s => s >= d.today).map(s => <div key={s} className="row small muted" style={{ gap: 8, marginTop: 4 }}><span>{`Skipped: ${dateText(s)}`}</span>
        <button className="btn sm ghost" onClick={() => set(i, { skip: (e.skip || []).filter(x => x !== s) })}>Undo</button></div>)}
      <EventSignups e={e} d={d} mayList={mayList} after={recount} />
    </div>)}</div>
    {!list.length && <p className="small muted" style={{ margin: "10px 0 0" }}>{"No events yet. Press Add event to plan one."}</p>}
    <div className="row" style={{ marginTop: 12 }}><button type="button" className="btn" onClick={() => setList([...list, { name: "", days: [4], at: "20:00", minutes: 120, map: d.maps[0], announce: 30, on: true, _k: Date.now() }])}>Add event</button></div>
    <SaveRow onClick={save} />
  </Fold>);
}

/* ---------------- moderation & anti-bot */
const KICK_ACTIONS = [["kick", "Kick them (they can rejoin)"], ["ban60", "Ban for 1 hour"], ["ban1440", "Ban for 1 day"], ["ban10080", "Ban for 7 days"], ["banperm", "Ban forever"]];
function Moderation() {
  const [md, again, v, mdErr] = useLoad("/api/moderation");
  if (!md) return <Wait err={mdErr} retry={again} />;
  const save = () => post("/api/moderation", {
    admins: commas("md_admins"), words: commas("md_words"), filter: chk("md_filter"), spam: chk("md_spam"), spam_limit: Number(val("md_spamlimit")),
    antibot: chk("md_antibot"), verify: chk("md_verify"), guests: !chk("md_guests"), per_ip: Number(val("md_perip")), join_flood: Number(val("md_flood")),
    kickwords: commas("md_kwords"), kickwords_action: val("md_kact"), report: chk("md_report"), votekick: chk("md_votekick"), votekick_min: Number(val("md_vkmin")), chatlog: chk("md_chatlog") }, 5000, again);
  return (<Fold level={3} id="config-moderation" title="Moderation & anti-bot" on={md.antibot} pill={md.antibot ? "Anti-bot on" : "Anti-bot off"} style={FOLD} key={v}>
    <p className="small muted">Kick, mute and ban players on the Players page. Everything here works right away, no restart needed.</p>
    <label className="f"><span>Admins (comma-separated BeamMP names)</span><input type="text" id="md_admins" defaultValue={md.admins.join(", ")} placeholder="e.g. Bazsi, Dani" /><small>Admins can use <Mono>/kick name</Mono>, <Mono>/ban name 1d reason</Mono>, <Mono>/mute name 10</Mono>, <Mono>/unmute</Mono> and <Mono>/unban</Mono> in the game chat</small></label>
    {/* one short line under each switch; the details are under "How it works" at the end of the card (B-13) */}
    <Toggle id="md_filter" on={md.filter} title="Chat filter">{"Hides messages with the words below, @everyone and Discord invite links. Off by default"}</Toggle>
    <label className="f"><span>Blocked words (comma-separated)</span><input type="text" id="md_words" defaultValue={md.words.join(", ")} placeholder="words you don't want in chat" /></label>
    <label className="f"><span>Kick words (comma-separated)</span><input type="text" id="md_kwords" defaultValue={(md.kickwords || []).join(", ")} placeholder="words that get a player removed at once" /><small>A player who writes one of these is removed straight away - even with the chat filter off. Whole words only ("ass" doesn't match "class"), capitals don't matter. Admins are never removed. Empty = off</small></label>
    <label className="f" style={{ maxWidth: 260 }}><span>When someone uses a kick word</span><select id="md_kact" defaultValue={md.kickwords_action}>{KICK_ACTIONS.map(o => <option key={o[0]} value={o[0]}>{o[1]}</option>)}</select></label>
    <Toggle id="md_spam" on={md.spam} title="Anti-spam">More than the number below of messages in 10 seconds = 2 minute mute. Admins are never muted. Off by default</Toggle>
    <label className="f" style={{ maxWidth: 220 }}><span>Messages per 10 seconds</span><input type="number" id="md_spamlimit" min={2} max={30} defaultValue={md.spam_limit} /></label>
    <h4 style={{ marginTop: 16 }}>Reports, vote kick &amp; chat history</h4>
    <Toggle id="md_report" on={md.report} title="Player reports">Players type <Mono>/report name what happened</Mono>{". On by default"}</Toggle>
    <Toggle id="md_votekick" on={md.votekick} title="Vote kick">{"Players can vote to kick someone while no admin is online. Off by default"}</Toggle>
    <label className="f" style={{ maxWidth: 260 }}><span>Players needed online for a vote kick</span><input type="number" id="md_vkmin" min={3} max={20} defaultValue={md.votekick_min} /><small>So two friends can't kick the third</small></label>
    <Toggle id="md_chatlog" on={md.chatlog} title="Keep a chat history">Saves the game chat on this computer so you can search it on the Players page (about the last few weeks, up to 10 MB). It never leaves this computer. On by default</Toggle>
    <h4 style={{ marginTop: 16 }}>Anti-bot</h4>
    <p className="small muted">{`Stops bots from filling your server. Players who passed the check: ${md.verified}.`}</p>
    <Toggle id="md_antibot" on={md.antibot} title="Turn on anti-bot">Off by default. Turns on the checks below</Toggle>
    <Toggle id="md_verify" on={md.verify} title="Join check">New players must type a code shown in the chat (like <Mono>/verify 4821</Mono>) within 2 minutes, or they're kicked. Each player only does this once</Toggle>
    <Toggle id="md_guests" on={!md.guests} title="Block guests">Players without a BeamMP account can't join - bots usually use guest accounts</Toggle>
    <div className="grid g2" style={{ gap: 12 }}>
      <label className="f" style={{ margin: 0 }}><span>Max players from one internet connection</span><input type="number" id="md_perip" min={0} max={20} defaultValue={md.per_ip} /><small>0 = no limit. Your home network is never limited</small></label>
      <label className="f" style={{ margin: 0 }}><span>Max new players per minute</span><input type="number" id="md_flood" min={0} max={100} defaultValue={md.join_flood} /><small>More than this pauses new joins for 2 minutes and alerts you. 0 = no limit</small></label>
    </div>
    <More>
      <p className="small muted"><b>{"Chat filter"}</b>{": "}{"Also refuses player names with links or the blocked words. 3 blocked messages in 10 minutes = 5 minute mute."}</p>
      <p className="small muted"><b>{"Player reports"}</b>{": "}{"You get an alert (dashboard, Discord, phone - whatever is set up under Notifications) with the chat just before it, and admins in the game see it too. A player can send one report a minute."}</p>
      <p className="small muted"><b>{"Vote kick"}</b>{": "}When no admin is online, players can type <Mono>/votekick name reason</Mono>. If more than half of the others type <Mono>/yes</Mono> within 90 seconds, that player is kicked and can't rejoin for 10 minutes. Admins can't be voted out, players who just joined can't vote, and nobody can start more than one vote every 5 minutes.</p>
    </More>
    <SaveRow onClick={save} />
  </Fold>);
}

/* ---------------- AFK kick (1.24): players who stand still are warned, then dropped. Every role sees the card
   (no player names in it); only admins and custom roles with "Server config" can save. */
function AfkKick() {
  const [d, again, v, dErr] = useLoad("/api/afk");
  const [when, setWhen] = useState(null);
  useEffect(() => { setWhen(null); }, [v]);
  if (!d) return <Wait err={dErr} retry={again} />;
  const w = when ?? d.when;
  const save = async () => {
    const on = chk("afk_on"), m = Number(val("afk_min")), wh = val("afk_when");
    // drops players from the server: red, and asked once (pattern 6)
    if (on && !d.on && !(await ask({ title: wh === "full" ? `Drop players who are away for ${m} minutes while the server is full?` : `Drop players who are away for ${m} minutes?`,
      text: "• They get a warning in the chat 1 minute before\n• In-game admins are never dropped\n• It's not a ban - they can join again right away", ok: "Turn it on", danger: true }))) return;
    post("/api/afk", { on, minutes: m, when: wh, reserved: chk("afk_res"), alert: chk("afk_alert") }, 5000, again);
  };
  const n = d.dropped_7d;
  return (<Fold level={3} id="config-afk" title="AFK kick" on={d.on} pill={d.on ? (d.when === "full" ? `On · ${d.minutes} min, when full` : `On · ${d.minutes} min`) : "Off"} style={FOLD} key={v}>
    <p className="small muted">{"Players who don't move their car and don't chat for a while get a warning in the chat, then leave the server, so the places on a full server go to people who want to play. It's not a ban: they can join again right away. Works right away, no restart."}</p>
    {!d.plugin && <Warn>{"The EasyServerStats plugin is missing, so this can't work. Run the installer's Update once."}</Warn>}
    {d.on && d.no_limit && <Warn>{"AFK kick waits for a full server, but this BeamMP-Server doesn't tell the plugin its player limit, so nobody is dropped. Choose \"Always\" or update BeamMP-Server on the Updates page."}</Warn>}
    <Toggle id="afk_on" on={d.on} title="Drop players who are away">{"Off by default. They get a warning in the chat 1 minute before."}</Toggle>
    <div className="grid g2" style={{ gap: 12, margin: "4px 0 8px" }}>
      <label className="f" style={{ margin: 0 }}><span>{"Away for (minutes)"}</span><input type="number" id="afk_min" min={3} max={60} defaultValue={d.minutes} /><small>{"No car movement and no chat for this long. 3 to 60 minutes."}</small></label>
      <label className="f" style={{ margin: 0 }}><span>{"When"}</span><select id="afk_when" defaultValue={d.when} onChange={e => setWhen(e.target.value)}>
        <option value="full">Only when the server is full</option><option value="always">Always</option></select>
        <small>{w === "full" ? `Only while all ${d.max} places are taken, so a new player can get in. On a server with free places nobody is dropped.`
          : "Also when there are free places. Then away players don't keep the computer awake or hold up a restart that waits for an empty server."}</small></label>
    </div>
    <Toggle id="afk_res" on={d.reserved} title="Keep people with a reserved place">{"Everyone who has a reserved place under Config → Reserved places (friends, your team, a Discord role) is never dropped. In-game admins are never dropped either."}{!d.reserved_on && <><br />{"Reserved places are off right now, so only the in-game admins are kept."}</>}</Toggle>
    <Toggle id="afk_alert" on={d.alert} title="Send an alert when someone is dropped">{"Uses the \"Moderation\" switch under Settings → Notify me about. Every drop is in the activity log either way."}</Toggle>
    <p className="small muted" style={{ margin: "4px 0 0" }}>{!n ? "Nobody was dropped in the last 7 days." : n === 1 ? "Dropped 1 player in the last 7 days." : `Dropped ${n} players in the last 7 days.`}</p>
    <More><p className="small muted">{"Players in a race, cops and robbers, a party game or a delivery job are never dropped while it runs. A player with no car counts as away too, unless they chat."}</p>
      <p className="small muted">{"Not the same as \"Remove abandoned cars\" under Cars & chat, which only removes the car."}</p>
      <p className="small muted">{"Someone with a cheat or a changed game can fake movement and stay. Nobody can use this to drop another player."}</p></More>
    <SaveRow onClick={save} />
  </Fold>);
}

/* ---------------- high-ping kick (1.27): players whose ping stays over the limit are warned, then dropped. Every
   role sees the card (no player names in it); only admins and custom roles with "Server config" can save. */
function PingKick() {
  const [d, again, v, dErr] = useLoad("/api/pingkick");
  const [secs, setSecs] = useState(null), [warns, setWarns] = useState(null);
  useEffect(() => { setSecs(null); setWarns(null); }, [v]);
  if (!d) return <Wait err={dErr} retry={again} />;
  const s = secs ?? d.secs, w = warns ?? d.warns;
  // the sum for the owner: (warnings + 1) stretches of high ping, rounded up to whole minutes
  const sv = Math.min(300, Math.max(30, Number(s) || 30)), wv = Math.min(3, Math.max(1, Number(w) || 1));
  const mins = Math.ceil((wv + 1) * sv / 60);
  const sum = mins === 1 ? "With these settings a player with high ping is dropped after about 1 minute: 1 warning, then the kick."
    : wv === 1 ? `With these settings a player with high ping is dropped after about ${mins} minutes: 1 warning, then the kick.`
    : `With these settings a player with high ping is dropped after about ${mins} minutes: ${wv} warnings, then the kick.`;
  const save = async () => {
    const on = chk("ping_on"), limit = Number(val("ping_limit")), sec = Number(val("ping_secs")), wn = Number(val("ping_warns"));
    // drops players from the server: red, and asked once (pattern 6)
    if (on && !d.on && !(await ask({ title: `Drop players whose ping stays over ${limit} ms?`,
      text: wn === 1 ? "• They get 1 warning in the chat first\n• In-game admins are never dropped\n• It's not a ban - they can join again right away"
        : `• They get ${wn} warnings in the chat first\n• In-game admins are never dropped\n• It's not a ban - they can join again right away`,
      ok: "Turn it on", danger: true }))) return;
    post("/api/pingkick", { on, limit, secs: sec, warns: wn, reserved: chk("ping_res"), alert: chk("ping_alert") }, 5000, again);
  };
  const n = d.dropped_7d;
  return (<Fold level={3} id="config-pingkick" title="High-ping kick" on={d.on} pill={d.on ? `On · ${d.limit} ms` : "Off"} style={FOLD} key={v}>
    <p className="small muted">{"Players whose ping stays too high get a warning in the chat, then leave the server, so their jumpy cars don't spoil the drive for everyone else. It's not a ban: they can join again right away. Works right away, no restart."}</p>
    {!d.plugin && <Warn>{"The EasyServerStats plugin is missing, so this can't work. Run the installer's Update once."}</Warn>}
    {d.on && d.server_lag && <Warn>{"Kicks were paused recently because many players had high ping at the same time. That usually means this server's internet is the problem, not theirs. See the Health page."}</Warn>}
    <Toggle id="ping_on" on={d.on} title="Drop players whose ping stays too high">{"Off by default. They get a warning in the chat first."}</Toggle>
    <div className="grid g2" style={{ gap: 12, margin: "4px 0 8px" }}>
      <label className="f" style={{ margin: 0 }}><span>{"Ping limit (ms)"}</span><input type="number" id="ping_limit" min={150} max={700} step={10} defaultValue={d.limit} /><small>{"150 to 700 ms. Most players on the same continent have under 150 ms."}</small></label>
      <label className="f" style={{ margin: 0 }}><span>{"For how long (seconds)"}</span><input type="number" id="ping_secs" min={30} max={300} step={10} defaultValue={d.secs} onChange={e => setSecs(e.target.value)} /><small>{"The ping must stay over the limit this long before each warning. One short jump never counts. 30 to 300 seconds."}</small></label>
      <label className="f" style={{ margin: 0 }}><span>{"Warnings before the kick"}</span><select id="ping_warns" defaultValue={String(d.warns)} onChange={e => setWarns(e.target.value)}>
        <option value="1">1</option><option value="2">2</option><option value="3">3</option></select>
        <small>{"Each warning comes after another stretch of high ping."}</small></label>
    </div>
    <Toggle id="ping_res" on={d.reserved} title="Keep people with a reserved place">{"Everyone with a reserved place under Config → Reserved places is never dropped. In-game admins are never dropped either."}{!d.reserved_on && <><br />{"Reserved places are off right now, so only the in-game admins are kept."}</>}</Toggle>
    <Toggle id="ping_alert" on={d.alert} title="Send an alert when someone is dropped">{"Uses the \"Moderation\" switch under Settings → Notify me about. Every drop is in the activity log either way."}</Toggle>
    <p className="small muted" style={{ margin: "4px 0 0" }}>{!n ? "Nobody was dropped in the last 7 days." : n === 1 ? "Dropped 1 player in the last 7 days." : `Dropped ${n} players in the last 7 days.`}</p>
    <p className="small muted" style={{ margin: "4px 0 0" }}>{sum}</p>
    <More><p className="small muted">{"The ping is the one players see in BeamMP's own player list. A player without a car has no ping, so they are never dropped by this."}</p>
      <p className="small muted">{"Only moving cars are judged, and the seconds you pick count only while the car drives. A player whose car stands still is never dropped. BeamMP reports no ping above 800 ms, so a player with a line that bad looks fine to this check while it lasts."}</p>
      <p className="small muted">{"Nothing is measured in the first 2 minutes after joining: loading the map and the first car makes the ping jump."}</p>
      <p className="small muted">{"Players in a race, cops and robbers, a party game, a delivery job or a police stop are not dropped while it runs. Their ping is measured again after it."}</p>
      <p className="small muted">{"If many players have high ping at the same time, nobody is dropped: that is the server's internet, not theirs. With only 1 or 2 players online this can't be told apart."}</p>
      <p className="small muted">{"Someone with a changed game can fake a low ping and stay. The number comes from the player's own game and connection, so a very slow game also looks like high ping."}</p></More>
    <SaveRow onClick={save} />
  </Fold>);
}

/* ---------------- cars & chat */
function CarsChat() {
  const [ex, again, v, exErr] = useLoad("/api/extras");
  const [every, setEvery] = useState(null);
  if (!ex) return <Wait err={exErr} retry={again} />;
  const ev = every ?? ex.every;
  const save = () => post("/api/extras", { clear: chk("ex_clear"), every: Number(val("ex_every")), at: val("ex_at"), warn: Number(val("ex_warn")), afk: chk("ex_afk"), afk_minutes: Number(val("ex_afkmin")),
    countdown: chk("ex_countdown"), tag: chk("ex_tag"), top: chk("ex_top"), tags: commas("ex_tags") }, 6000, () => { setEvery(null); again(); });
  return (<Fold level={3} id="config-carschat" title="Cars & chat" on={ex.clear} pill={ex.clear ? "Cleanup " + (ex.every === 24 ? "daily " + ex.at : "every " + ex.every + " h") : "Cleanup off"} style={FOLD} key={v}>
    <p className="small muted">Keeps the map tidy and adds a few chat commands. Everything here works right away - no restart, and players don't need to install anything.</p>
    {!ex.plugin && <Warn>The EasyServerStats plugin is missing on this server, so these can't work. Run the installer again once.</Warn>}
    <Toggle id="ex_clear" on={ex.clear} title="Remove all cars on a schedule">Clears wrecks and forgotten cars. Players get a countdown in the chat first, then can spawn a fresh car right away. On by default.</Toggle>
    <div className="grid g3" style={{ gap: 12, margin: "4px 0 8px" }}>
      <label className="f" style={{ margin: 0 }}><span>How often</span><select id="ex_every" defaultValue={ex.every} onChange={e => setEvery(Number(e.target.value))}>{ex.every_choices.map(n => <option key={n} value={n}>{everyText(n)}</option>)}</select><small>Busy server? Clear more often.</small></label>
      <label className="f" style={{ margin: 0 }}><span>{ev === 24 ? "At" : "Starting at"}</span><input type="time" id="ex_at" defaultValue={ex.at} style={TIME} /><small>This computer's time</small></label>
      <label className="f" style={{ margin: 0 }}><span>Countdown in chat</span><select id="ex_warn" defaultValue={ex.warn}>{ex.warn_choices.map(n => <option key={n} value={n}>{warnText(n)}</option>)}</select><small>Then reminders at 15, 10, 5, 2, 1 min, 30 s and 10…1</small></label>
    </div>
    <p className="small muted">{ex.next_clear ? <>Next cleanup: <b>{clock(ex.next_clear)}</b></> : null}</p>
    <Toggle id="ex_afk" on={ex.afk} title="Remove abandoned cars">A car that hasn't moved for the time below is removed (its owner gets a warning 1 minute before). Covers AFK players and spare cars left at intersections. Cars of players who leave are removed by BeamMP itself.</Toggle>
    <label className="f" style={{ maxWidth: 220 }}><span>After (minutes)</span><input type="number" id="ex_afkmin" min={2} max={120} defaultValue={ex.afk_minutes} /></label>
    <h4 style={{ marginTop: 16 }}>Chat commands</h4>
    <Toggle id="ex_countdown" on={ex.countdown} title="/countdown">Anyone can type <Mono>/countdown 5</Mono> for a "3… 2… 1… GO!" in the chat - for drag races and touge runs</Toggle>
    <Toggle id="ex_tag" on={ex.tag} title="/tag">Players pick a tag that shows in front of their chat messages, like <Mono>[DRIFT] Dani: anyone tandem?</Mono>. <Mono>/tag off</Mono> removes it</Toggle>
    <label className="f"><span>Tags players can choose (comma-separated)</span><input type="text" id="ex_tags" defaultValue={ex.tags.join(", ")} maxLength={300} /><small>Letters, numbers and - only, up to 12 characters each</small></label>
    <Toggle id="ex_top" on={ex.top} title="/top server records">Tracks top speed, distance driven and the longest drive without a reset. <Mono>/top</Mono> shows the leaders, <Mono>/top me</Mono> your own. Also shown on the Players page</Toggle>
    <p className="small muted">Players can type <Mono>/help</Mono> to see the commands that are on.</p>
    <SaveRow onClick={save} />
  </Fold>);
}

/* ---------------- join alerts (Discord) */
function JoinAlerts() {
  const [ja, again, v, jaErr] = useLoad("/api/joinalerts");
  if (!ja) return <Wait err={jaErr} retry={again} />;
  const save = test => post("/api/joinalerts", { enabled: chk("ja_on"), players: lines("ja_players"), mention: val("ja_mention"), address: chk("ja_addr"), test }, undefined, test ? null : again);
  return (<Fold level={3} id="config-joinalerts" title="Join alerts (Discord)" on={ja.enabled} style={FOLD} key={v}>
    <p className="small muted">Invite your friends automatically: when one of the players below joins this server, a message goes to your Discord channel ("Dani just joined - 3/8 online, come and play!"). Leave the list empty to announce everyone. When someone who isn't on the allow-list tries to join, you also get a Discord message with a one-click <b>Approve</b> link (turn on "Refused players" under Settings → Notify me about).</p>
    {!ja.discord && <Warn>Add your Discord webhook under Settings → Discord first.</Warn>}
    <Toggle id="ja_on" on={ja.enabled} title="Send join alerts">Uses your Discord webhook from Settings</Toggle>
    <label className="f"><span>Players to announce (one per line, empty = everyone)</span><textarea id="ja_players" rows={4} spellCheck={false} placeholder={"Dani\nZoli"} style={{ minHeight: 90 }} defaultValue={ja.players.join("\n")} /></label>
    <label className="f"><span>Who to ping (optional)</span><input id="ja_mention" type="text" defaultValue={ja.mention} placeholder="@here, <@123456789012345678> or <@&role id>" /><small>In Discord: Settings → Advanced → Developer Mode, then right-click a person or role → Copy ID</small></label>
    <Toggle id="ja_addr" on={ja.address} title="Include the server address">Your public IP and port, so friends can direct-connect. Only do this in a private channel.</Toggle>
    <SaveRow onClick={() => save(false)}><button type="button" className="btn" onClick={() => save(true)}>Save + send test</button></SaveRow>
  </Fold>);
}

/* ---------------- the page */
export function Config({ reload }) {
  const [page, setPage] = useState(0);
  const [d, dAgain, v, err] = useLoad("/api/config", [reload, page]);
  const [mode, setMode] = useState(() => L.store.get("es-config-mode", "form"));
  const [issues, setIssues] = useState(null);
  const [saveErr, setSaveErr] = useState(null);       // why the last Save didn't work: shown next to its button (B-3)
  const tmr = useRef(null);
  useEffect(() => { setIssues(null); setSaveErr(null); }, [v]);
  if (!d) return <PageWait err={err} retry={dAgain} />;
  const reloadPage = () => setPage(p => p + 1);
  const pick = m => { L.store.set("es-config-mode", m); setMode(m); setSaveErr(null); };
  const raw = mode === "raw";
  const basic = d.fields.filter(f => !f.advanced && f.type !== "bool"), toggles = d.fields.filter(f => !f.advanced && f.type === "bool"), adv = d.fields.filter(f => f.advanced);
  // a new port changes the firewall and what players type: red, and asked once
  const portOk = async newPort => {
    const oldPort = String(d.fields.find(f => f.key === "Port")?.value ?? "");
    if (!newPort || String(newPort) === oldPort) return true;
    return ask({ title: "Change the server port?", ok: "Change the port", danger: true,
      text: `• Server port ${oldPort} → ${newPort}\n• This computer's firewall: port ${newPort} is opened and ${oldPort} is closed\n`
        + `• Your router is NOT changed - forward port ${newPort} there yourself for internet play\n• Players who saved your server must use the new port` });
  };
  const saved = r => { setIssues(r.issues || []); setSaveErr(null); L.toast(r.note); if (r.network) setTimeout(() => L.toast(r.network, 9000), 2600); };
  const failed = e => {
    const list = (e.data && e.data.issues) || [];
    setIssues(list); setSaveErr({ msg: e.message, list: list.filter(i => i.level === "error") });
    L.toast(e.message, 7000, "error");
  };
  const saveForm = async () => {
    const fields = d.fields.map(f => { const el = $("f_" + f.section + "_" + f.key); return { section: f.section, key: f.key, value: f.type === "bool" ? el.checked : el.value }; });
    if (!(await portOk((fields.find(f => f.key === "Port") || {}).value))) return;
    try { saved(await L.api("/api/config/save", { json: { fields } })); } catch (e) { failed(e); }
  };
  const validate = async () => { try { setIssues((await L.api("/api/config/validate", { json: { raw: val("raw") } })).issues); } catch (e) {} };
  const saveRaw = async () => {
    const m2 = val("raw").match(/^\s*Port\s*=\s*(\d+)/m);
    if (!(await portOk(m2 && m2[1]))) return;
    try { saved(await L.api("/api/config/save", { json: { raw: val("raw") } })); } catch (e) { failed(e); }
  };
  const saveKey = async () => {
    try { const r = await L.api("/api/authkey", { json: { key: val("ak") } }); $("ak").value = ""; L.toast(r.note); reloadPage(); } catch (e) { L.toast(e.message, 7000, "error"); }
  };
  // the reason a Save failed, right under its button (the full list is at the top of the page too)
  const saveErrBox = saveErr && <div role="alert" style={{ marginTop: 10 }}>
    <p className="small" style={{ margin: "0 0 6px", color: "var(--crit-ink)", fontWeight: 550 }}>{saveErr.msg}</p>
    {saveErr.list.map((i, k) => <Issue key={k} i={i} showLine={raw} />)}</div>;
  return (<>
    <div className="row"><div><h1>Server config</h1><p className="sub">Change settings without touching files. Everything is checked before saving.</p></div><span className="spacer" />
      <div className="seg"><button type="button" className={!raw ? "on" : ""} aria-pressed={!raw} onClick={() => pick("form")}>Simple</button><button type="button" className={raw ? "on" : ""} aria-pressed={raw} onClick={() => pick("raw")}>Text file</button></div></div>
    <div><Issues list={issues || d.issues} showLine={raw} /></div>
    <div className={raw ? "hidden" : ""} key={"f" + v}>
      <div className="grid g2" style={{ marginTop: 12 }}>
        <div><div className="card"><h2>Basics</h2>{basic.map(f => <Field key={f.key} f={f} maps={d.maps} />)}</div><ListPreview d={d} /></div>
        <div className="grid" style={{ alignContent: "start" }}>
          <div className="card"><h2>Options</h2>{toggles.map(f => <Field key={f.key} f={f} maps={d.maps} />)}</div>
          {S().SESSION.authkey_from_panel ? <div className="card"><h2>AuthKey</h2><p className="small muted">Your AuthKey is set in the hosting panel.</p></div>
            : <div className="card"><h2>AuthKey</h2><p className="small muted">{d.has_authkey ? (S().SESSION.container ? "✓ An AuthKey is saved. Paste a new one to replace it." : "✓ An AuthKey is saved (encrypted). Paste a new one to replace it.") : "No AuthKey yet. Get one free at keymaster.beammp.com (Keys → +)."}</p>
            <div className="row"><input type="password" id="ak" placeholder="Paste AuthKey" autoComplete="off" /><button type="button" className="btn" onClick={saveKey}>Save key</button></div></div>}
          <details className="card"><summary><b>Advanced</b></summary><div style={{ marginTop: 14 }}>{adv.map(f => <Field key={f.key} f={f} maps={d.maps} />)}</div></details>
        </div>
      </div>
      <SaveRow onClick={saveForm} />
      {!raw && saveErrBox}
    </div>
    {/* the text file comes right under the switch, in place of the form and the cards (B-1) */}
    <div className={raw ? "" : "hidden"} style={{ marginTop: 12 }} key={"r" + v}>
      <div className="card"><textarea id="raw" spellCheck={false} defaultValue={d.raw} onInput={() => { clearTimeout(tmr.current); tmr.current = setTimeout(validate, 500); }} />
        <div className="row" style={{ marginTop: 12, gap: 8, flexWrap: "wrap" }}><button type="button" className="btn primary" onClick={saveRaw}>Save</button><button type="button" className="btn" onClick={validate}>Check</button><span className="muted small">Your AuthKey isn't shown here - it's stored encrypted.</span></div>
        {raw && saveErrBox}</div>
    </div>
    {/* the cards, in groups, folded closed (B-2, V-5); each card saves only itself */}
    <div className={raw ? "hidden" : ""} key={"c" + page + ":" + reload}>
      <p className="small muted" style={{ margin: "26px 0 0" }}>{"The cards below each have their own Save button. Save saves only that card."}</p>
      <Group title="One-click setups" />
      <ServerStyles reloadPage={reloadPage} />
      <Templates reloadPage={reloadPage} />
      <Presets reloadPage={reloadPage} />
      <Group title="Joining the server" />
      <WhoCanJoin />
      <DiscordOnly />
      <ReservedPlaces />
      <Group title="Rules and moderation" />
      <ServerRules />{/* 1.24.0 rules and ban appeals */}
      <Moderation />
      <AfkKick />{/* AFK kick (1.24) */}
      <PingKick />{/* high-ping kick (1.27) */}
      <Group title="Cars" />
      <CarsChat />
      <VehicleRules />
      <Tools />
      <Group title="Maps and time of day" />
      <MapVote />
      <Rotation />
      <DayNight />
      <Group title="Chat and Discord" />
      <Messages />
      <Timed />
      <JoinAlerts />
      <Group title="Schedules" />
      <Events />
      <Restarts />
      <Group title="History" />
      <History reloadPage={reloadPage} />
    </div>
  </>);
}
