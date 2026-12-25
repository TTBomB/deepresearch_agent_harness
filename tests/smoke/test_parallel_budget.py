"""Deterministic scheduling checks with real threads and no remote calls."""
import threading

from deepresearch_agent.agents.multi_agent.core.execution_record import ExecutionMetadata, ExecutionRecord
from deepresearch_agent.agents.multi_agent.core.plan_spec import AcceptanceCriteria, PlanSpec, ProblemStatement, TaskGraph, TaskNode
from deepresearch_agent.agents.multi_agent.core.state import PlanExecuteState
from deepresearch_agent.agents.multi_agent.executor.base_executor import BaseExecutor, TaskExecutionResult
from deepresearch_agent.agents.multi_agent.executor.worker_coordinator import WorkerCoordinator
from deepresearch_agent.models.prefix_cache import PrefixCacheTracker, set_current_run


class Worker(BaseExecutor):
    worker_type = "test_parallel"

    def __init__(self, action):
        super().__init__()
        self.action = action

    def can_handle(self, task_type):
        return True

    def execute_task(self, task, state, signal):
        self.action(task, state)
        state.execution_context.completed_task_ids.append(task.task_id)
        state.plan.update_task_status(task.task_id, "completed")
        record = ExecutionRecord(task_id=task.task_id, session_id=state.session_id,
                                 worker_type=self.worker_type, metadata=ExecutionMetadata(worker_type=self.worker_type))
        return TaskExecutionResult(record=record, success=True)


def execute(action, *, count=6, limit=2, **kwargs):
    nodes = [TaskNode(task_id=str(i), task_type="custom", description=f"record {i}") for i in range(count)]
    plan = PlanSpec(problem_statement=ProblemStatement(original_query="parallel"),
                    task_graph=TaskGraph(nodes=nodes, execution_mode="parallel"),
                    acceptance_criteria=AcceptanceCriteria())
    state = PlanExecuteState(input="query", plan=plan, budget_state={"limits": {"max_concurrency": limit}})
    state.execution_context.intermediate_results["prior"] = {"revision": 1}
    coordinator = WorkerCoordinator(executors=[Worker(action)], execution_mode="parallel", max_parallel_workers=4)
    records = coordinator.execute_plan(state, plan.to_execution_signal(), **kwargs)
    return state, records


def test_respects_run_limit_and_accounts_each_worker_to_same_run():
    tracker = PrefixCacheTracker()
    active, peak = set(), []

    def progress(kind, task, _):
        if kind == "task.started":
            active.add(task.task_id)
            peak.append(len(active))
        else:
            active.discard(task.task_id)

    def charge(task, state):
        tracker.record(model="demo", usage={"input_tokens": 11, "output_tokens": 2})

    set_current_run("run_a")
    try:
        _, records = execute(charge, progress_callback=progress)
    finally:
        set_current_run(None)
    assert max(peak) == 2 and len(records) == 6 and not active
    assert tracker.run_snapshot("run_a")["totals"]["input_tokens"] == 66


def test_worker_thread_inherits_run_identity_even_without_a_tighter_cap():
    tracker = PrefixCacheTracker()
    set_current_run("run_b")
    try:
        execute(lambda *_: tracker.record(model="demo", usage={"input_tokens": 3}), count=3, limit=4)
    finally:
        set_current_run(None)
    assert (tracker.run_snapshot("run_b") or {}).get("totals", {}).get("requests") == 3


def test_reserve_boundary_drains_started_work_and_leaves_rest_pending():
    started = []

    def progress(kind, task, _):
        if kind == "task.started":
            started.append(task.task_id)

    state, records = execute(lambda *_: None, progress_callback=progress, stop_predicate=lambda: len(started) >= 1)
    assert started == ["0"] and len(records) == 1
    assert state.execution_context.completed_task_ids == ["0"]
    assert all(node.status == "pending" for node in state.plan.task_graph.nodes[1:])


def test_late_snapshot_does_not_revert_a_sibling_update():
    ready = threading.Barrier(2)
    merged = threading.Event()

    def action(task, state):
        ready.wait(timeout=5)
        if task.task_id == "0":
            state.execution_context.intermediate_results["prior"]["revision"] = 2
        else:
            assert merged.wait(timeout=5)
            state.execution_context.intermediate_results["new"] = "ok"

    def progress(kind, task, _):
        if kind == "task.completed" and task.task_id == "0":
            merged.set()

    state, _ = execute(action, count=2, progress_callback=progress)
    assert state.execution_context.intermediate_results == {"prior": {"revision": 2}, "new": "ok"}
