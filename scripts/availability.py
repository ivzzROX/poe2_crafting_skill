"""Check that every crafting item the skill can use really exists in the current league.

Sources (all live, no login):
  * official trade item data  GET https://www.pathofexile.com/api/trade2/data/static  (every tradable item in the game)
  * poe.ninja exchange data for the league (what is actually being traded)
Verdicts per item:
  OK        traded in the league on poe.ninja
  LEGACY?   in the trade item data, but nobody trades it in the league (typical for items removed from drops)
  REMOVED?  not in the trade item data at all (does not exist in the game)
The script compares the verdicts with sim.LEGACY_OMENS / sim.REMOVED_OMENS and prints what to update.
Not every OK-less item is gone: some currencies are simply not tracked by poe.ninja (check REMOVED?/LEGACY? lines by
hand before editing the sources). Run after every patch / at league start.

Usage:  py -I availability.py [--league "Conquerors of Wraeclast"] [--all]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from craft import Session  # noqa: E402
from prices import fetch, norm  # noqa: E402
from sim import OMEN_ALIASES, ORB_NAMES, CATALYST_TAG, SACRIFICE_SLOTS, LEGACY_OMENS, REMOVED_OMENS  # noqa: E402


def crafting_items(s: Session) -> dict:
    """{item name: what the skill uses it for, omen key or None}"""
    e = s.engine
    out = {}

    def add(n, why, key=None):
        out.setdefault(n, (why, key))
    for op, base in ORB_NAMES.items():
        for t in ("", "Greater ", "Perfect "):
            add(f"{t}{base}", op)
    for n in ("Orb of Alchemy", "Orb of Annulment", "Fracturing Orb", "Vaal Orb", "Architect's Orb",
              "Blazing Flux", "Chilling Flux", "Crackling Flux", "Void Flux"):
        add(n, "currency")
    for friendly, key in OMEN_ALIASES.items():
        add(e.item_names.get("Metadata/Items/Currency/" + key, f"?{key}"), "omen", key)
    for bone in ("Gnawed", "Preserved", "Ancient"):
        for sl in ("Rib", "Jawbone", "Collarbone"):
            add(f"{bone} {sl}", "bone")
    add("Preserved Cranium", "bone"); add("Altered Collarbone", "bone")
    for v in s.FORGE.values():
        for n in v:
            add(n, "forgemark")
    for n in s.SANGUAR.values():
        add(n, "sanguar upgrade")
    for v in ("Komaki", "Eldra", "Rithva", "Sevira"):
        add(f"Bloodvial of {v}", "bloodvial")
    for k in sorted(set(CATALYST_TAG) - {"uulnetol"}):
        add(s.catalyst_name(k), "catalyst"); add(s.catalyst_name(k, True), "catalyst")
    for k in ("Armourer", "Blacksmith", "Arcanist"):
        add(f"Vaal {k}'s Infuser", "vaal infuser")
    add("Vaal Catalysing Infuser", "vaal infuser")
    for o in SACRIFICE_SLOTS:
        add(f"{o.capitalize()}'s Orb of Sacrifice", "sacrifice")
    for n in e.emotion_names():
        add(n, "emotion")
    for en in e.coe.raw["essences"]["entries"]:
        it = e.coe.items.get(en["item"])
        if it:
            add(e.coe.item_name(it), "essence")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--league")
    ap.add_argument("--all", action="store_true", help="also list OK items")
    a = ap.parse_args()
    s = Session(a.league, prices=False)
    tr = s.trade(a.league)
    league = tr.league
    market = fetch(league)["items"]
    static = {norm(en.get("text", "")) for g in tr._data("static") for en in g.get("entries", [])}
    print(f"league: {league} (trade default) | poe.ninja items: {len(market)} | trade item data: {len(static)}")
    to_fix = []
    for name, (why, key) in sorted(crafting_items(s).items(), key=lambda kv: (kv[1][0], kv[0])):
        k = norm(name)
        traded = bool(market.get(k) and market[k]["div"] > 0)
        verdict = "OK" if traded else "LEGACY?" if k in static else "REMOVED?"
        listed = "removed" if key in REMOVED_OMENS else "legacy" if key in LEGACY_OMENS else None
        if verdict != "OK" or a.all:
            print(f"  {verdict:8} {name}  [{why}]" + (f"  (sim: {listed})" if listed else ""))
        if key and verdict == "OK" and listed:
            to_fix.append(f"{name}: traded in {league} but sim marks it {listed} -> remove from sim.{listed.upper()}_OMENS")
        if key and verdict != "OK" and not listed:
            to_fix.append(f"{name}: {verdict} but sim accepts it -> add to sim.{'REMOVED' if verdict == 'REMOVED?' else 'LEGACY'}_OMENS")
    print("\n" + ("\n".join("FIX " + x for x in to_fix) if to_fix else "omen lists in sim.py match the live data"))


if __name__ == "__main__":
    main()
