# Strategy API (craft.py / sim.py)

Read this before writing strategy code (workflow A: `references/workflow-craft.md`). Worked examples:
`examples/*.py`. Trade limits, cache and plan mode: `references/trade.md`.

Strategy API in one glance (`from craft import Session, req`):
```python
s = Session()                                   # CoE data + live prices
LIFE = req(group=<life group id>, min_tier=3)   # or req("Critical Hit Chance", min_tier=2, affix="suffix")
def strat(c):
    c.load(ITEM_TEXT)                           # or c.new("Polished Bracers", ilvl=82, base_cost=1)
    c.exalt("greater", omens=["sinistral exaltation"])
    if not c.find(LIFE):
        for i in c.bad_mods(s.target(all=[LIFE])): c.forgemark(i, "greater")
        c.reforge()
    return bool(c.find(LIFE))
print(s.report(s.run(strat, n=20000)))
```
Other calls: `c.transmute/augment/regal/alchemy/chaos/annul/fracture/essence(name)/desecrate(bone, omens)/
reveal(target or choose=fn)/bloodvial(i, vial)/flux(element)`, `c.buy(label, chaos)`, `c.stop()`.
- scoring: `s.weapon_dps(item, quality=None, roll=0.5)` = pDPS of a martial weapon from base damage/APS + local
  mods (ranges read at `roll`; quality default max(item quality, 20), like trade; runes and "Gain % as Extra" not counted);
  `s.run(strat, n, score=s.weapon_dps, thresholds=(400, 500))` adds the score distribution of finished items;
  `s.effective_pdps(item)` = weapon_dps × (1 + "Gain % of Damage as Extra Physical"/100), an approximation;
  `s.sweep(make_strategy, values, score=..., thresholds=...)` runs one strategy per parameter value;
  `s.market_frontier(listings, score)` / `s.frontier_price(fr, value)` = trade price ladder on the same score;
  `s.market_ladder(base, key_reqs, extra_reqs, score, limit=30, max_requests=24)` runs the searches for it (prints
  its cost, refuses above max_requests - ask the user first);
  `s.junk_audit(item, keep=[req...] or fn(mod))` = removal methods for unwanted mods, cost and certainty.
- reveal by score: `c.reveal(score=s.effective_pdps, reroll_below=50)` picks the best-scoring option and, with
  Abyssal Echoes, rerolls when it adds less than 50 (sweep the value).
- forgemarks: `c.forgemark(i, ""|"greater"|"perfect"|"upgrade")` (upgrade = Sanguar Resin/Thread/Oil, ilvl ≤ 35) → `c.reforge()`
- jewellery: `c.catalyse_to("flesh", 20)` / `c.catalyst(kind, n)`, `c.vaal_infuser()`, then
  `c.exalt(omens=["catalysing exaltation"])` (weight × (1+0.2·quality) for that tag; quality consumed)
- bones: `c.desecrate("altered")` (Altered Collarbone, Breach mods in the options), `omens=["putrefaction"]`
  (all explicits → unrevealed, corrupts; call `c.reveal(...)` once per unrevealed mod)
- Abyssal Echoes: `c.desecrate(bone, omens=[..., "abyssal echoes"])` pays the omen up front (consumed by the
  reveal even if unused), then `c.reveal(choose=fn, reroll=lambda picks: <bool>)`: one reroll, the new set
  REPLACES the first (no merging). `c.reveal(target)` rerolls by default when no option advances the target;
  a custom `choose` without `reroll` never rerolls (omen wasted). With an always-paid omen, reroll when the best
  first option is worth less than a fresh set's expected best (sweep the threshold).
- corruption: `out = c.vaal()` (returns the outcome), `c.architect()` (50% destroyed),
  `c.sacrifice("kopec")`; a corrupted item rejects normal crafting.
  **Omen of Corruption is not in 1.0** (legacy leagues only): never suggest it for the current league; it is
  rejected unless `Session(allow_legacy=True)` for a Standard/legacy question.
- jewels: `c.emotion("Liquid Paranoia")` (rare jewel, one crafted mod)
- exact odds of one added mod: `s.engine.add_distribution(item, types=(PREFIX,), min_level=35)` (Greater = 35,
  Perfect = 50) → `[(mod_id, group_id, p), ...]`; mod text: `s.engine.coe.mod_text(s.engine.coe.mods[mod_id])`.
- trade by hand: `s.trade().find(base, [req(group=..., min_tier=...), ...], target=s.target(all=[...]),
  rarity=RARE, corrupted=False, open_prefix=1)`; `open_prefix` = at least n open (int only); "prefixes full" can't be
  searched (the pseudo stat is absent at 0): search without it and keep `li["item"].open(PREFIX) == 0`. Logged out: stat filters + stat
  groups ≤ 14, equipment filters included (see `trade.py` header; `fit_query_limits` narrows automatically): with an open-affix filter
  keep to 3 requirements when you want them all searched in full.

- item totals: `s.totals_q20(item)` → `{"es"|"ar"|"ev"|"pdps": value at 20% quality}` from the pasted property
  lines (runes and exact rolls included, trade's normalisation); `s.projected_totals(before, after)` scales them by
  the formula change of an added/removed mod; `s.folded_kinds(item, mod_id)` = totals a mod feeds on that base;
  `s.defence_raw(item, "es")` = (base + flat) × (1 + inc%) at mid rolls. Trade: `find(..., equipment={"es": 377})`.
- value margin: `req(group=97, min_value=22.5)` = first stat ≥ 22.5 on trade; locally a tier passes if it can roll
  it. Items parsed from text keep their rolls in `mod.values`.

Vaal outcome odds are CoE's equal split (GGG has not published weights) — say so when a plan depends on them.
Hybrid mods match text reqs too — use `req(group=...)` when only the pure mod counts.
