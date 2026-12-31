# Deployment record: <organization or person>

_Template for a deployment's own record (`PLAN.md` §9). Copy it **outside any clone of this repository**, for example beside the deployment's Kubernetes manifests, and fill it in there. Constitution principle I: a filled-in record MUST NOT be committed to this repository or copied into its specs, issues or pull requests. No secret goes in it either; secrets live in the deployment's secret store._

_Last updated: <date>_

## Deployment checklist

| Question (`PLAN.md` §9) | Answer | Owner | Date |
|---|---|---|---|
| Is a filtered inbound endpoint allowed? | | | |
| If socket mode: do the infrastructure and security teams accept running a Microsoft preview in production, for Vy's whole audience? | | | |
| If socket mode: is it enabled for the tenant (a new bot connects without a 403), and is the tenant's expected message rate within the numbers the spike published? | | | |
| Is traffic to Microsoft's sign-in host, the Bot Connector, Graph and, in socket mode, `*.botapi.skype.com` and `*.service.signalr.net` exempt from TLS inspection, and the socket hosts from blocking? | | | |
| Does the network enforce the outbound allowlist by host name (a network plugin with host-name policies, or an egress proxy that allows by server name without decrypting), or only by address? | | | |
| Is an Azure receiver with a queue or relay (Option B) acceptable, and under what conditions (subscription, region, retention)? | | | |
| Which LLM provider receives content from each agent, which models, and what is it approved for? Agent Vy's is approved for case data | | | |
| Are RSC consent for chats and teams, and custom app upload, enabled? | | | |
| Does the deployment run Vy, Agent Vy or both, and has each its own app registration, bot registration, Redis and LLM profile in each environment? | | | |
| Who may use each agent: for Vy, everyone in the tenant or a group; for Agent Vy, which people, each of whom may ask about a case? | | | |
| Can only Agent Vy's workload reach the MCP and the SOC's identity provider on the network? | | | |
| Who can read the pipeline that carries Agent Vy's log, which records who looked up which case and when? | | | |
| Which test conversations and teams may dev and staging bots use (`VY_ALLOWED_CONVERSATIONS`)? Is there a separate test tenant? | | | |
| Which kinds of channel do incidents use, and can shared channels have external members? | | | |
| For case lookup: an MCP server with case read tools; a confidential client for Vy, with the audience and scope the MCP requires, allowed only the read tools, or where the MCP can't refuse its write tools to that client, who accepted that; who checked that the tools named in `VY_CASE_TOOLS` only read; a separate client and service identity per environment; who rotates and revokes the secret; a test instance with synthetic cases; a tool that finds a case by the reference people type | | | |
| Can the SOC's identity provider issue an MCP token for a person from their Entra sign-in (federation or token exchange)? | | | |
| Which language and time zone does Vy use by default (`VY_DEFAULT_LANGUAGE`, `VY_TIME_ZONE`), what does its persona file say about its creator (`VY_PERSONA_FILE`), and does Vy introduce itself to everyone at install (`VY_INTRODUCE_ON_INSTALL`, off by default)? | | | |
| How long are unused preferences kept (`VY_PREFERENCE_TTL_DAYS`, at most 365)? | | | |
| For email summaries: does the M365 admin consent to the delegated `Mail.Read` permission, and does security approve it? | | | |

## Provider approvals

Every provider that receives real content is approved before it is enabled (constitution principle I). Each one that receives conversation content is approved for "what people paste into a conversation, alerts and case details among it", and its entry says so in those words: no rule of Vy's can keep a pasted case out of a conversation. A change of production model or provider records its prompt-injection evaluation beside its entry (principle II). A gateway (LiteLLM, OpenRouter) is listed with what it routes to; retention terms as published on the date of approval, with the link (`PLAN.md` §4.1).

| Provider (and, for a gateway, what it routes to) | Models | Approved for | Retention terms | Approver | Date | Injection evaluation |
|---|---|---|---|---|---|---|
| | | | | | | |

## Settings

Values for the deployment's non-secret `VY_*` settings (secrets: only where they are stored).

| Setting | Value | Notes |
|---|---|---|
| `VY_PROFILE` | `assistant` or `investigator` | One record's column for each agent the deployment runs |
| `VY_INVESTIGATOR_APP_ID` | | Vy's setting: Agent Vy's application ID, or `none`; changed before Agent Vy's first rollout |
| `VY_ASSISTANT_APP_ID` | | Agent Vy's setting: Vy's application ID, or `none` |
| `VY_AGENT_ALLOWED_USERS` | | Agent Vy's setting: the directory object IDs of the people it answers |
| `VY_DELIVERY` | `http` or `socket` | |
| `VY_ENVIRONMENT` | | `production` only in production |
| `VY_ALLOWED_CONVERSATIONS` | | Test conversations and teams, outside production |
| `VY_LLM_PROVIDER`, `VY_MODEL`, `VY_LLM_BASE_URL`, `VY_OPENAI_API` | | |
| `VY_CASE_MCP_URL`, `VY_CASE_TOKEN_URL`, `VY_CASE_SCOPE`, `VY_CASE_TOOLS` | | Agent Vy's workload only |
| `VY_CASE_REF_PATTERN` | | Agent Vy's setting: the form of a case's reference |
| `VY_CASE_CLIENT_ID`, `VY_CASE_CLIENT_SECRET` | | Where they are stored, not the values |
| `VY_DEFAULT_LANGUAGE` | `vi` or `en` | Conversations' default |
| `VY_TIME_ZONE` | | An IANA name; used when Teams sends no time zone |
| `VY_PERSONA_FILE` | | Where the deployment's persona file is mounted |
| `VY_PREFERENCE_TTL_DAYS` | | At most 365 |
| `VY_INTRODUCE_ON_INSTALL` | | Off unless set |

## Open questions

- <question, owner, date>
