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

### What it does not do
- Path of Exile 1, builds, passive tree or gem planning.
- Buy, sell or list items for you, or touch your game account: it only reads public data and gives you trade links.
- Promise a price: the price check uses asking prices, which are not sale prices.

## Example output
The craft-before-selling check on a rare tiara (`tests/items/tiara.txt`; prices from poe.ninja on 2026-12-20, so
yours will differ). The agent reads this, asks you what the item sells for, and explains the verdict in plain words.
```
> py -I scripts/sellcraft.py tests/items/tiara.txt --key 291,97 --good eleres:36
Ancestral Tiara (Rare, ilvl 81, quality 5%)
  [P] T1 +# to maximum Energy Shield [61, 73]
  [P] T2 #% increased Energy Shield [80, 91]
  [S] T1 +# to Level of all Minion Skills [2, 2]
  [S] T1 +#% to Chaos Resistance [24, 27] desecrated

Open: 1 prefix, 1 suffix.  Totals at 20% quality: es 419, eleres 0, chaosres 25
...
CRAFTS (odds exact for single exalts, Monte Carlo n=3000 otherwise; hit = VALUED or TOTAL+)
- Exalted Orb + Omen of Sinistral Exaltation: cost 0.9 chaos (0.04 div)
    VALUED 7.3% ([111] prefix #% increased Rarity 7.3%)
    TOTAL+ 29.1% (es 419 -> 441-511)
    JUNK   63.6%
    break-even: average gain over as-is on a hit >= 2.5 chaos (0.11 div) + 1.7 x L   (L = as-is price - miss price)
...
- Exalted Orb + Omen of Greater Exaltation (2 mods): cost 0.7 chaos (0.03 div)  [MC]
    VALUED 17.8% ([111] prefix #% increased Rarity 6.6%, eleres up 6.0%, [110] suffix #% increased Rarity 5.2%)
    TOTAL+ 25.4% (es 419 -> 441-511)
    JUNK   56.8%  (both new mods junk)
...
NOT MODELLED: essences (Perfect + Crystallisation), Omen of Light, Exalt sequences over both slots, Vaal. ...
```

## Tested with
- Claude Code and the Claude desktop app on Windows 11, Python 3.13, Craft of Exile data for patch 1.0.0.5.2.
- Other agents (Codex CLI, Cursor, Gemini CLI, aider) and Linux / macOS **should** work - the skill is plain
  Markdown plus standard-library Python - but nobody has tried them yet. Reports are welcome.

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

### What a question costs
The scripts are free, but your agent's model is not: every question uses tokens from your plan or API budget.
In our Claude Code test runs one crafting question took **about 80 000 - 230 000 tokens and 1.5 - 18 minutes**
(a quick trade search plan at the low end, a full multi-path craft comparison with simulations at the high end).

### League
Prices and trade search use the current **softcore trade league** (picked automatically; not Standard, Hardcore,
SSF or Ruthless). Playing another league? Tell your agent, or pass `--league "<name>"` to `prices.py`, `trade.py`,
`sellcraft.py` and `availability.py`.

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

## Privacy: what goes where
- The scripts talk to three sites only: `beta.craftofexile.com` (mod data), `poe.ninja` (prices) and
  `www.pathofexile.com` (trade search). No login, no account, no API key, no telemetry, no other servers.
- Trade searches send the search filters (base, mods, numbers) - never your account name or your item text as is.
  Item text you paste stays on your computer.
- Everything is stored locally in `cache/`: downloaded data, prices, cached searches and `cache/trade/requests.log`
  (time, request type, HTTP status and rate-limit headers of every trade request, so you can see how many were
  sent and why a block happened).
- Your agent sends your conversation, including pasted items and script output, to its model provider, as for any
  other question you ask it.

## Limits (known, not hidden)
- Desecrated / bloodmarked mod weights are unpublished and treated as equal; Vaal outcomes use Craft of Exile's
  equal split.
- Prices are asking prices from poe.ninja and trade listings, not guaranteed sale prices.
- Game data is pinned to one patch (`cache/CURRENT`); after a patch run `availability.py` and refresh the data.
- The poe.ninja builds API is closed and is not used.

## Troubleshooting
| problem | what to do |
|---|---|
| HTTP 429 / "rate limited" from trade | you are blocked for up to **10 minutes**: wait, don't retry (GGG counts failed requests toward a stricter block). Check that no other script or browser tab is searching at the same time |
| a new patch or league is out | `py -I availability.py` (are all items still there?) and `py -I coe_data.py fetch` (new Craft of Exile data) |
| a currency or omen shows as `UNPRICED` | it doesn't trade in this league (or poe.ninja has no price yet); its cost is counted as 0 - check it before trusting a verdict |
| prices look stale | poe.ninja is cached 60 min; a failed refresh keeps the old prices and says `[prices] ...` |
| odd errors after an update, corrupt cache | delete the `cache/` folder; the next run downloads everything again |
| `python3` not found on Windows | use `py` (the Python launcher): `py -I script.py` |

## Repository layout
```
SKILL.md        what the agent reads first: rules, routing, which script answers which question
AGENTS.md       pointer to SKILL.md for agents that look for AGENTS.md
scripts/        the maths: Craft of Exile data, simulator, prices, trade search, item parser, sell check
references/     deeper rules the agent reads when needed (crafting methods, trade, workflows, sell check)
examples/       ready strategy comparisons to copy from
tests/          offline unit tests (no network)
evals/          behaviour tests for the agent: prompt, expected outcome, graders per case
docs/           developer notes (other PoE2 crafting tools)
```

## Reporting bugs
Open an [issue](https://github.com/ivzzROX/poe2_crafting_skill/issues) with:
- the item text (Ctrl+Alt+C in game) and what you asked, or the command you ran;
- the full output or error, the league and the game patch;
- which agent and model you used.

The skill tells the agent to report a wrong rule or a script bug as a **BUG REPORT** block (file and line,
evidence, proposed fix) instead of quietly working around it - if your agent prints one, paste it into the issue.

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
