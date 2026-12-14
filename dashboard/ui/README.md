# Dashboard page

`dashboard/webui.html` (the page the dashboard serves) is built from this folder:

- `src/app.jsx`: the React app: logging in, the frame around every page (menu, server picker,
  theme, language, security alerts) and the Overview page
- the other pages, also React: `src/pages.jsx` (Servers, Updates, Logs, Notifications),
  `src/health.jsx` (with the feedback dialog in `src/feedback.jsx` and `src/feedback-core.js`), `src/players.jsx`, `src/mods.jsx` (ready-made mod packs in `src/modpacks.jsx`), `src/config.jsx` (server styles in `src/serverstyles.jsx`), `src/games.jsx`, `src/extras.jsx` (lap times, player profiles, graphs, quick search), `src/pi.jsx` (other computers on the Servers page), and Settings in
  `src/settings.jsx`, `src/settings-cards.jsx` and `src/power.jsx`
- `src/ui.jsx`: small pieces the pages share (switches, pills, loading a card's data). The
  forms keep their values in the inputs, and a Save button reads them by id.
- `src/legacy.js`: the shared helpers (talking to the dashboard, translations, toasts) and a
  few dialogs that are still plain HTML (browse mods, mod pack code, my account, invites)
- `src/styles.css`: all styles
- `src/main.jsx`: where the page starts. `src/search-places.js`: the list of pages and cards that the quick search (Ctrl+K) finds - add a new card there too
- `head.html`: the start of the page

Translations stay in `dashboard/lang/*.json` (English text -> translation) and are applied to
whatever is drawn. Keep each sentence in one piece of text (a template string like
`` `Port ${port} open` `` rather than `"Port " + port + " open"`) so it matches one entry. `python3 tools/i18n.py missing de` lists what isn't translated, the texts the server
sends included. A message the server sends should be one whole sentence too, with `%s` for each value.

Build (Node.js 20 or newer):

```
cd dashboard/ui
npm install
node build.mjs
```

After a push, the **Website** workflow builds it and commits `webui.html`, so you can also just
edit `src/` and push. The page is served with a fresh nonce for its one inline script; keep it
that way (no extra script files, no `onclick="..."` in HTML).

## The website demo (1.27)

The same `node build.mjs` also builds the live demo on the website, `docs/demo/`: the real page from `src/`, with
made-up data and no server behind it. `DEMO=0 node build.mjs` skips it for a quick local build (`webui.html` comes
out the same either way). The build writes only these files in `docs/demo/`:

- `index.html`: the page, bundled from `demo/entry.jsx`, with `demo/head.html` as its start. Its
  Content-Security-Policy allows only the one inline script (by its SHA-256, filled in by the build) and
  GoatCounter, and lets the page connect only to itself and GoatCounter.
- `lang/<code>.json`: every `dashboard/lang` file, with only `language` and `strings`
- `whatsnew.json`: a copy of `dashboard/whatsnew.json` (made by the website build), if it is there

The **Website** workflow builds and commits `docs/demo/` on `main`. Don't commit it from a work branch: two
branches that both changed the 1 MB `index.html` give a merge conflict.

The demo code lives in `demo/`, which the real build never bundles:

- `entry.jsx`: imports `mock.js` first, then `../src/main.jsx` (ES modules run in import order)
- `mock.js`: the browser side. It answers `fetch` and the one `XMLHttpRequest` (mod upload) for `/api/...`,
  `/lang/...`, `/whatsnew.json` and `/sw.js` without reading any request body; turns off the service worker,
  notification prompts and Cache Storage; keeps only display choices in `localStorage`; removes `?srv=` and the
  action hashes (`#team=`, `#dc=`, `#dc_err=`, `#ack=`, `#approve=`), also on every later hash change, so no
  login, setup or "Join the team" screen can show; stops links to GitHub issues, `mailto:` and the visitor's
  own server with a red toast; draws the banner; puts "Demo - " before the tab name. Its own English texts are
  the `DEMO_TEXTS` list: `tools/i18n.py` reads it, so `missing <code>` lists them.
- `mock-core.js`: the answers, with no DOM (`tests/demo_mock.test.mjs` tests it with Node). A GET is answered
  from the fixtures; a GET without a fixture gets 404 `{"ok": false, "error": "This part isn't in the demo."}`
  and a console warning that names the route. Every POST, PUT, DELETE and upload gets 400 with
  `{"ok": false, "demo": true, "error": "This is a demo, so nothing was changed. Install EasyServer to do this for real."}`
  (the page shows it as a red toast), except three read-only POSTs (`/api/config/validate`, `/api/logs/explain`,
  `/api/notifications/read`). It never answers 401 (the page would show the login screen).
- `live.js`: the answers that move while the tab is open: the Overview uptime grows, the live map's cars drive
  round a loop
- `fixtures.base.json`, `fixtures.demo.json`: the data (see below)
- `head.html`: like `../head.html`, plus `noindex`, the CSP tag and GoatCounter, without the app manifest lines

### Fixture files

Both files are one JSON object. Each key is a route, and its value is the JSON answer:

```json
{
  "_note": "keys that don't start with / are notes and are never answered",
  "/api/overview": { "status": { "state": "running", "uptime": 5400 }, "online": ["Demo_Lena"] },
  "/api/players/profile?name=Demo_Lena": { "name": "Demo_Lena", "first_seen": "@-864000" },
  "POST /api/logs/explain": { "explain": null }
}
```

- `fixtures.base.json` is recorded from the test dashboard (`tests/demo_record.py`) and cleaned. Don't edit it by
  hand; record it again after an API change (and put `"@version"` back, see below).
- `fixtures.demo.json` is written by hand: the made-up content. It is laid over the base file at load time
  (in `mock-core.js`, so Node and the browser use the same data): **objects are merged key by key, at every
  depth; a list, a number, a text or null replaces the old value** (list items are never merged). A route only
  in the demo file is added.
- **Looking up a call.** The path must match exactly (no wildcards). The page puts ids and names in the query,
  never in the path (`/api/players/profile?name=...`, `/api/health/saved?file=...`). From the call's query,
  `srv` and cache-busting values (`_`, `ts`, `nocache`, `cb`) and empty values are dropped. Then the fixture
  wins whose query values are **all** in the call's query, the one with the most values first; without one,
  the fixture without a query answers. Order, `+` or `%20` for a space, and extra values in the call don't
  matter: `/api/players/profile?name=Demo_Lena` answers `?name=Demo_Lena&srv=main`, `/api/modbrowser` answers
  `?cat=&order=&q=&page=1`.
- **Times.** A whole text `"@-3600"` becomes a number: now minus 3600 seconds (the dashboard's own times are
  Unix seconds); `"@+600"` is in the future. `"@day-2"` becomes the date two days ago, `YYYY-MM-DD`. "Now" is
  the moment the page opened. A time inside a longer text (a log line) stays as written.
- **Notes for the tests** at the top of an answer are taken out before answering: `_free`, `_optional`,
  `_extra_ok`, `_note`. `_status` sets the HTTP status (default 200; 401 is answered as 403).
- **Read-only POSTs**: a key `"POST /api/..."` answers one of the three read-only POSTs; any other POST key is
  never used.
- Some values are set again by `mock-core.js` whatever the fixtures say, so a fixture mistake can't show a
  login, setup or licence screen or make the Updates page reload: the session (logged in as the owner, no setup,
  licence seen, no two-step, `csrf` "demo"), `/api/updates` `auto.pending: false`, `/api/power/offline`
  `topic: ""`.
- **EasyServer's own version is never written in the fixtures.** The demo is built again for every release, so
  a fixed number would go stale, and the Updates page would offer an older or newer version than the page's
  own. The fixtures write `"@version"` instead (alone, or in a text: `"EasyServer @version"`), and every answer
  gets `EASY_VERSION` from `dashboard.py` there (the build passes it in). The places in `VERSION_AT` in
  `mock-core.js` are set to it as well, whatever the fixture says: the session's `version`, `/api/updates`
  `easy_installed` and `easy_latest` (so the demo is always up to date), `/api/machines` `here.version` and
  `/api/statuspage` `preview.version`; also the first line of `/api/feedback/report`. The session's
  `first_version` stays older on purpose (the "New in" card shows once). After recording the base file again,
  put `"@version"` back in those places: `node tests/demo_mock.test.mjs` names any fixed version it finds.
- All names are made up and carry the `Demo_` mark, addresses are `192.168.1.20` or `203.0.113.x`, mails
  `@example.com`. Nothing real: no real player, key, path or computer name.

To find a missing fixture, open the demo, click through every page and look at the browser console: each
missing GET is named there ("Demo: no fixture for GET /api/..."). Open every demo page once on desktop and at
phone width before each release; the tests can't see a list item of the wrong shape.

To try the demo locally, serve the `docs/` folder with any static web server and open `/demo/`.
