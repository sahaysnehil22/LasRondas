from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str
    service: str
    environment: str
    readiness: str | None = "ready"
    dependencies: dict[str, str] | None = None


