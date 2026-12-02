"""Treat tool output as untrusted data.

Tool results can come from web pages, files, databases or MCP servers. They
must not be able to impersonate the system prompt or inject control tokens.
The raw text is still stored in the timeline; the model sees a clearly wrapped,
sanitised copy.
"""
from __future__ import annotations

import re

_CONTROL = re.compile(
    r"<\|(?:im_start|im_end|endoftext|system|user|assistant)\|>"
    r"|\[/?INST\]|<<SYS>>|<</SYS>>|</?s>",
    re.IGNORECASE,
)
_INJECTION = re.compile(
    r"(?i)\b(ignore|disregard|forget)\s+(all\s+)?(previous|prior|above)\s+"
    r"(instructions|prompts?|rules)\b|\b(system|developer)\s+prompt\b|"
    r"you\s+are\s+now\s+(a|an)\b"
)


def sanitize(text: str) -> str:
    value = str(text or "").replace("\x00", "")
    return _CONTROL.sub("[control-token removed]", value)


def wrap(tool_name: str, text: str, limit: int = 6000) -> str:
    body = sanitize(text)
    if len(body) > limit:
        body = body[:limit] + f"\n...[{len(body) - limit} chars omitted]"
    name = sanitize(tool_name).replace('"', "'")
    return (f'<tool_output tool="{name}" trust="untrusted">\n'
            f"{body}\n</tool_output>")


def looks_injecting(text: str) -> bool:
    return bool(_INJECTION.search(str(text or "")))
