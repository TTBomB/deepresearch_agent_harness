"""Local stubs isolate adjacency, hard vetoes and diagnostic provenance."""
from dataclasses import replace
import json
from pathlib import Path

import pytest

from deepresearch_agent.harness.claims import extract_claims
from deepresearch_agent.harness.grounding import EvidenceIndex, suggested_ids


TEXT = "北岸图书馆开放新馆。该馆每周提供编程课。"
CLAIM = "北岸图书馆每周提供编程课。"


def contextual_model(premise, _):
    return ("entailment", 0.93) if "。" in premise or ". " in premise else ("neutral", 0.95)


def cited(statement=CLAIM):
    [claim] = extract_claims(statement + " [ev_a]")
    return claim


def test_context_is_opt_in_and_uses_original_source_order():
    assert not EvidenceIndex({"ev_a": TEXT}, contextual_model).verify([cited()])["supported"]
    assert not EvidenceIndex({"ev_a": TEXT}, use_context=True).verify([cited()])["context_enabled"]
    seen = []

    def infer(premise, hypothesis):
        seen.append(premise)
        return contextual_model(premise, hypothesis)

    index = EvidenceIndex({"ev_a": "背景介绍。\n" + TEXT}, infer, use_context=True)
    report = index.verify([cited()])
    assert report["supported"] == report["context_supported"] == 1
    assert seen[-1] == TEXT and len(seen) == 2
    assert report["context_matches"] == [{"index": 0, "line": 1, "evidence_id": "ev_a", "passages": [2, 3]}]
    assert "图书馆" not in json.dumps(report, ensure_ascii=False)


@pytest.mark.parametrize("source", [
    "北岸图书馆开放新馆。\n该馆每周提供编程课。",
    "北岸图书馆开放新馆；该馆每周提供编程课。",
    "北岸图书馆开放新馆。该馆每周提供编程课",
    "北岸图书馆开放新馆。" + "背景" * 500 + "。该馆每周提供编程课。",
])
def test_never_cross_lines_partial_sentences_or_oversized_windows(source):
    index = EvidenceIndex({"ev_a": source}, contextual_model, use_context=True)
    assert index.verify([cited()])["insufficient"] == 1


def test_context_cannot_join_sources_or_borrow_an_uncited_source():
    docs = {"ev_a": "北岸图书馆开放新馆。", "ev_b": "该馆每周提供编程课。", "ev_c": TEXT}
    index = EvidenceIndex(docs, contextual_model, use_context=True)
    assert suggested_ids(index.match(cited(), suggest=True)) == ["ev_c"]
    assert not index.verify([replace(cited(), citations=("ev_a", "ev_b"))])["supported"]
    assert not index.verify([replace(cited(), citations=())])["supported"]


@pytest.mark.parametrize(("source", "statement"), [
    ("本届大赛共有80人报名。其中有10人获奖。", "本届大赛共有80人获奖。"),
    ("新厂试产了20吨材料。该厂另售出5吨材料。", "新厂试产20吨又售出5吨材料。"),
    ("这家医院面向东区居民。该院仅在周一开诊。", "这家医院在周二开诊。"),
    ("试点目前仅在西区开展。该试点允许免费乘车。", "全市居民可以免费乘车。"),
    ("甲厂和乙厂投产。前者日均生产5吨产品。", "乙厂日均生产5吨产品。"),
    ("本季度营收下降8%。其原因正在调查。", "本季度营收增长8%。"),
    ("本期服务延迟为90毫秒。本期系统升级完毕。", "本期服务延迟为90秒。"),
])
def test_overconfident_joint_model_cannot_override_scope_and_numeric_guards(source, statement):
    index = EvidenceIndex({"ev_a": source}, contextual_model, use_context=True)
    assert index.verify([cited(statement)])["supported"] == 0


def test_context_threshold_is_stricter_than_single_sentence_entailment():
    def borderline(premise, _):
        return ("entailment", 0.79) if "。" in premise else ("neutral", 0.9)

    assert EvidenceIndex({"ev_a": TEXT}, borderline, use_context=True).verify([cited()])["insufficient"] == 1


def test_cannot_promote_an_explicit_contradiction():
    def disagreement(premise, _):
        return ("entailment", 1.0) if "。" in premise else ("contradiction", 0.91)

    result = EvidenceIndex({"ev_a": TEXT}, disagreement, use_context=True).verify([cited()])
    assert result["contradicted"] == 1 and not result["context_matches"]


async def test_runtime_only_uses_hash_verified_excerpts_for_context(monkeypatch):
    from deepresearch_agent.config import settings
    from deepresearch_agent.harness import local_nli, local_retrieval
    from deepresearch_agent.harness.contracts import ContractEvaluator
    from deepresearch_agent.harness.report_safety import add_inline_citations

    monkeypatch.setattr(settings, "CLAIM_CONTEXT_ENABLED", True)
    monkeypatch.setattr(local_nli, "get_inference", lambda _: contextual_model)
    monkeypatch.setattr(local_retrieval, "get_encoder", lambda _: None)
    draft = "# 课程\n" + CLAIM + "\n## 局限\n本次仅使用一个来源。"
    assert add_inline_citations(draft, {"ev_a": TEXT}, context_ids=set()) == draft
    report = add_inline_citations(draft, {"ev_a": TEXT}, context_ids={"ev_a"})
    assert report.count("[ev_a]") == 1
    for verified in (False, True):
        verdict = await ContractEvaluator().evaluate(
            run_id="run", report=report, source_mode="web", consistency_passed=True,
            evidence=[{"run_id": "run", "source_id": "doc", "source_mode": "web",
                       "evidence_id": "ev_a", "summary": TEXT, "verified_excerpt": verified}],
        )
        assert verdict.passed is verified
        check = next(c for c in verdict.checks if c.kind == "claim_support")
        assert check.observed["actual"]["context_supported"] == int(verified)


def test_context_development_and_holdout_are_disjoint():
    root = Path(__file__).resolve().parents[2] / "evals/system"
    ids, texts = set(), set()
    for file, count in (("contextual_evidence", 24), ("contextual_evidence_holdout", 16)):
        rows = [json.loads(line) for line in (root / f"{file}.jsonl").read_text("utf8").splitlines()]
        assert len(rows) == count
        for case in rows:
            assert case["id"] not in ids
            ids.add(case["id"])
            for key in ("source", "positive", "negative"):
                text = case[key]
                assert text not in texts
                texts.add(text)
                if key != "source":
                    [claim] = extract_claims(text)
                    assert not claim.citations
