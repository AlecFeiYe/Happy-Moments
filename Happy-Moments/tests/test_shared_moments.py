"""Integration coverage for writing and revisiting shared journal entries."""

import csv
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

from werkzeug.datastructures import MultiDict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import create_app


class SharedMomentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        app = create_app({
            "TESTING": True, "SECRET_KEY": "shared-moment-tests",
            "DATABASE": str(Path(directory.name) / "journal.sqlite3"),
        })
        self.client = app.test_client()
        self.assertEqual(self.client.get("/entries/new").status_code, 200)
        with self.client.session_transaction() as session:
            self.csrf = session["csrf_token"]

    def post_moment(self, guests=(), *, path="/entries/new", **fields):
        if path.endswith("/edit") and "edit_token" not in fields:
            fields["edit_token"] = self.edit_token(path)
        data = MultiDict({
            "csrf_token": self.csrf, "participants_marker": "1", "date": "2025-05-18",
            "description": "大家围坐在餐桌边。", "title": "", "solo_score": "", **fields,
        })
        for name, score, note in guests:
            data.add("participant_name", name)
            data.add("participant_score", score)
            data.add("participant_note", note)
        return self.client.post(path, data=data)

    def edit_token(self, path):
        page = self.client.get(path)
        self.assertEqual(page.status_code, 200)
        token = re.search(r'name="edit_token"\s+value="([^"]+)"', page.text)
        self.assertIsNotNone(token)
        return token[1]

    def save(self, guests=(), **kwargs):
        response = self.post_moment(guests, **kwargs)
        self.assertEqual(response.status_code, 303)
        return response.headers["Location"]

    def entries(self):
        return self.client.get("/export.json").get_json()["entries"]

    def graph(self):
        page = self.client.get("/network")
        self.assertEqual(page.status_code, 200)
        payload = re.search(r'<script[^>]+id="network-data"[^>]*>(.*?)</script>', page.text, re.S)
        self.assertIsNotNone(payload)
        return json.loads(payload[1])

    def test_add_people_later_then_edit_and_delete_one_event(self):
        uri = self.save([("阿禾", "8", "陪我切菜。")], title="周日晚饭")
        self.assertIn(uri + "/edit#participants", self.client.get(uri).text)
        guests = [("阿禾", "8", "陪我切菜。"), ("小林", "5", "讲了笑话。"), ("小余", "", "")]
        self.assertEqual(self.save(guests, path=uri + "/edit", title="周日晚饭", solo_score="99"), uri)
        entry, = self.entries()
        self.assertEqual(entry["score"], 13)
        self.assertIsNone(entry["solo_score"])
        self.assertEqual([(p["name"], p["score"]) for p in entry["participants"]],
                         [("阿禾", 8), ("小林", 5), ("小余", None)])
        self.assertIn("在场", self.client.get(uri).text)

        self.save([("小林", "6", "记住了我的口味。")], path=uri + "/edit", title="我们吃饭的周日")
        changed, = self.entries()
        self.assertEqual((changed["id"], changed["display_title"], changed["score"]),
                         (entry["id"], "我们吃饭的周日", 6))
        self.assertEqual([p["name"] for p in changed["participants"]], ["小林"])
        self.assertEqual([p["id"] for p in self.graph()["people"]], [str(changed["participants"][0]["id"])])
        deleted = self.client.post(uri + "/delete", data={"csrf_token": self.csrf})
        self.assertEqual(deleted.status_code, 303)
        self.assertEqual(self.client.get(uri).status_code, 404)
        self.assertEqual(self.entries(), [])

    def test_person_page_calendar_and_graph_show_the_correct_scope(self):
        guests = [("阿禾", "8", "她陪我切菜。"), ("小林", "5", "他把煎蛋叫月亮。")]
        dinner = self.save(guests, title="周日晚饭")
        walk = self.save([("阿禾", "7", "陪我坐到天黑。")], title="河边散步", date="2025-05-25")
        graph = self.graph()
        people = {p["name"]: str(p["id"]) for p in self.client.get("/export.json").get_json()["persons"]}
        self.assertEqual({p["id"]: p["score"] for p in graph["people"]}, {people["阿禾"]: "15", people["小林"]: "5"})
        self.assertEqual({e["url"]: e["score"] for e in graph["events"]}, {dinner: "13", walk: "7"})
        dinner_node = next(e for e in graph["events"] if e["url"] == dinner)
        self.assertEqual({p["id"]: p["score"] for p in dinner_node["participants"]},
                         {people["阿禾"]: "8", people["小林"]: "5"})
        for node in graph["events"]:
            self.assertEqual(self.client.get(node["url"]).status_code, 200)

        query = "?view=month&date=2025-05-18&day=2025-05-18"
        calendar = self.client.get("/calendar" + query).text
        self.assertIn("查看2025-05-18的记录，1条", calendar)
        self.assertIn("周日晚饭", calendar)
        self.assertNotIn("13 幸福", calendar)
        person_page = self.client.get("/people/" + people["阿禾"] + query).text
        self.assertIn("由衷幸福", person_page)
        self.assertIn('href="' + dinner + '"', person_page)
        self.assertIn('href="' + walk + '"', person_page)
        self.assertIn("她陪我切菜。", person_page)
        self.assertNotIn("他把煎蛋叫月亮。", person_page)
        self.assertNotIn("主要人物", person_page)
        self.assertEqual(self.client.post("/privacy", data={"csrf_token": self.csrf, "mode": "off"}).status_code, 303)
        dinner_page = self.client.get(dinner).text
        self.assertIn("幸福感 13", dinner_page)
        self.assertNotIn("总幸福感 13", dinner_page)

    def test_person_feelings_count_distinct_moments_without_mixing_people_or_private_notes(self):
        event = self.save([("阿禾", "", "心里暖暖的，真的很温暖。"),
                           ("小林", "", "感觉自己被理解。"), ("小余", "", "")],
                          description="这一刻很幸福。")
        self.save([("阿禾", "6", "")])
        self.save([("阿禾", "", "很安心。")], privacy_field="1", is_private="1", title="私密回忆")
        people = {item["name"]: f'/people/{item["id"]}' for item in self.client.get("/export.json").get_json()["persons"]}
        page = self.client.get(people["阿禾"]).text
        self.assertIn("记下 2 次幸福感", page)
        self.assertIn("<li>温暖 <span>2 次</span>", page)
        self.assertNotIn("被理解", page)
        self.assertNotIn("安心", page)
        self.assertNotIn("记下 1 次幸福感", self.client.get(people["小余"]).text)
        self.assertIn("<li>温暖</li>", self.client.get(event).text)
        self.assertIn("<li>被理解</li>", self.client.get(event).text)
        dashboard = self.client.get("/dashboard").text
        self.assertIn("记下的幸福感</span><strong>3<small>次", dashboard)
        self.assertEqual(self.client.post("/privacy", data={"csrf_token": self.csrf, "mode": "off"}).status_code, 303)
        unlocked = self.client.get(people["阿禾"]).text
        self.assertIn("记下 3 次幸福感", unlocked)
        self.assertIn("<li>安心 <span>1 次</span>", unlocked)

    def test_find_an_existing_moment_to_add_another_person(self):
        uri = self.save([("阿禾", "8", "")], description="她放了喜欢的歌，我们一起切菜。")
        other = self.save(title="河边散步")
        for query in ("阿禾", "切菜"):
            page = self.client.get("/recent", query_string={"q": query, "add_people": "1"})
            self.assertEqual(page.status_code, 200)
            self.assertIn('href="' + uri + '/edit#participants"', page.text)
            self.assertNotIn('href="' + other + '/edit#participants"', page.text)
        self.assertIn("没有找到匹配的时刻", self.client.get("/recent?q=absent").text)

    def test_privacy_graph_uses_event_labels_without_person_names_or_profile_links(self):
        guest = [("阿禾", "8", "一起回家。")]
        named = self.save(guest, title="阿禾的春日野餐")
        unnamed = self.save(guest, description="阿禾陪我去公园散步。")
        hidden = self.save(guest, title="私密回忆", privacy_field="1", is_private="1")
        self.assertNotIn("阿禾", self.client.get("/network").text)
        graph = self.graph()
        self.assertEqual({e["url"]: e["title"] for e in graph["events"]},
                         {named: "春日野餐", unnamed: "公园散步", hidden: "私密时刻"})
        person, = graph["people"]
        self.assertEqual(person["name"], "")
        self.assertIsNone(person["url"])
        self.assertTrue(all(e["participants"][0]["id"] == person["id"] for e in graph["events"]))
        self.assertEqual(self.client.post("/privacy", data={"csrf_token": self.csrf, "mode": "off"}).status_code, 303)
        self.assertIn("阿禾的春日野餐", self.client.get("/network").text)
        self.assertIn("私密回忆", self.client.get("/network").text)

    def test_optional_title_defaults_to_names_and_preserves_distinct_moments(self):
        self.assertEqual(self.client.post("/privacy", data={"csrf_token": self.csrf, "mode": "off"}).status_code, 303)
        description = "那天阿禾放了我喜欢的歌，我们一起切菜，大家聊了很久。"
        guests = [("阿禾", "", "")]
        uri = self.save(guests, description=description)
        entry, = self.entries()
        self.assertEqual(entry["title"], "")
        self.assertEqual(entry["display_title"], "阿禾")
        self.assertEqual(self.graph()["events"][0]["title"], "阿禾")
        self.assertIn(description, self.client.get(uri).text)
        self.save(guests, path=uri + "/edit", title="厨房里的那首歌", description=description)
        self.assertEqual(self.graph()["events"][0]["title"], "厨房里的那首歌")
        self.save(guests, path=uri + "/edit", title="", description=description)
        again = self.save(guests, description="另一个时刻。")
        together = self.save(guests + [("小林", "", "")], description=description)
        solo = self.save(description="我一边听歌，一边做饭。")
        self.assertEqual({node["url"]: node["title"] for node in self.graph()["events"]},
                         {uri: "阿禾", again: "阿禾", together: "阿禾、小林", solo: "听着歌做饭"})

    def test_unscored_participant_and_solo_entries_are_preserved(self):
        edit_solo = self.save(solo_score="6", title="早晨的阳光") + "/edit"
        edit_page = self.client.get(edit_solo).text
        self.assertRegex(edit_page, r'<input[^>]*name="solo_score"[^>]*value="6"')
        self.assertNotIn("记下独处时的幸福感", edit_page)
        self.save(path=edit_solo, solo_score="6", title="早晨的阳光", description="让人安心的早晨。")
        self.save(title="路边小花")
        self.save([("阿禾", "", "陪我看花。")], solo_score="12", title="一起看花")
        scored, unscored, shared = self.entries()
        self.assertEqual((scored["score"], scored["solo_score"], scored["participants"]), (6, 6, []))
        self.assertEqual((unscored["score"], unscored["solo_score"], unscored["participants"]), (0, None, []))
        self.assertEqual((shared["score"], shared["solo_score"], shared["participants"][0]["score"]),
                         (0, None, None))
        graph = self.graph()
        person, = graph["people"]
        self.assertEqual(person["score"], "0")
        by_title = {e["title"]: e for e in graph["events"]}
        self.assertEqual(by_title["早晨的阳光"]["participants"], [])
        self.assertEqual(by_title["一起看花"]["participants"], [{"id": person["id"], "score": None, "feeling": ""}])

    def test_large_totals_and_multiline_personal_notes_survive_both_exports(self):
        maximum = 2**63 - 1
        expected_total = 2 * maximum
        note = '第一行，切菜。\n第二行，说“开饭”。'
        self.save([("阿禾", str(maximum), note), ("小林", str(maximum), "=SUM(1,2)")], title="晚饭")
        entry, = self.entries()
        self.assertEqual(entry["score"], expected_total)
        self.assertEqual(entry["participants"][0]["note"], note)
        self.assertEqual(self.graph()["events"][0]["score"], str(expected_total))
        exported = self.client.get("/export.csv").data.decode("utf-8-sig")
        rows = list(csv.DictReader(io.StringIO(exported, newline="")))
        self.assertEqual(len(rows), 2)
        self.assertEqual({r["event_score"] for r in rows}, {str(expected_total)})
        self.assertEqual({r["entry_id"] for r in rows}, {str(entry["id"])})
        self.assertEqual({r["score"] for r in rows}, {str(maximum)})
        self.assertEqual({r["name"]: r["participant_note"] for r in rows},
                         {"阿禾": note, "小林": "'=SUM(1,2)"})

    def test_invalid_multi_person_edit_keeps_original_state(self):
        uri = self.save([("Alice", "3", "Shared tea")], title="Tea")
        original = self.entries()
        invalid = [
            [("Bob", "3", ""), ("ＢＯＢ", "4", "")],
            [("Bob", "8", ""), ("", "7", "Who was this?")],
            [("Bob", "8", ""), ("Carol", str(2**63), "")],
        ]
        for guests in invalid:
            with self.subTest(guests=guests):
                response = self.post_moment(guests, path=uri + "/edit", title="Changed")
                self.assertEqual(response.status_code, 400)
                self.assertIn('value="Changed"', response.text)
                self.assertEqual(self.entries(), original)
                people = self.client.get("/export.json").get_json()["persons"]
                self.assertEqual([p["name"] for p in people], ["Alice"])

    def test_two_open_edit_forms_cannot_overwrite_each_others_participants(self):
        uri = self.save([("阿禾", "3", "")])
        path = uri + "/edit"
        initial_token = self.edit_token(path)
        self.save([("阿禾", "3", ""), ("小余", "5", "先补记的感受")], path=path)
        stale = self.post_moment([("阿禾", "3", ""), ("小林", "7", "另一个页面写下的感受")],
                                 path=path, edit_token=initial_token)
        self.assertEqual(stale.status_code, 409)
        self.assertIn("另一个页面写下的感受", stale.text)
        self.assertIn('href="' + path + '"', stale.text)
        entry, = self.entries()
        self.assertEqual([p["name"] for p in entry["participants"]], ["阿禾", "小余"])
        self.assertEqual(entry["score"], 8)


if __name__ == "__main__":
    unittest.main()
