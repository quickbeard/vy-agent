# Feature Specification: Bot foundation

**Feature Branch**: `002-bot-foundation`

**Created**: 2026-12-26

**Status**: Approved, with its design and tasks written

**Input**: User description: "Bot foundation (PLAN.md §7, spec 002): the base every later Teams feature is built on. Vy as one service on the Microsoft 365 Agents SDK that receives Teams activities by either delivery path, chosen per deployment (`VY_DELIVERY=http|socket`), and hands them to the same handlers. Its first step drops every message not addressed to Vy, by its mention entity and never by its text, before anything is parsed, deduplicated or logged; in the one-on-one chat every message is addressed to it. Command routing that later features plug into; deduplication on activity ID shared between pods; a tenant check; a guard that keeps non-production bots in listed test conversations; the decline-everything switch; unauthenticated local testing on loopback only; settings in one place with `.env.example`; health and readiness; a stop on SIGTERM that works from the process's first line; TLS to Microsoft's hosts verified against a bundled public CA list; keep-alive and a time limit on every outbound call; the Teams app manifest and the dev bot registration; Vy's own image with the CI job that builds, runs and scans it; an automated check of the core's import boundary. The socket path carries the findings of spec 001's research note as requirements. It ends with a walking skeleton in staging: an echo bot through the real delivery path that also reads the test chat's messages and members through Graph, logs counts only, and records which messages Teams really delivers."

## Clarifications

### Session 2026-12-26

- Q: How should Vy tell a meeting chat from a group chat, and may that add a permission to the manifest? → A: From the incoming activity alone, with no extra permission. The walking skeleton records what a meeting chat's activity carries; if that can't tell the two apart, the manifest gains a permission by a change to this spec before spec 004.
- Q: May a development or staging bot log the ID and type of every activity as it arrives, including messages not addressed to Vy? → A: Outside production only: IDs and types, never text. Production keeps counts only.
- Q: When does the walking skeleton count as done: when it has run against Teams on the one delivery path staging uses, or only when both paths have? → A: On the path staging uses. The other path is proven on loopback only, and the spec says so.
- Q: Which developer platforms must the keep-alive and time-limit test pass on? → A: Linux, macOS and Windows, natively on each.
- Q: What does a pod do when it can't learn the state of the decline-everything switch? → A: The switch works while the shared state store is unavailable. A pod keeps the last state it read, and a pod that can't read the state when it starts declines every request until it can.

### Session 2026-12-29

- Q: Spec 001's decision supports socket mode in production only once the loss on requests has been measured on the walking skeleton, a run of about 60 hours. Is that run part of finishing this feature? → A: Yes. It is a success criterion of the walking skeleton where the skeleton runs on the socket path (FR-070, SC-015).
- Q: When the run of FR-070 fails and a fault in Vy accounts for some of the lost requests, may the fault be fixed and the run made again? → A: Yes: the whole run, on the fixed build, with the failed run reported beside it. A run that fails with no such fault reopens the decision on production.
- Q: A pod that can't read the decline-everything switch's state when it starts declines every request. Is it ready? → A: No, so that a rollout doesn't replace pods that are serving with pods that decline. The cost is accepted: on the HTTPS path such a pod is sent nothing, so if every pod starts that way people get no answer where they would have got the notice.
- Q: May a development bot run as production by mistake, which lifts the allowed-conversations guard? → A: No. Vy refuses to start as `production` when the list of allowed conversations is not empty, since a development bot's settings always carry the list (FR-016).
- Q: Is the number of requests a pod handles at one time bounded in this feature, before spec 005's rate limits? → A: Yes, by a setting. A request over the bound gets a short fixed line and is counted (FR-071).
- Q: Does this feature support an explicit egress proxy? → A: No. Vy ignores the environment's proxy settings for Microsoft's hosts, as it ignores its trust settings. A proxy that needs no setting in the client works as it is, and a setting for an explicit one is spec 006's.
- Q: Which tokens does Vy accept on the HTTPS path? → A: Bot Service's alone, checked by Vy itself. The Agents SDK's own check, as shipped, also accepts a token the tenant's sign-in service issued for Vy's client ID, which any application registered in the tenant can ask for (FR-013).
- Q: May Vy run as `production` with no bot credentials? → A: No. A production bot is never in the local mode (FR-018).

### Session 2026-12-30

- Q: The plan now has two agents built from this codebase, Vy the assistant and Agent Vy the investigator (PLAN.md §1). What of that is this feature's? → A: Which agent a process is, as a setting; the refusal to start with a setting that is the other agent's; and the check that the investigator answers only its users (FR-072 to FR-074). Case data, Vy giving way to Agent Vy in a conversation and the dropping of the other agent's posts are later specs'.
- Q: Where in the order of checks is a sender checked against the investigator's list? → A: After the step that finds a message addressed to Vy and before the claim, as a step of its own. Teams delivers every member's every message, so a check made earlier would count everyone's ordinary messages, and would drop a message before the arrival log could show that it came (FR-066, FR-073).
- Q: What does a person who is not one of the investigator's users get when they address it? → A: Nothing they can see: no reply, no notice and no claim. The message is counted, and Vy writes one log line for it, with IDs only and at most once an hour for a requester, since it is a refused attempt to use the agent that reads case data (FR-073).
- Q: Which ID does the list hold? → A: A person's directory object ID, which is one value everywhere and is known before the person has written a word. Teams also gives each bot an ID of its own for a person, which the list never holds (FR-073).
- Q: Does the check apply in the local mode? → A: No. With no bot credentials Vy can't reach Teams, so the list is ignored there as the list of allowed conversations is (FR-018). What the Agents Playground's sender carries is not relied on.

## User Scenarios & Testing *(mandatory)*

A pod is one running instance of Vy. "The research note" is `specs/001-socket-mode-spike/research.md`; its findings are cited by number.

### User Story 1 - A message addressed to Vy is answered, and no other message leaves a trace (Priority: P1)

A member of a group chat where Vy is installed mentions Vy and types a command, and Vy answers in that chat within a few seconds. In their one-on-one chat with Vy they need no mention. Teams also delivers every other message of the chat to Vy, because of the permissions that let it read history. Vy drops those as soon as it sees they are not addressed to it: they are not parsed and not recorded, and in production nothing is logged for them. In this feature the only commands are the walking skeleton's two, `echo` and `read`, which exist outside production only (User Story 6).

**Why this priority**: every later feature runs on this path, and the rule that an unaddressed message goes no further is the privacy rule the rest of the product stands on (PLAN.md §1).

**Independent Test**: on a developer's machine, with no bot credentials and on loopback only, send Vy made-up activities of each kind below and check its replies, its logs and its shared state.

**Acceptance Scenarios**:

1. **Given** a group chat where Vy is installed, **When** a member mentions Vy and types `echo hello`, **Then** Vy replies in that chat with "hello" as plain text.
2. **Given** the same chat, **When** a member posts a message that doesn't mention Vy, **Then** Vy sends nothing and writes no shared record for it. In production its only trace is a count of dropped messages; a bot that is not production also notes its ID and type as it arrives (FR-065).
3. **Given** the same chat, **When** a member types or pastes text that reads "@Vy echo hello" but carries no mention of Vy, **Then** Vy treats it as in scenario 2.
4. **Given** a person's one-on-one chat with Vy, **When** they type `echo hello` with no mention, **Then** Vy replies "hello".
5. **Given** one activity that Teams delivers twice, to one pod or to two, **When** both copies arrive, **Then** Vy answers once.
6. **Given** a reply that quotes another message, mentions Vy and says `echo hello`, **When** it arrives, **Then** Vy recognizes the command and replies "hello", with none of the quoted words.
7. **Given** a message addressed to Vy that names no command Vy has, **When** it arrives, **Then** Vy replies with a short fixed line that lists the commands it has, and does nothing else.
8. **Given** the same activities delivered by the HTTPS path and by the socket path, **When** each arrives, **Then** Vy's replies, logs and shared records are the same.

---

### User Story 2 - Vy acts only for its own tenant and only where it is allowed (Priority: P1)

A deployment's security reviewer needs to know that Vy handles only activities that are genuine, from its own tenant, and, for a development or staging bot, from the test conversations the deployment listed. A dev bot holds the same read permissions as production, so one installed in a real chat by mistake must do nothing there. An operator can also make Vy decline every request within minutes.

**Why this priority**: these controls are constitution principle I, and a wrong one can't be taken back. Nothing may ship on the path of User Story 1 without them.

**Independent Test**: on loopback, start Vy under each configuration below and send it activities that should be refused; check that none reaches a handler and that Vy refuses to start where it must.

**Acceptance Scenarios**:

1. **Given** the HTTPS path, **When** a request arrives with no valid Bot Service token, **Then** Vy rejects it and no handler runs.
2. **Given** an authentic activity from another tenant, **When** it arrives, **Then** Vy rejects it and no handler runs.
3. **Given** a bot that is not production, **When** a message arrives from a conversation that is not listed, **Then** Vy drops it and sends no reply.
4. **Given** a bot that is not production and an empty list of allowed conversations, **When** Vy starts, **Then** it refuses to start and names the setting.
5. **Given** an environment name Vy doesn't know, such as `prod`, **When** Vy starts, **Then** it refuses to start, so a typo is never read as production.
6. **Given** the decline-everything switch turned on, **When** a message addressed to Vy arrives, **Then** Vy answers with a short notice that carries no content and runs no command; unaddressed messages are still dropped silently. Turned off, Vy handles requests again. Either change is in effect on every pod within 5 minutes, with no new image.
7. **Given** no bot credentials and a process that listens on loopback only, **When** an unauthenticated activity arrives, **Then** Vy handles it. **Given** bot credentials, or any other listening address, **Then** Vy authenticates every activity or refuses to start.
8. **Given** an activity whose reply address is not one of the allowed hosts, **When** Vy would reply, **Then** it makes no call and sends no token.
9. **Given** a pod that can't read the decline-everything switch's state when it starts, **When** a message addressed to Vy arrives, **Then** the pod declines it, and goes on declining until it can read the state. Until then the pod is not ready. A pod that has read the state keeps it while it can't read a newer one.
10. **Given** Vy running as the investigator, **When** a message addressed to it arrives from a person who is not one of its users, **Then** Vy sends nothing, runs no command and writes no shared record for it. It counts it and writes the one log line of FR-073, and no other line beyond the arrival line of FR-065. A message from one of its users is handled as in User Story 1. **Given** Vy running as the assistant, **Then** no such list applies.
11. **Given** a setting that belongs to the other agent, **When** Vy starts, **Then** it refuses to start and names the setting. **Given** the investigator with bot credentials and no list of users, or a list with an entry that is not a directory object ID, **Then** it refuses to start.

---

### User Story 3 - An operator can start, check and stop Vy safely (Priority: P2)

An operator deploys Vy from the image CI built. A wrong setting stops it at once with a message that says which. A network that inspects or blocks traffic to Microsoft's hosts stops it too, since Vy would otherwise send its credentials through it. Its health answers say truthfully whether the pod can take messages. A stop signal ends it cleanly at any moment, including while it is still starting.

**Why this priority**: the walking skeleton and every deployment after it need a service that fails loudly at start rather than quietly later, and that Kubernetes can roll without leaving pods behind (research note, finding 10).

**Independent Test**: build the image, start it with good and with broken settings, signal it at random moments, and put it behind a local stand-in that presents a certificate no public authority issued.

**Acceptance Scenarios**:

1. **Given** a missing or invalid setting, **When** Vy starts, **Then** it refuses to start with a message that names the setting and never shows a secret's value.
2. **Given** a Microsoft host whose certificate doesn't verify against the public authorities shipped in the image, **When** Vy starts, **Then** it refuses to start and names the host, whatever trust settings the environment carries.
3. **Given** a running pod, **When** its readiness is asked, **Then** the answer says whether it can take messages now, and a dependency that is down but not needed for that is reported as degraded without failing readiness.
4. **Given** a pod at any moment of its life, including its first second, **When** it gets SIGTERM, **Then** it stops within its grace period, with a log line that says it stopped and whether it was still starting.
5. **Given** requests in flight, **When** the pod gets SIGTERM, **Then** it finishes them within the grace period, and logs any it couldn't finish, by ID.
6. **Given** an idle outbound connection that the network dropped without telling either side, **When** Vy next calls that host, **Then** the call fails or recovers within its time limit and doesn't hang.
7. **Given** a pull request, **When** CI runs, **Then** it builds the image, starts a container from it, checks its health and its stop, and scans it.

---

### User Story 4 - Vy receives Teams messages where inbound traffic is forbidden (Priority: P2)

A deployment that allows no inbound traffic runs Vy in socket mode: each pod opens outbound connections to Teams, and messages come back down them. Teams neither queues nor retries on this path, so a message routed to a connection that is closing, not yet ready or dead is gone. The host is built to lose as few as the platform allows: a pod that stops hands its connections to another, a pod isn't called ready until it is connected, and the two kinds of message that the spike saw reach a pod and go unhandled are caught.

**This story applies:** spec 001 closed with a go with a stated loss (see "What the socket-mode decision settled").

**Why this priority**: many deployments forbid inbound traffic, so for them this is the only path. It comes after the path-neutral stories because they are testable without it.

**Independent Test**: on loopback, run two pods of Vy against a local stand-in for Teams' socket service that can send frames early, send an update in place of a message, close or go silent, and refuse a connection over the limit; then check which activities were handled.

**Acceptance Scenarios**:

1. **Given** a cluster with no inbound access, **When** Vy runs in socket mode and a member addresses it, **Then** Vy answers, and the pod serves no messaging endpoint.
2. **Given** a pod that is starting, **When** its readiness is asked before it is connected in every region the deployment requires, **Then** it is not ready, unless it is standing by to take over a stopping pod's connections.
3. **Given** two pods and a rollout, **When** a pod is told to stop, **Then** a pod standing by takes its connections over by name, the stopping pod goes on handling until those connections are quiet, and messages sent during the stop are answered.
4. **Given** a pod told to stop and no pod to take over within the wait, **When** the wait ends, **Then** it closes as it would have without a handover, and the stop is logged and counted as one no pod took over.
5. **Given** a connection that has just been opened, **When** an activity arrives on it before its ready frame, **Then** Vy holds the activity and handles it when the frame comes.
6. **Given** a message for which Teams sends only a `messageUpdate`, a moment after the message was created, **When** the update arrives and Vy has not handled that message, **Then** Vy handles the update as the message, once.
7. **Given** a message Vy has already handled, **When** its sender edits it, **Then** Vy does not handle it again.
8. **Given** a connection that dies, **When** the pod notices, **Then** it reconnects and logs how the connection ended and how long it had been silent.
9. **Given** a pod that holds no connection in a region and a bot over Teams' limit of connections there, **When** the pod's connection is refused, **Then** it stays not ready, tries again with growing pauses, and doesn't crash. A pod whose renewal is refused keeps the connection it has.
10. **Given** a pod standing by and a pod that holds connections, **When** the second crashes, **Then** the first connects by itself once the crashed pod's record has expired, without waiting out its full wait.
11. **Given** two pods standing by, **When** a pod is told to stop, **Then** exactly one of them takes its connections.
12. **Given** a stop that no pod took over, **When** the stopped pod's replacement starts afterwards, **Then** it learns of the stop and connects by itself, without standing by for its full wait.

---

### User Story 5 - A developer runs Vy locally and adds a command without touching delivery (Priority: P3)

A developer clones the repository and has Vy answering on their own machine within minutes, with no bot credentials, no tunnel and nothing reachable from outside. When they need real Teams, they run Vy against their own dev bot and a listed test chat, outbound only. A feature's author adds a command by writing its handler; delivery, the guards and deduplication are not theirs to touch, and a check stops the core from importing a channel or a transport.

**Why this priority**: it is what makes specs 003 to 008 cheap to build, but it delivers nothing to a user by itself.

**Independent Test**: follow the README on a clean machine; then add a throwaway command and see it answer on both delivery paths with no change outside its own file.

**Acceptance Scenarios**:

1. **Given** a fresh clone and no credentials, **When** the developer starts Vy and sends `echo hello` from the Microsoft 365 Agents Playground, **Then** Vy replies "hello", listening on loopback only.
2. **Given** a developer's own dev bot and a listed test chat, **When** they run Vy locally against Teams, **Then** Vy answers in that chat and in no other, and opens no inbound port to the network. (Against Teams this is socket mode: see "What the socket-mode decision settled".)
3. **Given** a new command registered by a feature, **When** a message addressed to Vy names it, **Then** its handler runs on either delivery path, having been given who asked, where, and the text after the command word.
4. **Given** code in the core that imports a channel SDK, a transport or a vendor client, **When** the commit hook or CI runs, **Then** the import check fails.

---

### User Story 6 - The walking skeleton proves a deployment's prerequisites (Priority: P3)

Before any feature is built on it, the foundation is deployed to staging from its image and used in a test chat with made-up content. That shows early what would otherwise surface late: consent to the permissions, custom app upload, the app setup policy, the network's rules, and reading a chat through Graph with the app's own permissions. It also records what Teams really sends a bot for each thing people do in a chat, which later specs rely on.

**Why this priority**: it is the feature's last step and needs every story before it, and it is the one that turns "works on loopback" into "works in a tenant".

**Independent Test**: in the staging deployment's test chat, run a written list of actions and compare what Vy recorded with the chat's message list in Graph.

**Acceptance Scenarios**:

1. **Given** the staging deployment, at least two pods from the image CI built, and the app installed from the manifest in a test group chat, **When** a member mentions Vy with `echo hello`, **Then** Vy replies through the real delivery path.
2. **Given** the same chat, **When** a member mentions Vy with `read`, **Then** Vy reads the chat's messages and members through Graph with its own permissions and replies with counts only: messages read, members, and members with a visible-history date.
3. **Given** a test user who never installed Vy, in a tenant whose admin pre-installed it, **When** they open their one-on-one chat with Vy and type `echo hello`, **Then** Vy replies.
4. **Given** the written list of actions (a typed mention from each of the web, desktop and mobile clients, a mention typed from a client on a slowed connection, a message with no mention, a pasted mention, a quoted reply, a forwarded message, a message with a link, an edit, an edit within two or three seconds with and without a mention added, a delete, a delete that is undone, a reaction, a message posted by another app, a member added and removed, the app installed and removed, a message in a meeting chat), **When** each is done in a test conversation, **Then** the skeleton's record shows which activities arrived for it, as types and counts, and every message Graph lists that didn't arrive.
5. **Given** the staging deployment on the socket path, with nothing stopped by the test, **When** a sender posts at least 4,700 requests in a test chat as a member of it, one every 45 s, **Then** at most 4 of them get no reply, the record says how many activities each of finding 17's remedies caught, and at least 95% of the requests are answered within 3 seconds.
6. **Given** the run is over, **When** its results are written up, **Then** what holds for any tenant is published with this feature, and everything about the staging tenant goes to its deployment record, outside the repository.
7. **Given** the three actions of FR-075 (a quoted reply to one of Vy's posts and a forward of one, Vy added to a second listed test chat, and a mention typed by a member to whom the app is not available), **When** each is done, **Then** the skeleton's record shows how Graph names the author of Vy's own post and of what quotes or forwards it, what arrived when Vy was added and whether it names who added it, and whether anything arrived from that member: types, field names and counts, with no content.

---

### Edge Cases

- A message mentions Vy but not first, or mentions Vy and says nothing else: it is addressed, matches no command, and gets the fixed line of User Story 1, scenario 7.
- A message mentions Vy and other people: it is addressed to Vy; the other mentions are text to the router.
- A message's sender is an app or a bot, Vy itself included: it is not addressed to Vy, whatever it mentions.
- An activity has no ID, so it can't be deduplicated: it is dropped and counted.
- The same activity reaches two pods at the same instant: exactly one handles it.
- The shared state store becomes unavailable while Vy runs: each pod deduplicates by itself, says so in its logs, counts and health, and goes on handling. The rule of FR-054 is off for that time, so a message edited within seconds is not answered a second time by another pod.
- The decline-everything switch is turned on while a request is in flight: that request finishes; the next gets the notice.
- The decline-everything switch is on, and a message addressed to Vy arrives from an unlisted conversation, or arrives twice: it gets no notice in the first case and one notice in the second (FR-066).
- As the investigator, a message addressed to Vy arrives from a person who is not one of its users, with the decline-everything switch on or off: it gets no reply and no notice, and is counted and logged as FR-073 says.
- As the investigator, a message from such a person does not mention Vy in a group chat: it is dropped as unaddressed, like anyone's, and the count of FR-073 does not include it.
- As the investigator, a message that mentions Vy carries no directory object ID for its sender: by the adapter's rule its sender is an app, so it is dropped as unaddressed (FR-067). Were that rule to change, the sender would be refused as not one of Vy's users.
- A pod starts and can't read the switch's state: it declines every request until it can, and is not ready until then, so a rollout or a drain doesn't replace pods that are serving with pods that decline (FR-017).
- A request's body or a message's text is over its size limit: the request is refused before it is read in full, the message is not routed, and each is counted.
- A message arrives from an unlisted conversation and is not addressed to Vy: it is counted and nothing else, in every environment.
- A message arrives from a meeting chat: in this feature it is handled as a group chat's is. What its activity carries is recorded, so that the rule of FR-034 can be fixed.
- An activity that is not a message (an install, a member change, a reaction, a delete, an invoke): acknowledged, counted by type and not handled in this feature.
- A handler fails: the requester gets a short fixed error with no detail, the failure is recorded without content, and other requests are unaffected.
- SIGTERM arrives before Vy has connected anything: it exits and connects nothing.
- Socket path: a region the deployment requires can't be reached. The pod connects where it can and handles what arrives, stays not ready, and says which region is missing. A region that is not required and can't be reached shows in the pod's health and doesn't hold its readiness back.
- Socket path: an activity is held for a ready frame that never comes, because the connection fails first. It is counted as lost, with its ID.
- Socket path: an activity is held past its envelope's deadline. It is answered on the socket as an error and counted.
- Socket path: more activities arrive before a connection's ready frame than the host holds. Those over the limit are answered as errors and counted.
- Socket path: a `messageUpdate` arrives long after its message was created, or for a message Vy has handled. It is an edit, and Vy does nothing with it.
- Socket path: a person edits a message within the window to add a mention of Vy that the original lacked. The original was dropped unrecorded, so the update is handled as a request. That is what the person meant.
- Socket path: the `message` arrives after its `messageUpdate` was handled as the message. It is a duplicate.
- Socket path: a `messageUpdate` that qualifies doesn't carry what a message carries. It is counted and dropped.
- Socket path: the pod that takes over stalls. The stopping pod waits for quiet and closes; the stalled pod connects by itself once the other is gone.
- Socket path: two pods are told to stop and one pod stands by. One hands over; the other closes as in User Story 4, scenario 4.
- Socket path: two pods stand by and one pod is told to stop. Exactly one takes its connections; the other goes on standing by.
- Socket path: a pod that holds connections crashes. Its record in the shared state store expires, and a pod standing by connects by itself then, not at the end of its wait.
- Socket path: a pod that holds connections can't reach the shared state store, though the store is up. Its record expires while it lives. If a pod is standing by then, as during a rollout or a replacement, it reads that as a crash and connects by itself. One pod more than intended then holds connections, and the stop that pod was standing by for finds no pod to take over (FR-049). It is counted (FR-058), and the plan sets the record's lifetime with it in mind.
- Socket path: a pod stops with no pod to take over, and its replacement starts on another node after the stop is over. The replacement finds the stop on record and connects by itself then.
- Socket path: the shared state store can't be reached while a pod stands by. That is not a pod that left: the pod goes on standing by until its wait ends.
- Socket path: the connection a renewal or a takeover opens is refused over Teams' limit. The connection it was to replace stays open, and the takeover counts as failed.
- Socket path: the deployment is scaled down. No pod stands by, so the stop is the old one, with the loss the research note measured for it (finding 11).
- Socket path: a gateway answers for a socket host with a redirect to its own page. Vy treats it as a failure, never follows it, and names the host.

## Requirements *(mandatory)*

### What the socket-mode decision settled

Spec 001 closed on 28 December 2026 with a go with a stated loss: socket mode is supported for development and staging, and for production once the loss on requests has been measured (PLAN.md §6, decision record). This spec was written for both delivery paths before that decision. What the decision settles here:

- **The socket path is built.** The requirements under "The socket path" and User Story 4 apply.
- **The walking skeleton runs on the socket path** (FR-061), in a cluster with no inbound access. The HTTPS path is proven on loopback only.
- **Local work against Teams** (User Story 5, scenario 2) uses socket mode, outbound only.
- **What a go with a stated loss adds.** The figure and where a deployment reads it are PLAN.md's (§6, §9), the line in Vy's help is spec 005's, and the alerts are spec 006's. This spec's part is the counts they need (FR-057, FR-058).
- **The decision's condition is this feature's to meet.** The loss the go states was measured on messages that mention no one, which Vy drops. For a request, the kind of message Vy serves, the spike has none lost of 430, a bound of about 1 in 117 and no better. So the walking skeleton measures the loss on requests, on the host that ships (FR-070, SC-015). It counts a request as lost when it gets no reply, whether or not it reached a pod: the spike's bot answered nothing in its loss runs and could only ask whether a message arrived, and both messages its measurement lost had reached a pod. The same run is the first test against Teams of finding 17's two remedies (FR-053, FR-054), which this spec otherwise tests against made-up frames on loopback, and it reads the 3-second target over days and not over a hundred requests (SC-001).
- **The idle bot's figure is settled.** Its run lost none of 4,700 messages, so reading each chat through Graph on a schedule is not needed, and is not in this spec.

If the walking skeleton's run fails its line with no fault of Vy's to fix (FR-070), socket mode's support in production is decided again (PLAN.md §6), by a change to the plan and to this spec.

### Functional Requirements

**Receiving and routing, on both paths**

- **FR-001**: Vy MUST run as one service that receives activities by one delivery path at a time, chosen by `VY_DELIVERY`: `http`, the default, or `socket`. Any other value MUST stop Vy at startup.
- **FR-002**: Both paths MUST hand each activity to the same handling code through one delivery interface. Nothing past that interface may know which path delivered an activity.
- **FR-003**: Vy MUST acknowledge every activity it accepts at once, within the delivery path's own deadline, and do any slower work after acknowledging.
- **FR-066**: Vy MUST check every activity in this order, on both paths, and an activity that fails a step goes no further:
  1. it is authentic (FR-013);
  2. it is from Vy's own tenant (FR-014);
  3. outside production, its conversation is listed (FR-016);
  4. outside production, its arrival is logged (FR-065);
  5. it is a message, or a `messageUpdate` that FR-054 treats as one; anything else is acknowledged and counted (FR-011);
  6. it is addressed to Vy (FR-004, FR-067);
     - **6a.** as the investigator, its sender is one of Vy's users (FR-073);
  7. it is claimed, by its ID in its conversation (FR-009);
  8. the decline-everything switch is off; when it is on, the requester gets its notice (FR-017);
  9. it is routed to a command (FR-007), unless the pod is at its bound of requests (FR-071).

  Before step 2 has passed nothing of an activity is logged, and a rejection is a count. Before step 4 the only line is the one FR-016 allows. On the socket path steps 1 to 4 run on each frame as it arrives, so an activity held under FR-053 is logged when it comes and waits between steps 4 and 5. A message that fails step 6a is a count and the line of FR-073. The step has a letter and not a number of its own because the other steps' numbers are cited across this feature's documents and its code. In the local mode of FR-018, steps 1 to 3 and 6a are skipped.
- **FR-004**: At its step in FR-066, Vy MUST decide whether a message is addressed to it. In a group chat it is addressed when its mention entities include Vy's own ID. In the one-on-one chat every message is addressed. Text that merely reads like a mention MUST NOT count.
- **FR-067**: A message whose sender is an app or a bot, Vy itself included, MUST be treated as not addressed to Vy, whatever it mentions and also in the one-on-one chat. It is dropped as FR-005 says. A message that an automation posts with a person's account has that person as its sender.
- **FR-005**: A message that is not addressed to Vy MUST go no further: it is not parsed, not deduplicated, not written to shared state, and no log line is written for it. Its only trace MUST be a count by reason and activity type, with no ID. The arrival log of FR-065, which exists outside production only, is the one exception.
- **FR-006**: Before matching a command, Vy MUST remove its own mention and each quote placeholder whose ID matches a quoted-reply entity on the same message, wherever it sits. Any other tag of that form stays as text. Vy MUST read the message's text only, never its HTML or a quote's preview (research note, finding 7).
- **FR-007**: The word after Vy's mention MUST select the command, and the rest of the text MUST be passed to it unparsed. In the one-on-one chat no mention is needed. A message that matches no command MUST get a short fixed reply that lists the commands Vy has. Vy MUST NOT guess a command.
- **FR-008**: A later feature MUST be able to add a command by registering a handler, with no change to delivery, the guards or deduplication. The handler MUST be given the requester's ID, the conversation's ID and kind (a group chat, a one-on-one chat or, once FR-034's rule is fixed, a meeting chat), the text after the command word, the requester's directory object ID where the activity carries one, and a way to reply.
- **FR-009**: Vy MUST handle each activity once across all pods. An activity is known by its ID in its conversation: a Teams message ID is unique inside its conversation only, so the ID alone would make two requests from two chats one. After the addressed check, a pod claims the activity in the shared state store in one atomic step, and only the pod that claims it handles the activity. A claim holds a digest of the two IDs and nothing else, and MUST expire. A claim MUST last at least ten times the window of FR-054, and at least one minute: the spike saw messages reach a pod up to 16 s after Teams created them, with nothing else happening (research note, question 8's run), and a copy that late must still find the claim.
- **FR-010**: When the shared state store is unavailable, each pod MUST deduplicate by itself, go on handling requests, and report the fallback in its logs, its counts and its health. The rule of FR-054 is off for that time.
- **FR-011**: An activity that is not a message MUST be acknowledged as its delivery path expects, counted by type, and otherwise left alone in this feature. FR-054 is the one exception.
- **FR-012**: When a handler fails, Vy MUST send the requester a short fixed error with no detail, record the failure without content, and go on handling other requests.

**Guards**

- **FR-013**: Vy MUST authenticate every inbound activity itself, by the strongest means its delivery path has, before any handler runs. On the HTTPS path that is the Bot Service token. Vy MUST accept it only when it is signed by a key Bot Service publishes, carries Bot Service's issuer and no other, is for Vy's own client ID, is inside its validity period, and names a reply address whose host is the activity's own. A token from any other issuer, the tenant's own sign-in service included, MUST be refused, and so MUST a token that names no reply address. On the socket path it is the connection Vy opened, over verified TLS, to allowed Microsoft hosts with its own credentials (constitution principle I).
- **FR-014**: Vy MUST reject an activity from a tenant other than its own, or one that names no tenant, before any handler runs, and count it.
- **FR-015**: `VY_ENVIRONMENT` MUST take `development`, `staging` or `production`, and default to `development`. Any other value MUST stop Vy at startup.
- **FR-016**: Unless `VY_ENVIRONMENT` is `production`, Vy MUST accept activities only from the conversations listed in `VY_ALLOWED_CONVERSATIONS`, drop any other at its step in FR-066 with no reply, and refuse to start when the list is empty. A conversation is listed by its whole ID, and nothing in the list matches more than one conversation. When `VY_ENVIRONMENT` is `production` and the list is not empty, Vy MUST refuse to start and name both settings: a development bot's settings always carry the list, so one given `production` by mistake stops there. The message says that a production bot takes no list, and that a bot meant for development needs its environment changed and not its list emptied. For a message that is addressed to Vy from an unlisted conversation, Vy MAY log that conversation's ID and nothing else, so that a developer can find the ID of a test chat they mean to list. For this one purpose the addressed check is made early, on the mention entities alone. Nothing else is logged for an unlisted conversation: the arrival log of FR-065 leaves it out.
- **FR-017**: Vy MUST have a switch that makes it decline every request. While it is on, a message addressed to Vy gets a short notice that carries no content, no command runs, and unaddressed messages are dropped as always. Turning it on or off MUST take effect on every pod within 5 minutes of the operator's change, without a new image, and its state MUST show in Vy's health and logs. The switch MUST work while the shared state store is unavailable. A pod keeps the last state it read while it can't read a newer one, and says so in its health. A state that is read and is neither on nor off MUST be taken as on, and shown as invalid in Vy's health and logs. A pod that can't read the state when it starts MUST decline every request until it can. Such a pod MUST NOT be ready (FR-027), so that a rollout or a drain doesn't replace pods that are serving with pods that decline. On the HTTPS path it is then sent no requests. So if every pod starts while the state can't be read, people get no answer where they would have got the notice; that cost is accepted, since a rollout while the state can't be read is the likelier case. On the socket path such a pod is not handed connections (FR-045). If no pod holds any, it still connects (FR-046) and declines what arrives.
- **FR-018**: Vy MAY accept unauthenticated activities, and skip the tenant check, the allowed-conversations guard and the check of the investigator's users (FR-073), only when no bot credentials are configured and it listens on the loopback interface alone. It MUST refuse to start in that mode when it detects that it runs in a cluster. With bot credentials configured it MUST authenticate, whatever address it listens on. With `VY_ENVIRONMENT` set to `production` and no bot credentials, Vy MUST refuse to start: a production bot is never in this mode.
- **FR-019**: Vy MUST make outbound calls only to allowed hosts. It MUST check the host of each activity's reply address against that list before it replies, and MUST send a credential only to the host it was issued for. An HTTP redirect is never followed. The redirect that is a field of the socket service's negotiate answer is followed only to an allowed socket host. A refused call is counted and its host is named in the log, and no token leaves Vy.
- **FR-020**: Vy MUST verify every Microsoft host it sends a credential to against a list of public certificate authorities shipped in its image: the sign-in host, the reply host, Graph and, on the socket path, both socket hosts. The same holds for the host Vy fetches Bot Service's signing keys from, which is sent no credential and decides which tokens Vy accepts. It MUST ignore trust settings in its environment for these hosts, and MUST refuse to start, naming the host, when the certificate of one fails (research note, finding 3). A host that can't be reached is not a failure of that kind: Vy does not stop for it, reports it, and is not ready while it is a host the pod needs to take messages. The LLM provider's host is not on this list (spec 003).
- **FR-021**: Every outbound HTTP client, Vy's own and those inside the libraries it uses, MUST keep idle connections alive or notice a dead one, and MUST put a time limit on every call, so that no call waits without end (research note, finding 1). The sign-in library's fetch of the tenant's configuration is one known case of a library's call with no limit (finding 15). The Agents SDK's reply client is another known case: as shipped it opens a new HTTP session for each turn, so every reply pays for a new connection to Teams (research note, question 8's run). Vy MUST give the SDK's adapter a client that keeps its connection to the reply host from one turn to the next. A test MUST show this on Linux, macOS and Windows, run natively on each.
- **FR-022**: Secrets MUST come from the environment or the secret store, and MUST NOT appear in a log, a reply, an error or a health answer. The secrets are the client secret, every token Vy is issued, the socket's access token, which is carried in the socket's address, and the shared state store's password. No address that carries one is logged.
- **FR-068**: Vy MUST limit the size of an inbound activity and of the text it passes to a handler. On the HTTPS path a request whose body is over the limit is refused before the body is read in full; on the socket path a frame over the limit goes no further. Each is counted. An addressed message whose text is over the text limit is not routed, and the requester gets a short fixed line that says so.
- **FR-071**: Vy MUST bound the number of requests a pod handles at one time: a setting. A request over the bound is not routed, the requester gets a short fixed line that says Vy is busy, and it is counted. Vy MUST also bound its fixed lines: a set number being sent at one time, and one of each kind to a conversation in a set time. A request past either gets no line, and is counted by which bound it met. Rate limits for a person or a conversation are spec 005's.

**Configuration**

- **FR-023**: Every setting MUST be read in one place from `VY_*` environment variables and validated at startup. A missing or invalid one MUST stop Vy with a message that names the setting. Each MUST be documented in `.env.example` with the safe local choice as its default.
- **FR-024**: No setting may switch off authentication, the tenant check, the host list, certificate verification, the allowed-conversations guard or, for the investigator, the check of its users, except as FR-018 allows for local work. Nor may the value of a setting carry an option that does: the shared state store's address takes no options of its own.

**The two agents** (PLAN.md §1)

- **FR-072**: Vy MUST run as one of two profiles, chosen by `VY_PROFILE`: `assistant`, the default, or `investigator`. Any other value MUST stop Vy at startup. Every requirement of this spec holds for both profiles unless it says otherwise. Vy MUST refuse to start, naming the setting, when a setting that belongs to the other profile is set: as the assistant, `VY_AGENT_ALLOWED_USERS`, `VY_ASSISTANT_APP_ID` or any setting whose name begins with `VY_CASE_`; as the investigator, `VY_INVESTIGATOR_APP_ID`. Some of these settings are later specs' (PLAN.md §7), and this feature knows their names only to refuse them. So the assistant never holds a credential for case data, and a list of users set on the assistant, which answers everyone, is found at start and not believed. The message says where such a name can come from, since in a cluster a Service of the pod's namespace sets variables too.
- **FR-073**: As the investigator, Vy MUST answer a message addressed to it only when its sender is one of its users: a person whose directory object ID is in `VY_AGENT_ALLOWED_USERS`. The check is step 6a of FR-066, after the addressed check and before the claim. A sender that carries no directory object ID is not one of its users: by the adapter's rule such a sender is an app and ends at step 6 (FR-067), and the check refuses it all the same. A message that fails the check MUST get no reply and no notice, MUST NOT be claimed or written to shared state, and MUST be counted. Vy MUST also write one log line for it, with the activity's, the conversation's and the requester's IDs as a `request` line has them, at most once an hour for a requester, from a table of a fixed size in the pod's memory that drops its oldest entry when it is full, so that a requester may be logged again sooner and is never left out: it is the record of a refused attempt, and what lets an operator find where the two lists disagree. Outside production the arrival line of FR-065 is written as for any activity. A message that is not addressed to Vy never reaches the step, so the count is of one thing, a person who is not on the list addressed Vy. It counts arrivals and not messages: a refused message is not claimed, so a second copy of it is counted again. The list MUST hold directory object IDs and nothing else. It never holds the ID Teams gives each bot for a person, which differs from bot to bot and which nobody knows before that person's first message. With bot credentials configured, the investigator MUST refuse to start when the list is empty or holds an entry of another form. In the local mode of FR-018 the list is ignored. As the assistant, Vy has no list, and the step passes every sender. In this feature a person's directory object ID is written to no log, no count and no shared state, and the log's `requester` is never it; the line above carries the requester's ID as Teams gives it, like every other line. A handler is given the ID to compare it with. A later spec whose handler must store or record it says so in a requirement of its own, under the rule the case-data amendment sets for what may be stored (PLAN.md §1). This check stands beside the app's availability in Teams, which a deployment sets for the same people and which Vy can't see (PLAN.md §1).
- **FR-074**: Every log line written once the settings are read, and both health answers, MUST say which profile the pod runs as, so that two agents whose logs share a pipeline can be told apart. A line written before that, as a refusal to start over a setting is, carries the pod's ID alone.

**Starting, stopping and observing**

- **FR-025**: Vy MUST act on SIGTERM from its process's first line, and its image MUST run it under an init process, so that a signal at any moment of its startup stops it (research note, finding 10). A pod stopped while starting MUST say so in its log.
- **FR-026**: On SIGTERM a pod MUST finish the requests it is handling within its grace period, log by ID any it could not finish, and exit cleanly.
- **FR-044**: A pod MUST fetch its first token and build its sign-in client when it starts, before it takes an activity: on the socket path, before it connects or stands by. Nothing on that path may block the pod from doing other work or wait without a time limit (research note, finding 15). Otherwise a pod's first reply, on either path, holds up every request and both health answers behind it.
- **FR-027**: Vy MUST answer two health questions: whether the process is alive, and whether the pod can take messages now. Readiness MUST reflect that state and never a timer. On the HTTPS path a pod is ready when it has passed its startup checks and can accept and authenticate an activity. A dependency that is down but not needed for that MUST show as degraded without failing readiness, except as FR-017 says for a pod that can't read the switch's state when it starts. The answers MUST carry no content and no secret.
- **FR-028**: Every request Vy handles MUST be traceable by its activity ID, its conversation's and requester's IDs, its outcome, and its times: from arrival to acknowledgement and from arrival to reply. Logs and counts MUST hold no message text, name, email address, token or secret (constitution principle VI).
- **FR-029**: A test MUST push a marker string through Vy as the text, the sender's name, the conversation's name, an attachment and an entity of a message that is answered, one whose handler fails, one that is not addressed to Vy, one from an unlisted conversation, one addressed to the investigator by a sender who is not one of its users, a `messageUpdate`, one that gets the decline notice, one over the text limit, one held for a ready frame and lost, and one unfinished when the pod stops, and as the value of an invoke; and assert that the marker is in no captured log, count or error report, with the arrival log of FR-065 on. A second marker MUST stand in for each secret of FR-022, including the store's password in an address that fails validation and the socket's access token in a socket that fails to open, and the test MUST assert that it is in no captured log, reply, error report or health answer. A third marker, a made-up directory object ID, MUST stand as the sender's in every case, sent in upper case and searched for without regard to case, since the adapter reads it in lower case; the test MUST assert that it is in no captured log, count or shared record (FR-073).

**Image, checks and the core's boundary**

- **FR-030**: Vy MUST have its own image definition. The image MUST run as a user without root rights, under an init process, with the public certificate authorities of FR-020 inside it and no secret.
- **FR-031**: On every pull request CI MUST build the image, start a container from it with no bot credentials, check that its health answers and that it stops on a signal, including one sent while it starts, and scan it for known vulnerabilities and misconfigurations. The job MUST be a required check.
- **FR-032**: This feature MUST fix the core's package path. An automated check in the commit hook and in CI MUST fail when the core imports a channel SDK, a transport or a vendor client (constitution principle III).

**The Teams app and its registrations**

- **FR-033**: The repository MUST hold the Teams app manifest as a template that a deployment fills from its own settings. No deployment's IDs are committed. CI MUST check that the template yields a valid manifest.
- **FR-034**: The manifest MUST declare the `personal` and group-chat scopes and the resource-specific permissions `ChatMessage.Read.Chat` and `ChatMember.Read.Chat`, and no tenant-wide permission. Vy MUST tell a meeting chat from a group chat by what the incoming activity itself carries, so the manifest adds no permission for it. The rule is fixed from what the walking skeleton records for a message in a meeting chat (FR-062). If the activity can't tell the two apart, the manifest gains a permission by a change to this spec before spec 004, and the app is consented to again in each chat. The manifest is filled for one profile (FR-072): its name, and its own list of resource-specific permissions. In this feature both profiles' lists are the two above; a later spec adds to one profile's list and leaves the other's as it is (PLAN.md §1).
- **FR-035**: Vy MUST NOT install itself for anyone. The documentation MUST say how an admin pre-installs it in the personal scope with an app setup policy, and that people it isn't made available to can't mention it (research note, finding 5).
- **FR-036**: The documentation MUST say how a deployment registers a bot for each environment, each with its own identity, and how a developer creates their own dev bot, including what socket mode needs of a registration. It MUST hold no deployment's names or IDs.

**The HTTPS path**

- **FR-037**: On the HTTPS path Vy MUST accept activities at one messaging endpoint and nowhere else, validate each request's token before reading its body as an activity, and answer within the time Bot Service waits. Before the token is validated Vy reads the request's headers and nothing else, and a token signed by a key Vy does not know causes a fetch of keys no more often than a set time allows, so that a caller with no valid token can make Vy do nothing but refuse.
- **FR-038**: The health endpoints MUST NOT accept activities, and MUST be separable from the messaging endpoint, so that a deployment can expose the one and not the other.
- **FR-039**: A pod that is stopping on the HTTPS path MUST report not ready at once and MUST go on answering the requests that still reach it until it exits.
- **FR-040**: When `VY_DELIVERY` is `socket`, Vy MUST NOT serve the messaging endpoint at all.

**The socket path** (see "What the socket-mode decision settled")

- **FR-041**: Each pod MUST open one outbound connection for each region Teams offers, with Vy's own credentials, to allowed socket hosts only. The socket path MUST need no inbound access from outside the cluster.
- **FR-042**: The transport MUST be Microsoft's MIT-licensed code, copied unchanged with its copyright notice and the commit it was copied from. Vy's own behaviour MUST live in its host around that code, so that a later copy replaces the transport without losing it.
- **FR-043**: The host MUST turn each envelope into an activity for the delivery interface of FR-002, and answer the envelope within its deadline: an acknowledgement for a message, the status and body for an invoke, an error when handling failed.
- **FR-045**: On the socket path a pod is ready only when it is connected in every region the deployment requires, or when it holds no connections and can be handed some. It is not ready at any other time (research note, finding 6). A pod that can't read the decline-everything switch's state when it starts can't be handed any, and is not ready until it has read it (FR-017). The required regions are a setting, which defaults to every region Teams offers. A pod still connects in every region Teams offers (FR-041), and its health shows each region that is connected but not required, or required but not connected. The documentation MUST say that the research note never tested whether a pod needs every region, nor what becomes of a message Teams routes through a region where no pod is connected. A pod handles whatever arrives on the connections it has, whatever its readiness says.
- **FR-046**: A pod that starts while another pod holds connections MUST stand by. A pod that starts when none does MUST connect at once. A pod standing by MUST connect by itself when a pod's connections were lost with no pod taking them: a pod that held connections left the shared state store without having been marked as stopping, a stop ended with no pod taking over (FR-049), or a takeover the pod was part of failed and the pod it took from is gone. A stop that no pod took over MUST stay on record in the store for a set time, so that a pod that starts after it, as a replacement on another node does, learns of it and connects without waiting out its wait. The spike met that case once, when a cluster moved a pod. One pod connects for each pod whose connections were lost. A store that can't be reached is not a pod that left. In any case a pod standing by connects after a set wait: a setting, with the spike's 90 s as its default.
- **FR-047**: On SIGTERM a pod that holds connections MUST hand them to a pod standing by. The taking pod opens one connection per region, each naming the stopping pod's connection as the one it replaces (research note, findings 11 and 15).
- **FR-048**: After a handover the stopping pod MUST go on handling until the connections it handed over have had no message for a set time and its requests in flight are answered, up to a limit. Then it closes. Both times are settings, with the spike's 5 s and 20 s as their defaults. A close forced by the limit MUST be logged and counted.
- **FR-049**: A stopping pod MUST wait a set time for a pod to take over: a setting, with the spike's 15 s as its default. With none, it closes all its connections as it would without a handover, and the stop MUST be logged and counted as one no pod took over. After a takeover that failed or whose answer was lost, it MUST wait for quiet as in FR-048, and the stop MUST be logged and counted as failed.
- **FR-050**: From the moment a stopping pod gives its connections away, it MUST NOT renew them.
- **FR-051**: The whole stop MUST fit the pod's termination grace period. The documentation MUST state the period a deployment has to set for the default waits, and that those defaults come from one cluster with the image already on its nodes (research note, finding 15). A pod MUST be told its grace period, MUST close whatever it is waiting for shortly before the period ends, and MUST log that close as forced.
- **FR-052**: Pods MUST coordinate through the shared state store: which pod holds connections, which is stopping, the connection IDs handed over, and a stop that no pod took over, as metadata that expires. A pod's record MUST expire within a set time of the pod's last sign of life, so that a pod that crashed is noticed (FR-046). The socket path MUST NOT add a listener through which one pod instructs another. A pod MUST open connections for a handover only while it holds none and is not stopping. When the store is unavailable, a starting pod connects by itself and a stopping pod closes as in FR-049, each logged and counted.
- **FR-069**: Exactly one pod MUST take a stopping pod's connections, and a pod standing by MUST take from at most one stopping pod. The step that settles which is atomic, as the claim of FR-009 is.
- **FR-053**: The host MUST hold an activity that arrives on a connection before that connection's ready frame, and dispatch it when the frame comes, without changing the copied transport. Held activities MUST be dispatched in the order they came. The number held on one connection MUST have a limit, and an activity over it is answered on the socket as an error and counted. Each held activity MUST be counted. (Research note, finding 17: seen twice in the spike, each time 0.018 s before the ready frame. The remedy is untested against Teams until the run of FR-070.)
- **FR-054**: Vy MUST treat a `messageUpdate` as the message itself when the update's own timestamp is within a set window of the message's creation time, both as Teams gives them. No pod's clock enters the comparison, and an update that doesn't carry both times is an edit. Such an update goes through the same steps as a message from step 5 of FR-066: the addressed check on what the update itself carries, the claim on the message's ID, then the router. Whether it is handled is settled by that claim at step 7, as for a message, and the store is not read for it before: an update for a message that a pod has already claimed fails its claim and is counted as an edit. Any other `messageUpdate` is an edit, which this feature ignores. While the shared state store is unavailable this rule is off: every `messageUpdate` is an edit, and each one that would have qualified is counted. The window MUST be a setting. The plan sets a provisional default from the delays the spike measured, and the walking skeleton's record (FR-062) confirms or changes it before this feature is done. Each update handled this way MUST be counted. (Research note, finding 17. The remedy is untested against Teams until the run of FR-070. The three messages the spike saw delivered this way were each a post that Teams took 4 to 5 s to accept, though most posts that slow arrived as ordinary messages. It is not known whether a message a person types is ever delivered this way, or what such an update carries.)
- **FR-055**: The rule of FR-054 MUST sit in the handling code that both paths share. It has been seen on the socket path only.
- **FR-056**: When a connection is refused because the bot is over Teams' limit for a region, the pod MUST count the refusal and try again with growing pauses. A pod that holds no connection in that region stays not ready. A refused renewal MUST leave the connection it was to replace open, and a refused takeover is a failed one (FR-049). The documentation MUST state the limit of four connections a region, and that a renewal and a handover each hold one connection more than the pod count for some seconds. It is not known whether a connection being replaced counts toward the limit. Until a run with four pods shows that it doesn't, the documentation MUST give three as the most pods a deployment runs in socket mode: the most the spike ran, and not a count shown to be safe, since at three a handover and another pod's renewal at the same moment also make five.
- **FR-057**: The host MUST log each connection lost with how it ended, a silence or a close, with the error's type and close code and never its text, and how long the connection had been silent. Each pod MUST record, at a regular interval and for each region, the frames received and the longest silence between two. The silence after which a connection is taken for lost MUST be a setting, with the transport's 30 s as its default (research note, finding 13).
- **FR-058**: The host MUST count stops by how they ended (taken over, no pod took over, failed, forced), the time a deployment spends one pod short, connections lost outside a stop, pods standing by that connected by themselves and what made each do so, activities held and those refused over the hold's limit, updates handled as messages and those left as edits while the store was unavailable, duplicates and refused connections.
- **FR-059**: A stop with no pod standing by, as in a scale-down, closes as in FR-049. The documentation MUST say so, with the loss the research note measured for such a stop, and that a deployment in socket mode does not scale down automatically.

**The walking skeleton**

- **FR-060**: Outside production, Vy MUST have two diagnostic commands. `echo` replies in the conversation with the text that follows it, as plain text, up to a set length. `read`, in a group chat, reads the chat's messages and members through Graph with an app-only token and replies with counts only: messages read, members, and members with a visible-history date. Neither command exists when `VY_ENVIRONMENT` is `production`.
- **FR-061**: The foundation MUST be deployed to staging from the image CI built, with at least two pods, and answer `echo` and `read` in a test group chat and `echo` in a one-on-one chat, through the delivery path its deployment chose. That run against Teams completes this feature, together with the measurement of FR-070 where the run is on the socket path. The other path is proven on loopback only, the published record (FR-063) MUST say which path ran against Teams, and the path that didn't is first shown there by the first deployment that uses it.
- **FR-062**: The skeleton MUST record what Teams delivers for a written list of actions in a test conversation, as activity types and counts, and compare the messages that arrived with the chat's list in Graph. Every message missing or extra MUST be reported with its kind and no content. For each `messageUpdate` the record MUST hold its event type as Teams names it, which fields it carries, whether it has mention entities, and the time between the message's creation and the update: types, field names and times, and no content. That is what FR-054's addressed check on an update depends on. The default of FR-054's window is confirmed or changed from that record. For the app's removal the record MUST say whether any activity arrived for it. The spike saw an install arrive and never a removal, and Vy deletes a person's preferences when it learns they removed it (constitution principle IV), so later features depend on that event. The mention typed on a slowed connection is on the list because of FR-054's three cases; that a slow client reproduces what Teams' own slow acceptance did is a guess.
- **FR-063**: What the skeleton shows for any tenant MUST be published with this feature: what arrives for each action, whether the Graph reads work with the app's own permissions and no further request to Microsoft, whether the pre-installed personal scope works, and the times from a message to its reply. Nothing that identifies the staging tenant may be in it.
- **FR-064**: The Graph reads MUST follow the outbound rules of FR-019 to FR-021, and the Graph token MUST go to Graph only.
- **FR-075**: The skeleton MUST also record three facts that the two agents' later specs rest on (PLAN.md §1), each as types, field names and counts with no content. First, how Graph lists a post the bot itself made, its `echo` reply: the names of the fields that give its author, and whether the author's application ID is the bot's own client ID; and the same for what a quoted reply to that post, and a forward of it into one of the listed test chats, carry of its author. Second, what arrives when the bot is added to a second listed test chat: each activity's type, the names of its fields, whether one of them names who added the bot, and how many activities arrive. The arrival line gives only the types and their number, so outside production Vy writes one more line for each `conversationUpdate` and `installationUpdate` from a listed conversation: its type, the names of the fields it carries, and whether its sender is other than the bot, with no field's value. Third, whether anything arrives when a member of the test chat to whom the app is not available tries to mention the bot. For that third test the member is on the bot's own list of users, or the bot runs as the assistant, so that Teams' control is the only one being tested. The record names that member by a label from the list of actions and holds no ID of a person. What these show is published as FR-063 says.
- **FR-065**: Outside production, Vy MUST log each activity from a listed conversation as it arrives, at its step in FR-066 and before the addressed check: its ID, its type, its conversation's ID and, on the socket path, its envelope's ID, its connection and its region. The line MUST hold nothing of the activity's text or its sender. It is what lets a message that arrived and was dropped be told from one that never came (research note, findings 15 to 17), and what FR-062 compares with Graph's list. When `VY_ENVIRONMENT` is `production` this log MUST NOT exist, and no setting may turn it on there.
- **FR-070**: Where the walking skeleton runs on the socket path, it MUST measure the loss on requests. This is the condition of spec 001's decision (PLAN.md §6). A sender posts at least 4,700 requests in one test chat, as a member of it, each a mention of Vy with `echo` and a number of its own, one every 45 s, to at least two pods, with nothing stopped by the test. The reply returns the number, which is how a reply in Graph's list is matched to its request. A request is lost when Graph lists it and Graph lists no reply to it. For each lost request the record MUST say which it was: no frame reached any pod, by the arrival log (FR-065); or a frame arrived and the request was not answered, with what became of it. Graph's list and the logs MUST be read at least one minute after the last request, since a message can arrive many seconds late (FR-009). The run passes with at most 4 lost, the line the spike's idle bot's run was held to. A request that Graph lists more than one reply to is not lost, and the record MUST list it. The run MAY be made in parts, as the spike's measurement was when its sender stopped by itself after twelve hours: a part ends when the sender does and never on the count so far, and the record lists the parts and the gaps between them. When the cluster replaces a pod, a request sent between that pod's stop signal and the moment its replacement's connections are ready is counted with the stops and listed, not in the line, as in the idle bot's run; the 4,700 are counted without these. The record MUST also give: how many activities were held for a ready frame and how many updates were handled as messages, with what became of each (FR-053, FR-054, FR-058); the share of the requests answered within 3 seconds (SC-001); and every connection lost and every pod the cluster replaced during the run. The line is stated here, before the run, and is not moved after it. If the run fails it and a fault in Vy accounts for any of the lost requests, the fault is fixed and the whole run is made again on the fixed build, with the failed run reported beside it. If it fails with no such fault, socket mode's support in production is decided again. This feature is not done until a run has passed or that decision is made.

### Testing *(mandatory)*

- **Tests are requested** for every user story in this feature (constitution Principle V): each story gets test tasks, and for core logic (the addressed check, placeholder removal, command routing, deduplication, the `messageUpdate` rule) they come before the implementation tasks they cover.
- Tests run on loopback with no bot credentials. The socket host is tested against a local stand-in for Teams' socket service, and Graph and the sign-in service are mocked at the HTTP layer. No test connects to Teams.
- The walking skeleton's run in staging is an acceptance step done by a person with the deployment's own bot, not a test in CI. The requests of FR-070's measurement are sent by an automation that posts as a member of the test chat, and that run is part of the same step.

### Key Entities

- **Activity**: one event Teams delivers to Vy: a message, an edit, an install, a member change and so on. It has an ID, a type, a conversation, a sender, a tenant and a reply address. Its text is content: held in memory while it is handled, and never stored or logged.
- **Deduplication claim**: an activity, known by its ID in its conversation, that one pod has claimed, in the shared state store. Nothing but a digest of the two IDs, and it expires.
- **Allowed conversations**: the conversation IDs a bot that is not production may act in. A deployment setting.
- **Settings**: everything a deployment configures, read once at startup and validated.
- **Profile**: which of the two agents a process is, the assistant or the investigator. A deployment setting.
- **The investigator's users**: the directory object IDs of the people the investigator answers. A deployment setting, and nothing Vy stores.
- **Connection state** (socket path): for each pod, whether it holds connections, stands by or is stopping, and for a handover the connection IDs passed on. Metadata in the shared state store, which expires.
- **Arrival log** (outside production): one line for each activity from a listed conversation, written as it arrives: IDs and the type, and nothing of the text or the sender.
- **Delivery record** (walking skeleton): for each action on the written list, the types and counts of the activities that arrived, and the comparison with Graph's list. No content.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In the walking skeleton, 95% of `echo` requests are answered within 3 seconds of being sent, over at least 100 requests, and the time from a message to its reply is recorded for each. Where the skeleton runs on the socket path, the same holds over the requests of FR-070's run. The time is taken from Teams' own timestamp of the request to the moment the reply's send returns.
- **SC-002**: Of at least 1,000 made-up messages that don't mention Vy, none produces a reply or a shared record. As production, none produces a log line; otherwise the only line for each is its arrival, by ID and type. In the walking skeleton, the messages dropped as unaddressed are compared with those Graph lists for the test chat, and every difference is reported with its kind (FR-062).
- **SC-003**: A bot that is not production answers in none of the conversations outside its list, in every test and in the walking skeleton.
- **SC-004**: An activity delivered twice, to one pod or to two at the same instant, is answered once in every one of at least 1,000 trials. Two activities with the same ID from two conversations are each answered.
- **SC-005**: An operator turns the decline-everything switch on, and every pod declines within 5 minutes, with no new image.
- **SC-006**: A developer with a fresh clone has Vy echoing a message on their own machine in under 15 minutes, with no bot credentials, no tunnel and nothing listening beyond loopback.
- **SC-007**: A pod signalled to stop at a random moment of its startup or its life exits within its grace period in every one of at least 100 trials.
- **SC-008**: Shown a certificate that no public authority issued for any of the Microsoft hosts, Vy refuses to start in every case, including when the environment's trust settings name that certificate's issuer.
- **SC-009**: After an idle connection is dropped without notice, the next call to that host succeeds or fails within 10 seconds, on Linux, macOS and Windows.
- **SC-010**: The two diagnostic commands are added through the same registration a later feature uses, and a change that makes the core import a channel SDK fails its check.
- **SC-011**: In the walking skeleton, Vy reads the test chat's messages and members with its own permissions, and the marker string of FR-029 is found in none of the staging pods' logs.
- **SC-012** (socket path): on loopback, every activity sent before a connection's ready frame, up to the hold's limit, is handled once that frame comes, and every `messageUpdate` sent in place of a message is handled once, in every one of at least 100 trials of each.
- **SC-013** (socket path, where the walking skeleton runs on it): at least 10 rollouts between two builds that both hand over are made under test traffic. Each stop's outcome is recorded, and every message missing against Graph's list is reported with its kind. This is a record and not a loss rate: the 300 stops that measure one are spec 006's.
- **SC-014** (socket path): a pod is never reported ready while it is neither connected in every required region nor standing by, in every start made on loopback and, where the walking skeleton runs on this path, in every start it makes.
- **SC-015** (socket path, where the walking skeleton runs on it): of at least 4,700 requests sent one every 45 s with nothing stopped, at most 4 get no reply, by Graph's list of the requests and of the replies (FR-070). Until this holds, socket mode is supported for development and staging only (PLAN.md §6).
- **SC-017**: As the investigator, of at least 1,000 made-up messages addressed to Vy by senders who are not its users, none produces a reply or a shared record, and each is counted. The only lines are the one of FR-073, at most once an hour for a requester, and outside production each message's arrival line. The same messages from one of its users are each answered.
- **SC-016**: In tests of each of Vy's outbound clients, every request that carries a credential goes to a host that credential was issued for, and a request to any other host is refused before it is sent (FR-019).

## Assumptions

- Spec 001 closed on 28 December 2026 with a go with a stated loss, and one condition for production. This spec is read with "What the socket-mode decision settled".
- Finding 17 of the research note is merged, and FR-053 to FR-055 follow it as it stood on 29 December 2026, with what the spike's last runs added to it.
- The foundation's fixed lines (the list of commands, the decline notice, the error) are in English. Vy's lines in Vietnamese and English are spec 005's templates, and nothing in this feature reaches production before them.
- The walking skeleton replies in the test conversation, for everyone there to see. Private delivery is spec 004's.
- A reply to a message that matches no command is this feature's fixed line. Naming the nearest command and its usage is spec 005's.
- Rate limits and the other guard rails shared through the store are spec 005's. This feature brings the store and uses it for deduplication and, on the socket path, for connection state.
- In local work the shared state store may run on loopback without TLS (constitution principle I). Everywhere else it needs authentication and TLS. The store is not one of Microsoft's hosts, so its certificate is verified against an authority the deployment names, or against the shipped list when it names none, and that verification can't be switched off.
- The developer platforms are Linux, macOS and Windows. Local work (User Story 5) is meant to run natively on each. The image is Linux, and the stop on SIGTERM (FR-025, FR-026) is a requirement on the image.
- PLAN.md §1 and §10 say an unaddressed message is dropped before any log line, with no exception. The arrival log outside production (FR-065) is one, decided in this spec's clarifications; the plan's wording follows in a change of its own.
- The Kubernetes manifests in this repository are spec 006's. The walking skeleton is deployed with the staging deployment's own manifests, which follow what this feature documents: the grace period, the connection limit and the health endpoints.
- How logs and counts are exported, how long they are kept and what alerts on them are spec 006's. This feature emits them.
- The network policy around Vy's pods, the signing of the image, and who may read the logs are spec 006's. This feature assumes none of them is in place.
- The Microsoft hosts are those of the public cloud. A deployment in another Microsoft cloud sets its own reply hosts; its sign-in, Graph and socket hosts are not covered by this feature.
- An explicit egress proxy is not supported in this feature: Vy ignores the environment's proxy settings for Microsoft's hosts. A proxy that allows by server name and needs no setting in the client works as it is. A setting for an explicit proxy is spec 006's (PLAN.md §10).
- No LLM provider is called in this feature (spec 003).
- Channels and the team scope come with `channel-support`. Until then `VY_ALLOWED_CONVERSATIONS` lists conversations only.
- Sign-in, card actions and other invokes are not handled here. An invoke gets the answer that says so.
- The spike's remedy of replacing a connection after a silence shorter than the transport's limit (research note, finding 13) is spec 006's to try. This feature makes the limit a setting and records the silences.
- The prototype in `spikes/` is a reference and not a base. Vy's host is written under the quality gates, and the prototype is removed from `dev` once this feature's design has taken from it what it needs (PLAN.md §6).
- The sender of FR-070's requests posts as a member of the test chat through Graph, as the spike's request sender did. Which tool does it is the staging deployment's choice, and goes in its deployment record.
- A relay as a third delivery path is not in this feature. The delivery interface leaves room for one.
- The two agents are PLAN.md §1's, decided on 30 December 2026. This feature brings the profile and the check of the investigator's users. Reading case data, Vy giving way to Agent Vy in a conversation, and each agent dropping the other's posts are later specs'.
- Where the walking skeleton runs as the investigator, every tester and the account that sends FR-070's requests are on its list of users.
- This spec was checked against constitution 1.3.0, and again on 30 December 2026 for the two agents' change. It was re-checked against constitution 1.4.0, the case-data amendment, on 31 December 2026, and nothing in it changes: this feature reads no case data, and the amendment's rules for the two agents are FR-072 and FR-073.
