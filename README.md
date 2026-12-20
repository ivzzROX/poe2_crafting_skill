# poe2-crafting

A crafting advisor for **Path of Exile 2, patch 1.0 (Conquerors of Wraeclast)**, built as an *agent skill*: you ask
an AI coding agent (Claude Code, Codex CLI, Cursor, Gemini CLI, …) a crafting question in plain words, and the agent
answers by running the Python scripts in this repository instead of guessing.

> **Disclaimer.** This is a free, unofficial fan project made for general community use. It is provided **as is,
> with no guarantee of any result**: odds are model estimates, prices change by the minute, crafting is random, and
> the AI agent reading this skill can misread an item or make a mistake. You can lose currency following its advice -
> check anything expensive yourself before you click. You use the trade search at your own risk and are responsible
> for following Grinding Gear Games' terms of use. Not affiliated with or endorsed by Grinding Gear Games,
> Craft of Exile or poe.ninja. See also the [MIT License](LICENSE) ("without warranty of any kind").

## What it can do
- **Crafting paths with real odds.** Mod pools, tiers and weights from Craft of Exile 2 data; exact odds for single
  steps and Monte Carlo simulation for whole strategies (omens, essences, desecration, catalysts, Vaal and Temple
  currencies, emotions, forgemarks and reforge, Sanguar upgrades, bloodvials).
- **Cost in chaos and divines** from live poe.ninja prices, so different paths are compared on one number.
- **Reads your items**: copy an item in game with Ctrl+C / Ctrl+Alt+C and paste it; the scripts find the mods,
  tiers and open slots.
- **Trade search** on the official PoE2 trade site for bases and rares, with built-in rate-limit safety.
- **Craft before selling?** Chances that one more craft makes an item better, what it costs, the break-even price,
  and ready trade links to check prices yourself - without sending a single trade request.

Example questions for your agent:
- "How do I craft Destroyer Mitts with high life and two resistances, and what will it cost?"
- "Is it cheaper to buy a base with good prefixes on trade or to craft from scratch?"
- (paste an item) "Should I exalt this tiara once more before selling, or sell it as is?"

## Requirements
- Python 3.10+ (standard library only, nothing to `pip install`).
- Internet access to `beta.craftofexile.com`, `poe.ninja` and `www.pathofexile.com` (trade API, no login needed).
- An AI agent that can read files and run shell commands. A chat without a shell (plain ChatGPT / Gemini web chat)
  is not enough - there you can run the scripts yourself and paste the output.

## Install
**Claude Code / Claude desktop** - clone into your skills folder:
```
git clone https://github.com/ivzzROX/poe2_crafting_skill.git ~/.claude/skills/poe2-crafting
```
On Windows PowerShell use `"$HOME\.claude\skills\poe2-crafting"` as the target. Update later with `git pull` in
that folder.

**Codex CLI and other agents that read `AGENTS.md`** - put the folder in your workspace; `AGENTS.md` points the
agent to `SKILL.md`.

The first run downloads Craft of Exile data (~10 MB) into `cache/` next to the scripts.

## Running the scripts by hand
From `scripts/` (Windows `py -I`, Linux / macOS `python3 -I`):
```
py -I coe_data.py pool "Destroyer Mitts" --ilvl 79          # mod pool with tiers and weights
py -I prices.py get "Greater Exalted Orb" "Incurable Hide" --in chaos
py -I itemtext.py item.txt                                  # item copied with Ctrl+Alt+C -> mods, tiers, open slots
py -I trade.py base "Polished Bracers" --ilvl 82
py -I trade.py rare "Polished Bracers" --mod "Physical Damage to Attacks:2" --mod "Critical Hit Chance:2" --open-suffix 1
py -I trade.py rare "Polished Bracers" --mod "Attack Speed" --plan   # how many trade requests, nothing sent
py -I sellcraft.py item.txt --key 291,97 --good eleres:36  # craft before selling: odds, break-even, trade links
py -I availability.py                                       # do all crafting items exist in the current league?
py -I ../examples/mitts_life.py 20000                       # example strategy comparison
```
Writing your own strategy: see `references/workflow-craft.md`, `references/api.md` and `examples/`.

## Being nice to the trade site
The official trade API bans clients that send too much - including an undeclared limit that blocks you for
10 minutes. The scripts therefore:
- wait at least 15 s between trade requests and let only one script use the trade API at a time;
- cache searches for 30 minutes and print how many requests a run really sent;
- can count the requests of a run without sending any: `POE2_TRADE_PLAN=1` or `trade.py --plan`.

The craft-before-selling check sends **no** trade requests by default: it gives you links to open in your browser.
Please don't remove these safeguards - a ban hits your IP, not the script.

## Limits (known, not hidden)
- Desecrated / bloodmarked mod weights are unpublished and treated as equal; Vaal outcomes use Craft of Exile's
  equal split.
- Prices are asking prices from poe.ninja and trade listings, not guaranteed sale prices.
- Game data is pinned to one patch (`cache/CURRENT`); after a patch run `availability.py` and refresh the data.
- The poe.ninja builds API is closed and is not used.

## Development
Offline tests (no network; they use the cached data and skip what needs it), from the repository folder:
```
py -I -B -m unittest discover -s tests -p "test_*.py"
```
Behaviour tests for the agent are in `evals/` (one folder per case: prompt, expected outcome, graders).
Notes on other PoE2 crafting tools: `docs/existing-tools.md`.

## Data and credits
Mod pools and weights: [Craft of Exile 2](https://www.craftofexile.com/). Prices: [poe.ninja](https://poe.ninja/).
Listings: the official [Path of Exile 2 trade site](https://www.pathofexile.com/trade2). All data is downloaded at
runtime and not redistributed here - don't commit the `cache/` folder. Path of Exile is a trademark of Grinding
Gear Games.

## License
[MIT](LICENSE).
