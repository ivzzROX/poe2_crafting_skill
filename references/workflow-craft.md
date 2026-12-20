# Workflow A: "How do I craft X?" / "what's the best path?"

Read with `references/api.md` (the strategy API). Worked strategies: `examples/*.py`.

## What the simulator covers
Every 1.0 crafting step with Craft of Exile's rules (pool filtering verified identical to CoE's own code):
Transmute / Augment / Regal / Alchemy / Exalt / Chaos / Annul / Fracture (normal / Greater / Perfect); every
mod-changing omen that exists in 1.0 (Sinistral/Dextral Exaltation, Annulment, Erasure, Crystallisation,
Necromancy; Greater Exaltation, Catalysing, Whittling, Light, Abyssal Echoes, lord omens, Putrefaction); essences
(incl. Perfect / Corrupted / Alloys); Desecrate + reveal (Gnawed / Preserved / Ancient / Altered Collarbone);
Fluxes; catalysts + Vaal Catalysing Infuser; Vaal Orb, Architect's Orb, Orbs of Sacrifice; Distilled / Liquid
Emotions on jewels; league mechanic Forgemarks (Hides / Irons / Gold) + Reforge, Sanguar upgrades, Bloodvials.
Unknown or misplaced omens raise an error, never a silent no-op. Not simulated (no effect on mod tiers or no
data): Divine / Sanctification / Blessed values, sockets / runes, Hinekora's Lock.

## Steps
1. **Starting point**: pasted item (`Session.item_from_text`) or base + ilvl (`c.new`). If the target is vague,
   propose a concrete one (mods + minimum tiers) and say so; ask only if it really matters.
2. **Look at the pool** (`coe_data.py pool` or `Engine.pool` / `add_distribution`): weights, and which tiers are
   reachable with Greater / Perfect currency (min mod level 35 / 50) or Ancient bones (40).
   **Item with mods to remove (rare start): `print(s.junk_audit(item, keep=[...]))` first.** It lists every mod
   with its tier and mod level and every way to remove junk on THIS item, with price and whether it is certain to
   miss the kept mods. Don't default to Sinistral/Dextral Annulment: Whittling + Chaos (lowest mod level) or
   Perfect Essence + Crystallisation (adds a useful essence mod) is often certain AND cheaper. Greatsword example:
   two T5 ele prefixes (lvl 54), mana suffix (56), +5 melee (81) → Essence of Abrasion + Sinistral
   Crystallisation, then Whittling + Chaos: ~65 chaos vs ~150 for two Sinistral Annulments.
3. **Write 4-8 candidate strategies** as small Python functions, always including: a cheap path, the
   omen-guided path, a desecrate (bone + Necromancy) path, and a league path (forgemark junk → Reforge) when the
   item is not fractured. Also:
   - **a partial path** that leaves some junk on the item (removing it often costs most of the budget for little
     score: greatsword, leaving one ele prefix = 12 chaos for a median of 245 vs 67 chaos for 256);
   - **each extra omen as its own variant** on top of the best base path (Abyssal Echoes, Necromancy, Greater /
     Perfect currency), so its marginal value per chaos is visible;
   - **every certain removal method from the audit**, not just the first one that comes to mind.

   Check legality: regular forgemarks only ilvl ≤ 64, Sanguar upgrades ilvl ≤ 35, Bloodvials ilvl ≥ 65 and suffix
   only, fracture needs ≥ 4 fracturable mods, one desecrated mod at a time, Greater Exaltation needs 2 open slots.
   **Abyssal Echoes in a path → sweep the reroll threshold** (`s.sweep(lambda t: make(t), [0, 20, 40, 60, 80,
   100], score=..., thresholds=...)` with `c.reveal(score=..., reroll_below=t)`). "Reroll only if nothing useful"
   is far from optimal (greatsword: best threshold 40-60 pDPS, ≥ 300 share 37-47% vs 32%).
   **Magic (or normal) starting item**: use what a 2-mod item allows before making it rare (below).
4. **Run** `Session.run(strategy, n=20000)`; compare chance (with its 95% interval), cost per attempt and expected
   cost per success. If the yes/no target is ~0% for every path (common on weapons: top local %phys tiers weigh
   very little), don't stop at "impossible": compare by how good the finished item is with `run(...,
   score=s.weapon_dps, thresholds=(400, 500))` and report the median and the share above useful levels. Use the
   standard scores, not your own: `s.weapon_dps`, or `s.effective_pdps` when a path can add "Gain % as Extra
   Physical" (Perfect Essence of Abrasion) - sessions that each write their own score can't be compared.
5. **Compare with buying, on the SAME score**: `fr = s.market_ladder(base, [key req], [req for each
   score-raising mod], score)` merges a search on the key mod alone with one search per score mod and gives the
   price ladder (each row beats every cheaper listing). It prints its cost first and refuses above
   `max_requests` (24): plan, tell the user the number, run after their OK. Trade returns the cheapest listings
   first: the key mod alone only finds junk items, so pass each score mod once without a tier and once with a
   floor (`min_tier=3`). Give the key mod its tier (`req(group=76, min_tier=1)` for +5 melee) - without it +1..+4
   items at 1 exalted fill every result. Compare the craft's median and p75 with `s.frontier_price(fr, value)`.
   Don't compare "expected cost of reaching X with restarts" with one tier-filtered listing: that made a 5-div
   craft look worse than a 10-div buy, while the ladder showed ~5 div for the same median. Use
   `evaluate_listings` for "buy a cheaper starting rare + finish". If the user owns the start item, its cost is
   its sale value.
6. **Report**: a table of paths (chance, cost per attempt, expected cost, in chaos + div), the recommended
   step-by-step path with a shopping list, the buy-vs-craft verdict, and caveats. Also:
   - state the success criterion of every number;
   - buy vs craft on the same score only (craft median / p75 against `s.frontier_price(fr, value)`);
   - **count the salvage**: a failed attempt usually still sells (a melee T1 greatsword: a few chaos), so the
     owner's net cost per attempt = cost − P(fail) × resale price; price the failed state on trade like any other.

## Magic starting items
- **Loop the open side.** A magic item has 1 prefix + 1 suffix. Perfect Aug (min mod level 70) on the open side
  often leaves only top tiers of the wanted groups; if it misses, an Orb of Annulment removes one of the TWO mods
  at random - 50% it takes the mod you keep. Model the loss with `c.stop()` (or `return False`) and compare with
  the safe Omen of Sinistral/Dextral Annulment, which costs far more per retry.
- **Price each base STATE, not "the base".** Check `trade.py magic "<Base>" --mod ...` with and without
  `--open-prefix 1` / `--open-suffix 1`: a magic base with the good mod and the open side free can cost several
  times one with junk on that side (Greatsword +4 melee, Dec 2026: ~50 chaos clean vs ~14 with junk). A missed
  Perfect Aug turns the first into the second, and the cheapest restart after a loss is usually the junk one +
  Annul (50% → clean) - model both starts (`c.load(ITEM, cost=<chaos>)`; "expected cost per success" then
  includes the bases a loop burns) and give the owner's out-of-pocket figure, with the clean base counted at its
  sale value. Selling a clean base and buying a finished rare can beat crafting: compare. Worked example:
  `examples/greatsword_magic_pdps.py`.
- **Try every essence that makes it rare.** An essence that guarantees a mod on the *other* side keeps the target
  side free (Greater Essence of Haste for attack speed on a physical weapon beat Essence of Abrasion, which takes
  a prefix). Run each as its own strategy.
- Desecration needs a rare item in the simulator: bones come after the essence / regal step.
