"""Test helpers: a fake String client that serves saved String responses from tests/fixtures/."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FIXTURES = Path(__file__).resolve().parent / "fixtures"


class FakeClient:
    """Mirrors StringClient.fetch / fetch_json, but answers from saved envelopes. No network."""

    def __init__(self):
        self.envelopes = {}
        for f in FIXTURES.glob("*.json"):
            e = json.loads(f.read_text())
            req = e["request"]
            self.envelopes[(req.get("method", "GET"), req["url"])] = e["response"]
        self.calls = []

    def fetch(self, url, method="GET", body=None, headers=None):
        self.calls.append((method, url, body))
        key = (method, url)
        if key not in self.envelopes:
            raise KeyError(f"no fixture for {method} {url}")
        return self.envelopes[key]

    def fetch_json(self, url, **kw):
        env = self.fetch(url, **kw)
        data = env.get("data")
        return data if isinstance(data, (dict, list)) else json.loads(data)


@pytest.fixture
def client():
    return FakeClient()
