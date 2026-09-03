from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://leadfinder:leadfinder@postgres:5432/leadfinder"
    sync_database_url: str = "postgresql+psycopg2://leadfinder:leadfinder@postgres:5432/leadfinder"
    jwt_secret: str = "dev-secret-change-me"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24
    cors_origins: list[str] = ["http://localhost:5173"]
    # Optional regex for allowed origins, e.g. r"https://leadfinder-frontend.*\.onrender\.com"
    # -- covers Render's habit of appending a random suffix to a service's
    # hostname when the plain name is already taken, which makes hardcoding
    # the exact frontend origin in cors_origins fragile in production.
    cors_origin_regex: str | None = None
    tavily_api_key: str | None = None
    google_places_api_key: str | None = None
    resend_api_key: str | None = None
    resend_from_address: str = "onboarding@resend.dev"

    @model_validator(mode="after")
    def _derive_driver_urls_from_bare_postgres_url(self) -> "Settings":
        """Managed Postgres providers (e.g. Render) hand out a single bare
        `postgresql://...` URL with no driver suffix. Locally, .env sets
        `database_url`/`sync_database_url` explicitly with the right driver
        each. If DATABASE_URL/SYNC_DATABASE_URL come in bare (no '+driver'),
        derive both from whichever one was given."""
        def add_driver(url: str, driver: str) -> str:
            if url.startswith("postgresql://"):
                return url.replace("postgresql://", f"postgresql+{driver}://", 1)
            return url

        if "+" not in self.database_url.split("://", 1)[0]:
            self.database_url = add_driver(self.database_url, "asyncpg")
        if "+" not in self.sync_database_url.split("://", 1)[0]:
            self.sync_database_url = add_driver(self.sync_database_url, "psycopg2")
        return self


settings = Settings()
