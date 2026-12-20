"""Offline tests for scripts/prices.py: no network with a fresh cache, failures are reported and never zero prices.

poe.ninja is replaced by a fake (_get_json), the cache folder by a temporary one. Run from the skill folder:
  py -I -B tests/test_prices_offline.py
"""
import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import prices  # noqa: E402

LEAGUE = "Test League"


def overview(t):
    """A poe.ninja exchange overview with one item per type."""
    return {"core": {"rates": {"exalted": 300, "chaos": 20}},
            "items": [{"id": f"{t}-1", "name": f"{t} Thing", "category": t}],
            "lines": [{"id": f"{t}-1", "primaryValue": 0.5, "volumePrimaryValue": 100}]}


class FakeNinja:
    def __init__(self, fail=(), no_rates=False):
        self.calls, self.fail, self.no_rates = [], set(fail), no_rates

    def __call__(self, url):
        self.calls.append(url)
        if "index-state" in url:
            if "ALL" in self.fail:
                raise OSError("offline")
            return {"economyLeagues": [{"name": "Standard"}, {"name": "HC " + LEAGUE, "hardcore": True},
                                       {"name": LEAGUE, "indexed": True}]}
        t = url.split("type=")[1]
        if "ALL" in self.fail or t in self.fail:
            raise OSError(f"{t} failed")
        o = overview(t)
        if self.no_rates:
            o["core"] = {}
        return o


class PricesOffline(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="poe2prices_"))
        self.saved = (prices.CACHE, prices._get_json, list(prices.WARNINGS))
        prices.CACHE = self.tmp
        prices.WARNINGS.clear()
        self.ninja = FakeNinja()
        prices._get_json = self.ninja

    def tearDown(self):
        prices.CACHE, prices._get_json, w = self.saved
        prices.WARNINGS[:] = w
        shutil.rmtree(self.tmp, ignore_errors=True)

    def age(self, path, hours):
        d = json.loads(path.read_text(encoding="utf-8"))
        d["fetched_at" if "fetched_at" in d else "checked_at"] -= hours * 3600
        path.write_text(json.dumps(d), encoding="utf-8")

    def test_first_fetch_then_fresh_cache_sends_nothing(self):
        p = prices.Prices()
        self.assertEqual(p.data["league"], LEAGUE)
        self.assertEqual(len(self.ninja.calls), 1 + len(prices.TYPES))
        self.ninja.calls.clear()
        p = prices.Prices()
        self.assertEqual(self.ninja.calls, [])                       # league and prices from the cache
        self.assertAlmostEqual(p.get("Currency Thing")["chaos"], 10.0)

    def test_league_from_price_cache_when_league_file_missing(self):
        prices.Prices()
        (self.tmp / "league.json").unlink()
        self.ninja.calls.clear()
        prices.Prices()
        self.assertEqual(self.ninja.calls, [])

    def test_ninja_down_uses_old_cache_and_does_not_overwrite_it(self):
        prices.Prices()
        f = self.tmp / (LEAGUE.replace(" ", "_") + ".json")
        self.age(f, 3)
        self.age(self.tmp / "league.json", 7)
        before = f.read_text(encoding="utf-8")
        self.ninja.fail = {"ALL"}
        p = prices.Prices()
        self.assertEqual(f.read_text(encoding="utf-8"), before)
        self.assertAlmostEqual(p.get("Currency Thing")["chaos"], 10.0)
        self.assertTrue(any("unreachable" in w and "3.0 h" in w for w in p.warnings), p.warnings)
        self.assertTrue(any("last known league" in w for w in p.warnings), p.warnings)

    def test_partial_refresh_keeps_old_prices_of_failed_types(self):
        prices.Prices()
        self.age(self.tmp / (LEAGUE.replace(" ", "_") + ".json"), 2)
        self.ninja.fail = {"Ritual"}
        p = prices.Prices()
        r = p.get("Ritual Thing")
        self.assertIsNotNone(r)
        self.assertTrue(r["stale_since"])
        self.assertFalse(r["reliable"])
        self.assertTrue(any("Ritual" in w for w in p.warnings))

    def test_no_rates_gives_none_not_zero(self):
        self.ninja.no_rates = True
        p = prices.Prices()
        r = p.get("Currency Thing")
        self.assertEqual(r["div"], 0.5)
        self.assertIsNone(r["chaos"])
        self.assertIsNone(r["ex"])
        self.assertTrue(any("no exchange rates" in w for w in p.warnings))

    def test_no_cache_and_no_network_is_an_error(self):
        self.ninja.fail = {"ALL"}
        with self.assertRaises(RuntimeError):
            prices.Prices()


if __name__ == "__main__":
    unittest.main(verbosity=2)
