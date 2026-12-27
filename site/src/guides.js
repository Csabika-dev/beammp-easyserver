// The fix guides: one page per problem people search for. English only (see pages.jsx: enOnly).
// Not part of site.js: build.mjs puts each page's own text into that page. Same markup as lang/en.js.
// sources: pages the facts come from, shown at the end of the guide.
const DOCS = "https://docs.beammp.com/";
const SETUP = ["BeamMP docs: create a server", DOCS + "server/create-a-server/"];
const FAQ = ["BeamMP docs: server FAQ", DOCS + "FAQ/server-faq/"];
const FORWARD = ["BeamMP docs: port forwarding", DOCS + "server/port-forwarding/"];

export const GUIDES = [
  {
    id: "friends-cant-join", file: "beammp-friends-cant-join.html",
    title: "BeamMP \"Connection failed\": friends can't join your server (10060, 10061, 10038)",
    short: "Friends get \"Connection failed\"",
    description: "Friends can't join your BeamMP server and see \"Connection failed\" or error 10060, 10061 or 10038? What the codes mean and how to fix the port, firewall and CGNAT, in order.",
    lead: "\"Connection failed\" with 10060, 10061 or 10038 almost always means your friend's game never reached your server. The cause is usually the port on your router, the firewall, or your internet provider.",
    video: null,
    sections: [
      ["check-first", "Find out where it stops", [
        "Try these in order. The first one that fails is where the problem is.",
        { ol: [
          "**On the server computer:** in BeamMP, use **Direct Connect** with `127.0.0.1` and port `30814`. If this fails, the server isn't running properly. Look for `[ERROR]` lines in its window.",
          "**On another computer in your home:** Direct Connect with the server computer's home address, for example `192.168.1.20`, and port `30814`. If this fails, it's the firewall.",
          "**From outside your home:** a friend uses your public address and port `30814`. If only this fails, it's the router or your provider."] }]],
      ["firewall", "Let the server through the firewall", [
        "Allow **BeamMP-Server.exe** in Windows Firewall for incoming and outgoing connections, both TCP and UDP. If your firewall asks for a port instead, use `30814`.",
        "Don't switch the firewall off to test. BeamMP's own FAQ says that usually doesn't help, and it leaves your PC open."]],
      ["port", "Forward the port", [
        { ol: [
          "Give the server computer a fixed address in your router (often called *DHCP reservation*).",
          "Forward port `30814`, **TCP and UDP**, to that address. Only one of the two is a common mistake.",
          "Keep the external and internal port the same.",
          "Start the server, then test. A port test only works while the server is running."] },
        "Did you do all that and it's still closed? See [port forwarding not working](beammp-port-forwarding.html)."]],
      ["other-causes", "Still failing?", [
        { ul: [
          "**CGNAT:** your provider shares one address between many homes, so nobody can reach you from outside. [Check for it](beammp-port-forwarding.html#cgnat), then see [what you can do](beammp-without-port-forwarding.html).",
          "**A VPN** on either computer: turn it off and try again.",
          "**The wrong address:** friends outside your home need your public address, not one that starts with `192.168.` or `10.`.",
          "**IPv6 only:** BeamMP servers use IPv4. Ask your provider for a public IPv4 address."] }]],
    ],
    easy: "Open **Health → Full check**. It tests the port from outside and tells you what is wrong: the AuthKey, the port, the firewall or CGNAT. On most routers it can open the port in one click. **Health → Someone can't join?** explains why one specific player was refused.",
    sources: [FAQ, SETUP, ["BeamMP forum: error code 10060 / 10061", "https://forum.beammp.com/t/error-code-10060-10061/632963"]],
  },
  {
    id: "not-in-list", file: "beammp-server-not-in-list.html",
    title: "BeamMP server not showing in the server list",
    short: "Your server isn't in the list",
    description: "Your BeamMP server runs but isn't in the server list? Check the AuthKey, Private = false, the port and the list filters. Step by step, with the exact settings.",
    lead: "Your server is only listed when it has a working AuthKey, isn't private, and can be reached from the internet. Check them in that order.",
    sections: [
      ["filters", "Is it really missing?", [
        "In BeamMP's server list, clear the search, turn all filters off and set the map to **Any**. Then search for your server's name. Give it a minute or two after starting."]],
      ["authkey", "Check the AuthKey", [
        { ol: [
          "Go to [keymaster.beammp.com](https://keymaster.beammp.com), log in with Discord, open **Keys** and make a key.",
          "Open `ServerConfig.toml` in Notepad and paste it between the quotes: `AuthKey = \"your-key\"`.",
          "Save, then restart the server."] },
        "One key works for one server at a time. If you run two servers, make two keys. Treat a key like a password and never show it in a screenshot."]],
      ["private", "Turn Private off", [
        "In the same file, set `Private = false`. With `true` the server works, but it's hidden from the list on purpose. Restart the server afterwards."]],
      ["port", "Check the port", [
        "Port `30814` must be open for TCP and UDP. If friends get \"Connection failed\" too, start with [friends can't join](beammp-friends-cant-join.html)."]],
      ["log", "Read the server's window", [
        "Start the server and look for lines with `[ERROR]` or `[WARN]`. *No AuthKey specified* means the key is missing or was saved in the wrong file. The right file is next to **BeamMP-Server.exe**."]],
    ],
    easy: "Press **Health → Check again**. It checks the AuthKey, the private setting, the port and the connection to BeamMP, and names the one that's wrong. The \"Most secure\" and \"Friends only\" presets hide the server on purpose.",
    sources: [SETUP, FAQ],
  },
  {
    id: "port-forwarding", file: "beammp-port-forwarding.html",
    title: "BeamMP port forwarding not working: how to open port 30814",
    short: "Port forwarding doesn't work",
    description: "Port 30814 still closed? How to forward the BeamMP port for TCP and UDP, test it the right way, and find out if your provider (CGNAT) makes it impossible.",
    lead: "BeamMP needs port 30814 forwarded for both TCP and UDP to the computer that runs the server. When it doesn't work, it's usually one of five things.",
    sections: [
      ["setup", "The right settings", [
        { ul: [
          "**External port:** `30814`", "**Internal port:** `30814`", "**Protocol:** TCP and UDP (make two rules if your router can't do both in one)",
          "**Internal address:** the server computer's home address, for example `192.168.1.20`"] },
        "Routers call this *Port Forwarding*, *Virtual Server* or *NAT*. It's often under Advanced. Changed `Port` in `ServerConfig.toml`? Use that number everywhere instead."]],
      ["why-not", "Why it still doesn't work", [
        { ol: [
          "**The server wasn't running** when you tested. A closed program looks like a closed port.",
          "**The computer's address changed.** Set a fixed one in the router (*DHCP reservation*).",
          "**Only TCP is forwarded.** Most port test websites check TCP only, so they can say \"open\" while UDP is still missing.",
          "**The firewall blocks it.** Allow **BeamMP-Server.exe** in Windows Firewall, incoming, TCP and UDP.",
          "**You have two routers,** for example your provider's box and your own. The port must be forwarded on both, or the first one set to bridge mode."] }]],
      ["cgnat", "Check for CGNAT", [
        { ol: [
          "In your router, find the **WAN** or **Internet** address.",
          "Open a \"what is my IP\" website on the same network.",
          "Are they the same? Then port forwarding can work. Are they different? Your provider probably shares one address between many homes, or you have two routers."] },
        "With CGNAT no router setting helps. Mobile internet (4G or 5G) has the same problem. See [hosting without port forwarding](beammp-without-port-forwarding.html)."]],
      ["safe", "Is it safe?", [
        "Forward only the game port. Never forward your whole computer (*DMZ*), and close the port when you stop hosting. Players who join can see your home address, like with any server you host yourself."]],
    ],
    easy: "**Health → Automatic port forwarding** opens the port on most routers in one click, and only the game port. **Full check** then tests it from outside and warns you about CGNAT.",
    sources: [FORWARD, FAQ, SETUP],
  },
  {
    id: "without-port-forwarding", file: "beammp-without-port-forwarding.html",
    title: "How to host a BeamMP server without port forwarding",
    short: "Host without port forwarding",
    description: "CGNAT, mobile internet or a locked router? The ways to host a BeamMP server without port forwarding, what each costs, and what doesn't work.",
    lead: "Yes, you can, but someone has to pass the traffic on for you, and that usually costs a little. First ask your provider for a public IPv4 address: it's the cheapest fix and some give it for free.",
    sections: [
      ["same-home", "Everyone in the same home?", [
        "Then you don't need port forwarding at all. Others use **Direct Connect** with the server computer's home address, for example `192.168.1.20`, and port `30814`. On the server computer itself, use `127.0.0.1`."]],
      ["provider", "1. Ask your provider", [
        "Ask for \"a public IPv4 address\" or \"to be taken off CGNAT\". Afterwards normal [port forwarding](beammp-port-forwarding.html) works, and there's no extra delay in the game."]],
      ["tunnel", "2. Use a tunnel", [
        "A tunnel gives you an address on another company's server and sends the players on to you. [playit.gg](https://playit.gg) has a guide for BeamMP. BeamMP needs both TCP and UDP, and playit says that needs **playit Premium**, their paid plan.",
        "Good to know: the traffic goes through their servers, and expect a bit more lag."]],
      ["rent", "3. Rent a server", [
        "A small rented server (VPS) or a BeamMP host has its own public address, so nothing at home has to be opened. It costs a monthly fee and runs when your PC is off. It also hides your home address."]],
      ["not", "What to skip", [
        "BeamMP doesn't support Hamachi, Radmin VPN and similar programs. Some people get them to work, but don't count on it."]],
    ],
    easy: "**Health → Join without port forwarding** sets up the playit.gg tunnel for you. EasyServer is free, but you need playit's paid plan. It's off until you turn it on. If your router allows it, **Automatic port forwarding** on the same page is free and faster.",
    sources: [["playit.gg: set up a BeamMP server", "https://playit.gg/support/playit-beamng-beammp-server/"], SETUP, FAQ],
  },
  {
    id: "done-or-start", file: "beammp-stuck-on-done-or-start.html",
    title: "BeamMP stuck on \"Done\" or \"Start\", or mods not downloading",
    short: "Stuck on \"Done\", \"Start\" or a mod",
    description: "BeamMP stuck on \"Done\" or \"Start\", or a mod download that stops halfway? What each message means, what players can fix, and what the server owner can fix.",
    lead: "\"Start\" means the mod download failed. \"Done\" means the download finished, but the game couldn't load the server. They need different fixes.",
    sections: [
      ["player", "If you're joining", [
        { ol: [
          "In the game's mod manager, turn off every mod except **multiplayerbeammp**.",
          "Check that your drive has enough free space for the server's mods.",
          "Clear old downloads: right-click the BeamMP launcher shortcut, choose **Open file location**, open **Resources** and delete the mods in it. They download again when you join.",
          "Try a server without mods. If that works, the problem is a mod on the other server."] }]],
      ["done", "Still stuck on \"Done\"", [
        "Mods in the game's own `content` folder can break loading. Check the game files with Steam (**Properties → Installed Files → Verify**). As a last step, rename your BeamNG user folder, for example to `0.xx_OLD`, so the game makes a fresh one. Rename it, don't delete it: your cars and settings are in there."]],
      ["start", "Still stuck on \"Start\"", [
        "Open **launcher.log** and look for the last mod named before the error. That's usually the broken one. Tell the server owner its name."]],
      ["owner", "If it's your server", [
        { ol: [
          "Mods belong in `Resources/Client` as **.zip** files. Don't unpack them.",
          "Take all mods out and join. Works? Put half back and try again, until you find the bad one.",
          "Mods made for an older version of the game often break after an update. Get the newest version from the official BeamNG repository.",
          "Keep the total small. Every player downloads everything from you, so your upload speed is the limit. At 10 Mbit/s, 1 GB takes one player about 13 minutes."] }]],
    ],
    easy: "The **Mods** page checks every mod for viruses, warns about mods that may be broken and shows the total download. **Light mode** sends players only the map you're playing. **Logs → Explain the whole log** names the broken mod in plain English.",
    sources: [["BeamMP forum: stuck on \"Done\" / \"Start\"", "https://forum.beammp.com/t/im-stuck-on-done-start-messages/1673007"], ["BeamMP forum: can't join servers with mods", "https://forum.beammp.com/t/cant-join-servers-with-mods/265654"], SETUP],
  },
  {
    id: "own-server", file: "beammp-cant-join-own-server.html",
    title: "Can't join your own BeamMP server, but friends can",
    short: "You can't join your own server",
    description: "Friends can join your BeamMP server but you get \"Connection failed\"? Use Direct Connect with 127.0.0.1 or your home address. Here's why and how.",
    lead: "Nothing is broken. Join with Direct Connect instead of the server list: 127.0.0.1 on the same computer, or the server's home address from another one.",
    sections: [
      ["fix", "The fix", [
        { ul: [
          "**You play on the server computer:** Direct Connect → `127.0.0.1`, port `30814`.",
          "**You play on another computer at home:** Direct Connect → the server's home address, port `30814`."] },
        "To find the home address on Windows, open the Command Prompt on the server computer, type `ipconfig` and look for **IPv4 Address**. On Linux, type `hostname -I`."]],
      ["why", "Why the list doesn't work for you", [
        "The list uses your public address. From inside your home, your router would have to send you out and straight back in. That's called *NAT loopback*, and many home routers can't do it. Friends outside don't have this problem."]],
      ["still", "It still doesn't work", [
        { ul: [
          "Check that the server is running and shows no `[ERROR]` lines.",
          "On another computer at home: allow the server in the firewall of the server computer, TCP and UDP.",
          "Both computers must be on the same network. A guest Wi-Fi is often separate."] },
        "Friends can't join either? Then see [friends can't join](beammp-friends-cant-join.html)."]],
    ],
    easy: "The dashboard shows if your server is really running, and **Health** checks the port and the firewall.",
    sources: [FAQ, SETUP],
  },
  {
    id: "lag", file: "beammp-server-lag.html",
    title: "BeamMP server lag, rubber-banding and crashes: what to change",
    short: "Lag, rubber-banding or crashes",
    description: "Cars jumping around on your BeamMP server, or a server that keeps crashing? Which settings to lower first, and how to find the mod that causes it.",
    lead: "The BeamMP server itself needs very little: about 50 MB of memory and no graphics card. Lag usually comes from upload speed, too many cars, or heavy mods.",
    sections: [
      ["who", "Who has the lag?", [
        { ul: [
          "**One player jumps around:** it's their connection. A cable instead of Wi-Fi often helps.",
          "**Everyone jumps around:** it's the server's upload, or its computer is busy.",
          "**Low frame rate, but cars move smoothly:** that's the player's own PC. Every PC has to calculate every car near it."] }]],
      ["lower", "Lower these first", [
        { ol: [
          "`MaxCars` in `ServerConfig.toml`: 1 or 2 per player.",
          "`MaxPlayers`: start with 6 to 8 on a home connection, then go up.",
          "Big mods: take out heavy cars and maps nobody uses.",
          "Uploads, streams and cloud backups on the same connection: pause them while you play."] },
        "BeamMP recommends 5 to 10 Mbit/s of upload for a server. Test yours at the server computer, with nobody online."]],
      ["same-pc", "Playing and hosting on one PC", [
        "The game takes most of the computer. If the server stutters when the action starts, move it to an old laptop or a Raspberry Pi 4 or 5. That's enough for a group of friends."]],
      ["crash", "When it crashes", [
        "Open **Server.log**, next to the server program, and read the last lines. Did you add a mod or a plugin just before it started? Take that out first. Then check that you run the newest BeamMP server: old ones often stop working after a game update."]],
    ],
    easy: "**Logs → Explain the whole log** says in plain English why it crashed, and the server restarts by itself. **Settings → Computer load** shows 24 hours of processor, memory and upload. The **Weak computer** preset lowers the right settings in one click.",
    sources: [FAQ, SETUP],
  },
];
