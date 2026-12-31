"""The arrival log's two lines (FR-016, FR-065, R18; contracts/logs-and-counts.md)."""

from tests.conftest import CapturedLog
from tests.core.made_up import ANALYST, ANOTHER_CHAT, GROUP_CHAT, PERSON, group_message
from vy_agent.core.inbound import Arrival
from vy_agent.core.once import OncePer
from vy_agent.core.ports import ArrivalLog
from vy_agent.observability.logging import Arrivals


def test_an_arrival_is_one_line_of_ids_and_the_type(log: CapturedLog) -> None:
    arrivals: ArrivalLog = Arrivals()
    arrivals.arrived(group_message("made-up-marker words", arrival=Arrival(path="http")))
    (line,) = log.lines
    assert line == {
        "at": line["at"],
        "level": "info",
        "event": "arrived",
        "pod": "test-pod",
        "activity": "1798150291475",
        "conversation": GROUP_CHAT,
        "type": "message",
    }
    # Nothing of the text or the sender (FR-065).
    assert "made-up-marker" not in log.text
    assert PERSON not in log.text
    assert ANALYST not in log.text


def test_on_the_socket_path_an_arrival_names_its_envelope_connection_and_region(
    log: CapturedLog,
) -> None:
    arrival = Arrival(
        path="socket", envelope_id="made-up-envelope", connection="1a2b3c", region="emea"
    )
    Arrivals().arrived(group_message(arrival=arrival))
    (line,) = log.lines
    assert (line["envelope"], line["connection"], line["region"]) == (
        "made-up-envelope",
        "1a2b3c",
        "emea",
    )


def test_an_activity_with_no_id_or_no_arrival_still_has_its_line(log: CapturedLog) -> None:
    Arrivals().arrived(group_message(id=None))
    (line,) = log.lines
    assert "activity" not in line
    assert line["conversation"] == GROUP_CHAT


def test_an_unlisted_conversation_is_named_once_an_hour_and_by_its_id_alone(
    log: CapturedLog,
) -> None:
    now = [0.0]
    arrivals = Arrivals(unlisted_lines=OncePer(clock=lambda: now[0]))
    arrivals.unlisted(GROUP_CHAT)
    arrivals.unlisted(GROUP_CHAT)
    arrivals.unlisted(ANOTHER_CHAT)
    now[0] += 3600
    arrivals.unlisted(GROUP_CHAT)
    assert [line["conversation"] for line in log.events("unlisted")] == [
        GROUP_CHAT,
        ANOTHER_CHAT,
        GROUP_CHAT,
    ]
    first = log.events("unlisted")[0]
    assert set(first) == {"at", "level", "event", "pod", "conversation"}
