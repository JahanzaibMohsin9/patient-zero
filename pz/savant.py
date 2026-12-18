"""Savant client: one function, retries, and a record of every request and response."""

import hashlib
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
MODEL = "subq-savant-1.4"
URL = "https://api.subq.ai/v1/chat/completions"

# Start tier: 10 concurrent requests, 5M concurrent input tokens. Stay under both.
_LOCK = threading.Condition()
_IN_FLIGHT = {"tokens": 0, "requests": 0}
MAX_TOKENS_IN_FLIGHT = int(os.getenv("PZ_MAX_INFLIGHT", 4_200_000))
MAX_REQUESTS = 8


def key():
    return os.getenv("SUBQ_API_KEY") or dotenv_values(ROOT / ".env").get("SUBQ_API_KEY")


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def _acquire(est):
    est = min(est, MAX_TOKENS_IN_FLIGHT)
    with _LOCK:
        while _IN_FLIGHT["requests"] >= MAX_REQUESTS or _IN_FLIGHT["tokens"] + est > MAX_TOKENS_IN_FLIGHT:
            _LOCK.wait()
        _IN_FLIGHT["requests"] += 1
        _IN_FLIGHT["tokens"] += est
    return est


def _release(est):
    with _LOCK:
        _IN_FLIGHT["requests"] -= 1
        _IN_FLIGHT["tokens"] -= est
        _LOCK.notify_all()


def call(body, est_tokens, effort="high", max_tokens=48000, timeout=1800):
    request = dict(body, model=MODEL, max_tokens=max_tokens, reasoning_effort=effort)
    held = _acquire(int(est_tokens * 1.15) + 2000)
    started = datetime.now(timezone.utc).isoformat()
    t0 = time.monotonic()
    try:
        last = None
        failures = 0
        for attempt in range(60):
            try:
                resp = httpx.post(URL, headers={"Authorization": f"Bearer {key()}"}, json=request, timeout=timeout)
            except httpx.HTTPError as e:
                last = f"network: {e}"
                failures += 1
                if failures >= 3:
                    break
                time.sleep(10 * failures)
                continue
            if resp.status_code == 429:
                # shared organisation limits: wait our turn rather than give up
                last = f"HTTP 429: {resp.text[:300]}"
                time.sleep(max(float(resp.headers.get("retry-after", 0) or 0), 20))
                continue
            if resp.status_code in (500, 502, 503, 504):
                last = f"HTTP {resp.status_code}: {resp.text[:300]}"
                failures += 1
                if failures >= 4:
                    break
                time.sleep(15 * failures)
                continue
            if not resp.is_success:
                return None, dict(error=f"HTTP {resp.status_code}: {resp.text[:500]}", started=started)
            raw = resp.json()
            choice = raw["choices"][0]
            usage = raw.get("usage", {})
            return choice["message"].get("content"), dict(
                model=raw.get("model", MODEL),
                started=started,
                seconds=round(time.monotonic() - t0, 1),
                prompt_tokens=usage.get("prompt_tokens"),
                completion_tokens=usage.get("completion_tokens"),
                reasoning_tokens=(usage.get("completion_tokens_details") or {}).get("reasoning_tokens"),
                finish_reason=choice.get("finish_reason"),
                effort=effort,
                attempts=attempt + 1,
                request_sha256=digest(request),
            )
        return None, dict(error=last, started=started)
    finally:
        _release(held)
