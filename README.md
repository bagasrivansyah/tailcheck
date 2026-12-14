# 🦎 TailCheck — grounded due diligence for Solana long-tail tokens

**An AI-agent-style research tool that answers one question before you touch a
Solana long-tail token: what do the data actually say?**

Give TailCheck a ticker, a name, or a Solana mint address. It pulls live
**CoinGecko API** market data, cross-checks the token **onchain via Solana
mainnet RPC** (supply, mint/freeze authority, holder concentration), and
writes a due-diligence memo with a transparent 0–100 risk score. Every flag
shows the rule, the observed value and the points — and every memo ends with
the exact list of API/RPC calls that produced its numbers. Nothing is
invented; a failed source is reported as unavailable, never filled in.

TailCheck never trades, never holds keys and never moves funds. Research only.

Built from scratch during the **Superteam × CoinGecko Long Tail hackathon**
(1–15 Dec 2026), AI Agents track. A note on access: the complimentary Analyst
key claim closed on 12 Dec, before we joined on 14 Dec — so TailCheck is
built to run on the **free CoinGecko Demo key or even the keyless public
API**, and upgrades automatically if a paid key is provided.

![TailCheck memo for BONK](docs/screenshot-memo.png)
![TailCheck scout](docs/screenshot-scout.png)

## Quick start (Python 3.10+, zero dependencies)

```bash
git clone https://github.com/bagasrivansyah/tailcheck
cd tailcheck

# Works immediately on the keyless CoinGecko public API:
python3 -m tailcheck check JUP
python3 -m tailcheck check bonk
python3 -m tailcheck check DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263   # mint lookup
python3 -m tailcheck scout --limit 10
python3 -m tailcheck trending

# Web dashboard + JSON API:
python3 -m tailcheck serve --port 8765
#   http://127.0.0.1:8765/?q=bonk
#   http://127.0.0.1:8765/api/check?q=JUP
#   http://127.0.0.1:8765/api/scout

# Machine-readable memo (for agents / bots):
python3 -m tailcheck check JUP --json

# Tests (offline):
python3 tests/test_tailcheck.py
```

### Optional: free CoinGecko Demo key (recommended)

Keyless access is IP rate-limited (~5 calls/min shared). A free Demo key
(no credit card, 10,000 calls/month) makes demos smooth:

```bash
export COINGECKO_API_KEY=your-demo-key     # header x-cg-demo-api-key
# Paid Analyst/Lite/Pro keys: also set COINGECKO_PRO=1
export SOLANA_RPC_URL=https://api.mainnet-beta.solana.com   # or your own RPC
```

See `.env.example`. **Never commit a real key** — `.env` is git-ignored.

## Sample output (live, 14 Dec 2026)

Full files: [`docs/sample-memo-bonk.txt`](docs/sample-memo-bonk.txt),
[`docs/sample-scout.txt`](docs/sample-scout.txt).

```text
TAILCHECK MEMO — Bonk (BONK)
Price $1.87e-06 · Market cap $164.52M (rank 158) · 24h volume $12.95M
Onchain supply 87994253395955.2 (decimals 5) · slot 481472060
Mint authority: renounced · Freeze authority: renounced

RISK SCORE 6/100 — LOWER RISK for a long-tail token
🟢 Healthy turnover vs market cap [vol/mcap = 7.9%] (+0)
🟠 More than 95% below all-time high [-96.8%] (+6)
🟢 Mint authority renounced [none] (+0)
🟢 Freeze authority renounced [none] (+0)

Sources: CoinGecko GET /search, /coins/bonk, /coins/markets ·
Solana RPC getTokenSupply, getAccountInfo, getSlot, …
```

## How CoinGecko API is used

CoinGecko is the core market-data engine; without it there is no memo.

| Endpoint | What it drives |
|---|---|
| `GET /search` | Resolve ticker/name → coin id (exact-symbol match first) |
| `GET /coins/{id}` | Solana mint (`platforms.solana`), categories, links, sentiment |
| `GET /coins/markets` (ids, sparkline, 1h/24h/7d/30d) | Price, market cap, rank, volume, ATH, supply, 7-day sparkline chart |
| `GET /coins/markets?category=solana-ecosystem` | Scout screen of the Solana long tail |
| `GET /search/trending` | Trending list |

Access modes, in order: paid key (`pro-api.coingecko.com`,
`x-cg-pro-api-key`) → free Demo key (`x-cg-demo-api-key`) → keyless public
API. Responses are cached on disk for 10 minutes so repeat demos don't burn
quota. Market data is attributed to CoinGecko in the CLI, the dashboard and
every memo, per the CoinGecko attribution guide.

## How Solana is used

Solana mainnet is the onchain source of truth that market data alone can't
give you. For the token's mint (from CoinGecko `platforms.solana`, or given
directly), TailCheck calls read-only JSON-RPC:

| RPC method | What it proves |
|---|---|
| `getAccountInfo` (jsonParsed) | Mint authority & freeze authority still active or renounced |
| `getTokenSupply` | Real onchain supply + decimals |
| `getTokenLargestAccounts` | Holder concentration (top-1 / top-10 share) |
| `getSignaturesForAddress` | Recent onchain activity sample |
| `getSlot` | Freshness stamp of the onchain read |

Each call stands alone: if the public RPC rate-limits one method (it does —
`getTokenLargestAccounts` returned HTTP 429 during our own testing), the memo
keeps the facts the other calls returned and says plainly which source was
unavailable. No wallet connection, no signing, no funds — by design.

## The risk score (transparent rule table)

Points add up to 100. Rules include: volume/market-cap illiquidity (+25),
market cap under $1M (+20), active mint authority (+25), active freeze
authority (+20), largest holder over 30% (+20), top-10 over 60% (+10),
24h move over 40% (+10), >95% below ATH (+6), unranked (+8), no Solana mint
listed (+5). Verdict bands: ≥55 high, ≥30 elevated, ≥12 moderate, else lower
risk *for a long-tail token*. It is a screening aid, not financial advice.

## Project layout

```text
tailcheck/
  sources.py   CoinGecko client (keyless/Demo/Pro) + Solana RPC + disk cache
  agent.py     Resolution, scoring rules, memo builder, scout, trending
  cli.py       check / scout / trending / serve
  web.py       Stdlib web dashboard + JSON API (sparkline SVG, no build step)
tests/         Offline unit tests for scoring + mint parsing
docs/          Screenshots + live sample outputs
```

## Limitations (honest)

- Keyless CoinGecko and the public Solana RPC are rate-limited; the cache and
  back-off help, a free Demo key + own RPC endpoint remove most friction.
- Holder concentration needs `getTokenLargestAccounts`, which public RPCs
  throttle hardest; the memo reports it as unavailable instead of guessing.
- The score screens for structural red flags. It cannot see team quality,
  unlock schedules, or off-chain fraud. Always do your own research.

## License

MIT. Market data by [CoinGecko](https://www.coingecko.com).
