// 1.27 Send feedback / report a problem: one dialog, opened from the Health page, the health report, every error card
// (Oops), quick search and the first-time checklist. The dashboard server sends nothing: the user's own browser opens
// a new GitHub issue or the mail program with the text filled in, and the user presses send there. The user sees the
// whole report and can change or untick any part of it first. Links are real <a> links (never window.open or a form:
// pop-up blockers, the Android app and the page's form-action 'none' all agree with links).
import { useEffect, useId, useRef, useState } from "react";
import * as L from "./legacy.js";
import { Dialog, DialogButtons, Oops, SkelLines, openDialog } from "./ui.jsx";
import { GITHUB_MAX, MAIL_MAX, MIN_CHARS, MSG_MAX, SECURITY_URL, githubLink, joinReport, mailLink, plainText,
  copiedText, quickScrub, sendPlan, shortReport, fence } from "./feedback-core.js";

// The address that receives feedback by e-mail. Empty until the owner names it: then the "Send by e-mail" button is
// not shown, and the dialog offers "Open on GitHub" and "Copy text".
export const FEEDBACK_MAIL = "";

const NEW_TAB = { target: "_blank", rel: "noopener noreferrer" };
const WAY_KEY = "es-feedback-way";      // "github" or "mail": the button used last is drawn as the main one
// the section labels, by the id the server sends (the server sends no titles)
const LABELS = { about: "Version and system", features: "Features that are on", health: "Health warnings", errors: "Recent error lines" };
const ALL_ON = { about: true, features: true, health: true, errors: true };

// the message and the choice are kept until the page reloads (in memory only), so closing by mistake loses nothing
let kept = { kind: "bug", message: "" };

// May this account ask for the full report? The same accounts as the diagnostic report: the owner, admins, and
// custom roles with "Dashboard settings". The server decides (403 for an admin limited to some servers).
function mayAskFull() {
  const ses = L.state().SESSION;
  if (!ses || !ses.logged_in) return false;
  const r = L.myRole();
  if (r && r.perms) return r.perms.includes("settings");
  const role = r ? r.role : ses.role || "owner";
  return role === "owner" || role === "admin";
}

function FeedbackDialog({ o, done, back }) {
  const ses = L.state().SESSION || {};
  const [kind, setKind] = useState(o.kind || kept.kind);
  const [msg, setMsg] = useState(o.message !== undefined ? quickScrub(o.message).slice(0, MSG_MAX) : kept.message);
  useEffect(() => { kept = { kind, message: msg }; }, [kind, msg]);
  const [withReport, setWithReport] = useState((o.kind || kept.kind) !== "idea");
  const short = () => shortReport(ses, L.state().LANG, o.failed);
  const [rep, setRep] = useState(() => ({ full: mayAskFull(), sections: mayAskFull() ? null : short(), err: "" }));
  const [ticks, setTicks] = useState(ALL_ON);
  const [text, setText] = useState(""), [edited, setEdited] = useState(false), [note, setNote] = useState("");
  const [copied, setCopied] = useState({});            // the two-step flow: the report was copied for this way
  const reportBox = useRef(null), msgBox = useRef(null);
  const ids = { kind: useId(), msg: useId(), count: useId(), rep: useId() };

  const load = async () => {
    setRep(r => ({ ...r, err: "" }));
    try {
      const d = await L.api("/api/feedback/report");
      setRep({ full: true, sections: Array.isArray(d.sections) ? d.sections : short(), err: "" });
    } catch (e) {
      if (e.status === 403) setRep({ full: false, sections: short(), err: "" });     // quietly the short version
      else setRep(r => ({ ...r, err: e.message }));
    }
  };
  useEffect(() => { if (rep.full) load(); }, []);
  // the report text is rebuilt from the ticked parts; the user's own changes to it are replaced (and told so)
  useEffect(() => {
    if (!rep.sections) return;
    setText(joinReport(rep.sections, ticks));
    if (edited) setNote("Your changes to the report were replaced.");
    setEdited(false);
  }, [rep.sections, ticks]);
  useEffect(() => { setCopied({}); }, [text, withReport, kind, msg]);    // what was copied is no longer what is shown

  const ready = msg.trim().length >= MIN_CHARS;
  const report = withReport && rep.sections ? text.trim() : "";
  const message = msg.trim(), version = ses.version || "";
  const way = L.store.get(WAY_KEY, "github") === "mail" && FEEDBACK_MAIL ? "mail" : "github";
  const gh = (r, bare) => githubLink({ kind, message, version, report: r, bare });
  const ml = (r, bare) => mailLink({ address: FEEDBACK_MAIL, kind, message, version, report: r, bare });
  const ghPlan = sendPlan(gh, GITHUB_MAX, report), mlPlan = FEEDBACK_MAIL ? sendPlan(ml, MAIL_MAX, report) : "direct";

  const opened = w => {
    L.store.set(WAY_KEY, w);
    L.toast(w === "github" ? "GitHub opened in a new tab. Check the text, pick your system, then press Create."
      : "Your mail program should open now. If nothing happens, use Copy text.", 8000);
  };
  const copyAll = async () => {
    if (await L.copyText(copiedText(message, report))) L.toast("Copied.");
    else L.toast("Select the text and press Ctrl+C.", 6000);
  };
  // step 1 of the two-step flow: copy what doesn't fit into the link
  const copyFirst = async (w, mode) => {
    const r = w === "github" && report ? fence(report) : report;
    const what = mode === "report" ? r : plainText(message, r);
    if (await L.copyText(what)) L.toast(mode === "report" ? "The report is copied." : "The text is copied.");
    else {
      const box = mode === "report" ? reportBox.current : msgBox.current;
      if (box) { box.focus(); box.select(); }
      L.toast(mode === "report" ? "Copy the report first: select it and press Ctrl+C." : "Copy the text first: select it and press Ctrl+C.", 8000);
    }
    setCopied(c => ({ ...c, [w]: true }));
  };

  // one way to send: a link, or (too long) "Copy" first and then the link with less in it
  // (a plain function, not a component: the buttons are not drawn anew on every key press, so the focus stays)
  const sendWay = ({ w, label, hint, mode, make }) => {
    const main = w === way;
    const cls = "btn" + (main ? " primary" : "");
    if (!ready) return <div className="fb-way" key={w}><button type="button" className={cls} disabled>{label}</button><small className="muted">{hint}</small></div>;
    if (mode !== "direct" && !copied[w]) return <div className="fb-way" key={w}>
      <button type="button" className={cls} onClick={() => copyFirst(w, mode)}>{mode === "report" ? "Copy the report" : "Copy the text"}</button>
      <small className="muted">{hint}</small></div>;
    const href = mode === "direct" ? make(report, false) : mode === "report" ? make("", false) : make("", true);
    return <div className="fb-way" key={w}>
      <a className={cls} href={href} {...(w === "github" ? NEW_TAB : {})} onClick={() => opened(w)}>{label}</a>
      {mode !== "direct" ? <small>{mode === "report" ? "Paste the report into the Diagnostic report box (GitHub) or into the mail with Ctrl+V."
        : "Paste the text into the form or the mail with Ctrl+V."}</small> : <small className="muted">{hint}</small>}</div>;
  };

  const shown = (rep.sections || []).filter(s => LABELS[s.id]);
  return <Dialog title="Send feedback or report a problem" onClose={() => done(null)} back={back} className="fb-dialog" width="min(640px, 100%)">
    <fieldset className="dlg-choice"><legend id={ids.kind}>What is it?</legend>
      {[["bug", "Something doesn't work"], ["idea", "An idea, or something I miss"]].map(([k, t]) =>
        <label key={k} className="dlg-opt"><input type="radio" name={ids.kind} checked={kind === k} data-autofocus={kind === k ? "" : undefined}
          onChange={() => { setKind(k); setWithReport(k !== "idea"); }} /><span><b>{t}</b></span></label>)}
    </fieldset>
    <label className="f" htmlFor={ids.msg}><span>What happened, or what do you miss?</span>
      <textarea id={ids.msg} ref={msgBox} rows={6} maxLength={MSG_MAX} value={msg} placeholder="I clicked Restart on the Overview page and…"
        aria-describedby={ids.count} onChange={e => setMsg(e.target.value.slice(0, MSG_MAX))} />
      <small id={ids.count}><span className="muted">{`${msg.length} of 3000`}</span>{" "}Please don't paste passwords, keys or addresses.</small>
      {!ready && <small className="muted">Write a few words first.</small>}
    </label>

    <label className="toggle" style={{ marginTop: 12 }}><input type="checkbox" checked={withReport} onChange={e => setWithReport(e.target.checked)} />
      <span><b>Add a short report</b><small>Version, system, which features are on, health warnings and recent error lines. Keys, passwords, addresses, player names and your computer's user name are taken out.</small></span></label>
    {withReport && <div className="fb-report">
      {rep.err ? <Oops inline noReport err={rep.err} retry={load} title="The report couldn't load" />
        : !rep.sections ? <SkelLines lines={4} style={{ margin: "8px 0" }} />
        : <>
          <div className="fb-parts">{shown.map(s => <label key={s.id} className="toggle"><input type="checkbox" checked={ticks[s.id] !== false}
            onChange={e => setTicks(t => ({ ...t, [s.id]: e.target.checked }))} /><span><b>{LABELS[s.id]}</b></span></label>)}</div>
          {!rep.full && <p className="small muted" style={{ margin: "4px 0" }}>Only the owner and admins can add the full report.</p>}
          <label className="f" htmlFor={ids.rep}><span>This is the whole report. You can change or delete anything in it.</span>
            <textarea id={ids.rep} ref={reportBox} className="fb-text" rows={10} spellCheck={false} value={text}
              onChange={e => { setText(e.target.value); setEdited(true); setNote(""); }} /></label>
          {note && <p className="small" role="status" style={{ margin: "4px 0 0" }}>{note}</p>}
        </>}
    </div>}

    <DialogButtons>
      <div className="fb-send">
        {sendWay({ w: "github", label: "Open on GitHub", mode: ghPlan, make: gh,
          hint: <>{"Needs a free GitHub account. "}<b>Everything you post there is public.</b></> })}
        {FEEDBACK_MAIL ? sendWay({ w: "mail", label: "Send by e-mail", mode: mlPlan, make: ml, hint: "Opens your mail program. Only the EasyServer team reads it." }) : null}
        <div className="fb-way"><button type="button" className="btn ghost" disabled={!ready} onClick={copyAll}>Copy text</button></div>
        <div className="fb-way fb-close"><button type="button" className="btn ghost" onClick={() => done(null)}>Close</button></div>
      </div>
    </DialogButtons>
    <p className="small muted" style={{ margin: "12px 0 0" }}>EasyServer itself sends nothing. Your browser opens the page, and GitHub gets the text then. It becomes public only when you press send there.</p>
    <p className="small" style={{ margin: "6px 0 0" }}>{"Found a security problem? Please don't post it publicly."}{" "}<a href={SECURITY_URL} {...NEW_TAB}>Report it privately</a></p>
  </Dialog>;
}

// openFeedback({ kind: "bug" | "idea", message, failed }): message is filled in (from an error card: cleaned by
// quickScrub first, as it isn't the user's own words); failed: titles of failed health checks.
export function openFeedback(o = {}) {
  return openDialog((done, back) => <FeedbackDialog o={o || {}} done={done} back={back} />);
}
L.dialogs.feedback = openFeedback;
