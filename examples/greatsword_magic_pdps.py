"""Example: a MAGIC Greatsword (ilvl 80) with T2 "+4 to Level of all Melee Skills" -> maximum physical DPS.

Shows what the generic workflow easily misses on a magic start:
  * a Perfect Aug / Annul loop on the open prefix (Annul on a 2-mod item hits the +4 melee 50% of the time),
  * trying every essence that makes it rare (Haste = guaranteed attack speed suffix beats Abrasion = flat phys prefix),
  * comparing paths by pDPS of the finished item (Session.weapon_dps + run(score=...)) because a yes/no target with
    top %phys tiers comes out ~0% for every path,
  * pricing the two base STATES separately (trade, 2026-12-17):
      CLEAN = +4 melee, open prefix ............ 50-60 chaos
      JUNK  = +4 melee + any junk prefix ....... 14-20 chaos
    A missed Perfect Aug turns CLEAN into JUNK, and the cheapest restart after losing the base is to buy a JUNK base
    and Annul it (50% -> CLEAN, ~38 chaos per clean base) rather than buy a CLEAN one.
"Expected cost per success" of a run assumes every attempt buys its own starting base. The owner figure at the end
assumes you already hold one CLEAN base (counted at its sale value) and restart from JUNK bases after a loss.
Run: py -I greatsword_magic_pdps.py [n]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")
from craft import Session  # noqa: E402
from sim import PREFIX, SUFFIX  # noqa: E402

ITEM = """Item Class: Two Hand Swords
Rarity: Magic
Greatsword of Battle
--------
Physical Damage: 81-190
Critical Hit Chance: 7.50%
Attacks per Second: 1.00
--------
Item Level: 80
--------
{ Implicit Modifier — Attack }
25% increased Melee Strike Range with this weapon
--------
{ Suffix Modifier "of Battle" (Tier: 2) — Attack }
+4 to Level of all Melee Skills
"""
CLEAN_BASE, JUNK_BASE = 50.0, 14.0     # chaos, see docstring
JUNK_PREFIX = "WeaponElementalDamageOnTwohandWeapon5"   # "% increased Elemental Damage with Attacks", common junk
MELEE_GROUP, FLAT_PHYS_GROUP = 76, 75
ESSENCE = {"abrasion": "Greater Essence of Abrasion", "haste": "Greater Essence of Haste"}

s = Session()
dps = s.weapon_dps


def melee(c):
    return any(m.group == MELEE_GROUP for m in c.item.mods)


def phys_prefix(c):
    """A prefix that raises pDPS (flat, %phys or hybrid): compare pDPS with and without it."""
    for i, m in enumerate(c.item.mods):
        if m.type == PREFIX:
            x = c.item.copy(); del x.mods[i]
            if dps(c.item) > dps(x):
                return True
    return False


def best_pdps(c):
    """Reveal chooser: the desecrated option that gives the highest pDPS."""
    def choose(picks):
        def val(mid):
            probe = c.item.copy()
            i = next(k for k, m in enumerate(probe.mods) if m.veiled)
            probe.mods[i] = s.engine.make_mod(mid, desecrated=True)
            return dps(probe)
        return max(picks, key=val)
    return choose


def load_clean(c):
    c.load(ITEM, cost=CLEAN_BASE, label="clean magic base")


def load_junk(c):
    c.load(ITEM, cost=JUNK_BASE, label="junk-prefix magic base")
    c.item.mods.append(s.engine.make_mod(s.engine.mod_by_key[JUNK_PREFIX]["id"]))


def annul(c, safe):
    c.annul(omens=["sinistral annulment"] if safe else [])
    return melee(c)                            # False: the +4 melee was removed, base lost


def aug_loop(c, cap=20, safe=False):
    """Perfect Aug until a physical prefix; a miss is removed by Annul (safe=True: Omen of Sinistral Annulment)."""
    if c.item.count(PREFIX) and not annul(c, safe):   # junk-prefix start: clear the prefix first
        return False
    for _ in range(cap):
        c.augment("perfect")
        if phys_prefix(c):
            return True
        if not annul(c, safe):
            return False
    return False


def finish(c, essence):
    if essence == "abrasion" and any(m.group == FLAT_PHYS_GROUP for m in c.item.mods):
        c.regal("perfect")                     # flat phys already there: the essence would conflict
    else:
        c.essence(ESSENCE[essence])
    if c.item.open(PREFIX):                    # bones need a rare item
        c.desecrate("preserved", omens=["sinistral necromancy"])
        c.reveal(choose=best_pdps(c))
    while c.item.open(PREFIX):
        c.exalt("greater", omens=["sinistral exaltation"])
    while c.item.open(SUFFIX):
        c.exalt("greater", omens=["dextral exaltation"])
    return True


def one_aug(essence):
    def strat(c):
        load_clean(c)
        c.augment("perfect")
        return finish(c, essence)
    strat.__doc__ = f"CLEAN base, 1x Perfect Aug -> {ESSENCE[essence]} -> Preserved Jawbone + Sinistral Necromancy -> Greater Exalts"
    return strat


def looped(essence, start="clean", safe=False):
    def strat(c):
        (load_clean if start == "clean" else load_junk)(c)
        return aug_loop(c, cap=8 if safe else 20, safe=safe) and finish(c, essence)
    strat.__doc__ = (f"{start.upper()} base, LOOP Perfect Aug / {'Omen of Sinistral Annulment' if safe else 'Annul'} "
                     f"until a phys prefix -> {ESSENCE[essence]} -> Jawbone -> Greater Exalts")
    return strat


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20000
    print(f"current item pDPS (20% quality): {dps(s.item_from_text(ITEM, quiet=True)):.0f}")
    res = {}
    for name, fn in [("one_aug_abrasion", one_aug("abrasion")), ("one_aug_haste", one_aug("haste")),
                     ("loop_haste_clean", looped("haste", "clean")), ("loop_haste_junk", looped("haste", "junk")),
                     ("loop_haste_safe", looped("haste", "clean", safe=True))]:
        res[name] = r = s.run(fn, n=n, score=dps, thresholds=(300, 400, 500))
        print(f"### {name}: {fn.__doc__}")
        print(s.report(r))
        print()
    # owner of one CLEAN base: first attempt on it, every restart from a JUNK base
    a, b = res["loop_haste_clean"], res["loop_haste_junk"]
    spend_first = a["cost_per_attempt"] - CLEAN_BASE
    owner = CLEAN_BASE + spend_first + (1 - a["p"]) * b["cost_per_success"]
    print("Owner of a CLEAN base, loop + Haste, restarts from JUNK bases:")
    print(f"  first attempt keeps the +4 in {100*a['p']:.1f}%; expected total per finished sword {s.fmt(owner)} "
          f"(incl. {CLEAN_BASE:.0f}c sale value of your base; out of pocket {s.fmt(owner - CLEAN_BASE)})")
    one = res["one_aug_haste"]
    print(f"  vs no loop (one_aug_haste): {s.fmt(one['cost_per_attempt'])} incl. the base "
          f"(out of pocket {s.fmt(one['cost_per_attempt'] - CLEAN_BASE)})")
