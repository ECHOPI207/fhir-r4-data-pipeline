"""Minimal, polite HL7 FHIR R4 REST client (search + paging).

Features
- search(resource_type, params) for Patient, Encounter, Observation, ...
- follows Bundle paging via link[relation=next] (same host only, max_pages cap)
- polite rate limiting (minimum interval between requests)
- timeouts, retry with exponential backoff on 429/5xx and connection errors
- turns OperationOutcome error responses into FhirServerError with diagnostics
- collects OperationOutcome *warnings* returned inside search bundles

The HTTP session is injectable so the client can be unit-tested offline.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Iterator
from urllib.parse import urlparse

import requests

LOG = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://hapi.fhir.org/baseR4"
FHIR_JSON = "application/fhir+json"
RETRY_STATUS = {429, 500, 502, 503, 504}


class FhirServerError(RuntimeError):
    """Raised when the server answers with an error (often an OperationOutcome)."""

    def __init__(self, status: int, message: str, outcome: dict | None = None):
        super().__init__(f"HTTP {status}: {message}")
        self.status = status
        self.outcome = outcome


def outcome_message(outcome: dict) -> str:
    """Join severity + diagnostics of every OperationOutcome.issue."""
    parts = []
    for issue in outcome.get("issue", []):
        text = issue.get("diagnostics") or issue.get("details", {}).get("text") or issue.get("code")
        parts.append(f"{issue.get('severity', '?')}: {text}")
    return "; ".join(parts) or "OperationOutcome without issues"


@dataclass
class FhirClient:
    """Search a FHIR server politely and page through the results."""

    base_url: str = DEFAULT_BASE_URL
    timeout_s: float = 30.0
    min_interval_s: float = 0.5          # politeness: at most ~2 requests/second
    max_retries: int = 4
    backoff_s: float = 1.0               # 1, 2, 4, 8 seconds
    session: Any = None
    warnings: list[str] = field(default_factory=list)
    requests_made: int = 0
    _last_request: float = 0.0

    def __post_init__(self) -> None:
        self.base_url = self.base_url.rstrip("/")
        if self.session is None:
            self.session = requests.Session()
            self.session.headers.update({"Accept": FHIR_JSON,
                                         "User-Agent": "fhir-portfolio-pipeline/1.0 (educational)"})

    # ---------------------------------------------------------------- HTTP
    def _throttle(self) -> None:
        wait = self.min_interval_s - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()

    def _get_json(self, url: str, params: dict | None = None) -> dict:
        """GET with throttling, retries and OperationOutcome-aware errors."""
        for attempt in range(self.max_retries + 1):
            self._throttle()
            try:
                self.requests_made += 1
                resp = self.session.get(url, params=params, timeout=self.timeout_s)
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt == self.max_retries:
                    raise FhirServerError(0, f"network error after retries: {exc}") from exc
                self._sleep_backoff(attempt, f"network error: {exc}")
                continue
            if resp.status_code in RETRY_STATUS and attempt < self.max_retries:
                self._sleep_backoff(attempt, f"HTTP {resp.status_code}")
                continue
            return self._parse(resp)
        raise FhirServerError(0, "retries exhausted")  # pragma: no cover

    def _sleep_backoff(self, attempt: int, reason: str) -> None:
        delay = self.backoff_s * 2 ** attempt
        LOG.warning("retry %d in %.1fs (%s)", attempt + 1, delay, reason)
        time.sleep(delay)

    @staticmethod
    def _parse(resp: Any) -> dict:
        try:
            body = resp.json()
        except ValueError:
            body = None
        if resp.status_code >= 400:
            if isinstance(body, dict) and body.get("resourceType") == "OperationOutcome":
                raise FhirServerError(resp.status_code, outcome_message(body), body)
            raise FhirServerError(resp.status_code, str(resp.text)[:200])
        if not isinstance(body, dict):
            raise FhirServerError(resp.status_code, "response is not a JSON object")
        return body

    # -------------------------------------------------------------- search
    def iter_pages(self, resource_type: str, params: dict | None = None,
                   max_pages: int = 5) -> Iterator[dict]:
        """Yield searchset Bundles, following link[relation=next] up to max_pages."""
        url: str | None = f"{self.base_url}/{resource_type}"
        query = dict(params or {})
        base_host = urlparse(self.base_url).netloc
        for _ in range(max_pages):
            bundle = self._get_json(url, query)
            if bundle.get("resourceType") != "Bundle":
                raise FhirServerError(200, f"expected Bundle, got {bundle.get('resourceType')}")
            self._collect_warnings(bundle)
            yield bundle
            url = next_link(bundle)
            query = None                       # the next link already carries the query
            if url is None:
                return
            if urlparse(url).netloc != base_host:
                raise FhirServerError(200, f"refusing to follow off-host next link: {url}")

    def search(self, resource_type: str, params: dict | None = None,
               max_pages: int = 5) -> list[dict]:
        """Return every resource from all pages (search.mode 'match' and 'include')."""
        resources = []
        for bundle in self.iter_pages(resource_type, params, max_pages):
            for entry in bundle.get("entry", []):
                res = entry.get("resource")
                if res and res.get("resourceType") != "OperationOutcome":
                    resources.append(res)
        return resources

    def read(self, reference: str) -> dict:
        """GET a single resource by relative reference, e.g. 'Patient/123'."""
        return self._get_json(f"{self.base_url}/{reference}")

    def transaction(self, bundle: dict) -> dict:
        """POST a transaction Bundle once (no retry: POST is not idempotent)."""
        if bundle.get("type") != "transaction":
            raise ValueError("bundle.type must be 'transaction'")
        self._throttle()
        self.requests_made += 1
        resp = self.session.post(self.base_url, json=bundle, timeout=self.timeout_s,
                                 headers={"Content-Type": FHIR_JSON})
        return self._parse(resp)

    def _collect_warnings(self, bundle: dict) -> None:
        for entry in bundle.get("entry", []):
            res = entry.get("resource", {})
            if res.get("resourceType") == "OperationOutcome":
                self.warnings.append(outcome_message(res))


def next_link(bundle: dict) -> str | None:
    """URL of the Bundle link with relation 'next', if any."""
    for link in bundle.get("link", []):
        if link.get("relation") == "next":
            return link.get("url")
    return None
