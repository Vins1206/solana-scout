#!/usr/bin/env python3
"""Solana Scout CLI — AI research/monitoring agent for Solana tokens.

Market data: CoinGecko API (https://www.coingecko.com).
Onchain data: Solana mainnet RPC (read-only, no keys).

Examples:
  python3 main.py brief                  # live research brief (markdown)
  python3 main.py brief --fixture        # offline recorded snapshot
  python3 main.py brief --json           # structured JSON
  python3 main.py watch --interval 300   # repeat briefs, flag changes
  python3 main.py token solana           # single-token deep dive
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from agent import ATTRIBUTION
from agent.brief import build_brief, render_markdown
from agent.coingecko import CoinGeckoClient, CoinGeckoError
from agent.scoring import score_token
from agent.solana_rpc import SolanaRPC, SolanaRPCError


def _clients(args) -> tuple[CoinGeckoClient, SolanaRPC]:
    return (CoinGeckoClient(fixture_mode=args.fixture),
            SolanaRPC(fixture_mode=args.fixture))


def _make_brief(args) -> dict:
    cg, rpc = _clients(args)
    markets = cg.solana_ecosystem_markets(per_page=args.top)
    try:
        network = rpc.network_snapshot()
    except SolanaRPCError as exc:
        print(f"warning: Solana RPC unavailable ({exc})", file=sys.stderr)
        network = None
    return build_brief(markets, network,
                       source="fixture" if args.fixture else "live")


def cmd_brief(args) -> int:
    brief = _make_brief(args)
    if args.json:
        print(json.dumps(brief, indent=2))
    else:
        print(render_markdown(brief))
    if args.out:
        with open(args.out, "w") as fh:
            fh.write(json.dumps(brief, indent=2) if args.json
                     else render_markdown(brief))
        print(f"wrote {args.out}", file=sys.stderr)
    return 0


def cmd_watch(args) -> int:
    seen_anomalies: set[str] = set()
    rounds = 0
    while True:
        rounds += 1
        brief = _make_brief(args)
        top = brief["rankings"][0] if brief["rankings"] else None
        print(f"[{brief['generated_at']}] round {rounds} · "
              f"top: {top['symbol']} {top['score']}/100 · "
              f"anomalies: {len(brief['anomalies'])} · {ATTRIBUTION}",
              flush=True)
        for flag in brief["anomalies"]:
            key = f"{flag['token']}:{flag['kind']}"
            if key not in seen_anomalies:
                seen_anomalies.add(key)
                print(f"  NEW FLAG {flag['token']} {flag['kind']} — "
                      f"{flag['detail']}", flush=True)
        if args.rounds and rounds >= args.rounds:
            return 0
        time.sleep(args.interval)


def cmd_token(args) -> int:
    cg, rpc = _clients(args)
    markets = cg.solana_ecosystem_markets(per_page=100)
    row = next((r for r in markets if r["id"] == args.coin_id), None)
    if row is None:
        detail = cg.coin(args.coin_id)
        md = detail.get("market_data", {})
        print(json.dumps({
            "id": detail["id"], "symbol": detail["symbol"].upper(),
            "name": detail["name"],
            "price_usd": md.get("current_price", {}).get("usd"),
            "market_cap_usd": md.get("market_cap", {}).get("usd"),
            "volume_24h_usd": md.get("total_volume", {}).get("usd"),
            "change_24h_pct": md.get("price_change_percentage_24h"),
            "attribution": ATTRIBUTION,
        }, indent=2))
        return 0
    rank = markets.index(row) + 1
    scored = score_token(row, rank, len(markets))
    scored["attribution"] = ATTRIBUTION
    try:
        scored["solana_network"] = rpc.network_snapshot()
    except SolanaRPCError:
        scored["solana_network"] = None
    print(json.dumps(scored, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="solana-scout",
        description="AI research/monitoring agent for Solana tokens. "
                    "Market data by CoinGecko; onchain reads via Solana RPC.")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--fixture", action="store_true",
                        help="offline mode: replay recorded API fixtures")
    common.add_argument("--top", type=int, default=25,
                        help="how many ecosystem tokens to track (default 25)")
    sub = parser.add_subparsers(dest="command", required=True)

    p_brief = sub.add_parser("brief", parents=[common],
                             help="produce a research brief")
    p_brief.add_argument("--json", action="store_true",
                         help="emit structured JSON instead of markdown")
    p_brief.add_argument("--out", help="also write the brief to this file")
    p_brief.set_defaults(func=cmd_brief)

    p_watch = sub.add_parser("watch", parents=[common],
                             help="monitor repeatedly, flag new anomalies")
    p_watch.add_argument("--interval", type=int, default=300,
                         help="seconds between rounds (default 300)")
    p_watch.add_argument("--rounds", type=int, default=0,
                         help="stop after N rounds (default: forever)")
    p_watch.set_defaults(func=cmd_watch)

    p_token = sub.add_parser("token", parents=[common],
                             help="deep-dive one CoinGecko coin id")
    p_token.add_argument("coin_id", help="e.g. solana, jupiter-exchange-solana")
    p_token.set_defaults(func=cmd_token)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except CoinGeckoError as exc:
        print(f"error: {exc}", file=sys.stderr)
        print("hint: retry later (rate limit) or use --fixture for the "
              "offline snapshot.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
