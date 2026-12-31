# Contract: logs and counts

Vy writes one JSON line for each event to standard output, and keeps counts in the process (R18). Neither holds message text, a name, an email address, a token or a secret (FR-028, constitution principle VI). People and conversations appear as opaque IDs only. Export, retention and alerts are spec 006's.

## Fields

A line may carry only these fields. A field outside the list fails the tests and is dropped at run time.

Every field has a form as well, and a value that has not its field's form is treated as a field outside the list: a listed field handed the wrong variable must not carry what a person typed. No form has room for white space, so none holds a sentence.

- An ID is printable characters with no white space, at most 256.
- A name from a fixed set, such as an outcome, a state, a role, a region, a profile or a command's name, is a lower-case word of letters, digits and underscores, at most 40.
- An activity's type is letters, digits, dots, hyphens, underscores and slashes, at most 60. A setting is its `VY_` name.
- A time, a duration, a count or a code is a number, and `forced`, `has_mentions` and `from_other` are true or false.

| Field | Meaning |
|---|---|
| `at`, `level`, `event` | when, how serious, and which event |
| `pod`, `profile` | the pod's ID, on every line; and which agent the pod runs as, `assistant` or `investigator`, on every line once the settings are read (FR-074) |
| `activity`, `conversation`, `requester` | opaque IDs, as Teams gives them. A person's directory object ID is never one of them (FR-073) |
| `type` | an activity's type, as Teams names it |
| `outcome` | an outcome of [data-model.md](../data-model.md) |
| `command` | a registered command's name; never a word that matched none |
| `ack_ms`, `reply_ms`, `delay_ms` | from arrival to acknowledgement; from arrival to the reply's send returning; from Teams' timestamp to arrival |
| `envelope`, `connection`, `region` | socket path: the envelope's ID, a short digest of the connection's ID, the region |
| `cause`, `error`, `code`, `silent_s` | how a connection or a call ended: a cause from a fixed list, an exception's type, a close or status code, the silence before it. Never an error's text |
| `role`, `stop`, `waited_s`, `forced`, `taker` | the socket path's states and stops |
| `setting`, `host` | a setting's name, or a host: one of the Microsoft hosts Vy calls, or one Vy refused to call. A host is its name alone, in lower case, of letters, digits, dots and hyphens and at most 253 characters |
| `state` | the switch's, the store's or the sign-in's state |
| `count`, `frames`, `longest_s`, `seconds` | numbers |
| `fields`, `has_mentions` | for a `messageUpdate` outside production: the names of the fields it carries, and whether it has mention entities (FR-062) |
| `from_other` | in an `added_seen` line, outside production: whether the activity's sender is other than the bot, which is what would say who added it (FR-075). True or false, never who |
| `logger`, `where` | in a line for a library's error or for an exception nothing handled: the library's logger name, and the module and line the exception was raised at. Never a message |
| `counts` | in a `counts` line: each count by its name and labels, with its number |
| `withheld` | at run time, the names of the fields this line lost because they were outside the list or their values had not their form, so that a line without its conversation is not a puzzle. Names only, never a value |

## Events

| Event | When | Environment |
|---|---|---|
| `starting`, `started`, `refused_to_start` | the process's start; the last names the setting or the host | all |
| `stopping`, `stopped` | SIGTERM, and the exit; `stopped` says whether the pod was still starting (FR-025) | all |
| `unfinished` | a request a stopping pod could not finish, by ID (FR-026) | all |
| `request` | one line for each activity that reached step 7: its IDs, outcome and times (FR-028) | all |
| `arrived` | each activity from a listed conversation as it arrives: IDs and type (FR-065) | never in `production` |
| `update_seen` | each `messageUpdate` from a listed conversation: event type, field names, times (FR-062) | never in `production` |
| `added_seen` | each `conversationUpdate` and `installationUpdate` from a listed conversation, which is what arrives when the bot is added to one: its type, the names of the fields it carries, and whether its sender is other than the bot (FR-075) | never in `production` |
| `unlisted` | an addressed message from an unlisted conversation: the conversation's ID and nothing else, at most once an hour for a conversation (FR-016) | never in `production` |
| `not_a_user` | the investigator's: a message addressed to it by a person who is not one of its users, with the activity's, the conversation's and the requester's IDs, at most once an hour for a requester (FR-073) | all |
| `switch`, `store`, `sign_in` | a change of state | all |
| `token` | a token fetched from the sign-in service, with its duration; never the token | all |
| `refused_call` | an outbound call to a host outside the list, with the host's name, at most once an hour for a host (FR-019) | all |
| `host_unreachable`, `certificate_failed` | a Microsoft host that can't be reached, or whose certificate did not verify, by its name (FR-020) | all |
| `connecting`, `socket_ready`, `socket_lost` | socket path: a connection's life (FR-057) | all |
| `frames` | socket path: each region's frames and longest silence, at an interval (FR-057) | all |
| `held`, `released`, `held_lost` | socket path: an activity held for a ready frame, by ID (FR-053) | all |
| `standby`, `handover`, `stop_ended` | socket path: standing by, each step of a handover, and how a stop ended (FR-058) | all |
| `counts` | the counts below, at an interval and at stop | all |
| `library_error` | an error a library logged: its logger's name, the exception's type and the place it was raised, and nothing of its message. What a library logs below an error is not written (R18) | all |
| `unhandled` | an exception nothing handled: its type and the place it was raised (R18) | all |

A message that is not addressed to Vy has no line in `production`, and outside it only its `arrived` line (FR-005).

## Counts

Each is a number since the pod started, by the labels shown. No label is an ID. A label whose values are listed here, or in [data-model.md](../data-model.md) for an admission and an outcome, takes those and no other; anything else is refused, which fails a test and is not counted at run time. Every other label has a form that an ID does not fit, since Teams' IDs carry a colon, a hyphen or an upper-case letter, or are all digits: an activity's type is letters; a command, a cause, a region, a kind and an operation are each a lower-case word of letters, digits and underscores; an error is an exception's type; a status is three digits or a lower-case word. A value without its label's form fails a test and is counted as `other` at run time, since an activity's type comes off the wire. Such a label takes at most 50 different values in a pod's life, and any further value is counted as `other`, so the table can't grow without end. In a `counts` line a count is written as its name and its labels, such as `dropped{reason=unaddressed,type=message}`.

| Count | Labels | Requirement |
|---|---|---|
| `activities` | type, admission | FR-011, FR-014 |
| `dropped` | reason (`unaddressed`, `unlisted`, `other_tenant`, `no_id`, `not_a_message`, `edit`, `not_a_user`), type | FR-005, FR-073 |
| `requests` | outcome, command | FR-028 |
| `fixed_lines_not_sent` | bound (`at_one_time`, `for_a_conversation`), kind | FR-071 |
| `duplicates` | | FR-009, FR-058 |
| `rejected` | reason (`no_token`, `bad_token`, `wrong_issuer`, `no_reply_address`, `address_mismatch`, `too_large`, `not_an_activity`) | FR-013, FR-068 |
| `refused_calls` | | FR-019 |
| `store_fallbacks` | operation | FR-010 |
| `updates` | kind (`as_message`, `edit`, `would_qualify_store_down`) | FR-054, FR-058 |
| `held` | result (`released`, `over_limit`, `past_deadline`, `lost`) | FR-053, FR-058 |
| `discarded_at_close` | | R13 |
| `connections_lost` | cause, region, in_stop (`yes`, `no`) | FR-057, FR-058 |
| `connections_refused` | region, kind (`first`, `renewal`, `takeover`), status | FR-056 |
| `renewals_refused_while_giving` | | FR-050 |
| `renewal_waits_expired` | | R15 |
| `stops` | result (`taken_over`, `no_taker`, `failed`, `forced`) | FR-058 |
| `one_pod_short_seconds` | | FR-058 |
| `standby_connected_alone` | reason (`lost_pod`, `untaken_stop`, `failed_takeover`, `wait_ended`, `store_unavailable`) | FR-058 |
| `handler_failures` | error type | FR-012 |

`dropped` with the reason `not_a_user` is the investigator's alone: a message addressed to it by a person who is not one of its users. The count carries no ID; the line `not_a_user` carries them, at most once an hour for a requester. It counts arrivals, so a message that arrives twice is counted twice. The line's `requester` is the ID Teams gives this bot for the person: the conversation's ID says where, and the person is found by reading that member of the conversation with the bot's credentials. The limit is each pod's own, from a table of a fixed size that drops its oldest entry when full, so a requester may be logged again sooner and is never left out. A message with no ID has the line without `activity`. Anything above zero means that the two lists a deployment keeps disagree, or that Teams let through what it should not (FR-073).

## The canary

A third marker, a made-up directory object ID, stands as the sender's in every case below, sent in upper case and searched for without regard to case, and is asserted to be in no captured line, count or shared record (FR-029, FR-073).

One test pushes a marker string through Vy as the text, the sender's name, the conversation's name, an attachment and an entity of a message that is answered, one whose handler fails, one that is not addressed to Vy, one from an unlisted conversation, one addressed to the investigator by a sender who is not one of its users, a `messageUpdate`, one that gets the decline notice, one over the text limit, one held for a ready frame and lost, and one unfinished when the pod stops, and as the value of an invoke, with the arrival log on, and asserts that the marker is in no captured line, count or error report (FR-029). An error report is anything written for an exception, standard error included. A second marker stands in for each secret of FR-022, including the store's password in an address that fails validation, a store that refuses the connection, and the socket's access token in a socket that fails to open, and is asserted to be in no captured line, reply, error report or health answer. The walking skeleton repeats it against the staging pods' logs (SC-011).
