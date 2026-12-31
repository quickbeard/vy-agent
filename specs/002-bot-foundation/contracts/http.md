# Contract: what Vy listens on

Two listeners, each its own application on its own port (R8). Neither exists on the other's port, so a deployment exposes one without the other (FR-038).

## The messaging endpoint

Only when `VY_DELIVERY` is `http` (FR-040). Address: `VY_HTTP_HOST`, `VY_HTTP_PORT`.

| | |
|---|---|
| Route | `POST /api/messages`, and no other route or method |
| Caller | Azure Bot Service; in the local mode, the Microsoft 365 Agents Playground on the same machine |
| Authentication | the Bot Service token in `Authorization`, checked by Vy itself before the body is read as an activity: signed by a key Bot Service publishes, with Bot Service's issuer and no other, for Vy's client ID, inside its validity period (FR-013, FR-037). The reply address the token names is compared with the activity's once the body is read. Skipped in the local mode only (FR-018) |
| Body | one activity, as JSON, at most `VY_MAX_ACTIVITY_BYTES` |

| Answer | When |
|---|---|
| `202` | the activity was acknowledged; what Vy does with it comes after (FR-003) |
| `401` | no token, or one that does not validate: a token from any issuer but Bot Service's, the tenant's own sign-in service included, or one that names no reply address. Nothing is logged but a count by reason |
| `403` | an authentic activity from another tenant or that names no tenant (FR-014), one whose reply address is not the host its token names (FR-013), or one whose reply address is not an allowed host (FR-019) |
| `400` | the body is not an activity, or has no type or conversation |
| `413` | the body is over the limit; refused before it is read in full (FR-068) |
| `415` | the body is not sent as `application/json`, whatever its parameters; refused before it is read |
| `421` | in the local mode only: the request was addressed to a name that is not this machine's own, which are `localhost` and the loopback addresses; refused before the body is read (FR-018) |
| `501` | an invoke, which this feature does not handle |

No answer carries content from the activity or a reason beyond its status. `415` and `421` are each counted as a rejection with the reason `not_an_activity`, with no line. They keep a page in a developer's browser from the local endpoint, which takes activities from anyone who reaches it: a page can post `text/plain` to another site without asking it first and can't post JSON, which is all Teams sends; and a page whose name is pointed at this machine is its own site and may post JSON, and the name it was reached by is then still the page's. So the local mode is not reached through a tunnel either, whose name is not this machine's (Principle I). A request whose head the server can't read as HTTP, such as one with a malformed length, never reaches Vy's route: the server answers it `400` itself, with its own fixed phrase and nothing of the request, and it is not counted. A caller that hangs up before its body is whole is counted as a rejection, with no line. So is a request whose head is good and whose body's framing then breaks, as a malformed chunk does: the server answers that one itself in the same way, and Vy's route, which had begun to read the body, counts it.

## The health listener

In both modes. Address: `VY_HEALTH_HOST`, `VY_HEALTH_PORT`. It accepts no activity (FR-038). It has no authentication: it is for the cluster's probes and its operators, and a deployment does not expose it outside the cluster.

| Route | Answer |
|---|---|
| `GET /livez` | `200` while the process's event loop answers. No dependency is asked |
| `GET /readyz` | `200` when the pod can take messages now, `503` when it can't (R16) |

Both answer a small JSON body of states. Example of `/readyz` on the socket path:

```json
{
  "ready": true,
  "profile": "investigator",
  "delivery": "socket",
  "role": "holding",
  "regions": {"amer": "connected", "emea": "connected", "apac": "connected"},
  "switch": "off",
  "store": "ok",
  "sign_in": "ok"
}
```

| Field | Values |
|---|---|
| `ready` | `true` or `false`; the same as the status code |
| `profile` | `assistant` or `investigator` (FR-074) |
| `delivery` | `http` or `socket` |
| `role` | socket path: `starting`, `standing_by`, `connecting`, `holding`, `giving`, `quiet`, `closed`. HTTPS path: `starting`, `serving`, `stopping` |
| `regions` | socket path: each region as `connected`, `connecting`, `refused` or `unreachable`; a region that is not required is marked so |
| `switch` | `off`, `on`, `invalid`, `unread`, `stale`, or `none` in development with no file |
| `store` | `ok`, `unavailable`, or `local` for the store inside the process |
| `sign_in` | `ok` or `failing` |
| `unreachable` | the Microsoft hosts Vy calls and can't reach now, by name; absent when there are none |

Only `ready` decides the status code. A store that is unavailable, a sign-in that is failing after the first token, and a region that is not required are reported and do not fail readiness (FR-027). The body holds no content, no ID of a person or a conversation, no host name of a deployment and no secret.

## The `probe` subcommand

`vy-agent probe live` and `vy-agent probe ready` ask the health listener of the same container on loopback and exit `0` or `1`. They are for CI's image job, and for a deployment that keeps the listener on loopback and probes with a command instead of an HTTP request (R21). A deployment that probes over HTTP sets `VY_HEALTH_HOST` to the pod's address.

## What Vy never listens on

- No port for one pod to instruct another (FR-052).
- In socket mode, no messaging endpoint (FR-040). With `VY_HEALTH_HOST` left at loopback, a pod in socket mode opens no port to the network at all.
