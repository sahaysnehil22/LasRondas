from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, AnyHttpUrl, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")


    app_env: Literal["development", "test", "staging", "production"] = "development"
    log_level: str = "INFO"
    timezone: str = "America/Lima"

    supabase_url: AnyHttpUrl | None = None
    supabase_service_role_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-4o-mini"
    groq_api_key: SecretStr | None = None
    groq_model: str = "llama-3.3-70b-versatile"
    groq_timeout_seconds: float = Field(default=20.0, gt=0, le=120)

    max_tool_rounds: int = Field(default=8, ge=1, le=15)

    max_conversation_history_messages: int = Field(default=12, ge=2, le=50)
    max_cart_item_quantity: int = Field(default=20, ge=1, le=100)
    meta_verify_token: SecretStr | None = None
    meta_app_secret: SecretStr | None = None
    meta_access_token: SecretStr | None = None
    meta_phone_number_id: str | None = None
    meta_graph_api_version: str = "v22.0"
    staff_whatsapp_recipient: str | None = Field(default=None, validation_alias="STAFF_WHATSAPP_RECIPIENT")
    whatsapp_admin_recipient: str | None = Field(default=None, validation_alias="WHATSAPP_ADMIN_RECIPIENT")
    google_sheets_spreadsheet_id: str | None = None

    @property
    def effective_staff_whatsapp_recipient(self) -> str | None:
        raw = self.staff_whatsapp_recipient or self.whatsapp_admin_recipient
        if not raw:
            return None
        cleaned = "".join(c for c in raw if c.isdigit())
        return cleaned or None


    google_service_account_json: SecretStr | None = None

    yape_number: str = "912057138"
    bank_transfer_details: str | None = Field(
        default=(
            "Titular: Ivan Cavalcanti Paredes\n"
            "• BCP — Cuenta: 22079783186076 | CCI: 00222017978318607622\n"
            "• Interbank — Cuenta: 8983369029136 | CCI: 00389801336902913643\n"
            "• Banco de la Nación — Cuenta: 04-388-137857 | CCI: 0183800438813785794"
        ),
        validation_alias=AliasChoices('bank_transfer_details', 'banktransfer_details', 'BANKTRANSFER_DETAILS', 'BANK_TRANSFER_DETAILS'),
    )



    pickup_wait_minutes: int = Field(default=30, ge=1)
    busy_delay_minutes: int = Field(default=60, ge=0)
    order_change_window_minutes: int = Field(default=5, ge=0)
    delivery_fee: Decimal | None = None
    staff_api_key: SecretStr | None = None



@lru_cache
def get_settings() -> Settings:
    return Settings()
