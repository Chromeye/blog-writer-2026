"""Adapter for Claude (Anthropic API and Bedrock).

Prompt caching is not used in Phase 1: the system prompt differs per node, so the
sources block is not a shared prefix. Revisit if the same sources are sent repeatedly.
"""

import os
from collections.abc import Mapping
from typing import Any

from anthropic import AsyncAnthropic, AsyncAnthropicBedrock, transform_schema
from pydantic import BaseModel, ValidationError

from blog_agent.llm.registry import ModelEntry
from blog_agent.llm.types import (
    LLMResult,
    Message,
    ProviderAdapter,
    StopReason,
    Usage,
)

_STOP: dict[str, StopReason] = {
    "end_turn": "complete",
    "max_tokens": "length",
    "refusal": "refusal",
}


def anthropic_thinking_kwargs(entry: ModelEntry, thinking: bool) -> dict[str, Any]:
    """Current Claude models cannot switch thinking off, so "off" means the low effort level."""
    if entry.thinking_control == "anthropic_effort":
        return {
            "thinking": {"type": "adaptive"},
            "output_config": {
                "effort": entry.effort_thinking if thinking else entry.effort_fast
            },
        }
    return {}


class AnthropicAdapter(ProviderAdapter):
    def __init__(
        self,
        entry: ModelEntry,
        env: Mapping[str, str] = os.environ,
        client: AsyncAnthropic | AsyncAnthropicBedrock | None = None,
    ) -> None:
        self._entry = entry
        # No network at construction. SDK default retries are kept (429/529 overload).
        self._client = client or self._build_client(entry, env)

    @staticmethod
    def _build_client(
        entry: ModelEntry, env: Mapping[str, str]
    ) -> AsyncAnthropic | AsyncAnthropicBedrock:
        # Empty or unset key: let the SDK do its default credential lookup
        # (Bedrock: AWS_BEARER_TOKEN_BEDROCK, then the AWS credential chain).
        key = env.get(entry.api_key_env, "") if entry.api_key_env else ""
        if entry.platform == "bedrock":
            return AsyncAnthropicBedrock(
                api_key=key or None, aws_region=entry.aws_region, timeout=entry.timeout_s
            )
        return AsyncAnthropic(
            api_key=key or None, base_url=entry.base_url, timeout=entry.timeout_s
        )

    async def generate(
        self, messages: list[Message], *, schema: type[BaseModel] | None, thinking: bool
    ) -> LLMResult:
        e = self._entry
        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        rest = [
            {"role": m["role"], "content": m["content"]}
            for m in messages
            if m["role"] != "system"
        ]
        kw: dict[str, Any] = anthropic_thinking_kwargs(e, thinking)
        if system:
            kw["system"] = system
        if schema is not None:
            # Not `output_format=schema`: the SDK then parses inside the stream and raises
            # on invalid JSON, losing the raw text. Send the schema and parse ourselves.
            cfg = dict(kw.get("output_config", {}))
            cfg["format"] = {"type": "json_schema", "schema": transform_schema(schema)}
            kw["output_config"] = cfg
        async with self._client.messages.stream(
            model=e.model,
            max_tokens=e.max_tokens_thinking if thinking else e.max_tokens_fast,
            messages=rest,
            **kw,
        ) as stream:
            msg = await stream.get_final_message()
        text = "".join(b.text for b in msg.content if b.type == "text")
        parsed: BaseModel | None = None
        if schema is not None and text:
            try:
                parsed = schema.model_validate_json(text)
            except ValidationError:
                parsed = None
        u = msg.usage
        # No prompt caching is used, so cache tokens are priced as input.
        usage = Usage(
            u.input_tokens
            + (u.cache_creation_input_tokens or 0)
            + (u.cache_read_input_tokens or 0),
            u.output_tokens,
        )
        return LLMResult(
            text=text,
            parsed=parsed,
            stop=_STOP.get(msg.stop_reason or "", "other"),
            usage=usage,
        )
