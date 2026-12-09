import pytest

from tests.conftest import skip_live_items


class _Item:
    def __init__(self, *keywords):
        self.keywords = set(keywords)
        self.markers = []

    def add_marker(self, marker):
        self.markers.append(marker)


def test_live_items_are_skipped_without_run_live():
    live, plain = _Item("live", "pg"), _Item("pg")
    skip_live_items([live, plain], environ={})
    assert [m.name for m in live.markers] == ["skip"]
    assert "RUN_LIVE=1" in live.markers[0].kwargs["reason"]
    assert plain.markers == []


@pytest.mark.parametrize("value", ["0", "", "true"])
def test_only_exactly_one_enables_live(value):
    live = _Item("live")
    skip_live_items([live], environ={"RUN_LIVE": value})
    assert len(live.markers) == 1


def test_run_live_one_leaves_live_items_alone():
    live = _Item("live")
    skip_live_items([live], environ={"RUN_LIVE": "1"})
    assert live.markers == []
