"""Provider-level counters must be observable and monotonic."""

from types import SimpleNamespace

from deepresearch_agent.harness.budgets import BudgetLimits, BudgetManager, BudgetUsage
from deepresearch_agent.harness.workflow import DeepResearchDriver


def test_observe_provider_stats_is_monotonic():
    manager = BudgetManager(BudgetLimits())
    manager.observe_provider_stats(requests=3, cache_hits=1)
    manager.observe_provider_stats(requests=2, cache_hits=5)
    assert manager.usage.provider_requests == 3
    assert manager.usage.provider_cache_hits == 5


def test_provider_stats_reports_per_run_delta():
    driver = object.__new__(DeepResearchDriver)
    driver.agent = SimpleNamespace(
        retrieval_provider=SimpleNamespace(stats={"requests": 5, "cache_hits": 2})
    )
    driver._provider_stats_start = {"requests": 3, "cache_hits": 1}
    assert driver.provider_stats() == {"requests": 2, "cache_hits": 1}


def test_provider_stats_without_provider_counters():
    driver = object.__new__(DeepResearchDriver)
    driver.agent = SimpleNamespace(retrieval_provider=None)
    driver._provider_stats_start = {}
    assert driver.provider_stats() == {}


def test_provider_stats_never_negative_after_counter_reset():
    driver = object.__new__(DeepResearchDriver)
    driver.agent = SimpleNamespace(retrieval_provider=SimpleNamespace(stats={"requests": 1}))
    driver._provider_stats_start = {"requests": 9}
    assert driver.provider_stats() == {"requests": 0}


def test_usage_fields_default_to_zero():
    usage = BudgetUsage()
    assert usage.provider_requests == 0
    assert usage.provider_cache_hits == 0
