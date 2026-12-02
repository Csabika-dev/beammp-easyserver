import { useRef, useState } from "react";
import { useSite } from "./i18n.jsx";
import { Footer, Nav, Words } from "./shared.jsx";
import { MAX_IDS, packCode } from "./packcode.js";

// The Mod packs page. The lists come from dashboard/modpacks.json through build.mjs (Site context
// "packs"). Every pack text is untrusted (copied from beamng.com): it is only ever put on the page as
// React text, never through Md or as HTML, and never into <title> or <meta>. Links are built from
// the id, so they can only point at beamng.com. Nothing is fetched from beamng.com.
const PAGE = id => `https://www.beamng.com/resources/${id}/`;
const fill = (s, k, v) => s.replace("{" + k + "}", () => String(v));    // a function: "$" in v stays as it is
// Sizes ("mb", whole MB on the day the list was made): MB below 1 GB, GB with one decimal above,
// like the dashboard. A total with a mod of unknown size says "at least".
const okMb = v => Number.isInteger(v) && v > 0;
const size = (m, mb) => mb > 1024 ? fill(m.gb, "n", (mb / 1024).toFixed(1)) : fill(m.mb, "n", mb);
const sizeOf = list => list.reduce((a, x) => [a[0] + (okMb(x.mb) ? x.mb : 0), a[1] && okMb(x.mb)], [0, true]);

// Copies a code; if the clipboard is blocked, selects it so Ctrl+C works. before() can make the
// text visible first (opens "Show the code").
function CopyButton({ text, target, label, before }) {
  const { t } = useSite();
  const [state, setState] = useState("idle");
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setState("done"); }
    catch {
      before?.();
      const el = target.current;
      if (el?.select) { el.focus(); el.select(); }
      else if (el) { const r = document.createRange(); r.selectNodeContents(el); const s = getSelection(); s.removeAllRanges(); s.addRange(r); }
      setState("select");
    }
    setTimeout(() => setState("idle"), 1800);
  };
  return (
    <button type="button" className={"btn small js-only" + (state === "done" ? " done" : "")} onClick={copy} aria-live="polite">
      {state === "done" ? t.modpacks.copied : state === "select" ? t.common.pressCtrlC : label}
    </button>
  );
}

function Pack({ p, picked, full, toggle }) {
  const { t } = useSite();
  const m = t.modpacks;
  const show = useRef(null), code = useRef(null);
  const inPack = p.mods.reduce((n, x) => n + (picked.has(x.id) ? 1 : 0), 0);
  const [mb, all] = sizeOf(p.mods);
  // Maps are big, so a map pack says its size first ("about 4.1 GB · 14 maps").
  const maps = p.kind === "maps";
  const count = mb > 0 ? fill(fill(maps ? (all ? m.mapsAbout : m.mapsAtLeast) : (all ? m.modsAbout : m.modsAtLeast), "n", p.mods.length), "size", size(m, mb))
    : fill(maps ? m.maps : m.mods, "n", p.mods.length);
  return (
    <details className={"mp-pack" + (maps ? " mp-maps" : "")} id={"pack-" + p.id}>
      <summary>
        <span className="mp-name">{p.name}</span>
        <span className="mp-tag">{p.theme}</span>
        {maps && <span className="mp-kind">{m.kindMaps}</span>}
        <span className="mp-count">{count}{inPack > 0 && <b className="js-only"> · {inPack} ✓</b>}</span>
      </summary>
      <div className="mp-body">
        <p className="mp-desc">{p.desc}</p>
        <div className="mp-code">
          <CopyButton text={p.code} target={code} label={m.copyCode} before={() => { if (show.current) show.current.open = true; }} />
          <details ref={show}>
            <summary>{m.showCode}</summary>
            <code ref={code} translate="no">{p.code}</code>
          </details>
        </div>
        <ol className="mp-mods" aria-label={p.name}>
          {p.mods.map(x => {
            const on = picked.has(x.id);
            return (
              <li key={x.id}>
                <label>
                  <input className="js-only" type="checkbox" checked={on} disabled={full && !on} onChange={() => toggle(x.id)} />
                  <span className="mp-title">{x.title}</span>
                  {okMb(x.mb) && <span className="mp-size">{size(m, x.mb)}</span>}
                </label>
                <span className="mp-meta">
                  {x.author && <span>{fill(m.by, "author", x.author)}</span>}
                  {x.note && <span>{x.note}</span>}
                </span>
                <a className="mp-link" href={PAGE(x.id)} target="_blank" rel="noopener noreferrer" title={m.openTitle}
                  aria-label={x.title + " - " + m.openTitle}>{m.openOnSite}<span aria-hidden="true"> ↗</span></a>
              </li>
            );
          })}
        </ol>
      </div>
    </details>
  );
}

export function Modpacks() {
  const { t, packs: data } = useSite();
  const m = t.modpacks;
  const packs = data?.packs || [];
  // All / Cars / Maps, only when there are both kinds. JS only: without JS every pack shows. Not saved.
  const [kind, setKind] = useState("all");
  const kindOf = p => p.kind === "maps" ? "maps" : "cars";
  const both = packs.some(p => kindOf(p) === "maps") && packs.some(p => kindOf(p) === "cars");
  const shown = both && kind !== "all" ? packs.filter(p => kindOf(p) === kind) : packs;
  // Ticks are by id, so the same mod is ticked in every pack it is in. Not saved anywhere.
  const [picked, setPicked] = useState(() => new Set());
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const box = useRef(null);
  const gen = useRef(0);          // bumped on every tick change: a code still being made for old ticks is dropped
  const full = picked.size >= MAX_IDS;
  const sizes = new Map(packs.flatMap(p => p.mods.map(x => [x.id, x])));   // the same mod in two packs counts once
  const [pickedMb, pickedAll] = sizeOf([...picked].map(id => sizes.get(id) || {}));
  const toggle = id => {
    setPicked(s => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id); else if (n.size < MAX_IDS) n.add(id);
      return n;
    });
    gen.current++;
    setCode("");                  // a code for other ticks is never left showing
  };
  const clear = () => { gen.current++; setPicked(new Set()); setCode(""); };
  const make = async () => {
    setBusy(true);
    const g = gen.current;
    try {
      const c = await packCode([...picked].sort((a, b) => a - b));
      if (g !== gen.current) return;   // the ticks changed while it was made
      setCode(c);
      requestAnimationFrame(() => { box.current?.focus(); box.current?.select(); });
    } finally { setBusy(false); }
  };
  return (
    <>
      <Nav page="modpacks" />
      <main className="wrap mp">
        <header className="help-head">
          <h1 className="hop"><Words text={m.h1} /></h1>
          <span className="lane" aria-hidden="true" />
          <p>{m.lead}</p>
        </header>

        <aside className="mp-what" aria-labelledby="mp-what">
          <h2 id="mp-what">{m.whatTitle}</h2>
          <ul>{m.what.map((s, i) => <li key={i}>{s}</li>)}</ul>
          <p className="nojs-only">{m.noJs}</p>
        </aside>

        <div className="mp-work">
          {both && (
            <div className="mp-filter js-only" role="group" aria-label={m.filterLabel}>
              {[["all", m.filterAll], ["cars", m.filterCars], ["maps", m.filterMaps]].map(([k, label]) => (
                <button key={k} type="button" className={"btn small" + (kind === k ? " go" : "")} aria-pressed={kind === k}
                  onClick={() => setKind(k)}>{label}</button>
              ))}
            </div>
          )}
          <section className="mp-packs" aria-label={m.packsLabel}>
            {shown.map(p => <Pack key={p.id} p={p} picked={picked} full={full} toggle={toggle} />)}
            {(data?.updatedLabel || packs.length > 0) && (
              <p className="mp-small">{data?.updatedLabel ? fill(m.updated, "date", data.updatedLabel) + " " : ""}{m.credit}{" "}
                {data?.updatedLabel ? fill(m.sizesFrom, "date", data.updatedLabel) : m.sizesNoDate}</p>
            )}
          </section>

          <section className="mp-builder js-only" aria-labelledby="mp-builder">
            <h2 id="mp-builder">{m.builderTitle}</h2>
            <p>{m.builderLead}</p>
          </section>
          <div className={"mp-bar js-only" + (picked.size ? " live" : "")}>
            <span className="mp-picked" aria-live="polite">{fill(m.picked, "n", picked.size)}
              {picked.size > 0 && pickedMb > 0 && <span className="mp-total">{" · " + fill(pickedAll ? m.pickedAbout : m.pickedAtLeast, "size", size(m, pickedMb))}</span>}</span>
            <span className="btns">
              <button type="button" className="btn small go" onClick={make} disabled={!picked.size || busy}>{m.make}</button>
              <button type="button" className="btn small" onClick={clear} disabled={!picked.size}>{m.clear}</button>
            </span>
          </div>
          <p className="mp-join js-only">{m.joinNote}</p>
          <div className="mp-result js-only">
            {full && <p className="mp-limit" role="status">{m.limit}</p>}
            {code && (
              <div className="mp-out">
                <textarea ref={box} readOnly rows={3} value={code} aria-label={m.codeLabel} spellCheck="false" translate="no" />
                <CopyButton text={code} target={box} label={m.copy} />
              </div>
            )}
          </div>
        </div>
      </main>
      <Footer />
    </>
  );
}
