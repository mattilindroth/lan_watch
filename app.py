"""LAN party info board: a TV display page and an admin form."""

import os
import re
import sqlite3
from datetime import datetime
from functools import wraps
from pathlib import Path

from flask import (Flask, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)

DB_PATH = Path(os.environ.get("DB_PATH", "data/lan.db"))
ADMIN_PIN = os.environ.get("ADMIN_PIN", "")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret")

DEFAULT_SETTINGS = {
    "game_title": "Odotetaan ensimmäistä peliä…",
    "game_text": "Ota juotavaa, kytke kone ja päivitä ajurit.",
    "track": "Erikoiskoe 1",
    "cup_title": "Sensible Soccer -cup",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS times (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    player     TEXT    NOT NULL,
    track      TEXT    NOT NULL,
    ms         INTEGER NOT NULL,
    created_at TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS matches (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    round      TEXT    NOT NULL,
    home       TEXT    NOT NULL,
    away       TEXT    NOT NULL,
    home_goals INTEGER,
    away_goals INTEGER,
    home_pens  INTEGER,
    away_pens  INTEGER
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


# ---------------------------------------------------------------- database

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as db:
        db.executescript(SCHEMA)
        db.executemany(
            "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
            DEFAULT_SETTINGS.items(),
        )


def get_settings():
    rows = get_db().execute("SELECT key, value FROM settings").fetchall()
    return {**DEFAULT_SETTINGS, **{r["key"]: r["value"] for r in rows}}


def set_setting(key, value):
    db = get_db()
    db.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    db.commit()


# ------------------------------------------------------------ time helpers

TIME_RE = re.compile(r"^(?:(\d+):)?(\d+)(?:[.,](\d{1,3}))?$")


def parse_time(text):
    """'1:23.456', '83.456', '1:23,4' -> milliseconds. Returns None if invalid."""
    m = TIME_RE.match(text.strip())
    if not m:
        return None
    minutes = int(m.group(1) or 0)
    seconds = int(m.group(2))
    if m.group(1) and seconds >= 60:
        return None
    frac = (m.group(3) or "0").ljust(3, "0")
    return (minutes * 60 + seconds) * 1000 + int(frac)


def fmt_time(ms):
    minutes, rest = divmod(ms, 60_000)
    seconds, millis = divmod(rest, 1000)
    return f"{minutes}:{seconds:02d}.{millis:03d}"


def fmt_delta(ms):
    return f"-{ms / 1000:.3f}s"


# ----------------------------------------------------------- cup helpers

RESULT_RE = re.compile(
    r"^(\d+)\s*[-–:]\s*(\d+)(?:\s*\(\s*(\d+)\s*[-–:]\s*(\d+)\s*\))?$")


def parse_result(text):
    """'3-1' or '2-2 (4-3)' -> (hg, ag, hp, ap). '' -> all None. Invalid -> False."""
    text = text.strip()
    if not text:
        return (None, None, None, None)
    m = RESULT_RE.match(text)
    if not m:
        return False
    hg, ag = int(m.group(1)), int(m.group(2))
    hp = int(m.group(3)) if m.group(3) else None
    ap = int(m.group(4)) if m.group(4) else None
    return (hg, ag, hp, ap)


def fmt_result(m):
    if m["home_goals"] is None:
        return ""
    text = f"{m['home_goals']}-{m['away_goals']}"
    if m["home_pens"] is not None:
        text += f" ({m['home_pens']}-{m['away_pens']})"
    return text


def winner(m):
    if m["home_goals"] is None:
        return None
    home = (m["home_goals"], m["home_pens"] or 0)
    away = (m["away_goals"], m["away_pens"] or 0)
    if home == away:
        return None
    return "home" if home > away else "away"


def get_rounds():
    """Matches grouped by round; rounds ordered by when they were created."""
    rows = get_db().execute(
        "SELECT m.* FROM matches m "
        "JOIN (SELECT round, MIN(id) AS first FROM matches GROUP BY round) r "
        "ON r.round = m.round ORDER BY r.first, m.id"
    ).fetchall()
    rounds = []
    for r in rows:
        if not rounds or rounds[-1]["name"] != r["round"]:
            rounds.append({"name": r["round"], "matches": []})
        rounds[-1]["matches"].append(r)
    return rounds


def build_cup(title):
    rounds, next_match = [], None
    for rnd in get_rounds():
        matches = []
        for m in rnd["matches"]:
            played = m["home_goals"] is not None
            is_next = not played and next_match is None
            if is_next:
                next_match = {"home": m["home"], "away": m["away"],
                              "round": rnd["name"]}
            matches.append({
                "id": m["id"],
                "home": m["home"], "away": m["away"],
                "hg": m["home_goals"], "ag": m["away_goals"],
                "hp": m["home_pens"], "ap": m["away_pens"],
                "winner": winner(m),
                "next": is_next,
            })
        rounds.append({"name": rnd["name"], "matches": matches})
    return {"title": title, "rounds": rounds, "next": next_match}


# ------------------------------------------------------------- state build

def build_state():
    s = get_settings()
    track = s["track"]
    db = get_db()

    rows = db.execute(
        "SELECT id, player, ms, created_at FROM times "
        "WHERE track = ? ORDER BY created_at, id",
        (track,),
    ).fetchall()

    # Record progression: every time that beat the best-so-far.
    history, best = [], None
    for r in rows:
        if best is None or r["ms"] < best:
            history.append({
                "id": r["id"],
                "player": r["player"],
                "time": fmt_time(r["ms"]),
                "delta": fmt_delta(best - r["ms"]) if best is not None else "",
                "at": r["created_at"][11:16],
            })
            best = r["ms"]
    history.reverse()  # newest record first

    board = db.execute(
        "SELECT player, MIN(ms) AS best FROM times WHERE track = ? "
        "GROUP BY player ORDER BY best LIMIT 10",
        (track,),
    ).fetchall()
    leader_ms = board[0]["best"] if board else 0
    leaderboard = [{
        "rank": i + 1,
        "player": r["player"],
        "time": fmt_time(r["best"]),
        "gap": f"+{(r['best'] - leader_ms) / 1000:.3f}" if i else "",
    } for i, r in enumerate(board)]

    return {
        "game_title": s["game_title"],
        "game_text": s["game_text"],
        "track": track,
        "cup": build_cup(s["cup_title"]),
        "record": history[0] if history else None,
        "history": history[1:8],
        "leaderboard": leaderboard,
    }


# ------------------------------------------------------------------- auth

def admin_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if ADMIN_PIN and not session.get("admin"):
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapper


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if request.form.get("pin") == ADMIN_PIN:
            session["admin"] = True
            session.permanent = True
            return redirect(request.args.get("next") or url_for("admin"))
        flash("Wrong PIN", "error")
    return render_template("login.html")


# ----------------------------------------------------------------- routes

@app.route("/")
def index():
    return redirect(url_for("tv"))


@app.route("/tv")
def tv():
    return render_template("tv.html", initial=build_state())


@app.route("/api/state")
def api_state():
    return jsonify(build_state())


@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin():
    if request.method == "POST":
        action = request.form.get("action")
        f = request.form

        if action == "add_time":
            player = f.get("player", "").strip()
            track = f.get("track", "").strip() or get_settings()["track"]
            ms = parse_time(f.get("time", ""))
            if not player or ms is None:
                flash("Need a player name and a time like 1:23.456", "error")
            else:
                db = get_db()
                db.execute(
                    "INSERT INTO times (player, track, ms, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (player, track, ms,
                     datetime.now().isoformat(timespec="seconds")),
                )
                db.commit()
                flash(f"Added {player}: {fmt_time(ms)} on {track}", "ok")

        elif action == "delete_time":
            db = get_db()
            db.execute("DELETE FROM times WHERE id = ?", (f.get("id"),))
            db.commit()
            flash("Time deleted", "ok")

        elif action == "set_game":
            set_setting("game_title", f.get("game_title", "").strip())
            set_setting("game_text", f.get("game_text", "").strip())
            flash("Game updated", "ok")

        elif action == "set_track":
            track = f.get("track", "").strip()
            if track:
                set_setting("track", track)
                flash(f"TV now shows records for: {track}", "ok")

        elif action == "add_match":
            rnd = f.get("round", "").strip()
            home = f.get("home", "").strip()
            away = f.get("away", "").strip()
            if not (rnd and home and away):
                flash("Need a round and both players", "error")
            else:
                db = get_db()
                db.execute(
                    "INSERT INTO matches (round, home, away) VALUES (?, ?, ?)",
                    (rnd, home, away))
                db.commit()
                flash(f"Match added: {home} vs {away} ({rnd})", "ok")

        elif action == "set_result":
            res = parse_result(f.get("result", ""))
            if res is False:
                flash("Result must look like 3-1 or 2-2 (4-3)", "error")
            elif res[0] is not None and res[0] == res[1] and res[2] is None:
                flash("A cup match can't end in a draw: add penalties, "
                      "e.g. 2-2 (4-3)", "error")
            else:
                db = get_db()
                db.execute(
                    "UPDATE matches SET home_goals = ?, away_goals = ?, "
                    "home_pens = ?, away_pens = ? WHERE id = ?",
                    (*res, f.get("id")))
                db.commit()
                flash("Result saved" if res[0] is not None
                      else "Result cleared", "ok")

        elif action == "delete_match":
            db = get_db()
            db.execute("DELETE FROM matches WHERE id = ?", (f.get("id"),))
            db.commit()
            flash("Match deleted", "ok")

        elif action == "set_cup_title":
            set_setting("cup_title", f.get("cup_title", "").strip())
            flash("Cup title updated", "ok")

        elif action == "clear_cup":
            db = get_db()
            db.execute("DELETE FROM matches")
            db.commit()
            flash("All cup matches deleted", "ok")

        # Post/Redirect/Get so a refresh doesn't resubmit
        return redirect(url_for("admin"))

    db = get_db()
    times = db.execute(
        "SELECT id, player, track, ms, created_at FROM times "
        "ORDER BY id DESC LIMIT 50"
    ).fetchall()
    tracks = [r["track"] for r in db.execute(
        "SELECT DISTINCT track FROM times ORDER BY track")]
    return render_template(
        "admin.html",
        s=get_settings(),
        times=times,
        tracks=tracks,
        rounds=get_rounds(),
        fmt_result=fmt_result,
        fmt_time=fmt_time,
        pin_enabled=bool(ADMIN_PIN),
    )


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("tv"))


init_db()
