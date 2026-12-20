"""Offline tests for scripts/sellcraft.py on the Ancestral Tiara (no network, no poe.ninja prices).

Run from the skill folder:  py -I -B -m unittest discover -s tests -p "test_*.py"
Needs cache/<patch>/ (Craft of Exile) and cache/trade/data_*.json (trade stat ids) from earlier runs.
"""
import json
import sys
import unittest
import urllib.parse
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True
SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))
import craft  # noqa: E402
import sellcraft  # noqa: E402
import sim  # noqa: E402
import trade  # noqa: E402

TIARA = Path(__file__).resolve().parent / "items" / "tiara.txt"
HAVE_DATA = (SKILL / "cache" / "CURRENT").exists()
HAVE_TRADE_DATA = (SKILL / "cache" / "trade" / "data_stats.json").exists()


def _no_network(*a, **k):
    raise AssertionError("network call attempted in an offline test")


@unittest.skipUnless(HAVE_DATA, "no cached Craft of Exile data")
class SaleCheckOffline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._urlopen, urllib.request.urlopen = urllib.request.urlopen, _no_network
        cls._plan, trade.PLAN_ONLY = trade.PLAN_ONLY, True        # trade data from the cache, any age
        cls.sc = sellcraft.SaleCheck(session=craft.Session(prices=False), key_groups=[291, 97], good={"eleres": 36})
        cls.item = cls.sc.s.item_from_text(TIARA.read_text(encoding="utf-8"))
        cls.res = cls.sc.analyse(cls.item)
        cls.rows = {r["act"]["name"]: r for r in cls.res["rows"]}

    @classmethod
    def tearDownClass(cls):
        urllib.request.urlopen, trade.PLAN_ONLY = cls._urlopen, cls._plan

    def test_outcome_classes_sum_to_one(self):
        for name, r in self.rows.items():
            o = r["out"]
            self.assertAlmostEqual(sum(o["valued"].values()) + o["total"] + o["junk"], 1.0, places=6, msg=name)

    def test_sinistral_exalt_odds(self):
        o = self.rows["Exalted Orb + Omen of Sinistral Exaltation"]["out"]
        self.assertAlmostEqual(o["valued"]["111"], 0.0728, places=3)    # Rarity prefix: always valued
        self.assertAlmostEqual(o["total"], 0.291, places=2)              # %ES + Life / Mana hybrids raise ES
        lo, hi = o["total_to"]["es"]
        self.assertTrue(419 < lo < hi <= 520, (lo, hi))

    def test_res_mods_valued_only_by_threshold(self):
        o = self.rows["Exalted Orb + Omen of Dextral Exaltation"]["out"]
        self.assertAlmostEqual(o["valued"]["eleres"], 0.057, places=2)  # top ele res tiers only (>= 36)
        plain = sellcraft.SaleCheck(session=self.sc.s, key_groups=[291, 97], good={})
        o2 = plain.outcomes(self.item, plain.actions(self.item)[3], plain.totals(self.item))
        self.assertNotIn("eleres", o2["valued"])                       # not valued unless the user says so

    def test_actions_for_this_tiara(self):
        names = list(self.rows)
        self.assertIn("Exalted Orb + Omen of Greater Exaltation (2 mods)", names)
        self.assertFalse(any("Greater Exaltation + Omen of Sinistral" in n for n in names))  # 1 open prefix
        self.assertFalse(any("Necromancy" in n for n in names))          # already has a desecrated mod

    def test_costs_unknown_without_prices(self):
        for r in self.res["rows"]:
            self.assertIsNone(r["cost"])
            self.assertTrue(r["unpriced"])

    def test_ev_needs_every_price(self):
        r = self.rows["Exalted Orb + Omen of Sinistral Exaltation"]
        ev, missing = self.sc.ev(r, {"asis": 130, "miss": 110})
        self.assertIsNone(ev)
        self.assertEqual(set(missing), {"111", "total-prefix"})
        ev, missing = self.sc.ev(r, {"miss": 110, "111": 400, "total": 140})
        o = r["out"]
        self.assertAlmostEqual(ev, o["valued"]["111"] * 400 + o["total"] * 140 + o["junk"] * 110)
        self.assertEqual(missing, [])

    def test_parse_prices(self):
        p = sellcraft.parse_prices("asis=6d,miss=110,111=20div", chaos_per_div=22.0)
        self.assertEqual(p, {"asis": 132.0, "miss": 110.0, "111": 440.0})
        self.assertEqual(sellcraft.parse_good("111:1,eleres:36,110"), {111: 1, "eleres": 36.0, 110: None})

    @unittest.skipUnless(HAVE_TRADE_DATA, "no cached trade stat data")
    def test_as_is_link(self):
        st = self.sc.states(self.item, self.res["rows"], self.res["totals"])
        key, label, reqs, op, os_, eq = st[0]
        self.assertEqual((key, op, os_), ("asis", 1, 1))
        url, note = self.sc.link(self.item, reqs, op, os_, eq)
        q = json.loads(urllib.parse.unquote(url.split("?q=", 1)[1]))["query"]
        self.assertEqual(q["status"]["option"], "securable")
        self.assertEqual(q["filters"]["equipment_filters"]["filters"]["es"]["min"], 377)   # 419 - 10%
        empties = {f["id"]: f["value"]["min"] for g in q["stats"] for f in g["filters"] if "empty" in f["id"]}
        self.assertEqual(empties, {"pseudo.pseudo_number_of_empty_prefix_mods": 1,
                                   "pseudo.pseudo_number_of_empty_suffix_mods": 1})
        keys = {s[0] for s in st}
        self.assertTrue({"miss-prefix", "miss-suffix", "111", "eleres", "total-prefix", "full"} <= keys, keys)


if __name__ == "__main__":
    unittest.main()
