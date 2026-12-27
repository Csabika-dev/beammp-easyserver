# BeamMP EasyServer

[![Tests](https://github.com/Csabika-dev/beammp-easyserver/actions/workflows/tests.yml/badge.svg)](https://github.com/Csabika-dev/beammp-easyserver/actions/workflows/tests.yml)
[![Latest release](https://img.shields.io/github/v/release/Csabika-dev/beammp-easyserver)](https://github.com/Csabika-dev/beammp-easyserver/releases/latest)

**🌐 Website:** [csabika-dev.github.io/beammp-easyserver](https://csabika-dev.github.io/beammp-easyserver/) · **Found a bug?** [Open an issue](https://github.com/Csabika-dev/beammp-easyserver/issues/new/choose) · **Server not working?** [Fix guides](https://csabika-dev.github.io/beammp-easyserver/guides.html) · **Want to help?** [CONTRIBUTING.md](CONTRIBUTING.md)

[![▶ Watch the 2-minute setup video](docs/img/setup-video.jpg)](https://youtu.be/DWD9HcW1OIc)

**▶ [Watch the setup video on YouTube](https://youtu.be/DWD9HcW1OIc)** - from download to a running server in about 2 minutes.

**🖱️ Try the [live demo](https://csabika-dev.github.io/beammp-easyserver/demo/)** - click through the real dashboard with made-up data. Nothing to install, and nothing you do there reaches a game server.

**Host your own BeamNG.drive multiplayer (BeamMP) server in one click, on Windows, Linux or a Mac - and run it from a web dashboard on your PC or phone.**

No config files and no command line needed. The installer downloads the newest official BeamMP server, asks a few simple questions (name, map, player count), sets everything up and starts it. After that you do everything in the dashboard: mods, maps, players, moderation, Discord, backups, health checks and more.

<img alt="The EasyServer dashboard (demo server)" src="docs/img/overview-dark.webp">

> Not affiliated with or endorsed by the BeamMP team. This only automates the setup of the official [BeamMP server](https://github.com/BeamMP/BeamMP-Server).

## What you get (30-second version)

- **⚡ Set up in about 5 minutes** - one installer for Windows, Linux or Mac, or Docker and a Pterodactyl egg for hosting panels. No config files, no command line. Already run a BeamMP server? Import its settings, AuthKey and mods; your old folder is not changed.
- **📱 Dashboard on your PC or phone** - start / stop / restart, switch the map in one click, see who's online. Stay logged in, or use the Android app. In 11 languages, the game chat too.
- **🖥️ Several servers on one computer** - each with its own port, mods and CPU / RAM / download limits. Move everything to another computer with one export file.
- **🧩 Mods made easy** - drag & drop, every mod virus-checked, browse the BeamNG mod repository, one-click or automatic updates, warnings for mods that may be broken. Ten ready-made car packs and five map packs from the official BeamNG repository, and your own mod packs to switch in one click.
- **🔌 Friends can join** - a health check tells you what's wrong (AuthKey, port, firewall) and can open the port on your router in one click. Router can't forward ports (CGNAT)? Switch on **Join without port forwarding**, a tunnel through playit.gg (off by default; needs their paid plan).
- **🛡️ Moderation** - kick, mute, ban, friends-only or invite-only, anti-bot and chat filter presets, in-game admin commands, player reports, vote kick and a chat history you can search. Off by default: reserved places for your people, AFK kick, high-ping kick, server rules and ban appeals.
- **💬 Chat, maps and cars on their own** - a welcome message, announcements every few minutes or at set times, map votes, map rotation, scheduled car cleanup and restarts, and day and night votes.
- **🎮 Games for players** - races, cops and robbers, infection, demolition derby, king of the hill, hide and seek, speed traps, drifting and badges, all started in the chat; tournaments with `/champ join`; `/tp` and `/repair`; results cards for Discord and a stream overlay for OBS.
- **💰 Credits and rewards** (off by default) - players earn credits and unlock the cars you put a price on; a daily reward for coming back; daily and weekly challenges, titles and name colours, lap boards per car class, delivery jobs, track of the week, bounties and public player pages.
- **🚓 Roleplay mode** (off by default) - player police with `/duty`, pull-overs, tickets and arrests; speed zones with fines, a wanted level, and a limit on free resets. Experimental and off: AI traffic, a background traffic game on Windows, and AI police.
- **🎨 Server styles** - one click sets up a drift, race, cruise and roleplay, or derby server. You see every change first and can undo it for 24 hours.
- **🚗 Vehicle rules** - block props, big physics props, trailers or any car; limit props and trailers per player; heavy mod cars are found automatically; stop spawn spam.
- **🔌 Server plugins** - install community plugins (CareerMP, freeRoamMP, BeamJoy …) from their authors' GitHub pages in a few clicks, turn them off and on, see their errors.
- **🔔 Notifications & Discord** - crashes, joins and updates on Discord, email, phone or Telegram; a weekly report; a Discord bot with `/status`, `/start`, `/join`; Discord roles for your champions; events with sign-up and Discord pings.
- **🩺 Help when something goes wrong** - **Explain the whole log** in plain English, 24-hour graphs of processor, memory, upload and players, a "someone can't join?" check, and **What changed?**: every settings change, with compare and one-click undo.
- **💾 Safe by default** - automatic backups, encrypted keys, two-step login, a team with roles (admin / moderator / viewer or your own, per server), invite links and Sign in with Discord.
- **💸 Free** - open source, no ads, no account.

Details for every item are further down - or watch the [setup video](https://youtu.be/DWD9HcW1OIc).

## Quick start

1. **Get a free AuthKey** at [keymaster.beammp.com](https://keymaster.beammp.com) (log in with Discord → **Keys** → **+** → copy it).
2. **Install:**
   - **Windows:** download `BeamMP-EasyServer-Windows.zip` from the [latest release](https://github.com/Csabika-dev/beammp-easyserver/releases/latest), extract it (right-click → **Extract All**), double-click `Install-BeamMP-Server.bat`. Windows may show a blue box, "Windows protected your PC", because EasyServer is free and not signed: click **More info** → **Run anyway**, then **Yes** on the next question.
   - **Linux:** `curl -fsSL https://raw.githubusercontent.com/Csabika-dev/beammp-easyserver/stable/linux/install.sh | sudo bash` - it asks for your computer's password. Nothing shows while you type. That's normal: type it and press Enter.
   - **Mac:** `curl -fsSL https://raw.githubusercontent.com/Csabika-dev/beammp-easyserver/stable/mac/install.sh | bash` - see [Mac](#mac).
   - **Docker or Pterodactyl:** see [Docker and Pterodactyl](#docker-and-pterodactyl).

   **Which version?** Everyone gets **Stable** - the tested version (the release marked *Latest*, and the commands above).
3. **Open the dashboard** at `http://localhost:30815` on the server computer (Windows: the **BeamMP Dashboard** shortcut), and you're running. From other devices at home use `http://<server-ip>:30815`.
   - **Windows:** the first time, you create your password.
   - **Linux and Mac:** the installer makes your first password and shows it **once**, near the end of the install (the line that starts with **Password:**). Write it down. Forgot it? Click **Forgot your password?** on the login page to see what to do. Linux: `sudo beammp reset-login`. Mac: `limactl shell easyserver -- sudo beammp reset-login` in Terminal.

Then work through the [guides](#-guides) below - start with [Let friends join over the internet](#let-friends-join-over-the-internet).

## Contents

- [What you get (30-second version)](#what-you-get-30-second-version)
- [The dashboard at a glance](#️-the-dashboard-at-a-glance)
- [Installing](#installing) - [Windows](#windows) · [Linux](#linux-recommended-for-a-dedicated-server) · [Mac](#mac) · [Docker and Pterodactyl](#docker-and-pterodactyl)
- [📖 Guides](#-guides) - step by step for every feature
- [Feature reference](#feature-reference) - cars & chat, day and night, moderation, anti-bot, AFK kick, high-ping kick, server rules, ban appeals, reserved places, vehicle rules, events, tournaments, credits, challenges, delivery jobs, track of the week, bounties, roleplay, privacy
- [Mod virus check](#️-mod-virus-check) · [Encrypted keys](#-your-keys-are-encrypted) · [Security](#how-its-built-security)
- [Roadmap](#️-roadmap) · [Credits](#-credits) · [Support](#️-support-the-project)

---

## 🖥️ The dashboard at a glance

| Page | What you can do |
|---|---|
| **Overview** | Status, who's online, uptime, start / stop / restart, switch the map in one click, **Copy invite** (a ready-to-paste Discord message with the address) |
| **Servers** | Run several servers on one computer, copy a server, CPU / RAM / download limits per server, **import a BeamMP server you already run**, **install EasyServer on other computers at home** (a Raspberry Pi, a mini PC or a Windows PC) and start / stop their servers from one list |
| **Config** | **Server styles** (a whole server set up in one click, with undo), every server setting in a simple form (or as text) with plain-English checks; who can join, **reserved places**, map vote, **events with sign-up** and Discord pings, map rotation, templates, **security presets**, **teleport & repair**, **day and night votes**, **server rules**, **AFK kick**, **high-ping kick**, **prop and trailer limits**, announcements, restarts, moderation & anti-bot, and **"What changed?"** with one-click undo |
| **Mods** | Drag & drop mods (each one virus-checked), **browse and install mods from the BeamNG repository**, turn them on/off, **ready-made mod packs**, **your own mod packs** (switch between saved groups of mods), disk space, **light mode** for map mods, **mod updates** (by hand, while nobody plays, or always), **"may be broken" warnings**, share codes and .zip modpacks, **server plugins** |
| **Players** | Players per day, busiest hours, top players, **who comes back** week by week, server records, **per-map statistics**, each online player's ping, kick / mute / ban, **ban appeals**, **maintenance mode** |
| **Games** | Live map, races, championships and **tournaments**, cops and robbers, **party games** (infection, demolition derby, king of the hill, hide and seek), speed traps, drifting and badges, **credits and garage** (players unlock cars, a **daily reward** with a streak), **daily and weekly challenges**, **titles and name colours**, **lap times per car class**, **delivery jobs**, **track of the week**, **bounties**, **roleplay mode** (police, speed zones, reset limits; experimental AI traffic), **public player pages** - with **Share** pictures, **results cards** for Discord and a **stream overlay** for OBS |
| **Health** | **Health report** (internet, BeamMP backend, server, port, config, AuthKey, plugin, mods, reachability, disk, memory), **diagnostic reports**, the **"someone can't join?"** doctor, the port checker, **automatic port forwarding (UPnP)** and **Join without port forwarding** (a tunnel through playit.gg, off by default), plus **Send feedback** (a bug or an idea, sent through GitHub) |
| **Updates** | New BeamMP server and EasyServer versions, one-click server update. The owner can turn on **automatic EasyServer updates** (off by default): new Stable versions then install by themselves at night when nobody is playing, with a backup and an automatic step back if the new version doesn't start. An update everyone must install (security or license) shows a red banner on every page until you update |
| **Logs** | Live server log with a **log explainer**, plus the **activity log** (who changed what) |
| **Notifications** | Crashes, updates, blocked mods, failed logins, joins, health problems ... sent to Discord, email, phone, Telegram or any webhook if you like |
| **Settings** | Alerts, **weekly report**, password, two-step login, **users & roles**, access from the internet (HTTPS), hide my IP, automatic backups (with a copy on a USB drive or in Google Drive if you like), DuckDNS, Discord bot, **Discord role rewards**, phone app, **public status page**, sleep & wake-up |

In English, German, Spanish, Hungarian, Polish, French, Brazilian Portuguese, Turkish, Russian, Czech and Italian - the game chat too (more languages are one file each - see `dashboard/lang/README.md`). Dark and light mode, works on phones (Android app, or add it to the iPhone home screen). Before anything changes your network the dashboard shows exactly what will change and asks first. Your router is only changed if you pick **Do it for me** in the installer, or click "Open port 30814 automatically" later (and the port is closed again when you turn it off).

**Can't find a card?** The **Settings** page shows only the everyday cards at first: press **Everything** at the top of the page to see them all. Or press **Ctrl+K** (**⌘K** on a Mac) or the **Search** button and type a word like "port", "ban" or "backup": it takes you to the right page and card.

---

## Installing

### Before you start: get your free AuthKey (1 minute)

1. Go to **https://keymaster.beammp.com** and log in with Discord
2. Click **Keys**, then **+**, give it any name
3. Copy the key; the installer will ask for it

### Windows

1. Download **BeamMP-EasyServer-Windows.zip** from the [Releases page](https://github.com/Csabika-dev/beammp-easyserver/releases/latest) and extract it (right-click the zip → **Extract All** → **Extract**)
2. Double-click **`Install-BeamMP-Server.bat`** in the new folder (not inside the zip)
3. Windows may show a blue box, "Windows protected your PC", because EasyServer is free and not signed. Click **More info**, then **Run anyway**. (Or a "Security Warning" box: click **Run**.)
4. Click **Yes** when Windows asks for permission
5. Fill in the window (paste your AuthKey, and pick another **Install folder** if you want the server on another drive) and press **Install**. Cars per player, the port and the VirusTotal key are under **More options**.
6. A second window asks how friends outside your home get in: **Do it for me (recommended)**, **I'll do it myself** or **Not now**. Pick one and press **Continue**. You can change it later on the dashboard's **Health** page.

That's it. You get the shortcuts **Start BeamMP Server**, **BeamMP Dashboard** and **BeamMP Server Folder** on your desktop.

It also handles:
- The **web dashboard** (a small portable Python is downloaded for it; it starts when you log in). The first time you open it, you create a password
- A **Drop BeamMP Mods Here** desktop icon: drag mod zips onto it (each one is virus-checked first)
- Your AuthKey and VirusTotal key are stored **encrypted**
- Microsoft Visual C++ Runtime (installed automatically if missing)
- Windows Firewall rules for the server port
- Optional auto-start when you log in

| File | What it does |
|---|---|
| `Install-BeamMP-Server.bat` | Install, or change settings later (run it again) |
| `Add-Mods.bat` | Drag mod .zip files onto it (same as the desktop icon) |
| `Reset-Dashboard-Login.bat` | Forgot the dashboard password or lost your two-step phone. Also turns off two-step login, access from the internet and **Join without port forwarding** |
| `Update-BeamMP-Server.bat` | Download the newest BeamMP server |
| `Uninstall-BeamMP-Server.bat` | Remove everything |

### Linux (recommended for a dedicated server)

Linux runs the server in the background as a service. It starts by itself when the computer boots, and it runs well on old laptops and PCs.

#### Option A: one command

Open a terminal and paste:

```bash
curl -fsSL https://raw.githubusercontent.com/Csabika-dev/beammp-easyserver/stable/linux/install.sh | sudo bash
```

It asks for your computer's password (the one you log in with). Nothing shows while you type. That's normal: type it and press Enter.

#### Option B: download and run

1. Download **BeamMP-EasyServer-Linux.zip** from the [Releases page](https://github.com/Csabika-dev/beammp-easyserver/releases/latest) and extract it
2. Double-click **`install.sh`** and choose **Run in Terminal**
   - Doesn't run? Right-click inside the folder → **Open in Terminal**, then type `bash install.sh` and press Enter
3. Enter your computer's password (nothing shows while you type) and answer the questions

#### What the Linux installer does automatically

- Detects your distro and downloads the matching official build
- Installs the needed libraries (Lua 5.3)
- Creates a separate `beammp` user so the server doesn't run as root
- Creates a **systemd service** so the server starts on boot and restarts if it crashes
- Opens the port in the firewall (ufw / firewalld) if one is active
- **Laptop mode:** keeps the server running with the lid closed and stops the machine from going to sleep
- Sets up **easy mod uploading**: a drag & drop web page, a `BeamMP-Mods` folder, and automatic restart when mods change
- **Virus-checks every mod** and **stores your keys encrypted** (see below)
- Installs the **web dashboard** (runs as its own limited user, separate from the game server). It makes your first dashboard password and shows it **once**, at the end of the install (the line that starts with **Password:**). Write it down. Forgot it? `sudo beammp reset-login`
- Installs a simple `beammp` command to manage it

#### Managing the server

```
beammp status      is it running?
beammp logs        live server console (Ctrl+C to leave)
beammp restart     restart (also: start / stop)
beammp config      edit name, map, key... then auto-restart
beammp dashboard   dashboard address (and how to reset a forgotten password)
beammp reset-login new dashboard password (forgot it or lost your phone); turns off two-step login and access from the internet
beammp mods        list mods
beammp addmod F    add mod .zip file(s)
beammp import DIR  bring in a BeamMP server you already run
beammp map NAME    change the map (e.g. beammp map italy)
beammp scan        virus-check all mods again
beammp key         change your BeamMP AuthKey (stored encrypted)
beammp virustotal  set or remove the VirusTotal key (stored encrypted)
beammp ip          the addresses your friends connect to
beammp update      download the newest BeamMP server
beammp uninstall   remove everything (also undoes laptop mode)
```

#### Supported systems

| Distro | Status |
|---|---|
| Ubuntu 22.04 / 24.04 and newer | ✅ official build |
| Linux Mint 21 / 22, Pop!_OS, Zorin, elementary | ✅ official build |
| Debian 12 / 13, LMDE 6+ | ✅ official build |
| Fedora, Arch, openSUSE | ⚠️ best effort |
| 64-bit x86 and ARM64 (e.g. Raspberry Pi 4/5 with the **64-bit** Raspberry Pi OS - 4 GB or more is best) | ✅ |

#### Advanced (no questions asked)

```bash
sudo bash install.sh --unattended --key YOUR_KEY --name "My Server" \
  --map west_coast_usa --players 10 --public --laptop-mode yes --mod-page yes
```

Run `bash install.sh --help` for all options.

---

### Mac

> **Good to know:** this was tested only on an M1 Max MacBook Pro with 32 GB of memory. It hasn't been tried on other Macs yet (Intel Macs least of all), so [tell us](https://github.com/Csabika-dev/beammp-easyserver/discussions) if something doesn't work.

BeamMP doesn't make a server for macOS, so EasyServer runs the **official Linux server in a small Linux VM** ([Lima](https://lima-vm.io), free and open source) that starts with your Mac. Players and the dashboard connect to your Mac as usual - the Mac passes the game port on to the VM. Good for a Mac mini that's on all day anyway.

Needs macOS 13 or newer (Apple Silicon or Intel). [Homebrew](https://brew.sh) is used if you have it; without it the installer downloads Lima itself (checksum-verified) and automatic port opening isn't offered. Open **Terminal** and paste - as your normal user, not with sudo:

```bash
curl -fsSL https://raw.githubusercontent.com/Csabika-dev/beammp-easyserver/stable/mac/install.sh | bash
```

It installs Lima (and miniupnpc, if you have Homebrew), makes the VM (2 CPU cores, 2 GB of memory, up to 20 GB of disk; it can't see your Mac's files), runs the normal Linux installer inside it, and asks:

- **How friends outside your home get in.** *Do it for me*: your Mac asks the router to keep the game port open to the Mac (UPnP), checked every 20 minutes. Or set up port forwarding yourself (TCP + UDP to your Mac's address) - the installer shows what to type.
- **Keep the Mac awake while plugged in** - a sleeping Mac kicks everyone.

If macOS asks whether **limactl** may accept incoming network connections, click **Allow**. That is how players reach the server.

Then open the **BeamMP Dashboard** shortcut on your desktop (`http://localhost:30815`), or `http://<your-mac-ip>:30815` from your phone. The installer makes your first dashboard password and shows it **once**, in the middle of the install (the line that starts with **Password:**, just before the Mac part finishes). Write it down. Forgot it? Run `limactl shell easyserver -- sudo beammp reset-login` in Terminal.

Update: run the same command again. Remove everything (the VM, with its mods and settings): add `-s -- --uninstall`, so `... | bash -s -- --uninstall`. It asks first. If Homebrew installed Lima and miniupnpc, they stay; remove them with `brew uninstall lima miniupnpc` if you don't need them.

**Security on a Mac:** every connection reaches the VM through the Mac, so players and dashboard visitors all look like the same local address. That means: **never forward the dashboard port (30815) on your router** (the "home network only" rules can't tell the internet from your Wi-Fi there, and "Access from the internet" is switched off on a Mac), bans by IP address and the per-connection player limit don't work (bans by name do), and wrong-password lockouts apply to everyone at once.

Good to know: the BeamMP-only guard isn't available on a Mac either, and **Automatic port forwarding** has no **Only when needed** choice there: if you picked *Do it for me*, the port stays open while the Mac is on.

### Docker and Pterodactyl

> **Good to know:** the Pterodactyl egg hasn't been tried on a real panel yet, so [please report problems](https://github.com/Csabika-dev/beammp-easyserver/discussions).

One container with the BeamMP server and the dashboard, for a Docker host or a game-server panel. The image is `ghcr.io/csabika-dev/beammp-easyserver` (Stable releases only: tags `latest`, and `X.Y` and `X.Y.Z` of each Stable version, such as `1.21` and `1.21.0`; `amd64` and `arm64`). The BeamMP server (AGPL-3.0, by the BeamMP team) is downloaded from BeamMP's GitHub on first start; it is not part of this image. Everything the server keeps (mods, settings, stats, the dashboard's data) is in one folder, `/home/container`.

#### Docker Compose

1. Put [`docker/docker-compose.yml`](docker/docker-compose.yml) in an empty folder.
2. Next to it, make a file named `.env` with your secrets (never share or commit it):
   ```
   BEAMMP_AUTH_KEY=your-authkey-from-keymaster
   EASY_OWNER_PASSWORD='a-password-of-at-least-12-characters'
   ```
   Keep the single quotes around the password: without them Docker Compose changes a password that has a `$` in it.
3. Run `docker compose up -d`.
4. Open `https://<this computer>:30815`. Your browser warns about the certificate the first time; that's expected (the dashboard makes its own).
5. Log in with `EASY_OWNER_PASSWORD`, then set up two-step login (required in the Docker version).

After a change in `.env` or in the compose file, run `docker compose up -d` again: it makes the container again with the new values. `docker compose restart` keeps the old ones.

The game port must be the same number inside and outside the container (BeamMP tells the server list the port from its own settings). Keep the dashboard port the same on both sides too (Discord sign-in checks it). To use other ports, change `SERVER_PORT` / `DASHBOARD_PORT` and both sides of the `ports:` lines.

Using a folder (bind mount, `./data:/home/container`) instead of the named volume: give it to uid 1000 first with `sudo chown -R 1000:1000 ./data`, or the container stops and says who owns it. On the first start the container gives the folder itself to root (group 1000) and the dashboard's folder `.easyserver` inside it to uid 1001; to look inside `.easyserver` on the computer, use `sudo`. A folder that belongs to root is accepted too, and the folder itself then gets group 1000 and mode 1770, so don't mount a system folder.

#### Docker: Join without port forwarding

The dashboard can't run the tunnel inside Docker, but you can run [playit.gg](https://playit.gg)'s own container next to it. The game traffic then goes through playit.gg, a separate company, and BeamMP needs **playit Premium, a paid plan** (see their website for the price) - read [Join without port forwarding](#join-without-port-forwarding) first, including the privacy note and what we can't promise.

1. Put [`docker/docker-compose.playit.yml`](docker/docker-compose.playit.yml) next to your `docker-compose.yml`. EasyServer's own compose file doesn't change, and nothing of playit.gg runs unless you name this second file.
2. On playit.gg, add an agent for a server without a screen and copy its secret key. Put it, alone on one line, in a file named `playit-secret` in the same folder. Never commit or share it.
3. Run `docker compose -f docker-compose.yml -f docker-compose.playit.yml up -d` (and use the same two `-f` every time from now on).
4. On playit.gg, make a **TCP+UDP** tunnel to local address `127.0.0.1`, local port `30814` (the game port - never the dashboard's port 30815).
5. Give friends the address playit.gg shows. The invite, the status page and the Network check in the dashboard keep showing the Docker host's address: the container's dashboard can't see the tunnel.

In Docker nothing limits where a tunnel made on playit.gg can point: the dashboard's login page, other containers and devices on your home network can be reached, as on Windows. Keep your playit.gg account safe.

The file uses one fixed version of playit.gg's image (`ghcr.io/playit-cloud/playit-agent:2.0.2`, the same version the dashboard uses), never a moving tag. It shares the network of the `beammp` service (`network_mode: "service:beammp"`), which is how it reaches `127.0.0.1:30814`. To stop: `docker compose -f docker-compose.yml -f docker-compose.playit.yml down`, then go back to plain `docker compose up -d`.

Not available on hosting panels (Pterodactyl).

#### Pterodactyl

1. **Admin → Nests → Import Egg** and pick [`docker/pterodactyl/egg-beammp-easyserver.json`](docker/pterodactyl/egg-beammp-easyserver.json).
2. Create a server with that egg and **two** allocations: the first (primary) one is the game port (TCP + UDP), the second one is for the dashboard.
3. On the **Startup** tab fill in **BeamMP AuthKey**, **Dashboard password** (at least 12 characters) and **Dashboard port** (the number of the second allocation).
4. Start the server. The console says `EasyServer is ready` and shows the dashboard's address: `https://<server address>:<dashboard port>`.

Commands typed in the console go to the BeamMP server; **Stop** shuts it down cleanly. CPU, memory and ports are set by the panel.

On a panel the whole server runs as the panel's one user, so server plugins are not kept apart from the dashboard (see "what to know about safety" below).

#### Updating

Pull the new image: `docker compose pull && docker compose up -d`, or on Pterodactyl pick the image on the **Startup** tab and restart the server (ask your host if a restart doesn't fetch the new one). The dashboard can't update itself in the Docker version. Going back to an older image is not supported (the dashboard may have upgraded its data files).

Images from before 1.24 can't read the dashboard's files once 1.24 has given them their own user. To go back anyway, first give everything back to uid 1000. Find the volume's real name with `docker volume ls` (Docker Compose puts the folder name in front, for example `myserver_beammp-data`), then run `docker run --rm -v <that name>:/home/container --entrypoint chown ghcr.io/csabika-dev/beammp-easyserver:1.24 -R 1000:1000 /home/container`. With a folder instead of a volume, run `sudo chown -R 1000:1000` on that folder.

The BeamMP server itself is updated on the dashboard's **Updates** page. To stay on one BeamMP version, set `BEAMMP_SERVER_VERSION` to it, for example `3.9.3` (Docker Compose: a line in `.env`; Pterodactyl: **BeamMP server version** on the Startup tab). The container downloads that version at its next start, and the dashboard's Update button is off until you set it back to `latest`.

#### Not in the Docker version

Extra servers (run another container instead), UPnP, the firewall and flood protection, the BeamMP-only guard, sleep and wake, other computers and Raspberry Pi, DuckDNS, "Hide my IP", "Join without port forwarding" ([playit.gg's own container](#docker-join-without-port-forwarding) works next to it), CPU/RAM limits and EasyServer updating itself. Your host or panel does ports and limits.

#### Logging in, and what to know about safety

- Every visitor counts as coming from the internet: the dashboard always uses HTTPS and always needs your password **and** two-step login. There is no "home network" shortcut.
- Tick **Stay logged in on this device** when you log in on your own computer: if someone keeps guessing your password, logins pause, but remembered devices still get in.
- Forgot the password or lost the two-step phone: set `EASY_RESET_LOGIN=1` and start the container again. Docker Compose: add the line `EASY_RESET_LOGIN=1` to `.env` (and a new `EASY_OWNER_PASSWORD` if you forgot the old one), then run `docker compose up -d`. Pterodactyl: set **Reset dashboard login** to `1` and restart the server. Then log in with `EASY_OWNER_PASSWORD`, set up two-step login again, and set it back to `0` the same way. Every remembered device is logged out. It works once per switch-on; restarting again with it still on does not reset again.
- Team accounts (**Settings → Users & roles**) are made with an invite link, and every account needs two-step login: they set it up when they open the link. If someone loses their phone, delete the account and invite them again.
- **Docker Compose, or `docker run` without `--user`:** the BeamMP server and its plugins run as one user (uid 1000) and the dashboard as another (uid 1001). A server plugin can't read the dashboard's files, your login or its saved keys. It can still read the AuthKey, because the BeamMP server needs it (the same as on Linux). For this the container starts as root. With `docker-compose.yml` it keeps only the six rights listed under `cap_add`. A plain `docker run` keeps Docker's usual rights unless you add `--cap-drop ALL` and those six with `--cap-add`. It never runs the game server or the dashboard as root. An old compose file without `cap_add` makes the container stop and say what to add.
- **Pterodactyl and other panels, or `docker run --user`:** everything runs as one user, so a server plugin can read the dashboard's saved keys and your login (password and two-step secret). Only install server plugins you trust. Panel users who can change this server's files can add a plugin, so they can read them too. **Health → Server plugins** shows which of the two you have. A panel that starts the container as root without those six rights also keeps one user, as before 1.24. Kubernetes with `runAsNonRoot`: also set `runAsUser: 1000` and `runAsGroup: 1000`.
- **Coming from a version before 1.24, or from `--user`:** until then, server plugins could read everything. If you ran plugins you don't fully trust, after the update start the container once with `EASY_RESET_LOGIN=1` and a new `EASY_OWNER_PASSWORD` (see above: this also removes the two-step secret and every remembered device), set up two-step login again, look through **Settings → Users & roles** for accounts you didn't make, and ask team members to change their passwords. Also change your bot and email keys, and delete the folder `.easyserver/tls` (the dashboard makes a new certificate).
- Your keys are saved unencrypted inside the server's data folder (`.easyserver/secrets.container`); panel backups don't include them (Pterodactyl). With separate users (Docker Compose), only the container's main program can read that file.
- Anyone who can change files of this server in the panel, or see its Startup settings, can take over its dashboard. Only give that access to people you trust.

#### Moving an existing server into Docker

1. On the old dashboard: **Settings → Backup / move to another computer → Export settings** (or **Export settings + mods** if you want the mods too). The AuthKey and the other keys are not in the export.
2. Start the container with `BEAMMP_AUTH_KEY` and `EASY_OWNER_PASSWORD` set, log in and set up two-step login.
3. On the new dashboard: **Settings → Backup / move to another computer → Import…** and pick the ZIP. The game port stays the one from Docker or the panel; settings for features the Docker version doesn't have come in but do nothing.
4. Type in the keys that aren't in the export again (VirusTotal, Discord bot, email password, Telegram...).

Coming from a plain BeamMP server (not EasyServer)? Zip its folder and use **Servers → Import a BeamMP server** instead - see [Move an existing BeamMP server into EasyServer](#move-an-existing-beammp-server-into-easyserver).

The export has the settings, the bans and the lists, and (since 1.22) the game data the plugin keeps (credits, cars, titles, challenge progress, lap and class times, stats, sign-ups) and the dashboard's own data (events, timed messages, mod packs, player notes, light mode). Importing it puts them back - don't copy the `EasyServerStats` files by hand as well, that can overwrite them. Who of the team may use the server is not changed by an import: check **Settings → Users & roles** afterwards.

Extra servers are not imported: run one container per server.

## 📖 Guides

Click a guide to open it. Every path like **Config → Who can join** means: open the **Config** page in the sidebar, then the card called **Who can join** (click its name to open it). The **Settings** page shows only the everyday cards at first. A card is missing? Press **Advanced** or **Everything** at the top of the page (**Two-step login** needs **Advanced**, **Hide my IP** needs **Everything**).

### Getting started

<details>
<summary><b>First start: the checklist</b></summary>

1. Open the dashboard on the server computer (`http://localhost:30815`). On Windows, **create a password** (at least 8 characters; 12 if you'll ever use it from outside your home). On Linux and a Mac, log in with the password the installer showed at the end.
2. **Config → AuthKey**: if you didn't enter it during install, paste it now. Without it the server works on your home network but isn't in the public list.
3. **Config → Basics**: server name, description, map, max players. Press **Save**.
4. Pick a **security preset** (Config → Security presets) - see [Choose how open your server is](#choose-how-open-your-server-is).
5. **Overview → Server control** → **Start server**. The first time, the dashboard shows the key settings once (name, map, public/private, AuthKey, anti-bot ...) so nothing goes live by accident.
6. **Health** page → **Check again**. Everything should be green; anything else says what to do.
7. Optional but recommended: **Settings → Two-step login** (press **Advanced** at the top of the page first; scan the QR code with Google Authenticator, Microsoft Authenticator, Aegis ...).
</details>

<details>
<summary id="let-friends-join-over-the-internet"><b>Let friends join over the internet</b></summary>

Friends on the **same Wi-Fi** can join right away (BeamMP → Direct connect → the server's home address, port 30814).

For everyone else: if you picked **Do it for me** in the installer, this is already on - just click **Copy invite** on the Overview page and paste it to your friends; the port opens by itself. Otherwise, the quick way: **Health → Automatic port forwarding → "Open port 30814 automatically"**. Most routers accept it (UPnP). By default the port is open only when needed: **Copy invite** opens it for 2 hours, it stays open while anyone plays, and it closes 30 minutes after the last player leaves. While it is closed, nobody can join over the internet, not even from the public server list. Want it open all the time? Press **Always open** on the same card. Then click **Copy invite** on the Overview page and paste it to your friends.

If your router has UPnP switched off or doesn't support it, do it by hand:
1. Give the server computer a fixed address in your router (often called *DHCP reservation* or *static lease*), so the next step keeps working.
2. **Forward port 30814, TCP and UDP**, to the server computer. Search for "*your router model* port forwarding". Several servers? Forward each server's port (shown on the Servers page).
3. Open **Health** → **Full check**. **External connectivity** should be green. Only a warning on a private server? Many routers block this test from inside your home: ask a friend to join.
4. If the server is public (Config → Options → Private server is off) it shows up in the BeamMP server list within a minute or two. Private servers: friends use **Direct connect** with your public address (Health page shows it).
5. Your public address changes from time to time? Set up a free fixed name: **Settings → Fixed address (DuckDNS)**. Friends then connect to `yourname.duckdns.org`.

**Port forwarding or tunnel?** There are two ways to let friends in, and the Health page shows them side by side. **Port forwarding** is free and direct: EasyServer can open the game port on your router (UPnP), or you do it once by hand. It only opens the game port, never the dashboard. Players connect to your home address and can see it, and a public server shows it in the BeamMP list. It can't work if your provider shares one address between many homes (CGNAT) or you can't change your router's settings. **The tunnel** ([Join without port forwarding](#join-without-port-forwarding)) works without the router, but needs playit Premium, a paid plan, and stops working if that plan ends or playit.gg is down. playit.gg then sees every player's IP address and all game traffic, and their program runs on your computer (on Windows with your account's rights). Every player arrives from one address, so "Max players from one internet connection" and the BeamMP-only guard can't tell them apart; bans and the join check work by name. Expect a little more lag from the detour. If you can change your router, start with port forwarding; use the tunnel when that can't work. You can switch back at any time.

Port forwarding impossible (the Health page says CGNAT or "two routers in a row")? See [Join without port forwarding](#join-without-port-forwarding) below.

Worried about your home IP or DDoS? Use **Settings → Hide my IP** and read [PROTECT-YOUR-IP.md](PROTECT-YOUR-IP.md).
</details>

<details>
<summary id="join-without-port-forwarding"><b>Join without port forwarding (tunnel through playit.gg)</b></summary>

Some connections can't forward ports at all: the internet provider shares one address between many homes (CGNAT), or another router sits in front of yours. The Health page tells you when that's the case. A tunnel then gives your server an internet address of its own. Friends join it like any other address and install nothing.

**Off by default.** Nothing is downloaded, started or saved until you switch it on. Only the owner can switch it on; admins can see it, other roles can't.

**Who runs it:** [playit.gg](https://playit.gg), a company that isn't part of EasyServer. Their program (open source, [github.com/playit-cloud/playit-agent](https://github.com/playit-cloud/playit-agent)) runs on your computer and keeps a connection open to their servers. BeamMP needs TCP **and** UDP, and playit.gg only offers that with **playit Premium, a paid plan** - see their website for the price. You pay playit.gg, not EasyServer; EasyServer gets no money from it.

**Privacy:** EasyServer doesn't run any tunnel or relay, and your game traffic never goes through the EasyServer project. If you turn on Join without port forwarding, the game traffic goes through playit.gg, a separate company: they see your players' IP addresses and when they connect, and could read what is sent. Your playit.gg password is only ever typed on playit.gg. The agent's secret key is stored encrypted on your computer and is never exported or backed up. (Where exactly: see [Your keys are encrypted](#-your-keys-are-encrypted).)

How to set it up (**Health → Join without port forwarding**):
1. Read the text, tick the box and press **Turn on and download**. The dashboard downloads one fixed version of playit.gg's program from GitHub and checks that the file is exactly the one EasyServer was tested with - before every start, too.
2. On [playit.gg](https://playit.gg): log in or make an account, get playit Premium, and add an agent for a server without a screen. It shows a **secret key**: paste it into the card and press **Save key**. Never type your playit.gg password into the dashboard.
3. On playit.gg, add a tunnel to that agent for each server: type **TCP+UDP** (or BeamMP), 1 port, local address `127.0.0.1`, local port = that server's game port (30814 for the first one; the card shows each one). **Never make a tunnel to the dashboard's port (30815) or to anything else on this computer.**
4. Paste the address playit.gg shows (like `name.gl.at.ply.gg:12345`) into the card, press **Save addresses**, then **Test now**.

From then on the dashboard runs the program while a server with a tunnel address runs (and 5 minutes after it stops). The tunnel address is what **Copy invite**, the public status page, Discord and the Network check give your friends. Servers without a tunnel address keep using your home address and port forwarding as before. Make tunneled servers **private** (Config → Options → Private server): the public BeamMP list keeps showing your home address (see below). Once friends join through the tunnel, you can remove the port forward for that server from your router.

**Turn off** stops the program and keeps the key and the addresses; **Remove the playit.gg program** deletes the program and the key from this computer. Your playit.gg account and tunnels stay - delete them on playit.gg if you don't need them. An export or backup never contains the key or the tunnel addresses: on another computer, switch it on and paste both again.

While the switch is on, logins from the server computer itself (127.0.0.1) get no special treatment, because the playit.gg program arrives from there too. On Windows, `Reset-Dashboard-Login.bat` turns the switch off, so you can set a new password at the server computer.

**What we can't promise:**
1. playit.gg's prices, free plan and terms are theirs and can change. A tunnel that works today can stop if they change their plans or stop supporting older versions of their program. Then only an EasyServer update with a newer version of the program helps.
2. UDP can't be tested from the dashboard. Only a real join proves it works.
3. With the server **public**, the BeamMP server list keeps showing your **home** address: the BeamMP server reports its own internet address and can't be told another one. Players who click it in the list can't reach a server without port forwarding, and your home IP stays visible. The tunnel address goes into invites, the status page and Discord, but not into the list.
4. Through the tunnel every player arrives from the same local address, so "players per address" and the BeamMP-only guard can't tell players apart. Bans by name still work.
5. A little more lag: one detour through playit.gg's servers. It isn't measured, and it depends on where you and your players are.
6. On Windows the program runs with your own account's rights, like any program you install. It could read your files and the keys the dashboard saved (the Discord bot token, AuthKeys, the email password and the rest).
7. Whoever controls your playit.gg account (you, someone who stole that login, or playit.gg itself) decides where the program connects on your side. On Linux and the Mac it runs in a locked-down account that can't read your server or dashboard files. On this computer it can only reach your game ports; on your home network it can't reach devices with a private address, but it can still reach devices that have a public address of their own (IPv6 devices, often the router's own internet address) and name lookups (DNS, port 53). On Windows only the dashboard itself is protected: a tunnel made on playit.gg could reach other programs on the PC and devices on your home network (like the router's settings page). In Docker nothing limits where a tunnel made on playit.gg can point: the dashboard's login page, other containers and devices on your home network can be reached, as on Windows. Keep your playit.gg account safe.
8. Not tested yet: whether BeamMP tells players apart correctly when they all arrive from one address. playit.gg's own BeamMP guide says normal play works; try it with two friends driving at the same time.

On a Mac, the Mac itself still opens the game port on your router if you picked "Do it for me" in the installer. To keep your home address closed, run the Mac installer again and don't let it open the port.

Docker: the dashboard can't run the tunnel, but you can run playit.gg's own container next to it - see [Docker: Join without port forwarding](#docker-join-without-port-forwarding). Not available on hosting panels (Pterodactyl).

**Only a few friends?** A free mesh VPN (Tailscale, ZeroTier and the like) also works without port forwarding: each friend installs the VPN app and joins your network, then connects to your server's VPN address. It costs nothing, but it never works from the public server list. See [PROTECT-YOUR-IP.md](PROTECT-YOUR-IP.md#only-a-few-friends-a-free-mesh-vpn-also-works).
</details>

<details>
<summary id="choose-how-open-your-server-is"><b>Choose how open your server is (security presets)</b></summary>

**Config → Security presets**, then **Use** on one of these:

| Preset | For |
|---|---|
| **Most secure** (recommended) | Only invited friends. Hidden from the list, BeamMP accounts only, anti-bot with name check, chat filter, anti-spam, flood protection. If your allow-list is empty, your admins are put on it. No admins named yet? Then the allow-list stays **off**: add your friends under **Config → Who can join** and turn it on |
| **Public but safe** | Listed publicly, but no guests, new players type a code once, max 3 per internet connection, chat filter and anti-spam |
| **Friends only** | Hidden and invite-only, otherwise relaxed (no codes, no filter). The allow-list works the same way as in **Most secure** |
| **Open to everyone** | Public, guests welcome, no extra checks except anti-spam |
| **Weak computer** | Fewer players and cars, abandoned cars removed quickly - for old laptops and slow internet |

The card shows which preset your current settings match. You can change every single setting afterwards, and **Config → What changed?** can undo it.
</details>

<details>
<summary><b>Make the server invite-only</b></summary>

1. **Config → Who can join**: turn on the list and type your friends' **BeamMP usernames**, one per line (not case-sensitive).
2. Press **Save**. It works right away - no restart.
3. Everyone else (and all guests) gets an "invite-only" message. They appear under **Recently refused** with a **+ allow** button, so letting someone in later is one click.

From Discord (with the bot): `/whitelist add name`, `/whitelist remove name`, `/whitelist list`, `/whitelist on|off`.
</details>

<details>
<summary id="move-an-existing-beammp-server-into-easyserver"><b>Move an existing BeamMP server into EasyServer</b></summary>

**Servers → Import a BeamMP server** (only the owner):
1. Show EasyServer your old server:
   - **Windows:** type the folder that holds `ServerConfig.toml` and press **Look at this folder**, or press **Find servers on this computer**. From outside your home network: **Upload a .zip instead**.
   - **Linux:** run `sudo beammp import /path/to/your/old/server` on the server computer, then press **Check again**.
   - **Mac:** right-click the server folder in Finder → **Compress**, then upload the .zip.
2. You see **what will be imported** before anything changes: the settings, the AuthKey (stored encrypted), the mods (each one virus-checked) and, only if you tick them, its server plugins.
3. Choose **As a new server**, or **Into the selected server** (its settings are replaced - a backup is made first), and press **Import**.

Stop your old server before you start the new one: BeamMP refuses two servers with the same AuthKey, and both would use the same port. Your old folder is never changed. Imported plugins arrive turned off: turn them on under **Mods → Server plugins**. Moving to Docker instead? See [Moving an existing server into Docker](#moving-an-existing-server-into-docker).
</details>

### Running the server

<details>
<summary id="server-styles"><b>Set up a whole server in one click (server styles)</b></summary>

**Config → Server styles** (the first card) has four styles: **Drift night**, **Race league**, **Cruise and roleplay** and **Derby**. A style turns on the games that fit, lap times and car classes, credits and challenges, vehicle rules, chat tags, countdowns and anti-spam. It also writes a welcome message and announcements, and adds a weekly event (for example a Saturday race night) with a reminder in the game chat. **Cruise and roleplay** also turns on [Roleplay mode](#roleplay) with its experimental parts off, turns `/tp` off and offers to make `/repair` free (unticked at first; Roleplay mode counts resets instead).

1. Press **Preview** on a style. Every change is listed with a tick box. Things you already changed yourself (your welcome message, vehicle rules, a car price, a championship, an event with the same name) start unticked or are greyed out with the reason.
2. Untick what you don't want and press **Apply … changes**. It works within 10 seconds, without a restart.
3. Changed your mind? **Undo** on the same card puts the settings back and removes the event, messages and tags the style added. It works for 24 hours, and only for the newest style. Things you changed after applying stay as they are.

Good to know:
- Nothing changes until you apply a style. A style never changes who can join, and never deletes your own messages, events or tags.
- The weekly event switches to its own map. If that's not the map you play, the server restarts at the start and the end of the event (the preview says so).
- The chat lines are in English. You can edit them afterwards on the Config page.
- Each style suggests car and map packs. Nothing is downloaded unless you press **Open this pack** and tick mods yourself.
- Admins can use it, or a custom role with **Server config** (the event also needs **Maps & events**). The undo is not in backups or exports.
</details>

<details>
<summary><b>Add mods (and make joining faster)</b></summary>

1. Open **Mods** and **drag the mod .zip files onto the page** (or click it to pick files). Each one is virus-checked first; blocked files never reach the server. No file yet? Press **Browse mods**, search the BeamNG repository and press **Install** (virus-checked too).
2. The server restarts by itself about 15 seconds later (Windows: press Restart). This disconnects anyone playing, so add mods when it's quiet.
3. A map mod shows a **map:** badge - click **Use map** to play it.

No mods yet? **Mods → Ready-made mod packs** has lists of cars to tick and add (see below).

**Make joining faster:**
- The download card (under **Your mods** and **Mod updates**) shows how much players download before they can join.
- Turn on **Light mode**: only the map mod for the map being played is sent. The other map mods wait (badge *waiting - light mode*) and come back by themselves when you switch to their map - from Config, a map vote, rotation or an event. Mods that aren't maps are always sent.
- Turn on **Show the download size in the server description** so players see it in the server list.

**Ready-made mod packs:** **Mods → Ready-made mod packs** has ten car packs (everyday traffic, JDM, muscle, rally, off-road, supercars and more), each a list of 26 to 50 mods, and five map packs of 10 to 15 maps. Car packs hold complete cars, and parts and add-ons for the game's own cars. A pack is only a list - EasyServer ships no mod files. Open a pack, tick the mods you want (nothing is ticked at first; **Tick all** and **Tick none** help) and click **Add … mods**. Sizes are shown, so you see about how much you'll download: your server downloads each one straight from the official BeamNG repository (beamng.com), one after another, and virus-checks it. The new mods are turned on together when the last one is in. We haven't driven any of these mods. They are picked by rating and how recently they were updated, so untick anything you don't want. Every mod you add is one more download for players when they join. The website's [Mod packs page](https://csabika-dev.github.io/beammp-easyserver/modpacks.html) shows the same lists, and you can tick mods from several packs there and get one code to paste into **Share code…**. There are map packs too (Mods → Ready-made mod packs → Maps): maps are big, so sizes are shown first, and with light mode on players only download the map being played. The lists can get new packs between EasyServer versions (once a day from the website; to turn it off: **Settings → Notify me about → Get new mod pack and map lists**).

**Your mod packs:** turn on the mods you want for one kind of night, type a name and click **Save as a mod pack**. Later, **Switch to this pack** turns on exactly those mods and turns the rest off (nothing is deleted). **Replace** saves the mods that are on now into that pack.

**Running out of space:** the download card shows how much room the mods take and how much is free on the drive. Sort the list **Biggest first** to see what to turn off or delete. An upload that won't fit is refused before it starts. On a Raspberry Pi, a USB 3 stick or SSD is faster and bigger than the SD card. On Windows the mods can also live on another drive: see [My drive is full](#when-something-goes-wrong) below.

**Several servers, one download:** when you add or update a mod from the BeamNG repository and another server on this dashboard already has that version, EasyServer uses that file instead of downloading it again. On the same drive it takes no extra space. This works for mods added with version 1.27.2 or newer.

**Share or move mods:** **Mods → Your mod packs → Download as .zip** gives you one .zip of all enabled mods with checksums. On another EasyServer: **Import a .zip…** (virus-checked again). Players on slow internet can copy the files from the modpack's `mods` folder into `Documents\BeamNG.drive\mods\multiplayer` before joining.

**Mod updates:** the **Mod updates** card, right under **Your mods**, lists the mods from the BeamNG repository that have a newer version (once a day the dashboard asks beamng.com, or press **Check now**; with **Off** chosen you can also **Turn off the daily check**). **Update** or **Update all** downloads them one at a time, virus-checks each one and puts them in together. Under **Install updates by themselves**: **Off - only tell me**; **When nobody is playing** installs them while the server is empty; **Always, as soon as an update is found** (it asks you first) installs them even while people play - the server restarts, so players have to rejoin and download the new version. They get a chat warning a minute before, and a running race, tournament round, party game or event step can finish first (at most 15 minutes). An update of a mod that is turned off, or a map waiting for light mode, goes in without a restart. Mods uploaded by hand can't be checked. Each server may download at most 120 mods an hour from beamng.com (300 for the whole dashboard).

**"May be broken":** EasyServer warns about a mod when the file is damaged (not a readable .zip), when beamng.com no longer offers it (two checks half a day apart), when beamng.com marks it *Outdated* or *Unsupported*, or when the server log names it in errors or warnings. These are hints, not proof: the server log doesn't always name the mod, and errors inside players' games never reach the server. Nothing is turned off by itself. The warning shows on the card **… may be broken**, as a badge in the mod list and on the ready-made pack cards; **Turn it off** keeps the file, **Not broken** hides the warning until something new comes up. The check runs on your computer and sends nothing out, apart from the slow look at the mod's page on beamng.com; you get a **Mod updates** notification like any other.

Other ways: Windows - drag zips onto **Drop BeamMP Mods Here** on the desktop. Linux - drop them into the `BeamMP-Mods` folder, or `beammp addmod ~/Downloads/*.zip`.
</details>

<details>
<summary><b>Change the map, map vote, rotation and events</b></summary>

- **Switch now:** **Overview → Map**, pick one, confirm. The server restarts on the new map.
- **Let players vote:** **Config → Map vote**: tick the maps players may choose. In the game chat they type `/vote`, then `/vote 2` or `/vote utah`. More than half of the players online = the map changes about 30 seconds later (at most once every 5 minutes).
- **Rotate automatically:** **Config → Map rotation**: tick at least two maps in order, choose how often (1-24 hours) and the countdown. Optionally only change when nobody is online.
- **Weekly events:** **Config → Events → Add event**: name (e.g. "Friday drift night"), days, start time, how long, the map and any mods to turn on. The event is announced in Discord and the game chat, the server switches over at the start time and switches back afterwards. **End now** stops it early. Repeat it every week, every day or on one date, and add **Steps** (for example a derby 5 minutes in, then a race on a track 20 minutes in); **Skip next** skips one date.
- **Sign-up and pings (optional):** **Config → Events → Let players sign up in the game** (needs your Discord webhook). Players type `/event` to see what's coming, `/event join 1` to sign up, `/event leave 1` to take their name off and `/event who 1` to see who is in; when the event starts, only the people who signed up get a ping in your Discord (never @everyone, @here or a role), and **Remind them before it starts** can send a reminder too (turning sign-up on switches off **Ping @everyone** on your events; you can turn it on again). To be pinged they link their Discord once: `/event link` in the game gives a code, then `/link` with that code in your Discord (needs the Discord bot). Guests can't sign up. **Show events in Discord's Events list** puts every planned event in your Discord's own Events list (needs the bot with the **Create Events** permission, see below).
- **Advertise events:** **Settings → Telegram, Slack & other apps → Advertise events automatically** posts new events to Discord / Telegram / your webhook, again the day before, and reminds players in the game every 30 minutes in the last 3 hours.

Built-in maps: `gridmap_v2`, `west_coast_usa`, `east_coast_usa`, `utah`, `italy`, `jungle_rock_island`, `industrial`, `small_island`, `automation_test_track`, `hirochi_raceway`, `johnson_valley`, `derby`, `driver_training`, `snowy_mountain` (North Cascades). New maps of the game appear in the map lists by themselves: from the website's list (once a day) and, on a Windows PC with the game installed through Steam, from the game's own files. Without the dashboard: Linux `beammp map italy`, or edit `ServerConfig.toml` → `Map = "/levels/italy/info.json"`.
</details>

<details>
<summary><b>Chat messages: welcome, tips and announcements at set times</b></summary>

- **Config → Welcome message & announcements**: a greeting only the new player sees, and messages posted to everyone every 5-120 minutes, in turn (your Discord link, rules, tips). `{name}` = the player's name, `{players}` = how many are online. **Language of the game chat** on the same card sets the language of what the server itself says (races, votes, warnings, `/help`); your own messages are sent as you write them.
- **Config → Announcements at set times**: **+ Add**, pick a time and days (e.g. 20:30 on Fri and Sat), write up to 3 lines, tick **Discord** to post it there too, **Save**. Only sent to the game when someone is online.
- **Config → Quick setup: server templates** fills all of this in for a Drift, Racing, Cops and robbers, Off-road, Roleplay or Chill server in one click. **Server styles** (above) do more: games, credits and a weekly event too, with a preview and undo. The Roleplay template sets the map, chat role tags (`/tag COP` and others), messages and games, but doesn't turn on [Roleplay mode](#roleplay) (police duty, speed zones and fines, under Games → Roleplay).
</details>

<details>
<summary><b>Teleport and repair commands (/tp, /repair)</b></summary>

1. **Config → In-game tools: commands, teleport & repair**.
2. Turn on **/tp name** and choose the wait between teleports.
3. Choose how **repairing** works:
   - **Normal** - reset keys work as usual, `/repair` too.
   - **Realism** - reset, recover and teleport keys are off for everyone; `/repair` works every few minutes (you choose how many).
   - **Hardcore** - no resets and no repairs.
4. **Save.** EasyServer adds a tiny helper mod (shown as *EasyServer tools* on the Mods page) and the server restarts once. Players download it automatically.

In the game:
- `/tp dani` asks Dani; Dani types `/tpaccept` (or `/tpdeny`) within 60 seconds, and you're placed behind their car. Part of a name is enough.
- `/repair` (or `/fix`) repairs your car in place.
- `/help` lists the commands that are on.

**Command suggestions:** when a player types `/` in the chat, the commands of your server appear above the chat box - **Tab** completes, **↑ ↓** choose. Typos get a "did you mean ...?" hint. On by default; switch it off under **Config → In-game tools: commands, teleport & repair** (it uses the same tiny helper mod).

The helper only moves or repairs the player's own car, and only when the server says so. Turning every tool off removes it again.
</details>

<details>
<summary id="day-and-night"><b>Day and night votes</b></summary>

**Config → Day and night** (off by default; nothing is written while it is off, and `/vote` stays a map vote):
1. Turn on **Day and night**, then choose what may happen: **Let players vote**, the **Admin command**, and the **Choices** (**Day (noon)**, **Night (midnight)**). The first time, the vote and both choices are already ticked; the admin command is not.
2. Pick **How long it lasts** (15 minutes, 30 minutes, 1 hour or until the server restarts), the **Wait between votes** (2 to 15 minutes) and the **Fewest players for a vote** (1 by default). Optional: a **Fixed setting**, *Always day* or *Always night*. Votes and admins can change it for a while, then it comes back. Press **Save**.
3. It uses the same tiny helper mod as `/tp` and `/repair`. If the card says the helper mod isn't in place yet, restart the server once so players get it.

In the game: `/vote night` or `/vote day` starts a vote, others type `/yes`. More than half of the logged-in players online must agree within 60 seconds. Guests can't vote and don't count. No vote can start during a race, cops and robbers, a party game or a vote kick. In-game admins type `/sky day`, `/sky night` or `/sky normal`; anyone can type `/sky` to see what is on.

Every game then shows noon or midnight and the clock stands still, so everyone sees the same light. Only the time of day changes: cars, physics and positions are never touched. Weather (rain, fog) isn't offered: the game can only make it on some maps, and the server can't tell if it worked. The server can't see each player's screen: a player whose game didn't load the helper mod sees the map's normal time. Not tried in a real game yet.
</details>

<details>
<summary><b>Moderate players: kick, mute, ban and in-game admins</b></summary>

- **Players → Online now & moderation**: **Mute 10 min**, **Kick** or **Ban…** (1 hour to forever, with a reason the player sees; it starts at 1 day, and **Forever** asks first). Unban under **Banned players**. Send a message to everyone in the game chat.
- **In-game admins:** **Config → Moderation & anti-bot → Admins**: their BeamMP names. They can then type `/kick name`, `/ban name 1d reason`, `/mute name 10`, `/unmute name`, `/unban name` in the game chat. Their bans are saved in the dashboard.
- **Discord members only:** **Config → Discord members only** (needs the Discord bot): only people in your Discord, optionally with a role, can join. New players get a code in the game and type `/link CODE` in your Discord once. Players on the allow-list and your admins always get in.
- **Reports:** players type `/report name what happened`; it shows up under **Players → Reports** with the chat before it, and as an alert. **Vote kick** (`/votekick name reason`, then `/yes`) can be turned on for when no admin is online.
- **Chat history:** **Players → Chat history** - search by word or player, click a message to see the conversation around it.
- **Chat filter, anti-spam and anti-bot** are on the same card - see the [feature reference](#moderation--anti-bot-config-and-players-pages).
- **Ban appeals** and **server rules:** see the next guide.
- Every ban, kick and mute (from the dashboard, Discord or the game) is in **Logs → Activity log**.
</details>

<details>
<summary id="server-rules-and-ban-appeals"><b>Server rules and ban appeals</b></summary>

Both are off by default, and nothing is written while they are off. The game plugin must be current: run the installer's Update once (the card says so if the plugin is missing).

**Server rules (Config → Server rules):**
1. Type your rules, one per line (up to 8, each up to 150 characters). They are sent exactly as you write them, not translated.
2. Turn on **Show the rules to new players** and press **Save**.
3. A player who hasn't agreed gets the rules a few seconds after joining, then a reminder every 2 minutes, 3 times a visit. They agree with `/accept`; `/rules` shows the rules again. Guests see them too, but agree again on every visit.
4. Optional: **No car until they agree**. New players can't spawn a car until they type `/accept`. Admins can always spawn, players who already have a car keep it, and nobody is kicked for not agreeing.

The card shows how many players agreed. After a real change, tick **Ask everyone to agree again** (not needed for typo fixes).

**Ban appeals (Players → Ban appeals):**
1. Turn on **Let banned players appeal** and press **Save**. Optional: **Where to reach you** (up to 80 characters, for example your Discord invite), shown to banned players.
2. A player with a ban that has more than a day left (or is forever) sees a short code when they try to join. Kicks, short bans and the anti-bot checks get no code, and guests never get one.
3. With the Discord bot, the player types `/appeal` in your Discord with the code and a short text (10 to 400 characters, one appeal per ban); only they see the reply. Without the bot, they have to give you the code another way: type it in the **Appeal code** box and press **Find**. There is no web form.
4. Moderators and up answer with **Unban**, **Shorten…** (ends in 1 hour, 1 day or 7 days) or **Refuse**, with an optional short answer (up to 120 characters). The player sees it the next time they try to join, or with `/appeal` in Discord.

You get a "Ban appeal from …" notification (without the appeal text), at most one per server every 15 minutes. Appeals stay on this computer (the newest 200, none older than 180 days) and are not in backups or exports. A banned player no longer sees who banned them, only the reason.
</details>

<details>
<summary><b>Maintenance mode (close the server while you work on it)</b></summary>

1. **Players → Maintenance mode**.
2. Write the message players see (e.g. "Updating mods - back at 18:00").
3. Optionally list players who may still join (testers). Admins can always join.
4. Leave **Disconnect the other players** on to warn people online and disconnect them after 10 seconds.
5. **Start maintenance.** Works right away, no restart. Discord's status message and the public status page show "Maintenance".
6. Done? **End maintenance** - everyone can join again and the game chat is told.

Moderators can do this too.
</details>

<details>
<summary id="reserved-places"><b>Keep places free for your people (reserved places)</b></summary>

**Config → Reserved places** (off by default):
1. Turn on **Keep places for my people** and pick the number of **Extra places** (1 to 5). They come on top of Max players: with Max players 10 and 2 extra places, your people can still join as player 11 and 12.
2. Choose who may use them: **In-game admins**, **Dashboard team** (admins and moderators of this server who linked their Discord and their BeamMP name), **Friends** (one BeamMP name per line, up to 200) and, with the Discord bot, a **Discord role** (players who linked their BeamMP name in your Discord and have that role).
3. Press **Save**. It works right away, no restart.

It only matters when the server is full. Then everyone else is told "The server is full", and a reserved player gets in and sees a private chat line about it. Nobody who is already playing is kicked. While a reserved place is used, the server list shows for example 11/10. A reserved place doesn't get anyone past bans, maintenance, the name filter, anti-bot, the allow-list or Discord members only, and guests never get one.

Limits: your BeamMP-Server must tell the plugin its player limit and let a player past it. If yours is too old, the card and Health tell you to update it (Updates page). It hasn't been tried on every BeamMP-Server version yet. If you rent your server, check your host's rules about the number of players first.
</details>

<details>
<summary id="afk-kick"><b>AFK kick (make room on a full server)</b></summary>

**Config → AFK kick** (off by default; works right away, no restart):
1. Turn on **Drop players who are away** and set **Away for (minutes)**: no car movement and no chat for this long (10 by default, 3 to 60).
2. **When**: **Only when the server is full** (the default) or **Always**. "Only when full" needs a BeamMP-Server that tells the plugin its player limit; if yours doesn't, nobody is dropped and the card tells you.
3. **Keep people with a reserved place** (on by default) keeps everyone who has a [reserved place](#reserved-places), while reserved places are on. **Send an alert when someone is dropped** uses the **Moderation** switch under Settings → Notify me about. Press **Save**.

A player gets a warning in the chat 1 minute before. Moving the car 5 m or typing in the chat keeps them on ("Welcome back"). A player with no car counts as away unless they chat. Then they leave the server, and everyone sees one line about it. It's not a ban: they can join again right away. At most one player is dropped every 30 seconds, and every drop is in the activity log.

Never dropped: in-game admins (not guests using an admin's name), players in a race, cops and robbers, a party game or a delivery job, and players who are still being asked to agree to the [server rules](#server-rules-and-ban-appeals) with **No car until they agree** on. Someone with a changed game can fake movement and stay. Not the same as **Remove abandoned cars** under Cars & chat, which only removes the car. Not tried on a live server yet.
</details>

<details>
<summary id="high-ping-kick"><b>High-ping kick (players with a very bad connection)</b></summary>

**Config → High-ping kick** (off by default; works right away, no restart):
1. Turn on **Drop players whose ping stays too high** and set the **Ping limit (ms)**: 300 by default, 150 to 700.
2. **For how long (seconds)**: how long the ping must stay over the limit while the car drives (60 by default, 30 to 300). **Warnings before the kick**: 1 to 3 (2 by default).
3. **Keep people with a reserved place** (on by default) keeps everyone who has a [reserved place](#reserved-places). **Send an alert when someone is dropped** uses the **Moderation** switch under Settings → Notify me about. Press **Save**.

The ping is the one players see in BeamMP's own player list, and the **Players** page shows it next to each online player. Only moving cars are judged: a player whose car stands still, or who has no car, is never warned or dropped. A tabbed-out player's car can still move (it rolls, or another car pushes it), and then it is judged. A player whose ping stays over the limit gets a warning in the chat each time, then leaves the server. It's not a ban: they can join again right away. Every drop is in the activity log.

Good to know:
- Nothing is measured in the first 2 minutes after joining. Players in a race, cops and robbers, a party game, a delivery job or a police stop are not dropped while it runs. In-game admins are never dropped.
- If many players have high ping at the same time, nobody is dropped: that is your server's internet, not theirs. With only 1 or 2 players online this can't be told apart.
- BeamMP reports no ping above 800 ms. A player with a line that bad looks fine to this check while it lasts.
- Someone with a changed game can fake a low ping and stay. The number comes from the player's own game and connection, so a very slow game also looks like high ping. Not tried on a live server yet.
</details>

<details>
<summary><b>Scheduled restarts and automatic updates</b></summary>

**Config → Restarts & updates**: restart once a day at a set time or every 1-12 hours, with a countdown in the game chat - or only when nobody is online. Tick **Install BeamMP updates automatically** (shown on the main server) to put in a new BeamMP version at that restart. All servers use the same BeamMP program, so the others restart too. EasyServer updates itself from the **Updates** page.
</details>

### Games for your players

<details>
<summary><b>Run a tournament</b></summary>

1. **Games → Championship → Start a championship**.
2. Give it a name, pick **Tournament** as the type and choose the **number of rounds** (2 to 20).
3. Tick **which games give points**: races, demolition derby and king of the hill. If you like, count **only games started by an admin**, and set how many players a round needs with **Players needed for a round to count** (3 is a good start). Press **Create championship**.
4. Sign-up is now open. Tell your players to type `/champ join` in the game chat.
5. When everyone is in, press **Close sign-up and start**. From now on every game you ticked is a round, and the chat says when a game counts.
6. After the last round it ends by itself. The winner is announced in the chat and gets the **Trophy winner** badge, and the final standings go to Discord if results cards are on. Players see the standings any time with `/champ`.

Something wrong? On the same card you can **Add a player**, or press **Manage** to remove one or **Correct points**. **End the championship** stops it early (it asks first), and old ones stay under **Past championships**.

Just want points all season? Pick **League** instead: everyone can score, and it runs until you end it.
</details>

<details>
<summary><b>Set up credits and car prices</b></summary>

1. **Games → Credits and garage** → turn on **Players earn credits and unlock cars**.
2. Under **How players earn**, choose how many credits driving, races, cops and robbers, party games and badges give. Keep the **daily limits** (240 for driving, 500 for games): players with a modified game can fake driving. Press **Save settings**.
3. Open **Car prices**, type a price next to each car players should unlock, and press **Save prices**. A car without a price stays free. Keep at least one car free, or new players can't drive.
4. Optional: under **Daily reward**, turn on **Give a daily reward** and press **Save settings**. Players get it once a day after 5 minutes of driving: 50 credits on day 1 and 10 more for each day in a row, up to day 7 (you can change all three numbers). Guests never get it. A new day starts at midnight on the game server's clock (in Docker that is UTC unless you set `TZ`), and missing a day starts the streak again.
5. In the game, players type `/money` (their credits), `/shop` (cars for sale), `/buy pickup` (type it again within 30 seconds to buy), `/garage` (their cars) and `/streak` (their daily reward streak). Only they see the answers.

On the same card you can **Give credits** or **Take credits**, give or remove a car, move a player's credits to another name and delete one player's money data. Resetting everyone is in the closed part **Reset for all players**, and asks first. Changes made while the server is off apply when it starts.

Good to know: guests never earn credits and can only drive free cars. A locked car is a game rule, not a security wall. Turning it off locks no car and keeps everyone's credits.
</details>

<details>
<summary id="let-players-get-a-public-page"><b>Let players get a public page</b></summary>

1. **Games → Public player pages** → turn on **Public player pages** (only the owner can). If you like, also turn on the **Public leaderboard page** (the top players, with links to their pages) and **Show time played**.
2. A player who wants a page types `/profile on` in the game chat and gets the link there. `/profile off` takes it down again. Guests can't have one.
3. The links open from outside your home network only when access from the internet is on (see *Manage the server from outside your home* below). Until then players are told to ask you, and you can copy each link from the list on the card.

A page shows stats, badges, best lap times, speed traps, drift scores and championship place. It never shows addresses, Discord names, bans, reports, notes or chat. You or a moderator can **Hide** a page, even if the player turned it on. A page also disappears while the player is banned and after 180 days without playing.
</details>

<details>
<summary><b>Daily challenges, titles and lap times per car class</b></summary>

All three are off until you turn them on.

- **Challenges:** **Games → Daily and weekly challenges** → turn it on. The server picks 1 to 3 goals a day and 1 to 3 a week (you choose) from a list of 14 (7 daily, 7 weekly; the two delivery challenges only while delivery jobs are on), such as driving a distance, winning races or busting robbers. You set the target and the reward of each one. Players type `/challenges`, `/daily` or `/weekly`, and everyone is told when someone finishes one. A week starts on Monday, server time.
- **Titles and name colours** (needs credits): **Games → Credits and garage → Sell titles and name colours**. Make the title list and set the prices of the titles and the 15 colours. A title without a price can only be given by an admin, for example as a prize. Players type `/shop titles`, `/shop colours`, `/buy title Drifter`, `/buy colour orange`, then `/title` and `/colour` to pick what they show.
- **Car classes:** **Games → Car classes** → turn it on. Seven classes are built in (Everyday cars, Sports cars, Supercars ...); add up to 5 of your own and move any car, also mod cars, into another class. **Fill classes from old times** puts each player's old best lap into the class of the car it was driven in. Players type `/laps <track> <class>` and `/class`.
</details>

<details>
<summary id="delivery-jobs"><b>Delivery jobs</b></summary>

**Games → Delivery jobs** (off by default):
1. **Mark the places first** - there are none built in. Admins drive to a spot and type `/job place <name>` in the game. Or on the card, pick a player who is driving and add a place where their car is. A map needs at least 2 places, at least 40 m apart. Places belong to one map.
2. Turn on **Players can take delivery jobs** and press **Save**. You can change the credits per km (25), the least pay (10) and the most pay (200), the shortest delivery (300 m), the minutes allowed per km (2) and **Arrived within** (20 m).
3. In the game, a player drives to a place and types `/job take` (or `/job take <place>`). They get cargo for another place and a time limit. Arriving in the same car pays credits for the straight-line distance. `/job` shows the nearest place or your job, `/job places` lists the places, `/job cancel` stops. Another plugin already uses `/job`? Turn on **Only use /delivery**.

Good to know: the pay counts toward the daily limit for games. With credits off, deliveries still count for challenges and the **Courier** badge (25 deliveries). A job ends without pay when time runs out, or when the player changes car, loses the car, teleports, resets to home, joins a game or leaves. Guests can't take jobs. Positions come from the players' own games, so a modified game can fake a delivery: the server checks the time, the distance driven and the daily limit, and the card lists deliveries that didn't count. Keep a daily limit for games set.
</details>

<details>
<summary id="track-of-the-week"><b>Track of the week</b></summary>

**Games → Track of the week** (off by default):
1. Make sure **Lap times** are on and you have at least one race track (admins make one in the game with `/track new` and a name).
2. Turn on **Pick a track of the week** and press **Save**. You can change the prizes (250, 100 and 50 credits; 0 to 1000 each), **Fewest drivers for prizes** (3; 2 to 20), **Which maps**, how often the chat reminds players (every hour), the Discord posts and the public leaderboard.
3. Every Monday the server picks a track: on an installed map, at least 200 m long, and not marked **Never pick**. Tracks on the map the server is on come first, and a track isn't picked again until the others have had their turn. **Use next week** picks next week's track yourself; **Pick another track** changes this week's (its laps so far are lost).
4. Players type `/totw` to see the board. The best lap by Sunday night wins. With car classes on, every class has its own winner. Prizes are paid in credits outside the daily limits, also to winners who are offline, and the winner gets the **Weekly winner** badge (**Track master** after 5 wins).

Good to know: lap times come from the players' own games. Laps where the car's clock ran slow, or that are faster than any car, don't count, but a modified game can still fake a time: **Remove** takes a player's laps off this week's board. The map is never switched by itself: the chat says so, and the card has **Switch to this map**. If the server is off over Monday, the week is closed when it starts again; a week closed more than 8 days late pays no prizes. These weekly prizes are the only way solo laps pay credits.
</details>

<details>
<summary id="bounties"><b>Bounties</b></summary>

**Games → Bounties** (off by default; nothing is saved while it is off):
1. Bounties need **credits** (Games → Credits and garage) and **cops and robbers**. The card warns you if one of them is off.
2. Turn on **Players can place bounties** and press **Save**. You can change the least and most bounty (50 and 500 credits), the fee (10%), the hours before a bounty comes back (72), the open bounties per player and on one player (3 each), the most credits one player can collect a day (500) and the fewest players in the game (3, guests don't count).
3. In the game, `/bounty Bob 100` shows the cost; typing the same again within 30 seconds places it. The fee leaves the game, the rest sits on Bob. The cop who busts Bob in cops and robbers gets it, and everyone sees a line in the chat. Nobody collects it in time? The credits (not the fee) go back to the player who placed it.
4. `/bounties` lists the open bounties, `/bounty cancel Bob` takes your own back (the fee stays gone), `/bounty off` means nobody can put a bounty on you (and gives back the ones already on you), `/bounty on` undoes that.

Good to know: bounties never make credits, they only move them from one player to another. A player can put a bounty on the same player once a day, and a cop can collect a bounty placed by the same player once a day. The player who placed a bounty never collects it, and a bounty placed after a game began counts from the next game. Guests never take part. Players never see who placed a bounty; moderators do, and can **Remove** one or all on a player (the credits go back). Turning bounties off gives every open bounty back. If you give new players starting credits, keep them low: extra accounts become worth more. An arrest in [Roleplay mode](#roleplay) doesn't collect a bounty; only a bust in cops and robbers does. Not tried in a real game yet.
</details>

<details>
<summary id="roleplay"><b>Roleplay mode (police, speed zones, wanted levels, reset limits)</b></summary>

**Games → Roleplay** (off by default; nothing is saved while it is off). The makers have not tried Roleplay mode in a real game yet: try it with a friend first, and turn it off if something goes wrong.

**Turn it on**
1. Turn on **Roleplay mode**.
2. Under **Police**, pick **Who can go on police duty**: **Players on the list and admins** (the names in the **Police list** plus your in-game admins) or **Anyone (not guests)**. Optional: a **Discord role for police**. People with that role can go on duty too; this needs the Discord bot, and their BeamMP name must be linked. **Most police on duty at once** is 0 (no limit) by default.
3. Press **Save**. If the helper mod isn't on the server yet, it is added; restart the server once, and players download it when they join. The game picks up later changes within 10 seconds.
4. Make **speed zones** (see below). Without zones (and without a limit everywhere outside zones), nobody is fined for speeding.

**Police.** Police go on and off duty with `/duty` (they need a car; at most one switch every 10 seconds). Everyone sees "*name* is now on police duty." and a blue **COP** tag over the car. Guests never go on duty, and a wanted player can't.
- `/pullover` (or `/po`) stops the nearest driver within 80 m; `/pullover name` stops one driver. The driver has 20 seconds to stop: 5 km/h or less, with the officer within 30 m. The clock waits while the driver's game is paused or loading (at most 2 minutes).
- Then `/ticket 50` (1 credit up to the **Highest ticket**, 50) or `/release`. A stop with nothing done for 2 minutes ends by itself.
- A driver who drives on when the time is up, gets 150 m away, or drives off at more than 20 km/h after stopping, becomes **wanted**.
- **Arrest:** a wanted driver who stays at 20 km/h or less within 10 m of an officer on duty for 3 seconds is arrested, with or without a stop. The fine is 50 credits per wanted level, the wanted level goes back to 0, and the helper mod holds the car still for 10 seconds (a reset in that time counts as fleeing again). Everyone sees "*officer* arrested *driver*!". The officer gets 20 credits, never more than the driver really paid, at most once per officer and driver in 30 minutes, and never for arresting a guest. The reward counts toward the daily limit for games.
- Limits for police: 2 stops at once, 30 seconds between stops, 2 minutes before stopping the same driver again, and the same driver at most 3 times an hour unless they are wanted. Police can't pull over other police on duty.
- A ticket takes credits only after an offence the server saw in the last 15 minutes (speeding, a reset over the free ones, ramming) or from a wanted driver; otherwise it is a warning. Turn off **Tickets only after an offence the server saw** if police may fine for anything. An officer gives at most 4 tickets with credits an hour. A driver with no credits left gets a warning.

**Speed zones and fines.** A zone is a circle on the map with a speed limit. An admin drives there and types `/zone new Main 50` (60 m around the car, 50 km/h); `/zone new Main 50 120` makes it 120 m. Limits are 20 to 250 km/h, the radius 20 to 300 m. `/zone delete Main` deletes a zone made in the game. On the card, **Speed zones** lists the zones of every map, with **Rename**, **Limit (km/h)**, **Turn off** and **Delete**, and **Add a zone at a player's car** makes one where an online player's car is. A new zone can't be too close to another one, and a map takes up to 100 zones made in the game. Optional: **Limit everywhere outside zones** (0 = none, or 30 to 250 km/h).
- The server clocks a car when it is more than 10 km/h over the limit (**Speed allowed over the limit**) on two looks in a row.
- The fine is 20 credits, plus 10 for every full 10 km/h above that, at most 100. In a 50 zone: 61 to 69 km/h costs 20, 70 to 79 km/h costs 30. At most one speeding fine per zone a minute.
- 40 km/h or more over the limit (90 in a 50 zone) also raises the wanted level.
- Police on duty are fined too, except while they run a stop or are within 300 m of a wanted driver.

**Wanted level** (1 to 3, a red **WANTED** tag). It goes up for: 40 km/h or more over a limit, not stopping for the police, a reset during a stop or while wanted (this also costs 50 credits), a reset while the car is held after an arrest, and leaving the server during a stop (no credits are taken for that). It drops by one after 5 minutes without a new offence; the clock only runs while the player is online, in roleplay and has a car. Leaving doesn't clear it: it is kept for 30 minutes. A wanted player can't go on duty, can't use `/tp`, and can't join a game or take a delivery job. Police who become wanted go off duty.

**Reset limits and costs.** 3 resets an hour are free; each one over that costs 25 credits. These count as resets: a reset, a spawn of another car (the first car after joining, or after 5 minutes without a car, is free; props and trailers don't count), an edit of a car, `/repair` and `/tp`. A car that jumps far (a recovery) counts only while its driver is wanted or in a stop. The **Cruise and roleplay** style turns `/tp` off and offers to make `/repair` free, because this rule counts resets instead.

**Fines, refunds and the card.** Fines leave the game: nobody receives them. A player pays at most 300 credits in fines an hour; after that they get warnings ("No more fines for you this hour"), but the police can still stop them. With credits off, every fine is only a warning, and the card says so. Guests never pay but are warned, and can still be stopped and arrested. Moderators see the **Last 24 hours** list on the card: fines, arrests, wanted levels, stops and who went on duty. With credits on, an admin can press **Give back** on a fine in that list (once per fine, within 7 days). Viewers see the card only while roleplay is on, without names. Every number above can be changed on the card under **Rules**.

**What players see.** With the helper mod (players download it from your server when they join), a small panel shows the player's state: **CIVILIAN**, **WANTED** with the level, **PULL OVER** with the seconds left, **STOPPED**, **UNDER ARREST** with the seconds left, or **FLEEING**; and the speed limit where they are and the resets left this hour. Police see **POLICE**, **ON DUTY** or their stop, the nearest wanted driver with the distance and direction, and a bar while an arrest is being held. Tags show over the cars: **COP** (blue), **WANTED** (red), **AI** (grey). A race, game, delivery job or lap timing panel comes first. Without the helper mod (for example when a player's game didn't load it), the rules still apply and every message comes in the chat, but there is no panel, no tags and no car hold, and not stopping or leaving during a stop doesn't make that driver wanted (they couldn't see the countdown); the stop just ends.

**Chat commands** (while roleplay is off, these are left alone, so another plugin can use them):
- `/duty` - go on or off police duty
- `/pullover` or `/po`, or `/pullover name` - pull over the nearest driver, or one driver
- `/ticket 50` - fine the stopped driver
- `/release` - let the stopped driver go
- `/rp` - your wanted level, resets left this hour and police on duty (police: also how many drivers are wanted)
- `/rp ai off` and `/rp ai on` - your game stops driving AI traffic, or may drive it again
- `/zones` - the speed zones on this map
- `/zone new name kmh`, `/zone new name kmh radius`, `/zone delete name` - admins only

Good to know: players in a race, a party game, cops and robbers or a delivery job are left out of roleplay until it ends; so are players who still have to pass the bot check or agree to the server rules. Wanted levels, stops and reset counts are kept in memory only: a server restart clears them. Speed and positions come from the players' own games, so a modified game can avoid a fine (but never cause one for someone else). If the speed zone file gets damaged, every zone pauses; the card says so and has **Start again** (zones made in the game are then lost). Arrests are not counted per officer.
</details>

<details>
<summary id="roleplay-experimental"><b>Roleplay mode: the experimental parts (AI traffic, background traffic game, AI police)</b></summary>

**Experimental.** These parts are under **Games → Roleplay → Experimental** (AI traffic and the background traffic game are in the folded part **AI traffic**). Each one is off by default, and none of them was tried in a real game by the makers. They depend on how the game behaves in multiplayer, so they may not work on every set-up. Switch on one at a time, with a friend, and watch.

**Ramming fines** (off): both players' games must report the same crash within 3 seconds, and the server must have seen the two cars close together. The clearly faster car is at fault. The first ram in 10 minutes is a warning; after that it costs 50 credits (**Fine for ramming**) and raises the wanted level. Police who hit the driver of their own stop or a wanted driver are not fined.

**Block reset keys after this many resets an hour** (0 = never; or 4 to 20): blocks the reset keys and `/repair` for that player until the hour's count is lower again. It blocks the keys only: menus may still reset a car, and the cost still applies.

**AI traffic** (off). AI cars (the game's own simple traffic cars) drive on the roads. An AI car is never fined, never earns credits and isn't in games, lap times or the live map. Before you start, know this: **the BeamMP server can't drive cars**. Every AI car comes from a real BeamNG.drive game, and **every player's PC still has to run each AI car near it like a real car**. AI traffic costs every player frames. Keep the number small: **AI cars on the whole server** is 6 by default and 12 at most, and the card warns above 8.

**Who drives the AI cars** (only the owner can change this):
- **One shared traffic game on your PC** (the default). One game drives every AI car and moves the traffic to where the players are, up to 16 players in turn. Players' PCs then don't drive or send AI cars, and a player who leaves doesn't take traffic with them. But with more players than AI cars, each player sees few or none at a time. That game is the background traffic game (below) or a player's own game: type up to 4 names under **Players whose own game may drive the shared traffic** (BeamMP accounts only, never guests; only people you trust). The background traffic game comes first, then the first name on the list who is ready: online for 30 seconds, with the helper mod and a car, not away, not in a game or a police stop, and not after `/rp ai off`. A new driver takes over after a minute, at most once in 5 minutes unless the driver left. **When no traffic game is online**: **No AI cars**, or **Each player's own game drives a few** (after 3 minutes).
- **Each player's own game.** Every player's game drives a few AI cars near that player (**AI cars per player**, 1 by default, at most 3; together never more than **AI cars on the whole server**). Other players see them as that player's cars. With more players than AI cars, the players who joined first get one each.
- A player whose game drives AI cars is told so in the chat. `/rp ai off` stops it for them.
- The server removes an AI car that drives like a player's car: over 140 km/h, or kept slow next to a car in a police stop. It also removes AI cars that stand still for 20 seconds or that the game never reported.

**The car limit (MaxCars).** AI cars count as the driving player's cars, so the card asks you to raise the car limit: **Raise it to N** (N = **Own cars per player while AI traffic is on**, 2, plus the AI cars one game drives: 2 + 6 = 8 with the defaults in shared mode, 2 + 1 = 3 when each player's game drives them, one more with AI police). With the background traffic game's account name set, the same button also raises **MaxPlayers** by one (not when it is already 100). Except on Windows, the server restarts once by itself; on Windows, restart it yourself. While the limit stays raised, each player may have only 2 cars of their own ("Too many cars"), even with AI traffic off. To undo it, press **Put the car limit back** (or **Put the limits back**) on the card. Switching AI traffic off doesn't do this for you.

**Background traffic game** (off; **Windows only**; the owner only). EasyServer starts a second BeamNG.drive on your PC when the server starts. It joins your server as a player and drives the shared AI traffic, and it is closed when the server stops. What you need:
- **your own copy of BeamNG.drive from Steam on this PC** (EasyServer checks this first) and the BeamMP launcher, installed the normal way;
- a **second BeamMP account** for the traffic game (not your own: BeamMP throws out the older of two logins with the same name). Type its name under **Name of the traffic game's BeamMP account**, for example "MyServer Traffic";
- a graphics card, at least 16 GB of memory (16 GB is tight), a Windows user folder path without spaces (Windows' short form of the path counts; the card checks it), and launcher ports 4450 and 4451 free;
- the dashboard running as you (not as administrator or a service), the PC logged in and awake, and the game window visible (you can minimise it, or tick **Keep its window minimised**);
- the raised car and player limits (**Raise them**). The traffic game takes one player place: the limit goes up by one and that place is kept for it, so other players still see the old limit. If MaxPlayers is already 100, it takes a normal player place;
- if the server is invite-only or **Discord members only**, the account must be allowed in.

The card shows every requirement with a tick or a cross; the switch **Start a background game for AI traffic with the server** works only when all pass. Set it up once (the card's steps, under **Set up the traffic game once**):
1. Make a second BeamMP account for it at forum.beammp.com. EasyServer can't do this for you. Don't use your own account. Type its name above.
2. Close your own BeamMP and BeamNG.drive.
3. Press **Open the traffic game for set-up**. BeamNG.drive opens with its own settings folder.
4. In that game: answer the first questions. Then Options -> Multiplayer -> Show advanced options -> Launcher port: 4450. Then log in with the second account. Pick low graphics. If the login doesn't show, quit and press the button again.
5. Quit the game, then press **Check the set-up**.
6. Start your own BeamMP once and check that it still shows your own name.

After that, the traffic game starts about 20 seconds after the server runs. The card shows what it does ("driving 6 AI cars", or why it stopped). If it doesn't join within 4 minutes, leaves, or stops moving, EasyServer tries again after 30 seconds and then 2 minutes; after 3 failed starts in a row it gives up and sends you a notification, and **Try again** starts it again. **Stop the traffic game** stops it until the server starts again; turning the switch off stops it for good. It costs your PC at least as much as playing: a second game's memory and graphics card time, the physics of every AI car and every player's car, a second copy of your server's mods on disk, and upload. If you play on the same PC, your own game gets slower. The traffic account is left out of the player lists and counts, votes, AFK kick, credits, police and the rules, and its chat is dropped. If it stops joining after a BeamMP update, start your own BeamMP once so it updates.

EasyServer never downloads, installs, updates or pays for the game, never starts anything through Steam or talks to Steam's servers, never reads Steam's login files, never creates an account and never types or reads a password. Only one server on a PC can use the background traffic game. It isn't offered in Docker, on Linux (there a player's own game can drive the shared traffic) or on a Mac.

**AI police when nobody is on duty** (off). Only when AI traffic runs in **Each player's own game**; in shared mode it stays off. While nobody is on police duty, each player's own game adds one AI police car (the game's plain police car) that chases only that player. When it starts a chase the player becomes wanted (no fine). When it stops the player, the fine is the arrest fine (at least one wanted level), the car is held for up to 5 seconds and nobody gets a reward; at most once in 2 minutes. When the first player goes on duty (and when the last one goes off), every AI car vanishes and comes back once, without (or with) the police car.

**Good to know / limits:**
- Nothing of Roleplay mode was tried in a real game by the makers. The background traffic game was not tried on a real PC: whether it starts with Steam closed, whether a minimised window keeps driving, and whether the shared traffic reaches players who are far apart are not known yet.
- AI police doesn't run while **Each player's own game drives a few** stands in for a missing traffic game.
- With AI police on, a player who spawns the game's plain police car by hand in the first seconds of their AI window can have it taken as their AI police car. With the normal helper mod that car is never reported as AI, so the server removes it after about 45 seconds. Nobody has checked yet that the game spawns this police car with the config the server expects.
- On Windows, any change to the server's settings while it runs (not only the car and player limits) keeps the background traffic game from starting until the server is restarted. The card then asks for a restart.
- If the dashboard itself restarts, it forgets that a Windows server is waiting for a restart. The card can then show the limits as raised while the running server still uses the old ones; the plugin then keeps no extra player place until the server restarts.
- At MaxPlayers 100 the traffic game takes a normal player place, so real players get one place fewer.
- "*name* is now on police duty." and the duty row in the **Last 24 hours** list appear at most once in 5 minutes per officer.
- If the roleplay settings file can't be opened for a moment (for example a virus scanner's lock), the plugin keeps the last roleplay settings for about 30 seconds before it treats roleplay as off.
- The traffic game's status is shown only on the Roleplay card, not on the Health page.
</details>

### Your team

<details>
<summary><b>Give friends their own login (admins, moderators, viewers)</b></summary>

**Settings → Users & roles** (only you, the owner, see this):
1. **Invite someone:** pick a role (and, with several servers, which server) → **Make invite link** → send it. They choose their own name and password - you never see it. The link works once and stops working after 1 hour, so a leaked link is useless soon; open invites can be revoked. Or add an account yourself under *Or add an account yourself*.
2. Roles:

| Role | Can |
|---|---|
| **Viewer** | Look at everything, change nothing |
| **Moderator** | Kick, mute, ban, unban, who can join, restart the server, maintenance mode, chat messages |
| **Admin** | Everything except users, passwords, two-step login, access from the internet, the status page, server plugins, the AuthKey, the ntfy server, Join without port forwarding, Discord role rewards, the weekly report, public player pages, restoring and importing backups, where backup copies go (Google Drive too), importing a BeamMP server, deleting a server, automatic updates, the wake helper, other computers at home, and who drives the AI traffic (with the background traffic game) |
| **Custom roles** | Whatever you tick: Players · Start & stop · Maps & events · Mods · Server config · Dashboard settings |
| **Owner** (you) | Everything |

3. **Only some servers:** with more than one server, **Servers…** gives an account a role per server (e.g. admin on the drift server, nothing on the others). Such an account can't change dashboard-wide settings.
4. **From the internet:** tick *From the internet* for an account. It then needs its own two-step login (set up under **My account** - click your name at the bottom left - or right away when they accept an internet invite), and access from the internet must be on (Settings → Access from the internet). Untick it and they're logged out at once.
5. Change a role, reset a password or two-step login, disable or delete someone at any time on the same card. Everyone can change their own password and two-step login under **My account**.
6. **Sign in with Discord** (team members only - the owner always uses the password): tick *Let team members sign in with Discord* on the same card. Each member links their Discord once under **My account**, then presses **Sign in with Discord** on the login page instead of typing a password. Their two-step code is still asked for, and the internet rules above still apply. It goes through a small EasyServer sign-in service that stores nothing ([how it works](login-service/README.md)).

**Logs → Activity log** shows who did what, when and from where - including Discord commands and in-game admin actions.
</details>

<details>
<summary><b>Discord: alerts, status message, bot and chat bridge</b></summary>

**Alerts and the live status message (webhook - 1 minute):**
1. In Discord: your channel → **Edit channel → Integrations → Webhooks → New webhook → Copy webhook URL**.
2. Dashboard: **Settings → Discord** → paste it, turn on **Send to Discord**, **Send test**, then **Save notification settings**.
3. Choose what you're told about under **Notify me about**.
4. **Settings → Discord bot → Live status message** keeps one message in the channel up to date (servers, players, CPU, next events).

**Slash commands (bot - 5 minutes):**
1. Open [discord.com/developers/applications](https://discord.com/developers/applications) → **New Application** → name it.
2. **Installation** → set **Install Link** to **None** and save (otherwise Discord won't let you make the bot private).
3. **Bot** → turn **Public Bot** off. For the chat bridge also turn on **Message Content Intent**. Then **Reset Token** → **Copy**.
4. Dashboard: **Settings → Discord bot** → paste the token, turn the bot on, **Save**. When it says **Online**, click **Add the bot to your Discord**, pick your Discord server, and choose it in **Discord server the bot answers in**.
5. Type `/status` in Discord. New commands can take a minute - restart Discord if they don't show up.

For **Show events in Discord's Events list** (Config → Events) the bot also needs **Create Events**: click **Add the bot to your Discord** again and pick the same server (the link asks for it), or in Discord open **Server Settings → Roles →** the bot's role and turn on **Create Events**.

Commands: `/status`, `/events`, `/top`, `/player`, `/leaderboard`, `/results` and `/join` (everyone), `/link` and `/unlink` (players, for event sign-up pings, **Discord members only** and role rewards; they are there only while one of those is on. A link code works once; a BeamMP name already linked to another Discord account must be unlinked there first), `/appeal` (banned players, only while [ban appeals](#server-rules-and-ban-appeals) are on), `/start`, `/stop`, `/restart`, `/sleep` and `/whitelist` (people with **Manage Server**, or the Discord users you allow). **Chat bridge**: the game chat appears in the channel and messages from the channel appear in the game.

**Join alerts:** **Config → Join alerts** posts when chosen players join ("Dani just joined - 3/8 online") and can ping a role.
</details>

<details>
<summary id="discord-role-rewards"><b>Discord role rewards (roles for champions and top players)</b></summary>

**Settings → Discord role rewards** (only the owner; off by default; needs the Discord bot):
1. **In Discord** (the dashboard can't do this for you): **Server Settings → Roles** → the bot's role → **Permissions** → turn on **Manage Roles**. Then drag the bot's role above every role you want to give. Use plain roles made for rewards (a name and a colour). Back in the dashboard, press **Check again**.
2. **Add a reward** (up to 20): pick what earns it - **Last championship or tournament winner**, **Last season's winners**, **Everyone with a badge**, or **Top players of a leaderboard** (top 1 to 10 of "Most played (last 30 days)" or "Championship standings (now)") - then the server and the role. Press **Save**.
3. **Turn on** shows a preview first: who gets and loses which role, and about how long it takes. Nothing changes in Discord before you turn it on there.

Players get roles only after they link their Discord: they type `/discord` in the game, then `/link` with the code in your Discord.

Good to know:
- The bot never creates, edits or deletes a role. It refuses @everyone, roles that Discord or another app manages, roles above its own, roles that decide who can join (Discord members only) or give reserved places, and roles with powers beyond chatting and voice. It only takes back roles it gave itself.
- It's slow on purpose: at most 10 role changes a minute (you can pick 1 to 30), and leaderboards are counted again every 6 hours. A role is taken back only when two recounts agree. A reward that more than 300 linked players have gives the role to nobody.
- Lap times and speeds come from the players' own games, so pick badges that are hard to fake, like Trophy winner or Season champion.
- **Turn off and take back roles** or **Turn off and keep roles** (the bot then forgets what it gave).
- The rewards and the list of roles given stay on this computer and are not in backups or exports. On a new computer, set them up again; roles given before stay in Discord.
</details>

<details>
<summary><b>Alerts on your phone, Telegram, Slack, email and more</b></summary>

All alert channels use the same switches under **Settings → Notify me about**. Security alerts always go everywhere you set up.

- **Phone (ntfy):** install the free **ntfy** app (Android / iPhone), then **Settings → Phone app** → turn on **Send notifications to my phone** → **Save** → scan the subscribe QR code → **Send test**. Stored privately and encrypted.
- **Telegram:** in Telegram open **@BotFather** → `/newbot` → copy the token. **Settings → Telegram, Slack & other apps** → paste it → **Save**. Send your new bot a message (or add it to a group) → **Find my chat** (it shows whose chat it found; say yes only if it's yours) → turn on **Send alerts to Telegram** → **Save** → **Send test**.
- **Slack, Teams, Mattermost, Rocket.Chat, Google Chat, Home Assistant, n8n, Zapier ...:** create an *incoming webhook* in that app, paste its address under **Any app with a webhook**, turn it on → **Save** → **Send test**.
- **Email:** **Settings → Email** - turn on **Send emails**, fill in your provider's SMTP server, then press **Save notification settings** below these cards. Gmail / Outlook need an *app password* from your account's security settings.
- **Discord:** see the Discord guide above.
</details>

<details>
<summary id="weekly-report"><b>Weekly report</b></summary>

**Settings → Weekly report** (only the owner; off by default):
1. Set up at least one alert channel first (Discord, email, the phone app, Telegram or a webhook). The report goes to the ones that are on.
2. Turn on **Send me a weekly report**, pick the **Day** and **Time** (Monday 09:00 by default, this computer's clock; in Docker the container's clock, UTC unless your panel sets TZ) and press **Save**. **Send a test now** sends one at once.

The report covers the last 7 full days of each server: how many people played and how many were new, the busiest time, the most played map, games and laps, player reports, kicks and bans, how long the server was online and its crashes, plus backups and waiting updates. The card shows a preview and the last report. It shows only numbers unless you tick **Show player names** (then the 3 players who played most and the new players). It never lists who was reported or banned.

If the computer was asleep or off at the planned time, the report goes out when it is back, at most a day late; it is never sent twice in one week. The Notifications page only gets a short note that it was sent, because every team member can read that page. If your Discord alerts go to a channel your players read, the card warns you. How it looks in real Discord, Telegram, ntfy and email hasn't been checked yet.
</details>

<details>
<summary><b>Phone app</b></summary>

- **Android:** download `BeamMP-EasyServer.apk` from the [latest release](https://github.com/Csabika-dev/beammp-easyserver/releases/latest), install it, then scan the QR code under **Settings → Phone app**. The app remembers your dashboard's certificate, so it only ever talks to your server. It also has a **Wake up** button when the server computer sleeps. **Updating the app:** uninstall the old EasyServer app first, then install the new file and scan the QR code again. For now each release is signed with a new key, and Android refuses to install it over the old app.
- **Stay logged in:** turn on **Stay logged in on this device** on the login page (on by default in the Android app). Your phone or PC then logs in by itself for 30 days after the last visit. **Settings → Remembered devices** lists them; forget one you lost there. Logging out, changing the password (also with the reset-login tools) and turning two-step login on or off forget them too.
- **iPhone:** open the dashboard in Safari → Share → **Add to Home Screen**.
</details>

<details>
<summary><b>Public status page (for your players)</b></summary>

1. **Settings → Public status page** → turn it on.
2. Choose whether to show player names, a map with where the cars are (only dots unless names are on) and the mod list (with the download size), optionally a title → **Save**.
3. Share `http://<your-address>:30815/status`. It shows each server's state (online, offline, maintenance, sleeping), players, map, mods, the next event and 30-day uptime. No login, no buttons, and no address unless you turn on **Show the address to join with** (without Hide my IP or a tunnel, that shows your home IP to anyone with the link).
4. For a website or bot: `/status.json`.

At home it works right away. Players outside your network can only open it when **Settings → Access from the internet** is on (see below) - otherwise share Discord's live status message instead.
</details>

### When something goes wrong

<details>
<summary><b>Someone can't join</b></summary>

1. **Health → Someone can't join?** → type their BeamMP name → **Find out why**. It reads what happened to their last join attempt (banned, not on the allow-list, maintenance, guest blocked, anti-bot, too many from one connection, server full ...) and tells you the fix.
2. Nobody can join? **Health → Check again** (or **Full check** for the outside view). Red items say what to do - usually the port isn't forwarded, the AuthKey is missing, or the server isn't running.
3. **Logs → Explain the whole log** lists every error and warning in plain English. Click any red or yellow line to explain just that line.
4. Still stuck? **Health → Send feedback** opens a filled-in GitHub issue (see [Feedback](#feedback) below). For a forum or Discord: **Health → Download diagnostic report**. Keys, tokens, passwords and public IPv4 addresses are taken out of it. Home network addresses, IPv6 addresses, player names and your server's name stay in it, so read it before you share it.
</details>

<details>
<summary><b>Undo a config change ("What changed?")</b></summary>

**Config → What changed?** keeps the last 40 versions of the config with who changed it and why (a save, a preset, a template, a map switch ...).
- **Show change / Compare with now** lists exactly which settings changed (before → after); **Show the exact lines** shows the raw text.
- **Restore** goes back to that version (your AuthKey is kept). The current version stays in the list, so you can undo the undo.
- **Compare with another server** shows how two of your servers differ.
</details>

<details>
<summary><b>The server keeps crashing or lagging</b></summary>

- **Health** shows memory and disk. **Settings → Computer load** has 24-hour graphs of processor, memory, upload and players.
- Low-resource warnings come with a suggested player limit. Try the **Weak computer** preset, fewer Max cars, or light mode for map mods.
- **Logs → Explain the whole log** - crashes, out-of-memory and broken mods are recognised.
- Running several servers? **Servers → Limits…** caps CPU, RAM and mod download speed per server.
- EasyServer restarts a crashed server automatically and tells you (if crash notifications are on).
</details>

<details>
<summary><b>My drive is full: keep the mods on another drive (Windows)</b></summary>

Don't move the server folder by hand: only the mods need the room, and they can live on another drive.

1. Stop the server.
2. **Mods → Where the mods are kept** (only the owner sees it): type a folder on another drive of this computer, like `D:\` or `D:\BeamMP mods`, and click **Move the mods there**.
3. EasyServer makes its own folder there (`EasyServer mods`), copies every mod, checks each copy and only then deletes the old files. You can cancel while it copies. If the power goes out half-way, no mod is lost: EasyServer puts things in order when it starts again.

**Move them back** does the same the other way round. Each server has its own setting.

- The drive has to be in this computer or plugged into it, and formatted as NTFS. Network folders don't work. With a USB drive: the server can't start while the drive isn't plugged in, and the Mods page, Health and Start say so.
- `Resources\Client` in the server folder is then a link (a junction) to the other drive. Everything that used that folder goes on using it.
- **You linked the folder yourself** (`mklink /J`)? That works too. With `mklink /D` the Mods page asks once if you made the link: press **Yes, I made it**. Link the *folder* `Resources\Client`, not single files: EasyServer doesn't use shortcuts or links to .zip files, and the Mods page names the ones it finds.
- Deleting the server in the dashboard also deletes the folder EasyServer made on the other drive. Uninstalling EasyServer leaves it there and shows you where it is. A folder that you linked yourself is never deleted.
</details>

<details>
<summary><b>My antivirus warns about an unsigned PowerShell script run by a scheduled task (Windows)</b></summary>

If the script is `C:\ProgramData\BeamMP-EasyServer\guard.ps1`, it is a part of EasyServer. It belongs to the **BeamMP-only guard** (Settings). The dashboard has no administrator rights, so it can't change Windows Firewall itself. The scheduled task **BeamMP Guard (EasyServer)** runs this script once a minute as SYSTEM. It puts the addresses that the dashboard wants to block into Windows Firewall, and only for the ports of your running BeamMP servers. The installer sets the task up even when the guard is switched off.

The warning is understandable: the script is **not signed**, and the task starts PowerShell with `-ExecutionPolicy Bypass`, which is needed to run an unsigned script. Other programs, also bad ones, do the same. So check it before you allow it:

1. Open **Task Scheduler → Task Scheduler Library → BeamMP Guard (EasyServer) → Actions**. The path after `-File` must be exactly `C:\ProgramData\BeamMP-EasyServer\guard.ps1`. Another path or another name isn't ours: don't allow it.
2. If you like, open that file in Notepad and compare it with [windows/guard.ps1](windows/guard.ps1) here. Only administrators can change the file.
3. Allow only this one file in your antivirus, never PowerShell as a whole.

If you leave it blocked, the server, the dashboard and everything else go on working. Only the BeamMP-only guard stops working: addresses it wants to block are no longer blocked in Windows Firewall.
</details>

### More

<details>
<summary><b>Run several servers / copy a server</b></summary>

1. **Servers → Add a server**.
2. **Start from**: *a fresh server*, or *a copy of* an existing one - the copy gets its config, who can join, moderation, bans, chat messages, events and restart times (mods aren't copied - use a modpack).
3. Name, a **free port** (each server needs its own, and its own port forward for internet play), optionally its own AuthKey (one key per public server).
4. **Create server.** Pick which server the other pages manage with the **Server** menu at the top of the sidebar.

Each server runs on its own - one crashing doesn't affect the others - and one BeamMP update updates them all. **Limits…** caps CPU, RAM and mod download speed per server.
</details>

<details>
<summary><b>Manage the server from outside your home</b></summary>

Not available on a Mac: never forward the dashboard port (30815) there.

**Settings → Access from the internet** is only allowed once:
1. **HTTPS** is on (Settings). The browser warns you the first time - compare the fingerprint shown in Settings, then continue.
2. **Two-step login** is on (scan the QR code with an authenticator app).
3. Your password has at least 12 characters.

Then forward port **30815 (TCP)** on your router. Wrong passwords lock the visitor out for 15 minutes and notify you. Team accounts only work from home, unless you tick **From the internet** for them (**Settings → Users & roles**) and they have their own two-step login.

Forgot the password or lost your phone? Linux: `sudo beammp reset-login`. Mac: `limactl shell easyserver -- sudo beammp reset-login` in Terminal. Windows: double-click `Reset-Dashboard-Login.bat` (it also turns off Join without port forwarding), then open the dashboard on the server computer. All of these also turn off two-step login and access from the internet: turn them on again afterwards.
</details>

<details>
<summary><b>Don't run the computer 24/7 (sleep and Wake-on-LAN)</b></summary>

1. **Settings → Sleep & wake-up → Auto-sleep**: the computer sleeps when nobody has played for a while (15 minutes to 8 hours), optionally only between certain hours. It never sleeps while someone is online, an event runs or starts within 30 minutes, or the dashboard is being used. **Sleep now** and Discord `/sleep` work too.
2. **Wake up by itself** 10 minutes before every event, and optionally every day at a set time - no extra device needed.
3. **Wake-on-LAN** (wake it on demand): connect the computer with a **network cable** (Wi-Fi can't wake it; laptops must stay plugged in) → **Turn on** next to the cable adapter. The **compatibility score** lists exactly what still has to change (e.g. a BIOS setting).
4. **Waking it from anywhere:** the **router guide** has steps for FRITZ!Box, ASUS, TP-Link, Ubiquiti, MikroTik, OpenWrt, Netgear and others. Or use the **wake helper** on a Raspberry Pi or any always-on device at home: it answers `/start` in Discord and the **Wake up** button in the phone app while the server sleeps, without port forwarding.
   - Linux / Raspberry Pi: `curl -fsSLO https://raw.githubusercontent.com/Csabika-dev/beammp-easyserver/main/wake/install-wake-helper.sh && sudo bash install-wake-helper.sh`
   - Windows: `BeamMP-EasyServer-WakeHelper.zip` from the latest release → `Install-Wake-Helper.bat`
   - Pair it with the code from **Settings → Sleep & wake-up → Wake helper**, then **Test the helper**.
</details>

<details>
<summary><b>Backups and moving to a new computer</b></summary>

- **Nightly backups** (on by default, Settings → Automatic backups): every server's settings, allow-list, bans, moderation, messages and rotation, its events, credits, garages, championships, challenges, classes, sign-ups, mod packs, reserved places, delivery jobs, track of the week, bounties, day and night, AFK kick, high-ping kick, server rules (and who agreed) and the ban appeal settings, at 03:30, optionally with mods. Not in them: keys and passwords, the tunnel's key and addresses, Discord role rewards, a server style's undo, and the ban appeals themselves. The last 7 are kept - download one any time, or click **Restore** to put it back (the owner; how things are right now is saved first, so it can be undone; tick boxes in the question choose whether the backup's mods and its alert and email settings come back too). The settings, police list and speed zones of Roleplay mode are in the backups too.
- **A copy somewhere else** (only the owner): if this computer's disk dies, the backups on it are gone too. Under **Settings → Automatic backups → Keep a copy somewhere else**, choose a USB drive or folder, or another computer at home (one you set up under **Servers → Other computers at home**; not in Docker). Every new backup is then copied there too.
- **Google Drive** (only the owner): the **Google Drive** card in **Settings** copies every nightly backup to your own Google Drive. It first needs a free Google app of your own, a one-time set-up of about 5 minutes; the card shows the steps. On a new computer, do the same set-up, connect the same Google account and press **Restore**.
- **Move or restore:** **Settings → Backup / move to another computer → Export settings** (or **Export settings + mods**). On the new EasyServer: **Import…** the file. Mods are virus-checked again; keys and passwords are never exported, so paste the AuthKey again. Your own alert and email settings stay, unless you tick **Also take the alert and email settings from the file** (only for a file you made yourself).
- **A plain BeamMP server** (not EasyServer): see [Move an existing BeamMP server into EasyServer](#move-an-existing-beammp-server-into-easyserver).
</details>

<details>
<summary><b>Move the server to another drive (Windows)</b></summary>

Is your C: drive too small? Don't move the folder yourself: the shortcuts, the start at login and the firewall would still look for it in the old place. The installer does it for you.

1. Run `Install-BeamMP-Server.bat` again.
2. At **Install folder**, click **Browse...** and choose the other drive. You see how much space is free there.
3. Press **Install**, then **Move**. (**Keep it where it is** changes nothing.)

Settings, mods, players, backups and passwords go along, and nothing is downloaded again. The server is off while the files are copied, and every file is checked. If something goes wrong, your server stays where it was and works as before.

When the server runs from the new folder, the installer asks if it may delete the old copy. Until you say yes, the old copy stays, with your keys and passwords in it. If you say no, the installer asks again the next time you run it.

- The new folder must be empty or new, on a drive in this computer that is formatted as NTFS. Network drives don't work.
- The new folder can't be in OneDrive: it would copy your keys and passwords to the internet.
- If your server is on a drive that is not connected, the installer stops and tells you which one, instead of making a new, empty server.
- If your mods folder is a link (junction) to another drive, the link goes along and the mods stay where they are.

</details>

---

## Feature reference

### Cars & chat (Config page)

All of this runs in the small EasyServerStats plugin on the server, so players don't need to install anything. Changes work right away, without a restart.

- **Remove all cars on a schedule (on by default):** removes every car once a day at 04:00, or every 1, 2, 3, 4, 6, 8 or 12 hours if your server is busy. Players get a countdown in the chat first (30 minutes by default, then 15, 10, 5, 2, 1 minute, 30 seconds and 10…1), and can spawn a fresh car right after.
- **Remove abandoned cars (off by default):** a car that hasn't moved for 5 minutes (adjustable) is removed; its owner gets a warning 1 minute before. Cars of players who leave are removed by BeamMP itself.
- **Chat commands (off by default):**
  - `/countdown 5` - a "3… 2… 1… GO!" in the chat for drag races and touge runs
  - `/tag drift` - shows `[DRIFT]` in front of your chat messages (you choose which tags exist); `/tag off` removes it
  - `/top` - server records: top speed, distance driven and the longest drive without a reset; `/top me` for your own
  - `/help` lists the commands that are on
- **Day and night** (off by default; Config → Day and night): players vote with `/vote day` or `/vote night` and `/yes`, in-game admins use `/sky day|night|normal`, or you fix *Always day* / *Always night*. Every game shows noon or midnight and the clock stands still, for 15 minutes to until the restart. Uses the helper mod; no weather. See [Day and night votes](#day-and-night).

### Moderation & anti-bot (Config and Players pages)

- **Kick, mute and ban** from the Players page: bans can be for an hour, a day, 7 or 30 days, or forever, with a reason players see. Send a message to everyone in the game chat.
- **Admins** you name can use `/kick`, `/ban name 1d reason`, `/mute name 10`, `/unmute` and `/unban` in the game chat. Their bans are saved in the dashboard too.
- **Kick words:** players who write one of these words are removed at once - kicked, or banned for 1 hour, 1 day, 7 days or forever. Whole words only, admins are never removed, works even with the chat filter off.
- **Player reports** (on by default): players type `/report name what happened`. You get an alert wherever your notifications go (dashboard, Discord, email, phone) with the chat just before it, admins in the game see it at once, and it waits under **Players → Reports** until someone marks it handled. One report a minute per player.
- **Vote kick** (off by default): when no admin is online, `/votekick name reason` starts a vote. If more than half of the other players type `/yes` within 90 seconds, that player is out for 10 minutes. It needs a minimum number of players online (4 by default), admins can't be voted out, players who joined in the last 2 minutes can't vote, and each player can start one vote every 5 minutes.
- **Chat history** (Players page, on by default): search the game chat by word or player, click a message to see what was said around it. Messages players didn't see (muted, caught by the filter) are marked *hidden*. It stays on this computer (up to 10 MB); admins can delete it. Moderators can read it, viewers can't.
- **Chat filter** (off by default): hides blocked words, @everyone and Discord invite links, and refuses player names with links. Repeat offenders are muted for 5 minutes.
- **Anti-spam** (off by default): too many messages in 10 seconds = a 2 minute mute.
- **Anti-bot** (off by default) stops bots from filling your server. Cloudflare can only protect websites, not a game server, so this works inside the game:
  - **Join check:** new players type a code shown in chat (`/verify 4821`) within 2 minutes or are kicked; each player only does this once
  - **Block guests** (players without a BeamMP account)
  - **Max players from one internet connection** (your own network is never limited)
  - **Max new players per minute:** above it, new joins pause for 2 minutes and you get a security alert
- **Reserved places** (off by default; Config → Reserved places): 1 to 5 places on top of Max players for your in-game admins, your dashboard team, friends you list and, with the Discord bot, a Discord role. Used only when the server is full; nobody is kicked, and the checks above still come first. See [Keep places free for your people](#reserved-places).
- **AFK kick** (off by default; Config → AFK kick): players with no car movement and no chat for 10 minutes (3 to 60) leave the server, with a warning in the chat 1 minute before. Only while the server is full, unless you choose Always. Admins, people with a reserved place and players in a game or delivery job are never dropped. Not a ban. See [AFK kick](#afk-kick).
- **High-ping kick** (off by default; Config → High-ping kick): players whose ping stays over a limit (300 ms by default, 150 to 700) while their car drives get warnings in the chat, then leave the server. Players whose car stands still, or who have no car, are never judged. Not a ban. The Players page shows each online player's ping. See [High-ping kick](#high-ping-kick).
- **Server rules** (off by default; Config → Server rules): up to 8 rules shown to new players, who agree with `/accept`; `/rules` shows them again. Optionally no car until they agree. Nobody is kicked for not agreeing.
- **Ban appeals** (off by default; Players → Ban appeals): bans with more than a day left get a code. Players appeal with `/appeal` in your Discord (needs the bot) or give you the code another way; moderators unban, shorten or refuse. See [Server rules and ban appeals](#server-rules-and-ban-appeals).

### Vehicle rules (Config page)

Also runs in the EasyServerStats plugin: no restart, nothing for players to download. Off until you turn it on or pick a preset (*Anything goes*, *No chaos*, *Racing*, *Roleplay*).

- **Block props** (cones, barrels, ramps …), **big physics props** (crushers, spinners, shipping containers, bridges - the usual cause of server-wide lag) and **trailers**, or **any car by name**. **Only these cars** turns it around for one-make racing.
- **Fewer props and trailers, not none** (each off by default): **Props per player** (0 to 20) and **Trailers per player** (0 to 10), where 0 means no limit; 1 trailer also stops double trailers, because the dolly counts as a trailer. **Block long trailers** refuses semi-trailers (dry vans, tankers, flatbeds, dump trailers and the dolly); small trailers and caravans stay allowed. The limits only refuse new ones and never remove what is already out; changing a car into a prop or trailer over the limit is refused, and BeamMP then removes that vehicle (the player is told). The server can't see which car a trailer is hooked to: it counts what each player spawned. Mod props and trailers count only if the mod says what they are. Not tried in a real game yet.
- **Heavy mod cars are found automatically:** EasyServer counts the nodes and beams of every car in your mods and marks very complex ones. Prop and trailer mods are recognised too, and new mods are covered as soon as you add them.
- **Seconds between spawns** and **max spawns per minute** stop spawn spam.
- A blocked spawn is refused before anyone sees the car, and the player gets a chat message saying why. Admins can be exempt.
- The page lists what players actually spawned in the last 7 days, with a **Block** button, and what was refused.

### Server plugins (Mods page)

- **Community plugins** (CareerMP, freeRoamMP, BeamJoy Sandbox, Environment Sync, CobaltEssentials): **Install…** downloads the plugin from its author's GitHub page and shows exactly what goes where - server folders and the mods players will download - before anything is installed. Client mods get the virus check.
- **Update, turn off / on, remove** in one click; **Script errors** from the server log are shown next to the plugin that caused them. Plugins you copied into `Resources/Server` by hand are listed too.
- **From a .zip file:** possible after ticking that you trust the author.
- Only the owner can install plugins: a plugin can do anything the server can. Restart the server after a change.
- **Mod pack code** (Mods → Your mod packs → Share code…): a short `ES1-…` code with your BeamNG repository mods - paste it into another EasyServer to get the same mods. Codes made on the website's Mod packs page go in the same box.

### Events (Config page)

- **Planned events:** once, every day or every week, with a map and mods. An event can do up to 6 **steps** by itself after it starts, in order: a chat message, a race, a demolition derby, infection or hide and seek. You choose what happens when nobody is online (run it anyway, or skip this time) and when the server is off (leave it off, or start it). The card shows the next three dates and this computer's time zone.
- **Sign-up** (off by default, needs the Discord webhook): a player can sign up for 5 events at once, and an event has 50 places (you can set 2 to 200). Times are shown as "in 2h 10m", because players live in different time zones. Moderators see the names and can remove a player; viewers see only the count. If the server is off at the start, the post says so and pings nobody. When you skip, pause or delete an event people signed up for, one post tells them.
- **Discord's Events list** (off by default, needs the Discord bot with **Create Events**): the bot adds the next start of every planned event, moves it when you change the time, marks it live at the start and ended when it's over. Events you make by hand in Discord are left alone. **Also ping people who clicked Interested in Discord** gives them the start ping too, even without a linked BeamMP name.

### Tournaments, credits, challenges and player pages (Games page)

- **Championship types:** a **league** runs until you end it and everyone can score. A **tournament** has a sign-up (`/champ join`) and 2 to 20 rounds, and ends by itself. You pick which games give points (races, demolition derby, king of the hill), whether only games started by an admin count, and how many players a round needs. Tied players get the points of the lower place. The winner gets the **Trophy winner** badge.
- **Fairer races:** `/race leave` counts as "didn't finish". A driver who is more than 150 m from the start line at GO, drives a lap in under 3 seconds, or whose game clock runs much slower than real time gets no points and no credits for that race.
- **Credits and garage** (off by default): credits for driving (1 a minute), finishing and winning races, cops and robbers, party games and badges, with a daily limit for driving (240) and for games (500). You set every amount. Optional **daily reward** (off by default): credits once a day after 5 minutes of driving, more for each day in a row; `/streak` shows a player's streak. Drift scores, speed traps and solo laps never pay (the one exception: the track of the week's weekly prizes). A player who spawns a car they haven't unlocked gets a private message with the price. Positions come from each player's game, so a modified game can still earn up to the daily limits.
- **Daily and weekly challenges** (off by default; Games → Daily and weekly challenges): the server picks a few goals each day and each week, such as driving a distance or winning races. Players see them with `/challenges`, `/daily` and `/weekly`. When credits are on, each challenge pays credits on top of the daily limits; with credits off they still count and give badges (**Go-getter** for 10 challenges, **Never idle** for 50). The card shows who finished what, the last 7 days and the top players. Guests take no part.
- **Titles and name colours** (off by default; Games → Credits and garage → **Sell titles and name colours**, needs credits): players spend credits on a chat title, like `[Drifter] Bob: hi`, and a colour for their name. You make the title list and set the prices. Players use `/shop titles`, `/shop colours`, `/buy title Drifter`, `/buy colour orange`, `/title` and `/colour`. A title that looks like a staff tag (admin, mod, owner, also written as Adm1n) can't be sold or shown, and a title with a word from your chat filter is hidden. The title and colour also show on the player's public page; Discord keeps the plain name.
- **Lap times per car class** (off by default; Games → Car classes): every track gets a board for each car class next to the board for all cars. Players use `/laps <track> <class>` and `/class`. With classes on, a lap only counts when it is driven in the same car from start to finish. A new class record is told to everyone. Profiles and public player pages list best lap times by class. Guests' times only go on the board for all cars.
- **Delivery jobs** (off by default; Games → Delivery jobs): admins mark delivery places with `/job place <name>` (none are built in; at least 2 per map). Players take a job with `/job take`, drive the cargo there in the same car within the time limit, and get credits for the straight-line distance (25 a km, at least 10, at most 200 by default), counted toward the daily limit for games. Two challenges and the **Courier** badge go with it. Positions come from each player's game, so a modified game can fake a delivery up to the limits. See [Delivery jobs](#delivery-jobs).
- **Track of the week** (off by default; Games → Track of the week, needs lap times): every Monday one of your race tracks is picked, and the best laps by Sunday night win 250, 100 and 50 credits (you set them) outside the daily limits, plus the **Weekly winner** and **Track master** badges. A board pays only with at least 3 drivers. Players use `/totw`. The public leaderboard shows it, naming only players with a public page. See [Track of the week](#track-of-the-week).
- **Bounties** (off by default; Games → Bounties, needs credits and cops and robbers): players put credits on another player's head with `/bounty name credits`; the cop who busts that player gets them. A 10% fee leaves the game; an uncollected bounty comes back after 72 hours. Bounties only move credits, with daily limits per pair of players and per collector (500 by default). See [Bounties](#bounties).
- **Roleplay mode** (off by default; Games → Roleplay): players from your police list (or a Discord role) go on duty with `/duty`, pull drivers over with `/pullover`, give tickets and arrest wanted drivers; the server fines speeding in the speed zones you make (20 credits and up, at most 100), counts resets an hour (3 free, then 25 credits each) and keeps a wanted level from 1 to 3. Fines come out of credits and leave the game (at most 300 a player an hour; warnings when credits are off), and an admin can give a fine back. The **Cruise and roleplay** style turns it on. Not tried in a real game by the makers. See [Roleplay mode](#roleplay).
- **Roleplay: experimental parts** (each off by default, never tried in a real game): ramming fines, blocking the reset keys, **AI traffic** (from one shared traffic game or from each player's own game; every player's PC still runs each AI car it sees, so keep it to a few: 6 by default, 12 at most), the **background traffic game** (Windows only: a second BeamNG.drive on your PC from your own Steam copy, with a second BeamMP account; it takes one player place) and **AI police** (only when each player's own game drives the AI cars). See [the experimental parts](#roleplay-experimental).
- **Public player pages** (off by default): one page per player, only after they type `/profile on`. The optional **public leaderboard page** lists only players who have a page. Pages are shown in the visitor's language. Like the status page, they open from outside your home network only when access from the internet is on.

### Privacy

- **IP addresses are blurred** in the dashboard until you click them, so screenshots and screen-sharing don't leak your address.
- **Address change warning:** if the server's home address or your public IP changes, you get a notification with the new address and how to stop it happening.
- Player statistics, the activity log and diagnostic reports stay on your computer.
- **Mod pack and map lists:** once a day the dashboard downloads the newest ready-made pack lists and the list of built-in maps, two public files, from the EasyServer website (GitHub Pages). GitHub sees your IP address and the EasyServer version, as for update checks; nothing about your server or players is sent. Turn it off in **Settings → Notify me about → Get new mod pack and map lists**. On a Windows PC with BeamNG.drive from Steam, the dashboard also reads the game's own map files (read-only, nothing is sent anywhere) to find new maps.
- **Event sign-up:** the start post in Discord never puts a BeamMP name next to a Discord mention, so the channel can't tell which Discord account belongs to which player. The link from `/event link` is kept on your computer; `/unlink` in Discord undoes it. Who clicked **Interested** in Discord is only kept in memory, never on disk. Viewers see only how many signed up.
- **Public player pages** never show addresses, Discord names, bans, reports, notes or chat, only what's listed under [Let players get a public page](#let-players-get-a-public-page).
- **Discord role rewards:** the dashboard keeps a list of which role it gave to which Discord account (account numbers and BeamMP names) on this computer only. Discord's audit log shows each change as "BeamMP EasyServer role reward: ...".
- **Weekly report:** only numbers unless you tick **Show player names**, and it never names who was reported or banned. It goes only to your own alert channels; a Discord channel your players read would show it to them too.
- **Ban appeals:** the appeal texts stay on this computer and are never exported. The alert about a new appeal doesn't contain the text.
- **Alert links:** while Hide my IP or the tunnel is on, the dashboard links in alerts use your home network address (so they open only at home), and the player-page links players get don't hold your home IP.

---

## 🛡️ Mod virus check

Every mod is checked **before** players can download it, whichever way you add it (web page, folder, drag & drop or command). Mods that fail are refused, or moved to `Resources/Quarantine` with a note explaining why.

| Check | Windows | Linux | What it catches |
|---|---|---|---|
| **Built-in checks** (always on, offline) | ✅ | ✅ | Hidden programs (`.exe`, `.dll`, `.bat`, `.ps1`...), files that are secretly programs (e.g. a "texture" that is really an `.exe`), disguised names like `photo.jpg.scr`, password-protected files, "zip bombs", and files trying to escape the mods folder |
| **Lua script check** | ✅ | ✅ | Warns about mod scripts that can run commands, load native code, open network connections or hide encoded code |
| **Antivirus** | Microsoft Defender (built into Windows) | ClamAV, if installed (`sudo apt install clamav`) | Known viruses |
| **VirusTotal** (optional, free key) | ✅ | ✅ | Checks the mod against 70+ antivirus engines. Known files are checked instantly by fingerprint; new files up to 200 MB are uploaded for a scan |

**Results:** ✅ safe → added · ⚠️ unusual but not dangerous (shown with the reason; for example a script that can run commands, which some legit mods do) · ⛔ blocked.

To turn on VirusTotal, make a free account at [virustotal.com](https://www.virustotal.com/gui/join-us), click your name → **API key**, then paste it into **Settings → Mod virus check** in the dashboard and press **Save**. Or give it to the installer (Windows: the *VirusTotal key* field under **More options**) or use the command (Linux: `sudo beammp virustotal`). The free key allows 4 checks per minute and 500 per day, which is plenty for mods.

> No checker is perfect. These checks stop the common tricks and known malware, but still only use mods from places you trust.

## 🔐 Your keys are encrypted

Your **BeamMP AuthKey**, your **VirusTotal key**, your **Discord bot token**, your **DuckDNS token** and your **ntfy topics** are never stored in plain text, and never in `ServerConfig.toml`.

Your **dashboard password** is not kept at all: only a salted hash of it (PBKDF2), in the same key store (a password from the installer or a reset-login tool is changed into a hash about 10 minutes after the dashboard starts). So nobody, EasyServer included, can show the password again. Forgot it? Set a new one with the reset-login tool (Linux `sudo beammp reset-login`, Mac `limactl shell easyserver -- sudo beammp reset-login`, Windows `Reset-Dashboard-Login.bat`, Docker `EASY_RESET_LOGIN=1`). If you ever go back to EasyServer 1.23 or older by hand, password logins there say "Wrong password": a remembered device still gets in, or use the reset-login tool.

- **Windows:** encrypted with Windows' own DPAPI, tied to your Windows account. The file is useless on any other PC or account, but programs running under your Windows account can unlock it.
- **Linux:** AES-256 encrypted (`/var/lib/beammp-easyserver/secrets.enc`). The unlock key is a separate root-only file in `/etc/beammp-easyserver`.
- When the server starts, the key is decrypted **in memory only**. On Linux the server gets its config from RAM (`/run`). On Windows it gets a temporary copy in your private AppData folder, and the key is wiped from that copy a few seconds after start-up (if the window is closed during those seconds, at the next start).
- The server and the mod page run as a separate, unprivileged `beammp` user on Linux, which can't read the keys.
- The **playit.gg secret key** (Join without port forwarding) is never exported, backed up or shown again. Windows: encrypted with DPAPI like the other keys; while the tunnel runs, playit.gg's program reads a copy in the dashboard's data folder, which is deleted when it stops. Linux and Mac: a root-only file in `/etc/beammp-easyserver/tunnel`, which only the locked-down tunnel account gets when it starts.
- Except in the Docker version: see [Docker and Pterodactyl](#docker-and-pterodactyl).

So you can share or back up your server folder and `ServerConfig.toml` without leaking your keys. Change them in the dashboard: **Config → AuthKey**, **Settings → Mod virus check** and **Settings → Discord bot**. Or use `sudo beammp key` / `sudo beammp virustotal` (Linux), or run the installer again (Windows).

## 🗺️ Roadmap

Ideas for future versions (not built yet):

- **Plugin ecosystem**: let developers add their own pages and tools to the dashboard
- Mod download statistics

Suggestions are welcome; open an issue.

## How it's built (security)

- Linux: the game server runs as `beammp` and the dashboard as `beammp-dash`. Each can only touch its own files. The few admin jobs (start/stop, updates, saving encrypted keys, firewall) go through a tiny root helper that only accepts a fixed list of actions.
- Keys are encrypted at rest (AES-256 on Linux, DPAPI on Windows) and only decrypted in memory. Dashboard passwords (the owner's and every team account's) are kept only as a salted PBKDF2 hash. A password set by the installer or a reset-login tool is turned into a hash about 10 minutes after the dashboard starts.
- The dashboard uses only Python's standard library: no third-party packages to keep updated.
- Root (and the installer) never opens files inside the server folder by name: they are read and written as the `beammp` user, so a hacked game server or a bad Lua plugin can't use links to reach system files.
- Dashboard login: 5 wrong passwords lock an address for 15 minutes (IPv6 counts per /64), plus a limit for the whole network, for the internet and for the server computer itself (all its local addresses together). Logins are checked one at a time and every answer takes the same short time. With two-step login on, a failed login never tells whether the password part was right, and a used code can't be used again. Other websites can't send logins to your dashboard.
- Remembered devices ("Stay logged in"): only a SHA-256 fingerprint of each device token is stored, in a signed file; a token stops working 30 days after its last use (90 days at most), on logout, on a password change (also with the reset-login tools), when two-step login is turned on or off and when its account is deleted. Extra accounts' devices only work from the home network, unless the account may log in **From the internet** and has its own two-step login.
- The dashboard only answers when it is opened by its IP address or a local name (`mypc`, `mypc.local`, `*.lan`, `*.home.arpa` ...), which blocks "DNS rebinding" tricks from other websites. Names that anyone can buy on the internet don't count as local, so a name like `mypc.fritz.box` doesn't work: use the address or the plain name. The first password can only be set from the server computer itself via `http://localhost:30815`.
- Imports are checked like normal uploads: zip bombs are skipped, settings are validated, and an import takes only what an export holds. Your AuthKey and resource folder always stay yours, and alert and email settings come from the file only when you tick that box. An uploaded import file is deleted when the import ends. Changing the mail server in Settings also needs the password typed again.
- Only the owner sees or changes an AuthKey on the Config page, and keys that the server or a plugin writes into its log are hidden in the log viewer and the diagnostic report.
- Windows: the install folder is locked down so only you, administrators and SYSTEM can change it (folders in `C:\` can otherwise be changed by every user of the PC).
- **Security alerts (on by default):** password guessing, websites probing the dashboard ("DNS rebinding"), mods that fail the virus check, tampered server files (planted links), zip bombs in imports and connection floods raise an alert. It goes to every channel you set up (dashboard banner, Discord, email - even if their normal switch is off, plus pop-ups on devices where you allowed them) and repeats every 15 minutes until you click **Got it - stop alerts** (or the link / pop-up in the message). Both can be turned off under **Settings → Security alerts**.
- On your home network the dashboard uses plain HTTP unless you turn on HTTPS in Settings - turn it on if other people share your Wi-Fi.

**Worried about DDoS / your home IP?** Turn on **Settings → Hide my IP** and see [PROTECT-YOUR-IP.md](PROTECT-YOUR-IP.md).

<a id="feedback"></a>**Feedback, bugs and ideas:** in the dashboard, **Health → Send feedback** (also in the quick search, and **Report a problem** on every error box). Write what happened or what you miss; for a problem it can add a short report, which you see and can change first. Keys, passwords, addresses, player names and your computer's user name are taken out of it, but read it anyway. **Open on GitHub** then opens GitHub's form for a new issue in your own browser, with the text filled in. The text travels in the address of that page, so GitHub gets it at that moment. It becomes a public issue only when you press send on GitHub. **Copy text** copies it all for a forum or Discord. The dashboard itself sends nothing.

**Found a security bug?** Please don't open a public issue - report it privately with the **Report a vulnerability** button on the [Security tab](https://github.com/Csabika-dev/beammp-easyserver/security) or email **beammp.easyserver.security@gmail.com**. See [SECURITY.md](SECURITY.md).

## 🙏 Credits

EasyServer is glue around other people's great work. Thank you to:

- **[BeamMP](https://beammp.com)** - the BeamMP team made multiplayer for BeamNG.drive and the server EasyServer installs ([BeamMP-Server](https://github.com/BeamMP/BeamMP-Server), AGPL-3.0). EasyServer downloads it from their GitHub; it isn't changed or shipped here.
- **[BeamNG GmbH](https://www.beamng.com)** for BeamNG.drive, and every **mod author** on the [BeamNG repository](https://www.beamng.com/resources/). The mod browser only links to and downloads from their pages - mods stay theirs.
- **Server plugin authors** in the plugin list ([docs/plugins.json](docs/plugins.json)), shown with their name, page and licence in the dashboard. EasyServer downloads each plugin from its author's own GitHub page and doesn't ship any of them:
  - **StanleyDudek** - [CareerMP](https://github.com/StanleyDudek/CareerMP), [freeRoamMP](https://github.com/StanleyDudek/freeRoamMP), and the maintained [CobaltEssentials](https://github.com/StanleyDudek/CobaltEssentials) by **Preston Elam (CobaltTetra)**
  - **Samaël (my-name-is-samael)** and **CaptainNugget** - [BeamJoy](https://github.com/my-name-is-samael/BeamJoy) / [BeamJoy Revived](https://github.com/foodcache3/BeamJoy-Revived)
  - **Evan Mulawski** - [BeamMP Environment Sync](https://github.com/EvanMulawski/BeamMP-EnvSync)
- **[Lima](https://github.com/lima-vm/lima)** (Apache-2.0) runs the Linux server on a Mac.
- **[Python](https://www.python.org)** (PSF licence) - the dashboard is plain Python; Windows gets the official signed Python from python.org.
- **[VirusTotal](https://www.virustotal.com)** (optional mod check), **[ntfy](https://ntfy.sh)** (phone notifications), **[DuckDNS](https://www.duckdns.org)** (optional address), **[GoatCounter](https://www.goatcounter.com)** (privacy-friendly visit counter on the website).

Want your plugin in the list? Open a pull request that adds it to `docs/plugins.json` (name, author, GitHub repo, a one-line description and any notes) and, with the same text, to `PLUGIN_CATALOG` in `dashboard/dashboard.py` (a test checks that both are the same).

## ❤️ Support the project

BeamMP EasyServer is free. If it saved you some time, you can buy me a coffee using the **Sponsor** button at the top of this page. A star costs nothing and helps other people find the project. Thank you!

## License

Copyright (C) 2026 BeamMP EasyServer contributors.

BeamMP EasyServer is free software under the **GNU General Public License v3.0** ([LICENSE](LICENSE)): you can use, change and share it, and anyone who shares a changed copy, for free or paid, has to publish their source code under the same license. Versions up to 1.16.1 were released under the MIT license.

The BeamMP server itself is licensed separately by the BeamMP team.
