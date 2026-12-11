import uuid

import pytest

from blog_agent.llm.registry import ModelChoice

pytestmark = pytest.mark.pg


async def test_article_usage_groups_by_role_and_model(make_client):
    async with make_client() as (c, deps):
        repo = deps.repo
        art = await repo.create_article(
            "AI video", "streameye", "Nick", ModelChoice("think-a", "fast-a")
        )
        other = await repo.create_article(
            "Other", "streameye", "", ModelChoice("think-a", "fast-a")
        )
        await repo.add_llm_call(art.id, "query_gen", "fast-a", 100, 10, 0.0)
        await repo.add_llm_call(art.id, "query_gen", "fast-a", 200, 20, 0.0)
        await repo.add_llm_call(art.id, "analyser", "think-a", 1000, 50, 0.25)
        await repo.add_llm_call(art.id, "analyser", "fast-a", 10, 1, 0.0)
        await repo.add_llm_call(art.id, "writer", "think-a", 500, 400, 0.125)
        await repo.add_llm_call(other.id, "writer", "think-a", 9, 9, 9.0)

        r = await c.get(f"/api/articles/{art.id}/usage")
        assert r.status_code == 200
        assert r.json() == [
            {
                "role": "query_gen",
                "model_id": "fast-a",
                "calls": 2,
                "input_tokens": 300,
                "output_tokens": 30,
                "cost_usd": 0.0,
            },
            {
                "role": "analyser",
                "model_id": "fast-a",
                "calls": 1,
                "input_tokens": 10,
                "output_tokens": 1,
                "cost_usd": 0.0,
            },
            {
                "role": "analyser",
                "model_id": "think-a",
                "calls": 1,
                "input_tokens": 1000,
                "output_tokens": 50,
                "cost_usd": 0.25,
            },
            {
                "role": "writer",
                "model_id": "think-a",
                "calls": 1,
                "input_tokens": 500,
                "output_tokens": 400,
                "cost_usd": 0.125,
            },
        ]


async def test_article_usage_empty_list_without_calls(make_client):
    async with make_client() as (c, deps):
        art = await deps.repo.create_article(
            "AI video", "streameye", "", ModelChoice("think-a", "fast-a")
        )
        r = await c.get(f"/api/articles/{art.id}/usage")
        assert r.status_code == 200
        assert r.json() == []


async def test_article_usage_404_for_unknown_article(make_client):
    async with make_client() as (c, _deps):
        r = await c.get(f"/api/articles/{uuid.uuid4()}/usage")
        assert r.status_code == 404
        assert r.json() == {"detail": "No such article"}
