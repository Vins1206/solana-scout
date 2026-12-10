"""Deterministic analyst scoring for Solana-ecosystem tokens.

The agent scores every token 0-100 from CoinGecko market data with
documented weights (no LLM dependency — same input, same brief):

  momentum    35 pts  24h + 7d price change, squashed with tanh
  activity    25 pts  24h volume / market cap (turnover), log-scaled
  scale       20 pts  market-cap rank within the tracked set
  stability   20 pts  distance from ATH + inverse short-term volatility

Stablecoins are tagged and excluded from the momentum ranking (their
"momentum" is peg noise) but kept in the liquidity picture.
Anomaly rules flag price spikes, volume surges vs. market cap, and
sharp drawdowns so the brief can call them out explicitly.
"""

from __future__ import annotations

import math
import statistics

STABLECOIN_IDS = {"tether", "usd-coin", "usds", "dai", "ethena-usde",
                  "paypal-usd", "global-dollar", "usd1-wlfi",
                  "ondo-us-dollar-yield", "hashnote-usyc",
                  "blackrock-usd-institutional-digital-liquidity-fund",
                  "fdusd", "true-usd", "usdd", "frax"}

WEIGHTS = {"momentum": 35.0, "activity": 25.0, "scale": 20.0,
           "stability": 20.0}


def _num(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def is_stablecoin(row: dict) -> bool:
    if row.get("id") in STABLECOIN_IDS:
        return True
    # Peg heuristic: priced within 2% of $1 and a USD-flavoured symbol
    # (catches new USD stables before they are added to the set above).
    return (abs(_num(row.get("current_price")) - 1.0) < 0.02
            and "usd" in (row.get("symbol") or "").lower())


def score_token(row: dict, rank_in_set: int, set_size: int) -> dict:
    ch1 = _num(row.get("price_change_percentage_1h_in_currency"))
    ch24 = _num(row.get("price_change_percentage_24h_in_currency"))
    ch7 = _num(row.get("price_change_percentage_7d_in_currency"))
    mcap = _num(row.get("market_cap"))
    volume = _num(row.get("total_volume"))
    ath_ch = _num(row.get("ath_change_percentage"))

    # Momentum: 24h weighted double the 7d trend, tanh-squashed so a
    # +200% meme print cannot max the whole score on its own.
    momentum_raw = math.tanh((ch24 * 2 + ch7) / 40.0)          # -1..1
    momentum = WEIGHTS["momentum"] * (momentum_raw + 1) / 2

    # Activity: daily turnover; 10% of mcap traded = full marks.
    turnover = volume / mcap if mcap > 0 else 0.0
    activity = WEIGHTS["activity"] * min(1.0, math.log10(1 + turnover * 100) / 1.05)

    # Scale: linear by position in the tracked set.
    scale = WEIGHTS["scale"] * (1 - (rank_in_set - 1) / max(set_size, 1))

    # Stability: closer to ATH and calmer 1h tape scores higher.
    ath_part = max(0.0, 1 + ath_ch / 100.0)                     # 0 at -100%
    calm_part = max(0.0, 1 - min(abs(ch1), 10.0) / 10.0)
    stability = WEIGHTS["stability"] * (0.6 * ath_part + 0.4 * calm_part)

    total = momentum + activity + scale + stability
    return {
        "id": row.get("id"), "symbol": (row.get("symbol") or "").upper(),
        "name": row.get("name"),
        "price_usd": _num(row.get("current_price")),
        "market_cap_usd": mcap, "volume_24h_usd": volume,
        "change_1h_pct": round(ch1, 2), "change_24h_pct": round(ch24, 2),
        "change_7d_pct": round(ch7, 2),
        "turnover_pct": round(turnover * 100, 2),
        "ath_change_pct": round(ath_ch, 2),
        "stablecoin": is_stablecoin(row),
        "score": round(total, 1),
        "score_parts": {"momentum": round(momentum, 1),
                        "activity": round(activity, 1),
                        "scale": round(scale, 1),
                        "stability": round(stability, 1)},
    }


def detect_anomalies(scored: list[dict]) -> list[dict]:
    """Rule-based flags an analyst would circle in red."""
    flags = []
    turnovers = [s["turnover_pct"] for s in scored if not s["stablecoin"]]
    median_turnover = statistics.median(turnovers) if turnovers else 0.0
    for s in scored:
        if s["stablecoin"]:
            continue
        if s["change_24h_pct"] >= 15:
            flags.append({"token": s["symbol"], "kind": "price_spike",
                          "detail": f"+{s['change_24h_pct']}% in 24h"})
        if s["change_24h_pct"] <= -15:
            flags.append({"token": s["symbol"], "kind": "sharp_drawdown",
                          "detail": f"{s['change_24h_pct']}% in 24h"})
        if median_turnover and s["turnover_pct"] >= max(25.0, median_turnover * 5):
            flags.append({"token": s["symbol"], "kind": "volume_surge",
                          "detail": (f"turnover {s['turnover_pct']}% of mcap "
                                     f"(median {round(median_turnover, 2)}%)")})
        if abs(s["change_1h_pct"]) >= 5:
            flags.append({"token": s["symbol"], "kind": "hourly_volatility",
                          "detail": f"{s['change_1h_pct']}% in the last hour"})
    return flags


def rank_tokens(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Score + sort. Returns (ranked non-stablecoins, stablecoins)."""
    scored = [score_token(r, i + 1, len(rows)) for i, r in enumerate(rows)]
    ranked = sorted((s for s in scored if not s["stablecoin"]),
                    key=lambda s: s["score"], reverse=True)
    stables = [s for s in scored if s["stablecoin"]]
    for i, s in enumerate(ranked, 1):
        s["agent_rank"] = i
    return ranked, stables
