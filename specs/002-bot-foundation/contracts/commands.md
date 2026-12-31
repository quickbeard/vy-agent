# Contract: the delivery interface and commands

Two interfaces of the core. A delivery path is written against the first; a feature that adds a command is written against the second and touches nothing else (FR-002, FR-008). Signatures are a sketch in Python; the types are in [data-model.md](../data-model.md).

## The delivery interface

What a delivery path calls. Both paths call both, in this order, and nothing behind them knows which path called.

```python
class Handling(Protocol):
    def admit(self, inbound: Inbound) -> Admission: ...
    async def handle(self, inbound: Inbound, replier: Replier) -> Outcome: ...
```

- A path builds an `Inbound` only from an activity it has authenticated (step 1 of FR-066): on the HTTPS path a request whose Bot Service token validated, on the socket path a frame from a connection Vy opened. In the local mode step 1 is skipped (FR-018).
- `admit` runs steps 2 to 4. It is synchronous and does nothing slow. Its result decides the acknowledgement: an activity from another tenant is refused (HTTP 403, or the reply frame's 403), and every other activity is acknowledged, whatever becomes of it.
- The path acknowledges, then starts `handle` as a tracked task. On the socket path an activity may wait between the two calls for its connection's ready frame (FR-053).
- The path says on the `Inbound` when it received the activity, and starts `handle` only once it has acknowledged. So the start of `handle` is the acknowledgement as the core sees it, and the `request` line's times are taken from those two moments and from the first send that returns ([logs-and-counts.md](logs-and-counts.md)).
- `handle` runs steps 5 to 9, with step 6a between the addressed check and the claim, and never raises: a failure is the outcome `failed`. At step 6a it asks one interface of the core whether the sender is one of the agent's users (FR-073):

  ```python
  class Users(Protocol):
      # The investigator's answers from its list. The assistant's, and the local mode's, pass everyone.
      def allows(self, sender_object_id: str | None) -> bool: ...
  ```
- An invoke is answered by the path with "not implemented" (the spec's assumptions), and counted by type.

What a delivery path offers the composition root:

```python
class Delivery(Protocol):
    # Returns once the path can take activities, or stands by.
    async def start(self, handling: Handling) -> None: ...

    # The path's part of the stop sequence.
    async def stop(self, budget: float) -> None: ...

    # Computed from state, never a timer.
    def readiness(self) -> Readiness: ...
```

A third path, such as a relay, is a third implementation of `Delivery` (the spec's assumptions).

## Registering a command

```python
Handler = Callable[[Request, Replier], Awaitable[None]]


class Commands(Protocol):
    def register(self, name: str, handler: Handler) -> None: ...
```

- A name is one word, a lower-case word of letters, digits and underscores that starts with a letter, at most 40, and a name of another form is an error at start: the log and the counts take a command's name in that form only ([logs-and-counts.md](logs-and-counts.md)). It is matched without regard to case against the first word after Vy's mention, or the first word of a one-on-one message. Nothing is guessed: a word that is not a registered name gets the fixed line that lists the names (FR-007). Where a mention is needed it comes first, after any quote placeholders: a mention that is not first selects no command, whatever the first word is.
- Registration happens once, in the composition root, before Vy takes an activity. Registering a name twice is an error at start.
- The handler is given a `Request` (who asked, by the ID Teams gives and by the directory object ID where there is one, where, the conversation's kind, the text after the command word, the activity's ID) and a `Replier`. It is not given the activity, the path, the mentions or the SDK.
- A handler that raises, or that outlives `VY_HANDLER_SECONDS`, ends in the outcome `failed`: the requester gets the fixed error, and the failure is recorded by the exception's type, never its text (FR-012).

```python
class Replier(Protocol):
    # Plain text, to the conversation the request came from.
    async def send(self, text: str) -> None: ...
```

- `send` posts text with the activity's text format set to plain, and with no entities and no attachments. Teams renders a bot's text as Markdown unless the format says otherwise, so without it an `echo` of a Markdown link would be a link, and of a Markdown image a picture that every reader's client fetches. A test sends a line of Markdown and checks the format on the wire.
- It may be called more than once, and after the activity was acknowledged.
- It raises when the reply can't be sent, as for an activity that carried no reply address. That is the handler's failure and the outcome `failed`: an activity is acknowledged and handled whether or not a reply to it could be sent.
- Private delivery, editing and deleting are spec 004's additions to this interface.

## Text clean-up, before a command is matched

In this order (FR-006), on the message's text and never on its HTML or a quote's preview:

1. each mention of Vy is removed, by the text its entity gives;
2. each quote placeholder whose ID is the ID of a quoted-reply entity on the same message is removed, wherever it sits and however many there are;
3. surrounding white space is trimmed.

Any other tag of a placeholder's form stays as text. Mentions of other people stay as text.

## Vy's fixed lines in this feature

In English (the spec's assumptions). None carries content from a message.

| When | Line |
|---|---|
| No registered command matched | "I don't know that command. I can do: `<names>`." The names are in one order, with commas between them. With no command at all, as production in this feature, the first sentence alone |
| The switch is on | "Vy is switched off for now. Please try again later." |
| A handler failed | "Something went wrong on my side. Please try again." |
| The text is over the limit | "That message is too long for me to handle." |
| The pod is at its bound of requests | "I'm busy right now. Please try again in a moment." |

The wording may change in implementation; that each is fixed, short and free of content may not. Each is bounded: at most 8 fixed lines are being sent at one time, and a conversation gets one of each kind in 30 s (FR-071).

## The two diagnostic commands

Registered only when the environment is not `production` (FR-060).

| Command | Where | Reply |
|---|---|---|
| `echo <text>` | anywhere Vy is addressed | `<text>` as plain text, cut at 1,000 characters. With nothing after it, a fixed line that says there is nothing to echo, since an empty message can't be posted |
| `read` | a group chat | three counts: messages read, members, members with a visible-history date. In a one-on-one chat, a line that says it works in group chats |
