# Protecting your IP (and avoiding DDoS)

When you host a BeamMP server from home, players connect **straight to your home IP address**. This guide explains the risk and the easiest ways to protect yourself. None of this is required to play - it matters most for public servers.

## The risk, in plain terms

- Anyone who connects to your server can see your home IP with basic tools.
- With an IP, someone can pay a few dollars on a "booter" / "stresser" site to flood it - no skill needed.
- A home connection can't absorb a flood, so **your whole house's internet drops**, not just the game.

This is the main reason some people still pay for hosting: data-centre hosts sit behind DDoS protection that a home connection doesn't have.

The good news: you usually don't need to stop a flood - you just need to **not expose your home IP in the first place.** A relay (tunnel) does that by putting someone else's server in front of yours.

## The trade-off

| | Direct (default) | Through a relay |
|---|---|---|
| Chance of a DDoS hitting your home | Higher - your home IP is visible | **Much lower** - only the relay's address is visible |
| Lag | Lowest | **Higher** - usually +10-40 ms with a relay in your country, more if it's far away |
| Setup | Port forward on your router | A relay (see below), no router port forward |

## Built into EasyServer: Settings → Hide my IP

Both features are **off by default**. Turn them on in the dashboard under **Settings → Hide my IP**.

The Docker version (also on hosting panels like Pterodactyl) doesn't have this card or the built-in playit.gg tunnel. With Docker you can run playit.gg's own container next to EasyServer - see [README → Docker: Join without port forwarding](README.md#docker-join-without-port-forwarding).

**Hide my IP** - once you have a relay (options below), enter its address and port. Then:

- the dashboard, Discord join alerts and the network check give players the **relay address**, never your home IP
- **Test the relay** checks that the relay really reaches your server and shows roughly how long the detour takes
- the **Health** page warns you if your home address can still be reached directly (router port forward still on) or shows up in the public server list
- the player-page links players get don't hold your home IP, and the dashboard links in your alerts use your home network address, so they open only at home (the same while Join without port forwarding is on)

When you turn it on:

1. **Remove the port forward** for the game port (30814) from your router - otherwise attackers can still reach your home directly.
2. **Make the server private** (Config → Options → Private server) and give players the relay address. The BeamMP server list shows the address the server reports from, which with most relays is still your home IP. (If *all* of this computer's traffic goes through the relay - a full VPN or WireGuard tunnel - the list shows the relay's address instead; the network check tells you which.)
3. **If your home IP was already shared, restart your router.** Most providers give you a new address after a restart.
4. If **Settings → Access from the internet** is on, the dashboard is still reachable at your home address - turn it off if you don't need it.

**Flood protection** (Linux only) - limits how fast one address can connect to your game server (about 20 new connections a minute) and how many packets it can send (about 1000 a second). Normal players never get near that; one computer flooding your server gets cut off, and the dashboard raises a security alert. Your home network and a relay app running on the same computer are never limited. It **can't stop a big DDoS** - that fills your internet line before it ever reaches your computer - so it's an extra layer, not a replacement for hiding your IP.

## Who runs the relay?

**Not EasyServer.** The project doesn't run any relay, and your game traffic never goes through the project or its author. The "Hide my IP" setting only stores the address of a relay *you* choose and tests that it works.

EasyServer doesn't run any tunnel or relay, and your game traffic never goes through the EasyServer project. If you turn on Join without port forwarding, the game traffic goes through playit.gg, a separate company: they see your players' IP addresses and when they connect, and could read what is sent. Your playit.gg password is only ever typed on playit.gg. The agent's secret key is stored encrypted on your computer and is never exported or backed up.

The relay is run by whoever you pick below:

- **playit.gg** - a third-party service. Their network carries your game traffic.
- **A VPN provider** with port forwarding - their VPN server is the relay.
- **A VPS you rent** - you run the relay yourself (WireGuard), so it's yours.

Keep in mind:

- **You pay the provider**, not EasyServer.
- **The provider can see your game traffic** - who connects to your server and when (not your passwords or keys, and not your dashboard unless you send it through the relay too). Pick a provider you trust.
- **If the relay goes down, players can't join** until it's back or you turn "Hide my IP" off and use your home address again.

## Getting a relay

### Option 1 - playit.gg (easiest): built into the dashboard

[playit.gg](https://playit.gg) is built for game servers and gives players a public address that hides your real IP. It also works when your router can't forward ports at all (CGNAT).

- BeamMP needs **both TCP and UDP** on port 30814, and playit.gg only offers that with **playit Premium, a paid plan** - see their website for the price. You pay playit.gg, not EasyServer.
- **Easiest:** **Health → Join without port forwarding** (off by default; only the owner can switch it on). You don't need a relay in Hide my IP then. The dashboard downloads one fixed, checked version of playit.gg's program, runs it while a server runs, and gives friends the tunnel address in invites, the status page and Discord. You make the account and the tunnel on playit.gg's website and paste the agent's secret key and the address into the card. Step by step and what we can't promise: [README → Join without port forwarding](README.md#join-without-port-forwarding).
- Make the tunnel to the **game port** (local port 30814) only - never to the dashboard's port (30815).
- Already run playit.gg's own app? That works too: put the address and port it gives you into **Settings → Hide my IP**. Tunnel the game port only: EasyServer can't see an app it didn't install, so it can't stop a tunnel to the dashboard's port there.
- See playit's own BeamNG/BeamMP guide: https://playit.gg/support/playit-beamng-beammp-server/

### Option 2 - a VPN with port forwarding

A normal VPN only hides your *outgoing* traffic. To host a server, players have to connect *in*, so the VPN must offer **port forwarding** - and many big VPNs (NordVPN, Surfshark, ...) don't. Some that do: Proton VPN, Private Internet Access (PIA), PureVPN. Mullvad removed it in 2023.

Things to know:

- The VPN usually picks the port for you, and it can **change when the VPN reconnects** - update it under Settings → Hide my IP (and tell your players) when it does.
- The VPN's address shows up in the server list, because all your traffic goes through it.
- Everything you do on that computer gets the extra lag, not just the game server.

### Option 3 - your own VPS with WireGuard (most control)

Rent a small VPS (about €3-5/month) close to you and your players, run **WireGuard** on it, and forward port 30814 (TCP and UDP) from the VPS through the tunnel to your PC. Attacks then hit the VPS - which has DDoS protection - instead of your house.

- The address never changes, and it's often cheaper than full game-server hosting.
- The VPS only relays traffic - the game still runs on your PC.
- It's the most work to set up; follow a "WireGuard port forwarding" guide for your VPS provider. Then enter the VPS's IP in **Settings → Hide my IP**.

## Only a few friends? A free mesh VPN also works

If you only play with a fixed group of friends, a **mesh VPN** (Tailscale, ZeroTier and the like) is another way to play without port forwarding, and the free plans are enough for a few people.

- Every friend installs the VPN app and joins your VPN network. Then they connect to your server's VPN address (BeamMP → Direct connect) instead of your home address.
- No router port forward, no relay, nothing to pay for a small group (check the provider's current free plan and terms).
- Your home IP isn't shown to players; the VPN company sees who is in your network.
- It never works from the public BeamMP server list, and anyone new has to install the app first. For a public server, use a relay or the tunnel above.

EasyServer doesn't set this up for you; follow the VPN's own guide.

## Other things that help

- **Restart your router after an attack.** Most home connections get a new IP address when the router restarts, so the attacker loses track of you. Only share the new address through a relay.
- **Keep the server private / invite-only** (`Private = true`, or the allow-list in the dashboard) if you only play with friends, and **never paste your IP** in public Discord servers, forums or screenshots.
- **OpenWrt (or another good router firmware)** lets you rate-limit connections, block port scans and keep your home's internet usable under load (SQM). It's a nice extra layer, but it **can't stop a real DDoS** either - the flood fills your line before it reaches the router - and it doesn't hide your IP.
- Turn on EasyServer's **security alerts** so you're warned about floods and password guessing.

---

*Not affiliated with the BeamMP team. Relay and VPN services mentioned here are third-party; check their terms and pricing yourself.*
