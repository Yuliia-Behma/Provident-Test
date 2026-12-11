import os
import tempfile

from cryptography.fernet import Fernet

os.environ.update(
    AVAILITY_CLIENT_ID="test-client",
    AVAILITY_CLIENT_SECRET="test-secret",
    AVAILITY_TOKEN_URL="https://availity.test/token",
    AVAILITY_BASE_URL="https://availity.test/v1",
    PHI_ENCRYPTION_KEY=Fernet.generate_key().decode(),
    APP_USERNAME="pytest",
    DB_PATH=os.path.join(tempfile.mkdtemp(), "test.db"),
)
