"""A pod's name for itself: one running instance of Vy."""

import secrets
import socket


def new_pod_id() -> str:
    """The host's name and a random suffix made at start, so that a container that restarts under
    the same name is a new pod (specs/002-bot-foundation/data-model.md)."""
    return f"{socket.gethostname()}-{secrets.token_hex(3)}"
