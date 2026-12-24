import unittest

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


if __name__ == "__main__":
    unittest.main()
