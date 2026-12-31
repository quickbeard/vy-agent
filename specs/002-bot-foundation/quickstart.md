# Quickstart: validating the bot foundation

**Feature**: `002-bot-foundation` | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

How to see that the feature works, from a fresh clone to the walking skeleton in staging. Each part names the user story and the success criteria it shows. Commands are the intended ones; the implementation keeps this file true.

Settings are in [contracts/settings.md](contracts/settings.md), endpoints in [contracts/http.md](contracts/http.md), log lines and counts in [contracts/logs-and-counts.md](contracts/logs-and-counts.md).

## 1. On a developer's machine, with no credentials (US1, US5; SC-006)

Prerequisites: `uv`, and the Microsoft 365 Agents Playground. No bot registration, no tunnel, no Redis.

```bash
uv sync
cp .env.example .env          # the defaults are the local mode: no credentials, loopback only
uv run vy-agent               # listens on 127.0.0.1:3978, health on 127.0.0.1:8080
```

In a second terminal, point the Playground at `http://127.0.0.1:3978/api/messages`, as `agentsplayground -e http://127.0.0.1:3978/api/messages -c msteams` does, and type `echo hello` in its personal chat. In its group chat, pick the bot from the list that `@` opens, then type ` echo hello`: the tool sends the bot only a message that mentions it.

Expected:

- Vy replies `hello`.
- `curl -s 127.0.0.1:8080/readyz` answers `200` with `"delivery": "http"`, `"store": "local"`, `"switch": "none"`.
- The log has one `request` line with `outcome` `handled` and no text of the message.
- `ss -ltn` (or the platform's equivalent) shows Vy on loopback addresses only.
- Typing a word that is no command gets the line that lists `echo` and `read`.
- No reply at all, with the count `dropped` and the reason `unaddressed` going up, means that Vy took the Playground's sender for an app: a sender with no directory object ID is one (data-model.md `Inbound.sender_kind`).

From clone to the first reply should take under 15 minutes (SC-006).

## 2. The test suite (US1 to US5)

```bash
uv run pytest --cov                 # the suite the commit hook runs, with the coverage floor
uv run pytest -m trials             # the trials of the success criteria; CI runs these too
uv run lint-imports                 # the core's boundary (FR-032)
uv run pre-commit run --all-files   # every gate of the commit hook
```

What the suite shows, with no credentials and nothing but loopback:

| Shown | Where | Criteria |
|---|---|---|
| Each acceptance scenario of US1 and US2, with made-up activities on both paths | the pipeline's and the guards' tests | SC-002, SC-003 |
| An activity delivered twice, to one pod or to two at once, is answered once, and one ID from two conversations is answered in both | the store's contract tests, against both stores | SC-004 |
| A stop at a random moment of the start or the life ends in time | the trials | SC-007 |
| A certificate no public authority issued stops Vy, whatever the environment's trust settings | the outbound clients' tests, against a local stand-in | SC-008 |
| A dead idle connection fails or recovers within 10 s | the proxy test, on Linux, macOS and Windows in CI | SC-009 |
| A core that imports a channel SDK fails its check | the boundary test | SC-010 |
| An early frame and an update in place of a message are each handled once | the socket host's tests against the stand-in | SC-012 |
| A pod is never ready while neither connected nor standing by | the socket host's tests | SC-014 |
| The marker string is in no log, count or error | the canary | FR-029 |

## 3. The image (US3)

```bash
docker build -t vy-agent .
scripts/ci/image.sh           # what CI's image job runs
```

Expected, as the script checks them:

- a container started with no credentials answers `vy-agent probe live` and `vy-agent probe ready` with exit code 0;
- `docker stop` ends it within its grace period, and its last line is `stopped`;
- a container signalled within its first second ends too, and its last line says it was still starting (FR-025);
- the process is not root, and its first process is the init;
- Trivy reports no high or critical finding.

A broken setting, for example `VY_ENVIRONMENT=prod`, stops the container at once with a line that names the setting (US2, scenario 5).

## 4. Two pods on loopback (US4)

No setting points Vy's transport at another host, by design (R13): its hosts are Microsoft's. So the socket path is shown on loopback by its tests, where Vy's own client factories are given the stand-in for Teams' socket service and the store is Redis's stand-in. To watch a handover:

```bash
uv run pytest tests/delivery/socket/test_handover.py -k rollout -s    # prints both pods' log lines
```

Expected, in the lines printed: the first pod connects and is ready; the second stands by and is ready; when the first is told to stop, the second takes its connections by name, the first waits for quiet and closes, and each pod's lines show the steps of [contracts/shared-state.md](contracts/shared-state.md).

## 5. Against Teams, from a developer's machine (US5, scenario 2)

Prerequisites: the developer's own dev bot, registered for socket mode as the documentation says (FR-036), installed from the manifest in one test chat with made-up content.

```bash
uv run vy-agent manifest --out build/appPackage     # fills the manifest template from the settings
# in .env: VY_DELIVERY=socket, the three credentials, VY_ALLOWED_CONVERSATIONS=<the test chat's ID>
# as the investigator, also: VY_PROFILE=investigator, VY_AGENT_ALLOWED_USERS=<your own directory object ID>
uv run vy-agent
```

Expected: Vy answers `echo` in that chat and in no other; it opens no port but the health listener on loopback; a mention from a chat that is not listed gets no reply, and the log has an `unlisted` line with that chat's ID, which is how a developer finds the ID to list. As the investigator, a mention by a member of the test chat who is not on the list gets no reply; the count `dropped` with the reason `not_a_user` goes up by one, and the log has one `not_a_user` line with the message's IDs.

## 6. The walking skeleton, in staging (US6)

Done by a person, with the staging deployment's own bot, manifests and record. Nothing that identifies the tenant goes into this repository (FR-063).

**Deploy**: the image CI built, at least two pods, `VY_ENVIRONMENT=staging`, the delivery path the deployment chose, Redis with authentication and TLS, the decline file mounted from a ConfigMap, and on the socket path a termination grace period of 65 s. The pods set `enableServiceLinks: false`, so that no Service of the namespace puts a name into their environment (contracts/settings.md). Where the skeleton runs as the investigator, every tester and the account that sends step 6's requests are on `VY_AGENT_ALLOWED_USERS`.

**Then, in order:**

1. `echo hello` and `read` in the test group chat, and `echo hello` in a one-on-one chat by a test user for whom an admin pre-installed Vy (US6, scenarios 1 to 3; SC-011). A mention of Vy from a second test chat, where Vy is installed and which is not listed, gets no reply (SC-003).
2. At least 100 `echo` requests, for the times of SC-001.
3. The decline switch turned on and off, timed on every pod (SC-005).
4. The written list of actions of US6, scenario 4, each done once in a test conversation. Then:

   ```bash
   uv run python scripts/skeleton/delivery_record.py --logs <the pods' logs> --chat <the test chat>
   ```

   It writes the delivery record of FR-062. From it: the default of `VY_UPDATE_WINDOW_SECONDS` is confirmed or changed, the rule for a meeting chat is fixed (FR-034), and whether anything arrives for the app's removal is known.
   Three more actions, for the facts of FR-075: a quoted reply to one of Vy's `echo` replies and a forward of one into a listed test chat; Vy added to a second listed test chat; and a mention of Vy typed by a member of the test chat to whom the app is not available, who is on Vy's own list of users unless Vy runs as the assistant. The same script records each: how Graph lists Vy's own post and what a quote and a forward carry of its author, what arrived when Vy was added, and whether anything arrived from that member. The second chat's ID is taken from Teams or from Graph and put on `VY_ALLOWED_CONVERSATIONS`, and the pods are rolled out, before Vy is added to it: an activity from a chat that is not yet listed is dropped with no line, and removing Vy and adding it again is then the only way to see the event.
5. On the socket path, at least 10 rollouts between two builds that both hand over, under test traffic, with each stop's outcome and every message missing against Graph's list (SC-013).
6. On the socket path, the measurement of FR-070. The line is in the spec and is not moved: at least 4,700 requests, each a mention of Vy with `echo` and a number of its own, one every 45 s, to at least two pods, with nothing stopped by the test. It passes with at most 4 requests that got no reply. It takes about 59 hours of sending and may be made in parts. At least a minute after the last request:

   ```bash
   uv run python scripts/skeleton/loss_run.py --logs <the pods' logs> --chat <the test chat>
   ```

   It writes the loss record: the lost requests with their kind, the requests answered twice, the parts and gaps, the requests set aside around a replaced pod, the share answered within 3 s, and what each of finding 17's remedies caught (SC-015, SC-001).
7. The marker string of FR-029 searched for in the staging pods' logs (SC-011).

**Publish** what holds for any tenant with this feature: what arrives for each action, whether the Graph reads work with the app's own permissions, whether the pre-installed personal scope works, the times, and which delivery path ran against Teams (FR-061, FR-063). Everything about the staging tenant goes to its deployment record.

The feature is done when the steps above have passed, and on the socket path when the run of step 6 has passed or socket mode's support in production has been decided again (FR-070).
