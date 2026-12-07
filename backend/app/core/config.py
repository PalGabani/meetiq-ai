from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./meetiq.db"
    redis_url: str = "redis://localhost:6379/0"
    frontend_origin: str = "http://localhost:3000"
    auth_secret: str = "local-development-only-change-me"
    stt_provider: str = "mock"
    llm_provider: str = "mock"
    max_upload_mb: int = 100
    max_audio_minutes: int = 60

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
