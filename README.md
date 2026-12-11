# Availity transactions

A FastAPI app that sends two healthcare transactions to the Availity demo (sandbox) API,
saves them in SQLite with PHI encrypted, and keeps PHI out of logs.

- `POST /eligibility`: 270/271 eligibility inquiry → payer, coverage active or not, plan dates
- `POST /claim-status`: 276/277 claim status inquiry → the claim's status

Tested on Python 3.13, requires Python 3.11+.

## Install and run

```bash
python -m venv .venv                 # Python 3.11+ (Windows: py -3.13 -m venv .venv)
.venv\Scripts\activate               # Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt  # or requirements.txt to run without tests and linting

cp .env.example .env                 # fill in the Availity client ID and secret
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# put the generated key into PHI_ENCRYPTION_KEY in .env

uvicorn app.main:app --reload        # then open http://localhost:8000/docs
pytest
ruff check .                         # lint
ruff format --check .                # formatting
```

## How it works

1. **Token**: OAuth2 client credentials; the token is kept in memory and reused until a minute
   before it expires (the sandbox gives 300 s).
2. **Request**: `POST /coverages` (or `POST /claim-statuses` with `X-HTTP-Method-Override: GET`)
   returns the result's `id`, either in a list (as the demo API does) or as the object itself (as the
   Coverages docs describe); the full result comes from `GET /{resource}/{id}`. Patient data
   goes in the form body, never in the URL.
3. **Polling**: while the result is in progress (HTTP 202, `statusCode` `0` or `R1`) the GET is
   repeated up to 5 times, 1 s apart. Only `statusCode` `4` (Complete) and `3` (Complete, Invalid
   Response: some values may be missing) are a success.
4. **Saving**: every transaction is saved, successful or not. Failures return a clear message
   without PHI and the saved `transaction_id`, with a status documented in `/docs`:
   - `422` when the request data is rejected, so the caller can correct and resend: Availity's
     input validation (HTTP 400; the message lists each field and Availity's rule for it) or a
     health plan rejection (HTTP 200 with `statusCode` `19` and `validationMessages`). Invalid fields
     in our own request are also `422`, before calling Availity.
   - `502` when Availity fails: HTTP 401/403/5xx, wrong client credentials on the token call,
     Availity cannot be reached, an unexpected response or a health plan communication error.

   Error messages name the Availity call (e.g. `coverages request`), never its URL.
   - `504` for a timeout or a result still in progress after polling.

## Sandbox scenarios used

The Availity Extend portal (build.availity.com) was blocked by its Cloudflare protection
(HTTP 403) from every network tried, so the Demo plan was set up on developer.availity.com.
The API (`api.availity.com`) worked, so no mocking was needed.

**Coverages (270/271)**, each run through the app:

| Scenario ID | Availity | App result |
|---|---|---|
| none / `Coverages-Complete-i` | 200, Complete | 200: BCBSF, coverage active, plan start 2009-08-01 |
| `Coverages-PayerError1-i` | 200, Request Error: provider ineligible | 422, saved as failed |
| `Coverages-PayerError2-i` | 200, Request Error: invalid subscriber name | 422, saved as failed |
| `Coverages-InProgress-i` | 202, In Progress | 504 after polling, saved as failed |
| `Coverages-Retrying-i` | 200, Communication Error, Retrying | 504 after polling, saved as failed |
| `Coverages-RequestError1-i`, `-RequestError2-i` | 400, input validation | 422, saved as failed |

**Claim Statuses (276/277)**: the API reference lists no demo scenarios, so the default demo
response was used: FLORIDA BLUE, category A0 (forwarded), status 484.

## HIPAA notes

For real patient data I would add proper user login with roles, so the audit trail shows the actual
person instead of a username from config. I would also keep the encryption key in a secrets manager
instead of `.env` and run everything over HTTPS with encrypted backups.

## Not finished / limitations

- Claim Statuses has no documented demo scenarios, so only its default (successful) demo response
  was tested; its error paths share the Coverages code but were not seen live.
- The sandbox 271 has no plan end date, so `plan_end` is `null`.
- Polling happens inside the HTTP request (up to ~5 s); production would use a background job.
- The summaries read only the first plan of a 271 and the first claim and status of a 277.
- Field names in Availity validation messages are Availity's (`providerNpi`), not this API's
  (`provider_npi`).
- The API has no authentication; `run_by` is a configured username.
