"""Per-Run budget snapshots and deterministic consumption checks."""

from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel, Field, computed_field

from deepresearch_agent.models.costs import estimate_llm_cost


class BudgetExceeded(RuntimeError):
    def __init__(self, metric: str, observed: float, limit: float):
        self.metric, self.observed, self.limit = metric, observed, limit
        observed_text = f"{observed:.2f}" if metric == "wall_time_seconds" else f"{observed:g}"
        limit_text = f"{limit:g}"
        super().__init__(f"预算耗尽: {metric}={observed_text} 超过上限 {limit_text}")


class BudgetLimits(BaseModel):
    wall_time_seconds: int = Field(default=1800, ge=1)
    max_plan_tasks: int = Field(default=8, ge=1)
    max_tool_calls: int = Field(default=30, ge=1)
    max_tavily_calls: int = Field(default=20, ge=1)
    max_replans: int = Field(default=2, ge=0)
    max_task_retries: int = Field(default=2, ge=0)
    max_llm_tokens: int = Field(default=200000, ge=1)
    max_concurrency: int = Field(default=4, ge=1)
    tool_timeout_seconds: int = Field(default=60, ge=1)


class BudgetUsage(BaseModel):
    plan_tasks: int = 0
    tool_calls: int = 0
    tavily_calls: int = 0
    replans: int = 0
    task_retries: int = 0
    llm_tokens: int = 0
    llm_by_model: dict[str, dict[str, int]] = Field(default_factory=dict)
    elapsed_seconds: float = 0.0
    # 前缀缓存观测（由 PrefixCacheTracker 在 Run 结束时回填）
    prefix_cache_requests: int = 0
    prefix_cache_hit_tokens: int = 0
    prefix_cache_miss_tokens: int = 0
    # provider 级可观测性（真实检索请求数 / 命中磁盘缓存数，由 driver 上报）
    provider_requests: int = 0
    provider_cache_hits: int = 0

    @computed_field
    @property
    def cost_estimate(self) -> dict:
        return estimate_llm_cost(self.llm_by_model, total_tokens=self.llm_tokens)


class BudgetManager:
    def __init__(self, limits: BudgetLimits | dict[str, Any], usage: BudgetUsage | dict[str, Any] | None = None):
        self.limits = limits if isinstance(limits, BudgetLimits) else BudgetLimits.model_validate(limits)
        self.usage = usage if isinstance(usage, BudgetUsage) else BudgetUsage.model_validate(usage or {})
        self._started = time.monotonic() - self.usage.elapsed_seconds

    def snapshot(self) -> dict[str, Any]:
        self.usage.elapsed_seconds = max(0.0, time.monotonic() - self._started)
        return {"limits": self.limits.model_dump(), "usage": self.usage.model_dump()}

    def assert_available(self) -> None:
        elapsed = max(0.0, time.monotonic() - self._started)
        self.usage.elapsed_seconds = elapsed
        self._check("wall_time_seconds", elapsed, self.limits.wall_time_seconds)
        self._check("plan_tasks", self.usage.plan_tasks, self.limits.max_plan_tasks)
        self._check("llm_tokens", self.usage.llm_tokens, self.limits.max_llm_tokens)
        self._check("tool_calls", self.usage.tool_calls, self.limits.max_tool_calls)
        self._check("tavily_calls", self.usage.tavily_calls, self.limits.max_tavily_calls)
        self._check("replans", self.usage.replans, self.limits.max_replans)
        self._check("task_retries", self.usage.task_retries, self.limits.max_task_retries)

    def remaining_tokens(self) -> int:
        return max(0, self.limits.max_llm_tokens - self.usage.llm_tokens)

    def has_token_reserve(self, required: int) -> bool:
        """Whether a later stage still has its reserved token envelope."""
        return self.remaining_tokens() >= max(0, required)

    @staticmethod
    def _check(metric: str, observed: float, limit: float) -> None:
        if observed > limit:
            raise BudgetExceeded(metric, observed, limit)

    def consume_tool(self, *, tavily: bool = False, count: int = 1) -> None:
        self.usage.tool_calls += count
        if tavily:
            self.usage.tavily_calls += count
        self.assert_available()

    def observe_execution(self, calls: dict[str, str], reported_tokens: int) -> None:
        """Reconcile all counters before enforcing any limit on a finished batch."""
        self.usage.tool_calls = max(self.usage.tool_calls, len(calls))
        self.usage.tavily_calls = max(self.usage.tavily_calls, sum(mode == "web" for mode in calls.values()))
        self.observe_tokens(reported_tokens)

    def observe_plan_tasks(self, count: int) -> None:
        self.usage.plan_tasks = max(0, count)
        self.assert_available()

    def observe_tokens(self, count: int) -> None:
        """Record an idempotent cumulative token total reported by a workflow."""
        self.usage.llm_tokens = max(self.usage.llm_tokens, max(0, count))
        self.assert_available()

    def observe_provider_stats(self, *, requests: int, cache_hits: int) -> None:
        """Record provider counters idempotently (replay reports the same totals)."""
        self.usage.provider_requests = max(self.usage.provider_requests, max(0, int(requests)))
        self.usage.provider_cache_hits = max(self.usage.provider_cache_hits, max(0, int(cache_hits)))

    def consume_tokens(self, count: int) -> None:
        self.usage.llm_tokens += max(0, count)
        self.assert_available()

    def consume_retry(self) -> None:
        self.usage.task_retries += 1
        self.assert_available()

    def consume_replan(self) -> None:
        self.usage.replans += 1
        self.assert_available()


def merge_usage(base: BudgetUsage, persisted: dict[str, Any] | None) -> BudgetUsage:
    """Keep usage from regressing when a Run resumes from an older checkpoint.

    Checkpoints are written only at stage boundaries, while the heartbeat flushes
    ``usage`` roughly once per second. Resuming from the last checkpoint would
    therefore reset the counters to that earlier snapshot and under-report tokens
    that were already spent (and billed) before the crash. Taking the per-field
    maximum keeps the accounting monotonic.
    """
    if not persisted:
        return base
    merged = base.model_copy(deep=True)
    for field, value in persisted.items():
        if field not in BudgetUsage.model_fields:
            continue
        if field == "llm_by_model":
            if isinstance(value, dict):
                for model, counters in value.items():
                    if not isinstance(model, str) or not isinstance(counters, dict):
                        continue
                    dest = merged.llm_by_model.setdefault(model, {})
                    for key, count in counters.items():
                        if type(count) is int and count >= 0:
                            dest[key] = max(dest.get(key, 0), count)
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if value > getattr(merged, field):
            setattr(merged, field, value)
    return merged
