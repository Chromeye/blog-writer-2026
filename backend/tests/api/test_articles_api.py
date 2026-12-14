import asyncio
import json
from urllib.parse import unquote
from uuid import UUID, uuid4

import pytest

from tests.fakes import ok, script

pytestmark = pytest.mark.pg

TIMEOUT = 20


async def create(c, **kw):
    body = {"topic": "AI video", "company": "streameye", "author": "Nick", **kw}
    return await c.post("/api/articles", json=body)


async def settle(deps, article_id):
    await asyncio.wait_for(deps.manager.wait(UUID(article_id)), TIMEOUT)


def assert_value_error(detail):
    """422s all have FastAPI's list shape."""
    assert isinstance(detail, list) and len(detail) == 1
    assert set(detail[0]) == {"loc", "msg", "type"}
    assert detail[0]["type"] == "value_error" and isinstance(detail[0]["loc"], list)


async def detail(c, aid):
    return (await c.get(f"/api/articles/{aid}")).json()


async def at_plan(c, deps, **kw):
    r = await create(c, **kw)
    assert r.status_code == 201
    aid = r.json()["id"]
    await settle(deps, aid)
    return aid


async def completed(c, deps, **kw):
    aid = await at_plan(c, deps, **kw)
    r = await c.post(f"/api/articles/{aid}/reply", json={"option": "approve"})
    assert r.status_code == 202
    await settle(deps, aid)
    assert (await detail(c, aid))["article"]["status"] == "completed"
    return aid


async def test_create_runs_to_plan(make_client):
    async with make_client(script()) as (c, deps):
        r = await create(c)
        assert r.status_code == 201
        aid = r.json()["id"]
        await settle(deps, aid)
        d = await detail(c, aid)
        assert d["article"]["status"] == "needs_input"
        assert d["article"]["pending_interrupt"]["kind"] == "plan_approval"
        assert d["messages"][-1]["options"][0]["id"] == "approve"


async def test_create_validation(make_client):
    async with make_client() as (c, _deps):
        assert (await create(c, company="../secret")).status_code == 422
        unknown = await create(c, company="acme")
        assert unknown.status_code == 422
        assert_value_error(unknown.json()["detail"])
        assert unknown.json()["detail"][0]["loc"] == ["body", "company"]
        assert (await create(c, topic="   ")).status_code == 422
        assert (await create(c, topic="x" * 501)).status_code == 422
        assert (await create(c, author="a" * 101)).status_code == 422
        assert (await c.get("/api/articles")).json()["items"] == []


async def test_create_needs_enabled_models(make_client):
    from tests.fakes import ep

    async with make_client(models={"think-a": ep("think-a", use_for=["thinking"])}) as (
        c,
        _deps,
    ):
        r = await create(c)
        assert r.status_code == 422
        assert_value_error(r.json()["detail"])
        assert r.json()["detail"][0]["loc"] == ["settings"]
        assert (await c.get("/api/articles")).json()["items"] == []


async def test_full_flow_and_export(make_client):
    async with make_client(script()) as (c, deps):
        aid = await completed(c, deps)
        r = await c.get(f"/api/articles/{aid}/export.md")
        assert r.status_code == 200
        assert r.headers["content-type"] == "text/markdown; charset=utf-8"
        assert r.headers["content-disposition"] == (
            "attachment; filename=\"ai-video.md\"; filename*=UTF-8''ai-video.md"
        )
        assert r.text.startswith('---\ntitle: "AI video"\n')
        assert r.text.endswith("ARTICLE\n")
        assert '\nauthor: "Nick"\ncompany: "streameye"\n' in r.text
        assert "\n---\n\nARTICLE" in r.text


async def test_export_front_matter_is_json_encoded(make_client):
    title = 'He said "hi": café'
    async with make_client(script()) as (c, deps):
        aid = await completed(c, deps, topic=title)
        r = await c.get(f"/api/articles/{aid}/export.md")
        assert r.status_code == 200
        line = r.text.split("\n")[1]
        assert line.startswith("title: ")
        assert json.loads(line.removeprefix("title: ")) == title
        assert "café" in line  # not \u-escaped
        disp = r.headers["content-disposition"]
        assert disp == (
            'attachment; filename="he-said-hi-caf.md"; '
            "filename*=UTF-8''he-said-hi-caf%C3%A9.md"
        )
        disp.encode("ascii")


async def test_export_filename_keeps_non_ascii_titles(make_client):
    async with make_client(script()) as (c, deps):
        aid = await completed(c, deps, topic='日本語\r\n"x" テスト')
        disp = (await c.get(f"/api/articles/{aid}/export.md")).headers[
            "content-disposition"
        ]
    assert disp.startswith("attachment; filename=\"x.md\"; filename*=UTF-8''")
    utf8 = disp.split("filename*=UTF-8''")[1]
    assert unquote(utf8) == "日本語-x-テスト.md"
    assert not any(ch in disp for ch in "\r\n") and disp.count('"') == 2


async def test_reply_rejects_bad_payloads(make_client):
    async with make_client(script()) as (c, deps):
        aid = await at_plan(c, deps)
        n = len((await detail(c, aid))["messages"])
        for body in ({"option": "nope"}, {}):
            r = await c.post(f"/api/articles/{aid}/reply", json=body)
            assert r.status_code == 422
            assert_value_error(r.json()["detail"])
            assert len((await detail(c, aid))["messages"]) == n
        assert (
            await c.post(f"/api/articles/{aid}/reply", json={"author": "a" * 101})
        ).status_code == 422
        big = await c.post(f"/api/articles/{aid}/reply", json={"text": "x" * 10_001})
        assert big.status_code == 422  # rejected by the schema, before the manager
        assert (await detail(c, aid))["article"]["status"] == "needs_input"
        schema = (await c.get("/openapi.json")).json()["components"]["schemas"]
        assert schema["Reply"]["properties"]["text"]["anyOf"][0]["maxLength"] == 10_000
        r = await c.post(f"/api/articles/{aid}/reply", json={"option": "approve"})
        assert r.status_code == 202
        await settle(deps, aid)
        # At finished, cancel is not an offered option.
        d = await detail(c, aid)
        assert d["article"]["pending_interrupt"]["kind"] == "finished"
        n = len(d["messages"])
        r = await c.post(f"/api/articles/{aid}/reply", json={"option": "cancel"})
        assert r.status_code == 422
        assert len((await detail(c, aid))["messages"]) == n


async def test_agent_review_reply_on_a_completed_article(make_client):
    llm = script(
        writer=[ok("ARTICLE"), ok("ARTICLE 2")],
        validator=[ok("_PASS_"), ok("- fix it"), ok("_PASS_")],
    )
    async with make_client(llm) as (c, deps):
        aid = await completed(c, deps)
        d = await detail(c, aid)
        assert d["article"]["pending_interrupt"]["options"] == [
            {"id": "agent_review", "label": "Review with the agent"}
        ]
        r = await c.post(f"/api/articles/{aid}/reply", json={"option": "agent_review"})
        assert r.status_code == 202
        assert r.json()["status"] == "editing"
        await settle(deps, aid)
        d = await detail(c, aid)
        assert d["article"]["status"] == "completed"
        assert d["article"]["article_md"] == "ARTICLE 2"
        users = [m["text"] for m in d["messages"] if m["role"] == "user"]
        assert users[-1] == "Review with the agent"


async def test_reply_retry_cancel_conflicts(make_client):
    async with make_client(script()) as (c, deps):
        aid = await at_plan(c, deps)
        r = await c.post(f"/api/articles/{aid}/retry")
        assert r.status_code == 409 and isinstance(r.json()["detail"], str)
        r = await c.post(f"/api/articles/{aid}/cancel")
        assert r.status_code == 200 and r.json()["status"] == "cancelled"
        r = await c.post(f"/api/articles/{aid}/reply", json={"option": "approve"})
        assert r.status_code == 409
        assert (await c.post(f"/api/articles/{aid}/cancel")).status_code == 409

    async with make_client(script()) as (c, deps):
        aid = await completed(c, deps)
        r = await c.post(f"/api/articles/{aid}/cancel")
        assert r.status_code == 409 and isinstance(r.json()["detail"], str)


async def test_delete_article(make_client):
    async with make_client(script()) as (c, deps):
        aid = await at_plan(c, deps)
        assert (await c.delete(f"/api/articles/{aid}")).status_code == 204
        assert (await c.get(f"/api/articles/{aid}")).status_code == 404
        assert (await c.delete(f"/api/articles/{aid}")).status_code == 404
        ids = [i["id"] for i in (await c.get("/api/articles")).json()["items"]]
        assert aid not in ids


async def test_list_counters_and_404(make_client):
    one = script()
    two = script(
        query_gen=one["query_gen"] * 2,
        query_select=one["query_select"] * 2,
        analyser=one["analyser"][:1] * 2,
    )
    async with make_client(two) as (c, deps):
        a = await at_plan(c, deps, topic="Alpha topic")
        await create(c, topic="Beta topic")
        for aid in [i["id"] for i in (await c.get("/api/articles")).json()["items"]]:
            await settle(deps, aid)
        d = (await c.get("/api/articles")).json()
        assert len(d["items"]) == 2 and d["counters"]["total"] == 2
        assert d["counters"]["in_progress"] == 2
        r = (await c.get("/api/articles", params={"q": "nomatch"})).json()
        assert r["items"] == [] and r["counters"]["total"] == 2
        r = (await c.get("/api/articles", params={"sort": "title_asc"})).json()
        assert [i["title"] for i in r["items"]] == ["Alpha topic", "Beta topic"]
        assert (
            await c.get("/api/articles", params={"sort": "bogus"})
        ).status_code == 422
        missing = uuid4()
        for method, path in (
            ("GET", ""),
            ("POST", "/reply"),
            ("POST", "/retry"),
            ("POST", "/cancel"),
            ("DELETE", ""),
            ("GET", "/export.md"),
        ):
            r = await c.request(
                method,
                f"/api/articles/{missing}{path}",
                json={"option": "approve"} if path == "/reply" else None,
            )
            assert r.status_code == 404, (method, path)
        assert (await c.get("/api/articles/not-a-uuid")).status_code == 422
        assert (await c.get(f"/api/articles/{a}/export.md")).status_code == 409


async def test_revert_returns_202_and_restores_the_finished_article(make_client):
    llm_script = script(
        writer=[ok("ARTICLE"), RuntimeError("boom")], validator=[ok("_PASS_")]
    )
    async with make_client(llm_script) as (c, deps):
        aid = await completed(c, deps)
        r = await c.post(
            f"/api/articles/{aid}/reply",
            json={"text": "Shorter please", "author": "Ana"},
        )
        assert r.status_code == 202
        await settle(deps, aid)
        assert (await detail(c, aid))["article"]["status"] == "failed"

        r = await c.post(f"/api/articles/{aid}/revert")
        assert r.status_code == 202 and r.json()["status"] == "queued"
        await settle(deps, aid)
        a = (await detail(c, aid))["article"]
        assert a["status"] == "completed" and a["article_md"] == "ARTICLE"
        assert a["pending_interrupt"]["kind"] == "finished"


async def test_revert_conflicts_and_not_found(make_client):
    async with make_client(script()) as (c, deps):
        r = await c.post(f"/api/articles/{uuid4()}/revert")
        assert r.status_code == 404 and isinstance(r.json()["detail"], str)
        aid = await at_plan(c, deps)
        r = await c.post(f"/api/articles/{aid}/revert")
        assert r.status_code == 409 and isinstance(r.json()["detail"], str)

    async with make_client(script()) as (c, deps):
        aid = await completed(c, deps)
        r = await c.post(f"/api/articles/{aid}/revert")
        assert r.status_code == 409 and isinstance(r.json()["detail"], str)


async def test_revert_is_in_the_openapi_schema(make_client):
    async with make_client() as (c, _deps):
        paths = (await c.get("/openapi.json")).json()["paths"]
        assert "post" in paths["/api/articles/{article_id}/revert"]


# --- monthly spend cap ------------------------------------------------------------

CAP_MESSAGE = (
    "Monthly budget reached ($60.00 of $50.00). "
    "Articles using only local models still work."
)


async def overspend(deps, amount=60.0):
    from blog_agent.llm.registry import ModelChoice

    a = await deps.repo.create_article(
        "spend", "streameye", "", ModelChoice("think-a", "fast-a")
    )
    await deps.repo.add_llm_call(a.id, "writer", "think-a", 1, 1, amount)
    await deps.repo.delete_article(a.id)  # spend stays; the list is empty again


async def test_create_refused_at_cap(make_client):
    async with make_client(script(), spend_cap=50.0) as (c, deps):
        await overspend(deps)
        r = await create(c)
        assert r.status_code == 409
        assert r.json()["detail"] == CAP_MESSAGE
        assert (await c.get("/api/articles")).json()["items"] == []


async def test_create_allowed_at_cap_with_local_models(make_client):
    from tests.fakes import ep

    local = {"local": True, "price_in_per_mtok": None, "price_out_per_mtok": None}
    models = {
        "think-a": ep("think-a", use_for=["thinking"], **local),
        "fast-a": ep("fast-a", use_for=["fast"], **local),
    }
    async with make_client(script(), models=models, spend_cap=50.0) as (c, deps):
        await overspend(deps)
        r = await create(c)
        assert r.status_code == 201
        await settle(deps, r.json()["id"])


async def test_reply_409_at_cap(make_client):
    async with make_client(script(), spend_cap=50.0) as (c, deps):
        aid = await at_plan(c, deps)
        await overspend(deps)
        r = await c.post(f"/api/articles/{aid}/reply", json={"option": "approve"})
        assert r.status_code == 409 and r.json()["detail"] == CAP_MESSAGE
        a = (await detail(c, aid))["article"]
        assert (a["status"], a["pending_interrupt"]["kind"]) == (
            "needs_input",
            "plan_approval",
        )
