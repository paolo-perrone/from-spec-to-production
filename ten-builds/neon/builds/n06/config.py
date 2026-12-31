from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    first_model: str
    second_model: str
    first_price_in: float
    first_price_out: float
    second_price_in: float
    second_price_out: float
    cache_seconds: float = 3600.0
    log_file: str = "requests.jsonl"
    hedge_delay_seconds: float = 2.0

    @classmethod
    def from_env(cls) -> Config:
        cache_raw = os.environ.get("CACHE_SECONDS")
        cache_seconds = float(cache_raw) if cache_raw not in (None, "") else 3600.0

        hedge_raw = os.environ.get("HEDGE_DELAY_SECONDS")
        hedge_delay = float(hedge_raw) if hedge_raw not in (None, "") else 2.0

        return cls(
            first_model=os.environ.get("FIRST_MODEL", ""),
            second_model=os.environ.get("SECOND_MODEL", ""),
            first_price_in=float(os.environ.get("FIRST_PRICE_IN") or 0.0),
            first_price_out=float(os.environ.get("FIRST_PRICE_OUT") or 0.0),
            second_price_in=float(os.environ.get("SECOND_PRICE_IN") or 0.0),
            second_price_out=float(os.environ.get("SECOND_PRICE_OUT") or 0.0),
            cache_seconds=cache_seconds,
            log_file=os.environ.get("LOG_FILE") or "requests.jsonl",
            hedge_delay_seconds=hedge_delay,
        )
