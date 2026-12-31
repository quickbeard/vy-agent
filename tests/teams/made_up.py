"""Made-up Teams activities, as JSON bodies. Every ID, name and word here is invented.

Their form follows what the spike saw Teams send (specs/001-socket-mode-spike/research.md): a
person's ID begins `29:` and a bot's `28:`, a group chat's ID ends `@thread.v2`, a message's ID is
its creation time in milliseconds, and a message's own HTML comes as an attachment.
"""

from typing import Any

APP_ID = "11111111-1111-4111-8111-111111111111"
VY = f"28:{APP_ID}"
ANOTHER_BOT = "28:99999999-9999-4999-8999-999999999999"
TENANT = "22222222-2222-4222-8222-222222222222"
PERSON = "29:1abcDEF-made-up-user_id-with:colon"
SOMEONE_ELSE = "29:1ghiJKL-another-made-up_id"
ANALYST = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"
GROUP_CHAT = "19:0123456789abcdef0123456789abcdef@thread.v2"
ANOTHER_CHAT = "19:fedcba9876543210fedcba9876543210@thread.v2"
ONE_ON_ONE = "a:1made-up-one-on-one-conversation"
MENTION = "<at>Vy</at>"
REPLY_ADDRESS = "https://smba.trafficmanager.net/teams/"
MESSAGE_ID = "1798150291475"

Body = dict[str, Any]


def mention_of(account_id: str = VY, name: str = "Vy") -> Body:
    return {
        "type": "mention",
        "mentioned": {"id": account_id, "name": name},
        "text": f"<at>{name}</at>",
    }


def quoted_reply(message_id: str) -> Body:
    return {
        "type": "quotedReply",
        "quotedReply": {
            "messageId": message_id,
            "senderId": SOMEONE_ELSE,
            "senderName": "A Quoted Person",
            "preview": "quoted words nobody may log",
        },
    }


def group_message(
    text: str = "echo hello",
    *,
    mention: bool = True,
    message_id: str | None = MESSAGE_ID,
    chat: str = GROUP_CHAT,
    reply_address: str = REPLY_ADDRESS,
) -> Body:
    """A person's message in a group chat. With `mention`, it begins with a mention of Vy."""
    body: Body = {
        "type": "message",
        "timestamp": "2026-12-31T03:00:00.250Z",
        "localTimestamp": "2026-12-31T03:00:00.250+00:00",
        "channelId": "msteams",
        "serviceUrl": reply_address,
        "from": {"id": PERSON, "name": "A Person", "aadObjectId": ANALYST},
        "conversation": {
            "isGroup": True,
            "conversationType": "groupChat",
            "tenantId": TENANT,
            "id": chat,
        },
        "recipient": {"id": VY, "name": "Vy"},
        "textFormat": "plain",
        "locale": "en-US",
        "text": f"{MENTION} {text}" if mention else text,
        "attachments": [{"contentType": "text/html", "content": f"<p>{text}</p>"}],
        "entities": [
            *([mention_of()] if mention else []),
            {"type": "clientInfo", "locale": "en-US", "country": "US", "platform": "Web"},
        ],
        "channelData": {"teamsChannelId": None, "tenant": {"id": TENANT}},
    }
    if message_id is not None:
        body["id"] = message_id
    return body


def one_on_one_message(text: str = "echo hello", *, message_id: str | None = MESSAGE_ID) -> Body:
    """A person's message in their one-on-one chat with Vy, which carries no mention."""
    body = group_message(text, mention=False, message_id=message_id, chat=ONE_ON_ONE)
    body["conversation"] = {"conversationType": "personal", "tenantId": TENANT, "id": ONE_ON_ONE}
    return body


def quoted_message(text: str = "echo hello", *, quoted_id: str = "1798150200000") -> Body:
    """A reply that quotes another message and mentions Vy: the placeholder comes first in the
    text, and the quoted words are in the HTML and the entity's preview, never in the text."""
    body = group_message(text)
    body["text"] = f'<quoted messageId="{quoted_id}"></quoted>{MENTION} {text}'
    body["entities"].append(quoted_reply(quoted_id))
    body["attachments"] = [
        {
            "contentType": "text/html",
            "content": f"<blockquote>quoted words nobody may log</blockquote><p>{text}</p>",
        }
    ]
    return body


def other_activity(kind: str, *, chat: str = GROUP_CHAT) -> Body:
    """An activity that is not a message: a member change, an install, an invoke."""
    body = group_message(mention=False, chat=chat)
    for name in ("text", "attachments", "textFormat"):
        del body[name]
    body["type"] = kind
    body["entities"] = []
    if kind == "invoke":
        body["name"] = "adaptiveCard/action"
        body["value"] = {"action": {"data": {"made_up": "an invoke's value nobody may log"}}}
    return body
