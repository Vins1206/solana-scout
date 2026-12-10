# Solana Scout — AI Research Agent for Solana Tokens

An autonomous research/monitoring agent that tracks the Solana ecosystem,
scores every major token like an analyst would, flags anomalies, and
publishes a structured research brief — powered by **CoinGecko market
data** and **Solana mainnet onchain reads**.

Built for the Superteam Earn **Long Tail: AI Agents with Coingecko Data**
hackathon track. Pure Python 3.12 standard library — zero dependencies,
runs anywhere Python does.

> Market data by [CoinGecko](https://www.coingecko.com). Every brief,
> table, and JSON payload the agent emits carries this attribution.

## What it does

1. **Fetches** the top Solana-ecosystem tokens from the CoinGecko API
   (`/coins/markets?category=solana-ecosystem`, 1h/24h/7d changes).
2. **Reads Solana onchain state** via JSON-RPC: epoch/slot/block height,
   lifetime transaction count, and live token supply for major mints
   (USDC `EPjFWdd5…`, USDT `Es9vMFr…`) — read-only, no keys, no signing.
3. **Scores** each token 0–100 with documented, deterministic weights:
   momentum 35 (24h+7d, tanh-squashed), activity 25 (volume/market-cap
   turnover), scale 20 (rank in set), stability 20 (distance from ATH +
   hourly calm). Stablecoins are tagged and excluded from the momentum
   ranking. Same input → same brief; no LLM API dependency.
4. **Detects anomalies**: 24h price spikes (≥ +15%), sharp drawdowns
   (≤ −15%), volume surges (turnover ≥ 25% of mcap or 5× the median),
   hourly volatility (≥ 5%/h).
5. **Publishes** an analyst-style brief (markdown + JSON): market
   overview, signals, rankings table, anomaly flags, Solana onchain
   context, risks & caveats.

## Architecture

```
main.py                  CLI: brief | watch | token
agent/coingecko.py       CoinGecko client: cache TTL, 429/5xx backoff,
                         optional API key, recorded-fixture mode
agent/solana_rpc.py      Solana JSON-RPC reader (epoch, slot, supply)
agent/scoring.py         Deterministic scoring + anomaly rules
agent/brief.py           Brief assembly, markdown/JSON rendering
fixtures/                Recorded CoinGecko + RPC responses (offline demo)
examples/sample-brief.md Sample output generated from fixtures
tests/test_agent.py      11 offline unit tests (stdlib unittest)
```

## Setup

Requires Python 3.12+. No packages to install.

```bash
git clone <this-repo>
cd solana-scout
cp .env.example .env   # optional; defaults work with no key
```

### Environment

| Variable | Required | Purpose |
|----------|----------|---------|
| `COINGECKO_API_KEY` | No | Analyst/Demo (or Pro) key for higher rate limits. Sent as `x-cg-demo-api-key` (or `x-cg-pro-api-key`). Never commit a real key — `.env` is gitignored. |
| `COINGECKO_API_PLAN` | No | `demo` (default) or `pro`. |
| `SOLANA_RPC_URL` | No | Override the public RPC endpoint (default `https://api.mainnet-beta.solana.com`). |

See `.env.example` for placeholders. The agent runs fine on CoinGecko's
free public tier; responses are disk-cached (120 s TTL) and HTTP 429/5xx
responses are retried with exponential backoff honoring `Retry-After`.

## Usage / demo

```bash
# Live research brief (markdown)
python3 main.py brief

# Offline deterministic demo from recorded fixtures (no network)
python3 main.py brief --fixture

# Structured JSON for downstream agents/pipelines
python3 main.py brief --json --out brief.json

# Monitor: repeat briefs, print only NEW anomaly flags
python3 main.py watch --interval 300

# Single-token deep dive (CoinGecko id)
python3 main.py token solana
python3 main.py token jupiter-exchange-solana

# Tests (fully offline)
python3 -m unittest discover -s tests -v
```

## How CoinGecko is used

CoinGecko is the agent's core market-data source — scoring, ranking,
anomaly detection, and every number in the brief derive from it:

- `GET /coins/markets?category=solana-ecosystem&price_change_percentage=1h,24h,7d`
  — the tracked universe with price, market cap, volume, and momentum.
- `GET /coins/{id}` — single-token deep dives outside the tracked set.
- Optional key support for Analyst access claimed during the hackathon;
  attribution ("Market data by CoinGecko") is emitted in every output.

## How Solana is used

Meaningful, live onchain reads on every run (not a logo in the README):

- `getEpochInfo` / `getSlot` — network epoch, slot, block height, and
  lifetime transaction count frame the brief's market context.
- `getTokenSupply` — real onchain supply of the USDC and USDT mints on
  Solana, cross-checked against CoinGecko's reported figures so the
  agent can spot supply/peg inconsistencies a pure price feed misses.
- Read-only by design: no private keys, no signing, no transactions.

## Sample output

From `examples/sample-brief.md` (fixture snapshot, 2026-12-10):

```markdown
## Signals
- Top agent score: SOL (60.5/100) — 24h -4.33%, turnover 9.32% of market cap.
- Breadth: 0/5 tracked non-stablecoin tokens green over 24h.

## Agent rankings (score 0–100)
| # | Token | Price | 24h | 7d | Turnover | Score |
| 1 | SOL (Solana) | $59.39 | -4.33% | -12.77% | 9.32% | 60.5 |
| 2 | PAXG (PAX Gold) | $3.7K | -1.16% | -0.34% | 9.95% | 58.3 |
...

## Solana onchain context
- Epoch 1110 (82.63% through), slot 479,876,962, block height 457,884,809
- usd-coin onchain supply (mint `EPjFWdd5…`): 7,945,331,868
```

## Roadmap

- Webhook/Telegram alerts from `watch` mode on new anomaly flags.
- Per-token onchain holder/liquidity checks via `getTokenLargestAccounts`.
- Historical score journaling to backtest signal quality.

## License

MIT — see `LICENSE`. Market data by CoinGecko; not financial advice.
