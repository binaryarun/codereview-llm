# Code Review Tool — Weekend Build Plan

> **Scope:** Full MVP across 4 weekends  
> **Time per weekend:** ~16 hours (8 hours Saturday + 8 hours Sunday)  
> **Goal:** Working API · CLI · Web UI · Bitbucket integration

---

## Overview

| Weekend | Focus | Done When |
|---|---|---|
| Weekend 1 | Core loop — API + CLI | `git diff \| coderev review --wait` works |
| Weekend 2 | Production hardening | Handles load, survives crashes, caches diffs |
| Weekend 3 | Web UI | Browser submit, results, history, chat |
| Weekend 4 | Bitbucket integration | PRs get inline comments automatically |

---

## Weekend 1 — Core Loop

**Goal:** A diff goes in, a structured review comes out. Nothing else this weekend. No UI, no auth, no cache. Just prove the pipeline works end to end on real code.

---

### Saturday — Infrastructure and API

**Morning — Ollama and project setup (4 hours)**

Ollama setup — 30 min
- [*] Install Ollama
  ```bash
  curl -fsSL https://ollama.com/install.sh | sh
  ```
- [*] Pull the model
  ```bash
  ollama pull qwen2.5-coder:7b-instruct-q4_K_M
  ```
- [*] Create the Modelfile
  ```
  FROM qwen2.5-coder:7b-instruct-q4_K_M
  PARAMETER num_ctx    4096
  PARAMETER num_thread 6
  PARAMETER temperature 0.1
  PARAMETER num_batch  512
  ```
- [*] Build the custom model
  ```bash
  ollama create fast-reviewer -f Modelfile
  ```
- [*] Verify it responds
  ```bash
  ollama run fast-reviewer "review this: def add(a,b): return a+b"
  ```
- [ ] Set CPU performance mode
  ```bash
  sudo cpupower frequency-set -g performance
  ```
- [ ] Apply CPU quota so Ollama cannot starve other services
  ```bash
  locate ollama.service
  sudo vim /etc/systemd/system/ollama.service
  # Add: [Service] CPUQuota=75%
  sudo systemctl daemon-reload
  sudo systemctl restart ollama
  sudo systemctl show ollama | grep CPUQuota
  ```

Project scaffold — 30 min
- [*] Create project structure
  ```
  coderev/
  ├── api/
  │   ├── main.py
  │   ├── routes/
  │   ├── models/
  │   └── workers/
  ├── cli/
  ├── tests/
  ├── Modelfile
  └── requirements.txt
  ```
- [*] Install dependencies
  ```
  fastapi uvicorn celery redis psycopg2-binary
  pydantic sqlalchemy httpx click python-dotenv
  ```

Database and Redis — 50 min
~~[Database and Alembic Setup](database-redis-alembic-setup.md)~~

> **Rebuild note:** Celery/Redis/PostgreSQL/Alembic were dropped after the
> first working build — a single-request-at-a-time local Ollama instance
> doesn't benefit from a distributed queue, and the extra processes made
> failures (dead imports, worker concurrency contention) hard to diagnose.
> Replaced with a single in-process `asyncio.Queue` (`workers/queue.py`,
> strictly serialized — one job at a time, matching Ollama's real
> concurrency) and SQLite (`api/database.py`, `Base.metadata.create_all()`
> at startup, no migrations). See `code-review-tool-mvp.md`'s "Running
> Locally" section for the current setup.

- [*] Remove Celery/Redis/PostgreSQL/Alembic, replace with in-process `asyncio.Queue` + SQLite for faster, simpler local review responses

FastAPI endpoints — 1 hour
- [*] Create `GET /health` — returns 200
- [*] Create `POST /review` — accepts diff string, inserts job row, returns `job_id` and `pending` status immediately
- [*] Create `GET /review/{job_id}` — queries the DB, returns status and results
- [*] Test both endpoints with curl

**Afternoon — Worker pipeline (4 hours)**

In-process review queue (was: Celery worker skeleton) — 30 min
- [*] Set up an in-process `asyncio.Queue` + single consumer task, started in FastAPI's lifespan
- [*] Create the review pipeline function — receives `job_id`, updates status to `processing`
- [*] Test: submit a job, confirm the queue picks it up and status updates in the DB

Diff chunker — 45 min
- [*] Write the chunker function
- [*] Test chunker on a multi-file diff

Ollama integration — 45 min
- [*] Write the system prompt
- [*] Wire Ollama call into the worker
  
Response parser — 1 hour
- [*] Write the parser with Pydantic validation and safe fallback
- [*] Write results to `review_results`, update job to `complete`

Smoke test — 30 min
- [*] Submit a real diff through the full pipeline
- [*] Confirm job moves `pending → processing → complete`
- [*] Confirm `GET /review/{job_id}` returns structured results

---

### Sunday — CLI and Quality Testing

**Morning — CLI (4 hours)**

CLI build — 1.5 hours
- [*] Create CLI entry point with Click
  ```bash
  coderev review --wait          # submits diff from stdin, polls until done
  coderev review --file auth.py  # submits a specific file
  coderev status <job_id>        # check job status manually
  ```
- [*] Implement `--wait` polling loop — polls every 3 seconds, times out after 5 minutes
- [*] Format CLI output by severity
  ```
  [CRITICAL] Line 34 — SQL injection risk
             Suggestion: use parameterised queries

  [WARNING]  Line 47 — timing attack on password compare
             Suggestion: use hmac.compare_digest
  ```
- [ ] Install CLI locally: `pip install -e .`
- [ ] Test: `echo "def foo(): pass" | coderev review --wait`

Quality testing on real code — 1 hour
- [*] Test on a small function with a known bug — does it catch it?
- [*] Test on a clean function — does it produce false positives?
- [*] Test on a multi-file diff — does chunking split at correct boundaries?
- [*] Test on an empty diff — does it handle gracefully without crashing?
- [ ] Test on a very large file — does the chunker split without errors?

Fix issues — 1 hour
- [ ] Parser failing on unexpected model output → tighten the fallback
- [ ] Line numbers off → adjust how diff is passed to the model
- [ ] Model returning empty array → tweak system prompt wording

**Afternoon — Basic hardening (4 hours)**

API key auth (simplified) — 30 min
- [ ] Add a single hardcoded API key for now
  ```python
  VALID_KEY = os.getenv("API_KEY", "dev-key-change-me")

  async def verify_key(x_api_key: str = Header(...)):
      if x_api_key != VALID_KEY:
          raise HTTPException(status_code=401)
  ```
- [ ] Add dependency to both endpoints

Nginx and systemd — 1.5 hours
- [ ] Install Nginx, write reverse proxy config
  ```nginx
  server {
      listen 80;
      location / {
          proxy_pass http://127.0.0.1:8000;
          proxy_read_timeout 120s;
      }
  }
  ```
- [ ] Create systemd service for FastAPI (auto-restart on crash)
- [ ] Create systemd service for Celery (3 workers, auto-restart)
- [ ] Enable both services on boot
- [ ] Test: kill FastAPI process, confirm systemd restarts it within 5 seconds

Final end to end test — 30 min
- [ ] Run `git diff HEAD~1 | coderev review --wait` on a real commit
- [ ] Confirm findings are accurate and well-structured
- [ ] Reboot the server, confirm all services come back automatically

**Weekend 1 is complete when:** `git diff HEAD~1 | coderev review --wait` returns structured findings on real code consistently.

---

## Weekend 2 — Production Hardening

**Goal:** The core loop from Weekend 1 becomes reliable, secure, and safe to run on a shared server. Every task addresses a specific known failure mode.

---

### Saturday — Auth, Cache and Error Handling

**Morning — Full API key auth and rate limiting (4 hours)**

Full auth system — 2 hours
- [ ] Run the users table migration
  ```sql
  CREATE TABLE users (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    username   VARCHAR(100) UNIQUE NOT NULL,
    api_key    VARCHAR(255) UNIQUE NOT NULL,
    created_at TIMESTAMP DEFAULT NOW()
  );
  ```
- [ ] Replace hardcoded key with database lookup
- [ ] Create key generation script
  ```bash
  python scripts/generate_key.py --username alice
  ```
- [ ] Return `401` for missing/invalid key, `403` for valid key accessing another user's job
- [ ] Add rate limiting — max 10 review submissions per user per minute using a Redis counter
- [ ] Test: valid key passes, invalid key rejected, rate limit triggers on the 11th request

Diff hash cache — 2 hours
- [ ] Write the SHA256 hash function
  ```python
  import hashlib
  def hash_diff(diff: str) -> str:
      return hashlib.sha256(diff.encode()).hexdigest()
  ```
- [ ] Before queuing: check Redis for existing result at that hash key
- [ ] On cache hit: return stored results immediately with `cached: true`, skip Ollama entirely
- [ ] On cache miss: run the review, write results to Redis with 7-day TTL
- [ ] Store hash in `diff_hash` column on every job
- [ ] Test: submit same diff twice, confirm second response is instant
- [ ] Test: change one line, confirm it goes through Ollama as a new review

**Afternoon — Resilience and logging (4 hours)**

Ollama keep-warm and retry — 2 hours
- [ ] Add keep-warm background task — pings Ollama every 60 seconds
  ```python
  async def keep_warm():
      while True:
          await asyncio.sleep(60)
          try:
              await httpx.AsyncClient().post(
                  "http://localhost:11434/api/generate",
                  json={"model": "fast-reviewer", "prompt": "ping", "stream": False}
              )
          except Exception:
              pass
  ```
- [ ] Add retry logic to worker — retry Ollama call up to 3 times with 5-second backoff
- [ ] Add job timeout — mark job `failed` if still `processing` after 5 minutes
- [ ] Add dead letter queue — failed jobs moved to a separate Redis list for inspection
- [ ] Test: kill Ollama mid-review, confirm job retries and eventually fails cleanly

Structured logging — 1 hour
- [ ] Add structured logging to every worker step
  - Job received from queue
  - Chunking started, N chunks created
  - Ollama call started, completed with duration
  - Parse succeeded or fallback fired
  - DB write completed
  - Job marked complete or failed
- [ ] Test: run a review, confirm every step is visible in logs

Resource check — 1 hour
- [ ] Run 10 simultaneous review submissions as a load test
- [ ] Monitor: CPU stays under 75%, RAM under 12GB total, Redis under 2GB
- [ ] Confirm other services on the machine were not disrupted
- [ ] Fix any resource issues found

---

### Sunday — Full Schema and Final Hardening

**Morning — Full schema and repositories (4 hours)**

Full database schema — 2 hours
- [ ] Run remaining table migrations
  ```sql
  CREATE TABLE repositories (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id    UUID REFERENCES users(id),
    name       VARCHAR(255) NOT NULL,
    url        VARCHAR(500),
    language   VARCHAR(50),
    created_at TIMESTAMP DEFAULT NOW()
  );

  CREATE TABLE review_sessions (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id      UUID REFERENCES review_jobs(id),
    messages    JSONB NOT NULL DEFAULT '[]',
    created_at  TIMESTAMP DEFAULT NOW(),
    last_active TIMESTAMP DEFAULT NOW()
  );

  ALTER TABLE review_jobs ADD COLUMN repo_id UUID REFERENCES repositories(id);
  ALTER TABLE review_jobs ADD COLUMN user_id UUID REFERENCES users(id);
  ALTER TABLE review_jobs ADD COLUMN tokens_used INTEGER;
  ALTER TABLE review_jobs ADD COLUMN language VARCHAR(50);

  CREATE INDEX idx_jobs_user ON review_jobs(user_id);
  ```
- [ ] Update `POST /review` to accept optional `repo_id` and `language`
- [ ] Wire `user_id` from the API key lookup into the job row

Chat endpoint — 1 hour
- [ ] Add `POST /review/{job_id}/chat` endpoint to FastAPI
  - Loads session messages from PostgreSQL
  - Appends new user message
  - Calls Ollama with full conversation history
  - Saves assistant reply, returns it
- [ ] Add `coderev chat <job_id> "message"` command to the CLI
- [ ] Test: ask a follow-up question about a real finding, verify the model answers in context

**Afternoon — Error coverage and final validation (4 hours)**

Error state coverage — 2 hours
- [ ] Test: PostgreSQL down → FastAPI returns 503
- [ ] Test: Redis down → jobs fail cleanly, API does not hang
- [ ] Test: Ollama returns 500 → worker retries then marks failed
- [ ] Test: empty diff → returns `no issues found` gracefully
- [ ] Test: 5,000-line diff → chunks correctly and completes without timeout
- [ ] Add graceful shutdown — workers finish current job before stopping

Final validation — 2 hours
- [ ] Run `git diff HEAD~1 | coderev review --wait` on 10 different real commits
- [ ] Run `coderev chat <job_id> "why is this a security risk"` on a real finding
- [ ] Verify caching: submit same diff 3 times, only the first hits Ollama
- [ ] Review all logs — no unexpected errors or warnings
- [ ] Confirm resource usage is stable under normal load

**Weekend 2 is complete when:** the API handles concurrent submissions, caches duplicate diffs, survives process crashes, and logs every step clearly.

---

## Weekend 3 — Web UI

**Goal:** A browser interface for submitting reviews, reading findings by severity, browsing history, and having follow-up conversations about the code.

---

### Saturday — Setup, Submission and Results

**Morning — Next.js setup and submission (4 hours)**

Project scaffold — 1 hour
- [ ] Scaffold Next.js project
  ```bash
  npx create-next-app@latest coderev-ui --typescript
  ```
- [ ] Install dependencies: `axios`, `swr`
- [ ] Create `.env.local` with `NEXT_PUBLIC_API_URL` and `NEXT_PUBLIC_API_KEY`
- [ ] Create layout with navigation: Review · History
- [ ] Create API client module that attaches the API key to every request
- [ ] Test: `npm run dev` loads, API client reaches `/health`

Review submission page — 3 hours
- [ ] Build the submission form — textarea for pasting a diff, file upload option, submit button
- [ ] On submit: call `POST /review`, receive `job_id`, transition to results view
- [ ] Build the polling loop using `swr`
  ```javascript
  const { data } = useSWR(jobId ? `/review/${jobId}` : null, fetcher, {
    refreshInterval: data?.status === 'complete' ? 0 : 3000
  })
  ```
- [ ] Show status indicator while polling: `pending → processing → complete`
- [ ] Stop polling automatically when status is `complete`
- [ ] Show a `cached` badge when the result was served from cache

**Afternoon — Results display (4 hours)**

Findings list component — 2.5 hours
- [ ] Group findings by severity: Critical → Warning → Suggestion → Info
- [ ] Each finding card: severity badge, category tag, line range, comment, suggestion
- [ ] Colour-code: red for critical, amber for warning, blue for suggestion, grey for info
- [ ] Summary bar at the top: total count broken down by severity
- [ ] Each finding expandable — click to reveal the full suggestion
- [ ] Copy button on each suggestion for easy pasting
- [ ] Test with a real review result — verify all fields display correctly

Error and loading states — 1.5 hours
- [ ] Loading spinner while polling
- [ ] Error state if job fails
- [ ] Empty state if no findings returned
- [ ] Timeout state if polling exceeds 5 minutes with no result

---

### Sunday — Chat, History and Deployment

**Morning — Chat and history (4 hours)**

Chat follow-up — 2 hours
- [ ] Add chat input below completed review results
- [ ] On send: call `POST /review/{job_id}/chat`, display reply in a conversation thread
- [ ] Keep full conversation history visible — each exchange shown in order
- [ ] Show a loading indicator while waiting for the model reply
- [ ] Test: ask "explain the issue on line 34", verify answer is in context
- [ ] Test: ask a follow-up to the follow-up, verify history is maintained

History page — 2 hours
- [ ] Add `GET /reviews` list endpoint to FastAPI — paginated, filterable by date, severity, repo
- [ ] Build the history page
  - Table: date, file path, finding counts by severity, duration, cached badge
  - Click any row to reopen the full review and chat
- [ ] Add search input — filter by filename in real time
- [ ] Implement pagination — 20 results per page
- [ ] Test: submit 5 reviews, confirm all appear with correct counts

**Afternoon — Deployment (4 hours)**

Next.js deployment — 2 hours
- [ ] Build the app: `npm run build`
- [ ] Create systemd service for the Next.js server
- [ ] Update Nginx to serve UI on port 80 and API on `/api`
  ```nginx
  server {
      listen 80;
      location /api/ {
          proxy_pass http://127.0.0.1:8000/;
          proxy_read_timeout 120s;
      }
      location / {
          proxy_pass http://127.0.0.1:3000;
      }
  }
  ```
- [ ] Enable and start the UI service

End to end browser test — 2 hours
- [ ] Submit a real diff, confirm findings appear correctly grouped
- [ ] Ask a follow-up question, confirm model replies in context
- [ ] Submit the same diff again, confirm `cached` badge appears instantly
- [ ] Browse history page, confirm review is listed with correct severity counts
- [ ] Test on a mobile screen size — confirm it is usable

**Weekend 3 is complete when:** a developer can submit a diff in the browser, read findings, ask follow-up questions, and browse their review history.

---

## Weekend 4 — Bitbucket Integration

**Goal:** Pull requests automatically receive inline code review comments within 60 seconds of being opened. No developer action required.

---

### Saturday — Webhook, Client and Worker

**Morning — Bitbucket setup and webhook endpoint (4 hours)**

Bitbucket credentials — 30 min
- [ ] Create Bitbucket app password with permissions: `Repositories: Read`, `Pull requests: Read`, `Pull requests: Write`
- [ ] Store credentials in environment variables — never hardcode
  ```
  BITBUCKET_USERNAME=your-username
  BITBUCKET_APP_PASSWORD=your-app-password
  BITBUCKET_WORKSPACE=your-workspace
  ```

Webhook endpoint — 1.5 hours
- [ ] Add `POST /webhook/bitbucket` to FastAPI
  - Returns `202 Accepted` immediately, before doing any work
  - Validates the webhook secret to reject spoofed requests
  - Extracts PR metadata: repo slug, PR ID, commit hash
  - Pushes Celery task with the PR details
- [ ] Test: send a manual payload with curl, confirm 202 and job queued
- [ ] Test: wrong secret → 401, confirm endpoint always responds in under 200ms

Bitbucket API client — 2 hours
- [ ] Write the client module
  ```python
  class BitbucketClient:
      base_url = "https://api.bitbucket.org/2.0"

      def __init__(self, username, app_password, workspace):
          self.auth = (username, app_password)
          self.workspace = workspace

      def get_pr_diff(self, repo_slug, pr_id) -> str:
          return httpx.get(
              f"{self.base_url}/repositories/{self.workspace}"
              f"/{repo_slug}/pullrequests/{pr_id}/diff",
              auth=self.auth
          ).text

      def post_inline_comment(self, repo_slug, pr_id, filename, line, message):
          httpx.post(
              f"{self.base_url}/repositories/{self.workspace}"
              f"/{repo_slug}/pullrequests/{pr_id}/comments",
              json={"content": {"raw": message},
                    "inline": {"to": line, "path": filename}},
              auth=self.auth
          )

      def post_pr_comment(self, repo_slug, pr_id, message):
          httpx.post(
              f"{self.base_url}/repositories/{self.workspace}"
              f"/{repo_slug}/pullrequests/{pr_id}/comments",
              json={"content": {"raw": message}},
              auth=self.auth
          )
  ```
- [ ] Test `get_pr_diff`: fetch a real PR diff and print it
- [ ] Handle error cases: 401 for bad credentials, 404 for deleted PR

**Afternoon — Bitbucket Celery worker (4 hours)**

Bitbucket review worker — 2 hours
- [ ] Add `source` column to `review_jobs` to distinguish `api`, `cli`, `bitbucket`
- [ ] Create Celery task for Bitbucket PR reviews
  - Fetch diff from Bitbucket
  - Check Redis cache via diff hash — skip Ollama if already reviewed
  - Run through the same chunker and Ollama pipeline
  - Store results in `review_results` with PR metadata
- [ ] Test: trigger task manually with a real PR ID, confirm review completes
- [ ] Test: trigger twice with same PR commit, confirm second run uses cache

Comment posting — 2 hours
- [ ] Map severity to comment prefix
  ```python
  SEVERITY_PREFIX = {
      "critical":   "🔴 Critical",
      "warning":    "🟡 Warning",
      "suggestion": "💡 Suggestion",
      "info":       "ℹ️ Note"
  }
  ```
- [ ] Post one inline comment per finding on the correct line
- [ ] Post a summary comment on the PR
  ```
  ## Code Review Summary

  🔴 Critical: 2   🟡 Warning: 3   💡 Suggestion: 5   ℹ️ Info: 1

  Reviewed by coderev · qwen2.5-coder-7b
  ```
- [ ] Test on a real PR with known bugs — confirm comments appear on the correct lines

---

### Sunday — End to End Testing and Final Checks

**Morning — Full integration test (4 hours)**

Webhook configuration — 30 min
- [ ] Go to repository Settings → Webhooks → Add webhook
  - URL: `https://your-server.com/webhook/bitbucket`
  - Triggers: Pull request created, Pull request updated
  - Secret: match your endpoint validation

Real PR testing — 2.5 hours
- [ ] Open a PR with 3 intentional bugs — SQL injection, missing error handling, bad variable name
- [ ] Confirm within 60 seconds:
  - [ ] Webhook fired and received
  - [ ] Job queued and processed
  - [ ] Inline comments appeared on the correct lines
  - [ ] Summary comment posted on the PR
- [ ] Push a new commit to the same PR — confirm new review fires without duplicate comments
- [ ] Open a clean PR — confirm no spurious comments are posted
- [ ] Open a large PR (200+ line diff) — confirm all files get reviewed

Edge cases — 1 hour
- [ ] Same webhook fires twice → deduplication prevents double comments
- [ ] PR diff fetch fails → job fails cleanly with `failed` status
- [ ] Comment posting fails halfway → partial comments not re-posted on retry

**Afternoon — Resource check and documentation (4 hours)**

Server resource check — 1 hour
- [ ] Monitor RAM during 3 simultaneous active PR reviews — confirm under 20GB total
- [ ] Confirm no OOM events or unexpected service restarts
- [ ] Confirm Ollama CPU stays within the 75% quota

Final full system test — 2 hours
- [ ] Test all three client surfaces together
  - CLI: `git diff HEAD~1 | coderev review --wait`
  - Web UI: submit a diff, browse history, ask a follow-up
  - Bitbucket: open a PR, confirm inline comments appear
- [ ] Confirm same diff via all three surfaces hits the cache after the first run
- [ ] Reboot the server — confirm all services come back automatically

Documentation — 1 hour
- [ ] Update `.env.example` with all required environment variables
- [ ] Write a `README.md` with setup instructions
- [ ] Document all four API endpoints with example request and response payloads

**Weekend 4 is complete when:** opening a PR in Bitbucket automatically produces inline review comments within 60 seconds without any manual action.

---

## Post-launch Improvements

- [ ] **Experiment: `think: true` vs `think: false`** — `workers/ollama_client.py` currently calls Ollama with `"think": False` for speed, which skips the model's extended reasoning and likely misses deeper/non-obvious issues. Run the same diffs through both modes, compare finding quality vs response time, decide whether to make it configurable per-request.
- [ ] **Cache hit rate monitoring** — log hits vs misses, target 30–40% on active repos
- [ ] **Per-repo rules** — UI to configure what the model focuses on per repository
- [ ] **Review quality feedback** — thumbs up/down on each finding to track model accuracy
- [ ] **Token usage tracking** — wire `tokens_used` column to Ollama response metadata
- [ ] **Upgrade to 14B model** — `qwen2.5-coder:14b-instruct-q4_K_M` uses ~10GB RAM, better on complex logic and security
- [ ] **VS Code extension** — same API, editor-native experience
- [ ] **GitHub integration** — same webhook pattern as Bitbucket, different API client

---

## Definition of Done

- [ ] `git diff | coderev review --wait` returns findings in under 30 seconds
- [ ] A PR opened in Bitbucket gets inline comments within 60 seconds
- [ ] The web UI shows history and accepts follow-up questions
- [ ] The same diff submitted twice returns the second result instantly from cache
- [ ] Total RAM usage stays under 12GB with other services running
- [ ] All services restart automatically on crash or reboot
- [ ] A single developer can diagnose any failure from logs alone

---

*Stack: FastAPI · SQLite · Ollama (in-process async job queue) · Nginx · Next.js (planned)*
*Model: macbook-3.5:35b (Qwen3.5 35B, MLX) · Apple Silicon*