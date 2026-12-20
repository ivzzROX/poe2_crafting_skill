"""Official PoE2 trade search (pathofexile.com/trade2) for crafting bases and rares.

* Builds trade queries from crafting targets (craft.Req) using CoE mod data: stat ids are matched by text,
  tier requirements become minimum values (for "Adds # to #" the trade value is the average of both numbers).
* Every listing is converted back into an exact simulator Item (mods matched by affix name + level + side),
  so a listing can be fed straight into craft strategies ("buy this, finish with X").
* Respects the trade API rate limits (X-Rate-Limit-* headers, plus >= 15 s between any two trade requests) and
  caches search results for SEARCH_TTL (30 min; ttl=0 / --fresh re-queries). The cache is keyed by the query only:
  a later call that wants more listings fetches just the missing ones (within EXTEND_TTL) instead of searching again.
  Read-only: it never whispers or buys. No account/session cookie is used.
* ONE PROCESS AT A TIME: the first network request of a process takes cache/trade/trade.lock (held until exit, freed
  by the OS if the process dies); a second trade script fails at once with TradeBusy naming the holder.
* Accounting: at exit every process prints "[trade] network requests: ..." (searches / fetches / data, cache hits,
  seconds waited). PLAN MODE (env POE2_TRADE_PLAN=1, or trade.py --plan): nothing is sent - cached results are still
  used, every search that would go to the network is counted (1 search + up to ceil(limit / 10) fetches) and the
  total with its time at 15 s per request is printed at exit. Use it to tell the user the cost before a live run.
* INSTANT BUYOUT ONLY: status "securable" (= "Instant Buyout" in the official trade2 filter data, checked
  2026-12-18). The user does not negotiate; INSTANT_BUYOUT is forced in build_query - don't loosen it.
* Logged-out queries are capped in complexity (max 3 'count' stat groups; stat filters + stat groups <= 14, "and"
  groups and empty-affix filters included): fit_query_limits()
  narrows bigger queries (fewer domains, extra requirements on explicit mods only) and find() reports it in
  res["relaxed"]. Pass the most important requirement first - it keeps every domain unless it alone is too wide.

CLI examples:
  py -I trade.py base "Polished Bracers" --ilvl 82                         # white bases
  py -I trade.py rare "Polished Bracers" --mod "Physical Damage to Attacks:2" --mod "Critical Hit Chance:2" --open-suffix 1
  py -I trade.py rare "Polished Bracers" --mod "Attack Speed" --max-price 5 --limit 20
  py -I trade.py rare "Polished Bracers" --mod "Attack Speed" --plan       # cost only, nothing sent
"""
from __future__ import annotations

import argparse
import atexit
import hashlib
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sim import Engine, Item, Mod, PREFIX, SUFFIX, NORMAL, MAGIC, RARE, BASE_INF, DESECRATED_INF, BLOODMARK_INF, eleres_total, chaosres_total  # noqa: E402

API = "https://www.pathofexile.com/api/trade2"
WEB = "https://www.pathofexile.com/trade2/search/poe2"
INSTANT_BUYOUT = "securable"      # trade2 status option "Instant Buyout" (official filter data); the only one used
UA = {"User-Agent": "poe2-crafting-skill/0.1", "Accept": "application/json"}
CACHE = Path(__file__).resolve().parent.parent / "cache" / "trade"
DATA_TTL = 24 * 3600
SEARCH_TTL = 30 * 60              # reuse a search result this long (asking prices move slowly; ttl=0 re-queries)
EXTEND_TTL = 300                  # fetch more listings of a cached search with its query id only this soon after it
PRUNE_DAYS = 7                    # cached searches older than this are deleted
PLAN_ONLY = os.environ.get("POE2_TRADE_PLAN") == "1"   # count the requests a run would send, send nothing
# Requirements are searched on explicit.* ids only. Checked by the user 2026-12-20: the explicit filter also finds
# fractured and desecrated mods (tiara search: 33 listings with and without the fractured.* / desecrated.* ids),
# and every fractured / desecrated stat on trade has an explicit id too (data_stats: 0 of 4657 without one).
# Fewer filters per requirement -> logged-out queries are narrowed far less often.
STAT_DOMAINS = ("explicit",)
RARITY = {NORMAL: "normal", MAGIC: "magic", RARE: "rare"}
# Logged-out complexity limit ("Query is too complex", HTTP 400), probed 2026-12-18 on a Gold Amulet search:
# 3 count groups x 3 filters OK; 4 count groups (even 1 filter each) rejected; 3 count groups with 12 filters
# rejected; the same with 8 filters OK.
# 2026-12-20, Ancestral Tiara, as (stat filters of every type, stat groups of every type): (10, 4) OK twice,
# (9, 5) OK; (10, 5), (11, 4), (11, 5) rejected. One rule fits all of these and the 2026-12-18 probes (12 and 11 OK,
# 15 rejected): filters + groups <= 14, "and" groups and empty-affix pseudo filters included. Still a fitted rule,
# not a published one: re-probe if a narrowed query gets HTTP 400 again.
# 2026-12-20: equipment filters count too - 11 stat filters + 3 groups (14) + an "es" filter was rejected, the same
# shape with 9 stat filters passed; fit_query_limits(extra=...) counts each equipment filter as 1.
MAX_COUNT_GROUPS = 3
# CoE class label (without the "(INT)" attribute suffix) -> trade "category" filter, to search a whole item class
TRADE_CATEGORY = {
    "Helmets": "armour.helmet", "Body Armours": "armour.chest", "Gloves": "armour.gloves", "Boots": "armour.boots",
    "Quivers": "armour.quiver", "Tower Shields": "armour.towershield", "Targes": "armour.targe",
    "Crest Shields": "armour.crestshield", "Foci": "armour.focus", "Bucklers": "armour.buckler",
    "Amulets": "accessory.amulet", "Belts": "accessory.belt", "Rings": "accessory.ring",
    "Claws": "weapon.claw", "Daggers": "weapon.dagger", "One Hand Swords": "weapon.onesword",
    "One Hand Axes": "weapon.oneaxe", "One Hand Maces": "weapon.onemace", "Spears": "weapon.spear",
    "Flails": "weapon.flail", "Two Hand Swords": "weapon.twosword", "Two Hand Axes": "weapon.twoaxe",
    "Two Hand Maces": "weapon.twomace", "Quarterstaves": "weapon.warstaff", "Talismans": "weapon.talisman",
    "Bows": "weapon.bow", "Crossbows": "weapon.crossbow", "Wands": "weapon.wand", "Sceptres": "weapon.sceptre",
    "Staves": "weapon.staff", "Traps": "weapon.trap"}
MAX_QUERY_WEIGHT = 14          # stat filters + stat groups, all types


def _explicit(group):
    return [f for f in group["filters"] if f["id"].startswith("explicit.")]


def fit_query_limits(groups, extra_and=0, extra=0):
    """Shrink requirement stat groups (each a 'count >= 1' OR over stat ids x domains) to the logged-out limit:
    at most MAX_COUNT_GROUPS count groups and stat filters + stat groups <= MAX_QUERY_WEIGHT, counting the "and"
    group made here and one more "and" group of `extra_and` filters the caller adds (empty-affix pseudos), plus
    `extra` other filters that count (equipment filters: es / pdps / ...).
    Groups without any filter (no trade stat id for that mod) are left out and reported: the requirement is then
    checked on the returned listings only. Otherwise it only narrows the search (listings are re-verified against
    the target afterwards), in this order:
      (steps 1, 3, 4 only act when STAT_DOMAINS includes fractured / desecrated - not by default)
      1. drop fractured.* ids from all groups but the first if there are too many filters;
      2. groups beyond MAX_COUNT_GROUPS become explicit-only "and" filters - never the first group (callers pass
         the requirement that matters most first), single-stat groups before multi-stat ones, a multi-stat group
         keeps its first explicit id;
      3. still too many filters: drop desecrated.* ids from the last groups;
      4. a very wide first group: drop fractured.*, then desecrated.* ids from the first group too;
      5. still too many: the last count groups become explicit-only "and" filters too (never the first one).
    Returns (count_groups, and_filters, notes). Do NOT merge groups into one 'count >= N' group instead: count
    tallies matched filters, not requirements, and returns mostly irrelevant listings."""
    groups = [dict(g, filters=list(g["filters"])) for g in groups]
    notes, ands = [], []
    if any(not g["filters"] for g in groups):
        n = sum(1 for g in groups if not g["filters"])
        groups = [g for g in groups if g["filters"]]
        notes.append(f"{n} requirement(s) have no trade stat id: not searched, checked on the listings only")
    nfilt = lambda gs: sum(len(g["filters"]) for g in gs)       # noqa: E731

    def over():
        weight = (nfilt(groups) + len(groups) + len(ands) + (1 if ands else 0)
                  + extra_and + (1 if extra_and else 0) + extra)
        return weight > MAX_QUERY_WEIGHT

    if over() and len(groups) > 1:                              # only with fractured.* ids (STAT_DOMAINS)
        dropped = False
        for g in groups[1:]:                                    # the first requirement keeps every domain
            kept = [f for f in g["filters"] if not f["id"].startswith("fractured.")]
            dropped |= bool(kept) and len(kept) < len(g["filters"])
            g["filters"] = kept or g["filters"]
        if dropped:
            notes.append("fractured mods not searched (except for the first requirement)")
    if len(groups) > MAX_COUNT_GROUPS:
        order = sorted(range(1, len(groups)), key=lambda i: (len({f["id"] for f in _explicit(groups[i])}) != 1, -i))
        conv = set(order[:len(groups) - MAX_COUNT_GROUPS])
        for i in sorted(conv):
            ex = _explicit(groups[i])
            if ex:
                ands.append(ex[0])
        groups = [g for i, g in enumerate(groups) if i not in conv]
        notes.append(f"{len(conv)} requirement(s) searched on explicit mods only")
    for g in reversed(groups[1:]):
        if not over():
            break
        kept = [f for f in g["filters"] if not f["id"].startswith("desecrated.")]
        if kept and len(kept) < len(g["filters"]):
            g["filters"] = kept
            if "desecrated mods partly not searched" not in notes:
                notes.append("desecrated mods partly not searched")
    for dom in ("fractured.", "desecrated."):                   # the first group alone is too wide
        if not over():
            break
        kept = [f for f in groups[0]["filters"] if not f["id"].startswith(dom)]
        if kept and len(kept) < len(groups[0]["filters"]):
            groups[0]["filters"] = kept
            notes.append(f"first requirement: {dom[:-1]} mods not searched")
    moved = 0
    while over() and len(groups) > 1:                           # last resort: more groups -> one explicit "and"
        g = groups.pop()
        ex = _explicit(g)
        if ex and (len(g["filters"]) > 1 or ands):              # converting must lower the weight
            ands.append(ex[0])
            moved += 1
        else:
            notes.append("1 requirement not searched (too many filters), checked on the listings only")
    if moved:
        notes.append(f"{moved} more requirement(s) searched on explicit mods only")
    return groups, ands, notes


def _clean(text: str) -> str:
    """'[Critical|Critical Hit] Chance' -> 'Critical Hit Chance'; drop trade '(Local)' tags; lowercase."""
    text = re.sub(r"\[([^\]|]*)\|([^\]]*)\]", r"\2", str(text or ""))
    text = re.sub(r"\[([^\]]*)\]", r"\1", text)
    text = re.sub(r"\s*\((Local|Global)\)\s*$", "", text, flags=re.I)
    text = re.sub(r"[+-]?\d+(\.\d+)?", "#", text)
    text = text.replace("+#", "#").replace("-#", "#")
    return re.sub(r"\s+", " ", text).strip().lower()


# ------------------------------------------------------------ process-wide accounting and the one-process lock
STATS = {"search": 0, "fetch": 0, "data": 0, "refused": 0, "cache": 0, "waited": 0.0,
         "planned_search": 0, "planned_fetch": 0, "planned_data": 0}


def _report():
    """Printed at exit: what this process really sent to the trade API (or, in plan mode, would send)."""
    s = STATS
    gap = RateLimiter.TRADE_GAP
    if not PLAN_ONLY and s["search"] + s["fetch"] + s["data"] + s["refused"] + s["cache"]:
        print(f"[trade] network requests: {s['search']} searches + {s['fetch']} fetches + {s['data']} data"
              + (f", {s['refused']} refused (4xx)" if s["refused"] else "")
              + f"; answered from cache: {s['cache']}; waited for the rate limit {s['waited']:.0f} s", file=sys.stderr)
    n = s["planned_search"] + s["planned_fetch"] + s["planned_data"]
    if PLAN_ONLY and n + s["cache"]:
        print(f"[trade] PLAN ONLY, nothing was sent: a real run would send up to {s['planned_search']} searches +"
              f" {s['planned_fetch']} fetches" + (f" + {s['planned_data']} data" if s["planned_data"] else "")
              + f" = {n} requests, about {n * gap / 60:.1f} min at {gap:.0f} s per request"
              f" (answered from cache: {s['cache']})", file=sys.stderr)


atexit.register(_report)


class TradeBusy(RuntimeError):
    """Another process holds the trade lock."""


class TradeLock:
    """One process at a time on the trade API (the shared limiter state alone cannot stop two processes that read
    it at the same moment). Taken before the first network request of a process, held until it exits; the OS
    releases it when the process ends or crashes, so there is no stale lock. Byte 0 of cache/trade/trade.lock is
    locked; the holder writes who it is after it."""
    _fh = None

    @classmethod
    def acquire(cls):
        if cls._fh is not None:
            return
        CACHE.mkdir(parents=True, exist_ok=True)
        path = CACHE / "trade.lock"
        path.touch(exist_ok=True)
        fh = open(path, "r+b")
        try:
            fh.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.seek(1)
            who = fh.read(300).decode("utf-8", "replace").strip("\x00 \r\n")
            fh.close()
            raise TradeBusy("another script is using the trade API (" + (who or "unknown process") + "). Trade "
                            "scripts run one at a time: wait until it finishes, then run this one.") from None
        fh.seek(1)
        fh.truncate()
        fh.write(f"pid {os.getpid()}, since {time.strftime('%H:%M:%S')}: "
                 f"{' '.join(Path(a).name if i == 0 else a for i, a in enumerate(sys.argv))[:200]}".encode("utf-8"))
        fh.flush()
        cls._fh = fh


class RateLimiter:
    """Keeps every request below the strictest X-Rate-Limit rule the server announced for that policy.
    State (pending waits / lockouts) is stored in cache/trade/ratelimit.json, so a new run - or a second script
    started in parallel - respects a lockout earned by an earlier one instead of hitting 429 again (GGG extends
    lockouts for requests made while locked out)."""
    MIN_GAP = {"search": 2.5, "fetch": 0.5, "data": 0.5}   # seconds between calls, on top of the announced rules
    # before the server's rules are known (first call of a policy): a cautious gap. A burst of 10 fetches at 0.5 s
    # earned a 600 s lockout on 2026-12-20; afterwards calls are spread evenly over the strictest announced rule.
    COLD_GAP = {"search": 11.0, "fetch": 6.6, "data": 1.0}
    # an undeclared limit across search + fetch: on 2026-12-20 a fetch got 429 (Retry-After 600, no rate-limit
    # headers, error code 3) with every announced rule far from its limit (fetch 13/50 per 5 min, search 9/30) -
    # after 20 trade requests in ~2.5 min (17 in 2 min); a second one at a steady 10 s gap (31 requests in 5 min,
    # 4 min after the first ban ended). So all trade requests together keep at least TRADE_GAP s apart (user's
    # choice: 15 s), and a headerless 429 locks search and fetch both. See cache/trade/requests.log.
    # "data" (leagues / stats / static, cached 24 h) is paced with them too: whether the undeclared limit counts
    # those requests is unknown, and they are rare.
    TRADE = ("search", "fetch", "data")
    TRADE_GAP = 15.0

    def __init__(self, state_file: Path | None = None, verbose=True):
        self.file = state_file or (CACHE / "ratelimit.json")
        self.verbose = verbose
        self.wait_until, self.last, self.rules = {}, {}, {}
        self._load()

    def _load(self):
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
            for k, v in d.get("wait_until", {}).items():
                self.wait_until[k] = max(self.wait_until.get(k, 0), v)
            for k, v in d.get("last", {}).items():
                self.last[k] = max(self.last.get(k, 0), v)
            for k, v in d.get("rules", {}).items():
                self.rules[k] = [tuple(r) for r in v]
        except (OSError, ValueError):
            pass

    def _save(self):
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            self.file.write_text(json.dumps({"wait_until": self.wait_until, "last": self.last, "rules": self.rules}),
                                 encoding="utf-8")
        except OSError:
            pass

    def lock(self, policy, seconds):
        self.wait_until[policy] = max(self.wait_until.get(policy, 0), time.time() + seconds)
        self._save()

    def before(self, policy):
        self._load()                                   # another process may have been locked out meanwhile
        t = max(self.wait_until.get(policy, 0), self.last.get(policy, 0) + self.gap(policy)) - time.time()
        if policy in self.TRADE:
            t = max(t, max(self.last.get(p, 0) for p in self.TRADE) + self.TRADE_GAP - time.time())
        if t > 0:
            if self.verbose and t > 5:
                print(f"[trade] waiting {t:.0f}s for the {policy} rate limit", file=sys.stderr)
            time.sleep(t)
            STATS["waited"] += t
        self.last[policy] = time.time()
        self._save()

    def gap(self, policy):
        """Seconds between calls: even pacing under the strictest announced rule (10% margin), never below MIN_GAP;
        COLD_GAP while the rules are unknown."""
        # windows up to 5 minutes set the pace (2026-12-20: search 5/10s, 15/60s, 30/300s, 600/6h -> 11 s;
        # fetch 12/4s, 16/12s, 50/300s, 1000/6h -> 6.6 s). Pacing by the 1-minute windows only (0.8 s per fetch)
        # got a 429 with no rate-limit headers after ~6 fetches, well inside every announced rule - so stay at the
        # sustained 5-minute rate. The 6-hour windows are handled by after() (waits when two requests from the limit).
        rules = [r for r in self.rules.get(policy) or [] if r[1] <= 300]
        if not rules:
            return self.COLD_GAP.get(policy, 2.0)
        return max(self.MIN_GAP.get(policy, 1), max(period / hits for hits, period in rules) * 1.1)

    @staticmethod
    def scopes(headers):
        """[(scope, rules_str, state_str)] for every scope the server lists in X-Rate-Limit-Rules (developer docs:
        "Common rules are: ip, account, and client"; each has X-Rate-Limit-<rule> and X-Rate-Limit-<rule>-State).
        Rule a:b:c = max hits : period s : restriction s if broken; state a:b:c = hits : period : active restriction."""
        names = [x.strip() for x in (headers.get("X-Rate-Limit-Rules") or "ip").split(",") if x.strip()]
        out = []
        for n in names:
            r, st = headers.get(f"X-Rate-Limit-{n}"), headers.get(f"X-Rate-Limit-{n}-State")
            if r and st:
                out.append((n, r, st))
        return out

    def after(self, policy, headers):
        sc = self.scopes(headers)
        if not sc:
            return
        self.rules[policy] = [tuple(int(x) for x in r.split(":")[:2]) for _, rs, _ in sc for r in rs.split(",")]
        wait = 0.0
        for _, rules, state in sc:
            for rule, st in zip(rules.split(","), state.split(",")):
                hits, period, _ = (int(x) for x in rule.split(":"))
                cur, _, penalty = (int(x) for x in st.split(":"))
                if penalty:
                    wait = max(wait, penalty)
                elif cur >= hits - 2:                  # keep two requests of headroom: wait a full window
                    wait = max(wait, period)
        if wait:
            self.lock(policy, wait)


class Trade:
    _pruned = False

    def __init__(self, engine: Engine | None = None, league: str | None = None, prices=None, verbose=True):
        """No network here: the league is looked up (from the cached trade league list) on first use."""
        self.e = engine or Engine()
        self.coe = self.e.coe
        self.rl = RateLimiter(verbose=verbose)
        self.prices = prices
        self.verbose = verbose
        CACHE.mkdir(parents=True, exist_ok=True)
        self._league = league
        if not Trade._pruned:
            Trade._pruned = True
            self._prune()
        self._stats = None
        self._static = None
        self._mod_index = {}
        self.last_relaxed = []
        self.last_warnings = []

    # ------------------------------------------------------------ http
    @staticmethod
    def _log_request(policy, status, headers, note=""):
        """Append one line per trade request to cache/trade/requests.log: time, policy, HTTP status and every
        rate-limit header - the evidence for a 429 (which rule, how many hits were counted, or no headers at all)."""
        try:
            f = CACHE / "requests.log"
            if f.exists() and f.stat().st_size > 1_000_000:
                f.replace(f.with_suffix(".log.1"))
            rl = {k: v for k, v in (headers.items() if headers else [])
                  if k.lower().startswith("x-rate-limit") or k.lower() in ("retry-after", "server", "cf-ray")}
            with f.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "policy": policy, "status": status,
                                     **({"note": note} if note else {}), "headers": rl}) + "\n")
        except OSError:
            pass

    def _http(self, url, body=None, policy="data"):
        if PLAN_ONLY:
            raise RuntimeError("plan mode: a trade request was about to be sent (bug - plan mode must count, not send)")
        TradeLock.acquire()
        for attempt in range(3):
            self.rl.before(policy)
            req = urllib.request.Request(url, headers={**UA, **({"Content-Type": "application/json"} if body else {})},
                                         data=json.dumps(body).encode() if body is not None else None,
                                         method="POST" if body is not None else "GET")
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    self._log_request(policy, r.status, r.headers)
                    self.rl.after(policy, r.headers)
                    STATS[policy] = STATS.get(policy, 0) + 1
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as ex:
                STATS["refused"] += 1
                try:
                    err_body = ex.read()[:300]
                except OSError:
                    err_body = b""
                self._log_request(policy, ex.code, ex.headers, err_body.decode("utf-8", "replace"))
                if ex.code == 429:
                    wait = int(ex.headers.get("Retry-After", "60"))
                    self.rl.after(policy, ex.headers)        # learn the rules even from the refusal
                    if self.verbose:
                        print(f"[trade] rate limited (HTTP 429), locked out for {wait}s"
                              " (" + ("; ".join(f"{k}: {v}" for k, v in ex.headers.items()
                                                 if k.lower().startswith("x-rate-limit") or k.lower() == "retry-after")
                                       or "no rate-limit headers") + ")",
                              file=sys.stderr)
                    # before() of this and any other run will wait it out; a 429 without rate-limit headers is
                    # the undeclared trade-wide limit (see RateLimiter.TRADE_GAP): lock search and fetch both
                    for p in (RateLimiter.TRADE if policy in RateLimiter.TRADE and not RateLimiter.scopes(ex.headers)
                              else (policy,)):
                        self.rl.lock(p, wait)
                    continue
                raise RuntimeError(f"trade API HTTP {ex.code}: {err_body!r}") from None
        raise RuntimeError("trade API: still rate limited after retries")

    def _data(self, name):
        """Trade reference data (leagues, stats, static), cached DATA_TTL. Plan mode uses the cache at any age."""
        f = CACHE / f"data_{name}.json"
        if f.exists() and (PLAN_ONLY or time.time() - f.stat().st_mtime < DATA_TTL):
            return json.loads(f.read_text(encoding="utf-8"))
        if PLAN_ONLY:
            STATS["planned_data"] += 1
            raise RuntimeError(f"plan mode: trade data '{name}' is not cached yet, so the plan cannot be made "
                               "without 1 request to /data - run once without plan mode or allow that request")
        d = self._http(f"{API}/data/{name}")["result"]
        f.write_text(json.dumps(d), encoding="utf-8")
        return d

    @property
    def league(self):
        if self._league is None:
            self._league = self._default_league()
        return self._league

    @league.setter
    def league(self, value):
        self._league = value

    @staticmethod
    def _prune():
        """Delete cached searches older than PRUNE_DAYS (search_*.json: the old per-limit format; s_*.json: now)."""
        cutoff = time.time() - PRUNE_DAYS * 86400
        for pat in ("search_*.json", "s_*.json"):
            for f in CACHE.glob(pat):
                try:
                    if f.stat().st_mtime < cutoff:
                        f.unlink()
                except OSError:
                    pass

    def _default_league(self):
        for lg in self._data("leagues"):
            lid = lg["id"]
            if lg.get("realm") == "poe2" and not lid.startswith(("HC", "Hardcore", "SSF")) and \
                    lid not in ("Standard", "Early Access") and "Ruthless" not in lid:
                return lid
        return "Standard"

    # ------------------------------------------------------------ stat mapping
    @property
    def stats(self):
        """{domain: {clean_text: [stat ids]}}"""
        if self._stats is None:
            self._stats = {}
            for g in self._data("stats"):
                for en in g["entries"]:
                    dom = en["id"].split(".")[0]
                    self._stats.setdefault(dom, {}).setdefault(_clean(en["text"].split("\n")[0]), []).append(en["id"])
        return self._stats

    def trade_ids(self, stat_text: str, domains=STAT_DOMAINS):
        key = _clean(stat_text)
        out = []
        for d in domains:
            out += self.stats.get(d, {}).get(key, [])
        return out

    def _mods_for(self, item: Item, r):
        """All CoE mods (any tier, base + desecrated pool) of this class that satisfy requirement r (tier included)."""
        res = []
        for gid, g in self.e.class_groups(item.cls).items():
            if g["influence"] not in (BASE_INF, DESECRATED_INF, BLOODMARK_INF) or g["type"] not in (PREFIX, SUFFIX):
                continue
            for mid, lo, hi, w in g["tiers"]:
                if lo <= item.ilvl or g["influence"] != BASE_INF:
                    if r.matches(self.e, item, self.e.make_mod(mid, desecrated=g["influence"] == DESECRATED_INF)):
                        res.append(mid)
        return res

    def stat_group(self, item: Item, r):
        """Trade 'count >= 1' stat group for one requirement: OR over every matching stat id and domain,
        min value = weakest acceptable tier."""
        reqs = getattr(r, "reqs", None) or [r]
        filters, missing = {}, []
        for rr in reqs:
            mids = self._mods_for(item, rr)
            if not mids:
                missing.append(getattr(rr, "text", str(rr)))
                continue
            fams = sorted({self.coe.mods[mid]["group"] for mid in mids})
            if getattr(rr, "text", None) and getattr(rr, "group", None) is None and len(fams) > 1:
                cg = self.e.class_groups(item.cls)
                names = "; ".join(f"{g}: {self.coe.mod_text(self.coe.mods[cg[g]['tiers'][-1][0]])[:45]}"
                                  for g in fams if g in cg)
                self.last_warnings.append(f'text "{rr.text}" matches {len(fams)} mod families ({names}) - '
                                          f"pass req(group=<id>) if only one counts")
            by_text = {}
            for mid in mids:
                st = self.coe.mods[mid]["stats"]
                t0 = self.coe.t(st[0]["label"])
                pair = len(st) >= 2 and self.coe.t(st[1]["label"]) == t0          # "Adds # to #" min/max pair
                val = (st[0]["range"][0] + st[1]["range"][0]) / 2 if pair else st[0]["range"][0]
                by_text[t0] = min(val, by_text.get(t0, val))
            for i, (text, val) in enumerate(by_text.items()):
                for sid in self.trade_ids(text):
                    mv = getattr(rr, "min_value", None)
                    if mv is not None and i == 0:
                        v = {"min": mv}
                    else:
                        v = {"min": val} if getattr(rr, "min_tier", None) else {}
                    filters[sid] = {"id": sid, **({"value": v} if v else {})}
        if missing and not filters:
            raise ValueError(f"no mod on this base matches {missing}")
        return {"type": "count", "value": {"min": 1}, "filters": list(filters.values())}

    # ------------------------------------------------------------ query
    def build_query(self, base, reqs=(), ilvl=None, rarity=None, open_prefix=0, open_suffix=0, max_price=None,
                    price_currency="divine", corrupted=False, fractured=None, desecrated=None, online=None,
                    equipment=None, category=None, sort="asc"):
        """online is accepted for old callers but ignored: searches are always Instant Buyout ("securable").
        category: search the whole item class (trade category, see category()) instead of this base only; `base`
        then only decides which stat ids the requirements map to. sort: "asc" (cheapest first) or "desc".
        equipment: item totals as trade "equipment_filters", e.g. {"es": 377} or {"pdps": {"min": 300}} - trade
        normalises them to 20% quality and counts runes (see Session.totals_q20 for the same number)."""
        probe = self.e.new_item(base, ilvl or 82)
        self.last_warnings = []
        q = {"status": {"option": INSTANT_BUYOUT}, "type": self.coe.item_name(self.coe.items[probe.base_id]), "stats": [], "filters": {}}
        empties = []
        for pid, n in (("pseudo.pseudo_number_of_empty_prefix_mods", open_prefix),
                       ("pseudo.pseudo_number_of_empty_suffix_mods", open_suffix)):
            if n is None or n == 0:
                continue
            if not isinstance(n, int):
                # checked 2026-12-20: {"max": 0} matched 0 listings where the same search without it had 102 - the
                # pseudo stat is absent when no slot is open, so any "max" filter drops every full item
                raise ValueError("open_prefix/open_suffix take an int >= 1 (at least n open). For 'side full' search "
                                 "without the filter and keep listings with item.open(side) == 0 (sellcraft does).")
            empties.append({"id": pid, "value": {"min": n}})
        equipment = dict(equipment or {})
        for key, pid in (("eleres", "pseudo.pseudo_total_elemental_resistance"),
                         ("chaosres", "pseudo.pseudo_total_chaos_resistance")):
            if key in equipment:                      # resistance totals: pseudo stats, not equipment filters
                v = equipment.pop(key)
                empties.append({"id": pid, "value": v if isinstance(v, dict) else {"min": int(v)}})
        groups, ands, self.last_relaxed = fit_query_limits([self.stat_group(probe, r) for r in reqs],
                                                           extra_and=len(empties), extra=len(equipment))
        q["stats"].extend(groups)
        if ands:
            q["stats"].append({"type": "and", "filters": ands})
        if empties:
            q["stats"].append({"type": "and", "filters": empties})
        if not q["stats"]:
            q["stats"].append({"type": "and", "filters": []})
        tf = {}
        if rarity is not None:
            tf["rarity"] = {"option": RARITY.get(rarity, rarity)}
        if ilvl:
            tf["ilvl"] = {"min": ilvl}
        if category:
            q.pop("type", None)
            tf["category"] = {"option": category}
        if tf:
            q["filters"]["type_filters"] = {"filters": tf}
        mf = {}
        for k, v in (("corrupted", corrupted), ("fractured_item", fractured), ("desecrated", desecrated)):
            if v is not None:
                mf[k] = {"option": "true" if v else "false"}
        if mf:
            q["filters"]["misc_filters"] = {"filters": mf}
        if equipment:
            q["filters"]["equipment_filters"] = {"filters": {
                k: (v if isinstance(v, dict) else {"min": int(v)}) for k, v in equipment.items()}}
        if max_price is not None:
            q["filters"]["trade_filters"] = {"filters": {"price": {"max": max_price, "option": price_currency}}}
        return {"query": q, "sort": {"price": "desc" if sort == "desc" else "asc"}}

    def category(self, cls):
        """Trade category of a CoE item class ("armour.helmet" for every helmet), None if unknown."""
        return TRADE_CATEGORY.get(self.coe.t(self.coe.classes[cls]["label"]).split(" (")[0])

    def search(self, query, limit=20, ttl=None, cache_only=False):
        """Run a search, fetch up to `limit` listings (in the query's sort order), return {'total', 'url', 'age_s',
        'listings': [...]}. Hand-built queries are forced to Instant Buyout too.
        Cache (cache/trade/s_<hash>.json) is keyed by league + query only. It keeps every id the search returned
        (up to 100) and each listing fetched so far, so a later call with a bigger `limit` costs only the missing
        fetches - while the query id is young enough to fetch with (EXTEND_TTL); after that, a bigger `limit` means
        a new search.
        ttl: accept a cached search up to this many seconds old (default SEARCH_TTL; 0 = always search again).
        cache_only: never touch the network - None if there is no usable cached search, else what is cached.
        Plan mode: returns the cached result if there is one, else an empty result with 'planned': True, and
        counts what the call would send."""
        query.setdefault("query", {})["status"] = {"option": INSTANT_BUYOUT}
        key = hashlib.sha1(json.dumps([self.league, query], sort_keys=True).encode()).hexdigest()[:16]
        f = CACHE / f"s_{key}.json"
        max_age = SEARCH_TTL if ttl is None else ttl
        raw = None
        if f.exists():
            try:
                raw = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raw = None
            if raw is not None and time.time() - raw.get("t", 0) >= max_age:
                raw = None
        need_search = raw is None
        if raw is not None:
            done = set(raw["fetched"]) | set(raw["gone"])
            missing = [i for i in raw["ids"][:limit] if i not in done]
            if missing and time.time() - raw["t"] > EXTEND_TTL:
                need_search = not cache_only           # the query id may have expired: search again
        if need_search and cache_only:
            if raw is None:
                return None
            need_search = False
        if PLAN_ONLY:
            if need_search:
                STATS["planned_search"] += 1
                STATS["planned_fetch"] += math.ceil(limit / 10)
                if raw is None:
                    return {"total": None, "url": None, "age_s": None, "listings": [], "planned": True}
            elif missing:
                STATS["planned_fetch"] += math.ceil(len(missing) / 10)
            else:
                STATS["cache"] += 1
            return self._result(raw, limit)
        if need_search:
            lg = urllib.parse.quote(self.league)
            res = self._http(f"{API}/search/poe2/{lg}", body=query, policy="search")
            raw = {"t": time.time(), "league": self.league, "query": query, "total": res.get("total", 0),
                   "id": res.get("id"), "ids": res.get("result", []), "fetched": {}, "gone": []}
            missing = raw["ids"][:limit]
        elif not missing or cache_only:
            STATS["cache"] += 1
            return self._result(raw, limit)
        for i in range(0, len(missing), 10):
            chunk = missing[i:i + 10]
            got = self._http(f"{API}/fetch/{','.join(chunk)}?query={raw['id']}", policy="fetch").get("result", [])
            by_id = {x["id"]: x for x in got if x}
            for lid in chunk:
                if lid in by_id:
                    raw["fetched"][lid] = by_id[lid]
                else:
                    raw["gone"].append(lid)           # sold or delisted since the search
            f.write_text(json.dumps(raw), encoding="utf-8")
        if not missing:
            f.write_text(json.dumps(raw), encoding="utf-8")
        return self._result(raw, limit)

    def _result(self, raw, limit):
        url = f"{WEB}/{urllib.parse.quote(self.league)}/{raw['id']}" if raw.get("id") else None
        rows = [raw["fetched"][i] for i in raw["ids"][:limit] if i in raw["fetched"]]
        return {"total": raw["total"], "url": url, "age_s": round(time.time() - raw["t"]),
                "listings": [self.parse(x) for x in rows]}

    # ------------------------------------------------------------ listing -> simulator item
    def _index(self, cls):
        """(affix name, level, side) -> [mod ids]. A list: desecrated mods share one name and level per side
        (Amanamu's / Ulaman's / Kurgal's, lvl 65: three different prefixes on a Reaping Staff), so parse() picks
        among them by the line text (_pick)."""
        if cls not in self._mod_index:
            idx = {}
            for gid, g in self.e.class_groups(cls).items():
                for mid, lo, hi, w in g["tiers"]:
                    idx.setdefault((_clean(self.coe.t(self.coe.mods[mid]["label"])), lo, g["type"]), []).append(mid)
            self._mod_index[cls] = idx
        return self._mod_index[cls]

    def _pick(self, cands, line):
        """The candidate whose mod text contains the listing line (numbers ignored); None if that is ambiguous.
        One candidate is taken as is (the name + level + side match is enough)."""
        if len(cands) <= 1:
            return cands[0] if cands else None
        want = _clean(line.get("description", ""))
        hit = [c for c in cands if want and want in _clean(self.coe.mod_text(self.coe.mods[c]))]
        return hit[0] if len(hit) == 1 else None

    def _essence_index(self, cls):
        """(name, level, side) -> [essence-only mod ids] (essences, alloys). Several Perfect essences share one key
        ('essences', 72, prefix), so parse() disambiguates by the line text."""
        cache = self.__dict__.setdefault("_ess_index", {})
        if cls not in cache:
            idx = {}
            for em in self.coe.essence_mods(cls):
                side = {"prefix": PREFIX, "suffix": SUFFIX}.get(em["affix"])
                if side is not None:
                    m = self.coe.mods[em["mod_id"]]
                    idx.setdefault((_clean(self.coe.t(m["label"])), m["minlvl"], side), []).append(em["mod_id"])
            cache[cls] = idx
        return cache[cls]

    def price_in(self, price, unit="chaos"):
        """Listing price -> chaos (default) or div using poe.ninja rates."""
        if not price or self.prices is None:
            return None
        if self._static is None:
            self._static = {en["id"]: en["text"] for g in self._data("static") for en in g["entries"]}
        name = self._static.get(price["currency"], price["currency"])
        p = self.prices.get(name)
        return None if p is None or p[unit] is None else price["amount"] * p[unit]

    def parse(self, x):
        it, li = x["item"], x.get("listing", {})
        base = it.get("baseType") or it.get("typeLine")
        item = self.e.new_item(base, it.get("ilvl", 1))
        item.rarity = {"Normal": NORMAL, "Magic": MAGIC, "Rare": RARE}.get(it.get("rarity"), RARE)
        item.corrupted = bool(it.get("corrupted"))
        idx, seen, unknown, lines = self._index(item.cls), set(), [], []
        for key in ("explicitMods", "fracturedMods", "desecratedMods"):
            for line in it.get(key) or []:
                if isinstance(line, str):                     # older format: plain text, no tier info
                    unknown.append(line)
                    continue
                dom = line.get("domain", key.replace("Mods", ""))
                lines.append(re.sub(r"\[([^\]|]*)\|([^\]]*)\]", r"\2", line.get("description", "")))
                for md in line.get("mods", []):
                    tier = md.get("tier", "")
                    side = PREFIX if tier.startswith("P") else SUFFIX if tier.startswith("S") else None
                    sig = (md.get("name"), md.get("level"), tier)
                    if side is None or sig in seen:
                        continue
                    seen.add(sig)
                    name = _clean(md.get("name") or "")
                    mid = self._pick(idx.get((name, md.get("level"), side), []), line)
                    if mid is None and md.get("level") is None:     # lowest tiers come without a level
                        same = sorted((k[1], v) for k, vs in idx.items() if k[0] == name and k[2] == side for v in vs)
                        low = [v for lvl, v in same if lvl == same[0][0]] if same else []
                        mid = self._pick(low, line)
                    ess = False
                    if mid is None:                                  # essence / alloy mods (domain "crafted")
                        mid = self._pick(self._essence_index(item.cls).get((name, md.get("level"), side), []), line)
                        ess = mid is not None
                    if mid is None:
                        unknown.append(f"{md.get('name')} {tier} lvl{md.get('level')}")
                        item.mods.append(Mod(group=None, mod_id=None, type=side, fractured=dom == "fractured",
                                             desecrated=dom == "desecrated"))
                    else:
                        item.mods.append(self.e.make_mod(mid, fractured=dom == "fractured", desecrated=dom == "desecrated",
                                                         essence=ess))
        item.props, item.quality = self._props(it)
        shown = []
        for key in ("implicitMods", "explicitMods", "fracturedMods", "desecratedMods", "runeMods", "enchantMods",
                    "craftedMods"):
            for line in it.get(key) or []:
                t = line if isinstance(line, str) else line.get("description", "")
                shown.append(re.sub(r"\[([^\]|]*)\|([^\]]*)\]", r"\2", re.sub(r"\[([^\]|]*)\]", r"\1", t)))
        item.props["eleres"] = eleres_total(shown)
        item.props["chaosres"] = chaosres_total(shown)
        price = li.get("price")
        pc = self.price_in(price, "chaos")
        # "rarity": the listing's own word ("Unique" included - the simulator Item has no unique rarity, so
        # callers that craft on or compare listings must skip uniques themselves; see craft.Session)
        return {"item": item, "price": price, "price_chaos": pc, "price_div": self.price_in(price, "div"), "ilvl": it.get("ilvl"),
                "rarity": it.get("rarity"),
                "name": it.get("name") or "", "base": base, "corrupted": item.corrupted, "mods": lines,
                "unknown_mods": unknown, "indexed": li.get("indexed"), "note": it.get("note"), "id": x.get("id")}

    @staticmethod
    def _props(it):
        """Item properties shown on the listing -> (props like itemtext gives them, quality %)."""
        props, q = {}, 0
        keys = {"energy shield": "es", "armour": "ar", "evasion rating": "ev", "attacks per second": "aps"}
        for p in it.get("properties") or []:
            name = re.sub(r"\[([^\]|]*\|)?([^\]]*)\]", r"\2", p.get("name") or "").strip().lower()
            vals = p.get("values") or []
            if not vals:
                continue
            v = str(vals[0][0])
            nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", v)]
            if not nums:
                continue
            if name == "quality":
                q = int(nums[0])
            elif name in keys:
                props[keys[name]] = nums[0]
            elif name == "physical damage" and len(nums) >= 2:
                props["phys"] = (nums[0], nums[1])
        return props, q

    # ------------------------------------------------------------ convenience
    def find(self, base, reqs=(), target=None, limit=20, ttl=None, cache_only=False, **kw):
        """Search + keep only listings whose reconstructed item really meets `target` (if given).
        ttl / cache_only: see search(). Returns None only with cache_only and nothing cached."""
        res = self.search(self.build_query(base, reqs, **kw), limit=limit, ttl=ttl, cache_only=cache_only)
        if res is None:
            return None
        res["relaxed"] = list(self.last_relaxed)
        res["warnings"] = list(self.last_warnings)
        if target is not None:
            for li in res["listings"]:
                li["meets_target"] = target.met(self.e, li["item"])
        return res

    def describe(self, res, top=10):
        out = [f"{res['total']} listings in {self.league}; trade link: {res['url']}"]
        if res.get("relaxed"):
            out.append("note: query narrowed for the logged-out trade limit - " + "; ".join(res["relaxed"]))
        for w in res.get("warnings") or []:
            out.append("WARNING: " + w)
        for li in res["listings"][:top]:
            p = li["price"]
            pr = f"{p['amount']} {p['currency']}" if p else "no price"
            ex = f" (~{li['price_chaos']:.0f} chaos / {li['price_div']:.2f} div)" if li.get("price_chaos") is not None else ""
            ok = {True: " [meets target]", False: " [does NOT meet target]"}.get(li.get("meets_target"), "")
            out.append(f"- {pr}{ex} | ilvl {li['ilvl']} {li['name']} {li['base']}{' CORRUPTED' if li['corrupted'] else ''}{ok}")
            out.append("    " + self.e.describe(li["item"]).split("\n", 1)[-1].replace("\n", "\n    ") if li["item"].mods else "    (no mods)")
            if li["unknown_mods"]:
                out.append("    unmatched: " + ", ".join(li["unknown_mods"]))
        return "\n".join(out)


def _parse_mod(spec):
    from craft import req
    text, _, tier = spec.rpartition(":") if re.search(r":\d+$", spec) else (spec, "", "")
    return req(text, min_tier=int(tier) if tier else None)


def main():
    from prices import Prices
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", choices=["base", "rare", "magic", "any"])
    ap.add_argument("base")
    ap.add_argument("--ilvl", type=int)
    ap.add_argument("--mod", action="append", default=[], help='"text[:max_tier]", e.g. "Critical Hit Chance:2"')
    ap.add_argument("--open-prefix", type=int, default=0)
    ap.add_argument("--open-suffix", type=int, default=0)
    ap.add_argument("--max-price", type=float)
    ap.add_argument("--currency", default="divine")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--league")
    ap.add_argument("--include-corrupted", action="store_true")
    ap.add_argument("--fresh", action="store_true", help="ignore cached results, search again")
    ap.add_argument("--plan", action="store_true", help="send nothing; print how many requests a real run needs")
    a = ap.parse_args()
    if a.plan:
        global PLAN_ONLY
        PLAN_ONLY = True
    sys.stdout.reconfigure(encoding="utf-8")
    eng = Engine()
    tr = Trade(eng, a.league, prices=Prices(None, eng.coe))
    rarity = {"base": NORMAL, "rare": RARE, "magic": MAGIC, "any": None}[a.kind]
    reqs = [_parse_mod(m) for m in a.mod]
    from craft import Target
    target = Target(all=reqs, open_prefix=a.open_prefix, open_suffix=a.open_suffix) if reqs else None
    res = tr.find(a.base, reqs, target=target, limit=a.limit, ilvl=a.ilvl, rarity=rarity, open_prefix=a.open_prefix,
                  open_suffix=a.open_suffix, max_price=a.max_price, price_currency=a.currency,
                  corrupted=None if a.include_corrupted else False, ttl=0 if a.fresh else None)
    if res.get("planned"):
        print("plan only: this search is not cached, see the [trade] line for its cost")
    else:
        print(tr.describe(res, top=a.limit))


if __name__ == "__main__":
    main()
