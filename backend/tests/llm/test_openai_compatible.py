import json

import httpx2
import pytest
from pydantic import BaseModel

from blog_agent.llm.providers import openai_compatible as mod
from blog_agent.llm.providers.openai_compatible import (
    OpenAICompatibleAdapter,
    thinking_kwargs,
)
from blog_agent.llm.types import Usage
from tests.fakes import ep

URL = "http://llm.test/v1/chat/completions"
MSGS = [{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}]


class Verdict(BaseModel):
    verdict: str
    questions: list[str]


class Mock:
    """Minimal stand-in for respx: openai 3.x uses httpx2, which respx cannot patch."""

    def __init__(self) -> None:
        self.responses: list[dict] = []
        self.requests: list[httpx2.Request] = []

    @property
    def last(self) -> httpx2.Request:
        return self.requests[-1]

    def respond(self, body: dict) -> "Mock":
        self.responses.append(body)
        return self

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == URL
        self.requests.append(request)
        body = self.responses[0] if len(self.responses) == 1 else self.responses.pop(0)
        return httpx2.Response(200, json=body)


@pytest.fixture
def llm_mock(monkeypatch):
    m = Mock()
    real = mod.ChatOpenAI

    def build(**kw):
        client = httpx2.AsyncClient(transport=httpx2.MockTransport(m.handler))
        return real(http_async_client=client, **kw)

    monkeypatch.setattr(mod, "ChatOpenAI", build)
    return m


def completion(text: str, finish: str = "stop") -> dict:
    return {
        "id": "c1",
        "object": "chat.completion",
        "created": 0,
        "model": "m",
        "choices": [
            {
                "index": 0,
                "finish_reason": finish,
                "message": {"role": "assistant", "content": text},
            }
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


def test_thinking_kwargs():
    assert thinking_kwargs(ep("a", thinking_control="chat_template_kwargs"), False) == {
        "extra_body": {"chat_template_kwargs": {"enable_thinking": False}}
    }
    assert thinking_kwargs(ep("a", thinking_control="reasoning_effort"), True) == {
        "reasoning_effort": "medium"
    }
    assert thinking_kwargs(ep("a", thinking_control="reasoning_effort"), False) == {
        "reasoning_effort": "low"
    }
    assert thinking_kwargs(ep("a", thinking_control="none"), True) == {}


async def test_plain_call_sends_thinking_flag_and_maps_stop(llm_mock):
    llm_mock.respond(completion("hello"))
    a = OpenAICompatibleAdapter(ep("a", thinking_control="chat_template_kwargs"))
    r = await a.generate(MSGS, schema=None, thinking=False)
    assert (r.text, r.stop, r.parsed) == ("hello", "complete", None)
    body = json.loads(llm_mock.last.content)
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["max_tokens"] == 10000
    assert "max_completion_tokens" not in body
    assert body["messages"] == MSGS


async def test_thinking_uses_thinking_budget_and_temperature(llm_mock):
    llm_mock.respond(completion("x"))
    a = OpenAICompatibleAdapter(
        ep("a", thinking_control="chat_template_kwargs", temperature_thinking=0.6)
    )
    await a.generate(MSGS, schema=None, thinking=True)
    body = json.loads(llm_mock.last.content)
    assert body["max_tokens"] == 30000
    assert body["temperature"] == 0.6
    assert body["chat_template_kwargs"] == {"enable_thinking": True}


@pytest.mark.parametrize(("thinking", "budget"), [(True, 30000), (False, 10000)])
async def test_max_completion_tokens_field_for_openai(llm_mock, thinking, budget):
    """OpenAI's newer models refuse `max_tokens` (400 Unsupported parameter)."""
    llm_mock.respond(completion("x"))
    a = OpenAICompatibleAdapter(
        ep(
            "a",
            thinking_control="reasoning_effort",
            max_tokens_field="max_completion_tokens",
        )
    )
    await a.generate(MSGS, schema=None, thinking=thinking)
    body = json.loads(llm_mock.last.content)
    assert body["max_completion_tokens"] == budget
    assert "max_tokens" not in body


async def test_no_temperature_when_unset(llm_mock):
    llm_mock.respond(completion("x"))
    await OpenAICompatibleAdapter(ep("a")).generate(MSGS, schema=None, thinking=False)
    assert "temperature" not in json.loads(llm_mock.last.content)


async def test_reasoning_effort_sent(llm_mock):
    llm_mock.respond(completion("x"))
    a = OpenAICompatibleAdapter(ep("a", thinking_control="reasoning_effort"))
    await a.generate(MSGS, schema=None, thinking=True)
    assert json.loads(llm_mock.last.content)["reasoning_effort"] == "medium"


async def test_api_key_from_env_or_placeholder(llm_mock):
    llm_mock.respond(completion("x"))
    await OpenAICompatibleAdapter(ep("a", api_key_env="K"), {"K": "secret"}).generate(
        MSGS, schema=None, thinking=False
    )
    assert llm_mock.last.headers["authorization"] == "Bearer secret"
    await OpenAICompatibleAdapter(ep("a", api_key_env="K"), {"K": ""}).generate(
        MSGS, schema=None, thinking=False
    )
    assert llm_mock.last.headers["authorization"] == "Bearer not-needed"
    await OpenAICompatibleAdapter(ep("a"), {}).generate(
        MSGS, schema=None, thinking=False
    )
    assert llm_mock.last.headers["authorization"] == "Bearer not-needed"


async def test_length_with_empty_content(llm_mock):
    llm_mock.respond(completion("", finish="length"))
    r = await OpenAICompatibleAdapter(ep("a")).generate(
        MSGS, schema=None, thinking=True
    )
    assert (r.text, r.stop) == ("", "length")


@pytest.mark.parametrize(
    ("finish", "stop"), [("content_filter", "refusal"), ("tool_calls", "other")]
)
async def test_other_finish_reasons(llm_mock, finish, stop):
    llm_mock.respond(completion("x", finish=finish))
    r = await OpenAICompatibleAdapter(ep("a")).generate(
        MSGS, schema=None, thinking=False
    )
    assert r.stop == stop


async def test_structured_parse(llm_mock):
    llm_mock.respond(completion('{"verdict":"write","questions":[]}'))
    r = await OpenAICompatibleAdapter(ep("a")).generate(
        MSGS, schema=Verdict, thinking=False
    )
    assert isinstance(r.parsed, Verdict)
    assert r.parsed.verdict == "write"
    assert r.text == '{"verdict":"write","questions":[]}'
    body = json.loads(llm_mock.last.content)
    assert body["response_format"]["type"] == "json_schema"
    assert body["max_tokens"] == 10000


async def test_structured_parse_failure_returns_none(llm_mock):
    llm_mock.respond(completion("not json", finish="length"))
    r = await OpenAICompatibleAdapter(ep("a")).generate(
        MSGS, schema=Verdict, thinking=False
    )
    assert r.parsed is None
    assert (r.text, r.stop) == ("not json", "length")


async def test_structured_empty_content(llm_mock):
    llm_mock.respond(completion("", finish="length"))
    r = await OpenAICompatibleAdapter(ep("a")).generate(
        MSGS, schema=Verdict, thinking=True
    )
    assert (r.parsed, r.text, r.stop) == (None, "", "length")


async def test_reasoning_content_not_in_text(llm_mock):
    body = completion("answer")
    body["choices"][0]["message"]["reasoning_content"] = "thoughts"
    llm_mock.respond(body)
    r = await OpenAICompatibleAdapter(ep("a")).generate(
        MSGS, schema=None, thinking=True
    )
    assert r.text == "answer"


def test_construction_makes_no_request(llm_mock):
    OpenAICompatibleAdapter(ep("a"))
    assert llm_mock.requests == []


async def test_structured_invalid_json_with_stop_returns_none(llm_mock):
    llm_mock.respond(completion("not json"))
    r = await OpenAICompatibleAdapter(ep("a")).generate(
        MSGS, schema=Verdict, thinking=False
    )
    assert (r.parsed, r.text, r.stop) == (None, "not json", "complete")


async def test_usage_from_response(llm_mock):
    body = completion("hello")
    body["usage"] = {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150}
    llm_mock.respond(body)
    a = OpenAICompatibleAdapter(ep("a"))
    r = await a.generate(MSGS, schema=None, thinking=False)
    assert r.usage == Usage(120, 30)
    body = completion('{"verdict":"write","questions":[]}')
    body["usage"] = {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150}
    llm_mock.respond(body)
    r = await a.generate(MSGS, schema=Verdict, thinking=False)
    assert r.usage == Usage(120, 30)


async def test_usage_on_length_error(llm_mock):
    body = completion('{"verdict":', finish="length")
    body["usage"] = {"prompt_tokens": 200, "completion_tokens": 50, "total_tokens": 250}
    llm_mock.respond(body)
    r = await OpenAICompatibleAdapter(ep("a")).generate(
        MSGS, schema=Verdict, thinking=True
    )
    assert r.stop == "length"
    assert r.usage == Usage(200, 50)
