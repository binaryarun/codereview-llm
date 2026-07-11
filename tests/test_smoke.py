import time
import httpx
import pytest

BASE_URL = "http://localhost:8000"

SQL_INJECTION_DIFF = """diff --git a/auth.py b/auth.py
--- a/auth.py
+++ b/auth.py
@@ -1,3 +1,4 @@
 def login(user, password):
-    return True
+    query = f"SELECT * FROM users WHERE user='{user}'"
+    return query"""

CLEAN_DIFF = """diff --git a/math.py b/math.py
--- a/math.py
+++ b/math.py
@@ -1,2 +1,3 @@
 def add(a, b):
+    \"\"\"Add two numbers.\"\"\"
     return a + b"""

# Shared job IDs across tests — avoids submitting duplicate Ollama jobs
_sql_job_id = None
_clean_job_id = None
_empty_job_id = None


def wait_for_completion(job_id: str, timeout: int = 700) -> dict:
    """Poll until job is complete or failed. Timeout in seconds."""
    start = time.time()
    while time.time() - start < timeout:
        response = httpx.get(f"{BASE_URL}/review/{job_id}")
        data = response.json()
        if data["status"] in ("complete", "failed"):
            return data
        time.sleep(5)
    raise TimeoutError(f"Job {job_id} did not complete within {timeout}s")


# ── Invalid ────────────────────────────────────────────────────────────────────
@pytest.mark.slow
def test_fetch_invalid_job_id():
    response = httpx.get(f"{BASE_URL}/review/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404


# ── Submit ─────────────────────────────────────────────────────────────────────
@pytest.mark.slow
def test_submit_sql_injection_diff():
    global _sql_job_id
    response = httpx.post(f"{BASE_URL}/review",
                          json={"diff": SQL_INJECTION_DIFF, "file_path": "auth.py"})
    assert response.status_code == 202
    data = response.json()
    assert "job_id" in data
    # "complete" here means the diff_hash cache served an identical prior run
    assert data["status"] in ("pending", "complete")
    _sql_job_id = data["job_id"]

@pytest.mark.slow
def test_submit_clean_diff():
    global _clean_job_id
    response = httpx.post(f"{BASE_URL}/review",
                          json={"diff": CLEAN_DIFF, "file_path": "math.py"})
    assert response.status_code == 202
    data = response.json()
    assert "job_id" in data
    assert data["status"] in ("pending", "complete")
    _clean_job_id = data["job_id"]

@pytest.mark.slow
def test_submit_empty_diff():
    global _empty_job_id
    response = httpx.post(f"{BASE_URL}/review",
                          json={"diff": "", "file_path": "empty.py"})
    assert response.status_code == 202
    data = response.json()
    assert "job_id" in data
    _empty_job_id = data["job_id"]


# ── Fetch ──────────────────────────────────────────────────────────────────────
@pytest.mark.slow
def test_fetch_valid_job_id():
    assert _sql_job_id is not None, "Run test_submit_sql_injection_diff first"
    response = httpx.get(f"{BASE_URL}/review/{_sql_job_id}")
    assert response.status_code == 200
    data = response.json()
    assert data["job_id"] == _sql_job_id
    assert data["status"] in ("pending", "complete") or data["status"].startswith("processing")


# ── End to End ─────────────────────────────────────────────────────────────────
@pytest.mark.slow
def test_sql_injection_detected():
    assert _sql_job_id is not None, "Run test_submit_sql_injection_diff first"

    result = wait_for_completion(_sql_job_id)

    assert result["status"] == "complete", f"Job failed: {result}"
    assert result["completed_at"] is not None
    assert result["duration_ms"] >= 0  # 0 if served from the diff_hash cache
    assert len(result["results"]) > 0

    severities = [r["severity"] for r in result["results"]]
    assert any(s in ("critical", "warning") for s in severities)

    categories = [r["category"] for r in result["results"]]
    assert "security" in categories

@pytest.mark.slow
def test_clean_code_no_critical_findings():
    assert _clean_job_id is not None, "Run test_submit_clean_diff first"

    result = wait_for_completion(_clean_job_id)

    assert result["status"] == "complete", f"Job failed: {result}"

    critical = [r for r in result["results"] if r["severity"] == "critical"]
    assert len(critical) == 0

@pytest.mark.slow
def test_empty_diff_completes():
    assert _empty_job_id is not None, "Run test_submit_empty_diff first"

    result = wait_for_completion(_empty_job_id)

    assert result["status"] == "complete", f"Job failed: {result}"
    assert result["results"] == []


# ── Result Shape ───────────────────────────────────────────────────────────────
@pytest.mark.slow
def test_result_fields_are_present():
    assert _sql_job_id is not None, "Run test_submit_sql_injection_diff first"

    result = wait_for_completion(_sql_job_id)
    assert len(result["results"]) > 0

    for r in result["results"]:
        assert "line_start" in r
        assert "line_end" in r
        assert "severity" in r
        assert "category" in r
        assert "comment" in r
        assert "suggestion" in r
        assert r["severity"] in ("critical", "warning", "suggestion", "info")
        assert r["category"] in ("security", "performance", "logic", "style", "naming")