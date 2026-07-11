#!/usr/bin/env python3
"""Send the Qwen3 upgrade diff to the local review service and poll for results."""

import httpx
import time
import sys

BASE_URL = "http://127.0.0.1:8000"

DIFF = """\
diff --git a/requirements.txt b/requirements.txt
index a1b2c3d..d4e5f6a 100644
--- a/requirements.txt
+++ b/requirements.txt
@@ -1,8 +1,14 @@
 fastapi==0.110.0
 uvicorn==0.29.0
-transformers==4.38.0
-torch==2.2.0
+transformers==4.41.0
+torch==2.3.0
+accelerate==0.30.0
+bitsandbytes==0.43.1
 pydantic==2.6.0
 httpx==0.27.0
+redis==5.0.3
+prometheus-client==0.20.0
+tiktoken==0.7.0
+tenacity==8.2.3

diff --git a/config.py b/config.py
index 1111111..2222222 100644
--- a/config.py
+++ b/config.py
@@ -1,18 +1,42 @@
 import os
+from functools import lru_cache
+from pydantic_settings import BaseSettings
+from typing import Optional

-MODEL_NAME = "Qwen/Qwen2.5-7B-Instruct"
-MAX_TOKENS = 2048
-TEMPERATURE = 0.7
-DEVICE = "cuda"
-HOST = "0.0.0.0"
-PORT = 8000
+
+class Settings(BaseSettings):
+    model_name: str = "Qwen/Qwen3-30B-A3B"
+    max_new_tokens: int = 4096
+    temperature: float = 0.6
+    top_p: float = 0.9
+    top_k: int = 20
+    repetition_penalty: float = 1.05
+    enable_thinking: bool = True
+    thinking_budget: int = 8192
+    host: str = "0.0.0.0"
+    port: int = 8000
+    workers: int = 1
+    device: str = "cuda"
+    load_in_4bit: bool = False
+    load_in_8bit: bool = False
+    redis_url: str = "redis://localhost:6379"
+    cache_ttl_seconds: int = 3600
+    enable_cache: bool = True
+    enable_metrics: bool = True
+    log_level: str = "INFO"
+    max_requests_per_minute: int = 60
+    max_concurrent_requests: int = 4
+
+    class Config:
+        env_file = ".env"
+
+
+@lru_cache()
+def get_settings() -> Settings:
+    return Settings()

diff --git a/model.py b/model.py
index aaaaaaa..bbbbbbb 100644
--- a/model.py
+++ b/model.py
@@ -1,40 +1,127 @@
+import logging
+import time
+import re
 from typing import Optional
-from transformers import AutoTokenizer, AutoModelForCausalLM
+
+import torch
+from transformers import (
+    AutoTokenizer,
+    AutoModelForCausalLM,
+    BitsAndBytesConfig,
+    TextIteratorStreamer,
+)
+from threading import Thread
+
 from config import get_settings

-settings = get_settings()
+logger = logging.getLogger(__name__)


 class Qwen3Model:
-    def __init__(self):
-        self.tokenizer = AutoTokenizer.from_pretrained(settings.model_name)
-        self.model = AutoModelForCausalLM.from_pretrained(
-            settings.model_name,
-            device_map="auto"
-        )
-
-    def generate(self, prompt: str, max_tokens: int = 512) -> str:
-        inputs = self.tokenizer(prompt, return_tensors="pt").to(settings.device)
-        outputs = self.model.generate(**inputs, max_new_tokens=max_tokens)
-        return self.tokenizer.decode(outputs[0], skip_special_tokens=True)
+    _instance: Optional["Qwen3Model"] = None
+
+    def __new__(cls):
+        if cls._instance is None:
+            cls._instance = super().__new__(cls)
+            cls._instance._initialized = False
+        return cls._instance
+
+    def __init__(self):
+        if self._initialized:
+            return
+        self.settings = get_settings()
+        self._load_model()
+        self._initialized = True
+
+    def _load_model(self):
+        logger.info(f"Loading {self.settings.model_name}...")
+        t0 = time.time()
+        quant_config = None
+        if self.settings.load_in_4bit:
+            quant_config = BitsAndBytesConfig(
+                load_in_4bit=True,
+                bnb_4bit_compute_dtype=torch.bfloat16,
+                bnb_4bit_use_double_quant=True,
+                bnb_4bit_quant_type="nf4",
+            )
+        elif self.settings.load_in_8bit:
+            quant_config = BitsAndBytesConfig(load_in_8bit=True)
+        self.tokenizer = AutoTokenizer.from_pretrained(
+            self.settings.model_name, trust_remote_code=True
+        )
+        self.model = AutoModelForCausalLM.from_pretrained(
+            self.settings.model_name,
+            torch_dtype=torch.bfloat16,
+            device_map="auto",
+            quantization_config=quant_config,
+            trust_remote_code=True,
+        )
+        self.model.eval()
+        logger.info(f"Model loaded in {time.time() - t0:.1f}s")
+
+    def generate(self, prompt, system_prompt=None, max_new_tokens=None, temperature=None, enable_thinking=None):
+        s = self.settings
+        enable_thinking = enable_thinking if enable_thinking is not None else s.enable_thinking
+        messages = []
+        if system_prompt:
+            messages.append({"role": "system", "content": system_prompt})
+        user_content = prompt if enable_thinking else prompt + " /no_think"
+        messages.append({"role": "user", "content": user_content})
+        text = self.tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
+        inputs = self.tokenizer([text], return_tensors="pt").to(self.model.device)
+        input_len = inputs["input_ids"].shape[1]
+        with torch.no_grad():
+            output_ids = self.model.generate(
+                **inputs,
+                max_new_tokens=max_new_tokens or s.max_new_tokens,
+                temperature=temperature or s.temperature,
+                top_p=s.top_p,
+                top_k=s.top_k,
+                repetition_penalty=s.repetition_penalty,
+                do_sample=True,
+            )
+        generated = output_ids[0][input_len:]
+        raw_text = self.tokenizer.decode(generated, skip_special_tokens=True)
+        match = re.search(r"<think>(.*?)</think>\\s*", raw_text, re.DOTALL)
+        if match:
+            thinking = match.group(1).strip()
+            response = raw_text[match.end():].strip()
+        else:
+            response, thinking = raw_text.strip(), None
+        return {"response": response, "thinking": thinking, "input_tokens": input_len, "output_tokens": len(generated)}

diff --git a/schemas.py b/schemas.py
new file mode 100644
--- /dev/null
+++ b/schemas.py
@@ -0,0 +1,54 @@
+from pydantic import BaseModel, Field, field_validator
+from typing import Optional
+
+class GenerateRequest(BaseModel):
+    prompt: str = Field(..., min_length=1, max_length=32000)
+    system_prompt: Optional[str] = Field(None, max_length=4096)
+    max_new_tokens: Optional[int] = Field(None, ge=1, le=8192)
+    temperature: Optional[float] = Field(None, ge=0.0, le=2.0)
+    enable_thinking: Optional[bool] = None
+    stream: bool = False
+
+    @field_validator("prompt")
+    @classmethod
+    def prompt_not_empty(cls, v: str) -> str:
+        if not v.strip():
+            raise ValueError("prompt must not be blank")
+        return v
+
+class GenerateResponse(BaseModel):
+    response: str
+    thinking: Optional[str] = None
+    input_tokens: int
+    output_tokens: int
+    latency_ms: float
+    cached: bool = False
+    model: str

diff --git a/cache.py b/cache.py
new file mode 100644
--- /dev/null
+++ b/cache.py
@@ -0,0 +1,52 @@
+import hashlib
+import json
+import logging
+from typing import Optional
+import redis.asyncio as aioredis
+from config import get_settings
+
+logger = logging.getLogger(__name__)
+settings = get_settings()
+_redis = None
+
+async def get_redis():
+    global _redis
+    if _redis is None:
+        _redis = aioredis.from_url(settings.redis_url, decode_responses=True)
+    return _redis
+
+def _make_cache_key(prompt, system_prompt, temperature, enable_thinking):
+    payload = json.dumps({"prompt": prompt, "system": system_prompt, "temp": temperature, "thinking": enable_thinking}, sort_keys=True)
+    return "qwen3:" + hashlib.sha256(payload.encode()).hexdigest()
+
+async def get_cached(prompt, system_prompt, temperature, enable_thinking):
+    try:
+        r = await get_redis()
+        raw = await r.get(_make_cache_key(prompt, system_prompt, temperature, enable_thinking))
+        return json.loads(raw) if raw else None
+    except Exception as e:
+        logger.warning(f"Cache get failed: {e}")
+        return None
+
+async def set_cached(prompt, system_prompt, temperature, enable_thinking, value):
+    try:
+        r = await get_redis()
+        await r.setex(_make_cache_key(prompt, system_prompt, temperature, enable_thinking), settings.cache_ttl_seconds, json.dumps(value))
+    except Exception as e:
+        logger.warning(f"Cache set failed: {e}")

diff --git a/main.py b/main.py
index eeeeeee..fffffff 100644
--- a/main.py
+++ b/main.py
@@ -1,32 +1,131 @@
+import logging
+import time
+import asyncio
+from contextlib import asynccontextmanager
 from fastapi import FastAPI, HTTPException, Depends
-from pydantic import BaseModel
-from model import Qwen3Model
+from fastapi.middleware.cors import CORSMiddleware
+from fastapi.responses import StreamingResponse
+from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
+from starlette.responses import Response
 from config import get_settings
-
-app = FastAPI()
-model = Qwen3Model()
-settings = get_settings()
-
-class GenerateRequest(BaseModel):
-    prompt: str
-    max_tokens: int = 512
-
-class GenerateResponse(BaseModel):
-    response: str
-
+from model import Qwen3Model
+from schemas import GenerateRequest, GenerateResponse, ChatRequest, HealthResponse
+from cache import get_cached, set_cached
+
+logging.basicConfig(level=get_settings().log_level)
+logger = logging.getLogger(__name__)
+REQUEST_COUNT = Counter("qwen3_requests_total", "Total requests", ["endpoint", "status"])
+REQUEST_LATENCY = Histogram("qwen3_request_latency_seconds", "Request latency", ["endpoint"])
+_semaphore: asyncio.Semaphore
+
+@asynccontextmanager
+async def lifespan(app):
+    global _semaphore
+    s = get_settings()
+    _semaphore = asyncio.Semaphore(s.max_concurrent_requests)
+    Qwen3Model()
+    yield
+
+app = FastAPI(title="Qwen3-30B Inference Service", version="2.0.0", lifespan=lifespan)
+app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
+
+def get_model():
+    return Qwen3Model()
+
+@app.get("/health")
+async def health():
+    s = get_settings()
+    return {"status": "ok", "model": s.model_name, "device": s.device, "thinking_enabled": s.enable_thinking}
+
+@app.get("/metrics")
+async def metrics():
+    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
+
 @app.post("/generate", response_model=GenerateResponse)
-async def generate(request: GenerateRequest):
-    response = model.generate(request.prompt, request.max_tokens)
-    return GenerateResponse(response=response)
+async def generate(request: GenerateRequest, model: Qwen3Model = Depends(get_model)):
+    s = get_settings()
+    t0 = time.time()
+    cached_result = None
+    if s.enable_cache and not request.stream:
+        cached_result = await get_cached(request.prompt, request.system_prompt, request.temperature or s.temperature, request.enable_thinking if request.enable_thinking is not None else s.enable_thinking)
+    if cached_result:
+        REQUEST_COUNT.labels(endpoint="generate", status="cache_hit").inc()
+        return GenerateResponse(**cached_result, latency_ms=round((time.time() - t0) * 1000, 2), cached=True, model=s.model_name)
+    async with _semaphore:
+        try:
+            result = await asyncio.get_event_loop().run_in_executor(None, lambda: model.generate(prompt=request.prompt, system_prompt=request.system_prompt, max_new_tokens=request.max_new_tokens, temperature=request.temperature, enable_thinking=request.enable_thinking))
+        except Exception as e:
+            REQUEST_COUNT.labels(endpoint="generate", status="error").inc()
+            raise HTTPException(status_code=500, detail=str(e))
+    latency_ms = round((time.time() - t0) * 1000, 2)
+    REQUEST_LATENCY.labels(endpoint="generate").observe(latency_ms / 1000)
+    REQUEST_COUNT.labels(endpoint="generate", status="success").inc()
+    if s.enable_cache:
+        await set_cached(request.prompt, request.system_prompt, request.temperature or s.temperature, request.enable_thinking if request.enable_thinking is not None else s.enable_thinking, {"response": result["response"], "thinking": result["thinking"], "input_tokens": result["input_tokens"], "output_tokens": result["output_tokens"]})
+    return GenerateResponse(response=result["response"], thinking=result["thinking"], input_tokens=result["input_tokens"], output_tokens=result["output_tokens"], latency_ms=latency_ms, cached=False, model=s.model_name)

diff --git a/tests/test_model.py b/tests/test_model.py
new file mode 100644
--- /dev/null
+++ b/tests/test_model.py
@@ -0,0 +1,68 @@
+import pytest
+from unittest.mock import MagicMock, patch
+from model import Qwen3Model
+
+@pytest.fixture(autouse=True)
+def reset_singleton():
+    Qwen3Model._instance = None
+    yield
+    Qwen3Model._instance = None
+
+@patch("model.AutoTokenizer.from_pretrained")
+@patch("model.AutoModelForCausalLM.from_pretrained")
+def test_singleton(mock_model, mock_tok):
+    mock_tok.return_value = MagicMock()
+    mock_model.return_value = MagicMock()
+    a = Qwen3Model()
+    b = Qwen3Model()
+    assert a is b
+    mock_tok.assert_called_once()
+
+@patch("model.AutoTokenizer.from_pretrained")
+@patch("model.AutoModelForCausalLM.from_pretrained")
+def test_strip_thinking_block(mock_model, mock_tok):
+    mock_tok.return_value = MagicMock()
+    mock_model.return_value = MagicMock()
+    m = Qwen3Model()
+    text = "<think>step by step reasoning</think>\\nFinal answer here."
+    response, thinking = m._strip_thinking_block(text)
+    assert response == "Final answer here."
+    assert thinking == "step by step reasoning"
"""


def submit_review(diff: str, file_path: str = "multi-file diff") -> str:
    print(f"Submitting review for: {file_path}")
    resp = httpx.post(
        f"{BASE_URL}/review",
        json={"diff": diff, "file_path": file_path},
        timeout=10,
    )
    resp.raise_for_status()
    data = resp.json()
    job_id = data["job_id"]
    print(f"Job submitted → {job_id}")
    return job_id


def poll_result(job_id: str) -> dict:
    print("Polling for results (press Ctrl+C to abort)...")
    start = time.time()
    while True:
        resp = httpx.get(f"{BASE_URL}/review/{job_id}", timeout=10)
        resp.raise_for_status()
        data = resp.json()
        status = data["status"]
        elapsed = int(time.time() - start)
        print(f"  [{elapsed}s] status: {status}")
        if status == "complete":
            return data
        if status == "failed":
            print("Job failed.")
            return data
        time.sleep(5)


def print_results(data: dict):
    results = data.get("results", [])
    if not results:
        print("\nNo findings returned.")
        return
    print(f"\n{'='*60}")
    print(f"Found {len(results)} finding(s) in {data.get('duration_ms', '?')}ms")
    print(f"{'='*60}")
    for r in results:
        lines = f"L{r.get('line_start', '?')}"
        if r.get("line_end") and r["line_end"] != r.get("line_start"):
            lines += f"-{r['line_end']}"
        print(f"\n[{r['severity'].upper()}] {lines} — {r['category']}")
        print(f"  {r['comment']}")
        if r.get("suggestion"):
            print(f"  Fix: {r['suggestion']}")


if __name__ == "__main__":
    try:
        httpx.get(f"{BASE_URL}/health", timeout=5).raise_for_status()
        print("Server is up.\n")
    except Exception:
        print(f"Server not reachable at {BASE_URL}. Start it with: python start_server.py")
        sys.exit(1)

    t_start = time.time()
    job_id = submit_review(DIFF, file_path="qwen3-upgrade (requirements/config/model/schemas/cache/main/tests)")
    result = poll_result(job_id)
    elapsed = time.time() - t_start
    print_results(result)
    print(f"\nTotal time (submit → result): {elapsed:.1f}s")
