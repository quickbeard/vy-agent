# Contract: settings

Every setting is a `VY_*` environment variable, read once at start by one `Settings` class and validated there (FR-023). A missing or invalid one stops Vy with a line that names the setting and the rule, and never a value. Each is in `.env.example` with the default below. No setting switches off authentication, the tenant check, the host list, certificate verification, the allowed-conversations guard or the check of the investigator's users (FR-024). A setting left empty is not set.

A list is comma separated. A duration is in seconds.

## Identity and environment

| Setting | Default | Rule |
|---|---|---|
| `VY_ENVIRONMENT` | `development` | `development`, `staging` or `production`; anything else stops Vy (FR-015) |
| `VY_DELIVERY` | `http` | `http` or `socket`; anything else stops Vy (FR-001) |
| `VY_PROFILE` | `assistant` | `assistant` or `investigator`; anything else stops Vy (FR-072) |
| `VY_CLIENT_ID` | empty | the bot's application ID, a GUID, read in lower case. All three credentials, or none |
| `VY_TENANT_ID` | empty | Vy's own tenant, by its ID, a GUID, read in lower case. A domain name is refused: the sign-in service would take it, and the tenant check, which compares IDs, would then refuse every activity |
| `VY_CLIENT_SECRET` | empty | secret; never shown. Read at start only: a new one takes a restart |
| `VY_ALLOWED_CONVERSATIONS` | empty | whole conversation IDs, matched exactly; no wildcard. Unless the environment is `production`, an empty list stops Vy. In `production` a list that is not empty stops Vy (FR-016). Ignored in the local mode |
| `VY_AGENT_ALLOWED_USERS` | empty | the investigator's alone: the directory object IDs of the people it answers, each a GUID, read in lower case. Never the ID Teams gives a bot for a person. With credentials, an empty list or an entry of another form stops the investigator; set on the assistant, it stops Vy (FR-072, FR-073). Ignored in the local mode |

**The local mode** (FR-018) is having none of the three credentials. Vy then accepts unauthenticated activities and skips the tenant check, the allowed-conversations guard and the check of the investigator's users. It refuses to start in that mode when `VY_DELIVERY` is `socket`, when a listening address is not loopback, or when it finds itself in a cluster. `production` is never the local mode: with no credentials it stops Vy, so the rule about the list in `production` and the local mode's ignoring of the list never meet.

**The other profile's settings** (FR-072). Vy refuses to start, naming the setting, when one of these is set:

| As | A setting that stops Vy | Whose it is |
|---|---|---|
| the assistant | `VY_AGENT_ALLOWED_USERS` | the investigator's, above |
| the assistant | `VY_ASSISTANT_APP_ID` | the investigator's: Vy's application ID, from the spec that drops the other agent's posts (PLAN.md §7) |
| the assistant | any setting whose name begins with `VY_CASE_` | the investigator's: the case system's, from the case-lookup spec |
| the investigator | `VY_INVESTIGATOR_APP_ID` | the assistant's: Agent Vy's application ID, from the same later spec |

The names that later specs define are known here only to be refused. The refusal reads the environment and the settings file, since a setting this feature does not otherwise read is not a field of `Settings`. Names are compared without regard to letter case, as the settings class reads them, and a value that is empty or only white space is not set, in the environment and in the file alike.

In a cluster the deployment is not the only thing that writes a pod's environment: Kubernetes gives each new pod variables for the Services of its namespace. A Service named `vy-case-mcp` gives every pod started after it `VY_CASE_MCP_SERVICE_HOST` and more, and the assistant would refuse to start at its next rollout, over a name nobody set. So both workloads set `enableServiceLinks: false`, which Vy needs for nothing, and the line a refusal prints says where such a name can come from: the deployment's settings, the settings file, or a Service of the namespace.

The same variables can reach a setting Vy reads: a Service named `vy-http` or `vy-health` sets `VY_HTTP_PORT` or `VY_HEALTH_PORT` to an address, and Vy refuses to start over a port that is not a number. So when Vy refuses to start in a cluster, over any setting, its message says once that a Service of the namespace may have set it.

In the log's `refused_to_start` line a refused name is written in upper case, and one that still has not a setting's form, as a long name a Service made can, is written as the prefix that matched, `VY_CASE_`. The line on standard error carries the name as it was found.

## Listening

| Setting | Default | Rule |
|---|---|---|
| `VY_HTTP_HOST` | `127.0.0.1` | the messaging endpoint's address; unused in socket mode |
| `VY_HTTP_PORT` | `3978` | |
| `VY_HEALTH_HOST` | `127.0.0.1` | the health listener's address, in both modes |
| `VY_HEALTH_PORT` | `8080` | must differ from `VY_HTTP_PORT` |
| `VY_HTTP_DRAIN_SECONDS` | `10` | how long a stopping pod on the HTTPS path goes on answering (FR-039) |
| `VY_STOP_GRACE_SECONDS` | `30`; in socket mode `65` when the environment is `development`, and required otherwise | the pod's termination grace period, as the deployment set it (FR-051). In socket mode it must cover the waits below plus 5 s |

## Guards and limits

| Setting | Default | Rule |
|---|---|---|
| `VY_REPLY_HOSTS` | `smba.trafficmanager.net` | exact host names Vy may reply to; no wildcard, not empty (FR-019). The default is the public cloud's; a deployment in another Microsoft cloud sets its own |
| `VY_DECLINE_FILE` | empty | the file that holds `on` or `off`, read without regard to case or surrounding white space; any other content declines (R11). Required unless the environment is `development` |
| `VY_DECLINE_POLL_SECONDS` | `15` | 1 to 60 |
| `VY_MAX_ACTIVITY_BYTES` | `262144` | an inbound activity over it is refused (FR-068) |
| `VY_MAX_TEXT_CHARS` | `4000` | an addressed message over it is not routed (FR-068) |
| `VY_HANDLER_SECONDS` | `60` | the time limit of one handler's task (R3) |
| `VY_MAX_IN_FLIGHT` | `32` | the requests a pod handles at one time; one over it gets the busy line (FR-071) |

## Shared state

| Setting | Default | Rule |
|---|---|---|
| `VY_STATE_URL` | empty | a Redis URL. `rediss://` with credentials, except to a loopback host, and with no query string, which could carry options that override Vy's (FR-024). Its path is empty or a database's number. Empty is allowed in `development` only, and means a store inside the process |
| `VY_STATE_CA_FILE` | empty | the authority the store's certificate and host name are verified against; empty means the bundled list. Verification is never off outside loopback |
| `VY_STATE_PREFIX` | `vy` | the start of every key, before a digest of the bot's client ID written as a hash tag |
| `VY_DEDUP_TTL_SECONDS` | `600` | at least 60, and at least ten times the next setting (FR-009) |
| `VY_UPDATE_WINDOW_SECONDS` | `5` | the window of FR-054; provisional until the walking skeleton's record |

## The socket path

Read only when `VY_DELIVERY` is `socket`.

| Setting | Default | Rule |
|---|---|---|
| `VY_SOCKET_REGIONS_REQUIRED` | every region Teams offers | the regions a pod must be connected in to be ready (FR-045). A pod connects in every region whatever this says |
| `VY_SOCKET_SILENCE_SECONDS` | `30` | the silence after which a connection is taken for lost (FR-057) |
| `VY_SOCKET_HOLD_LIMIT` | `16` | activities held on one connection for its ready frame (FR-053) |
| `VY_SOCKET_STANDBY_SECONDS` | `90` | how long a pod stands by before it connects by itself (FR-046) |
| `VY_SOCKET_TAKER_WAIT_SECONDS` | `15` | how long a stopping pod waits for a pod to claim its offer (FR-049) |
| `VY_SOCKET_TAKE_SECONDS` | `15` | how long the taking pod has to connect |
| `VY_SOCKET_QUIET_SECONDS` | `5` | no message for this long, and nothing in flight, is quiet (FR-048) |
| `VY_SOCKET_QUIET_LIMIT_SECONDS` | `20` | the wait for quiet ends here whatever arrives (FR-048) |
| `VY_SOCKET_RECORD_SECONDS` | `20` | a holder's entry is lost this long after its last heartbeat (FR-052); at least four heartbeats |
| `VY_SOCKET_UNTAKEN_SECONDS` | `120` | how long a stop that no pod took over stays on record (FR-046) |
| `VY_SOCKET_UNTAKEN_WAIT_SECONDS` | `20` | how long a pod stands by with no offer before it claims such a record (R15) |
| `VY_SOCKET_FRAMES_SECONDS` | `600` | how often each region's frames and longest silence are recorded (FR-057) |

With the defaults a stop needs up to 15 s for a taker, 5 s for a renewal under way, 15 s for the taker to connect, 20 s for quiet and a margin of 5 s: 60 s. So a deployment in socket mode sets a termination grace period of 65 s and `VY_STOP_GRACE_SECONDS=65`. The setting's default in socket mode applies in `development` only, so a developer who sets only `VY_DELIVERY=socket` starts. In staging and production a deployment in socket mode states the figure: Vy can't read the pod's own, since Kubernetes does not hand it to a container, and a wrong one is found only when a stop is cut short.

## Observing

| Setting | Default | Rule |
|---|---|---|
| `VY_LOG_LEVEL` | `info` | `debug`, `info`, `warning` or `error`. No level logs content |
| `VY_COUNTS_SECONDS` | `60` | how often the counts are written as a log line (R18) |

## Not settings

- The arrival log exists whenever the environment is not `production`, and never in `production` (FR-065).
- The diagnostic commands exist whenever the environment is not `production` (FR-060).
- The bundled certificate authorities and the Microsoft hosts they are checked for (FR-020).
- An explicit proxy: the environment's proxy settings are ignored for Microsoft's hosts, and this feature has no setting for one (the spec's assumptions).
- The LLM settings already in `.env.example` are spec 003's and are not read by this feature.
