# Data model: Bot foundation

**Feature**: `002-bot-foundation` | **Date**: 2026-12-29 | **Spec**: [spec.md](spec.md) | **Decisions**: [research.md](research.md)

Vy stores no content (constitution principle IV). This file lists what it holds in memory while it handles an activity, and the metadata it shares between pods. Names are the design's; the code may shorten them.

## In memory, for one activity

### Inbound

Vy's own picture of one activity, built by the Teams adapter from the SDK's `Activity` and the only form the core sees (R2). It is immutable and lives as long as the activity is being handled.

| Field | Meaning | Notes |
|---|---|---|
| `id` | the activity's ID | may be missing; then the activity can't be claimed and is dropped (edge cases) |
| `kind` | `message`, `message_update` or `other` | `other` carries the SDK's type name, for the count of FR-011 |
| `conversation_id` | the conversation's ID | required; an activity without one is refused by the path |
| `conversation_kind` | `one_on_one`, `group_chat` or `meeting_chat` | `meeting_chat` is not produced until the rule of FR-034 is fixed |
| `tenant_id` | the tenant the activity names, in lower case | compared with Vy's own at step 2. Teams names it in two places, the conversation and the channel's own data. An activity that names two different tenants names none, and is refused as one that names no tenant |
| `sender_id` | the sender's ID | an opaque ID; never a name |
| `sender_object_id` | the sender's directory object ID, in lower case | what the investigator's list of users holds (FR-073). Missing for an app. By the rule of `sender_kind` below, a sender without one is an app and ends at step 6; if that rule changes (research.md, fact 12), a person without one is refused at step 6a. Never logged, counted or stored in this feature |
| `sender_kind` | `person` or `app` | `app` covers bots, Vy included (FR-067). The adapter's rule: a `person` carries a directory object ID and is not marked as a bot; anything else is an `app`. A sender is marked as a bot by its role, or by an ID that begins `28:` as Teams gives a bot's, where a person's begins `29:`. A sender that carries no ID of its own is an `app` too, whatever else it carries: a request is traced by its requester's ID, and a refused sender is logged by it. A message that an automation posts with a person's account carries that person's ID. Confirmed or changed from the walking skeleton's record of a message posted by another app |
| `recipient_id` | Vy's own ID in this conversation | what a mention must name (FR-004) |
| `mentioned_ids` | the IDs named by the activity's mention entities | text is never searched for a mention |
| `own_mention_texts` | the text of each mention of Vy, as its entity gives it | removed before a command is matched (FR-006). A text that a mention of another account on the same message also has is left out: which run of the same characters is whose can't be told in the text. Vy is then mentioned and addressed, and no word is taken for the one after its mention (FR-007) |
| `quoted_ids` | the IDs of the activity's quoted-reply entities | a placeholder is removed only when its ID is here (FR-006) |
| `text` | the message's text | content: in memory only, never logged or stored |
| `created_at` | when Teams created the message | for an update: the message's ID read as milliseconds (R12). An ID that is not all digits, or is not a plausible time, gives no creation time, and the update is then an edit (FR-054) |
| `timestamp` | the activity's own timestamp, from Teams | for an update: when the update was made |
| `reply_host` | the host of the activity's reply address | checked against the allowed hosts before any reply (FR-019) |
| `arrival` | where it arrived: the path, and on the socket path the envelope's ID, the connection and the region | for the arrival log only; nothing after `admit` reads it (FR-002) |
| `received_at`, `received_tick` | when the pod received it: by the pod's clock, and as a reading of its monotonic clock | set by the path, for the times of FR-028: the delay from Teams' timestamp, and the times to the acknowledgement and to the reply. They say nothing of which path it was |

Validation, in the Teams adapter: an activity with no type or no conversation is refused before an `Inbound` exists.

### Admission

The result of `admit` (steps 2 to 4): `admitted`, `other_tenant`, `no_tenant` or `unlisted`. An activity that names no tenant is refused as one from another tenant is, and counted by itself (FR-014). Anything but `admitted` ends the activity, with a count and, for an addressed message from an unlisted conversation, the one line FR-016 allows.

### Outcome

The result of `handle` (steps 5 to 9, with step 6a), which is also the outcome of FR-028's trace:

| Outcome | Step | What the requester sees |
|---|---|---|
| `not_a_message` | 5 | nothing |
| `edit` | 5 | nothing |
| `unaddressed` | 6 | nothing |
| `not_a_user` | 6a | nothing (FR-073) |
| `no_id` | 7 | nothing |
| `duplicate` | 7 | nothing |
| `declined` | 8 | the decline notice |
| `too_long` | 9 | the line that says the message is too long (FR-068) |
| `no_command` | 9 | the line that lists the commands |
| `busy` | 9 | the line that says Vy is busy (FR-071) |
| `handled` | 9 | the handler's reply |
| `failed` | 9 | the fixed error |

Outcomes from step 7 on are logged with the activity's, the conversation's and the requester's IDs and the two times of FR-028. The outcomes before step 7 are counts only, except `not_a_user`, which also has the line FR-073 gives it.

### Request and Replier

What a handler is given (FR-008). See [contracts/commands.md](contracts/commands.md).

| Field of `Request` | Meaning |
|---|---|
| `activity_id` | for tracing |
| `requester_id` | who asked |
| `requester_object_id` | the requester's directory object ID, where the activity carried one: `Inbound.sender_object_id`. For a handler that must check who asked a second time; never logged in this feature |
| `conversation_id`, `conversation_kind` | where |
| `text` | the text after the command word, unparsed |

`Replier` sends plain text to the conversation the request came from. It holds the conversation's reference in memory until the handler's task ends.

### In-flight table

The tasks that are handling a request: each with its activity's ID and its start time. A stopping pod waits for them and logs by ID those it could not finish (FR-026). On the socket path their number is part of "quiet" (FR-048). Their number is bounded by `VY_MAX_IN_FLIGHT` (FR-071).

## Shared between pods

Every record expires, holds IDs and states only, and is written under `VY_STATE_PREFIX`. Keys, values and scripts are in [contracts/shared-state.md](contracts/shared-state.md).

### Deduplication claim

| | |
|---|---|
| Identity | an activity's ID in its conversation; for an update handled as a message, the message's ID in its conversation |
| Holds | nothing: its key is a digest of the two IDs (R10) |
| Life | `VY_DEDUP_TTL_SECONDS` |
| Rule | created in one atomic step; the pod that creates it handles the activity (FR-009) |

### Connection state (socket path)

| Record | Identity | Holds | Life |
|---|---|---|---|
| Holder entry | a pod's ID | the time of the pod's last heartbeat | `VY_SOCKET_RECORD_SECONDS` after the last heartbeat; removed when the pod leaves in order |
| Offer | a stopping pod's ID | its state (`open`, `claimed`, `named`, `taken`, `failed`), the claiming pod's ID, and once named the connection ID of each region | the stop's budget |
| Taker mark | a pod standing by | the stopping pod it claimed | the stop's budget |
| Untaken stop | a stopped pod's ID | nothing | `VY_SOCKET_UNTAKEN_SECONDS` |

A pod's ID is its host name and a random suffix made at start, so a container that restarts under the same name is a new pod.

A connection ID is the name Teams' service gave a connection. It identifies no person and no chat. That it is useful only to the bot that owns it is an assumption about Teams: the call that names one carries that bot's own token. If the assumption were wrong, a connection ID would still open nothing by itself.

### A pod's states on the socket path

```text
starting ──► standing by ──► connecting ──► holding ──► giving ──► waiting for quiet ──► closed
    │             │  ▲            │                        │
    │             │  └────────────┘ a takeover failed      └──► closed (no pod took over)
    └─────────────┴──► connecting (no live holder; a lost pod or an untaken stop claimed; the wait ended)
```

| State | Holds connections | Ready (FR-045) | Leaves the state when |
|---|---|---|---|
| starting | no | no | the checks at start have passed |
| standing by | no | yes, unless the switch is unread (FR-017) | it claims an offer, a lost pod or an untaken stop; or its wait ends |
| connecting | partly | no | every required region is ready, or the attempt fails |
| holding | yes | yes, while every required region is connected | it is told to stop |
| giving | yes | no | a pod has taken over; or no pod claimed in time; or the takeover failed |
| waiting for quiet | yes | no | no message for the quiet time and nothing in flight; or the limit |
| closed | no | no | the process exits |

A pod that is told to stop while standing by or connecting gives nothing: it removes its marks and exits.

## Settings

Read once at start and validated (FR-023). The full list is [contracts/settings.md](contracts/settings.md). Two things are derived and are not settings: the local mode (no bot credentials, R19), and whether the arrival log exists (any environment but `production`).

### The profile, and the investigator's users

The profile is `assistant` or `investigator` (FR-072), and is on every log line written once the settings are read and in both health answers (FR-074). The investigator's users are held in each pod's memory as a set of directory object IDs in lower case, read from `VY_AGENT_ALLOWED_USERS` at start (FR-073). The assistant has no such set. Nothing of either is shared between pods.

### The decline switch's state

Held in each pod's memory: `off`, `on`, `invalid` (read, and neither word), `unread` (never read since the pod started) or `stale` (read before, and not now). The source is the file of R11. `invalid` declines as `on` does; `unread` declines and is not ready; `stale` keeps the last state read.

## Records the walking skeleton produces

Outside the pods, by the scripts of R24, from logs and Graph's list. Neither holds content.

### Arrival line

One log line for each activity from a listed conversation, written as it arrives, outside production only: the activity's ID and type, the conversation's ID and, on the socket path, the envelope's ID, the connection and the region (FR-065).

### Delivery record

For each action on the written list: the types and counts of the activities that arrived; each message that Graph lists and that did not arrive, and each that arrived and that Graph does not list, with its kind; and for each `messageUpdate` its event type, the names of the fields it carries, whether it has mention entities, and the time between the message's creation and the update (FR-062).

For the three facts of FR-075, the same record holds: the names of the fields that give a post's author and whether the author's application ID is the bot's own, for the bot's reply, a quoted reply to it and a forward of it; the types, field names and number of the activities that arrived when the bot was added, and whether one came from someone other than the bot; and whether anything arrived from a member, who is named by a label from the list of actions and never by an ID.

### Loss record

For FR-070's run: the requests sent, in parts with their gaps; the requests set aside around a replaced pod; the lost requests, each as "no frame reached a pod" or "a frame arrived and the request was not answered" with what became of it; the requests answered more than once; the share answered within 3 s; what each remedy caught; every connection lost and every pod replaced.
