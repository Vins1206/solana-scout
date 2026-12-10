"""Research-brief rendering: structured JSON + analyst-style markdown.

Every brief carries CoinGecko attribution (required wherever their
data is shown) and a Solana onchain context block from mainnet RPC.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from . import ATTRIBUTION
from .scoring import WEIGHTS, detect_anomalies, rank_tokens


def _usd(value: float) -> str:
    if value >= 1e9:
        return f"${value / 1e9:.2f}B"
    if value >= 1e6:
        return f"${value / 1e6:.1f}M"
    if value >= 1e3:
        return f"${value / 1e3:.1f}K"
    return f"${value:,.2f}"


def build_brief(markets: list[dict], network: dict | None,
                source: str) -> dict:
    ranked, stables = rank_tokens(markets)
    anomalies = detect_anomalies(ranked + stables)
    total_mcap = sum(s["market_cap_usd"] for s in ranked + stables)
    total_volume = sum(s["volume_24h_usd"] for s in ranked + stables)
    breadth_up = sum(1 for s in ranked if s["change_24h_pct"] > 0)
    sol = next((s for s in ranked if s["id"] == "solana"), None)

    signals = []
    if ranked:
        top = ranked[0]
        signals.append(
            f"Top agent score: {top['symbol']} ({top['score']}/100) — "
            f"24h {top['change_24h_pct']:+.2f}%, turnover "
            f"{top['turnover_pct']}% of market cap.")
    if sol:
        signals.append(
            f"SOL anchor: {_usd(sol['price_usd'])}, 24h "
            f"{sol['change_24h_pct']:+.2f}%, 7d {sol['change_7d_pct']:+.2f}%, "
            f"score {sol['score']}/100 (rank #{sol['agent_rank']}).")
    if ranked:
        signals.append(
            f"Breadth: {breadth_up}/{len(ranked)} tracked non-stablecoin "
            f"tokens green over 24h.")
    if anomalies:
        signals.append(
            f"{len(anomalies)} anomaly flag(s) need a human look: "
            + ", ".join(f"{a['token']} {a['kind']}" for a in anomalies[:5]))

    risks = [
        "Scores are deterministic heuristics on CoinGecko aggregates, "
        "not financial advice; thin-liquidity tokens can gap.",
        "Turnover can be inflated by wash trading on some venues; "
        "cross-check onchain before acting.",
    ]
    if source == "fixture":
        risks.append("Fixture mode: recorded snapshot, not live prices.")

    return {
        "agent": "solana-scout",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "data_source": source,
        "attribution": ATTRIBUTION,
        "scoring_weights": WEIGHTS,
        "market_overview": {
            "tracked_tokens": len(ranked) + len(stables),
            "total_market_cap_usd": total_mcap,
            "total_volume_24h_usd": total_volume,
            "breadth_up_24h": breadth_up,
        },
        "solana_network": network,
        "signals": signals,
        "anomalies": anomalies,
        "risks": risks,
        "rankings": ranked,
        "stablecoins": stables,
    }


def render_markdown(brief: dict) -> str:
    ov = brief["market_overview"]
    lines = [
        "# Solana Scout — Research Brief",
        "",
        f"Generated: {brief['generated_at']} · Source: {brief['data_source']}",
        f"_{brief['attribution']}. Onchain context: Solana mainnet RPC._",
        "",
        "## Market overview",
        f"- Tracked Solana-ecosystem tokens: {ov['tracked_tokens']}",
        f"- Combined market cap: {_usd(ov['total_market_cap_usd'])}",
        f"- Combined 24h volume: {_usd(ov['total_volume_24h_usd'])}",
        f"- Breadth (24h green): {ov['breadth_up_24h']} tokens",
        "",
        "## Signals",
    ]
    lines += [f"- {s}" for s in brief["signals"]] or ["- No strong signals."]
    lines += ["", "## Agent rankings (score 0–100)"]
    lines += ["| # | Token | Price | 24h | 7d | Turnover | Score |",
              "|---|-------|-------|-----|----|----------|-------|"]
    for s in brief["rankings"]:
        lines.append(
            f"| {s['agent_rank']} | {s['symbol']} ({s['name']}) | "
            f"{_usd(s['price_usd'])} | {s['change_24h_pct']:+.2f}% | "
            f"{s['change_7d_pct']:+.2f}% | {s['turnover_pct']}% | "
            f"{s['score']} |")
    lines += ["", "## Anomalies"]
    if brief["anomalies"]:
        lines += [f"- **{a['token']}** `{a['kind']}` — {a['detail']}"
                  for a in brief["anomalies"]]
    else:
        lines.append("- None detected in the tracked set.")
    net = brief.get("solana_network")
    lines += ["", "## Solana onchain context"]
    if net:
        lines += [
            f"- Epoch {net['epoch']} ({net['epoch_progress_pct']}% through), "
            f"slot {net['absolute_slot']:,}, block height "
            f"{net['block_height']:,}",
            f"- Lifetime transactions: {net['transaction_count']:,}",
        ]
        for coin_id, info in net["onchain_supplies"].items():
            amount = info["ui_amount"]
            shown = f"{amount:,.0f}" if amount else "unavailable"
            lines.append(
                f"- {coin_id} onchain supply (mint `{info['mint']}`): {shown}")
    else:
        lines.append("- RPC unavailable this run; market data only.")
    lines += ["", "## Risks & caveats"]
    lines += [f"- {r}" for r in brief["risks"]]
    lines += ["", "---",
              f"Scoring weights: {json.dumps(brief['scoring_weights'])}. "
              f"{brief['attribution']}."]
    return "\n".join(lines) + "\n"
