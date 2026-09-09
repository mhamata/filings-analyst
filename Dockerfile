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
