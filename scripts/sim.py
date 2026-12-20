"""PoE2 crafting simulator that mirrors Craft of Exile 2's emulator rules (package_poe2.js, patch data 1.0.0.5.2).

Rules ported from CoE (function names in brackets):
  * Random mod roll [getFilteredModPool/rollAffix]: weighted by classmods weight x generation multiplier (gtags);
    a group is excluded if it shares a family with any explicit mod on the item; side limits magic 1/1, rare 3/3;
    min modifier level drops tiers below the level EXCEPT the highest tier available at the item level;
    tiers need minlvl <= ilvl <= maxlvl. Homogenising = group must share a labelled tag with an existing mod.
  * Annul [getRemovableModifiers]: random non-fractured explicit (side/desecrated filters from omens).
  * Chaos [poe2_chaos]: remove (Whittling: lowest minlvl, ties random; Erasure: side) then roll 1 (any side).
  * Perfect/Corrupted essence & Alloy [poe2_essence]: removal side = Crystallisation omen side, else essence side
    if that side is full, else any; Lesser/Normal/Greater: magic -> rare + essence mod.
  * Desecrate [poe2_desecrate]: if no open slot -> annul random first; side 50/50 if both open (Necromancy omen
    forces side and annuls that side if full); adds an unrevealed mod. Reveal [getRevealPicks]: 3 options, of which
    1/2/3 are desecrated-pool mods with prob .80/.15/.05, rest from the base pool of that side (min level kept);
    Abyssal Echoes = one optional reroll of the options; the new set REPLACES the first (no going back) and the
    omen is consumed by the reveal whether the reroll is used or not (1.0, user-confirmed 2026-12-19; CoE merges
    both sets, which overstates it). Lord omen guarantees one mod with that lord's tag.
  * Fracture [fracture]: random explicit that is not unrevealed/marked. 1.0 rule enforced: rare with >= 4
    fracturable mods (desecrated excluded) and no fractured mod.
  * Forgemark / Bloodvial [applyForgemark] + Reforge [reforge]: marked mod removed; reforge rolls one mod of the
    same side per mark (min level 35/50 for Greater/Perfect marks; bloodmark pool for vials) and fractures it.
  * Flux [flux/convertRandomModifier]: replace one random convertible resistance mod via mods.conversions.
  * Catalysts [quality(tag)]: jewellery quality of one tag, amount by item level (30*e^(-ilvl/30)-0.3, 1..20,
    a roll of 1 becomes 2 with 20%), another catalyst type resets quality; cap 20 (Vaal Catalysing Infuser +10).
    Catalysing Exaltation [exaltedParams]: mods with that tag get weight x (1 + 0.2*q), above 20%:
    x (5 + 0.12*(q-20)); the quality is consumed.
  * Vaal Orb [poe2_vaal]: equal outcomes - equipment {no change, reroll 1-3 mods, corrupted (enchant) mod, socket},
    jewel {no change x2, corrupted mod, wild divine}; Omen of Corruption removes "no change" (legacy leagues only,
    not obtainable in 1.0 - rejected unless Engine(allow_legacy=True)). Architect's Orb: 50%
    destroy / 50% corrupted mod. Orbs of Sacrifice [vaal_sacrifice]: upgrade a corrupted mod (corruption_upgrades),
    then remove a random non-fractured explicit.
  * Omen of Putrefaction: all non-fractured explicits -> unrevealed desecrated mods up to 3/3, item corrupted.
    Altered Collarbone [poe2_desecrate_breach]: reveal options from the base pool also include Breach
    (otherworldly, influence 1010) mods.
  * Sanguar Resin/Thread/Oil [upgrade_forgemark]: item ilvl <= 35; on Reforge the marked mod becomes the next tier.
  * Distilled/Liquid Emotions on jewels [poe2_emotions]: random mod from the emotion's list (1 crafted mod max);
    removes a random mod first (from the same side if that side is full).
Not modelled: Vaal outcome weights are CoE's equal split (GGG unpublished); Divine/Sanctification/Blessed (values
only); sockets/runes; Hinekora's Lock.
"""
from __future__ import annotations

import math
import random
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coe_data import CoeData  # noqa: E402

PREFIX, SUFFIX = 1, 2
NORMAL, MAGIC, RARE = 0, 1, 2

_ELE = ("fire", "cold", "lightning")
_RES_ALL = __import__("re").compile(r"^\s*([+-]?\d+(?:\.\d+)?)(?:\([^)]*\))?% to all Elemental Resistances", 2)
_RES_TWO = __import__("re").compile(r"^\s*([+-]?\d+(?:\.\d+)?)(?:\([^)]*\))?% to (Fire|Cold|Lightning|Chaos) and "
                                    r"(Fire|Cold|Lightning|Chaos) Resistances", 2)
_RES_CHAOS = __import__("re").compile(r"^\s*([+-]?\d+(?:\.\d+)?)(?:\([^)]*\))?% to Chaos Resistance\b", 2)
_RES_ONE = __import__("re").compile(r"^\s*([+-]?\d+(?:\.\d+)?)(?:\([^)]*\))?% to (Fire|Cold|Lightning) Resistance\b", 2)


def eleres_total(lines):
    """Total elemental resistance of shown mod lines (implicits, runes, explicits), like trade's pseudo stat
    "+#% total Elemental Resistance": fire + cold + lightning, "all Elemental" counts 3x, "X and Y" counts each
    elemental one (chaos excluded - it is valued on its own). Advanced-copy values "+38(36-40)%" read as 38."""
    total = 0.0
    for ln in lines:
        m = _RES_ALL.search(ln)
        if m:
            total += 3 * float(m.group(1))
            continue
        m = _RES_TWO.search(ln)
        if m:
            total += float(m.group(1)) * sum(1 for g in (m.group(2), m.group(3)) if g.lower() in _ELE)
            continue
        m = _RES_ONE.search(ln)
        if m:
            total += float(m.group(1))
    return total


def chaosres_total(lines):
    """Total chaos resistance of shown mod lines, like trade's pseudo "+#% total to Chaos Resistance": the pure
    mod plus the chaos part of "X and Chaos Resistances" hybrids (their elemental part goes to eleres_total)."""
    total = 0.0
    for ln in lines:
        m = _RES_TWO.search(ln)
        if m:
            total += float(m.group(1)) * sum(1 for g in (m.group(2), m.group(3)) if g.lower() == "chaos")
            continue
        m = _RES_CHAOS.search(ln)
        if m:
            total += float(m.group(1))
    return total
BASE_INF, DESECRATED_INF, ESSENCE_INF, BLOODMARK_INF = 6, 1000, 1001, 1011
IGNORE_ILVL_INF = {1000, 1001, 1008}
MAX_AFFIXES = {MAGIC: {PREFIX: 1, SUFFIX: 1}, RARE: {PREFIX: 3, SUFFIX: 3}}
DESECRATION_SPAWN_RATE = [0.80, 0.15, 0.05]
MIN_LEVEL = {"transmute": (44, 70), "augment": (44, 70), "regal": (35, 50), "exalt": (35, 50), "chaos": (35, 50)}
ORB_NAMES = {"transmute": "Orb of Transmutation", "augment": "Orb of Augmentation", "regal": "Regal Orb",
             "exalt": "Exalted Orb", "chaos": "Chaos Orb"}
OMEN_ALIASES = {  # friendly name -> CoE action key (item key Metadata/Items/Currency/<key>)
    "sinistral exaltation": "OmenOnExaltAddPrefixes", "dextral exaltation": "OmenOnExaltAddSuffixes",
    "greater exaltation": "OmenOnExaltAddTwoMods", "homogenising exaltation": "OmenOnExaltAddExistingModType",
    "catalysing exaltation": "OmenOnExaltConsumeQuality",
    "sinistral coronation": "OmenOnRegalPrefix", "dextral coronation": "OmenOnRegalSuffix",
    "homogenising coronation": "OmenOnRegalAddExistingModType",
    "sinistral alchemy": "OmenOnAlchemyMaximumPrefixes", "dextral alchemy": "OmenOnAlchemyMaximumSuffixes",
    "sinistral annulment": "OmenOnAnnulRemovePrefixes", "dextral annulment": "OmenOnAnnulRemoveSuffixes",
    "greater annulment": "OmenOnAnnulRemoveTwoMods", "light": "OmenOnAnnulRemoveAbyssMod",
    "sinistral erasure": "OmenOnChaosPrefix", "dextral erasure": "OmenOnChaosSuffix", "whittling": "OmenOnChaosLowestLevelMod",
    "sinistral crystallisation": "OmenOnPerfectEssencePrefix", "dextral crystallisation": "OmenOnPerfectEssenceSuffix",
    "sinistral necromancy": "OmenOnAbyssAddPrefixes", "dextral necromancy": "OmenOnAbyssAddSuffixes",
    "abyssal echoes": "OmenOnAbyssRerollOptions", "putrefaction": "OmenOnAbyssVeilAllAndCorrupt",
    "sovereign": "OmenOnAbyssGuarenteeLichTypeMod1", "liege": "OmenOnAbyssGuarenteeLichTypeMod2",
    "blackblooded": "OmenOnAbyssGuarenteeLichTypeMod3",
    "corruption": "OmenOnVaalRemoveDoNothingOutcome", "sanctification": "OmenOnDivineSanctify", "blessed": "OmenOnDivineRerollImplicits",
}
LORD_TAG = {"OmenOnAbyssGuarenteeLichTypeMod1": "ulaman_mod", "OmenOnAbyssGuarenteeLichTypeMod2": "amanamu_mod",
            "OmenOnAbyssGuarenteeLichTypeMod3": "kurgal_mod"}
# which omens each operation reads (CoE methods.crafting "omens" lists)
OMENS_FOR = {
    "regal": {"OmenOnRegalPrefix", "OmenOnRegalSuffix", "OmenOnRegalAddExistingModType"},
    "alchemy": {"OmenOnAlchemyMaximumPrefixes", "OmenOnAlchemyMaximumSuffixes"},
    "exalt": {"OmenOnExaltAddPrefixes", "OmenOnExaltAddSuffixes", "OmenOnExaltAddTwoMods",
              "OmenOnExaltAddExistingModType", "OmenOnExaltConsumeQuality"},
    "chaos": {"OmenOnChaosPrefix", "OmenOnChaosSuffix", "OmenOnChaosLowestLevelMod"},
    "annul": {"OmenOnAnnulRemovePrefixes", "OmenOnAnnulRemoveSuffixes", "OmenOnAnnulRemoveTwoMods", "OmenOnAnnulRemoveAbyssMod"},
    "essence": {"OmenOnPerfectEssencePrefix", "OmenOnPerfectEssenceSuffix"},
    "desecrate": {"OmenOnAbyssAddPrefixes", "OmenOnAbyssAddSuffixes", "OmenOnAbyssRerollOptions",
                  "OmenOnAbyssVeilAllAndCorrupt", *LORD_TAG},
    "vaal": {"OmenOnVaalRemoveDoNothingOutcome"},
}
OMEN_INCOMPAT = [  # gameConstants.omenIncompatibilities
    {"OmenOnAlchemyMaximumPrefixes", "OmenOnAlchemyMaximumSuffixes"}, {"OmenOnRegalPrefix", "OmenOnRegalSuffix"},
    {"OmenOnExaltAddPrefixes", "OmenOnExaltAddSuffixes"}, {"OmenOnAnnulRemovePrefixes", "OmenOnAnnulRemoveSuffixes"},
    {"OmenOnPerfectEssenceSuffix", "OmenOnPerfectEssencePrefix"}, {"OmenOnAbyssAddPrefixes", "OmenOnAbyssAddSuffixes"},
    {"OmenOnChaosPrefix", "OmenOnChaosSuffix"}, set(LORD_TAG)]
# still in CoE data, but not obtainable in the 1.0 challenge league (legacy leagues only). Engine(allow_legacy=True)
# accepts them for Standard / legacy-league questions.
# Evidence 2026-12-17 (scripts/availability.py): listed in the official trade item data but not traded at all in the
# league on poe.ninja; Corruption and Homogenising Exaltation confirmed removed by the user in game.
LEGACY_OMENS = {
    "OmenOnVaalRemoveDoNothingOutcome": "Omen of Corruption (user-confirmed)",
    "OmenOnExaltAddExistingModType": "Omen of Homogenising Exaltation (user-confirmed)",
    "OmenOnRegalAddExistingModType": "Omen of Homogenising Coronation (no league market)",
}
# Not in the 1.0 game at all: absent from the official trade item data (all leagues) and from poe.ninja. CoE still
# lists them. Always rejected.
REMOVED_OMENS = {
    "OmenOnRegalPrefix": "Omen of Sinistral Coronation", "OmenOnRegalSuffix": "Omen of Dextral Coronation",
    "OmenOnAlchemyMaximumPrefixes": "Omen of Sinistral Alchemy", "OmenOnAlchemyMaximumSuffixes": "Omen of Dextral Alchemy",
    "OmenOnAnnulRemoveTwoMods": "Omen of Greater Annulment",
}
NOT_SIMULATED_OMENS = {"OmenOnDivineSanctify": "Sanctification only rescales values",
                       "OmenOnDivineRerollImplicits": "Omen of the Blessed only rerolls implicit values"}
CORRUPTED_TYPE = 5                       # corruption enchant / implicit modifiers
OTHERWORLDLY_INF = 1010                  # Breach mods (Altered Collarbone reveal)
JEWEL_GROUP = 10
EQUIPMENT_GROUPS = {1, 2, 3, 4, 5, 6, 7, 8}
MAX_DEFAULT_QUALITY = 20
FRACTURED_SPAWN_KEYS = {"CraftedJewelAdditionalPrefixAllowed", "CraftedJewelAdditionalSuffixAllowed", "EssenceBreach"}
CATALYST_TAG = {"adaptive": "attribute", "carapace": "defences", "chayula": "chaos", "esh": "lightning", "flesh": "life",
                "neural": "mana", "reaver": "attack", "sibilant": "caster", "skittering": "speed", "tul": "cold",
                "uul-netol": "physical", "uulnetol": "physical", "xoph": "fire", "necrotic": "minion"}
VAAL_OUTCOMES = {"equipment": ["no_change", "reroll_up_to_three", "add_corrupted_modifier", "add_socket"],
                 "jewel": ["no_change", "add_corrupted_modifier", "wild_divine", "no_change"]}
SACRIFICE_SLOTS = {"yaomac": {"weapon"}, "kopec": {"armour"}, "kamasa": {"jewellery", "belt"}, "yugul": {"jewel"}}
BONES = ("gnawed", "preserved", "ancient", "altered")


class CraftError(Exception):
    """The operation is not legal on this item (CoE would refuse it)."""


@dataclass
class Mod:
    group: int | None
    mod_id: int | None
    type: int                      # PREFIX / SUFFIX
    influence: int | None = None
    families: frozenset = frozenset()
    tags: frozenset = frozenset()
    minlvl: int = 0
    fractured: bool = False
    veiled: bool = False           # unrevealed desecrated
    desecrated: bool = False       # revealed desecrated mod (any origin)
    marked: dict | None = None     # forgemark params {level, blood, upgrade}
    essence: bool = False
    params: dict | None = None     # unrevealed-mod params {level, reroll, tag, breach}
    crafted: bool = False          # Distilled Emotion modifier (max 1 per item)
    values: tuple | None = None    # rolled numbers read from game text, in stat order (None = only the tier known)


@dataclass
class Item:
    base_id: int
    cls: int
    ilvl: int
    rarity: int = NORMAL
    mods: list = field(default_factory=list)
    corrupted: bool = False
    quality: int = 0                 # catalyst quality (jewellery)
    quality_tag: str | None = None   # tag key of that quality, e.g. "life"
    destroyed: bool = False          # Architect's Orb
    sockets: int = 0                 # sockets added by Vaal (not used for mods)
    props: dict | None = None        # shown properties from game text: es/ar/ev, phys (min, max), aps (runes included)

    def count(self, t):
        return sum(1 for m in self.mods if m.type == t)

    def open(self, t):
        mx = MAX_AFFIXES.get(self.rarity)
        return 0 if mx is None else mx[t] - self.count(t)

    @property
    def fractured(self):
        return any(m.fractured for m in self.mods)

    def copy(self):
        return Item(self.base_id, self.cls, self.ilvl, self.rarity, [Mod(**vars(m)) for m in self.mods], self.corrupted,
                    self.quality, self.quality_tag, self.destroyed, self.sockets,
                    dict(self.props) if self.props else None)


class Engine:
    def __init__(self, coe: CoeData | None = None, allow_legacy=False):
        self.coe = coe or CoeData()
        self.allow_legacy = allow_legacy     # accept omens that only exist in legacy leagues (LEGACY_OMENS)
        r = self.coe.raw
        self.tag_label = {t["id"]: t.get("label") for t in r["tags"]["entries"]}
        self.tag_by_key = {t["key"]: t["id"] for t in r["tags"]["entries"]}
        self.mod_by_key = {m["key"]: m for m in self.coe.mods.values()}
        self.conversions = r["mods"].get("conversions", [])
        self._class_cache = {}
        self._rank_cache, self._text_cache, self._mod_cache = {}, {}, {}
        self.item_names = {it["key"]: self.coe.item_name(it) for it in self.coe.items.values()}

    # ------------------------------------------------------------ class pool
    def class_groups(self, cls):
        """{group_id: {'type','influence','families','tags','gtags','gvals','tiers':[(mod_id,minlvl,maxlvl,weight)] asc}}"""
        if cls in self._class_cache:
            return self._class_cache[cls]
        weights = self.coe.raw["classmods"].get(str(cls), {})
        groups = {}
        for mid_s, w in weights.items():
            m = self.coe.mods.get(int(mid_s))
            if not m:
                continue
            g = self.coe.groups[m["group"]]
            d = groups.setdefault(g["id"], {"type": g["type"], "influence": g["influence"], "families": frozenset(g["families"]),
                                            "tags": frozenset(g["tags"]), "gtags": g.get("gtags") or [], "gvals": g.get("gvals") or [],
                                            "tiers": []})
            d["tiers"].append((m["id"], m["minlvl"], m.get("maxlvl", 100) or 100, int(w)))
        for d in groups.values():
            d["tiers"].sort(key=lambda t: (t[1], t[0]))
        self._class_cache[cls] = groups
        return groups

    def tier_rank(self, cls, mod_id):
        """1 = best tier of that mod group for this item class (all item levels)."""
        key = (cls, mod_id)
        if key not in self._rank_cache:
            g = self.coe.mods[mod_id]["group"]
            ids = [t[0] for t in self.class_groups(cls).get(g, {}).get("tiers", [])]
            self._rank_cache[key] = len(ids) - ids.index(mod_id) if mod_id in ids else None
        return self._rank_cache[key]

    def text_lower(self, mod_id):
        if mod_id not in self._text_cache:
            self._text_cache[mod_id] = self.coe.mod_text(self.coe.mods[mod_id]).lower()
        return self._text_cache[mod_id]

    def make_mod(self, mod_id, **kw):
        tpl = self._text_cache.get(("tpl", mod_id))
        if tpl is None:
            m = self.coe.mods[mod_id]
            g = self.coe.groups[m["group"]]
            tpl = dict(group=g["id"], mod_id=mod_id, type=g["type"], influence=g["influence"],
                       families=frozenset(g["families"]), tags=frozenset(g["tags"]), minlvl=m["minlvl"])
            self._text_cache[("tpl", mod_id)] = tpl
        return Mod(**tpl, **kw)

    def new_item(self, base, ilvl=82, mods=(), rarity=None):
        it = self._text_cache.get(("base", base))
        if it is None:
            it = self._text_cache[("base", base)] = self.coe.get_item(base)
        item = Item(base_id=it["id"], cls=it["class"], ilvl=ilvl)
        for spec in mods:
            mid = spec if isinstance(spec, int) else self.mod_by_key[spec]["id"]
            item.mods.append(self.make_mod(mid))
        item.rarity = rarity if rarity is not None else (NORMAL if not mods else (MAGIC if len(mods) <= 2 and
                                                         item.count(PREFIX) <= 1 and item.count(SUFFIX) <= 1 else RARE))
        return item

    # ------------------------------------------------------------ pool filter (getFilteredModPool)
    def pool(self, item, types=(PREFIX, SUFFIX), influences=(BASE_INF,), min_level=0, homogenize=False,
             match_tags=(), bypass_limits=False, excluded_keys=(), positives=None):
        """positives: {tag_id: multiplier} - CoE getModulationForTags: a group's weight is multiplied by the sum of
        the multipliers of its tags (Catalysing Exaltation)."""
        item_fams = set()
        for m in item.mods:
            item_fams |= m.families
        allowed = None
        if homogenize:
            allowed = set()
            for m in item.mods:
                allowed |= {t for t in m.tags if self.tag_label.get(t) is not None}
            allowed = allowed or None          # CoE: no labelled tags on the item -> no restriction
        static = self._static_pool(item.base_id, item.cls, item.ilvl, tuple(types), tuple(influences), min_level,
                                   tuple(match_tags), tuple(excluded_keys))
        open_ok = {t: bypass_limits or item.rarity == NORMAL or item.open(t) > 0 for t in (PREFIX, SUFFIX)}
        out = []
        for gtype, fams, tags, entries in static:
            if not open_ok.get(gtype, True) or (fams & item_fams):
                continue
            if allowed is not None and not (tags & allowed):
                continue
            if positives:
                mult = sum(v for t, v in positives.items() if t in tags)
                if mult > 0:
                    entries = [(mid, w * mult, gid) for mid, w, gid in entries]
            out.extend(entries)
        return out

    def _static_pool(self, base_id, cls, ilvl, types, influences, min_level, match_tags, excluded_keys):
        """Item-state-independent part of the pool filter, cached: [(type, families, tags, [(mid, w, gid)...])]."""
        key = (base_id, ilvl, types, influences, min_level, match_tags, excluded_keys)
        if key in self._mod_cache:
            return self._mod_cache[key]
        groups = self.class_groups(cls)
        base_tags = set(self.coe.items[base_id].get("tags") or [])
        res = []
        for gid, g in groups.items():
            if g["type"] not in types or g["influence"] not in influences:
                continue
            if any(t not in g["tags"] for t in match_tags):
                continue
            gen = 1.0
            for tg, val in zip(g["gtags"], g["gvals"]):
                if tg in base_tags:
                    gen = val / 100
                    break
            if gen == 0:
                continue
            ignore_ilvl = g["influence"] in IGNORE_ILVL_INF
            tiers = g["tiers"]
            highest = -1
            if not ignore_ilvl and min_level > 0:
                for i, (_, lo, hi, _) in enumerate(tiers):
                    if lo <= ilvl <= hi:
                        highest = i
            entries = []
            for i, (mid, lo, hi, w) in enumerate(tiers):
                if excluded_keys and self.coe.mods[mid]["key"] in excluded_keys:
                    continue
                if not ignore_ilvl and (lo > ilvl or hi < ilvl or (lo < min_level and i < highest)):
                    continue
                w = round(w * gen)
                if w > 0:
                    entries.append((mid, w, gid))
            if entries:
                res.append((g["type"], g["families"], g["tags"], entries))
        self._mod_cache[key] = res
        return res

    @staticmethod
    def _pick(rng, pool):
        total = sum(w for _, w, _ in pool)
        if total <= 0:
            return None
        x = rng.random() * total
        for mid, w, gid in pool:
            x -= w
            if x < 0:
                return mid, gid
        return pool[-1][0], pool[-1][2]

    def roll(self, item, rng, n=1, fractured=False, **kw):
        added = 0
        for _ in range(n):
            pick = self._pick(rng, self.pool(item, **kw))
            if pick is None:
                break
            item.mods.append(self.make_mod(pick[0], fractured=fractured))
            added += 1
        if added == 0:
            raise CraftError("could not generate a modifier (empty pool)")
        return added

    # ------------------------------------------------------------ distributions (exact, single step)
    def add_distribution(self, item, **kw):
        """Exact probability of each (group, mod) for ONE random added mod with the given pool params."""
        pool = self.pool(item, **kw)
        total = sum(w for _, w, _ in pool)
        return [(mid, gid, w / total) for mid, w, gid in pool] if total else []

    # ------------------------------------------------------------ omen helpers
    def omens(self, lst, op=None):
        """Friendly omen names -> CoE keys. Raises CraftError for an unknown omen, an omen the operation does not
        read (op), an omen whose effect is not simulated, a legacy-only omen (unless allow_legacy), or mutually
        exclusive omens - never ignores one silently."""
        known = set(OMEN_ALIASES.values())
        out = set()
        for o in lst or ():
            k = OMEN_ALIASES.get(o.lower().replace("omen of ", "").replace("the ", "").strip(), o)
            if k in NOT_SIMULATED_OMENS:
                raise CraftError(f"{o}: not simulated ({NOT_SIMULATED_OMENS[k]})")
            if k not in known:
                raise CraftError(f"unknown omen {o!r}; known: {', '.join(sorted(OMEN_ALIASES))}")
            if k in REMOVED_OMENS:
                raise CraftError(f"{o}: {REMOVED_OMENS[k]} does not exist in 1.0 (not in the official trade item data)")
            if k in LEGACY_OMENS and not self.allow_legacy:
                raise CraftError(f"{o}: not obtainable in 1.0 - {LEGACY_OMENS[k]}; use Engine(allow_legacy=True) "
                                 "only for Standard/legacy leagues")
            if op is not None and k not in OMENS_FOR.get(op, ()):
                raise CraftError(f"{o} has no effect on {op}")
            out.add(k)
        for grp in OMEN_INCOMPAT:
            if len(out & grp) > 1:
                raise CraftError(f"incompatible omens: {sorted(out & grp)}")
        return out

    def slot(self, item):
        """weapon | armour | belt | jewellery (amulet/ring) | jewel | other - for item-type restrictions."""
        c = self.coe.classes[item.cls]
        grp, name = c["group"], str(self.coe.t(c["label"])).lower()
        if grp == JEWEL_GROUP:
            return "jewel"
        if "amulet" in name or "ring" in name:
            return "jewellery"
        if "belt" in name:
            return "belt"
        if grp in (1, 2, 3, 4, 6):
            return "armour"
        return "weapon" if grp in EQUIPMENT_GROUPS else "other"

    @staticmethod
    def _check(item):
        if item.destroyed:
            raise CraftError("the item was destroyed")
        if item.corrupted:
            raise CraftError("corrupted items cannot be modified (only Vaal/Temple currencies apply)")

    @staticmethod
    def _tier(tier, op):
        if not tier:
            return 0
        g, p = MIN_LEVEL[op]
        return {"greater": g, "perfect": p}[tier]

    def _removable(self, item, types=None, desecrated_only=False):
        res = []
        for i, m in enumerate(item.mods):
            if m.fractured or m.marked or m.type not in (PREFIX, SUFFIX):
                continue
            if desecrated_only and not (m.veiled or m.desecrated):
                continue
            if types and m.type not in types:
                continue
            res.append(i)
        return res

    def _annul(self, item, rng, types=None, n=1, desecrated_only=False):
        idx = self._removable(item, types, desecrated_only)
        if not idx:
            raise CraftError("no eligible modifier to remove")
        for _ in range(n):
            if not idx:
                break
            k = rng.randrange(len(idx))
            item.mods.pop(idx[k])
            idx = [j - (1 if j > idx[k] else 0) for j in idx if j != idx[k]]

    # ------------------------------------------------------------ currencies
    def transmute(self, item, rng, tier=""):
        self._check(item)
        if item.rarity != NORMAL:
            raise CraftError("transmute needs a normal item")
        item.rarity = MAGIC
        self.roll(item, rng, min_level=self._tier(tier, "transmute"))

    def augment(self, item, rng, tier=""):
        self._check(item)
        if item.rarity != MAGIC or item.open(PREFIX) + item.open(SUFFIX) == 0:
            raise CraftError("augment needs a magic item with an open affix")
        self.roll(item, rng, min_level=self._tier(tier, "augment"))

    def regal(self, item, rng, tier="", omens=()):
        self._check(item)
        if item.rarity != MAGIC:
            raise CraftError("regal needs a magic item")
        o = self.omens(omens, "regal")
        item.rarity = RARE
        types = (PREFIX,) if "OmenOnRegalPrefix" in o else (SUFFIX,) if "OmenOnRegalSuffix" in o else (PREFIX, SUFFIX)
        self.roll(item, rng, types=types, min_level=self._tier(tier, "regal"), homogenize="OmenOnRegalAddExistingModType" in o)

    def alchemy(self, item, rng, omens=()):
        self._check(item)
        if item.rarity != NORMAL:              # in-game: normal items only (CoE's UI enforces the same)
            raise CraftError("alchemy needs a normal item")
        o = self.omens(omens, "alchemy")
        item.rarity = RARE
        side = PREFIX if "OmenOnAlchemyMaximumPrefixes" in o else SUFFIX if "OmenOnAlchemyMaximumSuffixes" in o else None
        if side:
            n = MAX_AFFIXES[RARE][side]
            self.roll(item, rng, n=n, types=(side,))
            self.roll(item, rng, n=4 - n, types=(SUFFIX if side == PREFIX else PREFIX,))
        else:
            item.mods = [m for m in item.mods if m.fractured]
            self.roll(item, rng, n=4 - len(item.mods))

    @staticmethod
    def catalysing_multiplier(quality):
        """CoE exaltedParams: weight multiplier for mods with the catalyst tag."""
        if quality <= MAX_DEFAULT_QUALITY:
            return 1 + 0.2 * quality
        return 1 + 0.2 * MAX_DEFAULT_QUALITY + 0.12 * (quality - MAX_DEFAULT_QUALITY)

    def exalt(self, item, rng, tier="", omens=()):
        self._check(item)
        if item.rarity != RARE:
            raise CraftError("exalt needs a rare item")
        o = self.omens(omens, "exalt")
        types = (PREFIX,) if "OmenOnExaltAddPrefixes" in o else (SUFFIX,) if "OmenOnExaltAddSuffixes" in o else (PREFIX, SUFFIX)
        n = 2 if "OmenOnExaltAddTwoMods" in o else 1
        if n == 2 and sum(item.open(t) for t in types) < 2:
            # references/crafting-methods-1.0.md section 2: "adds 2 mods; needs 2 open slots" - checked in game by the
            # user 2026-12-20. Before that date the simulator silently added one mod here.
            raise CraftError("Greater Exaltation needs 2 open slots" + (" on that side" if len(types) == 1 else "")
                             + f" (open: {sum(item.open(t) for t in types)})")
        positives = None
        if "OmenOnExaltConsumeQuality" in o:
            if not item.quality or not item.quality_tag:
                raise CraftError("Catalysing Exaltation needs catalyst quality on the item")
            positives = {self.tag_by_key[item.quality_tag]: self.catalysing_multiplier(item.quality)}
        self.roll(item, rng, n=n, types=types, min_level=self._tier(tier, "exalt"),
                  homogenize="OmenOnExaltAddExistingModType" in o, positives=positives)
        if positives:
            item.quality, item.quality_tag = 0, None

    def chaos(self, item, rng, tier="", omens=()):
        self._check(item)
        if item.rarity != RARE:
            raise CraftError("chaos needs a rare item")
        o = self.omens(omens, "chaos")
        side = PREFIX if "OmenOnChaosPrefix" in o else SUFFIX if "OmenOnChaosSuffix" in o else None
        if "OmenOnChaosLowestLevelMod" in o:
            # CoE: unrevealed and marked mods have no level, so Whittling never picks them
            cand = [i for i, m in enumerate(item.mods) if not m.fractured and not m.veiled and not m.marked
                    and m.type in (PREFIX, SUFFIX) and (side is None or m.type == side)]
            if cand:
                lo = min(item.mods[i].minlvl for i in cand)
                ties = [i for i in cand if item.mods[i].minlvl == lo]
                item.mods.pop(ties[rng.randrange(len(ties))])
        else:
            self._annul(item, rng, types=(side,) if side else None)
        self.roll(item, rng, min_level=self._tier(tier, "chaos"))

    def annul(self, item, rng, omens=()):
        self._check(item)
        if item.rarity not in (MAGIC, RARE):
            raise CraftError("annul needs a magic/rare item")
        o = self.omens(omens, "annul")
        types = (PREFIX,) if "OmenOnAnnulRemovePrefixes" in o else (SUFFIX,) if "OmenOnAnnulRemoveSuffixes" in o else None
        self._annul(item, rng, types=types, n=2 if "OmenOnAnnulRemoveTwoMods" in o else 1,
                    desecrated_only="OmenOnAnnulRemoveAbyssMod" in o)

    def fracture(self, item, rng, min_mods=4):
        self._check(item)
        if item.rarity != RARE or item.fractured:
            raise CraftError("fracture needs a rare item without a fractured mod")
        cand = [i for i, m in enumerate(item.mods) if not m.veiled and not m.marked and not m.desecrated
                and m.type in (PREFIX, SUFFIX)]
        if len(cand) < min_mods:
            raise CraftError(f"fracture needs >= {min_mods} fracturable mods (1.0 rule)")
        item.mods[cand[rng.randrange(len(cand))]].fractured = True

    # ------------------------------------------------------------ essences
    def essence_ids(self, name):
        E = self.coe.raw["essences"]
        for e in E["entries"]:
            it = self.coe.items.get(e["item"])
            if it and self.coe.item_name(it).lower() == name.lower():
                return e
        raise KeyError(f"unknown essence {name!r}")

    def _essence_outcomes(self, cls):
        """{essence id: [mod ids]} that the essence can add on this CoE class (cached)."""
        key = ("essence_outcomes", cls)
        if key not in self._text_cache:
            out = {}
            for em in self.coe.essence_mods(cls):
                out.setdefault(em["essence_id"], []).append(em["mod_id"])
            self._text_cache[key] = out
        return self._text_cache[key]

    def essence(self, item, rng, name, omens=()):
        self._check(item)
        # 1.0: essence mods are crafted mods and an item holds one crafted mod; the game refuses a second essence
        # ("This item already has a crafted mod", user-confirmed 2026-12-18: Perfect Battle after Greater Abrasion)
        if any((m.essence or m.crafted) and not m.fractured for m in item.mods):
            raise CraftError("item already has a crafted mod (one essence/crafted mod per item)")
        o = self.omens(omens, "essence")
        E = self.coe.raw["essences"]
        e = self.essence_ids(name)
        if o and e["type"] not in (3, 4, 5):
            raise CraftError("Crystallisation omens only affect Perfect/Corrupted essences and Alloys")
        # byessences lists candidates per GAME class (e.g. every Body Armour); keep only the outcomes that apply to
        # this CoE class (same rule as CoeData.essence_mods / CoE canAddModifier), otherwise Essence of Enhancement
        # on a DEX/INT body rolls %Armour / %Evasion / %ES instead of %Evasion and Energy Shield
        mids = self._essence_outcomes(item.cls).get(e["id"], [])
        if not mids:
            raise CraftError(f"{name} has no outcome on this item class")
        replacing = e["type"] in (3, 4, 5)          # Perfect, Corrupted, Alloy
        if replacing and item.rarity != RARE:
            raise CraftError(f"{name} needs a rare item")
        if not replacing and item.rarity != MAGIC:
            raise CraftError(f"{name} needs a magic item")
        tmp_fams = set().union(*[m.families for m in item.mods]) if item.mods else set()
        cands = [m for m in mids if m in self.coe.mods and
                 not (frozenset(self.coe.groups[self.coe.mods[m]["group"]]["families"]) & tmp_fams)]
        if not cands:
            raise CraftError("similar modifier already present")
        if not replacing:
            item.rarity = RARE
        c = cands[rng.randrange(len(cands))]
        side = self.coe.groups[self.coe.mods[c]["group"]]["type"]
        if replacing:
            types = [PREFIX] if "OmenOnPerfectEssencePrefix" in o else [SUFFIX] if "OmenOnPerfectEssenceSuffix" in o else []
            if not types and item.open(side) == 0:
                types = [side]
            self._annul(item, rng, types=types or None)
        if item.open(side) == 0 and len(cands) > 1:
            alt = [m for m in cands if item.open(self.coe.groups[self.coe.mods[m]["group"]]["type"]) > 0]
            if alt:
                c = alt[rng.randrange(len(alt))]
                side = self.coe.groups[self.coe.mods[c]["group"]]["type"]
        if item.open(side) == 0:
            raise CraftError("no open slot for the essence modifier")
        item.mods.append(self.make_mod(c, essence=True, fractured=self.coe.mods[c]["key"] == "EssenceBreach"))

    # ------------------------------------------------------------ desecration
    def desecrate(self, item, rng, bone="preserved", omens=()):
        """bone: gnawed (ilvl <= 64) | preserved | ancient (min mod level 40) | altered (Altered Collarbone:
        amulet/ring/belt, reveal options may include Breach mods)."""
        self._check(item)
        if bone not in BONES:
            raise CraftError(f"unknown bone {bone!r}; use one of {BONES}")
        if item.rarity != RARE:
            raise CraftError("desecrate needs a rare item")
        o = self.omens(omens, "desecrate")
        if bone == "altered" and self.slot(item) not in ("jewellery", "belt"):
            raise CraftError("Altered Collarbone works on amulets, rings and belts")
        if bone == "gnawed" and item.ilvl > 64:
            raise CraftError("gnawed bones work on items up to ilvl 64")
        if self.slot(item) == "jewel" and bone != "preserved":
            raise CraftError("jewels only have a Preserved Cranium (no Gnawed/Ancient Cranium in the game)")
        if "OmenOnAbyssVeilAllAndCorrupt" in o:
            # Omen of Putrefaction [poe2_desecrate]: remove all non-fractured explicits, fill every affix slot with an
            # unrevealed desecrated mod (side 50/50 while both are open), corrupt. Other omens are not consumed.
            item.mods = [m for m in item.mods if m.fractured or m.type not in (PREFIX, SUFFIX)]
            while item.open(PREFIX) + item.open(SUFFIX) > 0:
                if item.open(PREFIX) > 0 and item.open(SUFFIX) > 0:
                    side = rng.choice((PREFIX, SUFFIX))
                else:
                    side = PREFIX if item.open(PREFIX) > 0 else SUFFIX
                item.mods.append(Mod(group=None, mod_id=None, type=side, veiled=True, influence=DESECRATED_INF,
                                     params={"level": 0, "reroll": False, "tag": None, "breach": bone == "altered"}))
            item.corrupted = True
            return
        if any(m.veiled or m.desecrated for m in item.mods):
            raise CraftError("item already has a desecrated modifier")
        min_level = 40 if bone == "ancient" else 0
        if "OmenOnAbyssAddPrefixes" in o and item.open(PREFIX) == 0:
            self._annul(item, rng, types=[PREFIX])
        if "OmenOnAbyssAddSuffixes" in o and item.open(SUFFIX) == 0:
            self._annul(item, rng, types=[SUFFIX])
        if item.open(PREFIX) + item.open(SUFFIX) == 0:
            self._annul(item, rng)
        if item.open(PREFIX) > 0 and item.open(SUFFIX) > 0:
            side = PREFIX if "OmenOnAbyssAddPrefixes" in o else SUFFIX if "OmenOnAbyssAddSuffixes" in o else rng.choice((PREFIX, SUFFIX))
        else:
            side = PREFIX if item.open(PREFIX) > 0 else SUFFIX
        params = {"level": min_level, "reroll": "OmenOnAbyssRerollOptions" in o,
                  "tag": next((LORD_TAG[k] for k in LORD_TAG if k in o), None), "breach": bone == "altered"}
        item.mods.append(Mod(group=None, mod_id=None, type=side, veiled=True, influence=DESECRATED_INF, params=params))

    def reveal_picks(self, item, rng, veiled):
        params = veiled.params or {}
        side, lvl = veiled.type, params.get("level", 0)

        def one_set():
            x, acc, n_des = rng.random(), 0.0, 1
            for i, p in enumerate(DESECRATION_SPAWN_RATE):
                if acc <= x <= acc + p:
                    n_des = i + 1
                    break
                acc += p
            picks = []
            others = [m for m in item.mods if m is not veiled]
            probe = Item(item.base_id, item.cls, item.ilvl, item.rarity, others)
            des = self.pool(probe, types=(side,), influences=(DESECRATED_INF,), min_level=lvl, bypass_limits=True)
            if params.get("tag"):
                tid = self.tag_by_key.get(params["tag"])
                lord = [p for p in des if tid in self.class_groups(item.cls)[p[2]]["tags"]]
                pk = self._pick(rng, lord)
                if pk:
                    picks.append(pk)
                    des = [p for p in des if p[2] != pk[1]]
            while des and len(picks) < n_des:
                pk = self._pick(rng, des)
                picks.append(pk)
                des = [p for p in des if p[2] != pk[1]]
            if len(picks) < 3:
                infl = (BASE_INF, OTHERWORLDLY_INF) if params.get("breach") else (BASE_INF,)
                base = self.pool(probe, types=(side,), influences=infl, min_level=lvl, bypass_limits=True)
                base = [p for p in base if p[2] not in {g for _, g in picks}]
                while base and len(picks) < 3:
                    pk = self._pick(rng, base)
                    picks.append(pk)
                    base = [p for p in base if p[2] != pk[1]]
            return picks

        # ONE set of options. Abyssal Echoes does not merge a second set into it: the reroll replaces the set,
        # see reveal(). Call this again for the rerolled set.
        return [p[0] for p in one_set()]

    def reveal(self, item, rng, choose, reroll=None):
        """choose(list_of_mod_ids) -> mod_id. Use make_chooser(target) for 'pick what helps the target'.
        Abyssal Echoes (params["reroll"]): reroll(first_picks) -> bool decides whether to use the one reroll; the
        new set replaces the first and choose() picks from it. Without `reroll` the omen is wasted (it is consumed
        by the reveal anyway). Returns the set the mod was picked from."""
        idx = next((i for i, m in enumerate(item.mods) if m.veiled), None)
        if idx is None:
            raise CraftError("no unrevealed modifier")
        veiled = item.mods[idx]
        picks = self.reveal_picks(item, rng, veiled)
        if not picks:
            raise CraftError("no reveal options")
        if reroll is not None and (veiled.params or {}).get("reroll") and reroll(picks):
            picks = self.reveal_picks(item, rng, veiled)
            if not picks:
                raise CraftError("no reveal options after the reroll")
        mid = choose(picks)
        item.mods[idx] = self.make_mod(mid, desecrated=True)
        return picks

    # ------------------------------------------------------------ Conquerors: forgemarks / bloodvials
    def forgemark(self, item, rng, mod_index, tier=""):
        """Replace the chosen mod with a Forgemark. tier: '' | 'greater' (min lvl 35) | 'perfect' (50) |
        'upgrade' (Sanguar Resin/Thread/Oil: item ilvl <= 35, on Reforge the mod becomes its next tier)."""
        self._check(item)
        m = item.mods[mod_index]
        if m.marked or m.veiled or m.type not in (PREFIX, SUFFIX):
            raise CraftError("cannot mark that modifier")
        if tier == "upgrade":                  # CoE canUpgradeForgeMark: only the item level limit
            if item.ilvl > 35:
                raise CraftError("Sanguar Resin/Thread/Oil need item level <= 35")
            if m.fractured or m.mod_id is None:
                raise CraftError("cannot upgrade that modifier")
            item.mods[mod_index] = Mod(group=None, mod_id=None, type=m.type,
                                       marked={"level": None, "blood": None, "upgrade": m.mod_id})
            return
        if item.fractured:
            raise CraftError("fractured items cannot be forgemarked")
        if tier == "" and item.ilvl > 64:
            raise CraftError("regular forgemarks (Crimson Iron / Scarlet Hide / Vermilion Gold) need item level <= 64")
        level = {"": None, "greater": 35, "perfect": 50}[tier]
        item.mods[mod_index] = Mod(group=None, mod_id=None, type=m.type, marked={"level": level, "blood": None})

    def bloodvial(self, item, rng, mod_index, vial):
        """vial: komaki | eldra | rithva | sevira. Only suffixes; one bloodmark per item."""
        self._check(item)
        if item.fractured:
            raise CraftError("fractured items cannot be bloodmarked")
        m = item.mods[mod_index]
        if m.type != SUFFIX or m.marked:
            raise CraftError("bloodvials replace a suffix")
        if item.ilvl < 65:
            raise CraftError("bloodvials need item level >= 65")
        if any(x.marked and x.marked.get("blood") for x in item.mods) or any(x.influence == BLOODMARK_INF for x in item.mods):
            raise CraftError("only one bloodmark per item")
        item.mods[mod_index] = Mod(group=None, mod_id=None, type=SUFFIX, marked={"level": None, "blood": vial})

    def reforge(self, item, rng):
        self._check(item)
        marks = [m for m in item.mods if m.marked]
        if not marks:
            raise CraftError("no marked modifiers to reforge")
        item.mods = [m for m in item.mods if not m.marked]
        excl = {k for k, v in self._bloodvial_exclusive().items()}
        for mk in marks:
            p = mk.marked
            if p.get("upgrade"):               # next tier of the same group (top tier stays), fractured like any reforge
                mid = p["upgrade"]
                ids = [t[0] for t in self.class_groups(item.cls).get(self.coe.mods[mid]["group"], {}).get("tiers", [])]
                new = ids[ids.index(mid) + 1] if mid in ids and ids.index(mid) < len(ids) - 1 else mid
                item.mods.append(self.make_mod(new, fractured=True))
            elif p.get("blood"):
                own = {k for k, v in self._bloodvial_exclusive().items() if v == p["blood"]}
                self.roll(item, rng, types=(mk.type,), influences=(BLOODMARK_INF,), fractured=True,
                          excluded_keys=tuple(excl - own))
            else:
                self.roll(item, rng, types=(mk.type,), min_level=p.get("level") or 0, fractured=True)

    @staticmethod
    def _bloodvial_exclusive():
        # gameConstants.bloodvialExclusiveModifiers (CoE): amulet-only mods tied to a specific vial
        return {"ConquerorsAmuletBlindOnWarcry1": "rithva", "ConquerorsAmuletWarcrySkillLevels1": "rithva",
                "ConquerorsAmuletOpeningStrikeLeech1": "sevira", "ConquerorsAmuletGainDarknessChaosSkills1": "sevira"}

    # ------------------------------------------------------------ fluxes
    def flux(self, item, rng, element):
        """element: fire | cold | lightning | chaos. Converts one random resistance mod (same tier) via conversions."""
        self._check(item)
        frm, to = {"lightning": ([1, 0], 2), "cold": ([2, 0], 1), "fire": ([1, 2], 0), "chaos": ([1, 0, 2], 3)}[element]
        ids = [m.mod_id for m in item.mods]
        conv = []
        for row in self.conversions:
            if len(row) > to and row[to]:
                for f in frm:
                    if len(row) > f and row[f] in ids:
                        conv.append((row[f], row[to]))
        fams = lambda mid: frozenset(self.coe.groups[self.coe.mods[mid]["group"]]["families"])
        ok = []
        for a, b in conv:
            others = set().union(*[m.families for m in item.mods if m.mod_id != a]) if len(item.mods) > 1 else set()
            if not (fams(b) & others):
                ok.append((a, b))
        if not ok:
            raise CraftError("no eligible modifier for flux")
        a, b = ok[rng.randrange(len(ok))]
        i = ids.index(a)
        item.mods[i] = self.make_mod(b, fractured=item.mods[i].fractured)

    # ------------------------------------------------------------ catalysts / quality
    def catalyst_tag(self, kind):
        """'flesh' / 'Flesh Catalyst' / "Esh's Catalyst" / 'Refined Xoph's Catalyst' -> tag key ('life', ...)."""
        k = kind.lower().replace("refined", "").replace("catalyst", "").replace("'s", "").strip()
        if k not in CATALYST_TAG:
            raise CraftError(f"unknown catalyst {kind!r}; known: {', '.join(sorted(CATALYST_TAG))}")
        return CATALYST_TAG[k]

    def catalyst(self, item, rng, kind):
        """One catalyst [quality(tag)]: rings/amulets. Amount by item level; another type resets the quality."""
        self._check(item)
        if self.slot(item) != "jewellery":
            raise CraftError("catalysts apply to rings and amulets")
        tag = self.catalyst_tag(kind)
        t = 30 * math.exp(-item.ilvl / 30) - 0.3
        amount = math.floor(max(1, min(t, 20)))
        if amount == 1 and rng.random() < 0.2:
            amount = 2
        if tag != item.quality_tag:
            item.quality, item.quality_tag = 0, tag
        item.quality = min(item.quality + amount, MAX_DEFAULT_QUALITY)
        return amount

    def vaal_infuser(self, item, rng, amount=10):
        """Vaal Infuser: quality up to +10 above the maximum; chance to corrupt = 5% per point the item was already
        above the maximum. [?] CoE adds no quality here (raiseQuality(null, 10)); the game text says 'up to 10%' -
        `amount` is an assumption, check before relying on it."""
        self._check(item)
        over = max(item.quality - MAX_DEFAULT_QUALITY, 0)
        item.quality = min(item.quality + amount, MAX_DEFAULT_QUALITY + 10)
        if rng.random() * 100 < 5 * over:
            item.corrupted = True

    # ------------------------------------------------------------ Vaal / Temple
    def _corrupted_mod(self, item, rng):
        """corrupted_add_modifier: roll one corruption (enchant) modifier of the item class."""
        item.mods = [m for m in item.mods if m.type != CORRUPTED_TYPE]
        self.roll(item, rng, types=(CORRUPTED_TYPE,), bypass_limits=True)

    def vaal(self, item, rng, omens=()):
        """Vaal Orb [poe2_vaal]: equal chance of each outcome (CoE; GGG weights unpublished). Returns the outcome."""
        self._check(item)
        o = self.omens(omens, "vaal")
        grp = self.coe.classes[item.cls]["group"]
        if grp == JEWEL_GROUP:
            outs = list(VAAL_OUTCOMES["jewel"])
        elif grp in EQUIPMENT_GROUPS:
            outs = list(VAAL_OUTCOMES["equipment"])
        else:
            raise CraftError("Vaal outcomes are simulated for equipment and jewels only")
        if "OmenOnVaalRemoveDoNothingOutcome" in o:
            outs = [x for x in outs if x != "no_change"]
        out = outs[rng.randrange(len(outs))]
        if out == "reroll_up_to_three":       # annul 1-3 random mods, then add as many random mods
            before = len(item.mods)
            for _ in range(rng.randint(1, 3)):
                if not self._removable(item):
                    break
                self._annul(item, rng)
            n = before - len(item.mods)
            if n:
                try:
                    self.roll(item, rng, n=n)
                except CraftError:
                    pass
        elif out == "add_corrupted_modifier":
            self._corrupted_mod(item, rng)
        elif out == "add_socket":
            item.sockets += 1
        item.corrupted = True                 # wild_divine / no_change: tiers unchanged
        return out

    def architect(self, item, rng):
        """Architect's Orb: 50% destroy the item, 50% add a corruption modifier and corrupt. Returns the outcome."""
        if item.destroyed:
            raise CraftError("the item was destroyed")
        if self.coe.classes[item.cls]["group"] not in EQUIPMENT_GROUPS | {JEWEL_GROUP}:
            raise CraftError("Architect's Orb works on equipment and jewels")
        if rng.randrange(2) == 1:
            item.destroyed, item.mods = True, []
            return "destroyed"
        self._corrupted_mod(item, rng)
        item.corrupted = True
        return "add_corrupted_modifier"

    def sacrifice(self, item, rng, orb):
        """Orb of Sacrifice (yaomac weapon/quiver, kopec armour, kamasa jewellery, yugul jewel) on a corrupted rare:
        upgrade a random upgradable corruption mod, then remove a random non-fractured explicit."""
        orb = orb.lower().replace("'s", "").replace("orb of sacrifice", "").strip()
        if orb not in SACRIFICE_SLOTS:
            raise CraftError(f"unknown Orb of Sacrifice {orb!r}; use one of {sorted(SACRIFICE_SLOTS)}")
        if item.destroyed or not item.corrupted or item.rarity != RARE:
            raise CraftError("Orbs of Sacrifice need a corrupted rare item")
        if self.slot(item) not in SACRIFICE_SLOTS[orb]:
            raise CraftError(f"{orb.capitalize()}'s Orb of Sacrifice does not fit this item type")
        ups = self.coe.raw["mods"].get("corruption_upgrades", {})
        cand = [(i, ups[str(m.mod_id)]) for i, m in enumerate(item.mods) if m.mod_id is not None and str(m.mod_id) in ups]
        if not cand:
            raise CraftError("no upgradable corruption modifier")
        i, up = cand[rng.randrange(len(cand))]
        item.mods[i] = self.make_mod(int(up))
        rem = [j for j, m in enumerate(item.mods) if m.type in (PREFIX, SUFFIX) and not m.fractured]
        if not rem:
            raise CraftError("no explicit modifier to remove")
        item.mods.pop(rem[rng.randrange(len(rem))])

    # ------------------------------------------------------------ Distilled / Liquid Emotions (jewels)
    def emotion_names(self):
        return {self.coe.item_name(self.coe.items[int(k)]): int(k) for k in self.coe.raw["emotions"]["items"]
                if int(k) in self.coe.items}

    def emotion(self, item, rng, name):
        """[poe2_emotions] rare jewel: one crafted mod max; removes a random mod (same side if that side is full),
        then adds a random mod from the emotion's list for this jewel type."""
        self._check(item)
        if item.rarity != RARE:
            raise CraftError("emotions need a rare jewel")
        names = {k.lower(): v for k, v in self.emotion_names().items()}
        if name.lower() not in names:
            raise CraftError(f"unknown emotion {name!r}")
        mids = self.coe.raw["emotions"]["items"][str(names[name.lower()])].get(str(item.cls)) or []
        if not mids:
            raise CraftError(f"{name} has no outcome on this item type")
        if any(m.crafted for m in item.mods):
            raise CraftError("item already has a crafted modifier")
        fams = set().union(*[m.families for m in item.mods]) if item.mods else set()
        cands = [m for m in mids if m in self.coe.mods and
                 not (frozenset(self.coe.groups[self.coe.mods[m]["group"]]["families"]) & fams)]
        if not cands:
            raise CraftError("similar modifier already present")
        c = cands[rng.randrange(len(cands))]
        side = self.coe.groups[self.coe.mods[c]["group"]]["type"]
        self._annul(item, rng, types=[side] if side in (PREFIX, SUFFIX) and item.open(side) == 0 else None)
        if side in (PREFIX, SUFFIX) and item.open(side) == 0:
            raise CraftError("no open slot for the emotion modifier")
        item.mods.append(self.make_mod(c, crafted=True, fractured=self.coe.mods[c]["key"] in FRACTURED_SPAWN_KEYS))

    # ------------------------------------------------------------ display
    def describe(self, item):
        rar = {NORMAL: "Normal", MAGIC: "Magic", RARE: "Rare"}[item.rarity]
        state = "".join(s for s, on in ((", corrupted", item.corrupted), (", DESTROYED", item.destroyed),
                                        (f", quality {item.quality}%" + (f" {item.quality_tag}" if item.quality_tag else ""), item.quality)) if on)
        lines = [f"{self.coe.item_name(self.coe.items[item.base_id])} ({rar}, ilvl {item.ilvl}{state})"]
        for m in sorted(item.mods, key=lambda m: m.type):
            side = {PREFIX: "P", SUFFIX: "S", CORRUPTED_TYPE: "C", 1000: "C+"}.get(m.type, str(m.type))  # 1000 = upgraded by Sacrifice
            if m.veiled:
                lines.append(f"  [{side}] <unrevealed desecrated>")
            elif m.marked:
                mk = m.marked
                lines.append(f"  [{side}] <{'bloodmark ' + mk['blood'] if mk.get('blood') else 'upgrade mark' if mk.get('upgrade') else 'forgemark'}>")
            elif m.mod_id is None:
                lines.append(f"  [{side}] <unknown mod (not in CoE data)>{' fractured' if m.fractured else ''}")
            else:
                mm = self.coe.mods[m.mod_id]
                flags = "".join(f for f, on in ((" fractured", m.fractured), (" desecrated", m.desecrated), (" essence", m.essence),
                                                (" crafted", m.crafted)) if on)
                ranges = "; ".join(str(s["range"]) for s in mm["stats"])
                lines.append(f"  [{side}] T{self.tier_rank(item.cls, m.mod_id) or '-'} {self.coe.mod_text(mm)} {ranges}{flags}")
        return "\n".join(lines)
