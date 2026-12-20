"""Example: a RARE Greatsword (ilvl 81) with T1 "+5 to Level of all Melee Skills" and two junk elemental prefixes
-> maximum physical DPS, keeping the +5.

Shows what a first attempt missed (2026-12-19: it recommended 2x Sinistral Annulment, ~93c for a median of 248,
and "buy instead"; the better plan is ~64-119c for 281-293):
  * s.junk_audit(): Whittling + Chaos removes the lowest-level mod. The ele prefixes are lvl 54, mana 56,
    essence 72, +5 melee 81 -> certain, ~57c, vs ~79c for Sinistral Annulment (which also adds nothing);
  * Perfect Essence of Abrasion + Sinistral Crystallisation: certain removal of a junk prefix for ~4.5c that ADDS
    "Gain 25-33% of Damage as Extra Physical" -> scored with s.effective_pdps (approximation, say so);
  * a PARTIAL path (one ele prefix left on the item) is ~12c for nearly the same median;
  * Abyssal Echoes needs a swept reroll threshold (best 40-60), "reroll only if nothing useful" is far worse;
  * buy-vs-craft on the same score: market ladder (s.market_frontier) instead of one tier-filtered listing.
Run: py -I greatsword_rare_pdps.py [n] [--market]      (--market queries trade2: rate-limited, run alone)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")
from craft import Session, req  # noqa: E402
from sim import PREFIX, SUFFIX  # noqa: E402

ITEM = """Item Class: Two Hand Swords
Rarity: Rare
Vengeance Gutter
Greatsword
--------
Physical Damage: 81-190
Elemental Damage: 37-54 (fire), 2-95 (lightning)
Critical Hit Chance: 7.50%
Attacks per Second: 1.00
--------
Item Level: 81
--------
{ Implicit Modifier — Attack }
25% increased Melee Strike Range with this weapon
--------
{ Prefix Modifier "Scorching" (Tier: 5) — Damage, Elemental, Fire, Attack }
Adds 37(36-49) to 54(54-74) Fire Damage
{ Prefix Modifier "Arcing" (Tier: 5) — Damage, Elemental, Lightning, Attack }
Adds 2(1-6) to 95(85-112) Lightning Damage
{ Suffix Modifier "of Siphoning" (Tier: 3) — Mana }
Gain 24(21-27) Mana per enemy killed
{ Suffix Modifier "of War" (Tier: 1) — Attack }
+5 to Level of all Melee Skills
"""
MELEE_GROUP = 76
s = Session()
score = s.effective_pdps
TH = (300, 350, 400)


def keep(c):
    return any(m.group == MELEE_GROUP for m in c.item.mods)


def path(whittle, echoes_below=None):
    """Essence (+ Whittling/Chaos) -> Preserved Jawbone (+ Echoes) -> one Greater Exalt in the last open slot."""
    def strat(c):
        c.load(ITEM, label="your sword")
        c.essence("Perfect Essence of Abrasion", omens=["sinistral crystallisation"])
        if whittle:
            c.chaos(omens=["whittling"])
        if c.item.open(PREFIX):
            om = ["sinistral necromancy"] if c.item.open(SUFFIX) else []   # one open side: no omen needed
            if echoes_below is not None:
                om.append("abyssal echoes")
            c.desecrate("preserved", omens=om)
            c.reveal(score=score, reroll_below=echoes_below)
        if c.item.open(PREFIX) or c.item.open(SUFFIX):
            c.exalt("greater")
        return keep(c)
    return strat


def two_annuls(c):
    """The first attempt's path, for comparison: 2x Sinistral Annulment -> bone -> Greater Exalts with omens."""
    c.load(ITEM, label="your sword")
    c.annul(omens=["sinistral annulment"]); c.annul(omens=["sinistral annulment"])
    c.desecrate("preserved", omens=["sinistral necromancy"])
    c.reveal(score=score)
    while c.item.open(PREFIX):
        c.exalt("greater", omens=["sinistral exaltation"])
    while c.item.open(SUFFIX):
        c.exalt("greater", omens=["dextral exaltation"])
    return keep(c)


if __name__ == "__main__":
    n = int(next((a for a in sys.argv[1:] if a.isdigit()), 5000))
    item = s.item_from_text(ITEM, quiet=True)
    print(f"current pDPS at 20% quality {s.weapon_dps(item):.0f}")
    print(s.junk_audit(item, keep=[req(group=MELEE_GROUP)]))
    print()
    res = {}
    for name, fn in [("2x Sinistral Annulment", two_annuls), ("A: essence only (partial)", path(False)),
                     ("B: essence + Whittling", path(True))]:
        res[name] = r = s.run(fn, n=n, score=score, thresholds=TH)
        print(f"### {name}\n{s.report(r)}\n")
    for label, wh in (("A", False), ("B", True)):
        print(f"### {label} + Abyssal Echoes, reroll threshold sweep (effective pDPS gain)")
        rows = s.sweep(lambda t, wh=wh: path(wh, t), [0, 20, 40, 60, 80, 100], n=n, score=score, thresholds=TH)
        best = max(rows, key=lambda vr: vr[1]["score"]["p50"])
        res[f"{label} + Echoes {best[0]}"] = best[1]
        print()
    if "--market" in sys.argv:
        # The key mod needs its tier (min_tier=1 = +5; without it +1..+4 swords at 1 exalted fill the results).
        # Trade is cheapest-first: +5 melee alone only returns junk swords, so add each phys mod in its own
        # search, with tier floors in steps to reach the upper part of the ladder.
        PHYS, FLAT = "increased Physical Damage", "Adds # to # Physical Damage"
        fr = s.market_ladder("Greatsword", [req(group=MELEE_GROUP, min_tier=1)],
                             [req(PHYS), req(FLAT), req(PHYS, min_tier=3), req(FLAT, min_tier=3)], score, limit=30)
        print("market ladder (+5 melee greatswords, Instant Buyout, same score):")
        for x in fr:
            print(f"  {s.fmt(x['price']):>24}  {x['score']:5.0f}  {x['listing']['name']}")
        print("craft vs market at the craft's median / p75-ish (p90 shown):")
        for name, r in res.items():
            sc = r["score"]
            print(f"  {name:28} cost {s.fmt(r['cost_per_attempt']):>22}  median {sc['p50']:.0f} -> market "
                  f"{s.fmt(s.frontier_price(fr, sc['p50']))}; p90 {sc['p90']:.0f} -> {s.fmt(s.frontier_price(fr, sc['p90']))}")
