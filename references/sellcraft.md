# Workflow B: "Is it worth crafting this before selling?"

**Light scheme (since 2026-12-20, agreed with the user).** The odds and the craft costs are exact and offline; the
market is not: asking prices on a thin market, and every trade request costs 15 s with random 10-minute bans. So
`scripts/sellcraft.py` searches nothing by itself. It gives the odds of each outcome class, the cost, a break-even
rule and trade links; **the user reads the prices** (logged in on the trade site) and the tool turns them into EV.
The answer is thresholds and options, not one EV number from a handful of listings.

## Rules agreed with the user
- **Instant Buyout listings only**, never negotiation.
- **Defences and pDPS are judged by the item's total at 20% quality** (trade's es / ar / ev / pdps filters,
  runes included), not by the mods that make it: buyers pay for "420 ES". Key mods and totals are searched from
  **−10%** of the item's own value (`--margin 0.10`; chaos res 25 → ≥ 22.5); fixed-value mods (+2 minion) stay exact.
- **Fire / cold / lightning resistances are one total** (trade's pseudo "total Elemental Resistance"). **Chaos
  resistance is its own total**, valued separately.
- **Rarity of Items is always a valued mod** (any tier, both sides; the tool adds it).
- **No static junk / good lists, no "tier ≤ 3 = good" rule**: the user decides what is valued (`--good`).
  Resistance mods count as junk unless the user values them (`--good eleres:N` / `chaosres:N` = adds ≥ N).
- **No leave-one-out** pricing, no automatic search loops: one search per decision, with the user.
- Report every `?` / `UNKNOWN` / unpriced currency explicitly.

## Open affixes are worth money
Crafters buy bases with top mods and free slots; a junk mod in the slot can cost more than a good mod adds
(Ancestral Tiara, Dec 2026: +2 minion / ES% T1 / chaos res T1 with three open slots listed at 30 div, the same
mods with filled slots from 1-2 div - asking prices of another item, a hint only). The premium is large when the
slot allows targeted crafts a buyer pays for (desecrate + Necromancy, Perfect essences, catalysts on jewellery,
Reforge setups) or one side already holds top mods; small when only exalt-type crafts remain and the owner can run
them as well as a buyer. This premium is the **L** in the break-even rule below.

## Steps
1. **Read the item and ask.** `py -I scripts/sellcraft.py item.txt` (0 requests): mods with group ids, open
   slots, totals at 20% quality, and each mod's share of its side's pool (tiara: +2 minion 1.4%, chaos res 2.7%).
   Ask the user which mods carry the price (`--key`; the scarcest usually do) and which new mods they value
   (`--good`: `group[:worst tier]`, `eleres:N`, `chaosres:N`). Local defence / phys mods are never keys: they are
   priced through the total. A magic / normal item: first propose regal / essence steps
   (`references/workflow-craft.md`), then run this on the rare.
2. **Odds and break-even, offline.** `sellcraft.py item.txt --key 291,97 --good eleres:36` (0 requests). For every
   craft on the open sides - Exalt / Greater / Perfect + Sinistral|Dextral Exaltation (exact), Omen of Greater
   Exaltation with or without a side omen (Monte Carlo; needs 2 open slots, on that side with a side omen), bone
   + Necromancy best of 3 (Monte Carlo; only without a desecrated mod) - it prints:
   - **VALUED** (per group), **TOTAL+** (raises ES / AR / EV / pDPS, with the new total - e.g. %ES + Life
     hybrids, ~30% of prefix exalts on ES helmets), **JUNK**;
   - the cost in chaos (+ div), UNKNOWN when a currency has no price;
   - **break-even**: the craft pays when the average gain over the as-is price on a hit ≥
     `cost / P(hit) + P(junk) / P(hit) × L`, L = as-is price − miss price (the open-slot premium a miss loses).
     Say it to the user in words: "Perfect Dextral needs a hit to add ~8 div over as-is plus 3× the open-slot
     premium; Greater Exaltation needs only 0.07 div + 1.3× L".
3. **Price check by the user.** The same output ends with trade links (built offline, nothing sent) for the
   states that decide it: `asis`, `miss-prefix` / `miss-suffix` (trade can't require "side full": the user skips
   listings with that side open), the top valued outcomes per side, `total-*` (raised total), `full` (both slots
   filled, the Greater Exaltation miss). Ask the user to open the 2-4 that matter, logged in (higher query limit),
   and tell you the cheapest comparable Instant Buyout prices (the `?q=` links open on trade2 with every filter
   filled in - checked 2026-12-20). 0 results is common for the as-is state (tiara with both slots open: 0, the
   same without the open-slot filter: 33): then ask the user which requirement to relax, one at a time.
4. **EV with the user's prices.** `--price asis=6d,miss=5d,111=20d,eleres=9d,total=6d,full=4d` (chaos, or `d` for
   divine; `miss` / `total` cover both sides, `miss-prefix=` etc. per side). Each craft gets EV after the craft and
   profit vs selling as-is; a missing price leaves that row UNKNOWN with the missing state named. Present the
   ranking together with the price sources ("as-is 6 div = your cheapest comparable") and the break-even rule.
5. **Only if the user asks the script to search:** `--search <state>` runs ONE trade search of that state
   (`POE2_TRADE_PLAN=1` first for the count, then the user's OK; `SKILL.md` trade rules). Never loop over states.

## Not modelled (say so when it matters)
Perfect essences + Crystallisation, Omen of Light + a new desecration, Exalt sequences over both slots, Vaal.
Write a strategy with `craft.Session.run` for those (`references/api.md`) and price its end states the same way.

## Reports of the old tool (before 2026-12-20)
Old `sellcraft.py` reports (`--scan`, EV from trade, `[trade N]` lines) had known distortions - say the ones that
apply when a user shows one: outcomes raising ES / AR / EV / pDPS counted as misses; the miss and the outcomes
priced on fully filled items (no open-slot filter); an unknown as-is price made every EV UNKNOWN (unknown, not
negative); THIN outcomes (< 3 comparables) and an "upper bound" below the estimate; −10% on a projected total
admitting items worse than the current one; one-step actions only. Re-run the new tool for the odds and the
break-even rule instead of reading its EV.
