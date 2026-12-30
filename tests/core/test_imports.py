"""What the core may import: the standard library and itself, and nothing else.

`lint-imports` holds a list of what the core may not import, and a list of that kind lets a new
dependency in until someone adds it. This test is the other way round: anything not allowed is
refused, so a new import into the core is a reviewed change to this file.
"""

import ast
import sys
from pathlib import Path

import pytest

CORE = Path(__file__).parents[2] / "src" / "vy_agent" / "core"
# Beyond the standard library, the core imports itself and nothing else.
ALLOWED = ("vy_agent.core",)


def foreign_imports(source: str) -> list[str]:
    """The modules a file imports that are neither the standard library's nor the core's."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # a relative import stays inside the package it is written in
                continue
            names = [node.module or ""]
        else:
            continue
        found.extend(
            name
            for name in names
            if name.split(".")[0] not in sys.stdlib_module_names
            and not any(name == allowed or name.startswith(allowed + ".") for allowed in ALLOWED)
        )
    return found


def test_the_core_imports_the_standard_library_and_itself() -> None:
    files = sorted(CORE.rglob("*.py"))
    assert files
    for file in files:
        assert foreign_imports(file.read_text()) == [], file.name


@pytest.mark.parametrize(
    ("line", "found"),
    [
        ("import structlog", ["structlog"]),
        ("import jwt", ["jwt"]),
        ("from pydantic import BaseModel", ["pydantic"]),
        ("from vy_agent.settings import Settings", ["vy_agent.settings"]),
        ("from vy_agent import pod", ["vy_agent"]),
        ("import os, redis.asyncio", ["redis.asyncio"]),
        ("def late():\n    import aiohttp", ["aiohttp"]),
        ("from vy_agent.core.inbound import Inbound", []),
        ("from dataclasses import dataclass", []),
    ],
)
def test_an_import_from_outside_is_found(line: str, found: list[str]) -> None:
    assert foreign_imports(line) == found
