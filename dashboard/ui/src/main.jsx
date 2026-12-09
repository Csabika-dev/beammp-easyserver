import { createRoot } from "react-dom/client";
import { App } from "./app.jsx";
import * as L from "./legacy.js";

// 1.26: draw "Loading…" at once and fetch side by side. The login state is asked for while the language
// files come; a saved language is fetched together with the language list (not one after the other).
const session = L.api("/api/session");
session.catch(() => {});                  // App shows the error; this only stops an "unhandled" warning
const ready = (async () => {
  try {
    const saved = L.store.get("es-lang", "");
    if (saved && saved !== "en" && /^[a-z]{2,3}(-[a-z0-9]{2,4})?$/i.test(saved)) {
      await Promise.all([L.loadLangList(), L.loadLang(saved)]);
      if (L.pickLang() === saved) return;   // still a language the dashboard has
    } else await L.loadLangList();
    await L.loadLang(L.pickLang());
  } catch (e) {}
})();
createRoot(document.getElementById("root")).render(<App firstSession={session} ready={ready} />);
if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("/sw.js").catch(() => {});
