"""PoE2 crafting-material prices from poe.ninja (primary) with Craft of Exile prices.json as fallback.

poe.ninja PoE2 endpoints (reverse-engineered, Dec 2026):
  GET https://poe.ninja/poe2/api/data/index-state            -> economyLeagues[] (name, hardcore, indexed)
  GET https://poe.ninja/poe2/api/economy/exchange/current/overview?league=<name>&type=<type>
      -> core.rates {exalted, chaos} (per 1 divine), items[] {id, name, category}, lines[] {id, primaryValue (divine),
         volumePrimaryValue, sparkline.totalChange (7d %)}
Prices are cached in ../cache/prices/<league>.json (default TTL 60 min), the league name in league.json (6 h), so a
run with a fresh cache sends nothing. Problems are never silent: each one is printed to stderr as "[prices] ..." and
kept in Prices.warnings - poe.ninja unreachable (the last cached prices are used and their age is given), a price
type missing from a refresh (its last cached prices are kept), no exchange rates (ex / chaos values become None and
show as UNPRICED, never 0). A failed refresh never overwrites good cached prices.

CLI:
  py -I prices.py fetch [--league NAME] [--force]
  py -I prices.py get "Exalted Orb" "Omen of Light" [--in ex|div|chaos]
  py -I prices.py coverage          # which CoE crafting items/omens have a price
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

NINJA = "https://poe.ninja/poe2/api"
TYPES = ["Currency", "Fragments", "Expedition", "Forgemarks", "Abyss", "Ritual", "Breach", "Essences",
         "Delirium", "Runes", "SoulCores", "Idols", "UncutGems", "LineageSupportGems", "Verisium"]
# "Verisium" holds the Alloys + Liquid Verisium. Probed empty (Dec 2026): Omens, Catalysts, Vaal, Talismans,
# Waystones, Tablets, Alloys, Abyssal, Corrupted (omens live in Ritual, catalysts in Breach, Vaal items in Currency).
CACHE = Path(__file__).resolve().parent.parent / "cache" / "prices"
UA = {"User-Agent": "Mozilla/5.0 (poe2-crafting skill)"}
MIN_UNITS = 20   # units traded per day (volume_div / price_div) below which a price is marked unreliable
LEAGUE_TTL = 6 * 3600            # re-check the current league name on poe.ninja this often
WARNINGS: list[str] = []         # every problem of this process, also printed to stderr once


def _warn(msg: str):
    if msg not in WARNINGS:
        WARNINGS.append(msg)
        print("[prices] " + msg, file=sys.stderr)


def _get_json(url: str):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def norm(name: str) -> str:
    return " ".join(str(name).replace("’", "'").lower().split())


PERMANENT_LEAGUES = {"Standard", "Hardcore", "Early Access", "HC Early Access"}


def _challenge(name: str, hardcore=False) -> bool:
    return not (hardcore or name in PERMANENT_LEAGUES or name.startswith(("HC ", "SSF")) or "Ruthless" in name)


def _read(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _known_league():
    """(name, checked_at) from cache/prices/league.json, else from the newest challenge-league price cache."""
    d = _read(CACHE / "league.json")
    if d and d.get("league"):
        return d["league"], d.get("checked_at", 0)
    best = None
    for f in CACHE.glob("*.json"):
        if f.name == "league.json":
            continue
        d = _read(f)
        if d and d.get("league") and _challenge(d["league"]) and (best is None or d.get("fetched_at", 0) > best[1]):
            best = (d["league"], d.get("fetched_at", 0))
    return best


def current_league(max_age: float = LEAGUE_TTL) -> str:
    """The softcore challenge league (e.g. Conquerors of Wraeclast) - not Standard/Hardcore/Early Access/HC/SSF.
    Asks poe.ninja only when the cached name is older than max_age; if poe.ninja cannot be reached, the last known
    name is used (with a warning)."""
    known = _known_league()
    if known and time.time() - known[1] < max_age:
        return known[0]
    try:
        st = _get_json(f"{NINJA}/data/index-state")
    except Exception as e:
        if known:
            _warn(f"poe.ninja league list unreachable ({e}); using the last known league '{known[0]}'")
            return known[0]
        raise RuntimeError(f"poe.ninja unreachable ({e}) and no league cached: pass the league name explicitly") from None
    name = "Standard"
    for lg in st.get("economyLeagues", []):
        if _challenge(lg["name"], lg.get("hardcore")) and lg.get("indexed", True):
            name = lg["name"]
            break
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / "league.json").write_text(json.dumps({"league": name, "checked_at": time.time()}), encoding="utf-8")
    return name


def _age(d) -> str:
    h = (time.time() - d.get("fetched_at", 0)) / 3600
    return f"{h * 60:.0f} min" if h < 1 else f"{h:.1f} h"


def fetch(league: str | None = None, force: bool = False, ttl_min: int = 60) -> dict:
    """Prices of one league: the cache if younger than ttl_min, else a refresh from poe.ninja (15 requests, one per
    price type). A type that fails keeps its last cached prices, failed exchange rates keep the last cached rates,
    and if everything fails the old cache is returned whole - each case with a warning, never silently."""
    league = league or current_league()
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / (league.replace(" ", "_") + ".json")
    old = _read(path) if path.exists() else None
    if old and not force and time.time() - old.get("fetched_at", 0) < ttl_min * 60:
        if old.get("errors"):
            _warn(f"cached prices ({_age(old)} old) have gaps: {'; '.join(old['errors'])}")
        return old
    items, rates, errors = {}, None, []
    for t in TYPES:
        try:
            j = _get_json(f"{NINJA}/economy/exchange/current/overview?" + urllib.parse.urlencode({"league": league, "type": t}))
        except Exception as e:  # keep partial data, report the gap
            errors.append(f"{t}: {e}")
            continue
        r = j.get("core", {}).get("rates", {})
        if t == "Currency" or rates is None:
            rates = {"exalted_per_div": float(r.get("exalted", 0) or 0), "chaos_per_div": float(r.get("chaos", 0) or 0)}
        meta = {i["id"]: i for i in j.get("items", [])}
        for ln in j.get("lines", []):
            it = meta.get(ln["id"], {})
            name = it.get("name", ln["id"])
            items[norm(name)] = {
                "name": name, "ninja_id": ln["id"], "type": t, "category": it.get("category"),
                "div": float(ln.get("primaryValue") or 0),
                "volume_div": float(ln.get("volumePrimaryValue") or 0),
                "change_7d_pct": (ln.get("sparkline") or {}).get("totalChange"),
            }
    if len(errors) == len(TYPES):
        if old:
            _warn(f"poe.ninja unreachable ({errors[0].split(': ', 1)[-1]}); using cached prices from {_age(old)} ago")
            return old
        raise RuntimeError(f"poe.ninja unreachable and no cached prices for {league}: {errors[0]}")
    failed = {e.split(":", 1)[0] for e in errors}
    if failed and old:                               # keep the last known prices of the types that failed
        for k, v in old.get("items", {}).items():
            if v.get("type") in failed and k not in items:
                items[k] = {**v, "stale_since": v.get("stale_since") or old.get("fetched_at")}
        _warn(f"poe.ninja refresh incomplete ({'; '.join(errors)}); kept prices from {_age(old)} ago for: "
              + ", ".join(sorted(failed)))
    elif failed:
        _warn(f"poe.ninja refresh incomplete, these types have no prices: {'; '.join(errors)}")
    if not rates or not rates.get("chaos_per_div") or not rates.get("exalted_per_div"):
        if old and old.get("rates", {}).get("chaos_per_div"):
            _warn(f"poe.ninja gave no exchange rates; using the cached ones from {_age(old)} ago")
            rates = old["rates"]
        else:
            _warn("poe.ninja gave no exchange rates: prices in ex / chaos are unknown (div only)")
    # divine itself is the unit
    items.setdefault("divine orb", {"name": "Divine Orb", "ninja_id": "divine", "type": "Currency", "category": "Currency",
                                    "div": 1.0, "volume_div": None, "change_7d_pct": None})
    data = {"league": league, "fetched_at": time.time(), "rates": rates or {}, "items": items, "errors": errors}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return data


class Prices:
    """Price lookup in divine/exalted/chaos. Falls back to Craft of Exile prices.json (divine, softcore league)."""

    def __init__(self, league: str | None = None, coe=None, force: bool = False):
        self.data = fetch(league, force)
        self.rates = self.data["rates"]
        self.items = self.data["items"]
        self.coe = coe
        self._coe_by_name = None

    @property
    def warnings(self) -> list[str]:
        return list(WARNINGS)

    @property
    def age_min(self) -> float:
        return (time.time() - self.data.get("fetched_at", 0)) / 60

    def _coe_prices(self):
        if self._coe_by_name is None:
            self._coe_by_name = {}
            if self.coe is not None:
                sc = self.coe.prices.get("leagueSoftcore", {}) if isinstance(self.coe.prices, dict) else {}
                for it in self.coe.items.values():
                    if it["key"] in sc:
                        self._coe_by_name[norm(self.coe.item_name(it))] = float(sc[it["key"]])
        return self._coe_by_name

    def get(self, name: str) -> dict | None:
        """Return {'name','div','ex','chaos','source','volume_div',...} or None if unpriced. 'ex' / 'chaos' are None
        when poe.ninja gave no exchange rate (never 0). 'stale_since': set when the price is kept from an older
        refresh because its type failed to load."""
        rec = self.items.get(norm(name))
        if rec and rec["div"] > 0:
            src, div, vol = "poe.ninja", rec["div"], rec.get("volume_div")
        else:
            div = self._coe_prices().get(norm(name))
            if not div:
                return None
            src, vol, rec = "craftofexile", None, None
        ex_rate = self.rates.get("exalted_per_div") or None
        ch_rate = self.rates.get("chaos_per_div") or None
        # thin markets give misleading prices: flag items with fewer than MIN_UNITS units traded per day
        units = (vol / div) if (vol and div) else None
        reliable = src == "poe.ninja" and units is not None and units >= MIN_UNITS and not (rec or {}).get("stale_since")
        return {"name": rec["name"] if rec else name, "div": div, "ex": div * ex_rate if ex_rate else None,
                "chaos": div * ch_rate if ch_rate else None, "source": src, "volume_div": vol, "units_per_day": units,
                "reliable": reliable, "stale_since": (rec or {}).get("stale_since"), "league": self.data["league"]}

    def cost(self, name: str, unit: str = "ex") -> float | None:
        p = self.get(name)
        return None if p is None else p[unit]


def _crafting_item_ids(coe) -> set:
    ids = set()

    def walk(x):
        if isinstance(x, dict):
            if isinstance(x.get("item"), int):
                ids.add(x["item"])
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(coe.raw["methods"]["crafting"])
    walk(coe.raw["methods"]["omens"])
    for e in coe.raw["essences"]["entries"]:
        ids.add(e["item"])
    return ids


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch"); f.add_argument("--league"); f.add_argument("--force", action="store_true")
    g = sub.add_parser("get"); g.add_argument("names", nargs="+"); g.add_argument("--in", dest="unit", default="ex"); g.add_argument("--league")
    c = sub.add_parser("coverage"); c.add_argument("--league")
    a = ap.parse_args(argv)
    if a.cmd == "fetch":
        d = fetch(a.league, a.force)
        print(f"{d['league']}: {len(d['items'])} items, 1 div = {d['rates'].get('exalted_per_div')} ex = {d['rates'].get('chaos_per_div')} chaos"
              + (f"; errors: {d['errors']}" if d["errors"] else ""))
        return
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from coe_data import CoeData
    coe = CoeData()
    pr = Prices(getattr(a, "league", None), coe)
    if a.cmd == "get":
        for n in a.names:
            p = pr.get(n)
            v = None if p is None else p[a.unit]
            print(f"{n}: " + ("UNPRICED" if p is None else (f"{v:.3f} {a.unit}" if v is not None else f"? {a.unit} (no exchange rate)")
                                                        + f"  ({p['div']:.5f} div, {p['source']}, vol {p['volume_div']})"
                                                        + ("" if p["reliable"] else "  [LOW VOLUME - unreliable]")))
    elif a.cmd == "coverage":
        missing, thin, ok, fallback = [], [], 0, 0
        for iid in sorted(_crafting_item_ids(coe)):
            it = coe.items.get(iid)
            if not it:
                continue
            name = coe.item_name(it)
            p = pr.get(name)
            if p is None:
                missing.append(name)
                continue
            ok += 1
            fallback += p["source"] != "poe.ninja"
            if not p["reliable"]:
                u = p["units_per_day"]
                ex = f"{p['ex']:.2f} ex" if p["ex"] is not None else f"{p['div']:.4f} div"
                thin.append(f"{name} ({ex}, {p['source']}, ~{u:.0f} units/day)" if u is not None else f"{name} ({ex}, {p['source']}, no volume)")
        print(f"priced {ok} (CoE fallback {fallback}), low-volume {len(thin)}, unpriced {len(missing)}")
        print("unpriced:", *missing, sep="\n  - ")
        print("low volume:", *thin, sep="\n  - ")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
