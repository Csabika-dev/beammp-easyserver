import { renderToString } from "react-dom/server";
import { LANGS, Site, textFor } from "./i18n.jsx";
import { GUIDES } from "./guides.js";
import { GUIDE_PAGES, PAGES } from "./pages.jsx";

export { PAGES, LANGS, GUIDES, textFor };
// The fix guides (English only). data: { list, guide? } from build.mjs.
export function renderGuide(id, file, data) {
  const Page = GUIDE_PAGES[id];
  return renderToString(<Site.Provider value={{ lang: "en", root: "", file, t: textFor("en"), packs: null, data, enOnly: true }}><Page /></Site.Provider>);
}
// packs: the mod pack lists (only for the Mod packs page, from build.mjs), else null.
export function renderPage(id, lang, packs = null) {
  const { Page, file } = PAGES.find(p => p.id === id);
  const root = lang === "en" ? "" : "../";
  return renderToString(<Site.Provider value={{ lang, root, file, t: textFor(lang), packs }}><Page /></Site.Provider>);
}
