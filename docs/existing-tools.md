# Existing PoE2 crafting tools (surveyed 2026-12-17)

| Project | Patch | Algorithm | Interface | License | Notes |
|---|---|---|---|---|---|
| Craft of Exile 2 — beta.craftofexile.com | 1.0 | calculator + emulator + flowchart simulator | web; URL `details=` = base64 JSON item | — | Best mod/weight browser. Methods tabs: Currencies, Essences, Desecrate, Socketables, Temple, Fluxes, Marking, Generate, Misc. Shows per-base weights, tiers, ilvl, essence/desecrated/special pools. |
| Dboire9/POE2_HTC — poe2htc.com | 1.0.0 | exact weight-pool math + MDP policy iteration | web only (TS packages) | AGPL-3.0 | 55★, most active; RePoE+poe2db data, poe.ninja hourly prices; no Forgemarks/Alloys/Bloodvials. Good rules in its CLAUDE.md. |
| turlockmike/poe2-craftsim | claims 1.0 (desc says 0.5.5) | Bellman value-iteration MDP + Monte Carlo funnels | Python stdlib CLI, JSON inputs | MIT | Broadest methods (catalysts, omens, essences, alloys, desecration, fracture, forgemarks, bloodvials, fluxes); `fetch-coe2`, `fetch-prices --league "Conquerors of Wraeclast"`. 0★, 7 commits — verify data. |
| brandonduplantier-juice/CraftPath | 1.0.0b hotfix 2 (2026-12-15) | not stated (SOLVER.md) | Flask web, JSON plan export | none visible | PoB2 + CoE data; poe.ninja + poe2scout price adapters. |
| WladHD/pyoe2-craftpath | 0.4.0 | Rust exhaustive route enumeration | PyPI / CLI / Rust | MIT | 19★; stale data, desecration weights = 1. |
| rasppincer/poe2-crafting-guide | ? | Prolog KB + optimizer + MC | Flask JSON API | none visible | maturity unclear. |
| koreyhodge94-cmyk/poe2-crafting-optimizer | 0.4 | none yet | scripts | — | v0 pipeline only. |

MCP/agents: HivemindOverlord/poe2-mcp (107★, general PoE2 Q&A), lifan-builds/poe2brain (355★, build-focused, 1.0),
vanzan01/poe2scout-mcp (pricing, stale 2025-08). No crafting-specific Claude skill found.

Prices: poe.ninja (primary), poe2scout (secondary).
