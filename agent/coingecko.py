"""CoinGecko API client (stdlib only).

- Free public tier works with no key for the endpoints used here.
- Optional Analyst/Demo key via COINGECKO_API_KEY env var
  (sent as x-cg-demo-api-key, or x-cg-pro-api-key when
  COINGECKO_API_PLAN=pro).
- Disk cache with TTL + exponential backoff on HTTP 429/5xx.
- Fixture mode: reads recorded responses from fixtures/ so the
  demo and tests run fully offline and deterministically.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_DIR = ROOT / "fixtures"
CACHE_DIR = ROOT / ".cache"

PUBLIC_BASE = "https://api.coingecko.com/api/v3"
PRO_BASE = "https://pro-api.coingecko.com/api/v3"


class CoinGeckoError(RuntimeError):
    pass


class CoinGeckoClient:
    def __init__(self, fixture_mode: bool = False, cache_ttl: int = 120,
                 timeout: float = 20.0, max_retries: int = 4):
        self.fixture_mode = fixture_mode
        self.cache_ttl = cache_ttl
        self.timeout = timeout
        self.max_retries = max_retries
        self.api_key = os.environ.get("COINGECKO_API_KEY", "").strip()
        self.plan = os.environ.get("COINGECKO_API_PLAN", "demo").strip().lower()
        self.base = PRO_BASE if (self.api_key and self.plan == "pro") else PUBLIC_BASE
        self.requests_made = 0
        self.cache_hits = 0

    # -- internals -----------------------------------------------------
    def _headers(self) -> dict:
        h = {"Accept": "application/json",
             "User-Agent": "solana-scout/1.0 (Superteam Long Tail hackathon)"}
        if self.api_key:
            header = "x-cg-pro-api-key" if self.plan == "pro" else "x-cg-demo-api-key"
            h[header] = self.api_key
        return h

    def _cache_path(self, url: str) -> Path:
        digest = hashlib.sha256(url.encode()).hexdigest()[:24]
        return CACHE_DIR / f"cg_{digest}.json"

    def _read_cache(self, url: str):
        path = self._cache_path(url)
        try:
            blob = json.loads(path.read_text())
        except (OSError, ValueError):
            return None
        if time.time() - blob.get("fetched_at", 0) <= self.cache_ttl:
            self.cache_hits += 1
            return blob["data"]
        return None

    def _write_cache(self, url: str, data) -> None:
        try:
            CACHE_DIR.mkdir(exist_ok=True)
            self._cache_path(url).write_text(
                json.dumps({"fetched_at": time.time(), "data": data}))
        except OSError:
            pass  # cache is best-effort

    def _get(self, path: str, params: dict):
        url = f"{self.base}{path}?{urllib.parse.urlencode(params)}"
        cached = self._read_cache(url)
        if cached is not None:
            return cached
        delay = 2.0
        last_error = None
        for attempt in range(self.max_retries):
            try:
                req = urllib.request.Request(url, headers=self._headers())
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                self.requests_made += 1
                self._write_cache(url, data)
                return data
            except urllib.error.HTTPError as exc:
                last_error = exc
                if exc.code == 429 or exc.code >= 500:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    wait = float(retry_after) if retry_after else delay
                    time.sleep(min(wait, 60.0))
                    delay *= 2
                    continue
                raise CoinGeckoError(
                    f"CoinGecko HTTP {exc.code} for {path}") from exc
            except (urllib.error.URLError, TimeoutError, ValueError,
                    OSError) as exc:
                last_error = exc
                time.sleep(delay)
                delay *= 2
        raise CoinGeckoError(
            f"CoinGecko request failed after {self.max_retries} tries: {last_error}")

    # -- public API ----------------------------------------------------
    def solana_ecosystem_markets(self, per_page: int = 25) -> list[dict]:
        """Top Solana-ecosystem tokens by market cap, with 1h/24h/7d moves."""
        if self.fixture_mode:
            data = json.loads(
                (FIXTURE_DIR / "coingecko_markets.json").read_text())
            return data[:per_page]
        return self._get("/coins/markets", {
            "vs_currency": "usd",
            "category": "solana-ecosystem",
            "order": "market_cap_desc",
            "per_page": per_page,
            "page": 1,
            "price_change_percentage": "1h,24h,7d",
        })

    def coin(self, coin_id: str) -> dict:
        """Single-coin detail (market data + links)."""
        if self.fixture_mode:
            for row in self.solana_ecosystem_markets(per_page=100):
                if row["id"] == coin_id:
                    return {"id": row["id"], "symbol": row["symbol"],
                            "name": row["name"],
                            "market_data": {
                                "current_price": {"usd": row["current_price"]},
                                "market_cap": {"usd": row["market_cap"]},
                                "total_volume": {"usd": row["total_volume"]},
                                "price_change_percentage_24h":
                                    row.get("price_change_percentage_24h_in_currency"),
                            }}
            raise CoinGeckoError(f"coin '{coin_id}' not in fixture set")
        return self._get(f"/coins/{urllib.parse.quote(coin_id)}", {
            "localization": "false", "tickers": "false",
            "community_data": "false", "developer_data": "false",
        })
