"""LLMClient: role resolution, adapter cache and empty-output handling."""

from collections.abc import Callable

from blog_agent.graph.progress import report
from blog_agent.llm.providers import make_adapter
from blog_agent.llm.registry import ModelChoice, ModelEntry, resolve
from blog_agent.llm.types import (
    EmptyLLMOutput,
    LLMRefusal,
    LLMResult,
    Message,
    ProviderAdapter,
    Role,
    T,
)


class LLMClient:
    def __init__(
        self,
        models: dict[str, ModelEntry],
        choice: ModelChoice,
        adapter_factory: Callable[[ModelEntry], ProviderAdapter] = make_adapter,
    ) -> None:
        self._models = models
        self._choice = choice
        self._factory = adapter_factory
        self._adapters: dict[str, ProviderAdapter] = {}

    def _adapter(self, entry: ModelEntry) -> ProviderAdapter:
        if entry.id not in self._adapters:
            self._adapters[entry.id] = self._factory(entry)
        return self._adapters[entry.id]

    async def call(
        self,
        role: Role,
        messages: list[Message],
        *,
        schema: type[T] | None = None,
        thinking: bool | None = None,
    ) -> LLMResult:
        entry, default_thinking = resolve(role, self._choice, self._models)
        use_thinking = default_thinking if thinking is None else thinking
        adapter = self._adapter(entry)

        result = await adapter.generate(messages, schema=schema, thinking=use_thinking)
        _report_usage(role, entry, result)
        if result.stop == "refusal":
            raise LLMRefusal(role)
        if not _is_bad(result, schema):
            return result

        report("llm_retry", role=role, reason=result.stop)
        result = await adapter.generate(messages, schema=schema, thinking=False)
        _report_usage(role, entry, result)
        if result.stop == "refusal":
            raise LLMRefusal(role)
        if _is_bad(result, schema):
            raise EmptyLLMOutput(role)
        return result


def _report_usage(role: Role, entry: ModelEntry, result: LLMResult) -> None:
    if result.usage is not None:
        report(
            "llm_usage",
            role=role,
            model=entry.id,
            input_tokens=result.usage.input_tokens,
            output_tokens=result.usage.output_tokens,
        )


def _is_bad(result: LLMResult, schema: type[T] | None) -> bool:
    if result.stop == "length":
        return True
    if result.text.strip() == "" and result.parsed is None:
        return True
    return schema is not None and result.parsed is None
