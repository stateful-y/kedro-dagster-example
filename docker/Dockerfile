##############################
# 1️⃣ Base image (Debian slim)
##############################
# The image ships Python 3.13 in /usr/local, which the non-root user can
# read. Every locked package has a glibc (manylinux) wheel, so nothing is
# compiled during the build.
FROM python:3.13-slim-trixie AS base

# ------------------------------------------------------------------
# 1️⃣1️⃣ Copy the `uv` binary from the official image.
#     The binary lives at `/uv` inside the source image; we place it
#     in `/usr/local/bin` where it is on the PATH.
# ------------------------------------------------------------------
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# ------------------------------------------------------------------
# 1️⃣2️⃣ Environment variables that affect Python/uv behaviour.
#     uv uses the Python of the image and never downloads one: a
#     Python downloaded under /root would be unreadable by kedro_user.
# ------------------------------------------------------------------
ENV PYTHONFAULTHANDLER=1 \
    PYTHONHASHSEED=random \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=python3.13

# ------------------------------------------------------------------
# Temporary: until the next kedro-dagster release, pyproject.toml takes
# kedro-dagster from a pinned commit of its git repository, and uv needs
# git to fetch it. Remove this step when the release replaces the git
# reference. The build context still leaves out `.git`.
# ------------------------------------------------------------------
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*

# ------------------------------------------------------------------
# 1️⃣3️⃣ Create a non‑root user that will run the app
# ------------------------------------------------------------------
ARG KEDRO_UID=999
ARG KEDRO_GID=1000

RUN groupadd -g "${KEDRO_GID}" kedro_group && \
    useradd -m -d /home/kedro_user -s /bin/bash -g kedro_group -u "${KEDRO_UID}" kedro_user

# ------------------------------------------------------------------
# 1️⃣4️⃣ Create the application directory and give ownership to the user
# ------------------------------------------------------------------
RUN mkdir -p /usr/app && \
    chown -R kedro_user:kedro_group /usr/app

WORKDIR /usr/app


#################################
# 2️⃣ Builder stage (dependencies)
#################################
FROM base AS builder

# ------------------------------------------------------------------
# 2️⃣1️⃣ Install the project's Python dependencies using uv.
#       The `--mount` flags give us a persistent cache and bind the
#       lockfile and pyproject from the host.
# ------------------------------------------------------------------
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-install-workspace --no-dev


##########################
# 3️⃣ Final image (runtime)
##########################
FROM base AS final

# ------------------------------------------------------------------
# 3️⃣1️⃣ Make the virtual‑env visible to the runtime
# ------------------------------------------------------------------
ENV VIRTUAL_ENV=/usr/app/.venv \
    PATH="/usr/app/.venv/bin:${PATH}"

# ------------------------------------------------------------------
# 3️⃣2️⃣ Expose the branch name and the default Kedro env at runtime.
#       One image serves every environment: set another one with
#       `docker run -e KEDRO_ENV=<env>`.
# ------------------------------------------------------------------
ENV BRANCH="main"
ENV KEDRO_ENV="prod"
ENV KEDRO_LOGGING_MODULE_ALLOWLIST="kedro_dagster"

# ------------------------------------------------------------------
# 3️⃣3️⃣ Copy the source tree (see docker/Dockerfile.dockerignore) as
#       kedro_user, so that it can write data/, and the virtual‑env
#       that was built in the previous stage.
# ------------------------------------------------------------------
COPY --chown=kedro_user:kedro_group . /usr/app/
COPY --from=builder ${VIRTUAL_ENV} ${VIRTUAL_ENV}

# ------------------------------------------------------------------
# 3️⃣4️⃣ Install the *application* itself (no dev deps, no editable mode).
#       The image holds no .git, so hatch-vcs gives the project its
#       fallback version 0.0.0, which no code reads.
# ------------------------------------------------------------------
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

# ------------------------------------------------------------------
# 3️⃣5️⃣ Drop privileges – run everything as the non‑root user we created.
# ------------------------------------------------------------------
USER kedro_user
