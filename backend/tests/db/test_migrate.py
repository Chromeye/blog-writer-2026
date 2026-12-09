import pytest

from blog_agent.db.migrate import migrate

pytestmark = pytest.mark.pg


async def test_migrate_is_idempotent(pool):
    assert await migrate(pool) == 1
    assert await migrate(pool) == 1
