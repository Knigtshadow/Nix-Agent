"""Embeddings for semantic memory. HashEmbedder is deterministic, offline and dependency-free (hashing trick over
unigrams+bigrams): good for 'similar wording' recall. GeminiEmbedder gives true semantic (and multimodal) vectors when a key exists."""
from __future__ import annotations
import hashlib, math, re, struct

from .llm import _post, LLMError


def _tokens(text: str) -> list[str]:
    w = re.findall(r"[a-z0-9]+", text.lower())
    return w + [a + "_" + b for a, b in zip(w, w[1:])]


class HashEmbedder:
    name = "hash256"

    def __init__(self, dim: int = 256):
        self.dim = dim

    def embed(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for t in _tokens(text)[:2000]:
            h = int.from_bytes(hashlib.blake2b(t.encode(), digest_size=8).digest(), "big")
            v[h % self.dim] += 1.0 if (h >> 63) & 1 else -1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]


class GeminiEmbedder:
    """Calls :embedContent. Model id is config (cfg['embedding_model']); vectors from different models are never mixed."""

    def __init__(self, api_key: str, model: str, base_url: str = "https://generativelanguage.googleapis.com/v1beta", timeout: float = 30):
        self.key, self.model, self.base, self.timeout = api_key, model, base_url.rstrip("/"), timeout
        self.name = "gemini:" + model

    def embed(self, text: str) -> list[float]:
        out = _post(f"{self.base}/models/{self.model}:embedContent", {"x-goog-api-key": self.key},
                    {"content": {"parts": [{"text": text[:8000]}]}}, self.timeout)
        try:
            v = out["embedding"]["values"]
        except (KeyError, TypeError):
            raise LLMError("bad embedding response")
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]


def pack(v: list[float]) -> bytes:
    return struct.pack(f"<{len(v)}f", *v)


def unpack(b: bytes) -> list[float]:
    return list(struct.unpack(f"<{len(b) // 4}f", b))


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b)) if len(a) == len(b) else 0.0
