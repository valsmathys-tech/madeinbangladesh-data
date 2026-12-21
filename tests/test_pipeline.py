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

from mib import ai, brief, crosscheck, fetchers, site  # noqa: E402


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



class WeeklySelection(unittest.TestCase):
    def _g(self, outlets, importance, date="2026-12-10"):
        return {"items": [{"outlet": o, "title": f"Story {o} {importance} {i}", "summary": "", "url": f"https://x/{o}{importance}{i}",
                           "published": date} for i, o in enumerate(outlets)], "importance": importance}

    def test_importance_first_then_cross_checked(self):
        groups = [self._g(["A"], 5), self._g(["A", "B"], 2), self._g(["C"], 2), self._g(["D"], 4), self._g(["E"], 3),
                  self._g(["F", "G"], 4)]
        cands, left = brief.select(groups, max_items=5, max_single=2)
        self.assertEqual([g["importance"] for g in cands], [5, 4, 4, 3, 2])
        self.assertEqual(len(brief.outlets(cands[1]["items"])), 2)  # à importance égale, le recoupé passe devant
        self.assertEqual(len(left), 1)

    def test_minor_single_source_left_aside(self):
        cands, left = brief.select([self._g(["A"], 2)], max_items=5, max_single=3)
        self.assertEqual(cands, [])

    def test_rejected_topic_gives_its_place(self):
        tmp = Path(tempfile.mkdtemp())
        today = brief.now().date().isoformat()
        (tmp / "pool").mkdir(); (tmp / "briefs").mkdir()
        (tmp / "pool" / "reserve.json").write_text(json.dumps({"items": []}))
        groups = [self._g(["A", "B"], 5, today), self._g(["C"], 4, today), self._g(["D"], 3, today)]
        calls = []

        def fake_write(group, deja=None):
            calls.append(len(group))
            if len(group) == 2:
                return {"rejected": "Même sujet qu'un autre sujet déjà écrit."}
            return {"fr": {"title": group[0]["title"], "summary": "s"}, "en": {"title": "t", "summary": "s"}}
        with mock.patch.object(brief, "DATA", tmp), mock.patch.object(brief, "POOL", tmp / "pool"), \
                mock.patch.object(brief, "ai_cluster", return_value=groups), \
                mock.patch.object(brief.ai, "provider", return_value="anthropic"), \
                mock.patch.object(brief, "write_item", side_effect=fake_write), \
                mock.patch.object(brief, "coherence", return_value=[]), \
                mock.patch.object(brief, "config", return_value={"max_brief_items": 2, "max_single_source_items": 3}), \
                mock.patch.object(brief.fulltext, "article_text", side_effect=lambda u: (u, "x" * 800)):
            r = brief.run({"articles_read": 3, "relevant": 3, "pool": 3, "feed_errors": []})
        self.assertEqual([i["status"] for i in r["brief"]["items"]], ["a_confirmer", "a_confirmer"])
        self.assertEqual(len(r["review"]["rejected"]), 1)
        shutil.rmtree(tmp)

    def _run(self, groups, max_items=5, site_extra=None):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "pool").mkdir(); (tmp / "briefs").mkdir()
        (tmp / "pool" / "reserve.json").write_text(json.dumps({"items": []}))
        written = lambda group, deja=None: {"fr": {"title": group[0]["title"], "summary": "s"}, "en": {"title": "t", "summary": "s"}}
        site = {"max_brief_items": max_items, "max_single_source_items": 3, **(site_extra or {})}
        with mock.patch.object(brief, "DATA", tmp), mock.patch.object(brief, "POOL", tmp / "pool"), \
                mock.patch.object(brief, "ai_cluster", return_value=groups), \
                mock.patch.object(brief.ai, "provider", return_value="anthropic"), \
                mock.patch.object(brief, "write_item", side_effect=written), \
                mock.patch.object(brief, "coherence", return_value=[]), \
                mock.patch.object(brief, "config", return_value=site), \
                mock.patch.object(brief.fulltext, "article_text", side_effect=lambda u: (u, "x" * 800)):
            r = brief.run({"articles_read": 9, "relevant": 9, "pool": 9, "feed_errors": []})
        shutil.rmtree(tmp)
        return r

    def test_two_topics_per_story_at_most(self):
        today = brief.now().date().isoformat()
        groups = [dict(self._g([o, o + "2"], 5, today), fil="salaires 2026", theme="travail") for o in "ABCD"]
        groups.append(dict(self._g(["E", "F"], 3, today), fil="coton", theme="commerce"))
        r = self._run(groups)
        fils = [i["fil"] for i in r["brief"]["items"]]
        self.assertEqual(fils.count("salaires 2026"), 2)
        self.assertIn("coton", fils)

    def test_last_place_goes_to_an_open_theme(self):
        today = brief.now().date().isoformat()
        groups = [dict(self._g([o, o + "2"], 5, today), fil=o, theme="travail") for o in "ABC"]
        groups.append(dict(self._g(["G"], 2, today), fil="solaire", theme="environnement"))
        r = self._run(groups, max_items=3)
        themes = [i["theme"] for i in r["brief"]["items"]]
        self.assertEqual(themes[-1], "environnement")
        self.assertEqual(len(themes), 3)

    def test_excluded_outlet(self):
        self.assertTrue(brief.excluded({"outlet": "The Cool Down"}, {"excluded_outlets": ["the cool down"]}))
        self.assertFalse(brief.excluded({"outlet": "New Age"}, {"excluded_outlets": ["The Cool Down"]}))

    def test_no_text_no_topic(self):
        tmp = Path(tempfile.mkdtemp())
        today = brief.now().date().isoformat()
        (tmp / "pool").mkdir(); (tmp / "briefs").mkdir()
        (tmp / "pool" / "reserve.json").write_text(json.dumps({"items": []}))
        groups = [self._g(["C"], 5, today), self._g(["D"], 4, today)]
        written = lambda group, deja=None: {"fr": {"title": group[0]["title"], "summary": "s"}, "en": {"title": "t", "summary": "s"}}
        text = lambda u: (u, "" if "/C" in u else "x" * 800)
        with mock.patch.object(brief, "DATA", tmp), mock.patch.object(brief, "POOL", tmp / "pool"), \
                mock.patch.object(brief, "ai_cluster", return_value=groups), \
                mock.patch.object(brief.ai, "provider", return_value="anthropic"), \
                mock.patch.object(brief, "write_item", side_effect=written), \
                mock.patch.object(brief, "coherence", return_value=[]), \
                mock.patch.object(brief, "config", return_value={"max_brief_items": 5, "max_single_source_items": 3}), \
                mock.patch.object(brief.fulltext, "article_text", side_effect=text):
            r = brief.run({"articles_read": 2, "relevant": 2, "pool": 2, "feed_errors": []})
        self.assertEqual([i["importance"] for i in r["brief"]["items"]], [4])
        self.assertIn("introuvable", r["review"]["rejected"][0]["reason"])
        shutil.rmtree(tmp)

    def test_pool_keeps_recent_and_dedupes(self):
        tmp = Path(tempfile.mkdtemp())
        with mock.patch.object(brief, "POOL", tmp):
            today = brief.now().date().isoformat()
            a = {"outlet": "A", "title": "T1", "url": "https://x/1?utm=1", "summary": "", "published": today}
            old = {"outlet": "B", "title": "T2", "url": "https://x/2", "summary": "", "published": "2020-01-01"}
            brief.pool_add([a, old])
            out = brief.pool_add([dict(a, url="https://x/1")])
            self.assertEqual([x["title"] for x in out], ["T1"])
        shutil.rmtree(tmp)

    def test_run_without_ai(self):
        tmp = Path(tempfile.mkdtemp())
        today = brief.now().date().isoformat()
        pool = {"items": [
            {"outlet": "Outlet A", "title": "Minimum wage for garment workers set at Tk 17,000", "url": "https://a/1", "summary": "", "published": today},
            {"outlet": "Outlet B", "title": "Garment workers minimum wage Tk 17,000 announced", "url": "https://b/1", "summary": "", "published": today}]}
        (tmp / "pool").mkdir()
        (tmp / "pool" / "reserve.json").write_text(json.dumps(pool))
        (tmp / "briefs").mkdir()
        with mock.patch.object(brief, "DATA", tmp), mock.patch.object(brief, "POOL", tmp / "pool"), \
                mock.patch.object(brief.ai, "provider", return_value=None), \
                mock.patch.object(brief.fulltext, "article_text", side_effect=lambda u: (u, "")):
            r = brief.run({"articles_read": 2, "relevant": 2, "pool": 2, "feed_errors": []})
        self.assertEqual(len(r["brief"]["items"]), 1)
        self.assertEqual(r["brief"]["items"][0]["status"], "recoupe")
        shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()


class NoToolMention(unittest.TestCase):
    def test_guard_blocks_tool_names(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "a.html").write_text('<meta name="robots" content="noindex">rédaction : anthropic:claude-haiku')
            with self.assertRaises(RuntimeError):
                site.check_no_tool_mention(Path(d))

    def test_guard_allows_clean_page(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "a.html").write_text('<meta name="robots" content="noindex">Relue avant publication. Daily, Raid.')
            site.check_no_tool_mention(Path(d))
