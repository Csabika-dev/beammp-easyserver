import { Features } from "./Features.jsx";
import { Guide, Guides } from "./Guides.jsx";
import { Help } from "./Help.jsx";
import { Home } from "./Home.jsx";
import { Modpacks } from "./Modpacks.jsx";
import { Privacy } from "./Privacy.jsx";

// Titles and descriptions come from the language files (meta.home, meta.features, meta.modpacks, meta.help, meta.privacy).
export const PAGES = [
  { id: "home", file: "index.html", Page: Home },
  { id: "features", file: "features.html", Page: Features },
  { id: "modpacks", file: "modpacks.html", Page: Modpacks },
  { id: "help", file: "help.html", Page: Help },
  { id: "privacy", file: "privacy.html", Page: Privacy },
];
// English only: the list of fix guides, and the page that shows one guide (one file each, see guides.js).
export const GUIDE_PAGES = { guides: Guides, guide: Guide };
