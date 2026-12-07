from pydantic import BaseModel


class HealthCheck(BaseModel):
    status: str
    environment: str
    version: str | None
    uptime_worker: float
    timestamp: str


class ReadyCheck(BaseModel):
    status: str
    environment: str
    version: str | None
    app: str
    database: str
    timestamp: str


# -------------- token --------------
class Token(BaseModel):
    access_token: str
    token_type: str


class TokenData(BaseModel):
    username_or_email: str
