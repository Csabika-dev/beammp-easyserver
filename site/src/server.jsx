import { renderToString } from "react-dom/server";
import { LANGS, Site, textFor } from "./i18n.jsx";
import { PAGES } from "./pages.jsx";

export { PAGES, LANGS, textFor };
// packs: the mod pack lists (only for the Mod packs page, from build.mjs), else null.
export function renderPage(id, lang, packs = null) {
  const { Page, file } = PAGES.find(p => p.id === id);
  const root = lang === "en" ? "" : "../";
  return renderToString(<Site.Provider value={{ lang, root, file, t: textFor(lang), packs }}><Page /></Site.Provider>);
}
