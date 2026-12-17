# Divergences

Some deployments build Vy from a private mirror of this repository, for example because their
network allows packages only from an internal registry. This file says what such a mirror may
change, so that syncing with this repository stays simple.

This repository is the source: changes to Vy are made here first. Nothing that exists only in a
mirror is committed here, since it usually names internal hosts (constitution, principle I).

## What a mirror may add

| Path | Why | On sync |
|---|---|---|
| `Dockerfile.custom`, beside each `Dockerfile` it replaces | The same image, with its base images and packages pulled through the deployment's own registry. It must produce the same runtime: files, user, environment and entry point | Keep the mirror's. If the `Dockerfile` beside it changed, change this one too |
| `DIVERGENCES.md` | The mirror's own version of this file: its branches, its last synced commit and its sync steps | Keep the mirror's |

Prefer a new file with a `.custom` suffix to an edit of an existing one: a new file never
conflicts in a sync. If a mirror has to edit an existing file, its own `DIVERGENCES.md` lists the
file and the reason, and the change is offered here as a pull request.

## Keeping a mirror in step

- A mirror records the commit of this repository it was last synced to.
- After a sync, only the files listed in its `DIVERGENCES.md` may differ from that commit.
- A mirror's branches are never pushed here. Keep the two in separate clones: this repository uses
  Git's SHA-256 object format, and Git can't mix it with a SHA-1 repository in one clone.
