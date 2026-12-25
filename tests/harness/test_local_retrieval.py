import os

import numpy as np
import pytest

from deepresearch_agent.harness.local_retrieval import PassageRanker, get_encoder


def test_disabled_retrieval_requires_no_local_files():
    assert get_encoder(None) is None
    assert get_encoder("") is None


def test_passage_vectors_are_deduplicated_and_scoped_to_one_index():
    calls = []

    def encode(texts):
        calls.append(texts)
        return np.array([[1, 0] if "water" in text else [0, 1] for text in texts])

    index = PassageRanker(encode)
    assert index.scores("no matches", []) == {}
    assert index.scores("water", ["air", "water", "air"]) == {"air": 0, "water": 1}
    assert index.scores("wind", ["air"]) == {"air": 1}
    assert calls == [["passage: air", "passage: water"], ["query: water"], ["query: wind"]]
    PassageRanker(encode).scores("wind", ["air"])
    assert calls[-2] == ["passage: air"]


@pytest.mark.skipif(not os.getenv("CLAIM_RETRIEVAL_MODEL_DIR"), reason="Optional E5 model disabled")
def test_real_encoder_orders_multilingual_text_and_masks_padding():
    encode = get_encoder(os.environ["CLAIM_RETRIEVAL_MODEL_DIR"])
    assert encode is get_encoder(os.environ["CLAIM_RETRIEVAL_MODEL_DIR"])
    docs = ["The harbour will close for maintenance.", "A rocket carried a satellite into space."]
    vectors = encode(["passage: " + text for text in docs] + ["passage: " + "雨" * 750])
    assert vectors.shape == (3, 384)
    np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-5)
    scores = PassageRanker(encode).scores("卫星由火箭发射升空", docs)
    assert scores[docs[1]] > scores[docs[0]]
