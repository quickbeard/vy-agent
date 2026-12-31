"""Who the agent answers (FR-073; data-model.md, `Inbound.sender_object_id`)."""

import pytest

from vy_agent.core.ports import Users
from vy_agent.guards.users import AllowedUsers, Everyone, users_for
from vy_agent.settings import Settings

ANALYST = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"
SOMEONE_ELSE = "cccccccc-3333-4333-8333-cccccccccccc"
BOT = {
    "VY_CLIENT_ID": "11111111-1111-1111-1111-111111111111",
    "VY_TENANT_ID": "22222222-2222-2222-2222-222222222222",
    "VY_CLIENT_SECRET": "made-up-secret-value",
}


def _settings(monkeypatch: pytest.MonkeyPatch, **env: str) -> Settings:
    import os

    for name in list(os.environ):
        if name.startswith("VY_"):
            monkeypatch.delenv(name)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return Settings(_env_file=None)  # pyright: ignore[reportCallIssue]  # pydantic-settings' own argument


def test_a_sender_on_the_list_is_a_user_and_one_off_it_is_not() -> None:
    users = AllowedUsers([ANALYST])
    assert users.allows(ANALYST)
    assert not users.allows(SOMEONE_ELSE)


def test_a_sender_with_no_directory_object_id_is_not_a_user() -> None:
    users = AllowedUsers([ANALYST])
    assert not users.allows(None)
    assert not users.allows("")


def test_letter_case_does_not_decide_who_is_a_user() -> None:
    assert AllowedUsers([ANALYST.upper()]).allows(ANALYST)
    assert AllowedUsers([ANALYST]).allows(ANALYST.upper())


def test_the_id_teams_gives_a_bot_for_a_person_is_never_on_the_list() -> None:
    assert not AllowedUsers([ANALYST]).allows("29:1abcDEF-user_id-with:colon")


def test_an_empty_list_answers_no_one() -> None:
    users = AllowedUsers([])
    assert not users.allows(ANALYST)
    assert not users.allows(None)


def test_the_assistant_has_no_list_and_passes_everyone(monkeypatch: pytest.MonkeyPatch) -> None:
    users = users_for(_settings(monkeypatch, VY_ALLOWED_CONVERSATIONS="19:a@thread.v2", **BOT))
    assert isinstance(users, Everyone)
    assert users.allows(SOMEONE_ELSE)
    assert users.allows(None)


def test_the_investigator_answers_its_list(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(
        monkeypatch,
        VY_PROFILE="investigator",
        VY_ALLOWED_CONVERSATIONS="19:a@thread.v2",
        VY_AGENT_ALLOWED_USERS=ANALYST,
        **BOT,
    )
    users = users_for(settings)
    assert isinstance(users, AllowedUsers)
    assert users.allows(ANALYST)
    assert not users.allows(SOMEONE_ELSE)


def test_the_local_mode_passes_everyone_whatever_the_list_says(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # No credentials, so no Teams: the list is ignored, as the list of conversations is (FR-018).
    settings = _settings(monkeypatch, VY_PROFILE="investigator", VY_AGENT_ALLOWED_USERS=ANALYST)
    assert settings.local_mode
    users = users_for(settings)
    assert users.allows(SOMEONE_ELSE)
    assert users.allows(None)


def test_a_profile_nobody_thought_of_meets_the_list_and_not_everyone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The cases that pass everyone are the two that are named. Anything else answers its list,
    # and an empty list answers no one.
    settings = _settings(monkeypatch, VY_ALLOWED_CONVERSATIONS="19:a@thread.v2", **BOT)
    odd = settings.model_copy(update={"profile": "a third agent"})
    users = users_for(odd)
    assert isinstance(users, AllowedUsers)
    assert not users.allows(ANALYST)


@pytest.mark.parametrize("users", [AllowedUsers([ANALYST]), Everyone()])
def test_both_are_what_the_core_asks_for(users: Users) -> None:
    assert isinstance(users.allows(ANALYST), bool)
