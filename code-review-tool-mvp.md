# Code Review Tool — MVP Specification

> **Status:** Planning  
> **Target:** Single developer, 32GB shared server, no GPU  
> **Model:** qwen2.5-coder:7b-instruct-q4_K_M via Ollama

---

## What We Are Building

A self-hosted code review API that accepts a code diff, runs it through a local LLM, and returns structured findings organised by severity. Three clients consume it: a CLI for terminal use, a web UI for browsing history and chat follow-ups, and a Bitbucket integration that posts inline comments directly on pull requests.

Everything communicates over plain HTTP. No WebSockets. No streaming. No external AI APIs.

---

## Tech Stack

| Layer | Technology | Reason |
|---|---|---|
| API | FastAPI (Python) | Async, lightweight, auto docs |
| Workers | Celery + Redis | Async jobs, never block the API |
| Cache | Redis | Skip LLM on duplicate diffs |
| Database | PostgreSQL | Jobs, results, sessions, rules |
| Inference | Ollama — qwen2.5-coder:7b q4_K_M | Fits 32GB, purpose-built for code |
| Proxy | Nginx | Reverse proxy, nothing special |
| CLI | Python + Click | Thin wrapper over the HTTP API |
| Web UI | Next.js | History browser, chat follow-ups |

---

## System Architecture

```
CLIENTS
  Web UI (Next.js)
  CLI (Python/Click)
  Bitbucket (PR webhook)
  Git hooks (pre-push)
        │
        │  Plain HTTPS
        ▼
API GATEWAY
  FastAPI — auth, rate limiting, routing
        │
        ├──────────────────────────┐
        ▼                          ▼
  Redis job queue            Redis cache
  Celery workers (3 max)     SHA256 diff hash → stored review
        │                          │
        │                    cache hit → return instantly
        ▼
  Diff chunker
  Split by file · max 3,000 tokens per chunk
        │
        ▼
  Ollama — localhost:11434
  qwen2.5-coder:7b-instruct-q4_K_M
  6 threads · num_ctx 4096 · temperature 0.1
        │
        ▼
  Response parser
  Pydantic validation · JSON → structured results
        │
        ├──────────────────────┐
        ▼                      ▼
  PostgreSQL              Redis session store
  Jobs, results,          Conversation history
  sessions, rules         24hr TTL
```

---

## The Four Endpoints

```
POST  /review                   Submit a diff, receive job_id
GET   /review/{job_id}          Poll for status or collect results
POST  /review/{job_id}/chat     Ask a follow-up question
POST  /webhook/bitbucket        Receive PR events from Bitbucket
```

---

## Database Schema

```sql
-- Users and API consumers
CREATE TABLE users (
  id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  username   VARCHAR(100) UNIQUE NOT NULL,
  api_key    VARCHAR(255) UNIQUE NOT NULL,
  created_at TIMESTAMP DEFAULT NOW()
);

-- Repositories being reviewed
CREATE TABLE repositories (
  id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id    UUID REFERENCES users(id),
  name       VARCHAR(255) NOT NULL,
  url        VARCHAR(500),
  language   VARCHAR(50),
  created_at TIMESTAMP DEFAULT NOW()
);

-- Each review job submitted
CREATE TABLE review_jobs (
  id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  repo_id      UUID REFERENCES repositories(id),
  user_id      UUID REFERENCES users(id),
  status       VARCHAR(20) DEFAULT 'pending',
  diff_hash    VARCHAR(64),
  file_path    VARCHAR(500),
  language     VARCHAR(50),
  submitted_at TIMESTAMP DEFAULT NOW(),
  completed_at TIMESTAMP,
  tokens_used  INTEGER,
  duration_ms  INTEGER
);

-- Structured review findings
CREATE TABLE review_results (
  id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id     UUID REFERENCES review_jobs(id),
  line_start INTEGER,
  line_end   INTEGER,
  severity   VARCHAR(20),   -- critical | warning | suggestion | info
  category   VARCHAR(50),   -- security | performance | style | logic | naming
  comment    TEXT NOT NULL,
  suggestion TEXT,
  created_at TIMESTAMP DEFAULT NOW()
);

-- Conversation history per review session
CREATE TABLE review_sessions (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id      UUID REFERENCES review_jobs(id),
  messages    JSONB NOT NULL DEFAULT '[]',
  created_at  TIMESTAMP DEFAULT NOW(),
  last_active TIMESTAMP DEFAULT NOW()
);

-- Indexes
CREATE INDEX idx_jobs_status    ON review_jobs(status);
CREATE INDEX idx_jobs_diff_hash ON review_jobs(diff_hash);
CREATE INDEX idx_results_job    ON review_results(job_id);
CREATE INDEX idx_jobs_user      ON review_jobs(user_id);
```

---

## Ollama Configuration

```
FROM qwen2.5-coder:7b-instruct-q4_K_M

PARAMETER num_ctx    4096
PARAMETER num_thread 6
PARAMETER temperature 0.1
PARAMETER num_batch  512
```

- `num_thread 6` — leaves 2 cores free for other services
- `num_ctx 4096` — enough for most PR diffs, keeps inference fast
- `temperature 0.1` — deterministic, structured output

**RAM usage:** ~4GB for the model, leaving ~28GB for other services.

---

## LLM System Prompt

```
You are a senior code reviewer. Analyse the following code diff and return
ONLY a JSON array. No explanation outside the JSON.

Each item must have:
- line_start: integer
- line_end: integer
- severity: "critical" | "warning" | "suggestion" | "info"
- category: "security" | "performance" | "logic" | "style" | "naming"
- comment: string (what is wrong)
- suggestion: string (how to fix it)

Flag: security vulnerabilities, logic errors, performance issues,
unhandled exceptions, and unclear naming. Ignore formatting preferences.
```

---

## The Three Client Surfaces

### CLI

```bash
# Install
pip install coderev

# Submit and wait
git diff HEAD~1 | coderev review --wait

# Chat follow-up
coderev chat <job_id> "explain the issue on line 34"

# Output example
[CRITICAL] Line 34 — SQL injection risk
           Suggestion: use parameterised queries

[WARNING]  Line 47 — timing attack on password compare
           Suggestion: use hmac.compare_digest
```

### Web UI

Three views:

- **Review** — paste a diff, submit, poll for results, display findings by severity with line numbers
- **History** — searchable table of past reviews, filterable by repo, severity, and date
- **Chat** — follow-up input below any completed review, full diff stays in context

### Bitbucket PR Comments

Flow:
1. PR opened → Bitbucket fires webhook to `POST /webhook/bitbucket`
2. Endpoint returns `202 Accepted` immediately
3. Celery worker fetches diff via Bitbucket API, queues review job
4. On completion, posts inline comments via Bitbucket REST API

Severity mapping for comments:
- 🔴 Critical
- 🟡 Warning
- 💡 Suggestion

---

## Request Lifecycle

```
1. Client sends POST /review with diff
2. FastAPI validates API key
3. SHA256 hash the diff → check Redis cache
   → Cache HIT:  return stored result instantly
   → Cache MISS: continue
4. Push job to Redis queue, return job_id immediately (202)
5. Celery worker picks up job
6. Worker chunks diff by file (max 3,000 tokens per chunk)
7. Worker calls Ollama with system prompt + chunk
8. Ollama returns structured JSON response
9. Parser validates with Pydantic → writes to PostgreSQL
10. Job status updated to complete
11. Client polls GET /review/{job_id} and receives results
```

---

## Bottlenecks to Watch

| Risk | Issue | Fix |
|---|---|---|
| High | Ollama is single-threaded per request | Always go through the queue, never call directly from the API |
| High | Large diffs exceed context window | Chunk by file before sending, max 3,000 tokens per chunk |
| Medium | Redis consumes all available RAM | Cap at 2GB with `maxmemory 2gb` and `allkeys-lru` policy |
| Medium | Too many Celery workers | Cap at 3 workers max — more than that queues at Ollama anyway |
| Medium | Unstructured LLM output crashes parser | Validate with Pydantic, always have a plain-text fallback |
| Low | Ollama cold start on first request | Keep warm with a 60-second health-check ping |
| Low | Bitbucket webhook timeout (10s) | Return 202 immediately, all work done asynchronously |

---

## Redis Configuration

```conf
maxmemory 2gb
maxmemory-policy allkeys-lru
```

Apply CPU quota to prevent Ollama from starving other services:

```ini
# /etc/systemd/system/ollama.service.d/override.conf
[Service]
CPUQuota=75%
```

---

## Build Order

### Week 1 — Core loop
- Ollama running with health check endpoint
- `POST /review` → Celery job → Ollama → Pydantic parse → PostgreSQL
- `GET /review/{job_id}` returning status and results
- CLI with `--wait` flag that polls until complete
- Validate review quality on real diffs before building any UI

### Week 2 — Production-ready
- Redis diff hash cache (SHA256, check before queuing)
- API key authentication on all endpoints
- Celery worker count capped at 3
- Redis memory capped at 2GB
- Nginx reverse proxy, systemd services for Ollama, API, and workers
- Error handling for bad LLM output, timeouts, and queue failures

### Week 3 — Web UI
- Next.js app: submit diff, poll for results, display findings
- History page: past reviews, filterable by repo and severity
- Chat input below completed reviews using `POST /review/{job_id}/chat`

### Week 4 — Bitbucket integration
- Webhook endpoint returning 202 immediately, job queued async
- Post inline comments via Bitbucket REST API on completion
- Severity mapped to comment prefix icons

### Post-launch
- Diff hash caching (cuts LLM calls by 30–40% on active repos)
- Per-repo configurable rules injected into the system prompt
- VS Code extension (optional, same API)

---

## Known Limitations

### 1. Ollama processes one request at a time — High Risk

Ollama on CPU-only mode is single-threaded. It can only work on one review at a time. While it is processing a request, every other request waits in line.

If your API called Ollama directly, three simultaneous submissions would stack like this — developer 3 waits for developer 1 and 2 to fully complete before their review even starts:

```
Developer 1 → API → Ollama  ← working (20 seconds)
Developer 2 → API → Ollama  ← blocked, waiting
Developer 3 → API → Ollama  ← blocked, waiting for both
```

This is why every review must go through the Celery queue. The API returns a `job_id` instantly and the queue feeds Ollama one job at a time in an orderly fashion. Developers never wait on an open HTTP connection — they poll for results at their own pace.

```
Developer 1 → API → Queue  ← job_id returned instantly
Developer 2 → API → Queue  ← job_id returned instantly
Developer 3 → API → Queue  ← job_id returned instantly

Queue → Ollama  ← one job at a time, no blocking
```

**The rule:** the API touches the queue only. Ollama is only ever called by a Celery worker. Never call Ollama directly from an API endpoint.

---

### 2. Large diffs are silently truncated — High Risk

The Ollama config sets `num_ctx 4096`, meaning the model holds 4,096 tokens in context at once. That budget is shared across the system prompt, the diff, and the response:

```
System prompt      ~200 tokens
Response output    ~500 tokens
Available for diff ~3,300 tokens  ←  roughly 200–250 lines of code
```

A typical PR touching three files can easily run to 600 lines or 8,000+ tokens — well over the limit. Ollama does not throw an error when this happens. It silently drops everything past the token limit and reviews only what fits:

```
File 1 — auth_handler.py    (150 lines)  ← reviewed fully
File 2 — user_service.py    (200 lines)  ← reviewed partially
File 3 — password_utils.py  (250 lines)  ← never seen by the model
```

The model returns confident findings on partial code. A critical bug in the truncated file goes completely unflagged with no warning of any kind.

**The fix is chunking.** Before sending to Ollama, the diff is split by file. Each file is sent as a separate job. Results are merged before returning to the developer:

```
Large diff (600 lines, 3 files)
        │
        ▼
Chunker splits by file
        │
        ├── Job A → auth_handler.py    → Ollama → findings
        ├── Job B → user_service.py    → Ollama → findings
        └── Job C → password_utils.py  → Ollama → findings
        │
        ▼
Results merged → complete review returned
```

The 3,000 token limit per chunk is intentional headroom below the 3,300 available — it accounts for unusually dense code, long comments, or files with wide lines. Staying under 3,000 means the ceiling is never accidentally hit.

Limitations 1 and 2 are connected. Chunking a large diff creates multiple jobs. Multiple jobs pile into the queue. The queue feeds them to Ollama one at a time. Without the queue, chunking would make the single-thread problem worse — three sequential blocking calls instead of one. With the queue, chunking is free.

---

### 3. Redis can consume all available RAM — Medium Risk

Redis has no memory limit by default. Left unconfigured on a shared 32GB server that is already running other services, it will grow unboundedly — caching every diff review result indefinitely until it consumes all free memory and starts causing failures across every service on the machine.

This is especially dangerous because Redis is being used for two things at once here: the job queue and the diff cache. The cache in particular will keep growing as more PRs are reviewed.

**The fix** is a hard memory cap in `redis.conf`:

```conf
maxmemory 2gb
maxmemory-policy allkeys-lru
```

`allkeys-lru` means when Redis hits the 2GB ceiling it automatically evicts the least recently used entries rather than throwing errors. The job queue entries are tiny and short-lived so they are safe. The cache entries are larger but also the least harmful to lose — a cache miss just means one extra Ollama call.

---

### 4. Too many Celery workers makes things slower — Medium Risk

It is tempting to run more Celery workers thinking more workers means faster reviews. On this server it has the opposite effect.

All workers share the same 8 CPU cores and all of them call the same single-threaded Ollama instance. If you run 6 workers, 6 jobs can be picked up from the queue simultaneously — but Ollama can still only process one at a time. The other 5 workers sit idle holding jobs, burning memory, and competing for CPU cycles during the parse and database write phases. The result is higher resource usage with no throughput gain.

```
6 workers running:
Worker 1 → calling Ollama        ← actually working
Worker 2 → waiting for Ollama    ← idle, wasting memory
Worker 3 → waiting for Ollama    ← idle, wasting memory
Worker 4 → waiting for Ollama    ← idle, wasting memory
Worker 5 → waiting for Ollama    ← idle, wasting memory
Worker 6 → waiting for Ollama    ← idle, wasting memory
```

**The fix** is capping workers at 3. One is actively running inference, the other two handle the surrounding I/O work — reading from the queue, writing results to PostgreSQL, updating job status. That keeps all cores productive without starving your other services.

---

### 5. Unstructured LLM output crashes the parser — Medium Risk

The system prompt instructs the model to return a JSON array. Most of the time it does. But LLMs are probabilistic — on unusual code, very short diffs, or edge cases the model occasionally returns free-form text, a half-formed JSON object, or JSON wrapped in markdown code fences like ` ```json `.

If your parser expects clean JSON and receives anything else, it throws an exception and the Celery worker crashes. The job never completes, the developer gets no result, and the failure is silent unless you have logging in place.

```python
# This crashes if the model returns free text
results = json.loads(ollama_response)

# This handles it safely
try:
    # Strip markdown fences if present
    cleaned = response.strip().removeprefix("```json").removesuffix("```").strip()
    results = json.loads(cleaned)
except json.JSONDecodeError:
    # Fallback: return the raw text as a single info-level finding
    results = [{"severity": "info", "comment": cleaned, "line_start": 0}]
```

**The fix** is a two-layer approach: validate all output with Pydantic so malformed fields are caught before they reach the database, and always have a plain-text fallback parser so a bad response produces a degraded result rather than a crash.

---

### 6. Ollama unloads the model between requests — Low Risk

When Ollama receives no requests for a period of time it unloads the model from RAM to free memory. The next request triggers a cold start — the model is reloaded from disk before inference can begin. On this hardware that takes 3–5 seconds and is noticeable when a developer submits a review after a quiet period.

This is low risk because it only affects the first request after idle time, not ongoing throughput. But it creates an inconsistent experience — most reviews feel fast, then occasionally one takes noticeably longer for no apparent reason.

**The fix** is a lightweight keep-warm ping sent every 60 seconds:

```python
# Runs as a low-priority background task
import httpx, asyncio

async def keep_ollama_warm():
    while True:
        await asyncio.sleep(60)
        await httpx.post("http://localhost:11434/api/generate",
                         json={"model": "fast-reviewer", "prompt": "ping", "stream": False})
```

The ping is a trivial request — it just prevents the model from being evicted. RAM cost is zero since the model is already loaded. The 60-second interval is frequent enough to prevent unloading without adding meaningful CPU load.

---

### 7. Bitbucket webhooks time out after 10 seconds — Low Risk

When a PR is opened, Bitbucket fires a webhook to your endpoint and waits for a response. If your endpoint does not respond within 10 seconds, Bitbucket marks the delivery as failed and retries. If the retry also appears to fail, you end up with duplicate review jobs being queued for the same PR — meaning the developer gets duplicate comment threads on their PR.

A code review takes 15–60 seconds. There is no way to complete it within the 10-second window.

**The fix** is to return `202 Accepted` immediately upon receiving the webhook, before doing any work:

```python
@app.post("/webhook/bitbucket")
async def bitbucket_webhook(payload: dict, background: BackgroundTasks):
    background.add_task(process_pr_review, payload)
    return Response(status_code=202)  # Return instantly, work happens in background
```

Bitbucket sees a 202 and considers the delivery successful. The actual review runs asynchronously via Celery. The developer gets their PR comments within a minute, and Bitbucket never retries.

---

## Definition of Done

- `git diff | coderev review --wait` returns findings in under 30 seconds
- A PR opened in Bitbucket gets inline comments within 60 seconds
- The web UI shows history and accepts follow-up questions
- The entire system runs within 12GB RAM, leaving 20GB free for other services
- A single developer can debug any failure from logs alone

---

*Stack: FastAPI · SQLite · Ollama (in-process async job queue, no Celery/Redis)*
*Model: macbook-3.5:35b (Qwen3.5 35B, MLX) · Apple Silicon · thinking disabled per-request*

---

## Running Locally

### Start the server

```bash
python start_server.py
# or
uvicorn api.main:app --host 127.0.0.1 --port 8000 --reload
```

There is no separate worker process — review jobs run on an in-process
asyncio queue started in the FastAPI app's lifespan, strictly serialized
since the local Ollama instance can only usefully handle one request at a
time.

### Test with curl

```bash
# Health check  
curl http://127.0.0.1:8000/health

# Submit a review — returns job_id immediately (202 Accepted)
curl -X POST http://127.0.0.1:8000/review \
  -H "Content-Type: application/json" \
  -d '{
    "diff": "diff --git a/foo.py b/foo.py\n--- a/foo.py\n+++ b/foo.py\n@@ -1,3 +1,4 @@\n+import os\n password = \"hardcoded123\"\n",
    "file_path": "foo.py"
  }'

# Poll for results — replace <job_id> with the UUID from above
curl http://127.0.0.1:8000/review/<job_id>

```

The `/review` endpoint is async. It returns `202` with a `job_id` and the
in-process queue processes the diff in the background. Poll
`/review/<job_id>` until `status` is `"complete"` to get the findings. If an
identical diff was already reviewed, the response comes back immediately
with `cached: true`.