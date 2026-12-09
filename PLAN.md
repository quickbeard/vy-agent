# Vy Agent: Project Plan

_Last updated: 2026-12-09_

Vy is an AI assistant for the company's Microsoft 365 tenant. It starts in Microsoft Teams group
chats, where users @mention it (`@vy`) to get a summary of the conversation. More Teams features
will follow (to be defined after feedback), and Outlook comes once the Teams features ship. Vy is built on the **Microsoft 365 Agents SDK (Python)** so
that one codebase can serve several channels. It is developed with **Spec-Kit**
(spec-driven development) and runs on the company's **Kubernetes** cluster.

---

## 1. Scope

| Phase | Channel | Capability | Order |
|---|---|---|---|
| 1a | Microsoft Teams (group chats) | `@vy summarize`: summarize the chat over a time window or the last N messages | First release |
| 1b | Microsoft Teams | Further Teams features: **to be defined**, waiting on stakeholder feedback | After 1a |
| 2 | Outlook | Summarize email conversations (shape decided in its own spec, see §8) | After all Teams features |
| — | All channels | More LLM providers: Ollama, Anthropic, OpenAI, OpenRouter (see §4.1) | Next phase after 1a; order relative to 1b to be decided |

Out of scope for Phase 1a: Teams channels and meetings, Q&A over chat history, storing chat data.
Some of these may come back as Phase 1b features once feedback is in.

Phase 1b features will be added to this plan, and to the backlog in §7, as feedback arrives. Each
one gets its own Spec-Kit spec.

## 2. Decisions so far

| Topic | Decision | Why |
|---|---|---|
| Agent framework | Microsoft 365 Agents SDK for Python | Vy must serve more than Teams (Outlook next), so the Teams-only Teams SDK is ruled out |
| Language | Python 3.12, managed with `uv` | GA Agents SDK support; mature SDKs for every planned LLM provider |
| Web framework | FastAPI (served by `uvicorn`) with the Agents SDK's `microsoft-agents-hosting-fastapi` | Official Agents SDK host (released together with the aiohttp host, same shared request pipeline and JWT middleware); Pydantic-native; room for health and admin endpoints; same stack as our other FastAPI services |
| LLM | Provider-agnostic LLM layer. First provider: a LiteLLM proxy (base URL and API key), called with the `openai` SDK. Next phase: Ollama, Anthropic, OpenAI, OpenRouter | LiteLLM exposes an OpenAI-compatible API; the layer keeps the summarizer independent of any one provider (§4.1) |
| Chat history | Fetched on demand from Microsoft Graph (`GET /chats/{id}/messages`) with the RSC permission `ChatMessage.Read.Chat` | No chat data stored; includes messages from before Vy joined |
| Hosting | Company Kubernetes cluster (DevOps requirement) | Cluster has outbound internet access |
| Message delivery | **Open**: decided by the socket-mode spike (§6) | Inbound exposure is the main infrastructure question |
| Development process | Spec-Kit, one spec per feature (§7) | Specs, plans and tasks are reviewed before code |

## 3. Architecture

```
                 Microsoft cloud                                  Company Kubernetes
┌──────────────────────────────────────────┐            ┌───────────────────────────────────┐
│ Teams ──► Azure Bot Service / Teams ACS  │ ─deliver─► │ Vy (FastAPI + Agents SDK, 2+ pods)│
│                                          │            │   ├─ delivery: HTTP or socket     │
│ Microsoft Graph  ◄───────────────────────┼─ outbound ─┤   ├─ summarize pipeline           │
│ Bot Connector (replies) ◄────────────────┼─ outbound ─┤   └─ LLMProvider interface        │
└──────────────────────────────────────────┘            └──────────────┬────────────────────┘
                                                                        │ outbound
                                                                        ▼
                                                            LLM provider (LiteLLM first)
```

Flow of one request:

1. A user posts `@vy summarize the last 2 days` in a group chat.
2. The activity reaches Vy, over HTTPS or a socket (§5).
3. Vy acknowledges at once and sends a typing indicator (streaming isn't available in group chats).
4. In a background task, Vy fetches chat messages from Graph (paged, filtered by time) and cleans
   them up: HTML to text, system messages and Vy's own messages dropped, mentions resolved,
   attachments shown as placeholders.
5. Vy builds a transcript and summarizes it through the configured LLM provider. If the transcript is too long, Vy
   summarizes it in chunks, then combines the chunk summaries.
6. Vy posts the summary back to the chat as a proactive message: key points, decisions, action
   items with owners, open questions.

Acknowledging first and replying later is required: Bot Service waits about 15 s for an answer,
and socket mode waits 25 s.

## 4. Tech stack

| Layer | Choice |
|---|---|
| Web and agent runtime | `fastapi`, `uvicorn`, `microsoft-agents-hosting-core`, `microsoft-agents-hosting-fastapi`, `microsoft-agents-hosting-teams`, `microsoft-agents-authentication-msal`, `microsoft-agents-activity` |
| Socket mode (if adopted) | Transport ported from Microsoft's MIT-licensed `microsoft/teams.py` (`socket_mode/`), plus a Vy-owned adapter (§6) |
| Graph | `httpx` with MSAL client-credentials tokens (app-only, RSC) |
| LLM | Vy's own `LLMProvider` interface (§4.1). First adapter: `openai` SDK with `base_url` = LiteLLM; token budgeting per provider (`tiktoken` for OpenAI-compatible models) |
| Config and secrets | `pydantic-settings`; secrets from Kubernetes Secrets or the cluster's secret manager |
| Observability | `structlog` and OpenTelemetry; metadata only, never message content |
| Tests and code quality | `pytest`, `pytest-asyncio`, `respx`; `ruff` (lint and format), `pyright` (types) |
| Packaging and deployment | Docker image, Kubernetes manifests (Deployment, Service, NetworkPolicy, PodDisruptionBudget) |
| Identity | Single-tenant Entra app registration and bot registration; separate registrations for dev, staging and production |
| Dev tooling | Spec-Kit (`specify` CLI) with Claude Code; Microsoft 365 Agents Toolkit for app packaging |

### 4.1 LLM providers

The summarizer talks to one small interface, `LLMProvider` (for example `complete(messages, *, max_tokens) -> text`
plus a token-count helper), never to a vendor SDK directly. Which provider runs is configuration:
`VY_LLM_PROVIDER`, `VY_LLM_MODEL`, `VY_LLM_BASE_URL`, `VY_LLM_API_KEY`.

| Provider | Adapter | Phase |
|---|---|---|
| LiteLLM proxy | OpenAI-compatible adapter (`openai` SDK, `base_url` = the proxy) | 1a |
| OpenAI | Same OpenAI-compatible adapter, OpenAI's base URL | Next phase |
| OpenRouter | Same OpenAI-compatible adapter, OpenRouter's base URL | Next phase |
| Ollama | Same OpenAI-compatible adapter on Ollama's `/v1` endpoint (native client only if a needed feature is missing) | Next phase |
| Anthropic | Native adapter on the official `anthropic` SDK, not an OpenAI-compatible shim, so Claude-specific features (adaptive thinking, effort, prompt caching, refusal handling) stay available | Next phase |

So the next phase is mostly one new adapter (Anthropic) plus configuration presets and tests for the
other three. Each provider still needs its context window and token counting set per model, because
chunk sizes depend on them. Sending chat content to a cloud provider is a data-policy decision per
provider (§10). Ollama can keep it inside the company network.

## 5. Message delivery options

Microsoft pushes every message to the bot, so Vy needs a delivery path. All of these options use the
same application code. Only the delivery layer changes.

| Option | Inbound exposure on company network | Channels covered | Status |
|---|---|---|---|
| A. HTTPS endpoint through the DMZ: public DNS and TLS, an IP filter for `AzureBotService` ranges, ingress, then Vy | Yes, filtered to Microsoft IPs and authenticated by JWT | All (Teams, Outlook, others) | GA |
| B. Azure-hosted receiver that puts requests on a Service Bus queue, which Vy pulls from | None | All | GA building blocks; a small Azure footprint |
| C. Teams socket mode: Vy opens outbound sockets to Teams' Agent Communication Service | None | **Teams only** | Public preview; custom client (no Microsoft Python client for the Agents SDK) |

Key constraint: **Outlook and other non-Teams channels always deliver through Azure Bot Service to
an HTTPS endpoint.** Socket mode can't cover them. So before Phase 2, Vy needs Option A or B in any
case. The spike (§6) decides whether socket mode is worth running for Teams alongside it, or
whether one path (A or B) serves every channel.

## 6. Socket-mode spike (timeboxed)

**Goal:** prove or disprove that Vy, built on the Agents SDK, can receive Teams group-chat messages
over socket mode in our tenant. Also measure what running it would take.

**Timebox:** 5 working days. The result is a findings report and a go/no-go recommendation. It is
not production code.

**Design:**
- Port the transport-only modules of `microsoft/teams.py` `packages/apps/src/microsoft_teams/apps/socket_mode/`
  (`signalr.py`, `negotiate.py`, `connection.py`, `geo_socket.py`, `transport.py`, `types.py`,
  `envelope.py`, about 2,100 lines, MIT) into `vy/delivery/socket_mode/`. Keep Microsoft's copyright
  notice and pin the source commit.
- Write a Vy-owned adapter (about 150 lines) to replace `adapter.py`. For each envelope it validates
  `payload` into an Agents SDK `Activity` and builds a `ClaimsIdentity` (`aud`/`appid` = bot app ID,
  `serviceurl` from the activity). It then calls `adapter.process_activity(claims, activity, agent.on_turn)`
  and returns the reply frame: 200 to acknowledge, the invoke status and body for invokes, 500 on error.
- Get the token with `MsalAuth.get_access_token("https://api.botframework.com", ...)`, the same scope
  the SDK already uses for outbound calls.
- Choose the delivery mode with `VY_DELIVERY=http|socket`. Handlers are identical in both modes.

**Questions the spike must answer:**
1. Is socket mode enabled for our tenant and a new bot? (A 403 "not enabled" means no.)
2. Are group-chat @mentions delivered over the socket, with RSC permissions honoured?
3. Can the same bot registration use socket mode for Teams and HTTPS for other channels (Outlook)?
4. Does the Agents SDK reply path (proactive messages through `serviceUrl`) work unchanged with
   socket-delivered activities?
5. How does it behave across reconnects: rolling restarts with 2 replicas, token rotation at 60 min,
   network drops? Are messages lost, and how often?
6. What hardening is needed: host allowlists for `*.botapi.skype.com`, `*.service.signalr.net` and
   `serviceUrl` (`OutboundHostValidator`), deduplication on activity `id`, socket-health metrics per region?

**Exit criteria:**
- Go: questions 1, 2 and 4 pass, and the reconnect behaviour is acceptable for a pilot. Socket mode
  is then used for Teams, with Option A or B kept for Outlook and as a fallback.
- No-go: any of 1, 2 or 4 fails, or question 3 makes mixed delivery impossible. Option A or B is
  then used for all channels; the decision between them goes to DevOps and Security.

**Deliverables:** `specs/001-socket-mode-spike/` (spec, plan, tasks, research findings), a
throwaway branch with the prototype, and a decision record added to this plan.

## 7. Development process: Spec-Kit

Vy is built spec-first with [GitHub Spec-Kit](https://github.com/github/spec-kit), using its
Claude Code integration.

**Setup (once):**

```bash
uv tool install specify-cli
specify init --here --force --integration claude   # run on a clean branch; review the diff
specify extension add git                           # creates the numbered feature branch on specify
```

This adds `.specify/` (templates, scripts, constitution) and Claude Code skills under
`.claude/skills/speckit-*/`.

**Constitution** (`/speckit-constitution`). Proposed principles:
1. **Security and privacy first:** least-privilege permissions (RSC over tenant-wide permissions),
   no message content in logs, secrets only from the secret store, a summary never reveals content
   the requester can't see.
2. **Channel- and provider-agnostic core:** summarization and business logic never depend on a
   channel, delivery mode, or LLM vendor; channels, transports and LLM providers are adapters.
3. **Stateless by default:** no chat data stored unless a spec justifies it.
4. **Test-first for core logic:** preprocessing, chunking, prompt assembly and command parsing have
   unit tests before implementation; Graph and LLM providers are mocked at the HTTP layer.
5. **Observable:** every request is traceable by IDs, latency and token counts, without content.
6. **Simple and reversible:** prefer configuration switches (`VY_DELIVERY`, model name) over forks;
   record notable decisions in this plan.

**Per-feature loop**, run in Claude Code. Each step's output is reviewed and merged in its own pull
request before the next step runs:

```text
/speckit-specify  <what and why>
/speckit-clarify                 # optional: resolve open questions in the spec
/speckit-plan     <tech choices for this feature>
/speckit-checklist <focus area>  # optional: check requirement quality, e.g. security
/speckit-tasks
/speckit-analyze                 # optional: cross-check spec, plan and tasks
/speckit-implement               # one pull request per phase
/speckit-converge                # repeat implement/converge until "Converged"
```

The full routine (branch recreation after each squash merge, commit messages, quality gates, and a
worked example) is in the README's [Spec Kit workflow](README.md#spec-kit-workflow) section, the
backbone every feature follows.

**Feature backlog** (spec order):

| # | Spec | Summary |
|---|---|---|
| 001 | `socket-mode-spike` | Timeboxed spike from §6; findings and a delivery decision |
| 002 | `bot-foundation` | Agents SDK app, config, delivery abstraction (`http`/`socket`), command routing that later Teams features plug into, health endpoint, logging, Teams app manifest with RSC, dev bot registration |
| 003 | `chat-summary` | @mention handler, Graph history fetch, preprocessing, summarization through the `LLMProvider` interface (LiteLLM adapter) with chunking, acknowledge then reply proactively |
| 004 | `summary-commands` | Time windows (`last 3 days`), last N messages, `help`, default scope, guard rails (caps, rate limit, one summary per chat at a time) |
| 005 | `deployment` | Docker image, Kubernetes manifests, secrets, CI, delivery path from the spike decision, staging and production bots, observability |
| TBD | `llm-providers` | Next phase: Ollama, OpenAI and OpenRouter presets on the OpenAI-compatible adapter, a native Anthropic adapter, per-model limits (§4.1) |
| TBD | Phase 1b Teams features | To be added after feedback; one spec per feature |
| TBD | `outlook-channel` | Phase 2: Outlook (see §8), after the Teams features |

Spec-Kit numbers specs in the order they are created, so the specs after 005 get their numbers
when they are written.

## 8. Phase 2: Outlook

Starts after the Teams features ship: Phase 1a and the Phase 1b features still to be defined.
Its shape is settled in `/speckit-specify` and `/speckit-clarify` for the Outlook spec. Questions to
settle there:
- **Interaction model:** do users email or CC Vy (a mailbox through Azure Bot Service's email
  channel), or use Vy inside Outlook as a Microsoft 365 app? Check what the Agents SDK and Azure Bot
  Service currently support before deciding.
- **Data access:** which Graph mail permissions are needed (scoped as narrowly as possible, for
  example application access policies limited to Vy's mailbox) and what summary of an email thread
  looks like.
- **Delivery:** Outlook traffic comes through Azure Bot Service over HTTPS, so Option A or B (§5)
  must be in production by then.

Because the summarizer core is channel- and provider-agnostic (constitution principle 2), Phase 2 should mostly
add a channel adapter and a mail-history source.

## 9. Roadmap

| Step | Work | Output |
|---|---|---|
| 0 | Spec-Kit init, constitution, dev Entra app and bot registration, test group chat | `.specify/`, constitution, working dev bot |
| 1 | Spec 001: socket-mode spike | Findings and delivery decision |
| 2 | Specs 002–004: build chat summaries (Phase 1a) | Vy summarizing in a test chat |
| 3 | Spec 005: deploy to staging, then production; pilot with a few teams | Vy live in Teams |
| 4 | LLM providers spec: Ollama, Anthropic, OpenAI, OpenRouter | Provider chosen by configuration |
| 5 | Phase 1b: further Teams features (specs added after feedback); order against step 4 to be decided | To be defined |
| 6 | Outlook spec (Phase 2) | Vy in Outlook |

## 10. Security and compliance

- Single-tenant app registrations; separate identities per environment.
- RSC `ChatMessage.Read.Chat`: Vy reads only chats it's installed in; admin approval for RSC and
  custom app upload.
- No chat or email content stored or logged; only metadata telemetry.
- Chat content goes to the configured LLM provider. Approve each provider against the data policy
  before enabling it: a self-hosted provider (Ollama, or a LiteLLM proxy in front of in-house
  models) keeps content inside the network; OpenAI, Anthropic and OpenRouter send it outside.
- Inbound (if Option A): only `/api/messages` is exposed, filtered to `AzureBotService` ranges, and
  JWT-validated by the SDK. Outbound: only Microsoft identity, Bot Connector, Graph, and the enabled LLM provider hosts.
- Privacy edge case: members added to a chat without history must not get summaries of messages
  from before they joined (to be settled in spec 004).

## 11. Risks and open questions

| Risk or question | Mitigation or owner |
|---|---|
| Socket mode is preview, and a custom client isn't supported by Microsoft | Spike first; keep Option A or B ready; pin the ported code and track upstream |
| RSC consent for group chats may be disabled in the tenant | Confirm with the M365 admin in step 0 |
| Long chats exceed the LLM context | Caps (days or messages), chunked summarization, configurable model |
| Graph throttling (429) | Retries with backoff, per-chat rate limit |
| Model and context window of each LLM provider | To confirm per provider; sets the chunk size |
| Summary language (match the chat, or fixed) | To settle in spec 003 |
| Default scope of `@vy summarize` | To settle in spec 004 |
| Which further Teams features (Phase 1b), and in what order | Waiting on stakeholder feedback; added to §1 and §7 when known |

## 12. References

- Microsoft 365 Agents SDK (Python): https://github.com/microsoft/Agents-for-python
- Receive all conversation messages with RSC: https://learn.microsoft.com/microsoftteams/platform/bots/how-to/conversations/channel-messages-with-rsc
- Agent connectivity (HTTPS vs socket mode): https://learn.microsoft.com/microsoftteams/platform/agents-in-teams/agent-connectivity
- Connect an agent to Teams without an SDK (socket protocol): https://learn.microsoft.com/microsoftteams/platform/agents-in-teams/connect-agent-without-sdk
- Teams SDK for Python (socket-mode reference implementation, MIT): https://github.com/microsoft/teams.py
- Spec-Kit: https://github.com/github/spec-kit
