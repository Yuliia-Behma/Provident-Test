from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    availity_client_id: SecretStr
    availity_client_secret: SecretStr
    availity_token_url: str = "https://api.availity.com/availity/v1/token"
    availity_base_url: str = "https://api.availity.com/v1"
    availity_scope: str = "hipaa"
    phi_encryption_key: SecretStr
    app_username: str = "unknown"
    db_path: str = "transactions.db"
    http_timeout_seconds: float = 15.0


settings = Settings()
