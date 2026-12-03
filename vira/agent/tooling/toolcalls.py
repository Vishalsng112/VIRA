"""Small text helpers shared by the agent engine."""
import re
from typing import Any, Dict


def clip(text: Any, limit: int) -> str:
    """Shorten to ~limit chars keeping head and tail (errors are often last)."""
    text = text if isinstance(text, str) else str(text)
    if limit <= 0 or len(text) <= limit:
        return text
    head = int(limit * 0.7)
    tail = max(limit - head, 0)
    omitted = len(text) - head - tail
    return f"{text[:head]}\n...[{omitted} chars omitted]...\n{text[len(text) - tail:]}" if tail else text[:head]


def trim(text: str, limit: int) -> str:
    """Head-only truncation (for descriptions, where the start matters)."""
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


_THINK = re.compile(r"<(think|thinking|reasoning)>(.*?)(?:</\1>|\Z)", re.S | re.I)


def split_reasoning(text: str) -> Dict[str, str]:
    """Separate a model reply into {"thought", "answer"}.

    * <think>...</think> blocks (reasoning models) are the thought.
    * Otherwise the remaining text is the final answer, free of think tags.
    """
    text = text or ""
    thoughts = [m.group(2).strip() for m in _THINK.finditer(text)]
    rest = _THINK.sub("", text).strip()
    return {"thought": "\n\n".join(t for t in thoughts if t), "answer": rest}
