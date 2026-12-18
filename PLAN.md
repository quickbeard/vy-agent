# Vy Agent: Project Plan

_Last updated: 2026-12-18_

Vy is an open-source AI assistant for Microsoft Teams that any organization, or anyone with their own Microsoft 365 tenant, can deploy there. Its focus is security incidents: the Teams group chats and channels where a team handles a security case with a large impact, hands out tasks, and brings people in partway through. It starts in group chats, where people @mention it (`@vy`) to get a summary of the conversation, by command or in plain language, in Vietnamese or English. In a one-on-one chat it is a personal assistant that remembers how each person wants to be addressed and the tone they prefer (§1). Phase 1b adds channels and the incident features: briefs, task tracking, indicator lists and case lookup in a security operations centre's (SOC's) case system, through an MCP server. Email summaries follow, then calendar reminders, scheduled work and actions on a person's behalf, each after its own amendment of the constitution (§8). Vy is built on the **Microsoft 365 Agents SDK (Python)** so that one codebase can serve Teams and other channels, such as web chat. It is developed with **Spec-Kit** (spec-driven development) and runs on **Kubernetes**.

A **deployment** is one organization's or one person's installation of Vy: its tenant, its network policy, its LLM provider and, for case lookup, its case system. This plan describes the project, and the choices each deployment makes with their recommended defaults. A deployment's own answers, approvals and settings belong in its private deployment record, never in this repository (§9). The project's own test tenant is a deployment like any other: specs and research notes report what was observed there (that a feature works, the measured numbers, the error returned), never that tenant's name or IDs, its policies, its approvals or its settings, which stay in its deployment record.

---

## 1. Scope

| Phase | Channel | Capability | Order |
|---|---|---|---|
| 1a | Microsoft Teams (group chats) | `@vy summarize`: summarize the chat over a time window or the last N messages, delivered privately to the requester (§3), by command, with Vy's replies in the deployment's default language, Vietnamese or English; presets for OpenAI, LiteLLM, OpenRouter and Ollama, over Chat Completions or the Responses API; LiteLLM, the reference production preset, is tested end to end, and so is any other preset on demand; the rest are stub-tested in CI (§4.1) | First release |
| 1a | Microsoft Teams (group chats, and the one-on-one chat) | Requests in plain language, in Vietnamese and English; Vy's persona, introductions and small talk in the one-on-one chat; people's and conversations' preferences (below) | Second release, to deployments already running (§9) |
| 1b | Microsoft Teams (group chats and channels) | The incident features (below): channels; incident briefs, handovers and post-incident drafts; an indicator list; task tracking; case lookup and linking; questions about the conversation; opt-in proactive updates. Also the missing-history nudge (below) | After 1a, group by group (below) |
| 2 | Microsoft Teams (the one-on-one chat), and possibly Outlook | Email summaries: a person's own mail, read as that person (§8) | After all Teams features |
| Later | Teams and other channels | The personal assistant: calendar reminders, scheduled work, actions on a person's behalf; each after its own amendment of the constitution (§8) | After email |
| — | Web chat, possibly Slack | Other channels through Azure Bot Service, each as an adapter (§8) | To be decided |
| — | All channels | Anthropic as an LLM provider, on its native client (§4.1) | A later phase; order relative to 1b to be decided |

Out of scope for Phase 1a: Teams channels and meetings, Q&A over chat history, storing chat data, follow-up questions that need Vy to remember earlier messages. Channels and questions about the conversation come in Phase 1b (below); meeting chats and storing chat content stay out.

Each Phase 1b feature gets its own Spec-Kit spec (§7).

### Phase 1a: plain language, persona and preferences

Decided on 18 Dec 2026, within constitution 1.3.0 except where noted. These features make up Phase 1a's second release. Summaries by command go to production first, and plain language, the persona and preferences follow on a deployment that is already running (§9): the parts of Vy still unproven are all in the summary path, and these features add no evidence about them.

**Plain language and commands.** People ask Vy in their own words, in Vietnamese or English, or type a command. Both reach the same handlers (constitution principle II).
- **Commands come first.** A message that parses as a command (rules below) runs as one, with no model involved: it is fast and exact, it works while the model is slow or down, and it is what the tests pin down. Command words are English; a request in Vietnamese goes through interpretation. A message that parses only in part, such as "summarize the last two days please", is interpreted as a whole; a partial parse never runs.
- **Anything else is interpreted.** One LLM call maps the message to one intent from a fixed set (the commands, such as `summarize`, `help` and `settings`, plus `confirm` and `chat`, below), with its arguments, as structured output against a schema; or to "none of these", which gets a short help reply in the person's language naming the nearest commands. Output that fails the schema, or names an intent outside the set, counts as "none of these". The interpreter sees only the requester's own message to Vy, as delimited data, and in Phase 1a only the current one: Vy may not store earlier ones (principle IV), and a one-on-one chat's history can't be read back with RSC, so follow-up questions ("còn hôm qua thì sao?") stay open (§11).
- **Only the requester's own words.** A message to Vy can carry someone else's text: a quoted message's snippet, a forwarded message's body, attachments. Before interpretation, code removes everything in the activity that the requester didn't write, so a colleague's message quoted at Vy can't steer it. Spec 007 tests what each Teams client sends for each of them.
- **Code checks the arguments:** a window within the caps, a task or case number that exists, and a person identified by a mention in the message, or by the sender's ID for "me", never by a name the model produced. Whether the person may do what the intent asks is decided by code, exactly as for the command.
- **The schema leaves the model nothing to write.** Its fields are an intent from the set, numbers, flags, and the position of a mention in the message. The one string is a name a person gives for themselves ("gọi chị là Lan"), which code accepts only if it appears word for word in the message and passes the name rule (below). A time window is a value from a fixed vocabulary (the last N hours or days, today, yesterday, since a weekday); code turns it into timestamps in the requester's time zone, which spec 007 takes from what Teams sends with the message, falling back to the deployment's (`VY_TIME_ZONE`). The model does no date arithmetic.
- **Confirmation by the equivalent command.** An interpreted request that would post to the conversation, show content to anyone but the requester, or change stored state other than the requester's own preferences is not run. Vy replies privately with the command it understood, written by code in plain text, and sending that command is the confirmation, because a command needs none (principle II). Nothing is stored while Vy waits, and people learn the shortcut. In a group chat or channel the command can't simply be pasted back: pasted "@vy" is text, not a mention (rules below). So Vy's reply shows the words to type after mentioning Vy: "Ý anh là đăng bản tóm tắt cho cả nhóm? Anh nhắc @Vy rồi gõ: `summarize for everyone`." Spec 007 tests what each Teams client does with a pasted mention. `for everyone` is never switched on by interpretation alone, and always takes this step.
- **Confirmation by "yes", for requests of IDs only.** A request whose arguments are all IDs, such as `assign` with its owner's mention, would need its mentions typed again. For these the spec may instead keep a pending record with no text: the intent, the IDs and the asking message's ID, expiring in a few minutes, which is metadata under principle IV. The requester's next message to Vy in that conversation, "yes" or "ừ" (with Vy mentioned, in a group chat or channel), is read alone as the `confirm` intent and runs it; any other message drops the record.
- **Read-only requests run at once.** A private, read-only request, such as a summary for the requester, runs at once: the worst a misreading can do is a wrong answer that only the requester sees. Its reply begins with the command Vy understood, written by code (`summarize last 2 days`), so a misreading shows.
- **The 3-second target still holds** (§3): Vy sends its private "Working on it…" before interpreting, so the model's time counts toward the answer, not the placeholder. Interpretation has its own short timeout; when it runs out, or the model is unavailable, the reply is the help text with the matching commands, which keep working. The rate limit (spec 005) applies before the interpretation call, since every message addressed to Vy now costs one.
- **Evaluation:** the interpreter has its own evaluation set in each language Vy answers in (principle II): requests with the intent and arguments they should map to, requests that should map to "none of these", and injection cases, such as pasted text that tries to switch on `for everyone` or to name another person, and a quoted message that carries instructions. Every prompt's set has cases in both languages from the spec that adds the prompt: the summary's from spec 004.

**Persona.** In this plan, as in the constitution, Vy is "it" where the text describes the software; its persona speaks as a young woman.
- **How Vy speaks.** In Vietnamese it calls itself "em Vy" and addresses each person by their form of address, "anh", "chị" or "bạn" (with "bạn" it calls itself "Vy"), or "anh/chị" when that isn't known, with polite particles ("Em Vy có thể giúp chị tóm tắt cuộc trò chuyện ạ."). In English it is "Vy" and uses names. The persona never replaces the AI-generated label (principle II, §10).
- **Who made Vy.** The persona's text, Vy's name and a short description of its creator, is a file. The repository ships a generic default, and a deployment supplies its own through configuration (`VY_PERSONA_FILE`), so no deployment's details are committed (principle I). Vy shows it in introductions, and it is the instructions of one prompt only, small talk (below). The deployment writes it, not its users, so it is trusted there, not untrusted input.
- **Introductions.** When Vy is added to a group chat or a channel (`conversationUpdate` with Vy among the members added), it introduces itself and its creator, with no conversation content. In the one-on-one chat Vy introduces itself in reply to a person's first message, not on the install event, so pre-installing Vy for a whole tenant sends nobody a message they didn't ask for. A deployment may turn on introductions at install (`VY_INTRODUCE_ON_INSTALL`, off by default). Vy keeps an "introduced" marker per person and per conversation: metadata with no content (principle IV), expiring after the same time as preferences and deleted by `forget me`. So an introduction isn't repeated for someone who skipped its questions, or when Teams sends an event twice. Spec 008 checks what Teams sends.
- **Tones:** serious (the default), cheerful and spooky. A tone changes only how Vy words its own lines and its small talk (below). It never reaches a prompt that writes content, so summaries, briefs, reports, case data and times are the same in every tone by construction.
- **What a model writes, and what code writes.** A model writes content: summaries, briefs, reports and answers. Their prompts receive one preference, the output language, from the fixed list; never the persona file, a tone, a form of address or a name. Vy's fixed lines (greetings, introductions, the placeholder, help, confirmations, errors and announcements) are templates that code fills, one set per language, tone and form of address, so they cost no tokens and work while the model is down.
- **Small talk, in the one-on-one chat.** A greeting or a general question there ("Chào em Vy, hôm nay thế nào?") maps to the `chat` intent, and one prompt answers it in the persona and the person's tone, using their form of address but never their chosen name. It is the only prompt that receives the persona file, and it reads no conversation content: only the person's current message, as delimited data. Its reply is model output like any other (plain text, links defanged, the AI-generated label), and it has its own evaluation set in each language, with injection cases (principle II). In a group chat or channel, small talk gets a fixed line instead.

**Preferences** (constitution principle IV, from 1.3.0):
- **A person's:** the name Vy calls them, their form of address (from a fixed list: anh, chị, bạn), their language (Vietnamese or English) and their tone. Vy asks for the name and the form of address when it introduces itself in the one-on-one chat, and offers the tones; a person can skip any of them. Each question says how to answer in one message ("gọi chị là Lan"), since Vy reads each message on its own; spec 008 decides whether a short-lived "asked" marker lets a bare answer through. Teams supplies each person's display name with every message and in the member list, with no extra permission.
- **A conversation's:** its language and tone. The deployment sets the defaults: `VY_DEFAULT_LANGUAGE` (Vietnamese unless set) and the serious tone.
- **Where each is used.** A private reply uses the person's language and tone. When they have set no language, it uses the request's, which the interpreter returns from the fixed list for that reply only and which is never stored, and then the conversation's. Anything posted to the conversation uses the conversation's. The chosen name is used only in replies that person alone reads. Where others read, Vy uses the display name with the form of address ("chị Nguyễn Lan"), both when it speaks to the person and when it names them to others ("Task 3: chị Nguyễn Lan").
- **The form of address beyond the one-on-one chat.** Principle I lets Vy use it wherever it addresses the person, once it has told them so when they set it. Naming the person to others with it goes further, so it needs a small amendment of principle I, made before spec 008 (constitution 1.4.0): "addresses or names". When a person sets their form of address, Vy tells them it will be used in every conversation, also when Vy mentions them to others ("Em sẽ gọi chị như vậy ở mọi cuộc trò chuyện, kể cả khi nhắc đến chị với người khác."). Until the amendment is in, Vy names people to others by their display name alone.
- **The name is untrusted free text.** Code limits it to 40 characters of letters (Vietnamese ones included), spaces and hyphens, and once set it never reaches a prompt: code puts it into templates. The other fields take values from fixed lists.
- **Who sets what.** A person sets only their own preferences; the change applies at once, and Vy repeats it. A conversation's preferences change by command, or in plain language through the equivalent command. In a channel only the team's owners may change them, read with `TeamMember.Read.Group`. In a group chat Teams makes every member an owner, so any member may, and Vy announces each change in the conversation, with no content: "Lan changed Vy's tone to cheerful."
- **Commands:** `settings` shows the requester's own preferences privately, and in a group chat or channel the conversation's too; `settings language en` changes one of the requester's own; `settings here tone cheerful` changes the conversation's; `forget me` deletes all of the requester's at once. The spec fixes the grammar.
- **Storage:** in Redis, keyed by the person's or the conversation's opaque ID, with persistence on so that a restart keeps them; a loss costs only a question, since Vy asks again. Each preference expires 180 days after its last use, renewed by use (`VY_PREFERENCE_TTL_DAYS`, at most 365; Vy refuses to start above that). No new service is needed (principle VII). Redis's volume is not backed up, so a deleted preference doesn't survive in a backup (spec 006).
- **Deletion:** by `forget me`; when Vy is removed from the person's personal apps (`installationUpdate` with action `remove`); and, for a conversation's, when Vy is removed from it. Those events can be lost (in socket mode an activity sent while no socket is connected is not delivered), so expiry is the guarantee. Deleting a person's preferences touches nothing else: their tasks, links and watches follow their own rules.
- **Not a preference:** the missing-history opt-out (`notes off`, below) stays expiring metadata with its own 90-day lapse. It records a choice about notifications, not about how Vy talks to anyone.
- **Telemetry** never carries a preference's value (principle VI), and the canary test also pushes its marker through one (spec 008).

### Phase 1b: incident features

What a SOC needs in its incident conversations: handle security cases with a large impact, hand tasks to the right people and know who is doing what, bring late joiners up to speed, and look up cases, with their triaged alerts, in the SOC's case system.

**Project decisions (10 Dec 2026):**
- **Conversations:** group chats and channels of every kind: standard, private and shared. Vy serves a tenant's internal members: anything it posts to a conversation that carries conversation content or case data needs every member to be an internal user of the tenant, checked on every request. A task confirmation ("Task 3: Bob") carries neither, so task tracking works in any conversation.
- **Case data comes through an MCP server** in front of the SOC's case system: Vy calls its read tools (listing cases, reading a case's timeline and the like) over MCP's streamable HTTP, with an OAuth 2.0 access token from the SOC's identity provider. Vy calls as a service: it gets its token with the client-credentials grant, so the MCP must accept Vy's client on its case read tools and should refuse it everything else (§9). Calls act as the service identity the case system gives Vy. Any case system with such an MCP server can serve: the MCP's address, the token endpoint, the client ID and secret, the scope and the names of the tools Vy may call are deployment settings (`VY_CASE_MCP_URL`, `VY_CASE_TOKEN_URL`, `VY_CASE_CLIENT_ID`, `VY_CASE_CLIENT_SECRET` from the secret store, `VY_CASE_SCOPE`, `VY_CASE_TOOLS`).
- **Who may look up a case:** a deployment may make Vy available to everyone in its tenant, and the case system sees Vy, not the person asking. So only the SOC's own analysts may run the case commands (`case`, `link` and `watch`): the members of one designated SOC team that Vy is installed in (`VY_CASE_TEAM_ID`), read with the RSC permission `TeamMember.Read.Group`. The team's owners manage the list in Teams, so they decide who has case access; the team is private. Vy reads the membership on every case command, never from a cache, counts only members who are not guests, and declines when the read fails; no team configured means no one. Someone removed in Teams loses case access at once. A removal made outside Teams (the admin center, Entra ID, a dynamic membership rule) can take up to 24 hours to reach Teams, so a deployment removes SOC staff in Teams, and the team's membership is assigned, not dynamic. Vy records who set each link and each watch. A linked case's state in a brief, and a case-change note, are shown only while that person is still in the SOC team and still a member of the conversation; otherwise the link or watch ends. Posting a case to a conversation is the analyst's choice, as if they had pasted it. Calling as the person asking, so that the case system checks and logs them, stays possible later if the SOC's identity provider accepts their Entra identity (§6, spike question 7; §9).
- **Tasks:** Vy tracks tasks itself, within constitution principle IV, so it doesn't depend on a case system that has them (task tracking, below).

**Rules every incident feature follows:**
- **Every message reaches Vy; only messages addressed to it go further.** The RSC permissions that let Vy read history through Graph (`ChatMessage.Read.Chat`, and `ChannelMessage.Read.Group` in a team) also make Teams deliver every user message in the conversation to Vy, not only the ones that @mention it, and in a team the messages of every channel. There is no narrower permission: the tenant-wide alternatives break principle I. So the handler's first step drops anything not addressed to Vy, before parsing, interpretation, deduplication or any log line (§10). In group chats and channels, a message is addressed to Vy when its mention entities include Vy's own ID; typed or pasted text that merely reads "@vy" is not. In the one-on-one chat every message is addressed to Vy, so every message there is handled, as a command or in plain language (Phase 1a, above). Most incident commands need a conversation that chat doesn't supply, so there Vy accepts `help`, `settings`, `forget me`, `case`, `notes off` and `notes on` (for missing-history notes), and small talk (Phase 1a, above); any other request gets a reply saying where to use it. `case` works there for members of the SOC team (case lookup, below).
- **Private by default.** A reply that carries conversation content goes to the requester only, as a summary does (§3); case data is the exception, posted to the conversation (case lookup, below). Adding `for everyone` posts it to the conversation instead; in a group chat it then starts no earlier than the latest visible history among the members (constitution principle I), and says so when that shortens it.
- **Code acts; the model at most interprets.** Code parses each `@vy` command and makes every API call; the model never makes one. A message that isn't a command is interpreted, under the rules in Phase 1a above: a fixed set of intents, arguments checked by code, and anything that posts, shows content to others or changes stored state confirmed by the requester before it runs. An unknown or mistyped command is interpreted like any other message; before the interpreter ships (spec 007), it gets a private reply naming the nearest command and its usage. Vy never guesses and runs something that posts, shows content to others or changes stored state. The grammar is a security boundary, so it has one shape: Vy's mention first (the one-on-one chat needs none; whether a quoted message may come before it, and which message then holds a task's text, is decided in the spec), then the command word, then the command's fixed arguments (a case number, a task number, a person's mention), then its options (`for everyone`, a time window), then free text if the command takes any. A command that takes no free text rejects anything left over, with the usage reply. `ask` and `assign` take free text, often pasted; it is never searched for options, and neither command takes `for everyone`. A mention inside free text is text: a task's owner is the mention directly after `assign`. To share an answer from `ask`, the requester reads it privately and posts it.
- **Times come from the messages, not the model.** Messages reach the model numbered (`[1]`, `[2]`, …), since models copy long message IDs unreliably. Where a reply dates an event or cites a message, the model returns the label; code maps it to the message's ID, checks it against the messages Vy fetched, drops any it doesn't know, and takes the time from the message itself. A link built the same way needs the principle II clarification (the amendment, below). Pasted text can carry its own `[3]`. Because a label maps only to a message Vy fetched, a forged label can't disclose anything the requester couldn't already see, but it can make an entry cite, and so take its time from, the wrong message. So each timeline entry shows the sender and time of the message it cites, taken by code, for the reader to check (and links to it once the amendment allows); the evaluation set includes pasted text with forged labels; and the spec may give labels a short random prefix per request (`[k7-3]`), which pasted text can't know.
- **Everything Vy reads is untrusted.** Messages and case fields (alert payloads, command lines, file names, URLs, hostnames) are written by attackers as often as by colleagues. They reach the model as delimited data, and every reply renders them as plain text with links defanged, whether or not a model produced it.
- **People decide who does what.** Vy records who was given a task, taking the owner from the mention in a person's own command; it never suggests or picks one. If the on-call roster gets an API, a read-only `@vy oncall` could come later, under the rules of case lookup.

**Commands:** `help`, `summarize`, `brief`, `report`, `indicators`, `assign`, `done`, `reopen`, `tasks`, `case`, `link`, `ask`, `watch`, `nudge` and `stop`, with `notes off`/`notes on` for missing-history notes, `settings` and `forget me` for preferences, plus `for everyone` and time windows. Each also has a plain-language form (Phase 1a, above). People type them in the middle of an incident, so the manifest's command menu lists the few that matter most in each scope, `@vy help` lists the rest, and a new verb is added only when an existing command can't take an option instead.

| Group | Features | Constitution | Also needs |
|---|---|---|---|
| A | Indicator list; incident brief (also for handovers); post-incident draft; task tracking: in group chats first, then in channels | Within 1.0.0 in group chats; channels need the principle I wording fix in the amendment (below) | Phase 1a (specs 002–008); for channels, the channel spike, that wording fix and `channel-support` |
| B | Case lookup and linking; a linked case's state in briefs | Case data is outside the content rules today: needs the case-data amendment (below) | A deployment's MCP with case read tools; a provider approved for case data (§4.1, §9); Vy installed in the SOC team, with the `team` scope and `TeamMember.Read.Group` in the manifest, which needs the principle I wording fix in the amendment (below) |
| C | Questions about the conversation, with links to the source messages | Principle II: the plan confirms its rules hold for a question-and-answer surface; the citation links need the clarification in the amendment (below) | Phase 1a |
| D | Opt-in proactive updates: case changes, stale tasks, scheduled briefs | Within 1.0.0 once group B's amendment is in; a post to the conversation follows the `for everyone` rule | Groups A and B |
| E | Writing outside the conversation: briefs or tasks to the case system, updates by email, indicator enrichment by external services | Not planned: each discloses conversation content outside it, which principle I forbids, so each needs its own amendment of a no-deviation rule | That amendment |

**Order.** In group chats, which Phase 1a already serves, group A needs no amendment, so it starts right after Phase 1a; channels wait for one wording fix in principle I (the amendment, below), which doesn't hold up the group-chat work. Channels bring a second set of permissions, a Graph API with no time filter, threads and three kinds of channel, so they come as an adapter behind the conversation interface (principle III) rather than ahead of every feature:
1. A channel spike, answering the open items under **Channels** below: half a day for standard channels, then private and shared channels.
2. The indicator list: no model, no amendment, and useful from the first day.
3. The incident brief and the post-incident draft, then task tracking, in group chats.
4. Channel support, then the same features in channels.

Group B depends on each deployment's case system and its owners (§9), so a deployment asks them early, alongside group A.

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
  - **Part 2, private and shared channels:** whether RSC reads of messages and of members work in private and in shared channels; whether the roster call returns such a channel's own members, with `tenantId` and `userRole`; and that their members see the whole history, as a member of a standard channel does (where not, the clamp applies as in chats). Testing a shared channel with an external member needs a second tenant with cross-tenant access enabled, so it is timeboxed on its own.

**Incident brief** (`@vy brief`, group A): a summary in a fixed format: impact, current status, timeline, decisions, open tasks and the next update time. The same output serves late joiners and shift changes, so there is no separate handover command. It runs on spec 004's pipeline with its own prompt. The timeline's times come from the messages (rules above), never from the model: in an incident record, a wrong time is the most damaging error. The open tasks come from task tracking and are rendered by code, not by the model. The next update time appears only when the conversation states one; the model never sets one. The evaluation set gains synthetic incident transcripts, with injection cases hidden in pasted alerts and log lines, and checks the time of every timeline entry. With group B, code appends a linked case's state after the model has run, while the person who linked it is still in the SOC team (§1), as it does the open tasks; the case passes through the model only if the provider's approval covers case data, and the brief says which happened.

**Post-incident report draft** (`@vy report`, group A): timeline, decisions and outstanding actions over the incident's whole window, with times taken from the messages. A report has to outlive a targeted message, which Teams deletes after 24 hours, and can be longer than one Teams message, so it goes to the requester's one-on-one chat with Vy by default, split across messages where needed. The requester, normally the incident lead, edits it and posts it; Vy never posts it itself.

**Indicator list** (`@vy indicators`, group A): candidate indicators (IP addresses, domains, URLs, file hashes and email addresses) in the window, found by code, with no model and no LLM provider.
- **Both forms are read.** Analysts paste indicators already defanged (`hxxp://`, `1.2.3[.]4`), so the extractor reads live and defanged forms and normalizes them before deduplicating.
- **False positives are expected.** File names look like domains (`report.md`, `config.py`) and version numbers like IP addresses, so domains are checked against the list of real top-level domains, and the output is labelled as candidates.
- Each is shown defanged, with a link to the first message that mentions it, built by code from that message's ID with no model involved. Hostnames follow a pattern set in configuration, since internal names have no fixed form. A long list is capped, with a count of the rest, within Teams' message size. Vy never looks an indicator up in an external service (group E).

**Task tracking** (group A): `@vy assign @Bob isolate host X`, `@vy done 3`, `@vy reopen 3`, `@vy tasks`, `@vy tasks @Bob`.
- **The conversation is the record.** A task's text stays in the message that assigned it. Redis keeps an index per conversation with no text in it: each task's number, the assigning message's ID, the assignee's and assigner's opaque IDs, its status and its times. That is metadata under principle IV, so no amendment is needed. Each entry expires a configurable time after its last change (30 days by default).
- **Vy's confirmation records the number.** Vy answers each assign command with a quoted reply to it in the conversation, "Task 3: Bob": the number and the owner's name only, which repeats nothing the command didn't already show. Being a quoted reply, the confirmation carries the assigning message's ID (`add_quoted_reply` in `microsoft-agents-hosting-msteams` 1.10.0). The order is: take the number, reserve the entry, post the confirmation, then fill the entry, so if the post fails, the assignment fails visibly.
- **What Graph returns is verified in the spec:** a quoted reply appears as a `messageReference` attachment holding the quoted `messageId`, and a `messagePreview` snippet of the assigning message, whose behaviour after an edit or a delete the spec checks too. That attachment has been reported missing from Graph before, and a channel thread reply points at the root post, so if Graph doesn't return the reference reliably, "Task 3" in the confirmation becomes a link to the assigning message, built by code from its ID, and a rebuild reads the ID from that link.
- **Numbers are not reused while a task is live.** With several pods, two assign commands at the same moment could both take "3", so each number comes from an atomic counter per conversation in Redis, whose expiry is renewed on every write to that conversation's index, so it outlives every entry. Before posting, Vy reserves the entry's key (`SET NX`); if the key exists, as it can after a Redis failover, it takes the next number. A post that fails leaves a gap, and its reservation is deleted, with a short expiry of its own in case the pod dies first, so it never shows in `@vy tasks`.
- **Vy answers every change.** `done` and `reopen` get a short reply in the conversation, as `assign` does: the number, the owner's name and the same reference to the assigning message ("Task 7 reopened: Bob"), and nothing else. So every live task has a post by Vy within the index lifetime.
- **Rebuilding:** a missing counter means "rebuild first", not "start at 1", because Vy can't tell a new conversation from lost state. Under a per-conversation lock, Vy reads back its own posts, identified by its app ID, which a user can't forge, over the index lifetime (30 days by default). It rebuilds each task from the latest of them and sets the counter to the highest number found. People's commands are not replayed: a command Vy never answered was never applied. With no post in that time, numbering starts at 1. An entry that expires in the normal way is not rebuilt.
- A deleted assigning message leaves a gap ("Task 3: message deleted"). What Graph returns for a deleted message, in a chat and in a channel, is checked in the spec.
- **Listing** shows each task's number, owner, status and age, and its text read from the assigning message at that moment. Since that text can change after the assignment, an edited message is marked as edited, with its time (`lastEditedDateTime`). In a group chat, a task assigned before the requester's visible history starts is listed without its text ("assigned before you joined").
- **Who:** the owner is the user ID of the mention directly after `assign`, not its display text. Any member may close or reopen a task, and the index records who did.
- **"What is Bob working on?"** is `@vy tasks @Bob`, for this conversation only: other conversations' tasks would disclose their content (principle I). A free-text form of the question belongs to group C.

**Case lookup and linking** (group B): `@vy case 4821`, `@vy link case 4821`, `@vy link case 4821 off`. The off form names the case, so it stays unambiguous however many cases a conversation may link, which the spec decides.
- Code parses the command, calls the MCP (§1), and renders a fixed set of fields: status, severity, owner, affected assets, and the triaged alerts (a count and the most severe few). No model is involved, and nothing is stored but the link.
- **What Vy calls:** only the case read tools named in `VY_CASE_TOOLS`. The names come from that setting, never from the server's tool list, and tool descriptions and results are untrusted input like any case field. An MCP server may also have write tools (closing, updating or commenting on cases): Vy never calls them (group E), and the server should refuse them to Vy's client, so that read-only is a permission and not only Vy's own allowlist (§9). Where the case system has no tool that finds a case by the reference people type, a deployment asks for one; listing many cases to show one is the fallback, settled in the spec.
- **Who can see a case:** a member of the SOC team asks, and Vy posts the case to the conversation, their choice as if they had pasted it. Vy still shows case data only in conversations whose members are all internal users of the tenant, checked on every request, and records every lookup as telemetry with opaque IDs (who, which case, which conversation), since the case system's own audit shows only Vy's service identity.
- **A link** is a Redis record from the conversation's ID to the case's ID and the ID of the person who set it: metadata that expires 30 days after that person set or renewed it. A brief asked for by someone else doesn't renew it.
- The hosts of `VY_CASE_MCP_URL` and `VY_CASE_TOKEN_URL` join the allowlist. The client secret goes only to the token endpoint, and the access token only to the MCP (constitution principle I). Access tokens are short-lived; Vy reuses each until close to expiry and keeps it in memory only, never in Redis or a log. Every call has a timeout.

**Questions about the conversation** (`@vy ask when was the firewall rule changed?`, group C): Vy fetches the window, clamped as a summary is, and passes it to the model as delimited, numbered data. The model answers with the labels of the messages it relied on, and code turns them into links (rules above); when the window doesn't hold the answer, the right reply is that it wasn't found. Nothing is indexed or embedded, because an index of content is stored content (principle IV). The reply is private by default. The feature has its own evaluation cases: answers that must cite the right message, questions whose answer isn't in the window, and injected text that tries to steer the answer.

**Proactive updates** (group D, opt-in per conversation, off by default): `@vy watch case 4821`, `@vy nudge after 4h`, `@vy brief every 2h`, `@vy stop`.
- **Case changes:** Vy polls each watched case through the MCP, which works in every delivery mode. The case list carries each case's last update time, and a case's timeline gives the old and new value of each change, so the note names what changed ("Case 4821: severity high → critical") without Vy keeping old values; Vy keeps only the last-seen update time. Only the fixed fields that lookup renders are named (status, severity, owner, new alerts); a comment or other free-text change is reported as "a comment was added", without its text. A poll calls as the service, like every case call. The spec sets Vy's own limits, since a case system may publish none: a cap on watched cases per conversation and a floor on the polling interval. A webhook would need an inbound endpoint that authenticates the case system (principle I), so it is considered only with HTTPS delivery.
- **Every post re-checks the members.** A case-change note is case data posted to the conversation, so the internal-members check, and the check that the person who set the watch is still in the SOC team, run at each post, not only when the watch was set. A failed check, or Vy's removal from the conversation, ends the watch.
- **Stale tasks:** a private note to the owner when a task has had no `@vy` update for the set time.
- **Scheduled briefs:** posted to the conversation under the `for everyone` rule. Each is an unattended LLM run, so their number is capped, and none runs when the conversation has had no new messages since the last.
- **Every schedule ends.** A case watch, a stale-task nudge and a scheduled brief each last at most 7 days (a watch ends sooner if its case closes), then stop and say so; the same command starts it again. What Vy keeps for one (the conversation reference, with its `serviceUrl` re-validated before use (§3), the schedule and a case's last-seen update time) is metadata that expires with it. One pod runs each tick, under a Redis lock. `@vy stop` ends every schedule in the conversation, and the off switch stops them all.

**The case-data amendment** (constitution 1.5.0, after the form-of-address amendment of Phase 1a), made before group B or C, or channel support, is specified:
- Case data, meaning anything read from the case system, joins chat and email content under the content rules: never persisted, cached or logged (principles IV and VI), and untrusted input rendered as plain text with links defanged whether or not a model touched it (principle II).
- Principle I gains a disclosure rule for it: case data may be shown in a conversation where Vy is installed and every member is an internal user of the tenant, at the request of a member of the SOC team (§1), or for a link or watch that such a member set while they remain one; and it is sent only to an LLM provider whose approval covers case data.
- Principle I: Vy's own posts MUST NOT be sent to an LLM provider. Today that is a preprocessing step (§3); as a rule, a case Vy posted can't reach a provider through the next summary. It also keeps Vy's summaries and briefs out of later ones, so there is no summary of a summary; the known limit is that `@vy ask` can't answer what Vy itself said.
- Principle I's least permission: Vy's client is granted the MCP's case read tools only, where the MCP can enforce that (§9); Vy's own allowlist of tool names is a second control, not the first. Case commands answer only the SOC team. The amendment names the premise it rests on (§1).
- Principle II: a link that code builds from a message the model cited by its label, after mapping the label to the message's ID and checking it against the messages Vy fetched, is not model output turned into a live link.
- Technology Constraints: case data through an MCP server. The client is the `mcp` package, justified under principle VII, or a minimal client of Vy's own over `httpx` for the few calls it makes; the case-lookup spec decides, and the amendment names it. OAuth 2.0 tokens over `httpx`; both mocked at the HTTP layer in unit tests.
- Principle II: the MCP's tools are called by code, never offered to a model. Tool names come from Vy's configuration, not from the server's tool list, and tool descriptions and results are untrusted input like any case field.
- Principle I's scope names chats only: RSC "scoped to the chats Vy is installed in", and dev and staging bots "only in designated test chats". Channels use RSC scoped to a team (§1, **Channels**), and dev bots need test teams, so both become chats and teams. The rule's intent is unchanged.
- Principle VII: the off switch makes Vy "decline every request", but watches, stale-task nudges and scheduled briefs post without anyone asking (group D). The switch also stops every schedule, as the plan already says. It rides in the same amendment so open specs and plans are re-checked once.

No rule can stop analysts pasting alerts, log lines and case details into an incident conversation, and in a SOC they do so all the time: chat content is case data in practice. So a deployment approves its provider for incident conversations including pasted alerts and case details, in those words (§4.1), not for chat content alone.

### Phase 1b: late joiners

The missing-history nudge answers a gap: a member added to a chat without its history gets summaries only from the moment they joined (§10), because Teams hides the earlier messages from them on purpose. The person who added them chose that, so Vy never overrides it on the newcomer's own request.

| Feature | What it does | Constitution |
|---|---|---|
| **Missing-history nudge** (small) | When someone is added without history, Vy sends the person who added them a private note, at the moment the fix is cheapest | Within principle I: a private note to a current member, with no chat content |

**Missing-history nudge:**
- **The note:** "Alice was added without chat history, so Vy can only summarize from now for them. If they need the background, remove them from the chat, then add them again and choose to include chat history." For partial history it names the date ("from 3 Dec"). It names the new members and nothing from the conversation.
- **Trigger and data:** the members-added update the bot receives, or the "members added" system event in the chat's messages in Graph, tells Vy who added whom. The history date comes from the member list (`conversationMember`), which holds each member's *effective* visible history; Microsoft notes it can differ from the event's value. Where Vy can't tell who added them, it sends nothing.
- **Only when the adder could have shared more:** a newcomer's effective history is limited by the adder's own. If the newcomer already sees everything the adder can, Vy sends nothing, since re-adding them wouldn't help.
- **Delivery:** private, like summaries: a targeted message to the person who added them, or their one-on-one chat with Vy. If neither is available, Vy sends nothing rather than posting in the chat.
- **Limits:** one note per add action, listing everyone added in it; none when the newcomers got full history, when Vy itself is added, or in meeting chats. A person can turn the notes off for themselves (`notes off` in their one-on-one chat with Vy, `notes on` to undo it); the opt-out lapses after 90 days and is renewed each time it suppresses a note, because every shared-state record must expire (constitution principle IV). It is expiring metadata, not one of the preferences of Phase 1a. Telemetry records counts with opaque IDs only (constitution principle VI).

**Shared catch-ups** were considered and dropped (10 Dec 2026): a newcomer, or any other member, asks Vy for their own summary.

## 2. Decisions so far

| Topic | Decision | Why |
|---|---|---|
| Agent framework | Microsoft 365 Agents SDK for Python | Vy must serve more than Teams: web chat, possibly Slack, and email, through Azure Bot Service's channels, so the Teams-only Teams SDK is ruled out; socket mode therefore needs a custom host (§6). Confirmed on 18 Dec 2026 |
| Language | Python 3.12, managed with `uv` | GA Agents SDK support; mature SDKs for every planned LLM provider |
| Web framework | FastAPI (served by `uvicorn`) with the Agents SDK's `microsoft-agents-hosting-fastapi` | Official Agents SDK host (released together with the aiohttp host, same shared request pipeline and JWT middleware); Pydantic-native; room for health and admin endpoints |
| LLM | Phase 1a: one OpenAI-compatible client (the `openai` SDK) for OpenAI, LiteLLM, OpenRouter and Ollama, with a per-profile choice of Chat Completions or the Responses API (always stateless). Anthropic, on its native SDK, in a later phase | All four speak the OpenAI APIs, and the `openai` SDK supports both natively, so no framework layer is needed for one stateless call; the summarizer stays independent of any one provider (§4.1). The interpreter uses the same client, with structured output (§1) |
| Chat history | Fetched on demand from Microsoft Graph (`GET /chats/{id}/messages`) with the RSC permission `ChatMessage.Read.Chat` | No chat data stored; includes messages from before Vy joined |
| Hosting | Kubernetes | The cluster has outbound internet access; inbound access depends on the delivery option (§5) |
| Shared state | Redis: metadata (activity IDs for deduplication, rate-limit counters, per-requester locks, in-flight summary records) and people's and conversations' preferences, all with TTLs; persistence on | Vy runs 2–4 pods, so guard rails, deduplication and recovery from a dead pod must be shared; no chat content is stored; preferences survive a restart, and losing them costs only a question (§1) |
| Summary delivery | **Private to the requester:** a targeted message in the group chat that only the requester sees, with the requester's one-on-one chat with Vy as the fallback (§3) | The window is clamped to the requester's own visible history, so nobody gets a shortened summary or a refusal because of another member. The Agents SDK sends targeted messages (`send_targeted_activity` in `microsoft-agents-hosting-msteams` 1.10.0), with the one-on-one chat as the fallback |
| Message delivery | **Both paths, chosen per deployment** with `VY_DELIVERY=http|socket`: an **HTTPS endpoint** (Option A) where a deployment allows a filtered inbound endpoint, **Teams socket mode** (Option C) where it doesn't, if the spike (§6) passes. The relay in Azure (Option B) is kept for other channels and email, and as Teams' fallback if the spike fails (§5, §8) | Many SOCs forbid inbound traffic, so Vy can't require it. HTTPS is GA, Microsoft's recommendation for production, and serves every channel; socket mode is a Teams-only public preview that needs no inbound access |
| Requests | Commands and plain language, in Vietnamese and English; the model maps a request only to one of a fixed set of intents, code checks the arguments, and anything public or stateful is confirmed before it runs (§1) | People use their own words, and code still makes every decision (18 Dec 2026, constitution 1.3.0) |
| Persona and preferences | "Em Vy", with a persona file per deployment; introductions when added to a conversation or first written to; small talk in the one-on-one chat; Vy's own lines from templates, and content prompts that receive only the output language; preferences per person and per conversation, which expire (§1) | Vy talks to people in their language and their tone, and a tone can't change what a summary says (18 Dec 2026) |
| Development process | Spec-Kit, one spec per feature (§7) | Specs, plans and tasks are reviewed before code |
| Phase 1b scope | The SOC incident features, in groups A to E (§1) | What SOC teams need in incident conversations (10 Dec 2026) |
| Conversations (Phase 1b) | Group chats and channels of every kind | Incidents run in both; whatever Vy posts, and all case data, needs internal members only (§1) |
| Case data | An MCP server in front of the SOC's case system, called as a service; case commands only for the members of a designated SOC team (§1) | Any case system can sit behind an MCP server; every address, credential and tool name is a deployment setting |
| Reference production LLM | LiteLLM, in front of whatever models a deployment chooses; any other preset can be tested end to end on demand (§4.1) | One gateway preset covers self-hosted and cloud models alike, and each deployment decides where content goes |
| Task tracking | The conversation is the record; Redis holds an index of IDs and statuses that expires | Vy doesn't depend on a case system that tracks tasks, and principle IV forbids storing their text (§1) |

## 3. Architecture

```
                     Microsoft cloud                                    Kubernetes cluster
┌──────────────────────────────────────────────┐            ┌────────────────────────────────────┐
│ Teams ─┬─► Azure Bot Service                 │            │ Vy (FastAPI + Agents SDK, 2+ pods) │
│        │   (HTTPS mode; all channels) ───────┼── HTTPS ──►│  ├─ HTTP: POST /api/messages       │
│        │                                     │   inbound  │  │                                 │
│        └─► Teams ACS                         │            │  ├─ socket: one WebSocket per      │
│            (socket mode)             ◄───────┼─── WSS ────┤  │   region (amer, emea, apac)     │
│             activities flow back down ───────┼───────────►│  │                                 │
│                                              │            │  ├─ interpreter, summaries         │
│ Bot Connector (replies, serviceUrl) ◄────────┼── HTTPS ───┤  ├─ LLMProvider interface          │
│ Microsoft Graph (chat history)      ◄────────┼── HTTPS ───┤  └─ Redis: metadata, preferences   │
└──────────────────────────────────────────────┘            └─────────────────┬──────────────────┘
                                                                              │ HTTPS outbound
                                                                              ▼
                                                                        LLM provider
```

Option B, kept for other channels and as Teams' fallback if the socket-mode spike fails, adds a third path that the diagram above doesn't show:

```
Azure Bot Service ── HTTPS ──► relay in the deployment's Azure ◄── outbound (pull or relay link) ── Vy pods
                               (queue, or request/response relay)
```

Vy runs in one delivery mode at a time, chosen with `VY_DELIVERY=http|socket`; the handlers are the same in both. HTTPS mode is the default, as Microsoft recommends for production. Socket mode serves deployments that forbid inbound traffic, if the spike (§6) passes. `relay` is added with Option B (§5).

- **HTTPS mode** (Microsoft's recommendation for production): Azure Bot Service sends each message as an HTTPS POST to `/api/messages`. It needs a public, inbound endpoint (§5, option A) and serves every channel, including web chat and email later.
- **Socket mode** (subject to the spike; public preview, Teams only): each Vy pod opens one outbound WebSocket per region (amer, emea, apac) to Teams' Agent Communication Service (ACS), and Teams messages come back down those sockets. No inbound access is needed.
- **Relay mode** (Option B, for other channels later; all channels): Azure Bot Service posts to a receiver in the deployment's Azure subscription, and Vy fetches each message over an outbound connection (§5). No inbound access to the deployment's network is needed.

In every mode, replies, Graph calls and LLM calls are outbound HTTPS.

Flow of one request:

1. A user posts `@vy summarize the last 2 days`, or `@vy tóm tắt giúp anh 2 ngày qua`, in a group chat.
2. The activity reaches Vy: as an HTTPS POST from Azure Bot Service (HTTPS mode), or as an envelope on a socket Vy opened to ACS (socket mode).
3. Vy acknowledges at once (an HTTP response, or a reply frame on the socket) and posts a short "Working on it…" message that only the requester sees (private delivery, below), in the requester's language. Microsoft's documentation says streaming works in one-on-one chats only; recheck this when spec 004 starts.
4. If the message isn't a command, Vy interprets it (§1). Here it maps to a private summary over two days, which runs at once, and its reply begins with `summarize last 2 days`; a request that would post for everyone gets the equivalent command back instead, and stops here.
5. In a background task, Vy fetches chat messages from Graph (paged, filtered by time) and cleans them up: HTML to text, system messages and Vy's own messages dropped, mentions resolved, attachments shown as placeholders. The window never starts before the requester's own `visibleHistoryStartDateTime`, because the requester is the summary's only recipient (§10).
6. Vy builds a transcript and summarizes it through the configured LLM provider, passing the transcript as delimited data, never as instructions (§10). If the transcript is too long, Vy summarizes it in chunks, then combines the chunk summaries.
7. Vy replaces the "Working on it…" message with the summary (or an error), privately, in the requester's language, over outbound HTTPS to the activity's `serviceUrl` in every mode: key points, decisions, action items with owners, open questions, rendered as plain text with links defanged and labelled as AI-generated.

**Private delivery.** Every summary goes to the person who asked, never to the whole chat:
- **Targeted message (default):** Vy replies inside the group chat with a message only the requester sees ("Only you can see this message"), which Teams deletes from clients after 24 hours. Any agent may send one; no opt-in is needed (the manifest's `supportsTargetedMessages` opt-in is only for *receiving* them). The bot can edit or delete a targeted message but can't change who sees it. The Agents SDK sends one with `TeamsTurnContext.send_targeted_activity` (`microsoft-agents-hosting-msteams` 1.10.0, the version `uv.lock` pins), and its connector adds `isTargetedActivity=true` to the request itself.
- **Privacy hangs on one entity.** The connector marks a send as targeted only when the activity's channel is Teams and its `entities` include the `activityTreatment` entity with treatment `targeted`; otherwise the same call is an ordinary public message. So Vy always sends through `send_targeted_activity`, appends to `entities` and never replaces them (the AI-generated label is an entity too), and a test asserts `isTargetedActivity=true` on the wire for every placeholder, summary and nudge.
- **What spec 004 verifies in Teams:**
  - Editing a targeted message. The SDK's `update_activity` is a plain `PUT` with no targeted parameter; if Teams rejects it, the summary is sent as a second targeted message and the placeholder is deleted.
  - Sending one outside the original turn: from the background task, and from the sweep on another instance. Microsoft shows the proactive case only in C#.
  - That a second member of the test chat can't see it, in the Teams client and when listing the chat's messages through Graph with their own account.
  - That the requester sees it on the mobile client.
  - That the feedback buttons and the AI-generated label show on it.
- **One-on-one fallback:** where a targeted message can't be sent (a send fails, or a check above fails), Vy sends the summary to the requester's personal chat with Vy, as Microsoft's documentation also suggests. Vy is pre-installed in the personal scope for its users through the Teams admin's app setup policy (spec 002), because Vy doesn't install itself for users, which would need another permission (constitution principle I). If neither works, Vy tells the requester in a short notice with no content and sends nothing; it never posts the summary in the chat (constitution principle I).
- A summary shared with the whole chat, clamped to what every member can see, comes in Phase 1b as an explicit command (`@vy summarize for everyone`), under the `for everyone` rule (§1).

"Working on it…" appears within 3 seconds for 95% of requests (project target, 10 Dec 2026), measured from the user's message: Vy times its own part, from receiving the activity to sending the placeholder, and the spike measures the part before it (§6, question 8). Interpretation comes after the placeholder, so it doesn't count toward the target. Acknowledging first and replying later is required: Bot Service waits about 15 s for an answer, and in socket mode the reply frame must arrive within the envelope's `deadlineMs` (25 s today).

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
| Relay mode (Option B, for other channels later) | Either a queue (an Azure Functions or App Service receiver, Azure Service Bus, the `azure-servicebus` client over AMQP on port 443, and a Vy-owned queue adapter), or a request/response relay that replays each request to Vy's own `/api/messages` (for example Azure Relay Hybrid Connections); its spec picks one (§5) |
| Socket mode (subject to the spike) | Transport ported from Microsoft's MIT-licensed `microsoft/teams.py` (`socket_mode/`, which depends on `websockets`, `httpx2` and `pydantic`), plus a Vy-owned adapter (§6) |
| Graph | `httpx` with MSAL client-credentials tokens (app-only, RSC) |
| LLM | The `openai` SDK (`AsyncOpenAI`) for every OpenAI-compatible provider, behind Vy's `LLMProvider` interface (§4.1); the `anthropic` SDK later; `tiktoken` for token budgeting, with a safety margin for non-OpenAI models, and its encoding files baked into the image (`TIKTOKEN_CACHE_DIR`), because it otherwise downloads them on first use; structured output for the interpreter (§1) |
| Config and secrets | `pydantic-settings`; secrets from Kubernetes Secrets or the cluster's secret manager |
| Case data (Phase 1b) | An MCP client (the `mcp` package or a minimal client of Vy's own over `httpx`, decided in the case-lookup spec) over streamable HTTP to the case read tools; OAuth 2.0 tokens (client-credentials grant) over `httpx`; every address, credential and tool name from the `VY_CASE_*` settings (§1) |
| Shared state | Redis (with TTLs, persistence on): deduplication, rate limits, per-requester locks, in-flight summary records, preferences (§1) |
| Persona | A text file per deployment (`VY_PERSONA_FILE`), with a generic default in the repository (§1) |
| Observability | `structlog` and OpenTelemetry; metadata only, never message content |
| Tests and code quality | `pytest`, `pytest-asyncio`, `respx`; `ruff` (lint and format), `pyright` (types) |
| Packaging and deployment | Docker image, Kubernetes manifests (Deployment with a termination grace period longer than the summary timeout, Service, NetworkPolicy, PodDisruptionBudget), Redis |
| Identity | Single-tenant Entra app registration and bot registration; separate registrations for dev, staging and production |
| Dev tooling | Spec-Kit (`specify` CLI) with Claude Code; Microsoft 365 Agents Toolkit for app packaging; socket mode against a developer's own dev bot, and the Microsoft 365 Agents Playground, for local work (§6); Teams CLI (`@microsoft/teams.cli` 3.1.0 or later) to create socket-mode bots and switch a bot's delivery mode |

### 4.1 LLM providers

The summarizer talks to one small interface, `LLMProvider` (for example `complete(messages, *, max_tokens) -> text` plus a token-count helper), never to a vendor client directly. Behind it sits the vendor's own SDK, with no framework layer: for one stateless call, a framework adds a dependency without adding capability. LangChain or another framework can come later if a feature needs tools or agents.

**Phase 1a: one client for the OpenAI-compatible providers.** OpenAI, LiteLLM, OpenRouter and Ollama share **one client**: the `openai` SDK's `AsyncOpenAI(base_url=..., api_key=...)`, wrapped in one `OpenAICompatibleProvider`. Each provider is a **preset** of defaults on that client, not a separate adapter. `VY_OPENAI_API` picks the call: `client.chat.completions.create(...)` or `client.responses.create(...)`. The provider turns either response into plain text, so the summarizer never knows which one ran.

Configuration:

```
VY_LLM_PROVIDER = openai | litellm | openrouter | ollama      # anthropic in a later phase
VY_MODEL        = <model id as that provider names it>
VY_LLM_BASE_URL = <required for litellm; the preset's default otherwise>
VY_LLM_API_KEY  = <optional for ollama>
VY_OPENAI_API   = chat | responses                            # the preset's default otherwise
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
5. **Provider check, never a gate:** at startup, and whenever the provider settings change, Vy sends a tiny **two-turn** request with the chosen API. A failure doesn't stop the pod or fail readiness, since an LLM outage during a deploy would otherwise crash-loop the pods and, in socket mode, drop Teams messages. It is reported as a degraded health status, a metric and a log line (suggesting `VY_OPENAI_API=chat` when only the first turn worked), and requests get a clear "the model is unavailable" reply.
6. **Tests, in two tiers:** every preset is tested under both APIs against a local stub serving `/v1/chat/completions` and `/v1/responses`. The stub is strict, so it tests the request Vy sends rather than accepting anything: it rejects unknown fields, rejects `store: true` and `previous_response_id` for the OpenRouter and Ollama profiles, and checks each preset's token-limit field. LiteLLM, the reference production preset, is also tested end to end in the project's test environment. The same end-to-end suite runs on demand against any provider a deployment configures, with its credentials from the environment and never in CI, so a deployment can try OpenAI, OpenRouter or Ollama before it chooses.
7. **An evaluation set per prompt and per language:** summaries, briefs, reports, questions, the interpreter and small talk each have their own, with prompt-injection cases, in Vietnamese and English (constitution principle II, from 1.3.0). The end-to-end suite runs them against the deployment's model, so a deployment learns whether its model handles Vietnamese, the forms of address and the interpreter's structured output before it enables it.

**Later phase: Anthropic.** A second `LLMProvider` on the official `anthropic` SDK, not an OpenAI-compatible shim, so Claude-specific features (adaptive thinking, effort, refusal handling, and prompt caching where the provider's approval covers it, per constitution principle IV) stay available.

**Approved providers:** constitution principle I requires every provider that receives real content to be approved before it is enabled, and listed with its approver, date, models and retention terms; principle II wants a change of production model or provider to record its prompt-injection evaluation beside that entry. Vy is open source and runs in many deployments, so each deployment keeps that list in its own deployment record (§9), not in this repository: constitution 1.2.0 puts the rule there, and the table below is the format, also in `docs/deployment-record.example.md`. A preset is not a provider: a gateway (LiteLLM, OpenRouter), or `openai` with a `base_url`, is listed with what it routes to. Retention terms are recorded as the provider publishes them on the date of approval, with the link; for OpenRouter, with the account's data-policy setting. "Approved for" says what is really sent: Vy can be added to any conversation in the tenant, and in incident conversations analysts paste alerts, log lines and case details, so the approval names them (§1). From Phase 1a's second release a provider also receives every request typed to Vy and every message in a one-on-one chat, and with email summaries, people's mail, including external senders' messages and attachments (§8); the approval names those too. If those conversations can carry customers' data, the approval also checks that the customers' contracts allow the provider as a sub-processor.

| Provider (and, for a gateway, what it routes to) | Models | Approved for | Retention terms | Approver | Date | Injection evaluation |
|---|---|---|---|---|---|---|
| *e.g. LiteLLM, routing to the deployment's models* | *the model IDs* | *Requests to Vy and one-on-one messages; any conversation Vy is added to, including incident conversations with pasted alerts, log lines and case details; case data* | *as published on the date of approval, with the link* | *name or role* | *date* | *the evaluation set's result* |

**Data policy:** sending chat content to a cloud provider is a decision per provider (§10). Ollama, or a LiteLLM proxy in front of self-hosted models, keeps it inside the deployment's own network.

## 5. Message delivery options

Microsoft delivers every message to the bot; the bot can't poll for messages. Vy therefore needs a delivery path. All of these options use the same application code. Only the delivery layer changes.

| Option | Inbound exposure on the deployment's network | Channels covered | Status |
|---|---|---|---|
| A. HTTPS endpoint: public DNS and TLS at the network edge (DMZ, WAF or ingress), an IP filter for `AzureBotService` ranges, then Vy | Yes, filtered to Microsoft IPs and authenticated by JWT | All (Teams, web chat, email, others) | GA; **Microsoft's recommendation for production** |
| B. Relay in Azure: a receiver in the deployment's Azure subscription that holds requests in a queue Vy pulls from, or replays them to Vy over a link Vy opens (a request/response relay) | None | All | GA building blocks; a small Azure footprint; kept for other channels, and as Teams' fallback if socket mode fails its spike |
| C. Teams socket mode: Vy opens outbound WebSockets (one per region) to Teams' Agent Communication Service | None | **Teams only** | Public preview, recommended by Microsoft for development and testing; custom host built from the Teams SDK source (§6), because Microsoft's socket-mode client exists only in the Teams SDK |

**Decision (10 Dec 2026):** Vy supports **both Option A and Option C**, chosen per deployment with `VY_DELIVERY`: Option A wherever a deployment's network policy allows a filtered inbound endpoint (GA, Microsoft's recommendation for production, every channel), Option C where it doesn't, if the spike (§6) passes. Microsoft describes socket mode as meant for development and testing during the preview, so a deployment that runs it in production accepts that risk explicitly (§9). **Option B is kept as the future path for other channels and email**, which socket mode can't serve (§8), and as Teams' fallback if the spike fails.

Option B, when it comes for other channels, needs these settled in its own spec (§7):
- **Queue or request/response relay.** A relay that replays each HTTP request to Vy's stock `/api/messages` keeps the SDK host and its JWT middleware unchanged and answers invoke activities directly, so it may be the simpler Option B. Whether Microsoft supports it for Teams traffic is part of the evaluation.
- **A queue needs its own host.** Activities pulled from a queue don't come through the SDK's HTTP pipeline, so Vy feeds them to the Agents SDK itself, like the socket adapter in §6.
- **Invoke activities.** A queue can't return an immediate answer, so card actions and sign-in or token exchange must be answered by the receiver itself. @mentions aren't affected, since they are acknowledged and answered proactively. Phase 1a is affected through the feedback buttons, which reach the bot as invoke activities that need an immediate empty answer (§9): its spec must say whether the receiver answers them itself and queues the payload, whether Option B uses the request/response relay, or whether ratings are collected another way.
- **Token checks end to end.** The receiver forwards the `Authorization` header and the body unchanged, and Vy validates the Bot Service token itself; the receiver alone isn't trusted. A token can expire while its message waits in a queue, so Vy checks signature, issuer and audience as usual, and accepts an expired token only if it was still valid at the time the broker enqueued the message (a timestamp the broker sets, not the sender) and the message is younger than the queue's maximum age (a few minutes). Other messages are dropped and counted in a metric. This is custom token-validation code in a security-sensitive place, so the `relay-delivery` spec flags it for security review. A request/response relay needs no such rule, which counts in its favour.

What socket mode means in production, from Microsoft's documentation:
- Messages aren't queued or retried. If no socket is connected in a region, messages from that region are lost, so keep at least two pods connected at all times.
- At most 4 open sockets per bot per region, so at most 4 connected pods, **including surge during rollouts** (replicas plus `maxSurge` must stay at 4 or fewer). A pod over the limit gets `429 Too Many Requests` when it connects.
- Each activity goes to one socket only, may arrive twice, and isn't ordered.
- Only newly created bots can use it, and bots published to the Teams Store can't.

Key constraint: **web chat, Slack, Outlook and every other non-Teams channel deliver through Azure Bot Service to an HTTPS endpoint.** Socket mode can't cover them. So before any of them, Vy needs Option A or B in any case.

## 6. Socket-mode spike (timeboxed)

**Status (18 Dec 2026):** stage 1 is done, and both its questions pass: socket mode is enabled for the project's test tenant and a new bot, and group-chat messages arrive over the socket, with RSC honoured, also without a mention. The research note (`specs/001-socket-mode-spike/research.md`) has the numbers, and the findings that change how Vy is built. Next: a rolling restart with two replicas (question 5), then stage 2.

**Why a custom socket mode:** Microsoft currently supports socket mode only in the **Teams SDK** (version 2.2.1 or later, for TypeScript, Python and .NET). The **Microsoft 365 Agents SDK**, which Vy uses so it can serve more channels than Teams, has no socket mode. So Vy builds its own socket-mode host from the Teams SDK's MIT-licensed Python source (`microsoft/teams.py`):
- The transport is copied as it is. It doesn't depend on the Teams SDK: SignalR framing, connecting, one socket per region, reconnects.
- The one Teams SDK-specific file, `adapter.py`, is replaced by a Vy adapter that passes each message to the Agents SDK.

Microsoft documents the wire protocol so it can be implemented outside its SDKs, but it doesn't support custom clients. If socket mode lands in the Agents SDK later, Vy switches to it and deletes the copied code.

**Precondition:** a deployment that allows inbound traffic uses Option A and needs none of this. Many SOCs forbid inbound traffic, so the full spike runs.

**Local development** (10 Dec 2026): no dev tunnels, which would open a laptop to inbound traffic. Each developer runs Vy locally in socket mode against their own dev bot registration, outbound only, with authentication and the tenant check on, in test conversations only (§10), if the spike passes; on a no-go, local work has only the Agents Playground until a delivery path exists. The Microsoft 365 Agents Playground, which runs with no bot credentials and so may skip authentication (constitution principle I), remains for work that needs no Teams.

**Goal:** prove or disprove that Vy, built on the Agents SDK, can receive Teams group-chat messages over socket mode in a real tenant. Also measure what running it would take.

**Timebox:** 5 working days. The result is a one-page research note with a go/no-go recommendation. It is not production code.

**Stage 1: cheap checks first (about a day, before porting anything):**
- Create a new dev bot in socket mode (`teams app create --messaging-mode socket`, Teams CLI 3.1.0 or later), because socket mode is only available for newly created bots.
- Run the **unmodified Teams SDK for Python** (`microsoft-teams-apps` 2.2.1 or later, with `App(socket_mode=True)`) against it, and answer questions 1 and 2 below. If either fails, stop: the port is not needed.
- On day 1, ask Microsoft question 3. Microsoft's setup documentation says the delivery mode is a setting on the bot registration, and that with socket mode on, Teams activities arrive only over sockets, not at the messaging endpoint. It doesn't say what happens to other channels.

**Stage 2: the custom host (the rest of the timebox).** It runs if questions 1 and 2 pass; otherwise the spike ends after stage 1 with a no-go (exit criteria below).
- Port the transport-only modules of `microsoft/teams.py` `packages/apps/src/microsoft_teams/apps/socket_mode/` (`signalr.py`, `negotiate.py`, `connection.py`, `geo_socket.py`, `transport.py`, `types.py`, `envelope.py`, about 2,100 lines, MIT) into `vy/delivery/socket_mode/`. Keep Microsoft's copyright notice and pin the source commit (upstream last changed on 2026-12-08, `9ecc2c9`).
- Write a Vy-owned adapter (about 150 lines) to replace `adapter.py`. For each envelope it validates `payload` into an Agents SDK `Activity` and builds a `ClaimsIdentity` (`aud`/`appid` = bot app ID, `serviceurl` from the activity). It then calls `adapter.process_activity(claims, activity, agent.on_turn)` and returns the reply frame: 200 to acknowledge, the invoke status and body for invokes, 500 on error.
- Get the token with `MsalAuth.get_access_token("https://api.botframework.com", ...)`, the same scope the SDK already uses for outbound calls.
- Choose the delivery mode with `VY_DELIVERY=http|socket`. Handlers are identical in every mode.
- Handle envelopes concurrently and answer each within its `deadlineMs`; build summaries in the background as in HTTPS mode.

**Questions the spike must answer:**
1. Is socket mode enabled for the project's test tenant and a new bot? (A 403 "not enabled" means no.) Each deployment checks its own tenant too (§9).
2. Are group-chat @mentions delivered over the socket, with RSC permissions honoured?
3. Can the same bot registration use socket mode for Teams and HTTPS for other channels (web chat, email)? A Teams-managed registration (Teams CLI) may offer no other channel, in which case an Azure bot registration is needed. And can a socket-mode bot be installed from the organization's app catalog (the Teams Store isn't supported)?
4. Does the Agents SDK reply path (proactive messages through `serviceUrl`) work unchanged with socket-delivered activities?
5. How does it behave across reconnects: rolling restarts with 2 replicas, socket replacement before the 60-minute token expiry, network drops, a region that fails to connect, a pod that gets a 429 during a rollout (does it retry cleanly)? Are messages lost, and how often?
6. What hardening is needed: host allowlists for `*.botapi.skype.com`, `*.service.signalr.net` and `serviceUrl` (`OutboundHostValidator`), deduplication on activity `id`, socket-health metrics and alerts per region?
7. Does Teams single sign-on work for a socket-mode bot: the sign-in card, the `signin/tokenExchange` invoke arriving over the socket, and fetching a user's token from Teams' token service? Microsoft notes that socket mode has no HTTP routes for sign-in callbacks. A pass covers the Teams half only: the SOC's identity provider must also accept the person's Entra identity, by federation or token exchange (§9). Single sign-on also needs an OAuth connection on the bot registration; whether a Teams-managed registration (Teams CLI) supports one, or an Azure-managed one is needed, is checked on day 1. Case lookup calls the MCP as a service for now, so this matters for it only if it later calls as the person asking (§1). Email summaries need it in any case, to read a person's mailbox as that person (§8).
8. What does the socket carry under load: the delay from a message being sent in Teams to its arrival on the socket, the rate at which activities arrive when Vy is in a busy team (every channel's messages), whether the 25-second reply deadline holds then, and any throttling Teams applies per socket? The 3-second target (§3) is measured from the user's message to the placeholder, so both parts count.

**Exit criteria:**
- **Go (the project supports socket mode):** questions 2 and 4 pass in the project's test tenant, the reconnect behaviour of question 5 loses no message in an orderly rollout, and question 8 is answered with numbers: the delay to the socket, and the message rate at which the 3-second target and the reply deadline still held. The research note publishes them.
- **A deployment's own go** is in its checklist (§9): socket mode is enabled in its tenant, its expected message rate is within the published numbers, and its infrastructure and security teams accept a preview in production.
- **No-go:** question 2 or 4 fails, or question 5 loses messages in an orderly rollout. Teams then has no delivery path where inbound traffic is forbidden: Option B (§5) is brought forward for Teams, or the deployment reopens its inbound question. Either costs the Phase 1a date, and the research note says by how much. If question 1 fails, the spike is blocked, not failed: it moves to a tenant where socket mode is enabled.
- If question 3 shows that one bot registration can't mix socket mode (Teams) and HTTPS (web chat, email), that is a finding, not a no-go: a second bot registration for the other channels is a workable fallback, at the cost of two app identities.

**Deliverables:** a one-page research note in `specs/001-socket-mode-spike/research.md`, a throwaway prototype in `spikes/` (never merged into `main`), and a decision record added to this plan. The prototype is on `dev` only while the spike runs, so that it can be built and deployed for testing. It is removed from `dev` when the spike ends, and before `dev` merges into `main`.

## 7. Development process: Spec-Kit

Vy is built spec-first with [GitHub Spec-Kit](https://github.com/github/spec-kit), using its Claude Code integration.

**Setup (once):**

```bash
uv tool install specify-cli
specify init --here --force --non-interactive --integration claude --extension git
```

Done with Spec Kit 1.5.0. The git extension creates the numbered feature branch when a spec is created; its automatic commits are off.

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

The full routine (branch recreation after each squash merge, commit messages, quality gates, and a worked example) is in [docs/spec-kit-workflow.md](docs/spec-kit-workflow.md), the backbone every feature follows.

**Feature backlog** (spec order):

| # | Spec | Summary |
|---|---|---|
| 001 | `socket-mode-spike` | Timeboxed spike from §6: a one-page research note and a go/no-go for socket mode |
| — | `relay-delivery` (conditional) | For other channels or email (§8), or brought forward for Teams if the socket-mode spike fails: the receiver in Azure, the queue or request/response relay, Vy's relay host, end-to-end token checks (flagged for security review), and a justification of the queue's short retention under constitution principle IV; numbered when written |
| 002 | `bot-foundation` | FastAPI app with the Agents SDK, config, delivery abstraction (`http`/`socket`), command routing that later Teams features plug into, Redis for deduplication on activity `id`, graceful shutdown on `SIGTERM`, health endpoint, logging, a `Settings` class with `.env.example`, a tenant check, the decline-everything switch, local unauthenticated testing only on loopback, an automated import check for the core's boundary, Teams app manifest with the `personal` scope (pre-installed for the deployment's users through the Teams admin's app setup policy, for the one-on-one fallback) and the RSC permissions `ChatMessage.Read.Chat` and `ChatMember.Read.Chat` (plus whatever meeting-chat detection needs, decided here), dev bot registration; a guard, on unless `VY_ENVIRONMENT=production`, that accepts activities only from the conversations and teams listed in `VY_ALLOWED_CONVERSATIONS` and refuses to start when the list is empty (§10); a handler whose first step drops every message that doesn't mention Vy (by its mention entity, not its text; in the one-on-one chat every message is a command), before parsing, deduplication or logging, because the RSC permissions deliver every message (§1); Vy's own `Dockerfile`, with the CI job that builds, runs and scans the image; ends with a **walking skeleton** in staging, deployed from that image: an echo bot through the real delivery path that also lists the test chat's messages and members through Graph (app-only token with RSC), logging counts only, and records which messages Teams really delivers |
| 003 | `llm-providers` | `LLMProvider` interface; one OpenAI-compatible client (`openai` SDK) with presets for OpenAI, LiteLLM, OpenRouter and Ollama; Chat Completions or Responses API per profile (stateless); per-model limits; a provider check that reports but never gates; stub tests for every preset over both APIs; end-to-end tests for LiteLLM, and the same suite runnable on demand against any configured provider (§4.1) |
| 004 | `chat-summary` | @mention handler, "Working on it…" message replaced by the result, hard timeout, in-flight records in Redis swept by any pod, private delivery (targeted message, one-on-one fallback), Graph history fetch clamped to the requester's own visible history (saying so when the window is shortened, and telling a member added without history how to get it), meeting-chat detection, preprocessing, prompt-injection handling (§10), summarization through `LLMProvider` with chunking, answering in `VY_DEFAULT_LANGUAGE`; an **evaluation set** of synthetic transcripts in Vietnamese and English with expected key points, decisions and action-item owners, including injection cases; the content canary test (constitution principle VI), which also pushes the marker through a message not addressed to Vy |
| 005 | `commands` | Time windows (`last 3 days`), last N messages (within the same visibility clamp), `help`, default scope, guard rails shared through Redis (caps, rate limit, one summary per requester at a time); Vy's own lines as templates in Vietnamese and English, in `VY_DEFAULT_LANGUAGE`; an unknown or mistyped command answered with the nearest command and its usage (§1) |
| 006 | `deployment` | Production hardening of the walking skeleton from spec 002: `tiktoken` encodings baked into the image, Kubernetes manifests, Redis, secrets, CI, both delivery paths (HTTPS ingress, or socket mode with at least 2 and at most 4 connected pods including rollout surge, with an explicit strategy such as 3 replicas with `maxSurge: 1`, or 4 replicas with `maxSurge: 0` and `maxUnavailable: 1`), production bot, observability; Redis with persistence on and its volume not backed up, ready for preferences (§1) |
| 007 | `plain-language` | Requests in plain language, in Vietnamese and English (§1): the interpreter, its fixed set of intents with `confirm`, and "none of these"; a schema with no free text but a name found word for word in the message; time windows from a fixed vocabulary, turned into timestamps by code in the requester's time zone (`VY_TIME_ZONE` as the fallback); quoted and forwarded text and attachments removed before interpretation; confirmation by the equivalent command, or by "yes" for requests of IDs only; read-only replies that begin with the command understood; the rate limit before interpretation; tests on each Teams client of pasted mentions and of quoted and forwarded messages; its own evaluation set in both languages; the canary through a one-on-one message that maps to no intent |
| 008 | `persona-and-preferences` | The persona file and its generic default; introductions when added to a chat and on a person's first message, the "introduced" marker, `VY_INTRODUCE_ON_INSTALL`; the forms of address and the three tones in Vy's templates; small talk in the one-on-one chat, with its prompt and evaluation set; people's and conversations' preferences in Redis with persistence and expiry, the `settings` and `forget me` commands and their intents, who may change a conversation's and the announcement in group chats, deletion on removal; the canary through a preference value and through small talk; after the form-of-address amendment (constitution 1.4.0) (§1) |
| TBD | `anthropic-provider` | Later phase: Anthropic on its native client (§4.1) |
| TBD | `missing-history-nudge` | Phase 1b candidate (§1): a private note to whoever added a member without history; no chat content |
| — | Channel spike | Phase 1b (§1): a research note answering the open channel items, not a full spec. Part 1, half a day, standard channels, done now; part 2, private and shared channels, with a shared channel's external member timeboxed on its own |
| TBD | `indicator-list` | Group A, first: candidate indicators found by code in live and defanged forms, deduplicated, checked against real top-level domains, defanged, each linked to its first message |
| TBD | `incident-brief` | Group A: the `brief` and `report` formats on the summary pipeline, times taken from the messages, the report delivered to the one-on-one chat, the `for everyone` rule, incident transcripts with injection cases in the evaluation set |
| TBD | `task-tracking` | Group A: the assign, done, reopen and list commands; Vy's confirmations record the numbers, a Redis index of IDs that expires and is rebuilt from them |
| TBD | `channel-support` | Group A, after the features above work in group chats: Vy in team channels as an adapter (principle III); the team RSC permissions, channel and reply reads, membership and visibility checks; standard channels, and private and shared channels only where the spike shows RSC reads of messages and members work; then the same features in channels; needs the principle I wording fix in the amendment (§1) |
| TBD | `case-lookup` | Group B: the case and link commands through the case read tools of a deployment's MCP, as a service, for the members of the SOC team (§1); the team install for the SOC team, and a "not in channels yet" reply to commands in its channels until `channel-support` ships; the MCP client chosen and justified; needs the case-data amendment |
| TBD | `conversation-questions` | Group C: `@vy ask` with citations checked by code; needs the principle II clarification in the amendment |
| TBD | `proactive-updates` | Group D: case-change notes, stale-task notes, scheduled briefs, each schedule ending within 7 days; after `case-lookup` |
| TBD | `email-summaries` | Phase 2: a person's own mail, read as that person after single sign-on, summarized in their one-on-one chat (§8), after the Teams features |
| TBD | `web-chat-channel` | Web chat through Azure Bot Service, as an adapter; how its users are identified (§8) |
| TBD | Personal assistant | Calendar reminders, scheduled work, actions on a person's behalf: one spec each, each after its amendment (§8) |

Spec-Kit numbers specs in the order they are created, so the specs after 008 get their numbers when they are written.

Every command has a plain-language form (§1), so from spec 007 on, a spec that adds a command also adds its intent to the interpreter, with cases in the interpreter's evaluation set in both languages.

## 8. Phase 2 and later: email, other channels, the personal assistant

**Email summaries** (Phase 2) start after the Teams features ship: Phase 1a and the Phase 1b features (§1). The constitution already covers email as content (principles I, II and IV). Reading it with a delegated permission and a person's token is new: the email spec's Constitution Check decides whether that needs an amendment, and at least sets the rule that Vy fetches a person's token only while handling that person's own request, never stores it, and signs them out on `forget me`. The provider's approval names mail too: other people's messages, external senders and attachments (§4.1). Its spec settles:
- **Interaction:** a person asks in their one-on-one chat ("tóm tắt email hôm nay giúp chị"), and Vy reads that person's own mailbox. Whether Vy also serves Outlook itself, as a mailbox people email or CC through Azure Bot Service's email channel, or as a Microsoft 365 app inside Outlook, is decided there, with what the Agents SDK supports then (§9).
- **Data access:** a person's own mail, read as that person with the delegated Graph permission `Mail.Read` after single sign-on; never an application permission, which would reach every mailbox in the tenant (principle I). Single sign-on in socket mode is spike question 7 (§6). The deployment's M365 admin consents to the permission, and its security team approves it (§9).
- **Disclosure:** an email summary goes only to the person whose mailbox it is, in their one-on-one chat (principle I).
- **Delivery:** a summary asked for in Teams comes back through Teams' own path. Outlook as a channel would need Option A or B (§5).

**Other channels.** The Agents SDK serves web chat, and possibly Slack later, through Azure Bot Service, which delivers to an HTTPS endpoint (§5): Option A, or Option B where a deployment forbids inbound traffic. Each channel is an adapter behind the conversation interface (principle III), with its own spec. Open points: whether one bot registration serves Teams in socket mode and these channels over HTTPS (spike question 3); how a web chat user is identified and authenticated, since they aren't a Teams member and RSC doesn't apply; and which features make sense outside Teams.

**The personal assistant, later.** After email, in this order unless the first deployments' results reorder it. Each goes beyond constitution 1.3.0, so each needs its own amendment before its spec:
- **Calendar reading and reminders:** the delegated `Calendars.Read`; a reminder is a schedule Vy keeps, with an event's ID and time, which principle IV must allow.
- **Scheduled work** (a morning digest, a weekly summary): unattended runs on a person's behalf from stored schedules; principle IV, and the off switch of principle VII, apply.
- **Actions on a person's behalf** (sending an email, creating an event): actions the model proposes with tools, which principle II reopens. Every action is shown to the person and confirmed before it runs, and acts only as that person, with delegated permissions.

Because the core is channel- and provider-agnostic (constitution principle III), each of these mostly adds an adapter, a data source and its handlers.

## 9. Roadmap

| Step | Work | Output |
|---|---|---|
| 0 | Spec-Kit init and constitution; in the project's test tenant, a dev Entra app and a new bot registration (so socket mode is available) and a test group chat with synthetic content; the project questions below | `.specify/`, constitution, working dev bot, the project questions answered |
| 1 | Spec 001: socket-mode spike | Research note and go/no-go for socket mode |
| — | The `relay-delivery` spec, only if the socket-mode spike fails (for Teams), or for other channels or email (§8) | Relay mode working end to end |
| 2 | Spec 002: bot foundation, ending with the walking skeleton in staging | Echo bot reachable through the real delivery path, and the Graph reads of messages and members working; consent, app upload and network rules proven early |
| 3 | Specs 003–005: OpenAI-compatible LLM providers, chat summaries, commands (Phase 1a, first release) | Vy summarizing in a test chat by command, with its replies in Vietnamese or English, tested end to end with LiteLLM; the other presets stub-tested, and testable end to end on demand |
| 4 | Spec 006: production hardening, then a first deployment in production (§9, going live) | Vy live in Teams |
| 5 | The form-of-address amendment (constitution 1.4.0), then specs 007 and 008: plain language, then the persona and preferences (Phase 1a, second release), each released to the running deployment | Vy answering in plain language, in Vietnamese and English, with its persona, introductions, small talk and people's preferences |
| 6 | Anthropic provider spec | Anthropic selectable by configuration |
| 7 | Phase 1b: the channel spike, then group A in group chats, then channels; groups B to D as their prerequisites are met (§1); order against step 6 to be decided | Vy handling incidents in chats and channels |
| 8 | Email summaries (Phase 2), then other channels and the personal assistant, each feature after its amendment where it needs one (§8) | Vy summarizing a person's mail; Vy in web chat |

### Project questions

Settled once for the project, before spec 001 starts.

**No approval roles:** constitution 1.1.0 (10 Dec 2026) dropped the security owners and names no other approver. An amendment is a pull request that bumps the version; content in transit is justified in its spec.

| Question | Owner | What the answer decides |
|---|---|---|
| What do Outlook and web chat support today through the Agents SDK? | Engineering | §8; the framework decision stands (§2) |
| Does the Agents Playground work without a tunnel? | Engineering | Whether it serves local work that needs no Teams (§6) |
| Does `GET /chats/{id}/messages` (and the members list) succeed with the RSC token in the test chat, or is a protected-API access request needed? | Engineering | Whether a request form, with its lead time, is on the critical path; Microsoft's [Teams API licensing page](https://learn.microsoft.com/graph/teams-licenses) says the Teams APIs it lists have not been metered since 25 August 2025, so billing setup isn't needed |

### Deployment checklist

Each deployment answers these before its first production deployment, and records the answers, with dates and owners, in its own deployment record: a private document kept outside any clone of this repository, for example beside the deployment's Kubernetes manifests. Coding agents read a clone's files, so a record kept inside one can end up quoted in a spec, a commit message or a pull request. Its provider approvals go there too (§4.1). `docs/deployment-record.example.md` is the template; constitution 1.2.0 forbids committing a filled-in record. A personal deployment, one person's tenant, answers the same questions; with no SOC team it leaves case lookup unconfigured, so no one can run case commands (§1). It runs at least two instances like any other (constitution, Technology Constraints), since in socket mode a message sent while no socket is connected is lost (§5).

| Question | Owner | What the answer decides |
|---|---|---|
| Is a filtered inbound endpoint allowed? | Infrastructure and security | The HTTPS endpoint (Option A), or socket mode (Option C) if the spike passes (§5) |
| If socket mode: do the infrastructure and security teams accept running a Microsoft preview in production, for Vy's whole audience? | Infrastructure and security | Whether the deployment can use socket mode (§5, §6) |
| If socket mode: is it enabled for the tenant (a new bot connects without a 403), and is the tenant's expected message rate within the numbers the spike published? | Engineering | Whether socket mode can carry this deployment (§6) |
| Is an Azure receiver with a queue or relay (Option B) acceptable, and under what conditions (subscription, region, retention)? | Infrastructure and security | Other channels and email, and Teams if socket mode fails its spike (§5, §8) |
| Which LLM provider receives content, which models, and what is it approved for? | Security and data owners | The provider entry in the deployment record (§4.1); chunk sizes and the evaluation baseline |
| Are RSC consent for chats and teams, and custom app upload, enabled? | M365 admin | Whether Vy can be installed at all |
| Who may use Vy: everyone in the tenant, or a group? | Product owner and M365 admin | The Teams admin's app availability and setup policies (§3, §10) |
| Which team is the designated SOC team (`VY_CASE_TEAM_ID`), who owns it, is it private, and is its membership assigned (not dynamic)? | SOC lead | Who may run case commands (§1) |
| Which test conversations and teams may dev and staging bots use (`VY_ALLOWED_CONVERSATIONS`)? Is there a separate test tenant? | M365 admin and engineering | Where non-production bots run (§10); case lookup can be tested only with users the case system knows |
| Which kinds of channel do incidents use, and can shared channels have external members? | Product owner | Whether the deployment needs private and shared channel support, and the external-member test (§1) |
| For case lookup: an MCP server with case read tools; a confidential client for Vy, with the audience and scope the MCP requires, allowed only the read tools; a separate client and service identity per environment; who rotates and revokes the secret; a test instance with synthetic cases; a tool that finds a case by the reference people type | The case system's owners | Group B (§1) |
| Can the SOC's identity provider issue an MCP token for a person from their Entra sign-in (federation or token exchange)? | The case system's owners | Whether case lookup can later call as the person asking |
| Which language and time zone does Vy use by default (`VY_DEFAULT_LANGUAGE`, `VY_TIME_ZONE`), what does its persona file say about its creator (`VY_PERSONA_FILE`), and does Vy introduce itself to everyone at install (`VY_INTRODUCE_ON_INSTALL`, off by default)? | Product owner | Vy's introductions and replies (§1) |
| How long are unused preferences kept (`VY_PREFERENCE_TTL_DAYS`, at most 365)? | Product owner and security | Constitution principle IV (§1) |
| For email summaries: does the M365 admin consent to the delegated `Mail.Read` permission, and does security approve it? | M365 admin and security | Phase 2 (§8) |

### Going live

A deployment chooses who may use Vy, up to everyone in its tenant (§9). Before a deployment goes live, spec 006 sets:
- **Success criteria**, with targets agreed with the stakeholders: the share of requests that end in a summary (not an error or a timeout), the time to summary, a usefulness rating, and the LLM cost per summary. The first deployment's results are the input for the Phase 1b decisions.
- **Feedback path:** a rating on each summary (for example Teams' feedback buttons on bot messages). Teams doesn't store feedback, so Vy emits each rating as a telemetry event, with no new database. Vy records the rating only and discards any free text, as constitution principle VI requires. A wrong or misleading summary is reported by the user to the product owner directly, outside Vy; the product owner reviews ratings and reports weekly. Feedback clicks are invoke activities, which matters in relay mode (§5). Spec 004 checks that the feedback buttons and Teams' native AI-generated label show on the private summary (a targeted message, or the one-on-one fallback); if they do, the native label can replace the text label.
- **Off switch:** a configuration flag that makes Vy decline every request with a short notice, usable by the on-call engineer and the product owner within minutes; and, as the last resort, the M365 admin blocking the app for the tenant. Either is used if a provider or prompt-injection problem appears.

## 10. Security and compliance

- Single-tenant app registrations; separate identities per environment.
- **Where each bot may be installed:** dev and staging bots hold the same RSC permissions as production, so they are installed only in designated test conversations with synthetic content: test chats now, and a test team once the amendment widens the rule to teams (§1). A dev bot in a real chat would send real history to whatever LLM provider a laptop is configured with. Vy itself enforces this, and restricted is the default: unless `VY_ENVIRONMENT=production` is set, it accepts activities only from the conversations and teams listed in `VY_ALLOWED_CONVERSATIONS`, drops everything else at the same step that drops messages not addressed to Vy (§1), and refuses to start when the list is empty. The loopback mode with no bot credentials (constitution principle I) is the one exception. `VY_ENVIRONMENT` takes `development`, `staging` or `production` and defaults to `development`; any other value stops Vy at startup, so a typo such as `prod` can't be read as production. Spec 002 builds and tests it. A separate test tenant is optional; case lookup can be tested only with users the case system knows. The production bot is available to whoever the deployment chooses, through the Teams admin's app availability controls.
- RSC `ChatMessage.Read.Chat` and `ChatMember.Read.Chat`: Vy reads only the messages and members of chats it's installed in; admin approval for RSC in chats and teams, and for custom app upload. The same permissions make Teams deliver every user message in those chats to Vy, not only @mentions, so the handler drops every message not addressed to Vy before parsing, interpretation, deduplication or logging (§1).
- No chat or email content stored or logged; only metadata telemetry. The one exception is relay mode with a queue, below.
- **Preferences** (a name, a form of address, a language, a tone) are the only personal data Vy stores: in Redis, behind authentication and TLS, on a volume that is not backed up, expiring after `VY_PREFERENCE_TTL_DAYS`, deleted by `forget me`, never in telemetry (§1). A deployment lists them in its own data inventory.
- Chat content goes to the configured LLM provider. Approve each provider against the data policy before enabling it, and record it in the deployment record (§4.1): a self-hosted provider (Ollama, or a LiteLLM proxy in front of self-hosted models) keeps content inside the network; OpenAI, Anthropic and OpenRouter send it outside.
- HTTPS mode (Option A): only `/api/messages` is exposed, filtered to `AzureBotService` ranges, and JWT-validated by the SDK.
- Socket mode: no inbound access. Vy opens each socket itself, to Microsoft's endpoint, over TLS, authenticated with its own credentials. Messages carry no per-request JWT; their authenticity rests on Vy having connected to the genuine endpoint, and on Microsoft issuing a socket only to the agent its token belongs to. So Vy allowlists the socket hosts (`*.botapi.skype.com`, `*.service.signalr.net`) and the `serviceUrl` hosts it replies to.
- Redis requires authentication and TLS, and is covered by the NetworkPolicy, because records read back from it decide where Vy sends its bot token (§3).
- Relay mode (Option B), for other channels later:
  - **The receiver is internet-facing.** It filters to the `AzureBotService` ranges and validates the Bot Service token on receipt, in addition to Vy's own check.
  - **Queue access:** only the receiver's identity can send, and only Vy's identity can receive (managed identities or scoped keys, never a shared root key).
  - **Content at rest:** a queue holds each incoming activity until Vy pulls it, and Vy receives every user message in the conversations it is installed in, not only @mentions (§1), so the queue holds the text of every message. Its time-to-live is a few minutes, and the `relay-delivery` spec justifies it under constitution principle IV. A request/response relay holds nothing at rest.
- Outbound: only Microsoft identity, Bot Connector, Graph, the enabled LLM provider hosts, in socket mode the socket hosts above, in relay mode the relay or Service Bus hosts, and from Phase 1b the MCP's and the identity provider's hosts.
- **Who can see a summary:** only the requester, through private delivery (§3), so the summary must not reveal anything the requester can't see. Vy reads the requester's membership in the chat (Graph, app-only, RSC `ChatMember.Read.Chat`) and starts the summary window no earlier than their `visibleHistoryStartDateTime`. A member added without chat history gets a summary from when they joined, which is everything they can see; no one else's history shortens it. When the clamp shortens the requested window, the summary says so ("covers messages since <date>, when you joined"); if it leaves nothing to summarize, Vy says that. Only when the clamp actually shortened the window they asked for, Vy also tells them why and how to get more, with no chat content: "Earlier messages were hidden from you when you were added. A member who can see them can remove you and add you again with chat history." Selecting "the last N messages" (spec 005) respects the same clamp. Proposed defaults, to confirm in spec 004:
  - Guests and external members are requesters like anyone else, so the same rule covers them. If the requester's visible history can't be read, Vy declines rather than guesses.
  - Meeting chats are out of scope for Phase 1a; Vy replies that it doesn't summarize them yet. A meeting chat reaches the bot as a group chat, so spec 004 needs a detection rule: for example the meeting details on the incoming activity, or the chat's `chatType` in Graph. The Graph route may need another permission, so the choice is made in spec 002, before the manifest is fixed.
- **Other members don't see private summaries:** a targeted message is visible only to the requester and is deleted from clients after 24 hours, and the one-on-one fallback is the requester's own chat, so a member added later never sees a summary of messages from before their window. Both remain subject to the organization's retention policies: Microsoft notes that an expired targeted message "might be retained in secure storage based on organizational policy". A future shared summary (`@vy summarize for everyone`) would bring back that risk, and its spec must clamp to every member and accept the risk explicitly.
- **Prompt injection:** chat content is untrusted input and can contain attacker-written text (phishing bodies, log lines, URLs). In Phase 1a the damage is limited to the output: a misleading summary, or a malicious link or @mention posted in Vy's voice. So:
  - the transcript goes to the model as data, inside clear delimiters, never as instructions;
  - summaries are rendered as plain text, with links defanged;
  - Vy never generates @mentions from model output;
  - every summary is labelled as AI-generated (Teams' native label, if spec 004 confirms it survives the edit; a text label otherwise);
  - the spec 004 evaluation set includes injection cases. In the SOC's conversations the risk is higher: pasted alerts, log lines and case fields are attacker-written by design. From Phase 1a the model also interprets plain-language requests, but only into a fixed set of intents that code checks, and anything public or stateful is confirmed by the requester before it runs, so it still chooses no action itself. Code removes quoted and forwarded text and attachments first, so the interpreter reads only the requester's own words; questions about the conversation (group C) revisit these rules in their plan (§1);
  - a name a person chose for themselves is free text: checked by code, never sent to a model once set, and shown only to that person (§1). The persona file, a tone and a form of address reach only the small-talk prompt, never one that writes content, and never replace the AI-generated label.

## 11. Risks and open questions

| Risk or question | Mitigation or owner |
|---|---|
| The project questions still open (Outlook and web chat support, the Agents Playground, the Graph read with RSC) | Engineering, before spec 001 and in spec 002 (§9) |
| Socket mode is the production path where a deployment forbids inbound traffic, but it is a preview that Microsoft describes as for development and testing, Microsoft recommends HTTPS for production, and a custom client isn't supported by Microsoft | The spike's go/no-go, including load (§6); the deployment's infrastructure and security teams accept the risk (§9); HTTPS wherever policy allows; Option B for Teams if the spike fails; pin the ported code and track upstream |
| Socket mode drops messages while no socket is connected in a region | At least 2 pods, a PodDisruptionBudget, per-region socket-health alerts, a rollout strategy that stays within 4 sockets per region |
| Socket mode isn't enabled for the tenant, or only for new bots | Check in the spike (question 1) with a newly created bot |
| RSC consent for chats or teams may be disabled in a tenant | The deployment checklist (§9) |
| A targeted message is sent as an ordinary public message by mistake | Always `send_targeted_activity`, entities appended never replaced, and a wire-level test on every private send (§3) |
| Prompt injection through chat content | Delimited transcript, plain-text output with defanged links, no generated @mentions, AI-generated label, injection cases in the evaluation set (§10) |
| A summary reveals history the requester can't see | Private delivery to the requester, with the window clamped to their own `visibleHistoryStartDateTime`; defaults for guests, external members and meeting chats to confirm in spec 004 (§10) |
| A pod restart or crash loses a summary in progress | "Working on it…" message, hard timeout, graceful shutdown, in-flight records in Redis swept by any pod (§3) |
| Local development without tunnels | Socket mode against a developer's own dev bot, if the spike passes; the Agents Playground otherwise (§6) |
| Redis becomes a dependency | Metadata only, with TTLs; authentication and TLS; if it's unavailable, Vy falls back to per-pod limits and logs it |
| A dev or staging bot installed in a real chat | `VY_ALLOWED_CONVERSATIONS`: outside production, Vy acts only in listed test conversations and refuses to start without the list (§10) |
| Long chats exceed the LLM context | Caps (days or messages), chunked summarization, configurable model |
| Graph throttling (429) | Retries with backoff, per-chat rate limit |
| Cloud LLM providers receive incident content, including case details | Each deployment approves and records its provider, with retention terms as published (§4.1, §9); a self-hosted provider (Ollama, or LiteLLM in front of the deployment's own models) keeps content in the network |
| Model and context window of each other provider | To confirm per provider when it is enabled |
| Summary language | Settled: the requester's language for private replies, the conversation's for posts (§1) |
| Default scope of `@vy summarize` | To settle in spec 005 |
| Phase 1b order and scope | Groups A to E (§1); the first deployment's results (§9) can reorder them |
| A deployment may open Vy to everyone, and the case system checks Vy, not the person asking | Case commands only for members of the designated SOC team; links and watches end when their setter leaves the team or the conversation; read tools only, enforced by the MCP where it can; internal members only; every lookup recorded (§1) |
| The MCP may not refuse write tools to Vy's client | Asked of the case system's owners (§9); Vy's own allowlist as the second control; if the MCP can't refuse them, the amendment records the gap (§1) |
| A deployment's MCP may not expose case tools in production yet | Case lookup is built against a test instance with synthetic cases (§9) |
| Web chat and email have no delivery path where a deployment forbids inbound traffic | Option B, kept for other channels (§5, §8) |
| Vy receives every message in every conversation it is in, and in a team every channel's | Messages not addressed to Vy dropped before parsing, interpretation, deduplication or logging, tested in spec 002 and by the canary test; delivery path sized for the volume (§1) |
| Attacker-written alert fields or pasted logs steer a brief or an answer | Delimited data, plain-text output with links defanged, the model choosing only among fixed intents that code checks, injection cases built from alerts in the evaluation set (§1, §10) |
| The task index is lost or expires during a long incident | Rebuilt from Vy's own confirmations, which record each number; numbers are never reused (§1) |
| Channels behave differently from chats (a Graph API with no date filter, threads, private and shared channels with their own members) | A spike first (half a day for standard channels, then private and shared channels); group A built in group chats, channels added after as an adapter (§1) |
| Reading chat messages with an app-only token may need a protected-API access request | Checked before spec 001 (§9) and proven by the walking skeleton in spec 002 |
| A socket-mode no-go leaves Option B, the least specified path, as Teams' fallback | Its spec (§7); the research note estimates the delay to the Phase 1a date (§6) |
| The model misreads a plain-language request | Commands first; a fixed set of intents with "none of these"; arguments checked by code; anything public or stateful confirmed before it runs; read-only replies that begin with the command understood; the interpreter's evaluation set in each language (§1) |
| A quoted or forwarded message carries someone else's text, or an injection, into a request | Code removes it before interpretation; tested on each Teams client; a quoted injection in the interpreter's evaluation set (§1) |
| Pre-installing Vy for a whole tenant would message everyone | Introductions on a person's first message; introductions at install only by `VY_INTRODUCE_ON_INSTALL`, off by default; an "introduced" marker so none is repeated (§1) |
| The deployment's model handles Vietnamese, the forms of address or structured output poorly | The end-to-end suite runs Vietnamese and interpreter cases against it before it is enabled (§4.1); commands work whatever the model does |
| A person picks a misleading name ("Giám đốc", "Admin") | The chosen name is shown only to that person; others see the display name (§1) |
| Preferences are lost with Redis | Persistence on, with the volume not backed up so that deletions hold; a loss costs only Vy asking again (§1) |
| Follow-up questions in the one-on-one chat ("and yesterday?") need earlier messages, which Vy may not keep | Phase 1a interprets the current message only; a later spec decides whether a requester's recent messages to Vy may be held briefly, under principle IV |

## 12. References

- Microsoft 365 Agents SDK (Python): https://github.com/microsoft/Agents-for-python
- Receive all conversation messages with RSC: https://learn.microsoft.com/microsoftteams/platform/bots/how-to/conversations/channel-messages-with-rsc
- Agent connectivity (HTTPS vs socket mode): https://learn.microsoft.com/microsoftteams/platform/agents-in-teams/agent-connectivity
- Connect an agent to Teams without an SDK (socket protocol): https://learn.microsoft.com/microsoftteams/platform/agents-in-teams/connect-agent-without-sdk
- Configure delivery methods for agents (socket mode setup, errors): https://learn.microsoft.com/microsoftteams/platform/agents-in-teams/configure-delivery-methods-for-agents
- Teams SDK for Python (socket-mode reference implementation, MIT): https://github.com/microsoft/teams.py
- Spec-Kit: https://github.com/github/spec-kit
