"""`echo`: the first of the walking skeleton's two diagnostic commands (spec 002, FR-060;
research.md R20; contracts/commands.md).

It replies in the conversation with the text that follows it, as plain text, cut at a set length.
It exists to show that a request reaches Vy and that its reply comes back, and it is registered
only when the environment is not `production`: the composition root decides that, not this file.

It is added through the same registration a later feature uses (SC-010).
"""

from vy_agent.core.inbound import Request
from vy_agent.core.ports import Commands, Replier

ECHO_LIMIT = 1000
# An empty message can't be posted, and a failed send would read as a fault of Vy's.
NOTHING_TO_ECHO = "There is nothing to echo."


async def echo(request: Request, replier: Replier) -> None:
    await replier.send(request.text[:ECHO_LIMIT] or NOTHING_TO_ECHO)


def register(commands: Commands) -> None:
    commands.register("echo", echo)
