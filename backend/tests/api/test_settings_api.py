import pytest

from blog_agent.llm.registry import ModelChoice

pytestmark = pytest.mark.pg


async def test_settings_defaults_save_reset(make_client):
    async with make_client() as (c, _deps):
        s = (await c.get("/api/settings")).json()
        assert (s["word_target"], s["thinking_model"]) == (2000, "think-a")
        r = await c.put("/api/settings", json={**s, "word_target": 1500})
        assert (
            r.status_code == 200
            and (await c.get("/api/settings")).json()["word_target"] == 1500
        )
        assert (await c.post("/api/settings/reset")).json()["word_target"] == 2000
        assert (await c.get("/api/settings")).json()["word_target"] == 2000


async def test_settings_rejects_bad_values(make_client):
    async with make_client() as (c, _deps):
        s = (await c.get("/api/settings")).json()
        assert (
            await c.put("/api/settings", json={**s, "word_target": 10})
        ).status_code == 422
        bad = await c.put("/api/settings", json={**s, "thinking_model": "gone"})
        assert bad.status_code == 422 and "gone" in str(bad.json()["detail"])
        (err,) = bad.json()["detail"]  # FastAPI's list shape, like other 422s
        assert err["loc"] == ["body", "thinking_model"]
        assert err["type"] == "value_error" and "gone" in err["msg"]
        assert (await c.put("/api/settings", json={**s, "extra": 1})).status_code == 422


async def test_usage_endpoint(make_client):
    async with make_client() as (c, deps):
        a = await deps.repo.create_article(
            "t", "streameye", "", ModelChoice("think-a", "fast-a")
        )
        await deps.repo.add_llm_call(a.id, "writer", "think-a", 1000, 200, 0.0014)
        await deps.repo.add_llm_call(None, "writer", "gone-model", 10, 1, 0.5)
        u = (await c.get("/api/usage")).json()
        assert u["total_cost_usd"] == pytest.approx(0.5014)
        assert [m["label"] for m in u["models"]] == ["gone-model", "think-a"]
        assert (await c.get("/api/usage?month=2026-13")).status_code == 422
        assert (await c.get("/api/usage?month=2020-01")).json()["models"] == []
