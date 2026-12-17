"""Optional dense embeddings. If sentence-transformers or the model is unavailable the system silently
falls back to BM25-only retrieval (and says so in the ingestion log)."""
from __future__ import annotations
import numpy as np


class Embedder:
    def __init__(self, model_name: str):
        self.model_name = model_name
        self._m = None
        self.error: str | None = None
        try:
            from sentence_transformers import SentenceTransformer
            self._m = SentenceTransformer(model_name)
        except Exception as e:  # not installed, offline, bad name ...
            self.error = f"{type(e).__name__}: {e}"

    @property
    def available(self) -> bool:
        return self._m is not None

    def encode(self, texts: list[str], is_query: bool = False) -> np.ndarray:
        if not self._m:
            raise RuntimeError("embedder unavailable")
        if is_query and "bge" in self.model_name.lower():
            texts = ["Represent this sentence for searching relevant passages: " + t for t in texts]
        v = self._m.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return np.asarray(v, dtype=np.float32)


def get_embedder(cfg) -> Embedder | None:
    e = cfg["embeddings"]
    if not e.get("enabled"):
        return None
    emb = Embedder(e["model"])
    return emb if emb.available else emb   # caller checks .available / .error
