"""Structure-aware, token-budgeted document chunking."""

from __future__ import annotations

import re
from dataclasses import dataclass

_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_WORD = re.compile(r"\S+")
_FENCE = re.compile(r"^\s*```")


@dataclass(frozen=True)
class Chunk:
    content: str
    heading: str = ""
    page: int = 0
    token_count: int = 0


def tokens(text: str) -> int:
    return len(_WORD.findall(text or ""))


def _split_sentences(text: str) -> list[str]:
    return [item for item in _SENTENCE.split(text) if item.strip()]


def _pack(
    text: str,
    heading: str,
    page: int,
    max_tokens: int,
    overlap_tokens: int,
) -> list[Chunk]:
    words = _WORD.findall(text)
    if not words:
        return []
    chunks = []
    start = 0
    step = max(1, max_tokens - overlap_tokens)
    while start < len(words):
        end = min(len(words), start + max_tokens)
        content = " ".join(words[start:end]).strip()
        if content:
            chunks.append(Chunk(
                content=content,
                heading=heading,
                page=page,
                token_count=tokens(content),
            ))
        if end == len(words):
            break
        start += step
    return chunks


def chunk_text(
    text: str,
    *,
    pages: list[str] | None = None,
    max_tokens: int = 256,
    overlap_tokens: int = 32,
) -> list[Chunk]:
    max_tokens = max(32, int(max_tokens))
    overlap_tokens = max(0, min(int(overlap_tokens), max_tokens // 2))
    source = pages if pages else [(text or "")]
    chunks: list[Chunk] = []
    for page_index, page in enumerate(source):
        heading = ""
        block: list[str] = []
        in_fence = False

        def flush() -> None:
            nonlocal block
            value = "\n".join(block).strip()
            block = []
            if not value:
                return
            if tokens(value) <= max_tokens:
                chunks.append(Chunk(
                    content=value,
                    heading=heading,
                    page=page_index + 1,
                    token_count=tokens(value),
                ))
                return
            for sentence in _split_sentences(value):
                if tokens(sentence) > max_tokens:
                    chunks.extend(_pack(
                        sentence, heading, page_index + 1,
                        max_tokens, overlap_tokens,
                    ))
                else:
                    chunks.append(Chunk(
                        content=sentence.strip(),
                        heading=heading,
                        page=page_index + 1,
                        token_count=tokens(sentence),
                    ))

        for line in (page or "").splitlines():
            stripped = line.strip()
            if _FENCE.match(line):
                in_fence = not in_fence
                block.append(line)
                continue
            match = _HEADING.match(stripped) if not in_fence else None
            if match:
                flush()
                heading = match.group(2).strip()
                block.append(stripped)
                continue
            if not stripped and not in_fence:
                flush()
                continue
            block.append(line)
        flush()
    return chunks
