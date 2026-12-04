"""Check privacy masking in the app and full-fidelity diary PDFs."""

import io
import json
import re
from datetime import date
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from flask import template_rendered
from werkzeug.datastructures import MultiDict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import create_app


class PrivacyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.config = {"TESTING": True, "SECRET_KEY": "test",
                       "DATABASE": str(Path(directory.name) / "privacy.sqlite3")}
        self.app = create_app(self.config)
        self.client = self.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as session:
            self.token = session["csrf_token"]

    def post(self, url, **data):
        return self.client.post(url, data=dict(data, csrf_token=self.token))

    def save(self, private=False, public_title="", *, name="阿禾", score=None):
        if score is None:
            score = "1438921" if private else "7"
        response = self.client.post("/entries/new", data=MultiDict({
            "csrf_token": self.token, "participants_marker": "1", "privacy_field": "1",
            "is_private": "1" if private else "0", "date": "2026-01-02",
            "title": "仅私密标题" if private else public_title,
            "description": "仅私密正文，真幸福。" if private else "公开日记，很开心。",
            "participant_name": name, "participant_score": score,
            "participant_note": "仅私密感受，也很温暖。" if private else "公开感受，很开心。",
        }))
        self.assertEqual(response.status_code, 303)
        return response.headers["Location"]

    def mode(self, value):
        response = self.post("/privacy", mode=value, return_to="/recent?page=1")
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["Location"], "/recent?page=1")

    def test_masked_event_has_no_private_data_in_views_search_exports_or_graph(self):
        private = self.save(private=True)
        public = self.save(public_title="读书")
        person = "/people/1"
        day = "?view=month&date=2026-01-02&day=2026-01-02"
        for path in ("/", "/dashboard", "/calendar" + day, "/dashboard/people", "/recent",
                     person + day, private, "/network", "/insights/highest", "/leaderboard",
                     "/insights/share", "/insights/words", "/export.json", "/export.csv"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                for private_value in ("仅私密", "1438921"):
                    self.assertNotIn(private_value, response.text)
        self.assertIn("阿禾", self.client.get(private).text)
        self.assertIn("2026-01-02", self.client.get(private).text)
        self.assertIn('class="private-obscured"', self.client.get(private).text)
        self.assertNotIn("内容已隐藏", self.client.get(private).text)
        self.assertIn("公开日记", self.client.get(public).text)
        self.assertNotIn("word=%E5%B9%B8%E7%A6%8F", self.client.get("/insights/words").text)
        self.assertIn("没有找到匹配的时刻", self.client.get("/recent", query_string={"q": "仅私密正文"}).text)
        self.assertEqual(self.client.get("/backup").status_code, 403)
        self.assertEqual(self.client.get(private + "/delete").status_code, 403)
        self.assertEqual(self.post(private + "/delete").status_code, 403)
        self.assertEqual(self.post(private + "/privacy", is_private="0").status_code, 403)
        self.mode("off")
        self.assertIn("仅私密正文", self.client.get(private).text)
        self.assertIn("仅私密感受", self.client.get("/export.csv").text)
        self.assertIn("仅私密感受", self.client.get("/insights/words", query_string={"word": "温暖"}).text)
        self.assertEqual(self.client.get("/backup").status_code, 200)
        self.mode("on")
        self.assertNotIn("仅私密正文", self.client.get(private).text)

    def test_totals_and_daily_trend_include_private_entries_in_both_modes(self):
        class FixedDate(date):
            @classmethod
            def today(cls):
                return cls(2026, 1, 3)

        self.save(private=True)
        self.save()
        with patch("app.date", FixedDate):
            for mode in ("on", "off"):
                self.mode(mode)
                for path in ("/", "/dashboard"):
                    html = self.client.get(path).text
                    self.assertIn("总幸福感</span><strong>1438928", html)
                data = json.loads(re.search(r'data-trend-values>(.*?)</script>', html)[1])
                self.assertEqual(data[-2:], [["2026-01-02", "1438928", 2], ["2026-01-03", "0", 0]])

    def test_rankings_use_original_values_in_both_display_modes(self):
        private = self.save(private=True)
        public = self.save(public_title="读书", name="小林", score="53")
        other = self.save(public_title="散步")
        expected_ids = [int(url.rsplit("/", 1)[1]) for url in (private, public, other)]

        def check_rankings(masked):
            contexts = []

            def capture(sender, template, context, **kwargs):
                contexts.append(context)

            for path, moments, people in (
                ("/dashboard", "highest_entries", "ranking"),
                ("/insights/highest", "entries", None),
                ("/leaderboard", None, "ranking"),
            ):
                with self.subTest(path=path, masked=masked):
                    contexts.clear()
                    with template_rendered.connected_to(capture, self.app):
                        response = self.client.get(path)
                    self.assertEqual(response.status_code, 200)
                    context, = contexts
                    if moments:
                        self.assertEqual([entry["id"] for entry in context[moments]], expected_ids)
                        if masked:
                            self.assertNotIn("1438921", response.text)
                            self.assertIn("格外珍贵", response.text)
                            self.assertIn('class="private-obscured"', response.text)
                            self.assertNotIn("仅私密", response.text)
                        else:
                            self.assertIn("幸福感 1438921", response.text)
                            self.assertIn("仅私密正文", response.text)
                    if people:
                        self.assertEqual([person["name"] for person in context[people]], ["阿禾", "小林"])
                        ranking_html = response.text.split('<ol class="ranking-list">', 1)[1].split("</ol>", 1)[0]
                        self.assertIn("总幸福感 1438928", ranking_html)
                        self.assertIn("总幸福感 53", ranking_html)

        check_rankings(masked=True)
        self.assertIn("格外珍贵", self.client.get(public).text)
        self.assertNotIn("幸福感 53", self.client.get(public).text)
        self.assertRegex(self.client.get(public + "/edit").text, r'name="participant_score"[^>]*\bvalue="53"')
        self.mode("off")
        check_rankings(masked=False)
        self.assertIn("幸福感 53", self.client.get(public).text)

    def test_server_restart_locks_browser_again_and_toggle_requires_csrf(self):
        private = self.save(private=True)
        self.mode("off")
        cookie = self.client.get_cookie("session").value
        restart = create_app(self.config).test_client()
        restart.set_cookie("session", cookie)
        self.assertIn('class="private-obscured"', restart.get(private).text)
        self.assertEqual(restart.post("/privacy", data={"mode": "off"}).status_code, 400)

    def test_custom_feeling_ranges_include_private_moments_and_preserve_values(self):
        public = self.save(public_title="写字", score="20")
        private = self.save(private=True, score="21")
        settings = "/settings/feelings"
        fields = MultiDict([
            ("csrf_token", self.token), ("ceiling", "20"), ("label", "静静的暖意"), ("label", "久久记得"),
        ])
        self.assertEqual(self.client.get(settings).status_code, 200)
        self.assertEqual(self.client.post(settings, data=fields).status_code, 303)
        invalid = MultiDict([
            ("csrf_token", self.token), ("ceiling", "20"), ("ceiling", "10"),
            ("label", "一"), ("label", "二"), ("label", "三"),
        ])
        self.assertEqual(self.client.post(settings, data=invalid).status_code, 400)
        restarted = create_app(self.config).test_client()
        self.assertIn("静静的暖意", restarted.get(public).text)
        masked = restarted.get(private).text
        self.assertIn("久久记得", masked)
        self.assertNotIn("仅私密正文", masked)
        self.assertNotIn("幸福感 21", masked)
        self.assertIn("久久记得", restarted.get("/network").text)
        with patch("journal_pdf.render_person_diary", return_value=io.BytesIO(b"%PDF-1.7")) as render:
            self.assertEqual(restarted.get("/people/1/diary.pdf").status_code, 200)
            self.assertEqual(render.call_args.kwargs["feeling_ranges"], [[20, "静静的暖意"], [None, "久久记得"]])
        self.mode("off")
        self.assertIn("幸福感 20", self.client.get(public).text)
        self.assertIn("幸福感 21", self.client.get(private).text)

    def test_quick_mark_and_pdf_always_receive_full_diary(self):
        entry = self.save(private=True)
        other = self.save(public_title="一件事")
        self.assertEqual(self.post(other + "/privacy", is_private="1").status_code, 303)
        self.assertIn('class="private-obscured"', self.client.get(entry).text)
        with patch("journal_pdf.render_person_diary", side_effect=lambda *args, **kwargs: io.BytesIO(b"%PDF-1.7")) as render:
            for mode in ("on", "off"):
                self.mode(mode)
                for path in ("/people/1/diary.pdf", "/people/1/diary.pdf?redact=1"):
                    response = self.client.get(path)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.mimetype, "application/pdf")
                    name, entries = render.call_args.args
                    self.assertEqual(name, "阿禾")
                    private = next(moment for moment in entries if moment["display_title"] == "仅私密标题")
                    self.assertIn("仅私密正文", private["description"])
                    self.assertIn("仅私密感受", private["contribution"]["note"])
        result = self.post(other + "/privacy", is_private="0")
        self.assertEqual(result.status_code, 303)
        self.mode("on")
        self.assertIn("公开日记", self.client.get(other).text)
