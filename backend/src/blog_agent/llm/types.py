"""Shared LLM types."""

from typing import Literal

Role = Literal["query_gen", "query_select", "router", "analyser", "writer", "validator"]
# {"role": "system" | "user", "content": str}
Message = dict
ThinkingControl = Literal["chat_template_kwargs", "reasoning_effort", "anthropic_effort", "none"]
Effort = Literal["low", "medium", "high", "xhigh", "max"]
