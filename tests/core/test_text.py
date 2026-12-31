"""Text clean-up, before a command is matched (FR-006; data-model.md `Inbound.quoted_ids`,
`Inbound.own_mention_texts`; contracts/commands.md)."""

import pytest

from vy_agent.core.text import clean, leads_with_mention

MENTION = "<at>Vy</at>"
QUOTED = "1798150291475"
ANOTHER_QUOTED = "1798150299999"


def _placeholder(message_id: str) -> str:
    return f'<quoted messageId="{message_id}"></quoted>'


def test_vys_mention_is_removed() -> None:
    assert clean(f"{MENTION} echo hello", own_mention_texts=(MENTION,)) == "echo hello"


def test_vys_mention_is_removed_wherever_it_sits() -> None:
    assert clean(f"echo hello {MENTION}", own_mention_texts=(MENTION,)) == "echo hello"
    assert clean(f"echo {MENTION} hello", own_mention_texts=(MENTION,)) == "echo  hello"


def test_each_mention_of_vy_is_removed_by_the_text_its_entity_gives() -> None:
    # Two entities, two removals; a mention may carry another name than the first.
    other = "<at>Vy (staging)</at>"
    text = f"{MENTION} echo {other} hello"
    assert clean(text, own_mention_texts=(MENTION, other)) == "echo  hello"


def test_only_as_many_mentions_are_removed_as_there_are_entities() -> None:
    # The second is text a person typed to look like one: it is content, and it stays.
    text = f"{MENTION} echo {MENTION}"
    assert clean(text, own_mention_texts=(MENTION,)) == f"echo {MENTION}"


def test_a_mention_of_someone_else_stays_as_text() -> None:
    text = f"{MENTION} echo <at>Someone Else</at>"
    assert clean(text, own_mention_texts=(MENTION,)) == "echo <at>Someone Else</at>"


def test_an_entity_with_no_text_removes_nothing() -> None:
    assert clean("echo hello", own_mention_texts=("",)) == "echo hello"


def test_a_quote_placeholder_is_removed_when_its_id_is_a_quoted_reply_entitys() -> None:
    text = f"{_placeholder(QUOTED)}{MENTION} echo hello"
    assert clean(text, own_mention_texts=(MENTION,), quoted_ids=(QUOTED,)) == "echo hello"


@pytest.mark.parametrize(
    "text",
    [
        f"{MENTION} {_placeholder(QUOTED)} echo hello",
        f"{MENTION} echo hello {_placeholder(QUOTED)}",
        f"{_placeholder(QUOTED)} {MENTION} echo hello",
    ],
)
def test_a_placeholder_is_removed_wherever_it_sits(text: str) -> None:
    cleaned = clean(text, own_mention_texts=(MENTION,), quoted_ids=(QUOTED,))
    assert cleaned.split() == ["echo", "hello"]


def test_every_placeholder_is_removed_however_many_there_are() -> None:
    text = (
        f"{_placeholder(QUOTED)}{_placeholder(ANOTHER_QUOTED)}{MENTION} echo "
        f"{_placeholder(QUOTED)}hello"
    )
    cleaned = clean(text, own_mention_texts=(MENTION,), quoted_ids=(QUOTED, ANOTHER_QUOTED))
    assert cleaned == "echo hello"


def test_a_placeholder_whose_id_is_no_entitys_stays_as_text() -> None:
    # A person can type a tag of this form. Without its entity it is what they typed.
    typed = _placeholder("1700000000000")
    text = f"{_placeholder(QUOTED)}{MENTION} echo {typed}"
    assert clean(text, own_mention_texts=(MENTION,), quoted_ids=(QUOTED,)) == f"echo {typed}"
    assert clean(f"{MENTION} echo {typed}", own_mention_texts=(MENTION,)) == f"echo {typed}"


def test_the_self_closing_form_of_a_placeholder_is_removed_too() -> None:
    text = f'<quoted messageId="{QUOTED}"/>{MENTION} echo hello'
    assert clean(text, own_mention_texts=(MENTION,), quoted_ids=(QUOTED,)) == "echo hello"


def test_any_other_tag_stays_as_text() -> None:
    for tag in (
        "<b>bold</b>",
        '<quoted id="1798150291475"></quoted>',
        "<blockquote>x</blockquote>",
    ):
        text = f"{MENTION} echo {tag}"
        assert clean(text, own_mention_texts=(MENTION,), quoted_ids=(QUOTED,)) == f"echo {tag}"


def test_an_id_is_matched_as_text_and_never_as_a_pattern() -> None:
    # An ID comes off the wire: one that reads like a pattern matches only itself.
    text = f"{_placeholder('1798150291475')}{MENTION} echo hello"
    cleaned = clean(text, own_mention_texts=(MENTION,), quoted_ids=(".*", r"\d+"))
    assert cleaned == f"{_placeholder('1798150291475')} echo hello"


def test_surrounding_white_space_is_trimmed() -> None:
    assert clean(f"  {MENTION} \n echo hello \t ", own_mention_texts=(MENTION,)) == "echo hello"
    assert clean(MENTION, own_mention_texts=(MENTION,)) == ""
    assert clean("") == ""


# --- whether Vy's mention leads the text: the word after it selects the command (FR-007)


@pytest.mark.parametrize(
    "text",
    [
        f"{MENTION} echo hello",
        f"  \n{MENTION}echo hello",
        MENTION,
        f"{_placeholder(QUOTED)}{MENTION} echo hello",
        f"{_placeholder(QUOTED)} {_placeholder(ANOTHER_QUOTED)} {MENTION} echo hello",
    ],
)
def test_a_mention_that_comes_first_leads_the_text(text: str) -> None:
    assert leads_with_mention(
        text, own_mention_texts=(MENTION,), quoted_ids=(QUOTED, ANOTHER_QUOTED)
    )


@pytest.mark.parametrize(
    "text",
    [
        f"echo {MENTION} hello",  # a command's word before the mention
        f"hello {MENTION} echo this",
        f"echo hello {MENTION}",
        "echo hello",
        "",
        # A tag of a placeholder's form with no entity of its own is text, and it comes first.
        f"{_placeholder('1700000000000')}{MENTION} echo hello",
    ],
)
def test_a_mention_that_is_not_first_does_not_lead_the_text(text: str) -> None:
    assert not leads_with_mention(text, own_mention_texts=(MENTION,), quoted_ids=(QUOTED,))


def test_text_that_reads_like_a_mention_leads_nothing_without_its_entity() -> None:
    assert not leads_with_mention(f"{MENTION} echo hello", own_mention_texts=())
    assert not leads_with_mention(f"{MENTION} echo hello", own_mention_texts=("",))


def test_any_of_vys_mention_texts_may_lead() -> None:
    other = "<at>Vy (staging)</at>"
    assert leads_with_mention(f"{other} echo", own_mention_texts=(MENTION, other))
