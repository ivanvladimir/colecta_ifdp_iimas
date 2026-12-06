import os
from enum import Enum
from pathlib import Path

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from starlette.config import Config

current_file_dir = os.path.dirname(os.path.realpath(__file__))
env_path = os.path.join(current_file_dir, "..", "..", ".env")
config = Config(env_path)

APP_ROOT = Path(__file__).resolve().parent.parent


class AppSettings:
    APP_NAME: str = "Colecta"
    ROOT_PATH: str | None = None
    APP_DESCRIPTION: str | None = None
    APP_VERSION: str | None = None
    LICENSE_NAME: str | None = None
    CONTACT_NAME: str | None = None
    CONTACT_EMAIL: str | None = None
    FORCE_HTTPS: bool = False


_INSECURE_DEFAULT_SECRET_KEY = "secret-key"


class CryptSettings:
    SECRET_KEY: SecretStr = SecretStr(_INSECURE_DEFAULT_SECRET_KEY)
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    VERIFICATION_TOKEN_EXPIRE_MINUTES: int = 60

    @model_validator(mode="after")
    def check_secret_key_is_set(self) -> "CryptSettings":
        # ENVIRONMENT lives on the EnvironmentSettings mixin; default to LOCAL
        # if this class is ever instantiated on its own (e.g. in a unit test).
        environment = getattr(self, "ENVIRONMENT", EnvironmentOption.LOCAL)
        key = self.SECRET_KEY.get_secret_value().strip()
        # An empty key (e.g. a blank `SECRET_KEY=` in .env) makes every login 500.
        if not key:
            raise ValueError("SECRET_KEY is empty - set it in .env or remove the line.")
        if environment != EnvironmentOption.LOCAL and (
            not key or key == _INSECURE_DEFAULT_SECRET_KEY
        ):
            raise ValueError(
                "SECRET_KEY must be set to a strong, unique value via .env/"
                "environment when ENVIRONMENT is not 'local' - refusing to "
                "start with the insecure default JWT signing key."
            )
        return self


class DatabaseSettings:
    pass


class SQLiteSettings(DatabaseSettings):
    SQLITE_URI: str = "./sql_app.db"
    SQLITE_SYNC_PREFIX: str = "sqlite:///"
    SQLITE_ASYNC_PREFIX: str = "sqlite+aiosqlite:///"


class AdminSettings:
    ADMIN_ENABLED: bool = True
    ADMIN_MOUNT_PATH: str = "/admin"
    # Admin login session lifetime, in minutes
    ADMIN_SESSION_TIMEOUT: int = 1440
    SESSION_SECURE_COOKIES: bool = True


class EnvironmentOption(str, Enum):
    LOCAL = "local"
    STAGING = "staging"
    PRODUCTION = "production"


class PathSettings(BaseSettings):
    APP_ROOT_PATH: Path = APP_ROOT
    CONTENT_DIR_PATH: Path = APP_ROOT / "content"
    STATIC_DIR_PATH: Path = APP_ROOT / "static"
    TEMPLATES_FRONT_PATH: Path = APP_ROOT / "front" / "templates"
    TEMPLATES_API_PATH: Path = APP_ROOT / "api" / "templates"
    # Uploaded audio; outside the package so reinstalls don't touch it
    RECORDINGS_DIR_PATH: Path = APP_ROOT.parent / "data" / "recordings"
    MAX_RECORDING_MB: int = 25


class EnvironmentSettings(BaseSettings):
    ENVIRONMENT: EnvironmentOption = EnvironmentOption.LOCAL


class CORSSettings(BaseSettings):
    CORS_ORIGINS: list[str] = ["*"]
    CORS_METHODS: list[str] = ["*"]
    CORS_HEADERS: list[str] = ["*"]


class ClientSideCacheSettings(BaseSettings):
    CLIENT_CACHE_MAX_AGE: int = 60


class Settings(
    AppSettings,
    CryptSettings,
    SQLiteSettings,
    PathSettings,
    AdminSettings,
    EnvironmentSettings,
    CORSSettings,
    ClientSideCacheSettings,
    BaseSettings,
):
    model_config = SettingsConfigDict(
        env_file=os.path.join(
            os.path.dirname(os.path.realpath(__file__)), "..", "..", ".env"
        ),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()


def get_settings() -> Settings:
    return settings
