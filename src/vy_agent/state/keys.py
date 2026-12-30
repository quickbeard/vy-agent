"""The names of the records Vy shares between pods.

Every key starts with the deployment's prefix and a digest of the bot's client ID, written as a
hash tag: `vy:{<digest>}:…` (specs/002-bot-foundation/contracts/shared-state.md). The digest keeps
two bots that share a store out of each other's records, and as a hash tag it puts one bot's keys
in one slot, so a script that touches several of them runs on a clustered Redis as on a single one.

A claim's key is a digest too: of the conversation's ID and the activity's ID together, since a
Teams message ID is unique inside its conversation only. So no key names a conversation.
"""

import hashlib

LOCAL = "local"


def bot_digest(client_id: str) -> str:
    """The first 16 hexadecimal characters of the client ID's SHA-256, or `local` with none."""
    return hashlib.sha256(client_id.encode()).hexdigest()[:16] if client_id else LOCAL


def claim_digest(conversation_id: str, activity_id: str) -> str:
    """SHA-256 over the two IDs, each with its length before it, so that no two pairs collide."""
    joined = f"{len(conversation_id)}:{conversation_id}{len(activity_id)}:{activity_id}"
    return hashlib.sha256(joined.encode()).hexdigest()


class Keys:
    """Builds every key of one bot."""

    def __init__(self, prefix: str, client_id: str) -> None:
        self._start = f"{prefix}:{{{bot_digest(client_id)}}}:"

    def claim(self, conversation_id: str, activity_id: str) -> str:
        return f"{self._start}claim:{claim_digest(conversation_id, activity_id)}"
