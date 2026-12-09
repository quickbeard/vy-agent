"""A first test, so the suite and its coverage gate have something to run until spec 002."""

import pytest

from vy_agent import main


def test_main_prints_a_greeting(capsys: pytest.CaptureFixture[str]) -> None:
    main()
    assert capsys.readouterr().out == "Hello from vy-agent!\n"
