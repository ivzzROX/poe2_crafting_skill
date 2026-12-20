# poe2-crafting

Crafting advisor for **Path of Exile 2 1.0 (Conquerors of Wraeclast)**: mod pools, exact / Monte Carlo odds for every
crafting step (incl. omens, essences, desecration, catalysts, Vaal/Temple currencies, emotions, forgemarks + reforge,
Sanguar upgrades, bloodvials), live prices (poe.ninja),
official trade search, in-game item text parsing and a craft-for-profit advisor. Money is shown in chaos + divine.

It is built as an *agent skill*: `SKILL.md` tells an LLM agent what the tool can do and how to use it; the Python
scripts do the maths. It works with any agent that can read files and run shell commands (Claude Code, Codex CLI,
Cursor, Gemini CLI, aider, …) — and the scripts work by hand too.

## Requirements
- Python 3.10+ (standard library only, nothing to `pip install`)
- Internet access to `beta.craftofexile.com`, `poe.ninja`, `www.pathofexile.com` (trade API, no login)

## Install
| agent | how |
|---|---|
| Claude Code / Claude desktop | `git clone https://github.com/ivzzROX/poe2_crafting_skill.git ~/.claude/skills/poe2-crafting` (or copy the folder there) |
| Codex CLI / other agents that read `AGENTS.md` | put the folder in your workspace; `AGENTS.md` points to `SKILL.md` |
| ChatGPT / Gemini chat without a shell | not enough: the model must be able to run Python. Use a coding agent, or run the scripts yourself and paste the output |

The first run downloads Craft of Exile data (~10 MB) into `cache/`.

## Commands (run from `scripts/`, Windows `py -I`, Linux/macOS `python3 -I`)
```
py -I coe_data.py pool "Destroyer Mitts" --ilvl 79          # mod pool with tiers and weights
py -I prices.py get "Greater Exalted Orb" "Incurable Hide" --in chaos
py -I itemtext.py item.txt                                  # item copied with Ctrl+Alt+C -> mods, tiers, open slots
py -I trade.py base "Polished Bracers" --ilvl 82
py -I trade.py rare "Polished Bracers" --mod "Physical Damage to Attacks:2" --mod "Critical Hit Chance:2" --open-suffix 1
py -I trade.py rare "Polished Bracers" --mod "Attack Speed" --plan   # how many trade requests, nothing sent
py -I sellcraft.py item.txt --key 291,97 --good eleres:36  # craft-before-selling: odds, break-even, trade links (0 requests)
py -I availability.py                                       # do all crafting items exist in the current league?
py -I ../examples/mitts_life.py 20000                       # example strategy comparison
```
Writing your own strategy: see `references/workflow-craft.md`, `references/api.md` and `examples/`.

Offline tests (no network; use the cached data), from the skill folder:
```
py -I -B -m unittest discover -s tests -p "test_*.py"
```

## Notes
- Trade API: every request waits at least 15 s after the previous one (an undeclared limit bans for 10 minutes),
  only one script may use the trade API at a time (cache/trade/trade.lock), searches are cached 30 minutes, and
  every run prints how many requests it really sent. Set POE2_TRADE_PLAN=1 (or trade.py --plan) to count the
  requests of a run without sending any.
- poe.ninja prices are cached 60 minutes; a failed refresh keeps the last prices and says so ("[prices] ...").
- Desecrated / bloodmarked weights are unpublished and treated as equal; Vaal outcomes use CoE's equal split.
- Developer notes: `docs/existing-tools.md` (other PoE2 crafting tools, surveyed 2026-12-17).
- Data: Craft of Exile 2 (mod pools/weights), poe.ninja (prices), GGG trade API. Downloaded at runtime, not
  redistributed — don't ship the `cache/` folder.
