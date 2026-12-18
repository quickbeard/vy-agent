# Research note: Teams socket mode

**Status:** draft after stage 1, 17 December 2026, with an overnight run and a restart test with two replicas on 18 December. It answers the questions in [PLAN.md §6](../../PLAN.md#6-socket-mode-spike-timeboxed).

**Recommendation: continue to stage 2.** Both stage 1 questions pass: a bot inside a private cluster, with no inbound access, receives group-chat messages and answers them. With two replicas, stopping one pod at a time lost no message. This is not yet the project's go, which also needs the Agents SDK host, a real rollout under traffic, and load figures.

## How it was tested

Microsoft's unmodified Teams SDK for Python (`microsoft-teams-apps` 2.2.2) ran as one pod on Kubernetes, with outbound HTTPS only, in one group chat of three people with made-up content. The bot logged times and counts, never content. The sample is small: nine messages on one afternoon. On 18 December the same bot ran as two pods for a restart test, and logged each message's ID and what it was made of (entity and attachment types), never its text ([below](#restart-test-with-two-replicas)).

## Answers

| # | Question | Answer |
|---|---|---|
| 1 | Enabled for the tenant and a new bot? | **Yes.** All three regions connect, also for an app registration that an admin created |
| 2 | Group-chat mentions delivered, RSC honoured? | **Yes.** RSC also lets the bot read the chat's messages and members through Graph |
| 3 | One registration for socket mode and HTTPS? Install from the organization's catalog? | **Catalog: yes.** Mixing the two modes: not tested |
| 4 | Does the Agents SDK reply path work? | **Not tested; stage 2.** With the Teams SDK, public replies, private (targeted) replies and an answer sent 30 s later all work |
| 5 | Reconnects: is anything lost? | **Mostly not.** The SDK renews its sockets about every 9 minutes; and a message sent during one arrived. Overnight, in 14.7 hours without a restart: 294 renewals, each on time, and two unplanned drops in one region, each reconnected within 3 s. Its access tokens last one hour, and it kept renewing for hours after the first one expired, so fetching new tokens works. With two replicas, one pod stopped normally and then one killed: 60 of 60 messages arrived, none twice ([below](#restart-test-with-two-replicas)). Not tested: a message in flight as a socket closes, a node or network loss that leaves connections half open, a message sent while no socket is connected, a region that fails to connect, and a 429 |
| 6 | What hardening is needed? | See the findings below |
| 7 | Teams single sign-on? | Not tested |
| 8 | Delay and load? | **Delay only:** 0.2 to 0.6 s from Teams to the bot, median 0.3 s (Teams' clock against the pod's); 0.21 to 0.75 s, median 0.44 s, over the restart test's 60 messages. Replies and placeholders were sent 1.0 to 1.5 s after arrival, within the 3 s target. Load: not tested |

## Findings that change how Vy is built

1. **Idle connections can die silently.** The test network dropped connections unused for about two minutes (110 s survived, 118 s did not) and told neither side. The SDK keeps its sign-in connections open with no time limit, so the next token request hung with no error. TCP keep-alive fixed it: idle for 130 s, the old code was still hanging after 30 s, and the new code answered in 1.6 s. The bot's own token is renewed over the same connections, so a hang could also stop the sockets from renewing. **Vy needs keep-alive and a time limit on every outbound call,** including those made inside Microsoft's libraries.
2. **RSC delivers every message.** A message without a mention arrived although the bot was set to be notified of mentions only. Vy must drop such messages first, as spec 002 plans.
3. **Web gateways break socket mode.** One that blocks `*.botapi.skype.com` answers with a redirect, and one that decrypts traffic can read the bot's tokens. Vy should check both at startup, before it sends a credential. Both that host and `*.service.signalr.net` need an exception.
4. **The hosts are few, their addresses are not fixed.** A network policy can allow only DNS and public HTTPS, so host names must be checked in Vy. The prototype checks the reply host, the tenant and duplicate activity IDs.
5. **App availability limits who can mention the bot.** In a chat with the app installed, people it isn't available to could not mention it. A deployment must make Vy available to everyone who will use it. A newly published app can take hours to appear.
6. **One connected pod is enough, but a new one takes 10 to 14 s to connect.** Teams hands each message to one connected socket, so two replicas share the messages, and the first message after a pod was killed, 1.5 s later, went to the remaining pod. A pod is useful only once every region is connected, so Vy's readiness must mean that, not that the process started. In the rollout without traffic, `minReadySeconds: 15` stood in for it and left margins of 4 s and 1 s.
7. **A message's parts are not all marked.** Every message arrives with a `text/html` attachment holding its own HTML, so code that removes attachments before interpretation must keep that one. A forwarded message arrives with nothing to mark it (below), so code can't yet tell a colleague's forwarded words from the requester's own.

## What stage 2 must still show

- The Agents SDK host receives the same messages, and its reply path works (question 4).
- A real rolling update under traffic, a message in flight as a socket closes, and a node or network loss that leaves connections half open (question 5). With one replica, every restart leaves a gap of several seconds.
- Whether a message sent while no socket is connected is lost, or delivered again (question 5).
- The delay and the reply deadline under load, with the message rate reached (question 8).
- A region that fails to connect, a network drop, and a 429 (question 5).
- Whether one registration can serve HTTPS channels too (question 3), and single sign-on (question 7), if still needed.

## Restart test with two replicas

Two pods of the test bot, connected in all three regions. One person sent 60 numbered messages, about one every 3 to 6 seconds, without a mention. Midway, one pod was deleted normally (Kubernetes stops it as a rollout would), and later the other was deleted by force (killed at once, as in a crash). Each time Kubernetes started a replacement. The message IDs the pods logged were then compared with the chat's message list in Graph.

| | Result |
|---|---|
| Messages in the chat, from Graph | 60 |
| Logged by the pods | 60, each once |
| Lost, duplicated, or delivered to both pods | 0, 0, 0 |
| Normal stop | The pod stopped 2 s later; the next three messages went to the other pod; the replacement connected all three regions 15 s after the delete, and then shared the messages |
| Forced stop | The next message, 1.5 s later, went to the remaining pod; the replacement connected all three regions 12 s after the kill |

Limits: no message was in flight at either stop, and a killed process still has its connections closed by the operating system, so Teams learned of it at once. A lost node or a cut network would leave connections half open.

**What messages look like to the bot,** from the same day, on one Teams client (the others were not tried), recorded as types and counts only:

- Every message carried the sender's time zone (a `clientInfo` entity) and a local timestamp, and a `text/html` attachment holding its own HTML.
- A mention typed by hand arrived as a mention entity. A pasted "@Vy staging" arrived as plain text, with no mention entity, and Graph lists no mention either.
- A quoted message arrived with a `quotedReply` entity, which holds the quoted message's ID, its sender and a preview; the message text had no `<blockquote>`. Whether the HTML attachment holds the quote was not checked.
- A forwarded message arrived like a plain message: no entity and the same `text/html` attachment, though Graph lists it with a `forwardedMessageReference` attachment.
- No install or member events arrived, as no one installed or added the bot during the test.

## Known risks

Socket mode is a public preview that Microsoft describes as for development and testing, for new bots only, with at most 4 sockets per region. Vy's own host for it would not be supported by Microsoft.
