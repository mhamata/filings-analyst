# Proposed image for the fa-gateway rollout (Phase 2, Option B). Production does
# not use it: the repository-root Dockerfile and fly.toml stay as they are, and
# nothing here has been built or deployed. Runbook:
# docs/rust/GATEWAY-DEPLOY-RUNBOOK.md.
#
# What this file adds to the production build, and nothing else:
#   1. APP_BASE chooses the Python base of the final image:
#        runtime (default)   production's own two stages below, built from this
#                            checkout exactly as the root Dockerfile builds them
#        an image reference  an image that is already released, for example
#                            registry.fly.io/filings-analyst:community-pass-20260911-465fa7b
#                            (release v68), so the Python app stays byte-identical
#                            to what serves today; the web and Python stages are
#                            then skipped under BuildKit
#   2. The root Dockerfile, verbatim between the BEGIN and END markers, except the
#      stage name `AS runtime` on its Python stage so step 4 can name it.
#      deploy/gateway/check_gateway_deploy.py fails if the two drift apart.
#   3. gateway-build compiles fa-gateway with a pinned toolchain.
#   4. final = APP_BASE plus one layer, /usr/local/bin/fa-gateway.
#
# Build from the repository root with this file's own ignore list, because the
# root .dockerignore does not exclude rust/target*:
#   fly deploy --dockerfile deploy/gateway/Dockerfile \
#     --ignorefile deploy/gateway/Dockerfile.dockerignore ...
# Docker BuildKit also finds deploy/gateway/Dockerfile.dockerignore by itself.
#
# Size and time: the final image grows by one layer holding the binary, 4.9 MB
# with debug info stripped (1.9 MB gzip), measured as an arm64 macOS release
# build on 2026-10-14; read the linux/amd64 size from the first real build. The
# Rust stage compiled in 20 s on this Mac and will take longer on a shared
# builder. Under BuildKit it runs in parallel with the web and Python stages,
# and its layer is reused until something under rust/ changes. The toolchain
# image (several hundred MB) never enters the final image.

ARG APP_BASE=runtime

# ---- BEGIN production Dockerfile (verbatim except `AS runtime`) -------------
# Two stages: Node builds the React workspace, Python serves it and the API.
# Both base images are pinned by digest so a rebuild months later produces the
# same layers; bump a tag and its digest together.

# ---- Stage 1: build the React workspace into web/dist ------------------------
FROM node:22-bookworm-slim@sha256:83f487e0a63425e5b4d146fb5e5be574bcbe1b7b843d3ebafdd95eaf7767a7e5 AS web

WORKDIR /web

# Dependencies first so a source-only change reuses the npm layer. `npm ci`
# installs devDependencies as well: the build needs typescript, vite and the
# vitest types that web/tsconfig.json references.
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund

# The rest of web/. Host node_modules, dist and the test suites stay out via
# .dockerignore, so the image builds from sources alone.
COPY web/ ./
RUN npm run build

# ---- Stage 2: the runtime image ----------------------------------------------
FROM python:3.12.10-slim-bookworm@sha256:fd95fa221297a88e1cf49c55ec1828edd7c5a428187e67b5d1805692d11588db AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    TIKTOKEN_CACHE_DIR=/opt/tiktoken-cache

WORKDIR /app

COPY requirements.lock requirements.lock
RUN python -m pip install --require-hashes --requirement requirements.lock

# The API imports the tokenizer before its health routes can start. Retain the
# hash-verified public vocabulary in the image so a cold boot needs no download.
RUN python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"

# Copy only runtime inputs. In particular, local .env files and corpus caches
# never enter the image even when the build context contains them. The
# Streamlit shell (app.py, ui/, .streamlit/) is gone: the API serves the React
# build from web/dist, which api.main resolves relative to /app.
COPY fa fa
COPY api api
COPY sql sql
COPY --from=web /web/dist web/dist

EXPOSE 8080

# Liveness answers on the event loop, so a saturated thread pool never fails it.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health/live', timeout=3)"]

# One uvicorn worker (its default): the checkpoint pool, the answer semaphore
# and the TTL caches are per process, so capacity scales by machines. The
# graceful timeout covers api.main's 90 s drain of in-flight answers and
# ingestions; the platform's kill timeout must exceed both. Access logs stay
# on: api.redaction strips keys and session ids from them.
CMD ["python", "-m", "uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8080", "--timeout-graceful-shutdown", "95"]
# ---- END production Dockerfile ----------------------------------------------

# ---- Stage 3: compile fa-gateway ---------------------------------------------
# The same Debian release as the Python base (bookworm, glibc 2.36), so the
# binary needs nothing beyond the C library the runtime image already has. The
# crate links no TLS or OpenSSL: it speaks plain HTTP to the app over Fly's
# private network. Pin the digest before the first build, as the root
# Dockerfile does for its bases:
#   docker buildx imagetools inspect rust:1.99.0-slim-bookworm
FROM rust:1.99.0-slim-bookworm@sha256:2c3a22f0a5533ea2dd5a16627bc841228151faa2d4de2644ac9987e4a2f1f2fa AS gateway-build

WORKDIR /build

# The whole workspace: a few small crates and the lockfile (the target
# directories stay out through Dockerfile.dockerignore). Cargo reads every
# member's manifest even when it builds one package, but compiles only
# fa-gateway and its dependencies (never the pyo3 binding). --locked refuses to
# build if Cargo.lock does not match the manifests, so the image gets exactly
# the reviewed dependency set.
COPY rust/ ./

# Strip debug info but keep symbol names, so a panic backtrace still names its
# functions. Build outside the copied tree, so a host target directory that
# slipped into the context (if a builder ignored Dockerfile.dockerignore) is
# never reused. Both settings apply to the image only; rust/Cargo.toml is
# unchanged.
ENV CARGO_PROFILE_RELEASE_STRIP=debuginfo \
    CARGO_TARGET_DIR=/cargo-target
RUN cargo build --release --locked -p fa-gateway --bin fa-gateway \
 && install -D -m 0755 /cargo-target/release/fa-gateway /out/fa-gateway

# ---- Final image: the Python app plus the gateway binary ---------------------
# Every layer of APP_BASE is reused as is, including its CMD, HEALTHCHECK,
# EXPOSE, ENV and WORKDIR; the binary is the only addition. fly.toml's
# [processes] decides what each machine runs: uvicorn for `app`, the watcher
# for `watcher`, /usr/local/bin/fa-gateway for `gateway`.
FROM ${APP_BASE} AS final
COPY --from=gateway-build /out/fa-gateway /usr/local/bin/fa-gateway
