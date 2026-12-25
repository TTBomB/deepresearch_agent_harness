"""Fast contract tests and an explicit offline integration test for the optional model."""
import os

import pytest

from deepresearch_agent.harness.claims import extract_claims
from deepresearch_agent.harness.grounding import EvidenceIndex
from deepresearch_agent.harness.local_nli import get_inference


def test_disabled_model_needs_no_ml_packages():
    assert get_inference(None) is None
    assert get_inference("") is None


@pytest.mark.parametrize(("label", "score", "verdict"), [
    ("entailment", 0.85, "supported"),
    ("entailment", 0.55, "insufficient"),
    ("neutral", 0.99, "insufficient"),
    ("contradiction", 0.72, "contradicted"),
])
def test_nli_receives_premise_first_and_can_abstain(label, score, verdict):
    def infer(premise, claim):
        assert premise == "乘客须出示证件"
        assert claim == "旅客需要证明身份"
        return label, score

    index = EvidenceIndex({"ev_a": "乘客须出示证件。"}, infer)
    assert index.verify(extract_claims("旅客需要证明身份。 [ev_a]"))[verdict] == 1


@pytest.mark.skipif(not os.getenv("CLAIM_NLI_MODEL_DIR"), reason="Optional local NLI model disabled")
def test_local_nli_model_reads_real_files_and_abstains_on_long_input():
    infer = get_inference(os.environ["CLAIM_NLI_MODEL_DIR"])
    assert infer is get_inference(os.environ["CLAIM_NLI_MODEL_DIR"])
    label, score = infer("所有旅客均须在登机前出示有效身份证件。", "乘客登机时必须证明自己的身份。")
    assert label == "entailment" and score >= 0.65
    assert infer("材料" * 600, "本报告说明情况") == ("neutral", 0.0)
