import { Blocks, Md, useSite } from "./i18n.jsx";
import { ASK, DownloadButton, Footer, GH, Nav, Words } from "./shared.jsx";
import { demoHref } from "./Home.jsx";

// The fix guides. English only; the text comes from guides.js through build.mjs ("data"),
// so site.js, which every page loads, stays small.
export function Guides() {
  const { data } = useSite();
  return (
    <>
      <Nav page="guides" />
      <main className="wrap">
        <header className="help-head">
          <h1 className="hop"><Words text="Fix your BeamMP server" /></h1>
          <span className="lane" aria-hidden="true" />
          <p>Pick what goes wrong. These guides work for every BeamMP server, also without EasyServer.</p>
        </header>
        <ul className="guide-list">
          {data.list.map(g => <li key={g.file}><a href={g.file}><b>{g.short}</b><span>{g.description}</span></a></li>)}
        </ul>
        <div className="closing">
          <h2>Your problem isn't here?</h2>
          <p>Look through the <a href="help.html">common questions</a>, or ask on GitHub.</p>
          <div className="btns"><a className="btn go" href={ASK}>Ask a question</a></div>
        </div>
      </main>
      <Footer />
    </>
  );
}

export function Guide() {
  const { data, root } = useSite();
  const g = data.guide;
  return (
    <>
      <Nav page="guides" />
      <main className="wrap">
        <header className="help-head guide-head">
          <p className="guide-back"><a href="guides.html">All fix guides</a></p>
          <h1><Words text={g.title} /></h1>
          <span className="lane" aria-hidden="true" />
          <p>{g.lead}</p>
        </header>
        <div className="legal guide">
          {g.sections.map(([id, title, blocks]) => (
            <section key={id} id={id}><h2>{title}</h2><div><Blocks blocks={blocks} /></div></section>
          ))}
          <section id="easyserver" className="guide-easy">
            <h2>The quick way with EasyServer</h2>
            <div>
              <p>EasyServer is a free, open source installer and dashboard for BeamMP servers. We make it, so this part is about our own tool.</p>
              <p><Md s={g.easy} /></p>
              <div className="btns">
                <DownloadButton home="./" />
                <a className="btn" href={demoHref(root, "en")} data-goatcounter-click={"guide-demo-" + g.id}>Try the demo</a>
              </div>
              <p>Already run a BeamMP server? EasyServer can <a href="help.html#import-server">take it over</a> with its settings and mods.</p>
            </div>
          </section>
          <section id="more"><h2>More fixes</h2>
            <div><ul>{data.list.filter(x => x.file !== g.file).map(x => <li key={x.file}><a href={x.file}>{x.short}</a></li>)}</ul></div>
          </section>
          <section id="sources"><h2>Sources</h2>
            <div><ul>{g.sources.map(([name, href]) => <li key={href}><a href={href}>{name}</a></li>)}</ul>
            <p>Found a mistake? <a href={GH + "/issues/new/choose"}>Tell us on GitHub</a>.</p></div>
          </section>
        </div>
      </main>
      <Footer />
    </>
  );
}
