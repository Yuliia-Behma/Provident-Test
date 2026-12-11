from datetime import date
from enum import StrEnum

from pydantic import BaseModel, Field


class CoveragesScenario(StrEnum):
    """Availity demo scenarios, documented only for Coverages. The status is what Availity returns."""

    COMPLETE = "Coverages-Complete-i"  # 200, coverage retrieved
    PAYER_ERROR_1 = "Coverages-PayerError1-i"  # 200, health plan: provider ineligible for inquiries
    PAYER_ERROR_2 = "Coverages-PayerError2-i"  # 200, health plan: invalid subscriber name
    IN_PROGRESS = "Coverages-InProgress-i"  # 202, still being retrieved
    RETRYING = "Coverages-Retrying-i"  # 202, health plan did not respond, retrying
    REQUEST_ERROR_1 = "Coverages-RequestError1-i"  # 400, failed Availity input validation
    REQUEST_ERROR_2 = "Coverages-RequestError2-i"  # 400, failed Availity input validation


class Patient(BaseModel):
    payer_id: str = Field(examples=["BCBSF"])
    provider_npi: str = Field(examples=["1234567893"])
    member_id: str = Field(examples=["TEST123456"])
    first_name: str = Field(examples=["TESTFIRST"])
    last_name: str = Field(examples=["TESTLAST"])
    birth_date: date = Field(examples=["1980-01-01"])


class EligibilityRequest(Patient):
    service_type: str = Field(default="30", description="X12 service type, 30 = health benefit plan coverage")


class ClaimStatusRequest(Patient):
    from_date: date = Field(examples=["2026-11-01"])
    to_date: date | None = Field(default=None, examples=["2026-11-30"])
