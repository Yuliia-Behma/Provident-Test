import logging
import re

from cryptography.fernet import Fernet

from app.config import settings

_fernet = Fernet(settings.phi_encryption_key.get_secret_value())


def encrypt(value: str | None) -> bytes | None:
    return None if value is None else _fernet.encrypt(value.encode())


def decrypt(token: bytes | None) -> str | None:
    return None if token is None else _fernet.decrypt(token).decode()


# Code never logs names, member IDs or birth dates; this filter is the safety net.
_PHI_FIELD = re.compile(
    r"""(?i)\b((?:member_?id|first_?name|last_?name|birth_?date|date_?of_?birth)["']?\s*[:=]\s*["']?)[^"'&,\s}]+"""
)
_DATE = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4})\b")


def mask_phi(text: str) -> str:
    return _DATE.sub("***", _PHI_FIELD.sub(r"\1***", text))


class PhiFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg, record.args = mask_phi(record.getMessage()), None
        if record.exc_info:
            record.exc_text = mask_phi(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        return True


def setup_logging() -> None:
    """Logs of this app (and httpx) go through the PHI filter. uvicorn's own logs are left alone:
    this API never takes PHI in the URL, so its access log cannot contain any."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for handler in logging.getLogger().handlers:
        if not any(isinstance(f, PhiFilter) for f in handler.filters):
            handler.addFilter(PhiFilter())
