# Vy Constitution

## Core Principles

### I. Security and Privacy First (NON-NEGOTIABLE)

Vy reads people's conversations, so access and disclosure are the first design constraint.

- Permissions MUST be the least that a feature needs: resource-specific consent (RSC) scoped
  to the chats Vy is installed in, never a tenant-wide permission where RSC exists.
- A summary is posted to everyone in the chat, so it MUST NOT reveal content that any
  current recipient cannot see. The summary window MUST start no earlier than the latest
  `visibleHistoryStartDateTime` among the chat's members, MUST say so when that shortens
  it, and Vy MUST decline when a member's visible history cannot be read.
- Every inbound request MUST be authenticated end to end: the Bot Service token is
  validated by Vy itself, whichever delivery path carried it. Outbound calls MUST go only to
  allowlisted hosts, including the `serviceUrl` hosts Vy replies to.
- Chat content MUST be sent only to an LLM provider approved for it under the data policy.
  A provider is approved before it is enabled, never after.
- Dev and staging bots MUST be installed only in designated test chats with synthetic
  content; the production bot only where the M365 admin has made it available.
- Secrets MUST come from the secret store or the environment, MUST never be committed, and
  MUST never be logged or returned.

Rationale: a summary in a shared chat is a disclosure to every member. A wrong permission,
a leaked key or a summary that reaches past someone's visible history cannot be taken back.

### II. Chat Content Is Untrusted Input

Messages are written by people and systems Vy does not control, and some will be written
to manipulate it.

- Chat content MUST reach the model as delimited data, never as instructions.
- Model output MUST be rendered as plain text with links defanged, MUST NOT contain
  @mentions generated from model output, and MUST be labelled as AI-generated.
- The summary evaluation set MUST include prompt-injection cases, and a change to the prompt
  or the model MUST pass them.
- A feature that gives the model tools, retrieval or a question-and-answer surface MUST
  revisit these rules in its plan before it is built.

Rationale: in Phase 1a the damage is limited to what Vy posts, a misleading summary or a
malicious link in Vy's voice. Tools would widen it, so they reopen the question.

### III. Channel- and Provider-Agnostic Core

Summarization and business logic MUST NOT depend on a channel, a delivery mode or an LLM
vendor. Channels (Teams, Outlook later), delivery modes (`http`, `relay`, `socket`) and LLM
providers are adapters behind interfaces such as `LLMProvider`. The core MUST NOT import a
channel SDK, a transport or a vendor client. Each provider is reached through its vendor's
own SDK; a framework layer is added only when a spec shows a feature needs it.

Rationale: Vy is built on the Microsoft 365 Agents SDK so that one codebase can serve
several channels, and its delivery path and model providers are decided by policy, not by
code. Keeping them at the edges lets each change without touching the summarizer.

### IV. Stateless by Default

Vy MUST NOT store chat or email content. Shared state is metadata only (activity IDs,
counters, locks, in-flight summary records), kept in Redis with a time-to-live on every key.
Any exception, such as a queue that holds activities in relay mode, MUST be justified in its
spec, with its retention stated and kept to minutes. A request Vy has accepted MUST end in a
summary or a visible error, even when the pod handling it dies.

Rationale: content that is never stored cannot leak from a store. Metadata is enough to
share guard rails across pods and to recover a request a dead pod was handling.

### V. Automated Quality Gates

`ruff check` and `ruff format --check` MUST pass, pyright MUST report no type error in
`src/` and `tests/`, and pytest MUST pass with coverage at or above the floor in
`pyproject.toml`. These run in the pre-commit hook and in CI. gitleaks MUST find no secret,
over staged changes in the hook and over every commit in CI. Trivy MUST report no HIGH or
CRITICAL vulnerability or misconfiguration, and Semgrep MUST report no finding, in CI.

- Core logic (preprocessing, chunking, prompt assembly, command parsing) MUST have tests
  written before its implementation. New behavior MUST ship with tests.
- Microsoft Graph and LLM providers MUST be mocked at the HTTP layer in unit tests.
- The `S` (security) and `ASYNC` rule sets are mandatory; blocking I/O in async code is a
  defect.
- A suppression MUST name its rule and carry its reason, and MUST NOT be made by leaving a
  file or a rule out of a check. The coverage floor SHOULD rise with coverage and MUST NOT be
  lowered without the reason written beside it.

Rationale: the gates are automated and cheap, and they catch the defects that matter most
here: insecure calls, stalled event loops, leaked secrets and vulnerable dependencies.

### VI. Observable Without Content

Every request MUST be traceable by its IDs, its latency, its token counts and its outcome,
and the pilot's measures (completion rate, time to summary, ratings, cost per summary) MUST
come from that telemetry. Logs, traces, metrics and error reports MUST NOT contain message
content, prompts, model output, user names or secrets.

Rationale: operators need to see what Vy does and what it costs, and a log is the easiest
place for content to leak.

### VII. Configuration Over Code, Reversible Decisions

Behavior that differs between deployments MUST come from configuration read through a
`Settings` class from `VY_*` environment variables, documented in `.env.example`, with the
safe local choice as the default. Choices such as the delivery mode (`VY_DELIVERY`) and the
LLM provider and API (`VY_LLM_*`) MUST be switches, not forks of the code. Microsoft's
recommended path is the default; a preview or unsupported path, such as socket mode, is
used only where a recorded decision requires it. Notable decisions MUST be recorded in
`PLAN.md`.

Rationale: the step 0 answers and the spike can change the delivery path and the provider
late, and a switch makes that a configuration change rather than a rewrite.

## Technology Constraints

- Python 3.12 or newer, dependencies managed by uv with a committed `uv.lock`, src layout.
- FastAPI with the Microsoft 365 Agents SDK (`microsoft-agents-*`, upgraded together as one
  set) and `microsoft-agents-hosting-msteams` for Teams.
- Microsoft Graph called over `httpx` with app-only tokens; Redis for shared metadata.
- LLM providers through the `openai` SDK for the OpenAI-compatible ones (Chat Completions or
  the Responses API, always stateless) and through the `anthropic` SDK when Anthropic is
  added.
- Ruff is the only linter and formatter, line length 100; pyright is the type checker,
  installed with its Node; both are configured in `pyproject.toml`.
- gitleaks, Trivy and Semgrep each run at one named version, downloaded binaries are checked
  against their release checksums, and GitHub Actions are pinned by commit SHA. The
  repository uses SHA-256 object IDs, so workflows use `actions/checkout` v6.1.0 or later.
- Vy runs on Kubernetes, with at least two pods.

## Development Workflow

- Work happens on a branch and merges to `main` through a pull request.
- Every clone installs the pre-commit hook once; a commit that fails the hook is not pushed.
- Features follow the Spec Kit flow in three kinds of pull request: the spec (specify,
  clarify), the design (plan, checklist, tasks, analyze) and one per implementation phase,
  ending with converge. A spike produces a one-page research note instead.
- Each plan's Constitution Check MUST name the principles it touches and justify any
  deviation.
- Commit messages use the `type: summary` form already in the history (`chore:`, `docs:`,
  `feat:`, `ci:`).
- `PLAN.md` holds the plan and its decisions, and `specs/` the per-feature decisions. The
  README documents how to use and develop what exists, and points to `PLAN.md` for what is
  planned.

## Governance

This constitution supersedes other practices in the repository. An amendment is a pull
request that edits this file, bumps the version by semantic versioning (MAJOR for removing
or redefining a principle, MINOR for adding one or materially expanding guidance, PATCH for
wording), and updates the Last Amended date. Reviewers MUST check pull requests for
compliance with the principles above, and added complexity MUST be justified in the plan.
Spec Kit artifacts live under `specs/` and are reviewed with the code they describe.

**Version**: 1.0.0 | **Ratified**: 2026-12-10 | **Last Amended**: 2026-12-10
