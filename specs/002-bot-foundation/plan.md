# Implementation Plan: Bot foundation

**Branch**: `002-bot-foundation` | **Date**: 2026-12-29 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/002-bot-foundation/spec.md`

**Note**: This file is filled in by the `/speckit-plan` command. Its decisions are in [research.md](research.md), cited as R1 to R27.

## Summary

Vy becomes one service that receives Teams activities by one of two delivery paths and hands them to the same handling code. The handling code checks every activity in one fixed order, drops what is not addressed to Vy without a trace, and routes the rest to commands that later features register. Around it are the guards, the settings, health, a safe stop, the image and the Teams app manifest. The feature ends with a walking skeleton in staging, which on the socket path also measures the loss on requests that spec 001's decision asks for.

The approach, in five points:

1. **A core with a checked boundary** (R1, R2). `vy_agent.core` holds Vy's own activity type, the order of checks, the addressed check, text clean-up and the command registry. It imports no channel SDK, transport or vendor client, and a check in the commit hook and in CI keeps it so.
2. **One delivery interface with two calls** (R2, R3). `admit` runs the checks up to the arrival log; `handle` runs the rest after the activity is acknowledged, as a tracked task that replies proactively.
3. **Every outbound client built in one place** (R5, R6, R7), verified against certificate authorities shipped with Vy, with a time limit, bound to the hosts its token is for. Vy builds its own sign-in client, and gives the Agents SDK a reply client that keeps its connection.
4. **A socket host around Microsoft's transport, copied unchanged** (R13 to R15). It attaches at the transport's public seams only. It holds an activity that arrives before its connection is ready, and pods hand connections over through records in Redis, with no listener between pods.
5. **A switch, a store and a stop that fail safely** (R9 to R11, R17): a decline switch read from a mounted file, deduplication that falls back to the pod when Redis is down, and a stop that works from the process's first line.

## Technical Context

**Language/Version**: Python 3.12 or newer (`.python-version` says 3.12), managed with uv and a committed `uv.lock`

**Primary Dependencies**: FastAPI on uvicorn; the Microsoft 365 Agents SDK 1.10.0 (`microsoft-agents-activity`, `-hosting-core`, `-hosting-fastapi`, `-hosting-msteams`, `-authentication-msal`, upgraded as one set); MSAL; `httpx` for Graph; `redis` (asyncio client); `pydantic-settings`; `structlog`; for the socket path Microsoft's transport copied from `microsoft/teams.py`, which needs `websockets` and `httpx2`. New dependencies are named and justified in R26

**Storage**: Redis for shared metadata only: deduplication claims and, on the socket path, connection state. Every record expires. No content is stored ([contracts/shared-state.md](contracts/shared-state.md))

**Testing**: pytest with pytest-asyncio and coverage (floor 90%), `respx` for Graph and sign-in, `fakeredis` for the store, and local stand-ins for Teams' socket service, the reply service and Bot Service's signing keys. No test connects to Teams (R23)

**Target Platform**: a Linux container on Kubernetes, at least two pods. Local work runs natively on Linux, macOS and Windows

**Project Type**: a web service, in the src layout, one distribution (`vy_agent`)

**Performance Goals**: 95% of `echo` requests answered within 3 seconds of being sent (SC-001). An activity is acknowledged before any handler runs, within Bot Service's 15 s or the envelope's deadline. A message that is not addressed to Vy costs no I/O in production

**Constraints**: no inbound access on the socket path; at most four connections a region, and three pods until four are shown safe (FR-056); a store call is limited to 0.5 s; a stop fits the pod's grace period; no content in logs, counts or shared state; nothing listens beyond loopback in the local mode

**Scale/Scope**: two or three pods; every message of every conversation Vy is installed in arrives, and few are addressed to it; 75 functional requirements, 17 success criteria, 6 user stories; this feature has two commands, both diagnostic

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

Checked against constitution 1.3.0, before research and again after the design. No content rule is touched, and nothing needs an amendment.

Checked again on 30 December 2026, for the two agents' change (R27). The profile, the list of the investigator's users and its check read no content, store nothing, add no permission and send no credential anywhere new, so principles I, IV and VI hold as the table says, and the check is one more guard under principle I. Nothing needs an amendment for this feature. The amendment that PLAN.md §1 names is for case data and comes before spec 009; R27 notes one sentence it should carry for the local mode.

Re-checked against constitution 1.4.0 on 31 December 2026, as its governance asks of open plans, and against the amendment's text as merged after its reviews. The table's conclusions stand. What the amendment adds meets this feature in four places, and it complies in each: the assistant refuses to start with a case setting (FR-072); the investigator answers only its users, checked by Vy on every message addressed to it, and acts on no card's action, since this feature handles no invoke (FR-073); the local mode's skipping of that check is now the constitution's own rule; and a person's directory object ID is in no log, count or shared state of this feature (FR-073). The rules on case data, on an agent's posts and a provider, on the focus case, and on what the off switch stops have nothing to apply to here: this feature reads no case data, calls no model, stores no such record and posts nothing unasked.

| Principle | Status | How |
|---|---|---|
| I. Security and Privacy First | complies | Every activity is authenticated by its path before an `Inbound` exists: the Bot Service token on HTTPS, the connection Vy opened on the socket (R2, R8, R13). The tenant check and the allowed-conversations guard are steps 2 and 3 of one order (FR-066). Outbound clients are bound to their hosts, and a credential goes only to the host it was issued for (R6). TLS to Microsoft's hosts is verified against a shipped list, whatever the environment says (R7). The manifest asks for the two resource-specific permissions and no tenant-wide one (R22). The store requires authentication and TLS except on loopback (R9). The local mode is the absence of credentials on loopback outside a cluster, and no setting grants it (R19). Tests and the walking skeleton use made-up content |
| II. Content Vy Reads Is Untrusted Input | complies | No model is called in this feature. The text of a command is data: the router matches one word against registered names and guesses nothing, and a reply is plain text with no entities, so what a person typed can't become a mention or a card (R20, [contracts/commands.md](contracts/commands.md)). The rules on model output, evaluation sets and interpretation have nothing to apply to here |
| III. Channel- and Provider-Agnostic Core | complies | `vy_agent.core` is the core's package path, fixed by this feature. An import-linter contract forbids it the channel SDKs, the transports and the vendor clients, directly or through another module, in the commit hook and in CI (R1). Both delivery paths and a later relay are implementations of one interface. No LLM provider is touched |
| IV. Stateless by Default | complies | Shared state is IDs and states that expire: a claim is a key with a constant value, connection state holds pod IDs and connection IDs (R10, R15). A message's text is in memory only while it is handled. A handler's reply reference is in memory for the life of its task (R3). No preference is stored in this feature. A request accepted ends in a reply or the fixed error, and a stopping pod logs by ID what it could not finish |
| V. Automated Quality Gates | complies | Every gate stays as it is. This feature adds the import check, the image job and a job that runs one test on three platforms. Tests are requested for every story, and for the core's logic they come before the code (the spec's Testing section). Graph and sign-in are mocked at the HTTP layer. The copied transport is left out of lint, types and coverage in each tool's configuration, with the reason: see Complexity Tracking |
| VI. Observable Without Content | complies | A request is traced by its IDs, its outcome and its times. Log lines carry only listed fields, none of which is text, a name, an address or a token, and libraries' own messages are not passed through (R18). The canary pushes a marker through five cases with the arrival log on (FR-029). Token counts have nothing to apply to. Retention and access are spec 006's, as the spec's assumptions say |
| VII. Simple, Configurable, Reversible | complies | Each new dependency is named and justified (R26). The delivery path is a setting, and HTTPS, Microsoft's recommended path, is its default. Socket mode, a preview, is used because the decision recorded in PLAN.md §6 requires it. Every setting is read by one `Settings` class and documented in `.env.example` with the safe local choice as its default (R19). No setting switches off a control of principle I or II. The decline switch works within minutes with no new image (R11) |

**Technology Constraints**: all followed. FastAPI with the Agents SDK; Graph over `httpx` with app-only tokens; Redis for shared metadata; the named gates; Kubernetes with at least two instances. The copied transport brings `httpx2` for its own negotiate calls, which is not a second client for Graph.

**Development Workflow**: followed. This is the design pull request of the feature; `/speckit-tasks` and `/speckit-analyze` add to it or follow it.

## Project Structure

### Documentation (this feature)

```text
specs/002-bot-foundation/
├── spec.md
├── checklists/
│   └── requirements.md
├── plan.md              # this file
├── research.md          # decisions R1 to R27, and what is still to confirm
├── data-model.md        # what Vy holds in memory and shares between pods
├── quickstart.md        # how to validate the feature, from a clone to staging
├── contracts/
│   ├── settings.md          # every VY_* setting
│   ├── commands.md          # the delivery interface, command registration, fixed lines
│   ├── http.md              # the messaging endpoint, the health listener, the probe
│   ├── shared-state.md      # keys, operations and the handover's sequence
│   └── logs-and-counts.md   # log fields, events and counts
└── tasks.md             # written by /speckit-tasks, not by this command
```

### Source Code (repository root)

```text
src/vy_agent/
├── __init__.py
├── __main__.py              # the entry point: the stop handler first, then everything else (R17)
├── app.py                   # the composition root: settings, adapters, the delivery path, the stop sequence
├── settings.py              # the one Settings class (R19)
├── pod.py                   # a pod's name for itself
├── core/                    # the checked boundary (R1): no SDK, transport or vendor client
│   ├── inbound.py           # Inbound, Admission, Outcome, Request
│   ├── handling.py          # admit and handle: the order of checks (FR-066)
│   ├── addressed.py         # the addressed check (FR-004, FR-067)
│   ├── text.py              # removing Vy's mention and quote placeholders (FR-006)
│   ├── commands.py          # the registry and the router (FR-007, FR-008)
│   ├── updates.py           # a messageUpdate handled as the message (FR-054, FR-055)
│   ├── inflight.py          # the tasks handling a request (FR-026)
│   ├── once.py              # a line at most once an hour for a key, from a table of a fixed size
│   └── ports.py             # StateStore, DeclineSwitch, Counts, ArrivalLog, Replier
├── teams/                   # the channel adapter
│   ├── inbound.py           # the SDK's Activity to Inbound
│   ├── turn.py              # the turn function each path calls; the proactive Replier on the SDK's adapter
│   └── manifest.py          # filling the manifest template (R22)
├── delivery/
│   ├── http/
│   │   ├── messaging.py     # POST /api/messages, its limits and its answers (R8)
│   │   ├── token.py         # Vy's own check of Bot Service's token (R8)
│   │   └── server.py        # uvicorn embedded, without its own signal handlers
│   └── socket/
│       ├── host.py          # envelopes in, reply frames out; the transport's seams (R13)
│       ├── hold.py          # holding an activity for its ready frame (R14)
│       ├── frames.py        # the socket wrapper: admit, frame counts, silences, the size limit
│       ├── handover.py      # standing by, taking over, giving away, waiting for quiet (R15)
│       └── transport/       # Microsoft's seven files, copied unchanged, with LICENSE and README
├── outbound/                # every outbound client is built here (R6)
│   ├── trust.py             # the bundled authorities and the check at start (R7)
│   ├── hosts.py             # the allowed hosts, and which token goes to which
│   ├── sign_in.py           # the MSAL client and the SDK's token-provider protocols (R5)
│   ├── reply.py             # the client factory given to the SDK's adapter
│   ├── socket.py            # the negotiate client and the socket factory of the socket path
│   └── graph.py             # the Graph client and the two reads of `read`
├── state/
│   ├── redis_store.py       # StateStore on Redis, with its Lua scripts (R9)
│   ├── local_store.py       # StateStore inside the process, for development and as the fallback
│   ├── fallback.py          # the shared store, and the pod's own while it is unavailable (FR-010)
│   └── keys.py              # the keys' prefix, the bot's digest as a hash tag, a claim's digest
├── guards/
│   ├── decline.py           # the switch's file and its states (R11)
│   ├── local_mode.py        # no credentials, loopback only, not in a cluster (FR-018)
│   └── users.py             # the investigator's users, and the assistant's pass for everyone (FR-073, R27)
├── health.py                # /livez, /readyz and the probe subcommand (R16)
├── observability/
│   ├── logging.py           # structlog with the field list (R18)
│   └── counts.py            # the registry and its log line
└── commands/
    ├── echo.py
    └── read.py

tests/
├── core/                    # written before the code they cover (constitution principle V)
├── teams/
├── delivery/
│   ├── http/
│   └── socket/
├── outbound/
├── state/                   # one contract suite, run against both stores
├── guards/
├── standins/                # Teams' socket service, the reply service, signing keys, a TLS host, the silent proxy, a store that loses an answer
├── test_settings.py         # FR-023 and every rule of the settings contract
├── test_startup.py          # the refusals to start
├── test_health.py           # FR-027, FR-038
├── test_stop.py             # FR-026, FR-039
├── test_registration.py     # FR-008
├── test_canary.py           # FR-029
├── test_import_boundary.py  # FR-032, SC-010
├── test_manifest.py         # FR-033, FR-034
├── scripts/                 # the walking skeleton's two scripts, on made-up logs
└── trials/                  # the trials of the success criteria, marked `trials`

teams/
├── manifest.template.json
└── color.png, outline.png   # placeholder icons

scripts/
├── ci/
│   ├── image.sh             # build, run, probe, stop, scan (R21)
│   ├── imports.sh           # the boundary check, as CI's lint job runs it
│   ├── platforms.sh         # the dead-connection test, on each developer platform
│   └── transport_drift.sh   # the copied transport against Microsoft's latest release, on a schedule (R13)
└── skeleton/
    ├── delivery_record.py   # FR-062
    └── loss_run.py          # FR-070

Dockerfile                   # Vy's own image (R21)
docs/
├── bot-registration.md      # FR-035, FR-036: registrations, pre-installing, socket mode's needs
├── socket-mode.md           # FR-045, FR-051, FR-056, FR-059: regions, grace period, the limit, scaling down
└── walking-skeleton.md      # FR-063: what the staging run showed for any tenant
```

**Structure Decision**: a single project in the existing src layout. The core is one package whose path this feature fixes, `vy_agent.core`, and each adapter is a sibling package, so the boundary of constitution principle III is a rule about one directory. The delivery paths sit under `delivery/` behind one interface, and the copied transport has a folder of its own under the socket path, with its licence, so that a later copy replaces that folder and nothing else. Kubernetes manifests are not in this repository in this feature (the spec's assumptions): the walking skeleton is deployed with the staging deployment's own.

## Where each group of requirements is designed

| Requirements | Decisions | Contract |
|---|---|---|
| Receiving and routing (FR-001 to FR-012, FR-066, FR-067) | R1 to R4, R10, R12 | [commands.md](contracts/commands.md) |
| Guards (FR-013 to FR-022, FR-068, FR-071) | R3, R5 to R7, R11, R19 | [settings.md](contracts/settings.md), [http.md](contracts/http.md) |
| Configuration (FR-023, FR-024) | R19 | [settings.md](contracts/settings.md) |
| Starting, stopping and observing (FR-025 to FR-029, FR-044) | R5, R16 to R18 | [http.md](contracts/http.md), [logs-and-counts.md](contracts/logs-and-counts.md) |
| Image, checks and the boundary (FR-030 to FR-032) | R1, R21 | |
| The Teams app and its registrations (FR-033 to FR-036) | R22 | |
| The HTTPS path (FR-037 to FR-040) | R8 | [http.md](contracts/http.md) |
| The socket path (FR-041 to FR-059, FR-069) | R13 to R16 | [shared-state.md](contracts/shared-state.md), [settings.md](contracts/settings.md) |
| The walking skeleton (FR-060 to FR-065, FR-070) | R20, R24 | [quickstart.md](quickstart.md) |

## Order of work

For `/speckit-tasks`, which writes the phases. The order follows the spec's priorities, and each line can be reviewed and merged by itself.

1. **Setup**: the package layout, the settings, logging and counts, the boundary check, the dependencies of R26.
2. **Foundation**: the core's types and ports, the two stores and their contract tests, the outbound clients and the sign-in client.
3. **US1**: the order of checks, the addressed check, text clean-up, the registry and `echo`, on the HTTPS path in the local mode.
4. **US2**: token validation, the tenant check, the allowed-conversations guard, the decline switch, the reply-host check.
5. **US3**: the check of TLS at start, health, the stop sequence, the image and its CI job.
6. **US4**: the copied transport, the host, the hold, the update rule on the socket path, the handover, readiness.
7. **US5**: the README's local path, the dev bot's documentation, the manifest template.
8. **US6**: `read`, the two scripts, the documentation of socket mode, then the run in staging.

Of the fourteen facts still to confirm (the end of [research.md](research.md)), a fact about a library is confirmed by the first task that relies on it. A fact about Teams can be confirmed only against Teams: by a developer's own dev bot once the socket path exists, by the run in staging, or by the first deployment on the HTTPS path.

## The prototype

This design has taken from `spikes/socket-mode/` what it needs (R25). It was removed from `dev` on 30 December 2026, in a pull request of its own, as PLAN.md §6 says.

## Complexity Tracking

> **Fill ONLY if Constitution Check has violations that must be justified**

No principle is violated. One entry is recorded so that a reviewer other than the author looks at it, since it touches a rule of principle V.

| Violation | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| A folder under `src/` is left out of Ruff, pyright, Semgrep and coverage: `src/vy_agent/delivery/socket/transport/`. Principle V forbids leaving out first-party code under `src/` | The folder is Microsoft's code, copied unchanged (FR-042). It is not first-party code, and each tool's configuration says so beside the exclusion. Its behaviour is tested through Vy's host, against the stand-in. The copy is also outside every vulnerability scan, since it is not a package: a scheduled CI job compares the seven files with the same files at the latest release of `microsoft/teams.py` and fails when they differ, and Semgrep is run once over the copy when it is added (R13) | Fixing its findings would change the files, against FR-042, and every later copy would lose the fixes. Keeping it outside `src/` would need a second package for seven files that only the socket path imports |
