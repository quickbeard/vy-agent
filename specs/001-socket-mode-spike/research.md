# Research note: Teams socket mode

**Status:** draft after stage 1, 17 December 2026, with an overnight run on 18 December. It answers the questions in [PLAN.md §6](../../PLAN.md#6-socket-mode-spike-timeboxed).

**Recommendation: continue to stage 2.** Both stage 1 questions pass: a bot inside a private cluster, with no inbound access, receives group-chat messages and answers them. This is not yet the project's go, which also needs the Agents SDK host, an orderly rollout that loses no message, and load figures.

## How it was tested

Microsoft's unmodified Teams SDK for Python (`microsoft-teams-apps` 2.2.2) ran as one pod on Kubernetes, with outbound HTTPS only, in one group chat of three people with made-up content. The bot logged times and counts, never content. The sample is small: nine messages on one afternoon.

## Answers

| # | Question | Answer |
|---|---|---|
| 1 | Enabled for the tenant and a new bot? | **Yes.** All three regions connect, also for an app registration that an admin created |
| 2 | Group-chat mentions delivered, RSC honoured? | **Yes.** RSC also lets the bot read the chat's messages and members through Graph |
| 3 | One registration for socket mode and HTTPS? Install from the organization's catalog? | **Catalog: yes.** Mixing the two modes: not tested |
| 4 | Does the Agents SDK reply path work? | **Not tested; stage 2.** With the Teams SDK, public replies, private (targeted) replies and an answer sent 30 s later all work |
| 5 | Reconnects: is anything lost? | **Partly.** The SDK renews its sockets about every 9 minutes; and a message sent during one arrived. Overnight, in 14.7 hours without a restart: 294 renewals, each on time, and two unplanned drops in one region, each reconnected within 3 s. Its access tokens last one hour, and it kept renewing for hours after the first one expired, so fetching new tokens works. Whether a message sent during a drop is lost: not tested, as none was sent. Rollouts, two replicas and 429s: not tested |
| 6 | What hardening is needed? | See the findings below |
| 7 | Teams single sign-on? | Not tested |
| 8 | Delay and load? | **Delay only:** 0.2 to 0.6 s from Teams to the bot, median 0.3 s (Teams' clock against the pod's). Replies and placeholders were sent 1.0 to 1.5 s after arrival, within the 3 s target. Load: not tested |

## Findings that change how Vy is built

1. **Idle connections can die silently.** The test network dropped connections unused for about two minutes (110 s survived, 118 s did not) and told neither side. The SDK keeps its sign-in connections open with no time limit, so the next token request hung with no error. TCP keep-alive fixed it: idle for 130 s, the old code was still hanging after 30 s, and the new code answered in 1.6 s. The bot's own token is renewed over the same connections, so a hang could also stop the sockets from renewing. **Vy needs keep-alive and a time limit on every outbound call,** including those made inside Microsoft's libraries.
2. **RSC delivers every message.** A message without a mention arrived although the bot was set to be notified of mentions only. Vy must drop such messages first, as spec 002 plans.
3. **Web gateways break socket mode.** One that blocks `*.botapi.skype.com` answers with a redirect, and one that decrypts traffic can read the bot's tokens. Vy should check both at startup, before it sends a credential. Both that host and `*.service.signalr.net` need an exception.
4. **The hosts are few, their addresses are not fixed.** A network policy can allow only DNS and public HTTPS, so host names must be checked in Vy. The prototype checks the reply host, the tenant and duplicate activity IDs.
5. **App availability limits who can mention the bot.** In a chat with the app installed, people it isn't available to could not mention it. A deployment must make Vy available to everyone who will use it. A newly published app can take hours to appear.

## What stage 2 must still show

- The Agents SDK host receives the same messages, and its reply path works (question 4).
- A rolling restart with two replicas loses no message (question 5). With one replica, every restart leaves a gap of several seconds.
- Whether a message sent while a socket is down is lost, or delivered again (question 5).
- The delay and the reply deadline under load, with the message rate reached (question 8).
- A region that fails to connect, a network drop, and a 429 (question 5).
- Whether one registration can serve HTTPS channels too (question 3), and single sign-on (question 7), if still needed.

## Known risks

Socket mode is a public preview that Microsoft describes as for development and testing, for new bots only, with at most 4 sockets per region. Vy's own host for it would not be supported by Microsoft.
