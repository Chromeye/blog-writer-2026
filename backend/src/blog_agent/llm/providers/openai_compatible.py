"""Adapter for any OpenAI-compatible chat-completions server."""

import os
from collections.abc import Mapping
from typing import Any

import openai
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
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
    "stop": "complete",
    "length": "length",
    "content_filter": "refusal",
}


def thinking_kwargs(entry: ModelEntry, thinking: bool) -> dict[str, Any]:
    if entry.thinking_control == "chat_template_kwargs":
        return {"extra_body": {"chat_template_kwargs": {"enable_thinking": thinking}}}
    if entry.thinking_control == "reasoning_effort":
        return {
            "reasoning_effort": entry.effort_thinking if thinking else entry.effort_fast
        }
    return {}


def _text(msg: BaseMessage) -> str:
    content = msg.content
    if isinstance(content, str):
        return content
    return "".join(p if isinstance(p, str) else str(p.get("text", "")) for p in content)


def _stop(msg: BaseMessage) -> StopReason:
    reason = (
        msg.response_metadata.get("finish_reason") if msg.response_metadata else None
    )
    return _STOP.get(reason, "other") if isinstance(reason, str) else "other"


def _usage(msg: BaseMessage) -> Usage | None:
    meta = getattr(msg, "usage_metadata", None)
    if not meta:
        return None
    return Usage(int(meta.get("input_tokens", 0)), int(meta.get("output_tokens", 0)))


def _to_lc(messages: list[Message]) -> list[BaseMessage]:
    return [
        SystemMessage(content=m["content"])
        if m["role"] == "system"
        else HumanMessage(content=m["content"])
        for m in messages
    ]


class OpenAICompatibleAdapter(ProviderAdapter):
    def __init__(self, entry: ModelEntry, env: Mapping[str, str] = os.environ) -> None:
        self._entry = entry
        key = env.get(entry.api_key_env, "") if entry.api_key_env else ""
        self._api_key = key or "not-needed"

    def _chat(self, thinking: bool) -> ChatOpenAI:
        e = self._entry
        kw = thinking_kwargs(e, thinking)
        # ChatOpenAI renames max_tokens to max_completion_tokens with no switch,
        # which many local servers ignore, while OpenAI's newer models refuse
        # max_tokens. Send the limit through extra_body under the entry's field name.
        extra = {
            **kw.pop("extra_body", {}),
            e.max_tokens_field: e.max_tokens_thinking
            if thinking
            else e.max_tokens_fast,
        }
        temp = e.temperature_thinking if thinking else e.temperature_fast
        if temp is not None:
            kw["temperature"] = temp
        return ChatOpenAI(
            model=e.model,
            base_url=e.base_url,
            api_key=self._api_key,  # type: ignore[arg-type]
            timeout=e.timeout_s,
            max_retries=0,
            streaming=False,
            extra_body=extra,
            **kw,
        )

    async def generate(
        self, messages: list[Message], *, schema: type[BaseModel] | None, thinking: bool
    ) -> LLMResult:
        chat = self._chat(thinking)
        lc = _to_lc(messages)
        if schema is None:
            msg = await chat.ainvoke(lc)
            return LLMResult(
                text=_text(msg), parsed=None, stop=_stop(msg), usage=_usage(msg)
            )
        # Pass the JSON schema (not the class) so the SDK does not parse the reply itself:
        # its parser raises on invalid output. It still raises on truncated or filtered output,
        # which is caught below.
        structured = chat.with_structured_output(
            schema.model_json_schema(), method="json_schema", include_raw=True
        )
        try:
            out = await structured.ainvoke(lc)
        except (
            openai.LengthFinishReasonError,
            openai.ContentFilterFinishReasonError,
        ) as e:
            choice = e.completion.choices[0]
            u = e.completion.usage
            return LLMResult(
                text=choice.message.content or "",
                parsed=None,
                stop=_STOP.get(choice.finish_reason, "other"),
                usage=Usage(u.prompt_tokens, u.completion_tokens) if u else None,
            )
        raw = out["raw"]
        parsed: BaseModel | None = None
        if not out.get("parsing_error") and out.get("parsed") is not None:
            try:
                parsed = schema.model_validate(out["parsed"])
            except ValidationError:
                parsed = None
        return LLMResult(
            text=_text(raw) if isinstance(raw, AIMessage) else "",
            parsed=parsed,
            stop=_stop(raw),
            usage=_usage(raw) if isinstance(raw, AIMessage) else None,
        )
