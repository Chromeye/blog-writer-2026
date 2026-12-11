import json
from pathlib import Path

from blog_agent.api.openapi import openapi_json

FRONTEND_SCHEMA = Path(__file__).resolve().parents[3] / "frontend" / "openapi.json"


def _ref_name(node: dict) -> str:
    if "$ref" in node:
        return node["$ref"].rsplit("/", 1)[-1]
    for key in ("anyOf", "oneOf"):
        for alt in node.get(key, []):
            if "$ref" in alt:
                return alt["$ref"].rsplit("/", 1)[-1]
    raise AssertionError(f"no $ref in {node}")


def test_frontend_schema_is_current() -> None:
    assert json.loads(openapi_json()) == json.loads(FRONTEND_SCHEMA.read_text()), (
        "run `pnpm gen:api` in frontend/"
    )


def test_export_needs_no_env(monkeypatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    schema = json.loads(openapi_json())
    assert "/api/articles/{article_id}/revert" in schema["paths"]


def test_question_payload_is_typed() -> None:
    schemas = json.loads(openapi_json())["components"]["schemas"]
    article = schemas["Article"]["properties"]
    assert _ref_name(article["pending_interrupt"]) == "PendingQuestion"
    options = schemas["PendingQuestion"]["properties"]["options"]
    assert _ref_name(options["items"]) == "Option"
    assert "needs_text" in schemas["Option"]["properties"]
    assert _ref_name(article["sources"]["items"]) == "Source"
    chat_options = schemas["ChatMessage"]["properties"]["options"]
    assert _ref_name(chat_options["anyOf"][0]["items"]) == "Option"
