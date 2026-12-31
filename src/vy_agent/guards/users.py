"""Who the agent answers (spec 002, FR-073).

The investigator answers a message addressed to it only when its sender is one of its users: a
person whose directory object ID is in `VY_AGENT_ALLOWED_USERS`. A deployment makes the
investigator's app available to the same people in Teams, which Vy can't see, so this list is a
second control kept by other hands, and not a copy of the first. It is a set in memory: the check
is made on every message addressed to the agent, so it costs no call and can't fail.

The assistant has no list, and in the local mode, with no credentials and so no Teams, the list is
ignored (FR-018). Both pass every sender.
"""

from collections.abc import Iterable

from vy_agent.core.ports import Users
from vy_agent.settings import Settings


class AllowedUsers:
    """The investigator's users, by directory object ID."""

    def __init__(self, object_ids: Iterable[str]) -> None:
        self._object_ids = frozenset(object_id.lower() for object_id in object_ids)

    def allows(self, sender_object_id: str | None) -> bool:
        # A sender that carries no directory object ID is not one of the users.
        return sender_object_id is not None and sender_object_id.lower() in self._object_ids


class Everyone:
    """The assistant's, and the local mode's: no list, and every sender passes."""

    def allows(self, sender_object_id: str | None) -> bool:
        del sender_object_id
        return True


def users_for(settings: Settings) -> Users:
    """The check of users for these settings."""
    if settings.profile == "investigator" and not settings.local_mode:
        return AllowedUsers(settings.agent_allowed_users)
    return Everyone()
