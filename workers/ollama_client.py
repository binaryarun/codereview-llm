import httpx
import os
from dotenv import load_dotenv

load_dotenv()

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
MODEL_NAME = os.getenv("OLLAMA_MODEL", "fast-reviewer")

SYSTEM_PROMPT = SYSTEM_PROMPT = """
You are a strict code reviewer. Your job is to find problems.
Analyse the following code and return ONLY a JSON array.
No explanation outside the JSON. No markdown. Just the raw JSON array.

You MUST find at least one issue in any non-trivial code.
Look hard for these problems:

1. Security: SQL injection, hardcoded secrets, missing auth, unsafe inputs
2. Performance: unnecessary loops, missing indexes, blocking calls
3. Logic: missing error handling, unchecked return values, edge cases
4. Naming: unclear names, abbreviations, wrong conventions
5. Style: missing type hints, missing docstrings on public functions

Each item in the array must have exactly these fields:
- line_start: integer (line number where issue starts)
- line_end: integer (line number where issue ends)
- severity: "critical" | "warning" | "suggestion" | "info"
- category: "security" | "performance" | "logic" | "style" | "naming"
- comment: string describing what is wrong
- suggestion: string describing exactly how to fix it

Return [] ONLY if the code is genuinely perfect with no improvements possible.
"""

# No read timeout — CPU inference can take several minutes
# connect/write timeouts stay short to catch Ollama not running
_TIMEOUT = httpx.Timeout(
    connect=10.0,
    read=None,
    write=10.0,
    pool=10.0,
)

_UNLOAD_TIMEOUT = httpx.Timeout(
    connect=5.0,
    read=30.0,
    write=5.0,
    pool=5.0,
)


def call_ollama(diff_chunk: str) -> str:
    """
    Send a diff chunk to Ollama and return the raw response string.
    Uses httpx.Client so the Timeout object is applied correctly.
    """
    with httpx.Client(timeout=_TIMEOUT) as client:
        response = client.post(
            f"{OLLAMA_URL}/api/chat",
            json={
                "model": MODEL_NAME,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": diff_chunk},
                ],
                "stream": False,
            },
        )
        response.raise_for_status()
        return response.json()["message"]["content"]


def unload_model() -> None:
    """
    Force Ollama to unload the model after each chunk.
    Clears runner state so the next chunk starts fresh.
    keep_alive: 0 tells Ollama to unload immediately.
    """
    try:
        with httpx.Client(timeout=_UNLOAD_TIMEOUT) as client:
            client.post(
                f"{OLLAMA_URL}/api/chat",
                json={
                    "model": MODEL_NAME,
                    "messages": [],
                    "keep_alive": 0,
                },
            )
    except Exception:
        pass  # do not crash if unload fails