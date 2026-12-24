"""Offline tests: client paging/retries/errors, parsing, units, validation, output bundle."""

import numpy as np
import pytest

import alarm_bundle
import flatten
import vitals
from fhir_client import FhirClient, FhirServerError

BASE = "https://fhir.example.org/baseR4"


def page(ids, next_url=None):
    bundle = {"resourceType": "Bundle", "type": "searchset",
              "entry": [{"resource": {"resourceType": "Patient", "id": i}} for i in ids]}
    if next_url:
        bundle["link"] = [{"relation": "next", "url": next_url}]
    return bundle


def client(session):
    return FhirClient(BASE, min_interval_s=0, backoff_s=0, session=session)


# ---------------------------------------------------------------- client
def test_pagination_follows_next_links(fake_session_factory):
    session = fake_session_factory([(200, page(["a", "b"], f"{BASE}?_getpages=x&p=2")),
                                    (200, page(["c"]))])
    resources = client(session).search("Patient", {"_count": 2})
    assert [r["id"] for r in resources] == ["a", "b", "c"]
    assert session.calls[0][1] == {"_count": 2} and session.calls[1][1] is None


def test_pagination_respects_max_pages(fake_session_factory):
    session = fake_session_factory([(200, page(["a"], f"{BASE}?p=2")), (200, page(["b"], f"{BASE}?p=3"))])
    assert len(client(session).search("Patient", max_pages=1)) == 1


def test_off_host_next_link_is_refused(fake_session_factory):
    session = fake_session_factory([(200, page(["a"], "https://evil.example.com/next"))])
    with pytest.raises(FhirServerError, match="off-host"):
        client(session).search("Patient")


def test_retry_on_503_then_success(fake_session_factory):
    session = fake_session_factory([(503, None), (200, page(["a"]))])
    c = client(session)
    assert [r["id"] for r in c.search("Patient")] == ["a"]
    assert c.requests_made == 2


def test_operation_outcome_error_is_raised_with_diagnostics(fake_session_factory):
    outcome = {"resourceType": "OperationOutcome",
               "issue": [{"severity": "error", "code": "invalid",
                          "diagnostics": "Unknown search parameter 'foo'"}]}
    session = fake_session_factory([(400, outcome)])
    with pytest.raises(FhirServerError, match="Unknown search parameter") as err:
        client(session).search("Observation", {"foo": "bar"})
    assert err.value.status == 400 and err.value.outcome == outcome


# ---------------------------------------------------------------- parsing
def test_parse_sample_bundle(sample_bundle):
    resources = [e["resource"] for e in sample_bundle["entry"]]
    tables = flatten.flatten(resources)
    obs, pats = tables["observations"], tables["patients"]
    assert set(obs.loc[obs["panel_code"] == "85354-9", "loinc_code"]) == {"8480-6", "8462-4"}
    assert obs.loc[obs["observation_id"] == "bad1", "parse_issue"].item() == "no valueQuantity"
    assert "name" not in pats.columns and pats["patient_id"].tolist() == ["p1"]


def test_validation_flags_fhir_rule_violations(sample_bundle):
    validation = flatten.flatten([e["resource"] for e in sample_bundle["entry"]])["validation"]
    bad = validation.set_index("id").loc["bad1"]
    assert bad["valid"] == False  # noqa: E712  missing status + dateTime without timezone
    assert validation.set_index("id").loc["hr1", "valid"] == True  # noqa: E712


# ---------------------------------------------------------------- units
@pytest.mark.parametrize("raw, expected", [("mmHg", "mm[Hg]"), ("beats/min", "/min"),
                                           ("degF", "[degF]"), ("INVALID-UNIT", None)])
def test_canonical_unit(raw, expected):
    assert vitals.canonical_unit(raw) == expected


def test_unit_normalisation_converts_fahrenheit(sample_bundle):
    obs = flatten.flatten([e["resource"] for e in sample_bundle["entry"]])["observations"]
    norm = vitals.normalise(obs, "2025-01-01T00:00:00+00:00").set_index("observation_id")
    assert norm.loc["t1", "value_norm"] == pytest.approx(37.0, abs=0.01)
    assert norm.loc["t1", "conversion"] == "converted [degF]->Cel"
    assert not norm["implausible"].any()


# ---------------------------------------------------------------- output bundle
def test_alarm_rule_assigns_priorities():
    hr = np.array([80, 125, 126, 80, 145, 150, 80, 130, 80], dtype=float)
    priorities = [(a.minute, a.priority) for a in alarm_bundle.detect_alarms(hr)]
    assert priorities == [(1, "moderate"), (4, "high"), (7, "low")]


def test_generated_bundle_is_valid_and_self_contained():
    alarms = alarm_bundle.detect_alarms(alarm_bundle.simulate_heart_rate())
    bundle = alarm_bundle.build_bundle(alarms)
    assert alarm_bundle.validate_bundle(bundle) == []          # no unresolved references
    issues = [e["resource"] for e in bundle["entry"] if e["resource"]["resourceType"] == "DetectedIssue"]
    assert {i["severity"] for i in issues} == {"high", "moderate", "low"}
    assert all(e["resource"]["meta"]["security"][0]["code"] == "HTEST" for e in bundle["entry"])
    assert bundle == alarm_bundle.build_bundle(alarms)          # deterministic (seeded, uuid5)


# ---------------------------------------------------------------- round-trip helpers
def test_relative_ref_strips_history_and_base():
    import roundtrip
    assert roundtrip.relative_ref("Patient/12/_history/1") == "Patient/12"
    assert roundtrip.relative_ref(f"{BASE}/Observation/7/_history/3") == "Observation/7"


def test_transaction_rejects_non_transaction_bundle(fake_session_factory):
    with pytest.raises(ValueError, match="transaction"):
        client(fake_session_factory([])).transaction({"resourceType": "Bundle", "type": "collection"})


# --- what "valid" covers, and what the committed artefacts actually are ---
import json as _json
from pathlib import Path as _Path

ROOT = _Path(__file__).resolve().parents[1]

def test_validation_record_says_what_was_not_checked():
    bundle = _json.loads((ROOT / "output" / "simulated_alarm_bundle.json").read_text())
    record = alarm_bundle.validation_record(bundle)
    assert "fhir.resources R4B" in record["method"]
    assert record["not_checked"] == [
        "official HL7 FHIR Validator",
        "US Core or any other profile",
        "terminology bindings against a server",
    ], "the record names the checks this project does not run"


def test_committed_bundle_validates_once_the_added_key_is_removed():
    raw = _json.loads((ROOT / "output" / "simulated_alarm_bundle.json").read_text())
    assert "retrieved_at" in raw, (
        "the committed file carries a retrieved_at stamp added after the run; "
        "if it is gone, the README section about it should go too")
    assert alarm_bundle.validation_record(raw)["structurally_valid_r4b"] is False, (
        "FHIR forbids extra top-level keys, so the file as committed does not validate")
    raw.pop("retrieved_at")
    clean = alarm_bundle.validation_record(raw)
    assert clean["structurally_valid_r4b"] is True
    assert clean["unresolved_references"] == 0, (
        "the bundle the pipeline builds is valid; only the stamp on the file is not")


def test_summary_no_longer_asserts_validity_as_a_constant():
    source = (ROOT / "src" / "run_all.py").read_text()
    assert '"bundle_valid_r4b": True' not in source, (
        "validity is recorded from a check, not written as a literal")
    assert "validation_record(bundle)" in source


def test_readme_does_not_claim_official_validation():
    text = (ROOT / "README.md").read_text()
    assert "official HL7 FHIR Validator" in text, "the README says which validator is not run"
    assert "Not in this repository" in text, (
        "the HbA1c cohort analysis has no code, data or output here and the README says so")
    assert not list(ROOT.glob("**/*hba1c*")), "no HbA1c artefact has appeared without the README changing"
