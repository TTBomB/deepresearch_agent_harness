"""Local multilingual E5 embeddings for candidate retrieval only."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

Encoder = Callable[[list[str]], "np.ndarray"]
_LOAD_LOCK = Lock()


@lru_cache(maxsize=1)
def _load(directory: str) -> Encoder:
    import numpy as np
    from onnxruntime import InferenceSession, SessionOptions
    from tokenizers import Tokenizer

    path = Path(directory)
    tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
    # Truncation is limited to ranking. The verifier receives the full passage.
    tokenizer.enable_truncation(max_length=512)
    pad_id = tokenizer.token_to_id("<pad>")
    if pad_id is None:
        raise ValueError("Expected the multilingual E5 tokenizer with a pad token")
    options = SessionOptions()
    options.intra_op_num_threads = 3
    options.inter_op_num_threads = 1
    session = InferenceSession(str(path / "model_qint8_avx512_vnni.onnx"), sess_options=options,
                               providers=["CPUExecutionProvider"])
    names = {node.name for node in session.get_inputs()}

    def encode(texts: list[str]) -> np.ndarray:
        encoded = tokenizer.encode_batch(texts)
        # Group similar lengths to avoid padding short snippets to a whole page.
        order = sorted(range(len(texts)), key=lambda i: len(encoded[i].ids))
        result = np.empty((len(texts), 384), dtype=np.float32)
        for start in range(0, len(order), 16):
            positions = order[start:start + 16]
            width = len(encoded[positions[-1]].ids)
            ids = np.full((len(positions), width), pad_id, dtype=np.int64)
            mask = np.zeros_like(ids)
            for row, position in enumerate(positions):
                tokens = encoded[position].ids
                ids[row, :len(tokens)] = tokens
                mask[row, :len(tokens)] = 1
            feeds = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in names:
                feeds["token_type_ids"] = np.zeros_like(ids)
            hidden = session.run(["last_hidden_state"], feeds)[0]
            pooled = np.einsum("ijk,ij->ik", hidden, mask.astype(np.float32))
            pooled /= mask.sum(axis=1, keepdims=True)
            norms = np.linalg.norm(pooled, axis=1, keepdims=True)
            if not np.isfinite(norms).all() or (norms == 0).any():
                raise ValueError("Invalid E5 embedding")
            result[positions] = pooled / norms
        return result

    return encode


def get_encoder(directory: str | None) -> Encoder | None:
    if not directory:
        return None
    with _LOAD_LOCK:
        return _load(directory)


class PassageRanker:
    """Keep document vectors local to one evidence index, never in a shared cache."""

    def __init__(self, encode: Encoder):
        self.encode = encode
        self._vectors: dict[str, np.ndarray] = {}

    def scores(self, claim: str, passages: Iterable[str]) -> dict[str, float]:
        import numpy as np

        texts = list(dict.fromkeys(passages))
        if not texts:
            return {}
        missing = [text for text in texts if text not in self._vectors]
        if missing:
            vectors = self.encode(["passage: " + text for text in missing])
            self._vectors.update(zip(missing, vectors, strict=True))
        query = self.encode(["query: " + claim])[0]
        matrix = np.stack([self._vectors[text] for text in texts])
        scores = np.einsum("ij,j->i", matrix, query)
        return {text: float(score) for text, score in zip(texts, scores, strict=True)}
