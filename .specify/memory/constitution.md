# Vy Constitution

## Core Principles

### I. Security and Privacy First

Vy reads people's conversations, so access and disclosure are the first design constraint.

- Content read from a conversation MUST be disclosed only to that conversation's current
  members and to an LLM provider permitted by the rule below. A feature that would disclose it
  to anyone else MUST amend this constitution first.
- A person's form of address, a preference listed under Principle IV, is the one exception: Vy
  MAY use it wherever it addresses that person, in any conversation, once it has told them so
  when they set it.
- A summary MUST NOT reveal content that any of its recipients cannot see. In Teams chats,
  this means the summary window MUST start no earlier than the latest
  `visibleHistoryStartDateTime` among its recipients: the requester alone for a summary
  delivered privately, every member for one posted to the chat. Vy MUST say so when that
  shortens the window, and MUST decline when a recipient's visible history cannot be read. A
  summary clamped to the requester alone MUST be delivered only where the requester alone can
  read it and MUST NOT be posted to the chat. If it cannot be delivered privately, Vy MUST say
  so in a notice that carries no content, and MUST NOT send the summary.
- Case data is anything read from a case system, a case's fields, its alerts, its timeline,
  and anything Vy writes from it: an answer, a note of what changed. Three things read from a
  case system are not case data: a case's reference, which is an ID whose form code checks;
  the time of a case's last change; and the outcome of a read, as one of a fixed set of
  words. Case data MUST be shown only in the requester's one-on-one chat with the agent that
  read it, or in a conversation where that agent is installed and every member is an internal
  user of the tenant: an account that is the tenant's own, not a guest in it, not a member
  from another tenant and not an anonymous participant. Vy MUST check this each time it shows
  case data, and MUST NOT show it where the members can't be read. It MUST be shown only at
  the request of one of that agent's users, or for a schedule that such a person set, while
  they remain one and a member of that conversation. In a conversation it is posted for
  every member to read, which is the requester's choice, as if they had pasted it. Case data
  MUST be sent only to an LLM provider whose approval covers case data. The investigator
  MUST send a case system only a case's reference and values that code sets, such as a time
  or a limit, and MUST NOT send it text read from a conversation.
- Vy runs as one of two agents, each run separately, with its own identity, credentials,
  shared state and LLM settings: the assistant, which a deployment may make available to
  everyone, and the investigator, which answers a list of people. Case data MUST be read,
  held in memory and shown by the investigator alone. The assistant MUST hold no credential
  for a case system, and MUST refuse to start with one.
- The investigator MUST answer a message, and act on a card's action, only when its sender is
  one of its users. Vy MUST make that check itself, on every message addressed to the
  investigator and on every such action, beside whatever the channel does to keep the app
  from other people. The case system sees the investigator's own identity and not the person
  asking, so this list is what decides at whose request a case is read.
- An agent MUST NOT send its own posts to an LLM provider, nor the other agent's, nor what a
  quoted reply or a forward carries of either. A quote or a forward whose author can't be
  established MUST be dropped as an agent's post is. What a person retypes or pastes, or
  sends to an agent as their own request with no author named, is that person's message; no
  rule of Vy's can tell it apart. So the approval of every provider that receives
  conversation content MUST cover what people paste into a conversation, alerts and case
  details among it, and the deployment's record MUST say so in those words. Code MAY read an
  agent's post where it has a fixed form, as the confirmation of a task has, with nothing of
  it reaching a model: the post itself, known as the agent's by the author the channel
  gives, never a quote, a forward or a message that copies the form.
- Permissions MUST be the least that a feature needs: resource-specific consent (RSC) scoped
  to the chats and teams Vy is installed in, never a tenant-wide permission where RSC exists.
  The investigator's client at a case system MUST be granted that system's read tools only,
  where the system can enforce that; Vy's own list of the tools it may call is a second
  control and not the first. Where the system cannot, the deployment's record MUST say so,
  and who accepted it. The tools named in Vy's configuration MUST be read tools, and the
  deployment's record says who checked: Vy can't tell from a name that a tool writes, and it
  MUST NOT call one that does.
- Every inbound activity MUST be authenticated by Vy itself, by the strongest means its
  delivery path provides, and never on an intermediary's word alone. Where the activity
  carries a Bot Service token, Vy MUST validate it. Where it carries none, as in Teams socket
  mode, authentication is the TLS-verified connection that Vy opened to allowlisted Microsoft
  hosts with its own credentials.
- Vy MUST reject activities from a tenant other than its own.
- Outbound calls MUST go only to allowlisted hosts, including the `serviceUrl` hosts Vy
  replies to. A credential MUST be sent only to the host it was issued for.
- A deployment is one organization's or one person's installation of Vy. Its record holds that
  deployment's answers, approvals and settings, and MUST NOT be committed to this repository or
  copied into its specs, issues or pull requests.
- Real chat content MUST be sent only to an LLM provider approved for it under the data
  policy. A provider MUST be approved before it is enabled, and approved providers MUST be
  listed in the deployment's record with their approver, date, models and retention terms.
- Dev and staging bots MUST be installed only in designated test chats and teams with
  synthetic content, and a dev or staging investigator MUST read only a test case system with
  synthetic cases; the production bot only where the M365 admin has made it available.
- Real chat or email content, and real case data, MUST NOT be copied into the repository,
  tests, fixtures, the evaluation set, issues or pull requests. Test data is synthetic.
- Secrets MUST come from the secret store or the environment, and MUST NOT be committed,
  logged or returned. Shared-state stores MUST require authentication and TLS.
- Local development is the one place these rules relax, and only for a process that listens
  on the loopback interface alone, handles synthetic content and reads only a test case
  system with synthetic cases. There it MAY use a local shared-state store without TLS. It
  MAY also accept unauthenticated activities and skip the tenant check and the check of the
  investigator's users, but only when no bot credentials are configured, so a process
  reachable through a tunnel always authenticates. Vy MUST refuse to start in this mode when
  it detects that it is running in a cluster.

Rationale: a summary is a disclosure to everyone who receives it. A wrong permission,
a leaked key or a summary that reaches past someone's visible history cannot be taken back.
A case is another system's record of an incident. The agent that everyone may use holds no
way to read one, so a mistake in who may use that agent can't become the disclosure of a
case; and neither agent's provider is sent what the other posted, since a conversation's
history is the path that code can close. What a person pastes is another. And a post stays
in a conversation's history, where whoever joins later reads it, as with a pasted case.

### II. Content Vy Reads Is Untrusted Input

Messages, email bodies, display names, file names, the text of a command and the fields of a
case are written by people and systems Vy does not control, and some will be written to
manipulate it.

- Content MUST reach the model as delimited data, never as instructions.
- Model output MUST be rendered as plain text with links defanged and MUST be labelled as
  AI-generated. Vy MUST NOT turn model output into @mentions, live links, cards or other
  active content.
- The evaluation set of every prompt MUST include prompt-injection cases, in each language Vy
  answers in. A change to a prompt, or to the production model or provider, MUST pass them
  before it is deployed. Its author MUST record the result: in the pull request for a code
  change, and beside the provider's entry in the deployment's record for a configuration
  change.
- A request in plain language MUST be interpreted by the model only into one of a fixed set of
  intents and its arguments, or into "none of these". The interpreter MUST see only the
  requester's own messages to Vy, as delimited data, never other content. Code MUST validate
  the arguments; a person MUST be identified by a mention in the message, or as the requester
  by the sender's ID, never by a name the model produced, and a case by a reference that code
  finds in the requester's own message, or by the conversation's focus case, never by one the
  model produced. Whether the person may do what the intent asks MUST be decided by code,
  never by the model, and a command and the plain-language request for the same thing MUST
  reach the same handler.
- An interpreted request that would post to a conversation, show content to anyone but the
  requester, or change stored state other than the requester's own preferences MUST be
  confirmed by the requester before Vy acts. A command needs no confirmation.
- A preference a person types is untrusted input like a message. A tone, a language and a form
  of address MUST be chosen from fixed lists, never taken as free text into a prompt. The name
  Vy calls a person is the only free text: code MUST limit its length and its characters, it
  MUST reach a prompt only as delimited data, and Vy MUST use it only in replies that person
  alone can read. Where others can read, Vy uses the person's display name.
- Case data is untrusted input like a message: an alert's payload, a command line, a file
  name and a host name are written by attackers as often as by colleagues. Vy MUST render it
  as plain text with links defanged, whether or not a model touched it.
- A case system's tools MUST be called by code, never offered to a model. The names of the
  tools Vy calls MUST come from its configuration, never from the server's own list, and a
  tool's description and its result are untrusted input.
- A question about a case is a question-and-answer surface over case data, and these rules
  hold for it: code reads the case, the model reads the result as delimited data, its answer
  is model output like any other, and its evaluation set has injection cases built from case
  fields. The answer MAY be posted to the conversation, as the case itself is. Asked as the
  free text of a command, it needs no confirmation; asked in plain language where anyone but
  the requester can read the answer, it is an interpreted request that posts, and MUST be
  confirmed.
- A link that code builds from a message the model cited by a label, after mapping the label
  to the message's ID and checking it against the messages Vy fetched, is not model output
  turned into a live link.
- A feature that gives the model tools, retrieval or a question-and-answer surface MUST
  confirm in its plan that these rules still hold, or amend this constitution first, before
  it is built.

Rationale: while Vy only posts text, the damage is limited to what it posts, a misleading
summary or a malicious link in Vy's voice. Tools would widen it, so they reopen the question.
Interpreting a request is a choice among intents that code then checks, so a manipulated
request can at most ask for something its author could have asked for anyway. Interpretation
can also be wrong without anyone manipulating it, so what a wrong reading could disclose or
change waits for the person's confirmation.

### III. Channel- and Provider-Agnostic Core

Summarization and business logic MUST NOT depend on a channel, a delivery mode, an LLM vendor
or a case system. Channels, delivery modes (such as HTTPS, a relay or a socket), LLM providers
and case systems are adapters behind interfaces such as `LLMProvider`. The core MUST NOT
import a channel SDK, a transport or a vendor client, a case system's among them, and once
the core's package path is fixed, an automated import check MUST enforce this. Providers are
reached through an official SDK with no orchestration framework in between: the `openai` SDK
for OpenAI-compatible providers, a vendor's own SDK otherwise. A framework layer MUST NOT be
added unless a spec shows a feature needs it.

Rationale: one codebase serves several channels, and the delivery path and the providers are
decided by policy and can change late. Keeping them at the edges lets each change without
touching the summarizer.

### IV. Stateless by Default

- Vy MUST NOT persist chat or email content, or case data: not to disk, a database, a cache,
  a queue or a log. Either is held in memory only while a request is handled.
- Shared state MUST be metadata only (IDs, counters, locks, in-flight records), and every
  record MUST expire.
- Preferences are the one other thing Vy stores: for a person, the name Vy calls them, their
  form of address, language and tone; for a conversation, its language and tone. Each is a
  field from this list. A person's preferences are set only by that person, a conversation's
  only by one of its members, and none is inferred from conversations. Every preference MUST
  expire a configurable time after its last use, renewed by use. A person MUST be able to see,
  change and delete their own preferences. Vy MUST also delete a person's preferences when it
  learns they removed Vy from their personal apps, and a conversation's when it learns it was
  removed from it. A new kind of preference MUST be added to this list by amendment.
- A conversation's focus case is one more record that may be stored: the conversation's ID,
  the case's reference or that the conversation is investigating none, who set it and when,
  and no case data. It MUST be set only by a member who is one of the investigator's users.
  It MUST expire a configurable time after its last use, renewed by use, and Vy MUST delete
  it when it learns the investigator was removed from the conversation.
- A schedule over a case MAY hold the time of that case's last change, as a time and nothing
  else, so that it can tell that the case changed.
- A person's directory object ID is an ID that a deployment can turn into a name. It MAY be
  held in shared state only where a spec requires it and says what for, as a schedule must
  know that the person who set it is still one of the investigator's users. Such a record
  expires like any other.
- LLM calls MUST be stateless: Vy MUST NOT ask a provider to store a conversation or to
  continue one from server-side state. Caching of prompt content at a provider counts as
  storage unless that provider's approval covers it.
- The only exception is content in transit through delivery infrastructure, such as a relay
  queue. It MUST be justified in its spec, restricted to the identities that need it, and
  kept for no more than 10 minutes.
- A request Vy has accepted MUST end in a summary or a visible error. Where shared state is
  unavailable and the instance handling the request is lost, the placeholder MUST already
  tell the user when to ask again.

Rationale: content that Vy never stores cannot leak from Vy's stores; what a provider retains
is governed by its approval under Principle I. Metadata is enough to share guard rails across
instances and to recover a request a lost instance was handling. Preferences are chosen by
people, not read from their conversations; each person can remove their own, and unused ones
expire. A focus case says which case a conversation is about and nothing of the case, and a
lost one costs a question.

### V. Automated Quality Gates

Lint, formatting, type checking, tests with a coverage floor, secret scanning, vulnerability
and misconfiguration scanning, and static security analysis MUST pass in the pre-commit hook
where they run there, and in CI on every pull request. They MUST be required status checks on
`dev` and `main`. The tools are named in Technology Constraints.

- Tests are always requested. Every `tasks.md` MUST include test tasks, and for core logic
  (preprocessing, chunking, prompt assembly, command parsing) MUST order them before the
  implementation tasks they cover. New behavior MUST ship with tests.
- Microsoft Graph, LLM providers, and a case system's server and its token endpoint MUST be
  mocked at the HTTP layer in unit tests.
- The security and async-correctness lint rules are mandatory; blocking I/O in async code is
  a defect.
- An inline suppression MUST name its rule and carry its reason. A path or rule left out of a
  check MUST be set in that tool's configuration with the reason beside it, and MUST NOT be
  used to silence a finding in first-party code under `src/`. An accepted vulnerability MUST
  name its ID, its reason and a review date.
- The coverage floor SHOULD rise with coverage and MUST NOT be lowered without the reason
  written beside it.

Rationale: the gates are automated and cheap, and they catch the defects that matter most
here: insecure calls, stalled event loops, leaked secrets and vulnerable dependencies.

### VI. Observable Without Content

- Every request MUST be traceable by its IDs, its latency, its token counts and its outcome.
- Logs, traces, metrics and error reports MUST NOT contain message content, case data,
  prompts, model output, secrets, names, email addresses, a person's preferences or other
  personal details. People and chats appear only as opaque IDs. Free text a user writes as
  feedback MUST NOT be written to telemetry.
- Every read of case data MUST be recorded, by IDs alone: who asked, or for a schedule who
  set it, which case, and in which conversation. No setting switches that record off. The
  case system's own record shows the investigator's identity and not the person.
- A person's directory object ID MUST NOT be written to telemetry, except in a record that a
  spec requires it for and names, as the record of who read a case may be.
- A canary test MUST push a marker string through the pipeline as message content, as a
  preference value and, where a feature reads it, as case data, on a request that succeeds
  and on one that fails, and assert that it appears in no captured log, trace, metric or
  error report.
- Telemetry retention and access MUST be stated in the deployment spec.

Rationale: operators need to see what Vy does and what it costs, and a log is the easiest
place for content to leak.

### VII. Simple, Configurable, Reversible

- The simplest design that meets the spec SHOULD be chosen. A new runtime dependency,
  service or abstraction MUST be named and justified in the plan.
- Behavior that differs between deployments MUST come from configuration, not forks of the
  code: the delivery mode, the LLM provider and which of the two agents a process is are
  settings. Every setting MUST be documented in `.env.example`, with the safe local choice as
  its default, and SHOULD be read through one `Settings` class from `VY_*` environment
  variables.
- A setting MUST NOT switch off a control that Principle I or II requires, except as Principle
  I allows for local development.
- Vy MUST have a switch that makes it decline every request, usable within minutes and without
  building a new image. The switch MUST also stop whatever Vy would post with nobody asking:
  a schedule, a note, a watch.
- Microsoft's recommended path SHOULD be the default. A preview or unsupported path MUST be
  used only where a decision recorded in `PLAN.md` requires it, and notable decisions MUST be
  recorded there.

Rationale: agents and people over-build, and every dependency is supply-chain exposure. The
delivery path and the provider can change late, and a switch makes that a configuration
change rather than a rewrite.

## Technology Constraints

These are binding defaults. A plan that departs from one MUST record it in Complexity
Tracking.

- Python 3.12 or newer, dependencies managed by uv with a committed `uv.lock`, src layout.
- FastAPI with the Microsoft 365 Agents SDK; its `microsoft-agents-*` packages MUST be
  upgraded together as one set. `microsoft-agents-hosting-msteams` for Teams.
- Microsoft Graph called over `httpx` with app-only tokens; Redis for shared metadata.
- LLM providers through the `openai` SDK for OpenAI-compatible ones (Chat Completions or the
  Responses API) and the `anthropic` SDK for Anthropic.
- Case data through an MCP server in front of the case system, over streamable HTTP, with
  OAuth 2.0 access tokens fetched over `httpx`. The client is the `mcp` package, named and
  justified under Principle VII in the plan that takes it, or a minimal client of Vy's own
  over `httpx`.
- The gates of Principle V are Ruff (lint and format; the `S` and `ASYNC` rule sets), pyright
  (installed with its Node), pytest with the coverage floor in `pyproject.toml`, gitleaks,
  Trivy and Semgrep. Ruff's line length SHOULD stay at 100.
- Every tool engine MUST run at one named version, downloaded binaries MUST be checked
  against their release checksums, and GitHub Actions MUST be pinned by commit SHA.
  Semgrep's rule packs are fetched at run time, so a new upstream rule can fail a check
  without a code change; it is handled by an inline suppression with its reason, or a fix.
- Vy runs on Kubernetes, with at least two instances.

## Development Workflow

These are binding defaults. A plan that departs from one MUST record it in Complexity
Tracking.

- Work happens on a branch and merges to `dev`, the default branch, through a pull request;
  `main` takes `dev` by pull request.
- Every clone installs the pre-commit hook once; a commit that fails the hook is not pushed.
- Features follow the Spec Kit flow in three kinds of pull request: the spec (specify,
  clarify), the design (plan, checklist, tasks, analyze) and one per implementation phase,
  ending with converge. A spike produces a one-page research note instead.
- Each plan's Constitution Check MUST list every principle, each marked "complies",
  "not applicable" (with the reason) or "deviation" (with a Complexity Tracking entry).
- Commit messages SHOULD use the `type: summary` form already in the history.
- `PLAN.md` holds the plan and its decisions, and `specs/` the per-feature decisions. The
  README documents how to use and develop what exists, and points to `PLAN.md` for what is
  planned.

## Governance

This constitution supersedes other practices in the repository.

The content rules admit no deviation: Principles I and II; the rules of Principles IV and VI
that keep content and case data out of stores and telemetry; and Principle VI's record of
every read of case data. A plan that conflicts with one of them MUST be changed, or this
constitution amended first. Any other MUST may be departed from only when the plan's
Complexity Tracking records the deviation, its reason and the simpler alternative that was
rejected, and a reviewer other than the author approves it. A deviation recorded and approved
this way complies with this constitution.

An amendment is a pull request that edits this file, bumps the version by semantic
versioning (MAJOR for removing or redefining a principle, MINOR for adding one or materially
expanding guidance, PATCH for wording), and updates the Last Amended date. Open specs and
plans MUST be re-checked against the amended text.

Reviewers MUST check pull requests for compliance with the principles above, and added
complexity MUST be justified in the plan. Spec Kit artifacts live under `specs/` and are
reviewed before the code they describe.

**Version**: 1.4.0 | **Ratified**: 2026-12-10 | **Last Amended**: 2026-12-31
