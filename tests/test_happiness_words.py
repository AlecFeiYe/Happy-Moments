"""Word-cloud counts and drill-downs use isolated journal databases."""

from html.parser import HTMLParser
from pathlib import Path
import sys
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit

from flask import template_rendered
from werkzeug.datastructures import MultiDict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import PAGE_SIZE, create_app
from happiness_words import iter_happiness_words


class PageLinks(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.urls = []
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.urls.append(dict(attrs)["href"])


class HappinessWordsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.app = create_app({
            "TESTING": True, "DATABASE": str(Path(directory.name) / "words.sqlite3"),
            "SECRET_KEY": "word-cloud-fixture",
        })
        self.client = self.app.test_client()
        self.client.get("/entries/new")
        with self.client.session_transaction() as session:
            self.token = session["csrf_token"]

    def save(self, body, guests=(), *, title="", path="/entries/new"):
        fields = MultiDict({
            "description": body, "date": "2026-06-01", "title": title,
            "csrf_token": self.token, "participants_marker": "1",
        })
        for name, score, note in guests:
            fields.add("participant_name", name)
            fields.add("participant_score", score)
            fields.add("participant_note", note)
        response = self.client.post(path, data=fields)
        self.assertEqual(response.status_code, 303)
        return response.headers["Location"]

    def view(self, path, query=None):
        contexts = []

        def capture(sender, template, context, **extra):
            contexts.append(context)

        with template_rendered.connected_to(capture, self.app):
            response = self.client.get(path, query_string=query)
        self.assertEqual(response.status_code, 200)
        context, = contexts
        return context, response.get_data(as_text=True)

    def test_counts_distinct_moments_across_body_all_guests_and_solo_entries(self):
        self.save("温暖，真的很温暖。", [
            ("小林", "100", "当时我好开心，也觉得温暖。"),
            ("阿禾", "", "我觉得幸福。"),
        ])
        self.save("这让我感到温暖。")
        self.save("雨落在水面上。", [("幸福", "999", "")], title="开心的一天")
        self.save("我不开心。")
        for route in ("/dashboard", "/insights/words"):
            with self.subTest(route=route):
                context, _ = self.view(route)
                counts = {item["word"]: item for item in context["cloud_words"]}
                self.assertEqual({w: counts[w]["count"] for w in ("温暖", "开心", "幸福")},
                                 {"温暖": 2, "开心": 1, "幸福": 1})
                self.assertGreater(counts["温暖"]["weight"], counts["开心"]["weight"])

    def test_word_opens_matching_original_text_and_attributes_only_matching_sources(self):
        uri = self.save("门口的纸条让我心里暖暖的。", [
            ("<小林>", "", "<img src=x>这一刻很温暖。"),
            ("小余", "3", "说不上温暖，但我很开心。"),
        ], title="门口的纸条")
        other = self.save("独自散步。", title="温暖的路")
        context, html = self.view("/insights/words", {"word": "温暖"})
        moment, = context["matches"]
        self.assertEqual(context["total"], 1)
        self.assertEqual({source["name"]: source["hit"] for source in moment["sources"]},
                         {None: "心里暖暖的", "<小林>": "温暖"})
        links = PageLinks(html).urls
        self.assertIn(uri, links)
        self.assertNotIn(other, links)
        self.assertIn("&lt;小林&gt;", html)
        self.assertNotIn("<img src=x>", html)

    def test_dashboard_shows_more_positive_words_and_keeps_original_phrases(self):
        self.save(
            "被人肯定，找回了信心。往后的日子有了盼头，我终于松口气。"
            "没有得到包容，也没有被尊重，但还是珍惜这段经历。"
            "开心、幸福、温暖、快乐、高兴、喜悦、欣慰、欣喜、雀跃、惊喜、兴奋、愉快、愉悦、"
            "满足、充实、安心、踏实、轻松、放松、自在、舒心、惬意、舒畅、平静、释然、治愈、感动。"
        )
        context, html = self.view("/dashboard")
        words = {item["word"] for item in context["cloud_words"]}
        self.assertTrue({"被肯定", "重拾信心", "有盼头", "松了一口气"} <= words)
        self.assertFalse({"被包容", "被尊重"} & words)
        self.assertEqual(html.count('class="cloud-term '), 30)
        result, _ = self.view("/insights/words", {"word": "有盼头"})
        self.assertEqual(result["matches"][0]["sources"][0]["hit"], "有了盼头")

    def test_negative_phrases_and_food_names_do_not_mask_a_later_positive_clause(self):
        samples = [
            ("原本不开心，但见到你很安心。", ["安心"]),
            ("带了一袋开心果。", []),
            ("很久没这么开心了。", ["开心"]),
            ("这几天很难开心。", []),
            ("没有什么好开心的。", []),
            ("今天开心的感觉一点都没有。", []),
            ("她的话让我很难感到安心，但又感激她坦诚。", ["感激"]),
            ("这份心意让我不得不感动。", ["感动"]),
            ("不得不假装开心。", []),
            ("克服困难很开心，难得开心一次。", ["开心", "开心"]),
        ]
        for text, expected in samples:
            with self.subTest(text=text):
                self.assertEqual([word for word, _, _ in iter_happiness_words(text)], expected)

    def test_words_follow_live_edits_and_deletions(self):
        uri = self.save("这次感到幸福。")
        self.save("和她聊天很开心。", path=uri + "/edit")
        after_edit, _ = self.view("/insights/words")
        terms = {w["word"] for w in after_edit["cloud_words"]}
        self.assertIn("开心", terms)
        self.assertNotIn("幸福", terms)
        response = self.client.post(uri + "/delete", data={"csrf_token": self.token})
        self.assertEqual(response.status_code, 303)
        after_delete, _ = self.view("/dashboard")
        self.assertEqual(after_delete["cloud_words"], [])

    def test_word_filter_is_preserved_when_paging_through_original_moments(self):
        for number in range(PAGE_SIZE + 1):
            self.save("今天很开心。", title=f"时刻 {number}")
        first, html = self.view("/insights/words", {"word": "开心"})
        self.assertEqual(first["total"], PAGE_SIZE + 1)
        self.assertEqual(len(first["matches"]), PAGE_SIZE)
        links = [url for url in PageLinks(html).urls
                 if parse_qs(urlsplit(url).query).get("page") == ["2"]]
        self.assertTrue(links)
        self.assertEqual(parse_qs(urlsplit(links[0]).query)["word"], ["开心"])
        second, _ = self.view(links[0])
        item, = second["matches"]
        self.assertNotIn(item["id"], {m["id"] for m in first["matches"]})


if __name__ == "__main__":
    unittest.main()
