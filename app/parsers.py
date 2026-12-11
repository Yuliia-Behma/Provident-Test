from datetime import date

# X12 EB01 codes 1-5 mean active coverage, 6-8 inactive.
ACTIVE_PLAN_CODES = {"1", "2", "3", "4", "5"}


def _date(value: str | None) -> date | None:
    """Availity sends '2009-08-01' or '2009-08-01T04:00:00.000+0000'."""
    return date.fromisoformat(value[:10]) if value else None


def _payer(body: dict) -> str | None:
    payer = body.get("payer") or {}
    return payer.get("name") or payer.get("payerId") or payer.get("id")


def parse_eligibility(body: dict) -> dict:
    plan = (body.get("plans") or [{}])[0]
    code = plan.get("statusCode")
    return {
        "payer": _payer(body),
        "coverage_active": code in ACTIVE_PLAN_CODES if code else None,
        "plan_status": plan.get("status"),
        "plan_start": _date(plan.get("planStartDate")),
        "plan_end": _date(plan.get("planEndDate")),
    }


def parse_claim_status(body: dict) -> dict:
    claim = (body.get("claimStatuses") or [{}])[0]
    detail = (claim.get("statusDetails") or [{}])[0]
    return {
        "payer": _payer(body),
        "category": detail.get("category"),
        "category_code": detail.get("categoryCode"),
        "status": detail.get("status"),
        "status_code": detail.get("statusCode"),
        "effective_date": _date(detail.get("effectiveDate")),
    }
