"""Text clean-up, before a command is matched (spec 002, FR-006; contracts/commands.md).

In this order, on the message's text and never on its HTML or a quote's preview:

1. each mention of Vy is removed, by the text its entity gives;
2. each quote placeholder whose ID is the ID of a quoted-reply entity on the same message is
   removed, wherever it sits and however many there are;
3. surrounding white space is trimmed.

Any other tag of a placeholder's form stays as text, and so do mentions of other people: what is
left is what the person typed, and it is passed to a command as it is.

The word after Vy's mention selects the command (FR-007). So outside the one-on-one chat a
command is looked for only when Vy's mention leads the text, once the quote placeholders are
gone: a mention that is not first selects nothing, whatever the first word is.
"""

import re
from collections.abc import Collection, Sequence

# A reply that quotes a message holds, in its text, a `quoted` tag with the quoted message's ID
# for each quote (research note, finding 7). The quoted words are not in the text.
_PLACEHOLDER = re.compile(r'<quoted\s+messageId="([^"<>]*)"\s*(?:/>|>\s*</quoted>)')


def _without_placeholders(text: str, quoted_ids: Collection[str]) -> str:
    if not quoted_ids:
        return text
    # An ID is compared as text. It comes off the wire and is never made into a pattern.
    return _PLACEHOLDER.sub(
        lambda found: "" if found.group(1) in quoted_ids else found.group(0), text
    )


def clean(
    text: str, *, own_mention_texts: Sequence[str] = (), quoted_ids: Collection[str] = ()
) -> str:
    """The text a command is matched in."""
    # One removal for each entity: a second run of the same characters with no entity of its
    # own is something a person typed, and it stays.
    for mention in own_mention_texts:
        if mention:
            text = text.replace(mention, "", 1)
    return _without_placeholders(text, quoted_ids).strip()


def leads_with_mention(
    text: str, *, own_mention_texts: Sequence[str] = (), quoted_ids: Collection[str] = ()
) -> bool:
    """Whether a mention of Vy comes first in the text, after any quote placeholders."""
    start = _without_placeholders(text, quoted_ids).lstrip()
    return any(mention and start.startswith(mention) for mention in own_mention_texts)
