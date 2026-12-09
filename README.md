# Vy Agent

Vy is an AI assistant for Microsoft 365. In its first phase it lives in Microsoft Teams group chats:
mention it (`@vy summarize`) and it posts a summary of the conversation, with key points, decisions,
action items and open questions. More Teams features (being defined) and Outlook support follow.

- **Built with:** Python, FastAPI, the Microsoft 365 Agents SDK, and Microsoft Graph
- **LLM:** any OpenAI-compatible provider (OpenAI, LiteLLM, OpenRouter, Ollama) over Chat Completions or the Responses API; Anthropic later
- **Message delivery:** an HTTPS endpoint, Microsoft's recommendation for production, or Teams socket mode (public preview, Teams only, no inbound access needed), chosen with `VY_DELIVERY=http|socket`. Microsoft ships socket mode only in the Teams SDK, so Vy builds its own socket-mode host for the Agents SDK from the Teams SDK's MIT-licensed source
- **Runs on:** Kubernetes
- **Developed with:** [Spec-Kit](https://github.com/github/spec-kit) (spec-driven development)

See [PLAN.md](PLAN.md) for scope, architecture, tech stack, the delivery options and when to use
each, the Teams socket-mode spike, and the roadmap.

> Status: planning. No application code yet.

## Spec Kit workflow

Features are built with [Spec Kit](https://github.com/github/spec-kit). Each step is a skill run inside a coding agent: Claude Code invokes them as `/speckit-<step>`, Codex CLI as `$speckit-<step>`. A human reviews every step's output in a pull request before the next step runs, and commits stay manual with the `type: summary` form.

### One-time setup

Run this once, on a fresh branch from the latest `main`, and review the diff in a pull request:

```bash
uv tool install specify-cli
git switch main && git pull
git switch -c chore/spec-kit-setup
specify init --here --force --integration claude
specify extension add git
```

`specify init` adds `.specify/` (templates, scripts, the constitution) and the Claude Code skills under `.claude/skills/speckit-*/`. The git extension creates the numbered feature branch when a spec is created. Commit as `chore: set up Spec Kit`, then open a PR and merge it.

Next, write the constitution on a fresh branch (`git switch -c docs/constitution`). Start from the principles proposed in [PLAN.md §7](PLAN.md#7-development-process-spec-kit):

```text
/speckit-constitution Security and privacy first (least privilege, RSC over tenant-wide permissions,
no message content in logs, secrets only from the secret store, summaries never reveal content the
requester cannot see); channel- and provider-agnostic core (channels, delivery modes and LLM
providers are adapters); stateless by default; test-first for core logic; observable without
content; simple and reversible.
```

Commit as `docs: add constitution`, then open a PR and merge it. The constitution lives in `.specify/memory/constitution.md`. To change it later, open a pull request that also bumps its version.

### Finding the current feature

Spec Kit finds the current feature through `.specify/feature.json`, which is git-ignored and written by `specify`. Check it before any step when more than one feature exists:

```bash
cat .specify/feature.json
# {"feature_directory": "specs/004-chat-summary"}
```

The artifacts cross-reference each other with short ids:

| Id | Meaning | Where |
|---|---|---|
| `FR-###` | Functional requirement | `spec.md` |
| `SC-###` | Success criterion | `spec.md` |
| `US#` | User story | `spec.md` |
| `R#` | Decision | `research.md` |
| `T###` | Task | `tasks.md` |
| `CHK###` | Checklist item | `checklists/*.md` |

A task that says `(FR-006, R7)` implements that requirement following that research decision, which is how a reviewer traces any line of code back to the spec. The analyze step's report, which is printed rather than saved, numbers its findings by category: `I1` is the first inconsistency, `C1` the first coverage gap, `A1` the first ambiguity, `U1` underspecification, `D1` duplication.

### Before every step: recreate the feature branch

Pull requests are squash-merged and the branch is deleted on merge. That means **after every merge, the feature branch you were on no longer exists**, and the next step must not run on `main` or on a stale local branch. Before each step below, run:

```bash
git switch main && git pull
git switch -c 004-chat-summary
```

Skipping this is the most common mistake. The symptoms: a step writes files on `main`, a push is rejected because the remote branch is gone, or a PR shows commits from an earlier step that was already merged. If `git status` does not show a clean tree on a branch that was just created from the latest `main`, stop and fix that first.

The first step, specify, is the one exception: its git hook creates the branch for you.

### One feature, end to end

The example is spec 004, chat summaries, from the backlog in [PLAN.md §7](PLAN.md#7-development-process-spec-kit). For another feature, use its own number, branch name, and description.

**1. Specify.** Describe the feature in one paragraph. The git extension creates the numbered branch, and the skill writes `specs/004-chat-summary/spec.md` plus a spec quality checklist, `checklists/requirements.md`.

```text
/speckit-specify Chat summaries in Teams group chats. When a user @mentions Vy with "summarize",
Vy acknowledges at once (within the HTTPS or socket-mode deadline), fetches the chat's messages
from Microsoft Graph (RSC ChatMessage.Read.Chat, last 24 hours by default), drops system messages
and its own, and posts a summary with key points, decisions, action items with owners, and open
questions. Long chats are summarized in chunks through the LLMProvider interface (spec 003). Out of
scope: custom time windows and commands (spec 005), Teams channels, storing chat content.
```

Review `spec.md`, then commit and open the PR:

```bash
git add specs && git commit -m "docs: add chat summary spec (004)"
git push -u origin 004-chat-summary && gh pr create --base main
```

Merge it. **Recreate the branch** before step 2.

**2. Clarify** (optional gate). Asks up to five questions about underspecified areas and writes the answers back into `spec.md` under a `## Clarifications` section. For chat summaries, expect questions such as the summary language and members who joined without chat history.

```text
/speckit-clarify
```

Commit as `docs: clarify chat summary spec (004)`, open a PR, merge. **Recreate the branch** before step 3.

**3. Plan.** Reads the spec and the constitution and writes `plan.md`, `research.md`, `data-model.md`, `contracts/`, and `quickstart.md`. Check that the plan's Constitution Check names the principles it touches. Give the technical choices from [PLAN.md](PLAN.md) as the argument:

```text
/speckit-plan Python 3.12 with uv; FastAPI with microsoft-agents-hosting-fastapi; delivery through
the http/socket abstraction from spec 002; Graph via httpx with MSAL app-only tokens; the
LLMProvider interface from spec 003; tiktoken for budgeting; pytest, respx.
```

Commit as `docs: plan chat summary (004)`, PR, merge. **Recreate the branch** before step 4.

**4. Checklist** (optional gate). Writes `checklists/<domain>.md`: questions that test whether the requirements in one focus area are complete, clear, and consistent, not whether the code works. Name the focus area in the argument; the skill may ask up to five scoping questions first. This file is separate from the `checklists/requirements.md` that specify wrote.

```text
/speckit-checklist security: Graph permissions, data handling, logging, and what a summary may reveal
```

The skill leaves every item unchecked. Review each one and tick it once the spec and plan satisfy it; where they do not, fix `spec.md` or `plan.md` in the same PR. Leave nothing open: implement stops and asks before it starts when any checklist item is unchecked. Commit as `docs: add chat summary security checklist (004)`, PR, merge. **Recreate the branch** before step 5.

**5. Tasks.** Writes `tasks.md`: setup, foundational, one phase per user story, polish, with `[P]` on tasks that can run in parallel.

```text
/speckit-tasks
```

Commit as `docs: add chat summary tasks (004)`, PR, merge. **Recreate the branch** before step 6.

**6. Analyze** (optional gate). Read-only cross-check of spec, plan, and tasks: coverage gaps, contradictions, constitution conflicts. Fix what it finds by editing the files, then commit as `docs: reconcile spec, plan, and tasks after analysis (004)`, PR, merge. **Recreate the branch** before step 7.

```text
/speckit-analyze
```

**7. Implement.** Works through `tasks.md` phase by phase, ticking tasks as they pass. Stop at a phase checkpoint to review and ship, then continue:

```text
/speckit-implement Stop after Phase 2 (Foundational). Do not start Phase 3.
```

Each phase becomes its own pull request with a `feat:` message, for example `feat: Graph history fetch and transcript building (004, phases 1-2)`. After it merges, **recreate the branch** before continuing with the next phase. Before the PR, run `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pyright`, and check that phase's checkpoint in `tasks.md`.

**8. Converge.** After the last phase, compares the code against the spec, plan, and tasks and appends any unbuilt work to `tasks.md` so one more implement pass can finish it. Repeat implement and converge until converge reports `Converged`.

```text
/speckit-converge
```

### Spikes

A spike such as spec 001 (the Teams socket-mode spike in [PLAN.md §6](PLAN.md#6-socket-mode-spike-timeboxed)) uses the same steps. Spec 001 builds a prototype of Vy's custom socket-mode host (the Teams SDK's transport, copied, with a Vy adapter for the Agents SDK) and tests whether Vy can receive Teams messages over it with a newly created bot. Its result decides where socket mode is used: local development, and production only where the network policy rules out the recommended HTTPS endpoint. Two differences from a feature:
- Its findings and the go/no-go decision go in `research.md`.
- Its prototype code stays on its own branch and is not merged. Only the `specs/001-*` documents are merged.

### Codex CLI

To use the same skills from Codex CLI, install them with `specify integration install codex`; they live under `.agents/skills/`. Replace `/speckit-<step>` with `$speckit-<step>`; everything else, including the branch and PR routine, is identical.
