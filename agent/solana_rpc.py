"""Solana mainnet RPC reader (stdlib only, read-only, no keys).

Uses the public endpoint by default; override with SOLANA_RPC_URL.
Fixture mode replays recorded responses from fixtures/solana_rpc.json.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "fixtures" / "solana_rpc.json"
DEFAULT_RPC = "https://api.mainnet-beta.solana.com"

# Well-known Solana mainnet mints the agent cross-checks onchain.
KNOWN_MINTS = {
    "usd-coin": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
    "tether": "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",
}


class SolanaRPCError(RuntimeError):
    pass


class SolanaRPC:
    def __init__(self, fixture_mode: bool = False, timeout: float = 20.0):
        self.fixture_mode = fixture_mode
        self.timeout = timeout
        self.url = os.environ.get("SOLANA_RPC_URL", DEFAULT_RPC)
        self._fixture = (json.loads(FIXTURE.read_text())
                         if fixture_mode else {})

    def _call(self, method: str, params: list | None = None):
        if self.fixture_mode:
            if method == "getTokenSupply":
                mint = (params or [""])[0]
                try:
                    return self._fixture["getTokenSupply"][mint]
                except KeyError as exc:
                    raise SolanaRPCError(
                        f"no fixture for getTokenSupply({mint})") from exc
            if method in self._fixture:
                return self._fixture[method]
            raise SolanaRPCError(f"no fixture for {method}")
        payload = json.dumps({"jsonrpc": "2.0", "id": 1,
                              "method": method,
                              "params": params or []}).encode()
        last_error = None
        for attempt in range(3):
            req = urllib.request.Request(
                self.url, data=payload,
                headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                break
            except (urllib.error.URLError, TimeoutError, ValueError,
                    OSError) as exc:
                last_error = exc
                time.sleep(1.5 * (attempt + 1))
        else:
            raise SolanaRPCError(f"RPC {method} failed: {last_error}")
        if "error" in body:
            raise SolanaRPCError(f"RPC {method} error: {body['error']}")
        return body["result"]

    def epoch_info(self) -> dict:
        return self._call("getEpochInfo")

    def slot(self) -> int:
        return int(self._call("getSlot"))

    def token_supply(self, mint: str) -> dict:
        result = self._call("getTokenSupply", [mint])
        # Live RPC wraps the value; fixture stores it unwrapped.
        return result.get("value", result)

    def network_snapshot(self) -> dict:
        """Epoch/slot context + onchain supply cross-checks for known mints."""
        epoch = self.epoch_info()
        supplies = {}
        for coin_id, mint in KNOWN_MINTS.items():
            try:
                supplies[coin_id] = {
                    "mint": mint,
                    "ui_amount": self.token_supply(mint).get("uiAmount"),
                }
            except SolanaRPCError:
                supplies[coin_id] = {"mint": mint, "ui_amount": None}
        progress = (epoch["slotIndex"] / epoch["slotsInEpoch"] * 100
                    if epoch.get("slotsInEpoch") else None)
        return {
            "epoch": epoch.get("epoch"),
            "absolute_slot": epoch.get("absoluteSlot"),
            "block_height": epoch.get("blockHeight"),
            "epoch_progress_pct": round(progress, 2) if progress else None,
            "transaction_count": epoch.get("transactionCount"),
            "onchain_supplies": supplies,
        }
