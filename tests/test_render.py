import json
import tempfile
import unittest
import xml.dom.minidom
from pathlib import Path

from kerinews import archive
from kerinews.config import load_config
from kerinews.render import build_site, util_plural


def fixture_run(run_id, until):
    return {
        "schema": 1, "version": "test", "run_id": run_id, "generated_at": until, "trigger": "test",
        "window": {"since": "2026-12-01T00:00:00Z", "until": until},
        "items": [{"id": "1", "title": "GLEIF & <partners> issue vLEI", "url": "https://n.example/1", "date": until,
                   "source": "Google News", "source_type": "news", "kind": "article", "sections": ["mainstream", "sedi"],
                   "category": "organisational", "summary": "A summary", "author": "", "outlet": "Reuters",
                   "matched": ["vLEI"], "extra": {}}],
        "sources": [{"id": "google_news", "name": "Google News", "count": 1, "seconds": 1.0, "ok": True},
                    {"id": "youtube", "name": "YouTube", "count": 0, "seconds": 0.0, "ok": None, "error": "skipped"}],
        "github": {"tracked_repos": 10, "active_repos": [], "ecosystem_new": [], "ecosystem_active": [],
                   "totals": {"commits": 0, "merged_prs": 0, "opened_issues": 0, "releases": 0}},
        "digest": None, "ai": {"model": "m", "calls": 0, "enabled": False, "error": None},
    }


class RenderTest(unittest.TestCase):
    def test_builds_latest_archive_data_and_feed(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs, out = Path(tmp) / "runs", Path(tmp) / "dist"
            archive.save_run(fixture_run("2026-12-08T0700Z", "2026-12-08T07:00:00Z"), runs)
            archive.save_run(fixture_run("2026-12-15T0700Z", "2026-12-15T07:00:00Z"), runs)
            build_site(load_config(), out, runs_dir=runs)

            index = (out / "index.html").read_text()
            self.assertIn("GLEIF &amp; &lt;partners&gt; issue vLEI", index)
            self.assertIn('href="https://n.example/1" target="_blank" rel="noopener noreferrer"', index)
            self.assertIn('id="mainstream"', index)
            self.assertIn("runs/2026-12-08T0700Z/index.html", index)
            self.assertTrue((out / "runs" / "2026-12-08T0700Z" / "index.html").exists())
            self.assertIn("../../assets/style.css", (out / "runs" / "2026-12-08T0700Z" / "index.html").read_text())
            self.assertEqual(json.loads((out / "data" / "latest.json").read_text())["run_id"], "2026-12-15T0700Z")
            self.assertEqual([r["run_id"] for r in json.loads((out / "data" / "index.json").read_text())["runs"]],
                             ["2026-12-15T0700Z", "2026-12-08T0700Z"])
            feed = xml.dom.minidom.parse(str(out / "feed.xml"))
            self.assertEqual(len(feed.getElementsByTagName("entry")), 2)
            self.assertTrue((out / ".nojekyll").exists())

    def test_empty_archive_renders_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = build_site(load_config(), Path(tmp) / "dist", runs_dir=Path(tmp) / "none")
            self.assertIn("has not collected anything yet", (out / "index.html").read_text())

    def test_refuses_to_wipe_foreign_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "keep.txt").write_text("mine")
            with self.assertRaises(SystemExit):
                build_site(load_config(), Path(tmp), runs_dir=Path(tmp) / "none")
            self.assertTrue((Path(tmp) / "keep.txt").exists())

    def test_plural(self):
        self.assertEqual(util_plural(1, "repository"), "1 repository")
        self.assertEqual(util_plural(3, "repository"), "3 repositories")
        self.assertEqual(util_plural(2, "day"), "2 days")


if __name__ == "__main__":
    unittest.main()
