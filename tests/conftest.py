"""Make src/ importable and provide shared offline fixtures."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


@pytest.fixture
def sample_bundle() -> dict:
    return json.loads((ROOT / "tests" / "fixtures" / "sample_searchset.json").read_text())


class FakeResponse:
    def __init__(self, status: int, body: dict | None):
        self.status_code, self._body = status, body
        self.text = json.dumps(body) if body is not None else ""

    def json(self):
        if self._body is None:
            raise ValueError("no JSON")
        return self._body


class FakeSession:
    """Returns queued (status, body) responses and records requested URLs."""

    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        status, body = self.responses.pop(0)
        return FakeResponse(status, body)


@pytest.fixture
def fake_session_factory():
    return FakeSession
