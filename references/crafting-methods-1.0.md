# PoE2 crafting methods — patch 1.0 (Conquerors of Wraeclast)

Compiled 2026-12-17 from: Craft of Exile 2 (beta.craftofexile.com, method list), official 1.0.0 notes
(GitHub mirror jackietieu/path-of-exile-2-1.0-patch-notes-en; exilesbase.com/poe2/patch-notes/1.0.0 incl.
1.0.0c reforging page), poe2db.tw (Omen, Crafting, Vaal_Orb, Architects_Orb, Vaal_Cultivation_Orb,
Reforging_Bench, Liquid_Emotions, Bloodvial_*, Sanguar_Thread, Desecrated_Modifiers, Abyss),
gamertagmythras.com (crafting + currency guides, Dec 12–15 2026), metabot.gg (Dec 11), exiledbench.com (Dec 11),
ninthskygames.com (Dec 12), poe2craft.com/codex/1-0, getrekt.com (Dec 10), rankedboost omens (Dec 13),
poe-vault (0.3-era), maxroll (body is 0.5.2-era — treat as stale).

Confidence tags: [✓✓] 3+ sources agree / official notes · [✓] one solid source · [?] conflict or unverified.

## 0. Global rules (1.0)
- Rare: max 3 prefixes + 3 suffixes. Magic: 1+1. Desecrated mod counts toward the side it's on; one desecrated mod per item (except Putrefaction). [✓✓]
- Quality hard cap 50% (was 40%); default 20%; only quality on the item counts. [✓✓]
- Fracturing Orb: Rare with **≥4 fracturable mods**, no existing fractured mod; desecrated mods can't be fractured and don't count. → fracture BEFORE desecrating. [✓✓ official]
- Mod tiers gated by item level; Greater/Perfect currencies impose a **minimum modifier level**.
- Repeat-applying currency drains stacks newest-first (UI only). [✓]
- Corrupted items: normal crafting stops; only Vaal/Temple currencies apply.
- Magic items (1 prefix + 1 suffix): Orb of Annulment removes one of the two mods at random (50/50) — a Perfect Aug /
  Annul loop on the open side risks the other mod each miss; Sinistral/Dextral Annulment omens make it safe at a
  much higher price. Desecration (bones) needs a Rare: the simulator raises "desecrate needs a rare item"
  (matches CoE's emulator; not re-checked in game). [✓ sim/CoE]

## 1. Basic currency (Craft of Exile "Currencies")
| Currency | Effect | Tiers / min mod level |
|---|---|---|
| Orb of Transmutation | Normal → Magic, 1 mod | Greater 44, Perfect 70 [✓✓] |
| Orb of Augmentation | +1 mod to Magic (≤2) | Greater 44, Perfect 70 [✓✓] |
| Regal Orb | Magic → Rare, +1 mod | Greater 35, Perfect 50 [✓] |
| Orb of Alchemy | → Rare with 4 random mods | input Normal only (poe2db; CoE UI also restricts to normal) [✓] |
| Exalted Orb | +1 mod to Rare | Greater 35, Perfect 50; drop lvl 72/79 [✓] |
| Chaos Orb | remove 1 random + add 1 random (Rare) | Greater 35, Perfect 50 [✓] |
| Orb of Annulment | remove 1 random mod (Magic/Rare) | — |
| Divine Orb | reroll numeric values (also uniques → new 1.0 ranges) | — |
| Fracturing Orb | lock 1 random mod as fractured (≥4 fracturable) | — |
| Vaal Orb | corrupt: nothing / socket / reroll up to half mods / corrupted enchant / values beyond range | odds unpublished [?] |
| Orb of Chance | Normal → random Unique or destroyed | — |
| Hinekora's Lock | preview next currency result; any change clears it | [✓ Mythras only] |
| Mirror of Kalandra | mirrored copy (unmodifiable) | — |
| Artificer's Orb | +1 augment socket (martial weapons, wands/staves, armour) | shards ×10 |
| Jeweller's Orbs (L/G/P) | skill gem to 3/4/5 support sockets | — |
| Quality: Armourer's Scrap, Blacksmith's Whetstone, Arcanist's Etcher, Gemcutter's Prism, Glassblower's Bauble | quality | — |
| Vaal Infusers (Armourer's/Blacksmith's/Arcanist's/Catalysing) | +up to 10% over max quality, chance to corrupt; item must be at max quality | [✓ Mythras/CoE] |
| Catalysts (26) | jewellery (some jewel) quality boosting one mod tag; consumed by Catalysing Exaltation | [✓] |
| Shards | Transmutation/Regal/Chance/Artificer's: 10 → 1 orb | |

## 2. Omens (activate in inventory; affect next use) — poe2db list, 1.0
> **Availability check 2026-12-17** (official trade item data + poe.ninja Conquerors of Wraeclast; `scripts/availability.py`):
> NOT in the game: Sinistral/Dextral Coronation, Sinistral/Dextral Alchemy, Greater Annulment.
> Legacy only (in item data, no league market): Homogenising Exaltation (user-confirmed), Homogenising Coronation,
> Corruption (user-confirmed). Bones in the game: Gnawed/Preserved/Ancient Rib, Jawbone, Collarbone; Preserved Cranium;
> Preserved Vertebrae (waystones, no market); Altered Collarbone. The omen list below follows this check (fixed 2026-12-20).
**Exalted:** Sinistral Exaltation (prefix only) · Dextral Exaltation (suffix only) · Greater Exaltation (adds 2 mods; needs 2 open slots - on that side with Sinistral/Dextral; checked in game by the user 2026-12-20; the simulator refuses it with fewer) · Catalysing Exaltation (consumes catalyst quality → boosts that tag's weight). [✓✓] Homogenising Exaltation (mod sharing a tag with an existing mod) is **legacy only** (user-confirmed).
**Regal:** no omen in the 1.0 league - Sinistral / Dextral Coronation are **not in the game**, Homogenising Coronation is legacy only (availability check above; CoE still lists all three).
**Alchemy:** Sinistral / Dextral Alchemy are **not in the game** (availability check above).
**Annulment:** Sinistral / Dextral Annulment · Omen of Light (removes only Desecrated). [✓✓] Greater Annulment is **not in the game** (availability check above).
**Chaos:** Sinistral / Dextral Erasure (removes only prefix/suffix, then adds random) · Whittling (removes lowest-level-requirement mod). [✓✓]
**Essence/Alloy:** Sinistral / Dextral Crystallisation — next Perfect/Corrupted Essence **or Alloy** removes only prefix/suffix (1.0 text adds Alloys). [✓✓ official]
**Desecration:** Sinistral / Dextral Necromancy (adds only prefix/suffix) · Abyssal Echoes (reroll reveal options once; the new set replaces the old, no going back; the omen is consumed by the reveal even if the reroll is not used [✓ user-confirmed 2026-12-19]; CoE merges both sets, which overstates it) · Sovereign (Ulaman) / Liege (Amanamu) / Blackblooded (Kurgal) — guarantee that lord's mod on weapon/jewellery; need ilvl ≥65 + Preserved/Ancient bone · Putrefaction (replace all mods with up to 6 unrevealed desecrated, corrupts). [✓✓]
**Vaal:** Omen of Corruption (Vaal Orb always changes item) — **not obtainable in 1.0, legacy leagues only**
(user-confirmed in game, 2026-12-17; CoE data still lists it). [✓]
**Divine:** Omen of the Blessed (rerolls implicits only) · Omen of Sanctification (Rare → Sanctified: each value ×78–122% once, item locked). [✓✓]
**Chance:** Omen of Chance (no destroy) · Omen of the Ancients (→ random unique of same class). [✓]
**Removed/unavailable:** Recombination (removed 0.5.0); Chaotic Rarity/Quantity/Monsters/Effectiveness (waystone; 1.0 unobtainable) [✓✓]; Omen of Corruption (legacy only, see Vaal) [✓].
CoE omen↔currency mapping (CoE data - it still includes the omens that are not in 1.0): Chaos {Dextral/Sinistral Erasure, Whittling}; Exalted {Catalysing, Dextral, Greater, Homogenising, Sinistral}; Annulment {Dextral, Greater, Light, Sinistral}; Divine {Sanctification, Blessed}; Vaal {Corruption}; Alchemy {Dextral, Sinistral Alchemy}; bones {Abyssal Echoes, Dextral/Sinistral Necromancy, Putrefaction, Blackblooded, Liege, Sovereign}.

## 3. Essences / Alloys (CoE "Essences": Lesser, Normal, Greater, Perfect, Corrupted, Alloy)
- **One crafted mod per item: an essence mod IS a crafted mod ("Crafted Prefix/Suffix Modifier ... of the Essence"),
  so a second essence is refused ("This item already has a crafted mod")** — e.g. Greater Essence of Abrasion, then
  Perfect Essence of Battle is impossible; remove the first essence mod (Annul) before another essence. [✓ user-confirmed
  in game 2026-12-18; sim.py essence() enforces it]
- Lesser/Normal/Greater: Magic → Rare + guaranteed essence mod. [✓✓]
- Outcome depends on the base: CoE lists candidates per game class (all Body Armours), only those that roll on the
  item's own class apply — Essence of Enhancement = %EV&ES on DEX/INT, %Evasion on DEX, %Armour on STR.
  sim.py essence() uses CoeData.essence_mods() for this (fixed 2026-12-18; before, it picked any of the 6 types).
- Perfect & Corrupted: on Rare — remove random mod, add guaranteed mod (steer with Crystallisation). [✓✓]
- Corrupted essences (e.g. Hysteria etc.) give unique-ish mods; Doryani Atlas "Aged Corruption" +13% chance to corrupt an essence again. [✓ official]
- Essence of the Breach: +20% max quality is now a fractured mod. [✓✓]
- Alloys: Perfect-essence-like on Rare (work with Crystallisation). 1.0: Celestial Alloy on martial weapons = 5–8% inc crit (was attack speed); Swift Alloy no longer gives flask charges on belts. [✓✓]
- Essence mods have their own pool (CoE shows "Essence Prefixes/Suffixes" per base, incl. "Bears the Mark of the Abyssal Lord").
- Reforging bench: 3 Lesser → 1 Normal → 3 → 1 Greater per family. [✓ poe2db]

## 4. Desecration (CoE "Desecrate")
- Bones: Gnawed (max ilvl 64) / Preserved / Ancient (min mod level 40). Jawbone = weapon/quiver; Rib = armour; Collarbone = amulet/ring/belt; Cranium = jewel; Vertebrae = waystone. [✓✓]
- Adds 1 unrevealed desecrated mod; reveal at Well of Souls → choose 1 of 3; pool = **regular mods + lord-exclusive** (Ulaman/Amanamu/Kurgal, level 65) unless a lord omen. [✓✓]
- No prefix desecrated mods on helm/body/gloves/boots; sceptres no exclusive mods. [✓]
- Can't desecrate an item that already has a desecrated mod; desecrated mods can't be fractured. CoE uses weight 1 each for exclusives; tools use empirical lich weight ≈2500 [?].
- 1.0: Desecrated wand bleed prefix → 74–89% inc DoT; Incision/Bleed-on-hit desecrated outcomes removed. [✓ official]

## 5. Fluxes (CoE "Fluxes": Blazing, Chilling, Crackling, Void)
- 1.0: each transforms **one random (resistance) modifier** into its element (Fire/Cold/Lightning/Chaos); can't create duplicates of same type. Scope "any mod" vs "resistance mod" [?] — majority + context: resistance. [✓✓ change, ? scope]

## 6. Conquerors of Wraeclast league — Forgemarks / Bloodmarks (CoE "Marking": Scarlet/Incurable/Undying Hide, Sanguar Thread, Bloodvial of Eldra, Reforge)
- Source: castle treasury rooms. Bench: Reforging Bench ↔ "Forgemaster's Bench/Workbench" naming [?].
- Forgemark materials (choose a mod → replaced by a Forgemark): weapon/quiver Crimson/Sanguine/Sovereign Iron; armour/belt Scarlet/Incurable/Undying Hide; amulet/ring Vermilion/Auric/Eternal Gold; jewel Raw Bloodstone. Tiers base/Greater(min mod lvl 35)/Perfect(50). [✓✓ MB+Mythras+CoE]
- **Reforge** at the bench: every Forgemark → random **fractured** mod from item's normal pool; item with a fractured mod can't be Forgemarked again. A **revealed desecrated mod can be Forgemarked** (user-confirmed in game 2026-12-17; CoE allows it too). Marks per item: one-or-more vs one-per-application [?]. Random outcome (PC/EB/9S) vs MB unclear [?].
- Upgrading Forgemarks (Act 1–2, items ≤ ilvl 35): raise a chosen mod's tier by 1 at bench. 1.0.0c rename: Crimson Copper→Sanguar Resin (weapon), Crimson Leather→Sanguar Thread (armour/belt), Crimson Silver→Sanguar Oil (jewellery). [✓ official + poe2db]
- **Confirmed from CoE emulator code/data (2026-12-17):** base-tier forgemarks (Crimson Iron / Scarlet Hide / Vermilion Gold) only on items **ilvl ≤ 64**; Greater/Perfect have no ilvl cap. Several mods can be marked before one Reforge (canForgemark only needs an unmarked explicit and no fractured mod) → all marks reroll together, each = 1 random mod of the same side (min mod level 35/50), conflicts respected, all come out fractured (junk too — it can't be annulled afterwards). Sanguar upgrade: item **ilvl ≤ 35**, replaces the mod with the next tier of the same group. Bloodvial: needs **ilvl ≥ 65**, replaces a suffix, item not fractured, one bloodmark per item; reforge rolls the bloodmarked pool (weights unpublished → uniform in CoE), vial-exclusive mods only from their own vial.
- Bloodvials (drop lvl 75): Komaki (weapon/quiver), Eldra (armour/belt), Rithva (amulet/ring), Sevira (amulet/belt or ring [?]) — Bloodmark in place of a **suffix of your choice**, max 1 per item → exclusive "Bloodforged" mods (CoE pool "Bloodmarked", e.g. Culling Strike on crits, Blind effect). EB alt claim: Rithva steers Runeforge [?].
- Mark of Silas, Bloodstone of Sevira also exist (castle items) — effects not confirmed [?].

## 7. Socketables (CoE "Socketables"; Artificer's Orb sockets)
- Runes (Lesser→Normal→Greater 3:1 at bench, 16 families), Soul Cores (new: Soul Core of Vezoma/Vizoma; Quipolatl limited to 1), Talismans, Ancient Runes (Extraction/Blades/Mechanism), special runes with mod pools (Chronomancy, Marksman, Destruction, Soul, "additional suffix", mod conversion). [✓]
- Aldur's/Odur's Legacy runes are socket-bound; can't go into source unique; /reclaimsocketboundtattooedrunes. Vision/Illusion runes unobtainable; Acrobat's → Rune of Liberation. 1.0 rune value changes (Body/Desert/Glacial/Storm/Iron/Stone...). [✓✓ official]
- Orb of Extraction (Temple): destroys item, returns its socketed augments. [✓]

## 8. Vaal / Atziri's Temple (CoE "Temple"; corrupted items only)
- Architect's Orb: modifies a corrupted equipment/jewel unpredictably or destroys it. [✓ poe2db]
- Vaal Cultivation Orb: replaces up to 2 mods on a corrupted Vaal unique / turns other unique into corrupted unique of same class (1.0 pool changes on Rathpith, Redflare). [✓]
- Orbs of Sacrifice (Yaomac's/Kopec's/Kamasa's/Yugul's): upgrade the corruption enchant on a Rare of a specific class, remove a random mod. [✓ poe2dat]
- Crystallised Corruption (corrupted skill gem), Core Destabiliser (soul core), Ancient Infuser (tablet; CoE lists it) — modify unpredictably or destroy; room sources differ [?]. 0.4-era data.
- Headhunter corruption: chance for special enchant swapping a stolen mod (1.0). [✓ official]

## 9. Bench recipes / misc
- Reforging Bench "X of a kind" 3→1: runes, essences, liquid emotions, waystones (tier N→N+1). Equip recipes (e.g. Ruby+Emerald+Sapphire→Diamond; Origin Spark+Cradle→Origin Core; Aldur's Legacy + rune → Legacy rune; Berek set → The Taming). [✓ poe2db]
- Liquid / Distilled Emotions: (a) jewels — remove random + add guaranteed crafted mod per colour (Potent Contempt: +1 max prefix/suffix, now fractured); (b) amulets — instil a notable (anoint). Upgrade 3→1 chain Ire→…→Isolation. 1.0 changes to Despair/Fear/Sorrow. [✓ official + poe2db]
- Salvage Bench → quality currency + Artificer's shards. Hooded One: gem → uncut gem for gold. [✓]
- CoE "Misc → Reveal" = reveal desecrated mod; "Generate" = normal/magic/rare test items.

## 10. Patch-1.0 mod-pool changes that matter for planning [✓✓ official]
- Martial weapon crit → local inc crit (T1 57–66%). 18 new weapon suffixes. 120+ new bases; shields split (Tower/Crest/Targe).
- Gloves: crit chance yes, crit damage bonus no. Body life T1 +225–250. Amulet spell dmg T1 39–45%. Ring ele/chaos 35–40%.
- Caster +levels moved to prefixes (staff +4 all / +5 tag; wand +3/+4; focus +1). Cast speed tiers lowered.
- Jewels: crit/bleed/blind/daze/incision/weapon AS removed; 16 new jewel + 14 Time-Lost mods; radius −30%. Belts 1–2 charm slots.

## 11. Simulator coverage notes (CoE emulator code, 2026-12-17)
- Whittling skips unrevealed desecrated mods and forgemarks (they have no level in CoE).
- Catalysts: quality per use = floor(clamp(30·e^(−ilvl/30) − 0.3, 1, 20)), a 1 becomes 2 with 20%; switching catalyst
  type resets quality; cap 20. Catalysing Exaltation: mods with the tag get weight × (1 + 0.2·q) (q > 20:
  × (5 + 0.12·(q − 20))), quality consumed. Tags: Adaptive attribute, Carapace defences, Chayula chaos, Esh lightning,
  Flesh life, Neural mana, Reaver attack, Sibilant caster, Skittering speed, Tul cold, Uul-Netol physical, Xoph fire,
  Necrotic minion.
- Vaal Orb (CoE, equal odds): equipment {no change, annul 1–3 + reroll as many, corruption enchant mod, socket};
  jewel {no change ×2, corruption mod, wild divine}. Omen of Corruption (legacy only) removes "no change". Architect's Orb 50%
  destroy / 50% corruption mod. Orbs of Sacrifice (Yaomac weapon/quiver, Kopec armour, Kamasa jewellery, Yugul jewel):
  corrupted rare; corruption mod → its CorruptionUpgrade version, then a random non-fractured explicit is removed.
- Omen of Putrefaction: keeps fractured mods, fills all affix slots with unrevealed desecrated mods, corrupts.
- Altered Collarbone (amulet/ring/belt): reveal options from the base pool also include Breach (otherworldly) mods.
- Vaal Infuser: CoE adds no quality (raiseQuality(null, 10)); the simulator assumes +10 [?].

## Known gaps (not confirmed anywhere)
Vaal Orb outcome weights; exact desecration weights; Forgemark marks-per-item limit; Bloodvial of Sevira slot; Temple room locations in 1.0; Alchemy on magic items; Jeweller's orb details; hotfix 2–9 crafting changes (exilesbase tail unread).
