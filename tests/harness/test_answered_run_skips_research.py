"""A run whose answer is already known must not search again."""

from types import SimpleNamespace

from deepresearch_agent.harness.workflow import DeepResearchDriver


class _FakeTool:
    provider_results = []
    deep_research = None

    def __getattr__(self, name):  # pragma: no cover - guarded by assertions below
        raise AssertionError(f"tool must not be touched, got attribute: {name}")

    async def thinking_stream(self, query):  # pragma: no cover
        raise AssertionError("thinking_stream must not be called when an answer exists")


async def test_answered_run_skips_research():
    driver = object.__new__(DeepResearchDriver)
    driver.answer = "已完成的答案"
    driver.results = []
    driver.context = SimpleNamespace(run_id="run_test", model_input=None, resolved_query=None, original_query="q")
    driver.agent = SimpleNamespace(research_tool=_FakeTool())

    await driver.execute()

    assert driver.answer == "已完成的答案"
    assert driver.results == []


async def test_pending_run_still_uses_the_tool():
    class _Exploding:
        provider_results = []
        deep_research = None

        def __getattr__(self, name):
            raise AssertionError("should not be reached for a pending run")

    driver = object.__new__(DeepResearchDriver)
    driver.answer = None
    driver.results = []
    driver.context = SimpleNamespace(run_id="run_test", model_input=None, resolved_query=None, original_query="q")
    driver.agent = SimpleNamespace(research_tool=_Exploding())

    try:
        await driver.execute()
    except AssertionError as exc:
        assert "thinking_stream" in str(exc) or "should not be reached" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("a pending run must attempt research")
