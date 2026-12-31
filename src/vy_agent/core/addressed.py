"""Whether a message is addressed to Vy (spec 002, FR-004, FR-067).

Teams delivers every message of a conversation Vy is installed in, and almost none is for Vy. This
check decides which are, at step 6 of the order of checks, and a message that fails it goes no
further: it is not parsed, not deduplicated and not recorded (FR-005).

It reads the activity's mention entities and never its text. Text that reads "@Vy", typed or
pasted, names no one: only an entity that carries Vy's own ID does.
"""

from vy_agent.core.inbound import ConversationKind, Inbound, SenderKind


def is_addressed(inbound: Inbound) -> bool:
    """Whether this message is for Vy.

    A message from an app or a bot, Vy itself included, never is, whatever it mentions and in
    the one-on-one chat too. In the one-on-one chat a person's every message is. Anywhere else
    a message is addressed when one of its mention entities names Vy's own ID.
    """
    if inbound.sender_kind is not SenderKind.PERSON:
        return False
    if inbound.conversation_kind is ConversationKind.ONE_ON_ONE:
        return True
    return inbound.recipient_id is not None and inbound.recipient_id in inbound.mentioned_ids
