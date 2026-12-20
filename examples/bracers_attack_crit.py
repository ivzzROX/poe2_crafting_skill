"""Example: Polished Bracers (ilvl 82) for an attack-crit build.
Target: Adds Physical Damage to Attacks T1-T2 + Critical Hit Chance T1-T2 + Attack Speed T1-T2.
Compares several realistic 1.0 paths with Monte Carlo + poe.ninja prices.
Run: py -I bracers_attack_crit.py [n]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")
from craft import Session, req  # noqa: E402
from sim import PREFIX, SUFFIX  # noqa: E402

BASE, ILVL, BASE_COST = "Polished Bracers", 82, 1.0     # white ilvl 82+ base in chaos (trade: ~1 chaos)
PHYS = req("Physical Damage to Attacks", min_tier=2, affix="prefix")
CRIT = req("Critical Hit Chance", min_tier=2)
AS = req("increased Attack Speed", min_tier=2)
LEECH = req("Leech #% of Physical Attack Damage as Life")
DEX = req("to Dexterity", min_tier=2)


class AnyOf:
    """Pseudo-requirement: one mod matching any of the given reqs (all on the same side)."""
    def __init__(self, *reqs, affix="suffix"):
        self.reqs, self.affix = reqs, affix

    def matches(self, eng, item, m):
        return any(r.matches(eng, item, m) for r in self.reqs)


s = Session()
TARGETS = {"hard": [PHYS, CRIT, AS], "soft": [PHYS, CRIT, AnyOf(AS, LEECH, DEX)]}
NEED = TARGETS["hard"]
TARGET = s.target(all=NEED)


def set_target(name):
    global NEED, TARGET
    NEED = TARGETS[name]
    TARGET = s.target(all=NEED)


def missing(c):
    return [r for r in NEED if not c.find(r)]


def viable(c):
    """Can the item still reach the target? (needed side not full of junk)"""
    miss = missing(c)
    need_p = sum(1 for r in miss if r.affix == "prefix")
    need_s = len(miss) - need_p
    return c.item.open(PREFIX) >= need_p and c.item.open(SUFFIX) >= need_s


def magic_start(c, tier):
    c.new(BASE, ILVL, base_cost=BASE_COST)
    c.transmute(tier)
    c.augment(tier)
    return any(c.find(r) for r in NEED)          # keep only magic items that hit at least one target mod


def guided_exalts(c, tier, desecrate=False):
    used_desecrate = False
    while not c.done(TARGET):
        if not viable(c):
            return False
        miss = missing(c)
        suffix_missing = any(r.affix != "prefix" for r in miss)
        if desecrate and not used_desecrate and suffix_missing and c.item.open(SUFFIX) > 0:
            c.desecrate("ancient", omens=["dextral necromancy", "abyssal echoes"])
            c.reveal(TARGET)
            used_desecrate = True
            continue
        if suffix_missing and c.item.open(SUFFIX) > 0:
            c.exalt(tier, omens=["dextral exaltation"])
        elif PHYS in miss and c.item.open(PREFIX) > 0:
            c.exalt(tier, omens=["sinistral exaltation"])
        else:
            return False
    return True


def s1_perfect(c):
    """Perfect Transmute+Aug -> Perfect Regal -> Perfect Exalts guided by Sinistral/Dextral Exaltation."""
    if not magic_start(c, "perfect"):
        return False
    c.regal("perfect")
    return guided_exalts(c, "perfect")


def s2_greater(c):
    """Same, but Greater Exalts (min mod level 35) - much cheaper per slam, lower tier odds."""
    if not magic_start(c, "perfect"):
        return False
    c.regal("perfect")
    return guided_exalts(c, "greater")


def s3_desecrate(c):
    """Perfect start, then one Ancient Rib + Dextral Necromancy + Abyssal Echoes on the suffix side
    (best of 3 options, one reroll if none helps - the new set replaces the old), the rest with Greater Exalts."""
    if not magic_start(c, "perfect"):
        return False
    c.regal("perfect")
    return guided_exalts(c, "greater", desecrate=True)


def s4_cheap(c):
    """Regular Transmute/Aug spam (keep only magic with a target mod), Regal, Exalts with side omens."""
    c.new(BASE, ILVL, base_cost=BASE_COST)
    c.transmute(); c.augment()
    if not any(c.find(r) for r in NEED):
        return False
    c.use("Regal Orb"); s.engine.regal(c.item, c.rng)
    return guided_exalts(c, "")


def finish_probs():
    """Exact single-slam odds for the last suffix on a rare that already has PHYS + CRIT and an open suffix."""
    e = s.engine
    it = e.new_item(BASE, ILVL, ["AddedPhysicalDamage9", "CriticalStrikeChance5", "IncreasedLife8", "FireResist7"])
    print(e.describe(it))
    for label, kw in [("Exalt + Dextral", {"types": (SUFFIX,)}), ("Greater Exalt + Dextral", {"types": (SUFFIX,), "min_level": 35}),
                      ("Perfect Exalt + Dextral", {"types": (SUFFIX,), "min_level": 50})]:
        d = e.add_distribution(it, **kw)
        for tname, reqs in (("AS T1-2", [AS]), ("AS/Leech/Dex", [AS, LEECH, DEX])):
            p = sum(pr for mid, g, pr in d if any(r.matches(e, it, e.make_mod(mid)) for r in reqs))
            print(f"  {label:26s} -> {tname:13s} {100*p:5.2f}%")
    # desecrate (Ancient Rib + Dextral Necromancy + Abyssal Echoes), simulated reveal options.
    # Echoes: one reroll that REPLACES the first set, used only when the first set has no hit.
    import random
    rng, hit, hit2, N = random.Random(1), 0, 0, 20000

    def got(x, picks, reqs):
        return any(r.matches(e, x, e.make_mod(p)) for p in picks for r in reqs)

    for _ in range(N):
        x = it.copy()
        e.desecrate(x, rng, "ancient", ["dextral necromancy", "abyssal echoes"])
        first, second = e.reveal_picks(x, rng, x.mods[-1]), e.reveal_picks(x, rng, x.mods[-1])
        hit += got(x, first, (AS,)) or got(x, second, (AS,))
        hit2 += got(x, first, (AS, LEECH, DEX)) or got(x, second, (AS, LEECH, DEX))
    print(f"  {'Ancient Rib+Necro+Echoes':26s} -> AS T1-2 {100*hit/N:5.2f}%   AS/Leech/Dex {100*hit2/N:5.2f}%")


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20000
    finish_probs()
    for name in ("hard", "soft"):
        set_target(name)
        print(f"\n======== target: {name}")
        for fn in (s1_perfect, s2_greater, s3_desecrate, s4_cheap):
            r = s.run(fn, n=n)
            print(f"### {fn.__name__}: {fn.__doc__.strip()}")
            print(s.report(r))
            print()
