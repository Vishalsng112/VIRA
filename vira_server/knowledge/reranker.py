"""Optional listwise reranking for knowledge candidates."""

from __future__ import annotations

import json

import httpx

from vira_server.knowledge.contracts import KnowledgeResult


class OllamaReranker:
    def __init__(
        self,
        base_url: str,
        model: str,
        timeout: float = 20.0,
        top_n: int = 10,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.top_n = max(1, int(top_n))

    def rerank(self, query: str, results: list[KnowledgeResult]) -> list[KnowledgeResult]:
        if len(results) < 2:
            return results
        candidates = results[: self.top_n]
        lines = [
            f"{index}. {result.item.title or result.item.content[:80]}: "
            f"{result.excerpt}"
            for index, result in enumerate(candidates)
        ]
        prompt = (
            "Rank the candidate knowledge passages by relevance to the query. "
            "Return only JSON in the form {\"order\": [indexes]}, most relevant first. "
            "Use every index exactly once.\n\n"
            f"Query: {query}\n\nCandidates:\n" + "\n".join(lines)
        )
        try:
            response = httpx.post(
                f"{self.base_url}/api/chat",
                json={
                    "model": self.model,
                    "messages": [{"role": "user", "content": prompt}],
                    "stream": False,
                    "think": False,
                    "format": "json",
                    "options": {"temperature": 0, "num_predict": 256},
                },
                timeout=self.timeout,
            )
            response.raise_for_status()
            data = response.json()
            content = (data.get("message") or {}).get("content") or "{}"
            order = json.loads(content).get("order") or []
        except Exception:
            return results
        ranked = []
        seen = set()
        for value in order:
            try:
                index = int(value)
            except (TypeError, ValueError):
                continue
            if 0 <= index < len(candidates) and index not in seen:
                seen.add(index)
                ranked.append(candidates[index])
        ranked.extend(
            result for index, result in enumerate(candidates)
            if index not in seen
        )
        ranked.extend(results[self.top_n:])
        return ranked


def build_reranker(settings):
    config = getattr(settings, "knowledge", None)
    provider = str(getattr(config, "reranker_provider", "") or "").lower()
    model = str(getattr(config, "reranker_model", "") or "")
    if provider != "ollama" or not model:
        return None
    base_url = str(getattr(config, "reranker_base_url", "") or "")
    if not base_url:
        local = (getattr(settings, "llm_providers", {}) or {}).get("local") or {}
        base_url = str(local.get("base_url") or "http://127.0.0.1:11434")
    return OllamaReranker(
        base_url=base_url,
        model=model,
        timeout=float(getattr(config, "reranker_timeout_seconds", 20.0) or 20.0),
        top_n=int(getattr(config, "reranker_top_n", 10) or 10),
    )
