"""Offline tests for the simulator and craft.Session on the cached Craft of Exile data (no network, no prices).

Run from the skill folder:  py -I -B tests/test_sim_offline.py
Needs cache/<patch>/ from an earlier `py -I scripts/coe_data.py fetch`; the tests are skipped without it.
"""
import random
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))
import craft  # noqa: E402
import sim  # noqa: E402

TIARA = (Path(__file__).resolve().parent / "items" / "tiara.txt")
HAVE_DATA = (SKILL / "cache" / "CURRENT").exists()


@unittest.skipUnless(HAVE_DATA, "no cached Craft of Exile data")
class SimOffline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = craft.Session(prices=False)

    def tiara(self):
        item, warnings = __import__("itemtext").ItemTextParser(self.s.engine).parse(TIARA.read_text(encoding="utf-8"))
        return item, warnings

    def test_tiara_parses(self):
        item, warnings = self.tiara()
        self.assertEqual(item.ilvl, 81)
        self.assertEqual((item.open(sim.PREFIX), item.open(sim.SUFFIX)), (1, 1))
        self.assertEqual(warnings, [])

    def test_missing_item_level_is_reported(self):
        text = "\n".join(l for l in TIARA.read_text(encoding="utf-8").splitlines() if not l.startswith("Item Level"))
        item, warnings = __import__("itemtext").ItemTextParser(self.s.engine).parse(text)
        self.assertEqual(item.ilvl, 82)
        self.assertTrue(any("Item Level" in w for w in warnings), warnings)

    def test_greater_exaltation_needs_two_open_slots(self):
        item, _ = self.tiara()                                   # 1 open prefix + 1 open suffix
        rng = random.Random(1)
        e = self.s.engine
        it = item.copy()
        e.exalt(it, rng, omens=["Omen of Greater Exaltation"])  # 2 open in total: allowed
        self.assertEqual(len(it.mods), len(item.mods) + 2)
        it = item.copy()
        with self.assertRaises(sim.CraftError):                 # only 1 open prefix
            e.exalt(it, rng, omens=["Omen of Greater Exaltation", "Omen of Sinistral Exaltation"])
        it = item.copy()
        e.exalt(it, rng, omens=["Omen of Sinistral Exaltation"])  # now P0 S1
        with self.assertRaises(sim.CraftError):
            e.exalt(it, rng, omens=["Omen of Greater Exaltation"])

    def test_wilson_interval(self):
        lo, hi = craft.wilson(0, 10000)
        self.assertEqual(lo, 0.0)
        self.assertGreater(hi, 0.0002)                          # not the collapsed [0, 0]
        lo, hi = craft.wilson(5000, 10000)
        self.assertAlmostEqual((lo + hi) / 2, 0.5, places=3)
        self.assertLess(hi - lo, 0.02)

    def test_weapon_dps_scores_at_least_q20(self):
        e = self.s.engine
        w = e.new_item("Greatsword", 82)
        w.rarity = sim.RARE
        w.quality = 8
        at_default = self.s.weapon_dps(w)
        self.assertAlmostEqual(at_default, self.s.weapon_dps(w, quality=20))
        self.assertLess(self.s.weapon_dps(w, quality=8), at_default)
        w.quality = 25
        self.assertAlmostEqual(self.s.weapon_dps(w), self.s.weapon_dps(w, quality=25))

    def test_frontier_skips_uniques(self):
        e = self.s.engine
        it = e.new_item("Greatsword", 82)
        rows = [{"price_chaos": 5, "item": it, "rarity": "Unique", "name": "u", "mods": []},
                {"price_chaos": 9, "item": it, "rarity": "Rare", "name": "r", "mods": []}]
        fr = self.s.market_frontier(rows, lambda x: 1)
        self.assertEqual([x["listing"]["name"] for x in fr], ["r"])


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestFmt(unittest.TestCase):
    def test_small_sums_are_not_zero(self):
        class Fixed(craft.Session):                 # 1 div = 23.3 chaos, no prices needed
            chaos_per_div = 23.3
        s = Fixed.__new__(Fixed)
        self.assertEqual(s.fmt(1154), "1,154 chaos (49.53 div)")
        self.assertEqual(s.fmt(5.37), "5.4 chaos (0.23 div)")
        self.assertEqual(s.fmt(0.068), "0.07 chaos (0.003 div)")
        self.assertEqual(s.fmt(0.001), "<0.01 chaos (<0.0001 div)")
        self.assertEqual(s.fmt(0), "0 chaos (0.00 div)")
        self.assertEqual(s.fmt(None), "?")
