"""Usage must not regress when a Run resumes from an older checkpoint."""

from deepresearch_agent.harness.budgets import BudgetUsage, merge_usage


def test_merge_usage_keeps_larger_persisted_values():
    base = BudgetUsage(llm_tokens=0, tavily_calls=0, elapsed_seconds=0.0)
    merged = merge_usage(base, {"llm_tokens": 16824, "tavily_calls": 1, "elapsed_seconds": 40.5})
    assert merged.llm_tokens == 16824
    assert merged.tavily_calls == 1
    assert merged.elapsed_seconds == 40.5


def test_merge_usage_ignores_smaller_values():
    base = BudgetUsage(llm_tokens=50000, tavily_calls=2)
    merged = merge_usage(base, {"llm_tokens": 100, "tavily_calls": 0})
    assert merged.llm_tokens == 50000
    assert merged.tavily_calls == 2


def test_merge_usage_ignores_unknown_and_non_numeric_fields():
    merged = merge_usage(BudgetUsage(), {"unknown_field": 9, "llm_tokens": "100", "replans": True})
    assert merged.llm_tokens == 0
    assert merged.replans == 0


def test_merge_usage_returns_base_when_nothing_persisted():
    base = BudgetUsage(llm_tokens=7)
    assert merge_usage(base, None) is base
    assert merge_usage(base, {}) is base


def test_merge_usage_tolerates_payload_without_usage_key():
    """A run row may only hold {"limits": ...} before the first heartbeat."""
    import json

    payload = json.loads('{"limits": {"max_llm_tokens": 200000}}') or {}
    merged = merge_usage(BudgetUsage(llm_tokens=11), payload.get("usage"))
    assert merged.llm_tokens == 11

