import json
import os
import unittest
from unittest import mock

from kerinews import util
from kerinews.ai import AI, digest_listing, parse_json
from kerinews.collectors.confluence import action_items, attendees

NOTES_HTML = """
<h2>Attendees</h2>
<p><a class="confluence-userlink user-mention" data-username="kb">Kent Bull</a>, Sam Smith, Philip Feairheller</p>
<h2>Agenda</h2><p>Dossier spec</p>
"""
NOTES_TEXT = """Agenda
(TBD) Kent will address Sam's comments on the did:webs spec.
(done) Jonathan reported to DIF.
Action Item:
Discussion about witnesses"""


class ConfluenceParsingTest(unittest.TestCase):
    def test_attendees_include_mentions_and_plain_names(self):
        self.assertEqual(attendees(NOTES_HTML), ["Kent Bull", "Sam Smith", "Philip Feairheller"])

    def test_attendees_heading_with_anchor_id_or_inline_label(self):
        html = '<h2 id="notes-Attendees">Attendees</h2><p>Ann Lee, AM/EU, Bo Chen</p><h2>Agenda</h2>'
        self.assertEqual(attendees(html), ["Ann Lee", "Bo Chen"])
        self.assertEqual(attendees("<p>Attendees: Kent Bull, Sam Smith</p><h2>Agenda</h2>"), ["Kent Bull", "Sam Smith"])

    def test_action_lines_without_task_list(self):
        got = action_items("<p>no task list</p>", NOTES_TEXT)
        self.assertEqual([a["text"] for a in got], ["(TBD) Kent will address Sam's comments on the did:webs spec.",
                                                    "(done) Jonathan reported to DIF."])
        self.assertEqual([a["done"] for a in got], [False, True])

    def test_inline_task_list_wins(self):
        html = ('<ul class="inline-task-list"><li data-inline-task-id="1" class="checked">Merge PR 34</li>'
                '<li data-inline-task-id="2">Draft v2 example</li></ul>')
        self.assertEqual(action_items(html, NOTES_TEXT), [{"text": "Merge PR 34", "done": True},
                                                          {"text": "Draft v2 example", "done": False}])


class StubAI(AI):
    def __init__(self, reply):
        super().__init__({}, enabled=True)
        self.reply = reply

    def chat_json(self, system, user, max_tokens=900):
        self.last_user = user
        return self.reply


class AITest(unittest.TestCase):
    def test_parse_json_handles_fences_and_prose(self):
        self.assertEqual(parse_json('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(parse_json('Sure! {"a": [1, 2]} hope that helps'), {"a": [1, 2]})
        self.assertIsNone(parse_json("no json here"))

    def test_classify_keeps_only_valid_labels(self):
        ai = StubAI({"categories": {"1": "technical", "2": "programmatic", "3": "organisational", "9": "technical"}})
        self.assertEqual(ai.classify(["spec", "code", "board"]), {0: "technical", 2: "organisational"})

    def test_malformed_model_output_is_ignored_not_fatal(self):
        self.assertEqual(StubAI({"categories": ["technical", "organisational"]}).classify(["a", "b"]), {})
        self.assertEqual(StubAI({"categories": {"1": ["technical"], "2": " Technical "}}).classify(["a", "b"]),
                         {1: "technical"})
        digest = StubAI({"headline": "Week", "technical": [{"text": "Spec", "refs": 3}, {"text": "Board", "refs": ["²", "2"]}],
                         "watch": "Nothing notable", "organisational": {"text": "x"},
                         "programmatic": [{"text": "Code", "refs": [1]}]}).digest("listing")
        self.assertEqual(digest["technical"], [{"text": "Spec", "refs": [3]}, {"text": "Board", "refs": [2]}])
        self.assertEqual(digest["watch"], [{"text": "Nothing notable", "refs": []}])
        self.assertEqual(digest["organisational"], [])
        self.assertNotIn("programmatic", digest)
        self.assertIsNone(StubAI({"headline": {"text": "x"}}).digest("listing"))
        meeting = StubAI({"summary": "Met", "decisions": "None", "topics": {"a": 1}}).meeting("m", "notes")
        self.assertEqual((meeting["decisions"], meeting["topics"]), (["None"], []))

    def test_github_tokens_are_never_used_as_ai_key(self):
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "ghs_x", "GH_TOKEN": "gho_y"}, clear=True):
            ai = AI({})
        self.assertFalse(ai.enabled)
        self.assertIn("AI_API_KEY", ai.error)

    def test_rejected_parameters_fall_back_once_and_api_key_header_is_used(self):
        env = {"AI_API_KEY": "k", "AI_AUTH_HEADER": "api-key", "AI_MODEL": "o4-mini"}
        ok = json.dumps({"choices": [{"message": {"content": '{"a": 1}'}}]}).encode()
        sent = []

        def fake_fetch(url, data=None, headers=None, **kw):
            sent.append((json.loads(data), headers))
            if len(sent) == 1:
                raise util.HttpError(400, url, '{"error": {"message": "Unsupported parameter: \'max_tokens\'"}}')
            return ok, {}

        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(util, "fetch", fake_fetch):
            ai = AI({})
            self.assertEqual(ai.chat_json("s", "u", max_tokens=100), {"a": 1})
            self.assertEqual(ai.chat_json("s", "u", max_tokens=100), {"a": 1})
        self.assertEqual(len(sent), 3)
        self.assertIn("max_tokens", sent[0][0])
        self.assertNotIn("temperature", sent[1][0])
        self.assertEqual(sent[2][0]["max_completion_tokens"], 400)
        self.assertEqual((sent[1][1].get("api-key"), sent[1][1].get("Authorization")), ("k", None))
        self.assertEqual(sent[1][0]["model"], "o4-mini")

    def test_disabled_ai_makes_no_calls(self):
        ai = AI({}, enabled=False)
        self.assertIsNone(ai.digest("anything"))
        self.assertEqual(ai.classify(["x"]), {})
        self.assertEqual(ai.calls, 0)

    def test_digest_refs_point_at_listed_links(self):
        run = {"window": {"since": "2026-12-01T00:00:00Z", "until": "2026-12-08T00:00:00Z"},
               "github": {"active_repos": [{"repo": "WebOfTrust/keripy", "url": "https://github.com/WebOfTrust/keripy",
                                            "category": "technical", "commits": 3, "merged_prs": [], "opened_issues": [],
                                            "releases": []}]},
               "items": [{"kind": "article", "title": "vLEI news", "url": "https://n.example/1", "sections": ["news"],
                          "category": "organisational", "source": "Google News", "outlet": "Example", "summary": ""}]}
        listing, refs = digest_listing(run)
        self.assertIn("[1] WebOfTrust/keripy", listing)
        self.assertIn("[2] [news] [organisational] vLEI news", listing)
        self.assertEqual(refs[2]["url"], "https://n.example/1")


if __name__ == "__main__":
    unittest.main()
