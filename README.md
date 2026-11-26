# Nabla Poker

A free, open-source Texas hold'em platform for playing with friends in the browser.
It is the successor of the first [NablaPoker](https://github.com/Andres-Briones/NablaPoker).
The tokens are nabla dollars, written ∇ after the differential operator of physics.

- **Live tables** – 2 to 9 players, no-limit hold'em with side pots, turn timers, sit-out,
  re-buys, chat, optional bots, all-in run-outs with live equities.
- **Made for phones** – the table lays itself out for portrait and landscape screens; it can be
  installed to the home screen.
- **Hand history** – every hand is stored in [Open Hand History](https://hh-specs.handhistory.org/)
  format and can be replayed step by step or downloaded.
- **Statistics** – VPIP, PFR, 3-bet, aggression, showdown numbers, winnings graph, results by
  position and a starting-hand chart, for you and (without their hole cards) your opponents.
- **Study library** – the 10,000 hands of the Pluribus experiment ship in `data/library`.

![Table](docs/screenshots/table-desktop.png)

More screenshots in [docs/screenshots](docs/screenshots).

Play money only. No rake, no ads, no trackers, no external requests.

## Install

Requires Python 3.10+.

```bash
git clone <this repository> open-poker && cd open-poker
./install.sh            # virtualenv, dependencies, optional systemd user service
./run-openpoker.sh      # http://127.0.0.1:5187
```

Or by hand: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/python run.py`.

The first start creates `instance/openpoker.db` and a few default tables.

## Deploy

The server listens on `127.0.0.1:5187`; put a reverse proxy with TLS in front of it.
`deploy/nginx.conf` is a complete example (websockets included) and `deploy/openpoker.service`
is the systemd unit `install.sh` installs.

Without a reverse proxy the server can terminate TLS itself:
`python run.py --host 0.0.0.0 --port 443 --ssl-certfile fullchain.pem --ssl-keyfile privkey.pem --http-redirect-port 80`.

Run **one** server process: the tables live in memory. Chips sitting on tables are mirrored to the
database after every hand and returned to their owners on shutdown or after a crash.

Settings are environment variables:

| Variable | Default | |
|---|---|---|
| `OPENPOKER_HOST` / `OPENPOKER_PORT` | `127.0.0.1` / `5187` | listen address |
| `OPENPOKER_SSL_CERTFILE` / `OPENPOKER_SSL_KEYFILE` | unset | serve HTTPS directly |
| `OPENPOKER_HTTP_REDIRECT_PORT` | `0` | plain-HTTP port redirecting to HTTPS |
| `OPENPOKER_DATA_DIR` | `./instance` | where the database lives |
| `OPENPOKER_OPEN_REGISTRATION` | `1` | `0` = accounts are created with the CLI only |
| `OPENPOKER_STARTING_CHIPS` | `10000` | bankroll of a new account |
| `OPENPOKER_REFILL_BELOW` | `2000` | players below this can claim a free refill |
| `OPENPOKER_REFILL_COOLDOWN` | `3600` | seconds between two refills |

## Administration

```bash
.venv/bin/python -m openpoker.cli create-user andres --admin
.venv/bin/python -m openpoker.cli set-password somebody
.venv/bin/python -m openpoker.cli import-nablapoker ../NablaPoker/instance/database.db
```

Administrators can delete any table. Importing a NablaPoker database copies the accounts and
hashes their passwords (NablaPoker stored them in plain text).

To add a study library, convert any collection of OHH hands:
`python tools/build_library.py hands.ohh data/library/MyHands.db`.

## Development

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

```
openpoker/engine/   pure game logic: cards, evaluation, one Hand = one hand of poker
openpoker/table.py  live table: seats, timers, bots, pacing of events for the clients
openpoker/hub.py    all tables, chips moving between bankrolls and tables, lobby
openpoker/history.py  hand storage, per-hand statistics, queries
openpoker/server.py HTTP API + websockets (Starlette)
web/                the client: plain ES modules and CSS, no build step
```

The client is served as static files, so editing `web/` only needs a browser refresh.

## License

GPL-3.0, see [LICENSE](LICENSE). The bundled Inter typeface is under the SIL Open Font License
(`web/fonts/Inter-LICENSE.txt`). Hand evaluation uses [phevaluator](https://github.com/HenryRLee/PokerHandEvaluator).
