# syntax=docker/dockerfile:1
#
# The socket-mode test bots, from public sources. Build it from this folder:
#
#   docker build -t vy-socket-spike .
#   docker run --rm --init --env-file ../../.env vy-socket-spike
#
# That runs the stage-1 bot, on Microsoft's Teams SDK. The stage-2 bot, on the Agents SDK, has its
# own environment, since the two SDKs can't share one; run it with:
#
#   docker run --rm --init --env-file ../../.env --entrypoint /app/agents/.venv/bin/python \
#     vy-socket-spike agents_bot.py
#
# A deployment that must pull through its own package mirror keeps its own Dockerfile beside this
# one, in its own copy of the repository. Never commit that file here: it names internal hosts.

ARG PYTHON_IMAGE=python:3.13-slim-trixie
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.12.21

FROM ${UV_IMAGE} AS uv

# --- the locked dependencies -----------------------------------------------------------
FROM ${PYTHON_IMAGE} AS builder
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never uv sync --frozen --no-dev --no-cache

# --- the stage-2 bot's locked dependencies, in their own environment ------------------------
FROM ${PYTHON_IMAGE} AS agents-builder
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app/agents
COPY agents/pyproject.toml agents/uv.lock ./
RUN UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never uv sync --frozen --no-dev --no-cache

# --- runtime ---------------------------------------------------------------------------
FROM ${PYTHON_IMAGE}
RUN groupadd -g 10001 vy && useradd -u 10001 -g 10001 -M -d /app -s /usr/sbin/nologin vy \
    && install -d -o vy -g vy /app/results \
    && python -m pip uninstall -q -y pip --root-user-action=ignore  # not needed to run, and brings CVEs
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY --from=agents-builder /app/agents/.venv /app/agents/.venv
COPY bot.py preflight.py agents_bot.py agents_host.py handover.py ./
COPY socket_mode/ ./socket_mode/
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
# Numeric, because Kubernetes' runAsNonRoot refuses a named user.
USER 10001:10001
# No port and no health check: the bot only opens outbound connections.
ENTRYPOINT ["python", "bot.py"]
