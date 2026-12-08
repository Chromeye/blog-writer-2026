"""Shared LLM types."""

from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import BaseModel

Role = Literal["query_gen", "query_select", "router", "analyser", "writer", "validator"]
# {"role": "system" | "user", "content": str}
Message = dict
ThinkingControl = Literal[
    "chat_template_kwargs", "reasoning_effort", "anthropic_effort", "none"
]
Effort = Literal["low", "medium", "high", "xhigh", "max"]

StopReason = Literal["complete", "length", "refusal", "other"]


@dataclass
class LLMResult:
    text: str
    parsed: BaseModel | None
    stop: StopReason


class ProviderAdapter(Protocol):
    async def generate(
        self, messages: list[Message], *, schema: type[BaseModel] | None, thinking: bool
    ) -> LLMResult: ...
