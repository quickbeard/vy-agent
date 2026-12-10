# Vy Agent: Project Plan

_Last updated: 2026-12-10_

Vy is an AI assistant for a Microsoft 365 tenant, built for the security operations centre's incident conversations: Teams group chats and channels where the team handles security cases with a large impact, hands out tasks, and brings people in partway through. It starts in Microsoft Teams group chats, where users @mention it (`@vy`) to get a summary of the conversation. Phase 1b adds channels and the incident features: briefs, task tracking, indicator lists and case lookup in the SOC's case backend (§1). Outlook comes once the Teams features ship. Vy is built on the **Microsoft 365 Agents SDK (Python)** so that one codebase can serve several channels. It is developed with **Spec-Kit** (spec-driven development) and runs on **Kubernetes**.

---

## 1. Scope

| Phase | Channel | Capability | Order |
|---|---|---|---|
| 1a | Microsoft Teams (group chats) | `@vy summarize`: summarize the chat over a time window or the last N messages, delivered privately to the requester (§3); presets for OpenAI, LiteLLM, OpenRouter and Ollama, over Chat Completions or the Responses API; the one named in step 0 is tested end to end, the rest are stub-tested (§4.1) | First release |
| 1b | Microsoft Teams (group chats and channels) | The incident features (below): channels; incident briefs, handovers and post-incident drafts; an indicator list; task tracking; case lookup and linking; questions about the conversation; opt-in proactive updates. Also the missing-history nudge and shared catch-ups (below) | After 1a, group by group (below) |
| 2 | Outlook | Summarize email conversations (shape decided in its own spec, see §8) | After all Teams features |
| — | All channels | Anthropic as an LLM provider, on its native client (§4.1) | A later phase; order relative to 1b to be decided |

Out of scope for Phase 1a: Teams channels and meetings, Q&A over chat history, storing chat data. Channels and questions about the conversation come in Phase 1b (below); meeting chats and storing chat content stay out.

Each Phase 1b feature gets its own Spec-Kit spec (§7).

### Phase 1b: incident features

The stakeholders' requests of 10 Dec 2026, for the SOC's incident conversations: handle security cases with a large impact, hand tasks to the right people and know who is doing what, bring late joiners up to speed, and look up cases, with their triaged alerts, in the SOC's case backend through its API.

**Settled on 10 Dec 2026:**
- **Conversations:** group chats and channels. Every member is an internal user of the tenant; guests and external members are never in them.
- **Case backend access:** the case API admits only callers with an account, and each account can do only what it has been granted (the backend team, Team Backend, 10 Dec 2026). Team Backend grants Vy an account of its own, and Vy calls the API as that account, not with each person's own access. What the account is granted is being settled with Team Backend (§9).
- **Tasks:** the case backend doesn't track tasks, so Vy does, within constitution principle IV (task tracking, below).

**Rules every incident feature follows:**
- **Every message reaches Vy; only commands go further.** The RSC permissions that let Vy read history through Graph (`ChatMessage.Read.Chat`, and `ChannelMessage.Read.Group` in a team) also make Teams deliver every user message in the conversation to Vy, not only the ones that @mention it, and in a team the messages of every channel. There is no narrower permission: the tenant-wide alternatives break principle I. So the handler's first step drops anything that isn't a command, before parsing, deduplication or any log line (§10). In group chats and channels, a command is a message whose mention entities include Vy's own ID; typed or pasted text that merely reads "@vy" is not one. In the one-on-one chat every message is addressed to Vy, so every message there is parsed as a command. Most commands need a conversation that chat doesn't supply, so there Vy accepts only `help`, `share` and `cancel` for a pending preview, and `notes off` and `notes on` for missing-history notes; any other command gets a reply saying where to use it. Whether `case` works there is decided with the case-data amendment (§9); until then it is refused there, because allowing it would remove the visibility a group chat gives each lookup, and the case-tied fallback (case lookup, below) has no meaning in a chat that can't be linked.
- **Private by default.** A reply that carries conversation content or case data goes to the requester only, as a summary does (§3). Adding `for everyone` posts it to the conversation instead; in a group chat it then starts no earlier than the latest visible history among the members (constitution principle I), and says so when that shortens it.
- **Commands, not model-chosen actions.** Code parses each `@vy` command and makes every API call; the model never picks one. An unknown or mistyped command gets a private reply naming the nearest command and its usage: Vy never guesses and runs something. The grammar is a security boundary, so it has one shape: Vy's mention first (the one-on-one chat needs none; whether a quoted message may come before it, and which message then holds a task's text, is decided in the spec), then the command word, then the command's fixed arguments (a case number, a task number, a person's mention), then its options (`for everyone`, a time window), then free text if the command takes any. A command that takes no free text rejects anything left over, with the usage reply. `ask` and `assign` take free text, often pasted; it is never searched for options, and neither command takes `for everyone`. A mention inside free text is text: a task's owner is the mention directly after `assign`. To share an answer from `ask`, the requester reads it privately and posts it.
- **Times come from the messages, not the model.** Messages reach the model numbered (`[1]`, `[2]`, …), since models copy long message IDs unreliably. Where a reply dates an event or cites a message, the model returns the label; code maps it to the message's ID, checks it against the messages Vy fetched, drops any it doesn't know, and takes the time from the message itself. A link built the same way needs the principle II clarification (the amendment, below). Pasted text can carry its own `[3]`. Because a label maps only to a message Vy fetched, a forged label can't disclose anything the requester couldn't already see, but it can make an entry cite, and so take its time from, the wrong message. So each timeline entry shows the sender and time of the message it cites, taken by code, for the reader to check (and links to it once the amendment allows); the evaluation set includes pasted text with forged labels; and the spec may give labels a short random prefix per request (`[k7-3]`), which pasted text can't know.
- **Everything Vy reads is untrusted.** Messages and case fields (alert payloads, command lines, file names, URLs, hostnames) are written by attackers as often as by colleagues. They reach the model as delimited data, and every reply renders them as plain text with links defanged, whether or not a model produced it.
- **People decide who does what.** Vy records who was given a task, taking the owner from the mention in a person's own command; it never suggests or picks one. If the on-call roster gets an API, a read-only `@vy oncall` could come later, under the rules of case lookup.

**Commands:** `help`, `summarize`, `brief`, `report`, `indicators`, `assign`, `done`, `reopen`, `tasks`, `case`, `link`, `ask`, `watch`, `nudge` and `stop`, with `catch up`, `share`, `cancel` and `notes off`/`notes on` for late joiners, plus `for everyone` and time windows. People type them in the middle of an incident, so the manifest's command menu lists the few that matter most in each scope, `@vy help` lists the rest, and a new verb is added only when an existing command can't take an option instead.

| Group | Features | Constitution | Also needs |
|---|---|---|---|
| A | Indicator list; incident brief (also for handovers); post-incident draft; task tracking: in group chats first, then in channels | Within 1.0.0 in group chats; channels need the principle I wording fix in the amendment (below) | Phase 1a (specs 002–005); for channels, the channel spike, that wording fix and `channel-support` |
| B | Case lookup and linking; a linked case's state in briefs | Case data is outside the content rules today: needs the case-data amendment (below), approved by a reviewer other than its author and by the case backend's owner | Those approvers named (§9); the production provider approved for case data (§9); Vy's account and what it is granted (§9) |
| C | Questions about the conversation, with links to the source messages | Principle II: the plan confirms its rules hold for a question-and-answer surface; the citation links need the clarification in the amendment (below) | Phase 1a |
| D | Opt-in proactive updates: case changes, stale tasks, scheduled briefs | Within 1.0.0 once group B's amendment is in; a post to the conversation follows the `for everyone` rule | Groups A and B; for case-change notes, a version or update time in the case API (§9) |
| E | Writing outside the conversation: briefs or tasks to the case backend, updates by email, indicator enrichment by external services | Not planned: each discloses conversation content outside it, which principle I forbids, so each needs its own amendment of a no-deviation rule | That amendment, approved as the constitution's Governance requires |

**Order.** In group chats, which Phase 1a already serves, group A needs no amendment, so it starts right after Phase 1a; channels wait for one wording fix in principle I (the amendment, below), which doesn't hold up the group-chat work. Channels bring a second set of permissions, a Graph API with no time filter, threads and three kinds of channel, so they come as an adapter behind the conversation interface (principle III) rather than ahead of every feature:
1. A channel spike, answering the open items under **Channels** below: half a day for standard channels, then private and shared channels only if §9 says incidents use them.
2. The indicator list: no model, no amendment, and useful from the first day.
3. The incident brief and the post-incident draft, then task tracking, in group chats.
4. Channel support, then the same features in channels.

Group B's prerequisites wait on people (the amendment's approvers, Team Backend and the provider approval), so those conversations start now, alongside group A.

**Channels** (after group A's features work in group chats):
- Vy is installed in a team (manifest scope `team`) with the team RSC permissions `ChannelMessage.Read.Group`, `TeamMember.Read.Group` and `ChannelMember.Read.Group`, and reads channel messages and their replies through Graph (`/teams/{id}/channels/{id}/messages` and `.../replies`). Installed in a team, Vy receives the messages of every channel in it (rules above), so the delivery path, the deduplication writes and, in socket mode, the socket limits are sized for that.
- **Private and shared channels** take `supportsChannelFeatures: tier1` in the manifest, and Vy is added to each such channel on its own.
  - **The requester needs no check:** a message that reaches Vy from such a channel was posted there, so its sender is a member.
  - **The member list is still needed:** for the internal-members check before case data or a `for everyone` post, and to spot an external member of a shared channel, where Vy declines. Microsoft documents `ChannelMember.Read.Group` for listing a channel's members in every kind of channel, but one developer reported the RSC read refused in a private channel, so the spike tests it.
  - **So `channel-support` covers standard channels,** and private and shared channels only where the spike shows that reads of both messages and members work. Without message reads, Vy replies only that it doesn't work in that channel. Without a member list, Vy declines everything in a shared channel, since the requester may be external, and declines `for everyone` and case data in a private one.
  - **A second source for the member list:** the bot's roster call, which needs no Graph permission (`get_conversation_paged_members` in `microsoft-agents-hosting-core` 1.10.0), and whose members carry `tenantId` and `userRole`. It has no history dates, which channels don't need.
  - The direct check, `doesUserHaveAccess`, needs the tenant-wide `ChannelMember.Read.All`, which principle I rules out.
- **Targeted messages work in channels** as in group chats, so private delivery is the same, with the same one-on-one fallback.
- **Windows:** a request covers the thread it was made in, or the channel's posts over a window; the spec decides the default. Listing a channel's messages has no date filter (only `$top` and `$expand`), sorts threads by their last change, and returns replies in pages, so a window means paging back until past its start.
- **To verify in the spike,** in two parts:
  - **Part 1, half a day, standard channels:** whether a channel delta query with a date filter works with RSC; whether app-only channel reads need the protected-API access request (§9); whether a thread reaches Vy as a conversation of its own, which decides whether tasks belong to the channel or to the thread; and whether a quoted reply works inside a channel thread, and what Graph returns for it.
  - **Part 2, only for the kinds of channel §9 says incidents use:** whether RSC reads of messages and of members work in private and in shared channels; whether the roster call returns such a channel's own members, with `tenantId` and `userRole`; and that their members see the whole history, as a member of a standard channel does (where not, the clamp applies as in chats). A shared channel with an external member needs a second tenant with B2B direct connect enabled on both sides, so it is timeboxed on its own.

**Incident brief** (`@vy brief`, group A): a summary in a fixed format: impact, current status, timeline, decisions, open tasks and the next update time. The same output serves late joiners and shift changes, so there is no separate handover command. It runs on spec 004's pipeline with its own prompt. The timeline's times come from the messages (rules above), never from the model: in an incident record, a wrong time is the most damaging error. The open tasks come from task tracking and are rendered by code, not by the model. The next update time appears only when the conversation states one; the model never sets one. The evaluation set gains synthetic incident transcripts, with injection cases hidden in pasted alerts and log lines, and checks the time of every timeline entry. With group B, code appends a linked case's state after the model has run, as it does the open tasks; the case passes through the model only if the provider's approval covers case data, and the brief says which happened.

**Post-incident report draft** (`@vy report`, group A): timeline, decisions and outstanding actions over the incident's whole window, with times taken from the messages. A report has to outlive a targeted message, which Teams deletes after 24 hours, and can be longer than one Teams message, so it goes to the requester's one-on-one chat with Vy by default, split across messages where needed. The requester, normally the incident lead, edits it and posts it; Vy never posts it itself.

**Indicator list** (`@vy indicators`, group A): candidate indicators (IP addresses, domains, URLs, file hashes and email addresses) in the window, found by code, with no model and no LLM provider.
- **Both forms are read.** Analysts paste indicators already defanged (`hxxp://`, `1.2.3[.]4`), so the extractor reads live and defanged forms and normalizes them before deduplicating.
- **False positives are expected.** File names look like domains (`report.md`, `config.py`) and version numbers like IP addresses, so domains are checked against the list of real top-level domains, and the output is labelled as candidates.
- Each is shown defanged, with a link to the first message that mentions it, built by code from that message's ID with no model involved. Hostnames follow a pattern set in configuration, since internal names have no fixed form. A long list is capped, with a count of the rest, within Teams' message size. Vy never looks an indicator up in an external service (group E).

**Task tracking** (group A): `@vy assign @Minh isolate host X`, `@vy done 3`, `@vy reopen 3`, `@vy tasks`, `@vy tasks @Minh`.
- **The conversation is the record.** A task's text stays in the message that assigned it. Redis keeps an index per conversation with no text in it: each task's number, the assigning message's ID, the assignee's and assigner's opaque IDs, its status and its times. That is metadata under principle IV, so no amendment is needed. Each entry expires a configurable time after its last change (30 days by default).
- **Vy's confirmation records the number.** Vy answers each assign command with a quoted reply to it in the conversation, "Task 3: Minh": the number and the owner's name only, which repeats nothing the command didn't already show. Being a quoted reply, the confirmation carries the assigning message's ID (`add_quoted_reply` in `microsoft-agents-hosting-msteams` 1.10.0). The order is: take the number, reserve the entry, post the confirmation, then fill the entry, so if the post fails, the assignment fails visibly.
- **What Graph returns is verified in the spec:** a quoted reply appears as a `messageReference` attachment holding the quoted `messageId`, and a `messagePreview` snippet of the assigning message, whose behaviour after an edit or a delete the spec checks too. That attachment has been reported missing from Graph before, and a channel thread reply points at the root post, so if Graph doesn't return the reference reliably, "Task 3" in the confirmation becomes a link to the assigning message, built by code from its ID, and a rebuild reads the ID from that link.
- **Numbers are not reused while a task is live.** With several pods, two assign commands at the same moment could both take "3", so each number comes from an atomic counter per conversation in Redis, whose expiry is renewed on every write to that conversation's index, so it outlives every entry. Before posting, Vy reserves the entry's key (`SET NX`); if the key exists, as it can after a Redis failover, it takes the next number. A post that fails leaves a gap, and its reservation is deleted, with a short expiry of its own in case the pod dies first, so it never shows in `@vy tasks`.
- **Vy answers every change.** `done` and `reopen` get a short reply in the conversation, as `assign` does: the number, the owner's name and the same reference to the assigning message ("Task 7 reopened: Minh"), and nothing else. So every live task has a post by Vy within the index lifetime.
- **Rebuilding:** a missing counter means "rebuild first", not "start at 1", because Vy can't tell a new conversation from lost state. Under a per-conversation lock, Vy reads back its own posts, identified by its app ID, which a user can't forge, over the index lifetime (30 days by default). It rebuilds each task from the latest of them and sets the counter to the highest number found. People's commands are not replayed: a command Vy never answered was never applied. With no post in that time, numbering starts at 1. An entry that expires in the normal way is not rebuilt.
- A deleted assigning message leaves a gap ("Task 3: message deleted"). What Graph returns for a deleted message, in a chat and in a channel, is checked in the spec.
- **Listing** shows each task's number, owner, status and age, and its text read from the assigning message at that moment. Since that text can change after the assignment, an edited message is marked as edited, with its time (`lastEditedDateTime`). In a group chat, a task assigned before the requester's visible history starts is listed without its text ("assigned before you joined").
- **Who:** the owner is the user ID of the mention directly after `assign`, not its display text. Any member may close or reopen a task, and the index records who did.
- **"What is Minh working on?"** is `@vy tasks @Minh`, for this conversation only: other conversations' tasks would disclose their content (principle I). A free-text form of the question belongs to group C.

**Case lookup and linking** (group B): `@vy case 4821`, `@vy link case 4821`, `@vy link case 4821 off`. The off form names the case, so it stays unambiguous however many cases a conversation may link, which the spec decides.
- Code parses the command, calls the case API with Vy's own account, and renders a fixed set of fields: status, severity, owner, affected assets, and the triaged alerts (a count and the most severe few). No model is involved, and nothing is stored but the link.
- **What the account is granted:** reading cases and their alerts, and nothing else: no writes (group E), limited to the cases the SOC handles. If the backend hides some cases from some SOC staff (an investigation involving a colleague, for example), those cases stay out of Vy's grant, because Vy can't apply that restriction. Team Backend sets the grant (§9).
- **Who can see a case:** the API checks Vy's account, not the person asking, so anyone who can use Vy can read every case the account can. The controls on that:
  - the account's grant above;
  - the production app is available only to SOC personnel (M365 admin, §9);
  - Vy shows case data only in conversations whose members are all internal users of the tenant, checked on every request;
  - case numbers are easy to guess, so a requester may look up only a set number of distinct cases an hour, and reaching the limit is a telemetry event;
  - every lookup is recorded as telemetry with opaque IDs (who, which case, which conversation).
- **Whether the app's availability limits use, not only installation, is tested** (§9): in a test chat, a member who isn't allowed the app sends `@vy`. If Vy answers, access is tied to the case instead: `@vy link case 4821` succeeds only for a person the backend lists on the case (owner or assignee, matched by Entra ID) or a configured SOC lead, and `@vy case 4821` answers only in a conversation linked to that case.
- **Where:** privately by default, like every incident feature; `@vy case 4821 for everyone` posts it to the conversation. A posted case stays in the conversation's history after the check that allowed it, readable by anyone added later with history; the amendment names this, and §11 records it.
- **A link** is a Redis record from the conversation's ID to the case's ID: metadata that expires 30 days after its last use.
- The API's host joins the allowlist, the account's credential comes from the secret store, and every call has a timeout.

**Questions about the conversation** (`@vy ask when was the firewall rule changed?`, group C): Vy fetches the window, clamped as a summary is, and passes it to the model as delimited, numbered data. The model answers with the labels of the messages it relied on, and code turns them into links (rules above); when the window doesn't hold the answer, the right reply is that it wasn't found. Nothing is indexed or embedded, because an index of content is stored content (principle IV). The reply is private by default. The feature has its own evaluation cases: answers that must cite the right message, questions whose answer isn't in the window, and injected text that tries to steer the answer.

**Proactive updates** (group D, opt-in per conversation, off by default): `@vy watch case 4821`, `@vy nudge after 4h`, `@vy brief every 2h`, `@vy stop`.
- **Case changes:** Vy polls each watched case through the API, which works in every delivery mode. When it changes, Vy posts "Case 4821 changed" with the case's current state, fetched then. Naming what changed would need the old values, which the content rules forbid keeping, unless the API supplies the change itself, through a change log or an "events since" call (§9). Vy keeps only the case's last-seen version or update time, never a hash of its fields: a hash of a status is the status in all but name. If the API has neither a version nor an update time, case-change notes aren't built. A webhook would need an inbound endpoint that authenticates the backend (principle I), so it is considered only with HTTPS delivery.
- **Every post re-checks the members.** A case-change note is case data posted to the conversation, so the internal-members check runs at each post, not only when the watch was set. A failed check, or Vy's removal from the conversation, ends the watch.
- **Stale tasks:** a private note to the owner when a task has had no `@vy` update for the set time.
- **Scheduled briefs:** posted to the conversation under the `for everyone` rule. Each is an unattended LLM run, so their number is capped, and none runs when the conversation has had no new messages since the last.
- **Every schedule ends.** A case watch, a stale-task nudge and a scheduled brief each last at most 7 days (a watch ends sooner if its case closes), then stop and say so; the same command starts it again. What Vy keeps for one (the conversation reference, with its `serviceUrl` re-validated before use (§3), the schedule and a case's last-seen version or update time) is metadata that expires with it. One pod runs each tick, under a Redis lock. `@vy stop` ends every schedule in the conversation, and the off switch stops them all.

**The case-data amendment** (constitution 1.2.0). It touches no-deviation rules and concerns case data, so, as the constitution's Governance requires, a reviewer other than its author and the case backend's owner (§9) approve it on its pull request before group B or C, or channel support, is specified:
- Case data, meaning anything read from the case backend, joins chat and email content under the content rules: never persisted, cached or logged (principles IV and VI), and untrusted input rendered as plain text with links defanged whether or not a model touched it (principle II).
- Principle I gains a disclosure rule for it: case data may be shown only in a conversation where Vy is installed and every member is an internal user of the tenant, and sent only to an LLM provider whose approval covers case data. A case posted to a conversation stays in its history after that check, and the rule says so.
- Principle I: Vy's own posts MUST NOT be sent to an LLM provider. Today that is a preprocessing step (§3); as a rule, a case Vy posted can't reach a provider through the next summary. It also keeps Vy's summaries and briefs out of later ones, so there is no summary of a summary; the known limit is that `@vy ask` can't answer what Vy itself said.
- Principle I's least permission: the API grants access per account, so Vy uses an account of its own, granted reading only and only the cases the SOC handles; that is the least the feature needs. The amendment says so and names the residual risk (§11).
- Principle II: a link that code builds from a message the model cited by its label, after mapping the label to the message's ID and checking it against the messages Vy fetched, is not model output turned into a live link.
- Technology Constraints: the case API over `httpx`.
- Principle I's scope names chats only: RSC "scoped to the chats Vy is installed in", and dev and staging bots "only in designated test chats". Channels use RSC scoped to a team (§1, **Channels**), and dev bots need test teams, so both become chats and teams. The rule's intent is unchanged, but it is principle I, so it goes through the same approval as the rest.
- Principle VII: the off switch makes Vy "decline every request", but watches, stale-task nudges and scheduled briefs post without anyone asking (group D). The switch also stops every schedule, as the plan already says. This is not a content rule, so it needs only an ordinary review; it rides in the same amendment so open specs and plans are re-checked once.
- Principle II, optional: "the summary evaluation set" must include prompt-injection cases. Briefs, reports and questions have prompts of their own, and the plan already gives each injection cases; the rule can say every prompt's evaluation set.

No rule can stop analysts pasting alerts, log lines and case details into an incident conversation, and in a SOC they do so all the time: chat content is case data in practice. So the production provider is approved for incident conversations including pasted alerts and case details, in those words (§4.1, §9), not for chat content alone.

### Phase 1b: late joiners

Both answer the same gap: a member added to a chat without its history gets summaries only from the moment they joined (§10), because Teams hides the earlier messages from them on purpose. The person who added them chose that, so Vy never overrides it on the newcomer's own request.

| Feature | What it does | Constitution |
|---|---|---|
| **Missing-history nudge** (small) | When someone is added without history, Vy sends the person who added them a private note, at the moment the fix is cheapest | Within principle I: a private note to a current member, with no chat content |
| **Shared catch-up** | A member who can see the history shares a summary with a newcomer on purpose, after previewing it | Relaxes principle I, so it needs a constitution amendment first |

**Missing-history nudge:**
- **The note:** "Linh was added without chat history, so Vy can only summarize from now for them. If they need the background, remove them from the chat, then add them again and choose to include chat history." For partial history it names the date ("from 3 Dec"). It names the new members and nothing from the conversation.
- **Trigger and data:** the members-added update the bot receives, or the "members added" system event in the chat's messages in Graph, tells Vy who added whom. The history date comes from the member list (`conversationMember`), which holds each member's *effective* visible history; Microsoft notes it can differ from the event's value. Where Vy can't tell who added them, it sends nothing.
- **Only when the adder could have shared more:** a newcomer's effective history is limited by the adder's own. If the newcomer already sees everything the adder can, Vy sends nothing, since re-adding them wouldn't help.
- **Delivery:** private, like summaries: a targeted message to the person who added them, or their one-on-one chat with Vy. If neither is available, Vy sends nothing rather than posting in the chat.
- **Limits:** one note per add action, listing everyone added in it; none when the newcomers got full history, when Vy itself is added, or in meeting chats. A person can turn the notes off for themselves (`notes off` in their one-on-one chat with Vy, `notes on` to undo it); the opt-out lapses after 90 days and is renewed each time it suppresses a note, because every shared-state record must expire (constitution principle IV). Telemetry records counts with opaque IDs only (constitution principle VI).

**Shared catch-up:** `@vy catch up @Linh since Monday`
1. The sharer must be a member who can see the window; the summary is clamped to the sharer's visible history, not the newcomer's.
2. Vy shows the summary privately to the sharer first, ending with a text confirmation that names the way to answer: "Send `@vy share` to send this to Linh, or `@vy cancel`. It is cancelled automatically in 5 minutes." No answer means no share.
   - **Why a command:** Vy receives every message in the chat (§1), but a bare `share` could be typed in passing by anyone, while `@vy share` is explicit; replies to a targeted message aren't supported either. `@vy share` is public but carries no content. With the manifest's `supportsTargetedMessages` opt-in, the sharer can send it as a private targeted message instead. When the preview went to the sharer's one-on-one chat with Vy, a plain `share` there works, and the prompt says so.
   - **Why not buttons:** constitution principle II forbids turning model output into cards, Microsoft warns that card interactions in a targeted message can create public activity, and a button click is an invoke activity that relay mode can't answer from a queue.
   - **Matching:** a sharer has at most one pending share per chat. A second `@vy catch up` in the same chat replaces the first, and Vy says so, so `@vy share` is never ambiguous.
3. **The previewed text is the text delivered.** It is held in memory on the instance that produced it, never in shared state, for at most the 5 minutes. A confirmation that reaches another instance is passed to the owner through shared state by ID only. If that instance is lost, the sharer gets a visible error and asks again. The share counts as one request from preview to confirmation, which is how it fits "held in memory only while a request is handled" (constitution principle IV); the amendment says so in a sentence.
4. At confirmation, Vy checks that the newcomer is still a member. Only then does the newcomer receive it, privately, labelled with who shared it and the window it covers ("shared by Minh, covers 9–12 Dec"). If it can't be delivered privately, Vy tells the sharer and sends nothing; it never posts a catch-up in the chat.
5. Internal members only by default; guests and external members, and meeting chats, only if the amendment allows them. Each share is recorded as telemetry with opaque IDs (who shared, with whom, which window, when), with the retention the amendment sets, not as shared state, which must expire.

A simpler variant, if the label and the record aren't needed: Vy gives the sharer the summary privately, as it already does, and the sharer copies it to the newcomer themselves (a targeted message can't be forwarded). No state, no constitution amendment, nothing to build beyond a format.

The constitution changes this needs: principle I would allow a summary to cover content a recipient can't see only when a member who can see it shares it explicitly, after a preview, and the share is recorded. That is a no-deviation rule, so the change is made as an amendment, approved on its pull request by a reviewer other than its author (§9), before the feature is specified.

## 2. Decisions so far

| Topic | Decision | Why |
|---|---|---|
| Agent framework | Microsoft 365 Agents SDK for Python | Vy must serve more than Teams (Outlook next), so the Teams-only Teams SDK is ruled out; socket mode therefore needs a custom host (§6). Reopened if step 0 finds Outlook isn't reachable through the Agents SDK for our use case (§9) |
| Language | Python 3.12, managed with `uv` | GA Agents SDK support; mature SDKs for every planned LLM provider |
| Web framework | FastAPI (served by `uvicorn`) with the Agents SDK's `microsoft-agents-hosting-fastapi` | Official Agents SDK host (released together with the aiohttp host, same shared request pipeline and JWT middleware); Pydantic-native; room for health and admin endpoints |
| LLM | Phase 1a: one OpenAI-compatible client (the `openai` SDK) for OpenAI, LiteLLM, OpenRouter and Ollama, with a per-profile choice of Chat Completions or the Responses API (always stateless). Anthropic, on its native SDK, in a later phase | All four speak the OpenAI APIs, and the `openai` SDK supports both natively, so no framework layer is needed for one stateless call; the summarizer stays independent of any one provider (§4.1) |
| Chat history | Fetched on demand from Microsoft Graph (`GET /chats/{id}/messages`) with the RSC permission `ChatMessage.Read.Chat` | No chat data stored; includes messages from before Vy joined |
| Hosting | Kubernetes | The cluster has outbound internet access; inbound access depends on the delivery option (§5) |
| Shared state | Redis, metadata only: activity IDs for deduplication, rate-limit counters, per-requester locks, in-flight summary records, all with TTLs | Vy runs 2–4 pods, so guard rails, deduplication and recovery from a dead pod must be shared; no chat content is stored |
| Summary delivery | **Private to the requester:** a targeted message in the group chat that only the requester sees, with the requester's one-on-one chat with Vy as the fallback (§3) | The window is clamped to the requester's own visible history, so nobody gets a shortened summary or a refusal because of another member. The Agents SDK sends targeted messages (`send_targeted_activity` in `microsoft-agents-hosting-msteams` 1.10.0), with the one-on-one chat as the fallback |
| Message delivery | Settled in step 0 (§9) by the infrastructure and security teams. If a filtered inbound endpoint is allowed: **HTTPS endpoint**, as Microsoft recommends for production. If not: a relay in Azure (Option B) by default, or Teams socket mode if the spike adopts it (§5, §6); `VY_DELIVERY=http|relay|socket` | HTTPS delivery is GA and serves every channel; socket mode is a Teams-only public preview that needs no inbound access |
| Development process | Spec-Kit, one spec per feature (§7) | Specs, plans and tasks are reviewed before code |
| Phase 1b scope | The SOC's incident features, in groups A to E (§1) | The stakeholders' requests of 10 Dec 2026 |
| Conversations (Phase 1b) | Group chats and channels; internal members only | Incidents run in both; guests and external members are never in them |
| Case backend access | Vy's own account, granted by Team Backend: reading only, the cases the SOC handles | The API admits only callers with an account, each limited to what it is granted (Team Backend, 10 Dec 2026); the grant is settled in §9 |
| Task tracking | The conversation is the record; Redis holds an index of IDs and statuses that expires | The case backend doesn't track tasks, and principle IV forbids storing their text (§1) |

## 3. Architecture

```
                     Microsoft cloud                                    Kubernetes cluster
┌──────────────────────────────────────────────┐            ┌────────────────────────────────────┐
│ Teams ─┬─► Azure Bot Service                 │            │ Vy (FastAPI + Agents SDK, 2+ pods) │
│        │   (HTTPS mode; all channels) ───────┼── HTTPS ──►│  ├─ HTTP: POST /api/messages       │
│        │                                     │   inbound  │  │                                 │
│        └─► Teams ACS                         │            │  ├─ socket: one WebSocket per      │
│            (socket mode, if adopted) ◄───────┼─── WSS ────┤  │   region (amer, emea, apac)     │
│             activities flow back down ───────┼───────────►│  │                                 │
│                                              │            │  ├─ summarize pipeline             │
│ Bot Connector (replies, serviceUrl) ◄────────┼── HTTPS ───┤  ├─ LLMProvider interface          │
│ Microsoft Graph (chat history)      ◄────────┼── HTTPS ───┤  └─ Redis: metadata only           │
└──────────────────────────────────────────────┘            └─────────────────┬──────────────────┘
                                                                              │ HTTPS outbound
                                                                              ▼
                                                                        LLM provider
```

Option B, if adopted, adds a third path that the diagram above doesn't show:

```
Azure Bot Service ── HTTPS ──► relay in your Azure subscription ◄── outbound (pull or relay link) ── Vy pods
                               (queue, or request/response relay)
```

Vy runs in one delivery mode at a time, chosen with `VY_DELIVERY=http|relay|socket`; the handlers are the same in all of them. HTTPS mode is the default. The other two exist only if step 0 rules out an inbound endpoint: relay mode (Option B) by default, socket mode only if the spike (§6) adopts it.

- **HTTPS mode** (Microsoft's recommendation for production): Azure Bot Service sends each message as an HTTPS POST to `/api/messages`. It needs a public, inbound endpoint (§5, option A) and serves every channel, including Outlook later.
- **Socket mode** (if adopted; public preview, Teams only): each Vy pod opens one outbound WebSocket per region (amer, emea, apac) to Teams' Agent Communication Service (ACS), and Teams messages come back down those sockets. No inbound access is needed.
- **Relay mode** (Option B, if adopted; all channels): Azure Bot Service posts to a receiver in your Azure subscription, and Vy fetches each message over an outbound connection (§5). No inbound access to your network is needed.

In every mode, replies, Graph calls and LLM calls are outbound HTTPS.

Flow of one request:

1. A user posts `@vy summarize the last 2 days` in a group chat.
2. The activity reaches Vy: as an HTTPS POST from Azure Bot Service (HTTPS mode), or as an envelope on a socket Vy opened to ACS (socket mode).
3. Vy acknowledges at once (an HTTP response, or a reply frame on the socket) and posts a short "Working on it…" message that only the requester sees (private delivery, below). Microsoft's documentation says streaming works in one-on-one chats only; recheck this when spec 004 starts.
4. In a background task, Vy fetches chat messages from Graph (paged, filtered by time) and cleans them up: HTML to text, system messages and Vy's own messages dropped, mentions resolved, attachments shown as placeholders. The window never starts before the requester's own `visibleHistoryStartDateTime`, because the requester is the summary's only recipient (§10).
5. Vy builds a transcript and summarizes it through the configured LLM provider, passing the transcript as delimited data, never as instructions (§10). If the transcript is too long, Vy summarizes it in chunks, then combines the chunk summaries.
6. Vy replaces the "Working on it…" message with the summary (or an error), privately, over outbound HTTPS to the activity's `serviceUrl` in every mode: key points, decisions, action items with owners, open questions, rendered as plain text with links defanged and labelled as AI-generated.

**Private delivery.** Every summary goes to the person who asked, never to the whole chat:
- **Targeted message (default):** Vy replies inside the group chat with a message only the requester sees ("Only you can see this message"), which Teams deletes from clients after 24 hours. Any agent may send one; no opt-in is needed (the manifest's `supportsTargetedMessages` opt-in is only for *receiving* them). The bot can edit or delete a targeted message but can't change who sees it. The Agents SDK sends one with `TeamsTurnContext.send_targeted_activity` (`microsoft-agents-hosting-msteams` 1.10.0, the version `uv.lock` pins), and its connector adds `isTargetedActivity=true` to the request itself.
- **Privacy hangs on one entity.** The connector marks a send as targeted only when the activity's channel is Teams and its `entities` include the `activityTreatment` entity with treatment `targeted`; otherwise the same call is an ordinary public message. So Vy always sends through `send_targeted_activity`, appends to `entities` and never replaces them (the AI-generated label is an entity too), and a test asserts `isTargetedActivity=true` on the wire for every placeholder, summary and nudge.
- **What spec 004 verifies in Teams:**
  - Editing a targeted message. The SDK's `update_activity` is a plain `PUT` with no targeted parameter; if Teams rejects it, the summary is sent as a second targeted message and the placeholder is deleted.
  - Sending one outside the original turn: from the background task, and from the sweep on another instance. Microsoft shows the proactive case only in C#.
  - That a second member of the test chat can't see it, in the Teams client and when listing the chat's messages through Graph with their own account.
  - That the requester sees it on the mobile client.
  - That the feedback buttons and the AI-generated label show on it.
- **One-on-one fallback:** where a targeted message can't be sent (a send fails, or a check above fails), Vy sends the summary to the requester's personal chat with Vy, as Microsoft's documentation also suggests. Vy is pre-installed in the personal scope for the pilot group through the Teams admin's app setup policy (spec 002), because Vy doesn't install itself for users, which would need another permission (constitution principle I). If neither works, Vy tells the requester in a short notice with no content and sends nothing; it never posts the summary in the chat (constitution principle I).
- A summary shared with the whole chat, clamped to what every member can see, comes in Phase 1b as an explicit command (`@vy summarize for everyone`), under the `for everyone` rule (§1).

Acknowledging first and replying later is required: Bot Service waits about 15 s for an answer, and in socket mode the reply frame must arrive within the envelope's `deadlineMs` (25 s today).

Because the summary is built in the background, a pod that stops must not lose it silently:
- Every summary has a hard timeout, after which the "Working on it…" message is replaced with an error.
- On `SIGTERM`, a pod stops taking new messages and finishes in-flight summaries within the termination grace period.
- A pod can also die without `SIGTERM` (an OOM kill, a lost node), taking its timeout with it. So each in-flight summary is recorded in Redis, and any pod can finish it with an error:
  - **What is stored:** only what the sweep needs: the `serviceUrl`, the conversation ID, the placeholder message's ID and a deadline. No user names, no full conversation reference.
  - **Lifetime:** records are indexed by deadline in a sorted set, so the sweeper reads due entries without scanning keys. Each record lives well past its deadline (for example an hour), so it can't expire before a pod sweeps it.
  - **One writer:** the sweep deadline is the in-pod timeout plus a margin, so the owning pod gets the first attempt. Before touching the placeholder, the owner and the sweeper each claim the record atomically (removing it from the sorted set); only the one that claims it writes. A summary that finishes at the deadline can't be overwritten by an error, or the reverse.
  - **Trust:** a record read back from Redis decides where Vy sends its bot token, so its `serviceUrl` is re-validated against the allowlist before use (§10).
  - The per-requester lock, which holds each requester to one summary at a time (spec 005), expires after the in-pod timeout, so a dead pod can't block a requester for longer than one summary. Summaries are private and clamped to each requester's own history, so two members can summarize the same chat at once; Graph load per chat is held by its rate limit (§11).
- As a last resort, the placeholder states its own time limit ("if this hasn't updated in 2 minutes, ask again").

## 4. Tech stack

| Layer | Choice |
|---|---|
| Web and agent runtime | `fastapi`, `uvicorn`, `microsoft-agents-hosting-core`, `microsoft-agents-hosting-fastapi`, `microsoft-agents-hosting-msteams`, `microsoft-agents-authentication-msal`, `microsoft-agents-activity` |
| Relay mode (Option B, if adopted) | Either a queue (an Azure Functions or App Service receiver, Azure Service Bus, the `azure-servicebus` client over AMQP on port 443, and a Vy-owned queue adapter), or a request/response relay that replays each request to Vy's own `/api/messages` (for example Azure Relay Hybrid Connections); the paper design picks one (§5) |
| Socket mode (if adopted) | Transport ported from Microsoft's MIT-licensed `microsoft/teams.py` (`socket_mode/`, which depends on `websockets`, `httpx2` and `pydantic`), plus a Vy-owned adapter (§6) |
| Graph | `httpx` with MSAL client-credentials tokens (app-only, RSC) |
| LLM | The `openai` SDK (`AsyncOpenAI`) for every OpenAI-compatible provider, behind Vy's `LLMProvider` interface (§4.1); the `anthropic` SDK later; `tiktoken` for token budgeting, with a safety margin for non-OpenAI models, and its encoding files baked into the image (`TIKTOKEN_CACHE_DIR`), because it otherwise downloads them on first use |
| Config and secrets | `pydantic-settings`; secrets from Kubernetes Secrets or the cluster's secret manager |
| Case backend (Phase 1b) | `httpx` with Vy's own account on the case API, granted by Team Backend; the API's host on the allowlist (§1) |
| Shared state | Redis (metadata only, with TTLs): deduplication, rate limits, per-requester locks, in-flight summary records |
| Observability | `structlog` and OpenTelemetry; metadata only, never message content |
| Tests and code quality | `pytest`, `pytest-asyncio`, `respx`; `ruff` (lint and format), `pyright` (types) |
| Packaging and deployment | Docker image, Kubernetes manifests (Deployment with a termination grace period longer than the summary timeout, Service, NetworkPolicy, PodDisruptionBudget), Redis |
| Identity | Single-tenant Entra app registration and bot registration; separate registrations for dev, staging and production |
| Dev tooling | Spec-Kit (`specify` CLI) with Claude Code; Microsoft 365 Agents Toolkit for app packaging; Microsoft 365 Agents Playground or dev tunnels for local work (§6); Teams CLI (`@microsoft/teams.cli` 3.1.0 or later) to create socket-mode bots and switch a bot's delivery mode |

### 4.1 LLM providers

The summarizer talks to one small interface, `LLMProvider` (for example `complete(messages, *, max_tokens) -> text` plus a token-count helper), never to a vendor client directly. Behind it sits the vendor's own SDK, with no framework layer: for one stateless call, a framework adds a dependency without adding capability. LangChain or another framework can come later if a feature needs tools or agents.

**Phase 1a: one client for the OpenAI-compatible providers.** OpenAI, LiteLLM, OpenRouter and Ollama share **one client**: the `openai` SDK's `AsyncOpenAI(base_url=..., api_key=...)`, wrapped in one `OpenAICompatibleProvider`. Each provider is a **preset** of defaults on that client, not a separate adapter. `VY_LLM_API` picks the call: `client.chat.completions.create(...)` or `client.responses.create(...)`. The provider turns either response into plain text, so the summarizer never knows which one ran.

Configuration:

```
VY_LLM_PROVIDER = openai | litellm | openrouter | ollama      # anthropic in a later phase
VY_LLM_MODEL    = <model id as that provider names it>
VY_LLM_BASE_URL = <optional; the preset's default otherwise>
VY_LLM_API_KEY  = <optional for ollama>
VY_LLM_API      = chat | responses                            # the preset's default otherwise
```

| Provider | Default base URL | Key | Default API | Chat Completions token-limit field | Responses API notes |
|---|---|---|---|---|---|
| `openai` | `https://api.openai.com/v1` | Required | `responses` | `max_completion_tokens` | Full support |
| `litellm` | The proxy's URL (required) | The proxy's key | `chat` | `max_tokens` (to verify in spec 003) | Supported. For non-OpenAI models behind the proxy, LiteLLM converts it to Chat Completions by default (native pass-through is opt-in), so behaviour depends on the model behind it |
| `openrouter` | `https://openrouter.ai/api/v1` | Required | `chat` | `max_tokens` (to verify in spec 003) | Beta and stateless: `store: true` or `previous_response_id` is rejected with 400 |
| `ollama` | `http://<host>:11434/v1` | None (the client needs a placeholder such as `"ollama"`) | `chat` | `max_tokens` (to verify in spec 003) | Since Ollama v0.13.3; stateless only |

Chat Completions is the default everywhere except OpenAI itself, because it is the one API all four fully support. The Responses API is one setting away wherever it is needed.

Rules:
1. **Responses API calls are stateless:** every call sends the full message history, with `store=False` and no `previous_response_id`. OpenRouter and Ollama accept only this form, and it avoids a known failure where a server answers a first message and refuses later ones. For OpenAI reasoning models in multi-turn use, request `reasoning.encrypted_content` to carry reasoning without server-side storage (summaries are a single call, so this matters only for later features).
2. **Minimal parameters:** model, output-token limit, timeout, retries. The name of the token-limit field is a preset setting, because support varies by server: `max_output_tokens` for the Responses API, and the preset's own field for Chat Completions (table above). A server that ignored the field would silently drop the output cap. No `temperature`, which some reasoning models reject.
3. **Per-model limits:** context window and output-token limit are configured per model (chunk sizes depend on them); Ollama's default context size (`num_ctx`) is often far below the model's maximum.
4. **Key safety:** a key is only ever sent to the base URL its profile names, or to the preset's own address when none is named, never to an address picked up from other environment variables.
5. **Provider check, never a gate:** at startup, and whenever the provider settings change, Vy sends a tiny **two-turn** request with the chosen API. A failure doesn't stop the pod or fail readiness, since an LLM outage during a deploy would otherwise crash-loop the pods and, in socket mode, drop Teams messages. It is reported as a degraded health status, a metric and a log line (suggesting `VY_LLM_API=chat` when only the first turn worked), and requests get a clear "the model is unavailable" reply.
6. **Tests, in two tiers:** every preset is tested under both APIs against a local stub serving `/v1/chat/completions` and `/v1/responses`. The stub is strict, so it tests the request Vy sends rather than accepting anything: it rejects unknown fields, rejects `store: true` and `previous_response_id` for the OpenRouter and Ollama profiles, and checks each preset's token-limit field. Only the production provider named in step 0 is also tested end to end; the other presets are documented as stub-tested.

**Later phase: Anthropic.** A second `LLMProvider` on the official `anthropic` SDK, not an OpenAI-compatible shim, so Claude-specific features (adaptive thinking, effort, refusal handling, and prompt caching where the provider's approval covers it, per constitution principle IV) stay available.

**Approved providers:** the constitution (principle I) requires every provider that receives real chat content to be approved first and listed here, per model, with its retention terms. A change of production model or provider also records its prompt-injection evaluation here (principle II). None is approved yet; the step 0 checklist names the production provider. "Approved for" says what is really sent: in the SOC's conversations, analysts paste alerts, log lines and case details, so an approval for incident conversations names them (§1).

| Provider | Models | Approved for | Retention terms | Approver | Date | Injection evaluation |
|---|---|---|---|---|---|---|
| (none yet) | | | | | | |

**Data policy:** sending chat content to a cloud provider is a decision per provider (§10). Ollama, or a LiteLLM proxy in front of self-hosted models, keeps it inside your own network.

## 5. Message delivery options

Microsoft delivers every message to the bot; the bot can't poll for messages. Vy therefore needs a delivery path. All of these options use the same application code. Only the delivery layer changes.

| Option | Inbound exposure on your network | Channels covered | Status |
|---|---|---|---|
| A. HTTPS endpoint: public DNS and TLS at the network edge (DMZ, WAF or ingress), an IP filter for `AzureBotService` ranges, then Vy | Yes, filtered to Microsoft IPs and authenticated by JWT | All (Teams, Outlook, others) | GA; **Microsoft's recommendation for production** |
| B. Relay in Azure: a receiver in your Azure subscription that holds requests in a queue Vy pulls from, or replays them to Vy over a link Vy opens (a request/response relay) | None | All | GA building blocks; a small Azure footprint; the default when inbound traffic is forbidden |
| C. Teams socket mode: Vy opens outbound WebSockets (one per region) to Teams' Agent Communication Service | None | **Teams only** | Public preview, recommended by Microsoft for development and testing; custom host built from the Teams SDK source (§6), because Microsoft's socket-mode client exists only in the Teams SDK |

**Recommendation:** use **Option A in production wherever the network policy allows a filtered inbound endpoint**. It is GA, it is what Microsoft recommends for production, and it serves every channel. If the policy forbids inbound traffic, the spike (§6) decides between Option C for Teams and Option B. The infrastructure and security teams answer the inbound question in step 0 (§9), before the spike starts.

Option B, if chosen, needs these settled in its paper design (§6) and its spec (§7):
- **Queue or request/response relay.** A relay that replays each HTTP request to Vy's stock `/api/messages` keeps the SDK host and its JWT middleware unchanged and answers invoke activities directly, so it may be the simpler Option B. Whether Microsoft supports it for Teams traffic is part of the evaluation.
- **A queue needs its own host.** Activities pulled from a queue don't come through the SDK's HTTP pipeline, so Vy feeds them to the Agents SDK itself, like the socket adapter in §6.
- **Invoke activities.** A queue can't return an immediate answer, so card actions and sign-in or token exchange must be answered by the receiver itself. @mentions aren't affected, since they are acknowledged and answered proactively. Phase 1a is affected through the pilot's feedback buttons, which reach the bot as invoke activities that need an immediate empty answer (§9): the paper design must say whether the receiver answers them itself and queues the payload, whether Option B uses the request/response relay, or whether the pilot collects ratings another way.
- **Token checks end to end.** The receiver forwards the `Authorization` header and the body unchanged, and Vy validates the Bot Service token itself; the receiver alone isn't trusted. A token can expire while its message waits in a queue, so Vy checks signature, issuer and audience as usual, and accepts an expired token only if it was still valid at the time the broker enqueued the message (a timestamp the broker sets, not the sender) and the message is younger than the queue's maximum age (a few minutes). Other messages are dropped and counted in a metric. This is custom token-validation code in a security-sensitive place, so the `relay-delivery` spec flags it for security review. A request/response relay needs no such rule, which counts in its favour.

What socket mode means in production, from Microsoft's documentation:
- Messages aren't queued or retried. If no socket is connected in a region, messages from that region are lost, so keep at least two pods connected at all times.
- At most 4 open sockets per bot per region, so at most 4 connected pods, **including surge during rollouts** (replicas plus `maxSurge` must stay at 4 or fewer). A pod over the limit gets `429 Too Many Requests` when it connects.
- Each activity goes to one socket only, may arrive twice, and isn't ordered.
- Only newly created bots can use it, and bots published to the Teams Store can't.

Key constraint: **Outlook and other non-Teams channels always deliver through Azure Bot Service to an HTTPS endpoint.** Socket mode can't cover them. So before Phase 2, Vy needs Option A or B in any case.

## 6. Socket-mode spike (timeboxed)

**Why a custom socket mode:** Microsoft currently supports socket mode only in the **Teams SDK** (version 2.2.1 or later, for TypeScript, Python and .NET). The **Microsoft 365 Agents SDK**, which Vy uses so it can serve more channels than Teams, has no socket mode. So Vy builds its own socket-mode host from the Teams SDK's MIT-licensed Python source (`microsoft/teams.py`):
- The transport is copied as it is. It doesn't depend on the Teams SDK: SignalR framing, connecting, one socket per region, reconnects.
- The one Teams SDK-specific file, `adapter.py`, is replaced by a Vy adapter that passes each message to the Agents SDK.

Microsoft documents the wire protocol so it can be implemented outside its SDKs, but it doesn't support custom clients. If socket mode lands in the Agents SDK later, Vy switches to it and deletes the copied code.

**Precondition:** the step 0 answer on inbound traffic (§9).
- **A filtered inbound endpoint is allowed:** production uses Option A. The port isn't started: maintaining about 2,100 lines of a preview transport only to avoid tunnels in local development isn't worth it. Spec 001 shrinks to the two Teams SDK checks (questions 1 and 2 below), recorded as a one-page note, so socket mode stays an option for later. Local development then follows the step 0 answer on tunnels (below).
- **Inbound traffic is forbidden:** the full spike below runs.

**Local development** is settled in step 0 as well. Only the Playground setup may skip authentication, because it runs with no bot credentials at all (constitution principle I); every setup with a dev bot's credentials authenticates and checks the tenant.
- **Dev tunnels allowed on developer machines:** each developer runs Vy locally behind a tunnel, against their own dev bot registration, with authentication and the tenant check on.
- **Tunnels not allowed:** local work uses the Microsoft 365 Agents Playground, which talks to the bot on the developer's machine (to verify in step 0 that it needs no tunnel), with no bot credentials configured and without authentication. It can't reach Teams-only features such as RSC and Graph chat history, so tests in real Teams run on the staging walking skeleton (spec 002). If the spike adopts socket mode, it also serves local development.
- **Relay mode, if Option B is adopted:** each developer's own dev bot points at a per-developer queue or relay link, which gives real Teams traffic on a laptop with outbound connections only, with authentication and the tenant check on. Where tunnels aren't allowed, this is closer to production than the Agents Playground.

**Goal:** prove or disprove that Vy, built on the Agents SDK, can receive Teams group-chat messages over socket mode in the target tenant. Also measure what running it would take.

**Timebox:** 5 working days. The result is a one-page research note with a go/no-go recommendation. It is not production code.

**Stage 1: cheap checks first (about a day, before porting anything):**
- Create a new dev bot in socket mode (`teams app create --messaging-mode socket`, Teams CLI 3.1.0 or later), because socket mode is only available for newly created bots.
- Run the **unmodified Teams SDK for Python** (`microsoft-teams-apps` 2.2.1 or later, with `App(socket_mode=True)`) against it, and answer questions 1 and 2 below. If either fails, stop: the port is not needed.
- On day 1, ask Microsoft question 3. Microsoft's setup documentation says the delivery mode is a setting on the bot registration, and that with socket mode on, Teams activities arrive only over sockets, not at the messaging endpoint. It doesn't say what happens to other channels.
- Write a half-day paper design of Option B, unless step 0 rejected it (then there is nothing to compare): queue or request/response relay, components, Azure footprint, who operates it, rough effort, and its estimated delay before "Working on it…" appears. Option B has to exist before Phase 2 anyway, so the decision compares socket mode with it, not with nothing.

**Stage 2: the custom host (the rest of the timebox).** It runs only if questions 1 and 2 pass **and** at least one of the conditions that make socket mode eligible holds (see the exit criteria below). All of them are known at the end of stage 1. Otherwise the spike ends after stage 1, with "Option B alone" as the decision.
- Port the transport-only modules of `microsoft/teams.py` `packages/apps/src/microsoft_teams/apps/socket_mode/` (`signalr.py`, `negotiate.py`, `connection.py`, `geo_socket.py`, `transport.py`, `types.py`, `envelope.py`, about 2,100 lines, MIT) into `vy/delivery/socket_mode/`. Keep Microsoft's copyright notice and pin the source commit (upstream last changed on 2026-12-08, `9ecc2c9`).
- Write a Vy-owned adapter (about 150 lines) to replace `adapter.py`. For each envelope it validates `payload` into an Agents SDK `Activity` and builds a `ClaimsIdentity` (`aud`/`appid` = bot app ID, `serviceurl` from the activity). It then calls `adapter.process_activity(claims, activity, agent.on_turn)` and returns the reply frame: 200 to acknowledge, the invoke status and body for invokes, 500 on error.
- Get the token with `MsalAuth.get_access_token("https://api.botframework.com", ...)`, the same scope the SDK already uses for outbound calls.
- Choose the delivery mode with `VY_DELIVERY=http|relay|socket`. Handlers are identical in every mode.
- Handle envelopes concurrently and answer each within its `deadlineMs`; build summaries in the background as in HTTPS mode.

**Questions the spike must answer:**
1. Is socket mode enabled for the target tenant and a new bot? (A 403 "not enabled" means no.)
2. Are group-chat @mentions delivered over the socket, with RSC permissions honoured?
3. Can the same bot registration use socket mode for Teams and HTTPS for other channels (Outlook)? And can a socket-mode bot be installed from the organization's app catalog (the Teams Store isn't supported)?
4. Does the Agents SDK reply path (proactive messages through `serviceUrl`) work unchanged with socket-delivered activities?
5. How does it behave across reconnects: rolling restarts with 2 replicas, socket replacement before the 60-minute token expiry, network drops, a region that fails to connect, a pod that gets a 429 during a rollout (does it retry cleanly)? Are messages lost, and how often?
6. What hardening is needed: host allowlists for `*.botapi.skype.com`, `*.service.signalr.net` and `serviceUrl` (`OutboundHostValidator`), deduplication on activity `id`, socket-health metrics and alerts per region?

**Exit criteria:**
- **Default: Option B alone, for every channel.** Option B is needed for Outlook and as a fallback in any case, and socket mode would add a second delivery path to build and operate (a preview, unsupported custom host of about 2,100 ported lines).
- **Go (socket mode for Teams)** only if questions 1, 2 and 4 pass, the reconnect behaviour is acceptable for a pilot, the infrastructure and security teams accept the preview risk, **and** at least one of these holds:
  - Option B was not approved in step 0;
  - the paper design shows Option B can't be ready before the Phase 1a pilot;
  - Option B's estimated delay before "Working on it…" appears exceeds the target set in step 0. Socket mode then serves Teams in production and local development.
- **No-go:** any of questions 1, 2 or 4 fails. The default applies. If Option B was also rejected in step 0, there is no delivery path left: escalate to the infrastructure and security teams before going further.
- If question 3 shows that one bot registration can't mix socket mode (Teams) and HTTPS (Outlook), that is a finding, not a no-go: a second bot registration for Outlook is a workable fallback, at the cost of two app identities.

**Deliverables:** a one-page research note in `specs/001-socket-mode-spike/research.md`, a throwaway branch with the prototype (never merged), and a decision record added to this plan.

## 7. Development process: Spec-Kit

Vy is built spec-first with [GitHub Spec-Kit](https://github.com/github/spec-kit), using its Claude Code integration.

**Setup (once):**

```bash
uv tool install specify-cli
specify init --here --force --non-interactive --integration claude --extension git
```

Done in step 0 with Spec Kit 1.5.0. The git extension creates the numbered feature branch when a spec is created; its automatic commits are off.

This adds `.specify/` (templates, scripts, constitution) and Claude Code skills under `.claude/skills/speckit-*/`.

**Constitution:** [`.specify/memory/constitution.md`](.specify/memory/constitution.md) is the authority. Every plan's Constitution Check lists each of its principles.

**Per-feature loop**, run in Claude Code. The steps are grouped into two document pull requests, then one pull request per implementation phase:

```text
# Pull request 1: the spec
/speckit-specify  <what and why>
/speckit-clarify                 # optional: resolve open questions in the spec

# Pull request 2: the design
/speckit-plan     <tech choices for this feature>
/speckit-checklist <focus area>  # optional: check requirement quality, e.g. security
/speckit-tasks
/speckit-analyze                 # optional: cross-check spec, plan and tasks

# One pull request per implementation phase
/speckit-implement
/speckit-converge                # repeat implement/converge until "Converged"
```

A spike doesn't need the full loop: a one-page research note is enough (§6).

The full routine (branch recreation after each squash merge, commit messages, quality gates, and a worked example) is in the README's [Spec Kit workflow](README.md#spec-kit-workflow) section, the backbone every feature follows.

**Feature backlog** (spec order):

| # | Spec | Summary |
|---|---|---|
| 001 | `socket-mode-spike` | Timeboxed spike from §6, only in full if inbound traffic is forbidden; a one-page research note and a delivery decision |
| — | `relay-delivery` (conditional) | Only if step 0 forbids inbound traffic and Option B is adopted: the receiver in Azure, the queue or request/response relay, Vy's relay host, end-to-end token checks (flagged for security review), and a justification of the queue's short retention under constitution principle IV. Written as soon as the spike decides, and done before spec 002's walking skeleton, which must run through it; numbered when written |
| 002 | `bot-foundation` | FastAPI app with the Agents SDK, config, delivery abstraction (`http`/`relay`/`socket`), command routing that later Teams features plug into, Redis for deduplication on activity `id`, graceful shutdown on `SIGTERM`, health endpoint, logging, a `Settings` class with `.env.example`, a tenant check, the decline-everything switch, local unauthenticated testing only on loopback, an automated import check for the core's boundary, Teams app manifest with the `personal` scope (pre-installed for the pilot group through the Teams admin's app setup policy, for the one-on-one fallback) and the RSC permissions `ChatMessage.Read.Chat` and `ChatMember.Read.Chat` (plus whatever meeting-chat detection needs, decided here), dev bot registration; a handler whose first step drops every message that doesn't mention Vy (by its mention entity, not its text; in the one-on-one chat every message is a command), before parsing, deduplication or logging, because the RSC permissions deliver every message (§1); ends with a **walking skeleton** in staging: an echo bot through the real delivery path that also lists the test chat's messages and members through Graph (app-only token with RSC), logging counts only, and records which messages Teams really delivers |
| 003 | `llm-providers` | `LLMProvider` interface; one OpenAI-compatible client (`openai` SDK) with presets for OpenAI, LiteLLM, OpenRouter and Ollama; Chat Completions or Responses API per profile (stateless); per-model limits; a provider check that reports but never gates; stub tests for every preset over both APIs, end-to-end tests for the production provider (§4.1) |
| 004 | `chat-summary` | @mention handler, "Working on it…" message replaced by the result, hard timeout, in-flight records in Redis swept by any pod, private delivery (targeted message, one-on-one fallback), Graph history fetch clamped to the requester's own visible history (saying so when the window is shortened, and telling a member added without history how to get it), meeting-chat detection, preprocessing, prompt-injection handling (§10), summarization through `LLMProvider` with chunking; an **evaluation set** of synthetic transcripts with expected key points, decisions and action-item owners, including injection cases; the content canary test (constitution principle VI), which also pushes the marker through a message that isn't a command, and through a one-on-one message that is no valid command |
| 005 | `summary-commands` | Time windows (`last 3 days`), last N messages (within the same visibility clamp), `help`, default scope, guard rails shared through Redis (caps, rate limit, one summary per requester at a time) |
| 006 | `deployment` | Production hardening of the walking skeleton from spec 002: Docker image with `tiktoken` encodings baked in, Kubernetes manifests, Redis, secrets, CI, the delivery path from step 0 and the spike (HTTPS ingress, the Option B relay, or socket mode with at least 2 and at most 4 connected pods including rollout surge, with an explicit strategy such as 3 replicas with `maxSurge: 1`, or 4 replicas with `maxSurge: 0` and `maxUnavailable: 1`), production bot, observability |
| TBD | `anthropic-provider` | Later phase: Anthropic on its native client (§4.1) |
| TBD | `missing-history-nudge` | Phase 1b candidate (§1): a private note to whoever added a member without history; no chat content |
| TBD | `shared-catch-up` | Phase 1b candidate (§1): a member shares a previewed summary with a newcomer; needs a constitution amendment first |
| — | Channel spike | Phase 1b (§1): a research note answering the open channel items, not a full spec. Part 1, half a day, standard channels, done now; part 2 for private and shared channels only if §9 says incidents use them, with a shared channel's external member timeboxed on its own |
| TBD | `indicator-list` | Group A, first: candidate indicators found by code in live and defanged forms, deduplicated, checked against real top-level domains, defanged, each linked to its first message |
| TBD | `incident-brief` | Group A: the `brief` and `report` formats on the summary pipeline, times taken from the messages, the report delivered to the one-on-one chat, the `for everyone` rule, incident transcripts with injection cases in the evaluation set |
| TBD | `task-tracking` | Group A: the assign, done, reopen and list commands; Vy's confirmations record the numbers, a Redis index of IDs that expires and is rebuilt from them |
| TBD | `channel-support` | Group A, after the features above work in group chats: Vy in team channels as an adapter (principle III); the team RSC permissions, channel and reply reads, membership and visibility checks; standard channels, and private and shared channels only where the spike shows RSC reads of messages and members work; then the same features in channels; needs the principle I wording fix in the amendment (§1) |
| TBD | `case-lookup` | Group B: the case and link commands over Vy's own account; needs the case-data amendment, a provider approved for case data, and the account's grant (§9) |
| TBD | `conversation-questions` | Group C: `@vy ask` with citations checked by code; needs the principle II clarification in the amendment |
| TBD | `proactive-updates` | Group D: case-change notes, stale-task notes, scheduled briefs, each schedule ending within 7 days; after `case-lookup` |
| TBD | `outlook-channel` | Phase 2: Outlook (see §8), after the Teams features |

Spec-Kit numbers specs in the order they are created, so the specs after 006 get their numbers when they are written.

## 8. Phase 2: Outlook

Starts after the Teams features ship: Phase 1a and the Phase 1b features (§1). Its shape is settled in `/speckit-specify` and `/speckit-clarify` for the Outlook spec. Questions to settle there:
- **Interaction model:** do users email or CC Vy (a mailbox through Azure Bot Service's email channel), or use Vy inside Outlook as a Microsoft 365 app? Step 0 records what the Agents SDK and Azure Bot Service support today; the spec decides. If step 0 finds that Outlook isn't reachable through the Agents SDK for our use case (for example only as an add-in, or only by reading a mailbox through Graph), the agent framework decision in §2 is reopened, before stage 2 of the spike, since the port is the main cost of that decision.
- **Data access:** which Graph mail permissions are needed (scoped as narrowly as possible, for example application access policies limited to Vy's mailbox) and what summary of an email thread looks like.
- **Delivery:** Outlook traffic comes through Azure Bot Service over HTTPS, so Option A or B (§5) must be in production by then.

Because the summarizer core is channel- and provider-agnostic (constitution principle III), Phase 2 should mostly add a channel adapter and a mail-history source.

## 9. Roadmap

| Step | Work | Output |
|---|---|---|
| 0 | Spec-Kit init and constitution; dev Entra app and a new bot registration (so socket mode is available); test group chat with synthetic content; the step 0 checklist below | `.specify/`, constitution, working dev bot, every checklist question answered |
| 1 | Spec 001: socket-mode spike (in full only if inbound traffic is forbidden) | Research note and delivery decision |
| — | Conditional: the `relay-delivery` spec, only if step 0 forbids inbound traffic and Option B is adopted; done before step 2's walking skeleton | Relay mode working end to end |
| 2 | Spec 002: bot foundation, ending with the walking skeleton in staging | Echo bot reachable through the real delivery path, and the Graph reads of messages and members working; consent, app upload and network rules proven early |
| 3 | Specs 003–005: OpenAI-compatible LLM providers, chat summaries, commands (Phase 1a) | Vy summarizing in a test chat, tested end to end with the production provider; the other presets stub-tested |
| 4 | Spec 006: production hardening, then production; pilot with a few teams | Vy live in Teams |
| 5 | Anthropic provider spec | Anthropic selectable by configuration |
| 6 | Phase 1b: the channel spike, then group A in group chats, then channels; groups B to D as their prerequisites are met (§1); order against step 5 to be decided | Vy handling incidents in chats and channels |
| 7 | Outlook spec (Phase 2) | Vy in Outlook |

### Step 0 checklist

Settle these in one meeting before spec 001 starts. The constitution names two approvers of its own (content in transit, amendments to the content rules), so the first answer names them here.

**Approvers:** the constitution has no security-owner role (dropped in 1.1.0, 10 Dec 2026). An amendment to the content rules (principles I and II, and the no-content rules of IV and VI) is approved on its pull request by a reviewer other than its author, and one that concerns case data also by the case backend's owner. Content in transit (principle IV) is approved by a reviewer other than its author. The reviewer must be a person other than the author; an AI review doesn't count. Both are named in this section once chosen.

| Question | Owner | What the answer decides |
|---|---|---|
| Who reviews constitution amendments, as the reviewer other than the author? Who owns the case backend, to approve amendments that concern case data? | Product owner | Who approves amendments to the content rules and content in transit (constitution Governance); recorded in this section |
| Is a filtered inbound endpoint allowed? | Infrastructure and security | Option A in production, or the full spike (§6) |
| Is an Azure-hosted receiver with a queue (Option B) acceptable, and under what conditions (subscription, region, retention)? | Infrastructure and security | Whether Option B can be the default when inbound is forbidden; without A or B, Outlook has no delivery path |
| Are dev tunnels allowed on developer machines? | Security | Local development setup (§6) |
| Which LLM provider is approved for production use with incident conversations, including the alerts, log lines and case details analysts paste into them, and with case data from the case backend (§1)? | Security and data owners | The end-to-end tested provider, chunk sizes and the evaluation baseline (§4.1, §10) |
| Are RSC consent for chats and custom app upload enabled? | M365 admin | Whether Vy can be installed at all |
| Where may the dev, staging and production bots be installed? | M365 admin and security | Test chats only for dev and staging; the pilot group first for production (§10) |
| What does Outlook support today, and would any answer reopen the framework decision? | Engineering | §2 and §8; must be settled before stage 2 of the spike |
| May members share catch-ups with newcomers, and with whom (internal members, guests, external members)? Do shares need a "shared by" label and an audit record, and how long is that record kept? | Product owner, then an amendment approved under Governance | Whether the shared catch-up (§1) is built, in its full form (with the amendment) or the simpler copy-it-yourself variant |
| Does the Agents Playground work without a tunnel? | Engineering | Local development when tunnels aren't allowed (§6) |
| Does `GET /chats/{id}/messages` (and the members list) succeed with the RSC token in the test chat, or is a protected-API access request needed? | Engineering | Whether a request form, with its lead time, is on the critical path; Microsoft's [Teams API licensing page](https://learn.microsoft.com/graph/teams-licenses) says the Teams APIs it lists have not been metered since 25 August 2025, so billing setup isn't needed |
| What is the longest acceptable delay before "Working on it…" appears? | Product owner | The target the Option B paper design is compared against (§6); set before the estimate, so the target can't be fitted to it |

**Phase 1b questions**, settled before the spec that needs them:

| Question | Owner | What the answer decides |
|---|---|---|
| What is Vy's account granted: reading only? Which cases? Does the backend hide some cases from some SOC staff? | Team Backend | The least permission constitution principle I asks for; such cases stay out of the grant (§1, §11) |
| Can the API take the requester's ID alongside Vy's account, so the backend's audit log shows who asked? | Team Backend | Whether a lookup is traceable in the backend as well as in Vy's telemetry |
| Does a case carry a version or an update time? Does the API offer a change log or an "events since" call? | Team Backend | Whether case-change notes are built, and whether they can name what changed (§1) |
| How does Vy's account authenticate, and who issues, rotates and revokes its credential? | Team Backend and security | How the credential reaches the secret store, and how fast it can be cut off |
| The case API's documentation and rate limits, and a test instance with synthetic cases | Team Backend | `case-lookup`; test data stays synthetic (constitution principle I) |
| Is the case-data amendment (§1) approved, by a reviewer other than its author and by the case backend's owner? | The reviewer and the case backend's owner | Groups B and C, and channel support |
| May `@vy case` be used in the one-on-one chat, where no colleague sees the lookup? | The case backend's owner | Decided with the case-data amendment (§1); until then it is refused there |
| Which kinds of channel do incidents run in: standard, private, shared? Do shared channels ever have members from another organization? | Stakeholders | Whether the channel spike tests private and shared channels at all; kinds not in use get a "not supported here" reply (§1) |
| Are the team RSC permissions and installing Vy in teams allowed? Can Vy's availability be limited to SOC personnel? | M365 admin | `channel-support`, and the controls on case lookup |
| Does that limit use, not only installation? Tested in a test chat: a member who isn't allowed the app sends `@vy` | M365 admin and engineering | If Vy answers, case access is tied to the case (§1) |

### Pilot

Step 4 rolls Vy out to a few teams. Before it starts, spec 006 sets:
- **Success criteria**, with targets agreed with the stakeholders: the share of requests that end in a summary (not an error or a timeout), the time to summary, a usefulness rating, and the LLM cost per summary. The pilot's results are the input for the Phase 1b decisions.
- **Feedback path:** a rating on each summary (for example Teams' feedback buttons on bot messages). Teams doesn't store feedback, so Vy emits each rating as a telemetry event, with no new database. Vy records the rating only and discards any free text, as constitution principle VI requires. A wrong or misleading summary is reported by the user to the product owner directly, outside Vy; the product owner reviews ratings and reports weekly. Feedback clicks are invoke activities, which matters in relay mode (§5). Spec 004 checks that the feedback buttons and Teams' native AI-generated label show on the private summary (a targeted message, or the one-on-one fallback); if they do, the native label can replace the text label.
- **Off switch:** a configuration flag that makes Vy decline every request with a short notice, usable by the on-call engineer and the product owner within minutes; and, as the last resort, the M365 admin blocking the app for the tenant. Either is used if a provider or prompt-injection problem appears.

## 10. Security and compliance

- Single-tenant app registrations; separate identities per environment.
- **Where each bot may be installed:** dev and staging bots hold the same RSC permissions as production, so they are installed only in designated test chats with synthetic content; a dev bot in a real chat would send real history to whatever LLM provider a laptop is configured with. The production bot is available only to the pilot group at first, through the Teams admin's app availability controls. The M365 admin confirms both in step 0. If a separate test tenant is available, it is the cleanest home for the dev bots.
- RSC `ChatMessage.Read.Chat` and `ChatMember.Read.Chat`: Vy reads only the messages and members of chats it's installed in; admin approval for RSC and custom app upload. The same permissions make Teams deliver every user message in those chats to Vy, not only @mentions, so the handler drops every message that isn't a command before parsing, deduplication or logging (§1).
- No chat or email content stored or logged; only metadata telemetry. The one exception is relay mode with a queue, below.
- Chat content goes to the configured LLM provider. Approve each provider against the data policy before enabling it: a self-hosted provider (Ollama, or a LiteLLM proxy in front of self-hosted models) keeps content inside the network; OpenAI, Anthropic and OpenRouter send it outside.
- HTTPS mode (Option A): only `/api/messages` is exposed, filtered to `AzureBotService` ranges, and JWT-validated by the SDK.
- Socket mode: no inbound access. Vy opens each socket itself, to Microsoft's endpoint, over TLS, authenticated with its own credentials. Messages carry no per-request JWT; their authenticity rests on Vy having connected to the genuine endpoint, and on Microsoft issuing a socket only to the agent its token belongs to. So Vy allowlists the socket hosts (`*.botapi.skype.com`, `*.service.signalr.net`) and the `serviceUrl` hosts it replies to.
- Redis requires authentication and TLS, and is covered by the NetworkPolicy, because records read back from it decide where Vy sends its bot token (§3).
- Relay mode (Option B), if adopted:
  - **The receiver is internet-facing.** It filters to the `AzureBotService` ranges and validates the Bot Service token on receipt, in addition to Vy's own check.
  - **Queue access:** only the receiver's identity can send, and only Vy's identity can receive (managed identities or scoped keys, never a shared root key).
  - **Content at rest:** a queue holds each incoming activity until Vy pulls it, and Vy receives every user message in the conversations it is installed in, not only @mentions (§1), so the queue holds the text of every message. Its time-to-live is a few minutes, and the `relay-delivery` spec justifies it under constitution principle IV. A request/response relay holds nothing at rest.
- Outbound: only Microsoft identity, Bot Connector, Graph, the enabled LLM provider hosts, in socket mode the socket hosts above, in relay mode the relay or Service Bus hosts, and from Phase 1b the case backend's API host.
- **Who can see a summary:** only the requester, through private delivery (§3), so the summary must not reveal anything the requester can't see. Vy reads the requester's membership in the chat (Graph, app-only, RSC `ChatMember.Read.Chat`) and starts the summary window no earlier than their `visibleHistoryStartDateTime`. A member added without chat history gets a summary from when they joined, which is everything they can see; no one else's history shortens it. When the clamp shortens the requested window, the summary says so ("covers messages since <date>, when you joined"); if it leaves nothing to summarize, Vy says that. Only when the clamp actually shortened the window they asked for, Vy also tells them why and how to get more, with no chat content: "Earlier messages were hidden from you when you were added. A member who can see them can remove you and add you again with chat history." Selecting "the last N messages" (spec 005) respects the same clamp. Proposed defaults, to confirm in spec 004:
  - Guests and external members are requesters like anyone else, so the same rule covers them. If the requester's visible history can't be read, Vy declines rather than guesses.
  - Meeting chats are out of scope for Phase 1a; Vy replies that it doesn't summarize them yet. A meeting chat reaches the bot as a group chat, so spec 004 needs a detection rule: for example the meeting details on the incoming activity, or the chat's `chatType` in Graph. The Graph route may need another permission, so the choice is made in spec 002, before the manifest is fixed.
- **Other members don't see private summaries:** a targeted message is visible only to the requester and is deleted from clients after 24 hours, and the one-on-one fallback is the requester's own chat, so a member added later never sees a summary of messages from before their window. Both remain subject to the organization's retention policies: Microsoft notes that an expired targeted message "might be retained in secure storage based on organizational policy". A future shared summary (`@vy summarize for everyone`) would bring back that risk, and its spec must clamp to every member and accept the risk explicitly.
- **Prompt injection:** chat content is untrusted input and can contain attacker-written text (phishing bodies, log lines, URLs). In Phase 1a the damage is limited to the output: a misleading summary, or a malicious link or @mention posted in Vy's voice. So:
  - the transcript goes to the model as data, inside clear delimiters, never as instructions;
  - summaries are rendered as plain text, with links defanged;
  - Vy never generates @mentions from model output;
  - every summary is labelled as AI-generated (Teams' native label, if spec 004 confirms it survives the edit; a text label otherwise);
  - the spec 004 evaluation set includes injection cases. In the SOC's conversations the risk is higher: pasted alerts, log lines and case fields are attacker-written by design. Phase 1b keeps commands parsed by code, so the model still chooses no action, and questions about the conversation (group C) revisit these rules in their plan (§1).

## 11. Risks and open questions

| Risk or question | Mitigation or owner |
|---|---|
| The step 0 questions (inbound endpoint, Option B, tunnels, production LLM provider, consent, install scope, Outlook) | Owners in the step 0 checklist (§9); precondition for the spike |
| Socket mode is preview, Microsoft recommends HTTPS for production, and a custom client isn't supported by Microsoft | Option A in production where policy allows; cheap Teams SDK checks before any port; keep Option A or B ready; pin the ported code and track upstream |
| Socket mode drops messages while no socket is connected in a region | At least 2 pods, a PodDisruptionBudget, per-region socket-health alerts, a rollout strategy that stays within 4 sockets per region |
| Socket mode isn't enabled for the tenant, or only for new bots | Check in the spike (question 1) with a newly created bot |
| RSC consent for group chats may be disabled in the tenant | Confirm with the M365 admin in step 0 |
| A targeted message is sent as an ordinary public message by mistake | Always `send_targeted_activity`, entities appended never replaced, and a wire-level test on every private send (§3) |
| Prompt injection through chat content | Delimited transcript, plain-text output with defanged links, no generated @mentions, AI-generated label, injection cases in the evaluation set (§10) |
| A summary reveals history the requester can't see | Private delivery to the requester, with the window clamped to their own `visibleHistoryStartDateTime`; defaults for guests, external members and meeting chats to confirm in spec 004 (§10) |
| A pod restart or crash loses a summary in progress | "Working on it…" message, hard timeout, graceful shutdown, in-flight records in Redis swept by any pod (§3) |
| Local development without tunnels | Step 0 answer; Agents Playground locally, real Teams tests on the staging walking skeleton (§6) |
| Redis becomes a dependency | Metadata only, with TTLs; authentication and TLS; if it's unavailable, Vy falls back to per-pod limits and logs it |
| A dev or staging bot installed in a real chat | Install scope confirmed by the M365 admin in step 0; test chats with synthetic content only (§10) |
| Long chats exceed the LLM context | Caps (days or messages), chunked summarization, configurable model |
| Graph throttling (429) | Retries with backoff, per-chat rate limit |
| Production LLM provider and its data-policy approval | Security and data owners, step 0; sets the chunk sizes, end-to-end tests and evaluation baseline |
| Model and context window of each other provider | To confirm per provider when it is enabled |
| Summary language (match the chat, or fixed) | To settle in spec 004 |
| Default scope of `@vy summarize` | To settle in spec 005 |
| Phase 1b order and scope | Groups A to E (§1); the pilot's results (§9) can reorder them |
| The API checks Vy's account, not the person asking, so anyone who can use Vy can read every case the account can | The account is granted reading only, and only the cases the SOC handles, without cases the backend hides from some SOC staff (§9); the app is available only to SOC personnel, tested to limit use and not only installation, with case access tied to the case if it doesn't; case data is shown only in conversations with internal members only; every lookup is recorded (§1) |
| A case posted to a conversation (`for everyone`) reaches every member, and stays in its history after the check that allowed it | Private by default; internal members only, checked on every request and at every proactive post; named in the case-data amendment (§1) |
| Case numbers are easy to guess | A limit on distinct cases per requester an hour, with a telemetry event when it's hit; every lookup recorded (§1) |
| Vy receives every message in every conversation it is in, and in a team every channel's | Non-commands dropped before parsing, deduplication or logging, tested in spec 002 and by the canary test; delivery path sized for the volume (§1) |
| Attacker-written alert fields or pasted logs steer a brief or an answer | Delimited data, plain-text output with links defanged, no actions chosen by the model, injection cases built from alerts in the evaluation set (§1, §10) |
| The task index is lost or expires during a long incident | Rebuilt from Vy's own confirmations, which record each number; numbers are never reused (§1) |
| Channels behave differently from chats (a Graph API with no date filter, threads, private and shared channels with their own members) | A spike first (half a day for standard channels; private and shared ones only if incidents use them, §9); group A built in group chats, channels added after as an adapter (§1) |
| Reading chat messages with an app-only token may need a protected-API access request | Checked in step 0 (§9) and proven by the walking skeleton in spec 002 |
| Option B is the default when inbound is forbidden, but it's the least specified path | Paper design in stage 1 of the spike; conditional `relay-delivery` spec before the walking skeleton (§7) |

## 12. References

- Microsoft 365 Agents SDK (Python): https://github.com/microsoft/Agents-for-python
- Receive all conversation messages with RSC: https://learn.microsoft.com/microsoftteams/platform/bots/how-to/conversations/channel-messages-with-rsc
- Agent connectivity (HTTPS vs socket mode): https://learn.microsoft.com/microsoftteams/platform/agents-in-teams/agent-connectivity
- Connect an agent to Teams without an SDK (socket protocol): https://learn.microsoft.com/microsoftteams/platform/agents-in-teams/connect-agent-without-sdk
- Configure delivery methods for agents (socket mode setup, errors): https://learn.microsoft.com/microsoftteams/platform/agents-in-teams/configure-delivery-methods-for-agents
- Teams SDK for Python (socket-mode reference implementation, MIT): https://github.com/microsoft/teams.py
- Spec-Kit: https://github.com/github/spec-kit
