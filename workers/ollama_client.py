import httpx
import os
from dotenv import load_dotenv

load_dotenv()

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
MODEL_NAME = os.getenv("OLLAMA_MODEL", "macbook-3.5:35b")
OLLAMA_NUM_CTX = int(os.getenv("OLLAMA_NUM_CTX", "8192"))
OLLAMA_KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "30m")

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
                "think": False,
                "options": {"num_ctx": OLLAMA_NUM_CTX},
                "keep_alive": OLLAMA_KEEP_ALIVE,
            },
        )
        response.raise_for_status()
        return response.json()["message"]["content"]