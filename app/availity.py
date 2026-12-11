import time

import httpx

from app.config import Settings

# Availity transaction statusCode values.
COMPLETE = {"3", "4"}  # "Complete (Invalid Response)": some values may be missing, "Complete"
IN_PROGRESS = {"0", "R1"}  # "In Progress", "Communication Error, Retrying"
REQUEST_ERROR = "19"  # the health plan rejected the request data
POLL_ATTEMPTS = 5
POLL_DELAY_SECONDS = 1.0
TOKEN_EXPIRY_MARGIN_SECONDS = 60


class AvailityError(Exception):
    """A failed Availity call. The message never contains PHI.

    timeout: Availity did not answer in time or the result is still in progress.
    rejected: Availity or the health plan rejected the request data; the caller can correct it and resend.
    """

    def __init__(
        self,
        message: str,
        http_status: int | None = None,
        raw_response: str | None = None,
        timeout: bool = False,
        rejected: bool = False,
    ) -> None:
        super().__init__(message)
        self.http_status = http_status
        self.raw_response = raw_response
        self.timeout = timeout
        self.rejected = rejected


class AvailityClient:
    """One client per app: it keeps the OAuth2 token and reuses connections to Availity."""

    def __init__(self, settings: Settings) -> None:
        self._base_url = settings.availity_base_url
        self._token_url = settings.availity_token_url
        self._client_id = settings.availity_client_id.get_secret_value()
        self._client_secret = settings.availity_client_secret.get_secret_value()
        self._scope = settings.availity_scope
        self._http = httpx.Client(timeout=settings.http_timeout_seconds)
        self._token: str | None = None
        self._token_expires_at = 0.0

    def close(self) -> None:
        self._http.close()

    def check_eligibility(self, form: dict[str, str], scenario_id: str | None) -> httpx.Response:
        return self._search_and_fetch("coverages", "coverages", form, scenario_id)

    def check_claim_status(self, form: dict[str, str]) -> httpx.Response:
        # Claim Statuses takes its search as POST with a GET override, so PHI stays out of the URL.
        # The Claim Statuses demo documents no mock scenarios, so no scenario header is sent.
        return self._search_and_fetch(
            "claim-statuses", "claimStatuses", form, None, extra_headers={"X-HTTP-Method-Override": "GET"}
        )

    def get_token(self) -> str:
        """Client credentials flow. The token is reused until a minute before it expires."""
        if self._token and time.monotonic() < self._token_expires_at:
            return self._token
        response = self._request(
            "POST",
            self._token_url,
            "token request",
            data={
                "grant_type": "client_credentials",
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "scope": self._scope,
            },
        )
        payload = response.json()
        self._token = payload["access_token"]
        self._token_expires_at = time.monotonic() + int(payload.get("expires_in", 300)) - TOKEN_EXPIRY_MARGIN_SECONDS
        return self._token

    def _search_and_fetch(
        self,
        resource: str,
        list_key: str,
        form: dict[str, str],
        scenario_id: str | None,
        extra_headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        """POST /{resource} starts the inquiry and returns its id; GET /{resource}/{id} returns the result."""
        headers = {"Authorization": f"Bearer {self.get_token()}", "Accept": "application/json"}
        if scenario_id:
            headers["X-Api-Mock-Scenario-ID"] = scenario_id
        url = f"{self._base_url}/{resource}"

        found = self._request(
            "POST", url, f"{resource} request", rejects_input=True, headers=headers | (extra_headers or {}), data=form
        )
        # The demo API returns a list under list_key; the Coverages docs describe the object itself.
        found_body = found.json()
        result_id = (found_body.get(list_key) or [found_body])[0].get("id")
        if not result_id:
            raise AvailityError(f"Availity returned no {resource} result", found.status_code, found.text)

        for attempt in range(POLL_ATTEMPTS):
            if attempt:
                time.sleep(POLL_DELAY_SECONDS)
            result = self._request(
                "GET", f"{url}/{result_id}", f"{resource} result", rejects_input=True, headers=headers
            )
            body = result.json()
            code = str(body.get("statusCode"))
            if result.status_code == 202 or code in IN_PROGRESS:
                continue  # still being processed, ask again
            if code in COMPLETE:
                return result
            # HTTP 200 can still be a health plan rejection, e.g. statusCode "19" (Request Error).
            reasons = "; ".join(m.get("errorMessage", "") for m in body.get("validationMessages") or [])
            message = f"Health plan returned '{body.get('status')}'" + (f": {reasons}" if reasons else "")
            raise AvailityError(message, result.status_code, result.text, rejected=code == REQUEST_ERROR)

        message = f"Availity {resource} result still in progress after {POLL_ATTEMPTS} attempts"
        raise AvailityError(message, result.status_code, result.text, timeout=True)

    def _request(self, method: str, url: str, what: str, *, rejects_input: bool = False, **kwargs) -> httpx.Response:
        """One HTTP call; timeouts, network errors and 4xx/5xx become AvailityError.

        `what` names the call in error messages instead of the URL. With `rejects_input`, an HTTP 400 means
        Availity rejected the request data; for the token call it means wrong credentials, our own problem.
        """
        try:
            response = self._http.request(method, url, **kwargs)
        except httpx.TimeoutException as exc:
            raise AvailityError(f"Availity did not respond in time ({what})", timeout=True) from exc
        except httpx.HTTPError as exc:
            raise AvailityError(f"Could not reach Availity ({what}: {type(exc).__name__})") from exc

        if response.status_code < 400:
            return response
        rejected = rejects_input and response.status_code == 400
        message = "Availity rejected the request data" if rejected else f"Availity {what} failed"
        message += f" (HTTP {response.status_code})"
        if reason := _error_reason(response):
            message += f": {reason}"
        raise AvailityError(message, response.status_code, response.text, rejected=rejected)


def _error_reason(response: httpx.Response) -> str:
    """Availity's per-field errors (fixed rules, not the submitted values), else its general message."""
    try:
        body = response.json()
    except ValueError:
        return ""
    if not isinstance(body, dict):
        return ""
    # "field - message": with "field: message" the log filter would mask the message as a value.
    errors = [f"{e.get('field')} - {e['errorMessage']}" for e in body.get("errors") or [] if e.get("errorMessage")]
    return "; ".join(errors) or body.get("developerMessage") or body.get("userMessage") or ""
