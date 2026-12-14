# Dashboard translations

Each file here is one language for the EasyServer dashboard. The dashboard offers every file it finds in this
folder in its language menu (login screen, the bottom of the sidebar and, on a phone, the bar at the top), so **adding a language is adding a file**.

```json
{
 "language": "Deutsch",
 "strings": {
  "Save": "Speichern",
  "Restart {}": "{} neu starten",
  "{} free of {}": "{} frei von {}"
 }
}
```

- The file name is the language code: `de.json`, `es.json`, `pt-br.json` …
- `language` is the name shown in the menu, in that language.
- In `strings`, the left side is the English text exactly as the dashboard shows it, the right side is the translation.
- `{}` stands for something filled in (a name, a number, a size). Keep the same number of `{}`. To change their
  order, number them: `"{} free of {}": "{2} von {1} frei"`.
- A `{}` right after an English letter (`mod{}`, `update{}`) is the English plural ending: it holds "s" or nothing.
  Leave it out. When every `{}` of the text is such an ending, write no `{}` at all: `"Mod update{} available":
  "Mod-Updates verfügbar"`. Otherwise number the ones you keep: `"Added {} mod{} from the modpack.":
  "Aus dem Modpack hinzugefügte Mods: {1}."`. A kept ending shows the English "s" after your word.
- The page uses the same text for one and for many ("1 mod" comes from the same line), so pick words that read
  right for 1 and for 5, for example the count after a colon as above.
- Anything missing from the file, or left empty, stays in English - nothing breaks.
- Product names (BeamMP, Discord, AuthKey, Wake-on-LAN …) and commands like `/kick` stay as they are.
- `python3 tools/i18n.py missing de` also lists the texts the server sends (errors, notifications, health checks);
  `python3 tools/i18n.py server de` lists only those, with their file and line.

## In the game

`game` (after `strings`) is what the server says in the game chat - races, votes, warnings, `/help` - and the
text on players' screens, for servers whose owner picks this language (Config → Welcome message & announcements).
It works the same way, with two extras:

- A `{}` can be left out by numbering the others, like the English plural "s": `"Cleanup done - {} car{} removed."`
  → `"Aufgeräumt - {1} Auto(s) entfernt."`.
- Short pieces that are put into longer messages ("for the next one", "north-east", badge names) are their own lines.

`python3 tools/game_i18n.py` shows how much of each language is done, `python3 tools/game_i18n.py missing de` lists
what's missing - it reads the messages straight from the game plugin, so it is always up to date.

## Public player pages

`public` (after `game`) is the text of the public player pages (`/player/...` and `/leaderboard`, Games → Public
player pages). A visitor sees them in the first language of their browser that has a `public` section, or picks one
at the bottom of the page; without the section the pages stay English. It works like `strings` (same `{}` rules), and
the texts are plain words - no markup. `python3 tools/i18n.py public de` lists what's missing.

To fix a word: open the file on GitHub, click the pencil, change the right side, and propose the change.
