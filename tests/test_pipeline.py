import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
FX = ROOT / "tests" / "fixtures"

from mib import ai, brief, crosscheck, fetchers  # noqa: E402


class Parsers(unittest.TestCase):
    def test_worldbank(self):
        v = fetchers.parse_worldbank(json.loads((FX / "worldbank.json").read_text()))
        self.assertEqual(v["2024"], 10.44)

    def test_imf_drops_forecasts(self):
        v = fetchers.parse_imf(json.loads((FX / "imf.json").read_text()), "PCPIPCH", last_year=2025)
        self.assertNotIn("2031", v)
        self.assertEqual(v["2024"], 10.5)

    def test_jsonstat_sums_products(self):
        v = fetchers.parse_jsonstat_by_year(json.loads((FX / "comext.json").read_text()))
        self.assertEqual(v["2023"], 19e9)
        self.assertEqual(v["2024"], 18.4e9)

    def test_rss(self):
        items = brief.parse_feed((FX / "feed_a.xml").read_bytes(), "Outlet A")
        self.assertEqual(len(items), 3)
        self.assertTrue(items[0]["published"].startswith("2026-12-10"))


class Crosscheck(unittest.TestCase):
    ind = {"tolerance_abs": 0.5}

    def test_two_sources_agree(self):
        r = crosscheck.crosscheck_series(self.ind, [
            {"publisher": "WB", "values": {"2024": 10.44}}, {"publisher": "IMF", "values": {"2024": 10.5}}])
        self.assertEqual(r["status"], "recoupe")

    def test_disagree(self):
        r = crosscheck.crosscheck_series(self.ind, [
            {"publisher": "WB", "values": {"2024": 10.44}}, {"publisher": "IMF", "values": {"2024": 12.0}}])
        self.assertEqual(r["status"], "a_confirmer")
        self.assertTrue(r["divergence"])

    def test_single_source(self):
        r = crosscheck.crosscheck_series(self.ind, [{"publisher": "WB", "values": {"2024": 10.44}}])
        self.assertEqual(r["status"], "a_confirmer")

    def test_same_publisher_is_not_independent(self):
        r = crosscheck.crosscheck_series(self.ind, [
            {"publisher": "WB", "values": {"2024": 1.0}}, {"publisher": "wb", "values": {"2024": 1.0}}])
        self.assertEqual(r["status"], "a_confirmer")

    def test_fact(self):
        fact = {"value": 17000, "sources": [{"publisher": "A", "value": 17000}, {"publisher": "B", "value": 17000},
                                            {"publisher": "C", "value": 17500}]}
        r = crosscheck.crosscheck_fact(fact)
        self.assertEqual(r["status"], "recoupe")
        self.assertTrue(r["divergence"])

    def test_anomaly(self):
        self.assertTrue(crosscheck.is_anomaly({"year": "2024", "value": 10}, {"year": "2024", "value": 20}, 0.25))
        self.assertFalse(crosscheck.is_anomaly({"year": "2023", "value": 10}, {"year": "2024", "value": 20}, 0.25))


class Guards(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual(ai.numbers_in("Tk 17,000 soit 17 000 takas, +36 %"), {"17000", "36"})

    def test_invented_number_rejected(self):
        p = ai.check_text("Le salaire passe à 18 000 takas.", "Tk 17,000", "fr")
        self.assertTrue(any("18000" in x for x in p))

    def test_forbidden_word(self):
        p = ai.check_text("Un label éthique.", "", "fr")
        self.assertTrue(any("label" in x for x in p))

    def test_ok(self):
        self.assertEqual(ai.check_text("Le salaire minimum passe à 17 000 takas.", "Tk 17,000", "fr"), [])


class Clustering(unittest.TestCase):
    def test_two_outlets_same_story(self):
        a = brief.parse_feed((FX / "feed_a.xml").read_bytes(), "Outlet A")
        b = brief.parse_feed((FX / "feed_b.xml").read_bytes(), "Outlet B")
        conf = json.loads((ROOT / "config" / "feeds.json").read_text())
        rel = [x for x in a + b if brief.relevant(x, conf)]
        self.assertFalse(any("Cricket" in x["title"] for x in rel))
        groups = brief.cluster(rel)
        multi = [g for g in groups if len(brief.outlets(g)) >= 2]
        self.assertEqual(len(multi), 1)
        self.assertIn("17,000", multi[0][0]["title"])


if __name__ == "__main__":
    unittest.main()
