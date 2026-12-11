import json
import logging
import sqlite3
from datetime import date
from pathlib import Path

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.parsers import parse_claim_status, parse_eligibility
from app.security import PhiFilter, decrypt, mask_phi

FIXTURES = Path(__file__).parent / "fixtures"  # saved sandbox responses, patient data replaced

PATIENT = {
    "payer_id": "BCBSF",
    "provider_npi": "1234567893",
    "member_id": "W123456789",
    "first_name": "JOHN",
    "last_name": "DOE",
    "birth_date": "1980-01-31",
}


def test_parse_saved_responses():
    coverage = parse_eligibility(json.loads((FIXTURES / "coverage_detail.json").read_text()))
    assert coverage == {
        "payer": "BCBSF",
        "coverage_active": True,
        "plan_status": "Active - Services Capitated",
        "plan_start": date(2009, 8, 1),
        "plan_end": None,
    }

    claim = parse_claim_status(json.loads((FIXTURES / "claim_status_detail.json").read_text()))
    assert claim["payer"] == "FLORIDA BLUE"
    assert claim["status"] == "Business Application Currently Not Available"


def test_log_filter_masks_phi():
    line = mask_phi('memberId=W123456789 {"lastName": "DOE", "birthDate": "1980-01-31"} dob 01/31/1980')
    for phi in ("W123456789", "DOE", "1980-01-31", "01/31/1980"):
        assert phi not in line

    record = logging.LogRecord("app", logging.INFO, "", 0, "memberId=%s", ("W123456789",), None)
    PhiFilter().filter(record)
    assert record.getMessage() == "memberId=***"


@pytest.mark.parametrize(
    ("failure", "expected_status"),
    [
        (httpx.Response(503), 502),  # Availity failed
        (httpx.ReadTimeout("timed out"), 504),  # Availity did not respond
        (httpx.Response(400, json={"errors": [{"field": "memberId", "errorMessage": "Invalid"}]}), 422),  # bad data
    ],
)
def test_failed_transaction_is_reported_and_saved_encrypted(failure, expected_status):
    with respx.mock:
        respx.post("https://availity.test/token").respond(200, json={"access_token": "t", "expires_in": 300})
        respx.post("https://availity.test/v1/coverages").mock(side_effect=[failure])
        with TestClient(app) as client:  # runs the app's startup, which creates the table
            response = client.post("/eligibility", json=PATIENT)

    assert response.status_code == expected_status
    assert "W123456789" not in response.text and "DOE" not in response.text

    with sqlite3.connect(settings.db_path) as conn:
        success, run_by, member_id = conn.execute(
            "SELECT success, run_by, member_id_enc FROM transactions WHERE id = ?",
            (response.json()["detail"]["transaction_id"],),
        ).fetchone()
    assert success == 0 and run_by == "pytest"
    assert member_id != b"W123456789" and decrypt(member_id) == "W123456789"  # stored encrypted
