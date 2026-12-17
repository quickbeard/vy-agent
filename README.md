# Vy Agent

Vy is an open-source AI assistant for Microsoft Teams, built for security operations centres (SOCs) and their incident conversations; any SOC can deploy it in its own Microsoft 365 tenant. In its first phase it lives in Teams group chats: mention it (`@vy summarize`) and it sends you, privately, a summary of the conversation, with key points, decisions, action items and open questions. Incident features (channels, briefs, task tracking, indicator lists and case lookup) and Outlook support follow; [PLAN.md](PLAN.md) describes them.

- **Built with:** Python, FastAPI, the Microsoft 365 Agents SDK, and Microsoft Graph
- **LLM:** OpenAI-compatible providers over Chat Completions or the Responses API, with presets for OpenAI, LiteLLM, OpenRouter and Ollama. LiteLLM, the reference production preset, is tested end to end, and any other preset can be on demand; all are stub-tested in CI. Anthropic later
- **Message delivery:** chosen per deployment with `VY_DELIVERY=http|socket`: an HTTPS endpoint, Microsoft's recommendation for production, where the network policy allows a filtered inbound endpoint; Teams socket mode (public preview, Teams only) where it doesn't, if a spike shows it works. Microsoft ships socket mode only in the Teams SDK, so Vy builds its own socket-mode host for the Agents SDK from the Teams SDK's MIT-licensed source. A relay in Azure is kept for Outlook later
- **Runs on:** Kubernetes
- **Developed with:** [Spec-Kit](https://github.com/github/spec-kit) (spec-driven development)

See [PLAN.md](PLAN.md) for scope, architecture, tech stack, the delivery options and when to use each, the Teams socket-mode spike, and the roadmap.

Each organization that deploys Vy keeps its own record (its answers, approvals and settings) outside this repository, starting from the template in [docs/deployment-record.example.md](docs/deployment-record.example.md) ([PLAN.md §9](PLAN.md#9-roadmap)).

> Status: planning. No application code yet.

## Development

```bash
uv sync                          # install the project and the dev tools from uv.lock
uv run pre-commit install        # once per clone: runs the gates below on every commit
cp .env.example .env             # your local settings; Git ignores .env
```

### Quality gates

Every gate runs in the commit hook and again in CI, on every pull request and on `main`. What a CI job checks is written once, in `scripts/ci/<job>.sh`, so `scripts/ci/ruff.sh` asks locally exactly what CI asks.

| Gate | What it checks | Commit hook | CI workflow |
|---|---|---|---|
| File checks | Trailing whitespace, a final newline, YAML that parses, leftover merge markers | Yes | (through the hook) |
| gitleaks | Keys, tokens and passwords; rules in `.gitleaks.toml` | Staged changes | `secrets.yml`, every commit in the history |
| Ruff | Lint and formatting; settings under `[tool.ruff]` in `pyproject.toml` | `ruff check --fix`, `ruff format` | `lint.yml`, report only |
| pyright | Types of `src/` and `tests/` | Yes | `lint.yml` |
| pytest | The test suite with coverage, held to `fail_under` in `pyproject.toml` | Yes | `unit-tests.yml` |
| Trivy | Known vulnerabilities in what `uv.lock` installs, and misconfigurations | No | `scan.yml` |
| Semgrep | Insecure code | No | `scan.yml` |

```bash
uv run pre-commit run --all-files   # every hook over the whole repo
uv run ruff check . --fix           # lint, with safe fixes
uv run ruff format .                # format
uv run pyright                      # types; changes no file
uv run pytest --cov                 # tests with the coverage floor
```

If Ruff changes a file, the commit is blocked: stage the file again and commit. A type error is fixed in the code; where a library's types are wrong, silence the line with `# pyright: ignore[<rule>]` and the reason beside it (a bare `# type: ignore` silences nothing). A secret that was committed stays in the history: change it at its provider first, then remove it. Raise the coverage floor as the number rises; lower it only with the reason written beside it.

The scanners that only CI runs can be run locally with the versions CI pins:

```bash
trivy fs --scanners vuln,misconfig --severity HIGH,CRITICAL --exit-code 1 --skip-dirs .venv .
uvx semgrep@1.188.0 scan --metrics=off --error \
  --config p/default --config p/security-audit --config p/owasp-top-ten --config p/dockerfile .
```

Tool versions are pinned in three places that must move together: `uv.lock` (Ruff, pyright), `.pre-commit-config.yaml` (the hooks' revisions) and the workflows (gitleaks, Trivy and Semgrep, each with its release checksum).

## Spec Kit workflow

Features are built with [Spec Kit](https://github.com/github/spec-kit). Each step is a skill run inside a coding agent: Claude Code invokes them as `/speckit-<step>`, Codex CLI as `$speckit-<step>`. The steps of a feature are reviewed in three kinds of pull request: one for the spec, one for the design, and one per implementation phase. Commits stay manual with the `type: summary` form.

### One-time setup

Spec Kit is already set up in this repository (Specify CLI 1.5.0, Claude Code integration, git extension). It was initialized with:

```bash
uv tool install specify-cli
specify init --here --force --non-interactive --integration claude --extension git
```

`specify init` adds `.specify/` (templates, scripts, the constitution) and the Claude Code skills under `.claude/skills/speckit-*/`. The git extension creates the numbered feature branch when a spec is created; its automatic commits are all off, so commits stay manual. A new clone needs nothing more than the skills that are committed; install `specify-cli` only to upgrade Spec Kit (see its upgrade guide), on a branch of its own.

The constitution, `.specify/memory/constitution.md`, sets the principles every spec and plan is checked against: security and privacy first, content Vy reads as untrusted input, a channel- and provider-agnostic core, statelessness, the quality gates, observability without content, and simple, configurable, reversible design. To change it, run `/speckit-constitution` with the change on a branch of its own and open a pull request that also bumps its version (MAJOR, MINOR or PATCH, as its Governance section says).

Spec Kit's own templates make tests optional, while the constitution (Principle V) requires them in every `tasks.md`, first for core logic. Two project overrides in `.specify/templates/overrides/`, which Spec Kit reads before its core templates, close that gap: `spec-template.md` adds a mandatory Testing section that requests tests in every spec, which is the condition `/speckit-tasks` checks, and `tasks-template.md` marks the test tasks as required. Each override is a full copy of the core template with those changes, so after upgrading Spec Kit, compare `.specify/templates/spec-template.md` and `tasks-template.md` with their overrides and carry the upstream changes over.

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

### Before every pull request: recreate the feature branch

Pull requests are squash-merged and the branch is deleted on merge. That means **after every merge, the feature branch you were on no longer exists**, and the next pull request must not start on `main` or on a stale local branch. Before the design pull request and before each implementation phase, run:

```bash
git switch main && git pull
git switch -c 004-chat-summary
```

Skipping this is the most common mistake. The symptoms: a step writes files on `main`, a push is rejected because the remote branch is gone, or a PR shows commits from an earlier pull request that was already merged. If `git status` does not show a clean tree on a branch that was just created from the latest `main`, stop and fix that first.

The spec pull request is the one exception: the specify step's git hook creates the branch for you.

### One feature, end to end

The example is spec 004, chat summaries, from the backlog in [PLAN.md §7](PLAN.md#7-development-process-spec-kit). For another feature, use its own number, branch name, and description.

| Pull request | Steps | Commit as |
|---|---|---|
| 1. Spec | specify, clarify | `docs: add chat summary spec (004)` |
| 2. Design | plan, checklist, tasks, analyze | `docs: design chat summary (004)` |
| 3 and on. Implementation | implement, one phase per pull request; converge at the end | `feat: <what the phase delivers> (004, phases N-M)` |

#### Pull request 1: the spec

**1. Specify.** Describe the feature in one paragraph. The git extension creates the numbered branch, and the skill writes `specs/004-chat-summary/spec.md` plus a spec quality checklist, `checklists/requirements.md`.

```text
/speckit-specify Chat summaries in Teams group chats, delivered privately. When a user @mentions
Vy with "summarize", Vy acknowledges at once (within the HTTPS or socket-mode deadline) and shows
"Working on it…" to that user only, as a Teams targeted message, falling back to the user's
one-on-one chat with Vy. It fetches the chat's messages from Microsoft Graph (RSC
ChatMessage.Read.Chat, last 24 hours by default), starting no earlier than the requester's own
visible history. It drops system messages and its own, summarizes through the LLMProvider
interface (spec 003), with the transcript passed as delimited data, and replaces "Working on it…"
with a private plain-text summary labelled as AI-generated: key points, decisions, action items
with owners, open questions. Out of scope: custom time windows and commands (spec 005), a summary
shared with the whole chat, Teams channels, meeting chats, storing chat content.
```

**2. Clarify** (optional). Asks up to five questions about underspecified areas and writes the answers back into `spec.md` under a `## Clarifications` section. For chat summaries, expect questions such as the summary language and what to do when the requester's visible history can't be read.

```text
/speckit-clarify
```

Review `spec.md`, then commit and open the PR:

```bash
git add specs && git commit -m "docs: add chat summary spec (004)"
git push -u origin 004-chat-summary && gh pr create --base main
```

Merge it. **Recreate the branch** before pull request 2.

#### Pull request 2: the design

Run the four steps on the same branch, reviewing each output as you go, then open one pull request for all of them.

**3. Plan.** Reads the spec and the constitution and writes `plan.md`, `research.md`, `data-model.md`, `contracts/`, and `quickstart.md`. Check that the plan's Constitution Check has a line for every principle. Give the technical choices from [PLAN.md](PLAN.md) as the argument:

```text
/speckit-plan Python 3.12 with uv; FastAPI with microsoft-agents-hosting-fastapi; delivery through
the http/socket abstraction from spec 002; Graph via httpx with MSAL app-only tokens; the
LLMProvider interface from spec 003; Redis for locks and rate limits; tiktoken for budgeting;
pytest, respx; an evaluation set of synthetic transcripts.
```

**4. Checklist** (optional). Writes `checklists/<domain>.md`: questions that test whether the requirements in one focus area are complete, clear, and consistent, not whether the code works. Name the focus area in the argument; the skill may ask up to five scoping questions first. This file is separate from the `checklists/requirements.md` that specify wrote.

```text
/speckit-checklist security: Graph permissions, who can see a summary, prompt injection, data handling, logging
```

The skill leaves every item unchecked. Review each one and tick it once the spec and plan satisfy it; where they do not, fix `spec.md` or `plan.md` before the pull request. Leave nothing open: implement stops and asks before it starts when any checklist item is unchecked.

**5. Tasks.** Writes `tasks.md`: setup, foundational, one phase per user story, polish, with `[P]` on tasks that can run in parallel. Check that every user story has test tasks and that, for core logic, they come before the implementation tasks they cover (constitution Principle V); the spec's Testing section asks for them.

```text
/speckit-tasks
```

**6. Analyze** (optional). Read-only cross-check of spec, plan, and tasks: coverage gaps, contradictions, constitution conflicts. Fix what it finds by editing the files.

```text
/speckit-analyze
```

Commit as `docs: design chat summary (004)`, open the PR, merge. **Recreate the branch** before the first implementation phase.

#### Pull request 3 and on: implementation, one phase each

**7. Implement.** Works through `tasks.md` phase by phase, ticking tasks as they pass. Stop at a phase checkpoint to review and ship, then continue:

```text
/speckit-implement Stop after Phase 2 (Foundational). Do not start Phase 3.
```

Each phase becomes its own pull request with a `feat:` message, for example `feat: Graph history fetch and transcript building (004, phases 1-2)`. After it merges, **recreate the branch** before continuing with the next phase. Before the PR, run `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .`, and `uv run pyright`, and check that phase's checkpoint in `tasks.md`.

**8. Converge.** After the last phase, compares the code against the spec, plan, and tasks and appends any unbuilt work to `tasks.md` so one more implement pass can finish it. Repeat implement and converge until converge reports `Converged`; the last pass goes in the final implementation pull request.

```text
/speckit-converge
```

### Spikes

A spike such as spec 001 (the Teams socket-mode spike in [PLAN.md §6](PLAN.md#6-socket-mode-spike-timeboxed)) doesn't use the full loop. It produces a **one-page research note**, `specs/001-socket-mode-spike/research.md`, written by hand or with the agent and merged in a single pull request (`docs: add socket-mode spike findings (001)`). Creating it under `specs/` keeps Spec Kit's numbering, so the next spec is 002.

Spec 001 runs in full, because many deployments rule out a filtered inbound endpoint; a deployment that allows one uses the HTTPS endpoint Microsoft recommends and needs no socket mode.
- **Stage 1:** the unmodified Teams SDK for Python and a newly created socket-mode bot answer the cheap questions first (is socket mode enabled for the tenant, do group-chat @mentions arrive over the socket). If either fails, the spike ends with a no-go.
- **Stage 2:** only if stage 1 passes, a prototype of Vy's custom socket-mode host (the Teams SDK's transport, copied, with a Vy adapter for the Agents SDK). The prototype stays on its own branch and is never merged.

### Codex CLI

To use the same skills from Codex CLI, install them with `specify integration install codex`; they live under `.agents/skills/`. Replace `/speckit-<step>` with `$speckit-<step>`; everything else, including the branch and PR routine, is identical.
