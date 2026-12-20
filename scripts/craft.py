"""Targets, a spend-tracking craft context and a Monte Carlo runner on top of sim.Engine.

Typical use (inside a strategy written for one craft):

    from craft import Session, req
    s = Session()                                  # loads CoE data + poe.ninja prices
    target = s.target(all=[req("maximum Life", min_tier=2), req("Melee Skills")], at_least=(2, [req("Resistance", min_tier=3)]))

    def strategy(c):                               # c = Craft context for ONE attempt
        c.new("Destroyer Mitts", ilvl=82)
        c.transmute("perfect"); c.augment("perfect"); c.regal("greater")
        while not c.done(target) and c.item.open(1) + c.item.open(2) > 0:
            c.exalt("perfect", omens=["sinistral exaltation"] if c.item.open(1) else [])
        return c.done(target)

    print(s.report(s.run(strategy, n=20000)))

Every currency/omen used is recorded; cost uses poe.ninja prices (exalted by default).
All money is in CHAOS (the trading currency in 1.0); s.fmt(x) prints "x chaos (y div)".
Strategies may also call c.buy(name, chaos) for bought bases / items, and c.stop() to abandon an attempt.
"""
from __future__ import annotations

import math
import random
import re
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coe_data import CoeData  # noqa: E402
from prices import Prices  # noqa: E402
from sim import Engine, CraftError, PREFIX, SUFFIX, OMEN_ALIASES, ORB_NAMES, CATALYST_TAG, eleres_total, chaosres_total  # noqa: E402

UNIT = "chaos"
BONE_SLOT = {1: "Rib", 2: "Rib", 3: "Rib", 4: "Rib", 6: "Rib", 5: "Collarbone", 7: "Jawbone", 8: "Jawbone", 10: "Cranium", 13: "Vertebrae"}


# ------------------------------------------------------------------ requirements
@dataclass
class Req:
    text: str | None = None        # case-insensitive substring of the mod text
    group: int | None = None       # exact modgroup id
    affix: str | None = None       # 'prefix' | 'suffix'
    min_tier: int | None = None    # 1 = best tier of the group on this class
    desecrated: bool | None = None
    fractured: bool | None = None
    min_value: float | None = None # first stat at least this (a min/max pair: their average), e.g. 90% of an
                                   # item's own roll; trade filters on it, locally a tier passes if it can roll it

    def matches(self, eng: Engine, item, m) -> bool:
        if m.veiled or m.marked or m.mod_id is None:
            return False
        if self.group is not None and m.group != self.group:
            return False
        if self.affix and m.type != (PREFIX if self.affix == "prefix" else SUFFIX):
            return False
        if self.text:
            t, hay = self.text.lower(), eng.text_lower(m.mod_id)
            # numbers typed from an item ("Adds 10 to 20 Physical") -> CoE's "#" placeholders
            if t not in hay and not (re.search(r"\d", t) and re.sub(r"\d+(?:\.\d+)?", "#", t) in hay):
                return False
        if self.min_tier is not None and (eng.tier_rank(item.cls, m.mod_id) or 99) > self.min_tier:
            return False
        if self.min_value is not None:
            st = eng.coe.mods[m.mod_id].get("stats") or []
            if not st:
                return False
            pair = len(st) >= 2 and st[1]["label"] == st[0]["label"]
            top = (st[0]["range"][1] + st[1]["range"][1]) / 2 if pair else st[0]["range"][1]
            if top < self.min_value:
                return False
        if self.desecrated is not None and m.desecrated != self.desecrated:
            return False
        if self.fractured is not None and m.fractured != self.fractured:
            return False
        return True


def req(text=None, **kw) -> Req:
    return Req(text=text, **kw)


@dataclass
class Target:
    all: list = field(default_factory=list)              # every Req must be met by a distinct mod
    any: list = field(default_factory=list)              # at least one
    at_least: tuple | None = None                        # (n, [Req...]) n distinct mods matching any of the reqs
    open_prefix: int = 0
    open_suffix: int = 0

    def _assign(self, eng, item, reqs, used):
        # small bipartite matching (<= 6 mods) by backtracking
        mods = [m for m in item.mods]

        def bt(i, used):
            if i == len(reqs):
                return True
            for j, m in enumerate(mods):
                if j not in used and reqs[i].matches(eng, item, m):
                    if bt(i + 1, used | {j}):
                        return True
            return False
        return bt(0, frozenset(used))

    def met(self, eng: Engine, item) -> bool:
        if item.open(PREFIX) < self.open_prefix or item.open(SUFFIX) < self.open_suffix:
            return False
        if self.all and not self._assign(eng, item, self.all, set()):
            return False
        if self.any and not any(r.matches(eng, item, m) for r in self.any for m in item.mods):
            return False
        if self.at_least:
            n, reqs = self.at_least
            if sum(1 for m in item.mods if any(r.matches(eng, item, m) for r in reqs)) < n:
                return False
        return True

    def progress(self, eng, item) -> int:
        """How many 'all' requirements are currently met (greedy) - handy for stop rules."""
        return sum(1 for r in self.all if any(r.matches(eng, item, m) for m in item.mods))


# ------------------------------------------------------------------ craft context (one attempt)
class StopCraft(Exception):
    pass


class Craft:
    def __init__(self, session: "Session", rng: random.Random):
        self.s, self.e, self.rng = session, session.engine, rng
        self.item = None
        self.spent: dict[str, float] = {}
        self.extra_cost = 0.0
        self.steps = 0

    # bookkeeping
    def use(self, name, qty=1):
        self.spent[name] = self.spent.get(name, 0) + qty

    def buy(self, label, cost):
        """cost in chaos"""
        self.extra_cost += cost
        self.use(f"[buy] {label}", 1)

    def stop(self):
        raise StopCraft()

    def _omens(self, omens):
        for o in omens or ():
            key = OMEN_ALIASES.get(o.lower().replace("omen of ", "").replace("the ", "").strip(), o)
            self.use(self.e.item_names.get("Metadata/Items/Currency/" + key, o))

    @staticmethod
    def _orb(op, tier):
        base = ORB_NAMES[op]
        return base if not tier else f"{tier.capitalize()} {base}"

    # item
    def new(self, base, ilvl=82, mods=(), base_cost=0.0):
        self.item = self.e.new_item(base, ilvl, mods)
        if base_cost:
            self.buy("base", base_cost)
        return self.item

    def load(self, item, cost=0.0, label="bought item"):
        """Start from an existing item (trade listing, or text copied from the game) instead of a white base."""
        if isinstance(item, str):
            item = self.s.item_from_text(item, quiet=True)
        self.item = item.copy()
        if cost:
            self.buy(label, cost)
        return self.item

    def done(self, target: Target) -> bool:
        return target.met(self.e, self.item)

    # currencies (each records what it consumed, then calls the engine)
    def transmute(self, tier=""):
        self.use(self._orb("transmute", tier)); self.e.transmute(self.item, self.rng, tier); self.steps += 1

    def augment(self, tier=""):
        self.use(self._orb("augment", tier)); self.e.augment(self.item, self.rng, tier); self.steps += 1

    def regal(self, tier="", omens=()):
        self.use(self._orb("regal", tier)); self._omens(omens); self.e.regal(self.item, self.rng, tier, omens); self.steps += 1

    def alchemy(self, omens=()):
        self.use("Orb of Alchemy"); self._omens(omens); self.e.alchemy(self.item, self.rng, omens); self.steps += 1

    def exalt(self, tier="", omens=()):
        self.use(self._orb("exalt", tier)); self._omens(omens); self.e.exalt(self.item, self.rng, tier, omens); self.steps += 1

    def chaos(self, tier="", omens=()):
        self.use(self._orb("chaos", tier)); self._omens(omens); self.e.chaos(self.item, self.rng, tier, omens); self.steps += 1

    def annul(self, omens=()):
        self.use("Orb of Annulment"); self._omens(omens); self.e.annul(self.item, self.rng, omens); self.steps += 1

    def fracture(self):
        self.use("Fracturing Orb"); self.e.fracture(self.item, self.rng); self.steps += 1

    def essence(self, name, omens=()):
        self.use(name); self._omens(omens); self.e.essence(self.item, self.rng, name, omens); self.steps += 1

    def desecrate(self, bone="preserved", omens=()):
        """bone: gnawed | preserved | ancient | altered (Altered Collarbone). Omen of Putrefaction goes in omens."""
        grp = self.e.coe.classes[self.item.cls]["group"]
        self.use("Altered Collarbone" if bone == "altered" else f"{bone.capitalize()} {BONE_SLOT.get(grp, 'Rib')}")
        self._omens(omens)
        self.e.desecrate(self.item, self.rng, bone, omens); self.steps += 1

    def reveal(self, target: Target | None = None, choose=None, reroll=None, score=None, reroll_below=None):
        """Reveal the desecrated mod, picking the option that best advances the target (or a custom chooser).
        Abyssal Echoes: reroll(picks) -> bool says whether to reroll the first set (the new set replaces it; the
        omen was already paid in desecrate()). Default with a target and no custom chooser: reroll when no option
        advances the target. A custom chooser without `reroll` never rerolls.
        Score-based (no yes/no target): score=fn(item) picks the option with the highest score; with Abyssal
        Echoes, reroll_below=X rerolls when the best option raises the score by less than X. Sweep X with
        Session.sweep - the best threshold is usually well above "no useful option" (greatsword pDPS: 40-60)."""
        if score is not None and choose is None:
            choose = self.s.score_chooser(score, self.item)
            if reroll is None and reroll_below is not None:
                reroll = self.s.score_reroll(score, self.item, reroll_below)
        chooser = choose or self.s.chooser(target, self.item)
        if reroll is None and choose is None and target is not None:
            reroll = self.s.reroll_policy(target, self.item)
        return self.e.reveal(self.item, self.rng, chooser, reroll)

    def forgemark(self, mod_index, tier="", material=None):
        self.use(material or self.s.forgemark_material(self.item, tier)); self.e.forgemark(self.item, self.rng, mod_index, tier)

    def bloodvial(self, mod_index, vial):
        self.use(f"Bloodvial of {vial.capitalize()}"); self.e.bloodvial(self.item, self.rng, mod_index, vial)

    def reforge(self):
        self.e.reforge(self.item, self.rng); self.steps += 1

    def flux(self, element):
        self.use({"fire": "Blazing Flux", "cold": "Chilling Flux", "lightning": "Crackling Flux", "chaos": "Void Flux"}[element])
        self.e.flux(self.item, self.rng, element); self.steps += 1

    def catalyst(self, kind, n=1, refined=False):
        """Apply n catalysts of one kind (flesh=life, esh=lightning, xoph=fire, ...) to a ring/amulet."""
        name = self.s.catalyst_name(kind, refined)
        for _ in range(n):
            self.use(name); self.e.catalyst(self.item, self.rng, kind)

    def catalyse_to(self, kind, quality=20, refined=False, limit=40):
        """Apply catalysts until the item has `quality` of that kind (cost counted per catalyst)."""
        tag = self.e.catalyst_tag(kind)
        for _ in range(limit):
            if self.item.quality_tag == tag and self.item.quality >= quality:
                return
            self.catalyst(kind, 1, refined)

    def vaal_infuser(self, kind="catalysing"):
        """kind: catalysing (rings/amulets) | armourer | blacksmith | arcanist."""
        self.use(f"Vaal {kind.capitalize()}'s Infuser" if kind != "catalysing" else "Vaal Catalysing Infuser")
        self.e.vaal_infuser(self.item, self.rng)

    def vaal(self, omens=()):
        self.use("Vaal Orb"); self._omens(omens); out = self.e.vaal(self.item, self.rng, omens); self.steps += 1
        return out

    def architect(self):
        self.use("Architect's Orb"); self.steps += 1
        return self.e.architect(self.item, self.rng)

    def sacrifice(self, orb):
        """orb: yaomac (weapon) | kopec (armour) | kamasa (jewellery) | yugul (jewel)."""
        self.use(f"{orb.capitalize()}'s Orb of Sacrifice"); self.e.sacrifice(self.item, self.rng, orb); self.steps += 1

    def emotion(self, name):
        """Distilled/Liquid Emotion on a rare jewel, e.g. 'Liquid Paranoia', 'Concentrated Liquid Isolation'."""
        self.use(name); self.e.emotion(self.item, self.rng, name); self.steps += 1

    # helpers for strategies
    def find(self, r: Req):
        return [i for i, m in enumerate(self.item.mods) if r.matches(self.e, self.item, m)]

    def bad_mods(self, target: Target):
        """Indexes of mods that match none of the target's requirements (candidates to remove/mark)."""
        reqs = list(target.all) + list(target.any) + (list(target.at_least[1]) if target.at_least else [])
        return [i for i, m in enumerate(self.item.mods)
                if not m.fractured and not m.marked and not any(r.matches(self.e, self.item, m) for r in reqs)]


def wilson(k, n, z=1.96):
    """95% Wilson score interval for k successes in n tries. Unlike p +- 1.96 sqrt(p(1-p)/n) it does not collapse to
    [0, 0] when nothing succeeded: 0 of 10000 gives 0-0.04%, i.e. "rarer than about 1 in 2600", not "impossible"."""
    if n <= 0:
        return 0.0, 1.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


# ------------------------------------------------------------------ session / runner
class Session:
    FORGE = {"weapon": ("Crimson Iron", "Sanguine Iron", "Sovereign Iron"), "armour": ("Scarlet Hide", "Incurable Hide", "Undying Hide"),
             "jewellery": ("Vermilion Gold", "Auric Gold", "Eternal Gold"), "jewel": ("Raw Bloodstone",) * 3}

    def __init__(self, league=None, prices=True, allow_legacy=False):
        """allow_legacy: accept omens that only exist in Standard/legacy leagues (e.g. Omen of Corruption)."""
        self.coe = CoeData()
        self.engine = Engine(self.coe, allow_legacy=allow_legacy)
        self.prices = Prices(league, self.coe) if prices else None

    def target(self, all=(), any=(), at_least=None, open_prefix=0, open_suffix=0) -> Target:
        return Target(list(all), list(any), at_least, open_prefix, open_suffix)

    # local weapon stats by CoE stat index: % increased Physical Damage, Adds # to # Physical (min, max), local Attack Speed
    LOCAL_INC_PHYS, LOCAL_ADD_PHYS_MIN, LOCAL_ADD_PHYS_MAX, LOCAL_ATTACK_SPEED = 27, 32, 33, 71
    # Base physical damage where CoE data lags the game (name -> (min, max)). Add an entry only from an in-game item
    # whose numbers were checked: base = shown damage / ((1 + inc% / 100) x (1 + quality% / 100)) - flat added.
    # (An Ornate Knife entry 21-79 was removed 2026-12-19: it came from additive quality; the same item -
    # 95-288, 14-26 flat, 155% + 20q - gives 17.05-68.1 with multiplicative quality, i.e. CoE's 17-68 is right.)
    BASE_DAMAGE_OVERRIDES = {}

    def weapon_dps(self, item, quality=None, roll=0.5):
        """Physical DPS as shown on a martial weapon:
        (base + added phys) x (1 + inc phys% / 100) x (1 + quality% / 100) x base APS x (1 + local attack speed% / 100).
        Quality is a separate multiplier (checked on a real item: Spectral Kris 18-55, adds 15-35, 212% inc,
        20% quality -> 124-337 in game; additive quality would give 110-299).
        The simulator keeps tiers, not rolled numbers, so each range is read at `roll` (0 = min, 0.5 = midpoint,
        1 = max). quality in %; default = max(the item's quality, 20): what trade's pDPS filter compares and what
        whetstones give, so crafted items and trade listings (bought at 0-20% quality) are scored alike. Pass
        quality=item.quality to reproduce the in-game line of a lower-quality item. Counts explicit,
        hybrid, essence/alloy and corruption mods with those local stats; runes, implicits and "Gain % of Damage as
        Extra" mods are not on the pDPS line and are ignored. Returns None for an item without base attack data."""
        props = dict(self.coe.items[item.base_id].get("props") or {})
        if not props.get("physical_damage_max") or not props.get("attack_time"):
            return None
        fix = self.BASE_DAMAGE_OVERRIDES.get(self.coe.item_name(self.coe.items[item.base_id]))
        if fix:
            props["physical_damage_min"], props["physical_damage_max"] = fix
        q = max(item.quality or 0, 20) if quality is None else quality
        inc = lo = hi = aspd = 0.0
        for m in item.mods:
            if m.mod_id is None or m.veiled or m.marked:
                continue
            for st in self.coe.mods[m.mod_id].get("stats", []):
                a, b = st["range"]
                v = a + (b - a) * roll
                idx = st["index"]
                if idx == self.LOCAL_INC_PHYS:
                    inc += v
                elif idx == self.LOCAL_ADD_PHYS_MIN:
                    lo += v
                elif idx == self.LOCAL_ADD_PHYS_MAX:
                    hi += v
                elif idx == self.LOCAL_ATTACK_SPEED:
                    aspd += v
        avg = (props.get("physical_damage_min", 0) + lo + props["physical_damage_max"] + hi) / 2
        aps = 1000 / props["attack_time"] * (1 + aspd / 100)
        return avg * (1 + inc / 100) * (1 + q / 100) * aps

    def effective_pdps(self, item, quality=None, roll=0.5):
        """weapon_dps x (1 + "Gain #% of Damage as Extra Physical Damage" / 100), the value read at `roll`.
        The standard score when a path can put that mod on the weapon (Perfect Essence of Abrasion), so every
        session compares such paths the same way. It is an approximation: the extra damage is real but not on the
        pDPS line, and how much it adds depends on the build. Say so when you report it."""
        v = self.weapon_dps(item, quality, roll)
        if v is None:
            return None
        extra = 0.0
        for m in item.mods:
            if m.mod_id is None or m.veiled or m.marked:
                continue
            if "as extra physical" in self.engine.text_lower(m.mod_id):
                st = (self.coe.mods[m.mod_id].get("stats") or [{"range": (0, 0)}])[0]
                a, b = st["range"]
                extra += a + (b - a) * roll
        return v * (1 + extra / 100)

    # ------------------------------------------------------------ item totals (trade "equipment" filters)
    # Trade compares items by their totals - es / ar / ev / pdps - normalised to 20% quality, runes included:
    # shown x 1.2 / (1 + q) when q < 20, the shown value otherwise (checked 2026-12-20 on 17 listings, q 7..18%).
    # Buyers care about the total, not the mods it comes from, so pricing folds the local defence / phys mods
    # into one total filter.
    DEF_PROP = {"es": "energyshield", "ar": "armour", "ev": "evasion"}
    _DEF_NAMES = {"armour": "ar", "evasion rating": "ev", "evasion": "ev", "energy shield": "es"}

    def _stat_label(self, st):
        t = self.coe.t(st["label"])
        t = re.sub(r"\[([^\]|]*)\|([^\]]*)\]", r"\2", t)
        return re.sub(r"\[([^\]]*)\]", r"\1", t).strip().lower()

    def _defence_stat(self, st):
        """('flat'|'inc', {kinds}) for a local defence stat ('+# to maximum Energy Shield', '#% increased Armour
        and Evasion'), else None."""
        lab = self._stat_label(st)
        m = re.fullmatch(r"\+?# to (?:maximum )?(armour|evasion rating|energy shield)", lab)
        if m:
            return "flat", {self._DEF_NAMES[m.group(1)]}
        m = re.fullmatch(r"#% increased (.+)", lab)
        if m:
            parts = [p.strip() for p in re.split(r",| and ", m.group(1)) if p.strip()]
            if parts and all(p in self._DEF_NAMES for p in parts):
                return "inc", {self._DEF_NAMES[p] for p in parts}
        return None

    def folded_kinds(self, item, mod_id):
        """Totals ('es'/'ar'/'ev'/'pdps') this mod's first stat feeds on this base - such a mod is priced through
        the total, not as its own requirement. Empty set for every other mod. Reading the first stat only is enough:
        checked 2026-12-20 on the whole CoE data, no multi-stat mod has a defence or local phys stat after a first
        stat that is neither (re-check after a data update)."""
        stats = self.coe.mods[mod_id].get("stats") or []
        if not stats:
            return set()
        props = self.coe.items[item.base_id].get("props") or {}
        st = stats[0]
        if props.get("physical_damage_max") and st["index"] in (self.LOCAL_INC_PHYS, self.LOCAL_ADD_PHYS_MIN,
                                                               self.LOCAL_ATTACK_SPEED):
            return {"pdps"}
        d = self._defence_stat(st)
        if d:
            return {k for k in d[1] if props.get(self.DEF_PROP[k])}
        # resistances: priced through trade's pseudo totals - elemental (fire + cold + lightning) as one, chaos on
        # its own; a hybrid "Fire and Chaos" feeds both
        return ({"eleres"} if self.mod_eleres(mod_id) else set()) | ({"chaosres"} if self.mod_chaosres(mod_id) else set())

    def defence_raw(self, item, kind, roll=0.5):
        """(base + flat) x (1 + inc% / 100) from base data and mods read at `roll`; no quality, no runes."""
        base = (self.coe.items[item.base_id].get("props") or {}).get(self.DEF_PROP[kind]) or 0
        flat = inc = 0.0
        for m in item.mods:
            if m.mod_id is None or m.veiled or m.marked:
                continue
            for st in self.coe.mods[m.mod_id].get("stats", []):
                d = self._defence_stat(st)
                if d and kind in d[1]:
                    a, b = st["range"]
                    v = a + (b - a) * roll
                    if d[0] == "flat":
                        flat += v
                    else:
                        inc += v
        return (base + flat) * (1 + inc / 100)

    def _mod_lines(self, mod_id, roll):
        m = self.coe.mods[mod_id]
        vals = iter([st["range"][0] + (st["range"][1] - st["range"][0]) * roll for st in m.get("stats") or []])
        return re.sub(r"#", lambda _: f"{next(vals, 0):g}", self.coe.mod_text(m)).split(" / ")

    def mod_eleres(self, mod_id, roll=0.5):
        """Elemental resistance a mod adds to trade's pseudo total (all-ele 3x, two-element 2x, chaos excluded),
        its ranges read at `roll`."""
        return eleres_total(self._mod_lines(mod_id, roll))

    def mod_chaosres(self, mod_id, roll=0.5):
        """Chaos resistance a mod adds to trade's pseudo total (pure mod, or the chaos part of a hybrid)."""
        return chaosres_total(self._mod_lines(mod_id, roll))

    def totals_q20(self, item):
        """{'es'|'ar'|'ev'|'pdps': total at 20% quality, 'eleres': total elemental resistance} from the properties
        and mod lines shown in the pasted game text (exact rolls, implicits and runes included), normalised like
        trade does. {} when the text had no properties."""
        p = item.props or {}
        q = item.quality or 0
        k = 1.2 / (1 + q / 100) if q < 20 else 1.0
        out = {key: p[key] * k for key in ("es", "ar", "ev") if p.get(key)}
        if p.get("phys") and p.get("aps"):
            out["pdps"] = (p["phys"][0] + p["phys"][1]) / 2 * p["aps"] * k
        for key in ("eleres", "chaosres"):
            if p.get(key) is not None:
                out[key] = p[key]                      # not scaled by quality
        return out

    def projected_totals(self, before, after, totals=None):
        """Totals of `after` (e.g. `before` + one crafted mod): the shown totals of `before` scaled by the change of
        the formula value (mods at their midpoint). Keeps the exact rolls and runes already on the item."""
        totals = totals if totals is not None else self.totals_q20(before)
        out = {}
        for key, v in totals.items():
            if key in ("eleres", "chaosres"):
                f = self.mod_eleres if key == "eleres" else self.mod_chaosres
                s = lambda it: sum(f(m.mod_id) for m in it.mods if m.mod_id is not None)  # noqa: E731
                out[key] = v + s(after) - s(before)
                continue
            if key == "pdps":
                b, a = self.weapon_dps(before, quality=0), self.weapon_dps(after, quality=0)
            else:
                b, a = self.defence_raw(before, key), self.defence_raw(after, key)
            out[key] = v * (a / b) if b else v
        return out

    def junk_audit(self, item, keep, omens_only=False) -> str:
        """Before writing strategies: how each unwanted mod can be removed on THIS item, what it costs, and whether
        the method is certain to hit junk. keep: list of Req, or fn(mod) -> bool, for the mods to keep.
        Methods: Sinistral/Dextral Annulment (random mod of that side), Whittling + Chaos (lowest mod level, ties
        random; also adds a random mod), Sinistral/Dextral Erasure + Chaos (random mod of that side, adds a random
        mod), Perfect Essence + Sinistral/Dextral Crystallisation (random mod of that side, adds the essence mod;
        one crafted mod per item), Perfect forgemark + Reforge (a chosen mod, becomes a random FRACTURED mod).
        'certain' = every mod the method can remove is junk, so the kept mods are never at risk."""
        eng = self.engine
        keepf = keep if callable(keep) else (lambda m: any(r.matches(eng, item, m) for r in keep))
        live = [m for m in item.mods if not m.fractured and not m.veiled and not m.marked and m.type in (PREFIX, SUFFIX)]
        side_name = {PREFIX: "prefix", SUFFIX: "suffix"}
        lines = ["mods (side, tier, mod level, keep?):"]
        for m in item.mods:
            if m.mod_id is None:
                continue
            tr = eng.tier_rank(item.cls, m.mod_id)
            flag = "fractured" if m.fractured else ("KEEP" if keepf(m) else "junk")
            lines.append(f"  {side_name.get(m.type, '?'):6} T{tr or '-'}  lvl {m.minlvl:>3}  {flag:9} {eng.text_lower(m.mod_id)[:70]}")
        p = lambda n: self.price(n) or 0.0
        rows = []
        crafted = any((m.essence or m.crafted) and not m.fractured for m in item.mods)
        for side, sname in ((PREFIX, "Sinistral"), (SUFFIX, "Dextral")):
            on = [m for m in live if m.type == side]
            if not on:
                continue
            safe = all(not keepf(m) for m in on)
            rows.append((f"Orb of Annulment + Omen of {sname} Annulment", p("Orb of Annulment") + p(f"Omen of {sname} Annulment"),
                         safe, f"random {side_name[side]} ({len(on)} on item)"))
            rows.append((f"Chaos Orb + Omen of {sname} Erasure", p("Chaos Orb") + p(f"Omen of {sname} Erasure"),
                         safe, f"random {side_name[side]}, then adds a random mod"))
            if not crafted:
                rows.append((f"Perfect Essence + Omen of {sname} Crystallisation", p(f"Omen of {sname} Crystallisation"),
                             safe, f"random {side_name[side]}, adds the essence mod (+ essence price; e.g. Abrasion = extra phys)"))
        if live:
            lo = min(m.minlvl for m in live)
            ties = [m for m in live if m.minlvl == lo]
            rows.append(("Chaos Orb + Omen of Whittling", p("Chaos Orb") + p("Omen of Whittling"),
                         all(not keepf(m) for m in ties), f"lowest mod level = {lo} ({len(ties)} mod(s)), then adds a random mod"))
        if not item.fractured:
            try:
                mat = self.forgemark_material(item, "perfect")
                rows.append((f"{mat} forgemark + Reforge", p(mat), True,
                             "chosen mod -> random fractured mod of the same side (several marks reforge together)"))
            except CraftError:
                pass
        lines.append("removal methods on this item (cost in chaos, without the essence itself):")
        for name, cost, safe, what in sorted(rows, key=lambda r: (not r[2], r[1])):
            lines.append(f"  {'certain' if safe else 'RISKY  '}  {cost:7.1f}  {name:52} {what}")
        lines.append("Also consider leaving some junk: a path that removes less often costs far less for a similar score.")
        return "\n".join(lines)

    SANGUAR = {"weapon": "Sanguar Resin", "armour": "Sanguar Thread", "jewellery": "Sanguar Oil"}

    def forgemark_material(self, item, tier):
        slot = self.engine.slot(item)
        kind = {"belt": "armour", "other": "weapon"}.get(slot, slot)
        if tier == "upgrade":
            if kind not in self.SANGUAR:
                raise CraftError("no Sanguar upgrade material for this item type")
            return self.SANGUAR[kind]
        return self.FORGE[kind][{"": 0, "greater": 1, "perfect": 2}[tier]]

    def catalyst_name(self, kind, refined=False):
        """Exact game name of a catalyst kind, looked up in CoE item names (e.g. 'flesh' -> 'Flesh Catalyst')."""
        tag = self.engine.catalyst_tag(kind)
        keys = [k for k, v in CATALYST_TAG.items() if v == tag]
        for name in self.engine.item_names.values():
            n = name.lower()
            if "catalyst" in n and ("refined" in n) == refined and any(k.replace("-", "") in n.replace("-", "") for k in keys):
                return name
        return f"{'Refined ' if refined else ''}{kind.capitalize()} Catalyst"

    def chooser(self, target, item):
        eng = self.engine

        def score(mid):
            if target is None:
                return 0
            probe = item.copy()
            idx = next(i for i, m in enumerate(probe.mods) if m.veiled)
            probe.mods[idx] = eng.make_mod(mid, desecrated=True)
            return (2 if target.met(eng, probe) else 0) + target.progress(eng, probe)

        return lambda picks: max(picks, key=score)

    def reroll_policy(self, target, item):
        """Abyssal Echoes default: reroll when no option in the first set advances `target` beyond the item
        as it is without the unrevealed mod."""
        eng = self.engine
        bare = item.copy()
        bare.mods = [m for m in bare.mods if not m.veiled]
        base = (2 if target.met(eng, bare) else 0) + target.progress(eng, bare)
        pick = self.chooser(target, item)

        def reroll(picks):
            probe = item.copy()
            idx = next(i for i, m in enumerate(probe.mods) if m.veiled)
            probe.mods[idx] = eng.make_mod(pick(picks), desecrated=True)
            return (2 if target.met(eng, probe) else 0) + target.progress(eng, probe) <= base

        return reroll

    def _probe(self, item, mid):
        probe = item.copy()
        idx = next(i for i, m in enumerate(probe.mods) if m.veiled)
        probe.mods[idx] = self.engine.make_mod(mid, desecrated=True)
        return probe

    def score_chooser(self, score, item):
        """Reveal chooser for score-based crafting: the option giving the highest score(item)."""
        return lambda picks: max(picks, key=lambda mid: score(self._probe(item, mid)) or 0)

    def score_reroll(self, score, item, threshold):
        """Abyssal Echoes policy for score-based crafting: reroll when the best option of the first set raises
        score(item) by less than `threshold` over the item without the unrevealed mod."""
        bare = item.copy()
        bare.mods = [m for m in bare.mods if not m.veiled]
        base = score(bare) or 0
        pick = self.score_chooser(score, item)
        return lambda picks: (score(self._probe(item, pick(picks))) or 0) - base < threshold

    def sweep(self, make_strategy, values, n=5000, seed=1, score=None, thresholds=(), show=True):
        """Run make_strategy(v) for every v in values (e.g. an Abyssal Echoes reroll threshold, a stop rule).
        Returns [(v, result)]; with show=True prints one line per value (cost, score median/p90, shares)."""
        rows = []
        for v in values:
            r = self.run(make_strategy(v), n=n, seed=seed, score=score, thresholds=thresholds)
            rows.append((v, r))
            if show:
                sc = r.get("score") or {}
                ge = " ".join(f">={t:g}:{100*x:.1f}%" for t, x in (sc.get("ge") or {}).items())
                print(f"  {str(v):>8}  cost {self.fmt(r['cost_per_attempt']):>24}  p={100*r['p']:.1f}%"
                      + (f"  median {sc['p50']:,.0f}  p90 {sc['p90']:,.0f}  {ge}" if sc else ""))
        return rows

    def market_frontier(self, listings, score):
        """Price ladder from trade listings (Session.trade().find(...)["listings"]): score every listing with
        the SAME score the craft runs use, sort by price and keep each listing that beats every cheaper one.
        Trade returns the CHEAPEST listings first, so one search on the key mod alone only covers junk items:
        merge several searches (key mod alone + key mod with each score-raising mod, no tier filters) - see
        market_ladder(). Duplicates are dropped. Returns rows {"price": chaos, "score": x, "listing": li}.
        Compare a craft's median/p75 with frontier_price()."""
        pts, seen = [], set()
        for li in listings:
            k = (li.get("name"), li.get("price_chaos"), li.get("indexed"), tuple(li.get("mods") or ()))
            if k in seen:
                continue
            seen.add(k)
            if li.get("price_chaos") is None or li["item"].corrupted or li.get("rarity") == "Unique":
                continue
            v = score(li["item"])
            if v is not None:
                pts.append({"price": li["price_chaos"], "score": v, "listing": li})
        pts.sort(key=lambda x: (x["price"], -x["score"]))
        out, best = [], -math.inf
        for x in pts:
            if x["score"] > best:
                out.append(x); best = x["score"]
        return out

    def market_ladder(self, base, key_reqs, extra_reqs, score, limit=30, max_requests=24):
        """Run one trade search on key_reqs alone and one per extra Req (key_reqs + that Req), merge the listings
        and return market_frontier(...). Give key_reqs their tier (a group without min_tier also matches every
        low tier, and those cheap items fill the results). Results are cheapest-first, so pass each score mod
        once without a tier and once with a tier floor (e.g. min_tier=3) to reach the upper part of the ladder.
        Cost: every search not in the cache is 1 search + ceil(limit / 10) fetches, 15 s apart - 1 + 4 extra_reqs
        at limit 30 is 20 requests, 5 minutes. The cost is printed first; above max_requests nothing is sent and
        ValueError says how many it would be: tell the user, and pass a bigger max_requests once they agree (or
        use fewer extra_reqs / a smaller limit). With POE2_TRADE_PLAN=1 nothing is sent at all and the exact
        count is printed at exit. Uniques and corrupted listings are skipped."""
        import trade as trade_mod
        t, lst = self.trade(), []
        reqsets = [list(key_reqs) + ([extra] if extra else []) for extra in [None] + list(extra_reqs)]
        uncached = sum(1 for rs in reqsets if t.find(base, rs, limit=limit, cache_only=True) is None)
        todo = uncached * (1 + math.ceil(limit / 10))
        print(f"[trade] market_ladder: {len(reqsets)} searches ({len(reqsets) - uncached} cached) - up to {todo} "
              f"requests, ~{todo * trade_mod.RateLimiter.TRADE_GAP / 60:.1f} min", file=sys.stderr)
        if todo > max_requests and not trade_mod.PLAN_ONLY:
            raise ValueError(f"market_ladder would send up to {todo} trade requests (~{todo * trade_mod.RateLimiter.TRADE_GAP / 60:.0f}"
                             f" min), over max_requests={max_requests}: tell the user the cost first, then pass "
                             f"max_requests={todo} - or use fewer extra_reqs / a smaller limit")
        for rs in reqsets:
            lst += t.find(base, rs, limit=limit)["listings"]
        return self.market_frontier(lst, score)

    @staticmethod
    def frontier_price(frontier, value):
        """Cheapest frontier price for an item scoring at least `value` (None if the market has none)."""
        return next((x["price"] for x in frontier if x["score"] >= value), None)

    @property
    def chaos_per_div(self):
        if self.prices is None:
            return None
        return self.price("Divine Orb", "chaos")

    def fmt(self, chaos):
        """123.4 -> "123 chaos (5.37 div)"; small sums keep their digits: 0.068 -> "0.07 chaos (0.003 div)"."""
        if chaos is None:
            return "?"
        if chaos == math.inf:
            return "inf"

        def num(x, big, places):            # never print a paid amount as 0
            if x == 0 or abs(x) >= big:
                return f"{x:,.{0 if big >= 10 else 2}f}"
            for p in places:
                if abs(x) >= 10 ** -p:
                    return f"{x:.{p}f}"
            return f"<{10 ** -places[-1]:.{places[-1]}f}"

        cpd = self.chaos_per_div
        out = num(chaos, 10, (1, 2)) + " chaos"
        return out + (f" ({num(chaos / cpd, 0.01, (3, 4))} div)" if cpd else "")

    def price(self, name, unit=UNIT):
        if self.prices is None:
            return None
        cache = self.__dict__.setdefault("_price_cache", {})
        if (name, unit) not in cache:
            p = self.prices.get(name)
            cache[(name, unit)] = None if p is None else p[unit]
        return cache[(name, unit)]

    def run(self, strategy, n=10000, seed=1, unit=UNIT, score=None, thresholds=()):
        """score: optional fn(item) -> number (e.g. self.weapon_dps), evaluated on the final item of every
        SUCCESSFUL attempt; the result gets r["score"] = mean, p10/p50/p90/p99, max and, for each threshold t, the
        share of successes with score >= t. Use it when a yes/no target is ~0% and paths must be compared by how
        good the finished item is (let the strategy return True for every finished item, False when it is lost)."""
        rng = random.Random(seed)
        succ, costs, steps, spend_tot, errors, stopped = 0, [], [], {}, {}, 0
        scores = []
        for _ in range(n):
            c = Craft(self, rng)
            ok = False
            try:
                ok = bool(strategy(c))
            except StopCraft:
                stopped += 1
            except CraftError as ex:
                errors[str(ex)] = errors.get(str(ex), 0) + 1
            cost = c.extra_cost
            for name, q in c.spent.items():
                spend_tot[name] = spend_tot.get(name, 0) + q
                if not name.startswith("[buy]"):
                    p = self.price(name, unit)
                    cost += (p or 0) * q
            costs.append(cost)
            steps.append(c.steps)
            succ += ok
            if ok and score is not None:
                v = score(c.item)
                if v is not None:
                    scores.append(v)
        unpriced = sorted(k for k in spend_tot if not k.startswith("[buy]") and self.price(k) is None) if self.prices else []
        thin = sorted(k for k in spend_tot if self.prices and not k.startswith("[buy]") and
                      (self.prices.get(k) or {}).get("reliable") is False)
        p = succ / n
        mean_cost = statistics.fmean(costs)
        score_stats = None
        if score is not None and scores:
            scores.sort()
            qs = lambda f: scores[int(f * (len(scores) - 1))]
            score_stats = {"n": len(scores), "mean": statistics.fmean(scores), "p10": qs(.1), "p50": qs(.5),
                           "p90": qs(.9), "p99": qs(.99), "max": scores[-1],
                           "ge": {t: sum(v >= t for v in scores) / len(scores) for t in thresholds}}
        return {"score": score_stats, "n": n, "success": succ, "p": p,
                "p_ci95": wilson(succ, n),
                "cost_per_attempt": mean_cost, "cost_per_success": (mean_cost / p) if p else math.inf,
                "cost_p50": statistics.median(costs), "cost_p90": sorted(costs)[int(0.9 * (n - 1))],
                "avg_steps": statistics.fmean(steps), "avg_spend": {k: v / n for k, v in sorted(spend_tot.items(), key=lambda kv: -kv[1])},
                "errors": errors, "stopped": stopped, "unpriced": unpriced, "low_volume_prices": thin, "unit": unit,
                "league": self.prices.data["league"] if self.prices else None,
                "prices_age_min": round(self.prices.age_min) if self.prices else None,
                "prices_warnings": self.prices.warnings if self.prices else []}

    def item_from_text(self, text, quiet=False):
        """Item copied in game (Ctrl+C or Ctrl+Alt+C) -> simulator Item. Parsed once per distinct text."""
        cache = self.__dict__.setdefault("_text_items", {})
        if text not in cache:
            from itemtext import ItemTextParser
            cache[text] = ItemTextParser(self.engine).parse(text)
            if not quiet:
                for w in cache[text][1]:
                    print("WARNING:", w)
        return cache[text][0]

    def trade(self, league=None):
        """Lazy trade2 client sharing this session's engine and prices. The league defaults to the prices' league,
        so trade listings and poe.ninja prices always come from the same league."""
        if getattr(self, "_trade", None) is None:
            from trade import Trade
            self._trade = Trade(self.engine, league or (self.prices.data["league"] if self.prices else None),
                                prices=self.prices)
        return self._trade

    def evaluate_listings(self, listings, finish, n=5000, seed=1, unit=UNIT):
        """For each trade listing: buy it, run finish(c) (c.item is already the listing), repeat on failure
        by buying another copy at the same price. Returns rows sorted by expected cost per success."""
        rows = []
        for li in listings:
            if li.get("price_chaos") is None or li["item"].corrupted or li.get("rarity") == "Unique":
                continue

            def strat(c, li=li):
                c.load(li["item"], li["price_chaos"], "listing")
                return finish(c)
            r = self.run(strat, n=n, seed=seed, unit=unit)
            rows.append({"listing": li, "p": r["p"], "cost_per_success": r["cost_per_success"],
                         "finish_cost_per_attempt": r["cost_per_attempt"] - li["price_chaos"], "report": r})
        return sorted(rows, key=lambda x: x["cost_per_success"])

    def report(self, r) -> str:
        f = self.fmt if r["unit"] == "chaos" else (lambda x: f"{x:,.1f} {r['unit']}")
        lines = [f"attempts {r['n']}, success {r['success']} -> p = {100*r['p']:.2f}% (95% CI {100*r['p_ci95'][0]:.2f}-{100*r['p_ci95'][1]:.2f}%)",
                 f"cost per attempt {f(r['cost_per_attempt'])} (median {f(r['cost_p50'])}, p90 {f(r['cost_p90'])})",
                 f"expected cost per success {f(r['cost_per_success'])}; avg steps {r['avg_steps']:.1f}",
                 "avg currency per attempt: " + ", ".join(f"{k} x{v:.2f}" for k, v in r["avg_spend"].items())]
        sc = r.get("score")
        if sc:
            lines.append(f"score of {sc['n']} finished items: mean {sc['mean']:,.0f}, p10 {sc['p10']:,.0f}, p50 {sc['p50']:,.0f}, "
                         f"p90 {sc['p90']:,.0f}, p99 {sc['p99']:,.0f}, max {sc['max']:,.0f}")
            if sc["ge"]:
                lines.append("  share >= " + ", ".join(f"{t:g}: {100*v:.1f}%" for t, v in sc["ge"].items()))
        if r["errors"]:
            lines.append("illegal-step endings: " + ", ".join(f"{k}: {v}" for k, v in r["errors"].items()))
        if r["stopped"]:
            lines.append(f"abandoned by strategy: {r['stopped']}")
        if r["unpriced"]:
            lines.append(f"UNPRICED (counted as 0; not traded in {r.get('league')} - check the item exists in this league, "
                         "see scripts/availability.py): " + ", ".join(r["unpriced"]))
        if r["low_volume_prices"]:
            lines.append("low-volume prices (unreliable): " + ", ".join(r["low_volume_prices"]))
        if r.get("prices_age_min") is not None and r["prices_age_min"] > 90:
            lines.append(f"prices are {r['prices_age_min'] / 60:.1f} h old (poe.ninja)")
        for w in r.get("prices_warnings") or []:
            lines.append("PRICES: " + w)
        return "\n".join(lines)
