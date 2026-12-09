import pytest
from pydantic import BaseModel

from blog_agent.llm.invoke import LLMClient
from blog_agent.llm.registry import ModelChoice
from blog_agent.llm.types import EmptyLLMOutput, LLMRefusal, LLMResult, Usage
from tests.fakes import ep


class Plan(BaseModel):
    title: str


class FakeAdapter:
    def __init__(self, results: list[LLMResult | Exception]) -> None:
        self._results = list(results)
        self.thinking_flags: list[bool] = []

    async def generate(self, messages, *, schema, thinking):
        self.thinking_flags.append(thinking)
        item = self._results.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


MSGS = [{"role": "user", "content": "hi"}]
EMPTY = LLMResult("", None, "complete")


def client(fa: FakeAdapter) -> LLMClient:
    models = {"t": ep("t"), "f": ep("f")}
    return LLMClient(models, ModelChoice("t", "f"), adapter_factory=lambda entry: fa)


async def test_good_result_passes_through():
    fa = FakeAdapter([LLMResult("text", None, "complete")])
    r = await client(fa).call("analyser", MSGS)
    assert r.text == "text"
    assert fa.thinking_flags == [True]


async def test_fast_role_defaults_to_no_thinking():
    fa = FakeAdapter([LLMResult("q", None, "complete")])
    await client(fa).call("query_gen", MSGS)
    assert fa.thinking_flags == [False]


async def test_empty_then_ok_retries_without_thinking():
    fa = FakeAdapter(
        [LLMResult("", None, "length"), LLMResult("plan", None, "complete")]
    )
    r = await client(fa).call("analyser", MSGS)
    assert r.text == "plan" and fa.thinking_flags == [True, False]


async def test_empty_without_thinking_retries_unchanged():
    fa = FakeAdapter([EMPTY, LLMResult("q", None, "complete")])
    r = await client(fa).call("router", MSGS)
    assert r.text == "q" and fa.thinking_flags == [False, False]


async def test_twice_empty_raises():
    fa = FakeAdapter([EMPTY, EMPTY])
    with pytest.raises(EmptyLLMOutput) as e:
        await client(fa).call("validator", MSGS)
    assert e.value.role == "validator"
    assert str(e.value) == "validator: model returned empty output"
    assert len(fa.thinking_flags) == 2


async def test_schema_without_parse_is_bad():
    fa = FakeAdapter(
        [
            LLMResult("garbage", None, "complete"),
            LLMResult("", Plan(title="t"), "complete"),
        ]
    )
    r = await client(fa).call("analyser", MSGS, schema=Plan)
    assert r.parsed == Plan(title="t") and fa.thinking_flags == [True, False]


async def test_text_with_parsed_is_good_even_if_blank_text():
    fa = FakeAdapter([LLMResult("", Plan(title="t"), "complete")])
    r = await client(fa).call("analyser", MSGS, schema=Plan)
    assert r.parsed is not None and len(fa.thinking_flags) == 1


async def test_length_with_text_is_bad():
    fa = FakeAdapter(
        [LLMResult("cut off", None, "length"), LLMResult("full", None, "complete")]
    )
    r = await client(fa).call("writer", MSGS)
    assert r.text == "full"


async def test_refusal_raises_without_retry():
    fa = FakeAdapter([LLMResult("no", None, "refusal")])
    with pytest.raises(LLMRefusal) as e:
        await client(fa).call("writer", MSGS)
    assert str(e.value) == "writer: model refused"
    assert len(fa.thinking_flags) == 1


async def test_explicit_thinking_false_used():
    fa = FakeAdapter([LLMResult("t", None, "complete")])
    await client(fa).call("writer", MSGS, thinking=False)
    assert fa.thinking_flags == [False]


async def test_transport_error_propagates_without_retry():
    fa = FakeAdapter([ConnectionError("down")])
    with pytest.raises(ConnectionError):
        await client(fa).call("writer", MSGS)
    assert len(fa.thinking_flags) == 1


async def test_adapters_cached_per_model_id():
    built = []
    fa = FakeAdapter([LLMResult("a", None, "complete")] * 3)

    def factory(entry):
        built.append(entry.id)
        return fa

    c = LLMClient(
        {"t": ep("t"), "f": ep("f")}, ModelChoice("t", "f"), adapter_factory=factory
    )
    await c.call("writer", MSGS)
    await c.call("analyser", MSGS)
    await c.call("router", MSGS)
    assert built == ["t", "f"]


async def test_usage_reported_for_each_attempt(monkeypatch):
    events = []
    monkeypatch.setattr(
        "blog_agent.llm.invoke.report", lambda kind, **d: events.append((kind, d))
    )
    fa = FakeAdapter(
        [
            LLMResult("", None, "length", Usage(900, 30000)),
            LLMResult("ok", None, "complete", Usage(900, 400)),
        ]
    )
    await client(fa).call("writer", MSGS)
    usage = [d for k, d in events if k == "llm_usage"]
    assert [(u["input_tokens"], u["output_tokens"]) for u in usage] == [
        (900, 30000),
        (900, 400),
    ]
    assert usage[0]["role"] == "writer" and usage[0]["model"] == "t"
