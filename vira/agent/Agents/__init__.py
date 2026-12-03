"""Shipped agents.

VIRA ships a chat agent and a deterministic knowledge curator. Add your own
agents by extending :class:`vira.agent.base.BaseAgent` (or
:class:`vira.agent.llm_agent.LLMAgent`) and registering them in ``config.yaml``.
"""
from .chat_agent import ChatAgent
from .curator_agent import CuratorAgent

__all__ = ["ChatAgent", "CuratorAgent"]
