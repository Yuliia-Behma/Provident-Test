import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app import db
from app.availity import AvailityClient, AvailityError
from app.config import settings
from app.models import ClaimStatusRequest, CoveragesScenario, EligibilityRequest, Patient
from app.parsers import parse_claim_status, parse_eligibility
from app.security import setup_logging

logger = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    setup_logging()
    db.init_db()
    app.state.availity = AvailityClient(settings)
    try:
        yield
    finally:
        app.state.availity.close()


app = FastAPI(title="Provident Test", lifespan=lifespan)


def get_availity(request: Request) -> AvailityClient:
    return request.app.state.availity


Availity = Annotated[AvailityClient, Depends(get_availity)]
ScenarioHeader = Annotated[CoveragesScenario | None, Header(alias="X-Api-Mock-Scenario-ID")]

# Every failed transaction is still saved; the error body is {"detail": {"message", "transaction_id"}}.
ERRORS = {
    422: {"description": "Invalid request data, or Availity / the health plan rejected it"},
    502: {"description": "Availity failed or could not be reached"},
    504: {"description": "Availity timed out, or the result was still in progress"},
}


def run_transaction(tx_type: str, req: Patient, call: Callable[[], httpx.Response]) -> tuple[int, dict]:
    """Call Availity and save the transaction, whether it succeeds or fails."""
    patient = {"patient_name": f"{req.first_name} {req.last_name}", "member_id": req.member_id}
    try:
        response = call()
    except AvailityError as err:
        tx_id = db.save_transaction(
            tx_type,
            **patient,
            http_status=err.http_status,
            success=False,
            error_message=str(err),
            raw_response=err.raw_response,
        )
        logger.warning("%s transaction %s failed: %s", tx_type, tx_id, err)
        status = 504 if err.timeout else 422 if err.rejected else 502
        raise HTTPException(status, {"message": str(err), "transaction_id": tx_id}) from err

    tx_id = db.save_transaction(
        tx_type, **patient, http_status=response.status_code, success=True, raw_response=response.text
    )
    logger.info("%s transaction %s succeeded", tx_type, tx_id)
    return tx_id, response.json()


@app.post("/eligibility", responses=ERRORS)
def eligibility(req: EligibilityRequest, availity: Availity, scenario: ScenarioHeader = None) -> dict:
    """Send a 270 and summarise the 271: payer, coverage active or not, plan dates."""
    form = {
        "payerId": req.payer_id,
        "providerNpi": req.provider_npi,
        "memberId": req.member_id,
        "patientFirstName": req.first_name,
        "patientLastName": req.last_name,
        "patientBirthDate": req.birth_date.isoformat(),
        "serviceType": req.service_type,
    }
    tx_id, body = run_transaction("270/271", req, lambda: availity.check_eligibility(form, scenario))
    return {"transaction_id": tx_id, **parse_eligibility(body)}


@app.post("/claim-status", responses=ERRORS)
def claim_status(req: ClaimStatusRequest, availity: Availity) -> dict:
    """Send a 276 and summarise the 277: the claim's status."""
    form = {
        "payer.id": req.payer_id,
        "providers.npi": req.provider_npi,
        "subscriber.memberId": req.member_id,
        "patient.firstName": req.first_name,
        "patient.lastName": req.last_name,
        "patient.birthDate": req.birth_date.isoformat(),
        "fromDate": req.from_date.isoformat(),
    }
    if req.to_date:
        form["toDate"] = req.to_date.isoformat()
    tx_id, body = run_transaction("276/277", req, lambda: availity.check_claim_status(form))
    return {"transaction_id": tx_id, **parse_claim_status(body)}


@app.exception_handler(RequestValidationError)
def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    # FastAPI's default 422 echoes submitted values back, and those may be PHI.
    errors = [{"field": ".".join(map(str, e["loc"])), "error": e["msg"]} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})
