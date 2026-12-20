"""Craft-before-selling check: "I have this rare - is it worth adding a mod before selling, and how?"

Light scheme (rebuilt 2026-12-20): the odds and the costs are exact and offline; the market prices are not -
they are asking prices on a thin market, and fetching many of them is slow (15 s per trade request, 10 min bans).
So the tool never searches by itself. It gives:

1. Offline, 0 requests:
   - the item: mods with group ids, open slots, totals at 20% quality, and how rare each mod is in its side's pool;
   - for every candidate craft (Exalt / Greater / Perfect + Sinistral|Dextral Exaltation, Omen of Greater
     Exaltation, bone + Necromancy): the chance of each outcome class
       VALUED - a mod the user values (--good; Rarity of Items always), or a res mod adding >= --good eleres:N /
                chaosres:N to that total,
       TOTAL+ - raises the item's ES / AR / EV / pDPS total (e.g. %ES + Life hybrids), with the new total,
       JUNK   - anything else: the open slot is gone;
     the craft cost, and the break-even rule: crafting pays when the average gain over the as-is price on a hit is
     above  (cost + P(junk) x L) / P(hit),  L = the open-slot premium lost on a miss (as-is minus miss price).
2. Trade links (built offline, nothing sent) for the states that decide it: as-is, miss per side, the top valued
   outcomes, the raised total, the filled item. The user opens them logged in (higher query limit) and reads the
   prices. Key mods and totals are searched from (1 - --margin) of the item's own values.
3. --price: the user's prices per state -> EV and profit per craft (any missing price -> UNKNOWN, never 0).
4. --search STATE: ONE search by script, only after the user's OK (trade.py rules: plan first, one process).

Usage:  py -I sellcraft.py item.txt                                       mods + group ids: ask the top mods
        py -I sellcraft.py item.txt --key 291,97 --good 111,eleres:36       odds, break-even, trade links
        py -I sellcraft.py item.txt --key 291,97 --good eleres:36 --price asis=6d,miss=5d,111=20d,total=7d
        POE2_TRADE_PLAN=1 py -I sellcraft.py item.txt --key 291,97 --search asis    (count, then ask, then run)
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from craft import Session, Req, Target, BONE_SLOT  # noqa: E402
from sim import PREFIX, SUFFIX, RARE, CraftError  # noqa: E402

SIDE = {PREFIX: "prefix", SUFFIX: "suffix"}
SIDE_OMEN = {PREFIX: "sinistral", SUFFIX: "dextral"}
EXALT_TIERS = (("", "Exalted Orb"), ("greater", "Greater Exalted Orb"), ("perfect", "Perfect Exalted Orb"))
TOTAL_KINDS = ("es", "ar", "ev", "pdps")
RES_KINDS = ("eleres", "chaosres")
MC_N = 3000


def _cap(s):
    return s[:1].upper() + s[1:]


class SaleCheck:
    def __init__(self, session: Session | None = None, key_groups=(), good=None, margin=0.10, league=None):
        self.s = session or Session(league)
        self.e = self.s.engine
        self.coe = self.e.coe
        self.league = league
        self.key_groups = set(key_groups)
        good = dict(good or {})
        self.res_min = {k: good.pop(k) for k in RES_KINDS if k in good}   # a res mod adding >= N to that total
        self.good = good                                                  # {group: worst tier that counts | None}
        self.margin = margin
        self._tr = None

    # ------------------------------------------------------------------ item facts
    def text(self, mid):
        return self.coe.mod_text(self.coe.mods[mid])

    def group_text(self, cls, g):
        d = self.e.class_groups(cls)[g]
        return f"[{g}] {SIDE.get(d['type'], '')} {self.text(d['tiers'][-1][0])}".replace("  ", " ")

    def rarity_groups(self, cls):
        return {g for g, d in self.e.class_groups(cls).items()
                if d["tiers"] and "rarity of items" in self.text(d["tiers"][-1][0]).lower()}

    def totals(self, item):
        return self.s.totals_q20(item)

    def scarcity(self, item):
        """{group: share of its side's weight} on a fresh item of this base and ilvl (base pool only)."""
        base = self.coe.item_name(self.coe.items[item.base_id])
        fresh = self.e.new_item(base, item.ilvl)
        out = {}
        for side in (PREFIX, SUFFIX):
            pool = self.e.pool(fresh, types=(side,), bypass_limits=True)
            tot = sum(w for _, w, _ in pool) or 1
            for _, w, g in pool:
                out[g] = out.get(g, 0) + w / tot
        return out

    # ------------------------------------------------------------------ outcome classes
    def valued_key(self, item, mid):
        """Price key of a valued mod ('<group>' or 'eleres' / 'chaosres'), None if not valued."""
        g = self.coe.mods[mid]["group"]
        ele, ch = self.s.mod_eleres(mid, roll=0), self.s.mod_chaosres(mid, roll=0)
        if ele or ch:
            if ch and "chaosres" in self.res_min and ch >= self.res_min["chaosres"]:
                return "chaosres"
            if ele and "eleres" in self.res_min and ele >= self.res_min["eleres"]:
                return "eleres"
            if g not in self.good:
                return None
        if g in self.good or g in self.rarity_groups(item.cls):
            lim = self.good.get(g)
            t = self.e.tier_rank(item.cls, mid)
            return str(g) if lim is None or (t is not None and t <= lim) else None
        return None

    def total_gain(self, before, after, totals):
        """{kind: new total} for the ES / AR / EV / pDPS totals that went up."""
        kinds = [k for k in TOTAL_KINDS if k in totals]
        if not kinds:
            return {}
        proj = self.s.projected_totals(before, after, {k: totals[k] for k in kinds})
        return {k: proj[k] for k in kinds if proj[k] > totals[k] + 0.5}

    def classify(self, item, after, totals):
        new = after.mods[len(item.mods):]
        keys = sorted({k for m in new if m.mod_id is not None for k in [self.valued_key(item, m.mod_id)] if k})
        if keys:
            return "valued", tuple(keys)
        gain = self.total_gain(item, after, totals)
        return ("total", gain) if gain else ("junk", None)

    # ------------------------------------------------------------------ crafts
    def actions(self, item):
        acts = []
        for side in (PREFIX, SUFFIX):
            if item.open(side) <= 0:
                continue
            om = f"Omen of {_cap(SIDE_OMEN[side])} Exaltation"
            for tier, orb in EXALT_TIERS:
                acts.append({"name": f"{orb} + {om}", "kind": "exalt", "side": side, "tier": tier,
                             "omens": [f"{SIDE_OMEN[side]} exaltation"], "cost": [orb, om]})
        if item.open(PREFIX) + item.open(SUFFIX) >= 2:
            acts.append({"name": "Exalted Orb + Omen of Greater Exaltation (2 mods)", "kind": "mc_exalt", "side": None,
                         "tier": "", "omens": ["greater exaltation"], "cost": ["Exalted Orb", "Omen of Greater Exaltation"]})
            for side in (PREFIX, SUFFIX):
                if item.open(side) >= 2:
                    om = f"Omen of {_cap(SIDE_OMEN[side])} Exaltation"
                    acts.append({"name": f"Exalted Orb + Omen of Greater Exaltation + {om}", "kind": "mc_exalt",
                                 "side": side, "tier": "", "omens": ["greater exaltation", f"{SIDE_OMEN[side]} exaltation"],
                                 "cost": ["Exalted Orb", "Omen of Greater Exaltation", om]})
        if not any(m.desecrated or m.veiled for m in item.mods):
            slot = BONE_SLOT.get(self.coe.classes[item.cls]["group"], "Rib")
            for side in (PREFIX, SUFFIX):
                if item.open(side) <= 0:
                    continue
                om = f"Omen of {_cap(SIDE_OMEN[side])} Necromancy"
                for bone in ("preserved", "ancient"):
                    acts.append({"name": f"{_cap(bone)} {slot} + {om} (best of 3)", "kind": "bone", "side": side,
                                 "bone": bone, "omens": [f"{SIDE_OMEN[side]} necromancy"],
                                 "cost": [f"{_cap(bone)} {slot}", om]})
        return acts

    def outcomes(self, item, act, totals, n=MC_N, seed=7):
        """{'valued': {key: p}, 'total': p, 'total_to': {kind: (lo, hi)}, 'junk': p, 'exact': bool} or None."""
        res = {"valued": {}, "total": 0.0, "total_to": {}, "junk": 0.0, "exact": act["kind"] == "exalt"}

        def add(cls_, data, p):
            if cls_ == "valued":
                for k in data:                       # two valued mods (Greater Exaltation): counted for each key
                    res["valued"][k] = res["valued"].get(k, 0) + p / len(data)
            elif cls_ == "total":
                res["total"] += p
                for k, v in data.items():
                    lo, hi = res["total_to"].get(k, (v, v))
                    res["total_to"][k] = (min(lo, v), max(hi, v))
            else:
                res["junk"] += p

        if act["kind"] == "exalt":
            d = self.e.add_distribution(item, types=(act["side"],), min_level=self.e._tier(act["tier"], "exalt"))
            for mid, gid, p in d:
                after = item.copy()
                after.mods.append(self.e.make_mod(mid))
                add(*self.classify(item, after, totals), p)
            return res
        rng = random.Random(seed)
        for _ in range(n):
            x = item.copy()
            try:
                if act["kind"] == "mc_exalt":
                    self.e.exalt(x, rng, act["tier"], omens=act["omens"])
                    add(*self.classify(item, x, totals), 1 / n)
                    continue
                self.e.desecrate(x, rng, act["bone"], act["omens"])
                picks = self.e.reveal_picks(x, rng, x.mods[-1])
            except CraftError as ex:
                res["error"] = str(ex)
                return res
            best, order = ("junk", None), {"junk": 0, "total": 1, "valued": 2}
            for mid in picks:                         # the user picks the best revealed option
                y = item.copy()
                y.mods.append(self.e.make_mod(mid))
                c = self.classify(item, y, totals)
                if order[c[0]] > order[best[0]]:
                    best = c
            add(*best, 1 / n)
        return res

    def cost(self, act):
        prices = [self.s.price(n) for n in act["cost"]]
        missing = [n for n, p in zip(act["cost"], prices) if p is None]
        return (None if missing else sum(prices)), missing

    # ------------------------------------------------------------------ trade links (built offline)
    def trade(self):
        if self._tr is None:
            self._tr = self.s.trade(self.league)
        return self._tr

    def key_reqs(self, item):
        """Top mods (--key) and the item's own valued mods, from (1 - margin) of the item's roll. Mods folded into a
        total (local defence / phys) are left out: the total filter prices them."""
        reqs = []
        totals = self.totals(item)
        for m in item.mods:
            if m.mod_id is None or m.veiled:
                continue
            if self.s.folded_kinds(item, m.mod_id) & set(TOTAL_KINDS) & set(totals):
                continue
            if m.group not in self.key_groups and not self.valued_key(item, m.mod_id):
                continue
            st = self.coe.mods[m.mod_id].get("stats") or []
            v = None
            if m.values:
                pair = len(st) >= 2 and st[1]["label"] == st[0]["label"] and len(m.values) >= 2
                v = (m.values[0] + m.values[1]) / 2 if pair else m.values[0]
            t = self.e.tier_rank(item.cls, m.mod_id) or 99
            r = Req(group=m.group, min_value=round(v * (1 - self.margin), 2)) if v else Req(group=m.group, min_tier=t)
            reqs.append((not (m.desecrated or m.fractured), r))
        return [r for _, r in sorted(reqs, key=lambda x: x[0])]

    def equipment(self, item, totals, raised=None):
        """Totals filter from (1 - margin) of the item's own totals (or of a raised total)."""
        kinds = set()
        for m in item.mods:
            if m.mod_id is not None:
                kinds |= self.s.folded_kinds(item, m.mod_id) & set(totals)
        kinds = {k for k in kinds if k in TOTAL_KINDS or (k in RES_KINDS and k in self.res_min)}
        out = {k: int(totals[k] * (1 - self.margin)) for k in sorted(kinds)}
        for k, v in (raised or {}).items():
            out[k] = int(v * (1 - self.margin))
        return out or None

    def states(self, item, rows, totals, top=3):
        """[(state key, label, reqs, open_prefix, open_suffix, equipment)] worth a price check."""
        base = self.key_reqs(item)
        eq = self.equipment(item, totals)
        op, os_ = item.open(PREFIX), item.open(SUFFIX)
        out = [("asis", f"as-is ({op} open prefix, {os_} open suffix)", base, op, os_, eq)]
        for side in (PREFIX, SUFFIX):
            if item.open(side) <= 0:
                continue
            other = SUFFIX if side == PREFIX else PREFIX
            o_p, o_s = (0, os_) if side == PREFIX else (op, 0)
            out.append((f"miss-{SIDE[side]}", f"miss: {SIDE[side]} filled with junk, {SIDE[other]} still open "
                        f"(the link can't require '{SIDE[side]} full' - skip listings with it open)", base, o_p, o_s, eq))
            mass = {}
            for r in rows:
                if r["act"]["kind"] == "exalt" and r["act"]["side"] == side:
                    for k, p in r["out"]["valued"].items():
                        mass[k] = mass.get(k, 0) + p
            for k in sorted(mass, key=lambda k: -mass[k])[:top]:
                if k in RES_KINDS:
                    e2 = dict(eq or {})
                    e2[k] = int((totals.get(k, 0) + self.res_min[k]) * (1 - self.margin))
                    out.append((k, f"hit: {k} total >= {e2[k]} ({SIDE[side]} side)", base, o_p, o_s, e2))
                else:
                    g = int(k)
                    lim = self.good.get(g)
                    out.append((k, f"hit: {self.group_text(item.cls, g)[:60]}" + (f" (T{lim}+)" if lim else ""),
                                [Req(group=g, min_tier=lim or 99)] + base, o_p, o_s, eq))
            lows = {}
            for r in rows:
                if r["act"]["kind"] == "exalt" and r["act"]["side"] == side:
                    for kk, (lo, hi) in r["out"]["total_to"].items():
                        lows[kk] = min(lows.get(kk, lo), lo)
            if lows:
                out.append((f"total-{SIDE[side]}", "total up: " + ", ".join(f"{k} >= {v:.0f}" for k, v in lows.items()),
                            base, o_p, o_s, self.equipment(item, totals, raised=lows)))
        if op + os_ >= 2:
            out.append(("full", "filled item (both slots junk - the Greater Exaltation miss)", base, 0, 0, eq))
        return out

    def query(self, item, reqs, op, os_, eq):
        base = self.coe.item_name(self.coe.items[item.base_id])
        tr = self.trade()
        return tr.build_query(base, reqs, rarity=RARE, corrupted=False, open_prefix=op or 0, open_suffix=os_ or 0,
                              equipment=eq, category=tr.category(item.cls)), list(tr.last_relaxed)

    def link(self, item, reqs, op, os_, eq):
        """trade2 search URL with the query inline (?q=), built offline. Checked by the user 2026-12-20: trade2 opens
        it with every filter filled in."""
        from trade import WEB
        try:
            q, relaxed = self.query(item, reqs, op, os_, eq)
        except Exception as ex:                       # stat ids not cached (plan mode), unknown stat ...
            return None, f"no link: {str(ex)[:120]}"
        url = f"{WEB}/{urllib.parse.quote(self.trade().league)}?q={urllib.parse.quote(json.dumps(q, separators=(',', ':')))}"
        return url, ("narrowed for the logged-out limit: " + "; ".join(relaxed)) if relaxed else None

    # ------------------------------------------------------------------ analysis
    def analyse(self, item):
        if item.rarity != RARE:
            raise ValueError("sellcraft works on rare items")
        totals = self.totals(item)
        rows = []
        for a in self.actions(item):
            out = self.outcomes(item, a, totals)
            c, missing = self.cost(a)
            rows.append({"act": a, "out": out, "cost": c, "unpriced": missing})
        return {"totals": totals, "rows": rows}

    def ev(self, row, prices):
        """(EV of the item after the craft, missing price keys). Miss / total+ use the side's state price."""
        a, o = row["act"], row["out"]
        side = SIDE.get(a["side"]) if a["kind"] != "mc_exalt" else None
        miss_key = f"miss-{side}" if side else "full"
        total_key = f"total-{side}" if side else "full"
        need, ev = [], 0.0
        for k, p in o["valued"].items():
            if p > 0:
                need.append((k, p))
        if o["total"] > 0:
            need.append((total_key, o["total"]))
        if o["junk"] > 0:
            need.append((miss_key, o["junk"]))
        missing = []
        for k, p in need:
            v = prices.get(k)
            if v is None and k.startswith("miss-"):
                v = prices.get("miss")
            if v is None and k.startswith("total-"):
                v = prices.get("total")
            if v is None:
                missing.append(k)
            else:
                ev += p * v
        return (None if missing else ev), missing


# ---------------------------------------------------------------------- report
def pct(p):
    return f"{100 * p:.1f}%" if p >= 0.001 or p == 0 else f"{100 * p:.2f}%"


def mods_table(sc, item):
    tot = sc.totals(item)
    share = sc.scarcity(item)
    out = [sc.e.describe(item), "",
           f"Open: {item.open(PREFIX)} prefix, {item.open(SUFFIX)} suffix.  Totals at 20% quality: "
           + (", ".join(f"{k} {v:.0f}" for k, v in tot.items()) or "none in the text"),
           "Mods (group id; pool share = the group's weight in its side's pool on this base and ilvl):"]
    for m in item.mods:
        if m.mod_id is None:
            continue
        fk = sc.s.folded_kinds(item, m.mod_id) & set(tot) & set(TOTAL_KINDS)
        flags = "".join(f" [{f}]" for f, on in (("desecrated", m.desecrated), ("fractured", m.fractured)) if on)
        out.append(f"  [{m.group}] T{sc.e.tier_rank(item.cls, m.mod_id)} {sc.text(m.mod_id)[:58]}{flags}"
                   f"  pool {pct(share.get(m.group, 0))}"
                   + (f"  (priced through the {'/'.join(sorted(fk))} total)" if fk else ""))
    return "\n".join(out)


def report(sc, item, res, prices=None, links=True):
    s = sc.s
    tot = res["totals"]
    out = [mods_table(sc, item), ""]
    rg = sorted(sc.rarity_groups(item.cls))
    out.append("VALUED = " + ", ".join(
        [f"{sc.group_text(item.cls, g)[:48]}" + (f" T{t}+" if t else "") for g, t in sc.good.items()]
        + [f"{k} mod adding >= {v}" for k, v in sc.res_min.items()]
        + [f"{sc.group_text(item.cls, g)[:48]} (always valued)" for g in rg if g not in sc.good]))
    if not sc.res_min:
        out.append("  (resistance mods count as JUNK: add eleres:N / chaosres:N to --good if the user values them)")
    if s.chaos_per_div:
        out.append(f"Prices: poe.ninja, 1 div = {s.chaos_per_div:.1f} chaos" + (
            f", {s.prices.age_min / 60:.1f} h old" if getattr(s.prices, "age_min", None) else ""))
    out.append("")
    out.append("CRAFTS (odds exact for single exalts, Monte Carlo n=3000 otherwise; hit = VALUED or TOTAL+)")
    for r in res["rows"]:
        a, o = r["act"], r["out"]
        if o.get("error"):
            out.append(f"- {a['name']}: not possible here - {o['error']}")
            continue
        hit = sum(o["valued"].values()) + o["total"]
        cost = s.fmt(r["cost"]) if r["cost"] is not None else "UNKNOWN (unpriced: " + ", ".join(r["unpriced"]) + ")"
        out.append(f"- {a['name']}: cost {cost}{'' if o['exact'] else '  [MC]'}")
        val = ", ".join(f"{(sc.group_text(item.cls, int(k)).replace(" of Items found", "")[:44] if k.isdigit() else k + ' up')} {pct(p)}"
                        for k, p in sorted(o["valued"].items(), key=lambda kv: -kv[1]))
        out.append(f"    VALUED {pct(sum(o['valued'].values()))}" + (f" ({val})" if val else ""))
        if o["total"]:
            to = ", ".join(f"{k} {tot[k]:.0f} -> {lo:.0f}-{hi:.0f}" for k, (lo, hi) in o["total_to"].items())
            out.append(f"    TOTAL+ {pct(o['total'])} ({to})")
        out.append(f"    JUNK   {pct(o['junk'])}" + ("  (both new mods junk)" if a["kind"] == "mc_exalt" else ""))
        if hit > 0 and r["cost"] is not None:
            miss = "filled-item price" if a["kind"] == "mc_exalt" else "miss price"
            out.append(f"    break-even: average gain over as-is on a hit >= {s.fmt(r['cost'] / hit)} + "
                       f"{o['junk'] / hit:.1f} x L   (L = as-is price - {miss})")
        elif hit == 0:
            out.append("    no hit possible: only junk for this item")
        if prices is not None:
            ev, missing = sc.ev(r, prices)
            asis = prices.get("asis")
            if ev is None or asis is None or r["cost"] is None:
                why = ([f"price of {', '.join(missing)}"] if missing else []) + (["as-is price"] if asis is None else []) \
                    + (["craft cost"] if r["cost"] is None else [])
                out.append(f"    EV / profit: UNKNOWN (missing {'; '.join(why)})")
            else:
                out.append(f"    EV after craft {s.fmt(ev)}; profit vs selling as-is {s.fmt(ev - r['cost'] - asis)}")
    if links:
        out.append("")
        out.append("PRICE CHECK - trade links built offline (nothing sent). Open them logged in, Instant Buyout, and "
                   "read the cheapest comparable listings; then rerun with --price.")
        out.append(f"  key mods and totals from -{100 * sc.margin:.0f}% of the item's own values")
        for key, label, reqs, op, os_, eq in sc.states(item, res["rows"], tot):
            url, note = sc.link(item, reqs, op, os_, eq)
            out.append(f"  {key}: {label}")
            if note:
                out.append(f"      ({note})")
            if url:
                out.append(f"      {url}")
    out.append("")
    out.append("NOT MODELLED: essences (Perfect + Crystallisation), Omen of Light, Exalt sequences over both slots, "
               "Vaal. Assumptions: CoE weights; Greater Exaltation needs 2 open slots (checked in game); "
               "desecrated mod weights equal (CoE); prices are asking prices.")
    return "\n".join(out)


def parse_good(spec):
    good = {}
    for kv in (spec or "").split(","):
        if not kv.strip():
            continue
        g, _, t = kv.partition(":")
        g = g.strip().lower()
        if g in RES_KINDS:
            if not t:
                raise SystemExit(f"--good {g} needs a number: {g}:N (a res mod adding >= N to the total)")
            good[g] = float(t)
        else:
            good[int(g)] = int(t.strip().lstrip("Tt")) if t.strip() else None
    return good


def parse_prices(spec, chaos_per_div):
    out = {}
    for kv in (spec or "").split(","):
        if not kv.strip():
            continue
        k, _, v = kv.partition("=")
        v = v.strip().lower()
        if v.endswith(("div", "d")):
            if not chaos_per_div:
                raise SystemExit("div prices need the Divine Orb rate (poe.ninja); give chaos instead")
            n = float(v.rstrip("iv").rstrip("d")) * chaos_per_div
        else:
            n = float(v.rstrip("c"))
        out[k.strip().lower()] = n
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="?", help="item text file (Ctrl+Alt+C); stdin if omitted")
    ap.add_argument("--key", help="the item's top mods as group ids (from the user)")
    ap.add_argument("--good", help="valued outcomes: group[:worst tier],...,eleres:N,chaosres:N (from the user)")
    ap.add_argument("--price", help="the user's prices per state: asis=,miss=|miss-prefix=|miss-suffix=,<group>=,"
                                    "eleres=,total=,full= in chaos, or with d for divine (5d)")
    ap.add_argument("--search", help="ONE trade search of a state from the link list (after the user's OK)")
    ap.add_argument("--margin", type=float, default=0.10, help="key mods and totals from (1 - margin) of own values")
    ap.add_argument("--no-links", action="store_true")
    ap.add_argument("--league")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    text = open(a.file, encoding="utf-8").read() if a.file else sys.stdin.read()
    key = [int(x) for x in a.key.split(",") if x.strip()] if a.key else None
    sc = SaleCheck(key_groups=key or (), good=parse_good(a.good), margin=a.margin, league=a.league)
    item = sc.s.item_from_text(text)
    if key is None:
        print(mods_table(sc, item))
        print("\nAsk the user which mods carry the price (--key) and which new mods they value (--good).")
        return
    res = sc.analyse(item)
    if a.search:
        st = {k: v for k, *v in [(s[0], *s[1:]) for s in sc.states(item, res["rows"], res["totals"])]}
        if a.search not in st:
            raise SystemExit(f"unknown state {a.search!r}; one of: {', '.join(st)}")
        label, reqs, op, os_, eq = st[a.search]
        base = sc.coe.item_name(sc.coe.items[item.base_id])
        tr = sc.trade()
        r = tr.find(base, reqs, target=Target(all=reqs, open_prefix=op, open_suffix=os_), limit=10, rarity=RARE,
                    corrupted=False, open_prefix=op, open_suffix=os_, equipment=eq, category=tr.category(item.cls))
        if r.get("planned"):
            print(f"plan only: {a.search} ({label}) - see the [trade] line for its cost")
            return
        print(f"{a.search}: {label}")
        print(tr.describe(r))
        return
    prices = parse_prices(a.price, sc.s.chaos_per_div) if a.price else None
    print(report(sc, item, res, prices=prices, links=not a.no_links))


if __name__ == "__main__":
    main()
