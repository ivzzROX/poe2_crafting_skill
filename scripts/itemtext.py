"""Parse an item copied from PoE2 (Ctrl+C or advanced Ctrl+Alt+C) into a simulator Item.

Advanced format headers like
    { Prefix Modifier "Gleaming" (Tier: 5) - Damage, Physical, Attack }
give side + affix name + tier; the value lines (with "(min-max)" ranges) then pin the exact CoE tier.
Plain Ctrl+C text has no headers: mods are matched by stat text and rolled values against the base's mod pool
(hybrid mods first, then single-stat mods). Fractured / desecrated / unrevealed markers are recognised.

CLI:  py -I itemtext.py item.txt        (or pipe the text on stdin)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sim import Engine, Item, Mod, PREFIX, SUFFIX, NORMAL, MAGIC, RARE  # noqa: E402

SEP = re.compile(r"^-{4,}\s*$")
HEADER = re.compile(r"^\{\s*(?P<body>.*?)\s*\}\s*$")
NUM = re.compile(r"[+-]?\d+(?:\.\d+)?")
RANGE = re.compile(r"\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)")
SKIP_SUFFIX = re.compile(r"\((implicit|rune|enchant|scourge)\)\s*$", re.I)   # "(crafted)" = essence mod: parsed


def _norm(text: str) -> str:
    text = re.sub(r"\[([^\]|]*)\|([^\]]*)\]", r"\2", str(text or ""))
    text = re.sub(r"\[([^\]]*)\]", r"\1", text)
    text = re.sub(r"\((fractured|desecrated|augmented|crafted)\)\s*$", "", text, flags=re.I)
    text = NUM.sub("#", RANGE.sub("", text))
    text = text.replace("+#", "#").replace("-#", "#").replace("reduced", "increased").replace("less", "more")
    return re.sub(r"\s+", " ", text).strip().lower()


def _values(line: str):
    return [float(x) for x in NUM.findall(RANGE.sub("", line))]


class ItemTextParser:
    def __init__(self, engine: Engine | None = None):
        self.e = engine or Engine()
        self.coe = self.e.coe
        self._sig = {}
        self._bases = None

    # ---------------------------------------------------------------- CoE side
    def signature(self, mid):
        """[(normalised stat text, [ranges...]), ...] with consecutive same-text stats merged (Adds # to #)."""
        if mid not in self._sig:
            out = []
            for st in self.coe.mods[mid]["stats"]:
                t = _norm(self.coe.t(st["label"]))
                rng = st.get("range") or [None, None]
                if out and out[-1][0] == t and t.count("#") > len(out[-1][1]):
                    out[-1][1].append(rng)
                else:
                    out.append((t, [rng]))
            self._sig[mid] = out
        return self._sig[mid]

    def candidates(self, item: Item, side=None, affix=None):
        for gid, g in self.e.class_groups(item.cls).items():
            if g["type"] not in (PREFIX, SUFFIX) or (side and g["type"] != side):
                continue
            for mid, lo, hi, w in g["tiers"]:
                if g["influence"] == 6 and lo > item.ilvl:     # tier needs a higher item level
                    continue
                if affix and _norm(self.coe.t(self.coe.mods[mid]["label"])) != _norm(affix):
                    continue
                yield mid, g

    def essence_candidates(self, item: Item, side, lines):
        """Essence/alloy outcomes on this class (essence-only mods are not in the normal pool) that explain `lines`."""
        want = {PREFIX: "prefix", SUFFIX: "suffix"}.get(side)
        out = []
        for em in self.coe.essence_mods(item.cls):
            if want and em["affix"] != want:
                continue
            if em["mod_id"] not in out and self._fits(self.signature(em["mod_id"]), lines):
                out.append(em["mod_id"])
        return out

    @staticmethod
    def _fits(sig, lines):
        """Does this mod's signature explain exactly these value lines?"""
        if len(sig) != len(lines):
            return False
        for (t, ranges), (lt, vals, rngs) in zip(sig, lines):
            if t != lt:
                return False
            if rngs:                                   # advanced text shows the tier ranges: compare them
                if len(rngs) != len(ranges) or any(r and (abs(a - r[0]) > 1e-6 or abs(b - r[1]) > 1e-6)
                                                   for (a, b), r in zip(rngs, ranges)):
                    return False
            elif vals and len(vals) == len(ranges):
                if any(r and r[0] is not None and not (min(r) - 1e-6 <= abs(v) <= max(r) + 1e-6)
                       for v, r in zip(vals, ranges)):
                    return False
        return True

    # ---------------------------------------------------------------- text side
    def _base(self, name_lines, item_class):
        if self._bases is None:
            self._bases = {self.coe.item_name(it).lower(): it for it in self.coe.items.values()}
        for ln in reversed(name_lines):
            s = re.sub(r"^superior\s+", "", ln.strip().lower())
            if s in self._bases:
                return self._bases[s]
        # magic items: base name is a substring of "Prefix Base of Suffix"
        best = None
        for ln in name_lines:
            low = ln.lower()
            for nm, it in self._bases.items():
                if nm and nm in low and (best is None or len(nm) > len(best[0])):
                    best = (nm, it)
        if best:
            return best[1]
        raise ValueError(f"unknown base in {name_lines!r}")

    @staticmethod
    def properties(text_all):
        """Shown item properties (current quality, runes included): es / ar / ev, phys (min, max), aps."""
        props = {}
        for key, label in (("es", "Energy Shield"), ("ar", "Armour"), ("ev", "Evasion Rating")):
            m = re.search(rf"^{label}:\s*(\d+)", text_all, re.M)
            if m:
                props[key] = int(m.group(1))
        m = re.search(r"^Physical Damage:\s*(\d+)-(\d+)", text_all, re.M)
        if m:
            props["phys"] = (int(m.group(1)), int(m.group(2)))
        m = re.search(r"^Attacks per Second:\s*(\d+(?:\.\d+)?)", text_all, re.M)
        if m:
            props["aps"] = float(m.group(1))
        from sim import eleres_total, chaosres_total
        props["eleres"] = eleres_total(text_all.split("\n"))
        props["chaosres"] = chaosres_total(text_all.split("\n"))
        return props

    def parse(self, text: str) -> tuple[Item, list[str]]:
        lines = [ln.rstrip() for ln in text.replace("\r", "").split("\n")]
        sections, cur = [], []
        for ln in lines:
            if SEP.match(ln):
                sections.append(cur)
                cur = []
            elif ln.strip():
                cur.append(ln.strip())
        sections.append(cur)
        head = sections[0]
        item_class = next((l.split(":", 1)[1].strip() for l in head if l.lower().startswith("item class:")), "")
        rarity_s = next((l.split(":", 1)[1].strip().lower() for l in head if l.lower().startswith("rarity:")), "rare")
        names = [l for l in head if ":" not in l]
        base = self._base(names, item_class)
        text_all = "\n".join(lines)
        ilvl_m = re.search(r"Item Level:\s*(\d+)", text_all)
        ilvl = int(ilvl_m.group(1)) if ilvl_m else 82
        item = Item(base_id=base["id"], cls=base["class"], ilvl=ilvl,
                    rarity={"normal": NORMAL, "magic": MAGIC, "rare": RARE}.get(rarity_s, RARE))
        item.corrupted = any(l.strip().lower() == "corrupted" for l in lines)
        qm = re.search(r"^Quality:\s*\+?(\d+)%", text_all, re.M)
        item.quality = int(qm.group(1)) if qm else 0
        item.props = self.properties(text_all)
        warnings = [] if ilvl_m else ["no 'Item Level:' line in the text - item level 82 assumed (it decides which "
                                      "tiers can roll: copy the item with Ctrl+Alt+C to get the real one)"]

        # collect explicit mod blocks
        blocks = []          # (side|None, affix|None, tier|None, flags set, [value lines])
        started = False
        for sec in sections[1:]:
            if any(l.lower().startswith("item level:") for l in sec):
                started = True
                continue
            if not started:
                continue
            if any(HEADER.match(l) for l in sec):
                blk = None
                for l in sec:
                    m = HEADER.match(l)
                    if m:
                        body = m.group("body")
                        low = body.lower()
                        if "prefix" in low or "suffix" in low or "unrevealed" in low:
                            name = re.search(r'"([^"]+)"', body)
                            tier = re.search(r"tier:\s*(\d+)", low)
                            flags = {f for f in ("fractured", "desecrated", "unrevealed") if f in low}
                            blk = [PREFIX if "prefix" in low else SUFFIX if "suffix" in low else None,
                                   name.group(1) if name else None, int(tier.group(1)) if tier else None, flags, []]
                            blocks.append(blk)
                        else:
                            blk = None                     # implicit / rune / enchant / corrupted implicit
                    elif blk is not None and not l.startswith("("):
                        for f in ("fractured", "desecrated"):
                            if l.lower().endswith(f"({f})"):
                                blk[3].add(f)
                        blk[4].append(l)
            else:
                plain = [l for l in sec if ":" not in l and not SKIP_SUFFIX.search(l)
                         and l.lower() not in ("corrupted", "unidentified", "mirrored", "sanctified",
                                               "fractured item", "desecrated item")]
                if plain and len(plain) == len(sec):
                    for l in plain:
                        flags = {f for f in ("fractured", "desecrated") if l.lower().endswith(f"({f})")}
                        blocks.append([None, None, None, flags, [l], "plain"])

        def as_lines(vlines):
            return [(_norm(l), _values(l), [(float(a), float(b)) for a, b in RANGE.findall(l)]) for l in vlines]

        # advanced blocks: header pins side + affix name
        plain_lines = []
        for blk in blocks:
            side, affix, tier, flags, vlines = blk[:5]
            if len(blk) > 5:
                plain_lines.append((flags, vlines[0]))
                continue
            if "unrevealed" in flags:
                item.mods.append(Mod(group=None, mod_id=None, type=side or SUFFIX, veiled=True))
                continue
            ls = as_lines(vlines)
            cands = [mid for mid, g in self.candidates(item, side, affix) if self._fits(self.signature(mid), ls)]
            if len(cands) > 1 and tier:
                by_tier = [c for c in cands if self.e.tier_rank(item.cls, c) == tier]
                cands = by_tier or cands
            if not cands:
                cands = [mid for mid, g in self.candidates(item, side) if self._fits(self.signature(mid), ls)]
            ess = False
            if not cands:                      # essence / alloy mods ("of the Essence", Crafted ... Modifier)
                cands = self.essence_candidates(item, side, ls)
                ess = bool(cands)
            if not cands:
                warnings.append(f"unmatched mod: {affix or ''} {' / '.join(vlines)}")
                item.mods.append(Mod(group=None, mod_id=None, type=side or SUFFIX))
                continue
            item.mods.append(self.e.make_mod(cands[0], fractured="fractured" in flags, desecrated="desecrated" in flags,
                                             essence=ess))
            item.mods[-1].values = tuple(v for _, vals, _ in ls for v in vals) or None

        # plain Ctrl+C lines: hybrids first (all their lines present), then singles
        remaining = list(plain_lines)
        if remaining:
            pool = list(self.candidates(item))
            for want_len in (2, 1):
                i = 0
                while i < len(remaining):
                    hit, others = None, []
                    for mid, g in pool:
                        sig = self.signature(mid)
                        if len(sig) != want_len:
                            continue
                        idxs = [i]
                        if want_len == 2:
                            for j in range(len(remaining)):
                                if j != i and self._fits(sig, as_lines([remaining[i][1], remaining[j][1]])):
                                    idxs = [i, j]
                                    break
                            else:
                                continue
                        elif not self._fits(sig, as_lines([remaining[i][1]])):
                            continue
                        if hit is None:
                            hit = (mid, idxs)
                        elif self.coe.mods[mid]["group"] == self.coe.mods[hit[0]]["group"]:
                            others.append(mid)
                    if hit:
                        mid, idxs = hit
                        if others:
                            tiers = sorted({self.e.tier_rank(item.cls, x) for x in [mid] + others})
                            warnings.append(f"ambiguous tier for '{remaining[i][1]}': could be T{' or T'.join(map(str, tiers))};"
                                            f" took the lowest (T{max(tiers)}). Copy with Ctrl+Alt+C for exact tiers.")
                            mid = min([mid] + others, key=lambda x: (self.coe.mods[x]["minlvl"]))
                        flags = set().union(*[remaining[k][0] for k in idxs])
                        item.mods.append(self.e.make_mod(mid, fractured="fractured" in flags, desecrated="desecrated" in flags))
                        item.mods[-1].values = tuple(v for k in idxs for v in _values(remaining[k][1])) or None
                        for k in sorted(idxs, reverse=True):
                            remaining.pop(k)
                    else:
                        i += 1
            for flags, l in remaining:
                ess = self.essence_candidates(item, None, as_lines([l]))
                if ess:
                    item.mods.append(self.e.make_mod(ess[0], essence=True))
                else:
                    warnings.append(f"unmatched line: {l}")
        if item.rarity == RARE and (item.count(PREFIX) > 3 or item.count(SUFFIX) > 3):
            warnings.append("more than 3 mods on one side - some lines were probably matched to the wrong side")
        return item, warnings


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    src = open(sys.argv[1], encoding="utf-8").read() if len(sys.argv) > 1 else sys.stdin.read()
    p = ItemTextParser()
    it, warn = p.parse(src)
    print(p.e.describe(it))
    print(f"open prefixes {it.open(PREFIX)}, open suffixes {it.open(SUFFIX)}{', CORRUPTED' if it.corrupted else ''}")
    for w in warn:
        print("WARNING:", w)
