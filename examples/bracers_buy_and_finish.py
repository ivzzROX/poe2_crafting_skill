"""Example: buy a rare Polished Bracers with Phys T1-2 + Crit T1-2 + an open suffix on trade, finish the last suffix.
Run: py -I bracers_buy_and_finish.py [n_sims_per_listing]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")
from craft import Session, req  # noqa: E402

PHYS = req("Physical Damage to Attacks", min_tier=2, affix="prefix")
CRIT = req("Critical Hit Chance", min_tier=2)
AS = req("increased Attack Speed", min_tier=2)
LEECH = req("Leech #% of Physical Attack Damage as Life")
DEX = req("to Dexterity", min_tier=2)

s = Session()
targets = {
    "Phys+Crit+AS": s.target(all=[PHYS, CRIT, AS]),
    "Phys+Crit+(AS|Leech|Dex)": None,     # filled below: any of the three as the third mod
}


def soft_met(c):
    return bool(c.find(PHYS) and c.find(CRIT) and (c.find(AS) or c.find(LEECH) or c.find(DEX)))


def make_finishers(tname):
    tgt = targets[tname]
    done = (lambda c: c.done(tgt)) if tgt else soft_met
    chooser_target = tgt or s.target(all=[PHYS, CRIT], any=[AS, LEECH, DEX])

    def rib(c):
        """Preserved Rib + Omen of Dextral Necromancy, pick the best of 3 revealed options."""
        if done(c):
            return True
        c.desecrate("preserved", omens=["dextral necromancy"])
        c.reveal(chooser_target)
        return done(c)

    def slam(c):
        """Greater Exalted Orb + Omen of Dextral Exaltation."""
        if done(c):
            return True
        c.exalt("greater", omens=["dextral exaltation"])
        return done(c)
    return {"Preserved Rib + Dextral Necromancy": rib, "Greater Exalt + Dextral Exaltation": slam}


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 4000
    tr = s.trade()
    res = tr.find("Polished Bracers", [PHYS, CRIT], target=s.target(all=[PHYS, CRIT], open_suffix=1),
                  limit=20, rarity=2, open_suffix=1, corrupted=False, desecrated=False)
    good = [li for li in res["listings"] if li.get("meets_target")]
    print(f"{res['total']} listings, {len(good)} of the cheapest 20 really have Phys T1-2 + Crit T1-2 + open suffix")
    print("trade link:", res["url"])
    if not good:
        print("no listing meets the target - nothing to evaluate"
              + (" (plan mode: the search was only counted, not sent)" if res.get("planned") else ""))
        sys.exit(0)
    ready = [li for li in good if soft_met(type("C", (), {"find": lambda self, r, it=li["item"]: [m for m in it.mods if r.matches(s.engine, it, m)]})())]
    if ready:
        li = min(ready, key=lambda x: x["price_chaos"])
        print(f"already meets Phys+Crit+(AS|Leech|Dex) with no crafting: {len(ready)} listings, cheapest {li['price']['amount']} {li['price']['currency']} ({li['name']})")
    for tname in targets:
        print(f"\n=== target {tname}")
        for fname, fin in make_finishers(tname).items():
            rows = s.evaluate_listings(good, fin, n=n)
            best = rows[0]
            li = best["listing"]
            print(f"  {fname}: best listing {li['price']['amount']} {li['price']['currency']} ({li['name']}) -> "
                  f"p={100*best['p']:.1f}% per try, expected {s.fmt(best['cost_per_success'])} per finished item")
