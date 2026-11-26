# LAN Watch

An info board for a LAN party, made for a big TV, with an admin form you can use from any phone on the LAN.

The TV page (in Finnish) shows three panels:

| Panel | Contents |
|---|---|
| **Nyt pelataan** (now playing) | The game being played and instructions for it |
| **Sensible Soccer -cup** | The cup bracket by round, with results and the next match to play |
| **Rallin ennätys** (rally record) | The best rally time and who holds it, a top-10 list, and earlier records |

The TV updates itself every 3 seconds. A full-screen **UUSI ENNÄTYS!** ("new record") banner shows when someone beats the rally record.

---

## Requirements

- [Podman](https://podman.io/) and [podman-compose](https://github.com/containers/podman-compose)
  (`sudo apt install podman podman-compose`)
- Docker with `docker compose` also works. Replace `podman-compose` with `docker compose` in the commands below.

> **Note:** On this machine, `podman compose` (with a space) hands off to an old
> docker-compose 1.29. Use `podman-compose` (with a hyphen).

## Quick start

```bash
cd lan_watch
podman-compose up -d --build
```

Then open:

| Page | URL |
|---|---|
| TV display | `http://<host-ip>:5000/tv` |
| Admin form | `http://<host-ip>:5000/admin` |

To find `<host-ip>`, run `hostname -I`. On the host machine itself, `localhost` works.

## Container commands

```bash
podman-compose up -d --build   # build (if needed) and start in the background
podman-compose down            # stop and remove the container
podman-compose restart         # restart
podman logs -f lan-watch       # follow the logs (Ctrl+C to stop)
podman ps                      # check whether it's running
```

You only need `--build` the first time and after changing `Dockerfile` or `requirements.txt`. Code and template changes don't need it (see Development below).

**After a host reboot:** rootless podman doesn't start containers by itself at boot, even with `restart: unless-stopped`. Run `podman-compose up -d` again.

## Configuration

Settings are environment variables in `compose.yaml`:

| Variable | Default | Purpose |
|---|---|---|
| `ADMIN_PIN` | `""` (empty) | PIN required to use `/admin`. Empty means no PIN. **Set one before guests arrive.** |
| `SECRET_KEY` | `change-me-lan-party` | Signs the login cookie. Change it to any random string. |
| `DB_PATH` | `/app/data/lan.db` | Where the SQLite database is stored |

After changing a setting, run `podman-compose down && podman-compose up -d`.

## Setting up the TV

On the computer connected to the TV, open the TV page fullscreen:

```bash
firefox --kiosk http://<host-ip>:5000/tv
# or
chromium --kiosk http://<host-ip>:5000/tv
```

The layout scales with the screen width and is designed for 16:9, from 1080p to 4K. The mouse cursor is hidden on the TV page. If the server can't be reached, a red "yhteys katkesi" ("connection lost") note shows in the bottom corner, and the page recovers on its own once the server is back.

## Using the admin form

Open `/admin` on a phone or laptop. The form is in English, and each section updates the TV within about 3 seconds.

### Rally times

- **Add a rally time:** enter the player, the time, and the track/stage. Accepted time formats:
  `1:23.456`, `1:23,456`, `83.456`, `1:23.4` (= 1:23.400).
- **Track shown on TV:** times are kept per track. This chooses which track's records the TV shows. Previously used track names appear as suggestions.
- **Recent times:** the last 50 entries. Use **Delete** to remove a mistyped time.

The leaderboard shows each player's best time. The "Aiemmat ennätykset" ("earlier records") list shows each time the record was broken, newest first.

### Now playing

Set the game name and instructions. Line breaks in the instructions show on the TV, so you can write one rule per line.

### Soccer cup

1. **Add match:** enter a round name (any text, e.g. *Puolivälierä*, *Välierä*, *Finaali*) and the two players. The round field remembers the last round you used. Rounds appear on the TV from left to right in the order you created them.
2. **Results:** type the score and press **Save**:
   - `3-1` for a normal result
   - `2-2 (4-3)` for a penalty shootout. The TV shows it as "rp 4" next to the goals.
   - Leave the field empty and save to clear a result.
   - A draw without penalties is rejected, because a cup match needs a winner.
3. **Next round:** add the matches once the winners are known. You can't edit the players of a match you've already added, so delete it and add it again.
4. **Cup title on TV:** change the panel heading.
5. **Delete all matches (new cup):** wipes the bracket so you can start a new cup.

The TV highlights the first unplayed match in green and shows it in the panel header as **Seuraavaksi: A – B** ("next up").

## Data and backups

Everything is stored in a single SQLite file, `data/lan.db`, in the project folder. It survives container restarts and rebuilds.

```bash
cp data/lan.db lan-backup.db         # back up
podman-compose down && rm -rf data   # wipe everything and start fresh
podman-compose up -d
```

## Development

The project folder is mounted into the container at `/app`, and Flask runs in debug mode, so:

- Changes to `app.py` reload the server automatically.
- Changes to `templates/*.html` take effect on the next page load. Refresh the TV browser (F5).
- If you break something, the error shows in `podman logs -f lan-watch`.

### Project layout

```
.
├── app.py              # Flask app: routes, database, time and score parsing
├── templates/
│   ├── tv.html         # TV display (Finnish), polls /api/state
│   ├── admin.html      # admin form
│   └── login.html      # PIN login (used only if ADMIN_PIN is set)
├── data/lan.db         # SQLite database (created automatically, not in git)
├── Dockerfile
├── compose.yaml
└── requirements.txt
```

### Routes

| Route | Purpose |
|---|---|
| `GET /` | Redirects to `/tv` |
| `GET /tv` | TV display |
| `GET /api/state` | Everything the TV shows, as JSON |
| `GET/POST /admin` | Admin form. Every change is a POST with an `action` field. |
| `GET/POST /login`, `GET /logout` | PIN login and logout |

### Database tables

- `times`: rally times (`player`, `track`, `ms`, `created_at`)
- `matches`: cup matches (`round`, `home`, `away`, `home_goals`, `away_goals`, `home_pens`, `away_pens`)
- `settings`: key/value pairs (`game_title`, `game_text`, `track`, `cup_title`)

## Troubleshooting

| Problem | Fix |
|---|---|
| Phones can't open the page | Open the port in the host firewall, e.g. `sudo ufw allow 5000/tcp` |
| `podman compose` complains about the Docker socket | Use `podman-compose` (hyphen) instead |
| Port 5000 already in use | Change the left side of `"5000:5000"` in `compose.yaml`, e.g. `"8080:5000"` |
| Timestamps are off by a few hours | Check the host timezone. The container uses the host's `/etc/localtime`. |
| Permission denied on `/app` (SELinux hosts) | The `:Z` on the volume mount should handle this. Make sure it's still in `compose.yaml`. |
| TV shows old layout after code changes | Refresh the TV browser |
