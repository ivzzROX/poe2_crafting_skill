# Trade API: limits, cache, plan mode, errors

Everything here is handled by `scripts/trade.py`; this file explains what it does, so you can tell the user what a
run costs and what went wrong. Reach trade only through the scripts.

## Cost of a run
- A search returns up to 100 listing ids; listings are then fetched 10 per request. So one search with `limit=30`
  is 1 search + 3 fetches = 4 requests, about 1 minute (requests go at least 15 s apart).
- **Plan mode**: `POE2_TRADE_PLAN=1` (any script) or `trade.py --plan` sends nothing; cached searches are still
  used, and at exit it prints `a real run would send up to N searches + M fetches = K requests, about T min`.
  Tell the user K and T before the real run and wait for their OK.
- Every run prints at exit `[trade] network requests: S searches + F fetches + D data; answered from cache: C;
  waited W s` - what it really sent. Repeat it to the user.
- `craft.Session.market_ladder` prints its own estimate and refuses to start above `max_requests` (24 by
  default): raise it only after the user agreed to that number.

## Cache (`cache/trade/`)
- A search is cached 30 minutes (`SEARCH_TTL`), keyed by league + query (not by how many listings were asked):
  the same query with a bigger `limit` fetches only the missing listings, if the search is under 5 minutes old
  (`EXTEND_TTL`, the query id may expire later); after that a bigger `limit` means a new search.
- Listings that were sold or delisted between search and fetch are remembered as gone and not fetched again.
- `ttl=0` (CLI `--fresh`) searches again. `cache_only=True` never touches the network.
- Reference data (leagues, stat ids, static items) is cached 24 h (plan mode uses it at any age).
- Cached searches older than 7 days are deleted automatically.

## Limits (why requests are slow)
- **One process at a time**: the first request of a process takes `cache/trade/trade.lock` until it exits (the OS
  frees it if the process dies). A second trade script stops at once with `TradeBusy`, naming the holder.
- **Announced limits**: the server sends `X-Rate-Limit-<scope>` rules (Dec 2026: search 5/10 s, 15/60 s,
  30/300 s; fetch 12/4 s, 16/12 s, 50/300 s); the limiter (`RateLimiter`, state in `cache/trade/ratelimit.json`,
  shared by all runs) spaces requests by the windows up to 5 minutes and waits when two requests from a limit.
- **Undeclared limit**: on 2026-12-20 a 429 came **without rate-limit headers** (Retry-After 600, error code 3)
  after 20 trade requests in 2.5 minutes with every announced rule far from its limit - and again at a steady
  10 s gap. It counts searches and fetches together. Hence all trade requests (search, fetch, data) keep at
  least **15 s** apart (`RateLimiter.TRADE_GAP`, the user's choice) and such a 429 locks all of them for 600 s.
- **Refused requests count**: GGG counts 4xx answers (429, 400, 401) against an invalid-request threshold. Don't
  repeat a refused query; HEAD requests get 401 - never use them.
- Every request is logged with its rate-limit headers in `cache/trade/requests.log`: read it after a 429.

## Query complexity (logged out)
Max 3 'count' stat groups, and **stat filters + stat groups ≤ 14**, "and" groups, empty-affix filters and
equipment filters (es / pdps ...) included - fitted to probes, HTTP 400 "Query is too complex".
Requirements are searched on `explicit.*` ids only: that filter also finds fractured and desecrated mods
(checked 2026-12-20), so one filter per stat. `trade.fit_query_limits` narrows bigger queries automatically
(extra requirements become explicit-only "and" filters - never the first one, so pass the most important
requirement first) and reports it as "narrowed for the logged-out trade limit". A mod with no trade
stat id is reported as "not searched, checked on the listings only". Logged in on the website the limit is
higher: for a very specific item, suggest the user checks it there.

## Searching (what the filters mean)
- `open_prefix=n` / `open_suffix=n` = at least n open (int only). "Side full" can't be searched (the pseudo stat
  is absent at 0 open): search without the filter and keep `li["item"].open(PREFIX) == 0`.
- Totals: `equipment={"es": 377}` / `{"pdps": {"min": 300}}` - trade normalises es / ar / ev / pdps to 20%
  quality with runes included (`shown × 1.2 / (1 + q)` for q < 20; checked on 17 listings); `s.totals_q20(item)`
  gives the same number from pasted text. Resistance totals: `equipment={"eleres": 36}` / `{"chaosres": 20}`
  become trade's pseudo stats "total Elemental Resistance" / "total Chaos Resistance".
- Fractured / desecrated mods need no separate filter: the explicit filter finds them (checked 2026-12-20).
- Listings are rebuilt as simulator items (`li["item"]`, tiers matched by affix name + level); `li["rarity"]`
  keeps the listing's own word - skip "Unique" when crafting on or comparing listings (`craft.Session` does).

## Error → what to do
| you see | meaning | do |
|---|---|---|
| `TradeBusy: another script is using the trade API (pid ...)` | a trade script is running | wait for it to finish, then run; never in parallel |
| `rate limited (HTTP 429), locked out for 600s (no rate-limit headers)` | the undeclared limit | don't retry: the script waits it out; tell the user; analyse from the cache meanwhile |
| `rate limited (HTTP 429)` with headers | an announced rule | the script waits; check `requests.log` if it repeats |
| `HTTP 400 ... Query is too complex` | complexity limit | fewer requirements (keep the important one first); don't resend the same query |
| `HTTP 401` | something forbidden was sent (e.g. HEAD) | stop and report it as a bug |
| `plan mode: trade data '...' is not cached yet` | plan needs reference data | one `/data` request is needed: ask the user |
| `[prices] poe.ninja unreachable ...; using cached prices from N h ago` | prices are old | say how old in the answer |
