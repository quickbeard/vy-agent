# Research: Bot foundation

**Feature**: `002-bot-foundation` | **Date**: 2026-12-29 | **Spec**: [spec.md](spec.md)

Decisions the plan rests on, each with its reason and what was rejected. "The research note" is `specs/001-socket-mode-spike/research.md`. "The prototype" is `spikes/socket-mode/`, which was removed from `dev` on 30 December 2026 and is in its history (R25). Library facts were read from the versions `uv.lock` pins: the Agents SDK packages 1.10.0, MSAL 1.39.0, uvicorn 0.56.0, and the transport copied from `microsoft/teams.py` v2.2.2.

Nothing in the Technical Context is left as NEEDS CLARIFICATION. Fourteen facts about libraries and about Teams are still to be confirmed, each by the task that `tasks.md` names for it; each is listed at the end with what the design does if it turns out otherwise.

## R1. The package layout and the core's boundary

- **Decision**: one distribution, `vy_agent`, in the src layout. `vy_agent.core` holds everything that is neither a channel, a delivery path nor a vendor client: Vy's own activity types, the order of checks from step 5 on, the addressed check, text clean-up, the command registry, and the interfaces (ports) the core calls. Adapters sit beside it: `teams` (the channel), `delivery.http` and `delivery.socket` (the paths), `state` (Redis), `outbound` (HTTP clients, sign-in, Graph), `commands` (handlers). `vy_agent.app` wires them.
- **The check** (FR-032): `import-linter`, a development dependency, with one "forbidden" contract. `vy_agent.core` may not import, directly or through another module of Vy, any of: `microsoft_agents`, `microsoft_teams`, `fastapi`, `starlette`, `uvicorn`, `websockets`, `aiohttp`, `httpx`, `httpx2`, `requests`, `msal`, `redis`, `openai`, `anthropic`, nor Vy's own adapter packages. It runs as a commit hook and in CI's lint job, and a test feeds it a package whose core imports a channel SDK and expects a failure (SC-010).
- **Rationale**: constitution principle III names the three things the core may not import. A contract over a package path is the form the constitution asks for, and import-linter follows indirect imports, which a search for `import` lines does not.
- **Alternatives**: a script of Vy's own over `ast` (finds direct imports only, and is one more thing to maintain); a pytest test alone (runs in the hook and in CI already, but the check then has no name of its own in either).

## R2. Vy's own activity type, and the delivery interface

- **Decision**: the Teams adapter turns each Agents SDK `Activity` into `Inbound`, a frozen value of the core (see [data-model.md](data-model.md)). The core never sees an SDK object. The delivery interface (FR-002) has two calls, and both paths use both:
  - `admit(inbound) -> Admission`: steps 2 to 4 of FR-066 (own tenant, listed conversation, arrival log). It does no I/O but the log line and the count. Step 1 belongs to the path: a path builds an `Inbound` only from an activity it has authenticated.
  - `handle(inbound, replier) -> Outcome`: steps 5 to 9 (message or qualifying update, addressed, claim, switch, route).
- The HTTPS path calls `admit` and then `handle` for each request. The socket path calls `admit` on each frame as it arrives, holds the activity if its connection is not ready (R14), then calls `handle`. That is the one place where the paths differ, and FR-066 asks for it.
- **Rationale**: FR-066 fixes one order and says where a held activity waits, between steps 4 and 5. Splitting the order at that point gives each path the same two calls, so nothing after `admit` knows the path.
- **Alternatives**: handing the SDK's `TurnContext` to the core (breaks principle III); one call for all nine steps (the socket path could not log an arrival before the hold).

## R3. Acknowledge first, handle after

- **Decision**: a path acknowledges an activity as soon as `admit` has run: the HTTP answer, or the reply frame on the socket. `handle` runs as a task that Vy tracks, after the acknowledgement. A handler replies through a `Replier` that sends proactively with the conversation's reference, kept in memory for the life of the task and nowhere else. The tracked tasks are what a stopping pod finishes or logs by ID (FR-026), and what the socket path's wait for quiet counts (FR-048).
- Each tracked task has a time limit: a setting, 60 s by default. At the limit the requester gets the fixed error line, and the failure is recorded.
- The number of tracked tasks is bounded by `VY_MAX_IN_FLIGHT`, 32 by default. A request over the bound is not routed: the requester gets the fixed line that says Vy is busy, and it is counted (FR-071). The fixed lines are bounded too, since each is a send to Teams and under load there would be one for every request past the bound: at most 8 are being sent at one time, and a conversation gets one of each kind in 30 s. A request past either gets no line and is counted by which bound it met. Both are fixed values and not settings. Teams limits how many messages a bot may send to one conversation and answers 429 past it, and then the real replies there would fail with the lines.
- **Rationale**: FR-003. It is also the shape spec 004 needs, where a summary takes far longer than either deadline, so the contract a handler sees does not change later. The prototype answered its `slow` command the same way on the socket path.
- **Alternatives**: replying inside the turn (simplest for `echo`, but FR-003 would hold only while handlers stay fast, and spec 004 would change the handler contract); a queue between acknowledging and handling (content at rest, against principle IV).

## R4. How the Agents SDK is used

- **Decision**: Vy uses the SDK's adapter and connector, and not its `AgentApplication`. Each path gives the adapter one turn function of Vy's own, which builds the `Inbound`, calls the delivery interface and returns. Replies and proactive sends go through the adapter. The adapter's `on_turn_error` is replaced, because the SDK's default posts the exception's text into the chat (FR-012).
- **Rationale**: `AgentApplication` routes on message text and brings turn state and storage. FR-004 forbids deciding from text, and FR-007 gives the router its own rule. The adapter alone is what the prototype ran on.
- **Alternatives**: `AgentApplication` with routes (two routers, and state Vy must not keep); no SDK at all (Vy would own the connector's protocol, which the constitution's technology constraints rule out).

## R5. Sign-in

- **Decision**: Vy builds its own sign-in client on MSAL's `ConfidentialClientApplication` and gives the SDK a small object that implements the SDK's connection and token-provider protocols on top of it. The MSAL client gets an HTTP session of Vy's own: verified against the bundled authorities (R7), with the environment's trust and proxy settings ignored, a time limit on every call, and keep-alive on its sockets. The client is built and the first bot token fetched at start, in a worker thread with a time limit, before the pod listens, connects or stands by (FR-044). Every later fetch runs the same way, in a worker thread with a time limit, and a token is renewed in the background ahead of its expiry, so that no request waits on the sign-in service. Ahead means ten minutes, or half the token's life where that is sooner, and never within a minute of the fetch before: a tenant may give tokens that last ten minutes, and a fixed ten minutes ahead would have such a token due the moment it arrived. The reason for renewing in the background: finding 1 was a renewal that hung, and by then a pod holds connections. One client serves the bot token and the Graph token. The credential is the client secret; a certificate or a federated credential can be added later behind the same object. The secret is read at start only, so replacing it is a rollout, and the documentation says so.
- **Rationale**: the SDK's own MSAL connection builds its client with no HTTP session, so the environment's trust settings apply (against FR-020) and the fetch of the tenant's configuration has no time limit (finding 15, FR-021). The prototype worked around both by changing a library's global socket options; a client of Vy's own needs no such patch.
- **Alternatives**: subclassing the SDK's `MsalAuth` and replacing its private factory method (breaks on an SDK upgrade without notice); the global patch of the prototype (affects every library in the process, and does nothing for FR-020).

## R6. Outbound HTTP

- **Decision**: one module, `vy_agent.outbound`, builds every client Vy uses or hands to a library. Each client is bound to one purpose, one token audience and a fixed set of hosts:

  | Client | Library | Hosts | Token it may carry |
  |---|---|---|---|
  | Sign-in | `requests` (inside MSAL) | the sign-in host | the client secret, to that host only |
  | Reply | `aiohttp` (inside the SDK's connector) | `VY_REPLY_HOSTS` | the bot token |
  | Graph | `httpx` | `graph.microsoft.com` | the Graph token |
  | Socket negotiate | `httpx2` (inside the copied transport) | `<region>.botapi.skype.com`, exact, for the transport's own regions | the bot token, to these hosts only |
| SignalR negotiate | the same client | `*.service.signalr.net`, as the answer before it named | the access token that answer issued, and never the bot token |
  | Socket | `websockets` | `*.service.signalr.net` | the socket's access token |

  Every client verifies against the bundled authorities, ignores the environment's trust and proxy settings, follows no HTTP redirect, has a connect and a read time limit, drops an idle connection after 20 s and sets keep-alive on its sockets. A request to a host outside its set is refused before it is sent and counted, and no token leaves Vy (FR-019). The SignalR host is the one host matched by its ending. The ending is Azure SignalR Service's own domain, where any Azure customer can create a name, so it does not say who runs a host. What bounds it is that the name comes from Microsoft's answer over verified TLS, and that only the token that answer issued is sent there. SignalR's own redirect, a field of the negotiate answer and not an HTTP redirect, is followed by the copied transport for up to ten hops; Vy's client checks the host of each. An explicit proxy is not supported in this feature (the spec's assumptions).
- **The reply client keeps its connection** (FR-021): Vy gives the adapter its own client factory. For each turn it builds the SDK's Teams connector client with a session on one shared `aiohttp` connector that outlives the turn, so closing the turn's session leaves the connection to the reply host open. The factory keeps the SDK's token handling.
- **Before any reply**, the activity's reply address is parsed as a URL and checked: its scheme must be `https`, it must carry no user information, its port must be absent or 443, and its host, in lower case, must be one of `VY_REPLY_HOSTS` exactly. The list guards against a forged activity and not against the operator, who holds Vy's secret as well as its settings; FR-024 holds because no setting removes the check. In the local mode of FR-018 the only reply hosts are loopback names, and `http` is allowed for them alone.
- **Rationale**: four libraries make Vy's outbound calls, and findings 1, 3 and 15 were each one library's default. Building every client in one place is the only way a test can show the rule holds for all of them. The research note measured two reply durations, about 0.24 s and 0.6 s, and found that the SDK opens a new session for each turn.
- **Alternatives**: one HTTP library for everything (not possible: three of the four are inside libraries); the SDK's own SSRF-checked session (it checks resolved addresses, but opens a new session per turn and uses the environment's trust).

## R7. The bundled authorities, and the check at start

- **Decision**: the list of public certificate authorities is the `certifi` package at the version `uv.lock` pins, which the image installs with every other dependency. Vy builds one TLS context from that file and gives it to every client of R6. At start, with credentials configured, Vy opens a TLS connection with that context, sending nothing, to the sign-in host, each reply host, Graph, on the HTTPS path the host of Bot Service's signing keys, and in socket mode each region's negotiate host. A certificate that does not verify stops Vy with the host's name (FR-020). A host that can't be reached is not a certificate failure: Vy tries again with a pause, reports the host in its health, and is not ready while the host is one it needs to take messages: the sign-in host, and in socket mode a required region. Graph and a region that is not required never hold a pod back (FR-027, FR-045). The SignalR host is known only from the negotiate answer, so it is verified when the socket is opened, before the access token is sent; a certificate that does not verify there on a pod's first connection stops the pod in the same way. After the start, a certificate that stops verifying fails the call before any credential is sent, is logged and reported in health by the host's name, and makes the pod not ready when it needs that host. The pod does not exit for it, since a pod that exits drops the connections it holds. An HTTP redirect from a socket host is a failure that names the host and is never followed (finding 3).
- In the local mode of FR-018 no credential exists, so the check is skipped and Vy starts with no network.
- A list that is out of date fails closed: a host whose authority is newer than the list does not verify, and Vy stops or is not ready by the rules above. The list changes only with an upgrade of the lock file, which is also how a withdrawn authority leaves it.
- **Rationale**: a file pinned by the lock file is the same list on every developer platform and in the image, and it changes only with a reviewed upgrade. The prototype checked the issuer's name, which shows inspection but does not prevent it.
- **Alternatives**: the image's system store (differs between a developer's machine and the image, and a deployment can add to it); pinning Microsoft's issuers (breaks when Microsoft changes issuer, and the research note found the hosts' addresses are not fixed).

## R8. The HTTPS path and the health listener

- **Decision**: FastAPI on uvicorn, embedded: Vy creates the servers and owns the process's signals. Two ASGI applications on two ports:
  - the messaging application: `POST /api/messages` and nothing else, with Vy's own token check as middleware, so a request with no valid token is refused before its body is read (FR-037): PyJWT, on keys fetched from Bot Service's key address by a client of R6, kept for at most a day and refreshed for an unknown key ID at most once in five minutes. The token's reply address is compared with the activity's once the body is read, before `admit`. The SDK's own check is not used: read in 1.10.0, it does not check the issuer unless asked and then still accepts the tenant's own, lets a reply address that disagrees through unless its host validator is on, and fetches keys with a client that takes no TLS context and no time limit of Vy's (FR-020, FR-021). Token validation is then Vy's own code in a place where a mistake admits anyone, so the pull request that adds it asks for a security review, and its task reads Microsoft's rules for a token from Bot Service and adds whatever they ask beyond FR-013's list. It is not created when `VY_DELIVERY=socket` (FR-040). It refuses a body over `VY_MAX_ACTIVITY_BYTES` from its `Content-Length`, or when the stream passes the limit (FR-068).
  - the health application: `GET /livez` and `GET /readyz` and nothing else, on its own port in both modes (FR-038).
- Both bind `127.0.0.1` by default. A deployment sets the addresses, and its manifests expose the messaging port and not the health port, or neither in socket mode.
- uvicorn's server installs its own handlers for SIGINT and SIGTERM. Vy subclasses the server so that it installs none, and stops it from Vy's own stop sequence (R17).
- **Rationale**: two applications make FR-038 a fact of the process and not of a router's configuration. The SDK's FastAPI host and its token middleware are the constitution's default.
- **Alternatives**: one application with both routes (a deployment could not expose one without the other); health by an exec probe (no HTTP answer for an operator, and nothing for CI's job to call from outside the process).

## R9. Shared state

- **Decision**: Redis through `redis-py`'s asyncio client, behind one interface in the core, `StateStore`, whose methods are the operations Vy needs and not Redis commands: claim an ID, and for the socket path the operations of R15. Every key has a time to live, and every key starts with `VY_STATE_PREFIX` and a digest of the bot's client ID, written as a hash tag: `vy:{<digest>}:…`. The digest is the first 16 hexadecimal characters of the client ID's SHA-256, and in the local mode, where there is no client ID, the word `local`. It keeps two honest bots that share a store out of each other's records, whatever their prefixes, and it is what lets a deployment give each bot a Redis user limited to its own keys. It does not protect one bot from another that holds the store's credentials: a staging and a production bot do not share a store, or each has such a user. As a hash tag it puts all of one bot's keys in one slot, so the scripts of R15, which touch several keys, run on a clustered Redis as on a single one; the walking skeleton's record says which it ran on. Every call has a time limit of 0.5 s; a call that fails or runs out is "the store is unavailable" for that call, and the caller falls back as its requirement says. The client sends no command a second time. By default it would, after a connection that broke or ran out of time, and a claim sent twice finds its own key: the pod that made the claim would read it as another pod's and drop the request, which is the direction FR-010 is written to avoid. A connection the store closed while it was idle is still replaced before a command is sent on it. Each operation that must be atomic is one Lua script, and scripts read the time from Redis, so no pod's clock decides an expiry.
- `VY_STATE_URL` must use `rediss://` and carry credentials, except to a loopback host (the spec's assumption for local work), and must carry no query string: the client reads connection options from one, such as the one that turns certificate verification off, and they override what Vy passes. Vy takes the host, the port, the user, the password and the database from the URL and builds the connection itself, with the certificate and the host name both verified against the file `VY_STATE_CA_FILE` names, or against the bundled authorities when it names none: the store is not one of Microsoft's hosts, so a deployment's own authority is allowed for it, and with such an authority the host name is the half that matters, since it usually signs for every service in a cluster. A URL with a query string stops Vy at start, naming the setting (FR-024). With no URL, allowed only when `VY_ENVIRONMENT` is `development`, the store is an in-process one with the same interface.
- The store's state shows in health as `ok`, `unavailable` or `local`, and each fallback is counted.
- **Rationale**: the constitution names Redis, and principle IV asks that every record expire. An interface of operations keeps `redis` out of the core (R1) and lets the tests run the same contract tests against Redis's stand-in (`fakeredis`, already a development dependency) and the in-process store. The stand-in has no slots and is not Redis, so the same tests also run against a real Redis in CI's image job. That shows the scripts on Redis itself. It does not show them on a cluster, which the first deployment on one does.
- **Alternatives**: Redis transactions with `WATCH` (several round trips, and retries under contention); Kubernetes leases for the socket path's coordination (ties Vy to the Kubernetes API and its permissions, for a store Vy has anyway).

## R10. The deduplication claim

- **Decision**: after the addressed check, `SET <prefix>:claim:<digest> 1 NX PX <ttl>`, where the digest is SHA-256 over the conversation's ID and the activity's ID, each with its length before it. The pod that sets it handles the activity. A Teams message ID is its creation time in milliseconds and is unique inside its conversation only, so the ID alone would make two requests sent from two chats in the same millisecond one request, and the second would be dropped as a duplicate with nothing but a count. The value is a constant and the key names no conversation, so a claim holds nothing readable (FR-009). The same pair identifies an activity in the pod's own table of the fallback, and in the walking skeleton's scripts (R24). The life of a claim is `VY_DEDUP_TTL_SECONDS`, 600 by default, and Vy refuses to start when it is under 60 s or under ten times the window of R12. While the store is unavailable, a pod claims in its own memory, in a table bounded by count and by the same life (FR-010). An activity with no ID is dropped and counted.
- **Rationale**: one command, atomic by itself. Ten minutes is ten times the spec's floor and costs a few bytes for each addressed message.
- **Alternatives**: claiming before the addressed check (writes a record for every message of every chat, against FR-005); a Bloom filter or a set (no expiry for each ID).

## R11. The decline-everything switch

- **Decision**: a file. `VY_DECLINE_FILE` names it. Its content, with surrounding white space removed and case ignored, is `on` or `off`. Each pod reads it at start and every `VY_DECLINE_POLL_SECONDS`, 15 by default. A file that can't be read is "can't read the state": a pod that has read it before keeps its last state and says `stale` in its health, and a pod that has not declines every request, says `unread`, and is not ready (FR-017, FR-027, FR-045). A file that is read and holds anything else is `invalid`: the pod declines every request, as with `on`, and says so in its health and its log, since an unclear instruction to a switch whose purpose is to stop Vy is read as the safe one. A running pod acts on `invalid` only when two reads in a row gave it, so a file caught while it is being written does not switch Vy off; that delays an unclear instruction by one poll. In Kubernetes the file is a key of a ConfigMap mounted as a volume, which the kubelet updates in place with no restart; the documentation says to mount the directory, since a `subPath` mount is never updated. The setting is required unless `VY_ENVIRONMENT` is `development`, where an unset one means the switch is off and the health says there is none.
- **Rationale**: the clarification of 26 December says the switch works while the shared state store is unavailable, which rules the store out as its source. A mounted file needs no permission to the Kubernetes API, changes without a new image or a restart, and is a plain file for a deployment that is not on Kubernetes.
- **Alternatives**: a key in Redis (fails the clarification); an environment variable (a change is a rollout, which on the socket path costs a handover for each pod); the Kubernetes API (a service account permission for one flag).
- **The five minutes** (SC-005): the kubelet's delay plus one poll. The delay is to be confirmed on the staging cluster by the walking skeleton, which times the switch.
- **Who may change it**: whoever can write the file can turn Vy off and on. Limiting that is the deployment's, and the documentation says so.

## R12. A `messageUpdate` handled as the message

- **Decision**: the rule sits in `handle`, at step 5, in the core (FR-055). The Teams adapter gives `Inbound` two times for an update, both from Teams: the message's creation time, which is the message's ID read as milliseconds, and the update's own timestamp. An update qualifies when both are present and the second is at most `VY_UPDATE_WINDOW_SECONDS` after the first. A qualifying update then goes through steps 6 to 9 as a message, with the message's ID in its conversation as what is claimed (R10), so a `message` that follows it, or a second update, fails the claim. While the store is unavailable no update qualifies, and each that would have is counted.
- **The ID as a time is what the spike saw, and Microsoft does not promise it.** The adapter reads an ID as a creation time only when it is all digits and a plausible time; otherwise the update carries no creation time and is an edit, as FR-054 says of an update without both times. The walking skeleton's record compares every message's ID with the creation time Graph gives.
- **The window's provisional default is 5 s.** The one update the research note timed came 0.18 s after its message was created (finding 17), and the list of actions tests an edit made within two or three seconds. The walking skeleton's record confirms or changes it (FR-062).
- **Rationale**: FR-054 as written after the second review: the claim at step 7 settles whether it is handled, and the store is not read before it.

## R13. The socket host and the copied transport

- **Decision**: the seven files of Microsoft's transport are copied unchanged into `src/vy_agent/delivery/socket/transport/`, with the licence, the commit they came from, and a README that says how to copy a newer tag (FR-042). The prototype added one comment to one file, a Semgrep suppression; Vy leaves the files exactly as published and excludes the folder in each tool's own configuration, with the reason beside it. The host attaches at the transport's public seams only, and reads or replaces no private attribute:

  | Seam | What Vy does there |
  |---|---|
  | `SocketModeTransport.create_connection`, overridden | wraps the connection's three handlers: `on_activity` (hold, then handle), `on_ready` (the connection's ID, release of what was held), `on_closed` (how it ended, and what was admitted on it and never handed on) |
  | the `http_client` option | Vy's negotiate client (R6). Its request hook adds the header that names a replaced connection for a takeover, and refuses a renewal while the pod is giving its connections away (FR-050) |
  | the `websocket_factory` option | Vy opens the socket itself, with its TLS context, and wraps it. The wrapper sees every frame as it arrives: it counts frames and silences (FR-057), refuses a frame over the size limit (FR-068), and for each activity frame, read with the transport's own public parsers, runs `admit` (steps 1 to 4 of FR-066) |
  | `SocketModeTransportOptions` | the regions, and the silence after which a connection is lost (`server_timeout`, FR-057) |
  | `start`, `stop`, `stop_event`, `wait_for_shutdown` | connecting, standing by, and closing |

- **The copy is watched.** Code that is copied is not a package, so no lock file pins it and no scan of the image reports a known flaw in it. A scheduled CI job compares the seven files with the same files at the latest release of `microsoft/teams.py` and fails when they differ, so that a change upstream is seen within a week and reviewed. It is not a check on pull requests. A failure is the repository's maintainer's to review. Semgrep is run once over the copy when it is added, and its findings are kept with that pull request's review.
- **What the host keeps itself**, where the prototype read the transport's internals: each region's serving connection ID (from the ready frame), the activities in flight (Vy's own tracked tasks, R3), and when a message last arrived.
- **Rationale**: FR-042 asks that a later copy replace the transport without losing Vy's behaviour. A hook on a private name fails silently when Microsoft renames it. The public seams are a subclass method, two constructor options and a dataclass.
- **Alternatives**: the prototype's wrapper around the connection's private frame handler (sees every frame, but by a private name); a fork of the transport (against FR-042).
- **A frame the transport discards**: the transport drops an activity frame that arrives on a connection it has already told to close, before any handler is called. Because `admit` runs at the socket, such a frame still has its arrival line. When a connection ends, the host counts what was admitted on it and never handed on, with the IDs outside production, so that a loss of that kind is told from a frame that never came (FR-065, FR-070).

## R14. Holding an activity for its ready frame

- **Decision**: in the wrapped `on_activity`, which the transport calls for an activity that `admit` has already seen at the socket: if the connection's ready frame has not come, the activity waits in that connection's queue. When the frame comes, the wrapped `on_ready` first lets the transport mark the connection as serving and then releases the queue in the order of arrival. The wait ends early in three ways, each counted: the queue is over `VY_SOCKET_HOLD_LIMIT` (16 by default), and the activity is answered on the socket as an error; the envelope's deadline less a margin passes, with the same answer; or the connection closes first, and the activity is counted as lost with its ID (FR-053).
- **Rationale**: finding 17. The transport refuses an activity whose connection is not yet the region's serving one, and it marks the connection as serving inside its own ready handler, so releasing after that handler has run is enough.
- **Alternatives**: overriding the transport's `dispatch` to let early activities through (they would be handled on a connection the service has not confirmed).

## R15. The handover through the store

The records and their atomic operations are in [contracts/shared-state.md](contracts/shared-state.md). The decisions:

- **Who holds connections** is a sorted set of pod IDs scored by each pod's last heartbeat, in Redis's time. A pod that holds connections renews its entry every 5 s. An entry older than `VY_SOCKET_RECORD_SECONDS`, 20 by default, is a pod that left without saying so. Twenty seconds is four missed heartbeats, so a store that fails over or a pod that loses its route for a few seconds is not read as a crash (the edge case the second review named), and a crash is noticed well inside the 90 s a pod standing by would otherwise wait.
- **A pod that starts** reads the set. With no live holder it connects at once. Otherwise it stands by, and each second it tries, in this order: to claim a stopping pod's offer; to claim an entry that has expired; and, once it has stood by for `VY_SOCKET_UNTAKEN_WAIT_SECONDS` (20 by default) with no offer, to claim a stop that no pod took over. Each claim is one script, so one pod connects for each pod whose connections were lost, and exactly one pod takes a stopping pod's connections (FR-046, FR-069). After `VY_SOCKET_STANDBY_SECONDS` it connects by itself.
- **A pod told to stop** marks itself as stopping and writes an offer. A pod standing by claims it; a pod can hold one claim at a time. The stopping pod then refuses new renewals (R13), waits up to 5 s for a renewal already under way to finish or fail, and only then writes its connection IDs into the offer, read at that moment. A renewal that is past the negotiate client's hook would otherwise finish a second later and leave a serving connection that the offer does not name. A wait that runs out is counted, and the stop goes on. The taking pod opens one connection per region naming them. When every required region is ready the taking pod marks the offer as taken, and the stopping pod waits for quiet and closes (FR-047, FR-048). With no claim within `VY_SOCKET_TAKER_WAIT_SECONDS` it closes as it would without a handover and leaves a record of the stop for `VY_SOCKET_UNTAKEN_SECONDS`, 120 by default, for a replacement that starts later (FR-046, FR-049). A takeover that fails, or whose mark never comes, ends in the same wait for quiet and is counted as failed.
- **A record of an untaken stop does not say whose replacement it is for.** After a scale-down no replacement comes, and the record would be claimed by the first new pod of the next rollout, which would then connect by itself and not stand by; the old pod it was to take over from would find no taker and leave a record of its own, and so on through the rollout. Pods can't know how many pods a deployment wants, so two things limit it. A pod standing by claims such a record only after `VY_SOCKET_UNTAKEN_WAIT_SECONDS` with no offer, so a rollout's new pod takes the offer of the pod it replaces, which Kubernetes stops within seconds of the new pod being ready, and the record expires unclaimed. And the record lives two minutes and not five. The cost is that a true replacement connects up to 20 s later than it could. The documentation says that a rollout whose first stop comes later than that wait, within the record's life after a scale-down, runs without handovers, which the count of stops with no taker then shows. A failed takeover leaves no such record.
- **A pod that leaves in order** removes its entry, so it is never read as a crash.
- **The store unavailable**: a starting pod connects by itself, a pod standing by goes on standing by until its wait ends, and a stopping pod closes as with no taker. Each is logged and counted (FR-052).
- **No listener** is added: every step is a read or a write of the store (FR-052). The prototype's signed TCP endpoint, its port, its Service and its network policy rule are not carried over.
- **The waits** are settings with the prototype's values as defaults: 15 s for a taker, 15 s for the taker to connect, 5 s of quiet, 20 s at most, 90 s standing by. With the 5 s for a renewal under way and a margin of 5 s the stop needs up to 60 s, so the documentation gives a termination grace period of 65 s for the defaults, and Vy refuses to start in socket mode when `VY_STOP_GRACE_SECONDS` is less than the waits need (FR-051).
- **Rationale**: FR-052 names the store as the only channel, and the prototype's own note called its endpoint a shortcut. Polling once a second matches the prototype's search for a taker and costs two small reads a second for each pod that is standing by or stopping, and nothing for a pod in its steady state but its heartbeat.
- **Alternatives**: Redis pub/sub (a message published while a pod is not subscribed is gone, so polling would be needed beside it); a lock for each region (the transport connects all regions together).

## R16. Readiness

- **Decision**: readiness is computed from state when asked, never from a clock (FR-027).
  - Both paths: settings valid, the check of R7 passed, the first token fetched, and the switch's state read at least once.
  - HTTPS: the messaging application is accepting. A stopping pod is not ready at once and goes on answering for `VY_HTTP_DRAIN_SECONDS` (FR-039).
  - Socket: the pod is connected in every region of `VY_SOCKET_REGIONS_REQUIRED`, or it holds no connection and is standing by. In every other state it is not ready (FR-045, SC-014). A connection that is refused is tried again by the copied transport once its region has connected, on the transport's own schedule: a random pause up to a ceiling that starts at 1 s and doubles to 15 s, or the time the service asks for. Two cases are the host's. At a pod's first connection and at a takeover the transport tries for 30 s and then gives up on every region together. And a refusal with status 401 or 403 it treats as final, on a renewal too. For both the host starts the region again with the same growing pauses. The host counts every refusal, by its status (FR-056).
- The store and Graph are reported and never fail readiness. `/readyz` answers 200 or 503 with a small JSON body of states, which holds no content, no ID of a person or a chat, and no secret.

## R17. Starting and stopping

- **Decision**: the entry point's first statements install a SIGTERM handler that writes one line and exits, before any other import (FR-025). Once the event loop runs, the handler is replaced by one that starts the stop sequence; a second signal ends the process at once. The image runs Vy under `tini` as its entry point, so a signal that arrives before Python's first line ends the process by the default action, which the first process of a container does not get. The stop sequence has one budget, `VY_STOP_GRACE_SECONDS` less a margin of 5 s, and whatever it is waiting for at the end of the budget is closed and logged as forced (FR-026, FR-051).
- On Windows, where a developer runs Vy natively, there is no SIGTERM from the loop; Ctrl+C runs the same sequence. The requirement is on the image (the spec's assumption).
- **Rationale**: finding 10, and the prototype's two remedies, of which the image now carries the second by itself and no longer relies on a deployment's pod settings.

## R18. Logs and counts

- **Decision**: `structlog`, one JSON line for each event on standard output. A processor lets through only the field names of [contracts/logs-and-counts.md](contracts/logs-and-counts.md), and a field outside that list fails the tests and is dropped at run time, so a new field is a reviewed change to the list. Text, names, addresses and tokens have no field. Standard-library loggers of the libraries are set to errors only, and their messages are replaced by the logger's name and the exception's type, because a library's message can quote content (the prototype did the same for the transport). The copied transport is a library for this rule, though its files sit in Vy's package and its loggers so carry Vy's own name: the rule names that folder, since the transport logs failures with the exception attached, and an exception there can hold the socket's address.
- Counts are kept in the process by one registry behind a core interface, and written as a log line every `VY_COUNTS_SECONDS` and at stop. The arrival log is an object that exists only when `VY_ENVIRONMENT` is not `production`; no setting names it (FR-065).
- An error report, in FR-029's sense, is anything written for an exception, standard error included. An exception that nothing handled is written as its type and the place it was raised, never its message, since a library's message can quote the input it refused.
- No address is logged: the socket's carries its access token (FR-022). A host that Vy refused to call is named, since it can come only from an authentic activity or from one of Microsoft's own answers, and a reply host that is missing from the list would otherwise be an outage with no cause in the log: the host name after parsing, in lower case, of letters, digits, dots and hyphens only and at most 253 characters, at most once an hour for a host, from a bounded table. Only the name is logged, never the address.
- The line FR-016 allows for an unlisted conversation is written at most once an hour for a conversation, from a bounded table in the pod's memory, so that repeating a mention can't fill the log.
- **Rationale**: the spec's assumptions leave export, retention and alerts to spec 006. A registry that logs is enough for the walking skeleton's record, and the same interface takes an exporter later. No new dependency.
- **Alternatives**: OpenTelemetry metrics now (an exporter and its endpoint are spec 006's decision); Prometheus's client (a new dependency and a third listener).

## R19. Settings

- **Decision**: one `Settings` class on `pydantic-settings`, prefix `VY_`, read once at start. Every setting, its default and its rule are in [contracts/settings.md](contracts/settings.md). A validation error is turned into one line for each setting, with the setting's name and the rule it broke and never a value. The local mode of FR-018 is not a setting: it is the state of having none of the three bot credentials, and Vy then refuses any listening address that is not loopback and refuses to start when it finds Kubernetes' service environment or its service account folder. With any credential set, all three are required. `production` with no credentials stops Vy, so a production bot is never in the local mode (FR-018).
- The prototype's unprefixed names in `.env.example` (`CLIENT_ID`, `TENANT_ID`, `CLIENT_SECRET`, `TEST_CONVERSATIONS`) are replaced by `VY_` names when the prototype is removed (R25).

## R20. The two diagnostic commands

- **Decision**: `echo` and `read` are handlers in `vy_agent.commands`, registered through the registry of FR-008 by the composition root, and only when `VY_ENVIRONMENT` is not `production`. `echo` sends back the text after the command word, up to 1,000 characters, with the text format set to plain and no entities ([contracts/commands.md](contracts/commands.md)). `read` works in a group chat: it pages the chat's messages through Graph up to a fixed number of pages, reads its members, and replies with three counts. The text of what it reads is never kept past the page that carried it. The reads go through the Graph client of R6, so they follow the outbound rules and the Graph token goes to Graph only (FR-064).
- **Rationale**: FR-060 and SC-010. A reply whose format is plain and that has no entities can't carry a mention, a link or a card made from what a person typed.

## R21. The image and its CI job

- **Decision**: a `Dockerfile` at the repository's root, in two stages: `uv sync --frozen --no-dev` into a virtual environment, then a slim Python image with that environment, `tini`, a numeric user without root rights, and no `pip`. Base images are pinned by digest. `scripts/ci/image.sh` builds it, starts a container with no credentials, asks its two health answers through `vy-agent probe`, a subcommand that calls the health listener from inside the container, stops it with a signal and checks the exit and the last log line, starts another and signals it within its first second, and runs Trivy over the image. A CI workflow calls the script on every pull request (FR-031). Making the job a required check is a setting of the repository, done by its maintainer when the workflow first runs.
- **Rationale**: the README's rule that a job's logic lives in `scripts/ci/<job>.sh`, so the same script runs wherever a copy of the repository has its own pipeline.

## R22. The Teams app manifest

- **Decision**: `teams/manifest.template.json` with named placeholders, two placeholder icons, and `vy-agent manifest`, a subcommand that fills the template from settings and writes the app package. A test fills it with made-up IDs and checks what Vy depends on: the two scopes, exactly the two resource-specific permissions, no other permission, no valid domain and no capability but the bot, the bot's ID equal to the client ID, and well-formed IDs (FR-033, FR-034). The manifest's schema version is the generally available one when the template is written, and the template names it. Microsoft's schema file is not copied into the repository, since its licence is not stated; the deployment's upload validates the package against it, and the walking skeleton is that upload.
- Meeting chats: `Inbound` has a place for the conversation's kind, and the Teams adapter records, by name only, which fields an activity from a meeting chat carries. The rule is fixed from the walking skeleton's record (FR-034, FR-062).

## R23. Tests

- **Decision**: everything runs on loopback with no credentials (the spec's Testing section).
  - A stand-in for Teams' socket service: a local negotiate endpoint and SignalR socket that can send an activity before the ready frame, send an update in place of a message, go silent, close, and refuse a connection over the limit. The prototype's offline test is its starting point (R25). Vy's own client factories (R13) point the transport at it.
  - A stand-in for the reply service that records what Vy sends, and one for the keys that sign Bot Service tokens, so token validation is tested with made-up keys.
  - Graph and the sign-in service mocked at the HTTP layer with `respx`; Redis with `fakeredis`, and the store's contract tests run against both stores.
  - A proxy that stops passing bytes without closing, for the test of a dead idle connection (FR-021, SC-009). It needs no special rights, so it runs natively on Linux, macOS and Windows, in a CI job with one runner for each.
  - The trials of the success criteria (1,000 unaddressed messages, 1,000 duplicates, with the case of one ID arriving from two conversations, which is two requests, 100 early frames, 100 updates, 100 stops at random moments) are tests marked `trials`. The commit hook leaves them out for speed; CI runs them.
  - The canary of FR-029 captures every log line, every count and every error report of the five cases, with the arrival log on.
- The coverage floor stays at 90% of Vy's own lines; the copied transport is not measured.

## R24. The walking skeleton's tools

- **Decision**: two scripts under `scripts/skeleton/`, run by the person who conducts the staging run, outside the pods:
  - `delivery_record.py` reads the pods' logs from files and the test chat's messages through Graph with the app's own token, and writes the record of FR-062: for each action on the list, the activity types and counts that arrived, each message missing or extra with its kind, and for each `messageUpdate` its event type, field names and times.
  - `loss_run.py` does the same for FR-070: it knows each message by its conversation and its ID, matches each request to its reply by the number both carry, and reports the lost requests with their kind, the requests answered twice, the parts and gaps of the run, the requests set aside around a replaced pod, the share answered within 3 s, and what each remedy caught.
- Both hold a message's text in memory only while they match it, and write IDs, types, times and counts. They take the chat's ID and the credentials from the environment, and nothing about a tenant is in the repository (FR-063).
- **Rationale**: the spike's analysis was done with private tools. The spec asks that what holds for any tenant be published, and a published record needs a published method.

## R25. What the design takes from the prototype

The prototype is a reference and not a base (the spec's assumptions). What this design takes from it:

- the shape of the host: an envelope becomes an activity, a claims identity says which bot it is for, the reply frame goes out within the envelope's deadline less a margin (FR-043);
- the header that names a replaced connection, and that a takeover's first connection in a region can name another pod's (FR-047);
- the three rules of the handover and their waits (R15);
- the first token fetched before anything else (R5);
- the stop from the first line (R17);
- what to log for a connection that ends: the cause from the error's type, the close code, the silence (FR-057);
- the stand-in for the socket service in its offline test (R23);
- the image's hardening: a numeric user, no `pip` (R21).

It does not take the pod-to-pod endpoint (R15), the hooks on private names (R13), the global socket options (R5), or the experiment's switches.

With this design merged, nothing more is needed from `spikes/` on `dev`, and its removal is a pull request of its own: the folder, the prototype's lines in `.env.example` and the README, and in each deployment's own manifests the prototype's Service, port and policy rule. It was removed on 30 December 2026, and the files stay in the history. The last commit that holds them is the one before the removal: `git log -1 --format=%H -- spikes/` names the commit that removed the folder, and that commit's parent holds it. No hash is written here, since a copy of the repository with its own history has its own.

## R26. New dependencies

Constitution principle VII asks that each be named and justified.

| Package | Kind | Why |
|---|---|---|
| `websockets` | runtime | the copied transport's socket (FR-042) |
| `httpx2` | runtime | the copied transport's negotiate calls (FR-042) |
| `msal`, `requests` | runtime, already installed through the SDK | Vy builds the sign-in client itself (R5), so it names what it imports |
| `aiohttp` | runtime, already installed through the SDK | the shared connector of the reply client (R6) |
| `certifi` | runtime, already installed through `httpx` | the bundled authorities (R7) |
| `uvicorn` | runtime, already installed through `fastapi[standard]` | Vy embeds the server (R8) |
| `pyjwt`, with its cryptography extra | runtime, already installed through the SDK | Vy checks Bot Service's token itself (R8) |
| `import-linter` | development | the boundary check (R1) |
| `lupa`, through `fakeredis[lua]` | development | Redis's stand-in runs the store's scripts only with it (R9, R15) |

`openai` and `tiktoken` stay in `pyproject.toml` for spec 003 and are not imported by this feature.

## To confirm in implementation

Each is a fact about a library or about Teams that the design relies on and that was not run. The first task that touches it confirms it, and the fallback is the design's if it fails.

| # | Fact | Fallback |
|---|---|---|
| 1 | Every token Bot Service sends for a Teams activity carries Bot Service's issuer and names a reply address (FR-013). The counts of requests rejected for a wrong issuer and for no reply address show it, at zero, in the first deployment that runs the HTTPS path against Teams | FR-013 is changed, by a change to the spec, before that deployment serves people |
| 2 | A proactive send through the adapter works after the turn has ended, on both paths (R3) | the handler replies inside the turn within a budget, and the handler contract gains a "later" call in spec 004 |
| 3 | The SDK's outbound host validator accepts loopback reply hosts in the local mode | it is switched off in that mode only, with Vy's own check in front of it (R6) |
| 4 | The SDK's Teams connector client accepts a session built on a shared connector, and closing it leaves the connector open. **Confirmed** on 30 December 2026: three turns used one connection to the reply host, and closing a turn's client left the shared connector open (`tests/outbound/test_reply.py`) | Vy keeps one long-lived connector client for each reply host and refreshes its token |
| 5 | The region and the connection can be known inside the transport's `websocket_factory`, which is given only the socket's address | `admit` runs in the wrapped `on_activity`, which knows its connection, and the socket wrapper only counts frames; a frame discarded at a close then shows as a count with no ID |
| 6 | The copied transport keeps the old connection when a renewal fails or is refused (FR-056) | the host overrides the public method that retires a connection |
| 7 | uvicorn's server runs without its own signal handlers when its public method for them is overridden | uvicorn runs in its own thread, where it installs none |
| 8 | Keep-alive options can be set on `aiohttp`'s and `websockets`' sockets on Linux, macOS and Windows. **Confirmed in part** on 30 December 2026: on Linux, for the reply client's sockets through `aiohttp`'s socket factory and for the sign-in client's through its connection pool. macOS and Windows are shown by CI's platforms job, and `websockets`' sockets in phase 6 | the idle expiry of 20 s and the read time limit alone, which SC-009 tests either way |
| 9 | A ConfigMap mounted as a volume is updated within a minute or two on the staging cluster | the poll stays, and the deployment's record states the measured delay against SC-005's five minutes |
| 10 | A Teams message's ID is its creation time in milliseconds (R12). It held for every one of the 34,395 messages in the Graph lists the spike saved from four test chats of one tenant, between 17 and 28 December 2026: posts by a flow with a person's account, typed messages and the bot's own replies. Still to see: the ID an update itself carries, by the dev bot's run and the walking skeleton's record | no update carries a creation time, so every update is an edit and the remedy of FR-054 catches nothing; the spec is then changed before this feature is done |
| 11 | Teams shows a reply whose text format is plain as typed, with no Markdown rendered (R20). The walking skeleton checks it with one line of Markdown | `echo` removes Markdown's marks before it replies |
| 12 | A sender that is an app or a bot carries no directory object ID, or is marked as a bot ([data-model.md](data-model.md)). The walking skeleton's list has a message posted by another app | the rule is changed from what that message carries, before spec 004 |
| 13 | One transport can hold every region and lose one at start without losing the others | the host runs one transport for each region, so that a region that is not required never holds the others back (FR-045) |
| 14 | Teams refuses a connection over its limit with a status the transport tries again. The spike never saw the refusal, so the stand-in refuses with 403, 429 and 503 in turn | the host restarts a region the transport has ended; a renewal refused with 401 or 403 has by then closed the connection it was to replace, FR-056 is changed to say so, and `docs/socket-mode.md` states it |
