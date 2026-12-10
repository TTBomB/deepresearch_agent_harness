"""Resuming must not lose usage, and the merge must stay switchable."""

from types import SimpleNamespace

from deepresearch_agent.harness.budgets import BudgetUsage
from deepresearch_agent.harness.runtime import _merge_persisted_usage


def _context(tokens: int = 0) -> SimpleNamespace:
    return SimpleNamespace(budget_usage=BudgetUsage(llm_tokens=tokens))


def test_merges_persisted_usage_by_default():
    run = SimpleNamespace(usage_json='{"limits": {}, "usage": {"llm_tokens": 1234}}')
    merged = _merge_persisted_usage(_context(0), run)
    assert merged.budget_usage.llm_tokens == 1234


def test_can_be_disabled_for_rollback():
    run = SimpleNamespace(usage_json='{"usage": {"llm_tokens": 1234}}')
    merged = _merge_persisted_usage(_context(0), run, enabled=False)
    assert merged.budget_usage.llm_tokens == 0


def test_corrupt_usage_json_does_not_block_resume():
    run = SimpleNamespace(usage_json="{not json")
    merged = _merge_persisted_usage(_context(7), run)
    assert merged.budget_usage.llm_tokens == 7


def test_non_dict_payload_is_ignored():
    run = SimpleNamespace(usage_json="[1, 2, 3]")
    merged = _merge_persisted_usage(_context(9), run)
    assert merged.budget_usage.llm_tokens == 9
