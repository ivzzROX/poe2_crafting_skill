"""Offline tests for trade.Trade.parse (trade listing -> simulator item). No network: the listings are built here.

Run from the skill folder:  py -I -B -m unittest tests.test_parse_offline
"""
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))
import craft  # noqa: E402
import trade  # noqa: E402

HAVE_DATA = (SKILL / "cache" / "CURRENT").exists()


def _no_network(*a, **k):
    raise AssertionError("network call attempted in an offline test")


def listing(*lines, base="Reaping Staff", ilvl=81):
    """A trade2 fetch result with the given explicit lines: (description, domain, affix name, tier, level)."""
    mods = [{"description": d, "domain": dom, "flags": {dom: True} if dom != "explicit" else {},
             "mods": [{"name": n, "tier": t, "level": lvl}]} for d, dom, n, t, lvl in lines]
    return {"id": "x", "item": {"baseType": base, "ilvl": ilvl, "rarity": "Rare", "explicitMods": mods},
            "listing": {}}


@unittest.skipUnless(HAVE_DATA, "no cached Craft of Exile data")
class ParseDesecrated(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        trade.urllib.request.urlopen = _no_network
        cls.tr = craft.Session(prices=False).trade(league="Standard")

    def groups(self, x):
        li = self.tr.parse(x)
        return [m.group for m in li["item"].mods], li["unknown_mods"]

    def test_same_name_and_level_is_told_apart_by_text(self):
        # Reaping Staff: three desecrated prefixes "Amanamu's", level 65 (groups 829, 855, 856). Before the fix the
        # index kept only the last one, so the cost-Life line was read as Extra Chaos Damage (bug report 2026-12-20).
        cases = {"74% more [Spell] Damage with [Spell|Spells] that cost Life": 829,
                 "+40 to [Spirit]": 855,
                 "Gain 45% of Damage as Extra [Chaos] Damage": 856}
        for text, gid in cases.items():
            with self.subTest(text=text):
                got, unknown = self.groups(listing((text, "desecrated", "Amanamu's", "P1", 65)))
                self.assertEqual(got, [gid])
                self.assertEqual(unknown, [])

    def test_ambiguous_text_is_reported_not_guessed(self):
        got, unknown = self.groups(listing(("Some line that matches none of them", "desecrated", "Amanamu's", "P1", 65)))
        self.assertEqual(got, [None])
        self.assertEqual(len(unknown), 1)

    def test_suffix_side_too(self):
        got, _ = self.groups(listing(("+12% to [Block] chance", "desecrated", "of Amanamu", "S1", 65)))
        self.assertEqual(got, [859])


if __name__ == "__main__":
    unittest.main()
