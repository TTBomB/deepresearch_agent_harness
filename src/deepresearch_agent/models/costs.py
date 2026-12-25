"""Estimates for reported chat tokens only. No bundled vendor prices or network calls."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
import json
import os
import re


def _rate(value: object) -> Decimal:
    rate = Decimal(str(value))
    if not rate.is_finite() or rate < 0 or not -12 <= rate.as_tuple().exponent <= 12 or rate > 10**9:
        raise ValueError("Invalid per-million price")
    return rate


def estimate_llm_cost(per_model: dict[str, dict[str, int]], *, total_tokens: int = 0) -> dict:
    """Show a subtotal for partially priced usage, never a guessed final bill."""
    raw = os.getenv("LLM_PRICING_JSON", "").strip()
    empty = {"currency": None, "total": None, "subtotal": None, "by_model": {}}
    if not raw:
        return {**empty, "status": "unconfigured"}
    try:
        config = json.loads(raw, parse_float=Decimal)
        currency = config["currency"]
        prices = config["models"]
        if not isinstance(prices, dict) or not re.fullmatch("[A-Z]{3}", currency):
            raise ValueError("Invalid currency or price map")
    except (KeyError, TypeError, ValueError, InvalidOperation):
        return {**empty, "status": "invalid"}

    priced = {}
    unknown = []
    measured = missing_usage = 0
    for model, counts in per_model.items():
        inputs = counts.get("input_tokens", 0)
        outputs = counts.get("output_tokens", 0)
        hit = min(inputs, max(0, counts.get("hit_tokens", 0)))
        measured += inputs + outputs
        missing_usage += counts.get("unmetered_requests", 0)
        try:
            prices_for_model = prices[model]
            regular = _rate(prices_for_model["input"])
            cached = _rate(prices_for_model.get("cached_input", regular))
            output = _rate(prices_for_model["output"])
        except (KeyError, TypeError, ValueError, InvalidOperation, AttributeError):
            unknown.append(model)
            continue
        if inputs + outputs:
            priced[model] = ((inputs - hit) * regular + hit * cached + outputs * output) / 1_000_000

    unallocated = max(0, total_tokens - measured)
    partial = bool(unknown or unallocated or missing_usage)
    subtotal = format(sum(priced.values()), "f") if priced else None
    return {
        "status": "partial" if partial else "estimated" if priced else "no_usage",
        "currency": currency, "subtotal": subtotal, "total": None if partial else subtotal,
        "by_model": {key: format(value, "f") for key, value in priced.items()},
        "unpriced_models": sorted(unknown), "unallocated_tokens": unallocated,
        "unmetered_requests": missing_usage,
    }
