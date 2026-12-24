import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from kerinews import archive, collect as collect_mod, util
from kerinews.archive import strip_private
from kerinews.collect import collect, compute_window, merge
from kerinews.config import load_config
from kerinews.model import Item

NOW = datetime(2026, 12, 24, 7, 0, tzinfo=timezone.utc)


def item(id_, url, sections, **kw):
    return Item(id=id_, title=kw.pop("title", id_), url=url, date=None, source="s", source_type="news", kind="article",
                sections=list(sections), **kw)


class WindowTest(unittest.TestCase):
    def setUp(self):
        self.config = load_config()

    def test_first_run_uses_initial_days(self):
        since, until = compute_window(self.config, {}, now=NOW)
        self.assertEqual(until, NOW)
        self.assertEqual(since, NOW - timedelta(days=self.config.get("window")["initial_days"]))

    def test_next_run_starts_at_previous_run(self):
        since, _ = compute_window(self.config, {"last_run_at": "2026-12-17T07:00:00Z"}, now=NOW)
        self.assertEqual(since, datetime(2026, 12, 17, 7, 0, tzinfo=timezone.utc))

    def test_long_gaps_are_capped(self):
        since, _ = compute_window(self.config, {"last_run_at": "2025-01-01T00:00:00Z"}, now=NOW)
        self.assertEqual(since, NOW - timedelta(days=self.config.get("window")["max_days"]))

    def test_explicit_days_override_state(self):
        since, _ = compute_window(self.config, {"last_run_at": "2026-12-23T00:00:00Z"}, days=7, now=NOW)
        self.assertEqual(since, NOW - timedelta(days=7))


class MergeTest(unittest.TestCase):
    def test_same_url_from_two_engines_is_merged(self):
        a = item("google-1", "https://example.com/story?utm_source=x", ["news"], matched=["vLEI"])
        b = item("bing-1", "https://example.com/story", ["mainstream", "sedi"], outlet="Reuters", matched=["SEDI"])
        merged = merge([a, b])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].sections, ["mainstream", "sedi"])
        self.assertEqual(merged[0].matched, ["vLEI", "SEDI"])
        self.assertEqual(merged[0].outlet, "Reuters")

    def test_distinct_items_are_kept(self):
        self.assertEqual(len(merge([item("a", "https://a.example/1", ["blogs"]),
                                    item("b", "https://a.example/2", ["blogs"])])), 2)


class ArchiveFixture(unittest.TestCase):
    """Saved runs against a temporary archive, with fake sources."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state_file = Path(tmp.name) / "state.json"
        mock.patch.object(archive, "STATE_FILE", self.state_file).start()
        mock.patch.object(archive, "RUNS_DIR", Path(tmp.name) / "runs").start()
        self.addCleanup(mock.patch.stopall)
        self.start = util.now_utc().replace(microsecond=0) - timedelta(days=3)
        self.state_file.write_text(json.dumps({"last_run_at": util.iso(self.start), "seen": {}}))
        self.config = load_config()

    def run_with(self, sources):
        with mock.patch.object(collect_mod, "SOURCES", sources):
            return collect(self.config, use_ai=False, log=lambda *a: None)


class CatchUpTest(ArchiveFixture):
    def test_failed_source_and_failed_feed_resume_from_their_last_success(self):
        def broken(ctx):
            raise RuntimeError("HTTP 503")

        def feeds(ctx):
            ctx.report("https://ok.example/feed", True)
            ctx.report("https://down.example/feed", False)
            return []

        first = self.run_with([("feeds", "Feeds", feeds), ("youtube", "YouTube", broken)])
        seen = {}

        def record(ctx):
            seen.update(feeds=ctx.since, ok=ctx.start("https://ok.example/feed"),
                        down=ctx.start("https://down.example/feed"), youtube=None)
            return []

        def youtube(ctx):
            seen["youtube"] = ctx.since
            return []

        second = self.run_with([("feeds", "Feeds", record), ("youtube", "YouTube", youtube)])
        first_end = util.parse_date(first["window"]["until"])
        self.assertEqual(second["window"]["since"], first["window"]["until"])
        self.assertEqual((seen["feeds"], seen["ok"]), (first_end, first_end))
        self.assertEqual((seen["down"], seen["youtube"]), (self.start, self.start))
        self.assertEqual([s.get("since") for s in second["sources"]], [None, util.iso(self.start)])

    def test_late_indexed_item_is_picked_up_once(self):
        def search(published):
            def fn(ctx):
                return [item(f"news-{n}", f"https://news.example/{n}", ["news"]) for n, when in published
                        if util.in_window(when, ctx.item_start(), ctx.until)]
            return fn

        old = self.start + timedelta(days=1)
        first = self.run_with([("google_news", "News", search([(1, old)]))])
        late = util.parse_date(first["window"]["until"]) - timedelta(hours=2)
        second = self.run_with([("google_news", "News", search([(1, old), (2, late)]))])
        self.assertEqual([i["id"] for i in first["items"]], ["news-1"])
        self.assertEqual([i["id"] for i in second["items"]], ["news-2"])


class RemoveRunTest(ArchiveFixture):
    def setUp(self):
        super().setUp()
        self.clock = self.start + timedelta(days=1)
        mock.patch.object(util, "now_utc", lambda: self.clock).start()
        self.found = []
        self.sources = [("google_news", "News", lambda ctx: list(self.found))]

    def next_run(self, *found):
        self.clock += timedelta(hours=1)
        self.found[:] = [item(f"news-{n}", f"https://news.example/{n}", ["news"]) for n in found]
        return self.run_with(self.sources)

    def test_removing_the_latest_run_undoes_it(self):
        first = self.next_run()
        after_first = self.state_file.read_text()
        second = self.next_run(1)
        message = archive.remove_run(second["run_id"])
        self.assertIn(f"collects again from {first['window']['until']}", message)
        self.assertFalse(archive.run_path(second["run_id"]).exists())
        self.assertEqual(self.state_file.read_text(), after_first)
        third = self.next_run(1)
        self.assertEqual(third["window"]["since"], first["window"]["until"])
        self.assertEqual([i["id"] for i in third["items"]], ["news-1"])

    def test_removing_an_older_run_leaves_a_gap(self):
        first, second = self.next_run(1), self.next_run()
        self.assertIn("not collected again", archive.remove_run(first["run_id"]))
        state = archive.load_state()
        self.assertEqual((state["last_run_id"], list(state["seen"]), list(state["undo"])),
                         (second["run_id"], ["news-1"], [second["run_id"]]))

    def test_unknown_ids_are_refused_and_all_starts_fresh(self):
        run = self.next_run(1)
        for bad in ("2020-01-01T0000Z", "../state", ""):
            with self.assertRaisesRegex(ValueError, run["run_id"]):
                archive.remove_run(bad)
        self.assertIn("Removed all 1 runs", archive.remove_run("all"))
        self.assertEqual(archive.list_runs(archive.RUNS_DIR), [])
        self.assertEqual(archive.load_state(), {**archive.new_state(), "undo": {}})


class ArchiveTest(unittest.TestCase):
    def test_private_keys_are_not_archived(self):
        run = {"items": [{"extra": {"_text": "raw notes", "ai": {"summary": "ok"}}}], "discord": {"_texts": ["hi"], "messages": 1}}
        self.assertEqual(strip_private(run), {"items": [{"extra": {"ai": {"summary": "ok"}}}], "discord": {"messages": 1}})


if __name__ == "__main__":
    unittest.main()
