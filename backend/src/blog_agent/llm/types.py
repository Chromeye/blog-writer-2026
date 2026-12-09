"""Shared LLM types."""

from dataclasses import dataclass
from typing import Literal, Protocol, TypeVar

from pydantic import BaseModel

Role = Literal["query_gen", "query_select", "router", "analyser", "writer", "validator"]
# {"role": "system" | "user", "content": str}
Message = dict
ThinkingControl = Literal[
    "chat_template_kwargs", "reasoning_effort", "anthropic_effort", "none"
]
Effort = Literal["low", "medium", "high", "xhigh", "max"]

StopReason = Literal["complete", "length", "refusal", "other"]


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int


@dataclass
class LLMResult:
    text: str
    parsed: BaseModel | None
    stop: StopReason
    usage: Usage | None = None


class ProviderAdapter(Protocol):
    async def generate(
        self, messages: list[Message], *, schema: type[BaseModel] | None, thinking: bool
    ) -> LLMResult: ...


T = TypeVar("T", bound=BaseModel)


class LLMOutputError(Exception):
    """The model produced no usable output for a role."""

    reason = "returned empty output"

    def __init__(self, role: Role) -> None:
        super().__init__(f"{role}: model {self.reason}")
        self.role = role


class EmptyLLMOutput(LLMOutputError):
    """Empty, truncated or unparseable output, even after the retry."""


class LLMRefusal(LLMOutputError):
    reason = "refused"


class LLMCaller(Protocol):
    async def call(
        self,
        role: Role,
        messages: list[Message],
        *,
        schema: type[T] | None = None,
        thinking: bool | None = None,
    ) -> LLMResult: ...
