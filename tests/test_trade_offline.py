"""Offline tests for scripts/trade.py: cache, plan mode, request accounting and the one-process lock.

Nothing here touches the network or the real cache: urlopen is replaced by a fake trade server and CACHE points to
a temporary folder (the trade reference data - stats, static, leagues - is copied into it when present, else a
minimal stub is written). Run from the skill folder:  py -I -B tests/test_trade_offline.py
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "scripts"))
import trade  # noqa: E402

REAL_CACHE = SKILL / "cache" / "trade"


class FakeResponse:
    def __init__(self, payload, status=200):
        self.status = status
        self.headers = {}
        self._body = json.dumps(payload).encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeServer:
    """Answers trade2 search and fetch like the real API: a search returns `n` ids, a fetch returns one listing
    per id (None for ids listed in `gone`)."""

    def __init__(self, n=35, gone=()):
        self.n, self.gone, self.calls = n, set(gone), []

    def __call__(self, req, timeout=30):
        url = req.full_url
        if "/search/" in url:
            self.calls.append("search")
            return FakeResponse({"id": "Q1", "total": self.n, "result": [f"id{i}" for i in range(self.n)]})
        if "/fetch/" in url:
            self.calls.append("fetch")
            ids = url.split("/fetch/")[1].split("?")[0].split(",")
            return FakeResponse({"result": [None if i in self.gone else
                                            {"id": i, "item": {}, "listing": {}} for i in ids]})
        raise AssertionError("unexpected request " + url)


class TradeOffline(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="poe2trade_"))
        for name in ("data_leagues.json",):
            if (REAL_CACHE / name).exists():
                shutil.copy(REAL_CACHE / name, self.tmp / name)
            else:
                (self.tmp / name).write_text(json.dumps([{"id": "Test League", "realm": "poe2"}]))
        self.saved = (trade.CACHE, trade.PLAN_ONLY, trade.RateLimiter.TRADE_GAP, dict(trade.RateLimiter.COLD_GAP),
                      dict(trade.RateLimiter.MIN_GAP), trade.urllib.request.urlopen, trade.TradeLock._fh)
        trade.CACHE = self.tmp
        trade.PLAN_ONLY = False
        trade.RateLimiter.TRADE_GAP = 0.0
        trade.RateLimiter.COLD_GAP = {k: 0.0 for k in trade.RateLimiter.COLD_GAP}
        trade.RateLimiter.MIN_GAP = {k: 0.0 for k in trade.RateLimiter.MIN_GAP}
        trade.TradeLock._fh = None
        for k in trade.STATS:
            trade.STATS[k] = 0
        self.server = FakeServer()
        trade.urllib.request.urlopen = self.server
        # a Trade without the CoE engine: search() needs only the league, parse() is stubbed
        self.tr = trade.Trade.__new__(trade.Trade)
        self.tr.rl = trade.RateLimiter(verbose=False)
        self.tr._league = "Test League"
        self.tr.verbose = False
        self.tr.parse = lambda x: x["id"]

    def tearDown(self):
        (trade.CACHE, trade.PLAN_ONLY, trade.RateLimiter.TRADE_GAP, trade.RateLimiter.COLD_GAP,
         trade.RateLimiter.MIN_GAP, trade.urllib.request.urlopen, fh) = self.saved
        if trade.TradeLock._fh is not None:
            trade.TradeLock._fh.close()
        trade.TradeLock._fh = fh
        shutil.rmtree(self.tmp, ignore_errors=True)

    def q(self, tag="a"):
        return {"query": {"type": "Ancestral Tiara", "tag": tag}, "sort": {"price": "asc"}}

    def test_first_search_counts_search_and_fetches(self):
        res = self.tr.search(self.q(), limit=20)
        self.assertEqual(self.server.calls, ["search", "fetch", "fetch"])
        self.assertEqual(res["listings"], [f"id{i}" for i in range(20)])
        self.assertEqual((trade.STATS["search"], trade.STATS["fetch"]), (1, 2))

    def test_same_query_other_limit_reuses_search(self):
        """The cache key no longer contains the limit: a bigger limit fetches only the missing listings."""
        self.tr.search(self.q(), limit=10)
        self.tr.search(self.q(), limit=30)
        self.assertEqual(self.server.calls, ["search", "fetch", "fetch", "fetch"])
        res = self.tr.search(self.q(), limit=5)
        self.assertEqual(len(self.server.calls), 4)                        # smaller limit: cache only
        self.assertEqual(res["listings"], [f"id{i}" for i in range(5)])
        self.assertEqual(trade.STATS["cache"], 1)

    def test_extend_after_extend_ttl_searches_again(self):
        self.tr.search(self.q(), limit=10)
        f = next(self.tmp.glob("s_*.json"))
        raw = json.loads(f.read_text())
        raw["t"] -= trade.EXTEND_TTL + 5                                    # query id too old to fetch with
        f.write_text(json.dumps(raw))
        self.tr.search(self.q(), limit=20)
        self.assertEqual(self.server.calls, ["search", "fetch", "search", "fetch", "fetch"])

    def test_ttl_and_fresh(self):
        self.tr.search(self.q(), limit=10)
        self.tr.search(self.q(), limit=10)
        self.assertEqual(self.server.calls.count("search"), 1)
        self.tr.search(self.q(), limit=10, ttl=0)                           # --fresh
        self.assertEqual(self.server.calls.count("search"), 2)

    def test_gone_listings_are_not_refetched(self):
        self.server.gone = {"id3"}
        res = self.tr.search(self.q(), limit=10)
        self.assertNotIn("id3", res["listings"])
        self.assertEqual(len(res["listings"]), 9)
        self.tr.search(self.q(), limit=10)
        self.assertEqual(self.server.calls, ["search", "fetch"])

    def test_cache_only_never_sends(self):
        self.assertIsNone(self.tr.search(self.q("x"), limit=10, cache_only=True))
        self.tr.search(self.q(), limit=10)
        res = self.tr.search(self.q(), limit=30, cache_only=True)            # more wanted: still nothing sent
        self.assertEqual(len(res["listings"]), 10)
        self.assertEqual(self.server.calls, ["search", "fetch"])

    def test_plan_mode_counts_and_sends_nothing(self):
        self.tr.search(self.q("cached"), limit=10)
        sent = len(self.server.calls)
        trade.PLAN_ONLY = True
        res = self.tr.search(self.q("new"), limit=30)
        self.assertTrue(res["planned"])
        self.tr.search(self.q("cached"), limit=10)                            # fully cached: free
        self.tr.search(self.q("cached"), limit=25)                            # 15 more listings: 2 fetches
        self.assertEqual(len(self.server.calls), sent)
        self.assertEqual((trade.STATS["planned_search"], trade.STATS["planned_fetch"], trade.STATS["cache"]),
                         (1, 3 + 2, 1))
        with self.assertRaises(RuntimeError):
            self.tr._http("https://example.invalid", policy="search")         # safety net

    def test_report_line(self):
        self.tr.search(self.q(), limit=10)
        err = io.StringIO()
        old, sys.stderr = sys.stderr, err
        try:
            trade._report()
        finally:
            sys.stderr = old
        self.assertIn("1 searches + 1 fetches + 0 data", err.getvalue())

    def test_lock_is_taken_and_second_process_is_refused(self):
        self.tr.search(self.q(), limit=10)
        self.assertIsNotNone(trade.TradeLock._fh)
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import trade; from pathlib import Path;"
                "trade.CACHE = Path(sys.argv[2]);\n"
                "try:\n    trade.TradeLock.acquire(); print('ACQUIRED')\n"
                "except trade.TradeBusy as e:\n    print('BUSY', e)")
        out = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(SKILL / "scripts"), str(self.tmp)],
                             capture_output=True, text=True, timeout=60).stdout
        self.assertTrue(out.startswith("BUSY"), out)
        self.assertIn(f"pid {os.getpid()}", out)
        trade.TradeLock._fh.close()
        trade.TradeLock._fh = None
        out = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(SKILL / "scripts"), str(self.tmp)],
                             capture_output=True, text=True, timeout=60).stdout
        self.assertTrue(out.startswith("ACQUIRED"), out)

    def test_constructor_sends_nothing(self):
        """Trade() must not reach the network: the league is resolved on first use, from the cached list."""
        t = trade.Trade.__new__(trade.Trade)
        t._league = None
        t.rl = trade.RateLimiter(verbose=False)
        self.assertTrue(t.league)
        self.assertEqual(self.server.calls, [])

    def test_old_cache_files_are_pruned(self):
        old = self.tmp / "search_deadbeef.json"
        old.write_text("{}")
        past = time.time() - (trade.PRUNE_DAYS + 1) * 86400
        os.utime(old, (past, past))
        fresh = self.tmp / "s_cafe.json"
        fresh.write_text("{}")
        trade.Trade._prune()
        self.assertFalse(old.exists())
        self.assertTrue(fresh.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
