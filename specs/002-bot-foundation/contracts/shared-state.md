# Contract: shared state

What Vy keeps in Redis (R9, R10, R15). Every key starts with `VY_STATE_PREFIX` (shown here as `vy`) and a digest of the bot's client ID as a hash tag, `vy:{<digest>}:…` (left out of the keys below), holds IDs and states only, and expires. The digest is the first 16 hexadecimal characters of the client ID's SHA-256, or `local` in the local mode. The hash tag keeps one bot's keys in one slot, so every script runs on a clustered Redis as on a single one. Nothing here is content, and no record names a person or a conversation.

Every operation that must be atomic is one Lua script, and scripts take the time from Redis. A call has a time limit of 0.5 s. A call that fails or runs out means "the store is unavailable" to its caller, which then does what its requirement says.

The core sees these as operations of one interface, `StateStore`. The same contract tests run against Redis's stand-in and against the store inside the process that `development` may use.

## Deduplication

| Key | Type | Value | Expires |
|---|---|---|---|
| `vy:claim:<digest>` | string | the constant `1` | `VY_DEDUP_TTL_SECONDS` |

| Operation | Does | Result |
|---|---|---|
| `claim(conversation_id, activity_id)` | `SET key 1 NX PX ttl` | `claimed`, `already_claimed`, or `unavailable` |

The digest is SHA-256 over the conversation's ID and the activity's ID, each with its length before it. A Teams message ID is unique inside its conversation only, so both are needed, and the digest keeps the key from naming a conversation (R10).

On `unavailable` the pod claims in its own memory and reports the fallback (FR-010).

## The socket path

A pod's ID is its host name with a random suffix made at start.

| Key | Type | Value | Expires |
|---|---|---|---|
| `vy:sock:holders` | sorted set | member: a pod's ID; score: its last heartbeat, in Redis's milliseconds | members are removed by their pod when it leaves, by a claim, or when older than `VY_SOCKET_UNTAKEN_SECONDS`; the key itself expires an hour after its last heartbeat, so a deployment that is removed leaves nothing behind |
| `vy:sock:offer:<stopping pod>` | hash | `state` (`open`, `claimed`, `named`, `taken`, `failed`), `taker`, and once named `ids`: a JSON object of region to connection ID | the stop's budget |
| `vy:sock:taker:<pod standing by>` | string | the stopping pod it claimed | the stop's budget |
| `vy:sock:untaken:<stopped pod>` | string | the constant `1` | `VY_SOCKET_UNTAKEN_SECONDS` |

A holder's entry is **live** while its score is within `VY_SOCKET_RECORD_SECONDS` of Redis's time, and **lost** after that.

| Operation | Who | Does, atomically | Result |
|---|---|---|---|
| `heartbeat(pod)` | a pod that holds connections, every 5 s | sets the pod's score to now | |
| `leave(pod)` | a pod that closes in order | removes the pod's entry | |
| `holders()` | a starting pod; a pod standing by, each second | reads the entries and which are live | live and lost pod IDs |
| `claim_lost()` | a pod standing by | removes one lost entry, if there is one | the lost pod's ID, or none. One pod connects for each pod lost (FR-046) |
| `claim_untaken()` | a pod that has stood by for `VY_SOCKET_UNTAKEN_WAIT_SECONDS` with no offer | deletes one untaken-stop record, if there is one | the stopped pod's ID, or none |
| `offer(pod)` | a pod told to stop | writes its offer as `open`; its entry stays live while it waits | |
| `claim_offer(taker)` | a pod standing by | if the taker has no mark and an offer is `open`: sets the offer to `claimed` with the taker, and writes the taker's mark | the stopping pod's ID, or none. Exactly one taker for an offer, and one offer for a taker (FR-069) |
| `name(pod, ids)` | the stopping pod, when its offer is `claimed` and no renewal of its own is under way | writes the connection IDs and sets `named` | |
| `read_offer(pod)` | both pods, while the handover runs | reads the offer | its state, taker and IDs |
| `taken(taker, pod)` / `failed(taker, pod)` | the taking pod | sets the offer's state; on `taken`, adds the taker to the holders | |
| `untaken(pod)` | a stopping pod that no pod claimed in time | writes the untaken-stop record and removes its entry and offer | |

## The sequence of a stop with a taker

```text
stopping pod                         store                          pod standing by
     │  offer(pod)                     │                                   │
     ├────────────────────────────────►│     claim_offer(taker)            │
     │                                 │◄──────────────────────────────────┤
     │  read_offer: claimed            │                                   │
     │  (new renewals refused; one     │                                   │
     │   under way is waited for)      │                                   │
     │  name(pod, ids)                 │                                   │
     ├────────────────────────────────►│     read_offer: named, ids        │
     │                                 │◄──────────────────────────────────┤
     │                                 │       opens one connection per region,
     │                                 │       each naming the ID it replaces
     │                                 │     taken(taker, pod)             │
     │  read_offer: taken              │◄──────────────────────────────────┤
     │  waits for quiet, closes        │                                   │
     │  leave(pod)                     │                                   │
     ├────────────────────────────────►│                                   │
```

- No claim within `VY_SOCKET_TAKER_WAIT_SECONDS`: the stopping pod closes as it would without a handover, and calls `untaken(pod)`.
- `failed`, or no `taken` within `VY_SOCKET_TAKE_SECONDS`: the stopping pod waits for quiet and closes; the stop is counted as failed (FR-049). The pod that failed stands by again, and connects by itself once the other is gone.
- The store unavailable at any step: the stopping pod goes on as with no taker; a pod standing by goes on standing by until its wait ends; a starting pod connects by itself (FR-052).

## What a record can do

A record read back from the store decides only whether a pod connects, and which connection ID it names to Teams' own service. It never decides where a token is sent: a connection is opened to the allowed socket hosts only, whatever a record says (FR-019). A connection ID is used only when it is printable ASCII with no white space and at most 256 characters, since it goes into a header.

Every pod that can reach the store with one bot's credentials is trusted alike: any of them can claim an offer or a lost pod. That trust is meant for one bot's pods. A staging and a production bot do not share a store, or each has its own Redis user limited to the keys under its own digest. A party that could write to the store could make Vy drop requests, by claiming them first, and could make pods connect or stand by at the wrong time, up to Teams' limit of connections. It could read no content, since none is there, and could send no token anywhere. That is accepted: the store requires authentication and TLS, and holds nothing that the pods themselves can't already do.
