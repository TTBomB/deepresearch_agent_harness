"""No real invoices or remote clients. All rates here are artificial."""
from types import SimpleNamespace

import pytest
from langchain_openai import ChatOpenAI

from deepresearch_agent.harness.budgets import BudgetUsage, merge_usage
from deepresearch_agent.harness.runtime import HarnessRuntime
from deepresearch_agent.models.costs import estimate_llm_cost
from deepresearch_agent.models import get_models
from deepresearch_agent.models.prefix_cache import PrefixCacheTracker, extract_usage, set_current_run


RATES = '{"currency":"CNY","models":{"demo":{"input":2,"cached_input":0.2,"output":8}}}'
USAGE = dict(requests=1, input_tokens=1000, hit_tokens=400, miss_tokens=600, output_tokens=100)


def test_estimates_are_exact_and_missing_rates_never_imply_zero(monkeypatch):
    monkeypatch.delenv("LLM_PRICING_JSON", raising=False)
    assert estimate_llm_cost({"demo": USAGE})["total"] is None
    monkeypatch.setenv("LLM_PRICING_JSON", RATES)
    result = estimate_llm_cost({"demo": USAGE})
    assert result["total"] == result["subtotal"] == "0.00208"
    assert result["currency"] == "CNY"
    partial = estimate_llm_cost({"demo": USAGE, "other": USAGE})
    assert partial["total"] is None and partial["subtotal"] == "0.00208"
    assert partial["unpriced_models"] == ["other"]
    assert estimate_llm_cost({"demo": USAGE}, total_tokens=1700)["unallocated_tokens"] == 600
    assert estimate_llm_cost({"demo": {**USAGE, "unmetered_requests": 1}})["total"] is None
    monkeypatch.setenv("LLM_PRICING_JSON", RATES.replace("0.2", "-1"))
    assert estimate_llm_cost({"demo": USAGE})["unpriced_models"] == ["demo"]
    monkeypatch.setenv("LLM_PRICING_JSON", "broken")
    assert estimate_llm_cost({"demo": USAGE})["status"] == "invalid"


def test_restore_combines_saved_and_new_usage_without_double_charging(monkeypatch):
    monkeypatch.setenv("LLM_PRICING_JSON", RATES)
    saved = BudgetUsage(llm_by_model={"demo": USAGE}, llm_tokens=1100)
    new = merge_usage(BudgetUsage(), saved.model_dump())
    assert merge_usage(new, {"llm_by_model": 23}).llm_by_model == new.llm_by_model
    runtime = object.__new__(HarnessRuntime)
    tracker = runtime.prefix_tracker = PrefixCacheTracker()
    context = SimpleNamespace(run_id="r", budget_usage=new)
    set_current_run("r")
    try:
        tracker.restore_run("r", new.llm_by_model)
        tracker.restore_run("r", new.llm_by_model)
        tracker.record(model="demo", usage=USAGE)
        tracker.restore_run("r", saved.llm_by_model)
        runtime._attach_prefix_usage(context)
        runtime._attach_prefix_usage(context)
    finally:
        set_current_run(None)
    assert tracker.global_snapshot()["totals"]["requests"] == 1
    assert new.llm_tokens == 2200 and new.prefix_cache_requests == 2
    assert new.model_dump()["cost_estimate"]["total"] == "0.00416"
    assert BudgetUsage.model_validate(new.model_dump()).llm_by_model == new.llm_by_model
    assert saved.llm_tokens == 1100


def test_cache_read_and_invalid_details_are_bounded():
    for reported, expected in [(30, 30), (180, 100), (-10, 0)]:
        result = extract_usage(SimpleNamespace(usage_metadata={
            "input_tokens": 100, "input_token_details": {"cache_read": reported},
        }))
        assert result["hit_tokens"] == expected and result["miss_tokens"] == 100 - expected


async def test_sync_async_streams_record_usage_once_even_with_empty_trailer(monkeypatch):
    tracker = PrefixCacheTracker()
    monkeypatch.setattr(get_models, "tracker", tracker)
    chunks = [SimpleNamespace(usage_metadata={"input_tokens": 40, "output_tokens": 8}), SimpleNamespace()]
    monkeypatch.setattr(ChatOpenAI, "stream", lambda *_: iter(chunks))

    async def stream(*args):
        for chunk in chunks:
            yield chunk

    monkeypatch.setattr(ChatOpenAI, "astream", stream)
    llm = get_models.PrefixAwareChatOpenAI(model="demo", api_key="offline-test")
    assert list(llm.stream("query")) == chunks
    assert [chunk async for chunk in llm.astream("query")] == chunks
    llm._record_usage(SimpleNamespace())
    totals = tracker.global_snapshot()["totals"]
    assert totals["requests"] == 3 and totals["unmetered_requests"] == 1
    assert totals["input_tokens"] == 80 and totals["output_tokens"] == 16
