"""Example: the user's Destroyer Mitts (ilvl 79, Phys T5 / Lightning Res T5 / +2 Melee Skills).
Goal: +# to maximum Life T1-T3 (pure life mod, not the armour/life hybrid) + as many useful mods as possible.
Run: py -I mitts_life.py [n]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")
from craft import Session, req  # noqa: E402
from sim import PREFIX, SUFFIX  # noqa: E402

ITEM_TEXT = """Item Class: Gloves
Rarity: Rare
Plague Claw
Destroyer Mitts
--------
Item Level: 79
--------
{ Prefix Modifier "Gleaming" (Tier: 5) — Damage, Physical, Attack }
Adds 6(5-7) to 13(9-13) Physical Damage to Attacks
{ Suffix Modifier "of the Thunderhead" (Tier: 5) — Elemental, Lightning, Resistance }
+25(21-25)% to Lightning Resistance
{ Suffix Modifier "of Dueling" (Tier: 1) — Attack }
+2 to Level of all Melee Skills
"""

s = Session()
e = s.engine
LIFE_GROUP = e.coe.mods[e.mod_by_key["IncreasedLife8"]["id"]]["group"]
LIFE = req(group=LIFE_GROUP, min_tier=3)
USEFUL_P = [req("increased Armour", min_tier=3), req("to Armour", min_tier=3), req("Accuracy Rating", min_tier=3),
            req("Physical Damage to Attacks", min_tier=3)]
USEFUL_S = [req("Fire Resistance", min_tier=3), req("Cold Resistance", min_tier=3), req("Chaos Resistance", min_tier=3),
            req("to Strength", min_tier=3), req("to Dexterity", min_tier=3), req("Attack Speed", min_tier=4),
            req("Critical Hit Chance", min_tier=3), req("Leech #% of Physical Attack Damage as Life", min_tier=3),
            req("Armour also applies to Elemental", min_tier=3)]
TARGET = s.target(all=[LIFE])


def useful(item, m):
    if m.mod_id is None:
        return False
    if LIFE.matches(e, item, m):
        return True
    return any(r.matches(e, item, m) for r in (USEFUL_P if m.type == PREFIX else USEFUL_S))


def has_life(c):
    return bool(c.find(LIFE))


def choose(item):
    """Reveal chooser: Life T1-3 first, then any useful mod, then the highest tier."""
    def score(mid):
        m = e.make_mod(mid)
        return (2 if LIFE.matches(e, item, m) else 1 if useful(item, m) else 0, -(e.tier_rank(item.cls, mid) or 9))
    return lambda picks: max(picks, key=score)


def finish_suffix(c, tier):
    """Fill the last suffix with Exalt + Dextral Exaltation (once)."""
    if c.item.open(SUFFIX) > 0:
        c.exalt(tier, omens=["dextral exaltation"])


def slam_prefixes(c, tier):
    while not has_life(c) and c.item.open(PREFIX) > 0:
        c.exalt(tier, omens=["sinistral exaltation"])


def a_regular(c):
    """Exalt + Sinistral Exaltation into both open prefixes, then Exalt + Dextral for the suffix."""
    c.load(ITEM_TEXT); slam_prefixes(c, ""); finish_suffix(c, "")
    return has_life(c)


def b_greater(c):
    """Greater Exalt + Sinistral into prefixes, Greater Exalt + Dextral for the suffix."""
    c.load(ITEM_TEXT); slam_prefixes(c, "greater"); finish_suffix(c, "greater")
    return has_life(c)


def c_perfect(c):
    """Perfect Exalt + Sinistral into prefixes, Greater Exalt + Dextral for the suffix."""
    c.load(ITEM_TEXT); slam_prefixes(c, "perfect"); finish_suffix(c, "greater")
    return has_life(c)


def d_rib_then_perfect(c, bone="preserved"):
    """Preserved Rib + Sinistral Necromancy (pick best of 3 prefixes), then Perfect Exalt + Sinistral, then suffix."""
    c.load(ITEM_TEXT)
    c.desecrate(bone, omens=["sinistral necromancy"])
    c.reveal(choose=choose(c.item))
    slam_prefixes(c, "perfect"); finish_suffix(c, "greater")
    return has_life(c)


def e_ancient_rib(c):
    """Same with Ancient Rib (revealed options at least mod level 40)."""
    return d_rib_then_perfect(c, "ancient")


def h_preserved_then_greater(c):
    """Preserved Rib + Sinistral Necromancy, then Greater Exalt + Sinistral, then suffix."""
    c.load(ITEM_TEXT)
    c.desecrate("preserved", omens=["sinistral necromancy"])
    c.reveal(choose=choose(c.item))
    slam_prefixes(c, "greater"); finish_suffix(c, "greater")
    return has_life(c)


def i_ancient_then_greater(c):
    """Ancient Rib + Sinistral Necromancy, then Greater Exalt + Sinistral, then suffix."""
    c.load(ITEM_TEXT)
    c.desecrate("ancient", omens=["sinistral necromancy"])
    c.reveal(choose=choose(c.item))
    slam_prefixes(c, "greater"); finish_suffix(c, "greater")
    return has_life(c)


def mark_junk_prefixes(c, tier="greater"):
    """League mechanic: put a Forgemark (Incurable Hide = greater, min mod level 35) on every prefix that is
    neither life nor useful, then Reforge them all at once into random fractured prefixes."""
    idx = [i for i, m in enumerate(c.item.mods) if m.type == PREFIX and not m.fractured and not m.marked
           and not useful(c.item, m)]
    if not idx or c.item.fractured:
        return
    for i in idx:
        c.forgemark(i, tier)
    c.reforge()


def j_greater_then_hides(c):
    """Greater Exalt + Sinistral x2; no life -> Incurable Hide on every junk prefix + Reforge; then suffix."""
    c.load(ITEM_TEXT); slam_prefixes(c, "greater")
    if not has_life(c):
        mark_junk_prefixes(c)
    finish_suffix(c, "greater")
    return has_life(c)


def k_ancient_greater_hides(c):
    """Ancient Rib + Sinistral Necromancy, Greater Exalt + Sinistral; no life -> Incurable Hides + Reforge; suffix."""
    c.load(ITEM_TEXT)
    c.desecrate("ancient", omens=["sinistral necromancy"])
    c.reveal(choose=choose(c.item))
    slam_prefixes(c, "greater")
    if not has_life(c):
        mark_junk_prefixes(c)
    finish_suffix(c, "greater")
    return has_life(c)


def l_regular_then_hides(c):
    """Exalt + Sinistral x2 (cheap); no life -> Incurable Hides + Reforge; then suffix."""
    c.load(ITEM_TEXT); slam_prefixes(c, "")
    if not has_life(c):
        mark_junk_prefixes(c)
    finish_suffix(c, "greater")
    return has_life(c)


def m_greater_then_undying(c):
    """Greater Exalt + Sinistral x2; no life -> Undying Hide (perfect, min mod level 50) on junk prefixes + Reforge."""
    c.load(ITEM_TEXT); slam_prefixes(c, "greater")
    if not has_life(c):
        mark_junk_prefixes(c, "perfect")
    finish_suffix(c, "greater")
    return has_life(c)


def f_perfect_with_recovery(c, loops=3):
    """Perfect Exalt + Sinistral; if both prefixes are filled without life, Orb of Annulment + Omen of Sinistral
    Annulment (removes a random prefix) and slam again - up to 3 recoveries. Then the suffix."""
    c.load(ITEM_TEXT)
    for _ in range(loops + 1):
        slam_prefixes(c, "perfect")
        if has_life(c):
            break
        if _ < loops:
            c.annul(omens=["sinistral annulment"])
    finish_suffix(c, "greater")
    return has_life(c)


def g_rib_with_recovery(c, loops=3):
    """Preserved Rib + Sinistral Necromancy, then Perfect Exalt + Sinistral, recover prefixes with Sinistral Annulment."""
    c.load(ITEM_TEXT)
    c.desecrate("preserved", omens=["sinistral necromancy"])
    c.reveal(choose=choose(c.item))
    for _ in range(loops + 1):
        slam_prefixes(c, "perfect")
        if has_life(c):
            break
        if _ < loops:
            c.annul(omens=["sinistral annulment"])
    finish_suffix(c, "greater")
    return has_life(c)


def run_all(n):
    rows = []
    for fn in (a_regular, b_greater, c_perfect, d_rib_then_perfect, e_ancient_rib, h_preserved_then_greater, i_ancient_then_greater, j_greater_then_hides, k_ancient_greater_hides, l_regular_then_hides, m_greater_then_undying, f_perfect_with_recovery, g_rib_with_recovery):
        extras = {0: 0, 1: 0, 2: 0, 3: 0}
        finals = []

        def wrapped(c, fn=fn):
            ok = fn(c)
            if ok:
                k = sum(1 for m in c.item.mods if useful(c.item, m) and not LIFE.matches(e, c.item, m)
                        and m.mod_id not in (base_ids))
                extras[min(k, 3)] += 1
            return ok
        r = s.run(wrapped, n=n)
        rows.append((fn, r, dict(extras)))
    return rows


base_ids = {m.mod_id for m in s.item_from_text(ITEM_TEXT, quiet=True).mods}

if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20000
    print(e.describe(s.item_from_text(ITEM_TEXT)))
    only = sys.argv[2].split(',') if len(sys.argv) > 2 else None
    for fn, r, ex in run_all(n):
        if only and fn.__name__[0] not in only:
            continue
        succ = max(r["success"], 1)
        print(f"\n### {fn.__name__}: {fn.__doc__.strip()}")
        print(f"Life T1-3: {100*r['p']:.1f}% | cost per attempt {s.fmt(r['cost_per_attempt'])} (p90 {s.fmt(r['cost_p90'])})"
              f" | expected per success {s.fmt(r['cost_per_success'])}")
        print("  of successes, new useful mods besides life: " + ", ".join(f"{k}{'+' if k == 3 else ''}: {100*v/succ:.0f}%" for k, v in ex.items()))
        print("  avg spend: " + ", ".join(f"{k} x{v:.2f}" for k, v in r["avg_spend"].items()))
        if r["errors"]:
            print("  errors:", r["errors"])
