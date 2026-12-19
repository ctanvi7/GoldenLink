from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./goldenlink.db"
    geoapify_api_key: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    demo_access_token: str = ""
    public_judging_demo: bool = False
    enable_public_road_routing: bool = False
    osrm_base_url: str = "https://router.project-osrm.org"
    ack_timeout_seconds: int = 45
    resource_stale_seconds: int = 180
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def allowed_origins(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]


settings = Settings()
