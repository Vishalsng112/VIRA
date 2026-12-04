"""Shipped agents.

VIRA ships a chat agent and a deterministic knowledge curator. Add your own
agents by extending :class:`vira.agent.base_agent.BaseAgent` (or
:class:`vira.agent.llm_agent.LLMAgent`) and registering them in ``config.yaml``.
"""
from vira.agent.builtin.chat_agent import ChatAgent
from vira.agent.builtin.curator_agent import CuratorAgent

__all__ = ["ChatAgent", "CuratorAgent"]
