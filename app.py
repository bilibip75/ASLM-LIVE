import csv
import io
import os
import sqlite3
from datetime import datetime

import requests
from flask import Flask, abort, redirect, render_template, request, session

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "ASLM_SECRET_2026")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE_DIR, "aslm_live.db")
SHEET_ID = "1F98VyDkkxujPQH1E86osKDgkzwqH_gupwpejHDkFPG8"
CSV_URL = (
    f"https://docs.google.com/spreadsheets/d/{SHEET_ID}"
    "/gviz/tq?tqx=out:csv&sheet=Compositions"
)
EQUIPES = ["U13", "U15 A", "U15 B", "U18", "Senior A", "Senior B", "Vétéran"]


def db():
    connection = sqlite3.connect(DB)
    connection.row_factory = sqlite3.Row
    return connection


def init_db():
    with db() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS matchs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                equipe TEXT,
                adversaire TEXT,
                domicile TEXT,
                stade TEXT,
                date_match TEXT,
                heure_match TEXT,
                score_aslm INTEGER DEFAULT 0,
                score_adv INTEGER DEFAULT 0,
                statut TEXT DEFAULT 'Avant match',
                chrono_periode INTEGER NOT NULL DEFAULT 1,
                chrono_secondes INTEGER NOT NULL DEFAULT 0,
                chrono_demarre_le TEXT
            )
        """)
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(matchs)")
        }
        migrations = {
            "chrono_periode": "INTEGER NOT NULL DEFAULT 1",
            "chrono_secondes": "INTEGER NOT NULL DEFAULT 0",
            "chrono_demarre_le": "TEXT",
        }
        for column, definition in migrations.items():
            if column not in columns:
                connection.execute(f"ALTER TABLE matchs ADD COLUMN {column} {definition}")

        connection.execute("""
            CREATE TABLE IF NOT EXISTS buts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                match_id INTEGER,
                minute TEXT,
                buteur TEXT
            )
        """)
        connection.commit()


init_db()


def admin_required():
    if not session.get("admin"):
        return redirect("/login")
    return None


def get_match(match_id):
    with db() as connection:
        return connection.execute(
            "SELECT * FROM matchs WHERE id = ?", (match_id,)
        ).fetchone()


def clock_payload(match):
    """Compatible with both old sqlite rows and rows migrated at startup."""
    if not isinstance(match, sqlite3.Row):
        return {
            "chrono_periode": 1,
            "chrono_secondes": 0,
            "chrono_actif": False,
        }

    keys = match.keys()
    seconds = max(0, int(match["chrono_secondes"] or 0)) if "chrono_secondes" in keys else 0
    period = int(match["chrono_periode"] or 1) if "chrono_periode" in keys else 1
    started_at = match["chrono_demarre_le"] if "chrono_demarre_le" in keys else None
    running = match["statut"] == "En cours" and bool(started_at)

    if running:
        try:
            started = datetime.fromisoformat(started_at)
            seconds += max(0, int((datetime.now() - started).total_seconds()))
        except (TypeError, ValueError):
            running = False

    return {
        "chrono_periode": period,
        "chrono_secondes": seconds,
        "chrono_actif": running,
    }


def get_joueurs_match(equipe, date_match):
    try:
        response = requests.get(CSV_URL, timeout=10)
        response.raise_for_status()
        rows = csv.reader(io.StringIO(response.text))
        joueurs = []
        for row in rows:
            if len(row) < 4:
                continue
            if row[1].strip() == str(equipe).strip() and row[2].strip() == str(date_match).strip():
                joueur = row[3].strip()
                if joueur:
                    joueurs.append(joueur)
        return list(dict.fromkeys(joueurs))
    except requests.RequestException as error:
        app.logger.warning("Lecture des compositions impossible : %s", error)
        return []


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if request.form.get("login") == os.environ.get("ADMIN_LOGIN", "admin") and request.form.get("password") == os.environ.get("ADMIN_PASSWORD", "ASLM2026"):
            session["admin"] = True
            return redirect("/admin")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/")


@app.route("/")
def index():
    with db() as connection:
        matchs = connection.execute(
            "SELECT * FROM matchs ORDER BY date_match DESC, heure_match DESC, id DESC"
        ).fetchall()
        affichage = []
        for match in matchs:
            buts = connection.execute(
                "SELECT minute, buteur FROM buts WHERE match_id = ? ORDER BY id",
                (match["id"],),
            ).fetchall()
            affichage.append({"match": match, "buts": buts, **clock_payload(match)})
    return render_template("index.html", matchs_affichage=affichage)


@app.route("/admin")
def admin():
    denied = admin_required()
    if denied:
        return denied
    with db() as connection:
        matchs = connection.execute("SELECT * FROM matchs ORDER BY id DESC").fetchall()
    affichage = [{"match": match, **clock_payload(match)} for match in matchs]
    return render_template("admin.html", matchs=affichage, equipes=EQUIPES)


@app.route("/create", methods=["POST"])
def create():
    denied = admin_required()
    if denied:
        return denied
    with db() as connection:
        connection.execute("""
            INSERT INTO matchs(equipe, adversaire, domicile, stade, date_match, heure_match)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            request.form.get("equipe", "").strip(),
            request.form.get("adversaire", "").strip(),
            request.form.get("domicile", "Domicile"),
            request.form.get("stade", "").strip(),
            request.form.get("date_match", ""),
            request.form.get("heure_match", ""),
        ))
    return redirect("/admin")


@app.route("/edit/<int:i>", methods=["GET", "POST"])
def edit(i):
    denied = admin_required()
    if denied:
        return denied
    if request.method == "POST":
        with db() as connection:
            connection.execute("""
                UPDATE matchs SET equipe=?, adversaire=?, domicile=?, stade=?, date_match=?, heure_match=?
                WHERE id=?
            """, (
                request.form.get("equipe", "").strip(),
                request.form.get("adversaire", "").strip(),
                request.form.get("domicile", "Domicile"),
                request.form.get("stade", "").strip(),
                request.form.get("date_match", ""),
                request.form.get("heure_match", ""),
                i,
            ))
        return redirect("/admin")
    match = get_match(i)
    if not match:
        abort(404)
    return render_template("edit.html", m=match, equipes=EQUIPES)


@app.route("/confirm_reset/<int:i>")
def confirm_reset(i):
    denied = admin_required()
    if denied:
        return denied
    match = get_match(i)
    if not match:
        abort(404)
    return render_template("confirmation_reset.html", match=match)


@app.route("/reset_match/<int:i>")
def reset_match(i):
    denied = admin_required()
    if denied:
        return denied
    with db() as connection:
        connection.execute("""
            UPDATE matchs
            SET score_aslm=0, score_adv=0, statut='Avant match',
                chrono_periode=1, chrono_secondes=0, chrono_demarre_le=NULL
            WHERE id=?
        """, (i,))
        connection.execute("DELETE FROM buts WHERE match_id=?", (i,))
    return redirect(f"/match/{i}")


@app.route("/confirm_delete/<int:i>")
def confirm_delete(i):
    denied = admin_required()
    if denied:
        return denied
    match = get_match(i)
    if not match:
        abort(404)
    return render_template("confirmation.html", match=match)


@app.route("/delete/<int:i>")
def delete(i):
    denied = admin_required()
    if denied:
        return denied
    with db() as connection:
        connection.execute("DELETE FROM buts WHERE match_id=?", (i,))
        connection.execute("DELETE FROM matchs WHERE id=?", (i,))
    return redirect("/admin")


@app.route("/match/<int:i>")
def match(i):
    match_data = get_match(i)
    if not match_data:
        abort(404)
    joueurs_compo = get_joueurs_match(match_data["equipe"], match_data["date_match"])
    with db() as connection:
        buts = connection.execute(
            "SELECT minute, buteur FROM buts WHERE match_id=? ORDER BY id", (i,)
        ).fetchall()
    return render_template(
        "match.html", match=match_data, buts=buts,
        joueurs_compo=joueurs_compo, **clock_payload(match_data)
    )


@app.route("/statut/<int:i>/<path:s>")
def statut(i, s):
    denied = admin_required()
    if denied:
        return denied
    if s not in {"Avant match", "En cours", "Mi-temps", "Terminé"}:
        abort(400)
    match_data = get_match(i)
    if not match_data:
        abort(404)

    now = datetime.now()
    period = int(match_data["chrono_periode"] or 1)
    seconds = max(0, int(match_data["chrono_secondes"] or 0))
    started_at = match_data["chrono_demarre_le"]
    if match_data["statut"] == "En cours" and started_at:
        try:
            seconds += max(0, int((now - datetime.fromisoformat(started_at)).total_seconds()))
        except ValueError:
            pass

    if s == "Avant match":
        period, seconds, started_at = 1, 0, None
    elif s == "En cours":
        if match_data["statut"] == "Avant match":
            period, seconds = 1, 0
        elif match_data["statut"] == "Mi-temps":
            period, seconds = 2, 0
        started_at = now.isoformat(timespec="seconds")
    else:
        started_at = None

    with db() as connection:
        connection.execute("""
            UPDATE matchs
            SET statut=?, chrono_periode=?, chrono_secondes=?, chrono_demarre_le=?
            WHERE id=?
        """, (s, period, seconds, started_at, i))
    return redirect(f"/match/{i}")


@app.route("/score/<int:i>/<t>")
def score(i, t):
    denied = admin_required()
    if denied:
        return denied
    actions = {
        "pa": "score_aslm = score_aslm + 1",
        "ma": "score_aslm = MAX(score_aslm - 1, 0)",
        "pv": "score_adv = score_adv + 1",
        "mv": "score_adv = MAX(score_adv - 1, 0)",
    }
    if t not in actions:
        abort(400)
    with db() as connection:
        connection.execute(f"UPDATE matchs SET {actions[t]} WHERE id=?", (i,))
    return redirect(f"/match/{i}")


@app.route("/but/<int:i>", methods=["POST"])
def but(i):
    denied = admin_required()
    if denied:
        return denied
    if not get_match(i):
        abort(404)

    buteur = request.form.get("buteur", "").strip()
    if buteur == "AUTRE":
        buteur = request.form.get("autre_joueur", "").strip()

    minute = request.form.get("minute", "").strip()
    temps_additionnel = request.form.get("temps_additionnel", "").strip()

    if minute:
        try:
            minute_value = int(minute)
        except ValueError:
            abort(400)
        if not 1 <= minute_value <= 120:
            abort(400)
        minute = str(minute_value)
        if temps_additionnel:
            try:
                extra_value = int(temps_additionnel)
            except ValueError:
                abort(400)
            if extra_value not in range(1, 16) or minute_value not in (45, 90):
                abort(400)
            minute = f"{minute}+{extra_value}"
    elif temps_additionnel:
        abort(400)

    with db() as connection:
        connection.execute(
            "INSERT INTO buts(match_id, minute, buteur) VALUES (?, ?, ?)",
            (i, minute, buteur),
        )
        connection.execute("UPDATE matchs SET score_aslm=score_aslm+1 WHERE id=?", (i,))
    return redirect(f"/match/{i}")


@app.route("/buteurs")
def buteurs():
    with db() as connection:
        rows = connection.execute(
            """SELECT buteur, COUNT(*) AS nb FROM buts
               WHERE TRIM(COALESCE(buteur, '')) <> ''
               GROUP BY buteur ORDER BY nb DESC, buteur"""
        ).fetchall()
    return render_template("buteurs.html", rows=rows)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
