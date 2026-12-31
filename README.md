# Vy Agent

Vy is an open-source AI assistant for Microsoft Teams. Any organization, or anyone with their own Microsoft 365 tenant, can deploy her there.

Her focus is security incidents. In the group chats and channels where a team works on an incident, she summarizes the conversation, keeps track of who is doing which task, and helps with the investigation, including case lookup in a security operations centre's (SOC's) case system. In a one-on-one chat she is a personal assistant that remembers how you like to be addressed and the tone you prefer. Email summaries come in a later phase. Calendar reminders, scheduled work and actions on a person's behalf are planned after that; each needs its own amendment of the constitution before it is specified. [PLAN.md](PLAN.md) describes them.

- **Built with:** Python, FastAPI, the Microsoft 365 Agents SDK, and Microsoft Graph
- **Channels:** Microsoft Teams first. The Agents SDK can serve other channels, such as web chat, later
- **Languages:** Vietnamese and English, in plain language or as commands
- **LLM:** OpenAI-compatible providers over Chat Completions or the Responses API, with presets for OpenAI, LiteLLM, OpenRouter and Ollama. LiteLLM, the reference production preset, is tested end to end, and any other preset can be on demand; all are stub-tested in CI. Anthropic later
- **Message delivery:** chosen per deployment with `VY_DELIVERY=http|socket`: an HTTPS endpoint, Microsoft's recommendation for production, where the network policy allows a filtered inbound endpoint; Teams socket mode (public preview, Teams only) where it doesn't. Microsoft ships socket mode only in the Teams SDK, so Vy builds its own socket-mode host for the Agents SDK from the Teams SDK's MIT-licensed source. A spike tested it: socket mode is supported for development and staging, and for production once the loss on requests has been measured ([PLAN.md §6](PLAN.md#6-socket-mode-spike-timeboxed))
- **Runs on:** Kubernetes
- **Developed with:** [Spec Kit](https://github.com/github/spec-kit) (spec-driven development)

See [PLAN.md](PLAN.md) for scope, architecture, tech stack, the delivery options and when to use each, the Teams socket-mode spike, and the roadmap. The rules every feature follows are in the [constitution](.specify/memory/constitution.md).

Each deployment, an organization's or a person's, keeps its own record (its answers, approvals and settings) outside this repository, starting from the template in [docs/deployment-record.example.md](docs/deployment-record.example.md) ([PLAN.md §9](PLAN.md#9-roadmap)).

> Status: spec 002, the bot foundation, is being built. Its first three phases are in: settings, logs and counts, the shared store, the clients for sign-in and replies, and the path a message takes, from the check that it is addressed to Vy to a command's reply. On a developer's machine `uv run vy-agent` now answers `echo hello` from the Microsoft 365 Agents Playground, with no credentials and on loopback only. It refuses to start with a bot's credentials: the checks that guard it against Teams are the next phase.

## Development

```bash
uv sync                          # install the project and the dev tools from uv.lock
uv run pre-commit install        # once per clone: runs the gates below on every commit
cp .env.example .env             # your local settings; Git ignores .env
```

### Quality gates

Every gate runs in the commit hook and again in CI, on every pull request and on pushes to `dev` and `main`. What a CI job checks is written once, in `scripts/ci/<job>.sh`, so `scripts/ci/ruff.sh` asks locally exactly what CI asks.

| Gate | What it checks | Commit hook | CI workflow |
|---|---|---|---|
| File checks | Trailing whitespace, a final newline, YAML that parses, leftover merge markers | Yes | (through the hook) |
| gitleaks | Keys, tokens and passwords; rules in `.gitleaks.toml` | Staged changes | `secrets.yml`, every commit in the history |
| Ruff | Lint and formatting; settings under `[tool.ruff]` in `pyproject.toml` | `ruff check --fix`, `ruff format` | `lint.yml`, report only |
| pyright | Types of `src/` and `tests/` | Yes | `lint.yml` |
| import-linter | The core's boundary: `vy_agent.core` imports no channel SDK, transport or vendor client; the contract is under `[tool.importlinter]` in `pyproject.toml` | Yes | `lint.yml` |
| pytest | The test suite with coverage, held to `fail_under` in `pyproject.toml` | Yes, without the repeated trials of the success criteria (the `trials` marker) | `unit-tests.yml`, with the trials; `platforms.yml` runs the dead-connection tests on Linux, macOS and Windows |
| Trivy | Known vulnerabilities in what `uv.lock` installs, and misconfigurations | No | `scan.yml` |
| Semgrep | Insecure code | No | `scan.yml` |

```bash
uv run pre-commit run --all-files   # every hook over the whole repo
uv run ruff check . --fix           # lint, with safe fixes
uv run ruff format .                # format
uv run pyright                      # types; changes no file
uv run lint-imports                 # the core's boundary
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

### Spec Kit workflow

Features are built with Spec Kit, in three kinds of pull request: the spec, the design, and one per implementation phase. The routine, from one-time setup to a worked example, is in [docs/spec-kit-workflow.md](docs/spec-kit-workflow.md).
