"""Guards for the exact LangGraph pins (the revert feature relies on internals)."""

import importlib.metadata
import tomllib
from pathlib import Path

# Bump only by following docs/upgrading-langgraph.md.
TESTED_VERSIONS: dict[str, str] = {
    "langgraph": "1.2.25",
    "langgraph-checkpoint": "4.3.2",
    "langgraph-checkpoint-postgres": "3.2.1",
}


def test_installed_langgraph_versions_are_the_tested_ones() -> None:
    for name, expected in TESTED_VERSIONS.items():
        installed = importlib.metadata.version(name)
        assert installed == expected, (
            f"{name} is {installed}, tested with {expected}. Re-run "
            "tests/graph/test_revert_behaviour.py and follow "
            "docs/upgrading-langgraph.md before changing TESTED_VERSIONS"
        )


def test_pyproject_pins_exactly_the_tested_versions() -> None:
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    deps = tomllib.loads(pyproject.read_text())["project"]["dependencies"]
    for name, version in TESTED_VERSIONS.items():
        assert f"{name}=={version}" in deps
