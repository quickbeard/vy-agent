# Vy Agent

Vy is an AI assistant for Microsoft 365. In its first phase it lives in Microsoft Teams group chats:
mention it (`@vy summarize`) and it posts a summary of the conversation, with key points, decisions,
action items and open questions. More Teams features (being defined) and Outlook support follow.

- **Built with:** Microsoft 365 Agents SDK (Python), Microsoft Graph, and an LLM served through LiteLLM
- **Runs on:** the company Kubernetes cluster
- **Developed with:** [Spec-Kit](https://github.com/github/spec-kit) (spec-driven development)

See [PLAN.md](PLAN.md) for scope, architecture, tech stack, the delivery options (including the
Teams socket-mode spike), and the roadmap.

> Status: planning. No application code yet.
