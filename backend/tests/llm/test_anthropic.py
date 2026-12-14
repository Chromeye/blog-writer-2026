import json
import os

import httpx2
import pytest
from anthropic import AsyncAnthropic, AsyncAnthropicBedrock
from pydantic import BaseModel

from blog_agent.llm.providers import make_adapter
from blog_agent.llm.providers.anthropic import (
    AnthropicAdapter,
    anthropic_thinking_kwargs,
)
from blog_agent.llm.providers.openai_compatible import OpenAICompatibleAdapter
from blog_agent.llm.types import Usage
from tests.fakes import ep, ep_claude

MSGS = [{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}]


class DocAnalysisLike(BaseModel):
    verdict: str
    questions: list[str]


def _event(name: str, data: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(data)}\n\n"


def sse_message(
    text: str,
    stop_reason: str,
    *,
    thinking: str | None = None,
    start_usage: dict | None = None,
) -> bytes:
    """A streamed Messages API response: optional thinking block, then one text block."""
    ev = [
        _event(
            "message_start",
            {
                "type": "message_start",
                "message": {
                    "id": "msg_1",
                    "type": "message",
                    "role": "assistant",
                    "model": "claude-opus-5-5",
                    "content": [],
                    "stop_reason": None,
                    "stop_sequence": None,
                    "usage": start_usage or {"input_tokens": 1, "output_tokens": 1},
                },
            },
        )
    ]
    idx = 0
    if thinking is not None:
        ev += [
            _event(
                "content_block_start",
                {
                    "type": "content_block_start",
                    "index": idx,
                    "content_block": {
                        "type": "thinking",
                        "thinking": "",
                        "signature": "",
                    },
                },
            ),
            _event(
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": idx,
                    "delta": {"type": "thinking_delta", "thinking": thinking},
                },
            ),
            _event(
                "content_block_delta",
                {
                    "type": "content_block_delta",
                    "index": idx,
                    "delta": {"type": "signature_delta", "signature": "sig"},
                },
            ),
            _event("content_block_stop", {"type": "content_block_stop", "index": idx}),
        ]
        idx += 1
    if text:
        mid = len(text) // 2
        ev.append(
            _event(
                "content_block_start",
                {
                    "type": "content_block_start",
                    "index": idx,
                    "content_block": {"type": "text", "text": ""},
                },
            )
        )
        for part in (text[:mid], text[mid:]):
            ev.append(
                _event(
                    "content_block_delta",
                    {
                        "type": "content_block_delta",
                        "index": idx,
                        "delta": {"type": "text_delta", "text": part},
                    },
                )
            )
        ev.append(
            _event("content_block_stop", {"type": "content_block_stop", "index": idx})
        )
    ev += [
        _event(
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                "usage": {"output_tokens": 40 if start_usage else 5},
            },
        ),
        _event("message_stop", {"type": "message_stop"}),
    ]
    return "".join(ev).encode()


class Mock:
    """Serves one SSE body for POST /v1/messages and records requests (respx cannot patch httpx2)."""

    def __init__(self, body: bytes) -> None:
        self.body = body
        self.requests: list[httpx2.Request] = []

    @property
    def sent(self) -> dict:
        return json.loads(self.requests[-1].content)

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/v1/messages"
        self.requests.append(request)
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, content=self.body
        )


def adapter(body: bytes, **kw: object) -> tuple[AnthropicAdapter, Mock]:
    m = Mock(body)
    client = AsyncAnthropic(
        api_key="k",
        max_retries=0,
        http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(m.handler)),
    )
    return AnthropicAdapter(ep_claude(**kw), client=client), m


def test_thinking_kwargs():
    e = ep_claude(effort_thinking="high", effort_fast="low")
    assert anthropic_thinking_kwargs(e, True) == {
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": "high"},
    }
    assert anthropic_thinking_kwargs(e, False)["output_config"] == {"effort": "low"}
    assert anthropic_thinking_kwargs(ep_claude(thinking_control="none"), True) == {}


async def test_system_split_and_no_sampling_params():
    a, m = adapter(
        sse_message("hello", "end_turn", thinking="hmm"), effort_thinking="high"
    )
    r = await a.generate(MSGS, schema=None, thinking=True)
    assert (r.text, r.stop, r.parsed) == ("hello", "complete", None)
    body = m.sent
    assert body["system"] == "be brief"
    assert body["messages"] == [{"role": "user", "content": "hi"}]
    assert not {"temperature", "top_p", "top_k"} & body.keys()
    assert body["max_tokens"] == 30000
    assert body["model"] == "claude-opus-5-5"
    assert body["stream"] is True
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"] == {"effort": "high"}


async def test_fast_mode_uses_fast_limits():
    a, m = adapter(sse_message("ok", "end_turn"), effort_fast="low")
    await a.generate(MSGS, schema=None, thinking=False)
    assert m.sent["max_tokens"] == 10000
    assert m.sent["output_config"] == {"effort": "low"}


async def test_no_thinking_control_sends_no_thinking_fields():
    a, m = adapter(sse_message("ok", "end_turn"), thinking_control="none")
    await a.generate(MSGS, schema=None, thinking=True)
    assert "thinking" not in m.sent and "output_config" not in m.sent


async def test_max_tokens_maps_to_length():
    a, _ = adapter(sse_message("", "max_tokens", thinking="long thought"))
    r = await a.generate(MSGS, schema=None, thinking=True)
    assert (r.text, r.stop) == ("", "length")


async def test_refusal_maps():
    a, _ = adapter(sse_message("", "refusal"))
    r = await a.generate(MSGS, schema=None, thinking=True)
    assert r.stop == "refusal"


async def test_unknown_stop_reason_maps_to_other():
    a, _ = adapter(sse_message("x", "pause_turn"))
    assert (await a.generate(MSGS, schema=None, thinking=True)).stop == "other"


async def test_structured_parse():
    payload = json.dumps({"verdict": "write", "questions": []})
    a, m = adapter(sse_message(payload, "end_turn"))
    r = await a.generate(MSGS, schema=DocAnalysisLike, thinking=True)
    assert isinstance(r.parsed, DocAnalysisLike)
    assert r.parsed.verdict == "write"
    assert r.text == payload and r.stop == "complete"
    fmt = m.sent["output_config"]["format"]
    assert fmt["type"] == "json_schema"
    assert fmt["schema"]["additionalProperties"] is False
    assert m.sent["output_config"]["effort"] == "medium"


@pytest.mark.parametrize(
    "bad", ["not json at all", '{"verdict": 3}', '{"verdict": "w"']
)
async def test_bad_structured_output_never_raises(bad):
    a, _ = adapter(sse_message(bad, "end_turn"))
    r = await a.generate(MSGS, schema=DocAnalysisLike, thinking=True)
    assert r.parsed is None and r.text == bad and r.stop == "complete"


async def test_truncated_structured_output_keeps_length():
    a, _ = adapter(sse_message('{"verdict": "wr', "max_tokens"))
    r = await a.generate(MSGS, schema=DocAnalysisLike, thinking=True)
    assert r.parsed is None and r.stop == "length"


def test_make_adapter_dispatch():
    assert isinstance(make_adapter(ep("a")), OpenAICompatibleAdapter)
    assert isinstance(make_adapter(ep_claude()), AnthropicAdapter)
    unknown = ep("a").model_copy(update={"provider": "nope"})
    with pytest.raises(ValueError, match="nope"):
        make_adapter(unknown)


def test_api_client_uses_entry_key_and_base_url():
    a = AnthropicAdapter(
        ep_claude(base_url="http://claude.test"), env={"ANTHROPIC_API_KEY": "sk-x"}
    )
    c = a._client
    assert type(c) is AsyncAnthropic
    assert c.api_key == "sk-x" and str(c.base_url).startswith("http://claude.test")


def test_empty_key_falls_back_to_sdk_default(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "from-sdk-env")
    a = AnthropicAdapter(ep_claude(), env={"ANTHROPIC_API_KEY": ""})
    assert a._client.api_key == "from-sdk-env"


def test_bedrock_client_chosen():
    a = AnthropicAdapter(
        ep_claude(platform="bedrock", aws_region="eu-west-1", api_key_env=None),
        env={},
    )
    assert isinstance(a._client, AsyncAnthropicBedrock)
    assert a._client.aws_region == "eu-west-1"


def test_bedrock_key_from_api_key_env(monkeypatch):
    monkeypatch.delenv("AWS_BEARER_TOKEN_BEDROCK", raising=False)
    a = AnthropicAdapter(
        ep_claude(
            platform="bedrock", aws_region="eu-west-1", api_key_env="MY_BEDROCK_KEY"
        ),
        env={"MY_BEDROCK_KEY": "bedrock-key"},
    )
    assert isinstance(a._client, AsyncAnthropicBedrock)
    assert a._client.api_key == "bedrock-key"


@pytest.mark.live
@pytest.mark.skipif(
    not os.environ.get("ANTHROPIC_API_KEY"), reason="ANTHROPIC_API_KEY not set"
)
async def test_live_claude_smoke():
    a = AnthropicAdapter(ep_claude(max_tokens_fast=200))
    r = await a.generate(
        [{"role": "user", "content": "Say hello in one word."}],
        schema=None,
        thinking=False,
    )
    assert r.text.strip()


async def test_usage_includes_cache_tokens():
    a, _ = adapter(
        sse_message(
            "ok",
            "end_turn",
            start_usage={
                "input_tokens": 100,
                "cache_creation_input_tokens": 20,
                "cache_read_input_tokens": 5,
                "output_tokens": 1,
            },
        )
    )
    r = await a.generate(MSGS, schema=None, thinking=False)
    assert r.usage == Usage(125, 40)
