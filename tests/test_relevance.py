import unittest
from types import SimpleNamespace

from kerinews.collectors.news import make_item, queries
from kerinews.config import load_config
from kerinews.model import Item
from kerinews.relevance import finalize, is_mainstream, keri_matches


class RelevanceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_config().matchers

    def test_strong_terms_match(self):
        self.assertTrue(keri_matches("A primer on Key Event Receipt Infrastructure", self.m))
        self.assertTrue(keri_matches("GLEIF issues a vLEI to a bank", self.m))
        self.assertTrue(keri_matches("Release of keripy 1.3", self.m))

    def test_bare_keri_needs_context(self):
        self.assertEqual(keri_matches("KERI wins the bake-off", self.m), [])
        self.assertTrue(keri_matches("KERI makes decentralized identifiers portable", self.m))

    def test_person_names_and_lookalikes_are_excluded(self):
        self.assertEqual(keri_matches("Keri Russell talks about trust and her new digital series", self.m), [])
        self.assertEqual(keri_matches("Vlei safari lodge opens a new wing with digital check-in", self.m), [])
        self.assertEqual(keri_matches("Keri says the keys are under the mat", self.m), [])

    def test_cross_posting_to_sedi_and_toip(self):
        item = Item(id="x", title="Utah expands State-Endorsed Digital Identity with Trust over IP", url="u", date=None,
                    source="s", source_type="news", kind="article", sections=["news"])
        finalize(item, self.m)
        self.assertIn("sedi", item.sections)
        self.assertIn("toip", item.sections)
        self.assertEqual(item.extra["category_by"], "keywords")


class MainstreamTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_config().matchers

    def test_known_outlets(self):
        self.assertTrue(is_mainstream("Reuters", "https://www.reuters.com", self.m))
        self.assertTrue(is_mainstream("", "https://nos.nl", self.m))
        self.assertTrue(is_mainstream("Boston Herald", "https://www.bostonherald.com", self.m))

    def test_names_must_be_whole_words(self):
        self.assertFalse(is_mainstream("Forrester", "https://www.forrester.com", self.m))
        self.assertFalse(is_mainstream("Biometric Update", "https://www.biometricupdate.com", self.m))
        self.assertFalse(is_mainstream("Cnnect Weekly", "https://cnnect.example", self.m))

    def test_trusted_result_without_keri_stays_in_its_own_section(self):
        ctx = SimpleNamespace(matchers=self.m)
        sedi = {"q": "state-endorsed digital identity", "trust": True, "sections": ["sedi"]}

        def sections(title, query):
            return make_item(ctx, title=title, url="https://www.bostonherald.com/x", date=None, outlet="Boston Herald",
                             summary="", query=query, engine="Google News").sections

        self.assertEqual(sections("States team up to expand digital ID capabilities", sedi), ["sedi"])
        self.assertEqual(sections("Utah picks KERI for state-endorsed digital identity", sedi), ["sedi", "mainstream"])
        self.assertIn("mainstream", sections("Exchange adopts vLEI", {"q": "vLEI GLEIF", "trust": True}))


class BusinessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        config = load_config()
        cls.m = config.matchers
        cls.ctx = SimpleNamespace(matchers=cls.m, config=config)
        cls.google = {q["company"].name: q for q in queries(cls.ctx, "google") if q.get("company")}

    def result(self, company, title, summary="", engine="Google News"):
        return make_item(self.ctx, title=title, url="https://example.com/x", date=None, outlet="Example",
                         summary=summary, query=self.google[company], engine=engine)

    def test_company_result_without_keri_goes_to_business_only(self):
        item = self.result("Veridian", "Cardano Foundation spins out Veridian identity unit")
        self.assertEqual(item.sections, ["business"])
        self.assertEqual(item.extra["companies"], ["Veridian", "Cardano Foundation"])
        self.assertIn("news", self.result("Provenant", "Provenant brings vLEI to branded calling").sections)

    def test_lookalike_companies_are_rejected(self):
        self.assertIsNone(self.result("Provenant", "Shackleton adopts Provenant digital passports ahead of EU rules"))
        self.assertIsNone(self.result("Provenant", "Provenant de Lyon, le train arrive en retard"))
        self.assertIsNone(self.result("Tessera Defense Systems", "Tessera Defense and Homeland Security Inc. files 8-K"))
        self.assertIsNone(self.result("Veridian", "Veridian Credit Union adds a digital wallet"))

    def test_unique_names_trust_google_headlines_but_not_bing(self):
        title = "Healthcare's quantum warning starts with a question of identity"
        self.assertEqual(self.result("healthKERI", title).extra["companies"], ["healthKERI"])
        self.assertIsNone(self.result("healthKERI", title, summary="Hospitals face new risks.", engine="Bing News"))

    def test_keri_items_naming_a_company_are_cross_posted_except_meetings(self):
        def item(source_type):
            return finalize(Item(id=source_type, title="GLEIF qualifies Veridian as a vLEI issuer", url="u", date=None,
                                 source="s", source_type=source_type, kind="post", sections=["blogs"]), self.m)

        self.assertIn("business", item("feed").sections)
        self.assertEqual(item("feed").extra["companies"], ["Veridian"])
        self.assertNotIn("business", item("meeting").sections)


if __name__ == "__main__":
    unittest.main()
