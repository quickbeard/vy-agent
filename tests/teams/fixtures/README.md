# Activities recorded from the Microsoft 365 Agents Playground

Three activities as the Playground itself posted them to a messaging endpoint on loopback, on
31 December 2026, from version 0.2.32 of `@microsoft/m365agentsplayground` started with
`-c msteams`. They are the fixture of fact 15 in `specs/002-bot-foundation/research.md`: the tool's
sender carries a directory object ID, so Vy's adapter takes it for a person.

| File | What was done in the tool |
|---|---|
| `playground_personal_message.json` | `echo hello` typed in its personal chat |
| `playground_group_mention.json` | the bot picked from its list of mentions in its group chat, then ` echo hello` |
| `playground_installation_update.json` | the page opened: the first activity the tool sends by itself |

Every field name and every value is the tool's own, and the values are the tool's made-up defaults:
its sample user, its bot and its tenant of zeros. Two things were changed by hand: `localTimestamp`,
`localTimezone` and the `timezone` of `clientInfo` gave the recording machine's time zone, and are
written here as UTC.

In its group chat the tool posts to the bot only a message that mentions it. In Teams, an app with
the permissions Vy asks for is sent every message of the chat.

To record again: start a server that answers 202 to `POST /api/messages` and writes each body to a
file, start the tool with `agentsplayground -e http://127.0.0.1:<port>/api/messages -c msteams
--disable-telemetry`, and type in its page.
