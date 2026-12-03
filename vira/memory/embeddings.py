"""Dependency-free hashed embeddings for local memory re-ranking.

This is deliberately lightweight: tokens are hashed into a fixed vector with
signed counts, then combined with lexical overlap.  It gives useful semantic-ish
retrieval on a local machine without downloading an embedding model, and can be
replaced by a real vector store later.
"""
import hashlib
import math
import os
import re
from collections import Counter
from typing import Iterable, List, Optional, Sequence, Tuple

import aiohttp
from loguru import logger

_WORD = re.compile(r"[a-zA-Z0-9_]{2,}")
_STOP = {
    "the", "and", "for", "with", "that", "this", "what", "how", "can", "you",
    "are", "was", "from", "have", "has", "not", "use", "about", "into",
}


def tokens(text: str) -> List[str]:
    return [word.lower() for word in _WORD.findall(text or "")
            if word.lower() not in _STOP]


def embed(text: str, dims: int = 256) -> List[float]:
    vector = [0.0] * dims
    counts = Counter(tokens(text))
    for token, count in counts.items():
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % dims
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[index] += sign * (1.0 + math.log(count))
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """True cosine similarity with a safe zero/mismatch guard."""
    return cosine_any(a, b)


def hybrid_score(query: str, content: str) -> float:
    query_tokens = set(tokens(query))
    content_tokens = set(tokens(content))
    if not query_tokens:
        return 0.0
    lexical = len(query_tokens & content_tokens) / len(query_tokens)
    vector = max(0.0, cosine(embed(query), embed(content)))
    return 0.7 * lexical + 0.3 * vector


def rank(query: str, items: Iterable[Tuple[object, str]], limit: int = 10):
    scored = [(hybrid_score(query, text), item) for item, text in items]
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [item for score, item in scored if score > 0][:limit]


class EmbeddingProvider:
    name = "base"
    model = "hash"

    async def embed(self, text: str) -> List[float]:
        raise NotImplementedError


class HashedEmbeddingProvider(EmbeddingProvider):
    name = "hash"
    model = "hashed-256"

    async def embed(self, text: str) -> List[float]:
        return embed(text)


class OllamaEmbeddingProvider(EmbeddingProvider):
    name = "ollama"

    def __init__(self, model: str = "nomic-embed-text",
                 base_url: str = "http://localhost:11434",
                 timeout: float = 30.0):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = max(1.0, float(timeout))
        self.last_error: Optional[str] = None
        self.fallback_count = 0
        self.last_fallback_at: Optional[str] = None

    async def embed(self, text: str) -> List[float]:
        try:
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self.timeout)
            ) as session:
                async with session.post(
                    f"{self.base_url}/api/embeddings",
                    json={"model": self.model, "prompt": text},
                ) as response:
                    if response.status != 200:
                        raise RuntimeError(f"ollama embeddings HTTP {response.status}")
                    data = await response.json()
                    vector = data.get("embedding")
                    if isinstance(vector, list) and vector:
                        return [float(value) for value in vector]
        except Exception as exc:
            from datetime import datetime, timezone
            self.last_error = str(exc)
            self.fallback_count += 1
            self.last_fallback_at = datetime.now(timezone.utc).isoformat()
            logger.warning("Ollama embedding failed; falling back to hashed: {}", exc)
        return embed(text)


_provider: Optional[EmbeddingProvider] = None


def configure_embedding_provider(
    kind: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    timeout: Optional[float] = None,
) -> EmbeddingProvider:
    """Configure the process-wide embedding provider.

    Config wins over environment; environment is kept as a deployment fallback.
    """
    global _provider
    selected = str(
        kind or os.environ.get("VIRA_EMBEDDING_PROVIDER", "hash")
    ).strip().lower()
    if selected == "ollama":
        _provider = OllamaEmbeddingProvider(
            model=model or os.environ.get(
                "VIRA_EMBEDDING_MODEL", "nomic-embed-text"),
            base_url=base_url or os.environ.get(
                "VIRA_OLLAMA_URL", "http://localhost:11434"),
            timeout=float(timeout or 30.0),
        )
    else:
        _provider = HashedEmbeddingProvider()
    return _provider


def configure_from_mapping(config: Optional[dict]) -> EmbeddingProvider:
    config = config or {}
    return configure_embedding_provider(
        kind=config.get("embedding_provider"),
        model=config.get("embedding_model"),
        base_url=config.get("embedding_base_url"),
        timeout=config.get("embedding_timeout_seconds"),
    )


def get_embedding_provider() -> EmbeddingProvider:
    global _provider
    if _provider is not None:
        return _provider
    return configure_embedding_provider()


def reset_embedding_provider() -> None:
    global _provider
    _provider = None


def embedding_status() -> dict:
    provider = get_embedding_provider()
    status = {
        "provider": provider.name,
        "model": provider.model,
        "dimensions": 256 if isinstance(provider, HashedEmbeddingProvider) else None,
        "fallback": False,
        "last_error": None,
        "fallback_count": 0,
        "last_fallback_at": None,
    }
    if isinstance(provider, OllamaEmbeddingProvider):
        status.update({
            "base_url": provider.base_url,
            "timeout_seconds": provider.timeout,
            "fallback": bool(provider.fallback_count),
            "last_error": provider.last_error,
            "fallback_count": provider.fallback_count,
            "last_fallback_at": provider.last_fallback_at,
        })
    return status


async def embedding_health(sample: str = "retrieval health check") -> dict:
    import time
    provider = get_embedding_provider()
    started = time.perf_counter()
    ok = False
    error = None
    dimensions = None
    try:
        vector = await provider.embed(sample)
        dimensions = len(vector)
        ok = bool(vector)
    except Exception as exc:
        error = str(exc)
    status = embedding_status()
    status.update({
        "ok": ok,
        "dimensions": dimensions,
        "latency_ms": round((time.perf_counter() - started) * 1000, 3),
        "error": error,
    })
    return status


def cosine_any(a: Sequence[float], b: Sequence[float]) -> float:
    """True cosine similarity; vectors from different embedding models are not comparable."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if not norm_a or not norm_b:
        return 0.0
    return dot / (norm_a * norm_b)
