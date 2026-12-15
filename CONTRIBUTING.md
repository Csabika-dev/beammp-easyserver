# Contributing to BeamMP EasyServer

Thanks for helping! Bug reports, ideas and code are all welcome.

## Reporting a bug

The easiest way: dashboard → **Health** → **Send feedback**. It opens a filled-in bug report in your browser, with a short report you see and can change first.

Or [open a bug report](https://github.com/Csabika-dev/beammp-easyserver/issues/new/choose) yourself and, if you can, attach a **diagnostic report**: dashboard → **Health** → **Download diagnostic report**. It contains the health checks, settings and recent log lines. Keys, tokens, passwords and public IPv4 addresses are taken out of it. Home network addresses, IPv6 addresses, player names and your server's name stay in it, so read it before posting.

**Security problems** go to private reporting instead - see [SECURITY.md](SECURITY.md).

## How the project is put together

| Folder | What's in it |
|---|---|
| `dashboard/dashboard.py` | The web dashboard: one Python file, standard library only (no packages to install) |
| `dashboard/ui/` | The dashboard's page (React). Change the files in `dashboard/ui/src/`. `dashboard/webui.html` is built from them, so don't edit it by hand - see [dashboard/ui/README.md](dashboard/ui/README.md) |
| `dashboard/EasyServerStats/main.lua` | The plugin that runs inside the BeamMP server (Lua 5.3): stats, moderation, chat commands |
| `dashboard/modscan.py` | The mod virus check |
| `dashboard/lang/` | The dashboard's translations, one file per language - see [dashboard/lang/README.md](dashboard/lang/README.md) |
| `linux/` | Linux installer and `control.py`, the small root helper the dashboard asks for admin jobs |
| `mac/` | The Mac installer (it runs the Linux server in a small VM) |
| `docker/` | The Docker image, the compose files and the Pterodactyl egg |
| `windows/` | Windows installer and scripts (PowerShell; the `.ps1` files use Windows line endings) |
| `wake/` | The optional wake helper for an always-on device at home |
| `android/` | The Android app |
| `tests/` | Automated tests |
| `site/` | The website's source (React) - see [site/README.md](site/README.md) |
| `tools/` | Helper scripts: `i18n.py` and `game_i18n.py` for translations, `make_manifest.py` for releases |
| `login-service/` | The small Discord sign-in service - see [login-service/README.md](login-service/README.md) |
| `docs/` | The built website (GitHub Pages) with its live demo. A workflow makes the pages from `site/` and `dashboard/ui/`, so don't edit them by hand. `docs/plugins.json`, the list of server plugins, is edited by hand |

## Running the tests

You need Python 3.10 or newer and, for the plugin tests, Lua 5.3 (`sudo apt install lua5.3`). Nothing else - no install, no admin rights, no BeamMP server:

```bash
python -m unittest discover -s tests -v
```

The tests start the real dashboard in a temporary folder with a fake root helper, then attack it: every page without logging in, CSRF, wrong passwords, moderator and viewer accounts, hostile file names, internal webhook addresses, script injection on the status page, leaked keys. They also run the game plugin against a fake BeamMP server and check that the root helper refuses bad requests.

They run automatically on GitHub for every push and pull request (Linux and Windows). GitHub also runs three small tests that need Node.js 22 or newer. Run them yourself if you change `login-service/`, `site/` or the website demo: `node tests/login_service.test.mjs`, `node tests/modpacks_code.test.mjs` and `node tests/demo_mock.test.mjs`. A red ✗ next to a commit means a test failed - click it to see which one.

## Making changes

- **Keep it simple for the people using it.** Dashboard text is plain English without jargon; every new setting explains what it does in one line.
- **Safe by default.** New features that open something up start switched off. Anything that can change the network asks first.
- **Standard library only** for the dashboard and helpers, so nobody has to install or update packages.
- **Add a test** for anything that handles files, user input, logins or talks to other services. If you fix a security problem, add a test that would have caught it.
- Update `CHANGELOG.md` and, for new features, the guides in `README.md`.
