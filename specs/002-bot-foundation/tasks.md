---

description: "Task list for the bot foundation (002)"
---

# Tasks: Bot foundation

**Input**: Design documents from `/specs/002-bot-foundation/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/, quickstart.md

**Tests**: Tests are always requested (constitution Principle V; the spec states it under Testing). Every user story gets test tasks, and for core logic (the addressed check, placeholder removal, command routing, deduplication, the `messageUpdate` rule) they come before the implementation tasks they cover. Microsoft Graph and the sign-in service are mocked at the HTTP layer. No test connects to Teams.

**Organization**: Tasks are grouped by user story, in the spec's order of priority, so that each story can be implemented, tested and merged by itself.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel (different files, no dependency on an unfinished task)
- **[Story]**: the user story a task belongs to (US1 to US6)
- After a task, in brackets: the requirements it implements and the decisions of `research.md` it follows
- "Fact N" is a row of the table "To confirm in implementation" at the end of `research.md`. A task that confirms a fact writes the result into that row, and takes the row's fallback if the fact fails. A fact that fails also opens again every item of `checklists/security.md` that says it rests on that fact; the marks there are the maintainer's to change

## Path Conventions

Single project in the src layout: `src/vy_agent/`, `tests/`, `scripts/`, `teams/` and `docs/` at the repository root, as in plan.md's source tree. A CI workflow is named by its file; its logic is in `scripts/ci/<job>.sh`.

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: the package layout, the dependencies and the checks every later phase runs under

- [X] T001 Create the package layout of plan.md under `src/vy_agent/` (`core/`, `teams/`, `delivery/http/`, `delivery/socket/`, `outbound/`, `state/`, `guards/`, `observability/`, `commands/`) and the matching folders under `tests/`, each with an `__init__.py`; keep `src/vy_agent/__init__.py` free of imports (R1, R17)
- [X] T002 Declare the dependencies of R26 in `pyproject.toml` (`websockets`, `httpx2`, `msal`, `requests`, `aiohttp`, `certifi`, `uvicorn`, `pyjwt[crypto]`; `import-linter` and `fakeredis[lua]`, which runs the store's scripts, for development) and update `uv.lock`
- [X] T003 Add the import-linter contract for `vy_agent.core` under `[tool.importlinter]` in `pyproject.toml`, the script `scripts/ci/imports.sh`, and a local hook in `.pre-commit-config.yaml` (FR-032, R1)
- [X] T004 Add the pytest marker `trials` in `pyproject.toml`, leave it out of the commit hook's run in `.pre-commit-config.yaml`, and run it in `scripts/ci/pytest.sh` (R23)
- [X] T005 Leave `src/vy_agent/delivery/socket/transport/` out of Ruff, pyright and coverage in `pyproject.toml` and out of Semgrep in `.semgrepignore`, each with its reason beside it (FR-042, plan.md "Complexity Tracking")
- [X] T006 [P] Rewrite `.env.example` with every setting of contracts/settings.md and its default, keeping the LLM settings of spec 003 (FR-023)
- [X] T007 Create the entry point `src/vy_agent/__main__.py` with `main()` and its subcommands' skeleton, point `[project.scripts]` at it in `pyproject.toml`, and replace the placeholder and its test in `tests/test_smoke.py` (R17)

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: settings, logs, counts, the core's types, the two stores and the outbound clients, which every story uses

**⚠️ CRITICAL**: no user story work starts until this phase is complete

- [X] T008 [P] Write the tests of every rule of contracts/settings.md in `tests/test_settings.py`: the environment's and the delivery's values, all three credentials or none, the local mode's refusals, `production` with a list and with no credentials, the list's form, the claim's life against the update window, the grace period's default for each delivery path and its being required in socket mode outside `development`, the store's address with and without a query string, and an error that names the setting and never a value (FR-015, FR-016, FR-018, FR-023, FR-024, R19)
- [X] T009 Implement `Settings` and the formatting of its errors in `src/vy_agent/settings.py` (FR-023, R19)
- [X] T010 [P] Write the tests of the log's field list and of the silencing of libraries' messages, the copied transport's loggers included, in `tests/observability/test_logging.py` (FR-028, R18)
- [X] T011 Implement `src/vy_agent/observability/logging.py`: one JSON line for each event, only the fields of contracts/logs-and-counts.md, libraries' messages replaced by the logger's name and the exception's type, an unhandled exception written as its type and place (FR-028, R18)
- [X] T012 [P] Write the tests of the counts' registry in `tests/observability/test_counts.py` and implement `src/vy_agent/observability/counts.py`, with the counts and labels of contracts/logs-and-counts.md and a `counts` line at an interval and at stop (R18)
- [X] T013 [P] Define `Inbound`, `Admission`, `Outcome` and `Request` in `src/vy_agent/core/inbound.py` as data-model.md gives them, citing `Inbound.kind`, `Inbound.conversation_kind`, `Inbound.sender_kind`, `Inbound.created_at`, `Admission` and `Outcome` (R2)
- [X] T014 [P] Define the core's interfaces `StateStore`, `DeclineSwitch`, `Counts`, `ArrivalLog`, `Replier`, `Handling`, `Delivery` and `Commands` in `src/vy_agent/core/ports.py` (contracts/commands.md, contracts/shared-state.md)
- [X] T015 Write the contract tests of `StateStore.claim` in `tests/state/test_store_contract.py`, run against Redis's stand-in, against the store inside the process, and against a real Redis when `VY_TEST_REDIS_URL` names one: one claim wins, two at the same instant, expiry, and one ID from two conversations is two activities (FR-009, SC-004, R10)
- [X] T016 [P] Implement the store inside the process in `src/vy_agent/state/local_store.py`, bounded by count and by the claim's life (FR-010, R9)
- [X] T017 Implement `src/vy_agent/state/redis_store.py`: the connection built from the address's parts with the certificate and the host name verified, `VY_STATE_CA_FILE`, the key's prefix and hash-tag digest, the 0.5 s limit, and `claim` on the digest of the two IDs (FR-009, FR-024, R9, R10, contracts/shared-state.md)
- [X] T018 [P] Write the tests of the TLS context and of the binding of clients to hosts in `tests/outbound/test_trust.py` and `tests/outbound/test_hosts.py`: only the bundled authorities, the environment's trust and proxy settings ignored, an HTTP redirect never followed, a call outside a client's hosts refused before it is sent and named once an hour, each token only to its own host, the bot token never to a SignalR host (FR-019, FR-020, SC-016, R6, R7)
- [X] T019 Implement `src/vy_agent/outbound/trust.py`: one TLS context from the bundled authorities, and the check at start that stops Vy for a certificate that does not verify and reports a host it can't reach (FR-020, R7)
- [X] T020 Implement `src/vy_agent/outbound/hosts.py`: each client's hosts and token, the parse of a reply address, and the refusal of a call outside the set (FR-019, R6)
- [X] T021 [P] Write the tests of sign-in in `tests/outbound/test_sign_in.py`: the first token fetched in a worker thread with a time limit, every later fetch the same way, renewal ahead of expiry, the environment's trust settings ignored (FR-021, FR-044, R5)
- [X] T022 Implement `src/vy_agent/outbound/sign_in.py`: the MSAL client on a session of Vy's own, and the Agents SDK's connection and token-provider protocols on top of it (FR-044, R5)
- [X] T023 Confirm fact 4, then implement the client factory for the SDK's adapter in `src/vy_agent/outbound/reply.py` on one shared connector, with a test in `tests/outbound/test_reply.py` that two turns use one connection to the reply host (FR-021, R6)
- [X] T024 Confirm fact 8, then write the stand-in that stops passing bytes without closing in `tests/standins/silent_proxy.py` and the test of a dead idle connection for each outbound client in `tests/outbound/test_dead_connection.py` (FR-021, SC-009, R23)
- [X] T025 Add `scripts/ci/platforms.sh` and the CI workflow `platforms.yml`, which run T024's test natively on Linux, macOS and Windows; the workflow's actions are pinned by commit, and anything it downloads is checked against its release checksum (constitution, Technology Constraints) (FR-021, SC-009)

### Added with the two agents (30 Dec 2026): a pull request of their own, before Phase 3, so that the investigator never runs with a check that passes everyone

- [X] T129 [P] Write the tests of the profile and of the investigator's list in `tests/test_settings.py`: `VY_PROFILE`'s two values, its default and a value Vy doesn't know; the list's entries as directory object IDs read in lower case; an investigator with credentials and an empty list, or an entry of another form; the list ignored in the local mode; the assistant with `VY_AGENT_ALLOWED_USERS`, with `VY_ASSISTANT_APP_ID` and with a setting that begins `VY_CASE_`, in the environment and in the settings file; the investigator with `VY_INVESTIGATOR_APP_ID`; a refused name written in lower case, and one whose value is white space alone, which is not set; a message that names the setting, says where such a name can come from, and never shows a value; and the log's line, which has the name in upper case, or the prefix that matched where the name has not a setting's form (FR-072, FR-073, contracts/settings.md)
- [X] T130 Implement `VY_PROFILE`, `VY_AGENT_ALLOWED_USERS` and the refusal of the other profile's settings in `src/vy_agent/settings.py`, and add both settings to `.env.example`, with a line that says one file can't serve both agents, since each refuses the other's settings, and say once in a refusal's message, in a cluster, that a Service of the namespace may have set a name (FR-023, FR-072, FR-073, R19, R27)
- [X] T131 [P] Write the tests that every line written once the settings are read carries its profile, and that a refusal to start over a setting carries the pod's ID alone, while one over a host carries the profile, in `tests/observability/test_logging.py` and `tests/test_smoke.py`, then add the field `profile` with its two values to `src/vy_agent/observability/logging.py` and pass the profile from `src/vy_agent/__main__.py` (FR-074, R18, contracts/logs-and-counts.md)
- [X] T132 [P] Add `Inbound.sender_object_id`, `Request.requester_object_id` and the outcome `not_a_user` to `src/vy_agent/core/inbound.py` as data-model.md gives them, the interface `Users` to `src/vy_agent/core/ports.py`, and the reason `not_a_user` to the count `dropped` in `src/vy_agent/observability/counts.py`, each with its test (FR-073, R27; data-model.md `Inbound.sender_object_id`, `Request.requester_object_id`, `Outcome`)
- [X] T133 [P] Write the tests of the investigator's users in `tests/guards/test_users.py`: a sender on the list, one off it, one with no directory object ID, an ID given in upper case, the assistant's which passes everyone, and the local mode's which passes everyone (FR-073; data-model.md `Inbound.sender_object_id`)
- [X] T134 Implement the investigator's users in `src/vy_agent/guards/users.py` from the settings (FR-073, R27)

**Checkpoint**: settings, logs, both stores and the sign-in and reply clients exist and are tested; the socket's clients and Graph's join the same tests in their own phases (T081, T101); the stories can begin

---

## Phase 3: User Story 1 - A message addressed to Vy is answered, and no other message leaves a trace (Priority: P1) 🎯 MVP

**Goal**: on a developer's machine, with no credentials and on loopback only, Vy answers `echo` when it is addressed and drops every other message without a trace

**Independent Test**: send Vy made-up activities of each kind of the story's scenarios through the messaging endpoint in the local mode, and check its replies, its log and its store

### Tests for User Story 1 (required) ⚠️

> Write these first and see them fail

- [X] T026 [P] [US1] Write the tests of the addressed check in `tests/core/test_addressed.py`: a mention entity with Vy's ID, text that only reads like a mention, the one-on-one chat, a sender that is an app, several mentions (FR-004, FR-067; data-model.md `Inbound.mentioned_ids`, `Inbound.sender_kind`)
- [X] T027 [P] [US1] Write the tests of text clean-up in `tests/core/test_text.py`: Vy's mention removed, each quote placeholder removed only when its ID is among the quoted-reply entities, wherever it sits and however many, any other tag kept (FR-006; data-model.md `Inbound.quoted_ids`, `Inbound.own_mention_texts`)
- [X] T028 [P] [US1] Write the tests of the registry and the router in `tests/core/test_commands.py`: one word without regard to case, nothing guessed, a name registered twice is an error, an unknown word gets the line that lists the names (FR-007, FR-008)
- [X] T029 [P] [US1] Write the tests of the order of checks in `tests/core/test_handling.py`: steps 5 to 9 and each outcome of data-model.md `Outcome`, step 6a against a stand-in for `Users`, whose refusal gets no reply and no claim, is counted, and is logged at most once an hour for a requester, no line for an unaddressed message as production, a duplicate, an activity with no ID, a handler that fails or outlives its limit, and the `request` line with its IDs and times (FR-005, FR-009 to FR-012, FR-028, FR-066, FR-073)
- [X] T030 [P] [US1] Write the tests of the Teams adapter in `tests/teams/test_inbound.py`: each made-up activity becomes the `Inbound` data-model.md describes, the sender's directory object ID is read in lower case and is missing where the activity carries none, an activity recorded from the Agents Playground itself, with its field names and made-up values, gives a person and not an app (fact 15), and one with no type or no conversation is refused (R2; data-model.md `Inbound.sender_kind`, `Inbound.sender_object_id`, `Inbound.conversation_kind`, `Inbound.created_at`)

### Implementation for User Story 1

- [X] T031 [P] [US1] Implement the addressed check in `src/vy_agent/core/addressed.py` (FR-004, FR-067)
- [X] T032 [P] [US1] Implement text clean-up in `src/vy_agent/core/text.py` (FR-006)
- [X] T033 [P] [US1] Implement the registry and the router in `src/vy_agent/core/commands.py`, with the fixed lines of contracts/commands.md (FR-007, FR-008)
- [X] T034 [P] [US1] Implement the table of requests in flight in `src/vy_agent/core/inflight.py` (FR-026, R3; data-model.md "In-flight table")
- [X] T035 [US1] Implement `admit` and `handle` in `src/vy_agent/core/handling.py`: the order of FR-066, step 6a asked of `Users` with its count and its line at most once an hour for a requester from a bounded table, an activity with no ID dropped as data-model.md `Inbound.id` says, the claim after the addressed check, the fixed error for a handler that fails, and the time limit of a handler's task (FR-005, FR-009 to FR-012, FR-066, FR-073, R2, R3, R27)
- [X] T036 [US1] Implement the Teams adapter in `src/vy_agent/teams/inbound.py`, with the rule for `Inbound.sender_kind` that data-model.md gives, and `Inbound.sender_object_id` (R2, R27)
- [X] T037 [US1] Confirm facts 2 and 3 against a stand-in for the reply service in `tests/standins/reply_service.py`, then implement the turn function and the proactive `Replier` in `src/vy_agent/teams/turn.py`: text format plain, no entities, and the SDK's default error handler replaced (FR-003, FR-012, R3, R4, contracts/commands.md)
- [X] T038 [US1] Confirm fact 7, then implement the embedded server in `src/vy_agent/delivery/http/server.py` and `POST /api/messages` in `src/vy_agent/delivery/http/messaging.py` for the local mode: acknowledge with 202, then handle; 400 and 501 as contracts/http.md gives them (FR-001, FR-002, FR-003, FR-037, R8)
- [X] T039 [P] [US1] Implement `echo` in `src/vy_agent/commands/echo.py`, registered only outside production (FR-060, R20)
- [X] T040 [US1] Implement the composition root in `src/vy_agent/app.py` and run it from `src/vy_agent/__main__.py`: settings, logs with the profile, counts, the store, the registry, the profile's `Users` from `src/vy_agent/guards/users.py`, and the delivery path that `VY_DELIVERY` names (FR-001, FR-002, FR-074)
- [X] T041 [US1] Write the story's scenarios 1 to 7 as tests through the messaging endpoint in `tests/delivery/http/test_us1_scenarios.py` (US1)
- [X] T042 [US1] Write the trials in `tests/trials/test_unaddressed.py` (1,000 unaddressed messages, as production and not) and `tests/trials/test_duplicates.py` (1,000 duplicates to one pod and to two at once, and one ID from two conversations) (SC-002, SC-004)

**Checkpoint**: `uv run vy-agent` answers `echo hello` from the Playground on loopback (quickstart.md part 1)

---

## Phase 4: User Story 2 - Vy acts only for its own tenant and only where it is allowed (Priority: P1)

**Goal**: every activity is authenticated, from Vy's own tenant and, outside production, from a listed conversation; an operator can make Vy decline everything

**Independent Test**: start Vy under each configuration of the story and send it activities that must be refused; none reaches a handler, and Vy refuses to start where it must

### The token check: a pull request of its own, with a security review

- [ ] T043 [US2] Read Microsoft's rules for a token from Bot Service and write one test for each rule, with a stand-in for Bot Service's signing keys in `tests/standins/signing_keys.py`, in `tests/delivery/http/test_token.py`: a valid token; none; another audience; a token signed by a stand-in for the tenant's sign-in service with Vy's client ID as its audience, which gets 401; a token that carries Bot Service's issuer and is signed by a key that is not Bot Service's; a header that names no algorithm, or a symmetric one; a token not yet valid, and one expired by less and by more than the five minutes of clock difference Microsoft allows; a key that does not endorse the activity's channel, where the rules ask for an endorsement; no reply address; a reply address that disagrees, which gets 403; only headers read before the check; keys kept a day and an unknown key ID fetched at most once in five minutes (FR-013, FR-037, R8)
- [ ] T044 [US2] Implement Vy's own token check in `src/vy_agent/delivery/http/token.py` and its middleware in `src/vy_agent/delivery/http/messaging.py`, with the comparison of the reply address once the body is read. The pull request holds T043 and this task alone, and names who reviewed it for security and against which list of rules (FR-013, FR-037, R8)

### Tests for User Story 2 (required) ⚠️

- [ ] T045 [P] [US2] Write the tests of the tenant check and the allowed-conversations guard in `tests/guards/test_admit.py`: another tenant, no tenant, an unlisted conversation dropped with no reply, the `unlisted` line once an hour for an addressed message, and the arrival log leaving an unlisted conversation out (FR-014, FR-016, FR-065, SC-003)
- [ ] T046 [P] [US2] Write the tests of the decline switch in `tests/guards/test_decline.py`: `on` and `off` without regard to case or white space, `invalid` after two reads, `unread`, `stale`, the notice with no content, a request in flight that finishes, and not ready while `unread` (FR-017, SC-005, R11)
- [ ] T047 [P] [US2] Write the tests of the local mode in `tests/guards/test_local_mode.py`: no credentials with an address that is not loopback, in a cluster, as `production`, and credentials on loopback, which authenticates (FR-018)
- [ ] T048 [P] [US2] Write the tests of the limits in `tests/guards/test_limits.py`: a body over its limit refused with 413 before it is read in full, a text over its limit, a request over `VY_MAX_IN_FLIGHT`, and the two bounds on fixed lines (FR-068, FR-071, R3)
- [ ] T049 [P] [US2] Write the tests of the reply address in `tests/outbound/test_reply_address.py`: the scheme, user information, the port, an exact host, and a refused reply that is counted, named and sends no token (FR-019, R6). Phase 3's review added the refusal of a query and of a fragment, with its tests in `tests/outbound/test_hosts.py`
- [ ] T050 [P] [US2] Write the tests of the refusals to start in `tests/test_startup.py`: an empty list outside production, a list as `production` with a message that says why, an environment Vy doesn't know, a setting of the other profile, an investigator with credentials and no list of users, and no secret's value in any message (FR-015, FR-016, FR-022, FR-023, FR-072, FR-073)

### Implementation for User Story 2

- [ ] T139 [P] [US2] Write the tests of step 6a through `handle` in `tests/guards/test_users_handling.py`, with the investigator's own list: no reply, no notice while the decline switch is on, no claim, the count `dropped` with the reason `not_a_user`, which an unaddressed message from the same sender does not raise and a second copy of the same message does, and the `not_a_user` line with its three IDs, once an hour for a requester and again once the table has dropped the requester, without `activity` for a message with no ID, beside the arrival line outside production (FR-066, FR-073; data-model.md `Inbound.sender_object_id`)
- [ ] T051 [US2] Implement steps 2 to 4 in `admit` in `src/vy_agent/core/handling.py` and the arrival log and the `unlisted` line in `src/vy_agent/observability/logging.py`, with an arrival log that does not exist as production (FR-014, FR-016, FR-065, FR-066). Phase 3 built what its own scenarios needed of this: `admit` counts each activity and writes the arrival log, and `Arrivals` in `logging.py` has the `unlisted` line with its tests in `tests/observability/test_arrivals.py`. What is left is steps 2 and 3, step 4's check of the listed conversations, and the call of `unlisted`
- [ ] T052 [US2] Implement the decline switch in `src/vy_agent/guards/decline.py` and wire it at step 8 and into readiness (FR-017, R11; data-model.md "The decline switch's state")
- [ ] T053 [US2] Implement the local mode's detection and refusals in `src/vy_agent/guards/local_mode.py` and call it from `src/vy_agent/app.py` (FR-018, R19). Phase 3's review built two of these ahead: the refusal to start in a cluster, as `refused_here` in `app.py` from Kubernetes' service variable alone, and the messaging endpoint's `421` for a name that is not this machine's own. This task moves the first into the module and adds the service account folder
- [ ] T054 [US2] Implement the limits: the body's in `src/vy_agent/delivery/http/messaging.py`, the text's, the bound on requests and the bounds on fixed lines in `src/vy_agent/core/handling.py` and `src/vy_agent/core/inflight.py` (FR-068, FR-071, R3)
- [ ] T055 [US2] Check the reply address, data-model.md `Inbound.reply_host`, before any reply in `src/vy_agent/teams/turn.py`, with `src/vy_agent/outbound/hosts.py` (FR-019, R6)
- [ ] T135 [US2] Write the trial in `tests/trials/test_not_users.py`: 1,000 messages addressed to the investigator by senders who are not its users, none with a reply or a shared record, each counted, exactly one `not_a_user` line for each requester while the trial's requesters are fewer than the table holds, and the same messages from one of its users each answered (SC-017)
- [ ] T056 [US2] Write the canary in `tests/test_canary.py` with both markers, for every case this phase can reach: the fields of a message that is answered, one whose handler fails, one not addressed, one from an unlisted conversation, one addressed to the investigator by a sender who is not one of its users, and a third marker as the sender's directory object ID in every case, sent in upper case and searched for without regard to case, the decline notice, a text over the limit, an invoke's value, and the store's password in an address that fails validation and in a store that refuses the connection (FR-022, FR-029)

**Checkpoint**: stories 1 and 2 hold together; the HTTPS path is complete on loopback

---

## Phase 5: User Story 3 - An operator can start, check and stop Vy safely (Priority: P2)

**Goal**: Vy fails loudly at start, tells the truth about its readiness, stops cleanly at any moment, and ships as an image CI builds and scans

**Independent Test**: build the image, start it with good and with broken settings, signal it at random moments, and put it behind a stand-in that presents a certificate no public authority issued

### Tests for User Story 3 (required) ⚠️

- [ ] T057 [P] [US3] Write a TLS stand-in in `tests/standins/tls_host.py` and the tests of the check at start in `tests/outbound/test_start_check.py`: a certificate no public authority issued stops Vy and names the host, also when the environment's trust settings name its issuer; a host that can't be reached does not stop Vy; a certificate that fails after the start makes the pod not ready and does not end it (FR-020, SC-008, R7)
- [ ] T058 [P] [US3] Write the tests of the health listener in `tests/test_health.py`: `/livez` and `/readyz` as contracts/http.md gives them, the profile in both, a degraded dependency that does not fail readiness, no content or secret in a body, and neither listener serving the other's route (FR-027, FR-038, FR-074, R16)
- [ ] T059 [P] [US3] Write the tests of the stop in `tests/test_stop.py`: requests in flight finished inside the budget, those unfinished logged by ID, a wait closed and logged as forced at the budget's end, and on the HTTPS path not ready at once while still answering (FR-026, FR-039, R17)
- [ ] T060 [P] [US3] Write the trial in `tests/trials/test_stop_trials.py`: 100 starts of the process, each signalled at a random moment of its start or its life, each ending inside its grace period with a last line that says whether it was still starting (FR-025, SC-007)

### Implementation for User Story 3

- [ ] T061 [US3] Run the check at start and fetch the first token before Vy listens, in `src/vy_agent/app.py`; its refusal to start over a host is written once the settings are read, so its test holds that the line carries the profile, where one over a setting carries the pod alone (FR-020, FR-044, FR-074, R5, R7)
- [ ] T062 [US3] Implement the health listener, the readiness computed from state and the `probe` subcommand in `src/vy_agent/health.py` and `src/vy_agent/__main__.py`, with the profile in both answers (FR-027, FR-038, FR-074, R16, contracts/http.md)
- [ ] T063 [US3] Implement the stop: the handler in the first statements of `src/vy_agent/__main__.py`, and the stop sequence with one budget in `src/vy_agent/app.py` and `src/vy_agent/delivery/http/server.py` (FR-025, FR-026, FR-039, R17). `Listener.start` waits with no limit for the server to say it has started, and a wait that is cancelled leaves the serving task and the socket: the start is bounded here, by the budget of the sequence it belongs to
- [ ] T064 [US3] Write `Dockerfile` and `.dockerignore`: two stages, base images pinned by digest, `tini` as the entry point, a numeric user without root rights, no `pip`, no secret (FR-030, R21)
- [ ] T065 [US3] Write `scripts/ci/image.sh` and the CI workflow `image.yml`: build, start with no credentials, probe, stop, a signal in the first second, and Trivy over the image; the workflow's actions are pinned by commit, and anything it downloads is checked against its release checksum (constitution, Technology Constraints). The job also starts a Redis pinned by digest and runs the store's contract tests against it: `tests/state/test_store_contract.py` and, once it exists, `tests/state/test_socket_contract.py`. `README.md` lists the job among the gates (FR-031, R9, R21)
- [ ] T066 [US3] Done by the repository's maintainer, once the workflow of T065 has run: make the image job a required check on `dev` and `main` in the repository's settings, and tick this task in `specs/002-bot-foundation/tasks.md` (FR-031)
- [ ] T067 [US3] Add to `tests/test_canary.py` the case of a request unfinished when the pod stops (FR-029)

**Checkpoint**: `scripts/ci/image.sh` passes (quickstart.md part 3)

---

## Phase 6: User Story 4 - Vy receives Teams messages where inbound traffic is forbidden (Priority: P2)

**Goal**: in socket mode each pod opens outbound connections to Teams, hands them over when it stops, is ready only when connected or standing by, and catches the two kinds of message the spike saw go unhandled

**Independent Test**: on loopback, run two pods against a stand-in for Teams' socket service that can send frames early, send an update in place of a message, close or go silent, and refuse a connection over the limit; then check which activities were handled

### Groundwork for User Story 4

- [ ] T068 [US4] Copy Microsoft's seven transport files unchanged into `src/vy_agent/delivery/socket/transport/` with `LICENSE` and a `README.md` that names the tag copied, `v2.2.2` at commit `336cdac9f247c436bcbcdbc4927a398d31d80949`, which every measurement of spec 001 ran on, and the latest tag reviewed, and says how to copy a newer one; add `tests/delivery/socket/test_transport_copy.py`, which holds each file to its recorded checksum; run Semgrep once over the folder and keep its findings with the pull request (FR-042, R13)
- [ ] T069 [P] [US4] Add `scripts/ci/transport_drift.sh` and the scheduled CI workflow `transport-drift.yml`, which compare the seven files with the latest release of `microsoft/teams.py` and fail only when that release is newer than the latest tag the transport's `README.md` records as reviewed, so that the job is not red while a newer release is reviewed and not taken; the workflow's actions are pinned by commit, and anything it downloads is checked against its release checksum (constitution, Technology Constraints) (R13)
- [ ] T070 [US4] Write the stand-in for Teams' socket service in `tests/standins/socket_service.py`, from the prototype's offline test, `spikes/socket-mode/agents_offline_test.py`, read from the history at the commit R25 names if T111 came first: both negotiate steps and a SignalR socket that can send an activity before the ready frame, send an update in place of a message, go silent, close, refuse a connection with 403, 429 and 503, at a first connection and at a renewal, and answer with SignalR's own redirect (R23, R25)
- [ ] T071 [US4] Confirm facts 5, 6, 13 and 14 against the stand-in in `tests/delivery/socket/test_transport_facts.py` (R13)

### Tests for User Story 4 (required) ⚠️

- [ ] T072 [P] [US4] Write the tests of the update rule in `tests/core/test_updates.py`: inside and outside the window, an update without both times, an ID that is not a plausible time, the claim on the message's ID in its conversation, a `message` after its update, an edit of a handled message, and the rule off while the store is unavailable (FR-054, FR-055, R12; data-model.md `Inbound.created_at`, `Inbound.timestamp`)
- [ ] T073 [P] [US4] Write the contract tests of the store's socket operations in `tests/state/test_socket_contract.py`, against both stores and against a real Redis when `VY_TEST_REDIS_URL` names one: a live and a lost holder, one claim for each lost pod, exactly one taker for an offer and one offer for a taker, naming only after a claim, `taken` and `failed`, an untaken stop and its claim, every key's expiry, one slot for one bot's keys, and the form of a connection ID (FR-052, FR-069, R9, R15, contracts/shared-state.md)
- [ ] T074 [P] [US4] Write the tests of the host in `tests/delivery/socket/test_host.py`: an envelope becomes an `Inbound`, the reply frame for a message, an invoke, a refusal and a failure, the deadline's margin, no messaging endpoint in socket mode, and the same replies, lines and records as the HTTPS path for the activities of US1 (FR-002, FR-013, FR-040, FR-041, FR-043; US1 scenario 8)
- [ ] T075 [P] [US4] Write the tests of the socket wrapper in `tests/delivery/socket/test_frames.py`: `admit` on each activity frame as it arrives, a frame over the size limit, frames and the longest silence for each region, the line for a connection lost, and what was admitted and never handed on counted at a close (FR-057, FR-065, FR-066, FR-068, R13)
- [ ] T076 [P] [US4] Write the tests of the hold in `tests/delivery/socket/test_hold.py`: released in order at the ready frame, over the limit, past the deadline, and lost with its ID when the connection closes first (FR-053, R14)
- [ ] T077 [P] [US4] Write the tests of the handover in `tests/delivery/socket/test_handover.py`, with two or three hosts, the stand-in and one store: scenarios 3, 4, 10, 11 and 12 of the story, a taker that stalls, two pods stopping with one standing by, the store unavailable for a starting, a standing and a stopping pod, a renewal under way when the IDs are read, no renewal while giving, an untaken stop claimed only after its wait, a stop that fits its budget, and a grace period too short for the waits refused at start. The scenario of a rollout prints both pods' lines when run with `-s`, for `specs/002-bot-foundation/quickstart.md` part 4 (FR-046 to FR-052, FR-058, FR-059, FR-069, R15)
- [ ] T078 [P] [US4] Write the tests of readiness in `tests/delivery/socket/test_readiness.py`: never ready while neither connected in every required region nor standing by, not ready and handed nothing while the switch is unread, a region that is not required and fails at start, which does not hold the others back, a connection refused at a first connection and at a renewal with each of 403, 429 and 503, tried again with growing pauses and counted by its status, and what becomes of the connection a refused renewal was to replace (FR-045, FR-056, SC-014, R16)

### Implementation for User Story 4

- [ ] T079 [US4] Implement the update rule in `src/vy_agent/core/updates.py`, wired at step 5 of `src/vy_agent/core/handling.py`, and the two times of an update in `src/vy_agent/teams/inbound.py`, as data-model.md `Inbound.created_at` and `Inbound.timestamp` give them (FR-054, FR-055, R12)
- [ ] T080 [US4] Implement the socket operations and their scripts in `src/vy_agent/state/redis_store.py` and `src/vy_agent/state/local_store.py`, with the states of data-model.md `Offer.state` (FR-052, FR-069, R15, contracts/shared-state.md)
- [ ] T081 [US4] Add both socket clients to `tests/outbound/test_hosts.py`, `tests/outbound/test_trust.py` and `tests/outbound/test_dead_connection.py`: the bot token refused to a SignalR host, SignalR's redirect refused to a host without the ending, and a SignalR host whose certificate does not verify, which stops a pod at its first connection and makes it not ready later. Then implement the negotiate client and the socket factory in `src/vy_agent/outbound/socket.py`: the TLS context, the two sets of hosts and their tokens, the header that names a replaced connection, and the refusal of a renewal while the pod gives its connections away, made in a way the copied transport does not take as final (FR-019, FR-020, FR-050, SC-008, SC-009, SC-016, R6, R13)
- [ ] T082 [US4] Implement the socket wrapper in `src/vy_agent/delivery/socket/frames.py` (FR-057, FR-065, FR-068, R13)
- [ ] T083 [US4] Implement the hold in `src/vy_agent/delivery/socket/hold.py` (FR-053, R14)
- [ ] T084 [US4] Implement the host in `src/vy_agent/delivery/socket/host.py`: the transport's seams of R13, an envelope into an activity with its claims identity, the reply frame inside the deadline, the `Delivery` interface, the count of every refused connection by its status, and the host's own restart, with growing pauses, of a first connection or a takeover the transport gave up on and of a region the transport ended (FR-041, FR-043, FR-056, R13, R16)
- [ ] T085 [US4] Implement the handover in `src/vy_agent/delivery/socket/handover.py`: the heartbeat, standing by, taking over, giving away, the wait for quiet, and the counts of FR-058 (FR-046 to FR-052, FR-058, FR-059, R15; data-model.md "A pod's states on the socket path")
- [ ] T086 [US4] Wire the socket path into `src/vy_agent/app.py`, with the first token fetched before the pod connects or stands by, its roles and regions into `src/vy_agent/health.py`, and the check of the grace period against the waits into `src/vy_agent/settings.py` (FR-001, FR-044, FR-045, FR-051, R16). `InFlight.wait` waits for the tasks there were when it was called. On this path an activity may still arrive while the stop runs, and a task started during the wait would be logged as unfinished the moment the wait ends: the stop must wait for those too
- [ ] T087 [US4] Write the trials in `tests/trials/test_socket_trials.py`: 100 activities sent before a ready frame and 100 updates sent in place of a message, each handled once, and readiness asked at every start (SC-012, SC-014)
- [ ] T088 [US4] Add to `tests/test_canary.py` the cases of the socket path: an activity held for a ready frame and lost, a `messageUpdate`, and the socket's access token in a socket that fails to open (FR-022, FR-029)
- [ ] T089 [P] [US4] Write `docs/socket-mode.md`: the regions and what was never tested about them, the grace period for the default waits, the limit of four connections and the three pods, a scale-down, and a rollout soon after one (FR-045, FR-051, FR-056, FR-059, R15)

**Checkpoint**: two pods hand over on loopback (quickstart.md part 4)

---

## Phase 7: User Story 5 - A developer runs Vy locally and adds a command without touching delivery (Priority: P3)

**Goal**: a fresh clone answers within minutes, a command is added by writing its handler, and the core's boundary is kept by a check

**Independent Test**: follow the README on a clean machine; add a throwaway command and see it answer on both paths with no change outside its file

### Tests for User Story 5 (required) ⚠️

- [ ] T090 [P] [US5] Write the test of the boundary in `tests/test_import_boundary.py`: the contract passes on the repository, and fails on a made-up package whose core imports a channel SDK (FR-032, SC-010)
- [ ] T091 [P] [US5] Write the test of registration in `tests/test_registration.py`: a throwaway command answers on both paths with no change outside its file, and its handler is given what data-model.md `Request` lists (FR-008, SC-010)
- [ ] T092 [P] [US5] Write the test of the manifest in `tests/test_manifest.py`, for each profile: its name, the two scopes, exactly that profile's resource-specific permissions, which in this feature are the same two, and no other, no valid domain, no capability but the bot, and well-formed IDs (FR-033, FR-034, R22)

### Implementation for User Story 5

- [ ] T093 [US5] Add `teams/manifest.template.json` and its two icons, the filling of it in `src/vy_agent/teams/manifest.py` for the profile the settings name, with each profile's name and list of permissions kept as data beside the template, and the `manifest` subcommand in `src/vy_agent/__main__.py` (FR-033, FR-034, R22)
- [ ] T094 [P] [US5] Rewrite the development part of `README.md`: the local path of quickstart.md part 1, the settings, the new checks, and the project's status (FR-023, SC-006)
- [ ] T095 [P] [US5] Write `docs/bot-registration.md`: a registration for each agent and each environment, making the investigator's app available to its users alone and listing the same people in `VY_AGENT_ALLOWED_USERS` by directory object ID, a developer's own dev bot, what socket mode needs of one, pre-installing in the personal scope, who may change the decline switch's file, and replacing the client secret, with no deployment's names or IDs (FR-035, FR-036, R5, R11)
- [ ] T096 [US5] Follow `README.md` on a clean clone with no credentials, time it against 15 minutes, and correct what slowed it (SC-006)
- [ ] T097 [US5] Done by a person, with a developer's own dev bot: run `specs/002-bot-foundation/quickstart.md` part 5 against Teams in one listed test chat (US5, scenario 2). Confirm fact 11 with one line of Markdown, confirm fact 10 from the IDs and times in the arrival log, and record for fact 12 what a person's message and Vy's own reply carry. Where a fact fails, correct the code and tests of T030, T036, T037, T072 and T079 before phase 8 (FR-036, FR-054, FR-060, FR-067)

**Checkpoint**: quickstart.md parts 1 and 2 pass as written, and part 5 has run against Teams, which is the first time this code meets it

---

## Phase 8: User Story 6 - The walking skeleton proves a deployment's prerequisites (Priority: P3)

**Goal**: the foundation runs in staging from its image and shows what Teams really delivers, that the Graph reads work with the app's own permissions, and on the socket path the loss on requests

**Independent Test**: in the staging deployment's test chat, run the written list of actions and compare what Vy recorded with the chat's list in Graph

### Tests for User Story 6 (required) ⚠️

- [ ] T098 [P] [US6] Write the tests of the Graph reads in `tests/outbound/test_graph.py`, mocked at the HTTP layer: the pages and their cap, the members and those with a visible-history date, the token sent to Graph only, and every call's time limit (FR-060, FR-064, R20)
- [ ] T099 [P] [US6] Write the tests of the delivery record in `tests/scripts/test_delivery_record.py`, on made-up logs and a mocked Graph list: types and counts for each action, each message missing or extra with its kind, each `messageUpdate` with its event type, field names and times, and no text in the output (FR-062, R24)
- [ ] T100 [P] [US6] Write the tests of the loss record in `tests/scripts/test_loss_run.py`: a request matched to its reply by its number, a lost request of each kind, one answered twice, parts and gaps, requests set aside around a replaced pod, the share inside 3 s, and what each remedy caught (FR-070, SC-015, R24)

- [ ] T136 [P] [US6] Add to `tests/scripts/test_delivery_record.py` the tests of the three facts' records, on made-up logs and a mocked Graph list: the names of the fields that give a post's author and whether the application ID is the bot's own, for the bot's reply, a quoted reply to it and a forward of it; the types, field names and number of the activities that arrived when the bot was added, read from the `added_seen` lines, and whether one came from someone other than the bot; whether anything arrived from a member, named by a label from the list of actions and never by an ID of theirs; and no text and no person's ID in the output (FR-075, R24)

### Implementation for User Story 6

- [ ] T101 [US6] Implement the Graph client in `src/vy_agent/outbound/graph.py` and `read` in `src/vy_agent/commands/read.py`, registered only outside production, and add the Graph client to `tests/outbound/test_dead_connection.py` and `tests/outbound/test_start_check.py` (FR-060, FR-064, SC-008, SC-009, R20)
- [ ] T102 [US6] Record, outside production, the `update_seen` line, the `added_seen` line for a `conversationUpdate` and an `installationUpdate` with its type, its field names and whether its sender is other than the bot, and the names of the fields an activity from a meeting chat carries, in `src/vy_agent/teams/inbound.py` and `src/vy_agent/observability/logging.py`, with their tests written first in `tests/teams/test_update_seen.py`: each line's fields, no text or value in it, and no line as production (FR-034, FR-062, FR-075)
- [ ] T103 [P] [US6] Implement `scripts/skeleton/delivery_record.py` (FR-062, R24)
- [ ] T104 [P] [US6] Implement `scripts/skeleton/loss_run.py` (FR-070, R24)
- [ ] T137 [US6] Add the three facts' records to `scripts/skeleton/delivery_record.py` (FR-075, R24)

### The run in staging (done by a person, with the deployment's own bot and record)

- [ ] T105 [US6] Deploy the image CI built to staging as `specs/002-bot-foundation/quickstart.md` part 6 says, then run its steps 1 to 3: `echo` and `read` in the test group chat, `echo` in a pre-installed one-on-one chat, no reply in a second chat that is not listed, at least 100 `echo` requests timed, the decline switch timed on every pod, and readiness asked at every start the pods make; confirm fact 9 (FR-061, SC-001, SC-003, SC-005, SC-011, SC-014)
- [ ] T106 [US6] Do the written list of actions once, run `scripts/skeleton/delivery_record.py`, and from its record confirm or change the default of `VY_UPDATE_WINDOW_SECONDS`, fix the rule for a meeting chat, and say whether anything arrives for the app's removal; confirm facts 10, 11 and 12, and change `specs/002-bot-foundation/spec.md`, `research.md` and the code and tests of T030, T036, T037, T072 and T079 where the record requires it. The record also compares the messages dropped as unaddressed with Graph's list (FR-034, FR-054, FR-062, SC-002)
- [ ] T138 [US6] Do the three actions of `specs/002-bot-foundation/quickstart.md` part 6 for the facts of FR-075, run `scripts/skeleton/delivery_record.py`, and write what its record shows into `docs/walking-skeleton.md` and beside each fact where `PLAN.md` §1 names it (FR-075)
- [ ] T107 [US6] Make at least 10 rollouts between two builds that both hand over, under test traffic, and record each stop's outcome and every message missing against Graph's list, for `docs/walking-skeleton.md` (SC-013)
- [ ] T108 [US6] Run the measurement of FR-070 with the line as the spec states it, read the logs and Graph's list at least a minute after the last request, and run `scripts/skeleton/loss_run.py`; if the run fails, follow FR-070: fix a fault of Vy's and run again, or have socket mode's support in production decided again (FR-070, SC-001, SC-015)
- [ ] T109 [US6] Search the staging pods' logs for the marker string of FR-029, and state the result in `docs/walking-skeleton.md` (SC-011)
- [ ] T110 [US6] Publish what holds for any tenant in `docs/walking-skeleton.md`: what arrives for each action, whether the Graph reads and the pre-installed personal scope work, the times, which delivery path ran against Teams, which shape of Redis it ran on, and the status of any connection Teams refused over its limit; everything about the staging tenant goes to its deployment record, outside the repository (FR-061, FR-063)

**Checkpoint**: the feature is done when T105 to T110 have passed, and on the socket path when T108 has passed or socket mode's support in production has been decided again

---

## Phase 9: Polish & Cross-Cutting Concerns

**Purpose**: what touches several stories, and what the spec leaves to a change of its own

- [x] T111 [P] Remove the prototype from `dev` in a pull request of its own: the folder `spikes/`, and its lines in `.env.example` and `README.md`, and write the last commit that holds the folder into R25 of `specs/002-bot-foundation/research.md` (R25, PLAN.md §6). It can be done at any time after this design is merged
- [ ] T112 [P] Change the wording of `PLAN.md` §1 and §10 on the arrival log, in a change of its own, as the spec's assumptions say
- [ ] T113 [P] Say in `docs/bot-registration.md` that the HTTPS path has not run against Teams, and what its first deployment checks before it serves people: fact 1, by the counts of requests rejected for a wrong issuer and for no reply address (FR-061, R8)
- [ ] T114 Raise the coverage floor in `pyproject.toml` if the suite's figure is above it, and check that no first-party path is left out of a gate (constitution principle V)
- [ ] T115 Run `specs/002-bot-foundation/quickstart.md` from part 1 to part 4 as written, and correct the file where it is no longer true; part 5 is T097's
- [ ] T116 Run `/speckit-converge` against the spec, the plan and this file, and finish what it appends

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: no dependencies
- **Foundational (Phase 2)**: depends on Setup; blocks every story. Its tasks added with the two agents, T129 to T134, come before Phase 3, whose order of checks, adapter and composition root use what they add
- **US1 (Phase 3)**: depends on Foundational
- **US2 (Phase 4)**: depends on US1, whose order of checks and messaging endpoint it guards
- **US3 (Phase 5)**: depends on US1 for a process to start and stop; its health reads the switch of US2 where that exists
- **US4 (Phase 6)**: depends on US1 and US2 for the handling code, and on US3 for readiness and the stop sequence
- **US5 (Phase 7)**: its tests of both paths and its run against Teams depend on US4; its manifest and its documents depend on nothing after Foundational
- **US6 (Phase 8)**: depends on every story before it
- **Polish (Phase 9)**: T111 and T112 depend on nothing; the rest on the stories

### User Story Dependencies

The stories of this feature are layers of one service, so they are less independent than the template assumes: US2 guards US1's path, and US4 is a second delivery path for the same handling code. Each still has its own test on loopback, and each is merged by itself.

### Within Each User Story

- Tests are written first and fail before the code they cover
- The core before its adapters, the adapters before the wiring in `src/vy_agent/app.py`
- A task that confirms a fact about a library comes before the code that relies on it. A fact about Teams (1 and 9 to 12) can be confirmed only against Teams: 10 to 12 by the dev bot's run that ends phase 7 (T097) and again from the staging record, 9 in staging, and 1 by the first deployment on the HTTPS path. Until then the code that relies on one is provisional, and the task that confirms the fact corrects it

### Parallel Opportunities

- In Setup: T006, beside any of T003 to T005, which share `pyproject.toml`
- In Foundational: the test tasks T008, T010, T012, T018 and T021, and the definitions T013 and T014
- In each story: every test task marked [P], since each is its own file
- T068 and T069 of US4, and the documents T089, T094 and T095, can be written while other work goes on
- In US6: the two scripts, T103 and T104

---

## Parallel Example: User Story 1

```bash
# The five test files of User Story 1, together:
Task: "Write the tests of the addressed check in tests/core/test_addressed.py"
Task: "Write the tests of text clean-up in tests/core/test_text.py"
Task: "Write the tests of the registry and the router in tests/core/test_commands.py"
Task: "Write the tests of the order of checks in tests/core/test_handling.py"
Task: "Write the tests of the Teams adapter in tests/teams/test_inbound.py"

# Then the core's modules that share no file:
Task: "Implement the addressed check in src/vy_agent/core/addressed.py"
Task: "Implement text clean-up in src/vy_agent/core/text.py"
Task: "Implement the registry and the router in src/vy_agent/core/commands.py"
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Phase 1, Setup
2. Phase 2, Foundational
3. Phase 3, User Story 1
4. Stop and validate: quickstart.md part 1 on a developer's machine

That is a Vy that echoes on loopback. Nothing of it may face Teams before Phase 4, since the guards are User Story 2.

### Incremental Delivery

One pull request for each phase, as docs/spec-kit-workflow.md says, each with its checkpoint:

1. Setup and Foundational, then the tasks added with the two agents (T129 to T134)
2. US1, then US2: the HTTPS path, complete on loopback
3. US3: the image and its CI job
4. US4: the socket path on loopback
5. US5: the developer's path and the manifest
6. US6: the code and the scripts, then the run in staging, which is not a pull request but a record

T043 and T044, the token check, are a pull request of their own ahead of the rest of US2, so that its security review reads two files and not a phase.

### What ends the feature

The run in staging, T105 to T110. On the socket path that includes the measurement of T108, about 59 hours of sending, which may be made in parts.

---

## Notes

- [P] tasks are different files with no dependency on an unfinished task
- The label of a story ties a task to it for traceability
- A task's ID is its name and not its place in the order: the tasks added with the two agents on 30 Dec 2026, T129 to T139, sit in the phases they belong to
- A test is seen to fail before its code is written
- Commit after each task or logical group, and stop at any checkpoint to validate
- A CI workflow is added where the repository keeps its workflows; a copy of the repository with its own pipeline calls the same `scripts/ci/<job>.sh`

---

## Phase 10: Convergence

- [X] T117 Add the CI workflow `platforms.yml`, which runs `scripts/ci/platforms.sh` natively on Linux, macOS and Windows with its actions pinned by commit, so that T025 and the line on it in `README.md` are true per FR-021, SC-009 (partial)
- [X] T118 Call `scripts/ci/imports.sh` from CI's lint workflow `lint.yml`, so that the core's boundary is checked in CI as well as in the commit hook, as `README.md` says per FR-032 (partial)
- [X] T119 Check the host of every request a reply client's session makes, and not only the reply address when the client is built, in `src/vy_agent/outbound/reply.py`, with a test in `tests/outbound/test_reply.py` per FR-019 (partial)
- [X] T120 Write an exception that Python could not raise (`sys.unraisablehook`) as its type and place, and stop `logging` from printing a record's message when a handler fails, in `src/vy_agent/observability/logging.py`, with tests in `tests/observability/test_logging.py` per FR-028 (partial)
- [X] T121 Start `SignIn.keep_fresh` and `Counts.write_every` when Vy starts, and close the reply clients' connector and write the last counts when it stops, in `src/vy_agent/app.py`, once T040 has built the composition root per plan: R5, R6, R18 (missing)
- [X] T122 Take the lock for the first fetch in `SignIn.start`, and keep a fetch that ran out of time from sharing the session with the next one, in `src/vy_agent/outbound/sign_in.py`, with a test in `tests/outbound/test_sign_in.py` per FR-021 (partial)
- [X] T123 Name `vy_agent.settings` and `vy_agent.pod` in the import contract of `pyproject.toml`, or say there why the core may import them, since the contract's own comment says each sibling of the core is added when it is created per FR-032 (contradicts)

---

## Phase 11: Convergence

- [X] T124 Refuse at registration a command's name that is not a lower-case word of letters, digits and underscores, at most 40, in `src/vy_agent/core/commands.py` with T033, with a test in `tests/core/test_commands.py`, and say so in `contracts/commands.md`: the log and the counts take a command's name in that form only, and a name of another form would be lost from its `request` line and counted as `other` per FR-007, FR-028 (partial)
- [X] T125 Record in the row of fact 8 in `research.md` that CI's platforms job read the three keep-alive times back from a socket on Linux, macOS and Windows, and that macOS has the idle time under its own name, so that only `websockets`' sockets stay open for phase 6 per T024: research.md fact 8 (partial)
- [X] T126 Add a test in `tests/state/test_stores.py`, on the stand-in of `tests/standins/lossy_store.py`, that an answer which arrives after a claim ran out of time is not read by the next claim per FR-009, FR-021 (missing)
- [ ] T127 List the causes a connection can end with in `contracts/logs-and-counts.md` once the socket path names them, and hold the log's `cause` and the label `cause` of `connections_lost` to that list in `src/vy_agent/observability/logging.py` and `src/vy_agent/observability/counts.py`, where each is now any lower-case word per contracts/logs-and-counts.md: `cause` (partial)
- [X] T128 Say in R7 of `research.md` that Vy takes `SSLKEYLOGFILE` out of its environment at start and before it builds a TLS context, and why, since `src/vy_agent/outbound/trust.py` does it and no design document says so per FR-020 (unrequested)

---

## Phase 12: Convergence

- [X] T140 Keep an activity that carries no reply address or no recipient from failing the turn function after `admit` has run, in `src/vy_agent/teams/turn.py`: its reply is what can't be sent, and it is acknowledged and handled like any other; and take only what is not an activity for a 400 in `src/vy_agent/delivery/http/messaging.py`, with tests in `tests/teams/test_turn.py` and `tests/delivery/http/test_messaging.py` per contracts/http.md, FR-003, FR-011 (contradicts)
- [X] T141 Select a command in a conversation that is not the one-on-one chat only when Vy's mention leads the text, once the quote placeholders are removed, in `src/vy_agent/core/text.py` and `src/vy_agent/core/handling.py`, with tests in `tests/core/test_text.py` and `tests/core/test_handling.py`: a command's word before the mention selects nothing per FR-007, spec edge case 1 (contradicts)
- [X] T142 Take a cancellation that a handler lets out, while the task that handles the request is not itself being cancelled, as that handler's failure, in `src/vy_agent/core/handling.py`, with a test in `tests/core/test_handling.py` per FR-012, contracts/commands.md (contradicts)
- [X] T143 Continue a conversation from its base channel, so that the SDK adds no entity to a reply, in `src/vy_agent/teams/turn.py`, with the case of a sub-channel and of a product entity in the wire test of `tests/teams/test_turn.py` per contracts/commands.md, R20 (contradicts)
- [X] T144 Write no line for a body the SDK's model refuses, which is a rejection and so a count, in `src/vy_agent/teams/inbound.py`, with a test in `tests/teams/test_inbound.py` per FR-066 (contradicts)
- [X] T145 Take a sender that carries no ID of its own for an app, whatever else it carries, in `src/vy_agent/teams/inbound.py`, with a test in `tests/teams/test_inbound.py`, and say so in `data-model.md` `Inbound.sender_kind` per FR-028, FR-073 (partial)
- [X] T146 Name `vy_agent.app` and `vy_agent.__main__` in the import contract of `pyproject.toml`, as its own comment asks of each sibling of the core when it is created per FR-032 (partial)
- [X] T147 Say in `data-model.md` `Inbound.tenant_id` that an activity which names two different tenants names none, since `src/vy_agent/teams/inbound.py` reads it so and step 2 will rely on it per FR-014 (unrequested)

---

## Phase 13: Convergence

- [X] T148 Take no mention's text for Vy's when a mention of another account on the same message has the same text, since the two can't be told apart in the text, in `src/vy_agent/teams/inbound.py`, with tests in `tests/teams/test_inbound.py` and `tests/core/test_handling.py`, and say so in `data-model.md` `Inbound.own_mention_texts`: a command then runs only where Vy's own mention is known to lead per FR-007, spec edge case 1 (partial)
- [X] T149 Count a request whose caller hangs up before its body is whole as a rejection, with no line, in `src/vy_agent/delivery/http/messaging.py`, with a test in `tests/delivery/http/test_messaging.py`, and say in `contracts/http.md` that a request the server can't read as HTTP is answered by the server itself, with its own fixed phrase and nothing of the request per FR-066, contracts/http.md (partial)
- [X] T150 Take a sender whose role is one of the SDK's two for an agent's identity for an app, in `src/vy_agent/teams/inbound.py`, with a test in `tests/teams/test_inbound.py` per FR-067, data-model.md `Inbound.sender_kind` (partial)

---

## Phase 14: Convergence

- [X] T151 Say in `contracts/http.md` which malformed requests never reach Vy's route and are not counted, those whose head can't be read, and which are counted like a hang-up, those whose head is good and whose body's framing then breaks, since the sentence added with T149 says none is counted; hold both to a test in `tests/delivery/http/test_messaging.py` per contracts/http.md, FR-066 (partial)
