"""A small, local-only happiness journal. Run with: python app.py"""

import argparse
import calendar
import csv
import errno
import hashlib
from collections import Counter
from contextlib import closing, redirect_stderr
from datetime import date, datetime, timedelta
import io
import json
from itertools import zip_longest
import math
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
import secrets
import socket
import sqlite3
import sys
import tempfile
import threading
import unicodedata
import webbrowser

from flask import (
    Flask, abort, flash, g, jsonify, redirect, render_template, request,
    send_file, session, url_for,
)
from werkzeug.exceptions import HTTPException, SecurityError
from werkzeug.serving import ThreadedWSGIServer

from journal_store import load_entries, name_key, save_entry
from journal_feelings import DEFAULT_FEELING_RANGES, feeling_label
from journal_titles import display_title
from happiness_words import iter_happiness_words

BASE_DIR = Path(__file__).resolve().parent
DATABASE_NAME = "kindness.sqlite3"
SCHEMA_VERSION = 5
MIN_SCORE, MAX_SCORE = 1, 2**63 - 1
PAGE_SIZE = 20
SCHEMA = """
CREATE TABLE IF NOT EXISTS persons (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 100),
    name_key TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY,
    date TEXT NOT NULL CHECK(length(date) = 10),
    title TEXT NOT NULL DEFAULT '' CHECK(length(title) <= 100),
    description TEXT NOT NULL CHECK(length(description) BETWEEN 1 AND 10000),
    solo_score INTEGER CHECK(solo_score IS NULL OR (typeof(solo_score)='integer' AND solo_score >= 1)),
    is_private INTEGER NOT NULL DEFAULT 0 CHECK(is_private IN (0, 1))
);
CREATE INDEX IF NOT EXISTS entries_date ON entries(date DESC, id DESC);
CREATE TABLE IF NOT EXISTS entry_participants (
    entry_id INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    person_id INTEGER NOT NULL REFERENCES persons(id),
    position INTEGER NOT NULL CHECK(position >= 0),
    score INTEGER CHECK(score IS NULL OR (typeof(score)='integer' AND score >= 1)),
    note TEXT NOT NULL DEFAULT '' CHECK(length(note) <= 10000),
    PRIMARY KEY(entry_id, person_id),
    UNIQUE(entry_id, position)
);
CREATE INDEX IF NOT EXISTS participants_person ON entry_participants(person_id, entry_id);
CREATE TABLE IF NOT EXISTS feeling_settings (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    ranges TEXT NOT NULL
);
"""


class LocalOnlyServer(ThreadedWSGIServer):
    """Do not let two Windows processes serve different versions on one port."""
    allow_reuse_address = False

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def port_unavailable(error):
    return error.errno in (errno.EADDRINUSE, errno.EACCES, errno.EPERM) or getattr(error, "winerror", None) in (10013, 10048)


def bind_local_server(app, port):
    """Translate Werkzeug's bind-time SystemExit back into a normal socket error."""
    diagnostics = io.StringIO()
    try:
        with redirect_stderr(diagnostics):
            return LocalOnlyServer("127.0.0.1", port, app)
    except SystemExit as error:
        if error.code != 1:
            raise
        detail = diagnostics.getvalue().strip() or f"Could not bind to 127.0.0.1:{port}."
        raise OSError(errno.EACCES, detail) from error


def create_local_server(app, preferred_port, allow_fallback=False):
    """Bind the requested local port, optionally trying nearby ports on failure."""
    try:
        return bind_local_server(app, preferred_port), preferred_port
    except OSError as error:
        if not allow_fallback or not port_unavailable(error):
            raise
        last_error = error
        for candidate_port in range(preferred_port + 1, min(preferred_port + 101, 65536)):
            try:
                return bind_local_server(app, candidate_port), candidate_port
            except OSError as candidate_error:
                if not port_unavailable(candidate_error):
                    raise
                last_error = candidate_error
        try:
            server = bind_local_server(app, 0)
            return server, server.server_address[1]
        except OSError as automatic_port_error:
            raise automatic_port_error from last_error


def initialize_database(database):
    """Keep a restore point and atomically upgrade existing records."""
    with closing(sqlite3.connect(database, timeout=10)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, 1, 2, 3, 4, SCHEMA_VERSION):
            raise RuntimeError("数据库版本较新，请使用与备份匹配的新版应用。")
        has_entries = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='entries'"
        ).fetchone()
        needs_upgrade = version < SCHEMA_VERSION and has_entries is not None
        needs_participant_migration = needs_upgrade and version < 4
        if needs_participant_migration:
            invalid = db.execute(
                "SELECT COUNT(*) FROM entries WHERE typeof(score) != 'integer' OR score < 1"
            ).fetchone()[0]
            if invalid:
                raise RuntimeError(
                    f"旧数据库中有 {invalid} 条记录的幸福感数据超出支持范围。"
                    "为保留原始数据，本次没有修改数据库。请先用旧版将这些记录修正为正整数，再启动新版。"
                )

        if needs_upgrade:
            backup_path = database.with_name(
                f"{database.stem}-before-v{SCHEMA_VERSION}-{datetime.now():%Y%m%d-%H%M%S-%f}.sqlite3"
            )
            # The write lock prevents changes between the snapshot and the copy.
            # Use a separate read connection so SQLite can take the snapshot.
            source_uri = database.resolve().as_uri() + "?mode=ro"
            with tempfile.TemporaryDirectory(dir=database.parent, prefix=".migration-backup-") as directory:
                staged_backup = Path(directory) / backup_path.name
                with closing(sqlite3.connect(source_uri, uri=True, timeout=10)) as source:
                    with closing(sqlite3.connect(staged_backup)) as backup:
                        source.backup(backup)
                staged_backup.replace(backup_path)
            if needs_participant_migration:
                db.execute("ALTER TABLE entries RENAME TO entries_before_migration")
                db.execute("DROP INDEX IF EXISTS entries_person_date")
            else:
                db.execute(
                    "ALTER TABLE entries ADD COLUMN is_private INTEGER NOT NULL DEFAULT 0 CHECK(is_private IN (0, 1))"
                )

        # executescript would commit before executing the DDL.
        for statement in SCHEMA.split(";"):
            if statement.strip():
                db.execute(statement)
        if needs_participant_migration:
            db.execute("""
                INSERT INTO entries(id, date, description, solo_score)
                SELECT id, date, description, CASE WHEN person_id IS NULL THEN score END
                FROM entries_before_migration
            """)
            db.execute("""
                INSERT INTO entry_participants(entry_id, person_id, position, score)
                SELECT id, person_id, 0, score FROM entries_before_migration WHERE person_id IS NOT NULL
            """)
            db.execute("DROP TABLE entries_before_migration")
        if version != SCHEMA_VERSION:
            db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def build_chart(ranking):
    """Native SVG geometry; no chart library, remote assets, or JavaScript maths."""
    ranking = [person for person in ranking if person["total_score"] > 0]
    values = [{"name": p["name"], "total_score": p["total_score"]} for p in ranking[:5]]
    remainder = sum(p["total_score"] for p in ranking[5:])
    if remainder:
        values.append({"name": "其他", "total_score": remainder})
    total = sum(p["total_score"] for p in values)
    colors = ["#3e634d", "#8b9d70", "#c5a46a", "#71999a", "#a1848e", "#c7c8be"]
    angle = -math.pi / 2
    for index, item in enumerate(values):
        fraction = item["total_score"] / total
        end = angle + fraction * 2 * math.pi
        x1, y1 = 100 + 90 * math.cos(angle), 100 + 90 * math.sin(angle)
        x2, y2 = 100 + 90 * math.cos(end), 100 + 90 * math.sin(end)
        item.update(
            percentage=round(fraction * 100, 1), color=colors[index],
            path=f"M 100 100 L {x1:.6f} {y1:.6f} A 90 90 0 {int(fraction > 0.5)} 1 {x2:.6f} {y2:.6f} Z",
            # Extremely small other values can round the two arc endpoints to
            # the same pixel; draw the dominant slice as a circle in that case.
            full_circle=fraction >= 1 - 1e-9,
        )
        angle = end
    return values


def person_order(person, score):
    return -score, -person["entry_count"], person["name_key"], person["id"]


def people_totals(db, private_mode=False, *, for_ranking=False):
    """Accumulate individual contributions exactly, including unscored attendance."""
    people = [dict(p) for p in db.execute("SELECT id, name, name_key FROM persons ORDER BY name_key")]
    by_id = {p["id"]: p for p in people}
    ranking_scores = Counter()
    for person in people:
        person.update(entry_count=0, total_score=0, last_date=None)
    for row in db.execute("""
        SELECT a.person_id, a.score, e.is_private, e.date
        FROM entry_participants a JOIN entries e ON e.id=a.entry_id
        ORDER BY e.date DESC, e.id DESC
    """):
        person = by_id[row["person_id"]]
        score = row["score"] or 0
        person["entry_count"] += 1
        if not (private_mode and row["is_private"]):
            person["total_score"] += score
        if for_ranking:
            ranking_scores[person["id"]] += score
        if person["last_date"] is None:
            person["last_date"] = row["date"]
    if for_ranking:
        for person in people:
            person["rank_value"] = ranking_scores[person["id"]]
    return sorted(people, key=lambda p: person_order(p, p.get("rank_value", p["total_score"])))


def feeling_sources(entry):
    yield None, entry["description"]
    for person in entry["participants"]:
        if person["note"]:
            yield person["name"], person["note"]


def feeling_terms(text):
    return list(dict.fromkeys(word for word, _, _ in iter_happiness_words(text)))


def recorded_feeling(person):
    return bool(person["score"] or person["note"])


DAILY_REFLECTIONS = (
    "幸福有时是一件小事，终于被我们认真看见。",
    "有些好日子，过完才知道。写下来，就能再遇见一次。",
    "有的路走慢一点，才听得见同路人的笑声。",
    "一个人好好吃顿饭，也是在认真照顾自己。",
    "日子不必时时有光。偶尔亮一下，也够记很久。",
    "没有赶路的那一会儿，也在好好生活。",
    "有些话被听见以后，心里就空出了一点地方。",
    "等一个人慢慢说完，也是一种陪伴。",
    "别急着替这一天下结论。晚一点，风也许会变柔。",
    "我们能给彼此的不多，有时一段安静的时间就很好。",
    "好事不必很大。有人记得你喜欢什么，就已经很暖。",
    "哪怕有点疲惫，也可以为自己留一顿从容的晚饭。",
    "想念一个人时，连同他一起看过的天也会想起来。",
    "偶然停下的地方，有时藏着这一天最想记住的风景。",
    "把一句谢谢说出来，那一刻就多停留了一会儿。",
    "日子过得很快，记得给还想多看一眼的事留些时间。",
    "有些答案可以等一等，窗边的风正好。",
    "照顾好自己的心，也可以从今天的一件小事开始。",
    "有人并肩的时候，走很远也只是一起走走。",
    "值得记住的一天，也可以只有一件微小的好事。",
    "有些曾经很轻的事，回想起来却稳稳接住了我们。",
)

CLOUD_REFLECTIONS = (
    "平常的一天，也值得留下一句喜欢的话。",
    "一句被听进去的话，能让人安心很久。",
    "愿你想起今天时，还记得那一刻的笑容。",
    "能陪一个人慢慢走一段路，也是给彼此的礼物。",
    "能把平常的小事说给一个人听，就已经很好。",
    "日子忙起来的时候，也可以为一顿喜欢的饭留点时间。",
    "回头才发现，记得最清楚的是一起吃过的饭、说过的话。",
)


def word_cloud(entries, selected=None):
    counts = Counter()
    matches = []
    for entry in entries:
        words = {word for _, text in feeling_sources(entry)
                 for word, _, _ in iter_happiness_words(text)}
        counts.update(words)
        if selected in words:
            matches.append(entry)
    items = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    cloud = []
    if items:
        low, high = math.log(items[-1][1]), math.log(items[0][1])
        for word, count in items:
            weight = 3 if high == low else 1 + round(4 * (math.log(count) - low) / (high - low))
            cloud.append({"word": word, "count": count, "weight": weight})
    return cloud, matches


def matching_passages(entry, selected):
    sources = []
    for name, text in feeling_sources(entry):
        for word, start, end in iter_happiness_words(text):
            if word != selected:
                continue
            left, right = max(0, start - 32), min(len(text), end + 44)
            sources.append({
                "name": name, "hit": text[start:end],
                "before": ("…" if left else "") + text[left:start],
                "after": text[end:right] + ("…" if right < len(text) else ""),
            })
            break
    return {"id": entry["id"], "date": entry["date"], "display_title": entry["display_title"], "sources": sources}


def entry_for_display(entry, private_mode, ranges):
    if not (private_mode and entry["is_private"]):
        return entry
    participants = [dict(p, score=None, note="", feeling=feeling_label(p["score"], ranges))
                    for p in entry["participants"]]
    return dict(entry, title="", display_title="、".join(p["name"] for p in participants) or "私密时刻",
                description="", score=None, solo_score=None, participants=participants, is_hidden=True,
                feeling=feeling_label(entry["score"], ranges))


def dashboard_data(db, today, private_mode, ranges):
    people = people_totals(db, private_mode, for_ranking=True)
    ranking = [p for p in people if p["entry_count"]]
    raw_entries = load_entries(db)
    entries = [entry_for_display(entry, private_mode, ranges) for entry in raw_entries]
    cloud_words, _ = word_cloud(entries)
    periods = {"week": 7, "month": 30, "year": 365}
    days = [(today - timedelta(days=offset)).isoformat() for offset in range(periods["year"] - 1, -1, -1)]
    daily_counts, daily_scores = Counter(), Counter()
    for entry in raw_entries:
        if days[0] <= entry["date"] <= days[-1]:
            daily_counts[entry["date"]] += 1
            daily_scores[entry["date"]] += entry["score"]
    period_counts = {
        name: sum(daily_counts[day] for day in days[-window:])
        for name, window in periods.items()
    }
    return {
        "people": sorted(people, key=lambda p: p["last_date"] or "", reverse=True),
        "stats": {"person_count": len(people), "entry_count": len(entries), "total_score": sum(e["score"] for e in raw_entries)},
        "feeling_count": sum(
            sum(recorded_feeling(person) for person in entry["participants"])
            if entry["participants"] else bool(entry["description"])
            for entry in entries
        ),
        "ranking": ranking[:5],
        "highest_entries": [entry_for_display(entry, private_mode, ranges) for entry in highest_entries_data(raw_entries)[:5]],
        "recent_entries": entries[:8],
        "period_counts": period_counts,
        "daily_feelings": [[day, str(daily_scores[day]), daily_counts[day]] for day in days],
        "chart_slices": build_chart(sorted(ranking, key=lambda p: person_order(p, p["total_score"]))),
        "cloud_words": cloud_words, "cloud_reflection": CLOUD_REFLECTIONS[today.weekday()],
    }


def highest_entries_data(entries):
    return sorted(entries, key=lambda entry: (entry["score"], entry["date"], entry["id"]), reverse=True)


def pagination(total, requested):
    try:
        page = max(1, int(requested))
    except (TypeError, ValueError):
        page = 1
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages)
    return page, pages, (page - 1) * PAGE_SIZE


CALENDAR_VIEWS = ("week", "month", "year")
WEEKDAY_LABELS = ("一", "二", "三", "四", "五", "六", "日")


def shift_month(anchor, amount):
    month_index = (anchor.year - 1) * 12 + anchor.month - 1 + amount
    year, month_index = divmod(month_index, 12)
    year += 1
    if not 1 <= year <= 9999:
        return anchor
    month = month_index + 1
    day = min(anchor.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def shift_year(anchor, amount):
    year = anchor.year + amount
    if not 1 <= year <= 9999:
        return anchor
    day = min(anchor.day, calendar.monthrange(year, anchor.month)[1])
    return date(year, anchor.month, day)


def calendar_data(db, view, anchor, endpoint="index", person_id=None):
    """Build date cells and navigation links for one calendar view."""
    if view == "week":
        start = anchor - timedelta(days=anchor.weekday())
        end = start + timedelta(days=6)
        weeks = [[start + timedelta(days=offset) for offset in range(7)]]
        label = f"{start.year}年{start.month}月{start.day}日 — {end.month}月{end.day}日"
        months = []
    elif view == "year":
        start, end = date(anchor.year, 1, 1), date(anchor.year, 12, 31)
        weeks = []
        label = f"{anchor.year}年"
        months = []
        for month_number in range(1, 13):
            month_weeks = []
            for week in calendar.Calendar(firstweekday=0).monthdayscalendar(anchor.year, month_number):
                month_weeks.append([
                    {"day": day, "date": date(anchor.year, month_number, day).isoformat(), "count": 0}
                    if day else {"day": None, "date": "", "count": 0}
                    for day in week
                ])
            months.append({"name": f"{month_number}月", "weeks": month_weeks})
    else:
        view = "month"
        start = date(anchor.year, anchor.month, 1)
        end = date(anchor.year, anchor.month, calendar.monthrange(anchor.year, anchor.month)[1])
        weeks = calendar.Calendar(firstweekday=0).monthdatescalendar(anchor.year, anchor.month)
        label = f"{anchor.year}年{anchor.month}月"
        months = []

    grid_start = weeks[0][0] if weeks and isinstance(weeks[0][0], date) else start
    grid_end = weeks[-1][-1] if weeks and isinstance(weeks[0][0], date) else end
    query_start = min(start, grid_start)
    query_end = max(end, grid_end)
    sql = "SELECT date, COUNT(*) AS count FROM entries WHERE date BETWEEN ? AND ?"
    params = [query_start.isoformat(), query_end.isoformat()]
    if person_id is not None:
        sql += " AND id IN (SELECT entry_id FROM entry_participants WHERE person_id = ?)"
        params.append(person_id)
    sql += " GROUP BY date"
    counts = {row["date"]: row["count"] for row in db.execute(sql, params)}

    def fill_week(week):
        return [
            {"day": day.day, "date": day.isoformat(), "count": counts.get(day.isoformat(), 0),
             "in_month": view != "month" or day.month == anchor.month}
            for day in week
        ]

    if view == "week":
        weeks = [fill_week(weeks[0])]
    elif view == "month":
        weeks = [fill_week(week) for week in weeks]
    else:
        for month in months:
            for week in month["weeks"]:
                for cell in week:
                    if cell["day"]:
                        cell["count"] = counts.get(cell["date"], 0)

    def make_url(target_view, target_date, selected_day=None):
        args = {"view": target_view, "date": target_date.isoformat()}
        if person_id is not None:
            args["person_id"] = person_id
        if selected_day is not None:
            args["day"] = selected_day
        url = url_for(endpoint, **args)
        return f"{url}#day-records" if selected_day is not None else url

    if view == "week":
        previous = anchor - timedelta(days=7) if anchor.toordinal() > 7 else anchor
        following = anchor + timedelta(days=7) if anchor.toordinal() + 7 <= date.max.toordinal() else anchor
    elif view == "year":
        previous, following = shift_year(anchor, -1), shift_year(anchor, 1)
    else:
        previous, following = shift_month(anchor, -1), shift_month(anchor, 1)
    for week in weeks:
        for cell in week:
            cell["url"] = make_url(view, anchor, cell["date"]) if cell["date"] else ""
            if cell["date"]:
                entry_args = {"date": cell["date"]}
                if person_id is not None:
                    entry_args["person_id"] = person_id
                cell["new_entry_url"] = url_for("new_entry", **entry_args)
    for month in months:
        for week in month["weeks"]:
            for cell in week:
                cell["url"] = make_url(view, anchor, cell["date"]) if cell["date"] else ""
                if cell["date"]:
                    entry_args = {"date": cell["date"]}
                    if person_id is not None:
                        entry_args["person_id"] = person_id
                    cell["new_entry_url"] = url_for("new_entry", **entry_args)
    return {
        "view": view, "label": label, "anchor": anchor, "weeks": weeks, "months": months,
        "weekdays": WEEKDAY_LABELS,
        "links": {
            **{option: make_url(option, anchor) for option in CALENDAR_VIEWS},
            "previous": make_url(view, previous), "next": make_url(view, following),
            "today": make_url(view, date.today()),
        },
    }



def calendar_selection():
    view = request.args.get("view", "month")
    if view not in CALENDAR_VIEWS:
        view = "month"
    value = request.args.get("date", "")
    try:
        anchor = date.fromisoformat(value)
        if anchor.isoformat() != value:
            raise ValueError
    except ValueError:
        anchor = date.today()
    return view, anchor


def selected_calendar_day():
    value = request.args.get("day", "")
    try:
        selected = date.fromisoformat(value)
        return selected if selected.isoformat() == value else None
    except ValueError:
        return None


def entries_for_day(db, selected_day, person_id=None, *, private_mode, ranges):
    if selected_day is None:
        return []
    entries = [entry_for_display(entry, private_mode, ranges)
               for entry in load_entries(db, day=selected_day.isoformat(), person_id=person_id)]
    if person_id is not None:
        for entry in entries:
            entry["contribution"] = next(p for p in entry["participants"] if p["id"] == person_id)
    return entries


def parse_record_date(value):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.isoformat() == value else None


def default_data_dir():
    custom = os.environ.get("KINDNESS_DATA_DIR")
    if custom:
        return Path(custom).expanduser()
    legacy = BASE_DIR / "data"
    if not getattr(sys, "frozen", False) and (legacy / DATABASE_NAME).is_file():
        return legacy
    home = Path.home()
    if sys.platform == "win32":
        root = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
        return root / "HappyMoments"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "HappyMoments"
    root = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    return root / "happy-moments"


def create_app(test_config=None):
    app = Flask(__name__)
    app.json.ensure_ascii = False
    app.config.from_mapping(
        DATABASE=str(default_data_dir() / DATABASE_NAME),
        SECRET_KEY=secrets.token_hex(32),
        MAX_CONTENT_LENGTH=2 * 1024 * 1024,
        MAX_FORM_MEMORY_SIZE=2 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",
        TRUSTED_HOSTS=["127.0.0.1", "localhost", "[::1]"],
    )
    if test_config:
        app.config.update(test_config)

    database = Path(app.config["DATABASE"])
    database.parent.mkdir(parents=True, exist_ok=True)
    initialize_database(database)
    privacy_session = secrets.token_urlsafe(18)

    def get_db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"], timeout=10)
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys = ON")
            # A page's lists and totals must all see the same committed version.
            if request.method in ("GET", "HEAD"):
                g.db.execute("BEGIN")
        return g.db

    @app.teardown_appcontext
    def close_db(_error=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    def privacy_mode():
        return session.get("show_private") != privacy_session

    def feeling_ranges():
        if "feeling_ranges" not in g:
            row = get_db().execute("SELECT ranges FROM feeling_settings WHERE id=1").fetchone()
            g.feeling_ranges = json.loads(row["ranges"]) if row else DEFAULT_FEELING_RANGES
        return g.feeling_ranges

    def current_feeling(score):
        return feeling_label(score, feeling_ranges())

    def feeling_display(score, *, masked_label=""):
        if masked_label:
            return masked_label
        if not score:
            return ""
        if privacy_mode():
            return current_feeling(score)
        return f"幸福感 {score}"

    app.jinja_env.globals["csrf_token"] = csrf_token
    app.jinja_env.globals["privacy_mode"] = privacy_mode
    app.jinja_env.globals.update(feeling_display=feeling_display, feeling_terms=feeling_terms)

    def visible_entries(**filters):
        return [entry_for_display(entry, privacy_mode(), feeling_ranges()) for entry in load_entries(get_db(), **filters)]

    def visible_contributions(person_id, *, mask=None, **filters):
        if mask is None:
            mask = privacy_mode()
        entries = [entry_for_display(entry, mask, feeling_ranges())
                   for entry in load_entries(get_db(), person_id=person_id, **filters)]
        for entry in entries:
            entry["contribution"] = next(p for p in entry["participants"] if p["id"] == person_id)
        return entries

    @app.before_request
    def protect_local_writes():
        if request.method == "POST":
            expected = session.get("csrf_token", "")
            actual = request.form.get("csrf_token", "")
            if not expected or not actual.isascii() or not secrets.compare_digest(expected, actual):
                abort(400, description="页面已失效或提交来源无效，请重新打开表单后保存。")

    @app.after_request
    def response_headers(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(HTTPException)
    def http_error(error):
        # Host validation can fail before Flask has a URL adapter for templates.
        if isinstance(error, SecurityError):
            return "仅允许通过本机地址访问。", 400, {"Content-Type": "text/plain; charset=utf-8"}
        defaults = {
            400: "请求无效，请返回后重试。",
            403: "当前隐私模式限制了此操作。",
            404: "这条记录或这个人暂时不存在。",
            405: "这个操作需要通过页面上的按钮完成。",
            413: "输入内容过长，请缩短后重试。",
        }
        message = defaults.get(error.code, "暂时无法完成操作，请返回后重试。")
        if (error.code == 400 and error.description.startswith("页面已失效")) or error.code == 403:
            message = error.description
        return render_template("error.html", code=error.code, message=message), error.code

    @app.errorhandler(sqlite3.OperationalError)
    def database_error(error):
        app.logger.error("Database operation failed: %s", error)
        return render_template(
            "error.html", code=503,
            message="数据库暂时无法读写。请检查文件权限、剩余空间，或关闭其他正在使用数据库的程序后重试。",
        ), 503

    def all_people():
        return get_db().execute("SELECT id, name FROM persons ORDER BY name_key").fetchall()

    def find_entry(entry_id):
        entries = load_entries(get_db(), event_id=entry_id)
        if not entries:
            abort(404)
        return entries[0]

    def entry_version(entry):
        values = [entry[key] for key in ("id", "date", "title", "description", "solo_score", "participants", "is_private")]
        snapshot = json.dumps(values, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(snapshot.encode("utf-8")).hexdigest()

    def editable_entry(entry_id):
        if entry_id is None:
            return None
        entry = find_entry(entry_id)
        if entry["is_private"] and privacy_mode():
            abort(403, description="请先关闭隐私模式，再编辑这个时刻。")
        return entry

    def moment_location(person_id):
        if person_id is None:
            return url_for("recent_kindness")
        return url_for("person_detail", person_id=person_id)

    def parse_score(value, label, errors):
        if not value:
            return None
        if re.fullmatch(r"\+?[0-9]{1,19}", value) and MIN_SCORE <= int(value) <= MAX_SCORE:
            return int(value)
        errors.append(f"{label}请填写有效的正整数，或留空。")
        return None

    def posted_moment(entry):
        data = request.form
        errors = []
        form = {key: data.get(key, "").strip() for key in ("date", "title", "description", "solo_score")}
        if "privacy_field" in data or "is_private" in data:
            form["is_private"] = data.get("is_private") == "1"
        else:
            form["is_private"] = entry["is_private"] if entry else False
        modern = "participants_marker" in data or "participant_name" in data
        if modern:
            names = data.getlist("participant_name")
            scores = data.getlist("participant_score")
            notes = data.getlist("participant_note")
            if (scores and len(scores) != len(names)) or (notes and len(notes) != len(names)):
                errors.append("在场人物的资料不完整，请检查后再保存。")
            form["participants"] = [
                {"name": name.strip(), "score": score.strip(), "note": note.strip()}
                for name, score, note in zip_longest(names, scores, notes, fillvalue="")
            ]
        else:
            # Older open form pages send one score and can edit one person only.
            score = data.get("score", "").strip()
            if not score:
                errors.append("请重新打开记录表单，再保存这一刻。")
            if entry:
                form["title"] = entry["title"]
                form["participants"] = [dict(p, score=score) for p in entry["participants"]]
                if len(form["participants"]) > 1:
                    errors.append("请重新打开这条多人记录，再修改每个人的感受。")
            else:
                name = data.get("new_name", "").strip()
                person_id = data.get("person_id", "").strip()
                if person_id:
                    person = None
                    if re.fullmatch(r"[0-9]{1,19}", person_id) and int(person_id) <= MAX_SCORE:
                        person = get_db().execute("SELECT name FROM persons WHERE id=?", (int(person_id),)).fetchone()
                    if person is None or person["name"] != name:
                        errors.append("请选择有效的已有姓名，或输入一个新姓名。")
                form["participants"] = [{"name": name, "score": score, "note": ""}] if name else []
            form["solo_score"] = "" if form["participants"] else score

        if parse_record_date(form["date"]) is None:
            errors.append("请选择有效的记录日期。")
        if not form["description"] or len(form["description"]) > 10000 or "\x00" in form["description"]:
            errors.append("请填写 1 到 10000 个字符的描述。")
        if len(form["title"]) > 100 or any(unicodedata.category(c) == "Cc" for c in form["title"]):
            errors.append("标题最多 100 个字符，请写在一行内。")
        participants, seen = [], set()
        for row, participant in enumerate(form["participants"], start=1):
            name, value, note = (participant[k] for k in ("name", "score", "note"))
            if not (name or value or note):
                continue
            key = name_key(name)
            if not key or len(name) > 100 or any(unicodedata.category(c).startswith("C") for c in name):
                errors.append(f"请为第 {row} 位在场人物填写 1 到 100 个有效字符的姓名。")
            elif key in seen:
                errors.append(f"“{name}”已在这个时刻中，请合并同一个人的资料。")
            seen.add(key)
            if len(note) > 10000 or "\x00" in note:
                errors.append(f"第 {row} 位人物的感受最多 10000 个字符，且不能包含空字符。")
            participants.append(dict(name=name, score=parse_score(value, f"第 {row} 位人物带给你的幸福感", errors), note=note))
        solo_score = None if participants else parse_score(form["solo_score"], "独处时的幸福感", errors)
        return form, participants, solo_score, modern, errors

    def record_form(entry_id=None):
        db = get_db()
        edit_token = None
        conflict = False
        if request.method == "POST":
            with db:
                db.execute("BEGIN IMMEDIATE")
                entry = editable_entry(entry_id)
                form, participants, solo_score, modern, errors = posted_moment(entry)
                if entry:
                    current_token = entry_version(entry)
                    edit_token = request.form.get("edit_token", current_token)
                    conflict = edit_token != current_token
                    if conflict:
                        errors.append("这条记录已在另一个页面更新。你刚写的内容还在这里，请打开最新记录对照补记。")
                if not errors:
                    saved_id, people, reused = save_entry(db, form, participants, solo_score, entry_id)
            if not errors:
                if not modern and not entry and reused and not request.form.get("person_id"):
                    flash(f'姓名“{reused[0]}”已存在，本次记录已保存到该人的名下。', "warning")
                else:
                    flash("记录已更新。" if entry else "记录已保存。", "success")
                if modern:
                    return redirect(url_for("event_detail", entry_id=saved_id), code=303)
                return redirect(moment_location(people[0] if len(people) == 1 else None), code=303)
        else:
            errors = []
            entry = editable_entry(entry_id)
            if entry:
                edit_token = entry_version(entry)
                form = {key: entry[key] for key in ("date", "description", "title", "is_private")}
                form["solo_score"] = entry["solo_score"] or ""
                form["participants"] = [dict(p, score=p["score"] or "") for p in entry["participants"]]
            else:
                initial_date = parse_record_date(request.args.get("date", "")) or date.today()
                form = dict(date=initial_date.isoformat(), description="", title="", solo_score="", participants=[], is_private=False)
                person_id = request.args.get("person_id", "")
                if re.fullmatch(r"[0-9]{1,19}", person_id) and int(person_id) <= MAX_SCORE:
                    person = db.execute("SELECT id,name FROM persons WHERE id=?", (int(person_id),)).fetchone()
                    if person:
                        form["participants"].append(dict(person, score="", note=""))
        status = 409 if conflict else 400 if errors else 200
        form["participants"] = [p for p in form["participants"] if p["name"] or p["score"] or p["note"]]
        ranges = feeling_ranges()
        warmth_scale = ranges[-2][0] if len(ranges) > 1 else 10
        return render_template("entry_form.html", mode="edit" if entry else "create", entry=entry, form=form,
                               all_people=all_people(), today=date.today().isoformat(), errors=errors,
                               warmth_scale=warmth_scale,
                               edit_token=edit_token, conflict=conflict), status

    @app.get("/")
    def index():
        db = get_db()
        today = date.today()
        stats = {
            "entry_count": db.execute("SELECT COUNT(*) FROM entries").fetchone()[0],
            "person_count": db.execute("SELECT COUNT(*) FROM persons").fetchone()[0],
            "total_score": sum(row[0] for row in db.execute("""
                SELECT solo_score FROM entries WHERE solo_score IS NOT NULL AND NOT EXISTS
                    (SELECT 1 FROM entry_participants WHERE entry_id=entries.id)
                UNION ALL SELECT score FROM entry_participants WHERE score IS NOT NULL
            """)),
        }
        reflection = DAILY_REFLECTIONS[today.toordinal() % len(DAILY_REFLECTIONS)]
        return render_template("home.html", stats=stats, today=today.isoformat(), daily_reflection=reflection)

    @app.post("/privacy")
    def set_privacy():
        value = request.form.get("mode")
        if value not in ("on", "off"):
            abort(400)
        if value == "off":
            session["show_private"] = privacy_session
        else:
            session.pop("show_private", None)
            flash("隐私模式已开启。", "privacy-locked")
        target = request.form.get("return_to", "")
        if not target.startswith("/") or target.startswith("//") or "\\" in target or any(ord(c) < 32 for c in target):
            target = url_for("index")
        try:
            parsed = urlsplit(target)
            endpoint, values = app.url_map.bind_to_environ(request.environ).match(parsed.path, method="GET")
        except (HTTPException, ValueError):
            return redirect(url_for("index"), code=303)
        if endpoint in {"static", "backup", "export_json", "export_csv", "person_diary_pdf"}:
            return redirect(url_for("index"), code=303)
        if value == "on" and endpoint in {"edit_entry", "delete_entry"}:
            return redirect(url_for("event_detail", entry_id=values["entry_id"]), code=303)
        target = url_for(endpoint, **values)
        if parsed.query:
            target += "?" + parsed.query
        return redirect(target, code=303)

    @app.route("/settings/feelings", methods=["GET", "POST"])
    def feeling_settings():
        if request.method == "GET":
            return render_template("feeling_settings.html", ranges=feeling_ranges())

        ceilings = request.form.getlist("ceiling")
        labels = [label.strip() for label in request.form.getlist("label")]
        if len(labels) != len(ceilings) + 1:
            abort(400)
        previous = 0
        for ceiling in ceilings:
            if not re.fullmatch(r"[0-9]{1,19}", ceiling) or not previous < int(ceiling) <= MAX_SCORE:
                return render_template(
                    "feeling_settings.html", ranges=list(zip([*ceilings, None], labels)),
                    error="每段的上限须为正整数，并且比上一段更大。",
                ), 400
            previous = int(ceiling)
        if any(not 1 <= len(label) <= 40 or any(unicodedata.category(c) == "Cc" for c in label) for label in labels):
            return render_template(
                "feeling_settings.html", ranges=list(zip([*ceilings, None], labels)),
                error="请为每段填写一行感受描述，最多 40 个字符。",
            ), 400
        ranges = list(zip([*(int(ceiling) for ceiling in ceilings), None], labels))
        db = get_db()
        with db:
            db.execute("""INSERT INTO feeling_settings(id, ranges) VALUES (1, ?)
                        ON CONFLICT(id) DO UPDATE SET ranges=excluded.ranges""",
                       (json.dumps(ranges, ensure_ascii=False),))
        flash("幸福感区间已保存。", "success")
        return redirect(url_for("feeling_settings"), code=303)

    @app.get("/dashboard")
    def dashboard():
        legacy_calendar_args = {
            key: request.args[key]
            for key in ("view", "date", "day")
            if request.args.get(key)
        }
        if legacy_calendar_args:
            return redirect(url_for("calendar_page", **legacy_calendar_args))
        db = get_db()
        query = request.args.get("q", "").strip()
        dashboard = dashboard_data(db, date.today(), privacy_mode(), feeling_ranges())
        if query:
            search_key = name_key(query)
            dashboard["people"] = [p for p in dashboard["people"] if search_key in p["name_key"]]
        return render_template("dashboard.html", **dashboard, today=date.today().isoformat(), q=query)

    @app.get("/calendar")
    def calendar_page():
        db = get_db()
        view, anchor = calendar_selection()
        selected_day = selected_calendar_day()
        return render_template(
            "calendar_page.html",
            calendar=calendar_data(db, view, anchor, endpoint="calendar_page"),
            selected_day=selected_day.isoformat() if selected_day else None,
            day_entries=entries_for_day(db, selected_day, private_mode=privacy_mode(), ranges=feeling_ranges()),
            today=date.today().isoformat(),
        )

    @app.get("/dashboard/people")
    def people_directory():
        db = get_db()
        people = [dict(person) for person in db.execute(
            "SELECT id, name FROM persons ORDER BY name_key"
        )]
        by_id = {person["id"]: person for person in people}
        for person in people:
            person["entries"] = []
        for entry in visible_entries():
            for guest in entry["participants"]:
                by_id[guest["id"]]["entries"].append({
                    "id": entry["id"], "date": entry["date"], "display_title": entry["display_title"],
                    "score": guest["score"], "description": guest["note"] or entry["description"],
                    "feeling": guest.get("feeling", ""),
                    "is_hidden": entry.get("is_hidden", False),
                })
        return render_template("people.html", people=people)

    @app.get("/insights")
    def insights():
        return redirect(url_for("dashboard", _anchor="data-overview"))

    @app.get("/insights/share")
    def insight_share():
        db = get_db()
        return render_template(
            "insight_share.html", chart_slices=build_chart(people_totals(db, privacy_mode())),
        )

    @app.get("/insights/words")
    def happiness_words():
        selected = request.args.get("word", "").strip()
        words, entries = word_cloud(visible_entries(), selected)
        total = len(entries)
        page, pages, offset = pagination(total, request.args.get("page"))
        matches = [matching_passages(e, selected) for e in entries[offset:offset + PAGE_SIZE]]
        return render_template("happiness_words.html", cloud_words=words,
                               cloud_reflection=CLOUD_REFLECTIONS[date.today().weekday()],
                               selected_word=selected, matches=matches, total=total,
                               page=page, pages=pages, pager_args={"word": selected})

    @app.get("/insights/highest")
    def insight_highest():
        db = get_db()
        ordered = highest_entries_data(load_entries(db))
        total = len(ordered)
        page, pages, offset = pagination(total, request.args.get("page", "1"))
        entries = [entry_for_display(entry, privacy_mode(), feeling_ranges()) for entry in ordered[offset:offset + PAGE_SIZE]]
        return render_template(
            "insight_highest.html", entries=entries, total=total, page=page, pages=pages,
        )

    @app.get("/leaderboard")
    def leaderboard():
        db = get_db()
        total = db.execute("SELECT COUNT(*) FROM persons").fetchone()[0]
        page, pages, offset = pagination(total, request.args.get("page", "1"))
        ranking = people_totals(db, privacy_mode(), for_ranking=True)[offset:offset + PAGE_SIZE]
        return render_template(
            "leaderboard.html", ranking=ranking, total=total, page=page, pages=pages,
        )

    @app.get("/recent")
    def recent_kindness():
        db = get_db()
        query = request.args.get("q", "").strip()
        add_people = request.args.get("add_people") == "1"
        if query:
            key = name_key(query)
            matches = [e for e in visible_entries() if any(key in name_key(value) for value in (
                e["display_title"], e["date"], e["description"], *(p["name"] for p in e["participants"]),
            ))]
            total = len(matches)
        else:
            total = db.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        page, pages, offset = pagination(total, request.args.get("page", "1"))
        entries = matches[offset:offset + PAGE_SIZE] if query else visible_entries(limit=PAGE_SIZE, offset=offset)
        return render_template(
            "recent.html", entries=entries, total=total, page=page, pages=pages,
            q=query, add_people=add_people, pager_args={"q": query or None, "add_people": 1 if add_people else None},
        )

    @app.route("/entries/new", methods=["GET", "POST"])
    def new_entry():
        return record_form()

    @app.get("/people/<int:person_id>")
    def person_detail(person_id):
        person = find_person(person_id)
        view, anchor = calendar_selection()
        db = get_db()
        contributions = db.execute(
            """SELECT CASE WHEN ? AND e.is_private THEN NULL ELSE a.score END AS score,
                      CASE WHEN ? AND e.is_private THEN '' ELSE a.note END AS note
               FROM entry_participants a JOIN entries e ON e.id=a.entry_id WHERE a.person_id=?""",
            (privacy_mode(), privacy_mode(), person_id),
        ).fetchall()
        terms = Counter()
        for row in contributions:
            words = feeling_terms(row["note"])
            if not words and row["score"]:
                label = current_feeling(row["score"])
                words = feeling_terms(label) or [label]
            terms.update(words)
        summary = {
            "entry_count": len(contributions),
            "total_score": sum(row["score"] or 0 for row in contributions),
            "feeling_count": sum(recorded_feeling(row) for row in contributions),
            "feelings": sorted(terms.items(), key=lambda item: (-item[1], item[0]))[:8],
        }
        page, pages, offset = pagination(summary["entry_count"], request.args.get("page"))
        entries = visible_contributions(person_id, limit=PAGE_SIZE, offset=offset)
        selected_day = selected_calendar_day()
        return render_template(
            "person.html", person=person, entries=entries, summary=summary, page=page, pages=pages,
            pager_args={"person_id": person_id, "view": view, "date": anchor.isoformat(),
                        "day": selected_day.isoformat() if selected_day else None, "_anchor": "entries-heading"},
            today=date.today().isoformat(), selected_day=selected_day.isoformat() if selected_day else None,
            day_entries=entries_for_day(db, selected_day, person_id, private_mode=privacy_mode(), ranges=feeling_ranges()),
            calendar=calendar_data(db, view, anchor, endpoint="person_detail", person_id=person_id),
        )

    def find_person(person_id):
        if person_id > MAX_SCORE:
            abort(404)
        person = get_db().execute("SELECT id, name FROM persons WHERE id=?", (person_id,)).fetchone()
        if person is None:
            abort(404)
        return person

    @app.get("/people/<int:person_id>/diary.pdf")
    def person_diary_pdf(person_id):
        from journal_pdf import ChineseFontUnavailable, render_person_diary

        person = find_person(person_id)
        entries = visible_contributions(person_id, mask=False)
        # The PDF is self-contained, so release the read transaction before rendering.
        ranges = feeling_ranges()
        get_db().rollback()
        try:
            payload = render_person_diary(person["name"], entries, feeling_ranges=ranges)
        except ChineseFontUnavailable:
            return render_template(
                "error.html", code=503, message="导出 PDF 需要可嵌入的中文字体。请安装中文 TrueType 字体，或设置 HAPPINESS_PDF_FONT 指向字体文件。",
            ), 503
        safe_name = re.sub(r'[\\/:*?"<>|]', "_", person["name"])[:60]
        return send_file(payload, mimetype="application/pdf", as_attachment=True,
                         download_name=f"{safe_name}的幸福日记.pdf")

    @app.route("/entries/<int:entry_id>/edit", methods=["GET", "POST"])
    def edit_entry(entry_id):
        return record_form(entry_id)

    @app.route("/entries/<int:entry_id>/delete", methods=["GET", "POST"])
    def delete_entry(entry_id):
        if request.method == "POST":
            db = get_db()
            with db:
                db.execute("BEGIN IMMEDIATE")
                entry = find_entry(entry_id)
                if privacy_mode() and entry["is_private"]:
                    abort(403, description="请先关闭隐私模式，再删除这个时刻。")
                db.execute("DELETE FROM entries WHERE id=?", (entry_id,))
            flash("记录已删除。", "success")
            return redirect(moment_location(entry["person_id"]), code=303)
        entry = find_entry(entry_id)
        if privacy_mode() and entry["is_private"]:
            abort(403, description="请先关闭隐私模式，再删除这个时刻。")
        return render_template("delete_entry.html", entry=entry)

    @app.post("/entries/<int:entry_id>/privacy")
    def set_event_privacy(entry_id):
        value = request.form.get("is_private")
        if value not in ("0", "1"):
            abort(400)
        db = get_db()
        with db:
            db.execute("BEGIN IMMEDIATE")
            entry = find_entry(entry_id)
            if privacy_mode() and entry["is_private"] and value == "0":
                abort(403, description="请先关闭隐私模式，再取消这条记录的私密标记。")
            db.execute("UPDATE entries SET is_private=? WHERE id=?", (int(value), entry_id))
        return redirect(url_for("event_detail", entry_id=entry_id), code=303)

    @app.get("/backup")
    def backup():
        db = get_db()
        if privacy_mode() and db.execute("SELECT 1 FROM entries WHERE is_private LIMIT 1").fetchone():
            abort(403, description="完整数据库备份包含私密正文。请先关闭隐私模式，再下载备份。")
        # SQLite's backup API produces a consistent snapshot even during writes.
        with tempfile.TemporaryDirectory(prefix="kindness-backup-") as directory:
            path = Path(directory) / "kindness.sqlite3"
            destination = sqlite3.connect(path)
            try:
                db.backup(destination)
            finally:
                destination.close()
            payload = io.BytesIO(path.read_bytes())
        return send_file(
            payload, mimetype="application/vnd.sqlite3", as_attachment=True,
            download_name=f"kindness-{datetime.now():%Y%m%d-%H%M%S}.sqlite3",
        )

    @app.get("/entries/<int:entry_id>")
    def event_detail(entry_id):
        return render_template("event.html", entry=entry_for_display(find_entry(entry_id), privacy_mode(), feeling_ranges()))

    @app.get("/network")
    def network():
        db = get_db()
        mask_names = privacy_mode()
        entries = visible_entries()
        people = people_totals(db, mask_names)
        names_pattern = None
        if mask_names and people:
            names = {unicodedata.normalize("NFKC", p["name"]) for p in people}
            joined = "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
            names_pattern = re.compile(r"(?:和|跟|与)?(?:" + joined + r")的?", re.IGNORECASE)

        def without_names(text):
            return names_pattern.sub("", unicodedata.normalize("NFKC", text)).strip(" 、，·") if names_pattern else text

        def graph_title(entry):
            if not mask_names:
                return entry["display_title"]
            if entry.get("is_hidden"):
                return "私密时刻"
            proposed = display_title(without_names(entry["title"]), without_names(entry["description"]))
            return without_names(proposed) or "幸福时刻"

        graph = {
            "show_values": not mask_names,
            "hide_names": mask_names,
            "events": [{
                "id": str(e["id"]), "title": graph_title(e), "date": e["date"],
                "score": str(e["score"]) if e["score"] is not None else None,
                "feeling": without_names(e["feeling"] if e.get("is_hidden") else current_feeling(e["score"])),
                "hidden": e.get("is_hidden", False), "url": url_for("event_detail", entry_id=e["id"]),
                "participants": [{"id": str(p["id"]), "score": str(p["score"]) if p["score"] is not None else None,
                                  "feeling": without_names(p["feeling"] if e.get("is_hidden") else current_feeling(p["score"]))}
                                 for p in e["participants"]],
            } for e in entries],
            "people": [{
                "id": str(p["id"]), "name": "" if mask_names else p["name"], "score": str(p["total_score"]),
                "url": None if mask_names else url_for("person_detail", person_id=p["id"]),
            } for p in people if p["entry_count"]],
        }
        return render_template("network.html", graph=graph)

    @app.get("/export.json")
    def export_json():
        db = get_db()
        people = [dict(row) for row in db.execute("SELECT id, name FROM persons ORDER BY id")]
        entries = sorted(visible_entries(), key=lambda entry: entry["id"])
        response = jsonify(schema_version=SCHEMA_VERSION, exported_at=datetime.now().isoformat(timespec="seconds"), persons=people, entries=entries)
        response.headers["Content-Disposition"] = 'attachment; filename="kindness.json"'
        return response

    @app.get("/export.csv")
    def export_csv():
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(["date", "name", "score", "description", "entry_id", "title", "event_score", "participant_note", "is_private"])

        def spreadsheet_text(value):
            # Keep exported text from becoming a spreadsheet formula.
            if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
                return "'" + value
            return value

        entries = sorted(visible_entries(), key=lambda entry: entry["id"])
        for entry in entries:
            for person in entry["participants"] or [{"name": "", "score": entry["solo_score"], "note": ""}]:
                writer.writerow([
                    entry["date"], spreadsheet_text(person["name"]), person["score"],
                    spreadsheet_text(entry["description"]), entry["id"], spreadsheet_text(entry["display_title"]),
                    entry["score"], spreadsheet_text(person["note"]), int(entry["is_private"]),
                ])
        return send_file(
            io.BytesIO(output.getvalue().encode("utf-8-sig")),
            mimetype="text/csv; charset=utf-8", as_attachment=True, download_name="kindness.csv",
        )

    return app


def main():
    parser = argparse.ArgumentParser(description="Local happiness journal / 幸福日记")
    parser.add_argument(
        "--port", type=int, default=None,
        help="Use this exact local port; default startup prefers 5000 and selects an available port if needed",
    )
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically open a browser")
    args = parser.parse_args()
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    app = create_app()
    preferred_port = args.port if args.port is not None else 5000
    try:
        server, selected_port = create_local_server(
            app, preferred_port, allow_fallback=args.port is None,
        )
    except OSError as error:
        raise SystemExit(
            f"Could not bind to 127.0.0.1:{preferred_port}: {error}. "
            "Choose another available port with --port, for example --port 5100."
        ) from error
    url = f"http://127.0.0.1:{selected_port}"
    print(f"Happiness journal: {url}\nData: {app.config['DATABASE']}\nPress Ctrl+C to stop.")
    if selected_port != preferred_port:
        print(f"Port {preferred_port} is unavailable; using the available port {selected_port}.")
    if not args.no_browser:
        timer = threading.Timer(0.5, webbrowser.open, args=(url,))
        timer.daemon = True
        timer.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
