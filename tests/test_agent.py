"""Offline unit tests: scoring, anomalies, fixture parsing, brief shape.

Run: python3 -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.brief import build_brief, render_markdown
from agent.coingecko import CoinGeckoClient
from agent.scoring import (WEIGHTS, detect_anomalies, is_stablecoin,
                           rank_tokens, score_token)
from agent.solana_rpc import SolanaRPC


def row(**over):
    base = {"id": "solana", "symbol": "sol", "name": "Solana",
            "current_price": 100.0, "market_cap": 5e10,
            "total_volume": 2e9,
            "price_change_percentage_1h_in_currency": 0.5,
            "price_change_percentage_24h_in_currency": 4.0,
            "price_change_percentage_7d_in_currency": 10.0,
            "ath_change_percentage": -60.0}
    base.update(over)
    return base


class ScoringTests(unittest.TestCase):
    def test_weights_sum_to_100(self):
        self.assertEqual(sum(WEIGHTS.values()), 100.0)

    def test_score_in_range_and_parts_sum(self):
        s = score_token(row(), 1, 25)
        self.assertTrue(0 <= s["score"] <= 100)
        self.assertAlmostEqual(sum(s["score_parts"].values()),
                               s["score"], delta=0.3)

    def test_bullish_beats_bearish(self):
        bull = score_token(row(
            price_change_percentage_24h_in_currency=20,
            price_change_percentage_7d_in_currency=40), 5, 25)
        bear = score_token(row(
            price_change_percentage_24h_in_currency=-20,
            price_change_percentage_7d_in_currency=-40), 5, 25)
        self.assertGreater(bull["score"], bear["score"])

    def test_momentum_squash_caps_meme_spike(self):
        spike = score_token(row(
            price_change_percentage_24h_in_currency=500,
            price_change_percentage_7d_in_currency=900), 25, 25)
        self.assertLessEqual(spike["score_parts"]["momentum"], 35.0)

    def test_stablecoin_detection(self):
        self.assertTrue(is_stablecoin(row(id="usd-coin", symbol="usdc",
                                          current_price=1.0)))
        self.assertFalse(is_stablecoin(row()))

    def test_ranking_excludes_stables_and_sorts(self):
        rows = [row(id="usd-coin", symbol="usdc", current_price=1.0),
                row(),
                row(id="jup", symbol="jup", name="Jupiter",
                    price_change_percentage_24h_in_currency=25,
                    price_change_percentage_7d_in_currency=30)]
        ranked, stables = rank_tokens(rows)
        self.assertEqual([s["id"] for s in stables], ["usd-coin"])
        self.assertEqual(ranked[0]["agent_rank"], 1)
        self.assertGreaterEqual(ranked[0]["score"], ranked[1]["score"])


class AnomalyTests(unittest.TestCase):
    def test_flags_spike_drawdown_and_surge(self):
        rows = [row(id="a", symbol="aaa",
                    price_change_percentage_24h_in_currency=30),
                row(id="b", symbol="bbb",
                    price_change_percentage_24h_in_currency=-25),
                row(id="c", symbol="ccc", total_volume=4e10),
                row(id="d", symbol="ddd")]
        ranked, stables = rank_tokens(rows)
        kinds = {(f["token"], f["kind"])
                 for f in detect_anomalies(ranked + stables)}
        self.assertIn(("AAA", "price_spike"), kinds)
        self.assertIn(("BBB", "sharp_drawdown"), kinds)
        self.assertIn(("CCC", "volume_surge"), kinds)

    def test_calm_market_no_flags(self):
        ranked, stables = rank_tokens([row(), row(id="x", symbol="xxx")])
        self.assertEqual(detect_anomalies(ranked + stables), [])


class FixtureTests(unittest.TestCase):
    def test_coingecko_fixture_parses(self):
        markets = CoinGeckoClient(fixture_mode=True) \
            .solana_ecosystem_markets(per_page=15)
        self.assertEqual(len(markets), 15)
        self.assertTrue(all("current_price" in m for m in markets))
        self.assertIn("solana", {m["id"] for m in markets})

    def test_solana_fixture_snapshot(self):
        snap = SolanaRPC(fixture_mode=True).network_snapshot()
        self.assertEqual(snap["epoch"], 1110)
        self.assertGreater(snap["onchain_supplies"]["usd-coin"]["ui_amount"], 0)

    def test_brief_shape_and_attribution(self):
        markets = CoinGeckoClient(fixture_mode=True) \
            .solana_ecosystem_markets(per_page=15)
        network = SolanaRPC(fixture_mode=True).network_snapshot()
        brief = build_brief(markets, network, source="fixture")
        self.assertIn("CoinGecko", brief["attribution"])
        self.assertTrue(brief["rankings"])
        self.assertTrue(brief["signals"])
        md = render_markdown(brief)
        self.assertIn("CoinGecko", md)
        self.assertIn("Solana onchain context", md)
        self.assertIn("Agent rankings", md)


if __name__ == "__main__":
    unittest.main()
