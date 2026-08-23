from fastapi import APIRouter

from app.core.config import get_settings
from app.schemas.health import HealthResponse

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    settings = get_settings()
    supabase_ok = bool(settings.supabase_url and settings.supabase_service_role_key)

    meta_ok = bool(settings.meta_access_token and settings.meta_phone_number_id)

    deps = {


        "supabase": "configured" if supabase_ok else "unconfigured_local_fallback",
        "openai_api": "configured" if settings.openai_api_key else "unconfigured",
        "groq_api": "configured" if settings.groq_api_key else "unconfigured",
        "meta_whatsapp": "configured" if meta_ok else "unconfigured",
        "google_sheets_reporting": "configured" if settings.google_sheets_spreadsheet_id else "unconfigured_optional",
    }

    # In production/staging, require core dependencies.
    if settings.app_env in {"production", "staging"}:
        ready = supabase_ok and meta_ok
    else:
        ready = True  # local fallback is valid for dev/test
    return HealthResponse(
        status="ok",
        service="las-rondas-backend",
        environment=settings.app_env,
        readiness="ready" if ready else "not_ready",
        dependencies=deps,
    )
