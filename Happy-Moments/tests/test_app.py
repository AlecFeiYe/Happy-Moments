"""Behavior tests use isolated temporary databases; no personal data is touched."""

import csv
from contextlib import closing, redirect_stderr
from datetime import date, timedelta
from html.parser import HTMLParser
import io
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from flask import template_rendered
from app import create_app, default_data_dir, LocalOnlyServer


class PersonOptionsParser(HTMLParser):
    """Read the person picker inputs and its source options."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.inputs = {}
        self.options = []

    def handle_starttag(self, tag, attributes):
        attributes = dict(attributes)
        if tag == "input" and attributes.get("name") == "participant_name":
            self.inputs.setdefault(attributes["name"], []).append(attributes)
        elif tag == "option" and "data-id" in attributes:
            self.options.append((attributes["data-id"], attributes["value"]))


class KindnessDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.database = Path(self.temp_dir.name) / "kindness.sqlite3"
        self.config = {
            "TESTING": True,
            "SECRET_KEY": "isolated-test-secret",
            "DATABASE": str(self.database),
        }
        self.app = create_app(self.config)
        self.client = self.app.test_client()

    def test_windows_bundle_keeps_data_outside_program_files(self):
        program = Path(self.temp_dir.name) / "program"
        legacy = program / "data"
        legacy.mkdir(parents=True)
        (legacy / "kindness.sqlite3").touch()
        user_data = Path(self.temp_dir.name) / "profile"
        custom = user_data / "custom"
        with patch("app.BASE_DIR", program), patch("app.sys.platform", "win32"):
            with patch.dict("app.os.environ", {"LOCALAPPDATA": str(user_data), "KINDNESS_DATA_DIR": ""}):
                with patch("app.sys.frozen", False, create=True):
                    self.assertEqual(default_data_dir(), legacy)
                with patch("app.sys.frozen", True, create=True):
                    self.assertEqual(default_data_dir(), user_data / "HappyMoments")
                    with patch.dict("app.os.environ", {"KINDNESS_DATA_DIR": str(custom)}):
                        self.assertEqual(default_data_dir(), custom)

    def rows(self, table):
        self.assertIn(table, {"persons", "entries"})
        with closing(sqlite3.connect(self.database)) as connection:
            connection.row_factory = sqlite3.Row
            if table == "entries":
                from journal_store import load_entries
                return sorted(load_entries(connection), key=lambda entry: entry["id"])
            return [dict(row) for row in connection.execute(f"SELECT * FROM {table} ORDER BY id")]

    def person_picker(self, response):
        parser = PersonOptionsParser()
        parser.feed(response.get_data(as_text=True))
        parser.close()
        return parser.inputs.get("participant_name", []), parser.options

    def rendered_context(self, path="/dashboard"):
        contexts = []

        def capture(_sender, template, context, **_extra):
            contexts.append(context)

        with template_rendered.connected_to(capture, self.app):
            response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(contexts), 1)
        return contexts[0]

    def seed_records(self, records):
        """Seed historical records as (person name, date, score, description)."""
        with closing(sqlite3.connect(self.database)) as connection, connection:
            for name, record_date, score, description in records:
                connection.execute("INSERT INTO persons(name, name_key) VALUES (?, ?) ON CONFLICT(name_key) DO NOTHING", (name, name.casefold()))
                person_id = connection.execute("SELECT id FROM persons WHERE name_key=?", (name.casefold(),)).fetchone()[0]
                entry_id = connection.execute("INSERT INTO entries(date,description) VALUES (?,?)", (record_date, description)).lastrowid
                connection.execute("INSERT INTO entry_participants(entry_id,person_id,score,position) VALUES (?,?,?,0)", (entry_id, person_id, score))

    def legacy_database(self, scores, version=1):
        path = Path(self.temp_dir.name) / "legacy.sqlite3"
        minimum, maximum = (-2**31, 2**31 - 1) if version == 1 else (1, 2**63 - 1)
        with closing(sqlite3.connect(path)) as connection:
            connection.executescript(f"""
                CREATE TABLE persons (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 100),
                    name_key TEXT NOT NULL UNIQUE
                );
                CREATE TABLE entries (
                    id INTEGER PRIMARY KEY,
                    person_id INTEGER NOT NULL REFERENCES persons(id),
                    date TEXT NOT NULL CHECK(length(date) = 10),
                    score INTEGER NOT NULL CHECK(typeof(score) = 'integer' AND score BETWEEN {minimum} AND {maximum}),
                    description TEXT NOT NULL CHECK(length(description) BETWEEN 1 AND 10000)
                );
                CREATE INDEX entries_person_date ON entries(person_id, date DESC, id DESC);
                PRAGMA user_version = {version};
                INSERT INTO persons VALUES (7, 'Alice', 'alice');
            """)
            with connection:
                for record_id, score in enumerate(scores, start=15):
                    connection.execute("INSERT INTO entries VALUES (?, 7, '2024-01-02', ?, 'Original record')", (record_id, score))
        return path

    def token(self):
        response = self.client.get("/entries/new")
        self.assertEqual(response.status_code, 200)
        with self.client.session_transaction() as session:
            return session["csrf_token"]

    def post(self, path="/entries/new", **fields):
        fields.setdefault("csrf_token", self.token())
        if path == "/entries/new":
            fields.setdefault("date", date.today().isoformat())
        return self.client.post(path, data=fields, follow_redirects=True)

    def add(self, name="Alice", score="2", description="Helped carry groceries", **extra):
        fields = {
            "person_id": "",
            "new_name": name,
            "score": score,
            "description": description,
        }
        fields.update(extra)
        return self.post(**fields)

    def test_new_name_and_automatic_date(self):
        form = self.rendered_context("/entries/new")["form"]
        self.assertEqual(form["date"], date.today().isoformat())
        response = self.add(name="  Alice  ", description="  Enjoyed the walk  ", date=form["date"])
        self.assertEqual(response.status_code, 200)
        person = self.rows("persons")[0]
        entry = self.rows("entries")[0]
        self.assertEqual(person["name"], "Alice")
        self.assertEqual(entry["person_id"], person["id"])
        self.assertEqual(entry["date"], date.today().isoformat())
        self.assertEqual(entry["score"], 2)
        self.assertIsInstance(entry["score"], int)
        self.assertEqual(entry["description"], "Enjoyed the walk")

    def test_existing_person_picker_and_logical_person_pages(self):
        self.add("Alice")
        alice = self.rows("persons")[0]
        self.add("Bob", description="Bob-only description")
        form = self.client.get("/entries/new").get_data(as_text=True)
        self.assertIn("Alice", form)
        self.assertIn("Bob", form)
        response = self.post(person_id=str(alice["id"]), new_name="Alice", score="3", description="Alice-only description")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.rows("persons")), 2)
        alice_entries = [entry for entry in self.rows("entries") if entry["person_id"] == alice["id"]]
        self.assertEqual(len(alice_entries), 2)
        self.assertEqual(alice_entries[-1]["score"], 3)
        page = self.client.get(f"/people/{alice['id']}")
        self.assertEqual(page.status_code, 200)
        text = page.get_data(as_text=True)
        self.assertIn("Alice-only description", text)
        self.assertNotIn("Bob-only description", text)
        board = self.client.get("/dashboard")
        self.assertEqual(board.status_code, 200)
        self.assertIn("Alice", board.get_data(as_text=True))
        self.assertIn("Bob", board.get_data(as_text=True))

    def test_empty_directory_renders_optional_person_fields(self):
        response = self.client.get("/entries/new")
        self.assertEqual(response.status_code, 200)
        inputs, options = self.person_picker(response)
        self.assertTrue(inputs)
        self.assertTrue(all("required" not in field and not field.get("value") for field in inputs))
        self.assertEqual(options, [])
        self.assertIn("和谁一起？", response.get_data(as_text=True))

    def test_happiness_branding_and_dashboard_order(self):
        home = self.client.get("/").get_data(as_text=True)
        self.assertIn("今天，有没有一个想记住的幸福时刻？", home)
        self.assertIn("记下这一刻", home)
        form = self.client.get("/entries/new").get_data(as_text=True)
        self.assertIn("幸福感", form)
        self.assertIn('name="participant_score"', form)
        self.assertIn('inputmode="numeric"', form)
        self.assertNotIn('name="solo_score"', form)
        self.assertRegex(form, r'<input[^>]*name="title"[^>]*placeholder="给这一刻起个名字"')
        participant_section = form.split('id="participants"', 1)[1].split('</section>', 1)[0]
        self.assertIn('data-solitude>', participant_section)
        self.assertIn("独处时刻", participant_section)
        self.assertIn('aria-controls="participant-rules"', participant_section)
        self.assertIn("添加在场的人", participant_section)
        self.assertNotIn("给已有时刻补记人物", participant_section)
        actions = form.split('class="form-actions journal-actions"', 1)[1].split("</form>", 1)[0]
        for label in ("保存这一刻", "取消", "设为私密时刻"):
            self.assertIn(label, actions)
        self.assertIn('href="/recent?add_people=1">给已有时刻补记人物</a>', actions)
        board = self.client.get("/dashboard").get_data(as_text=True)
        panels = ["insight-ranking-heading", "insight-share-heading", "insight-recent-heading", "insight-highest-heading", "people-heading"]
        self.assertEqual([board.index(panel) for panel in panels], sorted(board.index(panel) for panel in panels))
        self.assertNotIn('id="period-heading"', board)

    def test_dashboard_ranking_link_opens_the_complete_ranking(self):
        self.seed_records([
            (f"人物{score}", "2025-05-18", score, "一起散步。") for score in range(1, 7)
        ])
        board = self.client.get("/dashboard").text
        ranking = board.split('aria-labelledby="insight-ranking-heading"', 1)[1].split("</section>", 1)[0]
        self.assertIn('href="/leaderboard" aria-label="展开全部 · 幸福感排名"', ranking)
        self.assertNotIn("人物1", ranking)
        full = self.client.get("/leaderboard").text
        self.assertIn("<h1>幸福感排名</h1>", full)
        self.assertIn('href="/dashboard#data-overview"', full)
        self.assertIn("人物1", full)

    def test_home_reflection_is_stable_for_a_day_and_changes_the_next_day(self):
        first_day = date(2026, 12, 2)
        with patch("app.date") as app_date:
            app_date.today.return_value = first_day
            first = self.rendered_context("/")
            self.assertEqual(self.rendered_context("/")["daily_reflection"], first["daily_reflection"])
            app_date.today.return_value = first_day + timedelta(days=1)
            next_day = self.rendered_context("/")
        self.assertEqual(next_day["today"], "2026-12-03")
        self.assertNotEqual(next_day["daily_reflection"], first["daily_reflection"])

    def test_moment_without_person_appears_in_the_dashboard_and_calendar(self):
        record_date = date.today().isoformat()
        description = "回家路上看到了晚霞"
        self.add("Alice", score="2", date=record_date, description="一起吃晚饭")
        response = self.add("  ", score="7", date=record_date, description=description)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.request.path, "/recent")
        people = self.rows("persons")
        self.assertEqual([person["name"] for person in people], ["Alice"])
        moment = self.rows("entries")[-1]
        self.assertIsNone(moment["person_id"])
        self.assertEqual(moment["score"], 7)

        context = self.rendered_context()
        self.assertEqual(context["stats"], {"person_count": 1, "entry_count": 2, "total_score": 9})
        self.assertEqual(context["period_counts"]["week"], 2)
        self.assertEqual(context["ranking"][0]["total_score"], 2)
        self.assertEqual([person["name"] for person in context["chart_slices"]], ["Alice"])
        for path in ("/dashboard", "/recent", "/insights/highest", f"/calendar?date={record_date}&day={record_date}"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertIn(description, response.get_data(as_text=True))
        for path in ("/dashboard/people", f"/people/{people[0]['id']}"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn(description, response.get_data(as_text=True))

    def test_moment_without_person_can_be_edited_and_deleted(self):
        self.add("", date="2024-01-02", description="阳光很好")
        entry_id = self.rows("entries")[0]["id"]
        edit_url = f"/entries/{entry_id}/edit"
        delete_url = f"/entries/{entry_id}/delete"

        self.assertEqual(self.client.get(edit_url).status_code, 200)
        changed_description = "散步时晒到了太阳"
        edited = self.post(edit_url, date="2024-01-03", score="8", description=changed_description)
        self.assertEqual(edited.status_code, 200)
        self.assertIn(changed_description, edited.get_data(as_text=True))
        self.assertEqual(self.rows("entries")[0]["date"], "2024-01-03")
        self.assertIsNone(self.rows("entries")[0]["person_id"])

        self.assertEqual(self.client.get(delete_url).status_code, 200)
        self.assertEqual(len(self.rows("entries")), 1)
        self.assertEqual(self.post(delete_url).status_code, 200)
        self.assertEqual(self.rows("entries"), [])

    def test_picker_lists_every_person_once_with_correct_id_and_name(self):
        self.seed_records([
            (name, "2024-01-01", 1, "Existing record")
            for name in ("张三", "Alice & Bob", "Chris <D>", "O'Neil")
        ])
        response = self.client.get("/entries/new")
        self.assertEqual(response.status_code, 200)
        _, options = self.person_picker(response)
        expected = {str(person["id"]): person["name"] for person in self.rows("persons")}
        self.assertEqual(len(options), len(expected))
        self.assertEqual(dict(options), expected)

    def test_person_query_parameter_prefills_matching_person(self):
        self.seed_records([
            ("Alice", "2024-01-01", 1, "Alice record"),
            ("Bob", "2024-01-02", 1, "Bob record"),
        ])
        person_id = str(self.rows("persons")[-1]["id"])
        response = self.client.get("/entries/new", query_string={"person_id": person_id})
        self.assertEqual(response.status_code, 200)
        inputs, options = self.person_picker(response)
        self.assertIn("Bob", [field.get("value") for field in inputs])
        self.assertEqual(dict(options)[person_id], "Bob")

    def test_invalid_entry_preserves_selected_person_and_all_options(self):
        self.seed_records([
            ("Alice", "2024-01-01", 1, "Alice record"),
            ("Bob", "2024-01-02", 1, "Bob record"),
        ])
        people = self.rows("persons")
        person_id = str(people[-1]["id"])
        original_entries = self.rows("entries")
        response = self.post(person_id=person_id, new_name="Bob", score="0", description="Keep my selection")
        self.assertEqual(response.status_code, 400)
        inputs, options = self.person_picker(response)
        self.assertIn("Bob", [field.get("value") for field in inputs])
        self.assertEqual(dict(options), {str(person["id"]): person["name"] for person in people})
        self.assertEqual(len(options), len(people))
        self.assertEqual(self.rows("entries"), original_entries)

    def test_duplicate_name_reuses_person_with_warning(self):
        self.add("Alice")
        self.add("  ＡLICE  ", description="A second act")
        self.assertEqual(len(self.rows("persons")), 1)
        entries = self.rows("entries")
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["person_id"], entries[1]["person_id"])
        # Keep redirects unconsumed so the duplicate warning can be checked directly.
        response = self.client.post("/entries/new", data={
            "csrf_token": self.token(), "person_id": "", "new_name": "alice",
            "score": "1", "description": "A third act", "date": date.today().isoformat(),
        })
        self.assertIn(response.status_code, (302, 303))
        with self.client.session_transaction() as session:
            flashes = session.get("_flashes", [])
            self.assertTrue(any(category == "warning" for category, _message in flashes), "Duplicate names should produce a visible warning")
        self.assertEqual(len(self.rows("persons")), 1)
        self.assertEqual(len(self.rows("entries")), 3)

    def test_invalid_scores_do_not_save_or_create_person(self):
        for score in ("", "0", "-1", "-2147483649", "1.5", "abc", "1e3", "9223372036854775808"):
            with self.subTest(score=score):
                response = self.add(name="Invalid score", score=score)
                self.assertIn(response.status_code, (200, 400, 422))
                self.assertEqual(self.rows("persons"), [])
                self.assertEqual(self.rows("entries"), [])

    def test_positive_integer_boundaries_are_saved(self):
        for score in ("1", "2147483648", "9223372036854775807"):
            self.add("Alice", score=score)
        self.assertEqual([entry["score"] for entry in self.rows("entries")], [1, 2147483648, 9223372036854775807])
        self.assertEqual(len(self.rows("persons")), 1)

    def test_required_and_length_validation_is_atomic(self):
        cases = [
            {"date": ""},
            {"date": "2024-02-30"},
            {"name": "A" * 101},
            {"description": "   "},
            {"description": "A" * 10001},
            {"person_id": "99999", "name": ""},
            {"person_id": "not-an-id", "name": ""},
        ]
        for fields in cases:
            with self.subTest(fields=list(fields)):
                self.add(**fields)
                self.assertEqual(self.rows("persons"), [])
                self.assertEqual(self.rows("entries"), [])

    def test_writes_require_csrf(self):
        self.client.get("/entries/new")
        fields = {"new_name": "Alice", "score": "1", "description": "Example", "date": date.today().isoformat()}
        self.assertEqual(self.client.post("/entries/new", data=fields).status_code, 400)
        for invalid_token in ("incorrect-token", "中"):
            fields["csrf_token"] = invalid_token
            self.assertEqual(self.client.post("/entries/new", data=fields).status_code, 400)
        self.assertEqual(self.rows("entries"), [])
        self.add()
        entry_id = self.rows("entries")[0]["id"]
        self.assertEqual(self.client.post(f"/entries/{entry_id}/edit", data={"score": "99", "description": "Tampered"}).status_code, 400)
        self.assertEqual(self.client.post(f"/entries/{entry_id}/delete").status_code, 400)
        self.assertEqual(self.rows("entries")[0]["score"], 2)

    def test_untrusted_host_is_rejected(self):
        response = self.client.get("/", headers={"Host": "attacker.example"})
        self.assertIn(response.status_code, (400, 403))
        self.assertEqual(self.client.get("/", headers={"Host": "127.0.0.1:5000"}).status_code, 200)

    def test_duplicate_servers_cannot_share_one_port(self):
        server = LocalOnlyServer("127.0.0.1", 0, self.app)
        try:
            port = server.socket.getsockname()[1]
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                LocalOnlyServer("127.0.0.1", port, self.app)
        finally:
            server.server_close()

    def test_sql_and_html_are_stored_as_text_and_escaped(self):
        name = "Robert'); DROP TABLE persons; --"
        description = '<script>alert("xss")</script><img src=x onerror=alert(1)>'
        response = self.add(name, description=description)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.rows("persons")[0]["name"], name)
        self.assertEqual(self.rows("entries")[0]["description"], description)
        page = self.client.get(f"/people/{self.rows('persons')[0]['id']}").get_data(as_text=True)
        self.assertNotIn("<script>alert", page)
        self.assertNotIn("<img src=x", page)
        self.assertIn("&lt;script&gt;", page)

    def test_restart_preserves_data(self):
        self.add("Restart test", description="Still here after restart")
        restarted = create_app(self.config)
        response = restarted.test_client().get("/dashboard")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Restart test", response.get_data(as_text=True))
        self.assertEqual(len(self.rows("entries")), 1)

    def test_edit_preserves_person_and_can_correct_date_then_delete_requires_post(self):
        self.add()
        original = self.rows("entries")[0]
        entry_id = original["id"]
        self.assertEqual(self.client.get(f"/entries/{entry_id}/edit").status_code, 200)
        response = self.post(f"/entries/{entry_id}/edit", score="4", description="Corrected detail", date="1900-01-01", new_name="Another person")
        self.assertEqual(response.status_code, 200)
        changed = self.rows("entries")[0]
        self.assertEqual(changed["person_id"], original["person_id"])
        self.assertEqual(changed["date"], "1900-01-01")
        self.assertEqual(changed["score"], 4)
        self.assertEqual(changed["description"], "Corrected detail")
        self.post(f"/entries/{entry_id}/edit", date=changed["date"], score="invalid", description="Should not replace data")
        self.assertEqual(self.rows("entries")[0], changed)
        self.assertEqual(self.client.get(f"/entries/{entry_id}/delete").status_code, 200)
        self.assertEqual(len(self.rows("entries")), 1)
        response = self.post(f"/entries/{entry_id}/delete")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.rows("entries"), [])

    def test_unknown_person_and_entry_are_404(self):
        for path in ("/people/9999", "/entries/9999/edit", "/entries/9999/delete"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_private_edit_respects_mode_and_preserves_an_older_forms_marker(self):
        token = self.token()
        created = self.client.post("/entries/new", data={
            "csrf_token": token, "date": "2024-01-02", "description": "Private first note.",
            "participants_marker": "1", "privacy_field": "1", "is_private": "1",
        })
        self.assertEqual(created.status_code, 303)
        edit_url = created.headers["Location"] + "/edit"
        edit = {
            "csrf_token": token, "date": "2024-01-02", "description": "Edited private note.",
            "participants_marker": "1",
        }
        self.assertEqual(self.client.get(edit_url).status_code, 403)
        self.assertEqual(self.client.post(edit_url, data=edit).status_code, 403)
        self.assertEqual(self.rows("entries")[0]["description"], "Private first note.")

        response = self.client.post("/privacy", data={"csrf_token": token, "mode": "off"})
        self.assertEqual(response.status_code, 303)
        self.assertEqual(self.client.get(edit_url).status_code, 200)
        self.assertEqual(self.client.post(edit_url, data=edit).status_code, 303)
        entry = self.rows("entries")[0]
        self.assertTrue(entry["is_private"])
        self.assertEqual(entry["description"], "Edited private note.")

        self.assertEqual(self.client.post(edit_url, data=dict(edit, privacy_field="1")).status_code, 303)
        self.assertFalse(self.rows("entries")[0]["is_private"])

    def test_backup_is_complete_sqlite_and_can_be_restored(self):
        self.add("张三", score="7", description="帮忙搬家")
        self.add("Alice", score="2", description="Another record")
        backup = self.client.get("/backup")
        self.assertEqual(backup.status_code, 200)
        self.assertTrue(backup.data.startswith(b"SQLite format 3\x00"))
        restored_path = Path(self.temp_dir.name) / "restored.sqlite3"
        restored_path.write_bytes(backup.data)
        with closing(sqlite3.connect(restored_path)) as connection:
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM entries").fetchone()[0], 2)
        restored_config = dict(self.config, DATABASE=str(restored_path))
        restored_app = create_app(restored_config)
        response = restored_app.test_client().get("/dashboard")
        self.assertEqual(response.status_code, 200)
        self.assertIn("张三", response.get_data(as_text=True))
        self.assertIn("Alice", response.get_data(as_text=True))

    def test_exports_preserve_unicode_newlines_and_integer_scores(self):
        self.add("张三", score="5", description='帮忙,谢谢\n他说“可以”')
        self.add("", score="8", description="泡了一杯喜欢的茶")
        exported_json = self.client.get("/export.json")
        self.assertEqual(exported_json.status_code, 200)
        data = exported_json.get_json()
        self.assertIsInstance(data, dict)
        self.assertEqual(data["schema_version"], 5)
        self.assertEqual(data["persons"][0]["name"], "张三")
        self.assertEqual(data["entries"][0]["score"], 5)
        self.assertIsInstance(data["entries"][0]["score"], int)
        self.assertEqual(data["entries"][0]["description"], '帮忙,谢谢\n他说“可以”')
        self.assertIsNone(data["entries"][1]["person_id"])
        self.assertEqual(data["entries"][1]["description"], "泡了一杯喜欢的茶")
        exported_csv = self.client.get("/export.csv")
        self.assertEqual(exported_csv.status_code, 200)
        self.assertTrue(exported_csv.data.startswith(b"\xef\xbb\xbf"))
        reader = csv.DictReader(io.StringIO(exported_csv.data.decode("utf-8-sig")))
        rows = list(reader)
        self.assertEqual(reader.fieldnames, ["date", "name", "score", "description", "entry_id", "title", "event_score", "participant_note", "is_private"])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["name"], "张三")
        self.assertEqual(rows[0]["score"], "5")
        self.assertEqual(rows[0]["description"], '帮忙,谢谢\n他说“可以”')
        self.assertEqual(rows[1]["name"], "")
        self.assertEqual(rows[1]["description"], "泡了一杯喜欢的茶")

    def test_dashboard_ranking_highest_and_latest_are_distinct_and_ordered(self):
        self.seed_records([
            ("Alice", "2024-01-01", 60, "Alice first"),
            ("Alice", "2024-01-10", 40, "Alice latest"),
            ("Bob", "2024-01-02", 100, "Highest single record"),
            ("Carol", "2024-01-03", 20, "Carol first"),
            ("Carol", "2024-01-04", 80, "Carol second"),
            ("Dan", "2024-01-05", 50, "Dan record"),
            ("Eve", "2024-01-06", 40, "Eve record"),
            ("Frank", "2024-01-07", 30, "Frank record"),
            ("Grace", "2024-01-08", 20, "Grace record"),
            ("Henry", "2024-01-09", 10, "Henry record"),
        ])
        context = self.rendered_context()
        # Alice and Carol tie on total and count; Bob ties on total only.
        self.assertEqual([person["name"] for person in context["ranking"]], ["Alice", "Carol", "Bob", "Dan", "Eve"])
        self.assertEqual([person["total_score"] for person in context["ranking"]], [100, 100, 100, 50, 40])
        self.assertEqual([entry["id"] for entry in context["highest_entries"]], [3, 5, 1, 6, 2])
        self.assertEqual([entry["id"] for entry in context["recent_entries"]], [2, 10, 9, 8, 7, 6, 5, 4])
        self.assertEqual(context["stats"]["total_score"], 450)
        self.assertEqual(context["stats"]["person_count"], 8)
        self.assertEqual(context["stats"]["entry_count"], 10)
        slices = context["chart_slices"]
        self.assertEqual(len(slices), 6, "The chart should group people beyond the top five as others")
        self.assertEqual([s["total_score"] for s in slices], [100, 100, 100, 50, 40, 60])
        self.assertEqual([s["percentage"] for s in slices], [22.2, 22.2, 22.2, 11.1, 8.9, 13.3])
        self.assertEqual([s["name"] for s in slices[:5]], ["Alice", "Carol", "Bob", "Dan", "Eve"])

    def test_dashboard_rolling_date_windows_include_today_and_exclude_future(self):
        class FixedDate(date):
            @classmethod
            def today(cls):
                return cls(2026, 9, 29)

        today = FixedDate.today()
        self.seed_records([
            ("Alice", (today - timedelta(days=offset)).isoformat(), 1, f"Offset {offset}")
            for offset in (0, 6, 7, 29, 30, 364, 365, -1)
        ])
        with patch("app.date", FixedDate):
            context = self.rendered_context()
        self.assertEqual(context["period_counts"], {"week": 2, "month": 4, "year": 6})
        days = context["daily_feelings"]
        self.assertEqual(len(days), 365)
        self.assertEqual(days[0], [(today - timedelta(days=364)).isoformat(), "1", 1])
        self.assertEqual(days[-1], [today.isoformat(), "1", 1])
        self.assertEqual(days[-2], [(today - timedelta(days=1)).isoformat(), "0", 0])

    def test_totals_larger_than_sqlite_integer_limit_do_not_overflow(self):
        maximum = 2**63 - 1
        self.seed_records([
            ("Alice", "2024-01-01", maximum, "First maximum"),
            ("Alice", "2024-01-02", maximum, "Second maximum"),
            ("Bob", "2024-01-03", maximum, "Third maximum"),
        ])
        context = self.rendered_context()
        self.assertEqual(context["stats"]["total_score"], maximum * 3)
        self.assertEqual(context["ranking"][0]["total_score"], maximum * 2)
        person_context = self.rendered_context(f"/people/{self.rows('persons')[0]['id']}")
        self.assertEqual(person_context["summary"]["total_score"], maximum * 2)

    def test_score_constraints_are_enforced_by_database(self):
        self.add("Alice")
        person_id = self.rows("persons")[0]["id"]
        with closing(sqlite3.connect(self.database)) as connection:
            for score in (0, -1, 1.5, "not-a-number"):
                with self.subTest(score=score):
                    with self.assertRaises(sqlite3.IntegrityError), connection:
                        connection.execute("UPDATE entry_participants SET score=? WHERE person_id=?", (score, person_id))
            with self.assertRaises(sqlite3.IntegrityError), connection:
                connection.execute("UPDATE entries SET solo_score=0")
        self.assertEqual([entry["score"] for entry in self.rows("entries")], [2])

    def test_chart_handles_empty_single_and_dominant_person(self):
        self.assertEqual(self.rendered_context()["chart_slices"], [])
        self.add("Alice", score=str(2**63 - 1))
        slices = self.rendered_context()["chart_slices"]
        self.assertEqual(len(slices), 1)
        self.assertTrue(slices[0]["full_circle"])
        self.add("Bob", score="1")
        slices = self.rendered_context()["chart_slices"]
        self.assertEqual(len(slices), 2)
        self.assertTrue(slices[0]["full_circle"], "A rounded 100% slice must remain visible instead of becoming a zero-length SVG arc")
        self.assertEqual(slices[1]["total_score"], 1)

    def test_v1_migration_preserves_records_and_keeps_original_backup(self):
        legacy_path = self.legacy_database([3, 12])
        files_before = set(Path(self.temp_dir.name).glob("*"))
        migrated = create_app(dict(self.config, DATABASE=str(legacy_path)))
        self.assertEqual(migrated.test_client().get("/").status_code, 200)
        with closing(sqlite3.connect(legacy_path)) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 5)
            self.assertEqual(connection.execute("SELECT * FROM persons").fetchall(), [(7, "Alice", "alice")])
            self.assertEqual(connection.execute("SELECT e.id,a.person_id,e.date,a.score,e.description FROM entries e JOIN entry_participants a ON e.id=a.entry_id ORDER BY e.id").fetchall(), [
                (15, 7, "2024-01-02", 3, "Original record"),
                (16, 7, "2024-01-02", 12, "Original record"),
            ])
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            with self.assertRaises(sqlite3.IntegrityError), connection:
                connection.execute("UPDATE entry_participants SET score=0 WHERE entry_id=15")
        backups = [path for path in set(Path(self.temp_dir.name).glob("*")) - files_before if path.is_file()]
        self.assertEqual(len(backups), 1, "An upgrade must retain one original v1 SQLite backup")
        with closing(sqlite3.connect(backups[0])) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT score FROM entries ORDER BY id").fetchall(), [(3,), (12,)])
        # Reopening the upgraded database must not create another backup.
        files_after = set(Path(self.temp_dir.name).glob("*"))
        create_app(dict(self.config, DATABASE=str(legacy_path)))
        self.assertEqual(set(Path(self.temp_dir.name).glob("*")), files_after)

    def test_v1_nonpositive_data_refuses_migration_without_modifying_file(self):
        legacy_path = self.legacy_database([0, -2, 5])
        original_bytes = legacy_path.read_bytes()
        with self.assertRaises(RuntimeError) as error:
            create_app(dict(self.config, DATABASE=str(legacy_path)))
        self.assertTrue(str(error.exception), "Explain why the original records need attention")
        self.assertEqual(legacy_path.read_bytes(), original_bytes)
        with closing(sqlite3.connect(legacy_path)) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT score FROM entries ORDER BY id").fetchall(), [(0,), (-2,), (5,)])

    def test_v2_migration_preserves_records_and_creates_one_backup(self):
        original = [(15, 7, "2024-01-02", 2**63 - 1, "Original record"), (16, 7, "2024-01-02", 4, "Original record")]
        old_database = self.legacy_database([row[3] for row in original], version=2)
        config = dict(self.config, DATABASE=str(old_database))

        migrated = create_app(config)
        with closing(sqlite3.connect(old_database)) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 5)
            self.assertEqual(connection.execute("SELECT e.id,a.person_id,e.date,a.score,e.description FROM entries e JOIN entry_participants a ON e.id=a.entry_id ORDER BY e.id").fetchall(), original)
            self.assertEqual(connection.execute("SELECT * FROM persons").fetchall(), [(7, "Alice", "alice")])
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertIn("Original record", migrated.test_client().get("/people/7").get_data(as_text=True))

        backups = list(old_database.parent.glob(f"{old_database.stem}*before-v5*{old_database.suffix}"))
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 2)
            self.assertEqual(connection.execute("SELECT * FROM entries ORDER BY id").fetchall(), original)
        create_app(config)
        self.assertEqual(list(old_database.parent.glob(f"{old_database.stem}*before-v5*{old_database.suffix}")), backups)

    def test_v4_migration_preserves_shared_records_and_creates_a_backup(self):
        old_database = Path(self.temp_dir.name) / "shared.sqlite3"
        with closing(sqlite3.connect(old_database)) as connection:
            connection.executescript("""
                CREATE TABLE persons (id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE);
                CREATE TABLE entries (id INTEGER PRIMARY KEY, date TEXT NOT NULL, title TEXT NOT NULL,
                                      description TEXT NOT NULL, solo_score INTEGER);
                CREATE TABLE entry_participants (
                    entry_id INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
                    person_id INTEGER NOT NULL REFERENCES persons(id), position INTEGER NOT NULL,
                    score INTEGER, note TEXT NOT NULL, PRIMARY KEY(entry_id, person_id)
                );
                INSERT INTO persons VALUES (7, '阿禾', '阿禾'), (8, '小林', '小林');
                INSERT INTO entries VALUES (15, '2024-01-02', '吃晚饭', '一起做饭。', NULL);
                INSERT INTO entry_participants VALUES (15, 7, 0, 8, '一起切菜。'), (15, 8, 1, 5, '讲了个笑话。');
                PRAGMA user_version = 4;
            """)
        config = dict(self.config, DATABASE=str(old_database))
        create_app(config)
        backups = list(old_database.parent.glob("shared-before-v5-*.sqlite3"))
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(old_database)) as upgraded, closing(sqlite3.connect(backups[0])) as original:
            self.assertEqual(original.execute("PRAGMA user_version").fetchone()[0], 4)
            self.assertEqual(upgraded.execute("PRAGMA user_version").fetchone()[0], 5)
            self.assertEqual(upgraded.execute("SELECT is_private FROM entries").fetchall(), [(0,)])
            self.assertEqual(upgraded.execute("SELECT id, date, title, description, solo_score FROM entries").fetchall(),
                             original.execute("SELECT * FROM entries").fetchall())
            self.assertEqual(upgraded.execute("SELECT * FROM entry_participants ORDER BY position").fetchall(),
                             original.execute("SELECT * FROM entry_participants ORDER BY position").fetchall())
            self.assertEqual(upgraded.execute("PRAGMA foreign_key_check").fetchall(), [])
            with self.assertRaises(sqlite3.IntegrityError), upgraded:
                upgraded.execute("UPDATE entries SET is_private=2")
        create_app(config)
        self.assertEqual(list(old_database.parent.glob("shared-before-v5-*.sqlite3")), backups)


if __name__ == "__main__":
    unittest.main(verbosity=2)
