from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_model: str = "llama-3.3-70b-versatile"
    llm_api_key: str = ""
    llm_timeout_s: float = 10.0

    deepgram_api_key: str = ""
    deepgram_model: str = "nova-3"
    deepgram_language: str = "multi"  # nova-3 multilingual: Hindi/English code-switching

    tts_provider: str = "elevenlabs"  # elevenlabs | say (macOS, free, local only)
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = ""
    elevenlabs_model: str = "eleven_flash_v2_5"
    say_voice: str = "Lekha"

    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_from_number: str = ""
    public_base_url: str = ""

    database_url: str = "postgresql://cqa:cqa@127.0.0.1:55450/cqa"
    crm_webhook_url: str = "http://127.0.0.1:8090/webhook/call-outcome"
    crm_secret: str = "local-dev-secret"

    # App-side calling policy. QA checks the regulatory window on its own, so loosening
    # these values does not loosen the check.
    call_window_start_hour: int = 8
    call_window_end_hour: int = 19


@lru_cache
def get_settings() -> Settings:
    return Settings()
