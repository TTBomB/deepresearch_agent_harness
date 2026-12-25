"""Optional multilingual NLI. No network calls, remote code or pickled weights."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from threading import Lock

from .grounding import Inference

_LOAD_LOCK = Lock()


def _sentence(text: str) -> str:
    # The Markdown parser removes terminal punctuation. Restore sentence
    # boundaries consistently for the tokenizer, including standalone excerpts.
    text = text.strip()
    if not text or text.endswith((".", "。", "!", "！", "?", "？")):
        return text
    return text + ("。" if re.search(r"[一-鿿]", text) else ".")


@lru_cache(maxsize=1)
def _load(directory: str) -> Inference:
    import numpy as np
    from onnxruntime import InferenceSession, SessionOptions
    from tokenizers import Tokenizer

    path = Path(directory)
    config = json.loads((path / "config.json").read_text(encoding="utf-8"))
    names = config["id2label"]
    labels = [names[str(i)].lower() for i in range(len(names))]
    if sorted(labels) != ["contradiction", "entailment", "neutral"]:
        raise ValueError("NLI config must name all three inference labels")
    tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
    tokenizer.no_truncation()
    options = SessionOptions()
    options.intra_op_num_threads = 3
    options.inter_op_num_threads = 1
    session = InferenceSession(str(path / "model_quantized.onnx"), sess_options=options,
                               providers=["CPUExecutionProvider"])
    inputs = [node.name for node in session.get_inputs()]
    max_tokens = min(int(config.get("max_position_embeddings", 512)), 512)

    def infer(premise: str, claim: str) -> tuple[str, float]:
        pair = tokenizer.encode(_sentence(premise), _sentence(claim))
        # Never discard a trailing qualifier or negation from a long input.
        if len(pair.ids) > max_tokens:
            return "neutral", 0.0
        arrays = {"input_ids": pair.ids, "attention_mask": pair.attention_mask, "token_type_ids": pair.type_ids}
        feeds = {name: np.asarray([arrays[name]], dtype=np.int64) for name in inputs}
        logits = session.run(None, feeds)[0][0]
        if logits.shape != (3,) or not np.isfinite(logits).all():
            raise ValueError("Invalid NLI logits")
        probabilities = np.exp(logits - logits.max())
        probabilities /= probabilities.sum()
        index = int(probabilities.argmax())
        return labels[index], float(probabilities[index])

    return infer


def get_inference(directory: str | None) -> Inference | None:
    if not directory:
        return None
    # Only one thread should allocate the model during simultaneous first runs.
    with _LOAD_LOCK:
        return _load(directory)
