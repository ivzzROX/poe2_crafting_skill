"""Craft of Exile 2 (beta) data loader and mod-pool parser for Path of Exile 2.

Data source: https://beta.craftofexile.com/json/poe2/<patch>/{data.json,prices.json,localization/english.json}
The patch folder is discovered from the CoE homepage. Files are cached in ../cache/<patch>/.

CLI:
  py -I coe_data.py fetch                       # download/refresh the current patch data
  py -I coe_data.py find "Destroyer Mitts"      # look up bases by name
  py -I coe_data.py pool "Destroyer Mitts" --ilvl 79 [--json out.json] [--pools base,desecrated,essence,bloodmark]

Schema notes (CoE 1.0.0.5.2):
  mods.entries[]      one entry = one tier: id, key, label(affix name idx), group(modgroup id), minlvl, maxlvl, stats[{label(stat text idx), range}]
  modgroups.entries[] id, type (1 prefix, 2 suffix, 5 corrupted implicit), families[] (exclusive groups), tags[] (mod tags), influence (pool)
  classmods[class][mod_id] = spawn weight for that item class
  items.entries[]     base items: id, key, label, class, drop, props, tags
  essences            entries / types / byessences[essence][class] = [mod ids] / classmods[class][mod] = essence id
Influence (pool) codes: 6 = base pool, 1000 = desecrated (Abyssal lords), 1011 = bloodmarked (Conquerors league),
  1005 = Kolr's (Marksman rune pool), 1006 = Katla's (Decay rune pool), 1007/1009/1010/1002-1004 other rune pools, 0/1 legacy.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from dataclasses import dataclass, field, asdict
from pathlib import Path

BASE_URL = "https://beta.craftofexile.com"
CACHE = Path(__file__).resolve().parent.parent / "cache"
UA = {"User-Agent": "Mozilla/5.0 (poe2-crafting skill)", "Referer": BASE_URL + "/"}

AFFIX_TYPES = {1: "prefix", 2: "suffix", 5: "corrupted", 3: "unique", 11: "essence"}
POOLS = {6: "base", 1000: "desecrated", 1011: "bloodmark", 1005: "rune:marksman", 1006: "rune:decay",
         1002: "rune:1002", 1003: "rune:1003", 1004: "rune:1004", 1007: "rune:1007", 1009: "rune:1009",
         1010: "rune:1010", 0: "legacy:shaper", 1: "legacy:elder"}
DEFAULT_POOLS = ("base", "desecrated", "bloodmark")


# ---------------------------------------------------------------- download / cache
def _get(url: str) -> str:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8")


def discover_patch() -> str:
    html = _get(BASE_URL + "/?game=poe2")
    m = re.search(r"json/poe2/([\d.]+)/data\.json", html)
    if not m:
        raise RuntimeError("Could not find the PoE2 data patch on the Craft of Exile homepage")
    return m.group(1)


def fetch(patch: str | None = None, force: bool = False) -> Path:
    patch = patch or discover_patch()
    d = CACHE / patch
    d.mkdir(parents=True, exist_ok=True)
    for rel in ("data.json", "prices.json", "localization/english.json"):
        out = d / rel.replace("/", "_")
        if force or not out.exists():
            out.write_text(_get(f"{BASE_URL}/json/poe2/{patch}/{rel}"), encoding="utf-8")
    (CACHE / "CURRENT").write_text(patch, encoding="utf-8")
    return d


def _unwrap(text: str) -> object:
    text = text.strip()
    m = re.match(r"^\s*\w+\s*=\s*", text)
    if m:
        text = text[m.end():]
    return json.loads(text.rstrip(";\n\r "))


# ---------------------------------------------------------------- model
@dataclass
class Tier:
    mod_id: int
    key: str
    affix_name: str | None
    tier: int            # 1 = best tier available on this base (counting all ilvls)
    minlvl: int
    weight: int
    stats: list          # [{"text": str, "range": [lo, hi]}]


@dataclass
class ModFamily:
    """All tiers of one modifier line (one modgroup) on a base."""
    group_id: int
    affix: str           # prefix / suffix / corrupted
    pool: str            # base / desecrated / bloodmark / rune:* / essence
    text: str            # stat template, e.g. '+#% to Fire Resistance'
    families: list       # exclusive family keys (only one mod per family on an item)
    tags: list           # mod tags (used by Homogenising omens, catalysts)
    tiers: list = field(default_factory=list)   # Tier, best first

    def available(self, ilvl: int, min_mod_level: int = 0) -> list:
        return [t for t in self.tiers if t.minlvl <= ilvl and t.minlvl >= min_mod_level and t.weight > 0]

    def weight(self, ilvl: int, min_mod_level: int = 0) -> int:
        return sum(t.weight for t in self.available(ilvl, min_mod_level))


class CoeData:
    def __init__(self, patch: str | None = None):
        if patch is None:
            cur = CACHE / "CURRENT"
            patch = cur.read_text(encoding="utf-8").strip() if cur.exists() else None
        d = fetch(patch)
        self.patch = d.name
        self.raw = _unwrap((d / "data.json").read_text(encoding="utf-8"))
        self.lang = _unwrap((d / "localization_english.json").read_text(encoding="utf-8"))
        self.prices = _unwrap((d / "prices.json").read_text(encoding="utf-8"))
        r = self.raw
        self.mods = {m["id"]: m for m in r["mods"]["entries"]}
        self.groups = {g["id"]: g for g in r["modgroups"]["entries"]}
        self.items = {i["id"]: i for i in r["items"]["entries"]}
        self.families = {f["id"]: f["key"] for f in r["families"]["entries"]}
        self.tags = {t["id"]: t["key"] for t in r["tags"]["entries"]}
        self.classes = {c["id"]: c for c in r["classes"]["entries"]}
        self.essence_by_mod = {}   # class -> {mod_id: essence_id}
        for cls, mp in r["essences"]["classmods"].items():
            self.essence_by_mod[int(cls)] = {int(k): v for k, v in mp.items()}
        self.essences = {e["id"]: e for e in r["essences"]["entries"]}

    # -------------------------------------------------- helpers
    def t(self, idx):
        return self.lang[idx] if isinstance(idx, int) and 0 <= idx < len(self.lang) else idx

    def item_name(self, item) -> str:
        return self.t(item["label"])

    def find_items(self, query: str) -> list:
        q = query.lower()
        return [i for i in self.items.values() if q in str(self.item_name(i)).lower() or q in i["key"].lower()]

    def get_item(self, ref) -> dict:
        if isinstance(ref, int) or str(ref).isdigit():
            return self.items[int(ref)]
        exact = [i for i in self.items.values() if str(self.item_name(i)).lower() == str(ref).lower() or i["key"] == ref]
        if exact:
            return exact[0]
        hits = self.find_items(str(ref))
        if len(hits) == 1:
            return hits[0]
        raise KeyError(f"{ref!r}: {len(hits)} matches: {[self.item_name(h) for h in hits[:10]]}")

    @staticmethod
    def _clean(text: str) -> str:
        # '+#% to [Resistances|Fire Resistance]' -> '+#% to Fire Resistance'
        return re.sub(r"\[([^\]|]+)\|([^\]]+)\]", r"\2", re.sub(r"\[([^\]|]+)\]", r"\1", text or ""))

    def mod_text(self, mod) -> str:
        return " / ".join(self._clean(self.t(s["label"])) for s in mod["stats"])

    # -------------------------------------------------- pool
    def pool(self, item_ref, ilvl: int = 100, pools=DEFAULT_POOLS, include_essences: bool = True) -> dict:
        item = self.get_item(item_ref)
        cls = item["class"]
        weights = self.raw["classmods"].get(str(cls), {})
        fams: dict[int, ModFamily] = {}
        for mid_s, w in weights.items():
            mod = self.mods.get(int(mid_s))
            if not mod:
                continue
            g = self.groups[mod["group"]]
            pool = POOLS.get(g["influence"], f"other:{g['influence']}")
            affix = AFFIX_TYPES.get(g["type"], f"type{g['type']}")
            if pool not in pools and not (affix == "corrupted" and "corrupted" in pools):
                continue
            fam = fams.get(g["id"])
            if fam is None:
                fam = fams[g["id"]] = ModFamily(
                    group_id=g["id"], affix=affix, pool=pool if affix != "corrupted" else "corrupted",
                    text=self.mod_text(mod),
                    families=[self.families.get(f, f) for f in g["families"]],
                    tags=[self.tags.get(x, x) for x in g["tags"]])
            fam.tiers.append(Tier(mod_id=mod["id"], key=mod["key"], affix_name=self.t(mod["label"]), tier=0,
                                  minlvl=mod["minlvl"], weight=int(w),
                                  stats=[{"text": self._clean(self.t(s["label"])), "range": s["range"]} for s in mod["stats"]]))
        for fam in fams.values():
            fam.tiers.sort(key=lambda x: x.minlvl, reverse=True)
            for i, tr in enumerate(fam.tiers, 1):
                tr.tier = i
        out = {"patch": self.patch, "item": {"id": item["id"], "name": self.item_name(item), "key": item["key"],
                                             "class": cls, "class_name": self.t(self.classes.get(cls, {}).get("label")),
                                             "drop_level": item["drop"], "props": item.get("props")},
               "ilvl": ilvl, "families": list(fams.values())}
        if include_essences:
            out["essence_mods"] = self.essence_mods(cls)
        return out

    def essence_mods(self, coe_cls: int) -> list:
        """Essence outcomes for a CoE class id. Mirrors CoE JS: byessences[essence][game_class] lists candidate
        mods; a mod counts if essences.classmods[game_class][mod] or essences.basemods[coe_class][mod] exists."""
        E = self.raw["essences"]
        game_cls = str(self.classes[coe_cls]["class"])
        cls_map = E["classmods"].get(game_cls, {})
        base_map = E["basemods"].get(str(coe_cls), {})
        # mirror CoE's canAddModifier: non-exclusive essence mods must belong to a modgroup that rolls on this class
        class_groups = {self.mods[int(m)]["group"] for m in self.raw["classmods"].get(str(coe_cls), {}) if int(m) in self.mods}
        res = []
        for ess in E["entries"]:
            mids = E["byessences"].get(str(ess["id"]), {}).get(game_cls)
            if not mids:
                continue
            for mid in mids:
                if str(mid) not in cls_map and str(mid) not in base_map:
                    continue
                mod = self.mods.get(mid)
                if not mod:
                    continue
                g = self.groups[mod["group"]]
                if str(mid) not in cls_map and g["id"] not in class_groups:
                    continue
                item = self.items.get(ess["item"])
                res.append({"essence_id": ess["id"], "essence": self.item_name(item) if item else ess["item"],
                            "essence_type": E["types"][ess["type"]]["id"] if ess["type"] < len(E["types"]) else ess["type"],
                            "mod_id": mid, "affix": AFFIX_TYPES.get(g["type"], g["type"]), "text": self.mod_text(mod),
                            "group_id": g["id"], "minlvl": mod["minlvl"], "ranges": [s["range"] for s in mod["stats"]],
                            "families": [self.families.get(f, f) for f in g["families"]],
                            "essence_only": str(mid) in cls_map})
        return res


# ---------------------------------------------------------------- reporting
def summarize(p: dict) -> str:
    ilvl = p["ilvl"]
    lines = [f"{p['item']['name']} ({p['item']['class_name']}), ilvl {ilvl}, CoE patch {p['patch']}"]
    for pool in sorted({f.pool for f in p["families"]}):
        for affix in ("prefix", "suffix", "corrupted"):
            fams = [f for f in p["families"] if f.pool == pool and f.affix == affix and f.available(ilvl)]
            if not fams:
                continue
            total = sum(f.weight(ilvl) for f in fams)
            lines.append(f"\n[{pool} {affix}] families={len(fams)} tiers={sum(len(f.available(ilvl)) for f in fams)} total_weight={total}")
            for f in sorted(fams, key=lambda f: -f.weight(ilvl)):
                av = f.available(ilvl)
                best = av[0]
                rng = "; ".join(f"{s['range']}" for s in best.stats)
                lines.append(f"  {f.weight(ilvl):>6} {100*f.weight(ilvl)/total:6.2f}%  T{best.tier}/{len(f.tiers)} lvl{best.minlvl:<3} {f.text}  best={rng}")
    ess = [e for e in p.get("essence_mods", []) if e["minlvl"] <= ilvl]
    if ess:
        lines.append(f"\n[essence outcomes] {len(ess)}")
        for e in sorted(ess, key=lambda e: (e["affix"], e["text"], e["minlvl"])):
            only = " (essence-only)" if e["essence_only"] else ""
            lines.append(f"  {e['affix']:<7} {e['essence_type']:<9} lvl{e['minlvl']:<3} {e['essence']}: {e['text']} {e['ranges']}{only}")
    return "\n".join(lines)


def to_jsonable(p: dict) -> dict:
    q = dict(p)
    q["families"] = [asdict(f) for f in p["families"]]
    return q


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch"); f.add_argument("--patch"); f.add_argument("--force", action="store_true")
    s = sub.add_parser("find"); s.add_argument("query")
    p = sub.add_parser("pool"); p.add_argument("item"); p.add_argument("--ilvl", type=int, default=100)
    p.add_argument("--pools", default=",".join(DEFAULT_POOLS)); p.add_argument("--json")
    a = ap.parse_args(argv)
    if a.cmd == "fetch":
        d = fetch(a.patch, a.force)
        print(f"cached patch {d.name} in {d}")
        return
    data = CoeData()
    if a.cmd == "find":
        for i in data.find_items(a.query)[:50]:
            print(i["id"], data.item_name(i), i["key"], "class", i["class"], "drop", i["drop"])
    elif a.cmd == "pool":
        pool = data.pool(a.item, a.ilvl, tuple(a.pools.split(",")))
        if a.json:
            Path(a.json).write_text(json.dumps(to_jsonable(pool), ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"wrote {a.json}")
        print(summarize(pool))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
