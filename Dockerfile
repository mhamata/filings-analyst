# Three stages: Node builds the React workspace, a Rust stage builds the
# fa_ingest_native wheel, and Python serves the API and the web build. Every
# base image is pinned by digest so a rebuild months later produces the same
# layers; bump a tag and its digest together.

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

# ---- Stage 2: build the fa_ingest_native wheel (Rust ingest stages) ---------
# FA_INGEST and FA_DIFF select Python, Rust or a shadow comparison at run time
# (fa/ingest_backend.py, api/services/changes.py); both default to Python. The
# module must be in the image for the Rust and shadow modes to run Rust at all:
# without it they log one warning and quietly run Python.
#
# The toolchain is the digest-pinned rust:1.99.0 image deploy/gateway/Dockerfile
# uses. The wheel is built on the runtime's own Python base, so it matches its
# Python 3.12.10 (abi3, cp312) and its glibc (bookworm, 2.36). gcc links the
# extension; nothing from this stage but the wheel reaches the runtime.
FROM rust:1.99.0-slim-bookworm@sha256:2c3a22f0a5533ea2dd5a16627bc841228151faa2d4de2644ac9987e4a2f1f2fa AS rust-toolchain

FROM python:3.12.10-slim-bookworm@sha256:fd95fa221297a88e1cf49c55ec1828edd7c5a428187e67b5d1805692d11588db AS ingest-native

ENV RUSTUP_HOME=/usr/local/rustup \
    CARGO_HOME=/usr/local/cargo \
    PATH=/usr/local/cargo/bin:$PATH \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1
COPY --from=rust-toolchain /usr/local/rustup /usr/local/rustup
COPY --from=rust-toolchain /usr/local/cargo /usr/local/cargo
RUN apt-get update \
 && apt-get install --yes --no-install-recommends gcc libc6-dev \
 && rm -rf /var/lib/apt/lists/*

# maturin 1.15.0, hash-checked as in CI: the PyPI sha256 of its x86_64 wheel
# (CI's MATURIN_SHA256, the production builder) and of its aarch64 wheel (local
# builds on Apple silicon).
RUN printf '%s\n' 'maturin==1.15.0 --hash=sha256:653020a63525bb224e5ab0adf02e17a2e08bc86dbea7fc1399c9a56d7529b99e --hash=sha256:0ebf9767892725083138e671c34482c660317a2f3d6a29fc0e0f34e9d8c99136' > /tmp/maturin.txt \
 && python -m pip install --require-hashes --requirement /tmp/maturin.txt

# Only what the binding compiles from: fa-ingest-py (its own workspace and
# lockfile), fa-ingest, and rust/Cargo.toml, whose [workspace.package] keys
# fa-ingest inherits. fa-core-py stays out: FA_CORE runs Python in production.
WORKDIR /src
COPY rust/Cargo.toml rust/Cargo.toml
COPY rust/fa-ingest rust/fa-ingest
COPY rust/fa-ingest-py rust/fa-ingest-py

# --locked refuses to build if fa-ingest-py's Cargo.lock does not match the
# manifests. Debug info is stripped and symbol names kept, as for fa-gateway;
# the target directory lives outside the copied tree.
ENV CARGO_PROFILE_RELEASE_STRIP=debuginfo \
    CARGO_TARGET_DIR=/cargo-target
RUN maturin build --release --locked --interpreter python3.12 \
      --manifest-path rust/fa-ingest-py/Cargo.toml --out /wheels

# ---- Stage 3: the runtime image ----------------------------------------------
FROM python:3.12.10-slim-bookworm@sha256:fd95fa221297a88e1cf49c55ec1828edd7c5a428187e67b5d1805692d11588db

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

# The Rust ingest stages, from the wheel stage 2 built. --no-index and
# --no-deps: the wheel is the only thing installed, and it needs nothing else.
COPY --from=ingest-native /wheels /tmp/wheels
RUN python -m pip install --no-index --no-deps --find-links /tmp/wheels fa-ingest-native \
 && rm -rf /tmp/wheels

# Copy only runtime inputs. In particular, local .env files and corpus caches
# never enter the image even when the build context contains them. The
# Streamlit shell (app.py, ui/, .streamlit/) is gone: the API serves the React
# build from web/dist, which api.main resolves relative to /app.
COPY fa fa
COPY api api
COPY sql sql
COPY --from=web /web/dist web/dist

# Fail the build, rather than the production shadow cycle, if the ingest
# dispatch cannot load the native module.
RUN python -c "from fa import ingest_backend as b; assert b._native() is not None, 'fa_ingest_native is not importable'"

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
