// 1.27 Send feedback: the plain parts of the dialog in feedback.jsx (no React, nothing drawn). The texts made here
// go to GitHub or into an e-mail for the EasyServer team, so they stay English on purpose: this is a .js file, which
// tools/i18n.py does not read (it reads the .jsx files). Nothing here connects anywhere: it only builds text and links.

export const ISSUES_URL = "https://github.com/Csabika-dev/beammp-easyserver/issues/new";
export const SECURITY_URL = "https://github.com/Csabika-dev/beammp-easyserver/security/advisories/new";
export const MSG_MAX = 3000;          // characters in the message
export const MIN_CHARS = 10;          // the send buttons stay off below this
export const GITHUB_MAX = 4000;       // characters in the GitHub link (a logged-out user's link grows on the login page)
export const MAIL_MAX = 1800;         // characters in the mailto: link (some mail programs stop near 2000)

// The text an error card fills in is not the user's own words: addresses, e-mail and user folders come out first.
export function quickScrub(text) {
  return String(text ?? "")
    .replace(/[\p{L}\p{N}._%+-]+@[\p{L}\p{N}-]+(?:\.[\p{L}\p{N}-]+)*\.\p{L}{2,}/gu, "[e-mail]")
    // also at the end of a sentence ("from 10.0.0.5.") and after dots ("...10.0.0.5"); no lookbehind (older Safari)
    .replace(/(^|[^\d.]|[^\d]\.)\d{1,3}(?:\.\d{1,3}){3}(?!\d|\.\d)/g, "$1[ip]")
    .replace(/([A-Za-z]:(?:\\|\/)+(?:Users|Documents and Settings)(?:\\|\/)+)[^\\/\r\n"'<>|*?:]+/gi, "$1[user]")
    .replace(/(\/(?:home|Users)\/)(?:[^/\r\n"'<>:]+(?=[/"'<>\r\n]|$)|[^/\s"'<>:]+)/g, "$1[user]");
}

// For GitHub the report goes inside a code block, so Markdown, links and @mentions in a log line do nothing there.
// A run of three or more backticks inside would end the block early, so it becomes '''.
export const fence = report => "```text\n" + String(report).replace(/`{3,}/g, "'''") + "\n```";

// The report text: the ticked sections, each under its id (the dialog shows the same text, and the user can edit it).
export const joinReport = (sections, ticks) => sections.filter(s => ticks[s.id] !== false && s.text)
  .map(s => "-- " + s.id + " --\n" + s.text).join("\n\n");

// "Version and system" for accounts that may not get the full report: only what the browser already knows.
export function shortReport(ses, lang, failed) {
  const sys = (ses.platform || "unknown") + (ses.mac ? " on a Mac" : "") + (ses.container ? ", " + ses.container : "");
  const out = [{ id: "about", text: ["EasyServer " + (ses.version || "unknown"), "System: " + sys, "Dashboard language: " + (lang || "en")].join("\n") }];
  if (failed && failed.length) out.push({ id: "health", text: failed.map(t => "[FAIL] " + t).join("\n") });
  return out;
}

const titleOf = (prefix, message) => prefix + String(message).replace(/\s+/g, " ").trim().slice(0, 60);

// The new-issue link. kind "idea": the idea form (the report, if any, goes at the end of the message box); otherwise
// the bug form, with what / version / report. No "labels": a user without rights to set them would get a 404.
// bare: only the title (the message itself is too long for a link, so the user pastes it).
export function githubLink({ kind, message, version, report, bare = false }) {
  const p = new URLSearchParams();
  const title = titleOf("Feedback: ", message);
  if (kind === "idea") {
    p.set("template", "feature_request.yml");
    p.set("title", title);
    if (!bare) p.set("problem", report ? message + "\n\n" + fence(report) : message);
  } else {
    p.set("template", "bug_report.yml");
    p.set("title", title);
    if (!bare) p.set("what", message);
    p.set("version", version || "");
    if (report && !bare) p.set("report", fence(report));
  }
  return ISSUES_URL + "?" + p.toString();
}

// The mail link: encodeURIComponent (URLSearchParams writes a space as "+", which some mail programs show). Plain text.
export function mailLink({ address, kind, message, version, report, bare = false }) {
  const subject = titleOf(kind === "idea" ? "EasyServer idea: " : "EasyServer problem: ", message);
  const body = bare ? "" : message + (report ? "\n\n" + report : "\n\nEasyServer " + (version || "unknown"));
  return "mailto:" + address + "?subject=" + encodeURIComponent(subject) + (body ? "&body=" + encodeURIComponent(body) : "");
}

// The text "Copy text" gives (and the two-step flow copies): the message, then the report.
export const plainText = (message, report) => message + (report ? "\n\n" + report : "");
// "Copy text": the report in the code block too, as it is pasted into a forum or Discord, where Markdown, links and
// @mentions in a log line would work otherwise (review)
export const copiedText = (message, report) => plainText(message, report ? fence(report) : "");

// How to send it: "direct" (one link with everything), "report" (copy the report, then a link with the message
// only) or "all" (even the message is too long for a link: copy everything, then a link with the title only).
// make(report, bare) builds the link.
export function sendPlan(make, max, report) {
  if (make(report, false).length <= max) return "direct";
  if (report && make("", false).length <= max) return "report";
  return "all";
}
