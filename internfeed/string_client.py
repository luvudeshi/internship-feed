"""Thin client for String Web Access POST /v1/fetch, with a request counter and a disk cache.

Every network read in this project goes through `StringClient.fetch`. Responses are cached
under cache/ keyed by (method, url, body), so a re-run with --cache costs zero requests and
the cached files double as test fixtures.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Optional

import requests

API = "https://request.usestring.ai/v1/fetch"
ROOT = Path(__file__).resolve().parent.parent


def load_env(path: Path = ROOT / ".env") -> None:
    """Load KEY=VALUE lines from .env into os.environ (without overriding existing vars)."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


class FetchError(RuntimeError):
    pass


class StringClient:
    def __init__(self, cache_dir: Path = ROOT / "cache", use_cache: bool = True,
                 max_requests: int = 150):
        load_env()
        self.key = os.environ.get("STRING_API_KEY")
        self.cache_dir = cache_dir
        self.use_cache = use_cache
        self.max_requests = max_requests
        self.requests_made = 0   # live String calls this run
        self.cache_hits = 0
        self.billed: dict[str, int] = {}

    def _cache_path(self, method: str, url: str, body: Any) -> Path:
        h = hashlib.sha256(json.dumps([method, url, body], sort_keys=True).encode()).hexdigest()[:20]
        return self.cache_dir / f"{h}.json"

    def fetch(self, url: str, method: str = "GET", body: Any = None,
              headers: Optional[dict] = None) -> dict:
        """Return String's JSON envelope: {statusCode, headers, data, finalUrl}."""
        path = self._cache_path(method, url, body)
        if self.use_cache and path.exists():
            self.cache_hits += 1
            return json.loads(path.read_text())["response"]
        if self.requests_made >= self.max_requests:
            raise FetchError(f"request budget of {self.max_requests} reached")

        payload: dict[str, Any] = {"url": url}
        if method != "GET":
            payload["method"] = method
        if body is not None:
            payload["body"] = body
        if headers:
            payload["headers"] = headers
        h = {"Content-Type": "application/json"}
        if self.key:
            h["Authorization"] = f"Bearer {self.key}"

        for attempt in range(3):
            self.requests_made += 1
            r = requests.post(API, json=payload, headers=h, timeout=120)
            billed = r.headers.get("x-billed-request-type")
            if billed:
                self.billed[billed] = self.billed.get(billed, 0) + 1
            if r.status_code in (429, 502, 503, 504) and attempt < 2:
                time.sleep(int(r.headers.get("Retry-After", "3")))
                continue
            break
        if r.status_code != 200:
            raise FetchError(f"String {r.status_code} for {method} {url}: {r.text[:300]}")
        env = r.json()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"request": payload, "response": env}))
        return env

    def fetch_json(self, url: str, **kw) -> Any:
        env = self.fetch(url, **kw)
        status = env.get("statusCode")
        if status and status >= 400:
            raise FetchError(f"destination returned {status} for {url}")
        data = env.get("data")
        if isinstance(data, (dict, list)):
            return data
        return json.loads(data)
