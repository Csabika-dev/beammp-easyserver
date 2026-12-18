# Changelog

## 1.27.2 - North Cascades, and your server on the drive you choose

<!-- website: the "New in" cards on the website. One per line, "Title: text". Not shown on GitHub.
North Cascades: The new map of BeamNG 0.41 is in every map list. The next new maps appear by themselves, without an EasyServer update.
Choose the drive: The Windows installer asks where the server goes, and can move a server you already have to another drive, with everything in it.
Mods on another drive: On Windows, the Mods page can keep a server's mods on another drive when yours is full. Every file is checked before the old one goes.
No double downloads: A mod that another server on the same computer already has is taken from there instead of downloaded again.
-->

**What you need to do:** press Update (Docker: pull the new image). Your settings stay as they are, and nothing is moved by itself. To move a server to another drive, download the new Windows installer and run it.

- **New map:** North Cascades (`snowy_mountain`, BeamNG 0.41) is in every map list. Players need the game's 0.41 update to join.
- **New maps by themselves:** EasyServer gets them from a small public list on its website, once a day (Settings → Get new mod pack and map lists), and on a Windows PC with BeamNG.drive from Steam also from the game's own map files. It only reads them.
- **Where the server goes (Windows installer):** the install folder is in the main window now, with a Browse button and the free space of the drive.
- **Move a server to another drive (Windows installer):** choose another folder and press Move. Settings, mods, players, backups and passwords go along, and nothing is downloaded again. Every file is checked. If something goes wrong, the server stays where it was. The old copy is only deleted after your yes.
- **Mods on another drive (Windows):** Mods → Where the mods are kept.
- **Your own link to a mods folder** works everywhere now, also turning mods on and off. EasyServer asks "Did you make this link?" instead of warning that the server was hacked.
- **Mods this computer already has** aren't downloaded again when another of your servers needs them. On the same drive they take no extra space where that is safe. This counts for mods that EasyServer downloaded with 1.27.2 or newer.
- **Files that aren't used:** the Mods page names shortcuts, linked files, folders, .rar and .7z files in the mods folder, and says what to do.
- **When the drive with the mods is missing,** Start, Health and the Mods page say so, and backups keep the last one that has mods.
- **README:** help for a full drive, and for an antivirus warning about EasyServer's unsigned firewall script.

## 1.27.1 - Stop stays stopped

One small fix. **What you need to do:** press Update (Docker: pull the new image). Your settings and the game plugin stay as they are.

- **Stop**: on Windows, EasyServer could take a Stop for a crash, report "Server crashed" and start the server again. It depended on the exact second you pressed Stop. A server you stop now stays off.
- **Linux, Docker and Mac**: after a Stop from the dashboard, a notification could say that the server had stopped "not from the dashboard". That's fixed too.
- **Updating the BeamMP server on Windows**: if the new server program can't be put in place, the servers that were running start again with the old one. Before, they could stay off.
- **Guides**: the README and the other guides were compared with the program and corrected, for example button names and missing steps.

## 1.27.0 - Send feedback, a live demo on the website, high-ping kick, daily reward

<!-- website: the "New in" cards on the website. One per line, "Title: text". Not shown on GitHub.
Send feedback: Health → Send feedback opens a filled-in GitHub issue in your own browser, with a short report you see and can change first. The dashboard itself sends nothing.
Live demo: The website now has a live demo of the dashboard with made-up data. Click around before you install: nothing there changes anything or reaches a game server.
High-ping kick: Players whose ping stays over your limit while they drive get warnings in the chat, then leave the server. It's not a ban, and it's off until you turn it on.
Daily reward: Players get credits once a day after 5 minutes of driving, and a little more for each day in a row. They see their streak with /streak. Off until you turn it on.
-->

Four new things. **Send feedback** in the dashboard, a **live demo** on the website, and two settings that are off until you turn them on: **High-ping kick** and the **daily reward**.

**What you need to do:** press Update (Docker: pull the new image). The game plugin is updated with it; the helper mod players download is unchanged. Your settings stay as they are, and nothing new is turned on by itself. The high-ping kick and the daily reward were not tried in a real game by the makers yet.

- **Send feedback** (Health → Send feedback; also in the quick search, **Report a problem** on every error box, and **Report this problem** when a health check fails): write what went wrong or what you miss. For a problem, the dialog can add a short report: version and system, the features that are on, health warnings and recent error lines. Keys, passwords, addresses, player names and your computer's user name are taken out, and you see and can change every part first. **Open on GitHub** opens GitHub's form for a new issue in your own browser, with the text filled in. The text travels in the address of that page, so GitHub gets it at that moment. It becomes a public issue only when you press send on GitHub. **Copy text** copies it all for a forum or Discord. The dashboard itself sends nothing. Only the owner and admins can add the full report; other accounts add only the version and system. The login page has a **Report a problem** link too.
- **Live demo** on the website ([try it](https://csabika-dev.github.io/beammp-easyserver/demo/)): click through the real dashboard with made-up data before you install. Nothing you do there changes anything or reaches a game server. The home page has a **Try the demo** button.
- **High-ping kick** (Config → High-ping kick, off by default): a player whose car is moving and whose ping stays over your limit (300 ms by default, 150 to 700) for the time you set gets warnings in the chat (2 by default), then leaves the server. It's not a ban. Players whose car stands still, or who have no car, are never judged. A tabbed-out player's car can still move (it rolls, or another car pushes it), and then it is judged. In-game admins and, if you like, people with a reserved place are never dropped, and nobody is dropped while many players have high ping at once. BeamMP reports no ping above 800 ms, so a player with a line that bad looks fine to this check. The **Players** page now shows each online player's ping.
- **Daily reward** (Games → Credits and garage → Daily reward, off by default): players get credits once a day after 5 minutes of driving. 50 credits on day 1, 10 more for each day in a row, up to day 7; you can change all three numbers. It needs credits on. Missing a day starts the streak again. Guests never get it. Players type `/streak` to see theirs, and the player profile shows the streak.
- **For translators:** `tools/i18n.py missing <code>` now also lists the texts the server sends (errors, notifications, health checks), and `tools/i18n.py server <code>` lists only those. A test catches a new server text that has no translation.
- **Fixed:** the diagnostic report kept a public IP address when it stood at the end of a sentence or had leading zeros. It is taken out now. The website, the README and the bug report form said the diagnostic report removes "addresses". It removes public IPv4 addresses only (home network addresses, IPv6 addresses and player names stay in it), and now they say so.

### Good to know

- The high-ping kick uses the ping each player's own game sends. Someone with a changed game can fake a low ping and stay. A very slow game also looks like high ping.
- The daily reward starts a new day at midnight on the game server's clock. In Docker that is UTC unless you set `TZ`.

### After updating

- Nothing to do. To use the new settings, open **Config → High-ping kick** or **Games → Credits and garage → Daily reward**.

## 1.26.0 - Polish: the dashboard's own dialogs, a phone bar, a working Back button, shorter pages, clearer words

<!-- website: the "New in" cards on the website. One per line, "Title: text". Not shown on GitHub.
The dashboard's own dialogs: Every question opens in the dashboard's own box instead of a browser pop-up. Escape cancels, and things that can't be undone have a red button.
Phone bar: On a phone, the bar at the top now has light or dark, the look, the language, My account and Log out.
Back button: The browser's Back and Forward buttons now go to the page you were on, and a link with a page name opens that page.
Much shorter pages: The cards on Config, Mods and Games fold and sit in groups. On a phone, Config is about a fifth as long as before.
Start server first: The Overview starts with Start, Stop and Restart, so they are on the first screen of a phone.
Clearer errors: Errors are plain sentences, and a card that can't load says so and has Try again.
Faster first open: The dashboard page is sent compressed, about 280 KB instead of 980 KB, and the browser keeps the language files.
Smoother first install: The Windows installer notices when it was opened from inside the zip and keeps the rare fields under More options. A new install doesn't show the license box.
Safer defaults, one name for each thing: A ban starts at 1 day instead of forever, and Forever asks first. Every card and setting has one name everywhere, like Hide my IP.
-->

No new features. This version makes the dashboard tidier, clearer and faster: every question opens in the dashboard's own dialog, pages fold and are much shorter, the phone layout is complete, the browser's Back button works, and each thing has one name everywhere.

**What you need to do:** press Update (Docker: pull the new image). The game plugin is updated with it; the helper mod players download is unchanged. Your settings stay as they are. The new Windows installer window and a real Mac install were not tried on a real machine by the makers yet.

- **The dashboard's own dialogs:** every question that used to be a browser pop-up (about 90 of them) now opens in the dashboard's own box. Escape or a click outside cancels, Tab stays inside, and the keyboard focus goes back where it was. Questions about things that affect everyone or can't be undone have a red button, and say what happens. Password questions show dots.
  - Deleting a server asks you to type its name. Restoring a backup is one question with tick boxes: **Also put back the mods** and **Also put back the alert and email settings** (not ticked).
  - Messages at the bottom of the screen stay longer for long text and errors (at least 7 seconds), have a close button, stay while the mouse is on them, and a message with **Undo** is never pushed away by the next one.
- **The frame:**
  - The browser's **Back** and **Forward** buttons now go to the page you were on. A link that ends in a page name (like `#games`) opens that page, if your account may open it.
  - **On a phone**, the bar at the top ends with light or dark, the look, the language, **My account** and **Log out**. The open page scrolls into view. Small buttons and tick boxes are bigger on touch screens.
  - The light or dark button now steps through "follows your device", always light and always dark, and its name says which one is on.
  - The login page has **Forgot your password?** with the steps for your system (Windows, Linux, Mac or Docker). Log in, Create a password and Join the team show their errors right under the button, and Enter sends the form.
  - While the page loads you see "Loading…". If the dashboard doesn't answer, it says so in words and has **Try again**.
  - The browser tab shows the page name, and the server name when you have more than one server.
  - Errors are plain sentences: "Can't reach the dashboard", "The dashboard didn't answer in time", "Something went wrong on the server". A page waits 25 seconds before it says so (90 seconds for checks that go out to the internet or your router). A card that can't load shows a box with **Try again** instead of staying empty.
  - Buttons and links show a clear outline when you move to them with the Tab key. Wide tables scroll sideways on a phone instead of being cut off.
- **Faster:**
  - The dashboard page is sent compressed when the browser allows it: about 980 KB becomes about 280 KB. Language files too (Hungarian: about 600 KB becomes about 190 KB).
  - The browser keeps the language files, the app icons and the "New in" list, and only asks whether they changed.
  - The dashboard no longer reads every language file again each time the language list is asked for.
  - After login, the dashboard loads 5 pages ahead in the background (26 requests for the owner, 7 for a moderator; it was 41), one at a time, and not on a slow or "save data" connection.
  - The Overview, Updates, Logs and other pages only refresh while the tab is visible. On Games, the cards further down load when you scroll near them, and the live map updates every 2 seconds (it was every second), only while you look at it.
- **Overview:**
  - **Server control** comes first, right under the server name, so **Start server** is on the first screen of a phone. While the server starts, stops or restarts, the button says "Starting…", "Stopping…" or "Restarting…" (on the Servers page too).
  - Built-in maps show their names ("West Coast, USA" instead of `west_coast_usa`), also in the Map box, on the server cards and in lap times.
  - Notices have one look: a title, a short note and a button. A notice only offers a button for a page your account may open. Viewers no longer see buttons they can't use.
  - Empty tiles say "Not running", "Unknown" or "No mods yet" instead of a dash or a question mark. If the dashboard can't refresh twice in a row, a line says the numbers may be old.
  - A new install no longer shows the "New in" box for the version it was installed with.
- **Config:** every card folds and remembers whether it was open. The cards are in groups with a small heading: One-click setups, Joining the server, Rules and moderation, Cars, Maps and time of day, Chat and Discord, Schedules, and History. Long help is in a closed **How it works**. Every card's button is **Save**. A failed Save says why right under the button. The switch at the top says **Simple** / **Text file**, and the text file opens right under it. Events show their main fields; the rest is under **More options**.
- **Mods:** the upload box comes first, then **Your mods** with the virus check buttons, then Mod updates, broken mods, the download size, the packs and the plugins. **Blocked mods** is at the end. Your own pack's button is **Replace** (it was Update). Failed uploads are red, and **Clear finished** removes the done rows. The upload box works with the keyboard. Picking **Always** for mod updates and **Use map** ask first. The mod update choice is one row of buttons. Badges use the same words everywhere: Checked, Needs a look, Not checked yet, Blocked, May be broken.
- **Games:** links at the top jump to each group (Games and results, Credits and rewards, Roleplay and police, Sharing, Commands for players). Number questions check the range and say it. **Give car** and **Remove car** pick from the server's cars, with "Another car - type its model name" at the end. Resets for every player are in a closed **Reset for all players** part, red, and ask once. The championship buttons say **Create championship**, **Close sign-up and start** and **End the championship**. In Roleplay, AI traffic and the background traffic game are in one folded part that remembers whether it was open, and the "No collisions with AI cars" switch that did nothing is gone. Tap a car on the live map to see its speed.
- **Players:** a ban starts at **1 day** (it started at Forever before), and **Forever** asks first. **Delete statistics** (it was Clear statistics) is a small red button at the bottom that asks first. On a new server the page shows only what is useful: no empty charts and no zero tiles. Maintenance mode folds while it is off. A tap on a bar of a chart shows its numbers. "Server usage" is now **Time with players**.
- **Health:** a card that can't load says so with **Try again**. The **Join without port forwarding** card is shorter while it is off: the comparison and the facts about playit.gg are in closed parts, and the three facts that matter most stay visible. When the quick test finds nothing answering at your public address, the network check no longer says friends connect there.
- **Settings:** **Alert me about attacks** and **Repeat every 15 minutes** save right away and send only their own value. The VirusTotal key has a **Remove** button. **Refresh** is now **Check again**. The Discord bot and role reward cards are shorter, with the details in closed parts. The page says how many of its cards it shows, before **Show everything**.
- **Updates, Notifications, Logs and Servers:** the update channel and automatic updates are in their own card, **Which versions, and when**. An update error is one plain sentence, with the raw text under **Details**. Notifications show where each alert went ("Sent to: Phone app, Discord"); **Mark all read** is gone, because opening the page already does it. Logs has one switch for **Server log** / **Activity log**. The Activity log is a table you can filter with Enter. The Servers page shows CPU as a part of this computer and the mod download limit in Mbit/s.
- **One name for each thing:** the same name in the dashboard, the game chat, the README and the website. For example **Hide my IP** (was "Hide your IP (DDoS protection)"), **Credits and garage** (was "Money and garage"), **Access from the internet** (was "internet access" or "remote access"), **allow-list** (was "invite list"), **Moderation & anti-bot**, **Users & roles**, **Banned players**. Texts that point to a place say **Page → Card** with the real card name, and the quick search opens a folded card. Dates, times and day names follow the language you picked in the dashboard. No more "(s)": "1 player", "3 players", also in the game chat.
- **Installers and the first start:**
  - **Windows:** if you open `Install-BeamMP-Server.bat` straight from the zip, it says "Unzip the folder first" with three steps, instead of failing. The installer window is shorter: Cars per player, Port, Install folder and the VirusTotal key are under **More options**, and the AuthKey has a **Show** tick box. With no AuthKey saved, the installer asks once before it goes on, and it doesn't start the server at the end.
  - **Linux, Mac and Windows:** the end of the install says "Friends from outside your home: open the dashboard and press Copy invite." instead of printing your public address. On a Mac, the install no longer stops in the middle with "Press Enter to close".
  - A new install no longer shows the license box. An updated install that hasn't seen it yet still shows it once, as before.
  - The README and the website explain the blue "Windows protected your PC" box (**More info** → **Run anyway**), and say that the Linux and Mac installers show your first password once, near the end.
- **Fixed:** the Notifications page never listed the phone app under where an alert was sent. The phone bar's Search button had no icon in every language but English. 31 kinds of changes in the activity log now have words instead of a raw address. Some texts stayed in English in other languages (parts of the tunnel card, the Wake on LAN help, the anti-flood switches and others). They are translated now. A few texts came out wrong in other languages because they were translated twice; that is fixed. Health check lines, log explanations, and the descriptions of templates, presets and plugins stayed in English; they are translated now.

### Good to know

- Nothing changed in how your servers run: no saved setting and no permission changed.
- Not tried on a real machine by the makers: the new Windows installer window (and its "Install anyway?" question), and a real Mac install. Which box Windows shows for an unsigned installer can differ from PC to PC.
- The 980 KB and 280 KB are the size of the dashboard page in this version, measured with gzip; your browser may get a few KB more or less.

### After updating

- Nothing to do. At first the Config cards are closed; each one you open or close is remembered in that browser.

## 1.25.0 - Roleplay mode: player police, speed zones and fines, wanted levels, reset limits, experimental AI traffic

<!-- website: the "New in" cards on the website. One per line, "Title: text". Not shown on GitHub.
Roleplay mode: Speed zones, a wanted level, reset limits and tickets for roleplay servers. The server applies the rules by itself. Off until you turn it on.
Player police: Players from your police list or a Discord role go on duty with /duty, pull drivers over, give tickets and arrest wanted drivers.
Speed zones and fines: Admins make speed zones in the game with /zone new. Speeding costs credits, and fines leave the game.
Reset limits: 3 resets an hour are free, then each one costs credits. Spawning another car and /repair count too.
AI traffic (experimental): The server can't drive cars, so a real game drives them: one shared traffic game or each player's own game. Every player's PC still runs each AI car near it, so keep it to a few.
Background traffic game (experimental): Windows only. A second BeamNG.drive from your own Steam copy, logged in with a second BeamMP account, drives the shared AI traffic. It needs a one-time set-up and takes one player place.
-->

One new thing: **Roleplay mode** (Games → Roleplay). It is off by default, and nothing is written for it while it is off. Players from your police list go on duty, the server fines speeding and too many resets by itself, and police pull drivers over, give tickets and arrest wanted drivers. Three parts are **experimental**: AI traffic, the background traffic game and AI police. Each one is off by default too, and so are two smaller experimental rules (ramming fines and blocking the reset keys).

**What you need to do:** press Update (Docker: pull the new image). The game plugin and the helper mod are updated with it, so players download the helper mod once more. The makers have not tried Roleplay mode in a real game, and the experimental parts may not work on every set-up. Try it with a friend first; if something doesn't work, turn it off.

- **Roleplay mode and its rules** (Games → Roleplay, off by default): turn on **Roleplay mode** and press **Save**. If the helper mod isn't on the server yet, it is added; restart the server once so players get it. Every number below can be changed on the card.
  - **Speed zones:** an admin types `/zone new Main 50` in the game to make a 50 km/h zone 60 m around the car (`/zone new Main 50 120` for 120 m; 20 to 250 km/h, 20 to 300 m); `/zone delete Main` deletes it. A car more than 10 km/h over the limit on two looks in a row is fined 20 credits, plus 10 for every full 10 km/h above that, at most 100; at most one fine per zone a minute. 40 km/h or more over the limit also raises the wanted level. Optional: a limit everywhere outside zones (off by default).
  - **Wanted level** (1 to 3): goes up for 40 km/h over, not stopping for the police, a reset during a stop or while wanted (this also costs 50 credits), and leaving during a stop (no credits). It drops by one after 5 minutes without a new offence, and is kept for 30 minutes after a player leaves. Wanted players can't go on duty, use `/tp`, join a game or take a delivery job.
  - **Reset limits:** 3 resets an hour are free, each one over costs 25 credits. A reset, a spawn of another car (not the first one), an edit of a car, `/repair` and `/tp` count; props and trailers don't.
  - **Fines** leave the game: nobody receives them. At most 300 credits a player an hour. With credits off, or for guests, every fine is a warning.
  - `/rp` shows your wanted level, resets left and police on duty; `/zones` lists the zones on this map.
  - The **Cruise and roleplay** server style now turns Roleplay mode on (experimental parts off), turns `/tp` off and offers to make `/repair` free.
- **Player police:** who can go on duty: the players on your **Police list** and in-game admins, members of a **Discord role** (needs the Discord bot; their BeamMP name must be linked), or anyone with a BeamMP account. Guests never can. You can limit how many police are on duty at once.
  - `/duty` on and off; everyone sees a line and a blue COP tag.
  - `/pullover` (or `/po`) stops the nearest driver within 80 m, or `/pullover name`. The driver has 20 seconds to stop. Then `/ticket 50` (up to 50 credits) or `/release`. A driver who doesn't stop becomes wanted.
  - **Arrest:** a wanted driver who stays at 20 km/h or less within 10 m of an officer on duty for 3 seconds pays 50 credits per wanted level, and the car is held still for 10 seconds. The officer gets 20 credits, never more than the driver really paid, at most once per officer and driver in 30 minutes, never for a guest.
  - A ticket takes credits only after an offence the server saw in the last 15 minutes or from a wanted driver; otherwise it is a warning. At most 4 tickets with credits per officer an hour, 2 stops at once, and the same driver at most 3 times an hour unless wanted.
- **The Roleplay card:** the switches and numbers, the police list and Discord role, the **Speed zones** of every map (**Rename**, **Limit (km/h)**, **Turn off**, **Delete**, and **Add a zone at a player's car**), and, for moderators, the **Last 24 hours** list of fines, arrests, wanted levels, stops and duty. With credits on, an admin can press **Give back** on a fine, once per fine and within 7 days. A damaged speed zone file pauses the zones; the card says so and has **Start again**.
- **On screen (helper mod):** a small panel shows CIVILIAN, WANTED, PULL OVER with the seconds left, STOPPED, UNDER ARREST or FLEEING, the speed limit where you are and the resets left. Police see their stop and the nearest wanted driver with distance and direction. Tags over the cars: COP, WANTED and AI. Without the helper mod, the rules still apply and the messages come in the chat, but a driver who can't see the countdown isn't made wanted for not stopping.
- **Experimental: AI traffic** (off). AI cars drive on the roads. They are never fined, never earn credits and stay out of games and lap times. The BeamMP server can't drive cars, so every AI car comes from a real game:
  - **One shared traffic game** (the default): the background traffic game below, or the game of a player you name (up to 4 names, BeamMP accounts only; only the owner can change this). It drives every AI car and moves the traffic to where the players are, up to 16 players. With nobody to drive it: no AI cars, or each player's own game drives a few after 3 minutes (you choose).
  - **Each player's own game:** every player's game drives a few AI cars near them (1 each by default, at most 3).
  - Every player's PC still runs each AI car near it like a real car, so AI traffic costs every player frames. **AI cars on the whole server** is 6 by default and 12 at most; the card warns above 8.
  - The server removes an AI car that drives over 140 km/h or hides next to a police stop. `/rp ai off` stops your own game from driving AI cars.
  - **MaxCars:** the card's **Raise it to** button raises the car limit to the own cars plus the AI cars one game drives (8 with the defaults in shared mode, 3 when each player's game drives them, one more with AI police), and MaxPlayers by one when the background traffic game's account is set (not when MaxPlayers is already 100). Except on Windows the server restarts once; on Windows restart it yourself. While the limit stays raised, each player may have only 2 cars of their own, even with AI traffic off. **Put the car limit back** undoes it.
- **Experimental: background traffic game** (off, Windows only, the owner only): EasyServer starts a second BeamNG.drive on your PC when the server starts. It joins the server as a player, drives the shared AI traffic, and is closed when the server stops.
  - You need **your own copy of BeamNG.drive from Steam on this PC** (checked first), the BeamMP launcher installed the normal way, a **second BeamMP account** for it, a graphics card, at least 16 GB of memory, a Windows user folder path without spaces (Windows' short form of the path counts; the card checks it), launcher ports 4450 and 4451 free, the dashboard running as you (not as administrator or a service), a PC that stays logged in and awake, and a visible game window (you can minimise it). It takes one player place: the raise adds one place and keeps it for the traffic game.
  - One-time set-up by hand, as the card shows it: make the second account at forum.beammp.com, close your own BeamMP and BeamNG.drive, press **Open the traffic game for set-up**, answer the game's first questions, set Options -> Multiplayer -> Show advanced options -> Launcher port: 4450, log in with the second account, pick low graphics, quit, press **Check the set-up**, then start your own BeamMP once and check that it still shows your own name.
  - After 3 failed starts in a row it gives up and sends you a notification; **Try again** starts it again. **Stop the traffic game** stops it until the server starts again.
  - EasyServer never downloads, installs or pays for the game, never starts anything through Steam, never creates an account and never types a password. It costs your PC at least as much as playing, and your own game on the same PC gets slower. Not offered in Docker, on Linux or on a Mac.
- **Experimental: AI patrol** ("AI police when nobody is on duty", off): only when AI traffic runs in each player's own game. While nobody is on police duty, each player's game adds one AI police car that chases only that player. A chase makes the player wanted (no fine); when it stops them at 20 km/h or less, they pay the arrest fine (no reward for anybody) and the car is held for up to 5 seconds, at most once in 2 minutes.

### Good to know

- Nothing of Roleplay mode was tried in a real game by the makers. The experimental parts may not work on every set-up: switch on one at a time and watch.
- The BeamMP server can't drive cars, so AI cars always come from a real game. Every player's PC still simulates each AI car it sees, so AI traffic costs every player frames: few cars, 6 by default, 12 at most.
- **No collisions with AI cars** (ai_ghost) is on the card but does nothing yet. Ramming fines are experimental and off by default. Blocking the reset keys (experimental, off) blocks the keys only; menus may still reset a car. Arrests are not counted per officer.
- Wanted levels, stops and reset counts are kept in memory only: a server restart clears them. Speed and positions come from the players' own games, so a modified game can avoid a fine, but never cause one for someone else. Players in a race, a game or a delivery job are left out of roleplay until it ends.
- AI police doesn't run while each player's own game stands in for a missing traffic game.
- On Windows, any settings change while the server runs keeps the background traffic game from starting until the server is restarted; the card asks for it. If the dashboard itself restarts, the card can show the limits as raised while the running server still uses the old ones, until the server restarts. At MaxPlayers 100 the traffic game takes a normal player place.
- The traffic game's status is shown only on the Roleplay card. The README lists every known limit.

### After updating

- Nothing to do. Roleplay mode is off until you turn it on, and nothing is written for it while it is off.
- **New card:** if the Roleplay card says the EasyServer plugin isn't on this server yet, run the installer's Update once.

## 1.24.0 - AFK kick, weekly report, server rules and ban appeals, prop and trailer limits, day and night votes, bounties

<!-- website: the "New in" cards on the website. One per line, "Title: text". Not shown on GitHub.
AFK kick: Players who stand still and don't chat get a warning, then leave the server, so a full server has room for people who want to play. It's not a ban.
Weekly report: Once a week a short summary of your servers comes to your phone, Discord, Telegram or email: players, busiest time, reports, crashes, backups and updates.
Server rules and ban appeals: New players see your rules and agree with /accept. Banned players get a code to ask you to lift the ban, through Discord or by hand.
Prop and trailer limits: Allow a few props and trailers per player instead of none, and block long semi-trailers while small trailers stay allowed.
Day and night votes: Players vote for day or night, admins set it with /sky, or you fix one for the whole server. Everyone sees the same light.
Bounties: Players put credits on another player's head. The cop who busts that player in cops and robbers collects them.
Safer by default: The owner password is now stored only as a hash, and in Docker server plugins can no longer read the dashboard's files.
-->

Six new things. All of them are off until you turn them on, and nothing is written for them while they are off. This version also makes two safety changes: see **Safer by default** below.

**What you need to do:** press Update (Docker: pull the new image and use the new `docker-compose.yml`, see **After updating**). The game plugin and the helper mod are updated with it, so players download the helper mod once more. None of the new things has been tried on a live server, in a real game or on real Discord yet; if something doesn't work, turn it off.

- **AFK kick** (Config → AFK kick, off by default): players who don't move their car and don't chat for a set time (10 minutes by default, 3 to 60) leave the server, so the places on a full server go to people who want to play. It's not a ban: they can join again right away. Works right away, no restart.
  - They get a warning in the chat 1 minute before. Moving the car 5 m or chatting keeps them on, and they see "Welcome back". A player with no car counts as away unless they chat.
  - By default it only happens while the server is full; you can choose "Always" instead. If your BeamMP-Server doesn't tell the plugin its player limit, "Only when the server is full" does nothing, and the card says so.
  - Never dropped: in-game admins, people with a reserved place (a tick box, on by default, that only matters while reserved places are on), players in a race, cops and robbers, a party game or a delivery job, and players who are still being asked to agree to the server rules with "No car until they agree" on (their clock starts after `/accept` or the last reminder). Guests are never kept, even with an admin's name.
  - At most one player is dropped every 30 seconds, and everyone in the chat sees one line about it. Every drop is in the activity log and the player's history. An alert is sent only if you tick the box on the card and the "Moderation" switch under Settings → Notifications is on.
  - Not the same as "Remove abandoned cars" under Cars & chat, which only removes the car. Someone with a changed game can fake movement and stay.
- **Weekly report** (Settings → Weekly report, owner only, off by default): once a week a short summary of your servers goes to the alert channels you have on (phone, Discord, Telegram, webhook or email).
  - It covers the last 7 full days: how many people played and how many were new, the busiest time, the most played map, games and laps, player reports, kicks and bans, how long each server was online and its crashes, backups and waiting updates.
  - Pick the day and hour (Monday 09:00 by default, this computer's clock; in Docker the container's clock). The card shows a preview and the last report, and has "Send a test now".
  - Only numbers, unless you tick "Show player names" (then the 3 players who played most and the new players). It never lists who was reported or banned.
  - If the computer was asleep or off at the planned time, the report goes out when it is back, at most a day late, and never twice in one week. The Notifications page only gets a short "sent" note, because every team member can read it. The card warns you when your Discord alerts share a channel with your players.
  - How it looks in real Discord, Telegram, ntfy and email hasn't been checked yet.
- **Server rules** (Config → Server rules, off by default): write up to 8 rules (each up to 150 characters) and the server shows them to new players.
  - A player who hasn't agreed gets the rules a few seconds after joining, then a reminder every 2 minutes, 3 times a visit. They agree with `/accept`; `/rules` shows the rules again. Your text is sent exactly as you write it (not translated).
  - Optional "No car until they agree": new players can't spawn a car until they type `/accept`. Admins can always spawn, players who already have a car keep it, and nobody is ever kicked for not agreeing.
  - The card shows how many players agreed. Tick "Ask everyone to agree again" only for real changes, not for typo fixes. Guests see the rules, but nothing is saved for them: they agree again on every visit.
- **Ban appeals** (Players → Ban appeals, off by default): a player whose ban has more than a day left (or is forever) sees a short code when they try to join, and can ask you to lift the ban with it.
  - With the Discord bot set up, the player types `/appeal` in your Discord with the code and a short text (10 to 400 characters, one appeal per ban). Only they see the reply. Without the bot, they give you the code another way: type it in the "Appeal code" box on the card and press Find. There is no public web form.
  - Moderators and up answer with Unban, Shorten (ends in 1 hour, 1 day or 7 days) or Refuse, with an optional short answer (up to 120 characters). The player sees it the next time they try to join, and with `/appeal` in Discord. An answer only ever touches the ban the appeal is about; if that ban ended first, the appeal closes by itself.
  - You get a "Ban appeal from <name>" notification without the appeal text, at most one per server every 15 minutes. Kicks, short bans and the anti-bot checks get no code, and guests never get one. An optional contact text (up to 80 characters, for example your Discord invite) is shown to banned players.
  - Appeals stay on this computer only (the newest 200, none older than 180 days) and are not in backups or exports. The settings are.
  - **Fixed:** a banned player used to see the name of who banned them and a Unix time after the reason. The ban message now shows only the reason.
- **Prop and trailer limits** (Config → Vehicle rules): three new settings for servers that want fewer props and trailers, not none. All three are off by default; a server that doesn't touch them behaves as before. They work while "Vehicle rules" is on.
  - **Props per player** (0 to 20) and **Trailers per player** (0 to 10); 0 means no limit. When a player already has that many out, the next one is refused and the chat says why. A limit of 1 trailer also stops double trailers, because the dolly counts as a trailer.
  - **Block long trailers** refuses semi-trailers: dry vans, tankers, flatbeds, dump trailers and the dolly for double trailers. Small trailers and caravans stay allowed.
  - The limits never remove a car, prop or trailer that is already out. Changing a car into a prop or trailer over the limit is refused, and BeamMP then removes that vehicle; the player is told.
  - Admins aren't limited while "Admins may spawn anything" is on. Guests get the same limits as everyone.
  - The server can't see which car a trailer is hooked to, or a player towing someone else's trailer: the limits count what each player has spawned. To limit all vehicles together, use "Cars per player" in the server settings (needs a restart). Mod props and trailers count only if the mod says what they are; the others count as cars.
  - The list of long trailers comes from the game's vehicle names as they are publicly known; it wasn't checked against a game install.
- **Day and night votes** (Config → Day and night, off by default): players can vote for day or night, in-game admins can set it, and you can fix one for the whole server. Every game switches to noon or midnight and the clock stands still, so everyone sees the same light. Only the time of day changes: cars, physics and positions are never touched. While it is off, `/vote` works as before (maps only).
  - **Voting:** `/vote night` or `/vote day`, others type `/yes`. More than half of the logged-in players online must agree within 60 seconds. Guests can't vote and don't count. No vote can start during a race, cops and robbers, a party game or a vote kick.
  - **Admin command:** in-game admins type `/sky day`, `/sky night` or `/sky normal`. Anyone can type `/sky` to see what is on and for how long.
  - **Your settings:** "Let players vote", "Admin command" and the choices (day, night). The first time, the vote and both choices are already ticked, so turning it on and pressing Save is enough; the admin command is not ticked. You also pick how long a result lasts (15 minutes, 30 minutes, 1 hour or until the server restarts), the wait between votes (2, 5, 10 or 15 minutes) and the fewest players for a vote. "Always day" or "Always night" fixes it for the whole server; votes and admins can change it for a while, then it comes back.
  - It uses the small helper mod players already download for the in-game tools. If the card says the helper mod isn't in place yet, restart the server once.
  - **Weather votes were planned but are not in this version:** rain and fog can only be made on some maps, and the server can't tell if it worked.
  - The server can't see each player's screen: a player whose game didn't load the helper mod sees the map's normal time. When a setting ends, each game goes back to the time it showed before, which can be a small jump back on a map with a running clock.
- **Bounties** (Games → Bounties, off by default; needs credits and cops and robbers): players put credits on another player's head.
  - `/bounty Bob 100` shows what it costs; typing the same again within 30 seconds places it. The fee (10% by default) leaves the game for good, the rest sits on Bob. The cop who busts Bob in cops and robbers gets it, and everyone sees a line in the chat. If nobody collects it within 72 hours, the credits go back to the player who placed it (the fee doesn't).
  - `/bounties` lists the open bounties, `/bounty cancel Bob` takes your own back (the fee stays gone), `/bounty off` means nobody can put a bounty on you and gives back every bounty already on you, `/bounty on` undoes it.
  - **Bounties never make credits**, they only move them, so there are limits: one bounty a day from one player on the same target, one collection a day per pair of players, at most 500 credits collected per player a day, 3 open bounties per player placing and per player targeted, and at least 3 players who aren't guests in the game. The player who placed a bounty never collects it, and a bounty placed after a game began counts from the next game. Guests never take part. You can change every number on the card (least and most bounty: 50 and 500).
  - Players never see who placed a bounty; moderators do, and can remove one bounty or all bounties on a player (the credits go back to the players who placed them). Turning bounties off gives every open bounty back. If you give new players starting credits, keep them low: extra accounts become worth more.
  - The settings and the open bounties are in backups and exports.

### Safer by default

- **The owner password is stored as a salted hash.** Until now EasyServer kept the owner password encrypted, so it could be shown again. Now it keeps only a salted hash (PBKDF2, the same kind team accounts already use), so nobody can read it back, also not someone who gets past the key store. There is no setting for this.
  - `beammp dashboard` and `beammp mods` (Linux and the Mac's VM) no longer print the password. `beammp dashboard` now says how to reset it: `sudo beammp reset-login`. On a Mac: `limactl shell easyserver -- sudo beammp reset-login`.
  - The Linux installer shows the password only when it has just made a new one (a first install): write it down. On a re-run it tells you to log in with the password you already have.
  - On the "Other computers at home" card, "Show its password" for a computer that runs 1.24 explains why it can't be shown and gives the reset command. Computers on 1.23 or older show it as before.
  - Passwords can now be up to 1024 characters. On a slow Raspberry Pi a password login may take about a second longer.
- **Docker: server plugins can no longer read the dashboard's files** (Docker Compose, or `docker run` without `--user`). Until now the BeamMP server, its Lua plugins and the dashboard ran as the same user, so a plugin could read the dashboard's saved keys, your login and its certificate key. Now the game server and its plugins run as uid 1000 and the dashboard as uid 1001. A plugin can still read the AuthKey, because the BeamMP server needs it (the same as on Linux).
  - It is automatic; there is no switch. **Health → Server plugins** says which of the two you have.
  - The container starts as root only to give the two their own users, and keeps just six rights (`cap_add` in the new `docker-compose.yml`). It never runs the game server or the dashboard as root.
  - Pterodactyl, other panels and `docker run --user` force one user, so everything there still runs as that user, as before. Only install server plugins you trust, and only give file access in the panel to people you trust.
  - Programs a server plugin leaves running after a stop are now stopped too, unless the container shares its process list with others (`--pid` or `--init`; the console says so).
- **Phone app:** the Phone app card now says to uninstall the old EasyServer app before installing a new one (each release is signed with a new key, so Android refuses to install over the old app).

### After updating

- **Password:** nothing to do. An older install's password is changed into a hash by itself about 10 minutes after the dashboard starts. Logging in works the same, and remembered browsers and the phone app stay logged in. If you ever go back to 1.23 or older by hand, password logins there say "Wrong password": a remembered browser still gets in, or use the reset-login tool (`sudo beammp reset-login`, `Reset-Dashboard-Login.bat` on Windows, `EASY_RESET_LOGIN=1` in Docker).
- **Docker Compose:** use the new `docker-compose.yml` (it has the new `cap_add` line), then `docker compose pull && docker compose up -d`. With an old compose file without that line, the container stops at once and says what to add; nothing in your data is changed. At the first start the container gives the dashboard's folder `.easyserver` to uid 1001 and says so once in the console; links that an old plugin planted in that folder are removed. If you use a folder on your computer (`./data:/home/container`) instead of the named volume, it must belong to uid 1000 (or root), and you need `sudo` to look inside `.easyserver`.
- **Docker, going back:** images from before 1.24 can't read the dashboard's files once 1.24 has given them their own user. The README has one command that gives everything back to uid 1000.
- **Docker, if you ran server plugins you don't fully trust before 1.24:** they could read everything. Start the container once with `EASY_RESET_LOGIN=1` and a new `EASY_OWNER_PASSWORD`, set up two-step login again, check Settings → Users for accounts you didn't make, change your bot and email keys, and delete the folder `.easyserver/tls` (the dashboard makes a new certificate).
- **Pterodactyl and other panels:** nothing changes; everything keeps running as the panel's one user.
- **New cards:** if a card says the EasyServerStats plugin is missing, run the installer's Update once.

## 1.23.0 - Join without port forwarding, server styles, delivery jobs, track of the week, Discord role rewards, reserved places

<!-- website: the "New in" cards on the website. One per line, "Title: text". Not shown on GitHub.
Join without port forwarding: If your router can't open a port, an optional tunnel through playit.gg (a paid plan of theirs) gives your server an address of its own. The card puts it side by side with port forwarding, so you choose.
Server styles: One click sets up a whole server for drifting, racing, cruising or derby. You see every change first and can undo it for 24 hours.
Delivery jobs: Players carry cargo from one place to another for credits. You mark the places and the pay comes from the distance.
Track of the week: Every Monday the server picks one of your race tracks. The best lap by Sunday night wins credits and a badge.
Discord role rewards: The bot gives a Discord role to champions, season winners and leaderboard leaders, and takes it back when the reason ends.
Reserved places: Keep a few places free for you and your friends when the server is full. Nobody who is playing is kicked.
Security fixes: Two security tests found problems, most of them also in older versions. They are fixed in this version, so please update.
-->

Six new things. None of them changes anything until you turn it on (or, for server styles, until you apply one). This version also has many security fixes: see **Security fixes** below.

**What you need to do:** press Update (Docker: pull the new image). The game plugin and the helper mod are updated with it, so players download the helper mod once more. If you use the Android app, install the new one too. Read **After updating** at the end of the security fixes.

- **Join without port forwarding** (Health → Join without port forwarding): if your router can't forward ports, or your internet provider shares one address between many homes (CGNAT), a tunnel gives your server an internet address of its own. Friends join it like any other address and install nothing.
  - **Port forwarding or tunnel? You choose.** The card shows both ways side by side: what each costs, what players can see, who can see your traffic, and what runs on your computer. If you can change your router's settings, port forwarding is still the first choice: it is free and direct. The Automatic port forwarding card links to the comparison.
  - It is **off by default**. Nothing is downloaded, written or started until the owner turns it on, and only the owner can. Admins see the card but can't change it.
  - The tunnel is run by playit.gg, a company that isn't part of EasyServer. BeamMP needs TCP and UDP, which playit.gg only offers with playit Premium, a paid plan (see their website for the price). EasyServer gets no money from it. All game traffic goes through playit.gg: they see every player's IP address and all game traffic. EasyServer itself runs no tunnel or relay.
  - What you do: turn it on and tick the box that says you've read what playit.gg does. Make a playit.gg account yourself on their website (the dashboard never sees that password), copy the agent's secret key and paste it into the card. For each server, make a tunnel on playit.gg to that server's game port only, then paste the address playit.gg shows. Press Test now to see that it answers.
  - The dashboard downloads the playit.gg program from GitHub in one pinned version (2.0.2, not a newer one) and checks before every start that the file is exactly the one EasyServer was tested with. It runs only while a server with a tunnel address is running, and stops 5 minutes after the last one stops. The secret key is stored encrypted and never shown again.
  - Invites, the status page, the Discord replies and the Health and Connection checks show the tunnel address for servers that have one. A public server's entry in the BeamMP list still shows your home address, so make tunneled servers private. Invites and the status page don't send players to the list for a server with a tunnel address. A server without a tunnel address keeps working exactly as before.
  - On Linux and the Mac's Linux VM the program runs in a locked-down account that can't read your server or dashboard files. A firewall rule lets it reach only your game ports on this computer and no device with a private address on your home network (devices with a public address of their own, and name lookups, can still be reached). If another tool removes that rule, the dashboard puts it back or stops the program. On Windows it runs with your account's rights, like any program you install, and only the dashboard itself is protected; the card says so. A tunnel pointed at the dashboard by mistake is refused.
  - All players arrive from one address through the tunnel, so "Max players from one internet connection" and the BeamMP-only guard can't tell them apart. Bans and the join check work by name and keep working.
  - While the switch is on, logins from the server computer itself (127.0.0.1) get no special treatment, because the playit.gg program arrives from there too. On Windows, Reset-Dashboard-Login turns the switch off, so you can set a new password at the server computer.
  - Not available in Docker (the README shows how to run playit.gg's own container next to ours; in Docker nothing limits where that container can connect), on hosting panels, or on computers playit.gg has no program for.
  - Turn off keeps the program, key and addresses. Remove the playit.gg program deletes the program and the key.
  - Backups and exports contain neither the key nor the tunnel addresses: on another computer, turn it on and paste both again.
  - Not tried with a real playit.gg account yet. If something doesn't work, turn it off: your server goes back to your home address at once.
- **CGNAT and double-router detection**: the Automatic port forwarding card, Health and the Connection doctor now tell you when your router's internet address shows that port forwarding can't work (your provider shares addresses, or two routers in a row), with a link to the tunnel.
- **Server styles** (Config, first card): one click sets up a whole server for a kind of play. Four styles come with EasyServer: **Drift night**, **Race league**, **Cruise and roleplay** and **Derby**. A style turns on the right games, lap times and car classes, credits and challenges, vehicle rules, chat tags, countdowns, anti-spam, a welcome message and announcements, and adds a weekly event (for example a Saturday race night) with a timed reminder in the game chat.
  - **You see everything first.** Press Preview and every change is listed with a tick box. Nothing is written until you press Apply, and only the lines you tick are applied.
  - **Your own settings are safe.** If you already changed something yourself (your welcome message, your vehicle rules, a car price, a championship that is on or paused, an event with the same name), that line starts unticked or is greyed out with the reason. A style only adds; it never deletes your messages, events or tags.
  - **Undo for 24 hours.** The newest style can be undone: settings go back, and the event, messages and tags it added are removed. Things you changed afterwards stay as they are. Mods you added and credits players earned are kept. The undo is not in backups or exports.
  - **No restart, no new rules for who can join.** Applying a style works within 10 seconds, does not restart the server and does not change who can join. Its weekly event does switch to its own map and back, so the server restarts at the start and end of the event if it plays another map. The preview says so.
  - **Suggested packs.** Each style points to ready-made car and map packs from the BeamNG repository. Nothing is downloaded: press "Open this pack" and tick the mods you want yourself.
  - Only admins (or accounts with the Server config right; the event also needs the Maps and events right) can use it. The chat lines are in English; you can edit them after applying. The old Server templates card is still there.
- **Delivery jobs** (Games → Delivery jobs, off by default): a new game mode. A player drives to a delivery place, types `/job take`, and gets some cargo for another place with a time limit. When they arrive in the same car, they get credits for the straight-line distance between the two places (25 credits per km by default, at least 10, at most 200). One job at a time.
  - **You must mark the places first.** There are no built-in places for the stock maps. Admins make a place in the game with `/job place <name>` where their car is, or you add one on the card where a player's car is. A map needs at least 2 places, at least 40 m apart (twice the "Arrived within" distance, 20 m by default). The card warns you when a map has fewer than 2.
  - **Chat commands**: `/job` (nearest place or your job), `/job take [place]`, `/job cancel`, `/job places`. Admins also have `/job place <name>` and `/job unplace <name>`. If another plugin already uses `/job`, switch on "Only use /delivery" on the card.
  - **Settings on the card**: credits per km, least and most pay, the shortest delivery (300 m by default), minutes allowed per km (2 by default), and how close counts as "at the place".
  - **The pay counts toward the daily limit for games** (shared with races and party games). With credits off, deliveries still count for challenges, the badge and the totals. With no daily limit for games, the card warns you.
  - **A job ends with no pay** when the time runs out, the player cancels, leaves, changes car, loses the car, teleports or resets to home, or joins a game. Guests can't take jobs.
  - **Positions come from the players' own games**, so a modified game can fake a delivery. The server checks the time, the distance driven and the daily limit, which keeps that small. Deliveries that didn't count are listed for moderators on the card.
  - With the helper mod, a job shows the time left, the distance and a DROP-OFF column at the destination. Places show as pins on the live map.
  - Two new challenges ("Make 2 deliveries" daily, "Make 10 deliveries" weekly, picked only while delivery jobs are on), the new badge **Courier** at 25 deliveries, and "Deliveries made" on player pages.
  - The settings, the places and the delivery counts are in backups and exports.
- **Track of the week** (Games → Track of the week, off by default): every Monday your server picks one of your race tracks. The best lap on it by Sunday night wins credits and a badge. With car classes on, each class has its own winner. Players type `/totw` to see the board.
  - **What you must do:** switch it on, and make sure lap times are on. You need at least one race track (admins make them in the game with `/track new` and a name). The server picks the tracks by itself.
  - **How the track is picked:** only tracks on a map that is installed, at least 200 m long, and not on your "Never pick" list. By default, tracks on the map the server is on come first ("Which maps" changes that). A track is not repeated until all others have had their turn. You can choose next week's track or pick another one for this week.
  - **Prizes:** 1st 250, 2nd 100, 3rd 50 credits (you can change each, 0 to 1000), paid outside the daily limits, also to winners who are offline. The badges are "Weekly winner" and, after 5 wins, "Track master". A board pays only with at least 3 drivers (you can set 2 to 20). With credits off, winners still get the badges.
  - **Fair play:** guests never take part. Laps where the car's clock ran slow, or that are faster than any car can go, do not count. A modified game can still fake a time, so you can take a player's laps off the board with "Remove".
  - **Solo laps pay credits here.** This is the one exception to "solo laps never pay", and the Money card says so.
  - **Chat and Discord:** players get the start, new leaders, a Thursday halfway line, a reminder (every hour by default; never, or every 30 minutes or 2 hours) and the results. If the Discord channel is set up, the start, the Thursday standings and the results are posted there too (you can switch that off).
  - **If the map is not the one running:** the chat says so, and the card has a "Switch to this map" button. Nothing switches the map by itself.
  - This week's track and leaders and last week's winners are on the public leaderboard; only players with a public page are named.
  - If the server is off over Monday, the old week is closed when it starts again; a week closed more than 8 days late pays no prizes. If the game can't save its file at the end of a week, nothing is paid, so a week is never paid twice.
  - The settings, this week's board and the past weeks are in backups and exports.
- **Discord role rewards** (Settings → Discord role rewards, owner only, off by default, needs the Discord bot): the bot gives a role in your Discord to the players who earned it, and takes it back when the reason ends.
  - Pick up to 20 rewards. Each one is for one server and one existing Discord role: the winner of the last championship or tournament, the winners of last month's season (every category or one), everyone with a badge, or the top 1 to 10 of "Most played (last 30 days)" or "Championship standings (now)".
  - Only players who linked their Discord get roles. In the game they type `/discord` and get a code, then type `/link CODE` in your Discord. This works on every server, even without "Discord members only" or event sign-up.
  - **What you must do in Discord** (the card shows the steps): give the bot's role the "Manage Roles" permission and drag it above every role you want to hand out. Then press **Check again**. The dashboard cannot do this for you.
  - **Safe by design**: the bot never creates, edits or deletes a role. It never gives @everyone, roles that Discord or another app manages, roles above its own, the roles used by "Discord members only" or Reserved places, or roles with permissions beyond chatting, voice and the like. It only takes back roles it gave itself.
  - **Slow on purpose**: at most 10 role changes a minute (you can pick 1 to 30). Leaderboards are counted again every 6 hours. A role is taken back only when two recounts agree, and a results file that is missing or can't be believed keeps the roles as they are for at least three recounts. A reward that would give a role to more than 300 players gives it to nobody.
  - **Preview first**: Preview shows exactly who would get and lose which role, and how long it takes. Turn on only works on a preview you just looked at.
  - **Turn off** with "Turn off and take back roles" or "Turn off and keep roles".
  - Privacy: the dashboard keeps a list of which role it gave to which Discord account, on this computer only. The Discord audit log shows "BeamMP EasyServer role reward: ...".
  - Moving to another computer: the rewards and the list of given roles are not in backups or exports, so set the rewards up again there. Roles given before stay in Discord.
- **Reserved places** (Config → Reserved places, off by default): when your server is full, the people you choose can still get in. Everyone else sees that the server is full. Nobody who is already playing is ever kicked.
  - The places sit on top of Max players (1 to 5 extra places, 2 by default). With Max players 10 and 2 reserved places, a listed person can still join as player 11 or 12. The server list then shows for example 11/10, which is the real number. No restart needed.
  - **Who gets a place:** your in-game admins, dashboard admins and moderators who linked their Discord and their BeamMP name, friends you type in (one BeamMP name per line, up to 200), and everybody with a Discord role you pick (needs the Discord bot).
  - Guests never get a reserved place. A reserved place does not get anyone past bans, maintenance, the name filter, anti-bot, the invite list or "Discord members only".
  - A normal player on a full server gets a clear "The server is full" text. A reserved player gets in, and a private chat line says they joined on a reserved place.
  - "Someone can't join?" and Health now explain a full server and reserved places by name, and the Overview card shows "+2 reserved".
  - The settings are in backups and exports.
  - Not tried on every BeamMP-Server version yet: if yours is too old, Health tells you to update it. If your hosting plan limits the number of players, check its rules first.
- **Website help**: a new entry, "Port forwarding or a tunnel: which should I use?".
- **Paused logins**: when logins are paused after too many wrong passwords, the login page now always says so. On Linux it could show a network error instead.
- Note for going back to 1.22: a challenges file that picked a delivery challenge is called damaged by the older plugin. This only matters when you downgrade.

### Security fixes

Two security tests looked at this version: one at keys and passwords, one at everything a player, a team member, a file or another website can send to the dashboard. Most of the problems they found were also in earlier versions. They are fixed now, and updating is all you need to do for most of them; the few other steps are under **After updating** below.

Two known limits are written down but not changed yet:
- **Docker:** server plugins run as the same user as the dashboard, so a plugin can read the dashboard's saved keys and your login. Only install server plugins you trust.
- **The owner password is stored encrypted, not hashed**, so it can be shown again (`beammp dashboard` on Linux). Use a password you don't use anywhere else.

**Login**
- The brake on wrong passwords now also holds when many logins are sent at the same moment. Before, such a burst could get more guesses checked than the limit allows.
- Wrong logins from the server computer itself now count together across every local address: after 30 in 10 minutes, logins from that computer pause for a while. A remembered browser there still gets in.
- Other websites open in your browser can no longer send logins to your dashboard, lock you out, end "Stay logged in", write into the activity log or set the first password.
- A two-step login code that was already used no longer works again after the dashboard restarts, for the owner and for team accounts.
- Remembered devices stop working when the password is set again with the reset-login tools, or when two-step login is turned on or off. Turning on two-step login now logs out the owner's other sessions on every system, not only in Docker.
- Forgetting a remembered device (or Forget all, or logging out) now also ends the session that device had already opened.
- Every login now takes the same short time, whether the password is right or wrong.
- A failed login with a name that is no account now shows as "(unknown name)" in the activity log, instead of what was typed (it could be a password typed into the wrong box).
- Names ending in ".box" no longer count as home-network names.

**What team members can see**
- Only the owner sees an AuthKey that was pasted into ServerConfig.toml by hand: not on the Config page, in an error message, in a comparison or in an export for anyone else. Only the owner can set or change the AuthKey on the Config page; when an admin saves the config, a pasted key stays as it was.
- A custom role with "Server config" can no longer use presets to switch off who can join or flood protection, switch the map without the "Maps & events" right, or change the AuthKey or the resource folder.
- Your e-mail addresses, Google account, Telegram chat, DuckDNS name and relay address are shown only to accounts that may change the dashboard settings. The Health page and the port forwarding status no longer show your internet address to other accounts.
- Keys and tokens that the server or a plugin writes into Server.log are now hidden in the log viewer, the log explanations, the join doctor and the diagnostic report.
- Only the owner can change the ntfy server (where phone alerts go).

**Imports and backups**
- Import and restore now take only what an export holds. Alert and email settings come back only when you tick that box (or say yes when restoring a backup), and your AuthKey and resource folder always stay yours.
- An uploaded import zip, which holds the old server's AuthKey, is now deleted as soon as the import ends, also when it fails. On Linux this means: after a failed import, run `sudo beammp import` again before you try once more.
- An import can no longer use upper-case file names to replace the game plugin's own files on Windows and the Mac.
- Restoring an older config version now keeps a pasted AuthKey however it is quoted.

**Players and chat**
- Vehicle rules can't be got around with a specially made spawn. While a rule is on, a car the server can't read is refused and shows in the refused list.
- Muted and unverified players can no longer use game and lap commands to flood the chat.
- `/votekick` and `/report` reasons now go through the chat filter.
- `/ban`, `/mute`, `/countdown` and the race commands take only whole numbers in their range, and say so plainly.
- Odd characters in names and chat can no longer hide bans, admins or chat lines from the game plugin or the dashboard.
- Player chat in the server log is never shown as a plugin error, a log hint or the server version.
- While Hide my IP or the tunnel is on, players no longer get a player-page link that holds your home IP.
- Event lines dated in the future no longer stop the dashboard from handling game events.

**Phone app**
- The Android app now asks before a tapped link changes which server it connects to, and refuses a link without a certificate fingerprint.

**Windows and Linux scripts**
- Windows: the AuthKey is now wiped from the server's temporary config also when the server can't start or you press Ctrl+C during start-up. A key left there by an earlier crash is wiped at the next start.
- Windows: a file dropped on Add-Mods.bat with "&" in its name is added as a mod and never runs as a command. Add-Mods only takes plain map names from a mod zip.
- Windows: Reset-Dashboard-Login now also turns off Join without port forwarding and stops the playit.gg program, so the new password can be set at the server computer.
- Linux: `beammp addmod` and the other root commands no longer load Python files from the folder you are in.
- Linux: a few quick requests can no longer stop the root helper for good, and the dashboard shares one answer instead of starting a root job for every page load.
- One paired computer with a damaged status file no longer breaks the "All computers" list.

**Discord and alerts**
- Discord link codes (`/link`) now come from the dashboard's own secure random numbers instead of the game plugin, so players can no longer work out someone else's code, and each code works only once. If the dashboard isn't running, players are asked to try again in a minute.
- `/link` no longer moves a BeamMP name away from the Discord account that already has it: that account has to `/unlink` first, or your team removes the link.
- Telegram "Find my chat" now shows whose chat it found and saves it only after you say yes.
- Tests of the mail server, the custom webhook and the relay now connect to the address that was checked, so a name can't be pointed into your home network afterwards.
- Player text in Slack-style webhooks and Discord names in alerts can no longer ping @channel or hide a link.
- While Hide my IP or the tunnel is on, the dashboard links in alerts use your home network address, so they open only at home.
- The mod list and join alerts stay fast with hostile mod titles and mentions, and the dashboard loads only a limited number of beamng.com pages in a few minutes.

**After updating**
- **Phone app:** download the new Android app (`BeamMP-EasyServer.apk`) from the latest release. If you have an older EasyServer app, uninstall it first, then install the new one and scan the QR code under Settings → Phone app again.
- **Remembered devices:** accounts with two-step login have to log in once more with the code on each remembered device.
- **Dashboard name:** if you opened the dashboard with a name ending in ".box" (for example `mypc.fritz.box`), open it by its address or its plain name (`mypc`) instead.
- **ntfy server:** nearly every setup uses ntfy.sh and needs nothing. If someone set another ntfy server before this update, it stays. The phone alerts card in Settings shows the address your phone subscribes to, so you can see there which server is used.
- **Activity log:** old failed-login lines that showed what was typed as the name are cleaned once, by themselves, when the new dashboard starts. You don't need to do anything.

## 1.22.1 - Tidy-up

Small fixes left over from the testing round. Nothing new to learn.

- **Activity log in your language**: the lines of the Activity log ("Changed the server settings", "Uploaded a mod" and about 85 more) were English in every language. They are translated now.
- **Health in your language**: the "Mod configuration" line lists each problem as its own sentence, so it is translated and file names keep their capital letters. The names of the virus checks are translated too.
- **A damaged championship file is kept**: ending a championship, or adding or correcting a player, no longer wipes a championship file that can't be read. It is set aside and the dashboard says so.
- **Events**: an event with a damaged value still shows on Config → Events, so you can see and fix or delete it, instead of vanishing and being deleted on the next save. One damaged event no longer stops the other events, the map rotation or the upkeep.
- **Huge files no longer stall the game**: the game plugin now reads its older files (games, laps, tracks, lap times, seasons, badges) with a size limit, as it does for the newer ones.
- **Chat**: `/daily` and `/weekly` say that challenges are turned off, instead of saying nothing. `/buy title` and `/buy colour` answer with the name as you typed it.
- **Quieter log**: the same warning is written at most once an hour.

## 1.22.0 - Mod updates your way, broken-mod warnings, map packs

<!-- website: the "New in" cards on the website. One per line, "Title: text". Not shown on GitHub.
Mod updates your way: The mod updater has its own card now. Choose whether updates only show up, install when nobody is playing, or always install as soon as they are found.
Broken-mod warnings: The Mods page tells you when a mod looks broken, and why. One click turns it off.
Map packs: Ready-made lists of maps from the official BeamNG repository, next to the car packs: race tracks, open roads, drift, off-road and stunt maps.
Backups with everything: Exports and nightly backups now include credits, garages, challenges, events and all the other things added since 1.18.
-->

- **Mod updates card** (Mods → Mod updates): the mod updater used to be a row of small buttons at the bottom of the page. Now it has its own card near the top.
  - It lists every mod from the BeamNG repository that has a newer version (your version → the new one, with the size), with **Update** per mod and **Update all**, a progress bar and Stop.
  - The menu shows a count next to **Mods** when updates are waiting.
  - One choice, **Install updates by themselves**: **Off** (only tell me), **When nobody is playing** (as before), or **Always, as soon as an update is found** (new).
  - **Always** has a cost, and the card says so: the server restarts with the new mod, and players have to rejoin and download it. Players get a chat warning a minute before. A running race, tournament round, party game or event step can finish first (15 minutes at most).
  - An update of a mod that is turned off goes in quietly, with no restart.
  - Mods you uploaded by hand can't be checked, only mods from the repository.
  - Your old setting keeps working: "install by themselves" is now "When nobody is playing".
- **"This mod may be broken"** (Mods page): the dashboard warns when a mod looks broken and says why.
  - The reasons: the file is damaged, beamng.com no longer offers the mod, beamng.com marks it Outdated or Unsupported, or the server log names it in errors.
  - **Turn it off** keeps the file. **Not broken** hides the warning until something new comes up.
  - The warning also shows as a badge in the mod list and on the ready-made pack cards, and Health turns yellow for a damaged or removed mod.
  - These are hints, not proof, and nothing is turned off by itself. Problems inside a player's own game never reach the server, so a mod without a warning can still be broken.
- **Map packs** (Mods → Ready-made mod packs): five lists of maps from the official BeamNG repository next to the ten car packs, with a **Cars / Maps** filter: Race tracks, Big open roads, Crash and stunt, Drift and mountain roads, and Off-road and trails (10 to 15 maps each).
  - Maps are big (a full pack is 3.5 to 8.5 GB), so sizes are shown first.
  - With light mode on, new maps wait on the server and players only download the map being played.
  - As with the cars: a pack is only a list, your server downloads from beamng.com and checks each file for viruses, and we have not driven on the maps.
- **Pack lists update between versions**: once a day the dashboard looks for newer pack lists on the EasyServer website. It is a public file and nothing about your server is in the request; the website's host (GitHub) sees your server's IP address and EasyServer version, as with any download. It is on by default; turn it off under Settings → **Get new mod pack lists**. Mods still only come from beamng.com.
- **Backups and exports include everything now**: Export (Settings → Backup / move to another computer), the nightly backups and their Google Drive copies left out everything added since 1.18. They now include events and timed messages, credits and garages, titles and colours, championships, challenges, car classes and class lap times, sign-ups, public page settings, your mod packs and light-mode maps.
  - Backups are bigger because of this.
  - Keys, passwords, two-step login secrets and Discord links are still never included.
  - Restoring or importing never changes who has access to the server. It lists accounts whose access differs so you can check them.
  - Older export files still import as before.
- **Download limit per server**: the limit of 120 downloads an hour from beamng.com now counts for each server on its own (300 an hour for all of them together), so one server can no longer use it up for the others.
- **Website**: the Mod packs page lists the map packs too. The privacy page is now also in German, Spanish, Hungarian and Polish. The home page no longer scrolls sideways on a phone.

## 1.21.1 - Fixes from a testing round

We ran everything from 1.19 to 1.21 through a testing round: old data opened by the new version, a simulated week with a dozen players, every page in a browser, damaged files, and the docs against the product. These are the fixes.

- **Chat tags work again.** `/tag drift` and `/tag off` always went to the Infection game since 1.17, so chat tags could not be picked. Now `/tag` with one of your tags (or `off`) picks the tag; `/tag start`, `/tag join` and `/tag leave` are still Infection.
- **Events**: when an event ends on the map the server already runs, the chat no longer says "Switching back to None." Deleting an event while it is running now ends it, so its remaining steps don't fire.
- **Credits**:
  - Taking more credits from a player than they got from admins no longer leaves their profile's numbers not adding up.
  - Guests can no longer be given credits, cars, titles or colours from the dashboard.
  - "Remove a title" and "Remove a colour" now list only what the player has.
  - With credits switched off, the game no longer rewrites the money files at midnight.
- **Damaged files are kept, not replaced by empty ones.** A damaged servers.json, dashboard.json or state.json is moved aside with a notification instead of being silently overwritten, so extra servers no longer vanish. A file that starts with a hidden byte-order mark no longer creates a phantom player.
- **"Can't save" is now said out loud.** When the game can't save the money, challenge or sign-up files (read-only file, or a folder in its place), the Money and Challenges cards show a warning instead of losing progress quietly. A settings file that can't be written now says which file, instead of "Something went wrong".
- **Looks**:
  - Small status labels (like "on now" or "not checked yet") showed as wide dark blocks; they are small pills again.
  - In the default look you couldn't see which of two choices was selected (Stable / Rolling, Always open / Only when needed). The selected one is highlighted again.
  - The Games page and the public player page no longer scroll sideways or break words on a phone.
  - Labels on the live map are no longer cut off at the right edge.
- **Read-only viewers** no longer see buttons that only fail for them (Start, Stop, Restart, Clear).
- **Updates page**: says "Not checked yet" until it has really checked, instead of "Up to date".
- **Ready-made mod packs**: a pack you stopped now counts the stopped mod in its summary. Pack names and descriptions are translated.
- **Translations**: Config labels and hints, the Health report and badge names were still English in the other languages. They are translated now.
- **Docs**: the README and the Discord bot card list every Discord command; the Docker section names the right image tags.

## 1.21.0 - Ready-made mod packs

<!-- website: the "New in" cards on the website. One per line, "Title: text". Not shown on GitHub.
Ready-made mod packs: Ten lists of cars and car add-ons from the official BeamNG repository. Open a pack, tick what you want, and your server downloads it and checks it for viruses.
Your own mod packs: Put the mods you want on the server, type a name and click Save as a mod pack. One click brings that mix back later.
Mod packs on the website: A new page lists every pack. Tick mods from any pack and get one code to paste into your dashboard.
-->

- **Ready-made mod packs** (Mods → Ready-made mod packs): ten lists of mods from the official BeamNG repository.
  - The packs: Everyday traffic, Factory extras (OEM+), JDM and tuners, American muscle and classics, European roads, Supercars and track day, Off-road and overland, Rally and rallycross, Trucks, buses and service, and Fun and odd. Each has 26 to 50 mods: complete cars, and parts and add-ons for the game's own cars.
  - A pack is only a list. EasyServer ships no mod files. Open a pack, tick the mods you want and click **Add … mods**: your server downloads each one from beamng.com, checks it for viruses and turns them all on together at the end, so the server restarts once.
  - Nothing is ticked until you tick it. Every mod shows its size, and the card adds up what you ticked. Players download every mod that is on when they join, and a full pack is 1.5 to 9 GB, so pick what you need.
  - Mods you already have are marked. A mod that is gone from beamng.com is skipped with a note. You can stop a download at any time.
  - To go easy on beamng.com, one mod downloads at a time with a short pause, at most 120 an hour, and a download stops by itself when the site asks to slow down. The daily check for mod updates follows the same pace.
  - We picked the mods by rating and by how recently they were updated, and left out the ones beamng.com marks as outdated. None of them was driven by us, so untick anything you don't want.
- **Your mod packs** (Mods → Your mod packs): put the mods you want on the server, type a name and click **Save as a mod pack**. **Switch to this pack** brings that mix back in one click; mods outside it are turned off, not deleted.
  - "Mod sets" are now called mod packs. Your saved sets are still there.
  - The .zip download, **Import a .zip…** and **Share code…** are on the same card now.
  - A pasted mod pack code now downloads with a progress bar and a Stop button.
- **Mod packs on the website**: a new Mod packs page lists every pack with a link to each mod on beamng.com and a code per pack. Tick mods from any pack and click **Make the code** to get one code (up to 60 mods) for **Share code…** on your dashboard. The page offers no downloads of its own and loads nothing from beamng.com.
- **Fixed**: the mod browser showed the author instead of the mod's name, and no dates, since beamng.com changed its pages.

## 1.20.0 - Events with sign-up, challenges, titles, car classes, Docker and server import

<!-- website: the "New in" cards on the website. One per line, "Title: text". Not shown on GitHub.
Events with sign-up: Players sign up for your events in the game and get a ping on Discord when it starts. Events show in Discord's Events list, and an event can run a derby and a race by itself every week.
Daily and weekly challenges: The server picks a few goals every day and week, like driving a distance or winning a race. Players who finish them get credits.
Titles and name colours: Players spend credits on a chat title like [Drifter] and a colour for their name. You make the list and set the prices.
Lap times per car class: Every track gets a board for each car class, so a hatchback no longer races a supercar for the record.
Docker and Pterodactyl: EasyServer now comes as a Docker image and a Pterodactyl egg for hosting panels.
Import your old server: Bring a BeamMP server you already run into EasyServer with its settings, AuthKey and mods. Your old folder is not changed.
-->

Everything new is off until you turn it on.

- **Events with sign-up** (Config → Events → **Let players sign up in the game**, needs the Discord webhook):
  - Players type `/event` to see the next events, `/event join 1` to sign up, `/event leave 1` to take their name off and `/event who 1` to see who is in. Times are shown as "in 2h 10m", because players live in different time zones. Guests can't sign up.
  - When the event starts, one Discord post mentions exactly the players who signed up and linked their Discord (`/event link`). Players without a link are listed by name. It never pings @everyone, @here or a role. You can also send a reminder 10, 15, 30 or 60 minutes before.
  - A player can sign up for 5 events at once, and an event has 50 places (you can set 2 to 200). Moderators see the names and can remove a player; viewers see only the count.
  - If the server is off at the start, the post says so and pings nobody. When you skip, pause or delete an event people signed up for, one post tells them.
- **Discord's Events list** (Config → Events → **Show events in Discord's Events list**, needs the Discord bot): the bot adds the next start of every planned event to your Discord server's Events list, moves it when you change the time, marks it live at the start and ended when it's over.
  - The bot needs the **Create Events** permission: invite it again from Settings → Discord bot, or turn the permission on for the bot's role in Discord. Without it the Events card tells you; sign-up pings still work.
  - **Also ping people who clicked Interested in Discord**: when on, they get the start ping too, even without a linked BeamMP name.
  - Events you make by hand in Discord are left alone.
- **Automatic events**: an event can now do things by itself after it starts, in order (up to 6 steps): a chat message, a race, a demolition derby, infection or hide and seek. Example: every Tuesday 19:00, a derby after 5 minutes and a race after 20.
  - Events can repeat every day as well as every week. **Skip next** skips one date of a repeating event.
  - You choose what happens when nobody is online (run it anyway, or skip this time) and when the server is off (leave it off, or start it).
  - The Events card shows the next three dates and this computer's time zone.
- **Daily and weekly challenges** (Games → Daily and weekly challenges): the server picks a few goals each day and each week from a list of 12, such as driving a distance, finishing or winning races, playing party games or busting robbers.
  - Players see them with `/challenges`, `/daily` and `/weekly`. Everyone in the chat is told when someone finishes one.
  - When credits are on, each challenge pays credits on top of the daily limits. You set the target and reward of every challenge and how many are picked (1 to 3 a day and a week).
  - The card shows who finished what, the last 7 days and the top players. Two new badges: **Go-getter** (10 challenges) and **Never idle** (50).
  - Guests take no part. A week starts on Monday, server time.
- **Titles and name colours** (Games → Money and garage → **Sell titles and name colours**, needs credits): players spend credits on a chat title, like `[Drifter] Bob: hi`, and a colour for their name.
  - You make the title list and set the prices of the titles and the 15 colours. A title without a price can only be given by an admin, for example as a prize.
  - Players use `/shop titles`, `/shop colours`, `/buy title Drifter`, `/buy colour orange`, `/title` and `/colour`.
  - A title that looks like a staff tag (admin, mod, owner, also written as Adm1n) can't be sold or shown, and a title with a word from your chat filter is hidden.
  - The title and colour also show on the player's public page. Discord keeps the plain name.
- **Lap times per car class** (Games → Car classes): every track gets a board for each car class next to the board for all cars.
  - Seven classes are built in: Everyday cars, Sports cars, Supercars, Muscle and classics, Trucks and off-road, Vans, buses and lorries, and Open. You can add 5 of your own and move any car, also mod cars, into another class.
  - With classes on, a lap only counts when it is driven in the same car from start to finish.
  - Players use `/laps <track> <class>` and `/class`. A new class record is told to everyone.
  - **Fill classes from old times** copies each player's old best lap into the class of the car it was driven in.
  - Profiles and public player pages list best lap times by class. Guests' times only go on the board for all cars.
- **Docker image and Pterodactyl egg** (new, please report problems): EasyServer can run in a container on a hosting panel. See "Docker and Pterodactyl" in the README.
  - The Pterodactyl egg is `docker/pterodactyl/egg-beammp-easyserver.json`. The AuthKey, the dashboard password and the ports are set in the panel.
  - The BeamMP server is downloaded on the first start. The dashboard always uses HTTPS and two-step login there.
  - Things that need the computer itself are not in the Docker version: extra servers, UPnP, the firewall and flood protection, sleep and wake-up, other computers, DuckDNS and updating itself. To update, update the image.
- **Import a BeamMP server you already run** (Servers → Import a BeamMP server, owner only): it takes over the settings, the AuthKey (stored encrypted), the mods (each one virus-checked) and, only if you tick them, its plugins. Imported plugins arrive turned off.
  - Windows: type the folder or press **Find servers on this computer**, or upload a .zip. Linux: run `sudo beammp import /path/to/your/old/server`. Mac: compress the folder and upload the .zip.
  - You see what will be imported before anything changes. Your old folder is never changed.
- **Fixes**:
  - Discord linking: a link code is no longer accepted for a name that only looks like another player's name, so nobody can take over another player's link.
  - Chat lines the plugin sends again itself now reach the Discord chat bridge and the chat history.
  - Windows: updating or removing EasyServer no longer stops BeamMP servers that EasyServer doesn't run. A plain BeamMP server in another folder is no longer counted as EasyServer's main server.
  - Two servers created at the same moment can no longer get the same id.

## 1.19.0 - Tournaments, credits and garage, public player pages, Mac in Stable

<!-- website: the "New in" cards on the website. One per line, "Title: text". Not shown on GitHub.
Tournaments: The championship can now be a tournament with sign-up and a fixed number of rounds. Demolition derby and king of the hill can give points too, and the winner gets a badge.
Credits and garage: Players earn credits for driving and for games, and spend them to unlock the cars you put a price on. It is off until you turn it on.
Player pages: Players can get a public page with their stats, badges and best times, and a link to share. It is off until you turn it on, and every player chooses for themselves.
-->

- **Tournaments** (Games → Championship): when you start a championship you now pick a type.
  - **League** works as before: everyone can score, and it runs until you end it.
  - **Tournament**: players sign up with `/champ join`, you press **Start the tournament**, and it finishes by itself after the number of rounds you set (2 to 20).
  - You choose which games give points: races, demolition derby and king of the hill. You can also count only games started by an admin, and set how many players a round needs (3 for new championships).
  - Players are told in the chat when a game counts. Tied players get the points of the lower place.
  - The winner gets the new **Trophy winner** badge, the final standings go to Discord with the results cards, and past championships keep their full standings.
  - You can add or remove a player and correct points from the dashboard.
- **Fairer races**: leaving a race with `/race leave` now counts as "didn't finish". A driver who is more than 150 m from the start line at GO, finishes in under 3 seconds a lap, or whose game clock runs much slower than real time gets no championship points and no credits for that race.
- **Credits and garage** (Games → Money and garage, off by default): players earn credits and spend them on cars.
  - Credits come from driving (1 a minute), finishing and winning races, cops and robbers, party games and badges. You set every amount, and a daily limit for driving (240) and for games (500).
  - Put a price on any car. Cars without a price stay free. A player who spawns a car they haven't unlocked gets a message with the price.
  - Players use `/money`, `/shop`, `/buy pickup` and `/garage`. All answers are private.
  - Drift scores, speed traps and solo laps never pay. Guests never earn and can only drive free cars.
  - On the dashboard you can give or take credits, give or remove a car, move a player's credits to another name, delete a player's money data, or reset everyone. Changes made while the server is off apply when it starts.
  - Positions come from each player's game, so a modified game can still earn up to the daily limits. A locked car is a game rule, not a security wall.
- **Public player pages** (Games → Public player pages, off by default): a page for each player with stats, badges, best lap times, speed traps, drift scores and championship place.
  - Each player turns their own page on with `/profile on` and off with `/profile off`. Guests can't have one.
  - **Public leaderboard page** (off by default) lists the top players and links to their pages. Players without a page are not listed.
  - Pages never show addresses, Discord names, bans, reports, notes, chat or when someone was last online. Moderators can hide a page.
  - A page disappears while the player is banned and after 180 days without playing.
  - Like the status page, these links open from outside your home network only when remote access is on. Until then players are told to ask you for the link.
  - The pages are shown in the visitor's language (all 10).
- **Mac is now in Stable.** The Mac installer is no longer experimental. It has been tested on an Apple Silicon Mac (M1 Max); Intel Macs are less tested, so please tell us if something doesn't work.
- **Installers**: the Linux and Mac installers no longer say "Server is running!" when the server has no AuthKey yet (without one it stops after 10 seconds); they tell you how to add it. The Mac installer no longer asks for the admin password for the sleep setting when it can't show a prompt.
- **Windows**: the dashboard now retries for a moment when the game plugin is reading a file it wants to replace, so a championship round or setting is no longer lost to that.

## 1.18.0 - Automatic updates and security fixes

<!-- website: the "New in" cards on the website. One per line, "Title: text". Not shown on GitHub.
Automatic updates: EasyServer can now update itself at night when nobody is playing. It is off until the owner turns it on, and the old version comes back if the new one doesn't start.
Security fixes: A full security review found 27 problems, two of them serious. All are fixed, so please update.
Safer pairing: Before your password goes to another computer, the dashboard shows that computer's fingerprint so you can check it is really yours.
-->

**Please update: this version fixes security problems.** Older dashboards (1.17.0) show a red banner until they are updated. On Windows run `Update-BeamMP-Server.bat`; on Linux run the install command again.

- **Automatic EasyServer updates (optional, off by default)**: the owner can turn them on under Updates, after reading what the risks are.
  - New Stable versions install by themselves in a quiet time of the night (04:00-07:00 unless you pick another hour), only when nobody has been playing for 10 minutes, and at least 2 days after the release came out.
  - The download is checked against GitHub's checksum before anything is replaced. EasyServer makes a backup first, and if the new dashboard doesn't start, the old version comes back by itself.
  - Updates that need admin rights (Windows) are never installed automatically: you get a message instead.
  - Not available on Mac or on the Rolling release. Run the installer once (this update) to get it.
  - The risks, as the dashboard says them: a new version can have bugs that only show up later; the dashboard restarts for about a minute; and if the EasyServer project on GitHub were ever taken over, a bad update could install by itself (on Linux the updater runs as root).
- **Install now**: the owner can install a new EasyServer version from the Updates page with one button, when nobody is playing.
- **Security fixes** from a full review of the dashboard, the game plugin and the installers:
  - **Team permissions**: a team member with the admin role could reach owner-only actions (installing plugins, deleting servers, restoring backups) by writing the address in another way, and any viewer could download backups the same way. Fixed.
  - **Windows installer**: on a PC with more than one user, another user who made the server folder first could later replace a script that runs with full rights, and could read the dashboard's HTTPS key. The installer now takes folders over properly, deletes programs another account put there, and no longer gives other users read access.
  - **Linux installer**: several ways for the game-server account to become root or take over the dashboard are closed.
  - **Game plugin**: one very long chat message or bad position data from one player can no longer freeze the plugin; players with a changed game can't fake leave or chat events any more to get past anti-bot, vote kick and mute; fake drift scores and speed-trap records are refused.
  - **Mods**: a specially made mod zip can no longer freeze the dashboard.
  - **Other computers**: before your password goes to a computer for the first time, the dashboard shows that computer's fingerprint and asks if it is really yours. A paired computer is recognised by that fingerprint from then on.
  - **Team accounts for home only** stop working when the device leaves the home network, and an account limited to one server can no longer read another server's settings.
  - Smaller fixes: the ServerConfig.toml reader, log files, UPnP, the email test, Discord messages from vote kicks, the firewall helper and the Mac installer.
- **Linux**: all 10 dashboard languages are now installed (before, only 4 were). The BeamMP version on the Updates page is now read from the server's log, so it shows "?" until the server has started once.
- **Release ZIPs** no longer contain leftover `__pycache__` files, and every ZIP is checked the same way the updater checks it before it is published.

## 1.17.0 - Party games, stream overlay, six new languages and a new license

<!-- website: the "New in" cards on the website. One per line, "Title: text". Not shown on GitHub.
Party games: Infection, demolition derby, king of the hill and hide and seek as chat games, with results, season wins and new badges.
Results and stream overlay: A results card goes to your Discord after every game, and a link shows races and games live in OBS or Streamlabs.
Six new languages: The dashboard now also speaks French, Brazilian Portuguese, Turkish, Russian, Czech and Italian.
New license: EasyServer is now GPL-3.0. It stays free and open source, and changed copies have to stay open source too.
-->

- **Party games** (Games page, all on by default): four new chat games next to races and cops and robbers.
  - **Infection** (`/tag start`): one player is IT and drives into the others to make them IT too. Whoever is still free when the time runs out wins.
  - **Demolition derby** (`/derby start`): a car that stays put for 15 seconds, resets or leaves is out. The last car going wins.
  - **King of the hill** (`/koth start`): the hill is where the player who started it stands. Every second you're the only car on it scores a point; first to 60 wins.
  - **Hide and seek** (`/hide start`): the seekers wait a minute, then find the hiders by getting within 12 m.
  - Everyone types `/tag join` (or `/derby join` …) within 30 seconds. Games last 5 minutes unless the player types another number (`/derby start 10`); the owner can change that and who may start them. One game of any kind runs at a time.
  - Roles, a timer and the hill show on players' screens. Results go to the Games page with this season's wins, and there are four new badges.
- **Results cards**: after every race, cops and robbers game and party game, a card with the results goes to your Discord channel (Games → Results cards, needs the Discord webhook). Every result on the Games page also has a **Share** button that makes a picture for Instagram, TikTok or anywhere else.
- **Stream overlay** (Games → Stream overlay): a link to add to OBS or Streamlabs as a browser source. It shows race positions, the chase, party games, the newest results and your leaderboards. Only people with the link can see it, and you can make a new link or turn it off at any time.
- **Who comes back** (Players page): new and returning players week by week, how many new players played again within a week, and how many came back in the last 30 days.
- **Discord bot**: `/results` shows the newest results, and `/leaderboard` can show speed traps, cops and robbers and party games.
- **Six new languages**: Français, Português (Brasil), Türkçe, Русский, Čeština and Italiano - for the dashboard and for what the server says in the game chat. The dashboard picks your browser's language by itself (pt-BR included). German, Spanish, Hungarian and Polish are complete again too.
- **New license: GPL-3.0** (was MIT). EasyServer stays free and open source. Anyone who shares a changed copy, for free or paid, now has to publish their source code under the same license. Versions up to 1.16.1 stay MIT.
- **License screen:** after updating, everyone who logs in to the dashboard sees once what they can and can't do under GPL-3.0, and presses **I understand**.
- **Required updates:** when an update is one everyone really has to install (security or license), the dashboard shows a red banner on every page that stays until EasyServer is updated, and sends one alert. This works from 1.17.0 on.

## 1.16.1 - "New in 1.16" box

- The "New in" box on the dashboard and the website now shows what's new in 1.16. It still showed 1.15.

## 1.16.0 - Discord members only, join times, server-list preview and public live map

<!-- website: the "New in" cards on the website. One per line, "Title: text". Not shown on GitHub.
Discord members only: Only people in your Discord, optionally with a role, can join. New players link their name once by typing /link in your Discord.
Real joining times: The Mods page shows how long joining really took last week, and how many players gave up while it was still loading.
Show off your server: Your public status page can show a live map of where the cars are, and Config previews how your server looks in BeamMP's server list.
-->

- **Discord members only** (Config → Who can join, needs the Discord bot): only players in your Discord - optionally with a role - can join. A new player gets a 6-letter code in the game, types `/link CODE` in your Discord once, and joins again. Only they see the code, so nobody can link someone else's name. Leaving the Discord or losing the role locks them out again (checked every 15 minutes). Players on the allow-list and your admins always get in, and the linked players are listed on the card, with Unlink.
- **Real joining times** (Mods page): how long joining really took in the last 7 days (mods download and map load, measured by the game plugin), and how many players left while still loading.
- **Server list preview** (Config): how the name, description and tags look in BeamMP's server list, colour codes (`^6`, `^l` …) included, as you type - with tips to stand out.
- **Live map on the public status page** (Settings → Public status page, off by default): where the cars are, updated every minute. Only dots, unless player names are shown too.
- **Windows: no more double start.** A restart from the dashboard no longer starts a second server while the first is still checking the mods for viruses. The server shows as "Starting" during the check, Stop during the check stops it, and the desktop shortcut won't start a second copy either.
- **Windows: phone alerts (ntfy) and other web requests** no longer fail with "certificate has expired" when Windows keeps an old expired copy of a certificate (it happened with ntfy.sh's Let's Encrypt certificate).
- The server name on the public status page, Discord messages and the weekly recap no longer shows colour codes like `^6`.

## 1.15.2 - Privacy

- **Privacy policy**: the website has a [Privacy page](https://csabika-dev.github.io/beammp-easyserver/privacy.html) that explains what EasyServer, the website and the Discord sign-in helper do with personal data, and what server owners are responsible for.
- **Dashboard log on Windows**: it holds visitors' IP addresses, so it now starts over every 30 days or at 5 MB, keeping one older file. Before, it grew forever.
- **Blocked addresses** (BeamMP-only protection): forgotten 30 days after their block ends, instead of being kept for good.
- **Website video**: loads from YouTube only when you click it.

## 1.15.1 - Event fixes

- **Event start message**: it no longer says "Switching to … - rejoin in a moment" when the map stays the same, and only tells players to type /race when the map has a race track.
- **Event results**: players who were already on the server when the event started now count too (before, only players who joined later were listed).
- **"New in 1.15" box**: after updating to 1.15.0 Stable it said "In Rolling now". It now says it's out in Stable.

## 1.15.0 - Vehicle rules, server plugins, teams, events and Google Drive backups

<!-- website: the "New in" cards on the website. One per line, "Title: text". Not shown on GitHub.
Vehicle rules: Block props, trailers or any car, and stop spawn spam. Mod cars heavy enough to lag everyone are found automatically.
Server plugins: Install community game modes like CareerMP, freeRoamMP and BeamJoy, straight from each author's page.
Run it as a team: Invite friends with a link that works once and expires after an hour, and choose what each one can do on each server. They can sign in with Discord.
-->

- **Host on a Mac** (experimental - Rolling release only, not part of Stable; macOS 13+, Apple Silicon or Intel): `curl -fsSL https://raw.githubusercontent.com/Csabika-dev/beammp-easyserver/main/mac/install.sh | bash`. BeamMP has no macOS server, so EasyServer runs the official Linux server in a small Lima VM that starts with your Mac and can't see your files. The Mac passes the game ports (TCP + UDP) and the dashboard on to the VM, can keep the game port open on your router with UPnP (checked every 20 minutes), and can keep itself awake while plugged in. The dashboard shows your Mac's address in invites and on the Health page. The BeamMP-only guard isn't available on a Mac. Update by running the command again; `--uninstall` removes it.
- **Vehicle rules** (Config): block props, big physics props (crushers, spinners, containers …), trailers, or any car by name, or allow only certain cars (one-make racing). Set a wait between spawns and a limit on spawns per minute to stop spawn spam. Presets: *Anything goes*, *No chaos*, *Racing*, *Roleplay*. Admins can be exempt. The server refuses a blocked car before anyone sees it and tells the player why - no restart, nothing for players to download.
- **Auto-detection:** EasyServer looks inside your car mods and counts how complex each car is, so heavy cars (the ones that make everyone's game slower) and prop / trailer mods are recognised and can be blocked in one click - new mods are covered as soon as you add them. The Config page also lists which cars and props players really spawn on your server (last 7 days) with a Block button, and what was refused lately.
- **Missing-mod warning** (Mods): a mod that only adds parts to a car that isn't in the game or your other mods gets a "needs the mod for …" badge - it does nothing on its own.
- **Server plugins** (Mods → Server plugins): install community plugins - CareerMP, freeRoamMP, BeamJoy Sandbox (Revived), BeamMP Environment Sync, CobaltEssentials - straight from their authors' GitHub pages. You see what goes where (server folders, client mods) before anything is installed; client mods get the virus check; plugins can be updated, turned off and on, or removed, and Lua errors are shown next to each one. Plugins you copied in by hand show up too. Installing from a .zip file is possible after confirming you trust the author. Owner only, because plugins run with the server's rights. Each plugin is credited to its author with a link and its licence; the list lives in `docs/plugins.json`, so anyone can suggest one.
- **Mod pack code** (Mods → Share code): a short text code with your BeamNG repository mods instead of a big file. Another EasyServer pastes it and gets the same mods, downloaded one by one and virus-checked.
- **Run the server as a team** (Settings → Users & roles):
  - **Invite links:** pick a role → send a link → they choose their own name and password. One use, expires after 1 hour, revocable.
  - **Custom roles** with tick-boxes: Players, Start & stop, Maps & events, Mods, Server config, Dashboard settings.
  - **Per-server access:** a different role on each server, or no access at all to some.
  - **From the internet:** chosen accounts can log in from anywhere when they have their own two-step login (set up under **My account**, or while accepting an internet invite). Revoking it logs them out at once.
  - **My account** (click your name): change your own password, set up or turn off your two-step login.
  - **Sign in with Discord** (team members, not the owner): the owner turns it on under Users & roles, each member links their Discord once under **My account**, then signs in with one button. Discord only replaces the password - two-step login and the internet rules stay the same. It goes through a small sign-in service run by the project (`login-service/`), which stores nothing.
  - On a Mac, team members log in from your home network only (there every visitor looks like a home device, so the internet rule couldn't be enforced).
- **Player reports:** players type `/report name what happened` in the game. You get an alert (dashboard, Discord, email, phone - whatever is set up) with the chat just before it, admins in the game see it right away, and reports wait on the Players page until someone marks them handled. On by default; one report a minute per player.
- **The dashboard in 5 languages:** English, Deutsch, Español, Magyar and Polski. Pick one on the login screen or at the bottom of the sidebar (it starts in your browser's language when there is a translation). Each language is a plain file in `dashboard/lang/` - fix a word on GitHub, or add a language by adding a file (see `dashboard/lang/README.md`; `python3 tools/i18n.py` shows what's still missing). Messages that come from the server itself (errors, health checks, log explanations) are still English for now.
- **Kick words** (Config → Moderation): a list of words that get a player removed the moment they write one - kicked, or banned for 1 hour, 1 day, 7 days or forever, your choice. Works even with the chat filter off, matches whole words only ("ass" doesn't catch "class"), never removes admins, and the ban shows up in the dashboard like any other.
- **Vote kick** (off by default, Config → Moderation): when no admin is online, `/votekick name reason` and `/yes` from more than half of the other players kicks someone for 10 minutes. Needs at least 4 players online (adjustable), admins can't be voted out, new arrivals can't vote, one vote per player every 5 minutes.
- **Chat history** (Players page): search the game chat by word or player and see what was said around any message, including messages players didn't see because of a mute or the chat filter. Kept on the server computer only (up to 10 MB), can be turned off or deleted. Moderators and up can read it.
- **Mod sets** (Mods): save the mods that are on now under a name, like "Drift night" or "Canyons cruise", and switch between sets in one click. Mods outside the set are turned off, not deleted, and light mode keeps working with every set.
- **Disk space on the Mods page:** how much room the mods take, how much is free on that drive (with a warning when it's almost full), and a **Biggest first** sort to find what to clear out. An upload that won't fit is refused with a clear message instead of filling the disk.
- **New website:** a short tour of the dashboard at the top, setup as four steps you click through, the main features side by side with their screenshots, copy buttons on every install command, and questions that open in place. The Help page groups its answers by topic and opens the matches as you search. The site is in English, German, Spanish, Hungarian and Polish: it opens in your browser's language and a picker in the top bar switches it. Sections slide in as you scroll, and headlines, feature rows and buttons animate when you point at them. It's built with React from `site/`, still works without JavaScript and respects "reduce motion".
- **"New in" on the Overview:** after an update the dashboard shows what's new in that version, in your language, until you press **Got it**. The website's "New in" section and this panel both come from a short hidden block in this changelog, so a release updates both by itself.
- **The dashboard runs on React now**, like the website: every page (Overview, Servers, Config, Mods, Players, Health, Updates, Logs, Notifications and Settings), logging in, the menu, server picker and security alerts. It looks and works the same, in the same languages. Pages now open straight away: the dashboard fetches them quietly in the background after you log in and remembers what each page showed, and while something is still loading you see the page's shape shimmering instead of "Loading…". The German, Spanish, Hungarian and Polish dashboard is now 99% translated. Its source is in `dashboard/ui`; the page is built from it automatically.
- **Glass look for the dashboard** (and the phone app, which shows the dashboard): frosted, see-through panels over a soft blue and orange glow, rounder buttons, and a floating menu bar on phones. It's the new default, in light and dark. The palette button at the bottom of the sidebar (or "Classic look" in the phone menu) switches back to the old look. If your system asks for less transparency, the panels turn solid.
- **Calmer pages:** a page slides in once when you open it. Parts that finish loading or refresh later appear in place instead of sliding in again, and saving something keeps your place on the page instead of jumping back to the top.
- **Games page** (new in the menu): everything players start themselves in the chat, with the results and leaderboards in one place. Lap times moved here from the Players page.
  - **Races:** `/race Canyon run 3` starts a 3-lap race on a track; everyone types `/race join` within 30 seconds, then a 5-second countdown. Checkpoints count in order, positions come from each car's own clock, results are announced with the gaps. Anyone or only admins can start one.
  - **Cops and robbers:** `/cnr start` (or `/cnr start 15` for 15 minutes), then `/cnr join` - add `cop` or `robber` to ask for a side. About one in three are cops; robbers get a 30-second head start. A cop busts a robber by staying within 10 m while the robber is stopped for 3 seconds. Cops get a hint where the nearest robber is every 30 seconds, robbers a warning when a cop gets close. No teleporting during a game. Distance, time and what happens to a busted robber can be changed.
  - **Speed traps:** an admin parks on a straight and types `/trap new Main straight`. Everyone driving through sees their speed; a new record is announced. `/trap` shows the fastest.
  - **Badges:** 13 to earn - first lap, track record, race wins, busts, getaways, 200 km/h, 100 and 1000 km, night owl and more. Announced in the chat, shown in player profiles, `/badges` in the game.
  - **Monthly seasons** (off by default): on the 1st, each leaderboard's winner is kept and gets a badge, and lap times, speed traps and win counts start again from zero. `/season` shows what's left and the last winners.
  - **On screen in the game:** the next checkpoint is drawn on the road as a tall coloured beam (yellow for a checkpoint, green for the lap or finish line, blue for the start), with a faint one for the checkpoint after it. A small panel at the top shows your race time, lap, position and how far the next checkpoint is, a big countdown before the start, and your result at the end. Timed laps outside races get the same timer with your best lap. In cops and robbers, COP (blue) and ROBBER (red) float above the players' cars, and your panel shows your side, the time left, how many robbers are free and a bar while a cop is stopping a robber. This comes with the small helper mod players already download for `/tp` and the chat suggestions, which is now also handed out whenever races, cops and robbers or lap times are on.
  - **Game chat in your language** (Config → Welcome message & announcements): pick German, Spanish, Hungarian or Polish, and everything the server says in the game - races, cops and robbers, votes, warnings, `/help`, the command hints while typing, badges - and the text on players' screens switches to it within 30 seconds. Your own welcome message and announcements are sent exactly as you write them.
  - **Championships:** start one on the Games page with a name ("Winter Cup") and every race with 2 or more drivers gives points by finishing place - 25-18-15-12-10-8-6-4-2-1, or 10-8-6-5-4-3-2-1. The points are announced after each race, players see the standings with `/champ`, and the page shows the table with wins and podiums. Starting a new one or ending it keeps the leader as the winner under Past championships.
  - **Raspberry Pi:** the Linux installer now notices the 32-bit Raspberry Pi OS (which on a Pi 4/5 looks 64-bit from the outside) and says to use the 64-bit one, instead of downloading a server that can't start. A Pi with less than 2 GB of memory gets a warning to keep it small.
  - **Set up other computers at home from the dashboard** (Servers → Other computers at home, owner only): the dashboard finds them on your network by itself and installs EasyServer on them over SSH, with the progress shown live and the new dashboard password at the end. **Update** later is one click: the password you type isn't saved; the dashboard leaves its own SSH key there instead. Works with:
    - **Raspberry Pi 4/5** (64-bit Raspberry Pi OS).
    - **Mini PCs and NAS boxes** with Ubuntu, Debian or OpenMediaVault (64-bit). TrueNAS, Unraid and Synology don't allow installing programs and are told so.
    - **Windows PCs** with Windows' own OpenSSH Server turned on (the page shows how). The install runs `install.ps1 -Unattended`, which has no setup window, keeps an earlier install's settings and makes a dashboard password. Log in with an administrator account.
  - **Ready-to-go Raspberry Pi SD card** (dashboard on Windows): put a microSD card in the PC, type your Wi-Fi and a user + password for the Pi, press **Make the card**. The dashboard downloads Raspberry Pi OS Lite (64-bit) from Raspberry Pi, checks it against their checksum before anything is erased, and writes it to the card after Windows asks you for permission. It also adds the settings for the Pi's first start: Wi-Fi, user, SSH on, and the dashboard's key. Start the Pi with the card and it shows up in the dashboard by itself and gets EasyServer installed. Only removable cards are offered. The Wi-Fi password goes on the card only as the WPA key made from it, and the Pi password only as a one-way hash; neither is stored in the dashboard. A Wi-Fi set to WPA3 only isn't supported (WPA2 and WPA2/WPA3 are).
  - **All your computers** (Servers, owner only): this computer and every computer set up from here, in one list. It shows whether each server runs, its players and map, and has **Start / Stop / Restart** for each. The dashboard reaches them with its own SSH key and leaves the command in that computer's dashboard folder; that dashboard carries it out within 10 seconds. Computers with an older EasyServer say to press Update first.
  - **Move this server to another computer** in one go (All your computers → **Move this server here**). The settings, mods, bans, allow-list, moderation, stats, championships, lap times, drift and race results go over. The other computer saves a backup of its own server first, checks every mod for viruses, puts everything in place and starts it. Then the server on this computer stops, and it stays off there, even after that computer restarts, until you press Start there and confirm (the Discord bot won't start it either). The AuthKey stays on the computer it was typed on; you're told when the new one still needs it.
  - **Backup copies** (Settings → Automatic backups → **Keep a copy somewhere else**): after every backup a copy goes to a USB drive or folder, or to another computer set up from here, and the last 7 are kept there. If this computer's disk dies, the backups survive. A failed copy (for example a USB drive that isn't plugged in) sends a notification.
  - **How long joining takes** (Mods): under the download size players see how long a new player waits for the mods, from your upload speed (or the mod download limit if it's lower), and which few mods are most of it.
  - **Health report:** new checks for backups that are only on this computer (or a failed copy), how long joining takes with your upload speed, and a server that was moved away. Problems have a **Fix it** button that opens the right page.
  - **Settings in three sizes:** **Normal** (notifications, phone app, password, backups), **Advanced** (adds security alerts, the team, two-step login, internet access, Discord bot, integrations, sleep and moving the server) and **Everything**. Your choice is remembered in that browser. The quick search (Ctrl+K) always finds every setting and shows them all.
  - The **Other computers at home** card stays small when there's nothing on your network; **Show** opens it.
  - **Google Drive backups** (Settings → Automatic backups → Google Drive): press **Connect Google Drive**, type the short code it shows at google.com/device and press Allow - like signing in on a TV, no password goes through the dashboard. Every nightly backup is then copied to a "BeamMP EasyServer backups" folder in your Drive and the last 7 of each server are kept. Before you connect it says how much space that takes; after, how much the copies use and how much of your Drive is free, with a warning when it's nearly full. EasyServer can only see the files it made itself (Google's `drive.file` access), nothing else in your Drive. **Rescue:** on a new computer, connect the same Google account and press **Restore** next to any backup in the Drive, even one from the old computer. The Health report counts the Drive as a copy somewhere else. Needs a Google app ID: the project's own, or your own (the steps are on the page).
  - **Events, bigger:** besides weekly, an event can be on **one date**. It can switch on a **game** while it runs (races, drift points or cops and robbers) and switch it off again after, and post the **results to Discord** when it ends: who came, the fastest laps and best drifts set during the event. A one-off event turns itself off when it's done. The Events card shows the last event's results.
  - **Public server page, bigger** (Settings → Public status page): an **About** text and a **Join our Discord** button, how long the first join takes, the next 5 events with their game, and the championship standings and best drifts on the current map (when lap times are public). Shared links show a preview with the title, players and map in Discord, WhatsApp and the like.
  - **Discord:** `/player name` shows a player's time played, last seen, best laps, best drift, championship place, top speed and badges, across all your servers. `/leaderboard` shows lap records, best drifts, the championship or the most played.
  - **Player profiles across servers:** a player's profile also lists their time, last visit, best lap and best drift on your other servers.
  - **Server templates, bigger:** two new ones (**Cops and robbers**, **Off-road**), and every template also switches on the games and lap times that fit and offers to open the mod browser with a matching search. The template in use is marked.
  - **Mods players don't use** (Mods): vehicle mods nobody spawned in the last 30 days, map mods for maps that aren't played (not the current map, rotation or an event) and mods that hold the same car twice, with how much download and joining time turning them off saves, and a **Turn off** button for each.
  - **Mod updates** (Mods): **Update all** downloads and virus-checks every repository mod that has a newer version in one go, and **Install updates by themselves** does it for you while nobody is playing - a running server restarts for them, and you get a notification with what changed.
  - **Drift scoring** (Games → Game rules, off until you turn it on): players get points for every second they slide sideways - more for a bigger angle and more speed - shown big on their screen. Straighten up and the drift is banked, hit something and it's lost. Each map has its own leaderboard on the Games page and with `/drift`, and a new record is announced to everyone. Scores no real drift could give are refused, and nothing counts during a race or cops and robbers.
  - **Live map:** every car on the map with a short trail, your tracks and speed traps, cops and robbers marked - updated every second while you look at it.
  - **Weekly recap** (off by default): once a week a short post to your Discord (or Telegram / webhook) about the week - who played most, new records, races, chases and badges. You see the post before it goes out and can send it by hand.
- **Lap times** (Games → Lap times): admins make a track in the game - `/track new <name>` at the start line, `/track cp` at each checkpoint, then `/track done` for a loop or `/track finish` for a sprint. Every lap on it is timed with the car's own game clock (lag doesn't change the time), skipping a checkpoint doesn't count, new records are announced in the chat and players see the top 3 with `/laps`. The dashboard shows the top 10 of each track, and can rename or delete tracks and clear or remove times. The best times can also go on the public status page.
- **Player profiles:** click any player's name on the Players page to see their play time, when they were first and last seen, their kicks, bans, mutes and reports, their best laps, and private notes your team writes about them ("warned twice about ramming").
- **Performance graphs** (Health page): processor, memory, upload, players and the players' average ping over the last 24 hours or 7 days, kept when the dashboard restarts. You get a notification when the players' ping stays above 250 ms for 5 minutes.
- **Quick search:** press Ctrl+K (⌘K on a Mac), or the search button, and type what you're looking for - "port", "ban", "backup", "laps" - to jump straight to that page and setting.
- **"Get your server ready" checklist** on the Overview: name the server, add an AuthKey, add mods, check friends can reach it, invite friends, get alerts on your phone. Each step ticks itself off when it's done, and you can skip steps or hide the list.
- **How to join, on the status page:** BeamMP has no links that open the game, so the public status page now says how to join - the name to search in the server list, and (if you turn it on) the address for Direct Connect, which is the relay's address when "Hide my IP" is on.
- **Undo instead of "Are you sure?"** when you delete a mod, a mod set or a plugin, clear the notifications or delete the chat history. It disappears at once and the message at the bottom offers **Undo** for a few seconds. Empty pages say what goes there and offer the button to add the first one, and a page or card that can't load says why and has a **Try again** button.
- **The dashboard moves more:** pages slide in when you open them, and buttons, cards and the menu react when you point at them, like on the website. Turned off when your computer asks for less motion.
- **Restore a nightly backup in one click** (Settings → Automatic backups, owner only): no more downloading it and importing it again. How things are right now is saved as a backup first, so a restore can be undone. If the backup has mods in it, you choose whether to put those back too.
- **Sleep PC** button on the Overview page (and so on the first screen of the phone app): puts the server computer to sleep in one tap, after asking. Wake it with the app's **Wake up** button or its power button. Shown to the owner and admins.
- Fixed: **Put the computer to sleep** did nothing on Windows (it failed before asking Windows, and still said it worked). It now sleeps, or says why Windows refused.
- **Check new mods**: the mod check button on the Mods page now only checks mods that are new or changed since their last check (mods were already only checked once when added). **Check all again** still checks every mod, e.g. after your antivirus got new virus definitions.
- **"Hosted with BeamMP EasyServer"**: a small link at the bottom of the public status page and one line at the end of the **Copy invite** message, so players who want their own server can find it. One tick-box turns it off (in the invite window, or on the status page settings).
- **Credits** section in the README for everything EasyServer builds on.
- Linux: `Resources/Server` is now writable for the dashboard (needed for plugins) - run the installer once more to update an existing install.
- **Security (found in a review of every feature):**
  - Mac: the dashboard no longer gives "you're sitting at the server" trust to local connections on a Mac (there, every device arrives through the Mac's port forwarder as a local address), and "Internet access" to the dashboard can't be switched on. Don't forward the dashboard port on a Mac.
  - Wake helper (Windows): the downloaded Python must carry the Python Software Foundation's signature before it's used, like in the main installer.
  - Website: the visit counter script is pinned to a fixed version with an integrity check, so a changed script can't run on the download page.

## 1.14.0 - One-click port forwarding, invites, mod browser

- **Only open the port when it's needed** (the new default): the router port opens when you copy an invite, press Open, or a friend types `/join` in your Discord, stays open while anyone plays and closes 30 minutes after the last player leaves. "Always open" is one click away on the Health page.
- **Discord `/join`**: anyone in your Discord server can open the server for 2 hours. You get a notification saying who did.
- **Two versions from now on: Stable and Rolling, both free for everyone.** Stable is the tested one (the release marked *Latest*, the `stable` branch). The Rolling release is the newest code as soon as it's made - pick it on the Updates page → **Version** and the dashboard tells you when a newer one is out (it may have bugs; installing Stable over it keeps your settings and mods). EasyServer is fully free for now: the supporter licence box is hidden.
- **BeamMP-only guard** (Settings → Security, off by default): port scanners and bots knock on any open port and hang up within a second, real players stay connected. An address that keeps knocking without ever staying to play is blocked by the firewall - 1 hour, then 6 hours, then a day if it comes back. Your home network and anyone who has played on the server are never blocked, and you can unblock an address (or mark a friend's IP as "never block") in one click. On Linux the root helper adds the nftables rules; on Windows a small firewall task (set up by the installer, runs as SYSTEM from a folder only administrators can change) does it.
- **Automatic port forwarding** (Health page): "Open port 30814 automatically" asks your router to forward the game port (TCP + UDP) to this computer with UPnP - no router settings page. Every server's port is opened, the forward is checked every 20 minutes and put back after a router restart, and turning it off closes it again. If the router has UPnP switched off, or another device already uses the port, it says so and what to do instead. Off while "Hide my IP" is on (not needed there).
- **Copy invite** (Overview): a ready-to-paste message for Discord or WhatsApp with the server name, the address and port for Direct Connect, the map, players online and the mod download size. Switch to "Same Wi-Fi" for friends at home, and add your own line (rules, a Discord link). With "Hide my IP" on it uses the relay address.
- **Mod browser** (Mods → Browse mods): look through the official BeamNG mod repository by category (vehicles, maps, skins, props ...) sorted by downloads, rating or date, search it, or paste a link to any mod page - then **Install**. The mod is downloaded, virus-checked like an upload and ready for players; mods you already have are marked.
- **New logo** in the dashboard, the phone app icon and the website.
- **The installer asks how friends outside your home should get in**, in plain words: *Do it for me* (the dashboard opens the game port on your router only when needed - the new default), *I'll do it myself* (the install window shows your router's address, the port and what to type in, and the help page opens), or *Not now*. Changeable later on the Health page.
- Fixed: the Windows installer said "The dashboard did not start" when the dashboard was running with HTTPS on.


## 1.13.0 - Command suggestions in the chat

- **Command suggestions**: when players type `/` in the game chat, a list of this server's commands appears above the chat box with what each one does. It narrows down as you type and also finds typos (`/rpeair` shows `/repair`). **Tab** completes, **↑ ↓** choose, **Esc** closes. Admins also see the admin commands. On by default (Config → In-game tools); players get it through the same tiny helper mod as /tp and /repair (about 4.5 KB).
- **"Did you mean ...?"**: a mistyped command (`/tpacept`, `/hlep`, `/kik`) gets a private hint with the right command instead of being posted in the chat for everyone. Commands that aren't close to any EasyServer command are left alone, so other plugins' commands keep working.
- **/help** now lists every command that's switched on, one per line with what it does.

## 1.12.1 - Stay logged in

- **Stay logged in on this device** (login page): your own phone or computer logs in by itself for 30 days after the last visit - also after the dashboard or the computer restarts. On by default in the Android app, off in browsers. Only a fingerprint of each device is stored, never the login itself.
- **Remembered devices** (Settings): see every phone and browser that stays logged in, with when and from where it was last used; forget one you lost, or all of them. Logging out, changing the password, or deleting an account forgets its devices. Extra accounts' devices only work on your home network, like their passwords.
- **Password managers**: the browser now offers to save the dashboard password (Chrome, Edge, Firefox, Safari, and Google / Samsung autofill on Android).
- **Android app**: keeps you logged in when the app is closed.
- **HTTPS fix**: with HTTPS on, opening `http://` (for example the desktop shortcut or an old bookmark) showed "connection reset". It now goes to the `https://` address instead.

## 1.12.0 - Teleport, repair, light mode

- **In-game tools** (Config, off by default): `/tp name` with `/tpaccept` / `/tpdeny` and a wait between teleports; repairing set to Normal, Realism (reset keys off, `/repair` every few minutes) or Hardcore (no resets, no repairs). Uses a 2 KB helper mod that EasyServer adds and removes by itself and players download automatically.
- **Light mode for map mods** (Mods page): players only download the map mod of the map being played; the others come back by themselves when their map is picked (Config, vote, rotation, events). Shows how much download it saves.
- **Map statistics** (Players page): hours played, players, average stay, peak and time on for every map, for 7 / 30 / 90 days.
- **Log explainer** (Logs page): "Explain the whole log" groups every error and warning with what it means and what to do; click a red or yellow line to explain it. The automatic hints use the same, much bigger list.
- **Status page**: now also lists the mods and the download size (can be turned off).

**Security fixes** (found by attacking a test install):
- Log explainer: a player could slow the dashboard down for many seconds by writing specially crafted chat (chat ends up in the server log). Lines are now cut to 400 characters, the patterns are bounded and reading stops after 4 seconds.
- An AuthKey written with single quotes, triple quotes or a lower-case `authkey` was not hidden in diagnostic reports and the config history (which viewers can read). Every TOML form is hidden now.
- A modified game client could fire the plugin's internal timer events (fake player counts in the statistics, a lot of disk writes, skipping countdowns). The plugin now ignores timer events sent by players.
- The custom alert webhook can only reach internet addresses - not this computer, the home network or cloud-internal addresses - and doesn't follow redirects.
- `/tp` requests have a 15-second cooldown and one open request per player, so nobody can flood someone's chat with them.
- Guests never get admin rights or the maintenance bypass, even with an admin's name.
- Chat bridge: players can't post disguised links (`[free mods](https://...)`) into your Discord any more.
- Wake helper: refuses `/start` when it was paired before a Discord server was picked, instead of answering in any Discord server.
- Windows installer: the downloaded Python and Visual C++ files must carry a valid signature from the Python Software Foundation / Microsoft before they run, and get random temp names.
- Mods named after reserved Windows devices (`CON.zip`, `NUL.zip` ...) are refused.

## 1.11.0 - Admin tools

- **Server health report** (the Network page is now **Health**): internet connectivity, the BeamMP backend, the server process, the game port, config, AuthKey, stats plugin, mods, outside reachability, disk and memory - each Passed / Warning / Failed with the fix. Checked every 30 minutes; when something starts failing you get a notification and a **diagnostic report** is saved (the last 10 are kept, downloadable, with keys, passwords and addresses removed).
- **Connection doctor**: "Someone can't join?" - type a name and it explains why their last join failed and what to do.
- **Users & roles** (Settings, owner only): extra logins for moderators (kick, mute, ban, who can join, restart, maintenance), viewers (read-only) and admins. Extra accounts only work from your home network; the user list is signed against tampering. Every request is checked against the role.
- **Activity log** (Logs page): who did what and when, from the dashboard, Discord and the game, including logins.
- **Maintenance mode** (Players page): only admins and listed players can join, everyone else gets your message; online players get a 10-second warning. Shown in the Discord status message and on the status page.
- **Security presets** (Config): Most secure, Public but safe, Friends only, Open to everyone, Weak computer.
- **What changed?** (Config): the last 40 versions of the config with who changed it, a setting-by-setting comparison (also between two servers) and one-click restore.
- **Copy a server**: create a new server as a copy of an existing one (config, who can join, moderation, bans, messages, events, restarts).
- **Announcements at set times** (Config) - in the game chat and optionally Discord.
- **Advertise events automatically** (Settings): posted to Discord / Telegram / webhook when planned and the day before, plus in-game reminders in the last 3 hours.
- **Telegram and webhook alerts** (Settings): Telegram through your own bot (finds the chat by itself) and any incoming webhook - Slack, Mattermost, Rocket.Chat, Google Chat, Teams, Home Assistant, n8n, Zapier ...
- **Public status page** (Settings, off by default): `/status` and `/status.json` with state, players, map, next event and 30-day uptime. No login, no addresses.
- **Modpack** (Mods page): download all enabled mods as one .zip with checksums, and import a modpack into another server (virus-checked).

## 1.10.0 - Sleep & wake-up

- **Auto-sleep** (Settings -> Sleep & wake-up, off by default): the server computer goes to sleep when nobody has played for 5 minutes to 24 hours, optionally only between certain hours. It never sleeps while someone is online, an event runs or starts within 30 minutes, the dashboard is being used or a server is being started from Discord. **Sleep now** button and `/sleep` in Discord (Manage Server only).
- **Wakes up by itself** 10 minutes before every scheduled event and optionally every day at a set time (Linux: the computer's alarm clock; Windows: a wake timer).
- **Wake-on-LAN**: the dashboard finds the network cable adapter, shows its MAC address and turns Wake-on-LAN on (Linux: ethtool, kept on after reboots and by NetworkManager; Windows: adapter power settings, asks for permission). Warns on Wi-Fi, with BIOS tips.
- **Wake-on-LAN compatibility score** (0-100): checks the network cable, the network chip, whether Wake-on-LAN is on and stays on after a restart, the sleep mode (classic S3 / deep or modern S0 / s2idle), whether a laptop is plugged in, a way to wake it from outside, and whether it has ever woken up. Every problem says exactly what has to be changed.
- **Router guide** with the steps for FRITZ!Box, ASUS, TP-Link, Ubiquiti, MikroTik, OpenWrt, Netgear and others.
- **Wake helper** (new, optional): a small program for a Raspberry Pi or any always-on PC at home. While the server computer sleeps it answers `/start` and `/status` in Discord and the **Wake up** button in the phone app, from anywhere and without port forwarding. Paired with a code from the dashboard; "Test the helper" checks it. `BeamMP-EasyServer-WakeHelper.zip` is attached to every release.
- **Android app**: when the server doesn't answer it shows a **Wake up** button (Wake-on-LAN on the home Wi-Fi, the wake helper from anywhere). Scan the QR code again to get it.
- The installed web app (iPhone home screen) shows a "server is asleep" page with a Wake up button instead of a broken dashboard.
- After waking up the dashboard reconnects the Discord bot, updates DuckDNS and the live status message (which says "asleep" while the computer sleeps). New notification type "Sleep and wake-up" (off by default).
- Linux: the installer now installs `ethtool`. A laptop set to "never sleep" still never sleeps by itself - only auto-sleep and Sleep now can put it to sleep.

## 1.9.0 - Phone app and mod updates

- **Android app**: `BeamMP-EasyServer.apk` is attached to every release (built by GitHub from `android/`). Scan the QR code under Settings -> Phone app with the phone's camera and the app connects to your dashboard. It remembers the dashboard's certificate fingerprint, so it only ever talks to your server - no "unsafe certificate" warnings, and nobody can pretend to be your server.
- **iPhone (and Android without the .apk)**: the dashboard can be added to the home screen and opens full screen with its own icon, like an app.
- **Push notifications on the phone** through the free **ntfy** app (Android and iPhone): every notification you turned on, even when the dashboard isn't open. Scan a QR code to subscribe; the private topic is stored encrypted.
- **Mod update check** (Mods page): mods from the BeamNG repository are checked once a day. When a newer version is out you get a notification and an **Update** button - the new version is downloaded, virus-checked and swapped in. Mods from elsewhere can't be checked.

## 1.8.0 - Discord chat, events and graphs

- **Discord chat bridge** (Settings -> Discord bot): the game chat shows up in your Discord channel, and messages written there appear in the game as `[Discord] name: text`. Commands, muted players and filtered words are never sent, and nobody can be pinged from the game.
- **Live status message**: one message in your Discord channel shows every server, its players, CPU, memory and the next events, and updates itself every minute. Works with just the webhook.
- **New Discord commands**: `/top` (who played the most in the last 30 days), `/events` (what's coming), and `/whitelist add|remove|list|on|off` for people with Manage Server.
- **Scheduled events** (Config -> Events): weekly events like "Friday 20:00 drift night". They're announced in Discord (optionally with @everyone) and the game chat, then the server switches to the event's map and turns on its mods, and switches back when it's over. "End now" stops one early. Map rotation pauses during an event.
- **Graphs** (Settings -> Computer load): processor, free memory, upload and players for the last 24 hours.

## 1.7.0 - Rotation, messages, backups, fixed address

- **Server templates** (Config): one click sets up a Drift, Racing, Roleplay or Chill server - player limit, car cleanup, AFK removal, chat tags, chat rules, welcome message and tips, and optionally the map.
- **Map rotation** (Config, off by default): switch to the next map in your list every 1-24 hours, with a countdown in the chat. Can wait until nobody is online.
- **Welcome message** for new players and **announcements** that go to everyone every 5-120 minutes, in turn. `{name}` and `{players}` are filled in. Work right away, no restart.
- **Nightly backups** (Settings, on by default): every server's settings, allow-list, bans, moderation, messages and rotation are saved at 03:30, optionally with mods. The last 7 are kept; download one or restore it with Import. Export and Import now include these files too.
- **Fixed address with DuckDNS** (Settings): friends join at `yourname.duckdns.org` and it keeps working when your home IP changes. The dashboard updates DuckDNS by itself.
- **Low-resource warnings**: a notification when the computer runs out of memory, the processor is maxed out for 5 minutes, or the server uses almost all of your upload - with a suggested player limit. Enter your upload speed from a speed test for the upload warning.

## 1.6.0 - Discord commands

- **Discord bot** (Settings -> Discord bot, off by default): control your servers from Discord with slash commands.
  - `/status` shows every server with its state, online players, map, CPU, memory and uptime. Anyone in your Discord can use it.
  - `/start`, `/stop` and `/restart` (with a server picker if you run several) only work for people with **Manage Server** in your Discord, or the Discord users you allow in the dashboard. Players in the game get a chat message before a stop or restart.
  - The bot only answers in the one Discord server you pick, so nobody else can use it by adding your bot to their Discord. A server has to be started from the dashboard once (to check its settings) before Discord can start it.
  - It connects out to Discord, so no port forwarding is needed. The bot token is stored encrypted like your other keys.

## 1.5.0 - Moderation, anti-bot, scheduled restarts

- **Moderation (Players page):** see who's online and kick, mute or ban them. Bans for 1 hour to forever, with a reason players see. Ban list with unban. Send a message to the game chat.
- **Admins** (Config -> Moderation) can `/kick`, `/ban`, `/mute`, `/unmute` and `/unban` from the game chat; their bans are saved in the dashboard.
- **Chat filter** and **anti-spam** (off by default).
- **Anti-bot** (off by default): a one-time join check (`/verify 1234` in chat), blocking guests, a limit on players from one internet connection, and a limit on new players per minute (with a security alert). Cloudflare can't protect game servers, so this works inside the game.
- **Scheduled restarts** (off by default): daily or every 1-12 hours, with a countdown in chat or only when nobody is online. Optionally **install BeamMP updates automatically** at that restart.
- **Address change warning:** a notification when this computer's home network address or your public IP changes, with the new address and how to keep it fixed (DHCP reservation).
- New notification switches: moderation, address changes, scheduled restarts.
- **Check the settings before the first start:** the first time you start a server, the dashboard shows its key settings (name, map, public/private, AuthKey, two-step login, internet access, anti-bot, car cleanup...) and you confirm them once.
- **IP addresses are blurred** everywhere in the dashboard (overview, network page, logs, notifications) until you click them - handy when you share your screen or a screenshot.

## 1.4.0 - Cars & chat

New card **Config → Cars & chat**. Everything runs in the server plugin: players don't need to install anything, and changes work without a restart.

- **Scheduled car cleanup - on by default.** Removes all cars every day at 04:00, or every 1, 2, 3, 4, 6, 8 or 12 hours if your server is busy. Players get a countdown in the chat first (30 minutes by default, adjustable), then 15, 10, 5, 2, 1 minute, 30 seconds and 10…1.
- **Remove abandoned cars** (off by default): cars that haven't moved for 5 minutes (adjustable) are removed, with a warning to the owner 1 minute before.
- **Chat commands** (off by default): `/countdown` for races, `/tag` chat tags like `[DRIFT]`, `/top` server records (top speed, distance, longest drive without a reset - also on the Players page) and `/help`.
- **Mods page** shows how much players have to download before joining, and can add it to the server description ("| Mods: 1.2 GB").
- The installer now also updates the plugin on extra servers made in the dashboard (before, only the main server got plugin updates).

## 1.3.0 - Hide your IP (DDoS protection)

New section **Settings → Hide your IP (DDoS protection)**. Everything in it is **off by default**, and the settings page explains the trade-off: much less chance of a DDoS hitting your home, but more lag.

- **Hide my IP:** players join through a relay (playit.gg, a VPN with port forwarding, or your own VPS) instead of your home address. Enter the relay's address and port, and the dashboard, Discord join alerts and the network check give players that address instead of your home IP.
- **Test the relay** checks every server through the relay and shows roughly how long the detour takes.
- The **Network** page checks for leaks while it's on: a router port forward that still exposes your home, or your home IP showing up in the public server list.
- **Flood protection (Linux):** optional per-address limits on the game ports (about 20 new connections a minute, about 1000 packets a second). Floods from single computers are cut off and raise a security alert. Your home network is never limited.
- Flood alerts now suggest restarting your router (most providers then give you a new IP address).
- New guide: [PROTECT-YOUR-IP.md](PROTECT-YOUR-IP.md) - relays, VPNs with port forwarding, WireGuard on a VPS, OpenWrt and what each one really protects against.

## 1.2.3 - QR code for two-step login

- Settings → Two-step login now shows a QR code you can scan with your authenticator app, instead of only a key to type.
- The setup explains that clicking "Set up" again makes a new key (only the key on screen works).

## 1.2.2 - Security fix

- Dashboard: when a request was refused before it was read completely (for example the "create password" form sent twice), the rest of it - which could contain the password - was taken as the start of the next request, shown in an error page and written to the log. Such connections are now closed, error pages no longer repeat what was sent, and the log only records the method and path.
- The "Create password" button can't be clicked twice while it's saving.

**If you set your dashboard password with 1.2.1 or earlier,** update, then change the password under Settings, and on Windows delete `C:\BeamMP-Server\EasyServer\data\dashboard.log`.

## 1.2.1 - Windows fixes

- Windows: the installer now checks that the dashboard really started. If it didn't, it says so and shows the reason.
- Windows: the dashboard writes its messages and errors to `EasyServer\data\dashboard.log` (before, a crash at startup left no trace).
- Windows: the installer finds your public IP address more reliably (it tries three services).

## 1.2.0 - Security release

**Everyone should update.** Run the installer again (Linux: `sudo beammp update` updates only the BeamMP server, so run the install command again; Windows: run `Install-BeamMP-Server.bat` again). Your settings, mods and keys are kept.

### New: security alerts (on by default)
- Alerts for password guessing, websites probing the dashboard ("DNS rebinding"), mods that fail the virus check, tampered game-server files, zip bombs in imported backups and connection floods.
- Sent to every channel you set up: a red banner in the dashboard, Discord, email and (optional) browser pop-ups.
- Repeated every 15 minutes until you click **Got it - stop alerts** (or the link / pop-up). Both switches are under Settings -> Security alerts.

### Security fixes
- **Linux:** a hacked game server or a malicious Lua plugin could use file links to make the system (root) change or take over system files - when the server started, when extra servers were created or deleted, during updates, with the `beammp` command and when re-running the installer. Root now never works on files inside the game server's folders.
- **Windows:** the install folder could be changed by every user of the PC. It is now locked to you, administrators and SYSTEM.
- Dashboard login with two-step codes no longer reveals when the password part was right.
- The dashboard now blocks requests from other websites (DNS rebinding); the first password can only be set on the server computer itself.
- Imported backups can no longer redirect your saved email password to another mail server, and zip bombs are skipped.
- Backups no longer pick up the dashboard's HTTPS key through links planted by the game server.
- Player names are cleaned before they are sent to Discord or email (no fake links or @everyone).
- Lockouts also cover whole networks; connection floods are limited.
- Changing the mail server now asks for the email password again.
