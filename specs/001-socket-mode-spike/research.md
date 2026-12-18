# Research note: Teams socket mode

**Status:** draft after stage 1 (17 December 2026), with an overnight run, a rollout, a restart test with two replicas and stage 2's first checks on 18 December. It answers the questions in [PLAN.md §6](../../PLAN.md#6-socket-mode-spike-timeboxed). Two of the spike's five working days are used: 17 and 18 December, the second of which also built stage 2's host. There is no record that Microsoft was asked question 3, as stage 1 planned.

**Recommendation: continue to stage 2.** Both stage 1 questions pass: a bot inside a private cluster, with no inbound access, receives group-chat messages and answers them. With two replicas, stopping one pod at a time lost none of 60 messages; no message happened to be in flight at either stop, so loss at a stop is still untested. This is not yet the project's go, which also needs the Agents SDK host, the loss test [stated below](#what-stage-2-must-still-show), and load figures.

## How it was tested

- **Stage 1 (17 December):** Microsoft's unmodified Teams SDK for Python (`microsoft-teams-apps` 2.2.2) ran as one pod on Kubernetes, with outbound HTTPS only, in one group chat of three people with made-up content. Nine messages on one afternoon.
- **Overnight (17 to 18 December):** the same pod, left alone for 14.7 hours.
- **A rollout without traffic (18 December):** the deployment went to two replicas, then rolled to a new image one pod at a time, with `minReadySeconds: 15`. No messages were sent.
- **The restart test (18 December):** two pods, and 60 messages sent while one pod was stopped normally and the other was killed ([below](#restart-test-with-two-replicas)).
- **Stage 2's first checks (18 December):** two pods of the stage-2 bot, on the Agents SDK through Vy's own socket host, and each command sent by hand, then a marker word in quoted and forwarded messages ([below](#stage-2s-first-checks)). A rollout to a new image replaced both pods in the middle of the checks.
- **Stage 2's corrected checks (18 December):** after a review found the first edit and delete requests wrong, the same checks ran again on the next image, with every pod's log captured throughout ([below](#stage-2s-first-checks)).

The bot logged times, counts, IDs and the types a message is made of, never its text. The Teams client used was not recorded before stage 2's checks, which used the web client. The [evidence](#evidence) for each run is listed at the end.

## Answers

| # | Question | Answer |
|---|---|---|
| 1 | Enabled for the tenant and a new bot? | **Yes.** All three regions connect, also for an app registration created outside the Teams CLI |
| 2 | Group-chat mentions delivered, RSC honoured? | **Yes.** RSC also lets the bot read the chat's messages and members through Graph. In stage 2's check, all three members came back with a visible-history date, which the plan's privacy clamp depends on |
| 3 | One registration for socket mode and HTTPS? Install from the organization's catalog? | **Catalog: yes.** Mixing the two modes: not tested |
| 4 | Does the Agents SDK reply path work? | **Yes.** Through the Agents SDK and Vy's own host, a public reply, a private (targeted) reply and a message sent 30 s after the turn all work. A private message can also be edited and deleted, but only by calls Vy makes itself: through the SDK's own calls Teams refused both with HTTP 400, and made as Teams expects them they succeeded ([finding 8](#findings-that-change-how-vy-is-built)). One or two checks each |
| 5 | Reconnects, seen: is anything lost? | **None lost.** The SDK renews its sockets about every 9 minutes, and one message sent during a renewal arrived. Overnight, 294 renewals, each on time, and two unplanned drops in one region, each reconnected within 3 s; fetching new tokens kept working after the first expired. With two replicas, one pod stopped normally and then one killed: 60 of 60 messages arrived, none twice |
| 5 | Reconnects, not tested | The cases most likely to lose a message: one in flight as a socket closes, a node or network loss that leaves connections half open, a message sent while no socket is connected, a region that fails to connect, and a 429 |
| 6 | What hardening is needed? | See the findings below |
| 7 | Teams single sign-on? | Not tested |
| 8 | Delay and load? | **Delay only.** Measured as the pod's clock minus the activity's timestamp, which Teams' service sets: it leaves out the time from the person's client to Teams, and assumes the pod's clock is right. 0.2 to 0.6 s, median 0.3 s, over stage 1's nine messages; 0.21 to 0.75 s, median 0.44 s, over the restart test's 60. Replies and placeholders went out 1.0 to 1.5 s after arrival: within the 3 s target, but half of it, on a bot that does nothing else, and nine messages can't show the target's 95th percentile. None of them needed a fresh token. On the Agents SDK host, the delay was 0.21 to 0.64 s over nine messages, and replies went out 0.39 to 0.96 s after the bot began handling the command (six replies). That is measured from the handler's start, not from the envelope's arrival as in stage 1, so the two are close but not the same measure. None of the corrected checks' replies needed a fresh token: each pod fetched its tokens at startup. Load: not tested |

## Findings that change how Vy is built

1. **Idle connections can die silently.** The test network dropped connections unused for about two minutes and told neither side: idle for 100 and 110 s they survived, for 118 and 125 s they didn't (each tried once, 100 s twice). The SDK keeps its sign-in connections open with no time limit, so the next token request hung with no error. TCP keep-alive fixed it: idle for 130 s, the old code was still hanging after 30 s, and the new code answered in 1.6 s (once each). The bot's own token is renewed over the same connections, so a hang could also stop the sockets from renewing. **Vy needs keep-alive shorter than any idle limit on the path, and a time limit on every outbound call,** including those made inside Microsoft's libraries. The two-minute limit belongs to the test network; another network will have another, or none. The fix as built changes one library's defaults (`urllib3`, which the sign-in calls use) with Linux socket options (`TCP_KEEPIDLE`, `TCP_USER_TIMEOUT`), which macOS and Windows name differently or lack. Stage 2's host makes its other calls through other HTTP clients, so the finding has to be proved there again, and on the developers' own machines before the pattern goes into Vy.
2. **RSC delivers every message.** By default Teams sends a bot only the group-chat messages that mention it. With the RSC permission `ChatMessage.Read.Chat` granted, messages without a mention arrived too. Vy must drop them first, as spec 002 plans.
3. **Web gateways break socket mode.** A gateway that blocks `*.botapi.skype.com` answers with a redirect to its own block page (seen, on one network). A gateway that decrypts traffic to Microsoft's hosts is worse than a block (not seen; reasoned): in socket mode the TLS connection is what authenticates incoming activities (constitution principle I), so such a gateway could read Vy's credentials and put any message on the socket, as anyone in the tenant. **Vy must verify every Microsoft host it sends a credential to** against a public CA bundle shipped in its image, never against a trust store to which a deployment has added its own CA, and refuse to start when one fails: the sign-in host; the Bot Connector's reply host and Graph, which receive tokens that act as Vy; and in socket mode both socket hosts. The LLM provider's host is not on the list: a deployment may run its own gateway there, behind its own CA. The prototype checks only `*.botapi.skype.com`, and by the issuer's organization name, which a change of certificate authority on Microsoft's side would break. Both socket hosts need an exception from blocking and from inspection.
4. **The hosts are few, and their addresses are not fixed.** A plain Kubernetes network policy matches addresses, so it can allow only DNS and public HTTPS; as far as could be seen, the test cluster's network plugin offers nothing finer. Vy therefore checks host names itself: the prototype checks the reply host, the tenant and duplicate activity IDs, the last within one pod only. That is a weaker control than the plan assumes. It stops a bug or a forged `serviceUrl`, but not code running in a compromised pod, which can connect anywhere on port 443. A deployment that needs the allowlist enforced by the network uses a network plugin with host-name policies, or an egress proxy that allows by server name without decrypting; the deployment checklist asks which (PLAN.md §9).
5. **App availability limits who can mention the bot.** In a chat with the app installed, people it isn't available to could not mention it. A deployment must make Vy available to everyone who will use it. A newly published app can take hours to appear.
6. **One connected pod is enough, and a new one needs 11 to 15 s.** Teams hands each message to one connected socket, so two replicas share the messages, and the first message after a pod was killed, 1.5 s later, went to the remaining pod. From a pod's start to all three regions connected took 12 and 15 s in the rollout, and 13 and 11 s in the restart test, counted there from when the replacement appeared. In the restart test, 6.5 and 8 s of that passed before the first token fetch (the container starting, imports and the bot's network checks), and the sockets took 2 to 5 s: the first part can be shortened, the second can't. A pod is useful only once every region is connected, so Vy's readiness must mean that, not that the process started. In the rollout, `minReadySeconds: 15` stood in for it and left margins of 4 s and 1 s: a timer is not a substitute for readiness.
7. **A message's parts are not all marked.** Every message arrives with a `text/html` attachment holding its own HTML, so code that removes attachments before interpretation must keep that one. A quote's words are in that HTML and in the quote's preview, not in the message text, so the interpreter must read the text, never the HTML. The text of a quoted reply holds a placeholder for each quote, a `quoted` tag with the quoted message's ID (first in the text, before the mention, in the two messages checked on the web client), which code must remove before parsing a command. One reply can quote several messages, so the removal mustn't depend on a placeholder's position or count. A forward's words are in both the text and the HTML, and only the HTML marks it, with a `blockquote` that has an `itemtype` attribute and none of a quote's other markup ([below](#stage-2s-first-checks)): attachment and entity types alone don't tell it from a typed message, and in the one-on-one chat Graph can't either, since RSC can't read that chat's history. The plan treats a message forwarded to Vy like pasted text (PLAN.md §1), so the marker is a fact for spec 007 to use or not, not a requirement.
8. **A private message can be edited and deleted, but not through the Agents SDK's own calls.** Teams refused the SDK's edit of a targeted message with HTTP 400, and its delete too. The first test's requests were wrong in two ways that Microsoft's own Teams SDK shows: an edit or a delete of a targeted message needs the same flag as the send (`?isTargetedActivity=true`), and an edit must carry no recipient. The Agents SDK (1.10.0, and 1.11.0 as read in its published source on 18 December) sends neither call with the flag, and the first test's edit also carried a recipient. Made by Vy itself, with the flag and no recipient, the edit and the delete both succeeded (HTTP 200), and Teams marked the edited message "Edited"; the private send returned the message's ID each time (two sends). So Vy makes these two calls itself. This is not a socket-mode matter: HTTPS mode uses the same calls. Not yet known: whether Teams refuses an edit that only lacks the flag, so that a bug which drops it fails safely. The first edit was wrong in both ways at once, and the first delete, which lacked only the flag, was refused with a status that wasn't logged.

## What stage 2 must still show

In the order the go needs them (PLAN.md §6, exit criteria), with three of the five days left:

1. **Question 4:** done: public, private, and proactive after the turn, and a private message edited and deleted by Vy's own calls (finding 8). Still to check: that Teams refuses an edit without the flag, and that a second member of the chat sees neither the private placeholder nor the answer edited into it (PLAN.md §3).
2. **Question 5, the loss test, stated in advance:** a real rollout under traffic and many stops of single pods, while a sender posts as fast as Teams allows; the message IDs logged are compared with Graph's, as now. The messages that count are those sent within a second either side of a stop. With no loss among *n* of them, the 95% upper bound on the loss rate is about 3/*n*. The spike's go needs at least 30 (a bound of 10%); the deployment spec (spec 006) needs at least 300 (1%) before production. Duplicates are counted the same way. If a message is lost or delivered twice, the spike first changes the order of a pod's shutdown, so that it stops being offered messages before it closes its sockets, and repeats the test; the go then needs no loss and no duplicate among the next 30. A stop's moment is when the stopping pod's sockets close (its own log line, or the kill for a killed pod), not the time of the command; a message's time is Teams' timestamp from Graph, one clock for every message. The sender is a script that signs in as a test user, through an app registration used only for testing, with the delegated permission to send chat messages: a person can't reach 30 such messages, let alone 300.
3. **Question 8:** the delay and the reply deadline under load, with the message rate reached, and where the time before a reply goes on the Agents SDK host (0.4 to 1.0 s in these checks): a token, a new connection for each reply, or the service.
4. **If the days allow:** a region that fails to connect, a cut network that leaves connections half open, a message sent while no socket is connected, and a 429; whether a pod needs all three regions connected, since in stage 2's checks every message, from senders in one place, came through one region (apac); and keep-alive proved again on the new host's HTTP clients.
5. **Out of the spike if the days run out:** single sign-on (question 7), which email needs, and one registration for socket mode and HTTPS (question 3), which web chat needs. Each moves to the spec that needs it.

## Restart test with two replicas

Two pods of the test bot, connected in all three regions. One person sent 60 numbered messages, about one every 3 to 6 seconds, without a mention. Midway, one pod was deleted normally (Kubernetes stops it as a rollout would), and later the other was deleted by force (killed at once, as in a crash). Each time Kubernetes started a replacement. The message IDs the pods logged were then compared with the chat's message list in Graph.

| | Result |
|---|---|
| Messages in the chat, from Graph | 60 |
| Logged by the pods | 60, each once |
| Lost, duplicated, or delivered to both pods | 0, 0, 0 |
| Normal stop | The pod stopped 2 s later; the next three messages went to the other pod; the replacement connected all three regions 15 s after the delete (13 s after it appeared), and then shared the messages |
| Forced stop | The next message, 1.5 s later, went to the remaining pod; the replacement connected all three regions 12 s after the kill (11 s after it appeared) |

Limits: no message was in flight at either stop, and a killed process still has its connections closed by the operating system, so Teams learned of it at once. A lost node or a cut network would leave connections half open. So 60 of 60 shows that Teams moves to the remaining pod quickly; it says nothing yet about loss at a stop.

**What messages look like to the bot,** from the same day, on one Teams client (the others were not tried), recorded as types and counts only:

- Every message carried the sender's time zone (a `clientInfo` entity) and a local timestamp, and a `text/html` attachment holding its own HTML.
- A mention typed by hand arrived as a mention entity. A pasted "@Vy staging" arrived as plain text, with no mention entity, and Graph lists no mention either.
- A quoted message arrived with a `quotedReply` entity, which holds the quoted message's ID, its sender and a preview. The bot tested the message text for a `<blockquote>` only, and found none; that doesn't show the text is free of the quoted words.
- A forwarded message arrived like a plain message: no entity, and an attachment of the same type, `text/html`, though Graph lists it with a `forwardedMessageReference` attachment. The markup inside was not compared.
- No install or member events arrived, as no one installed or added the bot during the test.

## Stage 2's first checks

Two pods of the stage-2 bot: the Agents SDK 1.10.0 through Vy's own socket host. One person sent each command by hand in the test chat, on the web client, then a made-up marker word on its own, a reply that quoted it with a mention of the bot, and forwards of it into the test chat and into the one-on-one chat with the bot. The bot logged, for each message, whether the marker was in its text, in its HTML or in a quote's preview, and the HTML's tag and attribute names, never the text. After a review, the corrected checks ran on the next image, with every pod's log captured: `edit`, a new `remove` (a private message deleted 5 s later), `ping`, and a quoted `ping`; the bot also logged where the mention and the first word after it sit in the text, as offsets.

| Check | Result |
|---|---|
| `ping`, public reply | Arrived, 0.7 s after the message (Graph) |
| `private`, targeted reply | Arrived, marked "Only you can see this message" (seen in the chat) |
| `slow`, a message 30 s after the turn | Arrived 30.5 s later; a rollout was under way, and which pod sent it is not known |
| `read`, Graph through RSC | 20 messages and 3 members, all 3 with a visible-history date |
| `edit`, a private placeholder replaced | First check, through the SDK's own calls, the edit with a recipient: refused with HTTP 400, and the delete too. Corrected, Vy's own edit with the targeted flag and no recipient: HTTP 200 in 0.46 s, which includes a new TLS connection, since the spike opens one for each of these calls; Teams marked the message "Edited" (finding 8) |
| `remove`, a private message deleted | Vy's own delete with the targeted flag: HTTP 200, and the message disappeared |
| Quote | The quoted words in the HTML attachment and the quote's preview, not in the text; the HTML has a `blockquote` with `itemscope`, `itemtype`, `itemid` and `itemprop` attributes |
| Quote, the command after the mention | Not recognized, twice: the help reply. The text begins with a placeholder for the quote, a `quoted` tag with a `messageId` attribute, then the mention, then the command (offsets 36 and 56, in 60 characters), and the bot took the placeholder for the command. Code removes the placeholder before parsing; it holds the quoted message's ID, not its words or its sender |
| Forward, into the chat and into the one-on-one chat | The words in the text and the HTML; the HTML has a `blockquote` with an `itemtype` attribute only |
| Install event on opening the one-on-one chat | None arrived; the bot was probably installed there already, from earlier tests |

Every logged message, the corrected checks' four included, came through the apac region's socket, 0.21 to 0.64 s after Teams' timestamp.

Limits: one or two checks of each, on one client. A rollout to a new image replaced both pods during the checks, and the logs of the replaced pods, which answered `ping`, `private`, `slow`, `read` and the marker word on its own, were not captured; the results for those come from the chat and from Graph. The corrected checks ran once or twice each, on the web client, with every pod's log captured. Still open for spec 007: the same checks on the desktop and mobile clients.

## Known risks

- Socket mode is a public preview that Microsoft describes as for development and testing, for new bots only, with at most 4 sockets per region. It can change its limits or its protocol without notice.
- Vy's own host for it would not be supported by Microsoft, and the transport it copies will drift from the SDK it came from: these tests ran on 2.2.2, and Vy pins a source commit.

## Evidence

The prototype is removed from `dev` when the spike ends, and the raw logs are not committed, since they hold conversation IDs. They are kept with the test tenant's deployment record, outside the repository.

| Run | Date | Prototype (commit on `dev`) | Teams SDK | Raw logs |
|---|---|---|---|---|
| Stage 1 | 17 Dec | `e00b945`, then `298a5cf` (keep-alive) | 2.2.2 | Not kept |
| Overnight | 17 to 18 Dec | `298a5cf` | 2.2.2 | Kept |
| Rollout without traffic | 18 Dec | `08e3af3` | 2.2.2 | Not kept; the times above were read from the pods before they were replaced |
| Restart test and message shapes | 18 Dec | `08e3af3` | 2.2.2 | Kept |
| Stage 2's first checks | 18 Dec | `8e06d56` (bot code), in images built from `f6e1ec9` and `4dae352` | Agents SDK 1.10.0 | Partly: the pods replaced mid-session were not captured; Graph's message list kept |
| Stage 2's corrected checks | 18 Dec | `2036b24` | Agents SDK 1.10.0 | Kept: every pod's log, and Graph's message list |

The Teams client was not recorded before stage 2's checks; later runs record it.
